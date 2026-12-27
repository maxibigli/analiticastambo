"""«Comparar tambos» (`comparar.py`): las cuentas, los períodos, lo guardado y la fila de trabajo. Sin base de DelPro."""
import datetime
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comparar  # noqa: E402
import db  # noqa: E402
import unidades  # noqa: E402

D = datetime.date


def prod(kg, vacas, cerradas=None, con_leche=None):
    cerradas = vacas if cerradas is None else cerradas
    return {"kg": kg, "vacas": vacas, "cerradas": cerradas, "con_leche": cerradas if con_leche is None else con_leche}


def config(indicadores, tambos=("a", "b"), **mas):
    return comparar.limpiar_config({"tambos": list(tambos), "indicadores": list(indicadores), **mas}, ["a", "b", "c"])


class TestListaDeTambos(unittest.TestCase):
    TAMBOS = [{"id": "ponderosa", "server": r"SERVER-DELPRO\DELPRO", "database": "DDM", "rebanos": [1]},
              {"id": "ponderosa_local", "server": r"localhost\DELPRO", "database": "DDM", "rebanos": [1]},
              {"id": "martina", "server": "127.0.0.01,1433", "database": "DDM_LAMARTINA", "rebanos": []},
              {"id": "san_jose", "server": r"localhost\DELPRO", "database": "SanJose", "rebanos": []}]

    def test_en_el_servidor_la_misma_base_sale_una_vez(self):
        ids = [t["id"] for t in comparar.sin_repetir(self.TAMBOS, "SERVER-DELPRO")]
        self.assertEqual(ids, ["ponderosa", "martina", "san_jose"])

    def test_en_otra_pc_el_servidor_y_la_copia_local_son_dos_bases(self):
        ids = [t["id"] for t in comparar.sin_repetir(self.TAMBOS, "PC-DE-DESARROLLO")]
        self.assertEqual(ids, ["ponderosa", "ponderosa_local", "martina", "san_jose"])

    def test_gana_el_que_no_es_local_aunque_venga_despues(self):
        ids = [t["id"] for t in comparar.sin_repetir([self.TAMBOS[1], self.TAMBOS[0]], "server-delpro")]
        self.assertEqual(ids, ["ponderosa"])

    def test_dos_rebanos_de_una_base_son_dos_tambos(self):
        otro = {"id": "german", "server": r"localhost\DELPRO", "database": "ddm", "rebanos": [6]}
        ids = [t["id"] for t in comparar.sin_repetir([self.TAMBOS[1], otro], "x")]
        self.assertEqual(ids, ["ponderosa_local", "german"])


class TestLecturas(unittest.TestCase):
    def test_el_sql_de_produccion_es_de_solo_lectura_y_filtra_el_rebano(self):
        sql = comparar.sql_produccion(D(2026, 11, 1), D(2026, 11, 20), [1])
        db.validate_sql(sql)
        self.assertIn("'2026-11-01'", sql)
        self.assertIn("'2026-11-20'", sql)
        self.assertIn("gh.Herd = 1", sql)
        self.assertNotIn("Herd", comparar.sql_produccion("2026-11-01", "2026-11-20", None))

    def test_no_entra_nada_que_no_sea_una_fecha(self):
        with self.assertRaises(comparar.ErrorDeComparacion):
            comparar.sql_produccion("2026-11-01'; DROP TABLE x --", D(2026, 11, 20))

    def test_dia_completo_como_en_el_dashboard(self):
        dias = {"2026-11-01": prod(30000, 900, 900, 1000), "2026-11-02": prod(500, 51, 51, 986),
                "2026-11-03": prod(100, 20, 20, 20)}
        self.assertEqual(comparar.dias_completos(dias), {"2026-11-01"})
        # ninguno llega a la mitad: alcanza con el mínimo de vacas
        self.assertEqual(comparar.dias_completos({"2026-11-02": prod(500, 51, 51, 986)}), {"2026-11-02"})

    def test_rendimiento_suma_por_dia(self):
        sesiones = [{"fecha": "2026-11-01", "ordenios_por_hora": 200, "kg_por_hora": 2000, "duracion_min": 300},
                    {"fecha": "2026-11-01", "ordenios_por_hora": 100, "kg_por_hora": None, "duracion_min": 360},
                    # una visita suelta que la máquina numeró aparte: sin ningún ordeño, no entra en los promedios
                    {"fecha": "2026-11-01", "n_ordenios": 0, "ordenios_por_hora": 0, "kg_por_hora": 0, "duracion_min": 0}]
        ident = [{"fecha": "2026-11-01", "ordenos": 1000, "desconocidos": 25},
                 {"fecha": "2026-11-02", "ordenos": 0, "desconocidos": 0}]
        self.assertEqual(comparar.datos_rendimiento(sesiones, ident), {"2026-11-01": {
            "min": 660.0, "vph": 300.0, "vph_n": 2, "kgph": 2000.0, "kgph_n": 1, "ordenos": 1000, "ident": 975}})

    def test_unidades_y_rcs(self):
        analisis = {"unidades": [{"ordenos": 10}, {"ordenos": 0}, {"ordenos": 3}]}
        self.assertEqual(comparar.datos_unidades(analisis, {"lista": [1]}), {"fallas": 1, "unidades": 2})
        # del mapa sale lo del día que se juzga (la última columna): el puntaje y las horas de ordeño de cada unidad
        analisis["mapa"] = {"puntaje": [[70, 90], [None, None], [80, 100]], "medidas": {"tiempo_total": [
            [[5.0, 0, 90, 0], [6.5, 0, 100, 0]], [None, None], [None, [7.0, 0, 90, 0]]]}}
        self.assertEqual(comparar.datos_unidades(analisis, {"lista": [1]}),
                         {"fallas": 1, "unidades": 2, "puntaje": 190, "puntaje_n": 2, "horas": 13.5, "horas_n": 2})
        self.assertIsNone(comparar.datos_unidades({"unidades": []}, {"lista": []}))
        columnas = ["fecha", "grupo", "altas", "vacas"]
        filas = [["2026-11-05T00:00:00", 1, 3, 40], ["2026-11-05T00:00:00", 2, 1, 10], ["2026-10-06", 1, 0, 50]]
        self.assertEqual(comparar.datos_rcs(columnas, filas), {"controles": [
            {"fecha": "2026-10-06", "altas": 0, "vacas": 50}, {"fecha": "2026-11-05", "altas": 4, "vacas": 50}]})


