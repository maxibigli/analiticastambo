"""Más filtros de DelPro (30/11/2026, pedido del usuario: «dale con los campos esos y seguí avanzando»): «control de gestación por hacer», «secado por hacer» y la fecha del último parto de la
reproducción; «sin dato» y «con dato»; y «no (…)».

Motor: tres operadores más. `sin_dato` y `con_dato` no llevan valor; `no_en` («no es ninguno de») lleva una lista, como `en`. Como todo operador de SQL, `no_en` deja afuera a los animales sin dato.

Importador: un «sin dato» solo se traduce en los campos donde el vacío de acá es el MISMO que el de DelPro (comparado con sus fórmulas: `dl.VACIOS_COMO_DELPRO`); un «no» se reescribe con las reglas
de la lógica («no (a y b)» = «no a» o «no b»; «no entre 1 y 5» = «menor que 1» o «mayor que 5»), y lo que no se puede reescribir queda dicho.

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_informes_filtros -v
"""
import unittest

import db
import informes_catalogo as cat
import informes_delpro as dl
import informes_guardados as ig
import informes_lenguaje as il
import informes_motor as im
import informes_serie as isr
from tests.test_informes_delpro import columna, datos, filtro, informe

HOY = "2026-11-20"


def defn(*condiciones, **extra):
    return dict({"columnas": [{"campo": "Number"}], "condiciones": list(condiciones)}, **extra)


def c(campo, op, valor=None):
    d = {"campo": campo, "op": op}
    if valor is not None:
        d["valor"] = valor
    return d


def sin(campo):
    return c(campo, "sin_dato")


def con(campo):
    return c(campo, "con_dato")


def o(*alternativas):
    return {"o": [list(a) for a in alternativas]}


def where(definicion):
    sql = im.compilar(definicion, herd=1, hoy=HOY)["sql"]
    db.validate_sql(sql)
    return sql.split("WHERE ", 1)[1].split("\nORDER BY")[0]


def cond(texto, en_memoria=False, previas=(), maximo=im.CONDICIONES_MAX):
    """Condiciones y pendientes de un filtro escrito con los nombres de DelPro (como el de servidor). `en_memoria`: como si fuera el filtro de la lista."""
    return dl.condiciones_de(texto, dl.resolver_por_nombre(cat.CATALOGO), cat.CATALOGO, maximo, previas=previas, en_memoria=en_memoria)


# ------------------------------------------------------------------------------------------------------------ el motor

