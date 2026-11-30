"""Tanda 7 de campos (30/11/2026): los que piden los informes DE FÁBRICA de DeLaval (pedido del usuario: «pongamos foco en los campos que faltan de DeLaval»).

Primera parte: los tres que son otro campo del catálogo con otro nombre, la ficha del animal y dos filtros que esos informes usan (`Number >= 1` y `Group.CMSIsMilkingGroup`).
Las definiciones salen de `DDMReportItem.Expression`; ninguno se comparó con un informe de DelPro: todos los nuevos llevan ⚠.

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_informes_tanda7 -v
"""
import unittest

import db
import informes_catalogo as cat
import informes_delpro as dl
import informes_motor as im
from tests.test_informes_delpro import CLASES, columna, filtro, informe

_NS = "DeLaval.DDM.CommonApp.Module.BasicFeatures."
CLASES_7 = {**CLASES, 50: _NS + "Reproduction.AnimalReproductionInfo", 51: _NS + "Milking.AnimalDaily", 54: "DeLaval.DDM.CommonApp.ExtendedFeatures.AnimalAdmin.Farm",
            56: "DeLaval.DDM.CommonApp.Module.Feeding.Drug"}
REPRO, DIARIO, FINCA, OTRA = 50, 51, 54, 56
ANIMAL, GRUPO = 10, 12

FICHA = ("Name", "Breed", "Type", "OfficialRegNo", "AgeInYears", "AgeInYearsAndMonths", "IsCulled", "ToBeCulledInternal", "ManualRationControl", "IsInseminated",
         "ExpectedPregnancyCheckDate", "CMSIsMilkingGroup")
SI_NO = ("IsCulled", "ManualRationControl", "IsInseminated", "CMSIsMilkingGroup")

# ---- Segunda parte: el ordeño (número de ordeño 1 a 4: los informes de fábrica piden el 4.º)
_POR_NUMERO = ("CMSBloodAlarmYesterday", "CMSBloodAlarmToday", "CMSAverageConductivityYesterday", "CMSConductivityAlarmYesterday", "CMSSevenDayAvgConductivityMilkingNumber",
               "CMSRelativeConductivityYesterday", "CMSRelativeConductivityToday", "MilkYesterdayMilkingNumberLYA", "MilkTodayMilkingNumberLYA", "RelativeYieldPercentageYesterdayMilkingNumber",
               "RelativeYieldPercentageTodayMilkingNumber", "CMSMilkTodayTime", "SevenDayAvgDurationMilkingNumber", "SevenDayAvgFlowMilkingNumber")
POR_NUMERO = tuple(f"{item}_{n}" for item in _POR_NUMERO for n in (1, 2, 3, 4))
# las medidas de las tandas 4 a 6, ahora también para el 4.º ordeño
CUARTO = tuple(f"{item}_4" for item in (
    "PeakFlowYesterdayMilkingNumber", "PeakFlowTodayMilkingNumber", "CMSTakeOffFlowYesterday", "CMSTakeOffFlowToday", "AvgMilkFlowYesterdayMilking", "AvgFlowTodayMilkingNumber",
    "MilkDurationYesterdayMilkingNumber", "MilkDurationTodayMilkingNumber", "YieldYesterdayMilkingNumber", "YieldTodayMilkingNumber", "ForcedRetractYesterdayMilking",
    "ForcedRetractTodayMilking", "IdTimeYesterdayMilkingNumber", "IdTimeTodayMilkingNumber", "FlowZeroToFifteenYesterdayForMilking", "FlowZeroToFifteenTodayForMilking",
    "FlowFifteentoThirtyYesterdayForMilking", "FlowFifteentoThirtyTodayForMilking", "FlowThirtyToSixtyYesterdayForMilking", "FlowThirtyToSixtyTodayForMilking",
    "FlowSixtyTo120YesterdayForMilking", "FlowSixtyTo120TodayForMilking", "CMSLowMilkFlowYesterday", "MpcNumberTodayMilkingNumber", "YieldFirst2MinYesterdayMilking",
    "YieldFirst2MinTodayMilking", "YieldFirst2MinPercentageYesterdayMilking", "YieldFirst2MinPercentageTodayMilking"))
