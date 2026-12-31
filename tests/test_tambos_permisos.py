"""Administrar tambos y qué tambos ve cada usuario (10/12/2026).

El pedido: «poder agregar, modificar y eliminar tambos» desde ⚙ Configuración «y a esos tambos darles acceso a
determinados usuarios». Se hace cumplir en el servidor, no escondiéndolo en el combo: acá se recorren las rutas.

Sin red ni base de DelPro: todo lo que se guarda va a una carpeta temporal, `db._conn_str` anota qué tambo se quiso
leer y corta, y `app` se importa sin arrancar sus hilos (en la PC de desarrollo el tambo por defecto es producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_tambos_permisos -v
"""
import pagina_web
import datetime
import json
import os
import re
import socket
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from werkzeug.security import generate_password_hash

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import agente
import alta_web
import auth
import bitacora
import checklist
import configuracion_tambo
import db
import tambos
import tambos_registro
import whatsapp_ia

HOY = datetime.date.today().isoformat()
MIO = "lamartina_local"            # el único tambo del administrador limitado de estas pruebas
PRINCIPAL = tambos.DEFAULT_TAMBO
OTRO = "san_jose"
CLAVE = "una-clave-larga"

# Lo que pasa sin sesión (cada una se cuida sola: token, llave o red del tambo). Una ruta pública nueva se revisa acá.
def _es_publica(regla) -> bool:
    return regla.rule in app._RUTAS_PUBLICAS or regla.rule.startswith(("/static/", "/api/iot/ingreso/", "/api/ia/ingreso/",
                                                                       "/vigilat/c/"))


def _url(regla) -> str:
    return re.sub(r"<[^>]+>", "x", re.sub(r"<(?:int|float):[^>]+>", "1", regla.rule))


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.carpeta = carpeta.name
        en = lambda nombre: os.path.join(carpeta.name, nombre)
        self.leidos = []                       # los tambos cuya base se quiso abrir

        def sin_base(tambo_id, base=None):
            self.leidos.append(tambos.resolver(tambo_id))
            raise RuntimeError("sin base en las pruebas")

        def sin_red(*a, **k):
            raise OSError("sin red en las pruebas")

        for parche in (mock.patch.object(auth, "_RUTA_USUARIOS", en("usuarios.json")),
                       mock.patch.object(tambos_registro, "_RUTA", en("tambos_registro.json")),
                       mock.patch.object(configuracion_tambo, "_RUTA", en("configuracion_tambos.json")),
                       mock.patch.object(whatsapp_ia, "_RUTA", en("whatsapp_ia.json")),
                       mock.patch.object(checklist, "_DB_PATH", en("checklist.db")),
                       mock.patch.object(checklist, "DIR_FOTOS", en("fotos")),
                       mock.patch.object(bitacora, "_DB_PATH", en("bitacora.db")),
                       mock.patch.object(bitacora, "DIR_FOTOS", en("bitacora_fotos")),
                       mock.patch.object(app.tablero, "_RUTA_LECTURAS", en("tablero_lecturas.json")),
                       mock.patch.object(db, "_conn_str", sin_base),
                       mock.patch.object(socket.socket, "connect", sin_red),
                       mock.patch.object(socket, "create_connection", sin_red),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.dict(os.environ, {"LACTIA_URL_PUBLICA": "https://tambo.ejemplo.invalid/"})):
            parche.start()
            self.addCleanup(parche.stop)
        self.addCleanup(self.esperar_hilos)    # antes de sacar los parches: un cálculo en segundo plano no sale a la base
        auth._intentos_fallidos.clear()
        auth.crear_o_actualizar("dueno", CLAVE, "admin")                    # sin lista de tambos: superadministrador
        auth.crear("encargado", CLAVE, "admin", [MIO])

    def esperar_hilos(self):
        for hilo in threading.enumerate():
            if hilo is not threading.current_thread() and hilo.is_alive():
                hilo.join(timeout=5)

    def entrar(self, usuario, clave=CLAVE):
        cliente = app.app.test_client()
        r = cliente.post("/login", data={"usuario": usuario, "password": clave})
        self.assertEqual(r.status_code, 302, f"no entró {usuario}")
        return cliente

    def ids_de(self, cliente):
        return [t["id"] for t in cliente.get("/api/tambos").get_json()["tambos"]]

    def usuario(self, nombre):
        return next((u for u in auth.listar() if u["usuario"] == nombre), None)


