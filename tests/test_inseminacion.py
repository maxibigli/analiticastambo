# -*- coding: utf-8 -*-
"""Eficacia de inseminación: el resultado de cada servicio, el ajuste por tipo de vaca y cuándo se afirma algo."""
import datetime
import random
import unittest

import db
import inseminacion as ins

HASTA = "2026-12-01"
COLS = ["rp", "fecha", "lact", "nro", "deo", "dias_a_siguiente", "prenez", "negativo", "inseminador", "toro", "toro_id",
        "empresa", "sexado"]


def fila(rp, dias_atras, lact=2, nro=1, deo=90, sig=None, prenez=0, negativo=0, quien="Ana", toro="Toro A", empresa=None):
    f = (datetime.date.fromisoformat(HASTA) - datetime.timedelta(days=dias_atras)).isoformat()
    return (rp, f, lact, nro, deo, sig, prenez, negativo, quien, toro, toro, empresa, None)


def analizar(filas, opcionales=None):
    return ins.analizar(COLS, filas, "2025-01-01", HASTA, opcionales)


class TestResultado(unittest.TestCase):
    def test_prenez_manda(self):
        self.assertEqual(ins.resultado(1, 1, 10, 200), "si")

    def test_negativo_o_retorno_es_no(self):
        self.assertEqual(ins.resultado(0, 1, None, 200), "no")
        self.assertEqual(ins.resultado(0, 0, 21, 200), "no")

    def test_cualquier_servicio_posterior_de_la_lactancia_cierra_al_que_no_tiene_chequeo(self):
        """Como la clase «Abierta» de DelPro: no importa cuántos días después."""
        self.assertEqual(ins.resultado(0, 0, 1, 200), "no")
        self.assertEqual(ins.resultado(0, 0, 150, 200), "no")
        self.assertEqual(ins.resultado(0, 0, 21, 200, sin_retorno=1), "sin")
        self.assertEqual(ins.resultado(0, 1, 21, 200, sin_retorno=1), "no")

    def test_reciente_sin_resultado_esta_pendiente_y_viejo_sin_diagnostico(self):
        self.assertEqual(ins.resultado(0, 0, None, 20), "pendiente")
        self.assertEqual(ins.resultado(0, 0, None, 200), "sin")


class TestWilson(unittest.TestCase):
    def test_intervalo(self):
        lo, hi = ins.wilson(50, 100)
        self.assertAlmostEqual(lo, 40.4, 1)
        self.assertAlmostEqual(hi, 59.6, 1)

    def test_sin_casos(self):
        self.assertEqual(ins.wilson(0, 0), (None, None))


def rebano_simulado(semilla=1):
    """200 servicios por cada inseminador; vacas fáciles (1.er servicio) y difíciles (3.º o más). La tasa verdadera depende
    solo del tipo de vaca: 60 % y 25 %. Ana inseminó casi todo fácil, Beto casi todo difícil: Beto parece peor sin serlo."""
    r = random.Random(semilla)
    filas, n = [], 0
    for quien, p_facil in (("Ana", 0.85), ("Beto", 0.15), ("Cris", 0.5)):
        for _ in range(200):
            facil = r.random() < p_facil
            tasa = 0.60 if facil else 0.25
            pre = 1 if r.random() < tasa else 0
            n += 1
            filas.append(fila(n, 100 + n % 200, nro=1 if facil else 3, prenez=pre, sig=None if pre else 22, quien=quien))
    return filas


