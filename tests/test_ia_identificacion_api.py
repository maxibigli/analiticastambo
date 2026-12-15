"""La ruta con la que se le pone el número de la vaca a las pasadas de la cámara, cruzando sus horas con lo que DelPro guardó de la puerta de
selección (⚙ Configuración › 🧠 IA › Jetson y cámaras › «Identificar con DelPro»), y lo que la pantalla recibe de eso.

Sin red ni base de DelPro: las lecturas de la puerta son de mentira (`tests.test_ia_identificacion.escenario`, corrido a la hora de ahora), los
eventos van a una base temporal y `app` se importa sin arrancar sus hilos.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_identificacion_api -v
"""
import datetime
import sqlite3
import unittest
from unittest import mock

import app
import ia_analiticas
import ia_eventos
import ia_identificacion as ident
from tests.test_ia_api import OTRO, TAMBO
from tests.test_ia_equipo import camara
from tests.test_ia_equipo_api import EQUIPO, BaseEquipo
from tests.test_ia_identificacion import BASE, escenario

RUTA = "/api/ia/identificacion"


class BaseIdentificacion(BaseEquipo):
    """Lo de `BaseEquipo` más un ordeño de mentira ya guardado en la base de eventos y la puerta de DelPro de mentira."""

    def setUp(self):
        super().setUp()
        self.addCleanup(ident._EN_MARCHA.clear)
        self.lecturas, self.pasadas, self.verdad = self.armar_ordeno()
        self.pedidos_a_delpro = []
        self.leer = self.enterContext(mock.patch.object(ident, "leer_lecturas", side_effect=self._lecturas_de_delpro))
        self.ultima = self.enterContext(mock.patch.object(ident, "ultima_lectura", side_effect=self._ultima_de_delpro))
        self.jetson = self.enterContext(mock.patch.object(app.ia_equipo, "llamar", side_effect=AssertionError(
            "identificar solo lee la base de DelPro: no le habla a la Jetson")))

    # --- DelPro de mentira
    def _lecturas_de_delpro(self, tambo, desde, hasta, puertas=()):
        self.pedidos_a_delpro.append((tambo, desde, hasta, list(puertas)))
        return list(self.lecturas)

    def _ultima_de_delpro(self, tambo):
        return ident.momento_de(self.lecturas[-1].corte + 600)

    # --- armado
    def armar_ordeno(self, tambo=TAMBO, **kw):
        """Un ordeño de mentira que terminó hace un rato (corrido a la hora de hoy) y sus pasadas guardadas sin número: `(lecturas, horas, verdad)`."""
        lecturas, pasadas, verdad = escenario(**kw)
        inicio = ident.segundos(datetime.datetime.now().replace(microsecond=0) - datetime.timedelta(hours=3))
        corrimiento = round(inicio - BASE)
        lecturas = [x._replace(corte=x.corte + corrimiento, lectura=x.lectura + corrimiento) for x in lecturas]
        pasadas = [p + corrimiento for p in pasadas]
        eventos = [{"id": f"p{i}", "analitica": "renguera", "momento": ident.momento_de(p).isoformat(timespec="seconds"), "valor": 3.2}
                   for i, p in enumerate(pasadas)]
        for i in range(0, len(eventos), ia_eventos.MAX_EVENTOS):
            r = ia_eventos.recibir(tambo, {"version": 1, "eventos": eventos[i:i + ia_eventos.MAX_EVENTOS]}, {"renguera"})
            self.assertEqual(r["rechazados"], [])
        return lecturas, pasadas, verdad

    def con_jetson(self, **proceso):
        """La Jetson de este tambo cargada, con la cámara de la manga y lo que mira renguera (por defecto, identificar con DelPro)."""
        self.guardar(host="192.168.1.50", camaras=[camara()], procesos={"renguera": {"camara": "manga1", **proceso}})

    def identificar(self, cuerpo=None, tambo=TAMBO, cliente=None):
        return (cliente or self.admin).post(f"{RUTA}?tambo={tambo}", json={} if cuerpo is None else cuerpo)

    def pantalla(self, tambo=TAMBO):
        r = self.pedir("get", "", tambo=tambo)
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["identificacion"]

    def cuentas(self, tambo=TAMBO):
        return self.pantalla(tambo)["analiticas"]["renguera"]["pasadas"]

    def resumen_guardado(self, tambo=TAMBO):
        return ia_eventos.resumen_identificacion(tambo, "renguera")


