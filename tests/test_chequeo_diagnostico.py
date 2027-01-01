"""El diagnóstico del chequeo con fallas puestas a propósito: tiene que encontrar cada una donde está y no acusar a nadie en una sala sana."""
import datetime as dt
import os
import random
import sys
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
import chequeo_causas as ca
import chequeo_cruce as cc
import chequeo_diagnostico as cd
import unidades

DIA = dt.date(2026, 3, 20)
COLS = list(unidades.COLUMNAS) + ["hora", "numero", "rp"]
LADO = 15           # 2 × 15 puestos, 15 unidades


def sala(mal=None, semilla=1, hasta=DIA + dt.timedelta(days=14)):
    """300 vacas, 3 turnos por día. `mal(unidad, turno, animal, dia)` → cambios de ese ordeño; las claves `p_*` son probabilidades."""
    g, filas, dia, ini = random.Random(semilla), [], DIA - dt.timedelta(days=14), DIA - dt.timedelta(days=14)
    while dia <= hasta:
        for t, h in enumerate((1, 9, 17), 1):
            for i, a in enumerate(g.sample(range(1000, 1300), 300)):
                p = i % (2 * LADO) + 1
                u = (p - 1) % LADO + 1
                x = {"p_bim": .2, "p_des": .08, "p_pat": .02, "p_rec": .02, "leche": 1.0, "flujo": 1.0, "dur": 1.0, "retiro": .4, "bajo": 10.0, "cond": 100}
                x.update(mal(u, t, a, dia) if mal else {})
                f = {**dict.fromkeys(COLS, 0), "error_medidor": None, "dia": (dia - ini).days, "puesto": p, "lado": 1 if p <= LADO else 2, "animal": a, "rp": a, "numero": t,
                     "kg": g.gauss(12, 1) * x["leche"], "esperado": 12.0, "conductividad": g.gauss(x["cond"], 3), "cond_valida": 1, "flujo_medio": g.gauss(2.5, .25) * x["flujo"],
                     "flujo_pico": g.gauss(4.2, .4) * x["flujo"], "flujo_0_15": .8, "flujo_15_30": .4 if g.random() < x["p_bim"] else 1.5, "flujo_30_60": 2, "flujo_60_120": 3,
                     "flujo_retiro": max(0, g.gauss(x["retiro"], .08)), "bajo_arranque": max(0, g.gauss(x["bajo"], 2)), "duracion_s": g.gauss(300, 25) * x["dur"],
                     "deslizamientos": int(g.random() < x["p_des"]), "patadas": int(g.random() < x["p_pat"]), "recolocaciones": int(g.random() < x["p_rec"]),
                     "hora": (dt.datetime(dia.year, dia.month, dia.day, h) + dt.timedelta(seconds=40 * i)).isoformat()}
                filas.append([f[c] for c in COLS])
        dia += dt.timedelta(days=1)
    return filas


BIEN = {"vacio": 36.0, "final": 39.0, "bimodal": 0, "sobreordeno": 10, "caidas": 0, "colocaciones": 1, "linea_cae": .5, "estimulo": 90}


def medidas(filas, cuales, **a):
    """Mediciones del VPR sobre ordeños del día del chequeo que cumplen `cuales(fila)`."""
    i = {c: k for k, c in enumerate(COLS)}
    suyas = [f for f in filas if f[i["dia"]] == 14 and cuales({c: f[k] for c, k in i.items()})][:8]
    return [{"n": n, "usa": True, "a": {**BIEN, **a}, "unidad": (f[i["puesto"]] - 1) % LADO + 1, "puesto": f[i["puesto"]], "inicio": f[i["hora"]]}
            for n, f in enumerate(suyas, 1)]


def correr(filas, mediciones=(), trabajo=None, sectores=3):
    hasta = dt.datetime(2026, 5, 1)
    return cc.analizar(COLS, filas, DIA, cc.periodos(DIA, hasta), (2, LADO), {}, [], sectores, mediciones, trabajo, DIA + dt.timedelta(days=14))


def de(r, clave):
    return next((p for p in r["diagnostico"]["problemas"] if p["clave"] == clave), None)


