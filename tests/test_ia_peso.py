"""Peso por cámara, etapa 2: tendencia del tamaño y calibración con pesajes.

Sin base de DelPro: el lote de cada vaca se inyecta (`lotes=`). Las bases de eventos y de pesajes van a una carpeta temporal.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_peso -v
"""
import datetime
import os
import random
import tempfile
import unittest

import ia_eventos
import ia_peso

TAMBO = "ponderosa"
AHORA = datetime.datetime(2026, 12, 15, 12, 0, 0)
HOY = AHORA.date()
D = datetime.date


def hace(**kw) -> str:
    return (AHORA - datetime.timedelta(**kw)).isoformat(timespec="seconds")


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.ev = os.path.join(carpeta.name, "ia_eventos.db")
        self.pe = os.path.join(carpeta.name, "ia_pesajes.db")
        self.n = 0

    def foto(self, area, animal=None, dias=0, horas=1):
        self.n += 1
        datos = {"captura": True} if area is None else {"captura": True, "silueta_area": area}
        return {"id": f"f{self.n}", "analitica": "score_corporal", "momento": hace(days=dias, hours=horas), "animal": animal,
                "clip": f"x/{self.n}.jpg", "datos": datos}

    def cargar(self, *eventos):
        r = ia_eventos.recibir(TAMBO, {"version": 1, "eventos": list(eventos)}, {"score_corporal"}, ahora=AHORA, ruta=self.ev)
        self.assertEqual(r["rechazados"], [])

    def resumen(self, lotes=None, **kw):
        return ia_peso.resumen(TAMBO, ahora=AHORA, ruta_eventos=self.ev, ruta_pesajes=self.pe, lotes=lotes or (lambda t, v: {}), **kw)


class LosPesajes(Base):
    def test_un_pesaje_valido(self):
        self.assertEqual(ia_peso.pesaje_valido("1234", "612,5", "2026-12-10", HOY), (1234, 612.5, "2026-12-10"))
        self.assertEqual(ia_peso.pesaje_valido(1234, 600, "", HOY), (1234, 600.0, "2026-12-15"))       # sin fecha: hoy

    def test_lo_que_no_sirve_se_rechaza_con_su_motivo(self):
        malos = {"vaca texto": ("abc", 600, "2026-12-10"), "vaca 0": (0, 600, "2026-12-10"), "vaca decimal": (1.5, 600, "2026-12-10"),
                 "vaca True": (True, 600, "2026-12-10"), "kilos texto": (10, "mucho", "2026-12-10"), "kilos 5": (10, 5, "2026-12-10"),
                 "kilos 5000": (10, 5000, "2026-12-10"), "kilos NaN": (10, "nan", "2026-12-10"), "kilos True": (10, True, "2026-12-10"),
                 "fecha mala": (10, 600, "ayer"), "fecha futura": (10, 600, "2026-12-16"), "fecha de hace 3 años": (10, 600, "2023-01-01")}
        for nombre, (a, k, f) in malos.items():
            with self.subTest(nombre), self.assertRaises(ia_peso.PesajeInvalido):
                ia_peso.pesaje_valido(a, k, f, HOY)

    def test_el_texto_pegado(self):
        filas = ia_peso.parsear_texto("1234 612,5 2026-12-10\n\n  77;540\n88\t600\t2026-12-11\n")
        self.assertEqual(filas, [{"vaca": "1234", "kg": "612,5", "fecha": "2026-12-10"}, {"vaca": "77", "kg": "540", "fecha": ""},
                                 {"vaca": "88", "kg": "600", "fecha": "2026-12-11"}])

    def test_cargar_guarda_lo_bueno_y_cuenta_lo_malo_y_el_mismo_dia_corrige(self):
        r = ia_peso.cargar_pesajes(TAMBO, [{"vaca": 10, "kg": 600, "fecha": "2026-12-10"}, {"vaca": "x", "kg": 600}, {"vaca": 11, "kg": 1}],
                                   HOY, self.pe)
        self.assertEqual(r["guardados"], 1)
        self.assertEqual([x["fila"] for x in r["rechazados"]], [2, 3])
        ia_peso.cargar_pesajes(TAMBO, [{"vaca": 10, "kg": 610, "fecha": "2026-12-10"}], HOY, self.pe)
        self.assertEqual(ia_peso.pesajes_de(TAMBO, ruta=self.pe), [(10, D(2026, 12, 10), 610.0)])

    def test_cada_tambo_ve_los_suyos(self):
        ia_peso.cargar_pesajes("otro", [{"vaca": 10, "kg": 600, "fecha": "2026-12-10"}], HOY, self.pe)
        self.assertEqual(ia_peso.pesajes_de(TAMBO, ruta=self.pe), [])

    def test_sin_filas_o_demasiadas_se_rechaza_entero(self):
        for filas in ([], None, "x", [{"vaca": 1, "kg": 600}] * (ia_peso.PESAJES_MAX + 1)):
            with self.subTest(n=len(filas) if filas else filas), self.assertRaises(ia_peso.PesajeInvalido):
                ia_peso.cargar_pesajes(TAMBO, filas, HOY, self.pe)

    def test_una_fila_que_no_es_un_objeto_se_rechaza_sola(self):
        r = ia_peso.cargar_pesajes(TAMBO, [7, {"vaca": 10, "kg": 600}], HOY, self.pe)
        self.assertEqual((r["guardados"], len(r["rechazados"])), (1, 1))


