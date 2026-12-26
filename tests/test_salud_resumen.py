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
                     + _funcion("function condPorDia(x) {") + _funcion("function pintarSaludResumen(")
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


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Conductividad(unittest.TestCase):
    MALO = "<img src=x onerror=alert(1)>"

    def pintar(self, rows, medida="pct"):
        i = FUENTE.index("let saludCond = null")
        codigo = FUENTE[i:FUENTE.index("document.getElementById('cond-medida').addEventListener", i)]
        datos = {"columns": ["fecha", "grupo", "cond_promedio", "vacas_altas", "ordenos"], "rows": rows, "umbral": 115}
        return json.loads(_node("""
          const nodos = {}, document = { getElementById: id => nodos[id] ??= { innerHTML: '', textContent: '', value: '', hidden: id === 'cond-cuerpo' } };
          const SERIES = ['#111', '#222'], css = () => '#000', baseOpts = () => ({ plugins: {}, scales: { x: {}, y: {} } });
          let chartSaludCond = null, grafico = null, oculto = null;
          const dibujar = (id, antes, cfg) => { oculto = nodos['cond-cuerpo'].hidden; return grafico = cfg; };
          """ + _funcion("function escHtml(s) {") + _funcion("function fmt(n) {") + _funcion("function valorTarea(v) {")
          + _funcion("function condPorDia(x) {") + codigo + f"""
          document.getElementById('cond-medida').value = {json.dumps(medida)}; pintarSaludConductividad({json.dumps(datos)});
          process.stdout.write(JSON.stringify({{ nodos, oculto, data: grafico && grafico.data }}));"""))

    def filas(self):
        """Ocho días completos (10 % de ordeños altos, 30 % el último) y uno a medio cargar."""
        rows = []
        for d in range(12, 20):
            rows += [[f"2026-11-{d}", "Rodeo 10", 100.0, 30 if d == 19 else 10, 100], [f"2026-11-{d}", self.MALO, 90.0, 1, 2]]
        return rows + [["2026-11-20", "Rodeo 10", 150.0, 9, 10]]

    def test_el_ultimo_dia_completo_contra_los_anteriores(self):
        r = self.pintar(self.filas())
        self.assertFalse(r["oculto"])
        self.assertEqual(len(r["data"]["labels"]), 8)                      # el vie 20/11 está a medio cargar
        self.assertIn("jue 19/11/2026", r["nodos"]["cond-info"]["innerHTML"])
        tabla = r["nodos"]["cond-tabla"]["innerHTML"]
        self.assertIn("<b>30%</b></td><td>10%</td>", tabla)
        self.assertIn("<td>+20</td>", tabla)
        self.assertNotIn("<img", tabla)

    def test_un_rodeo_con_dos_ordenos_no_se_dibuja_ni_se_compara(self):
        r = self.pintar(self.filas())
        malo = next(s for s in r["data"]["datasets"] if s["label"] == self.MALO)
        self.assertEqual(set(malo["data"]), {None})

    def test_el_limite_solo_va_con_el_promedio(self):
        self.assertFalse(any("Límite" in s["label"] for s in self.pintar(self.filas())["data"]["datasets"]))
        self.assertTrue(any(s["label"] == "Límite 115" for s in self.pintar(self.filas(), "prom")["data"]["datasets"]))

    def test_sin_ordenos_lo_dice_y_no_deja_nada_a_la_vista(self):
        r = self.pintar([])
        self.assertTrue(r["nodos"]["cond-cuerpo"]["hidden"])
        self.assertIn("No hay ordeños", r["nodos"]["cond-info"]["textContent"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class CelulasSomaticas(unittest.TestCase):
    """El análisis de RCS entero (gráficos, tablas y cuentas), con la página de mentira."""
    MALO = "<img src=x onerror=alert(1)>"

    def pintar(self, hist, din, desde="2026-07-01", hasta="2026-12-31"):
        i = FUENTE.index("let saludRcsHist = null")
        codigo = FUENTE[i:FUENTE.index("async function cargarSalud(", i)]
        return json.loads(_node("""
          const nodos = {}, document = { getElementById: id => nodos[id] ??= { id, hidden: /^rcs.-(cuerpo|bloque|detalle)$/.test(id),  innerHTML: '', textContent: '', value: '', addEventListener() {} } };
          const SERIES = ['#111', '#222'], varSerie = i => `var(--serie-${i})`, css = () => '#000', dibujados = [];
          const baseOpts = () => ({ plugins: {}, scales: { y: {} } });
          class Chart { constructor(el, cfg) { dibujados.push([el.id, { 'chart-rcs-hist': ['rcsh-cuerpo'], 'chart-rcs-din': ['rcsd-bloque', 'rcsd-cuerpo'], 'chart-rcs-prod': ['rcsp-bloque', 'rcsp-detalle'] }[el.id].some(i => nodos[i].hidden)]); } destroy() {} }
          """ + _funcion("function escHtml(s) {") + _funcion("function fmt(n) {") + _funcion("function valorTarea(v) {")
          + "const milesRCS = n => n == null ? '—' : Math.round(n).toLocaleString('es-AR');\n" + codigo + f"""
          for (const [id, v] of Object.entries({{ 'rcsh-grupo': 'rodeo', 'rcsh-modo': 'anterior', 'rcsh-metrica': 'prom', 'rcsd-metrica': 'nueva',
            'rcsp-ref': '2', 'rcsh-a-desde': {json.dumps(desde)}, 'rcsh-a-hasta': {json.dumps(hasta)} }})) document.getElementById(id).value = v;
          saludRcsHist = {json.dumps({"filas": hist})}; saludRcsDin = {json.dumps({"filas": din})};
          pintarRcsHist();
          process.stdout.write(JSON.stringify({{ dibujados, nodos }}));"""))

    def historia(self):
        return [{"fecha": f, "grupo": self.MALO, "numero": 1, "lact": 1, "banda": 1, "bscc": b, "vacas": n, "altas": n if b > 3 else 0,
                 "suma_scc": n * scc, "n_kg": n, "suma_kg": n * kg}
                for f, altas in (("2026-06-10", 10), ("2026-12-10", 20)) for b, n, scc, kg in ((1, 80, 100000, 40), (4, altas, 400000, 36))]

    def dinamica(self):
        return [{"fecha": "2026-12-10", "grupo": self.MALO, "numero": 1, "tipo": "intra", "prev_alta": 0, "curr_alta": c, "banda": 1,
                 "vacas": n, "dkg": n * d, "n_dkg": n} for c, n, d in ((0, 90, -1), (1, 10, -4))]

    def test_las_cuentas_y_lo_escapado(self):
        r = self.pintar(self.historia(), self.dinamica())
        n = r["nodos"]
        self.assertIn("160.000", n["rcsh-tabla"]["innerHTML"])              # (80·100.000 + 20·400.000) / 100
        self.assertIn("20%", n["rcsh-tabla"]["innerHTML"])
        self.assertIn("4 kg/día", n["rcsp-resumen"]["innerHTML"])           # sanas 40 kg, altas 36
        self.assertIn("3 kg/día", n["rcsp-resumen"]["innerHTML"])           # −4 contra −1, la misma vaca
        self.assertIn("10%<small>de 100</small>", n["rcsd-tabla-intra"]["innerHTML"])
        self.assertIn("jue 31/12/2026", n["rcsh-leyenda"]["textContent"])
        self.assertNotIn("<img", "".join(x["innerHTML"] for x in n.values()))

    def test_cada_bloque_se_muestra_antes_de_dibujar_su_grafico(self):
        r = self.pintar(self.historia(), self.dinamica())
        self.assertEqual([d[0] for d in r["dibujados"]], ["chart-rcs-hist", "chart-rcs-din", "chart-rcs-prod"])
        self.assertFalse(any(d[1] for d in r["dibujados"]))

    def test_sin_controles_no_queda_a_la_vista_lo_del_tambo_anterior(self):
        for hist, desde, hasta, texto in (([], "", "", "no tiene controles lecheros"),
                                          (self.historia(), "2020-01-01", "2020-06-30", "No hay controles lecheros en ese rango")):
            r = self.pintar(hist, [], desde, hasta)
            self.assertIn(texto, r["nodos"]["rcsh-estado"]["textContent"])
            self.assertEqual([r["nodos"][i]["hidden"] for i in ("rcsh-cuerpo", "rcsd-bloque", "rcsp-bloque")], [True] * 3)
            self.assertEqual(r["dibujados"], [])


if __name__ == "__main__":
    unittest.main()
