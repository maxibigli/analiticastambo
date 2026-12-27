"""Análisis Reproductivo › «Resultados», y que al cambiar de tambo no quede nada del anterior en ninguna pestaña.

Corre con Node el JavaScript REAL de la página (los cinco archivos de Análisis Reproductivo), sin navegador.
"""
import json
import os
import re
import unittest
from unittest import mock

import preneces
import reproduccion
from tests.test_podal_pantalla import DOM, MALO
from tests.test_salud_produccion_fechas import NODE
from tests.test_salud_resumen import _funcion, _node

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _js(nombre):
    with open(os.path.join(RAIZ, "static", "js", "pagina", nombre + ".js"), encoding="utf-8") as f:
        return f.read()


def armar(*args):
    with mock.patch.object(reproduccion, "_leer", return_value={}):   # las metas de fábrica, no las de esta instalación
        return reproduccion.armar(*args)


def resultados(**cambios):
    v1 = {c["clave"]: c["meta_defecto"] or 50 for c in reproduccion.CATALOGO if c["confianza"] != "sin_datos"}
    d = armar(v1, dict(v1, **cambios), {"desde": "2025-01-01", "hasta": "2025-12-31", "rebano": 1},
                           {"desde": "2026-01-01", "hasta": "2026-12-24", "rebano": 1}, 53, 21)
    return json.loads(json.dumps(d))


