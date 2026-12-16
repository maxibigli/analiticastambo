"""Salud del rodeo › «Condición corporal»: el DEL de cada vaca y la curva objetivo (mar 08/12/2026).

El DEL salía del último día con leche VÁLIDA: una recién parida todavía no tiene ninguno, así que quedaba «sin DEL»
o con el de la lactancia anterior (en la copia de La Ponderosa, 9 sin evaluar y la 16471 con 458 en vez de 1). La
curva y sus límites salen de DelPro (`BcsBreedGoals`, según la raza de cada vaca); la de referencia de LactIA queda
solo para una base que no la tenga.

Las consultas se corren SIN reescribirlas contra una base SQLite; solo se traduce lo propio de T-SQL (`a_sqlite`).
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import db
import salud

NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)
TAMBO = "ponderosa_local"


def a_sqlite(sql):
    sql = re.sub(r"OPTION\s*\([^)]*\)\s*$", "", sql.strip())
    sql = re.sub(r"CAST\((\w+(?:\.\w+)?) AS date\)", r"date(\1)", sql)
    return re.sub(r"CONVERT\(varchar\(10\), (\w+(?:\.\w+)?), 120\)", r"substr(\1, 1, 10)", sql)


def como_diccionarios(cur):
    columnas = [d[0] for d in cur.description]
    return [dict(zip(columnas, r)) for r in cur.fetchall()]


# --- El DEL de cada vaca -----------------------------------------------------

ANIMALES = [(1, 16471), (2, 7484), (3, 100)]                        # (OID, número de vaca)
SCORES = [(1, 3.72), (2, 2.65), (3, 3.0)]
# (animal, fecha, DEL, lactancia, leche válida, borrada)
DIAS = [
    (1, "2026-09-20", 458, 4, 1, None),      # su último día con leche válida es de la lactancia anterior
    (1, "2026-11-19", 1, 5, 0, None),        # recién parida
    (2, "2026-11-20", 2, 2, 0, None),        # ningún día con leche válida
    (3, "2026-11-19", 120, 3, 1, None),
    (3, "2026-11-20", 999, 9, 0, 1),         # fila borrada: no vale
]


def filas_de_la_pantalla():
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE AbstractGroup (OID INTEGER PRIMARY KEY, Name TEXT, GCRecord INTEGER);
        CREATE TABLE BasicAnimal (OID INTEGER PRIMARY KEY, Number INTEGER, [Group] INTEGER, GCRecord INTEGER, ExitDate TEXT, Breed INTEGER);
        CREATE TABLE BcsDailyData (Animal INTEGER, DateAndTime TEXT, BcsValue REAL);
        CREATE TABLE AnimalDaily (BasicAnimal INTEGER, [Date] TEXT, DIM INTEGER, LactationNumber INTEGER, IsYieldValid INTEGER, GCRecord INTEGER);
        CREATE TABLE AnimalReproductionInfo (Animal INTEGER, IsDryingOff INTEGER, IsPregnant INTEGER, IsInseminated INTEGER, GCRecord INTEGER);
        INSERT INTO AbstractGroup VALUES (10, 'Rodeo 1', NULL);
    """)
    con.executemany("INSERT INTO BasicAnimal VALUES (?, ?, 10, NULL, NULL, 3)", ANIMALES)
    con.executemany("INSERT INTO BcsDailyData VALUES (?, '2026-11-19 00:00:00', ?)", SCORES)
    con.executemany("INSERT INTO AnimalDaily VALUES (?, ?, ?, ?, ?, ?)", DIAS)
    filas = como_diccionarios(con.execute(a_sqlite(salud.sql_bcs_vacas("SELECT OID AS grupo FROM AbstractGroup"))))
    con.close()
    return {f["rp"]: f for f in filas}


class ElDelDeCadaVaca(unittest.TestCase):
    def setUp(self):
        self.filas = filas_de_la_pantalla()

    def test_la_recien_parida_no_arrastra_el_del_de_la_lactancia_anterior(self):
        self.assertEqual((self.filas[16471]["del"], self.filas[16471]["lactancia"]), (1, 5))

    def test_la_que_no_tiene_ningun_dia_con_leche_valida_igual_tiene_del(self):
        self.assertEqual(self.filas[7484]["del"], 2)

    def test_un_registro_borrado_no_cuenta(self):
        self.assertEqual((self.filas[100]["del"], self.filas[100]["lactancia"]), (120, 3))

    def test_cada_vaca_viene_con_su_raza(self):
        self.assertEqual(self.filas[100]["raza"], 3)


