"""Score corporal, etapa 1: el cruce de las fotos de la Jetson con lo que midió la cámara de condición corporal de DelPro.

Sin base de DelPro: lo que DelPro contestaría se inyecta (`delpro=`). La base de eventos va a una carpeta temporal.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_bcs -v
"""
import datetime
import os
import tempfile
import unittest
from unittest import mock

import db
import ia_bcs
import ia_eventos

TAMBO = "ponderosa"
AHORA = datetime.datetime(2026, 12, 15, 12, 0, 0)
D = datetime.date


def hace(**kw) -> str:
    return (AHORA - datetime.timedelta(**kw)).isoformat(timespec="seconds")


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "ia_eventos.db")
        self.n = 0
        self.pedidos = []

    def foto(self, animal=None, **kw):
        self.n += 1
        e = {"id": f"f{self.n}", "analitica": "score_corporal", "momento": hace(hours=2), "animal": animal,
             "clip": f"2026-12-15/{self.n:06d}-ab12.jpg", "camara": "Puerta", "datos": {"captura": True}}
        e.update(kw)
        return e

    def cargar(self, *eventos):
        r = ia_eventos.recibir(TAMBO, {"version": 1, "eventos": list(eventos)}, {"score_corporal"}, ahora=AHORA, ruta=self.ruta)
        self.assertEqual(r["rechazados"], [])

    def delpro(self, tabla):
        def leer(tambo, vacas, desde, hasta):
            self.pedidos.append((tambo, set(vacas), desde, hasta))
            return {v: list(p) for v, p in tabla.items() if v in vacas}
        return leer

    def resumen(self, tabla, **kw):
        return ia_bcs.resumen(TAMBO, ahora=AHORA, ruta=self.ruta, delpro=self.delpro(tabla), **kw)


class ElMasCercano(unittest.TestCase):
    P = [(D(2026, 12, 10), 3.0), (D(2026, 12, 14), 3.25), (D(2026, 12, 20), 3.5)]

    def test_el_mas_cercano_dentro_de_la_tolerancia(self):
        self.assertEqual(ia_bcs.el_mas_cercano(self.P, D(2026, 12, 15), 3), (D(2026, 12, 14), 3.25))
        self.assertEqual(ia_bcs.el_mas_cercano(self.P, D(2026, 12, 11), 3), (D(2026, 12, 10), 3.0))

    def test_fuera_de_la_tolerancia_no_hay(self):
        self.assertIsNone(ia_bcs.el_mas_cercano(self.P, D(2026, 12, 17), 1))
        self.assertIsNone(ia_bcs.el_mas_cercano([], D(2026, 12, 17), 5))

    def test_a_igual_distancia_gana_el_anterior(self):
        self.assertEqual(ia_bcs.el_mas_cercano([(D(2026, 12, 12), 3.0), (D(2026, 12, 14), 4.0)], D(2026, 12, 13), 2), (D(2026, 12, 12), 3.0))

    def test_tolerancia_cero_es_el_mismo_dia(self):
        self.assertEqual(ia_bcs.el_mas_cercano(self.P, D(2026, 12, 14), 0), (D(2026, 12, 14), 3.25))
        self.assertIsNone(ia_bcs.el_mas_cercano(self.P, D(2026, 12, 15), 0))


class ElResumen(Base):
    def test_sin_fotos(self):
        r = self.resumen({})
        self.assertEqual((r["fotos"], r["identificadas"], r["con_puntaje_delpro"], r["por_dia"], r["ultima"]), (0, 0, 0, [], None))
        self.assertEqual(self.pedidos, [])                       # sin vacas identificadas no se le pregunta nada a DelPro

    def test_cuenta_fotos_identificadas_y_con_puntaje(self):
        self.cargar(self.foto(1234), self.foto(1234, momento=hace(hours=3)), self.foto(77), self.foto(None), self.foto(5))
        r = self.resumen({1234: [(D(2026, 12, 14), 3.25)], 77: [(D(2026, 12, 1), 2.5)]})
        self.assertEqual((r["fotos"], r["identificadas"], r["sin_identificar"]), (5, 4, 1))
        self.assertEqual((r["con_puntaje_delpro"], r["vacas"], r["vacas_con_puntaje_delpro"]), (2, 3, 1))     # la 77 está a 14 días: fuera
        self.assertEqual(r["por_dia"], [{"fecha": "2026-12-15", "fotos": 5, "identificadas": 4, "con_puntaje": 2}])
        self.assertEqual(r["puntuadas_por_el_modelo"], 0)

    def test_a_delpro_se_le_pide_solo_lo_que_hace_falta(self):
        self.cargar(self.foto(1234), self.foto(1234), self.foto(77))
        self.resumen({}, tolerancia=2)
        tambo, vacas, desde, hasta = self.pedidos[0]
        self.assertEqual((tambo, vacas), (TAMBO, {1234, 77}))
        self.assertEqual(hasta, D(2026, 12, 17))                 # hoy + tolerancia
        self.assertLessEqual(desde, D(2026, 12, 8))

    def test_una_foto_vieja_queda_afuera_de_la_ventana(self):
        self.cargar(self.foto(1, momento=hace(days=20)), self.foto(2))
        self.assertEqual(self.resumen({}, dias=7)["fotos"], 1)
        self.assertEqual(self.resumen({}, dias=30)["fotos"], 2)

    def test_si_delpro_no_contesta_las_fotos_se_cuentan_igual_y_se_dice(self):
        self.cargar(self.foto(1234))

        def falla(*a):
            raise ia_bcs.DelProError("sin cámara")
        r = ia_bcs.resumen(TAMBO, ahora=AHORA, ruta=self.ruta, delpro=falla)
        self.assertEqual((r["fotos"], r["identificadas"], r["con_puntaje_delpro"], r["problema"]), (1, 1, 0, "sin cámara"))

    def test_los_limites_de_dias_y_tolerancia_se_recortan(self):
        r = self.resumen({}, dias=10_000, tolerancia=10_000)
        self.assertEqual((r["dias"], r["tolerancia_dias"]), (ia_bcs.DIAS_MAX, ia_bcs.TOLERANCIA_MAX))