class Donde(unittest.TestCase):
    def lugares(self, r, clave):
        return [(x["tipo"], x["cual"]) for x in de(r, clave)["lugares"]] if de(r, clave) else []

    def test_una_sala_sana_no_acusa_a_nadie(self):
        for s in range(1, 6):
            r = correr(sala(semilla=s))
            self.assertEqual((r["diagnostico"]["problemas"], r["diagnostico"]["trabajos"]), ([], []), s)

    def test_una_unidad(self):
        r = correr(sala(lambda u, t, a, d: {"p_des": .4} if u == 9 else {}))
        self.assertEqual(self.lugares(r, "deslizamientos"), [("unidad", 9)])
        t = r["diagnostico"]["trabajos"][0]
        self.assertEqual((t["tipo"], t["cual"], t["problemas"], len(r["diagnostico"]["trabajos"])), ("unidad", 9, ["deslizamientos"], 1))

    def test_un_turno(self):
        r = correr(sala(lambda u, t, a, d: {"p_bim": .5} if t == 1 else {}))
        self.assertEqual(self.lugares(r, "bimodal"), [("turno", 1)])
        x = de(r, "bimodal")["lugares"][0]           # el valor es el que de verdad tiene, no uno inflado por la vara
        self.assertAlmostEqual(x["valor"], 50, delta=3)
        self.assertAlmostEqual(x["resto"], 20, delta=3)

    def test_un_sector_y_no_cinco_unidades(self):
        r = correr(sala(lambda u, t, a, d: {"p_des": .25} if u > 10 else {}))
        self.assertEqual(self.lugares(r, "deslizamientos"), [("sector", 3)])

    def test_las_vacas_y_no_el_turno_donde_pasan(self):
        # Las difíciles se ordeñan más en el turno 1: el turno solo no tiene la culpa.
        filas = sala(lambda u, t, a, d: {"p_bim": .9} if a < 1060 else {"p_bim": .1})
        k, h, b = COLS.index("animal"), COLS.index("numero"), COLS.index("dia")
        filas = [f for f in filas if not (f[k] < 1060 and f[h] != 1 and f[b] % 3)]
        r = correr(filas, medidas(filas, lambda f: f["animal"] < 1060 and f["flujo_15_30"] < .8, bimodal=45))
        p = de(r, "bimodal")
        self.assertEqual(p["lugares"], [])
        self.assertGreater(p["vacas"]["parte"], 18)      # por azar sería 10
        self.assertEqual(r["diagnostico"]["trabajos"][0]["tipo"], "vacas")

    def test_general(self):
        filas = sala(lambda u, t, a, d: {"p_bim": .6})
        r = correr(filas, medidas(filas, lambda f: f["flujo_15_30"] < .8, bimodal=40))
        p, t = de(r, "bimodal"), r["diagnostico"]["trabajos"][0]
        self.assertEqual((p["lugares"], p["vacas"], p["lo_ve"]["que"], t["tipo"], t["seguro"]), ([], None, "confirma", "sala", 3))


class LoVe(unittest.TestCase):
    def test_lo_que_delpro_no_ve_y_lo_que_no_alcanza(self):
        filas = sala()
        self.assertEqual(de(correr(filas, medidas(filas, lambda f: f["flujo_15_30"] > .8, bimodal=40)), "bimodal")["lo_ve"]["que"], "no_se_ve")
        self.assertEqual(de(correr(filas, medidas(filas, lambda f: True, bimodal=40)[:2]), "bimodal")["lo_ve"]["que"], "no_alcanza")

    def test_el_vacio_solo_lo_mide_el_vpr(self):
        filas = sala()
        p = de(correr(filas, medidas(filas, lambda f: f["puesto"] == 4, vacio=29.0)), "vacio_bajo")
        self.assertEqual((p["lo_ve"]["que"], p["unidades_vpr"], p["general"]), ("sin_medida", [4], None))

    def test_una_medicion_excluida_no_cuenta(self):
        filas = sala()
        m = medidas(filas, lambda f: True, vacio=29.0)
        self.assertIsNone(de(correr(filas, [{**x, "usa": False} for x in m]), "vacio_bajo"))

    def test_si_las_medidas_representan_al_rodeo(self):
        filas = sala()
        comunes, punteras = (correr(filas, medidas(filas, c))["diagnostico"]["representan"][0] for c in (lambda f: 11.5 < f["kg"] < 12.5, lambda f: f["kg"] > 13.5))
        self.assertTrue(comunes["parecidas"])
        self.assertFalse(punteras["parecidas"])
        self.assertGreater(punteras["percentil"], 85)


class Unidades(unittest.TestCase):
    def de_unidad(self, mal):
        return correr(sala(lambda u, t, a, d: mal(d) if u == 6 else {}))["diagnostico"]["unidades"].get("6", {})

    def test_desde_que_dia(self):
        d = dt.date(2026, 3, 13)
        self.assertEqual(self.de_unidad(lambda x: {"leche": .85} if x >= d else {})["desde"], "2026-03-13")
        self.assertIsNone(self.de_unidad(lambda x: {"leche": .85})["desde"])

    def test_la_unidad_o_el_medidor(self):
        for mal, parece in (({"leche": .85, "flujo": .85}, "mide_menos"), ({"leche": 1.15}, "mide_mas"), ({"flujo": .75, "dur": 1.25}, "ordena_lento"),
                            ({"leche": .85, "dur": .85, "retiro": .9}, "retira_antes"), ({"cond": 115}, "sensor"), ({"p_des": .4}, "resbala"), ({"leche": 0}, "sin_leche")):
            self.assertEqual(self.de_unidad(lambda d: mal).get("parece"), parece, mal)


