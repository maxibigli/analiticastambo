# -*- coding: utf-8 -*-
"""«Salud del rodeo» se ancla en el último día con los ORDEÑOS completos (08/12/2026).

El ancla era el último día con algún total diario cerrado. En la copia de La Ponderosa alcanzó UNA vaca para anclar en el
vie 20/11/2026, que tenía la primera hora de ordeño: el índice experimental marcaba 1.384 de 1.872 vacas (a las que no
habían pasado todavía les «faltaban» ordeños) y el clásico perdía casi un día de su ventana.

Las consultas REALES corren contra SQLite en memoria: se saca el `OPTION` y se traducen las funciones de fecha. Sin red ni
base de DelPro.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_salud_ultimo_dia -v
"""
import datetime
import re
import sqlite3
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import dia_tambo  # noqa: E402
import db
import salud

AHORA = "2026-12-08 18:00:00"
VACAS = list(range(1, 31))
RONDAS = ("02:00:00", "10:00:00", "18:00:00")      # tres ordeños por día
ENTERO, CORTADO = "2026-12-02", "2026-12-03"       # el último día entero y el que viene después
GRUPOS = "SELECT OID AS grupo FROM AbstractGroup"


def a_sqlite(sql: str) -> str:
    sql = re.sub(r"OPTION\s*\([^)]*\)", "", dia_tambo.traducir(sql, 0))
    sql = sql.replace("GETDATE()", "AHORA()").replace("DATEADD(day,", "DIAS_DESPUES(")
    sql = sql.replace("DATEADD(month,", "MESES_DESPUES(")
    sql = re.sub(r"CONVERT\(varchar\((\d+)\), ([\w.]+), 120\)", r"substr(\2, 1, \1)", sql)
    return re.sub(r"CAST\((MAX\([\w.]+\)|'[\d-]+'|[\w.]+) AS date\)", r"date(\1)", sql)


def dias_despues(dias, fecha):
    if fecha is None:
        return None
    return (datetime.date.fromisoformat(fecha[:10]) + datetime.timedelta(days=dias)).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.create_function("AHORA", 0, lambda: AHORA)
        self.con.create_function("DIAS_DESPUES", 2, dias_despues)
        self.con.create_function("MESES_DESPUES", 2, lambda meses, fecha: dias_despues(30 * meses, fecha))
        self.con.executescript("""
            CREATE TABLE AbstractGroup (OID INT, Name TEXT, GCRecord INT);
            CREATE TABLE BasicAnimal (OID INT, Number INT, [Group] INT, GCRecord INT, ExitDate TEXT, PedigreeInfo INT);
            CREATE TABLE PedigreeInfo (OID INT, FatherId TEXT, MotherId TEXT);
            CREATE TABLE AnimalDaily (BasicAnimal INT, Date TEXT, TotalYield REAL, AvgYieldPrev7d REAL, DIM INT,
                                      LactationNumber INT, IsYieldValid INT, GCRecord INT);
            CREATE TABLE SessionMilkYield (BasicAnimal INT, BeginTime TEXT, TotalYield REAL, ExpectedYield REAL,
                                           RelativeConductivity INT, MaxBlood INT);
            CREATE TABLE BcsDailyData (Animal INT, DateAndTime TEXT, TrendValueFourWeeks REAL, TrendValueTwoWeeks REAL);
            CREATE TABLE MilkTest (OID INT, SCC INT);
            CREATE TABLE AnimalHistoricalData (OID INT, BasicAnimal INT, DateAndTime TEXT, GCRecord INT);
            INSERT INTO AbstractGroup VALUES (10, 'Rodeo 1', NULL);
        """)
        self.con.executemany("INSERT INTO BasicAnimal VALUES (?, ?, 10, NULL, NULL, NULL)", [(n, n) for n in VACAS])

    def dia(self, fecha, vacas=VACAS, rondas=RONDAS, cerradas=None, conductividad=()):
        """Un día: cada vaca de `vacas` pasa en cada ronda de `rondas`. `cerradas`: cuántas tienen el total del día
        cerrado (todas si no se dice). `conductividad`: vacas con conductividad alta ese día."""
        self.con.executemany(
            "INSERT INTO SessionMilkYield VALUES (?, ?, 10.0, 10.0, ?, 0)",
            [(n, f"{fecha} {hora}", 135 if n in conductividad else 100) for hora in rondas for n in vacas])
        cerradas = len(vacas) if cerradas is None else cerradas
        self.con.executemany(
            "INSERT INTO AnimalDaily VALUES (?, ?, ?, 30.0, 100, 2, ?, NULL)",
            [(n, fecha, 10.0 * len(rondas), 1 if i < cerradas else 0) for i, n in enumerate(vacas)])

    def semanas_enteras(self, hasta=ENTERO, dias=13, **del_ultimo):
        fin = datetime.date.fromisoformat(hasta)
        for atras in range(dias - 1, 0, -1):
            self.dia((fin - datetime.timedelta(days=atras)).isoformat())
        self.dia(hasta, **del_ultimo)

    def recien_empezado(self, fecha=CORTADO):
        """Como la copia de La Ponderosa: pasaron 3 de 30 vacas y UNA ya figura con el total cerrado."""
        self.dia(fecha, vacas=VACAS[:3], rondas=("00:05:00",), cerradas=1)

    def con_una_vaca_enferma(self):
        """La vaca 7 tuvo la conductividad alta dos días antes del último entero (el primero de los tres que se miran)."""
        fin = datetime.date.fromisoformat(ENTERO)
        for atras in range(12, -1, -1):
            self.dia((fin - datetime.timedelta(days=atras)).isoformat(), conductividad=(7,) if atras == 2 else ())
        self.recien_empezado()

    def ancla(self):
        return self.con.execute(a_sqlite(salud.SQL_ANCLA)).fetchone()[0]

    def correr(self, sql):
        cur = self.con.execute(a_sqlite(sql))
        return [c[0] for c in cur.description], cur.fetchall()


