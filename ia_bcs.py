# -*- coding: utf-8 -*-
"""Score corporal con cámara, etapa 1: juntar el material para enseñarle al modelo.

La Jetson del tambo saca una foto de cada vaca que pasa por la puerta de selección (DSG5) y le avisa a LactIA con un evento de
`score_corporal` SIN puntaje (la foto se queda en el disco de la Jetson: acá no viaja ninguna imagen). Lo que se hace acá:

  1. A cada pasada se le pone el número de la vaca cruzando la hora con las lecturas de la puerta que DelPro guardó
     (`ia_identificacion`, el mismo cruce que la renguera).
  2. A cada vaca identificada se le busca el puntaje que le puso la cámara de condición corporal de DelPro (`BcsDailyData`) el mismo día o
     el más cercano, hasta `tolerancia_dias` de diferencia: el score de una vaca cambia despacio (unos 0,25 por semana), así que unos pocos
     días no cambian la etiqueta.
  3. Con eso se arma la planilla (`planilla`): una fila por foto, con el nombre del archivo en la Jetson, la vaca y el puntaje con el que
     aprender. Quien entrena el modelo (en la Jetson, en su proyecto privado) la cruza con las fotos.

**Solo lee DelPro** (un SELECT sobre `BcsDailyData`, filtrado por el rebaño del tambo) y no se conecta a ningún equipo de DeLaval.
La etiqueta es lo que midió la cámara de DelPro, no la verdad: si esa cámara se equivoca, el modelo aprende su error. Por eso la
planilla trae también las columnas para que una persona entrenada califique una muestra aparte.
"""
import datetime
import re

import db
import ia_eventos
import rebano

ANALITICA = "score_corporal"
DIAS_MAX = 90
DIAS_DE_FABRICA = 7
TOLERANCIA_DE_FABRICA = 3
TOLERANCIA_MAX = 14
MAX_FILAS_DELPRO = 50000
LOTE_DE_VACAS = 300
FORMATO_DELPRO = "%Y-%m-%d %H:%M:%S"
_RE_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")


class DelProError(Exception):
    """No se pudo leer lo que DelPro tiene de condición corporal; el mensaje se le puede mostrar a quien lo pidió."""


def _fecha(momento: str) -> datetime.date:
    return datetime.date.fromisoformat(momento[:10])


# --------------------------------------------------------------------------- lo que dice DelPro
def _sql_de_puntajes(vacas: list, desde: datetime.date, hasta: datetime.date, rebanos) -> str:
    """Los puntajes de la cámara de condición corporal de DelPro de esas vacas entre dos fechas (las dos incluidas). Las vacas pasan por
    `int` y las fechas se arman acá: nada de lo que escribe un usuario llega al SQL."""
    lista = ", ".join(str(int(v)) for v in sorted(set(vacas)))
    cota_desde = datetime.datetime.combine(desde, datetime.time.min).strftime(FORMATO_DELPRO)
    cota_hasta = datetime.datetime.combine(hasta + datetime.timedelta(days=1), datetime.time.min).strftime(FORMATO_DELPRO)
    return f"""SELECT b.Number, CONVERT(varchar(10), bc.DateAndTime, 120) AS fecha, bc.BcsValue
        FROM BcsDailyData bc
        INNER JOIN BasicAnimal b ON b.OID = bc.Animal
        WHERE b.Number IN ({lista}) AND b.GCRecord IS NULL AND bc.BcsValue IS NOT NULL
          AND bc.DateAndTime >= '{cota_desde}' AND bc.DateAndTime < '{cota_hasta}'
          AND {rebano.filtro("b", rebanos)}
        ORDER BY b.Number, bc.DateAndTime"""


