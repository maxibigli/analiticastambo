"""Tasa de preñez de VACAS: sale del historial de DelPro, con las reglas que dan lo mismo que su informe (28/12/2026).

Corre el SQL REAL de `tasa_prenez.sql_embudo` contra una base SQLite en memoria. Un período de 22 días (01/06 al 22/06/2026) y espera voluntaria de 55 días.

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_tasa_prenez_vacas -v
"""
import datetime
import re
import unittest
from unittest import mock

import db
import rebano
import tasa_prenez
from tests import test_tasa_prenez_novillas as base

VENTANA = [{"n": 1, "desde": "2026-06-01", "hasta": "2026-06-22"}]
PEV = 55
VIEJO = "2026-01-10"


def _fecha(x):
    return datetime.date.fromisoformat(str(x)[:10])


def _sumar(_parte, dias, fecha):
    return None if dias is None or fecha is None else (_fecha(fecha) + datetime.timedelta(days=dias)).isoformat()


def _restar(_parte, desde, hasta):
    return None if desde is None or hasta is None else (_fecha(hasta) - _fecha(desde)).days


def a_sqlite(sql: str) -> str:
    """Los ciclos salen de la tabla `ventanas`; `DATEADD` y `DATEDIFF` son funciones de Python."""
    sql = re.sub(r"WITH ventanas\(n, desde, hasta\) AS \(.*?\), lactancias AS", "WITH lactancias AS", sql, flags=re.S)
    sql = re.sub(r"OPTION\s*\([^)]*\)\s*$", "", sql.strip())
    sql = re.sub(r"\(SELECT TOP 1 (.+?) (ORDER BY [^)]+)\)", r"(SELECT \1 \2 LIMIT 1)", sql, flags=re.S)
    sql = re.sub(r"CAST\(([\w.]+) AS date\)", r"date(\1)", sql)
    return re.sub(r"(DATEADD|DATEDIFF)\(day,", r"\1('day',", sql)