DEL_DIA = ("CMSMilkYieldTotalToday", "TotalMilkYieldYesterdayAndToday", "CMSAvgRelativeYieldYesterday", "CMSAvgRelativeYieldToday", "CMSAverageRelativeConductivityYesterday",
           "BloodAlarmYesterdayAnyMilking", "BloodAlarmTodayAnyMilking", "CMSConductivityAlarmYesterdayAnyMilkingNumber", "CMSMilkYesterdayAndTodayLYA",
           "RelativeYieldTodayAndYesterdayForMilkingNumber1To4")
CON_RELOJ = ("LatestRelativeYieldPercentage", "LatestYieldLast24h", "RelativeConductivityLastMilking", "LowYieldLastMilkingLast24h", "AvgDailyYieldLast48h", "RelativeYieldLast1Milking",
             "RelativeYieldLast3Milkings", "RelativeYieldLastMilkings_1", "RelativeYieldLastMilkings_2", "RelativeYieldLastMilkings_3")
ORDENO = POR_NUMERO + CUARTO + DEL_DIA + CON_RELOJ

SI_NO_ORDENO = tuple(f"{item}_{n}" for item in ("CMSBloodAlarmYesterday", "CMSBloodAlarmToday", "CMSConductivityAlarmYesterday", "MilkYesterdayMilkingNumberLYA", "MilkTodayMilkingNumberLYA",
                                                "ForcedRetractYesterdayMilking", "ForcedRetractTodayMilking")
                     for n in ((4,) if item.startswith("ForcedRetract") else (1, 2, 3, 4))) + (
    "BloodAlarmYesterdayAnyMilking", "BloodAlarmTodayAnyMilking", "CMSConductivityAlarmYesterdayAnyMilkingNumber", "CMSMilkYesterdayAndTodayLYA", "LowYieldLastMilkingLast24h")


# ---- Tercera parte: la historia (producción por mes, lactancias, descartes, condición corporal, partos)
POR_MES = tuple(f"{item}_{m}_{o}" for item in ("YieldInMonth", "AvgDailyYieldInMonth") for m in range(1, 13) for o in (0, 1))
PICOS = tuple(f"{item}_{n}" for item in ("DaysToPeakLactation", "PeakYieldLactation") for n in (1, 2, 3, 4, 5))
SUELTOS_HISTORIA = ("YesterdayDeviationSevenDayAverageYield", "YesterdayDeviationSevenDayAveragePercentage", "TotalMilkYieldLastLactation", "LastBcsValueDate", "LastBcsValuePrevLactation",
                    "LastBcsValuePrevLactationDate", "BodyScoreLatestEventDate", "LatestGroupChangeEventDate", "CullDate", "CullDecisionReason1", "CullDecisionReason2", "ExpectedCullDate",
                    "MeatWaitDaysRemaining", "LastInseminationSire", "LastCalvingEase", "DaysSinceLastDryOff", "DaysOpen", "DaysSinceLastEffectiveInsemination")
HISTORIA = POR_MES + PICOS + SUELTOS_HISTORIA

TODOS = FICHA + ORDENO + HISTORIA                       # todos los campos nuevos de la tanda
AGRUPABLES = set(SI_NO) | {"Breed", "Type"} | set(SI_NO_ORDENO) | {"CullDecisionReason1", "CullDecisionReason2", "LastCalvingEase"}


def compilar(campos, hoy="2026-11-20", **extra):
    c = im.compilar(dict({"columnas": [{"campo": x} for x in campos]}, **extra), herd=1, hoy=hoy)
    return "\n".join(c[k] for k in ("sql", "sql_resumen") if c.get(k))


def traducir(columnas, filtros=(), informes=None, oid=1):
    d = dl.armar_datos(informes or [informe(1)], columnas, list(filtros), [{"OID": k, "TypeName": v} for k, v in CLASES_7.items()])
    return dl.traducir_informe(d, oid)


def con_filtro(texto, columnas=("Number",), en_grilla=False):
    """Un informe con ese filtro: de servidor (por defecto) o el de la lista (`CustomFilter`, con `[C<oid>]`)."""
    cols = [columna(100 + i, 1, i + 1, c, ClaseItem=ANIMAL) for i, c in enumerate(columnas)]
    if en_grilla:
        return traducir(cols, informes=[informe(1, CustomFilter=texto)])
    return traducir(cols, filtros=[filtro(7, "Filtro de prueba", texto)], informes=[informe(1, ServerFilter=7)])


def condiciones(r):
    return (r["definicion"] or {}).get("condiciones", [])


