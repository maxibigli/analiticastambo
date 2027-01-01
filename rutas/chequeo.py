# -*- coding: utf-8 -*-
"""LactIA — rutas de «Chequeo de máquina»: cargar el archivo del VPR, el histórico y cada chequeo. Lo compartido está en `app`."""
import io
import re

from flask import jsonify, request, send_file

import auth
import chequeo_causas
import chequeo_cruce
import chequeo_maquina
import devolucion_config
import estatico
import estatico_planilla
import tambos
import unidades
import unidades_config
import rutina_chequeo
import rutina_planilla
import sala_convencional
import salas
import vpr

import app as nucleo

_RAIZ = "/api/chequeos"


@nucleo.app.errorhandler(chequeo_maquina.ChequeoError)
@nucleo.app.errorhandler(vpr.VprError)
def _mal(exc):
    return jsonify({"error": str(exc)}), 400


@nucleo.app.errorhandler(chequeo_maquina.OtroTambo)
def _otro_tambo(exc):
    return jsonify({"error": str(exc), "otro_tambo": True}), 409


@nucleo.app.errorhandler(chequeo_maquina.FaltanUnidades)
def _faltan_unidades(exc):
    return jsonify({"error": str(exc), "pide_unidades": True}), 409


def _bajadas(tambo: str) -> list:
    """Cuántas unidades tiene la sala del tambo; si dos puestos comparten una, vale también la cantidad de puestos. [] = no se
    sabe: un tambo que no cargó su sala figura con la de otro (2 × 16, o los 80 de la rotativa de La Ponderosa) y eso no sirve para rechazar."""
    try:
        sala = tambos.tipo_sala(tambo)
        if not (sala_convencional.puestos_cargados(tambo) if sala == "convencional" else tambo.startswith(tambos.PRINCIPAL_DE_FABRICA)):
            return []
        puestos = salas.de(tambo).cantidad_puestos(tambo)
        _, por_lado = nucleo._forma_unidades(tambo, sala)
        comparten = sala == "convencional" and unidades_config.leer(tambo, sala)[0]["compartidas"]
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("chequeo:bajadas", exc)
        return []
    return sorted({por_lado, puestos} if comparten and por_lado else {puestos})


def _entero(x):
    """El número de bajadas: «30» o «30 unidades»."""
    m = re.match(r"\s*(\d{1,3})\b(?!\s*[x×])", str(x or ""))
    return int(m[1]) if m else None


def _o_404(hacer, *args, **kw):
    try:
        return hacer(*args, **kw), None
    except LookupError as exc:
        return None, (jsonify({"error": str(exc)}), 404)


def _se_cruza(tambo: str) -> bool:
    return tambos.tipo_sala(tambo) == "convencional"


def _clave(tambo: str, id_: int) -> str:
    return f"{tambo}:chequeo_cruce:{id_}"


def _cruzar(tambo: str, id_: int) -> None:
    """Busca los ordeños de las vacas medidas y los compara con los de la sala, en segundo plano: puede tener que esperar a otras consultas."""
    forma = nucleo._forma_unidades(tambo, "convencional")
    cfg = unidades_config.leer(tambo, "convencional")[0]

    def analizar(chequeo, base_hasta):
        return chequeo_cruce.traer(tambo, chequeo, base_hasta, forma, cfg, devolucion_config.leer(tambo)[0]["sectores"], nucleo._registrar)

    def hacer():
        chequeo_maquina.cruzar(tambo, id_, lambda p: unidades.unidad_de(p, cfg["compartidas"], forma[1]))
        chequeo_maquina.analizar(tambo, id_, analizar)
    nucleo._de_fondo(_clave(tambo, id_), hacer)


def _detalle(tambo: str, id_: int) -> dict:
    d = chequeo_maquina.ver(tambo, id_)
    with nucleo._cache_lock:
        cruzando = _clave(tambo, id_) in nucleo._refreshing
    est = estatico.cercano(tambo, d["dia"])
    return {**d, "estatico": est, "rutina": rutina_chequeo.armar(d["rutina"], d, est), "textos": chequeo_causas.armar(d["analisis"], est, d["rutina"]), "se_cruza": _se_cruza(tambo), "cruzando": cruzando, "cruce_error": None if cruzando else nucleo._fallo_de(_clave(tambo, id_))}


@nucleo.app.get(_RAIZ)
@auth.requiere_rol("admin")
def api_chequeos():
    tambo = nucleo._tambo_del_request()
    return jsonify({"chequeos": chequeo_maquina.listar(tambo), "limites": vpr.LIM, "tambo": {"nombre": tambos.nombre_de(tambo), "bajadas": _bajadas(tambo)}})


@nucleo.app.get(f"{_RAIZ}/estaticos")
@auth.requiere_rol("admin")
def api_estaticos():
    return jsonify({"estaticos": estatico.listar(nucleo._tambo_del_request())})


