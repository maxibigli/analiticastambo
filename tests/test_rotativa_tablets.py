"""Las tablets de la rotativa: tres niveles de usuario, cada uno con UNA pantalla (05/12/2026).

El pedido: «que el operario de palco solo acceda a ver la gráfica de la rotativa (…) como hacemos con los check-list, y en
otro vínculo el tratamiento y detalle de los animales en revisión, y una tercera con el detalle de un animal en una posición
seleccionada: tres pantallas para tres tablets, con distinta información».

Sin red ni base de DelPro: los usuarios van a una carpeta temporal, `app` se importa sin arrancar sus hilos y las consultas
no salen (en la PC de desarrollo el tambo por defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_tablets -v
"""
import datetime
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import auth
import tambos

TUNEL = {"CF-Connecting-IP": "203.0.113.9"}          # así llega un pedido por internet
PANTALLAS = {"palco": "rotativa_palco", "revision": "rotativa_revision", "puesto": "rotativa_puesto"}
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)


def _leer(*ruta) -> str:
    with open(os.path.join(RAIZ, *ruta), encoding="utf-8") as f:
        return f.read()


def _funcion(codigo: str, cabecera: str) -> str:
    i = codigo.index(cabecera)
    return codigo[i:codigo.index("\n}\n", i) + 3]


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        for parche in (mock.patch.object(auth, "_RUTA_USUARIOS", os.path.join(carpeta.name, "usuarios.json")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(tambos, "tipo_sala", lambda tambo: "rotativa"),
                       mock.patch.dict(os.environ, {"LACTIA_URL_PUBLICA": "https://tambo.ejemplo.invalid/"})):
            parche.start()
            self.addCleanup(parche.stop)
        auth._intentos_fallidos.clear()
        auth.crear_o_actualizar("jefe", "clave-del-jefe", "admin")
        auth.crear_o_actualizar("tambero", "clave-del-tambero", "operario")
        for rol in PANTALLAS:
            auth.crear_o_actualizar(f"tablet-{rol}", "clave-de-tablet", rol)

    def entrar(self, usuario, clave, siguiente=None):
        c = app.app.test_client()
        r = c.post("/login", query_string={"siguiente": siguiente} if siguiente else None,
                   data={"usuario": usuario, "password": clave})
        return c, r

    def tablet(self, rol):
        return self.entrar(f"tablet-{rol}", "clave-de-tablet")[0]

    def jefe(self):
        return self.entrar("jefe", "clave-del-jefe")[0]

    def tambero(self):
        return self.entrar("tambero", "clave-del-tambero")[0]


class TestCadaTabletAbreSoloLoSuyo(Base):
    def alcanzadas(self, cliente):
        """Recorre TODAS las rutas con las vistas reemplazadas (no se ejecuta nada) y anota cuáles dejó pasar."""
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
                    or regla.rule.startswith(("/static/", "/api/iot/ingreso/", "/vigilat/c/"))}
        return pasaron, frenadas, publicas

    def test_cada_nivel_abre_su_pantalla_los_datos_en_vivo_y_salir_y_nada_mas(self):
        for rol, vista in PANTALLAS.items():
            with self.subTest(rol=rol):
                pasaron, frenadas, publicas = self.alcanzadas(self.tablet(rol))
                self.assertEqual(pasaron - publicas, {vista, "rotativa_manifest", "api_ordeno", "logout"})
                self.assertGreater(len(frenadas), 150)
                for metodo, url, codigo, destino in frenadas:
                    with self.subTest(metodo=metodo, url=url):
                        if url.startswith("/api/"):
                            self.assertEqual(codigo, 403)
                        else:
                            self.assertEqual((codigo, destino), (302, f"/rotativa/{rol}"))

    def test_administrador_y_operario_abren_las_tres(self):
        for cliente in (self.jefe(), self.tambero()):
            pasaron, _, _ = self.alcanzadas(cliente)
            self.assertLessEqual(set(PANTALLAS.values()) | {"rotativa_manifest"}, pasaron)

    def test_al_entrar_va_directo_a_su_pantalla(self):
        for rol in PANTALLAS:
            for pedido in (None, "/", "/checklist/", "/rotativa/otra"):
                with self.subTest(rol=rol, siguiente=pedido):
                    _, r = self.entrar(f"tablet-{rol}", "clave-de-tablet", siguiente=pedido)
                    self.assertEqual((r.status_code, r.headers["Location"]), (302, f"/rotativa/{rol}"))

    def test_el_ingreso_de_la_tablet_dice_que_es_de_la_rotativa_y_al_salir_vuelve_ahi(self):
        sin_sesion = app.app.test_client()
        r = sin_sesion.get("/rotativa/palco")
        self.assertEqual(r.status_code, 302)
        self.assertIn("Rotativa del tambo", sin_sesion.get(r.headers["Location"]).get_data(as_text=True))
        c = self.tablet("revision")
        salida = c.get("/logout")
        self.assertIn("siguiente=", salida.headers["Location"])
        self.assertIn("revision", salida.headers["Location"])
        self.assertIn("Rotativa del tambo", c.get(salida.headers["Location"]).get_data(as_text=True))
        self.assertEqual(c.get("/api/ordeno?modo=vivo").status_code, 401)
        self.assertEqual(self.jefe().get("/logout").headers["Location"], "/login")

    def test_no_manda_comandos_de_voz_desde_internet(self):
        with mock.patch.object(app.voz_stt, "transcribir", return_value="x") as oir, \
             mock.patch.object(app, "_ejecutar_comando_voz", return_value="hecho") as hacer:
            for rol in PANTALLAS:
                with self.subTest(rol=rol):
                    r = self.tablet(rol).post("/api/iot/pantalla/voz", data=b"wav", headers=TUNEL)
                    self.assertEqual(r.status_code, 403)
            oir.assert_not_called()
            hacer.assert_not_called()


