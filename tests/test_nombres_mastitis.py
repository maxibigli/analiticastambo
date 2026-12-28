# -*- coding: utf-8 -*-
"""Cada tambo le pone su nombre a cada enfermedad en DelPro: mérito, Herencia y Tareas tienen que reconocer los mismos. Sin base real.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_nombres_mastitis -v
"""
import re
import sqlite3
import unittest

import comunes
import herencia
import merito
import tareas

SON = ["Mastitis 1/4 P.D.", "Mastitis", "Mastitis Tóx. Aguda", "Clinical mastitis", "Septic mastitis", "MAST"]
NO_SON = ["Alta Mastitis", "Metritis", "Renga", "Edema De Ubre", "Mastín", ""]


def cumple(condicion, nombre):
    """La condición de SQL evaluada de verdad, con el nombre del diagnóstico puesto."""
    con = sqlite3.connect(":memory:")
    con.create_collation("Latin1_General_CI_AI", lambda a, b: (a > b) - (a < b))
    return bool(con.execute(f"SELECT CASE WHEN {condicion} THEN 1 ELSE 0 END FROM (SELECT ? AS ItemValue) tn, (SELECT NULL AS Description) dg",
                            [nombre]).fetchone()[0])


def condicion(sql, columna):
    return re.search(r"CASE WHEN ((?:(?!CASE WHEN).)*?) THEN 1 ELSE 0 END AS " + columna + r"\b", sql, re.S).group(1)


class LosNombres(unittest.TestCase):
    def test_merito_herencia_y_tareas_cuentan_los_mismos(self):
        for donde, cond in (("mérito", condicion(merito.consultas_vida(1)["enfermedades"], "enf_mastitis")),
                            ("Herencia", condicion(herencia.consultas_historia()["enfermedades"], "mastitis")),
                            ("para secar", tareas._ES_MASTITIS + " AND NOT " + tareas._ES_ALTA)):
            for n in SON:
                self.assertTrue(cumple(cond, n), f"{donde}: {n}")
            for n in NO_SON:
                self.assertFalse(cumple(cond, n), f"{donde}: {n}")

    def test_en_mastitis_para_revisar_el_alta_tambien_la_da_por_atendida(self):
        for n in SON + ["Alta Mastitis"]:
            self.assertTrue(cumple(tareas._ES_MASTITIS, n), n)

    def test_el_filtro_de_filas_no_deja_afuera_lo_que_se_cuenta(self):
        for sql in (merito.consultas_vida(1)["enfermedades"], herencia.consultas_historia()["enfermedades"]):
            donde = re.search(r"WHERE a\.GCRecord IS NULL AND (.*?)\s+OPTION", sql, re.S).group(1)
            for n in SON:
                self.assertTrue(cumple(donde, n), n)
            self.assertFalse(cumple(donde, "Alta Mastitis"))

    def test_la_metritis_y_la_renguera_de_la_martina(self):
        # «MET» y «RENCA»: confirmado por el tambo el 28/12/2026. Van exactos, para no llevarse otros nombres que empiecen igual.
        vida = merito.consultas_vida(1)["enfermedades"]
        historia = herencia.consultas_historia()["enfermedades"]
        for donde, cond, si, no in (
                ("mérito", condicion(vida, "enf_metritis"), ["Metritis", "MET"], ["Metabólica", "MAST", "ENDOM1", ""]),
                ("Herencia", condicion(historia, "metritis"), ["Metritis", "MET"], ["Metabólica", "MAST", "ENDOM1", ""]),
                ("mérito, patas", condicion(vida, "enf_podal"), ["Renga", "RENCA"], ["Alta Rengas", "MET", ""])):
            for n in si:
                self.assertTrue(cumple(cond, n), f"{donde}: {n}")
            for n in no:
                self.assertFalse(cumple(cond, n), f"{donde}: {n}")
        for sql, nombres in ((vida, ["MET", "RENCA"]), (historia, ["MET"])):
            donde = re.search(r"WHERE a\.GCRecord IS NULL AND (.*?)\s+OPTION", sql, re.S).group(1)
            for n in nombres:
                self.assertTrue(cumple(donde, n), n)

    def test_una_renca_cargada_cierra_la_renguera_para_revisar(self):
        self.assertIn("LIKE 'renca'", tareas.SQL_PODAL_RECIENTE)


if __name__ == "__main__":
    unittest.main()
