"""Salud del rodeo: al cambiar de pestaña, las tarjetas de las otras no se ven.

`activarTabSalud` las oculta con el atributo `hidden`, y una regla de CSS que le ponga `display` a la tarjeta le gana:
la grilla del «Resumen» quedaba a la vista en todas las pestañas (visto el mar 08/12/2026).
"""
import pagina_web
import os
import re
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PONE_DISPLAY = re.compile(r"(?<![\w-])display\s*:\s*(?!none)[\w-]")
LO_SACA = re.compile(r"(?<![\w-])display\s*:\s*none")


def _leer(*partes):
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


PAGINA = pagina_web.fuente()
# Varias tarjetas vienen de plantillas aparte: se miran adentro de la página, como las arma Flask.
INCLUIDAS = [_leer("templates", n) for n in re.findall(r"\{% include '([\w.-]+)' %\}", PAGINA)]
HTML = "\n".join([PAGINA, *INCLUIDAS])


def _reglas_css():
    """(selector, cuerpo) de las hojas que carga la página."""
    cabeza = PAGINA[:PAGINA.index("</head>")]
    css = "".join(_leer("static", "css", n) for n in re.findall(r'href="/static/css/([\w.-]+)\?', cabeza))
    css += "".join(re.findall(r"<style>(.*?)</style>", "\n".join([cabeza, *INCLUIDAS]), re.S))
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(s.strip(), cuerpo) for selectores, cuerpo in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
            for s in selectores.split(",")]


def _tarjetas_de_las_pestanas():
    bloque = HTML.split("const SALUD_TABS = {")[1].split("};")[0]
    return sorted(set(re.findall(r"'([\w-]+-card)'", bloque)))


def _apunta_a(selector, marcas):
    """Si la última parte del selector nombra al elemento (por su id o por una de sus clases)."""
    ultima = re.split(r"[\s>+~]+", selector)[-1]
    return any(re.search(re.escape(m) + r"(?![\w-])", ultima) for m in marcas)


class LasTarjetasOcultasNoSeVen(unittest.TestCase):
    def test_encuentra_las_tarjetas_de_las_pestanas(self):
        self.assertLessEqual({"salud-resumen-card", "salud-bcs-card", "salud-prod-card"}, set(_tarjetas_de_las_pestanas()))

    def test_ningun_display_le_gana_al_hidden(self):
        reglas = _reglas_css()
        for id_ in _tarjetas_de_las_pestanas():
            with self.subTest(tarjeta=id_):
                etiqueta = re.search(r'<\w+\b[^>]*\bid="%s"[^>]*>' % id_, HTML).group(0)
                self.assertIsNone(PONE_DISPLAY.search(etiqueta), f"{id_} trae display en su style")
                clases = re.search(r'\bclass="([^"]*)"', etiqueta)
                marcas = ["#" + id_] + ["." + c for c in (clases.group(1).split() if clases else [])]
                pisan = [s for s, c in reglas if "[hidden]" not in s and _apunta_a(s, marcas) and PONE_DISPLAY.search(c)]
                if pisan:
                    tapan = [s for s, c in reglas
                             if "[hidden]" in s and (s == "[hidden]" or _apunta_a(s, marcas)) and LO_SACA.search(c)]
                    self.assertTrue(tapan, f"{pisan} deja a la vista a {id_} aunque esté oculta")


if __name__ == "__main__":
    unittest.main()
