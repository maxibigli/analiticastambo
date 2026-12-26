"""En la espina de pescado cada unidad atiende un puesto de cada lado (la 1 los puestos 1 y 31, con 30 por lado): todo lo
que se cuenta por unidad tiene que sumar los dos, como la pestaña «Unidades» (09/12/2026).

Quedaban por puesto «Tareas» (que además pedía la consulta de la rotativa), los contadores de la ficha de un puesto de
«Sala en vivo», la línea de incidencias de «Probar» alertas y las bocas del diagnóstico de baja.

Sin red ni base de DelPro: la caché se siembra a mano y `app` se importa sin arrancar sus hilos.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_unidades_espina -v
"""
import pagina_web
import io
import datetime
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import diagnostico_baja
import sala_convencional
import tambos
import unidades_config
import veredicto_baja
from tests.test_sala_convencional_sql import columnas_de_la_consulta
from tests.test_unidades import COLS_INC_SALA, incidencias_de

TAMBO = "lamartina_local"
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)),
                                    None)


class Base(unittest.TestCase):
    """Una espina de 2 lados × 4 puestos: la unidad 1 atiende los puestos 1 y 5."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.pedidos = []
        for parche in (
                mock.patch.object(unidades_config, "RUTA", os.path.join(carpeta.name, "unidades_config.json")),
                mock.patch.object(app, "_warmup", lambda *a, **k: None),
                mock.patch.object(app, "_refresh_async",
                                  lambda tambo, consulta_id, sql=None: self.pedidos.append(consulta_id)),
                mock.patch.object(app, "_refresh_sala_inc_async", lambda tambo: self.pedidos.append("sala_inc")),
                mock.patch.object(rutas.sala_en_vivo, "_refresh_sala_async", lambda tambo, consulta_id, vivo=True: None),
                mock.patch.object(app, "_nombres_grupos", lambda tambo: {}),
                mock.patch.object(app.db, "run_query",
                                  mock.MagicMock(side_effect=AssertionError("no se esperaba consultar la base"))),
                mock.patch.object(tambos, "tipo_sala", lambda tambo: "convencional"),
                mock.patch.object(sala_convencional, "configuracion",
                                  lambda tambo: {"lados": 2, "puestos_por_lado": 4, "ventana_vivo_min": 15}),
                mock.patch.dict(app._cache, clear=True)):
            parche.start()
            self.addCleanup(parche.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"] = "prueba"
            sesion["rol"] = "admin"

    def sembrar(self, consulta_id, columnas, filas, hace_s=0):
        app._cache[app._clave(TAMBO, consulta_id)] = (
            time.time() - hace_s, {"columns": list(columnas), "rows": [list(f) for f in filas]})

    def sin_compartir(self):
        unidades_config.guardar(TAMBO, "convencional", {"compartidas": False})


# La unidad 1 desliza en 5 de 50 ordeños del puesto 1 y en 15 de 50 del 5 (20 % entre los dos); la 2, en 10 de 50 del
# puesto 2 y en ninguno del 6 (10 % entre los dos: pasa el límite del 15 % mirando el puesto, no la unidad).
DESLIZAN = [incidencias_de(1, 1, desliz=5, ordenos_con_desliz=5), incidencias_de(2, 5, desliz=15, ordenos_con_desliz=15),
            incidencias_de(1, 2, desliz=10, ordenos_con_desliz=10), incidencias_de(2, 6)]
# Hay ordeños hasta el puesto 60: la sala cargada como 2 × 4 está mal.
OTRA_FORMA = [incidencias_de(1 + (p > 30), p, desliz=50, ordenos_con_desliz=50) for p in range(1, 61)]


class LaConsulta(unittest.TestCase):
    def test_trae_lo_que_hace_falta_para_sumar_dos_puestos(self):
        columnas = columnas_de_la_consulta(sala_convencional.sql_sala_incidencias(), "SessionMilkYield y")
        self.assertEqual(columnas, COLS_INC_SALA)


class LasVentanasDeLaConsulta(unittest.TestCase):
    """La consulta de verdad, contra SQLite: lo que se muestra es de las últimas 24 horas con datos, y la sala se revisa
    con la última semana."""
    FIN = datetime.datetime(2026, 11, 20, 12, 0)
    FMT = "%Y-%m-%d %H:%M:%S"
    # (horas antes del último dato, lado, puesto, esperado, real, desliz, patadas, bloqueos, recoloc, retirada)
    ORDENOS = [(0, 1, 1, 10.0, 8.0, 2, 1, 1, 1, 1), (23, 1, 1, None, 5.0, 0, 0, 0, 0, 0),
               (48, 1, 1, 10.0, 20.0, 5, 5, 5, 5, 1), (167, 2, 5, 10.0, 10.0, 7, 7, 7, 7, 1),
               (169, 2, 6, 10.0, 10.0, 9, 9, 9, 9, 1)]

    def correr(self):
        sql = re.sub(r"OPTION \([^)]*\)", "", sala_convencional.sql_sala_incidencias())
        sql = re.sub(r"\bDATEADD\((hour|day),", r"DATEADD('\1',", sql).replace("ISNULL(", "IFNULL(")   # en SQLite es otra cosa
        base = sqlite3.connect(":memory:")
        self.addCleanup(base.close)
        base.create_function("DATEADD", 3, lambda parte, n, fecha: (
            datetime.datetime.strptime(fecha, self.FMT) + datetime.timedelta(**{parte + "s": n})).strftime(self.FMT))
        base.executescript("CREATE TABLE SessionMilkYield (OID, BeginTime, ExpectedYield, TotalYield);"
                           "CREATE TABLE SessionMilkYieldEx (OID, SideNo, MPCNo, Slips, KickOffs, Blocks, NoOfReattaches,"
                           " ForcedRetract);")
        for i, (horas, lado, puesto, esperado, real, *incidencias) in enumerate(self.ORDENOS):
            cuando = (self.FIN - datetime.timedelta(hours=horas)).strftime(self.FMT)
            base.execute("INSERT INTO SessionMilkYield VALUES (?,?,?,?)", (i, cuando, esperado, real))
            base.execute("INSERT INTO SessionMilkYieldEx VALUES (?,?,?,?,?,?,?,?)", (i, lado, puesto, *incidencias))
        cursor = base.execute(sql)
        columnas = [d[0] for d in cursor.description]
        return {(f[0], f[1]): dict(zip(columnas[2:], f[2:])) for f in cursor.fetchall()}

    def test_lo_que_se_muestra_es_de_24_horas_y_la_forma_de_la_semana(self):
        filas = self.correr()
        self.assertEqual(sorted(filas), [(1, 1), (2, 5)])        # lo de hace más de una semana no entra ni en la forma
        self.assertEqual(filas[(1, 1)], dict(
            desliz=2, patadas=1, bloqueos=1, recoloc=1, retiradas=1, ordenos_dia=2, ordenos_con_desliz=1,
            ordenos_con_bloqueo=1, ordenos_con_esperado=1, prod_relativa_pct=80.0, ordenos_forma=3))
        self.assertEqual(filas[(2, 5)], dict(
            desliz=0, patadas=0, bloqueos=0, recoloc=0, retiradas=0, ordenos_dia=0, ordenos_con_desliz=0,
            ordenos_con_bloqueo=0, ordenos_con_esperado=0, prod_relativa_pct=None, ordenos_forma=1))


class TareaDeUnidades(Base):
    def tarea(self):
        r = self.cliente.get(f"/api/tareas?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return next(t for t in r.get_json()["tareas"] if t["id"] == "unidades")

    def filas(self, tarea):
        return [dict(zip(tarea["columns"], f)) for f in tarea["rows"]]

    def test_cada_unidad_suma_sus_dos_puestos(self):
        self.sembrar("sala_inc", COLS_INC_SALA, DESLIZAN)
        tarea = self.tarea()
        self.assertEqual([(f["posicion"], f["puestos"], f["ordenos_dia"], f["deslizamiento_pct"]) for f in self.filas(tarea)],
                         [(1, [1, 5], 100, 20)])
        self.assertEqual((tarea["cantidad"], tarea["por_unidad"]), (1, True))
        self.assertIn("Unidades con deslizamiento en más del 15 %", tarea["descripcion"])
        self.assertIn("los dos puestos", tarea["descripcion"])
        self.assertNotIn("ordeno_inc", self.pedidos)          # la de la rotativa: en la espina no existe esa tabla
        self.assertNotIn("sala_inc", self.pedidos)            # está al día: no se vuelve a pedir

    def test_sin_calcular_todavia_pide_la_consulta_de_la_sala(self):
        tarea = self.tarea()
        self.assertTrue(tarea["calculando"])
        self.assertIn("sala_inc", self.pedidos)
        self.assertNotIn("ordeno_inc", self.pedidos)

    def test_vencida_se_muestra_y_se_vuelve_a_pedir(self):
        self.sembrar("sala_inc", COLS_INC_SALA, DESLIZAN, hace_s=app._CACHE_TTL_S + 1)
        self.assertEqual(self.tarea()["cantidad"], 1)
        self.assertIn("sala_inc", self.pedidos)

    def test_sin_unidades_compartidas_se_lista_por_puesto(self):
        self.sin_compartir()
        self.sembrar("sala_inc", COLS_INC_SALA, DESLIZAN)
        tarea = self.tarea()
        self.assertEqual([f["posicion"] for f in self.filas(tarea)], [5, 2])
        self.assertFalse(tarea["por_unidad"])
        self.assertNotIn("puestos", tarea["columns"])
        self.assertIn("Puestos con", tarea["descripcion"])

    COLUMNAS_DE_LA_FILA = ("posicion", "ordenos_dia", "deslizamiento_pct", "bloqueo_pct", "patadas", "recolocaciones",
                           "retiradas", "prod_relativa_pct")

    def test_cada_columna_trae_su_medida_sumada(self):
        self.sembrar("sala_inc", COLS_INC_SALA, [
            incidencias_de(1, 1, desliz=20, ordenos_con_desliz=20, patadas=1, bloqueos=2, ordenos_con_bloqueo=2,
                           recoloc=3, retiradas=4, prod_relativa_pct=90.0),
            incidencias_de(2, 5, patadas=10, recoloc=20, retiradas=30, prod_relativa_pct=70.0)])
        fila = self.filas(self.tarea())[0]
        self.assertEqual([fila[c] for c in self.COLUMNAS_DE_LA_FILA], [1, 100, 20, 2, 11, 23, 34, 80])

    def test_en_la_rotativa_cada_columna_trae_su_medida(self):
        columnas = ["posicion", "ordenos_dia", "ordenos_con_desliz", "ordenos_con_bloqueo", "patadas", "recoloc",
                    "retiradas", "prod_relativa_pct"]
        self.sembrar("ordeno_inc", columnas, [[33, 50, 10, 1, 2, 3, 4, 91.0]])
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "rotativa"):
            tarea = self.tarea()
        self.assertEqual([self.filas(tarea)[0][c] for c in self.COLUMNAS_DE_LA_FILA], [33, 50, 20, 2, 2, 3, 4, 91])
        self.assertFalse(tarea["por_unidad"])
        self.assertNotIn("sala_inc", self.pedidos)

    def test_justo_en_el_limite_no_se_lista(self):
        # 15 de los 100 ordeños de la unidad: el 15 % exacto, que es el límite de fábrica.
        self.sembrar("sala_inc", COLS_INC_SALA,
                     [incidencias_de(1, 1, desliz=15, ordenos_con_desliz=15), incidencias_de(2, 5)])
        self.assertEqual(self.tarea()["cantidad"], 0)

    def test_con_los_limites_en_cero_habla_de_unidades(self):
        unidades_config.guardar(TAMBO, "convencional", {"limites": {"deslizamientos": 0, "bloqueos": 0}})
        self.sembrar("sala_inc", COLS_INC_SALA, DESLIZAN)
        tarea = self.tarea()
        self.assertEqual(tarea["cantidad"], 0)
        self.assertIn("no se lista ninguna unidad", tarea["descripcion"])

    def test_con_la_sala_mal_cargada_lo_dice_en_vez_de_listar(self):
        self.sembrar("sala_inc", COLS_INC_SALA, OTRA_FORMA)
        tarea = self.tarea()
        self.assertEqual((tarea["cantidad"], tarea["rows"]), (0, []))
        self.assertIn("2 lados × 4 puestos", tarea["problema"])


class FichaDelPuesto(Base):
    """Los contadores («desliz ×2») de la ficha que se abre al tocar un puesto en «Sala en vivo» y en la tablet."""
    COLS = ["momento_ordeno", "lado", "puesto", "rp", "grupo"]

    def puestos(self, incidencias, foto=((1, 1), (2, 5), (1, 3))):
        """La foto en vivo con una vaca en cada (lado, puesto) de `foto`, y esas incidencias de las últimas 24 horas."""
        self.sembrar("sala_vivo:15", self.COLS, [["2026-11-20 01:11:00", lado, puesto, 100 + puesto, 10]
                                                 for lado, puesto in foto])
        self.sembrar("sala_inc", COLS_INC_SALA, incidencias)
        r = self.cliente.get(f"/api/sala?tambo={TAMBO}&modo=vivo")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        datos = r.get_json()
        return {f[datos["columns"].index("puesto")]: dict(zip(datos["columns"], f)) for f in datos["rows"]}

    DE_A_UNO = [incidencias_de(1, 1, desliz=2, bloqueos=1), incidencias_de(2, 5, desliz=3, patadas=4),
                incidencias_de(2, 7, recoloc=6)]

    def test_los_dos_puestos_de_la_unidad_muestran_su_suma(self):
        puestos = self.puestos(self.DE_A_UNO)
        for p in (1, 5):
            with self.subTest(puesto=p):
                self.assertEqual([puestos[p][c] for c in ("desliz", "bloqueos", "patadas", "ordenos_dia")], [5, 1, 4, 100])
        self.assertEqual(puestos[3]["recoloc"], 6)        # lo de la unidad 3, aunque haya pasado en el puesto 7

    def test_sin_compartir_cada_puesto_muestra_lo_suyo(self):
        self.sin_compartir()
        puestos = self.puestos(self.DE_A_UNO)
        self.assertEqual((puestos[1]["desliz"], puestos[5]["desliz"], puestos[3]["recoloc"]), (2, 3, 0))

    def test_con_la_sala_mal_cargada_no_se_junta(self):
        puestos = self.puestos(OTRA_FORMA, foto=((1, 1), (1, 5)))        # en esa sala el puesto 5 es del lado 1
        self.assertEqual((puestos[1]["desliz"], puestos[5]["desliz"]), (50, 50))
        self.assertNotIn("unidad_de_chips", puestos[1])

    def test_la_ficha_dice_de_que_unidad_son_los_contadores(self):
        puestos = self.puestos(self.DE_A_UNO)
        self.assertEqual([puestos[p]["unidad_de_chips"] for p in (1, 5, 3)], [1, 1, 3])

    def test_sin_compartir_la_ficha_no_nombra_ninguna_unidad(self):
        self.sin_compartir()
        self.assertNotIn("unidad_de_chips", self.puestos(self.DE_A_UNO)[1])

    def test_con_un_solo_lado_la_ficha_no_nombra_ninguna_unidad(self):
        # Con un lado no hay puesto de enfrente que sumar: el puesto es la unidad, como en «Tareas» y en el aviso.
        with mock.patch.object(sala_convencional, "configuracion",
                               lambda tambo: {"lados": 1, "puestos_por_lado": 8, "ventana_vivo_min": 15}):
            puestos = self.puestos([incidencias_de(1, 1, desliz=2), incidencias_de(1, 5, desliz=3)],
                                   foto=((1, 1), (1, 5)))
        self.assertEqual((puestos[1]["desliz"], puestos[5]["desliz"]), (2, 3))
        self.assertNotIn("unidad_de_chips", puestos[1])


class AvisoDeIncidencias(Base):
    def lineas(self, incidencias, reportes=None):
        self.sembrar("sala_inc", COLS_INC_SALA, incidencias)
        return self.avisar(reportes)

    def avisar(self, reportes=None):
        with mock.patch.object(app.cicla, "credenciales", lambda: ("", "")), \
                mock.patch.object(app, "_conexion_laser", lambda tambo: (None, None)), \
                mock.patch.object(app, "_lineas_alerta_balance", lambda *a: []), \
                mock.patch.object(app, "_scores_rutina_de_hoy", lambda tambo: []), \
                mock.patch.object(app.bitacora, "abiertos_por_puesto", lambda tambo: reportes or {5: "07/12"}):
            return [x for x in app._lineas_alertas_puntuales(TAMBO) if "Incidencias" in x]

    def test_la_unidad_suma_sus_dos_puestos_y_toma_el_reporte_de_cualquiera(self):
        lineas = self.lineas([incidencias_de(1, 1, desliz=6), incidencias_de(2, 5, desliz=6),
                              *[incidencias_de(1, p, desliz=1) for p in (2, 3, 4)],
                              *[incidencias_de(2, p) for p in (6, 7, 8)]])
        self.assertEqual(len(lineas), 1, lineas)
        self.assertIn("1 unidad(es)", lineas[0])
        self.assertIn("unidad 1 (puestos 1 y 5) (12, ya reportado el 07/12)", lineas[0])

    def test_con_un_reporte_en_cada_puesto_dice_el_mas_viejo(self):
        lineas = self.lineas([incidencias_de(1, 1, desliz=6), incidencias_de(2, 5, desliz=6),
                              *[incidencias_de(1, p, desliz=1) for p in (2, 3, 4)]],
                             reportes={1: "2026-12-08", 5: "2026-12-01"})
        self.assertIn("ya reportado el 2026-12-01", lineas[0])

    def test_cuenta_tambien_las_recolocaciones(self):
        lineas = self.lineas([incidencias_de(1, 1, recoloc=12), *[incidencias_de(1, p, desliz=1) for p in (2, 3, 4)],
                              *[incidencias_de(2, p) for p in (5, 6, 7, 8)]])
        self.assertIn("unidad 1 (puestos 1 y 5) (12", lineas[0])

    def test_sin_unidades_compartidas_avisa_por_puesto(self):
        self.sin_compartir()
        lineas = self.lineas([incidencias_de(1, 1, desliz=12),
                              *[incidencias_de(1, p, desliz=1) for p in (2, 3, 4)],
                              *[incidencias_de(2, p, desliz=1) for p in (5, 6, 7, 8)]], reportes={8: "07/12"})
        self.assertIn("1 puesto(s)", lineas[0])
        self.assertIn("puesto 1 (12)", lineas[0])
        self.assertNotIn("unidad", lineas[0].split("Posible")[0])

    def consultando(self, filas):
        """Lo que contesta la base cuando el aviso tiene que ir a buscar el dato."""
        app.db.run_query.side_effect = None
        app.db.run_query.return_value = {"columns": list(COLS_INC_SALA), "rows": filas, "truncated": False}
        lineas = self.avisar()
        app.db.run_query.assert_called_once_with(sala_convencional.sql_sala_incidencias(), tambo=TAMBO, max_rows=500)
        return lineas

    CON_LA_1_MAL = [incidencias_de(1, 1, desliz=12), *[incidencias_de(1, p, desliz=1) for p in (2, 3, 4)],
                    *[incidencias_de(2, p) for p in (5, 6, 7, 8)]]

    def test_sin_nada_calculado_consulta_antes_de_avisar(self):
        self.assertIn("unidad 1 (puestos 1 y 5)", self.consultando(self.CON_LA_1_MAL)[0])

    def test_con_lo_calculado_vencido_consulta_de_nuevo(self):
        self.sembrar("sala_inc", COLS_INC_SALA, [incidencias_de(1, 3, desliz=40), incidencias_de(2, 7)],
                     hace_s=app._CACHE_TTL_S + 1)
        lineas = self.consultando(self.CON_LA_1_MAL)
        self.assertIn("unidad 1 (puestos 1 y 5)", lineas[0])
        self.assertNotIn("unidad 3", lineas[0])

    def test_con_la_sala_mal_cargada_dice_por_que_no_se_evalua(self):
        lineas = self.lineas(OTRA_FORMA)
        self.assertEqual(len(lineas), 1, lineas)
        self.assertIn("no se pudo evaluar", lineas[0])
        self.assertIn("2 lados × 4 puestos", lineas[0])


class BocasDelDiagnostico(Base):
    """«¿Alguna boca o unidad de ordeñe caída?»: en la espina DelPro tiene un equipo por puesto, y la unidad es una sola."""
    DIAS = ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-07"]

    def bocas(self, rotos=(), sin_compartir=False, filas=None):
        if sin_compartir:
            self.sin_compartir()
        # 20 ordeños por puesto y día; los puestos «rotos» no ordeñan nada el último.
        filas = filas if filas is not None else [
            [d, p, 20, 200.0, 1 + (p > 4)] for d in self.DIAS for p in range(1, 9) if not (d == self.DIAS[-1] and p in rotos)]
        vacas = [[d, 1000 + n, n, 21, 150, 2, 40.0, 1] for d in self.DIAS for n in range(1, 21)]
        pedidos = []

        def run_query(sql, *a, **k):
            if "FROM AnimalDaily ad JOIN BasicAnimal b" in " ".join(sql.split()):
                return {"columns": [], "rows": vacas, "truncated": False}
            if "MilkingDevice" in sql or "MPCNo" in sql:
                pedidos.append(sql)
                con_lado = "MPCNo" in sql
                return {"columns": [], "rows": filas if con_lado else [f[:4] for f in filas], "truncated": False}
            return {"columns": [], "rows": [], "truncated": False}

        with mock.patch.object(diagnostico_baja.db, "run_query", run_query), \
                mock.patch.object(diagnostico_baja, "ith_de", lambda dias: {}), \
                mock.patch.object(diagnostico_baja, "_consumos_mixer", lambda *a: (None, "sin mixer en la prueba")):
            informe = diagnostico_baja.generar(TAMBO, self.DIAS[-1], self.DIAS[0], self.DIAS[2])
        return diagnostico_baja._salida.datos.get("bocas"), informe, pedidos

    def test_se_juntan_los_dos_puestos_de_cada_unidad(self):
        bocas, informe, pedidos = self.bocas(rotos=(2, 6))
        self.assertEqual((bocas["es"], bocas["medidas"]), ("unidad", 4))
        self.assertEqual([(c["boca"], c["puestos"], c["ratio"]) for c in bocas["caidas"]], [(2, [2, 6], 0.0)])
        self.assertIn("unidades medidas", informe)
        self.assertIn("MPCNo", pedidos[0])

    def test_un_solo_puesto_parado_deja_la_unidad_a_la_mitad(self):
        bocas, _, _ = self.bocas(rotos=(2,))
        self.assertEqual([(c["boca"], round(c["ratio"], 2)) for c in bocas["caidas"]], [(2, 0.5)])

    def test_un_ordeno_en_el_puesto_cero_no_se_le_suma_a_ninguna_unidad(self):
        # El puesto 0 daría la unidad 4 si se lo contara: con sus 500 ordeños tapados, la 4 parada no se vería.
        filas = [[d, p, 20, 200.0, 1 + (p > 4)] for d in self.DIAS for p in range(1, 9)
                 if not (d == self.DIAS[-1] and p in (4, 8))]
        bocas, _, _ = self.bocas(filas=filas + [[d, 0, 500, 5000.0, 1] for d in self.DIAS])
        self.assertEqual([(c["boca"], c["ratio"]) for c in bocas["caidas"]], [(4, 0.0)])

    def test_sin_numero_de_puesto_no_dice_que_estan_todas_bien(self):
        bocas, _, _ = self.bocas(filas=[[d, None, 160, 1600.0, None] for d in self.DIAS])
        self.assertIsNone(bocas)

    def test_sin_compartir_sigue_por_boca(self):
        bocas, informe, pedidos = self.bocas(rotos=(2,), sin_compartir=True)
        self.assertEqual((bocas["es"], bocas["medidas"]), ("boca", 8))
        self.assertNotIn("MPCNo", pedidos[0])
        self.assertIn("bocas medidas", informe)

    def test_en_la_rotativa_la_boca_sigue_siendo_la_del_equipo(self):
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "rotativa"):
            bocas, informe, pedidos = self.bocas(rotos=(2,))
        self.assertEqual((bocas["es"], bocas["medidas"]), ("boca", 8))
        self.assertNotIn("MPCNo", pedidos[0])
        self.assertIn("bocas medidas", informe)

    def con_sala_de(self, puestos_por_lado):
        return mock.patch.object(sala_convencional, "configuracion",
                                 lambda tambo: {"lados": 2, "puestos_por_lado": puestos_por_lado, "ventana_vivo_min": 15})

    def test_con_menos_puestos_cargados_sigue_por_boca_y_dice_por_que(self):
        with self.con_sala_de(2):
            bocas, informe, _ = self.bocas(rotos=(2,))
        self.assertEqual((bocas["es"], bocas["medidas"]), ("boca", 8))
        self.assertEqual([c["boca"] for c in bocas["caidas"]], [2])
        self.assertIn("(no se suman los dos puestos de cada unidad. Hay ordeños hasta el puesto 8", informe)

    def test_con_los_lados_cruzados_tampoco_junta(self):
        # Cargada como 2 × 5 todos los puestos entran, pero DelPro anota el lado 2 desde el 5: son 4 por lado.
        with self.con_sala_de(5):
            bocas, informe, _ = self.bocas()
        self.assertEqual(bocas["es"], "boca")
        self.assertIn("2 lados × 5 puestos, pero DelPro registra", informe)

    def test_los_kg_son_de_los_dos_puestos_y_lo_de_afuera_no_se_suma(self):
        filas = [["2026-11-01", p, 20, 100.0 + p, 1 + (p > 4)] for p in range(1, 9)] + [["2026-11-01", 9, 1, 50.0, 2]]
        juntas, es, problema = diagnostico_baja._juntar_unidades(filas, 2, 4)
        self.assertEqual((es, problema), ("unidad", None))
        self.assertEqual(sorted(juntas)[0], ["2026-11-01", 1, 40, 206.0])        # puestos 1 y 5; el 9 no es de la sala

    def test_el_veredicto_sigue_nombrando_las_bocas(self):
        causa = veredicto_baja._equipo({"bocas": {"es": "boca", "medidas": 60, "caidas": [{"boca": 7, "ratio": 0.3}]}})
        self.assertIn("Boca 7: ordeñó 30 % de lo habitual.", causa["evidencia"])
        self.assertIn("boca(s)", causa["titulo"])

    def test_sin_caidas_el_veredicto_habla_de_unidades(self):
        causa = veredicto_baja._equipo({"bocas": {"es": "unidad", "medidas": 30, "caidas": []}})
        self.assertEqual(causa["evidencia"], ["Ninguna de las 30 unidades medidas cayó de forma llamativa."])

    def test_el_veredicto_las_nombra_como_unidades(self):
        causa = veredicto_baja._equipo({"bocas": {"es": "unidad", "medidas": 30,
                                                  "caidas": [{"boca": 5, "puestos": [5, 35], "ratio": 0.2}]}})
        self.assertIn("Unidad 5 (puestos 5 y 35): ordeñó 20 % de lo habitual.", causa["evidencia"])
        self.assertIn("unidad", causa["titulo"])


class LaConsultaDeBocas(unittest.TestCase):
    """La consulta del diagnóstico, de verdad, contra SQLite: por puesto y lado donde la unidad es compartida."""

    def correr(self, por_puesto):
        with mock.patch.object(diagnostico_baja, "_del_rebano", lambda tambo, alias_ad="ad": "1 = 1"):
            sql = diagnostico_baja.sql_bocas("2026-11-01", "2026-11-02", TAMBO, por_puesto=por_puesto)
        sql = re.sub(r"OPTION \([^)]*\)", "", sql).replace("CAST(ad.Date AS date)", "date(ad.Date)")
        base = sqlite3.connect(":memory:")
        self.addCleanup(base.close)
        base.executescript("CREATE TABLE SessionMilkYield (OID, AnimalDaily, MilkingDevice, BeginTime, TotalYield);"
                           "CREATE TABLE AnimalDaily (OID, Date, GCRecord);"
                           "CREATE TABLE SessionMilkYieldEx (OID, MPCNo, SideNo);")
        # (equipo de DelPro, puesto, lado, kg): el último, un ordeño del puesto 1 anotado en el otro lado.
        for i, (equipo, puesto, lado, kg) in enumerate([(70, 1, 1, 10.0), (70, 1, 1, 12.0), (71, 5, 2, 9.0), (70, 1, 2, 5.0)]):
            base.execute("INSERT INTO SessionMilkYield VALUES (?,?,?,?,?)", (i, i, equipo, "2026-11-01 05:00:00", kg))
            base.execute("INSERT INTO AnimalDaily VALUES (?,?,NULL)", (i, "2026-11-01"))
            base.execute("INSERT INTO SessionMilkYieldEx VALUES (?,?,?)", (i, puesto, lado))
        cursor = base.execute(sql)
        return [d[0] for d in cursor.description], sorted(list(f) for f in cursor.fetchall())

    def test_por_puesto_trae_el_puesto_y_el_lado(self):
        self.assertEqual(self.correr(True), (["fecha", "boca", "ordenes", "kg", "lado"], [
            ["2026-11-01", 1, 1, 5.0, 2], ["2026-11-01", 1, 2, 22.0, 1], ["2026-11-01", 5, 1, 9.0, 2]]))

    def test_sin_eso_va_por_el_equipo_como_antes(self):
        self.assertEqual(self.correr(False), (["fecha", "boca", "ordenes", "kg"], [
            ["2026-11-01", 70, 3, 27.0], ["2026-11-01", 71, 1, 9.0]]))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaPantallaDeTareas(unittest.TestCase):
    def pintar(self, tarea):
        with io.StringIO(pagina_web.fuente()) as f:
            html = f.read()
        inicio = html.index("const ORDEN_TAREAS")
        codigo = """
            const els = {}, document = { getElementById: id => els[id] ||
                (els[id] = { innerHTML: '', querySelectorAll: () => [], addEventListener() {} }) };
            const fmt = x => String(x), escHtml = s => String(s).replace(/</g, '&lt;'), mantenimientoItemsHTML = () => '',
                esColumnaDeVaca = () => false, enlaceRP = () => '';
        """ + f"let tareaAbierta = 'unidades', tareasData = [{json.dumps(tarea)}];\n"
        codigo += html[inicio:html.index("\n}\n", html.index("function pintarDetalleTarea() {")) + 3]
        codigo += "tareaAbierta = tareasData[0].id; pintarTareas(); process.stdout.write(JSON.stringify([els['tareas-grid'].innerHTML, " \
                  "els['tareas-detalle'].innerHTML]));"
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    COLUMNAS = ["posicion", "ordenos_dia", "deslizamiento_pct", "bloqueo_pct", "patadas", "recolocaciones", "retiradas",
                "prod_relativa_pct"]

    def tarea(self, **cambios):
        return {"id": "unidades", "titulo": "Unidades de ordeño a revisar", "descripcion": "d", "cantidad": 1,
                "limites": {"deslizamientos": 15, "bloqueos": 6}, "columns": self.COLUMNAS + ["puestos"],
                "rows": [[1, 100, 20, 0, 0, 0, 0, 100, [1, 31]]], "por_unidad": True, **cambios}

    def test_la_tabla_dice_unidad_y_sus_dos_puestos(self):
        _, detalle = self.pintar(self.tarea())
        self.assertIn("<th>Unidad</th>", detalle)
        self.assertIn("puestos 1 y 31", detalle)
        self.assertNotIn("<th>Puesto</th>", detalle)

    def test_sin_nada_para_revisar_dice_ninguna_unidad(self):
        _, detalle = self.pintar(self.tarea(cantidad=0, rows=[]))
        self.assertIn("Ninguna unidad", detalle)

    def test_lo_que_esta_en_cero_va_aparte_y_nada_se_interpreta_como_html(self):
        grilla, _ = self.pintar(self.tarea(cantidad=0, rows=[], titulo="Unidades <b>"))
        self.assertIn("Al día", grilla)
        self.assertIn("Unidades &lt;b>", grilla)

    def test_las_fechas_llevan_el_dia_y_las_columnas_su_nombre(self):
        _, detalle = self.pintar({"id": "unidades2", "titulo": "Celos", "descripcion": "d", "cantidad": 1,
                                  "columns": ["celo", "horas_desde_el_celo", "ultimo_parto"],
                                  "rows": [["2026-12-24 06:30", 20, None]]})
        self.assertIn("jue 24/12/2026 06:30", detalle)
        self.assertIn("Horas desde el celo", detalle)
        self.assertIn("—", detalle)

    def test_la_rotativa_sigue_diciendo_puesto(self):
        _, detalle = self.pintar(self.tarea(por_unidad=False, columns=self.COLUMNAS,
                                            rows=[[33, 60, 20, 0, 0, 0, 0, 100]]))
        self.assertIn("<th>Puesto</th>", detalle)
        self.assertNotIn("puestos", detalle)

    def test_con_un_problema_no_muestra_un_cero_ni_un_visto(self):
        grilla, detalle = self.pintar(self.tarea(cantidad=0, rows=[], problema="Hay ordeños hasta el puesto 60."))
        self.assertIn("Hay ordeños hasta el puesto 60.", detalle)
        self.assertNotIn("✔", detalle)
        self.assertNotIn("cero", grilla)
        self.assertIn("—", grilla)


if __name__ == "__main__":
    unittest.main()
