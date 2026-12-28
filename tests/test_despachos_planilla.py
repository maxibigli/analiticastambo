# -*- coding: utf-8 -*-
"""Despachos de leche por Excel o a mano: la lectura, la base propia, las rutas y dónde se usa. Sin red ni DelPro.

    python -X utf8 -m unittest tests.test_despachos_planilla -v
"""
import datetime
import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import openpyxl

import app
import configuracion_tambo
import despachos_planilla as dp
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node

TITULOS = [t for t, _c in dp.MODELOS["tambo"]]


def libro(filas, titulos=TITULOS, antes=()):
    wb = openpyxl.Workbook()
    for f in [*antes, titulos, *filas]:
        wb.active.append(list(f))
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def fila(fecha="10/12/2026 06:30", remito="1001", litros=7000, tanque="T1", **mas):
    v = {"fecha": fecha, "remito": remito, "litros": litros, "tanque": tanque, **mas}
    return [v.get(c) for _t, c in dp.MODELOS["tambo"]]


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for objeto, nombre, valor in ((dp, "RUTA_DB", os.path.join(d.name, "e.db")),
                                      (configuracion_tambo, "_RUTA", os.path.join(d.name, "c.json"))):
            p = mock.patch.object(objeto, nombre, valor)
            p.start()
            self.addCleanup(p.stop)

    def subir(self, filas, confirmar=True, parte="tambo", tambo="san_jose", **k):
        return dp.excel(tambo, parte, libro(filas, **k), "ana", confirmar)


class Lectura(Base):
    def test_el_modelo_vacio_se_reconoce_y_no_tiene_filas(self):
        for parte in dp.PARTES:
            r = dp.excel("san_jose", parte, dp.modelo(parte), "ana")
            self.assertEqual([len(r[k]) for k in ("nuevas", "cambian", "iguales", "errores")], [0, 0, 0, 0])

    def test_todos_los_titulos_de_los_modelos_van_a_su_campo(self):
        for modelo in dp.MODELOS.values():
            for titulo, campo in modelo:
                self.assertEqual(dp._CAMPO_DE[dp._titulo(titulo)], campo, titulo)

    def test_entiende_numeros_y_fechas_como_se_escriben_aca(self):
        r = self.subir([fila(litros="23.500", grasa="3,65", temperatura="3.8"),
                        fila(fecha=datetime.datetime(2026, 12, 11, 6, 0), remito=1002, litros=7000.5, rcs="250"),
                        fila(fecha=datetime.date(2026, 12, 12), remito="1003", temperatura=0)])
        a, b, c = r["nuevas"]
        self.assertEqual((a["litros"], a["grasa"], a["temperatura"], a["fecha"]), (23500, 3.65, 3.8, "2026-12-10 06:30"))
        self.assertEqual((b["remito"], b["litros"], b["rcs"], b["fecha"]), ("1002", 7000.5, 250, "2026-12-11 06:00"))
        self.assertEqual((c["fecha"], c["temperatura"]), ("2026-12-12", None))

    def test_lo_que_no_sirve_se_dice_con_su_renglon_y_lo_demas_entra(self):
        r = self.subir([fila(), fila(remito="2", litros=None), fila(fecha="31/02/2026", remito="3"), fila(remito="4", grasa=36),
                        fila(remito="5", litros="siete mil"), fila(remito="6", completado="No"), fila(remito="1001"), [None] * 16,
                        fila(remito="8", fecha="10/12/2031")])
        self.assertEqual([f["remito"] for f in r["nuevas"]], ["1001"])
        self.assertEqual([e["renglon"] for e in r["errores"]], [3, 4, 5, 6, 7, 8, 10])
        self.assertIn("Faltan los litros", r["errores"][0]["motivo"])
        self.assertIn("repetido", r["errores"][5]["motivo"])

    def test_los_titulos_pueden_estar_mas_abajo_y_en_otro_orden(self):
        r = self.subir([[7000, "10/12/2026", 55]], parte="usina", titulos=["LITROS", "Fecha entrega", "U.F.C."], antes=[["Usina Tal"], []])
        self.assertEqual((r["nuevas"][0]["litros"], r["nuevas"][0]["ufc"]), (7000, 55))

    def test_lo_que_no_es_un_excel_de_despachos_se_rechaza_con_un_motivo(self):
        for datos in (b"hola", b"PK\x03\x04roto", b"\xd0\xcf\x11\xe0roto", libro([[1]], titulos=["Otra cosa"])):
            with self.assertRaises(dp.PlanillaError):
                dp.excel("san_jose", "tambo", datos, "ana")

    def test_sin_la_libreria_de_xls_se_explica(self):
        with mock.patch.dict("sys.modules", {"xlrd": None}), self.assertRaisesRegex(dp.PlanillaError, "xlsx"):
            dp.excel("san_jose", "tambo", b"\xd0\xcf\x11\xe0" + b"0" * 600, "ana")


