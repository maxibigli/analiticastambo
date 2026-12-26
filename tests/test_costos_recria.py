# -*- coding: utf-8 -*-
"""Análisis de Rentabilidad › Recría (etapa 2): la cuenta, el guardado, lo que se trae de DelPro y las rutas.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_costos_recria -v
"""
import os
import tempfile
import unittest
from unittest import mock

import app
import auth
import costos_recria as cr
import db
import recria_delpro as rd

TAMBO = "lamartina_local"
DM = 365.0 / 12.0

# Un tambo chico con números redondos para poder hacer la cuenta a mano.
BASE = {
    "terneras_anio": 60, "dias_guachera": 60, "edad_recria2": 6, "edad_servicio": 15, "gestacion_dias": 280,
    "mort_guachera_pct": 10, "mort_recria_pct": 0, "prenez_pct": 80, "perdida_prenez_pct": 0,
    "precio_vacia": 1_000_000, "precio_litro": 500, "precio_compra_prenada": 3_000_000, "honorarios_anio": 600_000,
    "sueldo_guachero": 1_000_000, "guachero_pct": 50, "sueldo_recria": 900_000, "vacas_total": 120, "reposicion_pct": 25,
    "peso_adulto": 600, "peso_servicio_pct": 60, "peso_desleche": 80,
    "calostro": 10_000, "leche_litros_dia": 4, "leche_precio": 500, "iniciador_kg_dia": 0.5, "iniciador_precio": 700,
    "otros_alimentos": 5000, "instalaciones_valor": 6_000_000, "instalaciones_anios": 5, "otros_gastos_guachera": 8000,
    "srv_evaluacion": 5000, "srv_sincronizacion": 15000, "srv_semen_precio": 25000, "srv_dosis": 1.5, "srv_inseminacion": 6000,
    "srv_toro": 0, "srv_diagnostico": 4000, "srv_otros": 0,
    "pastura_mes_r1": 8000, "silo_kg_r1": 1.5, "silo_precio_r1": 160, "bal_kg_r1": 2, "bal_precio_r1": 420, "rollos_mes_r1": 3000, "minerales_mes_r1": 1500,
    "tierra_mes_r1": 5000, "otros_mes_r1": 1000,
    "pastura_mes_r2": 15000, "silo_kg_r2": 3, "silo_precio_r2": 160, "bal_kg_r2": 1, "bal_precio_r2": 420, "rollos_mes_r2": 6000, "minerales_mes_r2": 2000,
    "tierra_mes_r2": 12000, "otros_mes_r2": 1000,
    "pastura_mes_vp": 15000, "silo_kg_vp": 4, "silo_precio_vp": 160, "bal_kg_vp": 1, "bal_precio_vp": 420, "rollos_mes_vp": 8000, "minerales_mes_vp": 2500,
    "tierra_mes_vp": 12000, "otros_mes_vp": 1000,
    "sanidad": [{"nombre": "Preventiva", "etapa": "Guachera", "dosis": 1, "precio": 6000},
                {"nombre": "Clostridiales", "etapa": "Recría 1", "dosis": 2, "precio": 2500},
                {"nombre": "Reproductiva", "etapa": "Recría 2", "dosis": 2, "precio": 6000},
                {"nombre": "Preparto", "etapa": "Vaquillona preñada", "dosis": 1, "precio": 8000}],
}


def calc(**cambios):
    return cr.calcular(cr.limpiar({**BASE, **cambios}))


