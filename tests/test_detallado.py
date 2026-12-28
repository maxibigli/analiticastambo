"""«Rutina de ordeño › Análisis detallado»: las cuentas, las consultas, la ruta y la pantalla. Sin red ni base de DelPro.

    python -m unittest tests.test_detallado -v
"""
import datetime as dt
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import pagina_web  # noqa: F401  (deja la raíz en el camino)

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import auth
import db
import detallado
import dia_tambo
from salas import convencional, rotativa
from tests.test_rotativa_dibujo import NODE

DIA = "2026-12-26"
ROTATIVA, ESPINA = "ponderosa_local", "lamartina_local"


def fila(**k):
    return [k.get(c) for c in detallado.COLUMNAS]


def ordeno(dia=DIA, hora=4, vueltas=5, por_vuelta=6, sesion=1, bajo=0, **cambios):
    """Una rotativa: una vaca cada 10 s; `cambios` = {número de vaca: columnas}."""
    t0, filas = dt.datetime.fromisoformat(dia) + dt.timedelta(hours=hora), []
    for i in range(vueltas * por_vuelta):
        t = t0 + dt.timedelta(seconds=10 * i)
        datos = {"puesto": i % por_vuelta + 1, "rp": 1000 + i, "grupo": 1, "turno": 1, "hora_id": t, "hora_creacion": t,
                 "hora_pezonera": t + dt.timedelta(seconds=30), "hora_leche": t + dt.timedelta(seconds=40),
                 "hora_fin": t + dt.timedelta(seconds=340), "flujo": 2.0 + bajo, "rotacion": 100 + i // por_vuelta,
                 "sesion_parlor": sesion, **{e: 0 for e in detallado.EVENTOS}, "id_manual": None}
        datos.update(cambios.get(f"v{i}", {}))
        filas.append(fila(**datos))
    return filas


def analizar(filas, sala="rotativa", dia=DIA, **k):
    return detallado.analizar_dia(detallado.COLUMNAS, filas, dia, sala, nombres={1: "Rodeo 1"}, **k)


class Cuentas(unittest.TestCase):
    def test_una_vuelta(self):
        s = analizar(ordeno(v1={"patadas": 2, "alarma_sangre": 1}, v2={"patadas": 1}))[0]
        self.assertEqual((s["numero"], s["vacas"], len(s["lotes"])), (1, 30, 5))
        l = s["lotes"][0]
        self.assertEqual((l["numero"], l["vacas"], l["rodeo"]), (1, 6, "Rodeo 1"))
        v = l["valores"]
        self.assertEqual((v["carga"], v["arranques"], v["ordeno"]), (0.83, 0.83, 5.83))       # 50 s; 50 + 300 s
        self.assertEqual((v["colocacion"], v["duracion"], v["flujo"], v["inactividad"]), (0.5, 5.0, 2.0, 0))
        self.assertEqual((v["patadas"], v["alarma_sangre"], v["bloqueos"]), (3, 1, 0))
        self.assertEqual([(x["rp"], x["eventos"]) for x in l["con_eventos"]], [(1001, {"patadas": 2, "alarma_sangre": 1}), (1002, {"patadas": 1})])

    def test_lo_que_la_sala_no_registra_es_sin_dato_y_no_cero(self):
        self.assertIsNone(analizar(ordeno())[0]["lotes"][0]["valores"]["id_manual"])

    def test_la_pausa_es_de_la_vuelta_que_empieza(self):
        filas = ordeno()
        for f in filas[12:]:
            for c in ("hora_id", "hora_creacion", "hora_pezonera", "hora_leche", "hora_fin"):
                i = detallado.COLUMNAS.index(c)
                f[i] += dt.timedelta(minutes=4)
        s = analizar(filas)[0]
        self.assertEqual([l["valores"]["inactividad"] for l in s["lotes"]], [0, 0, 4.17, 0, 0])

    def test_sin_identificar_cuenta_como_ordeno_pero_no_en_la_colocacion(self):
        l = analizar(ordeno(v3={"rp": 0, "hora_id": None, "patadas": 1}))[0]["lotes"][0]
        self.assertEqual((l["vacas"], l["sin_identificar"], l["valores"]["colocacion"]), (6, 1, 0.5))
        self.assertIsNone(l["con_eventos"][0]["rp"])

    def test_sin_vuelta_se_avisa(self):
        s = analizar(ordeno(v3={"rotacion": None}))[0]
        self.assertEqual((s["sin_lote"], sum(l["vacas"] for l in s["lotes"])), (1, 29))

    def test_el_ordeno_que_cruza_la_medianoche_es_uno_solo(self):
        filas = ordeno("2026-12-25", hora=23.99, vueltas=20)
        self.assertEqual(len(analizar(filas)), 1)
        self.assertEqual(analizar(filas, dia="2026-12-25"), [])

    def test_la_hora_de_corte_del_tambo(self):
        filas = ordeno(hora=2)
        self.assertEqual(analizar(filas, corte=9), [])
        self.assertEqual(len(analizar(filas, dia="2026-12-25", corte=9)), 1)


