# -*- coding: utf-8 -*-
"""LactIA — rutas de «salud». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import sqlite3

from flask import jsonify, request
import auth
import caidas
import configuracion_tambo
import genetica
import herencia
import ia_analiticas
import ia_eventos
import podal
import problemas
import rebano
import salas
import salud
import salud_rcs_informe
import tambos

import app as nucleo


@nucleo.app.get("/api/salud/rcs_grupo")
@auth.requiere_rol("admin")
def api_salud_rcs_grupo():
    """Resumen de células somáticas (RCS) por rodeo: promedio del último
    control, cuántas superan 300.000 ahora y en el control previo, y cuántas
    son crónicas."""
    tambo = nucleo._tambo_del_request()
    sql = salud.sql_rcs_por_grupo(salas.de(tambo).sql_grupos())
    data, espera = nucleo._servir_cacheado(tambo, "salud_rcs_grupo", "Calculando RCS por rodeo…", sql)
    if espera:
        return espera
    idx = {c: i for i, c in enumerate(data["columns"])}
    # La base guarda el RCS en miles: se pasa a células/ml para mostrarlo.
    cel = lambda v: round(v * salud.RCS_A_CELULAS) if v is not None else None  # noqa: E731
    filas = []
    for r in data["rows"]:
        vacas = r[idx["vacas"]] or 0
        pct = lambda n: round(100 * n / vacas) if vacas else None  # noqa: E731
        filas.append({
            "grupo": r[idx["grupo"]], "vacas": vacas,
            "scc_promedio": cel(r[idx["scc_promedio"]]),
            "scc_maximo": cel(r[idx["scc_maximo"]]),
            "altas_ultimo": r[idx["altas_ultimo"]], "pct_altas_ultimo": pct(r[idx["altas_ultimo"]]),
            "altas_anterior": r[idx["altas_anterior"]], "pct_altas_anterior": pct(r[idx["altas_anterior"]]),
            "nuevas": r[idx["nuevas"]],
            "cronicas": r[idx["cronicas"]], "pct_cronicas": pct(r[idx["cronicas"]]),
        })
    return jsonify({"filas": filas, "umbral": salud.UMBRAL_RCS})


@nucleo.app.get("/api/salud/rcs_vacas")
@auth.requiere_rol("admin")
def api_salud_rcs_vacas():
    """Vacas con RCS por encima del umbral, separando las crónicas (altas en
    el último control Y en el anterior)."""
    tambo = nucleo._tambo_del_request()
    data, espera = nucleo._servir_cacheado(tambo, "salud_rcs_vacas", "Calculando vacas con RCS alto…",
                                    nucleo._sql_salud(tambo, salud.sql_rcs_vacas))
    if espera:
        return espera
    todas = [dict(zip(data["columns"], r)) for r in data["rows"]]
    for v in todas:  # la base guarda el RCS en miles
        for k in ("scc_ultimo", "scc_anterior"):
            if v.get(k) is not None:
                v[k] = round(v[k] * salud.RCS_A_CELULAS)
    return jsonify({
        "altas": todas,
        "cronicas": [v for v in todas if v.get("cronica")],
        "umbral": salud.UMBRAL_RCS,
    })


@nucleo.app.get("/api/salud/rcs_secas")
@auth.requiere_rol("admin")
def api_salud_rcs_secas():
    """Las vacas secas, con el último control que tuvieron antes de secarse (ver `salud.sql_rcs_secas`)."""
    tambo = nucleo._tambo_del_request()
    sql = salud.sql_rcs_secas(salas.de(tambo).sql_grupos(), rebano.del_tambo(tambo))
    data, espera = nucleo._servir_cacheado(tambo, "salud_rcs_secas", "Calculando las vacas secas…", sql)
    if espera:
        return espera
    return jsonify(salud.resumen_secas([dict(zip(data["columns"], r)) for r in data["rows"]]))


@nucleo.app.get("/api/salud/rcs_historico")
@auth.requiere_rol("admin")
def api_salud_rcs_historico():
    """RCS por control lechero y rodeo, últimos 36 meses (pestaña "Análisis de
    RCS"). Devuelve AGREGADOS (cantidad y suma), no promedios: el frontend
    promedia el rango de fechas que el usuario elija sin volver a la base, y
    un promedio de período es suma/cantidad, no un promedio de promedios. El
    rodeo es el del DÍA del control (ver salud.sql_rcs_historico)."""
    tambo = nucleo._tambo_del_request()
    filas, espera = _rcs_historico_filas(tambo)
    if espera:
        return espera
    return jsonify({"filas": filas, "umbral": salud.UMBRAL_RCS,
                    "bandas_del": {str(k): v for k, v in salud.BANDAS_DEL.items()},
                    "bandas_scc": {str(k): v for k, v in salud.BANDAS_SCC.items()}})


def _rcs_historico_filas(tambo: str):
    """(filas, None) o (None, respuesta_de_espera). Lo usan la pantalla "Análisis de
    RCS" y el informe del agente, para que los dos partan de los MISMOS agregados."""
    sql = salud.sql_rcs_historico(salas.de(tambo).sql_grupos())
    data, espera = nucleo._servir_cacheado(tambo, "salud_rcs_historico", "Calculando RCS histórico…", sql)
    if espera:
        return None, espera
    filas = []
    for r in data["rows"]:
        f = dict(zip(data["columns"], r))
        # la base guarda el RCS en miles de células/ml
        f["suma_scc"] = round(f["suma_scc"] * salud.RCS_A_CELULAS)
        f["maximo"] = round(f["maximo"] * salud.RCS_A_CELULAS) if f["maximo"] is not None else None
        filas.append(f)
    return filas, None


def _rcs_dinamica_filas(tambo: str):
    """Ídem `_rcs_historico_filas` para la dinámica entre controles consecutivos."""
    sql = salud.sql_rcs_dinamica(salas.de(tambo).sql_grupos())
    data, espera = nucleo._servir_cacheado(tambo, "salud_rcs_dinamica", "Calculando dinámica del RCS…", sql)
    if espera:
        return None, espera
    return [dict(zip(data["columns"], r)) for r in data["rows"]], None


@nucleo.app.get("/api/salud/rcs_informe")
@auth.requiere_rol("admin")
def api_salud_rcs_informe():
    """Informe de RCS de un período (por defecto, 90 días) con la leche que cuesta y su
    valor en pesos, armado en el servidor para el agente de IA. Es el mismo cálculo de
    la pestaña "Análisis de RCS" (ver salud_rcs_informe.py); la plata sale del precio de
    la leche de la planilla de precios del tambo, y si no está, no se inventa."""
    tambo = nucleo._tambo_del_request()
    filas, espera = _rcs_historico_filas(tambo)
    if espera:
        return espera
    din, espera = _rcs_dinamica_filas(tambo)
    if espera:
        return espera
    try:
        ref_max = int(request.args.get("ref_max") or 2)
    except ValueError:
        return jsonify({"error": "ref_max tiene que ser un número entero (1 o 2)."}), 400
    if ref_max not in (1, 2):
        return jsonify({"error": "ref_max tiene que ser 1 (hasta 100.000) o 2 (hasta 200.000)."}), 400
    desde, hasta = request.args.get("desde") or None, request.args.get("hasta") or None
    try:
        for v in (desde, hasta):
            if v:
                datetime.date.fromisoformat(v)
    except ValueError:
        return jsonify({"error": "Las fechas tienen que ser AAAA-MM-DD."}), 400
    try:
        pr = nucleo._precios_del_tambo(tambo)
        precio = pr.get("precio_litro")
        info = {"estimado": pr.get("leche_estimada"), "via": pr.get("leche_via"),
                "usd_litro": pr.get("leche_usd_litro"), "tipo_cambio": pr.get("tipo_cambio")}
    except Exception as exc:  # noqa: BLE001 - sin planilla legible no hay pesos, pero el resto sí
        nucleo._registrar("api_salud_rcs_informe", exc)
        precio, info = None, None
    return jsonify(salud_rcs_informe.armar(filas, din, desde, hasta, ref_max, precio, precio_info=info))


@nucleo.app.get("/api/salud/rcs_dinamica")
@auth.requiere_rol("admin")
def api_salud_rcs_dinamica():
    """Infecciones nuevas, curación y crónicas entre controles lecheros
    consecutivos, por rodeo (pestaña "Análisis de RCS"). Un renglón por
    (control, rodeo, tipo de par, estado anterior, estado actual) con la
    cantidad de vacas: el frontend arma las tasas de cualquier período sumando.
    Ver salud.sql_rcs_dinamica para qué es un par 'intra' y uno 'seco'."""
    tambo = nucleo._tambo_del_request()
    filas, espera = _rcs_dinamica_filas(tambo)
    if espera:
        return espera
    return jsonify({"filas": filas, "umbral": salud.UMBRAL_RCS,
                    "max_gap_intra_dias": salud.MAX_GAP_INTRA_DIAS})


@nucleo.app.get("/api/salud/conductividad")
@auth.requiere_rol("admin")
def api_salud_conductividad():
    """Conductividad promedio diaria por rodeo (vista del rebaño)."""
    tambo = nucleo._tambo_del_request()
    data, espera = nucleo._servir_cacheado(tambo, "salud_conductividad", "Calculando conductividad…",
                                    nucleo._sql_salud(tambo, salud.sql_conductividad_rebanio))
    if espera:
        return espera
    return jsonify({**data, "umbral": salud.COND_ALTA})


@nucleo.app.get("/api/salud/produccion_rodeo")
@auth.requiere_rol("admin")
def api_salud_produccion_rodeo():
    """Estadística de producción por rodeo con tendencias (día y semana)."""
    tambo = nucleo._tambo_del_request()
    data, espera = nucleo._servir_cacheado(tambo, "salud_produccion_rodeo", "Calculando producción por rodeo…",
                                    nucleo._sql_salud(tambo, salud.sql_produccion_por_rodeo))
    if espera:
        return espera
    return jsonify({"rodeos": salud.resumen_por_rodeo(data["columns"], data["rows"])})


@nucleo.app.get("/api/salud/caidas")
@auth.requiere_rol("admin")
def api_salud_caidas():
    """Vacas cuya producción cayó y qué tienen en común (ver caidas.py). La lectura de la base se guarda entera y
    `dias` y `umbral` se aplican al contestar: cambiarlos no vuelve a la base."""
    tambo = nucleo._tambo_del_request()
    try:
        dias, umbral = int(request.args.get("dias") or 3), int(request.args.get("umbral") or 15)
    except ValueError:
        dias = umbral = 0
    if dias not in (1, 3, 7) or not 5 <= umbral <= 60:
        return jsonify({"error": "Los días son 1, 3 o 7 y la caída va de 5 a 60 %."}), 400
    data, espera = nucleo._servir_cacheado(tambo, "salud_caidas", "Calculando caídas de producción…",
                                    nucleo._sql_salud(tambo, caidas.sql, nucleo._tiene_bcs_de(tambo)))
    if espera:
        return espera
    return jsonify(caidas.analizar(data["columns"], data["rows"], dias, umbral))


def _rengas_de(tambo: str) -> set | None:
    """Los números de vaca que marcan las cámaras de renguera (las propias y las de 🧠 IA). None = sin lecturas."""
    vacas, hay = set(), False
    try:
        if podal.historial(tambo, dias=podal.DIAS_REFERENCIA_DEFECTO):
            hay = True
            vacas.update(v["rp"] for v in podal.calcular_alertas(tambo, top=100000))
        ia = ia_analiticas.leer(tambo)[0]["analiticas"]["renguera"]
        if ia["habilitada"]:
            pasadas = ia_eventos.renguera(tambo, ia["parametros"])
            hay = hay or bool(pasadas["pasadas"])
            vacas.update(v["vaca"] for v in pasadas["a_revisar"])
    except (sqlite3.Error, OSError):
        nucleo.app.logger.warning("No se pudo leer la renguera de %s", tambo, exc_info=True)
    return vacas if hay else None


@nucleo.app.get("/api/salud/problemas")
@auth.requiere_rol("admin")
def api_salud_problemas():
    """El mapa de problemas (ver problemas.py): la misma lectura de la base que las caídas, más la curva de score."""
    tambo = nucleo._tambo_del_request()
    mensaje = "Armando el mapa de problemas…"
    con_bcs = nucleo._tiene_bcs_de(tambo)
    curvas = espera_curvas = None
    if con_bcs:
        curvas, espera_curvas = nucleo._servir_cacheado(tambo, "salud_bcs_curvas", mensaje, salud.SQL_BCS_CURVAS)
    data, espera = nucleo._servir_cacheado(tambo, "salud_caidas", mensaje, nucleo._sql_salud(tambo, caidas.sql, con_bcs))
    if espera:
        return espera
    if espera_curvas and espera_curvas[1] == 202:
        return espera_curvas
    filas_curva = [dict(zip(curvas["columns"], r)) for r in curvas["rows"]] if curvas else []
    return jsonify(problemas.analizar(data["columns"], data["rows"], filas_curva, _rengas_de(tambo),
                                       configuracion_tambo.config_de(tambo).get("bcs_tolerancia")))


TOP_ATENCION_MIN, TOP_ATENCION_MAX = 5, 300  # sanidad: rango razonable para el techo de pantalla


def _top_atencion_de(tambo: str) -> int:
    """Cuántas vacas listar en "Atención" (clásico y experimental). Configurable
    por tambo en ⚙ Configuración — NO cambia el índice, solo cuánto de la lista
    ya ordenada se muestra. Vacío/inválido = el valor de siempre (15)."""
    valor = configuracion_tambo.config_de(tambo).get("top_atencion")
    if not valor:
        return salud.TOP_ATENCION
    try:
        return max(TOP_ATENCION_MIN, min(TOP_ATENCION_MAX, int(valor)))
    except (TypeError, ValueError):
        return salud.TOP_ATENCION


@nucleo.app.get("/api/salud/atencion")
@auth.requiere_rol("admin")
def api_salud_atencion():
    """Vacas a revisar, ordenadas por un índice de atención PROPIO.

    OJO: no es el score del add-on Chi (ese se calcula dentro de su ejecutable
    y no queda en la base). Usa las mismas señales, con pesos definidos acá."""
    tambo = nucleo._tambo_del_request()
    data, espera = nucleo._servir_cacheado(tambo, "salud_atencion", "Calculando índice de atención…",
                                    nucleo._sql_salud(tambo, salud.sql_atencion_datos))
    if espera:
        return espera
    # Se calcula la lista COMPLETA y recién después se recorta al tope de
    # pantalla: el Resumen necesita "cuántas vacas tienen alguna señal" sobre
    # "cuántas se evaluaron" (un porcentaje real), y el tope solo dice cuántas
    # entran en pantalla -- 15 es un techo, no una medida.
    todas = salud.calcular_atencion(data["columns"], data["rows"], top=len(data["rows"]) or 1)
    return jsonify({"vacas": todas[:_top_atencion_de(tambo)],
                    "evaluadas": len(data["rows"]), "con_alerta": len(todas),
                    "estimacion_propia": True})


@nucleo.app.get("/api/salud/atencion_v2")
@auth.requiere_rol("admin")
def api_salud_atencion_v2():
    """Vacas a revisar según el índice EXPERIMENTAL multi-sistema (ubre /
    metabólico / general), en validación de campo. Se muestra en paralelo al
    índice clásico (/api/salud/atencion), no lo reemplaza: el backtest contra
    647 diagnósticos reales no mostró que supere al clásico, pero las señales
    que usa sí están validadas individualmente. Cada vaca trae sus "motivos"
    en texto para que el operario juzgue si la señal es válida en el campo.

    En sala convencional corre igual, solo que sin las dos señales propias
    del controlador de la rotativa (alarma de bajo rendimiento y de
    conductividad del equipo, ambas de CMSMilkYield) — el resto (caída de
    leche, conductividad de sesión, BCS) sale de tablas comunes a cualquier
    sala, ver salud.sql_atencion_v2. Lo mismo si esta base no tiene la cámara
    BCS instalada (`_tiene_bcs_de`): sigue andando con lo que sí tiene."""
    tambo = nucleo._tambo_del_request()
    con_alarmas = tambos.tipo_sala(tambo) == "rotativa"
    con_bcs = nucleo._tiene_bcs_de(tambo)
    data, espera = nucleo._servir_cacheado(tambo, "salud_atencion_v2", "Calculando índice experimental…",
                                    nucleo._sql_salud(tambo, salud.sql_atencion_v2, con_alarmas, con_bcs))
    if espera:
        return espera
    # El riesgo heredado se inyecta como función (no se importa dentro de
    # salud.py) para no acoplar el motor del índice ni a la lectura del Excel
    # de toros ni a esta consulta — mismo criterio que `ocupacion_fn`.
    # Mitad padre (catálogo genético) + mitad madre (su historia clínica).
    madres = nucleo._historia_madres(tambo)
    rutas_gen = configuracion_tambo.rutas_toros(tambo)
    buscar_toro = genetica.buscador(rutas_gen)
    todas = salud.calcular_atencion_v2(
        data["columns"], data["rows"], top=len(data["rows"]) or 1,
        genetica_fn=lambda p, m: herencia.de(buscar_toro, madres, p, m))
    fichas = todas[:_top_atencion_de(tambo)]   # tope de pantalla; el total va aparte (ver arriba)
    gen = genetica.resumen(rutas_gen)
    return jsonify({"vacas": fichas, "evaluadas": len(data["rows"]), "con_alerta": len(todas),
                    "experimental": True,
                    "incluye_alarmas_equipo": con_alarmas,
                    "genetica": {
                        "toros": gen["toros"], "con_riesgo": gen["con_riesgo"],
                        "peso": salud.PESO_GENETICA,
                        "escala": gen["escala"], "error": gen["error"],
                    }})


@nucleo.app.get("/api/salud/bcs_vacas")
@auth.requiere_rol("admin")
def api_salud_bcs_vacas():
    """Última lectura de condición corporal (BCS, cámara DeLaval) de cada
    vaca, con su DEL y estado reproductivo — para el gráfico DEL-vs-score y
    la lista de vacas fuera de rango. Cada vaca se anota acá con SU objetivo y
    sus límites, según su DEL y la curva que DelPro tiene cargada para su raza
    (ver `salud.evaluar_bcs`) — el frontend no decide el rango, solo lo pinta.
    El filtrado por estado reproductivo lo sigue haciendo el frontend."""
    tambo = nucleo._tambo_del_request()
    mensaje = "Calculando condición corporal…"
    # La curva se pide junto con las vacas, para no sumar una vuelta de espera.
    curvas, espera_curvas = nucleo._servir_cacheado(tambo, "salud_bcs_curvas", mensaje, salud.SQL_BCS_CURVAS)
    data, espera = nucleo._servir_cacheado(tambo, "salud_bcs_vacas", mensaje,
                                    salud.sql_bcs_vacas(salas.de(tambo).sql_grupos()))
    if espera:
        return espera
    # Mientras la curva se está leyendo se espera; solo una base SIN esas tablas usa la de referencia.
    if espera_curvas and espera_curvas[1] == 202:
        return espera_curvas
    vacas = [dict(zip(data["columns"], r)) for r in data["rows"]]
    filas_curva = [dict(zip(curvas["columns"], r)) for r in curvas["rows"]] if curvas else []
    return jsonify(salud.evaluar_bcs(vacas, filas_curva, configuracion_tambo.config_de(tambo).get("bcs_tolerancia")))


@nucleo.app.post("/api/salud/bcs_tolerancia")
@auth.requiere_rol("admin")
def api_salud_bcs_tolerancia():
    """Guarda el ± del score corporal de este tambo (`tolerancia` en null = volver a los límites de DelPro). Lo usan
    Condición corporal, el Resumen y el Mapa de problemas. No toca lo leído de la base: se aplica al contestar."""
    tambo = nucleo._tambo_del_request()
    datos = request.json
    if not isinstance(datos, dict) or "tolerancia" not in datos:
        return jsonify({"error": "Falta la tolerancia."}), 400
    try:
        cfg = configuracion_tambo.guardar(tambo, {"bcs_tolerancia": datos["tolerancia"]})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"tolerancia": cfg["bcs_tolerancia"]})
