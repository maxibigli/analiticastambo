"""Las rutas con las que LactIA ve y controla la Jetson del tambo (⚙ Configuración › 🧠 IA › Equipo de visión).

La Jetson es un servidor HTTP de mentira en 127.0.0.1 (`tests.test_ia_equipo.Jetson`), que revisa la firma con su propio cálculo. La
configuración va a una carpeta temporal y `app` se importa sin arrancar sus hilos.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_equipo_api -v
"""
import hashlib
import json
import os
import socket
import unittest
from unittest import mock

import app
import rutas
import ia_analiticas
import ia_equipo
import tambos
from tests.test_ia_api import Base, OTRO, TAMBO
from tests.test_ia_equipo import Jetson, camara

EQUIPO = "/api/ia/equipo"
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-de-mentira" * 20


def llave_de(clave: str) -> str:
    return hashlib.sha256(clave.encode("utf-8")).hexdigest()


class BaseEquipo(Base):
    def guardar(self, tambo=TAMBO, **cambios):
        r = self.admin.post(f"{EQUIPO}?tambo={tambo}", json={"cambios": cambios})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def pedir(self, metodo, ruta, cuerpo=None, tambo=TAMBO, cliente=None):
        c = cliente or self.admin
        return getattr(c, metodo)(f"{EQUIPO}{ruta}?tambo={tambo}", **({"json": cuerpo} if cuerpo is not None else {}))

    def con_jetson(self, respuestas=None, con_camara=True):
        """Genera la clave, levanta una Jetson de mentira que la conoce y la deja cargada en LactIA. Devuelve (Jetson, clave)."""
        clave = self.clave()
        jetson = Jetson(llave_de(clave), respuestas)
        jetson.__enter__()
        self.addCleanup(jetson.__exit__, None, None, None)
        cambios = {"host": jetson.datos["host"], "puerto": jetson.puerto}
        if con_camara:
            cambios.update(camaras=[camara()], procesos={"renguera": {"camara": "manga1"}})
        self.guardar(**cambios)
        return jetson, clave


# ---------------------------------------------------------------------------------------------------------------- permisos
class QuienPuede(BaseEquipo):
    PEDIDOS = (("get", "", None), ("post", "", {"cambios": {}}), ("post", "/probar", None), ("post", "/aplicar", None),
               ("post", "/camaras/manga1/probar", None), ("get", "/camaras/manga1/foto", None),
               ("post", "/camaras/manga1/clave", {"clave": "x"}))

    def test_sin_sesion_es_401(self):
        for metodo, ruta, cuerpo in self.PEDIDOS:
            with self.subTest(ruta=ruta, metodo=metodo):
                self.assertEqual(self.pedir(metodo, ruta, cuerpo, cliente=self.publico).status_code, 401)

    def test_el_operario_y_el_del_checklist_no_pueden(self):
        for cliente in (self.operario, self.checklist):
            for metodo, ruta, cuerpo in self.PEDIDOS:
                with self.subTest(ruta=ruta, metodo=metodo):
                    self.assertEqual(self.pedir(metodo, ruta, cuerpo, cliente=cliente).status_code, 403)
        self.assertFalse(os.path.exists(ia_analiticas.RUTA))

    def test_el_administrador_de_otro_tambo_no_toca_este(self):
        ajeno = self.cliente("admin", [OTRO])
        for metodo, ruta, cuerpo in self.PEDIDOS:
            with self.subTest(ruta=ruta, metodo=metodo):
                self.assertEqual(self.pedir(metodo, ruta, cuerpo, cliente=ajeno).status_code, 403)
        self.assertFalse(os.path.exists(ia_analiticas.RUTA))
        self.assertEqual(self.pedir("get", "", cliente=self.cliente("admin", [TAMBO])).status_code, 200)

    def test_un_tambo_borrado_corta_con_403(self):
        tambos.marcar_borrado(OTRO, "dueno")
        self.assertEqual(self.pedir("get", "", tambo=OTRO).status_code, 403)
        self.assertEqual(self.pedir("post", "/probar", tambo=OTRO).status_code, 403)

    def test_ninguna_ruta_nueva_es_publica(self):
        reglas = [r.rule for r in app.app.url_map.iter_rules() if r.rule.startswith(EQUIPO)]
        self.assertGreaterEqual(len(reglas), 7)
        for regla in reglas:
            self.assertNotIn(regla, app._RUTAS_PUBLICAS)
            self.assertFalse(regla.startswith("/api/ia/ingreso/"))


