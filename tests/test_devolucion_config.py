"""devolucion_config.py: la configuración de la «Devolución semanal» (turnos, sectores, nombres y objetivos)."""
import json
import os
import tempfile
import unittest

import devolucion_config as dc

AQUI = os.path.dirname(os.path.abspath(__file__))


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "devolucion_config.json")

    def leer(self, tambo="lamartina_local"):
        return dc.leer(tambo, ruta=self.ruta)


class Defectos(Base):
    def test_sin_archivo_solo_la_martina_trae_objetivos(self):
        cfg, problema = self.leer("lamartina_local")
        self.assertIsNone(problema)
        self.assertEqual((cfg["dia_arranca"], cfg["sectores"]), ("06:00", 3))
        self.assertEqual(cfg["objetivos"]["vacas_h_verde"], 198)
        self.assertEqual(cfg["objetivos"]["vacas_h_rojo"], 190)
        self.assertEqual(cfg["objetivos"]["brete_verde_s"], 1080)
        self.assertEqual(cfg["objetivos"]["brete_rojo_s"], 1320)
        self.assertEqual([cfg["objetivos"][k] for k in ("completo_s", "salida_s", "retiro_s", "ingreso_s",
                                                         "primera_s", "colocacion_s", "ordene_s")],
                         [1020, 180, 780, 120, 210, 120, 570])
        self.assertEqual((cfg["objetivos"]["pct_rapidos"], cfg["objetivos"]["pct_lentos"]), (60, 5))
        self.assertIsNone(cfg["objetivos"]["vuelta_s"])
        otro, _ = self.leer("ponderosa")
        self.assertEqual((otro["dia_arranca"], otro["sectores"]), ("00:00", 0))
        self.assertTrue(all(v is None for v in otro["objetivos"].values()))
        self.assertEqual((otro["turnos"], otro["reemplazos"], otro["imprevistos"]), ({}, {}, {}))
        self.assertFalse(os.path.exists(self.ruta))           # leer no escribe nada


