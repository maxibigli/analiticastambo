# -*- coding: utf-8 -*-
"""Reporte reproductivo y de salud: las consultas son de solo lectura, las cuentas del período y del anterior, y los textos."""
import datetime
import sqlite3
import unittest
from unittest import mock

import db
import rebano
import reporte_repro as rr

HOY = datetime.date(2026, 12, 17)               # jueves: el período semanal es del jue 10/12 al mié 16/12
P = rr.periodo(HOY, 7)


def dia(n):
    """Una fecha ISO: n días antes de hoy."""
    return (HOY - datetime.timedelta(days=n)).isoformat()


def lectura(cols, filas, truncated=False):
    return {"columns": cols, "rows": [list(f) for f in filas], "truncated": truncated}


C_REPRO = ["tipo", "rp", "fecha", "detalle", "extra1", "extra2"]
C_SALUD = ["rp", "fecha", "diagnostico", "tratamiento", "fin_retiro"]
C_RETIRO = ["rp", "fin_retiro", "diagnostico"]


class TestConsultas(unittest.TestCase):
    def test_pasan_el_validador_de_solo_lectura(self):
        for sql in (rr.sql_eventos_repro("2026-12-03", "2026-12-17"), rr.sql_eventos_salud("2026-12-03", "2026-12-17"),
                    rr.sql_en_retiro("2026-12-17"), rr.sql_eventos_repro("2026-12-03", "2026-12-17", herd=2)):
            self.assertTrue(db.validate_sql(sql).lstrip().lower().startswith("select"))

    def test_el_secado_se_reconoce_por_el_tipo_de_evento(self):
        sql = rr.sql_eventos_repro("2026-12-03", "2026-12-17")
        self.assertNotRegex(sql, r"(FROM|JOIN) EventDryOff")            # DelPro no tiene esa tabla
        self.assertIn("t.TypeName LIKE '%.EventDryOff'", sql)

    def test_una_fecha_que_no_es_fecha_no_llega_al_sql(self):
        with self.assertRaises(ValueError):
            rr.sql_eventos_repro("2026-12-03'; DROP TABLE x;--", "2026-12-17")

    def test_un_evento_es_del_rebano_donde_estaba_la_vaca_ese_dia(self):
        """La 2536 (dic/2026): dos celos en La Ponderosa y se mudó a otro rebaño; sus celos no se van con ella."""
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.executescript("""
            CREATE TABLE BasicAnimal (OID INT, [Group] INT);  CREATE TABLE AnimalGroup (OID INT, Herd INT);
            CREATE TABLE AnimalDaily (OID INT, AnimalGroup INT);  CREATE TABLE ev (OID INT, BasicAnimal INT, AnimalDaily INT);
            INSERT INTO AnimalGroup VALUES (1, 1), (20, 6);
            INSERT INTO BasicAnimal VALUES (2536, 20), (7, 1), (8, 1);
            INSERT INTO AnimalDaily VALUES (100, 1), (101, 20), (102, NULL);
            INSERT INTO ev VALUES (1, 2536, 100), (2, 7, 101), (3, 8, 102);
        """)
        # Sin la rama de los dados de baja, que usa TOP (SQL Server) y acá no hace falta.
        solo_hoy = lambda col, herd: f"{col} IN (SELECT b.OID FROM BasicAnimal b JOIN AnimalGroup g ON g.OID = b.[Group] AND g.Herd = 1)"
        with mock.patch.object(rebano, "filtro_del_animal", solo_hoy):
            filtro = rebano.filtro_del_evento("ae", [1])
        self.assertEqual([f[0] for f in con.execute(f"SELECT ae.OID FROM ev ae WHERE {filtro} ORDER BY 1")], [1, 3])
        self.assertIn(rebano.filtro_del_evento("ae", 1), rr.sql_eventos_repro("2026-12-03", "2026-12-17", herd=1))
        self.assertIn(rebano.filtro_del_evento("a", 1), rr.sql_eventos_salud("2026-12-03", "2026-12-17", herd=1))

    def test_el_rebano_filtra_cada_consulta(self):
        for sql in (rr.sql_eventos_repro("2026-12-03", "2026-12-17", herd=2), rr.sql_eventos_salud("2026-12-03", "2026-12-17", herd=2),
                    rr.sql_en_retiro("2026-12-17", herd=2)):
            self.assertIn("= 2", sql)


