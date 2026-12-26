# -*- coding: utf-8 -*-
"""La Ficha Animal de a partes (una por solapa), con la rentabilidad aparte.

Pedido del martes 08/12/2026: «la ficha animal es demasiado lerda, quizás convenga separar lo que mostramos de la vaca en
solapas, y luego ir cargando lo demás». Sin base ni red: las consultas van de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ficha_partes -v
"""
import threading
import time
import unittest
from unittest import mock

import app
import rutas
import db
import ficha_animal
import herencia
import merito
import rebano

app._warmup = lambda *a, **k: None

URL = "/api/animal/ficha?tambo=lamartina_local&rp=1835"
TODA = {"info", "eventos", "produccion", "bcs", "test_diario", "test_controles", "rentabilidad", "merito", "herencia",
        "genetica_aviso"}                       # las claves que ya traía la ficha entera (la usa el agente de IA)


def consultas_de(rp=1835) -> dict:
    """El SQL de cada consulta de la ficha, para reconocer cuál se corrió."""
    sql = {getattr(ficha_animal, "sql_" + n)(rp): n for n in
           ("info_general", "bcs_individual", "eventos", "produccion_diaria", "test_leche_controles", "test_leche_diario",
            "pedigri")}
    return sql


class Base(unittest.TestCase):
    def setUp(self):
        self.corridas, self.sin_tabla, self.sin_animal = [], set(), False
        for objeto, nombre, valor in ((app, "_cache", {}), (app, "_refreshing", set()), (rutas.animal, "_errores_ficha", {}),
                                      (db, "run_query", self.run_query), (rebano, "por_defecto", lambda t: None),
                                      (rutas.animal, "_merito_ctx", lambda *a, **k: {"vida": {}}),
                                      (merito, "de_animal", lambda rp, ctx: {"rp": rp, "indice": 70}),
                                      (merito, "escala_rodeo", lambda ctx: {"n": 1})):
            parche = mock.patch.object(objeto, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        self.client = app.app.test_client()
        with self.client.session_transaction() as s:
            s["rol"], s["usuario"] = "admin", "x"

    def run_query(self, sql, **kw):
        nombre = consultas_de().get(sql, "otra")
        self.corridas.append(nombre)
        if nombre in self.sin_tabla:
            raise db.TablaNoDisponibleError("no está")
        if nombre == "info_general":
            filas = [] if self.sin_animal else [[1835, "Rodeo 1"]]
            return {"columns": ["rp", "grupo"], "rows": filas, "truncated": False}
        return {"columns": ["fecha"], "rows": [["2026-12-01"]] if nombre != "pedigri" else [], "truncated": False}

    def pedir(self, parte=None):
        return self.client.get(URL + (f"&parte={parte}" if parte else ""))


class SoloElAdministrador(Base):
    """La ficha completa tiene la plata (rentabilidad): quien no es administrador no la lee, ni de a partes."""

    def test_otro_nivel_no_la_puede_pedir(self):
        for rol in ("operario", "checklist", "revision"):
            with self.client.session_transaction() as s:
                s["rol"] = rol
            for parte in (None, *rutas.animal._PARTES_FICHA):
                self.assertEqual(self.pedir(parte).status_code, 403, (rol, parte))
        self.assertEqual(self.corridas, [])                  # sin correr una sola consulta

    def test_sin_sesion_no(self):
        self.assertEqual(app.app.test_client().get(URL + "&parte=general").status_code, 401)


class DeAPartes(Base):
    def test_lo_general_trae_solo_los_datos_y_la_condicion_corporal(self):
        r = self.pedir("general")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.get_json()), {"info", "bcs"})
        self.assertEqual(self.corridas, ["info_general", "bcs_individual"])

    def test_cada_solapa_corre_solo_sus_consultas(self):
        for parte, claves, consultas in (
                ("eventos", {"eventos"}, ["eventos"]),
                ("produccion", {"produccion"}, ["produccion_diaria"]),
                ("test", {"test_diario", "test_controles"}, ["test_leche_controles", "test_leche_diario"]),
                ("merito", {"merito", "eventos"}, ["eventos"]),             # la línea de tiempo se dibuja con los eventos
                ("herencia", {"herencia", "genetica_aviso"}, ["pedigri"])):
            self.corridas.clear()
            r = self.pedir(parte)
            self.assertEqual((r.status_code, set(r.get_json()), self.corridas), (200, claves, consultas), parte)

    def test_el_indice_de_merito_lleva_la_escala_del_rodeo(self):
        self.assertEqual(self.pedir("merito").get_json()["merito"], {"rp": 1835, "indice": 70, "escala": {"n": 1}})

    def test_sin_camara_o_sin_conductividad_la_parte_sale_igual(self):
        self.sin_tabla = {"bcs_individual", "test_leche_diario"}
        self.assertEqual(self.pedir("general").get_json()["bcs"], [])
        self.assertEqual(self.pedir("test").get_json()["test_diario"], [])

    def test_un_numero_que_no_existe(self):
        self.sin_animal = True
        self.assertEqual(self.pedir("general").status_code, 404)
        self.assertEqual(self.pedir().status_code, 404)

    def test_una_parte_que_no_existe_no_consulta_nada(self):
        self.assertEqual(self.pedir("todo").status_code, 400)
        self.assertEqual(self.corridas, [])

    def test_sin_parte_sigue_siendo_la_ficha_entera(self):
        with mock.patch.object(rutas.animal, "_rentabilidad_animal", lambda *a, **k: {"margen": 1}):
            r = self.pedir()
        self.assertEqual((r.status_code, set(r.get_json())), (200, TODA))
        self.assertEqual(r.get_json()["rentabilidad"], {"margen": 1})

    def test_sin_parte_un_panel_que_falla_no_tira_la_ficha(self):
        def rompe(*a, **k):
            raise RuntimeError("el mixer no contesta")
        with mock.patch.object(rutas.animal, "_rentabilidad_animal", rompe), mock.patch.object(rutas.animal, "_merito_ctx", rompe):
            d = self.pedir().get_json()
        self.assertEqual(d["rentabilidad"], {"error": "el mixer no contesta"})
        self.assertEqual(d["merito"], {"error": "el mixer no contesta"})
        self.assertEqual(d["eventos"], [{"fecha": "2026-12-01"}])


