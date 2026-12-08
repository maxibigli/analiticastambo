# -*- coding: utf-8 -*-
"""Sala convencional: el recorte por la hora de la leche que hace rápida a `sql_rutina` no deja ningún ordeño afuera.

La consulta se corre de verdad contra una base SQLite en memoria (la de `test_fin_de_relleno`)."""
import datetime
import unittest

from salas import convencional
from tests.test_fin_de_relleno import DIA, base_con, correr

MEDIANOCHE = datetime.datetime.fromisoformat(f"{DIA} 00:00:00")


def horas(n: float) -> datetime.datetime:
    return MEDIANOCHE + datetime.timedelta(hours=n)


def ordeno(leche: datetime.datetime, identificada: datetime.datetime) -> tuple:
    return leche, leche + datetime.timedelta(minutes=5), leche + datetime.timedelta(minutes=6), identificada


def traidos(base, columna: str = "puesto") -> list:
    """Lo que trae «Rutina» de `DIA`, en el orden en que viene. El puesto es el lugar en la lista: 1, el primero."""
    columnas, filas = correr(base, convencional.sql_rutina(DIA))
    return [f[columnas.index(columna)] for f in filas]


def puestos(ordenos: list) -> list:
    return traidos(base_con(ordenos))


class TestQueOrdenosEntran(unittest.TestCase):
    def test_la_ventana_la_sigue_marcando_la_identificacion(self):
        # De 18:00 del día anterior a 06:00 del siguiente, cada una identificada 5 minutos antes de la leche.
        cinco = datetime.timedelta(minutes=5)
        momentos = [horas(-6.5), horas(-6), horas(12), horas(29.9), horas(30)]
        self.assertEqual(puestos([ordeno(m + cinco, m) for m in momentos]), [2, 3, 4])

    def test_aunque_la_leche_quede_lejos_de_la_identificacion(self):
        # En las dos puntas de la ventana, con la leche hasta 66 horas antes o después de la identificación.
        casos = [ordeno(horas(-6 - 66), horas(-6)), ordeno(horas(-6 + 66), horas(-6)),
                 ordeno(horas(29.9 - 66), horas(29.9)), ordeno(horas(29.9 + 66), horas(29.9))]
        self.assertEqual(sorted(puestos(casos)), [1, 2, 3, 4])

    def test_sin_identificacion_manda_la_hora_de_la_leche(self):
        base = base_con([ordeno(h, h) for h in (horas(-6.1), horas(-6), horas(29.9), horas(30))])
        base.execute("UPDATE SessionMilkYieldEx SET IdTimestamp = NULL")
        self.assertEqual((traidos(base), traidos(base, "sin_id")), ([2, 3], [1, 1]))


class TestOrden(unittest.TestCase):
    def test_en_el_mismo_segundo_sale_primero_el_registro_mas_viejo(self):
        base = base_con([ordeno(horas(5.1), horas(5)), ordeno(horas(5.2), horas(5))])
        # El número de registro al revés de como están guardadas las filas: sin el desempate saldría primero la 1.
        for tabla in ("SessionMilkYield", "SessionMilkYieldEx"):
            base.execute(f"UPDATE {tabla} SET OID = 100 - OID")
        self.assertEqual(traidos(base), [2, 1])


if __name__ == "__main__":
    unittest.main()
