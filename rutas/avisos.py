# -*- coding: utf-8 -*-
"""LactIA — rutas de «avisos». Lo compartido está en `app` y se usa como `nucleo.…`."""
import csv
import datetime
import io
import os
import re

from flask import jsonify, make_response, redirect, render_template, request, send_file, url_for
import auth
import config_alertas
import tambos
import telegram_bot
import veredicto_baja
import vigilante_estado
import vigilat_acciones
import vigilat_config
import vigilat_estado
import vigilat_motor

import app as nucleo


@nucleo.app.get("/api/alertas/canales")
@auth.requiere_rol("admin")
def api_alertas_canales():
    """Estado de cada canal de alerta: si tiene credenciales cargadas
    (configurado) y si está tildado por el usuario (activo)."""
    estado = config_alertas.estado()
    nombres = {"whatsapp": "WhatsApp (Twilio, de pago)", "telegram": "Telegram (gratis)",
               "correo": "Email (gratis)"}
    return jsonify({"canales": [
        {"id": cid, "nombre": nombres[cid], "configurado": mod.configurado(), "activo": estado[cid]}
        for cid, mod in nucleo._CANALES_MOD.items()
    ]})


@nucleo.app.post("/api/alertas/canales")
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


@nucleo.app.get("/api/alertas/horario")
@auth.requiere_rol("admin")
def api_alertas_horario():
    """Días de la semana y horarios en que se revisa y avisa."""
    return jsonify(config_alertas.horario())


@nucleo.app.post("/api/alertas/horario")
@auth.requiere_rol("admin")
def api_alertas_horario_set():
    body = request.json or {}
    try:
        config_alertas.set_horario(body.get("dias", []), body.get("horas", []))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    nucleo._horario_alertas_cambiado.set()
    return jsonify({"ok": True})


@nucleo.app.post("/api/alertas/probar")
@auth.requiere_rol("admin")
def api_alertas_probar():
    """Manda un mensaje de prueba por todos los canales activos y configurados,
    sin esperar al próximo ciclo de revisión."""
    try:
        nucleo._enviar_a_canales_activos("✅ Prueba de LactIA: si ves este mensaje, las alertas "
                                    "están funcionando.")
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True})


@nucleo.app.post("/api/alertas/probar_ciclo")
@auth.requiere_rol("admin")
def api_alertas_probar_ciclo():
    """Arma y manda el mensaje consolidado REAL (Tablero + alertas puntuales
    + Check-list, ver _construir_mensaje_alertas) ya mismo, sin esperar al
    próximo horario -- para poder ver cómo queda el mensaje del día antes de
    que se dispare solo."""
    tambo = nucleo._tambo_del_request()
    try:
        texto, html = nucleo._construir_mensaje_alertas(tambo)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo armar el mensaje: {exc}"}), 500
    if not texto:
        return jsonify({"error": "Hoy no hay nada para avisar (ni Tablero tildado, ni alertas "
                                  "puntuales, ni novedades del check-list)."}), 400
    try:
        nucleo._enviar_resumen_a_canales_activos(texto, html)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True})


# --- Vigilat: reglas de aviso, contactos, confirmación (ver vigilat_motor.py) ----------------------------------
def _vigilat_generales() -> list:
    """Los nombres de los canales generales que mandarían ahora (los de ⚙ Configuración › Alertas)."""
    nombres = {"whatsapp": "WhatsApp", "telegram": "Telegram", "correo": "Correo"}
    return [nombres[c] for c in nucleo._ids_de_canales_disponibles()]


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


@nucleo.app.get("/api/vigilat/config")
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
        nucleo._registrar("api_vigilat_config", exc)
        salidas = []
    return jsonify({"config": cfg, "problema": problema, "tipos": tipos,
                    "canales": vigilat_acciones.disponibles(), "generales": _vigilat_generales(), "salidas": salidas,
                    "tambo": tambos.nombre_de(tambos.DEFAULT_TAMBO), **_vigilat_estado_de_reglas(cfg)})


