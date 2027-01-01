# -*- coding: utf-8 -*-
"""Analítica DelPro — aplicación web para consultar la base DDM (SQL Server),
hacer preguntas en lenguaje natural y generar gráficas y reportes."""
import functools
import hashlib
import json
import logging
import logging.handlers
import re
import sys
import statistics
import threading
import time

from flask import (Flask, Response, abort, jsonify, make_response, redirect,
                   render_template, request, send_file, send_from_directory, session, url_for)
from markupsafe import escape

import datetime
import io
import zlib

import os
from urllib.parse import parse_qs, quote, urlsplit

import agente
import ai
import alertas_guardadas
import alimentacion
import dia_tambo
import entrega
import alimentacion_dia
import auth
import balance_leche
import bitacora
import problemas
import cache_disco
import calificacion
import checklist
import cicla
import comparar
import composicion_leche
import compresion
import conciliacion
import conversion_historica
import config_alertas
import configuracion_tambo
import correo
import db
import cotizaciones_externas
import despachos_delpro
import despachos_planilla
import diagnostico_baja
import envio_red
import clima
import genetica
import herencia
import reporte_repro
import reporte_repro_envio
import gestacion
import ia_bcs
import ia_peso
import ia_equipo
import ia_identificacion
import iot_avisos
import iot_canales
import iot_monitoreo
import lavado_programa
import voz_sintesis
import voz_stt
import vigilante_estado
import vigilat_config
import vigilat_estado
import vigilat_motor
import laserenisima
import mantenimiento
import partos_secados
import performance
import podal
import precios_alimentos
import preneces
import parametros
import proveedores
from proveedores import mixerone
import pagina_web
import pantalla_firmware
import pantalla_tv
import rebano
import rentabilidad
import tasa_prenez
import reproduccion
import respuesta_correo
import resumen
import rutina
import sala_convencional
import salas
import salud
import sensehub
import simulador
import tablero
import tambos
import unidades
import unidades_config
import versiones
import informes_envios
import telegram_bot
import whatsapp
import whatsapp_ia
from consultas import CONSULTAS
from ordeno import (ORDENO_SQL, ORDENO_VIVO_SQL, ORDENO_INC_SQL,
                    ORDENO_ALARMAS_SQL, VIVO_LIMITE_MIN,
                    sql_incidentes_diarios)
from ordeno import PUESTOS as PUESTOS_ROTATIVA
from tareas import TAREAS
import tareas

# Con `python app.py` este módulo se llama __main__: sin esto, las de `rutas/` importarían una segunda copia.
sys.modules.setdefault("app", sys.modules[__name__])

app = Flask(__name__)
# Recarga la plantilla al vuelo (los cambios de interfaz no requieren reiniciar).
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True

# Clave de sesión: se genera sola la primera vez y se guarda en un archivo
# local (no es una contraseña de usuario, es la clave con la que Flask firma
# la cookie de sesión). Si se regenerara en cada reinicio, todos quedarían
# deslogueados cada vez que se reinicia el servidor.
_RUTA_SECRET_KEY = os.path.join(os.path.dirname(__file__), "secret_key.txt")
if os.path.exists(_RUTA_SECRET_KEY):
    with open(_RUTA_SECRET_KEY, "r", encoding="utf-8") as _f:
        app.secret_key = _f.read().strip()
else:
    app.secret_key = os.urandom(32).hex()
    with open(_RUTA_SECRET_KEY, "w", encoding="utf-8") as _f:
        _f.write(app.secret_key)
app.permanent_session_lifetime = datetime.timedelta(days=30)

# Rutas que no requieren haber iniciado sesión.
_RUTAS_PUBLICAS = {"/login", "/webhook/whatsapp", "/api/iot/pantalla", "/api/iot/pantalla/historico",
                    "/api/iot/pantalla/io", "/api/iot/pantalla/actuador", "/api/iot/pantalla/lavado",
                    "/api/iot/pantalla/lavado/iniciar", "/api/iot/pantalla/lavado/cancelar",
                    "/api/iot/pantalla/voz", "/api/iot/pantalla/tarjetas",
                    # La luz de Vigilat y su botón en la pantalla táctil: solo desde la red del tambo (ver las rutas).
                    "/api/iot/pantalla/vigilat", "/api/iot/pantalla/vigilat/confirmar",
                    # La actualización por WiFi de la pantalla táctil: solo desde la red del tambo (ver las rutas).
                    "/api/iot/pantalla/firmware", "/api/iot/pantalla/firmware/archivo",
                    # La UPS del tambo: el agente de la PC del tambo EMPUJA las lecturas. Sin sesión, pero NO abierta:
                    # exige el token de UPS_INGESTA_TOKEN (ver `api_ups_ingesta`).
                    "/api/ups/ingesta",
                    # Modo televisor: una pantalla colgada en el tambo no puede
                    # iniciar sesión. NO quedan abiertas: las dos exigen el
                    # token de `pantalla_tv.py` (ver `_tv_autorizado`), y si
                    # falta o no coincide contestan 403 sin tocar la base.
                    "/tv", "/api/tv/datos"}


# Lo ÚNICO que abre un usuario «solo check-list» (nombres de las funciones de las rutas). Es una lista de lo permitido:
# una pantalla o ruta nueva queda cerrada para ese nivel hasta que se la sume acá.
_PANTALLAS_SOLO_CHECKLIST = frozenset({
    "checklist_pagina", "checklist_manifest", "checklist_sw", "api_checklist_plantilla", "api_checklist_guardar",
    "checklist_lugar_pagina", "api_checklist_lugar", "api_checklist_visita", "logout"})

# Niveles que abren solo unas pocas rutas: rol -> (lo que puede, a dónde se lo manda si pide otra cosa, qué se le dice).
_NIVELES_RESTRINGIDOS = {
    auth.ROL_CHECKLIST: (_PANTALLAS_SOLO_CHECKLIST, "checklist_pagina", "Tu usuario es solo para el check-list."),
    # La tablet de la sala (05/12/2026 la de la rotativa; un solo nivel desde el 06/12; la convencional desde el 08/12): su
    # pantalla, los datos en vivo (con las unidades a mirar), la ficha de la vaca que se toca (el historial:
    # `api_animal_historico`) y salir.
    auth.ROL_TABLET: (frozenset({"rotativa_revision", "rotativa_manifest", "sala_revision", "sala_manifest", "api_ordeno",
                                 "api_rotativa_unidades", "api_sala", "api_sala_panel", "api_animal_historico", "logout"}),
                      "rotativa_revision", "Tu usuario es solo para la tablet de la sala."),
}

# Las dos pantallas de la tablet de la sala. Para volver a una después de entrar o al salir se acepta SOLO esa ruta y, de sus
# parámetros, el tambo: sin él, la tablet de un tambo que no es el de por defecto abriría la sala de otro.
_PANTALLAS_DE_TABLET = {"/rotativa/revision": "rotativa_revision", "/sala/revision": "sala_revision"}


def _destino_de_tablet(siguiente):
    """La pantalla de tablet a la que apunta `siguiente`, con su tambo; None si no apunta a ninguna."""
    partes = urlsplit(auth.destino_propio(siguiente) or "")
    vista = _PANTALLAS_DE_TABLET.get(partes.path)
    if not vista:
        return None
    tambo = parse_qs(partes.query).get("tambo")
    return url_for(vista, tambo=tambo[0]) if tambo else url_for(vista)


@app.before_request
def _requerir_login():
    # `/api/iot/ingreso/<origen>`: un ESP32 o ChirpStack EMPUJAN lecturas (ver `api_iot_ingreso`). Sin sesión, pero NO abierta:
    # exige el token del origen. El prefijo lleva la barra final: `/api/iot/ingresoX` no queda público.
    # `/vigilat/c/<llave>`: el enlace «Confirmá que lo viste» de un aviso de Vigilat. Sin sesión (lo abre cualquiera de
    # la lista desde su teléfono), pero solo sirve con la llave de ESE envío (ver `vigilat_confirmar`).
    if request.path.startswith("/static/"):
        return None
    # Antes de mirar si la ruta es pública: alguna cambia lo que deja hacer según la sesión (comandos de voz).
    auth.revisar_sesion()
    # `/api/ia/ingreso/<tambo>`: lo mismo para el equipo de visión del tambo (ver `api_ia_ingreso`): exige la clave de ese tambo.
    if (request.path in _RUTAS_PUBLICAS or request.path.startswith("/api/iot/ingreso/")
            or request.path.startswith("/api/ia/ingreso/") or request.path.startswith("/vigilat/c/")):
        return None
    if "usuario" not in session:
        if request.path.startswith("/api/"):
            return jsonify({"error": "No autenticado"}), 401
        return redirect(url_for("login", siguiente=_destino_de_tablet(request.full_path) or request.path))
    restringido = _NIVELES_RESTRINGIDOS.get(session.get("rol"))
    if restringido and request.endpoint not in restringido[0]:
        if request.path.startswith("/api/"):
            return jsonify({"error": restringido[2]}), 403
        return redirect(url_for(restringido[1]))
    # Una pantalla que quedó abierta en un tambo ya borrado no tiene que seguir leyendo (ni guardando) en otro.
    if any(tambos.borrado(t) for t in _tambos_nombrados()):
        _negar(_TAMBO_BORRADO)
    # Cada ruta pide su tambo con `_tambo_del_request`, que ya lo hace cumplir. Además, a quien no ve todos se le corta
    # cualquier pedido que NOMBRE un tambo ajeno, lo use la ruta o no.
    if auth.tambos_permitidos() is not None:
        if any(tambos.existe(t) and not auth.puede_ver(t) for t in _tambos_nombrados()):
            _negar("No tenés acceso a ese tambo.")
    if (request.path.startswith(_DE_LA_INSTALACION) and request.path not in _SE_LIMITAN_SOLAS
            and not _ve_la_instalacion()):
        _negar("Eso es de la instalación, no de un tambo: lo maneja quien tiene el tambo por defecto.")
    if request.path.startswith("/api/tv/") and not auth.es_superadmin():
        _negar("El modo televisor lo maneja el superadministrador: su clave abre cualquier tambo.")
    return None


# Rutas que no son de un tambo sino de la instalación (el gateway IoT, la UPS, las alertas, Vigilat, la pantalla táctil, la VPN):
# piden poder ver el tambo por defecto. Una ruta nueva de este tipo tiene que caer en alguno de estos prefijos.
_DE_LA_INSTALACION = ("/api/iot/", "/api/ups/", "/api/lavado_automatico/", "/api/pantalla/", "/api/vigilat/", "/api/vpn",
                      "/api/alertas/", "/api/checklist/config/resumen", "/api/checklist/config/probar_resumen",
                      "/api/tablero/config/probar_resumen", "/api/reporte-repro/config", "/api/reporte-repro/enviar")
_SE_LIMITAN_SOLAS = frozenset({"/api/vigilat/avisos/recientes"})    # a otro tambo le contesta vacío (la usa la Bitácora)


# --- Qué tambos ve cada usuario (⚙ Configuración › 👥 Usuarios) ---------------------------------------------------------
# Se hace cumplir acá, en el servidor: el combo solo muestra.

def _negar(motivo: str):
    """Corta el pedido con 403 y el motivo."""
    if request.path.startswith("/api/"):
        abort(make_response(jsonify({"error": motivo}), 403))
    abort(make_response(f'<!doctype html><meta charset="utf-8"><title>LactIA</title><p>{escape(motivo)}</p>'
                        '<p><a href="/">Volver</a> · <a href="/logout">Salir</a></p>', 403))


_TAMBO_BORRADO = "Ese tambo se borró de esta instalación: volvé a entrar y elegí otro."


def _exigir_tambo(tambo: str):
    """403 si la sesión no puede ver ese tambo (sin nombrarlo) o si está dado de baja."""
    if not auth.puede_ver(tambo):
        _negar("No tenés acceso a ese tambo.")
    if not tambos.activo(tambo):
        _negar(f"«{tambos.nombre_de(tambo)}» está dado de baja.")


def _exigir_tambo_del_objeto(tambo):
    """Para lo que se pide por número (una foto, un lugar, un análisis). None = no existe: la ruta contesta como siempre."""
    if tambo:
        _exigir_tambo(tambo)


def _tambo_por_defecto() -> str | None:
    """El de la instalación si la sesión lo puede ver; si no, el primero de los suyos que esté activo."""
    if auth.puede_ver(tambos.DEFAULT_TAMBO):
        return tambos.DEFAULT_TAMBO
    return next((i for i in tambos.ids() if auth.puede_ver(i)), None)


def _tambos_visibles() -> list:
    return [t for t in tambos.lista() if auth.puede_ver(t["id"])]


def _tambos_nombrados() -> list:
    """Los valores de `tambo` que trae el pedido, en la dirección o en el cuerpo."""
    nombrados = request.args.getlist("tambo")
    if request.method not in ("GET", "HEAD"):
        if request.is_json:
            cuerpo = request.get_json(silent=True)
            if isinstance(cuerpo, dict):
                nombrados.append(cuerpo.get("tambo"))
        elif request.mimetype in ("multipart/form-data", "application/x-www-form-urlencoded"):
            nombrados += request.form.getlist("tambo")
    return [t for t in nombrados if isinstance(t, str) and t]


def _solo_sus_rebanos(tambo: str) -> bool:
    """La base de ese tambo no tiene rebaños de nadie más. Ante la duda, no."""
    try:
        filas = db.run_query("SELECT OID FROM Herd", tambo=tambo, validate=False)["rows"]
        return {f[0] for f in filas} <= set(tambos.rebanos_de(tambo))
    except Exception as exc:  # noqa: BLE001
        _registrar("_solo_sus_rebanos", exc)
        return False


def _sql_libre_permitido(tambo: str) -> bool:
    """El SQL de la IA lee la base entera, que puede tener adentro otros tambos (los separa el rebaño)."""
    return auth.tambos_permitidos() is None or _solo_sus_rebanos(tambo)


def _ve_la_instalacion() -> bool:
    """El Monitoreo IoT, las Alertas, Vigilat y la pantalla táctil no son de un tambo: son de la instalación, que es la
    del tambo por defecto."""
    return auth.puede_ver(tambos.DEFAULT_TAMBO)


@app.after_request
def _motivo_legible_por_el_tunel(respuesta):
    """Cloudflare pone una página SUYA en lugar de las respuestas 502 y 504 que salen de este programa: por la dirección
    pública la pantalla decía «Respuesta inválida del servidor» y el motivo («el mixer no contestó») se perdía. Por el túnel
    esas respuestas salen como 503, que deja pasar tal cual. En la red del tambo no cambia nada, y una respuesta que no es
    JSON (no trae motivo que salvar) tampoco se toca."""
    if respuesta.status_code in (502, 504) and respuesta.is_json and _pedido_via_tunel():
        respuesta.status_code = 503
    return respuesta


@app.errorhandler(db.pyodbc.Error)
@app.errorhandler(db.TablaNoDisponibleError)
def _la_base_fallo(exc):
    """Un error de la base que ninguna ruta atajó: el motivo en palabras y no la página de error 500, que la pantalla no
    sabe leer."""
    _registrar(request.path, exc)
    texto = f"No se pudo leer: {_motivo_de(exc)}."
    return (jsonify({"error": texto}) if request.path.startswith("/api/") else texto), 503


@app.after_request
def _comprimir_respuesta(respuesta):
    return compresion.preparar(request, respuesta)


@app.after_request
def _registrar_respuesta_con_error(respuesta):
    """Toda respuesta 5xx queda en el registro (la ruta, sin los parámetros)."""
    if respuesta.status_code >= 500:
        ruta = request.url_rule.rule if request.url_rule else "?"
        _registrar_linea((ruta, respuesta.status_code), f"{request.method} {ruta} contestó {respuesta.status_code}")
    return respuesta


@app.route("/login", methods=["GET", "POST"])
def login():
    siguiente = auth.destino_propio(request.args.get("siguiente"))
    ruta = siguiente or ""
    para_checklist = ruta.startswith("/checklist/")
    # Quien viene desde la pantalla de una tablet ve a cuál está entrando: (título, nombre corto) o None.
    tablet = (_PANTALLAS_ROTATIVA if ruta.startswith("/rotativa/")
              else _PANTALLAS_SALA if ruta.startswith("/sala/") else {}).get("revision")

    en_la_web = siguiente in (None, "/")      # el ingreso principal: ahí el tambo se elige junto con la clave

    def pantalla(error, codigo=200):
        return render_template("login.html", error=error, para_checklist=para_checklist, tablet=tablet,
                               con_tambo=en_la_web, tambo_elegido=request.form.get("tambo", "")), codigo

    if request.method == "POST":
        ip = auth.ip_cliente()
        if auth.login_bloqueado(ip):
            return pantalla("Demasiados intentos fallidos. Esperá unos minutos y volvé a probar.", 429)
        usuario = request.form.get("usuario", "").strip()
        password = request.form.get("password", "")
        rol = auth.verificar(usuario, password)
        if rol:
            auth.limpiar_intentos(ip)
            session.clear()
            session.permanent = True
            session["usuario"] = usuario
            session["rol"] = rol
            session["sello"] = auth.sello_de(usuario)
            session["tambos"] = auth.tambos_de(usuario)
            visibles = _tambos_visibles()
            # El que vino elegido con la clave, solo si es de los suyos y está activo.
            elegido = next((t["id"] for t in visibles if t["id"] == request.form.get("tambo")), None)
            if rol in auth.ROLES_DE_TABLET:
                siguiente = _destino_de_tablet(siguiente) or url_for("rotativa_revision", tambo=elegido)
            elif rol == auth.ROL_CHECKLIST and not para_checklist:
                siguiente = url_for("checklist_pagina", tambo=elegido)
            elif en_la_web:
                if elegido:
                    session["tambo_de_ingreso"] = elegido       # la página lo deja puesto en el selector de arriba
                elif len(visibles) > 1:
                    # La primera vez en un equipo la pantalla no tiene la lista: se elige recién con la clave puesta.
                    return redirect(url_for("elegir_tambo", siguiente=siguiente))
            return redirect(siguiente or url_for("index"))
        auth.registrar_intento_fallido(ip)
        return pantalla("Usuario o contraseña incorrectos.")
    return pantalla(None)


@app.route("/login/tambo", methods=["GET", "POST"])
def elegir_tambo():
    """El paso que sigue a la clave en el ingreso principal: quien tiene más de un tambo dice con cuál entra. No es una
    ruta pública, así que sin haber puesto la clave no se ve ningún nombre."""
    destino = auth.destino_propio(request.args.get("siguiente")) or url_for("index")
    visibles = _tambos_visibles()
    elegido = request.form.get("tambo")
    if any(t["id"] == elegido for t in visibles):
        session["tambo_de_ingreso"] = elegido       # la página lo deja puesto en el selector de arriba (ver `index`)
        return redirect(destino)
    if len(visibles) < 2:
        return redirect(destino)
    return render_template("login.html", tambos_a_elegir=visibles)


@app.get("/logout")
def logout():
    rol = session.get("rol")
    session.clear()
    # El que tiene una sola pantalla vuelve al ingreso de esa pantalla (`volver`: la tablet dice en cuál estaba).
    if rol in auth.ROLES_DE_TABLET:
        volver = _destino_de_tablet(request.args.get("volver")) or url_for("rotativa_revision")
        return redirect(url_for("login", siguiente=volver))
    return redirect(url_for("login", siguiente="/checklist/") if rol == auth.ROL_CHECKLIST else url_for("login"))

# Registro unificado id → SQL, para que el caché sirva a las consultas
# predefinidas, las listas de tareas y la vista de ordeño.
_SQL: dict[str, str] = {cid: c["sql"] for cid, c in CONSULTAS.items()}
_SQL.update({f"tarea:{tid}": t["sql"] for tid, t in TAREAS.items()})
_SQL[tareas.ID_PODAL] = tareas.SQL_PODAL_RECIENTE      # no es una tarjeta: dice qué vacas con renguera ya tienen un tratamiento en DelPro
_SQL["ordeno"] = ORDENO_SQL


def _sql_de(consulta_id: str, tambo: str) -> str:
    """La consulta registrada, lista para ese tambo: las de Tareas y las del Dashboard llevan su rebaño. Todo lo que corra
    algo de `_SQL` pasa por acá."""
    texto = _SQL[consulta_id]
    return (tareas if consulta_id.startswith("tarea") else resumen).consulta(texto, tambo)


_SQL["ordeno_vivo"] = ORDENO_VIVO_SQL
_SQL["ordeno_inc"] = ORDENO_INC_SQL
_SQL["ordeno_alarmas"] = ORDENO_ALARMAS_SQL
_SQL["mantenimiento"] = mantenimiento.MANTENIMIENTO_SQL
# "rutina_grupos"/"rutina_ordenos_dia" NO se registran acá: dependen del tipo
# de sala del tambo (ver salas/), así que todo llamador pasa el SQL armado en
# el momento con `salas.de(tambo)` — nunca caen al registro fijo de `_SQL`.
_SQL["rutina_grupos_nombres"] = rutina.SQL_GRUPOS_NOMBRES
# "salud_rcs_grupo"/"salud_rcs_vacas"/"salud_conductividad"/
# "salud_produccion_rodeo"/"salud_atencion"/"salud_bcs_vacas" TAMPOCO se
# registran acá (mismo motivo que "rutina_grupos"): necesitan el filtro de
# "grupos de ordeñe reales" de `salas.de(tambo).sql_grupos()`, que varía por
# tambo — ver salud.sql_*(grupos_sql) y _refresh_salud_async más abajo.
# "salud_atencion_v2" tampoco se registra acá por el mismo motivo desde que
# salud.sql_atencion_v2() pasó a tomar el filtro de grupos por tambo (y, para
# rotativa/convencional, si incluye o no las señales de CMSMilkYield) — ver
# api_salud_atencion_v2 más abajo.
# "herencia_madres" NO se registra acá: necesita un tope de filas más alto que
# el genérico (hay más madres que 5.000) y se cachea aparte — ver
# `_historia_madres` más abajo.
_SQL["resumen_produccion_diaria"] = resumen.SQL_PRODUCCION_DIARIA
_SQL["resumen_animales"] = resumen.SQL_ANIMALES
_SQL["resumen_altas_bajas"] = resumen.SQL_ALTAS_BAJAS_AYER
_SQL["resumen_promedio_general"] = resumen.SQL_PRODUCCION_PROMEDIO_GENERAL

# KPIs del dashboard. El día sobre el que se calculan se busca ANTES, aparte (`resumen.SQL_ULTIMO_DIA_COMPLETO`), y acá
# entra como una fecha. Con la búsqueda metida en esta misma consulta SQL Server pedía 8 MB de memoria y, con la PC
# apretada, quedaba hasta 3 minutos esperándolos (08/12/2026); partido pide 2 y 0,5.
def sql_kpis(fecha) -> str:
    dia = f"'{datetime.date.fromisoformat(str(fecha)[:10]).isoformat()}'" if fecha else "NULL"
    return f"""
    SELECT
      -- Los kg del día salían de acá SIN separar la leche sin identificar, y
      -- el dashboard los mostraba al lado de "Producción diaria" (que sí la
      -- separa): dos números distintos del mismo día, uno arriba del otro.
      -- Ahora el dashboard usa el de `resumen.SQL_PRODUCCION_DIARIA`, que
      -- además trae la variación contra el día anterior, y esta subconsulta
      -- —que escanea AnimalDaily entero— quedó sin ningún consumidor.
      -- `b.Number > 0` SACA EL COMODÍN, y no es un detalle: DelPro le carga
      -- toda la leche sin identificar a UN animal ficticio (`Number = 0`, ver
      -- CLAUDE.md), que sin este filtro se contaba como una vaca más. Medido el
      -- 24/08/2026 en La Ponderosa: 1.566 contra las 1.565 reales, todos los
      -- días. Es el mismo criterio que ya usa `resumen.SQL_PRODUCCION_DIARIA`,
      -- y por no compartirlo las dos tarjetas del dashboard mostraban números
      -- distintos para el mismo día.
      (SELECT COUNT(DISTINCT b.OID) FROM {resumen.ORDENOS}
         WHERE ad.GCRecord IS NULL AND b.Number > 0 AND {resumen.DIA_DEL_TAMBO}
           AND ad.Date = {dia}) AS vacas_en_ordeno,
      (SELECT COUNT(*) FROM SessionMilkYield
         WHERE DIA_TAMBO(BeginTime) = {dia}) AS ordenos_ultimo_dia,
      (SELECT COUNT(*) FROM BasicAnimal b
         WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0
           AND {resumen.HOY_DEL_TAMBO}) AS animales_activos,
      (SELECT COUNT(*) FROM AnimalReproductionInfo r
         JOIN BasicAnimal b ON b.OID = r.Animal
         WHERE r.GCRecord IS NULL AND r.IsPregnant = 1
           AND b.GCRecord IS NULL AND b.ExitDate IS NULL AND {resumen.HOY_DEL_TAMBO}) AS prenadas
"""

