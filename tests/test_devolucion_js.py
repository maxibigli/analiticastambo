"""El gráfico «Un brete, vaca por vaca» de la Devolución semanal: en qué orden van las filas.

El JavaScript REAL de `templates/_devolucion.html` se ejecuta con Node sobre un DOM y un servidor de mentira, con los
datos que arma `devolucion`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_devolucion_js -v
"""
import json
import os
import re
import subprocess
import tempfile
import unittest

import devolucion
from tests.test_devolucion import LUNES, config, vaca, visitas
from tests.test_unidades_js import NODE

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POR_LADO = 6
ALTO_FILA = 17

MUNDO = r"""
const datos = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const els = {};
const elemento = id => ({ id, innerHTML: '', textContent: '', hidden: false, value: '', clientWidth: 900, dataset: {},
  addEventListener() {}, scrollIntoView() {}, querySelectorAll: () => [] });
const document = { getElementById: id => els[id] || (els[id] = elemento(id)),
  querySelector: s => els[s] || (els[s] = elemento(s)), querySelectorAll: () => [] };
const window = { addEventListener() {} };
class ResizeObserver { observe() {} }
const tamboActual = 'tambo';
const tambosInfo = {};
const escHtml = t => String(t);
const pedirJSON = async url => url.startsWith('/api/rutina/devolucion/turno?') ? { bretes: datos.bretes } : datos.semana;
const setTimeout = () => 0;
const clearTimeout = () => {};
const respirar = () => new Promise(listo => setImmediate(listo));
"""


def guion() -> str:
    with open(os.path.join(RAIZ, "templates", "_devolucion.html"), encoding="utf-8") as f:
        return re.search(r"<script>(.*)</script>", f.read(), re.S).group(1)


def entra(segundo, puesto, tanda=1):
    """Una vaca del lado 1 que entra a ese segundo, en ese puesto."""
    return vaca(segundo, segundo + 100, segundo + 600, lado=1, tanda=tanda, puesto=puesto)


def renglones(svg: str) -> list:
    """Los rótulos de las filas del gráfico, de arriba para abajo."""
    pares = re.findall(r'<text class="devo-eje[^"]*" x="62" y="([\d.]+)" text-anchor="end">([^<]*)</text>', svg)
    return [rotulo for _, rotulo in sorted(pares, key=lambda p: float(p[0]))]


@unittest.skipUnless(NODE, "no hay node")
class UnBreteVacaPorVaca(unittest.TestCase):
    def dibujar(self, *filas, objetivos=None) -> str:
        cfg = config(objetivos=objetivos or {})
        ordenos = visitas(*filas)
        semana = devolucion.analizar_semana(ordenos, visitas(), LUNES, "convencional", cfg, POR_LADO)
        (turno,) = devolucion.turnos(ordenos, "convencional", cfg["dia_arranca"])
        datos = {"semana": {**semana, "problema_config": None, "actualizando": False},
                 "bretes": devolucion.detalle_turno(turno, POR_LADO, 0)}
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "pantalla.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(f"{MUNDO}\n{guion()}\n(async () => {{\n window.cargarDevolucion();\n await respirar();\n"
                        " await respirar();\n console.log(JSON.stringify(els['devo-brete'].innerHTML));\n})();\n")
            p = subprocess.run([NODE, ruta], input=json.dumps(datos), capture_output=True, text=True, encoding="utf-8",
                               timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        return json.loads(p.stdout)

    def test_el_puesto_1_va_abajo_y_el_ultimo_arriba_aunque_no_hayan_entrado_en_orden(self):
        # La del puesto 5 entró antes que la del 4, y en el 3 no hubo ningún ordeño.
        svg = self.dibujar(entra(0, 1), entra(10, 2), entra(20, 5), entra(30, 4), entra(40, 6))
        self.assertEqual(renglones(svg),
                         ["puesto 6", "puesto 5", "puesto 4", "puesto 3", "puesto 2", "puesto 1"])
        self.assertIn("sin ordeño anotado", svg)

    def test_los_puestos_sin_ordeno_van_en_su_lugar_y_la_franja_verde_cubre_todas_las_filas(self):
        svg = self.dibujar(entra(0, 1), entra(10, 2), entra(20, 5), entra(30, 6), objetivos={"colocacion_s": 240})
        self.assertEqual(renglones(svg), ["puesto 6", "puesto 5", "3 a 4", "puesto 2", "puesto 1"])
        (alto,) = re.findall(r'<rect class="devo-banda"[^>]* height="([\d.]+)"', svg)
        self.assertEqual(float(alto), 5 * ALTO_FILA)

    def test_una_suelta_va_en_su_puesto_y_la_que_no_tiene_puesto_arriba_de_todo(self):
        sin_puesto = vaca(40, 140, 640, lado=1, tanda=1, puesto=None)
        svg = self.dibujar(entra(0, 1), entra(10, 2), entra(20, 3), entra(30, 4), sin_puesto, entra(50, 4, tanda=9))
        self.assertEqual(renglones(svg), ["sin puesto", "5 a 6", "puesto 4 *", "puesto 4", "puesto 3", "puesto 2",
                                          "puesto 1"])


if __name__ == "__main__":
    unittest.main()
