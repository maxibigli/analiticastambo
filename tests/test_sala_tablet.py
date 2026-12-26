# -*- coding: utf-8 -*-
"""La tablet de la sala convencional (08/12/2026): «también la visualización de tablet para la sala convencional, haceme un
trabajo como el de rotativas».

El mismo nivel de usuario que la tablet de la rotativa («revisión»). Cada sala tiene su pantalla: la rueda en una rotativa y
la espina, con cómo va el ordeño y lo que hay que atender, en una convencional. Si se pide la que no es, lleva a la otra.

Sin red ni base de DelPro (ver `tests.test_rotativa_tablets.Base`). El JavaScript de la pantalla es el REAL y corre con Node
sobre un DOM, un servidor y unos temporizadores de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_sala_tablet -v
"""
import pagina_web
import html
import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, quote, urlparse

from tests.test_rotativa_tablets import NODE, ROL, Base, _funcion, _leer
from tests.test_rotativa_tablets_js import CHART, MUNDO, historico
from tests import test_sala_dibujo
from tests.test_sala_dibujo import grilla, panel, vaca

import app
import tambos

CONVENCIONALES = ("lamartina_local", "san_jose")
PARTES = test_sala_dibujo.LaPantallaEnVivo.PARTES      # los lugares que comparten la web y la tablet
PANTALLA = "/sala/revision?tambo=lamartina_local"
GUIONES = ("rotativa_dibujo", "unidades_dibujo", "sala_dibujo", "historial_vaca", "sala_tablet")


def destino(respuesta_http):
    """A dónde manda una redirección, como ruta y parámetros."""
    u = urlparse(respuesta_http.headers["Location"])
    assert (u.scheme, u.netloc) == ("", ""), respuesta_http.headers["Location"]
    return u.path, {k: v[0] for k, v in parse_qs(u.query).items()}


class SalaConvencional(Base):
    """Como en la instalación: La Martina y San José son convencionales; el tambo por defecto, rotativa."""

    def setUp(self):
        super().setUp()
        parche = mock.patch.object(tambos, "tipo_sala",
                                   lambda t: "convencional" if t in CONVENCIONALES else "rotativa")
        parche.start()
        self.addCleanup(parche.stop)

    def pagina(self, cliente=None, url=PANTALLA):
        r = (cliente or self.tablet()).get(url)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.get_data(as_text=True)


