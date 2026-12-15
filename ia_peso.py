# -*- coding: utf-8 -*-
"""Peso por cámara, etapa 2: un índice de tamaño de las vacas que pasan por la puerta de selección, con dos modos.

La Jetson, junto con cada foto del score corporal, anota el tamaño de la silueta de la vaca (fracción de la imagen que ocupa, en
`datos.silueta_area`). Con la cámara fija y a la misma distancia, esa área crece con el tamaño del animal. Acá se la usa de dos maneras, y
**el tambo elige cuál**:

  * **Solo tendencia** (no hace falta ninguna balanza): un índice relativo por día y por lote (100 = el primer período con datos) para ver si el
    tamaño del rodeo sube o baja con el tiempo. **No son kilos.**
  * **Calibrado con pesajes**: el tambo carga pesajes reales (número de vaca, kilos y fecha); se busca la recta que une el área de la silueta con
    esos kilos (cargados a mano o **pesados por la balanza de la puerta**, análisis `peso`, con el número de la vaca ya puesto) y, SI ajusta lo bastante bien (`MIN_PESAJES` pesajes y `R2_MIN`), se muestran kilos estimados. Se puede recalibrar cuando se quiera
    cargando más pesajes. Si no alcanza, se sigue mostrando la tendencia y se dice por qué.

**Honestidad del número**: una silueta plana de costado no ve el ancho ni el vientre, y el área también depende de que la vaca pase pegada o separada,
de la postura y de la luz. El error por vaca suele ser del 5 al 10 %; el de un grupo grande, mucho menor. Por eso lo que se ofrece es el promedio de
un día o de un lote, nunca «el peso de la vaca» como dato firme.

**Solo lee DelPro** (el lote de cada vaca, un SELECT filtrado por el rebaño del tambo). Los pesajes que carga el tambo se guardan en `ia_pesajes.db`
(SQLite propio de cada instalación, en `.gitignore`); no se borran desde acá (corregir uno es cargarlo de nuevo con el mismo día).
"""
import contextlib
import datetime
import json
import os
import re
import sqlite3
import statistics

import db
import ia_eventos
import rebano

ANALITICA = "score_corporal"
MODOS = ("tendencia", "calibrado")
DIAS_DE_FABRICA = 30
DIAS_MAX = 180
TOLERANCIA_DE_FABRICA = 3
TOLERANCIA_MAX = 14
MIN_PASADAS_DIA = 5          # un día con menos pasadas no se grafica: la mediana de 2 vacas es esas 2 vacas
MIN_PASADAS_LOTE = 5
MIN_PESAJES = 30             # con menos, la recta no es de fiar
R2_MIN = 0.5
KG_MIN, KG_MAX = 20.0, 1500.0
PESAJES_MAX = 2000           # por carga
LOTE_DE_VACAS = 300
MAX_FILAS_DELPRO = 50000
FORMATO_DELPRO = "%Y-%m-%d %H:%M:%S"
RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ia_pesajes.db")


class DelProError(Exception):
    """No se pudo leer de DelPro el lote de las vacas; el mensaje se le puede mostrar a quien lo pidió."""


class PesajeInvalido(ValueError):
    """Un pesaje que no se puede guardar; el mensaje dice qué tiene mal."""


# --------------------------------------------------------------------------- los pesajes del tambo
_ESQUEMA = """CREATE TABLE IF NOT EXISTS pesajes (
    tambo TEXT NOT NULL, animal INTEGER NOT NULL, fecha TEXT NOT NULL, kg REAL NOT NULL, cargado TEXT NOT NULL,
    PRIMARY KEY (tambo, animal, fecha))"""