class TestElMotor(unittest.TestCase):
    def test_sin_dato_y_con_dato(self):
        self.assertIn("(b.ExitDate) IS NULL", where(defn(sin("ExitDate"))))
        self.assertIn("(b.ExitDate) IS NOT NULL", where(defn(con("ExitDate"))))
        self.assertIn("(b.TransponderID) IS NULL", where(defn(sin("TransponderID"))))
        w = where(defn(sin("SevenDayAverage")))
        self.assertIn("(p7.prom7) IS NULL", w)
        self.assertIn(") p7 ON", im.compilar(defn(sin("SevenDayAverage")), herd=1)["sql"])          # el bloque del campo se une

    def test_no_es_ninguno_de(self):
        self.assertIn("NOT IN (14, 15)", where(defn(c("AnimalGroupNumber", "no_en", [14, 15]))))
        self.assertIn("NOT IN (N'Rodeo 9', N'PreParto')", where(defn(c("AnimalGroupName", "no_en", ["Rodeo 9", "PreParto", "Rodeo 9"]))))

    def test_los_que_no_llevan_valor_no_aceptan_uno(self):
        for op in ("sin_dato", "con_dato"):
            im.compilar(defn(c("ExitDate", op, "")), herd=1)                                         # un valor vacío es no tener valor
            for malo in (1, "x", [1]):
                with self.assertRaises(im.InformeError, msg=f"{op} {malo!r}"):
                    im.compilar(defn(c("ExitDate", op, malo)), herd=1)

    def test_no_es_ninguno_de_pide_una_lista_y_no_vale_para_fechas(self):
        for malo in (c("AnimalGroupNumber", "no_en", 3), c("AnimalGroupNumber", "no_en", []), c("AnimalGroupNumber", "no_en"),
                     c("AnimalGroupNumber", "no_en", list(range(im.LISTA_MAX + 1))), c("LastCalvingDate", "no_en", ["2026-01-01"]),
                     c("AnimalGroupNumber", "no_en", ["1; DROP TABLE x"])):
            with self.assertRaises(im.InformeError, msg=repr(malo)):
                im.compilar(defn(malo), herd=1)

    def test_valen_en_un_grupo_o_y_en_el_resumen_el_grafico_y_la_poblacion(self):
        d = defn(o([sin("ExitDate")], [c("AnimalGroupNumber", "no_en", [1])]), columnas=[{"campo": "CurrentDIM", "resumen": "avg"}], detalle=False)
        comp = im.compilar(d, herd=1, hoy=HOY)
        for sql in (comp["sql_resumen"], im.poblacion_sql(d, herd=1, hoy=HOY)):
            self.assertIn("(b.ExitDate) IS NULL", sql)
            self.assertIn("NOT IN (1)", sql)
        s = isr.compilar_serie(d, {"periodo": "30", "solo_informe": True}, hoy=HOY, herd=1)
        self.assertIn("(b.ExitDate) IS NULL", s["sql"])

    def test_en_palabras(self):
        lineas = im.describir_condiciones(defn(sin("ExitDate"), con("LastCalvingDate"), c("AnimalGroupName", "no_en", ["Rodeo 9", "PreParto"])))
        self.assertEqual(lineas, ["Fecha de salida sin dato", "Fecha del último parto con dato", "Nombre del grupo no es ninguno de «Rodeo 9», «PreParto»"])
        self.assertEqual(im.describir_condiciones(defn(c("AnimalGroupNumber", "no_en", [14]))), ["Número del grupo no es ninguno de 14"])

    def test_se_guardan_y_vuelven_igual(self):
        d = defn(sin("ExitDate"), c("AnimalGroupNumber", "no_en", [14]))
        self.assertEqual(ig.validar_definicion(d)["condiciones"], d["condiciones"])

    def test_la_ia_sigue_con_los_operadores_de_antes(self):
        ops = set(il.esquema()["properties"]["condiciones"]["items"]["properties"]["op"]["enum"])
        self.assertFalse(ops & {"sin_dato", "con_dato", "no_en"})
        self.assertNotIn("no_en", il.sistema(__import__("datetime").date(2026, 11, 20)))


# ------------------------------------------------------------------------------------------------------------ «por hacer» y la reproducción

class TestLosFiltrosDeLaReproduccion(unittest.TestCase):
    def test_control_de_gestacion_y_secado_por_hacer(self):
        for ruta, campo in (("ReproductionInfo.PregCheckDue", "PregCheckDue"), ("ReproductionInfo.DryOffDue", "DryOffDue"),
                            ("[<AnimalExtended>ReproductionInfo.PregCheckDue]", "PregCheckDue"), ("[ReproductionInfo.DryOffDue]", "DryOffDue")):
            cs, pend = cond(f"{ruta} = True")
            self.assertEqual((cs, pend), ([{"campo": campo, "op": "es", "valor": "Sí"}], []), ruta)

    def test_la_fecha_del_ultimo_parto_de_la_reproduccion_es_la_del_catalogo(self):
        # DelPro la define como `Animal.LatestHistoryIndex.Calving.EventDate` (DDMReportItem) y AnimalReproductionInfo no tiene esa columna: es el mismo dato
        cs, pend = cond("ReproductionInfo.LastCalvingDate > #2026-01-01#")
        self.assertEqual((cs, pend), ([c("LastCalvingDate", ">", "2026-01-01")], []))
        cs, pend = cond("ReproductionInfo.LastCalvingDate Is Null")
        self.assertEqual((cs, pend), ([sin("LastCalvingDate")], []))
        cs, pend = cond("ReproductionInfo.LastDryOffDate Is Null")
        self.assertEqual((cs, pend), ([sin("LastDryOffDate")], []))

    def test_el_filtro_de_un_o_con_control_por_hacer(self):
        cs, pend = cond("ReproductionInfo.PregCheckDue = True And [CurrentLactationNumber] >= 1 Or [CurrentLactationNumber] = 0 And ReproductionInfo.PregCheckDue = True")
        self.assertEqual(pend, [])
        self.assertEqual([[h["campo"] for h in a] for a in cs[0]["o"]], [["PregCheckDue", "CurrentLactationNumber"], ["CurrentLactationNumber", "PregCheckDue"]])

    def test_una_ruta_de_la_reproduccion_sin_comprobar_no_afirma_que_sea_distinta(self):
        cs, pend = cond("ReproductionInfo.SevenDayAverage > 5")                              # no es una propiedad que se haya comprobado
        self.assertEqual(cs, [])
        self.assertNotIn("distint", pend[0]["motivo"])
        self.assertIn("no se comprobó", pend[0]["motivo"])


