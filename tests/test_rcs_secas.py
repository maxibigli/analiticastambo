"""Células somáticas de las vacas secas (aparte de los rodeos de ordeñe) y vacas con leche contadas como DelPro (28/12/2026).

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_rcs_secas -v
"""
import json
import re
import sqlite3
import unittest

import db
import produccion
import salud
from tests.test_salud_produccion_fechas import NODE
from tests.test_salud_resumen import _funcion, _node

GRUPOS = "SELECT 1 AS grupo"


def fila(rp, ultimo, anterior=None):
    return {"rp": rp, "grupo": "Secas", "lactancia": 2, "scc_ultimo": ultimo, "scc_anterior": anterior, "fecha_ultimo": "2026-11-11"}


class LaConsulta(unittest.TestCase):
    def test_solo_las_secas_del_rebano_que_no_estan_en_un_rodeo_de_ordene(self):
        sql = salud.sql_rcs_secas(GRUPOS, [1])
        db.validate_sql(sql)
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.executescript("""
            CREATE TABLE ult (Animal, scc_ultimo, scc_anterior, fecha_ultimo);
            CREATE TABLE BasicAnimal (OID, Number, [Group], ExitDate, GCRecord);
            CREATE TABLE AbstractGroup (OID, Name, GCRecord);
            CREATE TABLE AnimalGroup (OID, Herd);
            CREATE TABLE AnimalReproductionInfo (Animal, LactationNumber, IsDryingOff, GCRecord);
            INSERT INTO AbstractGroup VALUES (1, 'Rodeo 1', NULL), (2, 'Secas', NULL), (3, 'Secas de otro', NULL);
            INSERT INTO AnimalGroup VALUES (1, 1), (2, 1), (3, 7);""")
        for oid, grupo, seca, salida in ((11, 2, 1, None), (12, 1, 1, None), (13, 2, 0, None), (14, 3, 1, None), (15, 2, 1, "2026-12-01")):
            con.execute("INSERT INTO BasicAnimal VALUES (?, ?, ?, ?, NULL)", (oid, oid, grupo, salida))
            con.execute("INSERT INTO AnimalReproductionInfo VALUES (?, 2, ?, NULL)", (oid, seca))
            con.execute("INSERT INTO ult VALUES (?, 500, 100, '2026-11-11')", (oid,))
        cuerpo = sql[sql.index("SELECT b.Number AS rp"):sql.index("OPTION")]
        cuerpo = re.sub(r"CONVERT\(varchar\(10\), ([\w.]+), 120\)", r"\1", cuerpo)
        self.assertEqual([r[0] for r in con.execute(cuerpo)], [11])

    def test_el_resumen(self):
        r = salud.resumen_secas([fila(1, 3000, 400), fila(2, 301), fila(3, 300, 900)])
        self.assertEqual((r["vacas"], r["scc_promedio"]), (3, 1200333))
        self.assertEqual([(v["rp"], v["scc_ultimo"], v["cronica"]) for v in r["altas"]], [(1, 3000000, True), (2, 301000, False)])
        self.assertEqual(salud.resumen_secas([]), {"vacas": 0, "altas": [], "umbral": 300000, "scc_promedio": None})


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaPantalla(unittest.TestCase):
    def pintar(self, filas):
        return _node(_funcion("function escHtml(s) {") + _funcion("function pintarSaludRcsSecas(d) {")
                     + "const salida = {}; const document = { getElementById: () => salida }; const fmt = String, milesRCS = String, enlaceRP = () => null;\n"
                     + f"pintarSaludRcsSecas({json.dumps(salud.resumen_secas(filas))}); process.stdout.write(salida.innerHTML);")

    def test_dice_cuantas_son_y_de_cuando_es_el_control(self):
        html = self.pintar([{**fila(416, 327), "grupo": "<b>x"}, fila(2, 50)])
        self.assertIn("<b>1</b> de 2 vacas secas", html)
        self.assertIn("11/11/2026", html)
        self.assertIn("&lt;b&gt;x", html)

    def test_sin_altas_no_hay_tabla_y_sin_controles_lo_dice(self):
        self.assertNotIn("<table", self.pintar([fila(2, 50)]))
        self.assertIn("Ninguna vaca seca tiene control", self.pintar([]))


class VacasConLeche(unittest.TestCase):
    def test_la_ordenada_con_el_total_en_cero_cuenta(self):
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.executescript("""
            CREATE TABLE AnimalDaily (OID, [Date], GCRecord, TotalYield);
            CREATE TABLE SessionMilkYield (AnimalDaily, TotalYield);
            INSERT INTO AnimalDaily VALUES (1, '2026-12-26', NULL, 30), (2, '2026-12-26', NULL, 0), (3, '2026-12-26', NULL, 0), (4, '2026-12-26', NULL, NULL);
            INSERT INTO SessionMilkYield VALUES (1, 30), (2, 4.5), (2, 5.8), (3, 0);""")
        filtro = produccion._filtro("2026-12-26", "2026-12-26")
        self.assertEqual([r[0] for r in con.execute(f"SELECT d.OID FROM AnimalDaily d WHERE {filtro}")], [1, 2])


if __name__ == "__main__":
    unittest.main()
