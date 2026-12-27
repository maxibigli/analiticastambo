"""«Alimentación › Tablero del mixer» y «Operarios del mixer»: el JavaScript real en Node, con la cuenta real de `operarios.analizar`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_mixer_pantalla -v
"""
import json
import unittest

import operarios
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node


def tablero(nombre="Juan", **cambios):
    return {"disponible": True, "proveedor": "MixerOne", "avisos": [], "kpis": {"vacas": 1864, "leche_vaca": 41.15, "ms_vaca": 22.82, "conversion": 1.8},
            "viajes": [{"fecha": "2026-12-23", "teorica": 1000, "carga_real": 1010, "descarga_real": 990, "alertas": 1},
                       {"fecha": "2026-12-24", "teorica": 1000, "carga_real": 100, "descarga_real": 90, "alertas": 0}],
            "operarios": {"puntaje": 8.5, "porcentajes": {"bien": 80, "regular": 15.5, "mal": 4.5},
                          "lista": [{"nombre": "Ana", "puntaje": None, "cargas": 1, "descargas": 0}, {"nombre": nombre, "puntaje": 9, "cargas": 3, "descargas": 2}]}, **cambios}


def ops(nombre="Juan", mensaje="Descargó lejos"):
    mov = [{"viaje": 1, "accion": "carga", "operario": "Ana", "ingrediente": "Silo", "kg_real": 110, "kg_teorico": 100},
           {"viaje": 1, "accion": "descarga", "operario": nombre, "rodeo": "Rodeo 1", "kg_real": 100, "kg_teorico": 100}]
    base = {"tipo": "x", "fecha": "2026-12-23", "hora": "07:10", "viaje": 1, "insumo": None}
    al = [{**base, "codigo": "N04", "accion": "descarga", "rodeo": "Rodeo 1", "mensaje": mensaje},
          {**base, "codigo": "N05", "accion": None, "rodeo": None, "mensaje": "Queda poco silo"}]
    return {"disponible": True, "proveedor": "MixerOne", "avisos": [], "ventana": {"desde": "2026-12-10", "hasta": "2026-12-24"},
            "primeras_comidas": [{"fecha": "2026-12-22", "primera": 420, "operario": None, "habitual": 420, "retraso": 0},
                                 {"fecha": "2026-12-23", "primera": 495, "operario": nombre, "habitual": 420, "retraso": 75}],
            **json.loads(json.dumps(operarios.analizar(mov, al, {"puntaje": 8.5, "operarios": {nombre: {"general": 9}}})))}


NADA = {"disponible": False, "mensaje": "Haasten no ofrece este tablero."}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Mixer(unittest.TestCase):
    def correr(self, pasos):
        flujos = _js("flujos")
        previo = """Chart.register = () => {}; const cfgs = {}; globalThis.dibujar = (id, r, c) => { cfgs[id] = c; return { destroy() {} }; };
            const sueltas = []; globalThis.pedirJSON = url => new Promise((si, no) => sueltas.push({ url, si, no }));
            const suelta = (parte, n = 0) => sueltas.filter(s => s.url.includes(parte))[n];
            const x = id => (els[id] || {}).innerHTML || '', t = id => (els[id] || {}).textContent || '';"""
        return json.loads(_node(DOM + BASE + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {"))
                                + flujos[flujos.index("function etiquetaDia("):flujos.index("function linea(")] + _js("entregas") + _js("tabla_con_filtros")
                                + previo + _js("mixer") + "\n(async () => {" + pasos + "})();"))

    def test_tablero_dice_cuanto_se_entrego_sin_contar_hoy(self):
        r = self.correr(f"""cargarTableroMixer(); suelta('/tablero').si({json.dumps(tablero())}); await pausa();
            console.log(JSON.stringify([t('tm-viajes-que'), x('tm-kpis'), t('tm-puntaje'), x('tm-tabla-operarios'), els['tm-viajes'].hidden,
              cfgs['chart-tm-viajes'].data.datasets.map(d => d.tension)]));""")
        self.assertIn("En 1 día descargó 99,0% de lo que pedía la ración. El de hoy está sin terminar.", r[0])
        self.assertIn("1.864", r[1])
        self.assertEqual(r[2], "En conjunto, 8,50. 80% bien, 15,5% regular, 4,5% mal. Lo calcula MixerOne.")
        self.assertLess(r[3].index("Juan"), r[3].index("Ana"))
        self.assertEqual(r[4:], [False, [0, 0, 0]])
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN| · |\d %")

    def test_operarios_cada_alerta_con_quien_la_provoco(self):
        r = self.correr(f"""cargarOperarios(); suelta('/operarios').si({json.dumps(ops())}); await pausa();
            console.log(JSON.stringify([t('op-info'), x('op-kpis'), x('op-tabla'), t('op-gestion'), x('op-tabla-comidas'), x('op-tabla-alertas')]));""")
        self.assertIn("Del jue 10/12/2026 al jue 24/12/2026", r[0])
        self.assertIn("50% de las alertas", r[1])
        self.assertIn("Fuera del corral 1", r[2])
        self.assertEqual(r[3], "Sin una persona detrás: Stock bajo 1.")
        self.assertIn('data-nivel="mal">75 min después', r[4])
        self.assertIn("A la hora habitual", r[4])
        self.assertIn("mié 23/12/2026 07:10", r[5])
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN| · |\d %")

    def test_lo_que_manda_el_mixer_va_escapado(self):
        r = self.correr(f"""cargarOperarios(); suelta('/operarios').si({json.dumps(ops(MALO, MALO))});
            cargarTableroMixer(); suelta('/tablero').si({json.dumps(tablero(MALO, avisos=[MALO]))}); await pausa();
            console.log(JSON.stringify(Object.keys(els).map(x).join('')));""")
        self.assertIn("&lt;img", r)
        self.assertNotIn("<img", r)

    def test_al_cambiar_de_tambo_no_queda_ni_llega_nada_del_anterior(self):
        r = self.correr(f"""const T = {json.dumps(tablero())}, O = {json.dumps(ops())};
            cargarTableroMixer(); suelta('/tablero').si(T); cargarOperarios(); suelta('/operarios').si(O); await pausa();
            cargarTableroMixer(true); cargarOperarios(true);            // quedan en camino
            tamboActual = 'b'; tmDatos = opDatos = evDatos = null;
            cargarTableroMixer(); cargarOperarios();
            const enCamino = [x('tm-kpis'), els['tm-viajes'].hidden, x('op-tabla'), els['op-cuerpo'].hidden];
            suelta('/tablero', 1).si(T); suelta('/operarios', 1).si(O); await pausa();
            const tarde = [tmDatos, opDatos, x('tm-kpis')];
            suelta('/tablero', 2).si({json.dumps(NADA)}); suelta('/operarios', 2).no(new Error('sin red')); suelta('/entrega', 2).no(new Error('sin red')); await pausa();
            const conError = els['ev-bloque'].hidden; evDatos = {json.dumps(NADA)}; const err = t('ev-info'); pintarEntregaVsProduccion();
            console.log(JSON.stringify([enCamino, tarde, t('tm-info'), t('op-info'), err, els['ev-cuerpo'].hidden, conError, els['ev-bloque'].hidden]));""")
        self.assertEqual(r, [["", True, "", True], [None, None, ""], "Haasten no ofrece este tablero.", "No se pudo leer el mixer: sin red",
                             "No se pudo leer la entrega: sin red", True, False, True])


if __name__ == "__main__":
    unittest.main()
