# -*- coding: utf-8 -*-
"""Qué muestra el Dashboard de cada tambo (15/12/2026).

El CATÁLOGO dice qué se puede poner (números y gráficos de producción, rodeo, reproducción y sanidad), con qué formas de
dibujo y de qué pantalla de LactIA salen los datos. No calcula nada: cada dato es el mismo de la pantalla de origen, y
`templates/_dashboard.html` sabe leerlo (cada clave de acá tiene que tener su lector allá; lo comprueba
`tests/test_dashboard_js.py`).

Lo ELEGIDO es una lista ordenada por tambo, en `dashboard_config.json` (fuera de git, de cada instalación). Sin nada
guardado se ve lo de fábrica, que es lo que el Dashboard mostraba antes.
"""
import json
import os
import threading

import tablero

RUTA = os.path.join(os.path.dirname(__file__), "dashboard_config.json")
_lock = threading.Lock()

MAXIMO = 60
ANCHOS = (1, 2, 3)

AREAS = [["produccion", "Producción"], ["reproduccion", "Reproducción"], ["rodeo", "Rodeo"],
         ["sanidad", "Sanidad"], ["tablero", "Indicadores del Tablero"]]


def _numero(clave, area, nombre, tipos, ayuda=""):
    return {"clave": clave, "area": area, "nombre": nombre, "forma": "numero", "tipos": tipos, "tipo": tipos[0],
            "ancho": 1, "periodos": [], "periodo": None, "ayuda": ayuda}


def _grafico(clave, area, nombre, tipos, periodos=(), ayuda=""):
    return {"clave": clave, "area": area, "nombre": nombre, "forma": "grafico", "tipos": tipos, "tipo": tipos[0],
            "ancho": 1, "periodos": list(periodos), "periodo": periodos[-1] if periodos else None, "ayuda": ayuda}


_TEND = ["tendencia", "numero"]
_PCT = ["anillo", "numero"]

