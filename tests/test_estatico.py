"""El chequeo estático: cada prueba contra su límite, los pulsadores, lo que se rechaza, el guardado y su entrada en el diagnóstico."""
import datetime as dt
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
import chequeo_causas as ca
import chequeo_maquina as cm
import estatico as es


def datos(medidas=None, pulsadores=(), **k):
    return {"dia": "2026-03-10", "nominal": 46, "unidades": 30, "corta_solo": False, "ppm": 60, "relacion": 60, "medidas": medidas or {}, "pulsadores": list(pulsadores), **k}


def estado(clave, valor, otras=None, **k):
    r = es.calcular(es.validar(datos({**(otras or {}), clave: valor}, **k)))
    return next(p["estado"] for p in r["pruebas"] if p["clave"] == clave)


class Cuentas(unittest.TestCase):
    def test_cada_limite_justo_en_el_borde(self):
        # (clave, último valor que cumple, primero que no, otras medidas que hacen falta)
        for k, bien, mal, otras in (("vtrab", 48, 48.1, {}), ("vtrab", 44, 43.9, {}), ("gauge", 47, 47.2, {"vtrab": 46}), ("sens", 1, 1.1, {}), ("fall", 1.9, 2, {}), ("shoot", 1.9, 2, {}),
                                    ("rese", 900, 899, {}), ("rleak", 50, 51, {"resm": 1000}), ("rleak", 35, 36, {"resm": 100}), ("vleak", 100, 101, {"pump": 2000}), ("mleak", 70, 71, {}),
                                    ("drs", 1, 1.1, {}), ("drp", 3, 3.1, {}), ("dpl", 2, 2.1, {}), ("air", 4, 3.9, {}), ("air", 12, 12.1, {}), ("cleak", 2, 2.1, {})):
            with self.subTest(k=k, bien=bien):
                self.assertEqual((estado(k, bien, otras), estado(k, mal, otras)), ("ok", "mal"))

    def test_el_vumetro_dice_lo_mismo_que_la_prueba(self):
        d = {"nominal": 46, "vtrab": 46, "minima": 900, "resm": 1000, "pump": 2000, "unidades": 30}
        for k, _, _, _, cumple, *_ in es.PRUEBAS:
            if k not in es._RANGOS:
                self.assertIsNone(cumple(5, d), k)
                continue
            for borde, afuera in zip(es._RANGOS[k](d), (-.01, .01)):
                if borde is not None:
                    self.assertEqual((cumple(borde - afuera, d), cumple(borde + afuera, d)), (True, False), k)
        for k, _, _, _, juzgar, *_ in es.LAVADO:
            b = es._BANDAS_LAVADO.get(k)
            self.assertEqual(b is None, juzgar(50) is None, k)
            for borde, afuera, dentro, fuera in zip(b or (), (-.01, -.01, .01, .01), ("at", "ok", "ok", "at"), ("mal", "at", "at", "mal")):
                if borde is not None:
                    self.assertEqual((juzgar(borde), juzgar(borde + afuera)), (dentro, fuera), k)
        r = es.calcular(es.validar(datos({"sens": 2, "pump": 2000, "gauge": 46})))
        self.assertEqual({p["clave"]: p["bandas"] for p in r["pruebas"] if p["bandas"]}, {"sens": (None, None, 1, 1)})
        self.assertEqual(r["hallazgos"][0]["clave"], "sens")

    def test_el_informe_para_el_cliente_nombra_todo_lo_que_puede_fallar(self):
        with open(os.path.join(RAIZ, "templates", "_chequeo.html"), encoding="utf-8") as f:
            temas = re.search(r"const TEMAS_E = \[(.*?)\]\];", f.read(), re.S)[1]
        claves = [k for grupo in re.findall(r"\[((?:'\w+'(?:, )?)+)\]?", temas) for k in re.findall(r"'(\w+)'", grupo)]
        self.assertEqual(sorted(claves), sorted([*es._RANGOS, *es._BANDAS_LAVADO, "pulsadores", "agua", "caida", "medidores"]))

    def test_sin_el_dato_del_que_depende_no_juzga(self):
        for k, extra in (("vtrab", {"nominal": None}), ("rese", {"unidades": None}), ("mleak", {"unidades": None}), ("gauge", {}), ("rleak", {}), ("vleak", {}), ("resm", {}), ("pump", {})):
            self.assertIsNone(estado(k, 40, **extra), k)

    def test_reserva_y_perdida_de_regulacion(self):
        self.assertEqual([es.reserva_minima(u, c) for u, c in ((8, False), (30, False), (30, True), (None, False))], [640, 900, 700, None])
        r = es.calcular(es.validar(datos({"resm": 1000, "rese": 890})))
        x = next(p for p in r["pruebas"] if p["clave"] == "loss")
        self.assertEqual((x["valor"], x["limite"], x["estado"]), (110, "hasta 100 L/min", "mal"))

    def test_el_limite_en_palabras_cuando_falta_un_dato(self):
        lim = {p["clave"]: p["limite"] for p in es.calcular(es.validar(datos(nominal=None, unidades=None)))["pruebas"]}
        self.assertEqual([lim[k] for k in ("vtrab", "rese", "vleak", "sens", "resm")], ["nominal ± 2", "según unidades", "5 % de la bomba", "hasta 1 kPa", ""])
        for p in es.PRUEBAS:          # toda regla en palabras está en la lista, o saldría con la unidad pegada
            if callable(p[3]):
                self.assertIn(p[3]({"nominal": None, "minima": None}), es._EN_PALABRAS, p[0])

    def test_pulsadores(self):
        p = {"f": 60, "ra": 60, "rb": 60, "b": 40, "d": 200}
        r = es.calcular(es.validar(datos(pulsadores=[{"n": 1, **p}, {"n": 2, **p, "f": 56}, {"n": 3, **p, "ra": 64, "rb": 57}, {"n": 4, **p, "b": 29}, {"n": 5, **p, "d": 149}, {"n": 6}])))
        self.assertEqual({x["n"]: x["mal"] for x in r["pulsadores"]}, {1: [], 2: ["f"], 3: ["ra", "rb"], 4: ["b"], 5: ["d"]})
        self.assertIn("4 de 5: 2, 3, 4, 5", r["hallazgos"][0]["texto"])

    def test_lo_que_se_rechaza(self):
        for c in (None, datos({"sens": "x"}), datos({"sens": -1}), datos({"sens": True}), datos({"sens": float("nan")}), datos({"vtrab": 4600}), datos(unidades=2.5), datos(unidades=0),
                  datos(pulsadores=[{"n": 1, "f": 60}, {"n": 1, "f": 60}]), datos(pulsadores=[{"n": "1"}]), datos(medidas=[1])):
            with self.subTest(c=str(c)[:60]), self.assertRaises(cm.ChequeoError):
                es.validar(c)