# ---------------------------------------------------------------------------------------------------------------- permisos
class QuienPuede(BaseIdentificacion):
    def test_sin_sesion_es_401(self):
        self.assertEqual(self.identificar(cliente=self.publico).status_code, 401)

    def test_el_operario_y_el_del_checklist_no_pueden_y_no_se_lee_ni_se_guarda_nada(self):
        for cliente in (self.operario, self.checklist):
            self.assertEqual(self.identificar(cliente=cliente).status_code, 403)
        self.assertEqual(self.pedidos_a_delpro, [])
        self.assertEqual(self.cuentas()["por_delpro"], 0)
        self.assertIsNone(self.resumen_guardado())

    def test_el_administrador_de_otro_tambo_no_toca_este(self):
        ajeno = self.cliente("admin", [OTRO])
        self.assertEqual(self.identificar(cliente=ajeno).status_code, 403)
        self.assertEqual(self.pedidos_a_delpro, [])
        self.assertEqual(self.cuentas()["por_delpro"], 0)
        propio = self.cliente("admin", [TAMBO])
        self.assertEqual(self.identificar(cliente=propio).status_code, 200)

    def test_un_tambo_borrado_corta_con_403(self):
        import tambos
        tambos.marcar_borrado(OTRO, "dueno")
        self.assertEqual(self.identificar(tambo=OTRO).status_code, 403)
        self.assertEqual(self.pedidos_a_delpro, [])

    def test_no_es_publica_y_solo_se_pide_con_post(self):
        self.assertNotIn(RUTA, app._RUTAS_PUBLICAS)
        self.assertEqual(self.admin.get(f"{RUTA}?tambo={TAMBO}").status_code, 405)


# ---------------------------------------------------------------------------------------------------------------- lo que se pide
class LoQueSePide(BaseIdentificacion):
    def test_sin_cuerpo_json_es_400(self):
        self.assertEqual(self.admin.post(f"{RUTA}?tambo={TAMBO}").status_code, 400)
        self.assertEqual(self.admin.post(f"{RUTA}?tambo={TAMBO}", data="{}", content_type="text/plain").status_code, 400)
        self.assertEqual(self.admin.post(f"{RUTA}?tambo={TAMBO}", json=[1]).status_code, 400)
        self.assertEqual(self.pedidos_a_delpro, [])

    def test_rehacer_y_simular_tienen_que_ser_verdadero_o_falso(self):
        with mock.patch.object(ident, "identificar") as identificar:
            for campo in ("rehacer", "simular"):
                for malo in ("si", 1, 0, None, [True], {}):
                    with self.subTest(campo=campo, valor=malo):
                        r = self.identificar({campo: malo})
                        self.assertEqual(r.status_code, 400)
                        self.assertIn("verdadero o falso", r.get_json()["error"])
            identificar.assert_not_called()

    def test_los_dias_tienen_que_ser_un_entero_de_1_al_maximo(self):
        for malo in (0, -3, ident.DIAS_MAX + 1, 7.5, True, "7", None, [7]):
            with self.subTest(dias=malo):
                r = self.identificar({"dias": malo})
                self.assertEqual(r.status_code, 400)
                self.assertIn("1 a", r.get_json()["error"])
        self.assertEqual(self.pedidos_a_delpro, [])
        for bueno in (1, ident.DIAS_MAX):
            self.assertEqual(self.identificar({"dias": bueno, "simular": True}).get_json()["resumen"]["dias"], bueno)

    def test_un_analisis_que_no_existe_o_que_todavia_no_esta_disponible_es_400(self):
        todavia = next(a["clave"] for a in ia_analiticas.ANALITICAS if not a["disponible"])
        for malo, texto in (("no-existe", "no existe"), (todavia, "todavía no está disponible"), (5, "no existe"), ([], "no existe")):
            with self.subTest(analitica=malo):
                r = self.identificar({"analitica": malo})
                self.assertEqual(r.status_code, 400)
                self.assertIn(texto, r.get_json()["error"])
        self.assertEqual(self.pedidos_a_delpro, [])

    def test_si_el_analisis_no_se_identifica_con_delpro_dice_donde_cambiarlo(self):
        self.con_jetson(identificacion="ninguna")
        r = self.identificar()
        self.assertEqual(r.status_code, 400)
        self.assertIn("no está configurado para identificar a las vacas con DelPro", r.get_json()["error"])
        self.assertIn("Jetson y cámaras", r.get_json()["error"])
        self.assertEqual(self.pedidos_a_delpro, [])
        self.assertEqual(self.cuentas()["por_delpro"], 0)

    def test_un_archivo_de_configuracion_danado_se_dice_y_no_se_identifica_nada(self):
        with open(ia_analiticas.RUTA, "w", encoding="utf-8") as f:
            f.write("{roto")
        r = self.identificar()
        self.assertEqual(r.status_code, 400)
        self.assertIn("no se guarda nada", r.get_json()["error"])
        self.assertEqual(self.pedidos_a_delpro, [])
        self.assertEqual(self.cuentas()["por_delpro"], 0)

    def test_todas_las_respuestas_llevan_no_store(self):
        self.assertEqual(self.identificar().headers["Cache-Control"], "no-store")                         # 200
        self.assertEqual(self.identificar({"dias": 0}).headers["Cache-Control"], "no-store")             # 400
        with ident._una_a_la_vez(TAMBO, "renguera"):
            self.assertEqual(self.identificar().headers["Cache-Control"], "no-store")                     # 409


