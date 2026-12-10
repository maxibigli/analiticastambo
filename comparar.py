"""«Comparar tambos»: los mismos indicadores de varios tambos, lado a lado (10/12/2026).

Cada indicador se calcula como en la pantalla de la app de la que sale: las cuentas no se reescriben acá, `app.py` le pasa a
`Calculo` las lecturas de cada base. Acá se guarda por día lo leído —en `comparar.db`, estado propio de cada instalación,
nunca en DDM—, se arman los períodos y los resúmenes y se guardan las comparaciones con nombre. Solo lectura sobre DelPro."""
from __future__ import annotations

import calendar
import collections
import contextlib
import datetime
import json
import logging
import os
import re
import sqlite3
import threading
import time

import rebano
from alimentacion import FRACCION_VACAS_COMPLETAS
from resumen import VACAS_MIN_DIA
from sala_panel import texto_fecha

_log = logging.getLogger(__name__)

RUTA_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comparar.db")

# Cambiar cuando cambie CÓMO se calcula un dato guardado: lo anterior deja de usarse (la clave de la fuente la lleva).
VERSION = 1

DIAS_POR_DEFECTO = 30
DIAS_MAXIMOS = 184
AGRUPAR = ("dia", "semana", "mes")
VISTAS = ("lineas", "barras", "totales", "tabla")
NOMBRE_MAX = 60
ESPERA_TRAS_FALLO_S = 300
TODO = "todo"   # el RCS no se lee por día: una sola lectura trae todos los controles y se guarda junto

MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")

# `rehacer`: cuántos días del final se vuelven a leer cuando la base del tambo avanzó (los datos que llegan tarde).
# El orden es el de lectura: las unidades, que van día por día y tardan minutos, al final.
FUENTES = {
    "produccion": {"nombre": "la producción", "rehacer": 7},
    "rendimiento": {"nombre": "el rendimiento de la sala", "rehacer": 3},
    "rcs": {"nombre": "los controles lecheros", "rehacer": 1},
    "unidades": {"nombre": "las unidades de ordeño", "rehacer": 3},
}


def _indicador(clave, nombre, unidad, decimales, fuente, num, den, ayuda, mejor=None, factor=1.0, agrupar=None):
    return {"clave": clave, "nombre": nombre, "unidad": unidad, "decimales": decimales, "fuente": fuente, "num": num,
            "den": den, "factor": factor, "mejor": mejor, "agrupar": agrupar, "ayuda": ayuda}


# `den`: None = se SUMA; "dias" = promedio por día; otra clave = cociente de sumas (suma de num / suma de den).
# `mejor` solo donde comparar el tamaño no engaña (por vaca, por hora, porcentajes): nunca en totales ni cantidades.
INDICADORES = (
    _indicador("leche_total", "Leche total", "kg", 0, "produccion", "kg", None,
               "Kg producidos en el período, con la misma cuenta que «Producción del día» del Dashboard: vacas "
               "identificadas y con la producción del día válida (la leche sin identificar no entra)."),
    _indicador("leche_dia", "Leche por día", "kg/día", 0, "produccion", "kg", "dias",
               "La leche total dividida por los días con datos."),
    _indicador("leche_vaca", "Leche por vaca", "kg/vaca/día", 1, "produccion", "kg", "vacas",
               "Kg por vaca ordeñada y por día.", mejor="alto"),
    _indicador("vacas_dia", "Vacas ordeñadas por día", "vacas", 0, "produccion", "vacas", "dias",
               "Vacas identificadas con la producción del día válida, promedio por día."),
    _indicador("vacas_hora", "Vacas ordeñadas por hora", "vacas/h", 0, "rendimiento", "vph", "vph_n",
               "Promedio simple de los ordeños, como el Tablero de Diagnóstico.", mejor="alto"),
    _indicador("kg_hora", "Kg de leche por hora", "kg/h", 0, "rendimiento", "kgph", "kgph_n",
               "Promedio simple de los ordeños, como «Litros/hora promedio» del Tablero.", mejor="alto"),
    _indicador("horas_dia", "Horas de ordeño por día", "h", 1, "rendimiento", "min", "dias",
               "Suma de lo que duró cada ordeño del día, promedio por día.", factor=1 / 60),
    _indicador("identificacion", "Ordeños identificados", "%", 1, "rendimiento", "ident", "ordenos",
               "Ordeños con vaca identificada sobre todos los ordeños.", mejor="alto", factor=100.0),
    _indicador("unidades_fallas", "Unidades con fallas", "%", 0, "unidades", "fallas", "unidades",
               "Unidades que salen en «Unidades con fallas» sobre las que ordeñaron. Se usan los criterios de fábrica "
               "en todos los tambos (no los de ⚙ Configuración de cada uno), para medir a todos con la misma vara.",
               mejor="bajo", factor=100.0),
    _indicador("rcs_altas", "Vacas con RCS alto", "%", 1, "rcs", "altas", "vacas",
               "Vacas con más de 300.000 células en el control lechero, sobre las controladas. Se junta por mes.",
               mejor="bajo", factor=100.0, agrupar="mes"),
)
POR_CLAVE = {i["clave"]: i for i in INDICADORES}


