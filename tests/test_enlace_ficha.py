# -*- coding: utf-8 -*-
"""Tocar el número de una vaca (RP) en cualquier listado lleva a su ficha.

Pedido del martes 08/12/2026: «quiero que cuando hagamos click en el rp de la vaca de cualqueir listado nos mande a su ficha
animal».

Las pantallas en vivo (rotativa y sala) abren la ventana de la vaca sin dejar el ordeño, con «Ver la ficha completa». Un número
lo puede haber tenido más de un animal: la ficha es de UNO solo, el que sigue en el tambo o, si no, el último que salió.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_enlace_ficha -v
"""
import pagina_web
import json
import re
import sqlite3
import subprocess
import unittest

import ficha_animal
import historial_animal
from tests.test_rotativa_tablets_js import MUNDO, historico
from tests.test_sala_dibujo import FORMATO, NODE, leer
from tests.test_sala_ficha import PAGINA

ENLACE = leer("static", "js", "enlace_ficha.js")
WEB = pagina_web.fuente()


def funcion(html: str, cabecera: str) -> str:
    i = html.index(cabecera)
    return html[i:html.index("\n}\n", i) + 3]


AYUDAS = "".join(funcion(WEB, f"function {n}(") for n in ("valorTarea", "fmtDec"))


def node(*partes) -> dict:
    r = subprocess.run([NODE, "-"], input="\n".join(partes), capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


class ElAnimalDeUnNumero(unittest.TestCase):
    # (OID, número, fecha de salida, borrado)
    ANIMALES = [(1632, 7881, None, None), (1037, 7881, "2026-08-03", None),      # la vaca sigue; un ternero salió después
                (10, 42, None, None), (99, 42, "2026-09-01", None),              # el que sigue tiene el número interno menor
                (1, 500, "2025-01-01", None), (2, 500, "2026-02-01", None),      # ya salieron los dos: el último
                (3, 600, None, 1), (4, 600, "2024-05-05", None),                 # el borrado no cuenta
                (5, 700, None, 1)]

    def cual(self, rp):
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.execute("CREATE TABLE BasicAnimal (OID INTEGER PRIMARY KEY, Number INTEGER, ExitDate TEXT, GCRecord INTEGER)")
        con.executemany("INSERT INTO BasicAnimal VALUES (?, ?, ?, ?)", self.ANIMALES)
        sql = re.sub(r"^\(SELECT TOP 1 (.+)\)$", r"(SELECT \1 LIMIT 1)", ficha_animal.el_animal(rp), flags=re.S)
        return con.execute("SELECT " + sql).fetchone()[0]

    def test_es_el_que_sigue_en_el_tambo_y_si_ninguno_el_ultimo_que_salio(self):
        self.assertEqual([self.cual(rp) for rp in (7881, 42, 500, 600, 700)], [1632, 10, 2, 4, None])

    def test_toda_consulta_de_la_ficha_y_del_historial_es_de_ese_animal(self):
        # Buscando solo por número, una consulta se llevaba los datos de los dos animales.
        de_ficha = ("info_general", "pedigri", "eventos", "produccion_diaria", "bcs_individual", "test_leche_diario",
                    "test_leche_controles")
        consultas = [getattr(ficha_animal, "sql_" + n) for n in de_ficha]
        consultas += [getattr(historial_animal, "sql_" + n)
                      for n in ("quien_es", "tratamientos", "reproduccion", "produccion", "controles")]
        for consulta in consultas:
            sql = consulta(7881)
            self.assertIn(ficha_animal.el_animal(7881), sql, consulta.__name__)
            self.assertNotIn("b.Number = 7881", sql, consulta.__name__)

    def test_el_numero_no_puede_traer_otra_cosa(self):
        with self.assertRaises(ValueError):
            ficha_animal.el_animal("1; DROP TABLE x")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LosEnlaces(unittest.TestCase):
    def test_solo_el_numero_de_una_vaca_se_enlaza(self):
        r = node(ENLACE, "console.log(JSON.stringify([1835, '1835', ' 42 ', 0, -1, null, 'abc', '12.5'].map(numeroDeVaca)));")
        self.assertEqual(r, [1835, 1835, 42, None, None, None, None, None])

    def test_el_enlace_de_un_listado_y_el_boton_de_una_pantalla_en_vivo(self):
        r = node(ENLACE, "console.log(JSON.stringify([enlaceRP('1835'), botonRP(1835), botonRP(1835, 7), enlaceRP(0), botonRP(-1)]));")
        self.assertIn('<a class="rp-link" href="#ficha/1835" data-ficha="1835"', r[0])
        self.assertTrue(r[0].endswith(">1835</a>"), r[0])                  # un identificador: sin punto de miles
        self.assertIn('data-rp="1835"', r[1])
        self.assertIn('data-p="7"', r[2])
        self.assertNotIn("data-rp", r[2])
        self.assertEqual(r[3:], [None, None])

    def test_los_listados_genericos_la_reconocen_por_el_nombre_de_la_columna(self):
        r = node(ENLACE, "console.log(JSON.stringify(['vaca', ' Vaca ', 'RP', 'vacas', 'número', null].map(esColumnaDeVaca)));")
        self.assertEqual(r, [True, True, True, False, False, False])

    def test_las_tablas_con_filtros_enlazan_la_columna_rp(self):
        r = node(FORMATO, ENLACE,
                 "const cont = { innerHTML: '', querySelectorAll: () => [] };",
                 "const document = { getElementById: () => cont };",
                 funcion(WEB, "function tablaInteractiva("),
                 "tablaInteractiva('t', [{ clave: 'rp', titulo: 'RP', tipo: 'num' }, { clave: 'kg', titulo: 'Kg', tipo: 'num' }],",
                 "  [{ rp: 1835, kg: 1200 }, { rp: -1, kg: 5 }]);",
                 "const enlazada = cont.innerHTML;",
                 "cont._tabla = null;",
                 "tablaInteractiva('t', [{ clave: 'rp', titulo: 'RP', fmt: v => botonRP(v) }], [{ rp: 1835 }]);",
                 "console.log(JSON.stringify({ enlazada, propia: cont.innerHTML }));")
        self.assertIn('href="#ficha/1835"', r["enlazada"])
        self.assertIn('<td class="num">-1</td>', r["enlazada"])
        self.assertIn('<td class="num">1.200</td>', r["enlazada"])          # las cantidades siguen como estaban
        self.assertIn('data-rp="1835"', r["propia"])                       # la columna con formato propio manda
        self.assertNotIn("href=", r["propia"])

    def test_las_listas_de_la_rotativa_abren_el_puesto(self):
        r = node(FORMATO, ENLACE,
                 "const cont = { innerHTML: '', querySelectorAll: () => [] };",
                 "const document = { getElementById: () => cont };",
                 "const avisoDe = () => null, bajaProduccion = () => null, alarmasDe = () => ['Sangre'];",
                 "let panelTab = 'alarmas';",
                 funcion(WEB, "function pintarPanelAlarmas("),
                 "pintarPanelAlarmas({ 1: [1835], 2: [0] }, { rp: 0 }, 2);",
                 "console.log(JSON.stringify(cont.innerHTML));")
        self.assertIn('data-p="1"', r)
        self.assertIn(">1835</button>", r)
        self.assertIn("<span>sin ID</span>", r)

    def test_las_pantallas_en_vivo_escuchan_los_numeros_de_sus_listas(self):
        rotativa = re.search(r"^hvEnlazar\('#rotativa [^\n]*", WEB, re.M).group(0)
        sala = re.search(r"^hvEnlazar\('#sala-grafica [^\n]*", WEB, re.M).group(0)
        for selector in ("#panel-alarmas [data-p]", "#ordeno-tabla [data-rp]"):
            self.assertIn(selector, rotativa)
        self.assertIn("#sala-tabla [data-rp]", sala)

    def test_ningun_listado_de_salud_muestra_el_numero_sin_enlace(self):
        self.assertNotRegex(WEB, r"<td>\$\{fmt\((v|f|l|x)\.rp\)\}</td>")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaDireccion(unittest.TestCase):
    def ir(self, paginas, desde, destino, direccion):
        return node(ENLACE,
                    "const fichas = [], direcciones = [];",
                    "const document = { getElementById: () => ({ hidden: false }), querySelectorAll: () => [], querySelector: () => null };",
                    f"const PAGINAS = {json.dumps(paginas)}, PAGINAS_MUDADAS = {{}}, paginasCargadas = new Set();",
                    f"const location = {{ hash: {json.dumps(direccion)} }}, history = {{ replaceState: (a, b, u) => direcciones.push(u) }};",
                    "const nada = () => {}, paginaDeLaSala = id => id, abrirFichaDe = rp => fichas.push(rp);",
                    "const cerrarMenuMovil = nada, cargarDatosDePagina = nada, detenerPodalVivo = nada, condicionEnVivo = nada, detenerIotVivo = nada,",
                    "  pararRefrescoSala = nada;",
                    f"let paginaActual = {json.dumps(desde)}, ordenoTimer, saludReintento, prodReintento, prodFlujoReintento,",
                    "  fluReintento, rendReintento, rendDiaReintento, salaReintento, proyReintento, reproReintento, tabReintento;",
                    funcion(WEB, "function irAPagina("),
                    f"irAPagina({json.dumps(destino)});",
                    "console.log(JSON.stringify({ pagina: paginaActual, fichas, direcciones }));")

    ADMIN = ["dashboard", "informes", "ficha"]

    def test_el_enlace_lleva_a_la_ficha_de_esa_vaca(self):
        r = self.ir(self.ADMIN, "informes", "ficha/1835", "#ficha/1835")
        self.assertEqual(r, {"pagina": "ficha", "fichas": [1835], "direcciones": []})

    def test_ya_en_la_ficha_tambien_cambia_de_vaca(self):
        self.assertEqual(self.ir(self.ADMIN, "ficha", "ficha/2000", "#ficha/2000")["fichas"], [2000])

    def test_sin_numero_es_la_pagina_de_siempre(self):
        for destino in ("ficha", "ficha/abc", "ficha/0"):
            r = self.ir(self.ADMIN, "dashboard", destino, "#" + destino)
            self.assertEqual((r["pagina"], r["fichas"], r["direcciones"][-1:] or ["#ficha"]), ("ficha", [], ["#ficha"]), destino)

    def test_quien_no_tiene_la_pagina_cae_en_la_suya(self):
        r = self.ir(["rutina", "tareas"], None, "ficha/1835", "#ficha/1835")
        self.assertEqual(r, {"pagina": "rutina", "fichas": [], "direcciones": ["#rutina"]})


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaFichaPedidaPorNumero(unittest.TestCase):
    def test_se_busca_sola_y_una_respuesta_atrasada_no_pisa_a_la_ultima(self):
        from tests.test_ficha_solapas import correr
        r = correr("abrirFichaDe(1835); abrirFichaDe(2000);"
                   "await contestar({ info: { rp: 2000 }, bcs: [] }, 1); await contestar({ info: { rp: 1835 }, bcs: [] });"
                   "console.log(JSON.stringify({ pintados, pedidos, direcciones, hechos, campo: els['ficha-rp'].value }));")
        self.assertEqual(r["pintados"], ["info 2000"])
        self.assertEqual(r["campo"], "2000")
        self.assertEqual(r["pedidos"], ["rp=1835&tambo=lamartina_local&parte=general",
                                        "rp=2000&tambo=lamartina_local&parte=general"])
        self.assertEqual(r["direcciones"], ["#ficha/1835", "#ficha/2000"])
        self.assertEqual(r["hechos"][:2], ["cierra la ventana", "arriba 0"])

    def test_dice_cual_animal_es_cuando_el_numero_se_repitio(self):
        pintar = funcion(WEB, "function pintarFichaInfo(")
        r = node(FORMATO,
                 "const els = {}; const document = { getElementById: id => els[id] || (els[id] = { hidden: false }) };",
                 "const edadTexto = () => '';", AYUDAS, pintar,
                 "const ver = info => { pintarFichaInfo(info); return [els['ficha-titulo'].textContent,",
                 "  els['ficha-nota'].hidden, els['ficha-nota'].textContent]; };",
                 "console.log(JSON.stringify([ver({ rp: 1835, salida: null, con_este_numero: 1 }),",
                 "  ver({ rp: 7881, salida: null, con_este_numero: 2 }),",
                 "  ver({ rp: 500, salida: '2026-08-03', con_este_numero: 1 })]));")
        self.assertEqual(r[0], ["Vaca 1835", True, ""])
        self.assertEqual(r[1][1:], [False, "El número 7881 lo tuvieron 2 animales: se muestra el que sigue en el tambo."])
        self.assertFalse(r[2][1])
        self.assertRegex(r[2][2], r"^Este animal salió del tambo el lun.*03/08/2026\.$")

    def test_la_produccion_de_un_dia_dice_de_que_dia_es(self):
        r = node(FORMATO,
                 "const els = {}; const document = { getElementById: id => els[id] || (els[id] = { hidden: false }) };",
                 "const edadTexto = () => '';", AYUDAS, funcion(WEB, "function pintarFichaInfo("),
                 "pintarFichaInfo({ rp: 1835, fecha_ayer: '2026-12-07', produccion_ayer: 41, con_este_numero: 1 });",
                 "console.log(JSON.stringify(els['ficha-info-grid'].innerHTML));")
        self.assertRegex(r, r"Producción del lun.{0,3}07/12")
        self.assertNotIn("ayer", r)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElToqueEnUnListado(unittest.TestCase):
    """Primero la ficha reducida (la ventana de la sala en vivo); de ahí, «Ver la ficha completa»."""

    def tocar(self, pasos):
        bloque = WEB[WEB.index("let listadoEn = null;"):WEB.index("document.getElementById('btn-hamburguesa')")]
        return node("const oyentes = {}, hechos = [];",
                    "const document = { addEventListener: (ev, fn) => { oyentes[ev] = fn; },",
                    "  getElementById: id => ({ focus: () => hechos.push('foco ' + id) }) };",
                    "const window = { scrollY: 900, scrollTo: (x, y) => hechos.push('a ' + y),",
                    "  addEventListener: (ev, fn) => { oyentes[ev] = fn; } };",
                    "let paginaActual = 'salud'; const location = { hash: '' };",
                    "const irAPagina = d => { paginaActual = d.split('/')[0]; hechos.push('ir ' + d); };",
                    "const abrirHistorialRp = rp => hechos.push('ventana ' + rp), abrirFichaDe = rp => hechos.push('ficha ' + rp);",
                    bloque,
                    "const toque = (id, mas) => Object.assign({ target: { closest: s => s === 'a[data-ficha]' ?",
                    "  { id, dataset: { ficha: '1835' } } : null }, preventDefault: () => hechos.push('no navega') }, mas);",
                    "const navegar = h => { location.hash = h; oyentes.hashchange(); };",
                    pasos, "console.log(JSON.stringify(hechos));")

    def test_el_numero_abre_la_ficha_reducida_sin_salir_del_listado(self):
        self.assertEqual(self.tocar("oyentes.click(toque(''));"), ["no navega", "ventana 1835", "foco hv-cerrar"])

    def test_ver_la_completa_y_atras_vuelve_al_listado_donde_estaba(self):
        r = self.tocar("oyentes.click(toque('hv-completa')); navegar('#ficha/1835'); navegar('#salud');")
        self.assertEqual(r, ["ir ficha/1835", "ir salud", "a 900"])

    def test_la_completa_de_la_vaca_que_ya_esta_en_pantalla_se_vuelve_a_cargar(self):
        # La dirección no cambia: sin esto el enlace no haría nada.
        r = self.tocar("location.hash = '#ficha/1835'; oyentes.click(toque('hv-completa'));")
        self.assertEqual(r, ["no navega", "ficha 1835"])

    def test_con_ctrl_o_el_boton_del_medio_sigue_el_enlace(self):
        for mas in ("{ ctrlKey: true }", "{ metaKey: true }", "{ shiftKey: true }", "{ button: 1 }"):
            self.assertEqual(self.tocar(f"oyentes.click(toque('', {mas}));"), [], mas)

    def test_tocar_otra_cosa_no_hace_nada(self):
        self.assertEqual(self.tocar("oyentes.click({ target: { closest: () => null } });"), [])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaVentanaDeLaVaca(unittest.TestCase):
    def abrir(self, pagina_dice=""):
        return node(MUNDO, PAGINA, f"const CUERPO = {json.dumps(historico()['cuerpo'])};",
                    leer("static", "js", "historial_vaca.js"), pagina_dice,
                    "(async () => { await abrirHistorialRp(1835); const a = els['hv-completa'];",
                    "console.log(JSON.stringify({ oculta: a.hidden, href: a.href || null, ficha: a.dataset.ficha || null })); })();")

    def de_la_web(self, paginas):
        """Lo que declara index.html, con las páginas de quien entró."""
        return f"const PAGINAS = {json.dumps(paginas)};\n" + re.search(r"^function hvFichaCompleta\(.*$", WEB, re.M).group(0)

    def test_la_web_ofrece_la_ficha_completa(self):
        self.assertEqual(self.abrir(self.de_la_web(["ficha"])), {"oculta": False, "href": "#ficha/1835", "ficha": 1835})

    def test_una_tablet_no_la_ofrece(self):
        self.assertEqual(self.abrir(), {"oculta": True, "href": None, "ficha": None})

    def test_quien_no_tiene_la_pagina_tampoco(self):
        self.assertTrue(self.abrir(self.de_la_web(["rutina"]))["oculta"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElInforme(unittest.TestCase):
    def celdas(self, embebido):
        informes = leer("templates", "informes.html")
        return node(f"const EMBEBIDO = {json.dumps(embebido)};",
                    re.search(r"^const esc = .*$", informes, re.M).group(0),
                    funcion(informes, "function celda("), funcion(informes, "function enlaceFicha("),
                    "console.log(JSON.stringify(['1835', '0', '-1'].map(v => celda({ id: 'Number', tipo: 'txt' }, v))));")

    def test_dentro_de_la_app_el_numero_lleva_a_la_ficha(self):
        r = self.celdas(True)
        self.assertIn('<a href="/#ficha/1835" target="_top" data-ficha="1835"', r[0])
        self.assertEqual(r[1:], ['<td class="rp">0</td>', '<td class="rp">-1</td>'])

    def test_abierta_sola_queda_como_texto(self):
        # La app recuerda el último tambo elegido, que puede no ser el de este informe: mostraría otra vaca.
        self.assertEqual(self.celdas(False)[0], '<td class="rp">1835</td>')


if __name__ == "__main__":
    unittest.main()
