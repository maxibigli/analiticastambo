"""«Nuevo tambo» del panel: de la carpeta de backups al tambo dado de alta, en un solo paso.

Nada toca SQL Server, LactIA ni los archivos reales de la instalación: `ejecutar` y el restore son de mentira, y el registro
de tambos y la configuración van a una carpeta temporal.

    C:/Python314/python.exe -m unittest tests.test_alta_tambo -v
"""
import datetime
import gc
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import alta_tambo  # noqa: E402
import configuracion_tambo  # noqa: E402
import panel_despliegue as pd  # noqa: E402
import restaurar_backup as rb  # noqa: E402
import tambos  # noqa: E402
import tambos_registro  # noqa: E402

CLAVE = "clave-de-mentira"


def _backup(carpeta, configuracion="Parlor, AddOnAlpro, Cow", nombre="copia.bak.zip"):
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, nombre)
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("DelPro.bak", b"x" * 100)
        z.writestr("DelPro.xml", f'<?xml version="1.0"?><DelPro configuration="{configuracion}" '
                                 'backupdate="20261216 011110" />')
    viejo = datetime.datetime.now().timestamp() - 3600
    os.utime(ruta, (viejo, viejo))
    return ruta


class _Aislado(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for modulo, archivo in ((tambos_registro, "registro.json"), (configuracion_tambo, "config.json")):
            p = mock.patch.object(modulo, "_RUTA", os.path.join(self.dir.name, archivo))
            p.start()
            self.addCleanup(p.stop)
        self.carpeta = os.path.join(self.dir.name, "LasMercedes")
        _backup(self.carpeta)


class TestPropuesta(_Aislado):
    def test_el_nombre_y_la_base_salen_de_la_carpeta(self):
        self.assertEqual(alta_tambo.nombre_de_carpeta(r"G:\Mi unidad\LactiaBackup\LasMercedes"), "Las Mercedes")
        self.assertEqual(alta_tambo.nombre_de_carpeta("x/don_german"), "don german")
        self.assertEqual(alta_tambo.base_para("Las Mercedes"), "DDM_LASMERCEDES")
        self.assertEqual(alta_tambo.base_para("Don Germán 2"), "DDM_DONGERMAN2")

    def test_la_sala_sale_del_manifiesto_del_backup(self):
        self.assertEqual(alta_tambo.sala_del_backup(self.carpeta), "convencional")
        otra = os.path.join(self.dir.name, "Rot")
        _backup(otra, "Parlor, Feeding, AddOnBCSCamera")
        self.assertEqual(alta_tambo.sala_del_backup(otra), "rotativa")
        self.assertIsNone(alta_tambo.sala_del_backup(os.path.join(self.dir.name, "no_esta")))


class TestRevisar(_Aislado):
    def _revisar(self, nombre="Las Mercedes", carpeta=None, carpetas=None):
        return alta_tambo.revisar(nombre, carpeta or self.carpeta, carpetas or {})

    def test_propone_id_y_base(self):
        r = self._revisar()
        self.assertEqual((r["id"], r["nombre"], r["base"]), ("las_mercedes", "Las Mercedes", "DDM_LASMERCEDES"))

    def test_no_repite_nombre(self):
        with self.assertRaisesRegex(ValueError, "Ya hay un tambo"):
            self._revisar(nombre="la ponderosa")

    def test_no_pisa_la_base_de_otro_tambo(self):
        nuevo = tambos.agregar("Otro", [1], "x")
        configuracion_tambo.guardar(nuevo, {"ip": r"localhost\DELPRO", "base_datos": "ddm_lasmercedes"})
        with self.assertRaisesRegex(ValueError, "ya es la de «Otro»"):
            self._revisar()

    def test_sin_backup_completo(self):
        vacia = os.path.join(self.dir.name, "Vacia")
        os.mkdir(vacia)
        with self.assertRaisesRegex(ValueError, "backup completo"):
            self._revisar(carpeta=vacia)

    def test_la_carpeta_no_puede_ser_la_de_otro(self):
        with self.assertRaisesRegex(ValueError, "carpeta"):
            self._revisar(carpetas={"ponderosa": self.carpeta})


class _Sql:
    """`ejecutar` de mentira: dice si la base existe y qué rebaños tiene."""

    def __init__(self, existe=False, rebanos=(("1", "500"),)):
        self.existe, self.rebanos, self.sentencias = existe, list(rebanos), []

    def __call__(self, sql, base="master"):
        self.sentencias.append(sql)
        if "sys.databases" in sql:
            return [["DDM_LASMERCEDES"]] if self.existe else []
        if "AnimalGroup" in sql:
            return [list(f) for f in self.rebanos]
        return []


class TestNuevoTambo(_Aislado):
    def setUp(self):
        super().setUp()
        self.log, self.restaurados = [], []
        aj = dict(pd.AJUSTES_DEFECTO, carpetas_bases={}, bases_automaticas={})
        self.ruta_aj = os.path.join(self.dir.name, "aj.json")
        self.d = pd.Despliegue(aj, entorno=mock.Mock(), log=self.log.append, confirmar=lambda m: True,
                               carpeta=self.dir.name)
        self.d._del_script = lambda *a, **k: []
        self.sql = _Sql()
        self.falla = None

    def _restaurar(self, tambo, base, carpeta, ejecutar, forzar=False, solo_ver=False, log=print,
                   carpeta_propia=False, **k):
        if solo_ver:
            return {"estado": "solo_ver"}
        if self.falla:
            raise rb.RestauracionError(self.falla)
        self.restaurados.append((tambo, base, forzar))
        return {"estado": "restaurado"}

    def _crear(self, **cambios):
        datos = dict(nombre="Las Mercedes", carpeta=self.carpeta, sala="convencional", rebanos="", clave=CLAVE,
                     automatica=True)
        datos.update(cambios)
        solo_ver = datos.pop("solo_ver", False)
        return self.d.nuevo_tambo(datos, solo_ver=solo_ver, ejecutar=self.sql, restaurar=self._restaurar,
                                  anteriores=lambda *a: [], probar=lambda tid: None,
                                  guardar=lambda aj: pd.guardar_ajustes(aj, self.ruta_aj))

    def test_restaura_y_da_de_alta(self):
        r = self._crear()
        self.assertEqual((r["id"], r["base"]), ("las_mercedes", "DDM_LASMERCEDES"))
        self.assertEqual(self.restaurados, [("las_mercedes", "DDM_LASMERCEDES", True)])
        c = tambos.conexion("las_mercedes")
        self.assertEqual((c["server"], c["database"], c["user"], c["sala"]),
                         (r"localhost\DELPRO", "DDM_LASMERCEDES", "delpro_lectura", "convencional"))
        self.assertEqual(c["password"], CLAVE)
        self.assertEqual(tambos.rebanos_de("las_mercedes"), [1])
        self.assertEqual(configuracion_tambo.config_de("las_mercedes")["sistema_alimentacion"], "delpro")
        aj = pd.cargar_ajustes(self.ruta_aj)
        self.assertEqual(aj["carpetas_bases"], {"las_mercedes": self.carpeta})
        self.assertEqual(aj["bases_automaticas"], {"las_mercedes": True})
        self.assertNotIn(CLAVE, "\n".join(self.log))
        with open(self.ruta_aj, encoding="utf-8") as f:
            self.assertNotIn(CLAVE, f.read())

    def test_toma_el_rebano_de_la_base(self):
        self.sql = _Sql(rebanos=[("4", "300")])
        self._crear()
        self.assertEqual(tambos.rebanos_de("las_mercedes"), [4])

    def test_con_varios_rebanos_no_adivina(self):
        self.sql = _Sql(rebanos=[("1", "900"), ("6", "400")])
        self.assertIsNone(self._crear())
        self.assertFalse(tambos.existe("las_mercedes"))
        self.assertIn("1 (900 animales), 6 (400 animales)", "\n".join(self.log))

    def test_reintento_con_el_rebano_puesto_usa_la_base_ya_restaurada(self):
        self.sql = _Sql(existe=True, rebanos=[("1", "900"), ("6", "400")])
        self.assertIsNotNone(self._crear(rebanos="6"))
        self.assertEqual(tambos.rebanos_de("las_mercedes"), [6])
        self.assertEqual(self.restaurados, [("las_mercedes", "DDM_LASMERCEDES", False)])

    def test_si_el_restore_falla_no_queda_nada(self):
        self.falla = "disco lleno"
        self.assertIsNone(self._crear())
        self.assertFalse(tambos.existe("las_mercedes"))
        self.assertEqual(self.d.aj["carpetas_bases"], {})
        self.assertEqual(configuracion_tambo.guardada("las_mercedes"), {})

    def test_solo_ver_no_cambia_nada(self):
        r = self._crear(solo_ver=True)
        self.assertEqual(r["base"], "DDM_LASMERCEDES")
        self.assertEqual(self.restaurados, [])
        self.assertFalse(tambos.existe("las_mercedes"))
        self.assertEqual(self.d.aj["carpetas_bases"], {})
        self.assertEqual(self.sql.sentencias, [])

    def test_vacia_toma_la_contrasena_que_lactia_ya_usa(self):
        self.d.entorno.para_hijo.return_value = {"DELPRO_PWD_PONDEROSA": "la-que-ya-usa"}
        self._crear(clave="")
        self.assertEqual(tambos.conexion("las_mercedes")["password"], "la-que-ya-usa")
        self.assertNotIn("la-que-ya-usa", "\n".join(self.log))

    def test_sin_contrasena_en_ningun_lado_no_empieza(self):
        self.d.entorno.para_hijo.return_value = {}
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(pd.ErrorPanel, "contraseña"):
                self._crear(clave="")
        self.assertEqual(self.restaurados, [])

    def test_los_errores_de_revision_no_tocan_nada(self):
        with self.assertRaisesRegex(pd.ErrorPanel, "Ya hay un tambo"):
            self._crear(nombre="La Ponderosa")
        self.assertEqual(self.restaurados, [])

    def test_sin_automatica(self):
        self._crear(automatica=False)
        self.assertEqual(self.d.aj["bases_automaticas"], {})

    def test_aparece_en_la_pestana_base_de_datos(self):
        self._crear()
        fila = [t for t in pd.tambos_del_servidor(equipo="x") if t["id"] == "las_mercedes"]
        self.assertEqual(fila, [{"id": "las_mercedes", "nombre": "Las Mercedes", "base": "DDM_LASMERCEDES"}])


class TestVentana(_Aislado):
    def setUp(self):
        super().setUp()
        # Sin los hilos que la ventana lanza al abrir (estado del servidor, carpetas): la mantendrían viva más allá de la prueba.
        for metodo in ("_sondear", "_refrescar_bases", "_refrescar_precios"):
            p = mock.patch.object(pd.Panel, metodo)
            p.start()
            self.addCleanup(p.stop)
        try:
            self.panel = pd.Panel(ajustes=dict(pd.AJUSTES_DEFECTO, carpetas_bases={}, bases_automaticas={}),
                                  entorno=mock.Mock(**{"lectura.return_value": []}), visible=False)
        except Exception as e:  # noqa: BLE001 - sin pantalla no hay Tk
            self.skipTest(f"sin Tk: {e}")
        self.addCleanup(self._cerrar)

    def _cerrar(self):
        self.panel.cerrar()
        self.panel = None
        gc.collect()      # las variables de Tk se juntan acá y no en el hilo de otra prueba

    def test_el_formulario_se_completa_con_la_carpeta_y_oculta_la_contrasena(self):
        v = self.panel._dialogo_nuevo_tambo()
        v["poner_carpeta"](self.carpeta)
        self.assertEqual(v["nombre"].get(), "Las Mercedes")
        self.assertEqual(v["base"].get(), "DDM_LASMERCEDES")
        self.assertEqual(v["sala"].get(), "convencional")
        self.assertEqual(v["entrada_clave"].cget("show"), "•")
        v["ventana"].destroy()

    def test_un_tambo_nuevo_suma_su_fila(self):
        self.panel._fila_base({"id": "las_mercedes", "nombre": "Las Mercedes", "base": "DDM_LASMERCEDES"})
        self.assertIn("las_mercedes", self.panel.filas_base)


if __name__ == "__main__":
    unittest.main()
