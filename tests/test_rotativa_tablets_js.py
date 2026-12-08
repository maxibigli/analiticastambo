"""Lo que muestra la tablet de la rotativa y lo que pasa al tocar una vaca (06/12/2026).

El JavaScript REAL (`static/js/rotativa_dibujo.js`, el mismo dibujo de la web; `static/js/historial_vaca.js`, la misma ficha de la
vaca; y `static/js/rotativa_tablet.js`) se ejecuta con Node sobre un DOM, un servidor, un Chart.js y unos temporizadores de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_tablets_js -v
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)

COLUMNAS = ["posicion", "rp", "grupo", "dias", "permiso", "tratamiento", "apartar", "produccion_kg", "reproductivo",
            "diagnostico", "tratamiento_det", "droga_dosis", "fin_tratamiento", "retiro_leche", "no_faenar", "scc",
            "conductividad", "ultimo_parto", "ult_tratamiento", "ult_tratamiento_fecha", "separar", "aviso_accion",
            "aviso_diag", "aviso_trat", "aviso_fin_retiro", "visita", "desliz", "patadas", "bloqueos", "recoloc",
            "real_kg", "esperada_kg", "a_baja", "a_cond", "a_sangre", "a_retirada"]


def vaca(posicion, rp, **otros):
    f = {"posicion": posicion, "rp": rp, "grupo": "Rodeo 1", "dias": 100, "permiso": "OK", "tratamiento": "No",
         "apartar": "", "produccion_kg": None, "reproductivo": "Preñada", "diagnostico": None, "tratamiento_det": None,
         "droga_dosis": None, "fin_tratamiento": None, "retiro_leche": None, "no_faenar": None, "scc": 90,
         "conductividad": 80, "ultimo_parto": "2026-08-01", "ult_tratamiento": None, "ult_tratamiento_fecha": None,
         "separar": None, "aviso_accion": None, "aviso_diag": None, "aviso_trat": None, "aviso_fin_retiro": None,
         "visita": 5000 + posicion, "desliz": 0, "patadas": 0, "bloqueos": 0, "recoloc": 0, "real_kg": None,
         "esperada_kg": 20, "a_baja": 0, "a_cond": 0, "a_sangre": 0, "a_retirada": 0}
    f.update(otros)
    return f


def respuesta(vacas, **otros):
    d = {"modo": "vivo", "simulacion": False, "momento": "2026-12-05 10:00:00", "en_vivo": True, "ordenando": True,
         "hace": "recién", "vacas": len(vacas), "columns": COLUMNAS, "rows": [[v[c] for c in COLUMNAS] for v in vacas],
         "terminadas": [], "truncated": False}
    d.update(otros)
    return {"status": 200, "cuerpo": d}


def hace(dias):
    return (datetime.date.today() - datetime.timedelta(days=dias)).isoformat()


def historico(**otros):
    """Lo que contesta /api/animal/historico: fechas contadas desde hoy, para que la ficha las ubique siempre en su eje."""
    d = {"rp": 3456,
         "tratamientos": [{"fecha": hace(20), "diagnostico": "Mastitis", "tratamiento": "Antibiótico",
                           "medicamentos": "Cefalexina 10 ml", "fin_tratamiento": hace(15), "fin_retiro": hace(-3)}],
         "produccion": [{"fecha": hace(100), "kg": 38.5}, {"fecha": hace(2), "kg": 41.5}],
         "reproduccion": [{"fecha": hace(90), "tipo": "Parto", "detalle": ""},
                          {"fecha": hace(40), "tipo": "Inseminación", "detalle": "Toro Alfa"}],
         "controles": [{"fecha": hace(25), "scc": 250}]}
    d.update(otros)
    return {"status": 200, "cuerpo": d}


# El mundo de mentira: DOM por id, un fetch que contesta lo que se le cargó, un Chart.js que anota lo que se le pide y
# temporizadores que se disparan a mano.
MUNDO = r"""
const els = {};
const ausentes = new Set();                          // ids que la página no tiene (la de un solo tambo no lleva el selector)
function elemento(id) {
  const e = { id, innerHTML: '', textContent: '', hidden: false, className: '', value: '', disabled: false, dataset: {},
    style: {}, oyentes: {}, querySelectorAll: () => [], appendChild() {}, scrollIntoView() {},
    addEventListener(ev, fn) { this.oyentes[ev] = fn; },
    setAttribute(n, v) { this[n] = v; }, getAttribute(n) { return this[n] ?? null; } };
  e.classList = { toggle() {}, add() {}, remove() {} };
  return e;
}
const raiz = elemento('html');
raiz['data-theme'] = 'dark';
const document = { documentElement: raiz, visibilityState: 'visible', fullscreenElement: null, oyentes: {},
  getElementById: id => ausentes.has(id) ? null : (els[id] || (els[id] = elemento(id))),
  addEventListener(ev, fn) { this.oyentes[ev] = fn; }, exitFullscreen: () => Promise.resolve() };
