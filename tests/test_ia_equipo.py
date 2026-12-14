"""La Jetson vista desde LactIA (`ia_equipo` y lo que guarda `ia_analiticas`): qué se acepta guardar, cómo se firman los pedidos, cómo
se le habla y qué se hace con lo que cuenta de sí misma.

Sin la Jetson de verdad: un servidor HTTP en 127.0.0.1 hace de Jetson, y calcula la firma con SU propio código (no con el de LactIA):
si los dos se ponen de acuerdo es porque el contrato lo dice, no porque comparten una función. El vector de firma de abajo es el mismo
que usa el motor de la Jetson en sus pruebas.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_equipo -v
"""
import hashlib
import hmac
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import ia_analiticas
import ia_equipo
from ia_equipo import ConfigEquipoError, ErrorDeEquipo

CLAVES = ia_analiticas.CLAVES

# El vector de firma que comparten los dos proyectos (el motor de la Jetson lo repite literal en sus pruebas).
VECTOR = {"llave": "bea6e44543e129f59f09fc4e028b627b725741567c9b411677308203bcdf4c3c", "momento": "1700000000",
          "nonce": "00112233445566778899aabbccddeeff", "metodo": "PUT", "ruta": "/api/v1/config?x=1", "cuerpo": b'{"version":3}',
          "firma": "75dbc466fd00abafd29b687a96adb9c7a2ff273775889f59ecfdb923fc5f32f5"}
VECTOR_GET = {"metodo": "GET", "ruta": "/api/v1/estado", "cuerpo": b"",
              "firma": "b5de21d637725292e37166af7abca291c62cc83d7263adcb8fe29a4593daea38"}


def firma_de_la_jetson(llave, momento, nonce, metodo, ruta, cuerpo):
    """Cómo calcula la firma el otro lado: escrito acá aparte, a propósito, sin llamar a `ia_equipo.firmar`."""
    texto = f"{momento}\n{nonce}\n{metodo}\n{ruta}\n{hashlib.sha256(cuerpo).hexdigest()}"
    return hmac.new(llave.encode("ascii"), texto.encode("utf-8"), hashlib.sha256).hexdigest()


def camara(**kw):
    base = {"id": "manga1", "nombre": "Manga de salida", "rol": "manga", "protocolo": "rtsp", "host": "192.168.1.60",
            "puerto": 554, "ruta": "/Streaming/Channels/101", "usuario": "admin", "activa": True, "fps": 10}
    base.update(kw)
    return base


# ---------------------------------------------------------------------------------------------------------------- direcciones
class LaDireccion(unittest.TestCase):
    def test_acepta_las_de_la_red_del_tambo_y_esta_misma_pc(self):
        for host in ("192.168.1.50", "10.0.0.5", "172.16.3.4", "172.31.255.254", "127.0.0.1"):
            self.assertEqual(ia_equipo.validar_host(host), host)

    def test_no_acepta_direcciones_de_internet_ni_reservadas(self):
        for host in ("8.8.8.8", "172.32.0.1", "172.15.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "255.255.255.255",
                     "224.0.0.1", "192.0.2.1", "240.0.0.1", "1.1.1.1"):
            with self.assertRaises(ConfigEquipoError, msg=host):
                ia_equipo.validar_host(host)

    def test_va_sola_sin_esquema_ni_puerto_ni_ruta_ni_credenciales(self):
        for host in ("http://192.168.1.5", "192.168.1.5:80", "192.168.1.5/algo", "user@192.168.1.5", "192.168.1.5?x=1", "[::1]", "::1",
                     "fe80::1", "192.168.1.5#x", "192.168.1.5\\x"):
            with self.assertRaises(ConfigEquipoError, msg=host):
                ia_equipo.validar_host(host)

    def test_vacia_no_texto_o_con_caracteres_raros_no_sirven(self):
        for host in ("", "   ", None, 5, [], "192.168.1 .5", "jet son", "jetsón", "192.168.1.5\r\nHost: x", "a" * 300):
            with self.assertRaises(ConfigEquipoError, msg=repr(host)):
                ia_equipo.validar_host(host)

    def test_un_nombre_se_normaliza_y_uno_malo_no_pasa(self):
        self.assertEqual(ia_equipo.validar_host("  Jetson-01.local "), "jetson-01.local")
        self.assertEqual(ia_equipo.validar_host("localhost"), "localhost")
        for host in ("123", "1.2.3", "-malo", "malo-", "a_b", "a..b", "x" * 64 + ".local", ".local"):
            with self.assertRaises(ConfigEquipoError, msg=host):
                ia_equipo.validar_host(host)

    def test_el_mensaje_nombra_lo_que_se_estaba_cargando(self):
        with self.assertRaises(ConfigEquipoError) as c:
            ia_equipo.validar_host("8.8.8.8", "La dirección de la cámara manga1")
        self.assertIn("La dirección de la cámara manga1", str(c.exception))

    def test_el_puerto(self):
        self.assertEqual(ia_equipo.validar_puerto(8780), 8780)
        self.assertEqual(ia_equipo.validar_puerto(" 8780 "), 8780)
        self.assertEqual(ia_equipo.validar_puerto(80.0), 80)
        self.assertEqual(ia_equipo.validar_puerto("", defecto=8780), 8780)
        self.assertEqual(ia_equipo.validar_puerto(None, defecto=554), 554)
        for malo in (0, 65536, -1, "ochenta", "80.5", 80.5, True, False, [], {}, "٨٠", "1e3", "0x50"):
            with self.assertRaises(ConfigEquipoError, msg=repr(malo)):
                ia_equipo.validar_puerto(malo, defecto=1)
        with self.assertRaises(ConfigEquipoError):
            ia_equipo.validar_puerto(None)

    def test_un_nombre_que_resuelve_afuera_de_la_red_del_tambo_no_se_usa(self):
        publica = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 80))]
        mezcla = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.5", 80)), (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 80))]
        local = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.5", 80))]
        with mock.patch.object(socket, "getaddrinfo", return_value=publica):
            with self.assertRaises(ErrorDeEquipo):
                ia_equipo.resolver("jetson.ejemplo.com", 80)
        with mock.patch.object(socket, "getaddrinfo", return_value=mezcla):        # UNA sola afuera alcanza para rechazarlo
            with self.assertRaises(ErrorDeEquipo):
                ia_equipo.resolver("jetson.ejemplo.com", 80)
        with mock.patch.object(socket, "getaddrinfo", return_value=local):
            self.assertEqual(ia_equipo.resolver("jetson.local", 80), "192.168.1.5")
        with mock.patch.object(socket, "getaddrinfo", side_effect=socket.gaierror):
            with self.assertRaises(ErrorDeEquipo) as c:
                ia_equipo.resolver("no-existe.local", 80)
            self.assertIn("no-existe.local", str(c.exception))
        with self.assertRaises(ErrorDeEquipo):
            ia_equipo.resolver("8.8.8.8", 80)                                      # una IP afuera tampoco, aunque se la salteen