class Guardar(Base):
    def test_guardar_y_leer_por_tambo_deja_anterior(self):
        dc.guardar("lamartina_local", {"turnos": {"1": {"nombre": " Turno de la mañana ", "sectores": ["Persona uno", ""]}}},
                   ruta=self.ruta)
        dc.guardar("ponderosa", {"sectores": 2, "objetivos": {"vacas_h_verde": 400}}, ruta=self.ruta)
        martina, problema = self.leer("lamartina_local")
        self.assertIsNone(problema)
        self.assertEqual(martina["turnos"]["1"], {"nombre": "Turno de la mañana", "sectores": ["Persona uno", ""]})
        self.assertEqual(martina["sectores"], 3)              # lo que no se mandó queda como estaba
        self.assertEqual(martina["objetivos"]["vacas_h_verde"], 198)
        ponderosa, _ = self.leer("ponderosa")
        self.assertEqual((ponderosa["sectores"], ponderosa["objetivos"]["vacas_h_verde"]), (2, 400))
        self.assertEqual(ponderosa["turnos"], {})             # cada tambo, lo suyo
        base, ext = os.path.splitext(self.ruta)
        with open(f"{base}.anterior{ext}", encoding="utf-8") as f:
            self.assertNotIn("ponderosa", json.load(f))       # la copia es la de antes del último cambio
        self.assertFalse(os.path.exists(self.ruta + ".tmp"))

    def test_objetivo_vacio_queda_vacio(self):
        dc.guardar("lamartina_local", {"objetivos": {"salida_s": "", "ingreso_s": None, "ordene_s": "600"}}, ruta=self.ruta)
        cfg, _ = self.leer()
        self.assertIsNone(cfg["objetivos"]["salida_s"])
        self.assertIsNone(cfg["objetivos"]["ingreso_s"])
        self.assertEqual(cfg["objetivos"]["ordene_s"], 600)
        self.assertEqual(cfg["objetivos"]["completo_s"], 1020)   # el que no se mandó no se toca

    def test_reemplazos_se_reemplazan_enteros_y_se_pueden_vaciar(self):
        dc.guardar("lamartina_local", {"reemplazos": {"2026-11-24|1|2": "Persona dos", "2026-11-25|1|2": ""}}, ruta=self.ruta)
        self.assertEqual(self.leer()[0]["reemplazos"], {"2026-11-24|1|2": "Persona dos"})   # el vacío no se guarda
        dc.guardar("lamartina_local", {"reemplazos": {}}, ruta=self.ruta)
        self.assertEqual(self.leer()[0]["reemplazos"], {})

    def test_valores_invalidos(self):
        malos = [
            {"dia_arranca": "25:00"}, {"dia_arranca": "6"}, {"sectores": 11}, {"sectores": -1}, {"sectores": "tres"},
            {"sectores": 2.5}, {"objetivos": {"salida_s": -1}}, {"objetivos": {"salida_s": "mucho"}},
            {"objetivos": {"otra_cosa": 1}}, {"objetivos": {"salida_s": float("nan")}},
            {"objetivos": {"pct_rapidos": 101}},
            {"objetivos": {"vacas_h_verde": 100, "vacas_h_rojo": 150}},
            {"objetivos": {"brete_verde_s": 1400}},           # quedaría por encima del rojo de arranque (1320)
            {"turnos": {"uno": {"nombre": "x"}}}, {"turnos": {"1": "x"}},
            {"turnos": {"1": {"nombre": "x" * 41}}}, {"turnos": {"1": {"sectores": ["x" * 41]}}},
            {"turnos": {"1": {"sectores": "x"}}}, {"turnos": {"1": {"sectores": [""] * 11}}},
            {"reemplazos": {"24/11|1|2": "x"}}, {"reemplazos": {"2026-13-01|1|2": "x"}},
            {"reemplazos": {"2026-11-24|1": "x"}}, {"reemplazos": []},
            {"imprevistos": {}},                              # las marcas van por su propio camino
            {"cualquiera": 1}, [], "x",
        ]
        for cambios in malos:
            with self.subTest(cambios=cambios), self.assertRaises(dc.ConfigError):
                dc.guardar("lamartina_local", cambios, ruta=self.ruta)
        self.assertFalse(os.path.exists(self.ruta))           # nada de lo inválido se escribió

    def test_texto_sin_caracteres_de_control(self):
        dc.guardar("lamartina_local", {"turnos": {"1": {"nombre": "Persona\n uno\t"}}}, ruta=self.ruta)
        self.assertEqual(self.leer()[0]["turnos"]["1"]["nombre"], "Persona uno")

    def test_archivo_danado_no_se_pisa(self):
        for contenido in ("{esto no es json", "[1, 2]", '{"lamartina_local": 5}',
                          '{"lamartina_local": {"sectores": 99}}'):
            with self.subTest(contenido=contenido):
                with open(self.ruta, "w", encoding="utf-8") as f:
                    f.write(contenido)
                cfg, problema = self.leer()
                self.assertIn("devolucion_config.json", problema)
                self.assertEqual(cfg["objetivos"]["vacas_h_verde"], 198)      # se muestra la de arranque, avisando
                for accion in (lambda: dc.guardar("lamartina_local", {"sectores": 2}, ruta=self.ruta),
                               lambda: dc.marcar_imprevisto("lamartina_local", "2026-11-24|1", True, ruta=self.ruta)):
                    with self.assertRaises(dc.ArchivoDanado):
                        accion()
                with open(self.ruta, encoding="utf-8") as f:
                    self.assertEqual(f.read(), contenido)

    def test_lo_danado_de_un_tambo_no_frena_a_los_otros_ni_se_pisa(self):
        with open(self.ruta, "w", encoding="utf-8") as f:
            f.write('{"ponderosa": {"sectores": 99}, "lamartina_local": {"sectores": 2}}')
        cfg, problema = self.leer("lamartina_local")
        self.assertEqual((cfg["sectores"], problema), (2, None))
        self.assertIsNotNone(self.leer("ponderosa")[1])
        dc.guardar("lamartina_local", {"sectores": 4}, ruta=self.ruta)
        with open(self.ruta, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["ponderosa"], {"sectores": 99})    # lo del otro tambo queda como estaba
        with self.assertRaises(dc.ArchivoDanado):
            dc.guardar("ponderosa", {"sectores": 2}, ruta=self.ruta)


class Imprevistos(Base):
    def test_marcar_y_sacar_imprevisto(self):
        dc.marcar_imprevisto("lamartina_local", "2026-11-29|1", True, " corte de luz ", ruta=self.ruta)
        self.assertEqual(self.leer()[0]["imprevistos"], {"2026-11-29|1": {"imprevisto": True, "nota": "corte de luz"}})
        dc.marcar_imprevisto("lamartina_local", "2026-11-29|1", False, ruta=self.ruta)
        self.assertEqual(self.leer()[0]["imprevistos"], {"2026-11-29|1": {"imprevisto": False, "nota": ""}})
        dc.marcar_imprevisto("lamartina_local", "2026-11-29|1", None, ruta=self.ruta)     # vuelve a automático
        self.assertEqual(self.leer()[0]["imprevistos"], {})

    def test_imprevisto_invalido(self):
        for turno, imprevisto, nota in (("x", True, ""), ("2026-11-29", True, ""), ("2026-11-29|1", "si", ""),
                                        ("2026-11-29|1", True, "x" * 201), ("2026-02-30|1", True, "")):
            with self.subTest(turno=turno, imprevisto=imprevisto), self.assertRaises(dc.ConfigError):
                dc.marcar_imprevisto("lamartina_local", turno, imprevisto, nota, ruta=self.ruta)
        self.assertFalse(os.path.exists(self.ruta))


class FueraDeGit(unittest.TestCase):
    def test_archivo_fuera_de_git(self):
        with open(os.path.join(AQUI, "..", ".gitignore"), encoding="utf-8") as f:
            ignorados = f.read().split()
        for nombre in ("devolucion_config.json", "devolucion_config.anterior.json", "devolucion_config.json.tmp"):
            self.assertIn(nombre, ignorados)
        self.assertEqual(os.path.basename(dc.RUTA), "devolucion_config.json")


if __name__ == "__main__":
    unittest.main()