document.getElementById('hv-fondo').hidden = true;   // como lo trae el marcado de la ventana de la ficha
const idas = [];
const location = { search: '', pathname: '', replace: u => idas.push(u), assign: u => idas.push(u), reload: () => idas.push('recargar') };
const almacen = {};
const localStorage = { getItem: k => k in almacen ? almacen[k] : null, setItem: (k, v) => { almacen[k] = String(v); } };
const window = { addEventListener() {}, location };
const estilos = { '--muted': 'gris-muted', '--grid': 'gris-grid', '--lac-font-body': 'Fuente Cuerpo', '--critical': 'rojo',
  '--warning': 'ambar', '--good': 'verde', '--accent': 'azul', '--baseline': 'linea', '--text-secondary': 'texto2' };
const getComputedStyle = () => ({ getPropertyValue: v => estilos[v] ?? '' });
const pedidos = [], colaRespuestas = [], lentas = [];
// Las unidades contestan de su propia cola (así las vacas y la ficha no cambian de orden); sin nada en ella, ese pedido
// falla como si no hubiera red.
const pedidosUnidades = [], colaUnidades = [];
async function fetch(url) {
  const deUnidades = url.startsWith('/api/rotativa/unidades');
  (deUnidades ? pedidosUnidades : pedidos).push(url);
  const r = (deUnidades ? colaUnidades : colaRespuestas).shift();
  if (!r || r.corte) throw new TypeError('Failed to fetch');
  const contesta = { status: r.status, ok: r.status >= 200 && r.status < 300,
    json: async () => { if (r.sinJson) throw new SyntaxError('Unexpected token <'); return r.cuerpo; } };
  return r.retener ? new Promise(listo => lentas.push(() => listo(contesta))) : contesta;
}
const soltar = async () => { lentas.splice(0).forEach(f => f()); await asentar(); };
const temporizadores = [];
const setTimeout = (fn, ms) => { temporizadores.push({ fn, ms }); return temporizadores.length; };
const clearTimeout = id => { if (id) temporizadores[id - 1] = null; };
const pendientes = () => temporizadores.filter(t => t).map(t => t.ms);
const disparar = async () => { const i = temporizadores.findIndex(t => t); if (i < 0) return; const t = temporizadores[i];
  temporizadores[i] = null; t.fn(); await asentar(); };
const asentar = async () => { for (let i = 0; i < 20; i++) await null; };
const html = id => (els[id] || { innerHTML: '' }).innerHTML;
const texto = id => (els[id] || { textContent: '' }).textContent;
// Un toque en la página. `closest` contesta como el navegador, según el selector que la página le pasó: lo tocado es el puesto
// `p` si ese selector incluye lo que hay dentro de `donde` (la rueda, la lista…).
const toque = (p, donde) => ({ id: '', closest: sel => sel.split(',').map(s => s.trim()).some(s => s.startsWith('#' + donde + ' '))
  ? { dataset: { p: String(p) } } : null });