@nucleo.app.post(f"{_RAIZ}/estaticos/calcular")
@auth.requiere_rol("admin")
def api_estaticos_calcular():
    """Cómo queda lo que se está cargando, sin guardar nada: las reglas viven solo en `estatico`."""
    return jsonify(estatico.calcular(estatico.validar(request.get_json(silent=True))))


@nucleo.app.post(f"{_RAIZ}/estaticos")
@auth.requiere_rol("admin")
def api_estaticos_guardar():
    """Uno nuevo; con `id`, corrige ese; con `anular: true|false`, lo anula o lo restaura; con `eliminar: true`, lo saca
    para siempre. Para uno nuevo y para eliminar, `tambo_escrito` tiene que ser el nombre del tambo."""
    tambo, c = nucleo._tambo_del_request(), request.get_json(silent=True)
    if not isinstance(c, dict) or not (c.get("id") is None or type(c["id"]) is int):
        raise chequeo_maquina.ChequeoError("No llegaron los datos.")
    if c.get("eliminar") is True and c.get("id") is not None:
        chequeo_maquina.mismo_tambo(c.get("tambo_escrito"), tambos.nombre_de(tambo))
        id_, error = _o_404(chequeo_maquina.eliminar, tambo, c["id"], auth.usuario_actual() or "", "estatico")
    elif isinstance(c.get("anular"), bool) and c.get("id") is not None:
        id_, error = _o_404(estatico.anular, tambo, c["id"], volver=not c["anular"])
        id_ = c["id"]
    else:
        if c.get("id") is None:
            chequeo_maquina.mismo_tambo(c.get("tambo_escrito"), tambos.nombre_de(tambo))
            chequeo_maquina.mismas_bajadas(estatico.validar(c)["unidades"], _bajadas(tambo))
        id_, error = _o_404(estatico.guardar, tambo, c, auth.usuario_actual() or "", c.get("id"))
    return error or jsonify({"id": id_, "estaticos": estatico.listar(tambo)})


