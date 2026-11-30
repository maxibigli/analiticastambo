"""Los campos de la reproducción que miran los plazos que el tambo tiene en DelPro (30/11/2026, pedido «dale con los campos esos y seguí avanzando»): parto por atender, ventana de celo, control de
retorno al celo, ración preparto, abierta, fresca y los días para el control de gestación. Las fórmulas son las de DelPro (`DDMReportItem.Expression`) y los plazos, los de `ReproductionSetting`
(DelPro los lee como `Animal.Group.Herd.Farm.…`; el código de cada uno es el del mapa de `parametros.py`).

La cuenta de cada campo se comparó aparte contra la base local (copia del 20/11/2026); acá se cuida que salgan de los ajustes correctos y que sus filtros de DelPro se traduzcan.

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_informes_repro_plazos -v
"""
import re
import unittest

import db
import informes_catalogo as cat
import informes_delpro as dl
import informes_motor as im
import parametros

SI_NO = ("CalvingDue", "IsInHeatWindow", "InseminationCheckDue", "BuildUpDue", "IsOpen", "IsFresh")
NUEVOS = SI_NO + ("DaysToPregnCheck", "ExpectedBuildUpDate", "DaysToBuildUp")


def sql_de(*campos):
    sql = im.compilar({"columnas": [{"campo": c} for c in ("Number",) + campos]}, herd=1, hoy="2026-11-20")["sql"]
    db.validate_sql(sql)
    return sql


def cond(texto):
    return dl.condiciones_de(texto, dl.resolver_por_nombre(cat.CATALOGO), cat.CATALOGO, im.CONDICIONES_MAX)


class TestElCatalogo(unittest.TestCase):
    def test_estan_en_reproduccion_y_sin_dar_por_comparados(self):
        for id_ in NUEVOS:
            c = cat.CATALOGO[id_]
            self.assertEqual((c.categoria, c.verificado), ("Reproducción", False), id_)
            self.assertIn("DelPro", c.nota, id_)

    def test_los_si_no(self):
        for id_ in SI_NO:
            c = cat.CATALOGO[id_]
            self.assertEqual((c.tipo, c.valores, c.agrupable), ("txt", cat.SI_NO, True), id_)

    def test_todos_compilan_juntos(self):
        sql_de(*NUEVOS)

    def test_los_plazos_salen_de_los_ajustes_del_tambo(self):
        # cada columna del bloque de ajustes lee el código que `parametros.py` le asigna a ese plazo
        join = cat.BLOQUES["ajustes"].join
        esperado = {"ciclo": "ciclo_celo", "pev_novillas": "novillas_primera_ia", "pev_vacas": "espera_voluntaria", "celo_antes": "aten_antes_celo", "celo_despues": "aten_despues_celo",
                    "preparto": "racion_preparto", "aviso_preparto": "aten_antes_preparto", "aviso_parto": "aten_antes_parto"}
        codigos = {clave: codigo for codigo, (clave, _) in parametros.PARAMETROS.items()}
        for columna, clave in esperado.items():
            m = re.search(r"Parameter = (\d+) THEN ValueInDays END\) AS " + columna + r"\b", join)
            self.assertIsNotNone(m, columna)
            self.assertEqual(int(m.group(1)), codigos[clave], columna)
        for columna, clave in (("celo_antes_act", "aten_antes_celo"), ("preparto_act", "racion_preparto"), ("aviso_preparto_act", "aten_antes_preparto"), ("aviso_parto_act", "aten_antes_parto")):
            m = re.search(r"Parameter = (\d+) THEN CAST\(Active AS int\) END\) AS " + columna + r"\b", join)
            self.assertEqual(int(m.group(1)), codigos[clave], columna)

    def test_cada_campo_usa_su_plazo_y_su_casilla_de_activo(self):
        usos = {"CalvingDue": ("rs.aviso_parto", "rs.aviso_parto_act = 1"), "IsInHeatWindow": ("rs.ciclo", "rs.celo_antes", "rs.celo_despues", "r.IsHeatReported = 1"),
                "InseminationCheckDue": ("rs.celo_antes_act = 1", "ein.IsAddedByBullGroupChangeEvent = 0", "r.BreedingState = 4", "b.ToBeCulled = 0"),
                "ExpectedBuildUpDate": ("rs.preparto_act = 1", "rs.preparto"), "BuildUpDue": ("rs.aviso_preparto_act = 1",), "IsOpen": ("rs.pev_vacas", "rs.pev_novillas"),
                "IsFresh": ("rs.pev_vacas",)}
        for id_, partes in usos.items():
            for parte in partes:
                self.assertIn(parte, cat.CATALOGO[id_].expr, f"{id_}: {parte}")

    def test_un_animal_sin_rodeo_no_cumple_los_que_miran_la_finca(self):
        # en DelPro `Animal.Group.Herd.Farm.…` queda vacío para un animal sin rodeo (los que salieron): la condición no se cumple
        for id_ in ("CalvingDue", "IsInHeatWindow", "InseminationCheckDue", "ExpectedBuildUpDate", "DaysToBuildUp", "BuildUpDue", "IsOpen", "IsFresh"):
            self.assertIn("b.[Group] IS NOT NULL", cat.CATALOGO[id_].expr, id_)

    def test_los_dias_desde_el_ultimo_celo_son_una_sola_cuenta(self):
        self.assertIn(cat.CATALOGO["DaysSinceLastHeat"].expr, cat.CATALOGO["InseminationCheckDue"].expr)

    def test_los_bloques_necesarios_se_unen(self):
        sql = sql_de("InseminationCheckDue")
        for alias in (" r ON r.Animal", " ix ON ix.Animal", " eh ON eh.OID = ix.Heat", " ee ON ee.OID", " ein ON ein.OID", ") rs ON 1 = 1"):
            self.assertIn(alias, sql, alias)
        self.assertIn(" ebu ON ebu.OID = ix.BuildUp", sql_de("ExpectedBuildUpDate"))


class TestLosFiltrosDeDelPro(unittest.TestCase):
    def test_las_rutas_de_la_reproduccion(self):
        for id_ in SI_NO:
            cs, pend = cond(f"ReproductionInfo.{id_} = True")
            self.assertEqual((cs, pend), ([{"campo": id_, "op": "es", "valor": "Sí"}], []), id_)

    def test_un_informe_de_parto_por_atender(self):
        cs, pend = cond("ReproductionInfo.CalvingDue = True Or ReproductionInfo.DryOffDue = True")
        self.assertEqual(pend, [])
        self.assertEqual([[h["campo"] for h in a] for a in cs[0]["o"]], [["CalvingDue"], ["DryOffDue"]])


if __name__ == "__main__":
    unittest.main()
