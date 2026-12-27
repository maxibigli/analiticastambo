"""Las consultas del análisis por unidad: mismas columnas en las dos salas y solo lectura."""
import re
import unittest

import db
import dia_tambo  # noqa: E402
import unidades
from salas import convencional, rotativa


class Consultas(unittest.TestCase):
    def test_las_dos_salas_devuelven_las_columnas_del_calculo(self):
        for sala in (convencional, rotativa):
            with self.subTest(sala=sala.__name__):
                sql = dia_tambo.traducir(sala.sql_unidades("2026-11-20", "2026-11-26"), 0)
                db.validate_sql(sql)
                self.assertLessEqual(set(unidades.COLUMNAS), set(re.findall(r"\bAS (\w+)", sql)))
                self.assertIn("DATEDIFF(day, '2026-11-20'", sql)                    # `dia` cuenta desde el primero
                self.assertIn(">= '2026-11-20'", sql)
                self.assertIn("< DATEADD(day, 1, '2026-11-26')", sql)
                self.assertRegex(sql, r"OPTION \(MAXDOP 1, MAX_GRANT_PERCENT = \d+\)")

    def test_la_rotativa_no_cuenta_visitas_borradas_ni_sin_puesto(self):
        sql = rotativa.sql_unidades("2026-11-20", "2026-11-26")
        self.assertIn("v.GCRecord IS NULL", sql)
        self.assertIn("v.Place >= 1", sql)

    def test_los_flujos_de_la_espina_se_leen_en_kg_por_minuto(self):
        sql = convencional.sql_unidades("2026-11-20", "2026-11-26")
        for columna in ("FlowZerotoFifteen", "FlowFifteentoThirty", "FlowThirtyToSixty", "FlowSixtyTo120"):
            self.assertIn(f"ex.{columna} * 0.01", sql)

    def test_el_lado_sale_de_la_espina_y_la_rotativa_no_tiene(self):
        self.assertIn("ex.SideNo AS lado", convencional.sql_unidades("2026-11-20", "2026-11-26"))
        self.assertIn("NULL AS lado", rotativa.sql_unidades("2026-11-20", "2026-11-26"))

    def test_una_fecha_mala_no_llega_a_la_consulta(self):
        for sala in (convencional, rotativa):
            for desde, hasta in (("2026-11-20'; DROP TABLE x--", "2026-11-26"), ("2026-11-20", "ayer")):
                with self.subTest(sala=sala.__name__, desde=desde, hasta=hasta), self.assertRaises(ValueError):
                    sala.sql_unidades(desde, hasta)


if __name__ == "__main__":
    unittest.main()