class QueDiaEsElAncla(Base):
    def test_un_dia_recien_empezado_no_cuenta_aunque_una_vaca_este_cerrada(self):
        self.semanas_enteras()
        self.recien_empezado()
        self.assertEqual(self.ancla(), ENTERO)

    def test_un_dia_al_que_le_falta_un_ordeno_entero_no_cuenta(self):
        self.semanas_enteras()
        self.dia(CORTADO, rondas=RONDAS[:2])
        self.assertEqual(self.ancla(), ENTERO)

    def test_un_dia_un_poco_flojo_si_cuenta(self):
        self.semanas_enteras()
        self.dia(CORTADO, vacas=VACAS[:27])        # 90 % de lo habitual
        self.assertEqual(self.ancla(), CORTADO)

    def test_con_los_ordenos_enteros_cuenta_aunque_casi_no_haya_totales_cerrados(self):
        # La Martina, jue 03/12/2026: todos los ordeños y 52 vacas cerradas de 987.
        self.semanas_enteras()
        self.dia(CORTADO, cerradas=2)
        self.assertEqual(self.ancla(), CORTADO)

    def test_restos_sueltos_en_dias_posteriores_no_corren_el_ancla(self):
        self.semanas_enteras()
        for fecha in ("2026-12-03", "2026-12-04", "2026-12-05"):
            self.dia(fecha, vacas=VACAS[:1], rondas=RONDAS[:2])
        self.assertEqual(self.ancla(), ENTERO)

    def test_lo_fechado_en_el_futuro_se_ignora(self):
        self.semanas_enteras()
        self.dia("2027-01-15")
        self.assertEqual(self.ancla(), ENTERO)

    def test_una_base_atrasada_meses_se_ancla_en_sus_propios_datos(self):
        self.semanas_enteras(hasta="2026-07-21")
        self.recien_empezado("2026-07-22")
        self.assertEqual(self.ancla(), "2026-07-21")

    def test_con_un_solo_dia_es_ese(self):
        self.dia(ENTERO)
        self.assertEqual(self.ancla(), ENTERO)

    def test_sin_ordenos_no_hay_ancla(self):
        self.assertIsNone(self.ancla())


class LosIndicesDeAtencion(Base):
    """El efecto que se veía en la pantalla, con las consultas de los dos índices."""

    def setUp(self):
        super().setUp()
        self.con_una_vaca_enferma()

    def test_el_experimental_no_acusa_ordenos_perdidos_a_las_que_todavia_no_pasaron(self):
        columnas, filas = self.correr(salud.sql_atencion_v2(GRUPOS, con_alarmas_rotativa=False, con_bcs=False))
        fichas = salud.calcular_atencion_v2(columnas, filas, top=len(VACAS))
        self.assertEqual([f["rp"] for f in fichas], [7])
        self.assertFalse([m for f in fichas for m in f["motivos"] if "Faltó a ordeños" in m["texto"]])

    def test_el_clasico_mira_tres_dias_enteros(self):
        columnas, filas = self.correr(salud.sql_atencion_datos(GRUPOS))
        fichas = salud.calcular_atencion(columnas, filas, top=len(VACAS))
        self.assertEqual([(f["rp"], f["motivos"]) for f in fichas], [(7, ["Conductividad"])])

    def test_con_la_fecha_buscada_aparte_dan_lo_mismo(self):
        for armar in (salud.sql_rcs_vacas, salud.sql_conductividad_rebanio, salud.sql_atencion_datos,
                      salud.sql_produccion_por_rodeo,
                      lambda g, ancla=None: salud.sql_atencion_v2(g, False, True, ancla=ancla)):
            columnas, adentro = self.correr(armar(GRUPOS))
            _, aparte = self.correr(armar(GRUPOS, ancla=self.ancla()))
            self.assertEqual(sorted(aparte, key=repr), sorted(adentro, key=repr), columnas)


