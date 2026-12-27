"""Las rutas de ⚙ Configuración › 🧠 IA: lo que el equipo de visión del tambo manda y pregunta (público, solo con la clave de ESE
tambo) y lo que ve y cambia el administrador.

Sin red ni base de DelPro: la configuración y los eventos van a una carpeta temporal, el registro de tambos también, y `app` se
importa sin arrancar sus hilos (en la PC de desarrollo el tambo por defecto es producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_api -v
"""
import datetime
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

import app
import auth
import ia_analiticas
import ia_eventos
import tambos
import tambos_registro

TAMBO = "lamartina_local"
OTRO = "san_jose"
INGRESO = "/api/ia/ingreso"


def hace(**kw) -> str:
    return (datetime.datetime.now() - datetime.timedelta(**kw)).isoformat(timespec="seconds")


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.carpeta = carpeta.name
        en = lambda nombre: os.path.join(carpeta.name, nombre)
        for parche in (mock.patch.object(ia_analiticas, "RUTA", en("ia_config.json")),
                       mock.patch.object(ia_eventos, "RUTA", en("ia_eventos.db")),
                       mock.patch.object(app.ia_peso, "RUTA", en("ia_pesajes.db")),
                       mock.patch.object(tambos_registro, "_RUTA", en("tambos_registro.json")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None)):
            parche.start()
            self.addCleanup(parche.stop)
        auth._intentos_fallidos.clear()
        self.addCleanup(auth._intentos_fallidos.clear)
        self.hilos_de_antes = set(threading.enumerate())          # los de otras pruebas no se esperan
        self.addCleanup(self.esperar_hilos)
        self.publico = app.app.test_client()                      # sin sesión: así llama la Jetson
        self.admin = self.cliente("admin")
        self.operario = self.cliente("operario")
        self.checklist = self.cliente("checklist")
        self.n = 0

    def esperar_hilos(self):
        for hilo in threading.enumerate():
            if hilo not in self.hilos_de_antes and hilo is not threading.current_thread() and hilo.is_alive():
                hilo.join(timeout=5)

    @staticmethod
    def cliente(rol, tambos_del_usuario=None):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = f"un_{rol}", rol
            if tambos_del_usuario is not None:
                s["tambos"] = tambos_del_usuario
        return c

    # --- lo que hace el administrador -------------------------------------------------------------------------------
    def clave(self, tambo=TAMBO, cliente=None):
        r = (cliente or self.admin).post(f"/api/ia/clave?tambo={tambo}")
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["clave"]

    def encender(self, tambo=TAMBO, **parametros):
        cambios = {"renguera": {"habilitada": True, **({"parametros": parametros} if parametros else {})}}
        r = self.admin.post(f"/api/ia/config?tambo={tambo}", json={"cambios": cambios})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r

    # --- lo que hace el equipo --------------------------------------------------------------------------------------
    def evento(self, **campos):
        self.n += 1
        base = {"id": f"e{self.n}", "analitica": "renguera", "momento": hace(minutes=30), "animal": 1234, "valor": 3.5}
        return {**base, **campos}

    def mandar(self, *eventos, clave=None, tambo=TAMBO, cliente=None, cabeceras=None, **resto):
        h = dict(cabeceras or {})
        if clave is not None:
            h["X-Token"] = clave
        return (cliente or self.publico).post(f"{INGRESO}/{tambo}", json={"version": 1, "eventos": list(eventos), **resto},
                                              headers=h)

    def preguntar(self, clave=None, tambo=TAMBO, cabeceras=None):
        h = dict(cabeceras or {})
        if clave is not None:
            h["X-Token"] = clave
        return self.publico.get(f"{INGRESO}/{tambo}/config", headers=h)

    def renguera(self, tambo=TAMBO):
        r = self.admin.get(f"/api/ia/renguera?tambo={tambo}")
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()


class ElEquipoManda(Base):
    def test_con_su_clave_y_el_analisis_encendido_entra_lo_que_mide(self):
        clave = self.clave()
        self.encender()
        r = self.mandar(self.evento(id="a", animal=10, valor=4.0), self.evento(id="b", animal=11, valor=2.0),
                        clave=clave, equipo="jetson-1", modelo="renguera-0.3")
        self.assertEqual((r.status_code, r.get_json()),
                         (200, {"ok": True, "recibidos": 2, "duplicados": 0, "rechazados": []}))
        contacto = self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_json()["contacto"]
        self.assertEqual((contacto["equipo"], contacto["modelo"]), ("jetson-1", "renguera-0.3"))

    def test_un_reintento_no_duplica(self):
        clave = self.clave()
        self.encender()
        evento = self.evento(id="uno")
        self.assertEqual(self.mandar(evento, clave=clave).get_json()["recibidos"], 1)
        r = self.mandar(evento, clave=clave).get_json()
        self.assertEqual((r["recibidos"], r["duplicados"]), (0, 1))

    def test_la_respuesta_no_devuelve_la_clave(self):
        clave = self.clave()
        self.encender()
        self.assertNotIn(clave, self.mandar(self.evento(), clave=clave).get_data(as_text=True))
        self.assertNotIn(clave, self.preguntar(clave).get_data(as_text=True))

    def test_con_el_analisis_apagado_se_rechaza_cada_evento_pero_el_pedido_entra(self):
        clave = self.clave()
        r = self.mandar(self.evento(id="x"), clave=clave)
        self.assertEqual(r.status_code, 200)
        cuerpo = r.get_json()
        self.assertEqual((cuerpo["recibidos"], len(cuerpo["rechazados"])), (0, 1))
        self.assertIn("no está encendido", cuerpo["rechazados"][0]["motivo"])
        self.assertEqual(self.renguera(), {"habilitada": False})

    def test_apagarlo_corta_lo_que_siga_llegando_pero_no_borra_lo_que_ya_estaba(self):
        clave = self.clave()
        self.encender()
        self.mandar(self.evento(animal=10, valor=4), self.evento(animal=10, valor=4, momento=hace(minutes=5)), clave=clave)
        self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={"cambios": {"renguera": {"habilitada": False}}})
        self.assertEqual(self.mandar(self.evento(), clave=clave).get_json()["recibidos"], 0)
        self.encender()
        self.assertEqual(self.renguera()["pasadas"], 2)

    def test_un_evento_malo_no_tira_a_los_demas(self):
        clave = self.clave()
        self.encender()
        r = self.mandar(self.evento(id="bien"), self.evento(id="mal", valor=9), clave=clave).get_json()
        self.assertEqual((r["recibidos"], [x["id"] for x in r["rechazados"]]), (1, ["mal"]))

    def test_un_latido_sin_eventos(self):
        clave = self.clave()
        r = self.mandar(clave=clave, equipo="jetson-1")
        self.assertEqual((r.status_code, r.get_json()["recibidos"]), (200, 0))
        self.assertEqual(self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_json()["contacto"]["equipo"], "jetson-1")

    def test_cada_tambo_tiene_su_clave_y_sus_vacas(self):
        clave_a, clave_b = self.clave(TAMBO), self.clave(OTRO)
        self.encender(TAMBO)
        self.encender(OTRO)
        self.assertEqual(self.mandar(self.evento(animal=10), clave=clave_b, tambo=TAMBO).status_code, 403)
        self.assertEqual(self.mandar(self.evento(animal=10), clave=clave_a, tambo=OTRO).status_code, 403)
        self.mandar(self.evento(animal=10), self.evento(animal=10, momento=hace(minutes=1)), clave=clave_a, tambo=TAMBO)
        self.assertEqual(self.renguera(TAMBO)["pasadas"], 2)
        self.assertEqual(self.renguera(OTRO)["pasadas"], 0)

    def test_solo_post(self):
        clave = self.clave()
        self.assertEqual(self.publico.get(f"{INGRESO}/{TAMBO}", headers={"X-Token": clave}).status_code, 405)
        self.assertEqual(self.publico.post(f"{INGRESO}/{TAMBO}/config", json={}, headers={"X-Token": clave}).status_code, 405)


