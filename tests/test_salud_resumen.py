"""Salud del rodeo › Resumen: lo que no hay en el tambo va en un renglón, y una respuesta del tambo anterior no se pinta.

Corre el JavaScript REAL de la página con Node.
"""
import json
import subprocess
import unittest

import pagina_web
from tests.test_salud_produccion_fechas import NODE

FUENTE = pagina_web.fuente()


def _funcion(cabeza):
    desde = FUENTE.index(cabeza)
    return FUENTE[desde:FUENTE.index("\n}\n", desde) + 3]


def _node(codigo):
    r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return r.stdout


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElResumen(unittest.TestCase):
    def pintar(self, datos, listos):
        dias = FUENTE.index("const _DIAS_SEM = ")
        return _node(FUENTE[dias:FUENTE.index("\n", dias) + 1] + _funcion("function escHtml(s) {")
                     + _funcion("function pintarSaludResumen(")
                     + "const salida = {}; const document = { getElementById: () => salida };\n"
                     + f"pintarSaludResumen({json.dumps(datos)}, {json.dumps(listos)}); process.stdout.write(salida.innerHTML);")

    def test_lo_que_no_hay_va_en_un_renglon_y_no_en_tarjetas(self):
        html = self.pintar({"atencion": {"con_alerta": 20, "evaluadas": 200, "vacas": []}}, [True] * 9)
        self.assertEqual(html.count("<button"), 1)
        self.assertIn("10%", html)
        renglon = html[html.index("Sin datos en este tambo:"):]
        for nombre in ("Condición corporal (esta sala no tiene cámara BCS)", "Rumia", "Ingesta"):
            self.assertIn(nombre, renglon)

    def test_mientras_lee_no_dice_que_no_hay_datos(self):
        html = self.pintar({}, [False] * 9)
        self.assertEqual(html.count("Leyendo…"), 7)
        self.assertNotIn("Condición corporal (", html)

    def test_la_conductividad_nombra_el_dia(self):
        cond = {"columns": ["fecha", "grupo", "ordenos", "vacas_altas"], "rows": [["2026-11-19", "Rodeo 1", 100, 5]], "umbral": 115}
        self.assertIn("de los ordeños del jue 19/11 con conductividad &gt; 115", self.pintar({"cond": cond}, [True] * 9))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class OtroTambo(unittest.TestCase):
    def seccion(self, respuesta, cambia):
        """Una sección que se pide con «a»; si `cambia`, se elige «b» antes de que llegue la respuesta."""
        return json.loads(_node(_funcion("async function seccionSalud(") + f"""
            let tamboActual = 'a'; const pintados = [], cont = {{ innerHTML: 'del tambo b' }};
            const document = {{ getElementById: () => cont }};
            const pedirJSON = async () => {{ {'tamboActual = "b";' if cambia else ''} {respuesta} }};
            seccionSalud('/x', 'y', d => pintados.push(d)).then(() =>
              process.stdout.write(JSON.stringify([pintados.length, cont.innerHTML])));"""))

    def test_lo_que_llega_del_tambo_anterior_no_se_pinta(self):
        self.assertEqual(self.seccion("return { vacas: [] };", cambia=False)[0], 1)
        self.assertEqual(self.seccion("return { vacas: [] };", cambia=True), [0, "del tambo b"])

    def test_un_error_del_tambo_anterior_tampoco(self):
        self.assertIn("Error: falló", self.seccion("throw new Error('falló');", cambia=False)[1])
        self.assertEqual(self.seccion("throw new Error('falló');", cambia=True), [0, "del tambo b"])


if __name__ == "__main__":
    unittest.main()
