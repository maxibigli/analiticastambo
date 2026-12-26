"""«Rodeos por día» y el cambio de tambo en las pestañas pesadas de Rutina.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rodeos_pantalla -v
"""
import re
import unittest

import pagina_web

PAGINA = pagina_web.fuente()


def _entre(desde, hasta):
    ini = PAGINA.index(desde)
    return PAGINA[ini:PAGINA.index(hasta, ini)]


class Pantalla(unittest.TestCase):
    def test_todo_lo_que_busca_el_javascript_esta_en_la_pestania(self):
        panel = _entre('<div id="panel-rodeos"', "{% endif %}")
        js = _entre("const ROD_METRICAS", "if (document.getElementById('rod-tipo'))")
        buscados = set(re.findall(r"getElementById\('(rod-[a-z-]+)'\)", js)) | {"chart-rod-evolucion", "rod-tipo"}
        self.assertLessEqual(buscados, set(re.findall(r'id="([^"]+)"', panel)))

    def test_se_destapa_antes_de_dibujar_y_un_error_lo_oculta(self):
        pintar = _entre("function pintarRodeos() {", "function dibujarRodeos() {")
        self.assertLess(pintar.index("'rod-cuerpo').hidden = false"), pintar.index("dibujarRodeos();"))
        self.assertIn("'rod-cuerpo').hidden = true", _entre("async function cargarRodeos() {", "'rod-aplicar'").split("catch")[1])


class CambioDeTambo(unittest.TestCase):
    def test_no_queda_a_la_vista_nada_del_tambo_anterior(self):
        olvidar = _entre("function olvidarRutina() {", "function activarTabRutina(tab) {")
        for cuerpo in ("rend-cuerpo", "rend-dia-cuerpo", "flu-cuerpo", "rod-cuerpo", "evolucion-cuerpo"):
            self.assertIn(f"'{cuerpo}'", olvidar)
        self.assertIn("olvidarRutina();", _entre("sel.onchange = () => {", "cargarDatosDePagina(paginaActual)"))

    def test_una_respuesta_que_llega_tarde_no_se_dibuja(self):
        for funcion in ("cargarEvolucion()", "cargarFlujos()", "cargarRodeos()", "cargarRendimiento()", "cargarRendimientoDia(fecha)"):
            cuerpo = _entre(f"async function {funcion} {{", "\n}\n")
            self.assertEqual(cuerpo.count("if (tambo !== tamboActual) return;"), 2, funcion)   # al llegar y al fallar


if __name__ == "__main__":
    unittest.main()
