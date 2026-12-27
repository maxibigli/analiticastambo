"""«Análisis de Producción»: las tres pestañas con el JavaScript real de la página en Node.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_produccion_pantalla -v
"""
import datetime
import json
import re
import unittest

import pagina_web
import produccion
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node

FIN = datetime.date(2026, 12, 24)


def dia(k):
    return (FIN - datetime.timedelta(days=k)).isoformat()


def analisis(dias=20, a=30.0, b=32.0, dim=(150, 150), flojo=None, nombre="Rodeo 1"):
    """`a` kg por vaca en los últimos 7 días y `b` antes, en el rodeo 1; el rodeo 2 da siempre 25."""
    rodeo, por_del = [], []
    for k in range(dias - 1, -1, -1):
        nuevo, validas = k < 7, 5 if k == flojo else 100
        for numero, grupo, kg in ((1, nombre, a if nuevo else b), (2, "Rodeo 2", 25.0)):
            rodeo.append({"fecha": dia(k), "grupo": grupo, "numero": numero, "vacas": 110, "vacas_v": validas, "kg_v": validas * kg,
                          "dim_prom": dim[0] if nuevo else dim[1]})
        por_del.append({"fecha": dia(k), "banda": "0-30", "lact": 1, "vacas": 50, "vacas_v": 40, "kg_v": 40 * (a if nuevo else b)})
    return {"desde": dia(dias - 1), "hasta": dia(0), "rodeo": rodeo, "del": por_del, "bandas": produccion.BANDAS_DEL}