class ElIngresoDeLaTablet(SalaConvencional):
    def entra_a(self, siguiente):
        _, r = self.entrar("tablet", "clave-de-tablet", siguiente=siguiente)
        self.assertEqual(r.status_code, 302)
        return r.headers["Location"]

    def test_vuelve_a_la_pantalla_que_pidio_con_su_tambo(self):
        for pedido in (PANTALLA, "/rotativa/revision?tambo=ponderosa_local", "/sala/revision"):
            with self.subTest(siguiente=pedido):
                self.assertEqual(self.entra_a(pedido), pedido)

    def test_de_la_direccion_solo_se_conserva_el_tambo(self):
        self.assertEqual(self.entra_a("/sala/revision?tambo=san_jose&sim=1&_external=1"), "/sala/revision?tambo=san_jose")

    def test_otra_direccion_no_se_cuela(self):
        for pedido in ("/sala/otra", "/sala/revisionx", "/sala/revision/../../", "//otro.example/sala/revision",
                       "https://otro.example/sala/revision", "/\\otro.example/sala/revision"):
            with self.subTest(siguiente=pedido):
                self.assertEqual(self.entra_a(pedido), "/rotativa/revision")

    def test_sin_sesion_el_ingreso_recuerda_la_pantalla_y_el_tambo(self):
        c = app.app.test_client()
        r = c.get(PANTALLA)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(destino(r), ("/login", {"siguiente": PANTALLA}))
        ingreso = c.get(r.headers["Location"]).get_data(as_text=True)
        self.assertIn("<h1>Sala del tambo</h1>", ingreso)
        adentro = c.post(r.headers["Location"], data={"usuario": "tablet", "password": "clave-de-tablet"})
        self.assertEqual(adentro.headers["Location"], PANTALLA)
        self.assertRegex(c.get(PANTALLA).get_data(as_text=True), r'"tambo":\s*"lamartina_local"')

    def test_sin_sesion_el_resto_sigue_como_antes(self):
        for url, ruta in (("/checklist/?x=1", "/checklist/"), ("/sala/otra?tambo=a", "/sala/otra"),
                          ("/?tambo=lamartina_local", "/")):
            with self.subTest(url=url):
                r = app.app.test_client().get(url)
                if r.status_code == 302:                        # /sala/otra no existe: puede ser un 404
                    self.assertEqual(destino(r), ("/login", {"siguiente": ruta}))
                else:
                    self.assertEqual(r.status_code, 404)

    def test_al_salir_queda_en_el_ingreso_de_la_sala(self):
        c = self.tablet()
        salir = html.unescape(re.search(r'<a class="boton" href="([^"]+)"[^>]*>Salir</a>', self.pagina(c)).group(1))
        r = c.get(salir)
        self.assertEqual(destino(r), ("/login", {"siguiente": PANTALLA}))
        self.assertIn("Sala del tambo", c.get(r.headers["Location"]).get_data(as_text=True))
        self.assertEqual(c.get("/api/sala?tambo=lamartina_local").status_code, 401)

    def test_al_salir_no_se_va_a_una_direccion_ajena(self):
        for volver in ("//otro.example/", "/config", ""):
            with self.subTest(volver=volver):
                r = self.tablet().get("/logout", query_string={"volver": volver})
                self.assertEqual(destino(r), ("/login", {"siguiente": "/rotativa/revision"}))


class CadaSalaEnSuPantalla(SalaConvencional):
    def test_la_de_la_rueda_con_un_tambo_convencional_lleva_a_la_de_la_sala(self):
        for cliente in (self.jefe(), self.tablet()):
            r = cliente.get("/rotativa/revision?tambo=lamartina_local&sim=1")
            self.assertEqual(r.status_code, 302)
            self.assertEqual(r.headers["Location"], PANTALLA)

    def test_la_de_la_sala_con_una_rotativa_lleva_a_la_de_la_rueda(self):
        for url in ("/sala/revision?tambo=ponderosa", "/sala/revision", "/sala/revision?tambo=no-existe"):
            with self.subTest(url=url):
                r = self.tablet().get(url)
                self.assertEqual(r.status_code, 302)
                self.assertEqual(r.headers["Location"], "/rotativa/revision?tambo=ponderosa")


