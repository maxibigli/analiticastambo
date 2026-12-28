"""Tasa de preñez de VACAS: quién es apta, con las reglas que dan lo mismo que DelPro (27/12/2026).

Corre el SQL REAL de `tasa_prenez.sql_embudo` contra una base SQLite en memoria. Un período de 22 días (01/06 al 22/06/2026) y espera voluntaria de 55 días: hay que haberla pasado antes del 12.º día
contando desde el final, o sea 67 días de parida el 22/06 (parto hasta el 16/04).

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_tasa_prenez_vacas -v
"""
import re
import sqlite3
import unittest

import db
import tasa_prenez
from tests import test_tasa_prenez_novillas as base

VENTANA = [{"n": 1, "desde": "2026-06-01", "hasta": "2026-06-22"}]
PEV, DIAG = 55, 35
VIEJO = "2026-01-10 06:00:00"


def a_sqlite(sql: str) -> str:
    """Además de lo de las novillas, SQLite no tiene CROSS APPLY: el último parto de cada vaca sale de una tabla agrupada."""
    sql, n = re.subn(r"CROSS APPLY \(SELECT MAX\(pa\.fecha\) AS f FROM partos pa\s+WHERE pa\.animal = b\.OID AND pa\.fecha < DATEADD\(day, 1, v\.hasta\)\) up",
                     "JOIN (SELECT w.n, pa.animal, MAX(pa.fecha) AS f FROM partos pa JOIN ventanas w ON pa.fecha < DATEADD(day, 1, w.hasta)"
                     " GROUP BY w.n, pa.animal) up ON up.n = v.n AND up.animal = b.OID", sql)
    assert n == 1, "cambió la forma de buscar el último parto"
    return base.a_sqlite(sql)


class TestVacasAptas(unittest.TestCase):
    def setUp(self):
        self.con = base.base_de_prueba()
        self.addCleanup(self.con.close)
        for t in ("BasicAnimal", "AnimalDaily", "AnimalReproductionInfo", "AbstractAnimalEvent", "EventCalving", "EventHeat", "EventInsemination",
                  "EventPregCheck", "EventAbortion", "ventanas"):
            self.con.execute(f"DELETE FROM {t}")
        self.con.execute("INSERT INTO ventanas VALUES (1, '2026-06-01', '2026-06-22')")
        self.oid = 0

    def vaca(self, animal, parto=VIEJO, salida=None):
        self.con.execute("INSERT INTO BasicAnimal VALUES (?, ?, 10, '2021-01-01', ?, NULL)", (animal, animal, salida))
        self.evento("EventCalving", animal, parto)

    def evento(self, tabla, animal, fecha):
        self.oid += 1
        self.con.execute("INSERT INTO AbstractAnimalEvent VALUES (?, ?, ?, NULL)", (self.oid, animal, fecha))
        if tabla != "EventPregCheck":
            self.con.execute(f"INSERT INTO {tabla} VALUES (?)", (self.oid,))
        return self.oid

    def chequeo(self, animal, fecha, resultado, servicio):
        oid = self.evento("EventPregCheck", animal, fecha)
        self.con.execute("INSERT INTO EventPregCheck VALUES (?, ?, ?)", (oid, resultado, servicio))

    def embudo(self):
        sql = tasa_prenez.sql_embudo(VENTANA, tasa_prenez.TIPO_VACA, PEV, 447, [base.TAMBO], DIAG)
        db.validate_sql(sql)
        return a_sqlite(sql)

    def aptas(self):
        sql = self.embudo()
        return {a for _, a in self.con.execute(sql[:sql.index("SELECT v.n, COUNT(a.animal)")] + "SELECT n, animal FROM aptas")}

    def test_tiene_que_estar_disponible_mas_de_la_mitad_del_periodo(self):
        self.vaca(1, "2026-04-16 23:00:00")     # 67 días al final
        self.vaca(2, "2026-04-17 01:00:00")     # 66
        self.assertEqual(self.aptas(), {1})

    def test_la_que_aborto_vuelve_a_ser_apta(self):
        for animal in (1, 2, 3):
            self.vaca(animal)
            self.chequeo(animal, "2026-04-20 08:00:00", 1, self.evento("EventInsemination", animal, "2026-03-15 08:00:00"))
        self.evento("EventAbortion", 1, "2026-05-20 08:00:00")     # antes del período
        self.evento("EventAbortion", 3, "2026-06-10 08:00:00")     # durante: al empezar estaba preñada
        self.assertEqual(self.aptas(), {1})

    def test_descarte_y_baja(self):
        self.vaca(1)
        self.evento("EventCullDecision", 1, "2026-05-01 08:00:00")
        self.vaca(2)
        self.evento("EventCullDecision", 2, "2026-07-01 08:00:00")   # después del período
        self.vaca(3)
        self.evento("EventCullDecision", 3, "2025-12-01 08:00:00")   # de la lactancia anterior
        self.vaca(4, salida="2026-06-15")
        self.vaca(5, salida="2026-08-01")
        self.con.executemany("INSERT INTO AnimalDaily VALUES (?, ?, '2026-05-30', 10, NULL)", [(1, 4), (2, 5)])
        self.assertEqual(self.aptas(), {2, 3, 5})

    def test_el_servicio_que_espera_chequeo(self):
        for animal in range(1, 8):
            self.vaca(animal)
        servicio = "2026-05-01 08:00:00"                           # 31 días antes de empezar
        for animal in range(1, 7):
            self.evento("EventInsemination", animal, servicio)
        self.evento("EventInsemination", 7, "2026-05-07 08:00:00")   # 25 días: todavía disponible más de la mitad
        self.evento("EventHeat", 2, "2026-05-22 08:00:00")           # repitió celo
        self.chequeo(3, "2026-05-30 08:00:00", 0, None)              # vacía
        self.evento("EventInsemination", 4, "2026-06-05 08:00:00")   # se volvió a inseminar en el período
        self.evento("EventAbortion", 5, "2026-05-25 08:00:00")
        self.evento("EventHeat", 6, servicio)                        # el celo que motivó el servicio no cuenta como repetición
        self.assertEqual(self.aptas(), {2, 3, 4, 5, 7})

    def test_el_embudo_completo(self):
        self.vaca(1)
        self.vaca(2)
        self.vaca(3, "2026-05-30 06:00:00")                          # recién parida: ni ella ni lo suyo cuentan
        for animal in (1, 3):
            self.evento("EventHeat", animal, "2026-06-10 07:00:00")
            self.chequeo(animal, "2026-07-20 08:00:00", 1, self.evento("EventInsemination", animal, "2026-06-10 08:00:00"))
            self.chequeo(animal, "2026-08-20 08:00:00", 1, self.oid - 1)   # reconfirmada: una sola preñez
            self.evento("EventAbortion", animal, "2026-09-01 08:00:00")
        self.assertEqual([tuple(f) for f in self.con.execute(self.embudo())], [(1, 2, 1, 1, 1, 1)])


if __name__ == "__main__":
    unittest.main()
