# -*- coding: utf-8 -*-
"""Consultas e IA: el JavaScript real en Node, con el veredicto real de `veredicto_baja` sobre vacas inventadas.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_consultas_pantalla -v
"""
import datetime
import json
import random
import re
import unittest

import consultas
from tests import test_diagnostico_baja as TD
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import NODE, _js
from tests.test_salud_resumen import _funcion, _node

RODEOS = {1: "Rodeo 1", 2: "Rodeo 2", 3: "Rodeo 3", 4: "Rodeo 4 - Baja", 5: "Rodeo 5"}


def el_diagnostico():
    """1.400 vacas: el sábado 07/11 cada una rindió menos, sobre todo en el Rodeo 3, y el tercer ordeño arrancó tarde."""
    R = random.Random(4)
    base = {v: (1 + v % 5, 34 + 6 * R.random()) for v in range(1400)}
    por_dia = {}
    for f in TD._fechas("2026-10-31", "2026-11-07"):
        mal = f == "2026-11-07"
        por_dia[f] = [(v, g, round(kg * R.uniform(.96, 1.04) * ((.82 if g == 3 else .95) if mal else 1), 1)) for v, (g, kg) in base.items()]

    def extra(s):
        if "FROM AbstractGroup" in s:
            return [[g, nombre, g] for g, nombre in RODEOS.items()]
        if "sm.SessionNo AS sesion" in s:
            filas = []
            for f in por_dia:
                for n, (h, kg) in enumerate(((0, 17500), (8, 18600), (16, 15800)), 1):
                    tarde = f == "2026-11-07" and n == 3
                    ini = datetime.datetime.fromisoformat(f) + datetime.timedelta(hours=h + 2 * tarde, minutes=20)
                    filas.append([f, n, 1390, kg - 2600 * tarde, ini, ini + datetime.timedelta(hours=4), 5.0, 2.0])
            return filas
        return []
    with TD.mock.patch.object(TD.dg, "_consumos_mixer", lambda *a: (None, "sin mixer en la prueba")):
        r = TD._analizar(TD._filas_vacas(por_dia), extra, bd="2026-10-31", bh="2026-11-06",
                         ith={f: {"max": 66 + i % 3, "prom": 60} for i, f in enumerate(por_dia)})
    return dict(r, id="abc", estado="listo", segundos=6, error=None)


def la_consulta(cual="produccion_30d"):
    cual = cual if cual in consultas.CONSULTAS else "top_vacas"
    c = consultas.CONSULTAS[cual]
    hoy = datetime.date(2026, 12, 26)
    datos = {
        "estado_reproductivo": (["estado", "vacas"], [["Preñadas", 912], ["Inseminadas (sin confirmar)", 401], ["Vacías", 330], ["En secado", 188]]),
        "partos_12m": (["mes", "partos"], [[f"2026-{m:02d}", 90 + 13 * m % 40] for m in range(1, 13)]),
        "alerta_conductividad": (["vaca", "conductividad_relativa_max", "kg_promedio_ordeno", "ordenos", "ultimo_dia"],
                                 [[1500 + i, 140 - i, 12.4 + i / 10, 8, "2026-12-26"] for i in range(12)]),
        "produccion_30d": (["fecha", "kg_leche", "vacas_ordenadas"],
                           [[(hoy - datetime.timedelta(days=d)).isoformat(), 64000 + 700 * (d % 5), 1640 + d % 7] for d in range(29, -1, -1)]),
    }
    columnas, filas = datos.get(cual, (["vaca", "kg_promedio_dia", "lactancia", "dias_en_leche"], [[str(1800 + i), 61.2 - i, 3, 1080 if not i else 90] for i in range(20)]))
    return {"titulo": c["titulo"], "grafica": c["grafica"], "sql": c["sql"].strip(), "columns": columnas, "rows": filas, "truncated": False}