class LaPantalla(SalaConvencional):
    def test_tiene_cada_lugar_una_sola_vez(self):
        pagina = self.pagina()
        for ident in (*PARTES, "estado", "completa", "hv-fondo", "hv-titulo", "hv-ahora", "hv-cuerpo", "hv-cerrar"):
            with self.subTest(ident=ident):
                self.assertEqual(pagina.count(f'id="{ident}"'), 1)

    def test_carga_el_dibujo_de_la_sala_la_ficha_y_al_final_lo_suyo(self):
        pagina = self.pagina()
        lugares = [pagina.index(f"js/{n}.js") for n in GUIONES]
        self.assertEqual(lugares, sorted(lugares))
        for hoja in ("lactia-tokens", "historial_vaca", "sala"):
            self.assertIn(f"/static/css/{hoja}.css", pagina)
        self.assertRegex(pagina, r'<script[^>]*src="/static/js/chart\.umd\.min\.js\?v=\d+"')
        self.assertRegex(pagina, rf'"pantalla":\s*"{ROL}"')
        self.assertRegex(pagina, r'"tambo":\s*"lamartina_local"')

    def test_se_puede_instalar_como_app_con_su_tambo(self):
        enlace = re.search(r"<link[^>]*rel=\"manifest\"[^>]*>", self.pagina()).group(0)
        self.assertIn('href="/sala/revision/manifest.webmanifest?tambo=lamartina_local"', enlace)
        self.assertIn('crossorigin="use-credentials"', enlace)

    def test_el_manifest_arranca_en_la_sala_de_ese_tambo(self):
        c = self.tablet()
        m = c.get("/sala/revision/manifest.webmanifest?tambo=lamartina_local").get_json()
        self.assertEqual((m["name"], m["start_url"], m["scope"], m["display"]),
                         ("Sala del tambo", PANTALLA, "/sala/revision", "standalone"))
        for sin in ("", "?tambo=ponderosa", "?tambo=no-existe"):
            with self.subTest(parametros=sin):
                self.assertEqual(c.get("/sala/revision/manifest.webmanifest" + sin).get_json()["start_url"],
                                 "/sala/revision")
        self.assertEqual(self.jefe().get("/sala/otra/manifest.webmanifest").status_code, 404)

    def test_se_elige_entre_las_salas_convencionales(self):
        pagina = self.pagina()
        opciones = re.findall(r'<option value="([^"]+)"( selected)?', pagina)
        self.assertEqual(sorted(v for v, _ in opciones), sorted(CONVENCIONALES))
        self.assertEqual([v for v, elegida in opciones if elegida], ["lamartina_local"])

    def test_con_una_sola_convencional_dice_cual_es(self):
        with mock.patch.object(tambos, "tipo_sala", lambda t: "convencional" if t == "lamartina_local" else "rotativa"):
            pagina = self.pagina()
        self.assertNotIn('id="tambo"', pagina)
        self.assertIn(tambos.nombre_de("lamartina_local"), pagina)

    def test_la_tablet_sale_y_el_que_entro_con_su_usuario_de_la_web_vuelve_a_lactia(self):
        tablet, jefe = self.pagina(), self.pagina(self.jefe())
        self.assertIn(">Salir</a>", tablet)
        self.assertNotIn('href="/"', tablet)
        self.assertIn('href="/"', jefe)
        self.assertNotIn("/logout", jefe)


class ElPanelDeUsuarios(SalaConvencional):
    def test_ofrece_un_enlace_por_cada_sala(self):
        d = self.jefe().get("/api/usuarios").get_json()
        base = "https://tambo.ejemplo.invalid"
        esperados = [{"rol": ROL, "nombre": "Tablet: revisión", "url": f"{base}/rotativa/{ROL}"}] + [
            {"rol": ROL, "nombre": f"Tablet: revisión · {t['nombre']}", "url": f"{base}/sala/{ROL}?tambo={t['id']}"}
            for t in tambos.lista() if t["sala"] == "convencional"]
        self.assertEqual(len(esperados), 3)
        self.assertEqual(d["enlaces_tablets"], esperados)

    def test_sin_rotativas_no_ofrece_la_de_la_rueda(self):
        with mock.patch.object(tambos, "tipo_sala", lambda t: "convencional"):
            enlaces = self.jefe().get("/api/usuarios").get_json()["enlaces_tablets"]
        self.assertEqual(len(enlaces), len(tambos.TAMBOS))
        self.assertTrue(all("/sala/revision?tambo=" in e["url"] for e in enlaces), enlaces)

    def test_la_ayuda_dice_que_sirve_para_las_dos_salas(self):
        pagina = pagina_web.unir(self.jefe().get("/").get_data(as_text=True))
        ayuda = re.search(r"<b>Tablet: revisión</b>.*?</p>", pagina, re.S).group(0)
        self.assertNotIn("solo sala rotativa", ayuda)
        self.assertIn("convencional", ayuda)


def ok(cuerpo):
    return {"status": 200, "cuerpo": cuerpo}


def calentando(mensaje="Cargando la sala en vivo…"):
    return {"status": 202, "cuerpo": {"calentando": True, "mensaje": mensaje}}


