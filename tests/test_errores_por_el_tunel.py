"""Un error de LactIA tiene que llegar con su motivo también por la dirección pública (01/12/2026).

Cuando el programa contesta 502 o 504, Cloudflare pone en su lugar una página suya, y la pantalla mostraba «Respuesta inválida
del servidor» en vez de lo que había pasado (se vio en el gráfico de entrega de comida contra producción). Por el túnel esas
respuestas salen como 503, que Cloudflare deja pasar tal cual; en la red del tambo no cambia nada.

Sin red ni base: el proveedor de alimentación va de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_errores_por_el_tunel -v
"""
import unittest
from unittest import mock

import app

TUNEL = {"CF-Connecting-IP": "203.0.113.9"}      # lo agrega cloudflared a todo lo que entra por la dirección pública
MOTIVO = "MixerOne no contestó a tiempo."


class ProveedorQueFalla:
    NOMBRE = "MixerOne"

    def entregas_por_rodeo(self):
        raise RuntimeError(MOTIVO)


class TestPedidoDeVerdad(unittest.TestCase):
    """El pedido del gráfico, con el sistema de alimentación caído."""

    def setUp(self):
        app._cache.clear()
        self.addCleanup(app._cache.clear)
        parche = mock.patch.object(app.proveedores, "de", lambda tambo: ProveedorQueFalla())
        parche.start()
        self.addCleanup(parche.stop)
        self.client = app.app.test_client()
        with self.client.session_transaction() as s:
            s["rol"], s["usuario"] = "admin", "x"

    def pedir(self, **mas):
        return self.client.get("/api/alimentacion/entrega-vs-produccion", **mas)

    def test_por_la_direccion_publica_el_motivo_viaja_con_un_codigo_que_cloudflare_no_tapa(self):
        r = self.pedir(headers=TUNEL)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.get_json(), {"error": MOTIVO})

    def test_en_la_red_del_tambo_sigue_siendo_502(self):
        r = self.pedir()
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.get_json(), {"error": MOTIVO})


class TestQueCodigosSeCambian(unittest.TestCase):
    def responder(self, cuerpo, codigo):
        with app.app.test_request_context("/", headers=TUNEL):
            return app.app.process_response(app.app.make_response((cuerpo, codigo)))

    def test_el_504_tambien_se_cambia(self):
        self.assertEqual(self.responder({"error": "tardó"}, 504).status_code, 503)

    def test_los_demas_codigos_no_se_tocan(self):
        for codigo in (200, 202, 400, 401, 403, 404, 500, 503):
            with self.subTest(codigo=codigo):
                self.assertEqual(self.responder({"error": "x"}, codigo).status_code, codigo)

    def test_una_respuesta_sin_motivo_en_json_no_se_toca(self):
        """No hay nada que salvar: cambiarle el código solo escondería de dónde salió."""
        self.assertEqual(self.responder("<h1>Bad gateway</h1>", 502).status_code, 502)


if __name__ == "__main__":
    unittest.main()
