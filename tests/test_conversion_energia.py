"""Eficiencia de alimento corregida por la ENERGÍA de la leche (grasa + proteína + lactosa).

El índice de conversión de siempre cuenta kg de sólidos (grasa + proteína) por kg de materia seca. Éste
lleva la leche a «leche corregida por energía» (LCE, ECM en inglés) con la ecuación de Sjaunja et al.
(1990), tal como la publican las tablas de alimentos de Luke (Finlandia):

    LCE (kg) = leche (kg) × (38,3·grasa + 24,2·proteína + 16,54·lactosa + 20,7) / 3140     (g/kg)
    sin lactosa medida:  (38,3·grasa + 24,2·proteína + 783,2) / 3140                       (supone 4,61 %)

Con el porcentaje (g/kg ÷ 10) los coeficientes son 383, 242 y 165,4. Los números de abajo están
hechos a mano con esos coeficientes, no llamando a la función que se prueba.

    C:\\Python314\\python.exe -m unittest tests.test_conversion_energia -v
"""
import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

import alimentacion
import conversion_historica
import tablero


def _tabla(columnas, filas):
    return {"columns": columnas, "rows": filas}


class TestEnergiaDeLaLeche(unittest.TestCase):
    def test_con_lactosa_es_la_ecuacion_de_sjaunja(self):
        # 4,0 % de grasa, 3,3 % de proteína y 4,6 % de lactosa: 40, 33 y 46 g/kg
        esperado = 383 * 4.0 + 242 * 3.3 + 165.4 * 4.6 + 20.7            # 3112,14 kJ/kg
        self.assertAlmostEqual(alimentacion.energia_leche_kj_kg(4.0, 3.3, 4.6), esperado, places=6)

    def test_sin_lactosa_usa_la_constante_de_la_misma_fuente(self):
        esperado = 383 * 4.0 + 242 * 3.3 + 783.2                          # 3113,8 kJ/kg
        self.assertAlmostEqual(alimentacion.energia_leche_kj_kg(4.0, 3.3, None), esperado, places=6)

    def test_una_lactosa_en_cero_es_una_lactosa_que_falta(self):
        # DelPro guarda 0 donde no hubo medición: no es una leche sin lactosa.
        self.assertEqual(alimentacion.energia_leche_kj_kg(4.0, 3.3, 0),
                         alimentacion.energia_leche_kj_kg(4.0, 3.3, None))

    def test_la_constante_equivale_a_una_lactosa_de_4_61(self):
        # 783,2 = 16,54 × 46,1 + 20,7: así los dos caminos dan lo mismo para la leche «promedio».
        self.assertAlmostEqual(alimentacion.energia_leche_kj_kg(3.8, 3.4, 4.61),
                               alimentacion.energia_leche_kj_kg(3.8, 3.4, None), delta=0.1)

    def test_mas_lactosa_es_mas_energia(self):
        self.assertGreater(alimentacion.energia_leche_kj_kg(3.8, 3.4, 5.0),
                           alimentacion.energia_leche_kj_kg(3.8, 3.4, 4.6))

    def test_el_factor_es_la_energia_sobre_3140(self):
        self.assertAlmostEqual(alimentacion.factor_lce(4.0, 3.3, 4.6), (383 * 4.0 + 242 * 3.3 + 165.4 * 4.6 + 20.7) / 3140,
                               places=9)

    def test_pasa_de_kj_a_mcal(self):
        self.assertAlmostEqual(alimentacion.kj_a_mcal(3140), 3140 / 4184, places=9)     # 0,7505 Mcal/kg


