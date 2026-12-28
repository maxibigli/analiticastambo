# -*- coding: utf-8 -*-
"""LactIA — rutas de «vpn». Lo compartido está en `app` y se usa como `nucleo.…`."""
from flask import jsonify, request
import auth
import vpn

import app as nucleo


# --- VPN hacia los locales (Configuración › VPN, ver vpn.py) -------------
# Es del SERVIDOR, no de un tambo: por eso no pasa por configuracion_tambo.

def _vpn(accion, codigo_error=400):
    """Corre `accion` y contesta lo que devuelva; un ErrorVpn va con su texto, que ya es para mostrar."""
    try:
        return jsonify(accion())
    except vpn.ErrorVpn as exc:
        return jsonify({"error": str(exc)}), codigo_error


@nucleo.app.get("/api/vpn")
@auth.requiere_rol("admin")
def api_vpn():
    return _vpn(vpn.estado, 500)


@nucleo.app.post("/api/vpn")
@auth.requiere_rol("admin")
def api_vpn_guardar():
    datos = request.get_json(silent=True)

    def accion():
        aviso = vpn.guardar(datos)
        return {**vpn.estado(), "aviso": aviso}
    return _vpn(accion)


@nucleo.app.post("/api/vpn/activar")
@auth.requiere_rol("admin")
def api_vpn_activar():
    return _vpn(lambda: vpn.activar() or vpn.estado())


@nucleo.app.post("/api/vpn/apagar")
@auth.requiere_rol("admin")
def api_vpn_apagar():
    return _vpn(lambda: vpn.apagar() or vpn.estado())


@nucleo.app.post("/api/vpn/probar/<int:numero>")
@auth.requiere_rol("admin")
def api_vpn_probar(numero):
    return _vpn(lambda: {"equipos": vpn.probar(numero)})


@nucleo.app.get("/api/vpn/mikrotik/<int:numero>")
@auth.requiere_rol("admin")
def api_vpn_mikrotik(numero):
    return _vpn(lambda: {"nombre": vpn.nombre_archivo(numero), "texto": vpn.mikrotik(numero)})
