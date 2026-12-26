# -*- coding: utf-8 -*-
"""Un cálculo de fondo que falla se dice en la pantalla y queda en el registro: antes quedaba «calculando» para siempre y la
consulta se repetía en cada intento del navegador."""
import glob
import logging
import os
import re
import tempfile
import time
import unittest
from unittest import mock

import pyodbc

import app
import db

TAMBO = "lamartina_local"
RUTAS = ("/api/salud/rcs_grupo", "/api/rutina/rendimiento", "/api/reproduccion/tasa_prenez", "/api/reproduccion/preneces",
         "/api/reproduccion/gestacion", "/api/reproduccion/performance", "/api/reproduccion/partos_secados",
         "/api/reproduccion/resultados", "/api/reproduccion/inseminacion", "/api/proyeccion/rebanos", "/api/flujos/analisis",
         "/api/ordeno/incidentes_dia", "/api/resumen/animales", "/api/resumen/produccion_grupo", "/api/dashboard")


class Base(unittest.TestCase):
    def setUp(self):
        self.consultas = 0
        self.error = pyodbc.OperationalError("08001", "[08001] SERVIDOR-SECRETO no responde")

        def falla(*a, **k):
            self.consultas += 1
            if self.error:
                raise self.error
            return {"columns": [], "rows": [], "truncated": False}

        for objeto, nombre, valor in (
                (db, "run_query", falla), (app, "_cache", {}), (app, "_fallos", {}), (app, "_motivos", {}),
                (app, "_registrados", {}), (app, "_refreshing", set()), (app, "_errores_tabla", {}),
                (app, "_warmup", lambda *a, **k: None)):
            p = mock.patch.object(objeto, nombre, valor)
            p.start()
            self.addCleanup(p.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as s:
            s["usuario"], s["rol"] = "prueba", "superadmin"

    def pedir(self, ruta):
        r = self.cliente.get(ruta, query_string={"tambo": TAMBO})
        hasta = time.monotonic() + 5
        while app._refreshing and time.monotonic() < hasta:      # que termine el cálculo de fondo
            time.sleep(0.005)
        return r


class TestLaPantallaSeEntera(Base):
    def test_despues_de_dos_fallos_se_dice_y_no_se_insiste(self):
        for ruta in RUTAS:
            with self.subTest(ruta=ruta):
                app._cache.clear(), app._fallos.clear(), app._motivos.clear()
                self.assertEqual(self.pedir(ruta).status_code, 202)
                self.pedir(ruta)
                self.pedir(ruta)
                antes = self.consultas
                r = self.pedir(ruta)
                self.assertGreaterEqual(r.status_code, 500, r.get_data(as_text=True)[:200])
                self.assertIn("No se pudo", r.get_json()["error"])
                propias = self.consultas - antes
                self.assertLessEqual(propias, 1, "solo lo que no es de fondo (el rebaño, los parámetros)")

    def test_el_motivo_es_claro_y_no_muestra_el_texto_del_servidor(self):
        for _ in range(3):
            r = self.pedir("/api/salud/rcs_grupo")
        self.assertIn("no contesta", r.get_json()["error"])
        self.assertNotIn("SECRETO", r.get_data(as_text=True))

    def test_pasado_el_rato_se_prueba_de_nuevo_y_un_acierto_borra_el_aviso(self):
        for _ in range(3):
            self.pedir("/api/salud/rcs_grupo")
        (clave, (veces, cuando)), = app._fallos.items()
        app._fallos[clave] = (veces, cuando - app.ESPERA_TRAS_FALLO_S)
        self.error = None
        self.assertEqual(self.pedir("/api/salud/rcs_grupo").status_code, 202)
        self.assertEqual(self.pedir("/api/salud/rcs_grupo").status_code, 200)
        self.assertEqual(app._fallos, {})

    def test_la_espera_crece_con_los_fallos_y_tiene_techo(self):
        esperas = [app._pausa_tras(n) for n in range(1, 9)]
        self.assertEqual(esperas[:4], [0, 60, 120, 240])
        self.assertEqual(esperas[-1], app.ESPERA_TRAS_FALLO_S)

    def test_tareas_dice_cual_no_se_pudo_leer(self):
        for _ in range(3):
            r = self.pedir("/api/tareas")
        tareas = [t for t in r.get_json()["tareas"] if t["id"] in app.TAREAS]
        self.assertTrue(tareas)
        for t in tareas:
            self.assertIn("No se pudo", t["problema"])
            self.assertNotIn("calculando", t)

    def test_un_error_de_la_base_que_nadie_atajo_se_explica(self):
        r = self.pedir("/api/rutina")
        self.assertEqual(r.status_code, 503)
        self.assertIn("no contesta", r.get_json()["error"])


class TestQuedaRegistrado(Base):
    def test_el_fallo_se_registra_una_vez_y_no_en_cada_intento(self):
        with self.assertLogs(app.app.logger, logging.WARNING) as visto:
            for _ in range(5):
                self.pedir("/api/salud/rcs_grupo")
        self.assertEqual(len([l for l in visto.output if "salud_rcs_grupo" in l]), 1, visto.output)

    def test_de_un_error_que_no_es_de_la_base_solo_va_el_tipo(self):
        with self.assertLogs(app.app.logger, logging.WARNING) as visto:
            app._registrar("algo", RuntimeError("https://x/?token=abc"))
        self.assertNotIn("abc", "".join(visto.output))
        self.assertIn("RuntimeError", visto.output[0])

    def test_una_respuesta_con_error_de_servidor_queda_registrada_sin_los_parametros(self):
        for _ in range(2):
            self.pedir("/api/salud/rcs_grupo")
        app._registrados.clear()
        with self.assertLogs(app.app.logger, logging.WARNING) as visto:
            self.pedir("/api/salud/rcs_grupo")
        linea = [l for l in visto.output if "/api/salud/rcs_grupo" in l]
        self.assertEqual(len(linea), 1)
        self.assertNotIn(TAMBO, linea[0])

    def test_el_archivo_se_arma_solo_en_el_servidor(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "sub", "errores.log")
            manejador = app.iniciar_registro_de_errores(ruta)
            try:
                app._registrar("prueba", RuntimeError())
                with open(ruta, encoding="utf-8") as f:
                    self.assertIn("prueba", f.read())
            finally:
                app.app.logger.removeHandler(manejador)
                manejador.close()
        with open("servidor.py", encoding="utf-8") as f:
            self.assertIn("iniciar_registro_de_errores()", f.read())

    def test_ningun_calculo_de_fondo_vuelve_a_descartar_el_error(self):
        fuente = ""
        for ruta in ["app.py"] + glob.glob("rutas/*.py"):
            with open(ruta, encoding="utf-8") as f:
                fuente += f.read()
        mudos = re.findall(r"except Exception:[^\n]*\n\s+(?:pass|return)\n\s+finally:\n\s+with _cache_lock:\n\s+_refreshing", fuente)
        self.assertEqual(mudos, [])


if __name__ == "__main__":
    unittest.main()
