# -*- coding: utf-8 -*-
"""Tareas pendientes: «Celos sin inseminar» y «Renguera para revisar».

Las dos se cierran solas leyendo DelPro: nadie carga acá que atendió a la vaca. Sin base real: las consultas solo pasan el validador de
solo lectura y la tarjeta de renguera se arma con pasadas de mentira y lo que «DelPro» tendría en el caché.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_tareas_renguera -v
"""
import datetime
import time
import unittest
from unittest import mock

import app
import db
import tareas
from tests.test_ia_api import Base, TAMBO, hace


def podal(*filas):
    return {"columns": ["vaca", "fecha", "diagnostico"], "rows": [list(f) for f in filas]}


def a_revisar(vaca, marcada, marcadas=2, maximo=4.0, ultimo=3.5):
    return {"vaca": vaca, "pasadas": marcadas, "marcadas": marcadas, "maximo": maximo, "ultimo": ultimo,
            "ultima_vez": marcada, "ultima_marcada": marcada}


class LasConsultas(unittest.TestCase):
    def test_pasan_el_validador_de_solo_lectura(self):
        db.validate_sql(tareas.SQL_PODAL_RECIENTE)
        db.validate_sql(tareas.TAREAS["celo_sin_inseminar"]["sql"])

    def test_la_de_celo_mira_solo_los_ultimos_dias_y_deja_afuera_preñadas_e_inseminadas(self):
        sql = tareas.TAREAS["celo_sin_inseminar"]["sql"]
        self.assertIn(f"DATEADD(day, -{tareas.CELO_DIAS}, GETDATE())", sql)
        self.assertIn("IsPregnant", sql)
        self.assertIn("NOT EXISTS", sql)
        self.assertIn("EventInsemination", sql)
        self.assertIn("ExitDate IS NULL", sql)

    def test_la_de_pata_usa_las_mismas_enfermedades_que_el_merito(self):
        for patron in ("renga%", "dermatitis digital%", "desvasado correctivo%"):
            self.assertIn(patron, tareas.SQL_PODAL_RECIENTE)
        self.assertNotIn("mastitis", tareas.SQL_PODAL_RECIENTE.lower())


class ArmarRenguera(unittest.TestCase):
    def test_sin_tratamiento_queda_pendiente_y_dice_cuando_la_marcaron(self):
        r = tareas.armar_renguera([a_revisar(10, "2026-12-16T08:30:00")], podal())
        self.assertEqual(r["atendidas"], [])
        self.assertFalse(r["sin_delpro"])
        self.assertEqual(r["rows"], [[10, 2, 4.0, "mié 16/12 08:30", 3.5]])
        self.assertEqual(r["columns"], tareas.COLUMNAS_RENGUERA)

    def test_un_tratamiento_de_pata_desde_su_ultima_marca_la_saca_de_la_lista(self):
        r = tareas.armar_renguera([a_revisar(10, "2026-12-16T08:30:00")], podal((10, "2026-12-16", "Dermatitis digital")))
        self.assertEqual(r["rows"], [])
        self.assertEqual(r["atendidas"], [{"vaca": 10, "fecha": "2026-12-16", "diagnostico": "Dermatitis digital"}])

    def test_un_tratamiento_anterior_a_su_ultima_marca_no_cuenta(self):
        r = tareas.armar_renguera([a_revisar(10, "2026-12-16T08:30:00")], podal((10, "2026-12-12", "Renguera")))
        self.assertEqual([f[0] for f in r["rows"]], [10])
        self.assertEqual(r["atendidas"], [])

    def test_vale_el_tratamiento_mas_nuevo_de_la_vaca(self):
        r = tareas.armar_renguera([a_revisar(10, "2026-12-16T08:30:00")],
                                  podal((10, "2026-12-10", "Renguera"), (10, "2026-12-17", "Desvasado correctivo")))
        self.assertEqual(r["atendidas"][0]["fecha"], "2026-12-17")

    def test_el_tratamiento_de_otra_vaca_no_cuenta(self):
        r = tareas.armar_renguera([a_revisar(10, "2026-12-16T08:30:00")], podal((11, "2026-12-17", "Renguera")))
        self.assertEqual([f[0] for f in r["rows"]], [10])

    def test_si_todavia_no_se_leyo_delpro_quedan_todas_y_lo_dice(self):
        r = tareas.armar_renguera([a_revisar(10, "2026-12-16T08:30:00"), a_revisar(11, "2026-12-15T10:00:00")], None)
        self.assertEqual([f[0] for f in r["rows"]], [10, 11])
        self.assertTrue(r["sin_delpro"])

    def test_numeros_de_vaca_que_vienen_como_texto_o_decimal(self):
        r = tareas.armar_renguera([a_revisar(10, "2026-12-16T08:30:00")], podal(("10", "2026-12-16", "Renguera"), ("x", "2026-12-16", "Renguera")))
        self.assertEqual(r["rows"], [])


