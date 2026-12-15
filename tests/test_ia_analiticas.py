"""⚙ Configuración › 🧠 IA: qué análisis tiene encendidos cada tambo, sus parámetros y la clave del equipo de visión.

Sin red ni base: el archivo va a una carpeta temporal.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_analiticas -v
"""
import json
import os
import tempfile
import unittest

import ia_analiticas
from ia_analiticas import ArchivoDanado, ConfigError

TAMBO, OTRO = "ponderosa", "lamartina_local"


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "ia_config.json")

    def guardar(self, cambios, tambo=TAMBO):
        return ia_analiticas.guardar(tambo, cambios, self.ruta)

    def leer(self, tambo=TAMBO):
        return ia_analiticas.leer(tambo, self.ruta)

    def archivo(self):
        with open(self.ruta, encoding="utf-8") as f:
            return json.load(f)

    def romper(self, texto="{esto no es json"):
        with open(self.ruta, "w", encoding="utf-8") as f:
            f.write(texto)


class ElCatalogo(unittest.TestCase):
    def test_esta_en_el_orden_pedido(self):
        self.assertEqual(ia_analiticas.CLAVES, ("renguera", "celo", "mastitis", "score_corporal", "peso"))
        self.assertEqual([a["nombre"] for a in ia_analiticas.ANALITICAS],
                         ["Renguera", "Detección de celo", "Detección de mastitis", "Score corporal", "Pesaje"])

    def test_solo_la_renguera_y_el_score_corporal_estan_disponibles_por_ahora(self):
        self.assertEqual([a["clave"] for a in ia_analiticas.ANALITICAS if a["disponible"]], ["renguera", "score_corporal"])

    def test_el_catalogo_para_la_pantalla_trae_los_parametros_de_cada_uno(self):
        catalogo = ia_analiticas.catalogo()
        self.assertEqual([a["clave"] for a in catalogo], list(ia_analiticas.CLAVES))
        renguera = catalogo[0]
        self.assertEqual([p["clave"] for p in renguera["parametros"]],
                         ["score_alerta", "pasadas_minimas", "dias", "confianza_minima"])
        self.assertTrue(all({"nombre", "defecto", "minimo", "maximo", "entero"} <= set(p) for p in renguera["parametros"]))
        self.assertEqual(catalogo[1]["parametros"], [])

    def test_el_catalogo_no_se_cambia_desde_afuera(self):
        ia_analiticas.catalogo()[0]["parametros"][0]["defecto"] = 99
        self.assertEqual(ia_analiticas.PARAMETROS["renguera"][0]["defecto"], 3)


class SinNadaGuardado(Base):
    def test_todo_apagado_y_con_lo_de_fabrica(self):
        config, problema = self.leer()
        self.assertIsNone(problema)
        self.assertEqual(list(config["analiticas"]), list(ia_analiticas.CLAVES))
        self.assertFalse(any(a["habilitada"] for a in config["analiticas"].values()))
        self.assertEqual(config["analiticas"]["renguera"]["parametros"],
                         {"score_alerta": 3, "pasadas_minimas": 2, "dias": 7, "confianza_minima": 60})
        self.assertEqual(config["analiticas"]["renguera"]["personalizados"], [])
        self.assertEqual(config["equipo"], {"con_clave": False, "creada": None})
        self.assertEqual(ia_analiticas.habilitadas(TAMBO, self.ruta), set())

    def test_leer_no_crea_el_archivo(self):
        self.leer()
        self.assertFalse(os.path.exists(self.ruta))