CATALOGO = [
    _numero("kg_dia", "produccion", "Producción del día", _TEND),
    _numero("prom_vaca", "produccion", "Promedio por vaca", _TEND),
    _numero("vacas_ordenadas", "produccion", "Vacas ordeñadas", _TEND),
    _numero("sin_identificar", "produccion", "Sin identificar", ["tendencia", "numero", "anillo"],
            "Leche del día que no quedó a nombre de ninguna vaca."),
    _numero("ordenos", "produccion", "Ordeños del día", ["numero"]),
    _numero("rodeo_activo", "rodeo", "Rodeo activo", ["numero"]),
    _numero("vacas_ordeno", "rodeo", "Vacas en ordeño (no secas)", ["numero"]),
    _numero("vacas_secas", "rodeo", "Vacas secas", ["numero"]),
    _numero("dim", "rodeo", "Días en ordeño", ["numero"], "DIM promedio del rodeo."),
    _numero("prenez_novillas", "reproduccion", "Novillas preñadas", ["numero", "anillo"]),
    _numero("prenez_vacas", "reproduccion", "Vacas preñadas", ["numero", "anillo"]),
    _numero("prenadas", "reproduccion", "Animales preñados", ["numero"]),
    _numero("pct_vacias", "reproduccion", "Vacías", _PCT),
    _numero("tasa_prenez", "reproduccion", "Tasa de preñez", ["tendencia", "numero", "anillo"],
            "Del último año, sin los dos últimos meses (todavía faltan chequeos)."),
    _numero("concepcion", "reproduccion", "Concepción", ["tendencia", "numero", "anillo"],
            "Preñadas sobre inseminadas, sin los dos últimos meses."),
    _numero("servicio", "reproduccion", "Tasa de servicio", ["tendencia", "numero", "anillo"],
            "Inseminadas sobre aptas, sin los dos últimos meses."),
    _numero("abortos", "reproduccion", "Abortos sobre preñeces", _PCT),
    _numero("partos_prox", "reproduccion", "Partos del mes que viene", ["numero"]),
    _numero("secados_prox", "reproduccion", "Secados del mes que viene", ["numero"]),

    _grafico("g_prod_30d", "produccion", "Producción de leche", ["area", "linea", "barras", "tabla"], (7, 14, 30)),
    _grafico("g_prod_resumen", "produccion", "Litros y promedio por vaca, por día", ["combinado", "linea", "tabla"]),
    _grafico("g_prom_vaca", "produccion", "Promedio por vaca, por día", ["barras", "area", "linea", "tabla"]),
    _grafico("g_sin_identificar", "produccion", "Leche sin identificar, por día", ["barras", "linea", "tabla"]),
    _grafico("g_ranking", "produccion", "Producción media por rodeo", ["ranking", "barras", "barras_h", "radar", "tabla"]),
    _grafico("g_grupos_30d", "produccion", "Evolución por rodeo (kg/vaca)", ["linea", "area", "barras", "tabla"], (7, 14, 30)),
    _grafico("g_del", "produccion", "Producción según días en leche", ["barras", "linea", "radar", "tabla"]),
    _grafico("g_duraciones", "produccion", "Duración de los ordeños", ["barras", "apiladas", "linea", "tabla"]),
    _grafico("g_vacas_rodeo", "rodeo", "Vacas en ordeño por rodeo", ["barras_h", "barras", "dona", "tabla"]),
    _grafico("g_composicion", "rodeo", "Composición del rodeo", ["dona", "torta", "barras_h", "tabla"]),
    _grafico("g_repro_estado", "reproduccion", "Estado reproductivo del rodeo",
             ["dona", "torta", "barras_h", "polar", "tabla"]),
    _grafico("g_tasa_prenez", "reproduccion", "Preñez, servicio y concepción por mes", ["linea", "barras", "tabla"]),
    _grafico("g_servicios", "reproduccion", "Inseminadas y preñadas por mes", ["barras", "linea", "tabla"]),
    _grafico("g_partos", "reproduccion", "Partos y secados proyectados", ["barras", "linea", "tabla"]),
    _grafico("g_vo_proy", "reproduccion", "Vacas en ordeño proyectadas", ["area", "linea", "barras", "tabla"]),
    _grafico("g_rcs", "sanidad", "Células somáticas (promedio por control)", ["linea", "area", "barras", "tabla"]),
    _grafico("g_rcs_altas", "sanidad", "Vacas con RCS alto (por control)", ["area", "linea", "barras", "tabla"]),
]

PREFIJO_TABLERO = "tab:"


def catalogo(sala: str | None = None) -> list:
    """El catálogo más los indicadores del Tablero que corresponden a esa sala (cada uno es una tarjeta posible)."""
    del_tablero = [_numero(PREFIJO_TABLERO + i["clave"], "tablero", i["nombre"], ["numero"], i.get("ayuda", ""))
                   for i in tablero.INDICADORES if tablero.aplica(i, sala)]
    return [dict(c) for c in CATALOGO] + del_tablero


def _elegida(clave, tipo=None, ancho=1, periodo=None):
    base = next(c for c in CATALOGO if c["clave"] == clave)
    return {"clave": clave, "tipo": tipo or base["tipo"], "ancho": ancho,
            "periodo": periodo if periodo is not None else base["periodo"]}


FABRICA = [_elegida(c) for c in (
    "kg_dia", "prom_vaca", "vacas_ordenadas", "sin_identificar", "rodeo_activo", "prenez_novillas", "prenez_vacas",
    "dim", "g_prod_30d", "g_repro_estado", "g_prod_resumen", "g_ranking", "g_duraciones", "g_grupos_30d")]