def espina(fin=True):
    """Dos lados que se alternan: lado 1 a los 0 y 20 min, lado 2 a los 10."""
    filas, t0 = [], dt.datetime.fromisoformat(DIA) + dt.timedelta(hours=5)
    for tanda, (lado, minuto) in enumerate(((1, 0), (2, 10), (1, 20))):
        for i in range(8):
            t = t0 + dt.timedelta(minutes=minuto, seconds=10 * i)
            filas.append(fila(puesto=i + 1, rp=100 * tanda + i + 1, grupo=1, hora_id=t, hora_creacion=t, hora_pezonera=t + dt.timedelta(seconds=20),
                              hora_leche=t + dt.timedelta(seconds=20), hora_fin=t + dt.timedelta(minutes=6) if fin else None,
                              lado=lado, bloque=tanda, flujo=2.0, **{e: 0 for e in detallado.EVENTOS if e != "segunda_vuelta"}))
    return filas


class Mangadas(unittest.TestCase):
    def test_una_por_cada_vez_que_se_llena_un_lado(self):
        s = analizar(espina(), "convencional")[0]
        self.assertEqual([(l["lado"], l["vacas"]) for l in s["lotes"]], [(1, 8), (2, 8), (1, 8)])
        self.assertIsNone(s["lotes"][0]["valores"]["segunda_vuelta"])
        self.assertEqual([l["valores"]["inactividad"] for l in s["lotes"]], [0, 0, 0])        # la espera del otro lado no cuenta

    def test_una_vaca_sin_fin_no_se_pierde_ni_abre_otra(self):
        filas = espina()
        filas[7][detallado.COLUMNAS.index("hora_fin")] = None
        self.assertEqual([l["vacas"] for l in analizar(filas, "convencional")[0]["lotes"]], [8, 8, 8])

    def test_sin_ningun_fin_van_por_la_tanda_de_la_maquina(self):
        s = analizar(espina(fin=False), "convencional")[0]
        self.assertEqual([l["vacas"] for l in s["lotes"]], [8, 8, 8])
        self.assertEqual(s["pct_con_fin"], 0)
        self.assertIsNone(s["lotes"][0]["valores"]["duracion"])


class Comparacion(unittest.TestCase):
    def dias(self, n, **k):
        salida = {}
        for i in range(1, n + 1):
            d = (dt.date.fromisoformat(DIA) - dt.timedelta(days=i)).isoformat()
            salida[d] = analizar(ordeno(d, bajo=i, **k), dia=d)
        return salida

    def test_promedio_de_la_misma_vuelta(self):
        s = analizar(ordeno())[0]
        c = detallado.comparar(s, DIA, self.dias(3))
        self.assertEqual((len(c["dias"]), len(c["lotes"]), c["lotes"][0]["flujo"]), (3, 5, 4.0))

    def test_con_dos_dias_no_hay_habitual(self):
        self.assertIsNone(detallado.comparar(analizar(ordeno())[0], DIA, self.dias(2))["lotes"][0]["flujo"])

    def test_un_dia_sin_ese_ordeno_no_se_compara_con_otro_turno(self):
        s = analizar(ordeno(hora=4))[0]
        self.assertEqual(detallado.comparar(s, DIA, self.dias(3, hora=12))["dias"], [])
        self.assertEqual(detallado.comparar(s, DIA, {"2026-12-25": []})["dias"], [])

    def test_la_vuelta_que_los_otros_dias_no_tuvieron_queda_sin_habitual(self):
        c = detallado.comparar(analizar(ordeno(vueltas=7))[0], DIA, self.dias(3))
        self.assertEqual(len(c["lotes"]), 7)
        self.assertIsNone(c["lotes"][6]["flujo"])


