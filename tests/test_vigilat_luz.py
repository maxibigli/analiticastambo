"""Vigilat: la luz verde/roja (web y pantalla táctil), confirmar desde la pantalla y «Probar confirmación».

Todo contra archivos temporales, sin red y sin mandar nada real.

    C:\\Python314\\python.exe -m unittest tests.test_vigilat_luz -v
"""
import datetime
import os
import unittest
from unittest import mock

import pagina_web
import app
import iot_pantalla
import vigilante_estado as ve
import vigilat_acciones
import vigilat_config as vc
import vigilat_motor as motor
from tests.test_vigilat_api import TAMBO, Base as BaseApi
from tests.test_vigilat_motor import SABADO, Base as BaseMotor, DUENA, JUAN, T, en
from vigilat_estado import Estado


class TestSituacion(BaseMotor):
    def pendiente(self, creado=SABADO, tipo="comida_atrasada", estado_aviso="pendiente", requiere=1):
        return self.estado.crear_aviso({
            "creado": creado.isoformat(), "regla_id": "r", "regla_nombre": "Fallas", "tipo": tipo, "prioridad": 1,
            "texto": "algo", "audio": "", "urgente": 0, "requiere_conf": requiere, "espera_min": 10,
            "escalera": [["p:p1"]], "nivel": 1, "vence": None, "estado": estado_aviso})

    def test_apagado_detenido_y_ok(self):
        cfg = self.config(self.regla("a"), activo=False)
        self.assertEqual(motor.situacion(cfg, None, SABADO)["estado"], "apagado")
        cfg = self.config(self.regla("a"))
        self.assertEqual(motor.situacion(cfg, None, SABADO)["estado"], "detenido")
        self.assertEqual(motor.situacion(cfg, self.estado, SABADO)["estado"], "detenido")
        self.tick(cfg, SABADO)
        self.assertEqual(motor.situacion(cfg, self.estado, en(14))["estado"], "ok")
        self.assertEqual(motor.situacion(cfg, self.estado, en(16))["estado"], "detenido")

    def test_alarma_manda_sobre_todo_hasta_que_se_confirma(self):
        cfg = self.config(self.regla("a"), activo=False)
        i = self.pendiente()
        self.pendiente(estado_aviso="avisado", requiere=0)             # uno que no pide confirmar no prende la luz
        s = motor.situacion(cfg, self.estado, en(1))
        self.assertEqual((s["estado"], s["texto"], len(s["avisos"])), ("alarma", "1 aviso sin confirmar", 1))
        self.assertEqual(s["avisos"][0]["cuando"], "sábado 28/11 09:00")
        self.estado.confirmar(i, "Juan", "enlace", en(2))
        self.assertEqual(motor.situacion(cfg, self.estado, en(3))["estado"], "apagado")

    def test_sin_confirmar_sigue_en_rojo_unos_dias_y_despues_no(self):
        cfg = self.config(self.regla("a"))
        self.pendiente(estado_aviso="sin_confirmar")
        s = motor.situacion(cfg, self.estado, SABADO + datetime.timedelta(days=6))
        self.assertTrue(s["avisos"][0]["sin_confirmar"])
        s = motor.situacion(cfg, self.estado, SABADO + datetime.timedelta(days=8))
        self.assertNotEqual(s["estado"], "alarma")


