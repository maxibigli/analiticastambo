"""Peso, etapa 4: decidir con el peso (vacas y lotes que bajan o suben). Sin DelPro: el lote se inyecta.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_decision -v
"""
import datetime
import os
import tempfile
import unittest

import ia_decision
import ia_peso

TAMBO = "ponderosa"
AHORA = datetime.datetime(2026, 12, 15, 12, 0, 0)
HOY = AHORA.date()


def fecha(dias):
    return (HOY - datetime.timedelta(days=dias)).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.ev = os.path.join(carpeta.name, "ev.db")
        self.pe = os.path.join(carpeta.name, "pe.db")

    def pesar(self, vaca, antes, ahora_kg, dias_antes=40, dias_ahora=2):
        ia_peso.cargar_pesajes(TAMBO, [{"vaca": vaca, "kg": antes, "fecha": fecha(dias_antes)}, {"vaca": vaca, "kg": ahora_kg, "fecha": fecha(dias_ahora)}],
                               HOY, self.pe)

    def resumen(self, lotes=None, **kw):
        return ia_decision.resumen(TAMBO, ahora=AHORA, ruta_eventos=self.ev, ruta_pesajes=self.pe, lotes=lotes or (lambda t, v: {x: "Rodeo 1" for x in v}), **kw)


class LaDecision(Base):
    def test_una_vaca_que_baja_y_una_que_no(self):
        self.pesar(1, 600, 570)         # -5 %
        self.pesar(2, 600, 596)         # -0,7 %
        d = self.resumen()
        self.assertEqual([(v["vaca"], v["cambio_pct"]) for v in d["bajando"]], [(1, -5.0)])
        self.assertEqual(d["vacas_comparadas"], 2)

    def test_una_sola_pesada_o_pesadas_muy_juntas_no_cuentan(self):
        ia_peso.cargar_pesajes(TAMBO, [{"vaca": 1, "kg": 600, "fecha": fecha(2)}], HOY, self.pe)
        self.pesar(2, 600, 500, dias_antes=10, dias_ahora=2)         # 8 días: ruido
        self.assertEqual(self.resumen()["vacas_comparadas"], 0)

    def test_el_lote_baja_con_cinco_vacas_y_no_opina_con_menos(self):
        for v in range(1, 6):
            self.pesar(v, 600, 575)
        for v in range(10, 13):
            self.pesar(v, 600, 560)
        lotes = {v: ("Rodeo 3" if v < 10 else "Rodeo 5") for v in list(range(1, 6)) + list(range(10, 13))}
        d = self.resumen(lotes=lambda t, v: lotes)
        por = {l["lote"]: l for l in d["lotes"]}
        self.assertEqual((por["Rodeo 3"]["estado"], por["Rodeo 3"]["bajan"]), ("baja", 5))
        self.assertIn("nutricionista", por["Rodeo 3"]["sugerencia"])
        self.assertEqual(por["Rodeo 5"]["estado"], "pocas")

    def test_lote_que_sube_y_lote_estable(self):
        for v in range(1, 6):
            self.pesar(v, 600, 625)
        for v in range(10, 15):
            self.pesar(v, 600, 601)
        lotes = {v: ("A" if v < 10 else "B") for v in list(range(1, 6)) + list(range(10, 15))}
        por = {l["lote"]: l["estado"] for l in self.resumen(lotes=lambda t, v: lotes)["lotes"]}
        self.assertEqual(por, {"A": "sube", "B": "estable"})

    def test_el_umbral_se_puede_cambiar(self):
        self.pesar(1, 600, 590)         # -1,7 %
        self.assertEqual(self.resumen()["bajando_total"], 0)
        self.assertEqual(self.resumen(perdida_vaca_pct=1.5)["bajando_total"], 1)

    def test_usa_los_pesos_de_la_balanza_y_lo_manual_manda(self):
        import ia_eventos
        eventos = [{"id": f"b{i}", "analitica": "peso", "momento": f"{fecha(d)}T08:00:00", "animal": 7, "valor": kg, "datos": {}} for i, (d, kg) in enumerate(((40, 600), (2, 560)))]
        r = ia_eventos.recibir(TAMBO, {"version": 1, "eventos": eventos}, {"peso"}, ahora=AHORA, ruta=self.ev)
        self.assertEqual(r["rechazados"], [])
        d = self.resumen()
        self.assertEqual((d["de_balanza"], d["bajando"][0]["vaca"]), (2, 7))
        ia_peso.cargar_pesajes(TAMBO, [{"vaca": 7, "kg": 598, "fecha": fecha(2)}], HOY, self.pe)
        self.assertEqual(self.resumen()["bajando_total"], 0)           # el cargado a mano (598) manda sobre la balanza (560)

    def test_si_delpro_no_contesta_sale_igual_sin_lote(self):
        self.pesar(1, 600, 560)
        def mal(t, v):
            raise ia_peso.DelProError("DelPro no contesta.")
        d = self.resumen(lotes=mal)
        self.assertEqual((d["problema"], d["bajando"][0]["lote"]), ("DelPro no contesta.", ia_decision.SIN_LOTE))

    def test_sin_pesajes(self):
        d = self.resumen()
        self.assertEqual((d["vacas_comparadas"], d["bajando"], d["lotes"]), (0, [], []))


if __name__ == "__main__":
    unittest.main()