# ------------------------------------------------------------------------------------------------------------ sin dato y con dato

class TestSinDatoYConDato(unittest.TestCase):
    def test_sin_dato_en_un_campo_comprobado(self):
        for texto in ("[ExitDate] Is Null", "IsNull([ExitDate])", "ISNULL([ExitDate])", "IsNull(ExitDate)"):
            self.assertEqual(cond(texto), ([sin("ExitDate")], []), texto)
        self.assertEqual(cond("[LastPregnancyCheckDate] Is Null", en_memoria=True), ([sin("LastPregnancyCheckDate")], []))

    def test_sin_dato_en_un_campo_sin_comprobar_queda_dicho(self):
        cs, pend = cond("[CurrentDIM] Is Null")                            # DelPro da 0 a una vaca sin lactancia: acá queda vacío, no es lo mismo
        self.assertEqual(cs, [])
        self.assertIn("SIN dato", pend[0]["motivo"])

    def test_o_con_sin_dato(self):
        cs, pend = cond("[TransponderID] Is Null Or [TransponderID] = ''")
        self.assertEqual(pend, [])
        self.assertEqual(cs, [o([sin("TransponderID")], [c("TransponderID", "es", "")])])

    def test_con_dato_solo_se_trae_en_un_campo_comprobado(self):
        self.assertEqual(cond("[SevenDayAverage] Is Not Null"), ([con("SevenDayAverage")], []))
        self.assertEqual(cond("[YieldYesterdayForAllMilkingInSession_2] Is Not Null", en_memoria=True), ([con("YieldYesterdayForAllMilkingInSession_2")], []))
        cs, pend = cond("[CurrentDIM] Is Not Null")
        self.assertEqual(cs, [])
        self.assertIn("tenga dato", pend[0]["motivo"])

    def test_con_dato_sigue_sobrando_si_otra_condicion_ya_lo_pide(self):
        self.assertEqual(cond("[SevenDayAverage] < 18 And [SevenDayAverage] Is Not Null", en_memoria=True), ([c("SevenDayAverage", "<", 18)], []))

    def test_un_con_dato_cubre_al_menor_que_de_la_grilla(self):
        self.assertEqual(cond("[SevenDayAverage] < 18 And [SevenDayAverage] Is Not Null", en_memoria=True)[1], [])
        cs, pend = cond("[ExitDate] Is Not Null And [CurrentLactationNumber] < 5", en_memoria=True)      # el «con dato» de otro campo no cubre
        self.assertEqual(cs, [con("ExitDate")])
        self.assertEqual(len(pend), 1)

    def test_un_sin_dato_no_cubre_al_menor_que_de_la_grilla(self):
        # en DelPro «sin dato y menor que 18» es verdadero para un animal sin dato; con un «menor que» solo, acá no habría ninguno: va con su «o sin dato»
        con_vacios = o([sin("SevenDayAverage")], [c("SevenDayAverage", "<", 18)])
        cs, pend = cond("[SevenDayAverage] Is Null And [SevenDayAverage] < 18", en_memoria=True)
        self.assertEqual((cs, pend), ([sin("SevenDayAverage"), con_vacios], []))
        # igual con una condición que ya se había aceptado de «sin dato»
        cs, pend = cond("[SevenDayAverage] < 18", en_memoria=True, previas=[sin("SevenDayAverage")])
        self.assertEqual((cs, pend), ([con_vacios], []))
        # dentro de un grupo, en cambio, no se agrega el «o»: queda dicho
        cs, pend = cond("[SevenDayAverage] Is Null And ([SevenDayAverage] < 18 Or [CurrentDIM] > 3)", en_memoria=True)
        self.assertEqual(cs, [sin("SevenDayAverage")])
        self.assertEqual(len(pend), 1)

    def test_con_dato_dentro_de_una_alternativa(self):
        cs, pend = cond("[YieldTodayForAllMilkingInSession_2] Is Not Null Or [CurrentDIM] > 300")
        self.assertEqual(pend, [])
        self.assertEqual(cs, [o([con("YieldTodayForAllMilkingInSession_2")], [c("CurrentDIM", ">", 300)])])
        cs, pend = cond("[SevenDayAverage] < 18 And [SevenDayAverage] Is Not Null Or [CurrentDIM] > 300", en_memoria=True)
        self.assertEqual(pend, [])
        self.assertEqual(cs, [o([c("SevenDayAverage", "<", 18)], [c("CurrentDIM", ">", 300)])])

    def test_con_dato_en_un_campo_sin_comprobar_dentro_de_un_o_deja_afuera_el_grupo(self):
        cs, pend = cond("[CurrentDIM] Is Not Null Or [CurrentLactationNumber] = 1")
        self.assertEqual(cs, [])
        self.assertIn("tenga dato", pend[0]["motivo"])

    def test_los_campos_comprobados_existen_en_el_catalogo(self):
        self.assertTrue(dl.VACIOS_COMO_DELPRO <= set(cat.CATALOGO), dl.VACIOS_COMO_DELPRO - set(cat.CATALOGO))
        for campo in ("ExitDate", "BirthDate", "TransponderID", "LastCalvingDate", "LastPregnancyCheckDate", "ExpectedDryOffDate", "DaysToDryOff", "SevenDayAverage",
                      "YieldYesterday", "MilkYieldLast24Hrs", "LastBcsValueDate", "IdTimeTodayMilkingNumber_3", "YieldTodayForAllMilkingInSession_1"):
            self.assertIn(campo, dl.VACIOS_COMO_DELPRO)
        self.assertNotIn("CurrentDIM", dl.VACIOS_COMO_DELPRO)

    def test_la_leche_de_ayer_queda_vacia_sin_leche_como_en_delpro(self):
        # DelPro: AnimalDailys[TotalYield > 0 And DateOnly = ayer].Sum(TotalYield): un registro del día en 0 queda vacío, no 0
        sql = im.compilar({"columnas": [{"campo": "YieldYesterday"}]}, herd=1, hoy=HOY)["sql"]
        self.assertIn("CASE WHEN ly.TotalYield > 0 THEN ly.TotalYield END", sql)


