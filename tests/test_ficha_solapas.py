# -*- coding: utf-8 -*-
"""La Ficha Animal en solapas, la ficha reducida desde los listados y el cambio de tambo.

Pedido del martes 08/12/2026: «arreglá lo del cambio de tambo en la ficha», «todo en solapas así es más rápida esa carga» y
«que primero muestre la ficha reducida, como en la sala en vivo, y luego poder ir a la ficha completa».
Corre el JavaScript real de las plantillas sobre un DOM de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ficha_solapas -v
"""
import json
import re
import unittest

from tests.test_enlace_ficha import ENLACE, WEB, funcion, node
from tests.test_rotativa_tablets_js import MUNDO, historico
from tests.test_sala_dibujo import NODE, leer
from tests.test_sala_ficha import PAGINA

SOLAPAS = ["general", "eventos", "merito", "produccion", "test", "herencia", "rentabilidad"]


def bloque_ficha() -> str:
    """El código de la ficha, tal como está en la página."""
    return WEB[WEB.index("const FICHA_REINTENTO_MS"):WEB.index("// --- Monitoreo IoT en tiempo real")]


# La página de mentira: las solapas, sus paneles y sus avisos, un pedirJSON que se contesta a mano y temporizadores quietos.
MUNDO_FICHA = r"""
const SOLAPAS = %s;
const els = {}, oyentes = {}, pedidos = [], pendientes = [], temporizadores = [], pintados = [], direcciones = [], hechos = [];
const botones = SOLAPAS.map(s => ({ dataset: { tab: s }, activa: null, setAttribute(n, v) { this.activa = v; } }));
const paneles = SOLAPAS.map(s => ({ dataset: { panel: s }, hidden: s !== 'general' }));
const estados = Object.fromEntries(SOLAPAS.slice(1).map(s => [s, { textContent: '', hidden: true }]));
const document = {
  getElementById: id => els[id] || (els[id] = { value: '', hidden: true, textContent: '',
    addEventListener: (ev, fn) => { oyentes[id + ':' + ev] = fn; } }),
  querySelectorAll: s => ({ '#ficha-tabs [data-tab]': botones, '#ficha-resultado .ficha-panel': paneles,
    '#ficha-resultado [data-estado]': Object.values(estados) })[s] || [],
  querySelector: s => estados[/data-estado="(\w+)"/.exec(s)[1]],
};
const history = { replaceState: (a, b, u) => direcciones.push(u) };
const window = { scrollTo: (x, y) => hechos.push('arriba ' + y) };
const requestAnimationFrame = fn => fn();
const setTimeout = (fn, ms) => temporizadores.push({ fn, ms });
const cerrarHistorialVaca = () => hechos.push('cierra la ventana'), tamboActual = 'lamartina_local';
const pedirJSON = url => { pedidos.push(url.split('?')[1]); return new Promise((listo, mal) => pendientes.push({ listo, mal })); };
let chartFichaProd = null, chartFichaBcs = null, chartFichaTest = null, chartFichaRent = null;
const fichaRomper = c => [c].flat().forEach(g => g && g.destroy());
const pinta = nombre => () => pintados.push(nombre);
const pintarFichaInfo = info => pintados.push('info ' + info.rp), pintarFichaEventos = pinta('eventos'),
  pintarLineaTiempo = pinta('linea'),
  pintarFichaMerito = pinta('merito'), pintarFichaProduccion = pinta('produccion'), pintarFichaBcs = pinta('bcs'),
  pintarFichaTest = pinta('test'), pintarFichaHerencia = pinta('herencia'), pintarFichaRent = pinta('rent');
const asentar = async () => { for (let i = 0; i < 20; i++) await null; };
const contestar = async (cuerpo, cual = 0) => { pendientes.splice(cual, 1)[0].listo(cuerpo); await asentar(); };
const fallar = async (error, cual = 0) => { pendientes.splice(cual, 1)[0].mal(error); await asentar(); };
const buscar = rp => { document.getElementById('ficha-rp').value = String(rp); buscarFicha(); };
const abrirVaca = async rp => { buscar(rp); await contestar({ info: { rp }, bcs: [] }, pendientes.length - 1); };
const tocar = async s => { oyentes['ficha-tabs:click']({ target: { closest: () => botones.find(b => b.dataset.tab === s) } });
  await asentar(); };
const estado = () => ({ activa: botones.filter(b => b.activa === 'true').map(b => b.dataset.tab),
  visible: paneles.filter(p => !p.hidden).map(p => p.dataset.panel), ficha: !els['ficha-resultado'].hidden,
  avisos: Object.fromEntries(Object.entries(estados).filter(([, e]) => !e.hidden).map(([s, e]) => [s, e.textContent])) });
const soloParte = () => pedidos.map(p => p.replace('&tambo=lamartina_local', ''));
""" % json.dumps(SOLAPAS)


