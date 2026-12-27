"""Salud del rodeo › «Caídas de producción»: qué vacas cayeron y qué tienen en común (15/12/2026).

La consulta corre contra SQLite (solo se traduce lo propio de T-SQL); la cuenta es `caidas.analizar` y la pantalla,
el JavaScript real de `templates/_caidas.html` con Node.
"""
import datetime
import json
import os
import re
import sqlite3
import subprocess
import threading
import unittest
from unittest import mock

import dia_tambo  # noqa: E402
import caidas
import db
import salud
from tests.test_salud_produccion_fechas import NODE

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRUPOS = "SELECT OID AS grupo FROM AbstractGroup"
ANCLA = datetime.date(2026, 11, 19)
EXTRAS = ["rp", "rodeo", "raza", "rodeo_min", "rodeo_max", "del", "lactancia", "reproductivo", "scc", "scc_ant", "raza_id", "bcs", "padre",
          "tratamiento", "dias_servicio", "ancla"]
COLUMNAS = EXTRAS + [f"{letra}{i}" for letra in "knc" for i in range(caidas.DIAS_CONSULTA)]


def vaca(rp, antes=40.0, ahora=40.0, ordenos_ahora=3, cond=100, **otros):
    """Una fila como la devuelve la consulta: los 3 días recientes en `ahora`, los anteriores en `antes`."""
    f = {"rp": rp, "rodeo": "Rodeo 1", "raza": "Holstein", "rodeo_min": 10, "rodeo_max": 10, "del": 150, "lactancia": 2,
         "reproductivo": "Vacía", "scc": 100, "scc_ant": 100, "raza_id": 3, "bcs": 3.0, "padre": "TORO1", "tratamiento": None, "dias_servicio": None,
         "ancla": ANCLA.isoformat(), **otros}
    for i in range(caidas.DIAS_CONSULTA):
        f[f"k{i}"] = ahora if i < 3 else antes
        f[f"n{i}"] = ordenos_ahora if i < 3 else 3
        f[f"c{i}"] = cond if i < 3 else 100
    return [f[c] for c in COLUMNAS]


def grupo(n=100, caen=0, desde=1000, **de_todas):
    """`n` vacas con `de_todas`; las primeras `caen` pasan de 40 a 30 kg."""
    return [vaca(desde + i, ahora=30.0 if i < caen else 40.0, **de_todas) for i in range(n)]


