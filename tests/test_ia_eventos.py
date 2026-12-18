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


class LasLecturasDeRenguera(Base):
    """La tabla de pasadas y sus cuentas (Problemas podales › lo que mide la Jetson)."""

    def lecturas(self, tambo=TAMBO, **kw):
        return ia_eventos.lecturas_renguera(tambo, ahora=AHORA, ruta=self.ruta, **kw)

    def cargar(self, *eventos, tambo=TAMBO, **resto):
        self.recibir(self.pedido(*eventos, **resto), tambo=tambo)

    def test_sin_nada_es_una_lista_vacia_y_las_cuentas_en_cero(self):
        r = self.lecturas()
        self.assertEqual(r["lecturas"], [])
        self.assertEqual((r["resumen"]["pasadas"], r["resumen"]["puntaje_promedio"], r["resumen"]["distribucion"]),
                         (0, None, [0, 0, 0, 0, 0]))

    def test_cada_pasada_trae_vaca_puntaje_confianza_camara_y_modelo_la_mas_nueva_primero(self):
        self.cargar(self.evento(animal=10, valor=2.5, confianza=0.8, camara="manga", momento=hace(hours=2)),
                    self.evento(animal=11, valor=4.0, momento=hace(minutes=5), datos={"duracion_s": 3.1}), modelo="renguera-0.3")
        a, b = self.lecturas()["lecturas"]
        self.assertEqual((a["vaca"], a["puntaje"], a["confianza"], a["modelo"], a["datos"]), (11, 4.0, None, "renguera-0.3", {"duracion_s": 3.1}))
        self.assertEqual((b["vaca"], b["confianza"], b["camara"], b["momento"]), (10, 0.8, "manga", hace(hours=2)))

    def test_las_pasadas_de_antes_del_modelo_quedan_sin_modelo_y_una_base_vieja_se_migra(self):
        con = sqlite3.connect(self.ruta)
        con.executescript("""CREATE TABLE eventos (n INTEGER PRIMARY KEY AUTOINCREMENT, tambo TEXT NOT NULL, id_origen TEXT NOT NULL,
            analitica TEXT NOT NULL, momento TEXT NOT NULL, animal INTEGER, valor REAL NOT NULL, confianza REAL, camara TEXT, clip TEXT,
            datos TEXT, recibido TEXT NOT NULL, UNIQUE (tambo, id_origen));""")
        con.execute("INSERT INTO eventos (tambo, id_origen, analitica, momento, animal, valor, recibido) VALUES (?, 'viejo', 'renguera', ?, 7, 3, ?)",
                    (TAMBO, hace(hours=1).replace("T", " "), hace(hours=1).replace("T", " ")))
        con.commit()
        con.close()
        r = self.lecturas()["lecturas"]
        self.assertEqual((r[0]["vaca"], r[0]["modelo"], r[0]["identificada_por"]), (7, None, "equipo"))
        self.cargar(self.evento(animal=8, valor=2.0), modelo="renguera-0.4")
        self.assertEqual([l["modelo"] for l in self.lecturas()["lecturas"]], ["renguera-0.4", None])

    def test_las_cuentas_son_de_toda_la_ventana_aunque_la_lista_se_corte(self):
        self.cargar(*(self.evento(animal=10 + i % 3, valor=v, momento=hace(minutes=i + 1))
                      for i, v in enumerate((1.0, 2.0, 3.0, 4.0, 5.0, 3.0))))
        r = self.lecturas(limite=2)
        self.assertEqual(len(r["lecturas"]), 2)
        self.assertEqual((r["resumen"]["pasadas"], r["resumen"]["vacas"], r["resumen"]["puntaje_promedio"]), (6, 3, 3.0))
        self.assertEqual(r["resumen"]["distribucion"], [1, 1, 2, 1, 1])

    def test_el_puntaje_va_al_casillero_del_numero_mas_cercano(self):
        self.cargar(self.evento(valor=1.0), self.evento(valor=1.4), self.evento(valor=1.6), self.evento(valor=4.6), self.evento(valor=5.0))
        self.assertEqual(self.lecturas()["resumen"]["distribucion"], [2, 1, 0, 0, 2])

    def test_sin_identificar_y_numero_puesto_por_delpro_se_cuentan_aparte(self):
        self.cargar(self.evento(animal=None, valor=3), self.evento(animal=5, valor=3), self.evento(animal=6, valor=3))
        con = sqlite3.connect(self.ruta)
        con.execute("UPDATE eventos SET animal_por = 'delpro', animal_prob = 0.97 WHERE animal = 6")
        con.commit()
        con.close()
        r = self.lecturas()
        self.assertEqual((r["resumen"]["sin_identificar"], r["resumen"]["identificadas_delpro"], r["resumen"]["vacas"]), (1, 1, 2))
        por_vaca = {l["vaca"]: l for l in r["lecturas"]}
        self.assertEqual((por_vaca[None]["identificada_por"], por_vaca[5]["identificada_por"], por_vaca[6]["identificada_por"]),
                         (None, "equipo", "delpro"))
        self.assertEqual(por_vaca[6]["probabilidad"], 0.97)

    def test_se_puede_pedir_una_sola_vaca_y_un_numero_de_ventana(self):
        self.cargar(self.evento(animal=10, valor=2), self.evento(animal=11, valor=4), self.evento(animal=10, valor=3, momento=hace(days=3)))
        self.assertEqual({l["vaca"] for l in self.lecturas(vaca=10)["lecturas"]}, {10})
        self.assertEqual(self.lecturas(vaca=10)["resumen"]["pasadas"], 2)
        self.assertEqual(self.lecturas(vaca=10, dias=1)["resumen"]["pasadas"], 1)

    def test_cada_tambo_ve_lo_suyo_y_solo_la_renguera(self):
        self.cargar(self.evento(animal=10, valor=2), tambo=TAMBO)
        self.cargar(self.evento(animal=99, valor=5), tambo=OTRO)
        self.assertEqual([l["vaca"] for l in self.lecturas(TAMBO)["lecturas"]], [10])
        con = sqlite3.connect(self.ruta)
        con.execute("INSERT INTO eventos (tambo, id_origen, analitica, momento, animal, valor, recibido) VALUES (?, 'c1', 'celo', ?, 12, 1, ?)",
                    (TAMBO, hace(hours=1).replace("T", " "), hace(hours=1).replace("T", " ")))
        con.commit()
        con.close()
        self.assertEqual(self.lecturas(TAMBO)["resumen"]["pasadas"], 1)

    def test_la_ventana_y_el_limite_tienen_tope(self):
        self.assertEqual(self.lecturas(dias=10_000)["dias"], ia_eventos.LECTURAS_DIAS_MAX)
        self.assertEqual(self.lecturas(dias=0)["dias"], 1)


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
                         [{"vaca": 10, "pasadas": 3, "marcadas": 2, "maximo": 4.0, "ultimo": 1.5, "ultima_vez": hace(minutes=5),
                           "ultima_marcada": hace(hours=3)}])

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


