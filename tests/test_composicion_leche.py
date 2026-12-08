"""Grasa, proteína y lactosa: del control lechero, de la usina o cargadas a mano (pedido del tambo, 07/12/2026).

La regla que importa: que falte ese dato NUNCA deja el análisis del mixer vacío. Los números de abajo están hechos a mano
(no llamando a la función que se prueba).

Sin red ni base de DelPro: `app` se importa sin arrancar sus hilos (en la PC de desarrollo el tambo por defecto apunta a la
base de producción) y La Serenísima es de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_composicion_leche -v
"""
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import alimentacion
import composicion_leche
import configuracion_tambo
import conversion_historica
import laserenisima
from tests import test_datos_vencidos as vencidos

NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)
D1, D2 = datetime.date(2026, 11, 1), datetime.date(2026, 11, 2)
USINA = {"grasa": 3.7, "proteina": 3.2, "lactosa": 5.0}
A_MANO = {"grasa": 3.5, "proteina": 3.1, "lactosa": 4.8}


def _tabla(columnas, filas):
    return {"columns": columnas, "rows": filas}


def entrega(fecha, litros, grasa, proteinas, lactosa=None):
    return {"fecha": fecha, "litros": litros, "grasa": grasa, "proteinas": proteinas, "lactosa": lactosa}


class LoQueInformaLaUsina(unittest.TestCase):
    ENTREGAS = [entrega("20/10/2026", 20000, 5.0, 4.0, 5.5),       # antes del período
                entrega("5/11/2026", 10000, 3.6, 3.1, 4.9),
                entrega("10/11/2026", 30000, 4.0, 3.3, 5.1),
                entrega("12/11/2026", 20000, None, None)]          # sin análisis todavía

    def test_promedia_las_entregas_del_periodo_pesadas_por_sus_litros(self):
        u = composicion_leche.de_la_usina(self.ENTREGAS, D1, datetime.date(2026, 11, 28))
        self.assertAlmostEqual(u["grasa"], 3.9)                    # (3,6×1 + 4,0×3) ÷ 4
        self.assertAlmostEqual(u["proteina"], 3.25)
        self.assertAlmostEqual(u["lactosa"], 5.05)
        self.assertEqual((u["entregas"], u["desde"], u["hasta"], u["fuera_del_periodo"]),
                         (2, "2026-11-05", "2026-11-10", False))

    def test_sin_entregas_en_el_periodo_usa_las_ultimas_y_lo_dice(self):
        u = composicion_leche.de_la_usina(self.ENTREGAS, datetime.date(2026, 7, 1), datetime.date(2026, 7, 28))
        self.assertTrue(u["fuera_del_periodo"])
        self.assertEqual((u["entregas"], u["desde"], u["hasta"]), (3, "2026-10-20", "2026-11-10"))

    def test_la_lactosa_sale_solo_de_las_entregas_que_la_traen(self):
        u = composicion_leche.de_la_usina([entrega("5/11/2026", 10000, 3.6, 3.1),
                                           entrega("6/11/2026", 10000, 3.8, 3.3, 5.0)], D1, datetime.date(2026, 11, 28))
        self.assertAlmostEqual(u["lactosa"], 5.0)
        self.assertAlmostEqual(u["grasa"], 3.7)

    def test_sin_ningun_analisis_no_hay_dato(self):
        for entregas in ([], None, [entrega("5/11/2026", 10000, None, None)], [entrega("sin fecha", 1, 3.0, 3.0)]):
            with self.subTest(entregas=entregas):
                self.assertIsNone(composicion_leche.de_la_usina(entregas, D1, D2))

    def test_por_mes_cada_mes_con_lo_suyo(self):
        meses = composicion_leche.usina_por_mes(self.ENTREGAS)
        self.assertEqual(sorted(meses), ["2026-10", "2026-11"])
        self.assertAlmostEqual(meses["2026-10"]["grasa"], 5.0)
        self.assertAlmostEqual(meses["2026-11"]["grasa"], 3.9)


class LoCargadoAMano(unittest.TestCase):
    def test_hacen_falta_la_grasa_y_la_proteina(self):
        self.assertIsNone(composicion_leche.a_mano({"solidos_grasa": 3.5}))
        self.assertIsNone(composicion_leche.a_mano({}))

    def test_la_lactosa_es_opcional(self):
        self.assertEqual(composicion_leche.a_mano({"solidos_grasa": 3.5, "solidos_proteina": 3.1}),
                         {"grasa": 3.5, "proteina": 3.1, "lactosa": None})