# ---------------------------------------------------------------------------------------------------------------- cámaras
class LasCamaras(unittest.TestCase):
    def test_una_camara_completa_se_guarda_tal_cual(self):
        self.assertEqual(ia_equipo.validar_camara(camara()), camara())

    def test_lo_que_no_se_pone_toma_lo_de_fabrica(self):
        c = ia_equipo.validar_camara({"id": "c1", "nombre": "Una", "host": "192.168.1.60"})
        self.assertEqual((c["rol"], c["protocolo"], c["puerto"], c["ruta"], c["usuario"], c["activa"], c["fps"]),
                         ("otra", "rtsp", 554, "", "", True, 10))
        c = ia_equipo.validar_camara({"id": "c1", "nombre": "Una", "host": "192.168.1.60", "protocolo": "http", "puerto": ""})
        self.assertEqual(c["puerto"], 80)

    def test_cada_dato_se_valida(self):
        malos = [{"id": "Manga1"}, {"id": ""}, {"id": "a" * 25}, {"id": "-a"}, {"id": None}, {"nombre": ""}, {"nombre": "x" * 61},
                 {"nombre": "dos\nlíneas"}, {"rol": "techo"}, {"protocolo": "ftp"}, {"protocolo": "rtsp://x"}, {"host": "8.8.8.8"},
                 {"host": ""}, {"puerto": 0}, {"ruta": "sin-barra"}, {"ruta": "/a b"}, {"ruta": "/a://b"}, {"ruta": "/" + "a" * 250},
                 {"usuario": "con espacio"}, {"usuario": "x" * 61}, {"usuario": "a:b"}, {"activa": "si"}, {"activa": 1},
                 {"fps": 0}, {"fps": 31}, {"fps": 2.5}, {"fps": True}, {"fps": "10"}]
        for cambio in malos:
            with self.assertRaises(ConfigEquipoError, msg=repr(cambio)):
                ia_equipo.validar_camara(camara(**cambio))

    def test_una_contrasena_en_la_camara_se_rechaza_diciendo_que_no_se_guarda(self):
        for campo in ("clave", "password", "contrasena", "Contraseña", "pwd", "token", "api_key"):
            with self.assertRaises(ConfigEquipoError, msg=campo) as c:
                ia_equipo.validar_camara(camara(**{campo: "secreta123"}))
            self.assertIn("no la guarda", str(c.exception))
            self.assertNotIn("secreta123", str(c.exception))

    def test_otro_dato_de_mas_tambien_se_rechaza_pero_al_leer_el_archivo_se_ignora(self):
        with self.assertRaises(ConfigEquipoError):
            ia_equipo.validar_camara(camara(resolucion="4k"))
        self.assertEqual(ia_equipo.validar_camara(camara(resolucion="4k"), estricto=False), camara())

    def test_la_contrasena_no_pasa_ni_al_leer_el_archivo(self):
        c = ia_equipo.validar_camara(camara(clave="secreta123"), estricto=False)
        self.assertNotIn("clave", c)
        self.assertNotIn("secreta123", json.dumps(c))

    def test_la_lista(self):
        self.assertEqual(ia_equipo.validar_camaras([]), [])
        dos = [camara(), camara(id="entrada1", nombre="Entrada")]
        self.assertEqual([c["id"] for c in ia_equipo.validar_camaras(dos)], ["manga1", "entrada1"])
        with self.assertRaises(ConfigEquipoError) as c:
            ia_equipo.validar_camaras([camara(), camara(nombre="Otra")])
        self.assertIn("manga1", str(c.exception))
        with self.assertRaises(ConfigEquipoError):
            ia_equipo.validar_camaras([camara(id=f"c{i}") for i in range(ia_equipo.MAX_CAMARAS + 1)])
        for malo in ({}, "x", None, [5], [None], ["manga1"]):
            with self.assertRaises(ConfigEquipoError, msg=repr(malo)):
                ia_equipo.validar_camaras(malo)

    def test_la_contrasena_para_mandar(self):
        self.assertEqual(ia_equipo.validar_clave_de_camara("p4ss con espacios y ñ"), "p4ss con espacios y ñ")
        self.assertEqual(ia_equipo.validar_clave_de_camara(" con espacios en los bordes "), " con espacios en los bordes ")
        for mala in ("", None, 5, "x" * 129, "dos\nlíneas", "tab\taqui", "nul\x00", "del\x7f", [], {}):
            with self.assertRaises(ConfigEquipoError, msg=repr(mala)):
                ia_equipo.validar_clave_de_camara(mala)


