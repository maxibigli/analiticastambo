# -*- coding: utf-8 -*-
"""Las rutas del reporte reproductivo y de salud: solo administrador, la lectura va por `db.run_query` (de mentira acá) y el envío por los canales.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_reporte_repro_api -v
"""
import datetime
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import app
import auth
import reporte_repro_envio
import rutas
import tambos

TAMBO = "lamartina_local"
HOY = datetime.date.today()


def lectura(cols, filas):
    return {"columns": cols, "rows": [list(f) for f in filas], "truncated": False}


def falsa_run_query(sql, validate=True, tambo=None, max_rows=0):
    ayer = (HOY - datetime.timedelta(days=1)).isoformat()
    if "EventInsemination" in sql:
        return lectura(["tipo", "rp", "fecha", "detalle", "extra1", "extra2"], [("inseminacion", 11, ayer, "Servicio N°1", "Toro A", "Ana")])
    if "DumpMilkEndDate >=" in sql:
        return lectura(["rp", "fin_retiro", "diagnostico"], [(7, HOY.isoformat(), "Mastitis")])
    return lectura(["rp", "fecha", "diagnostico", "tratamiento", "fin_retiro"], [(5, ayer, "Mastitis", "Cefalexina", None)])


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        for parche in (mock.patch.object(reporte_repro_envio, "RUTA", os.path.join(carpeta.name, "reporte_repro_config.json")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(app.db, "run_query", falsa_run_query)):
            parche.start()
            self.addCleanup(parche.stop)
        with app._cache_lock:
            for guardado in (app._cache, rutas.reproduccion._rr_errores):      # lo que dejó otra prueba
                for k in [k for k in guardado if "reporte_repro" in k]:
                    guardado.pop(k)
        auth._intentos_fallidos.clear()
        self.addCleanup(self.esperar_hilos)
        self.admin = self.cliente("admin")

    def esperar_hilos(self):
        for hilo in threading.enumerate():
            if hilo is not threading.current_thread() and hilo.is_alive() and hilo.daemon is False:
                hilo.join(timeout=5)

    @staticmethod
    def cliente(rol):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = f"un_{rol}", rol
        return c

    def pedir(self, cliente, url, intentos=40):
        for _ in range(intentos):
            r = cliente.get(url)
            if r.status_code != 202:
                return r
            time.sleep(0.05)
        self.fail("el reporte no terminó de calcularse")


class TestReporte(Base):
    def test_el_reporte_se_arma_con_lo_leido(self):
        r = self.pedir(self.admin, f"/api/reporte-repro?tambo={TAMBO}&dias=7")
        self.assertEqual(r.status_code, 200, r.get_json())
        d = r.get_json()
        self.assertEqual(d["reporte"]["repro"]["inseminaciones"]["n"], 1)
        self.assertEqual(d["reporte"]["salud"]["casos"]["n"], 1)
        self.assertEqual(d["reporte"]["salud"]["en_retiro"][0]["rp"], 7)
        self.assertIn("*Reproducción*", d["texto"])

    def test_dias_invalidos(self):
        for dias in ("0", "32", "x"):
            self.assertEqual(self.admin.get(f"/api/reporte-repro?tambo={TAMBO}&dias={dias}").status_code, 400)

    def test_solo_administrador_y_con_sesion(self):
        for url in ("/api/reporte-repro", "/api/reporte-repro/config"):
            self.assertEqual(app.app.test_client().get(url).status_code in (302, 401, 403), True)
            self.assertEqual(self.cliente("operario").get(url).status_code, 403)
        self.assertEqual(self.cliente("operario").post("/api/reporte-repro/enviar", json={}).status_code, 403)
        self.assertEqual(self.cliente("operario").post("/api/reporte-repro/config", json={}).status_code, 403)

    def test_si_la_base_falla_del_todo_dice_el_error(self):
        with mock.patch.object(app.db, "run_query", side_effect=RuntimeError("sin base")):
            r = self.pedir(self.admin, f"/api/reporte-repro?tambo={TAMBO}&dias=14")
        self.assertEqual(r.status_code, 502)

    def test_una_parte_que_falla_queda_en_avisos(self):
        def parcial(sql, **kw):
            if "EventInsemination" in sql:
                raise RuntimeError("sin tabla")
            return falsa_run_query(sql, **kw)
        with mock.patch.object(app.db, "run_query", parcial):
            r = self.pedir(self.admin, f"/api/reporte-repro?tambo={TAMBO}&dias=30")
        d = r.get_json()
        self.assertIsNone(d["reporte"]["repro"])
        self.assertTrue(d["reporte"]["avisos"])
        self.assertEqual(d["reporte"]["salud"]["casos"]["n"], 1)


class TestConfig(Base):
    def test_guardar_y_leer(self):
        r = self.admin.post("/api/reporte-repro/config", json={"activo": True, "dias": [0, 3], "hora": "06:30", "periodo_dias": 7})
        self.assertEqual(r.status_code, 200, r.get_json())
        d = self.admin.get("/api/reporte-repro/config").get_json()
        self.assertEqual((d["activo"], d["dias"], d["hora"], d["periodo_dias"]), (True, [0, 3], "06:30", 7))
        self.assertTrue(d["proximo"])

    def test_invalido_da_400_con_el_motivo(self):
        r = self.admin.post("/api/reporte-repro/config", json={"activo": True, "dias": [], "hora": "06:30", "periodo_dias": 7})
        self.assertEqual(r.status_code, 400)
        self.assertIn("día", r.get_json()["error"])


class TestEnviar(Base):
    def test_sin_canales_no_manda_y_lo_dice(self):
        with mock.patch.object(app, "_canales_disponibles", return_value=[]):
            r = self.admin.post(f"/api/reporte-repro/enviar?tambo={TAMBO}", json={"dias": 7})
        self.assertEqual(r.status_code, 409)

    def test_manda_por_cada_canal_y_al_correo_le_va_el_html_con_su_asunto(self):
        texto_canal, correo_falso = mock.Mock(), mock.Mock()
        with mock.patch.object(app, "_canales_disponibles", return_value=[texto_canal, app.correo]), \
             mock.patch.object(app.correo, "enviar_html", correo_falso), \
             mock.patch.object(app, "_ids_de_canales_disponibles", return_value=["telegram", "correo"]):
            r = self.admin.post(f"/api/reporte-repro/enviar?tambo={TAMBO}", json={"dias": 7})
        self.assertEqual(r.status_code, 200, r.get_json())
        enviado = texto_canal.enviar.call_args.args[0]
        self.assertIn("Reporte semanal", enviado)
        _, kw = correo_falso.call_args
        self.assertIn("Reporte semanal", kw["asunto"])
        self.assertIn("<table", correo_falso.call_args.args[1])

    def test_si_ningun_canal_lo_manda_no_se_cuenta_la_excepcion(self):
        canal = mock.Mock()
        canal.enviar.side_effect = RuntimeError("token 123:SECRETO")
        with mock.patch.object(app, "_canales_disponibles", return_value=[canal]):
            r = self.admin.post(f"/api/reporte-repro/enviar?tambo={TAMBO}", json={"dias": 7})
        self.assertEqual(r.status_code, 502)
        self.assertNotIn("SECRETO", r.get_data(as_text=True))

    def test_mandar_ahora_no_reclama_el_horario_programado(self):
        with mock.patch.object(app, "_canales_disponibles", return_value=[mock.Mock()]):
            self.admin.post(f"/api/reporte-repro/enviar?tambo={TAMBO}", json={"dias": 7})
        self.assertIsNone(reporte_repro_envio.config()["ultimo"])


class TestHilo(unittest.TestCase):
    def test_importar_app_no_arranca_el_hilo(self):
        self.assertFalse([h for h in threading.enumerate() if h.name == "reporte-repro"])


if __name__ == "__main__":
    unittest.main()
