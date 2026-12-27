"""Salud del rodeo › «Problemas podales»: lo que mide la Jetson y el módulo anterior.

Corre con Node el JavaScript REAL de `templates/_podal_jetson.html` y de la página, sin navegador.
"""
import json
import os
import re
import unittest

from tests.test_salud_produccion_fechas import NODE
from tests.test_salud_resumen import FUENTE, _funcion, _node

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MALO = '<img src=x onerror=alert(1)>'

DOM = """
const els = {}, escuchas = {};
const nuevo = id => { const e = { id, value: '', textContent: '', style: {}, hidden: false, veces: 0, _h: '',
    addEventListener: (t, f) => { escuchas[id + ':' + t] = f; }, removeAttribute(a) { delete this[a]; } };
  Object.defineProperty(e, 'innerHTML', { get: () => e._h, set: v => { e._h = v; e.veces++; } }); return e; };
globalThis.document = { getElementById: id => els[id] ??= nuevo(id) };
globalThis.window = globalThis;
globalThis.tamboActual = 'a';
globalThis.enlaceRP = () => null; globalThis.css = () => '#000';
globalThis.baseOpts = () => ({ plugins: { legend: { labels: {} } }, scales: { x: {}, y: {} } });
const dibujados = []; globalThis.dibujar = (id, ref, cfg) => { dibujados.push(id); return { destroy() {} }; };
const pausa = () => new Promise(r => setTimeout(r, 5));
"""


def _comun():
    return DOM + _funcion("function fmt(n) {") + _funcion("function escHtml(s) {") + _funcion("function valorTarea(v) {")


def _lecturas(vaca=101, n=1):
    return {"dias": 7, "desde": "2026-12-19", "vaca": None,
            "resumen": {"pasadas": n, "vacas": n, "sin_identificar": 0, "identificadas_delpro": n, "puntaje_promedio": 3.5,
                        "confianza_promedio": 0.8, "distribucion": [0, 0, 0, n, 0], "truncado": False},
            "lecturas": [{"momento": "2026-12-24T06:10:00", "vaca": vaca, "puntaje": 3.5, "confianza": 0.8, "camara": MALO, "modelo": MALO,
                          "identificada_por": "delpro", "probabilidad": 0.95, "clip": None, "datos": {"x": MALO}}] * n}


