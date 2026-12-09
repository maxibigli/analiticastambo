"""El selector de tambo de la barra de arriba, cuando la lista se vuelve a armar.

`cargarTambos()` corre al abrir la página y otra vez después de cada «Guardar configuración». Corre acá en Node, tal como
está en la plantilla, con un documento y un servidor de mentira. No importa `app` ni toca ninguna base.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_selector_de_tambo -v
"""
import json
import os
import shutil
import subprocess
import unittest

NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ANTES = r"""
const guardado = new Map();      // el `localStorage`: lo comparten todas las pestañas del navegador
const localStorage = { getItem: k => guardado.has(k) ? guardado.get(k) : null, setItem: (k, v) => guardado.set(k, v) };
const elementos = {};
const document = {
  getElementById: id => elementos[id] ||= {
    hidden: true, value: '', innerHTML: '', oyentes: [],
    addEventListener(tipo, f) { if (tipo === 'change') this.oyentes.push(f); },
  },
  querySelector: () => null,
};
const pedirJSON = async () => ({ default: 'ponderosa', tambos: [
  { id: 'ponderosa', nombre: 'La Ponderosa', sala: 'rotativa' },
  { id: 'lamartina', nombre: 'La Martina', sala: 'convencional' },
] });
let tambosInfo = {}, tamboActual = '', paginaActual = 'dashboard', cvReintento, llReintento, chReintento;
const paginasCargadas = new Set(), RUTINA_TABS_PREPARADAS = new Set();
const aplicarCandadoProduccion = () => {}, limpiarSala = () => {};   // limpiarSala: ver tests/test_sala_web.py
const olvidarFicha = () => {};                                       // ver tests/test_ficha_solapas.py
const pedidos = [];
const cargarDatosDePagina = () => pedidos.push(tamboActual);
// Lo que pasa cuando una persona elige otro tambo: avisan tanto los oyentes como `onchange`.
function elegir(id) {
  const sel = document.getElementById('sel-tambo');
  sel.value = id;
  sel.oyentes.forEach(f => f());
  if (sel.onchange) sel.onchange();
}
const marcado = () => /value="([^"]*)" selected/.exec(document.getElementById('sel-tambo').innerHTML)[1];
"""


def _funciones():
    with open(os.path.join(RAIZ, "templates", "index.html"), encoding="utf-8") as f:
        html = f.read()
    desde = html.index("const ULTIMO_TAMBO_KEY")
    hasta = html.index("\n}\n", html.index("async function cargarTambos()")) + 3
    return html[desde:hasta]


def _correr(pasos):
    """Corre `pasos` (JavaScript) y devuelve lo que contesten con `return`."""
    codigo = (f"(async () => {{\n{ANTES}\n{_funciones()}\n"
              f"process.stdout.write(JSON.stringify(await (async () => {{ {pasos} }})()));\n}})();")
    r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElSelectorDeTambo(unittest.TestCase):
    def test_despues_de_guardar_la_configuracion_cambiar_de_tambo_pide_los_datos_una_sola_vez(self):
        pedidos = _correr("""
            await cargarTambos();                       // al abrir la página
            await cargarTambos(); await cargarTambos(); // y después de guardar la configuración dos veces
            elegir('lamartina');
            return pedidos;
        """)
        self.assertEqual(pedidos, ["lamartina"])

    def test_al_volver_a_armar_la_lista_se_sigue_en_el_tambo_que_se_esta_mirando(self):
        tambo, en_el_selector = _correr("""
            await cargarTambos();                       // abre en el de por defecto
            localStorage.setItem(ULTIMO_TAMBO_KEY, 'lamartina');   // en OTRA pestaña eligen La Martina
            await cargarTambos();                       // acá se guarda la configuración
            return [tamboActual, marcado()];
        """)
        self.assertEqual((tambo, en_el_selector), ("ponderosa", "ponderosa"))

    def test_al_abrir_la_pagina_sigue_valiendo_el_ultimo_tambo_elegido(self):
        tambo, en_el_selector = _correr("""
            localStorage.setItem(ULTIMO_TAMBO_KEY, 'lamartina');
            await cargarTambos();
            return [tamboActual, marcado()];
        """)
        self.assertEqual((tambo, en_el_selector), ("lamartina", "lamartina"))


if __name__ == "__main__":
    unittest.main()