class AlGuardar(Base):
    def test_enciende_la_renguera_y_se_acuerda(self):
        config = self.guardar({"renguera": {"habilitada": True}})
        self.assertTrue(config["analiticas"]["renguera"]["habilitada"])
        self.assertTrue(self.leer()[0]["analiticas"]["renguera"]["habilitada"])
        self.assertEqual(ia_analiticas.habilitadas(TAMBO, self.ruta), {"renguera"})
        self.assertTrue(ia_analiticas.habilitada(TAMBO, "renguera", self.ruta))
        self.assertFalse(ia_analiticas.habilitada(TAMBO, "celo", self.ruta))

    def test_se_puede_apagar_de_nuevo(self):
        self.guardar({"renguera": {"habilitada": True}})
        self.guardar({"renguera": {"habilitada": False}})
        self.assertEqual(ia_analiticas.habilitadas(TAMBO, self.ruta), set())

    def test_cada_tambo_tiene_lo_suyo(self):
        self.guardar({"renguera": {"habilitada": True, "parametros": {"dias": 14}}})
        self.assertEqual(self.leer(OTRO)[0]["analiticas"]["renguera"]["habilitada"], False)
        self.assertEqual(self.leer(OTRO)[0]["analiticas"]["renguera"]["parametros"]["dias"], 7)
        self.guardar({"renguera": {"habilitada": True}}, tambo=OTRO)
        self.assertEqual(self.leer()[0]["analiticas"]["renguera"]["parametros"]["dias"], 14)
        self.assertEqual(set(self.archivo()), {TAMBO, OTRO})

    def test_los_que_todavia_no_estan_disponibles_no_se_pueden_encender(self):
        for clave in ("celo", "mastitis", "peso"):
            with self.subTest(clave=clave):
                with self.assertRaisesRegex(ConfigError, "todavía no está disponible"):
                    self.guardar({clave: {"habilitada": True}})
        self.assertFalse(os.path.exists(self.ruta))

    def test_apagar_uno_no_disponible_no_es_un_error(self):
        self.guardar({"celo": {"habilitada": False}})
        self.assertEqual(ia_analiticas.habilitadas(TAMBO, self.ruta), set())

    def test_un_encendido_viejo_de_uno_no_disponible_en_el_archivo_no_cuenta(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({TAMBO: {"analiticas": {"celo": {"habilitada": True}, "renguera": {"habilitada": True}}}}, f)
        self.assertEqual(ia_analiticas.habilitadas(TAMBO, self.ruta), {"renguera"})

    def test_lo_que_no_existe_se_rechaza(self):
        for malo in ({"vuelo": {"habilitada": True}}, {"renguera": {"otro": 1}}, {"renguera": 5}, [], None, "renguera"):
            with self.subTest(malo=malo), self.assertRaises(ConfigError):
                self.guardar(malo)

    def test_encendido_tiene_que_ser_si_o_no(self):
        for malo in (1, "si", None, "true"):
            with self.subTest(malo=malo), self.assertRaisesRegex(ConfigError, "encendido o apagado"):
                self.guardar({"renguera": {"habilitada": malo}})

    def test_un_guardado_que_falla_no_toca_el_archivo(self):
        self.guardar({"renguera": {"habilitada": True}})
        antes = self.archivo()
        with self.assertRaises(ConfigError):
            self.guardar({"renguera": {"habilitada": True, "parametros": {"dias": 999}}})
        self.assertEqual(self.archivo(), antes)

    def test_deja_la_copia_anterior(self):
        self.guardar({"renguera": {"habilitada": True}})
        self.guardar({"renguera": {"habilitada": False}})
        base, ext = os.path.splitext(self.ruta)
        with open(f"{base}.anterior{ext}", encoding="utf-8") as f:
            self.assertTrue(json.load(f)[TAMBO]["analiticas"]["renguera"]["habilitada"])


class LosParametros(Base):
    def parametros(self, tambo=TAMBO):
        return ia_analiticas.parametros(tambo, "renguera", self.ruta)

    def test_se_guarda_solo_lo_que_se_cambio_y_lo_vacio_vuelve_a_fabrica(self):
        self.guardar({"renguera": {"parametros": {"score_alerta": "3,5", "pasadas_minimas": "", "dias": None}}})
        self.assertEqual(self.parametros(), {"score_alerta": 3.5, "pasadas_minimas": 2, "dias": 7, "confianza_minima": 60})
        self.assertEqual(self.archivo()[TAMBO]["analiticas"]["renguera"]["parametros"], {"score_alerta": 3.5})
        self.assertEqual(self.leer()[0]["analiticas"]["renguera"]["personalizados"], ["score_alerta"])

    def test_acepta_coma_punto_numeros_y_espacios(self):
        self.guardar({"renguera": {"parametros": {"score_alerta": " 2.5 ", "dias": 14, "pasadas_minimas": "3,0"}}})
        self.assertEqual(self.parametros()["score_alerta"], 2.5)
        self.assertEqual(self.parametros()["dias"], 14)
        self.assertEqual(self.parametros()["pasadas_minimas"], 3)

    def test_cambiar_los_parametros_no_enciende_ni_apaga(self):
        self.guardar({"renguera": {"habilitada": True}})
        self.guardar({"renguera": {"parametros": {"dias": 10}}})
        self.assertTrue(ia_analiticas.habilitada(TAMBO, "renguera", self.ruta))
        self.guardar({"renguera": {"habilitada": False}})
        self.assertEqual(self.parametros()["dias"], 10)

    def test_los_parametros_se_reemplazan_enteros(self):
        self.guardar({"renguera": {"parametros": {"dias": 10, "score_alerta": 4}}})
        self.guardar({"renguera": {"parametros": {"dias": 12}}})
        self.assertEqual(self.parametros(), {"score_alerta": 3, "pasadas_minimas": 2, "dias": 12, "confianza_minima": 60})

    def test_vaciarlos_todos_borra_la_clave_del_archivo(self):
        self.guardar({"renguera": {"parametros": {"dias": 10}}})
        self.guardar({"renguera": {"parametros": {"dias": ""}}})
        self.assertNotIn("parametros", self.archivo()[TAMBO]["analiticas"]["renguera"])

    def test_los_limites(self):
        casos = {"score_alerta": (1, 5), "pasadas_minimas": (1, 50), "dias": (1, 60), "confianza_minima": (0, 100)}
        for clave, (desde, hasta) in casos.items():
            for ok in (desde, hasta):
                with self.subTest(clave=clave, ok=ok):
                    self.guardar({"renguera": {"parametros": {clave: ok}}})
                    self.assertEqual(self.parametros()[clave], ok)
            for mal in (desde - 1, hasta + 1):
                with self.subTest(clave=clave, mal=mal), self.assertRaisesRegex(ConfigError, f"va de {desde} a {hasta}"):
                    self.guardar({"renguera": {"parametros": {clave: mal}}})

    def test_los_enteros_no_llevan_decimales(self):
        for clave in ("pasadas_minimas", "dias", "confianza_minima"):
            with self.subTest(clave=clave), self.assertRaisesRegex(ConfigError, "sin decimales"):
                self.guardar({"renguera": {"parametros": {clave: "2,5"}}})

    def test_lo_que_no_es_un_numero_se_rechaza(self):
        for malo in ("abc", True, [], {}, float("nan"), float("inf"), "1e999", "--3"):
            with self.subTest(malo=malo), self.assertRaises(ConfigError):
                self.guardar({"renguera": {"parametros": {"dias": malo}}})

    def test_un_parametro_que_no_existe_se_rechaza(self):
        with self.assertRaisesRegex(ConfigError, "no existe"):
            self.guardar({"renguera": {"parametros": {"inventado": 1}}})
        with self.assertRaisesRegex(ConfigError, "no existe"):
            self.guardar({"celo": {"parametros": {"dias": 1}}})
        with self.assertRaises(ConfigError):
            self.guardar({"renguera": {"parametros": [1]}})

    def test_un_cambio_de_fabrica_llega_a_quien_no_toco_nada(self):
        self.guardar({"renguera": {"habilitada": True}})
        original = ia_analiticas.PARAMETROS["renguera"][2]["defecto"]
        try:
            ia_analiticas.PARAMETROS["renguera"][2]["defecto"] = 14
            self.assertEqual(self.parametros()["dias"], 14)
        finally:
            ia_analiticas.PARAMETROS["renguera"][2]["defecto"] = original


class UnArchivoDanado(Base):
    def test_no_se_pisa_y_se_muestra_todo_apagado(self):
        self.romper()
        config, problema = self.leer()
        self.assertIn("ia_config.json", problema)
        self.assertFalse(any(a["habilitada"] for a in config["analiticas"].values()))
        with self.assertRaises(ArchivoDanado):
            self.guardar({"renguera": {"habilitada": True}})
        with open(self.ruta, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{esto no es json")

    def test_con_la_forma_equivocada(self):
        for texto in ("[1, 2]", "5", json.dumps({TAMBO: [1]}), json.dumps({TAMBO: {"analiticas": 3}}),
                      json.dumps({TAMBO: {"analiticas": {"renguera": {"parametros": {"dias": 999}}}}})):
            with self.subTest(texto=texto):
                self.romper(texto)
                self.assertIsNotNone(self.leer()[1])
                with self.assertRaises(ArchivoDanado):
                    self.guardar({"renguera": {"habilitada": True}})

    def test_lo_de_otro_tambo_roto_no_rompe_a_este(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({OTRO: [1]}, f)
        self.assertIsNone(self.leer()[1])
        self.guardar({"renguera": {"habilitada": True}})
        self.assertEqual(self.archivo()[OTRO], [1])        # lo ajeno queda como estaba

    def test_la_clave_no_sirve_con_el_archivo_roto(self):
        clave = ia_analiticas.clave_nueva(TAMBO, self.ruta)
        self.assertTrue(ia_analiticas.clave_valida(TAMBO, clave, self.ruta))
        self.romper()
        self.assertFalse(ia_analiticas.clave_valida(TAMBO, clave, self.ruta))
        with self.assertRaises(ArchivoDanado):
            ia_analiticas.clave_nueva(TAMBO, self.ruta)


class LaClaveDelEquipo(Base):
    def test_se_genera_y_sirve(self):
        clave = ia_analiticas.clave_nueva(TAMBO, self.ruta)
        self.assertGreaterEqual(len(clave), 40)
        self.assertTrue(ia_analiticas.clave_valida(TAMBO, clave, self.ruta))
        self.assertTrue(self.leer()[0]["equipo"]["con_clave"])
        self.assertTrue(self.leer()[0]["equipo"]["creada"])

    def test_no_queda_escrita_en_ningun_archivo(self):
        clave = ia_analiticas.clave_nueva(TAMBO, self.ruta)
        self.guardar({"renguera": {"habilitada": True}})       # y tampoco en la copia anterior
        for nombre in os.listdir(os.path.dirname(self.ruta)):
            with open(os.path.join(os.path.dirname(self.ruta), nombre), encoding="utf-8") as f:
                self.assertNotIn(clave, f.read())
        self.assertEqual(len(self.archivo()[TAMBO]["equipo"]["token_hash"]), 64)

    def test_la_pantalla_nunca_recibe_el_hash(self):
        ia_analiticas.clave_nueva(TAMBO, self.ruta)
        self.assertEqual(set(self.leer()[0]["equipo"]), {"con_clave", "creada"})

    def test_una_clave_nueva_deja_sin_efecto_a_la_anterior(self):
        vieja = ia_analiticas.clave_nueva(TAMBO, self.ruta)
        nueva = ia_analiticas.clave_nueva(TAMBO, self.ruta)
        self.assertNotEqual(vieja, nueva)
        self.assertFalse(ia_analiticas.clave_valida(TAMBO, vieja, self.ruta))
        self.assertTrue(ia_analiticas.clave_valida(TAMBO, nueva, self.ruta))

    def test_es_de_cada_tambo(self):
        clave = ia_analiticas.clave_nueva(TAMBO, self.ruta)
        self.assertFalse(ia_analiticas.clave_valida(OTRO, clave, self.ruta))
        otra = ia_analiticas.clave_nueva(OTRO, self.ruta)
        self.assertTrue(ia_analiticas.clave_valida(TAMBO, clave, self.ruta))
        self.assertTrue(ia_analiticas.clave_valida(OTRO, otra, self.ruta))
        self.assertFalse(ia_analiticas.clave_valida(TAMBO, otra, self.ruta))

    def test_no_sirve_ni_vacia_ni_sin_ser_texto_ni_si_el_tambo_no_tiene(self):
        self.assertFalse(ia_analiticas.clave_valida(TAMBO, "", self.ruta))
        self.assertFalse(ia_analiticas.clave_valida(TAMBO, "cualquiera", self.ruta))
        ia_analiticas.clave_nueva(TAMBO, self.ruta)
        for malo in ("", " ", None, 5, b"x", ["a"]):
            with self.subTest(malo=malo):
                self.assertFalse(ia_analiticas.clave_valida(TAMBO, malo, self.ruta))
        self.assertFalse(ia_analiticas.clave_valida(OTRO, "", self.ruta))

    def test_guardar_los_analisis_no_toca_la_clave(self):
        clave = ia_analiticas.clave_nueva(TAMBO, self.ruta)
        self.guardar({"renguera": {"habilitada": True, "parametros": {"dias": 9}}})
        self.assertTrue(ia_analiticas.clave_valida(TAMBO, clave, self.ruta))

    def test_generar_la_clave_no_toca_los_analisis(self):
        self.guardar({"renguera": {"habilitada": True, "parametros": {"dias": 9}}})
        ia_analiticas.clave_nueva(TAMBO, self.ruta)
        self.assertEqual(self.parametros_de_renguera()["dias"], 9)
        self.assertTrue(ia_analiticas.habilitada(TAMBO, "renguera", self.ruta))

    def parametros_de_renguera(self):
        return ia_analiticas.parametros(TAMBO, "renguera", self.ruta)

    def test_un_hash_mal_formado_en_el_archivo_lo_deja_como_danado(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({TAMBO: {"equipo": {"token_hash": "no-es-un-hash", "creada": "2026-12-13T10:00:00"}}}, f)
        self.assertIsNotNone(self.leer()[1])


if __name__ == "__main__":
    unittest.main()