class LaRecta(unittest.TestCase):
    def pares(self, n, a=100.0, b=4000.0, ruido=0.0, semilla=1):
        r = random.Random(semilla)
        xs = [0.05 + 0.1 * r.random() for _ in range(n)]
        return [(x, a + b * x + r.gauss(0, ruido)) for x in xs]

    def test_ajusta_una_recta_exacta(self):
        a = ia_peso.ajustar(self.pares(40))
        self.assertTrue(a["valida"], a)
        self.assertAlmostEqual(a["a"], 100.0, delta=0.01)
        self.assertAlmostEqual(a["b"], 4000.0, delta=0.5)
        self.assertEqual((a["r2"], a["error_pct"]), (1.0, 0.0))

    def test_con_ruido_razonable_sigue_valida_y_dice_el_error(self):
        a = ia_peso.ajustar(self.pares(80, ruido=25))
        self.assertTrue(a["valida"], a)
        self.assertTrue(0 < a["error_pct"] < 10, a)

    def test_con_pocos_pesajes_no_es_valida(self):
        a = ia_peso.ajustar(self.pares(ia_peso.MIN_PESAJES - 1))
        self.assertFalse(a["valida"])
        self.assertIn("hacen falta", a["motivo"])

    def test_si_la_silueta_no_explica_los_kilos_no_es_valida(self):
        a = ia_peso.ajustar(self.pares(60, ruido=900))
        self.assertFalse(a["valida"], a)
        self.assertIn("explica solo", a["motivo"])

    def test_pendiente_negativa_no_es_valida(self):
        a = ia_peso.ajustar(self.pares(50, b=-4000.0, a=900.0))
        self.assertFalse(a["valida"])
        self.assertIn("no coincide", a["motivo"])

    def test_siluetas_todas_iguales_no_se_puede(self):
        a = ia_peso.ajustar([(0.1, 500 + i) for i in range(40)])
        self.assertFalse(a["valida"])


