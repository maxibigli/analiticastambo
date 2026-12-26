"""«Flujos de ordeño»: los gráficos reunidos por tema y destapados antes de dibujar.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_flujos_pantalla -v
"""
import re
import unittest

import pagina_web

PAGINA = pagina_web.fuente()


def _entre(desde, hasta):
    ini = PAGINA.index(desde)
    return PAGINA[ini:PAGINA.index(hasta, ini)]


class Pantalla(unittest.TestCase):
    def setUp(self):
        self.panel = _entre('<div id="panel-flujos"', '<div id="panel-rodeos"')
        self.pintar = _entre("function pintarFlujos(d) {", "async function cargarFlujos() {")
        self.cargar = _entre("async function cargarFlujos() {", "document.getElementById('flu-aplicar')")

    def test_cada_grafico_que_se_dibuja_tiene_su_lugar_y_al_reves(self):
        dibujados = set(re.findall(r"graficoFlujos\('(chart-flu-[a-z]+)'", self.pintar))
        self.assertEqual(dibujados, set(re.findall(r'<canvas id="([^"]+)"', self.panel)))
        self.assertEqual(len(dibujados), 7)

    def test_se_destapa_antes_de_dibujar(self):
        self.assertLess(self.pintar.index("'flu-cuerpo').hidden = false"), self.pintar.index("graficoFlujos("))

    def test_un_error_o_un_rango_vacio_no_dejan_los_graficos_de_antes(self):
        for parte in (self.pintar, self.cargar):
            self.assertEqual(parte.count("'flu-cuerpo').hidden = true"), 1)

    def test_sin_umbral_del_equipo_no_hay_cifra_de_retirada_tardia(self):
        self.assertRegex(self.pintar, r"\.\.\.\(hayUmbral \? \[\[`tardía")


if __name__ == "__main__":
    unittest.main()
