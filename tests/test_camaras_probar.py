# -*- coding: utf-8 -*-
"""El error de una cámara se entiende y nunca muestra la contraseña del grabador."""
import unittest
from unittest import mock

import app
from rutas import rutina as rutas_rutina

URL = "rtsp://vista:cl%40ve@192.0.2.10:554/cam/playback?channel=1"
SIN_CONEXION = (f"[tcp @ 0] Connection to tcp://192.0.2.10:554?timeout=5000000 failed: Error number -138 occurred\n"
                f"Error opening input file {URL}.\n")


class MotivoDeLaCamara(unittest.TestCase):
    def test_nunca_sale_la_clave(self):
        for relleno in range(0, 400, 7):          # el recorte del detalle cae en cualquier parte del link
            texto = rutas_rutina._motivo_camara(SIN_CONEXION + "x" * relleno, URL)
            self.assertNotIn("cl%40ve", texto)
            self.assertNotIn("vista", texto)

    def test_una_clave_con_arroba_sin_codificar(self):
        self.assertEqual(rutas_rutina._sin_clave("rtsp://u:a@b@192.0.2.10/x"), "rtsp://***@192.0.2.10/x")

    def test_sin_conexion_dice_donde(self):
        self.assertIn("192.0.2.10, puerto 554", rutas_rutina._motivo_camara(SIN_CONEXION, URL))
        self.assertIn("No se llega", rutas_rutina._motivo_camara("", URL))

    def test_clave_rechazada_y_sin_grabacion(self):
        self.assertIn("usuario o la contraseña", rutas_rutina._motivo_camara("401 Unauthorized", URL))
        self.assertIn("no hay grabación", rutas_rutina._motivo_camara("404 Not Found", URL))

    def test_un_link_ilegible_no_rompe(self):
        self.assertIn("la dirección cargada", rutas_rutina._motivo_camara("", "rtsp://h:puerto/x"))


class Ruta(unittest.TestCase):
    def test_la_respuesta_no_lleva_la_clave(self):
        import io
        proceso = mock.Mock(stdout=io.BytesIO(b""), stderr=io.BytesIO(SIN_CONEXION.encode()))
        with mock.patch.object(rutas_rutina.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(rutas_rutina.subprocess, "Popen", return_value=proceso), \
                app.app.test_request_context("/api/rutina/camara_stream", query_string={"url": URL}):
            respuesta, estado = rutas_rutina.api_rutina_camara_stream()
        self.assertEqual(estado, 502)
        self.assertNotIn("cl%40ve", respuesta.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