class LaTendencia(Base):
    def test_el_indice_parte_de_100_en_el_primer_dia_con_datos(self):
        eventos = []
        for dias, area in ((2, 0.10), (1, 0.105), (0, 0.11)):
            eventos += [self.foto(area, animal=i, dias=dias) for i in range(ia_peso.MIN_PASADAS_DIA)]
        self.cargar(*eventos)
        d = self.resumen()
        self.assertEqual([x["indice"] for x in d["por_dia"]], [100.0, 105.0, 110.0])
        self.assertEqual((d["pasadas"], d["con_silueta"], d["sin_silueta"]), (15, 15, 0))
        self.assertFalse(d["muestra_chica"])

    def test_un_dia_con_pocas_pasadas_no_se_grafica(self):
        self.cargar(*[self.foto(0.1, dias=1) for _ in range(ia_peso.MIN_PASADAS_DIA - 1)] + [self.foto(0.1) for _ in range(ia_peso.MIN_PASADAS_DIA)])
        d = self.resumen()
        self.assertEqual(len(d["por_dia"]), 1)
        self.assertTrue(d["muestra_chica"])

    def test_la_mediana_aguanta_una_pasada_rara(self):
        self.cargar(*[self.foto(0.1) for _ in range(6)] + [self.foto(0.9)])
        self.assertEqual(self.resumen()["por_dia"][0]["mediana"], 0.1)

    def test_las_fotos_sin_silueta_o_con_una_imposible_se_cuentan_aparte(self):
        self.cargar(self.foto(None), self.foto(0.0001), self.foto(0.99), self.foto(0.1))
        d = self.resumen()
        self.assertEqual((d["pasadas"], d["con_silueta"], d["sin_silueta"]), (4, 1, 3))

    def test_sin_nada_no_revienta(self):
        d = self.resumen()
        self.assertEqual((d["por_dia"], d["lotes"], d["base_dia"]), ([], [], None))

    def test_el_modo_tendencia_nunca_trae_kilos(self):
        self.cargar(*[self.foto(0.1, animal=i) for i in range(6)])
        d = self.resumen()
        self.assertTrue(all(x["kg"] is None for x in d["por_dia"]))
        self.assertFalse(d["calibracion"]["pedida"])

    def test_un_modo_que_no_existe_es_un_error(self):
        with self.assertRaises(ValueError):
            self.resumen(modo="peso-exacto")


class LosLotes(Base):
    def test_por_lote_con_el_cambio_entre_mitades(self):
        eventos = []
        for dias, area in ((25, 0.100), (5, 0.110)):
            eventos += [self.foto(area, animal=i, dias=dias) for i in range(10, 10 + ia_peso.MIN_PASADAS_LOTE)]
        eventos += [self.foto(0.2, animal=99) for _ in range(2)]                       # un lote con pocas pasadas no sale
        self.cargar(*eventos)
        d = self.resumen(lotes=lambda t, v: {i: ("Rodeo 1" if i < 50 else "Rodeo 9") for i in v})
        self.assertEqual([(x["lote"], x["pasadas"], x["vacas"]) for x in d["lotes"]], [("Rodeo 1", 10, 5)])
        self.assertEqual(d["lotes"][0]["cambio_pct"], 10.0)

    def test_si_delpro_falla_sale_la_tendencia_y_se_dice(self):
        self.cargar(*[self.foto(0.1, animal=i) for i in range(6)])

        def roto(tambo, vacas):
            raise ia_peso.DelProError("DelPro no contesta")
        d = self.resumen(lotes=roto)
        self.assertEqual((len(d["por_dia"]), d["lotes"], d["problema"]), (1, [], "DelPro no contesta"))


class LaCalibracion(Base):
    def preparar(self, n_vacas, ruido=0.0):
        r = random.Random(5)
        eventos, pesajes = [], []
        for vaca in range(1, n_vacas + 1):
            area = 0.05 + 0.1 * r.random()
            kg = 100.0 + 4000.0 * area + r.gauss(0, ruido)
            eventos += [self.foto(area, animal=vaca, dias=1) for _ in range(2)]
            pesajes.append({"vaca": vaca, "kg": round(kg, 1), "fecha": (HOY - datetime.timedelta(days=1)).isoformat()})
        eventos += [self.foto(0.10, animal=5000 + i) for i in range(ia_peso.MIN_PASADAS_DIA)]
        self.cargar(*eventos)
        ia_peso.cargar_pesajes(TAMBO, pesajes, HOY, self.pe)

    def test_con_pesajes_buenos_salen_kilos(self):
        self.preparar(40)
        d = self.resumen(modo="calibrado")
        c = d["calibracion"]
        self.assertTrue(c["valida"], c)
        self.assertEqual((c["pedida"], c["n_pesajes"], c["n"]), (True, 40, 40))
        self.assertAlmostEqual(d["por_dia"][-1]["kg"], 100 + 4000 * 0.10, delta=0.2)

    def test_con_pocos_pesajes_sigue_la_tendencia_y_dice_por_que(self):
        self.preparar(10)
        d = self.resumen(modo="calibrado")
        self.assertFalse(d["calibracion"]["valida"])
        self.assertIn("hacen falta", d["calibracion"]["motivo"])
        self.assertTrue(d["por_dia"] and all(x["kg"] is None and x["indice"] for x in d["por_dia"]))

    def test_un_pesaje_sin_fotos_cerca_no_cuenta(self):
        self.preparar(35)
        ia_peso.cargar_pesajes(TAMBO, [{"vaca": 1, "kg": 700, "fecha": (HOY - datetime.timedelta(days=20)).isoformat()}], HOY, self.pe)
        c = self.resumen(modo="calibrado")["calibracion"]
        self.assertEqual(c["n"], 35)

    def test_recalibrar_es_cargar_mas_pesajes(self):
        self.preparar(10)
        self.assertFalse(self.resumen(modo="calibrado")["calibracion"]["valida"])
        r = random.Random(9)
        eventos, pesajes = [], []
        for vaca in range(100, 130):
            area = 0.05 + 0.1 * r.random()
            eventos.append(self.foto(area, animal=vaca, dias=1))
            pesajes.append({"vaca": vaca, "kg": 100 + 4000 * area, "fecha": (HOY - datetime.timedelta(days=1)).isoformat()})
        self.cargar(*eventos)
        ia_peso.cargar_pesajes(TAMBO, pesajes, HOY, self.pe)
        self.assertTrue(self.resumen(modo="calibrado")["calibracion"]["valida"])