@nucleo.app.post("/api/vigilat/config")
@auth.requiere_rol("admin")
def api_vigilat_config_guardar():
    try:
        cfg = vigilat_config.guardar(request.get_json(silent=True))
    except vigilat_config.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    except OSError as exc:
        return jsonify({"error": f"No se pudo guardar ({type(exc).__name__})."}), 500
    return jsonify({"ok": True, "config": cfg})


@nucleo.app.post("/api/vigilat/probar")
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


@nucleo.app.post("/api/vigilat/probar_contacto")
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


@nucleo.app.get("/api/vigilat/situacion")
@auth.requiere_rol("admin", "operario")
def api_vigilat_situacion():
    """La luz de Vigilat de la barra de arriba y lo que hay para confirmar."""
    return jsonify(nucleo._vigilat_situacion())


@nucleo.app.post("/api/vigilat/probar_confirmacion")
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


@nucleo.app.post("/api/vigilat/probar_alarma")
@auth.requiere_rol("admin")
def api_vigilat_probar_alarma():
    salida = (request.get_json(silent=True) or {}).get("salida") or ""
    if salida not in [s["clave"] for s in _vigilat_salidas()]:
        return jsonify({"error": "Elegí una salida del gateway."}), 400
    bien, detalle = vigilat_acciones.sonar_alarma(salida)
    return jsonify({"ok": bien, "detalle": detalle})


@nucleo.app.post("/api/vigilat/probar_audio")
@auth.requiere_rol("admin")
def api_vigilat_probar_audio():
    bien, detalle = vigilat_acciones.hablar("Atención. Esto es una prueba del audio de la sala.")
    return jsonify({"ok": bien, "detalle": detalle})


@nucleo.app.get("/api/vigilat/telegram/chats")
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


@nucleo.app.get("/api/vigilat/avisos")
@auth.requiere_rol("admin")
def api_vigilat_avisos():
    try:
        desde, hasta = _vigilat_rango_pedido()
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    return jsonify({"desde": desde.isoformat(), "hasta": hasta.isoformat(),
                    "avisos": [_vigilat_aviso_publico(a) for a in _vigilat_historial(desde, hasta)]})


@nucleo.app.get("/api/vigilat/avisos.csv")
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


@nucleo.app.get("/api/vigilat/avisos/recientes")
@auth.requiere_rol("admin", "operario")
def api_vigilat_avisos_recientes():
    """Los avisos de ayer y hoy, y los que sigan sin confirmar: lo que se muestra en la Bitácora."""
    if nucleo._tambo_del_request() != tambos.DEFAULT_TAMBO:
        return jsonify({"avisos": []})
    hoy = datetime.date.today()
    ayer = (hoy - datetime.timedelta(days=1)).isoformat()
    avisos = [a for a in _vigilat_historial(hoy - datetime.timedelta(days=7), hoy, limite=100)
              if a["creado"][:10] >= ayer or a["estado"] in vigilat_estado.ABIERTOS]
    return jsonify({"avisos": [{k: a[k] for k in ("id", "creado", "regla_nombre", "texto", "estado",
                                                  "requiere_conf", "confirmado_por")} for a in avisos[:30]]})


@nucleo.app.post("/api/vigilat/avisos/<int:aviso_id>/confirmar")
@auth.requiere_rol("admin", "operario")
def api_vigilat_confirmar(aviso_id):
    if not os.path.exists(vigilante_estado.RUTA_DB):
        return jsonify({"error": "Ese aviso no existe."}), 404
    if not vigilat_motor.confirmar(vigilat_estado.Estado(), aviso_id, auth.usuario_actual(), "desde LactIA"):
        return jsonify({"error": "Ese aviso no está esperando confirmación."}), 409
    return jsonify({"ok": True})


VIGILAT_ENLACE_DIAS = 7
_VIGILAT_LLAVE_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")


@nucleo.app.route("/vigilat/c/<llave>", methods=["GET", "POST"])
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