# ---------------------------------------------------------------------------------------------------------------- procesos
class LosProcesos(unittest.TestCase):
    def setUp(self):
        self.camaras = ia_equipo.validar_camaras([camara(), camara(id="entrada1", nombre="Entrada")])

    def test_de_fabrica(self):
        p = ia_equipo.validar_procesos({"renguera": {}}, self.camaras, CLAVES)
        self.assertEqual(p, {"renguera": {"camara": None, "identificacion": "delpro", "puertas": [], "desfase_s": None}})

    def test_todo_cargado(self):
        p = ia_equipo.validar_procesos({"renguera": {"camara": "manga1", "identificacion": "ninguna", "puertas": [2, 1, 2],
                                                      "desfase_s": 12.5}}, self.camaras, CLAVES)
        self.assertEqual(p["renguera"], {"camara": "manga1", "identificacion": "ninguna", "puertas": [1, 2], "desfase_s": 12.5})

    def test_vacio_vuelve_a_lo_de_fabrica(self):
        p = ia_equipo.validar_procesos({"renguera": {"camara": "", "identificacion": None, "puertas": None, "desfase_s": ""}},
                                       self.camaras, CLAVES)
        self.assertEqual(p["renguera"], ia_equipo.proceso_de_fabrica())

    def test_lo_malo(self):
        malos = [{"camara": "no-existe"}, {"camara": 5}, {"identificacion": "rfid"}, {"puertas": [0]}, {"puertas": [10]},
                 {"puertas": ["1"]}, {"puertas": [True]}, {"puertas": 1}, {"puertas": list(range(1, 11))}, {"desfase_s": 601},
                 {"desfase_s": "5"}, {"desfase_s": True}, {"desfase_s": float("nan")}, {"camara": "manga1", "otra_cosa": 1}]
        for cambio in malos:
            with self.assertRaises(ConfigEquipoError, msg=repr(cambio)):
                ia_equipo.validar_procesos({"renguera": cambio}, self.camaras, CLAVES)
        for crudo in ({"inexistente": {}}, {"renguera": 5}, {"renguera": None}, [], "x", None):
            with self.assertRaises(ConfigEquipoError, msg=repr(crudo)):
                ia_equipo.validar_procesos(crudo, self.camaras, CLAVES)

    def test_al_leer_el_archivo_un_dato_de_mas_se_ignora(self):
        p = ia_equipo.validar_procesos({"renguera": {"camara": "manga1", "algo_nuevo": 1}}, self.camaras, CLAVES, estricto=False)
        self.assertEqual(p["renguera"]["camara"], "manga1")
        self.assertNotIn("algo_nuevo", p["renguera"])


# ---------------------------------------------------------------------------------------------------------------- combinar
class LosCambios(unittest.TestCase):
    def setUp(self):
        self.vacio = ia_equipo.vacio()

    def test_una_jetson_sin_nada_cargado(self):
        self.assertEqual(self.vacio, {"host": "", "puerto": 8780, "camaras": [], "procesos": {}, "version": 0})

    def test_la_direccion_sola_no_sube_la_version_porque_no_viaja_a_la_jetson(self):
        n = ia_equipo.combinar(self.vacio, {"host": "192.168.1.50", "puerto": 8780}, CLAVES)
        self.assertEqual((n["host"], n["puerto"], n["version"]), ("192.168.1.50", 8780, 0))

    def test_cambiar_las_camaras_o_los_procesos_sube_la_version_una_vez(self):
        n1 = ia_equipo.combinar(self.vacio, {"camaras": [camara()]}, CLAVES)
        self.assertEqual(n1["version"], 1)
        n2 = ia_equipo.combinar(n1, {"camaras": [camara()]}, CLAVES)                  # lo mismo: no cambia nada
        self.assertEqual(n2["version"], 1)
        n3 = ia_equipo.combinar(n2, {"procesos": {"renguera": {"camara": "manga1"}}}, CLAVES)
        self.assertEqual(n3["version"], 2)
        n4 = ia_equipo.combinar(n3, {"camaras": [camara(fps=15)]}, CLAVES)
        self.assertEqual((n4["version"], n4["camaras"][0]["fps"]), (3, 15))

    def test_un_host_vacio_lo_borra(self):
        n = ia_equipo.combinar(self.vacio, {"host": "192.168.1.50"}, CLAVES)
        self.assertEqual(ia_equipo.combinar(n, {"host": ""}, CLAVES)["host"], "")
        self.assertEqual(ia_equipo.combinar(n, {"host": None}, CLAVES)["host"], "")

    def test_lo_que_no_se_nombra_se_conserva(self):
        n = ia_equipo.combinar(self.vacio, {"host": "192.168.1.50", "puerto": 9000, "camaras": [camara()],
                                            "procesos": {"renguera": {"camara": "manga1"}}}, CLAVES)
        m = ia_equipo.combinar(n, {"host": "192.168.1.51"}, CLAVES)
        self.assertEqual((m["puerto"], m["camaras"], m["procesos"], m["version"]), (9000, n["camaras"], n["procesos"], n["version"]))

    def test_sacar_una_camara_deja_sin_camara_al_analisis_que_la_miraba(self):
        n = ia_equipo.combinar(self.vacio, {"camaras": [camara()], "procesos": {"renguera": {"camara": "manga1"}}}, CLAVES)
        m = ia_equipo.combinar(n, {"camaras": []}, CLAVES)
        self.assertIsNone(m["procesos"]["renguera"]["camara"])
        self.assertGreater(m["version"], n["version"])

    def test_apuntar_un_analisis_a_una_camara_que_no_esta_es_error_y_no_cambia_nada(self):
        with self.assertRaises(ConfigEquipoError):
            ia_equipo.combinar(self.vacio, {"procesos": {"renguera": {"camara": "manga1"}}}, CLAVES)

    def test_lo_que_no_se_sabe_guardar_se_rechaza_con_su_nombre(self):
        for cambios in ({"clave": "x"}, {"version": 9}, {"camaras": [camara(clave="x")]}, 5, [], None):
            with self.assertRaises(ConfigEquipoError, msg=repr(cambios)):
                ia_equipo.combinar(self.vacio, cambios, CLAVES)

    def test_el_documento_para_la_jetson_no_lleva_direccion_ni_contrasenas(self):
        n = ia_equipo.combinar(self.vacio, {"host": "192.168.1.50", "puerto": 9000, "camaras": [camara()],
                                            "procesos": {"renguera": {"camara": "manga1"}}}, CLAVES)
        doc = ia_equipo.documento(n)
        self.assertEqual(set(doc), {"version", "camaras", "procesos"})
        self.assertNotIn("192.168.1.50", json.dumps(doc))
        self.assertEqual(doc["camaras"][0]["host"], "192.168.1.60")                     # la de la CÁMARA sí: la Jetson la necesita

    def test_validar_guardado_lee_lo_que_se_escribio(self):
        n = ia_equipo.combinar(self.vacio, {"host": "192.168.1.50", "camaras": [camara()],
                                            "procesos": {"renguera": {"camara": "manga1", "puertas": [1]}}}, CLAVES)
        self.assertEqual(ia_equipo.validar_guardado(json.loads(json.dumps(n)), CLAVES), n)

    def test_validar_guardado_con_basura(self):
        for malo in (None, [], "x", 5, {"host": "8.8.8.8"}, {"camaras": "x"}, {"version": -1}, {"version": True}, {"version": "1"},
                     {"puerto": 0}, {"procesos": {"renguera": {"camara": "x"}}}):
            with self.assertRaises(ConfigEquipoError, msg=repr(malo)):
                ia_equipo.validar_guardado(malo, CLAVES)