class LaBalanzaDeLaPuerta(Base):
    """Los pesos que mide la balanza (análisis `peso`) con el número de la vaca puesto alimentan la calibración sin cargar nada a mano."""

    def peso(self, kg, animal, dias=1):
        self.n += 1
        return {"id": f"b{self.n}", "analitica": "peso", "momento": hace(days=dias, hours=1), "animal": animal, "valor": kg, "datos": {}}

    def cargar_peso(self, *eventos):
        r = ia_eventos.recibir(TAMBO, {"version": 1, "eventos": list(eventos)}, {"peso"}, ahora=AHORA, ruta=self.ev)
        self.assertEqual(r["rechazados"], [])

    def test_el_peso_de_la_balanza_acepta_kilos_y_rechaza_lo_imposible(self):
        for kg, bien in ((600, True), (20, True), (1500, True), (19.9, False), (1500.1, False), ("600", False), (None, False), (float("nan"), False)):
            with self.subTest(kg=kg):
                r = ia_eventos.recibir(TAMBO, {"version": 1, "eventos": [dict(self.peso(kg, 5), id=f"x{kg}")]}, {"peso"}, ahora=AHORA, ruta=self.ev)
                self.assertEqual(bool(r["recibidos"]), bien, r)

    def test_solo_cuentan_los_pesos_con_vaca_y_el_mismo_dia_se_promedia(self):
        self.cargar_peso(self.peso(600, 7), self.peso(610, 7), self.peso(550, None), self.peso(580, 8))
        lista = ia_peso.pesajes_de_balanza(TAMBO, "2026-12-01 00:00:00", self.ev)
        self.assertEqual(sorted((v, kg) for v, _, kg in lista), [(7, 605.0), (8, 580.0)])

    def test_calibra_solo_con_la_balanza(self):
        r = random.Random(3)
        fotos, pesos = [], []
        for vaca in range(1, 41):
            area = 0.05 + 0.1 * r.random()
            fotos.append(self.foto(area, animal=vaca, dias=1))
            pesos.append(self.peso(round(100 + 4000 * area, 1), vaca))
        fotos += [self.foto(0.10, animal=900 + i) for i in range(ia_peso.MIN_PASADAS_DIA)]
        self.cargar(*fotos)
        self.cargar_peso(*pesos)
        c = self.resumen(modo="calibrado")["calibracion"]
        self.assertTrue(c["valida"], c)
        self.assertEqual((c["de_balanza"], c["n_pesajes"]), (40, 40))

    def test_lo_cargado_a_mano_manda_sobre_la_balanza_del_mismo_dia(self):
        self.cargar_peso(self.peso(600, 7))
        ia_peso.cargar_pesajes(TAMBO, [{"vaca": 7, "kg": 650, "fecha": (HOY - datetime.timedelta(days=1)).isoformat()}], HOY, self.pe)
        self.cargar(self.foto(0.1, animal=7, dias=1))
        c = self.resumen(modo="calibrado")["calibracion"]
        self.assertEqual(c["n_pesajes"], 1)


if __name__ == "__main__":
    unittest.main()