def correr(pasos: str) -> dict:
    return node(ENLACE, MUNDO_FICHA, bloque_ficha(), "(async () => {\n" + pasos + "\n})();")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LasSolapas(unittest.TestCase):
    def test_al_buscar_solo_se_pide_lo_general(self):
        r = correr("await abrirVaca(1835); console.log(JSON.stringify({ pedidos, pintados, e: estado(),"
                   " bcs: els['ficha-bcs-card'].hidden }));")
        self.assertEqual(r["pedidos"], ["rp=1835&tambo=lamartina_local&parte=general"])
        self.assertEqual(r["pintados"], ["info 1835"])
        self.assertEqual(r["e"], {"activa": ["general"], "visible": ["general"], "ficha": True, "avisos": {}})
        self.assertTrue(r["bcs"])                       # sin cámara no queda un gráfico vacío

    def test_cada_solapa_se_pide_al_tocarla_y_una_sola_vez(self):
        r = correr("await abrirVaca(1835); await tocar('eventos'); const cargando = estado();"
                   "await contestar({ eventos: [] }); const lista = estado();"
                   "await tocar('general'); await tocar('eventos');"
                   "console.log(JSON.stringify({ cargando, lista, pedidos: soloParte(), pintados }));")
        self.assertEqual(r["cargando"]["avisos"], {"eventos": "Leyendo…"})
        self.assertEqual(r["cargando"]["visible"], ["eventos"])
        self.assertEqual(r["lista"]["avisos"], {})
        self.assertEqual(r["pedidos"], ["rp=1835&parte=general", "rp=1835&parte=eventos"])
        self.assertEqual(r["pintados"], ["info 1835", "linea", "eventos"])

    def test_mientras_se_calcula_lo_dice_y_vuelve_a_preguntar(self):
        r = correr("await abrirVaca(1835); await tocar('rentabilidad');"
                   "await fallar(Object.assign(new Error('Calculando la rentabilidad…'), { calentando: true }));"
                   "const esperando = estado(), ms = temporizadores.map(t => t.ms);"
                   "temporizadores.shift().fn(); await asentar(); const preguntando = estado();"
                   "await contestar({ rentabilidad: {} });"
                   "console.log(JSON.stringify({ esperando, ms, preguntando, fin: estado(), pedidos: soloParte(), pintados }));")
        self.assertEqual(r["esperando"]["avisos"], {"rentabilidad": "Calculando la rentabilidad…"})
        self.assertEqual(r["ms"], [5000])
        self.assertEqual(r["preguntando"]["avisos"], {"rentabilidad": "Calculando la rentabilidad…"})   # no parpadea
        self.assertEqual(r["fin"]["avisos"], {})
        self.assertEqual(r["pedidos"][1:], ["rp=1835&parte=rentabilidad"] * 2)
        self.assertEqual(r["pintados"][-1], "rent")

    def test_un_error_se_reintenta_tocando_la_solapa(self):
        r = correr("await abrirVaca(1835); await tocar('produccion');"
                   "await fallar(new Error('No se pudo consultar la base: x')); const error = estado();"
                   "await tocar('produccion'); const otra = estado();"
                   "console.log(JSON.stringify({ error, otra, pedidos: soloParte() }));")
        self.assertEqual(r["error"]["avisos"]["produccion"],
                         "No se pudo consultar la base: x. Tocá de nuevo la solapa para reintentar.")
        self.assertEqual(r["otra"]["avisos"]["produccion"], "Leyendo…")
        self.assertEqual(r["pedidos"][1:], ["rp=1835&parte=produccion"] * 2)

    def test_buscar_otra_vaca_descarta_lo_de_la_anterior(self):
        r = correr("await abrirVaca(1835); await tocar('eventos');"        # los eventos de 1835 quedan en camino
                   "buscar(2000); const mientras = estado();"
                   "await contestar({ eventos: [] }, 0); const tarde = pintados.slice();"
                   "await contestar({ info: { rp: 2000 }, bcs: [] }); await tocar('eventos');"
                   "console.log(JSON.stringify({ mientras, tarde, pedidos: soloParte(), direcciones,"
                   " card: els['ficha-eventos-card'].hidden }));")
        self.assertFalse(r["mientras"]["ficha"])                    # nada de la anterior mientras llega la nueva
        self.assertEqual(r["tarde"], ["info 1835"])                 # la respuesta atrasada no se dibuja
        self.assertEqual(r["pedidos"][-1], "rp=2000&parte=eventos")
        self.assertEqual(r["direcciones"], ["#ficha/1835", "#ficha/2000"])
        self.assertTrue(r["card"])

    def test_las_solapas_sin_datos_dicen_por_que(self):
        r = correr("await abrirVaca(1835);"
                   "await tocar('merito'); await contestar({ merito: null, eventos: [] });"
                   "await tocar('herencia'); await contestar({ herencia: null });"
                   "await tocar('rentabilidad'); await contestar({ rentabilidad: null });"
                   "const sin = estado().avisos;"
                   "await abrirVaca(2000); await tocar('merito'); await contestar({ merito: { error: 'x' }, eventos: [] });"
                   "await tocar('rentabilidad'); await contestar({ rentabilidad: { error: 'y' } });"
                   "console.log(JSON.stringify({ sin, errores: estado().avisos }));")
        self.assertEqual(sorted(r["sin"]), ["herencia", "merito", "rentabilidad"])
        self.assertIn("rodeo", r["sin"]["merito"])
        self.assertEqual(r["errores"], {"merito": "No se pudo calcular el índice: x",
                                        "rentabilidad": "No se pudo calcular la rentabilidad: y"})

    def test_limpiar_destruye_los_graficos(self):
        r = correr("await abrirVaca(1835); const rotos = [];"
                   "chartFichaProd = { destroy: () => rotos.push('prod'), resize() {} };"
                   "chartFichaRent = { destroy: () => rotos.push('rent'), resize() {} };"
                   "limpiarFicha(); console.log(JSON.stringify({ rotos, prod: chartFichaProd, rent: chartFichaRent, e: estado() }));")
        self.assertEqual((r["rotos"], r["prod"], r["rent"], r["e"]["ficha"]), (["prod", "rent"], None, None, False))

    def test_la_linea_de_tiempo_va_en_eventos_arriba_de_la_tabla(self):
        eventos = WEB[WEB.index('data-panel="eventos"'):WEB.index('data-panel="merito"')]
        self.assertLess(eventos.index('id="ficha-linea-cont"'), eventos.index('id="ficha-eventos-card"'))
        self.assertEqual(WEB.count('id="ficha-linea"'), 1)

    def test_cada_solapa_de_la_pagina_tiene_su_panel(self):
        botones = re.findall(r'<button[^>]*data-tab="(\w+)"', WEB[WEB.index('id="ficha-tabs"'):WEB.index('data-panel="general"')])
        self.assertEqual(botones, SOLAPAS)
        for solapa in SOLAPAS:
            self.assertEqual(WEB.count(f'data-panel="{solapa}"'), 1, solapa)


