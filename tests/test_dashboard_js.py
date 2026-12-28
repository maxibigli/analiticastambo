"""El JavaScript real del Dashboard (`templates/_dashboard.html`) corrido con Node sobre un DOM de mentira y datos inventados.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_dashboard_js -v
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import dashboard_config as dc
import pagina_web

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
MALO = '<img src=x onerror="alert(1)">'

DIAS = [f"2026-12-{d:02d}" for d in range(8, 15)]
FUENTES = {
    "base": {"kpis": {"fecha_dato": DIAS[-1], "ordenos_ultimo_dia": 30, "animales_activos": 40, "prenadas": 12},
             "produccion": {"columns": ["fecha", "kg_leche"], "rows": [[d, 100 + i] for i, d in enumerate(DIAS)]},
             "reproduccion": {"columns": ["estado", "vacas"], "rows": [["Vacías", 10], [MALO, 30]]}},
    "prod": {"dias": [{"fecha": d, "kg_total": 100 + i, "promedio_kg": 40 + i, "vacas_ordenadas": 3, "kg_desconocida": 1}
                      for i, d in enumerate(DIAS)],
             "ayer": {"fecha": DIAS[-1], "kg_total": 106, "promedio_kg": 46, "vacas_ordenadas": 3, "kg_desconocida": 1},
             "variacion": {"kg_total": -2.5, "promedio_kg": 0, "vacas_ordenadas": 1}},
    "animales": {"vacas_ordeno": 20, "vacas_secas": 5, "novillas_prenadas": 4, "novillas_sin_prenar": 6, "dim_promedio": 180,
                 "pct_novillas_prenadas": 40.0, "pct_vacas_prenadas": 50.0},
    "duraciones": {"puntos": [{"fecha": d, "duraciones": [200, 210]} for d in DIAS], "calculando": False},
    "grupos": {"grupos": [1, 2], "nombres": {"1": MALO, "2": "Rodeo 2"},
               "detalle": {"columns": ["fecha", "grupo", "promedio_kg"],
                           "rows": [[d, g, 30 + g] for d in DIAS for g in (1, 2)]},
               "general": {"columns": ["fecha", "promedio_kg"], "rows": [[d, 31.5] for d in DIAS]}},
    "tablero": {"tarjetas": [{"clave": i["clave"], "valor": 3.14159, "unidad": i["unidad"], "decimales": 1, "color": "#123456",
                              "detalle": MALO, "falta": None, "calculando": False, "viejo": False, "hace": None}
                             for i in __import__("tablero").INDICADORES]},
    "embudo": {"mes": {"filas": [
        {"desde": "2026-01-01", "hasta": "2026-01-31", "aptas": 100, "inseminadas": 50, "prenadas": 20, "abortos": 2,
         "pct_insem": 50.0, "pct_concepcion": 40.0, "pct_prenadas": 20.0},
        {"desde": "2099-01-01", "hasta": "2099-01-31", "aptas": 100, "inseminadas": 90, "prenadas": 0, "abortos": 0,
         "pct_insem": 90.0, "pct_concepcion": 0.0, "pct_prenadas": 0.0}]}},
    "partos": {"proyeccion": [{"mes": "2026-12", "partos_totales": 3, "secados": 1, "vo_total": 20},
                              {"mes": "2027-01", "partos_totales": 7, "secados": 2, "vo_total": 25}]},
    "analisis": {"rodeo": [{"fecha": DIAS[-1], "grupo": MALO, "numero": 1, "vacas": 8, "vacas_v": 8, "kg_v": 300}],
                 "del": [{"fecha": DIAS[-1], "banda": "0-30", "lact": "1", "vacas_v": 4, "kg_v": 120}], "bandas": ["0-30", "31-60"]},
    "tareas": {"calculando": False, "tareas": [
        {"id": "para_inseminar", "titulo": "Vacas para inseminar", "cantidad": 7, "columns": ["vaca"], "rows": [[n] for n in range(101, 108)]},
        {"id": "para_secar", "titulo": "Vacas para secar", "cantidad": 0, "columns": ["vaca"], "rows": []},
        {"id": "retiro_leche", "titulo": MALO, "cantidad": 1, "columns": ["vaca", "diagnostico"], "rows": [[77, MALO]]},
        {"id": "mantenimiento", "titulo": "Mantenimiento", "cantidad": 0, "columns": [], "rows": [], "problema": MALO}]},
    "rcs": {"filas": [{"fecha": "2026-11-01", "vacas": 10, "suma_scc": 2000000, "altas": 2}]},
}

ARNES = r"""
const entrada = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const cajas = {};
const caja = () => ({ innerHTML: '', textContent: '', hidden: false, disabled: false, lienzo: false, addEventListener(que, f) { (this.oyentes ||= {})[que] = f; }, append(...h) { this.hijos = h; },
  querySelector() { this.lienzo = true; return {}; } });
