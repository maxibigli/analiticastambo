# -*- coding: utf-8 -*-
"""De dónde salen la grasa, la proteína y la lactosa de la conversión (pedido del tambo, 07/12/2026).

Tres fuentes:
  * `control`  el control lechero de DelPro, medido vaca por vaca (es lo de siempre).
  * `usina`    lo que informa la usina (La Serenísima, o la planilla cargada) de cada entrega: el mismo análisis para todas las vacas.
  * `manual`   lo cargado a mano en ⚙ Configuración › Alimentación: también igual para todas.

El tambo elige cuál va primero y, si a esa le falta el dato, se prueba con las otras. Que no haya ninguna NUNCA deja el
análisis vacío: la materia seca, la leche, el costo y los litros libres salen igual (ver `alimentacion.analizar`).

Módulo puro: no consulta nada, ni base ni red.
"""
import datetime

FUENTES = ("control", "usina", "manual")
_ORDEN = {"control": ("control", "usina", "manual"),
          "usina": ("usina", "control", "manual"),
          "manual": ("manual", "control", "usina")}
# Cómo se dice el origen detrás de «grasa y proteína …».
FRASES = {"control": "del control lechero", "usina": "de la usina", "manual": "cargadas a mano"}


def _numero(valor):
    """El número si es mayor que cero; si no, None (un 0 o un vacío es un dato que falta)."""
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _fecha(texto):
    """«5/11/2026» (como la escribe La Serenísima) → date. None si no se entiende."""
    try:
        dia, mes, anio = str(texto).split()[0].split("/")
        return datetime.date(int(anio), int(mes), int(dia))
    except (ValueError, IndexError):
        return None


def _con_analisis(entregas) -> list:
    """Las entregas que traen fecha, litros, grasa y proteína: [(fecha, litros, grasa, proteina, lactosa o None)]."""
    salida = []
    for e in entregas or []:
        fecha, litros = _fecha(e.get("fecha")), _numero(e.get("litros"))
        grasa, proteina = _numero(e.get("grasa")), _numero(e.get("proteinas"))
        if fecha and litros and grasa and proteina:
            salida.append((fecha, litros, grasa, proteina, _numero(e.get("lactosa"))))
    return salida


def _promediar(filas: list) -> dict:
    """El promedio de esas entregas pesado por sus litros (un camión de 30.000 L pesa más que uno de 5.000)."""
    def pesado(filas, columna):
        litros = sum(f[1] for f in filas)
        return round(sum(f[1] * f[columna] for f in filas) / litros, 3) if litros else None

    return {
        "grasa": pesado(filas, 2), "proteina": pesado(filas, 3),
        "lactosa": pesado([f for f in filas if f[4]], 4),          # solo las entregas que la traen
        "entregas": len(filas), "litros": round(sum(f[1] for f in filas)),
        "desde": min(f[0] for f in filas).isoformat(), "hasta": max(f[0] for f in filas).isoformat(),
    }


def de_la_usina(entregas, desde: datetime.date = None, hasta: datetime.date = None):
    """La composición del período según la usina, o None si no hay ninguna entrega con análisis.

    La Serenísima publica con días de demora y solo muestra dos meses: si en el período no hay ninguna entrega se usan
    las que haya, y se dice (`fuera_del_periodo`)."""
    filas = _con_analisis(entregas)
    if not filas:
        return None
    dentro = [f for f in filas if (desde is None or f[0] >= desde) and (hasta is None or f[0] <= hasta)]
    if not dentro:                       # las más recientes: una planilla puede tener años
        limite = max(f[0] for f in filas) - datetime.timedelta(days=62)
        filas = [f for f in filas if f[0] > limite]
    return {**_promediar(dentro or filas), "fuera_del_periodo": not dentro}


def usina_por_mes(entregas) -> dict:
    """{"AAAA-MM": composición} con las entregas de cada mes: un mes nunca usa las de otro."""
    meses = {}
    for fila in _con_analisis(entregas):
        meses.setdefault(fila[0].strftime("%Y-%m"), []).append(fila)
    return {mes: _promediar(filas) for mes, filas in meses.items()}


def a_mano(cfg: dict):
    """Lo cargado en ⚙ Configuración. Hacen falta la grasa y la proteína; la lactosa es opcional."""
    grasa, proteina = _numero(cfg.get("solidos_grasa")), _numero(cfg.get("solidos_proteina"))
    if not grasa or not proteina:
        return None
    return {"grasa": grasa, "proteina": proteina, "lactosa": _numero(cfg.get("solidos_lactosa"))}


def elegir(composicion: dict, del_control=None):
    """(valores, fuente) de la primera fuente que tenga dato, empezando por la elegida; (None, None) si ninguna.

    `composicion`: {"fuente", "usina", "manual"}. `del_control`: lo que haya del control lechero para ESTA vaca,
    grupo o mes (None o vacío si no hay)."""
    comp = composicion or {}
    hay = {"control": del_control, "usina": comp.get("usina"), "manual": comp.get("manual")}
    for fuente in _ORDEN.get(comp.get("fuente")) or _ORDEN["control"]:
        if hay[fuente]:
            return hay[fuente], fuente
    return None, None


def preparar(cfg: dict, entregas, desde: datetime.date = None, hasta: datetime.date = None, sin_usina: str = None) -> dict:
    """Lo que necesita `alimentacion.analizar`: la fuente elegida y lo que hay de la usina y cargado a mano.
    `sin_usina`: por qué no se pudieron leer las entregas, si se sabe."""
    usina = de_la_usina(entregas, desde, hasta)
    return {"fuente": cfg.get("solidos_fuente") or "control", "usina": usina, "manual": a_mano(cfg),
            "sin_usina": None if usina else (sin_usina or "La usina no informó grasa y proteína de ninguna entrega.")}


def preparar_historia(cfg: dict, entregas, sin_usina: str = None) -> dict:
    """Lo mismo para `conversion_historica.armar`, con la usina mes por mes."""
    por_mes = usina_por_mes(entregas)
    return {"fuente": cfg.get("solidos_fuente") or "control", "usina_por_mes": por_mes, "manual": a_mano(cfg),
            "sin_usina": None if por_mes else (sin_usina or "La usina no informó grasa y proteína de ninguna entrega.")}