class TestProbarConfirmacion(BaseMotor):
    def probar(self, cfg, persona="p1", disponibles=None):
        self.acciones.disponibles = lambda: disponibles or {"whatsapp": True, "telegram": True, "correo": True}
        return motor.probar_confirmacion(cfg, "ponderosa", persona, self.estado, SABADO, self.acciones, self.bitacora)

    def test_manda_ya_con_enlace_aunque_este_apagado_y_deja_la_luz_en_rojo(self):
        cfg = self.config(self.regla("a"), activo=False)
        r = self.probar(cfg)
        self.assertEqual(r["resultados"], [{"canal": "whatsapp", "ok": True, "detalle": "enviado"}])
        mensaje = self.acciones.a(JUAN["whatsapp"])[0]
        for parte in ("Prueba de confirmación", "/vigilat/c/", f"OK {r['aviso']}"):
            self.assertIn(parte, mensaje)
        self.assertEqual(motor.situacion(cfg, self.estado, en(1))["estado"], "alarma")
        respuesta = motor.confirmar_por_respuesta(cfg, self.estado, JUAN["whatsapp"], f"ok {r['aviso']}", en(2),
                                                  self.bitacora)
        self.assertIn("Confirmado", respuesta)
        self.assertEqual(motor.situacion(cfg, self.estado, en(3))["estado"], "apagado")
        self.assertIn("Prueba de confirmación para Juan", self.bitacora.registros[1])

    def test_el_motor_no_la_vuelve_a_mandar_ni_la_escala(self):
        cfg = self.config(self.regla("a"))
        self.probar(cfg)
        for m in (1, 29, 31, 60):
            self.tick(cfg, en(m))
        self.assertEqual(len(self.acciones.mensajes), 1)
        self.assertEqual(self.acciones.a(DUENA["whatsapp"]), [])
        self.assertEqual(self.estado.aviso(1)["estado"], "avisado")

    def test_sin_confirmar_deja_de_contar_a_los_30_minutos_aunque_el_motor_no_corra(self):
        cfg = self.config(self.regla("a"), activo=False)
        self.probar(cfg)
        self.assertEqual(motor.situacion(cfg, self.estado, en(29))["estado"], "alarma")
        self.assertEqual(motor.situacion(cfg, self.estado, en(31))["estado"], "apagado")

    def test_dice_por_que_no_salio_y_no_lo_reintenta(self):
        cfg = self.config(self.regla("a"))
        r = self.probar(cfg, disponibles={"whatsapp": False})
        self.assertEqual(r["resultados"][0]["ok"], False)
        self.assertIn("no está configurado", r["resultados"][0]["detalle"])
        self.tick(cfg, en(10))
        self.assertEqual(self.acciones.mensajes, [])
        self.assertEqual(self.estado.envios_de(1)[0]["estado"], "fallido")

    def test_persona_que_no_sirve(self):
        cfg = self.config(self.regla("a"), personas=({**JUAN, "activa": False},))
        for persona in ("p1", "p9", ""):
            with self.assertRaises(ValueError):
                self.probar(cfg, persona)
        self.assertEqual(self.estado.historial(SABADO.date(), SABADO.date()), [])


