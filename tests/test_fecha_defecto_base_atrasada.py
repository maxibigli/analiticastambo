# -*- coding: utf-8 -*-
"""Sobre una base atrasada, «Rutina» sin elegir fecha no queda en «Calculando…» (08/12/2026).

El último día completo se buscaba en los 60 días anteriores a HOY. Con un backup más viejo (San José: datos hasta el lunes
05/10/2026) no aparecía ninguno y «Rutina», «Evolución», las duraciones del Dashboard y la tarjeta del Tablero decían
«Calculando…» para siempre. Ahora, si en esos 60 días no hay ninguno, se cuentan desde el último día con leche de la base;
y si ni así hay, se dice en vez de seguir «calculando».

Las consultas REALES corren contra SQLite en memoria (como en `test_dashboard_dias_completos`). Sin red ni base de DelPro.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_fecha_defecto_base_atrasada -v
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
import rebano
import resumen

HOY = datetime.date(2026, 12, 8)
ROTATIVA = "ponderosa_local"
CONVENCIONAL = "lamartina_local"


def hace(dias: int) -> str:
    return (HOY - datetime.timedelta(days=dias)).isoformat()


def a_sqlite(sql: str) -> str:
    sql = re.sub(r"\s*OPTION\s*\([^)]*\)\s*\Z", "", dia_tambo.traducir(sql, 0))
    sql = sql.replace("CAST(GETDATE() AS date)", "HOY()").replace("DATEADD(day,", "DIAS_DESPUES(")
    return re.sub(r"CAST\(([\w.]+) AS date\)", r"date(\1)", sql)


def dias_despues(dias, fecha):
    if fecha is None:                      # como DATEADD de SQL Server: NULL entra, NULL sale
        return None
    return (datetime.date.fromisoformat(fecha) + datetime.timedelta(days=dias)).isoformat()


class LaFechaPorDefecto(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.create_function("HOY", 0, HOY.isoformat)
        self.con.create_function("DIAS_DESPUES", 2, dias_despues)
        self.con.executescript("""
            CREATE TABLE BasicAnimal (OID INT, Number INT, GCRecord INT, ExitDate TEXT);
            CREATE TABLE AnimalDaily (OID INTEGER PRIMARY KEY, BasicAnimal INT, AnimalGroup INT, Date TEXT, TotalYield REAL, IsYieldValid INT,
                                      DIM INT, GCRecord INT);
            CREATE TABLE SessionMilkYield (BeginTime TEXT, AnimalDaily INT, TotalYield REAL);
            CREATE TABLE AnimalReproductionInfo (Animal INT, IsPregnant INT, GCRecord INT);
        """)
        self.con.executemany("INSERT INTO BasicAnimal VALUES (?, ?, NULL, NULL)", [(n, n) for n in range(1, 201)])
        self.consultas = []

    def dia(self, fecha, con_leche=200, cerradas=180):
        self.con.executemany("INSERT INTO AnimalDaily VALUES (NULL, ?, 10, ?, 30.0, ?, 100, NULL)",
                             [(n, fecha, 1 if n <= cerradas else 0) for n in range(1, con_leche + 1)])

    def fecha_por_defecto(self):
        """`app._calcular_kpis` tal cual, con las consultas contra esta base."""
        def correr(sql, **_):
            self.consultas.append(sql)
            cur = self.con.execute(a_sqlite(sql))
            return {"columns": [c[0] for c in cur.description], "rows": [list(f) for f in cur.fetchall()]}

        with mock.patch.object(app.db, "run_query", correr), mock.patch.object(app, "_cache_set", lambda *a: None), \
                mock.patch.object(rebano, "del_tambo", lambda tambo: rebano.TODOS):
            return app._calcular_kpis("cualquiera")["fecha_dato"]

    def test_base_de_hace_dos_meses(self):
        for n in (66, 65, 64):
            self.dia(hace(n))
        self.assertEqual(self.fecha_por_defecto(), hace(64))

    def test_el_ultimo_dia_a_medio_cargar_no_vale(self):
        self.dia(hace(101))
        self.dia(hace(100), cerradas=20)
        self.assertEqual(self.fecha_por_defecto(), hace(101))

    def test_recien_pasados_los_60_dias_solo_queda_a_la_vista_el_dia_incompleto(self):
        self.dia(hace(62))
        self.dia(hace(59), cerradas=20)
        self.assertEqual(self.fecha_por_defecto(), hace(62))

    def test_lo_fechado_en_el_futuro_no_corre_la_ventana(self):
        self.dia(hace(90))
        self.dia(hace(-300), con_leche=3, cerradas=3)          # un error de reloj o de carga
        self.assertEqual(self.fecha_por_defecto(), hace(90))

    def test_con_la_base_al_dia_no_hay_consulta_de_mas(self):
        self.dia(hace(1))
        self.assertEqual(self.fecha_por_defecto(), hace(1))
        self.assertEqual(len(self.consultas), 2, "buscar el día y calcular las tarjetas, como antes")

    def test_sin_ningun_dia_completo_no_hay_fecha(self):
        self.dia(hace(90), con_leche=40, cerradas=40)          # menos de las vacas mínimas
        self.assertIsNone(self.fecha_por_defecto())

    def test_base_vacia(self):
        self.assertIsNone(self.fecha_por_defecto())

    def test_son_consultas_de_lectura(self):
        db.validate_sql(resumen.SQL_ULTIMO_DIA_COMPLETO_ATRASADO)


class LasPantallas(unittest.TestCase):
    """Con los indicadores ya calculados y SIN fecha no hay nada que esperar: se dice, no se muestra «Calculando…»."""

    def setUp(self):
        self.parchar(app, "_warmup", lambda *a, **k: None)
        self.parchar(app, "_refresh_kpis_async", lambda tambo: None)
        self.parchar(app, "_grupos_de_request", lambda tambo: None)
        self.parchar(app.db, "run_query", mock.MagicMock(side_effect=AssertionError("no se esperaba consultar la base")))
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"] = "prueba"
            sesion["rol"] = "admin"

    def parchar(self, objeto, nombre, valor):
        parche = mock.patch.object(objeto, nombre, valor)
        parche.start()
        self.addCleanup(parche.stop)

    def rutas(self, tambo):
        return [f"/api/rutina?tambo={tambo}", f"/api/rutina/evolucion?tambo={tambo}",
                f"/api/resumen/duraciones?tambo={ROTATIVA}"]     # la convencional las calcula sin la fecha

    def test_mientras_no_se_calcularon_sigue_diciendo_calculando(self):
        for ruta in self.rutas(ROTATIVA):
            with self.subTest(ruta=ruta):
                r = self.cliente.get(ruta)
                self.assertEqual((r.status_code, r.get_json().get("calentando")), (202, True))

    def test_calculados_y_sin_fecha_lo_dice(self):
        for tambo in (ROTATIVA, CONVENCIONAL):
            app._cache_set(app._clave(tambo, "__kpis__"), {"fecha_dato": None})
        for tambo in (ROTATIVA, CONVENCIONAL):
            for ruta in self.rutas(tambo):
                with self.subTest(ruta=ruta):
                    r = self.cliente.get(ruta)
                    d = r.get_json()
                    self.assertEqual(r.status_code, 404, d)
                    self.assertNotIn("calentando", d)
                    self.assertIn("día completo", d["error"])

    def test_el_mensaje_manda_a_elegir_la_fecha_donde_se_puede(self):
        app._cache_set(app._clave(ROTATIVA, "__kpis__"), {"fecha_dato": None})
        rutina, evolucion, duraciones = (self.cliente.get(r).get_json()["error"] for r in self.rutas(ROTATIVA))
        self.assertIn("Elegí una fecha", rutina)
        self.assertIn("«Hasta»", evolucion)
        self.assertNotIn("Elegí", duraciones)

    def test_con_la_fecha_elegida_anda_igual_que_antes(self):
        app._cache_set(app._clave(ROTATIVA, "__kpis__"), {"fecha_dato": None})
        self.parchar(app, "_refresh_rutina_async", lambda tambo, fecha: None)
        r = self.cliente.get(f"/api/rutina?tambo={ROTATIVA}&fecha=2026-10-05")
        self.assertEqual((r.status_code, r.get_json().get("mensaje")), (202, "Calculando rutina de ordeño…"))


class LaTarjetaDelTablero(unittest.TestCase):
    def setUp(self):
        for objeto, nombre, valor in ((app, "_refresh_kpis_async", lambda tambo: None),
                                      (app, "_refresh_async", lambda *a, **k: None),
                                      (app, "_refresh_identificacion_async", lambda *a: None),
                                      (app, "_refrescar_comida_async", lambda tambo: None),
                                      (app, "_iot_alarmas_tablero", lambda: {}),
                                      (app.db, "run_query", mock.MagicMock(side_effect=AssertionError("sin base")))):
            parche = mock.patch.object(objeto, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)

    def tarjeta(self):
        return app._valores_tablero(ROTATIVA)["rutina_score"]

    def test_mientras_no_se_calcularon(self):
        self.assertTrue(self.tarjeta().get("calculando"))

    def test_calculados_y_sin_fecha(self):
        app._cache_set(app._clave(ROTATIVA, "__kpis__"), {"fecha_dato": None})
        t = self.tarjeta()
        self.assertFalse(t.get("calculando"))
        self.assertIn("día completo", t["falta"])


if __name__ == "__main__":
    unittest.main()