class TestConversionPorEnergiaDelGrupo(unittest.TestCase):
    """Un grupo de 300 vacas, 2 días de 9.000 kg de leche y 7.500 kg de materia seca (30 kg de leche y 25 de MS por vaca)."""

    GRUPOS = [{"oid": 3, "numero": 2, "nombre": "Rodeo 2", "cabezas": 300, "es_ordene": True}]
    D1, D2 = datetime.date(2026, 11, 1), datetime.date(2026, 11, 2)
    COLUMNAS = ["rp", "controles", "grasa", "proteina", "lactosa", "controles_lactosa", "ultimo"]

    def _analizar(self, solidos, ms_dia=7500.0):
        prod_dia = _tabla(["grupo", "fecha", "vacas", "kg_leche"],
                          [[3, "2026-11-01", 300, 9000.0], [3, "2026-11-02", 300, 9000.0]])
        # Dos vacas: A dio 60 kg y B 40 kg en los dos días.
        prod_vaca = _tabla(["rp", "grupo", "kg_leche", "dias", "lactancia", "dim"],
                           [[111, 3, 60.0, 2, 2, 100], [222, 3, 40.0, 2, 1, 150]])
        ms = {("Rodeo 2", self.D1): ms_dia, ("Rodeo 2", self.D2): ms_dia}
        return alimentacion.analizar(prod_dia, prod_vaca, solidos, ms, self.GRUPOS, {3: "Rodeo 2"})

    def _con_una_lactosa_medida(self):
        # A: 3,8 % de grasa, 3,2 de proteína y 4,9 de lactosa medida.  B: 3,0 y 3,6, sin lactosa.
        return _tabla(self.COLUMNAS, [[111, 1, 3.8, 3.2, 4.9, 1, "2026-10-20"],
                                      [222, 1, 3.0, 3.6, None, 0, "2026-10-21"]])

    def test_pondera_la_energia_de_cada_vaca_por_su_leche(self):
        r = self._analizar(self._con_una_lactosa_medida())
        energia_a = 383 * 3.8 + 242 * 3.2 + 165.4 * 4.9 + 20.7           # 3060,96 (con lactosa)
        energia_b = 383 * 3.0 + 242 * 3.6 + 783.2                        # 2803,4 (sin lactosa)
        energia = (60 * energia_a + 40 * energia_b) / 100                # 2957,936 kJ/kg
        g = r["grupos"][0]
        self.assertAlmostEqual(g["energia_mcal_kg"], energia / 4184, delta=0.001)
        self.assertAlmostEqual(g["kg_lce_vaca_dia"], 30 * energia / 3140, delta=0.01)        # 28,26
        self.assertAlmostEqual(g["conversion_lce"], 30 * energia / 3140 / 25, delta=0.001)   # 1,130

    def test_dice_que_parte_de_la_leche_tiene_lactosa_medida(self):
        r = self._analizar(self._con_una_lactosa_medida())
        self.assertAlmostEqual(r["grupos"][0]["pct_lactosa_medida"], 60.0, places=1)       # 60 de 100 kg
        self.assertAlmostEqual(r["resumen"]["pct_lactosa_medida"], 60.0, places=1)

    def test_el_resumen_del_tambo(self):
        r = self._analizar(self._con_una_lactosa_medida())
        energia = (60 * (383 * 3.8 + 242 * 3.2 + 165.4 * 4.9 + 20.7) + 40 * (383 * 3.0 + 242 * 3.6 + 783.2)) / 100
        lce_total = 18000 * energia / 3140                                # 16.956 kg en los dos días
        self.assertAlmostEqual(r["resumen"]["kg_lce_total"], lce_total, delta=1)
        self.assertAlmostEqual(r["resumen"]["conversion_lce_tambo"], lce_total / 15000, delta=0.001)

    def test_cada_vaca_usa_su_propia_composicion(self):
        r = self._analizar(self._con_una_lactosa_medida())
        v = {f["rp"]: f for f in r["vacas"]}
        # A: 30 kg de leche por día × su energía con lactosa; B: 20 kg por día con la constante.
        self.assertAlmostEqual(v[111]["kg_lce_dia"], 30 * (383 * 3.8 + 242 * 3.2 + 165.4 * 4.9 + 20.7) / 3140, delta=0.01)
        self.assertAlmostEqual(v[222]["kg_lce_dia"], 20 * (383 * 3.0 + 242 * 3.6 + 783.2) / 3140, delta=0.01)
        self.assertAlmostEqual(v[111]["conversion_lce"], v[111]["kg_lce_dia"] / 25, delta=0.001)
        self.assertEqual((v[111]["lactosa"], v[111]["lactosa_medida"]), (4.9, True))
        self.assertEqual((v[222]["lactosa"], v[222]["lactosa_medida"]), (None, False))

    def test_el_indice_de_solidos_de_siempre_no_se_mueve(self):
        r = self._analizar(self._con_una_lactosa_medida())
        # (60·(3,8+3,2) + 40·(3,0+3,6)) / 100 / 100 = 6,84 % → 30 kg × 0,0684 = 2,052 kg de sólidos / 25 kg de MS
        self.assertEqual(r["grupos"][0]["conversion"], 0.082)
        self.assertEqual(r["resumen"]["conversion_tambo"], 0.082)

    def test_un_guardado_viejo_sin_columna_de_lactosa_sigue_andando(self):
        # El caché de media hora que ya estaba en memoria al actualizar no trae `lactosa`.
        viejo = _tabla(["rp", "controles", "grasa", "proteina", "ultimo"],
                       [[111, 1, 3.8, 3.2, "2026-10-20"], [222, 1, 3.0, 3.6, "2026-10-21"]])
        r = self._analizar(viejo)
        energia = (60 * (383 * 3.8 + 242 * 3.2 + 783.2) + 40 * (383 * 3.0 + 242 * 3.6 + 783.2)) / 100    # 2929,16
        self.assertAlmostEqual(r["grupos"][0]["conversion_lce"], 30 * energia / 3140 / 25, delta=0.001)  # 1,119
        self.assertEqual(r["grupos"][0]["pct_lactosa_medida"], 0)
        self.assertEqual(r["resumen"]["pct_lactosa_medida"], 0)

    def test_con_todas_las_lactosas_medidas_lo_dice(self):
        r = self._analizar(_tabla(self.COLUMNAS, [[111, 1, 3.8, 3.2, 4.9, 1, "2026-10-20"],
                                                  [222, 1, 3.0, 3.6, 5.1, 1, "2026-10-21"]]))
        self.assertAlmostEqual(r["resumen"]["pct_lactosa_medida"], 100.0, places=1)

    def test_un_grupo_con_materia_seca_dudosa_no_entra_al_total_ni_a_la_vaca(self):
        # 2.000 kg de MS por día son 6,7 kg por vaca: faltan descargas, la conversión saldría inflada.
        r = self._analizar(self._con_una_lactosa_medida(), ms_dia=2000.0)
        self.assertFalse(r["grupos"][0]["confiable"])
        self.assertIsNone(r["resumen"]["conversion_lce_tambo"])
        self.assertEqual(r["resumen"]["kg_lce_total"], 0)
        self.assertTrue(all(f["conversion_lce"] is None and f["kg_ms_dia"] is None for f in r["vacas"]))

    def test_una_vaca_sin_control_no_tiene_energia(self):
        r = self._analizar(_tabla(self.COLUMNAS, [[111, 1, 3.8, 3.2, 4.9, 1, "2026-10-20"]]))
        v = {f["rp"]: f for f in r["vacas"]}
        self.assertIsNone(v[222]["kg_lce_dia"])
        self.assertIsNone(v[222]["conversion_lce"])
        # y el grupo se calcula con la vaca que sí la tiene
        energia_a = 383 * 3.8 + 242 * 3.2 + 165.4 * 4.9 + 20.7
        self.assertAlmostEqual(r["grupos"][0]["conversion_lce"], 30 * energia_a / 3140 / 25, delta=0.001)