class TestPeriodo(unittest.TestCase):
    def test_nunca_cuenta_hoy(self):
        self.assertEqual(P["ultimo_dia"], datetime.date(2026, 12, 16))
        self.assertEqual(P["desde"], datetime.date(2026, 12, 10))
        self.assertEqual(P["anterior_desde"], datetime.date(2026, 12, 3))

    def test_limites(self):
        for malo in (0, 32, "x"):
            with self.assertRaises(ValueError):
                rr.periodo(HOY, malo)

    def test_fecha_con_dia_de_la_semana(self):
        self.assertEqual(rr.fecha_corta("2026-12-14"), "lun 14/12")


class TestRepro(unittest.TestCase):
    def armar(self, filas):
        return rr.armar(lectura(C_REPRO, filas), lectura(C_SALUD, []), lectura(C_RETIRO, []), P)["repro"]

    def test_cuenta_el_periodo_y_el_anterior_por_separado(self):
        x = self.armar([("inseminacion", 11, dia(2), "Servicio N°1", "Toro A", "Ana"),
                        ("inseminacion", 12, dia(3), "Servicio N°2", "Toro A", "Luis"),
                        ("inseminacion", 13, dia(9), "Servicio N°1", "Toro B", "Ana"),     # período anterior
                        ("inseminacion", 14, dia(20), "Servicio N°1", "Toro B", "Ana")])   # muy anterior: no cuenta
        i = x["inseminaciones"]
        self.assertEqual((i["n"], i["prev"], i["var"], i["primer_servicio"]), (2, 1, "+1", 1))
        self.assertEqual(i["por_toro"], [{"nombre": "Toro A", "n": 2}])
        self.assertEqual({t["nombre"] for t in i["por_inseminador"]}, {"Ana", "Luis"})

    def test_el_dia_de_hoy_no_cuenta(self):
        x = self.armar([("celo", 5, dia(0), "Celo", None, None), ("celo", 6, dia(1), "Celo", None, None)])
        self.assertEqual(x["celos"]["n"], 1)

    def test_primer_servicio_no_confunde_el_11_con_el_1(self):
        x = self.armar([("inseminacion", 1, dia(2), "Servicio N°11", None, None)])
        self.assertEqual(x["inseminaciones"]["primer_servicio"], 0)

    def test_sin_toro_ni_inseminador_se_dice(self):
        i = self.armar([("inseminacion", 1, dia(2), "Servicio N°1", None, None)])["inseminaciones"]
        self.assertEqual(i["por_toro"][0]["nombre"], "Sin toro cargado")
        self.assertEqual(i["por_inseminador"][0]["nombre"], "Sin inseminador cargado")

    def test_diagnosticos(self):
        x = self.armar([("diagnostico", 1, dia(2), "Positivo", None, None), ("diagnostico", 2, dia(2), "Positivo", None, None),
                        ("diagnostico", 3, dia(3), "Negativo", None, None), ("diagnostico", 4, dia(3), "Sin resultado", None, None),
                        ("diagnostico", 5, dia(9), "Positivo", None, None), ("diagnostico", 6, dia(9), "Negativo", None, None)])
        d = x["diagnosticos"]
        self.assertEqual((d["n"], d["positivos"], d["negativos"], d["sin_resultado"]), (4, 2, 1, 1))
        self.assertEqual(d["pct_positivo"], 66.7)
        self.assertEqual(d["pct_positivo_prev"], 50.0)
        self.assertEqual(d["vacas_negativas"], [3])

    def test_sin_resultados_no_hay_porcentaje(self):
        d = self.armar([("diagnostico", 4, dia(3), "Sin resultado", None, None)])["diagnosticos"]
        self.assertIsNone(d["pct_positivo"])

    def test_partos_abortos_secados(self):
        x = self.armar([("parto", 1, dia(2), "Parto", None, None), ("aborto", 2, dia(2), "Aborto", None, None),
                        ("secado", 3, dia(4), "Secado", None, None), ("secado", 4, dia(5), "Secado", None, None)])
        self.assertEqual((x["partos"]["n"], x["abortos"]["n"], x["secados"]["n"]), (1, 1, 2))
        self.assertEqual(x["abortos"]["vacas"], [2])

    def test_un_periodo_vacio_da_ceros_no_none(self):
        x = self.armar([])
        self.assertEqual(x["inseminaciones"]["n"], 0)
        self.assertEqual(x["inseminaciones"]["var"], "igual")


