"""Bitácora: solo un incidente queda abierto hasta que se marca resuelto (03/12/2026).

Una reparación o un mantenimiento cuentan algo que ya se hizo: no hay nada que cerrar.

Contra una base temporal. No importa `app`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_bitacora -v
"""
import datetime
import os
import tempfile
import unittest
from unittest import mock

import bitacora

HOY = datetime.date(2026, 12, 3)


def hace(dias):
    return (HOY - datetime.timedelta(days=dias)).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        # la bitácora deja conexiones para el recolector de basura: en Windows la carpeta puede tardar en soltarse
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        for parche in (mock.patch.object(bitacora, "_DB_PATH", os.path.join(carpeta.name, "bitacora.db")),
                       mock.patch.object(bitacora, "DIR_FOTOS", os.path.join(carpeta.name, "fotos"))):
            parche.start()
            self.addCleanup(parche.stop)
        self.n = 0

    def cargar(self, tipo, dias=0, puesto=21, tambo="t"):
        self.n += 1
        return bitacora.crear_registro(tambo, tipo, "Rotativa", puesto, f"{tipo} {self.n}", "pepe", hace(dias),
                                       f"o{self.n}")["id"]


class TestAbiertos(Base):
    def test_solo_los_incidentes_quedan_abiertos(self):
        incidente = self.cargar("incidente")
        self.cargar("reparacion")
        self.cargar("mantenimiento")
        self.assertEqual([r["id"] for r in bitacora.abiertos("t")], [incidente])

    def test_una_reparacion_no_cuenta_como_ya_reportado_en_el_puesto(self):
        self.cargar("mantenimiento", dias=3, puesto=21)
        self.cargar("reparacion", dias=2, puesto=22)
        self.cargar("incidente", dias=1, puesto=23)
        self.assertEqual(bitacora.abiertos_por_puesto("t"), {23: hace(1)})

    def test_abierto_vale_solo_para_un_incidente_sin_resolver(self):
        resuelto = self.cargar("incidente")
        self.assertTrue(bitacora.resolver(resuelto, "ana"))
        sin_resolver = self.cargar("incidente")
        reparacion = self.cargar("reparacion")
        estados = {r["id"]: r["abierto"] for r in bitacora.registros("t", hace(30), hace(0))}
        self.assertEqual(estados, {resuelto: False, sin_resolver: True, reparacion: False})


class TestResolver(Base):
    def test_un_incidente_se_resuelve_una_sola_vez(self):
        incidente = self.cargar("incidente")
        self.assertTrue(bitacora.resolver(incidente, "ana"))
        self.assertFalse(bitacora.resolver(incidente, "ana"))
        self.assertEqual(bitacora.abiertos("t"), [])

    def test_una_reparacion_o_un_mantenimiento_no_se_resuelven(self):
        for tipo in ("reparacion", "mantenimiento"):
            with self.subTest(tipo=tipo):
                registro = self.cargar(tipo)
                self.assertFalse(bitacora.resolver(registro, "ana"))
                guardado = [r for r in bitacora.registros("t", hace(30), hace(0)) if r["id"] == registro][0]
                self.assertIsNone(guardado["resuelto_en"])


class TestTrabajosRecientes(Base):
    def test_las_reparaciones_y_mantenimientos_se_siguen_viendo(self):
        """Salen de «Abiertos», así que tienen su propia lista: si no, quien los carga no los vuelve a ver."""
        vieja = self.cargar("reparacion", dias=7)
        mantenimiento = self.cargar("mantenimiento", dias=6)
        reparacion = self.cargar("reparacion")
        self.cargar("incidente")
        bitacora.registrar_aviso("t", "aviso de Vigilat", datetime.datetime.combine(HOY, datetime.time(8)))
        self.cargar("reparacion", tambo="otro")
        ids = [r["id"] for r in bitacora.trabajos_recientes("t", dias=7, hoy=HOY)]
        self.assertEqual(ids, [reparacion, mantenimiento])
        self.assertNotIn(vieja, ids)

    def test_traen_sus_fotos(self):
        nombre = bitacora.nombre_de_foto(".jpg")
        bitacora.crear_registro("t", "reparacion", "Usher", None, "se cambió la manguera", "pepe", hace(0), "f1",
                                fotos=[(nombre, b"xx")])
        self.assertEqual(len(bitacora.trabajos_recientes("t", hoy=HOY)[0]["fotos"]), 1)


if __name__ == "__main__":
    unittest.main()
