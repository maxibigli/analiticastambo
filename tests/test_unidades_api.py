"""«🔧 Unidades»: las rutas del análisis por unidad de ordeño, la consulta en segundo plano y los permisos.

Sin red ni base de DelPro: usuarios y configuración en una carpeta temporal, la consulta la contesta una base de mentira y
`app` se importa sin arrancar sus hilos (en la PC de desarrollo el tambo por defecto es la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_unidades_api -v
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

import dia_tambo  # noqa: E402
import agente
import auth
import sala_convencional
import tambos
import unidades
import unidades_config
from tests.test_unidades import en, sala_pareja

TAMBO = "lamartina_local"
ULTIMO = datetime.date(2026, 12, 3)


class BaseDeMentira:
    """Contesta `sql_unidades`: una sala de 8 puestos donde el puesto 3 se bloquea siempre."""

    def __init__(self):
        self.ventanas, self.error, self.truncado = [], None, False

    def __call__(self, sql, *a, tambo=None, max_rows=None, **k):
        pedido = re.search(r"DATEDIFF\(day, '(\d{4}-\d{2}-\d{2})'.*?DATEADD\(day, 1, '(\d{4}-\d{2}-\d{2})'\)", dia_tambo.traducir(sql, 0), re.S)
        if not pedido:
            raise AssertionError(f"Consulta no esperada: {sql[:80]}")
        self.ventanas.append((tambo,) + pedido.groups())
        if self.error:
            raise self.error
        return {"columns": list(unidades.COLUMNAS), "rows": sala_pareja(range(1, 9), regla=en(3, bloqueos=1)),
                "truncated": self.truncado}


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.config = os.path.join(carpeta.name, "unidades_config.json")
        self.base = BaseDeMentira()
        for parche in (mock.patch.object(auth, "_RUTA_USUARIOS", os.path.join(carpeta.name, "usuarios.json")),
                       mock.patch.object(unidades_config, "RUTA", self.config),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(app.db, "run_query", self.base),
                       mock.patch.object(rutas.rutina, "_ultimo_dia_devolucion", lambda tambo: ULTIMO),
                       mock.patch.object(tambos, "tipo_sala", lambda tambo: "convencional"),
                       mock.patch.object(sala_convencional, "configuracion",
                                         lambda tambo: {"lados": 2, "puestos_por_lado": 4, "ventana_vivo_min": 15}),
                       mock.patch.object(threading.Thread, "start", lambda hilo: hilo.run()),  # el «segundo plano», ya
                       mock.patch.dict(app._cache, clear=True),
                       mock.patch.dict(app._errores_unidades, clear=True),
                       mock.patch.dict(app._fallos, clear=True)):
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

    def pedir(self, cliente, ruta="/api/rutina/unidades", **parametros):
        return cliente.get(ruta, query_string={"tambo": TAMBO, **parametros})

    def calentado(self, cliente, **parametros):
        self.pedir(cliente, **parametros)
        return self.pedir(cliente, **parametros)

    def guardar(self, cliente, cambios):
        return cliente.post(f"/api/rutina/unidades/config?tambo={TAMBO}", json={"cambios": cambios})


class Analisis(Base):
    def test_frio_202_y_trae_dos_semanas_para_mostrar_la_ultima(self):
        r = self.pedir(self.jefe())
        self.assertEqual(r.status_code, 202)
        datos = r.get_json()
        self.assertEqual((datos["calentando"], datos["desde"], datos["hasta"]), (True, "2026-11-27", "2026-12-03"))
        self.assertEqual(self.base.ventanas, [(TAMBO, "2026-11-20", "2026-12-03")])

    def test_con_datos_el_ranking_de_la_ultima_semana(self):
        r = self.calentado(self.jefe())
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        datos = r.get_json()
        self.assertEqual((datos["desde"], datos["hasta"], datos["sala"]), ("2026-11-27", "2026-12-03", "convencional"))
        self.assertEqual(datos["dias"][0], "2026-11-27")
        self.assertEqual(len(datos["dias"]), 7)
        self.assertTrue(datos["compartidas"])
        peor = datos["unidades"][0]
        self.assertEqual((peor["unidad"], peor["puestos"], peor["puntaje"]), (3, [3, 7], 80))
        self.assertEqual(peor["donde"], {"bloqueos": [3]})
        self.assertFalse(datos["actualizando"])
        self.assertIsNone(datos["problema_config"])
        self.assertEqual(len(self.base.ventanas), 1)

    def test_otras_fechas_dentro_de_lo_traido_no_vuelven_a_la_base(self):
        c = self.jefe()
        self.calentado(c)
        r = self.pedir(c, desde="2026-11-21", hasta="2026-12-03")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.get_json()["dias"]), 13)
        self.assertEqual(len(self.base.ventanas), 1)
        self.assertEqual(self.pedir(c, desde="2026-11-06", hasta="2026-12-03").status_code, 202)      # 28 días
        self.assertEqual(self.base.ventanas[-1], (TAMBO, "2026-11-06", "2026-12-03"))

    def test_fechas_malas_400_sin_tocar_la_base(self):
        c = self.jefe()
        for desde, hasta in (("2026-13-01", ""), ("abc", ""), ("2026-12-02", "2026-12-01"),
                             ("2026-11-05", "2026-12-03"), ("0001-01-01", "0001-01-02"), ("", "0001-01-03")):
            with self.subTest(desde=desde, hasta=hasta):
                r = self.pedir(c, desde=desde, hasta=hasta)
                self.assertEqual(r.status_code, 400)
                self.assertIn("error", r.get_json())
        self.assertEqual(self.base.ventanas, [])

    def test_lo_vencido_se_muestra_y_avisa_que_se_actualiza(self):
        c = self.jefe()
        self.calentado(c)
        with mock.patch.object(rutas.rutina, "UNIDADES_CACHE_TTL_S", 0):
            r = self.pedir(c)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["actualizando"])

    def test_si_la_consulta_falla_se_dice_y_se_vuelve_a_probar(self):
        self.base.error = RuntimeError("sin memoria")
        c = self.jefe()
        self.assertEqual(self.pedir(c).status_code, 202)
        r = self.pedir(c)
        self.assertEqual(r.status_code, 502)
        self.assertIn("sin memoria", r.get_json()["error"])
        self.base.error = None
        self.assertEqual(self.pedir(c).status_code, 202)
        self.assertEqual(self.pedir(c).status_code, 200)

    def vencido(self):
        return mock.patch.object(rutas.rutina, "UNIDADES_CACHE_TTL_S", 0)

    def sin_actualizar(self, datos):
        return [a for a in datos["avisos"] if "No se pudo actualizar" in a]

    def test_si_no_se_puede_actualizar_se_muestra_lo_ultimo_y_desde_cuando_es(self):
        c = self.jefe()
        self.assertEqual(self.sin_actualizar(self.calentado(c).get_json()), [])
        self.base.error = RuntimeError("sin memoria")
        with self.vencido():
            r = self.pedir(c)
        self.assertEqual(r.status_code, 200)
        datos = r.get_json()
        self.assertTrue(datos["unidades"])
        aviso = self.sin_actualizar(datos)
        self.assertEqual(len(aviso), 1, datos["avisos"])
        self.assertRegex(aviso[0], r"se leyó el (lun|mar|mié|jue|vie|sáb|dom) \d\d/\d\d a las \d\d:\d\d")
        self.base.error = None
        with self.vencido():
            self.pedir(c)                                    # esta vuelta la lee bien
        self.assertEqual(self.sin_actualizar(self.pedir(c).get_json()), [])

    def test_con_datos_guardados_tras_dos_fallos_deja_de_insistir_y_de_decir_actualizando(self):
        c = self.jefe()
        self.calentado(c)
        self.base.error = RuntimeError("sin memoria")
        with self.vencido():
            self.pedir(c)
            self.pedir(c)
            lanzadas = len(self.base.ventanas)
            datos = self.pedir(c).get_json()
        self.assertEqual(len(self.base.ventanas), lanzadas)
        self.assertFalse(datos["actualizando"])
        self.assertEqual(len(self.sin_actualizar(datos)), 1)

    def test_sin_nada_guardado_tras_dos_fallos_lo_dice_sin_insistir_y_reintentar_prueba_ya(self):
        self.base.error = RuntimeError("sin memoria")
        c = self.jefe()
        for esperado in (202, 502, 202):                      # falla, lo cuenta, vuelve a probar y falla
            self.assertEqual(self.pedir(c).status_code, esperado)
        lanzadas = len(self.base.ventanas)
        for _ in range(3):
            r = self.pedir(c)
            self.assertEqual(r.status_code, 502)
            self.assertIn("sin memoria", r.get_json()["error"])
        self.assertEqual(len(self.base.ventanas), lanzadas)
        self.base.error = None
        self.assertEqual(self.pedir(c, reintentar="1").status_code, 202)
        self.assertEqual(self.pedir(c).status_code, 200)

    def test_en_la_rotativa_los_puestos_sin_ordenos_tambien_se_listan(self):
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "rotativa"):
            datos = self.calentado(self.jefe()).get_json()
        self.assertEqual(len(datos["unidades"]), 80)
        self.assertTrue(any("9 a 80" in a for a in datos["avisos"]), datos["avisos"])

    def test_una_respuesta_cortada_se_avisa(self):
        self.base.truncado = True
        datos = self.calentado(self.jefe()).get_json()
        self.assertTrue(any("demasiadas" in a for a in datos["avisos"]), datos["avisos"])

    def test_guarda_a_lo_sumo_tres_periodos_por_tambo(self):
        c = self.jefe()
        for k in range(5):
            self.pedir(c, hasta=(ULTIMO - datetime.timedelta(days=k)).isoformat())
        self.assertEqual(len([k for k in app._cache if k.startswith(f"{TAMBO}:unidades:")]), 3)


class Configuracion(Base):
    def test_lo_guardado_cambia_el_puntaje_sin_volver_a_la_base(self):
        c = self.jefe()
        self.calentado(c)
        r = self.guardar(c, {"pesos": {"bloqueos": 35}, "min_ordenos": 60})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        datos = self.pedir(c).get_json()
        self.assertEqual((datos["unidades"][0]["puntaje"], datos["min_ordenos"]), (65, 60))
        self.assertEqual(len(self.base.ventanas), 1)

    def test_sin_compartir_cada_puesto_es_una_unidad(self):
        c = self.jefe()
        self.calentado(c)
        self.guardar(c, {"compartidas": False})
        datos = self.calentado(c).get_json()
        self.assertFalse(datos["compartidas"])
        self.assertEqual(sorted(u["unidad"] for u in datos["unidades"]), list(range(1, 9)))

    def test_se_leen_los_valores_de_la_sala(self):
        datos = self.pedir(self.jefe(), "/api/rutina/unidades/config").get_json()
        self.assertEqual((datos["sala"], datos["lados"], datos["por_lado"], datos["problema"]), ("convencional", 2, 4, None))
        self.assertEqual(datos["config"]["pesos"]["bloqueos"], 20)
        self.assertNotIn("error_medidor", [f["clave"] for f in datos["factores"]])
        self.assertEqual(datos["medidas"]["bajo_arranque"]["nombre"], "Tiempo con flujo bajo")
        # Lo de «Unidades con fallas», con lo de fábrica para mostrarlo al lado de cada casilla.
        limites = {x["medida"]: x for x in datos["limites"]}
        self.assertEqual((limites["deslizamientos"]["fabrica"], limites["bloqueos"]["fabrica"], limites["patadas"]["fabrica"]),
                         (15, 6, 0))
        self.assertEqual(limites["deslizamientos"]["nombre"], "Deslizamientos")
        self.assertNotIn("error_medidor", limites)
        self.assertEqual((datos["puntaje_corte_fabrica"], datos["dias_fabrica"], datos["dias_rango"]), (100, 2, [2, 14]))
        self.assertEqual((datos["min_sucesos"], datos["min_datos"]), (unidades.MIN_SUCESOS, unidades.MIN_DATOS))

    def test_lo_invalido_400_y_sin_json_400(self):
        c = self.jefe()
        self.assertEqual(self.guardar(c, {"pesos": {"bloqueos": 200}}).status_code, 400)
        for cuerpo in ({"data": {"cambios": "x"}}, {"data": "[1]", "content_type": "application/json"}):
            self.assertEqual(c.post(f"/api/rutina/unidades/config?tambo={TAMBO}", **cuerpo).status_code, 400)
        self.assertFalse(os.path.exists(self.config))

    def test_archivo_danado_se_avisa_y_no_se_pisa(self):
        with open(self.config, "w", encoding="utf-8") as f:
            f.write("{roto")
        c = self.jefe()
        self.assertIn("unidades_config.json", self.calentado(c).get_json()["problema_config"])
        self.assertEqual(self.guardar(c, {"min_ordenos": 60}).status_code, 409)
        with open(self.config, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{roto")


class Permisos(Base):
    def test_operario_y_checklist_no_entran(self):
        pedidos = [("get", "/api/rutina/unidades", None), ("get", "/api/rutina/unidades/config", None),
                   ("post", "/api/rutina/unidades/config", {"cambios": {"min_ordenos": 60}})]
        for usuario in ("tambero", "peon"):
            c = self.entrar(usuario)
            for metodo, ruta, cuerpo in pedidos:
                with self.subTest(usuario=usuario, ruta=ruta, metodo=metodo):
                    r = getattr(c, metodo)(f"{ruta}?tambo={TAMBO}", **({"json": cuerpo} if cuerpo else {}))
                    self.assertEqual(r.status_code, 403)
        self.assertEqual(app.app.test_client().get("/api/rutina/unidades").status_code, 401)
        self.assertEqual(self.base.ventanas, [])
        self.assertFalse(os.path.exists(self.config))
        self.assertIn("unidades", auth.PAGINAS_POR_ROL["admin"])
        self.assertNotIn("unidades", auth.PAGINAS_POR_ROL["operario"])

    def test_el_agente_no_tiene_estas_rutas(self):
        self.assertFalse([ruta for ruta, _ in agente._ENDPOINTS.values() if "unidades" in ruta])

    def test_pestana_solo_para_admin(self):
        marcas = ('data-tab="unidades"', 'id="panel-unidades"', "cargarUnidades")
        pagina = pagina_web.unir(self.jefe().get("/").get_data(as_text=True))
        for marca in marcas:
            with self.subTest(rol="admin", marca=marca):
                self.assertIn(marca, pagina)
        otra = pagina_web.unir(self.entrar("tambero").get("/").get_data(as_text=True))
        for marca in marcas[:2]:
            with self.subTest(rol="operario", marca=marca):
                self.assertNotIn(marca, otra)


if __name__ == "__main__":
    unittest.main()