def flujos(dias=20):
    return {"desde": dia(dias - 1), "hasta": dia(0), "bandas": produccion.BANDAS_DEL, "filas": [
        {"fecha": dia(k), "banda": "0-30", "ordenos": 100, "f_prom": 2.5 if k < 7 else 2.3, "dur_seg": 300, "pct_bajo": None} for k in range(dias)]}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Produccion(unittest.TestCase):
    def correr(self, pasos):
        flujo = _js("flujos")
        ayudas = flujo[flujo.index("function etiquetaDia("):flujo.index("function linea(")] + flujo[flujo.index("const ROD_METRICAS = ["):flujo.index("function rodArmar(")]
        comun = DOM + BASE + "globalThis.varSerie = i => 'var(--serie-' + i + ')';" + "".join(
            _funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {", "function fmtMinSeg(seg) {"))
        previo = """document.getElementById('prod-n').value = '7'; els['prod-dias'] = { ...els['prod-dias'], value: '60' };
            document.getElementById('prod-r-metrica').value = 'kg_vaca'; document.getElementById('prod-d-lact').value = '0';
            const cfgs = {}, ocultos = {}; globalThis.dibujar = (id, r, c) => { cfgs[id] = c;
              ocultos[id] = els[{ 'chart-prod-rodeo': 'prod-r-cuerpo', 'chart-prod-flujo': 'prod-f-cuerpo' }[id] || 'prod-d-cuerpo'].hidden; return { destroy() {} }; };"""
        return json.loads(_node(comun + ayudas + _js("produccion") + "\n(async () => {" + previo + pasos + "})();"))

    def ver(self, d, tab="rodeo", f=None):
        return self.correr(f"""responder = async url => url.includes('flujos_del') ? {json.dumps(f or flujos())} : {json.dumps(d)};
            await cargarProduccion(); activarTabProd({json.dumps(tab)}); await pausa();
            const h = k => (els['prod-' + k] || {{}}).innerHTML || '', t = k => (els['prod-' + k] || {{}}).textContent || '';
            console.log(JSON.stringify({{ cifras: h('cifras'), chips: h('r-chips'), rodeos: h('r-tabla'), etapas: h('d-tabla'), flujo: h('f-tabla'), medidas: h('f-metrica'),
              info: t('info'), periodos: t('periodos'), aviso: t('aviso'), marca: t('r-parciales'), finfo: t('f-info'), ocultos,
              series: Object.fromEntries(Object.entries(cfgs).map(([k, c]) => [k, c.data.datasets.map(s => s.data)])),
              etiquetas: cfgs['chart-prod-rodeo']?.data.labels }}));""")

    def test_dice_cuanto_cambio_y_que_rodeo_bajo(self):
        r = self.ver(analisis(dim=(160, 148)))
        self.assertIn("3,5% menos que en los 7 días anteriores", r["cifras"])
        self.assertEqual(r["aviso"], "El rodeo que más bajó es Rodeo 1: 2,0 kg menos por vaca, con 160 días en leche contra 148 antes.")
        self.assertEqual(r["periodos"], "Del vie 18/12/2026 al jue 24/12/2026, contra los 7 días anteriores: del vie 11/12/2026 al jue 17/12/2026.")
        self.assertFalse(any(r["ocultos"].values()))

    def test_si_ninguno_bajo_lo_dice(self):
        self.assertEqual(self.ver(analisis(a=33))["aviso"], "Ningún rodeo bajó sus kg por vaca.")

    def test_un_dia_incompleto_se_marca_y_no_entra(self):
        r = self.ver(analisis(flojo=0))
        self.assertEqual(r["etiquetas"][-1], "24/12*")
        self.assertIn("Días incompletos: 24/12", r["marca"])
        self.assertIn("al mié 23/12/2026", r["periodos"])

    def test_sin_dias_anteriores_no_compara(self):
        r = self.ver(analisis(dias=6))
        self.assertIn("sin días anteriores completos", r["periodos"])
        self.assertNotIn("anteriores", r["cifras"])
        self.assertEqual(r["aviso"], "")

    def test_etapas_y_flujo(self):
        d = self.ver(analisis(), "del")
        self.assertIn("<small>antes 32,0</small>", d["etapas"])
        self.assertIn("2,0 menos", d["etapas"])
        f = self.ver(analisis(), "flujo")
        self.assertIn("0,20 más", f["flujo"])
        self.assertIn("5:00<small>igual</small>", f["flujo"])
        self.assertNotIn("pct_bajo", f["medidas"])           # lo que la sala no mide no se ofrece
        self.assertFalse(f["ocultos"]["chart-prod-flujo"])

    def test_textos_limpios_y_escapados(self):
        for tab in ("rodeo", "del", "flujo"):
            todo = json.dumps(self.ver(analisis(nombre=MALO), tab), ensure_ascii=False).split('"ocultos"')[0]
            self.assertNotRegex(todo.replace(MALO.replace('"', '\\"'), ""), r"undefined|NaN| · |[▲▼]")
        r = self.ver(analisis(nombre=MALO))
        self.assertNotIn("<img", (r["chips"] + r["rodeos"] + r["cifras"]).lower())

    def test_no_queda_nada_del_tambo_anterior(self):
        for falla in (False, True):
            r = self.correr(f"""let soltar; responder = () => new Promise((si, no) => {{ soltar = () => {'no(new Error("viejo"))' if falla else 'si(' + json.dumps(analisis()) + ')'}; }});
                const p = cargarProduccion(); await pausa(); tamboActual = 'b'; olvidarProduccion(); soltar(); await p;
                console.log(JSON.stringify([prodDatos, els['prod-info'].textContent, els['prod-r-cuerpo'].hidden, Object.keys(cfgs).length]));""")
            self.assertEqual(r, [None, "", True, 0])

    def test_el_flujo_de_otro_periodo_no_pisa_al_nuevo(self):
        r = self.correr(f"""const sueltas = []; responder = async url => url.includes('flujos_del') ? new Promise(si => sueltas.push(si)) : {json.dumps(analisis())};
            prodTabActual = 'flujo'; await cargarProduccion(); await cargarProduccion(); await pausa();
            sueltas[1]({json.dumps(flujos(10))}); await pausa(); sueltas[0]({json.dumps(flujos(20))}); await pausa();
            console.log(JSON.stringify([sueltas.length, prodFlujo.dias.length]));""")
        self.assertEqual(r, [2, 10])

    def test_la_pagina_tiene_lo_que_el_codigo_pide(self):
        fuente = pagina_web.fuente()
        ids = set(re.findall(r'id="((?:prod|chart-prod)-[\w-]+)"', fuente))
        pedidos = set(re.findall(r"'((?:prod|chart-prod)-[\w-]+)'", _js("produccion")))
        self.assertEqual(pedidos - ids, set())


if __name__ == "__main__":
    unittest.main()
