"""La tablet de la rotativa: UN nivel de usuario («revisión») con UNA pantalla (06/12/2026).

El 05/12/2026 eran tres niveles (palco, revisión y puesto), cada uno con su pantalla. El 06/12 el usuario pidió uno solo: al
entrar se ve la rueda de la rotativa con las vacas para revisar al lado y, tocando una vaca, su ficha (la misma de la web).
Esa pantalla además se ofrece en la web, al lado del selector de tambo, para quien trabaja con una tablet o una pantalla táctil.

Sin red ni base de DelPro: los usuarios van a una carpeta temporal, `app` se importa sin arrancar sus hilos y las consultas
no salen (en la PC de desarrollo el tambo por defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_tablets -v
"""
import pagina_web
import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import auth
import tambos

TUNEL = {"CF-Connecting-IP": "203.0.113.9"}          # así llega un pedido por internet
ROL = "revision"
VISTA = "rotativa_revision"
# Lo único que abre ese nivel: su pantalla (la de la rueda o la de la sala convencional), el manifest para instalarla, los
# datos en vivo (con las unidades a mirar), la ficha de una vaca y salir.
PERMITIDAS = {VISTA, "rotativa_manifest", "sala_revision", "sala_manifest", "api_ordeno", "api_rotativa_unidades",
              "api_sala", "api_sala_panel", "api_animal_historico", "logout"}
VIEJOS = ("palco", "puesto")                         # los niveles de antes de unificar las tablets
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
        auth.crear_o_actualizar("tablet", "clave-de-tablet", ROL)

    def entrar(self, usuario, clave, siguiente=None):
        c = app.app.test_client()
        r = c.post("/login", query_string={"siguiente": siguiente} if siguiente else None,
                   data={"usuario": usuario, "password": clave})
        return c, r

    def tablet(self):
        return self.entrar("tablet", "clave-de-tablet")[0]

    def jefe(self):
        return self.entrar("jefe", "clave-del-jefe")[0]

    def tambero(self):
        return self.entrar("tambero", "clave-del-tambero")[0]

    def usuario_con_nivel_viejo(self, usuario, rol):
        """Un usuario de antes: el archivo guarda «palco» o «puesto» y ya no se puede crear así desde ningún lado."""
        auth.crear_o_actualizar(usuario, "clave-de-tablet", ROL)
        with open(auth._RUTA_USUARIOS, encoding="utf-8") as f:
            datos = json.load(f)
        datos[usuario]["rol"] = rol
        with open(auth._RUTA_USUARIOS, "w", encoding="utf-8") as f:
            json.dump(datos, f)