class Guardar(Base):
    def test_mirar_no_guarda_y_repetir_no_duplica(self):
        self.subir([fila()], confirmar=False)
        self.assertEqual(dp.listar("san_jose", "tambo"), [])
        self.subir([fila()])
        r = self.subir([fila()])
        self.assertEqual((len(r["nuevas"]), len(r["iguales"]), len(dp.listar("san_jose", "tambo"))), (0, 1, 1))

    def test_dos_iguales_sin_remito_son_dos_despachos(self):
        for _ in range(2):
            self.subir([fila(remito=None), fila(remito=None)])
        self.assertEqual(len(dp.listar("san_jose", "tambo")), 2)

    def test_un_cambio_corrige_y_lo_vacio_no_borra(self):
        self.subir([fila(grasa=3.6)])
        r = self.subir([fila(litros=7100)])
        self.assertEqual(r["cambian"][0]["cambios"], ["litros"])
        f, = dp.listar("san_jose", "tambo")
        self.assertEqual((f["litros"], f["grasa"], f["modificado_por"]), (7100, 3.6, "ana"))

    def test_una_anulada_no_vuelve_con_el_excel_pero_se_puede_restaurar(self):
        self.subir([fila()])
        nro = dp.listar("san_jose", "tambo")[0]["id"]
        dp.anular("san_jose", nro, "ana")
        self.assertEqual(len(self.subir([fila()])["anuladas"]), 1)
        self.assertEqual(dp.listar("san_jose", "tambo"), [])
        dp.anular("san_jose", nro, "ana", volver=True)
        self.assertEqual(len(dp.listar("san_jose", "tambo")), 1)

    def test_a_mano_no_deja_repetir_un_remito_ni_al_restaurar(self):
        datos = {"fecha": "2026-12-10", "litros": "7.000", "remito": "9"}
        nro = dp.guardar("san_jose", "usina", datos, "ana")
        with self.assertRaisesRegex(dp.PlanillaError, "ya está"):
            dp.guardar("san_jose", "usina", datos, "ana")
        dp.guardar("san_jose", "usina", {**datos, "id": nro, "litros": 7050}, "ana")
        self.assertEqual(dp.listar("san_jose", "usina")[0]["litros"], 7050)
        dp.anular("san_jose", nro, "ana")
        dp.guardar("san_jose", "usina", datos, "ana")
        with self.assertRaises(dp.PlanillaError):
            dp.anular("san_jose", nro, "ana", volver=True)

    def test_cada_tambo_ve_y_toca_solo_lo_suyo(self):
        self.subir([fila()])
        nro = dp.listar("san_jose", "tambo")[0]["id"]
        self.assertEqual(dp.listar("lamartina", "tambo"), [])
        for hacer in (lambda: dp.anular("lamartina", nro, "x"),
                      lambda: dp.guardar("lamartina", "tambo", {"id": nro, "fecha": "2026-12-10", "litros": 1}, "x")):
            with self.assertRaises(dp.PlanillaError):
                hacer()

    def test_si_algo_falla_no_queda_a_medias(self):
        with mock.patch.object(dp, "_insertar", side_effect=[1, sqlite3.OperationalError("x")]), self.assertRaises(sqlite3.Error):
            self.subir([fila(), fila(remito="2")])
        self.assertEqual(dp.listar("san_jose", "tambo"), [])