class LaTarjeta(Base):
    def setUp(self):
        super().setUp()
        self.pedidos = []
        for objeto, nombre, valor in ((app, "_refresh_async", lambda tambo, cid, sql=None: self.pedidos.append(cid)),
                                       (app, "_refresh_sala_inc_async", lambda tambo: None),
                                       (app.db, "run_query", mock.MagicMock(side_effect=AssertionError("sin base")))):
            parche = mock.patch.object(objeto, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        self.addCleanup(app._refreshing.clear)

    def tarjetas(self):
        r = self.admin.get(f"/api/tareas?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return {t["id"]: t for t in r.get_json()["tareas"]}

    def podal_en_cache(self, *filas):
        app._cache[app._clave(TAMBO, tareas.ID_PODAL)] = (time.time(), podal(*filas))

    def test_apagada_la_renguera_no_hay_tarjeta(self):
        self.assertNotIn("renguera", self.tarjetas())
        self.assertNotIn(tareas.ID_PODAL, self.pedidos)

    def test_encendida_sin_pasadas_no_dice_cero_sino_que_no_llegaron(self):
        self.encender()
        t = self.tarjetas()["renguera"]
        self.assertIn("Todavía no llegaron pasadas", t["problema"])
        self.assertNotIn(tareas.ID_PODAL, self.pedidos)

    def test_las_vacas_marcadas_aparecen_y_se_pide_mirar_delpro(self):
        self.encender()
        clave = self.clave()
        self.mandar(self.evento(animal=10, valor=4.0, momento=hace(days=2)), self.evento(animal=10, valor=3.5, momento=hace(hours=2)), clave=clave)
        t = self.tarjetas()["renguera"]
        self.assertEqual((t["cantidad"], [f[0] for f in t["rows"]]), (1, [10]))
        self.assertIn("Todavía no se pudo mirar DelPro", t["descripcion"])
        self.assertIn(tareas.ID_PODAL, self.pedidos)

    def test_con_un_tratamiento_en_delpro_la_vaca_sale_de_la_lista_y_se_dice(self):
        self.encender()
        clave = self.clave()
        self.mandar(self.evento(animal=10, valor=4.0, momento=hace(days=2)), self.evento(animal=10, valor=3.5, momento=hace(hours=2)),
                    self.evento(animal=11, valor=4.0, momento=hace(days=2)), self.evento(animal=11, valor=4.5, momento=hace(hours=2)),
                    clave=clave)
        self.podal_en_cache((10, datetime.date.today().isoformat(), "Dermatitis digital"))
        t = self.tarjetas()["renguera"]
        self.assertEqual([f[0] for f in t["rows"]], [11])
        self.assertEqual(t["cantidad"], 1)
        self.assertEqual([a["vaca"] for a in t["atendidas"]], [10])
        self.assertIn("1 vaca ya tiene tratamiento en DelPro", t["descripcion"])

    def test_la_tarjeta_va_primero_y_la_de_celo_esta(self):
        self.encender()
        listas = self.admin.get(f"/api/tareas?tambo={TAMBO}").get_json()["tareas"]
        self.assertEqual(listas[0]["id"], "renguera")
        self.assertIn("celo_sin_inseminar", [t["id"] for t in listas])

    def test_un_operario_no_ve_la_renguera_de_otro_tambo(self):
        self.encender()
        self.assertEqual(self.operario.get(f"/api/tareas?tambo=san_jose").status_code, 200)
        self.assertNotIn("renguera", {t["id"] for t in self.operario.get("/api/tareas?tambo=san_jose").get_json()["tareas"]})


if __name__ == "__main__":
    unittest.main()
