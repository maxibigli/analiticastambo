# -*- coding: utf-8 -*-
"""VPN hacia los locales (vpn.py y /api/vpn). Nada de esto toca WireGuard, el firewall ni los servicios de la PC."""
import base64
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app
import vpn


def clave(n):
    return base64.b64encode(bytes([n]) * 32).decode()


PRIVADA, PUBLICA, LOCAL1, LOCAL2 = clave(1), clave(2), clave(3), clave(4)


def sitio(**cambios):
    return {"id": 1, "nombre": "LocalUno", "clave": LOCAL1,
            "equipos": [{"nombre": "Grabadora", "ip": "192.168.1.200", "puerto": 554}], **cambios}


def config(*sitios, direccion="203.0.113.10"):
    return {"direccion": direccion, "sitios": list(sitios)}


class WindowsFalso:
    """Lo que vpn.py le pide a Windows. `rechaza`: texto que, si está en la configuración, hace que el túnel no arranque."""

    def __init__(self):
        self.servicio, self.llamadas, self.rechaza, self.saludos = "no", [], None, ""

    def __call__(self, args, entrada=None, timeout=30):
        nombre = os.path.basename(args[0])
        self.llamadas.append(" ".join([nombre, *args[1:]]))
        codigo, salida = 0, ""
        if nombre == "sc.exe":
            codigo = 1060 if self.servicio == "no" else 0
            salida = "ESTADO : 4  RUNNING" if self.servicio == "andando" else "ESTADO : 1  STOPPED"
        elif args[1] == "/installtunnelservice":
            with open(args[2], encoding="ascii") as f:
                self.servicio = "parado" if self.rechaza and self.rechaza in f.read() else "andando"
        elif args[1] == "/uninstalltunnelservice":
            self.servicio = "no"
        elif args[1] == "genkey":
            salida = PRIVADA + "\n"
        elif args[1] == "pubkey":
            assert entrada.strip() == PRIVADA
            salida = PUBLICA + "\n"
        elif "latest-handshakes" in args:
            salida = self.saludos
        return types.SimpleNamespace(returncode=codigo, stdout=salida, stderr="")

    def hubo(self, texto):
        return [c for c in self.llamadas if texto in c]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.win = WindowsFalso()
        carpeta = os.path.join(tmp.name, "LactiaVPN")
        for nombre, valor in {"RUTA": os.path.join(tmp.name, "vpn_config.json"), "CARPETA": carpeta,
                              "CONF": os.path.join(carpeta, "wg-lactia.conf"), "_correr": self.win,
                              "instalado": lambda: True, "es_admin": lambda: True}.items():
            p = mock.patch.object(vpn, nombre, valor)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(vpn.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def conf(self):
        with open(vpn.CONF, encoding="ascii") as f:
            return f.read()


class TestValidar(Base):
    def falla(self, datos, texto, **kw):
        with self.assertRaises(vpn.ErrorVpn) as c:
            vpn.validar(datos, **kw)
        self.assertIn(texto, str(c.exception))

    def test_acepta_y_limpia(self):
        c = vpn.validar(config(sitio(nombre="  Local   3 ")))
        self.assertEqual(c["sitios"][0]["nombre"], "Local 3")
        self.assertEqual(c["sitios"][0]["equipos"][0]["puerto_vpn"], 554)

    def test_rechaza(self):
        self.falla(config(sitio(clave="hola")), "clave pública")
        self.falla(config(sitio(clave=PUBLICA)), "ESTE servidor", clave_servidor=PUBLICA)
        self.falla(config(sitio(), sitio(id=2)), "ya la usa otro local")
        self.falla(config(sitio(), sitio(clave=LOCAL2)), "repetido")
        self.falla(config(sitio(id=100)), "entre 1 y 99")
        self.falla(config(sitio(nombre="")), "Falta el nombre")
        self.falla(config(direccion="http://x"), "sin http")
        self.falla(config(direccion="10.0.0.999"), "IP válida")
        self.falla(config(direccion='x" ; /system reset'), "sin http")
        self.falla(None, "Formato")
        self.falla({"sitios": "x"}, "Formato")
        for ip in ("8.8.8.8", "127.0.0.1", "192.168.1", "0.0.0.0", ""):
            self.falla(config(sitio(equipos=[{"nombre": "x", "ip": ip, "puerto": 1}])), "IP")
        for puerto in (0, 65536, "", None, "1;2"):
            self.falla(config(sitio(equipos=[{"nombre": "x", "ip": "192.168.1.2", "puerto": puerto}])), "Puerto")

    def test_dos_equipos_con_el_mismo_puerto_no_chocan_y_no_se_corren(self):
        dos = [{"nombre": "A", "ip": "192.168.1.200", "puerto": 554}, {"nombre": "B", "ip": "192.168.1.201", "puerto": 554}]
        eq = vpn.validar(config(sitio(equipos=dos)))["sitios"][0]["equipos"]
        self.assertEqual([e["puerto_vpn"] for e in eq], [554, 20001])
        # Se agrega uno ADELANTE: los que ya estaban conservan su puerto.
        eq = vpn.validar(config(sitio(equipos=[{"nombre": "C", "ip": "192.168.1.9", "puerto": 554}] + eq)))["sitios"][0]["equipos"]
        self.assertEqual([e["puerto_vpn"] for e in eq], [20002, 554, 20001])


class TestTunel(Base):
    def test_activar_crea_la_clave_y_no_la_expone(self):
        vpn.guardar(config(sitio()))
        self.assertEqual(self.win.servicio, "no")
        vpn.activar()
        self.assertEqual(self.win.servicio, "andando")
        self.assertIn(f"PrivateKey = {PRIVADA}", self.conf())
        self.assertIn(f"PublicKey = {LOCAL1}\nAllowedIPs = 10.201.0.11/32", self.conf())
        self.assertTrue(self.win.hubo("icacls.exe"))
        self.assertTrue(self.win.hubo("LactiaVPN-bloqueo"))
        self.assertNotIn(PRIVADA, json.dumps(vpn.estado()))
        self.assertNotIn(PRIVADA, " ".join(self.win.llamadas))
        self.assertFalse(self.win.hubo("dump"))
        with open(vpn.RUTA, encoding="utf-8") as f:
            self.assertNotIn(PRIVADA, f.read())

    def test_apagar_y_volver_a_activar_conserva_la_clave(self):
        vpn.activar()
        vpn.apagar()
        self.assertEqual(self.win.servicio, "no")
        vpn.activar()
        self.assertEqual(len(self.win.hubo("wg.exe genkey")), 1)

    def test_guardar_solo_reinicia_el_tunel_si_cambian_las_claves(self):
        vpn.guardar(config(sitio()))
        vpn.activar()
        antes = len(self.win.hubo("/installtunnelservice"))
        vpn.guardar(config(sitio(nombre="Otro nombre", equipos=[]), sitio(id=2, clave="")))
        self.assertEqual(len(self.win.hubo("/installtunnelservice")), antes)
        vpn.guardar(config(sitio(), sitio(id=2, clave=LOCAL2)))
        self.assertEqual(len(self.win.hubo("/installtunnelservice")), antes + 1)
        self.assertIn("AllowedIPs = 10.201.0.12/32", self.conf())
        self.assertEqual(vpn.cargar()["clave_publica"], PUBLICA)

    def test_si_lo_nuevo_no_arranca_vuelve_a_lo_anterior(self):
        vpn.guardar(config(sitio()))
        vpn.activar()
        self.win.rechaza = LOCAL2
        with self.assertRaises(vpn.ErrorVpn):
            vpn.guardar(config(sitio(clave=LOCAL2)))
        self.assertEqual(self.win.servicio, "andando")
        self.assertIn(LOCAL1, self.conf())
        self.assertEqual(vpn.cargar()["sitios"][0]["clave"], LOCAL1)

    def test_sin_permiso_o_sin_wireguard_no_toca_nada(self):
        for que in ("es_admin", "instalado"):
            with mock.patch.object(vpn, que, lambda: False), self.assertRaises(vpn.ErrorVpn):
                vpn.activar()
        self.assertEqual(self.win.llamadas, [])

    def test_toma_lo_cargado_con_el_script_anterior(self):
        os.makedirs(vpn.CARPETA)
        with open(vpn.CONF, "w", encoding="ascii", newline="") as f:
            f.write(f"[Interface]\r\nPrivateKey = {PRIVADA}\r\nAddress = 10.201.0.1/24\r\n\r\n# sitio 3\r\n[Peer]\r\n"
                    f"PublicKey = {LOCAL1}\r\nAllowedIPs = 10.201.0.13/32\r\n")
        vpn.activar()
        self.assertEqual([(s["id"], s["clave"]) for s in vpn.cargar()["sitios"]], [(3, LOCAL1)])
        self.assertIn(PRIVADA, self.conf())
        self.assertFalse(self.win.hubo("genkey"))

    def test_config_danada_no_se_pisa(self):
        with open(vpn.RUTA, "w", encoding="utf-8") as f:
            f.write("{roto")
        with self.assertRaises(vpn.ErrorVpn):
            vpn.guardar(config())
        with open(vpn.RUTA, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{roto")

    def test_conectado_segun_el_ultimo_saludo(self):
        vpn.guardar(config(sitio(), sitio(id=2, clave=LOCAL2), sitio(id=3, clave="")))
        vpn.activar()
        self.win.saludos = f"{LOCAL1}\t{int(time.time()) - 20}\n{LOCAL2}\t0\n"
        self.assertEqual([s["conectado"] for s in vpn.estado()["config"]["sitios"]], [True, False, None])
        self.win.saludos = f"{LOCAL1}\t{int(time.time()) - 600}\n"
        self.assertFalse(vpn.estado()["config"]["sitios"][0]["conectado"])


class TestMikrotik(Base):
    def test_pide_lo_que_falta(self):
        vpn.guardar(config(sitio()))
        with self.assertRaisesRegex(vpn.ErrorVpn, "activá"):
            vpn.mikrotik(1)
        vpn.activar()
        with self.assertRaisesRegex(vpn.ErrorVpn, "no está guardado"):
            vpn.mikrotik(9)
        vpn.guardar(config(sitio(), direccion=""))
        with self.assertRaisesRegex(vpn.ErrorVpn, "dirección"):
            vpn.mikrotik(1)

    def test_archivo(self):
        vpn.guardar(config(sitio(nombre='Peñón "x" $y; /system reset', equipos=[
            {"nombre": "Grabadora", "ip": "192.168.1.200", "puerto": 554},
            {"nombre": "Cámara 2", "ip": "192.168.1.201", "puerto": 554}])))
        vpn.activar()
        t = vpn.mikrotik(1)
        t.encode("ascii")
        self.assertNotIn(PRIVADA, t)
        self.assertIn(f'public-key="{PUBLICA}" endpoint-address=203.0.113.10 endpoint-port=13232', t)
        self.assertIn("dst-port=20001 action=dst-nat to-addresses=192.168.1.201 to-ports=554", t)
        self.assertIn("dst-address=192.168.1.201 protocol=tcp dst-port=554 action=accept", t)
        self.assertIn("de: Penon x y system reset", t)
        self.assertNotIn("nova", t.lower())
        self.assertEqual(t.count("{"), t.count("}"))
        self.assertEqual(t.count('"') % 2, 0)


class TestApi(Base):
    def setUp(self):
        super().setUp()
        self.cli = self.cliente("admin")

    def cliente(self, rol):
        c = app.app.test_client()
        if rol:
            with c.session_transaction() as s:
                s["rol"], s["usuario"] = rol, "x"
        return c

    def test_solo_el_administrador(self):
        for rol, codigo in ((None, 401), ("operario", 403)):
            c = self.cliente(rol)
            for ruta in ("/api/vpn", "/api/vpn/mikrotik/1"):
                self.assertEqual(c.get(ruta).status_code, codigo)
            for ruta in ("/api/vpn", "/api/vpn/activar", "/api/vpn/apagar", "/api/vpn/probar/1"):
                self.assertEqual(c.post(ruta, json={}).status_code, codigo)
        self.assertEqual(self.win.llamadas, [])

    def test_recorrido(self):
        r = self.cli.post("/api/vpn", json=config(sitio()))
        self.assertIn("apagada", r.get_json()["aviso"])
        self.assertEqual(self.cli.post("/api/vpn/probar/1").status_code, 400)
        r = self.cli.post("/api/vpn/activar")
        self.assertEqual((r.status_code, r.get_json()["servicio"]), (200, "andando"))
        self.assertEqual(r.get_json()["config"]["sitios"][0]["ip_vpn"], "10.201.0.11")
        with mock.patch.object(vpn, "_responde", return_value=True) as responde:
            r = self.cli.post("/api/vpn/probar/1").get_json()
        responde.assert_called_once_with("10.201.0.11", 554)
        self.assertTrue(r["equipos"][0]["responde"])
        self.assertEqual(self.cli.get("/api/vpn/mikrotik/1").get_json()["nombre"], "mikrotik-lactia-1.rsc")
        self.assertEqual(self.cli.post("/api/vpn/apagar").get_json()["servicio"], "no")

    def test_un_dato_malo_da_400_con_el_motivo(self):
        r = self.cli.post("/api/vpn", json=config(sitio(clave="x")))
        self.assertEqual(r.status_code, 400)
        self.assertIn("clave pública", r.get_json()["error"])
        self.assertEqual(self.cli.post("/api/vpn", data="x").status_code, 400)


if __name__ == "__main__":
    unittest.main()