class ErrorDeComparacion(ValueError):
    """Lo que pidió el usuario no se puede (el mensaje se le muestra tal cual)."""


def catalogo() -> list:
    return [{k: i[k] for k in ("clave", "nombre", "unidad", "decimales", "mejor", "ayuda")} for i in INDICADORES]


def fuentes_de(claves) -> list:
    """Las fuentes que hay que leer. La producción va siempre: de ella sale qué días están completos."""
    pedidas = {"produccion"} | {POR_CLAVE[c]["fuente"] for c in claves if c in POR_CLAVE}
    return [f for f in FUENTES if f in pedidas]


def listos(claves, incompletas) -> list:
    """Los indicadores que ya se pueden mostrar: los que no esperan ninguna fuente sin terminar (además de la suya, todos
    miran la producción)."""
    return [c for c in claves if not {"produccion", POR_CLAVE[c]["fuente"]} & set(incompletas)]


# ------------------------------------------------------------------------------ la lista de tambos
def sin_repetir(candidatos: list, equipo: str) -> list:
    """Una sola vez cada base. `candidatos`: `{id, server, database, rebanos, ...}` en el orden de `tambos.py`; de dos que
    apuntan a la misma base queda el que no termina en `_local` (como el panel de despliegue)."""
    locales = {"localhost", "127.0.0.1", ".", "(local)", (equipo or "").lower()}
    por_base: dict = {}
    for orden, c in enumerate(candidatos):
        partes = re.split(r"([\\,])", (c.get("server") or "").strip().lower(), maxsplit=1)
        host = partes[0]
        if host in locales or host.startswith("127."):
            host = "local"
        llave = (host, "".join(partes[1:]), (c.get("database") or "").strip().lower(),
                 tuple(sorted(c.get("rebanos") or ())))
        previo = por_base.get(llave)
        if previo is None:
            por_base[llave] = (orden, c)
        elif previo[1]["id"].endswith("_local") and not c["id"].endswith("_local"):
            por_base[llave] = (orden, c)
    return [c for _, c in sorted(por_base.values(), key=lambda x: x[0])]


# ------------------------------------------------------------------------------ lo leído de cada base, a dato por día
def sql_produccion(desde: datetime.date, hasta: datetime.date, rebanos=None) -> str:
    """Un renglón por día, con las mismas condiciones que `resumen.SQL_PRODUCCION_DIARIA` (la «Producción del día») y las
    cuentas que hacen falta para saber si el día está completo. `rebanos`: los declarados del tambo (None: sin filtro)."""
    desde, hasta = _fecha(desde), _fecha(hasta)
    filtro = ""
    if rebanos:
        condicion = rebano.condicion_herd("gh", list(rebanos))
        if condicion:
            filtro = ("AND (ad.AnimalGroup IS NULL OR EXISTS (SELECT 1 FROM AnimalGroup gh "
                      f"WHERE gh.OID = ad.AnimalGroup AND {condicion}))")
    return f"""
        SELECT CAST(ad.Date AS date) AS fecha,
               SUM(CASE WHEN b.Number > 0 AND ad.IsYieldValid = 1 THEN ad.TotalYield ELSE 0 END) AS kg,
               COUNT(DISTINCT CASE WHEN b.Number > 0 AND ad.IsYieldValid = 1 THEN b.OID END) AS vacas,
               SUM(CASE WHEN (b.Number IS NULL OR b.Number <> 0) AND ad.IsYieldValid = 1 THEN 1 ELSE 0 END) AS cerradas,
               SUM(CASE WHEN b.Number IS NULL OR b.Number <> 0 THEN 1 ELSE 0 END) AS con_leche
        FROM AnimalDaily ad
        LEFT JOIN BasicAnimal b ON b.OID = ad.BasicAnimal
        WHERE ad.GCRecord IS NULL AND ad.TotalYield > 0
          AND ad.Date >= '{desde.isoformat()}' AND ad.Date < DATEADD(day, 1, '{hasta.isoformat()}')
          {filtro}
        GROUP BY CAST(ad.Date AS date)
        ORDER BY 1
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 15)
    """