class TestRutasConUnTamboAjeno(Base):
    """Nombrando un tambo que no es suyo no pasa NINGUNA ruta, la use o no. Las vistas van reemplazadas: no se ejecuta
    nada, solo el control de entrada."""

    def pasaron(self, cliente, donde):
        falsas = {nombre: (lambda *a, **k: ("LLEGÓ", 299)) for nombre in app.app.view_functions}
        pasaron, probadas = [], 0
        with mock.patch.dict(app.app.view_functions, falsas):
            for regla in app.app.url_map.iter_rules():
                if _es_publica(regla) or regla.endpoint == "logout":
                    continue
                for metodo in sorted(regla.methods - {"HEAD", "OPTIONS"}):
                    probadas += 1
                    pedido = {"method": metodo}
                    if donde == "direccion" or metodo == "GET":
                        pedido["query_string"] = {"tambo": PRINCIPAL}
                    elif donde == "json":
                        pedido["json"] = {"tambo": PRINCIPAL}
                    else:
                        pedido["data"] = {"tambo": PRINCIPAL}
                        pedido["content_type"] = "multipart/form-data"
                    if cliente.open(_url(regla), **pedido).status_code == 299:
                        pasaron.append(f"{metodo} {regla.rule}")
        self.assertGreater(probadas, 150)
        return pasaron

    def test_ningun_nivel_pasa_con_un_tambo_ajeno(self):
        for nombre, rol in (("encargado", None), ("tambero", "operario"), ("peon", "checklist"), ("pared", "revision")):
            if rol:
                auth.crear(nombre, CLAVE, rol, [MIO])
            for donde in ("direccion", "json", "formulario"):
                with self.subTest(usuario=nombre, donde=donde):
                    self.assertEqual(self.pasaron(self.entrar(nombre), donde), [])

    def test_con_su_tambo_y_sin_nombrar_ninguno_siguen_pasando(self):
        """La prueba de arriba no sirve si se cierra todo."""
        falsas = {nombre: (lambda *a, **k: ("LLEGÓ", 299)) for nombre in app.app.view_functions}
        cliente = self.entrar("encargado")
        with mock.patch.dict(app.app.view_functions, falsas):
            for ruta in ("/", "/api/tambos", "/api/dashboard", f"/api/dashboard?tambo={MIO}", "/api/usuarios"):
                with self.subTest(ruta=ruta):
                    self.assertEqual(cliente.get(ruta).status_code, 299)

    def test_lo_de_la_instalacion_pide_el_tambo_principal(self):
        cliente = self.entrar("encargado")
        for ruta in ("/api/iot/estado", "/api/alertas/canales", "/api/vigilat/config", "/api/vpn", "/api/tv/config"):
            with self.subTest(ruta=ruta):
                self.assertEqual(cliente.get(ruta).status_code, 403)
        auth.crear("jefe_local", CLAVE, "admin", [PRINCIPAL])
        jefe_local = self.entrar("jefe_local")
        self.assertEqual(jefe_local.get("/api/alertas/horario").status_code, 200)
        self.assertEqual(jefe_local.get("/api/tv/config").status_code, 403)    # la clave del televisor abre cualquier tambo


