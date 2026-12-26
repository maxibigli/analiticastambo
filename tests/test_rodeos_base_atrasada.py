# -*- coding: utf-8 -*-
"""Los rodeos de ordeñe de una sala convencional sobre una base atrasada (08/12/2026).

`salas.convencional.sql_grupos()` contaba los 30 días desde HOY: con un backup restaurado de más de un mes la lista salía
vacía y «Rutina» puntuaba solo los ordeños sin identificar (una lista vacía de rodeos deja afuera todo lo que tiene
rodeo), sin decirlo. Ahora los 30 días se cuentan desde el último día con leche de la base y, si igual no aparece ningún
rodeo, se analiza todo y las pantallas lo avisan. La rotativa no cambia.

La consulta REAL de la lista corre contra SQLite en memoria: se saca el `OPTION` y se traducen `DATEADD(day, …)` y
`CAST(GETDATE() AS date)`. Sin red ni base de DelPro.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rodeos_base_atrasada -v
"""
import pagina_web
import io
import datetime
import json
import os
import re
import sqlite3
import subprocess
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import salas
import tambos
from salas import convencional, rotativa
from tests.test_calificacion_ordeno import CONVENCIONAL, NODE, ROTATIVA, ConLaApp
from tests.test_sala_panel_api import Base as BaseDelPanel

HOY = datetime.date(2026, 12, 8)
FIN_DEL_BACKUP = datetime.date(2026, 10, 5)

ALTA, MEDIA, ENFERMERIA, SECAS, ANTES = 2, 5, 7, 8, 9
RODEOS = [(ALTA, 1, "ALTA"), (MEDIA, 2, "MEDIA"), (ENFERMERIA, 3, "Enfermería"), (SECAS, 4, "Secas"),
          (ANTES, 5, "Ya no se ordeña")]

AVISO = "No se encontraron rodeos de ordeñe"


def a_sqlite(sql: str) -> str:
    sql = re.sub(r"\s*OPTION\s*\([^)]*\)\s*\Z", "", sql)
    return sql.replace("CAST(GETDATE() AS date)", "HOY()").replace("DATEADD(day,", "DIAS_DESPUES(")


def dias_despues(dias, fecha):
    if fecha is None:
        return None
    return (datetime.date.fromisoformat(fecha[:10]) + datetime.timedelta(days=dias)).isoformat()


class ListaDeRodeos(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.create_function("HOY", 0, HOY.isoformat)
        self.con.create_function("DIAS_DESPUES", 2, dias_despues)
        self.con.execute("CREATE TABLE AbstractGroup (OID INT, Number INT, Name TEXT, GCRecord INT)")
        self.con.execute("CREATE TABLE AnimalDaily (BasicAnimal INT, AnimalGroup INT, Date TEXT, TotalYield REAL, "
                         "IsYieldValid INT, GCRecord INT)")
        self.con.executemany("INSERT INTO AbstractGroup VALUES (?, ?, ?, NULL)", RODEOS)

    def totales(self, rodeo, vacas, hasta, dias=40, kg=30.0, valido=1, borrado=None):
        """`vacas` animales de un rodeo con su total del día en cada uno de los `dias` que terminan en `hasta`."""
        self.con.executemany("INSERT INTO AnimalDaily VALUES (?, ?, ?, ?, ?, ?)",
                             [(rodeo * 1000 + a, rodeo, (hasta - datetime.timedelta(days=d)).isoformat(), kg, valido,
                               borrado) for a in range(vacas) for d in range(dias)])

    def tambo(self, ultimo):
        self.totales(ALTA, 25, ultimo)
        self.totales(MEDIA, 22, ultimo)
        self.totales(ENFERMERIA, 19, ultimo)                              # no llega al mínimo de vacas
        self.totales(SECAS, 30, ultimo, kg=0)                             # sin leche
        self.totales(ANTES, 40, ultimo - datetime.timedelta(days=45))     # dejó de ordeñarse hace más de un mes

    def lista(self, sql=None):
        return [fila[0] for fila in self.con.execute(a_sqlite(sql or convencional.sql_grupos()))]

    def test_un_backup_de_dos_meses_da_los_rodeos_de_su_ultimo_mes(self):
        self.tambo(FIN_DEL_BACKUP)
        self.assertEqual(self.lista(), [ALTA, MEDIA])

    def test_una_base_al_dia_da_lo_mismo(self):
        self.tambo(HOY - datetime.timedelta(days=1))
        self.totales(ALTA, 25, HOY, dias=1, valido=0)                     # el día de hoy, a medio hacer
        self.assertEqual(self.lista(), [ALTA, MEDIA])

    def test_lo_fechado_en_el_futuro_no_corre_la_ventana(self):
        self.tambo(FIN_DEL_BACKUP)
        self.totales(ENFERMERIA, 1, HOY + datetime.timedelta(days=90), dias=1)
        self.assertEqual(self.lista(), [ALTA, MEDIA])

    def test_un_registro_sin_total_valido_o_borrado_no_corre_la_ventana(self):
        self.tambo(FIN_DEL_BACKUP)
        for cambio in ({"valido": 0}, {"kg": 0}, {"borrado": 1}):
            self.totales(ENFERMERIA, 1, HOY - datetime.timedelta(days=3), dias=1, **cambio)
        self.assertEqual(self.lista(), [ALTA, MEDIA])

    def test_sin_ningun_total_valido_sale_vacia(self):
        self.totales(ALTA, 25, FIN_DEL_BACKUP, valido=0)
        self.assertEqual(self.lista(), [])

    def test_sigue_sirviendo_dentro_de_otra_consulta(self):
        """Salud, conciliación y conversión histórica la usan como tabla derivada (`salas.grupos_subquery`)."""
        self.tambo(FIN_DEL_BACKUP)
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "convencional"):
            sub = salas.grupos_subquery("cualquiera")
        self.assertEqual(self.lista(f"SELECT grupo FROM ({sub}) gr ORDER BY grupo"), [ALTA, MEDIA])


