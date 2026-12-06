"""La leyenda de la rotativa dice los colores que de verdad pinta el anillo.

Visto el viernes 04/12/2026: la leyenda decía «ordeñando» en azul y «apartar» en violeta mientras el anillo pintaba verde y
amarillo, y nombraba unos bordes de «incidencias del día» que no se dibujan en ningún lado.

El JavaScript REAL (`static/js/rotativa_dibujo.js`, que carga `templates/index.html`) se ejecuta con Node sobre un DOM de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_leyenda -v
"""
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)

COLUMNAS = ["permiso", "tratamiento", "apartar", "a_cond", "conductividad", "a_sangre", "a_retirada", "a_baja", "real_kg",
            "esperada_kg"]
SIN_NOVEDAD = {"permiso": "OK", "tratamiento": "No", "apartar": "", "a_cond": 0, "conductividad": 80, "a_sangre": 0,
               "a_retirada": 0, "a_baja": 0, "real_kg": 12, "esperada_kg": 12}
# Puestos de ejemplo por cada renglón de la leyenda: lo que cambia respecto de una vaca sin novedades (None = puesto vacío).
PUESTOS = {
    "ordeñando": [{}],
    "alarma o sin permiso": [{"permiso": "NO ordeñar"}, {"a_sangre": 1}, {"a_cond": 1}, {"a_baja": 1},
                             {"a_retirada": 1, "a_sangre": 1}],
    "retirada prematura": [{"a_retirada": 1}, {"a_retirada": 1, "tratamiento": "Sí"}],
    "tratamiento o apartar": [{"tratamiento": "Sí"}, {"apartar": "Apartar"}],
    "vacío": [None],
}


def leer() -> str:
    """El dibujo compartido seguido de la página, como los junta el navegador."""
    partes = []
    for ruta in (("static", "js", "rotativa_dibujo.js"), ("templates", "index.html")):
        with open(os.path.join(RAIZ, *ruta), encoding="utf-8") as f:
            partes.append(f.read())
    return "\n".join(partes)


def funcion(html: str, cabecera: str) -> str:
    i = html.index(cabecera)
    return html[i:html.index("\n}\n", i) + 3]


def constante(html: str, nombre: str) -> str:
    return re.search(rf"^const {nombre} = .*?;$", html, re.M | re.S).group(0) + "\n"


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestLeyendaDeLaRotativa(unittest.TestCase):

    def pantalla(self, tema: str):
        """(colores del anillo por renglón, renglones de la leyenda como los ve el usuario)."""
        html = leer()
        self.assertTrue("function pintarLeyendaRotativa(" in html,
                        "la leyenda de la rotativa no sale de los mismos colores que el anillo")
        filas = {nombre: [None if p is None else [{**SIN_NOVEDAD, **p}[c] for c in COLUMNAS] for p in puestos]
                 for nombre, puestos in PUESTOS.items()}
        codigo = (
            "const ordenoData = null, fmt = x => String(x), els = {};\n"
            "const document = { getElementById: id => els[id] || (els[id] = { innerHTML: '' }),\n"
            f"  documentElement: {{ getAttribute: () => {json.dumps(tema)} }} }};\n"
            + constante(html, "PALETAS_RUEDA") + funcion(html, "function paletaRueda(") + constante(html, "LEYENDA_PLAZA")
            + funcion(html, "function bajaProduccion(") + funcion(html, "function alarmasDe(")
            + funcion(html, "function colorPlaza(") + funcion(html, "function pintarLeyendaRotativa(")
            + f"const idx = {json.dumps({c: i for i, c in enumerate(COLUMNAS)})}, filas = {json.dumps(filas)};\n"
            "pintarLeyendaRotativa();\n"
            "console.log(JSON.stringify({ leyenda: els['rot-leyenda'].innerHTML, anillo: Object.fromEntries("
            "Object.entries(filas).map(([n, fs]) => [n, fs.map(f => colorPlaza(f, idx).fill)])) }));\n")
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        datos = json.loads(r.stdout)
        renglones = {texto.strip(): color for color, texto in
                     re.findall(r'class="leyenda-punto" style="background:([^;"]+)[^"]*"></span>([^<·]+)', datos["leyenda"])}
        return datos["anillo"], renglones

    def test_cada_renglon_lleva_el_color_que_pinta_el_anillo(self):
        for tema in ("light", "dark"):
            anillo, leyenda = self.pantalla(tema)
            for nombre, pintados in anillo.items():
                with self.subTest(tema=tema, renglon=nombre):
                    self.assertEqual(pintados, [leyenda.get(nombre)] * len(pintados))

    def test_no_nombra_nada_que_el_anillo_no_pinte(self):
        _, leyenda = self.pantalla("light")
        self.assertEqual(sorted(leyenda), sorted(PUESTOS))

    def test_se_pinta_al_cargar_la_pagina(self):
        html = leer()
        self.assertTrue('id="rot-leyenda"' in html, "falta el lugar de la leyenda en la página")
        self.assertTrue("\npintarLeyendaRotativa();\n" in html, "la leyenda no se pinta al cargar")


if __name__ == "__main__":
    unittest.main()
