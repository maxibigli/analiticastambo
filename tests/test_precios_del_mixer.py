# -*- coding: utf-8 -*-
"""Los precios de los insumos salen de MixerOne y la planilla completa los que falten; «Costo por litro» y «Litros
libres» avisan cuando dejan vacas afuera o usan un precio estimado (pedido del tambo, lun 07/12/2026).

El problema que lo motivó: sin precio para el Silo Cebada la ración ALTA no tiene costo, las dos tarjetas salían solo del
Rodeo 4 (el de baja) y no lo decían.

Sin red ni base: MixerOne va de mentira y la configuración, en una carpeta temporal. `app` se importa sin arrancar sus
hilos (en la PC de desarrollo el tambo por defecto apunta a la base de producción).

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_precios_del_mixer -v
"""
import datetime
import os
import tempfile
import threading
import unittest
from unittest import mock

import alimentacion
import configuracion_tambo
import precios_alimentos
import tablero
from proveedores import mixerone
from tests import test_datos_vencidos as de_vencidos
from tests import test_mixerone as de_mixerone

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

TAMBO = "ponderosa_local"
DIA_1, DIA_2 = datetime.date(2026, 12, 1), datetime.date(2026, 12, 2)


def fila(nombre, usd_tn, estimado=False, via="usd", precio_kg=None):
    """Una fila de la planilla como la deja `precios_alimentos.leer`, con el dólar a 1.500."""
    return {"nombre": nombre, "precio_kg": precio_kg if precio_kg is not None else usd_tn * 1.5,
            "usd_tn": usd_tn, "via": via, "estimado": estimado, "notas": None}


def planilla(*filas, **cambios):
    base = {"error": None, "ruta": "x", "archivo": "x.xlsx", "tipo_cambio": 1500.0, "precio_litro": 525.0,
            "leche_usd_litro": 0.35, "leche_estimada": False, "leche_via": "usd",
            "precios": {precios_alimentos._norm(f["nombre"]): f for f in filas}}
    return {**base, **cambios}


def del_mixer(*pares):
    return [{"nombre": nombre, "usd_tn": usd_tn} for nombre, usd_tn in pares]


def con_mixer(base, *pares):
    return precios_alimentos.aplicar_precios_del_mixer(base, del_mixer(*pares))


# Maíz del mixer, heno de la planilla (estimado) y la cebada sin precio en ningún lado: el caso real.
PRECIOS = con_mixer(planilla(fila("Heno", 100, estimado=True)), ("Silo Maiz", 50.0))

_MEZCLAS = {"ALTA": (("Silo Maiz", 600), ("Silo Cebada", 400)),
            "BAJA": (("Silo Maiz", 900), ("Heno", 100)),
            "SOLO MAIZ": (("Silo Maiz", 1000),)}


def consumos(recetas_rodeo_1=("ALTA", "ALTA")):
    """Dos días: el Rodeo 1 (400 vacas) come la receta que se diga cada día y el Rodeo 4 (100 vacas), la BAJA."""
    cargas, descargas = [], []
    for i, (dia, receta) in enumerate(zip((DIA_1, DIA_2), recetas_rodeo_1)):
        for lote, nombre, kg in (("RODEO 1", receta, 23000), ("RODEO 4", "BAJA", 5000)):
            operacion = f"{lote}-{i}"
            cargas += [{"operacion": operacion, "receta": nombre, "ingrediente": ingrediente, "kg": k, "ms_pct": 40}
                       for ingrediente, k in _MEZCLAS[nombre]]
            descargas.append({"operacion": operacion, "lote": lote, "kg": kg, "fecha": f"{dia.isoformat()}T08:00:00"})
    return {"cargas": cargas, "descargas": descargas}


def _tabla(columnas, filas):
    return {"columns": columnas, "rows": filas}


PROD_DIA = _tabla(["fecha", "grupo", "nombre", "vacas", "kg_leche"],
                  [[d.isoformat(), oid, f"Rodeo {oid}", vacas, kg]
                   for d in (DIA_1, DIA_2) for oid, vacas, kg in ((1, 400, 16000), (4, 100, 2500))])
