"""«Entrega de Leche»: las cargas y el balance con el JavaScript real de la página en Node y las cuentas reales del servidor.
La calidad según el comprador y la comparación están en tests/test_laserenisima_por_tambo.py.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_entregas_pantalla -v
"""
import json
import re
import unittest

import balance_leche
import cicla
import pagina_web
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node


def carga(fecha, litros=20000, temp=3.5, venta=True, **mas):
    return {"fecha": fecha, "carga": "77", "nro_cliente": "5003" if venta else "23", "destino": "serenisima" if venta else "guachera",
            "destino_label": "La Serenísima" if venta else "Guachera", "es_venta": venta, "lts_cicla": litros, "temperatura": temp,
            "alerta_temp": temp is not None and temp > 4, "diferencia_pct": None, "alerta_diferencia": False, **mas}


def respuesta(cargas, **mas):
    return {"origen": "cicla", "origenes": [{"id": "cicla", "label": "Caudalímetro"}], "cargas": cargas,
            "resumen": cicla.resumen(cargas), "incompleto": False, **mas}


def balance(tanque=True, precio=500.0, camion=None, **mas):
    dias = [f"2026-12-{d:02d}" for d in range(1, 6)]
    kg = [{"fecha": f, "kg": 20000.0, "vacas": 700} for f in dias]
    milky = {f: {"venta": 20000.0, "total": 20400.0} for f in dias} if tanque else {}
    if tanque:
        milky[dias[2]] = {"venta": 22000.0, "total": 22400.0}
    d = balance_leche.calcular(kg, milky, camion if camion is not None else {f: 20000.0 for f in dias}, 1.02, con_tanque=tanque, precio_litro=precio)
    return {**d, "desde": dias[0], "hasta": dias[-1], "precio_leche": {"valor": precio, "estimado": False}, "camion_fuente": "la_serenisima",
            "camion_fuente_label": "La Serenísima", "avisos": [], "cicla_incompleto": False, "factor_defecto": 1.02, "factor_densidad": 0.971, **mas}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Entregas(unittest.TestCase):
    def correr(self, pasos):
        flujos = _js("flujos")
        ayudas = flujos[flujos.index("function etiquetaDia("):flujos.index("function linea(")]
        comun = DOM + BASE.replace("globalThis.hoyISO = () => '2026-12-24'; globalThis.menosDias = () => '2025-12-24';", "") + "".join(
            _funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {", "function serieTipo(ds, tipo) {",
                                                     "function tiposGuardados() {", "function tipoGuardado(id) {", "function guardarTipo(id, tipo) {"))
        comun += """
            const TIPOS_GRAFICO = { line: 'Líneas', bar: 'Barras', point: 'Puntos' }, guardado = {};
            globalThis.localStorage = { getItem: k => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v; } };
        """
        previo = """const cfgs = {}, ocultos = []; globalThis.dibujar = (id, r, c) => { cfgs[id] = c;
              if (els[id.includes('cicla') ? 'cicla-cuerpo' : 'balance-cuerpo'].hidden) ocultos.push(id); return { destroy() {} }; };
            const x = id => (els[id] || {}).innerHTML || '', t = id => (els[id] || {}).textContent || '';"""
        return json.loads(_node(comun + ayudas + _js("entregas") + _js("balance") + "\n(async () => {" + previo + pasos + "})();"))

    def cargas(self, d):
        return self.correr(f"""responder = async () => ({json.dumps(d)}); await cargarCicla();
            console.log(JSON.stringify({{ aviso: t('cicla-aviso'), info: t('cicla-info'), cifras: x('cicla-kpis'), calientes: x('cicla-hallazgos'),
              destinos: x('cicla-destinos'), tabla: x('cicla-tabla'), uso: x('cicla-uso-interno'), cuerpo: els['cicla-cuerpo'].hidden, ocultos,
              graficos: Object.keys(cfgs) }}));""")

    def balance(self, d):
        return self.correr(f"""responder = async () => ({json.dumps(d)}); await cargarBalance();
            console.log(JSON.stringify({{ info: t('balance-info'), cifras: x('balance-cascada'), tabla: x('balance-tabla'), ocultos,
              factor: t('balance-factor-ver'), series: (cfgs['chart-balance']?.data.datasets || []).map(s => s.label) }}));""")

    def test_avisa_la_venta_caliente_y_nombra_aparte_la_guachera(self):
        r = self.cargas(respuesta([carga("24/12/2026 06:10:00", temp=5.2), carga("24/12/2026 9:00:00", 600, 7.0, False), carga("23/12/2026 18:00:00", temp=None)]))
        self.assertEqual(r["aviso"], "1 carga a la venta con más de 4 °C. La más caliente, el jue 24/12/2026 06:10, con 5,2 °C. "
                                     "Además, 1 a otros destinos. 1 sin temperatura.")
        self.assertLess(r["calientes"].index("5,2 °C"), r["calientes"].index("7,0 °C"))
        self.assertIn("40.000", r["cifras"])
        self.assertEqual(r["ocultos"], [])

    def test_sin_temperatura_no_dice_que_esta_todo_bien(self):
        self.assertEqual(self.cargas(respuesta([carga("24/12/2026 06:10:00", temp=None)]))["aviso"], "Ninguna carga trae la temperatura.")
        self.assertEqual(self.cargas(respuesta([carga("24/12/2026 06:10:00")]))["aviso"], "Ninguna carga a la venta pasó los 4 °C.")

    def test_sin_cargas_no_muestra_nada(self):
        r = self.cargas(respuesta([], origen="delpro", uso_interno=[], calidad={}))
        self.assertTrue(r["cuerpo"])
        self.assertIn("no tiene despachos cargados", r["info"])
        self.assertEqual(r["graficos"], [])

    def test_despachos_de_delpro_con_calidad_y_uso_interno_escapados(self):
        c = carga("24/12/2026", remito=MALO, tanque=MALO, camion=MALO, calidad={"grasa": 3.61, "proteina": None, "rcs": 210, "cbt": None})
        c["destino_label"] = MALO
        r = self.cargas(respuesta([c], origen="delpro", calidad={"grasa": {"promedio": 3.61, "n": 1}},
                                  uso_interno=[{"fecha": "24/12/2026", "litros": 300, "uso_label": MALO}]))
        self.assertIn("3,61%", r["cifras"])
        self.assertIn("Informada en 1 de 1", r["cifras"])
        self.assertIn("300 litros que no se vendieron", r["uso"])
        todo = r["tabla"] + r["uso"] + r["destinos"] + r["calientes"]
        self.assertNotIn("<img", todo.lower())
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN| · ")

    def test_balance_dice_cuanto_y_donde(self):
        r = self.balance(balance())
        self.assertIn("Del mar 01/12/2026 al sáb 05/12/2026: 5 días cerrados en DelPro, 1 con más de 3% de diferencia.", r["info"])
        self.assertIn("+$1.000.000", r["cifras"])                        # 2.000 litros a $500
        self.assertIn("no es una pérdida confirmada", r["cifras"])
        self.assertIn("jue 03/12/2026", r["tabla"])
        self.assertIn("bal-alerta", r["tabla"])
        self.assertEqual(r["series"][:2], ["De la sala al tanque", "Del tanque al camión"])
        self.assertEqual((r["ocultos"], r["factor"]), ([], "1,02"))
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN| · |→")

    def test_balance_sin_precio_no_inventa_plata(self):
        r = self.balance(balance(precio=None))
        self.assertNotIn("$", r["cifras"] + r["tabla"])
        self.assertIn("Falta el precio de la leche", r["cifras"])
        self.assertIn("+2.000 litros", r["tabla"])

    def test_balance_sin_caudalimetro_compara_directo(self):
        r = self.balance(balance(tanque=False))
        self.assertEqual(r["series"][0], "De la sala al camión")
        self.assertNotIn("Tanque", r["tabla"] + r["cifras"])

    def test_cada_grafico_recuerda_su_tipo_y_los_limites_siguen_en_linea(self):
        d = json.dumps(respuesta([carga("24/12/2026 06:10:00", temp=5.2), carga("23/12/2026 06:10:00")]))
        r = self.correr(f"""responder = async () => ({d});
            const ver = id => [cfgs[id].type, cfgs[id].options.scales.y.beginAtZero, cfgs[id].data.datasets.map(s => [s.type, s.showLine !== false])];
            await cargarCicla(); const antes = ver('chart-cicla-temp');
            cambiarTipoGrafico('chart-cicla-temp', 'bar'); cambiarTipoGrafico('chart-cicla-dif', 'point');
            await cargarCicla(); const despues = [ver('chart-cicla-temp'), ver('chart-cicla-dif')];
            guardado.lactia_tipos_grafico = '{{"chart-cicla-temp":"constructor"}}'; const raro = tipoGuardado('chart-cicla-temp');
            guardado.lactia_tipos_grafico = 'roto'; console.log(JSON.stringify([antes, despues, raro, tipoGuardado('chart-cicla-temp')]));""")
        self.assertEqual(r[0], ["line", False, [["line", True], ["line", True]]])
        self.assertEqual(r[1], [["bar", True, [["bar", True], ["line", True]]], ["line", False, [["line", False]]]])
        self.assertEqual(r[2:], ["line", "line"])

    def test_todo_grafico_de_la_pagina_tiene_su_selector(self):
        fuente = pagina_web.fuente()
        dibujos = set(re.findall(r"grafica(?:Umbral|Balance)\('(chart-[a-z-]+)'", fuente))
        self.assertEqual(len(dibujos), 9)
        self.assertEqual(dibujos, set(re.findall(r'data-tipo-graf="([^"]+)"', fuente)))

    def test_nada_del_tambo_anterior(self):
        for funcion, limpiar, cuerpo, info, d in (("cargarCicla", "limpiarCicla", "cicla-cuerpo", "cicla-info", respuesta([carga("24/12/2026")])),
                                                  ("cargarBalance", "limpiarBalance", "balance-cuerpo", "balance-info", balance())):
            with self.subTest(funcion=funcion):
                r = self.correr(f"""const sueltas = []; responder = () => new Promise(si => sueltas.push(si));
                    const p = {funcion}(); await pausa(); tamboActual = 'b'; {limpiar}();
                    const q = {funcion}(); await pausa(); sueltas[0]({json.dumps(d)}); await p;
                    console.log(JSON.stringify([sueltas.length, els['{cuerpo}'].hidden, t('{info}'), Object.keys(cfgs).length]));""")
                self.assertEqual((r[0], r[1], r[3]), (2, True, 0))       # el segundo pedido sale aunque el primero siga en camino
                self.assertRegex(r[2], "^Leyendo")
        bloque = pagina_web.fuente().split("else if (id === 'entregas') {")[1].split("\n  }")[0]
        self.assertIn("limpiarCicla();", bloque)
        self.assertIn("limpiarBalance();", bloque)

    def test_la_pagina_tiene_lo_que_el_codigo_pide(self):
        fuente = pagina_web.fuente()
        patron = r"(?:chart-)?(?:cicla|laser|balance|comparar)(?:-[a-z-]+)?"
        ids = set(re.findall(rf'id="({patron})"', fuente))
        codigo = _js("entregas") + _js("balance") + _js("repro_gestacion_y_performance").split("let chartComparar")[1]
        self.assertEqual(set(re.findall(rf"(?:getElementById|\$|poner|graficaUmbral)\('({patron})'", codigo)) - ids, set())


if __name__ == "__main__":
    unittest.main()
