"""Los gráficos siguen el tema de la app (el botón claro/oscuro, `data-theme`), no el del sistema operativo.

Antes la paleta de series se elegía una sola vez con `matchMedia`: con Windows en un tema y la app en el otro quedaban los
colores del otro fondo, y el botón no repintaba nada porque Chart.js guarda los colores adentro de cada gráfico.

El JavaScript REAL de `templates/index.html` (las paletas, los armadores de gráficos y el botón) se ejecuta con Node sobre un
DOM y un Chart.js de mentira, con las variables de color leídas de las hojas de estilo reales.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_graficos_tema -v
"""
import pagina_web
import glob
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)

CLARA = ["#1c5cb8", "#5a8fd6", "#0f2f5c", "#eda100", "#1baf7a", "#d03b3b", "#4a3aa8", "#e87ba4"]
OSCURA = ["#4f97e8", "#8fbdec", "#39c2d7", "#c98500", "#3fae82", "#e66767", "#9085e9", "#d55181"]
TEMAS = ("light", "dark")


def leer(*partes) -> str:
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


def pagina() -> str:
    return pagina_web.fuente()


def codigo_de_la_pagina() -> dict:
    """Todo lo que dibuja en la web: la página, lo que incluye y los .js compartidos."""
    html = pagina()
    archivos = {"templates/index.html": html}
    for nombre in re.findall(r"\{% include '([^']+)' %\}", html):
        archivos["templates/" + nombre] = leer("templates", nombre)
    for ruta in glob.glob(os.path.join(RAIZ, "static", "js", "*.js")):
        archivos["static/js/" + os.path.basename(ruta)] = leer("static", "js", os.path.basename(ruta))
    return archivos


def funcion(html: str, cabecera: str) -> str:
    i = html.index(cabecera)
    return html[i:html.index("\n}\n", i) + 3]


def variables_css() -> dict:
    """Las variables de :root tal como quedan en cada tema, de las mismas hojas que carga la página."""
    hojas = leer("static", "css", "lactia-tokens.css") + "".join(re.findall(r"<style>(.*?)</style>", pagina(), re.S))
    hojas = re.sub(r"/\*.*?\*/", "", hojas, flags=re.S)
    hojas = re.sub(r"@media[^{]*\{(?:[^{}]|\{[^{}]*\})*\}", "", hojas)       # el botón manda: sin las reglas del sistema
    bloques = re.findall(r":root(?:\[data-theme=\"(light|dark)\"\])?\s*\{([^{}]*)\}", hojas)
    temas = {}
    for tema in TEMAS:
        crudas = {}
        for solo, cuerpo in sorted(bloques, key=lambda b: bool(b[0])):       # primero :root, después el del tema
            if solo in ("", tema):
                crudas.update((k, v.strip()) for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+)", cuerpo))

        def resolver(valor):
            return re.sub(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*))?\)",
                          lambda m: resolver(crudas.get(m.group(1), m.group(2) or "")), valor)

        temas[tema] = {k: resolver(v) for k, v in crudas.items()}
    return temas


def correr(tema: str, despues: str):
    """Carga la parte de colores de la página con ese tema puesto y corre `despues`, que devuelve el resultado con `return`."""
    html = pagina()
    i = html.index("const btn = document.getElementById('btn-tema');")
    boton = html[html.rindex("(function () {", 0, i):html.index("\n})();", i) + 6]
    colores = html[html.index("const PALETAS_SERIES"):html.index("// Plugin de Chart.js")]
    codigo = "\n".join([
        f"const VARIABLES = {json.dumps(variables_css())};",
        f"const atributos = {{ 'data-theme': {json.dumps(tema)} }}, publicadas = {{}}, els = {{}};",
        "const raizDoc = { getAttribute: n => atributos[n] ?? null, setAttribute: (n, v) => { atributos[n] = v; },",
        "  style: { setProperty: (n, v) => { publicadas[n] = v; } } };",
        "const document = { documentElement: raizDoc,",
        "  getElementById: id => els[id] || (els[id] = { handlers: {}, addEventListener(ev, fn) { this.handlers[ev] = fn; } }) };",
        "const getComputedStyle = () => ({ getPropertyValue: n => VARIABLES[atributos['data-theme']][n] ?? '' });",
        # Como Chart.js 4: al crear un gráfico copia los colores por defecto adentro de sus escalas.
        "function Chart(lienzo, cfg) {",
        "  this.config = cfg; this.modos = []; this.update = modo => this.modos.push(modo);",
        "  Object.values(cfg.options.scales || {}).forEach(escala => {",
        "    ['ticks', 'title'].forEach(p => { escala[p] = Object.assign({ color: Chart.defaults.color }, escala[p]); });",
        "    ['grid', 'border'].forEach(p => { escala[p] = Object.assign({ color: Chart.defaults.borderColor }, escala[p]); });",
        "  });",
        "  Chart.instances[this.id = ++Chart.ultimo] = this;",
        "}",
        "Object.assign(Chart, { defaults: { font: {} }, instances: {}, ultimo: 0 });",
        "const window = { Chart }, localStorage = { setItem() {} };",
        "const ordenoData = null, pintarLeyendaRotativa = () => {}, renderRotativa = () => {}, esGrafica = () => false;",
        colores,
        funcion(html, "function baseOpts("), funcion(html, "function construirGrafica("), funcion(html, "function linea("),
        funcion(html, "function optsDobleEje("), funcion(html, "function agenteConfigGrafico("),
        boton,
        "const tocar = () => els['btn-tema'].handlers.click();",
        "console.log(JSON.stringify((() => {", despues, "})()));",
    ])
    r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