class TestAjuste(unittest.TestCase):
    def setUp(self):
        self.res = analizar(rebano_simulado())
        self.por = {f["clave"]: f for f in self.res["dimensiones"]["inseminador"]}

    def test_la_tasa_cruda_engaña_y_la_ajustada_no(self):
        # Sin ajustar Ana saca mucho más que Beto; ajustadas las dos quedan cerca de la del tambo.
        self.assertGreater(self.por["Ana"]["cr"] - self.por["Beto"]["cr"], 15)
        self.assertLess(abs(self.por["Ana"]["cr_aj"] - self.por["Beto"]["cr_aj"]), 9)
        self.assertEqual(self.por["Beto"]["senal"], "igual")
        self.assertEqual(self.por["Ana"]["senal"], "igual")

    def test_el_tipo_de_vaca_que_le_toco_se_ve(self):
        self.assertGreater(self.por["Ana"]["primeros_pct"], self.por["Beto"]["primeros_pct"] + 40)

    def test_las_observadas_sobre_esperadas_suman_cerca_de_uno(self):
        for f in self.por.values():
            self.assertAlmostEqual(f["o_e"], 1.0, delta=0.2)

    def test_un_inseminador_realmente_peor_se_marca(self):
        filas = rebano_simulado()
        r = random.Random(7)
        extra = []
        for i in range(300):                       # Dani: la misma mezcla de vacas pero con 10 % de preñez
            extra.append(fila(5000 + i, 100 + i % 200, nro=1, prenez=1 if r.random() < 0.10 else 0, sig=22, quien="Dani"))
        por = {f["clave"]: f for f in analizar(filas + extra)["dimensiones"]["inseminador"]}
        self.assertEqual(por["Dani"]["senal"], "peor")
        self.assertLess(por["Dani"]["z"], -ins.Z)

    def test_pocos_servicios_no_se_juzgan(self):
        filas = rebano_simulado() + [fila(9000 + i, 100, nro=1, prenez=0, sig=22, quien="Nuevo") for i in range(10)]
        por = {f["clave"]: f for f in analizar(filas)["dimensiones"]["inseminador"]}
        self.assertEqual(por["Nuevo"]["senal"], "pocos")


class TestCruzado(unittest.TestCase):
    def test_un_toro_no_paga_por_el_inseminador_malo(self):
        """Malo inseminó solo con el toro X y rinde mal; el toro X es igual de bueno que los demás: ajustado, no sale «peor»."""
        r = random.Random(3)
        filas, n = [], 0
        for quien, toro, p in (("Bueno", "Y", 0.5), ("Bueno", "Z", 0.5), ("Malo", "X", 0.30)):
            for _ in range(250):
                n += 1
                pre = 1 if r.random() < p else 0
                filas.append(fila(n, 100 + n % 200, nro=1, prenez=pre, sig=None if pre else 22, quien=quien, toro=toro))
        res = analizar(filas)
        toros = {f["clave"]: f for f in res["dimensiones"]["toro"]}
        crudo_x = toros["X"]["cr"]
        self.assertLess(crudo_x, 36)
        self.assertGreater(toros["X"]["cr_aj"], crudo_x + 3)      # el ajuste le devuelve parte de lo que le restó el inseminador


class TestDimensiones(unittest.TestCase):
    def test_sin_empresa_se_dice(self):
        res = analizar(rebano_simulado(), {"empresa": None, "sexado": None})
        self.assertIsNone(res["dimensiones"]["empresa"])
        self.assertTrue(any("empresa" in a for a in res["avisos"]))

    def test_con_empresa(self):
        filas = [fila(i, 100 + i, prenez=i % 2, sig=None if i % 2 else 22, empresa="Genex" if i % 3 else "Semex") for i in range(1, 120)]
        res = analizar(filas, {"empresa": ("Supplier", "nvarchar"), "sexado": None})
        self.assertEqual({f["clave"] for f in res["dimensiones"]["empresa"]}, {"Genex", "Semex"})

    def test_sin_inseminador_cargado_avisa(self):
        filas = [fila(i, 100 + i, quien=None) for i in range(1, 40)]
        self.assertTrue(any("inseminador" in a for a in analizar(filas)["avisos"]))

    def test_sin_servicios(self):
        res = analizar([])
        self.assertEqual(res["tambo"]["servicios"], 0)
        self.assertTrue(res["avisos"])

    def test_los_servicios_futuros_no_entran(self):
        self.assertEqual(analizar([fila(1, -10)])["tambo"]["servicios"], 0)

    def test_clases_y_bandas(self):
        self.assertEqual(ins._clase(0), ins.CLASES[0])
        self.assertEqual(ins._clase(1), ins.CLASES[1])
        self.assertEqual(ins._clase(4), ins.CLASES[2])
        self.assertEqual(ins._banda(59), "menos de 60")
        self.assertEqual(ins._banda(60), "60 a 89")
        self.assertEqual(ins._banda(None), ins.SIN_DATO)
        self.assertEqual(ins._estacion(1), "Verano")
        self.assertEqual(ins._estacion(7), "Invierno")