class LaClave(Base):
    def test_mala_sin_clave_tambo_que_no_existe_y_sin_clave_generada_contestan_igual(self):
        clave = self.clave()
        self.encender()
        respuestas = [self.mandar(self.evento(), clave="mala"),
                      self.mandar(self.evento(), clave=None),
                      self.mandar(self.evento(), clave=clave, tambo="no_existe"),
                      self.mandar(self.evento(), clave="mala", tambo="no_existe"),
                      self.mandar(self.evento(), clave=clave, tambo=OTRO),            # una clave de otro tambo
                      self.mandar(self.evento(), clave=" "),
                      self.preguntar("mala"), self.preguntar(None), self.preguntar(clave, tambo="no_existe")]
        self.assertEqual({r.status_code for r in respuestas}, {403})
        self.assertEqual(len({r.get_data() for r in respuestas}), 1)

    def test_una_clave_nueva_deja_sin_efecto_a_la_anterior(self):
        vieja = self.clave()
        self.encender()
        nueva = self.clave()
        self.assertNotEqual(vieja, nueva)
        self.assertEqual(self.mandar(self.evento(), clave=vieja).status_code, 403)
        self.assertEqual(self.mandar(self.evento(), clave=nueva).status_code, 200)

    def test_no_hay_ni_con_la_clave_en_la_direccion(self):
        clave = self.clave()
        self.assertEqual(self.publico.post(f"{INGRESO}/{TAMBO}?token={clave}", json={"version": 1}).status_code, 403)
        self.assertEqual(self.publico.get(f"{INGRESO}/{TAMBO}/config?token={clave}").status_code, 403)

    def test_un_tambo_dado_de_baja_o_borrado_no_recibe_nada_ni_con_su_clave(self):
        clave = self.clave(OTRO)
        self.encender(OTRO)
        self.assertEqual(self.mandar(self.evento(), clave=clave, tambo=OTRO).status_code, 200)
        tambos.dar_de_baja(OTRO, "dueno")
        self.assertEqual(self.mandar(self.evento(), clave=clave, tambo=OTRO).status_code, 403)
        self.assertEqual(self.preguntar(clave, tambo=OTRO).status_code, 403)
        tambos.reactivar(OTRO)
        self.assertEqual(self.mandar(self.evento(), clave=clave, tambo=OTRO).status_code, 200)

    def test_con_el_archivo_de_configuracion_danado_ninguna_clave_sirve(self):
        clave = self.clave()
        with open(ia_analiticas.RUTA, "w", encoding="utf-8") as f:
            f.write("{esto no es json")
        self.assertEqual(self.mandar(self.evento(), clave=clave).status_code, 403)
        self.assertEqual(self.preguntar(clave).status_code, 403)

    def test_un_error_de_clave_repetido_se_bloquea_por_ip_y_no_toca_el_login(self):
        clave = self.clave()
        for _ in range(auth._LIMITE_INTENTOS):
            self.assertEqual(self.mandar(self.evento(), clave="mala").status_code, 403)
        self.assertEqual(self.mandar(self.evento(), clave="mala").status_code, 429)
        self.assertEqual(self.mandar(self.evento(), clave=clave).status_code, 429)        # ni la buena, mientras dure
        self.assertEqual(self.preguntar(clave).status_code, 429)
        self.assertEqual(self.publico.post("/login", data={"usuario": "nadie", "password": "x"}).status_code, 200)

    def test_la_clave_buena_borra_los_intentos_fallidos(self):
        clave = self.clave()
        for _ in range(auth._LIMITE_INTENTOS - 1):
            self.mandar(self.evento(), clave="mala")
        self.assertEqual(self.mandar(self.evento(), clave=clave).status_code, 200)
        for _ in range(auth._LIMITE_INTENTOS - 1):
            self.assertEqual(self.mandar(self.evento(), clave="mala").status_code, 403)

    def test_el_bloqueo_de_un_tambo_no_corta_a_otro_de_la_misma_ip(self):
        clave_a, clave_b = self.clave(TAMBO), self.clave(OTRO)
        for _ in range(auth._LIMITE_INTENTOS + 1):
            self.mandar(self.evento(), clave="mala", tambo=TAMBO)
        self.assertEqual(self.mandar(self.evento(), clave="mala", tambo=TAMBO).status_code, 429)
        # (el contador se reparte en 64 casilleros por tambo: salvo que los dos caigan en el mismo, el otro sigue andando)
        if (app.zlib.crc32(TAMBO.encode()) % 64) != (app.zlib.crc32(OTRO.encode()) % 64):
            self.assertEqual(self.mandar(self.evento(), clave=clave_b, tambo=OTRO).status_code, 200)
        self.assertEqual(self.mandar(self.evento(), clave=clave_a, tambo=TAMBO).status_code, 429)

    def test_el_bloqueo_no_se_puede_provocar_desde_la_lan_con_cabeceras_inventadas(self):
        clave = self.clave()
        self.encender()
        lan = {"REMOTE_ADDR": "192.168.1.9"}
        for _ in range(auth._LIMITE_INTENTOS + 2):
            self.publico.post(f"{INGRESO}/{TAMBO}", json={"version": 1}, headers={"X-Token": "mala", "CF-Connecting-IP": "192.168.1.50"},
                              environ_overrides=lan)
        victima = self.publico.post(f"{INGRESO}/{TAMBO}", json={"version": 1}, headers={"X-Token": clave},
                                    environ_overrides={"REMOTE_ADDR": "192.168.1.50"})
        self.assertEqual(victima.status_code, 200)

    def test_detras_del_tunel_la_ip_real_sale_de_la_cabecera(self):
        clave = self.clave()
        for _ in range(auth._LIMITE_INTENTOS):
            self.mandar(self.evento(), clave="mala", cabeceras={"CF-Connecting-IP": "203.0.113.7"})
        self.assertEqual(self.mandar(self.evento(), clave=clave, cabeceras={"CF-Connecting-IP": "203.0.113.7"}).status_code, 429)
        self.assertEqual(self.mandar(self.evento(), clave=clave, cabeceras={"CF-Connecting-IP": "203.0.113.8"}).status_code, 200)

    def test_el_login_no_puede_llenar_el_contador_del_ingreso(self):
        clave = self.clave()
        for _ in range(auth._LIMITE_INTENTOS + 1):
            self.publico.post("/login", data={"usuario": "x", "password": "y"},
                              headers={"CF-Connecting-IP": "ia:192.168.1.50"}, environ_overrides={"REMOTE_ADDR": "192.168.1.9"})
        r = self.publico.post(f"{INGRESO}/{TAMBO}", json={"version": 1}, headers={"X-Token": clave},
                              environ_overrides={"REMOTE_ADDR": "192.168.1.50"})
        self.assertEqual(r.status_code, 200)

    def test_el_prefijo_publico_no_abre_rutas_parecidas(self):
        self.assertEqual(self.publico.post("/api/ia/ingresoX", json={}).status_code, 401)
        self.assertEqual(self.publico.get("/api/ia/config").status_code, 401)
        self.assertEqual(self.publico.post("/api/ia/config", json={}).status_code, 401)
        self.assertEqual(self.publico.post("/api/ia/clave").status_code, 401)
        self.assertEqual(self.publico.get("/api/ia/renguera").status_code, 401)


