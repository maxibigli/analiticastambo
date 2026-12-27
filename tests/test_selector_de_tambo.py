"""El selector de tambo de la barra de arriba, cuando la lista se vuelve a armar.

`cargarTambos()` corre al abrir la página y otra vez después de cada «Guardar configuración». Corre acá en Node, tal como
está en la plantilla, con un documento y un servidor de mentira. No importa `app` ni toca ninguna base.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_selector_de_tambo -v
"""
import pagina_web
import io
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
const paginasCargadas = new Set(), olvidarRutina = () => {};
const aplicarCandadoProduccion = () => {}, limpiarSala = () => {};   // limpiarSala: ver tests/test_sala_web.py
const olvidarFicha = () => {}, olvidarConsultas = () => {}, olvidarRepro = () => {}, olvidarProduccion = () => {};                                       // ver tests/test_ficha_solapas.py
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
    with io.StringIO(pagina_web.fuente()) as f:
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

    def test_lo_elegido_al_ingresar_manda_sobre_lo_recordado_y_vale_una_vez(self):
        r = _correr("""
            localStorage.setItem(ULTIMO_TAMBO_KEY, 'ponderosa');
            document.getElementById('sel-tambo').dataset = { ingreso: 'lamartina' };
            await cargarTambos();
            return [tamboActual, marcado(), localStorage.getItem(ULTIMO_TAMBO_KEY), document.getElementById('sel-tambo').dataset.ingreso];
        """)
        self.assertEqual(r, ["lamartina", "lamartina", "lamartina", ""])

    def test_al_abrir_la_pagina_sigue_valiendo_el_ultimo_tambo_elegido(self):
        tambo, en_el_selector = _correr("""
            localStorage.setItem(ULTIMO_TAMBO_KEY, 'lamartina');
            await cargarTambos();
            return [tamboActual, marcado()];
        """)
        self.assertEqual((tambo, en_el_selector), ("lamartina", "lamartina"))

    def test_si_lo_recordado_ya_no_esta_queda_el_que_se_esta_mirando(self):
        ultimo = _correr("""
            localStorage.setItem(ULTIMO_TAMBO_KEY, 'uno_que_ya_no_esta');
            await cargarTambos();
            return localStorage.getItem(ULTIMO_TAMBO_KEY);
        """)
        self.assertEqual(ultimo, "ponderosa")