class TestSinNombrarTambo(Base):
    """Sin `tambo` en el pedido se cae al de por defecto de CADA usuario, nunca a uno que no ve. Acá las rutas corren de
    verdad y se anota qué base quisieron abrir."""

    def test_recorriendo_todas_las_pantallas_solo_se_lee_el_suyo(self):
        ajenos = [tambos.nombre_de(i) for i in tambos.ids() if i != MIO]
        cliente = self.entrar("encargado")
        recorridas = 0
        for regla in app.app.url_map.iter_rules():
            if "GET" not in regla.methods or _es_publica(regla) or regla.endpoint in ("logout", "api_rutina_camara_stream"):
                continue
            with self.subTest(ruta=regla.rule):
                r = cliente.get(_url(regla))
                recorridas += 1
                if r.is_json:
                    texto = json.dumps(r.get_json(silent=True), ensure_ascii=False)
                    self.assertEqual([n for n in ajenos if n in texto], [])
        self.esperar_hilos()
        self.assertGreater(recorridas, 100)
        self.assertEqual(set(self.leidos), {MIO})

    def test_el_combo_trae_solo_los_suyos_y_su_tambo_por_defecto(self):
        d = self.entrar("encargado").get("/api/tambos").get_json()
        self.assertEqual(([t["id"] for t in d["tambos"]], d["default"]), ([MIO], MIO))
        d = self.entrar("dueno").get("/api/tambos").get_json()
        self.assertEqual(([t["id"] for t in d["tambos"]], d["default"]), (tambos.ids(), PRINCIPAL))

    def test_el_televisor_solo_lee_el_tambo_que_muestra(self):
        with mock.patch.object(app.pantalla_tv, "valido", return_value=True):
            r = app.app.test_client().get(f"/api/tv/datos?token=x&tambo={MIO}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.esperar_hilos()
        self.assertEqual(set(self.leidos), {MIO})


class TestElegirAlIngresar(Base):
    """En el ingreso principal de la web el tambo va junto con el usuario y la clave (pedido del 10/12/2026). La primera vez
    en un equipo la pantalla todavía no tiene la lista, y se elige después de la clave."""

    def ingresar(self, usuario, siguiente=None, clave=CLAVE, tambo=None):
        cliente = app.app.test_client()
        datos = {"usuario": usuario, "password": clave, **({} if tambo is None else {"tambo": tambo})}
        r = cliente.post("/login", query_string={"siguiente": siguiente} if siguiente else None, data=datos)
        return cliente, r

    def ofrecidos(self, cliente):
        return re.findall(r'name="tambo" value="([^"]+)"', cliente.get("/login/tambo").get_data(as_text=True))

    def puesto_arriba(self, cliente):
        return re.search(r'id="sel-tambo"[^>]* data-ingreso="([^"]*)"', pagina_web.unir(cliente.get("/").get_data(as_text=True))).group(1)

    def test_con_varios_se_elige_y_queda_puesto_arriba(self):
        auth.crear("dos", CLAVE, "operario", [MIO, OTRO])
        cliente, r = self.ingresar("dos")
        self.assertEqual((r.status_code, r.headers["Location"]), (302, "/login/tambo"))
        self.assertEqual(self.ofrecidos(cliente), [i for i in tambos.ids() if i in (MIO, OTRO)])
        self.assertEqual(cliente.post("/login/tambo", data={"tambo": OTRO}).headers["Location"], "/")
        self.assertEqual(self.puesto_arriba(cliente), OTRO)
        self.assertEqual(self.puesto_arriba(cliente), "")          # vale una vez: después manda el selector

    def test_con_uno_solo_entra_directo(self):
        cliente, r = self.ingresar("encargado")
        self.assertEqual(r.headers["Location"], "/")
        self.assertEqual(cliente.get("/login/tambo").headers["Location"], "/")          # no hay nada que elegir
        self.assertEqual(self.puesto_arriba(cliente), "")

    def test_el_que_viene_con_la_clave_entra_directo_y_queda_puesto_arriba(self):
        auth.crear("dos", CLAVE, "operario", [MIO, OTRO])
        for siguiente in (None, "/"):
            with self.subTest(siguiente=siguiente):
                cliente, r = self.ingresar("dos", siguiente=siguiente, tambo=OTRO)
                self.assertEqual((r.status_code, r.headers["Location"]), (302, "/"))
                self.assertEqual(self.puesto_arriba(cliente), OTRO)

    def test_uno_ajeno_dado_de_baja_o_inventado_no_se_toma(self):
        auth.crear("tres", CLAVE, "operario", [MIO, OTRO, "ponderosa_local"])
        tambos.dar_de_baja(OTRO, "dueno")
        for mal in (PRINCIPAL, OTRO, "no_existe", ""):
            with self.subTest(tambo=mal):
                cliente, r = self.ingresar("tres", tambo=mal)
                self.assertEqual((r.status_code, r.headers["Location"]), (302, "/login/tambo"))
                self.assertEqual(self.puesto_arriba(cliente), "")

    def test_el_campo_esta_solo_en_el_ingreso_de_la_web(self):
        nadie = app.app.test_client()
        self.assertIn('name="tambo"', nadie.get("/login").get_data(as_text=True))
        for siguiente in ("/checklist/", "/rotativa/revision", "/sala/revision"):
            with self.subTest(siguiente=siguiente):
                pagina = nadie.get("/login", query_string={"siguiente": siguiente}).get_data(as_text=True)
                self.assertNotIn('name="tambo"', pagina)

    def test_si_falla_la_clave_queda_lo_que_estaba_elegido(self):
        _, r = self.ingresar("dueno", clave="equivocada", tambo=OTRO)
        self.assertIn(f'data-elegido="{OTRO}"', r.get_data(as_text=True))

    def test_desde_la_web_el_checklist_y_las_tablets_abren_el_elegido(self):
        auth.crear("peon", CLAVE, "checklist", [MIO, OTRO])
        auth.crear("pared", CLAVE, "revision", [MIO, OTRO])
        self.assertEqual(self.ingresar("peon", tambo=OTRO)[1].headers["Location"], f"/checklist/?tambo={OTRO}")
        self.assertEqual(self.ingresar("pared", tambo=OTRO)[1].headers["Location"], f"/rotativa/revision?tambo={OTRO}")

    def test_sin_la_clave_no_se_ve_ningun_nombre(self):
        nadie = app.app.test_client()
        for r in (nadie.get("/login/tambo"), nadie.post("/login/tambo", data={"tambo": MIO})):
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.headers["Location"].startswith("/login?"), r.headers["Location"])
        _, mal = self.ingresar("dueno", clave="equivocada")
        for pagina in (nadie.get("/login"), nadie.get("/login?siguiente=/login/tambo"), mal):
            texto = pagina.get_data(as_text=True)
            self.assertEqual([i for i in tambos.ids() if tambos.nombre_de(i) in texto], [])

    def test_solo_se_ofrecen_los_suyos_que_estan_activos(self):
        auth.crear("tres", CLAVE, "operario", [MIO, OTRO, "ponderosa_local"])
        tambos.dar_de_baja(OTRO, "dueno")
        cliente, _ = self.ingresar("tres")
        self.assertEqual(self.ofrecidos(cliente), [i for i in tambos.ids() if i in (MIO, "ponderosa_local")])
        self.assertEqual(cliente.post("/login/tambo", data={"tambo": PRINCIPAL}).status_code, 403)    # ajeno
        r = cliente.post("/login/tambo", data={"tambo": OTRO})                      # de baja: se vuelve a preguntar
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.puesto_arriba(cliente), "")

    def test_el_paso_de_elegir_no_manda_a_otro_sitio(self):
        cliente, r = self.ingresar("dueno", siguiente="https://sitio-ajeno.example/x")
        self.assertEqual(r.headers["Location"], "/login/tambo")
        for ajeno in ("https://sitio-ajeno.example/x", "//sitio-ajeno.example", "/\\sitio-ajeno.example"):
            with self.subTest(ajeno=ajeno):
                r = cliente.post("/login/tambo", query_string={"siguiente": ajeno}, data={"tambo": MIO})
                self.assertEqual(r.headers["Location"], "/")
        _, r = self.ingresar("dueno", siguiente="/")                  # quien pedía la portada vuelve a ella
        partes = urlsplit(r.headers["Location"])
        self.assertEqual((partes.path, parse_qs(partes.query)), ("/login/tambo", {"siguiente": ["/"]}))

    def test_el_checklist_y_las_tablets_entran_como_antes(self):
        auth.crear("peon", CLAVE, "checklist", [MIO, OTRO])
        auth.crear("pared", CLAVE, "revision", [MIO, OTRO])
        peon, r = self.ingresar("peon")
        self.assertEqual(r.headers["Location"], "/checklist/")
        self.assertEqual(peon.get("/login/tambo").headers["Location"], "/checklist/")   # ese nivel no llega a esta pantalla
        self.assertEqual(self.ingresar("pared")[1].headers["Location"], "/rotativa/revision")
        for siguiente in ("/checklist/", "/sala/revision?tambo=" + OTRO, "/bitacora/"):
            with self.subTest(siguiente=siguiente):
                self.assertEqual(self.ingresar("dueno", siguiente=siguiente)[1].headers["Location"], siguiente)


