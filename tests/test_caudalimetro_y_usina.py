# -*- coding: utf-8 -*-
"""Caudalímetro y Usina láctea son dos sectores de ⚙ Configuración, cada uno con su cuenta y su «Probar» (28/12/2026).

Sin red ni base: Milky y La Serenísima van de mentira.

    python -X utf8 -m unittest tests.test_caudalimetro_y_usina -v
"""
import os
import tempfile
import threading
import unittest
from unittest import mock

import pagina_web

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
import cicla
import configuracion_tambo
import laserenisima
from rutas import administracion

URL, PROBAR = "/api/configuracion", "/api/configuracion/probar/"
PO, LM, SJ = "ponderosa", "lamartina_local", "san_jose"


def carga(litros=23500):
    return cicla._carga_desde_api({"Id": 1, "FechaIni": "2026-12-27T07:20:00", "LitrosTotal": litros,
                                   "LitrosEstimados": litros, "Tambo": 5003, "TempPromedio": 3.0})


class Respuesta:
    def __init__(self, estado, cuerpo):
        self.status_code, self._cuerpo, self.text = estado, cuerpo, str(cuerpo)

    def json(self):
        return self._cuerpo


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.parchar(configuracion_tambo, "_RUTA", os.path.join(carpeta.name, "cfg.json"))
        self.parchar(cicla, "credenciales", lambda: ("del-servidor", "clave-del-servidor"))
        self.parchar(laserenisima, "cuenta_del_entorno", lambda: ("laser-servidor", "clave-laser"))
        self.parchar(cicla, "_token_cache", {})
        self.parchar(cicla.requests, "post", mock.Mock(side_effect=AssertionError("salió a la red")))
        self.parchar(cicla.requests, "get", mock.Mock(side_effect=AssertionError("salió a la red")))
        self.parchar(app, "_warmup", lambda *a, **k: None)
        for nombre in ("_cache", "_fallos"):
            self.parchar(app, nombre, {})
        self.client = app.app.test_client()
        with self.client.session_transaction() as s:
            s["rol"], s["usuario"] = "admin", "x"

    def parchar(self, objeto, nombre, valor):
        parche = mock.patch.object(objeto, nombre, valor)
        parche.start()
        self.addCleanup(parche.stop)
        return valor

    def guardar(self, tambo=LM, **datos):
        r = self.client.post(f"{URL}?tambo={tambo}", json=datos)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r

    def probar(self, sector, tambo=LM, **datos):
        return self.client.post(f"{PROBAR}{sector}?tambo={tambo}", json=datos)


