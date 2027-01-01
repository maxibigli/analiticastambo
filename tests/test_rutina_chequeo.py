"""Las 23 preguntas del chequeo: el cuadro de impacto del informe del VPR, lo medido contra lo contestado, el guardado y la tabla DDA."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
import chequeo_causas
import chequeo_maquina as cm
import rutina_chequeo as ru


def detalle(**p):
    return {"resumen": {"promedios": {"estimulo": None, "sobreordeno": None, **p}}, "analisis": None,
            "mediciones": [{"usa": True, "a": {"estimulo": e, "sobreordeno": s}} for e, s in ((70, 10), (130, 40), (None, 20))]}


def si(*no, **k):
    return {"resp": {**{q: {"r": "si"} for q in ru.PREGUNTAS}, **{q: {"r": "no"} for q in no}}, **k}


class Preguntas(unittest.TestCase):
    def test_son_las_23_con_el_impacto_del_informe_del_vpr(self):
        self.assertEqual(len(ru.PREGUNTAS), 23)
        cruces = {k: "".join("X" if c in q[3] else "." for c in ru.AFECTA) for k, q in ru.PREGUNTAS.items()}
        self.assertEqual(cruces, {"1.1": ".X....", "1.2": "..XX..", "1.3": ".X.X.X", "1.4": ".X...X", "1.5": "XX.X.X", "1.6": ".X.X..", "1.7": "X..X..", "1.8": ".X.X..", "1.9": ".X.X..", "1.10": "..X...",
                                  "1.11": ".XX...", "1.12": "......", "1.13": "......", "2.1": ".X....", "2.2": "X.....", "2.3": "XXX...", "3.1": ".X.X.X", "3.2": ".X.X..", "3.3": "XXXX..", "3.4": "..XX..",
                                  "3.5": "XXXX..", "3.6": "XXXX..", "3.7": "......"})
        for claves in ru.EXPLICA.values():
            self.assertTrue(set(claves) <= set(ru.PREGUNTAS))

    def test_estado_y_cuentas(self):
        for no, e in (((), "ok"), (("1.1",), "at"), (("1.1", "1.2", "1.3", "1.4"), "at"), (("1.1", "1.2", "1.3", "1.4", "1.5"), "mal")):
            r = ru.armar(si(*no), detalle(), None)
            self.assertEqual((r["estado"], r["si"], r["no"], r["contestadas"]), (e, 23 - len(no), list(no), 23))
        r = ru.armar({"resp": {"1.1": {"r": "na"}}}, detalle(), None)
        self.assertEqual((r["estado"], r["contestadas"]), (None, 0))
        self.assertIsNone(ru.armar(None, detalle(), None)["estado"])

    def test_lo_medido_contra_lo_contestado(self):
        d = detalle(estimulo=100, sobreordeno=23)
        d["analisis"] = {"diagnostico": {"problemas": [{"clave": "deslizamientos", "general": 13.0}]}}
        est = {"pruebas": [{"clave": "air", "estado": "ok", "valor": 8}, {"clave": "sens", "estado": "mal", "valor": 2}], "pulsadores": []}
        r = ru.armar(si(), d, est)
        por = {q["clave"]: q for g in r["grupos"] for q in g["preguntas"]}
        self.assertEqual({k: (q["medido"]["dice"], q["choca"]) for k, q in por.items() if q["medido"]}, {"1.7": ("no", True), "1.9": ("no", True), "1.10": ("si", False), "3.2": ("si", False), "3.7": ("no", True)})
        self.assertIn("1 de 2 vacas entre 60 y 90", por["1.7"]["medido"]["texto"])
        self.assertIn("1 de 3 vacas con más de 30", por["1.10"]["medido"]["texto"])
        self.assertEqual(ru.medido(detalle(), None), {})

    def test_limpiar(self):
        x = ru.limpiar({"resp": {"1.1": {"r": "tal vez", "nota": " x "}, "9.9": {"r": "si"}, "1.2": "no", "1.3": {"r": "no", "nota": "a" * 999}}, "proximo": 5, "otra": 1})
        self.assertEqual((x["resp"]["1.1"], set(x["resp"]), len(x["resp"]["1.3"]["nota"]), x["proximo"], "otra" in x), ({"r": "", "nota": "x"}, {"1.1", "1.3"}, 300, "5", False))
        for malo in (None, [], "x", {"resp": [1]}):
            self.assertEqual(ru.limpiar(malo)["resp"], {})

    def test_un_no_se_suma_al_problema_que_explica(self):
        a = {"unidades": [], "turnos": [], "sectores": [], "diagnostico": {"representan": [], "unidades": {}, "trabajos": [], "problemas": [{"clave": "bimodal", "titulo": "B", "general": 38.0, "lugares": [], "vacas": None,
             "unidades_vpr": [], "lo_ve": {"midio": 5, "encontro": 4, "buscados": 4, "vistos": 4, "que": "confirma"}}]}}
        self.assertIn("que no a: despunte", chequeo_causas.armar(a, None, si("1.6", "3.1"))["problemas"][0]["textos"][-1])
        self.assertEqual(len(chequeo_causas.armar(a, None, si())["problemas"][0]["textos"]), 2)


class Guardado(unittest.TestCase):
    def test_una_base_de_antes_suma_la_columna_y_guarda(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.object(cm, "RUTA_DB", os.path.join(tmp, "c.db")):
            with cm._con() as con:
                con.execute("ALTER TABLE chequeo DROP COLUMN rutina")
                con.execute("INSERT INTO chequeo (tambo, sesion, huella, dia, archivo, xml, version, calculo, resumen, subido_en, subido_por) VALUES ('x','s','h','2026-01-02','a',x'00',1,x'00','{}','','')")
            cm.responder("x", 1, si("1.1", proximo="en marzo"))
            con = sqlite3.connect(cm.RUTA_DB)
            g = json.loads(con.execute("SELECT rutina FROM chequeo").fetchone()[0])
            con.close()
            self.assertEqual((g["resp"]["1.1"]["r"], g["proximo"]), ("no", "en marzo"))
            self.assertRaises(LookupError, cm.responder, "otro", 1, si())

    def test_promedio_y_desvio_de_las_que_cuentan(self):
        ms = [{"usa": u, "a": {"vacio": v, "duracion": 300, "pico": 240}, "delpro": x} for u, v, x in ((True, 34, {"kg": 10, "medio": 2, "pico": 5}), (True, 36, None), (False, 99, {"kg": 99, "medio": 9}))]
        t = cm._tabla(ms)
        self.assertEqual((t["pico"]["media"], t["vacio"], t["kg"], "final" in t), (5, {"media": 35, "desvio": 1.41, "n": 2}, {"media": 10, "desvio": None, "n": 1}, False))


if __name__ == "__main__":
    unittest.main()
