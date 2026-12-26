# -*- coding: utf-8 -*-
"""LactIA — rutas de «ia». Lo compartido está en `app` y se usa como `nucleo.…`."""
import csv
import datetime
import io
import sqlite3
import time
import zlib

from flask import Response, jsonify, request, send_file
import auth
import ia_analiticas
import ia_bcs
import ia_decision
import ia_equipo
import ia_eventos
import ia_identificacion
import ia_peso
import podal
import tambos

import app as nucleo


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
    clave_intentos = ("ia", nucleo._ip_para_el_bloqueo(), zlib.crc32(tambo.encode("utf-8")) % 64)
    if auth.login_bloqueado(clave_intentos):
        return jsonify({"error": "Demasiados intentos con una clave incorrecta. Esperá unos minutos."}), 429
    candidato = request.headers.get("X-Token", "").strip()
    if not (tambos.activo(tambo) and ia_analiticas.clave_valida(tambo, candidato)):
        auth.registrar_intento_fallido(clave_intentos)
        cuerpo, codigo = nucleo._INGRESO_NO_AUTORIZADO
        return jsonify(cuerpo), codigo
    auth.limpiar_intentos(clave_intentos)
    return None


def _ia_anotar(tambo: str, texto: str | None = None) -> None:
    """Anota que el equipo habló (y lo que salió mal) para la pantalla. Con la base ocupada no se anota: el equipo reintenta."""
    try:
        ia_eventos.anotar_contacto(tambo, error=texto)
    except sqlite3.OperationalError:
        pass


@nucleo.app.post("/api/ia/ingreso/<tambo>")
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


@nucleo.app.get("/api/ia/ingreso/<tambo>/config")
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


@nucleo.app.get("/api/ia/config")
@auth.requiere_rol("admin")
def api_ia_config():
    return jsonify(_ia_para_pantalla(nucleo._tambo_del_request()))


