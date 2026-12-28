# -*- coding: utf-8 -*-
"""LactIA — rutas de «dashboard». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import sqlite3
import threading

from flask import jsonify, request
from tareas import TAREAS
import auth
import dashboard_config
import db
import dia_tambo
import ia_analiticas
import ia_eventos
import produccion
import rebano
import reporte_repro
import resumen
import rutina
import salas
import salud
import tablero
import tambos
import tareas
import unidades
import unidades_config

import app as nucleo


def _refresh_resumen_animales_async(tambo: str):
    key = nucleo._clave(tambo, "__resumen_animales__")

    def calcular():
        nucleo._calcular_resumen_animales(tambo)

    nucleo._de_fondo(key, calcular)


def _refresh_resumen_grupo_async(tambo: str):
    key = nucleo._clave(tambo, "__resumen_grupo__")

    def calcular():
        nucleo._calcular_resumen_grupo(tambo)

    nucleo._de_fondo(key, calcular)


_calentando_tablero = set()


def _calentar_tablero(tambo: str, faltan: set):
    """Calcula en segundo plano lo que le falta o se le venció al Tablero (ver `_poner_al_dia`), de a un
    pedido por tambo.

    Sin esto el tablero solo LEE cachés: si nadie abría cada pantalla, las
    tarjetas se quedaban en «calculando» para siempre (o con el número de la
    primera vez) y el reintento del frontend giraba en falso.
    """
    with nucleo._cache_lock:
        if tambo in _calentando_tablero:
            return
        _calentando_tablero.add(tambo)

    def worker():
        try:
            nucleo._poner_al_dia(tambo, faltan)
        finally:
            with nucleo._cache_lock:
                _calentando_tablero.discard(tambo)

    threading.Thread(target=worker, daemon=True).start()


@nucleo.app.get("/api/tablero")
@auth.requiere_rol("admin")
def api_tablero():
    """Tablero de Diagnóstico: los indicadores del tambo con su semáforo."""
    tambo = nucleo._tambo_del_request()
    try:
        valores = nucleo._valores_tablero(tambo)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    # Cada valor que se pudo leer queda guardado con su fecha y hora: es lo que
    # permite que el tablero siga sirviendo cuando el servidor no está.
    try:
        tablero.guardar_lecturas(tambo, valores)
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("api_tablero", exc)
        pass            # no poder guardar el histórico no puede romper la respuesta

    caida = nucleo._base_responde(tambo)
    # Lo que falta o venció se manda a calcular en segundo plano. Sin esto el
    # tablero solo leía cachés: las tarjetas se quedaban en «calculando» hasta
    # que alguien abriera cada pantalla a mano, o con el número de la primera
    # vez. Las apagadas no se calculan. Con la base caída no se dispara nada:
    # no hay con qué calcular y solo se acumularían timeouts.
    config = tablero.config_de(tambo)
    faltan = {c for c, v in valores.items()
              if (config.get(c) or {}).get("activo") is not False
              and (v.get("vencido") or (v.get("valor") is None and v.get("calculando")))}
    if faltan and not caida:
        try:
            _calentar_tablero(tambo, faltan)
        except Exception as exc:  # noqa: BLE001
            nucleo._registrar("api_tablero", exc)
            pass

    return jsonify(tablero.armar(valores, config,
                                  lecturas=tablero.lecturas_de(tambo),
                                  base_caida=caida, sala=tambos.tipo_sala(tambo)))


@nucleo.app.get("/api/tablero/config")
@auth.requiere_rol("admin")
def api_tablero_config():
    tambo = nucleo._tambo_del_request()
    return jsonify({"config": tablero.config_de(tambo),
                    "catalogo": tablero.catalogo(tambos.tipo_sala(tambo))})


@nucleo.app.post("/api/tablero/config")
@auth.requiere_rol("admin")
def api_tablero_guardar():
    tambo = nucleo._tambo_del_request()
    datos = request.json or {}
    try:
        if datos.get("restablecer"):
            cfg = tablero.restablecer(tambo, datos.get("clave"))
        else:
            cfg = tablero.guardar(tambo, datos.get("umbrales") or {})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"config": cfg, "catalogo": tablero.catalogo(tambos.tipo_sala(tambo))})


@nucleo.app.post("/api/tablero/config/probar_resumen")
@auth.requiere_rol("admin")
def api_tablero_probar_resumen():
    """Manda el resumen del Tablero (los indicadores tildados en "📲 Resumen")
    ya mismo, por los canales activos — sin esperar al horario configurado
    (⚙ Configuración › 🔔 Alertas). Mismo criterio que /api/alertas/probar."""
    tambo = nucleo._tambo_del_request()
    valores = nucleo._valores_tablero(tambo)
    armado = tablero.armar(valores, tablero.config_de(tambo), lecturas=tablero.lecturas_de(tambo),
                           sala=tambos.tipo_sala(tambo))
    texto = tablero.texto_resumen(armado, nombre_tambo=tambos.nombre_de(tambo))
    if not texto:
        return jsonify({"error": "No tildaste ningún indicador en la columna «Resumen»."}), 400
    html = tablero.html_resumen(armado, nombre_tambo=tambos.nombre_de(tambo))
    try:
        nucleo._enviar_resumen_a_canales_activos(texto, html)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True})


@nucleo.app.get("/api/dashboard")
@auth.requiere_rol("admin")
def dashboard():
    # El dashboard sirve exclusivamente desde el caché precalentado, así nunca
    # queda bloqueado detrás de una consulta pesada. Lo vencido se sirve igual y
    # se recalcula en segundo plano; lo que todavía no está responde 202 y el
    # frontend reintenta.
    tambo = nucleo._tambo_del_request()
    kpis = nucleo._kpis(tambo)
    prod, prod_fresca = nucleo._cache_get(nucleo._clave(tambo, "produccion_30d"), allow_stale=True)
    repro, repro_fresca = nucleo._cache_get(nucleo._clave(tambo, "estado_reproductivo"), allow_stale=True)
    # También cubre lo que el warmup haya dejado sin cargar (p. ej. por un timeout).
    if not prod_fresca:
        nucleo._refresh_async(tambo, "produccion_30d")
    if not repro_fresca:
        nucleo._refresh_async(tambo, "estado_reproductivo")
    if kpis is None or prod is None or repro is None:
        partes = {"__kpis__": kpis, "produccion_30d": prod, "estado_reproductivo": repro}
        fallo = next((f for f in (nucleo._fallo_de(nucleo._clave(tambo, c)) for c, dato in partes.items() if dato is None) if f), None)
        if fallo:
            return jsonify({"error": fallo}), 503
        listos = sum(dato is not None for dato in partes.values())
        return jsonify({
            "calentando": True,
            "progreso": f"{listos}/3",
            "mensaje": "Cargando datos por primera vez (SQL Server Express con poca "
                       "memoria)…",
        }), 202
    return jsonify({"kpis": kpis, "produccion": prod, "reproduccion": repro})


def _respuesta_dashboard(tambo: str, config: dict):
    sala = tambos.tipo_sala(tambo)
    return jsonify({**config, "catalogo": dashboard_config.catalogo(sala), "areas": dashboard_config.AREAS,
                    "modelos": dashboard_config.MODELOS, "bloques": dashboard_config.BLOQUES,
                    "portada_fabrica": dashboard_config.PORTADA_FABRICA, "listas_tareas": dashboard_config.LISTAS_DE_TAREAS, "tambo": tambo, "nombre": tambos.nombre_de(tambo)})


@nucleo.app.get("/api/dashboard/config")
@auth.requiere_rol("admin")
def api_dashboard_config():
    """Qué muestra el Dashboard de este tambo y qué se puede poner (ver `dashboard_config.py`)."""
    tambo = nucleo._tambo_del_request()
    return _respuesta_dashboard(tambo, dashboard_config.config_de(tambo))


@nucleo.app.post("/api/dashboard/config")
@auth.requiere_rol("admin")
def api_dashboard_config_guardar():
    tambo = nucleo._tambo_del_request()
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict) or not (datos.get("restablecer") is True or isinstance(datos.get("tarjetas"), list)):
        return jsonify({"error": "Falta la lista de tarjetas."}), 400
    try:
        config = dashboard_config.guardar(
            tambo, None if datos.get("restablecer") is True else datos["tarjetas"], sala=tambos.tipo_sala(tambo),
            portada=datos.get("portada"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError:
        return jsonify({"error": "No se pudo escribir la configuración del Dashboard."}), 500
    return _respuesta_dashboard(tambo, config)


@nucleo.app.get("/api/resumen/produccion")
@auth.requiere_rol("admin")
def api_resumen_produccion():
    """Producción diaria (últimos días) + KPIs de ayer con su variación vs. el
    día anterior, réplica del resumen diario de producción del home de DelPro."""
    tambo = nucleo._tambo_del_request()
    data = nucleo._run_consulta("resumen_produccion_diaria", tambo)
    idx = {c: i for i, c in enumerate(data["columns"])}
    filas = [dict(zip(data["columns"], r)) for r in data["rows"]]
    filas = filas[-(resumen.PRODUCCION_DIAS + 1):]  # margen -> últimos N+1 días completos
    for f in filas:
        f["promedio_kg"] = round((f["kg_total"] - (f["kg_desconocida"] or 0)) / f["vacas_ordenadas"], 1) if f["vacas_ordenadas"] else None
    dias = filas[-resumen.PRODUCCION_DIAS:]
    ayer = filas[-1] if filas else None
    anteayer = filas[-2] if len(filas) > 1 else None

    def _variacion(campo):
        if not ayer or not anteayer or anteayer.get(campo) in (None, 0):
            return None
        return round(ayer[campo] - anteayer[campo], 1)

    return jsonify({
        "dias": dias,
        "ayer": ayer,
        "variacion": {
            "kg_total": _variacion("kg_total"), "kg_desconocida": _variacion("kg_desconocida"),
            "promedio_kg": _variacion("promedio_kg"), "vacas_ordenadas": _variacion("vacas_ordenadas"),
        } if ayer else None,
    })


@nucleo.app.get("/api/resumen/animales")
@auth.requiere_rol("admin")
def api_resumen_animales():
    """Composición del rodeo (vacas en ordeño/secas, novillas preñadas/sin
    preñar) + indicadores de reproducción, réplica del donut del home de
    DelPro. Las categorías se infieren de LactationNumber/IsDryingOff/
    IsPregnant (DDM no tiene un campo explícito 'novilla'/'vaca')."""
    tambo = nucleo._tambo_del_request()
    key = nucleo._clave(tambo, "__resumen_animales__")
    data, fresh = nucleo._cache_get(key, allow_stale=True)
    if data is None:
        _refresh_resumen_animales_async(tambo)
        return nucleo._esperando(key, "Calculando composición del rodeo…")
    if not fresh:
        _refresh_resumen_animales_async(tambo)

    vacas_total = data.get("vacas_total") or 0
    novillas_total = data.get("novillas_total") or 0
    pct = lambda num, den: round(100 * num / den, 1) if den else None  # noqa: E731
    return jsonify({
        **data,
        "pct_novillas_prenadas": pct(data.get("novillas_prenadas"), novillas_total),
        "pct_vacas_prenadas": pct(data.get("vacas_prenadas"), vacas_total),
    })


def _refresh_duraciones_directo_async(tambo: str):
    """Para salas que SÍ tienen la duración de cada sesión medida en una tabla
    propia (convencional: `ParlorHistoricalData`) en vez de tener que
    reconstruirla desde visitas individuales (`rutina.py`, solo la rotativa).
    Ver `salas.de(tambo).sql_duraciones_dia`."""
    key = nucleo._clave(tambo, "resumen_duraciones_directo")

    def calcular():
        sala = salas.de(tambo)
        data = db.run_query(sala.sql_duraciones_dia(resumen.PRODUCCION_DIAS),
                            tambo=tambo, max_rows=500)
        filas = [{"fecha": r[0], "sesion": r[1], "duracion_min": r[2]} for r in data["rows"]]
        nucleo._cache_set(key, sala.armar_duraciones(filas, resumen.PRODUCCION_DIAS))

    nucleo._de_fondo(key, calcular)


@nucleo.app.get("/api/resumen/duraciones")
@auth.requiere_rol("admin")
def api_resumen_duraciones():
    """Duración (min) de cada sesión de ordeño de los últimos días, para el
    gráfico de barras agrupadas 'Duraciones de ordeño' del home de DelPro.

    La rotativa reutiliza el mismo caché por día que ya usan Rutina/Evolución
    (reconstruye la sesión desde visitas individuales, no tiene otra forma).
    Una sala con la duración de sesión ya medida en una tabla propia (`ver
    salas.de(tambo).sql_duraciones_dia`) usa esa directo — más simple y más
    barato. `NotImplementedError` es la señal de "esta sala no tiene eso":
    la rotativa la levanta a propósito (`salas/rotativa.py`)."""
    tambo = nucleo._tambo_del_request()
    tiene_duraciones_propias = True
    try:
        salas.de(tambo).sql_duraciones_dia(resumen.PRODUCCION_DIAS)
    except NotImplementedError:
        tiene_duraciones_propias = False

    if tiene_duraciones_propias:
        key = nucleo._clave(tambo, "resumen_duraciones_directo")
        data, fresh = nucleo._cache_get(key, allow_stale=True)
        if data is None:
            _refresh_duraciones_directo_async(tambo)
            return nucleo._esperando(key, "Calculando duraciones…")
        if not fresh:
            _refresh_duraciones_directo_async(tambo)
        if data.get("error"):
            return jsonify({"error": data["error"]}), 502
        return jsonify(data)

    kpis = nucleo._kpis(tambo)
    if not kpis or not kpis.get("fecha_dato"):
        return nucleo._sin_fecha_por_defecto(tambo, kpis)
    fecha_fin = datetime.datetime.strptime(str(kpis["fecha_dato"])[:10], "%Y-%m-%d")
    dias = [(fecha_fin - datetime.timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range(resumen.PRODUCCION_DIAS - 1, -1, -1)]
    grupos = nucleo._grupos_de_request(tambo)
    tope = nucleo._max_sesiones(tambo)
    puntos, faltan, fallos, fallo = [], 0, 0, None
    for fecha in dias:
        data, _ = nucleo._cache_get(nucleo._clave(tambo, f"rutina:{fecha}"), allow_stale=True, ttl=nucleo.EVOLUCION_TTL_S)
        if data is None:
            nucleo._refresh_rutina_async(tambo, fecha)
            fallo = nucleo._fallo_de(nucleo._clave(tambo, f"rutina:{fecha}"))
            fallos += fallo is not None
            faltan += fallo is None                 # lo que viene fallando no se espera: se preguntaría sin fin
            puntos.append({"fecha": fecha, "duraciones": []})
            continue
        try:
            dia = rutina.analizar_dia(data["columns"], data["rows"], fecha,
                                       grupos, max_sesiones=tope, corte=dia_tambo.hora(tambo))
            duraciones = [s["duracion_min"] for s in dia["sesiones"]]
        except Exception as exc:  # noqa: BLE001
            nucleo._registrar("api_resumen_duraciones", exc)
            duraciones = []
        puntos.append({"fecha": fecha, "duraciones": duraciones})
    if fallos == len(dias):
        return jsonify({"error": fallo}), 503
    return jsonify({"puntos": puntos, "calculando": faltan > 0, "max_sesiones": tope})


@nucleo.app.get("/api/resumen/produccion_grupo")
@auth.requiere_rol("admin")
def api_resumen_produccion_grupo():
    """Producción media (kg/vaca/día) de los grupos más numerosos + el
    promedio general, últimos 30 días — réplica de 'Producción media por
    grupo' del home de DelPro."""
    tambo = nucleo._tambo_del_request()
    key = nucleo._clave(tambo, "__resumen_grupo__")
    data, fresh = nucleo._cache_get(key, allow_stale=True)
    if data is None:
        _refresh_resumen_grupo_async(tambo)
        return nucleo._esperando(key, "Calculando producción por grupo…")
    if not fresh:
        _refresh_resumen_grupo_async(tambo)
    return jsonify(data)