class ElPedidoMalo(Base):
    def setUp(self):
        super().setUp()
        self.k = self.clave()
        self.encender()

    def crudo(self, datos, **kw):
        return self.publico.post(f"{INGRESO}/{TAMBO}", data=datos, content_type=kw.pop("content_type", "application/json"),
                                 headers={"X-Token": self.k}, **kw)

    def test_lo_que_no_es_un_objeto_json_es_400_nunca_500_y_el_motivo_se_ve(self):
        for cuerpo in ([], "texto", 5, None):
            with self.subTest(cuerpo=cuerpo):
                self.assertEqual(self.crudo(json.dumps(cuerpo)).status_code, 400)
        self.assertEqual(self.crudo("esto no es json {").status_code, 400)
        self.assertEqual(self.crudo("").status_code, 400)
        contacto = self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_json()["contacto"]
        self.assertIn("objeto JSON", contacto["ultimo_error"])

    def test_sin_version_o_con_otra_es_400_con_el_motivo(self):
        for cuerpo in ({}, {"eventos": []}, {"version": 2, "eventos": []}):
            with self.subTest(cuerpo=cuerpo):
                r = self.crudo(json.dumps(cuerpo))
                self.assertEqual(r.status_code, 400)
                self.assertIn("formato 1", r.get_json()["error"])
        self.assertIn("formato 1", self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_json()["contacto"]["ultimo_error"])

    def test_mas_de_200_eventos_es_400(self):
        r = self.mandar(*[self.evento() for _ in range(201)], clave=self.k)
        self.assertEqual(r.status_code, 400)
        self.assertIn("200", r.get_json()["error"])

    def test_un_pedido_enorme_es_413(self):
        enorme = json.dumps({"version": 1, "eventos": [], "equipo": "x" * 300_000})
        r = self.crudo(enorme)
        self.assertEqual(r.status_code, 413)
        self.assertIn("demasiado grande", r.get_json()["error"])
        self.assertIn("demasiado grande", self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_json()["contacto"]["ultimo_error"])

    def test_un_json_anidado_hasta_el_infinito_es_400_no_500(self):
        self.assertEqual(self.crudo("[" * 60000).status_code, 400)

    def test_el_json_se_acepta_aunque_falte_el_content_type(self):
        r = self.publico.post(f"{INGRESO}/{TAMBO}", data=json.dumps({"version": 1, "eventos": [self.evento()]}),
                              headers={"X-Token": self.k})
        self.assertEqual((r.status_code, r.get_json()["recibidos"]), (200, 1))

    def test_la_base_ocupada_es_503_para_que_el_equipo_reintente(self):
        with mock.patch.object(ia_eventos, "recibir", side_effect=sqlite3.OperationalError("database is locked")):
            r = self.mandar(self.evento(), clave=self.k)
        self.assertEqual(r.status_code, 503)
        self.assertIn("ocupada", r.get_json()["error"])

    def test_si_hasta_anotar_el_contacto_falla_la_respuesta_sigue_siendo_la_del_error(self):
        with mock.patch.object(ia_eventos, "anotar_contacto", side_effect=sqlite3.OperationalError("database is locked")):
            r = self.crudo("[]")
            self.assertEqual(r.status_code, 400)
            self.assertEqual(self.preguntar(self.k).status_code, 200)