@nucleo.app.post("/api/ia/config")
@auth.requiere_rol("admin")
def api_ia_config_guardar():
    """Enciende o apaga análisis y guarda sus parámetros: `{"cambios": {"renguera": {"habilitada": true, "parametros": {…}}}}`."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "Se espera un cuerpo JSON."}), 400
    tambo = nucleo._tambo_del_request()
    try:
        ia_analiticas.guardar(tambo, cuerpo.get("cambios"))
    except ia_analiticas.ArchivoDanado as exc:
        return jsonify({"error": str(exc)}), 409
    except ia_analiticas.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(_ia_para_pantalla(tambo))


@nucleo.app.post("/api/ia/clave")
@auth.requiere_rol("admin")
def api_ia_clave_nueva():
    """Genera la clave del equipo de visión de este tambo (la anterior deja de servir). Sale UNA vez, en esta respuesta."""
    tambo = nucleo._tambo_del_request()
    try:
        clave = ia_analiticas.clave_nueva(tambo)
    except ia_analiticas.ArchivoDanado as exc:
        return jsonify({"error": str(exc)}), 409
    respuesta = jsonify({"clave": clave, **_ia_para_pantalla(tambo)})
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@nucleo.app.get("/api/ia/renguera")
@auth.requiere_rol("admin")
def api_ia_renguera():
    """Las pasadas de renguera de los últimos días y las vacas para revisar (ver `ia_eventos.renguera`)."""
    tambo = nucleo._tambo_del_request()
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
    tambo = nucleo._tambo_del_request()
    dias = request.args.get("dias", default=7, type=int)
    limite = min(request.args.get("limite", default=100, type=int), limite_maximo)
    vaca = request.args.get("vaca", default=None, type=int)
    if vaca is not None and not 0 <= vaca <= 999_999_999:
        return None, (jsonify({"error": "El número de vaca no es válido."}), 400)
    try:
        return ia_eventos.lecturas_renguera(tambo, dias=dias, limite=limite, vaca=vaca), None
    except sqlite3.OperationalError:
        return None, (jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503)


@nucleo.app.get("/api/ia/renguera/lecturas")
@auth.requiere_rol("admin")
def api_ia_renguera_lecturas():
    """Cada pasada de renguera (vaca, puntaje, confianza, cámara, modelo, cómo se identificó) y las cuentas de la ventana pedida."""
    datos, error = _ia_lecturas_renguera(ia_eventos.LECTURAS_LIMITE_MAX)
    if error:
        return error
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@nucleo.app.get("/api/ia/renguera/lecturas.csv")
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
                     download_name=f"renguera_{nucleo._tambo_del_request()}_{datetime.date.today().isoformat()}.csv", mimetype="text/csv")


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


@nucleo.app.get("/api/ia/score_corporal/resumen")
@auth.requiere_rol("admin")
def api_ia_score_corporal_resumen():
    """Las fotos que sacó la Jetson en los últimos días y cuántas sirven para enseñarle al modelo (ver `ia_bcs`). Se mira aunque el análisis
    esté apagado: lo ya guardado no se pierde al apagarlo."""
    dias, tolerancia, error = _ia_bcs_parametros()
    if error:
        return error
    try:
        datos = ia_bcs.resumen(nucleo._tambo_del_request(), dias, tolerancia)
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@nucleo.app.get("/api/ia/score_corporal/planilla.csv")
@auth.requiere_rol("admin")
def api_ia_score_corporal_planilla():
    """Una fila por foto con la vaca y el puntaje de DelPro más cercano: la planilla para entrenar (separada por «;», con coma decimal)."""
    dias, tolerancia, error = _ia_bcs_parametros()
    if error:
        return error
    try:
        columnas, filas, problema = ia_bcs.planilla(nucleo._tambo_del_request(), dias, tolerancia)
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
                          download_name=f"score_corporal_{nucleo._tambo_del_request()}_{datetime.date.today().isoformat()}.csv", mimetype="text/csv")
    if problema:
        respuesta.headers["X-Aviso"] = "sin-puntajes-de-delpro"
    return respuesta


@nucleo.app.get("/api/ia/peso/resumen")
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
        datos = ia_peso.resumen(nucleo._tambo_del_request(), dias, modo, tolerancia)
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@nucleo.app.get("/api/ia/peso/decision")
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
        datos = ia_decision.resumen(nucleo._tambo_del_request(), dias, perdida, lote)
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@nucleo.app.post("/api/ia/peso/pesajes")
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
        resultado = ia_peso.cargar_pesajes(nucleo._tambo_del_request(), filas)
    except ia_peso.PesajeInvalido as exc:
        return jsonify({"error": str(exc)}), 400
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503
    return jsonify(resultado)


def _ia_evolucion_renguera():
    """La evolución de la renguera por día, semana o mes: `(datos, None)` o `(None, respuesta de error)`. Parámetros: `agrupar`
    (dia, semana, mes) y el rango, o `desde` y `hasta` (AAAA-MM-DD, los dos incluidos) o `dias` (por defecto 30, hasta hoy)."""
    tambo = nucleo._tambo_del_request()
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


@nucleo.app.get("/api/ia/renguera/evolucion")
@auth.requiere_rol("admin")
def api_ia_renguera_evolucion():
    """Pasadas y vacas por clase de renguera (puntaje 1 a 5) en cada día, semana o mes: para el gráfico de evolución."""
    datos, error = _ia_evolucion_renguera()
    if error:
        return error
    respuesta = jsonify(datos)
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@nucleo.app.get("/api/ia/renguera/evolucion.csv")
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
                     download_name=f"renguera_evolucion_{nucleo._tambo_del_request()}_{datetime.date.today().isoformat()}.csv", mimetype="text/csv")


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


@nucleo.app.get("/api/ia/equipo")
@auth.requiere_rol("admin")
def api_ia_equipo():
    return _ia_equipo_json(_ia_equipo_para_pantalla(nucleo._tambo_del_request()))


@nucleo.app.post("/api/ia/equipo")
@auth.requiere_rol("admin")
def api_ia_equipo_guardar():
    """Guarda lo de la Jetson: `{"cambios": {"host": "…", "puerto": 8780, "camaras": [...], "procesos": {...}}}`. No lleva
    contraseñas (la de cada cámara va por `…/camaras/<id>/clave`). No le manda nada a la Jetson: para eso, «aplicar»."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return _ia_equipo_json({"error": "Se espera un cuerpo JSON."}, 400)
    tambo = nucleo._tambo_del_request()
    try:
        ia_analiticas.guardar_jetson(tambo, cuerpo.get("cambios"))
    except ia_analiticas.ArchivoDanado as exc:
        return _ia_equipo_json({"error": str(exc)}, 409)
    except ia_analiticas.ConfigError as exc:
        return _ia_equipo_json({"error": str(exc)}, 400)
    return _ia_equipo_json(_ia_equipo_para_pantalla(tambo))