class Siguiente(unittest.TestCase):
    def test_si_queda_leche_aparece_en_el_ordeno_siguiente(self):
        # La unidad 6 saca 15 % menos. En un caso esa leche aparece en el ordeño siguiente de la vaca; en el otro, no aparece nunca.
        k = {c: i for i, c in enumerate(COLS)}
        for queda, parece in ((False, "mide_menos"), (True, "deja_leche")):
            filas = sorted(sala(lambda u, t, a, d: {"leche": .85} if u == 6 else {}), key=lambda f: f[k["hora"]])
            venia = {}
            for f in filas:
                u = (f[k["puesto"]] - 1) % LADO + 1
                if queda and venia.get(f[k["animal"]]) == 6 and u != 6:
                    f[k["kg"]] *= 1.15
                venia[f[k["animal"]]] = u
            x = correr(filas)["diagnostico"]["unidades"]["6"]
            self.assertEqual(x["parece"], parece, x)


class Textos(unittest.TestCase):
    def test_toda_causa_dice_que_revisar_y_de_donde_sale(self):
        for p, lista in ca.CAUSAS.items():
            for causa, revisar, en, fuente in lista:
                self.assertIn(fuente, ca.FUENTES, causa)
                self.assertTrue(len(revisar) > 15 and en, causa)
        for nombre, url in ca.FUENTES.values():
            self.assertTrue(url.startswith("https://") or nombre.startswith("Criterio propio"), nombre)
        for p in cd.PROBLEMAS:
            self.assertIn(p[0], ca.CAUSAS)
        self.assertTrue(set(cd._DE_FACTOR.values()) <= set(ca.CAUSAS))

    def test_la_misma_falla_se_explica_distinto_segun_donde_esta(self):
        primera = lambda donde: ca.causas(["deslizamientos"], donde)[0]["causa"]      # noqa: E731
        self.assertEqual(primera(["unidad"]), "Pezoneras vencidas")
        self.assertEqual(primera(["puesto", "unidad"]), "Mala alineación o manguera que tira")
        self.assertEqual(primera(["vacas"]), "Pezonera que no corresponde al rodeo")

    def test_el_informe_de_una_unidad(self):
        filas = sala(lambda u, t, a, d: {"p_des": .4} if u == 9 else {})
        r = correr(filas, medidas(filas, lambda f: (f["puesto"] - 1) % LADO == 8 and f["deslizamientos"], caidas=3))
        t = ca.armar(r)["trabajos"][0]
        self.assertEqual((t["titulo"], t["seguro"]), ("Unidad 9, puestos 9 y 24", 3))
        texto = " ".join(t["porque"])
        for x in ("Deslizamientos: ", "En los dos puestos", "el VPR encontró"):
            self.assertIn(x, texto)
        self.assertEqual(ca.armar({"diagnostico": None}), None)


class Sirvio(unittest.TestCase):
    def test_contra_las_que_no_se_tocaron(self):
        d = DIA + dt.timedelta(days=1)
        filas = sala(lambda u, t, a, x: {"p_des": .4} if u == 9 and x < d or u == 3 else {})
        t = correr(filas, trabajo={"fecha": DIA.isoformat(), "unidades": [3, 9], "que": "pezoneras"})["trabajo"]
        self.assertEqual({u["unidad"]: u["que"] for u in t["unidades"]}, {3: "igual", 9: "mejoro"})
        self.assertEqual(t["despues"][0], "2026-03-21")

    def test_todavia_no_hay_dias(self):
        r = cd.sirvio({"fecha": "2026-03-20", "unidades": [1]}, lambda d, h: {}, dt.date(2026, 3, 22), 14)
        self.assertIsNone(r["despues"])


class InformeCorto(unittest.TestCase):
    def test_todo_problema_tiene_su_frase_simple(self):
        import re
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "_chequeo.html"), encoding="utf-8") as f:
            plano = set(re.findall(r"(\w+): '", re.search(r"const PLANO = \{(.*?)\};", f.read(), re.S)[1]))
        import chequeo_causas
        import chequeo_diagnostico
        self.assertLessEqual(set(chequeo_causas.CAUSAS) | set(chequeo_diagnostico.TITULOS) | set(chequeo_diagnostico._DE_FACTOR.values()) | {"pulsado", "agua", "medidor", "estatico"}, plano)


if __name__ == "__main__":
    unittest.main()