class LaCuenta(unittest.TestCase):
    def test_cada_vaca_contra_si_misma(self):
        r = caidas.analizar(COLUMNAS, [vaca(1, antes=40, ahora=30), vaca(2, antes=20, ahora=19)])
        uno, dos = r["vacas"]
        self.assertEqual((uno["rp"], uno["antes"], uno["ahora"], uno["caida"], uno["cayo"]), (1, 40, 30, 25, True))
        self.assertEqual((dos["caida"], dos["cayo"]), (5, False))
        self.assertEqual((r["resumen"]["evaluadas"], r["resumen"]["caidas"], r["resumen"]["kg_perdidos"]), (2, 1, 10))
        self.assertEqual(r["resumen"]["cambio_general"], -18.3)

    def test_dice_las_fechas_que_compara(self):
        r = caidas.analizar(COLUMNAS, [vaca(1)])
        self.assertEqual(r["periodos"], {"recientes": "del mar 17/11 al jue 19/11",
                                         "previos": "del mar 10/11 al lun 16/11"})

    def test_el_umbral_y_los_dias_se_eligen(self):
        filas = [vaca(1, antes=40, ahora=35)]                                  # 12,5 %
        self.assertFalse(caidas.analizar(COLUMNAS, filas, umbral=15)["vacas"][0]["cayo"])
        self.assertTrue(caidas.analizar(COLUMNAS, filas, umbral=10)["vacas"][0]["cayo"])
        self.assertEqual(caidas.analizar(COLUMNAS, filas, dias=1)["periodos"]["recientes"], "el jue 19/11")

    def test_un_dia_a_medio_cargar_no_se_compara(self):
        filas = [vaca(i) for i in range(10)]
        for i, f in enumerate(filas):
            f[COLUMNAS.index("k0")] = 8.0 if i < 2 else None                   # el último día: dos vacas sueltas
        r = caidas.analizar(COLUMNAS, filas)
        self.assertEqual(r["periodos"]["recientes"], "del lun 16/11 al mié 18/11")
        self.assertEqual(r["resumen"]["caidas"], 0)

    def test_sin_dias_suficientes_no_inventa(self):
        fila = vaca(1)
        for i in range(4, caidas.DIAS_CONSULTA):
            fila[COLUMNAS.index(f"k{i}")] = None
        self.assertIn("sin_datos", caidas.analizar(COLUMNAS, [fila]))
        self.assertIn("sin_datos", caidas.analizar(COLUMNAS, []))

    def test_lo_que_tiene_cada_vaca_para_cruzar(self):
        fila = vaca(1, ahora=30, ordenos_ahora=2, cond=130, scc=800, bcs=2.5, lactancia=4, raza=None,
                    rodeo_min=10, rodeo_max=11, dias_servicio=1, tratamiento="Mastitis", **{"del": 20})
        f = caidas.analizar(COLUMNAS, [fila])["vacas"][0]["f"]
        self.assertEqual(f, {"rodeo": "Rodeo 1", "del": "0-30", "lactancia": "3ª o más", "reproductivo": "Vacía",
                             "raza": "Sin dato", "ordenos": "Perdió ordeños", "conductividad": "Conductividad alta",
                             "rcs": "Más de 300.000", "tratamiento": "Mastitis", "celo": "En celo o inseminada",
                             "cambio_rodeo": "Cambió de rodeo", "bcs": "Menos de 2,75", "padre": "TORO1"})

    def test_dice_que_tienen_en_comun_las_que_cayeron(self):
        filas = grupo(30, caen=15, desde=1, ordenos_ahora=2) + grupo(170, caen=5)
        primera = caidas.analizar(COLUMNAS, filas)["coincidencias"][0]
        self.assertEqual((primera["dimension"], primera["categoria"]), ("ordenos", "Perdió ordeños"))
        self.assertEqual((primera["n"], primera["caidas"], primera["pct"], primera["pct_resto"]), (30, 15, 50, 3))

    def test_si_caen_todas_parejo_no_senala_a_nadie(self):
        filas = [vaca(i, ahora=30, rodeo="Rodeo 1" if i % 2 else "Rodeo 2") for i in range(100)]
        r = caidas.analizar(COLUMNAS, filas)
        self.assertEqual(r["coincidencias"], [])
        self.assertEqual(r["resumen"]["cambio_general"], -25)

    def test_solo_ofrece_cruzar_lo_que_tiene_mas_de_un_valor(self):
        claves = [d["clave"] for d in caidas.analizar(COLUMNAS, grupo(40, caen=4) + grupo(10, desde=1, scc=900))["dimensiones"]]
        self.assertIn("rcs", claves)
        self.assertNotIn("rodeo", claves)


# --- La consulta --------------------------------------------------------------
def a_sqlite(sql):
    sql = re.sub(r"OPTION\s*\([^)]*\)", "", dia_tambo.traducir(sql, 0))
    sql = sql.replace("GETDATE()", "'2026-11-20'").replace("DATEADD(day,", "DIAS_DESPUES(")
    sql = sql.replace("DATEADD(month,", "MESES_DESPUES(").replace("DATEDIFF(day,", "DIF_DIAS(")
    sql = re.sub(r"CONVERT\(varchar\((\d+)\), ([\w.]+), 120\)", r"substr(\2, 1, \1)", sql)
    return re.sub(r"CAST\(('[\d-]+'|[\w.]+) AS date\)", r"date(\1)", sql)


