"""El chequeo estático desde un Excel: la planilla, la lectura, lo que se rechaza y las rutas."""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

import openpyxl

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
import chequeo_maquina as cm
import estatico as es
import estatico_planilla as ep

DATOS = {"dia": "2026-03-10", "nota": "=hola", "nominal": 46, "unidades": 12, "corta_solo": True, "ppm": 60, "relacion": 60, "tolerancia": 5,
         "medidas": {"vtrab": 45.2, "rese": 655}, "lavado": {"tini": 69, "alk": 11.6}, "pulsadores": [{"n": 4, "f": 56, "b": 26}],
         "agua": [{"n": 4, "line": 44, "claw": 31}], "medidores": [{"n": 12, "real": 10, "read": 9.1}]}


def cambiar(hacer, datos=DATOS) -> bytes:
    libro = openpyxl.load_workbook(io.BytesIO(ep.armar(datos)))
    hacer(libro)
    b = io.BytesIO()
    libro.save(b)
    return b.getvalue()


def poner(nombre, valor):
    def hacer(libro):
        next(f for f in libro["Chequeo"].iter_rows() if f[0].value == nombre)[1].value = valor
    return hacer


class Planilla(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(cm, "RUTA_DB", os.path.join(tmp.name, "c.db"))
        p.start()
        self.addCleanup(p.stop)

    def test_lo_que_se_escribe_es_lo_que_se_lee(self):
        c = ep.leer(ep.armar(DATOS))
        self.assertEqual((c["dia"], c["nota"], es.validar(c)), ("2026-03-10", "=hola", es.validar(DATOS)))

    def test_los_nombres_no_se_pisan(self):
        nombres = [ep._llano(t) for _, _, campos in ep._secciones() for _, t, _ in campos]
        self.assertEqual(len(nombres), len(set(nombres)))

    def test_guarda_y_no_duplica(self):
        a = ep.guardar("x", ep.armar(DATOS), "ana")
        self.assertEqual((a["que"], ep.guardar("x", ep.armar(DATOS), "ana")), ("nuevo", {"id": a["id"], "que": "repetido"}))
        es.anular("x", a["id"])
        self.assertEqual(ep.guardar("x", ep.armar(DATOS), "ana")["que"], "nuevo")

    def test_numeros_y_fecha_escritos_como_texto(self):
        self.assertEqual(ep.leer(cambiar(poner("Vacío nominal", "46,5")))["nominal"], 46.5)
        self.assertEqual(ep.leer(cambiar(poner("Día del chequeo", "5/3/2026")))["dia"], "2026-03-05")
        self.assertIs(ep.leer(cambiar(poner("Los colectores cortan solos el aire al caerse", "No")))["corta_solo"], False)

    def test_lo_que_se_rechaza(self):
        otro = io.BytesIO()
        openpyxl.Workbook().save(otro)
        for contenido, dice in ((b"hola", "No se pudo leer"), (otro.getvalue(), "no es la planilla"), (ep.armar(), "Falta el día"), (cambiar(poner("Día del chequeo", "31/02/2026")), "Falta el día"),
                                (cambiar(poner("Vacío nominal", "mucho")), "no es un número"), (ep.armar({"dia": "2026-03-10"}), "al menos una medición"),
                                (cambiar(lambda l: l["Por unidad"].__setitem__("A5", None)), "sin el número")):
            with self.assertRaisesRegex(cm.ChequeoError, dice):
                ep.guardar("x", contenido, "ana")
        self.assertEqual(es.listar("x"), [])

    def test_las_rutas(self):
        import app
        import rutas.chequeo as rc
        with mock.patch.object(app, "_tambo_del_request", lambda: "ponderosa"), mock.patch.object(rc, "_bajadas", lambda t: [12]), mock.patch.object(rc.tambos, "nombre_de", lambda t: "La Ponderosa (local)"):
            for rol, codigo in (("superadmin", 200), ("operario", 403)):
                c = app.app.test_client()
                with c.session_transaction() as s:
                    s["usuario"], s["rol"] = "ana", rol
                r = c.get("/api/chequeos/estaticos/planilla")
                self.assertEqual(r.status_code, codigo)
                r = c.post("/api/chequeos/estaticos/archivo", data={"archivo": (io.BytesIO(ep.armar(DATOS)), "a.xlsx"), "tambo_escrito": "la ponderosa"})
                self.assertEqual(r.status_code, codigo)
                if codigo == 200:
                    self.assertEqual((r.json["que"], len(r.json["estaticos"])), ("nuevo", 1))
                    self.assertEqual(c.post("/api/chequeos/estaticos/archivo").status_code, 400)
                    self.assertEqual(c.post("/api/chequeos/estaticos/archivo", data={"archivo": (io.BytesIO(b"x"), "a.xlsx"), "tambo_escrito": "la ponderosa"}).status_code, 400)
                    u, j = "/api/chequeos/estaticos", {"tambo_escrito": "La Ponderosa"}
                    self.assertEqual(c.post(u + "/archivo", data={"archivo": (io.BytesIO(ep.armar(DATOS)), "a.xlsx")}).status_code, 400)
                    for n, x, cod in ((16, j, 400), (None, j, 409), (12, {}, 400), (12, j, 200)):
                        self.assertEqual(c.post(u, json={**DATOS, "dia": "2026-03-11", "unidades": n, **x}).status_code, cod, n)
                    self.assertEqual(c.post(u, json={**DATOS, "id": r.json["id"], "unidades": 16}).status_code, 200)          # corregir no pide nada
                    self.assertEqual(c.post(u, json={"id": r.json["id"], "eliminar": True}).status_code, 400)
                    self.assertEqual(len(c.post(u, json={"id": r.json["id"], "eliminar": True, **j}).json["estaticos"]), 1)
                    self.assertEqual(c.post(u, json={"id": r.json["id"], "eliminar": True, **j}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