def puntajes_de_delpro(tambo: str, vacas, desde: datetime.date, hasta: datetime.date) -> dict:
    """`{vaca: [(fecha, puntaje), …]}` de lo que la cámara de condición corporal de DelPro midió entre esas fechas. `DelProError` si el tambo
    no tiene esa cámara o la base no contesta."""
    vacas = sorted({int(v) for v in vacas})
    rebanos = rebano.por_defecto(tambo)
    salida: dict = {}
    for i in range(0, len(vacas), LOTE_DE_VACAS):
        try:
            r = db.run_query(_sql_de_puntajes(vacas[i:i + LOTE_DE_VACAS], desde, hasta, rebanos), tambo=tambo, max_rows=MAX_FILAS_DELPRO)
        except db.TablaNoDisponibleError:
            raise DelProError("La base de DelPro de este tambo no tiene la cámara de condición corporal: no hay puntajes con qué "
                              "comparar.") from None
        except Exception as exc:  # noqa: BLE001 - un error de la base se traduce a algo que se le puede mostrar
            demora = bool(getattr(exc, "args", None)) and exc.args[0] == "HYT00"
            raise DelProError("DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos." if demora
                              else "No se pudo leer la base de DelPro. Probá de nuevo en unos minutos.") from None
        for numero, fecha, valor in r["rows"]:
            try:
                dia = datetime.date.fromisoformat(str(fecha)[:10])
                puntaje = float(valor)
                vaca = int(numero)
            except (TypeError, ValueError):
                continue
            salida.setdefault(vaca, []).append((dia, puntaje))
    return salida


def el_mas_cercano(puntajes: list, dia: datetime.date, tolerancia_dias: int):
    """`(fecha, puntaje)` del puntaje más cercano a `dia` (a igual distancia, el anterior) si está a `tolerancia_dias` o menos; si no, `None`."""
    mejor = None
    for fecha, valor in puntajes:
        distancia = abs((fecha - dia).days)
        if distancia > tolerancia_dias:
            continue
        clave = (distancia, fecha > dia)                    # a igual distancia gana la anterior
        if mejor is None or clave < mejor[0]:
            mejor = (clave, fecha, valor)
    return (mejor[1], mejor[2]) if mejor else None


# --------------------------------------------------------------------------- lo que se cuenta y la planilla
def _ventana(dias, tolerancia, ahora: datetime.datetime) -> tuple:
    dias = min(max(int(dias), 1), DIAS_MAX)
    tolerancia = min(max(int(tolerancia), 0), TOLERANCIA_MAX)
    desde = (ahora - datetime.timedelta(days=dias)).strftime(ia_eventos.FORMATO)
    return dias, tolerancia, desde


def _con_puntaje(pasadas: list, tambo: str, tolerancia: int, desde_dia: datetime.date, hasta_dia: datetime.date, delpro=None) -> tuple:
    """`(pasadas con su puntaje de DelPro, problema)`: a cada pasada identificada se le suma `delpro` (`{fecha, puntaje, dias}`) si hay uno
    dentro de la tolerancia. Si no se pudo leer DelPro, las pasadas quedan sin puntaje y se dice por qué."""
    vacas = {p["animal"] for p in pasadas if p["animal"] is not None}
    puntajes, problema = {}, None
    if vacas:
        try:
            leer = delpro or puntajes_de_delpro
            puntajes = leer(tambo, vacas, desde_dia - datetime.timedelta(days=tolerancia), hasta_dia + datetime.timedelta(days=tolerancia))
        except DelProError as exc:
            problema = str(exc)
    listas = []
    for p in pasadas:
        cerca = None
        if p["animal"] is not None and p["animal"] in puntajes:
            cerca = el_mas_cercano(puntajes[p["animal"]], _fecha(p["momento"]), tolerancia)
        extra = None if cerca is None else {"fecha": cerca[0].isoformat(), "puntaje": cerca[1],
                                            "dias": (cerca[0] - _fecha(p["momento"])).days}
        listas.append({**p, "delpro": extra})
    return listas, problema