# Consultas que alimentan el dashboard: se precalientan primero.
DASHBOARD_IDS = ["produccion_30d", "estado_reproductivo"]

# Caché en memoria para consultas predefinidas (la base DelPro no tiene índices
# para estas agregaciones y en frío pueden tardar minutos).
_CACHE_TTL_S = 600
_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def _cache_get(key: str, allow_stale: bool = False, ttl: float = _CACHE_TTL_S):
    with _cache_lock:
        item = _cache.get(key)
    if not item:
        return None, False
    fresh = time.time() - item[0] < ttl
    if fresh or allow_stale:
        return item[1], fresh
    return None, False


def _cache_set(key: str, value: dict):
    with _cache_lock:
        _cache[key] = (time.time(), value)


_refreshing: set = set()

# Último `db.TablaNoDisponibleError` de cada clave (se limpia si una consulta
# posterior tiene éxito). A diferencia de un error de conexión o de RAM, "esta
# tabla no existe en esta base" es un hecho ESTRUCTURAL de la instalación (la
# misma DDM de DelPro con hardware/sala distinto — cámara BCS, controlador de
# rotativa, etc.) que no se arregla reintentando: sin esto, el llamador se
# queda para siempre en "calentando" sin forma de saber que en realidad nunca
# va a resolver. Vive en memoria (como `_cache`/`_refreshing`): un reinicio
# del proceso vuelve a intentar todo de cero.
_errores_tabla: dict[str, str] = {}

# Si esta base tiene `BcsDailyData` (cámara BCS, add-on de hardware — ver
# salud.sql_bcs_vacas/sql_atencion_v2). Mismo criterio que `_errores_tabla`:
# es un hecho estructural de la instalación, no cambia mientras el proceso
# está corriendo, así que se consulta una sola vez (OBJECT_ID es metadata,
# instantáneo) y se cachea para siempre.
_tiene_bcs: dict[str, bool] = {}
_tiene_bcs_lock = threading.Lock()


def _tiene_bcs_de(tambo: str) -> bool:
    with _tiene_bcs_lock:
        if tambo in _tiene_bcs:
            return _tiene_bcs[tambo]
    try:
        data = db.run_query("SELECT OBJECT_ID('BcsDailyData') AS oid", tambo=tambo)
        existe = data["rows"][0][0] is not None
    except Exception as exc:  # noqa: BLE001
        _registrar("_tiene_bcs_de", exc)
        return False  # ante la duda, se arma la consulta sin BCS: degrada, no rompe. NO se guarda: un corte de la base no tiene que esconder la cámara hasta reiniciar
    with _tiene_bcs_lock:
        _tiene_bcs[tambo] = existe
    return existe


def _clave(tambo: str, consulta_id: str) -> str:
    return f"{tambo}:{consulta_id}"


# Lo que falla dos veces seguidas no se vuelve a probar desde una pantalla por un rato: el modo televisor pide
# el Tablero cada 30 s, y una consulta que siempre vence (o un ingreso que la usina rechaza) se repetiría sin parar.
# Si lo que falló es la base, la espera arranca en `ESPERA_BASE_S` y se duplica: una base que vuelve se ve enseguida.
ESPERA_TRAS_FALLO_S = 600
ESPERA_BASE_S = 60
_fallos: dict[str, tuple[int, float]] = {}      # clave -> (fallos seguidos, cuándo fue el último)
_motivos: dict[str, tuple[str, bool]] = {}      # clave -> (el motivo para la pantalla, si falló la base)

# El registro de errores: lo mismo se anota una vez por hora, no en cada intento.
REPETIR_REGISTRO_S = 3600
_registrados: dict[tuple, float] = {}
RUTA_REGISTRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs_panel", "errores.log")


def _registrar(que: str, exc: BaseException):
    """Anota un error que la pantalla no muestra. Va el tipo, el código de SQL y la línea, NUNCA el texto: puede traer
    direcciones, usuarios o claves."""
    que = ":".join(str(que).split(":")[:3])
    codigos = re.findall(r"\[([0-9A-Z]{5})\]|\((\d+)\)", str(exc)) if isinstance(exc, db.pyodbc.Error) else []
    codigo = " ".join(dict.fromkeys(a or b for a, b in codigos))
    _registrar_linea((que, type(exc).__name__, codigo),
                     f"{que}: {type(exc).__name__} {codigo}".rstrip() + f" en {_donde(exc)}")


def _registrar_linea(marca: tuple, texto: str):
    ahora = time.time()
    with _cache_lock:
        if ahora - _registrados.get(marca, 0) < REPETIR_REGISTRO_S:
            return
        if len(_registrados) > 2000:
            _registrados.clear()
        _registrados[marca] = ahora
    app.logger.warning("%s", texto)


def _donde(exc: BaseException) -> str:
    """El archivo y la línea de LactIA donde se originó."""
    lugar, tb = "?", exc.__traceback__
    while tb:
        archivo = tb.tb_frame.f_code.co_filename
        if os.path.dirname(os.path.abspath(archivo)).startswith(os.path.dirname(os.path.abspath(__file__))):
            lugar = f"{os.path.basename(archivo)}:{tb.tb_lineno}"
        tb = tb.tb_next
    return lugar


def iniciar_registro_de_errores(ruta: str = RUTA_REGISTRO):
    """Los avisos y errores de la aplicación quedan además en un archivo de esta PC (fuera de git, hasta 4 MB). Lo arranca
    `servidor.py`: las pruebas y los diagnósticos no escriben en él."""
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        manejador = logging.handlers.RotatingFileHandler(ruta, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        app.logger.warning("No se pudo abrir el archivo de errores")
        return None
    manejador.setLevel(logging.WARNING)
    manejador.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(manejador)
    return manejador


def _motivo_de(exc: BaseException) -> str:
    """Por qué falló, en palabras y sin el texto del error."""
    if isinstance(exc, db.TablaNoDisponibleError):
        return "esta base no tiene los datos que hacen falta"
    texto = str(exc)
    if isinstance(exc, db.pyodbc.Error):
        if re.search(r"\b(701|802|8645|8651)\b", texto):
            return "a la base de datos no le alcanzó la memoria"
        if re.search(r"\b(18456|4060)\b|28000", texto):
            return "la base de datos no aceptó el usuario"
        if "HYT00" in texto:
            return "la consulta tardó demasiado"
        if re.search(r"08S?0\d|HYT01", texto):
            return "la base de datos no contesta"
        return "la base de datos devolvió un error"
    return "hubo un error al calcularlo"


def _anotar_resultado(key: str, anduvo: bool, exc: BaseException | None = None):
    with _cache_lock:
        if anduvo:
            _fallos.pop(key, None)
            _motivos.pop(key, None)
            _para_el_disco.add(key)
        else:
            _fallos[key] = (_fallos.get(key, (0, 0))[0] + 1, time.time())
            if exc is not None:
                _motivos[key] = (_motivo_de(exc), isinstance(exc, db.pyodbc.Error))
    if exc is not None and not anduvo:
        _registrar(key, exc)


def _pausa_tras(veces: int) -> float:
    """Cuánto se espera después de `veces` fallos seguidos de la base."""
    return 0 if veces < 2 else min(ESPERA_BASE_S * 2 ** min(veces - 2, 10), ESPERA_TRAS_FALLO_S)


def _falta_esperar(key: str) -> float:
    """Los segundos que faltan para volver a probar `key` (0 = ya se puede). No toma el candado."""
    veces, ultimo = _fallos.get(key, (0, 0))
    pausa = _pausa_tras(veces) if _motivos.get(key, ("", False))[1] else ESPERA_TRAS_FALLO_S if veces >= 2 else 0
    return max(0, pausa - (time.time() - ultimo))


def _en_espera(key: str) -> bool:
    with _cache_lock:
        return _falta_esperar(key) > 0


def _ocupada(key: str) -> bool:
    """No hay que arrancar el cálculo de `key`: ya está en marcha o viene fallando. Se llama CON `_cache_lock` tomado."""
    return key in _refreshing or _falta_esperar(key) > 0


def _de_fondo(key: str, calcular):
    """Corre `calcular()` (que deja lo suyo en el caché) en un hilo aparte: una sola vez a la vez por `key`, sin insistir si
    viene fallando y anotando cómo salió, para que la pantalla diga el motivo."""
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            calcular()
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


def _fallo_de(key: str) -> str | None:
    """El aviso para la pantalla si `key` falló las últimas veces y todavía no se vuelve a probar."""
    with _cache_lock:
        falta = _falta_esperar(key)
        motivo = _motivos.get(key, ("la lectura falló", False))[0]
    if not falta:
        return None
    minutos = max(1, round(falta / 60))
    return f"No se pudo leer: {motivo}. Se puede volver a probar en {minutos} minuto{'s' if minutos > 1 else ''}."


def _esperando(key: str, mensaje: str, **extra):
    """La respuesta cuando todavía no hay nada que mostrar: «calculando» (202, el navegador reintenta) o, si el cálculo
    viene fallando, el error, que corta los reintentos."""
    fallo = _fallo_de(key)
    if fallo:
        return jsonify({"error": fallo}), 503
    return jsonify({"calentando": True, **extra, "mensaje": mensaje}), 202


def _recalcular(key: str, traer):
    """Calcula `key` ACÁ (se espera) y lo guarda. Si ya lo está calculando otro hilo no se repite; si falla
    queda lo anterior."""
    with _cache_lock:
        if key in _refreshing:
            return
        _refreshing.add(key)
    try:
        _cache_set(key, traer())
        _anotar_resultado(key, True)
        with _cache_lock:
            _errores_tabla.pop(key, None)
    except db.TablaNoDisponibleError as exc:
        _anotar_resultado(key, False, exc)
        with _cache_lock:
            _errores_tabla[key] = str(exc)
    except Exception as exc:  # noqa: BLE001
        _anotar_resultado(key, False, exc)
    finally:
        with _cache_lock:
            _refreshing.discard(key)


def _de_cuando(key: str, ttl: float = _CACHE_TTL_S) -> dict:
    """{} si lo guardado en `key` está al día (o no hay nada). Si venció, {"vencido": True, "leido": cuándo se
    calculó}: así una pantalla puede mostrarlo sin hacerlo pasar por un dato de ahora."""
    with _cache_lock:
        item = _cache.get(key)
    if not item or time.time() - item[0] < ttl:
        return {}
    return {"vencido": True, "leido": datetime.datetime.fromtimestamp(item[0]).isoformat(timespec="seconds")}


def _refresh_async(tambo: str, consulta_id: str, sql=None):
    """Refresca una consulta en segundo plano (una sola vez a la vez).

    `sql`: None = la registrada en `_SQL[consulta_id]` (el caso normal, un
    texto fijo para todos los tambos). Algunas pocas consultas SÍ varían según
    el tipo de sala del tambo (p.ej. "qué grupos ordeñan de verdad" — ver
    `salas/__init__.py`), y ahí el llamador arma el texto en el momento. Puede
    ser también una función que devuelve el texto: se la llama en el hilo que
    refresca (ver `_sql_salud`)."""
    key = _clave(tambo, consulta_id)
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            texto = sql() if callable(sql) else sql
            resultado = db.run_query(texto if texto is not None else _sql_de(consulta_id, tambo), tambo=tambo)
        except db.TablaNoDisponibleError as exc:
            with _cache_lock:
                _errores_tabla[key] = str(exc)
            _anotar_resultado(key, False, exc)
            return
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
            return
        finally:
            with _cache_lock:
                _refreshing.discard(key)
        _cache_set(key, resultado)
        _anotar_resultado(key, True)
        with _cache_lock:
            _errores_tabla.pop(key, None)

    threading.Thread(target=worker, daemon=True).start()


# --- Lo calculado, en el disco (ver `cache_disco.py`) -------------------------
# Las claves que se pueden guardar: las de los cálculos de fondo que salieron bien.
_para_el_disco: set = set()
_en_el_disco: dict[str, float] = {}             # clave -> de cuándo es lo que está guardado
CACHE_DISCO_CADA_S = 60
# Lo que es de ahora (el ordeño en vivo), lo que sale de afuera y lo que lleva precios se vuelve a leer: un reinicio tiene que
# servir para verlo nuevo.
_NO_AL_DISCO = ("ordeno", "sala_", "alim_", "tablero", "unidades", "detallado", "laser", "ficha", "__ficha")


@functools.lru_cache(maxsize=1)
def _huella_del_codigo() -> str:
    """Cambia con cualquier `.py`: un dato calculado por la versión anterior puede tener otra forma."""
    raiz, h = os.path.dirname(os.path.abspath(__file__)), hashlib.sha256()
    for carpeta in (raiz, os.path.join(raiz, "salas"), os.path.join(raiz, "rutas")):
        for nombre in sorted(n for n in os.listdir(carpeta) if n.endswith(".py")):
            with open(os.path.join(carpeta, nombre), "rb") as f:
                h.update(nombre.encode() + f.read())
    return h.hexdigest()


def _huella_en_disco(key: str) -> str | None:
    """Con qué se calculó `key`: la consulta (si es una fija) o el código, y contra qué base. None = no se guarda."""
    tambo, _, consulta_id = key.partition(":")
    if not consulta_id or consulta_id.startswith(_NO_AL_DISCO) or not tambos.existe(tambo) or tambos.borrado(tambo):
        return None
    con = tambos.conexion(tambo)
    hecho_con = _SQL.get(consulta_id) or _huella_del_codigo()
    return hashlib.sha256(f"{con.get('server')}|{con.get('database')}|{dia_tambo.manual(tambo)}|{hecho_con}".encode()).hexdigest()


def _cache_del_disco():
    """Trae lo guardado, con la hora en que se calculó: lo vencido se muestra igual que siempre y se recalcula aparte."""
    datos = cache_disco.leer(_huella_en_disco)
    with _cache_lock:
        for key, item in datos.items():
            _cache.setdefault(key, item)
            _para_el_disco.add(key)
            _en_el_disco[key] = item[0]


def _cache_al_disco():
    """Guarda lo que cambió desde la vuelta anterior y quita lo que ya no está."""
    with _cache_lock:
        nuevos = {k: _cache[k] for k in _para_el_disco if k in _cache and _en_el_disco.get(k) != _cache[k][0]}
        idos = [k for k in _en_el_disco if k not in _cache]
        _para_el_disco.intersection_update(_cache)
    con_huella = {k: (cuando, h, valor) for k, (cuando, valor) in nuevos.items() if (h := _huella_en_disco(k))}
    if con_huella:
        cache_disco.guardar(con_huella)
    if idos:
        cache_disco.quitar(idos)
    with _cache_lock:
        _en_el_disco.update({k: item[0] for k, item in nuevos.items()})
        for k in idos:
            _en_el_disco.pop(k, None)


def iniciar_cache_en_disco():
    """Lo llama `servidor.py` antes del precalentado, nunca al importar `app`. Un problema con el archivo no frena el arranque."""
    try:
        _cache_del_disco()
    except Exception as exc:  # noqa: BLE001
        _registrar("cache en disco (leer)", exc)

    def vigilar():
        while True:
            time.sleep(CACHE_DISCO_CADA_S)
            try:
                _cache_al_disco()
            except Exception as exc:  # noqa: BLE001
                _registrar("cache en disco (guardar)", exc)

    threading.Thread(target=vigilar, daemon=True).start()
    # Lo que vino del disco se analiza con la hora en que empieza el día de cada tambo: se lee sin esperar a otra consulta.
    threading.Thread(target=lambda: [dia_tambo.leer(t) for t in tambos.ids()], daemon=True).start()


def _run_consulta(consulta_id: str, tambo: str, sql: str | None = None) -> dict:
    # Si hay dato (aunque esté vencido) se sirve al instante; si venció,
    # se refresca en segundo plano para la próxima vez. `sql`: ver _refresh_async.
    key = _clave(tambo, consulta_id)
    value, fresh = _cache_get(key, allow_stale=True)
    if value is not None:
        if not fresh:
            _refresh_async(tambo, consulta_id, sql)
        return value
    data = db.run_query(sql if sql is not None else _sql_de(consulta_id, tambo), tambo=tambo)
    _cache_set(key, data)
    _anotar_resultado(key, True)
    return data


def _consulta_al_dia(consulta_id: str, tambo: str, sql: str | None = None, **opciones) -> dict:
    """La consulta con datos de no más de `_CACHE_TTL_S`: si lo guardado venció (o no
    hay nada) se consulta ACÁ y se espera. Es para lo que corre solo y no puede
    decidir con una foto vieja (el aviso de las horas fijas); las pantallas usan
    `_cache_get` + `_refresh_async`, que no esperan.

    `sql`: como en `_refresh_async`. `opciones`: lo demás que reciba `db.run_query`."""
    key = _clave(tambo, consulta_id)
    data, _ = _cache_get(key)
    if data is None:
        data = db.run_query(sql if sql is not None else _sql_de(consulta_id, tambo), tambo=tambo, **opciones)
        _cache_set(key, data)
    return data


def _calcular_kpis(tambo: str) -> dict:
    # La segunda consulta solo corre si en los últimos 60 días no hay ningún día completo: una base atrasada.
    for consulta in (resumen.SQL_ULTIMO_DIA_COMPLETO, resumen.SQL_ULTIMO_DIA_COMPLETO_ATRASADO):
        ultimo = db.run_query(consulta, tambo=tambo)
        fecha = ultimo["rows"][0][0] if ultimo["rows"] else None
        if fecha:
            break
    kpis = db.run_query(resumen.consulta(sql_kpis(fecha), tambo), validate=False, tambo=tambo)
    fila = dict(zip(kpis["columns"], kpis["rows"][0])) if kpis["rows"] else {}
    fila["fecha_dato"] = fecha
    _cache_set(_clave(tambo, "__kpis__"), fila)
    return fila


def _refresh_kpis_async(tambo: str):
    """Recalcula los KPIs en segundo plano (una sola vez a la vez)."""
    key = _clave(tambo, "__kpis__")

    def calcular():
        _calcular_kpis(tambo)

    _de_fondo(key, calcular)


def _kpis(tambo: str) -> dict | None:
    """Los KPIs del tambo para una pantalla: lo guardado al instante, aunque haya vencido, y si venció
    (o no hay nada) se recalculan en segundo plano. Sin esto quedaban los del arranque del proceso, y
    de `fecha_dato` sale la fecha por defecto de la Rutina."""
    kpis, fresco = _cache_get(_clave(tambo, "__kpis__"), allow_stale=True)
    if not fresco:
        _refresh_kpis_async(tambo)
    return kpis


SIN_DIA_COMPLETO = (f"No se encontró ningún día completo en la base (con {resumen.VACAS_MIN_DIA} vacas o más "
                    f"con el total del día).")


def _sin_fecha_por_defecto(tambo: str, kpis: dict | None, como_seguir: str = ""):
    """La respuesta de las pantallas que abren en el último día completo, cuando `_kpis` no trae fecha.

    Sin indicadores todavía: «calculando» (202, el navegador reintenta). Ya calculados y sin ningún día completo no hay
    nada que esperar: se dice, en vez de quedar «calculando» para siempre."""
    if kpis is None:
        return _esperando(_clave(tambo, "__kpis__"), "Calculando fecha por defecto…")
    return jsonify({"error": f"{SIN_DIA_COMPLETO} {como_seguir}".strip()}), 404


def _calcular_resumen_animales(tambo: str) -> dict:
    """Composición del rodeo (donut vacas/novillas) + indicadores de
    reproducción + DIM promedio + altas/bajas de ayer, todo en un cálculo."""
    animales = db.run_query(resumen.consulta(resumen.SQL_ANIMALES, tambo), tambo=tambo)
    fila = dict(zip(animales["columns"], animales["rows"][0])) if animales["rows"] else {}
    ab = db.run_query(resumen.consulta(resumen.SQL_ALTAS_BAJAS_AYER, tambo), tambo=tambo)
    fila_ab = dict(zip(ab["columns"], ab["rows"][0])) if ab["rows"] else {}
    kpis, _ = _cache_get(_clave(tambo, "__kpis__"), allow_stale=True)
    fecha_dato = kpis.get("fecha_dato") if kpis else None
    dim_promedio = None
    if fecha_dato:
        r = db.run_query(resumen.consulta(resumen.sql_dim_promedio(str(fecha_dato)[:10]), tambo), tambo=tambo)
        if r["rows"] and r["rows"][0][0] is not None:
            dim_promedio = round(r["rows"][0][0])
    resultado = {**fila, "altas_ayer": fila_ab.get("altas") or 0, "bajas_ayer": fila_ab.get("bajas") or 0,
                 "dim_promedio": dim_promedio}
    _cache_set(_clave(tambo, "__resumen_animales__"), resultado)
    return resultado


def _calcular_resumen_grupo(tambo: str) -> dict:
    """Producción media por grupo (30 días): SOLO los grupos de ordeño reales
    + el promedio general del tambo como referencia. "Grupo de ordeño real"
    depende del tipo de sala del tambo — ver `salas/`: en una rotativa sale de
    `CMSGroupMilkSetting.EnableMilking` (la única fuente correcta ahí, porque
    esa base puede compartir instalación con otro tambo); en una convencional,
    de la producción real en `AnimalDaily` (esa base es de un solo tambo, sin
    riesgo de mezclar corrales ajenos)."""
    grupos_data = db.run_query(salas.de(tambo).sql_grupos_resumen(), tambo=tambo)
    grupos = [r[0] for r in grupos_data["rows"]]
    grupos_set = set(grupos)
    todo = db.run_query(resumen.consulta(resumen.SQL_PRODUCCION_GRUPO_30D, tambo), tambo=tambo)
    idx = {c: i for i, c in enumerate(todo["columns"])}
    columnas = ["fecha", "grupo", "promedio_kg"]
    filas = [[r[idx["fecha"]], r[idx["grupo"]], r[idx["promedio_kg"]]]
             for r in todo["rows"] if r[idx["grupo"]] in grupos_set]
    general = db.run_query(resumen.consulta(resumen.SQL_PRODUCCION_PROMEDIO_GENERAL, tambo), tambo=tambo)
    resultado = {"grupos": grupos, "nombres": _nombres_grupos(tambo),
                 "detalle": {"columns": columnas, "rows": filas}, "general": general}
    _cache_set(_clave(tambo, "__resumen_grupo__"), resultado)
    return resultado


def _refresh_rutina_async(tambo: str, fecha: str):
    """Recalcula la rutina de ordeño de un día en segundo plano (consulta
    parametrizada por fecha, no vive en el registro fijo _SQL). La consulta
    depende del tipo de sala del tambo — ver `salas/`."""
    key = _clave(tambo, f"rutina:{fecha}")

    def calcular():
        _cache_set(key, db.run_query(salas.de(tambo).sql_rutina(fecha), tambo=tambo,
                                      max_rows=rutina.MAX_FILAS_DIA))

    _de_fondo(key, calcular)


def _refresh_identificacion_async(tambo: str, desde: str, hasta: str):
    """% real de identificación por día (`sql_identificacion`), en segundo
    plano. Hace falta en las dos salas: "Rutina de ordeño" calcula "Vacas
    identificadas" contando `rp == 0` sobre las visitas de `sql_rutina`, y esa
    consulta descarta en silencio los ordeños sin identificar en las dos
    (la convencional por una causa nunca confirmada en producción; la
    rotativa porque `sql_rutina` todavía filtra `IDTime IS NOT NULL`) — acá,
    con el mismo criterio Number=0 pero sin ese descarte, sale el número
    real. Ver `rutina._analizar_sesion` (`identificacion_pct`)."""
    key = _clave(tambo, f"identificacion:{desde}:{hasta}")

    def calcular():
        _calcular_identificacion(tambo, desde, hasta)

    _de_fondo(key, calcular)


def _calcular_identificacion(tambo: str, desde: str, hasta: str) -> dict:
    """{día: % real de identificación} del rango, y lo deja guardado."""
    sala = salas.de(tambo)
    data = db.run_query(sala.sql_identificacion(desde, hasta), tambo=tambo)
    por_dia = {d["fecha"]: d["pct_identificacion"] for d in sala.armar_identificacion(
        data["columns"], data["rows"])}
    _cache_set(_clave(tambo, f"identificacion:{desde}:{hasta}"), por_dia)
    return por_dia


def _identificacion_pct_de(tambo: str, desde: str, hasta: str, fecha: str) -> float | None:
    """`por_dia.get(fecha)` del caché de arriba, disparando el refresco si
    hace falta. None si todavía no está lista — en ese caso el llamador sigue
    usando el conteo por sesión de siempre.

    Aplica a las DOS salas: la rotativa tiene el MISMO problema que la
    convencional, solo que en otra consulta — `rutina.sql_rutina` todavía
    filtra `IDTime IS NOT NULL` (ver su docstring, y el de `sql_rendimiento`
    que sí se corrigió), así que el conteo por sesión de "Vacas identificadas"
    daba siempre 100% ahí también. Medido en La Ponderosa: la tarjeta
    "Identificación de ordeños" (`sql_identificacion`, sin ese filtro) daba
    97,65% el mismo día que "Rutina de ordeño" mostraba 100%."""
    key = _clave(tambo, f"identificacion:{desde}:{hasta}")
    data, fresh = _cache_get(key, allow_stale=True)
    if data is None:
        _refresh_identificacion_async(tambo, desde, hasta)
        return None
    if not fresh:
        _refresh_identificacion_async(tambo, desde, hasta)
    return data.get(fecha)


def _warmup(tambo: str):
    """Precalienta el caché de un tambo en segundo plano. Como SQL Express corre
    con muy poca memoria, se ejecuta TODO en serie (Semaphore por servidor en
    db.py): primero lo que necesita el dashboard, después las consultas pesadas."""
    try:
        _calcular_kpis(tambo)
        _anotar_resultado(_clave(tambo, "__kpis__"), True)
    except Exception as exc:  # noqa: BLE001
        _registrar("_warmup", exc)
        pass
    try:
        _calcular_resumen_animales(tambo)
        _anotar_resultado(_clave(tambo, "__resumen_animales__"), True)
    except Exception as exc:  # noqa: BLE001
        _registrar("_warmup", exc)
        pass
    try:
        _calcular_resumen_grupo(tambo)
        _anotar_resultado(_clave(tambo, "__resumen_grupo__"), True)
    except Exception as exc:  # noqa: BLE001
        _registrar("_warmup", exc)
        pass
    prioridad = DASHBOARD_IDS + ["ordeno", "ordeno_vivo"] + \
        [f"tarea:{t}" for t in TAREAS] + [tareas.ID_PODAL] + \
        ["ordeno_inc", "ordeno_alarmas", "mantenimiento", "rutina_grupos",
         "resumen_produccion_diaria", "top_vacas", "curva_lactancia", "prod_por_lactancia"]
    restantes = [c for c in CONSULTAS if c not in prioridad]
    for consulta_id in prioridad + restantes:
        try:
            # "rutina_grupos" depende del tipo de sala (ver salas/); el resto
            # de las IDs son consultas fijas para todos los tambos.
            sql = salas.de(tambo).sql_grupos() if consulta_id == "rutina_grupos" else None
            # De a una y esperando: lo que vino del disco vencido se vuelve a leer acá, no en cuarenta hilos a la vez.
            _consulta_al_dia(consulta_id, tambo, sql)
            _anotar_resultado(_clave(tambo, consulta_id), True)
        except Exception as exc:  # noqa: BLE001
            _registrar("_warmup", exc)
            pass


def iniciar_precalentado():
    """Precalienta en segundo plano el tambo por defecto; los demás se calientan la primera vez que se los selecciona en
    el listbox.

    Lo llama `servidor.py` y no se hace al importar `app`: las pruebas, precalentar.py y los diagnósticos también la
    importan, y cada uno salía a consultar la base de ese tambo por su cuenta."""
    threading.Thread(target=_warmup, args=(tambos.DEFAULT_TAMBO,), daemon=True).start()


_calentados: set = set()
_calentados_lock = threading.Lock()


def _tambo_del_request() -> str:
    """Lee el tambo del request (query param o body) y lo valida. Además,
    dispara el warmup del tambo la primera vez que se lo usa.

    El query param se mira SIEMPRE, incluso en POST: varias pantallas mandan
    `?tambo=...` en la URL también para guardar (parámetros reproductivos,
    configuración de sala). Nunca se notó que un POST sin `tambo` en el body
    caía en el tambo por defecto porque hasta ahora el único tambo real era
    "ponderosa" — que ES el default. Con un segundo tambo (San José) guardar
    su configuración terminaba escribiendo silenciosamente sobre "ponderosa".

    Un tambo ajeno, dado de baja o borrado corta con 403. Sin nombrar ninguno (o uno que no existe) toca el de por defecto
    de la sesión: el de la instalación, o el primero de los suyos.
    """
    tambo = request.args.get("tambo", "")
    if not tambo and request.method != "GET":
        # Solo se mira el body si REALMENTE es JSON. `request.json` a secas
        # levanta 415 con cualquier otro content-type, y hay POST que no son
        # JSON: la carga del check-list viaja como multipart porque lleva las
        # fotos adentro (ver api_checklist_guardar). Se sigue usando `.json`
        # y no `get_json(silent=True)` para que un JSON MAL FORMADO siga
        # fallando fuerte en vez de caer callado al tambo por defecto — que es
        # el bug que explica esta función.
        if request.is_json:
            tambo = (request.json or {}).get("tambo", "")
        else:
            tambo = request.form.get("tambo", "")
    if tambo and tambos.borrado(tambo):          # también en las rutas sin sesión
        _negar(_TAMBO_BORRADO)
    if tambo and tambos.existe(tambo):
        _exigir_tambo(tambo)
    else:
        tambo = _tambo_por_defecto()
        if tambo is None:
            _negar("Tu usuario no tiene ningún tambo habilitado. Pedíselo a un administrador.")
    with _calentados_lock:
        nuevo = tambo not in _calentados
        if nuevo:
            _calentados.add(tambo)
    # El de por defecto no: ése lo precalienta `iniciar_precalentado` al arrancar el servidor.
    if nuevo and tambo != tambos.DEFAULT_TAMBO:
        threading.Thread(target=_warmup, args=(tambo,), daemon=True).start()
    return tambo


def _version_estaticos() -> str:
    """Marca de versión para los <link>/<script> de /static, sacada de la
    fecha del archivo más nuevo de static/css y static/js.

    Sin esto, un cambio de CSS puede quedar INVISIBLE detrás del caché del
    navegador: pasó al agregar las tipografías -- el servidor ya devolvía la
    hoja nueva y el navegador seguía usando la vieja. En SERVER-DELPRO eso
    significa desplegar un cambio de estilos y que nadie lo vea hasta que
    limpie el caché a mano."""
    ultimo = 0.0
    for carpeta in ("static/css", "static/js", "static/js/pagina"):
        ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), carpeta)
        if not os.path.isdir(ruta):
            continue
        for nombre in os.listdir(ruta):
            try:
                ultimo = max(ultimo, os.path.getmtime(os.path.join(ruta, nombre)))
            except OSError:
                pass
    return str(int(ultimo))