class TestSolidosPorControlConLactosa(unittest.TestCase):
    def test_la_consulta_de_la_vaca_trae_la_lactosa_medida(self):
        sql = alimentacion.sql_solidos_vaca("2026-11-01", "2026-11-28", [1])
        self.assertIn("mt.Lactose", sql)
        self.assertIn("AS lactosa", sql)
        # Sin exigirla en el WHERE: los tambos que no la cargan tienen que seguir trayendo grasa y proteína.
        self.assertNotIn("Lactose", sql.split("WHERE")[1])

    def test_la_consulta_mensual_trae_la_lactosa_medida(self):
        sql = conversion_historica.sql_solidos_por_control("2026-01-01", "2026-11-28", [1])
        self.assertIn("mt.Lactose", sql)


class TestConversionHistoricaPorEnergia(unittest.TestCase):
    """Un mes con una semana de datos y un control lechero adentro."""

    DIAS = [datetime.date(2026, 11, 2) + datetime.timedelta(days=i) for i in range(7)]

    def _armar(self, solidos):
        prod = _tabla(["grupo", "fecha", "vacas", "kg_leche", "nombre"],
                      [[3, d.isoformat(), 300, 9000.0, "Rodeo 2"] for d in self.DIAS])
        ms = {("Rodeo 2", d): 7500.0 for d in self.DIAS}
        return conversion_historica.armar(prod, ms, {3: "Rodeo 2"}, solidos,
                                          datetime.date(2026, 11, 10), grupos_ordene=[3])["meses"]

    def test_con_lactosa_medida_en_el_control(self):
        meses = self._armar(_tabla(["fecha", "vacas", "grasa", "proteina", "lactosa"],
                                   [["2026-11-05", 1200, 3.8, 3.4, 4.7]]))
        energia = 383 * 3.8 + 242 * 3.4 + 165.4 * 4.7 + 20.7             # 3076,28 kJ/kg
        lce = 63000 * energia / 3140
        self.assertEqual(len(meses), 1)
        self.assertAlmostEqual(meses[0]["kg_lce"], lce, delta=1)
        self.assertAlmostEqual(meses[0]["conversion_lce"], lce / 52500, delta=0.001)
        self.assertEqual(meses[0]["lactosa"], 4.7)

    def test_sin_lactosa_usa_la_constante(self):
        meses = self._armar(_tabla(["fecha", "vacas", "grasa", "proteina", "lactosa"],
                                   [["2026-11-05", 1200, 3.8, 3.4, None]]))
        energia = 383 * 3.8 + 242 * 3.4 + 783.2
        self.assertAlmostEqual(meses[0]["conversion_lce"], 63000 * energia / 3140 / 52500, delta=0.001)
        self.assertIsNone(meses[0]["lactosa"])

    def test_un_guardado_viejo_sin_la_columna_sigue_andando(self):
        meses = self._armar(_tabla(["fecha", "vacas", "grasa", "proteina"], [["2026-11-05", 1200, 3.8, 3.4]]))
        self.assertIsNotNone(meses[0]["conversion_lce"])
        self.assertIsNone(meses[0]["lactosa"])

    def test_el_indice_de_solidos_del_mes_no_se_mueve(self):
        meses = self._armar(_tabla(["fecha", "vacas", "grasa", "proteina", "lactosa"],
                                   [["2026-11-05", 1200, 3.8, 3.4, 4.7]]))
        self.assertAlmostEqual(meses[0]["conversion_solidos"], 63000 * (3.8 + 3.4) / 100 / 52500, delta=0.0001)