class LaRentabilidadAparte(Base):
    def setUp(self):
        super().setUp()
        self.calculos, self.seguir, self.falla = 0, threading.Event(), None

        def rentabilidad(*a, **k):
            self.calculos += 1
            self.seguir.wait(10)
            if self.falla:
                raise RuntimeError(self.falla)
            return {"margen": 123}
        for nombre, valor in (("_rentabilidad_animal", rentabilidad), ("FICHA_ESPERA_CORTA_S", 0.05)):
            parche = mock.patch.object(rutas.animal, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        self.addCleanup(self.seguir.set)

    def terminar(self):
        self.seguir.set()
        hasta = time.monotonic() + 10
        while app._refreshing and time.monotonic() < hasta:
            time.sleep(0.01)

    def test_si_tarda_avisa_y_se_vuelve_a_preguntar_sin_tocar_la_base(self):
        r = self.pedir("rentabilidad")
        self.assertEqual(r.status_code, 202)
        self.assertTrue(r.get_json()["calentando"])
        self.assertIn("Calculando", r.get_json()["mensaje"])
        self.corridas.clear()
        self.assertEqual(self.pedir("rentabilidad").status_code, 202)
        self.assertEqual((self.corridas, self.calculos), ([], 1))       # nada de la base y una sola cuenta andando
        self.terminar()
        r = self.pedir("rentabilidad")
        self.assertEqual((r.status_code, r.get_json()), (200, {"rentabilidad": {"margen": 123}}))
        self.assertEqual(self.calculos, 1)

    def test_si_sale_enseguida_no_hay_vuelta(self):
        self.seguir.set()
        r = self.pedir("rentabilidad")
        self.assertEqual((r.status_code, r.get_json()), (200, {"rentabilidad": {"margen": 123}}))

    def test_si_falla_se_dice_una_vez_y_el_proximo_pedido_prueba_de_nuevo(self):
        self.falla = "el mixer no contesta"
        self.assertEqual(self.pedir("rentabilidad").status_code, 202)
        self.terminar()
        r = self.pedir("rentabilidad")
        self.assertEqual(r.status_code, 502)
        self.assertIn("el mixer no contesta", r.get_json()["error"])
        self.falla = None
        r = self.pedir("rentabilidad")
        self.assertEqual((r.status_code, r.get_json()), (200, {"rentabilidad": {"margen": 123}}))
        self.assertEqual(self.calculos, 2)


class ElMeritoAparte(Base):
    def test_si_tarda_avisa_sin_tocar_la_base_y_despues_llega_con_sus_eventos(self):
        seguir, calculos = threading.Event(), []

        def contexto(*a, **k):
            calculos.append(1)
            seguir.wait(10)
            return {"vida": {}}
        self.addCleanup(seguir.set)
        with mock.patch.object(rutas.animal, "_merito_ctx", contexto), mock.patch.object(rutas.animal, "FICHA_ESPERA_CORTA_S", 0.05):
            for _ in range(2):
                r = self.pedir("merito")
                self.assertEqual(r.status_code, 202)
                self.assertIn("índice de mérito", r.get_json()["mensaje"])
            self.assertEqual((self.corridas, len(calculos)), ([], 1))       # nada de la base y una sola cuenta andando
            seguir.set()
            hasta = time.monotonic() + 10
            while app._refreshing and time.monotonic() < hasta:
                time.sleep(0.01)
            r = self.pedir("merito")
        self.assertEqual((r.status_code, set(r.get_json()), self.corridas), (200, {"merito", "eventos"}, ["eventos"]))


class LaVentanaCorta(Base):
    def test_el_historial_dice_quien_es(self):
        quien = {"columns": ["grupo", "del"], "rows": [["Rodeo 1", 120]], "truncated": False}

        def run_query(sql, **kw):
            import historial_animal
            return quien if sql == historial_animal.sql_quien_es(1835) else {"columns": [], "rows": []}
        with mock.patch.object(db, "run_query", run_query):
            r = self.client.get("/api/animal/historico?tambo=lamartina_local&rp=1835")
        self.assertEqual(r.get_json()["animal"], {"grupo": "Rodeo 1", "del": 120})

    def test_sin_ese_dato_el_historial_sale_igual(self):
        def run_query(sql, **kw):
            import historial_animal
            if sql == historial_animal.sql_quien_es(1835):
                raise RuntimeError("x")
            return {"columns": [], "rows": []}
        with mock.patch.object(db, "run_query", run_query):
            r = self.client.get("/api/animal/historico?tambo=lamartina_local&rp=1835")
        self.assertEqual((r.status_code, r.get_json()["animal"]), (200, None))


def parte(columnas, *filas):
    return {"columns": columnas.split(), "rows": [list(f) for f in filas]}


class ElIndiceDeMerito(unittest.TestCase):
    """SQL solo trae filas y la cuenta se hace en Python: agrupando en SQL, SQL Express sin memoria para ordenar dejaba la
    consulta esperando más de dos minutos (08/12/2026)."""

    def test_los_eventos_no_se_agrupan_ni_piden_memoria(self):
        consultas = merito.consultas_vida(1)
        for nombre in ("partos", "celos", "inseminaciones", "enfermedades"):
            sql = consultas[nombre]
            self.assertNotIn("GROUP BY", sql, nombre)
            self.assertNotIn("ORDER BY", sql, nombre)
            self.assertIn("LOOP JOIN, FORCE ORDER", sql, nombre)          # de la tabla de eventos hacia afuera
            self.assertIn("DISABLE_OPTIMIZED_NESTED_LOOP", sql, nombre)   # sin ordenar adentro del cruce
        for sql in list(consultas.values()) + [merito.sql_produccion(1)]:
            db.validate_sql(sql)                                          # la app las acepta como solo lectura
        produccion = merito.sql_produccion(1)                              # de a un animal y sin agrupar
        self.assertIn("CROSS APPLY", produccion)
        self.assertNotIn("GROUP BY", produccion)

    def test_la_produccion_vuelve_a_ser_una_fila_por_lactancia(self):
        columnas, fila = ["rp"], [10]
        for n in range(1, merito.LACTANCIAS_MAX + 1):
            columnas += [f"kg_dia_{n}", f"dias_{n}", f"kg_dia_max_{n}"]
            fila += {1: [30.5, 305, 44.0], 2: [None, 0, None], 3: [41.0, merito.DIAS_MIN_LACTANCIA, 52.0],
                     4: [39.0, merito.DIAS_MIN_LACTANCIA - 1, 45.0]}.get(n, [None, 0, None])
        r = merito.armar_produccion({"columns": columnas, "rows": [fila]})
        self.assertEqual(r["columns"], ["rp", "lactancia", "kg_dia", "dias", "kg_dia_max"])
        # Sin la que no tiene datos ni la que todavía no juntó los días.
        self.assertEqual(r["rows"], [[10, 1, 30.5, 305, 44.0], [10, 3, 41.0, merito.DIAS_MIN_LACTANCIA, 52.0]])

    def test_dos_pedidos_a_la_vez_no_calculan_el_rodeo_dos_veces(self):
        corridas = []

        def run_query(sql, **kw):
            corridas.append(1)
            time.sleep(0.02)
            return {"columns": [], "rows": [], "truncated": False}
        with mock.patch.object(app, "_cache", {}), mock.patch.object(db, "run_query", run_query), \
             mock.patch.object(merito, "armar_vida", lambda partes: {}), \
             mock.patch.object(merito, "armar_produccion", lambda data: {}), \
             mock.patch.object(merito, "preparar", lambda vida, prod: "contexto"):
            hilos = [threading.Thread(target=rutas.animal._merito_ctx, args=("lamartina_local", 1)) for _ in range(2)]
            for h in hilos:
                h.start()
            for h in hilos:
                h.join(10)
        self.assertEqual(len(corridas), len(merito.consultas_vida(1)) + 1)

    def test_pasadas_las_seis_horas_se_vuelve_a_calcular(self):
        """Lo guardado no se miraba si había vencido: el índice quedaba fijo hasta reiniciar LactIA."""
        corridas, una_lectura = [], len(merito.consultas_vida(1)) + 1

        def run_query(sql, **kw):
            corridas.append(1)
            return {"columns": [], "rows": [], "truncated": False}
        with mock.patch.object(app, "_cache", {}), mock.patch.object(db, "run_query", run_query), \
             mock.patch.object(merito, "armar_vida", lambda partes: {}), \
             mock.patch.object(merito, "armar_produccion", lambda data: {}), \
             mock.patch.object(merito, "preparar", lambda vida, prod: "contexto"):
            for _ in range(2):
                rutas.animal._merito_ctx("lamartina_local", 1)
            self.assertEqual(len(corridas), una_lectura)                 # dentro del plazo sirve lo calculado
            clave = app._clave("lamartina_local", "__merito_ctx__")
            cuando, dato = app._cache[clave]
            app._cache[clave] = (cuando - rutas.animal.MERITO_CACHE_TTL_S - 1, dato)
            rutas.animal._merito_ctx("lamartina_local", 1)
            self.assertEqual(len(corridas), 2 * una_lectura)             # vencido: se lee de nuevo

    def test_se_cuentan_en_una_fila_por_animal(self):
        claves = list(merito.ENFERMEDADES)
        partes = {
            "animales": parte("animal rp nacimiento salida lactancia anios_vida anios_expuesta",
                              [1, 10, "2020-12-31", None, 3, 5.9, 3.9], [2, 20, "2024-02-10", "2026-01-01", None, 1.9, 0.0]),
            "partos": parte("animal fecha mellizos sin_ternero",
                            [1, "2024-02-01", 1, 0], [1, "2023-01-01", 0, 0], [99, "2020-01-01", 0, 0],
                            [1, "2025-03-05", 0, 1]),
            "celos": parte("animal", [1], [1], [1], [1]),
            "inseminaciones": parte("animal concibio numero", [1, 1, 1], [1, 0, None], [1, 1, 2], [1, 1, 2], [1, 1, None]),
            "enfermedades": parte("animal " + " ".join("enf_" + c for c in claves),
                                  [1] + [1] * len(claves), [1] + [1] + [0] * (len(claves) - 1)),
        }
        r = merito.armar_vida(partes)
        self.assertEqual(r["columns"], merito.COLUMNAS_VIDA)
        una, otra = (dict(zip(r["columns"], f)) for f in r["rows"])
        # DATEDIFF(month) cuenta cambios de mes (31/12/2020 al 01/01/2023 son 25) y la división de enteros trunca.
        self.assertEqual((una["rp"], una["primer_parto"], una["ultimo_parto"]), (10, "2023-01-01", "2025-03-05"))
        self.assertEqual((una["meses_primer_parto"], una["iep"]), (25, 397))
        self.assertEqual((una["n_partos"], una["mellizos"], una["partos_sin_ternero"], una["n_celos"]), (3, 1, 1, 4))
        # El promedio, de las preñeces con número de servicio: 5/3.
        self.assertEqual((una["n_servicios"], una["n_concepciones"], una["serv_x_conc"]), (5, 4, 1.67))
        self.assertEqual([una["enf_" + c] for c in claves], [2] + [1] * (len(claves) - 1))
        # Sin nada cargado: ceros donde se cuenta y vacío donde no hay con qué.
        self.assertEqual((otra["n_partos"], otra["n_celos"], otra["n_servicios"], otra["serv_x_conc"]), (0, 0, 0, None))
        self.assertEqual((otra["meses_primer_parto"], otra["iep"], otra["primer_parto"], otra["salida"]),
                         (None, None, None, "2026-01-01"))
        self.assertEqual({otra["enf_" + c] for c in claves}, {0})


class LaHistoriaDeLasMadres(unittest.TestCase):
    """La mitad «madre» de la solapa Herencia, con la misma regla que el mérito: SQL trae filas y la cuenta es de Python
    (la consulta que agrupaba quedaba esperando memoria y la solapa no terminaba de cargar, 08/12/2026)."""

    def partes(self):
        return {
            "hijas": parte("rp", [10], [10], [20], [None], [7]),
            "animales": parte("animal rp nacimiento salida anios",
                              [1, 10, "2019-01-01", None, 5.9], [4, 20, "2021-05-05", None, 3.6],
                              [2, 20, "2018-01-01", "2024-01-01", 4.0],       # otra vaca con el mismo número
                              [3, 30, "2019-01-01", None, 5.9]),              # no es madre de ninguna activa
            "enfermedades": parte("animal mastitis metritis dias", [1, 1, 0, 300], [1, 1, 0, 40], [1, 0, 1, None],
                                  [2, 0, 1, 900], [3, 1, 0, 5], [4, 1, 0, 10]),
        }

    def test_una_fila_por_madre_con_sus_casos_y_la_ultima_vez(self):
        r = herencia.armar_historia(self.partes())
        self.assertEqual(r["columns"], ["rp", "anios", "mastitis", "metritis", "dias_ult_mastitis", "dias_ult_metritis"])
        self.assertEqual(r["rows"], [[10, 5.9, 2, 1, 40, None], [20, 4.0, 0, 1, None, 900], [20, 3.6, 1, 0, 10, None]])
        self.assertEqual(herencia.indice_madres(r["columns"], r["rows"])[20]["mastitis"], 1)      # queda la más joven

    def test_la_que_nunca_se_enfermo_tambien_esta(self):
        partes = self.partes()
        partes["enfermedades"] = parte("animal mastitis metritis dias")
        r = herencia.armar_historia(partes)
        self.assertEqual(r["rows"][0], [10, 5.9, 0, 0, None, None])

    def test_sql_no_agrupa_ni_ordena(self):
        for nombre, sql in herencia.consultas_historia().items():
            db.validate_sql(sql)
            for pide_memoria in ("GROUP BY", "ORDER BY", "DISTINCT"):
                self.assertNotIn(pide_memoria, sql, nombre)
            if "JOIN" in sql:
                self.assertIn("DISABLE_OPTIMIZED_NESTED_LOOP", sql, nombre)

    def test_la_app_junta_las_tres_y_una_cortada_no_sirve(self):
        partes, de = self.partes(), {sql: n for n, sql in herencia.consultas_historia().items()}
        for cortada, esperadas in ((False, [10, 20]), (True, [])):
            with mock.patch.object(app, "_cache", {}),                  mock.patch.object(db, "run_query", lambda sql, **kw: {**partes[de[sql]], "truncated": cortada}):
                self.assertEqual(sorted(app._historia_madres("lamartina_local")), esperadas)


if __name__ == "__main__":
    unittest.main()