@app.get("/")
def index():
    instalacion = _ve_la_instalacion()
    return render_template("index.html", ia_disponible=ai.api_disponible(),
                            usuario=auth.usuario_actual(), rol=auth.rol_actual(),
                            paginas_visibles=[p for p in auth.paginas_visibles() if p != "iot" or instalacion],
                            ve_instalacion=instalacion, es_superadmin=auth.es_superadmin(),
                            tambo_de_ingreso=session.pop("tambo_de_ingreso", ""), v=_version_estaticos(),
                            version=versiones.para_la_pantalla())


@app.get(pagina_web.RUTA)
def guion_de_la_pagina():
    """El guion de la página principal: las partes de static/js/pagina, unidas (ver `pagina_web.py`)."""
    return Response(pagina_web.guion(), mimetype="text/javascript")


# --- Página "⚙ Configuración": conexión, hardware y proveedores por tambo ---
CATALOGOS_CONFIGURACION = {
    "sistema_actividad": [{"id": i, "label": configuracion_tambo.SISTEMAS_ACTIVIDAD_LABEL[i]}
                          for i in configuracion_tambo.SISTEMAS_ACTIVIDAD],
    "caudalimetro": [{"id": i, "label": configuracion_tambo.CAUDALIMETROS_LABEL[i]}
                     for i in configuracion_tambo.CAUDALIMETROS],
    "usina_lactea": [{"id": i, "label": configuracion_tambo.USINAS_LACTEAS_LABEL[i]}
                     for i in configuracion_tambo.USINAS_LACTEAS],
    "sistema_alimentacion": [{"id": i, "label": configuracion_tambo.SISTEMAS_ALIMENTACION_LABEL[i]}
                             for i in configuracion_tambo.SISTEMAS_ALIMENTACION],
    "sala": [{"id": i, "label": configuracion_tambo.SALAS_LABEL[i]} for i in configuracion_tambo.SALAS],
    "solidos_fuente": [{"id": i, "label": configuracion_tambo.SOLIDOS_FUENTES_LABEL[i]}
                       for i in configuracion_tambo.SOLIDOS_FUENTES],
}


def _precios_del_tambo(tambo: str) -> dict:
    """La planilla de precios del tambo con lo que cargó en ⚙ Configuración por encima: el dólar (convierte lo que
    la planilla tiene en USD) y el precio de la leche en pesos (manda sobre todo lo demás para la leche).
    TODO lo que valúa leche o insumos pasa por acá: leer la planilla directo ignoraría lo configurado."""
    cfg = configuracion_tambo.config_de(tambo)
    precio, tc = cfg.get("precio_leche"), cfg.get("tipo_cambio")
    try:
        pr = precios_alimentos.leer(configuracion_tambo.ruta_precios(tambo))
    except Exception as exc:  # noqa: BLE001 - sin planilla legible, el precio configurado igual alcanza para la leche
        _registrar("_precios_del_tambo", exc)
        if not precio:
            raise
        pr = {"precios": {}, "precio_litro": None}
    return precios_alimentos.aplicar_precio_leche(precios_alimentos.aplicar_tipo_cambio(pr, tc), precio)


def _precios_para_costear(tambo: str) -> dict:
    """`_precios_del_tambo` más los precios de insumos que dé el sistema del mixer (hoy MixerOne). Para valorizar la
    comida; lo que solo valúa leche sigue con `_precios_del_tambo`, que no sale a la red. Si el mixer no contesta se sigue
    con la planilla y queda dicho en `mixer_error`: la pantalla no puede caerse por eso."""
    pr = _precios_del_tambo(tambo)
    pedir = getattr(proveedores.de(tambo), "precios", None)
    if pedir is None:
        return pr
    try:
        return precios_alimentos.aplicar_precios_del_mixer(pr, pedir())
    except Exception as exc:  # noqa: BLE001
        return {**pr, "mixer_error": str(exc)}


TABLERO_CACHE_TTL_S = 30 * 60
# Cuánto se recuerda que la base no responde antes de volver a probar. Con la
# base caída cada intento de conexión cuesta ~11 segundos de timeout, así que sin
# esto el tablero pagaba un timeout POR INDICADOR: se midió en 43 segundos por
# request, y con el frontend reintentando cada 8 segundos las peticiones se
# apilaban y colgaban la pantalla. Con esto se paga un timeout cada minuto y el
# resto de las llamadas responden al instante con la última lectura buena.
BASE_CAIDA_TTL_S = 60


def _base_responde(tambo: str):
    """None si la base responde; el motivo si no.

    Se prueba UNA vez y se recuerda el resultado un minuto. La pregunta no es
    «¿esta consulta anda?» sino «¿tiene sentido intentar consultar?», y con el
    servidor apagado la respuesta es la misma para todas.
    """
    k = _clave(tambo, "__base_caida__")
    estado, _ = _cache_get(k, allow_stale=False, ttl=BASE_CAIDA_TTL_S)
    if estado is not None:
        return estado.get("motivo")
    try:
        db.run_query("SELECT 1 AS ok", tambo=tambo, max_rows=1, validate=False)
        _cache_set(k, {"motivo": None})
        return None
    except Exception as exc:  # noqa: BLE001
        s = str(exc)
        # El 08001 es "no se pudo abrir la conexión": el servidor no está o no
        # es alcanzable por red. Se distingue de un error de consulta porque lo
        # que hay que hacer al respecto es distinto.
        motivo = ("No hay conexión con el servidor de la base (SERVER-DELPRO). "
                  "El tablero muestra la última lectura de cada indicador."
                  if "08001" in s or "SQLDriverConnect" in s
                  else f"La base no respondió: {s[:120]}")
        _cache_set(k, {"motivo": motivo})
        return motivo

# De qué cálculo sale cada tarjeta del Tablero: lo usan la lectura (para decir cuál venció) y el recálculo.
_TARJETAS_ALIMENTACION = ("costo_litro", "litros_libres_pct", "conversion_lce")
_TARJETAS_RENDIMIENTO = ("horas_ordeno", "horas_ordeno_total", "pct_identificacion", "ordenos_hora",
                         "litros_hora", "vacas_puesto", "vacas_persona", "vueltas_hora", "mangadas_hora")
_TARJETAS_RCS = ("rcs_altas", "rcs_cronicas")


def _ultimo_dia_datos(tambo: str, herd=None, *, al_dia: bool = False, consultar: bool = True) -> datetime.date:
    """Último día COMPLETO de `AnimalDaily` del rebaño `herd`, guardado `TABLERO_CACHE_TTL_S`.

    El tablero tiene que anclar sus ventanas acá y NO en `date.today()`. La base
    viene atrasada varios días (medido el 30/07/2026: el último día completo era
    el 21/07), así que «la última semana» contada desde hoy caía entera en el
    hueco y las tarjetas de Rendimiento Sala salían vacías con la base andando
    perfecto. Es el mismo criterio que ya usan `salud.py` y las pantallas de
    alimentación — ver el `_ANCLA` de salud.py.

    AVANZA cuando se cargan datos nuevos (antes quedaba el primero que se leyó,
    hasta reiniciar). Vencido se sirve igual y se vuelve a consultar aparte;
    `al_dia=True` (lo que corre solo) consulta ACÁ y espera. `consultar=False`
    (base caída) no toca la base. Si la consulta falla queda el anterior, y sin
    ninguno se devuelve hoy SIN guardarlo.
    """
    key = _clave(tambo, f"__ultimo_dia_datos__:{herd}")
    guardado, fresco = _cache_get(key, allow_stale=True, ttl=TABLERO_CACHE_TTL_S)

    def traer():
        data = db.run_query(conciliacion.sql_dias_animaldaily(herd), tambo=tambo, max_rows=60)
        fecha = conciliacion.ultimo_dia_completo(data)["fecha"]
        if fecha:
            return {"fecha": str(fecha)[:10]}
        # La base respondió y no hay ningún día completo en el último mes.
        return _cache_get(key, allow_stale=True)[0] or {"fecha": datetime.date.today().isoformat()}

    if consultar and (guardado is None or (al_dia and not fresco)):
        # Sin pasar por `_recalcular`: acá hay que esperar el dato aunque otro hilo ya lo esté pidiendo.
        try:
            _cache_set(key, traer())
        except Exception as exc:  # noqa: BLE001
            _registrar("_ultimo_dia_datos", exc)
            pass
        guardado, _ = _cache_get(key, allow_stale=True)
    elif consultar and not fresco:
        threading.Thread(target=_recalcular, args=(key, traer), daemon=True).start()
    return datetime.date.fromisoformat(guardado["fecha"]) if guardado else datetime.date.today()


def _poner_al_dia(tambo: str, claves: set, *, insistir: bool = False):
    """Calcula ACÁ, de a una, lo que les falta o se les venció a las tarjetas `claves` del Tablero.

    EN SERIE Y NO EN PARALELO, por el mismo motivo que `_warmup`: esta base
    corre con poca memoria y nueve consultas pesadas a la vez la tumban. Solo se
    calcula lo que de verdad falta o venció: si el tambo ya abrió Alimentación,
    ese cálculo no se rehace.

    Cada cálculo va aparte: el que falla deja lo anterior (que se sigue
    mostrando como dato viejo) y no frena a los demás. El que ya está en marcha
    en otro hilo no se repite ni se espera. El que viene fallando espera
    `ESPERA_TRAS_FALLO_S`, salvo con `insistir` (lo que corre solo).
    """
    claves = set(claves)

    def hace_falta(key, ttl=_CACHE_TTL_S):
        return not _cache_get(key, ttl=ttl)[1] and (insistir or not _en_espera(key))

    # 1. Lo que no sale de la base de DelPro.
    if "ufc" in claves:
        cx, _ = _conexion_laser(tambo)
        if cx and hace_falta(_clave_laser(tambo, cx), LASER_CACHE_TTL_S):
            _recalcular(_clave_laser(tambo, cx), lambda: _laser_traer(cx))
    comida = f"{tambo}:tablero_comida"
    if "retraso_comida" in claves and hace_falta(comida, TABLERO_COMIDA_TTL_S):
        _recalcular(comida, lambda: alimentacion_dia.desde_el_proveedor(proveedores.de(tambo),
                                                                        datetime.date.today()))
    if _base_responde(tambo):
        return                    # sin base no hay con qué: solo se acumularían timeouts
    herd = rebano.por_defecto(tambo)

    # 2. Rutina: los KPIs primero, de ahí sale qué día calcular.
    if "rutina_score" in claves:
        key = _clave(tambo, "__kpis__")
        if hace_falta(key):
            _recalcular(key, lambda: _calcular_kpis(tambo))
        kpis, _ = _cache_get(key, allow_stale=True)
        if kpis and kpis.get("fecha_dato"):
            fecha = str(kpis["fecha_dato"])[:10]
            key = _clave(tambo, f"rutina:{fecha}")
            if hace_falta(key):
                _recalcular(key, lambda: db.run_query(salas.de(tambo).sql_rutina(fecha), tambo=tambo,
                                                      max_rows=rutina.MAX_FILAS_DIA))
            key = _clave(tambo, f"identificacion:{fecha}:{fecha}")
            if hace_falta(key):
                _recalcular(key, lambda: _calcular_identificacion(tambo, fecha, fecha))

    if claves & set(_TARJETAS_RCS):
        key = _clave(tambo, "salud_rcs_grupo")
        if hace_falta(key):
            _recalcular(key, lambda: db.run_query(salud.sql_rcs_por_grupo(salas.de(tambo).sql_grupos()),
                                                  tambo=tambo))

    # 3. Rendimiento de sala, anclado en el último día con datos (que también se pone al día).
    if claves & {*_TARJETAS_RENDIMIENTO, "mortandad_terneros"}:
        ancla = _ultimo_dia_datos(tambo, herd, al_dia=True)
        desde = ancla - datetime.timedelta(days=6)
        key = f"{tambo}:rendimiento:{desde.isoformat()}:{ancla.isoformat()}"
        if claves & set(_TARJETAS_RENDIMIENTO) and hace_falta(key, RENDIMIENTO_CACHE_TTL_S):
            _recalcular(key, lambda: _traer_rendimiento(tambo, desde, ancla))

    for clave, nombre, calcular in (("dias_abiertos", "__tablero_abiertos__", _tablero_dias_abiertos),
                                    ("mortandad_terneros", "__tablero_mortandad__", _tablero_mortandad_terneros)):
        key = _clave(tambo, nombre)
        if clave in claves and hace_falta(key, TABLERO_CACHE_TTL_S):
            _recalcular(key, lambda: calcular(tambo, herd))

    # 4. Alimentación al final: es la más pesada (baja los consumos del mixer por HTTP además de consultar
    #    la base). Se cuida sola de no correr dos veces.
    if claves & set(_TARJETAS_ALIMENTACION) and hace_falta(
            f"{tambo}:alim_conversion:{herd}:{alimentacion.DIAS_DEFECTO}", CONVERSION_CACHE_TTL_S):
        _calentar_alimentacion(tambo, herd)


def _entregas_para_solidos(tambo: str) -> tuple:
    """Las entregas de la usina para la grasa, la proteína y la lactosa de la conversión: (entregas, por qué no hay).

    Cada tambo recibe SOLO las suyas (ver `laserenisima.conexion`). Que no conteste nunca rompe la conversión: se sigue
    con las otras fuentes y se dice por qué."""
    if _planilla_de_la_usina(tambo):
        return despachos_planilla.entregas(tambo), "La planilla de la usina no tiene grasa y proteína cargadas."
    cx, motivo = _conexion_laser(tambo)
    if cx is None:
        return [], motivo
    try:
        return _entregas_laser(tambo, cx).get("entregas") or [], None
    except Exception as exc:  # noqa: BLE001
        return [], f"No se pudo consultar La Serenísima: {exc}"


def _usina_guardada(tambo: str, data: dict) -> dict:
    """La parte de la usina de un cálculo guardado. La planilla se vuelve a leer: es local, y así lo recién cargado se ve ya."""
    if _planilla_de_la_usina(tambo):
        entregas, sin_dato = _entregas_para_solidos(tambo)
        return {"entregas": entregas, "sin_dato": sin_dato}
    return data.get("usina") or {}


def _composicion_del_tambo(tambo: str, data: dict) -> dict:
    """De dónde salen la grasa, la proteína y la lactosa de lo guardado en `data` (ver `composicion_leche`). Se arma al
    LEER, no se guarda: un cambio en ⚙ Configuración se ve sin volver a calcular."""
    def fecha(clave):
        try:
            return datetime.date.fromisoformat(str(data.get(clave))[:10])
        except ValueError:
            return None

    usina = _usina_guardada(tambo, data)
    return composicion_leche.preparar(configuracion_tambo.config_de(tambo), usina.get("entregas"), fecha("desde"),
                                      fecha("hasta"), usina.get("sin_dato"))


def _traer_conversion(tambo: str, herd, dias: int) -> dict:
    """Lo que se guarda para «Eficiencia de conversión» y «Litros libres»: consumos del mixer, leche de DelPro y las
    entregas de la usina."""
    # El período termina en el último día COMPLETO de AnimalDaily, no en hoy: los últimos días vienen a medio cargar y
    # hundirían los promedios (ver `conciliacion.ultimo_dia_completo`).
    d_dias = db.run_query(conciliacion.sql_dias_animaldaily(herd), tambo=tambo, max_rows=60)
    ultimo = conciliacion.ultimo_dia_completo(d_dias)
    hasta = (datetime.date.fromisoformat(ultimo["fecha"]) if ultimo["fecha"]
             else datetime.date.today())
    desde = hasta - datetime.timedelta(days=dias - 1)
    consumos = proveedores.de(tambo).consumos(desde, hasta)
    ms, diag = alimentacion.ms_por_lote_dia(consumos)
    # Valorización: en su propio try/except porque depende de una planilla que el tambo mantiene a mano. Si falta o está
    # mal, la conversión (que es física y no necesita precios) tiene que seguir saliendo igual.
    costo, diag_costo, precio_litro = {}, {}, None
    try:
        pr = _precios_para_costear(tambo)
        if pr.get("precios"):
            costo, diag_costo = alimentacion.costo_por_lote_dia(consumos, pr["precios"])
        precio_litro = pr.get("precio_litro")
        diag_costo["precios"] = precios_alimentos.resumen(
            datos=pr, estimados_en_uso=diag_costo.get("ingredientes_estimados"))
    except Exception as exc:  # noqa: BLE001
        diag_costo = {"precios": {"error": str(exc)}}
    datos = {
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "ms": {f"{l}|{f.isoformat()}": v for (l, f), v in ms.items()},
        "costo": {f"{l}|{f.isoformat()}": v for (l, f), v in costo.items()},
        "precio_litro": precio_litro,
        "diagnostico": {**diag, **diag_costo},
        "prod_dia": db.run_query(alimentacion.sql_produccion_grupo_dia(desde, hasta, herd),
                                 tambo=tambo, max_rows=4000),
        "prod_vaca": db.run_query(alimentacion.sql_produccion_vaca(desde, hasta, herd),
                                  tambo=tambo, max_rows=5000),
        "solidos": db.run_query(alimentacion.sql_solidos_vaca(desde, hasta, herd),
                                tambo=tambo, max_rows=5000),
        "grupos": db.run_query(conciliacion.sql_grupos(salas.grupos_subquery(tambo), herd),
                               tambo=tambo, max_rows=500),
    }
    # La usina al final: es otra red, y si falla lo del mixer y la base ya está leído.
    entregas, sin_dato = _entregas_para_solidos(tambo)
    datos["usina"] = {"entregas": entregas, "sin_dato": sin_dato}
    return datos