class CualFuenteManda(unittest.TestCase):
    def elegida(self, fuente, del_control=None, usina=None, manual=None):
        composicion = {"fuente": fuente, "usina": usina, "manual": manual}
        return composicion_leche.elegir(composicion, del_control)[1]

    def test_la_elegida_es_la_primera_y_las_demas_la_respaldan(self):
        casos = [("control", ("control", "usina", "manual")),
                 ("usina", ("usina", "control", "manual")),
                 ("manual", ("manual", "control", "usina"))]
        for fuente, orden in casos:
            disponibles = {"control": "c", "usina": "u", "manual": "m"}
            for esperada in orden:
                with self.subTest(fuente=fuente, queda=sorted(disponibles)):
                    self.assertEqual(self.elegida(fuente, disponibles.get("control"), disponibles.get("usina"),
                                                  disponibles.get("manual")), esperada)
                del disponibles[esperada]
            self.assertIsNone(self.elegida(fuente))


GRUPOS = [{"oid": 1, "nombre": "Rodeo 1", "numero": 1, "cabezas": 400, "es_ordene": True}]
# 400 vacas, dos días de 16.000 kg de leche y 9.200 kg de materia seca: 40 kg de leche y 23 de MS por vaca.
PROD_DIA = _tabla(["grupo", "fecha", "vacas", "kg_leche"], [[1, "2026-11-01", 400, 16000.0], [1, "2026-11-02", 400, 16000.0]])
PROD_VACA = _tabla(["rp", "grupo", "kg_leche", "dias", "lactancia", "dim"],
                   [[11, 1, 80.0, 2, 2, 100], [22, 1, 60.0, 2, 3, 200]])     # 40 y 30 kg por día
COLUMNAS = ["rp", "controles", "grasa", "proteina", "lactosa", "controles_lactosa", "ultimo"]
SIN_CONTROL = _tabla(COLUMNAS, [])
UNA_CONTROLADA = _tabla(COLUMNAS, [[11, 1, 4.0, 3.4, None, 0, "2026-10-20"]])
MS = {("RODEO 1", D1): 9200.0, ("RODEO 1", D2): 9200.0}
COSTO = {("RODEO 1", D1): 3_680_000.0, ("RODEO 1", D2): 3_680_000.0}


def composicion(fuente="control", usina=None, manual=None):
    return {"fuente": fuente, "usina": usina, "manual": manual}


def analizar(solidos=SIN_CONTROL, comp=None, ms=MS, costo=COSTO, grupos=GRUPOS, lotes=None, prod_dia=PROD_DIA):
    return alimentacion.analizar(prod_dia, PROD_VACA, solidos, ms, grupos, lotes or {1: "Rodeo 1"},
                                 costo_lote_dia=costo, precio_litro=525.0, composicion=comp)


class ElAnalisisNoQuedaVacio(unittest.TestCase):
    def test_sin_grasa_ni_proteina_el_grupo_sale_igual(self):
        r = analizar()
        g = r["grupos"][0]
        self.assertEqual((g["kg_ms_vaca_dia"], g["kg_leche_vaca_dia"], g["confiable"]), (23.0, 40.0, True))
        self.assertAlmostEqual(g["conversion_leche"], 40 / 23, delta=0.001)
        self.assertEqual((g["conversion"], g["conversion_lce"], g["pct_solidos"], g["fuente_solidos"]),
                         (None, None, None, None))
        self.assertEqual(r["cobertura"]["fuera"], [])
        self.assertEqual(r["cobertura"]["pct"], 100)

    def test_y_los_totales_del_tambo_tambien(self):
        r = analizar()
        self.assertEqual(r["resumen"]["kg_ms_total"], 18400)
        self.assertAlmostEqual(r["resumen"]["conversion_leche_tambo"], 40 / 23, delta=0.001)
        self.assertEqual((r["resumen"]["conversion_tambo"], r["resumen"]["conversion_lce_tambo"]), (None, None))
        self.assertEqual(r["resumen"]["grupos_con_solidos"], 0)

    def test_y_el_costo_y_los_litros_libres(self):
        ec = analizar()["economia"]
        self.assertTrue(ec["hay_costo"])
        self.assertEqual(ec["costo_vaca_dia"], 9200.0)                    # 7.360.000 ÷ 800 vacas-día
        self.assertEqual(ec["litros_libres"], 22.5)                       # 40 − 9.200 ÷ 525
        v = {f["rp"]: f for f in analizar()["vacas"]}
        self.assertEqual(v[11]["kg_ms_dia"], 23.0)
        self.assertAlmostEqual(v[11]["conversion_leche"], 40 / 23, delta=0.001)
        self.assertIsNone(v[11]["conversion"])


