# -*- coding: utf-8 -*-
"""Sala convencional: el recorte por la hora de la leche que hace rápidas a las consultas por visita («Rutina»,
«Rendimiento Sala» y «Devolución semanal») no deja ningún ordeño afuera.

Las consultas se corren de verdad contra una base SQLite en memoria (la de `test_fin_de_relleno`)."""
import datetime
import unittest

from salas import convencional
from tests.test_fin_de_relleno import DIA, base_con, correr

MEDIANOCHE = datetime.datetime.fromisoformat(f"{DIA} 00:00:00")
SEIS_DIAS_ANTES = (MEDIANOCHE - datetime.timedelta(days=6)).date().isoformat()

# nombre: (consulta, hora en que empieza su ventana y hora en que termina, contadas desde las 00:00 de `DIA`)
CONSULTAS = {
    "rutina": (convencional.sql_rutina(DIA), -6, 30),
    "rendimiento": (convencional.sql_rendimiento(SEIS_DIAS_ANTES, DIA), -6 * 24 - 6, 30),
    "devolucion": (convencional.sql_devolucion(SEIS_DIAS_ANTES, DIA), -6 * 24 - 12, 42),
}


def horas(n: float) -> datetime.datetime:
    return MEDIANOCHE + datetime.timedelta(hours=n)


def ordeno(leche: datetime.datetime, identificada: datetime.datetime) -> tuple:
    return leche, leche + datetime.timedelta(minutes=5), leche + datetime.timedelta(minutes=6), identificada


def traidos(base, consulta: str) -> list:
    """Los ordeños que trae la consulta, en el orden en que vienen. Cada uno por su lugar en la lista: 1, el primero."""
    columnas, filas = correr(base, consulta)
    return [f[columnas.index("puesto")] for f in filas]


class TestQueOrdenosEntran(unittest.TestCase):
    def test_la_ventana_la_sigue_marcando_la_identificacion(self):
        cinco = datetime.timedelta(minutes=5)
        for nombre, (consulta, inicio, fin) in CONSULTAS.items():
            with self.subTest(nombre):
                momentos = [horas(inicio - 0.5), horas(inicio), horas(12), horas(fin - 0.1), horas(fin)]
                self.assertEqual(traidos(base_con([ordeno(m + cinco, m) for m in momentos]), consulta), [2, 3, 4])

    def test_aunque_la_leche_quede_lejos_de_la_identificacion(self):
        # En las dos puntas de la ventana, con la leche hasta 66 horas antes o después de la identificación.
        for nombre, (consulta, inicio, fin) in CONSULTAS.items():
            with self.subTest(nombre):
                casos = [ordeno(horas(id_ + d), horas(id_)) for id_ in (inicio, fin - 0.1) for d in (-66, 66)]
                self.assertEqual(sorted(traidos(base_con(casos), consulta)), [1, 2, 3, 4])

    def test_sin_identificacion_manda_la_hora_de_la_leche(self):
        for nombre, (consulta, inicio, fin) in CONSULTAS.items():
            with self.subTest(nombre):
                base = base_con([ordeno(h, h) for h in map(horas, (inicio - 0.1, inicio, fin - 0.1, fin))])
                base.execute("UPDATE SessionMilkYieldEx SET IdTimestamp = NULL")
                self.assertEqual(traidos(base, consulta), [2, 3])


class TestOrden(unittest.TestCase):
    def test_en_el_mismo_segundo_sale_primero_el_registro_mas_viejo(self):
        base = base_con([ordeno(horas(5.1), horas(5)), ordeno(horas(5.2), horas(5))])
        # El número de registro al revés de como están guardadas las filas: sin el desempate saldría primero la 1.
        for tabla in ("SessionMilkYield", "SessionMilkYieldEx"):
            base.execute(f"UPDATE {tabla} SET OID = 100 - OID")
        for nombre, (consulta, _, _) in CONSULTAS.items():
            with self.subTest(nombre):
                self.assertEqual(traidos(base, consulta), [2, 1])


if __name__ == "__main__":
    unittest.main()