class TestLoQueSePidePorNumero(Base):
    """Una foto, un lugar o un análisis se piden sin nombrar el tambo: lo dice el objeto."""

    def test_la_bitacora_de_otro_tambo(self):
        bitacora.crear_registro(PRINCIPAL, "incidente", "Sala", None, "se rompió", "dueno", HOY, "r1",
                                fotos=[("a.jpg", b"\xff\xd8\xff")])
        mio, dueno = self.entrar("encargado"), self.entrar("dueno")
        self.assertEqual(mio.get("/bitacora/foto/1").status_code, 403)
        self.assertEqual(mio.post("/api/bitacora/registro/1/resolver").status_code, 403)
        self.assertEqual(dueno.get("/bitacora/foto/1").status_code, 200)
        self.assertEqual(dueno.post("/api/bitacora/registro/1/resolver").status_code, 200)

    def test_la_etiqueta_de_un_lugar_de_otro_tambo(self):
        lugar = checklist.crear_lugar(PRINCIPAL, "Sala de vacío", "dueno")
        mio = self.entrar("encargado")
        for ruta in (f"/checklist/p/{lugar['codigo']}", f"/api/checklist/lugar/{lugar['codigo']}"):
            with self.subTest(ruta=ruta):
                self.assertEqual(mio.get(ruta).status_code, 403)
                self.assertEqual(self.entrar("dueno").get(ruta).status_code, 200)

    def test_las_fotos_del_checklist(self):
        item = checklist.plantilla_vigente(PRINCIPAL)["items"][0]["id"]
        checklist.guardar_corrida(PRINCIPAL, "diario", None, "dueno", HOY, [{"item_id": item, "estado": "ok"}], "c1",
                                  fotos={item: [("a.jpg", b"\xff\xd8\xff")]})
        lugar = checklist.crear_lugar(PRINCIPAL, "Sala de vacío", "dueno")
        checklist.guardar_visita(lugar["codigo"], "dueno", HOY, "", [], "ok", None, "v1", [("b.jpg", b"\xff\xd8\xff")])
        mio, dueno = self.entrar("encargado"), self.entrar("dueno")
        for ruta in ("/checklist/foto/1", "/checklist/visita/foto/1"):
            with self.subTest(ruta=ruta):
                self.assertEqual(mio.get(ruta).status_code, 403)
                with dueno.get(ruta) as r:
                    self.assertEqual(r.status_code, 200)

    def test_un_diagnostico_de_baja_de_otro_tambo(self):
        with mock.patch.object(app.diagnostico_baja, "tambo_de", return_value=PRINCIPAL):
            self.assertEqual(self.entrar("encargado").get("/api/diagnostico_baja/abc").status_code, 403)


