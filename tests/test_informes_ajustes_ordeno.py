"""Los ajustes de ordeño de cada vaca (30/11/2026, pedido «dale, seguí con los informes que faltan»): «no ordeñar», desechar la leche, tratar y los códigos de recordatorio, que piden tres informes de fábrica
de DeLaval; y el tope de columnas, que dejaba incompleto un informe del tambo con 49. Las fórmulas son las de DelPro (`DDMReportItem.Expression`): sus fechas se ven solo si no terminaron antes del comienzo del
día de ordeñe (`MilkingDayStartTime('today')`: el día de «Calcular al» a la hora de cambio de día de la finca).

La cuenta de cada campo se comparó aparte contra la base local (copia del 20/11/2026); acá se cuida que salgan de las tablas y las cuentas correctas y que los informes de DelPro se traduzcan.

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_informes_ajustes_ordeno -v
"""
import unittest

import db
import informes_catalogo as cat
import informes_delpro as dl
import informes_motor as im
from tests.test_informes_delpro import columna, datos, filtro, informe


def tr(informes, columnas, filtros=()):
    return dl.traducir_informe(datos(informes, columnas, filtros), 1)


SI_NO = ("CMSDumpMilk", "CMSTreat", "CMSRemindCode1", "CMSRemindCode2", "CMSRemindCode3", "CMSRemindCode4")
FECHAS = ("CMSDoNotMilkStartTime", "CMSDoNotMilkEndTime", "CMSDumpMilkStartTime", "CMSDumpMilkEndTime", "CMSTreatCowStartTime", "CMSTreatCowEndTime")
NUEVOS = SI_NO + FECHAS + ("CMSDoNotMilkMinInterval",)


def sql_de(*campos, **extra):
    c = im.compilar(dict({"columnas": [{"campo": x} for x in ("Number",) + campos]}, **extra), herd=1, hoy="2026-11-20")
    for sql in (c["sql"], c["sql_resumen"]):
        if sql:
            db.validate_sql(sql)
    return c["sql"] or c["sql_resumen"]


class TestElCatalogo(unittest.TestCase):
    def test_estan_en_ordeno_y_sin_dar_por_comparados(self):
        for id_ in NUEVOS:
            c = cat.CATALOGO[id_]
            self.assertEqual((c.categoria, c.verificado), ("Ordeño", False), id_)
            self.assertIn("DelPro", c.nota, id_)

    def test_tipos(self):
        for id_ in SI_NO:
            self.assertEqual((cat.CATALOGO[id_].tipo, cat.CATALOGO[id_].valores, cat.CATALOGO[id_].agrupable), ("txt", cat.SI_NO, True), id_)
        for id_ in FECHAS:
            self.assertEqual(cat.CATALOGO[id_].tipo, "fecha", id_)
        self.assertEqual(cat.CATALOGO["CMSDoNotMilkMinInterval"].tipo, "num")

    def test_las_etiquetas_no_se_repiten(self):
        etiquetas = [c.etiqueta.lower() for c in cat.CATALOGO.values()]
        for id_ in NUEVOS:
            self.assertEqual(etiquetas.count(cat.CATALOGO[id_].etiqueta.lower()), 1, id_)

    def test_todos_compilan_juntos_y_se_resumen(self):
        sql = sql_de(*NUEVOS)
        self.assertNotIn("@HOY", sql)
        sql_de(*[], condiciones=[{"campo": "CMSTreat", "op": "es", "valor": "Sí"}])
        im.compilar({"columnas": [{"campo": "CMSDumpMilk", "resumen": "sum"}, {"campo": "CMSDumpMilkEndTime", "resumen": "max"}], "detalle": False,
                     "agrupar_por": ["CMSRemindCode1"]}, herd=1, hoy="2026-11-20")

    def test_los_ajustes_de_cada_vaca_salen_de_sus_tablas(self):
        self.assertIn("LEFT JOIN AnimalTreat nm", sql_de("CMSDumpMilk"))
        sql = sql_de("CMSRemindCode2")
        self.assertIn("FROM AbstractAnimalConfig a INNER JOIN CMSAnimalMilkConfig", sql)
        self.assertNotIn("FarmSetting", sql)                        # los códigos no miran la hora de cambio de día

    def test_los_si_no_de_ahora_usan_el_reloj_y_las_fechas_el_comienzo_del_dia_de_ordeno(self):
        for id_ in ("CMSDumpMilk", "CMSTreat"):
            self.assertIn("GETDATE()", sql_de(id_), id_)
        for id_ in FECHAS + ("CMSDoNotMilkMinInterval",):
            sql = sql_de(id_)
            self.assertIn("DATEADD(hour, ISNULL(dsh.hora, 0), CAST(CONVERT(date, '2026-11-20', 23) AS datetime))", sql, id_)
            self.assertIn("FROM FarmSetting WHERE DayshiftHour IS NOT NULL GROUP BY Farm", sql, id_)


class TestLosInformesDeDelPro(unittest.TestCase):
    def test_las_columnas_y_el_filtro_de_desechar_leche_se_traen(self):
        cols = [columna(10, 1, 1, "Number"), columna(11, 1, 2, "CMSDumpMilk"), columna(12, 1, 3, "CMSDumpMilkStartTime"), columna(13, 1, 4, "CMSDumpMilkEndTime")]
        r = tr([informe(1, ServerFilter=7)], cols, [filtro(7, "Leche a desechar", "[<AnimalExtended>CMSMilkConfig.CMSDumpMilk] = True And [<AnimalExtended>CurrentLactationNumber] > 0")])
        self.assertEqual((r["estado"], r["faltan"]), ("completo", []))
        self.assertEqual(r["definicion"]["condiciones"], [{"campo": "CMSDumpMilk", "op": "es", "valor": "Sí"}, {"campo": "CurrentLactationNumber", "op": ">", "valor": 0}])

    def test_un_informe_con_49_columnas_se_trae_entero(self):
        campos = [c for c in cat.CATALOGO if not cat.CATALOGO[c].parametros][:49]
        r = tr([informe(1)], [columna(100 + i, 1, i + 1, c) for i, c in enumerate(campos)])
        self.assertEqual((len(r["definicion"]["columnas"]), [d for d in r["diferencias"] if d["gravedad"] != "info"]), (49, []))

    def test_el_tope_de_columnas(self):
        self.assertEqual(im.COLUMNAS_MAX, 60)
        campos = list(cat.CATALOGO)[:61]
        im.compilar({"columnas": [{"campo": c} for c in campos[:60]]}, herd=1)
        with self.assertRaises(im.InformeError):
            im.compilar({"columnas": [{"campo": c} for c in campos]}, herd=1)