def _recalcular_conversion(key: str, traer):
    """`_recalcular` para las pantallas de conversión. Un fallo (el mixer no responde) no reemplaza los últimos números
    buenos; solo si no hay ninguno queda guardado el error, para mostrarlo."""
    def probar():
        try:
            return traer()
        except Exception as exc:  # noqa: BLE001
            anterior, _ = _cache_get(key, allow_stale=True)
            if anterior is None or anterior.get("error"):
                _cache_set(key, {"error": str(exc)})
            raise

    _recalcular(key, probar)


def _calentar_alimentacion(tambo: str, herd):
    """Llena el caché de /api/alimentacion/conversion con sus días por defecto.

    Se arma con las MISMAS piezas y la MISMA clave que el endpoint, para que la
    pantalla de Alimentación encuentre el trabajo ya hecho en vez de rehacerlo.
    """
    if conciliacion.lote_de_grupo(tambo):          # sin mapeo de lotes no hay nada que calcular
        _recalcular_conversion(f"{tambo}:alim_conversion:{herd}:{alimentacion.DIAS_DEFECTO}",
                               lambda: _traer_conversion(tambo, herd, alimentacion.DIAS_DEFECTO))


TABLERO_COMIDA_TTL_S = 600


def _refrescar_comida_async(tambo: str):
    """Lee el mixer en un hilo y deja `{comida}` o `{falta}` en el caché del tablero. Una sola lectura a la vez."""
    key = f"{tambo}:tablero_comida"
    with _cache_lock:
        if key in _refreshing:
            return
        _refreshing.add(key)

    def run():
        try:
            _cache_set(key, alimentacion_dia.desde_el_proveedor(proveedores.de(tambo), datetime.date.today()))
        except Exception as exc:  # noqa: BLE001
            _cache_set(key, {"falta": f"No se pudo leer el mixer: {exc}"})
            _registrar(key, exc)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=run, daemon=True).start()


def _dias_completos(sesiones: list, ordenos_dia: int | None) -> tuple[list, int]:
    """Saca de `sesiones` los días INCOMPLETOS. Devuelve (sesiones, n_excluidos).

    POR QUÉ: la copia de DDM corta a mitad de un día, y ese día a medias entraba
    a los promedios POR DÍA con el mismo peso que uno entero. Medido en
    producción el 31/08/2026: del 10 al 24/08 los días dan 13,1-14,0 h; el
    25/08 —el último con datos— tiene UNA sesión de 68 min y 1,1 h. Es el mismo
    error que este proyecto ya tiene documentado para la tasa de concepción
    (los últimos meses censurados inventaban un derrumbe).

    LA REGLA: un día entra sólo si tiene al menos `ordenos_dia` sesiones, que
    el tambo carga en ⚙ Configuración. No se deduce de
    `CMSGroupMilkSetting.NumberOfMilkings` a propósito: hay tambos de 2 y de 3
    ordeños y quien sabe la rutina es el tambo, misma regla que ya rige para
    los umbrales de retirada y las duraciones de etapa del lavado.

    Sin `ordenos_dia` configurado NO se filtra nada — el comportamiento de
    antes de que esto existiera, para no cambiarle el número a un tambo que
    todavía no cargó el dato.

    Si NINGÚN día llega al mínimo se devuelven TODAS las sesiones (con el conteo
    en 0): eso significa que el número configurado no coincide con lo que trae
    la base, y dejar la tarjeta en blanco esconde el problema en vez de
    mostrarlo. El caso se ve en el detalle de la tarjeta, que sigue diciendo
    sobre cuántos días promedió.
    """
    if not ordenos_dia or not sesiones:
        return sesiones, 0
    por_dia: dict = {}
    for s in sesiones:
        por_dia[s.get("fecha")] = por_dia.get(s.get("fecha"), 0) + 1
    completos = {f for f, n in por_dia.items() if n >= ordenos_dia}
    if not completos:
        return sesiones, 0
    return ([s for s in sesiones if s.get("fecha") in completos],
            len(por_dia) - len(completos))


def _iot_alarmas_tablero(ahora: datetime.datetime = None) -> dict:
    """La tarjeta «Alarmas de monitoreo IoT» del Tablero: `valor` = sensores en alarma (rojo + amarillo + sin datos),
    `conteo` = cuántos hay de cada tipo y `nivel` = el del sensor más grave. Un sensor que dejó de mandar datos es una
    alarma (`nivel` atención como mínimo): nunca se lo cuenta con su última medición. Sin ningún sensor medible NO devuelve
    un 0 (sin dato no es cero: un 0 se leería como «todo bien»), devuelve `falta` con el motivo."""
    try:
        c = iot_monitoreo.conteo_alarmas(ahora)
    except Exception as exc:  # noqa: BLE001
        return {"valor": None, "falta": f"Error al leer el monitoreo IoT: {exc}"}
    if c["rojo"] + c["amarillo"] + c["verde"] + c["sin_datos"] == 0:
        return {"valor": None, "falta": "Ningún sensor tiene límites de color cargados todavía "
                         "(Configuración › Entradas/Salidas)."}
    partes = []
    if c["sin_lectura"]:
        partes.append("Sin datos: " + ", ".join(c["sin_lectura"]))
    if c["en_rojo"]:
        partes.append("En rojo: " + ", ".join(c["en_rojo"]))
    if c["en_amarillo"]:
        partes.append("En amarillo: " + ", ".join(c["en_amarillo"]))
    nivel = "mal" if c["rojo"] else ("atencion" if c["amarillo"] or c["sin_datos"] else "bien")
    return {"valor": c["rojo"] + c["amarillo"] + c["sin_datos"], "nivel": nivel, "conteo": c,
            "detalle": " · ".join(partes) or None}


def _clave_vueltas_tablero(tambo: str) -> str:
    """El indicador de «veces por hora que se renueva la sala» que le toca a este
    tambo: vueltas de la plataforma en una rotativa, mangadas en una convencional."""
    return "vueltas_hora" if tambos.tipo_sala(tambo) == "rotativa" else "mangadas_hora"


def _valores_tablero(tambo: str, al_dia=()) -> dict:
    """{clave: {"valor"|"falta"|"calculando"}} para cada indicador del tablero.

    CADA INDICADOR SALE DE LA MISMA FUENTE QUE SU PANTALLA. Donde la pantalla ya
    deja un caché, se lee ese caché: así el tablero no puede mostrar un número
    distinto del que muestra el detalle, que es la peor falla posible acá. Donde
    no hay un caché con clave estable, se calcula con el MISMO rango por defecto
    que usa la pantalla y se cachea aparte.

    NINGÚN INDICADOR PUEDE TIRAR ABAJO EL RESTO: cada uno va en su propio
    try/except y, si falla, la tarjeta explica qué falta en vez de mostrar un
    cero — que en un semáforo se pintaría de un color y se leería como medido.

    LO VENCIDO SE DICE: el indicador que sale de un caché que pasó su plazo lleva
    además `vencido` y `leido` (cuándo se calculó). `al_dia`: tarjetas que antes
    de leerse se calculan ACÁ si les falta o se les venció — para el resumen que
    corre solo, que no puede mandar la foto de otro momento.
    """
    if al_dia:
        _poner_al_dia(tambo, al_dia, insistir=True)
    herd = rebano.por_defecto(tambo)
    out = {}
    marcas = {}     # tarjeta -> de cuándo es lo que se leyó, cuando estaba vencido
    # Si la base no responde, NINGUNA consulta va a andar: se saltean todas en
    # vez de pagar 11 segundos de timeout por cada una. Los indicadores que
    # salen de un caché ya calentado se sirven igual — no necesitan la base.
    caida = _base_responde(tambo)

    def poner(clave, valor=None, falta=None, calculando=False, detalle=None, **extra):
        out[clave] = {"valor": valor, "falta": falta,
                      "calculando": calculando, "detalle": detalle, **extra}

    # Se anota ANTES de mandar a refrescar nada: si no, podría contarse como al día lo viejo que ya se leyó.
    def anotar(claves, marca):
        if marca:
            marcas.update(dict.fromkeys(claves, marca))

    # --- Alimentación: costo por litro, litros libres y conversión ----------
    # Misma clave de caché que /api/alimentacion/conversion con sus días por
    # defecto, que es como abre la pantalla.
    try:
        k = f"{tambo}:alim_conversion:{herd}:{alimentacion.DIAS_DEFECTO}"
        data, _ = _cache_get(k, allow_stale=True, ttl=CONVERSION_CACHE_TTL_S)
        anotar(_TARJETAS_ALIMENTACION, _de_cuando(k, CONVERSION_CACHE_TTL_S))
        if data is None:
            for c in _TARJETAS_ALIMENTACION:
                poner(c, calculando=True,
                      falta="La pantalla de Alimentación todavía no se calculó.")
        elif data.get("error"):
            for c in _TARJETAS_ALIMENTACION:
                poner(c, falta=data["error"])
        else:
            mapeo = conciliacion.lote_de_grupo(tambo)
            sal = alimentacion.analizar(
                data["prod_dia"], data["prod_vaca"], data["solidos"],
                _tablero_por_lote(data.get("ms")),
                conciliacion.grupos_de(data["grupos"]), mapeo, data.get("diagnostico"),
                costo_lote_dia=_tablero_por_lote(data.get("costo")),
                precio_litro=data.get("precio_litro"), composicion=_composicion_del_tambo(tambo, data))
            ec, res = sal.get("economia") or {}, sal.get("resumen") or {}
            # Si dejan vacas afuera o salen de un precio estimado, las dos tarjetas de plata lo dicen.
            avisos = alimentacion.avisos_de_plata(ec, data.get("diagnostico"))
            poner("costo_litro", ec.get("costo_por_litro"),
                  falta=ec.get("falta") or "Falta la planilla de precios.",
                  detalle=f"{ec.get('vacas') or 0} vacas valorizadas",
                  aviso=avisos["costo_litro"])
            poner("litros_libres_pct", ec.get("pct_litros_libres"),
                  falta=ec.get("falta") or "Falta la planilla de precios.",
                  detalle=(f"{ec.get('litros_libres')} de "
                           f"{ec.get('kg_leche_vaca_dia')} litros"
                           if ec.get("litros_libres") is not None else None),
                  aviso=avisos["litros_libres_pct"])
            # De dónde salieron la grasa y la proteína, cuando no fue solo del control lechero; y si no hay de ningún
            # lado, qué hacer (el resto de la pantalla de Alimentación sale igual).
            fuentes = res.get("fuentes_usadas") or []
            origen = ("" if fuentes in ([], ["control"]) else
                      " · grasa y proteína " + " y ".join(composicion_leche.FRASES[f] for f in fuentes))
            falta_solidos = None
            if res.get("grupos_confiables") and res.get("grupos_con_solidos") == 0:
                falta_solidos = ("No hay grasa ni proteína del período (ni control lechero, ni usina, ni cargadas a "
                                 "mano): se cargan en Configuración › Alimentación.")
                if res.get("conversion_leche_tambo"):
                    en_leche = f"{res['conversion_leche_tambo']:.2f}".replace(".", ",")
                    falta_solidos += f" En leche: {en_leche} kg por kg de materia seca."
            # La conversión, con la leche corregida por energía (la única del Tablero). El detalle dice de dónde salió la
            # lactosa: sin eso el número parece medido con ella cuando en muchos tambos es la ecuación sin lactosa.
            pct_lac = res.get("pct_lactosa_medida")
            if pct_lac:
                txt_lac = f"lactosa medida en el {pct_lac:g} % de la leche".replace(".", ",")
            elif res.get("pct_lactosa_manual"):
                txt_lac = "lactosa cargada a mano"
            else:
                txt_lac = "sin lactosa medida (se supone 4,61 %)"
            poner("conversion_lce", res.get("conversion_lce_tambo"),
                  falta=falta_solidos or "Sin grupos con materia seca y composición de la leche en el período.",
                  detalle=f"{res.get('grupos_confiables') or 0} grupo(s) confiables · {txt_lac}{origen}")
    except Exception as exc:  # noqa: BLE001
        for c in _TARJETAS_ALIMENTACION:
            poner(c, falta=f"Error al leer Alimentación: {exc}")

    # --- Alimentación: hora de la primera comida (MixerOne) -----------------
    # No usa la base: sale del mixer por HTTP. Se sirve lo último que se leyó y, si está viejo (o no hay), se
    # refresca en segundo plano: la hora de la comida cambia cada día y un caché eterno mostraría la de la semana pasada.
    try:
        k = f"{tambo}:tablero_comida"
        data, fresco = _cache_get(k, allow_stale=True, ttl=TABLERO_COMIDA_TTL_S)
        anotar(("retraso_comida",), _de_cuando(k, TABLERO_COMIDA_TTL_S))
        if not fresco:
            _refrescar_comida_async(tambo)
        if data is None:
            poner("retraso_comida", calculando=True, falta="Leyendo la comida del mixer…")
        elif data.get("comida"):
            valor, detalle = alimentacion_dia.para_el_tablero(data["comida"])
            poner("retraso_comida", valor, detalle=detalle)
        else:
            poner("retraso_comida", falta=data.get("falta") or "Sin dato de comida.")
    except Exception as exc:  # noqa: BLE001
        poner("retraso_comida", falta=f"Error al leer la comida: {exc}")

    # --- Rendimiento de sala: horas de ordeño e identificación --------------
    # Mismo rango por defecto que /api/rutina/rendimiento (la última semana).
    try:
        # La MISMA ventana que usa `_poner_al_dia`, anclada en el último día
        # con datos: si difirieran, el lector miraría un caché que nadie llena.
        ancla = _ultimo_dia_datos(tambo, herd, consultar=not caida)
        k = (f"{tambo}:rendimiento:{(ancla - datetime.timedelta(days=6)).isoformat()}"
             f":{ancla.isoformat()}")
        data, _ = _cache_get(k, allow_stale=True)
        anotar(_TARJETAS_RENDIMIENTO, _de_cuando(k, RENDIMIENTO_CACHE_TTL_S))
        if data is None:
            for c in ("horas_ordeno", "horas_ordeno_total", "pct_identificacion",
                      _clave_vueltas_tablero(tambo)):
                poner(c, calculando=True,
                      falta="La pantalla de Rendimiento Sala todavía no se calculó.")
        else:
            # El caché guarda las CONSULTAS CRUDAS ({"visitas", "ident"}), no el
            # análisis: lo arma el endpoint al servir. Así que acá hay que
            # analizarlas igual que él, o el tablero lee campos que no existen.
            ident = (data or {}).get("ident")
            id_an = (salas.de(tambo).armar_identificacion(ident["columns"], ident["rows"])
                     if ident else None)
            # `armar_identificacion` devuelve una fila por día: el indicador es
            # el del último día con datos, no un promedio de la semana.
            ultimo_id = (sorted(id_an, key=lambda x: x.get("fecha") or "")[-1]
                         if id_an else None)
            poner("pct_identificacion", (ultimo_id or {}).get("pct_identificacion"),
                  falta="Sin ordeños en la semana previa al último día con datos.",
                  detalle=(f"{ultimo_id.get('desconocidos')} sin identificar el "
                           f"{ultimo_id.get('fecha')}" if ultimo_id else None))

            vis = (data or {}).get("visitas")
            sesiones = []
            if vis:
                sesiones = salas.de(tambo).analizar_rendimiento(
                    tambo, vis["columns"], vis["rows"],
                    (ancla - datetime.timedelta(days=6)).isoformat(), ancla.isoformat(),
                    max_sesiones=_max_sesiones(tambo),
                    nombres=_nombres_grupos(tambo),
                    grupos_ordene=_grupos_ordene(tambo)) or []

            sin_sesiones = "Sin sesiones en la semana previa al último día con datos."
            # Vueltas (rotativa) o mangadas (convencional) por hora: solo la de
            # este tipo de sala, la otra ni se pide (ver `tablero.aplica`).
            clave_vueltas = _clave_vueltas_tablero(tambo)
            claves_rend = ("horas_ordeno", "horas_ordeno_total", "ordenos_hora",
                           "litros_hora", "vacas_puesto", "vacas_persona", clave_vueltas)
            if not sesiones:
                for c in claves_rend:
                    poner(c, falta=sin_sesiones)
            else:
                # Ordeños/hora y litros/hora: promedio SIMPLE entre sesiones (no
                # ponderado), igual que la tarjeta de Rendimiento Sala.
                oh = [s["ordenios_por_hora"] for s in sesiones if s.get("ordenios_por_hora") is not None]
                kh = [s["kg_por_hora"] for s in sesiones if s.get("kg_por_hora") is not None]
                poner("ordenos_hora", round(sum(oh) / len(oh), 1) if oh else None,
                      falta=sin_sesiones, detalle=f"{len(oh)} sesión(es)" if oh else None)
                poner("litros_hora", round(sum(kh) / len(kh), 1) if kh else None,
                      falta=sin_sesiones, detalle=f"{len(kh)} sesión(es)" if kh else None)
                # Misma cuenta que la tarjeta de Rendimiento Sala (promedio simple
                # entre sesiones, `rutina.promedio_rotaciones_por_hora`).
                vueltas_h, n_vueltas = rutina.promedio_rotaciones_por_hora(sesiones)
                poner(clave_vueltas, vueltas_h, falta=sin_sesiones,
                      detalle=f"{n_vueltas} sesión(es)" if vueltas_h is not None else None)

                # Vacas por puesto / por persona: dotación del tambo. Mismas
                # constantes que usa la propia pantalla (puestos de la sala,
                # personas de ⚙ Configuración) contra las vacas DISTINTAS
                # ordeñadas por día, promediadas en el período.
                cfg = configuracion_tambo.config_de(tambo)
                # A partir de acá se promedia POR DÍA, así que se trabaja sobre
                # los días COMPLETOS: un día cortado a la mitad (el último de la
                # copia de la base) tiraba todos estos números abajo. Los que
                # promedian por SESIÓN (ordeños/hora, litros/hora, arriba) no se
                # tocan: son tasas, no sumas, y no las distorsiona el día parcial.
                ses_full, dias_parciales = _dias_completos(sesiones, cfg.get("ordenos_dia"))
                nota_parciales = (f" · {dias_parciales} día(s) incompleto(s) fuera"
                                  if dias_parciales else "")
                try:
                    puestos = salas.de(tambo).cantidad_puestos(tambo)
                except Exception as exc:  # noqa: BLE001
                    _registrar("_valores_tablero", exc)
                    puestos = None
                personas = cfg.get("personas")
                vacas_por_dia = {s["fecha"]: s["vacas_dia"] for s in ses_full
                                 if s.get("fecha") and s.get("vacas_dia") is not None}
                vacas_dia_prom = (round(sum(vacas_por_dia.values()) / len(vacas_por_dia))
                                  if vacas_por_dia else None)
                falta_dot = ("Faltan los puestos o las personas del tambo en "
                            "Configuración." if vacas_dia_prom is not None else sin_sesiones)
                poner("vacas_puesto",
                      (round(vacas_dia_prom / puestos, 1)
                       if vacas_dia_prom and puestos else None),
                      falta=falta_dot,
                      detalle=(f"{vacas_dia_prom} vacas/día · {puestos} puestos"
                               + nota_parciales
                               if vacas_dia_prom and puestos else None))
                poner("vacas_persona",
                      (round(vacas_dia_prom / personas)
                       if vacas_dia_prom and personas else None),
                      falta=falta_dot,
                      detalle=(f"{vacas_dia_prom} vacas/día · {personas} persona(s)"
                               + nota_parciales
                               if vacas_dia_prom and personas else None))

                # Horas/día en ordeño: EXACTAMENTE la misma cuenta que la
                # tarjeta de Rendimiento Sala (ver templates/index.html), no la
                # duración de la sesión. El rodeo llega completo al corral de
                # espera y entra de a una: la primera vaca casi no espera y la
                # última espera toda la ventana, así que la permanencia medida
                # se reparte por la mitad. El arreo (⚙ Configuración, no está
                # en DDM) lo vive cada vaca entero, y se suma una vez por
                # sesión. Por día se SUMAN las sesiones del mismo grupo (son
                # ordeños distintos); por grupo y por período se PROMEDIA.
                #
                # Antes esta tarjeta sumaba `duracion_min` de la última sesión
                # —el tiempo que la SALA estuvo funcionando, no el tiempo que
                # cada VACA pasa fuera del corral— y dos métricas distintas
                # quedaban con el mismo nombre y números que no coincidían con
                # esta misma pantalla.
                arreo_min = cfg.get("arreo_min") or 0
                perm_por_dia_grupo = {}
                for s in ses_full:
                    dia = perm_por_dia_grupo.setdefault(s.get("fecha"), {})
                    for g in (s.get("grupos") or []):
                        nombre_g = g.get("grupo")
                        perm = g.get("permanencia_min")
                        if nombre_g is None or perm is None:
                            continue
                        dia[nombre_g] = dia.get(nombre_g, 0.0) + (arreo_min + perm / 2) / 60
                grupos_perm = sorted({g for dia in perm_por_dia_grupo.values() for g in dia})
                perm_prom_por_grupo = {}
                for g in grupos_perm:
                    vals = [dia[g] for dia in perm_por_dia_grupo.values() if g in dia]
                    if vals:
                        perm_prom_por_grupo[g] = sum(vals) / len(vals)
                horas = (round(sum(perm_prom_por_grupo.values()) / len(perm_prom_por_grupo), 1)
                         if perm_prom_por_grupo else None)
                nota_arreo = "" if arreo_min else " · sin arreo configurado"
                poner("horas_ordeno", horas,
                      falta=sin_sesiones,
                      detalle=(f"promedio de {len(perm_prom_por_grupo)} rodeo(s)"
                               + nota_arreo + nota_parciales
                               if horas is not None else None))

                # TOTAL de la sala: cuántas horas por día la SALA estuvo
                # funcionando = la suma de las SESIONES del día (inicio -> fin
                # de cada una), y nada más.
                #
                # ANTES se sumaba (arreo + permanencia/2) de cada rodeo, y daba
                # imposible: 24,4 h/día en un día de 24. Dos motivos, los dos
                # reales (reportado por el tambo el 31/08/2026):
                #
                #  1. `permanencia_min` es entrada del PRIMER animal del grupo
                #     -> salida del ÚLTIMO. Con rezagadas esa ventana se estira
                #     y SE PISA con la del grupo siguiente, asi que sumar los 7
                #     rodeos cuenta el mismo tiempo de sala varias veces (daban
                #     44 h de permanencia sumada en un día).
                #  2. El arreo pasa FUERA de la sala y en paralelo con el
                #     ordeñe de otro grupo; sumarlo una vez por rodeo agregaba
                #     otras 2,3 h (7 rodeos x 20 min) de sala que no existieron.
                #
                # La otra tarjeta ("promedio por rodeo") SÍ debe seguir usando
                # arreo + permanencia/2: esa mide cuánto está fuera del corral
                # UNA vaca, que es otra pregunta y ahí las dos cosas cuentan.
                #
                # Sólo días COMPLETOS (`ses_full`): el 25/08/2026 tenía UNA
                # sesión de 68 min contra los 13,1-14,0 h de un día normal, y
                # promediado con el resto tiraba la tarjeta abajo.
                dur_por_dia = {}
                for s in ses_full:
                    f = s.get("fecha")
                    dur_por_dia[f] = dur_por_dia.get(f, 0.0) + (s.get("duracion_min") or 0) / 60
                sesiones_por_dia = {}
                for s in ses_full:
                    f = s.get("fecha")
                    sesiones_por_dia[f] = sesiones_por_dia.get(f, 0) + 1
                horas_total = (round(sum(dur_por_dia.values()) / len(dur_por_dia), 1)
                               if dur_por_dia else None)
                ses_prom = (round(sum(sesiones_por_dia.values()) / len(sesiones_por_dia), 1)
                            if sesiones_por_dia else None)
                poner("horas_ordeno_total", horas_total,
                      falta=sin_sesiones,
                      detalle=(f"{len(dur_por_dia)} día(s) · {ses_prom} sesión(es) por día"
                               + nota_parciales
                               if horas_total is not None else None))
    except Exception as exc:  # noqa: BLE001
        for c in ("horas_ordeno", "horas_ordeno_total", "pct_identificacion",
                  "ordenos_hora", "litros_hora", "vacas_puesto", "vacas_persona",
                  _clave_vueltas_tablero(tambo)):
            poner(c, falta=f"Error al leer Rendimiento Sala: {exc}")

    # --- RCS: vacas altas y crónicas ---------------------------------------
    try:
        data, _ = _cache_get(_clave(tambo, "salud_rcs_grupo"), allow_stale=True)
        anotar(_TARJETAS_RCS, _de_cuando(_clave(tambo, "salud_rcs_grupo")))
        if data is None:
            for c in ("rcs_altas", "rcs_cronicas"):
                poner(c, calculando=True,
                      falta="La pantalla de Salud del rodeo todavía no se calculó.")
        else:
            idx = {c: i for i, c in enumerate(data["columns"])}
            altas = sum((f[idx["altas_ultimo"]] or 0) for f in data["rows"]
                        if "altas_ultimo" in idx)
            cron = sum((f[idx["cronicas"]] or 0) for f in data["rows"]
                       if "cronicas" in idx)
            poner("rcs_altas", altas,
                  detalle=f"sobre {salud.UMBRAL_RCS:,} cél/ml".replace(",", "."))
            poner("rcs_cronicas", cron, detalle="altas en dos controles seguidos")
    except Exception as exc:  # noqa: BLE001
        for c in ("rcs_altas", "rcs_cronicas"):
            poner(c, falta=f"Error al leer RCS: {exc}")

    # --- UFC: de la usina, NO de DelPro ------------------------------------
    try:
        cx, motivo = _conexion_laser(tambo)
        data = None
        if cx:
            clave = _clave_laser(tambo, cx)
            data, _ = _cache_get(clave, allow_stale=True, ttl=LASER_CACHE_TTL_S)
            anotar(("ufc",), _de_cuando(clave, LASER_CACHE_TTL_S))
        if _planilla_de_la_usina(tambo):
            data = {"entregas": despachos_planilla.entregas(tambo)}
        if cx is None and data is None:
            poner("ufc", falta=motivo)
        elif data is None:
            poner("ufc", calculando=True,
                  falta="Todavía no se consultaron las entregas de la usina.")
        else:
            entregas = (data or {}).get("entregas") or []

            # LA ÚLTIMA ENTREGA CON RESULTADO, no la mediana de la ventana. Se
            # probó primero con la mediana (evita que un solo pico como 1.093
            # arrastre el número, que era el problema con el promedio), pero
            # para UFC lo que importa operativamente es el dato MÁS RECIENTE:
            # es lo que dispara una acción hoy, no el historial. La contraparte
            # es que un solo pico puede pintar la tarjeta en rojo por un día —
            # se acepta a propósito, es la lectura que se pidió.
            #
            # `fecha_entrega` es texto "DD/MM/AAAA HH:MM" (no ISO): no se puede
            # ordenar como string (p.ej. "2/7/2026" > "10/7/2026" en texto), hay
            # que parsearlo. Las entregas más recientes suelen llegar sin UFC
            # todavía (el laboratorio tarda más que la carga del remito), así
            # que se descartan las sin resultado en vez de reportar None como
            # si fuera el dato de hoy.
            def _fecha_entrega(e):
                try:
                    return datetime.datetime.strptime(e["fecha_entrega"], "%d/%m/%Y %H:%M")
                except (KeyError, TypeError, ValueError):
                    return None

            con_ufc = [e for e in entregas if e.get("ufc") is not None and _fecha_entrega(e)]
            con_ufc.sort(key=_fecha_entrega, reverse=True)
            ultima = con_ufc[0] if con_ufc else None
            poner("ufc", ultima.get("ufc") if ultima else None,
                  falta="Las entregas cargadas no traen UFC.",
                  detalle=(f"entrega del {ultima['fecha_entrega']}" if ultima else None))
    except Exception as exc:  # noqa: BLE001
        poner("ufc", falta=f"Error al leer las entregas: {exc}")

    # --- IoT: cuántos sensores están en rojo, amarillo y verde ---------------
    # Sale de la base SQLite local del gateway, no de DDM: no depende de que el servidor responda.
    poner("iot_alarmas", **_iot_alarmas_tablero())

    # --- Rutina y días abiertos: con caché propio del tablero --------------
    # No tienen una clave de caché estable (la de rutina depende de la fecha y
    # la de reproducción de dos rangos), así que se calculan con el mismo rango
    # por defecto de su pantalla y se guardan aparte. El TTL largo evita que
    # abrir el tablero dispare trabajo pesado.
    # Rutina: la fecha sale de `__kpis__` y el resultado del caché `rutina:<fecha>`,
    # que son exactamente los que usa /api/rutina. Así el tablero muestra la
    # misma nota que la pantalla, sin recalcularla.
    try:
        de_kpis = _de_cuando(_clave(tambo, "__kpis__"))   # antes de `_kpis`, que lo manda a recalcular
        kpis = _kpis(tambo)
        fecha = str(kpis["fecha_dato"])[:10] if kpis and kpis.get("fecha_dato") else None
        if not fecha and kpis is not None:      # ya se buscó y no hay: no hay nada que esperar
            poner("rutina_score", falta=SIN_DIA_COMPLETO)
        elif not fecha:
            poner("rutina_score", calculando=True,
                  falta="Todavía no se sabe cuál fue el último día con datos.")
        else:
            data, _ = _cache_get(_clave(tambo, f"rutina:{fecha}"), allow_stale=True)
            if data is None:
                poner("rutina_score", calculando=True,
                      falta=f"La rutina del {fecha} todavía no se calculó.")
            else:
                # La nota sale de tres cosas guardadas (el día, su rutina y la identificación): con una vieja, es vieja.
                anotar(("rutina_score",),
                       _de_cuando(_clave(tambo, f"rutina:{fecha}")) or de_kpis
                       or _de_cuando(_clave(tambo, f"identificacion:{fecha}:{fecha}")))
                # Mismo caso que rendimiento: el caché tiene la consulta cruda.
                an = salas.de(tambo).analizar_dia(
                    tambo, data["columns"], data["rows"], fecha,
                    nombres=_nombres_grupos(tambo),
                    pesos=calificacion.pesos_guardados(tambo),
                    umbral_prep_s=_umbral_prep_guardado(tambo),
                    identificacion_pct=_identificacion_pct_de(tambo, fecha, fecha, fecha)) or {}
                # `analizar_dia` NO devuelve un resumen: devuelve una sesión por
                # ordeño, cada una con su score y sus vacas. La nota del día es
                # el promedio PONDERADO POR VACAS —igual que en `rutina.py`—, no
                # el promedio simple: una sesión de 40 vacas no puede pesar lo
                # mismo que una de 400.
                ses = [x for x in (an.get("sesiones") or [])
                       if x.get("score") is not None and x.get("vacas")]
                vacas = sum(x["vacas"] for x in ses)
                score = (round(sum(x["score"] * x["vacas"] for x in ses) / vacas)
                         if vacas else None)
                poner("rutina_score", score,
                      # El motivo real no es "no hay sesiones": las hay, lo que
                      # falta es con qué calificarlas. En una sala que no
                      # registra colocación ni tandas contiguas quedan afuera
                      # tantos componentes que el score no se publica (ver
                      # PESO_MINIMO_SCORE en rutina.py).
                      falta=(f"Las {len(an.get('sesiones') or [])} sesión(es) del {fecha} no se "
                             f"pueden calificar: esta sala no registra lo suficiente. Ver el "
                             f"detalle en Rutina de ordeño."),
                      detalle=(f"rutina del {fecha} · {len(ses)} sesión(es), "
                               f"{vacas} vacas" if score is not None else None))
    except Exception as exc:  # noqa: BLE001
        poner("rutina_score", falta=f"Error al leer la rutina: {exc}")

    # Días abiertos: no hay un caché de pantalla con clave estable (la de
    # reproducción depende de dos rangos), así que se calcula con su propio
    # caché de media hora. Es una sola consulta agregada, barata. Si falta se
    # calcula acá; vencido se muestra y lo recalcula `_poner_al_dia`.
    try:
        k = _clave(tambo, "__tablero_abiertos__")
        extra, _ = _cache_get(k, allow_stale=True, ttl=TABLERO_CACHE_TTL_S)
        anotar(("dias_abiertos",), _de_cuando(k, TABLERO_CACHE_TTL_S))
        if extra is None:
            if caida:
                raise RuntimeError(caida)
            extra = _tablero_dias_abiertos(tambo, herd)
            _cache_set(k, extra)
        poner("dias_abiertos", extra.get("dias_abiertos"),
              falta=extra.get("falta") or "Sin lactancias cerradas para promediar.",
              detalle=extra.get("detalle"))
    except Exception as exc:  # noqa: BLE001
        poner("dias_abiertos", falta=f"Error al calcular días abiertos: {exc}")

    # Mortandad de terneros: mismo patrón que días abiertos (sin caché de
    # pantalla propio, se calcula aparte con su propio caché de media hora).
    try:
        k = _clave(tambo, "__tablero_mortandad__")
        extra, _ = _cache_get(k, allow_stale=True, ttl=TABLERO_CACHE_TTL_S)
        anotar(("mortandad_terneros",), _de_cuando(k, TABLERO_CACHE_TTL_S))
        if extra is None:
            if caida:
                raise RuntimeError(caida)
            extra = _tablero_mortandad_terneros(tambo, herd)
            _cache_set(k, extra)
        poner("mortandad_terneros", extra.get("mortandad"),
              falta=extra.get("falta") or "Sin datos suficientes.",
              detalle=extra.get("detalle"))
    except Exception as exc:  # noqa: BLE001
        poner("mortandad_terneros", falta=f"Error al calcular: {exc}")

    for clave, marca in marcas.items():
        if clave in out:
            out[clave].update(marca)
    return out