# ---------------------------------------------------------------------------------------------------------------- lo que contesta cuando algo sale mal
class CuandoAlgoSaleMal(BaseIdentificacion):
    def contesta_con(self, error):
        with mock.patch.object(ident, "identificar", side_effect=error):
            return self.identificar()

    def test_cada_error_tiene_su_codigo_y_su_texto(self):
        casos = ((ident.EnMarchaError("Ya hay una identificación en marcha."), 409),
                 (ident.DelProError("DelPro tardó demasiado en contestar."), 502),
                 (ident.IdentificacionError("Los días tienen que ser un número."), 400),
                 (sqlite3.OperationalError("database is locked"), 503))
        for error, codigo in casos:
            with self.subTest(error=type(error).__name__):
                r = self.contesta_con(error)
                self.assertEqual(r.status_code, codigo)
                self.assertTrue(r.get_json()["error"])
                self.assertNotIn("locked", r.get_json()["error"], "el texto técnico de SQLite no llega a la pantalla")
        self.assertEqual(self.contesta_con(casos[0][0]).get_json()["error"], "Ya hay una identificación en marcha.")
        self.assertIn("ocupada", self.contesta_con(casos[3][0]).get_json()["error"])

    def test_si_delpro_no_contesta_es_502_y_lo_que_estaba_queda_como_estaba(self):
        self.identificar()
        antes, resumen_antes = self.cuentas(), self.resumen_guardado()
        self.assertGreater(antes["por_delpro"], 0)
        self.leer.side_effect = ident.DelProError("DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos.")
        r = self.identificar({"rehacer": True})
        self.assertEqual(r.status_code, 502)
        self.assertIn("tardó demasiado", r.get_json()["error"])
        self.assertEqual(self.cuentas(), antes, "con «rehacer» no se deshace nada hasta tener el resultado nuevo")
        self.assertEqual(self.resumen_guardado(), resumen_antes)

    def test_si_ya_hay_una_en_marcha_es_409_y_no_se_le_pide_nada_a_delpro(self):
        with ident._una_a_la_vez(TAMBO, "renguera"):
            r = self.identificar()
            self.assertEqual(r.status_code, 409)
            self.assertIn("Ya hay una identificación en marcha", r.get_json()["error"])
            self.assertEqual(self.pedidos_a_delpro, [])
            self.assertEqual(self.identificar(tambo=OTRO).status_code, 200, "otro tambo no se estorba")
        self.assertEqual(self.identificar().status_code, 200, "al terminar la otra, el candado queda libre")

    def test_una_identificacion_que_falla_no_deja_trabado_el_candado(self):
        self.leer.side_effect = ident.DelProError("DelPro no contestó.")
        self.assertEqual(self.identificar().status_code, 502)
        self.leer.side_effect = self._lecturas_de_delpro
        self.assertEqual(self.identificar().status_code, 200)


