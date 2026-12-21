# -*- coding: utf-8 -*-
"""Análisis de Rentabilidad › costo por litro: la cuenta, el equilibrio, lo guardado y las rutas."""
import os
import tempfile
import unittest

import costos_tambo as ct


def _mes(**kw):
    d = ct.datos_de_fabrica()
    d.update(vacas_ordeno=100, vacas_total=120, litros_vaca_dia=25, dias=30, precio_litro=500, silo_kg_ms=10, silo_precio=40,
             balanceado_kg=5, balanceado_precio=300, sueldos=2_000_000, cargas_pct=40, luz=300_000, gasoil=200_000, arriendo=1_000_000,
             mediero_pct=10, venta_carne=500_000)
    d.update(kw)
    return ct.limpiar(d)


class TestCuenta(unittest.TestCase):
    def test_litros_ingreso_y_rubros(self):
        c = ct.calcular(_mes())
        self.assertAlmostEqual(c["litros"], 75000)
        self.assertAlmostEqual(c["ingreso"], 37_500_000)
        self.assertAlmostEqual(c["detalle_alimentacion"]["silo"], 100 * 30 * 10 * 40)
        self.assertAlmostEqual(c["mano_de_obra"], 0.10 * 37_500_000 + 2_000_000 * 1.4)
        self.assertAlmostEqual(c["neto"], c["total"] - 500_000)
        self.assertAlmostEqual(c["costo_litro"], c["neto"] / 75000)
        self.assertAlmostEqual(c["queda_litro"], 500 - c["costo_litro"])

    def test_equilibrio_da_resultado_cero(self):
        d = _mes()
        pe = ct.calcular(d)["precio_equilibrio"]
        self.assertAlmostEqual(ct.calcular({**d, "precio_litro": pe})["resultado"], 0, places=4)

    def test_equilibrio_con_mediero_que_cobra_carne(self):
        d = _mes(mediero_carne=True)
        pe = ct.calcular(d)["precio_equilibrio"]
        self.assertAlmostEqual(ct.calcular({**d, "precio_litro": pe})["resultado"], 0, places=4)

    def test_litros_para_empatar_da_resultado_cero(self):
        for mixer in (0, 80):
            d = _mes(alim_mixer_litro=mixer)
            lpd = ct.calcular(d)["litros_equilibrio_vaca_dia"]
            self.assertAlmostEqual(ct.calcular({**d, "litros_vaca_dia": lpd})["resultado"], 0, places=3)

    def test_mixer_reemplaza_silo_y_balanceado(self):
        c = ct.calcular(_mes(alim_mixer_litro=100))
        det = c["detalle_alimentacion"]
        self.assertEqual((det["silo"], det["balanceado"]), (0, 0))
        self.assertAlmostEqual(det["mixer"], 7_500_000)
        self.assertEqual(c["rubros"][0]["origen"], "mixer")
        self.assertEqual(ct.calcular(_mes())["rubros"][0]["origen"], "cargado")

    def test_amortizacion(self):
        c = ct.calcular(_mes(bienes=[{"nombre": "Tanque", "valor": 12_000_000, "anios": 10, "residual_pct": 20}]))
        self.assertAlmostEqual(c["amortizaciones"], 12_000_000 * 0.8 / 10 / 12)

    def test_sin_datos_no_inventa(self):
        c = ct.calcular(ct.datos_de_fabrica())
        self.assertFalse(c["completo"])
        self.assertIn("vacas", c["falta"])
        self.assertIsNone(c["precio_equilibrio"])

    def test_sin_precio_dice_que_falta(self):
        c = ct.calcular(_mes(precio_litro=0))
        self.assertFalse(c["completo"])
        self.assertIn("precio", c["falta"])

    def test_escenarios(self):
        e = {x["pct"]: x for x in ct.calcular(_mes())["escenarios"]}
        self.assertAlmostEqual(e[0]["queda_litro"], ct.calcular(_mes())["queda_litro"])
        self.assertGreater(e[10]["resultado"], e[-10]["resultado"])


class TestValidar(unittest.TestCase):
    def test_rechaza_negativos_texto_y_mes(self):
        for malo in ({"luz": -1}, {"luz": "abc"}, {"luz": True}, {"dias": 0}, {"bienes": [{"valor": 1, "anios": 200}]}):
            with self.assertRaises(ValueError):
                ct.limpiar(malo)
        with self.assertRaises(ValueError):
            ct.mes_valido("2026-13")
        self.assertEqual(ct.limpiar({"luz": "1,5"})["luz"], 1.5)


class TestGuardado(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.viejo, ct.RUTA = ct.RUTA, os.path.join(self.dir.name, "c.json")

    def tearDown(self):
        ct.RUTA = self.viejo
        self.dir.cleanup()

    def test_guardar_leer_borrar_y_mes_nuevo_copia_sin_precio(self):
        ct.guardar("t", "2026-10", _mes(alim_mixer_litro=90))
        self.assertTrue(ct.mes_de("t", "2026-10")["guardado"])
        n = ct.mes_de("t", "2026-11")
        self.assertEqual(n["copiado_de"], "2026-10")
        self.assertEqual((n["datos"]["precio_litro"], n["datos"]["alim_mixer_litro"], n["datos"]["venta_carne"]), (0, 0, 0))
        self.assertEqual(n["datos"]["sueldos"], 2_000_000)
        self.assertIsNone(ct.mes_de("t", "2026-09")["copiado_de"])
        self.assertEqual(ct.meses_guardados("otro"), {})
        self.assertTrue(ct.borrar("t", "2026-10"))
        self.assertFalse(ct.borrar("t", "2026-10"))

    def test_tablero_pondera_por_litros(self):
        ct.guardar("t", "2026-09", _mes())
        ct.guardar("t", "2026-10", _mes(litros_vaca_dia=20))
        ct.guardar("t", "2026-11", ct.datos_de_fabrica())
        t = ct.tablero("t")
        self.assertEqual(t["anual"]["meses"], 2)
        a, b = (ct.calcular(_mes()), ct.calcular(_mes(litros_vaca_dia=20)))
        esperado = (a["costo_litro"] * a["litros"] + b["costo_litro"] * b["litros"]) / (a["litros"] + b["litros"])
        self.assertAlmostEqual(t["anual"]["costo_litro"], esperado)

    def test_archivo_roto_no_tira(self):
        with open(ct.RUTA, "w") as f:
            f.write("{no es json")
        self.assertEqual(ct.meses_guardados("t"), {})


if __name__ == "__main__":
    unittest.main()
