"""La pantalla del gráfico «Entrega de comida contra producción» (Alimentación › Tablero del mixer), 01/12/2026.

  * arranca en un rodeo que tenga leche al lado (el primero de la lista era uno sin grupo asignado y el gráfico parecía roto);
  * un error que no trae motivo dice al menos con qué código llegó;
  * las pestañas pasan a otro renglón en pantallas angostas en vez de encimarse;
  * en el celular las alertas ⚠ no se pisan, los ejes no llevan título (la unidad va en la leyenda) y las fechas van derechas.

El JavaScript REAL de `templates/index.html` se ejecuta con Node sobre un DOM y un lienzo de mentira. Cómo se ve se mira en
el navegador.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_entrega_pantalla -v
"""
import pagina_web
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)


def leer(*partes) -> str:
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


def funcion(cabecera: str) -> str:
    """Una función de `index.html`, desde su cabecera hasta la llave que la cierra al comienzo de un renglón."""
    html = pagina_web.fuente()
    i = html.index(cabecera)
    return html[i:html.index("\n}\n", i) + 3]


def constante(nombre: str) -> str:
    return re.search(rf"^const {nombre} = [^\n]*;", pagina_web.fuente(), re.M).group(0) + "\n"


def correr(codigo: str):
    r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


DIA = ("{fecha: '2026-11-16', leche_vaca: 48, vacas: 400, cumplimiento: 100, kg_real: 10, kg_teorico: 10, primera: 400,"
       " atraso: 0, alertas: 0}")
RODEOS = ("[{rodeo: 'R9 ENFERMERIA', con_leche: false, dias: [" + DIA + "]}, {rodeo: 'RODEO 1', con_leche: true, dias: [" + DIA + "]},"
          " {rodeo: 'RODEO 2', con_leche: true, dias: [" + DIA + "]}]")
DATOS = ("const datos = r => ({ disponible: true, rodeos: r, avisos: [], ventana: { desde: '2026-11-16', hasta: '2026-11-30' } });\n")

# Un lienzo de mentira: anota lo que se escribe arriba del gráfico, con anchos como los de una letra proporcional (0,6 del
# tamaño por carácter). Los días van repartidos en `ancho` píxeles, a partir de x = 40; el gráfico empieza en y = 30.
LIENZO = r"""
const css = v => v;
let anotado = [];
const ctx = { font: '', save() {}, restore() {}, beginPath() {}, roundRect() {}, fill() {}, stroke() {},
  measureText(t) { const px = +/(\d+)px/.exec(this.font)[1]; return { width: [...t].length * px * 0.6 }; },
  fillText(t, x, y) { anotado.push({ t, x, y, w: this.measureText(t).width }); } };
const grafico = (valores, ancho) => { const paso = ancho / valores.length;
  return { ctx, chartArea: { left: 40, right: 40 + ancho, top: 30 }, config: { options: { plugins: { alertasViajes: { valores } } } },
    getDatasetMeta: () => ({ data: valores.map((_, i) => ({ x: 40 + paso * (i + 0.5) })) }) }; };
"""
POCAS = [4, 6, 3, 12, 5, 0, 7, 4, 9, 2, 5, 11, 3, 6, 1]            # las de un rodeo
MUCHAS = [31, 18, 44, 27, 22, 0, 35, 29, 41, 16, 23, 38, 25, 33, 7]   # las del tambo entero (gráfico de viajes)

# Un DOM de mentira: el selector se comporta como un <select> (al rellenarlo queda elegida la primera opción, y solo acepta
# valores que estén en la lista).
PANTALLA = r"""
const els = {};
const el = id => els[id] || (els[id] = { innerHTML: '', textContent: '', value: '' });
els['ev-rodeo'] = { ops: [], v: '', set innerHTML(h) { this.ops = [...h.matchAll(/value="([^"]*)"/g)].map(m => m[1]); this.v = this.ops[0] || ''; },
  get value() { return this.v; }, set value(x) { if (this.ops.includes(x)) this.v = x; } };
const document = { getElementById: el };
const escHtml = s => String(s), fmt = x => String(x), css = () => '#000';
let opDia = x => x, opHora = x => String(x);
const SERIES = ['a', 'b', 'c', 'd', 'e'], EV_ATRASO_MIN = 60;
let evDatos = null, chartEv = null, cfg = null, dibujos = 0;
const valorTarea = x => String(x), entNum = x => String(x);
const pendientes = [], setTimeout = f => pendientes.push(f);
const dibujar = (id, ref, c) => { cfg = c; dibujos++; return { destroy() {} }; }, tablaInteractiva = () => {};
"""


