"""«Análisis de Rutina»: un renglón por ordeño y, abajo, qué mirar y por qué dio esa nota.

Corre con Node el JavaScript real (`static/js/pagina/rutina.js`) con un día armado por `rutina.analizar_dia`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rutina_pantalla -v
"""
import datetime as dt
import json
import subprocess
import unittest

import pagina_web
import rutina
from tests.test_rotativa_dibujo import NODE, funcion

COLUMNAS = ["puesto", "rp", "grupo", "hora_id", "hora_coloc", "hora_fin"]


def dia(nombre="Rodeo 1"):
    t0, filas = dt.datetime(2026, 12, 25, 4, 0), []
    for i in range(160):
        t = t0 + dt.timedelta(seconds=12 * i)
        filas.append([i % 80 + 1, 0 if i == 40 else 1000 + i, 1, t.isoformat(), (t + dt.timedelta(seconds=170 if i == 7 else 85)).isoformat(),
                      (t + dt.timedelta(minutes=7)).isoformat()])
    return json.loads(json.dumps(rutina.analizar_dia(COLUMNAS, filas, "2026-12-25", nombres={1: nombre}), default=str))


@unittest.skipUnless(NODE, "sin Node.js")
class Pantalla(unittest.TestCase):
    def pintar(self, datos):
        f = pagina_web.fuente()
        guion = "\n".join([
            "const els = {}; const nodo = () => ({innerHTML: '', addEventListener() {}, querySelectorAll: () => []});",
            "const document = {getElementById: id => els[id] = els[id] || nodo()};",
            "let rutinaSesionIdx = 0, rutinaZoom = 1; const renderRutinaChart = () => {};",
            funcion(f, "function escHtml("), funcion(f, "function textoScore("), funcion(f, "function colorScore("),
            funcion(f, "function sinIdentificarDe("), funcion(f, "function rutinaTiraSVG("), funcion(f, "function statsRutinaFila("),
            funcion(f, "function pintarRutinaSesiones("), funcion(f, "function pintarRutinaSesion("),
            f"const rutinaData = {json.dumps(datos)}; pintarRutinaSesiones(); pintarRutinaSesion();",
            "console.log(JSON.stringify([els['rutina-sesiones'].innerHTML, els['rutina-cuerpo'].innerHTML]));"])
        r = subprocess.run([NODE, "-"], input=guion, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_primero_que_mirar_despues_las_notas_y_al_final_el_grafico(self):
        d = dia()
        lista, cuerpo = self.pintar(d)
        orden = [cuerpo.index(t) for t in ("Qué conviene mirar", "Sin identificar (1)", ">Manejo<", ">Incidentes de la máquina<",
                                           "Vaca por vaca", 'id="rutina-chart"')]
        self.assertEqual(orden, sorted(orden))
        s = d["sesiones"][0]
        self.assertIn(f'<div class="rs-score">{s["score"]}%</div>', lista)
        self.assertIn(d["sesiones"][0]["hallazgos"][0]["texto"].split("<")[0][:20], cuerpo)
        for c in s["detalle"]:
            (self.assertIn if c["peso"] > 0 else self.assertNotIn)(f'{c["label"]} <small>', cuerpo.replace("&lt;", "<"))

    def test_el_nombre_del_rodeo_va_escapado(self):
        lista, cuerpo = self.pintar(dia("<img src=x>"))
        self.assertNotIn("<img", lista + cuerpo)
        self.assertIn("&lt;img", lista)

    def test_sin_nota_lo_dice(self):
        d = dia()
        d["sesiones"][0]["score"] = None
        self.assertIn("no registra lo suficiente", self.pintar(d)[1])


if __name__ == "__main__":
    unittest.main()