def _descripcion_unidades_a_revisar(limites: dict, por_unidad: bool = False) -> str:
    """Qué lista Tareas, con los límites de falla crítica del tambo ({medida: %}; 0 = no se usa). `por_unidad`: en la
    espina, donde cada unidad atiende un puesto de cada lado, se lista por unidad y no por puesto."""
    nombres = {"deslizamientos": "deslizamiento", "bloqueos": "bloqueo"}
    partes = [f"{nombres[m]} en más del {f'{limite:g}'.replace('.', ',')} %" for m, limite in limites.items() if limite]
    donde = "(Configuración › Ordeño en vivo)"
    if not partes:
        que = "ninguna unidad" if por_unidad else "ningún puesto"
        return f"Los límites de deslizamiento y de bloqueo están en 0 {donde}: no se lista {que}."
    suma = ", sumando los dos puestos que atiende cada una" if por_unidad else ""
    return (f"{'Unidades' if por_unidad else 'Puestos'} con {' o '.join(partes)} de los ordeños de las últimas 24 horas "
            f"con datos{suma} {donde}.")


def _unidades_a_revisar(tambo: str) -> dict:
    """La tarjeta «Unidades de ordeño a revisar» de Tareas: lo de las últimas 24 horas que pasa los límites de falla
    crítica del tambo (⚙ Configuración › Ordeño en vivo), lo peor primero. En la rotativa la unidad es el puesto
    (`ordeno_inc`, las mismas incidencias de Ordeño en vivo). En la espina sale de `sala_inc` (la de «Sala en vivo»: allá
    no existen las tablas de la rotativa) y, donde cada unidad atiende un puesto de cada lado, los suma."""
    sala = tambos.tipo_sala(tambo)
    consulta_id = "sala_inc" if sala == "convencional" else "ordeno_inc"
    data, fresca = nucleo._cache_get(nucleo._clave(tambo, consulta_id), allow_stale=True)
    if not fresca:                    # vencida o sin calcular: se muestra lo último y se recalcula aparte
        if sala == "convencional":
            nucleo._refresh_sala_inc_async(tambo)
        else:
            nucleo._refresh_async(tambo, consulta_id)
    cfg = unidades_config.leer(tambo, sala)[0]
    limites = {medida: cfg["limites"][medida] for medida in ("deslizamientos", "bloqueos")}
    lados, por_lado = nucleo._forma_unidades(tambo, sala)
    por_unidad = bool(sala == "convencional" and cfg["compartidas"] and lados > 1 and por_lado)
    tarea = {"id": "unidades", "titulo": "Unidades de ordeño a revisar",
             "descripcion": _descripcion_unidades_a_revisar(limites, por_unidad)}
    if data is None:
        return {**tarea, "calculando": True}

    if sala == "convencional":
        lista, problema = unidades.incidencias_por_unidad(data["columns"], data["rows"], lados, por_lado, por_unidad)
    else:
        idx = {c: i for i, c in enumerate(data["columns"])}
        medidas = ("ordenos_dia", "ordenos_con_desliz", "ordenos_con_bloqueo", "patadas", "recoloc", "retiradas",
                   "prod_relativa_pct")
        lista = [{"unidad": r[idx["posicion"]], **{c: r[idx[c]] for c in medidas}} for r in data["rows"]]
        problema = None

    filas = []
    for u in lista:
        n = u["ordenos_dia"] or 0
        if n <= 0:
            continue
        pct = {"deslizamientos": 100 * (u["ordenos_con_desliz"] or 0) / n,
               "bloqueos": 100 * (u["ordenos_con_bloqueo"] or 0) / n}
        excesos = [pct[medida] - limite for medida, limite in limites.items() if limite]
        if excesos and max(excesos) > 0:
            prod = u["prod_relativa_pct"]
            fila = [u["unidad"], n, round(pct["deslizamientos"]), round(pct["bloqueos"]), u["patadas"], u["recoloc"],
                    u["retiradas"], round(prod) if prod is not None else None]
            filas.append((max(excesos), fila + [u["puestos"]] if por_unidad else fila))
    columnas = ["posicion", "ordenos_dia", "deslizamiento_pct", "bloqueo_pct",
                "patadas", "recolocaciones", "retiradas", "prod_relativa_pct"] + (["puestos"] if por_unidad else [])
    filas = [fila for _, fila in sorted(filas, key=lambda f: -f[0])]
    tarea.update(cantidad=len(filas), limites=limites, columns=columnas, rows=filas, truncated=False,
                 por_unidad=por_unidad)
    return {**tarea, "problema": problema} if problema else tarea


