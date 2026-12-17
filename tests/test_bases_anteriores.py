"""Las bases `<base>_ANT_<fecha>`: la de DDM es una réplica, así que solo queda la operativa (pedido del tambo, 16/12/2026).

SQL Server de mentira: se anota qué se le pide.

    C:/Python314/python.exe -m unittest tests.test_bases_anteriores -v
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import panel_despliegue as pd  # noqa: E402
import restaurar_backup as rb  # noqa: E402


class _Sql:
    def __init__(self, bases, no_borra=()):
        self.bases, self.no_borra, self.sentencias = list(bases), set(no_borra), []

    def __call__(self, sql, base="master"):
        self.sentencias.append(sql)
        if "LIKE" in sql:
            return [[b] for b in self.bases]
        if "DROP DATABASE" in sql:
            nombre = sql.split("DROP DATABASE [")[1].split("]")[0]
            if nombre in self.no_borra:
                raise rb.RestauracionError("está en uso")
            self.bases.remove(nombre)
        return []

    def borradas(self):
        return [s.split("DROP DATABASE [")[1].split("]")[0] for s in self.sentencias if "DROP DATABASE" in s]


class TestBorrar(unittest.TestCase):
    def test_borra_solo_las_anteriores_de_esa_base(self):
        sql = _Sql(["DDM_ANT_20261115_1925", "DDM_ANT_20261215_0639", "DDM_ANT_mia", "DDM_LAMARTINA_ANT_20261124_1639",
                    "DDM_ANT_20261115_1925_guardar"])
        log = []
        self.assertEqual(rb.borrar_anteriores("DDM", sql, log.append),
                         ["DDM_ANT_20261115_1925", "DDM_ANT_20261215_0639"])
        self.assertEqual(sql.borradas(), ["DDM_ANT_20261115_1925", "DDM_ANT_20261215_0639"])
        self.assertIn("DDM_ANT_20261215_0639", "\n".join(log))

    def test_una_que_no_se_puede_borrar_no_frena_al_resto(self):
        sql = _Sql(["DDM_ANT_20261115_1925", "DDM_ANT_20261215_0639"], no_borra={"DDM_ANT_20261115_1925"})
        log = []
        self.assertEqual(rb.borrar_anteriores("DDM", sql, log.append), ["DDM_ANT_20261215_0639"])
        self.assertIn("no pude borrar [DDM_ANT_20261115_1925]", "\n".join(log))
        self.assertIn("SET MULTI_USER", sql.sentencias[-2] + sql.sentencias[-1] + " ".join(sql.sentencias))


class TestBoton(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.log, self.preguntas, self.si = [], [], True
        self.d = pd.Despliegue(dict(pd.AJUSTES_DEFECTO), entorno=mock.Mock(), log=self.log.append,
                               confirmar=self._confirmar, carpeta=self.dir.name)
        self.sql = _Sql(["SanJose_ANT_20261124_1334"])

    def _confirmar(self, mensaje):
        self.preguntas.append(mensaje)
        return self.si

    def test_pregunta_nombrando_cada_una_y_recien_ahi_borra(self):
        self.d.limpiar_anteriores(["SanJose"], ejecutar=self.sql)
        self.assertIn("SanJose_ANT_20261124_1334", self.preguntas[0])
        self.assertIn("No se puede deshacer", self.preguntas[0])
        self.assertEqual(self.sql.borradas(), ["SanJose_ANT_20261124_1334"])

    def test_si_dice_que_no_no_borra(self):
        self.si = False
        self.d.limpiar_anteriores(["SanJose"], ejecutar=self.sql)
        self.assertEqual(self.sql.borradas(), [])

    def test_solo_ver_no_pregunta_ni_borra(self):
        self.d.limpiar_anteriores(["SanJose"], solo_ver=True, ejecutar=self.sql)
        self.assertEqual((self.preguntas, self.sql.borradas()), ([], []))
        self.assertIn("SanJose_ANT_20261124_1334", "\n".join(self.log))


if __name__ == "__main__":
    unittest.main()