class LaPlanilla(Base):
    def test_una_fila_por_foto_de_la_mas_vieja_a_la_mas_nueva(self):
        self.cargar(self.foto(1234, momento=hace(hours=1)), self.foto(None, momento=hace(hours=5)))
        columnas, filas, problema = ia_bcs.planilla(TAMBO, ahora=AHORA, ruta=self.ruta, delpro=self.delpro({1234: [(D(2026, 12, 13), 3.5)]}))
        self.assertEqual(columnas, ia_bcs.COLUMNAS)
        self.assertIsNone(problema)
        self.assertEqual([f["vaca"] for f in filas], ["", 1234])
        f = filas[1]
        self.assertEqual((f["puntaje_delpro"], f["fecha_puntaje_delpro"], f["dias_de_diferencia"]), (3.5, "2026-12-13", -2))
        self.assertEqual((f["puntaje_manual"], f["puntaje_modelo"], f["identificada_por"], f["camara"]), ("", "", "equipo", "Puerta"))
        self.assertTrue(f["foto"].endswith(".jpg"))
        self.assertEqual(filas[0]["puntaje_delpro"], "")

    def test_una_foto_sin_vaca_no_lleva_puntaje(self):
        self.cargar(self.foto(None))
        _, filas, _ = ia_bcs.planilla(TAMBO, ahora=AHORA, ruta=self.ruta, delpro=self.delpro({}))
        self.assertEqual((filas[0]["vaca"], filas[0]["identificada_por"], filas[0]["puntaje_delpro"]), ("", "", ""))


class LaConsultaAlDelPro(unittest.TestCase):
    def consultar(self, filas=(), error=None):
        with mock.patch.object(db, "run_query", side_effect=error, return_value={"rows": [list(f) for f in filas]}) as q:
            try:
                return ia_bcs.puntajes_de_delpro(TAMBO, [1234, 77, 1234], D(2026, 12, 1), D(2026, 12, 15)), q
            except ia_bcs.DelProError as exc:
                return exc, q

    def test_es_un_select_con_las_vacas_como_numeros_y_filtra_por_rebano(self):
        _, q = self.consultar()
        sql = q.call_args.args[0]
        self.assertTrue(sql.lstrip().upper().startswith("SELECT"))
        self.assertIn("IN (77, 1234)", sql)
        self.assertIn("BcsDailyData", sql)
        self.assertIn("2026-12-16 00:00:00", sql)                # el día de «hasta» entra entero
        self.assertEqual(q.call_args.kwargs["tambo"], TAMBO)
        for prohibido in ("INSERT", "UPDATE", "DELETE", "DROP", ";"):
            self.assertNotIn(prohibido, sql.upper())

    def test_arma_los_puntajes_por_vaca_y_se_salta_lo_raro(self):
        r, _ = self.consultar([(1234, "2026-12-10", 3.25), (1234, "2026-12-12", 3.5), (77, "no es fecha", 3.0), (77, "2026-12-11", None)])
        self.assertEqual(r, {1234: [(D(2026, 12, 10), 3.25), (D(2026, 12, 12), 3.5)]})

    def test_sin_la_tabla_dice_que_no_hay_camara(self):
        exc, _ = self.consultar(error=db.TablaNoDisponibleError("BcsDailyData"))
        self.assertIsInstance(exc, ia_bcs.DelProError)
        self.assertIn("cámara de condición corporal", str(exc))

    def test_otro_error_no_filtra_el_texto_de_la_base(self):
        exc, _ = self.consultar(error=RuntimeError("Login failed for user 'x' en 10.0.0.5"))
        self.assertIsInstance(exc, ia_bcs.DelProError)
        self.assertNotIn("10.0.0.5", str(exc))


if __name__ == "__main__":
    unittest.main()
