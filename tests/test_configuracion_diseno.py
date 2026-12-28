"""Configuración con el diseño nuevo (27/12/2026).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_configuracion_diseno -v
"""
import glob
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INCLUIDAS = ("_vigilat.html", "_pantalla.html", "_devolucion_config.html", "_ia_config.html", "_ia_equipo.html",
             "_vpn.html")
EMOJIS = "[\U0001F300-\U0001FAFF☀-➿⏩-⏺]"


def leer(*ruta):
    with open(os.path.join(RAIZ, *ruta), encoding="utf-8") as f:
        return f.read()


def sin_comentarios(texto):
    texto = re.sub(r"\{#.*?#\}|<!--.*?-->|/\*.*?\*/", "", texto, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$|\s//\s.*$", "", texto)


class TestDiseno(unittest.TestCase):
    def setUp(self):
        pagina = leer("templates", "index.html")
        i = pagina.index('id="page-configuracion"')
        self.html = pagina[i:pagina.index("</main>", i)]
        self.incluidas = {n: leer("templates", n) for n in INCLUIDAS}
        self.js = {os.path.basename(r): leer(os.path.relpath(r, RAIZ))
                   for r in glob.glob(os.path.join(RAIZ, "static", "js", "pagina", "config_*.js"))}

    def test_sin_emojis_ni_separadores(self):
        for nombre, texto in {"index": self.html, **self.incluidas, **self.js}.items():
            with self.subTest(nombre):
                limpio = sin_comentarios(texto)
                self.assertEqual(re.findall(f".{{0,40}}(?:{EMOJIS}| · ).{{0,40}}", limpio), [])

    def test_todas_las_secciones_usan_la_misma_caja(self):
        for texto in (self.html, *self.incluidas.values()):
            self.assertNotIn('<section class="card"', texto)
        self.assertGreaterEqual(self.html.count('class="cfg-sec"'), 14)

    def test_cada_pestana_tiene_nombre_y_no_se_repite(self):
        nombres = re.findall(r'data-tab="\w+"[^>]*>([^<]+)</button>', self.html[:self.html.index("cfg-sec")])
        self.assertEqual(len(nombres), 19)
        self.assertEqual(len(set(nombres)), 19)
        self.assertEqual("General" in nombres, True)

    def test_no_se_perdio_ningun_campo(self):
        todo = self.html + "".join(self.incluidas.values()) + "".join(self.js.values())
        ids = set(re.findall(r'id="([\w-]+)"', todo))
        for nombre, js in self.js.items():
            for id_ in re.findall(r"getElementById\('((?:config|cfg|calif|metas|tv|cam|lav|usu|tam)-[\w-]+)'\)", js):
                with self.subTest(f"{nombre}: {id_}"):
                    self.assertTrue(id_ in ids or re.search(r"\.id = '" + id_ + "'", todo))


class TestTelevisor(unittest.TestCase):
    def setUp(self):
        self.tv = leer("templates", "tv.html")

    def test_los_colores_que_usa_existen(self):
        fichas = leer("static", "css", "lactia-tokens.css")
        for v in set(re.findall(r"var\((--lac-[\w-]+)", self.tv)):
            self.assertIn(v + ":", fichas)

    @unittest.skipUnless(shutil.which("node"), "sin Node")
    def test_la_fecha_sale_con_el_dia_en_cualquier_zona(self):
        i = self.tv.index("function fechaDia(")
        codigo = self.tv[i:self.tv.index("\n  }\n", i) + 4] + "console.log(fechaDia('2026-12-26'), '|', fechaDia(null))"
        for zona in ("America/Argentina/Buenos_Aires", "Asia/Tokyo"):
            r = subprocess.run(["node", "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=30,
                               env={**os.environ, "TZ": zona})
            self.assertEqual(r.stdout.strip(), "sáb 26/12 |", r.stderr)


if __name__ == "__main__":
    unittest.main()