BASE = """
globalThis.SERIES = Array(8).fill('#123456'); globalThis.guardado = {};
globalThis.localStorage = { getItem: k => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v; } };
document.querySelectorAll = () => []; document.querySelector = () => null;
const graficos = []; class Chart { constructor(c, cfg) { graficos.push(cfg); } destroy() {} static getChart() { return null; } }
globalThis.hoyISO = () => '2026-12-24'; globalThis.menosDias = () => '2025-12-24';
globalThis.conectarSelectorTipo = () => {}; globalThis.DEMORA = ''; globalThis.activarAPedido = () => {};
globalThis.inseminacion = { olvidar() {}, parar() {}, tieneDatos: () => true }; globalThis.reporteRepro = globalThis.inseminacion;
const pedidos = []; let responder = async () => ({}); globalThis.pedirJSON = url => { pedidos.push(url); return responder(url); };
const nativo = document.getElementById;
document.getElementById = id => { const e = nativo(id); if (!('options' in e)) Object.defineProperty(e, 'options', { get: () => e.innerHTML ? [1] : [] }); return e; };
"""


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Pagina(unittest.TestCase):
    def correr(self, pasos):
        paginas = "".join(_js(n) for n in ("reproduccion", "repro_prenez", "repro_partos_y_bajas", "repro_gestacion_y_performance", "proyeccion"))
        comun = DOM + BASE + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {"))
        return json.loads(_node(comun + paginas + "\n(async () => {" + pasos + "})();"))


class Resultados(Pagina):
    def ver(self, d, vista="vu"):
        return self.correr(f"""guardado.repro_vista = {json.dumps(vista)};
            reproRebanos = [{{ herd: 1, nombre: {json.dumps(MALO)}, es_el_tambo: true }}];
            pintarRepro({json.dumps(d)});
            console.log(JSON.stringify({{ html: els['repro-tabla'].innerHTML, info: els['repro-info'].textContent, graficos: graficos.length }}));""")

    def test_primero_lo_mas_lejos_de_la_meta(self):
        html = self.ver(resultados(prenez_300_l1=9, pct_prenadas=44))["html"]
        lejos = html[html.index("Lo que está más lejos"):html.index("Todos los indicadores")]
        filas = re.findall(r"<tr><td[^>]*>(.*?)<small>", lejos)
        self.assertEqual(filas[0], "% Preñez a 300 DEL - Lact = 1")
        self.assertLessEqual(len(filas), 6)

    def test_lo_que_no_se_puede_medir_se_nombra_y_no_se_dibuja(self):
        html = self.ver(resultados())["html"]
        self.assertIn("Sin dato para medir: Tasa concepción: 1er Serv, Lact = 1", html)
        self.assertEqual(html.count("1er Serv (Novillas)"), 1)

    def test_las_cuatro_vistas_con_fechas_con_dia_y_todo_escapado(self):
        d = resultados()
        d["secciones"][0]["seccion"] = d["secciones"][0]["subsecciones"][0]["items"][0]["label"] = MALO
        for vista in ("vu", "tarj", "red", "lin", "constructor"):
            with self.subTest(vista=vista):
                r = self.ver(d, vista)
                self.assertIn("del mié 01/01/2025 al mié 31/12/2025", r["html"])
                self.assertNotIn("<img", r["html"].lower())
                self.assertNotRegex(r["html"], r"undefined|NaN| · ")
                self.assertGreaterEqual(r["graficos"], 4 if vista == "lin" else 1)

    def test_sin_ningun_dato_lo_dice(self):
        d = armar({}, {}, {"desde": "2025-01-01", "hasta": "2025-12-31", "rebano": 1},
                               {"desde": "2026-01-01", "hasta": "2026-12-24", "rebano": 1}, 53, 21)
        r = self.ver(d)
        self.assertIn("No hay datos para medir ningún indicador", r["html"])
        self.assertEqual(r["graficos"], 0)
        self.assertNotIn("0 de 0", r["html"])

    def test_la_diferencia_de_un_porcentaje_va_en_puntos(self):
        html = self.ver(resultados(pct_prenadas=52.9), "tarj")["html"]
        self.assertIn("Subió 7,9 puntos contra el período 1", html)

    def test_el_grafico_de_cambios_dice_de_que_tasa_es(self):
        r = self.correr(f"reproRebanos = []; pintarRepro({json.dumps(resultados())}); console.log(JSON.stringify(graficos[0].data.labels));")
        self.assertEqual(len(r), len(set(r)))
        self.assertTrue(any(x.startswith("Abortos: Lact=1") for x in r), r)

    def test_los_rebanos_se_piden_de_nuevo_en_cada_tambo(self):
        r = self.correr("""responder = async u => ({ rebanos: [{ herd: u.includes('tambo=a') ? 1 : 7, nombre: 'R', animales: 5, es_el_tambo: true }] });
            await cargarRebanos(); const antes = els['repro-r1'].innerHTML;
            tamboActual = 'b'; olvidarRepro(); const vacio = els['repro-r1'].innerHTML;
            await cargarRebanos();
            console.log(JSON.stringify([antes, vacio, els['repro-r1'].innerHTML, pedidos.length]));""")
        self.assertIn('value="1"', r[0])
        self.assertEqual(r[1], "")
        self.assertIn('value="7"', r[2])
        self.assertEqual(r[3], 2)

    def test_si_la_lista_de_rebanos_falla_se_vuelve_a_pedir(self):
        r = self.correr("""responder = async () => { throw new Error('x'); };
            await cargarRebanos(); await cargarRebanos(); console.log(JSON.stringify(pedidos.length));""")
        self.assertEqual(r, 2)

    def test_ninguna_pestana_pinta_una_respuesta_del_tambo_anterior(self):
        for funcion, datos, info in (("cargarRepro", None, "repro-info"), ("cargarPreneces", "prenDatos", "pren-info"),
                                     ("cargarPerformance", "perfDatos", "perf-info"), ("cargarPartosSecados", "psDatos", "ps-info"),
                                     ("cargarBajasTerneros", "bjDatos", "bj-info"), ("cargarTasaPrenez", "tpDatos", "tp-info"),
                                     ("cargarGestacion", "gsDatos", "gs-info"), ("cargarProyeccion", "proyDatos", "proy-info")):
            for falla in (False, True):
                with self.subTest(funcion=funcion, falla=falla):
                    r = self.correr(f"""let soltar; reproRebanos = [];
                        responder = () => new Promise((si, no) => {{ soltar = () => {'no(new Error("viejo"))' if falla else 'si({})'}; }});
                        const p = {funcion}(); await pausa();
                        tamboActual = 'b'; olvidarRepro(); soltar(); await p;
                        console.log(JSON.stringify([els['{info}'].textContent, els['{info}'].innerHTML, {datos or 'null'}, pedidos.length, graficos.length]));""")
                    self.assertEqual(r[2:], [None, 1, 0])
                    self.assertNotIn("viejo", r[0])


def concepciones(filas_deo, filas_mes, tipo="vacas"):
    cols = ["tramo", "l1", "l2", "vaquillonas"]
    return {"desde": "2025-12-24", "hasta": "2026-12-24",
            "deo": preneces.analizar({"columns": cols, "rows": filas_deo}, "deo", tipo),
            "mes": preneces.analizar({"columns": cols, "rows": filas_mes}, "mes", tipo)}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class IndicadoresDePrenez(Pagina):
    def ver(self, d, dim="deo", hoy="2026-12-24"):
        return self.correr(f"""globalThis.hoyISO = () => {json.dumps(hoy)}; globalThis.menosDias = (d, n) =>
              new Date(Date.parse(d) - n * 864e5).toISOString().slice(0, 10);
            prenDatos = {json.dumps(d)}; prenDim = {json.dumps(dim)}; els['pren-cuerpo'] = {{ hidden: true }};
            let oculto = null; globalThis.dibujar = (...a) => {{ oculto = els['pren-cuerpo'].hidden; cfg = a[2]; return {{ destroy() {{}} }}; }};
            let cfg = null; pintarPreneces();
            console.log(JSON.stringify({{ cifras: els['pren-cifras'].innerHTML, aviso: els['pren-aviso'].innerHTML, tabla: els['pren-tabla'].innerHTML,
              info: els['pren-info'].textContent, detalle: els['pren-detalle'].hidden, oculto, etiquetas: cfg && cfg.data.labels }}));""")

    def test_cifras_tabla_y_sin_dato(self):
        r = self.ver(concepciones([["0-100", 30, 40, 0], ["101-130", 10, 58, 0], ["sin dato", 0, 2, 0]], [["2026-07", 40, 100, 0]]))
        self.assertIn("<b>75%</b>", r["cifras"])
        self.assertIn("<b>40%</b>", r["cifras"])
        self.assertIn("De 2 preñeces de vacas no está cargado el parto", r["aviso"])
        self.assertIs(r["oculto"], False)
        self.assertEqual(r["etiquetas"], ["0-100", "101-130", "Sin dato"])
        self.assertNotRegex(r["cifras"] + r["tabla"], r"undefined|NaN| %")

    def test_vaquillonas_por_dias_manda_a_mirar_por_mes(self):
        d = concepciones([["sin dato", 0, 0, 25]], [["2026-07", 0, 0, 25]], "vaquillonas")
        r = self.ver(d)
        self.assertTrue(r["detalle"])
        self.assertIn("Miralas por mes", r["aviso"])
        r = self.ver(d, "mes")
        self.assertFalse(r["detalle"])
        self.assertNotIn("Miralas", r["aviso"])

    def test_avisa_que_lo_reciente_esta_incompleto_solo_si_lo_es(self):
        d = concepciones([["0-100", 3, 4, 0]], [["2026-07", 3, 4, 0]])
        self.assertIn("últimos dos meses", self.ver(d)["aviso"])
        self.assertNotIn("últimos dos meses", self.ver(d, hoy="2027-06-01")["aviso"])

    def test_sin_preneces_lo_dice(self):
        r = self.ver(concepciones([], []))
        self.assertTrue(r["detalle"])
        self.assertIn("No hay preñeces confirmadas", r["info"])

    def test_si_cambia_el_filtro_la_respuesta_vieja_no_pisa_a_la_nueva(self):
        d = concepciones([["0-100", 3, 4, 0]], [["2026-07", 3, 4, 0]])
        r = self.correr(f"""reproRebanos = []; const sueltas = []; responder = () => new Promise(si => sueltas.push(si));
            const vieja = cargarPreneces(); await pausa(); const nueva = cargarPreneces(); await pausa();
            sueltas[1]({json.dumps(dict(d, hasta="2026-11-30"))}); await nueva; sueltas[0]({json.dumps(d)}); await vieja;
            console.log(JSON.stringify(prenDatos.hasta));""")
        self.assertEqual(r, "2026-11-30")


if __name__ == "__main__":
    unittest.main()
