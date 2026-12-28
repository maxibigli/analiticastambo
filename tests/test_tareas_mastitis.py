# -*- coding: utf-8 -*-
"""Tareas pendientes: «Mastitis para revisar» y los datos para decidir en «Vacas para secar». Sin base real.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_tareas_mastitis -v
"""
import time
import unittest
from unittest import mock

import app
import dashboard_config
import db
import parametros
import salas
import tareas
from tests.test_ia_api import Base, TAMBO

COLUMNAS = ["hasta", "medidas", "cargadas", "vaca", "rodeo", "lactancia", "dias_en_leche", "altas", "ordenos", "cond_max", "leche_pct",
            "atendida", "diagnostico"]


def fila(vaca, atendida=None, diagnostico=None, medidas=1800, cargadas=240):
    return ["2026-11-19", medidas, cargadas, vaca, "Rodeo 1", 2, 117, 2, 9, 123, 50, atendida, diagnostico]


def datos(*filas):
    return {"columns": COLUMNAS, "rows": [list(f) for f in filas]}


def sin_vacas(medidas=1800, cargadas=240):
    return ["2026-11-19", medidas, cargadas] + [None] * 10


class LaConsulta(unittest.TestCase):
    def setUp(self):
        self.sql = tareas.sql_mastitis(salas.de("ponderosa_local").sql_grupos(), [1], ancla="2026-11-19")

    def test_es_de_solo_lectura_y_del_rebaño_del_tambo(self):
        db.validate_sql(self.sql)
        self.assertRegex(self.sql, r"g_tb\.Herd = 1\b")
        self.assertNotRegex(self.sql, r"[{}]")

    def test_pide_las_dos_señales_juntas(self):
        self.assertIn("v.altas > 0 AND v.pct < 90", self.sql)
        self.assertIn("RelativeConductivity > 115", self.sql)

    def test_devuelve_las_columnas_que_espera_la_tarjeta(self):
        final = self.sql[self.sql.rindex("SELECT CONVERT(varchar(10), t.hasta"):]
        for c in COLUMNAS:
            self.assertIn(c, final)

    def test_cualquier_nombre_con_mastitis_la_da_por_atendida(self):
        self.assertIn("LIKE '%mastitis%'", self.sql)


class ParaSecar(unittest.TestCase):
    def test_trae_los_datos_para_decidir_y_no_cuenta_el_alta_como_un_caso(self):
        with mock.patch.object(parametros, "valor", lambda *a, **k: 50):
            sql = app._sql_de("tarea:para_secar", "ponderosa_local")
        db.validate_sql(sql)
        for c in ("leche_por_dia", "ultimo_ordeno", "AS rcs", "control_lechero", "mastitis_lactancia"):
            self.assertIn(c, sql)
        self.assertIn("NOT (COALESCE(tn.ItemValue, dg.Description, '') COLLATE Latin1_General_CI_AI LIKE 'alta%')", sql)


class LaTarjeta(Base):
    def setUp(self):
        super().setUp()
        self.pedidos = []
        for objeto, nombre, valor in ((app, "_refresh_async", lambda tambo, cid, sql=None: self.pedidos.append((cid, sql))),
                                      (app, "_refresh_sala_inc_async", lambda tambo: None),
                                      (app.db, "run_query", mock.MagicMock(side_effect=AssertionError("sin base")))):
            p = mock.patch.object(objeto, nombre, valor)
            p.start()
            self.addCleanup(p.stop)
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)

    def tarjeta(self, *filas):
        if filas:
            app._cache[app._clave(TAMBO, tareas.ID_MASTITIS)] = (time.time(), datos(*filas))
        r = self.admin.get(f"/api/tareas?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return next(t for t in r.get_json()["tareas"] if t["id"] == "mastitis")

    def test_sin_calcular_se_pide_y_no_dice_cero(self):
        self.assertTrue(self.tarjeta()["calculando"])
        self.assertTrue(callable(dict(self.pedidos)[tareas.ID_MASTITIS]))      # nunca sin su SQL: no está en el registro

    def test_la_que_ya_tiene_la_mastitis_en_delpro_sale_de_la_lista(self):
        t = self.tarjeta(fila(10), fila(11, "2026-11-18", "Clinical mastitis"))
        self.assertEqual((t["cantidad"], [f[0] for f in t["rows"]]), (1, [10]))
        self.assertEqual(t["atendidas"], [{"vaca": 11, "fecha": "2026-11-18", "diagnostico": "Clinical mastitis"}])
        self.assertEqual(dict(zip(t["columns"], t["rows"][0]))["ordenos_conductividad_alta"], "2 de 9")
        self.assertIn("jue 19/11", t["descripcion"])
        self.assertIn("Se sale de la lista sola", t["descripcion"])

    def test_sin_vacas_con_la_señal_es_un_cero_de_verdad(self):
        t = self.tarjeta(sin_vacas())
        self.assertEqual((t["cantidad"], t["rows"]), (0, []))
        self.assertNotIn("problema", t)

    def test_si_no_se_mide_no_dice_cero(self):
        t = self.tarjeta(sin_vacas(medidas=0))
        self.assertTrue(t["sin_datos"])
        self.assertIn("conductividad", t["problema"])

    def test_si_el_tambo_no_carga_mastitis_lo_avisa(self):
        d = self.tarjeta(fila(10, cargadas=0))["descripcion"]
        self.assertIn("no hay ninguna mastitis cargada", d)
        self.assertNotIn("Se sale de la lista sola", d)

    def test_se_puede_ocultar_en_inicio(self):
        self.assertIn("mastitis", [k for k, _ in dashboard_config.LISTAS_DE_TAREAS])


if __name__ == "__main__":
    unittest.main()
