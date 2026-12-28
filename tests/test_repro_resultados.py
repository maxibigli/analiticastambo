"""Análisis Reproductivo › «Resultados», y que al cambiar de tambo no quede nada del anterior en ninguna pestaña.

Corre con Node el JavaScript REAL de la página (los cinco archivos de Análisis Reproductivo), sin navegador.
"""
import datetime
import json
import os
import re
import unittest
from unittest import mock

import partos_secados
import performance
import preneces
import proyeccion
import clima
import gestacion
import reproduccion
import tasa_prenez
from tests.test_podal_pantalla import DOM, MALO
from tests.test_salud_produccion_fechas import NODE
from tests.test_salud_resumen import _funcion, _node

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _js(nombre):
    with open(os.path.join(RAIZ, "static", "js", "pagina", nombre + ".js"), encoding="utf-8") as f:
        return f.read()


def armar(*args):
    with mock.patch.object(reproduccion, "_leer", return_value={}):   # las metas de fábrica, no las de esta instalación
        return reproduccion.armar(*args)


def resultados(**cambios):
    v1 = {c["clave"]: c["meta_defecto"] or 50 for c in reproduccion.CATALOGO if c["confianza"] != "sin_datos"}
    d = armar(v1, dict(v1, **cambios), {"desde": "2025-01-01", "hasta": "2025-12-31", "rebano": 1},
                           {"desde": "2026-01-01", "hasta": "2026-12-24", "rebano": 1}, 53, 21)
    return json.loads(json.dumps(d))