class TestValoresDeUnidades(unittest.TestCase):
    """Los valores con que se comparan las unidades de ordeño, comparados entre tambos (pedido del 10/12/2026)."""

    def test_esta_cada_cosa_que_se_mide_en_las_unidades(self):
        medidas = set(unidades.medidas_de("rotativa")) | set(unidades.medidas_de("convencional"))
        hay = {i["num"] for i in comparar.INDICADORES if i["fuente"] == "ordenos"}
        # el flujo bajo es otra medida en cada tipo de sala (segundos o % del ordeño): una clave para cada una
        self.assertEqual(hay, (medidas - {"bajo_arranque"}) | {"arranque_s", "flujo_bajo"})
        self.assertIn("puntaje", comparar.POR_CLAVE)
        self.assertIn("tiempo_total", comparar.POR_CLAVE)

    def test_cada_uno_tiene_su_grupo_y_los_grupos_van_juntos(self):
        grupos = [i["grupo"] for i in comparar.catalogo()]
        self.assertTrue(all(grupos))
        seguidos = [g for n, g in enumerate(grupos) if not n or grupos[n - 1] != g]
        self.assertEqual(len(seguidos), len(set(seguidos)))
        self.assertEqual(len({i["clave"] for i in comparar.INDICADORES}), len(comparar.INDICADORES))

    def test_los_dos_que_se_pidieron_primero(self):
        self.assertEqual(comparar.POR_CLAVE["deslizamientos"]["nombre"], "Ordeños con deslizamientos")
        self.assertEqual(comparar.POR_CLAVE["bloqueos"]["nombre"], "Ordeños con bloqueos")
        for clave in ("deslizamientos", "bloqueos"):
            self.assertEqual((comparar.POR_CLAVE[clave]["unidad"], comparar.POR_CLAVE[clave]["mejor"]), ("%", "bajo"))

    def test_lo_de_cada_ordeno_se_guarda_plano_y_el_flujo_bajo_segun_la_sala(self):
        totales = {"ordenos": 3, "medidas": {"deslizamientos": [3, 100.0], "bajo_arranque": [2, 30.0]}}
        self.assertEqual(comparar.datos_ordenos(totales, "rotativa"),
                         {"ordenos": 3, "deslizamientos": 100.0, "deslizamientos_n": 3, "arranque_s": 30.0,
                          "arranque_s_n": 2})
        espina = comparar.datos_ordenos(totales, "convencional")
        self.assertEqual((espina["flujo_bajo"], espina["flujo_bajo_n"]), (30.0, 2))
        self.assertNotIn("arranque_s", espina)
        self.assertIsNone(comparar.datos_ordenos({"ordenos": 0, "medidas": {}}, "rotativa"))

    def armar(self, clave, a, b, salas=None):
        dia = "2026-11-03"
        datos = {t: {"produccion": {dia: prod(1000, 100)}, "ordenos": {dia: d} if d else {}}
                 for t, d in (("a", a), ("b", b))}
        res = comparar.armar(config([clave]), D(2026, 11, 1), D(2026, 11, 5), {"a": "Uno", "b": "Dos"}, datos, salas=salas)
        return res["indicadores"][0]

    def test_es_el_porcentaje_de_ordenos_en_que_paso(self):
        r = self.armar("deslizamientos", {"deslizamientos": 5000.0, "deslizamientos_n": 200},
                       {"deslizamientos": 2000.0, "deslizamientos_n": 400})
        self.assertEqual([s["resumen"] for s in r["series"]], [25.0, 5.0])
        self.assertEqual((r["no_registran"], r["en_cero"], r["sin_datos"]), ([], [], []))

    def test_lo_que_una_sala_no_registra_se_dice_aparte(self):
        r = self.armar("arranque_s", {"arranque_s": 1000.0, "arranque_s_n": 100},
                       {"flujo_bajo": 500.0, "flujo_bajo_n": 100}, salas={"a": "rotativa", "b": "convencional"})
        self.assertEqual([s["tambo"] for s in r["series"]], ["a"])
        self.assertEqual((r["no_registran"], r["sin_datos"]), (["Dos"], []))
        self.assertEqual(r["series"][0]["resumen"], 10.0)

    def test_un_cero_de_punta_a_punta_se_avisa_y_no_gana(self):
        # San José no tiene ni una retirada forzada en miles de ordeños: puede que su equipo no la registre
        r = self.armar("deslizamientos", {"deslizamientos": 500.0, "deslizamientos_n": 100},
                       {"deslizamientos": 0.0, "deslizamientos_n": 100})
        self.assertEqual(r["en_cero"], ["Dos"])
        self.assertEqual([s.get("en_cero", False) for s in r["series"]], [False, True])
        # si están todos en cero no hay nada que advertir
        r = self.armar("deslizamientos", {"deslizamientos": 0.0, "deslizamientos_n": 100},
                       {"deslizamientos": 0.0, "deslizamientos_n": 100})
        self.assertEqual(r["en_cero"], [])
        # en una medida que no es de «pasó o no pasó» un cero es un número como cualquier otro
        r = self.armar("flujo_retiro", {"flujo_retiro": 50.0, "flujo_retiro_n": 100},
                       {"flujo_retiro": 0.0, "flujo_retiro_n": 100})
        self.assertEqual(r["en_cero"], [])

    def test_lo_guardado_de_las_unidades_de_antes_no_se_usa(self):
        # antes no se guardaban el puntaje ni las horas
        self.assertNotEqual(comparar.clave_fuente("unidades", "x"), f"unidades/{comparar.VERSION}/x")
        self.assertEqual(comparar.clave_fuente("produccion", "x"), f"produccion/{comparar.VERSION}/x")

    def test_lo_de_cada_ordeno_se_lee_antes_que_las_unidades(self):
        self.assertEqual(comparar.fuentes_de(["puntaje", "deslizamientos"]), ["produccion", "ordenos", "unidades"])