def _tablero_por_lote(d):
    """El caché guarda {(lote, fecha)} como 'lote|fecha'; acá se deshace."""
    out = {}
    for clave, v in (d or {}).items():
        lote, fecha = clave.rsplit("|", 1)
        out[(lote, datetime.date.fromisoformat(fecha))] = v
    return out


MORTANDAD_VENTANA_MESES = 6
MORTANDAD_RIESGO_DIAS = 90


def _tablero_mortandad_terneros(tambo: str, herd) -> dict:
    """Bajas tempranas de terneros: salidas con menos de 90 días de vida sobre
    los partos del mismo período.

    SE CUENTA CUALQUIER SALIDA TEMPRANA, no solo la marcada como muerte: puede
    incluir traslados o ventas de terneros. Las nacidas muertas (número -1,
    motivo «Death») cuentan en el rebaño de la madre. Hasta el 26/11/2026 no
    entraba ninguna: sin grupo ni registro diario parecían de otro tambo, y de
    ahí la vieja nota de que La Ponderosa no cargaba muertes (ver CLAUDE.md).

    VENTANA CENSURADA: un ternero nacido en los últimos 90 días todavía no
    completó su ventana de riesgo — no se sabe si va a tener una salida
    temprana o no—, así que se EXCLUYE del cálculo en vez de contarlo como
    "sobrevivió". Es la misma trampa que ya está documentada para la tasa de
    concepción en CLAUDE.md (servicios recientes sin resultado todavía).
    """
    hasta = _ultimo_dia_datos(tambo, herd) - datetime.timedelta(days=MORTANDAD_RIESGO_DIAS)
    desde = hasta - datetime.timedelta(days=30 * MORTANDAD_VENTANA_MESES)
    # Las mismas dos consultas que usa la tabla de "Análisis Reproductivo" (ver
    # reproduccion.sql_bajas_terneros): una sola fuente de verdad para el
    # criterio de "salida temprana", en vez de mantenerlo escrito dos veces.
    dp = db.run_query(reproduccion.sql_partos_periodo(str(desde), str(hasta), herd),
                      tambo=tambo, max_rows=5)
    db_ = db.run_query(reproduccion.sql_bajas_terneros(str(desde), str(hasta),
                                                       MORTANDAD_RIESGO_DIAS, herd),
                       tambo=tambo, max_rows=5000)
    if not dp["rows"]:
        return {"falta": "No se pudo consultar partos ni salidas tempranas."}
    partos, bajas = int(dp["rows"][0][0] or 0), len(db_["rows"])
    if not partos:
        return {"falta": f"Sin partos registrados entre {desde} y {hasta}."}
    muertas = reproduccion.armar_bajas_terneros(db_["columns"], db_["rows"], partos, str(desde), str(hasta))["resumen"]["nacidas_muertas"]
    return {"mortandad": round(100 * bajas / partos, 1),
            "detalle": f"{bajas} de {partos} partos · {muertas} nacidas muertas · {desde} a {hasta}"}


def _tablero_dias_abiertos(tambo: str, herd) -> dict:
    """Días abiertos promedio: días entre el parto y la concepción.

    `HistoryAnimalLactationInfo.OpenDays` es la fuente que ya usa
    `reproduccion.py`. Se acota a 0 < OpenDays < 400 con el mismo criterio: un 0
    o un NULL es "todavía no concibió", no cero días, y meterlo al promedio lo
    hunde; arriba de 400 son cargas viejas o erróneas.

    EL ANIMAL DE CADA LACTANCIA SE BUSCA POR EL HISTORIAL (corregido el
    25/11/2026): `HistoryAnimalLactationInfo.Animal` apunta a
    `HistoryAnimal.OID`, y el animal es `HistoryAnimal.ReferenceId`. Unir
    `h.Animal` con `BasicAnimal.OID` miraba el rebaño de OTRO animal para
    decidir si la lactancia entraba al promedio (los días abiertos eran los de
    la lactancia correcta; ver `reproduccion.sql_prenez_por_del`). Ahora el
    rebaño se filtra sobre el animal real.

    ENTRAN LAS LACTANCIAS DE LOS ANIMALES QUE YA SE FUERON y NO entran las
    «lactancias 0» (25/11/2026). El rebaño sale de `rebano.filtro_del_animal`
    (el grupo de hoy o, si ya no tiene, el de su último registro diario): con el
    grupo de hoy solo contaban las vacas que SIGUEN en el tambo. Y
    `HistoryAnimalLactationInfo` trae también filas con `LactationNumber = 0`
    (las novillas antes de parir: 207 en La Ponderosa y 116 en San José, con
    unos 380 «días abiertos» que son otra cosa): sin excluirlas sumaban 10 días
    al promedio de La Ponderosa y 24 al de San José. Medido en las copias del
    20/11/2026, La Ponderosa daba 136,5 días (2.417 lactancias) y da 129,8
    (4.060); San José daba 137,0 (858) y da 115,3 (1.731).
    """
    d = db.run_query(f"""
        SELECT CAST(AVG(CAST(h.OpenDays AS float)) AS decimal(6,1)) AS dias,
               COUNT(*) AS lactancias
        FROM HistoryAnimalLactationInfo h
        JOIN HistoryAnimal ha ON ha.OID = h.Animal
        WHERE h.LactationNumber >= 1 AND h.OpenDays > 0 AND h.OpenDays < 400
          AND {rebano.filtro_del_animal('ha.ReferenceId', herd)}
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """, tambo=tambo, max_rows=5)
    if not d["rows"] or d["rows"][0][0] is None:
        return {"falta": "No hay lactancias con días abiertos cargados."}
    return {"dias_abiertos": float(d["rows"][0][0]),
            "detalle": f"{d['rows'][0][1]} lactancias"}


# --- La tablet de la rotativa (05/12/2026; una sola pantalla desde el 06/12) ----------------------------------------------
# Para una tablet o una pantalla táctil: la rueda de la rotativa con las vacas para revisar al lado y, tocando una vaca, su
# ficha (el historial, el mismo de la web). Tiene su nivel de usuario («revision») y la web la ofrece al lado del selector de
# tambo. Los datos salen de /api/ordeno, como la rotativa de la web. Antes eran tres pantallas (palco, revisión y puesto):
# las direcciones de esas dos primeras llevan a esta.
_PANTALLAS_ROTATIVA = {"revision": ("Rotativa del tambo", "Rotativa")}          # (título, nombre corto del ícono)


# --- La tablet de la sala convencional (08/12/2026) -----------------------------------------------------------------------
# Lo mismo que la de la rotativa, para una sala convencional: la espina puesto por puesto, cómo va el ordeño y la rutina, lo
# que hay que atender y, tocando una vaca, su ficha. El mismo nivel de usuario («revision»). Los datos salen de /api/sala y
# /api/sala/panel y el dibujo es el de «Sala en vivo» de la web (static/js/sala_dibujo.js).
_PANTALLAS_SALA = {"revision": ("Sala del tambo", "Sala")}                      # (título, nombre corto del ícono)


@app.get("/api/health")
def health():
    tambo = _tambo_del_request()
    try:
        db.run_query("SELECT 1 AS ok", validate=False, tambo=tambo)
        return jsonify({"db": "ok", "ia": ai.api_disponible()})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"db": f"error: {exc}", "ia": ai.api_disponible()}), 500


# --- Salud del rodeo (réplica del reporte Chi) ------------------------------
# Todas sirven del caché con el patrón habitual: si el dato todavía no está,
# se dispara el cálculo en segundo plano y el frontend reintenta (202).
def _servir_cacheado(tambo: str, consulta_id: str, mensaje: str, sql=None):
    key = _clave(tambo, consulta_id)
    data, fresh = _cache_get(key, allow_stale=True)
    if data is None:
        # "Esta tabla no existe en esta base" no se arregla reintentando (ver
        # _errores_tabla): mostrarlo tal cual en vez de quedarse en
        # "calentando" para siempre sin nunca resolver.
        with _cache_lock:
            error_tabla = _errores_tabla.get(key)
        if error_tabla:
            return None, (jsonify({"no_disponible": True,
                                   "mensaje": "Esta sala no tiene los datos necesarios para esta sección."}), 200)
        _refresh_async(tambo, consulta_id, sql)
        return None, _esperando(key, mensaje)
    if not fresh:
        _refresh_async(tambo, consulta_id, sql)
    return data, None


# Las secciones que miran los últimos días se anclan en el último día con los ordeños completos (`salud.SQL_ANCLA`). La
# fecha se busca una vez, aparte, y cada consulta la recibe fija: calculada adentro de cada una pedía más memoria.
_ancla_salud_lock = threading.Lock()


def _ancla_salud(tambo: str) -> str | None:
    """'AAAA-MM-DD', con no más de `_CACHE_TTL_S` de vieja. None si no hay ordeños."""
    with _ancla_salud_lock:      # las secciones se refrescan juntas: la busca una y las otras la encuentran hecha
        filas = _consulta_al_dia("salud_ancla", tambo, salud.SQL_ANCLA)["rows"]
    return filas[0][0] if filas else None


def _sql_salud(tambo: str, armar, *opciones):
    """La consulta de una de esas secciones, como FUNCIÓN: la fecha se busca en el hilo que refresca, no en el pedido."""
    grupos = salas.de(tambo).sql_grupos()
    return lambda: armar(grupos, *opciones, ancla=_ancla_salud(tambo))


def _pedido_via_tunel() -> bool:
    """True si el pedido llegó por el túnel de Cloudflare (público, internet)
    en vez de directo por la red del tambo. Cloudflared agrega
    CF-Connecting-IP con la IP real del visitante cuando reenvía tráfico del
    túnel; un pedido que entra directo a esta PC por la LAN (como el de la
    pantalla ESP32) nunca trae ese header."""
    return bool(request.headers.get("CF-Connecting-IP"))


def _vigilat_situacion() -> dict:
    """La luz de Vigilat (verde, roja, apagado, detenido). Solo lee: si Vigilat nunca corrió no crea su base."""
    cfg, _problema = vigilat_config.leer()
    estado = vigilat_estado.Estado() if os.path.exists(vigilante_estado.RUTA_DB) else None
    return vigilat_motor.situacion(cfg, estado)


def _pantalla_firmware_estado() -> dict:
    publicado, consulta = pantalla_firmware.publicado(), pantalla_firmware.ultima_consulta()
    return {"publicado": publicado, "pantalla": consulta,
            "estado": pantalla_firmware.estado_instalacion(publicado, consulta),
            "ahora": datetime.datetime.now().replace(microsecond=0).isoformat()}


@app.get("/api/pantalla/firmware")
@auth.requiere_rol("admin")
def api_pantalla_firmware():
    return jsonify(_pantalla_firmware_estado())


@app.post("/api/pantalla/firmware")
@auth.requiere_rol("admin")
def api_pantalla_firmware_publicar():
    """Publicar un programa = mandar a la pantalla a instalarlo."""
    archivo = request.files.get("archivo")
    if archivo is None:
        return jsonify({"error": "Elegí el archivo del programa de la pantalla"}), 400
    try:
        pantalla_firmware.publicar(archivo.read(pantalla_firmware.MAXIMO + 1), session.get("usuario", ""))
    except pantalla_firmware.FirmwareError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(_pantalla_firmware_estado())


@app.post("/api/pantalla/firmware/retirar")
@auth.requiere_rol("admin")
def api_pantalla_firmware_retirar():
    pantalla_firmware.retirar(session.get("usuario", ""))
    return jsonify(_pantalla_firmware_estado())


@app.get("/api/lavado_automatico/programa")
@auth.requiere_rol("admin")
def api_lavado_automatico_listar():
    """Configuración de las etapas del lavado automático, para el editor de
    ⚙ Configuración › 🧼 Lavado Automático."""
    custom = iot_canales.nombres()
    reles_disponibles = [{"clave": c, "nombre": custom.get(c, l)} for c, l in iot_monitoreo.SALIDAS_PANEL]
    return jsonify({"etapas": lavado_programa.etapas(), "reles_disponibles": reles_disponibles})


@app.post("/api/lavado_automatico/programa")
@auth.requiere_rol("admin")
def api_lavado_automatico_guardar():
    etapas = (request.json or {}).get("etapas")
    if not isinstance(etapas, list):
        return jsonify({"error": "Formato inválido."}), 400
    try:
        lavado_programa.guardar_etapas(etapas)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})
_INGRESO_NO_AUTORIZADO = ({"error": "Token inválido."}, 403)       # el MISMO cuerpo para token malo, sin token u origen inexistente


def _ip_para_el_bloqueo() -> str:
    """La IP del que llama. CF-Connecting-IP y X-Forwarded-For los pone cualquiera, así que solo se creen cuando la conexión viene
    del túnel de Cloudflare (que corre en esta misma PC); un equipo de la red del tambo se identifica por la IP de su conexión."""
    if request.remote_addr in ("127.0.0.1", "::1"):
        return auth.ip_cliente()
    return request.remote_addr or "desconocida"


def iniciar_identificacion_ia():
    """Arranca el hilo que les pone el número de vaca, con lo que DelPro guardó de la puerta de selección, a las pasadas de la cámara que
    llegaron sin número (ver `ia_identificacion.iniciar_hilo`: mira cada media hora y solo trabaja si DelPro tiene algo nuevo).

    NO se arranca al importar `app`: lo llama `servidor.py` DESPUÉS de tomar el candado de instancia única, igual que la copia de alertas, para
    que `precalentar.py`, los diagnósticos y las pruebas no tengan cada uno el suyo ni lean la base por su cuenta."""
    return ia_identificacion.iniciar_hilo()


@app.get("/api/predefinidas")
def predefinidas():
    return jsonify([
        {"id": k, "titulo": v["titulo"]} for k, v in CONSULTAS.items()
    ])


