# -*- coding: utf-8 -*-
"""Las 23 preguntas de rutina de un chequeo, contestadas en un Excel."""
import io
import unittest

from openpyxl import load_workbook

import chequeo_maquina as cm
import rutina_chequeo as rc
import rutina_planilla as rp
from test_chequeo_maquina import Rutas as _Rutas, xml

DATOS = {"resp": {"1.1": {"r": "si", "nota": ""}, "1.10": {"r": "no", "nota": "=cuelga de más"}, "3.7": {"r": "na", "nota": ""}},
         "extractores": "400 g, 5 s", "recomendaciones": "Uno\nDos", "proximo": "En 30 días"}


def cambiar(contenido, hacer):
    libro = load_workbook(io.BytesIO(contenido))
    hacer(libro["Preguntas"])
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def poner(que, valor, columna=3):
    def hacer(h):
        next(f for f in h.iter_rows() if f[1].value == que)[columna - 1].value = valor
    return hacer


class Planilla(unittest.TestCase):
    def test_lo_que_se_escribe_es_lo_que_se_lee(self):
        r = rp.leer(rp.armar(DATOS, "2026-10-15", "La Martina"))
        self.assertEqual(r, {"rutina": rc.limpiar(DATOS), "dia": "2026-10-15", "tambo": "La Martina"})

    def test_estan_todas_y_no_se_pisan(self):
        todas = {"resp": {k: {"r": "no", "nota": k} for k in rc.PREGUNTAS}}
        self.assertEqual(rp.leer(rp.armar(todas, None))["rutina"]["resp"], todas["resp"])

    def test_el_numero_convertido_por_excel_no_confunde(self):
        x = cambiar(rp.armar(DATOS, None), poner(rc.PREGUNTAS["1.10"][2], 1.1, 1))
        self.assertEqual(rp.leer(x)["rutina"]["resp"]["1.10"]["r"], "no")
        self.assertEqual(rp.leer(x)["rutina"]["resp"]["1.1"]["r"], "si")

    def test_lo_que_se_rechaza(self):
        for x in (b"nada", rp.armar({}, "2026-10-15"), cambiar(rp.armar(DATOS, None), poner(rc.PREGUNTAS["1.2"][2], "a veces")), b"x" * (rp.MAX_BYTES + 1)):
            with self.assertRaises(cm.ChequeoError):
                rp.leer(x)


class RutasPreguntas(_Rutas):
    def test_las_preguntas(self):
        id_ = self.post(xml(self.meds)).json["id"]
        u, dia = f"/api/chequeos/{id_}/preguntas", self.c.get(f"/api/chequeos/{id_}").json["dia"]
        subir = lambda x, **q: self.c.post(u, data={"archivo": (io.BytesIO(x), "p.xlsx")})  # noqa: E731
        vacia = self.c.get(u).data
        self.assertEqual(subir(vacia).status_code, 400)
        r = subir(cambiar(vacia, poner(rc.PREGUNTAS["1.6"][2], "No")))
        self.assertEqual((r.status_code, r.json["rutina"]["no"]), (200, ["1.6"]))
        for dia_, tambo in (("2020-01-01", "La Ponderosa"), (dia, "La Martina")):
            r = subir(rp.armar(DATOS, dia_, tambo))
            self.assertEqual(r.status_code, 400)
        self.assertEqual(self.c.get(f"/api/chequeos/{id_}").json["rutina"]["no"], ["1.6"])
        self.assertEqual(subir(rp.armar(DATOS, dia, "La Ponderosa")).status_code, 200)
        self.assertEqual(self.c.get("/api/chequeos/999/preguntas").status_code, 404)
        self.assertEqual(self.cliente("operario").get(u).status_code, 403)


# Las demás pruebas de las rutas ya corren en su módulo.
for _n in [n for n in dir(_Rutas) if n.startswith("test_")]:
    setattr(RutasPreguntas, _n, None)
del _Rutas

if __name__ == "__main__":
    unittest.main()