@nucleo.app.post("/api/ia/equipo/probar")
@auth.requiere_rol("admin")
def api_ia_equipo_probar():
    """Le pregunta a la Jetson cómo está (`GET /api/v1/estado`). Que no conteste NO es un error de este pedido: es el resultado
    (`conectado: false` con el motivo). Sin dirección guardada o sin clave contesta 400."""
    tambo = nucleo._tambo_del_request()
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


@nucleo.app.post("/api/ia/equipo/aplicar")
@auth.requiere_rol("admin")
def api_ia_equipo_aplicar():
    """Le manda a la Jetson las cámaras y lo que mira cada análisis (`PUT /api/v1/config`), tal como están guardados."""
    tambo = nucleo._tambo_del_request()
    jetson, llave, rechazo = _ia_equipo_listo(tambo)
    if rechazo:
        return rechazo
    r, error = _ia_equipo_llamar(tambo, "PUT", "/api/v1/config", ia_equipo.documento(jetson))
    if error:
        return error
    if r.codigo != 200 or not (r.datos and r.datos.get("ok") is True):
        return _ia_equipo_json({"error": "La Jetson no aplicó la configuración: " + ia_equipo.explicar_error(r)}, 502)
    return _ia_equipo_json({"ok": True, "version": jetson["version"]})


@nucleo.app.post("/api/ia/equipo/camaras/<id_camara>/probar")
@auth.requiere_rol("admin")
def api_ia_equipo_camara_probar(id_camara):
    """La Jetson se conecta a esa cámara con lo que tiene cargado y dice si anda (`ok`, cuánto tardó, el tamaño de la imagen o por qué
    no). Tiene que estar aplicada la configuración: la Jetson prueba con lo suyo."""
    tambo = nucleo._tambo_del_request()
    id_camara, rechazo = _ia_camara_o_404(tambo, id_camara)
    if rechazo:
        return rechazo
    r, error = _ia_equipo_llamar(tambo, "POST", f"/api/v1/camaras/{id_camara}/probar", {}, timeout=_IA_EQUIPO_TIMEOUT_CAMARA_S)
    if error:
        return error
    if r.codigo != 200 or r.datos is None:
        return _ia_equipo_json({"error": "No se pudo probar la cámara: " + ia_equipo.explicar_error(r)}, 502)
    return _ia_equipo_json(ia_equipo.limpiar_prueba_de_camara(r.datos))


@nucleo.app.get("/api/ia/equipo/camaras/<id_camara>/foto")
@auth.requiere_rol("admin")
def api_ia_equipo_camara_foto(id_camara):
    """Un cuadro de esa cámara, tal como lo ve la Jetson. Es un JPEG de verdad o un error: nada más pasa al navegador. No se guarda."""
    tambo = nucleo._tambo_del_request()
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