def base_de_prueba():
    con = sqlite3.connect(":memory:")
    dia = lambda f: datetime.date.fromisoformat(str(f)[:10])
    con.create_function("DIAS_DESPUES", 2, lambda d, f: (dia(f) + datetime.timedelta(days=d)).isoformat())
    con.create_function("MESES_DESPUES", 2, lambda m, f: (dia(f) + datetime.timedelta(days=30 * m)).isoformat())
    con.create_function("DIF_DIAS", 2, lambda a, b: (dia(b) - dia(a)).days)
    con.executescript("""
        CREATE TABLE AbstractGroup (OID INT, Name TEXT, GCRecord INT);
        CREATE TABLE BasicAnimal (OID INT, Number INT, [Group] INT, GCRecord INT, ExitDate TEXT, Breed INT, PedigreeInfo INT);
        CREATE TABLE PedigreeInfo (OID INT, FatherId TEXT);
        CREATE TABLE TextLookupItem (OID INT, ItemValue TEXT);
        CREATE TABLE AnimalDaily (BasicAnimal INT, Date TEXT, TotalYield REAL, DIM INT, LactationNumber INT,
                                  IsYieldValid INT, AnimalGroup INT, GCRecord INT);
        CREATE TABLE SessionMilkYield (BasicAnimal INT, BeginTime TEXT, TotalYield REAL, RelativeConductivity INT);
        CREATE TABLE AnimalReproductionInfo (Animal INT, IsDryingOff INT, IsPregnant INT, IsInseminated INT, GCRecord INT);
        CREATE TABLE MilkTest (OID INT, SCC INT);
        CREATE TABLE AnimalHistoricalData (OID INT, BasicAnimal INT, DateAndTime TEXT, GCRecord INT);
        CREATE TABLE AbstractAnimalEvent (OID INT, BasicAnimal INT, DateAndTime TEXT, GCRecord INT);
        CREATE TABLE DiagnosisTreatmentEvent (OID INT, Diagnosis INT);
        CREATE TABLE Diagnosis (OID INT, DiagnosisName INT);
        CREATE TABLE EventHeat (OID INT);
        CREATE TABLE EventInsemination (OID INT);
        CREATE TABLE BcsDailyData (Animal INT, DateAndTime TEXT, BcsValue REAL);
        INSERT INTO AbstractGroup VALUES (10, 'Rodeo 1', NULL), (11, 'Rodeo 2', NULL);
        INSERT INTO TextLookupItem VALUES (3, 'Holstein'), (50, 'Mastitis'), (51, 'Renguera');
        INSERT INTO PedigreeInfo VALUES (1, 'TORO1');
        INSERT INTO BasicAnimal VALUES (1, 4116, 11, NULL, NULL, 3, 1), (2, 0, 10, NULL, NULL, 3, NULL),
                                       (3, 77, 10, NULL, '2026-11-01', 3, NULL);
        INSERT INTO AnimalDaily VALUES (1, '2026-11-19', 30, 90, 3, 1, 11, NULL), (1, '2026-11-09', 99, 80, 3, 0, 10, NULL);
        INSERT INTO SessionMilkYield VALUES (1, '2026-11-19 02:00:00', 14, 120), (1, '2026-11-19 10:00:00', 16, 100),
            (1, '2026-11-18 02:00:00', 31, 100), (1, '2026-11-10 02:00:00', 41, 100), (1, '2026-11-01 02:00:00', 50, 100);
        INSERT INTO AnimalReproductionInfo VALUES (1, 0, 0, 1, NULL);
        INSERT INTO MilkTest VALUES (900, 100), (901, 800);
        INSERT INTO AnimalHistoricalData VALUES (900, 1, '2026-10-01', NULL), (901, 1, '2026-11-01', NULL);
        INSERT INTO AbstractAnimalEvent VALUES (1, 1, '2026-11-02', NULL), (2, 1, '2026-11-17', NULL), (3, 1, '2026-11-18', NULL);
        INSERT INTO Diagnosis VALUES (5, 50), (6, 51);
        INSERT INTO DiagnosisTreatmentEvent VALUES (1, 6), (2, 5);
        INSERT INTO EventHeat VALUES (3);
        INSERT INTO BcsDailyData VALUES (1, '2026-11-01', 3.4), (1, '2026-11-15', 2.5);
    """)
    return con


