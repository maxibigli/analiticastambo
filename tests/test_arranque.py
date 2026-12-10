"""Los .bat corren LactIA con Python 3.14, buscado por su ruta y no con «python» a secas.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_arranque -v
"""
import os
import re
import subprocess
import tempfile
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUSCAR = os.path.join(RAIZ, "buscar_python.bat")


def _leer(nombre: str) -> str:
    with open(os.path.join(RAIZ, nombre), encoding="utf-8", errors="replace") as f:
        return f.read()


def _buscar(bat: str, **entorno) -> tuple[str, str]:
    """Corre buscar_python.bat y devuelve (lo que quedó en PY, la salida)."""
    r = subprocess.run(["cmd", "/d", "/c", "call", bat, "&", "set", "PY"], env={**os.environ, **entorno},
                       capture_output=True, encoding="oem", errors="replace", timeout=60)
    lineas = [l for l in r.stdout.splitlines() if l.upper().startswith("PY=")]
    return (lineas[0][3:] if lineas else ""), r.stdout


@unittest.skipUnless(os.name == "nt", "los .bat son de Windows")
class TestBuscarPython(unittest.TestCase):
    def test_encuentra_un_3_14_por_su_ruta_completa(self):
        py, _ = _buscar(BUSCAR)
        self.assertTrue(os.path.isabs(py) and os.path.isfile(py), py)
        v = subprocess.run([py, "-c", "import sys; print(*sys.version_info[:2])"], capture_output=True, text=True, timeout=60)
        self.assertEqual(v.stdout.split(), ["3", "14"])

    def test_el_del_administrador_de_python_manda_sobre_el_resto(self):
        with tempfile.TemporaryDirectory() as tmp:
            falso = os.path.join(tmp, "Python", "pythoncore-3.14-64", "python.exe")
            os.makedirs(os.path.dirname(falso))
            open(falso, "wb").close()
            py, _ = _buscar(BUSCAR, LOCALAPPDATA=tmp)
            self.assertEqual(os.path.normcase(py), os.path.normcase(falso))

    def test_sin_ningun_3_14_usa_python_y_lo_avisa(self):
        with tempfile.TemporaryDirectory() as tmp:
            copia = os.path.join(tmp, "buscar_python.bat")
            texto = _leer("buscar_python.bat").replace("C:\\Python314", tmp + "\\no-esta").replace("py -3.14 ", "no-existe-py ")
            with open(copia, "w", encoding="ascii", newline="\r\n") as f:
                f.write(texto)
            py, salida = _buscar(copia, LOCALAPPDATA=tmp, PROGRAMFILES=tmp)
            self.assertEqual(py, "python")
            self.assertIn("no se encontro Python 3.14", salida)


class TestLosBatUsanEse(unittest.TestCase):
    def test_ningun_bat_corre_python_de_otra_manera(self):
        revisados = []
        for nombre in sorted(n for n in os.listdir(RAIZ) if n.endswith(".bat") and n != "buscar_python.bat"):
            lineas = [l.strip() for l in _leer(nombre).splitlines()
                      if not l.strip().lower().startswith(("rem", "echo", "powershell"))]
            corren = [l for l in lineas if re.search(r"\.py(?![\w.])|-m\s+pip", l)]
            if not corren:
                continue
            revisados.append(nombre)
            with self.subTest(nombre):
                self.assertIn("buscar_python.bat", "\n".join(lineas))
                for linea in corren:
                    self.assertTrue(linea.startswith('"%PY%" '), linea)
        self.assertGreaterEqual(len(revisados), 7, revisados)


if __name__ == "__main__":
    unittest.main()
