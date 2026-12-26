"""«Hoy» en las pantallas es la fecha del navegador, no la de UTC (jueves 03/12/2026).

`hoyISO()` salía de `toISOString()`: en Argentina (UTC−3), de 21:00 a 23:59 daba el día siguiente y los rangos contaban un
día que todavía no había pasado. Lo mismo hacían los botones de día anterior y siguiente de Rutina y de Rendimiento con el
campo de fecha vacío.

Se corre el JavaScript REAL de `templates/index.html` con Node, con un reloj de mentira y la zona horaria puesta.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_fecha_hoy -v
"""
import pagina_web
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)

ARGENTINA = "America/Argentina/Buenos_Aires"       # UTC−3
MADRID = "Europe/Madrid"                           # UTC+1 en diciembre: del otro lado de UTC


def leer(*partes) -> str:
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


def funcion(nombre: str) -> str:
    """La función `nombre` de `index.html`, esté escrita en un renglón o en varios."""
    html = pagina_web.fuente()
    i = html.index(f"function {nombre}(")
    renglon = html[i:html.index("\n", i)]
    if renglon.count("{") and renglon.count("{") == renglon.count("}"):
        return renglon + "\n"
    return html[i:html.index("\n}\n", i) + 3]


def correr(zona: str, ahora: str, nombres: list, pasos: str):
    """Corre `pasos` con las funciones `nombres` de la pantalla, en esa zona horaria y con el reloj parado en `ahora`."""
    codigo = (f"process.env.TZ = '{zona}';\n"
              "const Real = Date;\n"
              f"const AHORA = Real.parse('{ahora}');\n"
              "Date = class extends Real { constructor(...a) { super(...(a.length ? a : [AHORA])); } static now() { return AHORA; } };\n"
              + "".join(funcion(n) for n in ["isoLocal", *nombres]) + pasos)      # de isoLocal se valen las demás
    r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestHoy(unittest.TestCase):
    def hoy(self, zona: str, ahora: str) -> str:
        return correr(zona, ahora, ["hoyISO"], "console.log(JSON.stringify(hoyISO()));")

    def test_de_noche_sigue_siendo_el_mismo_dia(self):
        for hora in ("00:00", "12:00", "20:59", "21:00", "23:59"):
            with self.subTest(hora=hora):
                self.assertEqual(self.hoy(ARGENTINA, f"2026-12-03T{hora}:00-03:00"), "2026-12-03")

    def test_a_la_medianoche_pasa_al_dia_siguiente(self):
        self.assertEqual(self.hoy(ARGENTINA, "2026-12-04T00:00:00-03:00"), "2026-12-04")

    def test_vale_tambien_del_otro_lado_de_utc(self):
        self.assertEqual(self.hoy(MADRID, "2026-12-04T00:30:00+01:00"), "2026-12-04")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestRangos(unittest.TestCase):
    def test_los_rangos_terminan_hoy_aunque_sea_de_noche(self):
        r = correr(ARGENTINA, "2026-12-03T21:30:00-03:00", ["hoyISO", "menosDias"],
                   "console.log(JSON.stringify([hoyISO(), menosDias(hoyISO(), 6), menosDias(hoyISO(), 29)]));")
        self.assertEqual(r, ["2026-12-03", "2026-11-27", "2026-11-04"])

    def test_restar_dias_a_una_fecha(self):
        for zona in (ARGENTINA, MADRID):
            with self.subTest(zona=zona):
                r = correr(zona, "2026-12-03T12:00:00Z", ["menosDias"],
                           "console.log(JSON.stringify([menosDias('2026-12-10', 0), menosDias('2027-01-02', 5)]));")
                self.assertEqual(r, ["2026-12-10", "2026-12-28"])

    def test_ultimo_dia_de_cada_mes(self):
        for zona in (ARGENTINA, MADRID):
            with self.subTest(zona=zona):
                r = correr(zona, "2026-12-03T12:00:00Z", ["ultimoDiaMes"],
                           "console.log(JSON.stringify([ultimoDiaMes(2026, 12), ultimoDiaMes(2028, 2), ultimoDiaMes(2026, 2)]));")
                self.assertEqual(r, ["2026-12-31", "2028-02-29", "2026-02-28"])

    def test_los_dias_de_comparacion_del_diagnostico(self):
        r = correr(ARGENTINA, "2026-12-03T22:00:00-03:00", ["diagSumarDias"],
                   "console.log(JSON.stringify([diagSumarDias('2026-12-03', -7), diagSumarDias('2026-12-03', -1)]));")
        self.assertEqual(r, ["2026-11-26", "2026-12-02"])


# Los botones ◀ ▶ de Rutina y de Rendimiento: el campo de fecha y la carga son de mentira, la cuenta es la real.
BOTONES = ("const campo = { value: '' };\n"
           "const document = { getElementById: () => campo };\n"
           "const pedidos = [];\n"
           "const cargarRutina = f => pedidos.push(f), cargarRendimientoDia = f => pedidos.push(f);\n"
           "let rutinaSesionIdx = 0;\n")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestBotonesDeDia(unittest.TestCase):
    def tocar(self, boton: str, campo: str) -> list:
        return correr(ARGENTINA, "2026-12-03T21:30:00-03:00", [boton],
                      BOTONES + f"campo.value = '{campo}'; {boton}(-1); {boton}(1);\nconsole.log(JSON.stringify(pedidos));")

    def test_sin_fecha_elegida_parten_del_dia_de_hoy(self):
        for boton in ("moverDiaRutina", "moverDiaRendimiento"):
            with self.subTest(boton=boton):
                self.assertEqual(self.tocar(boton, ""), ["2026-12-02", "2026-12-04"])

    def test_con_fecha_elegida_se_mueven_desde_ella(self):
        for boton in ("moverDiaRutina", "moverDiaRendimiento"):
            with self.subTest(boton=boton):
                self.assertEqual(self.tocar(boton, "2026-12-01"), ["2026-11-30", "2026-12-02"])


class TestNadieTomaLaFechaDeUtcComoHoy(unittest.TestCase):
    PATRON = re.compile(r"new Date\(\)\s*\.(?:toISOString|toJSON)\(\)\s*\.(?:slice\(0,\s*10\)|substring\(0,\s*10\)|"
                        r"substr\(0,\s*10\)|split\(.T.\))")

    def test_en_ninguna_pagina_ni_script(self):
        encontrados = []
        for carpeta in ("templates", "static"):
            for raiz, _, archivos in os.walk(os.path.join(RAIZ, carpeta)):
                for nombre in archivos:
                    if not nombre.endswith((".html", ".js")):
                        continue
                    ruta = os.path.relpath(os.path.join(raiz, nombre), RAIZ)
                    for n, renglon in enumerate(leer(ruta).split("\n"), start=1):
                        if self.PATRON.search(renglon):
                            encontrados.append(f"{ruta}:{n}")
        self.assertEqual(encontrados, [])


if __name__ == "__main__":
    unittest.main()