def _fecha(valor) -> datetime.date:
    if isinstance(valor, datetime.datetime):
        return valor.date()
    if isinstance(valor, datetime.date):
        return valor
    if isinstance(valor, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor):
        with contextlib.suppress(ValueError):
            return datetime.date.fromisoformat(valor)
    raise ErrorDeComparacion(f"Fecha no válida: {str(valor)[:20]}")


def datos_produccion(columnas, filas) -> dict:
    i = {c: n for n, c in enumerate(columnas)}
    return {str(f[i["fecha"]])[:10]: {"kg": float(f[i["kg"]] or 0), "vacas": int(f[i["vacas"]] or 0),
                                      "cerradas": int(f[i["cerradas"]] or 0),
                                      "con_leche": int(f[i["con_leche"]] or 0)} for f in filas}


def datos_rendimiento(sesiones: list, identificacion: list) -> dict:
    """Por día, las sumas de lo que muestra Rendimiento Sala (`analizar_rendimiento`) y de la identificación
    (`armar_identificacion`). Un día sin ordeños no aparece.

    Una «sesión» sin ningún ordeño no cuenta: es una visita suelta que la máquina numeró aparte (en la copia de La
    Ponderosa, dom 04/10/2026 a las 23:55), y con sus 0 vacas/h bajaba el promedio de ese día de ~350 a 232."""
    res: dict = {}
    for s in sesiones:
        if s.get("n_ordenios") == 0:
            continue
        d = res.setdefault(str(s["fecha"])[:10], {})
        d["min"] = d.get("min", 0.0) + float(s.get("duracion_min") or 0)
        for clave, campo in (("vph", "ordenios_por_hora"), ("kgph", "kg_por_hora")):
            if s.get(campo) is not None:
                d[clave] = d.get(clave, 0.0) + float(s[campo])
                d[clave + "_n"] = d.get(clave + "_n", 0) + 1
    for fila in identificacion:
        ordenos = int(fila.get("ordenos") or 0)
        if not ordenos:
            continue
        d = res.setdefault(str(fila["fecha"])[:10], {})
        d["ordenos"] = ordenos
        d["ident"] = ordenos - int(fila.get("desconocidos") or 0)
    return res


def datos_unidades(analisis: dict, a_mirar: dict) -> dict | None:
    """Cuántas unidades salen en «Unidades con fallas» sobre las que ordeñaron en los días que se juzgan."""
    ordenaron = sum(1 for u in analisis.get("unidades") or [] if u.get("ordenos"))
    if not ordenaron:
        return None
    return {"fallas": len(a_mirar.get("lista") or []), "unidades": ordenaron}


def datos_rcs(columnas, filas) -> dict:
    """De `salud.sql_rcs_historico` (un renglón por control, rodeo, lactancia y tramo de DEL) a un renglón por control."""
    i = {c: n for n, c in enumerate(columnas)}
    por_control: dict = {}
    for f in filas:
        c = por_control.setdefault(str(f[i["fecha"]])[:10], {"altas": 0, "vacas": 0})
        c["altas"] += int(f[i["altas"]] or 0)
        c["vacas"] += int(f[i["vacas"]] or 0)
    return {"controles": [{"fecha": k, **v} for k, v in sorted(por_control.items())]}