# --- La curva cargada en DelPro ----------------------------------------------

def curvas_de_delpro(escala_elegida="0"):
    """Corre `salud.SQL_BCS_CURVAS` sobre las tablas como las guarda DelPro."""
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE TextLookupItem (OID INTEGER PRIMARY KEY, ItemValue TEXT);
        CREATE TABLE BcsLactationStageData (OID INTEGER PRIMARY KEY, DSLC INTEGER, GCRecord INTEGER);
        CREATE TABLE BcsBreedModelMapping (Breed INTEGER, BcsBreedModel INTEGER, GCRecord INTEGER);
        CREATE TABLE BcsBreedGoals (BcsBreedModel INTEGER, LactationStageData INTEGER, GoalBcs REAL, MinBcs REAL,
                                    MaxBcs REAL, BcsScale INTEGER, GCRecord INTEGER);
        CREATE TABLE BcsScaleSetting (OID INTEGER PRIMARY KEY);
        CREATE TABLE AbstractSetting (OID INTEGER PRIMARY KEY, StoredValue TEXT);
        INSERT INTO TextLookupItem VALUES (3, 'Holstein Friesian'), (7, 'Jersey');
        INSERT INTO BcsLactationStageData VALUES (1, 100, NULL), (2, 0, NULL);          -- desordenadas a propósito
        INSERT INTO BcsBreedModelMapping VALUES (3, 646, NULL), (7, 648, NULL), (7, 646, 1);
        INSERT INTO BcsBreedGoals VALUES (646, 2, 3.5, 3.25, 3.75, 0, NULL), (646, 1, 2.75, 2.5, 3.0, 0, NULL),
                                         (648, 2, 3.25, 2.75, 3.5, 0, NULL), (648, 1, 3.0, 2.5, 3.5, 0, NULL),
                                         (646, 2, 9.0, 9.0, 9.0, 0, 1),                  -- borrada
                                         (646, 2, 7.0, 6.0, 8.0, 1, NULL);               -- de la otra escala
        INSERT INTO BcsScaleSetting VALUES (158);
    """)
    con.execute("INSERT INTO AbstractSetting VALUES (158, ?)", (escala_elegida,))
    filas = como_diccionarios(con.execute(a_sqlite(salud.SQL_BCS_CURVAS)))
    con.close()
    return [(f["raza"], f["raza_nombre"], f["del"], f["objetivo"], f["minimo"], f["maximo"]) for f in filas]


class LaConsultaDeLaCurva(unittest.TestCase):
    def test_trae_los_puntos_de_cada_raza_sin_lo_borrado_ni_la_otra_escala(self):
        self.assertEqual(curvas_de_delpro(), [
            (3, "Holstein Friesian", 0, 3.5, 3.25, 3.75), (3, "Holstein Friesian", 100, 2.75, 2.5, 3.0),
            (7, "Jersey", 0, 3.25, 2.75, 3.5), (7, "Jersey", 100, 3.0, 2.5, 3.5)])

    def test_usa_la_escala_que_tiene_elegida_el_tambo(self):
        self.assertEqual(curvas_de_delpro("1"), [(3, "Holstein Friesian", 0, 7.0, 6.0, 8.0)])

    def test_la_app_la_acepta_como_consulta_de_solo_lectura(self):
        self.assertTrue(db.validate_sql(salud.SQL_BCS_CURVAS))


# --- Cada vaca contra su curva -----------------------------------------------

def curva(raza, nombre, puntos):
    return [{"raza": raza, "raza_nombre": nombre, "del": d, "objetivo": o, "minimo": mn, "maximo": mx}
            for d, o, mn, mx in puntos]


# La que La Ponderosa tiene cargada (modelo 1 de DelPro) y una pareja distinta para otra raza.
PONDEROSA = [(-90, 3.5), (0, 3.5), (30, 3.0), (100, 2.75), (200, 3.0), (300, 3.25), (350, 3.5), (400, 3.5)]
HOLSTEIN = curva(3, "Holstein Friesian", [(d, v, v - 0.25, v + 0.25) for d, v in PONDEROSA])
JERSEY = curva(7, "Jersey", [(0, 3.25, 2.75, 3.5), (100, 3.0, 2.5, 3.5)])


def vaca(rp, raza, dim, score):
    return {"rp": rp, "raza": raza, "del": dim, "score": score}


def banda(v):
    return (v["objetivo"], v["banda_inf"], v["banda_sup"], v["fuera_de_rango"])


def mezcla():
    return [vaca(1, 3, 300, 3.49), vaca(2, 3, 300, 3.51), vaca(3, 7, 0, 2.8), vaca(4, 3, None, 3.0),
            vaca(5, 99, 100, 2.75), vaca(6, 3, 250, 3.0)]


class CadaVacaContraLaCurvaDeSuRaza(unittest.TestCase):
    def setUp(self):
        self.r = salud.evaluar_bcs(mezcla(), HOLSTEIN + JERSEY)
        self.vacas = {v["rp"]: v for v in self.r["vacas"]}

    def test_el_objetivo_y_los_limites_son_los_de_delpro_para_su_del(self):
        self.assertEqual(banda(self.vacas[1]), (3.25, 3.0, 3.5, False))
        self.assertEqual(banda(self.vacas[2]), (3.25, 3.0, 3.5, True))

    def test_entre_dos_puntos_se_interpola(self):
        self.assertEqual(banda(self.vacas[6]), (3.125, 2.875, 3.375, False))

    def test_otra_raza_va_contra_la_suya_aunque_sus_limites_sean_desparejos(self):
        self.assertEqual(banda(self.vacas[3]), (3.25, 2.75, 3.5, False))      # en la Holstein quedaba afuera

    def test_una_raza_sin_curva_usa_la_de_la_raza_mas_comun(self):
        self.assertEqual(banda(self.vacas[5]), (2.75, 2.5, 3.0, False))

    def test_sin_del_no_se_compara(self):
        self.assertEqual(banda(self.vacas[4]), (None, None, None, None))

    def test_dice_de_donde_salio_y_que_hay_mas_de_una_curva(self):
        self.assertEqual((self.r["fuente"], self.r["raza"], self.r["otras_curvas"], self.r["tolerancia"]),
                         ("delpro", "Holstein Friesian", True, None))

    def test_el_grafico_dibuja_la_de_la_raza_mas_comun(self):
        puntos = {p["del"]: p for p in self.r["curva"]}
        self.assertEqual((len(puntos), min(puntos), max(puntos)), (49, -30, 450))
        self.assertEqual(puntos[300], {"del": 300, "objetivo": 3.25, "banda_inf": 3.0, "banda_sup": 3.5})


class LaReferenciaQueSeMuestra(unittest.TestCase):
    def test_con_una_sola_curva_pareja_en_uso_es_un_mas_menos(self):
        r = salud.evaluar_bcs([vaca(1, 3, 300, 3.0), vaca(2, 3, 10, 3.0)], HOLSTEIN + JERSEY)
        self.assertEqual((r["tolerancia"], r["otras_curvas"]), (0.25, False))

    def test_si_cambian_la_curva_en_delpro_la_pantalla_la_sigue(self):
        cambiada = [dict(f, objetivo=3.4, minimo=3.3, maximo=3.6) if f["del"] == 300 else f for f in HOLSTEIN]
        r = salud.evaluar_bcs([vaca(1, 3, 300, 3.25)], cambiada)
        self.assertEqual(banda(r["vacas"][0]), (3.4, 3.3, 3.6, True))
        self.assertIsNone(r["tolerancia"])                                    # ya no es el mismo ± en todo DEL


class SinCurvaEnDelPro(unittest.TestCase):
    def test_usa_la_de_referencia_y_lo_dice(self):
        r = salud.evaluar_bcs([vaca(1, 3, 300, 3.51)], [])
        self.assertEqual(banda(r["vacas"][0]), (3.25, 3.0, 3.5, True))
        self.assertEqual((r["fuente"], r["raza"], r["otras_curvas"], r["tolerancia"]), ("lactia", None, False, 0.25))

    def test_la_de_referencia_da_lo_mismo_que_la_que_tiene_cargada_la_ponderosa(self):
        dels = range(-90, 460, 7)
        con = salud.evaluar_bcs([vaca(d, 3, d, 3.0) for d in dels], HOLSTEIN)
        sin = salud.evaluar_bcs([vaca(d, 3, d, 3.0) for d in dels], [])
        self.assertEqual([banda(v) for v in sin["vacas"]], [banda(v) for v in con["vacas"]])


# --- La ruta -----------------------------------------------------------------

COLUMNAS_VACAS = ["rp", "grupo", "del", "lactancia", "score", "fecha_score", "reproductivo", "raza"]
COLUMNAS_CURVA = ["raza", "raza_nombre", "del", "objetivo", "minimo", "maximo"]
VACAS = {"columns": COLUMNAS_VACAS, "rows": [[100, "Rodeo 1", 300, 2, 3.51, "2026-11-19", "Vacía", 3]]}
CURVA = {"columns": COLUMNAS_CURVA, "rows": [[f[c] for c in COLUMNAS_CURVA] for f in HOLSTEIN]}


class LaRuta(unittest.TestCase):
    def setUp(self):
        self.pedidas = []
        for objeto, nombre, nuevo in (
                (app, "_warmup", lambda *a, **k: None),
                (app, "_refresh_async", lambda tambo, consulta_id, sql=None: self.pedidas.append(consulta_id)),
                (app.db, "run_query", mock.MagicMock(side_effect=AssertionError("no se esperaba consultar la base")))):
            parche = mock.patch.object(objeto, nombre, nuevo)
            parche.start()
            self.addCleanup(parche.stop)
        for diccionario in (app._cache, app._errores_tabla):
            parche = mock.patch.dict(diccionario, clear=True)
            parche.start()
            self.addCleanup(parche.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"] = "prueba"
            sesion["rol"] = "admin"

    def guardar(self, consulta_id, valor):
        app._cache[app._clave(TAMBO, consulta_id)] = (time.time(), valor)

    def sin_tabla(self, consulta_id):
        app._errores_tabla[app._clave(TAMBO, consulta_id)] = "Invalid object name"

    def pedir(self):
        r = self.cliente.get(f"/api/salud/bcs_vacas?tambo={TAMBO}")
        return r.status_code, r.get_json()

    def test_compara_contra_la_curva_de_delpro(self):
        self.guardar("salud_bcs_vacas", VACAS)
        self.guardar("salud_bcs_curvas", CURVA)
        codigo, d = self.pedir()
        self.assertEqual((codigo, d["fuente"], d["vacas"][0]["fuera_de_rango"]), (200, "delpro", True))

    def test_la_primera_vez_pide_las_dos_cosas_juntas(self):
        codigo, d = self.pedir()
        self.assertEqual((codigo, d["calentando"]), (202, True))
        self.assertEqual(sorted(self.pedidas), ["salud_bcs_curvas", "salud_bcs_vacas"])

    def test_mientras_no_llega_la_curva_no_compara_contra_otra(self):
        self.guardar("salud_bcs_vacas", VACAS)
        codigo, d = self.pedir()
        self.assertEqual((codigo, d["calentando"]), (202, True))

    def test_una_base_sin_las_tablas_de_la_curva_usa_la_de_referencia(self):
        self.guardar("salud_bcs_vacas", VACAS)
        self.sin_tabla("salud_bcs_curvas")
        codigo, d = self.pedir()
        self.assertEqual((codigo, d["fuente"], len(d["vacas"])), (200, "lactia", 1))

    def test_sin_camara_sigue_diciendo_que_no_hay_datos(self):
        self.sin_tabla("salud_bcs_vacas")
        self.sin_tabla("salud_bcs_curvas")
        codigo, d = self.pedir()
        self.assertEqual((codigo, d.get("no_disponible")), (200, True))


# --- La pantalla -------------------------------------------------------------

@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaPantalla(unittest.TestCase):
    """La tarjeta de «Condición corporal» con el JavaScript real de la plantilla."""

    def pintar(self, respuesta, escrito=None, extra="null"):
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        funciones = html[html.index("let saludBcs = null"):html.index("document.getElementById('bcs-aplicar')")]
        with open(os.path.join(app.app.root_path, "static", "js", "enlace_ficha.js"), encoding="utf-8") as f:
            enlace = f.read()
        codigo = enlace.replace("function enlaceRP", "function enlaceRPReal") + """
            const els = {};
            const abiertas = [], abrirFichaCorta = rp => abiertas.push(rp);
            const el = id => els[id] || (els[id] = { value: '', innerHTML: '', textContent: '', dataset: {} });
            const document = { getElementById: el, querySelectorAll: () => ['Vacía'].map(r => ({ dataset: { repro: r } })) };
            let grafico = null;
            const dibujar = (id, anterior, config) => (grafico = config), css = () => '#000000', fmt = x => String(x);
            const enlaceRP = () => null;      // el número como texto: el enlace a la ficha se prueba en test_enlace_ficha
        """ + funciones + f"pintarSaludBcs({json.dumps(respuesta)});"
        if escrito:
            codigo += f"el('bcs-tolerancia').value = '{escrito}'; renderSaludBcs();"
        codigo += """
            const linea = nombre => grafico.data.datasets.find(d => d.label.startsWith(nombre));
            process.stdout.write(JSON.stringify({
              info: el('bcs-info').textContent, lista: el('bcs-fuera-cuerpo').innerHTML,
              fuente: el('bcs-fuente').textContent, referencia: el('bcs-referencia').textContent,
              casillero: el('bcs-tolerancia').value, banda: linea('Banda').label,
              inferior: linea('Banda inferior').data.find(p => p.x === 300).y,
              tarjeta: el('vu-bcs-val').textContent, extra: __EXTRA__ }));
        """.replace("__EXTRA__", extra)
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def respuesta(self, filas_curva, *vacas):
        r = salud.evaluar_bcs([dict(v, grupo="Rodeo 1", lactancia=2, fecha_score="2026-11-19", reproductivo="Vacía")
                               for v in vacas], filas_curva)
        return r

    def test_con_la_curva_de_delpro_pareja(self):
        p = self.pintar(self.respuesta(HOLSTEIN, vaca(100, 3, 300, 3.6), vaca(101, 3, 300, 3.2)))
        self.assertIn("cargados en DelPro (raza Holstein Friesian)", p["fuente"])
        self.assertIn("± 0,25", p["referencia"])
        self.assertEqual((p["casillero"], p["banda"], p["inferior"], p["tarjeta"]), ("0.25", "Banda (± 0,25)", 3.0, "1"))
        self.assertIn("1 fuera", p["info"])
        self.assertIn("3.00–3.50", p["lista"])

    def test_con_limites_desparejos_manda_la_banda_de_delpro(self):
        desparejos = curva(3, "Holstein Friesian", [(0, 3.25, 2.75, 3.5), (400, 3.25, 2.75, 3.5)])
        p = self.pintar(self.respuesta(desparejos, vaca(100, 3, 300, 2.8), vaca(101, 3, 300, 3.6)))
        self.assertEqual((p["casillero"], p["banda"], p["inferior"]), ("", "Banda de DelPro", 2.75))
        self.assertIn("1 fuera", p["info"])                                   # la 2,8 está adentro; la 3,6 no
        self.assertIn("2.75–3.50", p["lista"])
        self.assertNotIn("<td>100</td>", p["lista"])

    def test_escribir_otra_tolerancia_es_solo_para_mirar(self):
        p = self.pintar(self.respuesta(HOLSTEIN, vaca(100, 3, 300, 3.6), vaca(101, 3, 300, 3.4)), escrito="0.1")
        self.assertIn("2 fuera", p["info"])
        self.assertIn("vista con ± 0,10", p["info"])
        self.assertEqual((p["banda"], p["tarjeta"]), ("Banda (± 0,10)", "1"))

    def test_cada_punto_dice_de_que_vaca_es(self):
        p = self.pintar(self.respuesta(HOLSTEIN, vaca(3339, 3, 300, 3.6)), extra="""(() => {
            const d = grafico.data.datasets.findIndex(x => x.label === 'Fuera de rango');
            return grafico.options.plugins.tooltip.callbacks.label(
              { dataset: grafico.data.datasets[d], raw: grafico.data.datasets[d].data[0] }); })()""")
        self.assertEqual(p["extra"], "Fuera de rango: vaca 3339 · DEL 300 · score 3,60")

    def test_tocar_un_punto_abre_la_ficha_corta_de_esa_vaca(self):
        p = self.pintar(self.respuesta(HOLSTEIN, vaca(3339, 3, 300, 3.6), vaca(101, 3, 300, 3.2)), extra="""(() => {
            const chart = { data: grafico.data, canvas: { style: {} } };
            const de = n => ({ datasetIndex: grafico.data.datasets.findIndex(x => x.label === n), index: 0 });
            grafico.options.onClick({}, [], chart);                                   // en el vacío
            grafico.options.onClick({}, [{ datasetIndex: 0, index: 0 }], chart);      // sobre la curva objetivo
            grafico.options.onClick({}, [de('En rango'), de('Fuera de rango')], chart);   // encimados: la roja
            grafico.options.onHover({}, [de('En rango')], chart);
            return [abiertas, chart.canvas.style.cursor]; })()""")
        self.assertEqual(p["extra"], [[3339], "pointer"])

    def test_sin_la_curva_de_delpro_lo_dice(self):
        p = self.pintar(self.respuesta([], vaca(100, 3, 300, 3.6)))
        self.assertIn("referencia de LactIA", p["fuente"])
        self.assertNotIn("DelPro", p["referencia"])


if __name__ == "__main__":
    unittest.main()
