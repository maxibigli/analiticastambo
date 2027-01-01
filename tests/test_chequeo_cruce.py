"""El chequeo de máquina contra todos los ordeños: períodos, turnos, unidades, vacas y lectura de DelPro. Con ordeños inventados."""
import datetime as dt
import os
import random
import sys
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
import chequeo_cruce as cc
import db
import dia_tambo
import unidades
from salas import convencional

DIA = dt.date(2026, 3, 20)
COLS = list(unidades.COLUMNAS) + ["hora", "numero", "rp"]
RANGOS = cc.periodos(DIA, dt.datetime(2026, 5, 1))


def ordeno(dia, hora, puesto, animal, **kw):
    f = {**dict.fromkeys(COLS, 0), "error_medidor": None, "puesto": puesto, "lado": 1 if puesto <= 10 else 2, "animal": animal, "rp": animal - 1000, "kg": 12.0,
         "esperado": 12.0, "conductividad": 100, "cond_valida": 1, "flujo_medio": 2.5, "flujo_pico": 4.0, "flujo_0_15": .8, "flujo_15_30": 1.5, "flujo_30_60": 2,
         "flujo_60_120": 3, "flujo_retiro": .4, "bajo_arranque": 10, "duracion_s": 300, "dia": (dia - RANGOS["antes"][0]).days, "hora": hora.isoformat(), **kw}
    return [f[c] for c in COLS]


def sala(hasta=DIA + dt.timedelta(days=14)):
    """20 puestos (10 unidades). La unidad 7 desliza en la mitad hasta el chequeo; el turno de la mañana es el bimodal."""
    g, filas, dia = random.Random(1), [], RANGOS["antes"][0]
    while dia <= hasta:
        for t, h in enumerate((5, 17)):
            for i in range(200):
                p = i % 20 + 1
                filas.append(ordeno(dia, dt.datetime(dia.year, dia.month, dia.day, h) + dt.timedelta(seconds=60 * i), p, 1001 + (i * 3 + t) % 200, numero=t + 1,
                                    flujo_15_30=.5 if g.random() < (.6 if t == 0 else .1) else 1.5,
                                    deslizamientos=int(g.random() < (.5 if (p - 1) % 10 == 6 and dia < DIA else .05))))
        dia += dt.timedelta(days=1)
    return filas


def analizar(filas, vacas=(), rangos=RANGOS, sectores=2):
    return cc.analizar(COLS, filas, DIA, rangos, (2, 10), {}, list(vacas), sectores)


class Periodos(unittest.TestCase):
    def test_dos_semanas_de_cada_lado_sin_el_dia(self):
        self.assertEqual(RANGOS, {"antes": (dt.date(2026, 3, 6), dt.date(2026, 3, 19)), "despues": (dt.date(2026, 3, 21), dt.date(2026, 4, 3))})

    def test_despues_espera_tres_dias_completos(self):
        self.assertIsNone(cc.periodos(DIA, dt.datetime(2026, 3, 23, 20))["despues"])
        self.assertEqual(cc.periodos(DIA, dt.datetime(2026, 3, 24, 8))["despues"][1], dt.date(2026, 3, 23))