def dias_completos(produccion: dict) -> set:
    """La misma regla que el Dashboard (`resumen`): al menos `VACAS_MIN_DIA` vacas con el total cerrado y que sean la mitad
    o más de las que dieron leche; si ningún día del período llega a la mitad, alcanza con el mínimo."""
    minimo = {f: d for f, d in produccion.items() if d["cerradas"] >= VACAS_MIN_DIA}
    llegan = {f for f, d in minimo.items() if d["cerradas"] >= FRACCION_VACAS_COMPLETAS * d["con_leche"]}
    return llegan or set(minimo)


# ------------------------------------------------------------------------------ lo que pidió el usuario
def limpiar_config(config, tambos_validos) -> dict:
    """La comparación con solo lo conocido y válido, o `ErrorDeComparacion`."""
    if not isinstance(config, dict):
        raise ErrorDeComparacion("La comparación no es válida.")
    validos = set(tambos_validos)

    def elegidos(nombre, posibles, que):
        valor = config.get(nombre)
        if not isinstance(valor, list) or not all(isinstance(v, str) for v in valor):
            raise ErrorDeComparacion(f"Elegí al menos {que}.")
        limpio = [v for v in dict.fromkeys(valor) if v in posibles]
        if not limpio:
            raise ErrorDeComparacion(f"Elegí al menos {que}.")
        return limpio

    periodo = config.get("periodo")
    if not isinstance(periodo, dict):
        periodo = {"tipo": "ultimos", "dias": DIAS_POR_DEFECTO}
    if periodo.get("tipo") == "fechas":
        desde, hasta = _fecha(periodo.get("desde")), _fecha(periodo.get("hasta"))
        if desde > hasta:
            raise ErrorDeComparacion("La fecha «desde» es posterior a la fecha «hasta».")
        if (hasta - desde).days + 1 > DIAS_MAXIMOS:
            raise ErrorDeComparacion(f"El período no puede pasar de {DIAS_MAXIMOS} días.")
        periodo = {"tipo": "fechas", "desde": desde.isoformat(), "hasta": hasta.isoformat()}
    else:
        dias = periodo.get("dias", DIAS_POR_DEFECTO)
        if not isinstance(dias, int) or isinstance(dias, bool) or not 1 <= dias <= DIAS_MAXIMOS:
            raise ErrorDeComparacion(f"La cantidad de días va de 1 a {DIAS_MAXIMOS}.")
        periodo = {"tipo": "ultimos", "dias": dias}

    agrupar, vista = config.get("agrupar", "dia"), config.get("vista", "lineas")
    return {"tambos": elegidos("tambos", validos, "un tambo"),
            "indicadores": elegidos("indicadores", POR_CLAVE, "un indicador"),
            "periodo": periodo,
            "agrupar": agrupar if agrupar in AGRUPAR else "dia",
            "vista": vista if vista in VISTAS else "lineas",
            "comun": config.get("comun") is not False}


def resolver_periodo(periodo: dict, hasta_por_tambo: dict, hoy: datetime.date) -> tuple:
    """`(desde, hasta, tambo que frena o None)`. Con «los últimos N días» se cuenta hacia atrás desde el último día
    completo del tambo MÁS ATRASADO, para que todos tengan datos en el mismo período."""
    if periodo["tipo"] == "fechas":
        return _fecha(periodo["desde"]), _fecha(periodo["hasta"]), None
    conocidos = {t: f for t, f in hasta_por_tambo.items() if f}
    if not conocidos:
        hasta, frena = hoy - datetime.timedelta(days=1), None
    else:
        frena = min(conocidos, key=lambda t: conocidos[t])
        hasta = conocidos[frena]
        if hasta == max(conocidos.values()):
            frena = None
    return hasta - datetime.timedelta(days=periodo["dias"] - 1), hasta, frena


# ------------------------------------------------------------------------------ períodos y resúmenes
def clave_periodo(fecha: datetime.date, agrupar: str) -> str:
    if agrupar == "mes":
        return f"{fecha:%Y-%m}"
    if agrupar == "semana":
        return (fecha - datetime.timedelta(days=fecha.weekday())).isoformat()
    return fecha.isoformat()


def etiqueta_periodo(clave: str, agrupar: str) -> str:
    if agrupar == "mes":
        return f"{MESES[int(clave[5:7]) - 1]} {clave[:4]}"
    if agrupar == "semana":
        return f"semana del {texto_fecha(clave)}"
    return texto_fecha(clave)


