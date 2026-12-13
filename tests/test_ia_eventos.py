"""Lo que manda el equipo de visión: el formato de cada evento, qué se rechaza, y la lista de vacas de renguera para revisar.

Sin red: la base SQLite va a una carpeta temporal y la hora es la que se le da.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_eventos -v
"""
import datetime
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import ia_analiticas
import ia_eventos
from ia_eventos import IngresoError

TAMBO, OTRO = "ponderosa", "lamartina_local"
AHORA = datetime.datetime(2026, 12, 13, 8, 0, 0)
FABRICA = {c["clave"]: c["defecto"] for c in ia_analiticas.PARAMETROS["renguera"]}


def hace(**kw) -> str:
    """Una hora anterior a AHORA, como la manda el equipo."""
    return (AHORA - datetime.timedelta(**kw)).isoformat(timespec="seconds")


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "ia_eventos.db")
        self.n = 0

    def evento(self, **campos):
        self.n += 1
        base = {"id": f"e{self.n}", "analitica": "renguera", "momento": hace(minutes=30), "animal": 1234, "valor": 3.2}
        return {**base, **campos}

    def pedido(self, *eventos, **resto):
        return {"version": 1, **resto, "eventos": list(eventos)}

    def recibir(self, cuerpo, tambo=TAMBO, habilitadas=("renguera",)):
        return ia_eventos.recibir(tambo, cuerpo, set(habilitadas), ahora=AHORA, ruta=self.ruta)

    def renguera(self, tambo=TAMBO, **parametros):
        return ia_eventos.renguera(tambo, {**FABRICA, **parametros}, ahora=AHORA, ruta=self.ruta)

    def filas(self, tambo=TAMBO):
        if not os.path.exists(self.ruta):          # un pedido malo ni siquiera abre la base
            return []
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        return con.execute("SELECT id_origen, analitica, momento, animal, valor, confianza, camara, clip, datos "
                           "FROM eventos WHERE tambo = ? ORDER BY n", (tambo,)).fetchall()


class ElFormato(unittest.TestCase):
    def test_cada_analisis_disponible_tiene_su_regla_para_el_valor(self):
        disponibles = {a["clave"] for a in ia_analiticas.ANALITICAS if a["disponible"]}
        self.assertLessEqual(disponibles, set(ia_eventos.VALIDADORES))

    def test_el_formato_documentado_es_el_de_los_ejemplos(self):
        self.assertEqual(ia_eventos.VERSION_FORMATO, 1)
        self.assertEqual((ia_eventos.MAX_EVENTOS, ia_eventos.MAX_DATOS_BYTES), (200, 2048))


class UnEventoValido(Base):
    def test_se_guarda_con_todos_sus_campos(self):
        r = self.recibir(self.pedido(self.evento(id="a-1", confianza=0.86, camara="manga", clip="2026-12-13/071203.mp4",
                                                  datos={"asimetria": 0.4})))
        self.assertEqual(r, {"recibidos": 1, "duplicados": 0, "rechazados": []})
        self.assertEqual(self.filas(), [("a-1", "renguera", "2026-12-13 07:30:00", 1234, 3.2, 0.86, "manga",
                                         "2026-12-13/071203.mp4", '{"asimetria":0.4}')])

    def test_solo_con_lo_obligatorio(self):
        self.recibir(self.pedido({"id": "x", "analitica": "renguera", "momento": hace(minutes=1), "valor": 1}))
        self.assertEqual(self.filas(), [("x", "renguera", "2026-12-13 07:59:00", None, 1.0, None, None, None, None)])

    def test_un_reintento_no_se_guarda_dos_veces(self):
        pedido = self.pedido(self.evento(id="igual"))
        self.assertEqual(self.recibir(pedido)["recibidos"], 1)
        r = self.recibir(pedido)
        self.assertEqual((r["recibidos"], r["duplicados"], r["rechazados"]), (0, 1, []))
        self.assertEqual(len(self.filas()), 1)

    def test_el_mismo_id_en_otro_tambo_es_otro_evento(self):
        pedido = self.pedido(self.evento(id="igual"))
        self.recibir(pedido)
        self.assertEqual(self.recibir(pedido, tambo=OTRO)["recibidos"], 1)
        self.assertEqual((len(self.filas()), len(self.filas(OTRO))), (1, 1))

    def test_un_pedido_con_varios_cuenta_cada_uno(self):
        r = self.recibir(self.pedido(self.evento(id="a"), self.evento(id="b"), self.evento(id="a")))
        self.assertEqual((r["recibidos"], r["duplicados"]), (2, 1))