class TestMismoDato(unittest.TestCase):
    def test_el_estado_los_dias_desde_el_parto_y_el_nombre_del_rodeo_son_campos_que_ya_estaban(self):
        r = traducir([columna(10, 1, 1, "Number", ClaseItem=ANIMAL), columna(11, 1, 2, "BreedingState", ClaseItem=REPRO),
                      columna(12, 1, 3, "DSLC", ClaseItem=REPRO), columna(13, 1, 4, "GroupName", ClaseItem=GRUPO)])
        self.assertEqual([c["campo"] for c in r["definicion"]["columnas"]], ["Number", "CurrentReproductionStatus", "CurrentDSLC", "AnimalGroupName"])
        self.assertEqual((r["estado"], r["faltan"]), ("completo", []))

    def test_un_dslc_de_otra_clase_es_otro_dato_y_sigue_faltando(self):
        r = traducir([columna(10, 1, 1, "Number", ClaseItem=ANIMAL), columna(11, 1, 2, "DSLC", ClaseItem=DIARIO)])
        self.assertEqual(r["faltan"], ["DSLC"])


class TestFichaDelAnimal(unittest.TestCase):
    def test_estan_todos_sin_darse_por_comparados(self):
        for id_ in FICHA:
            c = cat.CATALOGO[id_]
            self.assertFalse(c.verificado, id_)
            self.assertGreater(len(c.nota), 15, id_)

    def test_tipos(self):
        c = cat.CATALOGO
        for id_ in SI_NO:
            self.assertEqual((c[id_].tipo, c[id_].valores, c[id_].agrupable), ("txt", cat.SI_NO, True), id_)
        self.assertEqual((c["Name"].tipo, c["Breed"].tipo, c["Breed"].agrupable, c["OfficialRegNo"].tipo), ("txt", "txt", True, "txt"))
        self.assertEqual((c["AgeInYears"].tipo, c["ToBeCulledInternal"].tipo, c["ExpectedPregnancyCheckDate"].tipo), ("num", "num", "fecha"))
        # «4 a 3 m» es un texto: se ordena por los días, no por las letras
        self.assertEqual((c["AgeInYearsAndMonths"].tipo, bool(c["AgeInYearsAndMonths"].orden_expr)), ("txt", True))

    def test_cada_uno_compila_solo_y_todos_juntos(self):
        for id_ in FICHA:
            sql = compilar(["Number", id_])
            db.validate_sql(sql)
            self.assertNotIn("@HOY", sql, id_)
        db.validate_sql(compilar(list(FICHA)))

    def test_el_nombre_de_otra_clase_no_se_confunde_con_el_del_animal(self):
        r = traducir([columna(10, 1, 1, "Number", ClaseItem=ANIMAL), columna(11, 1, 2, "Name", ClaseItem=ANIMAL), columna(12, 1, 3, "Name", ClaseItem=OTRA)])
        self.assertEqual([c["campo"] for c in r["definicion"]["columnas"]], ["Number", "Name"])
        self.assertEqual(len(r["faltan"]), 1)
        self.assertIn("Drug", r["faltan"][0])

    def test_el_nombre_de_la_finca_sigue_siendo_el_de_la_finca(self):
        r = traducir([columna(10, 1, 1, "Name", ClaseItem=FINCA)])
        self.assertEqual([c["campo"] for c in r["definicion"]["columnas"]], ["FarmName"])

    def test_sin_la_clase_del_item_el_nombre_es_el_del_animal(self):
        r = traducir([columna(10, 1, 1, "Name")])
        self.assertEqual([c["campo"] for c in r["definicion"]["columnas"]], ["Name"])

    def test_el_tipo_de_animal_se_filtra_con_los_nombres_de_delpro(self):
        for delpro, aca in (("Heifer", "Vaquillona"), ("Cow", "Vaca"), ("FemaleCalf", "Ternera"), ("MaleCalf", "Ternero")):
            r = con_filtro(f"[Type] = '{delpro}'")
            self.assertEqual(condiciones(r), [{"campo": "Type", "op": "es", "valor": aca}], delpro)

    def test_un_tipo_que_no_se_pudo_identificar_no_se_inventa(self):
        r = con_filtro("[Type] = 'Freemartin'")
        self.assertEqual((condiciones(r), r["estado"]), ([], "parcial"))

    def test_los_tipos_sin_nombre_se_muestran_con_su_codigo(self):
        for codigo in (102, 104, 401):
            self.assertIn(f"WHEN {codigo} THEN 'Código {codigo}'", cat.CATALOGO["Type"].expr)

    def test_nombrar_vacas_en_un_pedido_a_la_ia_no_pide_filtrar_por_tipo(self):
        self.assertTrue(cat.CATALOGO["Type"].valores_comunes)
        self.assertFalse(cat.CATALOGO["CurrentReproductionStatus"].valores_comunes)

    def test_rodeo_de_ordene_es_el_que_tiene_el_ordene_habilitado(self):
        self.assertIn("EnableMilking = 1", cat.BLOQUES["grupo_ordene"].join + cat.CATALOGO["CMSIsMilkingGroup"].expr)
        self.assertIn("CMSGroupMilkSetting", compilar(["Number", "CMSIsMilkingGroup"]))