class LaFuenteElegida(unittest.TestCase):
    def test_sin_control_toma_lo_de_la_usina(self):
        r = analizar(comp=composicion(usina=USINA, manual=A_MANO))
        g = r["grupos"][0]
        self.assertEqual(g["fuente_solidos"], "usina")
        self.assertEqual(g["conversion"], 0.12)                           # 40 × 6,9 % ÷ 23
        energia = 383 * 3.7 + 242 * 3.2 + 165.4 * 5.0 + 20.7
        self.assertAlmostEqual(g["conversion_lce"], 40 * energia / 3140 / 23, delta=0.001)
        self.assertEqual(r["resumen"]["conversion_tambo"], 0.12)
        self.assertEqual(r["resumen"]["pct_lactosa_medida"], 100)
        self.assertEqual(r["resumen"]["fuentes_usadas"], ["usina"])
        v = {f["rp"]: f for f in r["vacas"]}
        self.assertEqual((v[11]["fuente_solidos"], v[11]["grasa"], v[11]["conversion"]), ("usina", 3.7, 0.12))
        self.assertEqual(v[22]["conversion"], 0.09)                       # 30 × 6,9 % ÷ 23

    def test_lo_cargado_a_mano_es_el_ultimo_recurso_y_su_lactosa_no_cuenta_como_medida(self):
        r = analizar(comp=composicion(manual=A_MANO))
        self.assertEqual(r["grupos"][0]["fuente_solidos"], "manual")
        self.assertEqual(r["grupos"][0]["conversion"], 0.115)             # 40 × 6,6 % ÷ 23
        self.assertEqual((r["resumen"]["pct_lactosa_medida"], r["resumen"]["pct_lactosa_manual"]), (0, 100))
        self.assertFalse(r["vacas"][0]["lactosa_medida"])

    def test_con_la_usina_elegida_manda_aunque_haya_control(self):
        r = analizar(UNA_CONTROLADA, composicion("usina", usina=USINA))
        self.assertEqual(r["grupos"][0]["conversion"], 0.12)
        self.assertEqual({f["fuente_solidos"] for f in r["vacas"]}, {"usina"})

    def test_con_el_control_elegido_la_vaca_sin_control_toma_la_usina(self):
        r = analizar(UNA_CONTROLADA, composicion(usina=USINA))
        g = r["grupos"][0]
        self.assertEqual((g["fuente_solidos"], g["conversion"]), ("control", 0.129))   # el grupo, con la controlada
        v = {f["rp"]: f for f in r["vacas"]}
        self.assertEqual((v[11]["fuente_solidos"], v[11]["grasa"], v[11]["controles"]), ("control", 4.0, 1))
        self.assertEqual((v[22]["fuente_solidos"], v[22]["grasa"], v[22]["controles"]), ("usina", 3.7, 0))
        self.assertEqual(r["resumen"]["vacas_por_fuente"], {"control": 1, "usina": 1, "manual": 0})
        self.assertEqual((r["resumen"]["vacas_sin_control"], r["resumen"]["vacas_con_solidos"]), (1, 2))

    def test_la_respuesta_cuenta_de_donde_salio(self):
        r = analizar(comp={"fuente": "usina", "usina": None, "manual": A_MANO, "sin_usina": "no hay entregas"})
        self.assertEqual(r["composicion"], {"fuente": "usina", "usina": None, "manual": A_MANO,
                                            "sin_usina": "no hay entregas"})

    def test_sin_pedirla_sigue_siendo_solo_el_control(self):
        g = analizar(UNA_CONTROLADA)["grupos"][0]
        self.assertEqual((g["fuente_solidos"], g["conversion"]), ("control", 0.129))


