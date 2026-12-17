# -*- coding: utf-8 -*-
"""Envío programado del reporte reproductivo y de salud: nunca dos veces, nada tarde, y los errores no se cuentan con la excepción."""
import datetime
import os
import tempfile
import unittest

import reporte_repro_envio as env

LUN_7 = datetime.datetime(2026, 12, 14, 7, 0)       # lunes 14/12/2026


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ruta_vieja = env.RUTA
        env.RUTA = os.path.join(self.tmp.name, "reporte_repro_config.json")
        self.armados, self.enviados = [], []

    def tearDown(self):
        env.RUTA = self.ruta_vieja
        self.tmp.cleanup()

    def armar(self, dias):
        self.armados.append(dias)
        return {"dias": dias}

    def enviar(self, reporte):
        self.enviados.append(reporte)

    def pasada(self, ahora, armar=None, enviar=None):
        return env.pasada(armar or self.armar, enviar or self.enviar, ahora)

    def encender(self, **kw):
        datos = {"activo": True, "dias": [0], "hora": "07:00", "periodo_dias": 7}
        datos.update(kw)
        env.guardar(datos["activo"], datos["dias"], datos["hora"], datos["periodo_dias"])


class TestConfig(Base):
    def test_viene_apagado(self):
        c = env.config()
        self.assertFalse(c["activo"])
        self.assertEqual((c["dias"], c["hora"], c["periodo_dias"]), ([0], "07:00", 7))

    def test_guardar_valida(self):
        for malo in ({"dias": []}, {"dias": [7]}, {"dias": ["x"]}, {"hora": "7:00"}, {"hora": "07:00\n"}, {"hora": "24:00"},
                     {"periodo_dias": 0}, {"periodo_dias": 32}, {"periodo_dias": "x"}):
            with self.assertRaises(env.ConfigError, msg=str(malo)):
                self.encender(**malo)

    def test_activo_solo_con_true(self):
        self.encender(activo="si")
        self.assertFalse(env.config()["activo"])

    def test_un_archivo_roto_vuelve_a_lo_de_fabrica(self):
        with open(env.RUTA, "w", encoding="utf-8") as f:
            f.write("{no es json")
        self.assertFalse(env.config()["activo"])
        with open(env.RUTA, "w", encoding="utf-8") as f:
            f.write('{"activo": true, "dias": [99], "hora": "xx", "periodo_dias": -3}')
        c = env.config()
        self.assertEqual((c["dias"], c["hora"], c["periodo_dias"]), ([0], "07:00", 7))

    def test_proximo(self):
        self.encender()
        self.assertEqual(env.proximo(env.config(), LUN_7 + datetime.timedelta(minutes=1)), LUN_7 + datetime.timedelta(days=7))
        self.assertEqual(env.proximo(env.config(), LUN_7 - datetime.timedelta(hours=1)), LUN_7)
        env.guardar(False, [0], "07:00", 7)
        self.assertIsNone(env.proximo(env.config(), LUN_7))


class TestPasada(Base):
    def test_apagado_no_hace_nada(self):
        self.assertEqual(self.pasada(LUN_7)["estado"], "nada")
        self.assertEqual(self.enviados, [])

    def test_no_sale_antes_de_la_hora_ni_otro_dia(self):
        self.encender()
        self.assertEqual(self.pasada(LUN_7 - datetime.timedelta(minutes=1))["estado"], "nada")
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(days=1))["estado"], "nada")
        self.assertEqual(self.enviados, [])

    def test_sale_una_vez(self):
        self.encender()
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(minutes=2))["estado"], "enviado")
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(minutes=3))["estado"], "nada")
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(hours=2))["estado"], "nada")
        self.assertEqual(self.armados, [7])
        self.assertEqual(len(self.enviados), 1)

    def test_a_la_semana_siguiente_sale_de_nuevo(self):
        self.encender()
        self.pasada(LUN_7)
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(days=7))["estado"], "enviado")
        self.assertEqual(len(self.enviados), 2)

    def test_vencido_hace_mas_de_la_gracia_no_sale_tarde(self):
        self.encender()
        tarde = LUN_7 + datetime.timedelta(minutes=env.GRACIA_MIN + 1)
        self.assertEqual(self.pasada(tarde)["estado"], "omitido")
        self.assertEqual(self.pasada(tarde + datetime.timedelta(minutes=1))["estado"], "nada")
        self.assertEqual(self.enviados, [])
        self.assertEqual(env.config()["ultimo"]["estado"], "omitido")

    def test_reclama_antes_de_mandar(self):
        """Si el proceso muere a mitad del envío, el horario ya está reclamado y no se repite."""
        self.encender()
        visto = {}

        def enviar(reporte):
            visto["ultimo"] = env.config()["ultimo"]

        self.pasada(LUN_7, enviar=enviar)
        self.assertEqual(visto["ultimo"]["estado"], "en curso")

    def test_si_ningun_canal_manda_se_reintenta_y_despues_se_rinde(self):
        self.encender()

        def falla(_):
            raise RuntimeError("token 123:SECRETO")

        r = self.pasada(LUN_7, enviar=falla)
        self.assertEqual(r["estado"], "reintento")
        self.assertNotIn("SECRETO", r["detalle"])
        self.assertNotIn("SECRETO", open(env.RUTA, encoding="utf-8").read())
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(minutes=5), enviar=falla)["estado"], "nada")     # todavía espera
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(minutes=11), enviar=falla)["estado"], "reintento")
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(minutes=22), enviar=falla)["estado"], "fallido")
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(minutes=40), enviar=falla)["estado"], "nada")     # agotado

    def test_un_reintento_que_sale_no_se_repite(self):
        self.encender()

        def falla(_):
            raise RuntimeError("x")

        self.pasada(LUN_7, enviar=falla)
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(minutes=11))["estado"], "enviado")
        self.assertEqual(self.pasada(LUN_7 + datetime.timedelta(minutes=30))["estado"], "nada")
        self.assertEqual(len(self.enviados), 1)

    def test_si_la_base_no_contesta_no_manda_y_reintenta(self):
        self.encender()

        def mal(_):
            raise RuntimeError("Login failed for user X password=abc")

        r = self.pasada(LUN_7, armar=mal)
        self.assertEqual(r["estado"], "reintento")
        self.assertEqual(r["detalle"], env.FRASE_ERROR)
        self.assertEqual(self.enviados, [])

    def test_diario_usa_el_periodo_elegido(self):
        self.encender(dias=list(range(7)), periodo_dias=1)
        self.pasada(LUN_7)
        self.assertEqual(self.armados, [1])

    def test_el_registro_del_ultimo_no_pisa_lo_elegido(self):
        self.encender()
        self.pasada(LUN_7)
        env.guardar(True, [2], "08:30", 3)
        c = env.config()
        self.assertEqual((c["dias"], c["hora"], c["periodo_dias"], c["ultimo"]["estado"]), ([2], "08:30", 3, "enviado"))


if __name__ == "__main__":
    unittest.main()