class TestRutas(BaseApi):
    TUNEL = {"CF-Connecting-IP": "200.1.2.3"}

    def test_la_luz_de_la_web_es_para_quien_inicio_sesion(self):
        self.aviso()
        for cliente in (self.admin, self.operario):
            d = cliente.get("/api/vigilat/situacion").get_json()
            self.assertEqual((d["estado"], len(d["avisos"])), ("alarma", 1))
        self.assertEqual(self.anonimo.get("/api/vigilat/situacion").status_code, 401)

    def test_mirar_no_crea_la_base(self):
        self.assertEqual(self.admin.get("/api/vigilat/situacion").get_json()["estado"], "apagado")
        self.assertFalse(os.path.exists(ve.RUTA_DB))

    def test_pantalla_ve_y_confirma_solo_desde_la_red_del_tambo(self):
        estado, i, llave = self.aviso(texto="🔧 Fallas: puesto 39 → 87 (−5)\n• Puesto 21")
        r = self.anonimo.get("/api/iot/pantalla/vigilat?tambo=ponderosa")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertEqual((d["estado"], d["total"], d["avisos"][0]["id"]), ("alarma", 1, i))
        self.assertEqual(d["avisos"][0]["texto"], "Fallas: puesto 39 -> 87 (-5)\n- Puesto 21")
        self.assertNotIn(llave, r.get_data(as_text=True))
        self.assertEqual(self.anonimo.get("/api/iot/pantalla/vigilat", headers=self.TUNEL).status_code, 403)
        ruta = "/api/iot/pantalla/vigilat/confirmar"
        self.assertEqual(self.anonimo.post(ruta, json={"id": i}, headers=self.TUNEL).status_code, 403)
        self.assertEqual(estado.aviso(i)["estado"], "pendiente")
        for malo in ({}, {"id": "1"}, {"id": True}, {"id": -1}, {"id": 2 ** 70}):
            self.assertEqual(self.anonimo.post(ruta, json=malo).status_code, 400, malo)
        self.assertEqual(self.anonimo.post(ruta, json={"id": i}).status_code, 200)
        a = estado.aviso(i)
        self.assertEqual((a["confirmado_por"], a["confirmado_via"]), ("Pantalla del tambo", "pantalla táctil"))
        self.assertEqual(self.anonimo.post(ruta, json={"id": i}).status_code, 409)

    def test_la_pantalla_no_puede_confirmar_lo_que_no_pide_confirmacion(self):
        _e, i, _l = self.aviso(requiere=False)
        r = self.anonimo.post("/api/iot/pantalla/vigilat/confirmar", json={"id": i})
        self.assertEqual(r.status_code, 409)

    def test_probar_confirmacion_usa_la_lista_guardada(self):
        vc.guardar(self.config())
        with mock.patch.object(vigilat_acciones, "disponibles", return_value={"whatsapp": True}), \
                mock.patch.object(vigilat_acciones, "enviar") as enviar:
            r = self.admin.post("/api/vigilat/probar_confirmacion", json={"persona": "p1"})
            self.assertEqual(self.admin.post("/api/vigilat/probar_confirmacion", json={"persona": "p9"}).status_code,
                             400)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(r.get_json()["resultados"][0]["ok"])
        self.assertEqual(enviar.call_count, 1)
        self.assertEqual(self.admin.get("/api/vigilat/situacion").get_json()["estado"], "alarma")
        self.assertEqual(self.operario.post("/api/vigilat/probar_confirmacion", json={"persona": "p1"}).status_code, 403)

    def test_las_pantallas_incluyen_la_luz_y_el_boton(self):
        pagina = pagina_web.unir(self.admin.get("/").get_data(as_text=True))
        for parte in ('id="vg-luz"', "window.vigilatLuz", "data-probar-confirmacion"):
            self.assertIn(parte, pagina)
        self.assertIn('id="vg-luz"', pagina_web.unir(self.operario.get("/").get_data(as_text=True)))


class TestTamano(unittest.TestCase):
    def test_el_peor_caso_entra_en_la_memoria_de_la_pantalla(self):
        # La placa junta la respuesta en 16 KB (VIGILAT_RESP_MAX) y cada texto en bytes UTF-8: todo con acentos, que en
        # el JSON viajan como \u00e1 (6 bytes) y en la placa ocupan 2.
        avisos = [{"id": 999999999, "regla": "á" * 200, "cuando": "á" * 200, "texto": "á" * 2000}] * 9
        with app.app.test_request_context():
            cuerpo = app.jsonify(iot_pantalla.vigilat({"estado": "alarma", "texto": "á" * 200, "avisos": avisos}))
        self.assertLess(len(cuerpo.get_data()), 16 * 1024)
        a = cuerpo.get_json()["avisos"][0]
        for campo, bytes_en_la_placa in (("titulo", 128), ("cuando", 84), ("texto", 448)):
            self.assertLess(len(a[campo].encode("utf-8")), bytes_en_la_placa, campo)


class TestTextoDePantalla(unittest.TestCase):
    def test_sin_emojis_con_acentos_y_recortado(self):
        self.assertEqual(iot_pantalla.texto_pantalla("👁 Ordeño «peor» — sábado\n\n  📉 −5 %… "),
                         "Ordeño «peor» - sábado\n-5 %...")
        largo = iot_pantalla.texto_pantalla("á" * 500)
        self.assertEqual((len(largo), largo[-3:]), (220, "..."))

    def test_como_mucho_cinco_avisos(self):
        avisos = [{"id": i, "regla": "R", "cuando": "c", "texto": "t"} for i in range(9)]
        d = iot_pantalla.vigilat({"estado": "alarma", "texto": "9 avisos sin confirmar", "avisos": avisos})
        self.assertEqual((d["total"], len(d["avisos"])), (9, 5))


if __name__ == "__main__":
    unittest.main()