class ElMotivoEsElDeVerdad(unittest.TestCase):
    GRUPOS = [{"oid": i, "nombre": f"Rodeo {i}", "numero": i, "cabezas": 100 * i, "es_ordene": True} for i in (1, 2, 3)]
    LOTES = {1: "Rodeo 1", 2: "Rodeo 2", 3: "Rodeo 3"}

    def motivos(self):
        ms = {**MS, ("Rodeo 3", D1): 5000.0}                  # al 3 le descargan, pero DelPro no trae su leche
        r = analizar(ms=ms, grupos=self.GRUPOS, lotes=self.LOTES)
        return {x["grupo"]: x["motivo"] for x in r["cobertura"]["fuera"]}

    def test_sin_descargas_nombra_el_lote(self):
        self.assertIn("ninguna descarga registrada al lote «Rodeo 2»", self.motivos()["Rodeo 2"])

    def test_con_descargas_y_sin_leche_no_dice_que_faltan_descargas(self):
        motivo = self.motivos()["Rodeo 3"]
        self.assertIn("El lote «Rodeo 3» tiene descargas", motivo)
        self.assertNotIn("ninguna descarga", motivo)

    def test_sin_datos_el_costo_no_culpa_al_mapeo_ni_a_la_planilla(self):
        falta = analizar(ms={}, costo={})["economia"]["falta"]
        self.assertNotIn("lote asignado", falta)
        self.assertNotIn("planilla", falta)
        self.assertIn("descargas", falta)

    def test_sin_mapeo_si_lo_dice(self):
        falta = analizar(lotes={99: "otro"}, costo={})["economia"]["falta"]
        self.assertIn("lote asignado", falta)


class LaHistoriaTampocoQuedaVacia(unittest.TestCase):
    """Dos días de septiembre, una semana de octubre sin control y una de noviembre con control: 300 vacas, 9.000 kg de
    leche y 7.500 kg de MS por día (1,2 kg de leche por kg de MS)."""

    DIAS = ([datetime.date(2026, 9, 29), datetime.date(2026, 9, 30)]
            + [datetime.date(2026, 10, 5) + datetime.timedelta(days=i) for i in range(7)]
            + [datetime.date(2026, 11, 2) + datetime.timedelta(days=i) for i in range(7)])
    CONTROL = _tabla(["fecha", "vacas", "grasa", "proteina", "lactosa"], [["2026-11-05", 1200, 3.8, 3.4, None]])

    def meses(self, comp=None):
        prod = _tabla(["grupo", "fecha", "vacas", "kg_leche", "nombre"],
                      [[3, d.isoformat(), 300, 9000.0, "Rodeo 2"] for d in self.DIAS])
        ms = {("Rodeo 2", d): 7500.0 for d in self.DIAS}
        r = conversion_historica.armar(prod, ms, {3: "Rodeo 2"}, self.CONTROL, datetime.date(2026, 11, 10),
                                       grupos_ordene=[3], composicion=comp)
        return {m["mes"]: m for m in r["meses"]}

    def test_un_mes_sin_control_igual_muestra_la_leche_por_kg_de_materia_seca(self):
        meses = self.meses()
        self.assertEqual(sorted(meses), ["2026-10", "2026-11"], "dos días sueltos de septiembre no son un mes")
        octubre = meses["2026-10"]
        self.assertEqual((octubre["fuente"], octubre["control"], octubre["conversion_solidos"]), (None, None, None))
        self.assertAlmostEqual(octubre["conversion_leche"], 1.2)
        self.assertEqual((meses["2026-11"]["fuente"], meses["2026-11"]["control"]), ("control", "2026-11-05"))

    def test_con_la_usina_de_ese_mes_se_calcula(self):
        octubre = self.meses({"fuente": "control", "usina_por_mes": {"2026-10": USINA}, "manual": None})["2026-10"]
        self.assertEqual((octubre["fuente"], octubre["control"], octubre["lactosa"]), ("usina", None, 5.0))
        self.assertAlmostEqual(octubre["conversion_solidos"], 63000 * 0.069 / 52500, delta=0.0001)

    def test_la_usina_de_un_mes_no_se_usa_en_otro(self):
        meses = self.meses({"fuente": "usina", "usina_por_mes": {"2026-11": USINA}, "manual": None})
        self.assertEqual(meses["2026-10"]["fuente"], None)
        self.assertEqual((meses["2026-11"]["fuente"], meses["2026-11"]["grasa"]), ("usina", 3.7))

    def test_lo_cargado_a_mano_sirve_para_cualquier_mes(self):
        meses = self.meses({"fuente": "manual", "usina_por_mes": {}, "manual": A_MANO})
        self.assertEqual({m["fuente"] for m in meses.values()}, {"manual"})


