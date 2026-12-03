"""Después de iniciar sesión, LactIA solo manda a páginas propias (03/12/2026).

`?siguiente=` viaja en la dirección del login, así que cualquiera puede armar un enlace con otro sitio adentro: después de
escribir la contraseña, la persona terminaba en una página ajena, que podía pedírsela de nuevo.

Sin red ni base: el usuario va de mentira y `app` se importa sin arrancar sus hilos (en la PC de desarrollo el tambo por
defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_login_redireccion -v
"""
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

PROPIAS = [
    "/",
    "/checklist/",
    "/informes",
    "/vigilat/c/abc123",
]

AJENAS = [
    "https://sitio-ajeno.example/x",
    "HTTPS:sitio-ajeno.example",
    "javascript:alert(1)",
    "sitio-ajeno.example",
    "//sitio-ajeno.example",
    "///sitio-ajeno.example",
    " //sitio-ajeno.example",
    "/\\sitio-ajeno.example",          # el navegador lee «\» igual que «/»
    "\\\\sitio-ajeno.example",
    "/\t/sitio-ajeno.example",         # los tabs y saltos de línea se descartan: queda «//sitio-ajeno.example»
    "/\n/sitio-ajeno.example",
    "/\r/sitio-ajeno.example",
    "\x00//sitio-ajeno.example",
]


class TestDestinoDespuesDeEntrar(unittest.TestCase):
    def setUp(self):
        for parche in (mock.patch.object(app.auth, "verificar", return_value="admin"),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None)):
            parche.start()
            self.addCleanup(parche.stop)
        self.client = app.app.test_client()

    def entrar(self, url="/login", **mas):
        return self.client.post(url, data={"usuario": "x", "password": "y"}, **mas)

    def test_una_pagina_propia_se_respeta(self):
        for destino in PROPIAS:
            with self.subTest(destino=destino):
                r = self.entrar(query_string={"siguiente": destino})
                self.assertEqual((r.status_code, r.headers.get("Location")), (302, destino))

    def test_otro_sitio_termina_en_el_inicio(self):
        for destino in AJENAS:
            with self.subTest(destino=destino):
                r = self.entrar(query_string={"siguiente": destino})
                self.assertEqual((r.status_code, r.headers.get("Location")), (302, "/"))

    def test_sin_siguiente_va_al_inicio(self):
        for url in ("/login", "/login?siguiente="):
            with self.subTest(url=url):
                r = self.entrar(url)
                self.assertEqual((r.status_code, r.headers.get("Location")), (302, "/"))

    def test_el_recorrido_normal_sigue_igual(self):
        """Pedir una pantalla sin sesión manda al login, y después de entrar se vuelve a esa pantalla."""
        r = self.client.get("/checklist/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        r = self.entrar(r.headers["Location"])
        self.assertEqual((r.status_code, r.headers.get("Location")), (302, "/checklist/"))


if __name__ == "__main__":
    unittest.main()