class TestCuenta(unittest.TestCase):
    def test_de_fabrica_todo_en_cero_y_sin_plan_sanitario(self):
        f = cr.datos_de_fabrica()
        self.assertTrue(all(f[k] == 0 for k in cr.NUMEROS))
        self.assertEqual(f["sanidad"], [])
        c = cr.calcular(cr.limpiar(f))
        self.assertFalse(c["completo"])
        self.assertIn("Falta cargar", c["falta"])
        self.assertNotIn("costo_parida", c)

    def test_los_tiempos_y_los_sobrevivientes_salen_de_los_datos(self):
        c = calc()
        t, s = c["tiempos"], c["supervivencia"]
        self.assertAlmostEqual(t["meses_guachera"], 60 / DM)
        self.assertAlmostEqual(t["meses_recria1"], 6 - 60 / DM)
        self.assertAlmostEqual(t["meses_recria2"], 9)
        self.assertAlmostEqual(t["edad_primer_parto"], 15 + 280 / DM)
        self.assertAlmostEqual(s["sobreviven_guachera"], 0.9)
        self.assertAlmostEqual(s["prenadas"], 0.9 * 0.8)
        self.assertAlmostEqual(s["vacias"], 0.9 * 0.2)

    def test_la_guachera_se_arma_rubro_por_rubro(self):
        g = calc()["guachera"]
        alim = 10_000 + 4 * 500 * 60 + 0.5 * 700 * 60 + 5000
        self.assertAlmostEqual(g["alimentacion"], alim)
        self.assertAlmostEqual(g["sanidad"], 6000)
        self.assertAlmostEqual(g["mano_de_obra"], 1_000_000 * 0.5 * 12 / 60)
        self.assertAlmostEqual(g["instalaciones"], 6_000_000 / 5 / 60 + 8000)
        self.assertAlmostEqual(g["total"], alim + 6000 + 100_000 + 20_000 + 8000)
        self.assertAlmostEqual(g["litros_por_ternera"], 240)

    def test_la_recria_por_cabeza_al_mes(self):
        c = calc()
        r1 = c["etapas"]["r1"]["por_mes"]
        self.assertAlmostEqual(r1["alimentacion"], 8000 + 1.5 * 160 * DM + 2 * 420 * DM + 3000 + 1500)
        self.assertAlmostEqual(r1["sanidad"], 5000 / (6 - 60 / DM))
        # La mano de obra es el sueldo repartido entre las cabezas que hay en el campo un día cualquiera.
        self.assertAlmostEqual(r1["mano_de_obra"], 900_000 / c["cabezas"]["recria"])
        self.assertAlmostEqual(r1["tierra"], 5000)

    def test_el_servicio_por_servida_y_por_prenada(self):
        s = calc()["servicio"]
        self.assertAlmostEqual(s["por_servida"], 5000 + 15000 + 25000 * 1.5 + 6000 + 4000)
        self.assertAlmostEqual(s["por_prenada"], s["por_servida"] / 0.8)
        self.assertAlmostEqual(s["semen_por_prenez"], 25000 * 1.5 / 0.8)

    def test_el_costo_por_vaquillona_parida_incluye_perdidas_y_recupero(self):
        c = calc()
        cab = c["cabezas_por_etapa"]
        for visto, esperado in zip(cab, [1.0, 0.9, 0.9, 0.9, 0.9 * 0.8]):
            self.assertAlmostEqual(visto, esperado)
        paren = c["supervivencia"]["paren"]
        esperado = sum(t * k for t, k in zip(c["totales_etapa"], cab)) / paren - c["supervivencia"]["vacias"] * 1_000_000 / paren
        self.assertAlmostEqual(c["costo_parida"], esperado)
        self.assertAlmostEqual(c["recupero_vacias"], -c["supervivencia"]["vacias"] * 1_000_000 / paren)
        self.assertAlmostEqual(sum(r["por_parida"] for r in c["rubros"]) + c["recupero_vacias"], c["costo_parida"])
        self.assertAlmostEqual(c["por_mes"], c["costo_parida"] / c["tiempos"]["edad_primer_parto"])
        self.assertAlmostEqual(c["litros_equivalentes"], c["costo_parida"] / 500)

    def test_vender_las_vacias_mas_caro_baja_el_costo(self):
        self.assertLess(calc(precio_vacia=2_000_000)["costo_parida"], calc(precio_vacia=1_000_000)["costo_parida"])

    def test_el_mes_a_mes_suma_lo_mismo_que_el_total_por_cabeza(self):
        for cambios in ({}, {"edad_servicio": 14.3, "gestacion_dias": 283}, {"dias_guachera": 75, "edad_recria2": 7.5}):
            c = calc(**cambios)
            self.assertAlmostEqual(c["mes_a_mes"][-1]["acumulado"], c["por_cabeza_total"], places=4, msg=str(cambios))
            self.assertEqual(c["mes_a_mes"][0]["etapa"], "Guachera")
            self.assertEqual(c["mes_a_mes"][-1]["etapa"], "Vaquillona preñada")

    def test_criar_o_comprar_y_reposicion(self):
        c = calc()
        cab = c["cabezas_por_etapa"]
        criar = (sum(t * k for t, k in zip(c["totales_etapa"][:4], cab[:4])) - c["supervivencia"]["vacias"] * 1_000_000) / c["supervivencia"]["prenadas"]
        self.assertAlmostEqual(c["criar_o_comprar"]["criar"], criar)
        self.assertAlmostEqual(c["criar_o_comprar"]["diferencia"], 3_000_000 - criar)
        self.assertAlmostEqual(c["reposicion"]["paren_anio"], 60 * 0.72)
        self.assertAlmostEqual(c["reposicion"]["necesarias"], 30)
        self.assertAlmostEqual(c["reposicion"]["balance"], 60 * 0.72 - 30)
        self.assertIsNone(calc(precio_compra_prenada=0)["criar_o_comprar"]["diferencia"])

    def test_lo_que_va_al_costo_por_litro(self):
        c = calc()
        cab = c["cabezas"]
        self.assertAlmostEqual(cab["terneras_guachera"], 60 * (60 / DM) / 12)
        self.assertAlmostEqual(cab["a_cargo"], cab["terneras_guachera"] + cab["recria"])
        anual = 60 * (sum(t * k for t, k in zip(c["totales_etapa"], c["cabezas_por_etapa"])) - c["supervivencia"]["vacias"] * 1_000_000)
        self.assertAlmostEqual(c["anual"]["costo"], anual)
        self.assertAlmostEqual(c["para_el_costo"]["recria_cabezas"], cab["a_cargo"])
        self.assertAlmostEqual(c["para_el_costo"]["recria_mes_cabeza"] * cab["a_cargo"], anual / 12)

    def test_la_ganancia_diaria_que_hace_falta(self):
        p = calc()["peso"]
        self.assertAlmostEqual(p["servicio"], 360)
        self.assertAlmostEqual(p["ganancia_diaria"], (360 - 80) / ((15 - 60 / DM) * DM))

    def test_sin_lo_minimo_dice_que_falta_y_no_inventa(self):
        c = calc(terneras_anio=0, prenez_pct=0)
        self.assertFalse(c["completo"])
        self.assertIn("las terneras que entran por año", c["falta"])
        self.assertIn("la preñez", c["falta"])
        self.assertNotIn("costo_parida", c)

    def test_edades_que_no_cierran_se_avisan(self):
        self.assertIn("recría 2", calc(edad_recria2=1)["falta"])      # 1 mes < guachera de casi 2
        self.assertIn("primer servicio", calc(edad_servicio=5)["falta"])
        self.assertFalse(calc(edad_servicio=5)["completo"])

    def test_si_ninguna_llega_a_parir_no_se_divide_por_cero(self):
        c = calc(mort_guachera_pct=100)
        self.assertFalse(c["completo"])
        self.assertIn("ninguna ternera llega a parir", c["falta"])

    def test_sin_precio_de_la_usina_no_hay_litros_equivalentes(self):
        c = calc(precio_litro=0)
        self.assertTrue(c["completo"])
        self.assertIsNone(c["litros_equivalentes"])


