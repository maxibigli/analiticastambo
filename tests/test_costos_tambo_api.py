# -*- coding: utf-8 -*-
"""Rutas de Análisis de Rentabilidad: solo administrador, guardar y leer, vista previa sin guardar y sugerencias que no disparan cuentas.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_costos_tambo_api -v
"""
import os
import tempfile
import unittest
from unittest import mock

import app
import auth
import costos_tambo

TAMBO = "lamartina_local"
DATOS = {"vacas_ordeno": 100, "vacas_total": 120, "litros_vaca_dia": 25, "dias": 30, "precio_litro": 500, "sueldos": 1_000_000}


class TestRutas(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        p = mock.patch.object(costos_tambo, "RUTA", os.path.join(carpeta.name, "c.json"))
        p.start()
        self.addCleanup(p.stop)
        auth._intentos_fallidos.clear()
        self.admin = self.cliente("admin")

    @staticmethod
    def cliente(rol):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = f"un_{rol}", rol
        return c

    def test_el_operario_no_entra(self):
        op = self.cliente("operario")
        for m, u in (("get", "/api/rentabilidad/meses"), ("get", "/api/rentabilidad/mes?mes=2026-11"), ("post", "/api/rentabilidad/mes"),
                     ("get", "/api/rentabilidad/sugerencias")):
            self.assertEqual(getattr(op, m)(f"{u}{'&' if '?' in u else '?'}tambo={TAMBO}").status_code, 403, u)

    def test_guardar_leer_y_vista_previa(self):
        q = f"?tambo={TAMBO}"
        r = self.admin.post("/api/rentabilidad/calcular" + q, json={"mes": "2026-11", "datos": DATOS})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["calculo"]["completo"])
        self.assertEqual(self.admin.get("/api/rentabilidad/meses" + q).get_json()["filas"], [])   # la vista previa no guardó
        r = self.admin.post("/api/rentabilidad/mes" + q, json={"mes": "2026-11", "datos": DATOS})
        self.assertTrue(r.get_json()["guardado"])
        r = self.admin.get("/api/rentabilidad/mes" + q + "&mes=2026-11").get_json()
        self.assertEqual(r["datos"]["vacas_ordeno"], 100)
        self.assertEqual(len(self.admin.get("/api/rentabilidad/meses" + q).get_json()["filas"]), 1)
        self.assertTrue(self.admin.post("/api/rentabilidad/mes/borrar" + q, json={"mes": "2026-11"}).get_json()["borrado"])

    def test_datos_malos_dan_400_y_no_guardan(self):
        q = f"?tambo={TAMBO}"
        self.assertEqual(self.admin.post("/api/rentabilidad/mes" + q, json={"mes": "2026-11", "datos": {"luz": -5}}).status_code, 400)
        self.assertEqual(self.admin.post("/api/rentabilidad/mes" + q, json={"mes": "noviembre", "datos": DATOS}).status_code, 400)
        self.assertEqual(self.admin.get("/api/rentabilidad/mes" + q).status_code, 400)
        self.assertEqual(costos_tambo.meses_guardados(TAMBO), {})

    def test_sugerencias_sin_cache_no_calcula_y_avisa(self):
        with mock.patch.object(app, "_cache_get", return_value=(None, None)), mock.patch.object(app.alimentacion, "analizar") as an:
            r = self.admin.get(f"/api/rentabilidad/sugerencias?tambo={TAMBO}").get_json()
        an.assert_not_called()
        self.assertTrue(r["calculando"])
        self.assertIsNone(r["alim_mixer_litro"])
        self.assertTrue(r["avisos"])


if __name__ == "__main__":
    unittest.main()