class LaConfiguracionQueLeeElEquipo(Base):
    def test_dice_cuales_estan_encendidos_y_la_hora_de_aca(self):
        clave = self.clave()
        r = self.preguntar(clave)
        self.assertEqual(r.status_code, 200)
        cuerpo = r.get_json()
        self.assertEqual(cuerpo["version"], 1)
        # El JSON sale con las claves ordenadas por nombre (Flask): el orden de la lista lo da el catálogo, no este objeto.
        self.assertEqual(set(cuerpo["analiticas"]), set(ia_analiticas.CLAVES))
        self.assertFalse(any(a["habilitada"] for a in cuerpo["analiticas"].values()))
        self.assertEqual(cuerpo["analiticas"]["renguera"], {"habilitada": False})
        self.assertLess(abs((datetime.datetime.fromisoformat(cuerpo["ahora"]) - datetime.datetime.now()).total_seconds()), 5)
        self.encender()
        self.assertTrue(self.preguntar(clave).get_json()["analiticas"]["renguera"]["habilitada"])

    def test_no_lleva_los_parametros_ni_nada_de_lo_del_tambo(self):
        clave = self.clave()
        self.encender(score_alerta=4, dias=14)
        texto = self.preguntar(clave).get_data(as_text=True)
        for ajeno in ("score_alerta", "parametros", "dias", "token", "hash", clave):
            self.assertNotIn(ajeno, texto)

    def test_preguntar_cuenta_como_un_latido(self):
        clave = self.clave()
        self.assertIsNone(self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_json()["contacto"])
        self.preguntar(clave)
        self.assertIsNotNone(self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_json()["contacto"]["ultimo"])

    def test_con_la_configuracion_ilegible_no_contesta_que_todo_esta_apagado(self):
        clave = self.clave()
        self.encender()
        with mock.patch.object(ia_analiticas, "leer", return_value=({}, "El archivo está dañado.")), \
                mock.patch.object(ia_analiticas, "clave_valida", return_value=True):
            r = self.preguntar(clave)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("analiticas", r.get_json())


class LasLecturasDeRenguera(Base):
    """`/api/ia/renguera/lecturas` y su planilla: lo que mide la Jetson, pasada por pasada."""

    def cargar(self):
        clave = self.clave()
        self.encender()
        self.mandar(self.evento(animal=10, valor=3.5, confianza=0.9, camara="manga"),
                    self.evento(animal=None, valor=2.0, camara="manga"), clave=clave, modelo="renguera-0.3")

    def test_la_tabla_y_las_cuentas(self):
        self.cargar()
        r = self.admin.get(f"/api/ia/renguera/lecturas?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        d = r.get_json()
        self.assertEqual((d["resumen"]["pasadas"], d["resumen"]["vacas"], d["resumen"]["sin_identificar"]), (2, 1, 1))
        self.assertEqual({(l["vaca"], l["puntaje"], l["modelo"]) for l in d["lecturas"]}, {(10, 3.5, "renguera-0.3"), (None, 2.0, "renguera-0.3")})

    def test_una_sola_vaca_y_parametros_malos(self):
        self.cargar()
        d = self.admin.get(f"/api/ia/renguera/lecturas?tambo={TAMBO}&vaca=10&dias=30&limite=1").get_json()
        self.assertEqual((d["vaca"], d["dias"], len(d["lecturas"])), (10, 30, 1))
        self.assertEqual(self.admin.get(f"/api/ia/renguera/lecturas?tambo={TAMBO}&vaca=-3").status_code, 400)
        self.assertEqual(self.admin.get(f"/api/ia/renguera/lecturas?tambo={TAMBO}&vaca=1234567890123").status_code, 400)
        self.assertEqual(self.admin.get(f"/api/ia/renguera/lecturas?tambo={TAMBO}&dias=abc").status_code, 200)     # lo ilegible cae al valor de siempre

    def test_se_ve_lo_medido_aunque_el_analisis_este_apagado(self):
        self.cargar()
        self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={"cambios": {"renguera": {"habilitada": False}}})
        self.assertEqual(self.admin.get(f"/api/ia/renguera/lecturas?tambo={TAMBO}").get_json()["resumen"]["pasadas"], 2)

    def test_cada_tambo_ve_solo_lo_suyo(self):
        self.cargar()
        self.assertEqual(self.admin.get(f"/api/ia/renguera/lecturas?tambo={OTRO}").get_json()["resumen"]["pasadas"], 0)

    def test_la_planilla_va_con_punto_y_coma_coma_decimal_y_sin_formulas(self):
        self.cargar()
        clave = self.clave()
        self.mandar(self.evento(animal=12, valor=4.25, camara="=HYPERLINK(\"x\")"), clave=clave, modelo="+cmd")
        r = self.admin.get(f"/api/ia/renguera/lecturas.csv?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", r.headers["Content-Type"])
        self.assertIn("attachment", r.headers["Content-Disposition"])
        texto = r.data.decode("utf-8-sig")
        lineas = texto.strip().split("\r\n")
        self.assertEqual(lineas[0].split(";")[:3], ["Fecha y hora", "Vaca", "Puntaje (1 a 5)"])
        self.assertEqual(len(lineas), 4)
        celdas = [l.split(";") for l in lineas[1:]]
        self.assertIn(["12", "4,25"], [c[1:3] for c in celdas])
        self.assertIn("0,9", [c[3] for c in celdas])
        self.assertNotIn(";=HYPERLINK", texto)
        self.assertNotIn(";+cmd", texto)


