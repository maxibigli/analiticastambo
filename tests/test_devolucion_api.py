"""«Devolución semanal»: las consultas de cada sala, las rutas y los permisos.

Sin red ni base de DelPro: los usuarios y la configuración van a una carpeta temporal, la consulta la contesta una base de
mentira y `app` se importa sin arrancar sus hilos (en la PC de desarrollo el tambo por defecto es la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_devolucion_api -v
"""
import pagina_web
import datetime
import os
import re
import tempfile
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import agente
import auth
import db
import devolucion
import devolucion_config
import sala_convencional
import tambos
from salas import convencional, rotativa
from tests.test_devolucion import turno_espina

TAMBO = "lamartina_local"
LUNES = datetime.date(2026, 11, 23)


class Consultas(unittest.TestCase):
    def test_consultas_son_de_solo_lectura_y_traen_las_columnas(self):
        for sala in (convencional, rotativa):
            with self.subTest(sala=sala.NOMBRE):
                sql = sala.sql_devolucion("2026-11-23", "2026-11-29")
                db.validate_sql(sql)
                self.assertLessEqual(set(devolucion.COLUMNAS), set(re.findall(r"\bAS (\w+)", sql)))
                self.assertIn("DATEADD(hour, -12, '2026-11-23')", sql)       # margen para la madrugada
                self.assertIn("DATEADD(hour, 18, DATEADD(day, 1, '2026-11-29'))", sql)
                self.assertRegex(sql, r"OPTION \(MAXDOP 1, MAX_GRANT_PERCENT = \d+\)")

    def test_fecha_mala_no_llega_a_la_consulta(self):
        for sala in (convencional, rotativa):
            for desde, hasta in (("2026-11-23'; DROP", "2026-11-29"), ("2026-11-23", "")):
                with self.subTest(sala=sala.NOMBRE, desde=desde), self.assertRaises(ValueError):
                    sala.sql_devolucion(desde, hasta)


class BaseDeMentira:
    """Contesta `sql_devolucion` con el mismo turno de ordeño cada día de la semana pedida."""

    def __init__(self):
        self.semanas, self.error = [], None

    def __call__(self, sql, *a, tambo=None, max_rows=None, **k):
        pedido = re.search(r"DATEADD\(hour, -12, '(\d{4}-\d{2}-\d{2})'\)", sql)
        if not pedido:
            raise AssertionError(f"Consulta no esperada: {sql[:80]}")
        desde = datetime.date.fromisoformat(pedido.group(1))
        self.semanas.append((tambo, desde))
        if self.error:
            raise self.error
        dias = (desde - LUNES).days
        filas = [fila for d in range(7) for fila in turno_espina(dias + d, n=4)]
        columnas = list(devolucion.COLUMNAS)
        return {"columns": columnas, "truncated": False,
                "rows": [[v.isoformat() if isinstance(v, datetime.datetime) else v for v in f] for f in filas]}


class UltimoDia(unittest.TestCase):
    """El día que decide qué semana se muestra sin pedir una: el último completo, sin quedarse con el primero que leyó."""

    def setUp(self):
        self.filas, self.falla = [["2026-11-27", 30], ["2026-11-26", 1600], ["2026-11-25", 1590]], None
        self.consultas = []
        for parche in (mock.patch.object(app.db, "run_query", self.consulta), mock.patch.dict(app._cache, clear=True)):
            parche.start()
            self.addCleanup(parche.stop)

    def consulta(self, sql, *a, **k):
        self.consultas.append(sql)
        if self.falla:
            raise self.falla
        return {"columns": ["fecha", "animales"], "rows": self.filas, "truncated": False}

    def test_cuenta_el_rebano_declarado_del_tambo(self):
        # Sin decirle el rebaño, la consulta lo deduce de una tabla que una sala en espina no tiene y falla callada.
        rutas.rutina._ultimo_dia_devolucion(TAMBO)
        self.assertIn("ag.Herd = 1\n", self.consultas[-1])
        self.assertNotIn("CMSGroupMilkSetting", self.consultas[-1])

    def test_el_ultimo_completo_y_se_vuelve_a_leer_al_vencer(self):
        self.assertEqual(rutas.rutina._ultimo_dia_devolucion(TAMBO), datetime.date(2026, 11, 26))   # el 27 está a medio cargar
        self.filas = [["2026-12-04", 1600]]
        self.assertEqual(rutas.rutina._ultimo_dia_devolucion(TAMBO), datetime.date(2026, 11, 26))   # guardado
        with mock.patch.object(rutas.rutina, "DEVOLUCION_CACHE_TTL_S", 0):
            self.assertEqual(rutas.rutina._ultimo_dia_devolucion(TAMBO), datetime.date(2026, 12, 4))

    def test_sin_datos_o_con_la_base_caida_es_hoy(self):
        self.falla = RuntimeError("sin memoria")
        self.assertEqual(rutas.rutina._ultimo_dia_devolucion(TAMBO), datetime.date.today())
        self.falla, self.filas = None, []
        self.assertEqual(rutas.rutina._ultimo_dia_devolucion(TAMBO), datetime.date.today())