# ------------------------------------------------------------------------------------------------------------ «no»

class TestNo(unittest.TestCase):
    def test_no_es_uno_de(self):
        self.assertEqual(cond("Not [AnimalGroupNumber] In (14)"), ([c("AnimalGroupNumber", "no_en", [14])], []))
        self.assertEqual(cond("Not ([AnimalGroupName] In ('Rodeo 9', 'PreParto'))"), ([c("AnimalGroupName", "no_en", ["Rodeo 9", "PreParto"])], []))
        self.assertEqual(cond("Not [CurrentDIM] In (0, 1, 2, 3)"), ([c("CurrentDIM", "no_en", [0, 1, 2, 3])], []))

    def test_no_es_uno_de_en_una_lista_cerrada_son_los_demas(self):
        cs, pend = cond("Not ReproductionInfo.BreedingState In ('Heifer', 'Dry')")
        valores = [v for v in cat.CATALOGO["CurrentReproductionStatus"].valores if v not in ("Vaquillona", "Seca")]
        self.assertEqual((cs, pend), ([c("CurrentReproductionStatus", "en", valores)], []))
        self.assertEqual(cond("Not [IsPregnant] = True"), ([c("IsPregnant", "es", "No")], []))

    def test_no_en_la_grilla_deja_pasar_a_los_sin_dato(self):
        cs, pend = cond("Not [CurrentLactationNumber] In (14)", en_memoria=True)             # un campo sin comparar: no se puede saber
        self.assertEqual((cs, len(pend)), ([], 1))
        self.assertIn("sin dato", pend[0]["motivo"])
        cs, pend = cond("Not [AnimalGroupNumber] In (14) And [AnimalGroupNumber] > 0", en_memoria=True)
        self.assertEqual(pend, [])
        self.assertEqual(cs, [c("AnimalGroupNumber", "no_en", [14]), c("AnimalGroupNumber", ">", 0)])

    def test_no_entre_es_menor_o_mayor(self):
        cs, pend = cond("Not [DaysSinceLastInsemination] Between(0, 7)")
        self.assertEqual((cs, pend), ([o([c("DaysSinceLastInsemination", "<", 0)], [c("DaysSinceLastInsemination", ">", 7)])], []))
        cs, pend = cond("Not InDateRange([LastCalvingDate], #2026-01-01#, #2026-02-01#)")
        self.assertEqual(cs, [o([c("LastCalvingDate", "<", "2026-01-01")], [c("LastCalvingDate", ">=", "2026-02-01")])])

    def test_de_morgan(self):
        cs, pend = cond("Not ([IsPregnant] = True And [CurrentDIM] > 5)")
        self.assertEqual((cs, pend), ([o([c("IsPregnant", "es", "No")], [c("CurrentDIM", "<=", 5)])], []))
        cs, pend = cond("Not ([CurrentDIM] > 5 Or [CurrentDIM] < 2)")
        self.assertEqual((cs, pend), ([c("CurrentDIM", "<=", 5), c("CurrentDIM", ">=", 2)], []))
        self.assertEqual(cond("Not Not [CurrentDIM] > 5"), ([c("CurrentDIM", ">", 5)], []))
        self.assertEqual(cond("Not [CurrentDIM] <> 5"), ([c("CurrentDIM", "=", 5)], []))
        self.assertEqual(cond("Not [CurrentDIM] = 5"), ([c("CurrentDIM", "<>", 5)], []))
        self.assertEqual(cond("!([CurrentDIM] >= 5)"), ([c("CurrentDIM", "<", 5)], []))

    def test_no_sin_dato_es_con_dato_y_al_reves(self):
        self.assertEqual(cond("Not IsNull([ExitDate])"), ([con("ExitDate")], []))
        self.assertEqual(cond("Not [ExitDate] Is Null"), ([con("ExitDate")], []))
        self.assertEqual(cond("Not [ExitDate] Is Not Null"), ([sin("ExitDate")], []))

    def test_un_si_no_suelto(self):
        self.assertEqual(cond("[InMilk]"), ([c("InMilk", "es", "Sí")], []))
        self.assertEqual(cond("Not [InMilk]"), ([c("InMilk", "es", "No")], []))
        cs, pend = cond("[CurrentDIM]")                                        # un número suelto no es una condición
        self.assertEqual((cs, len(pend)), ([], 1))
        cs, pend = cond("Not [CurrentDIM]")
        self.assertEqual((cs, len(pend)), ([], 1))

    def test_distinto_de_un_texto_es_no_es_ninguno_de(self):
        self.assertEqual(cond("[AnimalGroupName] <> 'Rodeo 9'"), ([c("AnimalGroupName", "no_en", ["Rodeo 9"])], []))
        cs, pend = cond("[LastInseminationSemen] <> 'x'", en_memoria=True)                    # un campo sin comparar: en memoria no se puede
        self.assertEqual((cs, len(pend)), ([], 1))

    def test_lo_que_no_se_puede_negar_queda_dicho(self):
        for texto in ("Not Contains([AnimalGroupName], 'x')", "Not [AnimalGroupName] Like 'x%'", "Not IsOutlookIntervalToday([LastCalvingDate])",     # (sin «no» sí se trae: tests/test_informes_fechas_relativas.py)
                      "Not ([CurrentDIM] + 1 > 2)"):
            cs, pend = cond(texto)
            self.assertEqual((cs, len(pend)), ([], 1), texto)

    def test_el_pendiente_de_un_no_se_entiende(self):
        _, pend = cond("Not Contains([AnimalGroupName], 'x')")
        self.assertTrue(pend[0]["texto"].startswith("no ("), pend[0]["texto"])

    def test_no_adentro_de_un_o(self):
        cs, pend = cond("[IsPregnant] = True And Not [AnimalGroupNumber] In (14) Or [CurrentDIM] < 2")
        self.assertEqual(pend, [])
        self.assertEqual(cs, [o([c("IsPregnant", "es", "Sí"), c("AnimalGroupNumber", "no_en", [14])], [c("CurrentDIM", "<", 2)])])

    def test_un_no_muy_anidado_no_rompe(self):
        texto = "Not (" * 18 + "[CurrentDIM] > 5" + ")" * 18                       # 18 «no» y 18 paréntesis: casi el tope de niveles del lector
        self.assertEqual(cond(texto), ([c("CurrentDIM", ">", 5)], []))
        cs, pend = cond("Not (" * 30 + "[CurrentDIM] > 5" + ")" * 30)             # pasado el tope no se lee, y se avisa
        self.assertEqual((cs, len(pend)), ([], 1))

    def test_lo_que_sale_siempre_compila(self):
        textos = ["Not [AnimalGroupNumber] In (14)", "IsNull([ExitDate]) And Not [DaysSinceLastInsemination] Between(0, 7)",
                  "[TransponderID] Is Null Or [TransponderID] = ''", "ReproductionInfo.PregCheckDue = True And [SevenDayAverage] Is Not Null",
                  "Not ([IsPregnant] = True And [CurrentDIM] > 5) And [AnimalGroupName] <> 'x'"]
        for t in textos:
            cs, pend = cond(t)
            self.assertEqual(pend, [], t)
            db.validate_sql(im.compilar({"columnas": [{"campo": "Number"}], "condiciones": cs}, herd=1)["sql"])


