# -*- coding: utf-8 -*-
"""El registro de actualizaciones de cada servidor y cómo lo muestra el panel de despliegue."""
import datetime as dt
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import panel_despliegue as pd
import versiones

CODIGO = 'VERSIONES = (\n%s)\n'


def codigo(*numeros):
    return CODIGO % "".join(f'    ("{n}", "2026-12-28", ("Trajo {n}.",)),\n' for n in numeros)


class ConCarpeta(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="versiones_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def escribir(self, nombre, texto):
        with open(os.path.join(self.dir, nombre), "w", encoding="utf-8") as f:
            f.write(texto)

    def arrancar(self, version, commit, hora=8):
        with mock.patch.object(versiones, "VERSIONES", ((version, "2026-12-28", ("x",)),)), \
                mock.patch.object(versiones, "COMMIT", commit):
            return versiones.registrar_arranque(self.dir, dt.datetime(2026, 12, 28, hora, 5))

    def pares(self):
        return [(f["version"], f["commit"], f["origen"]) for f in versiones.registro(self.dir)]


class Registro(ConCarpeta):
    def test_anota_cada_cambio_y_no_los_reinicios(self):
        self.assertTrue(self.arrancar("2.14", "aaaaaaa"))
        self.assertFalse(self.arrancar("2.14", "aaaaaaa", 9))
        self.assertTrue(self.arrancar("2.15", "bbbbbbb", 10))
        self.assertTrue(self.arrancar("2.14", "aaaaaaa", 11))        # volver atrás también queda
        self.assertEqual([p[0] for p in self.pares()], ["2.14", "2.15", "2.14"])
        self.assertEqual(versiones.registro(self.dir)[1]["momento"], "2026-12-28T10:05:00")

    def test_un_registro_ilegible_se_aparta_y_no_se_pierde(self):
        self.escribir(versiones.REGISTRO, "{roto")
        self.arrancar("2.15", "bbbbbbb")
        self.assertEqual(self.pares(), [("2.15", "bbbbbbb", "arranque")])
        self.assertTrue(os.path.exists(os.path.join(self.dir, versiones.REGISTRO + ".ilegible")))

    def test_la_primera_vez_recupera_las_anteriores_del_historial_de_git(self):
        if not shutil.which("git"):
            self.skipTest("no hay git")

        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.dir, check=True,
                           capture_output=True, creationflags=pd.CREATE_NO_WINDOW)
        git("init", "-b", "master")
        for texto in ("# sin versiones\n", codigo("2.13"), codigo("2.13") + "# retoque\n", codigo("2.14", "2.13"),
                      codigo("2.15", "2.14", "2.13")):
            self.escribir("versiones.py", texto)
            git("add", ".")
            git("commit", "-m", "x")
        self.assertEqual(versiones.ultima_que_corrio(self.dir)["version"], "2.14")      # lo que dice actualizar.bat la primera vez
        self.arrancar("2.15", versiones.commit_en_disco(self.dir))
        self.assertEqual(versiones.ultima_que_corrio(self.dir)["version"], "2.15")
        self.assertEqual([(p[0], p[2]) for p in self.pares()], [("2.13", "git"), ("2.14", "git"), ("2.15", "arranque")])

    def test_novedades_junta_las_versiones_que_se_saltearon(self):
        self.escribir("versiones.py", codigo("2.15", "2.14", "2.13"))
        self.assertEqual([n for n, _, _ in versiones.novedades("2.15", "2.13", self.dir)], ["2.15", "2.14"])
        self.assertEqual([n for n, _, _ in versiones.novedades("2.14", None, self.dir)], ["2.14"])
        self.assertEqual([n for n, _, _ in versiones.novedades("2.13", "2.15", self.dir)], ["2.13"])
        self.assertEqual(versiones.novedades("9.9", None, self.dir), [])

    def test_la_linea_del_log(self):
        self.assertEqual(versiones.texto_del_cambio("2.14", "a", "2.15", "b"), "Versión: 2.14 (a) -> 2.15 (b)")
        self.assertIn("no había nada nuevo", versiones.texto_del_cambio("2.15", "b", "2.15", "b"))
        self.assertEqual(versiones.texto_del_cambio("", "", "", ""), "")


class EnElPanel(ConCarpeta):
    def test_la_pestania_muestra_las_actualizaciones_y_que_trajeron(self):
        self.escribir("versiones.py", codigo("2.15", "2.14", "2.13"))
        self.arrancar("2.13", "", 8)
        self.arrancar("2.15", "", 10)
        with mock.patch.object(pd, "CARPETA", self.dir), mock.patch.object(pd, "tambos_del_servidor", lambda *a, **k: []):
            try:
                panel = pd.Panel(ajustes=dict(pd.AJUSTES_DEFECTO), visible=False)
            except pd.ErrorPanel as e:
                self.skipTest(str(e))
            self.addCleanup(panel.cerrar)
            panel.d.carpeta = self.dir
            panel._pintar_versiones()
            panel.raiz.update()
            t = panel.tabla_versiones
            filas = [t.item(i, "values") for i in t.get_children()]
            self.assertEqual([f[:3] for f in filas], [("lun 28/12/2026 10:05", "2.15", "2.13"), ("lun 28/12/2026 08:05", "2.13", "")])
            self.assertEqual(panel.lbl_version.cget("text"), "Versión 2.15, desde el lun 28/12/2026 10:05")
            novedades = panel.txt_versiones.get("1.0", "end")
            self.assertIn("Trajo 2.15.", novedades)
            self.assertIn("Trajo 2.14.", novedades)
            self.escribir("versiones.py", codigo("2.16", "2.15"))
            panel._pintar_versiones()
            self.assertIn("falta reiniciar", panel.lbl_version.cget("text"))


if __name__ == "__main__":
    unittest.main()
