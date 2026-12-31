"""El alta de un tambo pedida desde la web y hecha por el panel (`alta_web.py`), sin SQL Server ni archivos reales."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import alta_web  # noqa: E402
import configuracion_tambo  # noqa: E402
import panel_despliegue as pd  # noqa: E402
import tambos  # noqa: E402
from tests import test_alta_tambo as base  # noqa: E402


class _ConPanel(base._Aislado):
    def setUp(self):
        super().setUp()
        self.logs = os.path.join(self.dir.name, "logs_panel")
        self.madre = os.path.join(self.dir.name, "LactiaBackup")
        self.libre = os.path.join(self.madre, "LasElenas")
        base._backup(self.libre)
        base._backup(os.path.join(self.madre, "LaMartina"))
        self.carpetas = {"lamartina_local": os.path.join(self.madre, "LaMartina")}

    def publicar(self, **cambios):
        alta_web.publicar_panel({"admin": True, "solo_ver": False, "mirando": False,
                                 "carpetas": alta_web.carpetas_libres(self.carpetas), **cambios}, self.logs)

    def pedir(self, **cambios):
        return alta_web.pedir({"nombre": "Las Elenas", "carpeta": self.libre, "sala": "convencional", **cambios}, "dueno",
                              self.logs)


class TestCarpetasLibres(_ConPanel):
    def test_ofrece_las_hermanas_sin_tambo(self):
        lista = alta_web.carpetas_libres(self.carpetas)
        self.assertEqual([(c["carpeta"], c["nombre"], c["sala"]) for c in lista], [(self.libre, "Las Elenas", "convencional")])
        self.assertEqual(lista[0]["backup"], "2026-12-16T01:11")

    def test_la_vacia_figura_sin_backup_y_la_de_un_tambo_borrado_queda_libre(self):
        os.mkdir(os.path.join(self.madre, "Vacia"))
        otra = os.path.join(self.madre, "Vieja")
        base._backup(otra)
        lista = {c["nombre"]: c for c in alta_web.carpetas_libres({**self.carpetas, "ya_no_existe": otra})}
        self.assertIsNone(lista["Vacia"]["backup"])
        self.assertIn("Vieja", lista)

    def test_no_recorre_la_raiz_de_un_disco(self):
        self.assertEqual(alta_web.carpetas_libres({"lamartina_local": os.path.join(os.path.splitdrive(self.madre)[0] + os.sep, "x")}), [])

    def test_no_vuelve_a_abrir_lo_que_no_cambio(self):
        memoria = {}
        alta_web.carpetas_libres(self.carpetas, memoria)
        with mock.patch.object(alta_web.rb, "resumen_carpeta", side_effect=AssertionError("la abrió de nuevo")):
            self.assertEqual(len(alta_web.carpetas_libres(self.carpetas, memoria)), 1)


class TestPedido(_ConPanel):
    def test_va_y_vuelve_una_sola_vez(self):
        self.publicar()
        nuevo = self.pedir()
        self.assertEqual(alta_web.situacion(self.logs)["pedido"]["estado"], "esperando")
        pedido = alta_web.tomar_pedido(self.logs)
        self.assertEqual((pedido["id"], pedido["datos"]["nombre"]), (nuevo, "Las Elenas"))
        self.assertIsNone(alta_web.tomar_pedido(self.logs))

    def test_con_el_panel_cerrado_o_en_solo_ver_no_se_pide(self):
        with self.assertRaisesRegex(ValueError, "no está abierto"):
            self.pedir()
        self.publicar(solo_ver=True)
        with self.assertRaisesRegex(ValueError, "Solo ver"):
            self.pedir()

    def test_no_acepta_una_carpeta_que_el_panel_no_ofrecio(self):
        self.publicar()
        for carpeta in (self.carpetas["lamartina_local"], r"C:\Windows", None):
            with self.assertRaisesRegex(ValueError, "de la lista"):
                self.pedir(carpeta=carpeta)

    def test_uno_por_vez(self):
        self.publicar()
        self.pedir()
        with self.assertRaisesRegex(ValueError, "en marcha"):
            self.pedir()

    def test_un_pedido_viejo_no_se_ejecuta(self):
        self.publicar()
        self.pedir()
        with mock.patch.object(alta_web.time, "time", return_value=time.time() + alta_web.PEDIDO_VENCE_S + 5):
            self.assertIsNone(alta_web.tomar_pedido(self.logs))

    def test_si_el_panel_se_cierra_en_el_medio_se_dice(self):
        self.publicar()
        self.pedir()
        alta_web.Avance(alta_web.tomar_pedido(self.logs), self.logs)
        self.assertEqual(alta_web.situacion(self.logs)["pedido"]["estado"], "en_curso")
        with mock.patch.object(alta_web.time, "time", return_value=time.time() + alta_web.VIVO_S + 5):
            self.assertEqual(alta_web.situacion(self.logs)["pedido"]["estado"], "cortado")


class TestElPanelLoHace(_ConPanel):
    def setUp(self):
        super().setUp()
        self.log, self.restaurados, self.reinicios, self.paradas = [], [], [], []
        entorno = mock.Mock()
        entorno.para_hijo.return_value = {"DELPRO_PWD_PONDEROSA": base.CLAVE}
        aj = dict(pd.AJUSTES_DEFECTO, carpetas_bases=dict(self.carpetas), bases_automaticas={})
        self.d = pd.Despliegue(aj, entorno=entorno, log=self.log.append, carpeta=self.dir.name,
                               confirmar=lambda m: self.fail("no hay nadie delante del panel para contestar"))
        self.d._del_script = lambda *a, **k: [{"pid": 1}]           # LactIA está corriendo
        self.d.parar_lactia = lambda: self.paradas.append(1) or True
        self.d.iniciar_lactia = lambda: True
        self.d.reiniciar_lactia = lambda: self.reinicios.append(1) or True
        self.sql = base._Sql()

    def _restaurar(self, tambo, nombre_base, carpeta, ejecutar, **k):
        self.restaurados.append(nombre_base)
        return {"estado": "restaurado"}

    def hacer(self, existe=False, **cambios):
        self.publicar()
        self.pedir(**cambios)
        ejecutar = lambda sql, base="master": ([["DDM_LASELENAS"]] if existe else []) if "sys.databases" in sql else self.sql(sql)
        self.d.alta_de_la_web(alta_web.tomar_pedido(self.logs), ejecutar=ejecutar, restaurar=self._restaurar,
                              anteriores=lambda *a: [], probar=lambda t: None, guardar=lambda aj: None)
        return alta_web.situacion(self.logs)["pedido"]

    def test_un_tambo_nuevo_no_corta_lactia(self):
        p = self.hacer()
        self.assertEqual((p["estado"], p["tambo"], p["base"]), ("listo", "las_elenas", "DDM_LASELENAS"))
        self.assertEqual((self.restaurados, self.paradas, self.reinicios), (["DDM_LASELENAS"], [], []))
        self.assertEqual(tambos.conexion("las_elenas")["user"], "delpro_lectura")
        self.assertEqual(self.d.aj["bases_automaticas"], {"las_elenas": True})
        self.assertNotIn(base.CLAVE, str(p))
        self.assertEqual(alta_web.carpetas_libres(self.d.aj["carpetas_bases"]), [])

    def test_con_varios_rebanos_pregunta_y_con_la_respuesta_termina(self):
        self.sql = base._Sql(rebanos=[("1", "900"), ("6", "400")])
        p = self.hacer()
        self.assertEqual(p["estado"], "pregunta")
        self.assertEqual(p["preguntas"]["rebano"], [{"rebano": 1, "animales": 900}, {"rebano": 6, "animales": 400}])
        self.assertFalse(tambos.existe("las_elenas"))
        self.assertEqual(self.hacer(rebanos="6")["estado"], "listo")
        self.assertEqual(tambos.rebanos_de("las_elenas"), [6])

    def test_no_reemplaza_una_base_que_ya_existe_sin_preguntar(self):
        p = self.hacer(existe=True)
        self.assertEqual((p["estado"], p["preguntas"], self.restaurados), ("pregunta", {"reemplazar": True}, []))
        self.assertEqual(self.hacer(existe=True, reemplazar=True)["estado"], "listo")
        self.assertEqual(self.paradas, [1])

    def test_completa_el_que_ya_se_agrego_en_la_web(self):
        viejo = tambos.agregar("Las Elenas", [3], "dueno")
        configuracion_tambo.guardar(viejo, {"ip": "10.0.0.9", "puerto": 1433, "base_datos": "DDM",
                                            "sistema_alimentacion": "mixerone", "personas": 4})
        p = self.hacer()
        self.assertEqual((p["estado"], self.restaurados), ("error", []))        # falta confirmarlo
        self.assertIn("hoy lee la base [DDM]", " ".join(p["lineas"]))
        p = self.hacer(completar=True)
        self.assertEqual((p["estado"], p["tambo"]), ("listo", viejo))
        c, cfg = tambos.conexion(viejo), configuracion_tambo.config_de(viejo)
        self.assertEqual((c["server"], c["database"], tambos.rebanos_de(viejo)), (r"localhost\DELPRO", "DDM_LASELENAS", [1]))
        self.assertEqual((cfg["sistema_alimentacion"], cfg["personas"]), ("mixerone", 4))
        self.assertEqual(self.reinicios, [1])

    def test_una_falla_inesperada_no_manda_su_texto(self):
        with mock.patch.object(self.d, "nuevo_tambo", side_effect=RuntimeError("secreto")):
            p = self.hacer()
        self.assertEqual(p["estado"], "error")
        self.assertNotIn("secreto", str(p))
        self.assertIn("secreto", " ".join(self.log))


class TestVentana(base.TestVentana):
    """La ventana de verdad: publica que está abierta, toma el pedido y suma la fila."""

    def test_atiende_un_pedido(self):
        logs = os.path.join(self.dir.name, "logs_panel")
        self.panel.d.carpeta_logs = logs
        self.panel._web["mirado"] = time.time()             # sin salir a mirar carpetas
        self.panel._web["carpetas"] = [{"carpeta": self.carpeta, "nombre": "Las Mercedes", "sala": "convencional", "backup": "x"}]
        self.panel.atender_web()
        self.assertTrue(alta_web.situacion(logs)["abierto"])
        alta_web.pedir({"nombre": "Las Mercedes", "carpeta": self.carpeta, "sala": "convencional"}, "dueno", logs)
        nuevo = {"id": "las_mercedes", "nombre": "Las Mercedes", "base": "DDM_LASMERCEDES"}
        with mock.patch.object(self.panel.d, "alta_de_la_web", return_value=nuevo) as hacer:
            self.panel.atender_web()
            hasta = time.time() + 5
            while "las_mercedes" not in self.panel.filas_base and time.time() < hasta:
                self.panel.raiz.update()
                time.sleep(0.02)
        self.assertEqual(hacer.call_args[0][0]["datos"]["nombre"], "Las Mercedes")
        self.assertIn("las_mercedes", self.panel.filas_base)

    def test_una_fila_que_cambia_de_base_se_reemplaza(self):
        self.panel._fila_base({"id": "x", "nombre": "X", "base": "DDM"})
        botones = len(self.panel.botones_accion)
        self.panel._fila_base({"id": "x", "nombre": "X", "base": "DDM_X"})
        self.assertEqual((self.panel.filas_base["x"]["base"], len(self.panel.botones_accion)), ("DDM_X", botones))
        self.panel._botones(False)


class TestBasePropia(base._Aislado):
    def test_misma_base_y_mismo_rebano_se_nombra_al_otro(self):
        uno = tambos.agregar("Uno", [1], "x")
        configuracion_tambo.guardar(uno, {"ip": "10.0.0.9", "base_datos": "DDM_X"})
        self.assertEqual(tambos.lee_lo_mismo_que(r"10.0.0.9\DELPRO", "ddm_x", [1]), uno)
        self.assertIsNone(tambos.lee_lo_mismo_que("10.0.0.9", "DDM_X", [2]))
        self.assertIsNone(tambos.lee_lo_mismo_que("10.0.0.9", "DDM_X", [1], excepto=uno))
        self.assertIsNone(tambos.lee_lo_mismo_que("10.0.0.8", "DDM_X", [1]))
        with self.assertRaisesRegex(ValueError, "«Uno»"):
            tambos.exigir_base_propia("10.0.0.9", "DDM_X", [1])

    def test_este_equipo_es_el_mismo_con_cualquier_nombre(self):
        uno = tambos.agregar("Uno", [1], "x")
        configuracion_tambo.guardar(uno, {"ip": r"localhost\DELPRO", "base_datos": "DDM_X"})
        self.assertEqual(tambos.lee_lo_mismo_que(pd.socket.gethostname(), "DDM_X", [1]), uno)


if __name__ == "__main__":
    unittest.main()
