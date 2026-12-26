# -*- coding: utf-8 -*-
"""LactIA — rutas de «informes». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import io
import json
import re

from flask import jsonify, render_template, request, send_file
import agente
import auth
import config_alertas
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
import rebano
import tambos

import app as nucleo


# ---------------------------------------------------------------- informes personalizables

@nucleo.app.get("/informes/")
@auth.requiere_rol("admin")
def informes_pagina():
    """La pantalla de informes. Plantilla propia (como /checklist/); el menú principal la muestra dentro de un marco con
    `?embebido=1`, que oculta su encabezado."""
    tambo = nucleo._tambo_del_request()
    return render_template("informes.html", tambo=tambo, nombre_tambo=tambos.nombre_de(tambo), embebido=request.args.get("embebido") == "1")


def _campos_sin_su_tabla(tambo: str, entre=None) -> set:
    """Los campos del catálogo que piden una tabla de DelPro que este tambo no tiene (hoy solo `BcsDailyData`, la cámara de condición corporal). `entre`: solo se miran esos ids, y la
    base se consulta únicamente si alguno pide una tabla (saber si hay cámara es una consulta)."""
    candidatos = [c for c in informes_catalogo.CATALOGO.values() if c.tabla and (entre is None or c.id in entre)]
    faltan = {"BcsDailyData"} if any(c.tabla == "BcsDailyData" for c in candidatos) and not nucleo._tiene_bcs_de(tambo) else set()
    return {c.id for c in candidatos if c.tabla in faltan}


def _campos_ausentes_que_usa(defn, tambo: str) -> list:
    """Las etiquetas de los campos de `defn` (columnas, condiciones, agrupación, orden o fórmulas) que piden una tabla que el tambo no tiene. Se busca el id del campo como palabra
    en toda la definición: así también aparece dentro de la fórmula de un campo calculado (`[LastBcsValue] * 2`). Un informe que no usa ningún campo de esos no consulta la base."""
    texto = json.dumps(defn, ensure_ascii=False)
    usados = {c.id for c in informes_catalogo.CATALOGO.values() if c.tabla and re.search("(?<![A-Za-z0-9_])" + re.escape(c.id) + "(?![A-Za-z0-9_])", texto)}
    if not usados:
        return []
    return [informes_catalogo.CATALOGO[i].etiqueta for i in sorted(_campos_sin_su_tabla(tambo, usados))]


@nucleo.app.get("/api/informes/campos")
@auth.requiere_rol("admin")
def api_informes_campos():
    """El árbol de campos para armar un informe, por categoría. Nunca lleva el SQL de cada campo. Los que dependen de una tabla que el tambo no tiene (la cámara de condición
    corporal) no se ofrecen: armar un informe con ellos terminaría en un error de la base."""
    cats: dict = {}
    sin_tabla = _campos_sin_su_tabla(nucleo._tambo_del_request())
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


@nucleo.app.post("/api/informes/ejecutar")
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
    tambo = nucleo._tambo_del_request()
    ausentes = _campos_ausentes_que_usa(defn, tambo)
    if ausentes:                                       # sin la tabla la base contestaría con un error de objeto inexistente: se dice qué pasa en vez de un 502 genérico
        return jsonify({"error": f"Este tambo no tiene la cámara de condición corporal, y el informe usa: {', '.join(ausentes)}. Sacalos del informe para poder correrlo."}), 400
    try:
        r = informes_motor.ejecutar(defn, tambo, hoy=hoy)
    except informes_motor.InformeError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001  -- el detalle (servidor, usuario) no se le muestra a nadie
        nucleo._registrar("api_informes_ejecutar", exc)
        return jsonify({"error": "No se pudo leer la base de datos para este informe."}), 502
    r.pop("sql", None)
    return jsonify(r)


@nucleo.app.post("/api/informes/formula")
@auth.requiere_rol("admin")
def api_informes_formula():
    """Dice si una fórmula de campo calculado —una cuenta, o unas reglas «si… entonces…» (`tipo` «reglas»)— es válida y qué campos usa, sin tocar la base: la pantalla lo llama mientras se
    escribe. De las reglas devuelve además los resultados posibles. Nunca devuelve el SQL."""
    cuerpo = nucleo._cuerpo_json_o_400()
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


@nucleo.app.post("/api/informes/serie")
@auth.requiere_rol("admin")
def api_informes_serie():
    """La producción DIARIA de los animales de un informe, para graficarla en un rango de fechas (`informes_serie`). El cuerpo es la
    definición del informe más `grafico` (la configuración del gráfico, opcional) y `hoy` (el «hoy» de los datos, opcional). Devuelve los
    números por día y por serie; la pantalla calcula la medida, el intervalo y las estadísticas. Nunca devuelve el SQL."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    informe = {k: v for k, v in cuerpo.items() if k not in ("hoy", "grafico", "nombre", "tambo")}
    tambo = nucleo._tambo_del_request()                 # afuera del try: un «no tenés acceso» no es un error de la base
    try:
        r = informes_serie.ejecutar_serie(informe, cuerpo.get("grafico"), tambo, hoy=cuerpo.get("hoy"))
    except (informes_motor.InformeError, informes_serie.SerieError) as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001  -- el detalle (servidor, usuario) no se le muestra a nadie
        nucleo._registrar("api_informes_serie", exc)
        return jsonify({"error": "No se pudo leer la base de datos para este gráfico."}), 502
    return jsonify(r)