def _renguera_a_revisar(tambo: str) -> dict | None:
    """La tarjeta «Renguera para revisar» de Tareas: las vacas que las cámaras de 🧠 IA marcan (`ia_eventos.renguera`, con los parámetros
    del tambo), menos las que DelPro ya muestra atendidas (un diagnóstico o tratamiento de pata desde su última pasada marcada: ver
    `tareas.armar_renguera`). Nadie tiene que cargar nada acá. None = el análisis está apagado en este tambo (no hay tarjeta: un 0 se
    leería como «todo bien»)."""
    ia = ia_analiticas.leer(tambo)[0]["analiticas"]["renguera"]
    if not ia["habilitada"]:
        return None
    p = ia["parametros"]
    tarea = {"id": "renguera", "titulo": "Renguera para revisar",
             "descripcion": f"Vacas que las cámaras marcaron al menos {p['pasadas_minimas']} veces (puntaje {p['score_alerta']} o más) en los últimos "
                            f"{p['dias']} días. Se sale de la lista sola cuando DelPro tiene un diagnóstico o tratamiento de pata posterior; si la "
                            "cámara la vuelve a marcar, vuelve."}
    try:
        pasadas = ia_eventos.renguera(tambo, p)
    except (sqlite3.Error, OSError):
        nucleo.app.logger.warning("No se pudo leer la renguera de %s", tambo, exc_info=True)
        return {**tarea, "cantidad": 0, "columns": [], "rows": [], "problema": "No se pudieron leer las pasadas de las cámaras."}
    if not pasadas["pasadas"]:
        # `sin_datos`: no es una falla de lectura, y las pantallas no la muestran como tal.
        return {**tarea, "cantidad": 0, "columns": [], "rows": [], "sin_datos": True,
                "problema": f"Todavía no llegaron pasadas de las cámaras en los últimos {p['dias']} días."}
    podal = None
    if pasadas["a_revisar"]:
        podal, fresca = nucleo._cache_get(nucleo._clave(tambo, tareas.ID_PODAL), allow_stale=True)
        if not fresca:
            nucleo._refresh_async(tambo, tareas.ID_PODAL)
    r = tareas.armar_renguera(pasadas["a_revisar"], podal)
    descripcion = tarea["descripcion"]
    if r["sin_delpro"] and pasadas["a_revisar"]:
        descripcion += " (Todavía no se pudo mirar DelPro: puede haber vacas ya atendidas en la lista.)"
    elif r["atendidas"]:
        n = len(r["atendidas"])
        descripcion += f" {n} vaca ya tiene tratamiento en DelPro y salió de la lista." if n == 1 else \
            f" {n} vacas ya tienen tratamiento en DelPro y salieron de la lista."
    if pasadas["sin_identificar"]:
        descripcion += f" {pasadas['sin_identificar']} pasadas no se pudieron atribuir a una vaca."
    return {**tarea, "descripcion": descripcion, "cantidad": len(r["rows"]), "columns": r["columns"], "rows": r["rows"],
            "truncated": False, "atendidas": r["atendidas"]}


