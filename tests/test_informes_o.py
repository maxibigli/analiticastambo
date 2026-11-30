"""Condiciones con «o» (30/11/2026, pedido del usuario: «seguí con las condiciones con «o»»).

Una condición de la definición puede ser, además de una comparación, un GRUPO `{"o": [alternativa, ...]}`: se cumple si se cumple alguna de las alternativas, y cada alternativa es una lista de
comparaciones que se cumplen todas. Las condiciones de la lista siguen uniéndose con «y». Es la forma de casi todos los «o» de los filtros de DelPro (el importador pasa cualquier árbol a esta forma).

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_informes_o -v
"""
import datetime
import unittest

import db
import informes_catalogo as cat
import informes_delpro as dl
import informes_guardados as ig
import informes_lenguaje as il
import informes_motor as im
import informes_serie as isr
from tests.test_informes_delpro import columna, datos, filtro, informe

PRENADA = {"campo": "IsPregnant", "op": "es", "valor": "Sí"}
FRESCA = {"campo": "CurrentDIM", "op": "<=", "valor": 30}
VIEJA = {"campo": "CurrentLactationNumber", "op": ">=", "valor": 3}


def o(*alternativas):
    return {"o": [list(a) for a in alternativas]}


def defn(*condiciones, **extra):
    return dict({"columnas": [{"campo": "Number"}], "condiciones": list(condiciones)}, **extra)


def where(definicion):
    sql = im.compilar(definicion, herd=1, hoy="2026-11-20")["sql"]
    db.validate_sql(sql)
    return sql.split("WHERE ", 1)[1].split("\nORDER BY")[0]


def cond(texto, en_memoria=False, previas=(), maximo=im.CONDICIONES_MAX, resolver=None):
    r = dl.resolver_por_nombre(cat.CATALOGO) if resolver is None else resolver
    return dl.condiciones_de(texto, r, cat.CATALOGO, maximo, previas=previas, en_memoria=en_memoria)