class Rutas(Base):
    def setUp(self):
        super().setUp()
        configuracion_tambo.guardar("san_jose", {"caudalimetro": "planilla", "usina_lactea": "planilla"})
        self.c = app.app.test_client()
        self.entrar("admin")

    def entrar(self, rol):
        with self.c.session_transaction() as s:
            s.update(usuario="ana", rol=rol, tambos=None)

    def pedir(self, ruta, **k):
        with mock.patch.object(app, "_warmup"):
            return self.c.get(ruta, query_string={"tambo": "san_jose", **k})

    def mandar(self, datos, confirmar="", parte="tambo"):
        with mock.patch.object(app, "_warmup"):
            return self.c.post(f"/api/despachos/excel?tambo=san_jose&parte={parte}&confirmar={confirmar}",
                               data={"archivo": (io.BytesIO(datos), "d.xlsx")})

    def cargar_las_dos(self):
        self.mandar(libro([fila(), fila(fecha="11/12/2026 06:00", remito="1002")]), "1")
        self.mandar(libro([["10/12/2026", 6700, 3.7, 3.4, 20], ["11/12/2026", 6990, 3.7, 3.4, 90]],
                          titulos=["Fecha", "Litros", "% de grasa", "% de proteína", "UFC (miles/ml)"]), "1", "usina")

    def test_subir_ver_corregir_y_anular(self):
        self.assertFalse(self.mandar(libro([fila()])).json["guardado"])
        self.assertTrue(self.mandar(libro([fila()]), "1").json["guardado"])
        rango = {"parte": "tambo", "desde": "2026-12-01", "hasta": "2026-12-28"}
        d = self.pedir("/api/despachos", **rango).json
        self.assertEqual((len(d["filas"]), d["usa"], d["filas"][0]["usuario"]), (1, {"tambo": True, "usina": True}, "ana"))
        nro = d["filas"][0]["id"]
        self.assertEqual(self.c.post("/api/despachos/anular?tambo=san_jose", json={"id": nro}).status_code, 200)
        self.assertTrue(self.pedir("/api/despachos", **rango).json["filas"][0]["anulado_en"])

    def test_los_pedidos_malos_dan_400_con_motivo(self):
        for r in (self.mandar(b"nada"), self.mandar(libro([fila()]), parte="otra"), self.pedir("/api/despachos", parte="x"),
                  self.pedir("/api/despachos", desde="ayer"), self.c.post("/api/despachos?tambo=san_jose", json=[1]),
                  self.c.post("/api/despachos/anular?tambo=san_jose", json={"id": 2 ** 70}),
                  self.c.post("/api/despachos/excel?tambo=san_jose&parte=tambo")):
            self.assertEqual(r.status_code, 400)
            self.assertTrue(r.json["error"])

    def test_solo_un_administrador(self):
        self.entrar("operario")
        self.assertEqual(self.pedir("/api/despachos").status_code, 403)
        self.assertEqual(self.mandar(libro([fila()]), "1").status_code, 403)

    def test_el_modelo_se_baja(self):
        r = self.pedir("/api/despachos/modelo", parte="tambo")
        self.assertEqual([c.value for c in openpyxl.load_workbook(io.BytesIO(r.data)).worksheets[0][1]], TITULOS)

    def test_cargas_calidad_y_comparacion_salen_de_la_planilla(self):
        self.cargar_las_dos()
        rango = {"desde": "2026-12-01", "hasta": "2026-12-28"}
        c = self.pedir("/api/cicla/cargas", **rango).json
        self.assertEqual((c["origen"], c["resumen"]["lts_venta"], c["cargas"][0]["fecha"]), ("planilla", 14000, "10/12/2026 06:30"))
        d = self.pedir("/api/entregas/comparar", **rango).json
        self.assertEqual([(x["fecha"], x["diferencia"], x["alerta"]) for x in d["dias"]],
                         [("2026-12-10", 300, True), ("2026-12-11", 10, False)])

        class Hoy(datetime.date):
            @classmethod
            def today(cls):
                return cls(2027, 1, 3)
        with mock.patch("rutas.entregas.datetime.date", Hoy):
            e = self.pedir("/api/laser/entregas").json
        self.assertEqual((e["fuente"], e["periodo"], len(e["entregas"])), ("planilla", "anterior", 2))
        self.assertIn("mes anterior", e["aviso"])

    def test_balance_de_la_sala_a_la_usina(self):
        self.cargar_las_dos()
        kg = {"columns": ["fecha", "kg", "vacas"], "rows": [["2026-12-10", 6900.0, 400], ["2026-12-11", 6900.0, 400]]}
        with mock.patch.object(app.db, "run_query", return_value=kg), \
                mock.patch.object(app, "_precio_leche_balance", return_value={"valor": 500.0}):
            app._cache.clear()
            b = app._balance_leche("san_jose", datetime.date(2026, 12, 1), datetime.date(2026, 12, 28))
            app._cache.clear()
        self.assertEqual((b["tanque_fuente"], b["camion_fuente"], b["tanque_disponible"]), ("planilla", "planilla", True))
        self.assertEqual((b["totales"]["lts_venta"], b["totales"]["lts_comprador"], b["totales"]["valor_dif_camion"]), (14000, 13690, 155000))

    def test_grasa_y_proteina_para_alimentacion(self):
        self.cargar_las_dos()
        comp = app._composicion_del_tambo("san_jose", {"desde": "2026-12-01", "hasta": "2026-12-28", "usina": {"entregas": []}})
        self.assertEqual((comp["usina"]["grasa"], comp["usina"]["entregas"]), (3.7, 2))

    def test_la_configuracion_devuelve_lo_elegido(self):
        with mock.patch("rutas.administracion.dia_tambo.de_delpro", return_value=0):
            cfg = self.pedir("/api/configuracion").json["config"]
        self.assertEqual((cfg["caudalimetro"], cfg["usina_lactea"]), ("planilla", "planilla"))

    def test_la_ponderosa_puede_pasar_a_planilla_y_sin_elegir_sigue_en_cicla(self):
        self.assertTrue(app._tambo_con_milky("ponderosa"))
        configuracion_tambo.guardar("ponderosa", {"caudalimetro": "planilla"})
        self.assertFalse(app._tambo_con_milky("ponderosa"))