class TestVacas(unittest.TestCase):
    def setUp(self):
        self.con = base.base_de_prueba()
        self.addCleanup(self.con.close)
        self.con.create_function("DATEADD", 3, _sumar)
        self.con.create_function("DATEDIFF", 3, _restar)
        for t in ("BasicAnimal", "AnimalDaily", "AnimalReproductionInfo", "AbstractAnimalEvent", "EventCalving", "EventHeat", "EventInsemination",
                  "EventPregCheck", "EventAbortion", "HistoryAnimal", "HistoryAnimalLactationInfo", "ventanas"):
            self.con.execute(f"DELETE FROM {t}")
        self.con.execute("INSERT INTO ventanas VALUES (1, '2026-06-01', '2026-06-22')")

    def vaca(self, animal, inicio=VIEJO, servicios=("2026-05-20",), salida=None, descarte=None, grupo=10, borrada=False):
        """El historial tiene su propio OID (1000 + animal). `servicios`: fecha, o (fecha, día de chequeo, fecha de aborto)."""
        if not borrada:
            self.con.execute("INSERT INTO BasicAnimal VALUES (?, ?, ?, '2021-01-01', ?, NULL)", (animal, animal, grupo, salida))
        self.con.execute("INSERT INTO HistoryAnimal VALUES (?, ?, ?, ?)", (1000 + animal, animal, salida, descarte))
        self.lactancia(animal, 2, inicio, servicios)

    def lactancia(self, animal, numero, inicio, servicios=(), fin=None):
        lac = self.con.execute("INSERT INTO HistoryAnimalLactationInfo (Animal, LactationNumber, StartDate, EndDay) VALUES (?, ?, ?, ?)",
                               (1000 + animal, numero, inicio + " 06:00:00", fin)).lastrowid
        for s in servicios:
            fecha, chequeo, aborto = s if isinstance(s, tuple) else (s, None, None)
            self.con.execute("INSERT INTO HistoryAnimalReproductionInfo (AnimalLactationInfo, InsemDay, PregCheckDay, AbortDay) VALUES (?, ?, ?, ?)",
                             (lac, _restar("", inicio, fecha), chequeo, _restar("", inicio, aborto)))

    def embudo(self, herd=base.TAMBO, borrados=True):
        sql = tasa_prenez.sql_embudo(VENTANA, tasa_prenez.TIPO_VACA, PEV, 447, [herd], borrados)
        db.validate_sql(sql)
        cur = self.con.execute(a_sqlite(sql))
        fila = dict(zip([d[0] for d in cur.description], cur.fetchone()))
        return tuple(fila[k] for k in ("aptas", "inseminadas", "prenadas", "abortos", "sin_servicio"))

    def aptas(self):
        sql = a_sqlite(tasa_prenez.sql_embudo(VENTANA, tasa_prenez.TIPO_VACA, PEV, 447, [base.TAMBO]))
        return {a for a, in self.con.execute(sql[:sql.index(", candidatas AS")] + " SELECT animal FROM vacas WHERE servida = 1")}

    def test_la_espera_voluntaria_se_cumple_antes_de_la_mitad_del_periodo(self):
        self.vaca(1, "2026-04-17")     # cumple los 55 días el 11/06: 12 días disponible de 22
        self.vaca(2, "2026-04-18")     # 11 días
        self.assertEqual(self.aptas(), {1})

    def test_la_que_nunca_se_insemino_va_aparte(self):
        self.vaca(1)
        self.vaca(2, servicios=())
        self.vaca(3, servicios=("2026-07-15",))        # servida después del período: DelPro la cuenta
        self.vaca(4, servicios=())
        self.lactancia(4, 1, "2025-01-10", ("2025-04-01",), 300)     # servida solo en la lactancia anterior
        self.assertEqual(self.aptas(), {1, 3})
        self.assertEqual(self.embudo(), (2, 0, 0, 0, 2))

    def test_prenada_al_empezar_no_es_apta_y_la_que_aborto_antes_si(self):
        self.vaca(1, servicios=(("2026-03-15", 100, None),))
        self.vaca(2, servicios=(("2026-03-15", 100, "2026-05-20"),))
        self.vaca(3, servicios=(("2026-03-15", 100, "2026-06-10"),))   # abortó durante: al empezar estaba preñada
        self.vaca(4, servicios=(("2026-03-15", -100, None),))          # chequeo negativo
        self.assertEqual(self.aptas(), {2, 4})

    def test_rige_la_lactancia_que_tenia_al_terminar_el_periodo(self):
        self.vaca(1, "2025-06-01", (("2025-09-01", 130, None),))
        self.lactancia(1, 3, "2026-06-08", ("2026-08-10",))            # parió en el período: recién parida
        self.vaca(2)
        self.lactancia(2, 3, "2026-06-23", ())                         # la siguiente empieza después
        self.assertEqual(self.aptas(), {2})

    def test_descarte_y_baja(self):
        self.vaca(1, descarte="2026-06-21")
        self.vaca(2, descarte="2026-07-01")
        self.vaca(3, salida="2026-06-15")
        self.vaca(4, salida="2026-06-22")
        self.assertEqual(self.aptas(), {2, 4})

    def test_el_embudo_completo(self):
        self.vaca(1, servicios=(("2026-06-01", 170, "2026-09-01"), "2026-06-22"))
        self.vaca(2, servicios=(("2026-06-22", 200, None),))
        self.vaca(3, servicios=(("2026-06-23", 200, None),))           # un día después de terminar
        self.vaca(4, servicios=("2026-05-31",))
        self.assertEqual(self.embudo(), (4, 2, 2, 1, 0))

    def test_la_borrada_de_delpro_cuenta_solo_si_se_insemino_y_en_su_tambo(self):
        self.vaca(1, borrada=True)
        self.vaca(2, borrada=True, servicios=())
        self.vaca(3, grupo=20)                                          # de otro rebaño
        self.assertEqual(self.embudo(), (1, 0, 0, 0, 0))
        self.assertEqual(self.embudo(base.OTRO, False), (1, 0, 0, 0, 0))

    def test_con_celo_no_cuenta_a_la_que_no_tiene_servicios(self):
        for animal, servicios in ((1, ("2026-05-20",)), (2, ())):
            self.vaca(animal, servicios=servicios)
            self.con.execute("INSERT INTO AbstractAnimalEvent VALUES (?, ?, '2026-06-10 07:00:00', NULL)", (animal, animal))
            self.con.execute("INSERT INTO EventHeat VALUES (?)", (animal,))
        sql = tasa_prenez.sql_embudo(VENTANA, tasa_prenez.TIPO_VACA, PEV, 447, [base.TAMBO])
        self.assertEqual(self.con.execute(a_sqlite(sql)).fetchone()[:3], (1, 1, 1))

    def test_que_rebano_es_el_del_tambo(self):
        with mock.patch.object(rebano, "por_defecto", return_value=[1]):
            self.assertEqual([rebano.es_del_tambo("x", h) for h in (None, [1], 1, 6, rebano.TODOS)], [True, True, True, False, True])


if __name__ == "__main__":
    unittest.main()
