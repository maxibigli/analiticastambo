# -*- coding: utf-8 -*-
"""LactIA — rutas de «sala en vivo». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import threading
import time

from flask import jsonify, redirect, render_template, request, session, url_for
from ordeno import VIVO_LIMITE_MIN, sql_incidentes_diarios
import auth
import calificacion
import db
import rutina
import sala_convencional
import sala_panel
import salas
import simulador
import tambos
import unidades
import unidades_config

import app as nucleo


# Columnas de incidencias que se pegan al ordeño desde su caché aparte.
_INC_COLS = ["desliz", "patadas", "bloqueos", "recoloc", "ordenos_dia",
             "ordenos_con_desliz", "ordenos_con_bloqueo"]
# Columnas de alarmas por puesto (vaca actual) que se pegan al ordeño.
_ALARMA_COLS = ["real_kg", "esperada_kg", "a_baja", "a_cond", "a_sangre", "a_retirada"]

# TTL corto para el modo "en vivo": se refresca casi en cada actualización.
_VIVO_TTL_S = 10
# La sesión completa (último ordeño, y la Simulación que parte de él) es una consulta muy pesada:
# medida en la copia local tardó unos 7 minutos, y mientras corre frena a las demás (ver db.py).
# Por eso se recalcula como mucho cada media hora.
ORDENO_SESION_TTL_S = 30 * 60


@nucleo.app.get("/rotativa/revision")
def rotativa_revision():
    tambo = nucleo._tambo_del_request()
    # Cada sala tiene su pantalla: la de una convencional es la espina (`sala_revision`).
    if tambos.tipo_sala(tambo) != "rotativa":
        return redirect(url_for("sala_revision", tambo=tambo))
    es_tablet = session.get("rol") in auth.ROLES_DE_TABLET
    return render_template(
        "rotativa_tablet.html", pantalla="revision", titulo=nucleo._PANTALLAS_ROTATIVA["revision"][0], v=nucleo._version_estaticos(),
        tambos_rotativa=[{"id": t["id"], "nombre": t["nombre"]} for t in nucleo._tambos_visibles() if t["sala"] == "rotativa"],
        nombre_tambo=tambos.nombre_de(tambo),
        # `salir`: la tablet cierra su sesión; el que entró con su usuario de la web vuelve a LactIA. La simulación es para
        # probarla desde la web sin ordeño en curso.
        config={"pantalla": "revision", "tambo": tambo, "puestos": 80, "salir": es_tablet,
                "simulacion": request.args.get("sim") == "1" and not es_tablet})


@nucleo.app.get("/rotativa/palco")
@nucleo.app.get("/rotativa/puesto")
def rotativa_antigua():
    """Las pantallas de antes del 06/12/2026 (palco y puesto): ahora es una sola. Solo se pasa el tambo y la simulación."""
    parametros = {k: valor for k, valor in request.args.items() if k in ("tambo", "sim")}
    return redirect(url_for("rotativa_revision", **parametros))


@nucleo.app.get("/rotativa/<pantalla>/manifest.webmanifest")
def rotativa_manifest(pantalla):
    """Para instalar cada pantalla en su tablet como una app (ver `checklist_manifest`)."""
    if pantalla not in nucleo._PANTALLAS_ROTATIVA:
        return jsonify({"error": "No existe esa pantalla."}), 404
    return _manifest_de_tablet(nucleo._PANTALLAS_ROTATIVA[pantalla], f"/rotativa/{pantalla}", f"/rotativa/{pantalla}")


def _manifest_de_tablet(nombres: tuple, inicio: str, alcance: str):
    titulo, corto = nombres
    return jsonify({
        "name": titulo, "short_name": corto, "start_url": inicio, "scope": alcance,
        "display": "standalone", "background_color": "#0b1016", "theme_color": "#0b1016",
        "icons": [{"src": "/static/img/logo.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}],
    })


@nucleo.app.get("/sala/revision")
def sala_revision():
    tambo = nucleo._tambo_del_request()
    if tambos.tipo_sala(tambo) == "rotativa":
        return redirect(url_for("rotativa_revision", tambo=tambo))
    es_tablet = session.get("rol") in auth.ROLES_DE_TABLET
    return render_template(
        "sala_tablet.html", pantalla="revision", titulo=nucleo._PANTALLAS_SALA["revision"][0], v=nucleo._version_estaticos(),
        tambos_sala=[{"id": t["id"], "nombre": t["nombre"]} for t in nucleo._tambos_visibles() if t["sala"] == "convencional"],
        nombre_tambo=tambos.nombre_de(tambo),
        # La tablet cierra su sesión y queda en el ingreso de ESTA sala.
        salida=url_for("logout", volver=url_for("sala_revision", tambo=tambo)),
        config={"pantalla": "revision", "tambo": tambo, "salir": es_tablet})


@nucleo.app.get("/sala/<pantalla>/manifest.webmanifest")
def sala_manifest(pantalla):
    """Para instalar la sala en su tablet como una app: arranca en el tambo con el que se instaló."""
    if pantalla not in nucleo._PANTALLAS_SALA:
        return jsonify({"error": "No existe esa pantalla."}), 404
    tambo = request.args.get("tambo", "")
    inicio = (url_for("sala_revision", tambo=tambo)
              if tambos.existe(tambo) and tambos.tipo_sala(tambo) == "convencional" else f"/sala/{pantalla}")
    return _manifest_de_tablet(nucleo._PANTALLAS_SALA[pantalla], inicio, f"/sala/{pantalla}")


def _hace_texto(minutos: int) -> str:
    if minutos < 1:
        return "recién"
    if minutos < 60:
        return f"hace {minutos} min"
    horas = minutos // 60
    if horas < 24:
        return f"hace {horas} h {minutos % 60} min"
    return f"hace {horas // 24} d {horas % 24} h"


@nucleo.app.get("/api/ordeno")
def api_ordeno():
    """Vacas del ordeño en la rotativa. modo=vivo → solo las que están girando
    ahora (última visita por posición en la última vuelta); si no, la sesión
    completa (último ordeño)."""
    tambo = nucleo._tambo_del_request()
    sim = request.args.get("modo") == "simulacion"
    vivo = request.args.get("modo") == "vivo"
    # Una tablet de la rotativa solo mira el ordeño en vivo: la sesión entera es una consulta de minutos (y la simulación
    # parte de ella), así que no la dispara.
    if session.get("rol") in auth.ROLES_DE_TABLET:
        sim, vivo = False, True
    consulta_id = "ordeno" if sim else ("ordeno_vivo" if vivo else "ordeno")
    key = nucleo._clave(tambo, consulta_id)

    # Se sirve lo último que haya, para no bloquear, y si venció (o no hay nada) se
    # recalcula en segundo plano. En vivo vence enseguida; la sesión completa, no.
    data, fresh = nucleo._cache_get(key, allow_stale=True,
                             ttl=_VIVO_TTL_S if vivo else ORDENO_SESION_TTL_S)
    if not fresh:
        nucleo._refresh_async(tambo, consulta_id)
    if data is None:
        return nucleo._esperando(key, "Cargando ordeño en vivo…" if vivo
                        else "Cargando datos del ordeño…")

    alarmas_sim = None
    if sim:
        # Simulación: vacas reales del último ordeño subiendo a la plataforma,
        # con producción creciendo durante la vuelta. Solo en memoria.
        if request.args.get("reiniciar"):
            simulador.reiniciar(tambo)
        columns, rows, alarmas_sim, terminadas = simulador.simular(
            tambo, data["columns"], data["rows"])
        momento = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    else:
        columns = list(data["columns"])
        rows = [list(r) for r in data["rows"]]
        # La 1ª columna (momento_ordeno) es la marca de tiempo de la sesión; se
        # saca de la tabla y se usa para el cartel EN VIVO / último ordeño.
        momento = rows[0][0] if rows else None
        if columns and columns[0] == "momento_ordeno":
            columns = columns[1:]
            rows = [r[1:] for r in rows]

    # Pegar las consultas aparte cacheadas. Las incidencias van por PUESTO (son del
    # equipo); la producción y las alarmas, por VISITA (son de esa vaca en ese
    # ordeño: el puesto cambia de vaca en cada vuelta). Vencidas, se sirve lo último
    # y se vuelven a pedir; sin calcular todavía, valores por defecto.
    def _pegar(cache_id, cols, defecto, clave, ttl):
        nonlocal columns, rows
        d, fresca = nucleo._cache_get(nucleo._clave(tambo, cache_id), allow_stale=True, ttl=ttl)
        if not fresca:
            nucleo._refresh_async(tambo, cache_id)
        mapa = {}
        if d:
            di = {c: i for i, c in enumerate(d["columns"])}
            for r in d["rows"]:
                mapa[r[di[clave]]] = [_si_no_a_numero(r[di[c]]) for c in cols]
        ik = columns.index(clave)
        columns = columns + cols
        rows = [r + (mapa.get(r[ik]) or list(defecto)) for r in rows]
        return d

    _pegar("ordeno_inc", _INC_COLS, [0] * len(_INC_COLS), "posicion", nucleo._CACHE_TTL_S)
    if sim:
        # Las alarmas simuladas vienen alineadas fila a fila del simulador.
        columns = columns + _ALARMA_COLS
        rows = [r + a for r, a in zip(rows, alarmas_sim)]
    else:
        alarmas = _pegar("ordeno_alarmas", _ALARMA_COLS, [None, None, 0, 0, 0, 0], "visita", _VIVO_TTL_S)
        terminadas = _recien_terminadas(alarmas)

    en_vivo, hace, ordenando = False, "", False
    if sim:
        en_vivo, hace, ordenando = True, "recién", True
    elif momento:
        try:
            t = datetime.datetime.strptime(momento, "%Y-%m-%d %H:%M:%S")
            minutos = int((datetime.datetime.now() - t).total_seconds() // 60)
            en_vivo = minutos <= 20
            ordenando = minutos <= VIVO_LIMITE_MIN  # hay ordeño realmente en curso
            hace = _hace_texto(minutos)
        except (ValueError, TypeError):
            pass

    return jsonify({
        "modo": "vivo" if (vivo or sim) else "sesion",
        "simulacion": sim,
        "momento": momento, "en_vivo": en_vivo, "hace": hace,
        "ordenando": ordenando,
        "vacas": len(rows), "columns": columns, "rows": rows,
        "terminadas": terminadas,
        "truncated": data.get("truncated", False),
        # Si lo que se muestra tiene más de tres minutos, de cuándo es (lo usan las tablets).
        **(nucleo._de_cuando(key, 180) if vivo else {}),
    })


def _si_no_a_numero(valor):
    """La base entrega los sí/no como booleanos y las pantallas comparan contra 0 y 1."""
    return int(valor) if isinstance(valor, bool) else valor


def _recien_terminadas(data) -> list:
    """Las últimas vacas con su producción ya guardada, de la más reciente a la más
    vieja, sigan o no en la plataforma (salen de la consulta de alarmas)."""
    if not data:
        return []
    i = {c: n for n, c in enumerate(data["columns"])}
    con_leche = [r for r in data["rows"] if r[i["real_kg"]] is not None]
    con_leche.sort(key=lambda r: (r[i["terminado"]] or "", r[i["visita"]]), reverse=True)
    return [{c: _si_no_a_numero(r[i[c]]) for c in ["posicion", "rp", "terminado"] + _ALARMA_COLS}
            for r in con_leche[:simulador.TERMINADAS]]


INCIDENTES_CACHE_TTL_S = 900  # 15 min: las incidencias del equipo cambian de a poco


def _refresh_incidentes_async(tambo, desde, hasta):
    key = f"{tambo}:incidentes_dia:{desde.isoformat()}:{hasta.isoformat()}"
    with nucleo._cache_lock:
        if nucleo._ocupada(key):
            return
        nucleo._refreshing.add(key)

    def worker():
        try:
            data = db.run_query(sql_incidentes_diarios(desde.isoformat(), hasta.isoformat()),
                                 tambo=tambo)
            nucleo._cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            nucleo._anotar_resultado(key, False, exc)
        else:
            nucleo._anotar_resultado(key, True)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@nucleo.app.get("/api/ordeno/incidentes_dia")
@auth.requiere_rol("admin")
def api_ordeno_incidentes_dia():
    """Incidencias del equipo de ordeño por día (% de ordeños afectados),
    para un rango de fechas elegible — bloqueos, deslizamientos, patadas,
    modo manual y recolocaciones. Base para el gráfico de líneas equivalente
    al "Incidentes de ordeño" de DelPro (que lo muestra de barras)."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=6))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde

    key = f"{tambo}:incidentes_dia:{desde.isoformat()}:{hasta.isoformat()}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=INCIDENTES_CACHE_TTL_S)
    if data is None:
        _refresh_incidentes_async(tambo, desde, hasta)
        return nucleo._esperando(key, "Calculando incidencias del equipo…")
    if not fresh:
        _refresh_incidentes_async(tambo, desde, hasta)

    idx = {c: i for i, c in enumerate(data["columns"])}
    dias = []
    for r in data["rows"]:
        n = r[idx["ordenos"]] or 0
        pct = lambda campo: round(100 * (r[idx[campo]] or 0) / n, 1) if n else None  # noqa: E731
        dias.append({
            "fecha": str(r[idx["fecha"]])[:10], "ordenos": n,
            "pct_bloqueos": pct("con_bloqueo"), "pct_deslizamientos": pct("con_desliz"),
            "pct_patadas": pct("con_patada"), "pct_manual": pct("con_manual"),
            "pct_recolocaciones": pct("con_recoloc"),
        })
    return jsonify({"desde": desde.isoformat(), "hasta": hasta.isoformat(), "dias": dias})