def pantalla() -> str:
    """La pantalla de mentira con las funciones REALES que pintan el gráfico."""
    mixer = pagina_web.fuente()
    ayudas = mixer[mixer.index("const mxTabla = "):mixer.index("// Triángulo ⚠")]
    return (PANTALLA + ayudas + constante("EV_ANCHO_ANGOSTO") + funcion("function evEsAngosto(") +
            funcion("function graficarEntrega(") + funcion("function pintarEntregaVsProduccion()"))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestRodeoInicial(unittest.TestCase):
    def pintar(self, pasos: str):
        codigo = (pantalla() + "const rodeos = " + RODEOS + ";\n" + DATOS +
                  "const ver = () => ({ rodeo: els['ev-rodeo'].value, info: els['ev-info'].textContent });\n" + pasos)
        return correr(codigo)

    def test_arranca_en_el_primer_rodeo_con_leche(self):
        s = self.pintar("evDatos = datos(rodeos); pintarEntregaVsProduccion(); console.log(JSON.stringify(ver()));")
        self.assertEqual(s["rodeo"], "RODEO 1")
        self.assertNotIn("no tiene un grupo", s["info"])

    def test_respeta_lo_que_se_eligio_aunque_no_tenga_leche(self):
        s = self.pintar("evDatos = datos(rodeos); pintarEntregaVsProduccion();\n"
                        "els['ev-rodeo'].value = 'R9 ENFERMERIA'; pintarEntregaVsProduccion(); const a = ver();\n"
                        "pintarEntregaVsProduccion(); console.log(JSON.stringify([a, ver()]));")
        self.assertEqual([x["rodeo"] for x in s], ["R9 ENFERMERIA", "R9 ENFERMERIA"])
        self.assertIn("no tiene un grupo", s[1]["info"])

    def test_si_ninguno_tiene_leche_muestra_el_primero(self):
        s = self.pintar("evDatos = datos([rodeos[0]]); pintarEntregaVsProduccion(); console.log(JSON.stringify(ver()));")
        self.assertEqual(s["rodeo"], "R9 ENFERMERIA")

    def test_sin_entregas_lo_dice(self):
        s = self.pintar("evDatos = datos([]); pintarEntregaVsProduccion(); console.log(JSON.stringify(ver()));")
        self.assertEqual(s, {"rodeo": "", "info": "Sin entregas en el período."})


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestAlertasArribaDelGrafico(unittest.TestCase):
    """Las ⚠ de cada día (gráfico de viajes y entrega contra producción): 15 días en 208 px es un celular."""

    def escribir(self, valores, ancho: int) -> list:
        return correr(LIENZO + funcion("function dibujarAlertas(") +
                      f"dibujarAlertas(grafico({json.dumps(valores)}, {ancho})); console.log(JSON.stringify(anotado));")

    def sin_pisarse(self, textos: list):
        for renglon in {t["y"] for t in textos}:
            fila = sorted((t for t in textos if t["y"] == renglon), key=lambda t: t["x"])
            for a, b in zip(fila, fila[1:]):
                self.assertGreaterEqual(b["x"] - a["x"], (a["w"] + b["w"]) / 2, f"«{a['t']}» pisa a «{b['t']}»")

    def numeros(self, textos: list, valores: list, ancho: int) -> list:
        """Los números anotados, comprobando que cada uno quede sobre su día y que haya uno solo por cada día con alertas, con
        un único triángulo adelante del primero."""
        paso = ancho / len(valores)
        nums = [t for t in textos if t["t"] != "⚠"]
        self.assertEqual([(t["t"], round(t["x"], 3)) for t in nums],
                         [(str(n), round(40 + paso * (i + 0.5), 3)) for i, n in enumerate(valores) if n])
        triangulo = [t for t in textos if t["t"] == "⚠"]
        self.assertEqual(len(triangulo), 1)
        self.assertLess(triangulo[0]["x"] + triangulo[0]["w"] / 2, nums[0]["x"] - nums[0]["w"] / 2)
        return nums

    def test_con_lugar_cada_dia_lleva_su_etiqueta(self):
        textos = self.escribir(MUCHAS, 770)
        self.assertEqual([t["t"] for t in textos], [f"⚠ {n}" for n in MUCHAS if n])
        self.assertEqual(len({t["y"] for t in textos}), 1)
        self.sin_pisarse(textos)

    def test_en_el_celular_van_solo_los_numeros_en_un_renglon(self):
        textos = self.escribir(POCAS, 208)
        self.assertEqual(len({t["y"] for t in self.numeros(textos, POCAS, 208)}), 1)
        self.sin_pisarse(textos)

    def test_si_los_numeros_no_entran_seguidos_van_en_dos_renglones_alternados(self):
        textos = self.escribir(MUCHAS, 208)
        nums = self.numeros(textos, MUCHAS, 208)
        self.assertEqual(len({t["y"] for t in nums}), 2)
        self.assertNotEqual(nums[0]["y"], nums[1]["y"])
        self.sin_pisarse(textos)

    def test_nada_se_sale_por_arriba(self):
        # El gráfico deja 30 px arriba; un texto de 12 px centrado en y llega hasta y - 6.
        for valores, ancho in ((MUCHAS, 770), (POCAS, 208), (MUCHAS, 208)):
            for t in self.escribir(valores, ancho):
                self.assertGreaterEqual(t["y"] - 6, 0, t)
                self.assertLess(t["y"], 30, t)

    def test_sin_alertas_no_escribe_nada(self):
        self.assertEqual(self.escribir([0] * 15, 208), [])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestGraficoEnElCelular(unittest.TestCase):
    """Con menos de 600 px los cuatro ejes del gráfico no tienen lugar para sus títulos (Chart.js le da a cada uno 1/8 del
    ancho como mucho) y caían encima de los números."""

    def pintar(self, ancho: int, pasos: str):
        codigo = (pantalla() + "const rodeos = " + RODEOS + ";\n" + DATOS +
                  f"el('chart-ev').parentElement = {{ clientWidth: {ancho} }};\n"
                  "opDia = iso => 'lun 16-11';\n"
                  "evDatos = datos(rodeos); pintarEntregaVsProduccion();\n"
                  "const ejes = () => cfg.options.scales;\n" + pasos)
        return correr(codigo)

    VER = ("console.log(JSON.stringify({ titulos: ['y', 'y1', 'y2'].map(e => ejes()[e].title.display !== false),"
           " leyenda: cfg.data.datasets.map(d => d.label), x: ejes().x ? ejes().x.ticks.maxRotation : null }));")

    def test_en_una_pantalla_ancha_queda_como_estaba(self):
        self.assertEqual(self.pintar(915, self.VER), {
            "titulos": [True, True, True], "x": None,
            "leyenda": ["Leche por vaca (DelPro)", "Cumplimiento de la entrega (%)", "Atraso de la primera comida (min)"]})

    def test_en_el_celular_los_ejes_no_llevan_titulo_y_la_unidad_pasa_a_la_leyenda(self):
        self.assertEqual(self.pintar(277, self.VER), {
            "titulos": [False, False, False], "x": 0,
            "leyenda": ["Leche/vaca (kg)", "Cumplimiento (%)", "Atraso 1ª comida (min)"]})

    def test_en_el_celular_la_fecha_va_derecha_en_dos_renglones_y_se_saltean_las_que_no_entran(self):
        s = self.pintar(277, "const t = ejes().x.ticks; console.log(JSON.stringify([t.autoSkip, t.callback(0, 0)]));")
        self.assertEqual(s, [True, ["lun", "16-11"]])

    def test_la_marca_de_60_min_no_se_saltea_aunque_haya_un_atraso_enorme(self):
        # Con un atraso de 4 h Chart.js salteaba marcas para que no se tocaran y se llevaba justo la de «tarde».
        for ancho in (277, 915):
            self.assertIs(self.pintar(ancho, "console.log(JSON.stringify(ejes().y2.ticks.autoSkip ?? null));"), False, ancho)

    def test_en_el_celular_cada_eje_tiene_lugar_para_sus_numeros(self):
        # En un celular de 320 px Chart.js les daba 28 px: «60 min» (32 px) y «120 %» (29 px) salían cortados.
        s = self.pintar(222, "console.log(JSON.stringify(['y', 'y2', 'y1'].map(e => { const eje = { width: 27.75 };"
                             " ejes()[e].afterFit?.(eje); return eje.width; })));")
        self.assertTrue(all(w >= minimo for w, minimo in zip(s, (36, 36, 34))), s)

    def test_en_el_celular_el_globo_parte_los_renglones_largos_y_en_pantalla_ancha_no(self):
        # Con la letra del celular entran unos 40 caracteres por renglón en el ancho del gráfico.
        globo = ("cfg.options.plugins.tooltip.callbacks.afterBody([{ dataIndex: 0 }])")
        antes = ("dias_ = evDatos.rodeos[1].dias; Object.assign(dias_[0], { primera: 537, atraso: 112, kg_real: 8968,"
                 " kg_teorico: 9400, alertas: 12 });\nopHora = x => '08:57';\n")
        for ancho, esperado in ((277, ["Primera comida 08:57", "112 min después de lo habitual"]),
                                (915, ["Primera comida 08:57, 112 min después de lo habitual"])):
            l = self.pintar(ancho, antes + f"console.log(JSON.stringify({globo}));")
            self.assertEqual(l, esperado + ["Entregó 8968 de 9400 kg que pedía la ración", "12 alertas del mixer"])

    def test_al_girar_el_celular_se_redibuja_y_si_no_cambia_de_tamano_no(self):
        s = self.pintar(277, "const antes = dibujos; const al = w => { el('chart-ev').parentElement.clientWidth = w || 277;\n"
                             "  cfg.options.onResize(chartEv, { width: w, height: 320 }); pendientes.splice(0).forEach(f => f()); };\n"
                             "al(290); const igual = dibujos - antes; al(0); const oculto = dibujos - antes;\n"
                             "al(700); console.log(JSON.stringify({ igual, oculto, girado: dibujos - antes,"
                             " titulo: ejes().y.title.display !== false }));")
        self.assertEqual(s, {"igual": 0, "oculto": 0, "girado": 1, "titulo": True})