# ---------------------------------------------------------------------------------------------------------------- de punta a punta
class DePuntaAPunta(BaseIdentificacion):
    def test_le_pone_el_numero_a_las_pasadas_y_la_pantalla_lo_cuenta(self):
        antes = self.cuentas()
        self.assertEqual(antes, {"total": len(self.pasadas), "del_equipo": 0, "por_delpro": 0, "sin_numero": len(self.pasadas)})
        r = self.identificar()
        self.assertEqual(r.status_code, 200, r.get_json())
        v = r.get_json()
        resumen = v["resumen"]
        self.assertEqual((resumen["analitica"], resumen["dias"], resumen["simulado"], resumen["rehecho"], resumen["origen"]),
                         ("renguera", ident.DIAS_POR_DEFECTO, False, False, "a_pedido"))
        self.assertGreater(resumen["identificadas"], 0.5 * len(self.pasadas))
        despues = v["identificacion"]["analiticas"]["renguera"]
        self.assertEqual(despues["pasadas"]["por_delpro"], resumen["identificadas"])
        self.assertEqual(despues["pasadas"]["sin_numero"], len(self.pasadas) - resumen["identificadas"])
        self.assertEqual(despues["pasadas"]["total"], len(self.pasadas))
        self.assertEqual(despues["resumen"], resumen, "lo que se muestra de «la última vez» es lo que acaba de pasar")
        self.assertEqual(self.pantalla()["analiticas"]["renguera"], despues, "y al volver a abrir la pantalla sigue ahí")

    def test_los_numeros_puestos_son_los_de_las_vacas_que_pasaron(self):
        self.identificar()
        con = sqlite3.connect(ia_eventos.RUTA)
        self.addCleanup(con.close)
        puestas = con.execute("SELECT id_origen, animal FROM eventos WHERE animal IS NOT NULL").fetchall()
        self.assertGreater(len(puestas), 0.5 * len(self.pasadas))
        bien = sum(animal == 1000 + self.verdad[int(id_origen[1:])] - 50000 for id_origen, animal in puestas)
        self.assertGreaterEqual(bien / len(puestas), 0.97)

    def test_solo_lee_lo_que_hace_falta_de_delpro_y_no_le_habla_a_la_jetson(self):
        self.con_jetson(puertas=[2, 1])
        self.identificar()
        self.assertTrue(self.pedidos_a_delpro)
        for tambo, desde, hasta, puertas in self.pedidos_a_delpro:
            self.assertEqual((tambo, puertas), (TAMBO, [1, 2]))
            self.assertLess(desde, hasta)
        self.jetson.assert_not_called()

    def test_simular_hace_todo_menos_guardar(self):
        r = self.identificar({"simular": True})
        self.assertEqual(r.status_code, 200)
        resumen = r.get_json()["resumen"]
        self.assertTrue(resumen["simulado"])
        self.assertGreater(resumen["identificadas"], 0)
        self.assertEqual(self.cuentas()["por_delpro"], 0, "ninguna pasada quedó con número")
        self.assertIsNone(self.resumen_guardado(), "y no quedó anotado como «la última vez»")
        self.assertIsNone(r.get_json()["identificacion"]["analiticas"]["renguera"]["resumen"])

    def test_una_simulacion_no_pisa_el_resumen_de_la_ultima_vez(self):
        real = self.identificar().get_json()["resumen"]
        self.identificar({"simular": True, "dias": 1})
        self.assertEqual(self.resumen_guardado(), real)

    def test_rehacer_vuelve_a_calcular_lo_que_puso_el_cruce(self):
        primera = self.identificar().get_json()["resumen"]
        segunda = self.identificar({"rehacer": True}).get_json()["resumen"]
        self.assertTrue(segunda["rehecho"])
        self.assertEqual(segunda["deshechas"], primera["identificadas"])
        self.assertEqual(segunda["identificadas"], primera["identificadas"], "con los mismos datos sale lo mismo")
        self.assertEqual(self.cuentas()["por_delpro"], segunda["identificadas"])

    def test_rehacer_simulando_cuenta_lo_que_se_desharia_sin_deshacerlo(self):
        primera = self.identificar().get_json()["resumen"]
        r = self.identificar({"rehacer": True, "simular": True}).get_json()["resumen"]
        self.assertEqual((r["rehecho"], r["simulado"], r["deshechas"]), (True, True, primera["identificadas"]))
        self.assertEqual(self.cuentas()["por_delpro"], primera["identificadas"], "sigue todo puesto")

    def test_sin_rehacer_no_toca_lo_que_ya_estaba_puesto(self):
        primera = self.identificar().get_json()["resumen"]
        segunda = self.identificar().get_json()["resumen"]
        self.assertEqual(segunda["rehecho"], False)
        self.assertEqual(segunda["pasadas"], len(self.pasadas) - primera["identificadas"], "solo se miran las que quedaron sin número")
        self.assertEqual(self.cuentas()["por_delpro"], primera["identificadas"] + segunda["identificadas"])

    def test_sin_jetson_cargada_tambien_se_identifica_porque_no_hace_falta_hablarle(self):
        self.assertEqual(self.pedir("get", "").get_json()["jetson"]["host"], "")
        self.assertGreater(self.identificar().get_json()["resumen"]["identificadas"], 0)

    def test_cada_tambo_tiene_sus_pasadas(self):
        self.armar_ordeno(tambo=OTRO, semilla=2)
        self.identificar()
        self.assertGreater(self.cuentas()["por_delpro"], 0)
        propio_y_ajeno = self.cliente("admin")
        self.assertEqual(propio_y_ajeno.get(f"{EQUIPO}?tambo={OTRO}").get_json()["identificacion"]["analiticas"]["renguera"]["pasadas"]["por_delpro"],
                         0, "las pasadas del otro tambo siguen sin número")
        self.assertIsNone(self.resumen_guardado(OTRO))