class UnEventoMalo(Base):
    def rechazado(self, **campos):
        """El motivo con que se rechaza un evento con esos campos, comprobando que no entró nada (un test puede haber
        guardado antes otros que sí)."""
        antes = len(self.filas())
        r = self.recibir(self.pedido(self.evento(**campos)))
        self.assertEqual(r["recibidos"], 0, campos)
        self.assertEqual(len(r["rechazados"]), 1, campos)
        self.assertEqual(len(self.filas()), antes, campos)
        return r["rechazados"][0]["motivo"]

    def sin(self, campo):
        evento = self.evento()
        del evento[campo]
        r = self.recibir(self.pedido(evento))
        self.assertEqual((r["recibidos"], len(r["rechazados"])), (0, 1), campo)
        return r["rechazados"][0]["motivo"]

    def test_el_id(self):
        self.assertIn("«id»", self.sin("id"))
        for malo in ("", " ", "con espacio", "a" * 65, 5, None, "ñandú", "a/b", "a\nb"):
            with self.subTest(id=malo):
                self.assertIn("«id»", self.rechazado(id=malo))
        self.assertEqual(self.recibir(self.pedido(self.evento(id="a" * 64)))["recibidos"], 1)
        self.assertEqual(self.recibir(self.pedido(self.evento(id="2026-12-13T07:12:03.5_x:y-z")))["recibidos"], 1)

    def test_el_analisis(self):
        self.assertIn("«analitica»", self.sin("analitica"))
        for malo in ("vuelo", "", 5, None, ["renguera"]):
            with self.subTest(analitica=malo):
                self.assertIn("conozca", self.rechazado(analitica=malo))

    def test_un_analisis_que_no_esta_encendido_en_ese_tambo(self):
        r = self.recibir(self.pedido(self.evento()), habilitadas=())
        self.assertEqual(r["recibidos"], 0)
        self.assertIn("«Renguera» no está encendido en este tambo", r["rechazados"][0]["motivo"])
        self.assertEqual(self.filas(), [])

    def test_el_valor_de_renguera_va_de_1_a_5(self):
        self.assertIn("«valor»", self.sin("valor"))
        for ok in (1, 5, 2.5, 4.99):
            with self.subTest(valor=ok):
                self.assertEqual(self.recibir(self.pedido(self.evento(valor=ok)))["recibidos"], 1)
        for malo in (0, 0.99, 5.01, 6, -1, "3", None, True, False, float("nan"), float("inf"), [3]):
            with self.subTest(valor=malo):
                self.assertIn("«valor»", self.rechazado(valor=malo))

    def test_la_confianza_va_de_0_a_1(self):
        for ok in (0, 1, 0.5, None):
            with self.subTest(confianza=ok):
                self.assertEqual(self.recibir(self.pedido(self.evento(confianza=ok)))["recibidos"], 1)
        for malo in (-0.1, 1.1, 86, "0.8", True, float("nan")):
            with self.subTest(confianza=malo):
                self.assertIn("«confianza»", self.rechazado(confianza=malo))

    def test_el_momento(self):
        self.assertIn("«momento»", self.sin("momento"))
        for malo in ("", "ayer", "2026-12-13", "13/12/2026 07:12", 5, None, "2026-13-45T07:12:03", "x" * 50):
            with self.subTest(momento=malo):
                self.assertIn("«momento»", self.rechazado(momento=malo))

    def test_el_momento_no_puede_estar_en_el_futuro_ni_ser_muy_viejo(self):
        self.assertIn("futuro", self.rechazado(momento=(AHORA + datetime.timedelta(minutes=11)).isoformat()))
        self.assertEqual(self.recibir(self.pedido(self.evento(momento=(AHORA + datetime.timedelta(minutes=9)).isoformat())))
                         ["recibidos"], 1)
        self.assertIn("90 días", self.rechazado(momento=(AHORA - datetime.timedelta(days=91)).isoformat()))
        self.assertEqual(self.recibir(self.pedido(self.evento(momento=hace(days=89))))["recibidos"], 1)

    def test_con_zona_horaria_se_pasa_a_la_hora_local(self):
        pasado = (AHORA - datetime.timedelta(hours=2)).astimezone()                       # local, con su desfase
        utc = pasado.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")
        self.recibir(self.pedido(self.evento(momento=utc)))
        self.assertEqual(self.filas()[0][2], "2026-12-13 06:00:00")

    def test_el_numero_de_la_vaca(self):
        entradas = (1234, "1234", " 77 ", 1234.0, None, "", 0, "0", 999999999)
        for i, entrada in enumerate(entradas):
            with self.subTest(animal=entrada):
                r = self.recibir(self.pedido(self.evento(id=f"vaca-{i}", animal=entrada)))
                self.assertEqual(r["recibidos"], 1, r)
        self.assertEqual([f[3] for f in self.filas()], [1234, 1234, 77, 1234, None, None, None, None, 999999999])

    def test_un_animal_que_no_es_el_numero_de_una_vaca(self):
        for malo in (-5, "-5", "abc", "12a", "1.5", 1.5, True, False, [1], {"n": 1}, 10 ** 9, "١٢٣", float("nan")):
            with self.subTest(animal=malo):
                self.assertIn("«animal»", self.rechazado(animal=malo))

    def test_camara_y_clip_son_texto_de_una_linea(self):
        for campo, tope in (("camara", 40), ("clip", 200)):
            with self.subTest(campo=campo):
                self.assertEqual(self.recibir(self.pedido(self.evento(**{campo: "a" * tope})))["recibidos"], 1)
                for malo in ("a" * (tope + 1), "dos\nlineas", "nulo\x00", 5, ["x"]):
                    self.assertIn(f"«{campo}»", self.rechazado(**{campo: malo}))

    def test_los_datos_extra(self):
        self.assertEqual(self.recibir(self.pedido(self.evento(datos={"a": [1, 2], "b": {"c": "ñ"}})))["recibidos"], 1)
        for malo in ([1], "texto", 5, {"x": "y" * 3000}, {"x": float("nan")}, {"x": object()}):
            with self.subTest(datos=malo):
                self.assertIn("«datos»", self.rechazado(datos=malo))

    def test_lo_que_no_es_un_objeto(self):
        r = self.recibir(self.pedido("texto", 5, None, [1], self.evento()))
        self.assertEqual(r["recibidos"], 1)
        self.assertEqual([x["indice"] for x in r["rechazados"]], [0, 1, 2, 3])
        self.assertTrue(all(x["id"] is None for x in r["rechazados"]))


