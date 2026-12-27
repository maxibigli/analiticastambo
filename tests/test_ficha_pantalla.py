# -*- coding: utf-8 -*-
"""La Ficha Animal: el JavaScript real en Node, con las cuentas reales de `merito`, `herencia` y `rentabilidad`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ficha_pantalla -v
"""
import datetime
import json
import random
import re
import unittest

import herencia
import merito
import rentabilidad
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node

HOY = datetime.date(2026, 12, 27)


def dia(atras):
    return (HOY - datetime.timedelta(days=atras)).isoformat()


def el_merito(rp=1835):
    """El índice de una vaca entre 60 inventadas. La 9001 es una vaquillona, sin leche medida."""
    R, vida, prod = random.Random(3), [], []
    for i, n in enumerate([1835, 9001] + list(range(100, 158))):
        partos = 0 if n == 9001 else 3 if n == 1835 else R.randint(1, 5)
        f = dict.fromkeys(merito.COLUMNAS_VIDA, 0)
        f.update(rp=n, nacimiento="2021-03-02", salida=None, lactancia=partos, anios_vida=5.8, anios_expuesta=3.8, n_partos=partos,
                 primer_parto="2023-04-10" if partos else None, ultimo_parto="2026-08-29" if partos else None,
                 meses_primer_parto=25 if partos else None, iep=R.randint(370, 460) if partos > 1 else None, n_celos=6,
                 n_servicios=5, n_concepciones=partos, serv_x_conc=1.7 if partos else None, enf_mastitis=i % 3, partos_sin_ternero=i % 2 + 1)
        vida.append([f[c] for c in merito.COLUMNAS_VIDA])
        prod += [[n, k, 36.5 + 3 * k + R.random() * 8, 280, 60] for k in range(1, partos + 1)]
    ctx = merito.preparar({"columns": merito.COLUMNAS_VIDA, "rows": vida},
                          {"columns": ["rp", "lactancia", "kg_dia", "dias", "kg_dia_max"], "rows": prod})
    return dict(merito.de_animal(rp, ctx), escala=merito.escala_rodeo(ctx))


def la_herencia(padre="TORO UNO"):
    cols = ["rp", "anios", "mastitis", "metritis", "dias_ult_mastitis", "dias_ult_metritis"]
    madres = herencia.indice_madres(cols, [[700, 4.2, 3, 0, 200, None], [701, 3.0, 0, 0, None, None], [702, 3.0, 1, 1, 90, 900]])
    toro = {"riesgo": 31.4, "sire": "TORO DOS", "simulado": True, "percentiles": {"mastitis": 22}, "rasgos": {"mastitis": 3.3},
            "produccion": {"pta_leche": 812, "tpi": 2875}}
    return herencia.arbol({"rp": 1835, "padre": padre, "madre_rp": 700, "abuelo_materno": None, "abuela_rp": 650, "abuela_salida": "2024-03-02"},
                          madres, {700: {"lactancias": 4, "kg_dia_prom": 38.4, "kg_dia_max": 61.2}}, lambda n: toro if n == padre else None)


def la_rentabilidad(produce=True, lote=True):
    R = random.Random(8)
    dias = [[dia(d), 1, "Rodeo 1", (44 - d / 12 + R.random() * 3) if produce else 0, 120 - d, 3] for d in range(119, 0, -1)]
    fechas = [f[0] for f in dias]
    costo = {("L1", datetime.date.fromisoformat(f)): 400 * 6100 * (1 + R.random() * .2) for i, f in enumerate(fechas) if i % 9 and i > 20}
    r = rentabilidad.armar({"columns": ["fecha", "grupo_oid", "grupo", "litros", "dim", "lactancia"], "rows": dias},
                           {"columns": ["grupo_oid", "fecha", "vacas"], "rows": [[1, f, 400] for f in fechas]}, costo,
                           {1: "L1"} if lote else {}, 520.0, info={"nacimiento": "2024-05-10", "lactancia": 3 if produce else 0})
    r.update(desde=fechas[0], hasta=fechas[-1], precios={"aviso_estimado": "El precio de Heno pastura es estimado."})
    return r


INFO = {"rp": 1835, "nacimiento": "2021-03-02", "grupo": "Rodeo 1", "grupo_num": 1, "lactancia": 3, "ultimo_parto": "2026-08-29",
        "control_gestacion_esperado": "2027-01-08", "reproductivo": "Inseminada", "del": 120, "produccion_media_7d": 14.23, "produccion_ayer": 42.7,
        "fecha_ayer": dia(1), "ultimo_rcs": 184, "fecha_rcs": "2026-12-09", "ultimo_celo": "2026-11-20", "ultima_inseminacion": "2026-11-21",
        "salida": None, "con_este_numero": 1}