class TestOrdeno(unittest.TestCase):
    def test_estan_todos_sin_darse_por_comparados(self):
        self.assertEqual(len(set(ORDENO)), len(ORDENO))
        for id_ in ORDENO:
            c = cat.CATALOGO[id_]
            self.assertFalse(c.verificado, id_)
            self.assertGreater(len(c.nota), 15, id_)

    def test_las_variantes_dicen_a_que_campo_y_a_que_parametro_corresponden(self):
        for id_ in POR_NUMERO + CUARTO:
            c, valor = cat.CATALOGO[id_], id_.rsplit("_", 1)[1]
            self.assertEqual((c.item, c.parametros), (id_.rsplit("_", 1)[0], (("MilkingNumber", valor),)), id_)
        for n in (1, 2, 3):
            self.assertEqual(cat.CATALOGO[f"RelativeYieldLastMilkings_{n}"].parametros, (("NumberOfMilkings", str(n)),))

    def test_los_si_no_son_un_texto_cerrado_y_se_pueden_agrupar(self):
        for id_ in SI_NO_ORDENO:
            c = cat.CATALOGO[id_]
            self.assertEqual((c.tipo, c.valores, c.agrupable), ("txt", cat.SI_NO, True), id_)

    def test_cada_uno_compila_y_todos_juntos_en_tandas(self):
        for id_ in ORDENO:
            sql = compilar(["Number", id_])
            db.validate_sql(sql)
            self.assertNotIn("@HOY", sql, id_)
        for i in range(0, len(ORDENO), im.COLUMNAS_MAX):
            db.validate_sql(compilar(list(ORDENO[i:i + im.COLUMNAS_MAX])))

    def test_el_cuarto_ordeno_y_las_alarmas_no_agrandan_los_bloques_de_siempre(self):
        # la memoria de este SQL es chica: lo nuevo va en bloques aparte, que solo se leen si el informe lo pide
        for id_ in CUARTO:
            self.assertIn(cat.CATALOGO[id_].bloque, ("ord_ayer4", "ord_hoy4"), id_)
        self.assertNotIn("AvgConductivity", cat.BLOQUES["ord_ayer"].join)
        self.assertNotIn("MilkingNumber = 4", cat.BLOQUES["ord_hoy"].join)

    def test_el_importador_elige_la_variante_por_el_numero_de_ordeno(self):
        cols = [columna(10, 1, 1, "Number", ClaseItem=ANIMAL), columna(11, 1, 2, "CMSBloodAlarmYesterday", ClaseItem=42), columna(12, 1, 3, "YieldTodayMilkingNumber", ClaseItem=42),
                columna(13, 1, 4, "RelativeYieldLastMilkings", ClaseItem=42)]
        d = dl.armar_datos([informe(1)], cols, [], [{"OID": k, "TypeName": v} for k, v in CLASES_7.items()],
                           [{"columna": 11, "nombre": "MilkingNumber", "valor": "2"}, {"columna": 12, "nombre": "MilkingNumber", "valor": "4"}, {"columna": 13, "nombre": "NumberOfMilkings", "valor": "3"}])
        r = dl.traducir_informe(d, 1)
        self.assertEqual([c["campo"] for c in r["definicion"]["columnas"]], ["Number", "CMSBloodAlarmYesterday_2", "YieldTodayMilkingNumber_4", "RelativeYieldLastMilkings_3"])
        self.assertEqual(r["faltan"], [])

    def test_los_ordenos_de_hoy_con_leche_son_el_mismo_campo_con_otro_nombre(self):
        r = traducir([columna(10, 1, 1, "Number", ClaseItem=ANIMAL), columna(11, 1, 2, "CMSNumberOfMilkingsToday", ClaseItem=42),
                      columna(12, 1, 3, "RelativeConductivityTodayMilking2", ClaseItem=42)])
        self.assertEqual([c["campo"] for c in r["definicion"]["columnas"]], ["Number", "CMSMilkingsTodayCount", "CMSRelativeConductivityToday_2"])

    def test_la_conductividad_relativa_de_un_ordeno_en_un_filtro(self):
        r = con_filtro("[RelativeConductivityYesterdayMilking3] > 115")
        self.assertEqual(condiciones(r), [{"campo": "CMSRelativeConductivityYesterday_3", "op": ">", "valor": 115}])

    def test_los_del_reloj_usan_la_hora_de_la_pc(self):
        for id_ in CON_RELOJ:
            self.assertIn("GETDATE()", compilar(["Number", id_]), id_)

    def test_la_alarma_desde_el_ultimo_ordeno_se_puede_contar_y_agrupar(self):
        """La «alarma de leche baja en el último ordeño» compara contra la última alarma del animal, calculada aparte: con una subconsulta adentro del campo SQL Server no la deja contar ni agrupar."""
        sql = compilar(["Number", "LowYieldLastMilkingLast24h"], agrupar_por=["LowYieldLastMilkingLast24h"])
        self.assertIn("ulb.fin >= u1.EndTime", sql)
        self.assertIn("y.LowYieldAlarm = 1", sql)
        self.assertNotIn("SELECT", cat.CATALOGO["LowYieldLastMilkingLast24h"].expr)
        db.validate_sql(compilar(["LowYieldLastMilkingLast24h"], detalle=False, agrupar_por=["LowYieldLastMilkingLast24h"]))


