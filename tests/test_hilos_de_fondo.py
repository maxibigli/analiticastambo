# -*- coding: utf-8 -*-
"""Importar `app` no arranca nada en segundo plano: el precalentado y el ciclo de las 8:00/20:00 los arranca `servidor.py`.

Las pruebas, `precalentar.py` y los diagnósticos también importan `app`. Si los hilos arrancaran ahí, cada uno consultaría la
base del tambo por defecto por su cuenta y podría mandar avisos de verdad."""
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Corre en un proceso aparte y con los arranques y la base tapados: aunque esto fallara, no sale nada a la red.
_IMPORTAR = """
import threading, pyodbc
hilos, conexiones = [], []
threading.Thread.start = lambda self: hilos.append(getattr(self._target, "__name__", self.name))
def sin_base(*a, **k):
    conexiones.append(1)
    raise RuntimeError("las pruebas no se conectan")
pyodbc.connect = sin_base
import app
print("RESULTADO", sorted(hilos), len(conexiones))
"""


class TestImportarNoArrancaNada(unittest.TestCase):
    def test_importar_app_no_arranca_hilos_ni_va_a_la_base(self):
        r = subprocess.run([sys.executable, "-c", _IMPORTAR], cwd=RAIZ, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        resultado = [l for l in r.stdout.splitlines() if l.startswith("RESULTADO")]
        self.assertEqual(resultado, ["RESULTADO [] 0"])


class TestQuienLosArranca(unittest.TestCase):
    def test_cada_funcion_arranca_su_hilo(self):
        import app
        import tambos
        with mock.patch.object(app.threading, "Thread") as hilo:
            app.iniciar_precalentado()
            app.iniciar_alertas_programadas()
        pedidos = [(c.kwargs["target"], c.kwargs.get("args", ()), c.kwargs["daemon"]) for c in hilo.call_args_list]
        self.assertEqual(pedidos, [(app._warmup, (tambos.DEFAULT_TAMBO,), True), (app._bucle_alertas_whatsapp, (), True)])
        self.assertEqual(hilo.return_value.start.call_count, 2)

    def test_la_identificacion_de_las_pasadas_de_la_camara_arranca_su_hilo_y_solo_ese(self):
        import app
        with mock.patch.object(app.threading, "Thread") as hilo:
            app.iniciar_identificacion_ia()
        (llamada,) = hilo.call_args_list
        self.assertEqual((llamada.kwargs["name"], llamada.kwargs["daemon"]), ("identificacion-ia", True))
        hilo.return_value.start.assert_called_once_with()

    def test_servidor_los_arranca_una_vez_y_despues_del_candado(self):
        with open(os.path.join(RAIZ, "servidor.py"), encoding="utf-8") as f:
            fuente = f.read()
        importados = fuente.split("from app import")[1].split("\n")[0]
        for nombre in ("iniciar_precalentado", "iniciar_alertas_programadas", "iniciar_identificacion_ia"):
            self.assertIn(nombre, importados)
            llamadas = [m.start() for m in re.finditer(rf"^\s*{nombre}\(\)", fuente, re.M)]
            self.assertEqual(len(llamadas), 1, nombre)
            self.assertGreater(llamadas[0], fuente.index("if not _tomar_lock_de_instancia_unica():"), nombre)


if __name__ == "__main__":
    unittest.main()