class TestLaTabletAbreSoloLoSuyo(Base):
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
                    or regla.rule.startswith(("/static/", "/api/iot/ingreso/", "/api/ia/ingreso/", "/vigilat/c/"))}
        return pasaron, frenadas, publicas

    def test_abre_su_pantalla_los_datos_en_vivo_la_ficha_de_la_vaca_y_salir_y_nada_mas(self):
        pasaron, frenadas, publicas = self.alcanzadas(self.tablet())
        self.assertEqual(pasaron - publicas, PERMITIDAS)
        self.assertGreater(len(frenadas), 150)
        for metodo, url, codigo, destino in frenadas:
            with self.subTest(metodo=metodo, url=url):
                if url.startswith("/api/"):
                    self.assertEqual(codigo, 403)
                else:
                    self.assertEqual((codigo, destino), (302, f"/rotativa/{ROL}"))

    def test_el_nivel_unico_es_el_de_las_tablets(self):
        self.assertEqual(auth.ROLES_DE_TABLET, (ROL,))
        self.assertEqual(set(app._NIVELES_RESTRINGIDOS[ROL][0]), PERMITIDAS)

    def test_administrador_y_operario_abren_la_pantalla_y_su_manifest(self):
        for cliente in (self.jefe(), self.tambero()):
            pasaron, _, _ = self.alcanzadas(cliente)
            self.assertLessEqual({VISTA, "rotativa_manifest", "sala_revision", "sala_manifest"}, pasaron)

    def test_al_entrar_va_directo_a_su_pantalla(self):
        for pedido in (None, "/", "/checklist/", "/rotativa/otra", "/rotativa/palco"):
            with self.subTest(siguiente=pedido):
                _, r = self.entrar("tablet", "clave-de-tablet", siguiente=pedido)
                self.assertEqual((r.status_code, r.headers["Location"]), (302, f"/rotativa/{ROL}"))

    def test_el_ingreso_de_la_tablet_dice_que_es_de_la_rotativa_y_al_salir_vuelve_ahi(self):
        sin_sesion = app.app.test_client()
        r = sin_sesion.get(f"/rotativa/{ROL}")
        self.assertEqual(r.status_code, 302)
        self.assertIn("Rotativa del tambo", sin_sesion.get(r.headers["Location"]).get_data(as_text=True))
        c = self.tablet()
        salida = c.get("/logout")
        self.assertIn("siguiente=", salida.headers["Location"])
        self.assertIn(ROL, salida.headers["Location"])
        self.assertIn("Rotativa del tambo", c.get(salida.headers["Location"]).get_data(as_text=True))
        self.assertEqual(c.get("/api/ordeno?modo=vivo").status_code, 401)
        self.assertEqual(self.jefe().get("/logout").headers["Location"], "/login")

    def test_no_manda_comandos_de_voz_desde_internet(self):
        with mock.patch.object(app.voz_stt, "transcribir", return_value="x") as oir, \
             mock.patch.object(rutas.iot, "_ejecutar_comando_voz", return_value="hecho") as hacer:
            r = self.tablet().post("/api/iot/pantalla/voz", data=b"wav", headers=TUNEL)
            self.assertEqual(r.status_code, 403)
            oir.assert_not_called()
            hacer.assert_not_called()


