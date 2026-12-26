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
const enfoques = [];                 // los elementos a los que se les pidió el foco, en orden
const elemento = id => ({ id, innerHTML: '', textContent: '', hidden: false, value: '', open: false, dataset: {},
  oyentes: {}, querySelectorAll: () => [], scrollIntoView() {}, setAttribute() {}, focus() { enfoques.push(this.id); },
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
// Lo que se escribe o se tilda en el panel (el evento `change` sube hasta el panel).
const cambiar = (id, cambios) => els['panel-unidades'].oyentes.change({ target: { id, ...cambios } });
// Una unidad que se tilda o se destilda en el selector (como cualquier casilla, el evento sube hasta el panel).
const tildar = (n, tildada = true) => els['panel-unidades'].oyentes.change(
  { target: { id: `uni-sigo-${n}`, dataset: { sigo: String(n) }, checked: tildada } });
// Lo que el navegador se acuerda de cada tambo.
const localStorage = { datos: {}, getItem(k) { return k in this.datos ? this.datos[k] : null; },
  setItem(k, v) { this.datos[k] = String(v); } };
const texto = id => document.getElementById(id).innerHTML;
"""


def guion() -> str:
    with open(os.path.join(RAIZ, "templates", "_unidades.html"), encoding="utf-8") as f:
        return re.search(r"<script>(.*)</script>", f.read(), re.S).group(1)


def respuesta(filas, sala="rotativa", actualizando=False, **forma) -> dict:
    agregado = unidades.agregar(unidades.COLUMNAS, filas, sala, DIAS, **forma)
    return {**unidades.analizar(agregado, DESDE, DESDE, HASTA), "desde": DESDE.isoformat(), "hasta": HASTA.isoformat(),
            "problema_config": None, "actualizando": actualizando}


# El escenario del seguimiento: la unidad 4 falla los días 0, 1 y 2 y otra vez el día 5 (el del cambio), y después anda bien.
# Los días arrancan el vie 20/11/2026: el día 5 es el mié 25/11. Puntaje de la 4 por día: 80 80 80 100 100 80 100 100 100 100.
DIA_DEL_CAMBIO = "2026-11-25"
CLAVE = "lactia.unidades.tambo"


def falla_hasta_el_cambio(datos, vaca, puesto, vez):
    if puesto == 4 and datos["dia"] in (0, 1, 2, 5):
        datos["bloqueos"] = 1


def con_cambio() -> dict:
    return respuesta(sala_pareja(range(1, 12), veces=20, regla=falla_hasta_el_cambio))


def leyenda(html: str) -> list:
    """Las unidades que figuran en la leyenda de un gráfico, en el orden en que están."""
    return [int(n) for n in re.findall(r'class="uni-ley"><i[^>]*></i>Unidad (\d+)</span>', html)]


def leyenda_de(html: str) -> str:
    """Lo que dice la leyenda de un gráfico (las unidades, la media del tambo, la mediana y el día del cambio)."""
    return re.search(r'<div class="uni-leyenda">(.*?)</div>', html, re.S).group(1)


def colores(html: str) -> dict:
    """El color (el número de `--uni-sN`) con que figura cada unidad en la leyenda de un gráfico."""
    return {int(n): int(c) for c, n in re.findall(
        r'class="uni-ley"><i[^>]*var\(--uni-s(\d)\)[^>]*></i>Unidad (\d+)</span>', html)}


def tildadas(html: str) -> list:
    """Las unidades con la casilla tildada en el selector."""
    return [int(n) for n in re.findall(r'<input[^>]*data-sigo="(\d+)"[^>]*\bchecked\b', html)]


def deshabilitadas(html: str) -> list:
    """Las unidades cuya casilla no se puede tildar (ya hay diez)."""
    return [int(n) for n in re.findall(r'<input[^>]*data-sigo="(\d+)"[^>]*\bdisabled\b', html)]


def media_tildada(html: str) -> bool:
    return bool(re.search(r'<input[^>]*id="uni-media"[^>]*\bchecked\b', html))


def seguir(*unidades) -> str:
    """Los pasos para seguir solo esas unidades: se quitan todas y se tildan por ese orden (la primera toma el primer color)."""
    return "tocar('[data-accion]', { accion: 'sin-unidades' }); " + "".join(f"tildar({n}); " for n in unidades)


def sin_datos(datos: dict, unidad: int, dia=None) -> dict:
    """Deja sin dato a una unidad (todos los días, o solo `dia`), como si hubiera tenido pocos ordeños."""
    fila = datos["mapa"]["unidades"].index(unidad)
    dias = range(len(datos["dias"])) if dia is None else [dia]
    for j in dias:
        datos["mapa"]["puntaje"][fila][j] = None
        for medida in datos["mapa"]["medidas"].values():
            medida[fila][j] = None
    return datos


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
        self.assertIn("<b>−20</b> · 140% de lo previsto (se esperaba 100%)", p["cuerpo"])
        self.assertIn("<b>−20</b> · ordeños casi sin leche 100% (se esperaba 0%)", p["cuerpo"])
        self.assertIn("100%<small>100 ordeños</small>", p["detalle"])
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

    # ------------------------------------------------------------------------------ el mapa, el seguimiento y la unidad
    def sesion(self, datos: dict, pasos: str = "", previo: str = "") -> dict:
        """Abre la pantalla (con lo que el navegador ya guardaba, si se dice), hace `pasos` y devuelve lo que quedó escrito."""
        p = self.correr(f"""
            {previo}
            respuestas.push(datos);
            window.cargarUnidades();
            await respirar();
            {pasos}
            console.log(JSON.stringify({{ cuerpo: texto('uni-cuerpo'), mapa: texto('uni-mapa'),
              seguimiento: texto('uni-seguimiento'), detalle: texto('uni-detalle'), unidad: texto('uni-grafico-unidad'),
              guardado: localStorage.datos }}));
        """, datos)
        for parte in ("cuerpo", "mapa", "seguimiento", "detalle", "unidad"):
            self.assertNotRegex(p[parte], r"NaN|undefined|Infinity", parte)
        return p

    @staticmethod
    def filas_de(html: str) -> dict:
        """Las filas `<th scope="row">Unidad N</th>…` de una tabla, por número de unidad."""
        return {m.group(1): m.group(2) for m in re.finditer(r'<th scope="row">Unidad (\d+)</th>(.*?)</tr>', html, re.S)}

    @staticmethod
    def fila_de(html: str, nombre: str) -> str:
        """La fila de la tabla del antes y el después que lleva ese nombre («Promedio de las unidades», por ejemplo)."""
        return re.search(rf'<th scope="row">{re.escape(nombre)}</th>(.*?)</tr>', html, re.S).group(1)

    def test_arriba_el_seguimiento_y_despues_el_mapa_la_unidad_y_el_ranking(self):
        c = self.sesion(con_cambio())["cuerpo"]
        orden = [c.index(x) for x in ('id="uni-seguimiento"', 'id="uni-mapa"', 'id="uni-detalle"', '>Ranking</h2>',
                                      "Cómo se calcula")]
        self.assertEqual(orden, sorted(orden))

    def test_sin_elegir_se_siguen_las_tres_de_peor_puntaje(self):
        p = self.sesion(con_cambio())
        self.assertEqual(leyenda(p["seguimiento"]), [4, 1, 2])           # la 4 pierde puntos; empatan la 1 y la 2
        self.assertIn("las 3 de peor puntaje", p["seguimiento"])
        self.assertEqual(sorted(tildadas(p["seguimiento"])), [1, 2, 4])  # y en el selector figuran tildadas
        self.assertEqual(colores(p["seguimiento"]), {4: 1, 1: 2, 2: 3})

    # ------------------------------------------------------------------------------ el selector de unidades y la media del tambo
    def test_el_selector_va_plegado_y_no_se_cierra_al_tildar(self):
        abierto = r'<details class="uni-elegir" id="uni-elegir" open>'
        s = self.sesion(con_cambio())["seguimiento"]
        self.assertNotRegex(s, abierto)
        self.assertIn("Elegir unidades (ahora 4, 1 y 2)", s)                 # plegado igual dice cuáles son
        # Al tildar se redibuja la tarjeta: si estaba abierto, sigue abierto.
        self.assertRegex(self.sesion(con_cambio(), "document.getElementById('uni-elegir').open = true; tildar(9);")["seguimiento"], abierto)
        # Sin ninguna tildada se abre solo: es lo que hay que hacer.
        self.assertRegex(self.sesion(con_cambio(), "tocar('[data-accion]', { accion: 'sin-unidades' });")["seguimiento"], abierto)

    def test_se_tilda_una_unidad_y_toma_el_primer_color_libre(self):
        p = self.sesion(con_cambio(), "tildar(9);")
        self.assertEqual(leyenda(p["seguimiento"]), [4, 1, 2, 9])
        self.assertEqual(colores(p["seguimiento"]), {4: 1, 1: 2, 2: 3, 9: 4})
        self.assertEqual(sorted(tildadas(p["seguimiento"])), [1, 2, 4, 9])
        g = json.loads(p["guardado"][CLAVE])
        self.assertEqual(g["sigo"], [4, 1, 2, 9])                         # desde el primer toque lo elegido queda guardado
        self.assertEqual(g["color"], {"4": 0, "1": 1, "2": 2, "9": 3})

    def test_al_destildar_las_demas_conservan_su_color(self):
        p = self.sesion(con_cambio(), "tildar(1, false);")
        self.assertEqual(leyenda(p["seguimiento"]), [4, 2])
        self.assertEqual(colores(p["seguimiento"]), {4: 1, 2: 3})           # la 2 sigue con su color: no pasa al segundo
        p = self.sesion(con_cambio(), "tildar(1, false); tildar(9);")
        self.assertEqual(colores(p["seguimiento"]), {4: 1, 2: 3, 9: 2})     # la nueva toma el color que quedó libre
        self.assertEqual(leyenda(p["seguimiento"]), [4, 9, 2])              # y la leyenda sigue el orden de los colores

    def test_se_siguen_diez_unidades_como_mucho(self):
        p = self.sesion(con_cambio(), seguir(*range(1, 11)))
        self.assertEqual(leyenda(p["seguimiento"]), list(range(1, 11)))
        self.assertEqual(deshabilitadas(p["seguimiento"]), [11])             # la 11 no se puede tildar: ya hay diez
        self.assertIn("10 de 10", p["seguimiento"])
        p = self.sesion(con_cambio(), seguir(*range(1, 11)) + "tildar(11);")  # aunque el pedido llegue, no entra
        self.assertEqual(leyenda(p["seguimiento"]), list(range(1, 11)))
        self.assertEqual(len(json.loads(p["guardado"][CLAVE])["sigo"]), 10)
        p = self.sesion(con_cambio(), seguir(*range(1, 11)) + "tildar(3, false); tildar(11);")   # destildando una, entra otra
        self.assertEqual(sorted(leyenda(p["seguimiento"])), [1, 2, 4, 5, 6, 7, 8, 9, 10, 11])
        self.assertEqual(colores(p["seguimiento"])[11], 3)                  # con el color que dejó libre la 3

    def test_una_unidad_que_no_existe_en_la_sala_no_se_tilda(self):
        p = self.sesion(con_cambio(), "tildar(99);")                         # en la sala hay de la 1 a la 11
        self.assertEqual(leyenda(p["seguimiento"]), [4, 1, 2])
        self.assertNotIn('data-sigo="99"', p["seguimiento"])

    def test_las_unidades_8_a_10_repiten_los_colores_con_trama(self):
        p = self.sesion(con_cambio(), seguir(*range(1, 11)))
        s = p["seguimiento"]
        self.assertEqual([colores(s)[n] for n in range(1, 11)], [1, 2, 3, 4, 5, 6, 7, 1, 2, 3])
        self.assertEqual(s.count('class="uni-linea"'), 10)
        self.assertEqual(s.count("stroke-dasharray"), 3)                    # las tres que repiten color van punteadas
        self.assertEqual(leyenda_de(s).count('class="uni-rayada"'), 3)      # y en la leyenda, con la muestra rayada
        self.assertIn("los colores se repiten", s)
        self.assertEqual(p["mapa"].count("border-left-style:dashed"), 3)    # también en el mapa
        b = self.sesion(con_cambio(), seguir(*range(1, 11)) + "tocar('button[data-vista]', { vista: 'barras' });")["seguimiento"]
        self.assertEqual(b.count('class="uni-barra"'), 100)                 # 10 unidades × 10 días
        self.assertEqual(b.count("<pattern"), 3)                            # las barras de esas tres van rayadas
        self.assertEqual(b.count("fill:url(#uni-trama-"), 30)
        self.assertNotIn("stroke-dasharray", b)

    def test_la_media_del_tambo_se_dibuja_aparte_de_las_unidades(self):
        s = self.sesion(con_cambio(), "tocar('[data-dia]', { dia: '0' });")["seguimiento"]
        self.assertEqual(s.count('class="uni-media"'), 1)                    # un trazo para la media
        self.assertEqual(s.count('class="uni-media-punto"'), 10)             # y un punto por día
        self.assertEqual(s.count('class="uni-linea"'), 3)                    # las tres unidades siguen teniendo el suyo
        self.assertIn("Promedio de las unidades", leyenda_de(s))
        self.assertTrue(media_tildada(s))
        # El día 0 la 4 sacó 80 y las otras diez, 100: la media de las 11 es 98,2.
        self.assertIn("Promedio de las unidades</b>: 98,2", s)

    def test_la_media_cuenta_a_todas_las_unidades_y_no_solo_a_las_que_se_siguen(self):
        for unidad in (1, 4):
            s = self.sesion(con_cambio(), seguir(unidad) + "tocar('[data-dia]', { dia: '0' });")["seguimiento"]
            self.assertIn("Promedio de las unidades</b>: 98,2", s, unidad)

    def test_con_barras_la_media_del_tambo_sigue_siendo_una_linea(self):
        s = self.sesion(con_cambio(), "tocar('button[data-vista]', { vista: 'barras' });")["seguimiento"]
        self.assertEqual(s.count('class="uni-barra"'), 30)                   # 3 unidades × 10 días
        self.assertEqual(s.count('class="uni-media"'), 1)
        self.assertEqual(s.count('class="uni-media-punto"'), 10)

    def test_se_puede_sacar_la_media_del_tambo_y_se_acuerda(self):
        p = self.sesion(con_cambio(), "cambiar('uni-media', { checked: false });")
        s = p["seguimiento"]
        self.assertNotIn('class="uni-media"', s)
        self.assertNotIn("Promedio de las unidades", leyenda_de(s))
        self.assertFalse(media_tildada(s))
        self.assertIs(json.loads(p["guardado"][CLAVE])["media"], False)
        p = self.sesion(con_cambio(), previo=f"localStorage.setItem('{CLAVE}', JSON.stringify({{ sigo: [4], media: false }}));")
        self.assertNotIn('class="uni-media"', p["seguimiento"])
        p = self.sesion(con_cambio(), "cambiar('uni-media', { checked: false }); cambiar('uni-media', { checked: true });")
        self.assertEqual(p["seguimiento"].count('class="uni-media"'), 1)

    def test_con_una_medida_la_media_del_tambo_es_la_media_de_esa_medida(self):
        p = self.sesion(con_cambio(), seguir(4) + "cambiar('uni-que', { value: 'bloqueos' }); tocar('[data-dia]', { dia: '0' });")
        s = re.sub(r"\s", " ", p["seguimiento"])                              # el espacio de «100 %» no se corta
        # El día 0 la 4 tuvo bloqueos en el 100 % de sus ordeños y las otras diez en ninguno: la media de las 11 es 9,1 %.
        self.assertIn("Promedio de las unidades</b>: 9,1%", s)
        self.assertIn("Unidad del medio</b>: 0%", s)                       # la mediana sigue ahí, y es otra cosa
        self.assertIn("Unidad 4</b>: 100%", s)

    def test_el_antes_y_el_despues_incluyen_la_media_del_tambo(self):
        p = self.sesion(con_cambio(), seguir(4) + f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        media = self.fila_de(p["seguimiento"], "Promedio de las unidades")
        # Antes (días 0 a 4): 98,2 98,2 98,2 100 100 = 98,9 en 5 días. Después (días 6 a 9): 100 en 4 días. El día 5 no cuenta.
        self.assertIn("98,9", media)
        self.assertIn("5 días", media)
        self.assertIn("4 días", media)
        self.assertIn("+1,1", media)

    def test_con_solo_la_media_el_grafico_se_dibuja_y_la_comparacion_no_dice_que_faltan_datos(self):
        p = self.sesion(con_cambio(), seguir() + f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        s = p["seguimiento"]
        self.assertEqual(leyenda(s), [])
        self.assertEqual(s.count('class="uni-media"'), 1)
        self.assertEqual(s.count('class="uni-linea"'), 0)
        self.assertNotIn("Todavía no hay días con datos después del cambio", s)
        self.assertIn("98,9", self.fila_de(s, "Promedio de las unidades"))

    def test_sin_unidades_ni_media_no_hay_grafico_y_se_pide_tildar_alguna(self):
        s = self.sesion(con_cambio(), seguir() + "cambiar('uni-media', { checked: false });")["seguimiento"]
        self.assertIn("Tildá al menos una unidad", s)
        self.assertNotIn("<svg", s)
        self.assertEqual(tildadas(s), [])

    def test_las_dos_referencias_se_llaman_por_su_cuenta_y_no_por_tambo_o_sala(self):
        # Pedido del jue 10/12/2026: salen de las mismas unidades, y «tambo» y «sala» daban a entender que no.
        pasos = (seguir(4) + "cambiar('uni-que', { value: 'bloqueos' }); "
                 f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }}); tocar('[data-dia]', {{ dia: '0' }});")
        s = self.sesion(con_cambio(), pasos)["seguimiento"]
        self.assertIn('<i class="uni-media-sw"></i>Promedio de las unidades</label>', s)     # la casilla
        for nombre in ("Promedio de las unidades", "Unidad del medio"):
            self.assertIn(nombre, leyenda_de(s))                                            # la leyenda
            self.assertIn(f"{nombre}</b>: ", s)                                             # lo que dice el día tocado
            self.assertTrue(self.fila_de(s, nombre))                                        # la tabla del antes y el después
        self.assertIn("el promedio de las unidades para ver cómo anda la sala", s)          # la ayuda de arriba
        vacia = self.sesion(con_cambio(), seguir() + "cambiar('uni-media', { checked: false });")["seguimiento"]
        self.assertIn("o el promedio de las unidades, para ver el gráfico", vacia)
        nada = con_cambio()
        for unidad in range(1, 12):
            sin_datos(nada, unidad)
        sin = self.sesion(nada, seguir())["seguimiento"]
        self.assertIn("El promedio de las unidades no tiene días con datos suficientes", sin)
        for texto in (s, vacia, sin):
            for viejo in ("edia del tambo", "ediana de la sala"):
                self.assertNotIn(viejo, texto)

    def test_en_las_tablas_la_columna_de_la_mediana_tambien_es_la_unidad_del_medio(self):
        # Pedido del jue 10/12/2026: la columna «La sala» del detalle y de «Cómo se calcula» es esa misma unidad.
        p = self.pintar(respuesta(sala_pareja(range(1, 12), regla=en(3, bloqueos=1))), 3)
        como = p["cuerpo"][p["cuerpo"].index("Cómo se calcula"):]
        for tabla in (p["detalle"], como):
            self.assertIn(">Unidad del medio</th>", re.search(r"<thead>.*?</thead>", tabla, re.S).group(0))
        self.assertIn("<b>Unidad del medio</b>: la mitad de las unidades", como)
        self.assertIn("los valores de la unidad del medio", como)
        for texto in (p["cuerpo"], p["detalle"]):
            self.assertNotIn("La sala", texto)
            self.assertNotIn("los valores de la sala", texto)

    def test_quitar_todas_solo_se_ofrece_si_hay_unidades_tildadas(self):
        self.assertIn("Quitar todas", self.sesion(con_cambio())["seguimiento"])
        s = self.sesion(con_cambio(), seguir())["seguimiento"]
        self.assertNotIn("Quitar todas", s)                  # no hay nada que quitar: el botón no hace nada
        self.assertIn("Las 3 de peor puntaje", s)             # pero sí se puede volver a lo de siempre

    def test_quitar_todas_y_volver_a_las_tres_de_peor_puntaje(self):
        p = self.sesion(con_cambio(), seguir(9, 7))
        self.assertEqual(leyenda(p["seguimiento"]), [9, 7])
        p = self.sesion(con_cambio(), seguir(9, 7) + "tocar('[data-accion]', { accion: 'peores' });")
        self.assertEqual(leyenda(p["seguimiento"]), [4, 1, 2])
        self.assertIsNone(json.loads(p["guardado"][CLAVE])["sigo"])

    def test_al_tildar_el_foco_vuelve_a_la_casilla(self):
        # Al tildar se redibuja la tarjeta entera: sin esto, quien maneja con el teclado perdería el lugar en cada casilla.
        r = self.correr("""
            respuestas.push(datos);
            window.cargarUnidades();
            await respirar();
            tildar(9);
            tildar(9, false);
            cambiar('uni-media', { checked: false });
            console.log(JSON.stringify({ enfoques }));
        """, con_cambio())
        self.assertEqual(r["enfoques"], ["uni-sigo-9", "uni-sigo-9", "uni-media"])

    def test_el_dia_del_cambio_compara_antes_y_despues_sin_contarlo(self):
        p = self.sesion(con_cambio(), seguir(4, 9) + f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        filas = self.filas_de(p["seguimiento"])
        # Antes (los días 0 a 4): 80 80 80 100 100 = 88. Después (los días 6 a 9): 100. El día 5, que también fue malo, no entra.
        self.assertIn("88", filas["4"])
        self.assertIn("5 días", filas["4"])
        self.assertIn("4 días", filas["4"])
        self.assertIn("+12", filas["4"])
        self.assertIn("100", filas["9"])
        self.assertNotIn("+", filas["9"])
        self.assertEqual(json.loads(p["guardado"][CLAVE])["cambio"], DIA_DEL_CAMBIO)
        # La nota nombra el día con su fecha y su día de la semana (el mié 25/11), no con «ese día».
        self.assertIn("El día del cambio (mié 25/11) no cuenta ni en el «antes» ni en el «después»", p["seguimiento"])

    def test_con_pocos_dias_despues_del_cambio_se_avisa_que_no_alcanza(self):
        p = self.sesion(con_cambio(), seguir(4) + "cambiar('uni-cambio', { value: '2026-11-28' });")
        self.assertIn("1 día", self.filas_de(p["seguimiento"])["4"])          # solo el día 9 viene después
        self.assertIn("todavía no se puede afirmar nada", p["seguimiento"])
        p = self.sesion(con_cambio(), seguir(4) + "cambiar('uni-cambio', { value: '2026-11-25' });")
        self.assertNotIn("todavía no se puede afirmar nada", p["seguimiento"])      # con 4 días después, sí

    def test_un_dia_del_cambio_fuera_del_periodo_no_compara_nada(self):
        p = self.sesion(con_cambio(), seguir(4) + "cambiar('uni-cambio', { value: '2027-01-01' });")
        self.assertIn("no está en el período", p["seguimiento"])
        self.assertEqual(self.filas_de(p["seguimiento"]), {})
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 0)

    def test_el_mapa_marca_el_dia_del_cambio_y_las_unidades_que_se_siguen(self):
        p = self.sesion(con_cambio(), seguir(4, 9) + f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        # La columna del día del cambio: el encabezado y una celda por cada una de las 11 unidades.
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 1 + 11)
        # Cada unidad que se sigue lleva en el mapa el color con que se dibuja en el gráfico.
        self.assertIn("--uni-s1", p["mapa"])
        self.assertIn("--uni-s2", p["mapa"])
        self.assertNotIn("--uni-s3", p["mapa"])

    def test_el_mapa_puede_mostrar_solo_las_que_se_siguen(self):
        todas = self.sesion(con_cambio(), seguir(4, 9))
        self.assertEqual(re.findall(r'data-unidad="(\d+)"', todas["mapa"]), [str(n) for n in range(1, 12)])
        p = self.sesion(con_cambio(), seguir(9, 4) + "cambiar('uni-solo', { checked: true });")
        self.assertEqual(re.findall(r'data-unidad="(\d+)"', p["mapa"]), ["4", "9"])
        self.assertTrue(json.loads(p["guardado"][CLAVE])["solo"])

    def test_se_puede_ver_en_lineas_o_en_barras(self):
        lineas = self.sesion(con_cambio(), seguir(4, 9))["seguimiento"]
        self.assertEqual(lineas.count('class="uni-linea"'), 2)
        self.assertEqual(lineas.count('class="uni-punto"'), 20)                 # 2 unidades × 10 días
        self.assertNotIn('class="uni-barra"', lineas)
        p = self.sesion(con_cambio(), seguir(4, 9) + "tocar('button[data-vista]', { vista: 'barras' });")
        self.assertEqual(p["seguimiento"].count('class="uni-barra"'), 20)
        self.assertNotIn('class="uni-linea"', p["seguimiento"])
        self.assertEqual(json.loads(p["guardado"][CLAVE])["vista"], "barras")
        self.assertIn('class="uni-barra"', p["unidad"])                          # la unidad sigue la misma vista

    def test_un_dia_sin_dato_corta_la_linea_y_no_dibuja_nada(self):
        d = sin_datos(con_cambio(), 9, dia=3)
        lineas = self.sesion(d, seguir(9))["seguimiento"]
        self.assertEqual(lineas.count('class="uni-punto"'), 9)
        trazo = re.search(r'class="uni-linea" d="([^"]*)"', lineas).group(1)
        self.assertEqual(trazo.count("M"), 2)                                    # un tramo antes del hueco y otro después
        barras = self.sesion(d, seguir(9) + "tocar('button[data-vista]', { vista: 'barras' });")
        self.assertEqual(barras["seguimiento"].count('class="uni-barra"'), 9)

    def test_una_unidad_sin_ningun_dia_con_dato_no_rompe_el_seguimiento(self):
        d = sin_datos(con_cambio(), 9)
        p = self.sesion(d, seguir(4, 9) + f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        self.assertEqual(leyenda(p["seguimiento"]), [4, 9])
        self.assertIn("—", self.filas_de(p["seguimiento"])["9"])                 # no hay con qué promediar
        self.assertEqual(p["seguimiento"].count('class="uni-linea"'), 1)

    def test_con_un_solo_dia_el_grafico_se_dibuja(self):
        d = con_cambio()
        d["dias"] = d["dias"][:1]
        d["mapa"]["puntaje"] = [fila[:1] for fila in d["mapa"]["puntaje"]]
        d["mapa"]["medidas"] = {m: [fila[:1] for fila in filas] for m, filas in d["mapa"]["medidas"].items()}
        p = self.sesion(d, seguir(4))
        self.assertEqual(p["seguimiento"].count('class="uni-punto"'), 1)

    def test_con_una_medida_el_grafico_cuenta_esa_medida_y_la_mediana_de_la_sala(self):
        p = self.sesion(con_cambio(), seguir(4, 9) + f"cambiar('uni-que', {{ value: 'bloqueos' }}); "
                                      f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }}); tocar('[data-dia]', {{ dia: '0' }});")
        s = re.sub(r"\s", " ", p["seguimiento"])                                  # el espacio de «100 %» no se corta
        self.assertIn("Bloqueos", s)
        self.assertIn("Unidad del medio", s)
        self.assertIn("vie 20/11", s)
        self.assertIn("Unidad 4</b>: 100%", s)
        self.assertIn("Unidad del medio</b>: 0%", s)
        # Antes (días 0 a 4): 100 100 100 0 0 = 60 %. Después: 0 %.
        fila = self.filas_de(p["seguimiento"])["4"]
        self.assertIn("60", fila)
        self.assertIn("−60", fila)

    def test_tocar_un_dia_dice_que_paso_ese_dia_en_cada_unidad(self):
        p = self.sesion(con_cambio(), seguir(4, 9) + "tocar('[data-dia]', { dia: '1' });")
        s = re.sub(r"\s", " ", p["seguimiento"])
        self.assertIn("sáb 21/11", s)
        self.assertIn("Unidad 4</b>: 80", s)
        self.assertIn("Unidad 9</b>: 100", s)

    def test_la_unidad_muestra_cuanto_resto_cada_factor_cada_dia(self):
        p = self.sesion(con_cambio(), "tocar('button[data-unidad]', { unidad: '4' }); "
                                      "tocar('button[data-vista]', { vista: 'barras' }); tocar('[data-dia]', { dia: '1' });")
        g = p["unidad"]
        self.assertEqual(g.count('class="uni-barra"'), 4)                        # solo los 4 días en que perdió algo
        self.assertIn("Bloqueos", g)
        self.assertNotIn("Deslizamientos", g)                                    # un factor que no restó nada no figura
        self.assertIn("sáb 21/11", g)
        self.assertIn("80 puntos", g)
        self.assertIn("−20", g)
        self.assertIn("Unidad 4", p["detalle"])

    def test_la_unidad_en_lineas_dibuja_una_por_factor_que_resto(self):
        p = self.sesion(con_cambio(), "tocar('button[data-unidad]', { unidad: '4' }); tocar('button[data-vista]', { vista: 'lineas' });")
        self.assertEqual(p["unidad"].count('class="uni-linea"'), 1)
        self.assertEqual(p["unidad"].count('class="uni-punto"'), 10)
        sana = self.sesion(con_cambio(), "tocar('button[data-unidad]', { unidad: '9' });")["unidad"]
        self.assertIn("no restó puntos", sana)                                   # una unidad sin pérdidas lo dice

    def test_se_puede_quitar_el_dia_del_cambio(self):
        p = self.sesion(con_cambio(), seguir(4) + f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }}); "
                                      "tocar('[data-accion]', { accion: 'sin-cambio' });")
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 0)
        self.assertIn("Elegí en «Cambiadas el»", p["seguimiento"])
        self.assertEqual(json.loads(p["guardado"][CLAVE])["cambio"], "")

    def test_una_fecha_a_medio_escribir_no_cambia_nada(self):
        # Con el teclado, el primer dígito del año ya deja la fecha «completa» (0002-12-04) y avisa que cambió: eso no es un
        # día del cambio, y si se redibujara la tarjeta con cada dígito se perderían los que faltan.
        for a_medias in ("0002-12-04", "0202-12-04", "2101-01-01"):
            p = self.sesion(con_cambio(), seguir(4) + f"cambiar('uni-cambio', {{ value: '{a_medias}' }});")
            self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 0, a_medias)
            self.assertNotIn("no está en el período", p["seguimiento"], a_medias)
            self.assertEqual(json.loads(p["guardado"][CLAVE])["cambio"], "", a_medias)
        p = self.sesion(con_cambio(), seguir(4) + "cambiar('uni-cambio', { value: '0002-12-04' }); "
                                      f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 1 + 11)      # ya con el año entero, vale
        self.assertEqual(json.loads(p["guardado"][CLAVE])["cambio"], DIA_DEL_CAMBIO)

    def test_una_fecha_guardada_con_un_año_imposible_se_descarta(self):
        p = self.sesion(con_cambio(), previo=f"localStorage.setItem('{CLAVE}', JSON.stringify({{ sigo: [4], cambio: '0002-12-04' }}));")
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 0)
        self.assertIn("Elegí en «Cambiadas el»", p["seguimiento"])

    def test_los_factores_que_pasan_de_siete_colores_se_juntan_en_otros(self):
        def varias(datos, vaca, puesto, vez):                    # el día 0 la 4 falla en tres factores, dos de ellos del final de la lista
            if puesto == 4 and datos["dia"] == 0:
                datos.update(bloqueos=1, retiro_manual=1, forzada=1)
        d = respuesta(sala_pareja(range(1, 12), veces=20, regla=varias))
        p = self.sesion(d, "tocar('button[data-unidad]', { unidad: '4' }); tocar('button[data-vista]', { vista: 'barras' }); "
                           "tocar('[data-dia]', { dia: '0' });")
        g = p["unidad"]
        self.assertIn("Otros: retiro o modo manual, retirada forzada", g)
        self.assertIn("--uni-otros", g)
        self.assertEqual(g.count('class="uni-barra"'), 2)        # ese día: una pila con «Bloqueos» y «Otros»
        self.assertIn("65 puntos", g)                            # 100 − 20 − 10 − 5
        for restado in ("Bloqueos <b>−20</b>", "Retiro o modo manual <b>−10</b>", "Retirada forzada <b>−5</b>"):
            self.assertIn(restado, g)

    def test_el_detalle_sigue_trayendo_la_tabla_del_periodo(self):
        p = self.sesion(con_cambio(), "tocar('button[data-unidad]', { unidad: '4' });")
        self.assertIn("Se muestra, no resta puntos", p["detalle"])
        self.assertIn('id="uni-grafico-unidad"', p["detalle"])

    def test_lo_que_se_sigue_se_acuerda_de_la_vez_anterior(self):
        previo = f"localStorage.setItem('{CLAVE}', JSON.stringify({{ sigo: [9, 4], cambio: '{DIA_DEL_CAMBIO}', solo: true, vista: 'barras' }}));"
        p = self.sesion(con_cambio(), previo=previo)
        self.assertEqual(leyenda(p["seguimiento"]), [9, 4])
        self.assertEqual(colores(p["seguimiento"]), {9: 1, 4: 2})        # lo guardado de antes no traía colores: van por orden
        self.assertEqual(re.findall(r'data-unidad="(\d+)"', p["mapa"]), ["4", "9"])
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 1 + 2)
        self.assertIn('class="uni-barra"', p["seguimiento"])
        self.assertIn("Promedio de las unidades", leyenda_de(p["seguimiento"]))   # y tampoco traía la media: se ve, como de entrada

    def test_lo_guardado_con_colores_se_vuelve_a_ver_igual(self):
        previo = f"localStorage.setItem('{CLAVE}', JSON.stringify({{ sigo: [4, 2, 9], color: {{ '4': 0, '2': 2, '9': 3 }}, media: false }}));"
        p = self.sesion(con_cambio(), previo=previo)
        self.assertEqual(leyenda(p["seguimiento"]), [4, 2, 9])
        self.assertEqual(colores(p["seguimiento"]), {4: 1, 2: 3, 9: 4})  # con el hueco del segundo color, como se había dejado
        self.assertEqual(sorted(tildadas(p["seguimiento"])), [2, 4, 9])
        self.assertFalse(media_tildada(p["seguimiento"]))
        self.assertNotIn('class="uni-media"', p["seguimiento"])

    def test_los_colores_guardados_que_no_sirven_se_reparten_de_nuevo(self):
        for roto in ("{ '4': 'rojo', '9': 0 }", "{ '4': 3, '9': 3 }", "{ '4': -1, '9': 99 }", "'texto'", "[1, 2]", "null"):
            previo = f"localStorage.setItem('{CLAVE}', JSON.stringify({{ sigo: [4, 9], color: {roto} }}));"
            p = self.sesion(con_cambio(), previo=previo)
            self.assertEqual(sorted(leyenda(p["seguimiento"])), [4, 9], roto)
            self.assertEqual(len(set(colores(p["seguimiento"]).values())), 2, roto)       # cada una con el suyo

    def test_se_guardan_a_lo_sumo_diez_unidades(self):
        previo = f"localStorage.setItem('{CLAVE}', JSON.stringify({{ sigo: [{', '.join(str(n) for n in range(1, 12))}] }}));"
        p = self.sesion(con_cambio(), previo=previo)
        self.assertEqual(leyenda(p["seguimiento"]), list(range(1, 11)))

    def test_sin_unidades_guardadas_se_vuelve_a_ver_la_media_sola(self):
        # Haber quitado todas es una elección (distinta de no haber elegido nada): no se vuelve a las tres peores.
        previo = f"localStorage.setItem('{CLAVE}', JSON.stringify({{ sigo: [], media: true }}));"
        p = self.sesion(con_cambio(), previo=previo)
        self.assertEqual(leyenda(p["seguimiento"]), [])
        self.assertEqual(p["seguimiento"].count('class="uni-media"'), 1)

    def test_lo_guardado_roto_no_rompe_la_pantalla(self):
        for roto in ("'{no es json'", "'null'", "JSON.stringify({ sigo: 'cuatro', cambio: 5, solo: 'si', vista: 'torta' })",
                     "JSON.stringify({ sigo: ['a', 0, -3, 2.5], color: 'x', media: 'no' })"):
            p = self.sesion(con_cambio(), previo=f"localStorage.setItem('{CLAVE}', {roto});")
            self.assertEqual(leyenda(p["seguimiento"]), [4, 1, 2], roto)
            self.assertIn('class="uni-linea"', p["seguimiento"], roto)
            self.assertIn('class="uni-media"', p["seguimiento"], roto)       # solo un «false» de verdad saca la media

    # ------------------------------------------------------------ los dos tiempos: no restan puntos
    @staticmethod
    def tiempos_dispares() -> dict:
        """La unidad 3 tarda un 30 % más que las demás todo el período y la 4 tardaba un 20 % más hasta el cambio."""
        def regla(datos, vaca, puesto, vez):
            if puesto == 3:
                datos["duracion_s"] = 390
            if puesto == 4 and datos["dia"] < 5:
                datos["duracion_s"] = 360
        return respuesta(sala_pareja(range(1, 12), veces=20, regla=regla))

    @staticmethod
    def celdas_de(mapa: str, unidad: int) -> str:
        return re.search(rf'data-unidad="{unidad}"[^>]*>{unidad}</button></th>(.*?)</tr>', mapa, re.S).group(1)

    def test_que_mostrar_ofrece_los_dos_tiempos_en_un_grupo_aparte(self):
        p = self.sesion(self.tiempos_dispares())
        grupo = re.search(r'<optgroup label="([^"]*)">(.*?)</optgroup>', p["mapa"], re.S)
        self.assertEqual(grupo.group(1), "Tiempos (no restan puntos)")
        self.assertEqual(re.findall(r'<option value="(\w+)"[^>]*>([^<]+)</option>', grupo.group(2)),
                         [("duracion", "Duración promedio del ordeño"), ("tiempo_total", "Tiempo total de ordeño")])
        self.assertIn(grupo.group(0), p["seguimiento"])                    # el gráfico de arriba ofrece lo mismo

    def test_la_duracion_promedio_se_ve_en_minutos_y_segundos_sin_puntos(self):
        p = self.sesion(self.tiempos_dispares(), seguir(3, 4) + "cambiar('uni-que', { value: 'duracion' }); "
                        "tocar('[data-dia]', { dia: '0' });")
        s = re.sub(r"\s", " ", p["seguimiento"])
        self.assertIn("Duración promedio del ordeño (min:s), día por día", s)
        self.assertIn("Unidad 3</b>: 6:30", s)
        self.assertIn("Unidad del medio</b>: 5:00", s)
        self.assertIn("5:30", re.findall(r'text-anchor="end">([^<]+)</text>', s))     # marcas en minutos y medios
        celdas = self.celdas_de(p["mapa"], 3)
        self.assertIn(">6:30</td>", celdas)
        self.assertIn("No resta puntos", p["mapa"])
        # El color marca la que se aparta de la del medio, con su propio tono: no es el de los puntos que se restan.
        self.assertIn("var(--uni-tiempo)", celdas)
        self.assertNotIn("background", self.celdas_de(p["mapa"], 5))
        self.assertNotIn("--uni-calor", p["mapa"])
        self.assertNotIn("resta ", celdas)
        self.assertIn("20 ordeños", celdas)

    def test_el_tiempo_total_se_compara_antes_y_despues_en_horas_y_minutos(self):
        p = self.sesion(self.tiempos_dispares(), seguir(4) + "cambiar('uni-que', { value: 'tiempo_total' }); "
                        f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        self.assertIn("Tiempo total de ordeño (h:min), día por día", re.sub(r"\s", " ", p["seguimiento"]))
        fila = re.sub(r"\s", " ", self.filas_de(p["seguimiento"])["4"])
        self.assertIn("2:00 h", fila)                                      # antes: 20 ordeños de 6 minutos
        self.assertIn("1:40 h", fila)                                      # después: 20 de 5
        self.assertIn("−0:20 h", fila)
        self.assertIn(">2:10</td>", self.celdas_de(p["mapa"], 3))          # 20 × 390 s
        self.assertIn("sumando", p["mapa"])
        self.assertIn("más de 1 de cada 10", p["mapa"])

    def test_el_detalle_muestra_la_duracion_promedio_y_no_el_total_del_dia(self):
        p = self.sesion(self.tiempos_dispares(), "tocar('button[data-unidad]', { unidad: '3' });")
        fila = re.search(r'<th scope="row">Duración promedio del ordeño</th>(.*?)</tr>', p["detalle"], re.S).group(1)
        self.assertIn("6:30", fila)
        self.assertNotIn("Tiempo total de ordeño", p["detalle"])
        self.assertIn("El tiempo total es la suma", p["cuerpo"])           # «Cómo se calcula» lo explica

    def test_el_total_dice_cuantos_ordenos_no_tenian_duracion(self):
        def sin_fin(datos, vaca, puesto, vez):
            if puesto == 6 and vaca == 1:                                       # 2 de sus 20 de cada día
                datos["duracion_s"] = None
        p = self.sesion(respuesta(sala_pareja(range(1, 12), veces=20, regla=sin_fin)),
                        "cambiar('uni-que', { value: 'tiempo_total' });")
        celdas = self.celdas_de(p["mapa"], 6)
        self.assertIn(">1:40</td>", celdas)                                     # 20 × 300 s, no los 18 que hay (1:30)
        self.assertIn("1:40 h · 20 ordeños, 2 sin duración (se les cuenta el promedio)", celdas)
        self.assertNotIn("sin duración", self.celdas_de(p["mapa"], 5))
        self.assertIn("se les cuenta el promedio de los demás", p["mapa"])      # la leyenda
        self.assertIn("se les cuenta el promedio de los demás", p["cuerpo"])    # «Cómo se calcula»

    def test_con_todas_las_unidades_iguales_el_grafico_se_dibuja_igual(self):
        # La media del tambo de once valores 1,667 da 1,6670000000000003: la escala quedaba con marcas separadas por
        # casi nada, no terminaba nunca de contarlas y la pestaña se caía.
        p = self.sesion(respuesta(sala_pareja(range(1, 12), veces=20)),
                        "cambiar('uni-que', { value: 'tiempo_total' });")
        s = p["seguimiento"]
        self.assertIn('class="uni-linea"', s)
        marcas = re.findall(r'text-anchor="end">([^<]+)</text>', s)
        self.assertTrue(2 <= len(marcas) <= 12, marcas)
        self.assertEqual(len(marcas), len(set(marcas)), marcas)

    def test_la_leyenda_del_mapa_no_dice_ese_dia_en_ninguna_vista(self):
        # La regla de los textos de la app: nunca «ese día». Cada columna ya tiene su día arriba.
        for vista in ("puntaje", "leche", "duracion", "tiempo_total"):
            p = self.sesion(self.tiempos_dispares(), f"cambiar('uni-que', {{ value: '{vista}' }});")
            leyenda_mapa = re.search(r'</table></div>\s*<p class="aviso">(.*?)</p>', p["mapa"], re.S).group(1)
            self.assertNotRegex(leyenda_mapa, r"[Ee]se (mismo )?día", vista)
            # En los tiempos no hay un «típico» contra el que se puntúe: se compara contra la unidad del medio.
            (self.assertNotIn if vista in ("duracion", "tiempo_total") else self.assertIn)("lo típico", leyenda_mapa, vista)

    def test_el_color_de_los_tiempos_arranca_en_5_y_es_entero_desde_15_para_los_dos_lados(self):
        def regla(datos, vaca, puesto, vez):
            datos["duracion_s"] = {1: 312, 2: 330, 3: 360, 4: 240}.get(puesto, 300)       # +4 %, +10 %, +20 % y -20 %
        p = self.sesion(respuesta(sala_pareja(range(1, 12), veces=20, regla=regla)),
                        "cambiar('uni-que', { value: 'duracion' });")
        tonos = {u: set(re.findall(r"var\(--uni-tiempo\) (\d+)%", self.celdas_de(p["mapa"], u))) for u in (1, 2, 3, 4, 5)}
        self.assertEqual(tonos, {1: set(), 2: {"38"}, 3: {"62"}, 4: {"62"}, 5: set()})

    def test_antes_y_despues_del_total_dice_que_entran_los_dias_de_pocos_ordenos(self):
        pasos = seguir(4) + f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }}); "
        total = self.sesion(self.tiempos_dispares(), pasos + "cambiar('uni-que', { value: 'tiempo_total' });")["seguimiento"]
        self.assertIn("también los de pocos ordeños", total)
        self.assertNotIn("los días con pocos ordeños no entran", total)
        self.assertIn("los días incompletos de la sala no", total)
        otra = self.sesion(self.tiempos_dispares(), pasos + "cambiar('uni-que', { value: 'duracion' });")["seguimiento"]
        self.assertIn("los días con pocos ordeños no entran", otra)

    def test_una_unidad_parada_se_ve_en_cero_y_la_leyenda_explica_los_blancos(self):
        def regla(datos, vaca, puesto, vez):
            if puesto == 7 and datos["dia"] < 3:
                datos["dia"] = None
        p = self.sesion(respuesta(sala_pareja(range(1, 12), veces=20, regla=regla)),
                        "cambiar('uni-que', { value: 'tiempo_total' });")
        celdas = self.celdas_de(p["mapa"], 7)
        self.assertIn("var(--uni-tiempo) 62%", celdas)
        self.assertIn(">0:00</td>", celdas)
        leyenda_mapa = re.search(r'</table></div>\s*<p class="aviso">(.*?)</p>', p["mapa"], re.S).group(1)
        self.assertIn("0:00", leyenda_mapa)
        self.assertIn("día incompleto", leyenda_mapa)

    def test_las_marcas_de_los_tiempos_no_se_repiten_aunque_casi_no_haya_diferencia(self):
        def regla(datos, vaca, puesto, vez):
            if puesto == 3:
                datos["duracion_s"] = 301                          # 1 s por ordeño: 20 s en el total del día
        datos = respuesta(sala_pareja(range(1, 12), veces=20, regla=regla))
        for vista in ("duracion", "tiempo_total"):
            s = self.sesion(datos, seguir(3) + f"cambiar('uni-que', {{ value: '{vista}' }});")["seguimiento"]
            marcas = re.findall(r'text-anchor="end">([^<]+)</text>', s)
            self.assertTrue(2 <= len(marcas) <= 12, (vista, marcas))
            self.assertEqual(len(marcas), len(set(marcas)), (vista, marcas))

    def test_el_globo_de_la_duracion_dice_cuantos_tenian_duracion(self):
        def sin_fin(datos, vaca, puesto, vez):
            if puesto == 6 and vaca == 1:
                datos["duracion_s"] = None
        p = self.sesion(respuesta(sala_pareja(range(1, 12), veces=20, regla=sin_fin)),
                        "cambiar('uni-que', { value: 'duracion' });")
        self.assertIn("5:00 · 18 ordeños con duración", self.celdas_de(p["mapa"], 6))

    def test_sin_duraciones_no_se_ofrecen_los_tiempos(self):
        filas = sala_pareja(range(1, 12), veces=20, regla=lambda datos, *_: datos.update(duracion_s=None))
        p = self.sesion(respuesta(filas))
        self.assertNotIn("<optgroup", p["mapa"])
        self.assertNotIn("Tiempo total de ordeño", p["mapa"])


if __name__ == "__main__":
    unittest.main()
