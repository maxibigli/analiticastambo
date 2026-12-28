# -*- coding: utf-8 -*-
"""Qué muestra el Dashboard de cada tambo (15/12/2026).

El CATÁLOGO dice qué se puede poner (números y gráficos de producción, rodeo, reproducción y sanidad), con qué formas de
dibujo y de qué pantalla de LactIA salen los datos. No calcula nada: cada dato es el mismo de la pantalla de origen, y
`templates/_dashboard.html` sabe leerlo (cada clave de acá tiene que tener su lector allá; lo comprueba
`tests/test_dashboard_js.py`).

Lo ELEGIDO es una lista ordenada por tambo, en `dashboard_config.json` (fuera de git, de cada instalación). Sin nada
guardado se ve lo de fábrica, que es lo que el Dashboard mostraba antes.

La PORTADA (28/12/2026) son los bloques de la pantalla, en orden: la leche del último día, «Para resolver», la leche por rodeo
y los indicadores. En el archivo, un tambo con la portada de fábrica sigue siendo solo la lista de tarjetas; con una propia es
`{"tarjetas": lista o null, "portada": lista}` (null = las de fábrica).
"""
import json
import os
import threading

import tablero
import tareas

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


# Los bloques de la pantalla. «indicadores» son las tarjetas elegidas: se mueve, pero no se quita (para eso se quitan las tarjetas).
VACAS_A_LA_VISTA = (0, 3, 5, 10)
BLOQUES = [
    {"clave": "dia", "nombre": "Leche del último día completo", "anchos": [2], "dibujos": ["columnas", "texto"]},
    {"clave": "tareas", "nombre": "Para resolver", "anchos": [1, 2], "vacas": list(VACAS_A_LA_VISTA)},
    {"clave": "rodeos", "nombre": "Leche por vaca en cada rodeo", "anchos": [1, 2]},
    {"clave": "indicadores", "nombre": "Indicadores del tambo", "anchos": [2], "fijo": True},
]
PORTADA_FABRICA = [
    {"clave": "dia", "ancho": 2, "dibujo": "columnas"},
    {"clave": "tareas", "ancho": 1, "vacas": 5, "ocultas": []},
    {"clave": "rodeos", "ancho": 1},
    {"clave": "indicadores", "ancho": 2},
]
# Las listas de «Para resolver». Se guardan las OCULTAS: una lista nueva de LactIA aparece sola en todos los tambos.
LISTAS_DE_TAREAS = [[k, t["titulo"]] for k, t in tareas.TAREAS.items()] + [
    ["mastitis", "Mastitis para revisar"], ["renguera", "Renguera para revisar"], ["mantenimiento", "Mantenimiento preventivo"], ["unidades", "Unidades de ordeño a revisar"]]


def _bloque(dato) -> dict:
    """Un bloque de la portada, validado. ValueError con el motivo."""
    clave = dato.get("clave") if isinstance(dato, dict) else None
    base = next((b for b in BLOQUES if b["clave"] == clave), None)
    if base is None:
        raise ValueError(f"No existe el bloque {clave!r}.")
    salida = dict(next(b for b in PORTADA_FABRICA if b["clave"] == clave))
    ancho = dato.get("ancho", salida["ancho"])
    if type(ancho) is not int or ancho not in base["anchos"]:
        raise ValueError(f"Ancho inválido en «{base['nombre']}».")
    salida["ancho"] = ancho
    if "dibujos" in base:
        salida["dibujo"] = dato.get("dibujo", salida["dibujo"])
        if salida["dibujo"] not in base["dibujos"]:
            raise ValueError(f"«{base['nombre']}» no se puede dibujar así.")
    if "vacas" in base:
        vacas, ocultas = dato.get("vacas", salida["vacas"]), dato.get("ocultas", [])
        if type(vacas) is not int or vacas not in base["vacas"]:
            raise ValueError(f"Cantidad de vacas inválida en «{base['nombre']}».")
        if not isinstance(ocultas, list):
            raise ValueError("Las listas ocultas tienen que venir en una lista.")
        # Una que ya no existe se saltea: puede venir de una versión anterior. El orden no importa.
        salida.update(vacas=vacas, ocultas=[k for k, _ in LISTAS_DE_TAREAS if k in ocultas])
    return salida


def _portada(datos) -> list:
    if not isinstance(datos, list) or len(datos) > len(BLOQUES):
        raise ValueError("La portada tiene que ser una lista de bloques.")
    bloques = [_bloque(b) for b in datos]
    claves = [b["clave"] for b in bloques]
    if len(set(claves)) != len(claves):
        raise ValueError("Hay un bloque repetido.")
    return bloques if "indicadores" in claves else bloques + [_bloque({"clave": "indicadores"})]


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


def _partes(guardado) -> tuple:
    """(tarjetas, portada) de lo guardado de un tambo; None = la de fábrica."""
    if isinstance(guardado, dict):
        lista, portada = guardado.get("tarjetas"), guardado.get("portada")
    else:
        lista, portada = guardado, None
    if portada is not None:
        try:
            portada = _portada(portada)
        except ValueError:
            portada = None
    return lista if isinstance(lista, list) else None, portada


def config_de(tambo: str) -> dict:
    """{tarjetas, portada, propio}. Lo guardado que ya no existe en el catálogo se saltea sin romper el resto."""
    try:
        guardado, portada = _partes(_leer().get(tambo))
    except (OSError, ValueError):
        guardado = portada = None
    resto = {"portada": portada or [_bloque(b) for b in PORTADA_FABRICA], "propio": guardado is not None or portada is not None}
    if guardado is None:
        return {"tarjetas": [dict(t) for t in FABRICA], **resto}
    permitidas = {c["clave"]: c for c in catalogo()}
    tarjetas = []
    for dato in guardado:
        try:
            tarjetas.append(_entrada(dato, permitidas))
        except ValueError:
            continue
    return {"tarjetas": tarjetas, **resto}


def guardar(tambo: str, tarjetas, sala: str | None = None, portada=None) -> dict:
    """Valida y guarda lo elegido de un tambo. Con `tarjetas=None` vuelve todo a lo de fábrica; sin `portada` queda la que había.
    Lo que es igual a lo de fábrica no se copia: así el tambo sigue lo de fábrica cuando cambie."""
    if portada is not None:
        portada = _portada(portada)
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
            if portada is None:
                portada = _partes(datos.get(tambo))[1]
            lista = None if tarjetas == FABRICA else tarjetas
            if portada is not None and portada != PORTADA_FABRICA:
                datos[tambo] = {"tarjetas": lista, "portada": portada}
            elif lista is not None:
                datos[tambo] = lista
            else:
                datos.pop(tambo, None)
        temporal = RUTA + ".tmp"
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1)
        os.replace(temporal, RUTA)
    return config_de(tambo)