EL_AGENTE = {"respuesta": "## Cómo viene la leche\nEl promedio de la última semana fue de **38,4 kg por vaca**.\n\n[[g1]]\n\n"
             "| Vaca | Kg por día | Motivo |\n|---|---|---|\n| 1835 | 22,1 | Bajó más de un tercio |\n| 1702 | 25,4 | Conductividad alta |\n\n"
             "- Mirá primero las dos de la tabla.", "mensajes": [{"role": "user", "content": "x"}],
             "graficos": [{"id": "g1", "tipo": "line", "titulo": "Kg por vaca", "unidad": "kg", "etiquetas": ["dom 20/12", "lun 21/12", "mar 22/12"],
                           "series": [{"nombre": "Kg por vaca", "valores": [38.1, 38.9, 38.2]}], "valores_sin_origen": [38.2]}]}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ConsultasEIA(unittest.TestCase):
    def correr(self, pasos, pedir="async () => ({})"):
        diag = _js("por_que_cambio")
        diag = diag[:diag.index("let ordenoData")]
        codigo = (DOM + """
            globalThis.ia_disp = true; globalThis.SERIES = ['#0','#1','#2','#3','#4','#5','#6','#7'];
            globalThis.esColumnaDeVaca = c => c.toLowerCase() === 'vaca';
            globalThis.isoLocal = d => d.toISOString().slice(0, 10); globalThis.hoyISO = () => '2026-11-08';
            const graficos = {}, impresos = [];
            globalThis.Chart = class { constructor(cv, cfg) { graficos[cv.id || 'chat'] = cfg; } destroy() { impresos.push('destruido'); } static getChart() { return null; } };
            globalThis.dibujar = (id, ref, cfg) => (graficos[id] = cfg);
            const real = document.getElementById;
            const nodo = id => { const e = real(id); e.focus ??= () => {}; e.querySelectorAll ??= () => []; e.scrollIntoView ??= () => {};
              e.appendChild ??= h => { (e.hijos ??= []).push(h); }; e.remove ??= () => { e.sacado = true; }; e.setAttribute ??= () => {}; return e; };
            document.getElementById = nodo;
            document.querySelector = s => nodo(s); document.querySelectorAll = () => [];
            let suelto = 0; document.createElement = t => nodo('nuevo-' + t + ++suelto);
            window.addEventListener = () => {};
            const pedidos = []; const pedir = """ + pedir + """;
            globalThis.pedirJSON = async (url, o) => { pedidos.push([url, o?.body ? JSON.parse(o.body) : null]); return pedir(url, o); };
            """ + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {", "function construirGrafica(data, spec) {",
                                               "function consultaColumna(c) {", "function consultaValor(v) {", "function pintarTabla(data) {",
                                               "function mostrarResultado(res) {", "function estado(msg, esError) {"))
            + "let chartRes, ultimoResultado = null;\n" + _js("agente_ia") + diag + "(async () => {" + pasos + "})();")
        return json.loads(_node(codigo))

    def test_la_tabla_se_lee_y_no_deja_pasar_etiquetas(self):
        res = {"titulo": "t", "columns": ["vaca", "kg_promedio_dia", "ultimo_dia", "nombre"], "rows": [[1835, 1234.56, "2026-12-26", MALO], [1, None, None, "x"]],
               "grafica": {"tipo": "table"}, "truncated": True}
        r = self.correr("mostrarResultado(%s); console.log(JSON.stringify([els['res-tabla'].innerHTML, els['res-supuestos'].textContent]));" % json.dumps(res))
        self.assertIn("Kg promedio dia", r[0])
        self.assertIn("1.234,6", r[0])
        self.assertIn("sáb 26/12/2026", r[0])
        self.assertIn("sin dato", r[0])
        self.assertNotIn(MALO, r[0])
        self.assertIn("las primeras 2 filas", r[1])          # antes el aviso se borraba apenas se escribía

    def test_los_meses_y_las_columnas_del_grafico_van_escritos(self):
        r = self.correr("mostrarResultado(%s); console.log(JSON.stringify(graficos['chart-res'].data));" % json.dumps(la_consulta("partos_12m")))
        self.assertEqual(r["labels"][0], "ene 2026")
        self.assertEqual(r["datasets"][0]["label"], "Partos")

    def test_una_lista_de_consultas_con_etiquetas_se_escapa(self):
        r = self.correr("await cargarPredefinidas(); console.log(JSON.stringify(els['sel-consulta'].innerHTML));",
                        "async () => [{ id: 'a', titulo: %s }]" % json.dumps(MALO))
        self.assertNotIn(MALO, r)

    def test_una_consulta_que_llega_despues_de_cambiar_de_tambo_no_se_pinta(self):
        r = self.correr("""els['resultado'] = nodo('resultado'); els['resultado'].hidden = true; els['sel-consulta'] = nodo('sel-consulta');
            const p = escuchas['btn-consulta:click']();
            const mientras = els['btn-consulta'].disabled;
            tamboActual = 'b'; olvidarConsultas(); await p;
            console.log(JSON.stringify([mientras, els['resultado'].hidden, ultimoResultado, els['btn-consulta'].disabled, els['estado'].textContent]));""",
                        "async () => { await pausa(); return %s; }" % json.dumps(la_consulta()))
        self.assertEqual(r, [True, True, None, False, ""])

    def test_el_chat_no_lleva_la_conversacion_de_un_tambo_al_otro(self):
        r = self.correr("""agenteAgregarMensaje = (rol, texto) => { impresos.push(rol + ':' + texto); return { remove() {} }; };
            nodo('agente-input').value = 'uno'; await agentePreguntar();
            const guardado = agenteMensajes.length;
            nodo('agente-input').value = 'dos'; const tarde = agentePreguntar();
            tamboActual = 'b'; olvidarConsultas();
            nodo('agente-input').value = 'tres'; const nueva = agentePreguntar();      // no espera a la del tambo anterior
            await Promise.all([tarde, nueva]);
            console.log(JSON.stringify([guardado, pedidos.map(p => [p[0].split('=')[1], p[1].pregunta, p[1].mensajes.length]),
              impresos.filter(x => x === 'bot:listo').length, els['agente-enviar'].disabled]));""",
                        "async () => { await pausa(); return { respuesta: 'listo', mensajes: [1, 2] }; }")
        self.assertEqual(r, [2, [["a", "uno", 0], ["a", "dos", 2], ["b", "tres", 0]], 2, False])

    def test_un_analisis_en_curso_se_abandona_al_cambiar_de_tambo(self):
        r = self.correr("""nodo('diag-resultado').hidden = true;
            const p = escuchas['diag-analizar:click'](); await pausa(); await pausa();
            tamboActual = 'b'; olvidarConsultas(); await p; await pausa(); await pausa(); await pausa();
            console.log(JSON.stringify([els['diag-resultado'].hidden, els['diag-estado'].textContent, els['diag-analizar'].disabled]));""",
                        "async url => { await pausa(); await pausa(); return url.includes('baja/') ? %s : { id: 'abc' }; }" % json.dumps(el_diagnostico()))
        self.assertEqual(r, [True, "", False])

    def test_el_analisis_se_lee_sin_simbolos_y_dice_que_dias_compara(self):
        r = self.correr("""diagPedido = { dia: '2026-11-07', desde: '2026-10-31', hasta: '2026-11-06' };
            diagPintar(%s);
            console.log(JSON.stringify([els['diag-veredicto'].innerHTML + els['diag-sintomas'].innerHTML + els['diag-causas'].innerHTML,
              Object.fromEntries(Object.entries(graficos).map(([k, g]) => [k, g.data]))]));""" % json.dumps(el_diagnostico()))
        html, g = r
        texto = re.sub(r"<[^>]+>", " ", html)
        self.assertIn("sáb 07/11/2026, contra el promedio del sáb 31/10/2026 al vie 06/11/2026", texto)
        for feo in (" · ", " — ", "->", "--", "~", " %", "(s)", "undefined", "null", "NaN"):
            self.assertNotIn(feo, texto)
        self.assertRegex(texto, r"Rodeo 3")
        self.assertEqual(g["diag-ch-linea"]["labels"][-1], "sáb 07/11")
        self.assertEqual(g["diag-ch-ordenos"]["labels"][2], ["3.º", "18:20"])

    def test_un_texto_del_servidor_con_etiquetas_no_entra(self):
        d = el_diagnostico()
        d["veredicto"]["titular"] = d["veredicto"]["contexto"][0] = MALO
        for c in d["veredicto"]["causas"] + d["veredicto"]["sintomas"]:
            c.update(titulo=MALO, evidencia=[MALO], revisar=MALO, peso=MALO)
        r = self.correr("diagPintar(%s); console.log(JSON.stringify(els['diag-veredicto'].innerHTML + els['diag-sintomas'].innerHTML + els['diag-causas'].innerHTML));" % json.dumps(d))
        self.assertNotIn(MALO, r)

    def test_los_miles_no_se_vuelven_decimales(self):
        r = self.correr("console.log(JSON.stringify([diagTexto('1.864 vacas (-2,3 %)'), diagTexto('67 contra 66.85714285714286'), diagTexto('1 unidad(es) y 3 boca(s)'), diagTexto('empezó a las 18:20 (lo normal es ~16:20)')]));")
        self.assertEqual(r, ["1.864 vacas (-2,3%)", "67 contra 66,9", "1 unidad y 3 bocas", "empezó a las 18:20 (lo normal es a las 16:20)"])


if __name__ == "__main__":
    unittest.main()