BASE = """
globalThis.SERIES = Array(8).fill('#123456'); globalThis.guardado = {};
globalThis.localStorage = { getItem: k => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v; } };
document.querySelectorAll = () => []; document.querySelector = () => null;
const graficos = []; class Chart { constructor(c, cfg) { graficos.push(cfg); } destroy() {} static getChart() { return null; } }
globalThis.hoyISO = () => '2026-12-24'; globalThis.menosDias = () => '2025-12-24';
globalThis.conectarSelectorTipo = () => {}; globalThis.DEMORA = ''; globalThis.activarAPedido = () => {};
globalThis.inseminacion = { olvidar() {}, parar() {}, tieneDatos: () => true }; globalThis.reporteRepro = globalThis.inseminacion;
const pedidos = []; let responder = async () => ({}); globalThis.pedirJSON = url => { pedidos.push(url); return responder(url); };
const nativo = document.getElementById;
document.getElementById = id => { const e = nativo(id); e.querySelectorAll ||= () => []; if (!('options' in e)) Object.defineProperty(e, 'options', { get: () => e.innerHTML ? [1] : [] }); return e; };
"""


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Pagina(unittest.TestCase):
    def correr(self, pasos):
        paginas = "".join(_js(n) for n in ("tabla_con_filtros", "reproduccion", "repro_prenez", "repro_partos_y_bajas", "repro_gestacion_y_performance", "proyeccion"))
        comun = DOM + BASE + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {"))
        return json.loads(_node(comun + paginas + "\n(async () => {" + pasos + "})();"))


class Resultados(Pagina):
    def ver(self, d, vista="vu"):
        return self.correr(f"""guardado.repro_vista = {json.dumps(vista)};
            reproRebanos = [{{ herd: 1, nombre: {json.dumps(MALO)}, es_el_tambo: true }}];
            pintarRepro({json.dumps(d)});
            console.log(JSON.stringify({{ html: els['repro-tabla'].innerHTML, info: els['repro-info'].textContent, graficos: graficos.length }}));""")

    def test_primero_lo_mas_lejos_de_la_meta(self):
        html = self.ver(resultados(prenez_300_l1=9, pct_prenadas=44))["html"]
        lejos = html[html.index("Lo que está más lejos"):html.index("Todos los indicadores")]
        filas = re.findall(r"<tr><td[^>]*>(.*?)<small>", lejos)
        self.assertEqual(filas[0], "% Preñez a 300 DEL - Lact = 1")
        self.assertLessEqual(len(filas), 6)

    def test_lo_que_no_se_puede_medir_se_nombra_y_no_se_dibuja(self):
        html = self.ver(resultados())["html"]
        self.assertIn("Sin dato para medir: Tasa concepción: 1er Serv, Lact = 1", html)
        self.assertEqual(html.count("1er Serv (Novillas)"), 1)

    def test_las_cuatro_vistas_con_fechas_con_dia_y_todo_escapado(self):
        d = resultados()
        d["secciones"][0]["seccion"] = d["secciones"][0]["subsecciones"][0]["items"][0]["label"] = MALO
        for vista in ("vu", "tarj", "red", "lin", "constructor"):
            with self.subTest(vista=vista):
                r = self.ver(d, vista)
                self.assertIn("del mié 01/01/2025 al mié 31/12/2025", r["html"])
                self.assertNotIn("<img", r["html"].lower())
                self.assertNotRegex(r["html"], r"undefined|NaN| · ")
                self.assertGreaterEqual(r["graficos"], 4 if vista == "lin" else 1)

    def test_sin_ningun_dato_lo_dice(self):
        d = armar({}, {}, {"desde": "2025-01-01", "hasta": "2025-12-31", "rebano": 1},
                               {"desde": "2026-01-01", "hasta": "2026-12-24", "rebano": 1}, 53, 21)
        r = self.ver(d)
        self.assertIn("No hay datos para medir ningún indicador", r["html"])
        self.assertEqual(r["graficos"], 0)
        self.assertNotIn("0 de 0", r["html"])

    def test_la_diferencia_de_un_porcentaje_va_en_puntos(self):
        html = self.ver(resultados(pct_prenadas=52.9), "tarj")["html"]
        self.assertIn("Subió 7,9 puntos contra el período 1", html)

    def test_el_grafico_de_cambios_dice_de_que_tasa_es(self):
        r = self.correr(f"reproRebanos = []; pintarRepro({json.dumps(resultados())}); console.log(JSON.stringify(graficos[0].data.labels));")
        self.assertEqual(len(r), len(set(r)))
        self.assertTrue(any(x.startswith("Abortos: Lact=1") for x in r), r)

    def test_los_rebanos_se_piden_de_nuevo_en_cada_tambo(self):
        r = self.correr("""responder = async u => ({ rebanos: [{ herd: u.includes('tambo=a') ? 1 : 7, nombre: 'R', animales: 5, es_el_tambo: true }] });
            await cargarRebanos(); const antes = els['repro-r1'].innerHTML;
            tamboActual = 'b'; olvidarRepro(); const vacio = els['repro-r1'].innerHTML;
            await cargarRebanos();
            console.log(JSON.stringify([antes, vacio, els['repro-r1'].innerHTML, pedidos.length]));""")
        self.assertIn('value="1"', r[0])
        self.assertEqual(r[1], "")
        self.assertIn('value="7"', r[2])
        self.assertEqual(r[3], 2)

    def test_si_la_lista_de_rebanos_falla_se_vuelve_a_pedir(self):
        r = self.correr("""responder = async () => { throw new Error('x'); };
            await cargarRebanos(); await cargarRebanos(); console.log(JSON.stringify(pedidos.length));""")
        self.assertEqual(r, 2)

    def test_ninguna_pestana_pinta_una_respuesta_del_tambo_anterior(self):
        for funcion, datos, info in (("cargarRepro", None, "repro-info"), ("cargarPreneces", "prenDatos", "pren-info"),
                                     ("cargarPerformance", "perfDatos", "perf-info"), ("cargarPartosSecados", "psDatos", "ps-info"),
                                     ("cargarBajasTerneros", "bjDatos", "bj-info"), ("cargarTasaPrenez", "tpDatos", "tp-info"),
                                     ("cargarGestacion", "gsDatos", "gs-info"), ("cargarProyeccion", "proyDatos", "proy-info")):
            for falla in (False, True):
                with self.subTest(funcion=funcion, falla=falla):
                    r = self.correr(f"""let soltar; reproRebanos = [];
                        responder = () => new Promise((si, no) => {{ soltar = () => {'no(new Error("viejo"))' if falla else 'si({})'}; }});
                        const p = {funcion}(); await pausa();
                        tamboActual = 'b'; olvidarRepro(); soltar(); await p;
                        console.log(JSON.stringify([els['{info}'].textContent, els['{info}'].innerHTML, {datos or 'null'}, pedidos.length, graficos.length]));""")
                    self.assertEqual(r[2:], [None, 1, 0])
                    self.assertNotIn("viejo", r[0])


def concepciones(filas_deo, filas_mes, tipo="vacas"):
    cols = ["tramo", "l1", "l2", "vaquillonas"]
    return {"desde": "2025-12-24", "hasta": "2026-12-24",
            "deo": preneces.analizar({"columns": cols, "rows": filas_deo}, "deo", tipo),
            "mes": preneces.analizar({"columns": cols, "rows": filas_mes}, "mes", tipo)}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class IndicadoresDePrenez(Pagina):
    def ver(self, d, dim="deo", hoy="2026-12-24"):
        return self.correr(f"""globalThis.hoyISO = () => {json.dumps(hoy)}; globalThis.menosDias = (d, n) =>
              new Date(Date.parse(d) - n * 864e5).toISOString().slice(0, 10);
            prenDatos = {json.dumps(d)}; prenDim = {json.dumps(dim)}; els['pren-cuerpo'] = {{ hidden: true }};
            let oculto = null; globalThis.dibujar = (...a) => {{ oculto = els['pren-cuerpo'].hidden; cfg = a[2]; return {{ destroy() {{}} }}; }};
            let cfg = null; pintarPreneces();
            console.log(JSON.stringify({{ cifras: els['pren-cifras'].innerHTML, aviso: els['pren-aviso'].innerHTML, tabla: els['pren-tabla'].innerHTML,
              info: els['pren-info'].textContent, detalle: els['pren-detalle'].hidden, oculto, etiquetas: cfg && cfg.data.labels }}));""")

    def test_cifras_tabla_y_sin_dato(self):
        r = self.ver(concepciones([["0-100", 30, 40, 0], ["101-130", 10, 58, 0], ["sin dato", 0, 2, 0]], [["2026-07", 40, 100, 0]]))
        self.assertIn("<b>75%</b>", r["cifras"])
        self.assertIn("<b>40%</b>", r["cifras"])
        self.assertIn("De 2 preñeces de vacas no está cargado el parto", r["aviso"])
        self.assertIs(r["oculto"], False)
        self.assertEqual(r["etiquetas"], ["0-100", "101-130", "Sin dato"])
        self.assertNotRegex(r["cifras"] + r["tabla"], r"undefined|NaN| %")

    def test_vaquillonas_por_dias_manda_a_mirar_por_mes(self):
        d = concepciones([["sin dato", 0, 0, 25]], [["2026-07", 0, 0, 25]], "vaquillonas")
        r = self.ver(d)
        self.assertTrue(r["detalle"])
        self.assertIn("Miralas por mes", r["aviso"])
        r = self.ver(d, "mes")
        self.assertFalse(r["detalle"])
        self.assertNotIn("Miralas", r["aviso"])

    def test_avisa_que_lo_reciente_esta_incompleto_solo_si_lo_es(self):
        d = concepciones([["0-100", 3, 4, 0]], [["2026-07", 3, 4, 0]])
        self.assertIn("últimos dos meses", self.ver(d)["aviso"])
        self.assertNotIn("últimos dos meses", self.ver(d, hoy="2027-06-01")["aviso"])

    def test_sin_preneces_lo_dice(self):
        r = self.ver(concepciones([], []))
        self.assertTrue(r["detalle"])
        self.assertIn("No hay preñeces confirmadas", r["info"])

    def test_si_cambia_el_filtro_la_respuesta_vieja_no_pisa_a_la_nueva(self):
        d = concepciones([["0-100", 3, 4, 0]], [["2026-07", 3, 4, 0]])
        r = self.correr(f"""reproRebanos = []; const sueltas = []; responder = () => new Promise(si => sueltas.push(si));
            const vieja = cargarPreneces(); await pausa(); const nueva = cargarPreneces(); await pausa();
            sueltas[1]({json.dumps(dict(d, hasta="2026-11-30"))}); await nueva; sueltas[0]({json.dumps(d)}); await vieja;
            console.log(JSON.stringify(prenDatos.hasta));""")
        self.assertEqual(r, "2026-11-30")


def _tabla(columnas, filas):
    return {"columns": columnas.split(), "rows": filas}


def pico(filas=None, comparacion=None):
    c = "tramo lact kg dias_vaca vacas"
    filas = [["0-15", "l1", 25, 10, 5], ["45-60", "l1", 38, 10, 5], ["+305", "l1", 22, 10, 5]] if filas is None else filas
    d = performance.armar_peak(_tabla(c, filas), _tabla("lact vacas kg_arranque kg_peak dia_peak rel_arranque_peak",
                               [["l1", 40, 27, 41.5, 62, 66]] if filas else []), None if comparacion is None else _tabla(c, comparacion))
    return dict(d, reporte="peak", desde="2025-12-24", hasta="2026-12-24",
                comp_desde="2024-12-24" if comparacion is not None else None, comp_hasta="2025-12-24")


def distribucion(nombre="Rodeo 1"):
    c = "segmento vacas kg_total kg_vaca_dia dias_vaca"
    return dict(performance.armar_distribucion(
        {"lactancia": _tabla(c, [["1ra lactancia", 60, 3000, 30, 100], ["2da lactancia", 50, 5000, 50, 100]]),
         "grupo": _tabla(c, [[nombre, 100, 8000, 40, 200]]), "deo": _tabla(c, [["+305", 100, 8000, 40, 200]])},
        _tabla("decimo vacas kg kg_prom", [[1, 10, 600, 60], [2, 10, 200, 20]])), reporte="distribucion", desde="2025-12-24", hasta="2026-12-24")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Performance(Pagina):
    def ver(self, d, dim="lactancia"):
        return self.correr(f"""globalThis.linea = (label, data, c, x) => ({{ label, data, ...x }}); const cfgs = {{}}; let oculto = false;
            document.getElementById('perf-cuerpo').hidden = true;
            globalThis.dibujar = (id, r, cfg) => {{ oculto ||= els['perf-cuerpo'].hidden; cfgs[id] = cfg.data; return {{ destroy() {{}} }}; }};
            perfDatos = {json.dumps(d)}; perfDim = {json.dumps(dim)}; pintarPerformance();
            const h = id => els[id] ? els[id].innerHTML : '', t = id => els[id] ? els[id].textContent : '';
            console.log(JSON.stringify({{ cifras: h('perf-cifras'), tabla: h('perf-tabla'), dist: h('perf-dist-tabla'), aviso: t('perf-aviso'),
              info: t('perf-info'), cuerpo: els['perf-cuerpo'].hidden, oculto, cfgs }}));""")

    def test_pico_en_palabras_y_fechas_con_dia(self):
        r = self.ver(pico())
        self.assertIn("41,5 kg", r["cifras"])
        self.assertIn("a los 62 días", r["cifras"])
        self.assertIn("Sin vacas con el pico medido", r["cifras"])
        self.assertIn("Del mié 24/12/2025 al jue 24/12/2026", r["info"])
        self.assertEqual(r["cfgs"]["chart-perf-curva"]["labels"][-1], "más de 305")
        self.assertFalse(r["oculto"])
        self.assertNotRegex(r["cifras"] + r["tabla"], r"undefined|NaN|null| %")

    def test_sin_anio_anterior_lo_dice_y_no_agrega_lineas_vacias(self):
        r = self.ver(pico(comparacion=[]))
        self.assertIn("No hay producción cargada del año anterior", r["aviso"])
        self.assertEqual(len(r["cfgs"]["chart-perf-curva"]["datasets"]), 4)
        r = self.ver(pico(comparacion=[["0-15", "l1", 20, 10, 5]]))
        self.assertEqual((r["aviso"], len(r["cfgs"]["chart-perf-curva"]["datasets"])), ("", 8))

    def test_sin_produccion_no_dibuja_nada(self):
        r = self.ver(pico(filas=[]))
        self.assertTrue(r["cuerpo"])
        self.assertEqual(r["cfgs"], {})
        self.assertIn("No hay producción cargada", r["info"])

    def test_contra_el_rodeo_y_sin_sumar_dos_veces_la_misma_vaca(self):
        r = self.ver(distribucion())
        self.assertIn("25% más", r["dist"])
        self.assertIn("25% menos", r["dist"])
        self.assertNotIn("110", r["dist"])
        self.assertIn("cuenta en cada una", r["dist"])
        r = self.ver(distribucion(MALO), "grupo")
        self.assertIn("Igual", r["dist"])
        self.assertNotIn("<img", r["dist"])
        self.assertNotIn("cuenta en cada una", r["dist"])

    def test_si_cambia_el_informe_la_respuesta_vieja_no_pisa_a_la_nueva(self):
        r = self.correr(f"""globalThis.linea = () => ({{}}); globalThis.dibujar = () => ({{ destroy() {{}} }}); reproRebanos = [];
            const sueltas = []; responder = () => new Promise(si => sueltas.push(si));
            document.getElementById('perf-reporte').value = 'peak'; const vieja = cargarPerformance(); await pausa();
            els['perf-reporte'].value = 'distribucion'; const nueva = cargarPerformance(); await pausa();
            sueltas[1]({json.dumps(distribucion())}); await nueva; sueltas[0]({json.dumps(pico())}); await vieja;
            console.log(JSON.stringify([perfDatos.reporte, els['perf-peak'].hidden]));""")
        self.assertEqual(r, ["distribucion", True])


def _prenada(rp, lact, al_parto, leche=None, vencido=0, descartar=0):
    dia = lambda n: (datetime.date(2026, 12, 24) + datetime.timedelta(days=n)).isoformat()
    return [rp, lact, 300 if lact else None, dia(al_parto), al_parto, dia(al_parto - 60), al_parto - 60, descartar, leche, vencido]


def partos(filas=None, categoria="todas", meses=9):
    c = "rp lact deo parto_esperado dias_al_parto secado_esperado dias_al_secado descartar leche_7d vencido"
    filas = [_prenada(101, 2, 70, 18.5), _prenada(102, 1, 40, 12), _prenada(103, 3, 20), _prenada(104, 0, 15),
             _prenada(105, 0, -4), _prenada(106, 2, -900, vencido=1)] if filas is None else filas
    d = partos_secados.analizar(_tabla(c, filas), _tabla("bajas", [[120]]), _tabla("vo", [[1500]]), datetime.date(2026, 12, 24), meses)
    return dict(d, categoria=categoria)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class PartosYSecados(Pagina):
    def ver(self, d):
        return self.correr(f"""globalThis.enlaceRP = () => null; const cfgs = {{}}; let oculto = false;
            document.getElementById('ps-cuerpo').hidden = true;
            globalThis.dibujar = (id, r, cfg) => {{ oculto ||= els['ps-cuerpo'].hidden; cfgs[id] = cfg.data; return {{ destroy() {{}} }}; }};
            psDatos = {json.dumps(d)}; pintarPartosSecados();
            const h = id => els[id] ? els[id].innerHTML : '';
            console.log(JSON.stringify({{ cifras: h('ps-cifras'), aviso: h('ps-aviso'), vo: h('ps-tabla-vo'), secar: h('ps-tabla-secados'),
              secas: h('ps-tabla-secas'), partos: h('ps-tabla-partos'), corregir: h('ps-tabla-corregir'), oculto, cfgs,
              plegados: ['ps-tabla-secas-det', 'ps-tabla-corregir-det'].map(i => els[i].hidden) }}));""")

    def test_cada_vaca_en_su_lista(self):
        r = self.ver(partos())
        self.assertIn(">101<", r["secar"])
        self.assertIn(">102<", r["secar"])                    # pasó la fecha y sigue dando leche
        self.assertNotIn(">103<", r["secar"])                 # pasó la fecha y no da leche: ya está seca
        self.assertIn(">103<", r["secas"])
        self.assertNotIn(">106<", r["secar"] + r["secas"] + r["partos"])
        self.assertIn(">106<", r["corregir"])
        self.assertIn("Otra pasó la fecha y sigue", r["cifras"])
        self.assertIn("Otro pasó la fecha sin parto", r["cifras"])
        self.assertIn("dom 03/01/2027", r["secar"])
        self.assertFalse(r["oculto"])
        self.assertNotRegex(r["cifras"] + r["secar"] + r["vo"], r"undefined|NaN|null")

    def test_sin_leche_cargada_no_da_por_seca_a_ninguna(self):
        r = self.ver(partos([_prenada(101, 2, 70), _prenada(103, 3, 20)]))
        self.assertIn(">103<", r["secar"])
        self.assertIn("No hay leche cargada", r["aviso"])
        self.assertNotIn("siguen dando leche", r["cifras"])
        self.assertEqual(r["plegados"], [True, True])

    def test_con_una_categoria_no_proyecta_las_vacas_en_ordenie(self):
        r = self.ver(partos(categoria="l1"))
        self.assertEqual(len(r["cfgs"]["chart-ps-proyeccion"]["datasets"]), 3)
        self.assertNotIn("Vacas en ordeñe", r["vo"])
        self.assertIn("elegí «Todas»", r["aviso"])
        r = self.ver(partos())
        self.assertEqual(len(r["cfgs"]["chart-ps-proyeccion"]["datasets"]), 4)
        self.assertIn("Vacas en ordeñe", r["vo"])

    def test_avisa_desde_que_mes_faltan_prenieces(self):
        r = self.ver(partos())
        self.assertIn("Desde may-27 faltan secados y desde jul-27 también partos", r["aviso"])
        self.assertIn("En abr-27 serían", r["cifras"])         # el último mes sin huecos, no el último de la lista
        self.assertNotIn("faltan secados", self.ver(partos(meses=5))["aviso"])

    def test_la_fecha_se_filtra_por_lo_que_se_ve(self):
        r = self.correr("""const c = document.getElementById('t'); c._tabla = { orden: null, asc: true, filtros: { f: '03/01' } };
            tablaInteractiva('t', [{ clave: 'f', titulo: 'F', tipo: 'texto', buscar: x => valorTarea(x.f), fmt: v => valorTarea(v) }],
              [{ f: '2027-01-03' }, { f: '2027-02-05' }]); console.log(JSON.stringify(c.innerHTML));""")
        self.assertIn("03/01/2027", r)
        self.assertNotIn("05/02/2027", r)

    def test_la_respuesta_vieja_no_pisa_a_la_nueva(self):
        r = self.correr(f"""globalThis.enlaceRP = () => null; globalThis.dibujar = () => ({{ destroy() {{}} }}); reproRebanos = [];
            const sueltas = []; responder = () => new Promise(si => sueltas.push(si));
            document.getElementById('ps-categoria').value = 'todas'; const vieja = cargarPartosSecados(); await pausa();
            els['ps-categoria'].value = 'l1'; const nueva = cargarPartosSecados(); await pausa();
            sueltas[1]({json.dumps(partos(categoria="l1"))}); await nueva; sueltas[0]({json.dumps(partos())}); await vieja;
            console.log(JSON.stringify(psDatos.categoria));""")
        self.assertEqual(r, "l1")


def terneros(filas=None, partos=200):
    filas = [[-1, "2026-05-02", "2026-05-02", 0, "Death"], [-1, "2026-05-09", "2026-05-09", 0, None],
             [7001, "2026-06-03", "2026-06-08", 5, MALO], [7002, "2026-06-04", "2026-07-20", 46, "sin motivo cargado"]] if filas is None else filas
    return reproduccion.armar_bajas_terneros("rp nacimiento salida edad_dias motivo".split(), filas, partos, "2026-03-28", "2026-09-24")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class BajasDeTerneros(Pagina):
    def ver(self, d):
        return self.correr(f"""globalThis.enlaceRP = () => null; globalThis.menosDias = () => '2026-09-23'; const cfgs = {{}}; let oculto = false;
            document.getElementById('bj-cuerpo').hidden = true;
            globalThis.dibujar = (id, r, cfg) => {{ oculto ||= els['bj-cuerpo'].hidden; cfgs[id] = cfg.data; return {{ destroy() {{}} }}; }};
            bjDatos = {json.dumps(d)}; pintarBajasTerneros();
            console.log(JSON.stringify({{ cifras: els['bj-cifras'].innerHTML, tabla: els['bj-tabla'] ? els['bj-tabla'].innerHTML : '', oculto, cfgs,
              info: els['bj-info'].textContent, aviso: els['bj-aviso'].textContent, detalle: els['bj-detalle'].hidden }}));""")

    def test_los_nacidos_muertos_aparte_del_resto(self):
        r = self.ver(terneros())
        self.assertIn("1 cada 100 partos", r["cifras"])
        self.assertNotIn("%", r["cifras"])
        self.assertIn("al mié 23/09/2026", r["info"])     # el corte del servidor no incluye el último día
        self.assertEqual([x["data"] for x in r["cfgs"]["bj-ch-mes"]["datasets"]], [[2, 0], [0, 2]])
        self.assertEqual(sum(r["cfgs"]["bj-ch-motivo"]["datasets"][0]["data"]), 2)
        self.assertIn("Sin motivo cargado", r["cfgs"]["bj-ch-motivo"]["labels"])
        self.assertFalse(r["oculto"])

    def test_lo_cargado_en_delpro_sale_escapado_y_sin_none(self):
        tabla = self.ver(terneros())["tabla"]
        self.assertNotIn("<img", tabla)
        self.assertNotIn("None", tabla)
        self.assertLess(tabla.index("20/07/2026"), tabla.index("02/05/2026"))   # primero la salida más nueva

    def test_sin_bajas_lo_dice_y_no_dibuja(self):
        r = self.ver(terneros([]))
        self.assertTrue(r["detalle"])
        self.assertEqual(r["cfgs"], {})
        self.assertIn("No hay bajas", r["aviso"])
        self.assertIn("Sin partos", self.ver(terneros([], partos=0))["cifras"])

    def test_la_respuesta_vieja_no_pisa_a_la_nueva(self):
        r = self.correr(f"""globalThis.enlaceRP = () => null; globalThis.dibujar = () => ({{ destroy() {{}} }}); reproRebanos = [];
            const sueltas = []; responder = () => new Promise(si => sueltas.push(si));
            const vieja = cargarBajasTerneros(); await pausa(); const nueva = cargarBajasTerneros(); await pausa();
            sueltas[1]({json.dumps(terneros(partos=77))}); await nueva; sueltas[0]({json.dumps(terneros())}); await vieja;
            console.log(JSON.stringify(bjDatos.resumen.partos));""")
        self.assertEqual(r, 77)


def tasa(desde="2026-08-01", hasta="2026-12-24", tipo="vaca"):
    d = {"desde": desde, "hasta": hasta, "tipo": tipo}
    for dim in ("ciclo", "mes"):
        vs = tasa_prenez.ventanas(desde, hasta, dim, 21)
        filas = [[v["n"], 100, 60, 50, 20 if v["hasta"] <= "2026-11-09" else 1, 2] for v in vs]
        d[dim] = tasa_prenez.analizar({"columns": "n aptas con_celo inseminadas prenadas abortos".split(), "rows": filas}, vs, tipo, 21, 53)
    return d


def ith(concep_calor=20, hoy=datetime.date(2026, 12, 24)):
    serv = [["2026-01", 100, concep_calor], ["2026-06", 200, 90], ["2026-12", 80, 0]]
    diario = {f"2026-{m}-{d:02d}": {"max": x} for m, x in (("01", 76.0), ("03", 70.0), ("06", 60.0), ("12", 74.0)) for d in range(1, 11)}
    return clima.armar({"columns": ["mes", "servicios", "concepciones"], "rows": serv}, diario, hoy)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TasaDePrenez(Pagina):
    PREVIO = """globalThis.enlaceRP = () => null; const cfgs = {}; let oculto = false;
        globalThis.menosDias = (iso, n) => new Date(Date.parse(iso) - n * 864e5).toISOString().slice(0, 10);
        const h = id => els[id] ? els[id].innerHTML : '';
        globalThis.dibujar = (id, r, cfg) => { oculto ||= els[id.startsWith('chart-ith') ? 'ith-cuerpo' : 'tp-cuerpo'].hidden; cfgs[id] = cfg.data; return { destroy() {} }; };
        ['tp-cuerpo', 'ith-cuerpo'].forEach(i => { document.getElementById(i).hidden = true; });"""

    def ver(self, d, dim="ciclo"):
        return self.correr(self.PREVIO + f"""tpDim = {json.dumps(dim)}; tpDatos = {json.dumps(d)}; pintarTasaPrenez();
            console.log(JSON.stringify({{ cifras: h('tp-cifras'), aviso: els['tp-aviso'].textContent, info: els['tp-info'].textContent, tabla: h('tp-tabla'), oculto, cfgs }}));""")

    def ver_ith(self, d):
        return self.correr(self.PREVIO + f"""pintarIth({json.dumps(d)});
            console.log(JSON.stringify({{ texto: els['ith-resumen'].textContent, aviso: els['ith-aviso'].textContent, tabla: h('ith-tabla'), oculto, cfgs }}));""")

    def test_lo_que_falta_chequear_no_baja_la_prenez(self):
        r = self.ver(tasa())
        self.assertRegex(r["cifras"], r"Preñadas</h3><p><b>20%")          # con los ciclos sin chequear daría 14%
        self.assertRegex(r["cifras"], r"Concepción</h3><p><b>40%")
        self.assertRegex(r["cifras"], r"Con celo</h3><p><b>60%")
        prenadas = r["cfgs"]["chart-tasa-prenez"]["datasets"][2]["data"]
        self.assertEqual([x is None for x in prenadas], [False] * 4 + [True] * 3)
        self.assertIn("A los últimos 3 ciclos les faltan chequeos", r["aviso"])
        self.assertIn("El último ciclo tiene 20 días de 21", r["aviso"])
        self.assertIn("faltan chequeos", r["tabla"])
        self.assertFalse(r["oculto"])

    def test_las_que_no_tienen_ningun_servicio_se_dicen_al_lado(self):
        d = tasa()
        self.assertNotIn("ningún servicio", self.ver(d)["aviso"] + self.ver(d)["tabla"])
        d["ciclo"]["filas"][-1]["sin_servicio"] = 25
        r = self.ver(d)
        self.assertIn("25 vacas en condiciones no tienen ningún servicio", r["aviso"])
        self.assertIn("se inseminó el 40% y no el 50%", r["aviso"])                # 50 de 125, no 50 de 100
        self.assertIn("Sin ningún servicio", r["tabla"])
        d["ciclo"]["tipo"] = "novilla"
        self.assertNotIn("ningún servicio", self.ver(d)["aviso"])

    def test_por_mes_y_sin_nada_chequeado(self):
        r = self.ver(tasa(), "mes")
        self.assertEqual(r["cfgs"]["chart-tasa-prenez"]["labels"][0], "ago-26")
        self.assertNotIn("El último ciclo", r["aviso"])
        r = self.ver(tasa("2026-12-01"))
        self.assertRegex(r["cifras"], r"Preñadas</h3><p><b>—")
        self.assertIn("Todavía no hay períodos chequeados", r["cifras"])

    def test_el_calor_dice_mas_o_menos_segun_corresponda(self):
        self.assertIn("25 puntos menos", self.ver_ith(ith())["texto"])
        self.assertIn("15 puntos más", self.ver_ith(ith(60))["texto"])
        r = self.ver_ith(ith())
        self.assertIn("Faltan chequeos de preñez: dic-26", r["aviso"])
        self.assertIn("Sin servicios: mar-26", r["aviso"])                 # salen del dato, no de un mes fijo
        self.assertFalse(r["oculto"])

    def test_sin_meses_para_comparar_lo_dice(self):
        d = ith()
        d["comparacion"]["concepcion_calor"] = None
        self.assertIn("Todavía no hay meses calurosos y frescos", self.ver_ith(d)["texto"])
        for m in d["meses"]:
            m.update(sin_servicio=True, incompleto=False)
        self.assertEqual(self.ver_ith(d)["aviso"], "No hay servicios cargados en estos dos años.")

    def test_la_respuesta_vieja_no_pisa_a_la_nueva(self):
        r = self.correr(self.PREVIO + f"""reproRebanos = []; ithDe = document.getElementById('tp-rebano').value;
            const sueltas = []; responder = () => new Promise(si => sueltas.push(si));
            const vieja = cargarTasaPrenez(); await pausa(); const nueva = cargarTasaPrenez(); await pausa();
            sueltas[1]({json.dumps(tasa(tipo="novilla"))}); await nueva; sueltas[0]({json.dumps(tasa())}); await vieja;
            console.log(JSON.stringify([tpDatos.tipo, pedidos.length]));""")
        self.assertEqual(r, ["novilla", 2])                               # y el clima no se vuelve a pedir


def gest(mes=None, dist=None, plazo=280):
    mes = [["2026-05", "L0", 40, 277.4, 262, 288], ["2026-05", "L1+", 60, 276.0, 250, 290], ["2026-06", "L0", 3, 251.0, 250, 252]] if mes is None else mes
    dist = [[250, "L1+", 2], [262, "L0", 3], [270, "L1+", 5], [277, "L0", 40], [278, "L1+", 53]] if dist is None else dist
    return dict(gestacion.analizar({"columns": "mes grupo partos dias dias_min dias_max".split(), "rows": mes},
                                   {"columns": "dias grupo partos".split(), "rows": dist}, plazo), desde="2026-01-01", hasta="2026-12-24")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Gestacion(Pagina):
    def ver(self, d):
        return self.correr(f"""const cfgs = {{}}; let oculto = false; document.getElementById('gs-cuerpo').hidden = true;
            globalThis.dibujar = (id, r, cfg) => {{ oculto ||= els['gs-cuerpo'].hidden; cfgs[id] = cfg.data; return {{ destroy() {{}} }}; }};
            gsDatos = {json.dumps(d)}; pintarGestacion();
            console.log(JSON.stringify({{ cifras: els['gs-cifras'].innerHTML, aviso: els['gs-aviso'].textContent, oculto, cfgs,
              detalle: els['gs-detalle'].hidden, tabla: els['gs-tabla'] ? els['gs-tabla'].innerHTML : '' }}));""")

    def test_dice_para_que_lado_se_corren_las_fechas(self):
        r = self.ver(gest())
        self.assertIn("antes de lo previsto", r["cifras"])
        self.assertIn("más tarde", r["aviso"])
        r = self.ver(gest(plazo=270))
        self.assertIn("después de lo previsto", r["cifras"])
        self.assertIn("más temprano", r["aviso"])
        self.assertEqual(self.ver(gest(plazo=276))["aviso"], "")

    def test_los_adelantados_y_los_huecos_de_la_distribucion(self):
        r = self.ver(gest())
        self.assertRegex(r["cifras"], r"10 días antes o más</h3><p><b>10<")
        dist = r["cfgs"]["chart-gs-dist"]
        self.assertEqual(dist["labels"], list(range(250, 279)))            # día por día, también los que no tienen partos
        self.assertEqual(sum(dist["datasets"][0]["data"]) + sum(dist["datasets"][1]["data"]), 103)
        self.assertFalse(r["oculto"])

    def test_un_mes_con_pocos_partos_no_se_dibuja_y_esta_en_la_tabla(self):
        r = self.ver(gest())
        self.assertEqual(r["cfgs"]["chart-gs-mes"]["datasets"][0]["data"], [277.4, None])
        self.assertIn("jun-26", r["tabla"])

    def test_sin_partos_lo_dice(self):
        r = self.ver(gest([], []))
        self.assertTrue(r["detalle"])
        self.assertEqual(r["cfgs"], {})
        self.assertIn("No hay partos", r["aviso"])

    def test_la_respuesta_vieja_no_pisa_a_la_nueva(self):
        r = self.correr(f"""globalThis.dibujar = () => ({{ destroy() {{}} }}); reproRebanos = [];
            const sueltas = []; responder = () => new Promise(si => sueltas.push(si));
            const vieja = cargarGestacion(); await pausa(); const nueva = cargarGestacion(); await pausa();
            sueltas[1]({json.dumps(gest(plazo=275))}); await nueva; sueltas[0]({json.dumps(gest())}); await vieja;
            console.log(JSON.stringify(gsDatos.resumen.dias_configurados));""")
        self.assertEqual(r, 275)


def proyectado(partos_prev, kg=(), hoy=datetime.date(2026, 12, 24), descartadas=(0, 0), gestacion=280):
    t = lambda cols, filas: {"columns": cols, "rows": [list(f) for f in filas]}  # noqa: E731
    d = proyeccion.analizar(t(["lactantes"], [[1000]]), t(["mes", "vacas", "novillas"], []), t(["mes", "vacas", "novillas"], partos_prev),
                            t(["mes", "salidas"], []), t(["mes", "kg_vaca_dia"], kg), t(["a", "b"], [descartadas]), t(["mes", "lactantes"], []),
                            "2026-11", "2027-09", hoy, gestacion, 50)
    return json.loads(json.dumps(dict(d, desde="2026-11", hasta="2027-09")))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ProyeccionDeRebanos(Pagina):
    def ver(self, d):
        return self.correr(f"""globalThis.menosDias = (f, n) => new Date(Date.parse(f) - n * 864e5).toISOString().slice(0, 10);
            els['proy-cuerpo'] = {{ hidden: true }}; let oculto = null; const cfgs = [];
            globalThis.dibujar = (id, r, c) => {{ oculto = els['proy-cuerpo'].hidden; cfgs.push(c); return {{ destroy() {{}} }}; }};
            pintarProyeccion({json.dumps(d)});
            const x = Object.fromEntries(['cifras', 'alerta', 'tabla'].map(k => [k, els['proy-' + k].innerHTML]));
            console.log(JSON.stringify({{ ...x, aviso: els['proy-aviso'].textContent, plazos: els['proy-plazos'].textContent, prod: els['proy-prod'].hidden, oculto,
              cortes: cfgs[0].data.labels.map((_, i) => !!cfgs[0].data.datasets[0].segment.borderDash({{ p1DataIndex: i }})),
              series: cfgs.map(c => c.data.datasets.map(s => s.data)) }}));""")

    def test_los_meses_que_dependen_de_prenieces_sin_confirmar_no_entran_en_las_cifras(self):
        # Vie 24/12/2026 + 280 − 45 − 50 = 185 días: completos hasta may-27.
        r = self.ver(proyectado([("2027-02", 30, 10), ("2027-05", 20, 0), ("2027-08", 500, 0)]))
        self.assertEqual(r["cortes"], [False] * 7 + [True] * 4)
        self.assertIn("En ordeñe en may-27", r["cifras"])
        self.assertIn("50 de vacas y 10 de novillas", r["cifras"])
        self.assertIn("<b>60</b>", r["cifras"])
        self.assertIn("Desde jun-27 la cuenta está incompleta", r["aviso"])
        self.assertEqual(r["tabla"].count("incompleto"), 4)
        self.assertFalse(r["oculto"])

    def test_sin_partos_previstos_no_dice_que_sigue_igual(self):
        r = self.ver(proyectado([]))
        self.assertIn("No hay partos previstos", r["aviso"])
        self.assertNotIn("Las mismas que hoy", r["cifras"])

    def test_la_tabla_tiene_las_mismas_columnas_en_todas_las_filas(self):
        filas = re.findall(r"<tr.*?</tr>", self.ver(proyectado([("2027-02", 30, 10)], kg=[("2026-01", 30.0)]))["tabla"], re.S)
        self.assertEqual({len(re.findall(r"<t[hd]>", f)) for f in filas}, {10})

    def test_usa_los_plazos_del_tambo(self):
        r = self.ver(proyectado([], gestacion=276))
        self.assertIn("276 días de gestación y 50 de seca", r["plazos"])

    def test_un_mes_sin_kilos_no_es_un_mes_sin_leche(self):
        r = self.ver(proyectado([], kg=[("2026-01", 30.0)]))
        self.assertEqual([v is None for v in r["series"][1][0]], [i != 2 for i in range(11)])
        self.assertTrue(self.ver(proyectado([]))["prod"])

    def test_las_que_salen_del_ordenie_van_hacia_abajo(self):
        r = self.ver(proyectado([("2027-02", 30, 10)]))
        entran, _, secan, _ = r["series"][2]
        self.assertEqual(max(entran), 30)
        self.assertLess(min(secan), 0)

    def test_prenieces_descartadas_y_sin_restos(self):
        r = self.ver(proyectado([], descartadas=(19, 920)))
        self.assertIn("19 de 920 preñeces quedaron afuera", r["alerta"])
        self.assertEqual(self.ver(proyectado([]))["alerta"], "")
        self.assertNotRegex(json.dumps({k: r[k] for k in ("cifras", "tabla", "aviso")}), r"undefined|NaN| · |null")


if __name__ == "__main__":
    unittest.main()
