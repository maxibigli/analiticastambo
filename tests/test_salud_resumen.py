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


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LasListasDeAtencion(unittest.TestCase):
    MALO = "<img src=x onerror=alert(1)>"

    def pintar(self, funcion, datos):
        dias = FUENTE.index("const _DIAS_SEM = ")
        return _node(FUENTE[dias:FUENTE.index("\n", dias) + 1] + _funcion("function escHtml(s) {")
                     + _funcion("function resumenAtencion(") + _funcion(f"function {funcion}(")
                     + _funcion("function fmt(n) {")
                     + "const enlaceRP = () => null, salida = {}; const document = { getElementById: () => salida };\n"
                     + f"{funcion}({json.dumps(datos)}); process.stdout.write(salida.innerHTML);")

    def test_la_lista_dice_cuantas_hay_y_nombra_el_dia(self):
        vaca = {"rp": 7, "grupo": self.MALO, "del": 30, "lactancia": 2, "score": 4.25, "motivos": [self.MALO],
                "pct_esperado": None, "caida_pct": -12.5, "conductividad": 120, "ultimo_ordeno": "2026-11-19 14:05"}
        html = self.pintar("pintarSaludAtencion", {"vacas": [vaca], "con_alerta": 20, "evaluadas": 200})
        for texto in ("<b>20</b> de 200 vacas", "Se muestran las 1 ", "jue 19/11 14:05", "-12,5%"):
            self.assertIn(texto, html)
        self.assertNotIn("<img", html)

    def test_en_la_experimental_sin_dato_no_es_cero(self):
        senal = {"clave": "x", "sistemas": {}, "texto": self.MALO}
        vaca = {"rp": 7, "grupo": self.MALO, "del": 30, "lactancia": 2, "score": 5.0, "sistema": "UBRE", "S_ubre": 5.0,
                "S_metab": None, "S_sist": 0, "motivos": [{"texto": self.MALO}], "padre": self.MALO, "madre": self.MALO,
                "riesgo_genetico": 62, "riesgo_padre": 62, "riesgo_madre": None, "genetica_simulada": True,
                "detalle_padre": [{"label": self.MALO, "valor": self.MALO, "direccion": self.MALO, "percentil": 9}],
                "parametros": [{**senal, "label": "Medida", "evidencia": 0}, {**senal, "label": "Falta", "evidencia": None}]}
        html = self.pintar("pintarSaludAtencionV2", {"vacas": [vaca], "genetica": {"aviso_simulado": self.MALO}})
        self.assertNotIn("<img", html)
        self.assertEqual(html.count('class="vu sin'), 2)          # Metabólico y «Falta»
        self.assertIn("dato ficticio de prueba", html)
        self.assertIn("Riesgo heredado: 62 de 100", html)


if __name__ == "__main__":
    unittest.main()