class ConAgua(unittest.TestCase):
    def calc(self, **k):
        return es.calcular(es.validar(datos(**k)))

    def test_vacio_con_agua_y_caida_contra_las_demas(self):
        r = self.calc(agua=[{"n": 1, "line": 46, "claw": 38}, {"n": 2, "line": 46, "claw": 37}, {"n": 3, "line": 46, "claw": 34.4}, {"n": 4, "line": 46, "claw": 30}, {"n": 5, "claw": 42.5}, {"n": 6, "flow": 4}])
        self.assertEqual([(x["n"], x["caida"], x["estado"], x["de_mas"]) for x in r["agua"]],
                         [(1, 8, "ok", False), (2, 9, "ok", False), (3, 11.6, "ok", False), (4, 16, "mal", True), (5, None, "at", False), (6, None, None, False)])
        self.assertEqual([h["titulo"] for h in r["hallazgos"]], ["Vacío en el colector con agua", "Unidades con más caída que el resto"])

    def test_medidores(self):
        m = [{"n": 1, "real": 10, "read": 10.3}, {"n": 2, "real": 10, "read": 9.6}, {"n": 3, "real": 0, "read": 5}, {"n": 4, "read": 5}]
        r = self.calc(medidores=m, tolerancia=3)
        self.assertEqual([(x["error"], x["estado"]) for x in r["medidores"]], [(3, "ok"), (-4, "mal"), (None, None), (None, None)])
        self.assertIn("2 (-4 %)", r["hallazgos"][0]["texto"])
        self.assertEqual({x["estado"] for x in self.calc(medidores=m)["medidores"]}, {None})      # sin la del fabricante no se juzga

    def test_lavado(self):
        for k, casos in (("tini", {71: "ok", 77: "ok", 70.9: "at", 85: "at", 64.9: "mal", 85.1: "mal"}), ("tfin", {49: "ok", 48.9: "at", 43: "at", 42.9: "mal"}), ("alk", {12: None}), ("hard", {300: None})):
            for v, e in casos.items():
                self.assertEqual(next(x for x in self.calc(lavado={k: v})["lavado"] if x["clave"] == k)["estado"], e, (k, v))

    def test_lo_que_se_rechaza_y_lo_viejo_se_lee(self):
        for k in ({"agua": [{"n": 1}, {"n": 1}]}, {"agua": {}, "medidores": "x"}, {"medidores": [{"n": 1, "real": -1}]}, {"tolerancia": 90}, {"lavado": {"alk": 15}}, {"lavado": [1]}):
            with self.subTest(k=k), self.assertRaises(cm.ChequeoError):
                es.validar(datos(**k))
        viejo = es.validar(datos({"sens": 1}))
        for k in ("agua", "medidores", "tolerancia", "lavado"):
            del viejo[k]
        r = es.calcular(viejo)
        self.assertEqual((r["estado"], r["agua"], r["medidores"], {x["valor"] for x in r["lavado"]}), ("ok", [], [], {None}))