# ------------------------------------------------------------------------------------------------------------ el filtro de la lista deja pasar a los sin dato

class TestElFiltroDeLaListaYLosSinDato(unittest.TestCase):
    """DelPro evalúa el filtro de la lista en memoria: un animal sin dato pasa un «menor que», un «distinto de» o un «no es uno de». En un campo comprobado eso se copia con un «o»."""

    def test_en_un_campo_comprobado_se_trae_con_un_o_sin_dato(self):
        cs, pend = cond("[AnimalGroupName] <> 'Rodeo 9'", en_memoria=True)
        self.assertEqual((cs, pend), ([o([sin("AnimalGroupName")], [c("AnimalGroupName", "no_en", ["Rodeo 9"])])], []))
        cs, pend = cond("[SevenDayAverage] <= 18.5", en_memoria=True)
        self.assertEqual((cs, pend), ([o([sin("SevenDayAverage")], [c("SevenDayAverage", "<=", 18.5)])], []))
        cs, pend = cond("[ReproductionInfo.BreedingState] <> 'Heifer'", en_memoria=True)
        self.assertEqual(pend, [])
        self.assertEqual([[h["campo"] for h in a] for a in cs[0]["o"]], [["CurrentReproductionStatus"], ["CurrentReproductionStatus"]])
        self.assertEqual(cs[0]["o"][0][0]["op"], "sin_dato")
        db.validate_sql(im.compilar(defn(*cs), herd=1)["sql"])

    def test_los_dias_en_ordeno_vacios_valen_0_en_delpro(self):
        # «no es uno de 0, 1»: en DelPro un animal sin lactancia tiene 0 días y queda afuera, como acá
        self.assertEqual(cond("Not [CurrentDIM] In (0, 1)", en_memoria=True), ([c("CurrentDIM", "no_en", [0, 1])], []))
        self.assertEqual(cond("[CurrentDIM] <> 0", en_memoria=True), ([c("CurrentDIM", "<>", 0)], []))
        # y si el 0 cumple, entran también los vacíos
        self.assertEqual(cond("Not [CurrentDIM] In (1, 2)", en_memoria=True), ([o([sin("CurrentDIM")], [c("CurrentDIM", "no_en", [1, 2])])], []))
        self.assertEqual(cond("[CurrentDIM] < 5", en_memoria=True), ([o([sin("CurrentDIM")], [c("CurrentDIM", "<", 5)])], []))
        self.assertEqual(cond("[CurrentDIM] <= -1", en_memoria=True), ([c("CurrentDIM", "<=", -1)], []))

    def test_el_filtro_de_servidor_no_cambia(self):
        self.assertEqual(cond("[CurrentDIM] < 5"), ([c("CurrentDIM", "<", 5)], []))
        self.assertEqual(cond("[SevenDayAverage] <= 18.5"), ([c("SevenDayAverage", "<=", 18.5)], []))

    def test_lo_que_ya_pide_dato_no_lleva_el_o(self):
        self.assertEqual(cond("[SevenDayAverage] < 18 And [SevenDayAverage] > 3", en_memoria=True),
                         ([c("SevenDayAverage", "<", 18), c("SevenDayAverage", ">", 3)], []))

    def test_en_un_campo_sin_comprobar_sigue_sin_traerse(self):
        cs, pend = cond("[CurrentLactationNumber] < 3", en_memoria=True)
        self.assertEqual((cs, len(pend)), ([], 1))
        self.assertIn("sin dato", pend[0]["motivo"])

    def test_un_informe_de_la_lista_con_no_es_uno_de(self):
        cols = [columna(2922, 1, 1, "CurrentDIM"), columna(2923, 1, 2, "Number")]
        r = dl.traducir_informe(datos([informe(1, CustomFilter="Not [C2922] In (0b, 1b, 2b, 3b)")], cols), 1)
        self.assertEqual(r["estado"], "completo", r["diferencias"])
        self.assertEqual(r["definicion"]["condiciones"], [c("CurrentDIM", "no_en", [0, 1, 2, 3])])