# Puntos de partida para armar el propio, no perfiles que queden atados: al aplicarlos se guarda la lista.
MODELOS = [
    {"clave": "fabrica", "nombre": "De fábrica", "tarjetas": FABRICA},
    {"clave": "produccion", "nombre": "Producción", "tarjetas": [_elegida(c) for c in (
        "kg_dia", "prom_vaca", "vacas_ordenadas", "sin_identificar", "g_prod_30d", "g_prod_resumen", "g_ranking",
        "g_grupos_30d", "g_del", "g_vacas_rodeo", "g_duraciones")]},
    {"clave": "reproduccion", "nombre": "Reproducción", "tarjetas": [_elegida(c) for c in (
        "tasa_prenez", "concepcion", "servicio", "abortos", "prenez_vacas", "pct_vacias", "partos_prox",
        "secados_prox", "g_tasa_prenez", "g_servicios", "g_repro_estado", "g_partos", "g_vo_proy")]},
]


def _entrada(dato, permitidas: dict) -> dict:
    """Una tarjeta elegida, validada contra el catálogo. ValueError con el motivo."""
    if not isinstance(dato, dict):
        raise ValueError("Cada tarjeta tiene que ser un objeto.")
    clave = dato.get("clave")
    base = permitidas.get(clave) if isinstance(clave, str) else None
    if base is None:
        raise ValueError(f"No existe la tarjeta {clave!r}.")
    tipo = dato.get("tipo") or base["tipo"]
    if tipo not in base["tipos"]:
        raise ValueError(f"«{base['nombre']}» no se puede dibujar como {tipo!r}.")
    ancho = dato.get("ancho", 1)
    if type(ancho) is not int or ancho not in ANCHOS:
        raise ValueError(f"Ancho inválido en «{base['nombre']}».")
    periodo = dato.get("periodo")
    if not base["periodos"]:
        periodo = None
    elif periodo is None:
        periodo = base["periodo"]
    elif type(periodo) is not int or periodo not in base["periodos"]:
        raise ValueError(f"Período inválido en «{base['nombre']}».")
    return {"clave": clave, "tipo": tipo, "ancho": ancho, "periodo": periodo}


def _leer() -> dict:
    """Todo el archivo. Sin archivo, vacío; dañado, ValueError (para no pisarlo al guardar)."""
    try:
        with open(RUTA, encoding="utf-8") as f:
            datos = json.load(f)
    except FileNotFoundError:
        return {}
    if not isinstance(datos, dict):
        raise ValueError("dashboard_config.json no tiene la forma esperada.")
    return datos


def config_de(tambo: str) -> dict:
    """{tarjetas, propio}. Lo guardado que ya no existe en el catálogo se saltea sin romper el resto."""
    try:
        guardado = _leer().get(tambo)
    except (OSError, ValueError):
        guardado = None
    if not isinstance(guardado, list):
        return {"tarjetas": [dict(t) for t in FABRICA], "propio": False}
    permitidas = {c["clave"]: c for c in catalogo()}
    tarjetas = []
    for dato in guardado:
        try:
            tarjetas.append(_entrada(dato, permitidas))
        except ValueError:
            continue
    return {"tarjetas": tarjetas, "propio": True}


def guardar(tambo: str, tarjetas, sala: str | None = None) -> dict:
    """Valida y guarda la lista de un tambo. Con `tarjetas=None` vuelve a lo de fábrica."""
    if tarjetas is not None:
        if not isinstance(tarjetas, list) or len(tarjetas) > MAXIMO:
            raise ValueError(f"Se espera una lista de hasta {MAXIMO} tarjetas.")
        permitidas = {c["clave"]: c for c in catalogo(sala)}
        tarjetas = [_entrada(t, permitidas) for t in tarjetas]
        if len({t["clave"] for t in tarjetas}) != len(tarjetas):
            raise ValueError("Hay una tarjeta repetida.")
    with _lock:
        try:
            datos = _leer()
        except (OSError, ValueError) as e:
            raise ValueError(f"No se puede leer dashboard_config.json: no se guardó nada ({e}).") from e
        if tarjetas is None:
            datos.pop(tambo, None)
        else:
            datos[tambo] = tarjetas
        temporal = RUTA + ".tmp"
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1)
        os.replace(temporal, RUTA)
    return config_de(tambo)
