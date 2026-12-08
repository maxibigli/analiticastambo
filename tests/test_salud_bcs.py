"""Salud del rodeo › «Condición corporal»: el DEL de cada vaca y la curva objetivo (mar 08/12/2026).

El DEL salía del último día con leche VÁLIDA: una recién parida todavía no tiene ninguno, así que quedaba «sin DEL»
o con el de la lactancia anterior (en la copia de La Ponderosa, 9 sin evaluar y la 16471 con 458 en vez de 1). La
curva es la que DelPro tiene cargada (`BcsBreedGoals`): a los 300 días, 3,25.

La consulta se corre SIN reescribirla contra una base SQLite; solo se traduce lo propio de T-SQL (`a_sqlite`).
"""
import re
import sqlite3
import unittest

import salud


def a_sqlite(sql):
    sql = re.sub(r"OPTION\s*\([^)]*\)\s*$", "", sql.strip())
    sql = re.sub(r"CAST\((\w+(?:\.\w+)?) AS date\)", r"date(\1)", sql)
    return re.sub(r"CONVERT\(varchar\(10\), (\w+(?:\.\w+)?), 120\)", r"substr(\1, 1, 10)", sql)


ANIMALES = [(1, 16471), (2, 7484), (3, 100)]                        # (OID, número de vaca)
SCORES = [(1, 3.72), (2, 2.65), (3, 3.0)]
# (animal, fecha, DEL, lactancia, leche válida, borrada)
DIAS = [
    (1, "2026-09-20", 458, 4, 1, None),      # su último día con leche válida es de la lactancia anterior
    (1, "2026-11-19", 1, 5, 0, None),        # recién parida
    (2, "2026-11-20", 2, 2, 0, None),        # ningún día con leche válida
    (3, "2026-11-19", 120, 3, 1, None),
    (3, "2026-11-20", 999, 9, 0, 1),         # fila borrada: no vale
]


def filas_de_la_pantalla():
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE AbstractGroup (OID INTEGER PRIMARY KEY, Name TEXT, GCRecord INTEGER);
        CREATE TABLE BasicAnimal (OID INTEGER PRIMARY KEY, Number INTEGER, [Group] INTEGER, GCRecord INTEGER, ExitDate TEXT);
        CREATE TABLE BcsDailyData (Animal INTEGER, DateAndTime TEXT, BcsValue REAL);
        CREATE TABLE AnimalDaily (BasicAnimal INTEGER, [Date] TEXT, DIM INTEGER, LactationNumber INTEGER, IsYieldValid INTEGER, GCRecord INTEGER);
        CREATE TABLE AnimalReproductionInfo (Animal INTEGER, IsDryingOff INTEGER, IsPregnant INTEGER, IsInseminated INTEGER, GCRecord INTEGER);
        INSERT INTO AbstractGroup VALUES (10, 'Rodeo 1', NULL);
    """)
    con.executemany("INSERT INTO BasicAnimal VALUES (?, ?, 10, NULL, NULL)", ANIMALES)
    con.executemany("INSERT INTO BcsDailyData VALUES (?, '2026-11-19 00:00:00', ?)", SCORES)
    con.executemany("INSERT INTO AnimalDaily VALUES (?, ?, ?, ?, ?, ?)", DIAS)
    cur = con.execute(a_sqlite(salud.sql_bcs_vacas("SELECT OID AS grupo FROM AbstractGroup")))
    columnas = [d[0] for d in cur.description]
    filas = {f["rp"]: f for f in (dict(zip(columnas, r)) for r in cur.fetchall())}
    con.close()
    return filas


class ElDelDeCadaVaca(unittest.TestCase):
    def setUp(self):
        self.filas = filas_de_la_pantalla()

    def test_la_recien_parida_no_arrastra_el_del_de_la_lactancia_anterior(self):
        self.assertEqual((self.filas[16471]["del"], self.filas[16471]["lactancia"]), (1, 5))

    def test_la_que_no_tiene_ningun_dia_con_leche_valida_igual_tiene_del(self):
        self.assertEqual(self.filas[7484]["del"], 2)

    def test_un_registro_borrado_no_cuenta(self):
        self.assertEqual((self.filas[100]["del"], self.filas[100]["lactancia"]), (120, 3))


class LaCurvaEsLaQueTieneCargadaDelPro(unittest.TestCase):
    def test_en_cada_punto(self):
        puntos = [(-10, 3.5), (0, 3.5), (30, 3.0), (100, 2.75), (200, 3.0), (300, 3.25), (350, 3.5), (420, 3.5)]
        self.assertEqual([(d, salud.objetivo_bcs(d)) for d, _ in puntos], puntos)

    def test_entre_un_punto_y_el_siguiente(self):
        self.assertEqual((salud.objetivo_bcs(250), salud.objetivo_bcs(325)), (3.125, 3.375))


if __name__ == "__main__":
    unittest.main()