class TestSalud(unittest.TestCase):
    def armar(self, filas, retiro=()):
        return rr.armar(lectura(C_REPRO, []), lectura(C_SALUD, filas), lectura(C_RETIRO, retiro), P)["salud"]

    def test_casos_por_diagnostico_y_vacas_repetidas(self):
        x = self.armar([(1, dia(2), "Mastitis", "Cefalexina", None), (1, dia(4), "Mastitis", "Cefalexina", None),
                        (2, dia(3), "Cojera", None, None), (3, dia(10), "Mastitis", None, None)])
        self.assertEqual((x["casos"]["n"], x["casos"]["prev"], x["casos"]["vacas"]), (3, 1, 2))
        self.assertEqual(x["por_diagnostico"][0], {"nombre": "Mastitis", "n": 2, "prev": 1, "var": "+1"})
        self.assertEqual(x["vacas_repetidas"], [{"rp": 1, "casos": 2, "diagnosticos": ["Mastitis"]}])
        self.assertEqual(x["por_tratamiento"], [{"nombre": "Cefalexina", "n": 2}])

    def test_leche_en_retiro(self):
        x = self.armar([], retiro=[(7, "2026-12-20", "Mastitis")])
        self.assertEqual(x["en_retiro"], [{"rp": 7, "hasta": "2026-12-20", "diagnostico": "Mastitis"}])

    def test_diagnostico_vacio_se_nombra(self):
        x = self.armar([(1, dia(2), None, None, None)])
        self.assertEqual(x["por_diagnostico"][0]["nombre"], "Sin diagnóstico")


class TestPartesQueFallan(unittest.TestCase):
    def test_una_parte_sin_leer_queda_en_none_y_se_avisa(self):
        r = rr.armar(None, lectura(C_SALUD, []), None, P)
        self.assertIsNone(r["repro"])
        self.assertIsNotNone(r["salud"])
        self.assertIsNone(r["salud"]["en_retiro"])
        self.assertEqual(len(r["avisos"]), 2)

    def test_truncado_se_avisa(self):
        r = rr.armar(lectura(C_REPRO, [], truncated=True), lectura(C_SALUD, []), lectura(C_RETIRO, []), P)
        self.assertTrue(any("incompletas" in a for a in r["avisos"]))


class TestTextos(unittest.TestCase):
    def reporte(self, n=1):
        repro = [("inseminacion", i, dia(2), "Servicio N°1", "Toro A", "Ana") for i in range(n)]
        repro += [("diagnostico", 100 + i, dia(3), "Positivo" if i % 2 else "Negativo", None, None) for i in range(n)]
        salud = [(200 + i, dia(2), "Mastitis", "Cefalexina", None) for i in range(n)]
        return rr.armar(lectura(C_REPRO, repro), lectura(C_SALUD, salud), lectura(C_RETIRO, [(7, "2026-12-20", "Mastitis")]), P)

    def test_texto_tiene_las_dos_secciones_y_las_fechas_con_dia(self):
        t = rr.texto(self.reporte(), "La Ponderosa")
        self.assertIn("Reporte semanal reproductivo y de salud — La Ponderosa", t)
        self.assertIn("jue 10/12 al mié 16/12", t)
        self.assertIn("*Reproducción*", t)
        self.assertIn("*Salud*", t)
        self.assertIn("Toro A 1", t)
        self.assertIn("hasta dom 20/12", t)

    def test_el_texto_entra_en_un_mensaje_de_whatsapp(self):
        t = rr.texto(self.reporte(300), "La Ponderosa")
        self.assertLessEqual(len(t), rr.TEXTO_MAX)
        corto = rr.texto(self.reporte(300), "La Ponderosa", limite=500)
        self.assertLessEqual(len(corto), 500)
        self.assertIn("Detalle completo en LactIA", corto)
        self.assertNotIn("   Toros", corto)

    def test_el_html_escapa_y_tiene_las_secciones(self):
        r = self.reporte()
        r["avisos"].append("<script>alert(1)</script>")
        h = rr.html(r, "La <b>Ponderosa</b>")
        self.assertNotIn("<script>", h)
        self.assertNotIn("<b>Ponderosa", h)
        self.assertIn("Reproducción", h)
        self.assertIn("Salud", h)

    def test_asunto(self):
        self.assertIn("Reporte semanal", rr.asunto(self.reporte(), "La Ponderosa"))
        r = rr.armar(lectura(C_REPRO, []), lectura(C_SALUD, []), lectura(C_RETIRO, []), rr.periodo(HOY, 1))
        self.assertIn("Reporte diario", rr.asunto(r, "X"))
        self.assertIn("mié 16/12", rr.texto(r, "X"))


if __name__ == "__main__":
    unittest.main()
