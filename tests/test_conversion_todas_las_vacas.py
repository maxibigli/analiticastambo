"""La leche que se divide por la comida es la de TODAS las vacas con leche (pedido del tambo, 08/12/2026).

LactIA dejaba afuera a las vacas con el total del día incompleto (`IsYieldValid` distinto de 1) pero no su comida: en La
Martina, el 10,6 % de la leche. El costo por litro salía caro y la conversión baja, y las cifras no coincidían con las de
MixerOne. Aparte: un día en que a la mayoría de las vacas le falta el total no es un día de poca leche, es un día sin
datos, y se saca entero (leche, comida y costo). Los números están hechos a mano (no llamando a lo que se prueba).

Sin red ni base de DelPro: la consulta real se corre en SQLite y `app` se importa sin arrancar sus hilos (en la PC de
desarrollo el tambo por defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_conversion_todas_las_vacas -v
"""
import datetime
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import alimentacion
import conversion_historica
import db
import tablero
from tests.test_dados_de_baja import a_sqlite

NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)
D1, D2 = datetime.date(2026, 11, 11), datetime.date(2026, 11, 12)
COLUMNAS = ["fecha", "grupo", "nombre", "vacas", "kg_leche", "vacas_completas", "kg_completas"]


def _tabla(columnas, filas):
    return {"columns": columnas, "rows": filas}


def _dia(fecha, grupo, vacas, kg, completas):
    return [fecha.isoformat(), grupo, f"Rodeo {grupo}", vacas, float(kg), completas, float(kg) * completas / vacas]


def _grupo(oid):
    return {"oid": oid, "nombre": f"Rodeo {oid}", "numero": oid, "cabezas": 100, "es_ordene": True}


def analizar(filas, ms, costo=None, precio=None, grupos=(1,)):
    prod_vaca = _tabla(["rp", "grupo", "kg_leche", "dias", "lactancia", "dim"], [])
    solidos = _tabla(["rp", "controles", "grasa", "proteina", "lactosa", "controles_lactosa", "ultimo"], [])
    return alimentacion.analizar(_tabla(COLUMNAS, filas), prod_vaca, solidos, ms, [_grupo(g) for g in grupos],
                                 {g: f"Rodeo {g}" for g in grupos}, costo_lote_dia=costo, precio_litro=precio)


class LaConsultaCuentaATodas(unittest.TestCase):
    """Un día de un rodeo: dos vacas completas (30 y 40 kg), dos incompletas (20 y 18), una sin leche y una borrada."""

    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.executescript("""
            CREATE TABLE AnimalGroup (OID INTEGER PRIMARY KEY, Herd INTEGER);
            CREATE TABLE AbstractGroup (OID INTEGER PRIMARY KEY, Name TEXT, GCRecord INTEGER);
            CREATE TABLE AnimalDaily (OID INTEGER PRIMARY KEY, BasicAnimal INTEGER, [Date] TEXT, AnimalGroup INTEGER,
                                      TotalYield REAL, IsYieldValid INTEGER, GCRecord INTEGER);
            INSERT INTO AnimalGroup VALUES (1, 1);
            INSERT INTO AbstractGroup VALUES (1, 'Rodeo 1', NULL);
            INSERT INTO AnimalDaily VALUES (1, 11, '2026-11-11', 1, 30, 1, NULL), (2, 12, '2026-11-11', 1, 40, 1, NULL),
                (3, 13, '2026-11-11', 1, 20, 0, NULL), (4, 14, '2026-11-11', 1, 18, NULL, NULL),
                (5, 15, '2026-11-11', 1, 0, 0, NULL), (6, 16, '2026-11-11', 1, 35, 1, 7);
        """)

    def fila(self):
        sql = alimentacion.sql_produccion_grupo_dia(D1, D1, [1])
        db.validate_sql(sql)
        cur = self.con.execute(a_sqlite(sql))
        filas = [dict(zip([c[0] for c in cur.description], f)) for f in cur.fetchall()]
        self.assertEqual(len(filas), 1)
        return filas[0]

    def test_las_vacas_y_la_leche_son_las_de_todas_las_que_dieron_leche(self):
        f = self.fila()
        self.assertEqual((f["vacas"], f["kg_leche"]), (4, 108))

    def test_las_completas_van_aparte(self):
        f = self.fila()
        self.assertEqual((f["vacas_completas"], f["kg_completas"]), (2, 70))