class LaEvolucionDeRenguera(Base):
    """`/api/ia/renguera/evolucion` y su planilla."""

    def test_el_grafico_y_los_parametros(self):
        clave = self.clave()
        self.encender()
        self.mandar(self.evento(animal=10, valor=3.5), self.evento(animal=11, valor=1.0), clave=clave)
        r = self.admin.get(f"/api/ia/renguera/evolucion?tambo={TAMBO}&dias=7&agrupar=semana")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        d = r.get_json()
        self.assertEqual((d["agrupar"], d["total"]["pasadas"], d["total"]["vacas"], d["total"]["pasadas_por_clase"]), ("semana", 2, 2, [1, 0, 0, 1, 0]))
        for malo in ("agrupar=año", "dias=0", "dias=9999", "desde=hoy", "desde=2026-12-10&hasta=2026-12-01", "desde=2020-01-01&hasta=2026-12-01"):
            self.assertEqual(self.admin.get(f"/api/ia/renguera/evolucion?tambo={TAMBO}&{malo}").status_code, 400, malo)
        self.assertEqual(self.admin.get(f"/api/ia/renguera/evolucion?tambo={TAMBO}&desde=2026-12-01&hasta=2026-12-03").status_code, 200)

    def test_cada_tambo_ve_solo_lo_suyo(self):
        clave = self.clave()
        self.encender()
        self.mandar(self.evento(animal=10, valor=3.5), clave=clave)
        self.assertEqual(self.admin.get(f"/api/ia/renguera/evolucion?tambo={OTRO}").get_json()["total"]["pasadas"], 0)

    def test_la_planilla(self):
        clave = self.clave()
        self.encender()
        self.mandar(self.evento(animal=10, valor=3.5), clave=clave)
        r = self.admin.get(f"/api/ia/renguera/evolucion.csv?tambo={TAMBO}&dias=3")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        lineas = r.data.decode("utf-8-sig").strip().split("\r\n")
        self.assertEqual(len(lineas), 1 + 3 + 1)                     # encabezado, tres días y el total
        self.assertEqual(lineas[0].split(";")[:4], ["Período (día)", "Pasadas", "Vacas", "Puntaje promedio"])
        self.assertEqual(lineas[-1].split(";")[:4], ["Todo el rango", "1", "1", "3,5"])


class ElScoreCorporalConFotos(Base):
    """Etapa 1 del score corporal: las fotos de la Jetson y su cruce con el puntaje de DelPro (`/api/ia/score_corporal/...`)."""

    def enviar_fotos(self, *vacas):
        clave = self.clave()
        r = self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={"cambios": {"score_corporal": {"habilitada": True}}})
        self.assertEqual(r.status_code, 200, r.get_json())
        fotos = [{"id": f"f{i}", "analitica": "score_corporal", "momento": hace(minutes=30 + i), "animal": v,
                  "clip": f"2026-12-15/00000{i}-ab12.jpg", "camara": "Puerta"} for i, v in enumerate(vacas)]
        r = self.mandar(*fotos, clave=clave)
        self.assertEqual(r.get_json()["recibidos"], len(vacas), r.get_json())

    def delpro(self, tabla):
        return mock.patch.object(app.ia_bcs, "puntajes_de_delpro", lambda tambo, vacas, d, h: {v: tabla[v] for v in vacas if v in tabla})

    def test_el_resumen(self):
        self.enviar_fotos(10, 11, None)
        hoy = datetime.date.today()
        with self.delpro({10: [(hoy, 3.25)]}):
            r = self.admin.get(f"/api/ia/score_corporal/resumen?tambo={TAMBO}&dias=7&tolerancia=3")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        d = r.get_json()
        self.assertEqual((d["fotos"], d["identificadas"], d["con_puntaje_delpro"], d["vacas"]), (3, 2, 1, 2))
        self.assertIsNone(d["problema"])

    def test_si_delpro_falla_el_resumen_sale_igual_y_lo_dice(self):
        self.enviar_fotos(10)
        with mock.patch.object(app.ia_bcs, "puntajes_de_delpro", side_effect=app.ia_bcs.DelProError("sin cámara")):
            d = self.admin.get(f"/api/ia/score_corporal/resumen?tambo={TAMBO}").get_json()
        self.assertEqual((d["fotos"], d["con_puntaje_delpro"], d["problema"]), (1, 0, "sin cámara"))

    def test_parametros_malos_son_400(self):
        for malo in ("dias=0", "dias=9999", "dias=x", "tolerancia=-1", "tolerancia=999"):
            for ruta in ("resumen", "planilla.csv"):
                with self.subTest(malo=malo, ruta=ruta):
                    self.assertEqual(self.admin.get(f"/api/ia/score_corporal/{ruta}?tambo={TAMBO}&{malo}").status_code, 400)

    def test_la_planilla(self):
        self.enviar_fotos(10, None)
        hoy = datetime.date.today()
        with self.delpro({10: [(hoy, 3.25)]}):
            r = self.admin.get(f"/api/ia/score_corporal/planilla.csv?tambo={TAMBO}&dias=3")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        lineas = r.data.decode("utf-8-sig").strip().split("\r\n")
        self.assertEqual(lineas[0].split(";")[:4], ["foto", "momento", "vaca", "identificada_por"])
        self.assertEqual(len(lineas), 3)
        filas = [l.split(";") for l in lineas[1:]]
        con = next(f for f in filas if f[2] == "10")
        self.assertEqual(con[6], "3,25")                              # coma decimal, como la abre Excel en español

    def test_cada_tambo_ve_solo_lo_suyo(self):
        self.enviar_fotos(10)
        self.assertEqual(self.admin.get(f"/api/ia/score_corporal/resumen?tambo={OTRO}").get_json()["fotos"], 0)


