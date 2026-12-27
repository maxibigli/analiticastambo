"""Check-list con el diseño nuevo (27/12/2026): textos, paleta y lo que se pliega.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_checklist_diseno -v
"""
import os
import re
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CELULAR = ("checklist.html", "checklist_lugar.html", "bitacora.html")


def leer(*ruta):
    with open(os.path.join(RAIZ, *ruta), encoding="utf-8") as f:
        return f.read()


class TestDiseno(unittest.TestCase):
    def setUp(self):
        self.js = leer("static", "js", "pagina", "checklist.js").split("async function cargarTareas()")[0]
        pagina = leer("templates", "index.html")
        self.html = pagina[pagina.index('id="page-checklist"'):pagina.index('id="page-sensehub"')]

    def test_la_web_no_usa_emojis_ni_separadores(self):
        for texto in (self.html, self.js):
            self.assertIsNone(re.search("[✅⚠👌📋⚙]| · |uppercase", texto))

    def test_estan_todas_las_partes_que_llena_el_programa(self):
        for id_ in re.findall(r"getElementById\('(cl-[\w-]+)'\)", self.js):
            self.assertIn(f'id="{id_}"', self.html)
        self.assertIn('id="chart-cl-dia"', self.html)

    def test_si_falla_no_quedan_los_numeros_del_tambo_anterior(self):
        error = self.js[self.js.index("} catch (e) {"):self.js.index("No se pudo cargar")]
        self.assertIn("getElementById('cl-cuerpo').hidden = true", error)

    def test_el_cumplimiento_es_una_linea_sobre_las_barras_de_cargas(self):
        self.assertRegex(self.js, r"linea\('Cumplimiento'.*type: 'line'")

    def test_las_fechas_llevan_el_dia_de_la_semana(self):
        self.assertIsNone(re.search(r"[^(]\$\{(f\.fecha|desde|hasta|f\.resuelta_el)\} ", self.js.split("pedirJSON")[1].split("pintarChecklist(d)")[1]))

    def test_el_celular_usa_la_paleta_de_lactia_y_abre_sin_senal(self):
        for nombre in CELULAR:
            html = leer("templates", nombre)
            self.assertIn("--fondo: #00131F", html, nombre)
            self.assertIsNone(re.search("uppercase|[✅📍📷🔧🛠👁]| · ", html), nombre)
            self.assertNotIn('rel="stylesheet"', html, nombre)      # sin señal no llegaría


if __name__ == "__main__":
    unittest.main()
