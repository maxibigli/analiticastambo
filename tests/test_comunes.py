# -*- coding: utf-8 -*-
"""Lo que comparten varios módulos (`comunes.py`) y el cálculo de fondo de `app`."""
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

import app
import comunes


class Danado(Exception):
    pass


class Archivos(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta, self.ruta = carpeta.name, os.path.join(carpeta.name, "x.json")

    def test_escribir_deja_el_anterior_y_no_quedan_temporales(self):
        comunes.escribir_json(self.ruta, {"a": "ñ"})
        comunes.escribir_json(self.ruta, {"a": 2})
        self.assertEqual(comunes.leer_json(self.ruta), {"a": 2})
        self.assertEqual(comunes.leer_json(os.path.join(self.carpeta, "x.anterior.json")), {"a": "ñ"})
        self.assertEqual(sorted(os.listdir(self.carpeta)), ["x.anterior.json", "x.json"])

    def test_sin_archivo_es_vacio_y_danado_depende_de_quien_lee(self):
        self.assertEqual((comunes.leer_json(self.ruta), comunes.leer_json_o_fallar(self.ruta, Danado)), ({}, {}))
        for contenido in ("{roto", json.dumps([1])):
            with open(self.ruta, "w", encoding="utf-8") as f:
                f.write(contenido)
            with self.assertRaises(Danado):
                comunes.leer_json_o_fallar(self.ruta, Danado)

    def test_la_foto_va_por_ano_y_mes(self):
        ruta = comunes.guardar_foto(self.carpeta, "a.jpg", b"xy")
        self.assertRegex(ruta, r"^\d{4}/\d{2}/a\.jpg$")
        with open(os.path.join(self.carpeta, ruta), "rb") as f:
            self.assertEqual(f.read(), b"xy")

    def test_fotos_que_no_se_aceptan(self):
        tipos = {"image/jpeg": ".jpg"}
        self.assertEqual(comunes.extension_de_foto("a", "image/JPEG; x=1", b"12", tipos, 2), ".jpg")
        for tipo, datos in (("image/jpeg", b""), ("image/jpeg", b"123"), ("text/html", b"1"), (None, b"1")):
            with self.assertRaises(ValueError):
                comunes.extension_de_foto("a", tipo, datos, tipos, 2)


class Numeros(unittest.TestCase):
    def test_de_la_pantalla(self):
        self.assertEqual([comunes.numero_de_pantalla(v, 10, "x") for v in (None, "", "1,5", 10)], [0, 0, 1.5, 10])
        for malo in (True, "a", "nan", "inf", -1, 11):
            with self.assertRaises(ValueError):
                comunes.numero_de_pantalla(malo, 10, "x")

    def test_argentino(self):
        self.assertEqual([comunes.numero_argentino(v) for v in ("20.374", " 8,19 ", "", None, "x")], [20374, 8.19, None, None, None])

    def test_percentil(self):
        self.assertEqual([comunes.percentil(v, [1, 2, 2, 3]) for v in (1, 2, 3)], [0, 50, 100])
        self.assertEqual(comunes.percentil(9, [9]), 50)


class DeFondo(unittest.TestCase):
    CLAVE = "lamartina_local:prueba_de_fondo"

    def setUp(self):
        for nombre, valor in (("_fallos", {}), ("_motivos", {}), ("_refreshing", set()), ("_para_el_disco", set())):
            p = mock.patch.object(app, nombre, valor)
            p.start()
            self.addCleanup(p.stop)

    def en_el_momento(self):
        return mock.patch.object(threading.Thread, "start", lambda hilo: hilo.run())

    def test_una_sola_vez_a_la_vez(self):
        hechas = []

        def calcular():
            hechas.append(1)
            app._de_fondo(self.CLAVE, calcular)
        with self.en_el_momento():
            app._de_fondo(self.CLAVE, calcular)
        self.assertEqual((hechas, app._refreshing), ([1], set()))

    def test_si_falla_se_anota_el_motivo_y_se_deja_de_insistir(self):
        calcular = mock.Mock(side_effect=ValueError("roto"))
        with self.en_el_momento(), mock.patch.object(app, "_registrar") as registrar:
            for _ in range(5):
                app._de_fondo(self.CLAVE, calcular)
        self.assertEqual(calcular.call_count, 2)
        self.assertTrue(registrar.called)
        self.assertTrue(app._fallo_de(self.CLAVE))
        self.assertEqual(app._refreshing, set())


if __name__ == "__main__":
    unittest.main()
