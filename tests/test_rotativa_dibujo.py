"""La rueda del ordeño: RP grandes, kg afuera del puesto y «recién terminadas» en el centro, en azul DeLaval.

Pedido del sábado 05/12/2026 («quisiera ver mejor los numeros grandes y la produccion en progreso y esperada», propuesta A y
«me gustaria mas azul en los tonos de delaval»).

El JavaScript REAL (`static/js/rotativa_dibujo.js`, que comparten la web y las tablets, y lo propio de `templates/index.html`)
se ejecuta con Node sobre un DOM de mentira y se mira el dibujo (SVG) que arma.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_dibujo -v
"""
import pagina_web
import io
import json
import math
import os
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)

AZUL = "#0072ce"
CENTRO = 440                 # centro del dibujo
R_ADENTRO, R_AFUERA = 250, 396   # los radios de cada puesto: vacío y lleno (llegó a lo esperado)
CELESTE = "#4fc3e8"
COLUMNAS = ["posicion", "rp", "permiso", "tratamiento", "apartar", "conductividad", "visita", "real_kg", "esperada_kg", "a_baja",
            "a_cond", "a_sangre", "a_retirada", "aviso_accion", "aviso_diag", "aviso_trat", "aviso_fin_retiro"]


def leer() -> str:
    with io.StringIO(pagina_web.fuente()) as f:
        return f.read()


def compartido(nombre: str = "rotativa_dibujo.js") -> str:
    with open(os.path.join(RAIZ, "static", "js", nombre), encoding="utf-8") as f:
        return f.read()


def funcion(html: str, cabecera: str) -> str:
    i = html.index(cabecera)
    return html[i:html.index("\n}\n", i) + 3]


def constante(html: str, nombre: str) -> str:
    return re.search(rf"^const {nombre} = .*?;$", html, re.M | re.S).group(0) + "\n"


def vaca(posicion, rp, real=None, esp=None, **otros):
    f = {"posicion": posicion, "rp": rp, "permiso": "OK", "tratamiento": "No", "apartar": "", "conductividad": 80,
         "visita": 1000 + posicion, "real_kg": real, "esperada_kg": esp, "a_baja": 0, "a_cond": 0, "a_sangre": 0,
         "a_retirada": 0, "aviso_accion": None, "aviso_diag": None, "aviso_trat": None, "aviso_fin_retiro": None}
    f.update(otros)
    return f


def terminada(posicion, rp, real, esp, **otros):
    t = {"posicion": posicion, "rp": rp, "terminado": "2026-12-05 10:00:00", "real_kg": real, "esperada_kg": esp,
         "a_baja": 0, "a_cond": 0, "a_sangre": 0, "a_retirada": 0}
    t.update(otros)
    return t


def clase(raiz, etiqueta, nombre):
    return [e for e in raiz.iter(etiqueta) if nombre in (e.get("class") or "").split()]


def texto(elemento) -> str:
    return "".join(elemento.itertext())


def radio_de_afuera(cunia) -> float:
    x, y = re.match(r"M ([\d.]+) ([\d.]+)", cunia.get("d")).groups()
    return math.hypot(float(x) - CENTRO, float(y) - CENTRO)