class Cruce(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.filas = sala()
        cls.r = analizar(cls.filas, [{"n": 1, "rp": "1", "unidad": 7, "animal": 1001}])

    def medida(self, k):
        return next(m for m in self.r["sala"] if m["clave"] == k)

    def test_por_turno(self):
        b = self.medida("bimodal")
        self.assertEqual([t["hora"] for t in self.r["turnos"]], ["05:00", "17:00"])
        self.assertAlmostEqual(b["turnos"][0], 60, delta=4)
        self.assertAlmostEqual(b["turnos"][1], 10, delta=4)
        self.assertAlmostEqual(b["antes"], 35, delta=3)
        self.assertEqual((self.r["antes"]["ordenos"], self.r["despues"]["ordenos"]), (5600, 5600))

    def test_dia_por_dia(self):
        d = self.r["diario"]
        self.assertEqual((d["dias"][0], d["dias"][14], d["dias"][-1], len(d["dias"])), ("2026-03-06", "2026-03-20", "2026-04-03", 29))
        x = d["medidas"]["deslizamientos"]
        self.assertGreater(sum(x[:14]) / 14, sum(x[15:]) / 14 + 2)          # la unidad 7 se arregló el día del chequeo
        self.assertEqual(analizar(self.filas[:410])["diario"]["medidas"]["patadas"][1], None)          # 10 ordeños no alcanzan

    def test_por_sector_y_sin_sectores(self):
        d = self.medida("deslizamientos")
        self.assertEqual([s["puestos"] for s in self.r["sectores"]], ["1–5 y 11–15", "6–10 y 16–20"])
        self.assertGreater(d["sectores"][1], d["sectores"][0] + 5)
        self.assertEqual(analizar(self.filas[:3000], sectores=0)["sectores"], [])

    def test_la_unidad_que_fallaba_y_se_arreglo(self):
        u = {x["unidad"]: x for x in self.r["unidades"]}
        self.assertEqual(len(u), 10)
        self.assertLess(u[7]["puntaje"], 90)
        self.assertEqual((u[7]["perdidas"][0]["nombre"], u[7]["medidas"], u[7]["puestos"]), ("Deslizamientos", [{"n": 1, "rp": "1"}], [7, 17]))
        self.assertGreater(u[7]["despues"], u[7]["puntaje"])
        self.assertEqual(u[1]["medidas"], [])

    def test_la_vaca_cuenta_solo_lo_de_antes(self):
        v = self.r["vacas"]["1"]
        self.assertEqual((v["ordenos"], v["bimodal"]["de"], v["kg"]), (28, 28, 12.0))      # dos ordeños por día

    def test_los_ordenos_de_la_vaca_uno_por_uno(self):
        v = self.r["vacas"]["1"]
        self.assertEqual((len(v["serie"]), sum(x["antes"] for x in v["serie"]), v["serie"][-1]["hora"][:10]), (30, 28, "2026-03-20"))      # con los dos del día
        self.assertEqual(v["serie"], sorted(v["serie"], key=lambda x: x["hora"]))
        for k in ("bimodal", "deslizamientos", "patadas"):
            self.assertEqual(sum(x[k] for x in v["serie"] if x["antes"]), v[k]["veces"], k)
        self.assertEqual((v["flujos"][0], v["flujos"][3], v["serie"][0]["kg"]), (.8, 3.0, 12.0))

    def test_sin_despues_y_sin_ordenos(self):
        r = analizar([f for f in self.filas if f[COLS.index("dia")] <= 14], rangos={**RANGOS, "despues": None})
        self.assertIsNone(r["despues"])
        self.assertTrue(all(m["despues"] is None for m in r["sala"]) and all(u["despues"] is None for u in r["unidades"]))
        vacio = analizar([])
        self.assertEqual((vacio["sala"], len(vacio["avisos"])), ([], 1))

    def test_una_sala_mal_cargada_avisa_y_deja_lo_demas(self):
        r = cc.analizar(COLS, self.filas, DIA, RANGOS, (2, 4), {}, [], 0)
        self.assertEqual(r["unidades"], [])
        self.assertTrue(r["avisos"] and r["sala"])


class DelPro(unittest.TestCase):
    def test_las_consultas_son_de_solo_lectura(self):
        for sql in (cc.sql_ese_dia({1, 2}, DIA), cc.sql_celulas({1, 2}, DIA), cc.sql_mastitis({1, 2}, DIA),
                    dia_tambo.traducir(convencional.sql_unidades("2026-03-06", "2026-04-03", con_hora=True), 0)):
            db.validate_sql(sql)
        self.assertNotIn("AS hora", convencional.sql_unidades("2026-03-06", "2026-04-03"))

    def traer(self, falla=""):
        inicio = dt.datetime(2026, 3, 20, 5, 30, 10)
        filas = sala(DIA) + [ordeno(DIA, inicio.replace(microsecond=5000), 3, 1005)]
        pedidos, errores = [], []

        def run_query(sql, tambo=None, max_rows=0):
            pedidos.append(sql)
            if "b.Number AS rp" in sql:
                return {"columns": COLS, "rows": filas, "truncated": False}
            if falla and falla in sql:
                raise RuntimeError("no")
            filas_ = {"AS rodeo": [[1005, "Rodeo 1", 2, 80]], "AS scc": [[1005, "2026-01-02", 90], [1005, "2026-02-02", 150]]}
            k = next((k for k in filas_ if k in sql), None)
            return {"columns": {"AS rodeo": ["animal", "rodeo", "lactancia", "del"], "AS scc": ["animal", "fecha", "scc"], None: ["animal", "fecha"]}[k],
                    "rows": filas_.get(k, []), "truncated": False}
        chequeo = {"dia": DIA.isoformat(), "mediciones": [{"n": 1, "rp": "5", "usa": True, "a": {}, "delpro": {"puesto": 3, "inicio": inicio.isoformat(), "unidad": 3}},
                                                          {"n": 2, "rp": "", "usa": True, "a": {}, "delpro": None}]}
        with mock.patch.object(db, "run_query", run_query):
            r = cc.traer("x", chequeo, dt.datetime(2026, 3, 20, 20), (2, 10), {}, 0, lambda que, e: errores.append(que))
        return r, pedidos, errores

    def test_la_vaca_sale_de_su_ordeno(self):
        r, _, errores = self.traer()
        v = r["vacas"]["1"]
        self.assertEqual((v["ese_dia"]["rodeo"], v["celulas"], v["mastitis"], errores), ("Rodeo 1", {"fecha": "2026-02-02", "scc": 150}, [], []))
        self.assertEqual(list(r["vacas"]), ["1"])
        self.assertNotIn("animal", v)

    def test_una_consulta_que_falla_no_tumba_lo_demas(self):
        r, _, errores = self.traer("AS scc")
        self.assertNotIn("celulas", r["vacas"]["1"])
        self.assertEqual((r["vacas"]["1"]["ese_dia"]["del"], errores), (80, ["chequeo:celulas"]))
        self.assertTrue(r["sala"])


if __name__ == "__main__":
    unittest.main()
