"""«Rendimiento Sala»: las cifras en tres grupos, los gráficos reunidos por pregunta y todo destapado antes de dibujar.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rendimiento_pantalla -v
"""
import re
import unittest

import pagina_web

PAGINA = pagina_web.fuente()


class Pantalla(unittest.TestCase):
    def setUp(self):
        ini = PAGINA.index('<div id="panel-rendimiento"')
        self.panel = PAGINA[ini:PAGINA.index('<div id="panel-flujos"', ini)]
        ini = PAGINA.index("async function cargarRendimiento() {")
        self.js = PAGINA[ini:PAGINA.index("document.getElementById('rend-aplicar').addEventListener", ini)]

    def test_cada_grafico_que_se_dibuja_tiene_su_lugar_y_al_reves(self):
        ini = PAGINA.index("async function cargarRetiradasVsRutina(")
        dibujados = set(re.findall(r"dibujar\('(chart-rend-[a-z-]+)'", PAGINA[ini:PAGINA.index(self.js) + len(self.js)]))
        self.assertEqual(dibujados, set(re.findall(r'<canvas id="([^"]+)"', self.panel)))
        self.assertEqual(len(dibujados), 14)

    def test_se_destapa_antes_de_dibujar(self):
        self.assertLess(self.js.index("cuerpo.hidden = false"), self.js.index("await pedirJSON"))
        self.assertLess(self.js.index("await pedirJSON"), self.js.index("dibujar("))

    def test_el_cruce_con_la_rutina_tambien_se_destapa_antes(self):
        ini = PAGINA.index("async function cargarRetiradasVsRutina(")
        cruce = PAGINA[ini:PAGINA.index("function etiquetaSesion(", ini)]
        self.assertLess(cruce.index("bloque.hidden = false"), cruce.index("dibujar("))

    def test_un_error_o_un_rango_vacio_no_dejan_los_graficos_de_antes(self):
        self.assertEqual(self.js.count("cuerpo.hidden = true"), 2)

    def test_la_cuenta_de_cada_grafico_queda_plegada(self):
        self.assertNotIn("<details open", self.panel)
        self.assertGreaterEqual(self.panel.count("<summary>Cómo se calcula</summary>"), 8)


if __name__ == "__main__":
    unittest.main()