class TestTarjetaDelTablero(unittest.TestCase):
    """La tarjeta nueva no trae límites inventados: se ve sin color hasta que el tambo los carga."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "umbrales.json")
        p = mock.patch.object(tablero, "_RUTA", self.ruta)
        p.start()
        self.addCleanup(p.stop)

    def _tarjeta(self, valor=1.65, tambo="t"):
        armado = tablero.armar({"conversion_lce": {"valor": valor}}, config=tablero.config_de(tambo))
        return {t["clave"]: t for t in armado["tarjetas"]}["conversion_lce"]

    def test_esta_en_alimentacion_y_lleva_a_la_pantalla_de_conversion(self):
        ind = tablero.POR_CLAVE["conversion_lce"]
        self.assertEqual((ind["grupo"], ind["pagina"], ind["tab"]), ("Alimentación", "alimentacion", "conversion"))
        self.assertEqual(ind["direccion"], "alto_mejor")

    def test_viene_sin_limites(self):
        ind = tablero.POR_CLAVE["conversion_lce"]
        self.assertIsNone(ind["verde"])
        self.assertIsNone(ind["rojo"])

    def test_sin_limites_se_ve_el_numero_y_ningun_color(self):
        t = self._tarjeta(1.65)
        self.assertEqual(t["valor"], 1.65)
        self.assertIsNone(t["color"])
        self.assertIsNone(t["posicion"])
        self.assertEqual(t["nivel"], "sin_dato")

    def test_el_catalogo_se_puede_mandar_a_la_pantalla(self):
        c = {i["clave"]: i for i in tablero.catalogo()}["conversion_lce"]
        json.dumps(c)
        self.assertIsNone(c["verde"])

    def test_el_tambo_puede_cargar_sus_limites_y_entonces_se_pinta(self):
        tablero.guardar("t", {"conversion_lce": {"verde": 1.7, "rojo": 1.4}})
        self.assertEqual(tablero.config_de("t")["conversion_lce"]["verde"], 1.7)
        t = self._tarjeta(1.75)
        self.assertEqual(t["nivel"], "bien")
        self.assertIsNotNone(t["color"])
        self.assertEqual(self._tarjeta(1.3)["nivel"], "mal")

    def test_cargar_solo_uno_de_los_dos_limites_se_rechaza(self):
        with self.assertRaises(ValueError) as e:
            tablero.guardar("t", {"conversion_lce": {"verde": 1.7, "rojo": None}})
        self.assertIn("los dos", str(e.exception))
        self.assertFalse(os.path.exists(self.ruta), "no se guarda nada de un pedido rechazado")

    def test_el_orden_de_la_escala_se_valida_igual_que_en_los_demas(self):
        with self.assertRaises(ValueError):
            tablero.guardar("t", {"conversion_lce": {"verde": 1.4, "rojo": 1.7}})    # más alto es mejor
        with self.assertRaises(ValueError):
            tablero.guardar("t", {"conversion_lce": {"verde": 1.5, "rojo": 1.5}})

    def test_se_puede_volver_a_sin_limites(self):
        tablero.guardar("t", {"conversion_lce": {"verde": 1.7, "rojo": 1.4}})
        tablero.guardar("t", {"conversion_lce": {"verde": None, "rojo": None}})
        self.assertIsNone(tablero.config_de("t")["conversion_lce"]["verde"])
        self.assertEqual(self._tarjeta(1.75)["nivel"], "sin_dato")

    def test_guardar_el_resto_del_tablero_con_esta_fila_en_blanco_anda(self):
        # La pantalla manda TODAS las filas juntas: la de ésta va con los dos límites vacíos.
        tablero.guardar("t", {"costo_litro": {"verde": 140, "rojo": 260},
                              "conversion_lce": {"verde": None, "rojo": None, "activo": True, "incluir_resumen": True}})
        cfg = tablero.config_de("t")
        self.assertEqual(cfg["costo_litro"]["verde"], 140)
        self.assertTrue(cfg["conversion_lce"]["incluir_resumen"])
        self.assertFalse(cfg["conversion_lce"]["modificado"])

    def test_un_indicador_con_limites_de_fabrica_sigue_exigiendo_numeros(self):
        with self.assertRaises(ValueError):
            tablero.guardar("t", {"costo_litro": {"verde": None, "rojo": None}})

    def test_el_resumen_por_whatsapp_la_nombra_sin_semaforo(self):
        tablero.guardar("t", {"conversion_lce": {"verde": None, "rojo": None, "incluir_resumen": True}})
        armado = tablero.armar({"conversion_lce": {"valor": 1.65}}, config=tablero.config_de("t"))
        texto = tablero.texto_resumen(armado, "La Ponderosa")
        self.assertIn("1,65", texto)
        self.assertIn("⚪", texto)


if __name__ == "__main__":
    unittest.main()
