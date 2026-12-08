"""⚙ Configuración › Ordeño en vivo: la pantalla de los criterios de «Unidades con fallas».

Pedido del martes 08/12/2026: «el criterios de medicion de una unidad con falla debe parametrizarce en configuracion en una
nueva seccion "Ordeño en Vivo"». Lo que se guarda y cómo se usa está probado en test_unidades_config y test_rotativa_unidades;
acá, la pantalla: el JavaScript REAL de templates/index.html con Node, sobre un DOM y un servidor de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ordeno_vivo_config -v
"""
import json
import os
import re
import subprocess
import unittest

from tests.test_rotativa_tablets_js import NODE

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pagina() -> str:
    with open(os.path.join(RAIZ, "templates", "index.html"), encoding="utf-8") as f:
        return f.read()


# Los <input> que la pantalla arma como texto quedan accesibles, con su valor, como en un navegador.
MUNDO = r"""
const escHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const els = {}, armados = {};
function campo(etiqueta) {
  const atributos = {};
  for (const m of etiqueta.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) atributos[m[1]] = m[2] ?? '';
  const dataset = {};
  Object.entries(atributos).forEach(([k, v]) => { if (k.startsWith('data-')) dataset[k.slice(5)] = v; });
  return { atributos, dataset, id: atributos.id, value: atributos.value || '', checked: 'checked' in atributos };
}
function elemento(id) {
  let html = '';
  return { id, value: '', textContent: '', placeholder: '', disabled: false, oyentes: {},
    addEventListener(tipo, fn) { this.oyentes[tipo] = fn; },
    get innerHTML() { return html; },
    set innerHTML(v) {
      html = v;
      (armados[id] || []).forEach(c => { if (c.id) delete els[c.id]; });
      armados[id] = [...v.matchAll(/<input\s[^>]*>/g)].map(m => campo(m[0].slice(6)));
      armados[id].forEach(c => { if (c.id) els[c.id] = c; });
    } };
}
const campos = () => Object.values(armados).flat();
const document = {
  getElementById: id => els[id] || (/^(ov-min|ov-compartidas)$/.test(id) ? null : (els[id] = elemento(id))),
  querySelector: () => null,
  querySelectorAll: sel => {
    const atributo = sel.match(/\[(data-[\w-]+)\]$/);
    if (atributo) return campos().filter(c => atributo[1] in c.atributos);
    return [document.getElementById('ov-dias'), document.getElementById('ov-corte'),
            ...campos().filter(c => c.atributos.type === 'text')];
  },
};
const window = { scrollTo() {} };
function irAPagina() {}
let tamboActual = 'ponderosa', rotUnidadesPedidasEl = 99;
const tambosInfo = { ponderosa: { nombre: 'La Ponderosa' } };
const paginasCargadas = new Set(['tareas', 'ordeno']);
const pedidos = [], cola = [];
async function pedirJSON(url, opciones) {
  pedidos.push({ url, cuerpo: opciones ? JSON.parse(opciones.body) : null });
  const r = cola.shift();
  if (!r) throw new Error('Sin conexión con el servidor.');
  return r;
}
const asentar = async () => { for (let i = 0; i < 20; i++) await null; };
const tocar = async id => { await els[id].oyentes.click(); await asentar(); };
const escribir = (atributo, clave, texto) => {
  campos().find(c => c.atributos['data-' + atributo] === clave).value = texto;
};
"""


