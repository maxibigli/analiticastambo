# -*- coding: utf-8 -*-
"""LactIA — rutas de «iot». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import hmac
import os
import sqlite3
import time
import zlib

from flask import Response, jsonify, request, send_file, session
import auth
import iot_analogicas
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
import pantalla_firmware
import tambos
import ups_registro
import vigilante_estado
import vigilat_estado
import vigilat_motor
import voz_comandos
import voz_sintesis
import voz_stt

import app as nucleo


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


@nucleo.app.post("/api/ups/ingesta")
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


@nucleo.app.get("/api/ups/estado")
@auth.requiere_rol("admin")
def api_ups_estado():
    """Lo último que se sabe de la UPS y si sigue siendo actual (`sin_datos` = el agente dejó de reportar)."""
    return jsonify(ups_registro.estado(nucleo._tambo_del_request()))


@nucleo.app.get("/api/ups/historico")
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
    return jsonify({"lecturas": ups_registro.historico(nucleo._tambo_del_request(), desde.strftime(f), hasta.strftime(f))})


@nucleo.app.get("/api/ups/cortes")
@auth.requiere_rol("admin")
def api_ups_cortes():
    return jsonify({"cortes": ups_registro.cortes(nucleo._tambo_del_request())})


# --- Monitoreo IoT en tiempo real (gateway M300: lavado/barrido + sensores) -
@nucleo.app.get("/api/iot/estado")
@auth.requiere_rol("admin")
def api_iot_estado():
    """Estado de 4 fases de la rotativa (ORDEÑO/LAVANDO/BARRIDO/APAGADO) +
    últimas lecturas de los sensores de temperatura/humedad planeados
    (aparecen como "sin instalar" hasta que haya datos reales)."""
    tambo = nucleo._tambo_del_request()
    return jsonify({
        "sistema": iot_monitoreo.estado_sistema(tambo),
        "sensores": iot_monitoreo.lecturas_actuales(),
    })


@nucleo.app.get("/api/iot/pantalla")
def api_iot_pantalla():
    """Estado del gateway IoT para una pantalla externa (ESP32), SIN login --
    un microcontrolador no puede iniciar sesión como un navegador. Público a
    propósito, mismo criterio que /webhook/whatsapp: se expone lo mínimo y
    nada sensible (ni animales, ni plata) -- el mismo estado de la rotativa
    y los mismos sensores que ya muestra el panel de Monitoreo IoT, en un
    JSON chico y plano, fácil de parsear con la poca memoria de un
    microcontrolador."""
    tambo = nucleo._tambo_del_request()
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


@nucleo.app.get("/api/iot/pantalla/historico")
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


@nucleo.app.get("/api/iot/pantalla/io")
def api_iot_pantalla_io():
    """Estado de las primeras 8 entradas + 8 salidas del M300 (la pantalla ESP32 no tiene lugar para más) para la pestaña
    Actuadores -- mismo criterio público que /api/iot/pantalla (de solo lectura, sin nada sensible)."""
    return jsonify(iot_monitoreo.panel_io(maximo=iot_monitoreo.MAXIMO_PANTALLA_ESP32))


@nucleo.app.get("/api/iot/pantalla/tarjetas")
def api_iot_pantalla_tarjetas():
    """Lo que dibuja la pantalla ESP32: las mismas tarjetas de «Monitoreo IoT» (ver `iot_pantalla`) y las salidas configuradas.
    Mismo criterio público que /api/iot/pantalla: de solo lectura y sin nada sensible."""
    sistema = iot_monitoreo.estado_sistema(nucleo._tambo_del_request())
    return jsonify({"estado": sistema["estado"], "desde": iot_pantalla.fecha_hora(sistema["desde"]), **iot_pantalla.tarjetas()})


@nucleo.app.post("/api/iot/pantalla/actuador")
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
    if nucleo._pedido_via_tunel():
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


@nucleo.app.get("/api/iot/pantalla/lavado")
def api_iot_pantalla_lavado():
    """Historial de ciclos de lavado/barrido de la rotativa (contactos DI,
    ver ciclos_lavado) MÁS el estado del programa automático en curso (ver
    lavado_programa.estado) -- todo para la pestaña Lavado Automático de la
    pantalla ESP32. Mismo criterio público que el resto de /api/iot/pantalla*
    para la parte de lectura."""
    return jsonify({"ciclos": iot_monitoreo.ciclos_lavado(), "programa": lavado_programa.estado()})


@nucleo.app.post("/api/iot/pantalla/lavado/iniciar")
def api_iot_pantalla_lavado_iniciar():
    """Arranca el programa de lavado automático (ver lavado_programa.py) --
    ACTIVA relés reales, mismo criterio de seguridad que /actuador: se
    bloquea todo pedido que llegue por el túnel de Cloudflare."""
    if nucleo._pedido_via_tunel():
        return jsonify({"error": "No se puede iniciar un lavado desde fuera de la red del tambo"}), 403
    if not lavado_programa.solicitar_inicio():
        return jsonify({"error": "No hay etapas configuradas, o ya hay un lavado en curso."}), 400
    return jsonify({"ok": True}), 202


@nucleo.app.post("/api/iot/pantalla/lavado/cancelar")
def api_iot_pantalla_lavado_cancelar():
    """Corta el programa de lavado automático en curso (apaga los relés de
    la etapa activa). Mismo criterio de seguridad que /actuador e /iniciar."""
    if nucleo._pedido_via_tunel():
        return jsonify({"error": "No se puede cancelar un lavado desde fuera de la red del tambo"}), 403
    lavado_programa.solicitar_cancelacion()
    return jsonify({"ok": True}), 202


@nucleo.app.get("/api/iot/pantalla/vigilat")
def api_iot_pantalla_vigilat():
    """La luz de Vigilat y los avisos que esperan confirmación, para la pantalla táctil. A diferencia del resto de la
    lectura de la pantalla, los textos de los avisos pueden nombrar vacas: **solo desde la red del tambo**."""
    if nucleo._pedido_via_tunel():
        return jsonify({"error": "Los avisos solo se ven desde la red del tambo"}), 403
    return jsonify(iot_pantalla.vigilat(nucleo._vigilat_situacion()))


@nucleo.app.post("/api/iot/pantalla/vigilat/confirmar")
def api_iot_pantalla_vigilat_confirmar():
    """«Confirmo que lo vi», tocado en la pantalla táctil. Mismo criterio que los actuadores: solo desde la red del
    tambo. Queda anotado como confirmado desde la pantalla (la pantalla no sabe quién la tocó)."""
    if nucleo._pedido_via_tunel():
        return jsonify({"error": "No se puede confirmar desde fuera de la red del tambo"}), 403
    numero = (request.get_json(silent=True) or {}).get("id")
    if isinstance(numero, bool) or not isinstance(numero, int) or not 0 < numero < 2 ** 53:
        return jsonify({"error": "Falta el número del aviso"}), 400
    if not os.path.exists(vigilante_estado.RUTA_DB):
        return jsonify({"error": "Ese aviso no existe"}), 404
    if not vigilat_motor.confirmar(vigilat_estado.Estado(), numero, "Pantalla del tambo", "pantalla táctil"):
        return jsonify({"error": "Ese aviso ya no espera confirmación"}), 409
    return jsonify({"ok": True})


@nucleo.app.get("/api/iot/pantalla/firmware")
def api_iot_pantalla_firmware():
    """La pantalla táctil pregunta si hay un programa nuevo y de paso cuenta cuál tiene (ver `pantalla_firmware`).
    **Solo desde la red del tambo**: lo que se ofrece lleva adentro la clave del WiFi."""
    if nucleo._pedido_via_tunel():
        return jsonify({"error": "La pantalla se actualiza solo desde la red del tambo"}), 403
    try:
        pantalla_firmware.anotar_consulta(request.remote_addr, request.args)
    except OSError:
        nucleo.app.logger.exception("No se pudo anotar la consulta de la pantalla")
    return jsonify(pantalla_firmware.oferta())


@nucleo.app.get("/api/iot/pantalla/firmware/archivo")
def api_iot_pantalla_firmware_archivo():
    """El programa publicado, para que la pantalla lo baje. Mismo criterio: solo desde la red del tambo."""
    if nucleo._pedido_via_tunel():
        return jsonify({"error": "La pantalla se actualiza solo desde la red del tambo"}), 403
    ruta = pantalla_firmware.archivo_publicado(request.args.get("publicacion", ""))
    if not ruta:
        return jsonify({"error": "Esa publicación ya no está"}), 404
    return send_file(ruta, mimetype="application/octet-stream", conditional=False)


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


@nucleo.app.post("/api/iot/pantalla/voz")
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
    via_tunel = nucleo._pedido_via_tunel()
    if via_tunel and "usuario" not in session:
        return jsonify({"error": "Iniciá sesión para usar comandos de voz"}), 401
    if via_tunel and session.get("rol") in nucleo._NIVELES_RESTRINGIDOS:
        return jsonify({"error": nucleo._NIVELES_RESTRINGIDOS[session["rol"]][2]}), 403
    if via_tunel and not nucleo._ve_la_instalacion():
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
        nucleo.app.logger.exception("voz_stt.transcribir() falló (audio inválido o corrupto)")
        interpretado = {"tipo": "desconocido"}
    else:
        interpretado = voz_comandos.interpretar(texto)
        # QUÉ se escuchó, no solo qué se decidió: sin esto, un "No entendí"
        # es un callejón sin salida -- no distingue "el audio llegó cortado"
        # de "se transcribió bien pero la frase no está en el vocabulario",
        # que se arreglan de formas totalmente distintas.
        nucleo.app.logger.warning("voz: %d bytes -> transcripto %r -> %r",
                           len(audio), texto, interpretado)

    # El rechazo va ANTES de ejecutar nada: el único camino que llega a
    # _ejecutar_comando_voz es el `else`.
    if via_tunel and not voz_comandos.es_seguro_remoto(interpretado.get("tipo")):
        nucleo.app.logger.warning("voz: comando %r rechazado por venir de fuera de la red del tambo "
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
        nucleo.app.logger.exception(
            "voz_sintesis.sintetizar_wav() falló: el comando de voz YA SE EJECUTÓ "
            "(%s) y se respondió %r, pero la pantalla NO va a reproducir nada. "
            "El operario puede creer que no pasó nada mientras el pedido quedó encolado.",
            interpretado, confirmacion)
        return jsonify({"error": "No se pudo sintetizar la confirmación hablada",
                        "confirmacion": confirmacion}), 503
    return Response(wav, mimetype="audio/wav")


@nucleo.app.get("/api/iot/conexion")
@auth.requiere_rol("admin")
def api_iot_conexion_listar():
    return jsonify(iot_conexion.config())


@nucleo.app.post("/api/iot/conexion")
@auth.requiere_rol("admin")
def api_iot_conexion_guardar():
    datos = request.json or {}
    try:
        iot_conexion.guardar(datos.get("host"), datos.get("port"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True})


@nucleo.app.get("/api/iot/canales")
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


@nucleo.app.post("/api/iot/canales")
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


@nucleo.app.get("/api/iot/mapa")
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


@nucleo.app.post("/api/iot/mapa")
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


@nucleo.app.post("/api/iot/mapa/probar")
@auth.requiere_rol("admin")
def api_iot_mapa_probar():
    """Pulso de prueba de una salida del M300 (botón «Probar» de ⚙ Configuración › 🔌 Entradas/Salidas). Activa un equipo
    real, así que vale la misma regla que el botón de la pantalla ESP32: nada que llegue por el túnel de Cloudflare. Solo
    ENCOLA el pulso (lo ejecuta iot_lavado.py); el resultado se consulta con GET /api/iot/mapa/probar/<id>."""
    if nucleo._pedido_via_tunel():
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


@nucleo.app.get("/api/iot/mapa/probar/<int:pedido>")
@auth.requiere_rol("admin")
def api_iot_mapa_probar_resultado(pedido):
    """Cómo salió un pulso de prueba: `ejecutado` False hasta que iot_lavado.py lo toma (ciclo de ~3 s)."""
    resultado = iot_monitoreo.resultado_pulso(pedido)
    if resultado is None:
        return jsonify({"error": "No existe ese pedido."}), 404
    return jsonify(resultado)


@nucleo.app.delete("/api/iot/mapa/probar/<int:pedido>")
@auth.requiere_rol("admin")
def api_iot_mapa_probar_cancelar(pedido):
    """Retira un pulso de prueba que el gateway todavía no tomó (no se dispara después, cuando vuelva)."""
    return jsonify({"cancelado": iot_monitoreo.cancelar_pulso(pedido)})


@nucleo.app.get("/api/iot/analogicas")
@auth.requiere_rol("admin")
def api_iot_analogicas_listar():
    """Entradas analógicas (4-20 mA) del M300: asignación a un sensor del panel, escala y lectura en vivo, para
    ⚙ Configuración › 🔌 Entradas/Salidas. La lectura la hace iot_lavado.py; acá solo se ve lo último que dejó."""
    return jsonify(iot_monitoreo.panel_analogicas())


@nucleo.app.get("/api/iot/sensores")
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


@nucleo.app.post("/api/iot/sensores")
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


@nucleo.app.get("/api/iot/vumetros")
@auth.requiere_rol("admin")
def api_iot_vumetros_listar():
    """Estilo (digital o analógico), escala y zonas de color de cada sensor del panel IoT, para el editor de
    ⚙ Configuración › 🔌 Entradas/Salidas."""
    return jsonify({"sensores": iot_monitoreo.sensores_para_vumetros()})


@nucleo.app.post("/api/iot/vumetros")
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


@nucleo.app.get("/api/iot/historial")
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


@nucleo.app.post("/api/iot/analogicas")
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


def _autenticar_ingreso(origen_id):
    """Todo lo que un pedido de un equipo tiene que pasar ANTES de que se mire su cuerpo: el bloqueo por IP, el token (cabecera
    `X-Token`; `?token=` solo si el formato es `chirpstack`, cuyo servidor puede no dejar poner cabeceras propias) y el mismo 403
    para token malo, sin token, origen inexistente u origen Modbus. Devuelve (origen, None) o (None, respuesta_de_rechazo)."""
    origen = iot_origenes.obtener(origen_id)
    # Contador propio (una tupla: el login usa texto y no puede llenarlo) por IP y por «balde» del id: un servidor LoRaWAN que
    # atiende varios orígenes es una sola IP, y un token viejo en uno no debe frenar a los otros. El balde sale del id PEDIDO,
    # exista o no (un origen inexistente se comporta igual que uno real: si no, probando ids se vería cuáles existen) y son
    # solo 64 por IP (probar miles de ids no agranda la tabla sin límite).
    clave_intentos = ("iot", nucleo._ip_para_el_bloqueo(), zlib.crc32(origen_id.encode("utf-8")) % 64)
    if auth.login_bloqueado(clave_intentos):
        return None, (jsonify({"error": "Demasiados intentos con un token incorrecto. Esperá unos minutos."}), 429)
    candidato = request.headers.get("X-Token", "").strip()
    if not candidato and origen is not None and origen.get("formato") == "chirpstack":
        candidato = request.args.get("token", "").strip()
    if not iot_origenes.token_valido(origen_id, candidato):
        auth.registrar_intento_fallido(clave_intentos)
        cuerpo, codigo = nucleo._INGRESO_NO_AUTORIZADO
        return None, (jsonify(cuerpo), codigo)
    auth.limpiar_intentos(clave_intentos)
    return origen, None


@nucleo.app.post("/api/iot/ingreso/<origen_id>")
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


@nucleo.app.get("/api/iot/ingreso/<origen_id>/ordenes")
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


@nucleo.app.post("/api/iot/ingreso/<origen_id>/ordenes/<orden>/ok")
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


@nucleo.app.get("/api/iot/origenes")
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


@nucleo.app.post("/api/iot/origenes")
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


@nucleo.app.post("/api/iot/origenes/<origen_id>")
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


@nucleo.app.post("/api/iot/origenes/<origen_id>/token")
@auth.requiere_rol("admin")
def api_iot_origenes_token(origen_id):
    """Token nuevo: el anterior deja de servir YA (el equipo tiene que cargar el nuevo)."""
    try:
        return jsonify({"token": iot_origenes.regenerar_token(origen_id)})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@nucleo.app.post("/api/iot/origenes/<origen_id>/ordenes")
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


@nucleo.app.get("/api/iot/origenes/<origen_id>/ordenes")
@auth.requiere_rol("admin")
def api_iot_origenes_ordenes(origen_id):
    if iot_origenes.obtener(origen_id) is None:
        return jsonify({"error": "No existe ese equipo."}), 404
    try:
        return jsonify({"ordenes": iot_ordenes.listar(origen_id, limite=20)})
    except sqlite3.OperationalError:
        return jsonify({"error": "La base de datos está ocupada. Reintentá en unos segundos."}), 503


@nucleo.app.delete("/api/iot/origenes/<origen_id>/ordenes/<orden>")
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


@nucleo.app.delete("/api/iot/origenes/<origen_id>")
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
