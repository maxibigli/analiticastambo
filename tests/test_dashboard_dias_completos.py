# -*- coding: utf-8 -*-
"""El Dashboard no toma como completo un día en que casi ninguna vaca tiene el total cerrado (08/12/2026).

La Martina, jue 03/12/2026: 51 vacas de 986 tenían el total del día. Las consultas pedían un mínimo fijo de 50, así que el
Dashboard mostraba ese día como «Último día completo», con 553 kg. Ahora además tienen que ser al menos la mitad de las
vacas que dieron leche.

Las consultas REALES corren contra SQLite en memoria: se saca el `OPTION` y se traducen las funciones de fecha. Sin red ni
base de DelPro.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_dashboard_dias_completos -v
"""
import datetime
import re
import sqlite3
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import consultas
import dia_tambo  # noqa: E402
import db
import resumen

HOY = datetime.date(2026, 12, 8)
BUENO_1, BUENO_FLOJO, BUENO_2, ROTO, CHICO = "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"
COMPLETOS = [BUENO_1, BUENO_FLOJO, BUENO_2]

DE_PRODUCCION = {
    "producción diaria": resumen.SQL_PRODUCCION_DIARIA,
    "producción de 30 días": consultas.CONSULTAS["produccion_30d"]["sql"],
    "promedio general": resumen.SQL_PRODUCCION_PROMEDIO_GENERAL,
    "producción por rodeo": resumen.SQL_PRODUCCION_GRUPO_30D,
}


def a_sqlite(sql: str) -> str:
    sql = re.sub(r"\s*OPTION\s*\([^)]*\)\s*\Z", "", dia_tambo.traducir(sql, 0))
    sql = sql.replace("CAST(GETDATE() AS date)", "HOY()").replace("DATEADD(day,", "DIAS_DESPUES(")
    return re.sub(r"CAST\(([\w.]+) AS date\)", r"date(\1)", sql)


def dias_despues(dias, fecha):
    return (datetime.date.fromisoformat(fecha) + datetime.timedelta(days=dias)).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.row_factory = sqlite3.Row
        self.con.create_function("HOY", 0, HOY.isoformat)
        self.con.create_function("DIAS_DESPUES", 2, dias_despues)
        self.con.executescript("""
            CREATE TABLE BasicAnimal (OID INT, Number INT, GCRecord INT, ExitDate TEXT);
            CREATE TABLE AnimalDaily (BasicAnimal INT, AnimalGroup INT, Date TEXT, TotalYield REAL, IsYieldValid INT,
                                      DIM INT, GCRecord INT);
            CREATE TABLE SessionMilkYield (BeginTime TEXT);
            CREATE TABLE AnimalReproductionInfo (Animal INT, IsPregnant INT, GCRecord INT);
        """)
        # 200 vacas y el animal comodín de DelPro (número 0), que lleva la leche sin identificar y no es una vaca.
        self.con.executemany("INSERT INTO BasicAnimal VALUES (?, ?, NULL, NULL)",
                             [(n, n) for n in range(1, 201)] + [(999, 0)])

    def dia(self, fecha, con_leche, cerradas):
        """Un día con `con_leche` vacas de 30 kg, de las que las primeras `cerradas` tienen el total cerrado."""
        filas = [(n, 10 if n <= 100 else 20, fecha, 30.0, 1 if n <= cerradas else 0) for n in range(1, con_leche + 1)]
        filas.append((999, None, fecha, 100.0, 1))
        self.con.executemany("INSERT INTO AnimalDaily VALUES (?, ?, ?, ?, ?, 100, NULL)", filas)
        self.con.executemany("INSERT INTO SessionMilkYield VALUES (?)", [(f"{fecha} 05:00:00",)] * con_leche)

    def filas(self, sql):
        return [dict(f) for f in self.con.execute(a_sqlite(sql))]

    def fechas(self, sql):
        return sorted({f["fecha"] for f in self.filas(sql)})

    def tarjetas(self):
        """`app._calcular_kpis` tal cual (busca el día y después calcula), con las consultas contra esta base."""
        def correr(sql, **_):
            cur = self.con.execute(a_sqlite(sql))
            return {"columns": [c[0] for c in cur.description], "rows": [list(f) for f in cur.fetchall()]}

        with mock.patch.object(app.db, "run_query", correr), mock.patch.object(app, "_cache_set", lambda *a: None):
            k = app._calcular_kpis("cualquiera")
        return (k["fecha_dato"], k["vacas_en_ordeno"], k["ordenos_ultimo_dia"])


class UnDiaSinCerrar(Base):
    def setUp(self):
        super().setUp()
        self.dia(BUENO_1, 200, 190)
        self.dia(BUENO_FLOJO, 200, 130)         # 65 %: en La Martina es un día corriente y tiene que quedar
        self.dia(BUENO_2, 200, 180)
        self.dia(ROTO, 200, 60)                 # pasa las 50 vacas, pero son el 30 %
        self.dia(CHICO, 40, 40)                 # no llega a las 50

    def test_ninguna_consulta_de_produccion_lo_muestra(self):
        for nombre, sql in DE_PRODUCCION.items():
            with self.subTest(consulta=nombre):
                self.assertEqual(self.fechas(sql), COMPLETOS)

    def test_los_numeros_de_un_dia_que_queda_no_cambian(self):
        f = {f["fecha"]: f for f in self.filas(resumen.SQL_PRODUCCION_DIARIA)}[BUENO_FLOJO]
        self.assertEqual((f["vacas_ordenadas"], f["vacas_con_leche"], f["kg_total"], f["kg_desconocida"]),
                         (130, 200, 130 * 30.0, 100.0))

    def test_las_tarjetas_son_del_ultimo_dia_completo(self):
        self.assertEqual(self.tarjetas(), (BUENO_2, 180, 200))


class SinNingunDia(Base):
    def test_las_tarjetas_salen_sin_fecha(self):
        self.dia(CHICO, 40, 40)
        self.assertEqual(self.tarjetas(), (None, 0, 0))


class SiNingunDiaLlegaALaMitad(Base):
    """Un tambo donde DelPro cierra pocos totales: la marca no sirve y no hay que dejar el Dashboard vacío."""

    def setUp(self):
        super().setUp()
        self.dia(BUENO_1, 200, 60)
        self.dia(BUENO_2, 200, 70)
        self.dia(CHICO, 40, 40)

    def test_valen_los_que_pasan_el_minimo_de_vacas(self):
        for nombre, sql in DE_PRODUCCION.items():
            with self.subTest(consulta=nombre):
                self.assertEqual(self.fechas(sql), [BUENO_1, BUENO_2])
        self.assertEqual(self.tarjetas()[0], BUENO_2)


class SiguenSiendoDeLectura(unittest.TestCase):
    def test_pasan_el_filtro_de_solo_lectura(self):
        otras = {"último día": resumen.SQL_ULTIMO_DIA_COMPLETO, "tarjetas": app.sql_kpis(BUENO_2)}
        for nombre, sql in {**DE_PRODUCCION, **otras}.items():
            with self.subTest(consulta=nombre):
                db.validate_sql(sql)


if __name__ == "__main__":
    unittest.main()
