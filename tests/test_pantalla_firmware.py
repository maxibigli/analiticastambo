"""Actualización por WiFi de la pantalla táctil: qué archivo se acepta, qué se publica y qué contestan las rutas.

Todo contra una carpeta temporal y con imágenes inventadas: no necesita la placa ni el compilador.

    C:\\Python314\\python.exe -m unittest tests.test_pantalla_firmware -v
"""
import datetime
import hashlib
import io
import os
import struct
import tempfile
import unittest
import zlib
from unittest import mock

import app
import auth
import pantalla_firmware as pf

AHORA = datetime.datetime(2026, 11, 28, 15, 0, 0)
ELF_A, ELF_B = b"\xaa" * 32, b"\xbb" * 32
TUNEL = {"CF-Connecting-IP": "181.1.2.3"}


def imagen(proyecto="pantalla_lactia", chip=18, version="4de472b", fecha="Nov 28 2026", hora="14:02:19", elf=ELF_A,
           cuerpo=b"x" * 5000, firmada=True):
    """Una imagen de ESP32-P4 como la arma el compilador: cabecera, descripción de la app y sector de firma."""
    cabecera = bytearray(32)
    cabecera[0], cabecera[1] = 0xE9, 1
    struct.pack_into("<H", cabecera, 12, chip)
    desc = bytearray(256)
    struct.pack_into("<I", desc, 0, 0xABCD5432)
    for pos, texto, largo in ((16, version, 32), (48, proyecto, 32), (80, hora, 16), (96, fecha, 16), (112, "v5.5.5", 32)):
        desc[pos:pos + largo] = texto.encode().ljust(largo, b"\0")
    desc[144:176] = elf
    datos = bytes(cabecera) + bytes(desc) + cuerpo
    datos = datos.ljust((len(datos) + 4095) // 4096 * 4096, b"\xff")
    if firmada:
        bloque = bytearray(1216)
        bloque[0], bloque[1] = 0xE7, 0x02
        bloque[4:36] = hashlib.sha256(datos).digest()
        struct.pack_into("<I", bloque, 1196, zlib.crc32(bytes(bloque[:1196])))
        datos += bytes(bloque).ljust(4096, b"\xff")
    return datos


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.carpeta = os.path.join(self.dir.name, "pantalla_firmware")
        p = mock.patch.object(pf, "CARPETA", self.carpeta)
        p.start()
        self.addCleanup(p.stop)


class TestLeerImagen(Base):
    def rechaza(self, datos, texto):
        with self.assertRaises(pf.FirmwareError) as c:
            pf.leer_imagen(datos)
        self.assertIn(texto, str(c.exception))

    def test_una_imagen_buena(self):
        datos = imagen()
        self.assertEqual(pf.leer_imagen(datos), {"id": ELF_A.hex(), "version": "4de472b", "idf": "v5.5.5",
                                                 "compilado": "2026-11-28T14:02:19", "tamano": len(datos)})

    def test_una_fecha_que_no_se_entiende_queda_como_texto(self):
        self.assertEqual(pf.leer_imagen(imagen(fecha="hoy", hora=""))["compilado"], "hoy")

    def test_lo_que_no_es_el_programa_de_la_pantalla(self):
        self.rechaza(b"", "no es un programa")
        self.rechaza(b"PK\x03\x04" + b"0" * 9000, "no es un programa")
        self.rechaza(imagen()[:6000], "llegó cortado")
        self.rechaza(imagen()[:200], "no es un programa")
        self.rechaza(imagen(chip=9), "otro chip")
        self.rechaza(imagen(proyecto="hello_world"), "otro proyecto")
        sin_desc = bytearray(imagen())
        sin_desc[32:36] = b"\0\0\0\0"
        self.rechaza(bytes(sin_desc), "no es un programa")

    def test_sin_firmar_o_con_la_firma_rota(self):
        self.rechaza(imagen(firmada=False), "no está firmado")
        cambiado = bytearray(imagen())
        cambiado[600] ^= 1
        self.rechaza(bytes(cambiado), "dañado")
        bloque_roto = bytearray(imagen())
        bloque_roto[-4096 + 100] ^= 1
        self.rechaza(bytes(bloque_roto), "dañado")

    def test_no_entra_en_la_pantalla(self):
        self.rechaza(imagen(cuerpo=b"x" * pf.MAXIMO), "no entra")


class TestPublicar(Base):
    def test_publicar_guarda_el_archivo_y_lo_ofrece(self):
        datos = imagen()
        p = pf.publicar(datos, "maxi", AHORA)
        self.assertEqual((p["publicacion"], p["id"], p["quien"], p["cuando"], p["tamano"]),
                         ("20261128150000", ELF_A.hex(), "maxi", "2026-11-28T15:00:00", len(datos)))
        self.assertEqual(pf.publicado(), p)
        with open(pf.archivo_publicado("20261128150000"), "rb") as f:
            self.assertEqual(f.read(), datos)
        self.assertEqual(pf.oferta(), {"publicado": True, "id": ELF_A.hex(), "publicacion": "20261128150000",
                                       "version": "4de472b", "tamano": len(datos)})

    def test_dos_publicaciones_en_el_mismo_segundo_no_se_pisan_y_la_vieja_queda_guardada(self):
        uno = pf.publicar(imagen(), "maxi", AHORA)
        dos = pf.publicar(imagen(elf=ELF_B), "maxi", AHORA)
        self.assertNotEqual(uno["publicacion"], dos["publicacion"])
        self.assertTrue(dos["publicacion"].isdigit())
        self.assertEqual(len([n for n in os.listdir(self.carpeta) if n.endswith(".bin")]), 2)
        self.assertIsNone(pf.archivo_publicado(uno["publicacion"]))   # solo se entrega la vigente
        self.assertIsNotNone(pf.archivo_publicado(dos["publicacion"]))

    def test_un_archivo_malo_no_cambia_lo_publicado(self):
        bueno = pf.publicar(imagen(), "maxi", AHORA)
        with self.assertRaises(pf.FirmwareError):
            pf.publicar(imagen(firmada=False), "maxi", AHORA)
        self.assertEqual(pf.publicado(), bueno)

    def test_retirar_deja_de_ofrecer_sin_borrar(self):
        pf.publicar(imagen(), "maxi", AHORA)
        pf.retirar("maxi", AHORA)
        self.assertIsNone(pf.publicado())
        self.assertEqual(pf.oferta(), {"publicado": False})
        self.assertEqual(len([n for n in os.listdir(self.carpeta) if n.endswith(".bin")]), 1)

    def test_sin_nada_publicado_o_con_el_archivo_perdido(self):
        self.assertEqual(pf.oferta(), {"publicado": False})
        self.assertIsNone(pf.archivo_publicado("20261128150000"))
        pf.publicar(imagen(), "maxi", AHORA)
        os.rename(pf.archivo_publicado("20261128150000"), os.path.join(self.dir.name, "movido.bin"))
        self.assertIsNone(pf.publicado())

    def test_un_registro_roto_no_rompe(self):
        os.makedirs(self.carpeta)
        for texto in ("{", "[1]", '{"publicacion": "1"}'):
            with open(os.path.join(self.carpeta, "publicado.json"), "w", encoding="utf-8") as f:
                f.write(texto)
            self.assertIsNone(pf.publicado())


class TestConsultas(Base):
    DATOS = {"id": ELF_A.hex(), "version": "4de472b", "compilado": "Nov 28 2026 14:02:19", "rechazada": "", "en_prueba": "0"}

    def test_se_anota_la_ultima_consulta_de_la_pantalla(self):
        self.assertIsNone(pf.ultima_consulta())
        pf.anotar_consulta("192.168.1.50", self.DATOS, AHORA)
        self.assertEqual(pf.ultima_consulta(), {"cuando": "2026-11-28T15:00:00", "ip": "192.168.1.50", "id": ELF_A.hex(),
                                                "version": "4de472b", "compilado": "2026-11-28T14:02:19", "rechazada": "",
                                                "en_prueba": False})

    def test_lo_que_manda_la_red_se_recorta_y_se_limpia(self):
        pf.anotar_consulta("x" * 100, {"id": "<script>", "version": "v" * 500 + "\n", "compilado": "<b>",
                                       "rechazada": "12; rm", "en_prueba": "si"}, AHORA)
        c = pf.ultima_consulta()
        self.assertEqual((c["id"], c["rechazada"], c["en_prueba"]), ("", "", False))
        self.assertLessEqual(len(c["version"]), 40)
        self.assertLessEqual(len(c["ip"]), 45)
        self.assertNotIn("<", c["compilado"])

    def test_en_que_anda_la_instalacion(self):
        self.assertEqual(pf.estado_instalacion(None, None), "sin_publicar")
        p = pf.publicar(imagen(elf=ELF_B), "maxi", AHORA)
        consulta = lambda **c: dict({"id": ELF_A.hex(), "rechazada": "", "en_prueba": False}, **c)
        self.assertEqual(pf.estado_instalacion(p, None), "sin_consultas")
        self.assertEqual(pf.estado_instalacion(p, consulta(id="")), "sin_consultas")
        self.assertEqual(pf.estado_instalacion(p, consulta()), "pendiente")
        self.assertEqual(pf.estado_instalacion(p, consulta(rechazada=p["publicacion"])), "rechazada")
        self.assertEqual(pf.estado_instalacion(p, consulta(rechazada="20200101000000")), "pendiente")
        self.assertEqual(pf.estado_instalacion(p, consulta(id=ELF_B.hex(), en_prueba=True)), "probando")
        self.assertEqual(pf.estado_instalacion(p, consulta(id=ELF_B.hex())), "instalada")


class TestRutas(Base):
    def setUp(self):
        super().setUp()
        auth._intentos_fallidos.clear()
        self.admin = self.cliente("admin", "maxi")
        self.operario = self.cliente("operario", "pepe")
        self.pantalla = app.app.test_client()          # sin sesión, como la placa

    def cliente(self, rol, usuario):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["rol"], s["usuario"] = rol, usuario
        return c

    def subir(self, cliente, datos, nombre="pantalla_lactia.bin", **extra):
        return cliente.post("/api/pantalla/firmware", data={"archivo": (io.BytesIO(datos), nombre)},
                            content_type="multipart/form-data", **extra)

    def consultar(self, **extra):
        q = {"id": ELF_A.hex(), "version": "4de472b", "compilado": "Nov 28 2026 14:02:19", "rechazada": "", "en_prueba": "0"}
        return self.pantalla.get("/api/iot/pantalla/firmware", query_string=q, **extra)

    def test_la_pantalla_pregunta_sin_sesion_y_queda_anotada(self):
        r = self.consultar()
        self.assertEqual((r.status_code, r.get_json()), (200, {"publicado": False}))
        self.assertEqual(pf.ultima_consulta()["id"], ELF_A.hex())

    def test_publicar_y_bajar(self):
        datos = imagen(elf=ELF_B)
        r = self.subir(self.admin, datos)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["publicado"]["quien"], "maxi")
        oferta = self.consultar().get_json()
        self.assertEqual((oferta["publicado"], oferta["id"], oferta["tamano"]), (True, ELF_B.hex(), len(datos)))
        r = self.pantalla.get("/api/iot/pantalla/firmware/archivo", query_string={"publicacion": oferta["publicacion"]})
        self.assertEqual((r.status_code, r.data, r.mimetype), (200, datos, "application/octet-stream"))
        self.assertEqual(r.content_length, len(datos))
        r.close()

    def test_otra_publicacion_o_ninguna_no_entrega_nada(self):
        self.subir(self.admin, imagen())
        for pedido in ({"publicacion": "20200101000000"}, {"publicacion": "../usuarios.json"}, {}):
            r = self.pantalla.get("/api/iot/pantalla/firmware/archivo", query_string=pedido)
            self.assertEqual(r.status_code, 404, pedido)

    def test_desde_internet_no_se_puede_ni_preguntar_ni_bajar(self):
        self.subir(self.admin, imagen())
        self.assertEqual(self.consultar(headers=TUNEL).status_code, 403)
        self.assertIsNone(pf.ultima_consulta())
        r = self.pantalla.get("/api/iot/pantalla/firmware/archivo", headers=TUNEL,
                              query_string={"publicacion": pf.publicado()["publicacion"]})
        self.assertEqual(r.status_code, 403)

    def test_publicar_y_ver_el_estado_son_del_administrador(self):
        self.assertEqual(self.pantalla.get("/api/pantalla/firmware").status_code, 401)
        self.assertEqual(self.operario.get("/api/pantalla/firmware").status_code, 403)
        self.assertEqual(self.subir(self.pantalla, imagen()).status_code, 401)
        self.assertEqual(self.subir(self.operario, imagen()).status_code, 403)
        self.assertEqual(self.operario.post("/api/pantalla/firmware/retirar", json={}).status_code, 403)
        self.assertIsNone(pf.publicado())

    def test_un_administrador_puede_subir_desde_internet(self):
        self.assertEqual(self.subir(self.admin, imagen(), headers=TUNEL).status_code, 200)

    def test_errores_al_subir(self):
        r = self.subir(self.admin, imagen(firmada=False))
        self.assertEqual(r.status_code, 400)
        self.assertIn("firmado", r.get_json()["error"])
        r = self.admin.post("/api/pantalla/firmware", data={}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        r = self.subir(self.admin, b"0" * (pf.MAXIMO + 10))
        self.assertEqual(r.status_code, 400)
        self.assertIn("no entra", r.get_json()["error"])
        self.assertIsNone(pf.publicado())

    def test_estado_y_retirar(self):
        r = self.admin.get("/api/pantalla/firmware").get_json()
        self.assertEqual((r["publicado"], r["pantalla"], r["estado"]), (None, None, "sin_publicar"))
        self.subir(self.admin, imagen(elf=ELF_B))
        self.consultar()
        r = self.admin.get("/api/pantalla/firmware").get_json()
        self.assertEqual((r["publicado"]["id"], r["pantalla"]["id"], r["estado"]), (ELF_B.hex(), ELF_A.hex(), "pendiente"))
        self.assertIn("ahora", r)
        r = self.admin.post("/api/pantalla/firmware/retirar", json={})
        self.assertEqual((r.status_code, r.get_json()["estado"]), (200, "sin_publicar"))
        self.assertEqual(self.consultar().get_json(), {"publicado": False})

    def test_la_carpeta_no_se_sube_al_repositorio(self):
        raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(raiz, ".gitignore"), encoding="utf-8") as f:
            self.assertIn("pantalla_firmware/", f.read().split())


if __name__ == "__main__":
    unittest.main()
