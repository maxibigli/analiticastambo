"""El check-list y la Bitácora se tienen que poder instalar en el celular como app (04/12/2026).

El navegador pide el «manifest» SIN la sesión, salvo que el enlace diga crossorigin="use-credentials". Acá el manifest pide
sesión: sin eso recibe la pantalla de ingreso en su lugar y el celular no ofrece «Instalar app», solo un acceso directo.

Sin red ni base de DelPro: `app` se importa sin arrancar sus hilos.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_app_instalable -v
"""
import glob
import os
import re
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

PLANTILLAS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")


def enlaces_al_manifest():
    for ruta in sorted(glob.glob(os.path.join(PLANTILLAS, "*.html"))):
        with open(ruta, encoding="utf-8") as f:
            for etiqueta in re.findall(r"<link[^>]*rel=\"manifest\"[^>]*>", f.read()):
                yield os.path.basename(ruta), etiqueta


class AppInstalable(unittest.TestCase):
    def test_un_manifest_que_pide_sesion_se_enlaza_pidiendo_que_la_manden(self):
        vistas = set()
        for plantilla, etiqueta in enlaces_al_manifest():
            vistas.add(plantilla)
            href = re.search(r"href=\"([^\"]+)\"", etiqueta).group(1)
            sin_sesion = app.app.test_client().get(href)          # como lo pide el navegador
            if sin_sesion.status_code != 200:
                with self.subTest(plantilla=plantilla):
                    self.assertIn('crossorigin="use-credentials"', etiqueta)
        self.assertLessEqual({"checklist.html", "checklist_lugar.html", "bitacora.html"}, vistas)


if __name__ == "__main__":
    unittest.main()