def dias_que_faltan(clave: str, agrupar: str, cuantos: list) -> str | None:
    """«1 día» o «5 a 7 días» si en una semana o un mes algún tambo no tiene todos los días: el total de ese período es
    menor por eso y no porque haya bajado. `cuantos`: los días con dato de cada tambo."""
    if agrupar == "semana":
        entero = 7
    elif agrupar == "mes":
        entero = calendar.monthrange(int(clave[:4]), int(clave[5:7]))[1]
    else:
        return None
    hay = sorted({n for n in cuantos if n})
    if not hay or hay[0] >= entero:
        return None
    if len(hay) > 1:
        return f"{hay[0]} a {hay[-1]} días"
    return f"{hay[0]} día" + ("s" if hay[0] != 1 else "")


def _par(ind: dict, dato: dict):
    """`(numerador, denominador)` de un día, o None si ese día no tiene el dato."""
    num = dato.get(ind["num"])
    if num is None:
        return None
    den = 1 if ind["den"] in (None, "dias") else dato.get(ind["den"])
    return (num, den) if den else None


def _valor(ind: dict, pares: list):
    if not pares:
        return None
    num = sum(p[0] for p in pares)
    if ind["den"] is None:
        return round(num * ind["factor"], 3)
    return round(num / sum(p[1] for p in pares) * ind["factor"], 3)


def _por_fecha(ind: dict, datos_tambo: dict, desde: datetime.date, hasta: datetime.date) -> dict:
    """`{fecha: (num, den)}` de un tambo dentro del período. Todo lo diario cuenta solo en días completos."""
    if ind["fuente"] == "rcs":
        crudo = {c["fecha"]: c for c in (datos_tambo.get("rcs") or {}).get("controles", [])}
        completos = None
    else:
        crudo = datos_tambo.get(ind["fuente"]) or {}
        produccion = datos_tambo.get("produccion") or {}
        completos = dias_completos(produccion) if produccion else None
    res = {}
    for texto, dato in crudo.items():
        fecha = datetime.date.fromisoformat(texto)
        if not desde <= fecha <= hasta or (completos is not None and texto not in completos):
            continue
        par = _par(ind, dato)
        if par:
            res[fecha] = par
    return res


def armar(config: dict, desde: datetime.date, hasta: datetime.date, nombres: dict, datos: dict) -> dict:
    """Lo que dibuja la pantalla: por indicador, los períodos, una serie por tambo y el resumen de cada uno.
    `datos`: `{tambo: {fuente: {fecha: dato}}}` (el RCS, `{"controles": [...]}`).

    Con `comun`, cada indicador usa solo los días (el RCS: los meses) que tienen TODOS los tambos que tienen algo de él;
    el que no tiene nada figura en `sin_datos` y no achica la comparación."""
    res = []
    for clave in config["indicadores"]:
        ind = POR_CLAVE[clave]
        agrupar = ind["agrupar"] or config["agrupar"]
        por_tambo = {t: _por_fecha(ind, datos.get(t) or {}, desde, hasta) for t in config["tambos"]}
        con_datos = [t for t in config["tambos"] if por_tambo[t]]
        comunes = None
        if config["comun"] and len(con_datos) > 1:
            unidad = (lambda f: clave_periodo(f, "mes")) if ind["fuente"] == "rcs" else (lambda f: f)
            comunes = set.intersection(*[{unidad(f) for f in por_tambo[t]} for t in con_datos])
            for t in con_datos:
                por_tambo[t] = {f: p for f, p in por_tambo[t].items() if unidad(f) in comunes}
        claves = sorted({clave_periodo(f, agrupar) for t in con_datos for f in por_tambo[t]})
        series = []
        for t in con_datos:
            juntos: dict = collections.defaultdict(list)
            for fecha, par in por_tambo[t].items():
                juntos[clave_periodo(fecha, agrupar)].append(par)
            series.append({"tambo": t, "nombre": nombres.get(t, t),
                           "valores": [_valor(ind, juntos.get(k, [])) for k in claves],
                           "cuantos": [len(juntos.get(k, [])) for k in claves],
                           "resumen": _valor(ind, list(por_tambo[t].values())),
                           "n": len(por_tambo[t])})
        periodos = []
        for i, k in enumerate(claves):
            faltan = None if ind["fuente"] == "rcs" else dias_que_faltan(k, agrupar, [s["cuantos"][i] for s in series])
            periodos.append({"clave": k, "etiqueta": etiqueta_periodo(k, agrupar), "dias": faltan})
        res.append({"clave": clave, "nombre": ind["nombre"], "unidad": ind["unidad"], "decimales": ind["decimales"],
                    "mejor": ind["mejor"], "ayuda": ind["ayuda"], "agrupar": agrupar, "suma": ind["den"] is None,
                    "de_a": "controles" if ind["fuente"] == "rcs" else "días",
                    "periodos": periodos,
                    "series": series, "sin_datos": [nombres.get(t, t) for t in config["tambos"] if t not in con_datos],
                    "comunes": None if comunes is None else len(comunes)})
    return {"desde": desde.isoformat(), "hasta": hasta.isoformat(), "agrupar": config["agrupar"],
            "vista": config["vista"], "comun": config["comun"], "indicadores": res}