class ElCambioDeTambo(unittest.TestCase):
    def test_la_ficha_del_tambo_anterior_se_saca(self):
        cambio = WEB[WEB.index("sel.onchange = () => {"):WEB.index("sel.innerHTML = '<option>—</option>'")]
        self.assertIn("olvidarFicha();", cambio)

    @unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
    def test_se_borra_lo_de_la_pantalla_el_numero_y_la_direccion(self):
        # El mismo número en otro tambo es otra vaca.
        r = node("const hechos = [], campo = { value: '1835' };", "const limpiarFicha = () => hechos.push('limpiar');",
                 "const document = { getElementById: () => campo };", "const location = { hash: '#ficha/1835' };",
                 "const history = { replaceState: (a, b, url) => hechos.push(url) };",
                 funcion(WEB, "function olvidarFicha("),
                 "olvidarFicha(); console.log(JSON.stringify([hechos, campo.value]));")
        self.assertEqual(r, [["limpiar", "#ficha"], ""])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaFichaReducida(unittest.TestCase):
    def abrir(self, animal, antes="await abrirHistorialRp(1835);"):
        cuerpo = historico(animal=animal)["cuerpo"]
        return node(MUNDO, PAGINA, f"const CUERPO = {json.dumps(cuerpo)};", leer("static", "js", "historial_vaca.js"),
                    "(async () => {" + antes + "console.log(JSON.stringify(texto('hv-sub'))); })();")

    def test_desde_un_listado_dice_quien_es(self):
        quien = {"grupo": "Rodeo 1", "del": 120, "reproductivo": "Preñada", "salida": None, "con_este_numero": 1}
        self.assertEqual(self.abrir(quien), "Rodeo 1 · 120 días en leche · Preñada")
        self.assertEqual(self.abrir(dict(quien, **{"del": None, "reproductivo": "En secado", "con_este_numero": 2})),
                         "Rodeo 1 · En secado · el número lo tuvieron 2 animales")

    def test_de_una_que_salio_dice_cuando(self):
        sub = self.abrir({"grupo": None, "del": 300, "reproductivo": "Vacía", "salida": "2026-08-03", "con_este_numero": 1})
        self.assertRegex(sub, r"^Salió del tambo el lun.*03/08/2026$")

    def test_lo_que_ya_estaba_dicho_no_se_pisa(self):
        # Abierta desde la sala, el renglón es lo de este ordeño.
        antes = ("ordenoData = { columns: ['posicion', 'rp', 'grupo_nombre', 'grupo', 'dias', 'reproductivo'],"
                 " rows: [[7, 1835, 'Rodeo 3', 3, 10, 'Vacía']] };"
                 "globalThis.avisoDe = () => null; await abrirHistorialVaca(7);")
        self.assertEqual(self.abrir({"grupo": "Otro", "del": 1}, antes), "Rodeo 3 · 10 días en leche · Vacía")

    def test_sin_ese_dato_queda_en_blanco(self):
        self.assertEqual(self.abrir(None), "")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class DesdeUnInforme(unittest.TestCase):
    def tocar(self, padre: str, evento: str = "{}") -> list:
        informes = leer("templates", "informes.html")
        return node("const hechos = [];", f"const window = {{ parent: {padre} }};",
                    funcion(informes, "function abrirFichaDelEnlace("),
                    f"abrirFichaDelEnlace(Object.assign({{ target: {{ closest: () => ({{ dataset: {{ ficha: '1835' }} }}) }},"
                    f" preventDefault: () => hechos.push('no navega') }}, {evento}));",
                    "console.log(JSON.stringify(hechos));")

    CON_VENTANA = "{ abrirFichaCorta: rp => hechos.push('ventana ' + rp) }"

    def test_abre_la_ficha_reducida_de_la_app(self):
        self.assertEqual(self.tocar(self.CON_VENTANA), ["no navega", "ventana 1835"])

    def test_con_ctrl_o_sin_la_ventana_sigue_el_enlace(self):
        self.assertEqual(self.tocar(self.CON_VENTANA, "{ ctrlKey: true }"), [])
        self.assertEqual(self.tocar("{}"), [])

    def test_el_informe_escucha_los_toques(self):
        self.assertIn("document.addEventListener('click', abrirFichaDelEnlace);", leer("templates", "informes.html"))


if __name__ == "__main__":
    unittest.main()