const toqueEn = id => ({ id, closest: () => null });
const tocar = async objetivo => { document.oyentes.click({ target: objetivo }); await asentar(); await asentar(); };
"""

# Un Chart.js que solo anota qué gráficos se pidieron, cuáles se destruyeron y qué se le configuró.
CHART = r"""
const graficos = [];
function Chart(canvas, config) { this.canvas = canvas; this.config = config; this.destruido = false; graficos.push(this); }
Chart.prototype.destroy = function () { this.destruido = true; };
Chart.registrados = [];
Chart.register = plugin => Chart.registrados.push(plugin.id);
Chart.defaults = { color: '', borderColor: '', font: { family: '' } };
"""


class Pantalla(unittest.TestCase):
    def correr(self, respuestas, despues="", simulacion=False, con_chart=False, sin=(), tambo="ponderosa"):
        """Carga la tablet, le contesta `respuestas` en orden y devuelve lo que imprime `despues` (una línea de JSON)."""
        codigo = [MUNDO]
        if con_chart:
            codigo.append(CHART)
        codigo += [f"ausentes.add({json.dumps(i)});" for i in sin]
        codigo.append(f"colaRespuestas.push(...{json.dumps(respuestas)});")
        config = {"pantalla": "revision", "tambo": tambo, "simulacion": simulacion, "puestos": 80, "salir": True}
        codigo.append(f"window.CONFIG_TABLET = {json.dumps(config)};")
        for nombre in ("rotativa_dibujo.js", "unidades_dibujo.js", "historial_vaca.js", "rotativa_tablet.js"):
            with open(os.path.join(RAIZ, "static", "js", nombre), encoding="utf-8") as f:
                codigo.append(f.read())
        codigo.append("(async () => {\nawait asentar();\n" + despues + "\n})();")
        # Por la entrada estándar y no con -e: las pantallas enteras no entran en una línea de comandos de Windows.
        r = subprocess.run([NODE, "-"], input="\n".join(codigo), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaRueda(Pantalla):
    VACAS = [vaca(5, 3456), vaca(6, 3457, permiso="NO ordeñar"), vaca(7, 3458, aviso_accion="Tratar")]

    def test_dibuja_la_rueda_sin_franja_de_foco_y_la_leyenda(self):
        r = self.correr([respuesta(self.VACAS)], despues=
                        "console.log(JSON.stringify({ rueda: html('rueda'), leyenda: html('rot-leyenda'), pedidos }));")
        self.assertIn("<svg", r["rueda"])
        for rp in ("3456", "3457", "3458"):
            self.assertIn(f">{rp}</text>", r["rueda"])
        self.assertNotIn('class="foco"', r["rueda"])
        self.assertIn("80 puestos<", r["rueda"])
        self.assertNotIn("foco ", r["rueda"])
        self.assertIn("ordeñando", r["leyenda"])
        self.assertEqual(len(r["pedidos"]), 1)
        self.assertIn("/api/ordeno?", r["pedidos"][0])
        self.assertIn("modo=vivo", r["pedidos"][0])
        self.assertIn("tambo=ponderosa", r["pedidos"][0])

    def test_cada_vaca_de_la_rueda_se_puede_tocar_y_los_puestos_vacios_no(self):
        r = self.correr([respuesta(self.VACAS)], despues="console.log(JSON.stringify({ rueda: html('rueda') }));")
        tocables = {int(p) for p in re.findall(r'<path class="plaza" data-puesto="\d+" data-p="(\d+)"', r["rueda"])}
        self.assertEqual(tocables, {5, 6, 7})

    def test_la_simulacion_la_pide_como_tal(self):
        r = self.correr([respuesta(self.VACAS, simulacion=True)], simulacion=True,
                        despues="console.log(JSON.stringify({ pedidos, estado: texto('estado') }));")
        self.assertIn("modo=simulacion", r["pedidos"][0])
        self.assertIn("Simulación", r["estado"])

    def test_pide_los_datos_del_tambo_de_la_pantalla(self):
        r = self.correr([respuesta(self.VACAS)], tambo="lamartina_local", despues="console.log(JSON.stringify({ pedidos }));")
        self.assertIn("tambo=lamartina_local", r["pedidos"][0])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LasVacasParaRevisar(Pantalla):
    def lista(self, vacas):
        r = self.correr([respuesta(vacas)], despues="console.log(JSON.stringify({ lista: html('lista'), resumen: texto('resumen') }));")
        puestos = [int(p) for p in re.findall(r'<div class="puesto-card[^"]*" data-p="(\d+)"', r["lista"])]
        return puestos, r

    def test_solo_las_que_hay_que_mirar_y_primero_lo_mas_urgente(self):
        vacas = [vaca(1, 1001),                                                   # sin novedad: no va
                 vaca(2, 1002, aviso_accion="Liberar"),
                 vaca(3, 1003, a_sangre=1),
                 vaca(4, 1004, apartar="Apartar"),
                 vaca(5, 1005, aviso_accion="Revisar"),
                 vaca(6, 1006, tratamiento="Sí", tratamiento_det="Mastitis"),
                 vaca(7, 1007, aviso_accion="Tratar", aviso_trat="Antibiótico"),
                 vaca(8, 1008, permiso="NO ordeñar"),
                 vaca(9, 1009, conductividad=130),
                 vaca(10, 1010, real_kg=5, esperada_kg=20)]                       # en curso: no es baja todavía
        puestos, r = self.lista(vacas)
        self.assertEqual(puestos, [8, 7, 5, 6, 4, 3, 9, 2])
        self.assertIn("8 vacas para revisar", r["resumen"])
        self.assertIn("Sangre en leche", r["lista"])
        self.assertIn("Mastitis", r["lista"])
        self.assertIn("Antibiótico", r["lista"])
        self.assertNotIn("Clic: histórico", r["lista"])                           # con el dedo no hay «clic» ni pasar el mouse

    def test_una_sola_lo_dice_en_singular(self):
        _, r = self.lista([vaca(1, 1001, permiso="NO ordeñar"), vaca(2, 1002)])
        self.assertEqual(r["resumen"], "1 vaca para revisar")

    def test_sin_nada_para_mirar_lo_dice(self):
        puestos, r = self.lista([vaca(1, 1001), vaca(2, 1002)])
        self.assertEqual(puestos, [])
        self.assertIn("Ninguna vaca de la rueda", r["lista"])
        self.assertEqual(r["resumen"], "0 vacas para revisar")

    def test_lo_que_viene_de_delpro_va_escapado(self):
        _, r = self.lista([vaca(1, 1001, tratamiento="Sí", tratamiento_det='<img src=x onerror="a()">',
                                droga_dosis="<b>x</b>", diagnostico="<i>y</i>", reproductivo="<u>z</u>",
                                grupo="<s>w</s>", aviso_accion="Tratar", aviso_diag="<p>q</p>")])
        for crudo in ("<img", "<b>x", "<i>y", "<u>z", "<s>w", "<p>q"):
            self.assertNotIn(crudo, r["lista"])
        self.assertIn("&lt;img", r["lista"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaFichaDeLaVaca(Pantalla):
    """Tocar una vaca, en la rueda o en la lista, abre su ficha: la misma ventana y los mismos datos que en la web."""
    VACAS = [vaca(5, 3456, tratamiento="Sí", tratamiento_det="Mastitis"), vaca(7, 0)]

    ESTADO = """console.log(JSON.stringify({ abierta: !els['hv-fondo'].hidden, titulo: texto('hv-titulo'), sub: texto('hv-sub'),
    cuerpo: html('hv-cuerpo'), pedidos, graficos: typeof graficos === 'undefined' ? null : graficos.length }));"""

    def abrir(self, donde, *otras, puesto=5, con_chart=False, **kw):
        return self.correr([respuesta(self.VACAS), *otras], con_chart=con_chart, despues=
                           f"await tocar(toque({puesto}, {json.dumps(donde)}));\n" + self.ESTADO, **kw)

    def test_tocar_una_vaca_de_la_rueda_abre_su_ficha(self):
        r = self.abrir("rueda", historico())
        self.assertTrue(r["abierta"])
        self.assertEqual(r["titulo"], "Vaca RP 3456 · puesto 5")
        for parte in ("Grupo Rodeo 1", "100 días en leche", "Preñada"):
            self.assertIn(parte, r["sub"])
        self.assertEqual(r["pedidos"][1], "/api/animal/historico?rp=3456&tambo=ponderosa")
        self.assertIn("Mastitis", r["cuerpo"])
        self.assertIn("Cefalexina 10 ml", r["cuerpo"])
        self.assertIn("Último parto", r["cuerpo"])
        self.assertIn("Última inseminación", r["cuerpo"])

    def test_tocar_una_vaca_de_la_lista_tambien(self):
        r = self.abrir("lista", historico())
        self.assertTrue(r["abierta"])
        self.assertEqual(r["titulo"], "Vaca RP 3456 · puesto 5")

    def test_pide_el_historial_del_tambo_de_la_pantalla(self):
        r = self.abrir("rueda", historico(), tambo="lamartina_local")
        self.assertEqual(r["pedidos"][1], "/api/animal/historico?rp=3456&tambo=lamartina_local")

    def test_tocar_otra_cosa_no_abre_nada(self):
        r = self.abrir("encabezado", historico())
        self.assertFalse(r["abierta"])
        self.assertEqual(len(r["pedidos"]), 1)

    def test_una_vaca_sin_identificar_no_tiene_historial_y_no_se_pide(self):
        r = self.abrir("rueda", puesto=7)
        self.assertTrue(r["abierta"])
        self.assertEqual(r["titulo"], "Puesto 7 · sin identificar")
        self.assertIn("no fue identificada", r["cuerpo"])
        self.assertEqual(len(r["pedidos"]), 1)

    def test_sin_chartjs_la_ficha_sale_igual_sin_los_graficos(self):
        r = self.abrir("rueda", historico())
        self.assertEqual(r["cuerpo"].count("No se pudieron cargar los gráficos"), 2)
        self.assertNotIn("<canvas", r["cuerpo"])
        self.assertIn("Mastitis", r["cuerpo"])
        self.assertIn("Toro Alfa", r["cuerpo"])

    def test_con_chartjs_dibuja_los_dos_graficos_con_los_colores_de_la_pagina(self):
        r = self.correr([respuesta(self.VACAS), historico()], con_chart=True, despues="""
  await tocar(toque(5, 'rueda'));
  console.log(JSON.stringify({ cuerpo: html('hv-cuerpo'), lienzos: graficos.map(g => g.canvas.id), tipos: graficos.map(g => g.config.type),
    registrados: Chart.registrados, color: Chart.defaults.color, borde: Chart.defaults.borderColor, letra: Chart.defaults.font.family,
    kg: graficos[0].config.data.datasets[0].data.filter(v => v !== null), scc: graficos[1].config.data.datasets[0].data.filter(v => v !== null),
    eventos: graficos[0].config.options.plugins.eventosVaca.eventos.length }));