class Consultas(unittest.TestCase):
    def test_solo_lectura_y_con_todas_las_columnas(self):
        for sala, tablas in ((rotativa, ()), (rotativa, ("MilkingDeviceVisit",)), (rotativa, ("CMSDeviceVisit",)), (convencional, ())):
            with self.subTest(sala=sala.NOMBRE, tablas=tablas):
                sql = sala.sql_detallado(DIA, DIA, tablas)
                db.validate_sql(dia_tambo.traducir(sql, 9))
                self.assertEqual(re.findall(r"\bAS (\w+)(?=,|\s+FROM)", sql), detallado.COLUMNAS)
                self.assertIn("OPTION (MAXDOP 1", sql)
                self.assertNotIn("IDTime IS NOT NULL", sql)
                with self.assertRaises(ValueError):
                    sala.sql_detallado("2026-12-26'; DROP", DIA)
        db.validate_sql(rotativa.SQL_COLUMNAS_DETALLADO)


class Ruta(unittest.TestCase):
    def setUp(self):
        self.dias, self.error, carpeta = [], None, tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for p in (mock.patch.object(app.db, "run_query", self.consulta), mock.patch.dict(app._cache, clear=True),
                  mock.patch.dict(app._fallos, clear=True), mock.patch.dict(app._motivos, clear=True),
                  mock.patch.dict(rutas.rutina._tablas_con_manual, clear=True),
                  mock.patch.object(app, "_max_sesiones", lambda t: 3), mock.patch.object(app, "_nombres_grupos", lambda t: {1: "Rodeo 1"}),
                  mock.patch.object(dia_tambo, "hora", lambda t: 0),
                  mock.patch.object(threading.Thread, "start", lambda h: h.run())):
            p.start()
            self.addCleanup(p.stop)

    def consulta(self, sql, *a, **k):
        if "INFORMATION_SCHEMA" in sql:
            return {"columns": ["TABLE_NAME", "COLUMN_NAME"], "rows": [["MilkingDeviceVisit", "ManualID"]]}
        d = re.search(r"DESDE_CORTE\('([\d-]+)'\)", sql).group(1)
        self.dias.append(d)
        if self.error:
            raise self.error
        self.assertIn("m.ManualID", sql)
        return {"columns": detallado.COLUMNAS, "rows": ordeno(d), "truncated": False}

    def cliente(self, rol="admin"):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = "prueba", rol
        return c

    def pedir(self, c, **p):
        return c.get("/api/rutina/detallado", query_string={"tambo": ROTATIVA, "fecha": DIA, **p})

    def test_primero_el_ordeno_y_despues_la_comparacion(self):
        c = self.cliente()
        self.assertEqual(self.pedir(c).status_code, 202)
        r = self.pedir(c, comparar="1").get_json()
        self.assertEqual((r["sala"], len(r["sesiones"]), len(r["medidas"]), r["comparacion"]["leyendo"]), ("rotativa", 1, 18, 7))
        r = self.pedir(c, comparar="1").get_json()
        self.assertEqual((r["comparacion"], len(r["sesiones"][0]["habitual"]["dias"])), ({"leyendo": 0, "fallo": None}, 7))
        self.assertEqual(len(self.dias), 8)
        self.assertIsNone(self.pedir(c).get_json()["comparacion"])

    def test_fechas_malas_y_operario(self):
        for f in ("2026-13-01", "abc", "0001-01-01"):
            self.assertEqual(self.pedir(self.cliente(), fecha=f).status_code, 400)
        self.assertEqual(self.pedir(self.cliente("operario")).status_code, 403)
        self.assertEqual(self.dias, [])
        self.assertIn("detallado", auth.PAGINAS_POR_ROL["admin"])
        self.assertNotIn("detallado", auth.PAGINAS_POR_ROL["operario"])

    def test_si_falla_lo_dice_y_deja_de_insistir(self):
        self.error = RuntimeError("x")
        c = self.cliente()
        self.pedir(c), self.pedir(c)
        r = self.pedir(c)
        self.assertEqual(r.status_code, 503)
        self.assertIn("No se pudo leer", r.get_json()["error"])
        self.assertEqual(len(self.dias), 2)

    def test_si_falla_la_comparacion_el_ordeno_se_ve_igual(self):
        c = self.cliente()
        self.pedir(c)
        self.error = RuntimeError("x")
        for _ in range(3):
            r = self.pedir(c, comparar="1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["comparacion"]["leyendo"], 0)
        self.assertTrue(r.get_json()["comparacion"]["fallo"])


def respuesta(nombre="Rodeo 1"):
    ses = detallado.analizar_dia(detallado.COLUMNAS, ordeno(v1={"patadas": 2}), DIA, "rotativa", nombres={1: nombre})
    ant = Comparacion().dias(3)
    return {"fecha": DIA, "sala": "rotativa", "medidas": detallado.medidas(), "truncado": False, "min_dias": 3,
            "comparacion": {"leyendo": 0, "fallo": None}, "sesiones": [{**s, "habitual": detallado.comparar(s, DIA, ant)} for s in ses]}


MUNDO = r"""
const datos = JSON.parse(require('fs').readFileSync(0, 'utf8')), els = {}, hechos = [];
const nodo = id => ({ id, innerHTML: '', textContent: '', hidden: false, value: '', checked: id === 'det-comparar', oyentes: {},
  querySelectorAll: () => [], scrollIntoView() {}, setAttribute() {}, addEventListener(e, f) { this.oyentes[e] = f; } });
const document = { getElementById: id => els[id] || (els[id] = nodo(id)) }, window = {};
let tamboActual = 'uno', soltar = null;
const pedirJSON = url => new Promise(ok => { soltar = () => ok(datos); });
const SERIES = ['a','b','c','d','e','f','g','h'], css = v => v, enlaceRP = v => v ? `<a>${Number(v)}</a>` : null;
const escHtml = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const baseOpts = () => ({ plugins: {}, scales: { x: {}, y: {} } });
class Chart { constructor(el, c) { this.c = c; hechos.push([el.id, c.data.datasets.map(d => d.label)]); } destroy() {} draw() {} }
const respirar = () => new Promise(r => setImmediate(r));
const tocar = dataset => els['panel-detallado'].oyentes.click({ target: { closest: () => ({ dataset, setAttribute() {} }) } });
"""


@unittest.skipUnless(NODE, "sin Node.js")
class Pantalla(unittest.TestCase):
    def correr(self, guion, datos):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "_detallado.html"), encoding="utf-8") as f:
            codigo = re.search(r"<script>(.*)</script>", f.read(), re.S).group(1)
        r = subprocess.run([NODE, "-e", MUNDO + codigo + "(async () => {" + guion + "})();"], input=json.dumps(datos), capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_muestra_todo_lo_habitual_y_la_vuelta_elegida(self):
        els, hechos = self.correr("window.cargarDetallado(); soltar(); await respirar(); tocar({lote: '0'});"
                                  "console.log(JSON.stringify([Object.fromEntries(Object.entries(els).map(([k, v]) => [k, v.innerHTML])), hechos]));",
                                  respuesta())
        for m in detallado.medidas():
            self.assertIn(m["nombre"], els["det-tabla"])
        self.assertIn("ID. manual: sin dato", els["det-graficos"])
        self.assertIn("Patadas (2)", els["det-lote"])
        self.assertIn("vie 25/12", els["det-resumen"])
        self.assertIn(["det-chart-flujo", ["Flujo promedio", "Flujo promedio, lo habitual"]], hechos)

    def test_el_nombre_del_rodeo_va_escapado(self):
        t = self.correr("window.cargarDetallado(); soltar(); await respirar(); tocar({lote: '0'});"
                        "console.log(JSON.stringify(Object.values(els).map(e => e.innerHTML).join('')));", respuesta("<img src=x>"))
        self.assertNotIn("<img", t)
        self.assertIn("&lt;img", t)

    def test_lo_que_llega_tarde_de_otro_tambo_no_se_pinta(self):
        oculto, tabla = self.correr("window.cargarDetallado(); tamboActual = 'dos'; window.olvidarDetallado(); soltar(); await respirar();"
                                    "console.log(JSON.stringify([els['det-cuerpo'].hidden, els['det-tabla'].innerHTML]));", respuesta())
        self.assertEqual((oculto, tabla), (True, ""))


if __name__ == "__main__":
    unittest.main()