PROD_VACA = _tabla(["rp", "animal", "grupo", "dias", "kg_leche", "dim", "lactancia"],
                   [[11, 11, 1, 2, 80, 100, 2], [44, 44, 4, 2, 50, 250, 2]])
SOLIDOS = _tabla(["rp", "controles", "grasa", "proteina", "lactosa", "controles_lactosa", "ultimo"],
                 [[11, 1, 3.8, 3.4, None, 0, "2026-11-20"], [44, 1, 4.0, 3.6, None, 0, "2026-11-20"]])
GRUPOS = [{"oid": oid, "nombre": f"Rodeo {oid}", "numero": oid, "es_ordene": True, "cabezas": cabezas}
          for oid, cabezas in ((1, 400), (4, 100))]
LOTES = {1: "Rodeo 1", 4: "Rodeo 4"}      # el mapeo guardado; el mixer los escribe en mayúsculas


def economia(precios=PRECIOS, recetas_rodeo_1=("ALTA", "ALTA")):
    comida = consumos(recetas_rodeo_1)
    ms, _ = alimentacion.ms_por_lote_dia(comida)
    costo, diagnostico = alimentacion.costo_por_lote_dia(comida, precios["precios"])
    diagnostico["precios"] = precios_alimentos.resumen(
        datos=precios, estimados_en_uso=diagnostico.get("ingredientes_estimados"))
    return alimentacion.analizar(PROD_DIA, PROD_VACA, SOLIDOS, ms, GRUPOS, LOTES, diagnostico,
                                 costo_lote_dia=costo, precio_litro=525.0)["economia"]


