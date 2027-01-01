# -*- coding: utf-8 -*-
"""LactIA — rutas de «Chequeo de máquina»: cargar el archivo del VPR, el histórico y cada chequeo. Lo compartido está en `app`."""
import io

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
    return jsonify({"chequeos": chequeo_maquina.listar(nucleo._tambo_del_request()), "limites": vpr.LIM})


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
    """Uno nuevo; con `id`, corrige ese; con `anular: true|false`, lo anula o lo restaura."""
    tambo, c = nucleo._tambo_del_request(), request.get_json(silent=True)
    if not isinstance(c, dict) or not (c.get("id") is None or type(c["id"]) is int):
        raise chequeo_maquina.ChequeoError("No llegaron los datos.")
    if isinstance(c.get("anular"), bool) and c.get("id") is not None:
        id_, error = _o_404(estatico.anular, tambo, c["id"], volver=not c["anular"])
        id_ = c["id"]
    else:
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
    r = estatico_planilla.guardar(tambo, archivo.read(estatico_planilla.MAX_BYTES + 1), auth.usuario_actual() or "")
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
    """El .xml del VPR (multipart, `archivo`). Si el archivo dice otro tambo contesta 409; con `igual=1` se guarda."""
    tambo, archivo = nucleo._tambo_del_request(), request.files.get("archivo")
    if archivo is None:
        return jsonify({"error": "Elegí el archivo .xml del VPR."}), 400
    r = chequeo_maquina.guardar(tambo, tambos.nombre_de(tambo), archivo.filename, archivo.read(vpr.MAX_BYTES + 1), auth.usuario_actual() or "",
                                igual=request.args.get("igual") == "1")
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
    """Una cosa por vez: {medicion, rp?, usa?}, {nota}, {rutina: {resp, …}}, {trabajo: {fecha, unidades, que} o null} o {anular: true|false}."""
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
    elif isinstance(c.get("anular"), bool):
        _, error = _o_404(chequeo_maquina.anular, tambo, id_, auth.usuario_actual() or "", volver=not c["anular"])
    else:
        raise chequeo_maquina.ChequeoError("No se entiende qué cambiar.")
    return error or jsonify(_detalle(tambo, id_))