class TestLosNivelesDeAntes(Base):
    """Las tres tablets del 05/12/2026 pasaron a una. Los usuarios que ya estaban creados como «palco» o «puesto» (y las
    direcciones que ya habían copiado) siguen sirviendo: son el mismo nivel, «revisión»."""

    def test_un_usuario_de_antes_entra_a_la_pantalla_de_ahora_y_figura_con_el_nivel_nuevo(self):
        for rol in VIEJOS:
            with self.subTest(rol=rol):
                usuario = f"tablet {rol}"
                self.usuario_con_nivel_viejo(usuario, rol)
                _, r = self.entrar(usuario, "clave-de-tablet")
                self.assertEqual((r.status_code, r.headers["Location"]), (302, f"/rotativa/{ROL}"))
                self.assertEqual({u["usuario"]: u["rol"] for u in auth.listar()}[usuario], ROL)

    def test_la_sesion_que_se_abrio_con_el_nivel_viejo_sigue_andando(self):
        self.usuario_con_nivel_viejo("viejo", "palco")
        c = app.app.test_client()
        with c.session_transaction() as s:
            s["usuario"], s["rol"], s["sello"] = "viejo", "palco", auth.sello_de("viejo")
            s.permanent = True
        self.assertEqual(c.get(f"/rotativa/{ROL}").status_code, 200)
        self.assertEqual(c.get("/api/animal/historico?rp=x").status_code, 400)       # pasó el control de nivel (RP inválido)
        self.assertEqual(c.get("/api/dashboard").status_code, 403)
        with c.session_transaction() as s:
            self.assertEqual(s["rol"], ROL)

    def test_ya_no_se_crean_usuarios_con_esos_niveles(self):
        for rol in VIEJOS:
            with self.subTest(rol=rol):
                r = self.jefe().post("/api/usuarios", json={"usuario": "nuevo", "password": "vaquita123", "rol": rol})
                self.assertEqual(r.status_code, 400, r.get_data(as_text=True))
                with self.assertRaises(ValueError):
                    auth.crear_o_actualizar("nuevo", "vaquita123", rol)

    def test_las_pantallas_de_antes_llevan_a_la_de_ahora_con_el_tambo_y_nada_mas(self):
        jefe = self.jefe()
        for vieja in VIEJOS:
            with self.subTest(vieja=vieja):
                r = jefe.get(f"/rotativa/{vieja}?tambo=lamartina&sim=1&otro=1&_external=1")
                self.assertEqual(r.status_code, 302)
                destino = urlparse(r.headers["Location"])
                self.assertEqual((destino.scheme, destino.netloc, destino.path), ("", "", f"/rotativa/{ROL}"))
                self.assertEqual(parse_qs(destino.query), {"tambo": ["lamartina"], "sim": ["1"]})
                sin_nada = jefe.get(f"/rotativa/{vieja}")
                self.assertEqual(sin_nada.headers["Location"], f"/rotativa/{ROL}")

    def test_el_manifest_de_las_de_antes_ya_no_existe(self):
        for vieja in VIEJOS:
            self.assertEqual(self.jefe().get(f"/rotativa/{vieja}/manifest.webmanifest").status_code, 404)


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
        for modo in ("", "?modo=sesion", "?modo=simulacion", "?modo=simulacion&reiniciar=1"):
            with self.subTest(modo=modo):
                self.pedidas.clear()
                r = self.tablet().get("/api/ordeno" + modo)
                self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
                d = r.get_json()
                self.assertEqual((d["modo"], d["simulacion"], d["vacas"]), ("vivo", False, 1))
                self.assertNotIn("ordeno", self.pedidas)

    def test_dice_cuando_se_leyeron_los_datos_si_estan_atrasados(self):
        d = self.tablet().get("/api/ordeno?modo=vivo").get_json()
        self.assertNotIn("vencido", d)
        self.guardar("ordeno_vivo", hace_s=30 * 60)
        d = self.tablet().get("/api/ordeno?modo=vivo").get_json()
        self.assertIs(d["vencido"], True)
        self.assertRegex(d["leido"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")


class TestLaFichaDeLaVaca(Base):
    """Tocar una vaca abre su historial, como en la web: la tablet puede pedirlo (y solo ese) con sus datos del tambo."""

    def historial(self, **cambios):
        vacio = {"columns": [], "rows": []}
        tablas = {"tratamientos": vacio, "produccion": {"columns": ["fecha", "kg"], "rows": [["2026-12-01", 41.5]]},
                  "reproduccion": vacio, "controles": vacio,
                  "quien": {"columns": ["grupo", "del"], "rows": [["Rodeo 1", 120]]}}
        tablas.update(cambios)
        return mock.patch.object(app.db, "run_query", side_effect=[tablas["tratamientos"], tablas["produccion"],
                                                                      tablas["reproduccion"], tablas["controles"],
                                                                      tablas["quien"]])

    def test_la_tablet_pide_el_historial_de_una_vaca_y_lo_recibe(self):
        with self.historial() as consulta:
            r = self.tablet().get("/api/animal/historico?rp=3456&tambo=ponderosa")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        d = r.get_json()
        self.assertEqual((d["rp"], d["produccion"]), (3456, [{"fecha": "2026-12-01", "kg": 41.5}]))
        self.assertEqual(d["animal"], {"grupo": "Rodeo 1", "del": 120})          # quién es, bajo el título
        self.assertEqual(consulta.call_count, 5)

    def test_una_vaca_sin_identificar_no_tiene_historial(self):
        for rp in ("", "0", "-5", "abc"):
            with self.subTest(rp=rp):
                self.assertEqual(self.tablet().get(f"/api/animal/historico?rp={rp}").status_code, 400)

    def test_sin_sesion_no_hay_historial(self):
        self.assertEqual(app.app.test_client().get("/api/animal/historico?rp=3456").status_code, 401)


class TestLaPantalla(Base):
    def pagina(self, cliente=None, url=f"/rotativa/{ROL}"):
        return (cliente or self.tablet()).get(url).get_data(as_text=True)

    def test_trae_su_manifest_su_configuracion_y_sus_guiones_en_orden(self):
        pagina = self.pagina()
        enlace = re.search(r"<link[^>]*rel=\"manifest\"[^>]*>", pagina).group(0)
        self.assertIn(f'href="/rotativa/{ROL}/manifest.webmanifest"', enlace)
        self.assertIn('crossorigin="use-credentials"', enlace)
        self.assertRegex(pagina, rf'"pantalla":\s*"{ROL}"')
        self.assertRegex(pagina, r'"simulacion":\s*false')
        # El dibujo de la rueda, las tarjetas de las unidades y la ficha de la vaca son los de la web, y los usa la tablet al
        # final.
        dibujo, unidades, ficha, tablet = (pagina.index(f"js/{n}.js") for n in
                                           ("rotativa_dibujo", "unidades_dibujo", "historial_vaca", "rotativa_tablet"))
        self.assertLess(dibujo, ficha)
        self.assertLess(unidades, tablet)
        self.assertLess(ficha, tablet)
        self.assertIn("css/historial_vaca.css", pagina)
        self.assertIn("css/sala.css", pagina)
        self.assertRegex(pagina, r'<script[^>]*src="/static/js/chart\.umd\.min\.js\?v=\d+"')

    def test_lleva_la_rueda_la_lista_para_revisar_y_la_ventana_de_la_ficha(self):
        pagina = self.pagina()
        for ident in ('id="rueda"', 'id="rot-leyenda"', 'id="resumen"', 'id="lista"', 'id="hv-fondo"', 'id="hv-cuerpo"',
                      'id="hv-titulo"', 'id="hv-cerrar"'):
            with self.subTest(ident=ident):
                self.assertEqual(pagina.count(ident), 1)
        for ident in ('id="detalle"', 'id="grilla"', 'id="menos"', 'id="mas"'):          # el selector de puesto ya no está
            with self.subTest(ident=ident):
                self.assertNotIn(ident, pagina)

    def test_la_ventana_de_la_ficha_es_la_misma_de_la_web(self):
        pagina = pagina_web.unir(self.jefe().get("/").get_data(as_text=True))
        self.assertEqual(pagina.count('id="hv-fondo"'), 1)
        self.assertEqual(pagina.count('href="/static/css/historial_vaca.css'), 1)
        self.assertEqual(pagina.count('src="/static/js/historial_vaca.js'), 1)
        # El marcado sale de una sola plantilla: lo que lleva el cuerpo de la ventana es lo mismo en las dos páginas.
        parcial = re.search(r'<div id="hv-fondo".*?<div id="hv-cuerpo"></div>', pagina, re.S).group(0)
        self.assertIn(parcial, self.pagina())

    def test_el_administrador_puede_probarla_en_simulacion_y_la_tablet_no(self):
        self.assertRegex(self.pagina(self.jefe(), f"/rotativa/{ROL}?sim=1"), r'"simulacion":\s*true')
        self.assertRegex(self.pagina(self.tablet(), f"/rotativa/{ROL}?sim=1"), r'"simulacion":\s*false')

    def test_la_tablet_sale_y_quien_entro_con_su_usuario_de_la_web_vuelve_a_lactia(self):
        self.assertIn('href="/logout"', self.pagina())
        self.assertNotIn('href="/"', self.pagina())
        self.assertIn('href="/"', self.pagina(self.jefe()))
        self.assertNotIn('href="/logout"', self.pagina(self.jefe()))

    def test_el_manifest_arranca_en_ella(self):
        m = self.tablet().get(f"/rotativa/{ROL}/manifest.webmanifest").get_json()
        self.assertEqual((m["start_url"], m["scope"], m["display"]), (f"/rotativa/{ROL}",) * 2 + ("standalone",))
        self.assertEqual(self.jefe().get("/rotativa/otra/manifest.webmanifest").status_code, 404)

    def test_un_tambo_sin_rotativa_lleva_a_la_pantalla_de_su_sala(self):
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "convencional"):
            r = self.jefe().get(f"/rotativa/{ROL}")
        self.assertEqual((r.status_code, r.headers["Location"]), (302, f"/sala/{ROL}?tambo={tambos.DEFAULT_TAMBO}"))

    def test_con_varias_rotativas_se_elige_el_tambo_y_con_una_sola_se_dice_cual_es(self):
        # En estas pruebas todos los tambos son rotativas.
        pagina = self.pagina()
        self.assertEqual(pagina.count('id="tambo"'), 1)
        for t in tambos.lista():
            self.assertRegex(pagina, rf'<option value="{re.escape(t["id"])}"[^>]*>')
        self.assertRegex(self.pagina(self.tablet(), "/rotativa/revision?tambo=lamartina_local"),
                         r'<option value="lamartina_local"[^>]* selected')
        con_una = lambda tambo: "rotativa" if tambo == tambos.DEFAULT_TAMBO else "convencional"
        with mock.patch.object(tambos, "tipo_sala", con_una):
            pagina = self.pagina()
        self.assertNotIn('id="tambo"', pagina)
        self.assertIn(tambos.nombre_de(tambos.DEFAULT_TAMBO), pagina)

    def test_el_tambo_que_se_pide_es_el_que_se_dibuja(self):
        self.assertRegex(self.pagina(self.jefe(), f"/rotativa/{ROL}?tambo=lamartina_local"), r'"tambo":\s*"lamartina_local"')
        self.assertRegex(self.pagina(self.jefe(), f"/rotativa/{ROL}?tambo=no-existe"),
                         rf'"tambo":\s*"{tambos.DEFAULT_TAMBO}"')


class TestLaWebUsaElMismoDibujo(Base):
    """El dibujo y las tarjetas salen de `static/js/rotativa_dibujo.js`, y la ficha de la vaca de `static/js/historial_vaca.js`,
    en la web y en la tablet. Si la página volviera a declarar algo de ahí, con `const` o `let` se rompe TODA la web y con
    `function` la web y la tablet empiezan a decir cosas distintas sin que nada lo avise."""

    COMPARTIDOS = ("rotativa_dibujo", "unidades_dibujo", "historial_vaca")

    def _guion_principal(self):
        pagina = pagina_web.unir(self.jefe().get("/").get_data(as_text=True))
        propios = re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", pagina, re.S)
        principal = next(m for m in propios if "function renderRotativa(" in m.group(1))
        for nombre in self.COMPARTIDOS:
            self.assertLess(pagina.index(f"js/{nombre}.js"), principal.start())
        return principal.group(1)

    def test_la_pagina_carga_lo_compartido_antes_y_no_vuelve_a_declarar_nada_de_el(self):
        principal = self._guion_principal()
        declaracion = r"^(?:async )?(?:function|const|let|var|class) "
        for archivo in self.COMPARTIDOS:
            nombres = re.findall(declaracion + r"(\w+)", _leer("static", "js", f"{archivo}.js"), re.M)
            with self.subTest(archivo=archivo):
                self.assertTrue(nombres)
                self.assertEqual([n for n in nombres if re.search(declaracion + rf"{n}\b", principal, re.M)], [])
        self.assertIn("abrirHistorialVaca", re.findall(declaracion + r"(\w+)", _leer("static", "js", "historial_vaca.js"), re.M))
        self.assertIn("dibujoRueda", re.findall(declaracion + r"(\w+)", _leer("static", "js", "rotativa_dibujo.js"), re.M))

    @unittest.skipUnless(NODE, "hace falta node para compilar el JavaScript de la pantalla")
    def test_la_pagina_con_lo_compartido_compila(self):
        junto = "\n".join(_leer("static", "js", f"{n}.js") for n in self.COMPARTIDOS) + "\n" + self._guion_principal()
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "pagina.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(junto)
            r = subprocess.run([NODE, "--check", ruta], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(NODE, "hace falta node para compilar el JavaScript de la pantalla")
    def test_la_tablet_con_lo_compartido_compila(self):
        junto = "\n".join(_leer("static", "js", f"{n}.js") for n in (*self.COMPARTIDOS, "rotativa_tablet"))
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "tablet.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(junto)
            r = subprocess.run([NODE, "--check", ruta], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_la_tablet_escribe_los_numeros_los_textos_y_las_fechas_igual_que_la_web(self):
        web, tablet = pagina_web.fuente(), _leer("static", "js", "rotativa_tablet.js")
        sin_comentarios = lambda texto: re.sub(r"^\s*//.*\n", "", texto, flags=re.M)
        for cabecera in ("function fmt(", "function escHtml(", "function isoLocal(", "function menosDias("):
            with self.subTest(funcion=cabecera):
                self.assertEqual(*[sin_comentarios(_funcion(c, cabecera)) for c in (tablet, web)])
        for linea in ("function hoyISO() { return isoLocal(new Date()); }",
                      "const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();"):
            with self.subTest(linea=linea):
                self.assertIn(linea, web)
                self.assertIn(linea, tablet)


class TestPanelDeUsuarios(Base):
    def test_ofrece_el_nivel_de_tablet_con_su_enlace(self):
        d = self.jefe().get("/api/usuarios").get_json()
        self.assertEqual([n["id"] for n in d["niveles"]], ["checklist", ROL, "operario", "admin", "superadmin"])
        self.assertEqual(d["enlaces_tablets"], [
            {"rol": ROL, "nombre": "Tablet: revisión", "url": f"https://tambo.ejemplo.invalid/rotativa/{ROL}"}])
        pagina = pagina_web.unir(self.jefe().get("/").get_data(as_text=True))
        self.assertIn('id="cfg-usu-tablets"', pagina)

    def test_se_crea_un_usuario_de_tablet_desde_la_web(self):
        r = self.jefe().post("/api/usuarios", json={"usuario": "tablet 1", "password": "vaquita123", "rol": ROL})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(self.entrar("tablet 1", "vaquita123")[1].headers["Location"], f"/rotativa/{ROL}")


class TestLaVistaTabletEnLaWeb(Base):
    """Al lado del selector de tambo, un botón abre la sala del tambo (rotativa o convencional) en la pantalla para tablet."""

    def test_el_boton_esta_justo_despues_del_selector_de_tambo_para_todos_los_que_entran_a_la_web(self):
        for cliente in (self.jefe(), self.tambero()):
            pagina = pagina_web.unir(cliente.get("/").get_data(as_text=True))
            self.assertRegex(pagina, r'<select id="sel-tambo"[^>]*></select>\s*</label>\s*'
                                     r'<a [^>]*id="btn-vista-tablet"[^>]*href="/rotativa/revision"[^>]*>[^<]*Vista tablet')

    def _funcion_del_boton(self):
        return _funcion(pagina_web.fuente(), "function actualizarBotonTablet(")

    @unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la página")
    def test_apunta_a_la_pantalla_de_la_sala_del_tambo_elegido(self):
        guion = self._funcion_del_boton() + r"""
const boton = { hidden: true, href: '' };
const document = { getElementById: id => id === 'btn-vista-tablet' ? boton : null };
const tambosInfo = { ponderosa: { id: 'ponderosa', sala: 'rotativa' }, lamartina: { id: 'lamartina', sala: 'convencional' },
  'san josé': { id: 'san josé', sala: 'rotativa' } };
const salida = {};
for (const t of ['ponderosa', 'lamartina', 'san josé', 'desconocido', '']) {
  tamboActual = t; actualizarBotonTablet(); salida[t] = [boton.hidden, boton.href];
}
console.log(JSON.stringify(salida));
"""
        guion = "let tamboActual = '';\n" + guion
        r = subprocess.run([NODE, "-"], input=guion, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        salida = json.loads(r.stdout)
        self.assertEqual(salida["ponderosa"], [False, "/rotativa/revision?tambo=ponderosa"])
        self.assertEqual(salida["san josé"], [False, "/rotativa/revision?tambo=san%20jos%C3%A9"])
        self.assertEqual(salida["lamartina"], [False, "/sala/revision?tambo=lamartina"])
        self.assertTrue(salida["desconocido"][0])          # sin saber de qué tipo es la sala no se ofrece
        self.assertTrue(salida[""][0])

    def test_se_actualiza_al_cargar_los_tambos_y_cada_vez_que_se_cambia_de_tambo(self):
        web = pagina_web.fuente()
        carga = _funcion(web, "async function cargarTambos(")
        self.assertEqual(carga.count("actualizarBotonTablet()"), 2)
        self.assertLess(carga.index("tamboActual = (ultimo"), carga.index("actualizarBotonTablet()"))
        cambio = carga[carga.index("sel.onchange = "):]
        self.assertLess(cambio.index("tamboActual = sel.value;"), cambio.index("actualizarBotonTablet()"))


if __name__ == "__main__":
    unittest.main()