""")
        self.assertEqual(r["lienzos"], ["hv-canvas-prod", "hv-canvas-scc"])
        self.assertEqual(r["tipos"], ["line", "line"])
        self.assertNotIn("No se pudieron cargar", r["cuerpo"])
        self.assertEqual(r["registrados"], ["eventosVaca"])
        self.assertEqual((r["color"], r["borde"], r["letra"]), ("gris-muted", "gris-grid", "Fuente Cuerpo"))
        self.assertEqual(r["kg"], [38.5, 41.5])
        self.assertEqual(r["scc"], [250])
        self.assertEqual(r["eventos"], 3)                     # un tratamiento, una inseminación y un parto

    def test_abrir_otra_vez_no_registra_dos_veces_la_marca_de_eventos_y_cerrar_destruye_los_graficos(self):
        r = self.correr([respuesta(self.VACAS), historico(), historico()], con_chart=True, despues="""
  await tocar(toque(5, 'rueda'));
  await tocar(toqueEn('hv-cerrar'));
  const tras_cerrar = graficos.map(g => g.destruido);
  await tocar(toque(5, 'lista'));
  console.log(JSON.stringify({ tras_cerrar, total: graficos.length, registrados: Chart.registrados, cerrada: els['hv-fondo'].hidden }));
""")
        self.assertEqual(r["tras_cerrar"], [True, True])
        self.assertEqual(r["total"], 4)
        self.assertEqual(r["registrados"], ["eventosVaca"])
        self.assertFalse(r["cerrada"])

    def test_se_cierra_con_la_x_con_el_fondo_y_con_escape_y_no_tocando_la_ventana(self):
        r = self.correr([respuesta(self.VACAS), historico(), historico(), historico(), historico()], despues="""
  const cerrada = () => els['hv-fondo'].hidden;
  const visto = [];
  await tocar(toque(5, 'rueda')); visto.push(['abierta', cerrada()]);
  await tocar(toqueEn('hv-ventana')); visto.push(['tocar la ventana', cerrada()]);
  await tocar(toqueEn('hv-cerrar')); visto.push(['x', cerrada()]);
  await tocar(toque(5, 'rueda')); await tocar(toqueEn('hv-fondo')); visto.push(['fondo', cerrada()]);
  await tocar(toque(5, 'rueda')); document.oyentes.keydown({ key: 'Enter' }); visto.push(['otra tecla', cerrada()]);
  document.oyentes.keydown({ key: 'Escape' }); visto.push(['escape', cerrada()]);
  console.log(JSON.stringify(visto));
