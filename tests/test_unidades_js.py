"""Lo que escribe la pantalla de «🔧 Unidades».

El JavaScript REAL de `templates/_unidades.html` se ejecuta con Node sobre un DOM, un servidor y unos temporizadores de
mentira, con los datos que arma `unidades.analizar`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_unidades_js -v
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import unidades
from tests.test_unidades import DESDE, DIAS, HASTA, en, sala_pareja

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node")
                                     if os.path.exists(n)), None)

# El mundo de mentira: elementos por id, un `pedirJSON` que contesta lo que se le cargó y temporizadores a mano.
MUNDO = r"""
const datos = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const els = {};
const elemento = id => ({ id, innerHTML: '', textContent: '', hidden: false, value: '', open: false, dataset: {},
  oyentes: {}, querySelectorAll: () => [], scrollIntoView() {}, setAttribute() {},
  addEventListener(ev, fn) { this.oyentes[ev] = fn; } });
const document = { getElementById: id => els[id] || (els[id] = elemento(id)) };
const window = {};
const tamboActual = 'tambo';
const escHtml = t => String(t);
const pedidos = [], relojes = [], respuestas = [];
const pedirJSON = async url => {
  pedidos.push(url);
  const r = respuestas.length > 1 ? respuestas.shift() : respuestas[0];
  if (r.error) throw new Error(r.error);
  return r;
};
const setTimeout = fn => relojes.push(fn);
const clearTimeout = () => {};
const respirar = () => new Promise(listo => setImmediate(listo));
const tocar = (selector, dataset) => els['panel-unidades'].oyentes.click(
  { target: { closest: s => s === selector ? { dataset } : null } });
"""


def guion() -> str:
    with open(os.path.join(RAIZ, "templates", "_unidades.html"), encoding="utf-8") as f:
        return re.search(r"<script>(.*)</script>", f.read(), re.S).group(1)


def respuesta(filas, sala="rotativa", actualizando=False, **forma) -> dict:
    agregado = unidades.agregar(unidades.COLUMNAS, filas, sala, DIAS, **forma)
    return {**unidades.analizar(agregado, DESDE, DESDE, HASTA), "desde": DESDE.isoformat(), "hasta": HASTA.isoformat(),
            "problema_config": None, "actualizando": actualizando}


@unittest.skipUnless(NODE, "no hay node")
class Pantalla(unittest.TestCase):
    def correr(self, escenario: str, datos: dict) -> dict:
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "pantalla.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(f"{MUNDO}\n{guion()}\n(async () => {{\n{escenario}\n}})();\n")
            p = subprocess.run([NODE, ruta], input=json.dumps(datos), capture_output=True, text=True, encoding="utf-8",
                               timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        return json.loads(p.stdout)

    def pintar(self, datos: dict, elegida: int) -> dict:
        return self.correr(f"""
            respuestas.push(datos);
            window.cargarUnidades();
            await respirar();
            tocar('button[data-unidad]', {{ unidad: '{elegida}' }});
            console.log(JSON.stringify({{ cuerpo: els['uni-cuerpo'].innerHTML, detalle: els['uni-detalle'].innerHTML }}));
        """, datos)

    def test_la_leche_dice_cual_de_sus_dos_medidas_fallo(self):
        def leche(datos, vaca, puesto, vez):
            datos["kg"] = {2: 14.0, 3: 0.0}.get(puesto, 10.0)
        p = self.pintar(respuesta(sala_pareja(range(1, 12), regla=leche)), 3)
        # Entre el número y su unidad va un espacio que no se corta: en el celular el «%» quedaba solo en otro renglón.
        self.assertIn("<b>−20</b> · 140 % de lo previsto (se esperaba 100 %)", p["cuerpo"])
        self.assertIn("<b>−20</b> · ordeños casi sin leche 100 % (se esperaba 0 %)", p["cuerpo"])
        self.assertIn("100 %<small>100 ordeños</small>", p["detalle"])
        como = p["cuerpo"][p["cuerpo"].index("Cómo se calcula"):]
        filas = {m.group(1): m.group(2) for m in re.finditer(r'<th scope="row">([^<]+)</th>(.*?)</tr>', como, re.S)}
        self.assertIn("más de 2 puntos por encima", filas["Ordeños casi sin leche"])
        self.assertIn("para arriba o para abajo", filas["Leche contra lo previsto"])
        self.assertIn("3 ordeños", como)                               # desde cuántos restan los sucesos

    def test_dos_puestos_que_se_apartan_al_reves(self):
        def al_reves(datos, vaca, puesto, vez):
            datos["kg"] = {3: 15.0, 9: 8.0}.get(puesto, 10.0)
        datos = respuesta(sala_pareja(range(1, 13), regla=al_reves), sala="convencional", lados=2, puestos_por_lado=6)
        p = self.pintar(datos, 3)
        self.assertIn("un puesto para arriba y el otro para abajo", p["cuerpo"])
        self.assertIn("mirar cada puesto por separado", p["detalle"])
        self.assertNotIn("mirar la unidad", p["detalle"])

    def test_cuando_deja_de_preguntar_ya_no_dice_actualizando(self):
        datos = respuesta(sala_pareja(range(1, 12), regla=en(3, bloqueos=1)), actualizando=True)
        r = self.correr("""
            respuestas.push(datos);
            window.cargarUnidades();
            await respirar();
            const primero = els['uni-info'].textContent;
            for (let vueltas = 0; relojes.length && vueltas < 100; vueltas++) { relojes.shift()(); await respirar(); }
            console.log(JSON.stringify({ primero, ultimo: els['uni-info'].textContent, pedidos: pedidos.length }));
        """, datos)
        self.assertIn("actualizando…", r["primero"])
        self.assertEqual(r["pedidos"], 25)                               # el primero y 24 más
        self.assertNotIn("actualizando…", r["ultimo"])
        self.assertIn("volvé a esta pestaña en unos minutos", r["ultimo"])

    def test_si_deja_de_haber_servidor_mientras_actualiza_tampoco_queda_asi(self):
        datos = respuesta(sala_pareja(range(1, 4)), actualizando=True)
        r = self.correr("""
            respuestas.push(datos, { error: 'sin red' });
            window.cargarUnidades();
            await respirar();
            for (let vueltas = 0; relojes.length && vueltas < 100; vueltas++) { relojes.shift()(); await respirar(); }
            console.log(JSON.stringify({ ultimo: els['uni-info'].textContent, pedidos: pedidos.length,
                                         cuerpo: els['uni-cuerpo'].innerHTML.length }));
        """, datos)
        self.assertEqual(r["pedidos"], 25)
        self.assertNotIn("actualizando…", r["ultimo"])
        self.assertGreater(r["cuerpo"], 0)                               # lo que ya se veía queda

    def test_reintentar_pide_que_pruebe_ya(self):
        datos = respuesta(sala_pareja(range(1, 4)))
        r = self.correr("""
            respuestas.push({ error: 'No se pudo leer la base de datos' }, datos);
            window.cargarUnidades();
            await respirar();
            tocar('[data-accion]', { accion: 'reintentar' });
            await respirar();
            console.log(JSON.stringify({ pedidos }));
        """, datos)
        self.assertNotIn("reintentar", r["pedidos"][0])
        self.assertIn("&reintentar=1", r["pedidos"][1])


if __name__ == "__main__":
    unittest.main()