class TestPedido(unittest.TestCase):
    def test_limpia_lo_que_no_conoce(self):
        c = comparar.limpiar_config({"tambos": ["a", "zz", "a"], "indicadores": ["leche_vaca", "nada"],
                                     "agrupar": "siglo", "vista": "torta", "otra": 1}, ["a", "b"])
        self.assertEqual(c, {"tambos": ["a"], "indicadores": ["leche_vaca"], "periodo": {"tipo": "ultimos", "dias": 30},
                             "agrupar": "dia", "vista": "lineas", "comun": True})

    def test_rechaza_lo_que_no_se_puede(self):
        base = {"tambos": ["a"], "indicadores": ["leche_vaca"]}
        malos = [None, {**base, "tambos": []}, {**base, "tambos": "a"}, {**base, "indicadores": ["nada"]},
                 {**base, "periodo": {"tipo": "ultimos", "dias": 0}},
                 {**base, "periodo": {"tipo": "ultimos", "dias": 1000}},
                 {**base, "periodo": {"tipo": "fechas", "desde": "2026-11-02", "hasta": "2026-11-01"}},
                 {**base, "periodo": {"tipo": "fechas", "desde": "2025-01-01", "hasta": "2026-11-01"}},
                 {**base, "periodo": {"tipo": "fechas", "desde": "ayer", "hasta": "2026-11-01"}}]
        for malo in malos:
            with self.subTest(malo=malo), self.assertRaises(comparar.ErrorDeComparacion):
                comparar.limpiar_config(malo, ["a"])

    def test_los_ultimos_dias_los_marca_el_tambo_mas_atrasado(self):
        hasta = {"a": D(2026, 12, 4), "b": D(2026, 11, 20), "c": None}
        self.assertEqual(comparar.resolver_periodo({"tipo": "ultimos", "dias": 7}, hasta, D(2026, 12, 10)),
                         (D(2026, 11, 14), D(2026, 11, 20), "b"))
        iguales = {"a": D(2026, 12, 4), "b": D(2026, 12, 4)}
        self.assertIsNone(comparar.resolver_periodo({"tipo": "ultimos", "dias": 7}, iguales, D(2026, 12, 10))[2])
        self.assertEqual(comparar.resolver_periodo({"tipo": "ultimos", "dias": 1}, {}, D(2026, 12, 10))[1],
                         D(2026, 12, 9))


