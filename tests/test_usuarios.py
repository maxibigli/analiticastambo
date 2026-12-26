"""Usuarios desde ⚙ Configuración y el nivel «solo check-list» (04/12/2026).

El pedido: un acceso básico para el operario, que con un enlace entre al check-list con su usuario y contraseña y no pueda
nada más; y un lugar en Configuración para administrar los usuarios.

Sin red ni base de DelPro: usuarios, check-list y fotos van a una carpeta temporal, y `app` se importa sin arrancar sus
hilos (en la PC de desarrollo el tambo por defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_usuarios -v
"""
import pagina_web
import datetime
import io
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import auth
import bitacora
import checklist
import tambos

HOY = datetime.date.today().isoformat()
TUNEL = {"CF-Connecting-IP": "203.0.113.9"}          # así llega un pedido por internet

# Lo ÚNICO que puede abrir un usuario «solo check-list», además de lo que es público para cualquiera.
DEL_CHECKLIST = {"checklist_pagina", "checklist_manifest", "checklist_sw", "api_checklist_plantilla", "api_checklist_guardar",
                 "checklist_lugar_pagina", "api_checklist_lugar", "api_checklist_visita", "logout"}


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.archivo = os.path.join(carpeta.name, "usuarios.json")
        for parche in (mock.patch.object(auth, "_RUTA_USUARIOS", self.archivo),
                       mock.patch.object(checklist, "_DB_PATH", os.path.join(carpeta.name, "checklist.db")),
                       mock.patch.object(checklist, "DIR_FOTOS", os.path.join(carpeta.name, "fotos")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(app, "_max_sesiones", lambda tambo: 3),
                       mock.patch.dict(os.environ, {"LACTIA_URL_PUBLICA": "https://tambo.ejemplo.invalid/"})):
            parche.start()
            self.addCleanup(parche.stop)
        auth._intentos_fallidos.clear()
        auth.crear_o_actualizar("jefe", "clave-del-jefe", "admin")
        auth.crear_o_actualizar("peon", "clave-del-peon", "checklist")
        auth.crear_o_actualizar("tambero", "clave-del-tambero", "operario")

    def entrar(self, usuario, clave, siguiente=None, cliente=None):
        c = cliente or app.app.test_client()
        r = c.post("/login", query_string={"siguiente": siguiente} if siguiente else None,
                   data={"usuario": usuario, "password": clave})
        return c, r

    def jefe(self):
        return self.entrar("jefe", "clave-del-jefe")[0]

    def peon(self):
        return self.entrar("peon", "clave-del-peon")[0]

    def tambero(self):
        return self.entrar("tambero", "clave-del-tambero")[0]

    def sigue_adentro(self, cliente):
        """¿La sesión de ese navegador todavía vale? (la plantilla del check-list la pueden abrir los tres niveles)"""
        r = cliente.get("/api/checklist/plantilla?momento=diario")
        self.assertIn(r.status_code, (200, 401), r.get_data(as_text=True))
        return r.status_code == 200

    def cambiar(self, cliente, **datos):
        return cliente.post("/api/usuarios/cambiar", json=datos)


class TestEntrar(Base):
    def test_el_de_solo_checklist_entra_directo_al_checklist(self):
        for pedido in (None, "/", "/informes"):
            with self.subTest(siguiente=pedido):
                _, r = self.entrar("peon", "clave-del-peon", siguiente=pedido)
                self.assertEqual((r.status_code, r.headers["Location"]), (302, "/checklist/"))

    def test_si_venia_de_una_etiqueta_vuelve_a_esa_etiqueta(self):
        _, r = self.entrar("peon", "clave-del-peon", siguiente="/checklist/p/abc123")
        self.assertEqual(r.headers["Location"], "/checklist/p/abc123")

    def test_los_otros_niveles_siguen_yendo_donde_iban(self):
        """Con más de un tambo antes eligen con cuál entran; elegido, van a donde iban."""
        for usuario, clave in (("jefe", "clave-del-jefe"), ("tambero", "clave-del-tambero")):
            with self.subTest(usuario=usuario):
                c, r = self.entrar(usuario, clave)
                self.assertEqual(r.headers["Location"], "/login/tambo")
                self.assertEqual(c.post("/login/tambo", data={"tambo": "lamartina_local"}).headers["Location"], "/")

    def test_el_login_que_llega_desde_el_checklist_lo_dice(self):
        c = app.app.test_client()
        self.assertIn("Check-list del tambo", c.get("/login?siguiente=/checklist/").get_data(as_text=True))
        self.assertNotIn("Check-list del tambo", c.get("/login").get_data(as_text=True))
        _, r = self.entrar("peon", "mala", siguiente="/checklist/")          # con la clave mal sigue siendo ese login
        self.assertIn("Check-list del tambo", r.get_data(as_text=True))

    def test_el_celular_no_le_pone_mayuscula_al_usuario(self):
        pagina = app.app.test_client().get("/login").get_data(as_text=True)
        self.assertIn('autocapitalize="none"', re.search(r"<input[^>]*name=\"usuario\"[^>]*>", pagina).group(0))

    def test_al_salir_queda_en_el_login_del_checklist(self):
        c = self.peon()
        r = c.get("/logout")
        self.assertIn("Check-list del tambo", c.get(r.headers["Location"]).get_data(as_text=True))
        self.assertFalse(self.sigue_adentro(c))
        self.assertEqual(self.jefe().get("/logout").headers["Location"], "/login")


class TestSoloChecklist(Base):
    def alcanzadas(self, cliente):
        """Recorre TODAS las rutas de la app con las vistas reemplazadas (no se ejecuta nada) y anota cuáles dejó pasar."""
        falsas = {nombre: (lambda *a, **k: ("LLEGÓ", 299)) for nombre in app.app.view_functions}
        pasaron, frenadas = set(), []
        with mock.patch.dict(app.app.view_functions, falsas):
            for regla in app.app.url_map.iter_rules():
                url = re.sub(r"<(?:int|float):[^>]+>", "1", regla.rule)
                url = re.sub(r"<[^>]+>", "x", url)
                for metodo in sorted(regla.methods - {"HEAD", "OPTIONS"}):
                    r = cliente.open(url, method=metodo)
                    if r.status_code == 299:
                        pasaron.add(regla.endpoint)
                    else:
                        frenadas.append((metodo, url, r.status_code, r.headers.get("Location")))
        publicas = {regla.endpoint for regla in app.app.url_map.iter_rules()
                    if regla.rule in app._RUTAS_PUBLICAS
                    or regla.rule.startswith(("/static/", "/api/iot/ingreso/", "/api/ia/ingreso/", "/vigilat/c/"))}
        return pasaron, frenadas, publicas

    def test_no_puede_abrir_nada_mas_que_el_checklist(self):
        pasaron, frenadas, publicas = self.alcanzadas(self.peon())
        self.assertEqual(pasaron - publicas, DEL_CHECKLIST)
        self.assertGreater(len(frenadas), 150)
        for metodo, url, codigo, destino in frenadas:
            with self.subTest(metodo=metodo, url=url):
                if url.startswith("/api/"):
                    self.assertEqual(codigo, 403)
                else:
                    self.assertEqual((codigo, destino), (302, "/checklist/"))

    def test_operario_y_administrador_siguen_abriendo_lo_de_siempre(self):
        for cliente in (self.tambero(), self.jefe()):
            pasaron, _, _ = self.alcanzadas(cliente)
            self.assertLessEqual({"index", "api_tareas", "api_ordeno", "bitacora_pagina"} | DEL_CHECKLIST, pasaron)

    def test_puede_cargar_el_checklist_y_queda_con_su_nombre(self):
        c = self.peon()
        self.assertEqual(c.get("/checklist/").status_code, 200)
        plantilla = c.get("/api/checklist/plantilla?momento=diario").get_json()
        respuestas = [{"item_id": i["id"], "estado": "ok"} for i in plantilla["items"]]
        r = c.post("/api/checklist/corrida", content_type="multipart/form-data",
                   data={"datos": json.dumps({"momento": "diario", "fecha": HOY, "respuestas": respuestas,
                                              "offline_id": "u1"})})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        with sqlite3.connect(checklist._DB_PATH) as con:
            self.assertEqual(con.execute("SELECT usuario FROM corrida").fetchall(), [("peon",)])
        con.close()

    def test_no_manda_comandos_de_voz_desde_internet(self):
        """Esa ruta es pública (la usa la pantalla del tambo): por internet pide sesión, y no alcanza con la del check-list."""
        with mock.patch.object(app.voz_stt, "transcribir", return_value="x") as oir, \
             mock.patch.object(app.voz_sintesis, "sintetizar_wav", return_value=b"RIFF"), \
             mock.patch.object(rutas.iot, "_ejecutar_comando_voz", return_value="hecho") as hacer:
            r = self.peon().post("/api/iot/pantalla/voz", data=b"wav", headers=TUNEL)
            self.assertEqual(r.status_code, 403)
            oir.assert_not_called()
            hacer.assert_not_called()
            self.assertEqual(self.tambero().post("/api/iot/pantalla/voz", data=b"wav", headers=TUNEL).status_code, 200)


class TestCorteDeSesiones(Base):
    """Una sesión dura 30 días: dar de baja o cambiar la contraseña tiene que cortar la que ya está abierta."""

    def test_dar_de_baja_corta_en_el_momento_y_no_deja_volver_a_entrar(self):
        peon, jefe = self.peon(), self.jefe()
        self.assertEqual(self.cambiar(jefe, usuario="peon", activo=False).status_code, 200)
        self.assertFalse(self.sigue_adentro(peon))
        r = peon.get("/checklist/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        self.assertEqual(self.entrar("peon", "clave-del-peon")[1].status_code, 200)          # el login con el error
        self.assertEqual(self.cambiar(jefe, usuario="peon", activo=True).status_code, 200)
        self.assertFalse(self.sigue_adentro(peon))                                            # la de antes no revive
        self.assertTrue(self.sigue_adentro(self.peon()))

    def test_cambiar_la_contrasena_corta_las_sesiones_de_ese_usuario(self):
        peon, jefe = self.peon(), self.jefe()
        self.assertEqual(self.cambiar(jefe, usuario="peon", password="otra-clave-nueva").status_code, 200)
        self.assertFalse(self.sigue_adentro(peon))
        self.assertEqual(self.entrar("peon", "clave-del-peon")[1].status_code, 200)
        self.assertEqual(self.entrar("peon", "otra-clave-nueva")[1].status_code, 302)
        self.assertTrue(self.sigue_adentro(jefe))

    def test_cambiar_el_nivel_vale_sin_volver_a_entrar(self):
        tambero, jefe = self.tambero(), self.jefe()
        self.assertNotEqual(tambero.get("/api/predefinidas").status_code, 403)
        self.cambiar(jefe, usuario="tambero", rol="checklist")
        self.assertEqual(tambero.get("/api/predefinidas").status_code, 403)
        self.assertTrue(self.sigue_adentro(tambero))

    def test_un_usuario_borrado_por_consola_deja_de_entrar(self):
        peon = self.peon()
        auth.eliminar("peon")
        self.assertFalse(self.sigue_adentro(peon))

    def sesion_vieja(self, usuario, rol):
        """Como las que hay abiertas hoy en los celulares: de antes de este cambio."""
        c = app.app.test_client()
        with c.session_transaction() as s:
            s.permanent = True
            s["usuario"], s["rol"] = usuario, rol
        return c

    def test_actualizar_el_programa_no_saca_a_nadie(self):
        usuarios = json.loads(open(self.archivo, encoding="utf-8").read())
        usuarios["antiguo"] = {"password_hash": usuarios["peon"]["password_hash"], "rol": "operario"}   # sin campos nuevos
        with open(self.archivo, "w", encoding="utf-8") as f:
            json.dump(usuarios, f)
        vieja = self.sesion_vieja("antiguo", "operario")
        self.assertTrue(self.sigue_adentro(vieja))
        self.assertEqual(self.entrar("antiguo", "clave-del-peon")[1].status_code, 302)
        self.cambiar(self.jefe(), usuario="antiguo", password="otra-clave-nueva")
        self.assertFalse(self.sigue_adentro(vieja))

    def test_las_sesiones_internas_del_programa_no_se_tocan(self):
        """El agente de IA y el modo televisor arman su propia sesión, con un usuario que no está en la lista."""
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"] = "agente-ia", "admin"
        self.assertTrue(self.sigue_adentro(c))
        self.assertEqual(c.get("/api/usuarios").status_code, 200)

    def test_si_el_archivo_de_usuarios_no_se_puede_leer_no_se_echa_a_nadie_ni_se_pisa(self):
        jefe = self.jefe()
        with open(self.archivo, "w", encoding="utf-8") as f:
            f.write("{roto")
        self.assertTrue(self.sigue_adentro(jefe))
        with self.assertRaises(ValueError):
            auth.crear("nuevo", "contrasena-larga", "checklist")
        with self.assertRaises(ValueError):
            auth.crear_o_actualizar("nuevo", "contrasena-larga", "checklist")
        self.assertEqual(open(self.archivo, encoding="utf-8").read(), "{roto")


class TestPanel(Base):
    def test_solo_el_administrador_administra(self):
        pedidos = (("get", "/api/usuarios", None), ("post", "/api/usuarios", {"usuario": "yo", "password": "x" * 9,
                                                                              "rol": "admin"}),
                   ("post", "/api/usuarios/cambiar", {"usuario": "jefe", "password": "x" * 9}))
        for quien, esperado in ((self.tambero(), 403), (self.peon(), 403), (app.app.test_client(), 401)):
            for metodo, url, cuerpo in pedidos:
                with self.subTest(url=url, metodo=metodo, esperado=esperado):
                    r = getattr(quien, metodo)(url, **({"json": cuerpo} if cuerpo else {}))
                    self.assertEqual(r.status_code, esperado)
        self.assertEqual([u["usuario"] for u in auth.listar()], ["jefe", "peon", "tambero"])
        self.assertEqual(self.entrar("jefe", "clave-del-jefe")[1].status_code, 302)

    def test_la_lista_trae_niveles_enlace_y_ninguna_contrasena(self):
        d = self.jefe().get("/api/usuarios").get_json()
        self.assertEqual([(u["usuario"], u["rol"], u["activo"]) for u in d["usuarios"]],
                         [("jefe", "superadmin", True), ("peon", "checklist", True), ("tambero", "operario", True)])
        self.assertEqual(d["yo"], "jefe")
        self.assertEqual(d["enlace_checklist"], "https://tambo.ejemplo.invalid/checklist/")
        self.assertEqual([n["id"] for n in d["niveles"]], ["checklist", "revision", "operario", "admin", "superadmin"])
        self.assertNotRegex(json.dumps(d), "password|hash|scrypt|pbkdf2|sello")

    def test_crear_un_usuario_que_despues_entra(self):
        r = self.jefe().post("/api/usuarios", json={"usuario": " Juan Pérez ", "password": "vaquita123",
                                                    "rol": "checklist"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIn("Juan Pérez", [u["usuario"] for u in r.get_json()["usuarios"]])
        _, entrada = self.entrar("Juan Pérez", "vaquita123")
        self.assertEqual(entrada.headers["Location"], "/checklist/")
        self.assertNotIn("vaquita123", open(self.archivo, encoding="utf-8").read())

    def test_lo_que_no_se_acepta(self):
        jefe = self.jefe()
        antes = open(self.archivo, encoding="utf-8").read()
        for cuerpo in ({"usuario": "corta", "password": "1234567", "rol": "checklist"},
                       {"usuario": "x", "password": "vaquita123", "rol": "checklist"},
                       {"usuario": "<script>", "password": "vaquita123", "rol": "checklist"},
                       {"usuario": 'a"b', "password": "vaquita123", "rol": "checklist"},
                       {"usuario": "y" * 31, "password": "vaquita123", "rol": "checklist"},
                       {"usuario": "PEON", "password": "vaquita123", "rol": "checklist"},       # ya existe «peon»
                       {"usuario": "nuevo", "password": "vaquita123", "rol": "superusuario"},
                       {"usuario": "nuevo", "password": 12345678, "rol": "checklist"},
                       {"usuario": ["nuevo"], "password": "vaquita123", "rol": "checklist"},
                       ["nuevo"]):
            with self.subTest(cuerpo=cuerpo):
                r = jefe.post("/api/usuarios", json=cuerpo)
                self.assertEqual(r.status_code, 400, r.get_data(as_text=True))
                self.assertTrue(r.get_json()["error"])
        for cuerpo in ({"usuario": "nadie", "activo": False}, {"usuario": "peon", "password": "corta"},
                       {"usuario": "peon", "rol": "superusuario"}, {"usuario": "peon", "activo": "no"},
                       {"usuario": ["peon"], "activo": False}):
            with self.subTest(cuerpo=cuerpo):
                self.assertEqual(self.cambiar(jefe, **cuerpo).status_code, 400)
        self.assertEqual(open(self.archivo, encoding="utf-8").read(), antes)

    def test_un_formulario_de_otro_sitio_no_cambia_nada(self):
        """Solo se acepta JSON: un formulario armado en otra página no puede mandarlo."""
        jefe = self.jefe()
        antes = open(self.archivo, encoding="utf-8").read()
        for url in ("/api/usuarios", "/api/usuarios/cambiar"):
            r = jefe.post(url, data={"usuario": "intruso", "password": "vaquita123", "rol": "admin"})
            self.assertEqual(r.status_code, 415)
        self.assertEqual(open(self.archivo, encoding="utf-8").read(), antes)

    def test_uno_no_se_da_de_baja_ni_se_baja_de_nivel(self):
        auth.crear_o_actualizar("socio", "clave-del-socio", "admin")
        jefe = self.jefe()
        for cuerpo in ({"activo": False}, {"rol": "operario"}):
            with self.subTest(cuerpo=cuerpo):
                self.assertEqual(self.cambiar(jefe, usuario="jefe", **cuerpo).status_code, 400)
        self.assertTrue(self.sigue_adentro(jefe))
        self.assertEqual(self.cambiar(jefe, usuario="socio", rol="operario").status_code, 200)

    def test_siempre_queda_un_administrador(self):
        for cambio in ({"activo": False}, {"rol": "checklist"}):
            with self.subTest(cambio=cambio):
                with self.assertRaisesRegex(ValueError, "administrador"):
                    auth.cambiar("jefe", **cambio)
        self.assertEqual(self.entrar("jefe", "clave-del-jefe")[1].status_code, 302)

    def test_cambiar_la_propia_contrasena_no_lo_saca_de_la_pantalla(self):
        jefe, otro_aparato = self.jefe(), self.jefe()
        self.assertEqual(self.cambiar(jefe, usuario="jefe", password="clave-nueva-del-jefe").status_code, 200)
        self.assertEqual(jefe.get("/api/usuarios").status_code, 200)
        self.assertFalse(self.sigue_adentro(otro_aparato))

    def test_la_pestana_esta_en_configuracion(self):
        pagina = pagina_web.unir(self.jefe().get("/").get_data(as_text=True))
        self.assertIn('data-tab="usuarios"', pagina)
        self.assertIn('id="config-usuarios-card"', pagina)


class TestUnaCargaPendienteEsDeQuienLaHizo(Base):
    """Celular compartido: lo que quedó sin enviar dice en `autor` quién lo llenó, y no se anota a nombre de otro."""

    QUE = ("corrida", "visita", "registro")

    def setUp(self):
        super().setUp()
        carpeta = os.path.dirname(self.archivo)
        for parche in (mock.patch.object(bitacora, "_DB_PATH", os.path.join(carpeta, "bitacora.db")),
                       mock.patch.object(bitacora, "DIR_FOTOS", os.path.join(carpeta, "bitacora_fotos"))):
            parche.start()
            self.addCleanup(parche.stop)
        self.lugar = checklist.crear_lugar(tambos.DEFAULT_TAMBO, "Sala de vacío", "jefe")

    def mandar(self, cliente, que, offline_id, **de_mas):
        """Lo que manda el celular al vaciar cada una de sus colas."""
        if que == "corrida":
            plantilla = cliente.get("/api/checklist/plantilla?momento=diario").get_json()
            ruta = "/api/checklist/corrida"
            datos = {"momento": "diario", "respuestas": [{"item_id": i["id"], "estado": "ok"} for i in plantilla["items"]]}
        elif que == "visita":
            ruta = "/api/checklist/visita"
            datos = {"codigo": self.lugar["codigo"], "tomada_en": f"{HOY}T08:10:00", "estado": "ok", "respuestas": []}
        else:
            ruta = "/api/bitacora/registro"
            datos = {"tipo": "incidente", "sector": "Rotativa", "descripcion": "Manguera rota"}
        cuerpo = {"datos": json.dumps({"fecha": HOY, "offline_id": offline_id, **datos, **de_mas})}
        if que == "visita":
            cuerpo["foto_0"] = (io.BytesIO(b"\xff\xd8foto"), "foto.jpg", "image/jpeg")
        return cliente.post(ruta, data=cuerpo, content_type="multipart/form-data")

    def guardado_a_nombre_de(self, que):
        base, consulta = {"corrida": (checklist._DB_PATH, "SELECT usuario FROM corrida WHERE momento = 'diario'"),
                          "visita": (checklist._DB_PATH, "SELECT c.usuario FROM visita v JOIN corrida c ON c.id = v.corrida_id"),
                          "registro": (bitacora._DB_PATH, "SELECT usuario FROM registro")}[que]
        if not os.path.exists(base):
            return []
        con = sqlite3.connect(base)
        try:
            if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                               ("registro" if que == "registro" else "corrida",)).fetchone():
                return []
            return [fila[0] for fila in con.execute(consulta)]
        finally:
            con.close()

    def test_con_la_sesion_de_otra_persona_no_se_guarda(self):
        tambero = self.tambero()
        for que in self.QUE:
            with self.subTest(que):
                r = self.mandar(tambero, que, f"{que}-1", autor="jefe")
                self.assertEqual(r.status_code, 409, r.get_data(as_text=True))
                self.assertIs(r.get_json()["de_otro"], True)
                self.assertEqual(self.guardado_a_nombre_de(que), [])

    def test_la_propia_y_la_que_no_trae_autor_entran(self):
        tambero = self.tambero()
        for que in self.QUE:
            with self.subTest(que):
                for offline_id, de_mas in ((f"{que}-propia", {"autor": "tambero"}), (f"{que}-anterior", {})):
                    r = self.mandar(tambero, que, offline_id, **de_mas)
                    self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
                self.assertEqual(self.guardado_a_nombre_de(que), ["tambero", "tambero"])

    def test_entrando_en_otra_pestana_se_puede_mandar_lo_que_quedo_en_pantalla(self):
        """Es lo que pide el aviso de «celular sin lugar»: las pestañas comparten la sesión, y el formulario de
        ingreso sale aunque haya otra persona adentro."""
        celular = self.tambero()
        for que in self.QUE:
            with self.subTest(que):
                self.entrar("jefe", "clave-del-jefe", cliente=celular)
                self.assertEqual(self.mandar(celular, que, f"{que}-abierta", autor="tambero").status_code, 409)
                self.assertEqual(celular.get("/login").status_code, 200)
                self.entrar("tambero", "clave-del-tambero", cliente=celular)
                r = self.mandar(celular, que, f"{que}-abierta", autor="tambero")
                self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
                self.assertEqual(self.guardado_a_nombre_de(que), ["tambero"])


if __name__ == "__main__":
    unittest.main()