# ---------------------------------------------------------------------------------------------------------------- lo guardado
class LoGuardado(BaseEquipo):
    def test_sin_nada_cargado(self):
        r = self.pedir("get", "")
        v = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual((v["tambo"], v["con_clave"], v["problema"]), (TAMBO, False, None))
        self.assertEqual(v["jetson"], {"host": "", "puerto": 8780, "camaras": [], "procesos": {}, "version": 0})
        self.assertEqual([x["clave"] for x in v["catalogo"]["roles"]], ["manga", "entrada", "apartadora", "otra"])
        self.assertEqual([x["clave"] for x in v["catalogo"]["analiticas"]], ["renguera", "score_corporal", "peso"])        # solo los disponibles
        self.assertEqual(v["catalogo"]["puerto_de_fabrica"], 8780)
        self.assertEqual(r.headers["Cache-Control"], "no-store")

    def test_guarda_la_direccion_las_camaras_y_lo_que_mira_cada_analisis(self):
        v = self.guardar(host="192.168.1.50", puerto=8780, camaras=[camara()],
                         procesos={"renguera": {"camara": "manga1", "puertas": [2, 1]}})
        j = v["jetson"]
        self.assertEqual((j["host"], j["puerto"], j["version"]), ("192.168.1.50", 8780, 1))
        self.assertEqual(j["camaras"], [camara()])
        self.assertEqual(j["procesos"]["renguera"], {"camara": "manga1", "identificacion": "delpro", "puertas": [1, 2], "desfase_s": None})
        self.assertEqual(self.pedir("get", "").get_json()["jetson"], j)

    def test_lo_malo_es_400_con_el_motivo_y_no_guarda_nada(self):
        self.guardar(host="192.168.1.50")
        antes = self.pedir("get", "").get_json()["jetson"]
        for cambios in ({"host": "8.8.8.8"}, {"host": "http://192.168.1.5"}, {"puerto": 70000}, {"camaras": [camara(host="1.1.1.1")]},
                        {"camaras": "x"}, {"procesos": {"renguera": {"camara": "no-esta"}}}, {"clave": "x"}, {"version": 9}):
            r = self.admin.post(f"{EQUIPO}?tambo={TAMBO}", json={"cambios": cambios})
            self.assertEqual(r.status_code, 400, cambios)
            self.assertTrue(r.get_json()["error"], cambios)
        self.assertEqual(self.pedir("get", "").get_json()["jetson"], antes)

    def test_una_contrasena_de_camara_se_rechaza_y_no_queda_en_ningun_archivo(self):
        r = self.admin.post(f"{EQUIPO}?tambo={TAMBO}", json={"cambios": {"camaras": [camara(clave="secreta-123")]}})
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("secreta-123", json.dumps(r.get_json()))
        self.guardar(camaras=[camara()])
        for nombre in os.listdir(self.carpeta):
            with open(os.path.join(self.carpeta, nombre), "rb") as f:
                self.assertNotIn(b"secreta-123", f.read(), nombre)

    def test_sin_cuerpo_json_es_400(self):
        self.assertEqual(self.admin.post(f"{EQUIPO}?tambo={TAMBO}").status_code, 400)
        self.assertEqual(self.admin.post(f"{EQUIPO}?tambo={TAMBO}", data="{}", content_type="text/plain").status_code, 400)
        self.assertEqual(self.admin.post(f"{EQUIPO}?tambo={TAMBO}", json=[1]).status_code, 400)

    def test_un_archivo_danado_no_se_pisa_y_se_dice(self):
        with open(ia_analiticas.RUTA, "w", encoding="utf-8") as f:
            f.write("{roto")
        r = self.pedir("get", "")
        self.assertEqual(r.status_code, 200)
        self.assertIn("no se guarda nada", r.get_json()["problema"])
        r = self.admin.post(f"{EQUIPO}?tambo={TAMBO}", json={"cambios": {"host": "192.168.1.50"}})
        self.assertEqual(r.status_code, 409)
        with open(ia_analiticas.RUTA, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{roto")
        self.assertEqual(self.pedir("post", "/probar").status_code, 409)

    def test_cada_tambo_tiene_su_jetson(self):
        self.guardar(host="192.168.1.10")
        self.guardar(tambo=OTRO, host="192.168.1.20")
        self.assertEqual(self.pedir("get", "").get_json()["jetson"]["host"], "192.168.1.10")
        self.assertEqual(self.pedir("get", "", tambo=OTRO).get_json()["jetson"]["host"], "192.168.1.20")

    def test_la_pantalla_no_recibe_la_clave_ni_su_hash(self):
        clave = self.clave()
        self.guardar(host="192.168.1.10")
        texto = self.pedir("get", "").get_data(as_text=True)
        self.assertNotIn(clave, texto)
        self.assertNotIn(llave_de(clave), texto)
        self.assertTrue(self.pedir("get", "").get_json()["con_clave"])

    def test_guardar_los_analisis_o_generar_otra_clave_no_borra_la_jetson(self):
        self.guardar(host="192.168.1.10", camaras=[camara()])
        self.encender()
        self.clave()
        j = self.pedir("get", "").get_json()["jetson"]
        self.assertEqual((j["host"], len(j["camaras"])), ("192.168.1.10", 1))


# ---------------------------------------------------------------------------------------------------------------- probar la conexión
ESTADO = {"motor": {"version": "0.2.0", "equipo": "jetson-1", "tambo": "lamartina_local"},
          "sistema": {"host": "lactia-vision-01", "temperatura_c": 51.2, "ffmpeg": True},
          "lactia": {"cola": {"pendiente": 0}, "analiticas": {"renguera": True}, "problemas": []},
          "camaras": [{"id": "manga1", "estado": "ok", "tiene_clave": True}],
          "procesos": {"renguera": {"estado": "esperando_modelo", "detalle": "Falta el modelo"}},
          "config": {"version": 1, "aplicada": "2026-12-13T22:50:00"}}


def estado_con(version, **extra):
    return {**ESTADO, "config": {"version": version, "aplicada": "2026-12-13T22:50:00"}, **extra}


def como_json(obj, codigo=200):
    return (codigo, "application/json", json.dumps(obj).encode("utf-8"), 0)


class ProbarLaConexion(BaseEquipo):
    def test_sin_direccion_o_sin_clave_es_400_y_dice_que_falta(self):
        r = self.pedir("post", "/probar")
        self.assertEqual(r.status_code, 400)
        self.assertIn("dirección", r.get_json()["error"])
        self.guardar(host="192.168.1.10")
        r = self.pedir("post", "/probar")
        self.assertEqual(r.status_code, 400)
        self.assertIn("clave", r.get_json()["error"])

    def test_conectada(self):
        jetson, clave = self.con_jetson({("GET", "/api/v1/estado"): como_json(estado_con(1))})
        r = self.pedir("post", "/probar")
        v = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(v["conectado"] and v["alcanzable"])
        self.assertFalse(v["pendiente"])
        self.assertEqual(v["version_guardada"], 1)
        self.assertEqual(v["estado"]["motor"]["version"], "0.2.0")
        self.assertEqual(v["estado"]["camaras"][0]["id"], "manga1")
        self.assertEqual(v["estado"]["procesos"]["renguera"]["estado"], "esperando_modelo")
        self.assertIsInstance(v["ms"], int)
        self.assertEqual(jetson.firmas_buenas, [True])
        self.assertEqual((jetson.recibidos[0]["metodo"], jetson.recibidos[0]["ruta"]), ("GET", "/api/v1/estado"))

    def test_hay_cambios_sin_aplicar_si_la_version_de_la_jetson_no_es_la_guardada(self):
        self.con_jetson({("GET", "/api/v1/estado"): como_json(estado_con(0))})
        self.assertTrue(self.pedir("post", "/probar").get_json()["pendiente"])
        sin_version = {**ESTADO, "config": {}}
        self.con_jetson({("GET", "/api/v1/estado"): como_json(sin_version)})
        self.assertTrue(self.pedir("post", "/probar").get_json()["pendiente"])

    def test_el_estado_se_vuelve_a_armar_campo_por_campo(self):
        hostil = {**ESTADO, "motor": {"version": "<img src=x onerror=alert(1)>", "clave": "SECRETA"}, "extra": {"x": 1},
                  "camaras": [{"id": "manga1", "url": "rtsp://u:p@h/x", "estado": "ok"}]}
        self.con_jetson({("GET", "/api/v1/estado"): como_json(hostil)})
        texto = self.pedir("post", "/probar").get_data(as_text=True)
        self.assertNotIn("SECRETA", texto)
        self.assertNotIn("rtsp://", texto)
        self.assertNotIn('"extra"', texto)

    def test_la_jetson_apagada_no_es_un_error_del_pedido(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
        s.close()
        self.clave()
        self.guardar(host="127.0.0.1", puerto=puerto)
        with mock.patch.object(rutas.ia, "_IA_EQUIPO_TIMEOUT_S", 8.0):
            r = self.pedir("post", "/probar")
        v = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertFalse(v["conectado"])
        self.assertFalse(v["alcanzable"])
        self.assertIn("rechazó la conexión", v["error"])

    def test_si_no_contesta_a_tiempo(self):
        self.con_jetson({("GET", "/api/v1/estado"): (200, "application/json", b"{}", 3)})
        with mock.patch.object(rutas.ia, "_IA_EQUIPO_TIMEOUT_S", 0.4):
            v = self.pedir("post", "/probar").get_json()
        self.assertFalse(v["conectado"])
        self.assertIn("a tiempo", v["error"])

    def test_una_jetson_con_otra_clave_se_ve_como_tal(self):
        jetson, clave = self.con_jetson()
        jetson.llave = llave_de("la-clave-vieja-que-todavia-tiene-la-jetson")
        v = self.pedir("post", "/probar").get_json()
        self.assertFalse(v["conectado"])
        self.assertTrue(v["alcanzable"])
        self.assertIn("LACTIA_CLAVE", v["error"])

    def test_generar_otra_clave_deja_afuera_a_la_jetson_hasta_que_la_cargue(self):
        jetson, clave = self.con_jetson({("GET", "/api/v1/estado"): como_json(estado_con(1))})
        self.assertTrue(self.pedir("post", "/probar").get_json()["conectado"])
        self.clave()                                              # otra clave: la Jetson sigue con la vieja
        self.assertFalse(self.pedir("post", "/probar").get_json()["conectado"])

    def test_algo_que_contesta_pero_no_es_la_jetson(self):
        self.con_jetson({("GET", "/api/v1/estado"): (200, "text/html", b"<html>router</html>", 0)})
        v = self.pedir("post", "/probar").get_json()
        self.assertFalse(v["conectado"])
        self.assertTrue(v["alcanzable"])
        self.assertIn("dirección", v["error"])

    def test_un_nombre_que_apunta_a_internet_no_se_usa(self):
        self.clave()
        self.guardar(host="jetson.ejemplo.com")
        publica = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 8780))]
        with mock.patch("socket.getaddrinfo", return_value=publica):
            v = self.pedir("post", "/probar").get_json()
        self.assertFalse(v["conectado"])
        self.assertIn("fuera de la red del tambo", v["error"])