class TestAdministrarTambos(Base):
    NUEVO = {"nombre": "Tambo Nuevo", "rebanos": "3", "sala": "rotativa", "ip": "10.0.0.5", "puerto": "1433",
             "usuario": "lector", "contrasena": "no-tiene-que-volver", "base_datos": "DDM"}

    def agregar(self, cliente, **cambios):
        return cliente.post("/api/tambos/agregar", json={**self.NUEVO, **cambios})

    def test_el_superadministrador_agrega_uno_y_la_contrasena_no_vuelve(self):
        dueno = self.entrar("dueno")
        r = self.agregar(dueno)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        nuevo = r.get_json()["nuevo"]
        self.assertIn(nuevo, self.ids_de(dueno))
        fila = next(t for t in r.get_json()["tambos"] if t["id"] == nuevo)
        self.assertEqual((fila["rebanos"], fila["activo"], fila["sin_conexion"], fila["agregado"]), ([3], True, False, True))
        config = dueno.get(f"/api/configuracion?tambo={nuevo}")
        for texto in (r.get_data(as_text=True), config.get_data(as_text=True)):
            self.assertNotIn("no-tiene-que-volver", texto)
        self.assertEqual(config.get_json()["config"]["sistema_alimentacion"], "delpro")   # sin la cuenta de otro tambo
        self.assertNotIn(nuevo, self.ids_de(self.entrar("encargado")))                    # nadie con lista lo ve solo

    def test_sin_servidor_base_o_rebano_no_se_crea_nada(self):
        dueno = self.entrar("dueno")
        for cambios in ({"ip": ""}, {"base_datos": ""}, {"rebanos": ""}, {"rebanos": "uno"}, {"nombre": ""},
                        {"nombre": "<b>x</b>"}, {"nombre": tambos.nombre_de(MIO)}, {"puerto": "abc"}):
            with self.subTest(**cambios):
                self.assertEqual(self.agregar(dueno, **cambios).status_code, 400)
        self.assertEqual(tambos_registro.leer(), {"agregados": {}, "bajas": {}, "borrados": {}})

    def test_no_se_agrega_uno_que_lea_la_base_y_el_rebano_de_otro(self):
        dueno = self.entrar("dueno")
        self.assertEqual(self.agregar(dueno).status_code, 200)
        r = self.agregar(dueno, nombre="Otro Nombre")
        self.assertEqual(r.status_code, 400)
        self.assertIn("ya es la de «Tambo Nuevo»", r.get_json()["error"])
        otro = self.agregar(dueno, nombre="Otro Nombre", rebanos="4")
        self.assertEqual(otro.status_code, 200)                 # la misma base con otro rebaño es otro tambo
        cambio = dueno.post("/api/tambos/rebanos", json={"tambo": otro.get_json()["nuevo"], "rebanos": "3"})
        self.assertEqual(cambio.status_code, 400)
        aparte = self.agregar(dueno, nombre="Aparte", base_datos="DDM_X").get_json()["nuevo"]
        self.assertEqual(dueno.post("/api/configuracion", json={"tambo": aparte, "base_datos": "DDM"}).status_code, 400)
        self.assertEqual(dueno.post("/api/configuracion", json={"tambo": aparte, "personas": 3}).status_code, 200)

    def test_el_alta_desde_la_carpeta_de_backups(self):
        elegida = {"carpeta": "G:/LactiaBackup/LasElenas", "nombre": "Las Elenas", "sala": "convencional", "backup": "2026-12-30T01:00"}
        pedido = {"carpeta": elegida["carpeta"], "nombre": "Las Elenas", "sala": "convencional", "clave": "no-viaja"}
        with mock.patch.object(alta_web, "CARPETA", self.carpeta):
            dueno, mio = self.entrar("dueno"), self.entrar("encargado")
            self.assertFalse(dueno.get("/api/tambos/alta").get_json()["abierto"])
            self.assertEqual(dueno.post("/api/tambos/alta", json=pedido).status_code, 400)
            alta_web.publicar_panel({"admin": True, "solo_ver": False, "carpetas": [elegida]})
            self.assertEqual(mio.get("/api/tambos/alta").status_code, 403)          # las rutas del servidor no son de cualquiera
            self.assertEqual(mio.post("/api/tambos/alta", json=pedido).status_code, 403)
            self.assertEqual(dueno.get("/api/tambos/alta").get_json()["carpetas"], [elegida])
            self.assertEqual(dueno.post("/api/tambos/alta", json={**pedido, "carpeta": "C:/Windows"}).status_code, 400)
            self.assertEqual(dueno.post("/api/tambos/alta", json=pedido).status_code, 200)
            tomado = alta_web.tomar_pedido()
        self.assertEqual((tomado["datos"]["nombre"], tomado["por"]), ("Las Elenas", "dueno"))
        self.assertNotIn("clave", tomado["datos"])

    def test_un_administrador_con_lista_no_agrega_ni_cambia_rebanos(self):
        mio = self.entrar("encargado")
        self.assertEqual(self.agregar(mio).status_code, 403)
        self.assertEqual(mio.post("/api/tambos/rebanos", json={"tambo": MIO, "rebanos": "2"}).status_code, 403)
        self.assertEqual(tambos_registro.leer(), {"agregados": {}, "bajas": {}, "borrados": {}})

    def test_dar_de_baja_lo_cierra_para_todos_y_reactivar_lo_devuelve(self):
        auth.crear("regional", CLAVE, "admin", [MIO, OTRO])
        regional, dueno = self.entrar("regional"), self.entrar("dueno")
        self.assertEqual(regional.post("/api/tambos/baja", json={"tambo": OTRO}).status_code, 200)
        self.assertEqual(self.ids_de(regional), [MIO])
        self.assertNotIn(OTRO, self.ids_de(dueno))
        for cliente in (regional, dueno):
            r = cliente.get(f"/api/dashboard?tambo={OTRO}")
            self.assertEqual(r.status_code, 403)
            self.assertIn("de baja", r.get_json()["error"])
        fila = next(t for t in dueno.get("/api/tambos/administrar").get_json()["tambos"] if t["id"] == OTRO)
        self.assertFalse(fila["activo"])                                         # sigue a la vista para reactivarlo
        self.assertEqual(regional.post("/api/tambos/reactivar", json={"tambo": OTRO}).status_code, 200)
        self.assertEqual(self.ids_de(regional), [MIO, OTRO])

    def test_el_principal_y_el_unico_no_se_dan_de_baja(self):
        r = self.entrar("dueno").post("/api/tambos/baja", json={"tambo": PRINCIPAL})
        self.assertEqual(r.status_code, 400)
        mio = self.entrar("encargado")
        self.assertEqual(mio.post("/api/tambos/baja", json={"tambo": MIO}).status_code, 400)
        self.assertEqual(mio.post("/api/tambos/baja", json={"tambo": OTRO}).status_code, 403)
        self.assertEqual(tambos_registro.leer()["bajas"], {})
        # La pantalla ofrece «Dar de baja» solo donde se acepta.
        def con_boton(cliente):
            return [t["id"] for t in cliente.get("/api/tambos/administrar").get_json()["tambos"] if t["puede_baja"]]
        self.assertEqual(con_boton(mio), [])
        self.assertIn(OTRO, con_boton(self.entrar("dueno")))
        self.assertNotIn(PRINCIPAL, con_boton(self.entrar("dueno")))

    def test_quien_solo_tenia_uno_que_se_dio_de_baja_no_ve_otro(self):
        auth.crear("solo", CLAVE, "operario", [OTRO])
        solo = self.entrar("solo")
        self.assertEqual(self.entrar("dueno").post("/api/tambos/baja", json={"tambo": OTRO}).status_code, 200)
        self.assertEqual(self.ids_de(solo), [])
        self.assertEqual(solo.get("/api/dashboard").status_code, 403)
        self.assertEqual(self.leidos, [])

    def test_la_baja_corta_los_envios_programados(self):
        self.assertEqual(self.entrar("dueno").post("/api/tambos/baja", json={"tambo": OTRO}).status_code, 200)
        self.assertTrue(tambos.de_baja(OTRO))
        self.assertFalse(tambos.de_baja(PRINCIPAL))


