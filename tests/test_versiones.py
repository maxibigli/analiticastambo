"""El registro de versiones: que esté en orden y que se avise cuando se actualizaron los archivos pero falta reiniciar."""
import datetime as dt
import os
import re
import tempfile
import threading
import unittest
from unittest import mock

import versiones

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app


class Registro(unittest.TestCase):
    def test_numeros_y_fechas_bajan_sin_repetirse(self):
        numeros = [tuple(map(int, n.split("."))) for n, _, _ in versiones.VERSIONES]
        self.assertEqual(numeros, sorted(set(numeros), reverse=True))
        fechas = [dt.date.fromisoformat(f) for _, f, _ in versiones.VERSIONES]
        self.assertEqual(fechas, sorted(fechas, reverse=True))
        self.assertTrue(all(cambios and all(c.strip() for c in cambios) for _, _, cambios in versiones.VERSIONES))

    def test_la_fecha_lleva_el_dia_de_la_semana(self):
        self.assertEqual(versiones.fecha_legible("2026-12-27"), "dom 27/12/2026")


class Commit(unittest.TestCase):
    def carpeta(self, **archivos):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for nombre, texto in archivos.items():
            ruta = os.path.join(d.name, ".git", *nombre.split("__"))
            os.makedirs(os.path.dirname(ruta), exist_ok=True)
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(texto)
        return d.name

    def test_rama_suelta_empaquetada_y_commit_directo(self):
        a, b = "a" * 40, "b" * 40
        rama = "ref: refs/heads/master\n"
        self.assertEqual(versiones.commit_en_disco(self.carpeta(HEAD=rama, refs__heads__master=a + "\n")), "aaaaaaa")
        empaquetada = {"HEAD": rama, "packed-refs": f"# pack-refs\n{a} refs/heads/otra\n{b} refs/heads/master\n"}
        self.assertEqual(versiones.commit_en_disco(self.carpeta(**empaquetada)), "bbbbbbb")
        self.assertEqual(versiones.commit_en_disco(self.carpeta(HEAD=a)), "aaaaaaa")

    def test_sin_git_no_falla(self):
        self.assertEqual(versiones.commit_en_disco(self.carpeta()), "")


class Pantalla(unittest.TestCase):
    def pagina(self, corriendo, en_disco):
        cliente = app.app.test_client()
        with cliente.session_transaction() as s:
            s["usuario"], s["rol"] = "prueba", "admin"
        with mock.patch.object(versiones, "COMMIT", corriendo), \
                mock.patch.object(versiones, "commit_en_disco", lambda *a: en_disco):
            return cliente.get("/").get_data(as_text=True)

    def test_el_menu_dice_la_version_y_el_dialogo_la_historia(self):
        html = self.pagina("abc1234", "abc1234")
        self.assertRegex(html, r'id="nav-version"[^>]*>Versión ' + re.escape(versiones.VERSIONES[0][0]) + "<span>")
        for n, _, _ in versiones.VERSIONES:
            self.assertIn(f"<h3>Versión {n} ", html)
        self.assertNotIn("Falta reiniciar", html)

    def test_archivos_nuevos_sin_reiniciar_se_avisan(self):
        self.assertIn("Falta reiniciar", self.pagina("abc1234", "def5678"))
        self.assertNotIn("Falta reiniciar", self.pagina("", "def5678"))


if __name__ == "__main__":
    unittest.main()
