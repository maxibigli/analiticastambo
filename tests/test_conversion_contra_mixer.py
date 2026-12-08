"""Las cifras de la pantalla de inicio de MixerOne al lado de la misma cuenta de LactIA (pedido del tambo, 07/12/2026).

Arriba de «Eficiencia de conversión»: vacas en ordeñe, producción individual, consumo de materia seca y conversión, como
las da el mixer y, debajo, como las calcula LactIA. Los números están hechos a mano (no llamando a lo que se prueba).

Sin red ni base de DelPro: `app` se importa sin arrancar sus hilos (en la PC de desarrollo el tambo por defecto apunta a la
base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_conversion_contra_mixer -v
"""
import datetime
import json
import os
import shutil
import subprocess
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import alimentacion

NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)
D1, D2 = datetime.date(2026, 11, 1), datetime.date(2026, 11, 2)


def _tabla(columnas, filas):
    return {"columns": columnas, "rows": filas}


def _grupo(oid, nombre, cabezas=100):
    return {"oid": oid, "nombre": nombre, "numero": oid, "cabezas": cabezas, "es_ordene": True}


def analizar(prod_dia, ms, grupos, lotes):
    prod_vaca = _tabla(["rp", "grupo", "kg_leche", "dias", "lactancia", "dim"], [])
    solidos = _tabla(["rp", "controles", "grasa", "proteina", "lactosa", "controles_lactosa", "ultimo"], [])
    return alimentacion.analizar(prod_dia, prod_vaca, solidos, ms, grupos, lotes)


class LasCifrasPorVacaDelTambo(unittest.TestCase):
    """Rodeo 1: 300 y 320 vacas, 12.000 y 12.800 kg de leche, 6.000 y 6.400 kg de MS (40 y 20 por vaca).
    Rodeo 2: un solo día con descarga, 100 vacas, 3.000 kg de leche y 2.500 de MS (30 y 25 por vaca).
    Enfermería: 5 kg de MS por vaca, imposible: no entra."""

    GRUPOS = [_grupo(1, "Rodeo 1"), _grupo(2, "Rodeo 2"), _grupo(9, "Rodeo 9")]
    LOTES = {1: "Rodeo 1", 2: "Rodeo 2", 9: "Enfermeria"}
    PROD_DIA = _tabla(["grupo", "fecha", "vacas", "kg_leche"], [
        [1, "2026-11-01", 300, 12000.0], [1, "2026-11-02", 320, 12800.0],
        [2, "2026-11-01", 100, 3000.0], [2, "2026-11-02", 100, 3000.0],     # el 02/11 no tiene descarga
        [9, "2026-11-01", 40, 800.0]])
    MS = {("RODEO 1", D1): 6000.0, ("RODEO 1", D2): 6400.0, ("RODEO 2", D1): 2500.0, ("ENFERMERIA", D1): 200.0}

    def resumen(self):
        return analizar(self.PROD_DIA, self.MS, self.GRUPOS, self.LOTES)["resumen"]

    def test_las_vacas_son_las_que_ordenan_por_dia_en_los_grupos_confiables(self):
        # (300 + 320) ÷ 2 días del Rodeo 1, más 100 ÷ 1 día del Rodeo 2
        self.assertEqual(self.resumen()["vacas_ordene_dia"], 410)

    def test_la_leche_y_la_materia_seca_por_vaca_se_reparten_entre_las_vacas_dia(self):
        r = self.resumen()
        self.assertAlmostEqual(r["kg_leche_vaca_dia"], 27800 / 720, delta=0.005)    # 38,61
        self.assertAlmostEqual(r["kg_ms_vaca_dia"], 14900 / 720, delta=0.005)       # 20,69
        self.assertAlmostEqual(r["conversion_leche_tambo"], 27800 / 14900, delta=0.001)

    def test_sin_ningun_grupo_confiable_no_hay_cifras(self):
        r = analizar(self.PROD_DIA, {("ENFERMERIA", D1): 200.0}, self.GRUPOS, self.LOTES)["resumen"]
        self.assertEqual((r["vacas_ordene_dia"], r["kg_leche_vaca_dia"], r["kg_ms_vaca_dia"]), (None, None, None))