def _mastitis_a_revisar(tambo: str) -> dict:
    """La tarjeta «Mastitis para revisar» (ver `tareas.sql_mastitis`). Se cierra sola cuando DelPro tiene la mastitis."""
    key = nucleo._clave(tambo, tareas.ID_MASTITIS)
    data, fresca = nucleo._cache_get(key, allow_stale=True)
    if not fresca:
        nucleo._refresh_async(tambo, tareas.ID_MASTITIS, nucleo._sql_salud(tambo, tareas.sql_mastitis, rebano.del_tambo(tambo)))
    tarea = {"id": "mastitis", "titulo": "Mastitis para revisar", "descripcion": ""}
    if data is None:
        return {**tarea, **_sin_lista(key)}
    r = tareas.armar_mastitis(data)
    if not r["medidas"]:
        return {**tarea, "cantidad": 0, "columns": [], "rows": [], "sin_datos": True,
                "problema": "No hay ordeños con conductividad y leche esperada: sin esas dos medidas esta lista no se puede armar."}
    descripcion = (f"Vacas con conductividad alta (más de {salud.COND_ALTA}) en algún ordeño y menos del {tareas.MASTITIS_LECHE_PCT} % de su leche "
                   f"esperada, en los {tareas.MASTITIS_DIAS} días completos hasta el {reporte_repro.fecha_corta(r['hasta'])}. Es para mirarles la "
                   "ubre, no un diagnóstico, y no reemplaza el despunte: muchas mastitis no dan esta señal antes. ")
    if r["cargadas"]:
        descripcion += (f"Se sale de la lista sola cuando DelPro tiene la mastitis cargada (en los últimos {tareas.MASTITIS_ATENDIDA_DIAS} días) "
                        "o cuando la vaca se normaliza.")
    else:
        descripcion += (f"En DelPro no hay ninguna mastitis cargada en los últimos {tareas.MASTITIS_CARGA_DIAS} días: mientras no se carguen, una "
                        "vaca ya tratada sigue acá hasta que se normaliza.")
    return {**tarea, "descripcion": descripcion, "cantidad": len(r["rows"]), "columns": r["columns"], "rows": r["rows"],
            "truncated": False, "atendidas": r["atendidas"]}