class LaConsulta(unittest.TestCase):
    def correr(self, con_bcs=True):
        con = base_de_prueba()
        self.addCleanup(con.close)
        cur = con.execute(a_sqlite(caidas.sql(GRUPOS, con_bcs, ancla=ANCLA.isoformat())))
        nombres = [c[0] for c in cur.description]
        return [dict(zip(nombres, f)) for f in cur.fetchall()]

    def test_trae_las_columnas_que_espera_la_cuenta(self):
        self.assertEqual(set(self.correr()[0]), set(COLUMNAS))

    def test_una_fila_por_vaca_que_sigue_en_el_tambo(self):
        filas = self.correr()
        self.assertEqual([f["rp"] for f in filas], [4116])
        f = filas[0]
        self.assertEqual((f["rodeo"], f["raza"], f["del"], f["lactancia"], f["padre"]), ("Rodeo 2", "Holstein", 90, 3, "TORO1"))
        self.assertEqual((f["k0"], f["k1"], f["k9"], f["k10"], f["n0"], f["n9"], f["c0"]), (30, 31, 41, None, 2, 1, 120))
        self.assertNotIn(50, [f[f"k{i}"] for i in range(caidas.DIAS_CONSULTA)])       # de antes de la ventana
        self.assertEqual((f["rodeo_min"], f["rodeo_max"]), (10, 11))
        self.assertEqual((f["reproductivo"], f["scc"], f["bcs"]), ("Inseminada", 800, 2.5))
        self.assertEqual((f["scc_ant"], f["raza_id"]), (100, 3))
        self.assertEqual((f["tratamiento"], f["dias_servicio"]), (None, None))         # pendientes: ver caidas.py

    def test_sin_camara_de_score_no_pide_la_tabla(self):
        self.assertNotIn("BcsDailyData", caidas.sql(GRUPOS, False))
        self.assertIsNone(self.correr(con_bcs=False)[0]["bcs"])

    def test_pasa_el_filtro_de_solo_lectura(self):
        for con_bcs in (True, False):
            db.validate_sql(caidas.sql(GRUPOS, con_bcs))
            db.validate_sql(caidas.sql(GRUPOS, con_bcs, ancla=ANCLA.isoformat()))


# --- La pantalla --------------------------------------------------------------
@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaPantalla(unittest.TestCase):
    def pintar(self, filas, pasos=""):
        with open(os.path.join(RAIZ, "templates", "_caidas.html"), encoding="utf-8") as f:
            html = f.read()
        script = html[html.index("<script>") + 8:html.index("</script>")]
        codigo = """
            const els = {};
            const el = id => els[id] || (els[id] = { innerHTML: '', textContent: '', onclick: null, onchange: null });
            const document = { getElementById: el };
            const graficos = {};
            const dibujar = (id, anterior, config) => (graficos[id] = config), css = v => v;
            const baseOpts = () => ({ plugins: {}, scales: { x: {}, y: {} } });
            const escHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
            const enlaceRP = rp => `<a data-ficha="${rp}">${rp}</a>`;
            const tocar = datos => el('caidas-cuerpo').onclick({ target: { closest: () => ({ dataset: datos }) } });
            const elegir = (id, value) => el('caidas-cuerpo').onchange({ target: { id, value } });
        """ + script + f"""
            caidas.pintar({json.dumps(caidas.analizar(COLUMNAS, filas))});
            (async () => {{ {pasos}
            process.stdout.write(JSON.stringify({{ html: el('caidas-cuerpo').innerHTML,
              grafico: graficos['chart-caidas'] || null }})); }})();
        """
        r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    FILAS = grupo(30, caen=15, desde=1, ordenos_ahora=2) + grupo(170, caen=5, rodeo="Rodeo 2")

    def listadas(self, p):
        return [int(x) for x in re.findall(r'data-ficha="(\d+)"', p["html"])]

    def test_muestra_cuantas_cayeron_que_comparten_y_la_lista(self):
        p = self.pintar(self.FILAS)
        self.assertIn("20 de 200", p["html"])
        self.assertIn("Perdió ordeños", p["html"])
        self.assertIn("cayó el 50%", p["html"])
        self.assertEqual(len(self.listadas(p)), 20)
        self.assertIn("del mar 17/11 al jue 19/11", p["html"])

    def test_tocar_una_coincidencia_deja_solo_esas(self):
        filtro = "tocar({ cd: 'filtro', dim: 'ordenos', cat: 'Perdió ordeños' });"
        self.assertEqual(len(self.listadas(self.pintar(self.FILAS, filtro))), 15)
        p = self.pintar(self.FILAS, filtro + "tocar({ cd: 'quitar', dim: 'ordenos' });")
        self.assertEqual(len(self.listadas(p)), 20)

    def test_se_compara_por_lo_que_se_elija(self):
        p = self.pintar(self.FILAS, "elegir('caidas-dim', 'rodeo');")
        datos = dict(zip(p["grafico"]["data"]["labels"], p["grafico"]["data"]["datasets"][0]["data"]))
        self.assertEqual(datos, {"Rodeo 1": 50, "Rodeo 2": 2.9})

    def test_se_cruzan_dos_cosas(self):
        elegir = "elegir('caidas-a', 'rodeo'); elegir('caidas-b', 'ordenos');"
        self.assertIn("15 de 30", self.pintar(self.FILAS, elegir)["html"])
        p = self.pintar(self.FILAS, elegir + "tocar({ cd: 'cruce', a: 'Rodeo 2', b: 'Los mismos ordeños' });")
        self.assertEqual(len(self.listadas(p)), 5)

    def test_lo_de_la_base_entra_escapado(self):
        p = self.pintar(grupo(60, caen=20, rodeo='<img src=x onerror=1>', tratamiento='<u>"x"', padre="<i>")
                        + grupo(60, desde=1))
        self.assertIsNone(re.search(r"<(img|u|i src)[ >]", p["html"]))
        self.assertNotIn('<u>"x"', p["html"])

    def test_no_se_calcula_sola(self):
        p = self.pintar([], "caidas.olvidar(); caidas.preparar();")     # sin `pedirJSON`: si pidiera, fallaría
        self.assertIn("Calcular caídas", p["html"])

    def test_con_otros_dias_no_queda_a_la_vista_lo_anterior(self):
        """Si la cuenta nueva falla, no se muestran los números viejos como si fueran de los días elegidos."""
        previo = "globalThis.tamboActual = 'a'; globalThis.pedirJSON = async () => { throw new Error('falló'); }; "
        p = self.pintar(self.FILAS, previo + "tocar({ cd: 'dias', v: '7' }); await new Promise(r => setTimeout(r, 5));")
        self.assertNotIn("20 de 200", p["html"])
        self.assertIn("falló", p["html"])
        self.assertIn("Calcular caídas", p["html"])

    def test_sin_datos_lo_dice(self):
        self.assertIn("No hay días suficientes", self.pintar([])["html"])