def texto(**kw) -> str:
    """Una hora anterior a AHORA, escrita como la guarda la base."""
    return (AHORA - datetime.timedelta(**kw)).strftime(ia_eventos.FORMATO)


class ElNumeroPuestoDespues(Base):
    """Las pasadas que el equipo mandó sin vaca y a las que el cruce con la puerta de DelPro (`ia_identificacion`) les pone el número:
    cómo se listan, cómo queda anotado de dónde salió, y que nunca se pisa lo que mandó el equipo."""

    def cargar(self, *eventos, tambo=TAMBO):
        self.recibir(self.pedido(*eventos), tambo=tambo)

    def sin_vaca(self, **kw):
        return self.evento(animal=None, **kw)

    def numeros(self, tambo=TAMBO) -> dict:
        """`{id de origen: n}` de lo que hay guardado, para poder nombrar cada pasada."""
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        return dict(con.execute("SELECT id_origen, n FROM eventos WHERE tambo = ?", (tambo,)).fetchall())

    def anotado(self, id_origen, tambo=TAMBO):
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        return con.execute("SELECT animal, animal_por, animal_ref, animal_prob, animal_desfase FROM eventos "
                           "WHERE tambo = ? AND id_origen = ?", (tambo, id_origen)).fetchone()

    def sin_numero(self, tambo=TAMBO, analitica="renguera", dias=3):
        return ia_eventos.pasadas_sin_animal(tambo, analitica, texto(days=dias), AHORA.strftime(ia_eventos.FORMATO), ruta=self.ruta)

    # ---- qué pasadas se ofrecen
    def test_se_listan_las_que_no_tienen_vaca_de_la_mas_vieja_a_la_mas_nueva(self):
        self.cargar(self.sin_vaca(id="tarde", momento=hace(hours=1)), self.sin_vaca(id="temprano", momento=hace(hours=5)),
                    self.evento(id="con-vaca", animal=10, momento=hace(hours=3)))
        n = self.numeros()
        self.assertEqual(self.sin_numero(), [(n["temprano"], texto(hours=5)), (n["tarde"], texto(hours=1))])

    def test_una_vaca_cero_cuenta_como_sin_identificar_y_se_ofrece(self):
        self.cargar(self.evento(id="cero", animal=0, momento=hace(hours=2)))
        self.assertEqual([m for _, m in self.sin_numero()], [texto(hours=2)])

    def test_solo_las_del_tambo_y_el_analisis_pedidos_y_dentro_de_las_horas(self):
        self.cargar(self.sin_vaca(id="si", momento=hace(hours=2)), self.sin_vaca(id="vieja", momento=hace(days=9)))
        self.cargar(self.sin_vaca(id="otro-tambo", momento=hace(hours=2)), tambo=OTRO)
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        with con:
            con.execute("INSERT INTO eventos (tambo, id_origen, analitica, momento, valor, recibido) VALUES (?, 'celo-1', 'celo', ?, 1, ?)",
                        (TAMBO, texto(hours=2), texto(hours=2)))
        n = self.numeros()
        self.assertEqual([x for x, _ in self.sin_numero()], [n["si"]])
        self.assertEqual([x for x, _ in self.sin_numero(OTRO)], [self.numeros(OTRO)["otro-tambo"]])
        self.assertEqual([m for _, m in self.sin_numero(dias=10)], [texto(days=9), texto(hours=2)])

    # ---- ponerles el número
    def test_el_numero_puesto_queda_anotado_con_de_donde_salio(self):
        self.cargar(self.sin_vaca(id="a"))
        n = self.numeros()["a"]
        self.assertEqual(ia_eventos.poner_animales(TAMBO, [(n, 1234, 987654, 0.97316, 12.5)], ruta=self.ruta), 1)
        self.assertEqual(self.anotado("a"), (1234, "delpro", 987654, 0.97316, 12.5))
        self.assertEqual(self.sin_numero(), [])

    def test_lo_que_mando_el_equipo_con_su_numero_no_se_pisa(self):
        self.cargar(self.evento(id="b", animal=10))
        self.assertEqual(ia_eventos.poner_animales(TAMBO, [(self.numeros()["b"], 99, 1, 0.99, 3.0)], ruta=self.ruta), 0)
        self.assertEqual(self.anotado("b"), (10, None, None, None, None))

    def test_una_pasada_identificada_por_el_cruce_tampoco_se_pisa_en_una_segunda_vuelta(self):
        self.cargar(self.sin_vaca(id="c"))
        n = self.numeros()["c"]
        ia_eventos.poner_animales(TAMBO, [(n, 5, 1, 0.95, 2.0)], ruta=self.ruta)
        self.assertEqual(ia_eventos.poner_animales(TAMBO, [(n, 6, 2, 0.99, 2.0)], ruta=self.ruta), 0)
        self.assertEqual(self.anotado("c")[:3], (5, "delpro", 1))

    def test_el_numero_de_una_pasada_de_otro_tambo_no_se_toca(self):
        self.cargar(self.sin_vaca(id="d"), tambo=OTRO)
        n = self.numeros(OTRO)["d"]
        self.assertEqual(ia_eventos.poner_animales(TAMBO, [(n, 5, 1, 0.95, 2.0)], ruta=self.ruta), 0)
        self.assertIsNone(self.anotado("d", OTRO)[0])

    def test_varias_a_la_vez_y_se_cuentan_las_que_cambiaron(self):
        self.cargar(self.sin_vaca(id="e1"), self.sin_vaca(id="e2"), self.evento(id="e3", animal=10))
        n = self.numeros()
        filas = [(n["e1"], 1, 11, 0.9, 1.0), (n["e2"], 2, 12, 0.9, 1.0), (n["e3"], 3, 13, 0.9, 1.0), (999999, 4, 14, 0.9, 1.0)]
        self.assertEqual(ia_eventos.poner_animales(TAMBO, filas, ruta=self.ruta), 2)

    # ---- deshacerlo
    def test_se_deshace_solo_lo_que_puso_el_cruce_dentro_de_las_horas(self):
        self.cargar(self.sin_vaca(id="f1", momento=hace(hours=2)), self.sin_vaca(id="f2", momento=hace(days=2)),
                    self.evento(id="f3", animal=10, momento=hace(hours=2)))
        n = self.numeros()
        ia_eventos.poner_animales(TAMBO, [(n["f1"], 1, 11, 0.9, 1.0), (n["f2"], 2, 12, 0.9, 1.0)], ruta=self.ruta)
        deshechas = ia_eventos.sacar_identificaciones(TAMBO, "renguera", texto(days=1), AHORA.strftime(ia_eventos.FORMATO), ruta=self.ruta)
        self.assertEqual(deshechas, 1)
        self.assertEqual(self.anotado("f1"), (None, None, None, None, None))        # la de las últimas 24 h volvió a quedar sin vaca
        self.assertEqual(self.anotado("f2")[:2], (2, "delpro"))                      # la de hace dos días sigue
        self.assertEqual(self.anotado("f3"), (10, None, None, None, None))           # la del equipo, intacta

    def test_deshacer_en_otro_tambo_o_analisis_no_toca_nada(self):
        self.cargar(self.sin_vaca(id="g"))
        ia_eventos.poner_animales(TAMBO, [(self.numeros()["g"], 1, 11, 0.9, 1.0)], ruta=self.ruta)
        desde, hasta = texto(days=1), AHORA.strftime(ia_eventos.FORMATO)
        self.assertEqual(ia_eventos.sacar_identificaciones(OTRO, "renguera", desde, hasta, ruta=self.ruta), 0)
        self.assertEqual(ia_eventos.sacar_identificaciones(TAMBO, "celo", desde, hasta, ruta=self.ruta), 0)
        self.assertEqual(self.anotado("g")[:2], (1, "delpro"))

    # ---- cuántas puso el cruce
    def test_se_cuentan_las_puestas_por_el_cruce_solo_entre_las_dos_horas_y_del_tambo_y_el_analisis_pedidos(self):
        self.cargar(self.sin_vaca(id="c1", momento=hace(hours=5)), self.sin_vaca(id="c2", momento=hace(hours=3)),
                    self.sin_vaca(id="c3", momento=hace(hours=1)), self.sin_vaca(id="c4", momento=hace(days=3)),
                    self.evento(id="c5", animal=10, momento=hace(hours=3)))
        n = self.numeros()
        ia_eventos.poner_animales(TAMBO, [(n["c1"], 1, 11, 0.9, 1.0), (n["c2"], 2, 12, 0.9, 1.0), (n["c3"], 3, 13, 0.9, 1.0),
                                          (n["c4"], 4, 14, 0.9, 1.0)], ruta=self.ruta)
        ahora = AHORA.strftime(ia_eventos.FORMATO)

        def cuantas(desde, hasta, tambo=TAMBO, analitica="renguera"):
            return ia_eventos.contar_identificaciones(tambo, analitica, desde, hasta, ruta=self.ruta)

        self.assertEqual(cuantas(texto(days=1), ahora), 3, "c1, c2 y c3: ni la de hace tres días ni la que mandó el equipo")
        self.assertEqual(cuantas(texto(hours=4), texto(hours=2)), 1, "solo c2: la de antes de «desde» y la de después de «hasta» no entran")
        self.assertEqual(cuantas(texto(days=1), texto(hours=2)), 2, "c1 y c2: la de después de «hasta» no entra")
        self.assertEqual(cuantas(texto(hours=4), ahora), 2, "c2 y c3: la de antes de «desde» no entra")
        self.assertEqual(cuantas(texto(hours=3), texto(hours=3)), 1, "las dos horas cuentan")
        self.assertEqual(cuantas(texto(days=1), ahora, OTRO), 0)
        self.assertEqual(cuantas(texto(days=1), ahora, analitica="celo"), 0)

    # ---- la lista de renguera
    def test_una_pasada_identificada_por_el_cruce_entra_a_la_lista_de_vacas_y_se_cuenta_aparte(self):
        self.cargar(self.sin_vaca(id="h1", valor=4.0, momento=hace(hours=3)), self.sin_vaca(id="h2", valor=4.0, momento=hace(hours=2)),
                    self.sin_vaca(id="h3", valor=2.0, momento=hace(hours=1)))
        antes = self.renguera()
        self.assertEqual((antes["sin_identificar"], antes["vacas_medidas"], antes["identificadas_delpro"]), (3, 0, 0))
        n = self.numeros()
        ia_eventos.poner_animales(TAMBO, [(n["h1"], 77, 1, 0.95, 1.0), (n["h2"], 77, 2, 0.95, 1.0)], ruta=self.ruta)
        despues = self.renguera()
        self.assertEqual((despues["sin_identificar"], despues["vacas_medidas"], despues["identificadas_delpro"]), (1, 1, 2))
        self.assertEqual([(v["vaca"], v["pasadas"], v["marcadas"]) for v in despues["a_revisar"]], [(77, 2, 2)])

    def test_lo_que_mando_el_equipo_no_cuenta_como_identificado_por_delpro(self):
        self.cargar(self.evento(id="i", animal=10))
        self.assertEqual(self.renguera()["identificadas_delpro"], 0)

    # ---- cuántas pasadas hay y de dónde sale el número de cada una
    def contar(self, tambo=TAMBO, analitica="renguera", dias=1):
        return ia_eventos.contar_pasadas(tambo, analitica, texto(days=dias), ruta=self.ruta)

    def test_sin_nada_guardado_todo_da_cero(self):
        self.assertEqual(self.contar(), {"total": 0, "del_equipo": 0, "por_delpro": 0, "sin_numero": 0})

    def test_se_cuentan_las_pasadas_segun_de_donde_sale_su_numero(self):
        self.cargar(self.sin_vaca(id="k1"), self.sin_vaca(id="k2"), self.sin_vaca(id="k3"),
                    self.evento(id="k4", animal=10), self.evento(id="k5", animal=11))
        ia_eventos.poner_animales(TAMBO, [(self.numeros()["k1"], 77, 1, 0.95, 1.0)], ruta=self.ruta)
        r = self.contar()
        self.assertEqual(r, {"total": 5, "del_equipo": 2, "por_delpro": 1, "sin_numero": 2})
        self.assertEqual(r["total"], r["del_equipo"] + r["por_delpro"] + r["sin_numero"])

    def test_lo_que_se_deshace_vuelve_a_contar_como_sin_numero(self):
        self.cargar(self.sin_vaca(id="l1"))
        ia_eventos.poner_animales(TAMBO, [(self.numeros()["l1"], 5, 1, 0.9, 1.0)], ruta=self.ruta)
        self.assertEqual(self.contar()["por_delpro"], 1)
        ia_eventos.sacar_identificaciones(TAMBO, "renguera", texto(days=1), AHORA.strftime(ia_eventos.FORMATO), ruta=self.ruta)
        self.assertEqual(self.contar(), {"total": 1, "del_equipo": 0, "por_delpro": 0, "sin_numero": 1})

    def test_solo_cuenta_desde_la_hora_pedida_y_del_tambo_y_el_analisis_pedidos(self):
        self.cargar(self.sin_vaca(id="m1", momento=hace(hours=2)), self.sin_vaca(id="m2", momento=hace(days=3)))
        self.cargar(self.sin_vaca(id="m3", momento=hace(hours=2)), tambo=OTRO)
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        with con:
            con.execute("INSERT INTO eventos (tambo, id_origen, analitica, momento, valor, recibido) VALUES (?, 'celo-1', 'celo', ?, 1, ?)",
                        (TAMBO, texto(hours=2), texto(hours=2)))
        self.assertEqual(self.contar()["total"], 1, "la de hace tres días, la de otro tambo y la de otro análisis no entran")
        self.assertEqual(self.contar(dias=5)["total"], 2)
        self.assertEqual(self.contar(OTRO)["total"], 1)
        self.assertEqual(self.contar(analitica="celo")["total"], 1)

    # ---- la base de antes
    def test_una_base_creada_antes_de_estas_columnas_las_recibe_sin_perder_nada(self):
        con = sqlite3.connect(self.ruta)
        con.executescript("""
            CREATE TABLE eventos (n INTEGER PRIMARY KEY AUTOINCREMENT, tambo TEXT NOT NULL, id_origen TEXT NOT NULL,
                analitica TEXT NOT NULL, momento TEXT NOT NULL, animal INTEGER, valor REAL NOT NULL, confianza REAL,
                camara TEXT, clip TEXT, datos TEXT, recibido TEXT NOT NULL, UNIQUE (tambo, id_origen));
            INSERT INTO eventos (tambo, id_origen, analitica, momento, animal, valor, recibido)
                VALUES ('ponderosa', 'vieja', 'renguera', '2026-12-12 10:00:00', NULL, 3.5, '2026-12-12 10:00:05');
        """)
        con.commit()
        con.close()
        self.assertEqual([m for _, m in self.sin_numero()], ["2026-12-12 10:00:00"])           # abrirla la migra
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        columnas = {fila[1] for fila in con.execute("PRAGMA table_info(eventos)")}
        self.assertLessEqual({"animal_por", "animal_ref", "animal_prob", "animal_desfase"}, columnas)
        self.assertEqual(self.anotado("vieja"), (None, None, None, None, None))
        self.cargar(self.sin_vaca(id="nueva"))                                                # y sigue recibiendo
        self.assertEqual(self.recibir(self.pedido(self.evento(id="otra")))["recibidos"], 1)
        ia_eventos.poner_animales(TAMBO, [(self.numeros()["vieja"], 8, 1, 0.9, 0.0)], ruta=self.ruta)
        self.assertEqual(self.anotado("vieja")[:2], (8, "delpro"))

    def test_abrir_la_base_dos_veces_no_falla(self):
        self.cargar(self.sin_vaca(id="j"))
        self.sin_numero()
        self.sin_numero()
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        nombres = [fila[1] for fila in con.execute("PRAGMA table_info(eventos)")]
        self.assertEqual(len(nombres), len(set(nombres)))

    # ---- lo que salió la última vez
    def test_el_resumen_se_guarda_y_se_lee_y_el_nuevo_reemplaza_al_viejo(self):
        self.assertIsNone(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta))
        ia_eventos.guardar_resumen_identificacion(TAMBO, "renguera", {"identificadas": 5, "texto": "ñandú"}, AHORA, ruta=self.ruta)
        self.assertEqual(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta), {"identificadas": 5, "texto": "ñandú"})
        ia_eventos.guardar_resumen_identificacion(TAMBO, "renguera", {"identificadas": 9}, AHORA, ruta=self.ruta)
        self.assertEqual(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta), {"identificadas": 9})

    def test_el_resumen_es_de_cada_tambo_y_de_cada_analisis(self):
        ia_eventos.guardar_resumen_identificacion(TAMBO, "renguera", {"identificadas": 5}, AHORA, ruta=self.ruta)
        self.assertIsNone(ia_eventos.resumen_identificacion(OTRO, "renguera", ruta=self.ruta))
        self.assertIsNone(ia_eventos.resumen_identificacion(TAMBO, "celo", ruta=self.ruta))

    def test_un_resumen_ilegible_se_toma_como_que_no_hay(self):
        ia_eventos.guardar_resumen_identificacion(TAMBO, "renguera", {"a": 1}, AHORA, ruta=self.ruta)
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        with con:
            con.execute("UPDATE identificaciones SET resumen = '{no es json'")
        self.assertIsNone(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta))