# ---------------------------------------------------------------------------------------------------------------- firma
class LaFirma(unittest.TestCase):
    def test_el_vector_compartido_con_el_motor(self):
        v = VECTOR
        c = ia_equipo.firmar(v["llave"], v["metodo"], v["ruta"], v["cuerpo"], ahora=int(v["momento"]), nonce=v["nonce"])
        self.assertEqual(c, {"X-Lactia-Momento": v["momento"], "X-Lactia-Nonce": v["nonce"], "X-Lactia-Firma": v["firma"]})
        g = ia_equipo.firmar(v["llave"], "get", VECTOR_GET["ruta"], b"", ahora=int(v["momento"]), nonce=v["nonce"])
        self.assertEqual(g["X-Lactia-Firma"], VECTOR_GET["firma"])

    def test_coincide_con_el_calculo_independiente(self):
        c = ia_equipo.firmar("ab" * 32, "POST", "/api/v1/camaras/manga1/probar", b"{}", ahora=1700000123, nonce="n" * 16)
        self.assertEqual(c["X-Lactia-Firma"], firma_de_la_jetson("ab" * 32, "1700000123", "n" * 16, "POST", "/api/v1/camaras/manga1/probar", b"{}"))

    def test_cualquier_cambio_cambia_la_firma(self):
        v = VECTOR
        base = ia_equipo.firmar(v["llave"], v["metodo"], v["ruta"], v["cuerpo"], ahora=1, nonce="n")["X-Lactia-Firma"]
        otras = [ia_equipo.firmar("0" * 64, v["metodo"], v["ruta"], v["cuerpo"], ahora=1, nonce="n"),
                 ia_equipo.firmar(v["llave"], "POST", v["ruta"], v["cuerpo"], ahora=1, nonce="n"),
                 ia_equipo.firmar(v["llave"], v["metodo"], "/api/v1/otra", v["cuerpo"], ahora=1, nonce="n"),
                 ia_equipo.firmar(v["llave"], v["metodo"], v["ruta"] + "&y=2", v["cuerpo"], ahora=1, nonce="n"),
                 ia_equipo.firmar(v["llave"], v["metodo"], v["ruta"], b'{"version":4}', ahora=1, nonce="n"),
                 ia_equipo.firmar(v["llave"], v["metodo"], v["ruta"], v["cuerpo"], ahora=2, nonce="n"),
                 ia_equipo.firmar(v["llave"], v["metodo"], v["ruta"], v["cuerpo"], ahora=1, nonce="m")]
        for otra in otras:
            self.assertNotEqual(otra["X-Lactia-Firma"], base)

    def test_cada_pedido_lleva_un_numero_de_un_solo_uso(self):
        nonces = {ia_equipo.firmar("a" * 64, "GET", "/x")["X-Lactia-Nonce"] for _ in range(50)}
        self.assertEqual(len(nonces), 50)
        self.assertTrue(all(len(n) == 32 and set(n) <= set("0123456789abcdef") for n in nonces))

    def test_usa_la_hora_de_ahora_si_no_se_le_da_otra(self):
        antes = int(time.time())
        momento = int(ia_equipo.firmar("a" * 64, "GET", "/x")["X-Lactia-Momento"])
        self.assertTrue(antes <= momento <= int(time.time()) + 1)