class Rutas(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.config = os.path.join(carpeta.name, "devolucion_config.json")
        self.base = BaseDeMentira()
        for parche in (mock.patch.object(auth, "_RUTA_USUARIOS", os.path.join(carpeta.name, "usuarios.json")),
                       mock.patch.object(devolucion_config, "RUTA", self.config),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(app.db, "run_query", self.base),
                       mock.patch.object(rutas.rutina, "_ultimo_dia_devolucion", lambda tambo: datetime.date(2026, 12, 3)),
                       mock.patch.object(tambos, "tipo_sala", lambda tambo: "convencional"),
                       mock.patch.object(sala_convencional, "configuracion",
                                         lambda tambo: {"lados": 2, "puestos_por_lado": 4, "ventana_vivo_min": 15}),
                       mock.patch.object(threading.Thread, "start", lambda hilo: hilo.run()),  # el «segundo plano», ya
                       mock.patch.dict(app._cache, clear=True)):
            parche.start()
            self.addCleanup(parche.stop)
        auth._intentos_fallidos.clear()
        auth.crear_o_actualizar("jefe", "clave-del-jefe", "admin")
        auth.crear_o_actualizar("peon", "clave-del-peon", "checklist")
        auth.crear_o_actualizar("tambero", "clave-del-tambero", "operario")

    def entrar(self, usuario):
        c = app.app.test_client()
        c.post("/login", data={"usuario": usuario, "password": f"clave-del-{usuario}"})
        return c

    def jefe(self):
        return self.entrar("jefe")

    def pedir(self, cliente, ruta="/api/rutina/devolucion", **parametros):
        return cliente.get(ruta, query_string={"tambo": TAMBO, **parametros})

    def calentado(self, cliente, **parametros):
        self.pedir(cliente, **parametros)
        return self.pedir(cliente, **parametros)

    def test_frio_202_y_pide_las_dos_semanas(self):
        r = self.pedir(self.jefe(), semana="2026-11-23")
        self.assertEqual(r.status_code, 202)
        self.assertTrue(r.get_json()["calentando"])
        self.assertEqual(r.get_json()["semana"], "2026-11-23")      # la pantalla se queda con esa mientras espera
        self.assertEqual(sorted(d for _, d in self.base.semanas), [datetime.date(2026, 11, 16), LUNES])
        self.assertEqual({t for t, _ in self.base.semanas}, {TAMBO})

    def test_con_datos_200(self):
        r = self.calentado(self.jefe(), semana="2026-11-26")        # un jueves: se lleva a su lunes
        self.assertEqual(r.status_code, 200)
        datos = r.get_json()
        self.assertEqual(datos["semana"], {"desde": "2026-11-23", "hasta": "2026-11-29"})
        self.assertEqual(datos["sala"], "convencional")
        self.assertIsNone(datos["problema_config"])
        self.assertEqual(datos["total"]["vacas_h"], datos["total"]["vacas_h_anterior"])
        self.assertEqual(len(datos["turnos"][0]["dias"]), 7)
        # La Martina arranca con 3 sectores, y cada uno junta sus puestos de los dos lados.
        self.assertEqual(datos["sectores"], [[[1, 2], [5, 6]], [[3, 3], [7, 7]], [[4, 4], [8, 8]]])
        self.assertEqual(len(self.base.semanas), 2)                      # lo guardado se reusa

    def test_sin_semana_toma_la_ultima_completa(self):
        datos = self.calentado(self.jefe()).get_json()                    # hay datos hasta el jue 03/12
        self.assertEqual(datos["semana"]["desde"], "2026-11-23")

    def test_el_detalle_de_un_turno(self):
        c = self.jefe()
        self.assertEqual(self.pedir(c, "/api/rutina/devolucion/turno", semana="2026-11-23",
                                    turno="2026-11-24|1").status_code, 202)
        datos = self.pedir(c, "/api/rutina/devolucion/turno", semana="2026-11-23", turno="2026-11-24|1").get_json()
        self.assertEqual(datos["turno"], "2026-11-24|1")
        self.assertEqual(len(datos["bretes"]), 4)
        self.assertEqual(len(datos["bretes"][0]["vacas"]), 4)
        r = self.pedir(c, "/api/rutina/devolucion/turno", semana="2026-11-23", turno="2026-11-24|9")
        self.assertEqual(r.status_code, 404)

    def test_el_detalle_numera_los_turnos_con_las_mismas_dos_semanas(self):
        self.pedir(self.jefe(), "/api/rutina/devolucion/turno", semana="2026-11-23", turno="2026-11-24|1")
        self.assertEqual(sorted(d for _, d in self.base.semanas), [datetime.date(2026, 11, 16), LUNES])

    def test_lo_guardado_vencido_se_muestra_y_avisa_que_se_esta_actualizando(self):
        c = self.jefe()
        self.assertFalse(self.calentado(c, semana="2026-11-23").get_json()["actualizando"])
        with mock.patch.object(rutas.rutina, "DEVOLUCION_CACHE_TTL_S", 0):
            r = self.pedir(c, semana="2026-11-23")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["actualizando"])

    def test_en_rotativa_no_hay_detalle_de_bretes(self):
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "rotativa"):
            r = self.pedir(self.jefe(), "/api/rutina/devolucion/turno", semana="2026-11-23", turno="2026-11-24|1")
        self.assertEqual(r.status_code, 404)

    def test_guardar_configuracion_y_marcar_imprevisto(self):
        c = self.jefe()
        r = c.post(f"/api/rutina/devolucion/config?tambo={TAMBO}",
                   json={"cambios": {"sectores": 2, "turnos": {"1": {"nombre": "Turno uno", "sectores": ["Persona uno"]}}}})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["config"]["sectores"], 2)
        leido = self.pedir(c, "/api/rutina/devolucion/config").get_json()
        self.assertEqual((leido["sala"], leido["por_lado"], leido["problema"]), ("convencional", 4, None))
        self.assertEqual(leido["config"]["turnos"]["1"]["nombre"], "Turno uno")
        r = c.post(f"/api/rutina/devolucion/imprevisto?tambo={TAMBO}",
                   json={"turno": "2026-11-24|1", "imprevisto": True, "nota": "corte de luz"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        datos = self.calentado(c, semana="2026-11-23").get_json()
        martes = datos["turnos"][0]["dias"][1]
        self.assertEqual((martes["imprevisto"], martes["nota"]), (True, "corte de luz"))
        self.assertEqual(datos["turnos"][0]["nombre"], "Turno uno")
        self.assertEqual({o["etiqueta"] for o in datos["operarios"]}, {"Persona uno", "Sector 2 (puestos 3–4 y 7–8)"})
        r = c.post(f"/api/rutina/devolucion/config?tambo={TAMBO}", json={"cambios": {"sectores": 99}})
        self.assertEqual(r.status_code, 400)
        r = c.post(f"/api/rutina/devolucion/imprevisto?tambo={TAMBO}", json={"turno": "mal", "imprevisto": True})
        self.assertEqual(r.status_code, 400)

    def test_operario_y_checklist_no_entran(self):
        pedidos = [("get", "/api/rutina/devolucion", None), ("get", "/api/rutina/devolucion/turno", None),
                   ("get", "/api/rutina/devolucion/config", None),
                   ("post", "/api/rutina/devolucion/config", {"cambios": {"sectores": 2}}),
                   ("post", "/api/rutina/devolucion/imprevisto", {"turno": "2026-11-24|1", "imprevisto": True})]
        for usuario in ("tambero", "peon"):
            c = self.entrar(usuario)
            for metodo, ruta, cuerpo in pedidos:
                with self.subTest(usuario=usuario, ruta=ruta, metodo=metodo):
                    r = getattr(c, metodo)(f"{ruta}?tambo={TAMBO}", **({"json": cuerpo} if cuerpo else {}))
                    self.assertEqual(r.status_code, 403)
        self.assertEqual(app.app.test_client().get("/api/rutina/devolucion").status_code, 401)
        self.assertEqual(self.base.semanas, [])
        self.assertFalse(os.path.exists(self.config))
        self.assertIn("devolucion", auth.PAGINAS_POR_ROL["admin"])
        self.assertNotIn("devolucion", auth.PAGINAS_POR_ROL["operario"])

    def test_post_sin_json_se_rechaza(self):
        c = self.jefe()
        for ruta in ("/api/rutina/devolucion/config", "/api/rutina/devolucion/imprevisto"):
            with self.subTest(ruta=ruta):
                r = c.post(f"{ruta}?tambo={TAMBO}", data={"cambios": "x", "turno": "2026-11-24|1", "imprevisto": "1"})
                self.assertEqual(r.status_code, 400)
                r = c.post(f"{ruta}?tambo={TAMBO}", data="[1]", content_type="application/json")
                self.assertEqual(r.status_code, 400)
        self.assertFalse(os.path.exists(self.config))

    def test_config_danada_avisa_y_no_se_pisa(self):
        with open(self.config, "w", encoding="utf-8") as f:
            f.write("{roto")
        c = self.jefe()
        datos = self.calentado(c, semana="2026-11-23").get_json()
        self.assertIn("devolucion_config.json", datos["problema_config"])
        self.assertIsNotNone(self.pedir(c, "/api/rutina/devolucion/config").get_json()["problema"])
        for ruta, cuerpo in (("config", {"cambios": {"sectores": 2}}),
                             ("imprevisto", {"turno": "2026-11-24|1", "imprevisto": True})):
            r = c.post(f"/api/rutina/devolucion/{ruta}?tambo={TAMBO}", json=cuerpo)
            self.assertEqual(r.status_code, 409)
        with open(self.config, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{roto")

    def test_semana_mala_400(self):
        c = self.jefe()
        for semana in ("2026-13-01", "abc", "23/11/2026", "0001-01-01"):
            with self.subTest(semana=semana):
                self.assertEqual(self.pedir(c, semana=semana).status_code, 400)
        self.assertEqual(self.base.semanas, [])

    def test_si_la_consulta_falla_se_dice_y_no_queda_calculando_para_siempre(self):
        self.base.error = RuntimeError("sin memoria")
        c = self.jefe()
        self.assertEqual(self.pedir(c, semana="2026-11-23").status_code, 202)
        r = self.pedir(c, semana="2026-11-23")
        self.assertEqual(r.status_code, 502)
        self.assertIn("sin memoria", r.get_json()["error"])
        self.base.error = None                                              # el pedido siguiente vuelve a probar
        self.assertEqual(self.pedir(c, semana="2026-11-23").status_code, 202)
        self.assertEqual(self.pedir(c, semana="2026-11-23").status_code, 200)

    def test_guarda_a_lo_sumo_cuatro_semanas(self):
        c = self.jefe()
        for k in range(6):
            self.pedir(c, semana=(LUNES - datetime.timedelta(weeks=5 - k)).isoformat())
        guardadas = sorted(k for k in app._cache if k.startswith(f"{TAMBO}:devolucion:"))
        self.assertEqual(guardadas, [f"{TAMBO}:devolucion:{LUNES - datetime.timedelta(weeks=3 - k)}" for k in range(4)])

    def test_el_agente_no_tiene_estas_rutas(self):
        self.assertFalse([ruta for ruta, _ in agente._ENDPOINTS.values() if "devolucion" in ruta])

    def test_pestana_solo_para_admin(self):
        marcas = ('data-tab="devolucion"', 'id="panel-devolucion"', 'id="config-devolucion-card"', "cargarDevolucion")
        pagina = pagina_web.unir(self.jefe().get("/").get_data(as_text=True))
        for marca in marcas:
            with self.subTest(rol="admin", marca=marca):
                self.assertIn(marca, pagina)
        otra = pagina_web.unir(self.entrar("tambero").get("/").get_data(as_text=True))
        for marca in marcas[:3]:
            with self.subTest(rol="operario", marca=marca):
                self.assertNotIn(marca, otra)


if __name__ == "__main__":
    unittest.main()
