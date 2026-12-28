# -*- coding: utf-8 -*-
"""Los días en leche de la ficha cuentan hasta hoy, como en DelPro, y la última inseminación es la de la lactancia actual."""
import datetime as dt
import re
import sqlite3
import unittest

import ficha_animal
import historial_animal

HOY = "2026-12-28"


def dias(parto, seca=0, salida=None, registro=17):
    """Evalúa la expresión de verdad de la ficha."""
    con = sqlite3.connect(":memory:")
    con.create_function("DATEDIFF", 3, lambda _, a, b: None if a is None or b is None else
                        (dt.date.fromisoformat(b[:10]) - dt.date.fromisoformat(a[:10])).days)
    con.create_function("GETDATE", 0, lambda: HOY)
    con.create_function("DIA_TAMBO", 1, lambda x: x)
    con.execute("CREATE TABLE r (LastLactationChangeDate, IsDryingOff)")
    con.execute("CREATE TABLE b (ExitDate)")
    con.execute("INSERT INTO r VALUES (?, ?)", (parto, seca))
    con.execute("INSERT INTO b VALUES (?)", (salida,))
    sql = ficha_animal.sql_dias_en_leche("(SELECT %s)" % ("NULL" if registro is None else registro))
    return con.execute("SELECT " + sql.replace("(day,", "('day',") + " FROM r, b").fetchone()[0]


class TestDiasEnLeche(unittest.TestCase):
    def test_cuenta_hasta_hoy_y_no_hasta_el_ultimo_registro(self):
        self.assertEqual(dias("2026-12-10"), 18)

    def test_la_recien_parida_sin_ningun_registro_tambien_los_tiene(self):
        self.assertEqual(dias("2026-12-27", registro=None), 1)

    def test_la_seca_queda_en_su_ultimo_registro(self):
        self.assertEqual(dias("2025-11-11", seca=1, registro=380), 380)

    def test_la_que_salio_del_tambo_no_sigue_sumando(self):
        self.assertEqual(dias("2025-11-11", salida="2026-05-01", registro=170), 170)

    def test_la_novilla_no_tiene(self):
        self.assertIsNone(dias(None, registro=None))

    def test_las_dos_pantallas_usan_la_misma_regla(self):
        regla = re.compile(r"ELSE DATEDIFF\(day, r\.LastLactationChangeDate, DIA_TAMBO\(GETDATE\(\)\)\) END")
        for sql in (ficha_animal.sql_info_general(1), historial_animal.sql_quien_es(1)):
            self.assertRegex(sql, regla)


class TestUltimaInseminacion(unittest.TestCase):
    def test_es_de_la_lactancia_actual_y_la_novilla_conserva_la_suya(self):
        sql = ficha_animal.sql_info_general(1)
        insem = sql[sql.index("insem AS ("):sql.index("SELECT b.Number AS rp")]
        self.assertIn("ri.LastLactationChangeDate IS NULL OR a.DateAndTime >= ri.LastLactationChangeDate", insem)


if __name__ == "__main__":
    unittest.main()