DIA = "2026-10-01"
COLUMNAS = ["puesto", "rp", "grupo", "hora_id", "hora_coloc", "hora_fin", "sin_id"]
IDENTIFICADAS, SIN_IDENTIFICAR = 40, 4


def turno():
    """40 vacas de ALTA y 4 sin identificar (sin rodeo), una cada 12 s."""
    inicio = datetime.datetime(2026, 10, 1, 8, 0)
    filas = []
    for i in range(IDENTIFICADAS + SIN_IDENTIFICAR):
        entra = inicio + datetime.timedelta(seconds=12 * i)
        coloca = entra + datetime.timedelta(seconds=90)
        sin_id = i % 11 == 10
        filas.append([1 + i % 20, 0 if sin_id else 100 + i, None if sin_id else ALTA, entra.isoformat(),
                      coloca.isoformat(), (coloca + datetime.timedelta(seconds=300)).isoformat(), int(sin_id)])
    return filas


def vacas(resultado):
    return [s["vacas"] for s in resultado["sesiones"]]


class ElAnalisis(unittest.TestCase):
    TODAS = IDENTIFICADAS + SIN_IDENTIFICAR

    def test_convencional_sin_rodeos_cuenta_todos_los_ordenos(self):
        self.assertEqual(vacas(convencional.analizar_dia(CONVENCIONAL, COLUMNAS, turno(), DIA, grupos=[])), [self.TODAS])
        punto = convencional.resumen_dia(CONVENCIONAL, COLUMNAS, turno(), DIA, grupos=[])
        self.assertEqual([s["vacas"] for s in punto["detalle_sesiones"]], [self.TODAS])

    def test_convencional_con_rodeos_elegidos_filtra_como_antes(self):
        for grupos, esperadas in (([ALTA], self.TODAS), ([MEDIA], SIN_IDENTIFICAR), (["2"], self.TODAS)):
            with self.subTest(grupos=grupos):
                self.assertEqual(vacas(convencional.analizar_dia(CONVENCIONAL, COLUMNAS, turno(), DIA, grupos=grupos)),
                                 [esperadas])

    def test_la_rotativa_no_cambia(self):
        self.assertEqual(vacas(rotativa.analizar_dia(ROTATIVA, COLUMNAS, turno(), DIA, grupos=[])), [])
        self.assertEqual(vacas(rotativa.analizar_dia(ROTATIVA, COLUMNAS, turno(), DIA, grupos=[ALTA])), [IDENTIFICADAS])
        self.assertIsNone(rotativa.resumen_dia(ROTATIVA, COLUMNAS, turno(), DIA, grupos=[]))