class TestUsuariosYTambos(Base):
    def crear(self, cliente, rol, lista, nombre="nuevo"):
        return cliente.post("/api/usuarios", json={"usuario": nombre, "password": CLAVE, "rol": rol, "tambos": lista})

    def cambiar(self, cliente, **datos):
        return cliente.post("/api/usuarios/cambiar", json=datos)

    def test_un_administrador_con_lista_no_se_agranda(self):
        mio = self.entrar("encargado")
        for rol, lista in (("superadmin", None), ("operario", None), ("admin", [MIO, PRINCIPAL]), ("operario", [PRINCIPAL]),
                           ("operario", []), ("admin", None)):
            with self.subTest(rol=rol, tambos=lista):
                self.assertEqual(self.crear(mio, rol, lista).status_code, 403)
        self.assertIsNone(self.usuario("nuevo"))
        for cambio in ({"usuario": "dueno", "password": "otra-clave-larga"}, {"usuario": "dueno", "activo": False},
                       {"usuario": "dueno", "rol": "operario"}):
            with self.subTest(cambio=cambio):
                self.assertEqual(self.cambiar(mio, **cambio).status_code, 403)
        self.assertEqual(self.cambiar(mio, usuario="encargado", tambos=[MIO, PRINCIPAL]).status_code, 400)
        self.assertEqual(self.cambiar(mio, usuario="encargado", rol="superadmin").status_code, 400)
        self.assertEqual(self.usuario("encargado")["tambos"], [MIO])
        self.assertEqual((self.usuario("dueno")["rol"], self.usuario("dueno")["activo"]), ("superadmin", True))

    def test_no_toca_a_quien_ve_un_tambo_que_el_no(self):
        auth.crear("regional", CLAVE, "operario", [MIO, OTRO])
        mio = self.entrar("encargado")
        self.assertNotIn("regional", [u["usuario"] for u in mio.get("/api/usuarios").get_json()["usuarios"]])
        for cambio in ({"password": "otra-clave-larga"}, {"activo": False}, {"tambos": [MIO]}):
            with self.subTest(cambio=cambio):
                self.assertEqual(self.cambiar(mio, usuario="regional", **cambio).status_code, 403)

    def test_dentro_de_sus_tambos_hace_todo(self):
        mio = self.entrar("encargado")
        d = mio.get("/api/usuarios").get_json()
        self.assertEqual(([t["id"] for t in d["tambos"]], d["puede_dar_todos"]), ([MIO], False))
        self.assertEqual([u["usuario"] for u in d["usuarios"]], ["encargado"])
        self.assertNotIn("superadmin", [n["id"] for n in d["niveles"]])
        self.assertEqual(self.crear(mio, "operario", [MIO]).status_code, 200)
        self.assertEqual(self.cambiar(mio, usuario="nuevo", password="otra-clave-larga").status_code, 200)
        self.assertEqual(self.cambiar(mio, usuario="nuevo", rol="admin").status_code, 200)
        self.assertEqual(self.usuario("nuevo")["tambos"], [MIO])

    def test_cambiar_los_tambos_vale_en_el_pedido_siguiente(self):
        auth.crear("tambero", CLAVE, "operario", [MIO])
        tambero, dueno = self.entrar("tambero"), self.entrar("dueno")
        self.assertEqual(self.cambiar(dueno, usuario="tambero", tambos=[OTRO]).status_code, 200)
        self.assertEqual(self.ids_de(tambero), [OTRO])
        self.assertEqual(tambero.get(f"/api/tareas?tambo={MIO}").status_code, 403)
        self.assertEqual(self.cambiar(dueno, usuario="tambero", tambos=None).status_code, 200)
        self.assertEqual(self.ids_de(tambero), tambos.ids())

    def test_para_pasar_a_administrador_hay_que_decir_de_que_tambos(self):
        dueno = self.entrar("dueno")
        self.assertEqual(self.crear(dueno, "operario", None).status_code, 200)
        self.assertEqual(self.cambiar(dueno, usuario="nuevo", rol="admin").status_code, 400)
        self.assertEqual(self.cambiar(dueno, usuario="nuevo", rol="admin", tambos=[MIO]).status_code, 200)
        self.assertEqual(self.cambiar(dueno, usuario="nuevo", rol="superadmin").status_code, 200)
        self.assertEqual((self.usuario("nuevo")["rol"], self.usuario("nuevo")["tambos"]), ("superadmin", None))

    def test_siempre_queda_un_superadministrador(self):
        r = self.cambiar(self.entrar("dueno"), usuario="dueno", activo=False)
        self.assertEqual(r.status_code, 400)
        auth.crear("otro_dueno", CLAVE, "superadmin")
        self.assertEqual(self.cambiar(self.entrar("otro_dueno"), usuario="dueno", activo=False).status_code, 200)
        with self.assertRaises(ValueError):
            auth.cambiar("otro_dueno", rol="admin", tambos=[MIO])

    def test_los_usuarios_que_ya_estaban_siguen_viendo_todo(self):
        """El archivo de antes no tiene tambos: un «admin» así pasa a superadministrador y el resto ve todos."""
        with open(auth._RUTA_USUARIOS, "w", encoding="utf-8") as f:
            json.dump({"viejo": {"password_hash": generate_password_hash(CLAVE), "rol": "admin"},
                       "peon": {"password_hash": generate_password_hash(CLAVE), "rol": "operario"}}, f)
        viejo, peon = self.entrar("viejo"), self.entrar("peon")
        self.assertEqual((self.ids_de(viejo), self.ids_de(peon)), (tambos.ids(), tambos.ids()))
        self.assertEqual(self.usuario("viejo")["rol"], "superadmin")
        self.assertEqual(viejo.get("/api/tambos/administrar").get_json()["puede_agregar"], True)
        self.assertEqual(self.crear(viejo, "operario", [MIO]).status_code, 200)
        with open(auth._RUTA_USUARIOS, encoding="utf-8") as f:       # y el archivo sigue sirviendo para la versión anterior
            self.assertEqual(json.load(f)["viejo"]["rol"], "admin")