# ---------------------------------------------------------------------------------------------------------------- lo que recibe la pantalla
class LaPantalla(BaseIdentificacion):
    def test_trae_lo_que_hace_falta_para_dibujar_el_bloque(self):
        v = self.pantalla()
        self.assertEqual(sorted(v["analiticas"]), ["peso", "renguera", "score_corporal"], "solo los análisis disponibles")
        self.assertEqual(v["analiticas"]["renguera"]["resumen"], None)
        self.assertEqual(v["motivos"], ident.MOTIVOS)
        self.assertEqual(v["dias"], {"por_defecto": ident.DIAS_POR_DEFECTO, "max": ident.DIAS_MAX})
        self.assertEqual(v["automatica"], {"dias": ident.DIAS_AUTOMATICO, "cada_min": ident.CADA_AUTOMATICO_S // 60})
        desde = datetime.datetime.fromisoformat(v["desde"])
        esperado = datetime.datetime.now() - datetime.timedelta(days=ident.DIAS_POR_DEFECTO)
        self.assertLess(abs((desde - esperado).total_seconds()), 120)
        self.assertIn("T", v["desde"])

    def test_las_cuentas_son_de_los_ultimos_dias_y_distinguen_el_origen_del_numero(self):
        ia_eventos.recibir(TAMBO, {"version": 1, "eventos": [
            {"id": "con-numero", "analitica": "renguera", "momento": (datetime.datetime.now() - datetime.timedelta(hours=1)).isoformat(timespec="seconds"),
             "valor": 3.0, "animal": 4321},
            {"id": "muy-vieja", "analitica": "renguera", "momento": (datetime.datetime.now() - datetime.timedelta(days=ident.DIAS_POR_DEFECTO + 2)).isoformat(
                timespec="seconds"), "valor": 3.0}]}, {"renguera"})
        self.assertEqual(self.cuentas(), {"total": len(self.pasadas) + 1, "del_equipo": 1, "por_delpro": 0, "sin_numero": len(self.pasadas)})

    def test_el_guardado_de_la_jetson_tambien_la_trae(self):
        r = self.admin.post(f"{EQUIPO}?tambo={TAMBO}", json={"cambios": {"host": "192.168.1.50"}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["identificacion"]["analiticas"]["renguera"]["pasadas"]["total"], len(self.pasadas))

    def test_si_la_base_de_eventos_no_se_puede_leer_el_resto_de_la_pantalla_sigue_andando(self):
        with mock.patch.object(ia_eventos, "contar_pasadas", side_effect=sqlite3.OperationalError("database is locked")):
            r = self.pedir("get", "")
        self.assertEqual(r.status_code, 200)
        v = r.get_json()
        self.assertEqual(v["identificacion"]["analiticas"]["renguera"], {"pasadas": None, "resumen": None})
        self.assertEqual(v["jetson"]["host"], "")
        self.assertEqual([x["clave"] for x in v["catalogo"]["analiticas"]], ["renguera", "score_corporal", "peso"])

    def test_la_pantalla_no_trae_nada_de_las_pasadas_sueltas(self):
        texto = self.pedir("get", "").get_data(as_text=True)
        for evento in ("p0", "p1", "p2"):
            self.assertNotIn(f'"{evento}"', texto)


if __name__ == "__main__":
    unittest.main()