""")
        self.assertEqual(r, [["abierta", False], ["tocar la ventana", False], ["x", True], ["fondo", True],
                             ["otra tecla", False], ["escape", True]])

    def test_una_respuesta_que_llega_tarde_no_pisa_lo_que_se_ve(self):
        r = self.correr([respuesta(self.VACAS), {**historico(), "retener": True}], despues="""
  await tocar(toque(5, 'rueda'));
  const esperando = html('hv-cuerpo');
  await tocar(toqueEn('hv-cerrar'));
  await soltar();
  console.log(JSON.stringify({ esperando, despues: html('hv-cuerpo'), cerrada: els['hv-fondo'].hidden }));
""")
        self.assertIn("Cargando historial", r["esperando"])
        self.assertIn("Cargando historial", r["despues"])
        self.assertNotIn("Mastitis", r["despues"])
        self.assertTrue(r["cerrada"])

    def test_la_ficha_abierta_sigue_abierta_cuando_se_actualizan_los_datos(self):
        r = self.correr([respuesta(self.VACAS), historico(), respuesta(self.VACAS)], despues="""
  await tocar(toque(5, 'rueda'));
  const antes = html('hv-cuerpo');
  await disparar();
  console.log(JSON.stringify({ antes, despues: html('hv-cuerpo'), abierta: !els['hv-fondo'].hidden, pedidos: pedidos.length }));
