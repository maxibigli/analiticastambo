# -*- coding: utf-8 -*-
"""Mandar una respuesta del chat: el correo (sin red, con un `smtplib.SMTP` de mentira) y el texto para WhatsApp (JavaScript real en Node).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_respuesta_correo -v
"""
import base64
import email
import email.policy
import os
import smtplib
import unittest
from unittest import mock

import app
import auth
import correo
import respuesta_correo as RC
from tests.test_consultas_pantalla import EL_AGENTE, ConsultasEIA
from tests.test_repro_resultados import NODE

TAMBO = "lamartina_local"
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40
SMTP = {"SMTP_HOST": "smtp.prueba", "SMTP_USUARIO": "lactia@prueba.test", "SMTP_PASSWORD": "x", "SMTP_DESTINO": "alertas@prueba.test"}
RESPUESTA = ("## Cómo viene\nLa rutina viene **bien** <script>x</script>\n\n[[g1]]\n\n| Día | Puntos |\n|---|---|\n| Lun 21 | 95 |\n| Mar 22 | 94 |\n\n"
             "- Mirá la madrugada\n- Y la tarde\n\n[[g9]]")


def cuerpo(**cambios):
    return {"para": "socio@prueba.test", "pregunta": "¿Cómo anda\r\nBcc: otro@x.test la rutina?", "respuesta": RESPUESTA,
            "graficos": [{"id": "g1", "titulo": "Forzadas <b>", "aviso": "Ojo", "png": base64.b64encode(PNG).decode()},
                         {"id": "g2", "titulo": "Suelto", "aviso": "", "png": base64.b64encode(PNG).decode()}], **cambios}


class Correo(unittest.TestCase):
    def setUp(self):
        self.smtp = mock.MagicMock()
        self.smtp.__enter__.return_value = self.smtp
        self.smtp.__exit__.return_value = False
        for p in (mock.patch.dict(os.environ, SMTP), mock.patch.object(correo.smtplib, "SMTP", return_value=self.smtp),
                  mock.patch.object(app, "_warmup", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)
        auth._intentos_fallidos.clear()

    def pedir(self, datos, rol="admin"):
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = "prueba", rol
        return c.post(f"/api/agente/correo?tambo={TAMBO}", json=datos)

    def test_sale_a_la_direccion_escrita_con_tabla_y_graficos(self):
        r = self.pedir(cuerpo())
        self.assertEqual((r.status_code, r.get_json()), (200, {"ok": True, "para": "socio@prueba.test"}))
        (_, destinos, crudo), _ = self.smtp.sendmail.call_args
        self.assertEqual(destinos, ["socio@prueba.test"])
        m = email.message_from_string(crudo, policy=email.policy.default)
        self.assertIsNone(m["Bcc"])                                # un salto de línea en la pregunta no agrega cabeceras
        self.assertIn("¿Cómo anda Bcc: otro@x.test la rutina?", m["Subject"])
        html = m.get_body(("html",)).get_content()
        self.assertNotIn("<script>", html)
        self.assertNotIn("Forzadas <b>", html)
        self.assertIn("<b>bien</b>", html)
        self.assertIn('text-align:right">95</td>', html)
        self.assertIn("<li>Y la tarde</li>", html)
        self.assertLess(html.index("cid:g1"), html.index("Lun 21"))  # donde lo puso el texto
        self.assertLess(html.index("Lun 21"), html.index("cid:g2"))  # el que no tiene lugar, al final
        self.assertNotIn("[[", html)
        self.assertIn("Ojo", html)
        imagenes = {p["Content-ID"]: p.get_content() for p in m.walk() if p.get_content_type() == "image/png"}
        self.assertEqual(imagenes, {"<g1>": PNG, "<g2>": PNG})
        plano = m.get_body(("plain",)).get_content()
        self.assertIn("(Gráfico: Forzadas <b>)", plano)
        self.assertNotIn("**", plano)

    def test_sin_graficos_tambien_sale(self):
        self.assertEqual(self.pedir(cuerpo(graficos=[], respuesta="Todo bien.")).status_code, 200)

    def test_lo_que_no_sirve_se_rechaza_sin_mandar(self):
        g = cuerpo()["graficos"][0]
        for cambio in ({"para": ""}, {"para": "a@b.com, c@d.com"}, {"para": "a@b.com\nBcc: c@d.com"}, {"para": None}, {"respuesta": " "}, {"respuesta": ["x"]},
                       {"respuesta": "x" * (RC.MAX_TEXTO + 1)}, {"graficos": "x"}, {"graficos": [g, g]}, {"graficos": [dict(g, id='g1"')]},
                       {"graficos": [dict(g, png="no es base64")]}, {"graficos": [dict(g, png=base64.b64encode(b"<svg>").decode())]}):
            with self.subTest(cambio=str(cambio)[:60]):
                self.assertEqual(self.pedir(cuerpo(**cambio)).status_code, 400)
        self.assertFalse(self.smtp.sendmail.called)

    def test_solo_administradores(self):
        self.assertIn(self.pedir(cuerpo(), rol="operario").status_code, (302, 403))
        self.assertFalse(self.smtp.sendmail.called)

    def test_sin_correo_configurado_lo_dice(self):
        with mock.patch.dict(os.environ, {"SMTP_HOST": ""}):
            r = self.pedir(cuerpo())
        self.assertEqual(r.status_code, 503)
        self.assertIn("no está configurado", r.get_json()["error"])

    def test_una_falla_distingue_si_pudo_haber_salido_y_no_cuenta_el_detalle(self):
        for falla, dice in ((smtplib.SMTPRecipientsRefused({"a": (550, b"secreto")}), "no salió"), (smtplib.SMTPServerDisconnected("secreto"), "puede haber llegado")):
            self.smtp.sendmail.side_effect = falla
            r = self.pedir(cuerpo())
            self.assertEqual(r.status_code, 502)
            self.assertIn(dice, r.get_json()["error"])
            self.assertNotIn("secreto", r.get_json()["error"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Whatsapp(unittest.TestCase):
    correr = ConsultasEIA.correr

    def test_el_texto_se_lee_en_un_chat(self):
        import json
        r = self.correr("""const r = %s; r.texto = r.respuesta; r.pregunta = '¿Cómo viene?';
            console.log(JSON.stringify([agenteTexto(r), agenteTexto(r, { negrita: '' }), agenteTexto({ ...r, texto: 'renglón\\n'.repeat(900) })]));""" % json.dumps(EL_AGENTE))
        self.assertTrue(r[0].startswith("*LactIA*\n¿Cómo viene?"))
        self.assertIn("*Cómo viene la leche*", r[0])
        self.assertIn("*38,4 kg por vaca*", r[0])
        self.assertIn("- *1835*: Kg por día 22,1; Motivo Bajó más de un tercio", r[0])
        self.assertIn("(Gráfico «Kg por vaca»: se ve en LactIA)", r[0])
        for feo in ("**", "[[", "|", "##"):
            self.assertNotIn(feo, r[0])
        self.assertNotIn("*", r[1])
        self.assertLess(len(r[2]), 3100)
        self.assertTrue(r[2].endswith("renglón\n\n(Sigue en LactIA: la respuesta es más larga.)"))


if __name__ == "__main__":
    unittest.main()