def respuesta(sala="rotativa", guardado=None, compartidas=True):
    """Como contesta GET /api/rutina/unidades/config."""
    return {"sala": sala, "problema": None, "lados": 2, "por_lado": 30,
            "config": {"guardado": guardado or {}, "compartidas": compartidas},
            "factores": [{"clave": "bloqueos", "nombre": "Bloqueos", "peso": 20, "medidas": ["bloqueos"]},
                         {"clave": "flujo", "nombre": "Flujo", "peso": 20, "medidas": ["flujo_medio"]}],
            "medidas": {"bloqueos": {"nombre": "Bloqueos", "unidad": "%", "piso": 3},
                        "flujo_medio": {"nombre": "Flujo medio", "unidad": "kg/min", "piso": 0.15}},
            "min_ordenos_fabrica": 50,
            "limites": [{"medida": "deslizamientos", "nombre": "Deslizamientos", "fabrica": 15},
                        {"medida": "bloqueos", "nombre": "Bloqueos", "fabrica": 6},
                        {"medida": "patadas", "nombre": "Patadas", "fabrica": 0}],
            "puntaje_corte_fabrica": 100, "dias_fabrica": 2, "dias_rango": [2, 14], "min_sucesos": 3, "min_datos": 20}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaPantalla(unittest.TestCase):
    def correr(self, pasos, *respuestas):
        html = pagina()
        bloque = html[html.index("// ⚙ Configuración › Ordeño en vivo:"):
                      html.index("// Las tarjetas de Configuración se cargan todas de una")]
        codigo = "\n".join([MUNDO, f"cola.push(...{json.dumps(list(respuestas))});", bloque,
                            "(async () => {\nawait cargarOrdenoVivo();\n" + pasos + "\n})();"])
        r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_muestra_lo_guardado_con_coma_y_lo_de_fabrica_de_fondo(self):
        r = self.correr(
            "const c = campos().filter(x => 'data-limite' in x.atributos);\n"
            "console.log(JSON.stringify({ pedido: pedidos[0].url, tambo: els['ov-tambo'].textContent,\n"
            "  limites: c.map(x => [x.dataset.limite, x.value, x.atributos.placeholder]),\n"
            "  dias: [els['ov-dias'].value, els['ov-dias'].placeholder], corte: els['ov-corte'].value,\n"
            "  ayuda: els['ov-limites-ayuda'].textContent, listo: !els['ov-guardar'].disabled }));",
            respuesta(guardado={"limites": {"deslizamientos": 7.5}, "dias_vivo": 7, "puntaje_corte": 0}))
        self.assertEqual(r["pedido"], "/api/rutina/unidades/config?tambo=ponderosa")
        self.assertEqual(r["tambo"], "La Ponderosa · sala rotativa")
        self.assertEqual(r["limites"], [["deslizamientos", "7,5", "15"], ["bloqueos", "", "6"], ["patadas", "", "0"]])
        self.assertEqual((r["dias"], r["corte"], r["listo"]), (["7", 2], "0", True))
        self.assertIn("al menos 3 veces, con 20 ordeños o más", r["ayuda"])

    def test_manda_lo_escrito_con_coma_o_punto_y_lo_vacio_no(self):
        r = self.correr(
            "escribir('limite', 'deslizamientos', ' 7,5 '); escribir('limite', 'bloqueos', '0');\n"
            "escribir('tolerancia', 'flujo_medio', '0,2'); els['ov-corte'].value = '80';\n"
            "console.log(JSON.stringify(cuerpoOrdenoVivo()));", respuesta())
        self.assertEqual(r, {"cambios": {"dias_vivo": "", "puntaje_corte": "80", "pesos": {}, "min_ordenos": "",
                                         "limites": {"deslizamientos": "7.5", "bloqueos": "0"},
                                         "tolerancias": {"flujo_medio": "0.2"}}})

    def test_en_la_espina_tambien_manda_si_los_lados_comparten_unidades(self):
        r = self.correr("els['ov-compartidas'].checked = false; console.log(JSON.stringify(cuerpoOrdenoVivo().cambios));",
                        respuesta(sala="convencional"))
        self.assertIs(r["compartidas"], False)

    def test_guardar_lo_manda_y_las_otras_pantallas_lo_vuelven_a_pedir(self):
        r = self.correr(
            "escribir('limite', 'bloqueos', '9'); await tocar('ov-guardar');\n"
            "console.log(JSON.stringify({ pedido: pedidos[1], estado: els['ov-estado'].textContent,\n"
            "  rueda: rotUnidadesPedidasEl, paginas: [...paginasCargadas] }));",
            respuesta(), {"config": {"guardado": {"limites": {"bloqueos": 9}}, "compartidas": True}})
        self.assertEqual(r["pedido"]["url"], "/api/rutina/unidades/config?tambo=ponderosa")
        self.assertEqual(r["pedido"]["cuerpo"]["cambios"]["limites"], {"bloqueos": "9"})
        self.assertEqual((r["estado"], r["rueda"], r["paginas"]), ("Guardado.", 0, ["ordeno"]))

    def test_con_otro_tambo_elegido_no_guarda_lo_que_esta_a_la_vista(self):
        r = self.correr("tamboActual = 'lamartina_local'; await tocar('ov-guardar');\n"
                        "console.log(JSON.stringify(pedidos.length));", respuesta())
        self.assertEqual(r, 1)

    def test_lo_de_fabrica_vacia_todo_y_avisa_que_falta_guardar(self):
        r = self.correr(
            "await tocar('ov-fabrica');\n"
            "console.log(JSON.stringify({ cambios: cuerpoOrdenoVivo().cambios, estado: els['ov-estado'].textContent }));",
            respuesta(sala="convencional", compartidas=False,
                      guardado={"limites": {"bloqueos": 9}, "dias_vivo": 7, "min_ordenos": 80, "compartidas": False}))
        self.assertEqual(r["cambios"], {"dias_vivo": "", "puntaje_corte": "", "limites": {}, "pesos": {}, "tolerancias": {},
                                        "min_ordenos": "", "compartidas": True})
        self.assertIn("falta «Guardar criterios»", r["estado"])

    def test_si_no_se_puede_leer_lo_dice_y_no_deja_guardar(self):
        r = self.correr("console.log(JSON.stringify({ estado: els['ov-estado'].textContent,"
                        " guardar: els['ov-guardar'].disabled }));")
        self.assertEqual(r, {"estado": "Error: Sin conexión con el servidor.", "guardar": True})


class LaPagina(unittest.TestCase):
    def test_tiene_la_pestania_y_el_atajo_que_usa_la_pestania_unidades(self):
        html = pagina()
        self.assertIn('data-tab="ordeno_vivo"', html)
        self.assertIn('id="config-ordeno-vivo-card"', html)
        self.assertIn("window.irACriteriosOrdeno = irACriteriosOrdeno;", html)
        self.assertRegex(html, re.compile(r"function cargarConfiguracion\(\)[\s\S]{0,4000}?cargarOrdenoVivo\(\)"))


if __name__ == "__main__":
    unittest.main()