class TestValidar(unittest.TestCase):
    def test_numeros_malos(self):
        for malo in ({"terneras_anio": -1}, {"terneras_anio": "abc"}, {"prenez_pct": 101}, {"calostro": True}, {"dias_guachera": 366}):
            with self.assertRaises(ValueError, msg=str(malo)):
                cr.limpiar(malo)
        self.assertEqual(cr.limpiar({"terneras_anio": "12,5"})["terneras_anio"], 12.5)

    def test_plan_sanitario(self):
        with self.assertRaises(ValueError):
            cr.limpiar({"sanidad": [{"nombre": "x", "etapa": "Otra", "dosis": 1, "precio": 1}]})
        with self.assertRaises(ValueError):
            cr.limpiar({"sanidad": [{"nombre": "x", "etapa": "Guachera", "dosis": -1, "precio": 1}]})
        with self.assertRaises(ValueError):
            cr.limpiar({"sanidad": [{"etapa": "Guachera"}] * (cr.MAX_SANIDAD + 1)})

    def test_el_origen_solo_conserva_lo_de_delpro_y_campos_que_existen(self):
        d = cr.limpiar({"origen": {"terneras_anio": "delpro", "luz": "delpro", "calostro": "otra cosa"}})
        self.assertEqual(d["origen"], {"terneras_anio": "delpro"})

    def test_los_rotulos_cubren_todos_los_campos_y_los_grupos_no_repiten(self):
        self.assertEqual(set(cr.ETIQUETAS), set(cr.NUMEROS))
        en_pantalla = [c for _, _, f in cr.GRUPOS for c in f] + [c for _, _, f in cr.GRUPOS_ETAPA for c in f]
        self.assertEqual(sorted(en_pantalla), sorted(cr.NUMEROS))


