"""«Alimentación › Conversión histórica»: el JavaScript real en Node, con las cuentas reales de `conversion_historica`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_conversion_historica_pantalla -v
"""
import datetime
import json
import unittest

import conversion_historica as ch
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node

INICIO = datetime.date(2026, 9, 7)      # lunes de la semana 37


def historia(lote="Rodeo 1", controles=True, costos=True, semanas=10, **mas):
    """`lote` (300 vacas) y Rodeo 2 (200). El segundo no tiene descargas en la 3.ª semana ni precio en la 5.ª."""
    tabla = lambda c, f: {"columns": c, "rows": f}
    prod, ms, costo, lact = [], {}, {}, []
    for k in range(semanas * 7):
        d, sem = INICIO + datetime.timedelta(days=k), k // 7
        for oid, nombre, vacas, kg, come in ((1, lote, 300, 40 + sem, 23), (2, "Rodeo 2", 200, 36 + sem, 23)):
            prod.append([oid, d.isoformat(), vacas, float(vacas * kg), nombre])
            if oid == 2 and sem == 2:
                continue
            ms[(nombre, d)] = float(vacas * come)
            if costos and not (oid == 2 and sem == 4):
                costo[(nombre, d)] = vacas * come * 300.0
        for b, vacas, kg in (("L1", 100 + 10 * sem, 32), ("L2", 200, 42), ("L3+", 200 - 10 * sem, 44)):
            lact.append([d.isoformat(), b, vacas, float(vacas * kg)])
    hoy = INICIO + datetime.timedelta(days=semanas * 7)
    r = ch.armar(tabla(["grupo", "fecha", "vacas", "kg_leche", "nombre"], prod), ms, {1: lote, 2: "Rodeo 2"},
                 tabla(["fecha", "vacas", "grasa", "proteina", "lactosa"], [["2026-10-10", 480, 3.8, 3.3, None]] if controles else []),
                 hoy, [1, 2], costo_lote_dia=costo or None, precio_litro=500.0 if costos else None)
    r["por_lactancia"] = ch.lactancia(tabla(["fecha", "bucket", "vacas", "kg_leche"], lact), hoy)
    r.update({"desde": INICIO.isoformat(), "hasta": "2026-11-15", "composicion": {"fuente": "control"}, "precios": {}, **mas})
    return json.loads(json.dumps(r, default=str))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Historica(unittest.TestCase):
    def correr(self, pasos):
        flujos, mixer, al = _js("flujos"), _js("mixer"), _js("alimentacion")
        previo = """const cfgs = {}, rotos = []; globalThis.dibujar = (id, r, c) => { cfgs[id] = c; return { destroy() { rotos.push(id); } }; };
            const sueltas = []; globalThis.pedirJSON = url => new Promise((si, no) => sueltas.push({ url, si, no }));
            const x = id => (els[id] || {}).innerHTML || '', t = id => (els[id] || {}).textContent || '';"""
        return json.loads(_node(
            DOM + BASE + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {", "function fmtDec(v, dec) {"))
            + flujos[flujos.index("function etiquetaDia("):flujos.index("function linea(")]
            + "".join(_funcion(f) for f in ("function serieTipo(", "function graficoTipado("))
            + _js("entregas") + _js("tabla_con_filtros") + previo + mixer[mixer.index("const mxTabla = "):mixer.index("const mxAvisos")]
            + al[al.index("let cvDatos = null"):al.index("document.getElementById('ch-aplicar')")]
            + "\n(async () => {" + pasos + "; process.exit(0); })();"))

    def ver(self, d, extra="null"):
        return self.correr(f"""cargarConversionHistorica(); sueltas[0].si({json.dumps(d)}); await pausa();
            console.log(JSON.stringify({{ info: t('ch-info'), diag: x('ch-diagnostico'), kpis: x('ch-kpis'), compo: x('ch-composicion'), libres: x('ch-libres-aviso'),
              semanas: x('ch-tabla-semanas'), meses: x('ch-tabla-meses'), lact: x('ch-lact-diagnostico'), fuera: x('ch-excluidos'), oculto: els['ch-cuerpo'].hidden, extra: {extra} }}));""")

    def test_completa(self):
        d = historia()
        self.assertTrue([s for s in d["semanas"] if s["parcial"]] and [s for s in d["semanas"] if s["parcial_costo"]])      # el caso existe
        r = self.ver(d, """[cfgs['chart-ch-sem'].data.labels, cfgs['chart-ch-libres'].data.labels, cfgs['chart-ch-lotes'].data.datasets.map(s => s.data[2]),
            cfgs['chart-ch-lact-vacas'].data.datasets.map(s => s.data[0]), cfgs['chart-ch-mes'].data.labels]""")
        self.assertIn("10 semanas con datos, 9 completas, del lun 07/09/2026 al dom 15/11/2026", r["info"])
        self.assertIn("Semana del lun 09/11/2026", r["kpis"])
        self.assertLess(r["semanas"].index("lun 09/11/2026"), r["semanas"].index("lun 07/09/2026"))      # la última arriba
        self.assertEqual(r["semanas"].count("Parcial"), 1)
        self.assertIn("lun 05/10/2026 (60% de las vacas)", r["libres"])
        self.assertIn("Control del sáb 10/10/2026, 480 vacas", r["meses"])
        self.assertIn("Sin grasa ni proteína", r["meses"])
        self.assertIn("meses sin grasa ni proteína", r["compo"])
        self.assertIn("sobre todo por la mezcla", r["lact"])
        semanas, libres, lotes, vacas, meses = r["extra"]
        self.assertEqual((semanas[0], len(semanas)), ("07/09", 10))
        self.assertNotIn("05/10", libres)                       # con media ración sin precio, el margen saldría mejor de lo que fue
        self.assertIsNotNone(lotes[0])
        self.assertIsNone(lotes[1])                             # Rodeo 2 sin descargas: hueco, no cero
        self.assertEqual(vacas, [100, 200, 200])                # vacas por día, no vacas-día
        self.assertEqual(meses, ["oct 2026"])
        self.assertFalse(r["oculto"])
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN|null%| · |\d %|\d-S\d|→")

    def test_que_dice_de_la_tendencia(self):
        dg = lambda **k: self.ver(historia(diagnostico=k))["diag"]
        self.assertIn("Se puede leer como tendencia", dg(semanas=9, confiable=True, corr_ms=-0.1, corr_leche=0.9))
        self.assertIn("No la leas como mejora", dg(semanas=9, confiable=False, corr_ms=-0.8, corr_leche=0.1, motivo="x"))
        self.assertIn("Todavía no se puede", dg(semanas=2, confiable=False, motivo="x"))      # pocas semanas no es «mide las descargas»

    def test_sin_precios_ni_control(self):
        r = self.ver(historia(controles=False, costos=False), "[els['ch-libres-cont'].hidden, els['ch-meses-graficos'].hidden, 'chart-ch-libres' in cfgs, 'chart-ch-mes' in cfgs]")
        self.assertEqual(r["extra"], [True, True, False, False])
        self.assertIn("Sin grasa ni proteína", r["kpis"])

    def test_de_donde_baja_el_promedio(self):
        base = historia()["por_lactancia"]
        def lectura(total, mezcla, rinde):
            x = {**base["descomposiciones"][0], "delta_total": total, "efecto_mezcla": mezcla, "efecto_productividad": rinde}
            return self.ver(historia(por_lactancia={**base, "descomposiciones": [x]}))["lact"]
        self.assertIn("sobre todo por la mezcla", lectura(-2, -1.5, -0.5))
        self.assertIn("cada lactancia produce menos", lectura(-2, -0.5, -1.5))
        self.assertIn("el promedio subió", lectura(1, -0.5, 1.5))
        self.assertIn("no le restó", lectura(-1, 0.5, -1.5))
        self.assertIn("casi no cambió", lectura(0.04, -0.2, 0.24))

    def test_el_lunes_de_cada_semana(self):
        """La clave la arma el servidor con la semana ISO; el lunes de la pantalla tiene que ser el mismo, también al cambiar de año."""
        dias = [datetime.date(a, m, d) for a in (2020, 2021, 2024, 2026, 2027) for m, d in ((1, 1), (1, 4), (6, 15), (12, 28), (12, 31))]
        claves = [ch.semana_de(d) for d in dias]
        r = self.correr(f"console.log(JSON.stringify({json.dumps([c for c, _ in claves])}.map(chLunes)))")
        self.assertEqual([x[-10:] for x in r], [lunes.strftime("%d/%m/%Y") for _, lunes in claves])
        self.assertTrue(all(x.startswith("lun ") for x in r))

    def test_los_nombres_van_escapados(self):
        r = self.ver(historia(lote=MALO, descartes=[{"lote": MALO, "semanas": 1, "motivo": MALO}], sin_mapear=[MALO], fuera_ordene=[MALO],
                              precios={"aviso_mixer": MALO, "aviso_estimado": MALO}, composicion={"sin_usina": MALO}))
        todo = "".join(v for v in r.values() if isinstance(v, str))
        self.assertIn("&lt;img", todo)
        self.assertNotIn("<img", todo)

    def test_ni_otro_tambo_ni_un_error_dejan_numeros_viejos(self):
        r = self.correr(f"""const D = {json.dumps(historia())};
            cargarConversionHistorica(); sueltas[0].si(D); await pausa();
            chDatos = null; cargarConversionHistorica();
            tamboActual = 'b'; chDatos = null; cargarConversionHistorica();
            const enCamino = [x('ch-kpis'), x('ch-tabla-semanas'), els['ch-cuerpo'].hidden, rotos.length];
            sueltas[1].si(D); await pausa(); const tarde = [chDatos, x('ch-kpis')];
            sueltas[2].no(new Error('sin red')); await pausa();
            console.log(JSON.stringify([enCamino, tarde, t('ch-info'), els['ch-cuerpo'].hidden]));""")
        self.assertEqual(r, [["", "", True, 9], [None, ""], "No se pudo armar la historia: sin red", True])


if __name__ == "__main__":
    unittest.main()