class ElPesoPorCamara(Base):
    """Etapa 2: tendencia del tamaño y calibración con pesajes (`/api/ia/peso/...`)."""

    def enviar_fotos(self, n=6, area=0.1):
        momento = hace(minutes=30)      # el mismo para todas: pasada la medianoche quedaban repartidas entre dos días
        clave = self.clave()
        self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={"cambios": {"score_corporal": {"habilitada": True}}})
        fotos = [{"id": f"p{i}", "analitica": "score_corporal", "momento": momento, "animal": 10 + i,
                  "clip": f"2026-12-15/00000{i}-ab12.jpg", "datos": {"captura": True, "silueta_area": area}} for i in range(n)]
        self.assertEqual(self.mandar(*fotos, clave=clave).get_json()["recibidos"], n)

    def lotes(self):
        return mock.patch.object(app.ia_peso, "lotes_de_delpro", lambda tambo, vacas: {v: "Rodeo 1" for v in vacas})

    def test_la_tendencia(self):
        self.enviar_fotos()
        with self.lotes():
            r = self.admin.get(f"/api/ia/peso/resumen?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        d = r.get_json()
        self.assertEqual((d["modo"], d["con_silueta"], len(d["por_dia"]), d["por_dia"][0]["indice"]), ("tendencia", 6, 1, 100.0))
        self.assertEqual([x["lote"] for x in d["lotes"]], ["Rodeo 1"])

    def test_calibrado_sin_pesajes_dice_que_faltan(self):
        self.enviar_fotos()
        with self.lotes():
            d = self.admin.get(f"/api/ia/peso/resumen?tambo={TAMBO}&modo=calibrado").get_json()
        self.assertEqual((d["calibracion"]["pedida"], d["calibracion"]["valida"]), (True, False))
        self.assertIn("hacen falta", d["calibracion"]["motivo"])

    def test_la_decision_con_el_peso(self):
        hoy = datetime.date.today()
        filas = [{"vaca": v, "kg": kg, "fecha": (hoy - datetime.timedelta(days=d)).isoformat()} for v in range(1, 7) for d, kg in ((40, 600), (2, 570))]
        self.assertEqual(self.admin.post(f"/api/ia/peso/pesajes?tambo={TAMBO}", json={"filas": filas}).status_code, 200)
        with self.lotes():
            r = self.admin.get(f"/api/ia/peso/decision?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200, r.get_json())
        d = r.get_json()
        self.assertEqual((d["vacas_comparadas"], d["bajando_total"], d["lotes"][0]["estado"]), (6, 6, "baja"))
        for malo in ("dias=3", "dias=999", "dias=x", "perdida=0", "perdida=nan", "lote=99", "lote=x"):
            with self.subTest(malo=malo):
                self.assertEqual(self.admin.get(f"/api/ia/peso/decision?tambo={TAMBO}&{malo}").status_code, 400)

    def test_parametros_malos_son_400(self):
        for malo in ("dias=0", "dias=9999", "dias=x", "tolerancia=-1", "tolerancia=99", "modo=exacto"):
            with self.subTest(malo=malo):
                self.assertEqual(self.admin.get(f"/api/ia/peso/resumen?tambo={TAMBO}&{malo}").status_code, 400)

    def test_cargar_pesajes_por_texto_y_por_filas(self):
        hoy = datetime.date.today().isoformat()
        r = self.admin.post(f"/api/ia/peso/pesajes?tambo={TAMBO}", json={"texto": f"10 612,5 {hoy}\nabc 600\n11;540"})
        self.assertEqual(r.status_code, 200, r.get_json())
        d = r.get_json()
        self.assertEqual((d["guardados"], [x["fila"] for x in d["rechazados"]]), (2, [2]))
        r = self.admin.post(f"/api/ia/peso/pesajes?tambo={TAMBO}", json={"filas": [{"vaca": 12, "kg": 580, "fecha": hoy}]})
        self.assertEqual(r.get_json()["guardados"], 1)
        self.assertEqual(len(app.ia_peso.pesajes_de(TAMBO)), 3)

    def test_pesajes_mal_pedidos_son_400(self):
        for cuerpo in (None, [], {"texto": 5}, {"texto": ""}, {"filas": []}, {"texto": "x" * 200001}):
            with self.subTest(cuerpo=cuerpo if not cuerpo or len(str(cuerpo)) < 50 else "largo"):
                r = self.admin.post(f"/api/ia/peso/pesajes?tambo={TAMBO}", **({"json": cuerpo} if cuerpo is not None else {}))
                self.assertEqual(r.status_code, 400)
        self.assertEqual(app.ia_peso.pesajes_de(TAMBO), [])

    def test_los_pesajes_son_de_cada_tambo(self):
        self.admin.post(f"/api/ia/peso/pesajes?tambo={TAMBO}", json={"texto": "10 600"})
        self.assertEqual(app.ia_peso.pesajes_de(OTRO), [])


class QuienPuedeVerYCambiar(Base):
    PEDIDOS = (("get", "/api/ia/config", None), ("post", "/api/ia/config", {"cambios": {}}), ("post", "/api/ia/clave", None),
               ("get", "/api/ia/renguera", None), ("get", "/api/ia/renguera/lecturas", None),
               ("get", "/api/ia/renguera/lecturas.csv", None),
               ("get", "/api/ia/renguera/evolucion", None), ("get", "/api/ia/renguera/evolucion.csv", None),
               ("get", "/api/ia/score_corporal/resumen", None), ("get", "/api/ia/score_corporal/planilla.csv", None),
               ("get", "/api/ia/peso/resumen", None), ("get", "/api/ia/peso/decision", None), ("post", "/api/ia/peso/pesajes", {"texto": "10 600"}))

    def pedir(self, cliente, metodo, ruta, cuerpo):
        return getattr(cliente, metodo)(f"{ruta}?tambo={TAMBO}", **({"json": cuerpo} if cuerpo is not None else {}))

    def test_sin_sesion_es_401(self):
        for metodo, ruta, cuerpo in self.PEDIDOS:
            with self.subTest(ruta=ruta, metodo=metodo):
                self.assertEqual(self.pedir(self.publico, metodo, ruta, cuerpo).status_code, 401)

    def test_el_operario_y_el_del_checklist_no_pueden(self):
        for cliente in (self.operario, self.checklist):
            for metodo, ruta, cuerpo in self.PEDIDOS:
                with self.subTest(ruta=ruta, metodo=metodo):
                    self.assertEqual(self.pedir(cliente, metodo, ruta, cuerpo).status_code, 403)
        self.assertFalse(os.path.exists(ia_analiticas.RUTA))

    def test_el_administrador_de_otro_tambo_no_toca_este(self):
        ajeno = self.cliente("admin", [OTRO])
        for metodo, ruta, cuerpo in self.PEDIDOS:
            with self.subTest(ruta=ruta, metodo=metodo):
                self.assertEqual(self.pedir(ajeno, metodo, ruta, cuerpo).status_code, 403)
        self.assertFalse(os.path.exists(ia_analiticas.RUTA))
        propio = self.cliente("admin", [TAMBO])
        self.assertEqual(self.pedir(propio, "get", "/api/ia/config", None).status_code, 200)

    def test_un_tambo_borrado_corta_con_403(self):
        tambos.marcar_borrado(OTRO, "dueno")
        self.assertEqual(self.admin.get(f"/api/ia/config?tambo={OTRO}").status_code, 403)
        self.assertEqual(self.admin.post(f"/api/ia/clave?tambo={OTRO}").status_code, 403)

    def test_no_se_agregan_rutas_publicas_de_ia_fuera_del_ingreso(self):
        publicas = {regla.rule for regla in app.app.url_map.iter_rules()
                    if regla.rule.startswith("/api/ia/") and (regla.rule in app._RUTAS_PUBLICAS
                                                              or regla.rule.startswith("/api/ia/ingreso/"))}
        self.assertEqual(publicas, {"/api/ia/ingreso/<tambo>", "/api/ia/ingreso/<tambo>/config"})


class ElPanel(Base):
    def ver(self, tambo=TAMBO):
        r = self.admin.get(f"/api/ia/config?tambo={tambo}")
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def test_sin_nada_guardado_todo_apagado_y_con_lo_de_fabrica(self):
        v = self.ver()
        self.assertEqual(v["tambo"], TAMBO)
        self.assertIsNone(v["problema"])
        self.assertIsNone(v["contacto"])
        self.assertEqual([a["clave"] for a in v["catalogo"]], ["renguera", "celo", "mastitis", "score_corporal", "peso"])
        self.assertEqual([a["disponible"] for a in v["catalogo"]], [True, False, False, True, True])
        self.assertFalse(any(a["habilitada"] for a in v["config"]["analiticas"].values()))
        self.assertEqual(v["config"]["analiticas"]["renguera"]["parametros"],
                         {"score_alerta": 3, "pasadas_minimas": 2, "dias": 7, "confianza_minima": 60})
        self.assertEqual(v["config"]["equipo"], {"con_clave": False, "creada": None})
        self.assertTrue(v["ahora"])

    def test_enciende_la_renguera_con_sus_parametros_y_lo_devuelve_todo_para_pintar(self):
        r = self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={"cambios": {
            "renguera": {"habilitada": True, "parametros": {"score_alerta": "3,5", "dias": 10}}}})
        self.assertEqual(r.status_code, 200)
        renguera = r.get_json()["config"]["analiticas"]["renguera"]
        self.assertTrue(renguera["habilitada"])
        self.assertEqual(renguera["parametros"], {"score_alerta": 3.5, "pasadas_minimas": 2, "dias": 10, "confianza_minima": 60})
        self.assertEqual(sorted(renguera["personalizados"]), ["dias", "score_alerta"])
        self.assertEqual(self.ver()["config"]["analiticas"]["renguera"]["parametros"]["score_alerta"], 3.5)

    def test_los_que_todavia_no_estan_disponibles_no_se_encienden(self):
        for clave in ("celo", "mastitis"):
            with self.subTest(clave=clave):
                r = self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={"cambios": {clave: {"habilitada": True}}})
                self.assertEqual(r.status_code, 400)
                self.assertIn("todavía no está disponible", r.get_json()["error"])
        self.assertFalse(os.path.exists(ia_analiticas.RUTA))

    def test_lo_mal_pedido_es_400_con_el_motivo_y_no_guarda_nada(self):
        self.encender()
        casos = ({"renguera": {"parametros": {"dias": 999}}}, {"renguera": {"parametros": {"dias": "2,5"}}},
                 {"renguera": {"parametros": {"inventado": 1}}}, {"renguera": {"habilitada": "si"}}, {"vuelo": {}}, [], None, "x")
        for cambios in casos:
            with self.subTest(cambios=cambios):
                r = self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={"cambios": cambios})
                self.assertEqual(r.status_code, 400)
                self.assertTrue(r.get_json()["error"])
        self.assertEqual(self.ver()["config"]["analiticas"]["renguera"]["parametros"]["dias"], 7)
        self.assertTrue(self.ver()["config"]["analiticas"]["renguera"]["habilitada"])

    def test_sin_cuerpo_json_es_400(self):
        self.assertEqual(self.admin.post(f"/api/ia/config?tambo={TAMBO}", data="no es json", content_type="text/plain").status_code, 400)
        self.assertEqual(self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={}).status_code, 400)

    def test_un_archivo_danado_no_se_pisa_y_se_dice(self):
        with open(ia_analiticas.RUTA, "w", encoding="utf-8") as f:
            f.write("{esto no es json")
        self.assertIsNotNone(self.ver()["problema"])
        r = self.admin.post(f"/api/ia/config?tambo={TAMBO}", json={"cambios": {"renguera": {"habilitada": True}}})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.admin.post(f"/api/ia/clave?tambo={TAMBO}").status_code, 409)
        with open(ia_analiticas.RUTA, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{esto no es json")

    def test_cada_tambo_ve_lo_suyo(self):
        self.encender(TAMBO, dias=20)
        self.assertEqual(self.ver(OTRO)["config"]["analiticas"]["renguera"]["habilitada"], False)
        self.assertEqual(self.ver(OTRO)["config"]["analiticas"]["renguera"]["parametros"]["dias"], 7)
        self.assertEqual(self.ver(TAMBO)["config"]["analiticas"]["renguera"]["parametros"]["dias"], 20)

    def test_el_tambo_sale_del_pedido_o_del_cuerpo(self):
        r = self.admin.post("/api/ia/config", json={"tambo": OTRO, "cambios": {"renguera": {"habilitada": True}}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["tambo"], OTRO)
        self.assertFalse(self.ver(TAMBO)["config"]["analiticas"]["renguera"]["habilitada"])

    def test_la_configuracion_no_lleva_nunca_el_hash_de_la_clave(self):
        self.clave()
        with open(ia_analiticas.RUTA, encoding="utf-8") as f:
            hash_guardado = json.load(f)[TAMBO]["equipo"]["token_hash"]
        self.assertEqual(len(hash_guardado), 64)
        self.assertNotIn(hash_guardado, self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_data(as_text=True))
        self.assertNotIn("token_hash", self.admin.get(f"/api/ia/config?tambo={TAMBO}").get_data(as_text=True))

    def test_generar_la_clave_la_muestra_una_vez_y_sin_cache(self):
        r = self.admin.post(f"/api/ia/clave?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200)
        cuerpo = r.get_json()
        self.assertGreaterEqual(len(cuerpo["clave"]), 40)
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        self.assertTrue(cuerpo["config"]["equipo"]["con_clave"])
        self.assertNotIn(cuerpo["clave"], json.dumps(self.ver()))               # ya no vuelve a mostrarse
        with open(ia_analiticas.RUTA, encoding="utf-8") as f:
            self.assertNotIn(cuerpo["clave"], f.read())

    def test_el_panel_dice_cuando_hablo_el_equipo_por_ultima_vez_y_su_ultimo_problema(self):
        clave = self.clave()
        self.encender()
        self.mandar(self.evento(valor=9), clave=clave, equipo="jetson-1", modelo="m1")
        contacto = self.ver()["contacto"]
        self.assertEqual((contacto["equipo"], contacto["modelo"]), ("jetson-1", "m1"))
        self.assertIn("«valor»", contacto["ultimo_error"])
        self.assertLess(abs((datetime.datetime.fromisoformat(contacto["ultimo"]) - datetime.datetime.now()).total_seconds()), 5)


class LasVacasParaRevisar(Base):
    def test_apagado_no_dice_nada(self):
        self.assertEqual(self.renguera(), {"habilitada": False})

    def test_encendido_sin_datos(self):
        self.encender()
        r = self.renguera()
        self.assertTrue(r["habilitada"])
        self.assertEqual((r["pasadas"], r["vacas_medidas"], r["a_revisar"], r["a_revisar_total"]), (0, 0, [], 0))
        self.assertEqual(r["dias"], 7)

    def test_las_vacas_a_revisar_salen_de_lo_que_manda_el_equipo(self):
        clave = self.clave()
        self.encender()
        self.mandar(self.evento(animal=10, valor=4.0, momento=hace(days=2)), self.evento(animal=10, valor=3.5, momento=hace(hours=2)),
                    self.evento(animal=11, valor=4.5), self.evento(animal=12, valor=1.5), self.evento(animal=12, valor=1.0,
                                                                                                       momento=hace(hours=1)),
                    self.evento(animal=None, valor=5.0), clave=clave)
        r = self.renguera()
        self.assertEqual((r["pasadas"], r["vacas_medidas"], r["sin_identificar"]), (6, 3, 1))
        self.assertEqual([(v["vaca"], v["pasadas"], v["marcadas"], v["maximo"]) for v in r["a_revisar"]], [(10, 2, 2, 4.0)])

    def test_los_parametros_del_tambo_mandan(self):
        clave = self.clave()
        self.encender(pasadas_minimas=1, score_alerta=4)
        self.mandar(self.evento(animal=10, valor=4.5), self.evento(animal=11, valor=3.9), clave=clave)
        self.assertEqual([v["vaca"] for v in self.renguera()["a_revisar"]], [10])

    def test_cada_tambo_ve_solo_sus_vacas(self):
        clave_a, clave_b = self.clave(TAMBO), self.clave(OTRO)
        self.encender(TAMBO, pasadas_minimas=1)
        self.encender(OTRO, pasadas_minimas=1)
        self.mandar(self.evento(animal=10, valor=4.5), clave=clave_a, tambo=TAMBO)
        self.mandar(self.evento(animal=99, valor=4.5), clave=clave_b, tambo=OTRO)
        self.assertEqual([v["vaca"] for v in self.renguera(TAMBO)["a_revisar"]], [10])
        self.assertEqual([v["vaca"] for v in self.renguera(OTRO)["a_revisar"]], [99])

    def test_la_base_ocupada_es_503(self):
        self.encender()
        with mock.patch.object(ia_eventos, "renguera", side_effect=sqlite3.OperationalError("database is locked")):
            r = self.admin.get(f"/api/ia/renguera?tambo={TAMBO}")
        self.assertEqual(r.status_code, 503)


class LaPantalla(Base):
    """La pestaña «🧠 IA» y su tarjeta están en la página solo para quien administra."""

    def pagina(self, cliente):
        r = cliente.get(f"/?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200)
        return r.get_data(as_text=True)

    def test_el_administrador_la_tiene(self):
        html = self.pagina(self.admin)
        self.assertIn('data-tab="ia_analiticas"', html)
        self.assertIn('id="config-ia-analiticas-card"', html)
        self.assertEqual(len(re.findall(r'id="config-ia-analiticas-card"', html)), 1)
        for id_ in ("iaan-tambo", "iaan-aviso", "iaan-cuerpo", "iaan-equipo", "iaan-lista", "iaan-guardar", "iaan-estado"):
            self.assertIn(f'id="{id_}"', html)

    def test_el_operario_no_la_tiene(self):
        html = self.pagina(self.operario)
        self.assertNotIn('data-tab="ia_analiticas"', html)
        self.assertNotIn('id="config-ia-analiticas-card"', html)        # (el nombre sí está en el script común de la página)
        self.assertNotIn("/api/ia/clave", html)
        self.assertNotIn("iaan-", html)

    def test_la_pagina_no_confunde_la_ia_nueva_con_la_de_whatsapp(self):
        html = self.pagina(self.admin)
        self.assertEqual(len(re.findall(r'id="config-ia-whatsapp-card"', html)), 1)


if __name__ == "__main__":
    unittest.main()
