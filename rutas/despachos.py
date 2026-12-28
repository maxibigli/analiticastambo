# -*- coding: utf-8 -*-
"""LactIA — rutas de «despachos»: la carga por planilla o a mano. Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import io

from flask import jsonify, request, send_file
import auth
import despachos_planilla

import app as nucleo


def _fechas():
    """El rango pedido o, sin decirlo, los últimos 30 días."""
    hasta = request.args.get("hasta")
    hasta = datetime.date.fromisoformat(hasta) if hasta else datetime.date.today()
    desde = request.args.get("desde")
    desde = datetime.date.fromisoformat(desde) if desde else hasta - datetime.timedelta(days=30)
    return min(desde, hasta), max(desde, hasta)


@nucleo.app.errorhandler(despachos_planilla.PlanillaError)
def _planilla_mal(exc):
    return jsonify({"error": str(exc)}), 400


@nucleo.app.get("/api/despachos")
@auth.requiere_rol("admin")
def api_despachos():
    """Lo cargado de una parte y qué partes usa este tambo según Configuración."""
    tambo, parte = nucleo._tambo_del_request(), request.args.get("parte", "tambo")
    try:
        desde, hasta = _fechas()
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    filas = despachos_planilla.listar(tambo, parte, desde, hasta, anuladas=True)
    return jsonify({"parte": parte, "desde": desde.isoformat(), "hasta": hasta.isoformat(), "filas": filas,
                    "ultima": despachos_planilla.ultima_fecha(tambo, parte),
                    "usa": {"tambo": nucleo._planilla_del_tambo(tambo), "usina": nucleo._planilla_de_la_usina(tambo)}})


@nucleo.app.get("/api/despachos/modelo")
@auth.requiere_rol("admin")
def api_despachos_modelo():
    parte = request.args.get("parte", "tambo")
    datos = despachos_planilla.modelo(parte)
    nombre = "Despachos de leche.xlsx" if parte == "tambo" else "Control de la usina.xlsx"
    return send_file(io.BytesIO(datos), as_attachment=True, download_name=nombre,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@nucleo.app.post("/api/despachos/excel")
@auth.requiere_rol("admin")
def api_despachos_excel():
    """Sin `confirmar=1` solo cuenta qué haría ese archivo."""
    tambo, archivo = nucleo._tambo_del_request(), request.files.get("archivo")
    if archivo is None:
        return jsonify({"error": "Elegí el archivo de Excel."}), 400
    datos = archivo.read(despachos_planilla.MAX_BYTES + 1)
    return jsonify(despachos_planilla.excel(tambo, request.args.get("parte", ""), datos, auth.usuario_actual() or "",
                                            confirmar=request.args.get("confirmar") == "1"))


def _cuerpo() -> dict:
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        raise despachos_planilla.PlanillaError("No llegaron los datos.")
    return cuerpo


@nucleo.app.post("/api/despachos")
@auth.requiere_rol("admin")
def api_despachos_guardar():
    tambo, cuerpo = nucleo._tambo_del_request(), _cuerpo()
    return jsonify({"id": despachos_planilla.guardar(tambo, cuerpo.get("parte"), cuerpo, auth.usuario_actual() or "")})


@nucleo.app.post("/api/despachos/anular")
@auth.requiere_rol("admin")
def api_despachos_anular():
    tambo, cuerpo = nucleo._tambo_del_request(), _cuerpo()
    despachos_planilla.anular(tambo, cuerpo.get("id"), auth.usuario_actual() or "", volver=cuerpo.get("volver") is True)
    return jsonify({"ok": True})