class UnPedidoConDeTodo(Base):
    def test_un_evento_malo_no_tira_a_los_demas(self):
        r = self.recibir(self.pedido(self.evento(id="bien-1"), self.evento(id="mal", valor=9), self.evento(id="bien-2")))
        self.assertEqual((r["recibidos"], r["duplicados"]), (2, 0))
        self.assertEqual([(x["indice"], x["id"]) for x in r["rechazados"]], [(1, "mal")])
        self.assertEqual([f[0] for f in self.filas()], ["bien-1", "bien-2"])

    def test_el_motivo_dice_cual_evento_y_cuantos_mas(self):
        self.recibir(self.pedido(self.evento(), self.evento(valor=9), self.evento(valor=0), self.evento(valor=7)))
        self.assertEqual(ia_eventos.contacto(TAMBO, self.ruta)["ultimo_error"],
                         "Evento 2: «valor» de renguera va de 1 a 5. (y 2 más)")

    def test_el_id_rechazado_se_corta(self):
        r = self.recibir(self.pedido(self.evento(id="x" * 100)))
        self.assertEqual(r["rechazados"][0]["id"], "x" * 64)


class UnPedidoMalo(Base):
    def test_lo_que_no_es_un_objeto(self):
        for malo in (None, [], "texto", 5):
            with self.subTest(cuerpo=malo), self.assertRaisesRegex(IngresoError, "objeto JSON"):
                self.recibir(malo)

    def test_sin_version_o_con_otra(self):
        for malo in ({}, {"eventos": []}, {"version": 2, "eventos": []}, {"version": "1", "eventos": []},
                     {"version": True, "eventos": []}, {"version": None}):
            with self.subTest(cuerpo=malo), self.assertRaisesRegex(IngresoError, "formato 1"):
                self.recibir(malo)

    def test_eventos_tiene_que_ser_una_lista_y_no_pasarse_de_200(self):
        with self.assertRaisesRegex(IngresoError, "lista"):
            self.recibir({"version": 1, "eventos": {"id": "x"}})
        with self.assertRaisesRegex(IngresoError, "Hasta 200"):
            self.recibir(self.pedido(*[self.evento() for _ in range(201)]))
        self.assertEqual(self.recibir(self.pedido(*[self.evento() for _ in range(200)]))["recibidos"], 200)

    def test_equipo_y_modelo_son_texto_corto(self):
        for campo in ("equipo", "modelo"):
            for malo in ("x" * 41, 5, "dos\nlineas"):
                with self.subTest(campo=campo, malo=malo), self.assertRaises(IngresoError):
                    self.recibir(self.pedido(**{campo: malo}))

    def test_un_pedido_malo_no_guarda_nada(self):
        with self.assertRaises(IngresoError):
            self.recibir(self.pedido(*[self.evento() for _ in range(201)]))
        self.assertEqual(self.filas(), [])