@app.get("/api/mantenimiento")
def api_mantenimiento():
    """Contadores de mantenimiento preventivo del equipo de ordeño (tubos
    cortos, pezoneras, lubricadores, etc.), cargados por el operario en DelPro."""
    tambo = _tambo_del_request()
    data = _run_consulta("mantenimiento", tambo)
    return jsonify(data)


def _nombres_grupos(tambo: str) -> dict:
    """{oid_grupo: "Rodeo N"} — el nombre real que muestra DelPro. El OID
    interno sigue siendo la clave de las relaciones; esto es solo para mostrar."""
    try:
        data = _run_consulta("rutina_grupos_nombres", tambo)
        idx = {c: i for i, c in enumerate(data["columns"])}
        return {r[idx["grupo"]]: r[idx["nombre"]] for r in data["rows"] if r[idx["nombre"]]}
    except Exception as exc:  # noqa: BLE001
        _registrar("_nombres_grupos", exc)
        return {}


# Historia clínica de las madres: diagnósticos de años atrás, no cambia en el
# día. TTL largo a propósito, la consulta es cara.
HERENCIA_CACHE_TTL_S = 6 * 3600


def _historia_madres(tambo: str) -> dict:
    """{rp: {riesgo, mastitis, metritis...}} — historia clínica de cada vaca,
    para usarla como la mitad "madre" del riesgo heredado (ver herencia.py).

    Se cachea aparte (no por `_run_consulta`) por una razón concreta: trae un
    renglón por animal y por diagnóstico, muchos más que el tope genérico de
    5.000 filas de db.py — con el tope por defecto se truncaría en silencio y
    algunas vacas quedarían sin la mitad materna sin que nada lo avise.

    Es una foto que casi no se mueve (diagnósticos históricos), así que el TTL
    largo alcanza. Si falla devuelve {} y el riesgo heredado se calcula solo
    con el padre — el índice no se cae por esto, que es un dato de contexto."""
    key = _clave(tambo, "__herencia_madres__")
    cacheado, fresco = _cache_get(key, allow_stale=True, ttl=HERENCIA_CACHE_TTL_S)
    if cacheado is not None and fresco:
        return cacheado
    try:
        partes = {nombre: db.run_query(sql, tambo=tambo, max_rows=500000)      # un renglón por animal o diagnóstico
                  for nombre, sql in herencia.consultas_historia().items()}
        if any(p.get("truncated") for p in partes.values()):
            # Mejor sin dato materno que con la mitad de las madres faltando en
            # silencio: el llamador cae a "solo padre" y la pantalla lo dice.
            return {}
        data = herencia.armar_historia(partes)
        indice = herencia.indice_madres(data["columns"], data["rows"])
        _cache_set(key, indice)
        return indice
    except Exception as exc:  # noqa: BLE001
        _registrar("_historia_madres", exc)
        return cacheado if cacheado is not None else {}


def _grupos_ordene(tambo: str) -> list:
    """OIDs de los grupos de ordeñe REALES de esta sala (ver
    `salas.de(tambo).sql_grupos()`): NO incluye corrales que no pasan por el
    ordeño —secas, preparto, vaquillonas— ni, en una base compartida, grupos
    de otros tambos. A propósito NO atrapa excepciones: si esto falla, es
    mejor que la pantalla lo diga que mostrar en silencio rodeos que no son
    de ordeñe (mismo criterio de fallar ruidoso que `salas/`)."""
    data = _run_consulta("rutina_grupos", tambo, salas.de(tambo).sql_grupos())
    idx_grupo = data["columns"].index("grupo")
    return [r[idx_grupo] for r in data["rows"]]


def _max_sesiones(tambo: str) -> int:
    """Ordeños por día que tiene declarados el tambo. Es el tope de sesiones
    que puede dar el análisis de un día; si la config no se puede leer, se usa
    el valor habitual. La consulta depende del tipo de sala (ver `salas/`):
    la rotativa lo lee de `CMSGroupMilkSetting`, la convencional de
    `ParlorHistoricalData` (no tiene esa tabla)."""
    try:
        data = _run_consulta("rutina_ordenos_dia", tambo, salas.de(tambo).sql_ordenos_por_dia())
        if data["rows"] and data["rows"][0][0]:
            return int(data["rows"][0][0])
    except Exception as exc:  # noqa: BLE001
        _registrar("_max_sesiones", exc)
        pass
    return rutina.MAX_SESIONES_DEFECTO


def _grupos_de_request(tambo: str) -> list:
    """El filtro opcional `grupos` de la interfaz (lista separada por comas, ej. "2,5,7").
    Ausente NO significa "todo el rodeo": se usan los grupos de ordeño reales de esta sala
    (ver `salas.de(tambo).sql_grupos()`), para no mezclar en el análisis corrales que ni
    pasan por el ordeño (secas, novillas, etc.). Los pesos y el objetivo NO vienen del
    pedido: son del tambo (ver `calificacion.py`)."""
    grupos_txt = request.args.get("grupos")
    if grupos_txt:
        return grupos_txt.split(",")
    return _grupos_ordene(tambo)


def _aviso_rodeos(tambo: str, grupos) -> str | None:
    """Lo que hay que decir cuando no se encontró ningún rodeo de ordeñe. Tienen el texto las salas que en ese caso igual
    analizan todo (ver `salas.convencional.AVISO_SIN_RODEOS`)."""
    return None if grupos else getattr(salas.de(tambo), "AVISO_SIN_RODEOS", None)


UMBRAL_PREP_S_MIN, UMBRAL_PREP_S_MAX = calificacion.UMBRAL_PREP_MIN_S, calificacion.UMBRAL_PREP_MAX_S


def _umbral_prep_valido(valor):
    """El objetivo de colocación en segundos, metido en el rango razonable. Vacío o ilegible: None."""
    if not valor:
        return None
    try:
        return max(UMBRAL_PREP_S_MIN, min(UMBRAL_PREP_S_MAX, round(float(valor))))
    except (TypeError, ValueError):
        return None


def _umbral_prep_guardado(tambo: str):
    """El objetivo de colocación del tambo (⚙ Configuración › Calificación de ordeño), o None: ahí cada sala
    decide, y una sala puede no puntuar el componente hasta que el tambo fije el suyo (ver
    `salas.convencional.UMBRAL_PREP_S`). Es el mismo para la pantalla de Rutina, el Tablero y el aviso."""
    return _umbral_prep_valido((configuracion_tambo.config_de(tambo) or {}).get("umbral_prep_s"))
EVOLUCION_TTL_S = 30 * 24 * 3600  # un día pasado ya cerrado no cambia: cache larga


CICLA_CACHE_TTL_S = 600  # 10 min: no tiene sentido reloguear en CICLA en cada pedido


RENDIMIENTO_CACHE_TTL_S = 900  # 15 min


def _traer_rendimiento(tambo, desde, hasta) -> dict:
    """Las consultas crudas de Rendimiento Sala: `{"visitas", "ident"}` (lo que se guarda en la caché)."""
    data = db.run_query(salas.de(tambo).sql_rendimiento(desde.isoformat(), hasta.isoformat()),
                        tambo=tambo, max_rows=rutina.MAX_FILAS_DIA * rutina.RANGO_RENDIMIENTO_MAX_DIAS)
    # El % de identificación NO sale de `data`: `sql_rendimiento`
    # descarta las visitas sin identificar (ver el docstring de
    # rutina.sql_identificacion), así que va en su propia consulta
    # agregada por día. En su propio try/except porque es un dato
    # secundario: si falla, el resto de Rendimiento Sala igual sirve.
    ident = None
    sql_ident = salas.de(tambo).sql_identificacion(desde.isoformat(), hasta.isoformat())
    if sql_ident:   # None = esta sala todavía no calcula identificación
        try:
            ident = db.run_query(sql_ident, tambo=tambo,
                                 max_rows=rutina.RANGO_RENDIMIENTO_MAX_DIAS + 2)
        except Exception as exc:  # noqa: BLE001
            _registrar("_traer_rendimiento", exc)
            ident = None
    return {"visitas": data, "ident": ident}
UNIDADES_VENTANA_MIN = 14          # lo que se trae como mínimo
UNIDADES_MAX_FILAS = 400_000       # 28 días de la rotativa son ~145.000 ordeños
UNIDADES_GUARDADOS = 3             # armados por tambo
UNIDADES_PAUSA_ENTRE_DIAS_S = 0.05  # respiro entre días, para que entre lo que estaba esperando la base
_errores_unidades: dict[str, str] = {}   # por qué falló la última lectura de cada clave (se borra cuando una sale bien)


def _fecha_y_hora(momento: float) -> str:
    """«jue 03/12 a las 14:20»: con el día y la fecha, nunca «hoy» ni «ayer»."""
    t = datetime.datetime.fromtimestamp(momento)
    return f"{('lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom')[t.weekday()]} {t:%d/%m} a las {t:%H:%M}"


def _forma_unidades(tambo: str, sala: str) -> tuple:
    """`(lados, puestos por lado)`; la rotativa no tiene lados."""
    if sala != "convencional":
        return 1, 0
    cfg = sala_convencional.configuracion(tambo)
    return cfg["lados"], cfg["puestos_por_lado"]


def _clave_unidades(tambo: str, ventana_desde: datetime.date, hasta: datetime.date, sala: str, lados: int,
                    por_lado: int, compartidas: bool) -> str:
    return f"{tambo}:unidades:{ventana_desde}:{hasta}:{sala}:{lados}x{por_lado}:{int(compartidas)}"


def _traer_unidades(tambo: str, ventana_desde: datetime.date, hasta: datetime.date) -> dict:
    """Los ordeños de la ventana, como los contesta `sql_unidades` de la sala (`dia` contado desde `ventana_desde`).

    En la rotativa se piden de a un día: las dos semanas en una sola consulta tardaron 131 s en la copia local (08/12/2026)
    y, como las consultas van de a una por servidor, mientras tanto no entraba ninguna otra, tampoco el ordeño en vivo. De a
    un día cada una tarda alrededor de 1 s y entre una y otra pasan las demás."""
    sala = salas.de(tambo)

    def pedir(desde: datetime.date, hasta_dia: datetime.date) -> dict:
        return db.run_query(sala.sql_unidades(desde.isoformat(), hasta_dia.isoformat()), tambo=tambo,
                            max_rows=UNIDADES_MAX_FILAS)

    if not sala.UNIDADES_DE_A_UN_DIA:
        return pedir(ventana_desde, hasta)
    columnas, filas, cortado = [], [], False
    for n in range((hasta - ventana_desde).days + 1):
        if n:
            time.sleep(UNIDADES_PAUSA_ENTRE_DIAS_S)
        dia = ventana_desde + datetime.timedelta(days=n)
        data = pedir(dia, dia)
        columnas = data["columns"]
        columna = columnas.index("dia")
        for fila in data["rows"]:
            fila[columna] = n
        filas.extend(data["rows"])
        cortado = cortado or bool(data.get("truncated"))
    return {"columns": columnas, "rows": filas, "truncated": cortado}


def _refrescar_unidades(tambo: str, clave: str, ventana_desde: datetime.date, hasta: datetime.date, sala: str,
                        lados: int, por_lado: int, compartidas: bool):
    with _cache_lock:
        if clave in _refreshing:
            return
        _refreshing.add(clave)

    def worker():
        try:
            data = _traer_unidades(tambo, ventana_desde, hasta)
            agregado = unidades.agregar(data["columns"], data["rows"], sala, (hasta - ventana_desde).days + 1, lados,
                                        por_lado, compartidas, PUESTOS_ROTATIVA if sala == "rotativa" else 0)
            _cache_set(clave, {"agregado": agregado, "truncado": bool(data.get("truncated")), "leido": time.time()})
            _anotar_resultado(clave, True)
            prefijo = f"{tambo}:unidades:"
            with _cache_lock:
                _errores_unidades.pop(clave, None)
                guardados = sorted((k for k in _cache if k.startswith(prefijo)), key=lambda k: _cache[k][0])
                for k in [k for k in guardados if k != clave][:max(0, len(guardados) - UNIDADES_GUARDADOS)]:
                    del _cache[k]
                    _errores_unidades.pop(k, None)
                    _fallos.pop(k, None)
                    _motivos.pop(k, None)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(clave, False, exc)
            with _cache_lock:
                _errores_unidades[clave] = str(exc)
        finally:
            with _cache_lock:
                _refreshing.discard(clave)

    threading.Thread(target=worker, daemon=True).start()


# --- Análisis ventana-hacia-atrás (Rodeos por día y Análisis de Producción) --
# Mismo esquema para las pestañas que traen "los últimos N días con datos" de la
# base: una consulta (o dos) que el frontend después agrupa, compara y grafica sin
# volver a pedir nada. La ventana termina en el ÚLTIMO día con datos de la base, no en
# hoy: las copias suelen venir con atraso.
ANALISIS_CACHE_TTL_S = 1800  # 30 min: los días cerrados no cambian
ANALISIS_DIAS_MAX = 120
_analisis_error: dict[str, tuple[float, str]] = {}


def _refresh_analisis_async(key, armar):
    """Corre `armar()` en segundo plano y guarda el resultado en el caché. Si falla,
    guarda el error 60 s: sin eso el llamador queda en "calentando" para siempre (el
    refresco no tiene a quién devolverle la excepción)."""
    with _cache_lock:
        if key in _refreshing:
            return
        _refreshing.add(key)

    def worker():
        try:
            _cache_set(key, armar())
            _analisis_error.pop(key, None)
        except Exception as exc:  # noqa: BLE001
            _analisis_error[key] = (time.time(), str(exc)[:300])
            _registrar(key, exc)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


def _servir_analisis(tambo, clave, armar, mensaje):
    key = f"{tambo}:{clave}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=ANALISIS_CACHE_TTL_S)
    if data is None:
        err = _analisis_error.get(key)
        if err and time.time() - err[0] < 60:
            return jsonify({"error": f"No se pudo leer la base: {err[1]}"}), 502
        _refresh_analisis_async(key, armar)
        return jsonify({"calentando": True, "mensaje": mensaje}), 202
    if not fresh:
        _refresh_analisis_async(key, armar)
    return jsonify(data)


def _dias_del_request(minimo=2, defecto=30):
    try:
        dias = int(request.args.get("dias", defecto))
    except ValueError:
        return None
    return max(minimo, min(dias, ANALISIS_DIAS_MAX))


def _ventana(tambo, dias, sql_ultimo):
    """(desde, hasta) como `date`: `dias` días terminando en el último con datos."""
    ult = db.run_query(sql_ultimo, tambo=tambo, max_rows=1)["rows"]
    if not ult or not ult[0][0]:
        return None, None
    hasta = datetime.date.fromisoformat(ult[0][0])
    return hasta - datetime.timedelta(days=dias - 1), hasta


def _filas(data):
    return [dict(zip(data["columns"], r)) for r in data["rows"]]


_MSG_NO_DISPONIBLE_SALA = ("Este análisis todavía no está disponible para la sala de este "
                           "tambo.")


def _reporte_repro_leer(tambo: str, dias: int, hasta=None) -> dict:
    """Lee la base y arma el reporte. Una parte que falla no tira a las otras (queda en `avisos`); si fallan las tres, levanta."""
    p = reporte_repro.periodo(hasta, dias)
    herd = rebano.por_defecto(tambo)
    consultas = (("repro", reporte_repro.sql_eventos_repro(p["anterior_desde"], p["hasta"], herd)),
                 ("salud", reporte_repro.sql_eventos_salud(p["anterior_desde"], p["hasta"], herd)),
                 ("retiro", reporte_repro.sql_en_retiro(p["hasta"], herd)))
    lecturas, errores = {}, []
    for nombre, sql in consultas:
        try:
            lecturas[nombre] = db.run_query(sql, tambo=tambo, max_rows=reporte_repro.MAX_FILAS)
        except Exception as exc:  # noqa: BLE001
            lecturas[nombre] = None
            errores.append(str(exc))
    if len(errores) == len(consultas):
        raise RuntimeError(errores[0])
    return reporte_repro.armar(lecturas["repro"], lecturas["salud"], lecturas["retiro"], p)


def _enviar_reporte_repro(reporte: dict, tambo: str) -> None:
    """Manda el reporte por los canales de alerta tildados. Al correo le va la versión HTML con su propio asunto. Levanta solo si NINGÚN canal lo mandó."""
    canales = _canales_disponibles()
    if not canales:
        raise RuntimeError("No hay ningún canal de alerta configurado y activado.")
    nombre = tambos.nombre_de(tambo)
    texto = reporte_repro.texto(reporte, nombre)
    ultimo_error, enviado = None, False
    for mod in canales:
        try:
            if mod is correo:
                correo.enviar_html(texto, reporte_repro.html(reporte, nombre), asunto=reporte_repro.asunto(reporte, nombre))
            else:
                mod.enviar(texto)
            enviado = True
        except Exception as exc:  # noqa: BLE001
            ultimo_error = exc
    if not enviado:
        raise ultimo_error


def iniciar_reporte_repro():
    """Arranca el hilo del reporte reproductivo y de salud programado (viene APAGADO). Como los demás hilos de fondo, NO se arranca al
    importar `app`: lo llama `servidor.py` después del candado de instancia única, o cada proceso mandaría el mismo reporte."""
    return reporte_repro_envio.iniciar_hilo(lambda dias: _reporte_repro_leer(tambos.principal(), dias),
                                            lambda reporte: _enviar_reporte_repro(reporte, tambos.principal()))


LASER_CACHE_TTL_S = 900  # 15 min


def _conexion_laser(tambo: str) -> tuple:
    """La Serenísima de ESTE tambo según ⚙ Configuración: (conexión, None) o (None, por qué no hay)."""
    return laserenisima.conexion(tambo, configuracion_tambo.config_de(tambo))


def _clave_laser(tambo: str, cx: dict) -> str:
    """Caché de las entregas de un tambo. Lleva su prefijo: `_olvidar_datos_de` la tira si cambia su cuenta."""
    return _clave(tambo, f"laser:{cx['tambo']}")


def _laser_traer(cx):
    """Los dos períodos de La Serenísima con un solo login. `entregas` es la lista
    COMBINADA (anterior + actual, ya en orden cronológico) para quien necesita mirar
    por fechas —el cruce con CICLA y el UFC del Tablero—: el período actual arranca
    vacío cada mes y se llena con días de demora, y sin esto esas dos cosas quedaban
    ciegas los primeros días de cada mes."""
    p = laserenisima.obtener_periodos(cx["usuario"], cx["password"], cx["tambo"], ("anterior", "actual"))
    return {"entregas": p["anterior"] + p["actual"], "actual": p["actual"], "anterior": p["anterior"]}


def _cache_o_traer(key: str, ttl: float, traer):
    """Dato cacheado si está fresco; si venció, se vuelve a traer. Si traerlo falla se devuelve el viejo
    (y si no había ninguno, se relanza el error). Antes se usaba `allow_stale=True` a secas: el dato quedaba
    congelado para siempre y, con la alerta del balance leyendo de acá, el tramo tanque -> camión dejaba de
    alertar sin avisar (el comprador se quedaba en el día del primer pedido del proceso)."""
    data, fresca = _cache_get(key, allow_stale=True, ttl=ttl)
    if data is not None and fresca:
        return data
    try:
        nuevo = traer()
    except Exception as exc:  # noqa: BLE001
        _registrar("_cache_o_traer", exc)
        if data is None:
            raise
        return data
    _cache_set(key, nuevo)
    return nuevo


def _cargas_cicla(tambo, desde, hasta, usuario, password) -> dict:
    """Cargas de Milky del rango, cacheadas (`/api/entregas/comparar` y el Balance de leche
    comparten la misma clave, así que no se loguea dos veces). Lanza lo que lance `cicla`."""
    def traer():
        cargas, incompleto = cicla.obtener_cargas(desde, hasta, usuario, password)
        return {"cargas": cargas, "incompleto": incompleto}
    return _cache_o_traer(_clave_cicla(tambo, desde, hasta), CICLA_CACHE_TTL_S, traer)


def _entregas_laser(tambo: str, cx: dict) -> dict:
    """Entregas de La Serenísima del tambo (los dos períodos), con el mismo caché que su tarjeta."""
    return _cache_o_traer(_clave_laser(tambo, cx), LASER_CACHE_TTL_S, lambda: _laser_traer(cx))


class BalanceError(Exception):
    """Un fallo del Balance de leche que el endpoint traduce a respuesta HTTP."""

    def __init__(self, mensaje: str, status: int):
        super().__init__(mensaje)
        self.mensaje, self.status = mensaje, status


BALANCE_DIAS_DEFECTO = 20      # 21 días con hoy: alcanzan para ≥ 15 días cerrados aunque DelPro consolide tarde
BALANCE_KG_TTL_S = 600


def _tambo_con_milky(tambo: str) -> bool:
    """Milky y las credenciales `MILKY_*` son de UNA instalación: la del principal de fábrica, o la de un tambo que
    declaró el caudalímetro CICLA en su configuración. Sin esto, elegir otro tambo en el selector cruzaba SU DelPro
    con los litros de La Ponderosa y mostraba, en rojo, desvíos de decenas de % como si fueran pérdidas."""
    elegido = configuracion_tambo.config_de(tambo).get("caudalimetro")
    return elegido == "cicla" or (tambo == tambos.PRINCIPAL_DE_FABRICA and elegido != "planilla")


def _planilla_del_tambo(tambo: str) -> bool:
    """Si lo que midió el tambo se carga en LactIA por Excel o a mano (ver `despachos_planilla`)."""
    return configuracion_tambo.config_de(tambo).get("caudalimetro") == "planilla"


def _planilla_de_la_usina(tambo: str) -> bool:
    """Lo mismo, para lo que informa la usina."""
    return configuracion_tambo.config_de(tambo).get("usina_lactea") == "planilla"


def _conexion_milky(tambo: str) -> tuple:
    """La cuenta del caudalímetro de ESTE tambo: ((usuario, contraseña), None) o (None, por qué no hay)."""
    if not _tambo_con_milky(tambo):
        return None, ("Milky (el caudalímetro CICLA) no está configurado para este tambo "
                      "(Configuración › Caudalímetro).")
    return cicla.conexion(configuracion_tambo.config_de(tambo))


def _clave_cicla(tambo: str, desde, hasta) -> str:
    """Caché de las cargas de Milky de un tambo: cada uno puede entrar con otra cuenta."""
    return _clave(tambo, f"cicla:{desde.isoformat()}:{hasta.isoformat()}")


CAMION_FUENTES = {"la_serenisima": "La Serenísima", "planilla": "la planilla de la usina", "delpro": "DelPro (despachos)"}


def _camion_balance(tambo: str, desde: datetime.date, hasta: datetime.date):
    """El "camión" del Balance (lo que se entregó): -> (litros por día | None, fuente | None, uso interno por día).

    1. La Serenísima, si el tambo la tiene conectada (`_conexion_laser`). Si falla NO se pasa a otra fuente en silencio:
       el balance sale sin camión, como siempre. Dos fuentes con nombres distintos que se cambian solas
       harían que el mismo gráfico signifique cosas distintas según el día.
    2. Si no, los despachos cargados en DelPro (menú Leche > Despachos de leche) con la leche de uso interno.
       Lanza `despachos_delpro.DespachosError` si no se pueden leer. Sin despachos en el rango: sin camión.
    """
    if _planilla_de_la_usina(tambo):
        entregas = despachos_planilla.entregas(tambo, desde, hasta)
        return balance_leche.litros_comprador_por_dia(entregas) or None, "planilla", {}
    cx, _ = _conexion_laser(tambo)
    if cx:
        try:
            entregas = _entregas_laser(tambo, cx)["entregas"]
            return balance_leche.litros_comprador_por_dia(entregas), "la_serenisima", {}
        except Exception as exc:  # noqa: BLE001
            _registrar("_camion_balance", exc)
            return None, None, {}

    def traer():
        cargas, _incompleto = despachos_delpro.obtener_cargas(tambo, desde, hasta)
        return {"cargas": cargas, "uso": despachos_delpro.uso_interno(tambo, desde, hasta)}
    data = _cache_o_traer(_clave(tambo, f"balance_despachos:{desde.isoformat()}:{hasta.isoformat()}"),
                          BALANCE_KG_TTL_S, traer)
    por_dia = balance_leche.litros_despachos_por_dia(data["cargas"])
    if not por_dia:          # sin despachos con litros en el rango: el tambo no los carga (o no en esas fechas)
        return None, None, {}
    return por_dia, "delpro", balance_leche.uso_interno_por_dia(data["uso"])