class LosDiasALosQueLesFaltanOrdenos(unittest.TestCase):
    """El miércoles 11/11 está bien (90 de 100 completas); el jueves 12/11 solo 5 de 100 y con 1.200 kg menos."""

    FILAS = [_dia(D1, 1, 100, 3600, 90), _dia(D2, 1, 100, 2400, 5)]
    MS = {("Rodeo 1", D1): 2000.0, ("Rodeo 1", D2): 2000.0}

    def test_se_reconocen_porque_menos_de_la_mitad_de_las_vacas_tiene_el_dia_completo(self):
        self.assertEqual(alimentacion.dias_sin_total(_tabla(COLUMNAS, self.FILAS)), ["2026-11-12"])

    def test_con_la_mitad_justa_el_dia_se_cuenta(self):
        filas = [_dia(D1, 1, 100, 3600, 90), _dia(D2, 1, 100, 3000, 50)]
        self.assertEqual(alimentacion.dias_sin_total(_tabla(COLUMNAS, filas)), [])

    def test_se_mira_el_tambo_entero_y_no_cada_rodeo(self):
        """Un rodeo chico con casi todas incompletas (enfermería) no deja al día afuera si el tambo está bien."""
        filas = [_dia(D1, 1, 100, 3600, 95), _dia(D1, 2, 10, 200, 2)]
        self.assertEqual(alimentacion.dias_sin_total(_tabla(COLUMNAS, filas)), [])
        r = analizar(filas, {("Rodeo 1", D1): 2000.0, ("Rodeo 2", D1): 200.0}, grupos=(1, 2))["resumen"]
        self.assertEqual(r["vacas_ordene_dia"], 110)

    def test_si_ningun_dia_pasa_no_se_descarta_nada(self):
        """La marca de DelPro no serviría en ese tambo: dejar la pantalla vacía escondería todo."""
        filas = [_dia(D1, 1, 100, 3600, 10), _dia(D2, 1, 100, 3600, 5)]
        self.assertEqual(alimentacion.dias_sin_total(_tabla(COLUMNAS, filas)), [])

    def test_un_guardado_sin_la_columna_no_descarta_nada(self):
        viejo = _tabla(["fecha", "grupo", "nombre", "vacas", "kg_leche"], [f[:5] for f in self.FILAS])
        self.assertEqual(alimentacion.dias_sin_total(viejo), [])

    def test_el_dia_no_entra_ni_con_su_leche_ni_con_su_comida_ni_con_su_costo(self):
        d = analizar(self.FILAS, self.MS, costo={("Rodeo 1", D1): 36000.0, ("Rodeo 1", D2): 36000.0}, precio=20.0)
        r, ec = d["resumen"], d["economia"]
        self.assertEqual((r["vacas_ordene_dia"], r["kg_leche_vaca_dia"], r["kg_ms_vaca_dia"]), (100, 36.0, 20.0))
        self.assertEqual(r["conversion_leche_tambo"], 1.8)
        self.assertEqual(ec["costo_por_litro"], 10.0)                     # 36.000 $ ÷ 3.600 kg, no 72.000 ÷ 6.000
        self.assertEqual(d["grupos"][0]["dias"], 1)
        self.assertEqual(d["dias_sin_total"], ["2026-11-12"])

    def test_la_historia_tambien_lo_saca(self):
        """Semana del lunes 02/11 al domingo 08/11, con el miércoles 04/11 a medias."""
        dias = [datetime.date(2026, 11, 2) + datetime.timedelta(days=i) for i in range(7)]
        filas = [_dia(d, 3, 300, 6000 if d.day == 4 else 9000, 10 if d.day == 4 else 285) for d in dias]
        r = conversion_historica.armar(_tabla(COLUMNAS, filas), {("Rodeo 3", d): 7500.0 for d in dias}, {3: "Rodeo 3"},
                                       _tabla(["fecha", "vacas", "grasa", "proteina", "lactosa"], []),
                                       datetime.date(2026, 11, 10), grupos_ordene=[3])
        semana = r["semanas"][0]
        self.assertEqual((semana["dias"], semana["kg_leche"], semana["kg_ms"]), (6, 54000, 45000))
        self.assertEqual(semana["conversion"], 1.2)
        self.assertEqual(r["dias_sin_total"], ["2026-11-04"])