# ------------------------------------------------------------------------------ comparar.db
@contextlib.contextmanager
def _con(ruta: str | None = None):
    """Una conexión que confirma al salir y SIEMPRE se cierra (en Windows un SQLite abierto traba el archivo)."""
    con = sqlite3.connect(ruta or RUTA_DB, timeout=30)
    try:
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError:
            pass   # otro pedido la está poniendo: sigue andando en el modo de siempre
        con.execute("""CREATE TABLE IF NOT EXISTS dias (
            tambo TEXT NOT NULL, fuente TEXT NOT NULL, fecha TEXT NOT NULL, datos TEXT, hasta TEXT NOT NULL,
            leido TEXT NOT NULL, PRIMARY KEY (tambo, fuente, fecha))""")
        con.execute("""CREATE TABLE IF NOT EXISTS comparaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT NOT NULL, nombre_norm TEXT NOT NULL, config TEXT NOT NULL,
            creada TEXT NOT NULL, modificada TEXT NOT NULL, usuario TEXT, archivada TEXT)""")
        with con:
            yield con
    finally:
        con.close()


def _ahora() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def clave_fuente(fuente: str, firma: str = "") -> str:
    """Con qué se guarda un dato: la fuente, la versión de la cuenta y lo del tambo que la cambia (rebaño, sala...)."""
    return f"{fuente}/{VERSION}/{firma}"


def leer_guardados(tambo: str, fuente: str, fechas: list, ruta: str | None = None) -> dict:
    """`{fecha: (dato o None, hasta dónde llegaba la base cuando se leyó)}` de lo que ya está guardado."""
    res = {}
    textos = [f if f == TODO else f.isoformat() for f in fechas]
    with _con(ruta) as con:
        for n in range(0, len(textos), 500):
            tramo = textos[n:n + 500]
            marcas = ",".join("?" * len(tramo))
            for f in con.execute(f"SELECT fecha, datos, hasta FROM dias WHERE tambo=? AND fuente=? AND fecha IN ({marcas})",
                                 (tambo, fuente, *tramo)):
                dato = None if f["datos"] is None else json.loads(f["datos"])
                res[f["fecha"]] = (dato, f["hasta"])
    return res


def guardar_dato(tambo: str, fuente: str, fecha, dato, hasta: datetime.date, ruta: str | None = None) -> None:
    texto = fecha if isinstance(fecha, str) else fecha.isoformat()
    with _con(ruta) as con:
        con.execute("INSERT OR REPLACE INTO dias (tambo, fuente, fecha, datos, hasta, leido) VALUES (?,?,?,?,?,?)",
                    (tambo, fuente, texto, None if dato is None else json.dumps(dato), hasta.isoformat(), _ahora()))


def olvidar(tambos_ids: list, desde: datetime.date, hasta: datetime.date, ruta: str | None = None) -> None:
    """«Recalcular»: tira lo guardado de ese período (es una copia calculada de DelPro, se vuelve a leer)."""
    with _con(ruta) as con:
        for tambo in tambos_ids:
            con.execute("DELETE FROM dias WHERE tambo=? AND (fecha=? OR (fecha>=? AND fecha<=?))",
                        (tambo, TODO, desde.isoformat(), hasta.isoformat()))