class ElContacto(Base):
    def test_sin_haber_hablado_nunca(self):
        self.assertIsNone(ia_eventos.contacto(TAMBO, self.ruta))

    def test_un_latido_sin_eventos_cuenta(self):
        r = self.recibir(self.pedido(equipo="jetson-1", modelo="renguera-0.3"))
        self.assertEqual(r, {"recibidos": 0, "duplicados": 0, "rechazados": []})
        self.assertEqual(ia_eventos.contacto(TAMBO, self.ruta),
                         {"ultimo": "2026-12-13T08:00:00", "equipo": "jetson-1", "modelo": "renguera-0.3",
                          "ultimo_error": None, "ultimo_error_en": None})

    def test_un_pedido_sin_la_lista_tambien_es_un_latido(self):
        self.assertEqual(self.recibir({"version": 1})["recibidos"], 0)
        self.assertIsNotNone(ia_eventos.contacto(TAMBO, self.ruta))

    def test_el_nombre_se_conserva_si_el_siguiente_no_lo_trae(self):
        self.recibir(self.pedido(equipo="jetson-1", modelo="m1"))
        self.recibir(self.pedido())
        c = ia_eventos.contacto(TAMBO, self.ruta)
        self.assertEqual((c["equipo"], c["modelo"]), ("jetson-1", "m1"))
        self.recibir(self.pedido(modelo="m2"))
        self.assertEqual(ia_eventos.contacto(TAMBO, self.ruta)["modelo"], "m2")

    def test_el_ultimo_problema_se_conserva_hasta_que_haya_otro(self):
        self.recibir(self.pedido(self.evento(valor=9)))
        self.recibir(self.pedido(self.evento()))                       # un pedido bueno después no lo borra
        c = ia_eventos.contacto(TAMBO, self.ruta)
        self.assertIn("«valor»", c["ultimo_error"])
        self.assertEqual(c["ultimo_error_en"], "2026-12-13T08:00:00")

    def test_un_error_del_pedido_entero_se_anota_aparte(self):
        ia_eventos.anotar_contacto(TAMBO, AHORA, "El cuerpo tiene que ser un objeto JSON.", self.ruta)
        c = ia_eventos.contacto(TAMBO, self.ruta)
        self.assertEqual((c["ultimo"], c["ultimo_error"]), ("2026-12-13T08:00:00", "El cuerpo tiene que ser un objeto JSON."))

    def test_el_problema_se_corta_a_300_letras(self):
        ia_eventos.anotar_contacto(TAMBO, AHORA, "x" * 1000, self.ruta)
        self.assertEqual(len(ia_eventos.contacto(TAMBO, self.ruta)["ultimo_error"]), 300)

    def test_cada_tambo_tiene_su_contacto(self):
        self.recibir(self.pedido(equipo="uno"))
        self.assertIsNone(ia_eventos.contacto(OTRO, self.ruta))