# ------------------------------------------------------------------------------------------------------------ un informe entero

class TestUnInforme(unittest.TestCase):
    def tr(self, texto_filtro, cols=("Number",), **kw):
        d = datos([informe(1, ServerFilter=7, **kw)], [columna(100 + i, 1, i, it) for i, it in enumerate(cols)], [filtro(7, "F", texto_filtro)])
        return dl.traducir_informe(d, 1)

    def test_salio_sin_dato_y_secado_por_hacer(self):
        r = self.tr("ReproductionInfo.DryOffDue = True And ExitDate Is Null")
        self.assertEqual(r["estado"], "completo", r["diferencias"])
        self.assertEqual(r["definicion"]["condiciones"], [c("DryOffDue", "es", "Sí"), sin("ExitDate")])

    def test_el_filtro_de_la_grilla_con_dato(self):
        cols = [columna(2971, 1, 1, "IdTimeTodayMilkingNumber_1"), columna(2972, 1, 2, "Number")]
        d = datos([informe(1, CustomFilter="[C2971] Is Not Null")], cols)
        r = dl.traducir_informe(d, 1)
        self.assertEqual(r["estado"], "completo", r["diferencias"])
        self.assertEqual(r["definicion"]["condiciones"], [con("IdTimeTodayMilkingNumber_1")])


if __name__ == "__main__":
    unittest.main()