class LaLactosaDeLaSerenisima(unittest.TestCase):
    def test_se_lee_de_la_columna_de_lactosa(self):
        izquierda = ("<table><tr><td>blob</td></tr></table><table><tr><td>1/12/2026</td><td>1/12/2026 10:00</td>"
                     "<td>A</td><td>23.500</td></tr></table>")
        valores = ["3,73", "3,18", "7,00", "520", "180", "30", "3,8", "", "", "", "", "4,99", "12,5", ""]
        derecha = ("<table><tr>" + "".join(f"<td>{v}</td>" for v in valores) + "</tr><tr><td>TOTAL</td></tr></table>")
        sesion = types.SimpleNamespace(get=lambda url, timeout=None: types.SimpleNamespace(
            text=izquierda if "CuerpoLeft" in url else derecha))
        e = laserenisima._leer_periodo(sesion, "1565", "actual")[0]
        self.assertEqual((e["litros"], e["grasa"], e["proteinas"], e["lactosa"]), (23500, 3.73, 3.18, 4.99))


class LaConfiguracion(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        parche = mock.patch.object(configuracion_tambo, "_RUTA", os.path.join(carpeta.name, "cfg.json"))
        parche.start()
        self.addCleanup(parche.stop)

    def test_de_fabrica_manda_el_control_lechero(self):
        self.assertEqual(configuracion_tambo.config_de("lamartina_local")["solidos_fuente"], "control")

    def test_se_guarda_la_fuente_y_los_valores_con_coma_decimal(self):
        cfg = configuracion_tambo.guardar("lamartina_local", {"solidos_fuente": "manual", "solidos_grasa": "3,6",
                                                              "solidos_proteina": "3,2", "solidos_lactosa": ""})
        self.assertEqual((cfg["solidos_fuente"], cfg["solidos_grasa"], cfg["solidos_proteina"], cfg["solidos_lactosa"]),
                         ("manual", 3.6, 3.2, None))

    def test_un_numero_en_gramos_por_litro_se_rechaza(self):
        with self.assertRaises(ValueError) as error:
            configuracion_tambo.guardar("lamartina_local", {"solidos_grasa": "36", "solidos_proteina": "3,2"})
        self.assertIn("porcentaje", str(error.exception))

    def test_grasa_y_proteina_van_juntas(self):
        with self.assertRaises(ValueError):
            configuracion_tambo.guardar("lamartina_local", {"solidos_grasa": "3,6"})

    def test_a_mano_sin_valores_no_se_puede(self):
        with self.assertRaises(ValueError):
            configuracion_tambo.guardar("lamartina_local", {"solidos_fuente": "manual"})

    def test_una_fuente_inventada_se_rechaza(self):
        with self.assertRaises(ValueError):
            configuracion_tambo.guardar("lamartina_local", {"solidos_fuente": "adivinar"})

    def test_la_pantalla_de_configuracion_la_ofrece_y_la_guarda(self):
        opciones = [o["id"] for o in app.CATALOGOS_CONFIGURACION.get("solidos_fuente", [])]
        self.assertEqual(opciones, ["control", "usina", "manual"])
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        for campo in ("fuente", "grasa", "proteina", "lactosa"):
            with self.subTest(campo=campo):
                self.assertIn(f'id="cfg-solidos-{campo}"', html)
                self.assertIn(f"solidos_{campo}:", html)          # y viaja al guardar


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElTextoDeLaPantalla(unittest.TestCase):
    """El texto «Grasa, proteína y lactosa — …» de Eficiencia de conversión, con el JavaScript real de la plantilla."""

    def texto(self, fuentes, vacas_por_fuente, composicion):
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        codigo = "const escHtml = s => String(s), fmt = x => String(x), opDia = x => x;\n"
        codigo += html[html.index("function fmtDec(v, dec) {"):html.index("async function cargarConversionHistorica()")]
        codigo += html[html.index("const CV_ORIGEN = "):html.index("function pintarConversion()")]
        datos = {"composicion": composicion,
                 "resumen": {"fuentes_usadas": fuentes, "vacas_por_fuente": vacas_por_fuente, "grupos_confiables": 1}}
        codigo += f"process.stdout.write(cvTextoComposicion({json.dumps(datos)}));"
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    USINA_DE_NOVIEMBRE = {**USINA, "entregas": 2, "desde": "2026-11-05", "hasta": "2026-11-10"}

    def test_mezclado_con_el_control_no_dice_que_es_para_todas(self):
        texto = self.texto(["control"], {"control": 30, "usina": 6}, {"fuente": "control", "usina": self.USINA_DE_NOVIEMBRE})
        self.assertIn("para las vacas sin control", texto)
        self.assertNotIn("todas las vacas", texto)

    def test_sola_es_la_misma_para_todas(self):
        for fuente, composicion in (("usina", {"fuente": "usina", "usina": self.USINA_DE_NOVIEMBRE}),
                                    ("manual", {"fuente": "manual", "manual": A_MANO})):
            with self.subTest(fuente=fuente):
                self.assertIn("el mismo para todas las vacas", self.texto([fuente], {fuente: 36}, composicion))

    def aviso_sin_lactosa(self, vacas_por_fuente):
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        inicio = html.index("document.getElementById('cv-energia').innerHTML")
        codigo = f"""
            const els = {{}}, document = {{ getElementById: id => els[id] || (els[id] = {{}}) }};
            const lce = 1.6, pctLac = 0, pctMano = 0, fmtDec = v => String(v);
            const porVaca = {json.dumps(vacas_por_fuente)};
        """ + html[inicio:html.index(";\n", inicio) + 2] + "process.stdout.write(els['cv-energia'].innerHTML);"
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_sin_lactosa_con_valores_a_mano_dice_que_tambien_se_puede_cargar_ahi(self):
        self.assertIn("Lactosa a mano", self.aviso_sin_lactosa({"manual": 36}))

    def test_sin_lactosa_y_sin_valores_a_mano_manda_al_control_lechero(self):
        texto = self.aviso_sin_lactosa({"control": 36})
        self.assertIn("control lechero de DelPro", texto)
        self.assertNotIn("Lactosa a mano", texto)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LoQueQuedaCargadoEnAlimentacion(unittest.TestCase):
    def test_al_cambiar_de_tambo_se_pide_de_nuevo_la_pestana_que_esta_a_la_vista(self):
        """Si no, quedan a la vista los números del tambo anterior con el nombre del nuevo arriba."""
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        inicio = html.index("sel.onchange = () => {\n      tamboActual = sel.value;")
        cambiar = html[inicio:html.index("\n    };\n", inicio) + 8]
        codigo = """
            let alTocar = null;
            const sel = { value: 'nuevo' };
            let cvDatos = 1, chDatos = 2, tamboActual = 'viejo', paginaActual = 'alimentacion';
            let cvReintento, llReintento, chReintento;
            const pestana = { click: () => { alTocar = [tamboActual, cvDatos, chDatos]; } };
            const document = { getElementById: () => ({ hidden: true }),
              querySelector: s => s === '#alim-tabs [aria-pressed="true"]' ? pestana : null };
            const nada = () => {}, localStorage = { setItem: nada }, ULTIMO_TAMBO_KEY = 'k';
            const actualizarBotonTablet = nada, aplicarCandadoProduccion = nada, cargarDatosDePagina = nada;
            const aplicarMenuDeSala = nada, limpiarSala = nada, paginaDeLaSala = id => id;
            const paginasCargadas = new Set(), RUTINA_TABS_PREPARADAS = new Set();
        """ + cambiar + """
            sel.onchange();
            process.stdout.write(JSON.stringify(alTocar));
        """
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["nuevo", None, None])

    def test_lo_que_alimentacion_tenia_cargado_se_vuelve_a_pedir(self):
        """Si se queda con lo leído antes, se elige otra fuente (u otra cuenta del mixer) y la pantalla sigue igual."""
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        inicio = html.index("document.getElementById('config-guardar').addEventListener")
        guardar = html[inicio:html.index("\n});\n", inicio) + 5]
        codigo = """
            let alTocar;
            const els = {};
            const document = { getElementById: id => els[id] || (els[id] = { value: '', checked: false, hidden: true,
              textContent: '', addEventListener: (_e, f) => { alTocar = f; } }) };
            const cotizOrigen = {}, mixeronePreciosEnUso = '', tamboActual = 'x', paginasCargadas = new Set();
            const pedirJSON = async () => ({}), cargarConfiguracion = async () => {}, cargarTambos = () => {};
            let cvDatos = 1, llDatos = 2, chDatos = 3, cvReintento, llReintento, chReintento;
            let tmDatos = 4, opDatos = 5, evDatos = 6;
        """ + guardar + """
            alTocar().then(() => process.stdout.write(JSON.stringify(
              [els['config-estado'].textContent, cvDatos, llDatos, chDatos, tmDatos, opDatos, evDatos])));
        """
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["Guardado.", None, None, None, None, None, None])

    def test_al_volver_a_alimentacion_se_pide_la_pestana_que_esta_a_la_vista(self):
        """La pestaña quedó a la vista con lo de antes: tocarla de nuevo la pide solo si no hay nada guardado."""
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        inicio = html.index("function irAPagina(id) {")
        ir = html[inicio:html.index("\n}\n", inicio) + 3]
        codigo = """
            let toques = 0;
            const pestana = { click: () => { toques += 1; } };
            const document = { getElementById: () => ({ hidden: false }), querySelectorAll: () => [],
              querySelector: s => s === '#alim-tabs [aria-pressed="true"]' ? pestana : null };
            const PAGINAS = ['alimentacion', 'configuracion'], PAGINAS_MUDADAS = {}, window = {};
            const paginasCargadas = new Set(['alimentacion', 'configuracion']);
            const location = { hash: '' }, history = { replaceState() {} }, nada = () => {};
            const cerrarMenuMovil = nada, cargarDatosDePagina = nada, detenerPodalVivo = nada, detenerIotVivo = nada;
            const paginaDeLaSala = id => id, pararRefrescoSala = nada;
            let paginaActual = 'configuracion', ordenoTimer, salaTimer, saludReintento, prodReintento, prodFlujoReintento,
              fluReintento, rendReintento, rendDiaReintento, salaReintento, proyReintento, reproReintento, tabReintento;
        """ + ir + """
            irAPagina('alimentacion');
            const alEntrar = toques;
            irAPagina('configuracion');
            process.stdout.write(JSON.stringify([alEntrar, toques]));
        """
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [1, 1])