def _sin_lista(key: str) -> dict:
    """Lo que lleva la tarjeta de una tarea sin datos: «calculando», o por qué no se pudo leer (no un 0, que se leería como
    «todo bien»)."""
    fallo = nucleo._fallo_de(key)
    return {"cantidad": 0, "columns": [], "rows": [], "problema": fallo} if fallo else {"calculando": True}


@nucleo.app.get("/api/tareas")
def api_tareas():
    """Listas de tareas pendientes del rodeo (estilo To-Do de DelPro). Cada
    categoría se sirve del caché; las que aún se están calculando se marcan
    como 'calculando' y el frontend reintenta."""
    tambo = nucleo._tambo_del_request()
    salida = []
    renguera = _renguera_a_revisar(tambo)
    if renguera:
        salida.append(renguera)
    salida.append(_mastitis_a_revisar(tambo))
    for tid, meta in TAREAS.items():
        key = nucleo._clave(tambo, f"tarea:{tid}")
        data, fresca = nucleo._cache_get(key, allow_stale=True)
        if not fresca:
            nucleo._refresh_async(tambo, f"tarea:{tid}")   # vencida o sin calcular: se muestra lo último y se recalcula aparte
        if data is None:
            salida.append({"id": tid, "titulo": meta["titulo"], "descripcion": meta["descripcion"], **_sin_lista(key)})
        else:
            salida.append({
                "id": tid, "titulo": meta["titulo"], "descripcion": meta["descripcion"],
                "cantidad": len(data["rows"]), "columns": data["columns"],
                "rows": data["rows"], "truncated": data.get("truncated", False),
            })
    # Mantenimiento preventivo: mismo caché que /api/mantenimiento (no se
    # duplica la consulta). Acá solo entran los contadores que ya llegaron o
    # están por llegar a su tope (>=85%), como en la tarjeta de Ordeño en vivo.
    key = nucleo._clave(tambo, "mantenimiento")
    data, fresca = nucleo._cache_get(key, allow_stale=True)
    desc_mant = "Contadores de tubos, pezoneras, lubricadores… que llegaron o están por llegar a su tope (≥85%)."
    if not fresca:
        nucleo._refresh_async(tambo, "mantenimiento")
    if data is None:
        salida.append({"id": "mantenimiento", "titulo": "Mantenimiento preventivo",
                       "descripcion": desc_mant, **_sin_lista(key)})
    else:
        idx = {c: i for i, c in enumerate(data["columns"])}

        def _necesita_atencion(row):
            limite, acumulado, alarma = row[idx["limite"]], row[idx["acumulado"]], row[idx["alarma"]]
            pct = (100 * acumulado / limite) if limite else None
            return alarma == 1 or (pct is not None and pct >= 85)

        filas = [r for r in data["rows"] if _necesita_atencion(r)]
        salida.append({"id": "mantenimiento", "titulo": "Mantenimiento preventivo",
                       "descripcion": desc_mant, "cantidad": len(filas),
                       "columns": data["columns"], "rows": filas, "truncated": False})

    salida.append(_unidades_a_revisar(tambo))

    pendientes = sum(1 for s in salida if s.get("calculando"))
    return jsonify({"tareas": salida, "calculando": pendientes > 0})