class Composicion(unittest.TestCase):
    def test_sin_entregas_del_periodo_usa_solo_las_mas_recientes(self):
        import composicion_leche
        e = [{"fecha": f, "litros": 1000, "grasa": g, "proteinas": 3.3} for f, g in (("1/1/2024", 5), ("1/12/2026", 3.6))]
        u = composicion_leche.de_la_usina(e, datetime.date(2025, 1, 1), datetime.date(2025, 2, 1))
        self.assertEqual((u["grasa"], u["fuera_del_periodo"]), (3.6, True))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Pantalla(unittest.TestCase):
    def correr(self, pasos):
        comun = DOM + BASE + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {"))
        return json.loads(_node(comun + _js("entregas") + _js("despachos") + "\n(async () => {" + pasos + "})();"))

    def test_lo_cargado_se_escapa_y_dice_si_no_se_usa(self):
        f = {**dict.fromkeys(dp.CAMPOS), "id": 7, "fecha": "2026-12-10 06:30", "litros": 7000, "remito": MALO, "usina": MALO,
             "tanque": "", "camion": "", "anulado_en": None}
        d = {"parte": "tambo", "desde": "2026-12-01", "hasta": "2026-12-28", "ultima": None, "filas": [f],
             "usa": {"tambo": False, "usina": True}}
        vista = {"nuevas": [{**f, "renglon": 2}], "cambian": [], "iguales": [], "anuladas": [],
                 "errores": [{"renglon": 3, "motivo": MALO}]}
        r = self.correr(f"""pintarDespachos({json.dumps(d)}); despPintarVista({json.dumps(vista)});
            console.log(JSON.stringify([els['desp-tabla'].innerHTML, els['desp-vista-cuerpo'].innerHTML, els['desp-info'].textContent,
              els['desp-confirmar'].textContent]));""")
        for html in r[:2]:
            self.assertNotIn(MALO, html)
            self.assertIn("&lt;", html)
        self.assertIn("7.000", r[0])
        self.assertIn("no se usa hasta elegir la planilla", r[2])
        self.assertEqual(r[3], "Guardar 1 fila")


if __name__ == "__main__":
    unittest.main()