_NOMBRE_CANAL_ENVIO = {"whatsapp": "WhatsApp", "telegram": "Telegram", "correo": "Correo"}


def _estado_del_envio(tambo: str, informe_id: int) -> dict:
    """La programación de un informe, qué canales hay y cuáles se pueden usar ahora (tildados en ⚙ Configuración y con sus credenciales cargadas)."""
    tildados, disponibles = config_alertas.estado(), set(nucleo._ids_de_canales_disponibles())
    canales = [{"id": cid, "nombre": _NOMBRE_CANAL_ENVIO[cid], "configurado": mod.configurado(), "activo": tildados[cid], "disponible": cid in disponibles}
               for cid, mod in nucleo._CANALES_MOD.items()]
    return {"envio": informes_envios.obtener(tambo, informe_id), "canales": canales, **_latido_del_envio()}


def _latido_del_envio() -> dict:
    """Cuándo revisó por última vez el hilo del envío programado y hace cuántos segundos: la pantalla avisa si hace rato que no mira (el hilo trabado o un servidor viejo)."""
    ultima = informes_envios.ultima_pasada()
    return {"ultima_pasada_texto": informes_envios.texto_fecha(ultima) if ultima else None,
            "ultima_pasada_hace_s": max(0, int((datetime.datetime.now() - ultima).total_seconds())) if ultima else None}


@nucleo.app.get("/api/informes/envios")
@auth.requiere_rol("admin")
def api_informes_envios_resumen():
    """Qué informes tienen envío programado (para marcarlos en la lista): {id del informe: {activo, proximo_texto, canales}}."""
    r = informes_envios.listar(nucleo._tambo_del_request())
    return jsonify({"envios": {i: {"activo": e["activo"], "proximo_texto": e["proximo_texto"], "canales": e["canales"]} for i, e in r.items()}})


# El id de un informe es un INTEGER de SQLite: uno mayor que 2^63-1 (o 0) no puede existir, y en el conversor contesta 404 en vez de dar un 500 al llegar a la base.
@nucleo.app.get("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/envio")
@auth.requiere_rol("admin")
def api_informe_envio_ver(informe_id):
    tambo = nucleo._tambo_del_request()
    if informes_guardados.obtener(tambo, informe_id) is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    return jsonify(_estado_del_envio(tambo, informe_id))


@nucleo.app.put("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/envio")
@auth.requiere_rol("admin")
def api_informe_envio_guardar(informe_id):
    """Programa (o cambia, o pausa con `activo: false`) el envío de un informe guardado. No hay forma de borrar una programación."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "La programación tiene que enviarse como JSON."}), 400
    tambo = nucleo._tambo_del_request()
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


@nucleo.app.get("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/envio/registro")
@auth.requiere_rol("admin")
def api_informe_envio_registro(informe_id):
    tambo = nucleo._tambo_del_request()
    if informes_guardados.obtener(tambo, informe_id) is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    return jsonify({"registro": informes_envios.registro(tambo, informe_id), **_latido_del_envio()})


@nucleo.app.post("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/envio/probar")
@auth.requiere_rol("admin")
def api_informe_envio_probar(informe_id):
    """«Enviar ahora»: arma el informe como se mandaría y, SOLO si se pide (`enviar: true`), lo manda de verdad por los canales elegidos. No anota nada en
    el registro y anda con la programación pausada. Nunca devuelve el Excel ni detalles de los canales."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El pedido tiene que enviarse como JSON."}), 400
    tambo = nucleo._tambo_del_request()
    if informes_guardados.obtener(tambo, informe_id) is None:
        return jsonify({"error": "Ese informe no existe."}), 404
    try:
        # `formato` (opcional): el del formulario, todavía sin guardar; `probar` lo valida contra «excel»/«texto». Sin él se usa el guardado.
        r = informes_envios.probar(tambo, informe_id, nucleo._enviar_informe_a_canal, cuerpo.get("canales"), cuerpo.get("enviar") is True, nucleo._ids_de_canales_disponibles,
                                   formato=cuerpo.get("formato"))
    except informes_envios.EnvioError as exc:
        return jsonify({"error": str(exc)}), 400
    except informes_motor.InformeError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001  -- el detalle (servidor, usuario) no se le muestra a nadie
        nucleo._registrar("api_informe_envio_probar", exc)
        return jsonify({"error": "No se pudo calcular el informe para la prueba."}), 502
    return jsonify(r)


