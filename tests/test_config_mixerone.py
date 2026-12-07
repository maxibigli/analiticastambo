"""⚙ Configuración › Alimentación: el usuario, la contraseña y el establecimiento de MixerOne de cada tambo.

Pedido del tambo (07/12/2026): cargarlos ahí, por tambo, para sumar a La Martina y a San José cada uno por separado.
Sin red ni base: MixerOne va de mentira y la configuración, en una carpeta temporal.

    C:\\Python314\\python.exe -m unittest tests.test_config_mixerone -v
"""
import os
import tempfile
import unittest
from unittest import mock

import app
import configuracion_tambo
from proveedores import mixerone

app._warmup = lambda *a, **k: None

URL = "/api/configuracion"
URL_ESTABLECIMIENTOS = "/api/configuracion/mixerone/establecimientos"


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.entorno = {}                                       # las variables del servidor, de mentira
        for objeto, nombre, valor in ((configuracion_tambo, "_RUTA", os.path.join(carpeta.name, "cfg.json")),
                                      (mixerone, "_variable", self.entorno.get),
                                      (app, "_cache", {}), (app, "_fallos", {})):
            parche = mock.patch.object(objeto, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        self.client = app.app.test_client()
        with self.client.session_transaction() as s:
            s["rol"], s["usuario"] = "admin", "x"

    def guardar(self, tambo="lamartina_local", **datos):
        return self.client.post(f"{URL}?tambo={tambo}", json=datos)

    def leer(self, tambo="lamartina_local"):
        return self.client.get(f"{URL}?tambo={tambo}").get_json()["config"]

    def guardado(self, tambo="lamartina_local"):
        cfg = configuracion_tambo.config_de(tambo)
        return cfg.get("mixerone_usuario"), cfg.get("mixerone_contrasena"), cfg.get("mixerone_cliente")


class TestGuardar(Base):
    def test_se_guarda_por_tambo_y_la_contrasena_no_vuelve_al_navegador(self):
        r = self.guardar(mixerone_usuario=" martina@lm ", mixerone_contrasena="secreta-lm", mixerone_cliente="801")
        self.assertEqual(r.status_code, 200)
        leido = self.client.get(f"{URL}?tambo=lamartina_local")
        for respuesta in (r, leido):
            cfg = respuesta.get_json()["config"]
            self.assertNotIn("mixerone_contrasena", cfg)
            self.assertTrue(cfg.get("mixerone_contrasena_configurada"))
            self.assertEqual((cfg.get("mixerone_usuario"), cfg.get("mixerone_cliente")), ("martina@lm", "801"))
            self.assertNotIn("secreta-lm", respuesta.get_data(as_text=True))
        self.assertEqual(self.guardado(), ("martina@lm", "secreta-lm", "801"))
        self.assertEqual(self.guardado("ponderosa"), (None, None, None))          # el otro tambo, intacto

    def test_la_contrasena_en_blanco_conserva_la_guardada(self):
        self.guardar(mixerone_usuario="martina", mixerone_contrasena="secreta-lm")
        self.guardar(mixerone_usuario="martina", mixerone_contrasena=None, mixerone_cliente="801")
        self.assertEqual(self.guardado(), ("martina", "secreta-lm", "801"))

    def test_al_borrar_el_usuario_se_borra_tambien_la_contrasena(self):
        """Es la forma de volver a la cuenta del servidor: una contraseña suelta dejaría al tambo sin ninguna."""
        self.guardar(mixerone_usuario="martina", mixerone_contrasena="secreta-lm")
        self.assertEqual(self.guardado(), ("martina", "secreta-lm", None))
        r = self.guardar(mixerone_usuario=None, mixerone_contrasena=None)
        self.assertFalse(r.get_json()["config"].get("mixerone_contrasena_configurada"))
        self.assertEqual(self.guardado(), (None, None, None))

    def test_guardar_otra_cosa_no_toca_la_cuenta(self):
        self.guardar(mixerone_usuario="martina", mixerone_contrasena="secreta-lm", mixerone_cliente="801")
        self.guardar(personas=4)
        self.assertEqual(self.guardado(), ("martina", "secreta-lm", "801"))

    def test_el_establecimiento_es_el_numero_de_mixerone(self):
        r = self.guardar(mixerone_cliente="Cereigido La Martina")
        self.assertEqual(r.status_code, 400)
        self.assertIn("número", r.get_json()["error"])
        self.assertEqual(self.guardado(), (None, None, None))
        self.assertEqual(self.guardar(mixerone_cliente=" 801 ").get_json()["config"].get("mixerone_cliente"), "801")


class TestLoCalculado(Base):
    """Lo que ya se calculó con la cuenta o el establecimiento de antes no puede seguir en pantalla."""

    def sembrar(self):
        for tambo in ("lamartina_local", "ponderosa"):
            app._cache[f"{tambo}:alim_tablero"] = (0, {"de_antes": True})
            app._fallos[f"{tambo}:alim_tablero"] = (2, 0)

    def test_al_cambiar_la_cuenta_el_establecimiento_o_el_sistema_se_tira_lo_del_tambo(self):
        for cambio in ({"mixerone_usuario": "martina", "mixerone_contrasena": "secreta-lm"},
                       {"mixerone_contrasena": "otra"},
                       {"mixerone_cliente": "801"},
                       {"sistema_alimentacion": "mixerone"}):
            with self.subTest(cambio=sorted(cambio)):
                self.sembrar()
                self.assertEqual(self.guardar(**cambio).status_code, 200)
                self.assertNotIn("lamartina_local:alim_tablero", app._cache)
                self.assertNotIn("lamartina_local:alim_tablero", app._fallos)    # que pruebe ya, no en diez minutos
                self.assertIn("ponderosa:alim_tablero", app._cache)
                self.assertIn("ponderosa:alim_tablero", app._fallos)

    def test_si_no_cambia_nada_de_eso_se_conserva(self):
        self.guardar(mixerone_usuario="martina", mixerone_contrasena="secreta-lm", mixerone_cliente="801")
        self.sembrar()
        self.guardar(mixerone_usuario="martina", mixerone_contrasena=None, mixerone_cliente="801", personas=4)
        self.assertIn("lamartina_local:alim_tablero", app._cache)


class TestLoQueMuestra(Base):
    def test_dice_que_sistema_y_que_cuenta_usa_cada_tambo(self):
        self.entorno.update({mixerone.VAR_USUARIO: "u", mixerone.VAR_PASSWORD: "p",
                             "MIXERONE_CLIENTE_PONDEROSA": "623"})
        pp, sj = self.leer("ponderosa"), self.leer("san_jose")
        self.assertEqual((pp.get("sistema_alimentacion_por_defecto"), sj.get("sistema_alimentacion_por_defecto")),
                         ("haasten", "mixerone"))
        self.assertEqual((pp.get("mixerone_cuenta"), pp.get("mixerone_cliente_variable")), ("entorno", "623"))
        self.assertIsNone(sj.get("mixerone_cliente_variable"))
        self.guardar("san_jose", mixerone_usuario="sj", mixerone_contrasena="x")
        self.assertEqual(self.leer("san_jose").get("mixerone_cuenta"), "tambo")
        self.entorno.clear()
        self.assertIsNone(self.leer("ponderosa").get("mixerone_cuenta"))


class TestEstablecimientos(Base):
    def pedir(self, establecimientos):
        with mock.patch.object(mixerone, "establecimientos", establecimientos, create=True):
            return self.client.get(f"{URL_ESTABLECIMIENTOS}?tambo=lamartina_local")

    def test_lista_los_de_la_cuenta_del_tambo(self):
        pedidos = []
        r = self.pedir(lambda tambo: pedidos.append(tambo) or [{"id": "801", "nombre": "La Martina"}])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["establecimientos"], [{"id": "801", "nombre": "La Martina"}])
        self.assertEqual(pedidos, ["lamartina_local"])

    def test_si_mixerone_no_deja_entrar_muestra_el_motivo(self):
        def falla(tambo):
            raise mixerone.MixerOneError("MixerOne rechazó el login (HTTP 401).")

        r = self.pedir(falla)
        self.assertEqual(r.status_code, 502)
        self.assertIn("401", r.get_json()["error"])

    def test_es_solo_para_administradores(self):
        with self.client.session_transaction() as s:
            s["rol"] = "operario"
        r = self.pedir(lambda tambo: self.fail("no tiene que entrar a MixerOne"))
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