class LasPantallas(ConLaApp):
    def setUp(self):
        super().setUp()
        self.rodeos = []
        self.parchar(app, "_grupos_ordene", lambda tambo: self.rodeos)
        self.parchar(app, "_nombres_grupos", lambda tambo: {})
        self.parchar(app, "_max_sesiones", lambda tambo: 3)
        for tambo in (CONVENCIONAL, ROTATIVA):
            self.guardar_en_cache(tambo, f"rutina:{DIA}", {"columns": COLUMNAS, "rows": turno()})
            self.guardar_en_cache(tambo, f"identificacion:{DIA}:{DIA}", {DIA: 90.0})
            self.guardar_en_cache(tambo, f"sin_id:{DIA}", {"columns": [], "rows": []})

    def rutina(self, tambo=CONVENCIONAL, extra=""):
        r = self.cliente.get(f"/api/rutina?tambo={tambo}&fecha={DIA}{extra}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.get_json()

    def evolucion(self, tambo=CONVENCIONAL, extra=""):
        r = self.cliente.get(f"/api/rutina/evolucion?tambo={tambo}&desde={DIA}&hasta={DIA}{extra}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.get_json()

    def test_rutina_sin_rodeos_cuenta_todo_y_lo_dice(self):
        d = self.rutina()
        self.assertEqual(vacas(d), [IDENTIFICADAS + SIN_IDENTIFICAR])
        self.assertIn(AVISO, d.get("aviso_rodeos") or "")

    def test_la_evolucion_sin_rodeos_cuenta_todo_y_lo_dice(self):
        d = self.evolucion()
        self.assertEqual([s["vacas"] for s in d["sesiones"]], [IDENTIFICADAS + SIN_IDENTIFICAR])
        self.assertIn(AVISO, d.get("aviso_rodeos") or "")

    def test_con_rodeos_no_avisa_nada(self):
        self.rodeos = [ALTA]
        self.assertIsNone(self.rutina().get("aviso_rodeos"))
        self.assertIsNone(self.evolucion().get("aviso_rodeos"))

    def test_con_rodeos_elegidos_a_mano_no_avisa(self):
        self.assertIsNone(self.rutina(extra="&grupos=5").get("aviso_rodeos"))

    def test_la_rotativa_no_cambia(self):
        for d in (self.rutina(ROTATIVA), self.evolucion(ROTATIVA)):
            self.assertEqual(d["sesiones"], [])
            self.assertIsNone(d.get("aviso_rodeos"))


class LaSalaEnVivo(BaseDelPanel):
    def avisos_con(self, rodeos):
        with mock.patch.object(app, "_grupos_ordene", lambda tambo: rodeos):
            d = self.calentado()
        self.assertIsNotNone(d["rutina"])
        return [a for a in d["avisos"] if AVISO in a]

    def test_sin_rodeos_lo_avisa(self):
        avisos = self.avisos_con([])
        self.assertEqual(len(avisos), 1)
        self.assertIn("las vacas que ya pasaron", avisos[0])      # las marcas tampoco pueden filtrar por rodeo

    def test_con_rodeos_no_avisa(self):
        self.assertEqual(self.avisos_con([10]), [])


@unittest.skipUnless(NODE, "no hay node")
class LaPlantilla(unittest.TestCase):
    """`cargarRutina` y `cargarEvolucion` de index.html, tal cual, en node con un `document` de mentira."""

    CODIGO = """
        const elementos = {};
        const document = { getElementById: id => (elementos[id] ||= { textContent: '', value: '', style: {} }) };
        let tamboActual = 'x', rutinaData = null, rutinaSesionIdx = 0, evolucionTimer = null, chartEvolucion = null;
        const EVOLUCION_SERIES = [], SERIES = [], EVOLUCION_PX_POR_PUNTO = 26;
        const nada = () => null;
        const opDia = iso => 'dom 04/10';
        const paramsRutinaConfig = () => '', cargarRutinaCamaras = nada, pintarRutinaSesiones = nada,
          pintarRutinaSesion = nada, pintarRendimiento = nada, pintarRendimientoLinea = nada, dibujar = nada, css = nada;
        let respuesta;
        const pedirJSON = async () => respuesta;
    """
    PROBAR = """
        (async () => {
          const textos = [];
          for (const aviso_rodeos of ['No hay rodeos.', null]) {
            respuesta = { fecha: '2026-10-04', sesiones: [{}], aviso_rodeos };
            await cargarRutina('2026-10-04');
            textos.push(elementos['rutina-info'].textContent);
            respuesta = { puntos: [], sesiones: [], intervalo_dias: 1, total_puntos: 1, listas: 1, aviso_rodeos };
            await cargarEvolucion();
            textos.push(elementos['evolucion-info'].textContent);
          }
          console.log(JSON.stringify(textos));
        })();
    """

    def test_el_aviso_sale_en_la_linea_de_informacion(self):
        with io.StringIO(pagina_web.fuente()) as f:
            html = f.read()
        funciones = "".join(html[html.index(desde):html.index(hasta, html.index(desde))] for desde, hasta in (
            ("async function cargarRutina(fecha) {", "// Sin identificar de una sesión"),
            ("async function cargarEvolucion() {", "document.getElementById('evolucion-aplicar')")))
        r = subprocess.run([NODE, "-e", self.CODIGO + funciones + self.PROBAR], capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        rutina_con, evolucion_con, rutina_sin, evolucion_sin = json.loads(r.stdout)
        self.assertEqual(rutina_con, "1 ordeño el dom 04/10. ⚠ No hay rodeos.")
        self.assertEqual(evolucion_con, "0 de 1 fechas con datos (día por día). ⚠ No hay rodeos.")
        self.assertEqual(rutina_sin, "1 ordeño el dom 04/10.")
        self.assertEqual(evolucion_sin, "0 de 1 fechas con datos (día por día).")


if __name__ == "__main__":
    unittest.main()