class LaCondicionCorporal(Base):
    """La ventana de la cámara también cuenta desde el ancla: desde hoy, con la base atrasada no quedaba ninguna lectura."""

    def marcadas(self, leida_el):
        self.semanas_enteras(hasta="2026-07-21")
        self.con.execute("INSERT INTO BcsDailyData VALUES (9, ?, -0.6, NULL)", (f"{leida_el} 09:00:00",))
        columnas, filas = self.correr(salud.sql_atencion_v2(GRUPOS, con_alarmas_rotativa=False, con_bcs=True))
        return [(f["rp"], f["sistema"]) for f in salud.calcular_atencion_v2(columnas, filas, top=len(VACAS))]

    def test_con_la_base_atrasada_sigue_contando(self):
        self.assertEqual(self.marcadas("2026-07-20"), [(9, "METABÓLICO")])

    def test_una_lectura_de_antes_de_la_ventana_no_cuenta(self):
        self.assertEqual(self.marcadas("2026-07-01"), [])


class LasPantallas(Base):
    """Las rutas de verdad: buscan la fecha una vez y le pasan el texto ya fijo a cada consulta."""
    TAMBO = "lamartina_local"
    RUTAS = ("rcs_vacas", "conductividad", "produccion_rodeo", "atencion", "atencion_v2")

    def setUp(self):
        super().setUp()
        self.ejecutadas = []

        def correr(sql, tambo=None, **k):
            self.ejecutadas.append(sql)
            columnas, filas = self.correr(sql)
            return {"columns": columnas, "rows": [list(f) for f in filas], "truncated": False}

        sala = mock.MagicMock()
        sala.sql_grupos.return_value = GRUPOS
        genetica = {"toros": 0, "con_riesgo": 0, "escala": None, "error": None}
        for objeto, nombre, valor in (
                (app.db, "run_query", correr), (app.salas, "de", lambda tambo: sala),
                (app.tambos, "tipo_sala", lambda tambo: "convencional"), (app, "_tiene_bcs_de", lambda tambo: True),
                (app, "_historia_madres", lambda tambo: {}), (app.genetica, "resumen", lambda rutas: genetica),
                (app.genetica, "buscador", lambda rutas: None),
                (app, "_warmup", lambda *a, **k: None), (app, "_refreshing", set()), (app, "_errores_tabla", {}),
                (app, "_fallos", {}),
                (threading.Thread, "start", lambda hilo: hilo.run())):      # lo de segundo plano corre acá mismo
            parche = mock.patch.object(objeto, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"], sesion["rol"] = "prueba", "admin"

    def pedir(self, nombre):
        ruta = f"/api/salud/{nombre}?tambo={self.TAMBO}"
        self.assertEqual(self.cliente.get(ruta).status_code, 202)      # la primera manda a calcular
        r = self.cliente.get(ruta)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:500])
        return r.get_json()

    def test_la_fecha_se_busca_una_vez_y_las_cinco_la_reciben_fija(self):
        self.con_una_vaca_enferma()
        respuestas = {nombre: self.pedir(nombre) for nombre in self.RUTAS}
        self.assertEqual(self.ejecutadas.count(salud.SQL_ANCLA), 1)
        secciones = [sql for sql in self.ejecutadas if sql != salud.SQL_ANCLA]
        self.assertEqual(len(secciones), len(self.RUTAS))
        for sql in secciones:
            self.assertIn(f"CAST('{ENTERO}' AS date)", sql)
            self.assertNotIn("normal", sql)                           # la cuenta de la fecha ya no va adentro
        self.assertEqual([v["rp"] for v in respuestas["atencion"]["vacas"]], [7])
        self.assertEqual([v["rp"] for v in respuestas["atencion_v2"]["vacas"]], [7])

    def test_sin_ordenos_contesta_vacio(self):
        self.assertEqual(self.pedir("atencion")["vacas"], [])


class SiguenSiendoDeLectura(unittest.TestCase):
    def test_pasan_el_filtro_de_solo_lectura(self):
        db.validate_sql(salud.SQL_ANCLA)
        for ancla in (None, ENTERO):
            for sql in (salud.sql_rcs_vacas(GRUPOS, ancla), salud.sql_conductividad_rebanio(GRUPOS, ancla),
                        salud.sql_atencion_datos(GRUPOS, ancla), salud.sql_atencion_v2(GRUPOS, True, True, ancla),
                        salud.sql_produccion_por_rodeo(GRUPOS, ancla)):
                db.validate_sql(sql)

    def test_al_sql_solo_entra_una_fecha_de_verdad(self):
        with self.assertRaises(ValueError):
            salud.sql_atencion_datos(GRUPOS, "mañana")
        self.assertNotIn("DROP", salud.sql_atencion_datos(GRUPOS, "2026-12-02'); DROP TABLE x --"))


if __name__ == "__main__":
    unittest.main()