SALA_VIEJA_S = 180      # una lectura de la sala con más que esto se avisa (`vencido`): la pantalla no la muestra como de ahora


def _refresh_sala_async(tambo: str, consulta_id: str, vivo: bool):
    """Recalcula la sala convencional en segundo plano. No usa el registro
    `_SQL` porque la consulta depende de tambo/ventana configurada, no es un
    texto fijo como el resto de las consultas cacheadas."""
    key = nucleo._clave(tambo, consulta_id)
    with nucleo._cache_lock:
        if nucleo._ocupada(key):
            return
        nucleo._refreshing.add(key)

    def worker():
        try:
            sql = (sala_convencional.sql_sala_vivo(tambo) if vivo
                   else sala_convencional.sql_sala_sesion())
            nucleo._cache_set(key, db.run_query(sql, tambo=tambo, max_rows=3000))
        except Exception as exc:  # noqa: BLE001
            nucleo._anotar_resultado(key, False, exc)
        else:
            nucleo._anotar_resultado(key, True)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


def _incidencias_de_la_unidad(tambo: str, cfg: dict, incidencias: dict) -> dict:
    """{puesto: (unidad, [sala_convencional.INC_COLS])} de la unidad que atiende ese puesto, donde cada una atiende un
    puesto de cada lado: los contadores de la ficha son los mismos que los de «Tareas» y la pestaña «Unidades». Vacío (cada
    puesto muestra lo suyo) si la sala tiene un solo lado, si el tambo no las comparte o si está mal cargada."""
    if cfg["lados"] <= 1 or not unidades_config.leer(tambo, "convencional")[0]["compartidas"]:
        return {}
    lista, _ = unidades.incidencias_por_unidad(incidencias["columns"], incidencias["rows"], cfg["lados"],
                                               cfg["puestos_por_lado"], True)
    return {puesto: (u["unidad"], [u[c] for c in sala_convencional.INC_COLS]) for u in lista for puesto in u["puestos"]}


