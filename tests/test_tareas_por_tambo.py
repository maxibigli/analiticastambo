# -*- coding: utf-8 -*-
"""Tareas pendientes: cada tambo ve solo sus vacas, y «para inseminar» usa la espera voluntaria configurada.

Sin base real: se mira la consulta que sale para cada tambo y por cada camino (pantalla, precarga).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_tareas_por_tambo -v
"""
import re
import time
import unittest
from unittest import mock

import app
import db
import parametros
import rebano
import tareas

TODAS = [f"tarea:{t}" for t in tareas.TAREAS] + [tareas.ID_PODAL]


class LaConsultaDeCadaTambo(unittest.TestCase):
    def setUp(self):
        self.dias = {"ponderosa_local": 53, "san_jose": 60}
        p = mock.patch.object(parametros, "valor", lambda clave, tambo, defecto=None: self.dias[tambo])
        p.start()
        self.addCleanup(p.stop)

    def test_todas_filtran_por_el_rebaño_del_tambo_y_pasan_el_validador(self):
        for cid in TODAS:
            with self.subTest(cid):
                sql = app._sql_de(cid, "ponderosa_local")
                self.assertRegex(sql, r"g_tb\.Herd = 1\b")
                self.assertNotRegex(sql, r"[{}]")
                db.validate_sql(sql)

    def test_dos_tambos_con_distinto_rebaño_no_comparten_consulta(self):
        with mock.patch.object(rebano, "por_defecto", lambda t: [6] if t == "san_jose" else [1]):
            for cid in TODAS:
                self.assertIn("g_tb.Herd = 6", app._sql_de(cid, "san_jose"), cid)
                self.assertNotIn("g_tb.Herd = 6", app._sql_de(cid, "ponderosa_local"), cid)

    def test_para_inseminar_usa_la_espera_configurada(self):
        for tambo, dias in self.dias.items():
            sql = app._sql_de("tarea:para_inseminar", tambo)
            self.assertIn(f"DATEADD(day, {dias}, f.parto) AS cumple_espera", sql)

    def test_para_inseminar_lleva_cada_parametro_a_su_lugar(self):
        dias = {"espera_voluntaria": 55, "novillas_primera_ia": 447, "ciclo_celo": 21, "aten_antes_celo": 4, "aten_despues_celo": 3}
        with mock.patch.object(parametros, "valor", lambda clave, tambo, defecto=None: dias[clave]):
            sql = app._sql_de("tarea:para_inseminar", "ponderosa_local")
        self.assertNotIn("/*", sql)
        self.assertIn("DATEADD(day, 447, f.nacio) AS cumple_edad", sql)
        self.assertIn("BETWEEN DATEADD(day, -4, x.esperada) AND DATEADD(day, 3, x.esperada)", sql)
        self.assertIn("+ 21 - 1) / 21 * 21, f.celo)", sql)
        self.assertIn("ISNULL(b.ToBeCulled, 0) = 0", sql)

    def test_chequeos_usa_el_filtro_de_delpro(self):
        with mock.patch.object(parametros, "valor", lambda clave, tambo, defecto=None: {"aviso_control_gestacion": 2}[clave]):
            sql = app._sql_de("tarea:chequeo_prenez", "ponderosa_local")
        self.assertIn("<= DATEADD(day, 2, CAST(GETDATE() AS date))", sql)
        self.assertIn("DATEDIFF(day, i.DateAndTime, GETDATE()) <= 310", sql)
        self.assertNotIn("-120", sql)
        self.assertNotIn("ISNULL(b.ToBeCulled, 0) = 0", sql)       # DelPro no saca a las de descarte de esta lista

    def test_para_secar_lista_las_que_faltan_secar_y_no_las_secas(self):
        dias = {"dias_gestacion": 280, "dias_secado": 45}
        with mock.patch.object(parametros, "valor", lambda clave, tambo, defecto=None: dias[clave]):
            sql = app._sql_de("tarea:para_secar", "ponderosa_local")
        self.assertIn("ISNULL(r.IsDryingOff, 0) = 0", sql)
        self.assertNotIn("IsDryingOff = 1", sql)
        self.assertIn("r.IsPregnant = 1", sql)
        self.assertIn(f"DATEADD(day, 280 - 45, ae.DateAndTime)) <= {tareas.SECADO_DIAS}", sql)

    def test_el_texto_no_promete_un_numero_fijo_de_dias(self):
        self.assertNotRegex(tareas.TAREAS["para_inseminar"]["descripcion"], r"\d")

    def test_una_convencional_sin_rebaño_declarado_no_pide_la_tabla_de_la_rotativa(self):
        with mock.patch.object(rebano, "por_defecto", lambda t: None):
            for cid in TODAS:
                self.assertNotIn("CMSGroupMilkSetting", app._sql_de(cid, "san_jose"), cid)
                self.assertIn("CMSGroupMilkSetting", app._sql_de(cid, "ponderosa_local"), cid)

    def test_retiro_y_tratamientos_no_pierden_a_la_vaca_que_quedo_sin_rodeo(self):
        for cid in ("tarea:retiro_leche", "tarea:tratamiento_curso", tareas.ID_PODAL):
            self.assertIn("a_tb.[Group] IS NULL", app._sql_de(cid, "ponderosa_local"), cid)


class PorTodosLosCaminos(unittest.TestCase):
    """La plantilla cruda no puede llegar nunca a la base."""
    def setUp(self):
        self.vistas = []
        for p in (mock.patch.object(parametros, "valor", lambda *a, **k: 53),
                  mock.patch.object(app.db, "run_query", self.base),
                  mock.patch.object(app, "_refreshing", set()), mock.patch.object(app, "_fallos", {}),
                  mock.patch.dict(app._cache, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def base(self, sql, **_):
        self.vistas.append(sql)
        return {"columns": ["vaca"], "rows": []}

    def comprobar(self):
        # Solo la suya: un proceso de fondo que dejó otra prueba también pasa por esta base de mentira.
        propias = [s for s in list(self.vistas) if s == app._sql_de("tarea:para_inseminar", "ponderosa_local")]
        self.assertEqual(len(propias), 1)
        self.assertIn("g_tb.Herd = 1", propias[0])

    def test_en_segundo_plano(self):
        app._refresh_async("ponderosa_local", "tarea:para_inseminar")
        limite = time.time() + 5
        while app._clave("ponderosa_local", "tarea:para_inseminar") not in app._cache and time.time() < limite:
            time.sleep(0.01)
        self.comprobar()

    def test_en_la_precarga(self):
        app._consulta_al_dia("tarea:para_inseminar", "ponderosa_local")
        self.comprobar()

    def test_pedida_directo(self):
        app._run_consulta("tarea:para_inseminar", "ponderosa_local")
        self.comprobar()

    def test_guardar_la_espera_descarta_la_lista_vieja(self):
        clave = app._clave("ponderosa_local", "tarea:para_inseminar")
        app._cache[clave] = (time.time(), {"columns": ["vaca"], "rows": [[1]]})
        cliente = app.app.test_client()
        with cliente.session_transaction() as s:
            s["usuario"], s["rol"] = "prueba", "admin"
        with mock.patch.object(parametros, "guardar_ajustes", lambda *a: {}), \
                mock.patch.object(parametros, "listado", lambda *a, **k: []):
            r = cliente.post(RUTA + "?tambo=ponderosa_local", json={"cambios": {"espera_voluntaria": 55}})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:200])
        self.assertNotIn(clave, app._cache)


RUTA = next(str(r) for r in app.app.url_map.iter_rules() if "parametros" in str(r) and "POST" in r.methods)

if __name__ == "__main__":
    unittest.main()