MIXER = {"disponible": True, "proveedor": "MixerOne", "avisos": [],
         "kpis": {"vacas": 979, "leche_vaca": 36.88, "ms_vaca": 18.88, "conversion": 1.97}}
ANALISIS = {"desde": "2026-11-04", "hasta": "2026-12-01",
            "resumen": {"vacas_ordene_dia": 912, "kg_leche_vaca_dia": 39.91, "kg_ms_vaca_dia": 20.4,
                        "conversion_leche_tambo": 1.953}}


def _plantilla():
    with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
        return f.read()


def _correr(codigo):
    r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return r.stdout


def _funciones(html):
    """Las funciones de la plantilla que arman el bloque: `fmt`, `escHtml`, `fmtDec` y la comparación."""
    escape = html.index("function escHtml(s) {")
    return "".join([
        html[html.index("function fmt(n) {"):html.index("// Escape de HTML, global.")],
        html[escape:html.index("\n}\n", escape) + 3],
        html[html.index("function fmtDec(v, dec) {"):html.index("async function cargarConversionHistorica()")],
        "const opDia = x => x;\n",
        html[html.index("function cvComparacionMixer("):html.index("function pintarConversion()")],
    ])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElBloqueDeLaPantalla(unittest.TestCase):
    def bloque(self, mixer, datos):
        codigo = _funciones(_plantilla())
        codigo += f"process.stdout.write(cvComparacionMixer({json.dumps(mixer)}, {json.dumps(datos)}));"
        return _correr(codigo)

    def fichas(self, html):
        """[(rótulo, cifra grande, renglón de LactIA)] de cada ficha."""
        import re
        return re.findall(r'<div class="tile"><div class="label">([^<]*)</div><div class="value">([^<]*)</div>'
                          r'<div class="contra">([^<]*)</div></div>', html)

    def test_cada_cifra_del_mixer_con_la_de_lactia_debajo(self):
        fichas = self.fichas(self.bloque(MIXER, ANALISIS))
        self.assertEqual([(f[1], f[2]) for f in fichas], [
            ("979", "LactIA: 912"), ("36,88", "LactIA: 39,91"), ("18,88", "LactIA: 20,40"), ("1,97", "LactIA: 1,95")])
        self.assertEqual([f[0].split(" (")[0] for f in fichas],
                         ["Vacas en ordeñe", "Producción individual", "Consumo MS", "Conversión"])

    def test_dice_de_quien_es_cada_una_y_de_que_fechas(self):
        html = self.bloque(MIXER, ANALISIS)
        self.assertIn("MixerOne", html)
        self.assertIn("cargadas a mano", html)
        self.assertIn("2026-11-04", html)
        self.assertIn("2026-12-01", html)

    def test_mientras_el_analisis_no_llega_las_de_lactia_quedan_en_raya(self):
        fichas = self.fichas(self.bloque(MIXER, None))
        self.assertEqual([f[2] for f in fichas], ["LactIA: —"] * 4)
        self.assertEqual(fichas[0][1], "979")

    def test_un_sistema_sin_tablero_o_un_pedido_en_camino_no_muestran_nada(self):
        for mixer in (None, {"tambo": "ponderosa"}, {"disponible": False, "proveedor": "Haasten"}):
            with self.subTest(mixer=mixer):
                self.assertEqual(self.bloque(mixer, ANALISIS), "")

    def test_si_el_mixer_falla_dice_por_que(self):
        html = self.bloque({"error": "MixerOne no contestó <ya>"}, ANALISIS)
        self.assertIn("MixerOne no contestó &lt;ya&gt;", html)
        self.assertIn("Sin las cifras del mixer", html)                    # con el error no viene el nombre
        self.assertEqual(self.fichas(html), [])
        sin_tarjetas = {"disponible": True, "proveedor": "MixerOne", "kpis": None,
                        "avisos": ["Las tarjetas: sin permiso"]}
        html = self.bloque(sin_tarjetas, ANALISIS)
        self.assertIn("Las tarjetas: sin permiso", html)
        self.assertIn("Sin las cifras de MixerOne", html)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElPedidoAlMixer(unittest.TestCase):
    """Se pide una sola vez, y lo que llega tarde (otro tambo) no se muestra. `pintado` es lo que había para mostrar en
    cada redibujo («» = nada: así se saca del medio lo del tambo anterior mientras llega lo nuevo)."""

    def correr(self, pasos):
        html = _plantilla()
        codigo = """
            let cvMixer = null, cvDatos = null, tamboActual = 'lamartina';
            const pedidos = [], pendientes = [], pintado = [];
            const pedirJSON = url => { pedidos.push(url); return new Promise((si, no) => pendientes.push({ si, no })); };
            const pintarComparacionMixer = () => { pintado.push((cvMixer && (cvMixer.proveedor || cvMixer.error)) || ''); };
        """
        codigo += html[html.index("async function cargarCifrasDelMixer()"):html.index("async function cargarConversion()")]
        codigo += f"(async () => {{ {pasos} process.stdout.write(JSON.stringify({{ pedidos, pintado }})); }})();"
        return json.loads(_correr(codigo))

    def test_se_pide_una_sola_vez(self):
        r = self.correr("""const a = cargarCifrasDelMixer(); const b = cargarCifrasDelMixer();
            pendientes[0].si({ disponible: true, proveedor: 'MixerOne' }); await a; await b;
            await cargarCifrasDelMixer();""")
        self.assertEqual(len(r["pedidos"]), 1)
        self.assertIn("/api/alimentacion/tablero?tambo=lamartina", r["pedidos"][0])
        self.assertEqual(r["pintado"], ["", "MixerOne"])

    def test_lo_que_llega_despues_de_cambiar_de_tambo_se_descarta(self):
        r = self.correr("""const viejo = cargarCifrasDelMixer();
            cvMixer = null; tamboActual = 'ponderosa';
            const nuevo = cargarCifrasDelMixer();
            pendientes[1].si({ disponible: true, proveedor: 'nuevo' }); await nuevo;
            pendientes[0].si({ disponible: true, proveedor: 'viejo' }); await viejo;""")
        self.assertEqual(len(r["pedidos"]), 2)
        self.assertEqual(r["pintado"], ["", "", "nuevo"])

    def test_un_error_queda_como_motivo(self):
        r = self.correr("""const a = cargarCifrasDelMixer(); pendientes[0].no(new Error('sin permiso')); await a;""")
        self.assertEqual(r["pintado"], ["", "sin permiso"])

    def test_aplicar_vuelve_a_pedir_solo_si_habia_fallado(self):
        html = _plantilla()
        inicio = html.index("document.getElementById('cv-aplicar').addEventListener")
        aplicar = html[inicio:html.index("\n});\n", inicio) + 5]
        codigo = """
            let alTocar, cvMixer = { error: 'sin permiso' }, cvDatos = 1;
            const document = { getElementById: () => ({ addEventListener: (_e, f) => { alTocar = f; } }) };
            const cargarConversion = () => {};
        """ + aplicar + """
            alTocar(); const trasFallar = cvMixer;
            cvMixer = { proveedor: 'MixerOne', kpis: null }; alTocar(); const sinTarjetas = cvMixer;
            cvMixer = { proveedor: 'MixerOne', kpis: {} }; alTocar();
            process.stdout.write(JSON.stringify([trasFallar, sinTarjetas, cvMixer, cvDatos]));
        """
        self.assertEqual(json.loads(_correr(codigo)), [None, None, {"proveedor": "MixerOne", "kpis": {}}, None])


class LaPantalla(unittest.TestCase):
    def test_el_bloque_esta_arriba_de_las_tarjetas_de_conversion(self):
        html = _plantilla()
        self.assertIn('id="cv-mixer"', html)
        self.assertLess(html.index('id="cv-mixer"'), html.index('id="cv-kpis"'))

    def test_al_cambiar_de_tambo_o_guardar_la_configuracion_se_vuelve_a_pedir(self):
        html = _plantilla()
        self.assertEqual(html.count("cvDatos = cvMixer = llDatos = chDatos = null;"), 2)


if __name__ == "__main__":
    unittest.main()
