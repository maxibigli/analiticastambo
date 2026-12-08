"""Salud del rodeo › «Producción de leche»: cada fila y la tarjeta del Resumen nombran fechas, no «ayer» ni «últimas 24 h».

Los datos pueden ser de hace días (una copia, una base atrasada): «Ayer» quería decir otra cosa para quien lo lee. Corre
`salud.resumen_por_rodeo` y el JavaScript REAL de la plantilla (con Node).
"""
import datetime
import json
import os
import shutil
import subprocess
import unittest

import salud

PLANTILLA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "index.html")
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)
JUEVES = datetime.date(2026, 11, 19)
COLUMNAS = ["fecha", "grupo", "kg_por_ordeno", "cond_promedio", "ordenos"]


def filas_de(grupo, dias, kg=40.0, ordenos=100, hasta=JUEVES):
    """`dias` jornadas seguidas de un rodeo, la última `hasta`."""
    return [[(hasta - datetime.timedelta(days=i)).isoformat(), grupo, kg, 100.0, ordenos] for i in range(dias)]


def rotulos(rows, grupo=0):
    return [f["periodo"] for f in salud.resumen_por_rodeo(COLUMNAS, rows)[grupo]["filas"]]


class LasFilasDeLaTabla(unittest.TestCase):
    def test_cada_dia_con_su_fecha_y_el_dia_de_la_semana(self):
        self.assertEqual(rotulos(filas_de("Rodeo 1", 15))[:6],
                         ["jue 19/11", "mié 18/11", "mar 17/11", "lun 16/11", "dom 15/11", "sáb 14/11"])

    def test_los_promedios_dicen_de_que_fecha_a_que_fecha(self):
        self.assertEqual(rotulos(filas_de("Rodeo 1", 15))[6:],
                         ["Promedio vie 13/11 a jue 19/11", "Promedio vie 06/11 a jue 12/11"])

    def test_un_promedio_de_un_solo_dia_no_repite_la_fecha(self):
        self.assertEqual(rotulos(filas_de("Rodeo 1", 8))[-1], "Promedio jue 12/11")

    def test_cada_rodeo_nombra_sus_propias_fechas(self):
        rows = filas_de("Rodeo 1", 3) + filas_de("Rodeo 9", 3, hasta=JUEVES - datetime.timedelta(days=2))
        self.assertEqual(rotulos(rows, 1)[:3], ["mar 17/11", "lun 16/11", "dom 15/11"])

    def test_ningun_rotulo_depende_de_cuando_se_lee(self):
        for texto in rotulos(filas_de("Rodeo 1", 21)):
            for relativo in ("Ayer", "24 h", "pasada", "previa", "anterior", "2026-"):
                self.assertNotIn(relativo, texto)

    def test_la_fecha_de_cada_fila_sigue_yendo_aparte(self):
        filas = salud.resumen_por_rodeo(COLUMNAS, filas_de("Rodeo 1", 15))[0]["filas"]
        self.assertEqual([f["fecha"] for f in filas[:2]], ["2026-11-19", "2026-11-18"])
        self.assertEqual([f["fecha"] for f in filas[6:]], [None, None])


def _tarjeta(rows):
    """La tarjeta «Producción de leche» del Resumen de Salud, dibujada por la función de la plantilla."""
    with open(PLANTILLA, encoding="utf-8") as f:
        html = f.read()
    dias = html.index("const _DIAS_SEM = ")
    desde = html.index("function pintarSaludResumen(")
    escape = html.index("function escHtml(s) {")
    codigo = (html[dias:html.index("\n", dias) + 1]
              + html[escape:html.index("\n}\n", escape) + 3]
              + html[desde:html.index("\n}\n", desde) + 3]
              + "const salida = {}; const document = { getElementById: () => salida };\n"
              + f"pintarSaludResumen({{ prod: {json.dumps({'rodeos': salud.resumen_por_rodeo(COLUMNAS, rows)})} }}, "
              + "Array(8).fill(true));\n"
              + "process.stdout.write(salida.innerHTML);\n")
    r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return r.stdout[r.stdout.index("Producción de leche"):r.stdout.index("Problemas podales")]


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaTarjetaDelResumen(unittest.TestCase):
    RODEOS = (filas_de("Rodeo 1", 1, kg=40.0) + filas_de("Rodeo 1", 3, kg=38.0, hasta=JUEVES - datetime.timedelta(days=1))
              + filas_de("Rodeo 2", 4, kg=30.0, ordenos=50))

    def test_compara_dos_fechas_y_las_nombra(self):
        tarjeta = _tarjeta(self.RODEOS)
        self.assertIn("+3,8%", tarjeta)          # (40·100 + 30·50) / 150 contra (38·100 + 30·50) / 150
        self.assertIn("kg por ordeño del tambo: 36,7 el jue 19/11 y 35,3 el mié 18/11", tarjeta)
        self.assertNotIn("anterior", tarjeta)

    def test_un_rodeo_sin_esas_dos_fechas_no_entra_en_la_comparacion(self):
        viejo = filas_de("Rodeo viejo", 3, kg=10.0, ordenos=500, hasta=JUEVES - datetime.timedelta(days=12))
        tarjeta = _tarjeta(self.RODEOS + viejo)
        self.assertIn("36,7 el jue 19/11 y 35,3 el mié 18/11", tarjeta)

    def test_con_un_solo_dia_no_compara(self):
        self.assertNotIn("%", _tarjeta(filas_de("Rodeo 1", 1)))


if __name__ == "__main__":
    unittest.main()
