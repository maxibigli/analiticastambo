# -*- coding: utf-8 -*-
"""El guion de la página principal, partido por tema y entregado en un solo archivo (`pagina_web.py`)."""
import os
import re
import shutil
import subprocess
import unittest
import unittest.mock

import app
import pagina_web

NODE = shutil.which("node")


class GuionDeLaPagina(unittest.TestCase):
    def setUp(self):
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as s:
            s["usuario"], s["rol"] = "prueba", "superadmin"

    def test_cada_archivo_de_la_carpeta_figura_una_vez(self):
        self.assertEqual(sorted(f"{n}.js" for n in pagina_web.PARTES), sorted(os.listdir(pagina_web.CARPETA)))

    def test_se_entrega_entero_y_en_orden(self):
        r = self.cliente.get(pagina_web.RUTA + "?v=1")
        self.assertEqual(r.get_data(as_text=True), pagina_web.guion())
        self.assertEqual(r.mimetype, "text/javascript")
        self.assertIn("immutable", r.headers["Cache-Control"])
        lugares = []
        for nombre in pagina_web.PARTES:
            with open(os.path.join(pagina_web.CARPETA, f"{nombre}.js"), encoding="utf-8") as f:
                lugares.append(r.get_data(as_text=True).index(f.read()))
        self.assertEqual(lugares, sorted(lugares))

    def test_cambiar_una_parte_cambia_la_marca(self):
        ruta, antes = os.path.join(pagina_web.CARPETA, "base.js"), app._version_estaticos()
        real = os.path.getmtime
        with unittest.mock.patch.object(app.os.path, "getmtime", lambda p: 4e9 if os.path.samefile(p, ruta) else real(p)):
            self.assertNotEqual(app._version_estaticos(), antes)

    def test_lo_que_depende_de_quien_entro_va_antes_y_no_en_el_archivo(self):
        pagina = self.cliente.get("/").get_data(as_text=True)
        for dato in ("ia_disp", "VE_INSTALACION", "ES_SUPERADMIN", "PAGINAS_VISIBLES"):
            self.assertLess(pagina.index(f"const {dato} ="), pagina.index(pagina_web.RUTA))
            self.assertNotIn(f"const {dato} =", pagina_web.guion())
        for texto in (pagina_web.guion(), pagina_web._leer("static", "css", "pagina.css")):
            self.assertIsNone(re.search(r"\{\{ \w|\{%", texto), "Jinja no se procesa en un archivo estático")

    def test_la_pagina_no_vuelve_a_tener_el_guion_adentro(self):
        self.assertLess(len(pagina_web._leer("templates", "index.html")), 450_000)

    @unittest.skipUnless(NODE, "hace falta Node")
    def test_node_lo_entiende(self):
        r = subprocess.run([NODE, "--check", "-"], input=pagina_web.guion().encode(), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode(errors="replace")[-500:])


if __name__ == "__main__":
    unittest.main()