@nucleo.app.get("/api/produccion/analisis")
@auth.requiere_rol("admin")
def api_produccion_analisis():
    """Análisis de Producción, pestañas "Por rodeo" y "Por días en leche": kg y vacas
    por (día, rodeo del día) y por (día, tramo de DEL, lactancia), de `AnimalDaily`.
    Sirve para cualquier sala (ver `produccion.py`)."""
    tambo = nucleo._tambo_del_request()
    dias = nucleo._dias_del_request(defecto=60)
    if dias is None:
        return jsonify({"error": "`dias` debe ser un número."}), 400

    def armar():
        desde, hasta = nucleo._ventana(tambo, dias, produccion.sql_ultimo_dia())
        if desde is None:
            return {"hasta": None, "desde": None, "rodeo": [], "del": [],
                    "bandas": produccion.BANDAS_DEL}
        d, h = desde.isoformat(), hasta.isoformat()
        # En serie a propósito: db.py ya serializa por servidor.
        grupos = salas.grupos_subquery(tambo)   # solo los rodeos de ordeñe de ESTE tambo
        rodeo = db.run_query(produccion.sql_por_rodeo_dia(d, h, grupos), tambo=tambo, max_rows=dias * 40)
        por_del = db.run_query(produccion.sql_por_del_dia(d, h, grupos), tambo=tambo, max_rows=dias * 40)
        return {"hasta": h, "desde": d, "rodeo": nucleo._filas(rodeo), "del": nucleo._filas(por_del),
                "bandas": produccion.BANDAS_DEL}

    return nucleo._servir_analisis(tambo, f"produccion:{dias}", armar,
                            "Leyendo la producción de los últimos días…")