class Pantalla(unittest.TestCase):
    """Arma la página de mentira y corre las funciones reales de la rueda."""

    def correr(self, vacas, terminadas=(), ordenando=True, tema="dark", despues="", sala=None):
        html = leer()
        for marca in ("function paletaRueda(", "function centroRueda("):
            self.assertTrue(marca in compartido(), f"falta el dibujo nuevo de la rueda ({marca})")
        datos = {"columns": COLUMNAS, "rows": [[v[c] for c in COLUMNAS] for v in vacas], "terminadas": list(terminadas),
                 "modo": "vivo", "simulacion": False, "ordenando": ordenando}
        codigo = "\n".join([
            "const els = {};",
            "const elemento = () => ({ innerHTML: '', value: '', checked: false, handlers: {}, querySelectorAll: () => [],",
            "  addEventListener(ev, fn) { this.handlers[ev] = fn; } });",
            "const raizDoc = { attrs: {}, getAttribute(n) { return this.attrs[n] ?? null; },",
            "  setAttribute(n, v) { this.attrs[n] = v; } };",
            f"raizDoc.attrs['data-theme'] = {json.dumps(tema)}; raizDoc.attrs['data-sala'] = {json.dumps(sala)};",
            "const document = { documentElement: raizDoc, getElementById: id => els[id] || (els[id] = elemento()) };",
            "document.getElementById('rot-desde').value = '60';",
            "document.getElementById('rot-hasta').value = '70';",
            f"let ordenoData = {json.dumps(datos)};",
            "function calcularUmbrales() { return {}; }",
            "function pintarResumenIncidencias() {}",
            "function renderRotativaDetalle() {}",
            funcion(html, "function rangoRotativa("), funcion(html, "function fmt("), funcion(html, "function escHtml("),
            compartido(), compartido("unidades_dibujo.js"), "let rotUnidades = null;",
            funcion(html, "function renderRotativa("),
            "function pintarPanelAlarmas() {}",
            funcion(html, "function pintarMarcha("),
            "pintarLeyendaRotativa();",
            "renderRotativa();",
            despues,
            "console.log(JSON.stringify({ svg: els['rotativa'].innerHTML, leyenda: els['rot-leyenda'].innerHTML,",
            "  tabla: (els['ordeno-tabla'] || {}).innerHTML || '' }));",
        ])
        # Por la entrada estándar y no con -e: los guiones enteros no entran en una línea de comandos de Windows.
        r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def rueda(self, vacas, **otros):
        return ET.fromstring(self.correr(vacas, **otros)["svg"])

    def plazas(self, raiz):
        return {int(p.get("data-puesto")): p for p in clase(raiz, "path", "plaza")}

    def llenados(self, raiz):
        return {int(p.get("data-puesto")): p for p in clase(raiz, "path", "llenado")}

    def barras(self, raiz):
        return {int(g.get("data-puesto")): g for g in clase(raiz, "g", "medidor")}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Colores(Pantalla):

    def test_la_vaca_sin_novedad_va_en_azul_delaval_en_los_dos_temas(self):
        for tema in ("light", "dark"):
            with self.subTest(tema=tema):
                self.assertEqual(self.plazas(self.rueda([vaca(5, 3456)], tema=tema))[5].get("fill"), AZUL)

    def test_el_puesto_vacio_sigue_el_tema_de_la_aplicacion(self):
        # En Node no hay matchMedia: si el color saliera del tema del sistema operativo, esto ni correría.
        self.assertEqual(self.plazas(self.rueda([], tema="light"))[5].get("fill"), "#cddeea")
        self.assertEqual(self.plazas(self.rueda([], tema="dark"))[5].get("fill"), "#0b3a55")

    def test_en_la_web_la_sala_va_siempre_oscura(self):
        self.assertEqual(self.plazas(self.rueda([], tema="light", sala="oscura"))[5].get("fill"), "#0b3a55")
        self.assertRegex(leer(), r'<html lang="es" data-theme="dark" data-sala="oscura">')


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Numeros(Pantalla):

    def test_el_rp_va_grande_a_lo_largo_del_puesto_y_nunca_cabeza_abajo(self):
        raiz = self.rueda([vaca(p, 10000 + p) for p in range(1, 81)])
        numeros = clase(raiz, "text", "rp-plaza")
        self.assertEqual([texto(t) for t in numeros], [str(10000 + p) for p in range(1, 81)])
        for p, t in enumerate(numeros, start=1):
            with self.subTest(puesto=p):
                self.assertEqual(t.get("font-size"), "20")
                giro = float(re.match(r"rotate\((-?[\d.]+) ", t.get("transform")).group(1))
                angulo = 63 + (p - 1) * 4.5
                self.assertAlmostEqual(math.sin(math.radians(giro - angulo)), 0, places=3, msg="no va a lo largo del radio")
                self.assertGreaterEqual(math.cos(math.radians(giro)), -1e-3, "queda cabeza abajo")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Llenado(Pantalla):

    def test_solo_hay_kg_cuando_el_ordeno_esta_registrado(self):
        barras = self.barras(self.rueda([vaca(5, 3456, real=18.3, esp=19.5), vaca(6, 3457, esp=21.0)]))
        self.assertEqual(sorted(barras), [5])
        self.assertEqual(texto(barras[5]), "18,3")

    def test_mientras_se_ordena_el_puesto_va_entero(self):
        raiz = self.rueda([vaca(6, 3457, esp=21.0)])
        self.assertEqual((self.llenados(raiz), self.plazas(raiz)[6].get("fill")), ({}, AZUL))

    def test_se_llena_segun_los_kg_contra_lo_esperado_y_no_se_pasa(self):
        raiz = self.rueda([vaca(1, 1, real=10, esp=20), vaca(2, 2, real=20, esp=20), vaca(3, 3, real=40, esp=20)])
        llenados = self.llenados(raiz)
        self.assertAlmostEqual(radio_de_afuera(llenados[1]), (R_ADENTRO + R_AFUERA) / 2, delta=0.1)
        self.assertAlmostEqual(radio_de_afuera(llenados[2]), R_AFUERA, delta=0.1)
        self.assertAlmostEqual(radio_de_afuera(llenados[3]), R_AFUERA, delta=0.1)
        self.assertEqual(self.plazas(raiz)[1].get("fill"), "#0b3a55")            # lo que faltó queda como un puesto vacío

    def test_lo_escrito_sobre_un_puesto_a_medio_llenar_lleva_borde(self):
        numeros = clase(self.rueda([vaca(1, 1, real=10, esp=20), vaca(2, 2, real=20, esp=20)]), "text", "rp-plaza")
        self.assertEqual([n.get("paint-order") for n in numeros], ["stroke", None])

    def test_sin_ningun_kilo_no_se_llena_nada(self):
        self.assertEqual(self.llenados(self.rueda([vaca(1, 1, real=0, esp=20)])), {})

    def _color(self, raiz, p):
        return self.llenados(raiz)[p].get("fill"), self.barras(raiz)[p].find("text").get("fill")

    def test_en_rojo_solo_la_baja_que_marca_delpro_mientras_se_ordena(self):
        raiz = self.rueda([vaca(1, 1, real=15, esp=20, a_baja=1), vaca(2, 2, real=8, esp=20)], tema="light")
        self.assertEqual(self._color(raiz, 1), ("#c62828", "#c62828"))
        self.assertEqual(self._color(raiz, 2), (CELESTE, "var(--text-primary)"))

    def test_con_el_ordeno_terminado_tambien_va_en_rojo_abajo_del_80_por_ciento(self):
        raiz = self.rueda([vaca(2, 2, real=8, esp=20)], ordenando=False, tema="light")
        self.assertEqual(self._color(raiz, 2), ("#c62828", "#c62828"))

    def test_sin_produccion_esperada_va_entero_con_el_numero(self):
        raiz = self.rueda([vaca(5, 3456, real=18.3)])
        self.assertEqual(texto(self.barras(raiz)[5]), "18,3")
        self.assertEqual((self.llenados(raiz), self.plazas(raiz)[5].get("fill")), ({}, CELESTE))

    def test_las_cifras_de_arriba_cuentan_lo_que_hay_en_la_plataforma(self):
        r = self.correr([vaca(1, 0), vaca(2, 5, a_sangre=1, a_cond=1), vaca(3, 6, aviso_accion="Tratar")],
                        despues="els['ordeno-tabla'] = els['ordeno-marcha'];")
        self.assertEqual(re.findall(r"<b>(.*?)</b><span>(.*?)</span>", r["tabla"]), [
            ("3 de 80", "puestos con vaca"), ("1", "con alarma"), ("1", "para tratar, revisar o liberar"),
            ("1", "sin identificar")])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Centro(Pantalla):

    def titulo(self, raiz):
        return texto(clase(raiz, "text", "titulo")[0])

    def filas(self, raiz):
        return [{c: texto(clase(g, "text", c)[0]) for c in ("rp-fila", "puesto", "kg", "detalle")}
                for g in clase(raiz, "g", "fila")]

    def test_lista_las_recien_terminadas_en_el_orden_en_que_llegan(self):
        raiz = self.rueda([], terminadas=[terminada(69, 4521, 18.3, 19.5), terminada(68, 812, 23.6, 22.0)])
        self.assertEqual(self.titulo(raiz), "Recién terminadas")
        self.assertEqual(self.filas(raiz), [
            {"rp-fila": "4521", "puesto": "puesto 69", "kg": "18,3 kg", "detalle": "de 19,5 · 94 %"},
            {"rp-fila": "812", "puesto": "puesto 68", "kg": "23,6 kg", "detalle": "de 22 · 107 %"},
        ])

    def test_la_baja_va_con_signo_de_alerta_y_en_rojo(self):
        raiz = self.rueda([], terminadas=[terminada(66, 700, 7.9, 17.4, a_baja=1)], tema="light")
        fila = clase(raiz, "g", "fila")[0]
        self.assertEqual(texto(clase(fila, "text", "detalle")[0]), "⚠ de 17,4 · 45 %")
        self.assertEqual(clase(fila, "text", "detalle")[0].get("fill"), "#c62828")
        self.assertEqual(clase(fila, "rect", "valor")[0].get("fill"), "#c62828")

    def test_la_vaca_sin_identificar_dice_sin_id(self):
        raiz = self.rueda([], terminadas=[terminada(66, 0, 12.0, None)])
        self.assertEqual(self.filas(raiz), [{"rp-fila": "sin ID", "puesto": "puesto 66", "kg": "12 kg", "detalle": ""}])

    def test_sin_ordeno_en_curso_cambia_el_titulo(self):
        raiz = self.rueda([], terminadas=[terminada(69, 4521, 18.3, 19.5)], ordenando=False)
        self.assertEqual(self.titulo(raiz), "Últimas en terminar")

    def test_sin_terminadas_queda_el_titulo_de_la_rotativa(self):
        raiz = self.rueda([vaca(5, 3456)])
        self.assertEqual(self.titulo(raiz), "Rotativa")
        self.assertIn("80 puestos · foco 60–70", texto(raiz))
        self.assertEqual(clase(raiz, "g", "fila"), [])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Ayudas(Pantalla):

    def test_cada_puesto_se_explica_al_pasar_el_mouse(self):
        plazas = self.plazas(self.rueda([vaca(5, 3456, real=18.3, esp=19.5, a_cond=1, tratamiento="Sí"), vaca(6, 0)]))
        self.assertEqual(plazas[5].find("title").text,
                         "Puesto 5 · RP 3456\n18,3 kg de 19,5 esperados (94 %)\nAlarma de conductividad\nEn tratamiento")
        self.assertEqual(plazas[6].find("title").text, "Puesto 6 · sin ID")
        self.assertEqual(plazas[7].find("title").text, "Puesto 7 · vacío")

    def test_solo_los_puestos_con_vaca_abren_el_historial(self):
        plazas = self.plazas(self.rueda([vaca(5, 3456)]))
        self.assertEqual((plazas[5].get("data-p"), plazas[6].get("data-p")), ("5", None))

    def test_el_foco_se_marca_con_una_banda_por_dentro(self):
        raiz = self.rueda([vaca(5, 3456)])
        self.assertEqual([int(p.get("data-puesto")) for p in clase(raiz, "path", "foco")], list(range(60, 71)))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Tema(Pantalla):

    def test_al_cambiar_el_tema_se_repintan_la_leyenda_y_la_rueda(self):
        html = leer()
        i = html.index("const btn = document.getElementById('btn-tema');")
        boton = html[html.rindex("(function () {", 0, i):html.index("\n})();", i) + 6]
        r = self.correr([], tema="dark", despues="\n".join([
            "const window = {}, localStorage = { setItem() {} };",
            "function esGrafica() { return true; }",
            "els['rotativa'].innerHTML = '';",
            "els['rot-leyenda'].innerHTML = '';",
            boton,
            "els['btn-tema'].handlers.click();",
        ]))
        self.assertEqual(self.plazas(ET.fromstring(r["svg"]))[5].get("fill"), "#cddeea")
        self.assertIn("background:#cddeea", r["leyenda"])

    def test_la_tabla_no_muestra_el_numero_de_visita(self):
        html = leer()
        r = self.correr([vaca(5, 3456)], despues="\n".join([
            compartido("enlace_ficha.js"), constante(html, "COLS_DETALLE"), funcion(html, "function renderTabla("),
            "renderTabla();",
        ]))
        self.assertIn("<th>rp</th>", r["tabla"])
        self.assertNotIn("<th>visita</th>", r["tabla"])
        self.assertIn('<button type="button" class="rp-link" data-rp="3456"', r["tabla"])   # el RP abre la ventana de esa vaca


if __name__ == "__main__":
    unittest.main()