class TestDetalle(unittest.TestCase):
    def test_desglose_contra_el_tambo(self):
        filas = rebano_simulado()
        d = ins.detalle(COLS, filas, HASTA, "inseminador", "Beto")
        self.assertEqual(d["servicios"], 200)
        clases = {f["clave"]: f for f in d["desgloses"]["servicio"]}
        self.assertIn("3.º o más", clases)
        # En los difíciles Beto rinde como el tambo: su diferencia es chica y no se marca
        self.assertLess(abs(clases["3.º o más"]["cr"] - clases["3.º o más"]["cr_tambo"]), 12)

    def test_dimension_invalida(self):
        with self.assertRaises(ValueError):
            ins.detalle(COLS, [], HASTA, "mes", "2026-01")


class TestConsulta(unittest.TestCase):
    def test_pasa_el_validador_de_solo_lectura(self):
        for opc in (None, {"empresa": ("Supplier", "nvarchar"), "sexado": ("IsSexed", "bit")},
                    {"empresa": ("Company", "int"), "sexado": None}):
            sql = ins.sql_servicios("2025-01-01", HASTA, 1, opc)
            db.validate_sql(sql)
        db.validate_sql(ins.SQL_COLUMNAS_SEMEN)

    def test_sale_del_historial_sin_la_monta_natural(self):
        sql = ins.sql_servicios("2025-01-01", HASTA, 1)
        self.assertIn("FROM HistoryAnimalReproductionInfo", sql)
        self.assertIn("COALESCE(ev.monta, 0) = 0", sql)
        self.assertIn("NOT IN (SELECT b_ex.OID FROM BasicAnimal b_ex)", sql)
        self.assertNotIn("NOT IN (SELECT", ins.sql_servicios("2025-01-01", HASTA, 6, borrados=False))

    def test_el_nombre_de_columna_viene_limpio(self):
        with self.assertRaises(ValueError):
            ins.sql_servicios("2025-01-01", HASTA, 1, {"empresa": ("x]; DROP TABLE a;--", "nvarchar"), "sexado": None})

    def test_elige_las_columnas_opcionales(self):
        cols = ["COLUMN_NAME", "DATA_TYPE"]
        elegido = ins.columnas_opcionales(cols, [("SemenName", "nvarchar"), ("Supplier", "nvarchar"), ("IsSexed", "bit")])
        self.assertEqual(elegido["empresa"], ("Supplier", "nvarchar"))
        self.assertEqual(elegido["sexado"], ("IsSexed", "bit"))
        vacio = ins.columnas_opcionales(cols, [("SemenName", "nvarchar")])
        self.assertEqual(vacio, {"empresa": None, "sexado": None})

    def test_la_base_real_trae_la_empresa_en_brandname_y_el_sexado_en_sexed(self):
        """Columnas reales de `Semen` en DelPro (La Ponderosa): BrandName (entero, va a TextLookupItem) y Sexed (bit)."""
        cols = ["COLUMN_NAME", "DATA_TYPE"]
        filas = [("SemenName", "nvarchar"), ("Sexed", "bit"), ("BrandName", "int"), ("Breed", "int")]
        elegido = ins.columnas_opcionales(cols, filas)
        self.assertEqual(elegido["empresa"], ("BrandName", "int"))
        self.assertEqual(elegido["sexado"], ("Sexed", "bit"))
        sql = ins.sql_servicios("2025-01-01", HASTA, 1, elegido)
        self.assertIn("TextLookupItem emp ON emp.OID = smn.[BrandName]", sql)
        db.validate_sql(sql)


if __name__ == "__main__":
    unittest.main()