@nucleo.app.get("/api/produccion/flujos_del")
@auth.requiere_rol("admin")
def api_produccion_flujos_del():
    """Análisis de Producción, pestaña "Flujo por días en leche": el flujo de cada
    ordeño agrupado por (día, tramo de DEL). Va aparte de `/analisis` porque
    recorre los ordeños uno por uno (más pesado) y depende de la sala."""
    tambo = nucleo._tambo_del_request()
    sala = salas.de(tambo)
    if not hasattr(sala, "sql_flujos_del_dia"):
        return jsonify({"no_disponible": True, "mensaje": nucleo._MSG_NO_DISPONIBLE_SALA})
    dias = nucleo._dias_del_request(defecto=60)
    if dias is None:
        return jsonify({"error": "`dias` debe ser un número."}), 400

    def armar():
        desde, hasta = nucleo._ventana(tambo, dias, produccion.sql_ultimo_dia())
        if desde is None:
            return {"hasta": None, "desde": None, "filas": [], "bandas": produccion.BANDAS_DEL}
        data = db.run_query(sala.sql_flujos_del_dia(desde.isoformat(), hasta.isoformat()),
                            tambo=tambo, max_rows=dias * 20)
        return {"hasta": hasta.isoformat(), "desde": desde.isoformat(), "filas": nucleo._filas(data),
                "bandas": produccion.BANDAS_DEL}

    return nucleo._servir_analisis(tambo, f"produccion_flujos:{dias}", armar,
                            "Agrupando los flujos por días en leche…")
