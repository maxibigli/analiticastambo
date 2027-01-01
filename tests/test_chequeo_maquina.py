"""«Chequeo de máquina»: las cuentas de la curva, el guardado, el histórico, el cruce con DelPro y las rutas. Con datos inventados."""
import datetime as dt
import io
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
import chequeo_maquina as cm
import vpr

T0 = dt.datetime(2026, 1, 14, 12, 0)


def curva(antes=20, alto=10, medio=180, final=20, vacio=36.0, fin=41.0, despues=5):
    """Segundos de cada parte: sin colocar, vacío alto sin leche, flujo, final con poco flujo."""
    return [0.0] * antes + [45.0] * alto + [vacio] * medio + [fin] * final + [0.0] * despues


def hexa(rp, seg, marcas=()):
    canal = lambda f: b"".join(struct.pack(">ff", i * 100.0, f(i)) for i in range(len(seg) * 10))  # noqa: E731
    cola = b"".join(struct.pack(">I", len(k)) + k + b"\0" * 5 + struct.pack(">ff", s * 1000.0, 0) for k, s in marcas)
    return (b"\0" * 18 + struct.pack(">III", len(seg) * 10, len(seg) * 10, len(marcas)) + b"\0" * 4 + canal(lambda i: seg[i // 10])
            + canal(lambda i: 47.0) + cola + rp.encode() + b"\0").hex()


def xml(meds, tambo="la ponderosa", sesion="s1.xml", dia="20260114") -> bytes:
    pasos = "".join(f'<teststep><testtype>longvacuum</testtype><measrec savedatetime="{T0 + dt.timedelta(minutes=10 * i):%Y-%m-%dT%H:%M:%S}Z">'
                    f"<measdata>{h}</measdata></measrec></teststep>" for i, h in enumerate(meds))
    return (f'<cfgsession name="{sesion}" startdate="{dia}"><farmrec><farmprop name="farm"><value>{tambo}</value></farmprop><farmprop name="working_vacuum">'
            f"<value>46</value></farmprop></farmrec><cfgrec><teststep>{pasos}</teststep></cfgrec></cfgsession>").encode()


class Cuentas(unittest.TestCase):
    def medir(self, seg, marcas=()):
        return vpr.analizar(vpr.leer_medicion(hexa("101", seg, marcas)))

    def test_un_ordeno_normal(self):
        a = self.medir(curva(), ((b"new-start|white", 5),))
        self.assertEqual((a["vacio"], a["final"], a["estimulo"], a["duracion"], a["colocaciones"], a["caidas"], a["duda"]),
                         (36.0, 41.0, 15, 210, 1, 0, None))
        self.assertEqual(vpr.peor([vpr.estado(k, a.get(k)) for k in ("vacio", "final", "bimodal", "sobreordeno")]), "ok")

    def test_bimodal_y_sobreordeno(self):
        a = self.medir(curva(alto=70, final=50))
        self.assertAlmostEqual(a["bimodal"], 70, delta=3)
        self.assertAlmostEqual(a["sobreordeno"], 50, delta=4)
        self.assertEqual((vpr.estado("bimodal", a["bimodal"]), vpr.estado("sobreordeno", a["sobreordeno"])), ("mal", "at"))

    def test_las_que_no_sirven(self):
        self.assertIn("no llegó", self.medir([0.0] * 60)["duda"])
        aguja = self.medir(curva(vacio=16.0))
        self.assertIn("demasiado bajo", aguja["duda"])
        self.assertFalse(vpr.sirve(aguja))
        cortada = self.medir(curva(antes=0))
        self.assertIsNone(cortada["bimodal"])
        self.assertTrue(vpr.sirve(cortada))

    def test_recolocada_y_con_una_caida(self):
        seg = curva()
        seg[100:108] = [0.0] * 8
        self.assertEqual(self.medir(seg)["colocaciones"], 2)
        seg = curva()
        seg[100:104] = [20.0] * 4
        self.assertEqual(self.medir(seg)["caidas"], 1)

    def test_archivos_malos(self):
        for malo, dice in ((b"%PDF-1.7", "PDF"), (b"<otra/>", "no es una ses"), (b"<cfgsession>", "entero"), (b"<!DOCTYPE a [<!ENTITY b 'c'>]><cfgsession/>", "no es una ses"),
                           (b"<cfgsession/>", "ninguna medici"), (b"", "entero"), (xml(["zz"]), "ninguna medici")):
            with self.subTest(malo[:20]), self.assertRaisesRegex(vpr.VprError, dice):
                vpr.leer(malo)


class Vumetros(unittest.TestCase):
    def test_las_bandas_de_la_pantalla_son_las_del_calculo(self):
        import json
        import re
        with open(os.path.join(RAIZ, "templates", "_chequeo.html"), encoding="utf-8") as f:
            texto = re.search(r"const ESCALAS = (\{.*?\});", f.read())[1]
        escalas = json.loads(re.sub(r"(\w+):", r'"\1":', texto))
        for k, x in escalas.items():
            if len(x) == 2:
                self.assertIsNone(vpr.estado(k, 1))
                continue
            _, _, at0, ok0, ok1, at1 = x
            self.assertEqual([vpr.estado(k, v) for v in (ok1 - .1, ok1 + .1, at1 - .1, at1 + .1)], ["ok", "at", "at", "mal"], k)
            if ok0 is not None:
                self.assertEqual([vpr.estado(k, v) for v in (ok0, ok0 - .1, at0, at0 - .1)], ["ok", "at", "at", "mal"], k)


class ConBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(cm, "RUTA_DB", os.path.join(tmp.name, "c.db"))
        p.start()
        self.addCleanup(p.stop)
        self.meds = [hexa(str(101 + i), curva(alto=10 + 20 * i)) for i in range(4)]

    def subir(self, datos=None, tambo="ponderosa", **kw):
        return cm.guardar(tambo, "La Ponderosa", "C:\\x\\s.xml", datos or xml(self.meds), "ana", **kw)


class Guardado(ConBase):
    def test_queda_con_el_archivo_y_no_se_duplica(self):
        datos = xml(self.meds)
        a = self.subir(datos)
        self.assertEqual((a["que"], self.subir(datos)), ("nuevo", {"id": a["id"], "que": "repetido"}))
        self.assertEqual(len(cm.listar("ponderosa")), 1)
        self.assertEqual(cm.original("ponderosa", a["id"]), ("s.xml", datos))
        d = cm.ver("ponderosa", a["id"])
        self.assertEqual((d["dia"], d["resumen"]["vacas"], [m["rp"] for m in d["mediciones"]]), ("2026-01-14", 4, ["101", "102", "103", "104"]))

    def test_otro_tambo_se_pregunta(self):
        with self.assertRaises(cm.OtroTambo):
            self.subir(xml(self.meds, tambo="san juan"))
        self.assertEqual(self.subir(xml(self.meds, tambo="san juan"), igual=True)["que"], "nuevo")
        self.assertEqual(self.subir(xml(self.meds, tambo="", sesion="s2"))["que"], "nuevo")

    def test_el_trabajo_hecho_se_guarda_y_obliga_a_comparar_de_nuevo(self):
        id_ = self.subir()["id"]
        cm.trabajar("ponderosa", id_, "2026-01-20", [9, 3, 9], " pezoneras ")
        self.assertEqual(cm.ver("ponderosa", id_)["trabajo"], {"fecha": "2026-01-20", "unidades": [3, 9], "que": "pezoneras"})
        for fecha, us in (("2026-01-13", [1]), ("2026-03-01", [1]), ("ayer", [1]), ("2026-01-20", []), ("2026-01-20", ["1"]), ("2026-01-20", [0])):
            with self.subTest(fecha=fecha, us=us), self.assertRaises(cm.ChequeoError):
                cm.trabajar("ponderosa", id_, fecha, us, "")
        cm.trabajar("ponderosa", id_, None, None, None)
        self.assertIsNone(cm.ver("ponderosa", id_)["trabajo"])

    def test_los_dias_para_marcar_en_otros_graficos(self):
        a, b = self.subir()["id"], self.subir(xml(self.meds, sesion="s2"))["id"]
        cm.trabajar("ponderosa", a, "2026-01-20", [3], "")
        esperado = [{"dia": "2026-01-14", "que": "Chequeo"}, {"dia": "2026-01-20", "que": "Trabajo"}]
        self.assertEqual(cm.dias("ponderosa"), esperado)          # dos chequeos del mismo día, una marca
        self.assertEqual(cm.dias("san_jose"), [])
        cm.anular("ponderosa", a, "ana")
        self.assertEqual(cm.dias("ponderosa"), esperado[:1])
        cm.anular("ponderosa", b, "ana")
        self.assertEqual(cm.dias("ponderosa"), [])

    def test_una_base_de_la_version_anterior_sigue_andando(self):
        id_ = self.subir()["id"]
        import contextlib
        import sqlite3
        with contextlib.closing(sqlite3.connect(cm.RUTA_DB)) as con, con:
            for c in ("trabajo", "analisis"):
                con.execute(f"ALTER TABLE chequeo DROP COLUMN {c}")
        d = cm.ver("ponderosa", id_)
        self.assertEqual((d["trabajo"], d["analisis"]), (None, None))

    def test_cada_tambo_ve_los_suyos(self):
        a = self.subir()
        self.assertEqual(cm.listar("san_jose"), [])
        for hacer in (lambda: cm.ver("san_jose", a["id"]), lambda: cm.original("san_jose", a["id"]), lambda: cm.anular("san_jose", a["id"], "x"),
                      lambda: cm.corregir("san_jose", a["id"], 1, "5"), lambda: cm.anotar("san_jose", a["id"], "x")):
            with self.assertRaises(LookupError):
                hacer()

    def test_la_misma_sesion_con_mas_mediciones_completa_y_conserva_lo_corregido(self):
        a = self.subir(xml(self.meds[:2]))
        cm.corregir("ponderosa", a["id"], 1, rp="900")
        cm.anotar("ponderosa", a["id"], "pezoneras nuevas")
        self.assertEqual(self.subir(), {"id": a["id"], "que": "completado"})
        d = cm.ver("ponderosa", a["id"])
        self.assertEqual(([m["rp"] for m in d["mediciones"]], d["nota"]), (["900", "102", "103", "104"], "pezoneras nuevas"))
        with self.assertRaisesRegex(cm.ChequeoError, "faltan"):
            self.subir(xml(self.meds[:3]))

    def test_corregir(self):
        a = self.subir()["id"]
        cm.corregir("ponderosa", a, 4, usa=False)
        self.assertEqual(cm.ver("ponderosa", a)["resumen"]["vacas"], 3)
        cm.corregir("ponderosa", a, 2, rp="")
        m = cm.ver("ponderosa", a)["mediciones"][1]
        self.assertEqual((m["rp"], m["rp_archivo"]), ("", "102"))
        for n, kw in ((9, {"rp": "5"}), (True, {"rp": "5"}), (1, {"rp": "<b>"}), (1, {"usa": "no"})):
            with self.subTest(n=n, **kw), self.assertRaises(cm.ChequeoError):
                cm.corregir("ponderosa", a, n, **kw)

    def test_anular_restaurar_y_comparar_con_el_anterior(self):
        a = self.subir()["id"]
        b = self.subir(xml(self.meds, sesion="s2", dia="20260310"))["id"]
        self.assertEqual([c["id"] for c in cm.listar("ponderosa")], [b, a])
        self.assertEqual(cm.ver("ponderosa", b)["anterior"]["id"], a)
        cm.anular("ponderosa", a, "ana")
        self.assertIsNone(cm.ver("ponderosa", b)["anterior"])
        self.subir()                                  # volver a subirlo lo restaura
        self.assertEqual(cm.ver("ponderosa", b)["anterior"]["id"], a)

    def test_la_evolucion(self):
        b = self.subir(xml(self.meds, sesion="s2", dia="20260310"))["id"]
        a = self.subir()["id"]
        cm.corregir("ponderosa", a, 4, usa=False)
        cm.trabajar("ponderosa", a, "2026-01-20", [3], "")
        e = cm.evolucion("ponderosa")
        self.assertEqual([c["id"] for c in e], [a, b])                 # por día, no por orden de carga
        self.assertEqual((e[0]["trabajo"]["fecha"], e[1]["trabajo"]), ("2026-01-20", None))
        for c, n in zip(e, (3, 4)):
            resumen = cm.ver("ponderosa", c["id"])["resumen"]
            self.assertEqual(c["estados"], resumen["estados"])
            for k, m in c["medidas"].items():
                self.assertEqual((m["n"], len(m["vacas"])), (n, n), k)
                self.assertAlmostEqual(m["media"], resumen["promedios"][k] / (60 if k == "duracion" else 1), delta=.02, msg=k)
        x = e[1]["medidas"]
        self.assertEqual((x["bimodal"]["fuera"], x["duracion"]["fuera"]), (3, None))       # 10, 30, 50 y 70 s contra 30
        self.assertEqual([v["rp"] for v in x["vacio"]["vacas"]], ["101", "102", "103", "104"])
        self.assertNotIn("kg", x)                                      # sin cruce no hay datos de DelPro
        cm.anular("ponderosa", a, "ana")
        self.assertEqual([c["id"] for c in cm.evolucion("ponderosa")], [b])
        self.assertEqual(cm.evolucion("san_jose"), [])

    def test_si_cambian_las_cuentas_se_rehacen_desde_el_archivo(self):
        a = self.subir()["id"]
        cm.corregir("ponderosa", a, 4, usa=False)
        with mock.patch.object(vpr, "VERSION", 99), mock.patch.object(vpr, "analizar", wraps=vpr.analizar) as cuenta:
            self.assertEqual(cm.listar("ponderosa")[0]["resumen"]["vacas"], 3)
            cm.ver("ponderosa", a)
            self.assertEqual(cuenta.call_count, 4)     # una sola vez


class Cruce(ConBase):
    def setUp(self):
        super().setUp()
        self.meds += [hexa(str(105 + i), curva(medio=200 + i)) for i in range(2)]
        self.id = self.subir()["id"]
        ms = cm.cruce_vpr.para_cruzar(cm.ver("ponderosa", self.id)["mediciones"])
        self.os = [{"rp": int(m["rp"]), "inicio": m["pone"] - dt.timedelta(hours=3, seconds=i * 7), "fin": m["saca"] - dt.timedelta(hours=3, seconds=i * 7),
                    "puesto": 31 + i, **{k: 1 for k in cm.DEL_ORDENO}} for i, m in enumerate(ms)]
        self.ultimo = T0 + dt.timedelta(days=3)

    def cruzar(self, al_leer=lambda: None):
        def traer(tambo, ms):
            al_leer()
            return self.os, self.ultimo
        with mock.patch.object(cm.cruce_vpr, "traer", traer):
            cm.cruzar("ponderosa", self.id, lambda p: p - 30)
        return cm.ver("ponderosa", self.id)

    def test_guarda_la_unidad_de_cada_vaca(self):
        d = self.cruzar()
        self.assertEqual((d["cruce"]["que"], d["cruce"]["halladas"]), ("bien", 6))
        self.assertEqual(cm.evolucion("ponderosa")[0]["medidas"]["kg"]["n"], 6)
        self.assertEqual([(m["delpro"]["unidad"], m["delpro"]["puesto"]) for m in d["mediciones"]], [(i + 1, i + 31) for i in range(6)])

    def test_cambiar_un_rp_lo_tira(self):
        self.cruzar()
        cm.corregir("ponderosa", self.id, 1, usa=False)
        self.assertIsNotNone(cm.ver("ponderosa", self.id)["cruce"])
        cm.corregir("ponderosa", self.id, 1, rp="777")
        self.assertIsNone(cm.ver("ponderosa", self.id)["cruce"])

    def test_un_cambio_durante_la_busqueda_no_queda_con_datos_viejos(self):
        self.assertIsNone(self.cruzar(lambda: cm.corregir("ponderosa", self.id, 1, rp="777"))["cruce"])

    def test_la_base_no_llega(self):
        self.ultimo, self.os = T0 - dt.timedelta(days=5), []
        self.assertEqual(self.cruzar()["cruce"]["que"], "base")

    def test_sin_ordenos_y_dudoso(self):
        todos, self.os = self.os, []
        self.assertEqual(self.cruzar()["cruce"]["que"], "sin_ordenos")
        self.os = todos[:2]
        d = self.cruzar()
        self.assertEqual(d["cruce"]["que"], "dudoso")
        self.assertNotIn("puesto", d["mediciones"][0]["delpro"])


class Rutas(ConBase):
    def setUp(self):
        super().setUp()
        import app
        import rutas.chequeo as r
        self.app, self.r, self.bajadas = app, r, r._bajadas
        for o, n, v in ((app, "_tambo_del_request", lambda: "ponderosa"), (r.tambos, "nombre_de", lambda t: "La Ponderosa"), (r, "_se_cruza", lambda t: self.cruza), (r, "_bajadas", lambda t: [30, 60])):
            p = mock.patch.object(o, n, v)
            p.start()
            self.addCleanup(p.stop)
        self.cruza = False
        self.c = self.cliente("superadmin")

    def cliente(self, rol):
        c = self.app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = "ana", rol
        return c

    def post(self, datos, q="", **campos):
        return self.c.post("/api/chequeos" + q, data={"archivo": (io.BytesIO(datos), "s.xml"), "tambo_escrito": "la ponderosa", "unidades": "30", **campos})

    def test_subir_ver_y_bajar(self):
        r = self.post(xml(self.meds))
        self.assertEqual(r.status_code, 200, r.json)
        u = f"/api/chequeos/{r.json['id']}"
        self.assertEqual(self.c.get("/api/chequeos").json["chequeos"][0]["id"], r.json["id"])
        self.assertEqual(self.c.get(u).json["resumen"]["vacas"], 4)
        self.assertEqual(self.c.get(u + "/archivo").data, xml(self.meds))
        self.assertEqual(self.c.get("/api/chequeos/dias").json["marcas"], [{"dia": "2026-01-14", "que": "Chequeo"}])
        e = self.c.get("/api/chequeos/evolucion").json
        self.assertEqual((e["chequeos"][0]["vacas"], e["estaticos"]), (4, []))
        self.assertEqual(self.c.post(u, json={"nota": "hola"}).json["nota"], "hola")
        self.assertEqual(self.c.post(u, json={"trabajo": {"fecha": "2026-01-15", "unidades": [4], "que": ""}}).json["trabajo"]["unidades"], [4])
        self.assertEqual(self.c.post(u, json={"trabajo": {"fecha": "2026-01-15", "unidades": "4"}}).status_code, 400)
        self.assertIsNone(self.c.post(u, json={"trabajo": None}).json["trabajo"])
        self.assertIsNotNone(self.c.post(u, json={"anular": True}).json["anulado_en"])

    def test_los_errores_se_dicen(self):
        self.assertEqual(self.post(b"hola").status_code, 400)
        self.assertEqual(self.c.post("/api/chequeos").status_code, 400)
        r = self.post(xml(self.meds, tambo="san juan"))
        self.assertEqual((r.status_code, r.json["otro_tambo"]), (409, True))
        self.assertEqual(self.post(xml(self.meds, tambo="san juan"), "?igual=1").status_code, 200)
        for metodo, u in (("get", "/api/chequeos/99"), ("get", "/api/chequeos/99/archivo")):
            self.assertEqual(getattr(self.c, metodo)(u).status_code, 404)
        self.assertEqual(self.c.post("/api/chequeos/99", json={"nota": ""}).status_code, 404)
        for cuerpo in ({}, [], {"anular": "si"}, {"medicion": 99, "rp": "1"}):
            self.assertEqual(self.c.post("/api/chequeos/1", json=cuerpo).status_code, 400, cuerpo)
        self.assertEqual(self.c.post("/api/chequeos/1/cruzar").status_code, 400)        # rotativa

    def test_cargar_pide_el_tambo_y_las_bajadas(self):
        con = lambda n: xml(self.meds).replace(b'<farmprop name="working_vacuum">', b'<farmprop name="milking_units"><value>%s</value></farmprop><farmprop name="working_vacuum">' % n)  # noqa: E731
        self.assertEqual(self.post(xml(self.meds), tambo_escrito="La Martina").status_code, 400)
        r = self.post(xml(self.meds), unidades="")
        self.assertEqual((r.status_code, r.json["pide_unidades"]), (409, True))
        for datos, n in ((xml(self.meds), "12"), (con(b"16"), "30")):          # lo que dice el archivo manda sobre lo escrito
            r = self.post(datos, unidades=n)
            self.assertEqual(r.status_code, 400)
            self.assertIn("30 o 60", r.json["error"])
        self.assertEqual(self.c.get("/api/chequeos").json["chequeos"], [])
        self.assertEqual(self.post(con(b"60"), unidades="").json["que"], "nuevo")

    def test_eliminar(self):
        u = f"/api/chequeos/{self.post(xml(self.meds)).json['id']}"
        self.assertEqual(self.c.post(u, json={"eliminar": True}).status_code, 400)
        self.assertEqual(self.c.post(u, json={"eliminar": True, "tambo_escrito": "San José"}).status_code, 400)
        self.assertEqual(self.c.get(u).status_code, 200)
        self.assertEqual(self.c.post(u, json={"eliminar": True, "tambo_escrito": " LA PONDEROSA"}).status_code, 200)
        self.assertEqual((self.c.get(u).status_code, self.c.post(u, json={"eliminar": True, "tambo_escrito": "la ponderosa"}).status_code), (404, 404))
        with cm._con() as con:
            self.assertEqual([tuple(x) for x in con.execute("SELECT tambo, que, dia, archivo, eliminado_por FROM eliminado")], [("ponderosa", "chequeo", "2026-01-14", "s.xml", "ana")])
        self.assertEqual(self.post(xml(self.meds)).json["que"], "nuevo")          # se puede volver a cargar

    def test_las_bajadas_de_cada_sala(self):
        r = self.r
        for sala, puestos, forma, comparten, da in (("convencional", 60, (2, 30), True, [30, 60]), ("convencional", 60, (2, 30), False, [60]), ("rotativa", 80, (1, 0), True, [80])):
            with mock.patch.object(r.salas, "de", lambda t: mock.Mock(cantidad_puestos=lambda t: puestos)), mock.patch.object(r.tambos, "tipo_sala", lambda t: sala), \
                    mock.patch.object(r.sala_convencional, "puestos_cargados", lambda t: True), mock.patch.object(self.app, "_forma_unidades", lambda t, s: forma), mock.patch.object(r.unidades_config, "leer", lambda t, s: ({"compartidas": comparten}, None)):
                self.assertEqual(self.bajadas("ponderosa"), da)
        for sala in ("convencional", "rotativa"):          # sin su sala cargada, lo que figura es de otro tambo
            with mock.patch.object(r.tambos, "tipo_sala", lambda t: sala), mock.patch.object(r.sala_convencional, "puestos_cargados", lambda t: False):
                self.assertEqual(self.bajadas("otro"), [])
        self.assertEqual([r._entero(x) for x in ("30", " 30 unidades", "2x30", "", None, "muchas")], [30, 30, None, None, None, None])

    def test_al_subir_busca_los_ordenos(self):
        self.cruza = True
        with mock.patch.object(self.app, "_de_fondo") as fondo:
            self.post(xml(self.meds))
            self.post(xml(self.meds))
        self.assertEqual(fondo.call_count, 1)

    def test_solo_administradores(self):
        for rol in ("operario", "checklist"):
            c = self.cliente(rol)
            for u in ("", "/evolucion"):
                self.assertIn(c.get("/api/chequeos" + u).status_code, (401, 403), rol)


if __name__ == "__main__":
    unittest.main()
