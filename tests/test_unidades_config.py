"""La configuración del análisis por unidad: pesos, tolerancias, mínimo de ordeños y si la espina comparte unidades."""
import json
import os
import tempfile
import unittest

import unidades
import unidades_config as config


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "unidades_config.json")

    def leer(self, tambo="uno", sala="rotativa"):
        return config.leer(tambo, sala, ruta=self.ruta)

    def guardar(self, cambios, tambo="uno", sala="rotativa"):
        return config.guardar(tambo, sala, cambios, ruta=self.ruta)


class Fabrica(Base):
    def test_sin_archivo_es_lo_de_fabrica_de_la_sala(self):
        cfg, problema = self.leer()
        self.assertIsNone(problema)
        self.assertEqual(cfg["pesos"], unidades.pesos_defecto("rotativa"))
        self.assertEqual(cfg["tolerancias"], unidades.tolerancias_defecto("rotativa"))
        self.assertEqual((cfg["min_ordenos"], cfg["compartidas"], cfg["guardado"]), (50, True, {}))
        self.assertNotIn("error_medidor", self.leer(sala="convencional")[0]["pesos"])


class CriteriosDeFalla(Base):
    """Lo de «Unidades con fallas» (⚙ Configuración › Ordeño en vivo): límites, corte de puntaje y días que se miran."""

    def test_de_fabrica(self):
        cfg, _ = self.leer()
        self.assertEqual((cfg["limites"]["deslizamientos"], cfg["limites"]["bloqueos"], cfg["limites"]["patadas"]), (15, 6, 0))
        self.assertEqual((cfg["puntaje_corte"], cfg["dias_vivo"]), (100, 2))
        self.assertNotIn("error_medidor", self.leer(sala="convencional")[0]["limites"])

    def test_se_guardan_y_un_cero_es_un_cero(self):
        self.guardar({"limites": {"deslizamientos": "7.5", "bloqueos": 0}, "puntaje_corte": 0, "dias_vivo": "7"})
        cfg, _ = self.leer()
        self.assertEqual((cfg["limites"]["deslizamientos"], cfg["limites"]["bloqueos"], cfg["puntaje_corte"],
                          cfg["dias_vivo"]), (7.5, 0, 0, 7))

    def test_un_vacio_vuelve_a_lo_de_fabrica(self):
        self.guardar({"limites": {"bloqueos": 20, "patadas": 5}, "puntaje_corte": 80, "dias_vivo": 7})
        self.guardar({"limites": {"bloqueos": "", "patadas": 5}, "puntaje_corte": "", "dias_vivo": None})
        cfg, _ = self.leer()
        self.assertEqual((cfg["limites"]["bloqueos"], cfg["limites"]["patadas"], cfg["puntaje_corte"], cfg["dias_vivo"]),
                         (6, 5, 100, 2))
        self.assertEqual(cfg["guardado"], {"limites": {"patadas": 5}})

    def test_no_acepta_lo_que_no_sirve(self):
        for cambios in ({"limites": {"inventado": 5}}, {"limites": {"bloqueos": 101}}, {"limites": {"bloqueos": -1}},
                        {"limites": {"bloqueos": "mucho"}}, {"limites": [5]}, {"puntaje_corte": 101},
                        {"puntaje_corte": -1}, {"puntaje_corte": 80.5}, {"dias_vivo": 1}, {"dias_vivo": 15},
                        {"dias_vivo": "dos"}):
            with self.subTest(cambios=cambios), self.assertRaises(config.ConfigError):
                self.guardar(cambios)
        self.assertFalse(os.path.exists(self.ruta))