global.document = { getElementById: k => (cajas[k] ||= caja()), body: { classList: { add() {}, remove() {} } } };
global.window = {};
global.PAGINAS_VISIBLES = entrada.paginas;
global.enlaceRP = v => `<a class="rp-link">${v}</a>`;
global.ordenarTareas = new Function(entrada.orden + '; return ordenarTareas;')();
global.tamboActual = 'x';
global.escHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
global.fmt = n => typeof n === 'number' ? n.toLocaleString('es-AR', { maximumFractionDigits: 1 }) : (n ?? '');
global.css = () => '#000000';
global.SERIES = ['#111111', '#222222', '#333333'];
const graficos = [];
global.Chart = class { constructor(_, cfg) { graficos.push(cfg); } destroy() {} };
const pedidas = [];
const mandado = [];
global.pedirJSON = async (url, op) => {
  if (op && op.body) mandado.push(JSON.parse(op.body));
  pedidas.push(url.split('?')[0]);
  if (url.startsWith('/api/dashboard/config')) return entrada.config;
  const [nombre] = Object.entries(window.dashboard.FUENTES).find(([, r]) => url.startsWith(r.split('?')[0] + '?'));
  return entrada.fuentes[nombre];
};
eval(entrada.js);
(async () => {
  await window.dashboard.cargar();
  await new Promise(r => setTimeout(r, 50));
  if (entrada.despues) { await new Function('cajas', 'entrada', `return (async () => {${entrada.despues}})()`)(cajas, entrada); await new Promise(r => setTimeout(r, 50)); }
  const orden = (cajas['pd-bloques'].hijos || []).map(h => Object.keys(cajas).find(k => cajas[k] === h));
  const tarjetas = {};
  for (const t of entrada.config.tarjetas) tarjetas[t.clave] = cajas['db-w-' + t.clave];
  process.stdout.write(JSON.stringify({ orden, mandado, bloques: (cajas['db-bloques'] || {}).innerHTML, estado: cajas['db-estado'].textContent, tarjetas, pedidas, graficos: graficos.map(g => ({ type: g.type, n: g.data.datasets.length })),
    fecha: cajas['db-fecha'].innerHTML, portada: Object.fromEntries(['pd-dia', 'pd-tareas', 'pd-rodeos'].map(k => [k, cajas[k]])), lectores: [...Object.keys(window.dashboard.NUMEROS), ...Object.keys(window.dashboard.GRAFICOS)] }));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class ElDashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(RAIZ, "templates", "_dashboard.html"), encoding="utf-8") as f:
            cls.js = re.search(r"<script>(.*)</script>", f.read(), re.S).group(1)
        fuente = pagina_web.fuente()                        # el orden de las tareas lo comparte con la pantalla Tareas
        i = fuente.index("const ORDEN_TAREAS")
        cls.orden = fuente[i:fuente.index("\n}\n", i) + 3]

    def correr(self, tarjetas, fuentes=None, paginas=("dashboard", "tareas"), portada=None, despues=""):
        config = {"tarjetas": tarjetas, "catalogo": dc.catalogo(), "areas": dc.AREAS, "modelos": dc.MODELOS, "nombre": "X",
                  "portada": portada or dc.PORTADA_FABRICA, "portada_fabrica": dc.PORTADA_FABRICA, "bloques": dc.BLOQUES, "listas_tareas": dc.LISTAS_DE_TAREAS}
        if portada == "servidor viejo":
            for k in ("portada", "portada_fabrica", "bloques", "listas_tareas"):
                config.pop(k)
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "arnes.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(ARNES)
            p = subprocess.run([NODE, ruta], input=json.dumps({"js": self.js, "config": config, "fuentes": fuentes or FUENTES,
                                                                  "paginas": list(paginas), "orden": self.orden, "despues": despues}),
                               capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("dashboard ", p.stderr, "un lector falló")
        return json.loads(p.stdout)

    def test_cada_clave_del_catalogo_tiene_su_lector(self):
        lectores = set(self.correr([])["lectores"])
        self.assertEqual(lectores, {c["clave"] for c in dc.CATALOGO})

    def test_cada_tarjeta_se_dibuja_en_cada_forma_con_sus_datos(self):
        for vuelta in range(max(len(c["tipos"]) for c in dc.catalogo())):
            elegidas = [{"clave": c["clave"], "tipo": c["tipos"][vuelta % len(c["tipos"])], "ancho": 1,
                         "periodo": c["periodo"]} for c in dc.catalogo()]
            r = self.correr(elegidas)
            for t in elegidas:
                caja = r["tarjetas"][t["clave"]]
                html = caja["innerHTML"]
                que = (t["clave"], t["tipo"])
                for falla in ("No se pudo armar", "No disponible", "Sin datos", "Cargando", "undefined", "NaN", "[object"):
                    self.assertNotIn(falla, html, que)
                if t["tipo"] in ("tabla", "ranking") or t["clave"] in {c["clave"] for c in dc.catalogo() if c["forma"] == "numero"}:
                    self.assertFalse(caja["lienzo"], que)
                else:
                    self.assertTrue(caja["lienzo"], que)
                self.assertNotIn("<img", html, que)

    def test_solo_pide_las_fuentes_de_lo_que_se_ve(self):
        r = self.correr([{"clave": "g_rcs", "tipo": "linea", "ancho": 1, "periodo": None}])
        self.assertEqual(r["pedidas"], ["/api/dashboard/config", "/api/salud/rcs_historico", "/api/dashboard",
                                         "/api/resumen/produccion", "/api/resumen/produccion_grupo", "/api/tareas"])

    def test_la_portada_cuenta_el_ultimo_dia_completo(self):
        prod = {**FUENTES["prod"], "dias": [{"fecha": d, "kg_total": 24000 if d != DIAS[-1] else 25200} for d in DIAS],
                "ayer": {"fecha": DIAS[-1], "kg_total": 25200, "vacas_ordenadas": 700, "promedio_kg": 36, "kg_desconocida": 310}}
        html = self.correr([], {**FUENTES, "prod": prod})["portada"]["pd-dia"]["innerHTML"]
        self.assertIn("25.200 kg de leche el lunes 14 de diciembre", html)
        self.assertIn("1.200 kg más (5 %) que el promedio de los 6 días anteriores", html)
        self.assertIn("310 kg sin vaca identificada", html)
        self.assertEqual(html.count('class="pd-col'), 7)

    def test_la_portada_sin_datos_lo_dice_y_no_inventa_un_cero(self):
        html = self.correr([], {**FUENTES, "prod": {"dias": [], "ayer": None}})["portada"]["pd-dia"]["innerHTML"]
        self.assertIn("Todavía no hay un día completo", html)

    def test_lo_que_hay_para_resolver_va_por_urgencia_y_escapado(self):
        html = self.correr([])["portada"]["pd-tareas"]["innerHTML"]
        self.assertLess(html.index('data-tarea="retiro_leche"'), html.index('data-tarea="para_inseminar"'))
        self.assertNotIn("para_secar", html)                       # sin vacas no ocupa lugar
        self.assertIn("No se pudo leer", html)                      # una lista que falló no se confunde con «nada pendiente»
        self.assertIn("y 2 más", html)
        self.assertNotIn("<img", html)

    def test_sin_permiso_de_tareas_no_se_piden_ni_se_muestran(self):
        r = self.correr([], paginas=("dashboard",))
        self.assertNotIn("/api/tareas", r["pedidas"])
        self.assertTrue(r["portada"]["pd-tareas"]["hidden"])

    def test_los_rodeos_se_comparan_con_sus_dias_anteriores(self):
        filas = [[d, 1, 30] for d in DIAS[:-1]] + [[DIAS[-1], 1, 28.5]]
        grupos = {**FUENTES["grupos"], "grupos": [1], "detalle": {"columns": ["fecha", "grupo", "promedio_kg"], "rows": filas}}
        html = self.correr([], {**FUENTES, "grupos": grupos})["portada"]["pd-rodeos"]["innerHTML"]
        self.assertIn("−1,5", html)
        self.assertIn("db-baja", html)
        self.assertNotIn("<img", html)

    def test_la_portada_sigue_el_orden_y_pide_solo_lo_suyo(self):
        r = self.correr([], portada=[{"clave": "rodeos", "ancho": 1}, {"clave": "dia", "ancho": 2, "dibujo": "texto"}, {"clave": "indicadores", "ancho": 2}])
        self.assertEqual(r["orden"], ["pd-rodeos", "pd-dia"])
        self.assertEqual(r["pedidas"], ["/api/dashboard/config", "/api/resumen/produccion", "/api/resumen/produccion_grupo"])
        self.assertTrue(r["portada"]["pd-tareas"]["hidden"])
        self.assertIn("pd-ancho", r["portada"]["pd-rodeos"]["className"])       # sin compañero al lado, no deja media pantalla vacía
        self.assertNotIn("pd-dias", r["portada"]["pd-dia"]["innerHTML"])

    def test_de_fabrica_tareas_y_rodeos_van_lado_a_lado(self):
        r = self.correr([{"clave": "dim", "tipo": "numero", "ancho": 1, "periodo": None}])
        self.assertEqual(r["orden"], ["pd-dia", "pd-tareas", "pd-rodeos", "pd-indicadores"])
        self.assertNotIn("pd-ancho", r["portada"]["pd-tareas"]["className"] + r["portada"]["pd-rodeos"]["className"])

    def test_se_eligen_las_listas_y_cuantas_vacas(self):
        portada = [{"clave": "tareas", "ancho": 2, "vacas": 3, "ocultas": ["mantenimiento", "retiro_leche"]}, {"clave": "indicadores", "ancho": 2}]
        html = self.correr([], portada=portada)["portada"]["pd-tareas"]["innerHTML"]
        self.assertIn("y 4 más", html)
        self.assertNotIn("retiro_leche", html)
        self.assertNotIn("mantenimiento", html)

    def test_lo_que_todavia_no_tiene_datos_no_se_muestra_como_falla(self):
        tareas = {"tareas": [{"id": "renguera", "titulo": "Renguera", "cantidad": 0, "columns": [], "rows": [], "problema": "Todavía no llegaron pasadas.", "sin_datos": True}]}
        html = self.correr([], {**FUENTES, "tareas": tareas})["portada"]["pd-tareas"]["innerHTML"]
        self.assertIn("Todavía no llegaron pasadas.", html)
        self.assertNotIn("No se pudo leer", html)

    def test_con_el_servidor_sin_reiniciar_se_ve_la_de_siempre(self):
        r = self.correr([], portada="servidor viejo", despues="cajas['db-personalizar'].oyentes.click();")
        self.assertEqual(r["orden"], ["pd-dia", "pd-tareas", "pd-rodeos"])
        self.assertEqual(r["bloques"], "")

    def test_editar_y_guardar_la_portada(self):
        r = self.correr([], despues="""
          const caja = cajas['db-bloques'], accion = (b, a) => caja.oyentes.click({ target: { closest: s => s === '[data-b]' ? { dataset: { b } }
            : { dataset: { accion: a }, closest: () => ({ dataset: { b } }) } } });
          const cambiar = (dataset, extra) => caja.oyentes.change({ target: { dataset, ...extra } });
          cajas['db-personalizar'].oyentes.click();
          accion('dia', 'quitar'); accion('rodeos', 'subir');
          cambiar({ lista: 'renguera' }, { checked: false });
          cambiar({ campo: 'vacas' }, { value: '10', closest: () => ({ dataset: { b: 'tareas' } }) });
          cambiar({ bloque: 'dia' });
          await cajas['db-guardar'].oyentes.click();""")
        self.assertEqual(r["mandado"], [{"tarjetas": [], "portada": [
            {"clave": "rodeos", "ancho": 1}, {"clave": "tareas", "ancho": 1, "vacas": 10, "ocultas": ["renguera"]},
            {"clave": "dia", "ancho": 2, "dibujo": "columnas"}, {"clave": "indicadores", "ancho": 2}]}])

    def test_los_numeros(self):
        claves = ["kg_dia", "sin_identificar", "tasa_prenez", "partos_prox", "tab:rutina_score"]
        r = self.correr([{"clave": c, "tipo": "numero", "ancho": 1, "periodo": None} for c in claves])
        html = {c: r["tarjetas"][c]["innerHTML"] for c in claves}
        self.assertIn("106<small>kg</small>", html["kg_dia"])
        self.assertIn("▼ 2,5 kg", html["kg_dia"])
        self.assertIn("0,9<small>%</small>", html["sin_identificar"])
        # El mes que todavía no tiene chequeos queda afuera: 20 de 100, no 20 de 200.
        self.assertIn("20<small>%</small>", html["tasa_prenez"])
        self.assertIn(">7<", html["partos_prox"])
        self.assertIn("3,1", html["tab:rutina_score"])
        self.assertIn("lun 14/12", r["fecha"])

    def test_sin_dato_va_un_guion_sin_unidad(self):
        r = self.correr([{"clave": "kg_dia", "tipo": "numero", "ancho": 1, "periodo": None}],
                        {**FUENTES, "prod": {"dias": [], "ayer": None, "variacion": None}})
        self.assertIn('class="db-valor">—</div>', r["tarjetas"]["kg_dia"]["innerHTML"])

    def test_el_periodo_recorta_la_serie(self):
        base = {**FUENTES["base"], "produccion": {"columns": ["fecha", "kg_leche"],
                "rows": [[f"2026-11-{d:02d}", d] for d in range(1, 31)]}}
        r = self.correr([{"clave": "g_prod_30d", "tipo": "tabla", "ancho": 1, "periodo": 7}], {**FUENTES, "base": base})
        self.assertEqual(r["tarjetas"]["g_prod_30d"]["innerHTML"].count("<tr><td>"), 7)


if __name__ == "__main__":
    unittest.main()
