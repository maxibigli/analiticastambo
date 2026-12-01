"""La pantalla del gráfico «Entrega de comida contra producción» (Alimentación › Tablero del mixer), 01/12/2026.

  * arranca en un rodeo que tenga leche al lado (el primero de la lista era uno sin grupo asignado y el gráfico parecía roto);
  * un error que no trae motivo dice al menos con qué código llegó;
  * las pestañas pasan a otro renglón en pantallas angostas en vez de encimarse.

El JavaScript REAL de `templates/index.html` se ejecuta con Node sobre un DOM de mentira. Cómo se ven las pestañas se mira en
el navegador.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_entrega_pantalla -v
"""
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)


def leer(*partes) -> str:
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


def funcion(cabecera: str) -> str:
    """Una función de `index.html`, desde su cabecera hasta la llave que la cierra al comienzo de un renglón."""
    html = leer("templates", "index.html")
    i = html.index(cabecera)
    return html[i:html.index("\n}\n", i) + 3]


def correr(codigo: str):
    r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


DIA = ("{fecha: '2026-11-16', leche_vaca: 48, vacas: 400, cumplimiento: 100, kg_real: 10, kg_teorico: 10, primera: 400,"
       " atraso: 0, alertas: 0}")
RODEOS = ("[{rodeo: 'R9 ENFERMERIA', con_leche: false, dias: [" + DIA + "]}, {rodeo: 'RODEO 1', con_leche: true, dias: [" + DIA + "]},"
          " {rodeo: 'RODEO 2', con_leche: true, dias: [" + DIA + "]}]")

# Un DOM de mentira: el selector se comporta como un <select> (al rellenarlo queda elegida la primera opción, y solo acepta
# valores que estén en la lista).
PANTALLA = r"""
const els = {};
const el = id => els[id] || (els[id] = { innerHTML: '', textContent: '', value: '' });
els['ev-rodeo'] = { ops: [], v: '', set innerHTML(h) { this.ops = [...h.matchAll(/value="([^"]*)"/g)].map(m => m[1]); this.v = this.ops[0] || ''; },
  get value() { return this.v; }, set value(x) { if (this.ops.includes(x)) this.v = x; } };
const document = { getElementById: el };
const escHtml = s => String(s), fmt = x => String(x), css = () => '#000', opDia = x => x, opHora = x => String(x);
const SERIES = ['a', 'b', 'c', 'd', 'e'], EV_ATRASO_MIN = 60;
let evDatos = null, chartEv = null;
const dibujar = () => ({ destroy() {} }), tablaInteractiva = () => {};
"""


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestRodeoInicial(unittest.TestCase):
    def pintar(self, pasos: str):
        codigo = (PANTALLA + funcion("function pintarEntregaVsProduccion()") + "const rodeos = " + RODEOS + ";\n"
                  "const datos = r => ({ disponible: true, rodeos: r, avisos: [], ventana: { desde: '2026-11-16', hasta: '2026-11-30' } });\n"
                  "const ver = () => ({ rodeo: els['ev-rodeo'].value, info: els['ev-info'].textContent });\n" + pasos)
        return correr(codigo)

    def test_arranca_en_el_primer_rodeo_con_leche(self):
        s = self.pintar("evDatos = datos(rodeos); pintarEntregaVsProduccion(); console.log(JSON.stringify(ver()));")
        self.assertEqual(s["rodeo"], "RODEO 1")
        self.assertNotIn("no tiene un grupo", s["info"])

    def test_respeta_lo_que_se_eligio_aunque_no_tenga_leche(self):
        s = self.pintar("evDatos = datos(rodeos); pintarEntregaVsProduccion();\n"
                        "els['ev-rodeo'].value = 'R9 ENFERMERIA'; pintarEntregaVsProduccion(); const a = ver();\n"
                        "pintarEntregaVsProduccion(); console.log(JSON.stringify([a, ver()]));")
        self.assertEqual([x["rodeo"] for x in s], ["R9 ENFERMERIA", "R9 ENFERMERIA"])
        self.assertIn("no tiene un grupo", s[1]["info"])

    def test_si_ninguno_tiene_leche_muestra_el_primero(self):
        s = self.pintar("evDatos = datos([rodeos[0]]); pintarEntregaVsProduccion(); console.log(JSON.stringify(ver()));")
        self.assertEqual(s["rodeo"], "R9 ENFERMERIA")

    def test_sin_entregas_lo_dice(self):
        s = self.pintar("evDatos = datos([]); pintarEntregaVsProduccion(); console.log(JSON.stringify(ver()));")
        self.assertEqual(s, {"rodeo": "", "info": "Sin entregas en el período."})


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestErrorSinMotivo(unittest.TestCase):
    def test_dice_con_que_codigo_llego_y_respeta_el_motivo_cuando_lo_hay(self):
        codigo = ("const PROCESOS = new Map(); let procesoSeq = 0, respuesta; const nombreProceso = u => u, pintarProcesos = () => {};\n"
                  "const fetch = async () => respuesta;\n" + funcion("async function pedirJSON(") +
                  "const pagina = s => ({ status: s, ok: false, statusText: '', json: async () => { throw new SyntaxError('no es JSON'); } });\n"
                  "(async () => { const salida = [];\n"
                  "  for (const r of [pagina(524), pagina(500), { status: 503, ok: false, json: async () => ({ error: 'El mixer no contestó.' }) }]) {\n"
                  "    respuesta = r; try { await pedirJSON('/api/x'); salida.push('sin error'); } catch (e) { salida.push(e.message); } }\n"
                  "  console.log(JSON.stringify(salida)); })();")
        self.assertEqual(correr(codigo), ["Respuesta inválida del servidor (código 524)",
                                          "Respuesta inválida del servidor (código 500)", "El mixer no contestó."])


class TestPestanasAngostas(unittest.TestCase):
    def regla(self, selector: str) -> str:
        css = leer("static", "css", "lactia-components.css")
        return re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css).group(1)

    def test_las_pestanas_pasan_a_otro_renglon_y_cada_rotulo_va_en_uno(self):
        self.assertRegex(self.regla(".lac-segment"), r"flex-wrap:\s*wrap")
        self.assertRegex(self.regla(".lac-segment"), r"max-width:\s*100%")
        self.assertRegex(self.regla(".lac-segment__item"), r"white-space:\s*nowrap")


if __name__ == "__main__":
    unittest.main()