@nucleo.app.get(f"{_RAIZ}/estaticos/planilla")
@auth.requiere_rol("admin")
def api_estaticos_planilla():
    """El Excel vacío para completar."""
    return send_file(io.BytesIO(estatico_planilla.armar()), as_attachment=True, download_name="chequeo-estatico.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@nucleo.app.post(f"{_RAIZ}/estaticos/archivo")
@auth.requiere_rol("admin")
def api_estaticos_archivo():
    """El Excel completo (multipart, `archivo`)."""
    tambo, archivo = nucleo._tambo_del_request(), request.files.get("archivo")
    if archivo is None:
        raise chequeo_maquina.ChequeoError("Elegí la planilla .xlsx del chequeo estático.")
    chequeo_maquina.mismo_tambo(request.form.get("tambo_escrito"), tambos.nombre_de(tambo))
    r = estatico_planilla.guardar(tambo, archivo.read(estatico_planilla.MAX_BYTES + 1), auth.usuario_actual() or "",
                                  revisar=lambda d: chequeo_maquina.mismas_bajadas(d["unidades"], _bajadas(tambo)))
    return jsonify({**r, "estaticos": estatico.listar(tambo)})


@nucleo.app.get(f"{_RAIZ}/evolucion")
@auth.requiere_rol("admin")
def api_chequeos_evolucion():
    """Todos los chequeos en el tiempo, los del VPR y los estáticos, para la solapa «Evolución»."""
    tambo = nucleo._tambo_del_request()
    return jsonify({"chequeos": chequeo_maquina.evolucion(tambo), "estaticos": estatico.evolucion(tambo)})


@nucleo.app.get(f"{_RAIZ}/dias")
@auth.requiere_rol("admin")
def api_chequeos_dias():
    """Para marcar los chequeos en los gráficos de Rutina y de Unidades."""
    return jsonify({"marcas": chequeo_maquina.dias(nucleo._tambo_del_request())})


@nucleo.app.post(_RAIZ)
@auth.requiere_rol("admin")
def api_chequeos_subir():
    """El .xml del VPR (multipart, `archivo` y `tambo_escrito`). Las bajadas del archivo tienen que ser las del tambo; si no las dice contesta
    409 y se mandan en `unidades`. Si el archivo nombra a otro tambo contesta 409; con `igual=1` se guarda."""
    tambo, archivo = nucleo._tambo_del_request(), request.files.get("archivo")
    if archivo is None:
        return jsonify({"error": "Elegí el archivo .xml del VPR."}), 400
    chequeo_maquina.mismo_tambo(request.form.get("tambo_escrito"), tambos.nombre_de(tambo))

    def revisar(info):
        suyas = _entero(info["unidades"])
        chequeo_maquina.mismas_bajadas(_entero(request.form.get("unidades")) if suyas is None else suyas, _bajadas(tambo))
    r = chequeo_maquina.guardar(tambo, tambos.nombre_de(tambo), archivo.filename, archivo.read(vpr.MAX_BYTES + 1), auth.usuario_actual() or "",
                                igual=request.args.get("igual") == "1", revisar=revisar)
    if r["que"] != "repetido" and _se_cruza(tambo):
        _cruzar(tambo, r["id"])
    return jsonify(r)


@nucleo.app.get(f"{_RAIZ}/<int:id_>")
@auth.requiere_rol("admin")
def api_chequeo(id_):
    d, error = _o_404(_detalle, nucleo._tambo_del_request(), id_)
    return error or jsonify(d)


@nucleo.app.get(f"{_RAIZ}/<int:id_>/archivo")
@auth.requiere_rol("admin")
def api_chequeo_archivo(id_):
    r, error = _o_404(chequeo_maquina.original, nucleo._tambo_del_request(), id_)
    return error or send_file(io.BytesIO(r[1]), as_attachment=True, download_name=r[0], mimetype="application/xml")


@nucleo.app.get(f"{_RAIZ}/<int:id_>/preguntas")
@auth.requiere_rol("admin")
def api_chequeo_preguntas(id_):
    """El Excel de las 23 preguntas de ese chequeo, con lo que ya esté contestado."""
    tambo = nucleo._tambo_del_request()
    d, error = _o_404(chequeo_maquina.ver, tambo, id_)
    return error or send_file(io.BytesIO(rutina_planilla.armar(d["rutina"], d["dia"], tambos.nombre_de(tambo))), as_attachment=True, download_name=f"preguntas-{d['dia']}.xlsx",
                              mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@nucleo.app.post(f"{_RAIZ}/<int:id_>/preguntas")
@auth.requiere_rol("admin")
def api_chequeo_preguntas_subir(id_):
    """Ese Excel contestado (multipart, `archivo`): reemplaza las respuestas del chequeo."""
    tambo, archivo = nucleo._tambo_del_request(), request.files.get("archivo")
    if archivo is None:
        raise chequeo_maquina.ChequeoError("Elegí la planilla .xlsx de las preguntas.")
    _, error = _o_404(rutina_planilla.guardar, tambo, tambos.nombre_de(tambo), id_, archivo.read(rutina_planilla.MAX_BYTES + 1))
    return error or jsonify(_detalle(tambo, id_))


@nucleo.app.post(f"{_RAIZ}/<int:id_>/cruzar")
@auth.requiere_rol("admin")
def api_chequeo_cruzar(id_):
    tambo = nucleo._tambo_del_request()
    if not _se_cruza(tambo):
        raise chequeo_maquina.ChequeoError("Por ahora los ordeños se buscan solo en salas convencionales.")
    _, error = _o_404(chequeo_maquina.ver, tambo, id_)
    if error:
        return error
    _cruzar(tambo, id_)
    return jsonify(_detalle(tambo, id_))


@nucleo.app.post(f"{_RAIZ}/<int:id_>")
@auth.requiere_rol("admin")
def api_chequeo_cambiar(id_):
    """Una cosa por vez: {medicion, rp?, usa?}, {nota}, {rutina: {resp, …}}, {trabajo: {fecha, unidades, que} o null}, {anular: true|false}
    o {eliminar: true, tambo_escrito}, que lo saca para siempre."""
    tambo, c = nucleo._tambo_del_request(), request.get_json(silent=True)
    if not isinstance(c, dict):
        raise chequeo_maquina.ChequeoError("No llegaron los datos.")
    if "medicion" in c:
        _, error = _o_404(chequeo_maquina.corregir, tambo, id_, c["medicion"], c.get("rp"), c.get("usa"))
    elif "nota" in c:
        _, error = _o_404(chequeo_maquina.anotar, tambo, id_, c["nota"])
    elif "rutina" in c:
        _, error = _o_404(chequeo_maquina.responder, tambo, id_, c["rutina"])
    elif "trabajo" in c:
        x = c["trabajo"] if isinstance(c["trabajo"], dict) else {}
        _, error = _o_404(chequeo_maquina.trabajar, tambo, id_, x.get("fecha"), x.get("unidades"), x.get("que"))
    elif c.get("eliminar") is True:
        chequeo_maquina.mismo_tambo(c.get("tambo_escrito"), tambos.nombre_de(tambo))
        _, error = _o_404(chequeo_maquina.eliminar, tambo, id_, auth.usuario_actual() or "")
        return error or jsonify({"eliminado": id_})
    elif isinstance(c.get("anular"), bool):
        _, error = _o_404(chequeo_maquina.anular, tambo, id_, auth.usuario_actual() or "", volver=not c["anular"])
    else:
        raise chequeo_maquina.ChequeoError("No se entiende qué cambiar.")
    return error or jsonify(_detalle(tambo, id_))