""")
        self.assertEqual(r["pedidos"], 3)
        self.assertTrue(r["abierta"])
        self.assertEqual(r["antes"], r["despues"])
        self.assertIn("Mastitis", r["despues"])

    def test_si_el_servidor_falla_la_ficha_lo_dice(self):
        casos = {"error": ({"status": 500, "cuerpo": {"error": "falló la <base>"}}, "falló la &lt;base&gt;"),
                 "ocupada": ({"status": 202, "cuerpo": {"calentando": True, "mensaje": "calentando"}}, "La base está ocupada"),
                 "sin_json": ({"status": 502, "sinJson": True, "cuerpo": None}, "Respuesta inválida del servidor (código 502)"),
                 "sin_red": ({"corte": True}, "Sin conexión con el servidor")}
        for nombre, (contestacion, esperado) in casos.items():
            with self.subTest(caso=nombre):
                r = self.abrir("rueda", contestacion)
                self.assertTrue(r["abierta"])
                self.assertIn(esperado, r["cuerpo"])
                self.assertNotIn("<base>", r["cuerpo"])

    def test_lo_que_viene_de_delpro_va_escapado_tambien_en_la_ficha(self):
        r = self.abrir("rueda", historico(tratamientos=[{
            "fecha": hace(3), "diagnostico": '<img src=x onerror="a()">', "tratamiento": "<b>t</b>",
            "medicamentos": "<i>m</i>", "fin_tratamiento": None, "fin_retiro": None}]))
        for crudo in ("<img", "<b>t", "<i>m"):
            self.assertNotIn(crudo, r["cuerpo"])
        self.assertIn("&lt;img", r["cuerpo"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElTambo(Pantalla):
    VACAS = [vaca(5, 3456)]

    def test_elegir_otro_tambo_abre_la_pantalla_de_ese_tambo(self):
        r = self.correr([respuesta(self.VACAS)], despues="""
  els['tambo'].value = 'lamartina_local'; els['tambo'].oyentes.change();
  console.log(JSON.stringify({ idas }));""")
        self.assertEqual(r["idas"], ["/rotativa/revision?tambo=lamartina_local"])

    def test_el_administrador_en_simulacion_sigue_en_simulacion_al_cambiar(self):
        r = self.correr([respuesta(self.VACAS, simulacion=True)], simulacion=True, despues="""
  els['tambo'].value = 'san josé'; els['tambo'].oyentes.change();
  console.log(JSON.stringify({ idas }));""")
        self.assertEqual(r["idas"], ["/rotativa/revision?tambo=san%20jos%C3%A9&sim=1"])

    def test_con_un_solo_tambo_la_pagina_no_lleva_selector_y_todo_anda(self):
        r = self.correr([respuesta(self.VACAS)], sin=("tambo",), despues=
                        "console.log(JSON.stringify({ rueda: html('rueda'), pedidos: pedidos.length }));")
        self.assertIn("<svg", r["rueda"])
        self.assertEqual(r["pedidos"], 1)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Estado(Pantalla):
    def estado(self, respuestas, despues=""):
        return self.correr(respuestas, despues=despues + """
  console.log(JSON.stringify({ estado: texto('estado'), espera: pendientes(), idas, rueda: html('rueda') }));""")

    def test_ordenando_pregunta_seguido(self):
        r = self.estado([respuesta([vaca(1, 1)])])
        self.assertIn("Girando ahora", r["estado"])
        self.assertEqual(r["espera"], [8000])

    def test_sin_ordeno_lo_dice_y_pregunta_menos(self):
        r = self.estado([respuesta([vaca(1, 1)], ordenando=False, hace="hace 3 h", momento="2026-12-05 07:10:00")])
        self.assertIn("No hay ordeño en curso", r["estado"])
        self.assertIn("hace 3 h", r["estado"])
        self.assertEqual(r["espera"], [60000])

    def test_con_datos_atrasados_dice_de_cuando_son_y_vuelve_pronto(self):
        r = self.estado([respuesta([vaca(1, 1)], ordenando=False, vencido=True, leido="2026-12-05T06:00:00")])
        self.assertIn("06:00", r["estado"])
        self.assertEqual(r["espera"], [8000])

    def test_mientras_el_servidor_calcula_vuelve_a_preguntar(self):
        r = self.estado([{"status": 202, "cuerpo": {"calentando": True, "mensaje": "Cargando ordeño en vivo…"}}])
        self.assertIn("Cargando ordeño en vivo…", r["estado"])
        self.assertEqual(r["espera"], [3000])

    def test_sin_conexion_deja_lo_que_se_veia_y_dice_de_cuando_es(self):
        r = self.estado([respuesta([vaca(5, 3456)]), {"corte": True}], despues="await disparar();")
        self.assertIn("Sin conexión", r["estado"])
        self.assertRegex(r["estado"], r"datos de las \d\d:\d\d")
        self.assertIn(">3456</text>", r["rueda"])
        self.assertEqual(r["espera"], [10000])

    def test_con_la_sesion_vencida_manda_a_entrar_de_nuevo_y_volver_al_mismo_tambo(self):
        r = self.estado([{"status": 401, "cuerpo": {"error": "No autenticado"}}])
        self.assertEqual(r["idas"], ["/login?siguiente=%2Frotativa%2Frevision%3Ftambo%3Dponderosa"])
        self.assertEqual(r["espera"], [])

    def test_si_le_cambiaron_el_nivel_recarga(self):
        r = self.estado([{"status": 403, "cuerpo": {"error": "No"}}])
        self.assertEqual(r["idas"], ["recargar"])

    def test_no_pide_dos_veces_a_la_vez_y_vuelve_al_mirar_la_pantalla(self):
        r = self.correr([respuesta([vaca(1, 1)]), respuesta([vaca(1, 1)])], despues="""
  const antes = pedidos.length;
  document.oyentes.visibilitychange(); document.oyentes.visibilitychange();
  await asentar();
  console.log(JSON.stringify({ antes, despues: pedidos.length, espera: pendientes() }));
""")
        self.assertEqual((r["antes"], r["despues"]), (1, 2))
        self.assertEqual(r["espera"], [8000])

    def test_con_la_pantalla_apagada_no_consulta_la_base(self):
        r = self.correr([respuesta([vaca(1, 1)]), respuesta([vaca(1, 1)])], despues="""
  document.visibilityState = 'hidden';
  await disparar();
  const apagada = [pedidos.length, pendientes()];
  document.visibilityState = 'visible';
  document.oyentes.visibilitychange();
  await asentar();
  console.log(JSON.stringify({ apagada, prendida: [pedidos.length, pendientes()] }));
""")
        self.assertEqual(r["apagada"], [1, []])
        self.assertEqual(r["prendida"], [2, [8000]])

    def test_sin_pantalla_completa_en_el_navegador_esconde_el_boton(self):
        r = self.correr([respuesta([vaca(1, 1)])], despues="console.log(JSON.stringify({ oculto: els['completa'].hidden }));")
        self.assertTrue(r["oculto"])


if __name__ == "__main__":
    unittest.main()