def _no_es_sala_convencional(tambo: str):
    """None si el tambo es de sala convencional; si no, la respuesta de error
    lista para devolver. Este módulo entero (`/api/sala*`) solo tiene sentido
    para ese tipo de sala — evita disparar la consulta (SessionMilkYieldEx no
    existe en una rotativa) y de paso devuelve un mensaje legible en vez de la
    excepción cruda de ODBC. Puede pasar si el selector de tambo cambia a uno
    rotativo mientras esta página sigue actualizándose sola de fondo."""
    if tambos.tipo_sala(tambo) == "convencional":
        return None
    nombre = tambos.nombre_de(tambo)
    return jsonify({"error": f"«Sala en vivo» es solo para salas convencionales — "
                             f"{nombre} es una sala rotativa. Usá «Ordeño en vivo» en su lugar.",
                    "no_aplica": True}), 409


@nucleo.app.get("/api/sala/config")
def api_sala_config():
    """Configuración vigente de la sala convencional (lados, puestos por lado,
    ventana en vivo). Ver `sala_convencional.py`."""
    tambo = nucleo._tambo_del_request()
    error = _no_es_sala_convencional(tambo)
    if error:
        return error
    return jsonify(sala_convencional.configuracion(tambo))


@nucleo.app.post("/api/sala/config")
@auth.requiere_rol("admin")
def api_sala_guardar_config():
    tambo = nucleo._tambo_del_request()
    error = _no_es_sala_convencional(tambo)
    if error:
        return error
    try:
        cfg = sala_convencional.guardar_configuracion(tambo, request.json or {})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    # La ventana "en vivo" está adentro de la consulta cacheada: si cambió,
    # los cachés viejos quedan con datos de una ventana que ya no es la
    # vigente y hay que tirarlos, no esperar a que venzan solos.
    with nucleo._cache_lock:
        for k in [k for k in nucleo._cache if k.startswith(f"{tambo}:sala_")]:
            nucleo._cache.pop(k, None)
    return jsonify(cfg)