class TestGuardado(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        p = mock.patch.object(cr, "RUTA", os.path.join(carpeta.name, "r.json"))
        p.start()
        self.addCleanup(p.stop)

    def test_guardar_leer_y_borrar(self):
        self.assertFalse(cr.leer(TAMBO)["guardado"])
        cr.guardar(TAMBO, BASE)
        r = cr.leer(TAMBO)
        self.assertTrue(r["guardado"])
        self.assertEqual(r["datos"]["terneras_anio"], 60)
        self.assertEqual(len(r["datos"]["sanidad"]), 4)
        self.assertEqual(cr.leer("otro_tambo")["datos"]["terneras_anio"], 0)       # cada tambo el suyo
        self.assertTrue(cr.borrar(TAMBO))
        self.assertFalse(cr.borrar(TAMBO))
        self.assertFalse(cr.leer(TAMBO)["guardado"])

    def test_un_dato_malo_no_guarda_nada(self):
        with self.assertRaises(ValueError):
            cr.guardar(TAMBO, {"prenez_pct": 500})
        self.assertFalse(cr.leer(TAMBO)["guardado"])

    def test_un_archivo_roto_no_tira_la_pantalla(self):
        with open(cr.RUTA, "w", encoding="utf-8") as f:
            f.write("{no es json")
        self.assertFalse(cr.leer(TAMBO)["guardado"])


class TestDelPro(unittest.TestCase):
    def data(self, cols, *filas):
        return {"columns": cols, "rows": [list(f) for f in filas]}

    def test_las_consultas_pasan_el_validador_de_solo_lectura(self):
        for sql in (rd.sql_nacidas_anio(None), rd.sql_camada(60, 456, None), rd.sql_edad_primer_parto(None), rd.sql_vaquillonas_hoy(60, 183, 456, None),
                    rd.sql_camada(60, 456, 3)):
            self.assertTrue(db.validate_sql(sql))
            self.assertNotRegex(sql.upper(), r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|EXEC)\b")

    def test_arma_las_sugerencias_con_su_explicacion(self):
        partos = self.data(["dias"], *[(int(DM * 27 + i),) for i in range(25)])
        r = rd.armar(self.data(["nacidas"], (58,)),
                     self.data(["nacidas", "muertas_guachera", "muertas_recria", "otras_salidas"], (100, 6, 2, 10)),
                     partos, self.data(["guachera", "recria1", "recria2", "servicio", "prenadas", "total"], (10, 20, 30, 5, 40, 105)), 280, 60, 15)
        s = r["sugerencias"]
        self.assertEqual(s["terneras_anio"]["valor"], 58)
        self.assertEqual(s["mort_guachera_pct"]["valor"], 6.0)
        self.assertEqual(s["mort_recria_pct"]["valor"], round(100 * 2 / 94, 1))
        self.assertEqual(s["gestacion_dias"]["valor"], 280)
        self.assertAlmostEqual(s["edad_servicio"]["valor"], round(27 + 12 / DM - 280 / DM, 1), places=1)
        self.assertIn("Calculada", s["edad_servicio"]["texto"])
        self.assertEqual(r["contexto"]["hoy"]["prenadas"], 40)
        self.assertEqual(r["avisos"], [])

    def test_con_pocos_casos_no_sugiere_un_porcentaje(self):
        r = rd.armar(None, self.data(["nacidas", "muertas_guachera", "muertas_recria", "otras_salidas"], (12, 3, 0, 0)),
                     self.data(["dias"], (800,), (810,)), None, 280, 60, 15)
        self.assertNotIn("mort_guachera_pct", r["sugerencias"])
        self.assertNotIn("edad_servicio", r["sugerencias"])
        self.assertEqual(len(r["avisos"]), 2)
        self.assertIn("12 hembras", r["avisos"][0])

    def test_una_edad_de_primer_parto_absurda_no_cuenta(self):
        partos = self.data(["dias"], *([(100,)] * 30 + [(5000,)] * 30))
        r = rd.armar(None, None, partos, None, 280, 60, 15)
        self.assertEqual(r["contexto"]["primeros_partos"], 0)
        self.assertNotIn("edad_servicio", r["sugerencias"])

    def test_sin_gestacion_no_calcula_el_servicio(self):
        partos = self.data(["dias"], *[(800,)] * 25)
        r = rd.armar(None, None, partos, None, None, 60, 15)
        self.assertNotIn("edad_servicio", r["sugerencias"])
        self.assertTrue(any("gestación" in a for a in r["avisos"]))


class TestRutas(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        p = mock.patch.object(cr, "RUTA", os.path.join(carpeta.name, "r.json"))
        p.start()
        self.addCleanup(p.stop)
        auth._intentos_fallidos.clear()
        self.admin = self.cliente("admin")

    @staticmethod
    def cliente(rol):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = f"un_{rol}", rol
        return c

    def test_el_operario_no_entra(self):
        op = self.cliente("operario")
        for m, u in (("get", "/api/rentabilidad/recria"), ("post", "/api/rentabilidad/recria"), ("post", "/api/rentabilidad/recria/calcular"),
                     ("get", "/api/rentabilidad/recria/delpro"), ("get", "/api/rentabilidad/recria/para-el-costo"),
                     ("post", "/api/rentabilidad/recria/borrar")):
            self.assertEqual(getattr(op, m)(f"{u}?tambo={TAMBO}").status_code, 403, u)

    def test_guardar_leer_vista_previa_y_borrar(self):
        q = f"?tambo={TAMBO}"
        r = self.admin.get("/api/rentabilidad/recria" + q).get_json()
        self.assertFalse(r["guardado"])
        self.assertFalse(r["calculo"]["completo"])
        self.assertIn("pastura_mes_r1", r["etiquetas"])
        self.assertEqual(r["etapas_sanidad"], list(cr.ETAPAS_SANIDAD))
        r = self.admin.post("/api/rentabilidad/recria/calcular" + q, json={"datos": BASE}).get_json()
        self.assertTrue(r["calculo"]["completo"])
        self.assertFalse(self.admin.get("/api/rentabilidad/recria" + q).get_json()["guardado"])        # la vista previa no guardó
        self.assertTrue(self.admin.post("/api/rentabilidad/recria" + q, json={"datos": BASE}).get_json()["guardado"])
        self.assertTrue(self.admin.get("/api/rentabilidad/recria" + q).get_json()["guardado"])
        self.assertTrue(self.admin.post("/api/rentabilidad/recria/borrar" + q).get_json()["borrado"])

    def test_datos_malos_dan_400(self):
        q = f"?tambo={TAMBO}"
        self.assertEqual(self.admin.post("/api/rentabilidad/recria" + q, json={"datos": {"prenez_pct": 500}}).status_code, 400)
        self.assertEqual(self.admin.post("/api/rentabilidad/recria/calcular" + q, json=[1]).status_code, 400)
        self.assertFalse(cr.leer(TAMBO)["guardado"])

    def test_para_el_costo_exige_una_recria_guardada_y_completa(self):
        q = f"?tambo={TAMBO}"
        r = self.admin.get("/api/rentabilidad/recria/para-el-costo" + q).get_json()
        self.assertFalse(r["disponible"])
        cr.guardar(TAMBO, {"terneras_anio": 10})
        r = self.admin.get("/api/rentabilidad/recria/para-el-costo" + q).get_json()
        self.assertFalse(r["disponible"])
        self.assertIn("Falta cargar", r["motivo"])
        cr.guardar(TAMBO, BASE)
        r = self.admin.get("/api/rentabilidad/recria/para-el-costo" + q).get_json()
        self.assertTrue(r["disponible"])
        self.assertGreater(r["recria_cabezas"], 0)
        self.assertGreater(r["recria_mes_cabeza"], 0)

    def test_traer_de_delpro_lee_con_selects_y_un_bloque_roto_no_tira_los_demas(self):
        pedidos = []

        def falso(sql, validate=True, tambo=None, max_rows=0):
            pedidos.append(sql)
            if "AnimalLactationSummary" in sql:
                raise RuntimeError("se cayó la base")
            if "muertas_guachera" in sql:
                return {"columns": ["nacidas", "muertas_guachera", "muertas_recria", "otras_salidas"], "rows": [[100, 5, 1, 4]]}
            if "COUNT(*) AS nacidas" in sql:
                return {"columns": ["nacidas"], "rows": [[57]]}
            return {"columns": ["guachera", "recria1", "recria2", "servicio", "prenadas", "total"], "rows": [[1, 2, 3, 4, 5, 15]]}

        with mock.patch.object(db, "run_query", falso), mock.patch.object(app.rebano, "por_defecto", return_value=None):
            r = self.admin.get(f"/api/rentabilidad/recria/delpro?tambo={TAMBO}&dias_guachera=60&edad_servicio=15").get_json()
        # Un hilo de fondo de la app (el precalentado de otras pantallas) también pasa por el `run_query` de mentira: se miran solo los míos.
        mios = [p for p in pedidos if "Sex = 2" in p or "AnimalLactationSummary" in p]
        self.assertEqual(len(mios), 4)
        self.assertTrue(all(p.lstrip().upper().startswith("SELECT") for p in mios))
        self.assertEqual(r["sugerencias"]["terneras_anio"]["valor"], 57)
        self.assertEqual(r["sugerencias"]["mort_guachera_pct"]["valor"], 5.0)
        self.assertEqual(r["contexto"]["hoy"]["total"], 15)
        self.assertTrue(any("primer parto" in a for a in r["avisos"]))


if __name__ == "__main__":
    unittest.main()