class UnSoloIndiceEnElTablero(unittest.TestCase):
    """Pedido del tambo (mar 08/12/2026): «¿por qué me muestra índices? dejemos uno solo». Queda el corregido por
    energía; el de sólidos y el de leche se miran en Alimentación › Eficiencia de conversión."""

    def test_el_unico_indice_de_conversion_es_el_corregido_por_energia(self):
        self.assertEqual([i["clave"] for i in tablero.INDICADORES if i["clave"].startswith("conversion")], ["conversion_lce"])
        self.assertEqual([c for c in app._TARJETAS_ALIMENTACION if c.startswith("conversion")], ["conversion_lce"])

    def test_lo_que_el_tambo_tenia_guardado_de_las_otras_no_estorba(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        ruta = os.path.join(carpeta.name, "umbrales.json")
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump({"t": {"conversion": {"verde": 0.16, "rojo": 0.13, "incluir_resumen": True},
                             "conversion_leche": {"incluir_resumen": True}}}, f)
        with mock.patch.object(tablero, "_RUTA", ruta):
            armado = tablero.armar({"conversion": {"valor": 0.14}}, config=tablero.config_de("t"))
            self.assertNotIn("conversion", {t["clave"] for t in armado["tarjetas"]})
            self.assertIsNone(tablero.texto_resumen(armado, "La Ponderosa"))
            tablero.guardar("t", {"conversion": {"verde": 0.2, "rojo": 0.1}, "costo_litro": {"verde": 140, "rojo": 260}})
            self.assertEqual(tablero.config_de("t")["costo_litro"]["verde"], 140)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ElAvisoDeLaPantalla(unittest.TestCase):
    def texto(self, dias):
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        codigo = "const opDia = x => '[' + x + ']';\n"
        codigo += html[html.index("function textoDiasSinTotal("):html.index("function pintarConversion()")]
        codigo += f"process.stdout.write(textoDiasSinTotal({json.dumps(dias)}));"
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_sin_dias_afuera_no_dice_nada(self):
        self.assertEqual(self.texto([]), "")
        self.assertEqual(self.texto(None), "")

    def test_pocos_dias_se_nombran_todos(self):
        uno = self.texto(["2026-11-12"])
        self.assertIn("No se contó [2026-11-12]", uno)
        self.assertIn("ni su leche ni su comida", uno)
        varios = self.texto(["2026-10-23", "2026-10-25", "2026-11-12"])
        self.assertIn("No se contaron [2026-10-23], [2026-10-25] y [2026-11-12]", varios)
        # No se afirma que falten ordeños: el jue 03/12 los tenía todos y lo que no estaba cerrado era el total del día.
        self.assertIn("DelPro no tiene completo el total de leche de ese día", uno)
        self.assertIn("DelPro no tiene completo el total de leche de esos días", varios)

    def test_muchos_dias_se_cuentan_y_se_nombra_el_ultimo(self):
        texto = self.texto([f"2026-10-{d:02d}" for d in range(1, 13)])
        self.assertIn("No se contaron 12 días", texto)
        self.assertIn("[2026-10-12]", texto)
        self.assertNotIn("[2026-10-01]", texto)

    def pie(self, funcion, caja, datos):
        """El texto que `funcion` deja en `caja`, corriendo la línea real de la plantilla."""
        with open(os.path.join(app.app.root_path, "templates", "index.html"), encoding="utf-8") as f:
            html = f.read()
        cuerpo = html[html.index(f"function {funcion}("):]
        linea = re.search(r"document\.getElementById\('%s'\)\.\w+ =.*?avisoDeLectura\(d\);" % caja, cuerpo, re.S)
        codigo = ("const caja = {}, document = {getElementById: () => caja}, avisoDeLectura = () => '';\n"
                  "const textoDiasSinTotal = x => '|FUERA:' + (x || []).join(',');\n"
                  f"const sem = [], recortadas = [], d = {json.dumps({'grupos': [], **datos})};\n"
                  f"{linea.group(0)}\nprocess.stdout.write(caja.innerHTML || caja.textContent);")
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_lo_dicen_las_tres_pantallas_que_usan_esa_cuenta(self):
        """«Litros libres» sale del mismo cálculo que «Eficiencia de conversión»; la historia, del suyo."""
        for funcion, caja in (("pintarConversion", "cv-info"), ("pintarLitrosLibres", "ll-info"),
                              ("pintarConversionHistorica", "ch-info")):
            with self.subTest(caja):
                self.assertIn("|FUERA:2026-11-12", self.pie(funcion, caja, {"dias_sin_total": ["2026-11-12"]}))

    def test_si_el_ultimo_dia_queda_afuera_no_se_lo_llama_completo(self):
        for funcion, caja in (("pintarConversion", "cv-info"), ("pintarLitrosLibres", "ll-info")):
            with self.subTest(caja):
                bien = self.pie(funcion, caja, {"hasta": "2026-12-03", "dias_sin_total": ["2026-11-12"]})
                self.assertIn("Termina en el último día completo", bien)
                mal = self.pie(funcion, caja, {"hasta": "2026-12-03", "dias_sin_total": ["2026-12-03"]})
                self.assertIn("Termina en el último día cargado", mal)
                self.assertNotIn("completo", mal)


if __name__ == "__main__":
    unittest.main()