class Parchable(unittest.TestCase):
    def parchar(self, objeto, nombre, valor):
        parche = mock.patch.object(objeto, nombre, valor)
        parche.start()
        self.addCleanup(parche.stop)

    def carpeta(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        return temporal.name


# --- El proveedor ----------------------------------------------------------------------------------------------------

class QuienUsaLosPreciosDeMixerOne(de_mixerone.Base):
    def test_la_ponderosa_si_sin_configurar_nada_y_los_demas_no(self):
        for tambo, usa in (("ponderosa", True), ("ponderosa_local", True),
                           ("san_jose", False), ("lamartina_local", False)):
            with self.subTest(tambo=tambo):
                self.assertIs(mixerone.usa_precios_en_usd_tn(tambo), usa)

    def test_lo_elegido_en_configuracion_manda(self):
        configuracion_tambo.guardar("ponderosa", {"precios_mixerone": "no"})
        configuracion_tambo.guardar("san_jose", {"precios_mixerone": "usd_tn"})
        self.assertFalse(mixerone.usa_precios_en_usd_tn("ponderosa"))
        self.assertTrue(mixerone.usa_precios_en_usd_tn("san_jose"))

    def test_trae_solo_los_alimentos_con_precio_cargado_y_solo_lee(self):
        self.assertEqual(self.p.precios(), [{"nombre": "Cascara de Soja", "usd_tn": 225.0}])   # el agua va en 0
        self.assertEqual([ruta for _metodo, ruta in self.api.metodos], ["foods/getbyfilter"])

    def test_si_el_tambo_no_los_usa_ni_consulta(self):
        configuracion_tambo.guardar("ponderosa", {"precios_mixerone": "no"})
        self.assertEqual(self.p.precios(), [])
        self.assertEqual(self.api.llamadas, [])


# --- La planilla completa lo que falta -------------------------------------------------------------------------------

class SumarLosPreciosDelMixerALaPlanilla(unittest.TestCase):
    def test_el_del_mixer_manda_y_se_pasa_a_pesos(self):
        pr = con_mixer(planilla(fila("Silo Maiz", 40, estimado=True)), ("Silo Maiz", 50.0))
        maiz = pr["precios"]["silo maiz"]
        self.assertEqual((maiz["precio_kg"], maiz["usd_tn"], maiz["via"], maiz["estimado"]),
                         (75.0, 50.0, "mixer", False))
        self.assertTrue(pr["usa_mixer"])

    def test_la_planilla_completa_los_que_el_mixer_no_tiene(self):
        pr = con_mixer(planilla(fila("Silo Cebada", 80, estimado=True)), ("Silo Maiz", 50.0))
        self.assertEqual(sorted(pr["precios"]), ["silo cebada", "silo maiz"])
        self.assertTrue(pr["precios"]["silo cebada"]["estimado"])

    def test_un_precio_puesto_en_pesos_en_la_planilla_no_se_pisa(self):
        pr = con_mixer(planilla(fila("Silo Maiz", None, via="manual", precio_kg=90.0)), ("Silo Maiz", 50.0))
        self.assertEqual((pr["precios"]["silo maiz"]["precio_kg"], pr["precios"]["silo maiz"]["via"]), (90.0, "manual"))

    def test_el_mismo_ingrediente_escrito_distinto_es_el_mismo(self):
        pr = con_mixer(planilla(fila("Silo Maiz", 40)), ("SILO MAÍZ ", 50.0))
        self.assertEqual(list(pr["precios"]), ["silo maiz"])
        self.assertEqual(pr["precios"]["silo maiz"]["usd_tn"], 50.0)

    def test_un_cero_o_un_vacio_no_es_un_precio(self):
        pr = con_mixer(planilla(fila("Silo Maiz", 40)), ("Silo Maiz", 0), ("Heno", None), ("", 30.0))
        self.assertEqual(list(pr["precios"]), ["silo maiz"])
        self.assertEqual(pr["precios"]["silo maiz"]["via"], "usd")

    def test_sin_dolar_queda_la_planilla_y_se_avisa(self):
        base = planilla(fila("Heno", 100), tipo_cambio=None)
        pr = con_mixer(base, ("Silo Maiz", 50.0))
        self.assertEqual(list(pr["precios"]), ["heno"])
        self.assertTrue(pr["mixer_sin_dolar"])
        self.assertIn("dólar", precios_alimentos.resumen(datos=pr)["aviso_mixer"])

    def test_sin_precios_del_mixer_no_cambia_nada(self):
        base = planilla(fila("Heno", 100))
        self.assertIs(precios_alimentos.aplicar_precios_del_mixer(base, []), base)

    def test_no_toca_la_planilla_que_esta_cacheada(self):
        base = planilla(fila("Silo Maiz", 40))
        con_mixer(base, ("Silo Maiz", 50.0), ("Heno", 10.0))
        self.assertEqual(list(base["precios"]), ["silo maiz"])
        self.assertEqual(base["precios"]["silo maiz"]["usd_tn"], 40)
        self.assertNotIn("usa_mixer", base)

    def test_el_resumen_dice_si_mixerone_no_contesto(self):
        r = precios_alimentos.resumen(datos={**planilla(fila("Heno", 100)), "mixer_error": "sin conexión"})
        self.assertIn("MixerOne", r["aviso_mixer"])
        self.assertIn("sin conexión", r["aviso_mixer"])
        self.assertIsNone(precios_alimentos.resumen(datos=PRECIOS)["aviso_mixer"])

    def test_el_aviso_de_estimados_manda_a_cargarlo_en_mixerone_o_en_la_planilla(self):
        aviso = precios_alimentos.resumen(datos=PRECIOS, estimados_en_uso=["Heno"])["aviso_estimado"]
        self.assertIn("Heno", aviso)
        self.assertIn("MixerOne", aviso)


# --- El costo y la economía ------------------------------------------------------------------------------------------

class ElCostoDiceQueLeFalta(unittest.TestCase):
    def test_por_lote_quedan_los_que_faltan_los_estimados_y_los_del_mixer(self):
        costo, dg = alimentacion.costo_por_lote_dia(consumos(), PRECIOS["precios"])
        self.assertEqual({lote for lote, _fecha in costo}, {"RODEO 4"})
        self.assertEqual(dg["faltan_por_lote"], {"RODEO 1": ["Silo Cebada"]})
        self.assertEqual(dg["estimados_por_lote"], {"RODEO 4": ["Heno"]})
        self.assertEqual(dg["ingredientes_del_mixer"], ["Silo Maiz"])


class LaEconomiaDiceLoQueDejaAfuera(unittest.TestCase):
    def test_las_vacas_cuya_racion_no_tiene_precio_se_cuentan_y_se_dice_cual_falta(self):
        ec = economia()
        self.assertEqual((ec["vacas"], ec["vacas_sin_costo"], ec["vacas_analizadas"]), (100, 400, 500))
        self.assertEqual(ec["falta_precio_de"], ["Silo Cebada"])
        self.assertEqual(ec["precios_estimados"], ["Heno"])

    def test_los_dias_sin_costo_de_un_rodeo_cuentan_en_proporcion(self):
        ec = economia(recetas_rodeo_1=("ALTA", "SOLO MAIZ"))
        self.assertEqual(ec["vacas_sin_costo"], 200)
        self.assertEqual(ec["falta_precio_de"], ["Silo Cebada"])

    def test_con_todo_valorizado_no_falta_nada(self):
        precios = con_mixer(planilla(fila("Heno", 100), fila("Silo Cebada", 80)), ("Silo Maiz", 50.0))
        ec = economia(precios)
        self.assertEqual((ec["vacas_sin_costo"], ec["falta_precio_de"], ec["precios_estimados"]), (0, [], []))

    def test_sin_ningun_costo_dice_que_ingredientes_cargar_y_donde(self):
        ec = economia(con_mixer(planilla(), ("Silo Maiz", 50.0)))       # la BAJA llega solo al 90 %
        self.assertIsNone(ec["costo_por_litro"])
        self.assertEqual(ec["falta_precio_de"], ["Silo Cebada", "Heno"])          # primero el que más pesa
        self.assertIn("«Silo Cebada»", ec["falta"])
        self.assertIn("MixerOne", ec["falta"])


class LoQueAvisanLasDosTarjetas(unittest.TestCase):
    def avisos(self, precios=None, **economia_):
        return alimentacion.avisos_de_plata(economia_, {"precios": precios or {}})

    def test_vacas_afuera_y_que_precio_falta(self):
        a = self.avisos(vacas_analizadas=1700, vacas_sin_costo=1500, falta_precio_de=["Silo Cebada"])
        self.assertEqual(a["costo_litro"], "No incluye 1.500 de 1.700 vacas: falta el precio de «Silo Cebada»")
        self.assertEqual(a["litros_libres_pct"], a["costo_litro"])

    def test_con_muchos_faltantes_nombra_tres(self):
        a = self.avisos(vacas_analizadas=100, vacas_sin_costo=50, falta_precio_de=["A", "B", "C", "D", "E"])
        self.assertIn("«A», «B», «C» y 2 más", a["costo_litro"])

    def test_menos_del_uno_por_ciento_no_es_para_avisar(self):
        a = self.avisos(vacas_analizadas=1700, vacas_sin_costo=14, falta_precio_de=["Heno"])
        self.assertEqual(a, {"costo_litro": None, "litros_libres_pct": None})

    def test_precios_estimados(self):
        a = self.avisos(vacas_analizadas=100, vacas_sin_costo=0, precios_estimados=["Heno", "Sal"])
        self.assertEqual(a["costo_litro"], "Con precios estimados: «Heno» y «Sal»")

    def test_el_precio_de_la_leche_estimado_solo_toca_a_litros_libres(self):
        a = self.avisos(precios={"leche_estimada": True}, vacas_analizadas=100, vacas_sin_costo=0)
        self.assertIsNone(a["costo_litro"])
        self.assertEqual(a["litros_libres_pct"], "El precio de la leche es estimado")

    def test_si_mixerone_no_contesto_o_falta_el_dolar_se_dice(self):
        for precios, palabra in (({"mixer_error": "sin conexión"}, "MixerOne"), ({"mixer_sin_dolar": True}, "dólar")):
            with self.subTest(precios=precios):
                self.assertIn(palabra, self.avisos(precios=precios)["costo_litro"])

    def test_sin_datos_no_inventa_avisos(self):
        nada = {"costo_litro": None, "litros_libres_pct": None}
        self.assertEqual(alimentacion.avisos_de_plata({}, None), nada)
        self.assertEqual(alimentacion.avisos_de_plata(None, {}), nada)


# --- La aplicación ---------------------------------------------------------------------------------------------------

class Proveedor:
    """Un sistema de mixer de mentira: define `precios` solo si se le dan (Haasten no los da)."""

    def __init__(self, precios=None, error=None):
        if precios is not None or error:
            def pedir():
                if error:
                    raise mixerone.MixerOneError(error)
                return precios
            self.precios = pedir

    def consumos(self, desde, hasta):
        return consumos()


class ConApp(Parchable):
    def setUp(self):
        self.proveedor = Proveedor(precios=del_mixer(("Silo Maiz", 50.0)))
        self.parchar(configuracion_tambo, "_RUTA", os.path.join(self.carpeta(), "cfg.json"))
        self.parchar(mixerone, "_variable", {}.get)
        self.parchar(app, "_cache", {})
        self.parchar(app, "_fallos", {})
        self.parchar(app, "_warmup", lambda *a, **k: None)
        # La conversión también pide las entregas de la usina: nunca la de verdad.
        self.parchar(app, "_laser_traer", lambda cx: {"entregas": [], "actual": [], "anterior": []})
        self.parchar(app, "_precios_del_tambo", lambda tambo: planilla(fila("Heno", 100, estimado=True)))
        self.parchar(app.proveedores, "de", lambda tambo: self.proveedor)
        self.parchar(app.db, "run_query", lambda sql, **k: {"columns": [], "rows": []})
        self.parchar(app.conciliacion, "ultimo_dia_completo", lambda data: {"fecha": DIA_2.isoformat()})


class LaAplicacionUsaLosPreciosDelMixer(ConApp):
    def test_para_costear_se_suman_los_del_mixer_a_la_planilla(self):
        pr = app._precios_para_costear(TAMBO)
        self.assertEqual(pr["precios"]["silo maiz"]["via"], "mixer")
        self.assertIn("heno", pr["precios"])

    def test_un_sistema_que_no_da_precios_deja_la_planilla(self):
        self.proveedor = Proveedor()
        pr = app._precios_para_costear(TAMBO)
        self.assertEqual(list(pr["precios"]), ["heno"])
        self.assertNotIn("usa_mixer", pr)

    def test_si_el_mixer_falla_se_sigue_con_la_planilla_y_se_dice(self):
        self.proveedor = Proveedor(error="sin conexión")
        pr = app._precios_para_costear(TAMBO)
        self.assertEqual(list(pr["precios"]), ["heno"])
        self.assertIn("sin conexión", pr["mixer_error"])

    def test_la_eficiencia_de_conversion_se_valoriza_con_ellos(self):
        data = app._traer_conversion(TAMBO, None, 28)
        self.assertEqual({k.split("|")[0] for k in data["costo"]}, {"RODEO 4"})
        self.assertTrue(data["diagnostico"]["precios"]["usa_mixer"])

    def test_la_conversion_historica_y_la_ficha_del_animal_tambien(self):
        historica = rutas.alimentacion._traer_conversion_historica(TAMBO, None, datetime.date(2026, 11, 1))
        self.assertTrue(historica["costo"])
        self.assertTrue(historica["precios"]["usa_mixer"])
        costo, _precio_litro, resumen = rutas.animal._costo_mixer(TAMBO, datetime.date(2026, 11, 1), DIA_2)
        self.assertTrue(costo)
        self.assertTrue(resumen["usa_mixer"])


class ElTamboEligeSiSeUsan(ConApp):
    def setUp(self):
        super().setUp()
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["rol"], sesion["usuario"] = "admin", "x"

    def en_uso(self, tambo):
        return self.cliente.get(f"/api/configuracion?tambo={tambo}").get_json()["config"]["precios_mixerone_en_uso"]

    def guardar(self, valor, tambo=TAMBO):
        return self.cliente.post(f"/api/configuracion?tambo={tambo}", json={"precios_mixerone": valor})

    def test_la_pantalla_sabe_si_se_estan_usando(self):
        self.assertEqual((self.en_uso(TAMBO), self.en_uso("lamartina_local")), ("usd_tn", "no"))

    def test_se_guarda_y_se_tira_lo_calculado_con_lo_de_antes(self):
        app._cache[f"{TAMBO}:alim_conversion:x"] = (0, {})
        r = self.guardar("no")
        self.assertEqual(r.get_json()["config"]["precios_mixerone_en_uso"], "no")
        self.assertNotIn(f"{TAMBO}:alim_conversion:x", app._cache)

    def test_solo_acepta_las_dos_opciones(self):
        self.assertEqual(self.guardar("pesos_por_kg").status_code, 400)
        self.assertEqual(self.en_uso(TAMBO), "usd_tn")


# --- El Tablero ------------------------------------------------------------------------------------------------------

class LaTarjetaLlevaElAviso(Parchable):
    def setUp(self):
        carpeta = self.carpeta()
        self.parchar(tablero, "_RUTA", os.path.join(carpeta, "umbrales.json"))
        self.parchar(tablero, "_RUTA_LECTURAS", os.path.join(carpeta, "lecturas.json"))

    def armar(self, valores, lecturas=None, incluir_resumen=False):
        config = tablero.config_de("t")
        config["costo_litro"] = {**config["costo_litro"], "incluir_resumen": incluir_resumen}
        return tablero.armar(valores, config=config, lecturas=lecturas)

    def tarjeta(self, armado):
        return {t["clave"]: t for t in armado["tarjetas"]}["costo_litro"]

    def test_va_con_el_numero(self):
        armado = self.armar({"costo_litro": {"valor": 100.0, "aviso": "Falta X"}})
        self.assertEqual(self.tarjeta(armado)["aviso"], "Falta X")

    def test_sin_numero_no_hay_aviso_porque_la_tarjeta_ya_dice_que_falta(self):
        armado = self.armar({"costo_litro": {"valor": None, "falta": "Falta X", "aviso": "Falta X"}})
        self.assertIsNone(self.tarjeta(armado)["aviso"])

    def test_la_ultima_lectura_buena_conserva_su_aviso(self):
        tablero.guardar_lecturas("t", {"costo_litro": {"valor": 100.0, "aviso": "Falta X"}})
        t = self.tarjeta(self.armar({}, lecturas=tablero.lecturas_de("t")))
        self.assertEqual((t["valor"], t["viejo"], t["aviso"]), (100.0, True, "Falta X"))

    def test_el_resumen_que_se_manda_tambien_lo_dice(self):
        armado = self.armar({"costo_litro": {"valor": 100.0, "aviso": "Falta <X>"}}, incluir_resumen=True)
        self.assertIn("⚠ Falta <X>", tablero.texto_resumen(armado))
        self.assertIn("Falta &lt;X&gt;", tablero.html_resumen(armado))


class ElTableroPoneElAviso(de_vencidos.TableroBase):
    def test_las_dos_tarjetas_de_plata_dicen_lo_que_dejan_afuera(self):
        self.parchar(app.alimentacion, "analizar", lambda *a, **k: {
            "economia": {"costo_por_litro": 100.0, "pct_litros_libres": 40.0, "vacas": 100,
                         "vacas_analizadas": 500, "vacas_sin_costo": 400, "falta_precio_de": ["Silo Cebada"]},
            "resumen": {}})
        self.parchar(app, "_ultimo_dia_datos", lambda tambo, herd=None, **opciones: de_vencidos.ANCLA)
        self.sembrar()
        valores = app._valores_tablero(de_vencidos.TAMBO)
        for clave in ("costo_litro", "litros_libres_pct"):
            with self.subTest(tarjeta=clave):
                self.assertIn("No incluye 400 de 500 vacas", valores[clave]["aviso"])
        self.assertIsNone(valores["conversion_lce"].get("aviso"))


if __name__ == "__main__":
    unittest.main()