def _script_del_ingreso():
    with open(os.path.join(RAIZ, "templates", "login.html"), encoding="utf-8") as f:
        html = f.read()
    desde = html.index("<script>") + len("<script>")
    return html[desde:html.index("</script>", desde)]


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElComboDelIngreso(unittest.TestCase):
    """El campo «Tambo» de la pantalla de ingreso se arma con lo que la aplicación dejó guardado en ese equipo."""

    def correr(self, guardado, elegido=""):
        programa = f"""
const guardado = new Map(Object.entries({json.dumps(guardado)}));
const localStorage = {{ getItem: k => guardado.has(k) ? guardado.get(k) : null }};
function Option(texto, valor, porDefecto, elegida) {{ return {{ texto, valor, elegida }}; }}
const sel = {{ dataset: {{ elegido: {json.dumps(elegido)} }}, disabled: true, opciones: [], add(o) {{ this.opciones.push(o); }} }};
const campo = {{ hidden: true }};
const document = {{ getElementById: id => id === 'tambo' ? sel : campo }};
{_script_del_ingreso()}
process.stdout.write(JSON.stringify({{ visible: !campo.hidden, habilitado: !sel.disabled,
  opciones: sel.opciones.map(o => [o.valor, o.texto, o.elegida]) }}));
"""
        r = subprocess.run([NODE, "-e", programa], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        return json.loads(r.stdout)

    def test_muestra_lo_que_guardo_la_aplicacion_con_el_ultimo_elegido(self):
        guardado = _correr("await cargarTambos(); elegir('lamartina'); return Object.fromEntries(guardado);")
        r = self.correr(guardado)
        self.assertEqual((r["visible"], r["habilitado"]), (True, True))
        self.assertEqual(r["opciones"], [["ponderosa", "La Ponderosa", False], ["lamartina", "La Martina", True]])
        otra = self.correr(guardado, elegido="ponderosa")          # falló la clave: queda lo que se había elegido
        self.assertEqual([o[2] for o in otra["opciones"]], [True, False])

    def test_sin_lista_con_uno_solo_o_con_basura_no_aparece(self):
        uno = json.dumps([{"id": "ponderosa", "nombre": "La Ponderosa"}])
        for guardado in ({}, {"lactia_mis_tambos": uno}, {"lactia_mis_tambos": "{no es json"},
                         {"lactia_mis_tambos": '{"id": 1}'}):
            with self.subTest(guardado=guardado):
                self.assertEqual(self.correr(guardado), {"visible": False, "habilitado": False, "opciones": []})


def _plantilla():
    with io.StringIO(pagina_web.fuente()) as f:
        return f.read()


BAJA = r"""
const elementos = {};
const document = { getElementById: id => elementos[id] ||= { textContent: '', disabled: false,
  addEventListener(tipo, f) { this['al_' + tipo] = f; } } };
const TAMBOS = [
  { id: 'ponderosa', nombre: 'La Ponderosa', activo: true, por_defecto: true, puede_baja: false, puede_principal: false,
    puede_borrar: false, usuarios: 0 },
  { id: 'lamartina', nombre: 'La Martina', activo: true, por_defecto: false, puede_baja: true, puede_principal: true,
    puede_borrar: true, usuarios: 2 },
  { id: 'sanjose', nombre: 'San José', activo: true, por_defecto: false, puede_baja: false, puede_principal: true,
    puede_borrar: true, usuarios: 0 },
];
let cfgTam = { tambos: TAMBOS, puede_agregar: true }, tamboActual = 'ponderosa', acepta = true, escribe = null;
const preguntas = [], mandados = [];
const confirm = texto => { preguntas.push(texto); return acepta; };
const prompt = texto => { preguntas.push(texto); return escribe; };
const usuMandar = async (ruta, cuerpo) => { mandados.push([ruta, cuerpo]); return { tambos: TAMBOS }; };
const pintarTambosAdmin = () => {}, cargarTambos = async () => {}, tamAviso = () => {};
const el = id => document.getElementById(id);
const apretar = () => el('cfg-baja-btn').al_click();
"""


class ElTamboSeEligeArriba(unittest.TestCase):
    def test_hay_un_solo_selector_de_tambo(self):
        self.assertNotIn("cfg-sel-tambo", _plantilla())

    def test_en_configuracion_esta_la_baja_del_tambo_elegido(self):
        html = _plantilla()
        desde = html.index('id="config-general-card"')
        tarjeta = html[desde:html.index("</section>", desde)]
        for boton in ("cfg-baja-btn", "cfg-principal-btn", "cfg-borrar-btn"):
            self.assertIn(f'id="{boton}"', tarjeta)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class DarDeBajaDesdeConfiguracion(unittest.TestCase):
    def correr(self, pasos):
        html = _plantilla()
        codigo = html[html.index("function pintarBajaDelTambo()"):html.index("document.getElementById('cfg-tam-tabla').addEventListener")]
        programa = (f"(async () => {{\n{BAJA}\n{codigo}\n"
                    f"process.stdout.write(JSON.stringify(await (async () => {{ {pasos} }})()));\n}})();")
        r = subprocess.run([NODE, "-e", programa], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        return json.loads(r.stdout)

    def test_el_boton_queda_a_la_vista_y_cuando_no_se_puede_dice_por_que(self):
        principal, otro, unico = self.correr("""
            return ['ponderosa', 'lamartina', 'sanjose'].map(id => {
              tamboActual = id; pintarBajaDelTambo();
              return [el('cfg-baja-btn').disabled, el('cfg-baja-motivo').textContent];
            });
        """)
        self.assertTrue(principal[0])
        self.assertIn("tambo principal", principal[1])
        self.assertFalse(otro[0])
        self.assertIn("se puede reactivar", otro[1])
        self.assertTrue(unico[0])
        self.assertIn("único tambo", unico[1])

    def test_da_de_baja_el_elegido_arriba_y_solo_si_se_confirma(self):
        r = self.correr("""
            await apretar();                                   // el principal: no pregunta ni manda
            const conElPrincipal = [preguntas.length, mandados.length];
            tamboActual = 'lamartina'; acepta = false; await apretar();
            const diciendoQueNo = [preguntas.length, mandados.length];
            acepta = true; await apretar();
            return { conElPrincipal, diciendoQueNo, mandados, aviso: el('cfg-baja-estado').textContent };
        """)
        self.assertEqual(r["conElPrincipal"], [0, 0])
        self.assertEqual(r["diciendoQueNo"], [1, 0])
        self.assertEqual(r["mandados"], [["/api/tambos/baja", {"tambo": "lamartina"}]])
        self.assertIn("«La Martina» quedó de baja", r["aviso"])

    def test_principal_y_borrado_son_del_superadministrador(self):
        ver = """
            return ['ponderosa', 'lamartina'].map(id => {
              tamboActual = id; pintarBajaDelTambo();
              return { principal: !el('cfg-principal-btn').hidden, borrar: !el('cfg-borrar-btn').hidden,
                       apagado: el('cfg-borrar-btn').disabled, motivo: el('cfg-borrar-motivo').textContent };
            });
        """
        principal, otro = self.correr(ver)
        self.assertEqual((principal["principal"], principal["borrar"], principal["apagado"]), (False, True, True))
        self.assertIn("antes hacé principal a otro", principal["motivo"])      # a la vista, y dice por qué
        self.assertEqual((otro["principal"], otro["borrar"], otro["apagado"]), (True, True, False))
        for r in self.correr("cfgTam = { tambos: TAMBOS.map(t => ({ ...t, puede_principal: false, puede_borrar: false })), "
                             "puede_agregar: false };\n" + ver):
            self.assertEqual((r["principal"], r["borrar"], r["motivo"]), (False, False, ""))

    def test_borrar_pide_escribir_el_nombre_y_principal_confirmar(self):
        r = self.correr("""
            const borrar = () => el('cfg-borrar-btn').al_click(), principal = () => el('cfg-principal-btn').al_click();
            await borrar(); await principal();                 // el principal: ni se pregunta
            const conElPrincipal = [preguntas.length, mandados.length];
            tamboActual = 'lamartina'; acepta = false;
            await borrar(); await principal();                 // «cancelar» en los dos
            const cancelando = [preguntas.length, mandados.length];
            escribe = 'La Martina'; acepta = true;
            await borrar(); await principal();
            return { conElPrincipal, cancelando, mandados, pregunta: preguntas[0], aviso: el('cfg-baja-estado').textContent };
        """)
        self.assertEqual(r["conElPrincipal"], [0, 0])
        self.assertEqual(r["cancelando"], [2, 0])
        self.assertEqual(r["mandados"], [["/api/tambos/borrar", {"tambo": "lamartina", "nombre": "La Martina"}],
                                         ["/api/tambos/principal", {"tambo": "lamartina"}]])
        self.assertIn("No se puede deshacer", r["pregunta"])
        self.assertIn("Usuarios que lo tienen asignado y dejan de verlo: 2", r["pregunta"])
        self.assertIn("es ahora el tambo principal", r["aviso"])


if __name__ == "__main__":
    unittest.main()