@nucleo.app.post("/api/informes/describir")
@auth.requiere_rol("admin")
def api_informes_describir():
    """Arma un informe a partir de una frase (`informes_lenguaje`). Devuelve la DEFINICIÓN, ya validada por el compilador, más lo que se entendió,
    los supuestos y las advertencias: NO la ejecuta ni la guarda (la pantalla la abre sin guardar y el usuario toca «Actualizar»). Una sola llamada
    a la IA (más una repetición si la definición no pasó la validación). Los errores nunca llevan detalles de la API ni del servidor."""
    cuerpo = nucleo._cuerpo_json_o_400()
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
        nucleo._registrar("api_informes_describir", exc)
        return jsonify({"error": "No se pudo armar el informe ahora. Probá de nuevo en un rato o armalo a mano."}), 502
    return jsonify(r)


@nucleo.app.get("/api/informes/delpro")
@auth.requiere_rol("admin")
def api_informes_delpro_listar():
    """Los informes que el tambo armó en DelPro, cada uno con lo que se puede traer a LactIA (`informes_delpro`), y los campos que más faltan.
    Solo LEE las tablas de informes de DDM (cuatro SELECT fijos, guardados 10 minutos); no escribe nada. `?solo_tambo=1` deja afuera los
    predefinidos de DeLaval; `?refrescar=1` vuelve a leer la base."""
    tambo = nucleo._tambo_del_request()
    try:
        datos = informes_delpro.cargar(tambo, refrescar=request.args.get("refrescar") == "1")
    except informes_delpro.DelProNoDisponible as exc:
        return jsonify({"disponible": False, "motivo": str(exc), "vacio": bool(getattr(exc, "vacio", False)), "informes": [],
                        "cuenta": {"completo": 0, "parcial": 0, "no_disponible": 0}, "faltantes": []})
    try:
        r = informes_delpro.listar(datos, solo_tambo=request.args.get("solo_tambo") == "1", rebanos=rebano.por_defecto(tambo))
    except Exception as exc:  # noqa: BLE001  -- nada del texto de la excepción llega a la pantalla
        nucleo._registrar("api_informes_delpro_listar", exc)
        return jsonify({"error": "No se pudieron leer los informes de DelPro ahora. Probá de nuevo en un rato."}), 502
    r["disponible"] = True
    return jsonify(r)


@nucleo.app.get("/api/informes/delpro/<int:oid>")
@auth.requiere_rol("admin")
def api_informes_delpro_traer(oid):
    """UN informe de DelPro traducido a la definición de LactIA, con todo lo que no se pudo traer (columnas, filtros, orden...). No guarda nada:
    la pantalla lo abre como un informe nuevo sin guardar, para que el usuario lo revise."""
    tambo = nucleo._tambo_del_request()
    try:
        datos = informes_delpro.cargar(tambo)
    except informes_delpro.DelProNoDisponible as exc:
        return jsonify({"error": str(exc)}), 502
    try:
        return jsonify(informes_delpro.traducir_informe(datos, oid, rebanos=rebano.por_defecto(tambo)))
    except informes_delpro.InformeNoEncontrado:
        return jsonify({"error": "Ese informe de DelPro no existe."}), 404
    except Exception as exc:  # noqa: BLE001  -- un informe raro de DelPro no puede dar un 500 con detalles
        nucleo._registrar("api_informes_delpro_traer", exc)
        return jsonify({"error": "No se pudo leer ese informe de DelPro."}), 502


