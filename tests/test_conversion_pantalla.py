"""«Alimentación › Eficiencia de conversión»: el JavaScript real en Node, con la cuenta real de `alimentacion.analizar`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_conversion_pantalla -v
"""
import datetime
import json
import unittest

import alimentacion
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node


def analisis(solidos=True, nombre="Rodeo 1", desde="2026-11-01"):
    """Rodeo 1 con todo, Rodeo 9 con 5 kg de materia seca por vaca: imposible, no entra."""
    tabla = lambda c, f: {"columns": c, "rows": f}
    grupo = lambda oid, n, cab: {"oid": oid, "nombre": n, "numero": oid, "cabezas": cab, "es_ordene": True}
    dia = datetime.date(2026, 11, 1)
    r = alimentacion.analizar(
        tabla(["grupo", "fecha", "vacas", "kg_leche"], [[1, "2026-11-01", 300, 12000.0], [9, "2026-11-01", 40, 800.0]]),
        tabla(["rp", "grupo", "kg_leche", "dias", "lactancia", "dim"], [[752, 1, 40.0, 1, 2, 120], [474, 1, 30.0, 1, 1, 60]]),
        tabla(["rp", "controles", "grasa", "proteina", "lactosa", "controles_lactosa", "ultimo"],
              [[752, 1, 3.8, 3.3, None, 0, "2026-11-01"]] if solidos else []),
        {("RODEO 1", dia): 6000.0, ("ENFERMERIA", dia): 200.0}, [grupo(1, nombre, 300), grupo(9, "Rodeo 9", 40)],
        {1: "Rodeo 1", 9: "Enfermeria"}, {"recetas": {nombre: 48.5}})
    return json.loads(json.dumps({**r, "desde": desde, "hasta": "2026-11-28", "dias": 28}, default=str))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Conversion(unittest.TestCase):
    def correr(self, pasos):
        flujos, mixer, al = _js("flujos"), _js("mixer"), _js("alimentacion")
        previo = """const cfgs = {}, rotos = []; globalThis.dibujar = (id, r, c) => { cfgs[id] = c; return { destroy() { rotos.push(id); } }; };
            const sueltas = []; globalThis.pedirJSON = url => new Promise((si, no) => sueltas.push({ url, si, no }));
            const suelta = n => sueltas.filter(s => s.url.includes('/conversion?'))[n];
            const x = id => (els[id] || {}).innerHTML || '', t = id => (els[id] || {}).textContent || '';"""
        return json.loads(_node(
            DOM + BASE + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {", "function fmtDec(v, dec) {"))
            + flujos[flujos.index("function etiquetaDia("):flujos.index("function linea(")] + _js("entregas") + _js("tabla_con_filtros") + previo
            + mixer[mixer.index("const mxTabla = "):mixer.index("const mxAvisos")]
            + al[al.index("let cvDatos = null"):al.index("// Litros libres. Usa el MISMO")]
            + "\n(async () => {" + pasos + "; process.exit(0); })();"))

    def test_con_solidos(self):
        r = self.correr(f"""cargarConversion(); suelta(0).si({json.dumps(analisis())}); await pausa();
            console.log(JSON.stringify([t('cv-info'), x('cv-kpis'), x('cv-avisos'), x('cv-tabla-grupos'), x('cv-tabla-vacas'), x('cv-composicion') + x('cv-energia'),
              cfgs['chart-cv'].data.labels, t('cv-titulo-grupo'), els['cv-cuerpo'].hidden, x('cv-diagnostico')]));""")
        self.assertIn("Del dom 01/11/2026 al sáb 28/11/2026", r[0])
        self.assertIn("0,142", r[1])
        self.assertIn("En la banda habitual", r[1])
        self.assertIn("40 vacas en ordeñe quedan sin analizar", r[2])
        self.assertIn("Solo 5,0 kg de materia seca", r[2])
        self.assertIn("No confiable", r[3])
        self.assertIn("sin dato", r[4])
        self.assertLess(r[4].index("752"), r[4].index("474"))      # primero la que más produce
        self.assertIn("Una vaca queda sin dato", r[5])
        self.assertIn("Sin lactosa medida", r[5])
        self.assertEqual(r[6:9], [["Rodeo 1"], "Sólidos por kg de materia seca", False])      # el no confiable no va al gráfico
        self.assertIn("48,5%", r[9])
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN|null| · |\d %")

    def test_sin_grasa_ni_proteina_toma_su_lugar_la_leche(self):
        r = self.correr(f"""cargarConversion(); suelta(0).si({json.dumps(analisis(solidos=False))}); await pausa();
            console.log(JSON.stringify([cfgs['chart-cv'].data.datasets[0].data, els['cv-lce-cont'].hidden, t('cv-titulo-grupo'), x('cv-composicion'), x('cv-kpis')]));""")
        self.assertEqual(r[:3], [[2], True, "Leche por kg de materia seca"])
        self.assertIn("Sin grasa ni proteína", r[3])

    def test_los_nombres_van_escapados(self):
        r = self.correr(f"""cargarConversion(); suelta(0).si({json.dumps(analisis(nombre=MALO))}); await pausa();
            console.log(JSON.stringify(Object.keys(els).map(x).join('')));""")
        self.assertIn("&lt;img", r)
        self.assertNotIn("<img", r)

    def test_ni_otro_tambo_ni_un_error_dejan_numeros_viejos(self):
        r = self.correr(f"""const D = {json.dumps(analisis())};
            cargarConversion(); suelta(0).si(D); await pausa();
            cvDatos = null; cargarConversion();                         // quedó en camino
            tamboActual = 'b'; cvDatos = cvMixer = null; cargarConversion();
            const enCamino = [x('cv-kpis'), x('cv-tabla-vacas'), els['cv-cuerpo'].hidden, rotos.length];
            suelta(1).si(D); await pausa(); const tarde = [cvDatos, x('cv-kpis')];
            suelta(2).no(new Error('sin red')); await pausa();
            console.log(JSON.stringify([enCamino, tarde, t('cv-info'), els['cv-cuerpo'].hidden]));""")
        self.assertEqual(r, [["", "", True, 2], [None, ""], "No se pudo calcular la conversión: sin red", True])


if __name__ == "__main__":
    unittest.main()
