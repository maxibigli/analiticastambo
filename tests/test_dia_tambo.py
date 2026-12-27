# -*- coding: utf-8 -*-
"""A qué hora empieza el día de cada tambo (`dia_tambo.py`)."""
import datetime
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import configuracion_tambo  # noqa: E402
import db  # noqa: E402
import dia_tambo  # noqa: E402
import rutina  # noqa: E402
import salud  # noqa: E402
from salas import convencional, rotativa  # noqa: E402

GRUPOS = "SELECT 1 AS grupo"


def _config(hora):
    return mock.patch.object(configuracion_tambo, "config_de", lambda _t: {"hora_cambio_dia": hora})


class Traducir(unittest.TestCase):
    def test_con_cero_es_el_sql_de_siempre(self):
        sql = "SELECT DIA_TAMBO(s.BeginTime) FROM x WHERE s.BeginTime < DATEADD(day, 1, DESDE_CORTE('2026-12-03'))"
        self.assertEqual(dia_tambo.traducir(sql, 0),
                         "SELECT CAST(s.BeginTime AS date) FROM x WHERE s.BeginTime < DATEADD(day, 1, '2026-12-03')")

    def test_con_nueve_corre_el_dia_y_su_comienzo(self):
        self.assertEqual(dia_tambo.traducir("DIA_TAMBO(MAX(b))", 9), "CAST(DATEADD(hour, -9, MAX(b)) AS date)")
        self.assertEqual(dia_tambo.traducir("DESDE_CORTE('2026-12-03')", 9),
                         "DATEADD(hour, 9, CAST('2026-12-03' AS datetime))")

    def test_marcas_anidadas(self):
        self.assertEqual(dia_tambo.traducir("DESDE_CORTE(DATEADD(day, -1, DIA_TAMBO(x)))", 0),
                         "DATEADD(day, -1, CAST(x AS date))")

    def test_las_consultas_quedan_sin_marcas_y_pasan_el_validador(self):
        d, h = "2026-12-01", "2026-12-03"
        consultas = [salud.SQL_ANCLA, salud.sql_produccion_por_rodeo(GRUPOS), salud.sql_atencion_v2(GRUPOS, True)]
        for sala in (convencional, rotativa):
            consultas += [sala.sql_rutina(h), sala.sql_rendimiento(d, h), sala.sql_identificacion(d, h),
                          sala.sql_unidades(d, h), sala.sql_flujos_por_dia(d, h), sala.sql_flujos_tiempo_fuera(d, h)]
        for sql in consultas:
            for corte in (0, 9):
                listo = dia_tambo.traducir(sql, corte)
                self.assertNotRegex(listo, "DIA_TAMBO|DESDE_CORTE")
                self.assertEqual("DATEADD(hour, -9" in listo or "DATEADD(hour, 9" in listo, corte == 9)
                db.validate_sql(listo)

    def test_la_devolucion_semanal_conserva_su_propia_hora(self):
        for sala in (convencional, rotativa):
            self.assertNotIn("DESDE_CORTE", sala.sql_devolucion("2026-11-30", "2026-12-06"))


class QueHoraRige(unittest.TestCase):
    def setUp(self):
        self.addCleanup(dia_tambo._leidas.clear)
        dia_tambo._leidas.clear()

    def _delpro(self, **k):
        return mock.patch.object(db, "run_query", **k)

    def test_vacia_usa_la_de_delpro_y_la_lee_una_vez(self):
        with _config(None), self._delpro(return_value={"columns": ["hora"], "rows": [[9]]}) as q:
            for _ in range(3):
                self.assertIn("-9", dia_tambo.para("DIA_TAMBO(x)", "t"))
            self.assertEqual(dia_tambo.hora("t"), 9)
        self.assertEqual(q.call_count, 1)

    def test_la_cargada_manda_y_no_va_a_la_base(self):
        with _config(0), self._delpro() as q:
            self.assertEqual(dia_tambo.para("DIA_TAMBO(x)", "t"), "CAST(x AS date)")
        q.assert_not_called()

    def test_sin_marcas_no_se_lee_nada(self):
        with _config(None), self._delpro() as q:
            self.assertEqual(dia_tambo.para("SELECT 1", "t"), "SELECT 1")
        q.assert_not_called()

    def test_si_falla_queda_la_anterior_y_reintenta(self):
        with _config(None):
            with self._delpro(return_value={"rows": [[9]]}):
                dia_tambo.leer("t")
            dia_tambo._leidas["t"] = (9, 0)
            with self._delpro(side_effect=RuntimeError("sin base")):
                self.assertEqual(dia_tambo.leer("t"), 9)
            dia_tambo._leidas["t"] = (9, 0)
            with self._delpro(return_value={"rows": [[8]]}):
                self.assertEqual(dia_tambo.leer("t"), 8)

    def test_al_guardar_la_configuracion_se_vuelve_a_leer(self):
        with _config(None), self._delpro(return_value={"rows": [[9]]}):
            dia_tambo.leer("t")
        dia_tambo.olvidar("t")
        self.assertEqual(dia_tambo.de_delpro("t"), 9)
        with self._delpro(return_value={"rows": [[0]]}):
            self.assertEqual(dia_tambo.leer("t"), 0)

    def test_un_valor_raro_o_sin_tabla_es_cero(self):
        for k in ({"return_value": {"rows": [[None]]}}, {"return_value": {"rows": [[40]]}},
                  {"side_effect": db.TablaNoDisponibleError("x")}):
            dia_tambo._leidas.clear()
            with _config(None), self._delpro(**k):
                dia_tambo.leer("t")
                self.assertEqual(dia_tambo.hora("t"), 0)


class ElDiaDeUnOrdenio(unittest.TestCase):
    def _bloque(self, texto):
        return [{"hora_id": datetime.datetime.fromisoformat(texto)}]

    def test_el_de_la_madrugada_es_del_dia_anterior(self):
        self.assertEqual(rutina._dia_de_bloque(self._bloque("2026-12-02T02:00"), 9), datetime.date(2026, 12, 1))
        self.assertEqual(rutina._dia_de_bloque(self._bloque("2026-12-02T10:00"), 9), datetime.date(2026, 12, 2))
        self.assertEqual(rutina._dia_de_bloque(self._bloque("2026-12-02T02:00")), datetime.date(2026, 12, 2))


class Configuracion(unittest.TestCase):
    def test_solo_de_0_a_23(self):
        for mala in (-1, 24, "x"):
            with self.assertRaises(ValueError):
                configuracion_tambo.guardar("no_existe_prueba", {"hora_cambio_dia": mala})


if __name__ == "__main__":
    unittest.main()
