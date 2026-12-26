"""«Devolución semanal»: que la semana se vea antes que los días y que la hoja impresa salga completa.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_devolucion_pantalla -v
"""
import os
import re
import unittest

RUTA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "_devolucion.html")
with open(RUTA, encoding="utf-8") as f:
    PAGINA = f.read()


def _entre(desde, hasta):
    ini = PAGINA.index(desde)
    return PAGINA[ini:PAGINA.index(hasta, ini)]


class Pantalla(unittest.TestCase):
    def test_la_semana_va_antes_que_los_dias_en_el_encabezado_y_en_las_filas(self):
        seccion = _entre("function seccionVacas(d) {", "function textoObjetivo(m) {")
        self.assertLess(seccion.index(">Semana</th>"), seccion.index("${dias.map("))
        self.assertLess(seccion.index("t.semana.vacas_h.valor"), seccion.index("t.dias.map(celda)"))
        self.assertLess(seccion.index("tot.vacas_h_anterior)}</td>"), seccion.index('<td colspan="7">'))

    def test_al_imprimir_salen_los_textos_plegados(self):
        # pagina.css esconde los <details> en papel: la devolución los tiene que volver a mostrar.
        self.assertRegex(_entre("@media print {", "</style>"),
                         r"body\.imprime-devo #panel-devolucion details \{ display: block !important; \}")

    def test_cada_id_que_usa_el_script_existe(self):
        usados = set(re.findall(r"\$\('([\w-]+)'\)", PAGINA))
        self.assertEqual(usados - set(re.findall(r'id="([\w-]+)"', PAGINA)), set())


if __name__ == "__main__":
    unittest.main()