class TestConexionSoloSuperadministrador(Base):
    def guardar(self, cliente, **datos):
        return cliente.post(f"/api/configuracion?tambo={MIO}", json=datos)

    def test_un_administrador_con_lista_no_cambia_de_donde_salen_los_datos(self):
        mio = self.entrar("encargado")
        d = mio.get("/api/configuracion").get_json()
        self.assertIn("ip", d["campos_bloqueados"])
        for campo, valor in (("ip", "10.9.9.9"), ("base_datos", "DDM_OTRA"), ("usuario", "otro"), ("contrasena", "x"),
                             ("mixerone_cliente", "999"), ("laser_tambo", "1"), ("ruta_precios", "C:\\x.xlsx")):
            with self.subTest(campo=campo):
                self.assertEqual(self.guardar(mio, **{campo: valor}).status_code, 403)
        self.assertEqual(self.guardar(mio, nombre="Otro nombre", personas=3).status_code, 200)
        self.assertEqual(self.guardar(mio, ip=None, base_datos=None).status_code, 200)       # sin cambios: pasa
        self.assertEqual(mio.get("/api/configuracion/bases").status_code, 403)
        self.assertEqual(mio.get("/api/configuracion/mixerone/establecimientos").status_code, 403)

    def test_el_superadministrador_si(self):
        dueno = self.entrar("dueno")
        self.assertEqual(dueno.get(f"/api/configuracion?tambo={MIO}").get_json()["campos_bloqueados"], [])
        self.assertEqual(self.guardar(dueno, ip="10.9.9.9", base_datos="DDM").status_code, 200)