class Guardar(Base):
    def test_lo_guardado_pisa_lo_de_fabrica_y_solo_en_ese_tambo(self):
        self.guardar({"pesos": {"bloqueos": "30"}, "tolerancias": {"bloqueos": 5.5}, "min_ordenos": 80,
                      "compartidas": False})
        cfg, _ = self.leer()
        self.assertEqual((cfg["pesos"]["bloqueos"], cfg["pesos"]["patadas"]), (30, 10))
        self.assertEqual((cfg["tolerancias"]["bloqueos"], cfg["min_ordenos"], cfg["compartidas"]), (5.5, 80, False))
        self.assertEqual(cfg["guardado"], {"pesos": {"bloqueos": 30}, "tolerancias": {"bloqueos": 5.5},
                                           "min_ordenos": 80, "compartidas": False})
        self.assertEqual(self.leer("otro")[0]["guardado"], {})

    def test_un_vacio_vuelve_a_lo_de_fabrica(self):
        self.guardar({"pesos": {"bloqueos": 30, "patadas": 0}, "min_ordenos": 80})
        self.guardar({"pesos": {"bloqueos": "", "patadas": 0}, "min_ordenos": None})
        cfg, _ = self.leer()
        self.assertEqual((cfg["pesos"]["bloqueos"], cfg["pesos"]["patadas"], cfg["min_ordenos"]), (20, 0, 50))
        self.assertEqual(cfg["guardado"], {"pesos": {"patadas": 0}})

    def test_lo_que_no_viene_no_se_toca(self):
        self.guardar({"pesos": {"bloqueos": 30}})
        self.guardar({"compartidas": False})
        self.assertEqual(self.leer()[0]["guardado"], {"pesos": {"bloqueos": 30}, "compartidas": False})

    def test_el_punto_de_los_miles_no_es_una_coma_decimal(self):
        for escrito, queda in (("1.000", 1000), ("10.000", 10000)):
            self.guardar({"min_ordenos": escrito})
            self.assertEqual(self.leer()[0]["min_ordenos"], queda)
        with self.assertRaises(config.ConfigError):
            self.guardar({"pesos": {"bloqueos": "1.000"}})
        self.guardar({"tolerancias": {"flujo_medio": "0.150"}})        # en una tolerancia el punto es decimal
        self.assertEqual(self.leer()[0]["tolerancias"]["flujo_medio"], 0.15)

    def test_no_acepta_lo_que_no_sirve(self):
        for cambios in ({"pesos": {"inventado": 5}}, {"pesos": {"bloqueos": 101}}, {"pesos": {"bloqueos": -1}},
                        {"pesos": {"bloqueos": 2.5}}, {"pesos": {"bloqueos": True}}, {"pesos": [1]},
                        {"tolerancias": {"bloqueos": 0}}, {"tolerancias": {"bloqueos": "mucho"}},
                        {"tolerancias": {"kg": 3}}, {"tolerancias": {"bloqueos": float("nan")}},
                        {"min_ordenos": 0}, {"min_ordenos": "abc"}, {"compartidas": "si"}, {"otra": 1}, [1]):
            with self.subTest(cambios=cambios), self.assertRaises(config.ConfigError):
                self.guardar(cambios)
        self.assertFalse(os.path.exists(self.ruta))


class Archivo(Base):
    def test_queda_la_copia_de_lo_anterior(self):
        self.guardar({"min_ordenos": 80})
        self.guardar({"min_ordenos": 90})
        with open(self.ruta.replace(".json", ".anterior.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["uno"], {"min_ordenos": 80})

    def test_un_archivo_roto_se_avisa_y_no_se_pisa(self):
        for roto in ("{no es json", "[1, 2]", json.dumps({"uno": {"pesos": {"bloqueos": 500}}})):
            with self.subTest(roto=roto):
                with open(self.ruta, "w", encoding="utf-8") as f:
                    f.write(roto)
                cfg, problema = self.leer()
                self.assertIsNotNone(problema)
                self.assertEqual(cfg["pesos"], unidades.pesos_defecto("rotativa"))
                with self.assertRaises(config.ArchivoDanado):
                    self.guardar({"min_ordenos": 80})
                with open(self.ruta, encoding="utf-8") as f:
                    self.assertEqual(f.read(), roto)


if __name__ == "__main__":
    unittest.main()