def pendientes(fechas: list, guardados: dict, hasta_ahora: datetime.date, rehacer: int) -> list:
    """Las que hay que leer: las que no están, y las del final de lo que se leyó antes si la base avanzó desde entonces."""
    res = []
    for fecha in fechas:
        texto = fecha if fecha == TODO else fecha.isoformat()
        if texto not in guardados:
            res.append(fecha)
            continue
        antes = datetime.date.fromisoformat(guardados[texto][1])
        if rehacer and hasta_ahora > antes and (fecha == TODO or fecha > antes - datetime.timedelta(days=rehacer)):
            res.append(fecha)
    return res


def tramos(fechas: list, maximo: int) -> list:
    """Las fechas (ordenadas) juntadas en tramos de a lo sumo `maximo` días de punta a punta: una consulta cada uno."""
    res: list = []
    for f in sorted(fechas):
        if res and (f - res[-1][0]).days < maximo:
            res[-1].append(f)
        else:
            res.append([f])
    return res


# ------------------------------------------------------------------------------ comparaciones guardadas
def _nombre(nombre) -> tuple:
    if not isinstance(nombre, str) or any(ord(c) < 32 for c in nombre):
        raise ErrorDeComparacion("La comparación necesita un nombre.")
    limpio = re.sub(r"\s+", " ", nombre).strip()
    if not limpio:
        raise ErrorDeComparacion("La comparación necesita un nombre.")
    if len(limpio) > NOMBRE_MAX:
        raise ErrorDeComparacion(f"El nombre es demasiado largo (hasta {NOMBRE_MAX} letras).")
    return limpio, limpio.casefold()


def _la_ve(config: dict, puede) -> bool:
    """Quien no ve alguno de sus tambos no ve la comparación, ni la puede pisar ni sacar."""
    return puede is None or all(puede(t) for t in config.get("tambos") or [])


def listar_guardadas(ruta: str | None = None, puede=None) -> list:
    """`puede(id de tambo)`: los tambos que ve quien pregunta."""
    with _con(ruta) as con:
        filas = con.execute("SELECT * FROM comparaciones WHERE archivada IS NULL ORDER BY nombre_norm").fetchall()
    res = [{"id": f["id"], "nombre": f["nombre"], "config": json.loads(f["config"]), "usuario": f["usuario"],
            "modificada": f["modificada"]} for f in filas]
    return [g for g in res if _la_ve(g["config"], puede)]


def guardar_comparacion(nombre, config: dict, usuario: str, ruta: str | None = None, puede=None) -> dict:
    """Con el nombre de una que ya está, la reemplaza (la pantalla pregunta antes)."""
    limpio, norm = _nombre(nombre)
    texto, ahora = json.dumps(config), _ahora()
    with _con(ruta) as con:
        fila = con.execute("SELECT id, config FROM comparaciones WHERE nombre_norm=? AND archivada IS NULL",
                           (norm,)).fetchone()
        if fila and not _la_ve(json.loads(fila["config"]), puede):
            raise ErrorDeComparacion("Ese nombre ya lo usa una comparación de otros tambos: elegí otro.")
        if fila:
            con.execute("UPDATE comparaciones SET nombre=?, config=?, modificada=?, usuario=? WHERE id=?",
                        (limpio, texto, ahora, usuario, fila["id"]))
            ident = fila["id"]
        else:
            ident = con.execute("INSERT INTO comparaciones (nombre, nombre_norm, config, creada, modificada, usuario) "
                                "VALUES (?,?,?,?,?,?)", (limpio, norm, texto, ahora, ahora, usuario)).lastrowid
    return {"id": ident, "nombre": limpio, "config": config}


def archivar_comparacion(ident, ruta: str | None = None, puede=None) -> bool:
    """Se saca de la lista; queda en el archivo (regla de «nunca borrar»)."""
    if not isinstance(ident, int) or isinstance(ident, bool):
        return False
    with _con(ruta) as con:
        fila = con.execute("SELECT config FROM comparaciones WHERE id=? AND archivada IS NULL", (ident,)).fetchone()
        if not fila or not _la_ve(json.loads(fila["config"]), puede):
            return False
        con.execute("UPDATE comparaciones SET archivada=? WHERE id=?", (_ahora(), ident))
    return True