class TestElMotor(unittest.TestCase):
    def test_un_grupo_es_una_alternativa_u_otra(self):
        w = where(defn(o([FRESCA], [PRENADA, VIEJA])))
        self.assertIn("((CASE WHEN r.IsDryingOff = 1", w)
        self.assertIn(" <= 30) OR (", w)
        # la segunda alternativa: las dos comparaciones unidas con AND, entre paréntesis
        self.assertRegex(w, r"OR \(CASE WHEN r\.IsPregnant = 1 THEN 'Sí' ELSE 'No' END = N'Sí' AND r\.LactationNumber >= 3\)\)")

    def test_el_grupo_se_une_con_y_a_las_demas_condiciones_y_al_rebano(self):
        w = where(defn(VIEJA, o([FRESCA], [PRENADA])))
        self.assertEqual(w.count("\n  AND "), 4)                      # GCRecord, Number > 0, la comparación, el grupo y el rebaño: cinco cláusulas

    def test_los_bloques_de_todas_las_alternativas_se_unen(self):
        sql = im.compilar(defn(o([{"campo": "SevenDayAverage", "op": ">", "valor": 30}], [{"campo": "LatestSCC", "op": ">", "valor": 200}])), herd=1, hoy="2026-11-20")["sql"]
        self.assertIn(") p7 ON", sql)
        self.assertIn(") sc", sql)

    def test_vale_en_una_alternativa_cualquier_operador(self):
        w = where(defn(o([{"campo": "AnimalGroupNumber", "op": "en", "valor": [1, 2]}], [{"campo": "AnimalGroupName", "op": "contiene", "valor": "Baja"}],
                         [{"campo": "LastCalvingDate", "op": ">=", "valor": "2026-10-01"}])))
        self.assertIn("IN (1, 2)", w)
        self.assertIn("LIKE N'%Baja%'", w)
        self.assertIn("CAST(pa.DateAndTime AS date) >= CONVERT(date, '2026-10-01', 23)", w)

    def test_los_resumenes_el_grafico_y_los_envios_miran_los_mismos_animales(self):
        d = defn(o([FRESCA], [PRENADA]), columnas=[{"campo": "CurrentDIM", "resumen": "avg"}], detalle=False)
        c = im.compilar(d, herd=1, hoy="2026-11-20")
        pob = im.poblacion_sql(d, herd=1, hoy="2026-11-20")
        for sql in (c["sql_resumen"], pob):
            self.assertIn(" OR (", sql)
        s = isr.compilar_serie(d, {"periodo": "30", "solo_informe": True}, hoy="2026-11-20", herd=1)
        self.assertTrue(s["restringida"])
        self.assertIn(" OR (", s["sql"])

    def test_lo_que_no_es_un_grupo_valido_no_corre(self):
        malos = [{"o": []}, {"o": [[]]}, {"o": "x"}, {"o": [FRESCA]}, {"o": [[FRESCA]], "campo": "Number"}, {"o": [[o([FRESCA])]]}, {"o": [[{"campo": "NoExiste", "op": "=", "valor": 1}]]},
                 {"o": [["x"]]}, {"o": [[FRESCA]] * (im.ALTERNATIVAS_MAX + 1)}]
        for m in malos:
            with self.assertRaises(im.InformeError, msg=repr(m)):
                im.compilar(defn(m), herd=1)

    def test_las_comparaciones_en_total_tienen_tope(self):
        muchas = [dict(VIEJA, valor=i) for i in range(im.HOJAS_MAX)]
        im.compilar(defn(o(muchas)), herd=1)
        with self.assertRaises(im.InformeError):
            im.compilar(defn(o(muchas), VIEJA), herd=1)

    def test_un_grupo_cuenta_como_una_condicion_en_el_tope_de_la_lista(self):
        grupos = [o([FRESCA], [PRENADA])] * im.CONDICIONES_MAX
        im.compilar(defn(*grupos), herd=1)
        with self.assertRaises(im.InformeError):
            im.compilar(defn(*grupos, VIEJA), herd=1)

    def test_las_hojas_de_una_definicion(self):
        hojas = im.hojas_de_condiciones(defn(VIEJA, o([FRESCA, PRENADA], [VIEJA])))
        self.assertEqual([h["campo"] for h in hojas], ["CurrentLactationNumber", "CurrentDIM", "IsPregnant", "CurrentLactationNumber"])
        self.assertEqual(im.hojas_de_condiciones({"condiciones": [{"o": "x"}, None, 3]}), [])
        self.assertEqual(im.hojas_de_condiciones({}), [])

    def test_en_palabras(self):
        lineas = im.describir_condiciones(defn(o([FRESCA], [PRENADA, VIEJA])))
        self.assertEqual(lineas, ["Alguna de estas: Días en ordeño ≤ 30 — o — Preñada es «Sí» y Nº Lactación ≥ 3"])
        self.assertEqual(len(im.describir_condiciones(defn(VIEJA, o([FRESCA], [PRENADA])))), 2)

    def test_se_guarda_y_vuelve_igual(self):
        d = defn(o([FRESCA], [PRENADA, VIEJA]))
        self.assertEqual(ig.validar_definicion(d)["condiciones"], d["condiciones"])


