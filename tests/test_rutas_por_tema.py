# -*- coding: utf-8 -*-
"""El servidor partido por tema: `app.py` tiene lo compartido y `rutas/` las direcciones."""
import ast
import glob
import os
import subprocess
import sys
import unittest

import app
import rutas

ARCHIVOS = sorted(glob.glob("rutas/*.py"))
TEMAS = [os.path.basename(p)[:-3] for p in ARCHIVOS if not p.endswith("__init__.py")]


class RutasPorTema(unittest.TestCase):
    def test_app_carga_todos_los_temas_y_cada_uno_tiene_rutas(self):
        con_rutas = {app.app.view_functions[r.endpoint].__module__ for r in app.app.url_map.iter_rules()}
        for tema in TEMAS:
            self.assertIn(f"rutas.{tema}", con_rutas)

    def test_lo_que_un_tema_toma_de_app_existe(self):
        for ruta in ARCHIVOS:
            with open(ruta, encoding="utf-8") as f:
                arbol = ast.parse(f.read())
            for n in ast.walk(arbol):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "nucleo":
                    self.assertTrue(hasattr(app, n.attr), f"{ruta}:{n.lineno} usa nucleo.{n.attr}")

    def test_un_tema_no_copia_nombres_de_app(self):
        """Con `from app import x` un cambio de `x` en app (o en una prueba) no se vería."""
        for ruta in ARCHIVOS:
            with open(ruta, encoding="utf-8") as f:
                self.assertNotIn("from app import", f.read(), ruta)

    def test_un_tema_no_tapa_al_modulo_de_calculo_del_mismo_nombre(self):
        for nombre in ("salud", "comparar", "informes", "rutina", "sensehub", "rentabilidad"):
            self.assertIsNot(getattr(app, nombre, None), getattr(rutas, nombre))

    def test_arrancar_app_suelta_no_hace_dos_copias(self):
        codigo = ("import runpy, flask, sys\n"
                  "flask.Flask.run = lambda s, **k: print('RUTAS', len(list(s.url_map.iter_rules())))\n"
                  "runpy.run_path('app.py', run_name='__main__')")
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertIn(f"RUTAS {len(list(app.app.url_map.iter_rules()))}", r.stdout, r.stderr[-500:])


if __name__ == "__main__":
    unittest.main()
