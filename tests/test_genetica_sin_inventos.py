"""Los toros inventados para probar no se usan nunca, y la planilla real de padres del rodeo se lee."""
import os
import tempfile
import unittest

import openpyxl

import configuracion_tambo
import genetica

RASGOS = ["Cel. Somaticas", "Mastitis", "Health Index", "Vida Productiva"]


class Planillas(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def planilla(self, nombre, *filas):
        libro = openpyxl.Workbook()
        for f in filas:
            libro.active.append(f)
        ruta = os.path.join(self.dir, nombre)
        libro.save(ruta)
        return ruta

    def test_la_planilla_inventada_no_se_busca(self):
        self.planilla("Padres_del_rodeo_SIMULADO.xlsx", ["Nombre"], ["Uno"])
        real = self.planilla("Toros.xlsx", ["Nombre"], ["Dos"])
        self.assertEqual(configuracion_tambo._resolver(self.dir, configuracion_tambo.ARCHIVOS_TOROS, self.dir), [real])
        self.assertFalse([r for r in genetica.RUTAS if "SIMULADO" in r])

    def test_una_fila_inventada_se_saltea_en_cualquier_archivo(self):
        ruta = self.planilla("otra.xlsx", ["aviso"], ["Simulado", "Nombre", *RASGOS], ["SI", "Falso", 2.6, 2, 6, 3], ["Sí", "Falso2", 2.6, 2, 6, 3],
                             ["", "Real", 2.8, 1, 5, 2])
        self.assertIsNone(genetica.de_toro("Falso", [ruta]))
        self.assertIsNone(genetica.de_toro("Falso2", [ruta]))
        self.assertIsNotNone(genetica.de_toro("Real", [ruta])["riesgo"])
        self.assertEqual(genetica.resumen([ruta])["toros"], 1)

    def test_la_planilla_de_padres_se_lee_y_lo_vacio_no_tapa_otro_catalogo(self):
        toros = self.planilla("Toros.xlsx", ["Naab Code", "Nombre", *RASGOS], ["014HO1", "Mashak", 2.6, 2, 6, 3])
        padres = self.planilla("Padres_del_rodeo.xlsx", ["texto de ayuda"], ["Padre (FatherId)", "Hijas", *RASGOS],
                               ["Roadster", 700, 2.9, 1, 4, 2], ["Mashak", 5], ["Catfish", 500])
        rutas = [toros, padres]
        self.assertEqual(genetica.de_toro("roadster", rutas)["rasgos"]["scs"], 2.9)
        self.assertEqual(genetica.de_toro("Mashak", rutas)["naab"], "014HO1")
        self.assertIsNone(genetica.de_toro("Catfish", rutas))


if __name__ == "__main__":
    unittest.main()
