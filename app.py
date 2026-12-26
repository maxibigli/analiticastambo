# -*- coding: utf-8 -*-
"""Analítica DelPro — aplicación web para consultar la base DDM (SQL Server),
hacer preguntas en lenguaje natural y generar gráficas y reportes."""
import functools
import hashlib
import json
import logging
import logging.handlers
import math
import queue
import re
import shutil
import socket
import statistics
import subprocess
import threading
import time

from flask import (Flask, Response, abort, jsonify, make_response, redirect,
                   render_template, request, send_file, send_from_directory, session, url_for)
from markupsafe import escape

import csv
import datetime
import hmac
import io
import sqlite3
import zlib

import os
from urllib.parse import parse_qs, quote, urlsplit

import agente
import ai
import alertas_guardadas
import alimentacion
import entrega
import alimentacion_dia
import auth
import balance_leche
import bitacora
import caidas
import problemas
import cache_disco
import calificacion
import checklist
import cicla
import comparar
import composicion_leche
import compresion
import conciliacion
import cruce_sensehub
import conversion_historica
import config_alertas
import configuracion_tambo
import correo
import db
import cotizaciones_externas
import dashboard_config
import costos_recria
import costos_tambo
import despachos_delpro
import devolucion
import devolucion_config
import diagnostico_baja
import envio_red
import clima
import ficha_animal
import historial_animal
import flujos
import genetica
import herencia
import inseminacion
import reporte_repro
import reporte_repro_envio
import gestacion
import ia_analiticas
import ia_bcs
import ia_decision
import ia_peso
import ia_equipo
import ia_eventos
import ia_identificacion
import iot_analogicas
import iot_avisos
import iot_canales
import iot_conexion
import iot_ingreso
import iot_mapa
import iot_monitoreo
import iot_ordenes
import iot_origenes
import iot_pantalla
import iot_sensores
import iot_vumetros
import lavado_programa
import voz_comandos
import voz_sintesis
import voz_stt
import veredicto_baja
import vigilante_estado
import vigilat_acciones
import vigilat_config
import vigilat_estado
import vigilat_motor
import laserenisima
import mantenimiento
import merito
import partos_secados
import performance
import podal
import precios_alimentos
import preneces
import parametros
import proveedores
from proveedores import mixerone
import proyeccion
import pagina_web
import pantalla_firmware
import pantalla_tv
import rebano
import recria_delpro
import rentabilidad
import tasa_prenez
import reproduccion
import resumen
import salud_rcs_informe
import produccion
import rutina
import sala_convencional
import sala_panel
import salas
import salud
import sensehub
import simulador
import tablero
import tambos
import tambos_borrado
import unidades
import unidades_config
import ups_registro
import informes_catalogo
import informes_delpro
import informes_envios
import informes_excel
import informes_formula
import informes_guardados
import informes_lenguaje
import informes_motor
import informes_reglas
import informes_serie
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


# Rutas que no son de un tambo sino de la instalación (el gateway IoT, la UPS, las alertas, Vigilat, la pantalla táctil):
# piden poder ver el tambo por defecto. Una ruta nueva de este tipo tiene que caer en alguno de estos prefijos.
_DE_LA_INSTALACION = ("/api/iot/", "/api/ups/", "/api/lavado_automatico/", "/api/pantalla/", "/api/vigilat/",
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


# --- Usuarios (⚙ Configuración › 👥 Usuarios) --------------------------------
# Solo el administrador. Se aceptan únicamente cuerpos JSON: así un formulario armado en otra página no puede mandarlos.
# Un administrador con tambos propios solo ve y toca usuarios que no ven más que él, y no puede dar lo que no tiene:
# ni otro tambo, ni «todos», ni el nivel de superadministrador.

def _enlaces_de_tablets(base: str) -> list:
    """Dónde abre su pantalla el usuario de una tablet: la de la rueda y una por cada tambo de sala convencional."""
    todos, enlaces = _tambos_visibles(), []
    for rol, nombre in auth.NIVELES:
        if rol not in auth.ROLES_DE_TABLET:
            continue
        if any(t["sala"] == "rotativa" for t in todos):
            enlaces.append({"rol": rol, "nombre": nombre, "url": f"{base}/rotativa/{rol}"})
        enlaces += [{"rol": rol, "nombre": f"{nombre} · {t['nombre']}", "url": f"{base}/sala/{rol}?tambo={quote(t['id'])}"}
                    for t in todos if t["sala"] == "convencional"]
    return enlaces


def _puede_administrar(usuario: dict) -> bool:
    mios = auth.tambos_permitidos()
    if mios is None:
        return True
    suyos = usuario["tambos"]                      # None = todos
    return usuario["rol"] != auth.ROL_SUPERADMIN and suyos is not None and all(t in mios for t in suyos)


def _tambos_que_se_pueden_dar() -> list:
    """Para las casillas del panel: los propios, con los dados de baja (para que se vea quién los tiene)."""
    return [{"id": i, "nombre": tambos.nombre_de(i), "activo": tambos.activo(i)}
            for i in tambos.ids(incluir_bajas=True) if auth.puede_ver(i)]


def _usuarios_para_el_panel() -> dict:
    base = os.environ.get("LACTIA_URL_PUBLICA", "https://www.analiticastambo.com").rstrip("/")
    de_todos = auth.tambos_permitidos() is None
    return {"usuarios": [u for u in auth.listar() if _puede_administrar(u)], "yo": auth.usuario_actual(),
            "niveles": [{"id": i, "nombre": n} for i, n in auth.NIVELES if de_todos or i != auth.ROL_SUPERADMIN],
            "tambos": _tambos_que_se_pueden_dar(), "puede_dar_todos": de_todos,
            "min_contrasena": auth.MIN_CONTRASENA, "enlace_checklist": f"{base}/checklist/",
            "enlaces_tablets": _enlaces_de_tablets(base)}


def _fuera_de_mi_alcance(rol, tambos_pedidos) -> str | None:
    """Por qué un administrador con tambos propios no puede dar ese nivel o esos tambos; None si puede."""
    mios = auth.tambos_permitidos()
    if mios is None:
        return None
    if rol == auth.ROL_SUPERADMIN:
        return "Solo un superadministrador puede dar ese nivel."
    if tambos_pedidos is not auth.SIN_CAMBIO and not (
            isinstance(tambos_pedidos, list) and tambos_pedidos and all(t in mios for t in tambos_pedidos)):
        return "Elegí al menos un tambo, solo de los que tenés vos."
    return None


@app.get("/api/usuarios")
@auth.requiere_rol("admin")
def api_usuarios():
    return jsonify(_usuarios_para_el_panel())


@app.post("/api/usuarios")
@auth.requiere_rol("admin")
def api_usuarios_crear():
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    lista = datos.get("tambos")                    # None = todos
    motivo = _fuera_de_mi_alcance(datos.get("rol"), lista)
    if motivo:
        return jsonify({"error": motivo}), 403
    try:
        auth.crear(datos.get("usuario"), datos.get("password"), datos.get("rol"), lista)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    app.logger.warning("usuarios: %r creó el usuario %r (%s, tambos: %s)", auth.usuario_actual(), datos.get("usuario"),
                       datos.get("rol"), lista or "todos")
    return jsonify(_usuarios_para_el_panel())


@app.post("/api/usuarios/cambiar")
@auth.requiere_rol("admin")
def api_usuarios_cambiar():
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    usuario, rol, activo = datos.get("usuario"), datos.get("rol"), datos.get("activo")
    lista = datos["tambos"] if "tambos" in datos else auth.SIN_CAMBIO
    yo = usuario == auth.usuario_actual()
    if yo and (activo is False or rol not in (None, auth.rol_actual()) or lista is not auth.SIN_CAMBIO):
        return jsonify({"error": "No podés darte de baja, bajarte de nivel ni cambiarte los tambos: pedíselo a otro "
                                 "administrador."}), 400
    if auth.tambos_permitidos() is not None:
        antes = next((u for u in auth.listar() if u["usuario"] == usuario), None)
        if antes is None or not _puede_administrar(antes):
            return jsonify({"error": "No podés cambiar ese usuario."}), 403
        motivo = _fuera_de_mi_alcance(rol, lista)
        if motivo:
            return jsonify({"error": motivo}), 403
    try:
        auth.cambiar(usuario, rol=rol, password=datos.get("password"), activo=activo, tambos=lista)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if yo and session.permanent:
        session["sello"] = auth.sello_de(usuario)      # cambiar la contraseña propia no saca de esta pantalla
    app.logger.warning("usuarios: %r cambió a %r (%s)", auth.usuario_actual(), usuario,
                       ", ".join(sorted(k for k in ("rol", "password", "activo", "tambos") if datos.get(k) is not None)))
    return jsonify(_usuarios_para_el_panel())

# Registro unificado id → SQL, para que el caché sirva a las consultas
# predefinidas, las listas de tareas y la vista de ordeño.
_SQL: dict[str, str] = {cid: c["sql"] for cid, c in CONSULTAS.items()}
_SQL.update({f"tarea:{tid}": t["sql"] for tid, t in TAREAS.items()})
_SQL[tareas.ID_PODAL] = tareas.SQL_PODAL_RECIENTE      # no es una tarjeta: dice qué vacas con renguera ya tienen un tratamiento en DelPro
_SQL["ordeno"] = ORDENO_SQL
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
      (SELECT COUNT(DISTINCT ad.BasicAnimal) FROM AnimalDaily ad
         JOIN BasicAnimal b ON b.OID = ad.BasicAnimal
         WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1 AND ad.TotalYield > 0
           AND b.GCRecord IS NULL AND b.Number > 0
           AND ad.Date = {dia}) AS vacas_en_ordeno,
      (SELECT COUNT(*) FROM SessionMilkYield
         WHERE CAST(BeginTime AS date) = {dia}) AS ordenos_ultimo_dia,
      (SELECT COUNT(*) FROM BasicAnimal
         WHERE GCRecord IS NULL AND ExitDate IS NULL) AS animales_activos,
      (SELECT COUNT(*) FROM AnimalReproductionInfo r
         JOIN BasicAnimal b ON b.OID = r.Animal
         WHERE r.GCRecord IS NULL AND r.IsPregnant = 1
           AND b.GCRecord IS NULL AND b.ExitDate IS NULL) AS prenadas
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
            resultado = db.run_query(texto if texto is not None else _SQL[consulta_id], tambo=tambo)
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
_NO_AL_DISCO = ("ordeno", "sala_", "alim_", "tablero", "unidades", "laser", "ficha", "__ficha")


@functools.lru_cache(maxsize=1)
def _huella_del_codigo() -> str:
    """Cambia con cualquier `.py`: un dato calculado por la versión anterior puede tener otra forma."""
    raiz, h = os.path.dirname(os.path.abspath(__file__)), hashlib.sha256()
    for carpeta in (raiz, os.path.join(raiz, "salas")):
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
    return hashlib.sha256(f"{con.get('server')}|{con.get('database')}|{hecho_con}".encode()).hexdigest()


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


def _run_consulta(consulta_id: str, tambo: str, sql: str | None = None) -> dict:
    # Si hay dato (aunque esté vencido) se sirve al instante; si venció,
    # se refresca en segundo plano para la próxima vez. `sql`: ver _refresh_async.
    key = _clave(tambo, consulta_id)
    value, fresh = _cache_get(key, allow_stale=True)
    if value is not None:
        if not fresh:
            _refresh_async(tambo, consulta_id, sql)
        return value
    data = db.run_query(sql if sql is not None else _SQL[consulta_id], tambo=tambo)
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
        data = db.run_query(sql if sql is not None else _SQL[consulta_id], tambo=tambo, **opciones)
        _cache_set(key, data)
    return data


def _calcular_kpis(tambo: str) -> dict:
    # La segunda consulta solo corre si en los últimos 60 días no hay ningún día completo: una base atrasada.
    for consulta in (resumen.SQL_ULTIMO_DIA_COMPLETO, resumen.SQL_ULTIMO_DIA_COMPLETO_ATRASADO):
        ultimo = db.run_query(consulta, tambo=tambo)
        fecha = ultimo["rows"][0][0] if ultimo["rows"] else None
        if fecha:
            break
    kpis = db.run_query(sql_kpis(fecha), validate=False, tambo=tambo)
    fila = dict(zip(kpis["columns"], kpis["rows"][0])) if kpis["rows"] else {}
    fila["fecha_dato"] = fecha
    _cache_set(_clave(tambo, "__kpis__"), fila)
    return fila


def _refresh_kpis_async(tambo: str):
    """Recalcula los KPIs en segundo plano (una sola vez a la vez)."""
    key = _clave(tambo, "__kpis__")
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _calcular_kpis(tambo)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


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
    animales = db.run_query(resumen.SQL_ANIMALES, tambo=tambo)
    fila = dict(zip(animales["columns"], animales["rows"][0])) if animales["rows"] else {}
    ab = db.run_query(resumen.SQL_ALTAS_BAJAS_AYER, tambo=tambo)
    fila_ab = dict(zip(ab["columns"], ab["rows"][0])) if ab["rows"] else {}
    kpis, _ = _cache_get(_clave(tambo, "__kpis__"), allow_stale=True)
    fecha_dato = kpis.get("fecha_dato") if kpis else None
    dim_promedio = None
    if fecha_dato:
        r = db.run_query(resumen.sql_dim_promedio(str(fecha_dato)[:10]), tambo=tambo)
        if r["rows"] and r["rows"][0][0] is not None:
            dim_promedio = round(r["rows"][0][0])
    resultado = {**fila, "altas_ayer": fila_ab.get("altas") or 0, "bajas_ayer": fila_ab.get("bajas") or 0,
                 "dim_promedio": dim_promedio}
    _cache_set(_clave(tambo, "__resumen_animales__"), resultado)
    return resultado


def _refresh_resumen_animales_async(tambo: str):
    key = _clave(tambo, "__resumen_animales__")
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _calcular_resumen_animales(tambo)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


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
    todo = db.run_query(resumen.SQL_PRODUCCION_GRUPO_30D, tambo=tambo)
    idx = {c: i for i, c in enumerate(todo["columns"])}
    columnas = ["fecha", "grupo", "promedio_kg"]
    filas = [[r[idx["fecha"]], r[idx["grupo"]], r[idx["promedio_kg"]]]
             for r in todo["rows"] if r[idx["grupo"]] in grupos_set]
    general = db.run_query(resumen.SQL_PRODUCCION_PROMEDIO_GENERAL, tambo=tambo)
    resultado = {"grupos": grupos, "nombres": _nombres_grupos(tambo),
                 "detalle": {"columns": columnas, "rows": filas}, "general": general}
    _cache_set(_clave(tambo, "__resumen_grupo__"), resultado)
    return resultado


def _refresh_resumen_grupo_async(tambo: str):
    key = _clave(tambo, "__resumen_grupo__")
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _calcular_resumen_grupo(tambo)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


def _refresh_rutina_async(tambo: str, fecha: str):
    """Recalcula la rutina de ordeño de un día en segundo plano (consulta
    parametrizada por fecha, no vive en el registro fijo _SQL). La consulta
    depende del tipo de sala del tambo — ver `salas/`."""
    key = _clave(tambo, f"rutina:{fecha}")
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _cache_set(key, db.run_query(salas.de(tambo).sql_rutina(fecha), tambo=tambo,
                                          max_rows=rutina.MAX_FILAS_DIA))
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


def _refresh_sin_id_async(tambo: str, fecha: str):
    """Ordeños sin NINGUNA lectura de collar ese día (`rutina.sql_sin_id`) --
    consulta aparte de la principal (`sql_rutina`), mismo patrón de caché
    async. Solo aplica a la rotativa: es donde se confirmó y midió el
    síntoma (ver `salas/rotativa.py::analizar_dia`); la convencional tiene su
    propia causa sin confirmar para el mismo % de identificación faltante y
    no se toca acá."""
    key = _clave(tambo, f"sin_id:{fecha}")
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _cache_set(key, db.run_query(rutina.sql_sin_id(fecha), tambo=tambo,
                                          max_rows=rutina.MAX_FILAS_DIA))
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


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
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _calcular_identificacion(tambo, desde, hasta)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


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
                            tambo_de_ingreso=session.pop("tambo_de_ingreso", ""), v=_version_estaticos())


@app.get(pagina_web.RUTA)
def guion_de_la_pagina():
    """El guion de la página principal: las partes de static/js/pagina, unidas (ver `pagina_web.py`)."""
    return Response(pagina_web.guion(), mimetype="text/javascript")


@app.get("/api/tambos")
def api_tambos():
    """Los tambos que ve esta sesión (los dados de baja no figuran)."""
    lista = _tambos_visibles()
    for t in lista:
        try:
            t["puestos"] = salas.de(t["id"]).cantidad_puestos(t["id"])
        except Exception as exc:  # noqa: BLE001
            _registrar("api_tambos", exc)
            t["puestos"] = None
        _cfg = configuracion_tambo.config_de(t["id"])
        t["personas"] = _cfg.get("personas")
        t["arreo_min"] = _cfg.get("arreo_min")
        # Ordeños/día del tambo: lo usa Rendimiento Sala para descartar de sus
        # promedios los días INCOMPLETOS (ver `_dias_completos`).
        t["ordenos_dia"] = _cfg.get("ordenos_dia")
        # "Vacas en ordeñe" para indicadores de dotación (vacas por puesto,
        # vacas por persona) -- se lee del caché de KPIs del dashboard; si todavía
        # no está tibio (recién arrancó el proceso) queda None y el frontend no
        # muestra el indicador. Solo se recalculan, en segundo plano, los que ya
        # estaban y vencieron: esta lista la pide cualquier pantalla al abrir y no
        # tiene que salir a consultar los tambos que nadie miró.
        kpis, fresco = _cache_get(_clave(t["id"], "__kpis__"), allow_stale=True)
        if kpis is not None and not fresco:
            _refresh_kpis_async(t["id"])
        t["vacas_en_ordeno"] = (kpis or {}).get("vacas_en_ordeno")
    return jsonify({"tambos": lista, "default": _tambo_por_defecto() or ""})


# --- Agregar, dar de baja y reactivar tambos (⚙ Configuración › 🐄 Tambos) ---------------------------------------------
# Agregar (y cambiar rebaños) es del superadministrador: decide qué datos se leen. Dar de baja y reactivar, de quien ve
# el tambo. La baja no borra nada; «borrar» (solo superadministrador) es otra cosa: ver `tambos_borrado.py`.

def _estado_tambos() -> dict:
    lista = []
    mios = [i for i in tambos.ids() if auth.puede_ver(i)]
    superadmin = auth.es_superadmin()
    usuarios = auth.listar() if superadmin else []
    for i in tambos.ids(incluir_bajas=True):
        if not auth.puede_ver(i):
            continue
        conexion = tambos.conexion(i)
        sin_conexion = not (conexion.get("server") and conexion.get("database"))
        lista.append({"id": i, "nombre": tambos.nombre_de(i), "activo": tambos.activo(i),
                      "por_defecto": i == tambos.DEFAULT_TAMBO, "agregado": i not in tambos.TAMBOS,
                      # la misma regla que hace cumplir /api/tambos/baja
                      "puede_baja": tambos.activo(i) and i != tambos.DEFAULT_TAMBO and mios != [i],
                      "rebanos": tambos.rebanos_de(i), "sala": tambos.tipo_sala(i), "sin_conexion": sin_conexion,
                      # las mismas reglas que hacen cumplir /api/tambos/principal y /api/tambos/borrar
                      "puede_principal": superadmin and tambos.activo(i) and i != tambos.DEFAULT_TAMBO and not sin_conexion,
                      "puede_borrar": superadmin and i != tambos.DEFAULT_TAMBO,
                      "usuarios": sum(1 for u in usuarios if i in (u["tambos"] or []))})
    return {"tambos": lista, "puede_agregar": superadmin}


def _tambo_a_administrar():
    """`(cuerpo, id, None)` del pedido JSON de baja, reactivación o rebaños, o `(None, None, error)`."""
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    tambo = datos.get("tambo")
    if not (isinstance(tambo, str) and tambos.existe(tambo) and auth.puede_ver(tambo)):
        return None, None, (jsonify({"error": "No tenés acceso a ese tambo."}), 403)
    return datos, tambo, None


@app.get("/api/tambos/administrar")
@auth.requiere_rol("admin")
def api_tambos_administrar():
    return jsonify(_estado_tambos())


@app.post("/api/tambos/agregar")
@auth.requiere_rol("admin")
def api_tambos_agregar():
    if not auth.es_superadmin():
        return jsonify({"error": "Agregar tambos es del superadministrador: la conexión decide qué datos se ven."}), 403
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    conexion = {c: datos.get(c) for c in ("ip", "puerto", "usuario", "contrasena", "base_datos", "sala")}
    conexion = {c: v for c, v in conexion.items() if str(v or "").strip()}
    if "ip" not in conexion or "base_datos" not in conexion:
        return jsonify({"error": "Indicá el servidor y la base de datos del tambo."}), 400
    conexion.setdefault("sala", "rotativa")
    conexion["sistema_alimentacion"] = "delpro"    # sin mixer hasta que lo elijan: la cuenta del servidor es de otro tambo
    try:
        configuracion_tambo.limpiar("", conexion)          # primero se valida, para no dejar un tambo a medio crear
        nuevo = tambos.agregar(datos.get("nombre"), datos.get("rebanos"), auth.usuario_actual())
        configuracion_tambo.guardar(nuevo, conexion)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(nuevo)
    app.logger.warning("tambos: %r agregó %r", auth.usuario_actual(), nuevo)
    return jsonify({**_estado_tambos(), "nuevo": nuevo})


@app.post("/api/tambos/rebanos")
@auth.requiere_rol("admin")
def api_tambos_rebanos():
    if not auth.es_superadmin():
        return jsonify({"error": "Los rebaños deciden qué datos se ven: los cambia el superadministrador."}), 403
    datos, tambo, error = _tambo_a_administrar()
    if error:
        return error
    try:
        tambos.cambiar_rebanos(tambo, datos.get("rebanos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(tambo)
    app.logger.warning("tambos: %r cambió los rebaños de %r", auth.usuario_actual(), tambo)
    return jsonify(_estado_tambos())


@app.post("/api/tambos/baja")
@auth.requiere_rol("admin")
def api_tambos_baja():
    _, tambo, error = _tambo_a_administrar()
    if error:
        return error
    if [i for i in tambos.ids() if auth.puede_ver(i)] == [tambo] and tambo != tambos.DEFAULT_TAMBO:
        return jsonify({"error": "Es tu único tambo: lo tiene que dar de baja otro administrador."}), 400
    try:
        tambos.dar_de_baja(tambo, auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(tambo)
    app.logger.warning("tambos: %r dio de baja %r", auth.usuario_actual(), tambo)
    return jsonify(_estado_tambos())


@app.post("/api/tambos/principal")
@auth.requiere_rol("admin")
def api_tambos_principal():
    if not auth.es_superadmin():
        return jsonify({"error": "El tambo principal lo cambia el superadministrador."}), 403
    _, tambo, error = _tambo_a_administrar()
    if error:
        return error
    anterior = tambos.principal()
    try:
        tambos.hacer_principal(tambo)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(anterior)
    _olvidar_datos_de(tambo)
    app.logger.warning("tambos: %r hizo principal a %r (antes %r)", auth.usuario_actual(), tambo, anterior)
    return jsonify(_estado_tambos())


@app.post("/api/tambos/borrar")
@auth.requiere_rol("admin")
def api_tambos_borrar():
    if not auth.es_superadmin():
        return jsonify({"error": "Borrar un tambo es del superadministrador."}), 403
    datos, tambo, error = _tambo_a_administrar()
    if error:
        return error
    try:
        nombre = tambos_borrado.borrar(tambo, datos.get("nombre"), auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(tambo)
    app.logger.warning("tambos: %r borró %r", auth.usuario_actual(), tambo)
    return jsonify({**_estado_tambos(), "borrado": nombre})


@app.post("/api/tambos/reactivar")
@auth.requiere_rol("admin")
def api_tambos_reactivar():
    _, tambo, error = _tambo_a_administrar()
    if error:
        return error
    try:
        tambos.reactivar(tambo)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(tambo)
    app.logger.warning("tambos: %r reactivó %r", auth.usuario_actual(), tambo)
    return jsonify(_estado_tambos())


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


RENT_CACHE_TTL_S = 6 * 3600
MERITO_CACHE_TTL_S = 6 * 3600
_costo_mixer_lock = threading.Lock()
_merito_lock = threading.Lock()


def _merito_ctx(tambo: str, herd=None):
    """Contexto del rodeo para el índice de mérito, cacheado.

    El índice es RELATIVO al rodeo, así que para puntuar un animal hay que
    conocer la distribución de los 5.578. Se calcula una vez cada 6 horas y
    sirve para todas las fichas: hacerlo por ficha sería traer el rodeo entero
    en cada búsqueda de RP. Pasado ese plazo se vuelve a calcular: lo vencido
    no se muestra (la solapa dice «Calculando…» y se completa sola).

    Devuelve None si la consulta se truncó: con el rodeo incompleto los
    percentiles saldrían mal y un índice mal calibrado es peor que ninguno.
    """
    clave = _clave(tambo, "__merito_ctx__")
    data, _ = _cache_get(clave, ttl=MERITO_CACHE_TTL_S)
    if data is None:
        # De a uno: es todo el rodeo, y quien abra el índice de otra vaca mientras tanto espera esta misma cuenta.
        with _merito_lock:
            data, _ = _cache_get(clave, ttl=MERITO_CACHE_TTL_S)
            if data is None:
                partes = {nombre: db.run_query(sql, tambo=tambo, max_rows=500000)      # un renglón por evento
                          for nombre, sql in merito.consultas_vida(herd).items()}
                prod = db.run_query(merito.sql_produccion(herd), tambo=tambo, max_rows=20000)
                if prod.get("truncated") or any(p.get("truncated") for p in partes.values()):
                    return None
                data = {"vida": merito.armar_vida(partes), "prod": merito.armar_produccion(prod)}
                _cache_set(clave, data)
    return merito.preparar(data["vida"], data["prod"])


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


def _costo_mixer(tambo: str, desde, hasta):
    """({(lote, fecha): $}, precio_litro, resumen_precios), cacheado.

    Se cachea aparte de las pantallas de alimentación porque la ficha de un
    animal se abre de a una y no puede pagar el costo de bajar cuatro meses de
    consumos del mixer cada vez. La clave incluye el rango: dos fichas seguidas
    del mismo tambo comparten el trabajo.
    """
    clave = _clave(tambo, f"__costo_mixer__{desde}_{hasta}")
    data, _ = _cache_get(clave, allow_stale=True, ttl=RENT_CACHE_TTL_S)
    if data is None:
        # De a uno: si se abre la rentabilidad de varias vacas mientras la primera baja los consumos, las demás la esperan.
        with _costo_mixer_lock:
            data, _ = _cache_get(clave, allow_stale=True, ttl=RENT_CACHE_TTL_S)
            if data is None:
                consumos = proveedores.de(tambo).consumos(desde, hasta)
                pr = _precios_para_costear(tambo)
                costo, diag = {}, {}
                if pr.get("precios"):
                    costo, diag = alimentacion.costo_por_lote_dia(consumos, pr["precios"])
                data = {
                    "costo": {f"{l}|{f.isoformat()}": v for (l, f), v in costo.items()},
                    "precio_litro": pr.get("precio_litro"),
                    "precios": precios_alimentos.resumen(datos=pr, estimados_en_uso=diag.get("ingredientes_estimados")),
                }
                _cache_set(clave, data)
    salida = {}
    for k, v in (data.get("costo") or {}).items():
        lote, fecha = k.rsplit("|", 1)
        salida[(lote, datetime.date.fromisoformat(fecha))] = v
    return salida, data.get("precio_litro"), data.get("precios") or {}


def _rentabilidad_animal(tambo: str, rp: int, herd=None, info: dict = None) -> dict:
    """Rentabilidad de un animal para la ficha. Ver `rentabilidad.py`."""
    hoy = datetime.date.today()
    # El costo de alimentación no existe antes de que arrancara el mixer: pedir
    # más atrás devolvería semanas de ingreso sin costo, o sea margen inventado.
    desde = max(datetime.date.fromisoformat(conversion_historica.INICIO_ALIMENTACION),
                hoy - datetime.timedelta(days=rentabilidad.RANGO_MAX_DIAS))
    # Se corta en el último día COMPLETO de AnimalDaily, igual que las pantallas
    # de alimentación: los dos sistemas no van al día parejo.
    try:
        d_dias = db.run_query(conciliacion.sql_dias_animaldaily(herd),
                              tambo=tambo, max_rows=60)
        ultimo = conciliacion.ultimo_dia_completo(d_dias)
        hasta = (datetime.date.fromisoformat(ultimo["fecha"]) if ultimo["fecha"] else hoy)
    except Exception as exc:  # noqa: BLE001
        _registrar("_rentabilidad_animal", exc)
        hasta = hoy

    dias = db.run_query(rentabilidad.sql_dias(rp, desde, hasta, herd),
                        tambo=tambo, max_rows=500)
    grupos = sorted({int(f[dias["columns"].index("grupo_oid")])
                     for f in dias["rows"]
                     if f[dias["columns"].index("grupo_oid")] is not None})
    vacas = ({"columns": ["grupo_oid", "fecha", "vacas"], "rows": []} if not grupos
             else db.run_query(rentabilidad.sql_vacas_grupo_dia(desde, hasta, grupos, herd),
                                tambo=tambo, max_rows=20000))
    costo, precio_litro, res_precios = _costo_mixer(tambo, desde, hasta)
    salida = rentabilidad.armar(dias, vacas, costo,
                                 conciliacion.lote_de_grupo(tambo),
                                 precio_litro, info=info)
    salida.update({"desde": desde.isoformat(), "hasta": hasta.isoformat(),
                   "precios": res_precios})
    return salida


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


_calentando_tablero = set()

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


def _calentar_tablero(tambo: str, faltan: set):
    """Calcula en segundo plano lo que le falta o se le venció al Tablero (ver `_poner_al_dia`), de a un
    pedido por tambo.

    Sin esto el tablero solo LEE cachés: si nadie abría cada pantalla, las
    tarjetas se quedaban en «calculando» para siempre (o con el número de la
    primera vez) y el reintento del frontend giraba en falso.
    """
    with _cache_lock:
        if tambo in _calentando_tablero:
            return
        _calentando_tablero.add(tambo)

    def worker():
        try:
            _poner_al_dia(tambo, faltan)
        finally:
            with _cache_lock:
                _calentando_tablero.discard(tambo)

    threading.Thread(target=worker, daemon=True).start()


def _entregas_para_solidos(tambo: str) -> tuple:
    """Las entregas de la usina para la grasa, la proteína y la lactosa de la conversión: (entregas, por qué no hay).

    Cada tambo recibe SOLO las suyas (ver `laserenisima.conexion`). Que no conteste nunca rompe la conversión: se sigue
    con las otras fuentes y se dice por qué."""
    cx, motivo = _conexion_laser(tambo)
    if cx is None:
        return [], motivo
    try:
        return _entregas_laser(tambo, cx).get("entregas") or [], None
    except Exception as exc:  # noqa: BLE001
        return [], f"No se pudo consultar La Serenísima: {exc}"


def _composicion_del_tambo(tambo: str, data: dict) -> dict:
    """De dónde salen la grasa, la proteína y la lactosa de lo guardado en `data` (ver `composicion_leche`). Se arma al
    LEER, no se guarda: un cambio en ⚙ Configuración se ve sin volver a calcular."""
    def fecha(clave):
        try:
            return datetime.date.fromisoformat(str(data.get(clave))[:10])
        except ValueError:
            return None

    usina = data.get("usina") or {}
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
                         "(⚙ Configuración › Entradas/Salidas)."}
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
                                 "mano): se cargan en ⚙ Configuración › Alimentación.")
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
                            "⚙ Configuración." if vacas_dia_prom is not None else sin_sesiones)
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
        if cx is None:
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


@app.get("/api/tablero")
@auth.requiere_rol("admin")
def api_tablero():
    """Tablero de Diagnóstico: los indicadores del tambo con su semáforo."""
    tambo = _tambo_del_request()
    try:
        valores = _valores_tablero(tambo)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    # Cada valor que se pudo leer queda guardado con su fecha y hora: es lo que
    # permite que el tablero siga sirviendo cuando el servidor no está.
    try:
        tablero.guardar_lecturas(tambo, valores)
    except Exception as exc:  # noqa: BLE001
        _registrar("api_tablero", exc)
        pass            # no poder guardar el histórico no puede romper la respuesta

    caida = _base_responde(tambo)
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
            _registrar("api_tablero", exc)
            pass

    return jsonify(tablero.armar(valores, config,
                                  lecturas=tablero.lecturas_de(tambo),
                                  base_caida=caida, sala=tambos.tipo_sala(tambo)))


@app.get("/api/tablero/config")
@auth.requiere_rol("admin")
def api_tablero_config():
    tambo = _tambo_del_request()
    return jsonify({"config": tablero.config_de(tambo),
                    "catalogo": tablero.catalogo(tambos.tipo_sala(tambo))})


@app.post("/api/tablero/config")
@auth.requiere_rol("admin")
def api_tablero_guardar():
    tambo = _tambo_del_request()
    datos = request.json or {}
    try:
        if datos.get("restablecer"):
            cfg = tablero.restablecer(tambo, datos.get("clave"))
        else:
            cfg = tablero.guardar(tambo, datos.get("umbrales") or {})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"config": cfg, "catalogo": tablero.catalogo(tambos.tipo_sala(tambo))})


@app.post("/api/tablero/config/probar_resumen")
@auth.requiere_rol("admin")
def api_tablero_probar_resumen():
    """Manda el resumen del Tablero (los indicadores tildados en "📲 Resumen")
    ya mismo, por los canales activos — sin esperar al horario configurado
    (⚙ Configuración › 🔔 Alertas). Mismo criterio que /api/alertas/probar."""
    tambo = _tambo_del_request()
    valores = _valores_tablero(tambo)
    armado = tablero.armar(valores, tablero.config_de(tambo), lecturas=tablero.lecturas_de(tambo),
                           sala=tambos.tipo_sala(tambo))
    texto = tablero.texto_resumen(armado, nombre_tambo=tambos.nombre_de(tambo))
    if not texto:
        return jsonify({"error": "No tildaste ningún indicador en la columna \"📲 Resumen\"."}), 400
    html = tablero.html_resumen(armado, nombre_tambo=tambos.nombre_de(tambo))
    try:
        _enviar_resumen_a_canales_activos(texto, html)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True})


def _estado_archivos(tambo: str) -> dict:
    """Qué archivos Excel se están usando de verdad, y en qué estado.

    Va junto con la configuración porque es la única forma de que el tambo vea
    si la ruta que escribió sirvió: una ruta con un error de tipeo cae en
    silencio a los archivos por defecto (ver `configuracion_tambo._resolver`), y
    sin mostrarlo uno cree que está leyendo la carpeta nueva. También trae los
    avisos de datos ESTIMADOS/SIMULADOS: son la advertencia de que hay números
    inventados en juego.
    """
    salida = {"archivos": configuracion_tambo.estado_rutas(tambo)}
    try:
        salida["genetica"] = genetica.resumen(configuracion_tambo.rutas_toros(tambo))
    except Exception as exc:  # noqa: BLE001
        salida["genetica"] = {"error": str(exc)}
    try:
        salida["precios"] = precios_alimentos.resumen(
            configuracion_tambo.ruta_precios(tambo), datos=_precios_del_tambo(tambo))
    except Exception as exc:  # noqa: BLE001
        salida["precios"] = {"error": str(exc)}
    return salida


_CONTRASENAS_DE_CONFIGURACION = ("contrasena", "nvr_contrasena", "mixerone_contrasena", "laser_contrasena")

# Lo que decide DE DÓNDE salen los datos de un tambo (la base, las cuentas de los proveedores, los archivos). Cambiarlo es
# poder ver los de otro: solo el superadministrador.
_CAMPOS_DE_ORIGEN_DE_DATOS = ("ip", "puerto", "usuario", "contrasena", "base_datos", "caudalimetro", "usina_lactea",
                              "sistema_alimentacion", "mixerone_usuario", "mixerone_contrasena", "mixerone_cliente",
                              "laser_usuario", "laser_contrasena", "laser_tambo", "sensehub_ip", "ruta_toros",
                              "ruta_precios")


def _sacar_campos_de_origen(tambo: str, datos: dict, cfg: dict) -> bool:
    """Saca de `datos` los campos de origen que vienen sin cambios; False si alguno cambia. Una contraseña nueva es
    siempre un cambio (compararla serviría para adivinar la guardada)."""
    for campo in _CAMPOS_DE_ORIGEN_DE_DATOS:
        if campo not in datos:
            continue
        nuevo = str(datos.pop(campo) or "").strip()
        if campo in _CONTRASENAS_DE_CONFIGURACION:
            if nuevo:
                return False
            continue
        actuales = {str(cfg.get(campo) or "")}
        if campo == "usina_lactea":                    # la pantalla muestra la que rige, que puede no estar guardada
            actuales.add("la_serenisima" if laserenisima.elegida(tambo, cfg) else "sin_datos")
        if nuevo not in actuales:
            return False
    return True


def _campos_bloqueados() -> list:
    return [] if auth.es_superadmin() else list(_CAMPOS_DE_ORIGEN_DE_DATOS)


def _config_para_el_navegador(tambo: str, cfg: dict) -> dict:
    """La configuración como viaja a la pantalla: SIN contraseñas (solo si hay una guardada, para no reexponerlas en cada
    carga; se pisan escribiendo una nueva) y con lo que la pantalla necesita para explicarse."""
    for campo in _CONTRASENAS_DE_CONFIGURACION:
        cfg[f"{campo}_configurada"] = bool(cfg.pop(campo, None))
    cfg["tambo"] = tambo
    cfg["sala_efectiva"] = tambos.tipo_sala(tambo)
    cfg["sistema_alimentacion_por_defecto"] = proveedores.POR_TAMBO.get(tambo, proveedores.POR_DEFECTO)
    cuenta = mixerone.resumen_de_la_cuenta(tambo)
    cfg["mixerone_cuenta"], cfg["mixerone_cliente_variable"] = cuenta["cuenta"], cuenta["cliente_variable"]
    # Lo que rige hoy (lo elegido o, si no se eligió, lo confirmado para este tambo), para el selector.
    cfg["precios_mixerone_en_uso"] = "usd_tn" if mixerone.usa_precios_en_usd_tn(tambo) else "no"
    # La Serenísima: lo que rige hoy (La Ponderosa viene conectada sin haberlo elegido) y con qué cuenta entra.
    cfg["laser_tambo_conocido"] = laserenisima.TAMBOS_CONOCIDOS.get(tambo)
    cfg["laser_cuenta"] = ("tambo" if cfg.get("laser_usuario") or cfg["laser_contrasena_configurada"] else
                           "entorno" if laserenisima.cuenta_del_entorno()[0] else None)
    cfg["usina_lactea"] = "la_serenisima" if laserenisima.elegida(tambo, cfg) else "sin_datos"
    return cfg


@app.get("/api/configuracion")
@auth.requiere_rol("admin")
def api_configuracion():
    """Config editable del tambo (conexión, hardware, proveedores) + los
    catálogos de opciones para los selectores. Las contraseñas NUNCA se
    devuelven (ver `_config_para_el_navegador`)."""
    tambo = _tambo_del_request()
    return jsonify({"config": _config_para_el_navegador(tambo, configuracion_tambo.config_de(tambo)),
                    "catalogos": CATALOGOS_CONFIGURACION, "campos_bloqueados": _campos_bloqueados(),
                    "agregado": tambo not in tambos.TAMBOS, **_estado_archivos(tambo)})


@app.get("/api/configuracion/mixerone/establecimientos")
@auth.requiere_rol("admin")
def api_configuracion_mixerone_establecimientos():
    """Los establecimientos de la cuenta de MixerOne del tambo, para elegir el suyo en ⚙ Configuración. Usa lo GUARDADO: si
    se cambió el usuario o la contraseña hay que guardar antes. Solo ingresa y lee la lista: no pide datos de nadie."""
    tambo = _tambo_del_request()
    if not auth.es_superadmin():
        return jsonify({"error": "La cuenta del mixer la carga el superadministrador."}), 403
    try:
        return jsonify({"establecimientos": mixerone.establecimientos(tambo)})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502


@app.get("/api/configuracion/bases")
@auth.requiere_rol("admin")
def api_configuracion_bases():
    """Bases del servidor a las que el usuario del tambo puede entrar, para el
    selector "Base de datos" de ⚙ Configuración. Usa la conexión GUARDADA: si se
    cambió la IP o el usuario hay que guardar antes de pedir la lista."""
    tambo = _tambo_del_request()
    if not auth.es_superadmin():
        return jsonify({"error": "La base de cada tambo la elige el superadministrador."}), 403
    try:
        return jsonify({"bases": db.listar_bases(tambo),
                        "actual": tambos.conexion(tambo).get("database")})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo leer la lista de bases: {exc}"}), 502


def _olvidar_datos_de(tambo: str):
    """Tira lo que se calculó antes de un cambio de configuración de este tambo. Se llama al
    guardar la configuración: si cambió la base, el caché (30-60 min de vida) y los
    hechos "esta base tiene tal tabla" seguirían describiendo la otra; si cambió el precio de
    la leche, los costos cacheados seguirían valuados con el viejo; si cambió el mixer (sistema,
    cuenta o establecimiento), lo de alimentación sería de otro lado. También se olvidan los
    fallos: lo recién corregido se prueba ya, sin esperar los diez minutos."""
    prefijo = tambo + ":"
    with _cache_lock:
        for k in [k for k in _cache if k.startswith(prefijo)]:
            _cache.pop(k, None)
        for k in [k for k in _errores_tabla if k.startswith(prefijo)]:
            _errores_tabla.pop(k, None)
        for k in [k for k in _fallos if k.startswith(prefijo)]:
            _fallos.pop(k, None)
            _motivos.pop(k, None)
    with _tiene_bcs_lock:
        _tiene_bcs.pop(tambo, None)


@app.post("/api/configuracion")
@auth.requiere_rol("admin")
def api_guardar_configuracion():
    tambo = _tambo_del_request()
    datos = dict(request.json or {})
    base_anterior = tambos.conexion(tambo).get("database")
    cfg_anterior = configuracion_tambo.config_de(tambo)
    # Lo que, si cambia, deja viejo lo ya calculado: el precio de la leche y el dólar (Alimentación y Rentabilidad
    # cachean 6 horas el costo con eso adentro) y de qué mixer son los datos de alimentación.
    sensibles = ("precio_leche", "tipo_cambio", "sistema_alimentacion",
                 "mixerone_usuario", "mixerone_contrasena", "mixerone_cliente", "precios_mixerone")
    antes = [cfg_anterior.get(c) for c in sensibles]
    usina_antes = _conexion_laser(tambo)             # con qué se consultaba La Serenísima (o por qué no se podía)
    # Campo de UI, no de configuracion_tambo.guardar(): si el usuario no tocó
    # el campo contraseña (lo dejó en blanco a propósito, ver el frontend),
    # no hay que pisar la que ya estaba guardada con un vacío.
    for campo in _CONTRASENAS_DE_CONFIGURACION:
        if not datos.get(campo):
            datos.pop(campo, None)
    if not auth.es_superadmin() and not _sacar_campos_de_origen(tambo, datos, cfg_anterior):
        return jsonify({"error": "La conexión y las cuentas de un tambo deciden qué datos se ven: las cambia el "
                                 "superadministrador."}), 403
    # Borrar el usuario de MixerOne o de La Serenísima es volver a la cuenta del servidor: la contraseña guardada se va
    # con él (suelta, dejaría al tambo sin ninguna de las dos cuentas).
    for usuario, contrasena in (("mixerone_usuario", "mixerone_contrasena"), ("laser_usuario", "laser_contrasena")):
        if usuario in datos and not str(datos[usuario] or "").strip() and contrasena not in datos:
            datos[contrasena] = None
    try:
        cfg = configuracion_tambo.guardar(tambo, datos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if (tambos.conexion(tambo).get("database") != base_anterior or [cfg.get(c) for c in sensibles] != antes
            or _conexion_laser(tambo) != usina_antes):
        _olvidar_datos_de(tambo)
    return jsonify({"config": _config_para_el_navegador(tambo, cfg), "catalogos": CATALOGOS_CONFIGURACION,
                    "campos_bloqueados": _campos_bloqueados(), "agregado": tambo not in tambos.TAMBOS,
                    **_estado_archivos(tambo)})


# --- La tablet de la rotativa (05/12/2026; una sola pantalla desde el 06/12) ----------------------------------------------
# Para una tablet o una pantalla táctil: la rueda de la rotativa con las vacas para revisar al lado y, tocando una vaca, su
# ficha (el historial, el mismo de la web). Tiene su nivel de usuario («revision») y la web la ofrece al lado del selector de
# tambo. Los datos salen de /api/ordeno, como la rotativa de la web. Antes eran tres pantallas (palco, revisión y puesto):
# las direcciones de esas dos primeras llevan a esta.
_PANTALLAS_ROTATIVA = {"revision": ("Rotativa del tambo", "Rotativa")}          # (título, nombre corto del ícono)


@app.get("/rotativa/revision")
def rotativa_revision():
    tambo = _tambo_del_request()
    # Cada sala tiene su pantalla: la de una convencional es la espina (`sala_revision`).
    if tambos.tipo_sala(tambo) != "rotativa":
        return redirect(url_for("sala_revision", tambo=tambo))
    es_tablet = session.get("rol") in auth.ROLES_DE_TABLET
    return render_template(
        "rotativa_tablet.html", pantalla="revision", titulo=_PANTALLAS_ROTATIVA["revision"][0], v=_version_estaticos(),
        tambos_rotativa=[{"id": t["id"], "nombre": t["nombre"]} for t in _tambos_visibles() if t["sala"] == "rotativa"],
        nombre_tambo=tambos.nombre_de(tambo),
        # `salir`: la tablet cierra su sesión; el que entró con su usuario de la web vuelve a LactIA. La simulación es para
        # probarla desde la web sin ordeño en curso.
        config={"pantalla": "revision", "tambo": tambo, "puestos": 80, "salir": es_tablet,
                "simulacion": request.args.get("sim") == "1" and not es_tablet})


@app.get("/rotativa/palco")
@app.get("/rotativa/puesto")
def rotativa_antigua():
    """Las pantallas de antes del 06/12/2026 (palco y puesto): ahora es una sola. Solo se pasa el tambo y la simulación."""
    parametros = {k: valor for k, valor in request.args.items() if k in ("tambo", "sim")}
    return redirect(url_for("rotativa_revision", **parametros))


@app.get("/rotativa/<pantalla>/manifest.webmanifest")
def rotativa_manifest(pantalla):
    """Para instalar cada pantalla en su tablet como una app (ver `checklist_manifest`)."""
    if pantalla not in _PANTALLAS_ROTATIVA:
        return jsonify({"error": "No existe esa pantalla."}), 404
    return _manifest_de_tablet(_PANTALLAS_ROTATIVA[pantalla], f"/rotativa/{pantalla}", f"/rotativa/{pantalla}")


def _manifest_de_tablet(nombres: tuple, inicio: str, alcance: str):
    titulo, corto = nombres
    return jsonify({
        "name": titulo, "short_name": corto, "start_url": inicio, "scope": alcance,
        "display": "standalone", "background_color": "#0b1016", "theme_color": "#0b1016",
        "icons": [{"src": "/static/img/logo.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}],
    })


# --- La tablet de la sala convencional (08/12/2026) -----------------------------------------------------------------------
# Lo mismo que la de la rotativa, para una sala convencional: la espina puesto por puesto, cómo va el ordeño y la rutina, lo
# que hay que atender y, tocando una vaca, su ficha. El mismo nivel de usuario («revision»). Los datos salen de /api/sala y
# /api/sala/panel y el dibujo es el de «Sala en vivo» de la web (static/js/sala_dibujo.js).
_PANTALLAS_SALA = {"revision": ("Sala del tambo", "Sala")}                      # (título, nombre corto del ícono)


@app.get("/sala/revision")
def sala_revision():
    tambo = _tambo_del_request()
    if tambos.tipo_sala(tambo) == "rotativa":
        return redirect(url_for("rotativa_revision", tambo=tambo))
    es_tablet = session.get("rol") in auth.ROLES_DE_TABLET
    return render_template(
        "sala_tablet.html", pantalla="revision", titulo=_PANTALLAS_SALA["revision"][0], v=_version_estaticos(),
        tambos_sala=[{"id": t["id"], "nombre": t["nombre"]} for t in _tambos_visibles() if t["sala"] == "convencional"],
        nombre_tambo=tambos.nombre_de(tambo),
        # La tablet cierra su sesión y queda en el ingreso de ESTA sala.
        salida=url_for("logout", volver=url_for("sala_revision", tambo=tambo)),
        config={"pantalla": "revision", "tambo": tambo, "salir": es_tablet})


@app.get("/sala/<pantalla>/manifest.webmanifest")
def sala_manifest(pantalla):
    """Para instalar la sala en su tablet como una app: arranca en el tambo con el que se instaló."""
    if pantalla not in _PANTALLAS_SALA:
        return jsonify({"error": "No existe esa pantalla."}), 404
    tambo = request.args.get("tambo", "")
    inicio = (url_for("sala_revision", tambo=tambo)
              if tambos.existe(tambo) and tambos.tipo_sala(tambo) == "convencional" else f"/sala/{pantalla}")
    return _manifest_de_tablet(_PANTALLAS_SALA[pantalla], inicio, f"/sala/{pantalla}")


# --- Check-list de control (la mini app del celular) ------------------------
# Es una PANTALLA APARTE, no una sección de index.html: la usa el operario en
# la sala, con el celular, y no tiene por qué ver el resto de la analítica.
# Vive en la misma app Flask a propósito — un servicio separado duplicaría
# login, usuarios, deploy, túnel y backup, y los datos tienen que volver acá
# igual para cruzarlos con el ordeñe.

@app.get("/checklist/")
def checklist_pagina():
    return render_template("checklist.html", usuario=auth.usuario_actual(),
                           rol=auth.rol_actual(), tambo=_tambo_del_request())


@app.get("/checklist/manifest.webmanifest")
def checklist_manifest():
    """Lo que hace que se instale en el celular como una app (ícono propio,
    pantalla completa, sin barra del navegador)."""
    return jsonify({
        "name": "Check-list del tambo", "short_name": "Check-list",
        "start_url": "/checklist/", "scope": "/checklist/",
        "display": "standalone", "background_color": "#0b1016", "theme_color": "#0b1016",
        # Se usa el SVG que ya está en el repo. Android prefiere un PNG de 192 y
        # otro de 512 para el ícono del lanzador: si el tambo quiere el logo
        # propio en el escritorio del celular, se agregan esos dos archivos y se
        # suman acá, sin tocar nada más.
        "icons": [{"src": "/static/img/logo.svg", "sizes": "any", "type": "image/svg+xml",
                   "purpose": "any"}],
    })


@app.get("/checklist/sw.js")
def checklist_sw():
    """Service worker con scope /checklist/ — NO en la raíz. Con scope "/"
    también interceptaría la app principal, y un caché viejo ahí se ve como
    "el deploy no subió"."""
    js = """
const CACHE = 'checklist-v1';
const SHELL = ['/checklist/', '/checklist/manifest.webmanifest'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  // Solo el armazón se sirve del caché. Los POST y la plantilla NO: una
  // respuesta vieja de la plantilla haría cargar un check-list que ya cambió.
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (!url.pathname.startsWith('/checklist/') || url.pathname.includes('/api/')) return;
  e.respondWith(
    fetch(e.request).then(r => {
      const copia = r.clone();
      caches.open(CACHE).then(c => c.put(e.request, copia));
      return r;
    }).catch(() => caches.match(e.request))
  );
});
"""
    return Response(js, mimetype="application/javascript")


@app.get("/api/checklist/plantilla")
def api_checklist_plantilla():
    """Los items que toca cargar en ese momento, más lo que ya se cargó hoy."""
    tambo = _tambo_del_request()
    momento = request.args.get("momento", "sesion")
    fecha = request.args.get("fecha") or datetime.date.today().isoformat()
    try:
        datos = checklist.items_para(tambo, momento)
        datos["hechas_hoy"] = checklist.hechas_hoy(tambo, fecha)
        datos["lugares_hoy"] = checklist.lugares_hoy(tambo, fecha)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    datos["fecha"] = fecha
    return jsonify(datos)


def _la_lleno_otra_persona(datos):
    """Celular compartido: una carga que quedó sin enviar dice en `autor` quién la llenó. Con la sesión de otra persona no
    se guarda a su nombre: 409, y el celular la conserva hasta que entre quien la hizo. Las guardadas antes de anotar el
    autor no lo traen y entran como siempre. `autor` solo sirve para negar: el nombre que se anota es el de la sesión."""
    autor = datos.get("autor")
    if not autor or autor == auth.usuario_actual():
        return None
    return jsonify({"error": "La llenó otra persona: se manda cuando entre con su usuario.", "de_otro": True}), 409


@app.post("/api/checklist/corrida")
def api_checklist_guardar():
    """Guarda una carga del celular. Llega como multipart en UNA sola pieza
    —el JSON en el campo `datos` y las fotos en `foto_<item_id>`— y no en dos
    pasos: del otro lado hay una cola que reintenta cuando vuelve la señal, y
    una carga que entró a medias es peor que una que no entró."""
    tambo = _tambo_del_request()
    try:
        datos = json.loads(request.form.get("datos") or "{}")
    except ValueError:
        return jsonify({"error": "El cuerpo de la carga no es JSON válido"}), 400
    ajena = _la_lleno_otra_persona(datos)
    if ajena:
        return ajena

    fotos: dict = {}
    try:
        for campo, archivo in request.files.items(multi=True):
            if not campo.startswith("foto_"):
                continue
            try:
                item_id = int(campo[len("foto_"):])
            except ValueError:
                return jsonify({"error": f"Campo de foto inválido: {campo}"}), 400
            contenido = archivo.read()
            ext = checklist.validar_foto(archivo.filename or campo, archivo.mimetype, contenido)
            fotos.setdefault(item_id, []).append((checklist.nombre_de_foto(ext), contenido))

        res = checklist.guardar_corrida(
            tambo=tambo, momento=datos.get("momento"), sesion=datos.get("sesion"),
            usuario=auth.usuario_actual(), fecha=datos.get("fecha"),
            respuestas=datos.get("respuestas") or [], offline_id=datos.get("offline_id"),
            fotos=fotos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(res)


# --- Cruce SenseHub (collares Allflex) x DelPro -----------------------------

SQL_PADRON_SENSEHUB = """
    SELECT b.Number AS rp, g.Name AS grupo, b.OID AS oid
    FROM BasicAnimal b
    LEFT JOIN AnimalGroup ag ON ag.OID = b.[Group]
    LEFT JOIN AbstractGroup g ON g.OID = ag.OID
    WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL
      AND {filtro}
"""


@app.get("/api/sensehub/cruce")
@auth.requiere_rol("admin")
def api_sensehub_cruce():
    """Concilia el padrón de los collares con el de DelPro y cruza qué vaca
    marca cada sistema.

    Se resuelve en DOS PASOS INDEPENDIENTES a propósito. La conciliación de
    identidad solo necesita DDM y el padrón de SenseHub, así que se sirve
    aunque el índice de salud todavía se esté calculando o el controlador no
    conteste. Si se pidiera todo junto, un problema de red dejaría la pantalla
    en blanco cuando lo más útil —cuántas vacas emparejan— ya se podía mostrar.
    """
    tambo = _tambo_del_request()
    cfg = configuracion_tambo.config_de(tambo)
    ip = cfg.get("sensehub_ip")
    if not ip:
        return jsonify({"error": "Este tambo no tiene configurada la IP del controlador "
                                 "SenseHub (⚙ Configuración)."}), 400

    salida = {"tambo": tambo, "ip": ip,
              "usuario_env": sensehub.variable_usuario(tambo),
              "password_env": sensehub.variable_password(tambo)}

    # 1) Padrón de DelPro. El filtro por rebaño es OBLIGATORIO cuando la base
    #    la comparten varios tambos (la de La Ponderosa tiene tres): sin él
    #    entran vacas de otro establecimiento y el cruce "mejora" con animales
    #    que no son de acá.
    #
    #    Pero ese filtro deduce el rebaño desde `CMSGroupMilkSetting`, que es
    #    una tabla de la ROTATIVA y no existe en una instalación Alpro — es el
    #    caso de La Martina, donde la consulta filtrada muere con "Invalid
    #    object name". Así que: si la base tiene UN SOLO rebaño no hace falta
    #    filtrar y se sigue sin él; si tiene varios, no se puede seguir.
    try:
        h = db.run_query("SELECT COUNT(*) AS n FROM Herd", tambo=tambo, max_rows=5)
        n_rebanos = h["rows"][0][0] if h["rows"] else 1
    except Exception as exc:  # noqa: BLE001
        _registrar("api_sensehub_cruce", exc)
        n_rebanos = None
    salida["rebanos_en_la_base"] = n_rebanos

    data = None
    try:
        herd = rebano.por_defecto(tambo)
        data = db.run_query(SQL_PADRON_SENSEHUB.format(filtro=rebano.filtro("b", herd)),
                            tambo=tambo, max_rows=20000)
    except Exception as exc:  # noqa: BLE001
        if n_rebanos == 1:
            salida["sin_filtro_de_rebano"] = ("La base tiene un solo rebaño, así que se leyó "
                                              "el padrón completo sin filtrar.")
            try:
                data = db.run_query(SQL_PADRON_SENSEHUB.format(filtro="1 = 1"),
                                    tambo=tambo, max_rows=20000)
            except Exception as exc2:  # noqa: BLE001
                return jsonify({**salida,
                                "error": f"No se pudo leer el padrón de DelPro: {exc2}"}), 502
        else:
            return jsonify({**salida, "error":
                            f"No se pudo determinar el rebaño de este tambo y la base tiene "
                            f"{n_rebanos} rebaños: sin filtrar entrarían vacas de otro "
                            f"establecimiento. Detalle: {exc}"}), 502
    i = {c: k for k, c in enumerate(data["columns"])}
    padron_dp = [{"rp": r[i["rp"]], "grupo": r[i["grupo"]]} for r in data["rows"]]
    salida["animales_delpro"] = len(padron_dp)

    # 2) SenseHub. Todo lo que dependa del controlador va con su propio
    #    try/except: que no conteste no puede tumbar la pantalla entera.
    ctrl = sensehub.Controlador(ip, tambo)
    try:
        ctrl.login()
        padron_sh = ctrl.animales()
        salida["animales_sensehub"] = len(padron_sh)
    except sensehub.SenseHubError as e:
        return jsonify({**salida, "error_sensehub": str(e),
                        "ayuda": ("El padrón de collares no se pudo leer, así que no hay "
                                  "nada que conciliar. Revisá la IP, que el equipo esté "
                                  "encendido y las variables de entorno con el usuario y "
                                  "la contraseña.")})

    conc = cruce_sensehub.conciliar(padron_sh, padron_dp)
    salida["conciliacion"] = {k: v for k, v in conc.items() if k != "emparejadas"}
    salida["emparejadas"] = len(conc["emparejadas"])

    # 3) Marcas de salud de cada sistema. Las dos por separado y opcionales.
    marcadas = {}
    try:
        marcadas = cruce_sensehub.marcadas_por_sensehub(
            ctrl.exportar_salud(), [a for a in ctrl.alertas() if a.get("es_salud")])
        salida["marcadas_sensehub"] = len(marcadas)
    except sensehub.SenseHubError as e:
        salida["error_marcas"] = str(e)

    fichas = []
    con_alarmas = tambos.tipo_sala(tambo) == "rotativa"
    datos_v2, _ = _cache_get(_clave(tambo, "salud_atencion_v2"), allow_stale=True)
    if datos_v2 is None:
        # La misma consulta que la pantalla de Salud, porque comparten el caché: sin `con_bcs`, en un tambo sin cámara
        # fallaría y dejaría allá el índice experimental como «no disponible».
        _refresh_async(tambo, "salud_atencion_v2",
                       _sql_salud(tambo, salud.sql_atencion_v2, con_alarmas, _tiene_bcs_de(tambo)))
        salida["salud_calculando"] = True
    else:
        try:
            fichas = salud.calcular_atencion_v2(datos_v2["columns"], datos_v2["rows"],
                                                top=None) or []
        except Exception as exc:  # noqa: BLE001
            salida["error_salud"] = str(exc)

    if marcadas or fichas:
        cruce = cruce_sensehub.cruzar_salud(conc, marcadas, fichas)
        salida["cruce"] = {k: v for k, v in cruce.items() if k != "filas"}
        # Solo las filas que dicen algo: las que marca alguno de los dos.
        salida["filas"] = [f for f in cruce["filas"]
                           if f["sensehub_marca"] or f["lactia_marca"]]
        salida["resumen"] = cruce_sensehub.resumen(conc, cruce)
    else:
        salida["resumen"] = cruce_sensehub.resumen(conc)
    return jsonify(salida)


@app.get("/api/checklist/plantilla_completa")
@auth.requiere_rol("admin")
def api_checklist_plantilla_completa():
    """La plantilla ENTERA (los tres momentos juntos) más el historial de
    versiones, para el editor de ⚙ Configuración. La otra ruta, la que usa el
    celular, devuelve solo los items del momento que toca."""
    tambo = _tambo_del_request()
    return jsonify(_plantilla_para_editar(tambo, checklist.plantilla_vigente(tambo)))


def _plantilla_para_editar(tambo: str, plantilla: dict) -> dict:
    return {**plantilla,
            "versiones": checklist.versiones(tambo),
            "momentos": list(checklist.MOMENTOS),
            "lugares": [{k: l[k] for k in ("id", "nombre", "activo")} for l in checklist.lugares(tambo)]}


@app.post("/api/checklist/plantilla")
@auth.requiere_rol("admin")
def api_checklist_guardar_plantilla():
    """Guarda la plantilla editada. Siempre crea una VERSIÓN NUEVA: la anterior
    queda intacta y las corridas viejas siguen colgando de ella (ver
    checklist.guardar_plantilla)."""
    tambo = _tambo_del_request()
    datos = request.json or {}
    try:
        pl = checklist.guardar_plantilla(tambo, datos.get("items") or [], auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(_plantilla_para_editar(tambo, pl))


@app.get("/api/checklist/estadisticas")
@auth.requiere_rol("admin")
def api_checklist_estadisticas():
    """Panel del check-list: cumplimiento, adherencia, ranking de lo que más
    falla y las fallas con su tiempo de resolución. No toca DDM salvo para
    saber cuántos ordeñes por día tiene el tambo, que es lo que define cuántas
    cargas se ESPERABAN (ver checklist.estadisticas)."""
    tambo = _tambo_del_request()
    hasta = request.args.get("hasta") or datetime.date.today().isoformat()
    desde = request.args.get("desde") or (
        datetime.date.fromisoformat(hasta) - datetime.timedelta(days=29)).isoformat()
    try:
        datos = checklist.estadisticas(tambo, desde, hasta, ordenes_por_dia=_max_sesiones(tambo))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(datos)


@app.get("/api/checklist/config/resumen")
@auth.requiere_rol("admin")
def api_checklist_config_resumen():
    """Si las novedades del check-list (fallas abiertas/resueltas) van en el
    resumen periódico por WhatsApp/Telegram/Email."""
    return jsonify({"activo": config_alertas.checklist_resumen_activo()})


@app.post("/api/checklist/config/resumen")
@auth.requiere_rol("admin")
def api_checklist_config_resumen_set():
    body = request.json or {}
    config_alertas.set_checklist_resumen(bool(body.get("activo")))
    return jsonify({"ok": True})


@app.post("/api/checklist/config/probar_resumen")
@auth.requiere_rol("admin")
def api_checklist_probar_resumen():
    """Manda las novedades del check-list (fallas abiertas y resueltas) ya
    mismo, por los canales activos — sin esperar al horario configurado.
    Mismo criterio que /api/tablero/config/probar_resumen."""
    tambo = _tambo_del_request()
    datos = checklist.novedades(tambo)
    texto = checklist.texto_novedades(datos, nombre_tambo=tambos.nombre_de(tambo))
    if not texto:
        return jsonify({"error": "No hay fallas abiertas ni resueltas para mandar."}), 400
    html = checklist.html_novedades(datos, nombre_tambo=tambos.nombre_de(tambo))
    try:
        _enviar_resumen_a_canales_activos(texto, html)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True})


@app.get("/checklist/foto/<int:foto_id>")
def checklist_foto(foto_id: int):
    """Sirve una foto del check-list. La ruta se arma SIEMPRE desde lo que hay
    en la base, nunca con algo del request (ver checklist.ruta_de_foto)."""
    ruta = checklist.ruta_de_foto(foto_id)
    if not ruta:
        return jsonify({"error": "No existe esa foto"}), 404
    _exigir_tambo_del_objeto(checklist.tambo_de_foto(foto_id))
    carpeta, nombre = os.path.dirname(ruta[0]), ruta[1]
    return send_from_directory(carpeta, nombre)


# --- Lugares con etiqueta (QR / NFC) ----------------------------------------
# El QR y la etiqueta NFC llevan el mismo enlace, /checklist/p/<código>, con la dirección PÚBLICA: la cámara dentro de
# la app solo anda por https. El código va en la ruta y no como parámetro para que sobreviva al paso por el login.

def _con_etiqueta(lugar: dict) -> dict:
    """El lugar más lo que va en su etiqueta: el enlace y el QR dibujado. Sin la librería de QR el enlace sale igual."""
    base = os.environ.get("LACTIA_URL_PUBLICA", "https://www.analiticastambo.com").rstrip("/")
    url = f"{base}/checklist/p/{lugar['codigo']}"
    try:
        return {**lugar, "url": url, "qr": checklist.qr_svg(url), "aviso_qr": None}
    except RuntimeError as e:
        return {**lugar, "url": url, "qr": None, "aviso_qr": str(e)}


@app.get("/api/checklist/lugares")
@auth.requiere_rol("admin")
def api_checklist_lugares():
    lista = [_con_etiqueta(l) for l in checklist.lugares(_tambo_del_request())]
    return jsonify({"lugares": lista, "aviso_qr": next((l["aviso_qr"] for l in lista if l["aviso_qr"]), None)})


@app.post("/api/checklist/lugares")
@auth.requiere_rol("admin")
def api_checklist_crear_lugar():
    tambo = _tambo_del_request()
    try:
        lugar = checklist.crear_lugar(tambo, (request.json or {}).get("nombre"), auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(_con_etiqueta(lugar))


@app.post("/api/checklist/lugares/<int:lugar_id>")
@auth.requiere_rol("admin")
def api_checklist_cambiar_lugar(lugar_id: int):
    """Cambia el nombre o da de baja / reactiva. La etiqueta ya pegada sigue sirviendo."""
    tambo = _tambo_del_request()
    datos = request.json or {}
    try:
        lugar = checklist.actualizar_lugar(tambo, lugar_id, nombre=datos.get("nombre"), activo=datos.get("activo"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(_con_etiqueta(lugar))


@app.get("/checklist/etiquetas")
@auth.requiere_rol("admin")
def checklist_etiquetas():
    """La hoja para imprimir: un QR con su nombre por lugar activo (`?lugar=<id>`: solo ese)."""
    tambo = _tambo_del_request()
    uno = request.args.get("lugar", type=int)
    lista = [_con_etiqueta(l) for l in checklist.lugares(tambo) if l["activo"] and uno in (None, l["id"])]
    return render_template("checklist_etiquetas.html", lugares=lista, nombre_tambo=tambos.nombre_de(tambo))


@app.get("/checklist/p/<codigo>")
def checklist_lugar_pagina(codigo: str):
    """Lo que abre el celular al escanear. El tambo sale del lugar, no de la dirección."""
    lugar = checklist.lugar_por_codigo(codigo)
    if lugar:
        _exigir_tambo_del_objeto(lugar["tambo"])
    return render_template("checklist_lugar.html", usuario=auth.usuario_actual(), codigo=codigo,
                           nombre=lugar["nombre"] if lugar else None), 200 if lugar else 404


@app.get("/api/checklist/lugar/<codigo>")
def api_checklist_lugar(codigo: str):
    lugar = checklist.lugar_por_codigo(codigo)
    if not lugar:
        return jsonify({"error": "Esta etiqueta no es de ningún lugar."}), 404
    _exigir_tambo_del_objeto(lugar["tambo"])
    fecha = request.args.get("fecha") or datetime.date.today().isoformat()
    return jsonify({"lugar": {"nombre": lugar["nombre"], "activo": lugar["activo"],
                              "nombre_tambo": tambos.nombre_de(lugar["tambo"])},
                    "items": checklist.items_de_lugar(lugar["tambo"], lugar["id"]),
                    "ultima_visita": checklist.ultima_visita(lugar["id"]),
                    "recorrido": checklist.lugares_hoy(lugar["tambo"], fecha)})


@app.post("/api/checklist/visita")
def api_checklist_visita():
    """Guarda una visita: multipart con el JSON en `datos` y las fotos en `foto_0`, `foto_1`, ..."""
    try:
        datos = json.loads(request.form.get("datos") or "{}")
    except ValueError:
        datos = None
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo de la visita no es JSON válido"}), 400
    ajena = _la_lleno_otra_persona(datos)
    if ajena:
        return ajena
    lugar = checklist.lugar_por_codigo(datos.get("codigo"))      # el tambo de una visita sale de la etiqueta
    if lugar:
        _exigir_tambo_del_objeto(lugar["tambo"])
    try:
        fotos = []
        for campo, archivo in request.files.items(multi=True):
            if not campo.startswith("foto_"):
                continue
            contenido = archivo.read()
            ext = checklist.validar_foto(archivo.filename or campo, archivo.mimetype, contenido)
            fotos.append((checklist.nombre_de_foto(ext), contenido))
        res = checklist.guardar_visita(
            codigo=datos.get("codigo"), usuario=auth.usuario_actual(), fecha=datos.get("fecha"),
            tomada_en=datos.get("tomada_en"), respuestas=datos.get("respuestas") or [], estado=datos.get("estado"),
            comentario=datos.get("comentario"), offline_id=datos.get("offline_id"), fotos=fotos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    lugar = checklist.lugar_por_codigo(datos.get("codigo"))
    res["recorrido"] = checklist.lugares_hoy(lugar["tambo"], datetime.date.today().isoformat())
    return jsonify(res)


@app.get("/checklist/visita/foto/<int:foto_id>")
def checklist_foto_visita(foto_id: int):
    ruta = checklist.ruta_de_foto_visita(foto_id)
    if not ruta:
        return jsonify({"error": "No existe esa foto"}), 404
    _exigir_tambo_del_objeto(checklist.tambo_de_foto_visita(foto_id))
    carpeta, nombre = os.path.dirname(ruta[0]), ruta[1]
    return send_from_directory(carpeta, nombre)


# ---------------------------------------------------------------------------
# Bitácora de incidentes y reparaciones: la carga rápida de cualquier
# empleado, a cualquier hora, sin la agenda fija del Check-list. Mismo patrón
# de página propia + PWA + cola offline que /checklist/ (ver bitacora.py).
# ---------------------------------------------------------------------------
@app.get("/bitacora/")
def bitacora_pagina():
    return render_template("bitacora.html", usuario=auth.usuario_actual(),
                           rol=auth.rol_actual(), tambo=_tambo_del_request())


@app.get("/bitacora/manifest.webmanifest")
def bitacora_manifest():
    return jsonify({
        "name": "Bitácora del tambo", "short_name": "Bitácora",
        "start_url": "/bitacora/", "scope": "/bitacora/",
        "display": "standalone", "background_color": "#0b1016", "theme_color": "#0b1016",
        "icons": [{"src": "/static/img/logo.svg", "sizes": "any", "type": "image/svg+xml",
                   "purpose": "any"}],
    })


@app.get("/bitacora/sw.js")
def bitacora_sw():
    """Service worker con scope /bitacora/ -- mismo motivo que checklist_sw:
    con scope "/" interceptaría la app principal."""
    js = """
const CACHE = 'bitacora-v1';
const SHELL = ['/bitacora/', '/bitacora/manifest.webmanifest'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (!url.pathname.startsWith('/bitacora/') || url.pathname.includes('/api/')) return;
  e.respondWith(
    fetch(e.request).then(r => {
      const copia = r.clone();
      caches.open(CACHE).then(c => c.put(e.request, copia));
      return r;
    }).catch(() => caches.match(e.request))
  );
});
"""
    return Response(js, mimetype="application/javascript")


@app.get("/api/bitacora/abiertos")
def api_bitacora_abiertos():
    tambo = _tambo_del_request()
    return jsonify(bitacora.abiertos(tambo))


@app.get("/api/bitacora/trabajos")
def api_bitacora_trabajos():
    """Reparaciones y mantenimientos de los últimos días: no quedan abiertos, se muestran aparte."""
    return jsonify(bitacora.trabajos_recientes(_tambo_del_request()))


@app.post("/api/bitacora/registro")
def api_bitacora_guardar():
    """Guarda un registro nuevo. Llega como multipart en UNA sola pieza --el
    JSON en el campo `datos` y las fotos en `foto_0`, `foto_1`, ...-- mismo
    criterio que /api/checklist/corrida: del otro lado hay una cola que
    reintenta, y un registro a medias es peor que ninguno."""
    tambo = _tambo_del_request()
    try:
        datos = json.loads(request.form.get("datos") or "{}")
    except ValueError:
        return jsonify({"error": "El cuerpo del registro no es JSON válido"}), 400
    ajena = _la_lleno_otra_persona(datos)
    if ajena:
        return ajena

    fotos = []
    try:
        for campo, archivo in request.files.items(multi=True):
            if not campo.startswith("foto_"):
                continue
            contenido = archivo.read()
            ext = bitacora.validar_foto(archivo.filename or campo, archivo.mimetype, contenido)
            fotos.append((bitacora.nombre_de_foto(ext), contenido))

        res = bitacora.crear_registro(
            tambo=tambo, tipo=datos.get("tipo"), sector=datos.get("sector"),
            puesto=datos.get("puesto"), descripcion=datos.get("descripcion"),
            usuario=auth.usuario_actual(), fecha=datos.get("fecha"),
            offline_id=datos.get("offline_id"), fotos=fotos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(res)


@app.post("/api/bitacora/registro/<int:registro_id>/resolver")
def api_bitacora_resolver(registro_id: int):
    _exigir_tambo_del_objeto(bitacora.tambo_de_registro(registro_id))
    if not bitacora.resolver(registro_id, auth.usuario_actual()):
        return jsonify({"error": "Ese registro no existe, ya estaba resuelto o no es un incidente."}), 400
    return jsonify({"ok": True})


@app.get("/bitacora/foto/<int:foto_id>")
def bitacora_foto(foto_id: int):
    """Sirve una foto de la bitácora. Mismo criterio que checklist_foto: la
    ruta se arma SIEMPRE desde lo que hay en la base."""
    ruta = bitacora.ruta_de_foto(foto_id)
    if not ruta:
        return jsonify({"error": "No existe esa foto"}), 404
    _exigir_tambo_del_objeto(bitacora.tambo_de_foto(foto_id))
    carpeta, nombre = os.path.dirname(ruta[0]), ruta[1]
    return send_from_directory(carpeta, nombre)


@app.get("/api/health")
def health():
    tambo = _tambo_del_request()
    try:
        db.run_query("SELECT 1 AS ok", validate=False, tambo=tambo)
        return jsonify({"db": "ok", "ia": ai.api_disponible()})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"db": f"error: {exc}", "ia": ai.api_disponible()}), 500


@app.get("/api/dashboard")
@auth.requiere_rol("admin")
def dashboard():
    # El dashboard sirve exclusivamente desde el caché precalentado, así nunca
    # queda bloqueado detrás de una consulta pesada. Lo vencido se sirve igual y
    # se recalcula en segundo plano; lo que todavía no está responde 202 y el
    # frontend reintenta.
    tambo = _tambo_del_request()
    kpis = _kpis(tambo)
    prod, prod_fresca = _cache_get(_clave(tambo, "produccion_30d"), allow_stale=True)
    repro, repro_fresca = _cache_get(_clave(tambo, "estado_reproductivo"), allow_stale=True)
    # También cubre lo que el warmup haya dejado sin cargar (p. ej. por un timeout).
    if not prod_fresca:
        _refresh_async(tambo, "produccion_30d")
    if not repro_fresca:
        _refresh_async(tambo, "estado_reproductivo")
    if kpis is None or prod is None or repro is None:
        partes = {"__kpis__": kpis, "produccion_30d": prod, "estado_reproductivo": repro}
        fallo = next((f for f in (_fallo_de(_clave(tambo, c)) for c, dato in partes.items() if dato is None) if f), None)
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
                    "modelos": dashboard_config.MODELOS, "tambo": tambo, "nombre": tambos.nombre_de(tambo)})


@app.get("/api/dashboard/config")
@auth.requiere_rol("admin")
def api_dashboard_config():
    """Qué muestra el Dashboard de este tambo y qué se puede poner (ver `dashboard_config.py`)."""
    tambo = _tambo_del_request()
    return _respuesta_dashboard(tambo, dashboard_config.config_de(tambo))


@app.post("/api/dashboard/config")
@auth.requiere_rol("admin")
def api_dashboard_config_guardar():
    tambo = _tambo_del_request()
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict) or not (datos.get("restablecer") is True or isinstance(datos.get("tarjetas"), list)):
        return jsonify({"error": "Falta la lista de tarjetas."}), 400
    try:
        config = dashboard_config.guardar(
            tambo, None if datos.get("restablecer") is True else datos["tarjetas"], sala=tambos.tipo_sala(tambo))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError:
        return jsonify({"error": "No se pudo escribir la configuración del Dashboard."}), 500
    return _respuesta_dashboard(tambo, config)


# --- Análisis de Rentabilidad › costo por litro (21/12/2026) ------------------------------------------------------------
def _rentabilidad_respuesta(tambo: str, mes: str, datos: dict, guardado: bool, copiado_de):
    return jsonify({"tambo": tambo, "nombre": tambos.nombre_de(tambo), "mes": mes, "datos": datos,
                    "guardado": guardado, "copiado_de": copiado_de, "calculo": costos_tambo.calcular(datos),
                    "grupos": [{"clave": c, "titulo": t, "campos": f} for c, t, f in costos_tambo.GRUPOS]})


@app.get("/api/rentabilidad/meses")
@auth.requiere_rol("admin")
def api_rentabilidad_meses():
    """Los meses guardados del tambo con su resultado, y los totales de los últimos doce (la pestaña «12 meses»)."""
    tambo = _tambo_del_request()
    return jsonify({"tambo": tambo, "nombre": tambos.nombre_de(tambo), **costos_tambo.tablero(tambo)})


@app.get("/api/rentabilidad/mes")
@auth.requiere_rol("admin")
def api_rentabilidad_mes():
    tambo = _tambo_del_request()
    try:
        mes = costos_tambo.mes_valido(request.args.get("mes"))
        r = costos_tambo.mes_de(tambo, mes)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return _rentabilidad_respuesta(tambo, mes, r["datos"], r["guardado"], r["copiado_de"])


@app.post("/api/rentabilidad/calcular")
@auth.requiere_rol("admin")
def api_rentabilidad_calcular():
    """Vista previa de la cuenta con lo que hay en el formulario, sin guardar nada (una sola implementación del cálculo)."""
    tambo = _tambo_del_request()
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "Datos inválidos."}), 400
    try:
        mes = costos_tambo.mes_valido(cuerpo.get("mes"))
        datos = costos_tambo.limpiar(cuerpo.get("datos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return _rentabilidad_respuesta(tambo, mes, datos, False, None)


@app.post("/api/rentabilidad/mes")
@auth.requiere_rol("admin")
def api_rentabilidad_guardar():
    tambo = _tambo_del_request()
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "Datos inválidos."}), 400
    try:
        mes = costos_tambo.mes_valido(cuerpo.get("mes"))
        datos = costos_tambo.guardar(tambo, mes, cuerpo.get("datos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError:
        return jsonify({"error": "No se pudo escribir el archivo de costos."}), 500
    return _rentabilidad_respuesta(tambo, mes, datos, True, None)


@app.post("/api/rentabilidad/mes/borrar")
@auth.requiere_rol("admin")
def api_rentabilidad_borrar():
    tambo = _tambo_del_request()
    cuerpo = request.get_json(silent=True)
    try:
        mes = costos_tambo.mes_valido((cuerpo or {}).get("mes"))
        borrado = costos_tambo.borrar(tambo, mes)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError:
        return jsonify({"error": "No se pudo escribir el archivo de costos."}), 500
    return jsonify({"borrado": borrado})


@app.get("/api/rentabilidad/sugerencias")
@auth.requiere_rol("admin")
def api_rentabilidad_sugerencias():
    """Lo que LactIA ya sabe del tambo para traerlo a la carga: SOLO lee el caché de Alimentación (nunca dispara una cuenta
    pesada). Si todavía no se calculó o falta algo, lo dice en vez de poner un número."""
    tambo = _tambo_del_request()
    herd = rebano.por_defecto(tambo)
    k = f"{tambo}:alim_conversion:{herd}:{alimentacion.DIAS_DEFECTO}"
    out = {"alim_mixer_litro": None, "vacas_ordeno": None, "litros_vaca_dia": None, "precio_litro": None,
           "avisos": [], "calculando": False}
    try:
        data, _ = _cache_get(k, allow_stale=True, ttl=CONVERSION_CACHE_TTL_S)
        if data is None:
            out["calculando"] = True
            out["avisos"].append("La pantalla de Alimentación todavía no se calculó: abrila una vez y volvé.")
        elif data.get("error"):
            out["avisos"].append(str(data["error"])[:200])
        else:
            sal = alimentacion.analizar(
                data["prod_dia"], data["prod_vaca"], data["solidos"], _tablero_por_lote(data.get("ms")),
                conciliacion.grupos_de(data["grupos"]), conciliacion.lote_de_grupo(tambo), data.get("diagnostico"),
                costo_lote_dia=_tablero_por_lote(data.get("costo")), precio_litro=data.get("precio_litro"),
                composicion=_composicion_del_tambo(tambo, data))
            ec = sal.get("economia") or {}
            out["alim_mixer_litro"] = ec.get("costo_por_litro")
            out["vacas_ordeno"] = ec.get("vacas")
            out["litros_vaca_dia"] = ec.get("kg_leche_vaca_dia")
            out["precio_litro"] = data.get("precio_litro")
            if ec.get("costo_por_litro") is None:
                out["avisos"].append(ec.get("falta") or "Falta la planilla de precios.")
            aviso = alimentacion.avisos_de_plata(ec, data.get("diagnostico")).get("costo_litro")
            if aviso:
                out["avisos"].append(aviso)
    except Exception as exc:  # noqa: BLE001 - una sugerencia que no se puede armar no tira la pantalla
        _registrar("api_rentabilidad_sugerencias", exc)
        out["avisos"].append("No se pudo leer lo calculado en Alimentación.")
    return jsonify(out)


# --- Análisis de Rentabilidad › recría y vaquillona (21/12/2026, etapa 2) -----------------------------------------------
def _recria_respuesta(tambo: str, datos: dict, guardado: bool):
    return jsonify({
        "tambo": tambo, "nombre": tambos.nombre_de(tambo), "datos": datos, "guardado": guardado,
        "calculo": costos_recria.calcular(datos),
        "grupos": [{"clave": c, "titulo": t, "campos": f} for c, t, f in costos_recria.GRUPOS],
        "grupos_etapa": [{"clave": c, "titulo": t, "campos": f} for c, t, f in costos_recria.GRUPOS_ETAPA],
        "etiquetas": {k: {"rotulo": r, "unidad": u} for k, (r, u) in costos_recria.ETIQUETAS.items()},
        "etapas_sanidad": list(costos_recria.ETAPAS_SANIDAD)})


@app.get("/api/rentabilidad/recria")
@auth.requiere_rol("admin")
def api_recria_leer():
    tambo = _tambo_del_request()
    r = costos_recria.leer(tambo)
    return _recria_respuesta(tambo, r["datos"], r["guardado"])


@app.post("/api/rentabilidad/recria/calcular")
@auth.requiere_rol("admin")
def api_recria_calcular():
    """Vista previa de la cuenta con lo que hay en el formulario, sin guardar nada."""
    tambo = _tambo_del_request()
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "Datos inválidos."}), 400
    try:
        datos = costos_recria.limpiar(cuerpo.get("datos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return _recria_respuesta(tambo, datos, False)


@app.post("/api/rentabilidad/recria")
@auth.requiere_rol("admin")
def api_recria_guardar():
    tambo = _tambo_del_request()
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "Datos inválidos."}), 400
    try:
        datos = costos_recria.guardar(tambo, cuerpo.get("datos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError:
        return jsonify({"error": "No se pudo escribir el archivo de costos de la recría."}), 500
    return _recria_respuesta(tambo, datos, True)


@app.post("/api/rentabilidad/recria/borrar")
@auth.requiere_rol("admin")
def api_recria_borrar():
    tambo = _tambo_del_request()
    try:
        borrado = costos_recria.borrar(tambo)
    except OSError:
        return jsonify({"error": "No se pudo escribir el archivo de costos de la recría."}), 500
    return jsonify({"borrado": borrado})


@app.get("/api/rentabilidad/recria/para-el-costo")
@auth.requiere_rol("admin")
def api_recria_para_el_costo():
    """Las vaquillonas a cargo y lo que cuesta cada una por mes, de la recría GUARDADA: es lo que se lleva al costo por litro.
    Sin recría guardada (o incompleta) dice por qué en vez de poner un número."""
    tambo = _tambo_del_request()
    r = costos_recria.leer(tambo)
    if not r["guardado"]:
        return jsonify({"disponible": False, "motivo": "Todavía no hay una recría guardada: armala en la pestaña «Recría»."})
    c = costos_recria.calcular(r["datos"])
    if not c["completo"]:
        return jsonify({"disponible": False, "motivo": c["falta"]})
    return jsonify({"disponible": True, **c["para_el_costo"]})


@app.get("/api/rentabilidad/recria/delpro")
@auth.requiere_rol("admin")
def api_recria_delpro():
    """Lo que se puede traer de DelPro para la recría (SOLO LEE; ver `recria_delpro.py`). Se pide con un botón, nunca al abrir la pantalla.
    Cada bloque se consulta aparte: uno que falla va a `avisos` y los demás salen."""
    tambo = _tambo_del_request()
    herd = rebano.por_defecto(tambo)

    def _num(nombre, defecto):
        try:
            v = float(request.args.get(nombre) or 0)
        except ValueError:
            v = 0.0
        return v if 0 < v <= 120 else defecto

    # La camada para medir la mortandad se arma con la guachera y el servicio que figuran en el formulario; si no hay, con 60 días y 15 meses
    # (solo elige QUÉ camada mirar: no es un dato del tambo y la respuesta dice cuál se usó).
    dias_g = _num("dias_guachera", 60.0)
    r2_m = _num("edad_recria2", 6.0)
    serv_m = _num("edad_servicio", 15.0)
    avisos, nacidas, camada, partos, hoy = [], None, None, None, None
    pedidos = (("nacidas", recria_delpro.sql_nacidas_anio(herd), 5), ("camada", recria_delpro.sql_camada(dias_g, recria_delpro._dias(serv_m), herd), 5),
               ("partos", recria_delpro.sql_edad_primer_parto(herd), 3000),
               ("hoy", recria_delpro.sql_vaquillonas_hoy(dias_g, recria_delpro._dias(r2_m), recria_delpro._dias(serv_m), herd), 5))
    resultados = {}
    for nombre, sql, tope in pedidos:
        try:
            resultados[nombre] = db.run_query(sql, tambo=tambo, max_rows=tope)
        except Exception as exc:  # noqa: BLE001 - un bloque que no se puede leer no tira los demás
            _registrar("api_recria_delpro", exc)
            resultados[nombre] = None
            avisos.append({"nacidas": "No se pudieron leer las terneras nacidas.", "camada": "No se pudo medir la mortandad.",
                           "partos": "No se pudo leer la edad al primer parto.", "hoy": "No se pudieron contar las vaquillonas de hoy."}[nombre])
    nacidas, camada, partos, hoy = (resultados[k] for k in ("nacidas", "camada", "partos", "hoy"))
    try:
        gestacion = parametros.valor("dias_gestacion", tambo)
    except Exception as exc:  # noqa: BLE001
        _registrar("api_recria_delpro", exc)
        gestacion = None
    salida = recria_delpro.armar(nacidas, camada, partos, hoy, gestacion, dias_g, serv_m)
    salida["avisos"] = avisos + salida["avisos"]
    return jsonify(salida)


@app.get("/api/resumen/produccion")
@auth.requiere_rol("admin")
def api_resumen_produccion():
    """Producción diaria (últimos días) + KPIs de ayer con su variación vs. el
    día anterior, réplica del resumen diario de producción del home de DelPro."""
    tambo = _tambo_del_request()
    data = _run_consulta("resumen_produccion_diaria", tambo)
    idx = {c: i for i, c in enumerate(data["columns"])}
    filas = [dict(zip(data["columns"], r)) for r in data["rows"]]
    filas = filas[-(resumen.PRODUCCION_DIAS + 1):]  # margen -> últimos N+1 días completos
    for f in filas:
        f["promedio_kg"] = round(f["kg_total"] / f["vacas_ordenadas"], 1) if f["vacas_ordenadas"] else None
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
            "vacas_con_leche": _variacion("vacas_con_leche"),
        } if ayer else None,
    })


@app.get("/api/resumen/animales")
@auth.requiere_rol("admin")
def api_resumen_animales():
    """Composición del rodeo (vacas en ordeño/secas, novillas preñadas/sin
    preñar) + indicadores de reproducción, réplica del donut del home de
    DelPro. Las categorías se infieren de LactationNumber/IsDryingOff/
    IsPregnant (DDM no tiene un campo explícito 'novilla'/'vaca')."""
    tambo = _tambo_del_request()
    key = _clave(tambo, "__resumen_animales__")
    data, fresh = _cache_get(key, allow_stale=True)
    if data is None:
        _refresh_resumen_animales_async(tambo)
        return _esperando(key, "Calculando composición del rodeo…")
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
    key = _clave(tambo, "resumen_duraciones_directo")
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            sala = salas.de(tambo)
            data = db.run_query(sala.sql_duraciones_dia(resumen.PRODUCCION_DIAS),
                                tambo=tambo, max_rows=500)
            filas = [{"fecha": r[0], "sesion": r[1], "duracion_min": r[2]} for r in data["rows"]]
            _cache_set(key, sala.armar_duraciones(filas, resumen.PRODUCCION_DIAS))
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@app.get("/api/resumen/duraciones")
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
    tambo = _tambo_del_request()
    tiene_duraciones_propias = True
    try:
        salas.de(tambo).sql_duraciones_dia(resumen.PRODUCCION_DIAS)
    except NotImplementedError:
        tiene_duraciones_propias = False

    if tiene_duraciones_propias:
        key = _clave(tambo, "resumen_duraciones_directo")
        data, fresh = _cache_get(key, allow_stale=True)
        if data is None:
            _refresh_duraciones_directo_async(tambo)
            return _esperando(key, "Calculando duraciones…")
        if not fresh:
            _refresh_duraciones_directo_async(tambo)
        if data.get("error"):
            return jsonify({"error": data["error"]}), 502
        return jsonify(data)

    kpis = _kpis(tambo)
    if not kpis or not kpis.get("fecha_dato"):
        return _sin_fecha_por_defecto(tambo, kpis)
    fecha_fin = datetime.datetime.strptime(str(kpis["fecha_dato"])[:10], "%Y-%m-%d")
    dias = [(fecha_fin - datetime.timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range(resumen.PRODUCCION_DIAS - 1, -1, -1)]
    grupos = _grupos_de_request(tambo)
    tope = _max_sesiones(tambo)
    puntos, faltan, fallos, fallo = [], 0, 0, None
    for fecha in dias:
        data, _ = _cache_get(_clave(tambo, f"rutina:{fecha}"), allow_stale=True, ttl=EVOLUCION_TTL_S)
        if data is None:
            _refresh_rutina_async(tambo, fecha)
            fallo = _fallo_de(_clave(tambo, f"rutina:{fecha}"))
            fallos += fallo is not None
            faltan += fallo is None                 # lo que viene fallando no se espera: se preguntaría sin fin
            puntos.append({"fecha": fecha, "duraciones": []})
            continue
        try:
            dia = rutina.analizar_dia(data["columns"], data["rows"], fecha,
                                       grupos, max_sesiones=tope)
            duraciones = [s["duracion_min"] for s in dia["sesiones"]]
        except Exception as exc:  # noqa: BLE001
            _registrar("api_resumen_duraciones", exc)
            duraciones = []
        puntos.append({"fecha": fecha, "duraciones": duraciones})
    if fallos == len(dias):
        return jsonify({"error": fallo}), 503
    return jsonify({"puntos": puntos, "calculando": faltan > 0, "max_sesiones": tope})


@app.get("/api/resumen/produccion_grupo")
@auth.requiere_rol("admin")
def api_resumen_produccion_grupo():
    """Producción media (kg/vaca/día) de los grupos más numerosos + el
    promedio general, últimos 30 días — réplica de 'Producción media por
    grupo' del home de DelPro."""
    tambo = _tambo_del_request()
    key = _clave(tambo, "__resumen_grupo__")
    data, fresh = _cache_get(key, allow_stale=True)
    if data is None:
        _refresh_resumen_grupo_async(tambo)
        return _esperando(key, "Calculando producción por grupo…")
    if not fresh:
        _refresh_resumen_grupo_async(tambo)
    return jsonify(data)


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


@app.get("/api/salud/rcs_grupo")
@auth.requiere_rol("admin")
def api_salud_rcs_grupo():
    """Resumen de células somáticas (RCS) por rodeo: promedio del último
    control, cuántas superan 300.000 ahora y en el control previo, y cuántas
    son crónicas."""
    tambo = _tambo_del_request()
    sql = salud.sql_rcs_por_grupo(salas.de(tambo).sql_grupos())
    data, espera = _servir_cacheado(tambo, "salud_rcs_grupo", "Calculando RCS por rodeo…", sql)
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


@app.get("/api/salud/rcs_vacas")
@auth.requiere_rol("admin")
def api_salud_rcs_vacas():
    """Vacas con RCS por encima del umbral, separando las crónicas (altas en
    el último control Y en el anterior)."""
    tambo = _tambo_del_request()
    data, espera = _servir_cacheado(tambo, "salud_rcs_vacas", "Calculando vacas con RCS alto…",
                                    _sql_salud(tambo, salud.sql_rcs_vacas))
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


@app.get("/api/salud/rcs_historico")
@auth.requiere_rol("admin")
def api_salud_rcs_historico():
    """RCS por control lechero y rodeo, últimos 36 meses (pestaña "Análisis de
    RCS"). Devuelve AGREGADOS (cantidad y suma), no promedios: el frontend
    promedia el rango de fechas que el usuario elija sin volver a la base, y
    un promedio de período es suma/cantidad, no un promedio de promedios. El
    rodeo es el del DÍA del control (ver salud.sql_rcs_historico)."""
    tambo = _tambo_del_request()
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
    data, espera = _servir_cacheado(tambo, "salud_rcs_historico", "Calculando RCS histórico…", sql)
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
    data, espera = _servir_cacheado(tambo, "salud_rcs_dinamica", "Calculando dinámica del RCS…", sql)
    if espera:
        return None, espera
    return [dict(zip(data["columns"], r)) for r in data["rows"]], None


@app.get("/api/salud/rcs_informe")
@auth.requiere_rol("admin")
def api_salud_rcs_informe():
    """Informe de RCS de un período (por defecto, 90 días) con la leche que cuesta y su
    valor en pesos, armado en el servidor para el agente de IA. Es el mismo cálculo de
    la pestaña "Análisis de RCS" (ver salud_rcs_informe.py); la plata sale del precio de
    la leche de la planilla de precios del tambo, y si no está, no se inventa."""
    tambo = _tambo_del_request()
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
        pr = _precios_del_tambo(tambo)
        precio = pr.get("precio_litro")
        info = {"estimado": pr.get("leche_estimada"), "via": pr.get("leche_via"),
                "usd_litro": pr.get("leche_usd_litro"), "tipo_cambio": pr.get("tipo_cambio")}
    except Exception as exc:  # noqa: BLE001 - sin planilla legible no hay pesos, pero el resto sí
        _registrar("api_salud_rcs_informe", exc)
        precio, info = None, None
    return jsonify(salud_rcs_informe.armar(filas, din, desde, hasta, ref_max, precio, precio_info=info))


@app.get("/api/salud/rcs_dinamica")
@auth.requiere_rol("admin")
def api_salud_rcs_dinamica():
    """Infecciones nuevas, curación y crónicas entre controles lecheros
    consecutivos, por rodeo (pestaña "Análisis de RCS"). Un renglón por
    (control, rodeo, tipo de par, estado anterior, estado actual) con la
    cantidad de vacas: el frontend arma las tasas de cualquier período sumando.
    Ver salud.sql_rcs_dinamica para qué es un par 'intra' y uno 'seco'."""
    tambo = _tambo_del_request()
    filas, espera = _rcs_dinamica_filas(tambo)
    if espera:
        return espera
    return jsonify({"filas": filas, "umbral": salud.UMBRAL_RCS,
                    "max_gap_intra_dias": salud.MAX_GAP_INTRA_DIAS})


@app.get("/api/salud/conductividad")
@auth.requiere_rol("admin")
def api_salud_conductividad():
    """Conductividad promedio diaria por rodeo (vista del rebaño)."""
    tambo = _tambo_del_request()
    data, espera = _servir_cacheado(tambo, "salud_conductividad", "Calculando conductividad…",
                                    _sql_salud(tambo, salud.sql_conductividad_rebanio))
    if espera:
        return espera
    return jsonify({**data, "umbral": salud.COND_ALTA})


@app.get("/api/salud/produccion_rodeo")
@auth.requiere_rol("admin")
def api_salud_produccion_rodeo():
    """Estadística de producción por rodeo con tendencias (día y semana)."""
    tambo = _tambo_del_request()
    data, espera = _servir_cacheado(tambo, "salud_produccion_rodeo", "Calculando producción por rodeo…",
                                    _sql_salud(tambo, salud.sql_produccion_por_rodeo))
    if espera:
        return espera
    return jsonify({"rodeos": salud.resumen_por_rodeo(data["columns"], data["rows"])})


@app.get("/api/salud/caidas")
@auth.requiere_rol("admin")
def api_salud_caidas():
    """Vacas cuya producción cayó y qué tienen en común (ver caidas.py). La lectura de la base se guarda entera y
    `dias` y `umbral` se aplican al contestar: cambiarlos no vuelve a la base."""
    tambo = _tambo_del_request()
    try:
        dias, umbral = int(request.args.get("dias") or 3), int(request.args.get("umbral") or 15)
    except ValueError:
        dias = umbral = 0
    if dias not in (1, 3, 7) or not 5 <= umbral <= 60:
        return jsonify({"error": "Los días son 1, 3 o 7 y la caída va de 5 a 60 %."}), 400
    data, espera = _servir_cacheado(tambo, "salud_caidas", "Calculando caídas de producción…",
                                    _sql_salud(tambo, caidas.sql, _tiene_bcs_de(tambo)))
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
        app.logger.warning("No se pudo leer la renguera de %s", tambo, exc_info=True)
    return vacas if hay else None


@app.get("/api/salud/problemas")
@auth.requiere_rol("admin")
def api_salud_problemas():
    """El mapa de problemas (ver problemas.py): la misma lectura de la base que las caídas, más la curva de score."""
    tambo = _tambo_del_request()
    mensaje = "Armando el mapa de problemas…"
    con_bcs = _tiene_bcs_de(tambo)
    curvas = espera_curvas = None
    if con_bcs:
        curvas, espera_curvas = _servir_cacheado(tambo, "salud_bcs_curvas", mensaje, salud.SQL_BCS_CURVAS)
    data, espera = _servir_cacheado(tambo, "salud_caidas", mensaje, _sql_salud(tambo, caidas.sql, con_bcs))
    if espera:
        return espera
    if espera_curvas and espera_curvas[1] == 202:
        return espera_curvas
    filas_curva = [dict(zip(curvas["columns"], r)) for r in curvas["rows"]] if curvas else []
    return jsonify(problemas.analizar(data["columns"], data["rows"], filas_curva, _rengas_de(tambo)))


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


@app.get("/api/salud/atencion")
@auth.requiere_rol("admin")
def api_salud_atencion():
    """Vacas a revisar, ordenadas por un índice de atención PROPIO.

    OJO: no es el score del add-on Chi (ese se calcula dentro de su ejecutable
    y no queda en la base). Usa las mismas señales, con pesos definidos acá."""
    tambo = _tambo_del_request()
    data, espera = _servir_cacheado(tambo, "salud_atencion", "Calculando índice de atención…",
                                    _sql_salud(tambo, salud.sql_atencion_datos))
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


@app.get("/api/salud/atencion_v2")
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
    tambo = _tambo_del_request()
    con_alarmas = tambos.tipo_sala(tambo) == "rotativa"
    con_bcs = _tiene_bcs_de(tambo)
    data, espera = _servir_cacheado(tambo, "salud_atencion_v2", "Calculando índice experimental…",
                                    _sql_salud(tambo, salud.sql_atencion_v2, con_alarmas, con_bcs))
    if espera:
        return espera
    # El riesgo heredado se inyecta como función (no se importa dentro de
    # salud.py) para no acoplar el motor del índice ni a la lectura del Excel
    # de toros ni a esta consulta — mismo criterio que `ocupacion_fn`.
    # Mitad padre (catálogo genético) + mitad madre (su historia clínica).
    madres = _historia_madres(tambo)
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
                        # Si hay datos ficticios en juego, la pantalla lo avisa.
                        "aviso_simulado": gen["aviso_simulado"],
                        "escala": gen["escala"], "error": gen["error"],
                    }})


# --- UPS del tambo ---------------------------------------------------------
# La tarjeta de red de la UPS está dentro de la red del tambo, sin IP pública ni puertos abiertos: el AGENTE
# (`ups_agente.py`, en una PC del tambo) la lee por SNMP y EMPUJA las lecturas por HTTPS hacia acá. Nada entra al tambo.
# Se guardan en `ups.db` (ver `ups_registro.py`).
_UPS_TOKEN_MIN = 20            # un token corto se adivina: si es más corto, la recepción queda apagada
_UPS_MAX_BYTES = 1_000_000
_UPS_PODA_CADA_S = 24 * 3600
_ups_ultima_poda = [0.0]


def _ups_token() -> str:
    t = os.environ.get("UPS_INGESTA_TOKEN", "")
    return t if len(t) >= _UPS_TOKEN_MIN else ""


@app.post("/api/ups/ingesta")
def api_ups_ingesta():
    """Recibe un lote de lecturas del agente. Autoriza SOLO con `Authorization: Bearer <UPS_INGESTA_TOKEN>`."""
    token = _ups_token()
    if not token:
        return jsonify({"error": "La recepción de la UPS no está configurada en LactIA: falta la variable "
                                 f"UPS_INGESTA_TOKEN (de al menos {_UPS_TOKEN_MIN} caracteres)."}), 503
    clave_intentos = "ups:" + auth.ip_cliente()        # contador propio: un agente mal configurado no bloquea el login
    if auth.login_bloqueado(clave_intentos):
        return jsonify({"error": "Demasiados intentos con un token incorrecto. Esperá unos minutos."}), 429
    cab = request.headers.get("Authorization", "")
    candidato = cab[7:].strip() if cab.startswith("Bearer ") else ""
    if not candidato or not hmac.compare_digest(candidato.encode("utf-8"), token.encode("utf-8")):
        auth.registrar_intento_fallido(clave_intentos)
        return jsonify({"error": "Token inválido."}), 401
    auth.limpiar_intentos(clave_intentos)
    request.max_content_length = _UPS_MAX_BYTES        # también corta un cuerpo sin Content-Length (chunked)
    if (request.content_length or 0) > _UPS_MAX_BYTES:
        return jsonify({"error": "El pedido es demasiado grande."}), 413
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que ser un JSON {tambo, lecturas}."}), 400
    tambo = cuerpo.get("tambo")
    if not isinstance(tambo, str) or not tambos.existe(tambo):        # sin caer al tambo por defecto: ver _tambo_del_request
        return jsonify({"error": "Tambo desconocido."}), 400
    try:
        r = ups_registro.guardar(tambo, cuerpo.get("lecturas"))
    except ups_registro.IngestaError as exc:
        return jsonify({"error": str(exc)}), 400
    if time.time() - _ups_ultima_poda[0] > _UPS_PODA_CADA_S:
        _ups_ultima_poda[0] = time.time()
        ups_registro.podar()
    return jsonify(r)


@app.get("/api/ups/estado")
@auth.requiere_rol("admin")
def api_ups_estado():
    """Lo último que se sabe de la UPS y si sigue siendo actual (`sin_datos` = el agente dejó de reportar)."""
    return jsonify(ups_registro.estado(_tambo_del_request()))


@app.get("/api/ups/historico")
@auth.requiere_rol("admin")
def api_ups_historico():
    """Lecturas de las últimas `horas` (por defecto 24, máximo 90 días), reducidas a unos 300 puntos."""
    try:
        horas = float(request.args.get("horas", 24))
    except ValueError:
        return jsonify({"error": "«horas» tiene que ser un número."}), 400
    if not 0 < horas <= 24 * 90:
        return jsonify({"error": "«horas» tiene que estar entre 0 y 2160 (90 días)."}), 400
    hasta = datetime.datetime.now(datetime.timezone.utc)
    desde = hasta - datetime.timedelta(hours=horas)
    f = "%Y-%m-%dT%H:%M:%SZ"
    return jsonify({"lecturas": ups_registro.historico(_tambo_del_request(), desde.strftime(f), hasta.strftime(f))})


@app.get("/api/ups/cortes")
@auth.requiere_rol("admin")
def api_ups_cortes():
    return jsonify({"cortes": ups_registro.cortes(_tambo_del_request())})


# --- Monitoreo IoT en tiempo real (gateway M300: lavado/barrido + sensores) -
@app.get("/api/iot/estado")
@auth.requiere_rol("admin")
def api_iot_estado():
    """Estado de 4 fases de la rotativa (ORDEÑO/LAVANDO/BARRIDO/APAGADO) +
    últimas lecturas de los sensores de temperatura/humedad planeados
    (aparecen como "sin instalar" hasta que haya datos reales)."""
    tambo = _tambo_del_request()
    return jsonify({
        "sistema": iot_monitoreo.estado_sistema(tambo),
        "sensores": iot_monitoreo.lecturas_actuales(),
    })


# --- Modo televisor -------------------------------------------------------
# Una pantalla colgada en el tambo, prendida todo el día, rotando entre vistas.
# No puede iniciar sesión, así que entra con el token de `pantalla_tv.py`.

_TV_COOKIE = "tv_token"
_TV_COOKIE_DIAS = 365


def _tv_autorizado() -> bool:
    """El token puede venir en la URL (la primera vez) o en la cookie que la
    pantalla ya canjeó. Ver `pantalla_tv.valido`: compara en tiempo constante."""
    return pantalla_tv.valido(request.args.get("token")
                              or request.cookies.get(_TV_COOKIE))


@app.get("/tv")
def pantalla_tv_vista():
    """La pantalla en sí. Con `?token=...` lo CANJEA POR UNA COOKIE y redirige
    a la URL limpia: en un televisor a la vista de todos, dejar la llave puesta
    en la barra de direcciones (y en el historial) es regalarla.

    `?vista=<clave>` FIJA un sector, sin rotar (validado contra
    `pantalla_tv.VISTAS`: un valor inventado o vacío se ignora, no rompe la
    página). Es la contraparte por URL de "Transmitir <sector>" de
    ⚙ Configuración — sirve para abrir un sector fijo en cualquier
    navegador, con o sin Chromecast."""
    tok = request.args.get("token")
    if not _tv_autorizado():
        return ("Pantalla no autorizada. Pedile la dirección al administrador "
                "en ⚙ Configuración → Modo televisor."), 403
    tambo = _tambo_del_request()
    vista = request.args.get("vista")
    if vista not in pantalla_tv.VISTAS:
        vista = None
    if tok:
        resp = redirect(url_for("pantalla_tv_vista", tambo=tambo, vista=vista))
        resp.set_cookie(_TV_COOKIE, tok, max_age=_TV_COOKIE_DIAS * 24 * 3600,
                        httponly=True, samesite="Lax")
        return resp
    return make_response(render_template(
        "tv.html", tambo=tambo, nombre_tambo=tambos.nombre_de(tambo),
        vistas=pantalla_tv.vistas_activas(),
        labels=pantalla_tv.VISTAS_LABEL,
        segundos=pantalla_tv.segundos_por_vista(),
        vista_fija=vista,
        v=_version_estaticos()))


@app.get("/api/tv/datos")
def api_tv_datos():
    """Todo lo que muestra la pantalla, en UN pedido.

    REUSA LOS ENDPOINTS QUE YA USA CADA PANTALLA, llamados en proceso con el
    `test_client` (mismo criterio y mismo motivo que `agente.py`): las trampas
    de esquema que documenta CLAUDE.md ya están resueltas ahí, y duplicar esas
    consultas acá garantizaría que en algún momento el televisor muestre un
    número distinto al de la app.

    Un endpoint que todavía calienta contesta 202: acá eso NO es un error, se
    devuelve la sección como `null` y la pantalla sigue mostrando lo último que
    tenía. Una pantalla colgada en la pared no puede quedarse en blanco porque
    el caché se enfrió."""
    if not _tv_autorizado():
        return jsonify({"error": "No autorizado"}), 403
    tambo = _tambo_del_request()

    cli = app.test_client()
    with cli.session_transaction() as s:
        s["usuario"] = "pantalla-tv"
        s["rol"] = "admin"
        s["tambos"] = [tambo]

    def traer(ruta):
        try:
            r = cli.get(f"{ruta}{'&' if '?' in ruta else '?'}tambo={tambo}")
            return r.get_json() if r.status_code == 200 else None
        except Exception:  # noqa: BLE001
            return None

    # Del ordeño en vivo se manda un RESUMEN, no la tabla: `rows` trae una fila
    # por puesto con ~20 columnas y el mismo problema que ya documenta
    # `agente._recortar` — es para dibujar la rotativa, no para leer de lejos.
    ordeno = None
    crudo = traer("/api/ordeno?modo=vivo")
    if crudo:
        cols = crudo.get("columns") or []
        filas = crudo.get("rows") or []
        idx = {c: i for i, c in enumerate(cols)}

        def contar(col, *valores):
            i = idx.get(col)
            return sum(1 for f in filas if i is not None and f[i] in valores) if i is not None else None

        i_kg = idx.get("produccion_kg")
        kg = sum((f[i_kg] or 0) for f in filas) if i_kg is not None else None
        ordeno = {
            "vacas": crudo.get("vacas"),
            "ordenando": crudo.get("ordenando"),
            "en_vivo": crudo.get("en_vivo"),
            "hace": crudo.get("hace"),
            "kg_plataforma": round(kg, 1) if kg is not None else None,
            "apartar": contar("apartar", "Apartar"),
            "no_ordenar": contar("permiso", "NO ordeñar"),
            "en_tratamiento": contar("tratamiento", "Sí"),
        }
    dash = traer("/api/dashboard")
    prod = traer("/api/resumen/produccion")
    # Producción por grupo: se promedia acá (no en el frontend) porque es la
    # MISMA cuenta simple que ya hace `cargarResumenGrupo` en el dashboard,
    # sólo que ahí arma una serie de 30 días y acá alcanza con un ranking
    # (una pantalla de lejos no lee una leyenda de varias líneas).
    grp = traer("/api/resumen/produccion_grupo")
    grupo = None
    if grp:
        detalle = grp.get("detalle") or {}
        cols = detalle.get("columns") or []
        filas = detalle.get("rows") or []
        if "grupo" in cols and "promedio_kg" in cols:
            i_grupo, i_kg = cols.index("grupo"), cols.index("promedio_kg")
            nombres = grp.get("nombres") or {}
            suma, cant = {}, {}
            for f in filas:
                g, kg = f[i_grupo], f[i_kg]
                if kg is None:
                    continue
                suma[g] = suma.get(g, 0) + kg
                cant[g] = cant.get(g, 0) + 1
            ranking = [{"nombre": nombres.get(g, f"Grupo {g}"), "kg": round(suma[g] / cant[g], 1)}
                       for g in (grp.get("grupos") or []) if cant.get(g)]
            ranking.sort(key=lambda x: x["kg"], reverse=True)
            grupo = {"grupos": ranking}
    # `/api/rutina` trae `visitas` (un renglón por ordeño, 300 a 2.400) y
    # `grupos`: se poda con la MISMA función que ya usa el agente, en vez de
    # escribir un segundo recorte que después se desincronice.
    rut = traer("/api/rutina")
    if rut:
        rut = agente._recortar("rutina_dia", rut)
    tab = traer("/api/tablero")

    # Alertas: sólo lo que está FUERA de rango, que es lo único accionable en
    # una pantalla que se mira de lejos.
    # `tarjetas` y `nivel` son los nombres reales que arma `tablero.armar`
    # (verificados en el código, no asumidos): "bien" / "atencion" / "mal" /
    # "sin_dato". Se ordenan los rojos primero: es lo que hay que ver de lejos.
    fuera = []
    for ind in ((tab or {}).get("tarjetas") or []):
        if ind.get("nivel") in ("mal", "atencion") and ind.get("valor") is not None:
            fuera.append({"nombre": ind.get("nombre"), "valor": ind.get("valor"),
                          "unidad": ind.get("unidad"), "nivel": ind.get("nivel"),
                          "decimales": ind.get("decimales"),
                          "viejo": bool(ind.get("viejo")),
                          "detalle": ind.get("detalle")})
    fuera.sort(key=lambda x: 0 if x["nivel"] == "mal" else 1)
    try:
        nov = checklist.novedades(tambo)
        # Las claves reales son tarea/sector/fecha (no viene "dias"), y los días
        # se calculan con el MISMO helper que usa el resumen de WhatsApp, para
        # que la pantalla y el mensaje no puedan decir números distintos.
        abiertas = [{"tarea": f.get("tarea"), "sector": f.get("sector"),
                     "dias": checklist._dias_desde(f["fecha"]) if f.get("fecha") else None}
                    for f in (nov.get("abiertas") or [])]
    except Exception as exc:  # noqa: BLE001
        _registrar("api_tv_datos", exc)
        abiertas = []
    try:
        bit = bitacora.abiertos_por_puesto(tambo)
    except Exception as exc:  # noqa: BLE001
        _registrar("api_tv_datos", exc)
        bit = {}

    return jsonify({
        "tambo": tambo,
        "nombre_tambo": tambos.nombre_de(tambo),
        "ordeno": ordeno,
        "kpis": (dash or {}).get("kpis"),
        "reproduccion": (dash or {}).get("reproduccion"),
        "produccion": prod,
        "grupo": grupo,
        "rutina": rut,
        "alertas": {"tablero": fuera, "checklist": abiertas,
                    "bitacora_puestos": sorted(bit.keys()) if bit else []},
        "segundos": pantalla_tv.segundos_por_vista(),
        "vistas": pantalla_tv.vistas_activas(),
    })


@app.get("/api/iot/pantalla")
def api_iot_pantalla():
    """Estado del gateway IoT para una pantalla externa (ESP32), SIN login --
    un microcontrolador no puede iniciar sesión como un navegador. Público a
    propósito, mismo criterio que /webhook/whatsapp: se expone lo mínimo y
    nada sensible (ni animales, ni plata) -- el mismo estado de la rotativa
    y los mismos sensores que ya muestra el panel de Monitoreo IoT, en un
    JSON chico y plano, fácil de parsear con la poca memoria de un
    microcontrolador."""
    tambo = _tambo_del_request()
    sistema = iot_monitoreo.estado_sistema(tambo)
    lecturas = iot_monitoreo.lecturas_actuales()
    # Los analógicos como siempre (el firmware espera números). Los digitales van aparte, con su texto y su color: no
    # se mezclan para no hacerle mostrar un «1,0» donde ahora dice «ALARMA».
    sensores = {
        s["clave"]: {"valor": s["valor"], "unidad": s["unidad"], "label": s["label"], "sin_datos": s["sin_datos"]}
        for s in lecturas if s["tipo"] == "analogico"
    }
    digitales = {
        s["clave"]: {"label": s["label"], "estado": s["estado"], "zona": s["zona"], "sin_datos": s["sin_datos"]}
        for s in lecturas if s["tipo"] == "digital"
    }
    return jsonify({"estado": sistema["estado"], "desde": sistema["desde"], "sensores": sensores,
                    "digitales": digitales})


_RANGOS_HISTORICO_IOT = {"7d": 7, "15d": 15, "30d": 30, "180d": 180}


@app.get("/api/iot/pantalla/historico")
def api_iot_pantalla_historico():
    """Histórico de UN sensor para el gráfico de la pantalla ESP32 -- mismo
    criterio público que /api/iot/pantalla (un microcontrolador no puede
    iniciar sesión). Ver iot_monitoreo.historico para el agrupado en baldes
    de tiempo (la pantalla no tiene memoria para miles de puntos)."""
    sensor = request.args.get("sensor", "")
    rango = request.args.get("rango", "7d")
    dias = _RANGOS_HISTORICO_IOT.get(rango)
    if dias is None:
        return jsonify({"error": f"Rango inválido: {rango} (opciones: "
                                  f"{', '.join(_RANGOS_HISTORICO_IOT)})"}), 400
    validos = set(iot_monitoreo.sensores_con_ith())
    if sensor not in validos:
        return jsonify({"error": f"Sensor inválido: {sensor}"}), 400
    hasta = datetime.datetime.now()
    desde = hasta - datetime.timedelta(days=dias)
    puntos = iot_monitoreo.historico(sensor, desde.isoformat(), hasta.isoformat())
    return jsonify({"sensor": sensor, "rango": rango, "puntos": puntos})


def _pedido_via_tunel() -> bool:
    """True si el pedido llegó por el túnel de Cloudflare (público, internet)
    en vez de directo por la red del tambo. Cloudflared agrega
    CF-Connecting-IP con la IP real del visitante cuando reenvía tráfico del
    túnel; un pedido que entra directo a esta PC por la LAN (como el de la
    pantalla ESP32) nunca trae ese header."""
    return bool(request.headers.get("CF-Connecting-IP"))


@app.get("/api/iot/pantalla/io")
def api_iot_pantalla_io():
    """Estado de las primeras 8 entradas + 8 salidas del M300 (la pantalla ESP32 no tiene lugar para más) para la pestaña
    Actuadores -- mismo criterio público que /api/iot/pantalla (de solo lectura, sin nada sensible)."""
    return jsonify(iot_monitoreo.panel_io(maximo=iot_monitoreo.MAXIMO_PANTALLA_ESP32))


@app.get("/api/iot/pantalla/tarjetas")
def api_iot_pantalla_tarjetas():
    """Lo que dibuja la pantalla ESP32: las mismas tarjetas de «Monitoreo IoT» (ver `iot_pantalla`) y las salidas configuradas.
    Mismo criterio público que /api/iot/pantalla: de solo lectura y sin nada sensible."""
    sistema = iot_monitoreo.estado_sistema(_tambo_del_request())
    return jsonify({"estado": sistema["estado"], "desde": iot_pantalla.fecha_hora(sistema["desde"]), **iot_pantalla.tarjetas()})


@app.post("/api/iot/pantalla/actuador")
def api_iot_pantalla_actuador():
    """Pulso manual de un actuador (salida del M300) pedido desde la
    pantalla ESP32. A DIFERENCIA de /api/iot/pantalla e /historico (solo
    lectura, público a propósito), esto ACTIVA un equipo real -- se bloquea
    todo pedido que llegue por el túnel de Cloudflare (internet) y solo se
    acepta el que entra directo por la red del tambo, donde vive la
    pantalla. Ver iot_monitoreo.probar_salida: esto solo ENCOLA el pulso,
    lo ejecuta iot_lavado.py (dueño único de la conexión Modbus al M300).
    Una salida que el lavado o la voz tienen prendida no se pulsa (409): el
    apagado del final del pulso la cortaría."""
    if _pedido_via_tunel():
        return jsonify({"error": "No se puede activar un actuador desde fuera de la red del tambo"}), 403
    datos = request.get_json(silent=True) or {}
    canal = datos.get("canal", "")
    try:
        iot_monitoreo.probar_salida(canal)
    except ValueError:
        return jsonify({"error": f"Canal inválido: {canal}"}), 400
    except iot_monitoreo.SalidaOcupada as e:
        return jsonify({"error": str(e)}), 409
    return jsonify({"encolado": True, "canal": canal}), 202


@app.get("/api/iot/pantalla/lavado")
def api_iot_pantalla_lavado():
    """Historial de ciclos de lavado/barrido de la rotativa (contactos DI,
    ver ciclos_lavado) MÁS el estado del programa automático en curso (ver
    lavado_programa.estado) -- todo para la pestaña Lavado Automático de la
    pantalla ESP32. Mismo criterio público que el resto de /api/iot/pantalla*
    para la parte de lectura."""
    return jsonify({"ciclos": iot_monitoreo.ciclos_lavado(), "programa": lavado_programa.estado()})


@app.post("/api/iot/pantalla/lavado/iniciar")
def api_iot_pantalla_lavado_iniciar():
    """Arranca el programa de lavado automático (ver lavado_programa.py) --
    ACTIVA relés reales, mismo criterio de seguridad que /actuador: se
    bloquea todo pedido que llegue por el túnel de Cloudflare."""
    if _pedido_via_tunel():
        return jsonify({"error": "No se puede iniciar un lavado desde fuera de la red del tambo"}), 403
    if not lavado_programa.solicitar_inicio():
        return jsonify({"error": "No hay etapas configuradas, o ya hay un lavado en curso."}), 400
    return jsonify({"ok": True}), 202


@app.post("/api/iot/pantalla/lavado/cancelar")
def api_iot_pantalla_lavado_cancelar():
    """Corta el programa de lavado automático en curso (apaga los relés de
    la etapa activa). Mismo criterio de seguridad que /actuador e /iniciar."""
    if _pedido_via_tunel():
        return jsonify({"error": "No se puede cancelar un lavado desde fuera de la red del tambo"}), 403
    lavado_programa.solicitar_cancelacion()
    return jsonify({"ok": True}), 202


def _vigilat_situacion() -> dict:
    """La luz de Vigilat (verde, roja, apagado, detenido). Solo lee: si Vigilat nunca corrió no crea su base."""
    cfg, _problema = vigilat_config.leer()
    estado = vigilat_estado.Estado() if os.path.exists(vigilante_estado.RUTA_DB) else None
    return vigilat_motor.situacion(cfg, estado)


@app.get("/api/iot/pantalla/vigilat")
def api_iot_pantalla_vigilat():
    """La luz de Vigilat y los avisos que esperan confirmación, para la pantalla táctil. A diferencia del resto de la
    lectura de la pantalla, los textos de los avisos pueden nombrar vacas: **solo desde la red del tambo**."""
    if _pedido_via_tunel():
        return jsonify({"error": "Los avisos solo se ven desde la red del tambo"}), 403
    return jsonify(iot_pantalla.vigilat(_vigilat_situacion()))


@app.post("/api/iot/pantalla/vigilat/confirmar")
def api_iot_pantalla_vigilat_confirmar():
    """«Confirmo que lo vi», tocado en la pantalla táctil. Mismo criterio que los actuadores: solo desde la red del
    tambo. Queda anotado como confirmado desde la pantalla (la pantalla no sabe quién la tocó)."""
    if _pedido_via_tunel():
        return jsonify({"error": "No se puede confirmar desde fuera de la red del tambo"}), 403
    numero = (request.get_json(silent=True) or {}).get("id")
    if isinstance(numero, bool) or not isinstance(numero, int) or not 0 < numero < 2 ** 53:
        return jsonify({"error": "Falta el número del aviso"}), 400
    if not os.path.exists(vigilante_estado.RUTA_DB):
        return jsonify({"error": "Ese aviso no existe"}), 404
    if not vigilat_motor.confirmar(vigilat_estado.Estado(), numero, "Pantalla del tambo", "pantalla táctil"):
        return jsonify({"error": "Ese aviso ya no espera confirmación"}), 409
    return jsonify({"ok": True})


@app.get("/api/iot/pantalla/firmware")
def api_iot_pantalla_firmware():
    """La pantalla táctil pregunta si hay un programa nuevo y de paso cuenta cuál tiene (ver `pantalla_firmware`).
    **Solo desde la red del tambo**: lo que se ofrece lleva adentro la clave del WiFi."""
    if _pedido_via_tunel():
        return jsonify({"error": "La pantalla se actualiza solo desde la red del tambo"}), 403
    try:
        pantalla_firmware.anotar_consulta(request.remote_addr, request.args)
    except OSError:
        app.logger.exception("No se pudo anotar la consulta de la pantalla")
    return jsonify(pantalla_firmware.oferta())


@app.get("/api/iot/pantalla/firmware/archivo")
def api_iot_pantalla_firmware_archivo():
    """El programa publicado, para que la pantalla lo baje. Mismo criterio: solo desde la red del tambo."""
    if _pedido_via_tunel():
        return jsonify({"error": "La pantalla se actualiza solo desde la red del tambo"}), 403
    ruta = pantalla_firmware.archivo_publicado(request.args.get("publicacion", ""))
    if not ruta:
        return jsonify({"error": "Esa publicación ya no está"}), 404
    return send_file(ruta, mimetype="application/octet-stream", conditional=False)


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


def _ejecutar_comando_voz(interpretado: dict) -> str:
    """Dispara la acción reconocida y devuelve el texto de confirmación a
    sintetizar. Nunca toca Modbus directo -- solo encola pedidos, mismo
    criterio que el resto de /api/iot/pantalla*.

    Las confirmaciones van en presente ("Arrancando el lavado"), no en
    pasado ("Lavado iniciado"), justamente porque acá solo se ENCOLA: quien
    prende el relé de verdad es iot_lavado.py, en su ciclo de 3s. Si ese
    proceso no está corriendo, un "Lavado iniciado" sería mentira lisa y
    llana; "Arrancando" es lo que efectivamente pasó de este lado."""
    tipo = interpretado.get("tipo")
    if tipo == "lavado_iniciar":
        if lavado_programa.solicitar_inicio():
            return "Arrancando el lavado"
        return "No puedo, revisá si ya hay un lavado en curso o si falta configurar las etapas"
    if tipo == "lavado_cancelar":
        lavado_programa.solicitar_cancelacion()
        return "Cancelando el lavado"
    if tipo == "actuador":
        clave, prender = interpretado["clave"], interpretado["prender"]
        nombre = iot_canales.nombres().get(clave, clave)
        if prender:
            ok = voz_comandos.solicitar_encendido(clave)
        else:
            ok = voz_comandos.solicitar_apagado(clave)
        if ok:
            # Verbo en vez de adjetivo a propósito: el nombre lo escribe el
            # tambo como texto libre (⚙ Configuración › 🔌 Entradas/Salidas)
            # y no hay forma de saber su género ("Bomba de Agua" es
            # femenino, "Compresor" no) -- "encendida/apagada" quedaría mal
            # con la mitad de los nombres posibles. "Prendiendo/Apagando" no
            # necesita concordancia.
            return f"{'Prendiendo' if prender else 'Apagando'} {nombre}"
        return "No puedo, hay un lavado en curso"
    if tipo == "consulta_lavado":
        return _texto_estado_lavado()
    if tipo == "consulta_actuadores":
        return _texto_actuadores_prendidos()
    return "No entendí, repetí"


def _texto_estado_lavado() -> str:
    """Respuesta hablada de "¿cómo va el lavado?" -- solo lectura."""
    est = lavado_programa.estado()
    if est.get("activo"):
        return (f"Lavado en curso, etapa {est['etapa_actual'] + 1} "
                f"de {est['etapas_total']}, {int(est.get('progreso_pct', 0))} por ciento")
    configuradas = est.get("etapas_configuradas", 0)
    if configuradas:
        return f"No hay lavado en curso. Hay {configuradas} etapas configuradas"
    return "No hay lavado en curso, y todavía no hay etapas configuradas"


def _texto_actuadores_prendidos() -> str:
    """Respuesta hablada de "¿qué está prendido?" -- solo lectura.

    Redactado para que el sujeto gramatical sea "actuador" y no el nombre
    que cargó el tambo: los nombres son texto libre y no se les puede saber
    el género (ver la nota de "Prendiendo/Apagando" más arriba)."""
    sostenidos = voz_comandos.estado()
    if not sostenidos:
        return "No hay ningún actuador prendido"
    nombres_cfg = iot_canales.nombres()
    nombres = [nombres_cfg.get(c, c) for c in sorted(sostenidos)]
    listado = nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]
    cantidad = "uno" if len(nombres) == 1 else str(len(nombres))
    return f"Hay {cantidad} en marcha: {listado}"


@app.post("/api/iot/pantalla/voz")
def api_iot_pantalla_voz():
    """Comando de voz "Jarvis" pedido desde la pantalla ESP32: recibe el
    audio grabado DESPUÉS de la wake word (WAV, 16kHz mono), lo transcribe,
    lo interpreta (voz_comandos.interpretar) y devuelve un WAV con la
    confirmación hablada para que la pantalla lo reproduzca por su
    parlante. También lo usa el botón de voz de la web (ver el push-to-talk
    en index.html), que manda el mismo WAV.

    SEGURIDAD -- dos capas distintas para los pedidos que llegan por el
    túnel de Cloudflare (o sea, desde internet):

    1. Hay que tener sesión iniciada. Antes este endpoint rechazaba ENTERO
       cualquier pedido del túnel, así que un anónimo nunca llegaba a
       gastar nada. Ahora que se atienden consultas desde afuera, sin este
       chequeo cualquiera podría hacer transcribir audio (Vosk) y levantar
       un PowerShell de síntesis por pedido, en una PC que ya anda justa de
       RAM. La pantalla ESP32 no puede iniciar sesión, pero tampoco lo
       necesita: entra por la LAN, no por el túnel.
    2. Aunque haya sesión, solo se atienden los comandos que NO arrancan
       equipos (voz_comandos.TIPOS_SEGUROS_REMOTO: consultas, cancelar y
       "no entendí"). Es lista blanca: un tipo nuevo que no se clasifique
       queda bloqueado desde afuera por omisión."""
    via_tunel = _pedido_via_tunel()
    if via_tunel and "usuario" not in session:
        return jsonify({"error": "Iniciá sesión para usar comandos de voz"}), 401
    if via_tunel and session.get("rol") in _NIVELES_RESTRINGIDOS:
        return jsonify({"error": _NIVELES_RESTRINGIDOS[session["rol"]][2]}), 403
    if via_tunel and not _ve_la_instalacion():
        return jsonify({"error": "Los comandos de voz son del tambo de la instalación."}), 403
    audio = request.get_data()
    try:
        texto = voz_stt.transcribir(audio)
    except Exception:  # noqa: BLE001
        # Un WAV vacío/truncado/corrupto -- lo más previsible que puede
        # pasar viniendo de un micrófono por WiFi en un tambo -- hace que
        # wave.open() (adentro de transcribir) tire wave.Error/EOFError.
        # Para quien habló eso es EXACTAMENTE el mismo evento que "no
        # entendí" (habló y no pasó nada), así que se trata igual: no se
        # toca ningún relé y se contesta con la misma confirmación hablada
        # del caso "desconocido". Se responde 200 con un WAV real a
        # propósito, no 400: la pantalla solo sabe reproducir lo que le
        # llega, un código de error HTTP se traduce en silencio para el
        # operario, que es justo lo que se quiere evitar. El error de
        # verdad queda en el log del servidor para poder diagnosticarlo.
        app.logger.exception("voz_stt.transcribir() falló (audio inválido o corrupto)")
        interpretado = {"tipo": "desconocido"}
    else:
        interpretado = voz_comandos.interpretar(texto)
        # QUÉ se escuchó, no solo qué se decidió: sin esto, un "No entendí"
        # es un callejón sin salida -- no distingue "el audio llegó cortado"
        # de "se transcribió bien pero la frase no está en el vocabulario",
        # que se arreglan de formas totalmente distintas.
        app.logger.warning("voz: %d bytes -> transcripto %r -> %r",
                           len(audio), texto, interpretado)

    # El rechazo va ANTES de ejecutar nada: el único camino que llega a
    # _ejecutar_comando_voz es el `else`.
    if via_tunel and not voz_comandos.es_seguro_remoto(interpretado.get("tipo")):
        app.logger.warning("voz: comando %r rechazado por venir de fuera de la red del tambo "
                           "(usuario %r)", interpretado.get("tipo"), session.get("usuario"))
        confirmacion = "Eso no lo puedo hacer desde fuera del tambo"
    else:
        confirmacion = _ejecutar_comando_voz(interpretado)
    try:
        wav = voz_sintesis.sintetizar_wav(confirmacion)
    except Exception:  # noqa: BLE001
        # La síntesis corre PowerShell con check=True y timeout=15: si falla
        # (voz no instalada, PowerShell bloqueado, la PC clavada), esto pasa
        # DESPUÉS de haber encolado el comando. Sin este try, el pedido moría
        # en un 500 y en el log quedaba un stack trace de subprocess sin
        # ninguna pista de que un relé quedó pedido y el operario no escuchó
        # nada -- que es lo peligroso del caso. No hay forma de devolver
        # audio si justamente falló el audio; se contesta un 503 limpio (la
        # pantalla ya sabe seguir de largo cuando el POST no le trae nada,
        # ver el spec) y el aviso queda fuerte del lado del servidor.
        app.logger.exception(
            "voz_sintesis.sintetizar_wav() falló: el comando de voz YA SE EJECUTÓ "
            "(%s) y se respondió %r, pero la pantalla NO va a reproducir nada. "
            "El operario puede creer que no pasó nada mientras el pedido quedó encolado.",
            interpretado, confirmacion)
        return jsonify({"error": "No se pudo sintetizar la confirmación hablada",
                        "confirmacion": confirmacion}), 503
    return Response(wav, mimetype="audio/wav")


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


@app.get("/api/iot/conexion")
@auth.requiere_rol("admin")
def api_iot_conexion_listar():
    return jsonify(iot_conexion.config())


@app.post("/api/iot/conexion")
@auth.requiere_rol("admin")
def api_iot_conexion_guardar():
    datos = request.json or {}
    try:
        iot_conexion.guardar(datos.get("host"), datos.get("port"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.get("/api/tv/config")
@auth.requiere_rol("admin")
def api_tv_config():
    """Datos de ⚙ Configuración › 📺 Modo televisor: la URL para cargar en la
    pantalla, cada cuánto rota y qué vistas muestra.

    Devuelve el token entero porque es lo que hay que copiar a la pantalla, y
    esta ruta ya exige rol admin -- quien la ve podía ver los mismos datos."""
    return jsonify({
        "url": url_for("pantalla_tv_vista", _external=True,
                       token=pantalla_tv.token(), tambo=_tambo_del_request()),
        "segundos": pantalla_tv.segundos_por_vista(),
        "vistas_activas": pantalla_tv.vistas_activas(),
        "vistas": [{"clave": c, "label": pantalla_tv.VISTAS_LABEL[c]}
                   for c in pantalla_tv.VISTAS],
        "cast_app_id": pantalla_tv.CAST_APP_ID,
        "secciones": pantalla_tv.secciones(),
    })


@app.post("/api/tv/config")
@auth.requiere_rol("admin")
def api_tv_config_guardar():
    cuerpo = request.json or {}
    if cuerpo.get("rotar_token"):
        pantalla_tv.rotar()      # la pantalla que estaba andando deja de andar
    try:
        pantalla_tv.guardar_preferencias(segundos=cuerpo.get("segundos"),
                                         vistas=cuerpo.get("vistas"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.post("/api/tv/secciones/<int:indice>")
@auth.requiere_rol("admin")
def api_tv_seccion_guardar(indice):
    """Guarda el nombre y/o la ronda de UNA de las 5 secciones de Cast
    (⚙ Configuración › Modo televisor). Ver `pantalla_tv.guardar_seccion`."""
    cuerpo = request.json or {}
    try:
        pantalla_tv.guardar_seccion(indice, nombre=cuerpo.get("nombre"), pasos=cuerpo.get("pasos"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.post("/api/tv/secciones/<int:indice>/dispositivo")
@auth.requiere_rol("admin")
def api_tv_seccion_dispositivo(indice):
    """El sender anota acá el nombre del Chromecast al que se conectó, para
    recordárselo la próxima vez (ver el docstring de
    `pantalla_tv.guardar_dispositivo_seccion` — no evita el selector nativo,
    solo dice cuál tocar)."""
    cuerpo = request.json or {}
    try:
        pantalla_tv.guardar_dispositivo_seccion(indice, cuerpo.get("nombre"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.get("/api/iot/canales")
@auth.requiere_rol("admin")
def api_iot_canales_listar():
    """Nombres (custom o genérico) de los canales del M300 —hasta 32 entradas digitales, 32 analógicas y 32 salidas, cada
    una con su número— para el editor de ⚙ Configuración › 🔌 Entradas/Salidas."""
    custom = iot_canales.nombres()

    def grupo(claves):
        return [{"clave": c, "numero": i, "default": iot_canales.generico(c), "nombre": custom.get(c, iot_canales.generico(c))}
                for i, c in enumerate(claves, 1)]
    return jsonify({"digitales": grupo(iot_canales.ENTRADAS_DIGITALES), "analogicas": grupo(iot_canales.ENTRADAS_ANALOGICAS),
                    "salidas": grupo(iot_canales.SALIDAS)})


@app.post("/api/iot/canales")
@auth.requiere_rol("admin")
def api_iot_canales_guardar():
    nombres = (request.json or {}).get("nombres")
    if not isinstance(nombres, dict):
        return jsonify({"error": "Formato inválido."}), 400
    try:
        iot_canales.guardar(nombres)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.get("/api/iot/mapa")
@auth.requiere_rol("admin")
def api_iot_mapa_listar():
    """Dónde está cada entrada digital y cada salida del equipo Modbus principal (función, dirección, unit ID, contacto
    invertido, pulso): el valor que se usa hoy, el de fábrica y si el tambo lo cambió. Para ⚙ Configuración › 🔌 Entradas/Salidas."""
    nombres = iot_canales.nombres()
    cambios = iot_mapa.cambios()

    def filas(grupo, efectivas, de_fabrica, cambiadas):
        return [{"clave": c, "numero": iot_canales.numero(c), "nombre": nombres.get(c, iot_canales.generico(c)),
                 **efectivas[c], "defecto": de_fabrica(c), "modificada": c in cambiadas} for c in grupo]
    return jsonify({"funciones": list(iot_mapa.FUNCIONES_ENTRADA), "pulso_max_s": iot_mapa.PULSO_MAX_S,
                    "entradas": filas(iot_canales.ENTRADAS_DIGITALES, iot_mapa.entradas(), iot_mapa.de_fabrica_entrada,
                                      cambios["entradas"]),
                    "salidas": filas(iot_canales.SALIDAS, iot_mapa.salidas(), iot_mapa.de_fabrica_salida,
                                     cambios["salidas"])})


@app.post("/api/iot/mapa")
@auth.requiere_rol("admin")
def api_iot_mapa_guardar():
    """Reemplaza el mapa guardado. Lo toma iot_lavado.py en su próximo ciclo, sin reiniciar."""
    cuerpo = request.json or {}
    entradas, salidas = cuerpo.get("entradas") or {}, cuerpo.get("salidas") or {}
    if not isinstance(entradas, dict) or not isinstance(salidas, dict):
        return jsonify({"error": "Formato inválido."}), 400
    try:
        iot_mapa.guardar(entradas, salidas)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.post("/api/iot/mapa/probar")
@auth.requiere_rol("admin")
def api_iot_mapa_probar():
    """Pulso de prueba de una salida del M300 (botón «Probar» de ⚙ Configuración › 🔌 Entradas/Salidas). Activa un equipo
    real, así que vale la misma regla que el botón de la pantalla ESP32: nada que llegue por el túnel de Cloudflare. Solo
    ENCOLA el pulso (lo ejecuta iot_lavado.py); el resultado se consulta con GET /api/iot/mapa/probar/<id>."""
    if _pedido_via_tunel():
        return jsonify({"error": "Por seguridad, las salidas solo se prueban desde la red del tambo (http://192.168.1.200:5310), "
                                 "no por www.analiticastambo.com."}), 403
    canal = (request.get_json(silent=True) or {}).get("canal", "")
    try:
        pedido = iot_monitoreo.probar_salida(canal)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except iot_monitoreo.SalidaOcupada as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify({"ok": True, "pedido": pedido, "pulso_s": iot_mapa.salida(canal)["pulso_s"]})


@app.get("/api/iot/mapa/probar/<int:pedido>")
@auth.requiere_rol("admin")
def api_iot_mapa_probar_resultado(pedido):
    """Cómo salió un pulso de prueba: `ejecutado` False hasta que iot_lavado.py lo toma (ciclo de ~3 s)."""
    resultado = iot_monitoreo.resultado_pulso(pedido)
    if resultado is None:
        return jsonify({"error": "No existe ese pedido."}), 404
    return jsonify(resultado)


@app.delete("/api/iot/mapa/probar/<int:pedido>")
@auth.requiere_rol("admin")
def api_iot_mapa_probar_cancelar(pedido):
    """Retira un pulso de prueba que el gateway todavía no tomó (no se dispara después, cuando vuelva)."""
    return jsonify({"cancelado": iot_monitoreo.cancelar_pulso(pedido)})


@app.get("/api/iot/analogicas")
@auth.requiere_rol("admin")
def api_iot_analogicas_listar():
    """Entradas analógicas (4-20 mA) del M300: asignación a un sensor del panel, escala y lectura en vivo, para
    ⚙ Configuración › 🔌 Entradas/Salidas. La lectura la hace iot_lavado.py; acá solo se ve lo último que dejó."""
    return jsonify(iot_monitoreo.panel_analogicas())


@app.get("/api/iot/sensores")
@auth.requiere_rol("admin")
def api_iot_sensores_listar():
    """El catálogo de sensores del Monitoreo IoT (analógicos y digitales) para el editor de ⚙ Configuración › 🔌 Entradas/
    Salidas, con las entradas digitales del gateway que se les pueden asignar y cuáles están en uso por un analógico."""
    custom = iot_canales.nombres()
    entradas = [{"clave": clave, "numero": i, "label": custom.get(clave, label)}
                for i, (clave, label) in enumerate(iot_monitoreo.ENTRADAS_PANEL, 1)]
    for o in iot_origenes.cargar():     # las entradas digitales de cada origen HTTP: `<id>.<canal>`, sin número de borne
        entradas += [{"clave": iot_origenes.canal_global(o["id"], c["clave"]), "numero": None,
                      "label": f"{o['nombre']} · {c['nombre'] or c['clave']}", "origen": o["id"],
                      "origen_nombre": o["nombre"]}
                     for c in o["canales"] if c["grupo"] == "entrada_digital"]
    # sensor -> nombre del origen que lo alimenta: la pantalla lo muestra como «asignado en …» y no deja borrarlo
    en_origen = {c["sensor"]: o["nombre"] for o in iot_origenes.cargar() for c in o["canales"] if c["sensor"]}
    return jsonify({"sensores": iot_sensores.cargar(), "entradas": entradas, "asignados_origen": en_origen,
                    "asignados": sorted({c["sensor"] for c in iot_analogicas.cargar().values() if c.get("sensor")})})


@app.post("/api/iot/sensores")
@auth.requiere_rol("admin")
def api_iot_sensores_guardar():
    lista = (request.json or {}).get("sensores")
    if not isinstance(lista, list):
        return jsonify({"error": "Formato inválido."}), 400
    en_uso = {c["sensor"] for c in iot_analogicas.cargar().values() if c.get("sensor")} | iot_origenes.sensores_asignados()
    try:
        iot_sensores.guardar(lista, en_uso)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.get("/api/iot/vumetros")
@auth.requiere_rol("admin")
def api_iot_vumetros_listar():
    """Estilo (digital o analógico), escala y zonas de color de cada sensor del panel IoT, para el editor de
    ⚙ Configuración › 🔌 Entradas/Salidas."""
    return jsonify({"sensores": iot_monitoreo.sensores_para_vumetros()})


@app.post("/api/iot/vumetros")
@auth.requiere_rol("admin")
def api_iot_vumetros_guardar():
    sensores = (request.json or {}).get("sensores")
    if not isinstance(sensores, dict):
        return jsonify({"error": "Formato inválido."}), 400
    try:
        iot_vumetros.guardar(sensores, set(iot_monitoreo.sensores_con_ith()))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.get("/api/iot/historial")
@auth.requiere_rol("admin")
def api_iot_historial():
    """Historial de UN sensor para la ventana que se abre al hacer clic en su tarjeta (Monitoreo IoT): día, semana,
    mes o año, agrupado en la base. Trae también cómo se dibuja el sensor (estilo, escala y límites) para pintar las
    zonas de color de fondo. (Distinto de /api/iot/pantalla/historico, que es público y es de la pantalla ESP32.)"""
    sensor = request.args.get("sensor", "")
    rango = request.args.get("rango", "dia")
    digital = next((s for s in iot_sensores.digitales() if s["clave"] == sensor), None)
    if digital:
        try:
            datos = iot_monitoreo.historial_digital(digital, rango)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({**datos, "label": digital["label"], "texto_activo": digital["texto_activo"],
                        "texto_inactivo": digital["texto_inactivo"], "color_activo": digital["color_activo"],
                        "color_inactivo": digital["color_inactivo"], "rol": digital["rol"],
                        "con_entrada": bool(digital["entrada"])})
    if sensor not in iot_monitoreo.sensores_con_ith():
        return jsonify({"error": f"Sensor inválido: {sensor}"}), 400
    try:
        datos = iot_monitoreo.historial(sensor, rango)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    ficha = next(s for s in iot_monitoreo.sensores_para_vumetros() if s["clave"] == sensor)
    return jsonify({**datos, "label": ficha["label"], "unidad": ficha["unidad"], "estilo": ficha["estilo"],
                    "escala": {"min": ficha["escala_defecto"]["min"] if ficha["min"] is None else ficha["min"],
                               "max": ficha["escala_defecto"]["max"] if ficha["max"] is None else ficha["max"]},
                    "limites": {k: ficha[k] for k in iot_vumetros.LIMITES}})


@app.post("/api/iot/analogicas")
@auth.requiere_rol("admin")
def api_iot_analogicas_guardar():
    canales = (request.json or {}).get("canales")
    if not isinstance(canales, dict):
        return jsonify({"error": "Formato inválido."}), 400
    # Un sensor que ya lee de un canal de un origen HTTP no se puede asignar también a una entrada del M300 (los dos
    # escribirían en el mismo sensor): se lo saca de los asignables y `iot_analogicas.guardar` lo rechaza como siempre.
    ocupados = iot_origenes.sensores_asignados()
    asignables = {c: v for c, v in iot_monitoreo.sensores_asignables().items() if c not in ocupados}
    try:
        iot_analogicas.guardar(canales, asignables)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


# --- Orígenes HTTP de datos (ESP32 / ChirpStack) ----------------------------
# Un equipo dentro del tambo que MANDA lecturas por HTTP (en vez de que LactIA las lea por Modbus). La lógica está en
# `iot_origenes` (qué orígenes y canales hay, y su token) e `iot_ingreso` (qué se escribe). Acá solo el cable: autenticar y
# traducir a HTTP.
_INGRESO_MAX_BYTES = 65_536
_INGRESO_NO_AUTORIZADO = ({"error": "Token inválido."}, 403)       # el MISMO cuerpo para token malo, sin token u origen inexistente


def _ip_para_el_bloqueo() -> str:
    """La IP del que llama. CF-Connecting-IP y X-Forwarded-For los pone cualquiera, así que solo se creen cuando la conexión viene
    del túnel de Cloudflare (que corre en esta misma PC); un equipo de la red del tambo se identifica por la IP de su conexión."""
    if request.remote_addr in ("127.0.0.1", "::1"):
        return auth.ip_cliente()
    return request.remote_addr or "desconocida"


def _autenticar_ingreso(origen_id):
    """Todo lo que un pedido de un equipo tiene que pasar ANTES de que se mire su cuerpo: el bloqueo por IP, el token (cabecera
    `X-Token`; `?token=` solo si el formato es `chirpstack`, cuyo servidor puede no dejar poner cabeceras propias) y el mismo 403
    para token malo, sin token, origen inexistente u origen Modbus. Devuelve (origen, None) o (None, respuesta_de_rechazo)."""
    origen = iot_origenes.obtener(origen_id)
    # Contador propio (una tupla: el login usa texto y no puede llenarlo) por IP y por «balde» del id: un servidor LoRaWAN que
    # atiende varios orígenes es una sola IP, y un token viejo en uno no debe frenar a los otros. El balde sale del id PEDIDO,
    # exista o no (un origen inexistente se comporta igual que uno real: si no, probando ids se vería cuáles existen) y son
    # solo 64 por IP (probar miles de ids no agranda la tabla sin límite).
    clave_intentos = ("iot", _ip_para_el_bloqueo(), zlib.crc32(origen_id.encode("utf-8")) % 64)
    if auth.login_bloqueado(clave_intentos):
        return None, (jsonify({"error": "Demasiados intentos con un token incorrecto. Esperá unos minutos."}), 429)
    candidato = request.headers.get("X-Token", "").strip()
    if not candidato and origen is not None and origen.get("formato") == "chirpstack":
        candidato = request.args.get("token", "").strip()
    if not iot_origenes.token_valido(origen_id, candidato):
        auth.registrar_intento_fallido(clave_intentos)
        cuerpo, codigo = _INGRESO_NO_AUTORIZADO
        return None, (jsonify(cuerpo), codigo)
    auth.limpiar_intentos(clave_intentos)
    return origen, None


@app.post("/api/iot/ingreso/<origen_id>")
def api_iot_ingreso(origen_id):
    """Recibe lecturas de un origen. Autoriza SOLO con el token del origen (ver `_autenticar_ingreso`). El token no se loguea ni
    se devuelve."""
    from werkzeug.exceptions import RequestEntityTooLarge
    origen, rechazo = _autenticar_ingreso(origen_id)
    if rechazo:
        return rechazo
    request.max_content_length = _INGRESO_MAX_BYTES    # también corta un cuerpo sin Content-Length (chunked)
    if (request.content_length or 0) > _INGRESO_MAX_BYTES:
        return jsonify({"error": "El pedido es demasiado grande."}), 413
    try:
        cuerpo = request.get_json(force=True, silent=True)       # un ESP32 a veces no manda el Content-Type
    except RequestEntityTooLarge:
        return jsonify({"error": "El pedido es demasiado grande."}), 413
    except RecursionError:                                        # «[[[[…» miles de veces: json no lo atrapa como error de formato
        cuerpo = None
    try:
        if not isinstance(cuerpo, dict):
            texto = "El cuerpo tiene que ser un objeto JSON."
            iot_ingreso.anotar_error(origen_id, texto)
            return jsonify({"error": texto}), 400
        r = iot_ingreso.recibir(origen_id, cuerpo, request.args.get("event"))      # un cuerpo mal formado ya deja su error anotado
    except iot_ingreso.IngresoError as exc:
        return jsonify({"error": str(exc)}), 400
    except sqlite3.OperationalError:                              # iot_lavado tiene la base tomada: el equipo reintenta
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    return jsonify({"ok": True, **r})


@app.get("/api/iot/ingreso/<origen_id>/ordenes")
def api_iot_ingreso_ordenes(origen_id):
    """El equipo consulta sus órdenes pendientes (ver `iot_ordenes`): cada una se entrega UNA sola vez y nunca vencida."""
    origen, rechazo = _autenticar_ingreso(origen_id)
    if rechazo:
        return rechazo
    try:
        return jsonify({"ordenes": iot_ordenes.entregar(origen_id)})
    except iot_ordenes.OrdenError as exc:
        return jsonify({"error": str(exc)}), exc.codigo
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503


@app.post("/api/iot/ingreso/<origen_id>/ordenes/<orden>/ok")
def api_iot_ingreso_orden_ok(origen_id, orden):
    """El equipo confirma que ejecutó una orden (cuerpo vacío) o que no pudo (`{"error": "…"}`)."""
    from werkzeug.exceptions import RequestEntityTooLarge
    origen, rechazo = _autenticar_ingreso(origen_id)
    if rechazo:
        return rechazo
    request.max_content_length = _INGRESO_MAX_BYTES
    if (request.content_length or 0) > _INGRESO_MAX_BYTES:
        return jsonify({"error": "El pedido es demasiado grande."}), 413
    try:
        crudo = request.get_data()
        cuerpo = request.get_json(force=True, silent=True) if crudo.strip() else {}
    except RequestEntityTooLarge:
        return jsonify({"error": "El pedido es demasiado grande."}), 413
    except RecursionError:
        cuerpo = None
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El cuerpo tiene que estar vacío o ser un objeto JSON (con «error» si no pudo ejecutarla)."}), 400
    try:
        try:
            numero = int(orden)
        except ValueError:
            raise iot_ordenes.OrdenError("El número de orden tiene que ser un entero.", 400) from None
        r = iot_ordenes.confirmar(origen_id, numero, cuerpo.get("error"))
    except iot_ordenes.OrdenError as exc:
        return jsonify({"error": str(exc)}), exc.codigo
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    return jsonify({"ok": True, "estado": r["estado"]})


# --- IA: análisis con inteligencia artificial (⚙ Configuración › 🧠 IA) -----------------------------------------------------
# Qué análisis están encendidos y sus parámetros: `ia_analiticas`. Lo que mide el equipo de visión del tambo: `ia_eventos`. El
# equipo (una Jetson, con su propio proyecto) MANDA lo que mide por HTTP, como los orígenes IoT, y le pregunta a LactIA qué
# análisis tiene encendidos. Sin sesión, pero NO abierto: exige la clave de ESE tambo (cabecera `X-Token`, que se genera en la
# pantalla y se ve una sola vez).
_IA_MAX_BYTES = 262_144       # 200 eventos con sus datos


def _autenticar_equipo_ia(tambo: str):
    """Lo que un pedido del equipo de visión pasa ANTES de que se mire su cuerpo: el bloqueo por IP y la clave del tambo. El mismo
    403 para clave mala, sin clave, tambo que no existe, dado de baja o borrado (no se distingue cuáles hay). Devuelve None si
    pasa, o la respuesta de rechazo."""
    clave_intentos = ("ia", _ip_para_el_bloqueo(), zlib.crc32(tambo.encode("utf-8")) % 64)
    if auth.login_bloqueado(clave_intentos):
        return jsonify({"error": "Demasiados intentos con una clave incorrecta. Esperá unos minutos."}), 429
    candidato = request.headers.get("X-Token", "").strip()
    if not (tambos.activo(tambo) and ia_analiticas.clave_valida(tambo, candidato)):
        auth.registrar_intento_fallido(clave_intentos)
        cuerpo, codigo = _INGRESO_NO_AUTORIZADO
        return jsonify(cuerpo), codigo
    auth.limpiar_intentos(clave_intentos)
    return None


def _ia_anotar(tambo: str, texto: str | None = None) -> None:
    """Anota que el equipo habló (y lo que salió mal) para la pantalla. Con la base ocupada no se anota: el equipo reintenta."""
    try:
        ia_eventos.anotar_contacto(tambo, error=texto)
    except sqlite3.OperationalError:
        pass


@app.post("/api/ia/ingreso/<tambo>")
def api_ia_ingreso(tambo):
    """El equipo de visión manda lo que midió (el formato está en `ia_eventos`). Autoriza SOLO con la clave del tambo. La clave no
    se loguea ni se devuelve. Un evento malo no tira a los demás: la respuesta dice cuáles se rechazaron."""
    from werkzeug.exceptions import RequestEntityTooLarge
    rechazo = _autenticar_equipo_ia(tambo)
    if rechazo:
        return rechazo
    request.max_content_length = _IA_MAX_BYTES        # también corta un cuerpo sin Content-Length (chunked)
    demasiado = "El pedido es demasiado grande: mandá menos eventos por vez."
    if (request.content_length or 0) > _IA_MAX_BYTES:
        _ia_anotar(tambo, demasiado)
        return jsonify({"error": demasiado}), 413
    try:
        cuerpo = request.get_json(force=True, silent=True)
    except RequestEntityTooLarge:
        _ia_anotar(tambo, demasiado)
        return jsonify({"error": demasiado}), 413
    except RecursionError:                            # «[[[[…» miles de veces: json no lo atrapa como error de formato
        cuerpo = None
    try:
        if not isinstance(cuerpo, dict):
            texto = "El cuerpo tiene que ser un objeto JSON."
            _ia_anotar(tambo, texto)
            return jsonify({"error": texto}), 400
        resultado = ia_eventos.recibir(tambo, cuerpo, ia_analiticas.habilitadas(tambo))
    except ia_eventos.IngresoError as exc:
        _ia_anotar(tambo, str(exc))
        return jsonify({"error": str(exc)}), 400
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    return jsonify({"ok": True, **resultado})


@app.get("/api/ia/ingreso/<tambo>/config")
def api_ia_ingreso_config(tambo):
    """El equipo de visión pregunta qué análisis tiene encendidos este tambo (y qué hora es acá, para ver si su reloj anda bien).
    Cuenta como un latido: la pantalla lo muestra conectado. Con la configuración ilegible NO contesta que todo está apagado
    (el equipo dejaría de medir): contesta 503 y el equipo se queda con lo que tenía."""
    rechazo = _autenticar_equipo_ia(tambo)
    if rechazo:
        return rechazo
    _ia_anotar(tambo)
    config, problema = ia_analiticas.leer(tambo)
    if problema:
        return jsonify({"error": "LactIA no puede leer la configuración de IA de este tambo."}), 503
    return jsonify({"version": ia_eventos.VERSION_FORMATO, "ahora": datetime.datetime.now().isoformat(timespec="seconds"),
                    "analiticas": {clave: {"habilitada": a["habilitada"]} for clave, a in config["analiticas"].items()}})


def _ia_para_pantalla(tambo: str) -> dict:
    """Todo lo que dibuja ⚙ Configuración › 🧠 IA: el catálogo con sus parámetros, lo guardado y cómo anda el equipo."""
    config, problema = ia_analiticas.leer(tambo)
    try:
        contacto = ia_eventos.contacto(tambo)
    except sqlite3.Error:
        contacto = None
    return {"tambo": tambo, "catalogo": ia_analiticas.catalogo(), "config": config, "problema": problema,
            "contacto": contacto, "ahora": datetime.datetime.now().isoformat(timespec="seconds")}


@app.get("/api/ia/config")
@auth.requiere_rol("admin")
def api_ia_config():
    return jsonify(_ia_para_pantalla(_tambo_del_request()))


@app.post("/api/ia/config")
@auth.requiere_rol("admin")
def api_ia_config_guardar():
    """Enciende o apaga análisis y guarda sus parámetros: `{"cambios": {"renguera": {"habilitada": true, "parametros": {…}}}}`."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "Se espera un cuerpo JSON."}), 400
    tambo = _tambo_del_request()
    try:
        ia_analiticas.guardar(tambo, cuerpo.get("cambios"))
    except ia_analiticas.ArchivoDanado as exc:
        return jsonify({"error": str(exc)}), 409
    except ia_analiticas.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(_ia_para_pantalla(tambo))


@app.post("/api/ia/clave")
@auth.requiere_rol("admin")
def api_ia_clave_nueva():
    """Genera la clave del equipo de visión de este tambo (la anterior deja de servir). Sale UNA vez, en esta respuesta."""
    tambo = _tambo_del_request()
    try:
        clave = ia_analiticas.clave_nueva(tambo)
    except ia_analiticas.ArchivoDanado as exc:
        return jsonify({"error": str(exc)}), 409
    respuesta = jsonify({"clave": clave, **_ia_para_pantalla(tambo)})
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@app.get("/api/ia/renguera")
@auth.requiere_rol("admin")
def api_ia_renguera():
    """Las pasadas de renguera de los últimos días y las vacas para revisar (ver `ia_eventos.renguera`)."""
    tambo = _tambo_del_request()
    renguera = ia_analiticas.leer(tambo)[0]["analiticas"]["renguera"]
    if not renguera["habilitada"]:
        return jsonify({"habilitada": False})
    try:
        return jsonify({"habilitada": True, **ia_eventos.renguera(tambo, renguera["parametros"])})
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503


def _ia_lecturas_renguera(limite_maximo: int):
    """Las pasadas de renguera guardadas para esta pantalla y para la planilla: `(datos, None)` o `(None, respuesta de error)`.
    Se miran aunque el análisis esté apagado (lo ya medido no se pierde al apagarlo). Parámetros: `dias`, `limite`, `vaca`."""
    tambo = _tambo_del_request()
    dias = request.args.get("dias", default=7, type=int)
    limite = min(request.args.get("limite", default=100, type=int), limite_maximo)
    vaca = request.args.get("vaca", default=None, type=int)
    if vaca is not None and not 0 <= vaca <= 999_999_999:
        return None, (jsonify({"error": "El número de vaca no es válido."}), 400)
    try:
        return ia_eventos.lecturas_renguera(tambo, dias=dias, limite=limite, vaca=vaca), None
    except sqlite3.OperationalError:
        return None, (jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503)


@app.get("/api/ia/renguera/lecturas")
@auth.requiere_rol("admin")
def api_ia_renguera_lecturas():
    """Cada pasada de renguera (vaca, puntaje, confianza, cámara, modelo, cómo se identificó) y las cuentas de la ventana pedida."""
    datos, error = _ia_lecturas_renguera(ia_eventos.LECTURAS_LIMITE_MAX)
    if error:
        return error
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@app.get("/api/ia/renguera/lecturas.csv")
@auth.requiere_rol("admin")
def api_ia_renguera_lecturas_csv():
    """Las mismas pasadas como planilla (separada por «;», con coma decimal: así la abre Excel en español) para hacer estadísticas."""
    datos, error = _ia_lecturas_renguera(ia_eventos.LECTURAS_LIMITE_MAX)
    if error:
        return error

    def celda(v):
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@") else v          # que Excel no lo tome por una fórmula

    def num(v):
        return "" if v is None else str(v).replace(".", ",")

    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator="\r\n")
    w.writerow(["Fecha y hora", "Vaca", "Puntaje (1 a 5)", "Confianza (0 a 1)", "Cámara", "Modelo", "Número de vaca puesto por",
                "Probabilidad de la identificación", "Clip"])
    for l in datos["lecturas"]:
        w.writerow([celda(x) for x in (l["momento"].replace("T", " "), l["vaca"], num(l["puntaje"]), num(l["confianza"]), l["camara"],
                                       l["modelo"], l["identificada_por"], num(l["probabilidad"]), l["clip"])])
    return send_file(io.BytesIO(salida.getvalue().encode("utf-8-sig")), as_attachment=True,
                     download_name=f"renguera_{_tambo_del_request()}_{datetime.date.today().isoformat()}.csv", mimetype="text/csv")


def _ia_bcs_parametros():
    """`(dias, tolerancia, None)` o `(None, None, respuesta de error)` de las rutas del score corporal."""
    try:
        dias = int(request.args.get("dias", ia_bcs.DIAS_DE_FABRICA))
        tolerancia = int(request.args.get("tolerancia", ia_bcs.TOLERANCIA_DE_FABRICA))
    except ValueError:
        return None, None, (jsonify({"error": "Los días y la tolerancia tienen que ser números enteros."}), 400)
    if not 1 <= dias <= ia_bcs.DIAS_MAX:
        return None, None, (jsonify({"error": f"Los días van de 1 a {ia_bcs.DIAS_MAX}."}), 400)
    if not 0 <= tolerancia <= ia_bcs.TOLERANCIA_MAX:
        return None, None, (jsonify({"error": f"La tolerancia va de 0 a {ia_bcs.TOLERANCIA_MAX} días."}), 400)
    return dias, tolerancia, None


@app.get("/api/ia/score_corporal/resumen")
@auth.requiere_rol("admin")
def api_ia_score_corporal_resumen():
    """Las fotos que sacó la Jetson en los últimos días y cuántas sirven para enseñarle al modelo (ver `ia_bcs`). Se mira aunque el análisis
    esté apagado: lo ya guardado no se pierde al apagarlo."""
    dias, tolerancia, error = _ia_bcs_parametros()
    if error:
        return error
    try:
        datos = ia_bcs.resumen(_tambo_del_request(), dias, tolerancia)
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@app.get("/api/ia/score_corporal/planilla.csv")
@auth.requiere_rol("admin")
def api_ia_score_corporal_planilla():
    """Una fila por foto con la vaca y el puntaje de DelPro más cercano: la planilla para entrenar (separada por «;», con coma decimal)."""
    dias, tolerancia, error = _ia_bcs_parametros()
    if error:
        return error
    try:
        columnas, filas, problema = ia_bcs.planilla(_tambo_del_request(), dias, tolerancia)
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503

    def celda(v):
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@") else v          # que Excel no lo tome por una fórmula

    def num(v):
        return str(v).replace(".", ",") if isinstance(v, float) else v

    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator="\r\n")
    w.writerow(columnas)
    for f in filas:
        w.writerow([celda(num(f[c])) for c in columnas])
    respuesta = send_file(io.BytesIO(salida.getvalue().encode("utf-8-sig")), as_attachment=True,
                          download_name=f"score_corporal_{_tambo_del_request()}_{datetime.date.today().isoformat()}.csv", mimetype="text/csv")
    if problema:
        respuesta.headers["X-Aviso"] = "sin-puntajes-de-delpro"
    return respuesta


@app.get("/api/ia/peso/resumen")
@auth.requiere_rol("admin")
def api_ia_peso_resumen():
    """El tamaño de las vacas que pasan por la cámara, por día y por lote, solo como tendencia o calibrado con pesajes (ver `ia_peso`)."""
    modo = request.args.get("modo", "tendencia")
    try:
        dias = int(request.args.get("dias", ia_peso.DIAS_DE_FABRICA))
        tolerancia = int(request.args.get("tolerancia", ia_peso.TOLERANCIA_DE_FABRICA))
    except ValueError:
        return jsonify({"error": "Los días y la tolerancia tienen que ser números enteros."}), 400
    if modo not in ia_peso.MODOS:
        return jsonify({"error": "El modo es «tendencia» o «calibrado»."}), 400
    if not 1 <= dias <= ia_peso.DIAS_MAX:
        return jsonify({"error": f"Los días van de 1 a {ia_peso.DIAS_MAX}."}), 400
    if not 0 <= tolerancia <= ia_peso.TOLERANCIA_MAX:
        return jsonify({"error": f"La tolerancia va de 0 a {ia_peso.TOLERANCIA_MAX} días."}), 400
    try:
        datos = ia_peso.resumen(_tambo_del_request(), dias, modo, tolerancia)
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@app.get("/api/ia/peso/decision")
@auth.requiere_rol("admin")
def api_ia_peso_decision():
    """Qué vacas y qué lotes bajan o suben de peso según los pesajes reales (cargados a mano y de la balanza), ver `ia_decision`."""
    try:
        dias = int(request.args.get("dias", ia_decision.DIAS_DE_FABRICA))
        perdida = float(request.args.get("perdida", ia_decision.PERDIDA_VACA_PCT))
        lote = float(request.args.get("lote", ia_decision.CAMBIO_LOTE_PCT))
    except ValueError:
        return jsonify({"error": "Los días y los porcentajes tienen que ser números."}), 400
    if not ia_decision.DIAS_ENTRE_MIN <= dias <= ia_decision.DIAS_MAX:
        return jsonify({"error": f"Los días van de {ia_decision.DIAS_ENTRE_MIN} a {ia_decision.DIAS_MAX}."}), 400
    if not (0.5 <= perdida <= 30 and 0.5 <= lote <= 30):
        return jsonify({"error": "Los porcentajes van de 0,5 a 30."}), 400
    try:
        datos = ia_decision.resumen(_tambo_del_request(), dias, perdida, lote)
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@app.post("/api/ia/peso/pesajes")
@auth.requiere_rol("admin")
def api_ia_peso_pesajes():
    """Carga pesajes reales para calibrar: `{texto}` (líneas «vaca kilos [fecha]» pegadas de una planilla) o `{filas: [{vaca, kg, fecha}]}`.
    Un pesaje del mismo día de la misma vaca corrige el anterior. Los que no sirven se devuelven con el motivo y el resto se guarda."""
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "El pedido tiene que ser un objeto JSON."}), 400
    filas = cuerpo.get("filas")
    if filas is None:
        texto = cuerpo.get("texto")
        if not isinstance(texto, str) or len(texto) > 200000:
            return jsonify({"error": "Pegá los pesajes como texto: una línea por vaca, «número kilos fecha»."}), 400
        filas = ia_peso.parsear_texto(texto)
    try:
        resultado = ia_peso.cargar_pesajes(_tambo_del_request(), filas)
    except ia_peso.PesajeInvalido as exc:
        return jsonify({"error": str(exc)}), 400
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    return jsonify(resultado)


def _ia_evolucion_renguera():
    """La evolución de la renguera por día, semana o mes: `(datos, None)` o `(None, respuesta de error)`. Parámetros: `agrupar`
    (dia, semana, mes) y el rango, o `desde` y `hasta` (AAAA-MM-DD, los dos incluidos) o `dias` (por defecto 30, hasta hoy)."""
    tambo = _tambo_del_request()
    agrupar = request.args.get("agrupar", "dia")
    hoy = datetime.date.today()
    try:
        if request.args.get("desde") or request.args.get("hasta"):
            desde = datetime.date.fromisoformat(request.args.get("desde") or "")
            hasta = datetime.date.fromisoformat(request.args.get("hasta") or hoy.isoformat())
        else:
            dias = request.args.get("dias", default=30, type=int)
            if not 1 <= dias <= ia_eventos.EVOLUCION_DIAS_MAX:
                raise ValueError(f"Los días van de 1 a {ia_eventos.EVOLUCION_DIAS_MAX}.")
            desde, hasta = hoy - datetime.timedelta(days=dias - 1), hoy
        return ia_eventos.evolucion_renguera(tambo, desde, hasta, agrupar), None
    except ValueError as e:
        mensaje = str(e) if not str(e).startswith(("Invalid isoformat", "invalid literal")) else "Las fechas tienen que ser AAAA-MM-DD."
        return None, (jsonify({"error": mensaje}), 400)
    except sqlite3.OperationalError:
        return None, (jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503)


@app.get("/api/ia/renguera/evolucion")
@auth.requiere_rol("admin")
def api_ia_renguera_evolucion():
    """Pasadas y vacas por clase de renguera (puntaje 1 a 5) en cada día, semana o mes: para el gráfico de evolución."""
    datos, error = _ia_evolucion_renguera()
    if error:
        return error
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@app.get("/api/ia/renguera/evolucion.csv")
@auth.requiere_rol("admin")
def api_ia_renguera_evolucion_csv():
    """La misma evolución como planilla (separada por «;», coma decimal)."""
    datos, error = _ia_evolucion_renguera()
    if error:
        return error

    def num(v):
        return "" if v is None else str(v).replace(".", ",")

    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator="\r\n")
    w.writerow(["Período (" + {"dia": "día", "semana": "semana desde el lunes", "mes": "mes"}[datos["agrupar"]] + ")", "Pasadas", "Vacas",
                "Puntaje promedio"] + [f"Pasadas score {i}" for i in range(1, 6)] + [f"Vacas score {i}" for i in range(1, 6)])
    for p in datos["periodos"]:
        w.writerow([p["inicio"], p["pasadas"], p["vacas"], num(p["puntaje_promedio"]), *p["pasadas_por_clase"], *p["vacas_por_clase"]])
    t = datos["total"]
    w.writerow(["Todo el rango", t["pasadas"], t["vacas"], num(t["puntaje_promedio"]), *t["pasadas_por_clase"], *t["vacas_por_clase"]])
    return send_file(io.BytesIO(salida.getvalue().encode("utf-8-sig")), as_attachment=True,
                     download_name=f"renguera_evolucion_{_tambo_del_request()}_{datetime.date.today().isoformat()}.csv", mimetype="text/csv")


# --- IA: la Jetson del tambo, vista y controlada desde acá (⚙ Configuración › 🧠 IA › Equipo de visión) ----------------------
# Dónde está la Jetson, sus cámaras y a cuál mira cada análisis: `ia_equipo` + `ia_analiticas.guardar_jetson`. LactIA le habla a la
# Jetson con pedidos firmados (la llave es el hash de la clave del tambo: no hay una segunda clave que cargar) y solo a la dirección
# guardada, que tiene que ser de la red del tambo. Las contraseñas de las cámaras se mandan a la Jetson en el momento y NO se guardan
# acá. Todo es solo para administradores y cada ruta mira el tambo que está elegido.
_IA_EQUIPO_TIMEOUT_S = 8.0
_IA_EQUIPO_TIMEOUT_CAMARA_S = 30.0     # conectarse a una cámara y sacar un cuadro puede llevar varios segundos


def _ia_equipo_json(cuerpo: dict, codigo: int = 200):
    """Una respuesta de estas rutas: nunca queda en el caché del navegador (puede llevar el estado del equipo)."""
    respuesta = jsonify(cuerpo)
    respuesta.status_code = codigo
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


def _ia_identificacion_para_pantalla(tambo: str) -> dict:
    """Lo que la pantalla muestra de la identificación con DelPro: por análisis, cuántas pasadas hay de cada tipo en los últimos días y qué
    salió la última vez. Con la base de eventos ocupada o ilegible esa parte queda vacía (el resto de la pantalla sigue andando)."""
    desde = (datetime.datetime.now() - datetime.timedelta(days=ia_identificacion.DIAS_POR_DEFECTO)).strftime(ia_eventos.FORMATO)
    por_analitica = {}
    for a in ia_analiticas.ANALITICAS:
        if not a["disponible"]:
            continue
        try:
            por_analitica[a["clave"]] = {"pasadas": ia_eventos.contar_pasadas(tambo, a["clave"], desde),
                                         "resumen": ia_eventos.resumen_identificacion(tambo, a["clave"])}
        except sqlite3.Error:
            por_analitica[a["clave"]] = {"pasadas": None, "resumen": None}
    return {"analiticas": por_analitica, "motivos": ia_identificacion.MOTIVOS, "desde": desde.replace(" ", "T"),
            "dias": {"por_defecto": ia_identificacion.DIAS_POR_DEFECTO, "max": ia_identificacion.DIAS_MAX},
            "automatica": {"dias": ia_identificacion.DIAS_AUTOMATICO, "cada_min": ia_identificacion.CADA_AUTOMATICO_S // 60}}


def _ia_equipo_para_pantalla(tambo: str) -> dict:
    """Lo guardado de la Jetson de este tambo y lo que la pantalla necesita para dibujar sus campos (sin ninguna contraseña)."""
    jetson, problema = ia_analiticas.jetson_de(tambo)
    return {"tambo": tambo, "jetson": jetson, "problema": problema, "identificacion": _ia_identificacion_para_pantalla(tambo),
            "con_clave": ia_analiticas.clave_de_control(tambo) is not None,
            "catalogo": {"roles": [{"clave": c, "nombre": n} for c, n in ia_equipo.ROLES], "protocolos": list(ia_equipo.PROTOCOLOS),
                         "identificaciones": [{"clave": c, "nombre": n} for c, n in ia_equipo.IDENTIFICACIONES],
                         "puerto_de_fabrica": ia_equipo.PUERTO_DE_FABRICA, "puerto_de_protocolo": ia_equipo.PUERTO_DE_PROTOCOLO,
                         "max_camaras": ia_equipo.MAX_CAMARAS, "fps_max": ia_equipo.FPS_MAX, "puertas_max": ia_equipo.PUERTAS_MAX,
                         "desfase_max_s": ia_equipo.DESFASE_MAX_S, "max_clave_camara": ia_equipo.MAX_CLAVE_CAMARA,
                         "analiticas": [{"clave": a["clave"], "nombre": a["nombre"], "icono": a["icono"]}
                                        for a in ia_analiticas.ANALITICAS if a["disponible"]]},
            "ahora": datetime.datetime.now().isoformat(timespec="seconds")}


def _ia_equipo_listo(tambo: str):
    """`(jetson, llave, None)` si ya se puede hablarle a la Jetson de este tambo; si no, `(None, None, respuesta con el motivo)`."""
    jetson, problema = ia_analiticas.jetson_de(tambo)
    if problema:
        return None, None, _ia_equipo_json({"error": problema}, 409)
    if not jetson["host"]:
        return None, None, _ia_equipo_json({"error": "Todavía no está cargada la dirección de la Jetson: escribila y guardá."}, 400)
    llave = ia_analiticas.clave_de_control(tambo)
    if not llave:
        return None, None, _ia_equipo_json({"error": "Este tambo todavía no tiene la clave del equipo: generala primero. Con ella "
                                                      "se firman los pedidos a la Jetson."}, 400)
    return jetson, llave, None


def _ia_equipo_llamar(tambo: str, metodo: str, ruta: str, cuerpo=None, timeout: float = _IA_EQUIPO_TIMEOUT_S,
                      max_bytes: int = ia_equipo.MAX_JSON_BYTES):
    """Un pedido firmado a la Jetson de este tambo: `(respuesta, None)` o `(None, respuesta de error lista para devolver)`."""
    jetson, llave, rechazo = _ia_equipo_listo(tambo)
    if rechazo:
        return None, rechazo
    try:
        return ia_equipo.llamar(jetson, llave, metodo, ruta, cuerpo, timeout=timeout, max_bytes=max_bytes), None
    except ia_equipo.ErrorDeEquipo as exc:
        return None, _ia_equipo_json({"error": str(exc)}, 502)


def _ia_camara_o_404(tambo: str, id_camara: str):
    """El id de una cámara que está en la lista guardada de este tambo, o la respuesta de error."""
    try:
        id_camara = ia_equipo.validar_id_de_camara(id_camara)
    except ia_equipo.ConfigEquipoError as exc:
        return None, _ia_equipo_json({"error": str(exc)}, 400)
    if id_camara not in {c["id"] for c in ia_analiticas.jetson_de(tambo)[0]["camaras"]}:
        return None, _ia_equipo_json({"error": "Esa cámara no está en la lista guardada de este tambo."}, 404)
    return id_camara, None


@app.get("/api/ia/equipo")
@auth.requiere_rol("admin")
def api_ia_equipo():
    return _ia_equipo_json(_ia_equipo_para_pantalla(_tambo_del_request()))


@app.post("/api/ia/equipo")
@auth.requiere_rol("admin")
def api_ia_equipo_guardar():
    """Guarda lo de la Jetson: `{"cambios": {"host": "…", "puerto": 8780, "camaras": [...], "procesos": {...}}}`. No lleva
    contraseñas (la de cada cámara va por `…/camaras/<id>/clave`). No le manda nada a la Jetson: para eso, «aplicar»."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return _ia_equipo_json({"error": "Se espera un cuerpo JSON."}, 400)
    tambo = _tambo_del_request()
    try:
        ia_analiticas.guardar_jetson(tambo, cuerpo.get("cambios"))
    except ia_analiticas.ArchivoDanado as exc:
        return _ia_equipo_json({"error": str(exc)}, 409)
    except ia_analiticas.ConfigError as exc:
        return _ia_equipo_json({"error": str(exc)}, 400)
    return _ia_equipo_json(_ia_equipo_para_pantalla(tambo))


@app.post("/api/ia/equipo/probar")
@auth.requiere_rol("admin")
def api_ia_equipo_probar():
    """Le pregunta a la Jetson cómo está (`GET /api/v1/estado`). Que no conteste NO es un error de este pedido: es el resultado
    (`conectado: false` con el motivo). Sin dirección guardada o sin clave contesta 400."""
    tambo = _tambo_del_request()
    jetson, llave, rechazo = _ia_equipo_listo(tambo)
    if rechazo:
        return rechazo
    inicio = time.monotonic()
    try:
        r = ia_equipo.llamar(jetson, llave, "GET", "/api/v1/estado", timeout=_IA_EQUIPO_TIMEOUT_S)
    except ia_equipo.ErrorDeEquipo as exc:
        return _ia_equipo_json({"conectado": False, "alcanzable": False, "error": str(exc)})
    ms = round((time.monotonic() - inicio) * 1000)
    if r.codigo != 200 or r.datos is None:
        texto = ia_equipo.explicar_error(r) if r.codigo != 200 else "La Jetson contestó algo que no se entiende: ¿es la dirección correcta?"
        return _ia_equipo_json({"conectado": False, "alcanzable": True, "error": texto, "ms": ms})
    estado = ia_equipo.limpiar_estado(r.datos)
    aplicada = estado["config"]["version"]
    return _ia_equipo_json({"conectado": True, "alcanzable": True, "ms": ms, "estado": estado,
                            "pendiente": aplicada is None or aplicada != jetson["version"], "version_guardada": jetson["version"]})


@app.post("/api/ia/equipo/aplicar")
@auth.requiere_rol("admin")
def api_ia_equipo_aplicar():
    """Le manda a la Jetson las cámaras y lo que mira cada análisis (`PUT /api/v1/config`), tal como están guardados."""
    tambo = _tambo_del_request()
    jetson, llave, rechazo = _ia_equipo_listo(tambo)
    if rechazo:
        return rechazo
    r, error = _ia_equipo_llamar(tambo, "PUT", "/api/v1/config", ia_equipo.documento(jetson))
    if error:
        return error
    if r.codigo != 200 or not (r.datos and r.datos.get("ok") is True):
        return _ia_equipo_json({"error": "La Jetson no aplicó la configuración: " + ia_equipo.explicar_error(r)}, 502)
    return _ia_equipo_json({"ok": True, "version": jetson["version"]})


@app.post("/api/ia/equipo/camaras/<id_camara>/probar")
@auth.requiere_rol("admin")
def api_ia_equipo_camara_probar(id_camara):
    """La Jetson se conecta a esa cámara con lo que tiene cargado y dice si anda (`ok`, cuánto tardó, el tamaño de la imagen o por qué
    no). Tiene que estar aplicada la configuración: la Jetson prueba con lo suyo."""
    tambo = _tambo_del_request()
    id_camara, rechazo = _ia_camara_o_404(tambo, id_camara)
    if rechazo:
        return rechazo
    r, error = _ia_equipo_llamar(tambo, "POST", f"/api/v1/camaras/{id_camara}/probar", {}, timeout=_IA_EQUIPO_TIMEOUT_CAMARA_S)
    if error:
        return error
    if r.codigo != 200 or r.datos is None:
        return _ia_equipo_json({"error": "No se pudo probar la cámara: " + ia_equipo.explicar_error(r)}, 502)
    return _ia_equipo_json(ia_equipo.limpiar_prueba_de_camara(r.datos))


@app.get("/api/ia/equipo/camaras/<id_camara>/foto")
@auth.requiere_rol("admin")
def api_ia_equipo_camara_foto(id_camara):
    """Un cuadro de esa cámara, tal como lo ve la Jetson. Es un JPEG de verdad o un error: nada más pasa al navegador. No se guarda."""
    tambo = _tambo_del_request()
    id_camara, rechazo = _ia_camara_o_404(tambo, id_camara)
    if rechazo:
        return rechazo
    r, error = _ia_equipo_llamar(tambo, "GET", f"/api/v1/camaras/{id_camara}/foto", timeout=_IA_EQUIPO_TIMEOUT_CAMARA_S,
                                 max_bytes=ia_equipo.MAX_FOTO_BYTES)
    if error:
        return error
    if r.codigo != 200:
        return _ia_equipo_json({"error": "No se pudo sacar la foto: " + ia_equipo.explicar_error(r)}, 502)
    if not ia_equipo.foto_valida(r.cuerpo, r.tipo):
        return _ia_equipo_json({"error": "La Jetson no mandó una imagen válida."}, 502)
    respuesta = Response(r.cuerpo, mimetype="image/jpeg")
    respuesta.headers["Cache-Control"] = "no-store"
    respuesta.headers["X-Content-Type-Options"] = "nosniff"
    respuesta.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return respuesta


@app.post("/api/ia/equipo/camaras/<id_camara>/clave")
@auth.requiere_rol("admin")
def api_ia_equipo_camara_clave(id_camara):
    """Le manda a la Jetson la contraseña de esa cámara (`{"clave": "…"}`). **LactIA no la guarda, no la registra y no la devuelve**:
    queda solo en la Jetson."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return _ia_equipo_json({"error": "Se espera un cuerpo JSON."}, 400)
    tambo = _tambo_del_request()
    id_camara, rechazo = _ia_camara_o_404(tambo, id_camara)
    if rechazo:
        return rechazo
    try:
        clave = ia_equipo.validar_clave_de_camara(cuerpo.get("clave"))
    except ia_equipo.ConfigEquipoError as exc:
        return _ia_equipo_json({"error": str(exc)}, 400)
    r, error = _ia_equipo_llamar(tambo, "PUT", f"/api/v1/camaras/{id_camara}/clave", {"clave": clave})
    if error:
        return error
    if r.codigo != 200 or not (r.datos and r.datos.get("ok") is True):
        return _ia_equipo_json({"error": "La Jetson no guardó la contraseña: " + ia_equipo.explicar_error(r)}, 502)
    return _ia_equipo_json({"ok": True})


# --- IA: el número de la vaca, de DelPro (⚙ Configuración › 🧠 IA › Jetson y cámaras) ------------------------------------------
# Las pasadas que mide la cámara llegan sin saber de qué vaca son; DelPro guardó cada pasada por la puerta de selección con su vaca y su hora,
# y `ia_identificacion` cruza las dos listas. **Solo lee la base de DelPro** (como el resto de LactIA): no se escucha ni se toca ningún equipo de
# DeLaval. Además de este botón, un hilo lo hace solo cada media hora (`iniciar_identificacion_ia`). Solo para administradores.
@app.post("/api/ia/identificacion")
@auth.requiere_rol("admin")
def api_ia_identificacion():
    """Le pone el número de la vaca a las pasadas sin identificar de los últimos días: `{"analitica": "renguera", "dias": 7, "rehacer": false,
    "simular": false}` (todo es opcional). Con `simular` hace todo menos guardar; con `rehacer` vuelve a calcular también lo que DelPro ya había
    puesto (sirve si se cambió la diferencia de hora o las puertas). Lee la base de DelPro: por cada día pedido pueden ser unos segundos."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return _ia_equipo_json({"error": "Se espera un cuerpo JSON."}, 400)
    tambo = _tambo_del_request()
    rehacer, simular = cuerpo.get("rehacer", False), cuerpo.get("simular", False)
    if not isinstance(rehacer, bool) or not isinstance(simular, bool):
        return _ia_equipo_json({"error": "«rehacer» y «simular» tienen que ser verdadero o falso."}, 400)
    try:
        resumen = ia_identificacion.identificar(tambo, cuerpo.get("analitica", "renguera"), cuerpo.get("dias", ia_identificacion.DIAS_POR_DEFECTO),
                                                rehacer=rehacer, simular=simular)
    except ia_identificacion.EnMarchaError as exc:
        return _ia_equipo_json({"error": str(exc)}, 409)
    except ia_identificacion.DelProError as exc:
        return _ia_equipo_json({"error": str(exc)}, 502)
    except ia_identificacion.IdentificacionError as exc:
        return _ia_equipo_json({"error": str(exc)}, 400)
    except sqlite3.OperationalError:
        return _ia_equipo_json({"error": "La base de datos está ocupada. Reintentá en unos segundos."}, 503)
    return _ia_equipo_json({"resumen": resumen, "identificacion": _ia_identificacion_para_pantalla(tambo)})


def iniciar_identificacion_ia():
    """Arranca el hilo que les pone el número de vaca, con lo que DelPro guardó de la puerta de selección, a las pasadas de la cámara que
    llegaron sin número (ver `ia_identificacion.iniciar_hilo`: mira cada media hora y solo trabaja si DelPro tiene algo nuevo).

    NO se arranca al importar `app`: lo llama `servidor.py` DESPUÉS de tomar el candado de instancia única, igual que la copia de alertas, para
    que `precalentar.py`, los diagnósticos y las pruebas no tengan cada uno el suyo ni lean la base por su cuenta."""
    return ia_identificacion.iniciar_hilo()


def _contexto_de_origenes() -> dict:
    """Lo que `iot_origenes` necesita saber del catálogo para validar sin importarlo (ver su docstring)."""
    return {"sensores_analogicos": iot_monitoreo.sensores_asignables(),
            "sensores_ocupados": {c["sensor"] for c in iot_analogicas.cargar().values() if c.get("sensor")},
            "entradas_en_uso": {s["entrada"] for s in iot_sensores.digitales() if s["entrada"]}}


def _origen_para_pantalla(o: dict) -> dict:
    """Un origen con lo que la pantalla muestra: nunca el hash del token. `ultimo` es lo último que llegó a cada canal."""
    comanda = o["tipo"] == "http" and o.get("puede_comandar")
    ultimas = iot_ordenes.ultima_por_canal(o["id"]) if comanda else {}
    canales = [({**c, "ultima_orden": ultimas.get(c["clave"])} if c["grupo"] == "salida"
                else {**c, "ultimo": iot_ingreso.ultimo_de_canal(o["id"], c["clave"])}) for c in o["canales"]]
    resto = {k: v for k, v in o.items() if k not in ("token_hash", "canales")}
    if o["tipo"] == "http":
        resto["ordenes"] = iot_ordenes.listar(o["id"], limite=10) if comanda else []
    # Solo los equipos que MANDAN sus datos por HTTP tienen una dirección de ingreso; uno Modbus lo consulta LactIA.
    ingreso = {"url_ingreso": f"/api/iot/ingreso/{o['id']}"} if o["tipo"] == "http" else {}
    return {**resto, **ingreso, "canales": canales, "estado": iot_ingreso.estado(o["id"])}


def _cancelar_ordenes_que_ya_no_valen(antes: dict, despues: dict) -> None:
    """Lo que estaba vivo y ya no corresponde después de guardar un equipo: se apagó «Puede recibir órdenes», se sacó una salida
    o se le cambió el modo. No se entrega nunca más (una orden vieja no puede disparar algo que ya no es lo mismo)."""
    if not antes or antes.get("tipo") != "http" or not antes.get("puede_comandar"):
        return
    if not despues.get("puede_comandar"):
        iot_ordenes.cancelar(antes["id"], None, "se desactivó «Puede recibir órdenes» en este equipo")
        return
    ahora = {c["clave"]: c for c in despues["canales"] if c["grupo"] == "salida"}
    for c in antes["canales"]:
        if c["grupo"] != "salida":
            continue
        nuevo = ahora.get(c["clave"])
        if nuevo is None:
            iot_ordenes.cancelar(antes["id"], c["clave"], "se sacó la salida")
        elif (nuevo["modo"], nuevo["pulso_s"]) != (c["modo"], c["pulso_s"]):
            iot_ordenes.cancelar(antes["id"], c["clave"], "cambió el modo de la salida")


def _actualizar_ordenes_tras_guardar(antes: dict, despues: dict) -> None:
    """Después de guardar un equipo: cancela lo que ya no corresponde y, si se BAJÓ el vencimiento, acorta lo que ya esperaba."""
    _cancelar_ordenes_que_ya_no_valen(antes, despues)
    if (antes and despues and despues.get("tipo") == "http" and despues.get("puede_comandar")
            and antes.get("vencimiento_orden_s") != despues["vencimiento_orden_s"]):
        iot_ordenes.reajustar_vencimiento(despues["id"], despues["vencimiento_orden_s"])


def _cuerpo_objeto():
    cuerpo = request.get_json(silent=True)
    return cuerpo if isinstance(cuerpo, dict) else None


@app.get("/api/iot/origenes")
@auth.requiere_rol("admin")
def api_iot_origenes_listar():
    """Los orígenes de datos (el equipo principal y los HTTP) para ⚙ Configuración › 🔌 Entradas/Salidas."""
    try:
        origenes = [_origen_para_pantalla(o) for o in iot_origenes.cargar()]
    except sqlite3.OperationalError:       # leer las órdenes resuelve lo vencido (escribe): con la base tomada, que se reintente
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    return jsonify({
        "principal": {"id": iot_origenes.PRINCIPAL_ID, "nombre": "Equipo principal (gateway M300)", "tipo": "modbus_tcp",
                      "ventana_lectura_min": iot_origenes.VENTANA_PRINCIPAL_MIN},
        "origenes": origenes,
        "sensores_analogicos": [{"clave": s["clave"], "label": s["label"], "unidad": s["unidad"]}
                                for s in iot_sensores.analogicos()],
        "funciones_entrada": list(iot_mapa.FUNCIONES_ENTRADA), "funciones_analogica": list(iot_origenes.FUNCIONES_ANALOGICA),
        "tipos_dato": list(iot_origenes.TIPOS_DATO), "puerto_defecto": iot_origenes.PUERTO_DEFECTO,
        "unit_id_defecto": iot_origenes.UNIT_ID_DEFECTO})


@app.post("/api/iot/origenes")
@auth.requiere_rol("admin")
def api_iot_origenes_crear():
    """Alta de un origen. Uno HTTP devuelve el token UNA vez (en disco solo queda su hash); uno Modbus no tiene token."""
    cuerpo = _cuerpo_objeto()
    if cuerpo is None:
        return jsonify({"error": "Formato inválido."}), 400
    tipo = cuerpo.get("tipo") or "http"
    try:
        if tipo == "modbus_tcp":
            origen = iot_origenes.crear_modbus(cuerpo.get("nombre"), cuerpo.get("host"), cuerpo.get("port"),
                                               cuerpo.get("unit_id"), cuerpo.get("ventana_lectura_min"))
            return jsonify({"origen": _origen_para_pantalla(origen)})
        if tipo != "http":
            raise ValueError(f"El tipo de origen tiene que ser «http» o «modbus_tcp» (llegó {tipo!r}).")
        origen, token = iot_origenes.crear(cuerpo.get("nombre"), cuerpo.get("formato"), cuerpo.get("ventana_lectura_min"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"origen": _origen_para_pantalla(origen), "token": token})


@app.post("/api/iot/origenes/<origen_id>")
@auth.requiere_rol("admin")
def api_iot_origenes_guardar(origen_id):
    cuerpo = _cuerpo_objeto()
    if cuerpo is None:
        return jsonify({"error": "Formato inválido."}), 400
    actual = iot_origenes.obtener(origen_id)
    try:
        if actual is not None and actual["tipo"] == "modbus_tcp":
            iot_origenes.guardar_modbus(origen_id, cuerpo.get("nombre"), cuerpo.get("host"), cuerpo.get("port"),
                                        cuerpo.get("unit_id"), cuerpo.get("ventana_lectura_min"), cuerpo.get("canales"),
                                        **_contexto_de_origenes())
        else:
            # Una pantalla de antes de actualizar no manda los campos de las órdenes: no pueden apagarse en silencio.
            puede = cuerpo.get("puede_comandar", actual.get("puede_comandar", False) if actual else False)
            vence = cuerpo.get("vencimiento_orden_s", actual.get("vencimiento_orden_s") if actual else None)
            iot_origenes.guardar_origen(origen_id, cuerpo.get("nombre"), cuerpo.get("formato"),
                                        cuerpo.get("ventana_lectura_min"), cuerpo.get("canales"), puede_comandar=puede,
                                        vencimiento_orden_s=vence, **_contexto_de_origenes())
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        _actualizar_ordenes_tras_guardar(actual, iot_origenes.obtener(origen_id))
    except sqlite3.OperationalError:
        # El equipo YA se guardó. Lo que ya no corresponde igual no se entrega: `iot_ordenes.entregar` compara con lo guardado.
        return jsonify({"error": "Se guardó el equipo, pero la base de datos estaba ocupada y no se pudieron actualizar sus órdenes en "
                                 "espera. Las que ya no corresponden a una salida no se entregan; revisá la tabla de órdenes y volvé a "
                                 "guardar."}), 503
    return jsonify({"ok": True})


@app.post("/api/iot/origenes/<origen_id>/token")
@auth.requiere_rol("admin")
def api_iot_origenes_token(origen_id):
    """Token nuevo: el anterior deja de servir YA (el equipo tiene que cargar el nuevo)."""
    try:
        return jsonify({"token": iot_origenes.regenerar_token(origen_id)})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/iot/origenes/<origen_id>/ordenes")
@auth.requiere_rol("admin")
def api_iot_origenes_ordenar(origen_id):
    """Deja una orden para una salida de un equipo. ACTIVA un equipo real: solo el administrador con sesión (ni el token del equipo)."""
    cuerpo = _cuerpo_objeto()
    if cuerpo is None:
        return jsonify({"error": "Formato inválido."}), 400
    origen = iot_origenes.obtener(origen_id)
    if origen is None:
        return jsonify({"error": "No existe ese equipo."}), 404
    try:
        orden = iot_ordenes.crear(origen, cuerpo.get("canal"), cuerpo.get("accion"), session.get("usuario"))
    except iot_ordenes.OrdenError as exc:
        return jsonify({"error": str(exc)}), exc.codigo
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    # 200 y no 202: la pantalla trata un 202 como «el servidor está calentando» (ver `pedirJSON`) y lo reintenta como un error.
    return jsonify({"orden": orden}), 200


@app.get("/api/iot/origenes/<origen_id>/ordenes")
@auth.requiere_rol("admin")
def api_iot_origenes_ordenes(origen_id):
    if iot_origenes.obtener(origen_id) is None:
        return jsonify({"error": "No existe ese equipo."}), 404
    try:
        return jsonify({"ordenes": iot_ordenes.listar(origen_id, limite=20)})
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503


@app.delete("/api/iot/origenes/<origen_id>/ordenes/<orden>")
@auth.requiere_rol("admin")
def api_iot_origenes_cancelar_orden(origen_id, orden):
    """El administrador retira una orden viva (ver `iot_ordenes.cancelar_orden`)."""
    try:
        numero = int(orden)
    except ValueError:
        return jsonify({"error": "El número de orden tiene que ser un entero."}), 400
    if iot_origenes.obtener(origen_id) is None:
        return jsonify({"error": "No existe ese equipo."}), 404
    try:
        r = iot_ordenes.cancelar_orden(origen_id, numero, f"la canceló {session.get('usuario') or 'el administrador'}")
    except iot_ordenes.OrdenError as exc:
        return jsonify({"error": str(exc)}), exc.codigo
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    return jsonify({"ok": True, "estado": r["estado"]})


@app.delete("/api/iot/origenes/<origen_id>")
@auth.requiere_rol("admin")
def api_iot_origenes_eliminar(origen_id):
    try:
        iot_origenes.eliminar(origen_id, _contexto_de_origenes()["entradas_en_uso"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        iot_ordenes.cancelar(origen_id, None, "se eliminó el equipo")
        iot_ordenes.olvidar(origen_id)     # el historial se aparta (no se borra): otro equipo con el mismo nombre no lo hereda
        iot_ingreso.olvidar(origen_id)     # ni la «última recepción» de este
    except sqlite3.OperationalError:
        return jsonify({"error": "El equipo se eliminó, pero la base de datos estaba ocupada y no se pudo limpiar su historial: "
                                 "creá otro con otro nombre o reintentá en unos segundos."}), 503
    return jsonify({"ok": True})


# --- Problemas podales (renguera por cámaras) -------------------------------
# Heurístico v1, sin calibrar con video real de este tambo (no hay cámaras
# instaladas todavía) -- ver la nota completa en podal_vision.py. Las cámaras
# solo se activan si el tambo tiene configuración en config_podal.py.

@app.get("/api/podal/estado")
@auth.requiere_rol("admin")
def api_podal_estado():
    tambo = _tambo_del_request()
    return jsonify(podal.estado(tambo))


@app.post("/api/podal/iniciar")
@auth.requiere_rol("admin")
def api_podal_iniciar():
    return jsonify(podal.iniciar(_tambo_del_request()))


@app.post("/api/podal/detener")
@auth.requiere_rol("admin")
def api_podal_detener():
    return jsonify(podal.detener(_tambo_del_request()))


@app.get("/api/podal/vacas")
@auth.requiere_rol("admin")
def api_podal_vacas():
    """Vacas con alerta de renguera: promedio reciente de score vs. su propio
    historial previo (ver podal.calcular_alertas)."""
    tambo = _tambo_del_request()
    return jsonify({"vacas": podal.calcular_alertas(tambo), "estimacion_propia": True})


@app.get("/api/podal/historial/<int:rp>")
@auth.requiere_rol("admin")
def api_podal_historial(rp: int):
    """Serie temporal de scores de una vaca puntual, para el gráfico de
    tendencia."""
    tambo = _tambo_del_request()
    dias = request.args.get("dias", type=int) or podal.DIAS_REFERENCIA_DEFECTO
    return jsonify({"rp": rp, "lecturas": podal.historial(tambo, rp=rp, dias=dias)})


@app.get("/api/podal/recientes")
@auth.requiere_rol("admin")
def api_podal_recientes():
    """Últimas pasadas registradas (identificadas o no), para el panel de
    actividad en tiempo real."""
    tambo = _tambo_del_request()
    limite = min(request.args.get("limite", type=int) or 20, 100)
    return jsonify({"lecturas": podal.recientes(tambo, limite=limite)})


@app.get("/api/podal/snapshot/<camara>")
@auth.requiere_rol("admin")
def api_podal_snapshot(camara: str):
    """Último cuadro (JPEG) de la cámara "marcha" o "posicion", para mostrar
    la vista en vivo en la interfaz."""
    if camara not in ("marcha", "posicion"):
        return jsonify({"error": "Cámara inválida."}), 400
    tambo = _tambo_del_request()
    data = podal.frame_jpeg(tambo, camara)
    if data is None:
        return jsonify({"error": "Sin imagen todavía."}), 404
    return Response(data, mimetype="image/jpeg")


@app.get("/api/salud/bcs_vacas")
@auth.requiere_rol("admin")
def api_salud_bcs_vacas():
    """Última lectura de condición corporal (BCS, cámara DeLaval) de cada
    vaca, con su DEL y estado reproductivo — para el gráfico DEL-vs-score y
    la lista de vacas fuera de rango. Cada vaca se anota acá con SU objetivo y
    sus límites, según su DEL y la curva que DelPro tiene cargada para su raza
    (ver `salud.evaluar_bcs`) — el frontend no decide el rango, solo lo pinta.
    El filtrado por estado reproductivo lo sigue haciendo el frontend."""
    tambo = _tambo_del_request()
    mensaje = "Calculando condición corporal…"
    # La curva se pide junto con las vacas, para no sumar una vuelta de espera.
    curvas, espera_curvas = _servir_cacheado(tambo, "salud_bcs_curvas", mensaje, salud.SQL_BCS_CURVAS)
    data, espera = _servir_cacheado(tambo, "salud_bcs_vacas", mensaje,
                                    salud.sql_bcs_vacas(salas.de(tambo).sql_grupos()))
    if espera:
        return espera
    # Mientras la curva se está leyendo se espera; solo una base SIN esas tablas usa la de referencia.
    if espera_curvas and espera_curvas[1] == 202:
        return espera_curvas
    vacas = [dict(zip(data["columns"], r)) for r in data["rows"]]
    filas_curva = [dict(zip(curvas["columns"], r)) for r in curvas["rows"]] if curvas else []
    return jsonify(salud.evaluar_bcs(vacas, filas_curva))


# --- La Ficha Animal ----------------------------------------------------------------------------------------------
# La pantalla la pide de a partes, una por solapa (`parte=...`): así lo general aparece enseguida y lo que tarda no frena
# lo demás. Sin `parte` devuelve todo junto, que es como la usa el agente de IA.
FICHA_ESPERA_CORTA_S = 3          # lo que se espera por lo que se calcula aparte antes de contestar «se está calculando»
_errores_ficha: dict[str, str] = {}


def _como_dicts(d: dict) -> list:
    return [dict(zip(d["columns"], r)) for r in d["rows"]]


def _ficha_general(tambo: str, rp: int):
    """Los datos generales y la condición corporal. None si no hay un animal con ese número."""
    info = db.run_query(ficha_animal.sql_info_general(rp), tambo=tambo)
    if not info["rows"]:
        return None
    # La cámara BCS y el detalle diario de conductividad (`_ficha_test`) dependen de equipos que no todos los tambos
    # tienen: sin su tabla salen vacíos, sin tirar abajo el resto de la ficha, que es universal.
    try:
        bcs = db.run_query(ficha_animal.sql_bcs_individual(rp), tambo=tambo)
    except db.TablaNoDisponibleError:
        bcs = {"columns": [], "rows": []}
    return {"info": dict(zip(info["columns"], info["rows"][0])), "bcs": _como_dicts(bcs)}


def _ficha_eventos(tambo: str, rp: int) -> dict:
    return {"eventos": _como_dicts(db.run_query(ficha_animal.sql_eventos(rp), tambo=tambo))}


def _ficha_produccion(tambo: str, rp: int) -> dict:
    return {"produccion": _como_dicts(db.run_query(ficha_animal.sql_produccion_diaria(rp), tambo=tambo))}


def _ficha_test(tambo: str, rp: int) -> dict:
    controles = db.run_query(ficha_animal.sql_test_leche_controles(rp), tambo=tambo)
    try:
        diario = db.run_query(ficha_animal.sql_test_leche_diario(rp), tambo=tambo)
    except db.TablaNoDisponibleError:
        diario = {"columns": [], "rows": []}
    return {"test_diario": _como_dicts(diario), "test_controles": _como_dicts(controles)}


def _ficha_merito(tambo: str, rp: int) -> dict:
    """Índice de mérito: la vida ya vivida del animal comparada con el rodeo."""
    ctx = _merito_ctx(tambo, rebano.por_defecto(tambo))
    if ctx is None:
        return {"merito": {"error": "El rodeo no entró completo en la consulta: los percentiles saldrían mal calibrados."}}
    mer = merito.de_animal(rp, ctx)
    if mer is not None:
        mer["escala"] = merito.escala_rodeo(ctx)
    return {"merito": mer}


def _ficha_herencia(tambo: str, rp: int) -> dict:
    """Árbol de ancestros: padre (genético, del catálogo de toros) + línea materna (fenotípica, de la propia base).
    Depende del pedigrí cargado y de que exista el catálogo: si algo falla sale sin árbol, que es un agregado."""
    arbol = None
    try:
        ped = db.run_query(ficha_animal.sql_pedigri(rp), tambo=tambo, max_rows=5)
        if ped["rows"]:
            pedigri = dict(zip(ped["columns"], ped["rows"][0]))
            # Producción real de las ancestras hembras (la "tendencia a producir" medida, no estimada de un catálogo).
            rps = [pedigri.get("madre_rp"), pedigri.get("abuela_rp")]
            rps = [int(x) for x in rps if x is not None]
            prod_anc = {}
            if rps:
                dp = db.run_query(ficha_animal.sql_produccion_ancestras(rps), tambo=tambo, max_rows=10)
                idxp = {c: i for i, c in enumerate(dp["columns"])}
                prod_anc = {r[idxp["rp"]]: dict(zip(dp["columns"], r)) for r in dp["rows"]}
            arbol = herencia.arbol(pedigri, _historia_madres(tambo), prod_anc,
                                   genetica.buscador(configuracion_tambo.rutas_toros(tambo)))
    except Exception as exc:  # noqa: BLE001
        _registrar("_ficha_herencia", exc)
        arbol = None
    try:
        aviso = genetica.resumen(configuracion_tambo.rutas_toros(tambo)).get("aviso_simulado")
    except Exception as exc:  # noqa: BLE001
        _registrar("_ficha_herencia", exc)
        aviso = None      # falta el Excel de toros: la ficha se muestra igual
    return {"herencia": arbol, "genetica_aviso": aviso}


def _ficha_rentabilidad(tambo: str, rp: int) -> dict:
    """Lo que produjo contra lo que costó darle de comer. Depende de tres cosas de afuera: el proveedor del mixer, el
    mapeo de lotes y la planilla de precios."""
    info = db.run_query(ficha_animal.sql_info_general(rp), tambo=tambo)
    if not info["rows"]:
        return {"rentabilidad": None}
    return {"rentabilidad": _rentabilidad_animal(tambo, rp, herd=rebano.por_defecto(tambo),
                                                 info=dict(zip(info["columns"], info["rows"][0])))}


def _aparte(que: str, calcular, tambo: str, rp: int):
    """`calcular(tambo, rp)` en un hilo, para lo que puede pasar los 100 s a los que Cloudflare corta un pedido: el índice
    de mérito compara contra todo el rodeo y la rentabilidad trae del mixer todo lo entregado desde que arrancó. Devuelve
    el dato, o None si todavía se está calculando (la pantalla vuelve a preguntar, sin tocar la base). Si falló, levanta
    el motivo una vez."""
    key = _clave(tambo, f"__ficha_{que}__{rp}")
    dato, _ = _cache_get(key)
    if dato is not None:
        return dato
    with _cache_lock:
        error = _errores_ficha.pop(key, None)
        arrancar = error is None and key not in _refreshing
        if arrancar:
            _refreshing.add(key)

    def worker():
        try:
            _cache_set(key, calcular(tambo, rp))
        except Exception as exc:  # noqa: BLE001
            with _cache_lock:
                _errores_ficha[key] = str(exc)
            _registrar(key, exc)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    if arrancar:
        hilo = threading.Thread(target=worker, daemon=True)
        hilo.start()
        hilo.join(FICHA_ESPERA_CORTA_S)      # lo normal es que salga enseguida
        with _cache_lock:
            error = _errores_ficha.pop(key, None)
    if error is not None:
        raise RuntimeError(error)
    return _cache_get(key)[0]


def _parte_merito(tambo: str, rp: int):
    """El índice, aparte; los eventos (con ellos se dibuja su línea de tiempo) se leen recién al contestar."""
    dato = _aparte("merito", _ficha_merito, tambo, rp)
    return None if dato is None else {**dato, **_ficha_eventos(tambo, rp)}


_PARTES_FICHA = {
    "general": _ficha_general,
    "eventos": _ficha_eventos,
    "merito": _parte_merito,
    "produccion": _ficha_produccion,
    "test": _ficha_test,
    "herencia": _ficha_herencia,
    "rentabilidad": lambda tambo, rp: _aparte("rentabilidad", _ficha_rentabilidad, tambo, rp),
}
# Para las que se calculan aparte: qué decir mientras tanto y qué fue lo que falló.
_FICHA_APARTE = {
    "merito": ("calcular el índice", "Calculando el índice de mérito… Compara contra todo el rodeo y puede tardar unos "
                                     f"minutos; se rehace cada {MERITO_CACHE_TTL_S // 3600} horas."),
    "rentabilidad": ("calcular la rentabilidad", "Calculando la rentabilidad… La primera vez puede tardar unos minutos: "
                                                 "trae todo lo que entregó el mixer desde que arrancó."),
}


@app.get("/api/animal/ficha")
@auth.requiere_rol("admin")
def api_animal_ficha():
    """Ficha individual de un animal por RP: datos generales, historial de
    eventos, producción diaria, condición corporal (BCS), test de leche, índice
    de mérito, herencia y rentabilidad. Con `parte`, solo lo de esa solapa."""
    tambo = _tambo_del_request()
    rp_raw = request.args.get("rp", "").strip()
    if not rp_raw.isdigit():
        return jsonify({"error": "Ingresá un número de RP válido."}), 400
    rp = int(rp_raw)
    parte = request.args.get("parte")
    if parte is not None and parte not in _PARTES_FICHA:
        return jsonify({"error": "La ficha no tiene esa parte."}), 400

    no_esta = {"error": f"No se encontró el animal RP {rp}."}
    if parte is not None:
        try:
            dato = _PARTES_FICHA[parte](tambo, rp)
        except Exception as exc:  # noqa: BLE001
            que = _FICHA_APARTE.get(parte, ("consultar la base",))[0]
            return jsonify({"error": f"No se pudo {que}: {exc}"}), 502
        if dato is not None:
            return jsonify(dato)
        if parte == "general":
            return jsonify(no_esta), 404
        return jsonify({"calentando": True, "mensaje": _FICHA_APARTE[parte][1]}), 202

    # La ficha entera. Los paneles que dependen de cosas de afuera (rentabilidad, índice) van cada uno en su
    # try/except: ninguno puede tirar abajo la ficha, que es universal.
    try:
        salida = _ficha_general(tambo, rp)
        if salida is None:
            return jsonify(no_esta), 404
        salida.update(_ficha_eventos(tambo, rp))
        salida.update(_ficha_produccion(tambo, rp))
        salida.update(_ficha_test(tambo, rp))
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo consultar la base: {exc}"}), 502
    for clave, traer in (("rentabilidad", _ficha_rentabilidad), ("merito", _ficha_merito)):
        try:
            salida.update(traer(tambo, rp))
        except Exception as exc:  # noqa: BLE001
            salida[clave] = {"error": str(exc)}
    salida.update(_ficha_herencia(tambo, rp))
    return jsonify(salida)


@app.get("/api/animal/historico")
def api_animal_historico():
    """PRUEBA DE CONCEPTO: histórico gráfico de una vaca para el operario de la
    sala (tratamientos con medicamentos, producción, eventos reproductivos,
    controles lecheros). Liviano y SIN restricción de rol a propósito: lo abre
    quien trabaja en la rotativa, no solo el admin. Solo lectura."""
    tambo = _tambo_del_request()
    rp_raw = request.args.get("rp", "").strip()
    if not rp_raw.isdigit() or int(rp_raw) <= 0:
        return jsonify({"error": "RP inválido (la vaca sin identificar no tiene historial)."}), 400
    rp = int(rp_raw)

    def filas(d):
        return [dict(zip(d["columns"], r)) for r in d["rows"]]

    try:
        trat = db.run_query(historial_animal.sql_tratamientos(rp), tambo=tambo)
        prod = db.run_query(historial_animal.sql_produccion(rp), tambo=tambo)
        repro = db.run_query(historial_animal.sql_reproduccion(rp), tambo=tambo)
        ctrl = db.run_query(historial_animal.sql_controles(rp), tambo=tambo)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo consultar la base: {exc}"}), 502
    # Quién es (rodeo, días en leche, estado): va bajo el título cuando se abre desde un listado. Si falla, sale sin eso.
    try:
        quien = filas(db.run_query(historial_animal.sql_quien_es(rp), tambo=tambo))
    except Exception as exc:  # noqa: BLE001
        _registrar("api_animal_historico", exc)
        quien = []
    return jsonify({"rp": rp, "tratamientos": filas(trat), "produccion": filas(prod),
                    "reproduccion": filas(repro), "controles": filas(ctrl), "animal": quien[0] if quien else None})


@app.get("/api/predefinidas")
def predefinidas():
    return jsonify([
        {"id": k, "titulo": v["titulo"]} for k, v in CONSULTAS.items()
    ])


def _descripcion_unidades_a_revisar(limites: dict, por_unidad: bool = False) -> str:
    """Qué lista Tareas, con los límites de falla crítica del tambo ({medida: %}; 0 = no se usa). `por_unidad`: en la
    espina, donde cada unidad atiende un puesto de cada lado, se lista por unidad y no por puesto."""
    nombres = {"deslizamientos": "deslizamiento", "bloqueos": "bloqueo"}
    partes = [f"{nombres[m]} en más del {f'{limite:g}'.replace('.', ',')} %" for m, limite in limites.items() if limite]
    donde = "(⚙ Configuración › Ordeño en vivo)"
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
    data, fresca = _cache_get(_clave(tambo, consulta_id), allow_stale=True)
    if not fresca:                    # vencida o sin calcular: se muestra lo último y se recalcula aparte
        if sala == "convencional":
            _refresh_sala_inc_async(tambo)
        else:
            _refresh_async(tambo, consulta_id)
    cfg = unidades_config.leer(tambo, sala)[0]
    limites = {medida: cfg["limites"][medida] for medida in ("deslizamientos", "bloqueos")}
    lados, por_lado = _forma_unidades(tambo, sala)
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
        app.logger.warning("No se pudo leer la renguera de %s", tambo, exc_info=True)
        return {**tarea, "cantidad": 0, "columns": [], "rows": [], "problema": "No se pudieron leer las pasadas de las cámaras."}
    if not pasadas["pasadas"]:
        return {**tarea, "cantidad": 0, "columns": [], "rows": [],
                "problema": f"Todavía no llegaron pasadas de las cámaras en los últimos {p['dias']} días."}
    podal = None
    if pasadas["a_revisar"]:
        podal, fresca = _cache_get(_clave(tambo, tareas.ID_PODAL), allow_stale=True)
        if not fresca:
            _refresh_async(tambo, tareas.ID_PODAL)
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


def _sin_lista(key: str) -> dict:
    """Lo que lleva la tarjeta de una tarea sin datos: «calculando», o por qué no se pudo leer (no un 0, que se leería como
    «todo bien»)."""
    fallo = _fallo_de(key)
    return {"cantidad": 0, "columns": [], "rows": [], "problema": fallo} if fallo else {"calculando": True}


@app.get("/api/tareas")
def api_tareas():
    """Listas de tareas pendientes del rodeo (estilo To-Do de DelPro). Cada
    categoría se sirve del caché; las que aún se están calculando se marcan
    como 'calculando' y el frontend reintenta."""
    tambo = _tambo_del_request()
    salida = []
    renguera = _renguera_a_revisar(tambo)
    if renguera:
        salida.append(renguera)
    for tid, meta in TAREAS.items():
        key = _clave(tambo, f"tarea:{tid}")
        data, fresca = _cache_get(key, allow_stale=True)
        if not fresca:
            _refresh_async(tambo, f"tarea:{tid}")   # vencida o sin calcular: se muestra lo último y se recalcula aparte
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
    key = _clave(tambo, "mantenimiento")
    data, fresca = _cache_get(key, allow_stale=True)
    desc_mant = "Contadores de tubos, pezoneras, lubricadores… que llegaron o están por llegar a su tope (≥85%)."
    if not fresca:
        _refresh_async(tambo, "mantenimiento")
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


@app.get("/api/mantenimiento")
def api_mantenimiento():
    """Contadores de mantenimiento preventivo del equipo de ordeño (tubos
    cortos, pezoneras, lubricadores, etc.), cargados por el operario en DelPro."""
    tambo = _tambo_del_request()
    data = _run_consulta("mantenimiento", tambo)
    return jsonify(data)


def _hace_texto(minutos: int) -> str:
    if minutos < 1:
        return "recién"
    if minutos < 60:
        return f"hace {minutos} min"
    horas = minutos // 60
    if horas < 24:
        return f"hace {horas} h {minutos % 60} min"
    return f"hace {horas // 24} d {horas % 24} h"


@app.get("/api/ordeno")
def api_ordeno():
    """Vacas del ordeño en la rotativa. modo=vivo → solo las que están girando
    ahora (última visita por posición en la última vuelta); si no, la sesión
    completa (último ordeño)."""
    tambo = _tambo_del_request()
    sim = request.args.get("modo") == "simulacion"
    vivo = request.args.get("modo") == "vivo"
    # Una tablet de la rotativa solo mira el ordeño en vivo: la sesión entera es una consulta de minutos (y la simulación
    # parte de ella), así que no la dispara.
    if session.get("rol") in auth.ROLES_DE_TABLET:
        sim, vivo = False, True
    consulta_id = "ordeno" if sim else ("ordeno_vivo" if vivo else "ordeno")
    key = _clave(tambo, consulta_id)

    # Se sirve lo último que haya, para no bloquear, y si venció (o no hay nada) se
    # recalcula en segundo plano. En vivo vence enseguida; la sesión completa, no.
    data, fresh = _cache_get(key, allow_stale=True,
                             ttl=_VIVO_TTL_S if vivo else ORDENO_SESION_TTL_S)
    if not fresh:
        _refresh_async(tambo, consulta_id)
    if data is None:
        return _esperando(key, "Cargando ordeño en vivo…" if vivo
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
        d, fresca = _cache_get(_clave(tambo, cache_id), allow_stale=True, ttl=ttl)
        if not fresca:
            _refresh_async(tambo, cache_id)
        mapa = {}
        if d:
            di = {c: i for i, c in enumerate(d["columns"])}
            for r in d["rows"]:
                mapa[r[di[clave]]] = [_si_no_a_numero(r[di[c]]) for c in cols]
        ik = columns.index(clave)
        columns = columns + cols
        rows = [r + (mapa.get(r[ik]) or list(defecto)) for r in rows]
        return d

    _pegar("ordeno_inc", _INC_COLS, [0] * len(_INC_COLS), "posicion", _CACHE_TTL_S)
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
        **(_de_cuando(key, 180) if vivo else {}),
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


@app.get("/api/rutina/calificacion")
@auth.requiere_rol("admin")
def api_rutina_calificacion():
    try:
        return jsonify(calificacion.para_pantalla(_tambo_del_request()))
    except ValueError as exc:       # sala sin implementar (robot)
        return jsonify({"error": str(exc)}), 400


@app.post("/api/rutina/calificacion")
@auth.requiere_rol("admin")
def api_rutina_calificacion_guardar():
    """Guarda pesos, objetivo y tolerancias de la nota de rutina de este tambo (solo cuerpo JSON)."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "Se espera un cuerpo JSON."}), 400
    tambo = _tambo_del_request()
    try:
        calificacion.guardar(tambo, cuerpo)
        return jsonify(calificacion.para_pantalla(tambo))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.get("/api/rutina/camaras")
def api_rutina_camaras():
    """Cámaras configuradas (nombre de sector + plantilla de link YA armada
    con los datos del NVR, ver configuracion_tambo.plantilla_camara), para el
    popover de "elegí una cámara" al hacer click en la línea de tiempo de una
    sesión. A propósito NO pasa por /api/configuracion (admin-only): un
    operario ve "rutina" pero no "configuracion" (ver auth.PAGINAS_POR_ROL) y
    tiene que poder abrir la cámara igual, sin el rol admin.

    OJO DE SEGURIDAD: la plantilla devuelta trae el usuario/contraseña del
    NVR ya insertados (sin ellos el link no sirve para nada) -- cualquiera con
    acceso a "Rutina de ordeño", incluido el operario, puede verlos. Mismo
    criterio ya aceptado por el tambo para la contraseña general de
    configuracion_tambo.py (ver el docstring del módulo): la comodidad de un
    click pesa más que ocultar una credencial que de todos modos hace falta
    para mirar la cámara."""
    tambo = _tambo_del_request()
    cfg = configuracion_tambo.config_de(tambo)
    camaras = cfg.get("camaras") or []
    salida = [{"nombre": c.get("nombre"),
               "url": configuracion_tambo.plantilla_camara(tambo, c.get("canal"))}
              for c in camaras]
    # Ventana alrededor del click (ver configuracion_tambo.CAMARA_SEG_*),
    # editable por tambo -- el frontend arma {INICIO}/{FIN} con esto, no con
    # un número fijo. `is None`, no `or`: 0 es un valor válido (sin margen)
    # y "0 or DEFECTO" lo pisaría con el de fábrica por tratarlo como vacío.
    seg_antes = cfg.get("camara_seg_antes")
    seg_despues = cfg.get("camara_seg_despues")
    return jsonify({
        "camaras": salida,
        "camara_seg_antes": seg_antes if seg_antes is not None else configuracion_tambo.CAMARA_SEG_ANTES_DEFECTO,
        "camara_seg_despues": seg_despues if seg_despues is not None else configuracion_tambo.CAMARA_SEG_DESPUES_DEFECTO,
    })


# Ruta al binario de ffmpeg -- no se asume que está en el PATH del sistema
# (verificado en la PC de desarrollo: no lo está). FFMPEG_PATH permite
# apuntar al .exe directo sin tener que tocar el PATH de Windows en
# SERVER-DELPRO. Mismo criterio que el resto de la app para todo lo que
# depende de la instalación de CADA máquina: variable de entorno, no una
# ruta hardcodeada (ver CLAUDE.md, sección Credenciales).
FFMPEG_PATH = os.environ.get("FFMPEG_PATH", "ffmpeg")
_FFMPEG_BOUNDARY = b"lactiaframe"


@app.get("/api/rutina/camara_stream")
def api_rutina_camara_stream():
    """Reemite un link RTSP (armado por /api/rutina/camaras, ver
    plantilla_camara) como MJPEG por HTTP -- lo único que un navegador puede
    mostrar sin plugins. Ningún navegador reproduce rtsp:// directo; ffmpeg
    hace la conversión al vuelo, sin guardar nada en disco.

    VERIFICADO 09/09/2026 contra el Dahua real de producción (instalando
    ffmpeg 9.0.1 en la PC de desarrollo y probando el mismo pipeline
    stdout→cola→recorte de frames de acá abajo, sin pasar por Flask): 5
    frames JPEG reales de la cámara, con sus marcadores FFD8/FFD9 intactos.
    Ahí se encontró que "-stimeout" (usado en un intento anterior) ya no
    existe en ffmpeg moderno -- tira "Unrecognized option" y no arranca
    nada; el nombre actual es "-timeout" (ver más abajo).

    Un proceso de ffmpeg por pedido, sin cola ni límite de concurrencia (a
    diferencia de las consultas a DDM): no pega contra la misma SQL Express
    frágil, y el uso esperado es un operario mirando una cámara a la vez, no
    tráfico concurrente. Se mata el proceso apenas el navegador cierra la
    conexión (al cerrar la ventanita, ver el generador más abajo) para no
    dejar ffmpeg corriendo de fondo en una máquina que ya anda justa de
    recursos."""
    url = request.args.get("url")
    if not url:
        return jsonify({"error": "Falta el parámetro url"}), 400
    if not shutil.which(FFMPEG_PATH) and not os.path.isfile(FFMPEG_PATH):
        return jsonify({"error": f"No se encontró ffmpeg ({FFMPEG_PATH!r}). "
                                  "Instalalo y, si no queda en el PATH del sistema, "
                                  "seteá la variable de entorno FFMPEG_PATH con la ruta al .exe."}), 500

    proc = subprocess.Popen(
        [FFMPEG_PATH,
         "-rtsp_transport", "tcp",  # más confiable que UDP para esto -- menos frames rotos
         # 5s de timeout de conexión RTSP (en microsegundos). "-stimeout" (el
         # nombre viejo) YA NO EXISTE en ffmpeg moderno -- probado en la
         # práctica (09/09/2026, build 9.0.1 de winget): tira "Unrecognized
         # option" y no arranca nada. "-timeout" es el nombre actual.
         "-timeout", "5000000",
         "-i", url,
         "-an",                      # sin audio: no hace falta para revisar rutina, y es más liviano
         "-f", "mjpeg", "-q:v", "6", "-r", "8",
         "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )

    # `proc.stdout.read()` bloquea sin límite si el NVR no contesta -- el
    # "-timeout" de arriba debería cortarlo solo, pero no hay que confiar
    # SOLO en que ffmpeg lo respete (varía según versión/build). Un hilo
    # aparte hace la lectura bloqueante y la vuelca a una cola; `_proximo_frame`
    # espera con un tope (`TIMEOUT_SIN_DATOS_S`) -- si no llega NADA en ese
    # lapso, se da por muerta la conexión y se corta. Sin esto, un pedido
    # colgado se queda ocupando un worker de Waitress para siempre, y con
    # pocos workers eso frena el resto de la app entera, no solo la ventanita
    # (bug real, reportado 09/09/2026: "queda pegado y bloquea todo").
    TIMEOUT_SIN_DATOS_S = 8
    cola: "queue.Queue[bytes]" = queue.Queue(maxsize=64)
    stderr_lineas: list[str] = []

    def leer_stdout():
        try:
            while True:
                trozo = proc.stdout.read(4096)
                cola.put(trozo)
                if not trozo:
                    break
        except Exception as exc:  # noqa: BLE001
            _registrar("leer_stdout", exc)
            cola.put(b"")

    def leer_stderr():
        # Para poder devolver el motivo REAL cuando ffmpeg no da ningún frame
        # (antes se descartaba con DEVNULL y solo quedaba adivinar entre "no
        # está instalado" / "no llega a la red" / nada más específico).
        # 60 líneas alcanzan de sobra: el cartel de versión son ~15 y el
        # error real aparece enseguida después.
        try:
            for _ in range(60):
                linea = proc.stderr.readline()
                if not linea:
                    break
                stderr_lineas.append(linea.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=leer_stdout, daemon=True).start()
    threading.Thread(target=leer_stderr, daemon=True).start()

    buffer = b""

    def proximo_frame():
        """Un frame JPEG completo (bytes, con sus propios FFD8/FFD9 -- ver
        más abajo por qué), o None si se agotó el tiempo sin datos o ffmpeg
        cerró sin dar nada más. Se llama tanto ANTES de decidir la respuesta
        (para no mandar un 200 vacío si en realidad falló) como DESPUÉS, ya
        en el generador, para cada frame siguiente."""
        nonlocal buffer
        while True:
            # ffmpeg con "-f mjpeg" larga frames JPEG crudos, sin envolver --
            # cada uno se reconoce por sus propios marcadores FFD8 (inicio) /
            # FFD9 (fin).
            inicio = buffer.find(b"\xff\xd8")
            fin = buffer.find(b"\xff\xd9", inicio + 2) if inicio != -1 else -1
            if inicio != -1 and fin != -1:
                frame = buffer[inicio:fin + 2]
                buffer = buffer[fin + 2:]
                return frame
            try:
                trozo = cola.get(timeout=TIMEOUT_SIN_DATOS_S)
            except queue.Empty:
                return None
            if not trozo:
                return None
            buffer += trozo

    # Se espera el PRIMER frame antes de devolver nada: si no llega, se puede
    # todavía contestar un error de verdad (con el motivo real de ffmpeg) en
    # vez de un 200 "exitoso" con el cuerpo vacío -- una vez que arranca la
    # respuesta multipart no se puede cambiar de código de estado.
    primer_frame = proximo_frame()
    if primer_frame is None:
        proc.kill()
        proc.wait()
        detalle = "".join(stderr_lineas).strip()
        mensaje = (f"No se pudo obtener video de la cámara. ffmpeg dijo: "
                   f"{detalle[-500:]}" if detalle else
                   "No se pudo obtener video de la cámara, y ffmpeg no dio ningún "
                   "detalle -- puede ser que este servidor no tenga acceso de red al NVR.")
        return jsonify({"error": mensaje}), 502

    def generar():
        try:
            frame = primer_frame
            while frame is not None:
                yield (b"--" + _FFMPEG_BOUNDARY + b"\r\n"
                       b"Content-Type: image/jpeg\r\n"
                       b"Content-Length: " + str(len(frame)).encode() + b"\r\n\r\n"
                       + frame + b"\r\n")
                frame = proximo_frame()
        finally:
            # Se ejecuta al terminar solo, si el navegador cierra la conexión
            # a mitad de camino (Werkzeug cierra el generador, lo que dispara
            # este finally), o si se cortó por el timeout de arriba -- ffmpeg
            # no debe quedar corriendo de más en ningún caso.
            proc.kill()
            proc.wait()

    return Response(generar(),
                     mimetype=f"multipart/x-mixed-replace; boundary={_FFMPEG_BOUNDARY.decode()}")


@app.get("/api/rutina/grupos")
def api_rutina_grupos():
    """Grupos activos hoy (con cantidad de animales), para el selector de
    'qué grupos incluir' en el análisis de rutina."""
    tambo = _tambo_del_request()
    data = _run_consulta("rutina_grupos", tambo, salas.de(tambo).sql_grupos())
    return jsonify(data)


@app.get("/api/rutina")
def api_rutina():
    """Análisis de rutina de ordeño (identificación → colocación → retiro) de
    un día completo, separado en sesiones y puntuado 0-100%."""
    tambo = _tambo_del_request()
    grupos = _grupos_de_request(tambo)
    fecha = request.args.get("fecha")
    if not fecha:
        kpis = _kpis(tambo)
        if not kpis or not kpis.get("fecha_dato"):
            return _sin_fecha_por_defecto(tambo, kpis, "Elegí una fecha.")
        fecha = str(kpis["fecha_dato"])[:10]
    try:
        fecha = rutina.validar_fecha(fecha)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    key = _clave(tambo, f"rutina:{fecha}")
    data, fresh = _cache_get(key, allow_stale=True)
    if data is None:
        _refresh_rutina_async(tambo, fecha)
        return _esperando(key, "Calculando rutina de ordeño…")
    if not fresh:
        _refresh_rutina_async(tambo, fecha)

    identificacion_pct = _identificacion_pct_de(tambo, fecha, fecha, fecha)
    try:
        resultado = salas.de(tambo).analizar_dia(tambo, data["columns"], data["rows"], fecha,
                                                 grupos, calificacion.pesos_guardados(tambo),
                                                 max_sesiones=_max_sesiones(tambo),
                                                 nombres=_nombres_grupos(tambo),
                                                 umbral_prep_s=_umbral_prep_guardado(tambo),
                                                 identificacion_pct=identificacion_pct)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 500
    resultado["incompleto"] = data.get("truncated", False)
    resultado["aviso_rodeos"] = _aviso_rodeos(tambo, grupos)
    # Ordeños sin NINGUNA lectura de collar (ver rutina.sql_sin_id): invisibles
    # para `sql_rutina` a propósito (no hay tramo identificación→colocación
    # que puntuar), pero el tambo necesita verlos para investigar la causa, no
    # solo el % agregado. Solo rotativa (ver _refresh_sin_id_async); se asigna
    # cada uno a SU sesión por ventana de horario, igual que ya se separan las
    # sesiones del día en `_separar_sesiones`.
    if tambos.tipo_sala(tambo) == "rotativa" and resultado.get("sesiones"):
        sin_id_key = _clave(tambo, f"sin_id:{fecha}")
        sin_id_data, _ = _cache_get(sin_id_key, allow_stale=True)
        if sin_id_data is None:
            _refresh_sin_id_async(tambo, fecha)
            # A diferencia de la consulta principal (que responde 202
            # "calentando" y el frontend reintenta solo), esta va aparte y
            # SÍ devuelve 200 con la sesión ya armada -- para no bloquear
            # toda la pantalla por un dato secundario. Pero eso dejaba al
            # frontend sin forma de saber que tenía que reintentar, y
            # "sin identificar" quedaba pegado en 0 hasta que el usuario
            # recargaba a mano (reportado 09/09/2026). Esta bandera es la
            # señal para que reintente solo, ver cargarRutina en index.html.
            resultado["sin_id_pendiente"] = True
        else:
            # `db.run_query` ya devuelve las fechas como string ISO (ver
            # db._to_jsonable), así que comparan cronológicamente con `<`/`<=`
            # tal cual, sin volver a parsear -- mismo truco que ya usa
            # `s["inicio"]`/`s["fin"]`, que salen igual de `_analizar_sesion`.
            for s in resultado["sesiones"]:
                s["sin_lectura"] = [
                    {"puesto": r[0], "rp": r[1], "hora_coloc": r[2], "hora_fin": r[3], "hora": r[4]}
                    for r in sin_id_data["rows"] if s["inicio"] <= r[4] < s["fin"]]
    return jsonify(resultado)


EVOLUCION_DIAS_DEFECTO = 365      # rango por defecto si no se pide uno explícito
EVOLUCION_MAX_PUNTOS = 60         # tope de muestras: a más rango, intervalo más grande
EVOLUCION_TTL_S = 30 * 24 * 3600  # un día pasado ya cerrado no cambia: cache larga


@app.get("/api/rutina/evolucion")
@auth.requiere_rol("admin")
def api_rutina_evolucion():
    """Evolución del score de rutina en un rango de fechas: si el rango es
    corto se muestra día por día, si es largo se muestrea (mismo intervalo en
    días, tope ~60 puntos) para no lanzar cientos de consultas pesadas. Cada
    punto reutiliza el mismo caché por fecha que /api/rutina y se completa
    progresivamente en segundo plano."""
    tambo = _tambo_del_request()
    grupos = _grupos_de_request(tambo)

    hasta = request.args.get("hasta")
    if hasta:
        try:
            hasta = rutina.validar_fecha(hasta)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        fecha_fin = datetime.datetime.strptime(hasta, "%Y-%m-%d")
    else:
        kpis = _kpis(tambo)
        if not kpis or not kpis.get("fecha_dato"):
            return _sin_fecha_por_defecto(tambo, kpis, "Elegí la fecha «Hasta» y tocá «Aplicar».")
        fecha_fin = datetime.datetime.strptime(str(kpis["fecha_dato"])[:10], "%Y-%m-%d")

    desde = request.args.get("desde")
    if desde:
        try:
            desde = rutina.validar_fecha(desde)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        fecha_ini = datetime.datetime.strptime(desde, "%Y-%m-%d")
    else:
        fecha_ini = fecha_fin - datetime.timedelta(days=EVOLUCION_DIAS_DEFECTO)

    if fecha_ini > fecha_fin:
        fecha_ini, fecha_fin = fecha_fin, fecha_ini

    total_dias = (fecha_fin - fecha_ini).days
    intervalo_dias = max(1, math.ceil((total_dias + 1) / EVOLUCION_MAX_PUNTOS))
    fechas, f = [], fecha_fin
    while f >= fecha_ini:
        fechas.append(f.strftime("%Y-%m-%d"))
        f -= datetime.timedelta(days=intervalo_dias)
    fechas.reverse()

    tope = _max_sesiones(tambo)
    nombres_grupos = _nombres_grupos(tambo)
    pesos, umbral_prep_s = calificacion.pesos_guardados(tambo), _umbral_prep_guardado(tambo)
    # Un solo caché de identificación para TODO el rango (no uno por fecha):
    # `sql_identificacion` ya trae un renglón por día, así que alcanza con
    # pedirla una vez — ver `_identificacion_pct_de`.
    rango_desde, rango_hasta = (fechas[0], fechas[-1]) if fechas else (None, None)
    puntos, sesiones_todas, lanzadas, dias_incompletos, con_fallo = [], [], 0, [], []
    for fecha in fechas:
        data, _ = _cache_get(_clave(tambo, f"rutina:{fecha}"), allow_stale=True, ttl=EVOLUCION_TTL_S)
        if data is None:
            fallo = _fallo_de(_clave(tambo, f"rutina:{fecha}"))
            if fallo:
                con_fallo.append(fallo)
            elif lanzadas < 3:  # de a poco: es un solo SQL Express compartido
                _refresh_rutina_async(tambo, fecha)
                lanzadas += 1
            continue
        if data.get("truncated"):
            dias_incompletos.append(fecha)
        identificacion_pct = _identificacion_pct_de(tambo, rango_desde, rango_hasta, fecha)
        try:
            punto = salas.de(tambo).resumen_dia(tambo, data["columns"], data["rows"], fecha, grupos, pesos,
                                                max_sesiones=tope, nombres=nombres_grupos,
                                                umbral_prep_s=umbral_prep_s,
                                                identificacion_pct=identificacion_pct)
        except Exception as exc:  # noqa: BLE001
            _registrar("api_rutina_evolucion", exc)
            punto = None
        if punto:
            sesiones_todas.extend(punto.pop("detalle_sesiones"))
            puntos.append(punto)

    listas = sum(1 for f in fechas
                 if _cache_get(_clave(tambo, f"rutina:{f}"), allow_stale=True, ttl=EVOLUCION_TTL_S)[0] is not None)
    if con_fallo and len(con_fallo) == len(fechas):
        return jsonify({"error": con_fallo[0]}), 503
    aviso = " ".join(t for t in (_aviso_rodeos(tambo, grupos), f"{len(con_fallo)} fecha(s) sin leer. {con_fallo[0]}" if con_fallo else None) if t)
    return jsonify({
        "puntos": puntos, "sesiones": sesiones_todas, "desde": fechas[0] if fechas else None,
        "hasta": fechas[-1] if fechas else None, "intervalo_dias": intervalo_dias,
        "total_puntos": len(fechas), "listas": listas, "calculando": listas + len(con_fallo) < len(fechas),
        "dias_incompletos": dias_incompletos, "aviso_rodeos": aviso or None,
    })


CICLA_CACHE_TTL_S = 600  # 10 min: no tiene sentido reloguear en CICLA en cada pedido


def _refresh_cicla_async(desde, hasta):
    key = f"cicla:{desde.isoformat()}:{hasta.isoformat()}"
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            usuario, password = cicla.credenciales()
            cargas, incompleto = cicla.obtener_cargas(desde, hasta, usuario, password)
            _cache_set(key, {"cargas": cargas, "incompleto": incompleto})
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


INCIDENTES_CACHE_TTL_S = 900  # 15 min: las incidencias del equipo cambian de a poco


def _refresh_incidentes_async(tambo, desde, hasta):
    key = f"{tambo}:incidentes_dia:{desde.isoformat()}:{hasta.isoformat()}"
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            data = db.run_query(sql_incidentes_diarios(desde.isoformat(), hasta.isoformat()),
                                 tambo=tambo)
            _cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@app.get("/api/ordeno/incidentes_dia")
@auth.requiere_rol("admin")
def api_ordeno_incidentes_dia():
    """Incidencias del equipo de ordeño por día (% de ordeños afectados),
    para un rango de fechas elegible — bloqueos, deslizamientos, patadas,
    modo manual y recolocaciones. Base para el gráfico de líneas equivalente
    al "Incidentes de ordeño" de DelPro (que lo muestra de barras)."""
    tambo = _tambo_del_request()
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
    data, fresh = _cache_get(key, allow_stale=True, ttl=INCIDENTES_CACHE_TTL_S)
    if data is None:
        _refresh_incidentes_async(tambo, desde, hasta)
        return _esperando(key, "Calculando incidencias del equipo…")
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


def _refresh_rendimiento_async(tambo, desde, hasta):
    key = f"{tambo}:rendimiento:{desde.isoformat()}:{hasta.isoformat()}"
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _cache_set(key, _traer_rendimiento(tambo, desde, hasta))
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@app.get("/api/rutina/rendimiento")
@auth.requiere_rol("admin")
def api_rutina_rendimiento():
    """"Rendimiento Sala": throughput de la rotativa por sesión, para un
    rango de fechas elegible — rotaciones, ordeños/hora, producción,
    identificados/desconocidos. Réplica gráfica del reporte denso de DelPro."""
    tambo = _tambo_del_request()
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
    if (hasta - desde).days > rutina.RANGO_RENDIMIENTO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {rutina.RANGO_RENDIMIENTO_MAX_DIAS} días "
                                 "(la consulta escanea todas las visitas)."}), 400

    key = f"{tambo}:rendimiento:{desde.isoformat()}:{hasta.isoformat()}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=RENDIMIENTO_CACHE_TTL_S)
    if data is None:
        _refresh_rendimiento_async(tambo, desde, hasta)
        return _esperando(key, "Calculando rendimiento de sala…")
    if not fresh:
        _refresh_rendimiento_async(tambo, desde, hasta)

    visitas, ident = data["visitas"], data.get("ident")
    sesiones = salas.de(tambo).analizar_rendimiento(tambo, visitas["columns"], visitas["rows"],
                                                    desde.isoformat(), hasta.isoformat(),
                                                    max_sesiones=_max_sesiones(tambo),
                                                    nombres=_nombres_grupos(tambo),
                                                    grupos_ordene=_grupos_ordene(tambo))
    # None = esta sala no calcula identificación, o la consulta falló: el
    # frontend muestra "no disponible" en vez de un 100% que no midió nada.
    # Dispatch por sala: la consulta y las columnas que arma cada una son
    # distintas (`salas.convencional.sql_identificacion` separa sin_lectura de
    # desconocido; `rutina.sql_identificacion` no) — un `armar_identificacion`
    # fijo rompía con KeyError en cuanto la convencional dejó de mandar `None`.
    identificacion = (salas.de(tambo).armar_identificacion(ident["columns"], ident["rows"])
                      if ident else None)
    return jsonify({"desde": desde.isoformat(), "hasta": hasta.isoformat(), "sesiones": sesiones,
                    "identificacion": identificacion,
                    "truncated": visitas.get("truncated", False)})


@app.get("/api/rutina/resumen_dia")
@auth.requiere_rol("admin")
def api_rutina_resumen_dia():
    """Réplica del reporte "Rendimiento de Ordeño" de DelPro para UN día:
    una fila por grupo (ordeños, producción, velocidad, tiempos, retiradas)
    más los totales (identificación, ocupación) y, además, `sesiones`: una
    fila por sesión de ordeño de ese día (rotaciones, horas, producción, igual
    que la tabla densa "por sala/fecha/sesión" del reporte de DelPro). Mismo
    caché que /api/rutina/rendimiento (mismas visitas, pidiendo
    desde=hasta=fecha) — no es una consulta nueva."""
    tambo = _tambo_del_request()
    try:
        fecha = (datetime.datetime.strptime(request.args["fecha"], "%Y-%m-%d").date()
                 if request.args.get("fecha") else _ultimo_dia_datos(tambo))
    except ValueError:
        return jsonify({"error": "Fecha inválida (se espera AAAA-MM-DD)."}), 400

    key = f"{tambo}:rendimiento:{fecha.isoformat()}:{fecha.isoformat()}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=RENDIMIENTO_CACHE_TTL_S)
    if data is None:
        _refresh_rendimiento_async(tambo, fecha, fecha)
        return _esperando(key, "Calculando rendimiento de ordeño…")
    if not fresh:
        _refresh_rendimiento_async(tambo, fecha, fecha)

    visitas = data["visitas"]
    resumen = salas.de(tambo).resumen_grupos_dia(tambo, visitas["columns"], visitas["rows"],
                                                 fecha.isoformat(),
                                                 grupos_ordene=_grupos_ordene(tambo),
                                                 nombres=_nombres_grupos(tambo))
    sesiones = salas.de(tambo).analizar_rendimiento(tambo, visitas["columns"], visitas["rows"],
                                                    fecha.isoformat(), fecha.isoformat(),
                                                    max_sesiones=_max_sesiones(tambo),
                                                    nombres=_nombres_grupos(tambo),
                                                    grupos_ordene=_grupos_ordene(tambo))
    return jsonify({"fecha": fecha.isoformat(), "sesiones": sesiones, **resumen})


# --- Devolución semanal de la rutina de ordeño -------------------------------
# El cálculo es `devolucion.py` (puro) y lo que carga el tambo, `devolucion_config.py`. Acá se guardan los ordeños crudos
# de cada semana (lunes a domingo, con márgenes) y se calcula en cada pedido: así un nombre o un imprevisto recién
# guardado se ve sin volver a la base.
DEVOLUCION_CACHE_TTL_S = 900
DEVOLUCION_SEMANAS_GUARDADAS = 4          # por tambo: cada una son decenas de miles de ordeños en memoria
_errores_devolucion: dict[str, str] = {}  # consulta que falló sin tener nada guardado: se informa una vez


def _ultimo_dia_devolucion(tambo: str) -> datetime.date:
    """El último día completo, para saber qué semana mostrar sin que la pidan. Va aparte de `_ultimo_dia_datos` (el del
    Tablero) y se vuelve a leer cada `DEVOLUCION_CACHE_TTL_S`: así la semana nueva aparece sola. Se podrían unir."""
    def traer():
        # Con el rebaño declarado del tambo: sin él se deduce de una tabla que una sala en espina no tiene.
        data = db.run_query(conciliacion.sql_dias_animaldaily(rebano.por_defecto(tambo)), tambo=tambo, max_rows=60)
        return {"fecha": conciliacion.ultimo_dia_completo(data)["fecha"]}

    try:
        fecha = _cache_o_traer(f"{tambo}:devolucion_ultimo_dia", DEVOLUCION_CACHE_TTL_S, traer)["fecha"]
    except Exception as exc:  # noqa: BLE001
        _registrar("_ultimo_dia_devolucion", exc)
        fecha = None
    return datetime.date.fromisoformat(str(fecha)[:10]) if fecha else datetime.date.today()


def _semana_devolucion(tambo: str) -> datetime.date:
    """El lunes de la semana pedida en `?semana=` (sirve cualquier día de ella); sin pedirla, la última completa."""
    texto = request.args.get("semana", "")
    if not texto:
        return devolucion.semana_defecto(_ultimo_dia_devolucion(tambo))
    dia = datetime.date.fromisoformat(texto)
    if not 2000 <= dia.year <= 2100:
        raise ValueError(texto)
    return dia - datetime.timedelta(days=dia.weekday())


def _clave_devolucion(tambo: str, lunes: datetime.date) -> str:
    return f"{tambo}:devolucion:{lunes.isoformat()}"


def _refrescar_devolucion(tambo: str, lunes: datetime.date, en_uso: set):
    """Trae en segundo plano los ordeños de una semana. `en_uso`: las claves del pedido, que no se sueltan al hacer
    lugar."""
    clave = _clave_devolucion(tambo, lunes)
    with _cache_lock:
        if clave in _refreshing:
            return
        _refreshing.add(clave)

    def worker():
        try:
            domingo = lunes + datetime.timedelta(days=6)
            data = db.run_query(salas.de(tambo).sql_devolucion(lunes.isoformat(), domingo.isoformat()),
                                tambo=tambo, max_rows=rutina.MAX_FILAS_DIA * 9)
            _cache_set(clave, data)
            prefijo = f"{tambo}:devolucion:"
            with _cache_lock:
                _errores_devolucion.pop(clave, None)
                guardadas = [k for k in _cache if k.startswith(prefijo)]
                prescindibles = sorted((k for k in guardadas if k not in en_uso), key=lambda k: _cache[k][0])
                for k in prescindibles[:max(0, len(guardadas) - DEVOLUCION_SEMANAS_GUARDADAS)]:
                    del _cache[k]
        except Exception as exc:  # noqa: BLE001
            with _cache_lock:
                if clave not in _cache:
                    _errores_devolucion[clave] = str(exc)
            _registrar(clave, exc)
        finally:
            with _cache_lock:
                _refreshing.discard(clave)

    threading.Thread(target=worker, daemon=True).start()


def _semanas_devolucion(tambo: str, lunes: list):
    """`(datos de cada semana pedida, actualizando, None)`: `actualizando` es True si alguna estaba vencida (se muestra
    lo guardado mientras se vuelve a leer). Mientras falte alguna, `(None, False, respuesta)`: 202 «calculando», o 502 si
    su consulta falló (el pedido siguiente vuelve a probar)."""
    claves = [_clave_devolucion(tambo, d) for d in lunes]
    leidas = [_cache_get(c, allow_stale=True, ttl=DEVOLUCION_CACHE_TTL_S) for c in claves]
    with _cache_lock:
        errores = [_errores_devolucion.pop(c) for c, (data, _) in zip(claves, leidas)
                   if data is None and c in _errores_devolucion]
    if errores:
        return None, False, (jsonify({"error": f"No se pudo leer la base de datos: {errores[0]}"}), 502)
    for dia, (data, fresca) in zip(lunes, leidas):
        if data is None or not fresca:
            _refrescar_devolucion(tambo, dia, set(claves))
    if any(data is None for data, _ in leidas):
        return None, False, (jsonify({"calentando": True, "semana": lunes[-1].isoformat(),
                                      "mensaje": "Leyendo los ordeños de la semana…"}), 202)
    return [data for data, _ in leidas], not all(fresca for _, fresca in leidas), None


def _por_lado_devolucion(tambo: str, sala: str) -> int:
    return sala_convencional.configuracion(tambo)["puestos_por_lado"] if sala == "convencional" else 0


@app.get("/api/rutina/devolucion")
@auth.requiere_rol("admin")
def api_rutina_devolucion():
    """«Devolución semanal»: vacas por hora por turno y día, bretes o vueltas, fases contra los objetivos del tambo y
    operarios de fosa por sector, de una semana contra la anterior (ver `devolucion.analizar_semana`)."""
    tambo = _tambo_del_request()
    try:
        lunes = _semana_devolucion(tambo)
    except ValueError:
        return jsonify({"error": "Semana inválida (se espera AAAA-MM-DD)."}), 400
    datos, actualizando, espera = _semanas_devolucion(tambo, [lunes - datetime.timedelta(days=7), lunes])
    if espera:
        return espera
    anterior, actual = datos
    sala = tambos.tipo_sala(tambo)
    cfg, problema = devolucion_config.leer(tambo)
    resultado = devolucion.analizar_semana(
        devolucion.preparar(actual["columns"], actual["rows"]),
        devolucion.preparar(anterior["columns"], anterior["rows"]),
        lunes, sala, cfg, _por_lado_devolucion(tambo, sala),
        cortada=bool(actual.get("truncated") or anterior.get("truncated")))
    return jsonify({**resultado, "problema_config": problema, "actualizando": actualizando})


@app.get("/api/rutina/devolucion/turno")
@auth.requiere_rol("admin")
def api_rutina_devolucion_turno():
    """Un turno de la semana, brete por brete y vaca por vaca (solo la sala en espina)."""
    tambo = _tambo_del_request()
    if tambos.tipo_sala(tambo) != "convencional":
        return jsonify({"error": "El detalle por brete es de la sala en espina."}), 404
    try:
        lunes = _semana_devolucion(tambo)
    except ValueError:
        return jsonify({"error": "Semana inválida (se espera AAAA-MM-DD)."}), 400
    # Las mismas dos semanas que la pantalla: de ellas salen las horas que numeran los turnos.
    datos, _, espera = _semanas_devolucion(tambo, [lunes - datetime.timedelta(days=7), lunes])
    if espera:
        return espera
    cfg, _ = devolucion_config.leer(tambo)
    anterior, actual = (devolucion.preparar(d["columns"], d["rows"]) for d in datos)
    pedido = request.args.get("turno", "")
    turno = next((t for t in devolucion.turnos(actual, "convencional", cfg["dia_arranca"], referencia=anterior)
                  if t["id"] == pedido), None)
    if turno is None:
        return jsonify({"error": "Ese turno no está en la semana."}), 404
    por_lado = _por_lado_devolucion(tambo, "convencional")
    return jsonify({"turno": pedido, "bretes": devolucion.detalle_turno(turno, por_lado, cfg["sectores"])})


@app.get("/api/rutina/devolucion/config")
@auth.requiere_rol("admin")
def api_rutina_devolucion_config():
    tambo = _tambo_del_request()
    sala = tambos.tipo_sala(tambo)
    cfg, problema = devolucion_config.leer(tambo)
    return jsonify({"config": cfg, "problema": problema, "sala": sala, "por_lado": _por_lado_devolucion(tambo, sala)})


def _guardar_en_devolucion(guardar):
    """Los POST de la devolución: solo cuerpo JSON; `guardar(tambo, cuerpo)` devuelve la configuración que quedó."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "Se espera un cuerpo JSON."}), 400
    try:
        return jsonify({"config": guardar(_tambo_del_request(), cuerpo)})
    except devolucion_config.ArchivoDanado as exc:
        return jsonify({"error": str(exc)}), 409
    except devolucion_config.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/rutina/devolucion/config")
@auth.requiere_rol("admin")
def api_rutina_devolucion_config_guardar():
    return _guardar_en_devolucion(lambda tambo, c: devolucion_config.guardar(tambo, c.get("cambios")))


@app.post("/api/rutina/devolucion/imprevisto")
@auth.requiere_rol("admin")
def api_rutina_devolucion_imprevisto():
    """Marca o saca a mano el imprevisto de un turno (`imprevisto` null: vuelve a lo automático)."""
    return _guardar_en_devolucion(lambda tambo, c: devolucion_config.marcar_imprevisto(
        tambo, c.get("turno"), c.get("imprevisto"), c.get("nota") or ""))


# --- Análisis por unidad de ordeño ------------------------------------------
# El cálculo es `unidades.py` (puro) y lo que se ajusta, `unidades_config.py`. Se guarda el armado por día, unidad y
# puesto de una ventana de al menos dos semanas, y el puntaje se calcula en cada pedido: así otras fechas dentro de esa
# ventana, o un peso recién cambiado, no vuelven a la base.
UNIDADES_CACHE_TTL_S = 900
UNIDADES_DIAS = 7                  # lo que se muestra sin pedir fechas
UNIDADES_VENTANA_MIN = 14          # lo que se trae como mínimo
UNIDADES_MAX_DIAS = 28
UNIDADES_MAX_FILAS = 400_000       # 28 días de la rotativa son ~145.000 ordeños
UNIDADES_GUARDADOS = 3             # armados por tambo
UNIDADES_PAUSA_ENTRE_DIAS_S = 0.05  # respiro entre días, para que entre lo que estaba esperando la base
_errores_unidades: dict[str, str] = {}   # por qué falló la última lectura de cada clave (se borra cuando una sale bien)


def _fecha_y_hora(momento: float) -> str:
    """«jue 03/12 a las 14:20»: con el día y la fecha, nunca «hoy» ni «ayer»."""
    t = datetime.datetime.fromtimestamp(momento)
    return f"{('lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom')[t.weekday()]} {t:%d/%m} a las {t:%H:%M}"


def _fechas_unidades(tambo: str) -> tuple:
    """`(desde, hasta)` pedidos; sin pedirlos, los últimos `UNIDADES_DIAS` días completos."""
    textos = request.args.get("desde", ""), request.args.get("hasta", "")
    try:
        desde, hasta = (datetime.date.fromisoformat(t) if t else None for t in textos)
    except ValueError:
        raise ValueError("Fecha inválida (se espera AAAA-MM-DD).") from None
    # Antes de hacer cuentas con ellas: una fecha del año 1 se sale del calendario al restarle días.
    if any(d is not None and not 2000 <= d.year <= 2100 for d in (desde, hasta)):
        raise ValueError("Fecha fuera de rango.")
    hasta = hasta or _ultimo_dia_devolucion(tambo)
    desde = desde or hasta - datetime.timedelta(days=UNIDADES_DIAS - 1)
    if desde > hasta:
        raise ValueError("La fecha de inicio es posterior a la de fin.")
    if (hasta - desde).days >= UNIDADES_MAX_DIAS:
        raise ValueError(f"Se pueden ver hasta {UNIDADES_MAX_DIAS} días por vez.")
    return desde, hasta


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


@app.get("/api/rutina/unidades")
@auth.requiere_rol("admin")
def api_rutina_unidades():
    """«Unidades»: puntaje de cada unidad de ordeño (incidentes, flujos y leche, contra la unidad típica y por vaca), el
    detalle de cada una, el mapa por día y, en la espina, cada lado (ver `unidades.analizar`)."""
    tambo = _tambo_del_request()
    try:
        desde, hasta = _fechas_unidades(tambo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    sala = tambos.tipo_sala(tambo)
    cfg, problema = unidades_config.leer(tambo, sala)
    lados, por_lado = _forma_unidades(tambo, sala)
    ventana_desde = min(desde, hasta - datetime.timedelta(days=UNIDADES_VENTANA_MIN - 1))
    clave = _clave_unidades(tambo, ventana_desde, hasta, sala, lados, por_lado, cfg["compartidas"])
    if request.args.get("reintentar"):                    # lo pidió una persona: no espera
        with _cache_lock:
            _fallos.pop(clave, None)
            _motivos.pop(clave, None)
            _errores_unidades.pop(clave, None)
    datos, fresca = _cache_get(clave, allow_stale=True, ttl=UNIDADES_CACHE_TTL_S)
    esperar = _en_espera(clave)                           # falló dos veces seguidas: no se insiste por un rato
    if datos is None:
        with _cache_lock:
            error = _errores_unidades.get(clave) if esperar else _errores_unidades.pop(clave, None)
        if error or esperar:
            motivo = (error or "la lectura falló").rstrip(". ")
            luego = " Se vuelve a probar en unos minutos." if esperar else ""
            return jsonify({"error": f"No se pudo leer la base de datos: {motivo}.{luego}"}), 502
    if (datos is None or not fresca) and not esperar:
        _refrescar_unidades(tambo, clave, ventana_desde, hasta, sala, lados, por_lado, cfg["compartidas"])
    fechas = {"desde": desde.isoformat(), "hasta": hasta.isoformat()}
    if datos is None:
        return jsonify({"calentando": True, **fechas, "mensaje": "Leyendo los ordeños de esos días…"}), 202
    resultado = unidades.analizar(datos["agregado"], ventana_desde, desde, hasta, cfg)
    if datos["truncado"]:
        resultado["avisos"].append("La base devolvió demasiadas filas: faltan ordeños en el análisis. Pedí menos días.")
    with _cache_lock:
        fallo = clave in _errores_unidades
    if fallo:
        resultado["avisos"].append("No se pudo actualizar desde la base: lo que se ve se leyó el "
                                   f"{_fecha_y_hora(datos['leido'])}.")
    return jsonify({**resultado, **fechas, "problema_config": problema,
                    "actualizando": not fresca and not _en_espera(clave)})


@app.get("/api/rutina/unidades/config")
@auth.requiere_rol("admin")
def api_rutina_unidades_config():
    tambo = _tambo_del_request()
    sala = tambos.tipo_sala(tambo)
    cfg, problema = unidades_config.leer(tambo, sala)
    lados, por_lado = _forma_unidades(tambo, sala)
    medidas = unidades.medidas_de(sala)
    limites = [{"medida": m, "nombre": medidas[m]["nombre"], "fabrica": v} for m, v in unidades.limites_defecto(sala).items()]
    return jsonify({"config": cfg, "problema": problema, "sala": sala, "lados": lados, "por_lado": por_lado,
                    "factores": unidades.factores_de(sala), "medidas": medidas,
                    "min_ordenos_fabrica": unidades.MIN_ORDENOS,
                    # Lo de «Unidades con fallas» (⚙ Configuración › Ordeño en vivo): los de fábrica, para mostrarlos.
                    "limites": limites, "puntaje_corte_fabrica": unidades.PUNTAJE_CORTE,
                    "dias_fabrica": unidades.DIAS_VIVO, "dias_rango": list(unidades.DIAS_VIVO_RANGO),
                    "min_sucesos": unidades.MIN_SUCESOS, "min_datos": unidades.MIN_DATOS})


@app.post("/api/rutina/unidades/config")
@auth.requiere_rol("admin")
def api_rutina_unidades_config_guardar():
    """Guarda lo que se ajusta de las unidades de ordeño (ver `unidades_config.py`): solo cuerpo JSON."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "Se espera un cuerpo JSON."}), 400
    tambo = _tambo_del_request()
    try:
        cfg = unidades_config.guardar(tambo, tambos.tipo_sala(tambo), cuerpo.get("cambios"))
    except unidades_config.ArchivoDanado as exc:
        return jsonify({"error": str(exc)}), 409
    except unidades_config.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"config": cfg})


# --- Análisis de flujos de ordeño -------------------------------------------
# Son cuatro escaneos de CMSMilkYield sobre el rango pedido (hasta 120 días),
# así que el TTL es largo: los flujos de días cerrados no cambian, y el único
# día que se mueve es el de hoy.
FLUJOS_CACHE_TTL_S = 1800  # 30 min


def _clave_flujos(tambo, desde, hasta):
    return f"{tambo}:flujos:{desde.isoformat()}:{hasta.isoformat()}"


def _refresh_flujos_async(tambo, desde, hasta):
    key = _clave_flujos(tambo, desde, hasta)
    with _cache_lock:
        if key in _refreshing:
            return
        _refreshing.add(key)

    d, h = desde.isoformat(), hasta.isoformat()

    def worker():
        try:
            # Los umbrales de retirada NO son elegibles: salen de la
            # configuración de la rotativa. Se leen primero porque la consulta
            # diaria los necesita, y se guardan junto a los datos para que la
            # página muestre exactamente con qué valores se calculó.
            # El umbral de retirada sale del equipo, y NO todas las salas lo
            # publican: una Alpro no tiene `CMSMpcSetting` ni ninguna columna
            # equivalente en todo el esquema. Ahí la banda ±25% no se calcula y
            # la pantalla lo dice, en vez de inventar un umbral -- que no seria
            # un dato incompleto sino un diagnostico falso sobre el equipo.
            sala = salas.de(tambo)
            if getattr(sala, "PUBLICA_UMBRAL_RETIRADA", True):
                try:
                    cfg = db.run_query(flujos.SQL_CONFIG_RETIRADA, tambo=tambo, max_rows=5)
                except Exception as exc:  # noqa: BLE001
                    _registrar("flujos (parte)", exc)
                    cfg = None
            else:
                cfg = None
            umbrales = flujos.umbrales_retirada(cfg)
            umbrales["publicado_por_el_equipo"] = getattr(
                sala, "PUBLICA_UMBRAL_RETIRADA", True)
            if not umbrales["publicado_por_el_equipo"]:
                # `umbrales_retirada` cae a un valor de respaldo cuando no
                # puede leer la configuracion, y ese numero en pantalla se lee
                # como "el umbral del equipo". Si la sala no lo publica se
                # anulan los tres: mejor un hueco declarado que un umbral
                # inventado con cara de dato.
                for k in ("retirada_delpro", "retirada_min", "retirada_max",
                          "low_flow_limit"):
                    umbrales[k] = None
            rmin, rmax = umbrales["retirada_min"], umbrales["retirada_max"]
            # En serie a propósito: db.py ya serializa por servidor, y lanzarlas
            # en paralelo solo agregaría presión de memoria sobre SQL Express.
            data = {
                "umbrales": umbrales,
                "dia": db.run_query(sala.sql_flujos_por_dia(d, h, rmin, rmax), tambo=tambo,
                                    max_rows=flujos.RANGO_FLUJOS_MAX_DIAS + 2),
                "grupo": db.run_query(sala.sql_flujos_por_grupo(d, h), tambo=tambo, max_rows=100),
                "dist": db.run_query(sala.sql_flujos_distribucion(d, h), tambo=tambo, max_rows=200),
                "deo": db.run_query(sala.sql_flujos_por_deo(d, h), tambo=tambo, max_rows=50),
            }
            # "Tiempo fuera" (sql_tiempo_fuera) es la consulta más pesada de
            # las cinco -- ordena TODAS las bajadas del período por vaca para
            # el LAG, en vez de escanear y sumar. Medido contra la base real:
            # puede superar el timeout con el rango completo de 120 días,
            # aunque las demás respondan en segundos. Por eso corre sobre un
            # tramo más corto (el más reciente del rango elegido) y en su
            # propio try/except: si igual se pasa del timeout, el resto de la
            # página no se ve afectado -- "tiempo fuera" queda sin datos, no
            # toda la pantalla en "calentando" para siempre.
            desde_fuera = max(desde, hasta - datetime.timedelta(days=flujos.RANGO_FUERA_MAX_DIAS - 1))
            try:
                data["fuera"] = db.run_query(
                    sala.sql_flujos_tiempo_fuera(desde_fuera.isoformat(), h), tambo=tambo,
                    max_rows=flujos.RANGO_FUERA_MAX_DIAS + 2)
            except Exception as exc:  # noqa: BLE001
                _registrar("flujos (parte)", exc)
                data["fuera"] = None
            _cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@app.get("/api/flujos/analisis")
@auth.requiere_rol("admin")
def api_flujos_analisis():
    """"Análisis de flujos de ordeño": curva de flujo por tramos, problemas de
    retirada, distribución de flujo promedio/pico y bimodalidad por DEO, para
    un rango de fechas amplio. Réplica de los informes de flujo de DelPro.

    Los umbrales de retirada no se reciben por parámetro: se leen de la
    configuración de la rotativa (`CMSMpcSetting.TakeoffLimit`) dentro del
    refresco, y viajan en la respuesta para que la página los muestre."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=29))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > flujos.RANGO_FLUJOS_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {flujos.RANGO_FLUJOS_MAX_DIAS} días "
                                 "(la consulta escanea todos los ordeños del período)."}), 400

    key = _clave_flujos(tambo, desde, hasta)
    data, fresh = _cache_get(key, allow_stale=True, ttl=FLUJOS_CACHE_TTL_S)
    if data is None:
        _refresh_flujos_async(tambo, desde, hasta)
        return _esperando(key, "Analizando flujos de ordeño…")
    if not fresh:
        _refresh_flujos_async(tambo, desde, hasta)

    resultado = flujos.analizar(data["dia"], data["grupo"], data["dist"], data["deo"],
                                data["fuera"], data["umbrales"])
    resultado["desde"] = desde.isoformat()
    resultado["hasta"] = hasta.isoformat()
    return jsonify(resultado)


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


@app.get("/api/rutina/rodeos_dia")
@auth.requiere_rol("admin")
def api_rutina_rodeos_dia():
    """Una fila por (día, rodeo DEL DÍA) para la pestaña "Rodeos por día" de Rutina
    de ordeño. Solo las salas que definen `sql_flujos_rodeos_dia` (hoy la
    convencional); en la rotativa contesta `no_disponible` en vez de dar un error."""
    tambo = _tambo_del_request()
    sala = salas.de(tambo)
    if not hasattr(sala, "sql_flujos_rodeos_dia"):
        return jsonify({"no_disponible": True, "mensaje": _MSG_NO_DISPONIBLE_SALA})
    dias = _dias_del_request()
    if dias is None:
        return jsonify({"error": "`dias` debe ser un número."}), 400

    def armar():
        desde, hasta = _ventana(tambo, dias, sala.sql_ultimo_dia_ordeno())
        if desde is None:
            return {"hasta": None, "desde": None, "filas": []}
        data = db.run_query(sala.sql_flujos_rodeos_dia(desde.isoformat(), hasta.isoformat()),
                            tambo=tambo, max_rows=dias * 30)
        filas = _filas(data)
        # Solo los rodeos de ordeñe de ESTE tambo: la base DDM la comparten varios tambos y
        # en la rotativa aparecían "Animals SB" y "VO Don German" (y rodeos que no ordeñan,
        # como Secas o PreParto, con un puñado de ordeños). Si la lista de rodeos no se puede
        # armar, se deja todo en vez de dejar la pantalla vacía.
        grupos = db.run_query(sala.sql_grupos(), tambo=tambo, max_rows=200)
        if "numero" in grupos["columns"]:
            i = grupos["columns"].index("numero")
            numeros = {r[i] for r in grupos["rows"]}
            if numeros:
                filas = [f for f in filas if f["numero"] in numeros]
        return {"hasta": hasta.isoformat(), "desde": desde.isoformat(), "filas": filas}

    return _servir_analisis(tambo, f"rodeos_dia:{dias}", armar,
                            "Agrupando ordeños por rodeo y día…")


@app.get("/api/produccion/analisis")
@auth.requiere_rol("admin")
def api_produccion_analisis():
    """Análisis de Producción, pestañas "Por rodeo" y "Por días en leche": kg y vacas
    por (día, rodeo del día) y por (día, tramo de DEL, lactancia), de `AnimalDaily`.
    Sirve para cualquier sala (ver `produccion.py`)."""
    tambo = _tambo_del_request()
    dias = _dias_del_request(defecto=60)
    if dias is None:
        return jsonify({"error": "`dias` debe ser un número."}), 400

    def armar():
        desde, hasta = _ventana(tambo, dias, produccion.sql_ultimo_dia())
        if desde is None:
            return {"hasta": None, "desde": None, "rodeo": [], "del": [],
                    "bandas": produccion.BANDAS_DEL}
        d, h = desde.isoformat(), hasta.isoformat()
        # En serie a propósito: db.py ya serializa por servidor.
        grupos = salas.grupos_subquery(tambo)   # solo los rodeos de ordeñe de ESTE tambo
        rodeo = db.run_query(produccion.sql_por_rodeo_dia(d, h, grupos), tambo=tambo, max_rows=dias * 40)
        por_del = db.run_query(produccion.sql_por_del_dia(d, h, grupos), tambo=tambo, max_rows=dias * 40)
        return {"hasta": h, "desde": d, "rodeo": _filas(rodeo), "del": _filas(por_del),
                "bandas": produccion.BANDAS_DEL}

    return _servir_analisis(tambo, f"produccion:{dias}", armar,
                            "Leyendo la producción de los últimos días…")


@app.get("/api/produccion/flujos_del")
@auth.requiere_rol("admin")
def api_produccion_flujos_del():
    """Análisis de Producción, pestaña "Flujo por días en leche": el flujo de cada
    ordeño agrupado por (día, tramo de DEL). Va aparte de `/analisis` porque
    recorre los ordeños uno por uno (más pesado) y depende de la sala."""
    tambo = _tambo_del_request()
    sala = salas.de(tambo)
    if not hasattr(sala, "sql_flujos_del_dia"):
        return jsonify({"no_disponible": True, "mensaje": _MSG_NO_DISPONIBLE_SALA})
    dias = _dias_del_request(defecto=60)
    if dias is None:
        return jsonify({"error": "`dias` debe ser un número."}), 400

    def armar():
        desde, hasta = _ventana(tambo, dias, produccion.sql_ultimo_dia())
        if desde is None:
            return {"hasta": None, "desde": None, "filas": [], "bandas": produccion.BANDAS_DEL}
        data = db.run_query(sala.sql_flujos_del_dia(desde.isoformat(), hasta.isoformat()),
                            tambo=tambo, max_rows=dias * 20)
        return {"hasta": hasta.isoformat(), "desde": desde.isoformat(), "filas": _filas(data),
                "bandas": produccion.BANDAS_DEL}

    return _servir_analisis(tambo, f"produccion_flujos:{dias}", armar,
                            "Agrupando los flujos por días en leche…")


# --- Proyección de rebaños ---------------------------------------------------
# Depende del estado reproductivo de hoy, que cambia de a poco: TTL largo.
PROYECCION_CACHE_TTL_S = 3600  # 1 hora


def _clave_proyeccion(tambo, desde, hasta):
    return f"{tambo}:proyeccion:{desde}:{hasta}"


def _refresh_proyeccion_async(tambo, desde, hasta):
    herd = rebano.por_defecto(tambo)
    # Los dias de gestacion y el periodo seco salen de lo que tiene
    # configurado el tambo en DelPro, no de constantes del codigo.
    gestacion = parametros.valor("dias_gestacion", tambo)
    seco = parametros.valor("dias_secado", tambo)
    key = _clave_proyeccion(tambo, desde, hasta)
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    # El histórico arranca antes de lo pedido para poder comparar contra el
    # mismo mes del año pasado y para reconstruir el balance hacia atrás.
    ini = proyeccion._sumar_meses(desde, -14)
    fin_hist = proyeccion._mes(datetime.date.today())

    def worker():
        try:
            data = {
                "lact": db.run_query(proyeccion.sql_lactantes_hoy(herd), tambo=tambo, max_rows=5),
                "partos_reales": db.run_query(proyeccion.sql_partos_reales(ini, fin_hist, herd),
                                              tambo=tambo, max_rows=200),
                "partos_prev": db.run_query(proyeccion.sql_partos_previstos(herd, gestacion), tambo=tambo, max_rows=200),
                "salidas": db.run_query(proyeccion.sql_salidas_reales(ini, fin_hist, herd),
                                        tambo=tambo, max_rows=200),
                "kg": db.run_query(proyeccion.sql_kg_por_vaca(ini, fin_hist, herd), tambo=tambo, max_rows=200),
                "descartadas": db.run_query(proyeccion.sql_preneces_descartadas(herd), tambo=tambo, max_rows=5),
                "lact_hist": db.run_query(proyeccion.sql_lactantes_historico(ini, fin_hist, herd),
                                          tambo=tambo, max_rows=200),
            }
            _cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@app.get("/api/proyeccion/rebanos")
@auth.requiere_rol("admin")
def api_proyeccion_rebanos():
    """"Proyección de rebaños": evolución mensual de vacas lactantes y
    producción, real hacia atrás y proyectada hacia adelante, con comparación
    contra el mismo mes del año pasado. Réplica del informe de DelPro.

    Ver `proyeccion.py` para el modelo: la ecuación de balance y la fórmula de
    producción están verificadas contra el informe; los partos previstos salen
    solo de preñeces confirmadas, así que a largo plazo quedan por debajo de
    los de DelPro (que además simula preñeces futuras)."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()
    patron = "%Y-%m"
    try:
        desde = request.args.get("desde") or proyeccion._sumar_meses(proyeccion._mes(hoy), -5)
        hasta = request.args.get("hasta") or proyeccion._sumar_meses(proyeccion._mes(hoy), 11)
        datetime.datetime.strptime(desde, patron)
        datetime.datetime.strptime(hasta, patron)
    except ValueError:
        return jsonify({"error": "Meses inválidos (se espera AAAA-MM)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if len(proyeccion.rango_meses(desde, hasta)) > proyeccion.RANGO_MESES_MAX:
        return jsonify({"error": f"El rango no puede superar {proyeccion.RANGO_MESES_MAX} meses."}), 400

    key = _clave_proyeccion(tambo, desde, hasta)
    data, fresh = _cache_get(key, allow_stale=True, ttl=PROYECCION_CACHE_TTL_S)
    if data is None:
        _refresh_proyeccion_async(tambo, desde, hasta)
        return _esperando(key, "Calculando proyección de rebaños…")
    if not fresh:
        _refresh_proyeccion_async(tambo, desde, hasta)

    resultado = proyeccion.analizar(data["lact"], data["partos_reales"], data["partos_prev"],
                                    data["salidas"], data["kg"], data["descartadas"],
                                    data["lact_hist"], desde, hasta, hoy,
                                    gestacion=parametros.valor("dias_gestacion", tambo),
                                    periodo_seco=parametros.valor("dias_secado", tambo))
    resultado["desde"] = desde
    resultado["hasta"] = hasta
    return jsonify(resultado)


# --- Análisis reproductivo ---------------------------------------------------
REPRO_CACHE_TTL_S = 3600  # 1 hora: el estado reproductivo cambia de a poco


@app.get("/api/reproduccion/metas")
@auth.requiere_rol("admin")
def api_reproduccion_metas():
    """Catálogo de indicadores con la meta y condición vigentes de cada uno."""
    return jsonify({"metas": reproduccion.metas(),
                    "condiciones": list(reproduccion.CONDICIONES)})


@app.post("/api/reproduccion/metas")
@auth.requiere_rol("admin")
def api_reproduccion_guardar_metas():
    """Guarda metas y condiciones. Body: {"cambios": {clave: {meta, condicion}}}. Valen para todos los tambos."""
    if not auth.es_superadmin():
        return jsonify({"error": "Las metas valen para todos los tambos: las cambia el superadministrador."}), 403
    cambios = (request.json or {}).get("cambios") or {}
    try:
        actualizadas = reproduccion.guardar_metas(cambios)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"metas": actualizadas, "guardados": len(cambios)})


def _refresh_repro_async(tambo, rangos, key):
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            hoy = datetime.date.today().isoformat()
            data = {}
            for nombre, (desde, hasta, herd) in rangos.items():
                # Inventario reconstruido a varias fechas del rango y luego
                # promediado: el inventario de un trimestre es el promedio del
                # trimestre, no el de un día suelto.
                data[f"{nombre}:inv"] = db.run_query(
                    reproduccion.sql_inventario_historico(
                        reproduccion.fechas_muestra(desde, hasta), herd,
                        parametros.valor("dias_secado", tambo)),
                    tambo=tambo, max_rows=40)
                data[f"{nombre}:prenez"] = db.run_query(
                    reproduccion.sql_prenez_por_del(desde, hasta, herd), tambo=tambo, max_rows=20)
                # Ventanas de ciclos, contadas hacia atrás desde el fin del rango.
                for suf, ciclos in (("c1", 1), ("c3", 3), ("c12", 18)):
                    data[f"{nombre}:{suf}"] = db.run_query(
                        reproduccion.sql_servicios_por_ciclo(
                            hasta, ciclos, herd, parametros.valor("ciclo_celo", tambo)),
                        tambo=tambo, max_rows=200)
                data[f"{nombre}:ab3c"] = db.run_query(
                    reproduccion.sql_abortos(
                        (datetime.date.fromisoformat(hasta)
                         - datetime.timedelta(days=3 * reproduccion.CICLO_DIAS)).isoformat(),
                        hasta, herd), tambo=tambo, max_rows=20)
                data[f"{nombre}:ab12m"] = db.run_query(
                    reproduccion.sql_abortos(
                        (datetime.date.fromisoformat(hasta)
                         - datetime.timedelta(days=365)).isoformat(),
                        hasta, herd), tambo=tambo, max_rows=20)
                # Indicadores del presente: dependen del rebaño, no del rango.
                data[f"{nombre}:pren"] = db.run_query(
                    reproduccion.sql_pct_prenadas(herd), tambo=tambo, max_rows=5)
                data[f"{nombre}:no_insem"] = db.run_query(
                    reproduccion.sql_no_inseminar(herd), tambo=tambo, max_rows=5)
                data[f"{nombre}:es_actual"] = hasta >= hoy
            _cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@app.get("/api/reproduccion/resultados")
@auth.requiere_rol("admin")
def api_reproduccion_resultados():
    """Evalúa el rodeo contra las metas, para dos rangos comparables.

    Réplica del informe de metas reproductivas de DelPro. Ver
    `reproduccion.py`: la calibración de metas es exacta, los valores medidos
    dependen de los eventos reproductivos de DDM y cada indicador declara su
    nivel de confianza."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()
    def leer(nombre, defecto):
        val = request.args.get(nombre)
        if not val:
            return defecto
        return datetime.datetime.strptime(val, "%Y-%m-%d").date()
    try:
        d1 = leer("desde1", datetime.date(hoy.year - 1, 1, 1))
        h1 = leer("hasta1", datetime.date(hoy.year - 1, 12, 31))
        d2 = leer("desde2", datetime.date(hoy.year, 1, 1))
        h2 = leer("hasta2", hoy)
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if d1 > h1:
        d1, h1 = h1, d1
    if d2 > h2:
        d2, h2 = h2, d2

    # Rebaño por rango: la base la comparten varios tambos (ver `rebano.py`).
    # Por defecto, el del tambo; "todos" para no filtrar.
    def leer_herd(nombre):
        v = (request.args.get(nombre) or "").strip()
        if not v:
            return rebano.por_defecto(tambo)
        if v.lower() == rebano.TODOS:
            return rebano.TODOS
        try:
            return int(v)
        except ValueError:
            raise ValueError(f"Rebaño inválido: {v!r}")
    try:
        herd1, herd2 = leer_herd("rebano1"), leer_herd("rebano2")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    rangos = {"r1": (d1.isoformat(), h1.isoformat(), herd1),
              "r2": (d2.isoformat(), h2.isoformat(), herd2)}
    key = f"{tambo}:repro:{d1}:{h1}:{herd1}:{d2}:{h2}:{herd2}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if data is None:
        _refresh_repro_async(tambo, rangos, key)
        return _esperando(key, "Evaluando indicadores reproductivos…")
    if not fresh:
        _refresh_repro_async(tambo, rangos, key)

    def valores(nombre):
        return reproduccion.valores_de_rango(
            data[f"{nombre}:inv"], data[f"{nombre}:pren"], data[f"{nombre}:prenez"],
            data[f"{nombre}:c1"], data[f"{nombre}:c3"], data[f"{nombre}:c12"],
            data[f"{nombre}:ab3c"], data[f"{nombre}:ab12m"], data[f"{nombre}:no_insem"],
            es_actual=data.get(f"{nombre}:es_actual", False))

    resultado = reproduccion.armar(
        valores("r1"), valores("r2"),
        {"desde": rangos["r1"][0], "hasta": rangos["r1"][1], "rebano": herd1},
        {"desde": rangos["r2"][0], "hasta": rangos["r2"][1], "rebano": herd2},
        espera_voluntaria=parametros.valor("espera_voluntaria", tambo),
        ciclo_dias=parametros.valor("ciclo_celo", tambo))
    return jsonify(resultado)


@app.get("/api/reproduccion/preneces")
@auth.requiere_rol("admin")
def api_reproduccion_preneces():
    """"Indicadores de Preñez": cuándo quedan preñados los animales, por tramo
    de días en ordeñe y por mes. Réplica del "Gráfico de preñez" de DelPro
    (verificado: 1.382 concepciones en 26/07/2025-26/07/2026, 587 L1 y 795
    L2+). Ver `preneces.py`."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=365))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > preneces.RANGO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {preneces.RANGO_MAX_DIAS} días."}), 400

    tipo = (request.args.get("tipo") or preneces.TIPO_VACAS).lower()
    if tipo not in preneces.TIPOS:
        return jsonify({"error": f"Tipo inválido (esperado: {', '.join(preneces.TIPOS)})."}), 400
    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    key = f"{tambo}:preneces:{desde}:{hasta}:{tipo}:{herd}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    # Lo mismo en todas las pantallas de Reproducción: se muestra lo último que haya y, si venció (o no
    # hay nada), se vuelve a calcular aparte. Solo se contesta «calculando» cuando no hay qué mostrar.
    if not fresh:
        def worker(k=key):
            with _cache_lock:
                if _ocupada(k):
                    return
                _refreshing.add(k)

            def run():
                try:
                    _cache_set(k, {
                        dim: db.run_query(
                            preneces.sql_concepciones(desde.isoformat(), hasta.isoformat(),
                                                      tipo, dim, herd),
                            tambo=tambo, max_rows=100)
                        for dim in ("deo", "mes")})
                except Exception as exc:  # noqa: BLE001
                    _anotar_resultado(k, False, exc)
                else:
                    _anotar_resultado(k, True)
                finally:
                    with _cache_lock:
                        _refreshing.discard(k)

            threading.Thread(target=run, daemon=True).start()
        worker()
    if data is None:
        return _esperando(key, "Calculando indicadores de preñez…")

    return jsonify({
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "tipo": tipo, "rebano": herd,
        "deo": preneces.analizar(data["deo"], "deo", tipo),
        "mes": preneces.analizar(data["mes"], "mes", tipo),
        "tramos_deo": [t[0] for t in preneces.TRAMOS_DEO],
    })


@app.get("/api/reproduccion/performance")
@auth.requiere_rol("admin")
def api_reproduccion_performance():
    """"Performance": curva de lactancia y peak por número de lactancia, o
    distribución de la producción por lactancia, grupo y días en ordeñe.
    Ver `performance.py`."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()

    def leer(nombre, defecto):
        v = request.args.get(nombre)
        return datetime.datetime.strptime(v, "%Y-%m-%d").date() if v else defecto
    try:
        hasta = leer("hasta", hoy)
        desde = leer("desde", hasta - datetime.timedelta(days=365))
        comp_hasta = leer("comp_hasta", None)
        comp_desde = leer("comp_desde", None)
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > performance.RANGO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {performance.RANGO_MAX_DIAS} días."}), 400

    reporte = (request.args.get("reporte") or performance.REPORTE_PEAK).lower()
    if reporte not in performance.REPORTES:
        return jsonify({"error": f"Reporte inválido (esperado: {', '.join(performance.REPORTES)})."}), 400

    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    comparar = bool(comp_desde and comp_hasta)
    key = (f"{tambo}:perf:{reporte}:{desde}:{hasta}:{herd}"
           f":{comp_desde if comparar else ''}:{comp_hasta if comparar else ''}")
    data, fresh = _cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with _cache_lock:
            arrancar = not _ocupada(key)
            if arrancar:
                _refreshing.add(key)

        def run(k=key):
            d, h = desde.isoformat(), hasta.isoformat()
            try:
                if reporte == performance.REPORTE_PEAK:
                    res = {
                        "curva": db.run_query(performance.sql_curva(d, h, herd),
                                              tambo=tambo, max_rows=100),
                        "peak": db.run_query(performance.sql_peak(d, h, herd),
                                             tambo=tambo, max_rows=20),
                    }
                    if comparar:
                        res["curva_comp"] = db.run_query(
                            performance.sql_curva(comp_desde.isoformat(),
                                                  comp_hasta.isoformat(), herd),
                            tambo=tambo, max_rows=100)
                else:
                    res = {dim: db.run_query(performance.sql_distribucion(d, h, dim, herd),
                                             tambo=tambo, max_rows=100)
                           for dim in ("lactancia", "grupo", "deo")}
                    res["concentracion"] = db.run_query(
                        performance.sql_concentracion(d, h, herd), tambo=tambo, max_rows=20)
                _cache_set(k, res)
            except Exception as exc:  # noqa: BLE001
                _anotar_resultado(k, False, exc)
            else:
                _anotar_resultado(k, True)
            finally:
                with _cache_lock:
                    _refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return _esperando(key, "Calculando performance…")

    base = {"desde": desde.isoformat(), "hasta": hasta.isoformat(),
            "reporte": reporte, "rebano": herd}
    if reporte == performance.REPORTE_PEAK:
        base.update(performance.armar_peak(data["curva"], data["peak"], data.get("curva_comp")))
        if comparar:
            base["comp_desde"] = comp_desde.isoformat()
            base["comp_hasta"] = comp_hasta.isoformat()
    else:
        base.update(performance.armar_distribucion(
            {d: data[d] for d in ("lactancia", "grupo", "deo")}, data["concentracion"]))
    return jsonify(base)


@app.get("/api/reproduccion/bajas_terneros")
@auth.requiere_rol("admin")
def api_bajas_terneros():
    """Terneros nacidos en el período que se dieron de baja antes de los 90
    días de vida, con el motivo real. Ver `reproduccion.sql_bajas_terneros`:
    la lista trae cualquier salida temprana (puede incluir ventas/traslados) y
    las nacidas muertas."""
    tambo = _tambo_del_request()
    try:
        meses = max(1, min(24, int(request.args.get("meses") or 6)))
        riesgo_dias = max(1, min(365, int(request.args.get("riesgo_dias")
                                          or reproduccion.RIESGO_TERNEROS_DIAS)))
    except ValueError:
        return jsonify({"error": "Parámetros numéricos inválidos."}), 400
    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    # La ventana se censura en el extremo reciente: un ternero nacido hace
    # menos de `riesgo_dias` todavía no completó su ventana de riesgo, así que
    # no se sabe si va a tener una salida temprana o no. Incluirlo como "no
    # tuvo baja" infla el número de partos "sanos" con casos que en realidad
    # todavía están en juego — misma trampa que la tasa de concepción censada
    # documentada en CLAUDE.md.
    # El fin de la ventana se ancla en el último día completo con datos, que avanza: se vuelve a
    # consultar al vencer.
    ancla = _ultimo_dia_datos(tambo, herd, al_dia=True)
    hasta = ancla - datetime.timedelta(days=riesgo_dias)
    desde = hasta - datetime.timedelta(days=30 * meses)

    try:
        dp = db.run_query(reproduccion.sql_partos_periodo(str(desde), str(hasta), herd),
                          tambo=tambo, max_rows=5)
        db_ = db.run_query(reproduccion.sql_bajas_terneros(str(desde), str(hasta),
                                                           riesgo_dias, herd),
                           tambo=tambo, max_rows=5000)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502

    partos = int(dp["rows"][0][0] or 0) if dp["rows"] else 0
    salida = reproduccion.armar_bajas_terneros(
        db_["columns"], db_["rows"], partos, str(desde), str(hasta), riesgo_dias)
    return jsonify(salida)


@app.get("/api/reproduccion/partos_secados")
@auth.requiere_rol("admin")
def api_partos_secados():
    """"Partos y Secados Proyectados": qué vaca pare y cuál hay que secar, y la
    proyección mensual de vacas en ordeñe que sale de ahí. Ver
    `partos_secados.py`."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()

    categoria = (request.args.get("categoria") or "todas").lower()
    if categoria not in partos_secados.CATEGORIAS:
        return jsonify({"error": f"Categoría inválida (esperado: "
                                 f"{', '.join(partos_secados.CATEGORIAS)})."}), 400
    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400
    try:
        meses = max(3, min(24, int(request.args.get("meses") or 9)))
        descarte = request.args.get("descarte")
        descarte = int(descarte) if descarte not in (None, "") else None
    except ValueError:
        return jsonify({"error": "Parámetros numéricos inválidos."}), 400

    key = f"{tambo}:partos_secados:{categoria}:{herd}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=PROYECCION_CACHE_TTL_S)
    if not fresh:
        with _cache_lock:
            arrancar = not _ocupada(key)
            if arrancar:
                _refreshing.add(key)

        def run(k=key):
            try:
                _cache_set(k, {
                    "esperados": db.run_query(partos_secados.sql_esperados(
                        categoria, herd, parametros.valor("dias_gestacion", tambo),
                        parametros.valor("dias_secado", tambo)),
                                              tambo=tambo, max_rows=4000),
                    "descarte": db.run_query(partos_secados.sql_descarte_mensual(herd),
                                             tambo=tambo, max_rows=5),
                    "vo": db.run_query(partos_secados.sql_vo_hoy(herd), tambo=tambo, max_rows=5),
                })
            except Exception as exc:  # noqa: BLE001
                _anotar_resultado(k, False, exc)
            else:
                _anotar_resultado(k, True)
            finally:
                with _cache_lock:
                    _refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return _esperando(key, "Proyectando partos y secados…")

    resultado = partos_secados.analizar(data["esperados"], data["descarte"], data["vo"],
                                        hoy, meses=meses, descarte_manual=descarte)
    resultado.update({"categoria": categoria, "rebano": herd,
                      "categorias": partos_secados.CATEGORIAS})
    return jsonify(resultado)


@app.get("/api/reproduccion/parametros")
@auth.requiere_rol("admin")
def api_reproduccion_parametros():
    """Parámetros reproductivos configurados en DelPro (`ReproductionSetting`),
    que son los que gobiernan todos los cálculos. Ver `parametros.py`."""
    tambo = _tambo_del_request()
    key = f"{tambo}:parametros_repro"
    data, fresh = _cache_get(key, allow_stale=True, ttl=1800)
    if data is None:
        try:
            data = db.run_query(parametros.SQL, tambo=tambo, max_rows=60)
            _cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": str(exc)}), 502
    elif not fresh:
        _refresh_async(tambo, "parametros_repro", parametros.SQL)
    return jsonify({"parametros": parametros.listado(data, tambo), "tambo": tambo,
                    "tambo_nombre": tambos.nombre_de(tambo)})


@app.post("/api/reproduccion/parametros")
@auth.requiere_rol("admin")
def api_reproduccion_guardar_parametros():
    """Guarda los valores propios del tambo, que pisan a los de DelPro.

    Body: {"cambios": {clave: numero}}. Un valor vacío borra el ajuste y hace
    que ese parámetro vuelva a tomar lo que dice DelPro."""
    tambo = _tambo_del_request()
    try:
        parametros.guardar_ajustes(tambo, (request.json or {}).get("cambios") or {})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    # Los cálculos cacheados quedaron hechos con los valores viejos.
    with _cache_lock:
        for k in [k for k in _cache if k.startswith(f"{tambo}:")]:
            _cache.pop(k, None)
    key = f"{tambo}:parametros_repro"
    data, _ = _cache_get(key, allow_stale=True, ttl=1800)
    if data is None:
        data = db.run_query(parametros.SQL, tambo=tambo, max_rows=60)
        _cache_set(key, data)
    return jsonify({"parametros": parametros.listado(data, tambo),
                    "ajustes": parametros.ajustes_de(tambo)})


@app.get("/api/reproduccion/tasa_prenez")
@auth.requiere_rol("admin")
def api_tasa_prenez():
    """"Tasa de preñez": el embudo aptas → celo → servicio → preñez, por ciclo
    de 21 días o por mes. Ver `tasa_prenez.py`."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=365))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > tasa_prenez.RANGO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {tasa_prenez.RANGO_MAX_DIAS} días."}), 400

    tipo = (request.args.get("tipo") or tasa_prenez.TIPO_VACA).lower()
    if tipo not in tasa_prenez.TIPOS:
        return jsonify({"error": f"Tipo inválido (esperado: {', '.join(tasa_prenez.TIPOS)})."}), 400
    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    # Los umbrales salen de la configuración del tambo, no de constantes.
    pev = parametros.valor("espera_voluntaria", tambo)
    ciclo = parametros.valor("ciclo_celo", tambo)
    edad = parametros.valor("novillas_primera_ia", tambo, 447)

    key = f"{tambo}:tasa_prenez:{desde}:{hasta}:{tipo}:{herd}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with _cache_lock:
            arrancar = not _ocupada(key)
            if arrancar:
                _refreshing.add(key)

        def run(k=key):
            try:
                salida = {}
                for dim in (tasa_prenez.DIM_CICLO, tasa_prenez.DIM_MES):
                    vs = tasa_prenez.ventanas(desde.isoformat(), hasta.isoformat(), dim, ciclo)
                    # Una sola consulta para todas las ventanas: antes era una
                    # por ventana y tardaba ~166 s en total.
                    salida[dim] = {
                        "ventanas": vs,
                        "datos": db.run_query(
                            tasa_prenez.sql_embudo(vs, tipo, pev, edad, herd),
                            tambo=tambo, max_rows=100),
                    }
                _cache_set(k, salida)
            except Exception as exc:  # noqa: BLE001
                _anotar_resultado(k, False, exc)
            else:
                _anotar_resultado(k, True)
            finally:
                with _cache_lock:
                    _refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return _esperando(key, "Calculando el embudo reproductivo…")

    return jsonify({
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "tipo": tipo, "rebano": herd,
        "ciclo": tasa_prenez.analizar(data["ciclo"]["datos"], data["ciclo"]["ventanas"],
                                      tipo, ciclo, pev),
        "mes": tasa_prenez.analizar(data["mes"]["datos"], data["mes"]["ventanas"],
                                    tipo, ciclo, pev),
    })


@app.get("/api/reproduccion/gestacion")
@auth.requiere_rol("admin")
def api_reproduccion_gestacion():
    """"Análisis de Gestación": duración real de las gestaciones por mes de
    parto, contra el parámetro de días de gestación que usa el tambo.
    Ver `gestacion.py`."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=365))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > gestacion.RANGO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {gestacion.RANGO_MAX_DIAS} días."}), 400

    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    key = f"{tambo}:gestacion:{desde}:{hasta}:{herd}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with _cache_lock:
            arrancar = not _ocupada(key)
            if arrancar:
                _refreshing.add(key)

        def run(k=key):
            d, h = desde.isoformat(), hasta.isoformat()
            try:
                _cache_set(k, {
                    "mes": db.run_query(gestacion.sql_por_mes(d, h, herd),
                                        tambo=tambo, max_rows=200),
                    "dist": db.run_query(gestacion.sql_distribucion(d, h, herd),
                                         tambo=tambo, max_rows=300),
                })
            except Exception as exc:  # noqa: BLE001
                _anotar_resultado(k, False, exc)
            else:
                _anotar_resultado(k, True)
            finally:
                with _cache_lock:
                    _refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return _esperando(key, "Analizando gestaciones…")

    resultado = gestacion.analizar(data["mes"], data["dist"],
                                   parametros.valor("dias_gestacion", tambo))
    resultado.update({"desde": desde.isoformat(), "hasta": hasta.isoformat(), "rebano": herd})
    return jsonify(resultado)


def sql_servicios_mensuales(desde, hasta, herd):
    """Servicios y concepciones por mes. Una concepción es un servicio que
    después tuvo un chequeo de preñez positivo apuntándole. Cuentan también los
    de los animales que ya se fueron (`rebano.filtro_del_animal`)."""
    return f"""
        WITH serv AS (
            SELECT FORMAT(ae.DateAndTime, 'yyyy-MM') AS mes,
                   CASE WHEN EXISTS (SELECT 1 FROM EventPregCheck p
                                     WHERE p.EffectiveInsemination = i.OID AND p.Result = 1)
                        THEN 1 ELSE 0 END AS quedo
            FROM EventInsemination i
            JOIN AbstractAnimalEvent ae ON ae.OID = i.OID AND ae.GCRecord IS NULL
            WHERE ae.DateAndTime >= '{desde}' AND ae.DateAndTime <= '{hasta}'
              AND ae.LactationNumber >= 1
              AND {rebano.filtro_del_animal('ae.BasicAnimal', herd)}
        )
        SELECT mes, COUNT(*) AS servicios, SUM(quedo) AS concepciones
        FROM serv GROUP BY mes
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 25)
    """


@app.get("/api/reproduccion/ith")
@auth.requiere_rol("admin")
def api_reproduccion_ith():
    """Estrés calórico contra reproducción: servicios, concepción e ITH por mes.

    Ver `clima.py` — el análisis mostró que la hipótesis simple ("el calor baja
    la concepción") no se sostiene con estos datos, y que lo que se derrumba en
    verano son los servicios. El gráfico está armado para que eso se lea."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=730))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde

    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    key = f"{tambo}:ith:{desde}:{hasta}:{herd}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with _cache_lock:
            arrancar = not _ocupada(key)
            if arrancar:
                _refreshing.add(key)

        def run(k=key):
            try:
                _cache_set(k, {
                    "servicios": db.run_query(
                        sql_servicios_mensuales(desde.isoformat(), hasta.isoformat(), herd),
                        tambo=tambo, max_rows=100),
                    "diario": clima.ith_diario(desde.isoformat(), hasta.isoformat()),
                })
            except Exception as exc:  # noqa: BLE001
                _anotar_resultado(k, False, exc)
            else:
                _anotar_resultado(k, True)
            finally:
                with _cache_lock:
                    _refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return _esperando(key, "Trayendo el clima y cruzándolo…")

    resultado = clima.armar(data["servicios"], data["diario"], hoy)
    resultado.update({"desde": desde.isoformat(), "hasta": hasta.isoformat(), "rebano": herd})
    return jsonify(resultado)


def _ins_fechas():
    """(desde, hasta) del pedido: por defecto los últimos 18 meses. None si no son fechas válidas o el rango es absurdo."""
    hoy = datetime.date.today()
    try:
        hasta = datetime.date.fromisoformat(request.args["hasta"]) if request.args.get("hasta") else hoy
        desde = datetime.date.fromisoformat(request.args["desde"]) if request.args.get("desde") else hasta - datetime.timedelta(days=548)
    except ValueError:
        return None
    if desde > hasta:
        desde, hasta = hasta, desde
    return None if (hasta - desde).days > 1100 else (desde, hasta)


def _ins_rebano(tambo):
    """El rebaño pedido: el del tambo por defecto, «todos» o un número. False si no sirve."""
    texto = (request.args.get("rebano") or "").strip()
    if not texto:
        return rebano.por_defecto(tambo)
    if texto.lower() == rebano.TODOS:
        return rebano.TODOS
    try:
        return int(texto)
    except ValueError:
        return False


def _ins_clave(tambo, desde, hasta, herd):
    return f"{tambo}:inseminacion:{desde}:{hasta}:{herd}"


@app.get("/api/reproduccion/inseminacion")
@auth.requiere_rol("admin")
def api_reproduccion_inseminacion():
    """Eficacia de la inseminación por inseminador, toro y empresa de semen, ajustada por tipo de vaca (ver `inseminacion.py`).

    La lectura de la base (una fila por servicio) se guarda entera y tarda: se calcula en segundo plano y la pantalla
    reintenta (202). La consulta NO se verificó contra SQL Server real."""
    tambo = _tambo_del_request()
    fechas = _ins_fechas()
    herd = _ins_rebano(tambo)
    if fechas is None or herd is False:
        return jsonify({"error": "Fechas o rebaño inválidos (fechas AAAA-MM-DD, hasta 3 años)."}), 400
    desde, hasta = fechas
    key = _ins_clave(tambo, desde, hasta, herd)
    data, fresh = _cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with _cache_lock:
            arrancar = not _ocupada(key)
            if arrancar:
                _refreshing.add(key)

        def run(k=key):
            try:
                try:
                    cols = db.run_query(inseminacion.SQL_COLUMNAS_SEMEN, tambo=tambo, max_rows=200)
                    opcionales = inseminacion.columnas_opcionales(cols["columns"], cols["rows"])
                except Exception as exc:  # noqa: BLE001  (sin poder mirar la tabla de semen se sigue sin empresa)
                    _registrar("inseminacion (columnas de semen)", exc)
                    opcionales = {"empresa": None, "sexado": None}
                lectura = db.run_query(inseminacion.sql_servicios(desde.isoformat(), hasta.isoformat(), herd, opcionales),
                                       tambo=tambo, max_rows=inseminacion.MAX_FILAS)
                _cache_set(k, {"columns": lectura["columns"], "rows": lectura["rows"], "opcionales": opcionales,
                               "truncado": bool(lectura.get("truncated")), "desde": desde.isoformat(),
                               "hasta": hasta.isoformat()})
                _anotar_resultado(k, True)
            except Exception as exc:  # noqa: BLE001
                _anotar_resultado(k, False, exc)
            finally:
                with _cache_lock:
                    _refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return _esperando(key, "Leyendo las inseminaciones…")
    salida = inseminacion.analizar(data["columns"], data["rows"], data["desde"], data["hasta"], data["opcionales"])
    if data.get("truncado"):
        salida["avisos"].insert(0, f"Había más de {inseminacion.MAX_FILAS} inseminaciones: se leyó solo una parte. Acortá el período.")
    salida["rebano"] = herd
    return jsonify(salida)


@app.get("/api/reproduccion/inseminacion/detalle")
@auth.requiere_rol("admin")
def api_reproduccion_inseminacion_detalle():
    """Cómo le va a un inseminador, toro o empresa según tipo de vaca, días en leche, servicio y estación. Usa lo ya leído."""
    tambo = _tambo_del_request()
    fechas = _ins_fechas()
    herd = _ins_rebano(tambo)
    dim, valor = request.args.get("dim") or "", request.args.get("valor") or ""
    if fechas is None or herd is False or not valor:
        return jsonify({"error": "Pedido inválido."}), 400
    data, _fresca = _cache_get(_ins_clave(tambo, fechas[0], fechas[1], herd), allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if data is None:
        return jsonify({"error": "Primero calculá la eficacia de inseminación."}), 409
    try:
        return jsonify(inseminacion.detalle(data["columns"], data["rows"], data["hasta"], dim, valor))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------------------------------------------------------------------------------------------- Reporte reproductivo y de salud (17/12/2026)
# Qué pasó en el rodeo en la última semana (o el último día): inseminaciones, celos, diagnósticos de gestación, partos, abortos, secados,
# tratamientos y enfermedades, leche en retiro. Ver `reporte_repro.py` (consultas, cuentas y textos) y `reporte_repro_envio.py` (el envío programado).

_rr_errores: dict = {}
REPORTE_REPRO_CACHE_TTL_S = 1800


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


def _rr_dias(valor, defecto):
    try:
        dias = int(valor) if valor not in (None, "") else int(defecto)
    except (TypeError, ValueError):
        return None
    return dias if reporte_repro.DIAS_MIN <= dias <= reporte_repro.DIAS_MAX else None


@app.get("/api/reporte-repro")
@auth.requiere_rol("admin")
def api_reporte_repro():
    """El reporte del período para ver en pantalla (con el MISMO texto que se manda). Se calcula en segundo plano: 202 y la pantalla reintenta."""
    tambo = _tambo_del_request()
    dias = _rr_dias(request.args.get("dias"), reporte_repro_envio.config()["periodo_dias"])
    if dias is None:
        return jsonify({"error": f"El período tiene que ser de {reporte_repro.DIAS_MIN} a {reporte_repro.DIAS_MAX} días."}), 400
    key = f"{tambo}:reporte_repro:{dias}:{datetime.date.today().isoformat()}"
    if request.args.get("refrescar") == "1":
        with _cache_lock:
            _cache.pop(key, None)
    data, fresh = _cache_get(key, allow_stale=True, ttl=REPORTE_REPRO_CACHE_TTL_S)
    if not fresh:
        with _cache_lock:
            falla = _rr_errores.pop(key, None) if (data is None and key not in _refreshing) else None
            if falla is None:
                arrancar = key not in _refreshing
                if arrancar:
                    _refreshing.add(key)
        if falla is not None:                                   # el último intento falló: se dice una vez, y el próximo pedido vuelve a probar
            return jsonify({"error": f"No se pudo leer el reporte: {falla}"}), 502

        def run(k=key):
            try:
                _cache_set(k, _reporte_repro_leer(tambo, dias))
            except Exception as exc:  # noqa: BLE001
                with _cache_lock:
                    _rr_errores[k] = str(exc)
                _registrar(k, exc)
            finally:
                with _cache_lock:
                    _refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return jsonify({"calentando": True, "mensaje": "Leyendo los eventos del período…"}), 202
    return jsonify({"reporte": data, "texto": reporte_repro.texto(data, tambos.nombre_de(tambo))})


def _rr_estado() -> dict:
    cfg = reporte_repro_envio.config()
    prox = reporte_repro_envio.proximo(cfg, datetime.datetime.now())
    return {**cfg, "proximo": prox.isoformat(timespec="minutes") if prox else None,
            "canales": _ids_de_canales_disponibles(), "tambo": tambos.nombre_de(tambos.principal())}


@app.get("/api/reporte-repro/config")
@auth.requiere_rol("admin")
def api_reporte_repro_config():
    return jsonify(_rr_estado())


@app.post("/api/reporte-repro/config")
@auth.requiere_rol("admin")
def api_reporte_repro_config_set():
    body = request.json or {}
    try:
        reporte_repro_envio.guardar(body.get("activo"), body.get("dias") or [], body.get("hora"), body.get("periodo_dias"))
    except reporte_repro_envio.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(_rr_estado())


@app.post("/api/reporte-repro/enviar")
@auth.requiere_rol("admin")
def api_reporte_repro_enviar():
    """«Mandar ahora»: arma el reporte con la base y lo manda de verdad por los canales tildados. No anota nada (no cuenta como el envío programado)."""
    tambo = _tambo_del_request()
    dias = _rr_dias((request.json or {}).get("dias"), reporte_repro_envio.config()["periodo_dias"])
    if dias is None:
        return jsonify({"error": "El período tiene que ser de 1 a 31 días."}), 400
    if not _canales_disponibles():
        return jsonify({"error": "No hay ningún canal de alerta configurado y activado (⚙ Configuración › Alertas)."}), 409
    try:
        reporte = _reporte_repro_leer(tambo, dias)
    except Exception as exc:  # noqa: BLE001
        _registrar("api_reporte_repro_enviar", exc)
        return jsonify({"error": reporte_repro_envio.FRASE_ERROR}), 502
    try:
        _enviar_reporte_repro(reporte, tambo)
    except Exception as exc:  # noqa: BLE001
        _registrar("api_reporte_repro_enviar", exc)
        return jsonify({"error": reporte_repro_envio.FRASE_FALLO}), 502
    return jsonify({"ok": True, "canales": _ids_de_canales_disponibles()})



@app.get("/api/reproduccion/rebanos")
@auth.requiere_rol("admin")
def api_reproduccion_rebanos():
    """Rebaños de la base, para el desplegable de cada rango. La base está
    compartida con otros tambos: ver `rebano.py`."""
    tambo = _tambo_del_request()
    key = f"{tambo}:rebanos"
    data, fresh = _cache_get(key, allow_stale=True, ttl=3600)
    if data is None:
        try:
            data = db.run_query(rebano.SQL_LISTA, tambo=tambo, max_rows=20)
            _cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": str(exc)}), 502
    elif not fresh:
        _refresh_async(tambo, "rebanos", rebano.SQL_LISTA)
    return jsonify({"rebanos": rebano.listar(data)})


ORIGENES_CARGAS = {"cicla": "Caudalímetro (CICLA / Milky)", "delpro": "DelPro (despachos)"}


def _origen_cargas(tambo: str, pedido: str | None = None) -> str:
    """De dónde salen las cargas de leche de la pantalla "Entregas de leche": lo que pida la propia
    pantalla (`?origen=`, para comparar las dos fuentes sin tocar la configuración) y, si no pide
    nada, lo configurado para el tambo en ⚙ Configuración (`caudalimetro == "delpro"`). Sin
    configurar es el caudalímetro, que es lo que hacía siempre."""
    if pedido in ORIGENES_CARGAS:
        return pedido
    return "delpro" if configuracion_tambo.config_de(tambo).get("caudalimetro") == "delpro" else "cicla"


def _origenes_disponibles(tambo: str) -> list[dict]:
    """Las fuentes que tiene sentido ofrecer en el selector de la pantalla: el caudalímetro solo si
    el tambo tiene el de Milky (ver `_tambo_con_milky`); DelPro siempre, que es su propia base."""
    ids = (["cicla"] if _tambo_con_milky(tambo) else []) + ["delpro"]
    return [{"id": i, "label": ORIGENES_CARGAS[i]} for i in ids]


def _respuesta_despachos_delpro(tambo: str, desde: datetime.date, hasta: datetime.date):
    """La misma respuesta que `/api/cicla/cargas`, con las cargas sacadas de los despachos de DelPro."""
    def traer():
        cargas, incompleto = despachos_delpro.obtener_cargas(tambo, desde, hasta)
        return {"cargas": cargas, "incompleto": incompleto,
                "uso_interno": despachos_delpro.uso_interno(tambo, desde, hasta)}
    try:
        data = _cache_o_traer(f"{tambo}:despachos_delpro:{desde.isoformat()}:{hasta.isoformat()}",
                              CICLA_CACHE_TTL_S, traer)
    except despachos_delpro.DespachosError as exc:
        return jsonify({"error": str(exc)}), 502
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudieron leer los despachos de DelPro: {exc}"}), 502
    return jsonify({
        "origen": "delpro", "origen_label": ORIGENES_CARGAS["delpro"], "origenes": _origenes_disponibles(tambo),
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "cargas": data["cargas"], "resumen": cicla.resumen(data["cargas"]),
        "incompleto": data.get("incompleto", False),
        "uso_interno": data["uso_interno"], "calidad": despachos_delpro.calidad_resumen(data["cargas"]),
    })


@app.get("/api/cicla/cargas")
@auth.requiere_rol("admin")
def api_cicla_cargas():
    """Cargas de leche del tambo: litros medidos (CICLA) vs declarados y temperatura de entrega, por
    carga del caudalímetro, o los despachos cargados en DelPro (ver `_origen_cargas`). El de CICLA
    se lee de la API de Milky (ver cicla.py), con las credenciales MILKY_USUARIO/MILKY_PASSWORD
    (env). OJO: "declarados" = LitrosEstimados, supuesto sin verificar."""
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

    tambo = _tambo_del_request()
    if _origen_cargas(tambo, request.args.get("origen")) == "delpro":
        return _respuesta_despachos_delpro(tambo, desde, hasta)

    usuario, password = cicla.credenciales()
    if not usuario or not password:
        return jsonify({"error": "Faltan las variables de entorno MILKY_USUARIO / "
                                 "MILKY_PASSWORD (ver INSTALL.md)."}), 400

    key = f"cicla:{desde.isoformat()}:{hasta.isoformat()}"
    data, fresh = _cache_get(key, allow_stale=True, ttl=CICLA_CACHE_TTL_S)
    if data is None:
        try:
            cargas, incompleto = cicla.obtener_cargas(desde, hasta, usuario, password)
        except cicla.CiclaError as exc:
            return jsonify({"error": str(exc)}), 502
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": f"No se pudo consultar CICLA: {exc}"}), 502
        data = {"cargas": cargas, "incompleto": incompleto}
        _cache_set(key, data)
    elif not fresh:
        _refresh_cicla_async(desde, hasta)

    return jsonify({
        "origen": "cicla", "origen_label": ORIGENES_CARGAS["cicla"], "origenes": _origenes_disponibles(tambo),
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "cargas": data["cargas"], "resumen": cicla.resumen(data["cargas"]),
        "incompleto": data.get("incompleto", False),
    })


LASER_CACHE_TTL_S = 900  # 15 min


def _conexion_laser(tambo: str) -> tuple:
    """La Serenísima de ESTE tambo según ⚙ Configuración: (conexión, None) o (None, por qué no hay)."""
    return laserenisima.conexion(tambo, configuracion_tambo.config_de(tambo))


def _clave_laser(tambo: str, cx: dict) -> str:
    """Caché de las entregas de un tambo. Lleva su prefijo: `_olvidar_datos_de` la tira si cambia su cuenta."""
    return _clave(tambo, f"laser:{cx['tambo']}")


def _promedio(items, clave):
    vals = [x[clave] for x in items if x.get(clave) is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _fecha_ar_a_iso(txt):
    """'1/7/2026' -> '2026-07-01'."""
    d, m, a = txt.strip().split("/")
    return f"{a}-{m.zfill(2)}-{d.zfill(2)}"


def _laser_traer(cx):
    """Los dos períodos de La Serenísima con un solo login. `entregas` es la lista
    COMBINADA (anterior + actual, ya en orden cronológico) para quien necesita mirar
    por fechas —el cruce con CICLA y el UFC del Tablero—: el período actual arranca
    vacío cada mes y se llena con días de demora, y sin esto esas dos cosas quedaban
    ciegas los primeros días de cada mes."""
    p = laserenisima.obtener_periodos(cx["usuario"], cx["password"], cx["tambo"], ("anterior", "actual"))
    return {"entregas": p["anterior"] + p["actual"], "actual": p["actual"], "anterior": p["anterior"]}


def _refresh_laser_async(tambo, cx):
    key = _clave_laser(tambo, cx)
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _cache_set(key, _laser_traer(cx))
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@app.get("/api/laser/entregas")
@auth.requiere_rol("admin")
def api_laser_entregas():
    """Litros/grasa/proteínas/UFC/temperatura OFICIALES de La Serenísima (comprador) del tambo elegido, con su cuenta y
    su número de ⚙ Configuración (ver `laserenisima.conexion`).

    `?periodo=actual|anterior` pide uno a mano. Sin parámetro devuelve el actual, y si
    todavía no tiene entregas (el mes recién arranca y La Serenísima publica con días de
    demora) devuelve el anterior con un `aviso`, en vez de una pantalla en cero."""
    tambo = _tambo_del_request()
    cx, motivo = _conexion_laser(tambo)
    if cx is None:
        return jsonify({"error": motivo}), 400

    key = _clave_laser(tambo, cx)
    data, fresh = _cache_get(key, allow_stale=True, ttl=LASER_CACHE_TTL_S)
    if data is None:
        try:
            data = _laser_traer(cx)
        except laserenisima.LaserError as exc:
            return jsonify({"error": str(exc)}), 502
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": f"No se pudo consultar La Serenísima: {exc}"}), 502
        _cache_set(key, data)
    elif not fresh:
        _refresh_laser_async(tambo, cx)

    actual, anterior = data.get("actual") or [], data.get("anterior") or []
    pedido = request.args.get("periodo")
    if pedido not in ("actual", "anterior"):
        pedido = None
    mostrado = pedido or ("actual" if actual else "anterior")
    entregas = actual if mostrado == "actual" else anterior
    aviso = None
    if pedido is None and mostrado == "anterior":
        aviso = ("El período actual todavía no tiene entregas publicadas (La Serenísima las carga "
                 "con unos días de demora): se muestra el período anterior.")
    elif not entregas:
        aviso = "Este período no tiene entregas publicadas."
    litros = [e["litros"] for e in entregas if e["litros"] is not None]
    return jsonify({
        "periodo": mostrado, "aviso": aviso, "tambo_serenisima": cx["tambo"],
        "desde": entregas[0]["fecha"] if entregas else None,
        "hasta": entregas[-1]["fecha"] if entregas else None,
        "entregas": entregas,
        "resumen": {
            "total_entregas": len(entregas),
            "litros_total": round(sum(litros)) if litros else None,
            "grasa_promedio": _promedio(entregas, "grasa"),
            "proteinas_promedio": _promedio(entregas, "proteinas"),
            "ufc_promedio": _promedio(entregas, "ufc"),
            "temp_promedio": _promedio(entregas, "temperatura"),
        },
    })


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


def _cargas_cicla(desde, hasta, usuario, password) -> dict:
    """Cargas de Milky del rango, cacheadas (`/api/entregas/comparar` y el Balance de leche
    comparten la misma clave, así que no se loguea dos veces). Lanza lo que lance `cicla`."""
    def traer():
        cargas, incompleto = cicla.obtener_cargas(desde, hasta, usuario, password)
        return {"cargas": cargas, "incompleto": incompleto}
    return _cache_o_traer(f"cicla:{desde.isoformat()}:{hasta.isoformat()}", CICLA_CACHE_TTL_S, traer)


def _entregas_laser(tambo: str, cx: dict) -> dict:
    """Entregas de La Serenísima del tambo (los dos períodos), con el mismo caché que su tarjeta."""
    return _cache_o_traer(_clave_laser(tambo, cx), LASER_CACHE_TTL_S, lambda: _laser_traer(cx))


@app.get("/api/entregas/comparar")
@auth.requiere_rol("admin")
def api_entregas_comparar():
    """Compara, por día, los litros medidos por el caudalímetro (CICLA) contra
    los litros OFICIALES recibidos por el comprador (La Serenísima)."""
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

    tambo = _tambo_del_request()
    if not _tambo_con_milky(tambo):
        return jsonify({"error": "Milky (el caudalímetro CICLA) no está configurado para este tambo "
                                 "(⚙ Configuración › Entrega de leche)."}), 400
    cicla_usuario, cicla_pw = cicla.credenciales()
    if not (cicla_usuario and cicla_pw):
        return jsonify({"error": "Faltan las variables de entorno de Milky (MILKY_USUARIO/MILKY_PASSWORD)."}), 400
    cx, motivo = _conexion_laser(tambo)
    if cx is None:
        return jsonify({"error": motivo}), 400

    try:
        data_c = _cargas_cicla(desde, hasta, cicla_usuario, cicla_pw)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"CICLA: {exc}"}), 502
    try:
        data_l = _entregas_laser(tambo, cx)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"La Serenísima: {exc}"}), 502

    desde_s, hasta_s = desde.isoformat(), hasta.isoformat()
    # Solo las cargas que salieron a La Serenísima. Las de guachera las mide el
    # mismo caudalímetro pero no se venden: contarlas haría aparecer un desvío
    # contra el comprador que no existe.
    cargas_venta = cicla.solo_ventas(data_c["cargas"])
    cicla_por_dia, excluidos_por_dia = {}, {}
    for c in data_c["cargas"]:
        clave = _fecha_ar_a_iso(c["fecha"].split(" ")[0])
        if not (desde_s <= clave <= hasta_s) or c["lts_cicla"] is None:
            continue
        destino = excluidos_por_dia if not c.get("es_venta") else cicla_por_dia
        destino[clave] = destino.get(clave, 0) + c["lts_cicla"]

    laser_por_dia = {}
    for e in data_l["entregas"]:
        clave = _fecha_ar_a_iso(e["fecha"])
        if desde_s <= clave <= hasta_s and e["litros"] is not None:
            laser_por_dia[clave] = laser_por_dia.get(clave, 0) + e["litros"]

    dias = sorted(set(cicla_por_dia) | set(laser_por_dia))
    puntos = []
    for dia in dias:
        lc, ll = cicla_por_dia.get(dia), laser_por_dia.get(dia)
        dif = (lc - ll) if (lc is not None and ll is not None) else None
        dif_pct = round(dif / ll * 100, 1) if (dif is not None and ll) else None
        puntos.append({
            "fecha": dia, "lts_cicla": lc, "lts_serenisima": ll,
            "lts_otros_destinos": excluidos_por_dia.get(dia),
            "diferencia": dif, "diferencia_pct": dif_pct,
            "alerta": dif_pct is not None and abs(dif_pct) > cicla.UMBRAL_DIF_PCT,
        })

    resumen_c = cicla.resumen(data_c["cargas"])
    return jsonify({"desde": desde_s, "hasta": hasta_s, "dias": puntos,
                    "cicla_incompleto": data_c.get("incompleto", False),
                    "cargas_venta": len(cargas_venta),
                    "cargas_totales": len(data_c["cargas"]),
                    "lts_otros_destinos": round(sum(excluidos_por_dia.values())),
                    "destinos": resumen_c["destinos"],
                    "destinos_sin_clasificar": resumen_c["destinos_sin_clasificar"]})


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
    return tambo == tambos.PRINCIPAL_DE_FABRICA or configuracion_tambo.config_de(tambo).get("caudalimetro") == "cicla"


CAMION_FUENTES = {"la_serenisima": "La Serenísima", "delpro": "DelPro (despachos)"}


def _camion_balance(tambo: str, desde: datetime.date, hasta: datetime.date):
    """El "camión" del Balance (lo que se entregó): -> (litros por día | None, fuente | None, uso interno por día).

    1. La Serenísima, si el tambo la tiene conectada (`_conexion_laser`). Si falla NO se pasa a otra fuente en silencio:
       el balance sale sin camión, como siempre. Dos fuentes con nombres distintos que se cambian solas
       harían que el mismo gráfico signifique cosas distintas según el día.
    2. Si no, los despachos cargados en DelPro (menú Leche > Despachos de leche) con la leche de uso interno.
       Lanza `despachos_delpro.DespachosError` si no se pueden leer. Sin despachos en el rango: sin camión.
    """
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
    tiene_milky = _tambo_con_milky(tambo)
    cargas = {"cargas": [], "incompleto": False}
    if tiene_milky:
        usuario, password = cicla.credenciales()
        if not (usuario and password):
            raise BalanceError("Faltan las variables de entorno de Milky (MILKY_USUARIO/MILKY_PASSWORD).", 400)
        try:
            cargas = _cargas_cicla(desde, hasta, usuario, password)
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
                           "los litros del tanque (⚙ Configuración → caudalímetro CICLA), los de La Serenísima o los "
                           "despachos de leche cargados en DelPro (menú Leche > Despachos de leche).", 400)

    milky = balance_leche.litros_milky_por_dia(cargas["cargas"])
    precio = _precio_leche_balance(tambo)
    resultado = balance_leche.calcular(balance_leche.filas_kg(data_kg), milky, comprador,
                                       balance_leche.factor_de(tambo), uso_interno=uso, con_tanque=tiene_milky,
                                       precio_litro=precio["valor"])
    resultado.update({"desde": desde.isoformat(), "hasta": hasta.isoformat(),
                      "precio_leche": precio,
                      "camion_fuente": fuente,
                      "camion_fuente_label": CAMION_FUENTES.get(fuente),
                      "avisos": avisos,
                      "cicla_incompleto": cargas.get("incompleto", False),
                      "factor_defecto": balance_leche.FACTOR_DEFECTO,
                      "factor_densidad": round(balance_leche.FACTOR_DENSIDAD_TIPICO, 3)})
    return resultado


@app.get("/api/balance/leche")
@auth.requiere_rol("admin")
def api_balance_leche():
    """Balance de leche por día: DelPro (kg x factor) -> tanque de Milky -> La Serenísima."""
    tambo = _tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=BALANCE_DIAS_DEFECTO))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    try:
        return jsonify(_balance_leche(tambo, desde, hasta))
    except BalanceError as exc:
        return jsonify({"error": exc.mensaje}), exc.status


@app.post("/api/balance/factor")
@auth.requiere_rol("admin")
def api_balance_factor():
    """Guarda el factor litros/kg del tambo (calibración de DelPro, ver balance_leche.py)."""
    tambo = _tambo_del_request()
    try:
        return jsonify({"factor": balance_leche.guardar_factor(tambo, (request.json or {}).get("factor"))})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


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
        "sql": item["sql"].strip(), **data,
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
        return jsonify({"error": f"Error generando la consulta: {exc}"}), 502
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
        return jsonify({"error": f"No se pudo responder: {exc}"}), 502
    return jsonify(resultado)


# ---------------------------------------------------------------- informes personalizables

@app.get("/informes/")
@auth.requiere_rol("admin")
def informes_pagina():
    """La pantalla de informes. Plantilla propia (como /checklist/); el menú principal la muestra dentro de un marco con
    `?embebido=1`, que oculta su encabezado."""
    tambo = _tambo_del_request()
    return render_template("informes.html", tambo=tambo, nombre_tambo=tambos.nombre_de(tambo), embebido=request.args.get("embebido") == "1")


def _campos_sin_su_tabla(tambo: str, entre=None) -> set:
    """Los campos del catálogo que piden una tabla de DelPro que este tambo no tiene (hoy solo `BcsDailyData`, la cámara de condición corporal). `entre`: solo se miran esos ids, y la
    base se consulta únicamente si alguno pide una tabla (saber si hay cámara es una consulta)."""
    candidatos = [c for c in informes_catalogo.CATALOGO.values() if c.tabla and (entre is None or c.id in entre)]
    faltan = {"BcsDailyData"} if any(c.tabla == "BcsDailyData" for c in candidatos) and not _tiene_bcs_de(tambo) else set()
    return {c.id for c in candidatos if c.tabla in faltan}


def _campos_ausentes_que_usa(defn, tambo: str) -> list:
    """Las etiquetas de los campos de `defn` (columnas, condiciones, agrupación, orden o fórmulas) que piden una tabla que el tambo no tiene. Se busca el id del campo como palabra
    en toda la definición: así también aparece dentro de la fórmula de un campo calculado (`[LastBcsValue] * 2`). Un informe que no usa ningún campo de esos no consulta la base."""
    texto = json.dumps(defn, ensure_ascii=False)
    usados = {c.id for c in informes_catalogo.CATALOGO.values() if c.tabla and re.search("(?<![A-Za-z0-9_])" + re.escape(c.id) + "(?![A-Za-z0-9_])", texto)}
    if not usados:
        return []
    return [informes_catalogo.CATALOGO[i].etiqueta for i in sorted(_campos_sin_su_tabla(tambo, usados))]


@app.get("/api/informes/campos")
@auth.requiere_rol("admin")
def api_informes_campos():
    """El árbol de campos para armar un informe, por categoría. Nunca lleva el SQL de cada campo. Los que dependen de una tabla que el tambo no tiene (la cámara de condición
    corporal) no se ofrecen: armar un informe con ellos terminaría en un error de la base."""
    cats: dict = {}
    sin_tabla = _campos_sin_su_tabla(_tambo_del_request())
    for c in informes_catalogo.CATALOGO.values():
        if c.id in sin_tabla:
            continue
        campo = {"id": c.id, "etiqueta": c.etiqueta, "tipo": c.tipo, "unidad": c.unidad, "decimales": c.decimales,
                 "verificado": c.verificado, "agrupable": c.agrupable,
                 "aviso": "" if c.verificado else "Todavía no se comparó con un informe de DelPro: los valores pueden diferir."}
        if c.valores:                                      # una lista cerrada («sí/no», el estado de la reproducción): la pantalla ofrece un desplegable
            campo["valores"] = list(c.valores)
        cats.setdefault(c.categoria, []).append(campo)
    return jsonify({"categorias": [{"nombre": n, "campos": cs} for n, cs in cats.items()], "ia": agente.api_disponible()})


@app.post("/api/informes/ejecutar")
@auth.requiere_rol("admin")
def api_informes_ejecutar():
    """Corre un informe armado con los campos del catálogo. La definición se valida contra una lista cerrada: no entra SQL
    del usuario (ver `informes_motor`). `hoy` (AAAA-MM-DD, opcional) fija el «hoy» de los datos, para comparar con un informe
    de DelPro de otro día."""
    if not request.is_json:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "La definición del informe no es válida."}), 400
    hoy = cuerpo.get("hoy")
    defn = {k: v for k, v in cuerpo.items() if k != "hoy"}
    tambo = _tambo_del_request()
    ausentes = _campos_ausentes_que_usa(defn, tambo)
    if ausentes:                                       # sin la tabla la base contestaría con un error de objeto inexistente: se dice qué pasa en vez de un 502 genérico
        return jsonify({"error": f"Este tambo no tiene la cámara de condición corporal, y el informe usa: {', '.join(ausentes)}. Sacalos del informe para poder correrlo."}), 400
    try:
        r = informes_motor.ejecutar(defn, tambo, hoy=hoy)
    except informes_motor.InformeError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001  -- el detalle (servidor, usuario) no se le muestra a nadie
        _registrar("api_informes_ejecutar", exc)
        return jsonify({"error": "No se pudo leer la base de datos para este informe."}), 502
    r.pop("sql", None)
    return jsonify(r)


@app.post("/api/informes/formula")
@auth.requiere_rol("admin")
def api_informes_formula():
    """Dice si una fórmula de campo calculado —una cuenta, o unas reglas «si… entonces…» (`tipo` «reglas»)— es válida y qué campos usa, sin tocar la base: la pantalla lo llama mientras se
    escribe. De las reglas devuelve además los resultados posibles. Nunca devuelve el SQL."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "La fórmula tiene que enviarse como JSON."}), 400
    catalogo = informes_catalogo.CATALOGO
    tipo = cuerpo.get("tipo", "cuenta")
    respuesta = {"ok": True}
    try:
        if tipo == "reglas":
            _, usados, respuesta["resultados"] = informes_reglas.traducir(cuerpo.get("formula"), catalogo)
        elif tipo == "cuenta":
            _, usados = informes_formula.traducir(cuerpo.get("formula"), catalogo)
        else:
            return jsonify({"error": "Ese tipo de campo calculado no existe."}), 400
    except (informes_formula.FormulaError, informes_reglas.ReglasError) as exc:
        return jsonify({"error": str(exc)}), 400
    respuesta.update(campos=[{"id": u, "etiqueta": catalogo[u].etiqueta} for u in usados], verificado=all(catalogo[u].verificado for u in usados))
    return jsonify(respuesta)


@app.post("/api/informes/serie")
@auth.requiere_rol("admin")
def api_informes_serie():
    """La producción DIARIA de los animales de un informe, para graficarla en un rango de fechas (`informes_serie`). El cuerpo es la
    definición del informe más `grafico` (la configuración del gráfico, opcional) y `hoy` (el «hoy» de los datos, opcional). Devuelve los
    números por día y por serie; la pantalla calcula la medida, el intervalo y las estadísticas. Nunca devuelve el SQL."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    informe = {k: v for k, v in cuerpo.items() if k not in ("hoy", "grafico", "nombre", "tambo")}
    tambo = _tambo_del_request()                 # afuera del try: un «no tenés acceso» no es un error de la base
    try:
        r = informes_serie.ejecutar_serie(informe, cuerpo.get("grafico"), tambo, hoy=cuerpo.get("hoy"))
    except (informes_motor.InformeError, informes_serie.SerieError) as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001  -- el detalle (servidor, usuario) no se le muestra a nadie
        _registrar("api_informes_serie", exc)
        return jsonify({"error": "No se pudo leer la base de datos para este gráfico."}), 502
    return jsonify(r)


def _cuerpo_json_o_400():
    """El cuerpo JSON como dict, o None si no lo es (el llamador contesta 400)."""
    if not request.is_json:
        return None
    cuerpo = request.get_json(silent=True)
    return cuerpo if isinstance(cuerpo, dict) else None


_NOMBRE_CANAL_ENVIO = {"whatsapp": "WhatsApp", "telegram": "Telegram", "correo": "Correo"}


def _estado_del_envio(tambo: str, informe_id: int) -> dict:
    """La programación de un informe, qué canales hay y cuáles se pueden usar ahora (tildados en ⚙ Configuración y con sus credenciales cargadas)."""
    tildados, disponibles = config_alertas.estado(), set(_ids_de_canales_disponibles())
    canales = [{"id": cid, "nombre": _NOMBRE_CANAL_ENVIO[cid], "configurado": mod.configurado(), "activo": tildados[cid], "disponible": cid in disponibles}
               for cid, mod in _CANALES_MOD.items()]
    return {"envio": informes_envios.obtener(tambo, informe_id), "canales": canales, **_latido_del_envio()}


def _latido_del_envio() -> dict:
    """Cuándo revisó por última vez el hilo del envío programado y hace cuántos segundos: la pantalla avisa si hace rato que no mira (el hilo trabado o un servidor viejo)."""
    ultima = informes_envios.ultima_pasada()
    return {"ultima_pasada_texto": informes_envios.texto_fecha(ultima) if ultima else None,
            "ultima_pasada_hace_s": max(0, int((datetime.datetime.now() - ultima).total_seconds())) if ultima else None}


@app.get("/api/informes/envios")
@auth.requiere_rol("admin")
def api_informes_envios_resumen():
    """Qué informes tienen envío programado (para marcarlos en la lista): {id del informe: {activo, proximo_texto, canales}}."""
    r = informes_envios.listar(_tambo_del_request())
    return jsonify({"envios": {i: {"activo": e["activo"], "proximo_texto": e["proximo_texto"], "canales": e["canales"]} for i, e in r.items()}})


# El id de un informe es un INTEGER de SQLite: uno mayor que 2^63-1 (o 0) no puede existir, y en el conversor contesta 404 en vez de dar un 500 al llegar a la base.
@app.get("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/envio")
@auth.requiere_rol("admin")
def api_informe_envio_ver(informe_id):
    tambo = _tambo_del_request()
    if informes_guardados.obtener(tambo, informe_id) is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    return jsonify(_estado_del_envio(tambo, informe_id))


@app.put("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/envio")
@auth.requiere_rol("admin")
def api_informe_envio_guardar(informe_id):
    """Programa (o cambia, o pausa con `activo: false`) el envío de un informe guardado. No hay forma de borrar una programación."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "La programación tiene que enviarse como JSON."}), 400
    tambo = _tambo_del_request()
    if informes_guardados.obtener(tambo, informe_id) is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    if "activo" in cuerpo and not isinstance(cuerpo["activo"], bool):
        return jsonify({"error": "«activo» tiene que ser verdadero o falso."}), 400            # un «pausar» que falla hacia seguir mandando es lo riesgoso
    actual = informes_envios.obtener(tambo, informe_id)
    activo = cuerpo["activo"] if "activo" in cuerpo else (actual["activo"] if actual else True)      # guardar sin decir nada no reactiva una programación pausada
    try:
        informes_envios.guardar(tambo, informe_id, cuerpo.get("dias"), cuerpo.get("horas"), cuerpo.get("canales"), cuerpo.get("formato"), activo, auth.usuario_actual())
    except informes_envios.EnvioError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(_estado_del_envio(tambo, informe_id))


@app.get("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/envio/registro")
@auth.requiere_rol("admin")
def api_informe_envio_registro(informe_id):
    tambo = _tambo_del_request()
    if informes_guardados.obtener(tambo, informe_id) is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    return jsonify({"registro": informes_envios.registro(tambo, informe_id), **_latido_del_envio()})


@app.post("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/envio/probar")
@auth.requiere_rol("admin")
def api_informe_envio_probar(informe_id):
    """«Enviar ahora»: arma el informe como se mandaría y, SOLO si se pide (`enviar: true`), lo manda de verdad por los canales elegidos. No anota nada en
    el registro y anda con la programación pausada. Nunca devuelve el Excel ni detalles de los canales."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El pedido tiene que enviarse como JSON."}), 400
    tambo = _tambo_del_request()
    if informes_guardados.obtener(tambo, informe_id) is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    try:
        # `formato` (opcional): el del formulario, todavía sin guardar; `probar` lo valida contra «excel»/«texto». Sin él se usa el guardado.
        r = informes_envios.probar(tambo, informe_id, _enviar_informe_a_canal, cuerpo.get("canales"), cuerpo.get("enviar") is True, _ids_de_canales_disponibles,
                                   formato=cuerpo.get("formato"))
    except informes_envios.EnvioError as exc:
        return jsonify({"error": str(exc)}), 400
    except informes_motor.InformeError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001  -- el detalle (servidor, usuario) no se le muestra a nadie
        _registrar("api_informe_envio_probar", exc)
        return jsonify({"error": "No se pudo calcular el informe para la prueba."}), 502
    return jsonify(r)


@app.post("/api/informes/describir")
@auth.requiere_rol("admin")
def api_informes_describir():
    """Arma un informe a partir de una frase (`informes_lenguaje`). Devuelve la DEFINICIÓN, ya validada por el compilador, más lo que se entendió,
    los supuestos y las advertencias: NO la ejecuta ni la guarda (la pantalla la abre sin guardar y el usuario toca «Actualizar»). Una sola llamada
    a la IA (más una repetición si la definición no pasó la validación). Los errores nunca llevan detalles de la API ni del servidor."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El pedido tiene que enviarse como JSON."}), 400
    try:
        r = informes_lenguaje.armar(cuerpo.get("frase"), hoy=cuerpo.get("hoy"))
    except informes_lenguaje.SinIA as exc:
        return jsonify({"error": str(exc)}), 503
    except informes_lenguaje.TopeDePedidos as exc:
        return jsonify({"error": str(exc)}), 429
    except informes_lenguaje.IAFallo as exc:
        return jsonify({"error": str(exc)}), 502
    except informes_lenguaje.InformeIAError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001  -- nada del texto de la excepción llega a la pantalla
        _registrar("api_informes_describir", exc)
        return jsonify({"error": "No se pudo armar el informe ahora. Probá de nuevo en un rato o armalo a mano."}), 502
    return jsonify(r)


@app.get("/api/informes/delpro")
@auth.requiere_rol("admin")
def api_informes_delpro_listar():
    """Los informes que el tambo armó en DelPro, cada uno con lo que se puede traer a LactIA (`informes_delpro`), y los campos que más faltan.
    Solo LEE las tablas de informes de DDM (cuatro SELECT fijos, guardados 10 minutos); no escribe nada. `?solo_tambo=1` deja afuera los
    predefinidos de DeLaval; `?refrescar=1` vuelve a leer la base."""
    tambo = _tambo_del_request()
    try:
        datos = informes_delpro.cargar(tambo, refrescar=request.args.get("refrescar") == "1")
    except informes_delpro.DelProNoDisponible as exc:
        return jsonify({"disponible": False, "motivo": str(exc), "vacio": bool(getattr(exc, "vacio", False)), "informes": [],
                        "cuenta": {"completo": 0, "parcial": 0, "no_disponible": 0}, "faltantes": []})
    try:
        r = informes_delpro.listar(datos, solo_tambo=request.args.get("solo_tambo") == "1", rebanos=rebano.por_defecto(tambo))
    except Exception as exc:  # noqa: BLE001  -- nada del texto de la excepción llega a la pantalla
        _registrar("api_informes_delpro_listar", exc)
        return jsonify({"error": "No se pudieron leer los informes de DelPro ahora. Probá de nuevo en un rato."}), 502
    r["disponible"] = True
    return jsonify(r)


@app.get("/api/informes/delpro/<int:oid>")
@auth.requiere_rol("admin")
def api_informes_delpro_traer(oid):
    """UN informe de DelPro traducido a la definición de LactIA, con todo lo que no se pudo traer (columnas, filtros, orden...). No guarda nada:
    la pantalla lo abre como un informe nuevo sin guardar, para que el usuario lo revise."""
    tambo = _tambo_del_request()
    try:
        datos = informes_delpro.cargar(tambo)
    except informes_delpro.DelProNoDisponible as exc:
        return jsonify({"error": str(exc)}), 502
    try:
        return jsonify(informes_delpro.traducir_informe(datos, oid, rebanos=rebano.por_defecto(tambo)))
    except informes_delpro.InformeNoEncontrado:
        return jsonify({"error": "Ese informe de DelPro no existe."}), 404
    except Exception as exc:  # noqa: BLE001  -- un informe raro de DelPro no puede dar un 500 con detalles
        _registrar("api_informes_delpro_traer", exc)
        return jsonify({"error": "No se pudo leer ese informe de DelPro."}), 502


@app.post("/api/informes/delpro/traer")
@auth.requiere_rol("admin")
def api_informes_delpro_traer_varios():
    """Trae VARIOS informes de DelPro de una vez (los que se eligieron en la lista): cada uno se traduce y se GUARDA en `informes.db` con su nota de origen. No ejecuta nada contra la
    base. Uno que ya estaba (mismo nombre) no se pisa. `{"oids": [10, 11]}` -> `{"resultado": [{oid, nombre, estado, id?, motivo?}], traidos, ya_estaban, no_se_pudieron}`."""
    cuerpo = _cuerpo_json_o_400()
    oids = cuerpo.get("oids") if isinstance(cuerpo, dict) else None
    if not isinstance(oids, list) or not oids or len(oids) > informes_delpro.TRAER_MAX or not all(type(o) is int and o > 0 for o in oids):
        return jsonify({"error": f"Elegí entre 1 y {informes_delpro.TRAER_MAX} informes de DelPro para traer."}), 400
    tambo = _tambo_del_request()
    try:
        datos = informes_delpro.cargar(tambo)
    except informes_delpro.DelProNoDisponible as exc:
        return jsonify({"error": str(exc)}), 502
    usuario = auth.usuario_actual()

    def guardar(nombre, definicion, origen):
        try:
            return "traido", informes_guardados.crear(tambo, nombre, definicion, usuario, origen=origen)["id"]
        except informes_guardados.InformeGuardadoError as exc:
            if str(exc).startswith("Ya hay un informe"):                                # el mismo nombre (también si lo tiene uno archivado): ya se había traído, no se pisa
                return "ya_estaba", None
            raise
    try:
        resultado = informes_delpro.traer_varios(datos, oids, guardar, rebanos=rebano.por_defecto(tambo))
    except Exception as exc:  # noqa: BLE001  -- nada del texto de la excepción llega a la pantalla
        _registrar("api_informes_delpro_traer_varios", exc)
        return jsonify({"error": "No se pudieron traer los informes de DelPro ahora. Probá de nuevo en un rato."}), 502
    cuenta = lambda e: sum(1 for r in resultado if r["estado"] == e)
    return jsonify({"resultado": resultado, "traidos": cuenta("traido"), "ya_estaban": cuenta("ya_estaba"),
                    "no_se_pudieron": sum(1 for r in resultado if r["estado"] in ("no_se_puede", "no_existe", "error"))})


@app.get("/api/informes")
@auth.requiere_rol("admin")
def api_informes_listar():
    """La lista de informes. `?archivados=1` devuelve, en cambio, solo los archivados."""
    return jsonify({"informes": informes_guardados.listar(_tambo_del_request(), archivados=request.args.get("archivados") == "1")})


@app.get("/api/informes/<int(min=1, max=9223372036854775807):informe_id>")
@auth.requiere_rol("admin")
def api_informes_obtener(informe_id):
    r = informes_guardados.obtener(_tambo_del_request(), informe_id)
    return (jsonify(r), 200) if r else (jsonify({"error": "Ese informe no existe."}), 404)


@app.post("/api/informes")
@auth.requiere_rol("admin")
def api_informes_crear():
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    try:
        r = informes_guardados.crear(_tambo_del_request(), cuerpo.get("nombre"), cuerpo.get("definicion"),
                                     auth.usuario_actual(), favorito=bool(cuerpo.get("favorito")), origen=cuerpo.get("origen"))
    except informes_guardados.InformeGuardadoError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(r), 201


@app.put("/api/informes/<int(min=1, max=9223372036854775807):informe_id>")
@auth.requiere_rol("admin")
def api_informes_actualizar(informe_id):
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    tambo = _tambo_del_request()
    if informes_guardados.obtener(tambo, informe_id) is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    try:
        r = informes_guardados.actualizar(tambo, informe_id, nombre=cuerpo.get("nombre"),
                                          definicion=cuerpo.get("definicion"),
                                          favorito=cuerpo.get("favorito") if "favorito" in cuerpo else None,
                                          origen=cuerpo["origen"] if "origen" in cuerpo else informes_guardados.SIN_CAMBIO)   # sin la clave queda la nota; con null se quita
    except informes_guardados.InformeGuardadoError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(r)


@app.post("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/archivar")
@auth.requiere_rol("admin")
def api_informes_archivar(informe_id):
    """Archiva un informe: sale de la lista y se puede restaurar. **Su envío programado, si tenía, queda en pausa** (un archivado no manda nada)."""
    tambo = _tambo_del_request()
    try:
        r = informes_guardados.archivar(tambo, informe_id)
    except informes_guardados.InformeGuardadoError as exc:
        return jsonify({"error": str(exc)}), 404
    pausado = False
    try:
        envio = informes_envios.obtener(tambo, informe_id)
        if envio and envio["activo"]:
            informes_envios.pausar(tambo, informe_id)
            pausado = True
    except informes_envios.EnvioError:
        pass
    return jsonify({"informe": r, "envio_pausado": pausado})


@app.post("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/restaurar")
@auth.requiere_rol("admin")
def api_informes_restaurar(informe_id):
    """Devuelve un archivado a la lista. Su envío programado sigue en pausa: reactivarlo lo decide quien lo programó."""
    try:
        return jsonify({"informe": informes_guardados.restaurar(_tambo_del_request(), informe_id)})
    except informes_guardados.InformeGuardadoError as exc:
        return jsonify({"error": str(exc)}), 404


@app.delete("/api/informes/<int(min=1, max=9223372036854775807):informe_id>")
@auth.requiere_rol("admin")
def api_informes_eliminar(informe_id):
    """Elimina PARA SIEMPRE un informe ya archivado, con su envío programado y el registro de lo mandado. Uno que no está archivado contesta 409: hay que archivarlo primero."""
    tambo = _tambo_del_request()
    actual = informes_guardados.obtener(tambo, informe_id)
    if actual is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    if not actual["archivado"]:
        return jsonify({"error": "Archivalo primero: solo se elimina un informe archivado."}), 409
    try:
        informes_envios.borrar_de_informe(tambo, informe_id)
        informes_guardados.eliminar(tambo, informe_id)
    except informes_guardados.InformeGuardadoError as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify({"ok": True})


@app.post("/api/informes/exportar")
@auth.requiere_rol("admin")
def api_informes_exportar():
    """El informe como archivo Excel. Se vuelve a ejecutar acá (no se confía en lo que muestre el navegador)."""
    cuerpo = _cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    nombre = str(cuerpo.get("nombre") or "")[:informes_guardados.NOMBRE_MAX]
    defn = {k: v for k, v in cuerpo.items() if k not in ("hoy", "nombre", "tambo")}
    tambo = _tambo_del_request()
    try:
        r = informes_motor.ejecutar(defn, tambo, hoy=cuerpo.get("hoy"))
    except informes_motor.InformeError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001
        _registrar("api_informes_exportar", exc)
        return jsonify({"error": "No se pudo leer la base de datos para este informe."}), 502
    ahora = datetime.datetime.now()
    datos = informes_excel.a_xlsx(r, nombre or "Informe", condiciones=informes_motor.describir_condiciones(defn, con_dia=True, con_limite=True, hoy=cuerpo.get("hoy")), generado=ahora)
    return send_file(io.BytesIO(datos), as_attachment=True, download_name=informes_excel.nombre_de_archivo(nombre, ahora.date()),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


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
        respuesta = f"Hubo un error respondiendo: {exc}"
        _log_webhook(f"ERROR en agente.responder: {exc}")
    try:
        whatsapp.enviar(respuesta, destino=origen)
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
    usuario, password = cicla.credenciales()
    if _tambo_con_milky(tambo) and not (usuario and password):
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
    hoy = datetime.date.today().strftime("%Y-%m-%d")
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

    usuario, password = cicla.credenciales()
    if usuario and password:
        try:
            hoy = datetime.date.today()
            cargas, _incompleto = cicla.obtener_cargas(hoy - datetime.timedelta(days=1), hoy, usuario, password)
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


@app.get("/api/alertas/canales")
@auth.requiere_rol("admin")
def api_alertas_canales():
    """Estado de cada canal de alerta: si tiene credenciales cargadas
    (configurado) y si está tildado por el usuario (activo)."""
    estado = config_alertas.estado()
    nombres = {"whatsapp": "WhatsApp (Twilio, de pago)", "telegram": "Telegram (gratis)",
               "correo": "Email (gratis)"}
    return jsonify({"canales": [
        {"id": cid, "nombre": nombres[cid], "configurado": mod.configurado(), "activo": estado[cid]}
        for cid, mod in _CANALES_MOD.items()
    ]})


@app.post("/api/alertas/canales")
@auth.requiere_rol("admin")
def api_alertas_canales_set():
    """Tilda/destilda un canal de alerta."""
    body = request.json or {}
    canal = body.get("canal", "")
    try:
        config_alertas.set_activo(canal, bool(body.get("activo")))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@app.get("/api/alertas/horario")
@auth.requiere_rol("admin")
def api_alertas_horario():
    """Días de la semana y horarios en que se revisa y avisa."""
    return jsonify(config_alertas.horario())


@app.post("/api/alertas/horario")
@auth.requiere_rol("admin")
def api_alertas_horario_set():
    body = request.json or {}
    try:
        config_alertas.set_horario(body.get("dias", []), body.get("horas", []))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    _horario_alertas_cambiado.set()
    return jsonify({"ok": True})


@app.post("/api/alertas/probar")
@auth.requiere_rol("admin")
def api_alertas_probar():
    """Manda un mensaje de prueba por todos los canales activos y configurados,
    sin esperar al próximo ciclo de revisión."""
    try:
        _enviar_a_canales_activos("✅ Prueba de LactIA: si ves este mensaje, las alertas "
                                    "están funcionando.")
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True})


@app.post("/api/alertas/probar_ciclo")
@auth.requiere_rol("admin")
def api_alertas_probar_ciclo():
    """Arma y manda el mensaje consolidado REAL (Tablero + alertas puntuales
    + Check-list, ver _construir_mensaje_alertas) ya mismo, sin esperar al
    próximo horario -- para poder ver cómo queda el mensaje del día antes de
    que se dispare solo."""
    tambo = _tambo_del_request()
    try:
        texto, html = _construir_mensaje_alertas(tambo)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo armar el mensaje: {exc}"}), 500
    if not texto:
        return jsonify({"error": "Hoy no hay nada para avisar (ni Tablero tildado, ni alertas "
                                  "puntuales, ni novedades del check-list)."}), 400
    try:
        _enviar_resumen_a_canales_activos(texto, html)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True})


# --- Vigilat: reglas de aviso, contactos, confirmación (ver vigilat_motor.py) ----------------------------------
def _vigilat_generales() -> list:
    """Los nombres de los canales generales que mandarían ahora (los de ⚙ Configuración › Alertas)."""
    nombres = {"whatsapp": "WhatsApp", "telegram": "Telegram", "correo": "Correo"}
    return [nombres[c] for c in _ids_de_canales_disponibles()]


def _vigilat_salidas() -> list:
    """Las salidas del gateway que `iot_lavado.py` maneja: las únicas que pueden hacer sonar una alarma."""
    import iot_canales
    import iot_lavado
    en_uso = iot_lavado.actuadores_en_uso()
    return [{"clave": c, "nombre": iot_canales.nombre(c)} for c in iot_canales.SALIDAS if c in en_uso]


def _vigilat_estado_de_reglas(cfg: dict) -> dict:
    if not os.path.exists(vigilante_estado.RUTA_DB):
        return {"ultima_pasada": None, "reglas": {}}
    est = vigilat_estado.Estado()
    ultima = est.ultima_pasada()
    reglas = {}
    for r in cfg["reglas"]:
        m = est.leer_valor(f"vt:regla:{r['id']}") or {}
        reglas[r["id"]] = {"ultima": m.get("ultima"), "resultado": m.get("resultado")}
    return {"ultima_pasada": {"cuando": ultima[0].isoformat(), "resultado": ultima[1]} if ultima else None,
            "reglas": reglas}


@app.get("/api/vigilat/config")
@auth.requiere_rol("admin")
def api_vigilat_config():
    cfg, problema = vigilat_config.leer()
    tipos = {clave: {"nombre": t["nombre"], "descripcion": t["descripcion"], "modos": list(t["modos"]),
                     "nueva": vigilat_config.regla_nueva(clave, "nueva"),
                     "parametros": [{"clave": p[0], "texto": p[1], "min": p[2], "max": p[3], "defecto": p[4],
                                     "entero": p[5]} for p in t["parametros"]]}
             for clave, t in vigilat_config.TIPOS.items()}
    try:
        salidas = _vigilat_salidas()
    except Exception as exc:  # noqa: BLE001 - sin el módulo IoT la pantalla igual abre
        _registrar("api_vigilat_config", exc)
        salidas = []
    return jsonify({"config": cfg, "problema": problema, "tipos": tipos,
                    "canales": vigilat_acciones.disponibles(), "generales": _vigilat_generales(), "salidas": salidas,
                    "tambo": tambos.nombre_de(tambos.DEFAULT_TAMBO), **_vigilat_estado_de_reglas(cfg)})


@app.post("/api/vigilat/config")
@auth.requiere_rol("admin")
def api_vigilat_config_guardar():
    try:
        cfg = vigilat_config.guardar(request.get_json(silent=True))
    except vigilat_config.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    except OSError as exc:
        return jsonify({"error": f"No se pudo guardar ({type(exc).__name__})."}), 500
    return jsonify({"ok": True, "config": cfg})


@app.post("/api/vigilat/probar")
@auth.requiere_rol("admin")
def api_vigilat_probar():
    """Qué diría ahora cada regla (o la de `regla`) y a quién se lo mandaría. No manda ni anota NADA. Con `config` prueba
    lo que está en la pantalla aunque no se haya guardado."""
    body = request.get_json(silent=True) or {}
    try:
        cfg = vigilat_config.validar(body["config"]) if body.get("config") else vigilat_config.leer()[0]
    except vigilat_config.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    estado = vigilat_estado.Estado() if os.path.exists(vigilante_estado.RUTA_DB) else None
    try:
        reglas = vigilat_motor.probar(cfg, tambos.DEFAULT_TAMBO, regla_id=body.get("regla"), estado=estado,
                                      generales_ok=bool(_vigilat_generales()))
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo armar la prueba: {exc}"}), 500
    return jsonify({"reglas": reglas})


@app.post("/api/vigilat/probar_contacto")
@auth.requiere_rol("admin")
def api_vigilat_probar_contacto():
    """Manda un mensaje de prueba a UNA persona, por cada forma de contacto que tenga tildada."""
    persona = (request.get_json(silent=True) or {}).get("persona")
    try:
        rango = persona.get("rango") if isinstance(persona, dict) else None
        p = vigilat_config._persona(persona, [rango])
    except vigilat_config.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    if not p["canales"]:
        return jsonify({"error": f"{p['nombre']} no tiene ninguna forma de contacto tildada."}), 400
    disponibles = vigilat_acciones.disponibles()
    texto = f"✅ Prueba de Vigilat: {p['nombre']}, si leés esto, los avisos del tambo te van a llegar por acá."
    resultados = []
    for canal in p["canales"]:
        if not disponibles.get(canal):
            resultados.append({"canal": canal, "ok": False, "detalle": "no está configurado en este servidor"})
            continue
        try:
            vigilat_acciones.enviar(canal, p[canal], texto)
            resultados.append({"canal": canal, "ok": True, "detalle": "enviado"})
        except Exception as exc:  # noqa: BLE001 - el motivo va a la pantalla (los canales no incluyen credenciales)
            resultados.append({"canal": canal, "ok": False, "detalle": str(exc)[:300]})
    return jsonify({"resultados": resultados})


@app.get("/api/vigilat/situacion")
@auth.requiere_rol("admin", "operario")
def api_vigilat_situacion():
    """La luz de Vigilat de la barra de arriba y lo que hay para confirmar."""
    return jsonify(_vigilat_situacion())


@app.post("/api/vigilat/probar_confirmacion")
@auth.requiere_rol("admin")
def api_vigilat_probar_confirmacion():
    """Manda a UNA persona (de la lista guardada) un aviso de prueba que pide confirmación."""
    persona = (request.get_json(silent=True) or {}).get("persona")
    cfg, _problema = vigilat_config.leer()
    try:
        return jsonify(vigilat_motor.probar_confirmacion(cfg, tambos.DEFAULT_TAMBO, str(persona or ""),
                                                         vigilat_estado.Estado()))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/vigilat/probar_alarma")
@auth.requiere_rol("admin")
def api_vigilat_probar_alarma():
    salida = (request.get_json(silent=True) or {}).get("salida") or ""
    if salida not in [s["clave"] for s in _vigilat_salidas()]:
        return jsonify({"error": "Elegí una salida del gateway."}), 400
    bien, detalle = vigilat_acciones.sonar_alarma(salida)
    return jsonify({"ok": bien, "detalle": detalle})


@app.post("/api/vigilat/probar_audio")
@auth.requiere_rol("admin")
def api_vigilat_probar_audio():
    bien, detalle = vigilat_acciones.hablar("Atención. Esto es una prueba del audio de la sala.")
    return jsonify({"ok": bien, "detalle": detalle})


@app.get("/api/vigilat/telegram/chats")
@auth.requiere_rol("admin")
def api_vigilat_telegram_chats():
    try:
        return jsonify({"chats": telegram_bot.chats_recientes()})
    except telegram_bot.TelegramError as exc:
        return jsonify({"error": str(exc)}), 502


def _vigilat_rango_pedido():
    hoy = datetime.date.today()
    hasta = datetime.date.fromisoformat(request.args["hasta"]) if request.args.get("hasta") else hoy
    desde = (datetime.date.fromisoformat(request.args["desde"]) if request.args.get("desde")
             else hasta - datetime.timedelta(days=6))
    return (desde, hasta) if desde <= hasta else (hasta, desde)


def _vigilat_historial(desde, hasta, limite=500) -> list:
    if not os.path.exists(vigilante_estado.RUTA_DB):
        return []
    return vigilat_estado.Estado().historial(desde, hasta, limite)


def _vigilat_aviso_publico(a: dict) -> dict:
    """Un aviso para la pantalla: sin las llaves de confirmación."""
    salida = {k: a[k] for k in ("id", "creado", "regla_nombre", "prioridad", "texto", "estado", "nivel",
                                "requiere_conf", "confirmado_por", "confirmado_en", "confirmado_via")}
    salida["niveles"] = len(a["escalera"])
    salida["envios"] = [{k: e[k] for k in ("persona", "canal", "nivel", "estado", "enviado_en", "error")}
                        for e in a["envios"]]
    salida["eventos"] = a["eventos"]
    return salida


@app.get("/api/vigilat/avisos")
@auth.requiere_rol("admin")
def api_vigilat_avisos():
    try:
        desde, hasta = _vigilat_rango_pedido()
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    return jsonify({"desde": desde.isoformat(), "hasta": hasta.isoformat(),
                    "avisos": [_vigilat_aviso_publico(a) for a in _vigilat_historial(desde, hasta)]})


@app.get("/api/vigilat/avisos.csv")
@auth.requiere_rol("admin")
def api_vigilat_avisos_csv():
    """La historia de los avisos para analizarla en una planilla: un renglón por aviso."""
    try:
        desde, hasta = _vigilat_rango_pedido()
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400

    def celda(v):
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@") else v          # que Excel no lo tome por una fórmula

    def personas(aviso, estados):
        return ", ".join(f"{e['persona']} ({e['canal']})" for e in aviso["envios"] if e["estado"] in estados)

    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator="\r\n")
    w.writerow(["Aviso", "Fecha y hora", "Prioridad", "Regla", "Texto", "Estado", "Nivel alcanzado", "Enviado a",
                "No enviado a", "Confirmado por", "Confirmado el", "Minutos hasta confirmar", "Historia"])
    for a in reversed(_vigilat_historial(desde, hasta, limite=20000)):
        minutos = ""
        if a["confirmado_en"]:
            demora = datetime.datetime.fromisoformat(a["confirmado_en"]) - datetime.datetime.fromisoformat(a["creado"])
            minutos = round(demora.total_seconds() / 60)
        w.writerow([celda(x) for x in (
            a["id"], a["creado"].replace("T", " "), a["prioridad"], a["regla_nombre"], a["texto"], a["estado"],
            a["nivel"], personas(a, ("enviado",)), personas(a, ("fallido", "incierto", "retenido", "vencido")),
            a["confirmado_por"], (a["confirmado_en"] or "").replace("T", " "), minutos,
            " | ".join(f"{e['cuando'][11:16]} {e['texto']}" for e in a["eventos"]))])
    return send_file(io.BytesIO(salida.getvalue().encode("utf-8-sig")), as_attachment=True,
                     download_name=f"vigilat_{desde.isoformat()}_{hasta.isoformat()}.csv", mimetype="text/csv")


@app.get("/api/vigilat/avisos/recientes")
@auth.requiere_rol("admin", "operario")
def api_vigilat_avisos_recientes():
    """Los avisos de ayer y hoy, y los que sigan sin confirmar: lo que se muestra en la Bitácora."""
    if _tambo_del_request() != tambos.DEFAULT_TAMBO:
        return jsonify({"avisos": []})
    hoy = datetime.date.today()
    ayer = (hoy - datetime.timedelta(days=1)).isoformat()
    avisos = [a for a in _vigilat_historial(hoy - datetime.timedelta(days=7), hoy, limite=100)
              if a["creado"][:10] >= ayer or a["estado"] in vigilat_estado.ABIERTOS]
    return jsonify({"avisos": [{k: a[k] for k in ("id", "creado", "regla_nombre", "texto", "estado",
                                                  "requiere_conf", "confirmado_por")} for a in avisos[:30]]})


@app.post("/api/vigilat/avisos/<int:aviso_id>/confirmar")
@auth.requiere_rol("admin", "operario")
def api_vigilat_confirmar(aviso_id):
    if not os.path.exists(vigilante_estado.RUTA_DB):
        return jsonify({"error": "Ese aviso no existe."}), 404
    if not vigilat_motor.confirmar(vigilat_estado.Estado(), aviso_id, auth.usuario_actual(), "desde LactIA"):
        return jsonify({"error": "Ese aviso no está esperando confirmación."}), 409
    return jsonify({"ok": True})


VIGILAT_ENLACE_DIAS = 7
_VIGILAT_LLAVE_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")


@app.route("/vigilat/c/<llave>", methods=["GET", "POST"])
def vigilat_confirmar(llave):
    """La página del enlace «Confirmá que lo viste». Pública (se abre desde el teléfono de quien recibió el aviso), pero
    solo con la llave de ese envío. **Abrirla no confirma nada** —WhatsApp, Telegram y los antivirus del correo abren los
    enlaces solos—: confirma el botón, que es un POST."""
    estado = envio = None
    if _VIGILAT_LLAVE_RE.fullmatch(llave) and os.path.exists(vigilante_estado.RUTA_DB):
        estado = vigilat_estado.Estado()
        envio = estado.envio_por_token(llave)
    aviso = estado.aviso(envio["aviso_id"]) if envio else None
    vencido = bool(aviso) and (datetime.datetime.now() - datetime.datetime.fromisoformat(aviso["creado"])
                               > datetime.timedelta(days=VIGILAT_ENLACE_DIAS))
    if not aviso or vencido:
        return render_template("vigilat_confirmar.html", aviso=None, vencido=vencido), 410 if vencido else 404
    if request.method == "POST":
        vigilat_motor.confirmar(estado, aviso["id"], envio["persona"], "enlace")
        return redirect(url_for("vigilat_confirmar", llave=llave))
    creado = datetime.datetime.fromisoformat(aviso["creado"])
    resp = make_response(render_template(
        "vigilat_confirmar.html", aviso=aviso, persona=envio["persona"], vencido=False,
        cuando=f"{veredicto_baja.fecha_larga(creado.date().isoformat())} {creado:%H:%M}",
        confirmado_en=(aviso["confirmado_en"] or "").replace("T", " ")[11:16]))
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


# --- Alimentación: conciliación de lotes con grupos --------------------------
# El lado DelPro es barato (25 filas) pero el del proveedor implica un login
# contra un sitio externo, así que se cachea igual que CICLA.
CONCILIACION_CACHE_TTL_S = 600

# Ventana para decidir si un lote se usa. Un mes: alcanza para que un lote real
# aparezca aunque se descargue día por medio, y es corto como para que uno que
# se dejó de usar salga de la lista sin que haya que borrarlo en Haasten.
CONCILIACION_DIAS_USO = 30


def _conciliacion_estado(tambo: str, refrescar: bool = False) -> dict:
    """Los dos lados cruzados, más el estado del proveedor.

    Si el proveedor falla —falta configuración, se cayó el sitio— NO se corta:
    se devuelve igual el lado DelPro y el mapeo guardado, con el motivo en
    `proveedor.error`. La pantalla tiene que servir para mirar los grupos
    aunque el mixer esté incomunicado.
    """
    herd = rebano.por_defecto(tambo)
    key = f"{tambo}:conciliacion_grupos:{herd}"
    data, _ = _cache_get(key, allow_stale=True, ttl=CONCILIACION_CACHE_TTL_S)
    if data is None or refrescar:
        data = {
            "grupos": db.run_query(conciliacion.sql_grupos(salas.grupos_subquery(tambo), herd),
                                   tambo=tambo, max_rows=500),
            "dias": db.run_query(conciliacion.sql_dias_animaldaily(herd), tambo=tambo, max_rows=60),
            "cambio": db.run_query(conciliacion.sql_ultimo_cambio_grupo(herd),
                                   tambo=tambo, max_rows=5),
        }
        _cache_set(key, data)

    prov = proveedores.de(tambo)
    key_prov = f"{tambo}:conciliacion_proveedor"
    lotes, kg_lote = [], None
    info = {"nombre": prov.NOMBRE, "error": None, "equipos": [],
            "dias_uso": CONCILIACION_DIAS_USO}
    guardado, _ = _cache_get(key_prov, allow_stale=True, ttl=CONCILIACION_CACHE_TTL_S)
    if guardado is not None and not refrescar:
        lotes, kg_lote, info = guardado["lotes"], guardado["kg_lote"], guardado["info"]
    else:
        try:
            lotes = prov.lotes()
            info["equipos"] = [{k: v for k, v in e.items() if not k.startswith("_")}
                               for e in prov.equipos()]
            # Qué lotes RECIBEN comida de verdad. Sin esto, los catorce lotes que
            # el tambo dejó configurados y no usa piden grupo y generan catorce
            # alertas falsas que tapan las verdaderas.
            hoy = datetime.date.today()
            kg_lote = conciliacion.kg_por_lote(
                prov.consumos(hoy - datetime.timedelta(days=CONCILIACION_DIAS_USO), hoy))
            _cache_set(key_prov, {"lotes": lotes, "kg_lote": kg_lote, "info": info})
        except Exception as exc:  # noqa: BLE001
            info["error"] = str(exc)

    grupos = conciliacion.grupos_de(data["grupos"])
    mapeo = conciliacion.mapeo_de(tambo)
    salida = conciliacion.analizar(grupos, lotes, mapeo, kg_lote)
    ultimo_cambio = (data["cambio"]["rows"] or [[None]])[0][0]
    salida.update({
        "tambo": tambo,
        "tambo_nombre": tambos.nombre_de(tambo),
        "mapeo": mapeo,
        "proveedor": info,
        "frescura": {
            "ultimo_cambio_grupo": ultimo_cambio,
            "animaldaily": conciliacion.ultimo_dia_completo(data["dias"]),
            "hoy": datetime.date.today().isoformat(),
        },
    })
    return salida


@app.get("/api/alimentacion/conciliacion")
@auth.requiere_rol("admin")
def api_alimentacion_conciliacion():
    """Lotes del proveedor de alimentación contra grupos de DelPro, con el mapeo
    guardado, las diferencias de cabezas y las sugerencias. Ver `conciliacion.py`."""
    tambo = _tambo_del_request()
    refrescar = request.args.get("refrescar") in ("1", "true", "si")
    try:
        return jsonify(_conciliacion_estado(tambo, refrescar))
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502


TABLERO_MIXER_CACHE_TTL_S = 600


def _del_proveedor_de_alimentacion(metodo: str, que: str):
    """Lo que el proveedor de alimentación del tambo da con `metodo` (`tablero`, `operarios`...). Es OPCIONAL en la
    interfaz de `proveedores` (ver su docstring): un proveedor que no lo ofrece contesta `disponible: false` con el
    motivo, no un error. No toca la base DelPro: todo viene del proveedor. Se guarda 10 minutos (`?refrescar=1` lo
    vuelve a pedir) y un error no se guarda."""
    tambo = _tambo_del_request()
    refrescar = request.args.get("refrescar") in ("1", "true", "si")
    try:
        prov = proveedores.de(tambo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 502
    nombre = getattr(prov, "NOMBRE", "")
    if not hasattr(prov, metodo):
        return jsonify({"disponible": False, "proveedor": nombre,
                        "mensaje": f"{nombre or 'El sistema de alimentación de este tambo'} todavía no ofrece "
                                   f"{que}."})
    clave = f"{tambo}:alim_{metodo}"
    if not refrescar:
        datos, _ = _cache_get(clave, ttl=TABLERO_MIXER_CACHE_TTL_S)
        if datos is not None:
            return jsonify(datos)
    try:
        datos = {"disponible": True, **getattr(prov, metodo)()}
    except Exception as exc:  # noqa: BLE001 - el motivo va a la pantalla
        return jsonify({"error": str(exc)}), 502
    _cache_set(clave, datos)
    return jsonify(datos)


@app.get("/api/alimentacion/tablero")
@auth.requiere_rol("admin")
def api_alimentacion_tablero():
    """El tablero del mixer (tarjetas, kg por día con sus alertas, puntaje de operarios), tal como lo da el proveedor."""
    return _del_proveedor_de_alimentacion("tablero", "este tablero")


def iniciar_copia_alertas():
    """Arranca el hilo que copia las alertas del sistema de alimentación (MixerOne) a una base local, cada pocas horas
    (ver `alertas_guardadas.py`: no se sabe si MixerOne guarda el historial para siempre).

    NO se arranca al importar `app`: lo llama `servidor.py` DESPUÉS de tomar el candado de instancia única, igual que
    el vigilante, para que `precalentar.py`, los diagnósticos y las pruebas no tengan cada uno el suyo."""
    return alertas_guardadas.iniciar_hilo()


@app.get("/api/alimentacion/alertas-copia")
@auth.requiere_rol("admin")
def api_alimentacion_alertas_copia():
    """Qué hay copiado de las alertas del mixer: cuántas, desde cuándo y cómo salió la última sincronización."""
    return jsonify(alertas_guardadas.resumen(_tambo_del_request()))


@app.get("/api/alimentacion/entrega-vs-produccion")
@auth.requiere_rol("admin")
def api_alimentacion_entrega_vs_produccion():
    """La entrega de comida de cada rodeo (cumplimiento de kg y puntualidad, del proveedor de alimentación) al lado de la
    leche por vaca de ese rodeo (DelPro), día por día. Ver `entrega.py`: con pocos días de historia NO se ve relación entre
    las dos cosas, y la pantalla lo dice; sirve para mirar qué pasó cada día.

    El cruce rodeo del mixer ↔ grupo de DelPro es el de ⚙ Conciliación de grupos. Si falta el mapeo o falla la base la
    entrega sale igual, sin leche y con el motivo en `avisos`: el proveedor es la fuente principal y DelPro el agregado."""
    tambo = _tambo_del_request()
    refrescar = request.args.get("refrescar") in ("1", "true", "si")
    try:
        prov = proveedores.de(tambo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 502
    nombre = getattr(prov, "NOMBRE", "")
    if not hasattr(prov, "entregas_por_rodeo"):
        return jsonify({"disponible": False, "proveedor": nombre,
                        "mensaje": f"{nombre or 'El sistema de alimentación de este tambo'} todavía no ofrece la entrega "
                                   "de comida por rodeo."})
    clave = f"{tambo}:alim_entrega_vs_produccion"
    if not refrescar:
        datos, _ = _cache_get(clave, ttl=TABLERO_MIXER_CACHE_TTL_S)
        if datos is not None:
            return jsonify(datos)
    try:
        ent = prov.entregas_por_rodeo()
    except Exception as exc:  # noqa: BLE001 - el motivo va a la pantalla
        return jsonify({"error": str(exc)}), 502

    avisos, leche, ultimo, guardable = list(ent.get("avisos") or []), {}, None, True
    mapeo = conciliacion.lote_de_grupo(tambo)
    if not mapeo:
        avisos.append("No hay rodeos del mixer asignados a grupos de DelPro: sin eso no se puede poner la leche al lado de "
                      "la entrega. Se define en Alimentación › Conciliación de grupos.")
    else:
        try:
            herd = rebano.por_defecto(tambo)
            ultimo = conciliacion.ultimo_dia_completo(
                db.run_query(conciliacion.sql_dias_animaldaily(herd), tambo=tambo, max_rows=60))["fecha"]
            v = ent.get("ventana") or {}
            prod = db.run_query(alimentacion.sql_produccion_grupo_dia(v["desde"], v["hasta"], herd),
                                tambo=tambo, max_rows=4000)
            rodeo_de = conciliacion.alinear_lotes(mapeo, {r["rodeo"] for r in ent["rodeos"]})
            for f in alimentacion._filas(prod):
                rodeo = rodeo_de.get(int(f["grupo"]))
                if rodeo:
                    x = leche.setdefault(rodeo, {}).setdefault(str(f["fecha"])[:10], {"vacas": 0, "kg": 0.0})
                    # Acá es un promedio por vaca (no se reparte comida): solo las que tienen el día completo.
                    x["vacas"] += int(f["vacas_completas"] or 0)
                    x["kg"] += float(f["kg_completas"] or 0)
        except Exception as exc:  # noqa: BLE001 - sin DelPro la entrega sale igual
            avisos.append(f"No se pudo leer la leche de DelPro: {exc}")
            leche, guardable = {}, False
    datos = {"disponible": True, "proveedor": ent.get("proveedor"), "ventana": ent.get("ventana"),
             "ultimo_dia_completo": ultimo, "rodeos": entrega.con_leche(ent["rodeos"], leche, ultimo or ""),
             "avisos": avisos}
    if guardable:
        _cache_set(clave, datos)
    return jsonify(datos)


@app.get("/api/alimentacion/operarios")
@auth.requiere_rol("admin")
def api_alimentacion_operarios():
    """Los operarios del mixer analizados junto con las alertas que detecta el sistema (ver `operarios.py`)."""
    return _del_proveedor_de_alimentacion("operarios", "el análisis de operarios")


@app.post("/api/alimentacion/conciliacion")
@auth.requiere_rol("admin")
def api_alimentacion_guardar_conciliacion():
    """Guarda el mapeo lote↔grupo del tambo y devuelve el estado recalculado.

    Body: {"lotes": [{"lote": str, "grupos": [oid], "nota": str}],
           "grupos_sin_alimentacion": [oid], "umbral_pct": n, "umbral_cabezas": n}
    """
    tambo = _tambo_del_request()
    try:
        conciliacion.guardar_mapeo(tambo, request.json or {},
                                   usuario=auth.usuario_actual(),
                                   ahora=datetime.datetime.now().isoformat(timespec="seconds"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        return jsonify(_conciliacion_estado(tambo))
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502


CONVERSION_CACHE_TTL_S = 1800


def _pedir_conversion(key: str, traer):
    """Lo guardado para una pantalla de conversión. Lo que falta, venció o falló se manda a calcular aparte; después de
    dos fallos seguidos espera `ESPERA_TRAS_FALLO_S`.

    Devuelve (lo guardado o None, si quedó calculándose, y —solo si venció— de cuándo es lo que se muestra)."""
    data, fresco = _cache_get(key, allow_stale=True, ttl=CONVERSION_CACHE_TTL_S)
    lectura = _de_cuando(key, CONVERSION_CACHE_TTL_S)      # antes de mandar a calcular: habla de lo que se leyó
    calcular = data is None or ((data.get("error") or not fresco) and not _en_espera(key))
    if calcular:                                           # si ya hay otro calculándolo, este hilo no hace nada
        threading.Thread(target=_recalcular_conversion, args=(key, traer), daemon=True).start()
    if lectura:
        lectura["recalculando"] = calcular
    return data, calcular, lectura


def _traer_conversion_historica(tambo: str, herd, desde: datetime.date) -> dict:
    """Lo que se guarda para «Conversión histórica», desde la fecha pedida."""
    # Se corta en el último día COMPLETO de AnimalDaily. Los dos sistemas no van al día parejo —DelPro queda unos cinco
    # días atrás y Haasten tiene lo de hoy—, así que la última semana sale calculada contra dos días de leche y da una
    # barra que no significa nada.
    d_dias = db.run_query(conciliacion.sql_dias_animaldaily(herd), tambo=tambo, max_rows=60)
    ultimo = conciliacion.ultimo_dia_completo(d_dias)
    hasta = (datetime.date.fromisoformat(ultimo["fecha"]) if ultimo["fecha"]
             else datetime.date.today())
    consumos = proveedores.de(tambo).consumos(desde, hasta)
    ms, _diag = alimentacion.ms_por_lote_dia(consumos)
    # Valorización: en su propio try/except, como en la pestaña de conversión. La serie física no puede caerse porque
    # falte una planilla que el tambo mantiene a mano.
    costo, precio_litro, res_precios = {}, None, {}
    try:
        pr = _precios_para_costear(tambo)
        _dc = {}
        if pr.get("precios"):
            costo, _dc = alimentacion.costo_por_lote_dia(consumos, pr["precios"])
        precio_litro = pr.get("precio_litro")
        res_precios = precios_alimentos.resumen(datos=pr, estimados_en_uso=_dc.get("ingredientes_estimados"))
    except Exception as exc:  # noqa: BLE001
        res_precios = {"error": str(exc)}
    datos = {
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "ms": {f"{l}|{f.isoformat()}": v for (l, f), v in ms.items()},
        "costo": {f"{l}|{f.isoformat()}": v for (l, f), v in costo.items()},
        "precio_litro": precio_litro,
        "precios": res_precios,
        "prod_dia": db.run_query(alimentacion.sql_produccion_grupo_dia(desde, hasta, herd),
                                 tambo=tambo, max_rows=20000),
        "solidos": db.run_query(conversion_historica.sql_solidos_por_control(desde, hasta, herd),
                                tambo=tambo, max_rows=200),
        "ordene": db.run_query(conversion_historica.sql_grupos_ordene(salas.grupos_subquery(tambo), herd),
                               tambo=tambo, max_rows=200),
        "lactancia": db.run_query(
            conversion_historica.sql_produccion_por_lactancia(salas.grupos_subquery(tambo), desde, hasta, herd),
            tambo=tambo, max_rows=20000),
    }
    entregas, sin_dato = _entregas_para_solidos(tambo)
    datos["usina"] = {"entregas": entregas, "sin_dato": sin_dato}
    return datos


@app.get("/api/alimentacion/conversion")
@auth.requiere_rol("admin")
def api_alimentacion_conversion():
    """Eficiencia de conversión: kg de sólidos por kg de materia seca, y kg de leche
    corregida por energía (grasa + proteína + lactosa) por kg de materia seca, por
    grupo y por vaca. Ver `alimentacion.py` — es una medida de GRUPO, la materia seca
    por vaca es un reparto del corral, y la lactosa no está medida en todos los tambos
    (`pct_lactosa_medida` dice cuánto)."""
    tambo = _tambo_del_request()
    herd = rebano.por_defecto(tambo)
    try:
        dias = min(int(request.args.get("dias") or alimentacion.DIAS_DEFECTO),
                   alimentacion.RANGO_MAX_DIAS)
    except ValueError:
        return jsonify({"error": "Cantidad de días inválida."}), 400

    mapeo = conciliacion.lote_de_grupo(tambo)
    if not mapeo:
        return jsonify({"error": "Todavía no hay ningún lote asignado a un grupo. "
                                 "Definí el mapeo en la pestaña «Conciliación de grupos» "
                                 "y volvé acá."}), 409

    data, calculando, lectura = _pedir_conversion(f"{tambo}:alim_conversion:{herd}:{dias}",
                                                  lambda: _traer_conversion(tambo, herd, dias))
    if data is None or (data.get("error") and calculando):
        return jsonify({"calentando": True,
                        "mensaje": "Calculando la conversión (leche, sólidos y "
                                   "materia seca de las últimas semanas)…"}), 202

    if data.get("error"):
        return jsonify({"error": data["error"]}), 502

    def _por_lote_fecha(d):
        """El caché guarda las claves como 'lote|fecha' (JSON no admite tuplas)."""
        out = {}
        for clave, v in (d or {}).items():
            lote, fecha = clave.rsplit("|", 1)
            out[(lote, datetime.date.fromisoformat(fecha))] = v
        return out

    salida = alimentacion.analizar(
        data["prod_dia"], data["prod_vaca"], data["solidos"],
        _por_lote_fecha(data["ms"]),
        conciliacion.grupos_de(data["grupos"]), mapeo, data["diagnostico"],
        costo_lote_dia=_por_lote_fecha(data.get("costo")),
        precio_litro=data.get("precio_litro"), composicion=_composicion_del_tambo(tambo, data))
    salida.update({"desde": data["desde"], "hasta": data["hasta"], "dias": dias, **lectura})
    return jsonify(salida)


@app.get("/api/alimentacion/conversion-historica")
@auth.requiere_rol("admin")
def api_alimentacion_conversion_historica():
    """Cómo varió la conversión semana a semana, y los sólidos mes a mes.

    Ver `conversion_historica.py`. La pestaña hermana («Eficiencia de
    conversión») contesta cuánto convierte hoy cada rodeo; esta contesta si
    viene mejorando, que es lo que dice si un cambio de ración sirvió.
    """
    tambo = _tambo_del_request()
    herd = rebano.por_defecto(tambo)
    hoy = datetime.date.today()
    try:
        desde = datetime.date.fromisoformat(
            request.args.get("desde") or conversion_historica.INICIO_ALIMENTACION)
    except ValueError:
        return jsonify({"error": "Fecha de inicio inválida."}), 400
    # Antes de que arrancara el sistema de alimentación no hay con qué cruzar
    # la leche: pedir más atrás devolvería semanas vacías, no historia.
    desde = max(desde, datetime.date.fromisoformat(
        conversion_historica.INICIO_ALIMENTACION))
    desde = max(desde, hoy - datetime.timedelta(days=conversion_historica.RANGO_MAX_DIAS))

    mapeo = conciliacion.lote_de_grupo(tambo)
    if not mapeo:
        return jsonify({"error": "Todavía no hay ningún lote asignado a un grupo. "
                                 "Definí el mapeo en la pestaña «Conciliación de grupos» "
                                 "y volvé acá."}), 409

    data, calculando, lectura = _pedir_conversion(f"{tambo}:alim_conv_hist:{herd}:{desde.isoformat()}",
                                                  lambda: _traer_conversion_historica(tambo, herd, desde))
    if data is None or (data.get("error") and calculando):
        return jsonify({"calentando": True,
                        "mensaje": "Reconstruyendo la historia de conversión "
                                   "(leche diaria y descargas de mixer)…"}), 202

    if data.get("error"):
        return jsonify({"error": data["error"]}), 502

    def _por_lote_fecha(d):
        out = {}
        for clave, v in (d or {}).items():
            lote, fecha = clave.rsplit("|", 1)
            out[(lote, datetime.date.fromisoformat(fecha))] = v
        return out

    usina = data.get("usina") or {}
    composicion = composicion_leche.preparar_historia(configuracion_tambo.config_de(tambo), usina.get("entregas"),
                                                      usina.get("sin_dato"))
    salida = conversion_historica.armar(
        data["prod_dia"], _por_lote_fecha(data["ms"]), mapeo, data["solidos"],
        datetime.date.fromisoformat(data["hasta"]),
        [f[0] for f in data["ordene"]["rows"]],
        costo_lote_dia=_por_lote_fecha(data.get("costo")),
        precio_litro=data.get("precio_litro"), composicion=composicion)
    salida["por_lactancia"] = conversion_historica.lactancia(
        data["lactancia"], datetime.date.fromisoformat(data["hasta"]))
    salida.update({"desde": data["desde"], "hasta": data["hasta"],
                   "composicion": {k: composicion[k] for k in ("fuente", "manual", "sin_usina")},
                   "precios": data.get("precios") or {}, **lectura})
    return jsonify(salida)


SALA_VIEJA_S = 180      # una lectura de la sala con más que esto se avisa (`vencido`): la pantalla no la muestra como de ahora


def _refresh_sala_async(tambo: str, consulta_id: str, vivo: bool):
    """Recalcula la sala convencional en segundo plano. No usa el registro
    `_SQL` porque la consulta depende de tambo/ventana configurada, no es un
    texto fijo como el resto de las consultas cacheadas."""
    key = _clave(tambo, consulta_id)
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            sql = (sala_convencional.sql_sala_vivo(tambo) if vivo
                   else sala_convencional.sql_sala_sesion())
            _cache_set(key, db.run_query(sql, tambo=tambo, max_rows=3000))
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


def _refresh_sala_inc_async(tambo: str):
    key = _clave(tambo, "sala_inc")
    with _cache_lock:
        if _ocupada(key):
            return
        _refreshing.add(key)

    def worker():
        try:
            _cache_set(key, db.run_query(
                sala_convencional.sql_sala_incidencias(), tambo=tambo, max_rows=500))
        except Exception as exc:  # noqa: BLE001
            _anotar_resultado(key, False, exc)
        else:
            _anotar_resultado(key, True)
        finally:
            with _cache_lock:
                _refreshing.discard(key)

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


@app.get("/api/sala/config")
def api_sala_config():
    """Configuración vigente de la sala convencional (lados, puestos por lado,
    ventana en vivo). Ver `sala_convencional.py`."""
    tambo = _tambo_del_request()
    error = _no_es_sala_convencional(tambo)
    if error:
        return error
    return jsonify(sala_convencional.configuracion(tambo))


@app.post("/api/sala/config")
@auth.requiere_rol("admin")
def api_sala_guardar_config():
    tambo = _tambo_del_request()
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
    with _cache_lock:
        for k in [k for k in _cache if k.startswith(f"{tambo}:sala_")]:
            _cache.pop(k, None)
    return jsonify(cfg)


@app.get("/api/sala")
def api_sala():
    """Vacas de la sala convencional (espina de pescado). modo=vivo → última
    visita por (lado, puesto) dentro de la ventana configurada; si no, la
    sesión completa (último ordeño). Ver `sala_convencional.py`."""
    tambo = _tambo_del_request()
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
    key = _clave(tambo, consulta_id)

    if vivo:
        data, fresh = _cache_get(key, allow_stale=True, ttl=_VIVO_TTL_S)
        if data is None:
            _refresh_sala_async(tambo, consulta_id, vivo=True)
            return _esperando(key, "Cargando la sala en vivo…")
        if not fresh:
            _refresh_sala_async(tambo, consulta_id, vivo=True)
    else:
        # `fresh` SÍ se revisa acá (antes no): sin esto, un error puntual (p.ej.
        # una contraseña mal cargada en "⚙ Configuración") quedaba SERVIDO PARA
        # SIEMPRE una vez cacheado — nada volvía a intentar la consulta hasta
        # reiniciar el proceso, aunque el problema ya estuviera resuelto.
        data, fresh = _cache_get(key, allow_stale=True)
        if data is None:
            _refresh_sala_async(tambo, consulta_id, vivo=False)
            return _esperando(key, "Cargando datos de la sala…")
        if not fresh:
            _refresh_sala_async(tambo, consulta_id, vivo=False)

    fallo = _fallo_de(key)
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
    inc_data, inc_fresca = _cache_get(_clave(tambo, "sala_inc"), allow_stale=True)
    if not inc_fresca:
        _refresh_sala_inc_async(tambo)   # vencidas o sin calcular: se muestran las últimas y se recalculan aparte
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
        ig, nombres = columns.index("grupo"), _nombres_grupos(tambo)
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
        **(_de_cuando(key, SALA_VIEJA_S) if vivo else {}),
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
    with _cache_lock:
        if clave in _refreshing:
            return
        _refreshing.add(clave)

    def worker():
        try:
            _cache_set(clave, {**traer(), "leido": time.time()})
            with _cache_lock:
                _cache.pop(f"{clave}:error", None)
        except Exception as exc:  # noqa: BLE001
            _cache_set(f"{clave}:error", {"error": str(exc)})
            _registrar(clave, exc)
        finally:
            with _cache_lock:
                _refreshing.discard(clave)

    threading.Thread(target=worker, daemon=True).start()


def _lectura_sala(tambo: str, consulta: str, ttl: float, traer) -> tuple:
    """`(lo último leído o None, por qué falló la última lectura o None)`; si venció, se vuelve a leer aparte."""
    clave = _clave(tambo, consulta)
    datos, fresca = _cache_get(clave, allow_stale=True, ttl=ttl)
    fallo, _ = _cache_get(f"{clave}:error", allow_stale=True)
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
    for leer in (_nombres_grupos, _grupos_ordene, _max_sesiones):
        try:
            leer(tambo)
        except Exception as exc:  # noqa: BLE001
            _registrar("_traer_turno_sala", exc)
            pass
    return datos


def _unidades_del_panel(tambo: str, sala: str, hasta: datetime.date, avisos: list) -> tuple:
    """`(las unidades con fallas o None, si todavía se están leyendo, problema de la configuración)`. Comparte lo leído con
    la pestaña «Unidades»: el puntaje es el mismo. Con qué criterios y de cuántos días, lo dice ⚙ Configuración › Ordeño en
    vivo (los días que se pueden elegir entran en la ventana que ya se trae)."""
    cfg, problema = unidades_config.leer(tambo, sala)
    lados, por_lado = _forma_unidades(tambo, sala)
    desde = hasta - datetime.timedelta(days=cfg["dias_vivo"] - 1)
    ventana = hasta - datetime.timedelta(days=UNIDADES_VENTANA_MIN - 1)
    clave = _clave_unidades(tambo, ventana, hasta, sala, lados, por_lado, cfg["compartidas"])
    datos, fresca = _cache_get(clave, allow_stale=True, ttl=SALA_UNIDADES_TTL_S)
    if (datos is None or not fresca) and not _en_espera(clave):
        _refrescar_unidades(tambo, clave, ventana, hasta, sala, lados, por_lado, cfg["compartidas"])
    with _cache_lock:
        fallo = _errores_unidades.get(clave)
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
        avisos.append(f"No se pudieron actualizar las unidades de ordeño: se leyeron el {_fecha_y_hora(datos['leido'])}.")
    if datos["truncado"]:
        avisos.append("La base devolvió demasiadas filas: faltan ordeños en el análisis de las unidades.")
    hasta_cual = "y" if cfg["dias_vivo"] == 2 else "al"
    resultado["texto"] = f"{sala_panel.texto_fecha(desde)} {hasta_cual} {sala_panel.texto_fecha(hasta)}"
    return resultado, False, problema


@app.get("/api/sala/panel")
def api_sala_panel():
    """El panel de la sala convencional: el turno en curso contra el comparable del día antes, las vacas sin identificar,
    las lerdas, las que tienen una marca de manejo, las unidades a mirar y el puntaje de la rutina (ver `sala_panel.py`)."""
    tambo = _tambo_del_request()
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
        avisos.append(f"No se pudo actualizar desde la base: lo que se ve se leyó el {_fecha_y_hora(turno['leido'])}.")
    if turno.get("truncated"):
        avisos.append("La base devolvió demasiadas filas: faltan ordeños del turno.")
    if fallo_marcas:
        avisos.append("No se pudieron leer las marcas de no ordeñar, leche aparte y tratamientos."
                      if marcas is None else
                      f"Las marcas de no ordeñar y leche aparte se leyeron el {_fecha_y_hora(marcas['leido'])}.")
    nombres = _nombres_grupos(tambo)
    max_sesiones = _max_sesiones(tambo)
    try:
        grupos_ordene = _grupos_ordene(tambo)
    except Exception as exc:  # noqa: BLE001
        _registrar("api_sala_panel", exc)
        grupos_ordene = []
        if marcas is not None:
            avisos.append("No se pudo saber cuáles son los rodeos de ordeñe: las marcas muestran solo las vacas que "
                          "ya pasaron.")
    else:
        sin_rodeos = _aviso_rodeos(tambo, grupos_ordene)
        if sin_rodeos:
            avisos.append(sin_rodeos + (" Las marcas muestran solo las vacas que ya pasaron." if marcas is not None else ""))
    salida = sala_panel.analizar(turno["columns"], turno["rows"], max_sesiones=max_sesiones, nombres=nombres,
                                 marcas=marcas, grupos_ordene=grupos_ordene)
    salida.update(_de_cuando(_clave(tambo, "sala_turno"), SALA_VIEJA_S))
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
            max_sesiones=max_sesiones, nombres=nombres, umbral_prep_s=_umbral_prep_guardado(tambo),
            identificacion_pct=_identificacion_pct_de(tambo, dia, dia, dia))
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


@app.get("/api/rotativa/unidades")
def api_rotativa_unidades():
    """Las unidades de ordeño a mirar de la rotativa: el puntaje de la pestaña «Unidades» con los dos últimos días, hasta el
    de la última visita (ver `sala_panel.unidades_a_mirar`)."""
    tambo = _tambo_del_request()
    error = _no_es_sala_rotativa(tambo)
    if error:
        return error
    # Hasta qué día: el de la última visita que ya tiene leída el ordeño en vivo (acá no se consulta aparte).
    visitas, al_dia = _cache_get(_clave(tambo, "ordeno_vivo"), allow_stale=True, ttl=_VIVO_TTL_S)
    if not al_dia:
        _refresh_async(tambo, "ordeno_vivo")
    if visitas is None:
        visitas, _ = _cache_get(_clave(tambo, "ordeno"), allow_stale=True)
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


# ------------------------------------------------------------------------------ «Comparar tambos» (comparar.py)
_COMPARAR_ULTIMO_TTL_S = 900
_COMPARAR_ULTIMO_ESPERA_S = 3        # lo que un pedido espera esa lectura antes de contestar que sigue
_comparar_ultimo: dict = {}          # tambo -> (último día completo o None, problema, cuándo se miró)
_comparar_ultimo_hilos: dict = {}    # tambo -> hilo que lo está leyendo
_comparar_ultimo_cerrojo = threading.Lock()


def _tambos_para_comparar() -> list:
    """Los tambos que se pueden elegir: activos, con conexión cargada, que ESTE usuario puede ver y cada base una sola vez
    (primero se filtra y después se juntan, para no perder el que el usuario sí ve). ÚNICO lugar que arma esa lista."""
    candidatos = []
    for t in tambos.lista():
        con = tambos.conexion(t["id"])
        if auth.puede_ver(t["id"]) and con.get("server") and con.get("database"):
            candidatos.append({**t, "server": con["server"], "database": con["database"],
                               "rebanos": tambos.rebanos_de(t["id"])})
    return comparar.sin_repetir(candidatos, socket.gethostname())


def _comparar_leer_ultimo_dia(tambo: str) -> None:
    """El último día completo, con la regla del Dashboard. La falla también se anota, para no reintentar en cada pedido."""
    fecha, problema = None, None
    try:
        for sql in (resumen.SQL_ULTIMO_DIA_COMPLETO, resumen.SQL_ULTIMO_DIA_COMPLETO_ATRASADO):
            filas = db.run_query(sql, tambo=tambo)["rows"]
            if filas and filas[0][0]:
                fecha = datetime.date.fromisoformat(str(filas[0][0])[:10])
                break
        if fecha is None:
            problema = "la base no tiene ningún día completo de producción."
    except Exception as exc:  # noqa: BLE001
        problema = f"no se pudo leer la base ({str(exc)[:200]})."
    _comparar_ultimo[tambo] = (fecha, problema, time.monotonic())


def _comparar_ultimos_dias(tambos_ids: list, espera_s: float) -> dict:
    """`{tambo: (último día completo, problema)}`; None en el que todavía se está leyendo. Cada uno se lee en un hilo
    aparte: con la base ocupada tarda minutos, y por el túnel un pedido que pasa los 100 s se corta. Lo leído vale 15
    minutos (una falla, 5) y, mientras se vuelve a leer, sirve lo anterior."""
    hilos = []
    for t in tambos_ids:
        guardado = _comparar_ultimo.get(t)
        plazo = comparar.ESPERA_TRAS_FALLO_S if guardado and guardado[1] else _COMPARAR_ULTIMO_TTL_S
        if guardado and time.monotonic() - guardado[2] < plazo:
            continue
        with _comparar_ultimo_cerrojo:
            hilo = _comparar_ultimo_hilos.get(t)
            if hilo is None or not hilo.is_alive():
                hilo = threading.Thread(target=_comparar_leer_ultimo_dia, args=(t,), daemon=True)
                _comparar_ultimo_hilos[t] = hilo
                hilo.start()
        hilos.append(hilo)
    limite = time.monotonic() + espera_s
    for hilo in hilos:
        hilo.join(max(0.0, limite - time.monotonic()))
    return {t: _comparar_ultimo[t][:2] if t in _comparar_ultimo else None for t in tambos_ids}


def _comparar_firma(tambo: str, fuente: str) -> str:
    """Lo del tambo que cambia el resultado de una fuente: si cambia, lo guardado con lo anterior deja de usarse."""
    if fuente == "produccion":
        return ",".join(str(r) for r in tambos.rebanos_de(tambo) or [])
    sala = tambos.tipo_sala(tambo)
    if fuente != "unidades":
        return sala
    lados, por_lado = _forma_unidades(tambo, sala)
    compartidas = unidades_config.leer(tambo, sala)[0]["compartidas"]
    return f"{sala}-{lados}x{por_lado}-{int(bool(compartidas))}"


def _comparar_leer_produccion(tambo: str, fechas: list, guardar) -> None:
    sql = comparar.sql_produccion(fechas[0], fechas[-1], rebano.por_defecto(tambo))
    data = db.run_query(sql, tambo=tambo, max_rows=(fechas[-1] - fechas[0]).days + 2)
    por_dia = comparar.datos_produccion(data["columns"], data["rows"])
    for f in fechas:
        guardar(f, por_dia.get(f.isoformat()))


def _comparar_leer_rendimiento(tambo: str, fechas: list, guardar) -> None:
    """Las mismas consultas y el mismo análisis que Rendimiento Sala, de a un mes como mucho."""
    sala = salas.de(tambo)
    for tramo in comparar.tramos(fechas, rutina.RANGO_RENDIMIENTO_MAX_DIAS):
        desde, hasta = tramo[0], tramo[-1]
        crudo = _traer_rendimiento(tambo, desde, hasta)
        visitas, ident = crudo["visitas"], crudo["ident"]
        if visitas.get("truncated"):
            raise RuntimeError("la base devolvió demasiadas filas")
        if ident is None and sala.sql_identificacion(desde.isoformat(), hasta.isoformat()):
            raise RuntimeError("no se pudo leer la identificación de los ordeños")
        sesiones = sala.analizar_rendimiento(tambo, visitas["columns"], visitas["rows"], desde.isoformat(),
                                             hasta.isoformat(), max_sesiones=_max_sesiones(tambo),
                                             nombres=_nombres_grupos(tambo), grupos_ordene=_grupos_ordene(tambo))
        identificacion = sala.armar_identificacion(ident["columns"], ident["rows"]) if ident else []
        por_dia = comparar.datos_rendimiento(sesiones, identificacion)
        for f in tramo:
            guardar(f, por_dia.get(f.isoformat()))


def _comparar_leer_ordenos(tambo: str, fechas: list, guardar) -> None:
    """Lo de cada ordeño, con todas las unidades juntas: la consulta y los valores por ordeño de «Unidades», día por día."""
    sala = tambos.tipo_sala(tambo)
    for dia in fechas:
        time.sleep(UNIDADES_PAUSA_ENTRE_DIAS_S)
        data = _traer_unidades(tambo, dia, dia)
        if data.get("truncated"):
            raise RuntimeError("la base devolvió demasiadas filas")
        guardar(dia, comparar.datos_ordenos(unidades.totales(data["columns"], data["rows"], sala), sala))


def _comparar_leer_unidades(tambo: str, fechas: list, guardar) -> None:
    """Día por día, con los 14 días que mira «Unidades con fallas» para ese día y los criterios de fábrica (los mismos para
    todos los tambos). De cada tambo salen solo la forma de la sala y si las unidades son compartidas."""
    sala = tambos.tipo_sala(tambo)
    lados, por_lado = _forma_unidades(tambo, sala)
    compartidas = unidades_config.leer(tambo, sala)[0]["compartidas"]
    leidos: dict = {}
    for dia in fechas:
        ventana = [dia - datetime.timedelta(days=n) for n in range(UNIDADES_VENTANA_MIN - 1, -1, -1)]
        for anterior in [d for d in leidos if d < ventana[0]]:
            del leidos[anterior]
        columnas, filas = [], []
        for n, d in enumerate(ventana):
            if d not in leidos:
                time.sleep(UNIDADES_PAUSA_ENTRE_DIAS_S)
                data = _traer_unidades(tambo, d, d)
                if data.get("truncated"):
                    raise RuntimeError("la base devolvió demasiadas filas")
                leidos[d] = data
            columnas = leidos[d]["columns"]
            posicion = columnas.index("dia")
            for fila in leidos[d]["rows"]:
                fila[posicion] = n
            filas.extend(leidos[d]["rows"])
        agregado = unidades.agregar(columnas, filas, sala, len(ventana), lados, por_lado, compartidas,
                                    PUESTOS_ROTATIVA if sala == "rotativa" else 0)
        if agregado.get("problema_sala"):
            raise RuntimeError(agregado["problema_sala"])
        analisis = unidades.analizar(agregado, ventana[0], dia - datetime.timedelta(days=unidades.DIAS_VIVO - 1), dia, {})
        guardar(dia, comparar.datos_unidades(analisis, sala_panel.unidades_a_mirar(analisis, {})))


def _comparar_leer_rcs(tambo: str, fechas: list, guardar) -> None:
    sql = salud.sql_rcs_historico(salas.de(tambo).sql_grupos())
    data = db.run_query(sql, tambo=tambo, max_rows=100_000)
    if data.get("truncated"):
        raise RuntimeError("la base devolvió demasiadas filas")
    guardar(comparar.TODO, comparar.datos_rcs(data["columns"], data["rows"]))


_comparar_calculo = comparar.Calculo({"produccion": _comparar_leer_produccion,
                                      "rendimiento": _comparar_leer_rendimiento,
                                      "ordenos": _comparar_leer_ordenos,
                                      "unidades": _comparar_leer_unidades,
                                      "rcs": _comparar_leer_rcs})


def _comparar_pedido():
    """`(tambos disponibles, comparación limpia, None)` o `(None, None, respuesta de error)` del cuerpo JSON."""
    cuerpo = request.get_json(silent=True) if request.is_json else None
    if not isinstance(cuerpo, dict):
        return None, None, (jsonify({"error": "El pedido no es válido."}), 400)
    disponibles = {t["id"]: t for t in _tambos_para_comparar()}
    try:
        return disponibles, comparar.limpiar_config(cuerpo.get("config"), disponibles), None
    except comparar.ErrorDeComparacion as exc:
        return None, None, (jsonify({"error": str(exc)}), 400)


def _comparar_periodo(pedido: dict, nombres: dict, espera_s: float | None = None) -> tuple | None:
    """`(desde, hasta, tambo que frena, {tambo: último día completo}, avisos)`; None si de alguno todavía no se sabe."""
    leidos = _comparar_ultimos_dias(pedido["tambos"], _COMPARAR_ULTIMO_ESPERA_S if espera_s is None else espera_s)
    if None in leidos.values():
        return None
    hasta_de, avisos = {}, []
    for t, (fecha, problema) in leidos.items():
        hasta_de[t] = fecha
        if problema:
            avisos.append(f"{nombres[t]}: {problema}")
    desde, hasta, frena = comparar.resolver_periodo(pedido["periodo"], hasta_de, datetime.date.today())
    return desde, hasta, frena, hasta_de, avisos


@app.get("/comparar/")
@auth.requiere_rol("admin")
def comparar_pagina():
    """La pantalla de «Comparar tambos»: plantilla propia, que el menú principal muestra dentro de un marco."""
    return render_template("comparar.html", embebido=request.args.get("embebido") == "1", v=_version_estaticos())


@app.get("/api/comparar/opciones")
@auth.requiere_rol("admin")
def api_comparar_opciones():
    disponibles = _tambos_para_comparar()
    ids = {t["id"] for t in disponibles}
    return jsonify({"tambos": [{"id": t["id"], "nombre": t["nombre"], "sala": t["sala"],
                                # de entrada se marcan todos menos las copias locales de otro que ya está en la lista
                                "marcado": not (t["id"].endswith("_local") and t["id"][:-len("_local")] in ids)}
                               for t in disponibles],
                    "indicadores": comparar.catalogo(), "dias_por_defecto": comparar.DIAS_POR_DEFECTO,
                    "dias_maximos": comparar.DIAS_MAXIMOS})


@app.post("/api/comparar/datos")
@auth.requiere_rol("admin")
def api_comparar_datos():
    """La comparación armada. Lo que no está guardado se manda a leer aparte: mientras no haya nada para mostrar se
    contesta 202; después, lo que ya está y en `calculando` lo que falta."""
    disponibles, pedido, error = _comparar_pedido()
    if error:
        return error
    nombres = {i: t["nombre"] for i, t in disponibles.items()}
    periodo = _comparar_periodo(pedido, nombres)
    if periodo is None:                # la base de algún tambo está ocupada: se vuelve a preguntar
        return jsonify({"calculando": True, "faltan": 1, "total": 1, "avisos": []}), 202
    desde, hasta, frena, hasta_de, avisos = periodo
    todos_los_dias = [desde + datetime.timedelta(days=n) for n in range((hasta - desde).days + 1)]
    faltan, total, lecturas, incompletas = 0, 0, [], set()
    for fuente in comparar.fuentes_de(pedido["indicadores"]):   # fuente por fuente: así las rápidas de todos salen antes
        for t in pedido["tambos"]:
            fin = hasta_de[t]
            dias = [d for d in todos_los_dias if fin is None or d <= fin]
            clave = comparar.clave_fuente(fuente, _comparar_firma(t, fuente))
            fechas = [comparar.TODO] if fuente == "rcs" else dias
            lecturas.append((t, fuente, clave, fechas))
            if fin is None:          # no se pudo leer la base: se muestra lo que ya había guardado
                continue
            por_leer = comparar.pendientes(fechas, comparar.leer_guardados(t, clave, fechas), fin,
                                           comparar.FUENTES[fuente]["rehacer"])
            quedan = _comparar_calculo.pedir(t, fuente, clave, por_leer, fin)
            faltan += quedan
            total += len(fechas)
            if quedan:
                incompletas.add(fuente)
            falla = _comparar_calculo.falla(t, fuente, clave)
            if falla:
                avisos.append(f"{nombres[t]}: no se pudo leer {comparar.FUENTES[fuente]['nombre']} ({falla}).")
    listos = comparar.listos(pedido["indicadores"], incompletas)
    if faltan and not listos:
        return jsonify({"calculando": True, "faltan": faltan, "total": total, "avisos": avisos}), 202

    datos: dict = {}
    for t, fuente, clave, fechas in lecturas:
        if fuente in incompletas:
            continue
        guardados = comparar.leer_guardados(t, clave, fechas)
        if fuente == "rcs":
            datos.setdefault(t, {})[fuente] = (guardados.get(comparar.TODO) or (None,))[0] or {}
        else:
            datos.setdefault(t, {})[fuente] = {f: v[0] for f, v in guardados.items() if v[0] is not None}
    res = comparar.armar({**pedido, "indicadores": listos}, desde, hasta, nombres, datos,
                         salas={t: tambos.tipo_sala(t) for t in pedido["tambos"]})
    if faltan:
        res["calculando"] = {"faltan": faltan, "total": total,
                             "indicadores": [{"clave": c, "nombre": comparar.POR_CLAVE[c]["nombre"]}
                                             for c in pedido["indicadores"] if c not in listos]}
    res["texto"] = f"Del {sala_panel.texto_fecha(desde)} al {sala_panel.texto_fecha(hasta)}"
    if frena:
        res["texto"] += f" (hasta donde llegan los datos de {nombres[frena]})"
    res["tambos"] = [{"id": t, "nombre": nombres[t], "hasta": sala_panel.texto_fecha(hasta_de[t])}
                     for t in pedido["tambos"]]
    res["avisos"] = avisos
    return jsonify(res)


@app.post("/api/comparar/recalcular")
@auth.requiere_rol("admin")
def api_comparar_recalcular():
    """Tira lo guardado del período pedido para volver a leerlo de DelPro (por si se cargaron datos atrasados)."""
    disponibles, pedido, error = _comparar_pedido()
    if error:
        return error
    for t in pedido["tambos"]:
        _comparar_ultimo.pop(t, None)
    periodo = _comparar_periodo(pedido, {i: t["nombre"] for i, t in disponibles.items()}, espera_s=60)
    if periodo is None:
        return jsonify({"error": "La base está ocupada con otras consultas. Probá de nuevo en un minuto."}), 503
    desde, hasta = periodo[:2]
    comparar.olvidar(pedido["tambos"], desde, hasta)
    _comparar_calculo.reintentar(pedido["tambos"])
    return jsonify({"ok": True})


@app.get("/api/comparar/guardadas")
@auth.requiere_rol("admin")
def api_comparar_guardadas():
    return jsonify({"guardadas": comparar.listar_guardadas(puede=auth.puede_ver)})


@app.post("/api/comparar/guardadas")
@auth.requiere_rol("admin")
def api_comparar_guardar():
    _, pedido, error = _comparar_pedido()
    if error:
        return error
    try:
        hecha = comparar.guardar_comparacion(request.get_json().get("nombre"), pedido, auth.usuario_actual(),
                                             puede=auth.puede_ver)
    except comparar.ErrorDeComparacion as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(hecha)


@app.post("/api/comparar/guardadas/borrar")
@auth.requiere_rol("admin")
def api_comparar_borrar():
    cuerpo = request.get_json(silent=True) if request.is_json else None
    if not isinstance(cuerpo, dict) or not comparar.archivar_comparacion(cuerpo.get("id"), puede=auth.puede_ver):
        return jsonify({"error": "Esa comparación ya no está."}), 404
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5310, debug=False)