def _precio_leche_balance(tambo: str) -> dict:
    """Precio del litro de leche del tambo (el de ⚙ Configuración si lo cargó; si no, el de la planilla de
    precios), para valuar la diferencia tanque -> camión del Balance. Nunca lanza ni inventa un precio: sin planilla (o sin la fila de leche) `valor` es None y el
    Balance sale igual, sin pesos. `estimado`: la planilla marca ese precio como ESTIMADO (mostrarlo junto a la cifra)."""
    try:
        pr = _precios_del_tambo(tambo)
    except Exception as exc:  # noqa: BLE001 - sin planilla legible no hay pesos, pero el balance sí
        return {"valor": None, "estimado": False, "via": None, "usd_litro": None, "tipo_cambio": None,
                "error": f"No se pudo leer la planilla de precios: {exc}"}
    valor = pr.get("precio_litro")
    cfg = configuracion_tambo.config_de(tambo)
    via = pr.get("leche_via")
    # De dónde salió lo cargado en ⚙ Configuración ("OCLA SEP/2026", "DolarHoy · oficial (venta)"), si se trajo de
    # internet; vacío si se tipeó a mano o si el precio viene de la planilla.
    origen = (cfg.get("precio_leche_origen") if via == "configuracion"
              else cfg.get("tipo_cambio_origen") if via == "usd" and cfg.get("tipo_cambio") else None)
    return {"valor": valor if valor else None, "estimado": bool(pr.get("leche_estimada")),
            "via": via, "usd_litro": pr.get("leche_usd_litro"), "origen": origen,
            "tipo_cambio": pr.get("tipo_cambio"),
            "error": None if valor else (pr.get("error") or "La planilla de precios no tiene el precio de la leche.")}


def _balance_leche(tambo: str, desde: datetime.date, hasta: datetime.date) -> dict:
    """Balance sala -> tanque -> camión entre dos fechas (ver balance_leche.py). Lanza `BalanceError`.

    Con caudalímetro de Milky hay tanque (sala -> tanque -> camión). Sin él, el camión se compara directo
    con la sala (sala -> camión) y hace falta una fuente de camión: La Serenísima o los despachos de DelPro.
    Sin camión, o si el comprador falla, el balance sale igual (`comprador_disponible` falso)."""
    planilla = _planilla_del_tambo(tambo)
    tiene_milky = _tambo_con_milky(tambo) or planilla           # algo mide el tanque: el caudalímetro o el tambo
    cargas = {"cargas": [], "incompleto": False}
    if planilla:
        cargas["cargas"] = despachos_planilla.cargas(tambo, desde, hasta)
    elif tiene_milky:
        cuenta, motivo = _conexion_milky(tambo)
        if cuenta is None:
            raise BalanceError(motivo, 400)
        try:
            cargas = _cargas_cicla(tambo, desde, hasta, *cuenta)
        except Exception as exc:  # noqa: BLE001
            raise BalanceError(f"CICLA: {exc}", 502) from exc

    clave_kg = _clave(tambo, f"balance_kg:{desde.isoformat()}:{hasta.isoformat()}")
    data_kg, _ = _cache_get(clave_kg, ttl=BALANCE_KG_TTL_S)
    if data_kg is None:
        try:
            data_kg = db.run_query(balance_leche.sql_kg_diarios(desde, hasta), tambo=tambo)
        except Exception as exc:  # noqa: BLE001
            raise BalanceError(f"DelPro: {exc}", 502) from exc
        _cache_set(clave_kg, data_kg)

    avisos = []
    try:
        comprador, fuente, uso = _camion_balance(tambo, desde, hasta)
    except despachos_delpro.DespachosError as exc:
        if not tiene_milky:
            raise BalanceError(f"DelPro: {exc}", 502) from exc
        comprador, fuente, uso = None, None, {}
        avisos.append(f"No se pudieron leer los despachos de DelPro: {exc}")
    if not tiene_milky and comprador is None:
        raise BalanceError("Este tambo no tiene el caudalímetro de Milky ni datos del camión: el balance necesita "
                           "los litros del tanque (Configuración › caudalímetro CICLA), los de La Serenísima o los "
                           "despachos de leche cargados en DelPro (menú Leche > Despachos de leche).", 400)

    milky = balance_leche.litros_milky_por_dia(cargas["cargas"])
    precio = _precio_leche_balance(tambo)
    resultado = balance_leche.calcular(balance_leche.filas_kg(data_kg), milky, comprador,
                                       balance_leche.factor_de(tambo), uso_interno=uso, con_tanque=tiene_milky,
                                       precio_litro=precio["valor"])
    resultado.update({"desde": desde.isoformat(), "hasta": hasta.isoformat(),
                      "precio_leche": precio,
                      "tanque_fuente": "planilla" if planilla else "cicla" if tiene_milky else None,
                      "camion_fuente": fuente,
                      "camion_fuente_label": CAMION_FUENTES.get(fuente),
                      "avisos": avisos,
                      "cicla_incompleto": cargas.get("incompleto", False),
                      "factor_defecto": balance_leche.FACTOR_DEFECTO,
                      "factor_densidad": round(balance_leche.FACTOR_DENSIDAD_TIPICO, 3)})
    return resultado


@app.post("/api/consulta")
def consulta():
    consulta_id = (request.json or {}).get("id", "")
    item = CONSULTAS.get(consulta_id)
    if not item:
        return jsonify({"error": "Consulta no encontrada."}), 404
    tambo = _tambo_del_request()
    try:
        data = _run_consulta(consulta_id, tambo)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 500
    return jsonify({
        "titulo": item["titulo"], "grafica": item["grafica"],
        "sql": _sql_de(consulta_id, tambo).strip(), **data,
    })


@app.get("/api/cotizaciones/dolar")
def api_cotizacion_dolar():
    """Dólar de venta (DolarHoy, con DolarApi de respaldo) para que la pantalla lo cargue en ⚙ Configuración.
    NO guarda nada: devuelve el valor y la persona decide si lo guarda. Las URLs son fijas (ver cotizaciones_externas)."""
    tipo = (request.args.get("tipo") or "oficial").strip().lower()
    if tipo not in cotizaciones_externas.TIPOS_DOLAR:
        return jsonify({"error": f"Tipo de dólar desconocido: «{tipo}». Los posibles son: "
                                 f"{', '.join(cotizaciones_externas.TIPOS_DOLAR)}."}), 400
    try:
        return jsonify(cotizaciones_externas.dolar(tipo))
    except cotizaciones_externas.CotizacionError as exc:
        return jsonify({"error": str(exc)}), 502


@app.get("/api/cotizaciones/leche")
def api_cotizacion_leche():
    """Precio nacional de la leche al productor ($/litro, OCLA) para cargarlo en ⚙ Configuración. No guarda nada."""
    try:
        return jsonify(cotizaciones_externas.precio_leche())
    except cotizaciones_externas.CotizacionError as exc:
        return jsonify({"error": str(exc)}), 502


@app.post("/api/diagnostico_baja")
def api_diagnostico_baja():
    """Lanza en segundo plano el diagnóstico de producción (ver `diagnostico_baja.py`): un día contra un
    rango de comparación. Tarda (consultas pesadas a DelPro), así que NO espera: devuelve el id del trabajo
    y la pantalla consulta `/api/diagnostico_baja/<id>` hasta que esté listo. Solo lectura."""
    tambo = _tambo_del_request()
    cuerpo = request.get_json(silent=True) or {}
    try:
        job = diagnostico_baja.iniciar(tambo, cuerpo.get("dia"), cuerpo.get("base_desde"), cuerpo.get("base_hasta"))
    except diagnostico_baja.DiagnosticoError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(job)


@app.get("/api/diagnostico_baja/<job_id>")
def api_diagnostico_baja_estado(job_id):
    _exigir_tambo_del_objeto(diagnostico_baja.tambo_de(job_id))
    job = diagnostico_baja.estado(job_id)
    if job is None:
        return jsonify({"error": "No se encontró ese análisis (se reinició el servidor, o ya es muy viejo). "
                                 "Volvé a pedirlo."}), 404
    return jsonify(job)


@app.post("/api/preguntar")
def preguntar():
    if not ai.api_disponible():
        return jsonify({
            "error": "La API de Claude no está configurada. Define la variable de "
                     "entorno ANTHROPIC_API_KEY y reinicia la aplicación."
        }), 503
    pregunta = ((request.json or {}).get("pregunta") or "").strip()
    if not pregunta:
        return jsonify({"error": "Escribe una pregunta."}), 400
    tambo = _tambo_del_request()
    # Candado de producción: no se ejecuta SQL generado por IA contra una base en
    # vivo. Solo quedan disponibles el dashboard, la rotativa, las tareas y las
    # consultas fijas (todas de solo lectura).
    if tambos.es_produccion(tambo):
        return jsonify({
            "error": "Las preguntas por IA están deshabilitadas para bases de "
                     "producción en vivo (por seguridad). Usá las consultas "
                     "predefinidas y el dashboard."
        }), 403
    if not _sql_libre_permitido(tambo):
        return jsonify({"error": "Las preguntas libres leen toda la base, y en la de este tambo hay rebaños que no son "
                                 "suyos: quedan para quien ve todos los tambos."}), 403
    try:
        plan = ai.pregunta_a_sql(pregunta)
    except Exception as exc:  # noqa: BLE001
        _registrar("preguntar", exc)
        return jsonify({"error": f"No se pudo armar la consulta: {agente.motivo_de_falla(exc)}"}), 502
    try:
        data = db.run_query(plan["sql"], tambo=tambo)
    except db.UnsafeQueryError as exc:
        return jsonify({"error": f"Consulta rechazada por seguridad: {exc}"}), 400
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"Error ejecutando SQL: {exc}", "sql": plan.get("sql")}), 500
    analisis = ""
    try:
        analisis = ai.analizar_resultados(pregunta, data["columns"], data["rows"])
    except Exception as exc:  # noqa: BLE001
        _registrar("preguntar", exc)
        pass  # el análisis es opcional; la consulta ya respondió
    return jsonify({
        "titulo": plan.get("titulo", pregunta),
        "supuestos": plan.get("supuestos", ""),
        "grafica": plan.get("grafica", {"tipo": "table", "eje_x": "", "series": []}),
        "sql": plan.get("sql", ""),
        "analisis": analisis,
        **data,
    })


@app.post("/api/agente/preguntar")
@auth.requiere_rol("admin")
def api_agente_preguntar():
    """Agente que responde preguntas del tambo encadenando herramientas (los
    mismos endpoints que usa cada pantalla) en vez de escribir SQL a ciegas —
    ver el docstring de `agente.py` para el porqué. A diferencia de
    `/api/preguntar`, SÍ corre en tambos de producción: las herramientas son
    consultas fijas y auditadas, no SQL generado en el momento (ese camino
    sigue existiendo solo como último recurso dentro del propio agente, y ahí
    sí respeta el mismo candado que `/api/preguntar`)."""
    if not agente.api_disponible():
        return jsonify({
            "error": "La API de Claude no está configurada. Define la variable de "
                     "entorno ANTHROPIC_API_KEY y reiniciá la aplicación."
        }), 503
    body = request.json or {}
    pregunta = (body.get("pregunta") or "").strip()
    if not pregunta:
        return jsonify({"error": "Escribí una pregunta."}), 400
    historial = body.get("mensajes") if isinstance(body.get("mensajes"), list) else None
    formato = body.get("formato") if body.get("formato") in agente.FORMATOS else None
    tambo = _tambo_del_request()
    try:
        resultado = agente.responder(pregunta, tambo, historial=historial, formato=formato,
                                     sql_libre=_sql_libre_permitido(tambo))
    except Exception as exc:  # noqa: BLE001
        _registrar("agente", exc)
        return jsonify({"error": f"No se pudo responder: {agente.motivo_de_falla(exc)}"}), 502
    return jsonify(resultado)


@app.post("/api/agente/correo")
@auth.requiere_rol("admin")
def api_agente_correo():
    """Manda por correo una respuesta del chat, con sus gráficos, a la dirección que escribió el usuario (ver `respuesta_correo`)."""
    if (request.content_length or 0) > respuesta_correo.MAX_CUERPO:
        return jsonify({"error": "La respuesta es demasiado pesada para un correo. Guardala como PDF y adjuntala."}), 413
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "No se pudo leer el pedido."}), 400
    tambo = _tambo_del_request()
    try:
        pedido = respuesta_correo.leer(cuerpo)
    except respuesta_correo.PedidoInvalido as exc:
        return jsonify({"error": str(exc)}), 400
    if not correo.configurado():
        return jsonify({"error": "El correo de LactIA no está configurado en este servidor."}), 503
    nombre = tambos.nombre_de(tambo)
    try:
        correo.enviar_html(respuesta_correo.texto_plano(pedido, nombre), respuesta_correo.html(pedido, nombre),
                           asunto=respuesta_correo.asunto(pedido, nombre), destino=pedido["para"],
                           imagenes={g["id"]: g["png"] for g in pedido["graficos"]})
    except correo.CorreoError as exc:
        _registrar("agente_correo", exc)
        return jsonify({"error": "El correo no salió: el servidor de correo no lo aceptó o no contestó." if exc.no_salio else
                        "Se cortó la conexión mientras se mandaba: puede haber llegado. Fijate antes de mandarlo otra vez."}), 502
    return jsonify({"ok": True, "para": pedido["para"]})


def _cuerpo_json_o_400():
    """El cuerpo JSON como dict, o None si no lo es (el llamador contesta 400)."""
    if not request.is_json:
        return None
    cuerpo = request.get_json(silent=True)
    return cuerpo if isinstance(cuerpo, dict) else None


# ---------------------------------------------------------------------------
# "Preguntale a IA" por WhatsApp: números autorizados (⚙ Configuración,
# whatsapp_ia.py) le preguntan directo al mismo agente de /api/agente/preguntar
# -- por eso funciona en tambos de producción, a diferencia del SQL-a-ciegas
# de /api/preguntar. Sin sesión/login (Twilio llama esta URL directo, nadie
# inició sesión), así que la seguridad es: (1) se valida que el pedido venga
# realmente de Twilio (firma X-Twilio-Signature -- si no, cualquiera que se
# entere de la URL podría fingir ser un número autorizado) y (2) el número de
# origen tiene que estar en la lista de autorizados, cada uno atado a UN
# tambo fijo.
#
# La firma se valida con la URL PÚBLICA fija, no con request.url: la app
# corre detrás de Cloudflare Tunnel sin ProxyFix, así que request.url ve la
# URL interna (http://127.0.0.1:5310/...), no la que Twilio realmente llamó
# -- si se usara esa, la firma nunca daría válida.
# ---------------------------------------------------------------------------
_WEBHOOK_WHATSAPP_URL = os.environ.get("LACTIA_URL_PUBLICA", "https://www.analiticastambo.com").rstrip("/") \
    + "/webhook/whatsapp"
_WEBHOOK_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webhook_whatsapp.log")