ENTREGAS_DE_NOVIEMBRE = [entrega("1/11/2026", 10000, 3.7, 3.2, 5.0)]


class Parchable(unittest.TestCase):
    def parchar(self, objeto, nombre, valor):
        parche = mock.patch.object(objeto, nombre, valor)
        parche.start()
        self.addCleanup(parche.stop)

    def setUp(self):
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        entorno = mock.patch.dict(os.environ, {"LASER_USUARIO": "prueba", "LASER_PASSWORD": "prueba"})
        entorno.start()
        self.addCleanup(entorno.stop)
        carpeta = tempfile.TemporaryDirectory()           # nunca la configuración real de esta PC
        self.addCleanup(carpeta.cleanup)
        self.parchar(configuracion_tambo, "_RUTA", os.path.join(carpeta.name, "cfg.json"))
        self.laser = mock.MagicMock(return_value={"entregas": ENTREGAS_DE_NOVIEMBRE})
        self.parchar(app, "_laser_traer", self.laser)


class LaUsinaEsSoloDeSuTambo(Parchable):
    def test_la_ponderosa_recibe_sus_entregas(self):
        for tambo in ("ponderosa", "ponderosa_local"):
            with self.subTest(tambo=tambo):
                self.assertEqual(app._entregas_para_solidos(tambo), (ENTREGAS_DE_NOVIEMBRE, None))

    def test_otro_tambo_no_recibe_los_datos_de_la_ponderosa(self):
        for tambo in ("lamartina_local", "san_jose"):
            with self.subTest(tambo=tambo):
                entregas, motivo = app._entregas_para_solidos(tambo)
                self.assertEqual(entregas, [])
                self.assertIn("Entrega de leche", motivo)
        self.laser.assert_not_called()

    def test_sin_las_variables_lo_dice(self):
        os.environ["LASER_PASSWORD"] = ""
        entregas, motivo = app._entregas_para_solidos("ponderosa")
        self.assertEqual(entregas, [])
        self.assertIn("LASER_USUARIO", motivo)

    def test_si_la_serenisima_no_responde_no_rompe_la_conversion(self):
        self.laser.side_effect = laserenisima.LaserError("sin conexión")
        entregas, motivo = app._entregas_para_solidos("ponderosa")
        self.assertEqual(entregas, [])
        self.assertIn("sin conexión", motivo)