@nucleo.app.post("/api/ia/equipo/camaras/<id_camara>/clave")
@auth.requiere_rol("admin")
def api_ia_equipo_camara_clave(id_camara):
    """Le manda a la Jetson la contraseña de esa cámara (`{"clave": "…"}`). **LactIA no la guarda, no la registra y no la devuelve**:
    queda solo en la Jetson."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return _ia_equipo_json({"error": "Se espera un cuerpo JSON."}, 400)
    tambo = nucleo._tambo_del_request()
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
@nucleo.app.post("/api/ia/identificacion")
@auth.requiere_rol("admin")
def api_ia_identificacion():
    """Le pone el número de la vaca a las pasadas sin identificar de los últimos días: `{"analitica": "renguera", "dias": 7, "rehacer": false,
    "simular": false}` (todo es opcional). Con `simular` hace todo menos guardar; con `rehacer` vuelve a calcular también lo que DelPro ya había
    puesto (sirve si se cambió la diferencia de hora o las puertas). Lee la base de DelPro: por cada día pedido pueden ser unos segundos."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return _ia_equipo_json({"error": "Se espera un cuerpo JSON."}, 400)
    tambo = nucleo._tambo_del_request()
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


# --- Problemas podales (renguera por cámaras) -------------------------------
# Heurístico v1, sin calibrar con video real de este tambo (no hay cámaras
# instaladas todavía) -- ver la nota completa en podal_vision.py. Las cámaras
# solo se activan si el tambo tiene configuración en config_podal.py.

@nucleo.app.get("/api/podal/estado")
@auth.requiere_rol("admin")
def api_podal_estado():
    tambo = nucleo._tambo_del_request()
    return jsonify(podal.estado(tambo))


@nucleo.app.post("/api/podal/iniciar")
@auth.requiere_rol("admin")
def api_podal_iniciar():
    return jsonify(podal.iniciar(nucleo._tambo_del_request()))


@nucleo.app.post("/api/podal/detener")
@auth.requiere_rol("admin")
def api_podal_detener():
    return jsonify(podal.detener(nucleo._tambo_del_request()))


@nucleo.app.get("/api/podal/vacas")
@auth.requiere_rol("admin")
def api_podal_vacas():
    """Vacas con alerta de renguera: promedio reciente de score vs. su propio
    historial previo (ver podal.calcular_alertas)."""
    tambo = nucleo._tambo_del_request()
    return jsonify({"vacas": podal.calcular_alertas(tambo), "estimacion_propia": True})


@nucleo.app.get("/api/podal/historial/<int:rp>")
@auth.requiere_rol("admin")
def api_podal_historial(rp: int):
    """Serie temporal de scores de una vaca puntual, para el gráfico de
    tendencia."""
    tambo = nucleo._tambo_del_request()
    dias = request.args.get("dias", type=int) or podal.DIAS_REFERENCIA_DEFECTO
    return jsonify({"rp": rp, "lecturas": podal.historial(tambo, rp=rp, dias=dias)})


@nucleo.app.get("/api/podal/recientes")
@auth.requiere_rol("admin")
def api_podal_recientes():
    """Últimas pasadas registradas (identificadas o no), para el panel de
    actividad en tiempo real."""
    tambo = nucleo._tambo_del_request()
    limite = min(request.args.get("limite", type=int) or 20, 100)
    return jsonify({"lecturas": podal.recientes(tambo, limite=limite)})


@nucleo.app.get("/api/podal/snapshot/<camara>")
@auth.requiere_rol("admin")
def api_podal_snapshot(camara: str):
    """Último cuadro (JPEG) de la cámara "marcha" o "posicion", para mostrar
    la vista en vivo en la interfaz."""
    if camara not in ("marcha", "posicion"):
        return jsonify({"error": "Cámara inválida."}), 400
    tambo = nucleo._tambo_del_request()
    data = podal.frame_jpeg(tambo, camara)
    if data is None:
        return jsonify({"error": "Sin imagen todavía."}), 404
    return Response(data, mimetype="image/jpeg")
