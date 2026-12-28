"""Qué muestra el Dashboard de cada tambo: el catálogo, lo que se guarda y las rutas. Sin base de DelPro.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_dashboard_config -v
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import app
import dashboard_config as dc

TAMBO = "lamartina_local"
OTRO = "san_jose"


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "dashboard_config.json")
        for parche in (mock.patch.object(dc, "RUTA", self.ruta), mock.patch.object(app, "_warmup", lambda *a, **k: None)):
            parche.start()
            self.addCleanup(parche.stop)


class LaConfiguracion(Base):
    def test_sin_nada_guardado_se_ve_lo_de_fabrica(self):
        c = dc.config_de(TAMBO)
        self.assertFalse(c["propio"])
        self.assertEqual([t["clave"] for t in c["tarjetas"]], [t["clave"] for t in dc.FABRICA])

    def test_cada_modelo_y_cada_tipo_del_catalogo_se_pueden_guardar(self):
        for modelo in dc.MODELOS:
            self.assertEqual(dc.guardar(TAMBO, modelo["tarjetas"])["tarjetas"], modelo["tarjetas"], modelo["clave"])
        for c in dc.catalogo():
            for tipo in c["tipos"]:
                dc.guardar(TAMBO, [{"clave": c["clave"], "tipo": tipo}])

    def test_el_catalogo_no_repite_claves_y_sus_areas_existen(self):
        claves = [c["clave"] for c in dc.catalogo()]
        self.assertEqual(len(claves), len(set(claves)))
        self.assertTrue({c["area"] for c in dc.catalogo()} <= {a for a, _ in dc.AREAS})

    def test_se_guarda_por_tambo_y_en_el_orden_elegido(self):
        elegidas = [{"clave": "g_rcs", "tipo": "barras", "ancho": 2}, {"clave": "kg_dia"}]
        c = dc.guardar(TAMBO, elegidas)
        self.assertTrue(c["propio"])
        self.assertEqual([t["clave"] for t in c["tarjetas"]], ["g_rcs", "kg_dia"])
        self.assertEqual(c["tarjetas"][0], {"clave": "g_rcs", "tipo": "barras", "ancho": 2, "periodo": None})
        self.assertFalse(dc.config_de(OTRO)["propio"])

    def test_una_lista_vacia_es_una_eleccion_y_no_lo_de_fabrica(self):
        c = dc.guardar(TAMBO, [])
        self.assertEqual((c["tarjetas"], c["propio"]), ([], True))

    def test_restablecer_vuelve_a_lo_de_fabrica_sin_tocar_a_otro(self):
        dc.guardar(TAMBO, [{"clave": "kg_dia"}])
        dc.guardar(OTRO, [{"clave": "dim"}])
        self.assertFalse(dc.guardar(TAMBO, None)["propio"])
        self.assertEqual([t["clave"] for t in dc.config_de(OTRO)["tarjetas"]], ["dim"])

    def test_rechaza_lo_que_no_esta_en_el_catalogo(self):
        malos = [[{"clave": "nada"}], [{"clave": "kg_dia", "tipo": "dona"}], [{"clave": "kg_dia", "ancho": 9}],
                 [{"clave": "kg_dia", "ancho": True}], [{"clave": "g_prod_30d", "periodo": 9}],
                 [{"clave": "kg_dia"}, {"clave": "kg_dia"}], ["kg_dia"], {"clave": "kg_dia"}, [{"clave": ["x"]}],
                 [{"clave": "kg_dia"}] * (dc.MAXIMO + 1)]
        for malo in malos:
            with self.assertRaises(ValueError, msg=repr(malo)[:60]):
                dc.guardar(TAMBO, malo)
        self.assertFalse(os.path.exists(self.ruta))

    def test_lo_guardado_que_ya_no_existe_se_saltea(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({TAMBO: [{"clave": "vieja"}, {"clave": "kg_dia"}]}, f)
        self.assertEqual([t["clave"] for t in dc.config_de(TAMBO)["tarjetas"]], ["kg_dia"])

    def test_un_archivo_danado_no_se_pisa(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            f.write("{roto")
        self.assertFalse(dc.config_de(TAMBO)["propio"])
        with self.assertRaises(ValueError):
            dc.guardar(TAMBO, [])
        with open(self.ruta, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{roto")


class LaPortada(Base):
    def test_lo_guardado_antes_de_la_portada_se_sigue_leyendo(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({TAMBO: [{"clave": "dim"}]}, f)
        c = dc.config_de(TAMBO)
        self.assertEqual(([t["clave"] for t in c["tarjetas"]], c["portada"], c["propio"]), (["dim"], dc.PORTADA_FABRICA, True))

    def test_se_guardan_el_orden_y_las_opciones(self):
        elegida = [{"clave": "indicadores"}, {"clave": "tareas", "ancho": 2, "vacas": 10, "ocultas": ["renguera", "ya_no_existe"]}]
        c = dc.guardar(TAMBO, dc.FABRICA, portada=elegida)
        self.assertEqual(c["portada"], [{"clave": "indicadores", "ancho": 2}, {"clave": "tareas", "ancho": 2, "vacas": 10, "ocultas": ["renguera"]}])
        self.assertTrue(c["propio"])
        with open(self.ruta, encoding="utf-8") as f:
            self.assertIsNone(json.load(f)[TAMBO]["tarjetas"])      # las tarjetas siguen siendo las de fábrica, sin copia

    def test_los_indicadores_no_se_pierden(self):
        self.assertEqual([b["clave"] for b in dc.guardar(TAMBO, [], portada=[{"clave": "dia"}])["portada"]], ["dia", "indicadores"])

    def test_guardar_solo_tarjetas_conserva_la_portada(self):
        dc.guardar(TAMBO, [], portada=[{"clave": "rodeos"}])
        self.assertEqual([b["clave"] for b in dc.guardar(TAMBO, [{"clave": "dim"}])["portada"]], ["rodeos", "indicadores"])

    def test_todo_de_fabrica_no_deja_copia(self):
        dc.guardar(TAMBO, [], portada=[{"clave": "rodeos"}])
        self.assertFalse(dc.guardar(TAMBO, dc.FABRICA, portada=dc.PORTADA_FABRICA)["propio"])

    def test_rechaza_lo_que_no_sirve_y_lo_danado_cae_a_fabrica(self):
        for malo in ({}, "dia", ["dia"], [{"clave": "x"}], [{"clave": ["x"]}], [{"clave": "dia"}] * 2, [{"clave": "dia", "ancho": 1}], [{"clave": "dia", "dibujo": "torta"}],
                     [{"clave": "tareas", "vacas": 7}], [{"clave": "tareas", "vacas": True}], [{"clave": "tareas", "ocultas": "renguera"}]):
            with self.assertRaises(ValueError, msg=repr(malo)):
                dc.guardar(TAMBO, [], portada=malo)
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({TAMBO: {"tarjetas": [{"clave": "dim"}], "portada": [{"clave": "x"}]}}, f)
        c = dc.config_de(TAMBO)
        self.assertEqual((len(c["tarjetas"]), c["portada"]), (1, dc.PORTADA_FABRICA))


class LasRutas(Base):
    @staticmethod
    def cliente(rol, tambos_del_usuario=None):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = f"un_{rol}", rol
            if tambos_del_usuario is not None:
                s["tambos"] = tambos_del_usuario
        return c

    def test_leer_guardar_y_restablecer(self):
        admin = self.cliente("admin")
        r = admin.get(f"/api/dashboard/config?tambo={TAMBO}").get_json()
        self.assertEqual(r["tambo"], TAMBO)
        self.assertTrue(r["catalogo"] and r["modelos"] and r["areas"])
        r = admin.post(f"/api/dashboard/config?tambo={TAMBO}", json={"tarjetas": [{"clave": "dim"}]})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual([t["clave"] for t in r.get_json()["tarjetas"]], ["dim"])
        r = admin.post(f"/api/dashboard/config?tambo={TAMBO}", json={"restablecer": True}).get_json()
        self.assertFalse(r["propio"])

    def test_la_portada_va_y_vuelve_por_la_ruta(self):
        admin = self.cliente("admin")
        r = admin.get(f"/api/dashboard/config?tambo={TAMBO}").get_json()
        self.assertEqual((r["portada"], r["portada_fabrica"], r["bloques"]), (dc.PORTADA_FABRICA, dc.PORTADA_FABRICA, dc.BLOQUES))
        r = admin.post(f"/api/dashboard/config?tambo={TAMBO}", json={"tarjetas": [], "portada": [{"clave": "rodeos", "ancho": 2}]})
        self.assertEqual(r.get_json()["portada"][0], {"clave": "rodeos", "ancho": 2})
        r = admin.post(f"/api/dashboard/config?tambo={TAMBO}", json={"tarjetas": [], "portada": [{"clave": "nada"}]})
        self.assertEqual(r.status_code, 400)

    def test_un_pedido_mal_formado_no_borra_nada(self):
        admin = self.cliente("admin")
        dc.guardar(TAMBO, [{"clave": "dim"}])
        for cuerpo in ({}, {"tarjetas": None, "x": 1}, {"restablecer": "si"}, [1]):
            r = admin.post(f"/api/dashboard/config?tambo={TAMBO}", json=cuerpo)
            self.assertEqual(r.status_code, 400, cuerpo)
        self.assertTrue(dc.config_de(TAMBO)["propio"])

    def test_solo_el_administrador_y_solo_en_sus_tambos(self):
        for rol in ("operario", "checklist"):
            r = self.cliente(rol).post(f"/api/dashboard/config?tambo={TAMBO}", json={"tarjetas": []})
            self.assertEqual(r.status_code, 403, rol)
        r = self.cliente("admin", [TAMBO]).post(f"/api/dashboard/config?tambo={OTRO}", json={"tarjetas": []})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(os.path.exists(self.ruta))


if __name__ == "__main__":
    unittest.main()