class TestAgenteYWhatsApp(Base):
    class _Respuesta:
        stop_reason = "end_turn"

        class _Texto:
            type, text = "text", "listo"

            def model_dump(self, **_):
                return {"type": "text", "text": self.text}

        content = [_Texto()]

    def herramientas(self, **opciones):
        vistas = []

        def crear(**pedido):
            vistas.extend(h["name"] for h in pedido["tools"])
            return self._Respuesta()

        with mock.patch.object(agente, "_client", lambda: mock.Mock(messages=mock.Mock(create=crear))):
            agente.responder("¿cuánta leche hubo?", MIO, **opciones)
        return vistas

    def test_las_herramientas_del_agente_no_salen_de_su_tambo(self):
        cliente = agente._cliente_interno(MIO)
        self.assertEqual(cliente.get(f"/api/dashboard?tambo={PRINCIPAL}").status_code, 403)
        self.assertNotEqual(cliente.get(f"/api/dashboard?tambo={MIO}").status_code, 403)
        self.esperar_hilos()
        self.assertEqual(set(self.leidos), {MIO})

    def test_sin_sql_libre_la_herramienta_no_se_ofrece(self):
        self.assertIn("sql_libre", self.herramientas())
        self.assertNotIn("sql_libre", self.herramientas(sql_libre=False))

    def test_el_sql_libre_se_corta_si_la_base_tiene_rebanos_de_otros(self):
        """Dos tambos pueden compartir una base (los separa el rebaño) y el SQL de la IA la lee entera."""
        mio, dueno = self.entrar("encargado"), self.entrar("dueno")
        with mock.patch.object(app.ai, "api_disponible", return_value=True), \
             mock.patch.object(app.ai, "pregunta_a_sql", side_effect=RuntimeError("sin IA")) as pregunta:
            with mock.patch.object(app, "_solo_sus_rebanos", return_value=False):
                r = mio.post(f"/api/preguntar?tambo={MIO}", json={"pregunta": "x"})
                self.assertEqual(r.status_code, 403, r.get_data(as_text=True))
                pregunta.assert_not_called()
                self.assertEqual(dueno.post(f"/api/preguntar?tambo={MIO}", json={"pregunta": "x"}).status_code, 502)
            with mock.patch.object(app, "_solo_sus_rebanos", return_value=True):
                self.assertEqual(mio.post(f"/api/preguntar?tambo={MIO}", json={"pregunta": "x"}).status_code, 502)

    def test_ante_la_duda_la_base_no_es_solo_suya(self):
        self.assertFalse(app._solo_sus_rebanos(MIO))                       # no se pudo leer
        with mock.patch.object(app.db, "run_query", return_value={"rows": [[1], [6]]}), \
             mock.patch.object(app.tambos, "rebanos_de", return_value=[1]):
            self.assertFalse(app._solo_sus_rebanos(MIO))
        with mock.patch.object(app.db, "run_query", return_value={"rows": [[1]]}), \
             mock.patch.object(app.tambos, "rebanos_de", return_value=[1]):
            self.assertTrue(app._solo_sus_rebanos(MIO))

    def test_los_numeros_de_whatsapp_de_otro_tambo_ni_se_ven_ni_se_pisan(self):
        ajeno = {"numero": "+5492392000001", "tambo": PRINCIPAL, "nombre": "Ajeno"}
        propio = {"numero": "+5492392000002", "tambo": MIO, "nombre": "Propio"}
        whatsapp_ia.guardar([ajeno])
        mio = self.entrar("encargado")
        self.assertEqual(mio.get("/api/whatsapp_ia/autorizados").get_json()["autorizados"], [])
        ruta = "/api/whatsapp_ia/autorizados"
        self.assertEqual(mio.post(ruta, json={"autorizados": [{**propio, "tambo": PRINCIPAL}]}).status_code, 403)
        r = mio.post(ruta, json={"autorizados": [propio]})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(sorted(a["tambo"] for a in whatsapp_ia.listar()), sorted([MIO, PRINCIPAL]))


if __name__ == "__main__":
    unittest.main()