class LaRenguera(Base):
    def pasada(self, vaca, valor, **kw):
        return self.evento(animal=vaca, valor=valor, **kw)

    def cargar(self, *eventos, tambo=TAMBO):
        self.recibir(self.pedido(*eventos), tambo=tambo)

    def test_sin_nada(self):
        r = self.renguera()
        self.assertEqual((r["pasadas"], r["vacas_medidas"], r["a_revisar"], r["a_revisar_total"]), (0, 0, [], 0))
        self.assertEqual((r["dias"], r["desde"]), (7, "2026-12-06"))

    def test_una_vaca_con_dos_pasadas_desde_3_se_revisa(self):
        self.cargar(self.pasada(10, 3.5, momento=hace(days=2)), self.pasada(10, 4.0, momento=hace(hours=3)),
                    self.pasada(10, 1.5, momento=hace(minutes=5)))
        self.assertEqual(self.renguera()["a_revisar"],
                         [{"vaca": 10, "pasadas": 3, "marcadas": 2, "maximo": 4.0, "ultimo": 1.5, "ultima_vez": hace(minutes=5)}])

    def test_una_sola_pasada_marcada_no_alcanza_con_lo_de_fabrica(self):
        self.cargar(self.pasada(10, 4.5), self.pasada(10, 1.0, momento=hace(hours=1)))
        r = self.renguera()
        self.assertEqual((r["a_revisar"], r["vacas_medidas"], r["pasadas"]), ([], 1, 2))
        self.assertEqual(self.renguera(pasadas_minimas=1)["a_revisar"][0]["vaca"], 10)

    def test_el_puntaje_de_corte_incluye_el_valor_justo(self):
        self.cargar(self.pasada(10, 3.0), self.pasada(10, 3.0, momento=hace(hours=1)))
        self.assertEqual(self.renguera(score_alerta=3)["a_revisar_total"], 1)
        self.assertEqual(self.renguera(score_alerta=3.1)["a_revisar_total"], 0)

    def test_solo_cuentan_los_dias_pedidos(self):
        self.cargar(self.pasada(10, 4, momento=hace(days=8)), self.pasada(10, 4, momento=hace(days=6)))
        self.assertEqual(self.renguera()["a_revisar_total"], 0)                      # una sola adentro de los 7 días
        self.assertEqual(self.renguera(dias=10)["a_revisar_total"], 1)
        self.assertEqual(self.renguera(dias=10)["desde"], "2026-12-03")

    def test_la_confianza_baja_se_guarda_pero_no_cuenta(self):
        self.cargar(self.pasada(10, 4, confianza=0.9), self.pasada(10, 4, confianza=0.59, momento=hace(hours=1)),
                    self.pasada(10, 4, confianza=0.6, momento=hace(hours=2)), self.pasada(11, 4, momento=hace(hours=1)))
        r = self.renguera()
        self.assertEqual((r["pasadas"], r["descartadas"]), (3, 1))
        self.assertEqual([(v["vaca"], v["pasadas"]) for v in r["a_revisar"]], [(10, 2)])        # la 11 no tiene confianza informada
        self.assertEqual(self.renguera(confianza_minima=0)["descartadas"], 0)
        self.assertEqual(self.renguera(confianza_minima=95)["descartadas"], 3)

    def test_una_pasada_sin_confianza_informada_cuenta(self):
        self.cargar(self.pasada(10, 4), self.pasada(10, 4, momento=hace(hours=1)))
        self.assertEqual(self.renguera(confianza_minima=100)["a_revisar_total"], 1)

    def test_las_sin_identificar_se_cuentan_aparte_y_nunca_se_revisan(self):
        self.cargar(self.pasada(None, 5), self.pasada(0, 5, momento=hace(hours=1)), self.pasada(None, 5, momento=hace(hours=2)),
                    self.pasada(10, 2))
        r = self.renguera()
        self.assertEqual((r["pasadas"], r["sin_identificar"], r["vacas_medidas"], r["a_revisar_total"]), (4, 3, 1, 0))

    def test_el_orden_va_de_mas_marcadas_a_menos_y_despues_por_el_maximo(self):
        self.cargar(self.pasada(3, 3.2), self.pasada(3, 3.2, momento=hace(hours=1)),
                    self.pasada(1, 4.8), self.pasada(1, 4.8, momento=hace(hours=1)),
                    self.pasada(2, 4.0), self.pasada(2, 4.0, momento=hace(hours=1)), self.pasada(2, 4.0, momento=hace(hours=2)),
                    self.pasada(4, 4.8), self.pasada(4, 4.8, momento=hace(hours=1)))
        self.assertEqual([v["vaca"] for v in self.renguera()["a_revisar"]], [2, 1, 4, 3])

    def test_lo_de_cada_tambo_es_de_cada_tambo(self):
        self.cargar(self.pasada(10, 4), self.pasada(10, 4, momento=hace(hours=1)))
        self.assertEqual(self.renguera(OTRO)["pasadas"], 0)
        self.cargar(self.pasada(99, 4), self.pasada(99, 4, momento=hace(hours=1)), tambo=OTRO)
        self.assertEqual([v["vaca"] for v in self.renguera(OTRO)["a_revisar"]], [99])
        self.assertEqual([v["vaca"] for v in self.renguera()["a_revisar"]], [10])

    def test_no_mezcla_otros_analisis(self):
        self.cargar(self.pasada(10, 4))
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        with con:
            con.execute("UPDATE eventos SET analitica = 'celo'")
        self.assertEqual(self.renguera()["pasadas"], 0)

    def test_la_lista_se_corta_pero_el_total_dice_cuantas_son(self):
        self.cargar(*[e for vaca in range(1, 6) for e in (self.pasada(vaca, 4), self.pasada(vaca, 4, momento=hace(hours=1)))])
        with mock.patch.object(ia_eventos, "MAX_LISTA", 3):
            r = self.renguera()
        self.assertEqual((len(r["a_revisar"]), r["a_revisar_total"]), (3, 5))

    def test_los_numeros_salen_redondeados_a_un_decimal(self):
        self.cargar(self.pasada(10, 3.456), self.pasada(10, 4.449, momento=hace(minutes=1)))
        v = self.renguera()["a_revisar"][0]
        self.assertEqual((v["maximo"], v["ultimo"]), (4.4, 4.4))


if __name__ == "__main__":
    unittest.main()
