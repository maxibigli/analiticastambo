"""Borrar un tambo de la instalación y elegir el principal (10/12/2026).

El pedido: «deberíamos agregar la opción de borrar tambos para preparar las nuevas instalaciones». Borrar no es dar de
baja: es del superadministrador, se confirma escribiendo el nombre, no se puede deshacer, y lo que se saca queda copiado
fuera de git. Nada que haya quedado nombrando un tambo borrado puede terminar leyendo o guardando en el principal.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_tambos_borrado -v
"""
import json
import os
import unittest
from unittest import mock

from tests.test_tambos_permisos import CLAVE, MIO, OTRO, PRINCIPAL, Base      # importa `app` sin arrancar sus hilos

import app
import auth
import configuracion_tambo
import tambos
import tambos_borrado
import whatsapp_ia


class ConCopia(Base):
    def setUp(self):
        super().setUp()
        self.copia = os.path.join(self.carpeta, "tambos_borrados.json")
        parche = mock.patch.object(tambos_borrado, "_RUTA", self.copia)
        parche.start()
        self.addCleanup(parche.stop)

    def copiados(self):
        with open(self.copia, encoding="utf-8") as f:
            return json.load(f)

    def borrar(self, cliente, tambo, nombre=None):
        return cliente.post("/api/tambos/borrar",
                            json={"tambo": tambo, "nombre": tambos.nombre_de(tambo) if nombre is None else nombre})

    def principal(self, cliente, tambo):
        return cliente.post("/api/tambos/principal", json={"tambo": tambo})

    def agregar(self, cliente, nombre="Don Germán"):
        r = cliente.post("/api/tambos/agregar", json={"nombre": nombre, "rebanos": "6", "ip": "localhost",
                                                       "base_datos": f"DDM_{len(nombre)}"})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["nuevo"]


class TestQuienPuede(ConCopia):
    def test_solo_el_superadministrador_borra_y_elige_el_principal(self):
        for nombre, rol in (("tambero", "operario"), ("peon", "checklist")):
            auth.crear(nombre, CLAVE, rol, [MIO])
        antes = tambos.ids()
        for usuario in ("encargado", "tambero", "peon"):
            cliente = self.entrar(usuario)
            self.assertEqual(self.borrar(cliente, MIO).status_code, 403, usuario)
            self.assertEqual(self.principal(cliente, MIO).status_code, 403, usuario)
        self.assertEqual(self.borrar(app.app.test_client(), OTRO).status_code, 401)
        self.assertEqual((tambos.ids(), tambos.principal()), (antes, PRINCIPAL))
        self.assertFalse(os.path.exists(self.copia))

    def test_la_pantalla_ofrece_lo_que_el_servidor_permite(self):
        def banderas(usuario):
            d = self.entrar(usuario).get("/api/tambos/administrar").get_json()
            return {t["id"]: (t["puede_principal"], t["puede_borrar"]) for t in d["tambos"]}

        del_dueno = banderas("dueno")
        self.assertEqual(del_dueno[PRINCIPAL], (False, False))
        self.assertEqual(del_dueno[OTRO], (True, True))
        self.assertEqual(banderas("encargado"), {MIO: (False, False)})

    def test_cuenta_los_usuarios_que_lo_tienen_asignado(self):
        auth.crear("de-dos", CLAVE, "operario", [MIO, OTRO])
        d = self.entrar("dueno").get("/api/tambos/administrar").get_json()
        usuarios = {t["id"]: t["usuarios"] for t in d["tambos"]}
        self.assertEqual((usuarios[MIO], usuarios[OTRO], usuarios[PRINCIPAL]), (2, 1, 0))


