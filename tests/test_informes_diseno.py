"""El diseño nuevo de Informes: que no vuelvan los símbolos, los rótulos en mayúsculas ni los colores de estado donde no van."""
import os
import re
import unittest

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestDisenoDeInformes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(_RAIZ, "templates", "informes.html"), encoding="utf-8") as f:
            cls.f = f.read()
        cls.css = cls.f[cls.f.index("<style>"):cls.f.index("</style>")]

    def test_sin_simbolos_ni_mayusculas(self):
        for s in ("⚠", "⚙", "✎", "→", "←", "▲ +", "▼ '"):
            self.assertFalse(s in self.f, s)
        self.assertNotIn("text-transform:uppercase", self.css)

    def test_las_sombras_son_validas(self):
        # Las variables ya traen la sombra entera: con medidas delante el navegador descarta la regla.
        self.assertEqual(re.findall(r"box-shadow:[^;}]*px var\(--(?:tip|pop)-shadow\)", self.css), [])
        self.assertIn("box-shadow:var(--tip-shadow)", self.css)
        self.assertIn("box-shadow:var(--pop-shadow)", self.css)

    def test_el_titulo_se_ve_en_la_lista(self):
        self.assertIn(".emb.con-informe .top{display:none}", self.css)
        self.assertNotRegex(self.css, r"(?m)^\.emb \.top\{display:none\}")
        self.assertIn("classList.toggle('con-informe', !lista)", self.f)

    def test_las_series_no_usan_colores_de_estado(self):
        bloques = re.findall(r":root[^{]*\{(.*?)\n\}", self.css, re.S)[:2]
        self.assertEqual(len(bloques), 2)
        for b in bloques:
            v = dict(re.findall(r"--([\w-]+):(#[0-9A-Fa-f]{6})", b))
            series = [v["s%d" % i] for i in range(1, 9)]
            self.assertEqual(len(set(series)), 8)
            self.assertFalse(set(series) & {v["ok"], v["warn"], v["bad"]})

    def test_lo_no_comparado_se_explica(self):
        self.assertIn('id="nota-sv" hidden', self.f)
        self.assertIn("$('#nota-sv').hidden = !sinComparar", self.f)


if __name__ == "__main__":
    unittest.main()