class LaPantallaUsaLoElegido(Parchable):
    TAMBO = "ponderosa_local"

    def setUp(self):
        super().setUp()
        self.parchar(app, "_warmup", lambda *a, **k: None)
        self.parchar(app.conciliacion, "lote_de_grupo", lambda tambo: {1: "Rodeo 1"})
        self.parchar(app.conciliacion, "grupos_de", lambda data: GRUPOS)
        herd = app.rebano.por_defecto(self.TAMBO)
        app._cache[f"{self.TAMBO}:alim_conversion:{herd}:28"] = (time.time(), {
            "desde": "2026-11-01", "hasta": "2026-11-02", "ms": {"RODEO 1|2026-11-01": 9200.0, "RODEO 1|2026-11-02": 9200.0},
            "costo": {}, "precio_litro": None, "diagnostico": {}, "prod_dia": PROD_DIA, "prod_vaca": PROD_VACA,
            "solidos": SIN_CONTROL, "grupos": _tabla([], []),
            "usina": {"entregas": ENTREGAS_DE_NOVIEMBRE, "sin_dato": None}})
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["rol"], sesion["usuario"] = "admin", "x"

    def pedir(self):
        r = self.cliente.get(f"/api/alimentacion/conversion?tambo={self.TAMBO}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.get_json()

    def test_sin_control_usa_la_usina_y_dice_de_que_entregas(self):
        d = self.pedir()
        self.assertEqual(d["grupos"][0]["fuente_solidos"], "usina")
        self.assertEqual((d["composicion"]["usina"]["grasa"], d["composicion"]["usina"]["desde"]), (3.7, "2026-11-01"))

    def test_un_cambio_en_configuracion_se_ve_sin_volver_a_calcular(self):
        configuracion_tambo.guardar(self.TAMBO, {"solidos_fuente": "manual", "solidos_grasa": 3.5,
                                                 "solidos_proteina": 3.1})
        d = self.pedir()
        self.assertEqual((d["grupos"][0]["fuente_solidos"], d["grupos"][0]["conversion"]), ("manual", 0.115))
        self.laser.assert_not_called()


class ElTableroDiceDeDondeSalio(vencidos.TableroBase):
    def setUp(self):
        super().setUp()
        self.parchar(app, "_calentar_tablero", lambda tambo, faltan: None)
        self.parchar(app, "_ultimo_dia_datos", lambda tambo, herd=None, **opciones: vencidos.ANCLA)

    def detalles(self, resumen):
        self.parchar(app.alimentacion, "analizar", lambda *a, **k: {"economia": {}, "resumen": resumen})
        self.sembrar()
        tarjetas = {t["clave"]: t for t in self.pedir(f"/api/tablero?tambo={vencidos.TAMBO}")["tarjetas"]}
        return tarjetas["conversion"], tarjetas["conversion_lce"]

    def test_con_la_usina_lo_dice(self):
        conversion, lce = self.detalles({"conversion_tambo": 0.12, "conversion_lce_tambo": 1.7, "grupos_confiables": 3,
                                         "grupos_con_solidos": 3, "fuentes_usadas": ["usina"], "pct_lactosa_medida": 100})
        self.assertIn("grasa y proteína de La Serenísima", conversion["detalle"])
        self.assertIn("grasa y proteína de La Serenísima", lce["detalle"])

    def test_sin_dato_de_ningun_lado_dice_que_hacer(self):
        conversion, _ = self.detalles({"conversion_tambo": None, "conversion_lce_tambo": None, "grupos_confiables": 3,
                                       "grupos_con_solidos": 0, "fuentes_usadas": [], "pct_lactosa_medida": None})
        self.assertIsNone(conversion["valor"])
        self.assertIn("⚙ Configuración", conversion["falta"])


if __name__ == "__main__":
    unittest.main()