EVENTOS = [{"fecha": f + "T08:00:00", "tipo": t, "detalle": x} for f, t, x in (
    ("2026-11-21", "Inseminación", "N°2"), ("2026-11-20", "Celo", "Detectado"), ("2026-10-30", "Inseminación", "N°1"),
    ("2026-09-20", "Diagnóstico", "Mastitis 1/4 P.D."), ("2026-09-05", "Cambio de grupo", "9 Rodeo 9 -> 1 Rodeo 1"), ("2026-08-29", "Parto", "Facilidad de parto: 1"),
    ("2026-07-01", "Cambio de transponder", "-> 98200012"), ("2025-07-20", "Parto", "Facilidad de parto: 1"), ("2025-12-15", "Control de gestación", "Positivo (+)"),
    ("2024-06-11", "Parto", "Facilidad de parto: 1"), ("2023-04-10", "Parto", "Facilidad de parto: 1"), ("2021-03-02", "Entrada", "Ingreso al rodeo"))]
PRODUCCION = [{"fecha": dia(d), "del": 120 - d, "kg": 42 + d % 5} for d in range(59, 0, -1)]
BCS = [{"fecha": dia(d), "score": 3.25 - (150 - d) % 40 / 100, "del": 120 - d} for d in range(150, 0, -3)]
DIARIO = [{"fecha": dia(d), "kg": 40 + d % 6, "cond_max": 101 + d % 9, "alarma_sangre": 0, "alarma_cond": int(d in (40, 41))} for d in range(110, 0, -1)]
CONTROLES = [{"fecha": dia(18 + 31 * i), "scc": 184 + 90 * i, "grasa": 3.61 + i / 10, "proteina": 3.3, "lactosa": 0, "urea": None} for i in range(3, -1, -1)]


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Ficha(unittest.TestCase):
    def correr(self, pasos, sale="x"):
        ent, mixer, al, m = _js("entregas"), _js("mixer"), _js("alimentacion"), _js("ficha_merito_y_rentabilidad")
        una = lambda js, inicio: re.search(re.escape(inicio) + r".*?;\n", js, re.S).group(0)
        cab = (DOM + BASE + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {", "function fmtDec(v, dec) {"))
               + "".join(una(ent, f"const {n} = ") for n in ("entNum", "entCifras")) + "".join(una(al, f"const {n} = ") for n in ("pesos", "litros", "cvAviso"))
               + mixer[mixer.index("const mxTabla = "):mixer.index("const mxAvisos")] + _js("flujos")[_js("flujos").index("function etiquetaDia"):].split("\n")[0]
               + "\nenlaceRP = v => /^\\d+$/.test(v) ? `<a data-ficha=\"${v}\">${v}</a>` : null;"
               + "const cfgs = {}; dibujar = (id, ref, cfg) => { cfgs[id] = cfg; return { destroy() { delete cfgs[id]; }, resize() {} }; };"
               + "const x = id => (els[id] || {}).innerHTML || '', t = id => (els[id] || {}).textContent || '';")
        return json.loads(_node(cab + _js("ficha") + m[m.index("const LT_TIPOS"):m.index("// La ficha se pide de a partes")]
                                + f"\n{pasos}; console.log(JSON.stringify({sale}));"))

    def limpio(self, html):
        self.assertNotIn("<img", html)
        self.assertNotRegex(html, r"undefined|NaN|null|\d{4}-\d{2}-\d{2}|\(s\)|→")

    def test_los_datos_generales(self):
        r = self.correr(f"pintarFichaInfo({json.dumps(dict(INFO, grupo=MALO))})", "x('ficha-info-grid')")
        self.limpio(r)
        for algo in ("sáb 29/08/2026", "Producción del sáb 26/12/2026", "42,7 kg", "184.000, el mié 09/12/2026", "Promedio por ordeño, 7 días", "14,2 kg"):
            self.assertIn(algo, r)

    def test_la_edad_de_una_que_salio_es_la_del_dia_que_salio(self):
        r = self.correr("", "[edadTexto('2021-03-02', '2024-04-02'), edadTexto('2024-01-10', '2024-01-20'), edadTexto(null)]")
        self.assertEqual(r, ["3 años y 1 mes", "0 meses", "—"])

    def test_los_eventos_y_la_linea(self):
        evs = EVENTOS + [{"fecha": "2026-01-01", "tipo": MALO, "detalle": MALO}]
        r = self.correr(f"pintarFichaEventos({json.dumps(evs)}); pintarLineaTiempo({json.dumps(evs)}, {json.dumps(INFO)})", "[x('ficha-eventos-cuerpo'), x('ficha-linea')]")
        for html in r:
            self.limpio(html)
        self.assertIn("9 Rodeo 9 a 1 Rodeo 1", r[0])
        self.assertIn("Nuevo: 98200012", r[0])
        self.assertIn("sáb 21/11/2026", r[0])
        self.assertNotIn("Salida", r[1])                       # la referencia nombra solo lo que tiene
        self.assertEqual(r[1].count("lt-m"), len(evs))

    def test_el_merito(self):
        r = self.correr(f"pintarFichaMerito({json.dumps(el_merito())})", "['kpis', 'aviso', 'cuerpo', 'extra'].map(k => x('ficha-merito-' + k))")
        for html in r:
            self.limpio(html)
        self.assertIn("vacas comparadas", r[0])
        self.assertEqual(r[2].count("fic-barra"), 4)
        self.assertRegex(r[2], r"\d+,\d litros/día")
        self.assertIn("lun 10/04/2023", r[3])

    def test_sin_leche_no_hay_indice_y_dice_por_que(self):
        r = self.correr(f"pintarFichaMerito({json.dumps(el_merito(9001))})", "['kpis', 'aviso', 'cuerpo'].map(k => x('ficha-merito-' + k))")
        self.assertIn("Sin índice", r[0])
        self.assertNotIn("Confianza", r[0])
        self.assertIn("todavía no tiene historia productiva", r[1])
        self.assertIn("Sin medir", r[2])

    def test_la_herencia(self):
        r = self.correr(f"pintarFichaHerencia({json.dumps(la_herencia(MALO))}, {json.dumps(MALO)})", "[x('ficha-herencia-cuerpo'), x('ficha-herencia-aviso')]")
        for html in r:
            self.limpio(html)
        self.assertIn('Madre: <a data-ficha="700">', r[0])
        self.assertIn("Datos ficticios", r[0])
        self.assertIn("salió del rodeo el sáb 02/03/2024", r[0])
        self.assertIn("38,4", r[0])

    def test_la_rentabilidad_y_sus_graficos(self):
        r = self.correr(f"pintarFichaRent({json.dumps(la_rentabilidad())}); const a = [x('ficha-rent-cuerpo'), x('ficha-rent-aviso'), t('ficha-rent-pie'),"
                        " Object.keys(cfgs), cfgs['chart-ficha-rent-acum'].data.datasets[0].data.slice(-1)[0], els['ficha-rent-grafico'].hidden];"
                        f"pintarFichaRent({json.dumps(la_rentabilidad(produce=False))})", "[a, x('ficha-rent-cuerpo'), Object.keys(cfgs), els['ficha-rent-grafico'].hidden]")
        self.limpio(r[0][0] + r[0][1] + r[0][2] + r[1])
        self.assertEqual(r[0][3], ["chart-ficha-rent", "chart-ficha-rent-acum"])
        self.assertAlmostEqual(r[0][4], la_rentabilidad()["resumen"]["margen"], delta=2)
        self.assertFalse(r[0][5])
        self.assertIn("quedan afuera", r[0][2])
        self.assertEqual(r[2:], [[], True])                    # la vaquillona no hereda el gráfico de la anterior
        self.assertIn("0 litros", r[1])

    def test_con_error_no_queda_plata_a_la_vista(self):
        r = self.correr(f"pintarFichaRent({json.dumps(la_rentabilidad())}); pintarFichaRent({{ error: 'x' }})", "[els['ficha-rent-card'].hidden, Object.keys(cfgs)]")
        self.assertEqual(r, [True, []])

    def test_sin_lote_lo_dice(self):
        r = self.correr(f"pintarFichaRent({json.dumps(la_rentabilidad(lote=False))})", "[x('ficha-rent-aviso'), els['ficha-rent-grafico'].hidden]")
        self.assertIn("no tiene lote asignado", r[0])
        self.assertTrue(r[1])

    def test_los_test_de_leche_van_cada_uno_en_su_grafico(self):
        r = self.correr(f"pintarFichaTest({json.dumps(DIARIO)}, {json.dumps(CONTROLES)}); const a = Object.keys(cfgs).length, tabla = x('ficha-controles');"
                        "pintarFichaTest([], []);", "[a, tabla, Object.keys(cfgs), t('ficha-test-info'), els['ficha-controles-cont'].hidden]")
        self.assertEqual(r[0], 4)
        self.limpio(r[1])
        self.assertLess(r[1].index("mié 09/12/2026"), r[1].index("sáb 07/11/2026") if "sáb 07/11/2026" in r[1] else len(r[1]))
        self.assertIn("3,61%", r[1])
        self.assertNotIn("0,00%", r[1])                         # la lactosa sin medir viene en 0
        self.assertEqual((r[2], r[4]), ([], True))
        self.assertIn("No tiene controles", r[3])

    def test_las_alarmas_se_cuentan(self):
        r = self.correr(f"pintarFichaTest({json.dumps(DIARIO)}, [])", "t('ficha-test-info')")
        self.assertIn("Alarma de conductividad en 2 días", r)
        self.assertNotIn("sangre", r)

    def test_sin_leche_ni_partos_no_queda_un_grafico_vacio(self):
        r = self.correr("pintarFichaProduccion([{ fecha: '2026-12-01', kg: null }]); pintarFichaBcs([{ fecha: '2026-12-01', score: 3, del: null }])",
                        "[Object.keys(cfgs), t('ficha-prod-info'), t('ficha-bcs-que'), els['ficha-prod-caja'].hidden, els['ficha-bcs-caja'].hidden]")
        self.assertEqual(r[0], [])
        self.assertIn("No tiene leche registrada", r[1])
        self.assertIn("Todavía no parió", r[2])
        self.assertEqual(r[3:], [True, True])


if __name__ == "__main__":
    unittest.main()