# Un gráfico de cada forma de poner color que usa la página.
GRAFICOS = """
const datos = { columns: ['dia', 'a', 'b'], rows: [['x', 1, 2], ['y', 3, 4]] };
const armar = () => ({
  torta: construirGrafica(datos, { tipo: 'pie', eje_x: 'dia', series: ['a'] }),
  area: construirGrafica(datos, { tipo: 'line', eje_x: 'dia', series: ['a'] }),
  barras: construirGrafica(datos, { tipo: 'bar', eje_x: 'dia', series: ['a', 'b'] }),
  dobleEje: { type: 'line', options: optsDobleEje('kg', 's'), data: { datasets: [
    linea('una', [1], SERIES[3], { pointBackgroundColor: [SERIES[0], css('--warning')], pointBorderColor: css('--surface-1') }),
    linea('con transparencia', [2], SERIES[1], { backgroundColor: SERIES[1] + '66' }),
    linea('total', [3], css('--text-primary'), { borderColor: css('--text-secondary'), backgroundColor: css('--accent') + '18' })] } },
  agente: agenteConfigGrafico({ tipo: 'line', etiquetas: ['x'], unidad: 'kg', series: [{ nombre: 'n', valores: [1] }] }, false),
});
const crear = () => Object.fromEntries(Object.entries(armar()).map(([nombre, cfg]) => [nombre, new Chart(null, cfg)]));
const foto = graficos => Object.fromEntries(Object.entries(graficos).map(([n, g]) => [n, [g.config.data.datasets, g.config.options]]));
"""


