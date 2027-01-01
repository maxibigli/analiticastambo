# -*- coding: utf-8 -*-
"""LactIA — rutas de «Chequeo de máquina»: cargar el archivo del VPR, el histórico y cada chequeo. Lo compartido está en `app`."""
import io

from flask import jsonify, request, send_file

import auth
import chequeo_maquina
import sala_convencional
import tambos
import unidades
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
    """Busca los ordeños en segundo plano: la consulta puede tener que esperar a otras."""
    cfg = sala_convencional.configuracion(tambo)
    nucleo._de_fondo(_clave(tambo, id_), lambda: chequeo_maquina.cruzar(
        tambo, id_, lambda p: unidades.unidad_de(p, True, cfg["puestos_por_lado"])))


def _detalle(tambo: str, id_: int) -> dict:
    d = chequeo_maquina.ver(tambo, id_)
    with nucleo._cache_lock:
        cruzando = _clave(tambo, id_) in nucleo._refreshing
    return {**d, "se_cruza": _se_cruza(tambo), "cruzando": cruzando, "cruce_error": None if cruzando else nucleo._fallo_de(_clave(tambo, id_))}


@nucleo.app.get(_RAIZ)
@auth.requiere_rol("admin")
def api_chequeos():
    return jsonify({"chequeos": chequeo_maquina.listar(nucleo._tambo_del_request()), "limites": vpr.LIM})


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
    """Una cosa por vez: {medicion, rp?, usa?}, {nota} o {anular: true|false}."""
    tambo, c = nucleo._tambo_del_request(), request.get_json(silent=True)
    if not isinstance(c, dict):
        raise chequeo_maquina.ChequeoError("No llegaron los datos.")
    if "medicion" in c:
        _, error = _o_404(chequeo_maquina.corregir, tambo, id_, c["medicion"], c.get("rp"), c.get("usa"))
    elif "nota" in c:
        _, error = _o_404(chequeo_maquina.anotar, tambo, id_, c["nota"])
    elif isinstance(c.get("anular"), bool):
        _, error = _o_404(chequeo_maquina.anular, tambo, id_, auth.usuario_actual() or "", volver=not c["anular"])
    else:
        raise chequeo_maquina.ChequeoError("No se entiende qué cambiar.")
    return error or jsonify(_detalle(tambo, id_))