class LaEvolucionDeRenguera(Base):
    """Pasadas y vacas por clase en cada día, semana o mes (el gráfico de evolución de Problemas podales)."""

    def evolucion(self, desde, hasta, agrupar="dia", tambo=TAMBO):
        return ia_eventos.evolucion_renguera(tambo, desde, hasta, agrupar, ahora=AHORA, ruta=self.ruta)

    def cargar(self, *eventos, tambo=TAMBO):
        self.recibir(self.pedido(*eventos), tambo=tambo)

    def momento(self, dia, hora="10:00:00"):
        return f"{dia.isoformat()}T{hora}"

    def test_los_dias_sin_pasadas_salen_en_cero_y_el_rango_incluye_los_dos_extremos(self):
        d = AHORA.date()
        r = self.evolucion(d - datetime.timedelta(days=2), d)
        self.assertEqual([p["inicio"] for p in r["periodos"]], [(d - datetime.timedelta(days=i)).isoformat() for i in (2, 1, 0)])
        self.assertEqual([p["pasadas"] for p in r["periodos"]], [0, 0, 0])
        self.assertEqual((r["total"]["pasadas"], r["total"]["puntaje_promedio"]), (0, None))

    def test_las_pasadas_se_cuentan_por_clase_y_las_vacas_por_su_peor_pasada(self):
        d = AHORA.date() - datetime.timedelta(days=1)
        self.cargar(self.evento(animal=1, valor=1.2, momento=self.momento(d, "08:00:00")),
                    self.evento(animal=1, valor=3.6, momento=self.momento(d, "09:00:00")),      # la vaca 1 queda en la clase 4
                    self.evento(animal=2, valor=2.0, momento=self.momento(d, "10:00:00")),
                    self.evento(animal=None, valor=5.0, momento=self.momento(d, "11:00:00")))    # sin vaca: pasada sí, vaca no
        p = self.evolucion(d, d)["periodos"][0]
        self.assertEqual((p["pasadas"], p["vacas"], p["puntaje_promedio"]), (4, 2, 2.95))
        self.assertEqual(p["pasadas_por_clase"], [1, 1, 0, 1, 1])
        self.assertEqual(p["vacas_por_clase"], [0, 1, 0, 1, 0])

    def test_por_semana_empieza_el_lunes_y_por_mes_el_dia_uno(self):
        lunes = datetime.date(2026, 11, 30)                       # un lunes
        self.cargar(self.evento(animal=1, valor=2, momento=self.momento(lunes - datetime.timedelta(days=1))),   # domingo 29/11: semana anterior
                    self.evento(animal=1, valor=2, momento=self.momento(lunes)),
                    self.evento(animal=1, valor=4, momento=self.momento(lunes + datetime.timedelta(days=6))))
        semanas = self.evolucion(lunes - datetime.timedelta(days=1), lunes + datetime.timedelta(days=6), "semana")["periodos"]
        self.assertEqual([(p["inicio"], p["pasadas"]) for p in semanas], [("2026-11-23", 1), ("2026-11-30", 2)])
        meses = self.evolucion(lunes - datetime.timedelta(days=1), lunes + datetime.timedelta(days=6), "mes")["periodos"]
        self.assertEqual([(p["inicio"], p["pasadas"]) for p in meses], [("2026-11-01", 2), ("2026-12-01", 1)])

    def test_el_total_cuenta_cada_vaca_una_vez_en_su_peor_clase(self):
        d = AHORA.date() - datetime.timedelta(days=3)
        self.cargar(self.evento(animal=1, valor=2, momento=self.momento(d)),
                    self.evento(animal=1, valor=5, momento=self.momento(d + datetime.timedelta(days=1))))
        r = self.evolucion(d, d + datetime.timedelta(days=1))
        self.assertEqual([p["vacas_por_clase"] for p in r["periodos"]], [[0, 1, 0, 0, 0], [0, 0, 0, 0, 1]])
        self.assertEqual((r["total"]["vacas"], r["total"]["vacas_por_clase"]), (1, [0, 0, 0, 0, 1]))

    def test_cada_tambo_y_solo_renguera(self):
        d = AHORA.date()
        self.cargar(self.evento(animal=1, valor=3, momento=self.momento(d)), tambo=OTRO)
        self.assertEqual(self.evolucion(d, d)["total"]["pasadas"], 0)

    def test_rangos_y_agrupaciones_que_no_valen(self):
        d = AHORA.date()
        with self.assertRaises(ValueError):
            self.evolucion(d, d, "año")
        with self.assertRaises(ValueError):
            self.evolucion(d, d - datetime.timedelta(days=1))
        with self.assertRaises(ValueError):
            self.evolucion(d - datetime.timedelta(days=ia_eventos.EVOLUCION_DIAS_MAX), d)
        self.assertEqual(len(self.evolucion(d - datetime.timedelta(days=ia_eventos.EVOLUCION_DIAS_MAX - 1), d)["periodos"]), ia_eventos.EVOLUCION_DIAS_MAX)