class TestHistoria(unittest.TestCase):
    def test_estan_todos_sin_darse_por_comparados(self):
        self.assertEqual(len(set(HISTORIA)), len(HISTORIA))
        for id_ in HISTORIA:
            c = cat.CATALOGO[id_]
            self.assertFalse(c.verificado, id_)
            self.assertGreater(len(c.nota), 15, id_)

    def test_cada_uno_compila_y_todos_juntos_en_tandas(self):
        for id_ in HISTORIA:
            sql = compilar(["Number", id_])
            db.validate_sql(sql)
            self.assertNotIn("@HOY", sql, id_)
        for i in range(0, len(HISTORIA), im.COLUMNAS_MAX):
            db.validate_sql(compilar(list(HISTORIA[i:i + im.COLUMNAS_MAX])))

    def test_la_leche_de_un_mes_lleva_los_dos_parametros_de_delpro(self):
        c = cat.CATALOGO["AvgDailyYieldInMonth_3_1"]
        self.assertEqual((c.item, c.parametros), ("AvgDailyYieldInMonth", (("Month", "3"), ("YearOffset", "1"))))
        sql = compilar(["Number", "YieldInMonth_3_1"], hoy="2026-11-20")
        self.assertIn("DATEFROMPARTS(YEAR(CONVERT(date, '2026-11-20', 23)) - 1, 3, 1)", sql)

    def test_cada_mes_se_lee_aparte(self):
        # un solo bloque con los 24 meses leería dos años de registros diarios: la memoria de este SQL no alcanza
        self.assertEqual(len({cat.CATALOGO[i].bloque for i in POR_MES}), 24)

    def test_el_importador_elige_el_mes_y_la_lactancia(self):
        cols = [columna(10, 1, 1, "Number", ClaseItem=ANIMAL), columna(11, 1, 2, "YieldInMonth", ClaseItem=42), columna(12, 1, 3, "PeakYieldLactation", ClaseItem=42),
                columna(13, 1, 4, "LastCalvingEase", ClaseItem=REPRO)]
        d = dl.armar_datos([informe(1)], cols, [], [{"OID": k, "TypeName": v} for k, v in CLASES_7.items()],
                           [{"columna": 11, "nombre": "YearOffset", "valor": "0"}, {"columna": 11, "nombre": "Month", "valor": "7"}, {"columna": 12, "nombre": "LactationNumber", "valor": "5"}])
        r = dl.traducir_informe(d, 1)
        self.assertEqual([c["campo"] for c in r["definicion"]["columnas"]], ["Number", "YieldInMonth_7_0", "PeakYieldLactation_5", "LastCalvingEase"])

    def test_los_de_la_camara_solo_donde_hay_camara(self):
        for id_ in ("LastBcsValueDate", "LastBcsValuePrevLactation", "LastBcsValuePrevLactationDate"):
            self.assertEqual(cat.CATALOGO[id_].tabla, "BcsDailyData", id_)
        self.assertEqual(cat.CATALOGO["BodyScoreLatestEventDate"].tabla, "")

    def test_las_rutas_de_la_reproduccion(self):
        r = con_filtro("[ReproductionInfo.DaysOpen] > 120")
        self.assertEqual(condiciones(r), [{"campo": "DaysOpen", "op": ">", "valor": 120}])

    def test_la_fecha_del_ultimo_control_corporal_cargado_sale_del_mismo_bloque(self):
        self.assertEqual(cat.CATALOGO["BodyScoreLatestEventDate"].bloque, cat.CATALOGO["BodyScore"].bloque)