class Guardado(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(cm, "RUTA_DB", os.path.join(tmp.name, "c.db"))
        p.start()
        self.addCleanup(p.stop)

    def test_guardar_corregir_y_anular(self):
        a = es.guardar("x", datos({"sens": 2}), "ana")
        es.guardar("x", datos({"sens": .5}, nota="ok"), "ana", a)
        x = es.listar("x")[0]
        self.assertEqual((x["estado"], x["nota"], len(es.listar("x")), es.listar("otro")), ("ok", "ok", 1, []))
        for hacer in (lambda: es.guardar("otro", datos({"sens": 1}), "", a), lambda: es.anular("otro", a)):
            self.assertRaises(LookupError, hacer)
        self.assertEqual(cm.dias("x"), [{"dia": "2026-03-10", "que": "Estático"}])
        es.anular("x", a)
        self.assertEqual((cm.dias("x"), es.cercano("x", "2026-03-10")), ([], None))
        for c in (datos(), datos({"sens": 1}, dia="2999-01-01"), datos({"sens": 1}, dia="hoy")):
            self.assertRaises(cm.ChequeoError, es.guardar, "x", c, "")

    def test_la_evolucion(self):
        for d, n, f in (("2026-05-10", 2, 50), ("2026-03-10", .5, 60)):
            a = es.guardar("x", datos({"sens": n}, [{"n": 1, "f": 60}, {"n": 4, "f": f}], dia=d, ppm=60, lavado={"tini": 72, "hard": 200}), "ana")
        es.anular("x", es.guardar("x", datos({"sens": 9}, dia="2026-04-01"), "ana"))
        x, y = es.evolucion("x")
        self.assertEqual((x["id"], x["dia"], y["dia"], x["estado"], y["estado"]), (a, "2026-03-10", "2026-05-10", "ok", "mal"))
        self.assertEqual((x["fallas"], y["fallas"], y["unidades"], y["medidas_en"]), ({}, {"4": ["pulsador"]}, {"pulsadores": {"medidas": 2, "fallan": 1}}, [1, 4]))
        self.assertEqual((y["estados"], y["juzgadas"]), ({"ok": 2, "at": 0, "mal": 2}, 4))
        self.assertEqual([(c["clave"], c["parte"], c["estado"]) for c in y["controles"]], [("sens", "pruebas", "mal"), ("tini", "lavado", "ok"), ("hard", "lavado", None)])
        self.assertEqual(es.evolucion("otro"), [])

    def test_el_mas_cercano(self):
        for d in ("2026-01-10", "2026-03-01", "2026-03-25", "2025-06-01"):
            es.guardar("x", datos({"sens": 1}, dia=d), "")
        self.assertEqual([(es.cercano("x", d) or {}).get("dia") for d in ("2026-03-05", "2026-03-20", "2026-02-05", "2027-03-05")], ["2026-03-01", "2026-03-25", "2026-03-01", None])


class EnElDiagnostico(unittest.TestCase):
    def est(self, **k):
        d = es.validar(datos(**k))
        return {"dia": "2026-03-10", "datos": d, **es.calcular(d)}

    def analisis(self):
        return {"unidades": [{"unidad": 9, "puestos": [9, 39], "ordenos": 900, "perdidas": [{"nombre": "Deslizamientos", "factor": "deslizamientos", "puntos": 20, "obs": 40.0, "esp": 12.0,
                                                                                        "pct": True, "unidad": "%", "donde": "ambos"}]}], "turnos": [], "sectores": [],
                "diagnostico": {"problemas": [], "representan": [], "unidades": {"9": {"parece": "resbala", "desde": None, "siguiente": None}},
                                "trabajos": [{"tipo": "unidad", "cual": 9, "problemas": ["deslizamientos"], "valor": None, "resto": None, "casos": 126, "seguro": 2}]}}

    def test_un_pulsador_malo_va_a_su_unidad_y_lo_demas_a_la_sala(self):
        mal = {"f": 60, "ra": 60, "rb": 60, "b": 20, "d": 200}
        t = ca.armar(self.analisis(), self.est(medidas={"rese": 300}, pulsadores=[{"n": 9, **mal}, {"n": 4, **mal}]))["trabajos"]
        self.assertEqual([x["titulo"] for x in t], ["El equipo, para toda la sala", "Unidad 9, puestos 9 y 39", "Unidad 4"])
        self.assertIn("la fase b", t[1]["porque"][-1])
        self.assertEqual((t[1]["revisar"][0]["causa"], t[1]["seguro"]), ("Pulsador fuera de límites", 3))
        self.assertIn("al menos 900", t[0]["porque"][0])

    def test_el_medidor_y_el_agua_van_a_su_unidad_y_el_lavado_a_la_sala(self):
        t = ca.armar(self.analisis(), self.est(medidores=[{"n": 9, "real": 10, "read": 9}, {"n": 4, "real": 10, "read": 11}], tolerancia=3, agua=[{"n": 9, "line": 46, "claw": 30}], lavado={"tfin": 45}))["trabajos"]
        self.assertEqual([(x["titulo"], x["seguro"]) for x in t], [("Unidad 9, puestos 9 y 39", 3), ("El equipo, para toda la sala", 2), ("Unidad 4", 2)])
        self.assertEqual([b["contra"] for b in t[0]["barras"]], ["Se esperaba", "Pesado"])
        self.assertIn("10 % de menos", " ".join(t[0]["porque"]))
        self.assertIn("quedó en 30 kPa y perdió 16 kPa", " ".join(t[0]["porque"]))
        self.assertEqual(t[0]["seguro_texto"], "Lo ven DelPro y el estático")

    def test_un_estatico_bueno_no_cambia_nada(self):
        self.assertEqual(ca.armar(self.analisis(), self.est(medidas={"rese": 1200})), ca.armar(self.analisis()))


if __name__ == "__main__":
    unittest.main()