ORDENANDO = [ok(grilla([vaca(1, 111), vaca(3, 0, sin_id=1)])), ok(panel())]


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Funcionando(unittest.TestCase):
    """`static/js/sala_tablet.js` con el dibujo de la sala y la ficha de la web."""

    def correr(self, respuestas, despues, antes="", con_chart=False, sin=()):
        codigo = [MUNDO]
        if con_chart:
            codigo.append(CHART)
        codigo += [f"ausentes.add({json.dumps(i)});" for i in sin]
        codigo.append(f"colaRespuestas.push(...{json.dumps(respuestas)});")
        codigo.append(f"window.CONFIG_TABLET = {json.dumps({'pantalla': ROL, 'tambo': 'lamartina_local', 'salir': True})};")
        codigo.append(antes)
        codigo += [_leer("static", "js", f"{n}.js") for n in GUIONES]
        codigo.append("(async () => {\nawait asentar(); await asentar();\n" + despues + "\n})();")
        r = subprocess.run([NODE, "-"], input="\n".join(codigo), capture_output=True, text=True, encoding="utf-8",
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    TODO = ("console.log(JSON.stringify({ pedidos, idas, esperas: pendientes(), estado: texto('estado'),"
            " clase: (els.estado || {}).className,"
            f" partes: Object.fromEntries({json.dumps(list(PARTES))}.map(id => [id, html(id)])) }}));")

    def test_pide_la_sala_en_vivo_y_el_panel_de_ese_tambo(self):
        r = self.correr(ORDENANDO, self.TODO)
        self.assertEqual(r["pedidos"], ["/api/sala?tambo=lamartina_local&modo=vivo", "/api/sala/panel?tambo=lamartina_local"])

    def test_ordenando_dibuja_todo_y_vuelve_a_preguntar_enseguida(self):
        r = self.correr(ORDENANDO, self.TODO)
        self.assertIn(">111<", r["partes"]["sala-grafica"])
        self.assertIn("947", r["partes"]["sala-cifras"])
        self.assertIn("Rodeo 3", r["partes"]["sala-rodeos"])
        self.assertIn("cambiar de mangada", r["partes"]["sala-rutina"])
        self.assertIn("sc-tab activa", r["partes"]["sala-pestanias"])
        self.assertEqual(r["estado"], "Ordeñando ahora · último dato: recién")
        self.assertIn("vivo", r["clase"])
        self.assertEqual(r["esperas"], [8000])

    def test_sin_ordeno_en_curso_lo_dice_y_pregunta_cada_minuto(self):
        vacia = grilla([], momento=None, hace="", en_vivo=False, ordenando=False)
        r = self.correr([ok(vacia), ok(panel(ordenando=False, hace="hace 3 h 10 min"))], self.TODO)
        self.assertEqual(r["estado"], "No hay ordeño en curso · último dato: hace 3 h 10 min")
        self.assertEqual(r["esperas"], [60000])

    def test_mientras_la_base_prepara_los_datos_pregunta_enseguida(self):
        r = self.correr([calentando(), calentando("Leyendo los ordeños del turno…")], self.TODO)
        self.assertEqual(r["estado"], "Cargando la sala en vivo…")
        self.assertEqual(r["esperas"], [3000])
        self.assertIn("Leyendo la sala", r["partes"]["sala-grafica"])
        r = self.correr([ORDENANDO[0], calentando("Leyendo los ordeños del turno…")], self.TODO)
        self.assertIn(">111<", r["partes"]["sala-grafica"])
        self.assertIn("Ordeñando ahora", r["estado"])
        self.assertEqual(r["esperas"], [3000])

    def test_si_falla_queda_lo_ultimo_y_dice_de_cuando_es(self):
        falla = [{"status": 502, "cuerpo": {"error": "No se pudo leer la base de datos: ocupada"}},
                 {"status": 502, "cuerpo": {"error": "No se pudo leer la base de datos: ocupada"}}]
        r = self.correr(ORDENANDO + falla, "await disparar(); await asentar();\n" + self.TODO)
        self.assertIn(">111<", r["partes"]["sala-grafica"])
        self.assertIn("947", r["partes"]["sala-cifras"])
        self.assertRegex(r["estado"], r"^El servidor no pudo contestar \(código 502\) · datos de las \d\d:\d\d$")
        self.assertIn("mal", r["clase"])
        self.assertIn("No se pudo leer la base de datos: ocupada", r["partes"]["sala-avisos"])
        self.assertEqual(r["esperas"], [10000])

    def test_una_lectura_vieja_del_servidor_no_pasa_por_de_ahora(self):
        vieja = {"vencido": True, "leido": "2026-12-04T06:00:00", "ordenando": False, "hace": "hace 4 días"}
        r = self.correr([ok({**ORDENANDO[0]["cuerpo"], **vieja}), ok(panel(**vieja))], self.TODO)
        self.assertRegex(r["estado"], r"^Actualizando… lo que se ve es del vie 04/12 a las 06:00$")
        self.assertEqual(r["esperas"], [8000])                  # no se queda un minuto con lo viejo
        self.assertIn(">111<", r["partes"]["sala-grafica"])

    def test_si_falla_despues_de_una_lectura_a_medias_dice_de_cuando_es(self):
        falla = [{"status": 502, "cuerpo": {"error": "ocupada"}}, {"status": 502, "cuerpo": {"error": "ocupada"}}]
        r = self.correr([ORDENANDO[0], calentando()] + falla, "await disparar(); await asentar();\n" + self.TODO)
        self.assertRegex(r["estado"], r"datos de las \d\d:\d\d$")

    def test_sin_conexion_desde_el_principio(self):
        r = self.correr([{"corte": True}, {"corte": True}], self.TODO)
        self.assertEqual(r["estado"], "Sin conexión · todavía no hay datos")
        self.assertIn("Sin conexión", r["partes"]["sala-grafica"])
        self.assertNotIn("Leyendo", r["partes"]["sala-grafica"])
        self.assertEqual(r["esperas"], [10000])

    def test_una_respuesta_que_no_es_de_lactia_no_borra_lo_que_habia(self):
        basura = [{"status": 200, "sinJson": True}, {"status": 200, "sinJson": True}]
        r = self.correr(ORDENANDO + basura, "await disparar(); await asentar();\n" + self.TODO)
        self.assertIn(">111<", r["partes"]["sala-grafica"])
        self.assertRegex(r["estado"], r"código 200")

    def test_si_se_corto_la_sesion_vuelve_al_ingreso_de_su_sala(self):
        r = self.correr([{"status": 401, "cuerpo": {}}, {"status": 401, "cuerpo": {}}], self.TODO)
        self.assertEqual(r["idas"], ["/login?siguiente=" + quote(PANTALLA, safe="")])
        self.assertEqual(r["esperas"], [])

    def test_si_le_cambiaron_el_nivel_recarga(self):
        r = self.correr([{"status": 403, "cuerpo": {}}, {"status": 403, "cuerpo": {}}], self.TODO)
        self.assertEqual(r["idas"], ["recargar"])
        self.assertEqual(r["esperas"], [])

    def test_con_la_pantalla_apagada_no_pregunta_y_al_prenderla_si(self):
        r = self.correr(ORDENANDO, "const antes = pedidos.length;\ndocument.visibilityState = 'visible';\n"
                                   "document.oyentes.visibilitychange(); await asentar(); await asentar();\n"
                                   "console.log(JSON.stringify({ antes, despues: pedidos.length }));",
                        antes="document.visibilityState = 'hidden';")
        self.assertEqual(r, {"antes": 0, "despues": 2})

    def test_las_pestanias_cambian_la_lista(self):
        r = self.correr(ORDENANDO,
                        "els['sala-pestanias'].oyentes.click({ target: { closest: s => s === '[data-tab]'"
                        " ? { dataset: { tab: 'sinid' } } : null } });\n" + self.TODO)
        self.assertIn("22:31", r["partes"]["sala-lista"])
        self.assertIn('class="sc-tab activa" data-tab="sinid"', r["partes"]["sala-pestanias"])

    def test_tocar_un_puesto_abre_la_ficha_con_lo_de_este_ordeno(self):
        r = self.correr(ORDENANDO + [historico()],
                        "await tocar(toque(1, 'sala-grafica'));\n"
                        "console.log(JSON.stringify({ pedidos, titulo: texto('hv-titulo'), ahora: html('hv-ahora'),"
                        " oculta: els['hv-fondo'].hidden }));", con_chart=True)
        self.assertEqual(r["titulo"], "Vaca RP 111 · puesto 1")
        self.assertIn("Rodeo 3", r["ahora"])
        self.assertFalse(r["oculta"])
        self.assertEqual(r["pedidos"][-1], "/api/animal/historico?rp=111&tambo=lamartina_local")

    def test_tocar_una_vaca_de_la_lista_que_ya_se_fue_abre_su_historial(self):
        r = self.correr(ORDENANDO + [historico()],
                        "await tocar({ id: '', closest: s => s.includes('#sala-lista [data-rp]')"
                        " ? { dataset: { rp: '999' } } : null });\n"
                        "console.log(JSON.stringify({ pedidos, titulo: texto('hv-titulo') }));")
        self.assertEqual(r["titulo"], "Vaca RP 999")
        self.assertEqual(r["pedidos"][-1], "/api/animal/historico?rp=999&tambo=lamartina_local")

    def test_la_pantalla_completa(self):
        r = self.correr(ORDENANDO, "console.log(JSON.stringify(els.completa.hidden));")
        self.assertTrue(r)                                      # el navegador no la ofrece: no se muestra el botón
        r = self.correr(ORDENANDO, "els.completa.oyentes.click(); console.log(JSON.stringify([els.completa.hidden, veces]));",
                        antes="let veces = 0; raiz.requestFullscreen = () => { veces++; return Promise.resolve(); };")
        self.assertEqual(r, [False, 1])

    def test_elegir_otro_tambo_abre_su_sala(self):
        r = self.correr(ORDENANDO, "els.tambo.value = 'san_jose'; els.tambo.oyentes.change();\n"
                                   "console.log(JSON.stringify(idas));")
        self.assertEqual(r, ["/sala/revision?tambo=san_jose"])
        self.assertEqual(self.correr(ORDENANDO, "console.log(JSON.stringify(pedidos.length));", sin=("tambo",)), 2)


class ElGuion(unittest.TestCase):
    def test_escribe_los_numeros_los_textos_y_las_fechas_igual_que_la_web(self):
        web, tablet = pagina_web.fuente(), _leer("static", "js", "sala_tablet.js")
        sin_comentarios = lambda texto: re.sub(r"^\s*//.*\n", "", texto, flags=re.M)
        for cabecera in ("function fmt(", "function escHtml(", "function isoLocal(", "function menosDias("):
            with self.subTest(funcion=cabecera):
                self.assertEqual(*[sin_comentarios(_funcion(c, cabecera)) for c in (tablet, web)])
        for linea in ("function hoyISO() { return isoLocal(new Date()); }",
                      "const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();"):
            with self.subTest(linea=linea):
                self.assertIn(linea, web)
                self.assertIn(linea, tablet)

    @unittest.skipUnless(NODE, "hace falta node para compilar el JavaScript de la pantalla")
    def test_con_lo_compartido_compila(self):
        junto = "\n".join(_leer("static", "js", f"{n}.js") for n in GUIONES)
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "tablet.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(junto)
            r = subprocess.run([NODE, "--check", ruta], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