class TestFiltrosDeFabrica(unittest.TestCase):
    def test_el_rodeo_de_ordene_se_filtra_por_la_ruta_de_delpro(self):
        r = con_filtro("[Group.CMSIsMilkingGroup] = True")
        self.assertEqual(condiciones(r), [{"campo": "CMSIsMilkingGroup", "op": "es", "valor": "Sí"}])
        self.assertEqual(r["estado"], "completo")

    def test_numero_mayor_que_cero_ya_se_cumple_siempre_y_no_estorba(self):
        for texto in ("[Number] >= 1", "[Number] > 0", "Number >= 1b", "[Number] <> 0"):
            r = con_filtro(texto)
            self.assertEqual((condiciones(r), r["estado"]), ([], "completo"), texto)

    def test_el_resto_del_filtro_se_trae_igual(self):
        r = con_filtro("[Number] >= 1 And [CurrentLactationNumber] >= 2")
        self.assertEqual(condiciones(r), [{"campo": "CurrentLactationNumber", "op": ">=", "valor": 2}])
        self.assertEqual(r["estado"], "completo")

    def test_otra_comparacion_del_numero_sigue_sin_traerse(self):
        for texto in ("[Number] >= 500", "[Number] < 1"):
            r = con_filtro(texto)
            self.assertEqual(r["estado"], "parcial", texto)

    def test_distinto_de_en_una_lista_cerrada_son_los_demas_valores(self):
        r = con_filtro("[ReproductionInfo.BreedingState] <> 'Heifer'")
        self.assertEqual(len(condiciones(r)), 1)
        c = condiciones(r)[0]
        self.assertEqual((c["campo"], c["op"]), ("CurrentReproductionStatus", "en"))
        self.assertEqual(c["valor"], [v for v in cat.CATALOGO["CurrentReproductionStatus"].valores if v != "Vaquillona"])
        self.assertEqual(r["estado"], "completo")

    def test_distinto_de_en_el_filtro_de_la_lista_no_deja_afuera_a_los_sin_dato(self):
        # DelPro evalúa el filtro de la lista en memoria: un animal sin estado también pasa el «distinto de»; «es uno de» solo lo dejaría afuera (desde el 30/11/2026 va con «o sin dato»)
        r = con_filtro("[C101] <> 'Heifer'", columnas=("Number", "CurrentReproductionStatus"), en_grilla=True)
        alternativas = condiciones(r)[0]["o"]
        self.assertEqual(alternativas[0], [{"campo": "CurrentReproductionStatus", "op": "sin_dato"}])
        self.assertEqual((alternativas[1][0]["op"], r["estado"]), ("en", "completo"))

    def test_distinto_de_en_un_texto_libre_es_no_es_ninguno_de(self):                # desde el 30/11/2026 hay «no es ninguno de» (tests/test_informes_filtros.py)
        r = con_filtro("[AnimalGroupName] <> 'Rodeo 9'")
        self.assertEqual((condiciones(r), r["estado"]), ([{"campo": "AnimalGroupName", "op": "no_en", "valor": ["Rodeo 9"]}], "completo"))
        r = con_filtro("[C101] <> 'Rodeo 9'", columnas=("Number", "AnimalGroupName"), en_grilla=True)          # en memoria, un animal sin rodeo también pasa
        self.assertEqual([[h["op"] for h in a] for a in condiciones(r)[0]["o"]], [["sin_dato"], ["no_en"]])
        r = con_filtro("[C101] <> 'x'", columnas=("Number", "LastInseminationSemen"), en_grilla=True)           # en un campo sin comparar no se puede
        self.assertEqual((condiciones(r), r["estado"]), ([], "parcial"))


if __name__ == "__main__":
    unittest.main()
