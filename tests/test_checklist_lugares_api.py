"""Lugares con etiqueta del check-list: las rutas y las pantallas (03/12/2026).

Contra una base y una carpeta de fotos temporales, sin red. `app` se importa sin arrancar sus hilos (en la PC de
desarrollo el tambo por defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_checklist_lugares_api -v
"""
import pagina_web
import datetime
import io
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import checklist

HOY = datetime.date.today().isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        for parche in (mock.patch.object(checklist, "_DB_PATH", os.path.join(carpeta.name, "checklist.db")),
                       mock.patch.object(checklist, "DIR_FOTOS", os.path.join(carpeta.name, "fotos")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(app, "_max_sesiones", lambda tambo: 3),
                       mock.patch.dict(os.environ, {"LACTIA_URL_PUBLICA": "https://tambo.ejemplo.invalid/"})):
            parche.start()
            self.addCleanup(parche.stop)
        self.admin = self.cliente("admin", "maxi")
        self.operario = self.cliente("operario", "pepe")
        self.anonimo = app.app.test_client()
        self.n = 0

    def cliente(self, rol, usuario):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["rol"], s["usuario"] = rol, usuario
        return c

    def crear(self, nombre="Sala de vacío"):
        r = self.admin.post("/api/checklist/lugares", json={"nombre": nombre})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def codigo(self, lugar):
        return lugar["url"].rsplit("/", 1)[1]

    def visitar(self, lugar, cliente=None, fotos=1, **datos):
        self.n += 1
        carga = {"codigo": self.codigo(lugar), "fecha": HOY, "tomada_en": f"{HOY}T08:10:00", "estado": "ok",
                 "respuestas": [], "offline_id": f"v{self.n}", **datos}
        cuerpo = {"datos": json.dumps(carga)}
        for k in range(fotos):
            cuerpo[f"foto_{k}"] = (io.BytesIO(b"\xff\xd8foto%d" % k), "foto.jpg", "image/jpeg")
        return (cliente or self.operario).post("/api/checklist/visita", data=cuerpo,
                                               content_type="multipart/form-data")


class TestAlta(Base):
    def test_al_crear_un_lugar_ya_vienen_su_enlace_y_su_qr(self):
        lugar = self.crear()
        self.assertRegex(lugar["url"], r"^https://tambo\.ejemplo\.invalid/checklist/p/[\w-]{10,}$")
        self.assertTrue(lugar["qr"].startswith("<svg "))
        lista = self.admin.get("/api/checklist/lugares").get_json()["lugares"]
        self.assertEqual([(x["nombre"], x["url"], x["qr"]) for x in lista], [(lugar["nombre"], lugar["url"], lugar["qr"])])

    def test_renombrar_y_dar_de_baja(self):
        lugar = self.crear("Bomba")
        r = self.admin.post(f"/api/checklist/lugares/{lugar['id']}", json={"nombre": "Bomba de vacío"})
        self.assertEqual((r.get_json()["nombre"], r.get_json()["url"]), ("Bomba de vacío", lugar["url"]))
        r = self.admin.post(f"/api/checklist/lugares/{lugar['id']}", json={"activo": False})
        self.assertFalse(r.get_json()["activo"])
        self.assertEqual(self.admin.post("/api/checklist/lugares/999", json={"activo": True}).status_code, 400)
        self.assertEqual(self.admin.post("/api/checklist/lugares", json={"nombre": " "}).status_code, 400)

    def test_solo_el_admin_maneja_los_lugares(self):
        lugar = self.crear()
        self.assertEqual(self.operario.get("/api/checklist/lugares").status_code, 403)
        self.assertEqual(self.operario.post("/api/checklist/lugares", json={"nombre": "x"}).status_code, 403)
        self.assertEqual(self.operario.post(f"/api/checklist/lugares/{lugar['id']}", json={}).status_code, 403)
        self.assertEqual(self.operario.get("/checklist/etiquetas").status_code, 403)

    def test_la_hoja_de_etiquetas_trae_el_nombre_y_el_qr_de_cada_lugar_activo(self):
        bomba, usher, vieja = self.crear("Bomba"), self.crear("Usher <norte>"), self.crear("Vieja")
        self.admin.post(f"/api/checklist/lugares/{vieja['id']}", json={"activo": False})
        hoja = self.admin.get("/checklist/etiquetas").get_data(as_text=True)
        for parte in ("Bomba", "Usher &lt;norte&gt;", bomba["url"], usher["url"]):
            self.assertIn(parte, hoja)
        self.assertNotIn(vieja["url"], hoja)
        self.assertEqual(hoja.count('class="segno"'), 2)
        una = self.admin.get(f"/checklist/etiquetas?lugar={usher['id']}").get_data(as_text=True)
        self.assertIn(usher["url"], una)
        self.assertNotIn(bomba["url"], una)

    def test_sin_la_libreria_de_qr_se_dice_que_hacer(self):
        lugar = self.crear()
        with mock.patch.object(checklist, "qr_svg", side_effect=RuntimeError("Falta instalar segno")):
            r = self.admin.get("/api/checklist/lugares")
        self.assertEqual(r.status_code, 200)               # la lista se ve igual, con el enlace
        d = r.get_json()
        self.assertEqual((d["lugares"][0]["url"], d["lugares"][0]["qr"]), (lugar["url"], None))
        self.assertIn("segno", d["aviso_qr"])


class TestEscanear(Base):
    def test_sin_sesion_se_pide_entrar_y_se_vuelve_a_la_etiqueta(self):
        lugar = self.crear()
        ruta = "/checklist/p/" + self.codigo(lugar)
        r = self.anonimo.get(ruta)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        with mock.patch.object(app.auth, "verificar", return_value="operario"):
            r = self.anonimo.post(r.headers["Location"], data={"usuario": "x", "password": "y"})
        self.assertEqual(r.headers["Location"], ruta)
        self.assertEqual(app.app.test_client().get("/api/checklist/lugar/" + self.codigo(lugar)).status_code, 401)

    def test_el_operario_ve_el_lugar_con_sus_tareas(self):
        lugar = self.crear("Bomba")
        self.admin.post("/api/checklist/plantilla", json={"items": [
            {"frecuencia": "diario", "sector": "Rotativa", "tarea": "Nivel de vacío", "lugar_id": lugar["id"]},
            {"frecuencia": "diario", "sector": "Usher", "tarea": "Otra"}]})
        self.assertIn("Bomba", self.operario.get("/checklist/p/" + self.codigo(lugar)).get_data(as_text=True))
        d = self.operario.get("/api/checklist/lugar/" + self.codigo(lugar)).get_json()
        self.assertEqual((d["lugar"]["nombre"], [i["tarea"] for i in d["items"]]), ("Bomba", ["Nivel de vacío"]))
        self.assertIsNone(d["ultima_visita"])
        self.assertEqual(self.operario.get("/api/checklist/lugar/nada").status_code, 404)
        completa = self.admin.get("/api/checklist/plantilla_completa").get_json()
        self.assertEqual([x["nombre"] for x in completa["lugares"]], ["Bomba"])
        self.assertEqual([i["lugar_id"] for i in completa["items"]], [lugar["id"], None])

    def test_registrar_una_visita_con_foto(self):
        lugar = self.crear("Bomba")
        r = self.visitar(lugar, estado="no", comentario="pierde aceite", fotos=2)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual((r.get_json()["duplicada"], r.get_json()["fotos"]), (False, 2))
        self.assertEqual([(x["nombre"], x["visitado"], x["estado"]) for x in r.get_json()["recorrido"]],
                         [("Bomba", True, "no")])
        visita, = self.admin.get("/api/checklist/estadisticas").get_json()["visitas"]
        self.assertEqual((visita["lugar"], visita["usuario"], visita["comentario"]), ("Bomba", "pepe", "pierde aceite"))
        foto = self.operario.get(f"/checklist/visita/foto/{visita['fotos'][0]}")
        self.assertEqual((foto.status_code, foto.data), (200, b"\xff\xd8foto0"))
        foto.close()
        self.assertEqual(self.operario.get("/checklist/visita/foto/999").status_code, 404)
        self.assertEqual(self.anonimo.get(f"/checklist/visita/foto/{visita['fotos'][0]}").status_code, 302)
        plantilla = self.operario.get("/api/checklist/plantilla?momento=diario").get_json()
        self.assertEqual([x["nombre"] for x in plantilla["lugares_hoy"]], ["Bomba"])
        self.assertEqual(plantilla["hechas_hoy"], [])

    def test_lo_que_esta_mal_armado_se_rechaza(self):
        lugar = self.crear()
        casos = {"sin foto": self.visitar(lugar, fotos=0),
                 "sin estado": self.visitar(lugar, estado=None),
                 "etiqueta falsa": self.visitar({"url": "https://x/checklist/p/falsa"})}
        for nombre, r in casos.items():
            with self.subTest(caso=nombre):
                self.assertEqual(r.status_code, 400)
        r = self.operario.post("/api/checklist/visita", data={"datos": "{roto"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        r = self.operario.post("/api/checklist/visita", content_type="multipart/form-data",
                               data={"datos": json.dumps({"codigo": self.codigo(lugar)}),
                                     "foto_0": (io.BytesIO(b"<svg/>"), "x.svg", "image/svg+xml")})
        self.assertEqual(r.status_code, 400)

    def test_el_check_list_de_siempre_sigue_guardando(self):
        items = self.operario.get("/api/checklist/plantilla?momento=diario").get_json()["items"]
        r = self.operario.post("/api/checklist/corrida", content_type="multipart/form-data", data={"datos": json.dumps({
            "momento": "diario", "fecha": HOY, "offline_id": "c1",
            "respuestas": [{"item_id": i["id"], "estado": "ok"} for i in items]})})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))


class TestPantallas(Base):
    def test_la_web_y_el_celular_traen_lo_nuevo(self):
        pagina = pagina_web.unir(self.admin.get("/").get_data(as_text=True))
        for parte in ('id="config-lugares-card"', 'id="cl-visitas"', "cargarLugares("):
            self.assertIn(parte, pagina)
        celular = self.operario.get("/checklist/").get_data(as_text=True)
        for parte in ('id="recorrido"', "checklist_visitas.js"):
            self.assertIn(parte, celular)
        with self.operario.get("/static/js/checklist_visitas.js") as r:
            self.assertEqual(r.status_code, 200)

    def test_la_foto_de_una_etiqueta_solo_sale_de_la_camara(self):
        """Nada de elegir una foto vieja de la galería: la pantalla no tiene selector de archivos."""
        lugar = self.crear()
        pantalla = self.operario.get("/checklist/p/" + self.codigo(lugar)).get_data(as_text=True)
        self.assertIn("getUserMedia", pantalla)
        self.assertNotIn('type="file"', pantalla)


if __name__ == "__main__":
    unittest.main()