class TestBorrar(ConCopia):
    def test_sin_el_nombre_bien_escrito_no_se_borra(self):
        cliente = self.entrar("dueno")
        for nombre in ("", tambos.nombre_de(OTRO)[:-1], 5, [tambos.nombre_de(OTRO)]):
            self.assertEqual(self.borrar(cliente, OTRO, nombre).status_code, 400, repr(nombre))
        self.assertEqual(cliente.post("/api/tambos/borrar", json={"tambo": OTRO}).status_code, 400)
        self.assertTrue(tambos.activo(OTRO))
        self.assertFalse(os.path.exists(self.copia))

    def test_se_va_de_la_instalacion_y_su_configuracion_queda_copiada(self):
        configuracion_tambo.guardar(OTRO, {"nombre": "El de Bernardo", "ip": "10.0.0.9", "usuario": "u",
                                           "contrasena": "clave-de-mentira"})
        auth.crear("de-dos", CLAVE, "operario", [MIO, OTRO])
        auth.crear("de-uno", CLAVE, "admin", [OTRO])
        whatsapp_ia.guardar([{"numero": "+5492920000001", "tambo": OTRO}, {"numero": "+5492920000002", "tambo": MIO}])
        r = self.borrar(self.entrar("dueno"), OTRO, "  el de BERNARDO ")      # da igual mayúsculas y espacios de las puntas
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["borrado"], "El de Bernardo")
        self.assertNotIn(OTRO, [t["id"] for t in r.get_json()["tambos"]])
        self.assertEqual((tambos.existe(OTRO), tambos.borrado(OTRO), OTRO in tambos.ids(incluir_bajas=True)),
                         (False, True, False))
        self.assertEqual(configuracion_tambo.guardada(OTRO), {})
        self.assertEqual(self.usuario("de-dos")["tambos"], [MIO])
        self.assertEqual(self.usuario("de-uno")["tambos"], [])            # se queda sin ninguno, no pasa a ver todos
        self.assertIsNone(self.usuario("dueno")["tambos"])
        self.assertEqual([i["tambo"] for i in whatsapp_ia.listar()], [MIO])
        copia = self.copiados()[0]
        self.assertEqual((copia["id"], copia["nombre"], copia["por"]), (OTRO, "El de Bernardo", "dueno"))
        self.assertEqual(copia["configuracion"]["contrasena"], "clave-de-mentira")
        self.assertEqual(sorted(copia["usuarios"]), ["de-dos", "de-uno"])
        self.assertEqual([i["numero"] for i in copia["whatsapp"]], ["+5492920000001"])
        self.assertNotIn("clave-de-mentira", r.get_data(as_text=True))

    def test_lo_que_nombra_un_tambo_borrado_no_cae_en_el_principal(self):
        cliente = self.entrar("dueno")
        self.assertEqual(self.borrar(cliente, OTRO).status_code, 200)
        antes = configuracion_tambo.config_de(PRINCIPAL)
        self.leidos.clear()
        self.assertEqual(cliente.get(f"/api/configuracion?tambo={OTRO}").status_code, 403)
        r = cliente.post(f"/api/configuracion?tambo={OTRO}", json={"nombre": "Pisado"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("se borró", r.get_json()["error"])
        self.assertEqual(cliente.get(f"/tv?tambo={OTRO}").status_code, 403)
        self.assertEqual(configuracion_tambo.config_de(PRINCIPAL), antes)
        self.assertEqual(self.leidos, [])
        with self.assertRaises(RuntimeError):                  # lo de fondo que lo tenga guardado tampoco lo lee
            tambos.resolver(OTRO)
        self.assertTrue(tambos.de_baja(OTRO))                  # ni salen sus envíos programados
        r = app.app.test_client().post("/login", data={"usuario": "dueno", "password": CLAVE, "tambo": OTRO})
        self.assertEqual(r.status_code, 302)                   # el combo de un equipo puede traer uno viejo: no traba el ingreso

    def test_un_tambo_nuevo_no_hereda_lo_de_uno_borrado(self):
        cliente = self.entrar("dueno")
        primero = self.agregar(cliente)
        self.assertEqual(self.borrar(cliente, primero).status_code, 200)
        segundo = self.agregar(cliente)                        # el nombre se puede volver a usar; el id, no
        self.assertNotEqual(segundo, primero)
        self.assertEqual(self.copiados()[0]["agregado"]["rebanos"], [6])
        nombre = tambos.nombre_de(OTRO)
        self.assertEqual(self.borrar(cliente, OTRO).status_code, 200)
        self.assertNotEqual(self.agregar(cliente, nombre), OTRO)

    def test_uno_dado_de_baja_tambien_se_borra(self):
        cliente = self.entrar("dueno")
        self.assertEqual(cliente.post("/api/tambos/baja", json={"tambo": OTRO}).status_code, 200)
        self.assertEqual(self.borrar(cliente, OTRO).status_code, 200)
        self.assertEqual(cliente.post("/api/tambos/reactivar", json={"tambo": OTRO}).status_code, 403)
        self.assertFalse(tambos.existe(OTRO))

    def test_siempre_queda_un_tambo(self):
        cliente = self.entrar("dueno")
        for tambo in [t for t in tambos.ids(incluir_bajas=True) if t != PRINCIPAL]:
            self.assertEqual(self.borrar(cliente, tambo).status_code, 200, tambo)
        self.assertEqual(self.borrar(cliente, PRINCIPAL).status_code, 400)
        self.assertEqual(tambos.ids(), [PRINCIPAL])

    def test_con_un_archivo_danado_no_se_borra_nada(self):
        with open(self.copia, "w", encoding="utf-8") as f:
            f.write("{roto")
        r = self.borrar(self.entrar("dueno"), OTRO)
        self.assertEqual(r.status_code, 400)
        self.assertIn("dañado", r.get_json()["error"])
        self.assertTrue(tambos.activo(OTRO))
        os.remove(self.copia)
        with open(auth._RUTA_USUARIOS, "w", encoding="utf-8") as f:
            f.write("{roto")
        with self.assertRaisesRegex(ValueError, "usuarios.json"):
            tambos_borrado.borrar(OTRO, tambos.nombre_de(OTRO), "dueno")
        self.assertTrue(tambos.activo(OTRO))
        self.assertFalse(os.path.exists(self.copia))

    def test_la_copia_queda_fuera_de_git(self):
        raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(raiz, ".gitignore"), encoding="utf-8") as f:
            ignorados = f.read().split()
        self.assertIn("tambos_borrados.json", ignorados)


class TestPrincipal(ConCopia):
    def test_para_borrar_el_principal_antes_se_elige_otro(self):
        cliente = self.entrar("dueno")
        r = self.borrar(cliente, PRINCIPAL)
        self.assertEqual(r.status_code, 400)
        self.assertIn("principal", r.get_json()["error"])
        self.assertEqual(self.principal(cliente, OTRO).status_code, 200)
        self.assertEqual((tambos.principal(), tambos.DEFAULT_TAMBO), (OTRO, OTRO))
        self.assertEqual(self.borrar(cliente, PRINCIPAL).status_code, 200)
        self.assertNotIn(PRINCIPAL, tambos.ids(incluir_bajas=True))
        self.assertEqual((tambos.principal(), tambos.resolver("")), (OTRO, OTRO))
        self.assertEqual(self.entrar("dueno").get("/api/tambos").get_json()["default"], OTRO)

    def test_no_puede_ser_principal_uno_de_baja_o_sin_conexion(self):
        cliente = self.entrar("dueno")
        sin_conexion = tambos.agregar("Sin datos", "9", "dueno")
        self.assertEqual(cliente.post("/api/tambos/baja", json={"tambo": OTRO}).status_code, 200)
        for tambo in (sin_conexion, OTRO):
            self.assertEqual(self.principal(cliente, tambo).status_code, 400, tambo)
        self.assertEqual(tambos.principal(), PRINCIPAL)

    def test_lo_de_la_instalacion_sigue_al_principal_y_milky_no(self):
        auth.crear("de-otro", CLAVE, "admin", [OTRO])
        self.assertEqual(self.entrar("de-otro").get("/api/alertas/canales").status_code, 403)
        self.assertEqual(self.principal(self.entrar("dueno"), OTRO).status_code, 200)
        self.assertEqual(self.entrar("de-otro").get("/api/alertas/canales").status_code, 200)
        self.assertEqual((app._tambo_con_milky(PRINCIPAL), app._tambo_con_milky(OTRO)), (True, False))


if __name__ == "__main__":
    unittest.main()