def _conectar(ruta: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(ruta or RUTA, timeout=10, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute(_ESQUEMA)
    return con


def pesaje_valido(animal, kg, fecha, hoy: datetime.date) -> tuple:
    """`(animal, kg, fecha ISO)` ya validado, o `PesajeInvalido`. La fecha no puede ser futura ni de hace más de dos años."""
    try:
        if isinstance(animal, bool) or (isinstance(animal, float) and animal != int(animal)):
            raise ValueError
        numero = int(str(animal).strip())
    except (TypeError, ValueError):
        raise PesajeInvalido("El número de vaca tiene que ser un número entero.") from None
    if not 1 <= numero <= 999999999:
        raise PesajeInvalido("El número de vaca no es válido.")
    try:
        peso = float(str(kg).strip().replace(",", ".")) if not isinstance(kg, bool) else float("nan")
    except (TypeError, ValueError):
        raise PesajeInvalido("Los kilos tienen que ser un número.") from None
    if not (KG_MIN <= peso <= KG_MAX):                  # también rechaza NaN
        raise PesajeInvalido(f"Los kilos tienen que estar entre {KG_MIN:.0f} y {KG_MAX:.0f}.")
    try:
        dia = datetime.date.fromisoformat(str(fecha).strip()[:10]) if fecha not in (None, "") else hoy
    except ValueError:
        raise PesajeInvalido("La fecha tiene que ser AAAA-MM-DD.") from None
    if dia > hoy:
        raise PesajeInvalido("La fecha del pesaje no puede ser futura.")
    if (hoy - dia).days > 730:
        raise PesajeInvalido("La fecha del pesaje es de hace más de dos años.")
    return numero, round(peso, 1), dia.isoformat()


def parsear_texto(texto: str, hoy: datetime.date | None = None) -> list:
    """Las líneas pegadas desde una planilla (`vaca kilos [fecha]`, separadas por espacio, tabulación o «;»; la coma es la
    decimal) como filas `{vaca, kg, fecha}`. La fecha es opcional (sin ella, hoy). Una línea vacía se saltea."""
    filas = []
    for linea in str(texto or "").splitlines():
        linea = linea.strip()
        if not linea:
            continue
        if ";" in linea or "\t" in linea:
            partes = [p.strip() for p in re.split(r"[;\t]", linea)]
        else:
            partes = linea.split()
        filas.append({"vaca": partes[0] if partes else "", "kg": partes[1] if len(partes) > 1 else "",
                      "fecha": partes[2] if len(partes) > 2 else ""})
    return filas


def cargar_pesajes(tambo: str, filas: list, hoy: datetime.date | None = None, ruta: str | None = None) -> dict:
    """Guarda los pesajes válidos (uno por vaca y día: cargar otro del mismo día lo corrige) y devuelve `{guardados, rechazados: [{fila, motivo}]}`.
    `fila` empieza en 1. Una lista de más de `PESAJES_MAX` filas se rechaza entera."""
    hoy = hoy or datetime.date.today()
    if not isinstance(filas, list) or not filas:
        raise PesajeInvalido("No hay ningún pesaje para guardar.")
    if len(filas) > PESAJES_MAX:
        raise PesajeInvalido(f"Son demasiados pesajes juntos (más de {PESAJES_MAX}): cargalos en partes.")
    buenos, rechazados = [], []
    for i, f in enumerate(filas, 1):
        try:
            if not isinstance(f, dict):
                raise PesajeInvalido("La fila no es un pesaje.")
            buenos.append(pesaje_valido(f.get("vaca"), f.get("kg"), f.get("fecha"), hoy))
        except PesajeInvalido as exc:
            rechazados.append({"fila": i, "motivo": str(exc)})
    cuando = datetime.datetime.now().isoformat(timespec="seconds")
    if buenos:
        with contextlib.closing(_conectar(ruta)) as con, con:
            con.executemany("INSERT OR REPLACE INTO pesajes (tambo, animal, fecha, kg, cargado) VALUES (?, ?, ?, ?, ?)",
                            [(tambo, a, d, k, cuando) for a, k, d in buenos])
    return {"guardados": len(buenos), "rechazados": rechazados}


def pesajes_de_balanza(tambo: str, desde: str, ruta: str | None = None) -> list:
    """`[(vaca, fecha, kg)]` de lo que pesó la balanza de la puerta (análisis `peso`) y ya tiene el número de la vaca puesto. Una vaca pesada
    dos veces el mismo día queda con el promedio."""
    pasadas, _ = ia_eventos.pasadas_de(tambo, "peso", desde, ruta=ruta)
    por_dia: dict = {}
    for p in pasadas:
        if p["animal"] is not None and p["valor"] and KG_MIN <= p["valor"] <= KG_MAX:
            por_dia.setdefault((p["animal"], datetime.date.fromisoformat(p["momento"][:10])), []).append(p["valor"])
    return [(vaca, dia, round(statistics.fmean(v), 1)) for (vaca, dia), v in sorted(por_dia.items(), key=lambda x: x[0][1], reverse=True)]


def pesajes_todos(tambo: str, desde: datetime.date, ruta_eventos: str | None = None, ruta_pesajes: str | None = None) -> tuple:
    """`(pesajes, cantidad de la balanza)`: lo cargado a mano y lo pesado por la balanza, juntos; el cargado a mano manda sobre la balanza del mismo día."""
    manuales = pesajes_de(tambo, desde.isoformat(), ruta_pesajes)
    de_balanza = pesajes_de_balanza(tambo, desde.isoformat() + " 00:00:00", ruta_eventos)
    claves = {(m[0], m[1]) for m in manuales}
    return manuales + [p for p in de_balanza if (p[0], p[1]) not in claves], len(de_balanza)


def pesajes_de(tambo: str, desde: str | None = None, ruta: str | None = None) -> list:
    """`[(vaca, fecha, kg)]` de ese tambo, de la fecha más nueva a la más vieja."""
    consulta, parametros = "SELECT animal, fecha, kg FROM pesajes WHERE tambo = ?", [tambo]
    if desde:
        consulta += " AND fecha >= ?"
        parametros.append(desde)
    with contextlib.closing(_conectar(ruta)) as con:
        return [(f["animal"], datetime.date.fromisoformat(f["fecha"]), f["kg"])
                for f in con.execute(consulta + " ORDER BY fecha DESC, animal", parametros)]


# --------------------------------------------------------------------------- la silueta de cada pasada
def silueta(p: dict):
    """El área de la silueta de una pasada (fracción de la imagen, 0 a 1), o `None` si el equipo no la anotó o no es creíble."""
    try:
        datos = json.loads(p["datos"]) if isinstance(p.get("datos"), str) else (p.get("datos") or {})
        area = datos.get("silueta_area")
    except (ValueError, AttributeError):
        return None
    if isinstance(area, bool) or not isinstance(area, (int, float)) or not 0.005 <= area <= 0.95:
        return None
    return float(area)


def _con_silueta(pasadas: list) -> list:
    salida = []
    for p in pasadas:
        a = silueta(p)
        if a is not None:
            salida.append({"dia": datetime.date.fromisoformat(p["momento"][:10]), "animal": p["animal"], "area": a})
    return salida


# --------------------------------------------------------------------------- la recta de calibración
def ajustar(pares: list) -> dict:
    """Recta `kg = a + b·área` por cuadrados mínimos sobre `[(área, kg)]`. Devuelve `{n, a, b, r2, error_pct, valida, motivo}`.
    `error_pct` es el error absoluto medio en % del peso real. **Válida** si hay `MIN_PESAJES` pares, `b` es positiva (una vaca más grande
    no puede pesar menos) y `r2 >= R2_MIN`; si no, `motivo` dice qué falta y no se muestran kilos."""
    n = len(pares)
    base = {"n": n, "a": None, "b": None, "r2": None, "error_pct": None, "valida": False, "motivo": None}
    if n < MIN_PESAJES:
        base["motivo"] = f"Hay {n} pesajes que coinciden con fotos y hacen falta al menos {MIN_PESAJES}."
        return base
    xs, ys = [p[0] for p in pares], [p[1] for p in pares]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 1e-12:
        base["motivo"] = "Todas las siluetas miden lo mismo: no se puede ajustar una recta."
        return base
    b = sum((x - mx) * (y - my) for x, y in pares) / sxx
    a = my - b * mx
    sst = sum((y - my) ** 2 for y in ys)
    sse = sum((y - (a + b * x)) ** 2 for x, y in pares)
    r2 = 1 - sse / sst if sst > 1e-12 else 0.0
    error = statistics.fmean(abs(y - (a + b * x)) / y for x, y in pares) * 100
    base.update(a=round(a, 3), b=round(b, 3), r2=round(r2, 3), error_pct=round(error, 1))
    if b <= 0:
        base["motivo"] = "La silueta más grande no coincide con más kilos: revisá los pesajes o la cámara."
    elif r2 < R2_MIN:
        base["motivo"] = f"La silueta explica solo el {round(100 * max(r2, 0))} % de la diferencia de kilos (hace falta {round(100 * R2_MIN)} %)."
    else:
        base["valida"] = True
    return base


def _pares(siluetas: list, pesajes: list, tolerancia: int) -> list:
    """`[(área, kg)]`: cada pesaje con el área mediana de esa vaca en las fotos a `tolerancia` días o menos de la fecha del pesaje."""
    por_vaca: dict = {}
    for s in siluetas:
        if s["animal"] is not None:
            por_vaca.setdefault(s["animal"], []).append(s)
    pares = []
    for vaca, dia, kg in pesajes:
        cerca = [s["area"] for s in por_vaca.get(vaca, []) if abs((s["dia"] - dia).days) <= tolerancia]
        if cerca:
            pares.append((statistics.median(cerca), kg))
    return pares


# --------------------------------------------------------------------------- DelPro: el lote de cada vaca
def _sql_de_lotes(vacas: list, rebanos) -> str:
    lista = ", ".join(str(int(v)) for v in sorted(set(vacas)))
    return f"""SELECT b.Number, g.Name
        FROM BasicAnimal b
        LEFT JOIN AbstractGroup g ON g.OID = b.[Group]
        WHERE b.Number IN ({lista}) AND b.GCRecord IS NULL AND {rebano.filtro("b", rebanos)}"""


def lotes_de_delpro(tambo: str, vacas) -> dict:
    """`{vaca: nombre del grupo de DelPro de hoy}`. `DelProError` si la base no contesta."""
    vacas = sorted({int(v) for v in vacas})
    rebanos = rebano.por_defecto(tambo)
    salida: dict = {}
    for i in range(0, len(vacas), LOTE_DE_VACAS):
        try:
            r = db.run_query(_sql_de_lotes(vacas[i:i + LOTE_DE_VACAS], rebanos), tambo=tambo, max_rows=MAX_FILAS_DELPRO)
        except Exception as exc:  # noqa: BLE001 - un error de la base se traduce a algo que se le puede mostrar
            demora = bool(getattr(exc, "args", None)) and exc.args[0] == "HYT00"
            raise DelProError("DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos." if demora
                              else "No se pudo leer el lote de las vacas en DelPro. Probá de nuevo en unos minutos.") from None
        for numero, nombre in r["rows"]:
            try:
                if nombre:
                    salida[int(numero)] = str(nombre)[:60]
            except (TypeError, ValueError):
                continue
    return salida


# --------------------------------------------------------------------------- lo que se muestra
def _ventana(dias, tolerancia, ahora: datetime.datetime) -> tuple:
    dias = min(max(int(dias), 1), DIAS_MAX)
    tolerancia = min(max(int(tolerancia), 0), TOLERANCIA_MAX)
    return dias, tolerancia, (ahora - datetime.timedelta(days=dias)).strftime(ia_eventos.FORMATO)


def _indice(mediana: float, base: float | None):
    return None if not base else round(100.0 * mediana / base, 1)


def _kg(a: dict, area: float) -> float:
    return round(a["a"] + a["b"] * area, 1)


def resumen(tambo: str, dias: int = DIAS_DE_FABRICA, modo: str = "tendencia", tolerancia: int = TOLERANCIA_DE_FABRICA,
            ahora: datetime.datetime | None = None, ruta_eventos: str | None = None, ruta_pesajes: str | None = None, lotes=None) -> dict:
    """La tendencia del tamaño por día y por lote de los últimos `dias` días y, con `modo='calibrado'`, los kilos estimados si la calibración sirve.
    `lotes(tambo, vacas)` se puede reemplazar (pruebas). `problema` cuenta por qué falta el lote de las vacas; `calibracion.motivo`, por qué no se
    muestran kilos. El 100 del índice es la mediana del primer período con datos de la ventana (ver `base_dia`)."""
    if modo not in MODOS:
        raise ValueError("El modo es «tendencia» o «calibrado».")
    ahora = ahora or datetime.datetime.now()
    dias, tolerancia, desde = _ventana(dias, tolerancia, ahora)
    pasadas, truncado = ia_eventos.pasadas_de(tambo, ANALITICA, desde, ruta=ruta_eventos)
    siluetas = _con_silueta(pasadas)

    por_dia: dict = {}
    for s in siluetas:
        por_dia.setdefault(s["dia"], []).append(s["area"])
    dias_ok = [(d, statistics.median(v), len(v)) for d, v in sorted(por_dia.items()) if len(v) >= MIN_PASADAS_DIA]
    base_dia = dias_ok[0][1] if dias_ok else None

    calibracion = {"pedida": modo == "calibrado", "n_pesajes": 0, "de_balanza": 0, "n": 0, "valida": False, "motivo": None, "a": None, "b": None, "r2": None,
                   "error_pct": None}
    ajuste = None
    if modo == "calibrado":
        desde_pesajes = (ahora.date() - datetime.timedelta(days=dias + tolerancia)).isoformat()
        manuales = pesajes_de(tambo, desde_pesajes, ruta_pesajes)
        de_balanza = pesajes_de_balanza(tambo, desde_pesajes + " 00:00:00", ruta_eventos)
        pesajes = manuales + [p for p in de_balanza if not any(m[0] == p[0] and m[1] == p[1] for m in manuales)]   # el cargado a mano manda
        calibracion["n_pesajes"] = len(pesajes)
        calibracion["de_balanza"] = len(de_balanza)
        ajuste = ajustar(_pares(siluetas, pesajes, tolerancia))
        calibracion.update({k: ajuste[k] for k in ("n", "valida", "motivo", "a", "b", "r2", "error_pct")})
        if not ajuste["valida"]:
            ajuste = None
    por_dia_lista = [{"fecha": d.isoformat(), "pasadas": n, "mediana": round(m, 4), "indice": _indice(m, base_dia),
                      "kg": _kg(ajuste, m) if ajuste else None} for d, m, n in dias_ok]

    # por lote (el de hoy en DelPro): solo las pasadas con vaca identificada
    problema, lotes_lista = None, []
    vacas = {s["animal"] for s in siluetas if s["animal"] is not None}
    nombres: dict = {}
    if vacas:
        try:
            nombres = (lotes or lotes_de_delpro)(tambo, vacas)
        except DelProError as exc:
            problema = str(exc)
    if nombres:
        por_lote: dict = {}
        for s in siluetas:
            nombre = nombres.get(s["animal"])
            if nombre:
                por_lote.setdefault(nombre, []).append(s)
        for nombre, lista in sorted(por_lote.items()):
            if len(lista) < MIN_PASADAS_LOTE:
                continue
            m = statistics.median(s["area"] for s in lista)
            mitad = ahora.date() - datetime.timedelta(days=dias // 2)
            antes = [s["area"] for s in lista if s["dia"] < mitad]
            despues = [s["area"] for s in lista if s["dia"] >= mitad]
            cambio = None
            if len(antes) >= MIN_PASADAS_LOTE and len(despues) >= MIN_PASADAS_LOTE:
                cambio = round(100.0 * (statistics.median(despues) / statistics.median(antes) - 1), 1)
            lotes_lista.append({"lote": nombre, "pasadas": len(lista), "vacas": len({s["animal"] for s in lista}), "mediana": round(m, 4),
                                "cambio_pct": cambio, "kg": _kg(ajuste, m) if ajuste else None})
    sin_silueta = len(pasadas) - len(siluetas)
    return {"dias": dias, "desde": desde[:10], "modo": modo, "tolerancia_dias": tolerancia, "pasadas": len(pasadas),
            "con_silueta": len(siluetas), "sin_silueta": sin_silueta, "truncado": truncado, "base_dia": None if base_dia is None else round(base_dia, 4),
            "por_dia": por_dia_lista, "lotes": lotes_lista, "calibracion": calibracion, "problema": problema,
            "muestra_chica": len(dias_ok) < 2}
