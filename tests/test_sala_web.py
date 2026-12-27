# -*- coding: utf-8 -*-
"""La sala convencional en la web: la página «Sala en vivo», el menú según el tipo de sala del tambo y su refresco.

Pedido del martes 08/12/2026: «haceme un trabajo como el de rotativas, pero para este tipo sala, ademas cuando el tambo es
convencional en el menu principal muestre la opcion de sala en vivo y no se vea la de rotativa u viceversa».

El JavaScript REAL de la página se ejecuta con Node, sin base de DelPro.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_sala_web -v
"""
import pagina_web
import json
import os
import re
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser

from tests.test_rotativa_tablets import Base, _funcion
from tests.test_rotativa_tablets_js import MUNDO, historico
from tests import test_sala_dibujo          # el módulo y no la clase: importar la clase repetiría sus pruebas
from tests.test_sala_dibujo import FORMATO, NODE, grilla, leer, panel, vaca

PARTES = test_sala_dibujo.LaPantallaEnVivo.PARTES


def correr_node(codigo: list) -> dict:
    r = subprocess.run([NODE, "-"], input="\n".join(codigo), capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


class _Arbol(HTMLParser):
    """De cada elemento con id, los atributos de todo lo que lo contiene."""

    VACIOS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self, html):
        super().__init__()
        self.pila, self.por_id = [], {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self._anotar(attrs)
        if tag not in self.VACIOS:
            self.pila.append((tag, dict(attrs)))

    def handle_startendtag(self, tag, attrs):
        self._anotar(attrs)

    def _anotar(self, attrs):
        ident = dict(attrs).get("id")
        if ident:
            self.por_id.setdefault(ident, []).append([a for _, a in self.pila])

    def handle_endtag(self, tag):
        for i in range(len(self.pila) - 1, -1, -1):
            if self.pila[i][0] == tag:
                del self.pila[i:]
                return


class LaPagina(Base):
    def pagina(self):
        return pagina_web.unir(self.jefe().get("/").get_data(as_text=True))

    def test_tiene_los_lugares_que_llena_el_dibujo_compartido(self):
        arbol = _Arbol(self.pagina())
        for ident in (*PARTES, "sala-badge", "sala-info", "sala-vista-grafica", "sala-vista-tabla", "sala-vivo",
                      "sala-config-toggle", "sala-refrescar", "sala-config", "sala-grafica-wrap", "sala-tabla-wrap", "sala-tabla"):
            with self.subTest(ident=ident):
                self.assertEqual(len(arbol.por_id.get(ident, [])), 1)
                self.assertIn("page-sala_cms", [a.get("id") for a in arbol.por_id[ident][0]])

    def test_la_ficha_de_la_vaca_no_queda_dentro_de_una_pagina_oculta(self):
        # La abren la rotativa y la sala: si queda dentro de la página de una, en la otra no se ve.
        ancestros = _Arbol(self.pagina()).por_id["hv-fondo"][0]
        self.assertEqual([a for a in ancestros if "page" in (a.get("class") or "").split()], [])

    def test_se_llama_sala_en_vivo_y_ya_no_dice_que_no_se_registra_el_no_ordenar(self):
        pagina = self.pagina()
        self.assertRegex(pagina, r'data-pagina="sala_cms">.*?<span>Sala en vivo</span></button>')
        self.assertRegex(pagina, r'data-pagina="ordeno">.*?<span>Ordeño en vivo</span></button>')
        self.assertNotIn("Sala CMS</span>", pagina)
        self.assertNotIn("Lo que este módulo NO tiene", pagina)

    def test_carga_el_estilo_y_el_dibujo_de_la_sala_antes_de_usarlos(self):
        pagina = self.pagina()
        self.assertIn('href="/static/css/sala.css', pagina)
        rueda, unidades, sala, principal = (pagina.index(t) for t in (
            "js/rotativa_dibujo.js", "js/unidades_dibujo.js", "js/sala_dibujo.js", "function renderRotativa("))
        self.assertLess(rueda, sala)
        self.assertLess(unidades, sala)                     # sala_dibujo.js usa las tarjetas de las unidades
        self.assertLess(sala, principal)

    @unittest.skipUnless(NODE, "hace falta node para compilar el JavaScript de la pantalla")
    def test_no_vuelve_a_declarar_nada_del_dibujo_y_todo_junto_compila(self):
        pagina = self.pagina()
        propios = re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", pagina, re.S)
        principal = next(m.group(1) for m in propios if "function renderRotativa(" in m.group(1))
        declaracion = r"^(?:async )?(?:function|const|let|var|class) "
        nombres = [n for archivo in ("unidades_dibujo.js", "sala_dibujo.js")
                   for n in re.findall(declaracion + r"(\w+)", leer("static", "js", archivo), re.M)]
        self.assertIn("pintarSalaEnVivo", nombres)
        self.assertIn("htmlUnidades", nombres)
        self.assertEqual([n for n in nombres if re.search(declaracion + rf"{n}\b", principal, re.M)], [])
        junto = "\n".join([leer("static", "js", f"{n}.js")
                           for n in ("rotativa_dibujo", "unidades_dibujo", "sala_dibujo", "historial_vaca")] + [principal])
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "pagina.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(junto)
            r = subprocess.run([NODE, "--check", ruta], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_un_pedido_de_la_sala_en_una_rotativa_manda_a_la_pantalla_que_corresponde(self):
        r = self.jefe().get("/api/sala?tambo=ponderosa")        # en estas pruebas todos los tambos son rotativas
        self.assertEqual(r.status_code, 409)
        self.assertIn("«Sala en vivo»", r.get_json()["error"])


# --- El menú, según el tipo de sala ------------------------------------------------------------------------------------
# Corre una función de la página sin traer la página entera: lo que no se le da no hace nada.
SOLA = r"""
function suelta(codigo, base) {
  const nada = () => {};
  const env = new Proxy(base, {
    has: (t, k) => typeof k === 'string' && (k in t || !(k in globalThis)),
    get: (t, k) => k in t ? t[k] : (typeof k === 'symbol' ? undefined : nada),
  });
  return new Function('env', 'with (env) { return (' + codigo + '\n); }')(env);
}
const TAMBOS = { ponderosa: { id: 'ponderosa', sala: 'rotativa' }, lamartina: { id: 'lamartina', sala: 'convencional' } };
"""


def del_menu() -> list:
    web = pagina_web.fuente()
    mapa = re.search(r"^const PAGINAS_DE_ORDENO = .*;$", web, re.M).group(0)
    funciones = {n: _funcion(web, f"function {n}(") for n in ("paginaDeLaSala", "aplicarMenuDeSala")}
    return [SOLA, mapa,
            "function conMenu(base) { base.PAGINAS_DE_ORDENO = PAGINAS_DE_ORDENO;\n" + "\n".join(
                f"  base.{n} = suelta({json.dumps(c)}, base);" for n, c in funciones.items()) + "\n  return base; }"]


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElMenuSegunLaSala(unittest.TestCase):
    def test_se_ve_solo_la_pantalla_en_vivo_de_la_sala_del_tambo(self):
        r = correr_node(del_menu() + [r"""
const botones = { ordeno: { hidden: false }, sala_cms: { hidden: false } };
const base = conMenu({ tambosInfo: TAMBOS, tamboActual: '',
  document: { querySelector: s => botones[(/data-pagina="(\w+)"/.exec(s) || [])[1]] || null } });
const salida = {};
for (const t of ['ponderosa', 'lamartina', 'raro', '']) {
  base.tamboActual = t; base.aplicarMenuDeSala();
  salida[t] = [botones.ordeno.hidden, botones.sala_cms.hidden,
    base.paginaDeLaSala('ordeno'), base.paginaDeLaSala('sala_cms'), base.paginaDeLaSala('rutina')];
}
console.log(JSON.stringify(salida));
"""])
        self.assertEqual(r["ponderosa"], [False, True, "ordeno", "ordeno", "rutina"])
        self.assertEqual(r["lamartina"], [True, False, "sala_cms", "sala_cms", "rutina"])
        # Sin saber de qué tipo es (no llegó la lista de tambos), se ven las dos y no se redirige nada.
        for t in ("raro", ""):
            self.assertEqual(r[t], [False, False, "ordeno", "sala_cms", "rutina"], t)

    def test_la_regla_que_oculta_el_boton_gana_sobre_la_que_lo_dibuja(self):
        web = pagina_web.fuente()
        self.assertGreater(web.index(".nav-item[hidden] { display: none; }"), web.index("  .nav-item {"))

    def ir(self, tambo, pedidas, paginas=("dashboard", "ordeno", "sala_cms", "rutina")):
        web = pagina_web.fuente()
        return correr_node(del_menu() + [f"""
const hechos = [];
const els = {{}};
const base = conMenu({{ tambosInfo: TAMBOS, tamboActual: {json.dumps(tambo)}, PAGINAS: {json.dumps(list(paginas))}, PAGINAS_MUDADAS: {{}},
  paginaActual: null, paginasCargadas: new Set(), location: {{ hash: '' }}, history: {{ replaceState() {{}} }}, saludTabActual: '',
  document: {{ getElementById: id => els[id] || (els[id] = {{ hidden: false }}), querySelectorAll: () => [], querySelector: () => null }},
  reprogramarRefrescoSala: () => hechos.push('refresca sala'), pararRefrescoSala: () => hechos.push('para sala'),
  reprogramarRefrescoOrdeno: () => hechos.push('refresca rotativa') }});
const irAPagina = suelta({json.dumps(_funcion(web, "function irAPagina("))}, base);
const salida = [];
for (const p of {json.dumps(list(pedidas))}) {{ hechos.length = 0; base.paginaActual = null; irAPagina(p); salida.push([base.paginaActual, [...hechos]]); }}
console.log(JSON.stringify(salida));
"""])

    def test_ir_a_la_pantalla_de_la_otra_sala_lleva_a_la_del_tambo(self):
        self.assertEqual(self.ir("lamartina", ["ordeno", "sala_cms", "rutina"]),
                         [["sala_cms", ["refresca sala"]], ["sala_cms", ["refresca sala"]], ["rutina", ["para sala"]]])
        self.assertEqual(self.ir("ponderosa", ["sala_cms"]), [["ordeno", ["refresca rotativa", "para sala"]]])

    def test_a_un_operario_de_una_sala_convencional_se_le_abre_su_sala(self):
        # Su primera página es «ordeno»: sin dirección, o con una que no puede ver, tiene que caer en la sala del tambo.
        r = self.ir("lamartina", ["", "configuracion"], paginas=("ordeno", "sala_cms", "rutina"))
        self.assertEqual([pagina for pagina, _ in r], ["sala_cms", "sala_cms"])

    def cambiar_de_tambo(self, pagina, de, a):
        web = pagina_web.fuente()
        return correr_node(del_menu() + [f"""
const hechos = [];
const botones = {{ ordeno: {{ hidden: false }}, sala_cms: {{ hidden: false }} }};
const els = {{ 'sel-tambo': {{ value: '', innerHTML: '' }} }};
const base = conMenu({{ tambosInfo: {{}}, tamboActual: '', ULTIMO_TAMBO_KEY: 'k', paginaActual: {json.dumps(pagina)},
  localStorage: {{ getItem: () => {json.dumps(de)}, setItem() {{}} }}, paginasCargadas: new Set(), olvidarRutina() {{}},
  pedirJSON: async () => ({{ tambos: Object.values(TAMBOS), default: 'ponderosa' }}),
  document: {{ getElementById: id => els[id] || (els[id] = {{ hidden: false }}), querySelector: s => botones[(/data-pagina="(\\w+)"/.exec(s) || [])[1]] || null }},
  irAPagina: p => hechos.push('ir a ' + p), cargarDatosDePagina: p => hechos.push('cargar ' + p), limpiarSala: () => hechos.push('limpiar sala'), olvidarFicha() {{}}, olvidarConsultas() {{}}, olvidarRepro() {{}}, olvidarProduccion() {{}} }});
const cargarTambos = suelta({json.dumps(_funcion(web, "async function cargarTambos("))}, base);
(async () => {{
  await cargarTambos();
  const antes = [botones.ordeno.hidden, botones.sala_cms.hidden];
  els['sel-tambo'].value = {json.dumps(a)};
  els['sel-tambo'].onchange();
  console.log(JSON.stringify({{ antes, despues: [botones.ordeno.hidden, botones.sala_cms.hidden], hechos }}));
}})();
"""])

    def test_al_cambiar_de_tambo_cambia_el_menu_y_se_pasa_a_la_pantalla_de_esa_sala(self):
        r = self.cambiar_de_tambo("ordeno", "ponderosa", "lamartina")
        self.assertEqual((r["antes"], r["despues"]), ([False, True], [True, False]))
        self.assertEqual(r["hechos"], ["limpiar sala", "ir a ordeno"])         # irAPagina la traduce y la carga
        r = self.cambiar_de_tambo("dashboard", "ponderosa", "lamartina")
        self.assertEqual(r["hechos"], ["limpiar sala", "cargar dashboard"])


# --- La página «Sala en vivo» ------------------------------------------------------------------------------------------
def seccion_sala() -> str:
    web = pagina_web.fuente()
    inicio = web.index("// Sala en vivo (sala convencional")
    return web[inicio:web.index("function cargarDatosDePagina(", inicio)]


# Lo que pone el resto de la página y usa la sección.
PAGINA = r"""
let tamboActual = 'lamartina_local', paginaActual = 'sala_cms', ordenoData = null, procesoSeq = 0;
const PROCESOS = new Map(), nombreProceso = u => u, pintarProcesos = () => {};
const css = v => v, hoyISO = () => '2026-12-08', menosDias = f => f, fmtDec = v => String(v);
const tablas = [];
const tablaInteractiva = (id, cols, filas) => tablas.push({ id, cols, filas });
document.getElementById('sala-vivo').checked = true;
"""


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElRefrescoDeLaSala(unittest.TestCase):
    def correr(self, respuestas, pasos):
        web = pagina_web.fuente()
        return correr_node([MUNDO, FORMATO, PAGINA, _funcion(web, "async function pedirJSON("),
                            leer("static", "js", "rotativa_dibujo.js"), leer("static", "js", "unidades_dibujo.js"),
                            leer("static", "js", "sala_dibujo.js"), leer("static", "js", "historial_vaca.js"), seccion_sala(),
                            f"colaRespuestas.push(...{json.dumps(respuestas)});",
                            "const cargar = async () => { cargarSala(); await asentar(); await asentar(); };",
                            "const tocarPestania = tab => els['sala-pestanias'].oyentes.click("
                            "{ target: { closest: s => s === '[data-tab]' ? { dataset: { tab } } : null } });",
                            "(async () => {\n" + pasos + "\n})();"])

    @staticmethod
    def bien(d=None, p=None):
        return [{"status": 200, "cuerpo": d or grilla([vaca(1, 111)])}, {"status": 200, "cuerpo": p or panel()}]

    VER = ("console.log(JSON.stringify({ pedidos, grafica: html('sala-grafica'), cifras: html('sala-cifras'),"
           " lista: html('sala-lista'), avisos: html('sala-avisos'), badge: texto('sala-badge'), info: texto('sala-info'),"
           " quedan: pendientes() }));")

    def test_pide_la_sala_y_el_panel_del_tambo_y_los_pinta(self):
        r = self.correr(self.bien(), "await cargar();\n" + self.VER)
        self.assertEqual(r["pedidos"], ["/api/sala?tambo=lamartina_local&modo=vivo", "/api/sala/panel?tambo=lamartina_local"])
        self.assertIn(">111<", r["grafica"])
        self.assertIn("947", r["cifras"])
        self.assertEqual(r["badge"], "EN VIVO")
        self.assertIn("recién", r["info"])
        self.assertEqual(r["quedan"], [])

    def test_mientras_la_base_prepara_los_datos_reintenta_a_los_3_segundos(self):
        espera = {"status": 202, "cuerpo": {"calentando": True, "mensaje": "Cargando…"}}
        r = self.correr([espera, espera], "await cargar();\n" + self.VER)
        self.assertEqual(r["quedan"], [3000])
        self.assertEqual(r["badge"], "cargando…")
        self.assertIn("Leyendo", r["grafica"])
        # Si mientras tanto se salió de la página, no se sigue pidiendo.
        r = self.correr([espera, espera], "cargarSala(); paginaActual = 'dashboard'; await asentar(); await asentar();\n" + self.VER)
        self.assertEqual(r["quedan"], [])

    def test_un_error_deja_lo_ultimo_a_la_vista_y_lo_dice(self):
        mal = [{"status": 502, "cuerpo": {"error": "se cayó la base"}},
               {"status": 502, "cuerpo": {"error": "No se pudo leer la base de datos: x"}}]
        r = self.correr(self.bien() + mal, "await cargar(); await cargar();\n" + self.VER)
        self.assertIn(">111<", r["grafica"])
        self.assertIn("947", r["cifras"])
        self.assertEqual(r["badge"], "No disponible")
        self.assertEqual(r["info"], "se cayó la base")
        self.assertIn("No se pudo leer la base de datos: x", r["avisos"])

    def test_la_respuesta_del_tambo_anterior_no_se_pinta(self):
        lentas = [dict(x, retener=True) for x in self.bien()]
        r = self.correr(lentas, "cargarSala(); await asentar(); tamboActual = 'san_jose'; await soltar(); await asentar();\n"
                        + self.VER)
        self.assertNotIn(">111<", r["grafica"])

    def test_queda_un_solo_ciclo_de_refresco_aunque_se_reprograme_a_mitad_de_un_pedido(self):
        lentas = [dict(x, retener=True) for x in self.bien()]
        r = self.correr(lentas, "reprogramarRefrescoSala(); await disparar(); reprogramarRefrescoSala();"
                                " await soltar(); await asentar();\n" + self.VER)
        self.assertEqual(r["quedan"], [8000])
        r = self.correr(self.bien(), "reprogramarRefrescoSala(); await disparar(); await asentar();\n" + self.VER)
        self.assertEqual(r["quedan"], [8000])
        r = self.correr([], "reprogramarRefrescoSala(); pararRefrescoSala();\n" + self.VER)
        self.assertEqual(r["quedan"], [])

    def test_las_pestanias_cambian_la_lista(self):
        r = self.correr(self.bien(), "await cargar(); tocarPestania('lerdas');\n" + self.VER)
        self.assertIn("RP 999", r["lista"])

    def test_tocar_un_puesto_abre_la_ficha_de_la_vaca_que_se_ve(self):
        # En el último ordeño completo hay dos vacas en el puesto 1: se ve (y se abre) la última.
        d = grilla([vaca(1, 111, bloque=1), vaca(1, 333, bloque=2)], modo="sesion", en_vivo=False)
        r = self.correr(self.bien(d=d) + [historico()], "await cargar(); await tocar(toque(1, 'sala-grafica'));\n"
                        "console.log(JSON.stringify({ titulo: texto('hv-titulo'), ahora: html('hv-ahora'), badge: texto('sala-badge'),"
                        " pedidos }));")
        self.assertEqual(r["titulo"], "Vaca RP 333 · puesto 1")
        self.assertIn("RP 333", r["ahora"])
        self.assertEqual(r["badge"], "Último ordeño")
        self.assertEqual(r["pedidos"][-1], "/api/animal/historico?rp=333&tambo=lamartina_local")

    def test_una_vaca_de_las_listas_se_abre_aunque_ya_no_este(self):
        r = self.correr(self.bien() + [historico()], "await cargar(); await tocar(toque(1, 'sala-lista'));\n"
                        "console.log(JSON.stringify({ titulo: texto('hv-titulo') }));")
        self.assertEqual(r["titulo"], "Vaca RP 111 · puesto 1")

    def test_la_tabla_nombra_el_rodeo_como_delpro(self):
        r = self.correr(self.bien(), "await cargar(); salaVista = 'tabla'; renderSala();\n"
                        "console.log(JSON.stringify({ tablas }));")
        columnas = {c["clave"]: c["titulo"] for c in r["tablas"][-1]["cols"]}
        self.assertEqual(columnas["grupo_nombre"], "Rodeo")
        self.assertNotIn("grupo", columnas)

    def test_al_cambiar_de_tambo_se_borra_lo_del_anterior(self):
        r = self.correr(self.bien(), "await cargar(); limpiarSala();\n" + self.VER)
        self.assertIn("Leyendo", r["grafica"])
        self.assertIn("Leyendo", r["cifras"])
        self.assertEqual(r["badge"], "—")
        self.assertEqual(r["info"], "")


if __name__ == "__main__":
    unittest.main()
