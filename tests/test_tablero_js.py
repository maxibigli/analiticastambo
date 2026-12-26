"""El Tablero de Diagnóstico ordenado por urgencia: primero lo que está fuera de rango.

Corre con Node el JavaScript real de la página (`static/js/pagina/tablero.js`) sobre un DOM de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_tablero_js -v
"""
import json
import re
import subprocess
import unittest

import pagina_web
import tablero
from tests.test_rotativa_dibujo import NODE, constante, funcion


def armado(**valores):
    return tablero.armar({k: {"valor": v} if v is not None else {"falta": "Falta <la> planilla"} for k, v in valores.items()})


@unittest.skipUnless(NODE, "sin Node.js")
class Tablero(unittest.TestCase):
    def pintar(self, datos):
        fuente = pagina_web.fuente()
        guion = "\n".join([
            "const els = {}; const el = id => els[id] = els[id] || {innerHTML: ''};",
            "const document = {getElementById: el, querySelectorAll: () => []};",
            funcion(fuente, "function escHtml("), funcion(fuente, "function fechaHora("), constante(fuente, "opDia"),
            constante(fuente, "ETIQUETA_NIVEL"), constante(fuente, "nivelTablero"),
            funcion(fuente, "function pintarTablero("), funcion(fuente, "function tarjetaTablero("),
            f"let tabDatos = {json.dumps(datos)}; pintarTablero();",
            "console.log(JSON.stringify(Object.fromEntries(Object.entries(els).map(([k, v]) => [k, v.innerHTML]))));"])
        r = subprocess.run([NODE, "-"], input=guion, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def con(self, clave, nivel):
        i = tablero.POR_CLAVE[clave]
        return {"mal": i["rojo"], "atencion": (i["verde"] + i["rojo"]) / 2, "bien": i["verde"]}[nivel]

    def test_primero_lo_rojo_despues_lo_ambar_y_al_final_lo_que_no_tiene_color(self):
        d = armado(costo_litro=self.con("costo_litro", "bien"), rutina_score=self.con("rutina_score", "atencion"),
                   ufc=self.con("ufc", "mal"), conversion_lce=1.7)
        html = self.pintar(d)["tab-grupos"]
        tramos = re.split(r'<h2 class="tb-tramo">', html)[1:]
        self.assertEqual([t.split("</h2>")[0] for t in tramos], ["Para mirar ahora", "En rango", "Sin límites o sin dato"])
        nombres = [re.findall(r'<div class="tb-nom">(.*?)</div>', t) for t in tramos]
        self.assertEqual(nombres[0], [tablero.POR_CLAVE[c]["nombre"] for c in ("ufc", "rutina_score")])
        self.assertEqual(nombres[1], [tablero.POR_CLAVE["costo_litro"]["nombre"]])
        self.assertIn(tablero.POR_CLAVE["conversion_lce"]["nombre"], nombres[2])     # tiene número, pero no límites
        self.assertEqual(sum(map(len, nombres)), len(d["tarjetas"]))                # ninguna se pierde

    def test_un_tramo_vacio_no_deja_titulo(self):
        self.assertNotIn("Para mirar ahora", self.pintar(armado(ufc=self.con("ufc", "bien")))["tab-grupos"])

    def test_los_totales_usan_las_mismas_palabras_que_las_tarjetas(self):
        d = armado(ufc=self.con("ufc", "mal"))
        cifras = re.findall(r"<b>(.*?)</b><span[^>]*>(.*?)</span>", self.pintar(d)["tab-resumen"])
        self.assertEqual(cifras, [("1", "fuera de rango"), ("0", "en atención"), ("0", "en rango"),
                                  (str(len(d["tarjetas"]) - 1), "sin dato")])

    def test_la_fecha_lleva_el_dia_y_lo_que_falta_va_escapado(self):
        r = self.pintar(armado(ufc=None))
        self.assertRegex(r["tab-info"], r"desde el (lun|mar|mié|jue|vie|sáb|dom),? \d\d/\d\d")
        self.assertIn("Falta &lt;la&gt; planilla", r["tab-grupos"])


if __name__ == "__main__":
    unittest.main()
