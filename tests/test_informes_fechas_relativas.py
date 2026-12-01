"""Fechas relativas en las condiciones (30/11/2026, pedido «hacé las fechas relativas»): «dia+N» es el día de «Calcular al» más N días y «semana+N», el lunes de su semana más N semanas. Se calculan en
cada corrida, así un informe guardado o programado no envejece. Los textos muestran la fecha concreta con el día de la semana, nunca «hoy», «ayer» ni «mañana».

De DelPro se traducen `IsOutlookIntervalToday`, `…Tomorrow` y `…LastWeek` (la semana anterior de lunes a domingo, como la calcula DevExpress en una PC con la configuración regional de Argentina) y
`DDMToday()` como valor de una comparación.

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_informes_fechas_relativas -v
"""
import datetime
import re
import unittest

import db
import informes_catalogo as cat
import informes_delpro as dl
import informes_motor as im
from tests.test_informes_delpro import columna, datos, informe

LUNES = datetime.date(2026, 11, 30)
PARTO = "LastCalvingDate"


def sql(valor, op="=", hoy="2026-11-30"):
    return im.compilar({"columnas": [{"campo": "Number"}], "condiciones": [{"campo": PARTO, "op": op, "valor": valor}]}, herd=1, hoy=hoy)["sql"]


def cond(texto, en_memoria=False):
    return dl.condiciones_de(texto, dl.resolver_por_nombre(cat.CATALOGO), cat.CATALOGO, im.CONDICIONES_MAX, en_memoria=en_memoria)


def c(op, valor, campo=PARTO):
    return {"campo": campo, "op": op, "valor": valor}


class TestElMotor(unittest.TestCase):
    def test_un_dia_antes_o_despues(self):
        for valor, dias in (("dia+0", 0), ("dia+1", 1), ("dia-7", -7)):
            self.assertIn(f" = DATEADD(day, {dias}, CONVERT(date, '2026-11-30', 23))", sql(valor), valor)

    def test_el_lunes_de_una_semana(self):
        base = "CONVERT(date, '2026-11-30', 23)"
        self.assertIn(f" >= DATEADD(day, -7 - DATEDIFF(day, '19000101', {base}) % 7, {base})", sql("semana-1", ">="))
        self.assertIn(f" < DATEADD(day, 0 - DATEDIFF(day, '19000101', {base}) % 7, {base})", sql("semana+0", "<"))

    def test_sin_calcular_al_vale_el_dia_de_la_pc(self):
        self.assertIn("DATEADD(day, 1, CAST(GETDATE() AS date))", sql("dia+1", hoy=None))

    def test_pasa_la_validacion_y_vale_en_un_grupo_y_en_la_poblacion_del_grafico(self):
        defn = {"columnas": [{"campo": "Number"}], "condiciones": [{"o": [[c("=", "dia+1")], [c(">=", "semana-1"), c("<", "semana+0")]]}]}
        db.validate_sql(im.compilar(defn, herd=1, hoy="2026-11-30")["sql"])
        db.validate_sql(im.poblacion_sql(defn, herd=1, hoy="2026-11-30"))
        db.validate_sql(im.compilar(defn, herd=1)["sql"])

    def test_lo_que_no_es_una_fecha_relativa_se_rechaza(self):
        for malo in ("dia", "dia+", "dia+1000", "semana+x", "mes-1", "dia+1; DROP", "DIA+1", " dia+1", "@HOY"):
            with self.assertRaises(im.InformeError, msg=malo):
                sql(malo)

    def test_solo_en_campos_de_fecha(self):
        with self.assertRaises(im.InformeError):
            im.compilar({"columnas": [{"campo": "Number"}], "condiciones": [{"campo": "CurrentDIM", "op": "=", "valor": "dia+1"}]}, herd=1)
        texto = im.compilar({"columnas": [{"campo": "Number"}], "condiciones": [{"campo": "Number", "op": "es", "valor": "dia+1"}]}, herd=1)["sql"]
        self.assertIn("= N'dia+1'", texto)                                     # en un texto es un texto cualquiera, no una fecha

    def test_la_fecha_que_resulta(self):
        for valor, esperada in (("dia+0", "2026-11-30"), ("dia+2", "2026-12-02"), ("dia-30", "2026-10-31"), ("semana+0", "2026-11-30"), ("semana-1", "2026-11-23"), ("semana+1", "2026-12-07")):
            self.assertEqual(im.fecha_relativa(valor, LUNES).isoformat(), esperada, valor)
        domingo = datetime.date(2026, 12, 6)                                # el domingo es el último día de su semana
        self.assertEqual((im.fecha_relativa("semana+0", domingo), im.fecha_relativa("semana-1", domingo)), (LUNES, datetime.date(2026, 11, 23)))