@nucleo.app.get("/api/sala")
def api_sala():
    """Vacas de la sala convencional (espina de pescado). modo=vivo → última
    visita por (lado, puesto) dentro de la ventana configurada; si no, la
    sesión completa (último ordeño). Ver `sala_convencional.py`."""
    tambo = nucleo._tambo_del_request()
    error = _no_es_sala_convencional(tambo)
    if error:
        return error
    # El «último ordeño» completo es una consulta pesada: una tablet no la dispara.
    vivo = request.args.get("modo") == "vivo" or session.get("rol") in auth.ROLES_DE_TABLET
    cfg = sala_convencional.configuracion(tambo)
    # La clave incluye la ventana vigente: si el tambo la cambia, la consulta
    # vieja queda en otra clave y no se sirve por error (misma lección que
    # documenta PRECALENTAR.md sobre parámetros y claves de caché).
    consulta_id = f"sala_vivo:{cfg['ventana_vivo_min']}" if vivo else "sala_sesion"
    key = nucleo._clave(tambo, consulta_id)

    if vivo:
        data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=_VIVO_TTL_S)
        if data is None:
            _refresh_sala_async(tambo, consulta_id, vivo=True)
            return nucleo._esperando(key, "Cargando la sala en vivo…")
        if not fresh:
            _refresh_sala_async(tambo, consulta_id, vivo=True)
    else:
        # `fresh` SÍ se revisa acá (antes no): sin esto, un error puntual (p.ej.
        # una contraseña mal cargada en "⚙ Configuración") quedaba SERVIDO PARA
        # SIEMPRE una vez cacheado — nada volvía a intentar la consulta hasta
        # reiniciar el proceso, aunque el problema ya estuviera resuelto.
        data, fresh = nucleo._cache_get(key, allow_stale=True)
        if data is None:
            _refresh_sala_async(tambo, consulta_id, vivo=False)
            return nucleo._esperando(key, "Cargando datos de la sala…")
        if not fresh:
            _refresh_sala_async(tambo, consulta_id, vivo=False)

    fallo = nucleo._fallo_de(key)
    if fallo:                      # es una pantalla en vivo: lo último leído no se muestra como si fuera de ahora
        return jsonify({"error": fallo}), 503

    columns = list(data["columns"])
    rows = [list(r) for r in data["rows"]]
    momento = rows[0][0] if rows else None
    if columns and columns[0] == "momento_ordeno":
        columns = columns[1:]
        rows = [r[1:] for r in rows]

    # Incidencias del equipo: consulta aparte, TTL largo (cambian de a poco). Vienen por (lado, puesto); donde dos puestos
    # comparten la unidad, los dos muestran la suma (ver `_incidencias_de_la_unidad`).
    inc_data, inc_fresca = nucleo._cache_get(nucleo._clave(tambo, "sala_inc"), allow_stale=True)
    if not inc_fresca:
        nucleo._refresh_sala_inc_async(tambo)   # vencidas o sin calcular: se muestran las últimas y se recalculan aparte
    mapa_inc, de_unidad = {}, {}
    if inc_data:
        di = {c: i for i, c in enumerate(inc_data["columns"])}
        for r in inc_data["rows"]:
            mapa_inc[(r[di["lado"]], r[di["puesto"]])] = [r[di[c]] for c in sala_convencional.INC_COLS]
        de_unidad = _incidencias_de_la_unidad(tambo, cfg, inc_data)
    il, ip = columns.index("lado"), columns.index("puesto")
    # `unidad_de_chips`: de qué unidad son los contadores, para que la ficha lo diga (solo si se juntaron).
    columns = columns + sala_convencional.INC_COLS + (["unidad_de_chips"] if de_unidad else [])
    defecto_inc = [0] * len(sala_convencional.INC_COLS)
    con_incidencias = []
    for r in rows:
        unidad, suma = de_unidad.get(r[ip], (None, None))
        propias = suma or mapa_inc.get((r[il], r[ip])) or defecto_inc
        con_incidencias.append(r + propias + ([unidad] if de_unidad else []))
    rows = con_incidencias
    if "grupo" in columns:                 # el nombre del rodeo como lo muestra DelPro, para la tarjeta y la ficha
        ig, nombres = columns.index("grupo"), nucleo._nombres_grupos(tambo)
        columns = columns + ["grupo_nombre"]
        rows = [r + [nombres.get(r[ig])] for r in rows]

    en_vivo, hace, ordenando = False, "", False
    if momento:
        try:
            t = datetime.datetime.strptime(momento, "%Y-%m-%d %H:%M:%S")
            minutos = int((datetime.datetime.now() - t).total_seconds() // 60)
            en_vivo = minutos <= 20
            ordenando = minutos <= sala_convencional.VIVO_LIMITE_MIN
            hace = _hace_texto(minutos)
        except (ValueError, TypeError):
            pass

    return jsonify({
        "modo": "vivo" if vivo else "sesion",
        "momento": momento, "en_vivo": en_vivo, "hace": hace, "ordenando": ordenando,
        "vacas": len(rows), "columns": columns, "rows": rows,
        "config": cfg,
        "truncated": data.get("truncated", False),
        **(nucleo._de_cuando(key, SALA_VIEJA_S) if vivo else {}),
    })


# --- El panel de la sala convencional (08/12/2026) --------------------------
# Lo que acompaña a la sala en vivo: cómo va el turno, las vacas sin identificar, las lerdas, las que tienen una marca de
# manejo, las unidades a mirar y el puntaje de la rutina. El cálculo es `sala_panel.py` (puro). Cada lectura va por su
# cuenta y en segundo plano: la que falla se avisa y el resto sale igual.
SALA_TURNO_TTL_S = 30             # el turno en curso
SALA_MARCAS_TTL_S = 120           # «No ordeñar», leche aparte y tratamientos
SALA_UNIDADES_TTL_S = 1800        # dos semanas de ordeños: las unidades cambian de a poco
SALA_TURNO_MAX_FILAS = 50_000     # 48 h de ordeños, con mucho margen (La Martina: ~6.000)


def _leer_en_segundo_plano(clave: str, traer):
    """Guarda `traer()` en `clave` con la hora en que se leyó. Si falla queda lo último bueno y el motivo en
    `<clave>:error`, que borra la siguiente lectura que sale bien."""
    with nucleo._cache_lock:
        if clave in nucleo._refreshing:
            return
        nucleo._refreshing.add(clave)

    def worker():
        try:
            nucleo._cache_set(clave, {**traer(), "leido": time.time()})
            with nucleo._cache_lock:
                nucleo._cache.pop(f"{clave}:error", None)
        except Exception as exc:  # noqa: BLE001
            nucleo._cache_set(f"{clave}:error", {"error": str(exc)})
            nucleo._registrar(clave, exc)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(clave)

    threading.Thread(target=worker, daemon=True).start()


def _lectura_sala(tambo: str, consulta: str, ttl: float, traer) -> tuple:
    """`(lo último leído o None, por qué falló la última lectura o None)`; si venció, se vuelve a leer aparte."""
    clave = nucleo._clave(tambo, consulta)
    datos, fresca = nucleo._cache_get(clave, allow_stale=True, ttl=ttl)
    fallo, _ = nucleo._cache_get(f"{clave}:error", allow_stale=True)
    if not fresca:
        _leer_en_segundo_plano(clave, traer)
    return datos, (fallo or {}).get("error")


def _traer_turno_sala(tambo: str) -> dict:
    datos = db.run_query(sala_convencional.sql_sala_turno(), tambo=tambo, max_rows=SALA_TURNO_MAX_FILAS)
    # La consulta no ordena. Por hora de ingreso y, en el empate (la antena lee varias en el mismo segundo), por
    # número de registro: así el puntaje de la rutina es el de la pantalla «Rutina».
    hora, registro = datos["columns"].index("hora_id"), datos["columns"].index("registro")
    datos["rows"].sort(key=lambda fila: (str(fila[hora]), fila[registro]))
    # Lo chico que acompaña (nombres de rodeo, grupos de ordeñe, ordeños por día) queda leído acá, en segundo plano:
    # así el pedido de la pantalla no espera a la base.
    for leer in (nucleo._nombres_grupos, nucleo._grupos_ordene, nucleo._max_sesiones):
        try:
            leer(tambo)
        except Exception as exc:  # noqa: BLE001
            nucleo._registrar("_traer_turno_sala", exc)
            pass
    return datos


def _unidades_del_panel(tambo: str, sala: str, hasta: datetime.date, avisos: list) -> tuple:
    """`(las unidades con fallas o None, si todavía se están leyendo, problema de la configuración)`. Comparte lo leído con
    la pestaña «Unidades»: el puntaje es el mismo. Con qué criterios y de cuántos días, lo dice ⚙ Configuración › Ordeño en
    vivo (los días que se pueden elegir entran en la ventana que ya se trae)."""
    cfg, problema = unidades_config.leer(tambo, sala)
    lados, por_lado = nucleo._forma_unidades(tambo, sala)
    desde = hasta - datetime.timedelta(days=cfg["dias_vivo"] - 1)
    ventana = hasta - datetime.timedelta(days=nucleo.UNIDADES_VENTANA_MIN - 1)
    clave = nucleo._clave_unidades(tambo, ventana, hasta, sala, lados, por_lado, cfg["compartidas"])
    datos, fresca = nucleo._cache_get(clave, allow_stale=True, ttl=SALA_UNIDADES_TTL_S)
    if (datos is None or not fresca) and not nucleo._en_espera(clave):
        nucleo._refrescar_unidades(tambo, clave, ventana, hasta, sala, lados, por_lado, cfg["compartidas"])
    with nucleo._cache_lock:
        fallo = nucleo._errores_unidades.get(clave)
    if datos is None:
        if fallo:
            avisos.append("No se pudieron leer las unidades de ordeño.")
        return None, not fallo, problema
    try:
        resultado = sala_panel.unidades_a_mirar(unidades.analizar(datos["agregado"], ventana, desde, hasta, cfg), cfg)
    except Exception as exc:  # noqa: BLE001
        avisos.append(f"No se pudieron analizar las unidades de ordeño: {exc}")
        return None, False, problema
    if fallo:
        avisos.append(f"No se pudieron actualizar las unidades de ordeño: se leyeron el {nucleo._fecha_y_hora(datos['leido'])}.")
    if datos["truncado"]:
        avisos.append("La base devolvió demasiadas filas: faltan ordeños en el análisis de las unidades.")
    hasta_cual = "y" if cfg["dias_vivo"] == 2 else "al"
    resultado["texto"] = f"{sala_panel.texto_fecha(desde)} {hasta_cual} {sala_panel.texto_fecha(hasta)}"
    return resultado, False, problema


@nucleo.app.get("/api/sala/panel")
def api_sala_panel():
    """El panel de la sala convencional: el turno en curso contra el comparable del día antes, las vacas sin identificar,
    las lerdas, las que tienen una marca de manejo, las unidades a mirar y el puntaje de la rutina (ver `sala_panel.py`)."""
    tambo = nucleo._tambo_del_request()
    error = _no_es_sala_convencional(tambo)
    if error:
        return error
    turno, fallo_turno = _lectura_sala(tambo, "sala_turno", SALA_TURNO_TTL_S, lambda: _traer_turno_sala(tambo))
    marcas, fallo_marcas = _lectura_sala(
        tambo, "sala_marcas", SALA_MARCAS_TTL_S,
        lambda: db.run_query(sala_convencional.sql_sala_marcas(), tambo=tambo, max_rows=5000))
    if turno is None:
        if fallo_turno:
            return jsonify({"error": f"No se pudo leer la base de datos: {fallo_turno}"}), 502
        return jsonify({"calentando": True, "mensaje": "Leyendo los ordeños del turno…"}), 202

    avisos = []
    if fallo_turno:
        avisos.append(f"No se pudo actualizar desde la base: lo que se ve se leyó el {nucleo._fecha_y_hora(turno['leido'])}.")
    if turno.get("truncated"):
        avisos.append("La base devolvió demasiadas filas: faltan ordeños del turno.")
    if fallo_marcas:
        avisos.append("No se pudieron leer las marcas de no ordeñar, leche aparte y tratamientos."
                      if marcas is None else
                      f"Las marcas de no ordeñar y leche aparte se leyeron el {nucleo._fecha_y_hora(marcas['leido'])}.")
    nombres = nucleo._nombres_grupos(tambo)
    max_sesiones = nucleo._max_sesiones(tambo)
    try:
        grupos_ordene = nucleo._grupos_ordene(tambo)
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("api_sala_panel", exc)
        grupos_ordene = []
        if marcas is not None:
            avisos.append("No se pudo saber cuáles son los rodeos de ordeñe: las marcas muestran solo las vacas que "
                          "ya pasaron.")
    else:
        sin_rodeos = nucleo._aviso_rodeos(tambo, grupos_ordene)
        if sin_rodeos:
            avisos.append(sin_rodeos + (" Las marcas muestran solo las vacas que ya pasaron." if marcas is not None else ""))
    salida = sala_panel.analizar(turno["columns"], turno["rows"], max_sesiones=max_sesiones, nombres=nombres,
                                 marcas=marcas, grupos_ordene=grupos_ordene)
    salida.update(nucleo._de_cuando(nucleo._clave(tambo, "sala_turno"), SALA_VIEJA_S))
    if not salida["turno"]:
        return jsonify({**salida, "avisos": avisos})

    i = turno["columns"].index("hora_coloc")
    momento = max(t for t in (rutina._parse(r[i]) for r in turno["rows"]) if t)
    minutos = int((datetime.datetime.now() - momento).total_seconds() // 60)

    puntaje = None
    try:
        dia = salida["turno"]["dia"]
        analisis = salas.de(tambo).analizar_dia(
            tambo, turno["columns"], turno["rows"], dia, grupos_ordene or None, calificacion.pesos_guardados(tambo),
            max_sesiones=max_sesiones, nombres=nombres, umbral_prep_s=nucleo._umbral_prep_guardado(tambo),
            identificacion_pct=nucleo._identificacion_pct_de(tambo, dia, dia, dia))
        puntaje = sala_panel.resumen_rutina(analisis, rutina._parse(salida["turno"]["inicio"]))
    except Exception as exc:  # noqa: BLE001
        avisos.append(f"No se pudo calcular el puntaje de la rutina: {exc}")

    unidades_panel, calculando, problema_config = _unidades_del_panel(tambo, "convencional", momento.date(), avisos)
    return jsonify({
        **salida, "momento": momento.strftime("%Y-%m-%d %H:%M:%S"), "hace": _hace_texto(minutos),
        "en_vivo": minutos <= 20, "ordenando": minutos <= sala_convencional.VIVO_LIMITE_MIN,
        "rutina": puntaje, "unidades": unidades_panel, "unidades_calculando": calculando,
        "restricciones_calculando": marcas is None and not fallo_marcas, "problema_config": problema_config,
        "avisos": avisos,
    })


# --- Las unidades a mirar de la rotativa (08/12/2026) -----------------------
# Lo mismo que muestra «Sala en vivo», para «Ordeño en vivo» y la tablet de la rotativa, donde la unidad es el puesto de la
# rueda. Va aparte de `/api/ordeno`: cambia de a poco y se pide mucho menos.
def _no_es_sala_rotativa(tambo: str):
    """None si el tambo es de sala rotativa; si no, la respuesta de error lista para devolver."""
    if tambos.tipo_sala(tambo) == "rotativa":
        return None
    nombre = tambos.nombre_de(tambo)
    return jsonify({"error": f"{nombre} es una sala convencional: sus unidades salen en «Sala en vivo».",
                    "no_aplica": True}), 409


@nucleo.app.get("/api/rotativa/unidades")
def api_rotativa_unidades():
    """Las unidades de ordeño a mirar de la rotativa: el puntaje de la pestaña «Unidades» con los dos últimos días, hasta el
    de la última visita (ver `sala_panel.unidades_a_mirar`)."""
    tambo = nucleo._tambo_del_request()
    error = _no_es_sala_rotativa(tambo)
    if error:
        return error
    # Hasta qué día: el de la última visita que ya tiene leída el ordeño en vivo (acá no se consulta aparte).
    visitas, al_dia = nucleo._cache_get(nucleo._clave(tambo, "ordeno_vivo"), allow_stale=True, ttl=_VIVO_TTL_S)
    if not al_dia:
        nucleo._refresh_async(tambo, "ordeno_vivo")
    if visitas is None:
        visitas, _ = nucleo._cache_get(nucleo._clave(tambo, "ordeno"), allow_stale=True)
    avisos, unidades_panel, calculando, problema_config = [], None, False, None
    if visitas is None:
        calculando = True
    elif not visitas["rows"]:
        avisos.append("Todavía no hay ordeños en la base para mirar las unidades.")
    else:
        ultimo = datetime.date.fromisoformat(str(visitas["rows"][0][0])[:10])      # momento_ordeno
        unidades_panel, calculando, problema_config = _unidades_del_panel(tambo, "rotativa", ultimo, avisos)
    return jsonify({"unidades": unidades_panel, "unidades_calculando": calculando,
                    "problema_config": problema_config, "avisos": avisos})
