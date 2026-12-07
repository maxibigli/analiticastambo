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
// Lo que se escribe o se tilda en el panel (el evento `change` sube hasta el panel).
const cambiar = (id, cambios) => els['panel-unidades'].oyentes.change({ target: { id, ...cambios } });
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

    def test_el_mapa_va_arriba_y_despues_el_seguimiento_la_unidad_y_el_ranking(self):
        c = self.sesion(con_cambio())["cuerpo"]
        orden = [c.index(x) for x in ('id="uni-mapa"', 'id="uni-seguimiento"', 'id="uni-detalle"', "<h2>Ranking</h2>",
                                      "Cómo se calcula")]
        self.assertEqual(orden, sorted(orden))

    def test_sin_elegir_se_siguen_las_tres_de_peor_puntaje(self):
        p = self.sesion(con_cambio())
        self.assertEqual(leyenda(p["seguimiento"]), [4, 1, 2])           # la 4 pierde puntos; empatan la 1 y la 2
        self.assertIn("las 3 de peor puntaje", p["seguimiento"])

    def test_se_siguen_las_unidades_que_se_escriben(self):
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4, 9 y 7-8, 99' });")
        self.assertEqual(leyenda(p["seguimiento"]), [4, 9, 7, 8])
        self.assertIn("No existe la unidad 99 en esta sala", p["seguimiento"])
        self.assertEqual(json.loads(p["guardado"][CLAVE])["sigo"], [4, 9, 7, 8])

    def test_se_entienden_las_unidades_como_las_escribe_el_tambo(self):
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '5,13,24 y 29 y30' });")       # en la sala hay de la 1 a la 11
        self.assertEqual(leyenda(p["seguimiento"]), [5])
        self.assertIn("No existen las unidades 13, 24, 29 y 30 en esta sala", p["seguimiento"])
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '5,10 y11, 3 a 4' });")
        self.assertEqual(leyenda(p["seguimiento"]), [5, 10, 11, 3, 4])
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '31, 40' });")
        self.assertEqual(leyenda(p["seguimiento"]), [4, 1, 2])                  # ninguna existe: vuelve a las 3 peores

    def test_se_siguen_siete_unidades_como_mucho(self):
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '1-11' });")
        self.assertEqual(leyenda(p["seguimiento"]), [1, 2, 3, 4, 5, 6, 7])
        self.assertIn("las primeras 7", p["seguimiento"])

    def test_el_dia_del_cambio_compara_antes_y_despues_sin_contarlo(self):
        p = self.sesion(con_cambio(), f"cambiar('uni-sigo', {{ value: '4, 9' }}); "
                                      f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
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
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4' }); cambiar('uni-cambio', { value: '2026-11-28' });")
        self.assertIn("1 día", self.filas_de(p["seguimiento"])["4"])          # solo el día 9 viene después
        self.assertIn("todavía no se puede afirmar nada", p["seguimiento"])
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4' }); cambiar('uni-cambio', { value: '2026-11-25' });")
        self.assertNotIn("todavía no se puede afirmar nada", p["seguimiento"])      # con 4 días después, sí

    def test_un_dia_del_cambio_fuera_del_periodo_no_compara_nada(self):
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4' }); cambiar('uni-cambio', { value: '2027-01-01' });")
        self.assertIn("no está en el período", p["seguimiento"])
        self.assertEqual(self.filas_de(p["seguimiento"]), {})
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 0)

    def test_el_mapa_marca_el_dia_del_cambio_y_las_unidades_que_se_siguen(self):
        p = self.sesion(con_cambio(), f"cambiar('uni-sigo', {{ value: '4, 9' }}); "
                                      f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        # La columna del día del cambio: el encabezado y una celda por cada una de las 11 unidades.
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 1 + 11)
        # Cada unidad que se sigue lleva en el mapa el color con que se dibuja en el gráfico.
        self.assertIn("--uni-s1", p["mapa"])
        self.assertIn("--uni-s2", p["mapa"])
        self.assertNotIn("--uni-s3", p["mapa"])

    def test_el_mapa_puede_mostrar_solo_las_que_se_siguen(self):
        todas = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4, 9' });")
        self.assertEqual(re.findall(r'data-unidad="(\d+)"', todas["mapa"]), [str(n) for n in range(1, 12)])
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '9, 4' }); cambiar('uni-solo', { checked: true });")
        self.assertEqual(re.findall(r'data-unidad="(\d+)"', p["mapa"]), ["4", "9"])
        self.assertTrue(json.loads(p["guardado"][CLAVE])["solo"])

    def test_se_puede_ver_en_lineas_o_en_barras(self):
        lineas = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4, 9' });")["seguimiento"]
        self.assertEqual(lineas.count('class="uni-linea"'), 2)
        self.assertEqual(lineas.count('class="uni-punto"'), 20)                 # 2 unidades × 10 días
        self.assertNotIn('class="uni-barra"', lineas)
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4, 9' }); tocar('button[data-vista]', { vista: 'barras' });")
        self.assertEqual(p["seguimiento"].count('class="uni-barra"'), 20)
        self.assertNotIn('class="uni-linea"', p["seguimiento"])
        self.assertEqual(json.loads(p["guardado"][CLAVE])["vista"], "barras")
        self.assertIn('class="uni-barra"', p["unidad"])                          # la unidad sigue la misma vista

    def test_un_dia_sin_dato_corta_la_linea_y_no_dibuja_nada(self):
        d = sin_datos(con_cambio(), 9, dia=3)
        lineas = self.sesion(d, "cambiar('uni-sigo', { value: '9' });")["seguimiento"]
        self.assertEqual(lineas.count('class="uni-punto"'), 9)
        trazo = re.search(r'class="uni-linea" d="([^"]*)"', lineas).group(1)
        self.assertEqual(trazo.count("M"), 2)                                    # un tramo antes del hueco y otro después
        barras = self.sesion(d, "cambiar('uni-sigo', { value: '9' }); tocar('button[data-vista]', { vista: 'barras' });")
        self.assertEqual(barras["seguimiento"].count('class="uni-barra"'), 9)

    def test_una_unidad_sin_ningun_dia_con_dato_no_rompe_el_seguimiento(self):
        d = sin_datos(con_cambio(), 9)
        p = self.sesion(d, f"cambiar('uni-sigo', {{ value: '4, 9' }}); cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }});")
        self.assertEqual(leyenda(p["seguimiento"]), [4, 9])
        self.assertIn("—", self.filas_de(p["seguimiento"])["9"])                 # no hay con qué promediar
        self.assertEqual(p["seguimiento"].count('class="uni-linea"'), 1)

    def test_con_un_solo_dia_el_grafico_se_dibuja(self):
        d = con_cambio()
        d["dias"] = d["dias"][:1]
        d["mapa"]["puntaje"] = [fila[:1] for fila in d["mapa"]["puntaje"]]
        d["mapa"]["medidas"] = {m: [fila[:1] for fila in filas] for m, filas in d["mapa"]["medidas"].items()}
        p = self.sesion(d, "cambiar('uni-sigo', { value: '4' });")
        self.assertEqual(p["seguimiento"].count('class="uni-punto"'), 1)

    def test_con_una_medida_el_grafico_cuenta_esa_medida_y_la_mediana_de_la_sala(self):
        p = self.sesion(con_cambio(), f"cambiar('uni-sigo', {{ value: '4, 9' }}); cambiar('uni-que', {{ value: 'bloqueos' }}); "
                                      f"cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }}); tocar('[data-dia]', {{ dia: '0' }});")
        s = re.sub(r"\s", " ", p["seguimiento"])                                  # el espacio de «100 %» no se corta
        self.assertIn("Bloqueos", s)
        self.assertIn("Mediana de la sala", s)
        self.assertIn("vie 20/11", s)
        self.assertIn("Unidad 4</b>: 100 %", s)
        self.assertIn("Mediana de la sala</b>: 0 %", s)
        # Antes (días 0 a 4): 100 100 100 0 0 = 60 %. Después: 0 %.
        fila = self.filas_de(p["seguimiento"])["4"]
        self.assertIn("60", fila)
        self.assertIn("−60", fila)

    def test_tocar_un_dia_dice_que_paso_ese_dia_en_cada_unidad(self):
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4, 9' }); tocar('[data-dia]', { dia: '1' });")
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
        p = self.sesion(con_cambio(), f"cambiar('uni-sigo', {{ value: '4' }}); cambiar('uni-cambio', {{ value: '{DIA_DEL_CAMBIO}' }}); "
                                      "tocar('[data-accion]', { accion: 'sin-cambio' });")
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 0)
        self.assertIn("Elegí en «Cambiadas el»", p["seguimiento"])
        self.assertEqual(json.loads(p["guardado"][CLAVE])["cambio"], "")

    def test_una_fecha_a_medio_escribir_no_cambia_nada(self):
        # Con el teclado, el primer dígito del año ya deja la fecha «completa» (0002-12-04) y avisa que cambió: eso no es un
        # día del cambio, y si se redibujara la tarjeta con cada dígito se perderían los que faltan.
        for a_medias in ("0002-12-04", "0202-12-04", "2101-01-01"):
            p = self.sesion(con_cambio(), f"cambiar('uni-sigo', {{ value: '4' }}); cambiar('uni-cambio', {{ value: '{a_medias}' }});")
            self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 0, a_medias)
            self.assertNotIn("no está en el período", p["seguimiento"], a_medias)
            self.assertEqual(json.loads(p["guardado"][CLAVE])["cambio"], "", a_medias)
        p = self.sesion(con_cambio(), "cambiar('uni-sigo', { value: '4' }); cambiar('uni-cambio', { value: '0002-12-04' }); "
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
        self.assertEqual(re.findall(r'data-unidad="(\d+)"', p["mapa"]), ["4", "9"])
        self.assertEqual(len(re.findall(r'class="[^"]*\buni-cambio\b', p["mapa"])), 1 + 2)
        self.assertIn('class="uni-barra"', p["seguimiento"])

    def test_lo_guardado_roto_no_rompe_la_pantalla(self):
        for roto in ("'{no es json'", "'null'", "JSON.stringify({ sigo: 'cuatro', cambio: 5, solo: 'si', vista: 'torta' })"):
            p = self.sesion(con_cambio(), previo=f"localStorage.setItem('{CLAVE}', {roto});")
            self.assertEqual(leyenda(p["seguimiento"]), [4, 1, 2], roto)
            self.assertIn('class="uni-linea"', p["seguimiento"], roto)


if __name__ == "__main__":
    unittest.main()