def _log_webhook(mensaje: str):
    """Log mínimo del webhook a un archivo propio (no a stdout): el proceso
    puede correr sin consola visible (Programador de tareas), donde un
    print() se pierde. Solo para diagnosticar -- si falla, no debe romper el
    webhook por eso."""
    try:
        with open(_WEBHOOK_LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')} {mensaje}\n")
    except Exception as exc:  # noqa: BLE001
        _registrar("_log_webhook", exc)
        pass


def _responder_whatsapp_ia(origen: str, pregunta: str, tambo: str):
    if not agente.api_disponible():
        _log_webhook("ABORTADO -- agente.api_disponible() es False (¿falta ANTHROPIC_API_KEY?)")
        return
    try:
        # Los números del principal de fábrica siguen como siempre; los de otro, SQL libre solo si su base es solo suya.
        resultado = agente.responder(pregunta, tambo, estilo="whatsapp",
                                     sql_libre=tambo == tambos.PRINCIPAL_DE_FABRICA or _solo_sus_rebanos(tambo))
        respuesta = resultado.get("respuesta") or "No pude generar una respuesta."
    except Exception as exc:  # noqa: BLE001
        respuesta = f"No pude responder: {agente.motivo_de_falla(exc)}"
        _log_webhook(f"ERROR en agente.responder: {exc}")
    try:
        for parte in whatsapp.partes(respuesta):
            whatsapp.enviar(parte, destino=origen)
        _log_webhook(f"RESPONDIDO a {origen}: {respuesta[:120]!r}")
    except Exception as exc:  # noqa: BLE001
        _log_webhook(f"ERROR mandando la respuesta por WhatsApp: {exc}")


def _confirmacion_vigilat_por_whatsapp(origen: str, texto: str):
    """Lo que hay que contestar si el mensaje era una confirmación de Vigilat («OK 12»), o `None` si no lo era. Una
    falla acá no puede dejar sin respuesta a quien le pregunta a la IA."""
    try:
        if not os.path.exists(vigilante_estado.RUTA_DB):
            return None
        cfg, _problema = vigilat_config.leer()
        return vigilat_motor.confirmar_por_respuesta(cfg, vigilat_estado.Estado(), origen, texto)
    except Exception as exc:  # noqa: BLE001
        _log_webhook(f"ERROR revisando una confirmación de Vigilat: {exc}")
        return None


def _contestar_whatsapp(destino: str, texto: str):
    try:
        whatsapp.enviar(texto, destino=destino)
    except Exception as exc:  # noqa: BLE001
        _log_webhook(f"ERROR mandando la respuesta por WhatsApp: {exc}")


@app.post("/webhook/whatsapp")
def webhook_whatsapp():
    from twilio.request_validator import RequestValidator
    token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    firma = request.headers.get("X-Twilio-Signature", "")
    origen_crudo = request.form.get("From") or "(sin From)"
    if not token or not RequestValidator(token).validate(_WEBHOOK_WHATSAPP_URL, request.form, firma):
        _log_webhook(f"RECHAZADO por firma inválida -- From={origen_crudo}")
        return "", 403
    origen = (request.form.get("From") or "").replace("whatsapp:", "").strip()
    pregunta = (request.form.get("Body") or "").strip()
    respuesta_vigilat = _confirmacion_vigilat_por_whatsapp(origen, pregunta)
    if respuesta_vigilat:
        _log_webhook(f"VIGILAT -- From={origen} -> {respuesta_vigilat!r}")
        threading.Thread(target=_contestar_whatsapp, args=(origen, respuesta_vigilat), daemon=True).start()
        return "", 204
    tambo = whatsapp_ia.tambo_autorizado(origen)
    if tambo and tambos.de_baja(tambo):
        tambo = None
    if not tambo or not pregunta:
        _log_webhook(f"IGNORADO -- From={origen!r} autorizado={tambo is not None} "
                     f"pregunta_vacía={not pregunta}")
        return "", 204  # número no autorizado, o mensaje vacío: se ignora en silencio
    _log_webhook(f"OK -- From={origen} tambo={tambo} pregunta={pregunta!r}")
    threading.Thread(target=_responder_whatsapp_ia, args=(origen, pregunta, tambo), daemon=True).start()
    return "", 204


@app.get("/api/whatsapp_ia/autorizados")
@auth.requiere_rol("admin")
def api_whatsapp_ia_listar():
    return jsonify({"autorizados": [a for a in whatsapp_ia.listar() if auth.puede_ver(a.get("tambo"))]})


@app.post("/api/whatsapp_ia/autorizados")
@auth.requiere_rol("admin")
def api_whatsapp_ia_guardar():
    items = (request.json or {}).get("autorizados")
    if not isinstance(items, list):
        return jsonify({"error": "Formato inválido."}), 400
    if auth.tambos_permitidos() is not None:
        if not all(isinstance(a, dict) and auth.puede_ver(str(a.get("tambo", "")).strip()) for a in items):
            return jsonify({"error": "Solo podés dar acceso a tus tambos."}), 403
        items = [a for a in whatsapp_ia.listar() if not auth.puede_ver(a.get("tambo"))] + items    # los ajenos quedan
    try:
        whatsapp_ia.guardar(items)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Alertas por WhatsApp (Twilio): revisa en los días/horarios configurados
# (⚙ Configuración, tarjeta 🔔 Alertas — antes fijo a las 8:00 y 20:00 todos
# los días, ver config_alertas.horario()) las condiciones fuera de rango y
# manda TODO junto en UN solo mensaje por ciclo (pedido explícito del
# usuario: antes cada carga de CICLA fuera de rango, cada puesto con
# incidencias, etc. mandaba su propio WhatsApp/mail por separado, y un día
# con varios problemas eran decenas de avisos sueltos). Rutina e incidencias
# usan la misma caché que las pantallas, pero si lo guardado venció se
# consultan acá y se espera (ver `_consulta_al_dia`): el aviso no decide con
# datos viejos.
# ---------------------------------------------------------------------------
ALERTA_TEMP_CICLA_C = 5.0         # temperatura del caudalímetro (más estricta que la visual de 4°C)
ALERTA_UFC_LASER = 40.0           # U.F.C. de La Serenísima
ALERTA_RUTINA_SCORE_MIN = 60      # score de una sesión de rutina de ordeño

# Canales de alerta disponibles: WhatsApp (Twilio, de pago) y Telegram/Email
# (gratis). Cada uno se manda solo si está CONFIGURADO (credenciales puestas
# por variable de entorno) y ACTIVADO (tildado en la interfaz).
_CANALES_MOD = {"whatsapp": whatsapp, "telegram": telegram_bot, "correo": correo}


def _canales_disponibles():
    """Módulos de canal configurados y tildados ahora mismo."""
    return [mod for nombre, mod in _CANALES_MOD.items()
            if config_alertas.activo(nombre) and mod.configurado()]


def _ids_de_canales_disponibles() -> list:
    """Los ids de los canales tildados Y configurados ahora (lo mismo que `_canales_disponibles`, pero por nombre)."""
    return [nombre for nombre, mod in _CANALES_MOD.items() if config_alertas.activo(nombre) and mod.configurado()]


def _enviar_informe_a_canal(canal: str, armado: dict) -> None:
    """Manda un informe programado por UN canal (la pasada de `informes_envios` llama a esto una vez por canal y anota el resultado de cada uno). Con el
    Excel adjunto por correo y Telegram; por WhatsApp (Twilio) solo el resumen en texto. Levanta si el canal no está disponible o falla: ahí no se
    traga nada, y quien llama guarda solo una frase fija (nunca el texto de la excepción)."""
    mod = _CANALES_MOD.get(canal)
    if mod is None or not (config_alertas.activo(canal) and mod.configurado()):
        raise envio_red.CanalNoDisponible()                                     # se SABE que no se llamó a ningún canal: se anota «fallido», no «sin confirmar»
    datos = armado.get("datos")
    texto = informes_envios.texto_para(armado, canal)                           # el MISMO texto que «Ver cómo queda» le muestra a cada canal
    if datos and canal == "correo":
        correo.enviar_con_adjunto(armado["asunto"], texto, armado["nombre_archivo"], datos)
    elif datos and canal == "telegram":
        telegram_bot.enviar_documento(armado["nombre_archivo"], datos, texto)      # el pie de un archivo: 1.024 letras como máximo
    elif canal == "correo":
        mod.enviar(texto, asunto=armado.get("asunto"))                          # el asunto del informe, no el de una alerta
    else:
        mod.enviar(texto)


def _enviar_a_canales_activos(mensaje: str):
    """Manda el mensaje por todos los canales activos. Solo levanta error si
    NINGUNO pudo mandarlo (para no tapar un canal que sí funcionó)."""
    canales = _canales_disponibles()
    if not canales:
        raise RuntimeError("No hay ningún canal de alerta configurado y activado.")
    ultimo_error = None
    enviado = False
    for mod in canales:
        try:
            mod.enviar(mensaje)
            enviado = True
        except Exception as exc:  # noqa: BLE001
            ultimo_error = exc
    if not enviado:
        raise ultimo_error


def _enviar_resumen_a_canales_activos(texto: str, html: str):
    """Como _enviar_a_canales_activos, pero al canal de correo le manda la
    versión HTML (con badges de color reales — ver `tablero.html_resumen`)
    en vez de solo el texto plano que reciben WhatsApp/Telegram."""
    canales = _canales_disponibles()
    if not canales:
        raise RuntimeError("No hay ningún canal de alerta configurado y activado.")
    ultimo_error = None
    enviado = False
    for mod in canales:
        try:
            if mod is correo and html:
                correo.enviar_html(texto, html)
            else:
                mod.enviar(texto)
            enviado = True
        except Exception as exc:  # noqa: BLE001
            ultimo_error = exc
    if not enviado:
        raise ultimo_error


def _lineas_alerta_balance(tambo: str, registrar: bool = False) -> list:
    """Líneas de alerta del Balance de leche (sala -> tanque -> camión): los días con desvío
    fuera de ±3 % en algún tramo, una sola vez por día y tramo (ver balance_leche.evaluar_alertas).

    `registrar=False` (botón "Probar") calcula lo mismo sin guardar qué se avisó: si no, probar
    el mensaje "gastaría" el aviso y el ciclo real ya no lo mandaría. Un tambo CON Milky pero sin sus
    credenciales no tiene balance: no se avisa nada (igual que la alerta de temperatura); uno SIN Milky
    avisa el tramo sala -> camión si tiene despachos de DelPro o La Serenísima, y si no tiene ninguna
    fuente de camión no dice nada (no es una falla). Una fuente caída es
    una línea de advertencia, nunca una excepción: no tiene que cortar las demás alertas."""
    if _tambo_con_milky(tambo) and _conexion_milky(tambo)[0] is None:
        return []
    try:
        hoy = datetime.date.today()
        try:
            balance = _balance_leche(tambo, hoy - datetime.timedelta(days=BALANCE_DIAS_DEFECTO), hoy)
        except BalanceError as exc:
            if exc.status == 400:       # nada que comparar (sin Milky ni camión): no es una falla, no se avisa
                return []
            raise
        avisados = balance_leche.leer_avisados(tambo)
        eventos, nuevos = balance_leche.evaluar_alertas(balance["dias"], avisados)
        if registrar and nuevos != avisados:
            balance_leche.guardar_avisados(tambo, nuevos)
        return balance_leche.texto_alerta(eventos, balance["umbral"])
    except Exception as exc:  # noqa: BLE001
        return [f"⚠️ Balance de leche: no se pudo revisar ({exc})."]


def _scores_rutina_de_hoy(tambo: str) -> list:
    """El score de cada sesión de ordeño de HOY, para el aviso. Corre solo, así que la rutina y el % de identificación
    se consultan acá si lo guardado venció (ver `_consulta_al_dia`); si no se puede, la excepción sube y el aviso lo
    dice, en vez de puntuar con la foto de cuando alguien abrió la pantalla. Puede incluir un ordeño en marcha: medido
    en La Ponderosa (19/11/2026), a medio hacer puntúa casi igual que entero (con 20 vacas o más, ±3 puntos)."""
    hoy = dia_tambo.hoy(tambo).isoformat()
    sala = salas.de(tambo)
    data = _consulta_al_dia(f"rutina:{hoy}", tambo, sala.sql_rutina(hoy), max_rows=rutina.MAX_FILAS_DIA)
    por_dia, _ = _cache_get(_clave(tambo, f"identificacion:{hoy}:{hoy}"))
    if por_dia is None:
        por_dia = _calcular_identificacion(tambo, hoy, hoy)
    resultado = sala.analizar_dia(tambo, data["columns"], data["rows"], hoy, _grupos_ordene(tambo),
                                  pesos=calificacion.pesos_guardados(tambo),
                                  max_sesiones=_max_sesiones(tambo), nombres=_nombres_grupos(tambo),
                                  umbral_prep_s=_umbral_prep_guardado(tambo),
                                  identificacion_pct=por_dia.get(hoy))
    return [s["score"] for s in resultado["sesiones"]]


def _incidencias_para_el_aviso(tambo: str) -> tuple:
    """`(filas, por_unidad, problema)` para la línea de incidencias de las alertas: cada fila es `(número, sus puestos,
    incidencias de las últimas 24 horas)`. Donde en la espina dos puestos comparten la unidad, el número es el de la
    unidad y suma los dos (`problema`: por qué no se pudieron juntar)."""
    medidas = ("desliz", "patadas", "bloqueos", "recoloc")
    if tambos.tipo_sala(tambo) != "convencional":
        data = _consulta_al_dia("ordeno_inc", tambo)
        if not data or not data.get("rows"):
            return [], False, None
        idx = {c: i for i, c in enumerate(data["columns"])}
        return [(r[idx["posicion"]], [r[idx["posicion"]]], sum(r[idx[c]] or 0 for c in medidas))
                for r in data["rows"]], False, None
    data = _consulta_al_dia("sala_inc", tambo, sql=sala_convencional.sql_sala_incidencias(), max_rows=500)
    lados, por_lado = _forma_unidades(tambo, "convencional")
    por_unidad = bool(unidades_config.leer(tambo, "convencional")[0]["compartidas"] and lados > 1 and por_lado)
    lista, problema = unidades.incidencias_por_unidad(data["columns"], data["rows"], lados, por_lado, por_unidad)
    return [(u["unidad"], u["puestos"], sum(u[c] for c in medidas)) for u in lista], por_unidad, problema


def _lineas_alertas_planilla(tambo: str) -> list:
    """Lo mismo que se avisa de CICLA y de La Serenísima, para lo cargado por planilla: temperatura desde el día anterior y
    bacterias del mes en curso."""
    lineas, hoy = [], datetime.date.today()
    try:
        if _planilla_del_tambo(tambo):
            n = sum(1 for c in despachos_planilla.cargas(tambo, hoy - datetime.timedelta(days=1), hoy)
                    if c["temperatura"] is not None and c["temperatura"] > ALERTA_TEMP_CICLA_C)
            if n:
                lineas.append(f"🌡️ Despachos de leche: {n} con temperatura sobre {ALERTA_TEMP_CICLA_C}°C.")
        if _planilla_de_la_usina(tambo):
            n = sum(1 for e in despachos_planilla.entregas(tambo, hoy.replace(day=1), hoy)
                    if e["ufc"] is not None and e["ufc"] > ALERTA_UFC_LASER)
            if n:
                lineas.append(f"🧪 Usina: {n} entrega(s) del mes con U.F.C. sobre {round(ALERTA_UFC_LASER)}.")
    except Exception as exc:  # noqa: BLE001
        lineas.append(f"⚠️ Despachos de leche: no se pudo revisar ({exc}).")
    return lineas


def _lineas_alertas_puntuales(tambo: str, registrar: bool = False) -> list:
    """Una línea de texto por tipo de alerta puntual que tenga algo que
    contar HOY (temperatura CICLA, U.F.C. de La Serenísima, score de
    rutina, incidencias de la rotativa) -- antes cada condición individual
    (cada carga, cada puesto) armaba su propio mensaje aparte; ahora se
    agrega en UNA línea por tipo, para que un día con varios problemas siga
    siendo parte de un solo envío.

    CADA CHEQUEO VA EN SU PROPIO try/except: son cuatro fuentes independientes
    (dos de ellas, CICLA y La Serenísima, logins externos que expiran solos)
    y antes bastaba con que UNA fallara -- típicamente CICLA con la sesión
    vencida -- para que la excepción cortara la función entera y las otras
    tres ni se calcularan. En el mensaje de prueba eso se veía como "No se
    pudo armar el mensaje"; en el envío real (`_revisar_alertas_whatsapp`,
    que traga la excepción para no tirar abajo el hilo de fondo) era peor:
    NINGÚN aviso salía ese día, ni siquiera por algo que sí se pudo leer
    (score de rutina, incidencias). Ahora una fuente caída se reporta como
    una línea de advertencia más, y el resto sigue evaluándose igual."""
    lineas = []

    def _rango(valores, decimales=0):
        """"55" si es un solo valor, "48 – 62" si hay varios distintos --
        mostrar "55 – 55" cuando hay uno solo queda raro."""
        lo, hi = min(valores), max(valores)
        if round(lo, decimales) == round(hi, decimales):
            return f"{lo:.{decimales}f}"
        return f"{lo:.{decimales}f} – {hi:.{decimales}f}"

    cuenta, _ = _conexion_milky(tambo)
    if cuenta:
        try:
            hoy = datetime.date.today()
            cargas, _incompleto = cicla.obtener_cargas(hoy - datetime.timedelta(days=1), hoy, *cuenta)
            # SOLO las cargas que se venden. Medido sobre 130 cargas (17/10 al 07/11/2026): de
            # las 50 que pasaron de 5 °C, 49 eran de guachera (leche para los terneros, mediana
            # 6,6 °C) y 1 de las 65 de venta. Contarlas todas hacía sonar el aviso todos los días
            # por leche que nunca llega al comprador.
            altas = [c["temperatura"] for c in cargas
                     if c.get("es_venta") and c["temperatura"] is not None
                     and c["temperatura"] > ALERTA_TEMP_CICLA_C]
            if altas:
                lineas.append(f"🌡️ CICLA: {len(altas)} carga(s) de venta hoy con temperatura sobre el umbral "
                              f"({_rango(altas, 1)}°C, umbral {ALERTA_TEMP_CICLA_C}°C).")
        except Exception as exc:  # noqa: BLE001
            lineas.append(f"⚠️ CICLA: no se pudo revisar ({exc}).")
    lineas += _lineas_alertas_planilla(tambo)

    cx, _ = _conexion_laser(tambo)
    if cx:
        try:
            entregas = laserenisima.obtener_entregas(cx["usuario"], cx["password"], cx["tambo"])
            altas = [e["ufc"] for e in entregas if e["ufc"] is not None and e["ufc"] > ALERTA_UFC_LASER]
            if altas:
                lineas.append(f"🧪 La Serenísima: {len(altas)} entrega(s) con U.F.C. sobre el umbral "
                              f"({_rango(altas)}, umbral {round(ALERTA_UFC_LASER)}).")
        except Exception as exc:  # noqa: BLE001
            lineas.append(f"⚠️ La Serenísima: no se pudo revisar ({exc}).")

    lineas += _lineas_alerta_balance(tambo, registrar)   # ya resiliente: ver ahí

    try:
        # Una sesión que la sala no permite calificar viene sin score (None): no es baja y no tapa a las demás.
        bajas = [s for s in _scores_rutina_de_hoy(tambo) if s is not None and s < ALERTA_RUTINA_SCORE_MIN]
        if bajas:
            lineas.append(f"⏱️ Rutina de ordeño: {len(bajas)} sesión(es) hoy con score bajo "
                          f"({_rango(bajas)}%, umbral {ALERTA_RUTINA_SCORE_MIN}%).")
    except Exception as exc:  # noqa: BLE001
        lineas.append(f"⚠️ Rutina de ordeño: no se pudo evaluar ({exc}).")

    try:
        totales, por_unidad, problema = _incidencias_para_el_aviso(tambo)
        if problema:
            lineas.append(f"⚠️ Incidencias: no se pudo evaluar. {problema}")
        if totales:
            mediana = statistics.median(t for _n, _p, t in totales)
            umbral_rojo = max(round(mediana * 2.5), 4)
            problemas = sorted([x for x in totales if x[2] >= umbral_rojo], key=lambda x: -x[2])
            if problemas:
                # Si ya hay un registro abierto en la Bitácora para ese puesto (en la unidad, para cualquiera de los
                # dos), se aclara en vez de repetir el mismo aviso como si fuera nuevo cada vez que se dispara la
                # alerta (ver bitacora.abiertos_por_puesto).
                reportados = bitacora.abiertos_por_puesto(tambo)
                partes = []
                for numero, puestos, t in problemas:
                    fechas = [reportados[int(p)] for p in puestos if p is not None and int(p) in reportados]
                    extra = f", ya reportado el {min(fechas)}" if fechas else ""      # el más viejo (fechas ISO)
                    cual = (f"unidad {numero} (puestos {' y '.join(str(p) for p in puestos)})" if por_unidad
                            else f"puesto {numero}")
                    partes.append(f"{cual} ({t}{extra})")
                que = "unidad(es)" if por_unidad else "puesto(s)"
                lineas.append(f"🔧 Incidencias: {len(problemas)} {que} muy por encima de la mediana "
                              f"({mediana:.0f}) hoy — {', '.join(partes)}. Posible unidad fallada.")
    except Exception as exc:  # noqa: BLE001
        lineas.append(f"⚠️ Incidencias: no se pudo evaluar ({exc}).")

    return lineas


def _html_alertas_puntuales(lineas: list) -> str:
    from html import escape as esc
    filas = "".join(
        f'<tr><td style="padding:7px 0;border-bottom:1px solid #eef1f4;color:#334155;font-size:13px;">'
        f'{esc(l)}</td></tr>' for l in lineas
    )
    return f"""<div style="background:#f1f5f9;padding:24px 12px;font-family:-apple-system,'Segoe UI',Arial,sans-serif;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;margin:0 auto;background:#ffffff;border-radius:10px;border:1px solid #e2e8f0;overflow:hidden;">
<tr><td style="background:#0072CE;padding:16px 20px;">
<span style="color:#ffffff;font-size:17px;font-weight:700;">⚠️ Alertas puntuales</span>
</td></tr>
<tr><td style="padding:4px 20px 20px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{filas}</table>
</td></tr>
</table>
</div>"""


def _lineas_vigilante_retenidos(tambo: str, registrar: bool) -> list:
    """Los avisos que Vigilat no mandó por pasarse del máximo del día (ver `vigilat_motor`), para decirlos en el
    próximo mensaje consolidado. Solo el tambo del vigilante. El ciclo real (`registrar=True`) los consume; «Probar»
    los muestra sin gastarlos. Si el vigilante nunca corrió, no existe su base y no se crea una solo por mirar."""
    if tambo != tambos.DEFAULT_TAMBO or not os.path.exists(vigilante_estado.RUTA_DB):
        return []
    try:
        est = vigilante_estado.Estado(vigilante_estado.RUTA_DB)
        lineas = est.tomar_retenidos() if registrar else est.retenidos()
    except Exception as exc:  # noqa: BLE001 - el vigilante no puede tumbar el mensaje de las 08:00
        _registrar("_lineas_vigilante_retenidos", exc)
        return []
    if not lineas:
        return []
    return [f"👁 Vigilat retuvo {len(lineas)} aviso(s) por el máximo de mensajes del día:"] + [f"• {l}" for l in lineas]


def _claves_del_resumen(tambo: str) -> set:
    """Las tarjetas del Tablero que el tambo tildó para el resumen periódico (y no apagó)."""
    return {c for c, cfg in tablero.config_de(tambo).items()
            if cfg.get("incluir_resumen") and cfg.get("activo") is not False}


def _construir_mensaje_alertas(tambo: str, registrar: bool = False):
    """Arma UN solo mensaje con todo lo que haya para avisar, en vez de un
    envío por cada condición (ver comentario de más arriba). Orden pedido
    por el usuario: Tablero de Diagnóstico, alertas puntuales (CICLA/La
    Serenísima/rutina/incidencias), Check-list. Del Tablero, el ciclo real
    (`registrar=True`) calcula antes de mandar lo que les falta o se les venció
    a las tarjetas del resumen; «Probar» no espera y marca lo viejo como «dato
    viejo». Rutina e incidencias se consultan si lo guardado venció. Devuelve
    (texto, html), o (None, None) si no hay nada que contar.

    Cada una de las tres SECCIONES va en su propio try/except, por la misma
    razón que _lineas_alertas_puntuales aísla sus cuatro chequeos: que el
    Tablero no se pueda armar (o el check-list falle al leer su base) no
    tiene por qué tapar las otras dos secciones, que pueden estar perfectas.
    Antes una sola sección rota tiraba abajo TODO el mensaje -- en el botón
    "Probar" se veía como "No se pudo armar el mensaje", y en el envío real
    programado (que atrapa la excepción para no matar el hilo de fondo) el
    tambo directamente no recibía nada ese día, de ninguna sección."""
    partes_texto = []
    secciones_html = []

    try:
        valores = _valores_tablero(tambo, al_dia=_claves_del_resumen(tambo) if registrar else ())
        armado = tablero.armar(valores, tablero.config_de(tambo), lecturas=tablero.lecturas_de(tambo),
                           sala=tambos.tipo_sala(tambo))
        texto_tablero = tablero.texto_resumen(armado, nombre_tambo=tambos.nombre_de(tambo))
        if texto_tablero:
            partes_texto.append(texto_tablero)
            secciones_html.append(tablero.html_resumen(armado, nombre_tambo=tambos.nombre_de(tambo)))
    except Exception as exc:  # noqa: BLE001
        partes_texto.append(f"⚠️ Tablero de Diagnóstico: no se pudo armar ({exc}).")

    lineas = _lineas_alertas_puntuales(tambo, registrar)   # ya resiliente por fuente, ver ahí
    if lineas:
        partes_texto.append("\n".join(lineas))
        secciones_html.append(_html_alertas_puntuales(lineas))

    retenidos = _lineas_vigilante_retenidos(tambo, registrar)
    if retenidos:
        partes_texto.append("\n".join(retenidos))
        secciones_html.append(_html_alertas_puntuales(retenidos))

    if config_alertas.checklist_resumen_activo():
        try:
            datos_cl = checklist.novedades(tambo)
            texto_cl = checklist.texto_novedades(datos_cl, nombre_tambo=tambos.nombre_de(tambo))
            if texto_cl:
                partes_texto.append(texto_cl)
                secciones_html.append(checklist.html_novedades(datos_cl, nombre_tambo=tambos.nombre_de(tambo)))
        except Exception as exc:  # noqa: BLE001
            partes_texto.append(f"⚠️ Check-list de control: no se pudo revisar ({exc}).")

    if not partes_texto:
        return None, None
    return "\n\n".join(partes_texto), "".join(secciones_html) or None


def _revisar_alertas_whatsapp():
    if not _canales_disponibles():
        return
    try:
        # `registrar=True` SOLO acá: el ciclo real es el que "gasta" el aviso del Balance de leche
        # (se avisa una vez por día y tramo). El botón "Probar" arma el mismo mensaje sin gastarlo.
        texto, html = _construir_mensaje_alertas(tambos.DEFAULT_TAMBO, registrar=True)
        if texto:
            _enviar_resumen_a_canales_activos(texto, html)
    except Exception as exc:  # noqa: BLE001
        _registrar("_revisar_alertas_whatsapp", exc)
        pass


def _proximo_horario_alertas() -> datetime.datetime:
    """Próximo datetime en que toca revisar, según los días/horarios que
    configuró el usuario (config_alertas.horario()). Mira hasta 8 días
    adelante -- con un solo día de la semana habilitado, el próximo puede
    caer casi una semana después, no mañana."""
    horario = config_alertas.horario()
    ahora = datetime.datetime.now()
    candidatos = []
    for dias in range(8):
        base = (ahora + datetime.timedelta(days=dias)).replace(second=0, microsecond=0)
        if base.weekday() not in horario["dias"]:
            continue
        for hora in horario["horas"]:
            hh, mm = hora.split(":")
            candidato = base.replace(hour=int(hh), minute=int(mm))
            if candidato > ahora:
                candidatos.append(candidato)
    return min(candidatos)


# Se activa cuando el usuario guarda un horario nuevo, para que el ciclo de
# abajo recalcule el próximo horario YA en vez de esperar a que se cumpla el
# horario viejo (con el que ya se había dormido) para recién ahí notar el
# cambio -- el mismo tipo de "guardé y no pasó nada hasta la próxima" que
# categoriza a los reinicios de servidor.py, evitado acá desde el vamos.
_horario_alertas_cambiado = threading.Event()


def _bucle_alertas_whatsapp():
    while True:
        espera_s = (_proximo_horario_alertas() - datetime.datetime.now()).total_seconds()
        recalcular = _horario_alertas_cambiado.wait(timeout=max(espera_s, 1))
        _horario_alertas_cambiado.clear()
        if recalcular:
            continue
        try:
            _revisar_alertas_whatsapp()
        except Exception as exc:  # noqa: BLE001
            _registrar("_bucle_alertas_whatsapp", exc)
            pass


def iniciar_alertas_programadas():
    """Arranca el ciclo de las horas fijas: las alertas y el resumen de las 8:00/20:00.

    NO se arranca al importar `app`: lo llama `servidor.py` después de tomar el candado de instancia única. Cada proceso
    que lo tuviera mandaría los mismos avisos por los canales reales."""
    threading.Thread(target=_bucle_alertas_whatsapp, daemon=True).start()


def iniciar_vigilante():
    """Arranca el hilo de Vigilat (las reglas de aviso, ver `vigilat_motor.py`). Viene APAGADO: no hace nada hasta que
    se lo enciende en ⚙ Configuración › 👁 Vigilat.

    NO se arranca al importar `app`: lo llama `servidor.py` DESPUÉS de tomar
    el candado de instancia única. Otros procesos importan `app` (precalentar.py, los diagnósticos, las pruebas) y con el
    vigilante encendido cada uno tendría el suyo mandando avisos por los canales reales: «consultar, enviar, registrar»
    no es atómico entre procesos y el mismo aviso saldría dos veces."""
    return vigilat_motor.iniciar_hilo(tambos.principal, lambda texto: _enviar_a_canales_activos(texto))


def iniciar_avisos_iot():
    """Arranca el hilo que avisa por los canales de alerta cuando un sensor del Monitoreo IoT se queda sin datos (y cuando
    vuelve). Ver `iot_avisos.py`. Igual que el vigilante, NO se arranca al importar `app`: lo llama `servidor.py` después de
    tomar el candado de instancia única, o cada proceso que importa `app` mandaría el mismo aviso."""
    return iot_avisos.iniciar_hilo(lambda texto: _enviar_a_canales_activos(texto))


def iniciar_envios_informes():
    """Arranca el hilo que manda los informes programados (ver `informes_envios.py`). Igual que el vigilante, NO se arranca al importar `app`: lo llama
    `servidor.py` después de tomar el candado de instancia única (si no, `precalentar.py` o las pruebas tendrían cada uno el suyo)."""
    return informes_envios.iniciar_hilo(_enviar_informe_a_canal, _ids_de_canales_disponibles)


def iniciar_copia_alertas():
    """Arranca el hilo que copia las alertas del sistema de alimentación (MixerOne) a una base local, cada pocas horas
    (ver `alertas_guardadas.py`: no se sabe si MixerOne guarda el historial para siempre).

    NO se arranca al importar `app`: lo llama `servidor.py` DESPUÉS de tomar el candado de instancia única, igual que
    el vigilante, para que `precalentar.py`, los diagnósticos y las pruebas no tengan cada uno el suyo."""
    return alertas_guardadas.iniciar_hilo()


CONVERSION_CACHE_TTL_S = 1800


def _refresh_sala_inc_async(tambo: str):
    key = _clave(tambo, "sala_inc")

    def calcular():
        _cache_set(key, db.run_query(
            sala_convencional.sql_sala_incidencias(), tambo=tambo, max_rows=500))

    _de_fondo(key, calcular)


# Las rutas, por tema. Van al final: usan lo que está definido arriba.
import rutas.administracion  # noqa: E402
import rutas.alimentacion  # noqa: E402
import rutas.animal  # noqa: E402
import rutas.avisos  # noqa: E402
import rutas.chequeo  # noqa: E402
import rutas.comparar  # noqa: E402
import rutas.dashboard  # noqa: E402
import rutas.despachos  # noqa: E402
import rutas.entregas  # noqa: E402
import rutas.ia  # noqa: E402
import rutas.informes  # noqa: E402
import rutas.iot  # noqa: E402
import rutas.operarios  # noqa: E402
import rutas.rentabilidad  # noqa: E402
import rutas.reproduccion  # noqa: E402
import rutas.rutina  # noqa: E402
import rutas.sala_en_vivo  # noqa: E402
import rutas.salud  # noqa: E402
import rutas.sensehub  # noqa: E402
import rutas.televisor  # noqa: E402
import rutas.vpn  # noqa: E402


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5310, debug=False)