# ---------------------------------------------------------------------------------------------------------------- la Jetson de mentira
class Jetson:
    """Un servidor HTTP en 127.0.0.1 que contesta como la Jetson y revisa la firma con su propio cálculo."""

    def __init__(self, llave=None, respuestas=None):
        self.llave = llave
        self.respuestas = respuestas or {}              # (método, ruta sin query) → (código, tipo, cuerpo, demora)
        self.recibidos = []
        self.firmas_buenas = []
        jetson = self

        class Manejador(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def _atender(self):
                largo = int(self.headers.get("Content-Length") or 0)
                cuerpo = self.rfile.read(largo) if largo else b""
                firma = firma_de_la_jetson(jetson.llave or "", self.headers.get("X-Lactia-Momento", ""), self.headers.get("X-Lactia-Nonce", ""),
                                           self.command, self.path, cuerpo)
                buena = hmac.compare_digest(firma, self.headers.get("X-Lactia-Firma", ""))
                jetson.recibidos.append({"metodo": self.command, "ruta": self.path, "cuerpo": cuerpo, "cabeceras": dict(self.headers)})
                jetson.firmas_buenas.append(buena)
                clave = (self.command, self.path.split("?")[0])
                codigo, tipo, datos, demora = jetson.respuestas.get(clave, (200, "application/json", b'{"ok":true}', 0))
                if not buena:
                    codigo, tipo, datos, demora = 403, "application/json", b'{"error":"firma mala"}', 0
                if demora:
                    time.sleep(demora)
                try:
                    self.send_response(codigo)
                    self.send_header("Content-Type", tipo)
                    self.send_header("Content-Length", str(len(datos)))
                    self.end_headers()
                    self.wfile.write(datos)
                except OSError:
                    pass

            do_GET = do_POST = do_PUT = _atender

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.servidor.daemon_threads = True
        self.puerto = self.servidor.server_address[1]
        self.hilo = threading.Thread(target=self.servidor.serve_forever, daemon=True)

    def __enter__(self):
        self.hilo.start()
        return self

    def __exit__(self, *a):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.hilo.join(timeout=5)

    @property
    def datos(self):
        return {"host": "127.0.0.1", "puerto": self.puerto}


class HablarleALaJetson(unittest.TestCase):
    LLAVE = hashlib.sha256(b"la-clave-del-tambo").hexdigest()

    def test_un_pedido_firmado_llega_y_la_jetson_lo_reconoce(self):
        with Jetson(self.LLAVE, {("GET", "/api/v1/estado"): (200, "application/json; charset=utf-8", b'{"motor":{"version":"1"}}', 0)}) as j:
            r = ia_equipo.llamar(j.datos, self.LLAVE, "GET", "/api/v1/estado?a=1")
        self.assertEqual((r.codigo, r.datos, r.tipo), (200, {"motor": {"version": "1"}}, "application/json"))
        self.assertEqual(len(j.recibidos), 1)
        self.assertEqual(j.firmas_buenas, [True])
        self.assertEqual(j.recibidos[0]["ruta"], "/api/v1/estado?a=1")
        self.assertEqual(j.recibidos[0]["cuerpo"], b"")

    def test_con_cuerpo_viaja_como_json_compacto_y_la_firma_lo_cubre(self):
        with Jetson(self.LLAVE) as j:
            r = ia_equipo.llamar(j.datos, self.LLAVE, "PUT", "/api/v1/config", {"version": 3, "nombre": "Cámara ñ"})
        self.assertEqual(r.codigo, 200)
        self.assertEqual(j.firmas_buenas, [True])
        self.assertEqual(j.recibidos[0]["cuerpo"], '{"version":3,"nombre":"Cámara ñ"}'.encode("utf-8"))
        self.assertTrue(j.recibidos[0]["cabeceras"]["Content-Type"].startswith("application/json"))

    def test_con_otra_llave_la_jetson_lo_rechaza_con_403_y_no_es_una_excepcion(self):
        with Jetson(self.LLAVE) as j:
            r = ia_equipo.llamar(j.datos, "0" * 64, "GET", "/api/v1/estado")
        self.assertEqual(r.codigo, 403)
        self.assertIn("no es la actual", ia_equipo.explicar_error(r))

    def test_la_llave_no_viaja(self):
        with Jetson(self.LLAVE) as j:
            ia_equipo.llamar(j.datos, self.LLAVE, "PUT", "/api/v1/config", {"x": 1})
        visto = json.dumps({k: v for k, v in j.recibidos[0]["cabeceras"].items()}) + j.recibidos[0]["ruta"] + j.recibidos[0]["cuerpo"].decode()
        self.assertNotIn(self.LLAVE, visto)

    def test_no_sigue_redirecciones(self):
        with Jetson(self.LLAVE, {("GET", "/api/v1/estado"): (302, "text/html", b"", 0)}) as j:
            r = ia_equipo.llamar(j.datos, self.LLAVE, "GET", "/api/v1/estado")
        self.assertEqual(r.codigo, 302)
        self.assertEqual(len(j.recibidos), 1)
        self.assertIn("302", ia_equipo.explicar_error(r))

    def test_sin_direccion_o_sin_clave_ni_intenta(self):
        with self.assertRaises(ErrorDeEquipo) as c:
            ia_equipo.llamar({"host": "", "puerto": 8780}, self.LLAVE, "GET", "/x")
        self.assertIn("dirección", str(c.exception))
        with self.assertRaises(ErrorDeEquipo) as c:
            ia_equipo.llamar({"host": "127.0.0.1", "puerto": 8780}, None, "GET", "/x")
        self.assertIn("clave", str(c.exception))

    def test_nadie_escuchando(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
        s.close()
        with self.assertRaises(ErrorDeEquipo) as c:
            ia_equipo.llamar({"host": "127.0.0.1", "puerto": puerto}, self.LLAVE, "GET", "/x", timeout=8)
        self.assertIn("rechazó la conexión", str(c.exception))
        self.assertIn(f"127.0.0.1:{puerto}", str(c.exception))

    def test_si_no_contesta_a_tiempo(self):
        with Jetson(self.LLAVE, {("GET", "/lento"): (200, "application/json", b"{}", 3)}) as j:
            t = time.monotonic()
            with self.assertRaises(ErrorDeEquipo) as c:
                ia_equipo.llamar(j.datos, self.LLAVE, "GET", "/lento", timeout=0.5)
            self.assertLess(time.monotonic() - t, 2.5)
        self.assertIn("a tiempo", str(c.exception))

    def test_una_respuesta_enorme_no_se_lee_entera(self):
        with Jetson(self.LLAVE, {("GET", "/grande"): (200, "application/json", b"{" + b" " * 500_000 + b"}", 0)}) as j:
            with self.assertRaises(ErrorDeEquipo) as c:
                ia_equipo.llamar(j.datos, self.LLAVE, "GET", "/grande", max_bytes=100_000)
        self.assertIn("demasiado grande", str(c.exception))

    def test_lo_que_no_es_un_objeto_json_no_da_datos_pero_si_el_codigo(self):
        casos = {"lista": (b"[1,2]", "application/json"), "roto": (b"{no es json", "application/json"),
                 "html": (b"<html>hola</html>", "text/html"), "anidado": (b"[" * 100_000, "application/json"),
                 "texto": (b'{"a":1}', "text/plain")}
        for nombre, (cuerpo, tipo) in casos.items():
            with Jetson(self.LLAVE, {("GET", "/x"): (200, tipo, cuerpo, 0)}) as j:
                r = ia_equipo.llamar(j.datos, self.LLAVE, "GET", "/x")
            self.assertEqual(r.codigo, 200, nombre)
            self.assertIsNone(r.datos, nombre)

    def test_una_foto_vuelve_como_bytes(self):
        jpeg = b"\xff\xd8\xff\xe0" + b"x" * 100
        with Jetson(self.LLAVE, {("GET", "/foto"): (200, "image/jpeg", jpeg, 0)}) as j:
            r = ia_equipo.llamar(j.datos, self.LLAVE, "GET", "/foto", max_bytes=ia_equipo.MAX_FOTO_BYTES)
        self.assertEqual((r.cuerpo, r.tipo, r.datos), (jpeg, "image/jpeg", None))
        self.assertTrue(ia_equipo.foto_valida(r.cuerpo, r.tipo))

    def test_las_explicaciones_de_cada_error(self):
        resp = lambda codigo, datos=None: ia_equipo.RespuestaEquipo(codigo, datos, b"", "application/json")
        self.assertIn("LACTIA_CLAVE", ia_equipo.explicar_error(resp(403)))
        self.assertIn("LACTIA_CLAVE", ia_equipo.explicar_error(resp(401)))
        self.assertEqual(ia_equipo.explicar_error(resp(503, {"error": "Falta la clave"})), "Falta la clave")
        self.assertIn("versión vieja", ia_equipo.explicar_error(resp(404)))
        self.assertIn("esperar", ia_equipo.explicar_error(resp(429)))
        self.assertIn("500", ia_equipo.explicar_error(resp(500)))
        self.assertEqual(ia_equipo.explicar_error(resp(400, {"error": "La cámara   x\n no sirve"})), "La cámara x no sirve")
        self.assertIn("418", ia_equipo.explicar_error(resp(418)))
        largo = ia_equipo.explicar_error(resp(400, {"error": "x" * 1000}))
        self.assertLessEqual(len(largo), 300)


# ---------------------------------------------------------------------------------------------------------------- lo que cuenta la Jetson
class LoQueCuentaLaJetson(unittest.TestCase):
    def test_vacio_o_basura_da_el_esqueleto_sin_romper(self):
        for crudo in (None, [], "x", 5, {}, {"motor": 5, "sistema": [], "lactia": "x", "camaras": {}, "procesos": [], "config": None}):
            e = ia_equipo.limpiar_estado(crudo)
            self.assertEqual(set(e), {"motor", "sistema", "lactia", "camaras", "procesos", "config"})
            self.assertEqual((e["camaras"], e["procesos"]), ([], {}))
            self.assertIsNone(e["motor"]["version"])
            self.assertFalse(e["sistema"]["ffmpeg"])

    def test_lo_normal_pasa(self):
        e = ia_equipo.limpiar_estado({
            "motor": {"version": "0.2.0", "equipo": "jetson-1", "tambo": "ponderosa", "inicio": "2026-12-13T22:40:00", "hora": "2026-12-13T23:00:00-03:00"},
            "sistema": {"host": "lactia-vision-01", "so": "Ubuntu 24.04", "kernel": "6.8", "jetpack": "7.2.2", "modo_energia": "MAXN_SUPER",
                        "encendido_hace_s": 900, "temperatura_c": 51.234, "memoria_total_mb": 7600, "memoria_libre_mb": 5000,
                        "disco_total_gb": 233, "disco_libre_gb": 200, "ffmpeg": True, "captura": "opencv"},
            "lactia": {"cola": {"pendiente": 3, "enviado": 10, "rechazado": 0, "cuarentena": 0}, "ultimo_envio_ok": "2026-12-13T22:59:00",
                       "reloj_desfase_s": -2, "analiticas": {"renguera": True, "celo": False},
                       "problemas": [{"clave": "config", "desde": "2026-12-13T22:00:00", "mensaje": "LactIA no contesta"}]},
            "camaras": [{"id": "manga1", "estado": "ok", "detalle": "", "ultima_prueba": "2026-12-13T22:58:00", "ancho": 1920, "alto": 1080,
                         "tiene_clave": True}],
            "procesos": {"renguera": {"estado": "esperando_modelo", "detalle": "Falta el modelo"}},
            "config": {"version": 3, "aplicada": "2026-12-13T22:50:00"}})
        self.assertEqual(e["sistema"]["temperatura_c"], 51.2)
        self.assertEqual(e["sistema"]["captura"], "opencv")
        self.assertEqual(e["lactia"]["cola"]["pendiente"], 3)
        self.assertEqual(e["lactia"]["analiticas"], {"renguera": True, "celo": False})
        self.assertEqual(e["camaras"][0]["ancho"], 1920)
        self.assertTrue(e["camaras"][0]["tiene_clave"])
        self.assertEqual(e["procesos"]["renguera"]["estado"], "esperando_modelo")
        self.assertEqual(e["config"]["version"], 3)

    def test_lo_que_no_esta_en_la_lista_se_descarta_y_todo_se_recorta(self):
        e = ia_equipo.limpiar_estado({
            "motor": {"version": "<script>alert(1)</script>" * 20, "secreto": "x", "clave": "SECRETA"},
            "sistema": {"temperatura_c": 1e9, "memoria_libre_mb": -5, "disco_libre_gb": "mucho", "ffmpeg": "si", "root": "/etc/shadow"},
            "lactia": {"cola": {"pendiente": True, "otra": 5}, "problemas": [{"mensaje": "a" * 1000}, {"mensaje": 5}, "x", None] + [{"mensaje": "m"}] * 20},
            "camaras": [{"id": "a" * 100, "estado": "b" * 100, "clave": "SECRETA", "url": "rtsp://u:p@h/x"}] * 20 + [5, None, {"id": 3}],
            "procesos": {"x" * 100: {"estado": "ok"}, "renguera": {"estado": "e" * 100, "detalle": "d" * 1000}, "otro": 5}})
        texto = json.dumps(e)
        for prohibido in ("SECRETA", "/etc/shadow", "rtsp://", "secreto"):
            self.assertNotIn(prohibido, texto)
        self.assertLessEqual(len(e["motor"]["version"]), 30)
        self.assertEqual(len(e["lactia"]["problemas"]), 10)
        self.assertLessEqual(len(e["lactia"]["problemas"][0]["mensaje"]), 300)
        self.assertIsNone(e["sistema"]["temperatura_c"])
        self.assertIsNone(e["sistema"]["memoria_libre_mb"])
        self.assertIsNone(e["sistema"]["disco_libre_gb"])
        self.assertFalse(e["sistema"]["ffmpeg"])
        self.assertIsNone(e["sistema"]["captura"])
        self.assertEqual(e["lactia"]["cola"], {"pendiente": None})
        self.assertEqual(len(e["camaras"]), ia_equipo.MAX_CAMARAS)
        self.assertLessEqual(len(e["camaras"][0]["id"]), 24)
        self.assertEqual(set(e["procesos"]), {"renguera"})
        self.assertLessEqual(len(e["procesos"]["renguera"]["detalle"]), 200)

    def test_con_que_motor_se_abren_las_camaras_solo_pasa_lo_conocido(self):
        for motor, esperado in (("ffmpeg", "ffmpeg"), ("opencv", "opencv"), (None, None), ("gstreamer", None), ("<b>x</b>", None), (5, None),
                                (["opencv"], None), ("", None)):
            self.assertEqual(ia_equipo.limpiar_estado({"sistema": {"captura": motor}})["sistema"]["captura"], esperado, repr(motor))
        self.assertIsNone(ia_equipo.limpiar_estado({"sistema": {}})["sistema"]["captura"])

    def test_la_prueba_de_una_camara(self):
        self.assertEqual(ia_equipo.limpiar_prueba_de_camara({"ok": True, "ms": 340, "ancho": 1920, "alto": 1080, "motivo": None, "x": 1}),
                         {"ok": True, "ms": 340, "ancho": 1920, "alto": 1080, "motivo": None})
        p = ia_equipo.limpiar_prueba_de_camara({"ok": "si", "ms": "x", "motivo": "m" * 1000})
        self.assertFalse(p["ok"])
        self.assertIsNone(p["ms"])
        self.assertEqual(len(p["motivo"]), 300)
        self.assertEqual(ia_equipo.limpiar_prueba_de_camara(None)["ok"], False)

    def test_foto_valida_solo_si_es_un_jpeg_de_verdad(self):
        jpeg = b"\xff\xd8\xff\xdb" + b"0" * 50
        self.assertTrue(ia_equipo.foto_valida(jpeg, "image/jpeg"))
        self.assertFalse(ia_equipo.foto_valida(jpeg, "text/html"))
        self.assertFalse(ia_equipo.foto_valida(b"<html>", "image/jpeg"))
        self.assertFalse(ia_equipo.foto_valida(b"\x89PNG\r\n\x1a\n", "image/jpeg"))
        self.assertFalse(ia_equipo.foto_valida(b"", "image/jpeg"))
        self.assertFalse(ia_equipo.foto_valida(jpeg + b"0" * ia_equipo.MAX_FOTO_BYTES, "image/jpeg"))


# ---------------------------------------------------------------------------------------------------------------- lo guardado
class LoGuardado(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "ia_config.json")

    def contenido(self) -> str:
        with open(self.ruta, encoding="utf-8") as f:
            return f.read()

    def test_sin_nada_guardado(self):
        self.assertEqual(ia_analiticas.jetson_de("ponderosa", self.ruta), (ia_equipo.vacio(), None))
        self.assertIsNone(ia_analiticas.clave_de_control("ponderosa", self.ruta))

    def test_guardar_y_leer(self):
        n = ia_analiticas.guardar_jetson("ponderosa", {"host": "192.168.1.50", "camaras": [camara()],
                                                        "procesos": {"renguera": {"camara": "manga1"}}}, self.ruta)
        self.assertEqual(ia_analiticas.jetson_de("ponderosa", self.ruta), (n, None))
        self.assertEqual(n["version"], 1)
        self.assertEqual(ia_analiticas.jetson_de("lamartina_local", self.ruta)[0], ia_equipo.vacio())     # cada tambo, lo suyo

    def test_no_se_pisa_lo_demas_ni_se_pierde_al_guardarlo(self):
        ia_analiticas.guardar("ponderosa", {"renguera": {"habilitada": True, "parametros": {"dias": 5}}}, self.ruta)
        clave = ia_analiticas.clave_nueva("ponderosa", self.ruta)
        ia_analiticas.guardar_jetson("ponderosa", {"host": "192.168.1.50"}, self.ruta)
        ia_analiticas.guardar("ponderosa", {"renguera": {"parametros": {"dias": 6}}}, self.ruta)           # guardar análisis conserva la Jetson
        self.assertEqual(ia_analiticas.jetson_de("ponderosa", self.ruta)[0]["host"], "192.168.1.50")
        ia_analiticas.clave_nueva("ponderosa", self.ruta)                                                  # y generar la clave también
        self.assertEqual(ia_analiticas.jetson_de("ponderosa", self.ruta)[0]["host"], "192.168.1.50")
        config, problema = ia_analiticas.leer("ponderosa", self.ruta)
        self.assertIsNone(problema)
        self.assertEqual(config["analiticas"]["renguera"]["parametros"]["dias"], 6)
        self.assertTrue(config["equipo"]["con_clave"])
        self.assertNotIn("jetson", config)                                                                  # no sale por la pantalla de análisis
        self.assertNotEqual(clave, "")

    def test_la_llave_de_firma_es_el_hash_de_la_clave_del_tambo_y_cambia_con_ella(self):
        clave = ia_analiticas.clave_nueva("ponderosa", self.ruta)
        llave = ia_analiticas.clave_de_control("ponderosa", self.ruta)
        self.assertEqual(llave, hashlib.sha256(clave.encode("utf-8")).hexdigest())          # lo mismo que calcula la Jetson de su LACTIA_CLAVE
        clave2 = ia_analiticas.clave_nueva("ponderosa", self.ruta)
        self.assertNotEqual(ia_analiticas.clave_de_control("ponderosa", self.ruta), llave)
        self.assertEqual(ia_analiticas.clave_de_control("ponderosa", self.ruta), hashlib.sha256(clave2.encode("utf-8")).hexdigest())
        self.assertIsNone(ia_analiticas.clave_de_control("san_jose", self.ruta))

    def test_un_dato_invalido_no_se_guarda_y_dice_por_que(self):
        ia_analiticas.guardar_jetson("ponderosa", {"host": "192.168.1.50"}, self.ruta)
        antes = self.contenido()
        with self.assertRaises(ia_analiticas.ConfigError) as c:
            ia_analiticas.guardar_jetson("ponderosa", {"host": "8.8.8.8"}, self.ruta)
        self.assertIn("red del tambo", str(c.exception))
        with self.assertRaises(ia_analiticas.ConfigError):
            ia_analiticas.guardar_jetson("ponderosa", {"camaras": [camara(clave="x")]}, self.ruta)
        self.assertEqual(self.contenido(), antes)

    def test_una_contrasena_de_camara_no_queda_en_el_archivo(self):
        try:
            ia_analiticas.guardar_jetson("ponderosa", {"camaras": [camara(password="secreta123")]}, self.ruta)
        except ia_analiticas.ConfigError:
            pass
        ia_analiticas.guardar_jetson("ponderosa", {"camaras": [camara()]}, self.ruta)
        self.assertNotIn("secreta123", self.contenido())

    def test_el_archivo_danado_no_se_pisa(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            f.write("{esto no es json")
        valor, problema = ia_analiticas.jetson_de("ponderosa", self.ruta)
        self.assertEqual(valor, ia_equipo.vacio())
        self.assertIn("no se guarda nada", problema)
        self.assertIsNone(ia_analiticas.clave_de_control("ponderosa", self.ruta))
        with self.assertRaises(ia_analiticas.ArchivoDanado):
            ia_analiticas.guardar_jetson("ponderosa", {"host": "192.168.1.50"}, self.ruta)
        self.assertEqual(self.contenido(), "{esto no es json")

    def test_una_jetson_guardada_con_basura_hace_que_el_archivo_figure_danado_no_vacio(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({"ponderosa": {"jetson": {"host": "8.8.8.8"}}}, f)
        self.assertIn("no es válido", ia_analiticas.jetson_de("ponderosa", self.ruta)[1])


if __name__ == "__main__":
    unittest.main()