class TestArmar(unittest.TestCase):
    def datos(self):
        return {"a": {"produccion": {"2026-11-02": prod(30000, 1000), "2026-11-03": prod(33000, 1100),
                                     "2026-11-09": prod(31000, 1000)}},
                "b": {"produccion": {"2026-11-03": prod(10000, 400), "2026-11-09": prod(12000, 400),
                                     "2026-11-10": prod(12000, 400)}}}

    def armar(self, c, datos=None):
        res = comparar.armar(c, D(2026, 11, 1), D(2026, 11, 15), {"a": "Uno", "b": "Dos", "c": "Tres"},
                             datos or self.datos())
        return {i["clave"]: i for i in res["indicadores"]}

    def test_solo_los_dias_que_tienen_todos(self):
        r = self.armar(config(["leche_total", "leche_vaca"]))
        total = r["leche_total"]
        self.assertEqual([p["etiqueta"] for p in total["periodos"]], ["mar 03/11", "lun 09/11"])
        self.assertEqual([s["resumen"] for s in total["series"]], [64000, 22000])
        self.assertEqual(total["comunes"], 2)
        self.assertEqual(r["leche_vaca"]["series"][0]["resumen"], round(64000 / 2100, 3))   # suma sobre suma
        self.assertEqual(r["leche_vaca"]["series"][1]["valores"], [25.0, 30.0])

    def test_cada_uno_con_los_suyos(self):
        r = self.armar(config(["leche_dia"], comun=False))["leche_dia"]
        self.assertEqual([s["n"] for s in r["series"]], [3, 3])
        self.assertEqual(r["series"][0]["valores"], [30000, 33000, 31000, None])
        self.assertIsNone(r["comunes"])

    def test_por_semana_y_por_mes(self):
        r = self.armar(config(["leche_total"], agrupar="semana", comun=False))["leche_total"]
        self.assertEqual([p["etiqueta"] for p in r["periodos"]], ["semana del lun 02/11", "semana del lun 09/11"])
        self.assertEqual(r["series"][0]["valores"], [63000, 31000])
        self.assertEqual(r["series"][0]["cuantos"], [2, 1])
        r = self.armar(config(["leche_total"], agrupar="mes", comun=False))["leche_total"]
        self.assertEqual([p["etiqueta"] for p in r["periodos"]], ["nov 2026"])

    def test_un_periodo_incompleto_dice_cuantos_dias_tiene(self):
        # sin esto, la primera y la última semana de «los últimos 30 días» se leen como una caída
        self.assertIsNone(comparar.dias_que_faltan("2026-11-02", "semana", [7, 7, 0]))
        self.assertEqual(comparar.dias_que_faltan("2026-11-02", "semana", [1, 1]), "1 día")
        self.assertEqual(comparar.dias_que_faltan("2026-11-02", "semana", [7, 5]), "5 a 7 días")
        self.assertEqual(comparar.dias_que_faltan("2026-11", "mes", [29, 29]), "29 días")
        self.assertIsNone(comparar.dias_que_faltan("2026-11", "mes", [30]))
        self.assertIsNone(comparar.dias_que_faltan("2026-11-02", "dia", [1]))
        r = self.armar(config(["leche_total"], agrupar="semana", comun=False))["leche_total"]
        self.assertTrue(all(p["dias"] for p in r["periodos"]))

    def test_un_tambo_sin_nada_no_achica_la_comparacion(self):
        r = self.armar(config(["leche_total"], tambos=("a", "b", "c")))["leche_total"]
        self.assertEqual(r["sin_datos"], ["Tres"])
        self.assertEqual(r["comunes"], 2)

    def test_un_dia_a_medio_cargar_no_cuenta_en_nada_diario(self):
        datos = self.datos()
        datos["a"]["produccion"]["2026-11-10"] = prod(600, 51, 51, 986)
        datos["a"]["rendimiento"] = {"2026-11-09": {"vph": 400.0, "vph_n": 2}, "2026-11-10": {"vph": 10.0, "vph_n": 1}}
        r = self.armar(config(["vacas_hora"], tambos=("a",)), datos)["vacas_hora"]
        self.assertEqual(r["series"][0]["valores"], [200.0])

    def test_rcs_por_mes_y_con_los_meses_de_todos(self):
        datos = {"a": {"rcs": {"controles": [{"fecha": "2026-11-05", "altas": 10, "vacas": 100},
                                             {"fecha": "2026-11-12", "altas": 30, "vacas": 100}]}},
                 "b": {"rcs": {"controles": [{"fecha": "2026-11-03", "altas": 5, "vacas": 100},
                                             {"fecha": "2026-10-03", "altas": 50, "vacas": 100}]}}}
        r = self.armar(config(["rcs_altas"]), datos)["rcs_altas"]
        self.assertEqual([p["etiqueta"] for p in r["periodos"]], ["nov 2026"])   # octubre queda fuera del período
        self.assertEqual([s["resumen"] for s in r["series"]], [20.0, 5.0])
        self.assertEqual(r["de_a"], "controles")