class ElScoreCorporalSinPuntaje(Base):
    """Etapa 1 del score corporal: la Jetson manda solo la foto de la pasada. Se guarda con `SIN_PUNTAJE` y no cuenta como puntaje."""

    def foto(self, **campos):
        e = self.evento(analitica="score_corporal", clip="2026-12-13/071203-ab12.jpg", datos={"captura": True}, **campos)
        e.pop("valor", None)
        return e

    def test_sin_valor_se_guarda_como_sin_puntaje(self):
        r = self.recibir(self.pedido(self.foto(animal=None)), habilitadas=("score_corporal",))
        self.assertEqual(r["recibidos"], 1, r)
        fila = self.filas()[0]
        self.assertEqual((fila[1], fila[3], fila[4], fila[7]), ("score_corporal", None, ia_eventos.SIN_PUNTAJE, "2026-12-13/071203-ab12.jpg"))

    def test_con_valor_va_de_1_a_5(self):
        ok = self.recibir(self.pedido(self.evento(analitica="score_corporal", valor=3.25)), habilitadas=("score_corporal",))
        self.assertEqual(ok["recibidos"], 1)
        for malo in (0, 5.5, -1, "x", True):
            with self.subTest(valor=malo):
                r = self.recibir(self.pedido(self.evento(analitica="score_corporal", valor=malo)), habilitadas=("score_corporal",))
                self.assertEqual((r["recibidos"], len(r["rechazados"])), (0, 1))

    def test_la_renguera_sigue_exigiendo_el_valor(self):
        e = self.evento()
        e.pop("valor")
        r = self.recibir(self.pedido(e))
        self.assertEqual((r["recibidos"], len(r["rechazados"])), (0, 1))

    def test_apagado_se_rechaza(self):
        r = self.recibir(self.pedido(self.foto()), habilitadas=("renguera",))
        self.assertEqual((r["recibidos"], len(r["rechazados"])), (0, 1))

    def test_pasadas_de_lista_las_de_ese_analisis_y_no_las_de_otro_tambo(self):
        self.recibir(self.pedido(self.foto(), self.evento()), habilitadas=("score_corporal", "renguera"))
        self.recibir(self.pedido(self.foto()), tambo=OTRO, habilitadas=("score_corporal",))
        filas, truncado = ia_eventos.pasadas_de(TAMBO, "score_corporal", hace(days=1), ruta=self.ruta)
        self.assertEqual((len(filas), truncado), (1, False))
        self.assertEqual((filas[0]["valor"], filas[0]["clip"]), (0.0, "2026-12-13/071203-ab12.jpg"))


if __name__ == "__main__":
    unittest.main()