# ---------------------------------------------------------------------------------------------------------------- aplicar y las cámaras
class AplicarYLasCamaras(BaseEquipo):
    def test_aplicar_manda_el_documento_sin_direccion_ni_contrasenas_y_firmado(self):
        jetson, clave = self.con_jetson()
        r = self.pedir("post", "/aplicar")
        self.assertEqual((r.status_code, r.get_json()), (200, {"ok": True, "version": 1}))
        pedido = jetson.recibidos[-1]
        self.assertEqual((pedido["metodo"], pedido["ruta"]), ("PUT", "/api/v1/config"))
        self.assertEqual(jetson.firmas_buenas[-1], True)
        doc = json.loads(pedido["cuerpo"])
        self.assertEqual(set(doc), {"version", "camaras", "procesos"})
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["camaras"], [camara()])
        self.assertEqual(doc["procesos"]["renguera"]["camara"], "manga1")
        self.assertNotIn(str(jetson.puerto), pedido["cuerpo"].decode())

    def test_si_la_jetson_lo_rechaza_se_ve_el_motivo(self):
        self.con_jetson({("PUT", "/api/v1/config"): como_json({"error": "La cámara manga1: la dirección no sirve"}, 400)})
        r = self.pedir("post", "/aplicar")
        self.assertEqual(r.status_code, 502)
        self.assertIn("La cámara manga1: la dirección no sirve", r.get_json()["error"])

    def test_aplicar_sin_la_jetson_andando(self):
        self.clave()
        self.guardar(host="127.0.0.1", puerto=1)
        r = self.pedir("post", "/aplicar")
        self.assertEqual(r.status_code, 502)
        self.assertTrue(r.get_json()["error"])

    def test_una_jetson_que_dice_ok_falso_no_cuenta_como_aplicada(self):
        self.con_jetson({("PUT", "/api/v1/config"): como_json({"ok": False})})
        self.assertEqual(self.pedir("post", "/aplicar").status_code, 502)

    def test_probar_una_camara(self):
        jetson, _ = self.con_jetson({("POST", "/api/v1/camaras/manga1/probar"):
                                     como_json({"ok": True, "ms": 420, "ancho": 1920, "alto": 1080, "extra": "x"})})
        r = self.pedir("post", "/camaras/manga1/probar")
        self.assertEqual((r.status_code, r.get_json()), (200, {"ok": True, "ms": 420, "ancho": 1920, "alto": 1080, "motivo": None}))
        self.assertEqual(jetson.recibidos[-1]["ruta"], "/api/v1/camaras/manga1/probar")
        self.assertTrue(jetson.firmas_buenas[-1])

    def test_una_camara_que_no_anda_se_cuenta_con_su_motivo(self):
        self.con_jetson({("POST", "/api/v1/camaras/manga1/probar"):
                         como_json({"ok": False, "ms": 5000, "motivo": "La cámara no contestó (¿está encendida?)"})})
        v = self.pedir("post", "/camaras/manga1/probar").get_json()
        self.assertFalse(v["ok"])
        self.assertIn("no contestó", v["motivo"])

    def test_probar_una_camara_que_no_esta_en_la_lista(self):
        self.con_jetson()
        self.assertEqual(self.pedir("post", "/camaras/otra/probar").status_code, 404)
        for malo in ("MANGA1", "a" * 30, "con espacio", "-x"):
            self.assertEqual(self.pedir("post", f"/camaras/{malo}/probar").status_code, 400, malo)

    def test_la_foto_pasa_solo_si_es_un_jpeg(self):
        jetson, _ = self.con_jetson({("GET", "/api/v1/camaras/manga1/foto"): (200, "image/jpeg", JPEG, 0)})
        r = self.pedir("get", "/camaras/manga1/foto")
        self.assertEqual((r.status_code, r.mimetype, r.get_data()), (200, "image/jpeg", JPEG))
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", r.headers["Content-Security-Policy"])
        self.assertTrue(jetson.firmas_buenas[-1])

    def test_una_foto_que_no_es_una_imagen_no_pasa_aunque_diga_serlo(self):
        for cuerpo, tipo in ((b"<script>alert(1)</script>", "image/jpeg"), (JPEG, "text/html"), (b"", "image/jpeg")):
            self.con_jetson({("GET", "/api/v1/camaras/manga1/foto"): (200, tipo, cuerpo, 0)})
            r = self.pedir("get", "/camaras/manga1/foto")
            self.assertEqual(r.status_code, 502, (cuerpo, tipo))
            self.assertTrue(r.is_json)

    def test_si_la_jetson_no_puede_sacar_la_foto_se_dice_por_que(self):
        self.con_jetson({("GET", "/api/v1/camaras/manga1/foto"): como_json({"error": "La cámara no contestó"}, 502)})
        r = self.pedir("get", "/camaras/manga1/foto")
        self.assertEqual(r.status_code, 502)
        self.assertIn("La cámara no contestó", r.get_json()["error"])

    def test_una_foto_enorme_no_se_lee(self):
        self.con_jetson({("GET", "/api/v1/camaras/manga1/foto"): (200, "image/jpeg", JPEG + b"0" * (ia_equipo.MAX_FOTO_BYTES + 10), 0)})
        r = self.pedir("get", "/camaras/manga1/foto")
        self.assertEqual(r.status_code, 502)
        self.assertIn("demasiado grande", r.get_json()["error"])

    def test_la_contrasena_de_una_camara_va_a_la_jetson_y_no_queda_en_lactia(self):
        jetson, clave = self.con_jetson()
        r = self.pedir("post", "/camaras/manga1/clave", {"clave": "m1-contra-secreta"})
        self.assertEqual((r.status_code, r.get_json()), (200, {"ok": True}))
        self.assertNotIn("m1-contra-secreta", r.get_data(as_text=True))
        pedido = jetson.recibidos[-1]
        self.assertEqual((pedido["metodo"], pedido["ruta"]), ("PUT", "/api/v1/camaras/manga1/clave"))
        self.assertEqual(json.loads(pedido["cuerpo"]), {"clave": "m1-contra-secreta"})
        self.assertTrue(jetson.firmas_buenas[-1])
        for nombre in os.listdir(self.carpeta):                        # ni en la configuración ni en las copias ni en los eventos
            with open(os.path.join(self.carpeta, nombre), "rb") as f:
                self.assertNotIn(b"m1-contra-secreta", f.read(), nombre)
        self.assertNotIn("m1-contra-secreta", json.dumps(self.pedir("get", "").get_json()))

    def test_una_contrasena_mala_no_llega_a_la_jetson(self):
        jetson, _ = self.con_jetson()
        enviados = len(jetson.recibidos)
        for mala in ("", None, 5, "x" * 200, "dos\nlíneas", [], {}):
            r = self.pedir("post", "/camaras/manga1/clave", {"clave": mala})
            self.assertEqual(r.status_code, 400, repr(mala))
        self.assertEqual(self.pedir("post", "/camaras/otra/clave", {"clave": "x"}).status_code, 404)
        self.assertEqual(self.pedir("post", "/camaras/manga1/clave").status_code, 400)
        self.assertEqual(len(jetson.recibidos), enviados)

    def test_si_la_jetson_no_guarda_la_contrasena_se_dice(self):
        self.con_jetson({("PUT", "/api/v1/camaras/manga1/clave"): como_json({"error": "No se pudo escribir el archivo"}, 500)})
        r = self.pedir("post", "/camaras/manga1/clave", {"clave": "zz-contra-9137"})
        self.assertEqual(r.status_code, 502)
        self.assertIn("No se pudo escribir", r.get_json()["error"])
        self.assertNotIn("zz-contra-9137", r.get_data(as_text=True))

    def test_nada_de_esto_se_anota_en_los_eventos_ni_cambia_los_contactos(self):
        self.con_jetson({("GET", "/api/v1/estado"): como_json(estado_con(1))})
        self.pedir("post", "/probar")
        self.assertIsNone(self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_json()["contacto"])


if __name__ == "__main__":
    unittest.main()