class TestLosDatos(Base):
    """`/api/ordeno` con la base de mentira: lo que hay en la memoria de la app y qué se manda a recalcular."""

    def setUp(self):
        super().setUp()
        self.tambo = tambos.resolver("")
        self.pedidas = []
        parche = mock.patch.object(app, "_refresh_async", lambda tambo, consulta, *a: self.pedidas.append(consulta))
        parche.start()
        self.addCleanup(parche.stop)
        memoria = mock.patch.dict(app._cache, {}, clear=True)
        memoria.start()
        self.addCleanup(memoria.stop)
        self.guardar("ordeno_vivo", hace_s=0)

    def guardar(self, consulta, hace_s):
        ahora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        app._cache[app._clave(self.tambo, consulta)] = (
            time.time() - hace_s, {"columns": ["momento_ordeno", "posicion", "rp", "visita"], "rows": [[ahora, 7, 4521, 99]]})

    def test_una_tablet_siempre_recibe_el_ordeno_en_vivo(self):
        """El «último ordeño» completo es una consulta de minutos y la simulación parte de él: una tablet no los dispara."""
        for rol in PANTALLAS:
            for modo in ("", "?modo=sesion", "?modo=simulacion", "?modo=simulacion&reiniciar=1"):
                with self.subTest(rol=rol, modo=modo):
                    self.pedidas.clear()
                    r = self.tablet(rol).get("/api/ordeno" + modo)
                    self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
                    d = r.get_json()
                    self.assertEqual((d["modo"], d["simulacion"], d["vacas"]), ("vivo", False, 1))
                    self.assertNotIn("ordeno", self.pedidas)

    def test_dice_cuando_se_leyeron_los_datos_si_estan_atrasados(self):
        d = self.tablet("palco").get("/api/ordeno?modo=vivo").get_json()
        self.assertNotIn("vencido", d)
        self.guardar("ordeno_vivo", hace_s=30 * 60)
        d = self.tablet("palco").get("/api/ordeno?modo=vivo").get_json()
        self.assertIs(d["vencido"], True)
        self.assertRegex(d["leido"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")


class TestPantallas(Base):
    def test_cada_pantalla_trae_su_manifest_su_configuracion_y_el_dibujo_compartido(self):
        for rol in PANTALLAS:
            with self.subTest(rol=rol):
                pagina = self.tablet(rol).get(f"/rotativa/{rol}").get_data(as_text=True)
                enlace = re.search(r"<link[^>]*rel=\"manifest\"[^>]*>", pagina).group(0)
                self.assertIn(f'href="/rotativa/{rol}/manifest.webmanifest"', enlace)
                self.assertIn('crossorigin="use-credentials"', enlace)
                self.assertRegex(pagina, rf'"pantalla":\s*"{rol}"')
                self.assertRegex(pagina, r'"simulacion":\s*false')
                dibujo, tablet = pagina.index("js/rotativa_dibujo.js"), pagina.index("js/rotativa_tablet.js")
                self.assertLess(dibujo, tablet)

    def test_solo_el_palco_lleva_la_rueda_y_solo_el_puesto_el_selector(self):
        paginas = {rol: self.jefe().get(f"/rotativa/{rol}").get_data(as_text=True) for rol in PANTALLAS}
        for ident, de_quien in (('id="rueda"', "palco"), ('id="rot-leyenda"', "palco"), ('id="lista"', "revision"),
                                ('id="detalle"', "puesto"), ('id="grilla"', "puesto")):
            with self.subTest(ident=ident):
                self.assertEqual([rol for rol, pagina in paginas.items() if ident in pagina], [de_quien])

    def test_el_administrador_puede_probarlas_en_simulacion_y_la_tablet_no(self):
        self.assertRegex(self.jefe().get("/rotativa/palco?sim=1").get_data(as_text=True), r'"simulacion":\s*true')
        self.assertRegex(self.tablet("palco").get("/rotativa/palco?sim=1").get_data(as_text=True), r'"simulacion":\s*false')

    def test_el_manifest_de_cada_una_arranca_en_ella(self):
        for rol in PANTALLAS:
            with self.subTest(rol=rol):
                m = self.tablet(rol).get(f"/rotativa/{rol}/manifest.webmanifest").get_json()
                self.assertEqual((m["start_url"], m["scope"], m["display"]), (f"/rotativa/{rol}",) * 2 + ("standalone",))
        self.assertEqual(self.jefe().get("/rotativa/otra/manifest.webmanifest").status_code, 404)

    def test_un_tambo_sin_rotativa_lo_dice_y_no_pide_nada(self):
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "convencional"):
            pagina = self.jefe().get("/rotativa/palco").get_data(as_text=True)
        self.assertIn("no tiene rotativa", pagina)
        self.assertNotIn("rotativa_tablet.js", pagina)


class TestLaWebUsaElMismoDibujo(Base):
    """El dibujo y las tarjetas salen de `static/js/rotativa_dibujo.js` en la web y en las tablets. Si la página volviera a
    declarar algo de ahí, con `const` se rompe TODA la web y con `function` la web y las tablets empiezan a decir cosas
    distintas sin que nada lo avise."""

    def _guion_principal(self):
        pagina = self.jefe().get("/").get_data(as_text=True)
        propios = re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", pagina, re.S)
        principal = next(m for m in propios if "function renderRotativa(" in m.group(1))
        self.assertLess(pagina.index("js/rotativa_dibujo.js"), principal.start())
        return principal.group(1)

    def test_la_pagina_carga_el_dibujo_antes_y_no_vuelve_a_declarar_nada_de_el(self):
        principal = self._guion_principal()
        declaracion = r"^(?:async )?(?:function|const|let|var|class) "
        nombres = re.findall(declaracion + r"(\w+)", _leer("static", "js", "rotativa_dibujo.js"), re.M)
        self.assertIn("dibujoRueda", nombres)
        self.assertEqual([n for n in nombres if re.search(declaracion + rf"{n}\b", principal, re.M)], [])

    @unittest.skipUnless(NODE, "hace falta node para compilar el JavaScript de la pantalla")
    def test_la_pagina_con_el_dibujo_compartido_compila(self):
        junto = _leer("static", "js", "rotativa_dibujo.js") + "\n" + self._guion_principal()
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "pagina.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(junto)
            r = subprocess.run([NODE, "--check", ruta], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_las_tablets_escriben_los_numeros_y_los_textos_igual_que_la_web(self):
        web, tablet = _leer("templates", "index.html"), _leer("static", "js", "rotativa_tablet.js")
        for cabecera in ("function fmt(", "function escHtml("):
            with self.subTest(funcion=cabecera):
                sin_comentarios = [re.sub(r"^\s*//.*\n", "", _funcion(c, cabecera), flags=re.M) for c in (tablet, web)]
                self.assertEqual(*sin_comentarios)


class TestPanelDeUsuarios(Base):
    def test_ofrece_los_tres_niveles_con_su_enlace(self):
        d = self.jefe().get("/api/usuarios").get_json()
        self.assertEqual([n["id"] for n in d["niveles"]], ["checklist", "palco", "revision", "puesto", "operario", "admin"])
        self.assertEqual({t["rol"]: t["url"] for t in d["enlaces_tablets"]},
                         {rol: f"https://tambo.ejemplo.invalid/rotativa/{rol}" for rol in PANTALLAS})
        pagina = self.jefe().get("/").get_data(as_text=True)
        self.assertIn('id="cfg-usu-tablets"', pagina)

    def test_se_crea_un_usuario_de_tablet_desde_la_web(self):
        r = self.jefe().post("/api/usuarios", json={"usuario": "palco 1", "password": "vaquita123", "rol": "palco"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(self.entrar("palco 1", "vaquita123")[1].headers["Location"], "/rotativa/palco")


if __name__ == "__main__":
    unittest.main()