@nucleo.app.post("/api/informes/delpro/traer")
@auth.requiere_rol("admin")
def api_informes_delpro_traer_varios():
    """Trae VARIOS informes de DelPro de una vez (los que se eligieron en la lista): cada uno se traduce y se GUARDA en `informes.db` con su nota de origen. No ejecuta nada contra la
    base. Uno que ya estaba (mismo nombre) no se pisa. `{"oids": [10, 11]}` -> `{"resultado": [{oid, nombre, estado, id?, motivo?}], traidos, ya_estaban, no_se_pudieron}`."""
    cuerpo = nucleo._cuerpo_json_o_400()
    oids = cuerpo.get("oids") if isinstance(cuerpo, dict) else None
    if not isinstance(oids, list) or not oids or len(oids) > informes_delpro.TRAER_MAX or not all(type(o) is int and o > 0 for o in oids):
        return jsonify({"error": f"Elegí entre 1 y {informes_delpro.TRAER_MAX} informes de DelPro para traer."}), 400
    tambo = nucleo._tambo_del_request()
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
        nucleo._registrar("api_informes_delpro_traer_varios", exc)
        return jsonify({"error": "No se pudieron traer los informes de DelPro ahora. Probá de nuevo en un rato."}), 502
    cuenta = lambda e: sum(1 for r in resultado if r["estado"] == e)
    return jsonify({"resultado": resultado, "traidos": cuenta("traido"), "ya_estaban": cuenta("ya_estaba"),
                    "no_se_pudieron": sum(1 for r in resultado if r["estado"] in ("no_se_puede", "no_existe", "error"))})


@nucleo.app.get("/api/informes")
@auth.requiere_rol("admin")
def api_informes_listar():
    """La lista de informes. `?archivados=1` devuelve, en cambio, solo los archivados."""
    return jsonify({"informes": informes_guardados.listar(nucleo._tambo_del_request(), archivados=request.args.get("archivados") == "1")})


@nucleo.app.get("/api/informes/<int(min=1, max=9223372036854775807):informe_id>")
@auth.requiere_rol("admin")
def api_informes_obtener(informe_id):
    r = informes_guardados.obtener(nucleo._tambo_del_request(), informe_id)
    return (jsonify(r), 200) if r else (jsonify({"error": "Ese informe no existe."}), 404)


@nucleo.app.post("/api/informes")
@auth.requiere_rol("admin")
def api_informes_crear():
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    try:
        r = informes_guardados.crear(nucleo._tambo_del_request(), cuerpo.get("nombre"), cuerpo.get("definicion"),
                                     auth.usuario_actual(), favorito=bool(cuerpo.get("favorito")), origen=cuerpo.get("origen"))
    except informes_guardados.InformeGuardadoError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(r), 201


@nucleo.app.put("/api/informes/<int(min=1, max=9223372036854775807):informe_id>")
@auth.requiere_rol("admin")
def api_informes_actualizar(informe_id):
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    tambo = nucleo._tambo_del_request()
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


@nucleo.app.post("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/archivar")
@auth.requiere_rol("admin")
def api_informes_archivar(informe_id):
    """Archiva un informe: sale de la lista y se puede restaurar. **Su envío programado, si tenía, queda en pausa** (un archivado no manda nada)."""
    tambo = nucleo._tambo_del_request()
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


@nucleo.app.post("/api/informes/<int(min=1, max=9223372036854775807):informe_id>/restaurar")
@auth.requiere_rol("admin")
def api_informes_restaurar(informe_id):
    """Devuelve un archivado a la lista. Su envío programado sigue en pausa: reactivarlo lo decide quien lo programó."""
    try:
        return jsonify({"informe": informes_guardados.restaurar(nucleo._tambo_del_request(), informe_id)})
    except informes_guardados.InformeGuardadoError as exc:
        return jsonify({"error": str(exc)}), 404


@nucleo.app.delete("/api/informes/<int(min=1, max=9223372036854775807):informe_id>")
@auth.requiere_rol("admin")
def api_informes_eliminar(informe_id):
    """Elimina PARA SIEMPRE un informe ya archivado, con su envío programado y el registro de lo mandado. Uno que no está archivado contesta 409: hay que archivarlo primero."""
    tambo = nucleo._tambo_del_request()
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


@nucleo.app.post("/api/informes/exportar")
@auth.requiere_rol("admin")
def api_informes_exportar():
    """El informe como archivo Excel. Se vuelve a ejecutar acá (no se confía en lo que muestre el navegador)."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "El informe tiene que enviarse como JSON."}), 400
    nombre = str(cuerpo.get("nombre") or "")[:informes_guardados.NOMBRE_MAX]
    defn = {k: v for k, v in cuerpo.items() if k not in ("hoy", "nombre", "tambo")}
    tambo = nucleo._tambo_del_request()
    try:
        r = informes_motor.ejecutar(defn, tambo, hoy=cuerpo.get("hoy"))
    except informes_motor.InformeError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("api_informes_exportar", exc)
        return jsonify({"error": "No se pudo leer la base de datos para este informe."}), 502
    ahora = datetime.datetime.now()
    datos = informes_excel.a_xlsx(r, nombre or "Informe", condiciones=informes_motor.describir_condiciones(defn, con_dia=True, con_limite=True, hoy=cuerpo.get("hoy")), generado=ahora)
    return send_file(io.BytesIO(datos), as_attachment=True, download_name=informes_excel.nombre_de_archivo(nombre, ahora.date()),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
