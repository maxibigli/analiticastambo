# -*- coding: utf-8 -*-
"""Rendimiento Sala separa las sesiones por el horario de DelPro, y avisa cuando una suma ordeños de otra tanda.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_sesiones_delpro -v
"""
import datetime
import unittest

import rutina

COLUMNAS = ["puesto", "rp", "grupo", "hora_id", "hora_creacion", "hora_coloc", "hora_fin", "kg", "retirada_forzada",
            "rotacion", "sesion_parlor", "turno", "sesion_delpro"]
DIA = "2026-12-24"


def tanda(numero, desde, cuantas, primera=1):
    """Una vaca por minuto, diez por vuelta; el horario de DelPro corta a las 6 y a las 14."""
    filas, hora = [], datetime.datetime.fromisoformat(f"{DIA}T{desde}")
    for n in range(cuantas):
        t = hora + datetime.timedelta(minutes=n)
        iso = t.isoformat()
        filas.append([n % 10 + 1, primera + n, 1, iso, iso, iso, (t + datetime.timedelta(minutes=5)).isoformat(), 10.0, False,
                      n // 10 + 1, numero, 1, 1 if t.hour < 6 else 2 if t.hour < 14 else 3])
    return filas


def analizar(filas, columnas=COLUMNAS):
    return rutina.analizar_rendimiento(columnas, filas, DIA, DIA, 3)


class SesionesPorHorario(unittest.TestCase):
    def test_la_tarde_que_arranca_antes_suma_en_la_sesion_2_y_avisa(self):
        s2, s3 = analizar(tanda(1, "07:00", 120) + tanda(2, "13:50", 100))
        self.assertEqual([(s["sesion"], s["n_ordenios"]) for s in (s2, s3)], [(2, 130), (3, 90)])
        self.assertEqual(s2["n_rotaciones"], 13)                      # la vuelta 1 de cada tanda son dos vueltas
        self.assertEqual(s2["aviso_corte"]["ordenos"], 10)
        self.assertEqual(s2["aviso_corte"]["desde"], f"{DIA}T13:50:00")
        self.assertGreater(s2["aviso_corte"]["kg_por_hora"], 2 * s2["kg_por_hora"])
        self.assertIsNone(s3["aviso_corte"])

    def test_el_tiempo_de_cada_rodeo_no_cuenta_el_hueco_entre_tandas(self):
        s2, s3 = analizar(tanda(1, "07:00", 120) + tanda(2, "13:50", 100))
        self.assertLess(s2["grupos"][0]["permanencia_min"], 130)
        self.assertEqual(s3["grupos"][0]["n_ordenios"], 100)

    def test_un_dia_comun_da_lo_mismo_con_los_dos_criterios(self):
        filas = tanda(1, "00:10", 50) + tanda(2, "07:00", 60) + tanda(3, "14:10", 70)
        con, sin = analizar(filas), analizar([f[:-1] for f in filas], COLUMNAS[:-1])
        for a, b in zip(con, sin, strict=True):
            self.assertIsNone(a.pop("aviso_corte"))
            self.assertEqual(a, b)

    def test_si_falta_un_horario_se_separa_por_la_tanda(self):
        filas = tanda(1, "07:00", 30) + tanda(2, "13:50", 30)
        filas[0][-1] = None
        self.assertEqual([s["n_ordenios"] for s in analizar(filas)], [30, 30])


if __name__ == "__main__":
    unittest.main()