class TestColoresDelGrafico(unittest.TestCase):
    def test_cada_color_que_pide_el_grafico_existe(self):
        # Una variable que no existe no da error: las barras de atraso salían negras en vez de grises.
        hojas = pagina_web.fuente() + leer("static", "css", "lactia-tokens.css")
        pedidas = set(re.findall(r"css\('(--[\w-]+)'\)", funcion("function graficarEntrega(") + funcion("function dibujarAlertas(")))
        self.assertIn("--warning", pedidas)
        self.assertEqual([v for v in sorted(pedidas) if not re.search(rf"(?<![\w-]){v}\s*:", hojas)], [])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestErrorSinMotivo(unittest.TestCase):
    def test_dice_con_que_codigo_llego_y_respeta_el_motivo_cuando_lo_hay(self):
        codigo = ("const PROCESOS = new Map(); let procesoSeq = 0, respuesta; const nombreProceso = u => u, pintarProcesos = () => {};\n"
                  "const fetch = async () => respuesta;\n" + funcion("async function pedirJSON(") +
                  "const pagina = s => ({ status: s, ok: false, statusText: '', json: async () => { throw new SyntaxError('no es JSON'); } });\n"
                  "(async () => { const salida = [];\n"
                  "  for (const r of [pagina(524), pagina(500), { status: 503, ok: false, json: async () => ({ error: 'El mixer no contestó.' }) }]) {\n"
                  "    respuesta = r; try { await pedirJSON('/api/x'); salida.push('sin error'); } catch (e) { salida.push(e.message); } }\n"
                  "  console.log(JSON.stringify(salida)); })();")
        self.assertEqual(correr(codigo), ["Respuesta inválida del servidor (código 524)",
                                          "Respuesta inválida del servidor (código 500)", "El mixer no contestó."])


class TestPestanasAngostas(unittest.TestCase):
    def regla(self, selector: str) -> str:
        css = leer("static", "css", "lactia-components.css")
        return re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css).group(1)

    def test_las_pestanas_pasan_a_otro_renglon_y_cada_rotulo_va_en_uno(self):
        self.assertRegex(self.regla(".lac-segment"), r"flex-wrap:\s*wrap")
        self.assertRegex(self.regla(".lac-segment"), r"max-width:\s*100%")
        self.assertRegex(self.regla(".lac-segment__item"), r"white-space:\s*nowrap")


if __name__ == "__main__":
    unittest.main()