# ------------------------------------------------------------------------------ el cálculo, de a uno y aparte
class Calculo:
    """Una sola fila de trabajo: lee de a un tambo y una fuente por vez, para no apilar consultas pesadas sobre la base.
    `lectores`: `{fuente: lector(tambo, fechas, guardar)}`; el lector llama `guardar(fecha, dato)` por cada fecha pedida."""

    def __init__(self, lectores: dict, ruta: str | None = None, reloj=time.monotonic, en_un_hilo: bool = True):
        self._lectores, self._ruta, self._reloj, self._en_un_hilo = lectores, ruta, reloj, en_un_hilo
        self._cerrojo = threading.Condition()
        self._cola: collections.deque = collections.deque()       # (tambo, fuente, clave)
        self._faltan: dict = {}                                   # (tambo, fuente, clave) -> {fecha: hasta de la base}
        self._fallas: dict = {}                                   # (tambo, fuente, clave) -> (texto, cuándo)
        self._hilo = None

    def falla(self, tambo: str, fuente: str, clave: str) -> str | None:
        with self._cerrojo:
            falla = self._fallas.get((tambo, fuente, clave))
            return falla[0] if falla and self._reloj() - falla[1] < ESPERA_TRAS_FALLO_S else None

    def reintentar(self, tambos_ids: list) -> None:
        """Olvida las fallas de esos tambos, para probar de nuevo ya."""
        with self._cerrojo:
            for llave in [k for k in self._fallas if k[0] in tambos_ids]:
                del self._fallas[llave]

    def pedir(self, tambo: str, fuente: str, clave: str, fechas: list, hasta: datetime.date) -> int:
        """Anota lo que falta y devuelve cuántas de ESAS fechas siguen sin leerse: lo que se esté leyendo para otro pedido
        no hace esperar a este. 0 si falló hace poco: se informa la falla en vez de esperar para siempre."""
        llave = (tambo, fuente, clave)
        if self.falla(*llave):
            return 0
        with self._cerrojo:
            if fechas:
                faltan = self._faltan.get(llave)
                if faltan is None:
                    faltan = self._faltan[llave] = {}
                    self._cola.append(llave)
                for f in fechas:
                    faltan[f] = hasta
                self._cerrojo.notify()
            en_fila = self._faltan.get(llave, {})
            cuantas = sum(1 for f in fechas if f in en_fila)
        if cuantas and self._en_un_hilo:
            self._arrancar()
        return cuantas

    def _arrancar(self) -> None:
        with self._cerrojo:
            if self._hilo is None or not self._hilo.is_alive():
                self._hilo = threading.Thread(target=self._bucle, name="comparar", daemon=True)
                self._hilo.start()

    def _bucle(self) -> None:
        while True:
            with self._cerrojo:
                while not self._cola:
                    self._cerrojo.wait()
            self.procesar_uno()

    def procesar_uno(self) -> bool:
        """Lee lo primero de la fila. False si no había nada."""
        with self._cerrojo:
            if not self._cola:
                return False
            llave = self._cola[0]
            faltan = dict(self._faltan.get(llave, {}))
        tambo, fuente, clave = llave

        def guardar(fecha, dato):
            if fecha not in faltan:
                return
            guardar_dato(tambo, clave, fecha, dato, faltan[fecha], self._ruta)
            with self._cerrojo:
                self._faltan.get(llave, {}).pop(fecha, None)

        try:
            self._lectores[fuente](tambo, sorted(faltan, key=str), guardar)
            falla = None
        except Exception as exc:  # noqa: BLE001
            _log.warning("comparar: %s de %s: %s", fuente, tambo, exc)
            falla = str(exc)[:300] or type(exc).__name__
        with self._cerrojo:
            resto = self._faltan.get(llave, {})
            if falla is None and set(resto) - set(faltan):          # llegó otro pedido mientras se leía
                for f in faltan:
                    resto.pop(f, None)
                self._cola.rotate(-1)
            else:
                if falla is None and resto:
                    falla = "no se pudieron leer algunos días"
                if falla:
                    self._fallas[llave] = (falla, self._reloj())
                else:
                    self._fallas.pop(llave, None)
                self._faltan.pop(llave, None)
                self._cola.remove(llave)
        return True