class TestGuardado(unittest.TestCase):
    def setUp(self):
        self.carpeta = tempfile.TemporaryDirectory()
        self.ruta = os.path.join(self.carpeta.name, "c.db")

    def tearDown(self):
        self.carpeta.cleanup()

    def test_lo_guardado_y_lo_que_falta(self):
        comparar.guardar_dato("a", "produccion/1/", D(2026, 11, 1), {"kg": 1}, D(2026, 11, 3), self.ruta)
        comparar.guardar_dato("a", "produccion/1/", D(2026, 11, 2), None, D(2026, 11, 3), self.ruta)
        fechas = [D(2026, 11, 1), D(2026, 11, 2), D(2026, 11, 4)]
        guardados = comparar.leer_guardados("a", "produccion/1/", fechas, self.ruta)
        self.assertEqual(sorted(guardados), ["2026-11-01", "2026-11-02"])
        self.assertIsNone(guardados["2026-11-02"][0])                       # leído: ese día no hay nada
        self.assertEqual(comparar.pendientes(fechas, guardados, D(2026, 11, 3), 3), [D(2026, 11, 4)])
        # la base avanzó: se vuelven a leer los últimos 2 días de lo que había
        self.assertEqual(comparar.pendientes(fechas, guardados, D(2026, 11, 8), 2), [D(2026, 11, 2), D(2026, 11, 4)])
        comparar.olvidar(["a"], D(2026, 11, 2), D(2026, 11, 9), self.ruta)
        self.assertEqual(list(comparar.leer_guardados("a", "produccion/1/", fechas, self.ruta)), ["2026-11-01"])

    def test_el_rcs_se_vuelve_a_leer_solo_si_la_base_avanzo(self):
        comparar.guardar_dato("a", "rcs/1/", comparar.TODO, {"controles": []}, D(2026, 11, 3), self.ruta)
        guardados = comparar.leer_guardados("a", "rcs/1/", [comparar.TODO], self.ruta)
        self.assertEqual(comparar.pendientes([comparar.TODO], guardados, D(2026, 11, 3), 1), [])
        self.assertEqual(comparar.pendientes([comparar.TODO], guardados, D(2026, 11, 4), 1), [comparar.TODO])

    def test_tramos(self):
        fechas = [D(2026, 11, 1), D(2026, 11, 2), D(2026, 12, 5), D(2026, 11, 3)]
        self.assertEqual([len(t) for t in comparar.tramos(fechas, 31)], [3, 1])
        self.assertEqual([len(t) for t in comparar.tramos(fechas, 2)], [2, 1, 1])

    def test_comparaciones_con_nombre(self):
        c = config(["leche_vaca"])
        primera = comparar.guardar_comparacion("  Leche   por vaca ", c, "ana", self.ruta)
        self.assertEqual(primera["nombre"], "Leche por vaca")
        otra = comparar.guardar_comparacion("leche POR vaca", {**c, "vista": "tabla"}, "beto", self.ruta)
        self.assertEqual(otra["id"], primera["id"])                          # mismo nombre: la reemplaza
        [unica] = comparar.listar_guardadas(self.ruta)
        self.assertEqual((unica["nombre"], unica["config"]["vista"], unica["usuario"]),
                         ("leche POR vaca", "tabla", "beto"))
        self.assertTrue(comparar.archivar_comparacion(primera["id"], self.ruta))
        self.assertEqual(comparar.listar_guardadas(self.ruta), [])
        self.assertFalse(comparar.archivar_comparacion(primera["id"], self.ruta))
        for malo in ("", "   ", "x" * 61, "a\nb", None):
            with self.subTest(nombre=malo), self.assertRaises(comparar.ErrorDeComparacion):
                comparar.guardar_comparacion(malo, c, "ana", self.ruta)


class TestCalculo(unittest.TestCase):
    def setUp(self):
        self.carpeta = tempfile.TemporaryDirectory()
        self.ruta = os.path.join(self.carpeta.name, "c.db")
        self.ahora = 1000.0
        self.llamadas = []

    def tearDown(self):
        self.carpeta.cleanup()

    def calculo(self, lector):
        return comparar.Calculo({"produccion": lector}, ruta=self.ruta, reloj=lambda: self.ahora, en_un_hilo=False)

    def test_lee_lo_pedido_y_lo_guarda(self):
        def lector(tambo, fechas, guardar):
            self.llamadas.append((tambo, fechas))
            for f in fechas:
                guardar(f, {"kg": f.day})
            guardar(D(2000, 1, 1), {"kg": 0})        # una fecha que nadie pidió no se guarda

        c = self.calculo(lector)
        fechas = [D(2026, 11, 2), D(2026, 11, 1)]
        self.assertEqual(c.pedir("a", "produccion", "k", fechas, D(2026, 11, 2)), 2)
        self.assertEqual(c.pedir("a", "produccion", "k", fechas, D(2026, 11, 2)), 2)   # no se duplica
        self.assertTrue(c.procesar_uno())
        self.assertFalse(c.procesar_uno())
        self.assertEqual(self.llamadas, [("a", [D(2026, 11, 1), D(2026, 11, 2)])])
        self.assertEqual(c.pedir("a", "produccion", "k", [], D(2026, 11, 2)), 0)
        # lo que está en la fila por otro pedido no hace esperar a quien ya tiene todo, ni se le cuenta
        c.pedir("a", "produccion", "k", [D(2026, 11, 3), D(2026, 11, 4)], D(2026, 11, 4))
        self.assertEqual(c.pedir("a", "produccion", "k", [], D(2026, 11, 4)), 0)
        self.assertEqual(c.pedir("a", "produccion", "k", [D(2026, 11, 3)], D(2026, 11, 4)), 1)
        self.assertEqual(len(comparar.leer_guardados("a", "k", fechas + [D(2000, 1, 1)], self.ruta)), 2)

    def test_una_falla_se_informa_y_no_se_reintenta_enseguida(self):
        def lector(tambo, fechas, guardar):
            self.llamadas.append(tambo)
            raise RuntimeError("sin conexión")

        c = self.calculo(lector)
        c.pedir("a", "produccion", "k", [D(2026, 11, 1)], D(2026, 11, 1))
        c.procesar_uno()
        self.assertEqual(c.falla("a", "produccion", "k"), "sin conexión")
        self.assertEqual(c.pedir("a", "produccion", "k", [D(2026, 11, 1)], D(2026, 11, 1)), 0)
        self.assertFalse(c.procesar_uno())
        self.ahora += comparar.ESPERA_TRAS_FALLO_S + 1
        self.assertIsNone(c.falla("a", "produccion", "k"))
        self.assertEqual(c.pedir("a", "produccion", "k", [D(2026, 11, 1)], D(2026, 11, 1)), 1)

    def test_si_el_lector_deja_dias_sin_contestar_es_una_falla(self):
        c = self.calculo(lambda tambo, fechas, guardar: None)
        c.pedir("a", "produccion", "k", [D(2026, 11, 1)], D(2026, 11, 1))
        c.procesar_uno()
        self.assertIsNotNone(c.falla("a", "produccion", "k"))

    def test_lo_pedido_mientras_se_leia_no_se_pierde(self):
        c = None

        def lector(tambo, fechas, guardar):
            self.llamadas.append(list(fechas))
            if len(self.llamadas) == 1:
                c.pedir("a", "produccion", "k", [D(2026, 11, 5)], D(2026, 11, 5))
            for f in fechas:
                guardar(f, {})

        c = self.calculo(lector)
        c.pedir("a", "produccion", "k", [D(2026, 11, 1)], D(2026, 11, 5))
        c.procesar_uno()
        c.procesar_uno()
        self.assertEqual(self.llamadas, [[D(2026, 11, 1)], [D(2026, 11, 5)]])
        self.assertIsNone(c.falla("a", "produccion", "k"))


NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)


@unittest.skipUnless(NODE, "sin Node no se prueba el JavaScript")
class TestPantalla(unittest.TestCase):
    def test_lo_que_arma_la_pantalla(self):
        ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "js", "comparar.test.js")
        res = subprocess.run([NODE, ruta], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


class TestDiseno(unittest.TestCase):
    def test_colores_titulo_y_textos(self):
        raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(raiz, "templates", "comparar.html"), encoding="utf-8") as f:
            html = f.read()
        with open(os.path.join(raiz, "static", "js", "comparar.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn(".emb .top a{display:none}", html)          # el título se ve también dentro de la app
        self.assertNotIn("text-transform:uppercase", html)
        self.assertFalse("←" in html or " · " in js or "} %" in js)
        for bloque in re.findall(r":root[^{]*\{(.*?)\n\}", html, re.S)[:2]:
            series = re.findall(r"--serie-\d:#(\w{6})", bloque)
            self.assertEqual(len(set(series)), 8)
            for s in series:                                       # sin verdes, ámbar ni rojos, que son para el estado
                rojo, verde, azul = (int(s[i:i + 2], 16) for i in (0, 2, 4))
                self.assertFalse(max(rojo, verde) - azul > 90, s)


# Las rutas, con la app de verdad y la base de mentira: ninguna prueba toca un SQL Server.
with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app  # noqa: E402
    import rutas

BASES = {"ponderosa_local": (r"localhost\DELPRO", "DDM"), "san_jose": (r"localhost\DELPRO", "SanJose")}
ULTIMO = {"ponderosa_local": "2026-11-19", "san_jose": "2026-11-17"}
KG = {"ponderosa_local": 3000.0, "san_jose": 1500.0}


ORDENO = {"dia": 0, "puesto": 1, "lado": None, "animal": 1, "comodin": 0, "kg": 10.0, "esperado": 10.0}


def ordenos_de_mentira(tambo):
    """Cuatro ordeños: en La Ponderosa uno con deslizamientos; en San José dos, y uno con bloqueos."""
    desliz, bloqueos = {"ponderosa_local": (1, 0), "san_jose": (2, 1)}[tambo]
    return [[{**ORDENO, "puesto": n + 1, "deslizamientos": int(n < desliz), "bloqueos": int(n < bloqueos)}.get(c)
             for c in unidades.COLUMNAS] for n in range(4)]


def base_de_mentira(sql, *a, tambo=None, **k):
    """Contesta las consultas de «Comparar» para la leche y para lo de cada ordeño; otra es un error de la prueba."""
    if "AS deslizamientos" in sql and "AS puesto" in sql:
        return {"columns": list(unidades.COLUMNAS), "rows": ordenos_de_mentira(tambo), "truncated": False}
    if sql in (app.resumen.SQL_ULTIMO_DIA_COMPLETO, app.resumen.SQL_ULTIMO_DIA_COMPLETO_ATRASADO):
        return {"columns": ["d"], "rows": [[ULTIMO[tambo]]], "truncated": False}
    if "AS con_leche" in sql:
        desde, hasta = [datetime.date.fromisoformat(x) for x in re.findall(r"'(\d{4}-\d{2}-\d{2})'", sql)[:2]]
        filas = [[(desde + datetime.timedelta(days=n)).isoformat(), KG[tambo], 100, 100, 100]
                 for n in range((hasta - desde).days + 1)]
        return {"columns": ["fecha", "kg", "vacas", "cerradas", "con_leche"], "rows": filas, "truncated": False}
    raise AssertionError("consulta inesperada: " + sql[:200])


class TestRutas(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.calculo = comparar.Calculo(rutas.comparar._comparar_calculo._lectores, en_un_hilo=False)
        lista = [{"id": i, "nombre": n, "produccion": False, "sala": "rotativa"}
                 for i, n in (("ponderosa_local", "Copia"), ("san_jose", "San José"))]
        for parche in (
                mock.patch.object(comparar, "RUTA_DB", os.path.join(carpeta.name, "comparar.db")),
                mock.patch.object(rutas.comparar, "_comparar_calculo", self.calculo),
                mock.patch.object(rutas.comparar, "_comparar_ultimo", {}),
                mock.patch.object(rutas.comparar, "_comparar_ultimo_hilos", {}),
                mock.patch.object(app, "_warmup", lambda *a, **k: None),
                mock.patch.object(app.tambos, "lista", lambda incluir_bajas=False: list(lista)),
                mock.patch.object(app.tambos, "conexion", lambda t: dict(zip(("server", "database"), BASES[t]))),
                mock.patch.object(app.tambos, "rebanos_de", lambda t: [1]),
                mock.patch.object(app.db, "run_query", base_de_mentira)):
            parche.start()
            self.addCleanup(parche.stop)

    def cliente(self, rol="admin", tambos=None):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = "alguien", rol
            if tambos is not None:
                s["tambos"] = tambos
        return c

    def pedido(self, **mas):
        return {"config": {"tambos": ["ponderosa_local", "san_jose"], "indicadores": ["leche_total", "leche_vaca"],
                           "periodo": {"tipo": "ultimos", "dias": 3}, **mas}}

    def comparar_hasta_el_final(self, c, cuerpo):
        r = c.post("/api/comparar/datos", json=cuerpo)
        if r.status_code == 202:
            while self.calculo.procesar_uno():
                pass
            r = c.post("/api/comparar/datos", json=cuerpo)
        return r

    def test_la_pantalla_es_solo_de_administradores(self):
        self.assertEqual(self.cliente().get("/comparar/").status_code, 200)
        self.assertEqual(self.cliente("superadmin").get("/comparar/").status_code, 200)
        self.assertEqual(self.cliente("operario").get("/comparar/").status_code, 403)
        self.assertEqual(self.cliente("operario").get("/api/comparar/opciones").status_code, 403)
        self.assertEqual(self.cliente("operario").post("/api/comparar/datos", json=self.pedido()).status_code, 403)

    def test_cada_usuario_ve_sus_tambos(self):
        ids = [t["id"] for t in self.cliente().get("/api/comparar/opciones").get_json()["tambos"]]
        self.assertEqual(ids, ["ponderosa_local", "san_jose"])
        solo = self.cliente(tambos=["san_jose"])
        self.assertEqual([t["id"] for t in solo.get("/api/comparar/opciones").get_json()["tambos"]], ["san_jose"])
        r = solo.post("/api/comparar/datos", json=self.pedido(tambos=["ponderosa_local"]))
        self.assertEqual(r.status_code, 400)
        # pidiendo los dos, le llega solo el suyo
        r = self.comparar_hasta_el_final(solo, self.pedido())
        self.assertEqual([t["id"] for t in r.get_json()["tambos"]], ["san_jose"])

    def test_un_pedido_que_no_es_json_no_entra(self):
        for ruta in ("/api/comparar/datos", "/api/comparar/recalcular", "/api/comparar/guardadas",
                     "/api/comparar/guardadas/borrar"):
            r = self.cliente().post(ruta, data="config=1", content_type="application/x-www-form-urlencoded")
            self.assertIn(r.status_code, (400, 404), ruta)

    def test_la_comparacion_se_arma_cuando_termina_de_leer(self):
        c = self.cliente()
        r = c.post("/api/comparar/datos", json=self.pedido())
        self.assertEqual((r.status_code, r.get_json()["calculando"]), (202, True))
        r = self.comparar_hasta_el_final(c, self.pedido())
        self.assertEqual(r.status_code, 200)
        datos = r.get_json()
        self.assertEqual((datos["desde"], datos["hasta"]), ("2026-11-15", "2026-11-17"))      # hasta el más atrasado
        self.assertIn("San José", datos["texto"])
        total, por_vaca = datos["indicadores"]
        self.assertEqual([s["resumen"] for s in total["series"]], [9000, 4500])
        self.assertEqual([s["resumen"] for s in por_vaca["series"]], [30, 15])
        self.assertEqual(total["comunes"], 3)

    def test_lo_que_ya_esta_se_muestra_mientras_se_lee_lo_demas(self):
        c = self.cliente()
        cuerpo = self.pedido(indicadores=["unidades_fallas", "leche_total"])
        self.assertEqual(c.post("/api/comparar/datos", json=cuerpo).status_code, 202)
        self.calculo.procesar_uno()                        # la producción de un tambo: todavía no hay nada entero
        self.assertEqual(c.post("/api/comparar/datos", json=cuerpo).status_code, 202)
        self.calculo.procesar_uno()                        # la del otro: la leche ya se puede mostrar
        r = c.post("/api/comparar/datos", json=cuerpo)
        self.assertEqual(r.status_code, 200)
        datos = r.get_json()
        self.assertEqual([i["clave"] for i in datos["indicadores"]], ["leche_total"])
        self.assertEqual([i["clave"] for i in datos["calculando"]["indicadores"]], ["unidades_fallas"])
        self.assertEqual((datos["calculando"]["faltan"], datos["calculando"]["total"]), (6, 12))

    def test_lo_de_cada_ordeno_se_compara_juntando_todas_las_unidades(self):
        cuerpo = self.pedido(indicadores=["deslizamientos", "bloqueos"])
        r = self.comparar_hasta_el_final(self.cliente(), cuerpo)
        self.assertEqual(r.status_code, 200, r.get_json())
        desliz, bloqueos = r.get_json()["indicadores"]
        self.assertEqual([s["resumen"] for s in desliz["series"]], [25.0, 50.0])
        self.assertEqual([s["resumen"] for s in bloqueos["series"]], [0.0, 25.0])
        self.assertEqual(bloqueos["en_cero"], ["Copia"])
        self.assertEqual((desliz["comunes"], r.get_json()["avisos"]), (3, []))

    def test_las_opciones_dicen_el_grupo_de_cada_cosa(self):
        opciones = self.cliente().get("/api/comparar/opciones").get_json()["indicadores"]
        desliz = next(i for i in opciones if i["clave"] == "deslizamientos")
        self.assertTrue(desliz["grupo"])
        self.assertEqual(next(i for i in opciones if i["clave"] == "arranque_s")["solo"], "rotativa")

    def test_lo_ya_leido_no_se_vuelve_a_leer_salvo_que_se_pida(self):
        c = self.cliente()
        self.comparar_hasta_el_final(c, self.pedido())
        self.assertEqual(c.post("/api/comparar/datos", json=self.pedido()).status_code, 200)
        self.assertEqual(c.post("/api/comparar/recalcular", json=self.pedido()).status_code, 200)
        self.assertEqual(c.post("/api/comparar/datos", json=self.pedido()).status_code, 202)

    def test_una_base_que_no_contesta_se_avisa_y_no_traba(self):
        def caida(sql, *a, tambo=None, **k):
            if tambo == "san_jose":
                raise RuntimeError("no se pudo conectar")
            return base_de_mentira(sql, tambo=tambo)
        with mock.patch.object(app.db, "run_query", caida):
            r = self.comparar_hasta_el_final(self.cliente(), self.pedido())
        self.assertEqual(r.status_code, 200)
        self.assertIn("San José", " ".join(r.get_json()["avisos"]))
        self.assertEqual(r.get_json()["indicadores"][0]["sin_datos"], ["San José"])

    def test_con_la_base_ocupada_el_pedido_no_se_queda_esperando(self):
        suelta = threading.Event()

        def ocupada(sql, *a, tambo=None, **k):
            if tambo == "san_jose":
                suelta.wait(10)
            return base_de_mentira(sql, tambo=tambo)

        c = self.cliente()
        with mock.patch.object(app.db, "run_query", ocupada), mock.patch.object(rutas.comparar, "_COMPARAR_ULTIMO_ESPERA_S", 0.1):
            r = c.post("/api/comparar/datos", json=self.pedido())
            self.assertEqual((r.status_code, r.get_json()["calculando"]), (202, True))
            suelta.set()
            for hilo in list(rutas.comparar._comparar_ultimo_hilos.values()):
                hilo.join(5)
            r = self.comparar_hasta_el_final(c, self.pedido())
        self.assertEqual(r.status_code, 200)
        self.assertEqual([s["tambo"] for s in r.get_json()["indicadores"][0]["series"]], ["ponderosa_local", "san_jose"])

    def test_guardar_ver_y_sacar(self):
        c = self.cliente()
        r = c.post("/api/comparar/guardadas", json={"nombre": "  Leche  ", **self.pedido()})
        self.assertEqual((r.status_code, r.get_json()["nombre"]), (200, "Leche"))
        ident = r.get_json()["id"]
        self.assertEqual([g["nombre"] for g in c.get("/api/comparar/guardadas").get_json()["guardadas"]], ["Leche"])
        # quien no ve uno de sus tambos no la ve ni la saca
        solo = self.cliente(tambos=["san_jose"])
        self.assertEqual(solo.get("/api/comparar/guardadas").get_json()["guardadas"], [])
        self.assertEqual(solo.post("/api/comparar/guardadas/borrar", json={"id": ident}).status_code, 404)
        r = solo.post("/api/comparar/guardadas", json={"nombre": "leche", **self.pedido()})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(c.post("/api/comparar/guardadas/borrar", json={"id": ident}).status_code, 200)
        self.assertEqual(c.get("/api/comparar/guardadas").get_json()["guardadas"], [])


if __name__ == "__main__":
    unittest.main()