class TestElImportador(unittest.TestCase):
    def test_un_o_simple(self):
        cs, pend = cond("[CurrentDIM] > 5 Or [CurrentLactationNumber] = 2")
        self.assertEqual(pend, [])
        self.assertEqual(cs, [o([{"campo": "CurrentDIM", "op": ">", "valor": 5}], [{"campo": "CurrentLactationNumber", "op": "=", "valor": 2}])])

    def test_o_de_y_con_las_demas_condiciones(self):
        cs, pend = cond("[CurrentLactationNumber] >= 2 And ([CurrentDIM] > 5 And [IsPregnant] = True Or [CurrentDIM] < 2)")
        self.assertEqual(pend, [])
        self.assertEqual(cs[0], {"campo": "CurrentLactationNumber", "op": ">=", "valor": 2})
        self.assertEqual([len(a) for a in cs[1]["o"]], [2, 1])

    def test_un_entre_adentro_de_una_alternativa_son_dos_comparaciones(self):
        cs, pend = cond("[CurrentDIM] Between(10, 20) Or [IsPregnant] = True")
        self.assertEqual(pend, [])
        self.assertEqual([(h["op"], h["valor"]) for h in cs[0]["o"][0]], [(">=", 10), ("<=", 20)])

    def test_un_o_metido_adentro_de_un_y_dentro_de_un_o_se_reparte(self):
        cs, pend = cond("(([CurrentDIM] > 5 Or [CurrentDIM] < 2) And [IsPregnant] = True) Or [CurrentLactationNumber] = 1")
        self.assertEqual(pend, [])
        self.assertEqual([[h["campo"] for h in a] for a in cs[0]["o"]], [["CurrentDIM", "IsPregnant"], ["CurrentDIM", "IsPregnant"], ["CurrentLactationNumber"]])

    def test_una_alternativa_que_no_se_puede_traer_deja_afuera_el_grupo_entero(self):
        cs, pend = cond("[CurrentLactationNumber] = 2 And ([CurrentDIM] > 5 Or [IsFirstHeat] = True)")
        self.assertEqual(cs, [{"campo": "CurrentLactationNumber", "op": "=", "valor": 2}])      # traer media «o» mostraría MENOS animales que DelPro
        self.assertEqual(len(pend), 1)
        self.assertIn("alternativa", pend[0]["motivo"])
        self.assertEqual(pend[0]["campos"], ["IsFirstHeat"])
        self.assertIn(" o ", pend[0]["texto"])

    def test_lo_que_se_cumple_siempre_deja_el_grupo_sin_efecto(self):
        cs, pend = cond("([Number] >= 1 Or [CurrentDIM] > 5) And [IsPregnant] = True")
        self.assertEqual((cs, pend), ([PRENADA], []))

    def test_una_sola_alternativa_distinta_queda_como_condiciones_sueltas(self):
        cs, pend = cond("[CurrentDIM] > 5 Or [CurrentDIM] > 5")
        self.assertEqual((cs, pend), ([{"campo": "CurrentDIM", "op": ">", "valor": 5}], []))

    def test_grupos_repetidos_una_sola_vez(self):
        cs, pend = cond("([CurrentDIM] > 5 Or [IsPregnant] = True) And ([CurrentDIM] > 5 Or [IsPregnant] = True)")
        self.assertEqual((len(cs), pend), (1, []))

    def test_en_el_filtro_de_la_lista_un_menor_que_sin_cubrir_no_se_trae(self):
        # DelPro evalúa ese filtro en memoria: un animal sin dato pasa «< 2»; en SQL no
        cs, pend = cond("[CurrentDIM] < 2 Or [IsPregnant] = True", en_memoria=True)
        self.assertEqual((cs, len(pend)), ([], 1))
        self.assertIn("sin dato", pend[0]["motivo"])

    def test_en_el_filtro_de_la_lista_lo_cubre_otra_condicion_del_mismo_campo(self):
        for texto in ("[CurrentDIM] >= 0 And ([CurrentDIM] < 2 Or [IsPregnant] = True)",        # cubierta por una condición de afuera
                      "([CurrentDIM] < 20 And [CurrentDIM] > 10) Or [IsPregnant] = True"):       # o por otra de la misma alternativa
            cs, pend = cond(texto, en_memoria=True)
            self.assertEqual(pend, [], texto)
            self.assertTrue(any("o" in c for c in cs), texto)

    def test_un_grupo_que_pide_dato_en_todas_las_alternativas_cubre_a_los_de_afuera(self):
        cs, pend = cond("([CurrentDIM] > 50 Or [CurrentDIM] > 10 And [IsPregnant] = True) And [CurrentDIM] < 100", en_memoria=True)
        self.assertEqual(pend, [])

    def test_con_dato_dentro_de_una_alternativa(self):
        cs, pend = cond("([LastCalvingDate] Is Not Null And [LastCalvingDate] >= #2026-01-01#) Or [IsPregnant] = True")
        self.assertEqual(pend, [])
        self.assertEqual(len(cs[0]["o"][0]), 1)                           # «con dato» sobra junto a una comparación del mismo campo
        cs, pend = cond("[CurrentDIM] Is Not Null Or [IsPregnant] = True")        # en un campo sin comprobar; en los comprobados, tests/test_informes_filtros.py
        self.assertEqual((cs, len(pend)), ([], 1))

    def test_demasiadas_alternativas_o_comparaciones(self):
        muchas = " Or ".join(f"[CurrentDIM] = {i}" for i in range(im.ALTERNATIVAS_MAX + 1))
        cs, pend = cond(muchas)
        self.assertEqual((cs, len(pend)), ([], 1))
        self.assertIn("alternativas", pend[0]["motivo"])
        explota = " And ".join(f"([CurrentDIM] > {i} Or [CurrentDIM] < {i})" for i in range(30))
        cs, pend = cond(f"({explota}) Or [IsPregnant] = True")
        self.assertEqual(cs, [])
        self.assertEqual(len(pend), 1)

    def test_las_comparaciones_en_total_tienen_tope(self):
        previas = [o([dict(VIEJA, valor=i) for i in range(im.HOJAS_MAX - 1)], [FRESCA])]
        cs, pend = cond("[CurrentDIM] > 5 Or [IsPregnant] = True", previas=previas)
        self.assertEqual((cs, len(pend)), ([], 1))

    def test_el_filtro_de_la_lista_con_columnas(self):
        cols = [columna(11, 1, 1, "Number"), columna(12, 1, 2, "CurrentDIM"), columna(13, 1, 3, "IsPregnant")]
        r = dl.traducir_informe(datos([informe(1, CustomFilter="[C12] > 100 Or [C13] = True")], cols), 1)
        self.assertEqual(r["estado"], "completo", r["diferencias"])
        self.assertEqual(r["definicion"]["condiciones"], [o([{"campo": "CurrentDIM", "op": ">", "valor": 100}], [{"campo": "IsPregnant", "op": "es", "valor": "Sí"}])])

    def test_un_informe_con_o_de_servidor_completo_y_sus_campos_sin_comparar(self):
        r = dl.traducir_informe(datos([informe(1, ServerFilter=7)], [columna(11, 1, 1, "Number")], [filtro(7, "F", "[InMilk] = True Or [IsPregnant] = True")]), 1)
        self.assertEqual(r["estado"], "completo", r["diferencias"])
        self.assertTrue(any("En ordeño" in d["texto"] for d in r["diferencias"] if d["tipo"] == "verificacion"))

    def test_el_o_entre_el_filtro_de_la_lista_y_el_de_servidor(self):
        cols = [columna(11, 1, 1, "Number"), columna(12, 1, 2, "CurrentDIM")]
        r = dl.traducir_informe(datos([informe(1, CustomFilter="[C12] > 0", ServerFilter=7)], cols, [filtro(7, "F", "[CurrentDIM] < 2 Or [IsPregnant] = True")]), 1)
        self.assertEqual(r["estado"], "completo", r["diferencias"])
        self.assertEqual(len(r["definicion"]["condiciones"]), 2)

    def test_todo_lo_que_se_trae_compila(self):
        for texto in ("[CurrentDIM] > 5 Or [CurrentLactationNumber] = 2", "[AnimalGroupName] = 'Rodeo 1' Or Contains([AnimalGroupName], 'Baja')",
                      "[CurrentReproductionStatus] <> '1' Or [InMilk] = True"):
            cs, pend = cond(texto)
            self.assertEqual(pend, [], texto)
            db.validate_sql(im.compilar(defn(*cs), herd=1)["sql"])


class TestLaIAYLosGuardadosNoSeRompen(unittest.TestCase):
    def test_los_chequeos_contra_la_frase_leen_las_hojas(self):
        d = defn(o([{"campo": "CurrentDIM", "op": ">", "valor": 100}], [PRENADA]))
        self.assertEqual(sorted(il._campos_usados(d)), ["CurrentDIM", "IsPregnant", "Number"])
        avisos, _ = il._advertencias(d, "vacas con más de 100 días o preñadas", cat.CATALOGO, datetime.date(2026, 11, 20))
        self.assertFalse(any("falló" in a for a in avisos))
        self.assertIn(100.0, il._numeros_del_informe(d, cat.CATALOGO))


if __name__ == "__main__":
    unittest.main()
