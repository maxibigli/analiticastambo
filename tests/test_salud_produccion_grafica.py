"""Salud del rodeo › «Producción de leche»: la evolución en gráficos (15/12/2026).

Corre `salud.resumen_por_rodeo` y el JavaScript REAL de `templates/_prod_rodeo.html` (con Node, sin navegador).
"""
import json
import os
import subprocess
import unittest

import salud
from tests.test_salud_produccion_fechas import COLUMNAS, JUEVES, NODE, filas_de

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _script():
    with open(os.path.join(RAIZ, "templates", "_prod_rodeo.html"), encoding="utf-8") as f:
        html = f.read()
    return html[html.index("<script>") + len("<script>"):html.index("</script>")]


class LaSerieDeCadaRodeo(unittest.TestCase):
    def test_va_dia_por_dia_de_la_mas_vieja_a_la_mas_nueva(self):
        serie = salud.resumen_por_rodeo(COLUMNAS, filas_de("Rodeo 1", 3, kg=41.234))[0]["serie"]
        self.assertEqual([p["fecha"] for p in serie], ["2026-11-17", "2026-11-18", "2026-11-19"])
        self.assertEqual(serie[-1], {"fecha": "2026-11-19", "kg": 41.23, "cond": 100.0, "ordenos": 100})

    def test_un_dia_a_medio_cargar_no_entra(self):
        rows = filas_de("Rodeo 1", 5, hasta=JUEVES.replace(day=18)) + filas_de("Rodeo 1", 1, ordenos=10)
        serie = salud.resumen_por_rodeo(COLUMNAS, rows)[0]["serie"]
        self.assertEqual(serie[-1]["fecha"], "2026-11-18")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaPantalla(unittest.TestCase):
    RODEOS = filas_de("Rodeo 1", 21, kg=40.0) + filas_de("Rodeo 2", 21, kg=30.0, ordenos=50)

    def pintar(self, rows, pasos=""):
        datos = {"rodeos": salud.resumen_por_rodeo(COLUMNAS, rows)}
        codigo = """
            const els = {};
            const el = id => els[id] || (els[id] = { innerHTML: '', textContent: '', onclick: null });
            const document = { getElementById: el };
            const graficos = {};
            const dibujar = (id, anterior, config) => (graficos[id] = config), css = v => v;
            const SERIES = ['#111111', '#222222', '#333333'];
            const baseOpts = () => ({ plugins: {}, scales: { x: {}, y: {} } });
            const escHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
            const tocar = (que, valor) => el('salud-prod-cuerpo').onclick(
              { target: { closest: () => ({ dataset: { pr: que, v: valor } }) } });
        """ + _script() + f"""
            pintarSaludProduccion({json.dumps(datos)});
            {pasos}
            process.stdout.write(JSON.stringify({{ html: el('salud-prod-cuerpo').innerHTML,
              evo: graficos['chart-prod-evo'], sem: graficos['chart-prod-sem'] || null }}));
        """
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def series(self, p):
        return {d["label"]: d["data"] for d in p["evo"]["data"]["datasets"]}

    def test_una_tarjeta_y_una_linea_por_rodeo_mas_la_del_tambo(self):
        p = self.pintar(self.RODEOS)
        self.assertEqual(p["html"].count('data-pr="rodeo"'), 2)
        s = self.series(p)
        self.assertEqual(list(s), ["Rodeo 1", "Rodeo 2", "Todo el tambo"])
        self.assertEqual(len(s["Rodeo 1"]), 14)
        self.assertEqual(s["Todo el tambo"][-1], 36.67)            # (40·100 + 30·50) / 150
        self.assertIn("jue 19/11", p["evo"]["data"]["labels"][-1])

    def test_las_barras_comparan_las_dos_ultimas_semanas(self):
        sem = self.pintar(self.RODEOS)["sem"]
        self.assertEqual(sem["data"]["labels"], ["Rodeo 1", "Rodeo 2"])
        self.assertEqual([d["data"] for d in sem["data"]["datasets"]], [[40, 30], [40, 30]])

    def test_periodo_metrica_y_dibujo_se_eligen(self):
        p = self.pintar(self.RODEOS, "tocar('dias', '7'); tocar('metrica', 'cond'); tocar('tipo', 'bar');")
        s = self.series(p)
        self.assertEqual((len(s["Rodeo 1"]), s["Rodeo 1"][-1], p["evo"]["type"]), (7, 100, "bar"))

    def test_tocar_un_rodeo_deja_solo_ese_y_el_tambo(self):
        self.assertEqual(list(self.series(self.pintar(self.RODEOS, "tocar('rodeo', '1');"))), ["Rodeo 2", "Todo el tambo"])
        self.assertEqual(len(self.series(self.pintar(self.RODEOS, "tocar('rodeo', '1'); tocar('rodeo', '1');"))), 3)

    def test_el_listado_queda_debajo_y_entra_escapado(self):
        p = self.pintar(filas_de('<img src=x onerror=1>', 15))
        self.assertNotIn("<img", p["html"])
        self.assertGreater(p["html"].index("<table"), p["html"].index("chart-prod-evo"))
        self.assertIn("Promedio vie 13/11 a jue 19/11", p["html"])

    def test_la_conductividad_que_sube_no_se_pinta_de_verde(self):
        rows = [["2026-11-19", "Rodeo 1", 40.0, 110.0, 100], ["2026-11-18", "Rodeo 1", 40.0, 100.0, 100]]
        html = self.pintar(rows)["html"]
        self.assertIn('class="pr-mal">+10%', html)

    def test_sin_datos_lo_dice(self):
        self.assertIn("Sin datos de producción", self.pintar([])["html"])


if __name__ == "__main__":
    unittest.main()