class SinElTemaDelSistema(unittest.TestCase):

    def test_ningun_codigo_de_la_pagina_pregunta_el_tema_del_sistema_operativo(self):
        for nombre, texto in codigo_de_la_pagina().items():
            with self.subTest(archivo=nombre):
                lineas = [f"{n}: {l.strip()[:90]}" for n, l in enumerate(texto.splitlines(), 1)
                          if "matchMedia" in l or "prefers-color-scheme" in l]
                self.assertEqual(lineas, [])

    def test_las_leyendas_en_html_no_se_quedan_con_el_color_del_tema_anterior(self):
        # Un color de serie metido como texto en un `style` no cambia solo: tiene que ir como var(--serie-N).
        fijo = re.compile(r"(?:background|color|border[\w-]*|fill|stroke)\s*[:=]\s*\"?[^;`'\"{}]*\$\{[^}]*\b(?:SERIES|rodColor|prodColor|diagColor)\b")
        for nombre, texto in codigo_de_la_pagina().items():
            with self.subTest(archivo=nombre):
                self.assertEqual(fijo.findall(texto), [])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Paleta(unittest.TestCase):

    def test_la_paleta_sale_del_tema_de_la_aplicacion(self):
        # En Node no hay matchMedia: si el color saliera del sistema operativo, esto ni correría.
        for tema, paleta in (("light", CLARA), ("dark", OSCURA)):
            with self.subTest(tema=tema):
                r = correr(tema, "return { series: SERIES, publicadas };")
                self.assertEqual(r["series"], paleta)
                self.assertEqual(r["publicadas"], {f"--serie-{i}": c for i, c in enumerate(paleta)})

    def test_el_boton_cambia_la_paleta_y_las_variables_de_las_leyendas(self):
        r = correr("dark", """
            tocar(); const uno = { series: [...SERIES], publicadas: { ...publicadas } };
            tocar(); return [uno, { series: SERIES, publicadas }];""")
        for visto, paleta in zip(r, (CLARA, OSCURA)):
            self.assertEqual(visto["series"], paleta)
            self.assertEqual(list(visto["publicadas"].values()), paleta)

    def test_al_imprimir_van_los_colores_del_tema_claro_aunque_la_app_este_en_oscuro(self):
        r = correr("dark", """
            const barras = agenteConfigGrafico({ tipo: 'bar', etiquetas: ['x'], series: [{ valores: [1] }, { valores: [2] }] }, true);
            const torta = agenteConfigGrafico({ tipo: 'pie', etiquetas: ['x', 'y'], series: [{ valores: [1, 2] }] }, true);
            return [barras.data.datasets.map(d => d.backgroundColor), torta.data.datasets[0].backgroundColor];""")
        self.assertEqual(r, [CLARA[:2], CLARA[:2]])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class BotonDeTema(unittest.TestCase):

    def test_los_graficos_ya_dibujados_quedan_como_recien_hechos_en_el_tema_nuevo(self):
        for tema in TEMAS:
            with self.subTest(desde=tema):
                r = correr(tema, GRAFICOS + """
                    const dibujados = crear();
                    const antes = JSON.stringify(foto(dibujados));
                    tocar();
                    const despues = foto(dibujados), modos = dibujados.torta.modos.slice();
                    const nuevos = crear();                        // los mismos, armados ya con el tema nuevo
                    const referencia = foto(nuevos);
                    Object.values(nuevos).forEach(g => delete Chart.instances[g.id]);
                    const visto = JSON.stringify(despues);
                    tocar();
                    return { antes: JSON.parse(antes), despues: JSON.parse(visto), referencia, vuelta: foto(dibujados), modos };""")
                self.assertNotEqual(r["antes"], r["despues"])
                for nombre in r["referencia"]:
                    with self.subTest(grafico=nombre):
                        self.assertEqual(r["despues"][nombre], r["referencia"][nombre])
                self.assertEqual(r["vuelta"], r["antes"])
                # 'none' dejaba los puntos con el estilo anterior (Chart.js 4 se lo guarda aparte).
                self.assertEqual(r["modos"], ["resize"])

    def test_no_toca_los_colores_que_no_dependen_del_tema_ni_los_datos(self):
        r = correr("light", """
            const fijos = ['#38bdf8', css('--critical'), css('--warning'), css('--good'), css('--violeta'), 'rgba(140,140,140,.35)', 'transparent'];
            const g = new Chart(null, { type: 'bar', options: baseOpts(false),
              data: { datasets: [{ data: [css('--surface-1'), 5], label: 'kg', backgroundColor: [...fijos] }] } });
            tocar();
            return { fijos, quedaron: g.config.data.datasets[0].backgroundColor, datos: g.config.data.datasets[0].data };""")
        self.assertEqual(r["quedaron"], r["fijos"])
        self.assertEqual(r["datos"], ["#FFFFFF", 5])

    def test_cada_color_del_tema_se_reconoce_sin_confundirlo_con_otro(self):
        # El botón reemplaza por valor: dos colores iguales, o uno que sirva para los dos temas, se mezclarían.
        r = correr("light", """
            const fijos = ['--violeta', '--good', '--warning', '--critical'].map(css);
            const claro = coloresDelTema(); tocar(); return { claro, oscuro: coloresDelTema(), fijos };""")
        todos = r["claro"] + r["oscuro"]
        for color in todos:
            self.assertRegex(color, r"^#[0-9a-fA-F]{6}$")
        self.assertEqual(len(todos), len(set(todos)))
        self.assertEqual(set(todos) & set(r["fijos"]), set())

    def test_toda_variable_de_color_que_usa_un_grafico_y_cambia_con_el_tema_se_repinta(self):
        temas = variables_css()
        usadas = {v for texto in codigo_de_la_pagina().values() for v in re.findall(r"\bcss\(\s*['\"](--[\w-]+)['\"]", texto)}
        repintadas = json.loads(re.search(r"^const VARS_DE_GRAFICO = (\[.*?\]);", pagina(), re.M).group(1).replace("'", '"'))
        pares = {(temas["light"][v], temas["dark"][v]) for v in repintadas}
        self.assertIn("--surface-1", usadas)
        for v in sorted(usadas):
            claro, oscuro = temas["light"].get(v), temas["dark"].get(v)
            if claro != oscuro:
                with self.subTest(variable=v):
                    self.assertIn((claro, oscuro), pares, f"{v} cambia con el tema: sumala a VARS_DE_GRAFICO")


if __name__ == "__main__":
    unittest.main()