RESPUESTAS = {
    "/api/ia/renguera/lecturas": _lecturas(),
    "/api/ia/renguera/evolucion": {"desde": "2026-12-23", "hasta": "2026-12-24", "agrupar": "dia", "truncado": False,
                                   "periodos": [{"inicio": "2026-12-24", "pasadas": 1, "vacas": 1, "puntaje_promedio": 3.5,
                                                 "pasadas_por_clase": [0, 0, 0, 1, 0], "vacas_por_clase": [0, 0, 0, 1, 0]}],
                                   "total": {"pasadas": 1, "vacas": 1, "puntaje_promedio": 3.5, "pasadas_por_clase": [0, 0, 0, 1, 0],
                                             "vacas_por_clase": [0, 0, 0, 1, 0]}},
    "/api/ia/renguera": {"habilitada": True, "pasadas": 1, "a_revisar": [
        {"vaca": 101, "marcadas": 2, "pasadas": 3, "maximo": 4.5, "ultimo": 4.0, "ultima_vez": "2026-12-24T06:10:00"}]},
    "/api/ia/equipo": {"con_clave": True, "jetson": {"host": "192.168.1.50", "camaras": [{"id": "c1", "nombre": "Puerta"}],
                                                     "procesos": {"renguera": {"camara": "c1"}}}},
}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaJetson(unittest.TestCase):
    def correr(self, pasos):
        with open(os.path.join(RAIZ, "templates", "_podal_jetson.html"), encoding="utf-8") as f:
            html = f.read()
        script = html[html.index("<script>") + len("<script>"):html.index("</script>")]
        return json.loads(_node(_comun() + f"""
            const respuestas = {json.dumps(RESPUESTAS)};
            let demora = null;
            globalThis.pedirJSON = async url => {{ const r = respuestas[url.split('?')[0]]; if (demora && !url.includes('equipo')) await demora;
              if (r.falla) throw new Error(r.falla); return structuredClone(r); }};
            let vuelta; globalThis.refrescoSinSolape = fn => {{ vuelta = fn; }};
            globalThis.avisoPodalVacio = () => {{}};
            document.getElementById('pj-dias').value = '7'; document.getElementById('pje-periodo').value = '30';
            document.getElementById('pje-contar').value = 'vacas'; document.getElementById('pje-vista').value = 'barras';
            {script}
            (async () => {{ await podalJetsonIniciar(); await vuelta(); {pasos}
              process.stdout.write(JSON.stringify({{ dibujados, veces: els['pj-lista'].veces,
                ...Object.fromEntries(Object.values(els).map(e => [e.id, e.innerHTML || e.textContent])),
                src: els['pj-img'].src ?? null }})); }})();"""))

    def test_primero_las_vacas_para_revisar_y_cada_pasada_con_su_fecha(self):
        p = self.correr("")
        self.assertIn("2 de 3", p["pj-revisar"])
        self.assertIn("jue 24/12/2026 06:10", p["pj-revisar"])
        self.assertIn("jue 24/12/2026 06:10", p["pj-lista"])
        self.assertIn("80%", p["pj-lista"])
        self.assertEqual(p["dibujados"], ["pje-chart"])

    def test_lo_que_llega_del_servidor_entra_escapado(self):
        p = self.correr("")
        self.assertNotIn("<img", p["pj-lista"])
        self.assertIn("&lt;img", p["pj-lista"])

    def test_si_no_cambio_nada_no_se_vuelve_a_pintar(self):
        """Se relee cada 10 s: repintar hacía saltar la lista al principio mientras se la recorría."""
        p = self.correr("await vuelta(); await vuelta();")
        self.assertEqual((p["veces"], p["dibujados"]), (1, ["pje-chart"]))

    def test_al_cambiar_de_tambo_no_queda_nada_del_anterior(self):
        p = self.correr("els['pj-img'].src = 'foto'; tamboActual = 'b'; podalJetsonOlvidar();")
        self.assertIsNone(p["src"])
        for bloque in ("pj-lista", "pj-resumen", "pj-distribucion", "pje-tabla", "pje-estado"):
            self.assertEqual(p[bloque], "", bloque)
        self.assertNotIn("101", p["pj-revisar"])

    def test_una_respuesta_del_tambo_anterior_no_se_pinta(self):
        p = self.correr("""let soltar; demora = new Promise(r => { soltar = r; });
            respuestas['/api/ia/renguera/lecturas'].lecturas[0].vaca = 999; const v = vuelta(); await pausa();
            tamboActual = 'b'; podalJetsonOlvidar(); soltar(); await v;""")
        self.assertEqual(p["pj-lista"], "")
        self.assertNotIn("101", p["pj-revisar"])

    def test_si_falla_no_quedan_las_cuentas_de_otro_periodo(self):
        p = self.correr("respuestas['/api/ia/renguera/lecturas'] = { falla: 'se cortó' }; escuchas['pj-dias:change'](); await pausa();")
        self.assertIn("se cortó", p["pj-lista"])
        self.assertEqual(p["pj-resumen"], "")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElModuloAnterior(unittest.TestCase):
    def test_escapa_el_motivo_y_el_error(self):
        desde = FUENTE.index("const colorPodal = ")
        codigo = (_comun() + FUENTE[desde:FUENTE.index("let chartPodal = null;", desde)] + _funcion("function avisoPodalVacio() {")
                  + _funcion("function pintarPodalCamaras(estado) {") + f"""
            const malo = {json.dumps(MALO)};
            pintarPodalCamaras({{ habilitado: true, activa: true, ultimo_error: malo }});
            pintarPodalRecientes([{{ ts: '2026-12-24 06:10:00', rp: 7, score: 4, motivos: [malo, 'lomo'] }}]);
            pintarPodal({{ vacas: [{{ rp: 7, score_reciente: 4, score_referencia: 2, tendencia: 2, n_lecturas: 3, motivos: [malo] }}] }});
            process.stdout.write(['podal-camaras', 'podal-recientes', 'podal-cuerpo'].map(i => els[i].innerHTML).join('|'));""")
        html = _node(codigo)
        self.assertEqual(html.count("&lt;img"), 3)
        self.assertIsNone(re.search(r"<img", html))
        self.assertIn("jue 24/12/2026 06:10", html)

    def test_sin_camaras_la_pestana_lo_dice(self):
        html = _node(_comun() + _funcion("function avisoPodalVacio() {") + _funcion("function pintarPodalCamaras(estado) {") + """
            document.getElementById('podal-jetson').hidden = true; pintarPodalCamaras({ habilitado: false });
            const sin = els['podal-nada'].hidden; els['podal-jetson'].hidden = false; avisoPodalVacio();
            process.stdout.write(JSON.stringify([sin, els['podal-nada'].hidden]));""")
        self.assertEqual(json.loads(html), [False, True])