def resumen(tambo: str, dias: int = DIAS_DE_FABRICA, tolerancia: int = TOLERANCIA_DE_FABRICA, ahora: datetime.datetime | None = None,
            ruta: str | None = None, delpro=None) -> dict:
    """Las cuentas de las fotos de los últimos `dias` días: cuántas, cuántas con vaca, cuántas con puntaje de DelPro (esas son las que sirven
    para entrenar) y cuántas por día. `problema` dice por qué faltan los puntajes de DelPro, si no se pudieron leer."""
    ahora = ahora or datetime.datetime.now()
    dias, tolerancia, desde = _ventana(dias, tolerancia, ahora)
    pasadas, truncado = ia_eventos.pasadas_de(tambo, ANALITICA, desde, ruta=ruta)
    listas, problema = _con_puntaje(pasadas, tambo, tolerancia, _fecha(desde), ahora.date(), delpro)
    por_dia: dict = {}
    for p in listas:
        d = por_dia.setdefault(p["momento"][:10], {"fecha": p["momento"][:10], "fotos": 0, "identificadas": 0, "con_puntaje": 0})
        d["fotos"] += 1
        d["identificadas"] += p["animal"] is not None
        d["con_puntaje"] += p["delpro"] is not None
    identificadas = sum(p["animal"] is not None for p in listas)
    con_puntaje = sum(p["delpro"] is not None for p in listas)
    vacas = {p["animal"] for p in listas if p["animal"] is not None}
    vacas_listas = {p["animal"] for p in listas if p["delpro"] is not None}
    puntuadas = [p for p in listas if p["valor"] and p["valor"] > 0]
    return {"dias": dias, "desde": desde[:10], "tolerancia_dias": tolerancia,
            "fotos": len(listas), "identificadas": identificadas, "sin_identificar": len(listas) - identificadas,
            "con_puntaje_delpro": con_puntaje, "vacas": len(vacas), "vacas_con_puntaje_delpro": len(vacas_listas),
            "puntuadas_por_el_modelo": len(puntuadas),
            "ultima": listas[0]["momento"].replace(" ", "T") if listas else None, "truncado": truncado,
            "por_dia": [por_dia[k] for k in sorted(por_dia)], "problema": problema}


COLUMNAS = ("foto", "momento", "vaca", "identificada_por", "probabilidad", "camara", "puntaje_delpro", "fecha_puntaje_delpro", "dias_de_diferencia",
            "puntaje_modelo", "modelo", "puntaje_manual")


def planilla(tambo: str, dias: int = 30, tolerancia: int = TOLERANCIA_DE_FABRICA, ahora: datetime.datetime | None = None,
             ruta: str | None = None, delpro=None) -> tuple:
    """`(columnas, filas, problema)`: una fila por foto, de la más vieja a la más nueva, para entrenar. `foto` es el nombre del archivo en la
    Jetson (`clip`). `puntaje_manual` va vacío: es para que una persona entrenada califique una muestra aparte y se pueda medir qué tan
    bien anda la etiqueta de DelPro."""
    ahora = ahora or datetime.datetime.now()
    dias, tolerancia, desde = _ventana(dias, tolerancia, ahora)
    pasadas, _ = ia_eventos.pasadas_de(tambo, ANALITICA, desde, ruta=ruta)
    listas, problema = _con_puntaje(pasadas, tambo, tolerancia, _fecha(desde), ahora.date(), delpro)
    filas = []
    for p in reversed(listas):
        d = p["delpro"]
        filas.append({"foto": p["clip"] or "", "momento": p["momento"].replace(" ", "T"), "vaca": p["animal"] if p["animal"] is not None else "",
                      "identificada_por": (p["animal_por"] or "equipo") if p["animal"] is not None else "",
                      "probabilidad": "" if p["animal_prob"] is None else round(p["animal_prob"], 3), "camara": p["camara"] or "",
                      "puntaje_delpro": "" if d is None else d["puntaje"], "fecha_puntaje_delpro": "" if d is None else d["fecha"],
                      "dias_de_diferencia": "" if d is None else d["dias"],
                      "puntaje_modelo": round(p["valor"], 2) if p["valor"] and p["valor"] > 0 else "", "modelo": p["modelo"] or "",
                      "puntaje_manual": ""})
    return COLUMNAS, filas, problema