# --- La ruta -------------------------------------------------------------------
class LaRuta(unittest.TestCase):
    def setUp(self):
        import app
        sala = mock.MagicMock()
        sala.sql_grupos.return_value = GRUPOS

        def correr(sql, tambo=None, **k):
            filas = [["2026-11-19"]] if sql == salud.SQL_ANCLA else [vaca(1, ahora=35.0)]
            return {"columns": ["d"] if sql == salud.SQL_ANCLA else COLUMNAS, "rows": filas, "truncated": False}

        for objeto, nombre, valor in (
                (app.db, "run_query", correr), (app.salas, "de", lambda tambo: sala),
                (app, "_tiene_bcs_de", lambda tambo: False), (app, "_warmup", lambda *a, **k: None),
                (app, "_refreshing", set()), (app, "_errores_tabla", {}), (app, "_fallos", {}),
                (threading.Thread, "start", lambda hilo: hilo.run())):
            parche = mock.patch.object(objeto, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"], sesion["rol"] = "prueba", "admin"

    def pedir(self, extra=""):
        return self.cliente.get("/api/salud/caidas?tambo=lamartina_local" + extra)

    def test_primero_calcula_y_despues_contesta_con_lo_elegido(self):
        self.assertEqual(self.pedir().status_code, 202)
        d = self.pedir().get_json()
        self.assertEqual((d["dias"], d["umbral"], d["resumen"]["caidas"]), (3, 15, 0))
        d = self.pedir("&umbral=10").get_json()                      # la misma lectura de la base, otra cuenta
        self.assertEqual((d["dias"], d["umbral"], d["resumen"]["caidas"]), (3, 10, 1))

    def test_no_acepta_cualquier_cosa(self):
        for extra in ("&dias=2", "&dias=x", "&umbral=0", "&umbral=nan"):
            self.assertEqual(self.pedir(extra).status_code, 400, extra)


if __name__ == "__main__":
    unittest.main()