class TestCuentaDelCaudalimetro(Base):
    def test_sin_cuenta_propia_sigue_la_del_servidor(self):
        self.assertEqual(app._conexion_milky(PO), (("del-servidor", "clave-del-servidor"), None))

    def test_la_propia_manda_y_a_medias_no_se_completa(self):
        self.guardar(caudalimetro="cicla", milky_usuario="martina")
        cuenta, motivo = app._conexion_milky(LM)
        self.assertIsNone(cuenta)
        self.assertIn("falta la contraseña", motivo)
        self.guardar(milky_contrasena="secreta")
        self.assertEqual(app._conexion_milky(LM), (("martina", "secreta"), None))
        self.assertEqual(app._conexion_milky(PO)[0][0], "del-servidor")

    def test_un_tambo_sin_caudalimetro_no_ve_las_cargas_de_otro(self):
        r = self.client.get(f"/api/cicla/cargas?tambo={SJ}")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Caudalímetro", r.get_json()["error"])

    def test_cada_tambo_ve_sus_cargas_con_el_mismo_rango(self):
        self.guardar(caudalimetro="cicla", milky_usuario="martina", milky_contrasena="secreta")
        self.parchar(cicla, "obtener_cargas", lambda d, h, u, p: ([carga(1000 if u == "martina" else 2000)], False))
        litros = [self.client.get(f"/api/cicla/cargas?desde=2026-12-20&hasta=2026-12-28&tambo={t}")
                  .get_json()["cargas"][0]["lts_cicla"] for t in (PO, LM, PO)]
        self.assertEqual(litros, [2000, 1000, 2000])

    def test_la_contrasena_no_vuelve_y_borrar_el_usuario_la_borra(self):
        r = self.guardar(milky_usuario="martina", milky_contrasena="secreta-mk")
        self.assertNotIn("secreta-mk", r.get_data(as_text=True))
        cfg = r.get_json()["config"]
        self.assertEqual((cfg["milky_contrasena_configurada"], cfg["milky_cuenta"]), (True, "tambo"))
        self.guardar(milky_usuario="martina", milky_contrasena=None)
        self.assertEqual(configuracion_tambo.config_de(LM)["milky_contrasena"], "secreta-mk")
        self.guardar(milky_usuario=None, milky_contrasena=None)
        self.assertIsNone(configuracion_tambo.config_de(LM)["milky_contrasena"])

    def test_cambiar_la_cuenta_tira_lo_guardado_de_ese_tambo(self):
        app._cache[f"{LM}:cicla:a:b"] = app._cache[f"{PO}:cicla:a:b"] = (0, {})
        self.guardar(milky_usuario="martina", milky_contrasena="secreta")
        self.assertNotIn(f"{LM}:cicla:a:b", app._cache)
        self.assertIn(f"{PO}:cicla:a:b", app._cache)

    def test_la_cuenta_la_cambia_solo_el_superadministrador(self):
        self.parchar(administracion.auth, "es_superadmin", lambda: False)
        r = self.client.post(f"{URL}?tambo={LM}", json={"milky_usuario": "otro"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.probar("caudalimetro", caudalimetro="cicla").status_code, 403)


class TestProbar(Base):
    def test_prueba_lo_escrito_sin_guardarlo(self):
        visto = self.parchar(cicla, "probar", mock.Mock(return_value="Conectó."))
        d = self.probar("caudalimetro", caudalimetro="cicla", milky_usuario="nuevo", milky_contrasena="clave").get_json()
        visto.assert_called_once_with("nuevo", "clave")
        self.assertEqual(d, {"ok": True, "texto": "Conectó. Falta guardar la configuración."})
        self.assertIsNone(configuracion_tambo.config_de(LM)["milky_usuario"])

    def test_la_contrasena_en_blanco_es_la_guardada(self):
        self.guardar(caudalimetro="cicla", milky_usuario="martina", milky_contrasena="secreta")
        visto = self.parchar(cicla, "probar", mock.Mock(return_value="Conectó."))
        d = self.probar("caudalimetro", caudalimetro="cicla", milky_usuario="martina", milky_contrasena=None).get_json()
        visto.assert_called_once_with("martina", "secreta")
        self.assertEqual(d["texto"], "Conectó.")

    def test_sin_usuario_prueba_la_del_servidor(self):
        self.guardar(caudalimetro="cicla", milky_usuario="martina", milky_contrasena="secreta")
        visto = self.parchar(cicla, "probar", mock.Mock(return_value="Conectó."))
        self.probar("caudalimetro", caudalimetro="cicla", milky_usuario=None, milky_contrasena=None)
        visto.assert_called_once_with("del-servidor", "clave-del-servidor")

    def test_los_despachos_de_delpro(self):
        self.parchar(administracion.despachos_delpro, "obtener_cargas", lambda *a: ([], False))
        d = self.probar("caudalimetro", caudalimetro="delpro").get_json()
        self.assertTrue(d["ok"])
        self.assertIn("no tiene despachos", d["texto"])

    def test_la_usina(self):
        visto = self.parchar(laserenisima, "obtener_periodos", mock.Mock(return_value={
            "anterior": [{"fecha": "1/11/2026"}], "actual": [{"fecha": "20/12/2026"}]}))
        d = self.probar("usina", usina_lactea="la_serenisima", laser_usuario="u", laser_contrasena="p",
                        laser_tambo="2001").get_json()
        self.assertEqual(visto.call_args.args[:3], ("u", "p", "2001"))
        self.assertIn("2 entregas del tambo 2001, del 1/11/2026 al 20/12/2026", d["texto"])

    def test_la_ponderosa_sin_tocar_nada_no_dice_que_falta_guardar(self):
        self.parchar(laserenisima, "probar", lambda cx: f"Tambo {cx['tambo']}.")
        d = self.probar("usina", PO, usina_lactea="la_serenisima", laser_usuario=None, laser_contrasena=None,
                        laser_tambo=None).get_json()
        self.assertEqual(d, {"ok": True, "texto": "Tambo 1565."})

    def test_usina_sin_entregas_manda_a_revisar_el_numero(self):
        self.parchar(laserenisima, "obtener_periodos", lambda *a: {"anterior": [], "actual": []})
        self.assertIn("Revisá el número", laserenisima.probar({"usuario": "u", "password": "p", "tambo": "9"}))

    def test_los_fallos_dicen_el_motivo_y_nunca_la_clave(self):
        casos = (("usina", {"usina_lactea": "la_serenisima"}, "número de tambo"),
                 ("usina", {"usina_lactea": "la_serenisima", "laser_tambo": "x"}, "es un número"),
                 ("caudalimetro", {"caudalimetro": "cicla", "milky_usuario": "u"}, "falta la contraseña"))
        for sector, datos, motivo in casos:
            with self.subTest(motivo=motivo):
                r = self.probar(sector, **datos)
                self.assertEqual((r.status_code, r.get_json()["ok"]), (200, False))
                self.assertIn(motivo, r.get_json()["texto"])
        self.parchar(cicla, "probar", mock.Mock(side_effect=RuntimeError("clave=secretisima")))
        r = self.probar("caudalimetro", caudalimetro="cicla", milky_usuario="u", milky_contrasena="secretisima")
        self.assertFalse(r.get_json()["ok"])
        self.assertNotIn("secretisima", r.get_data(as_text=True))

    def test_un_sector_inventado(self):
        self.assertEqual(self.probar("otro").status_code, 404)


class TestMilky(Base):
    def test_probar_ingresa_de_nuevo_aunque_haya_un_token(self):
        cicla._token_cache[("u", "p")] = ("viejo", 9e12)
        cicla.requests.post = mock.Mock(return_value=Respuesta(401, {}))
        with self.assertRaisesRegex(cicla.CiclaError, "Configuración › Caudalímetro"):
            cicla.probar("u", "p")

    def test_probar_cuenta_las_cargas(self):
        cicla.requests.post = mock.Mock(return_value=Respuesta(200, {"access_token": "t"}))
        self.parchar(cicla, "obtener_cargas", lambda *a: ([carga()], False))
        self.assertEqual(cicla.probar("u", "p"), "Conectó con Milky: 1 carga en los últimos 7 días. "
                                                 "La última empezó el 27/12/2026 07:20, 23.500 litros.")

    def test_el_error_no_repite_la_contrasena(self):
        cicla.requests.post = mock.Mock(return_value=Respuesta(422, {"detail": "password 'secretisima' inválida"}))
        with self.assertRaises(cicla.CiclaError) as e:
            cicla.probar("u", "secretisima")
        self.assertNotIn("secretisima", str(e.exception))

    def test_dos_cuentas_no_se_pisan_el_token(self):
        cicla.requests.post = mock.Mock(side_effect=lambda url, json, timeout: Respuesta(
            200, {"access_token": "t-" + json["userName"]}))
        self.assertEqual([cicla._token(u, "p") for u in ("a", "b", "a")], ["t-a", "t-b", "t-a"])
        self.assertEqual(cicla.requests.post.call_count, 2)


class TestPantalla(unittest.TestCase):
    def test_dos_sectores_con_su_cuenta_y_su_boton(self):
        html = pagina_web.fuente()
        caudalimetro = html[html.index("<h3>Caudalímetro</h3>"):html.index("<h3>Usina láctea</h3>")]
        usina = html[html.index("<h3>Usina láctea</h3>"):html.index("<h3>Alimentación</h3>")]
        for parte, ids in ((caudalimetro, ("cfg-caudalimetro", "cfg-milky-usuario", "cfg-milky-contrasena",
                                           "cfg-probar-caudalimetro", "cfg-prueba-caudalimetro")),
                           (usina, ("cfg-usina-lactea", "cfg-laser-usuario", "cfg-laser-contrasena", "cfg-laser-tambo",
                                    "cfg-probar-usina", "cfg-prueba-usina"))):
            for i in ids:
                with self.subTest(id=i):
                    self.assertEqual(parte.count(f'id="{i}"'), 1)
        self.assertIn("milky_contrasena:", html)


if __name__ == "__main__":
    unittest.main()