class TestComoSeDice(unittest.TestCase):
    def texto(self, valor, op="=", hoy="2026-11-30"):
        return im.describir_condiciones({"condiciones": [c(op, valor)]}, con_dia=True, hoy=hoy)[0]

    def test_con_la_fecha_concreta_y_su_relacion_con_calcular_al(self):
        etiqueta = cat.CATALOGO[PARTO].etiqueta
        self.assertEqual(self.texto("dia+0"), f"{etiqueta} = lun 30/11/2026 (el día de «Calcular al»)")
        self.assertEqual(self.texto("dia+1"), f"{etiqueta} = mar 01/12/2026 (1 día después de «Calcular al»)")
        self.assertEqual(self.texto("dia-3", ">="), f"{etiqueta} ≥ vie 27/11/2026 (3 días antes de «Calcular al»)")
        self.assertEqual(self.texto("semana-1", ">="), f"{etiqueta} ≥ lun 23/11/2026 (el lunes de la semana de «Calcular al», 1 semana antes)")
        self.assertEqual(self.texto("semana+0", "<"), f"{etiqueta} < lun 30/11/2026 (el lunes de la semana de «Calcular al»)")

    def test_sin_calcular_al_se_usa_el_dia_de_la_pc(self):
        dia = datetime.date.today().strftime("%d/%m/%Y")
        self.assertIn(dia, self.texto("dia+0", hoy=None))

    def test_nunca_palabras_relativas(self):
        for valor in ("dia+0", "dia+1", "dia-1", "dia-2", "semana-1", "semana+0", "semana+2"):
            self.assertNotRegex(self.texto(valor).lower(), r"\b(hoy|ayer|mañana|ese día|día anterior|semana pasada)\b", valor)


class TestLosFiltrosDeDelPro(unittest.TestCase):
    def test_hoy_manana_y_la_semana_anterior(self):
        self.assertEqual(cond("IsOutlookIntervalToday([LastCalvingDate])"), ([c("=", "dia+0")], []))
        self.assertEqual(cond("IsOutlookIntervalTomorrow([LastCalvingDate])"), ([c("=", "dia+1")], []))
        self.assertEqual(cond("IsOutlookIntervalLastWeek([LastCalvingDate])"), ([c(">=", "semana-1"), c("<", "semana+0")], []))

    def test_dentro_de_un_o(self):
        cs, pend = cond("[IsPregnant] = True And (IsOutlookIntervalTomorrow([LastCalvingDate]) Or IsOutlookIntervalLastWeek([LastCalvingDate]))", en_memoria=True)
        self.assertEqual(pend, [])
        self.assertEqual(cs, [c("es", "Sí", "IsPregnant"), {"o": [[c("=", "dia+1")], [c(">=", "semana-1"), c("<", "semana+0")]]}])

    def test_comparar_con_el_dia_de_delpro(self):
        self.assertEqual(cond("LastCutDateTimeSortingConfirmed >= DDMToday()"), ([c(">=", "dia+0", "LastCutDateTimeSortingConfirmed")], []))
        self.assertEqual(cond("DDMToday() <= [LastCalvingDate]"), ([c(">=", "dia+0")], []))

    def test_un_menor_que_en_el_filtro_de_la_lista_tambien_deja_pasar_a_los_sin_dato(self):
        cs, pend = cond("[LastCalvingDate] < DDMToday()", en_memoria=True)
        self.assertEqual((cs, pend), ([{"o": [[{"campo": PARTO, "op": "sin_dato"}], [c("<", "dia+0")]]}], []))

    def test_lo_demas_sigue_sin_traerse(self):
        for texto in ("IsOutlookIntervalLastMonth([LastCalvingDate])", "IsOutlookIntervalToday([CurrentDIM])", "[CurrentDIM] > DDMToday()",
                      "[LastCalvingDate] >= AddDays(DDMToday(), -7)", "[LastCalvingDate] > LocalDateTimeToday()", "Not IsOutlookIntervalToday([LastCalvingDate])"):
            cs, pend = cond(texto)
            self.assertEqual((cs, len(pend)), ([], 1), texto)

    def test_un_informe_de_delpro_con_fecha_relativa_queda_completo(self):
        cols = [columna(10, 1, 1, "Number"), columna(11, 1, 2, PARTO)]
        r = dl.traducir_informe(datos([informe(1, CustomFilter="IsOutlookIntervalToday([C11])")], cols), 1)
        self.assertEqual((r["estado"], r["definicion"]["condiciones"]), ("completo", [c("=", "dia+0")]))
        self.assertIsNone(re.search(r"\b(hoy|ayer|mañana)\b", " ".join(d["texto"] for d in r["diferencias"]).lower()))
