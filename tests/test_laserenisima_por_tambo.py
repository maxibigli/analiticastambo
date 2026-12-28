"""La Serenísima de cada tambo, cargada en ⚙ Configuración › Usina láctea (07/12/2026).

Pedido del tambo: que se maneje desde la configuración, no fijo en el código. De paso, cada tambo ve solo lo suyo: antes el
UFC del Tablero, las dos tarjetas del comprador y el balance mostraban lo de La Ponderosa con cualquier tambo elegido.

Sin red ni base: el portal va de mentira, la configuración en una carpeta temporal y las variables del servidor, inventadas.

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_laserenisima_por_tambo -v
"""
import pagina_web
import io
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import threading
import types
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
import configuracion_tambo
import laserenisima

NODE = shutil.which("node")
URL = "/api/configuracion"
DEL_SERVIDOR = {"LASER_USUARIO": "del-servidor", "LASER_PASSWORD": "clave-del-servidor"}
PO, LM, SJ = "ponderosa", "lamartina_local", "san_jose"


def plantilla() -> str:
    with io.StringIO(pagina_web.fuente()) as f:
        return f.read()


def entrega(numero: str) -> dict:
    """Una entrega que dice de qué tambo es: los litros y el UFC son su número."""
    return {"fecha": "2/11/2026", "fecha_entrega": "2/11/2026 10:00", "estado_sanitario": "A", "litros": float(numero),
            "grasa": 3.7, "proteinas": 3.2, "lactosa": 4.9, "ufc": float(numero), "temperatura": 3.0}


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.parchar(configuracion_tambo, "_RUTA", os.path.join(carpeta.name, "cfg.json"))
        sin_laser = {k: v for k, v in os.environ.items() if not k.startswith("LASER_")}
        entorno = mock.patch.dict(os.environ, {**sin_laser, **DEL_SERVIDOR}, clear=True)
        entorno.start()
        self.addCleanup(entorno.stop)
        self.parchar(laserenisima, "_iniciar_sesion", mock.MagicMock(side_effect=AssertionError("salió a la red")))
        self.parchar(app, "_warmup", lambda *a, **k: None)
        self.parchar(app, "_cache", {})
        self.parchar(app, "_fallos", {})
        self.parchar(app, "_refreshing", set())
        self.client = app.app.test_client()
        with self.client.session_transaction() as s:
            s["rol"], s["usuario"] = "admin", "x"

    def parchar(self, objeto, nombre, valor):
        parche = mock.patch.object(objeto, nombre, valor)
        parche.start()
        self.addCleanup(parche.stop)

    def guardar(self, tambo=LM, **datos):
        return self.client.post(f"{URL}?tambo={tambo}", json=datos)

    def leer(self, tambo=LM):
        return self.client.get(f"{URL}?tambo={tambo}").get_json()["config"]

    def guardado(self, campo, tambo=LM):
        return configuracion_tambo.config_de(tambo).get(campo)

    def conexion(self, tambo=LM):
        return laserenisima.conexion(tambo, configuracion_tambo.config_de(tambo))


class TestLaConexion(Base):
    def test_la_ponderosa_sigue_andando_sin_tocar_nada(self):
        esperada = {"tambo": "1565", "usuario": "del-servidor", "password": "clave-del-servidor"}
        for tambo in ("ponderosa", "ponderosa_local"):
            with self.subTest(tambo=tambo):
                self.assertEqual(self.conexion(tambo), (esperada, None))

    def test_guardar_otra_cosa_no_apaga_la_de_la_ponderosa(self):
        """La configuración de antes de este cambio ya tiene «Sin datos» escrito: nadie lo eligió."""
        configuracion_tambo.guardar(PO, {"personas": 4})
        self.assertEqual(self.conexion(PO)[0]["tambo"], "1565")

    def test_en_la_ponderosa_se_puede_apagar(self):
        self.guardar(PO, usina_lactea="sin_datos")
        self.assertIsNone(self.conexion(PO)[0])
        self.assertEqual(self.leer(PO)["usina_lactea"], "sin_datos")

    def test_otro_tambo_la_tiene_solo_si_la_elige(self):
        self.guardar(laser_tambo="2001")
        cx, motivo = self.conexion()
        self.assertIsNone(cx)
        self.assertIn("Usina láctea", motivo)

    def test_con_su_numero_y_su_cuenta(self):
        self.guardar(usina_lactea="la_serenisima", laser_tambo="2001", laser_usuario="martina",
                     laser_contrasena="secreta-lm")
        self.assertEqual(self.conexion(), ({"tambo": "2001", "usuario": "martina", "password": "secreta-lm"}, None))

    def test_sin_cuenta_propia_entra_con_la_del_servidor_pero_con_su_numero(self):
        self.guardar(usina_lactea="la_serenisima", laser_tambo="2001")
        cx, _ = self.conexion()
        self.assertEqual((cx["tambo"], cx["usuario"]), ("2001", "del-servidor"))

    def test_el_numero_nunca_se_adivina(self):
        self.guardar(usina_lactea="la_serenisima")
        cx, motivo = self.conexion()
        self.assertIsNone(cx)
        self.assertIn("número de tambo", motivo)

    def test_una_cuenta_a_medias_no_se_completa_con_la_del_servidor(self):
        self.guardar(usina_lactea="la_serenisima", laser_tambo="2001", laser_usuario="martina")
        cx, motivo = self.conexion()
        self.assertIsNone(cx)
        self.assertIn("falta la contraseña", motivo)

    def test_sin_ninguna_cuenta_dice_donde_cargarla(self):
        for variable in DEL_SERVIDOR:
            del os.environ[variable]
        cx, motivo = self.conexion(PO)
        self.assertIsNone(cx)
        self.assertIn("Usina láctea", motivo)
        self.assertIn("LASER_USUARIO", motivo)


class TestElPortal(unittest.TestCase):
    def test_pide_las_tablas_del_numero_que_se_le_pasa(self):
        pedidos = []

        def get(url, timeout=None):
            pedidos.append(url.split("?")[1])
            return types.SimpleNamespace(text="<table></table><table></table>")
        with mock.patch.object(laserenisima, "_iniciar_sesion", return_value=types.SimpleNamespace(get=get)):
            laserenisima.obtener_periodos("u", "p", "2001")
            laserenisima.obtener_entregas("u", "p", "2002")
        self.assertEqual(pedidos, ["idTambo=2001&periodo=anterior"] * 2 + ["idTambo=2001&periodo=actual"] * 2
                         + ["idTambo=2002&periodo=actual"] * 2)


class TestConfiguracion(Base):
    def test_se_guarda_por_tambo_y_la_contrasena_no_vuelve_al_navegador(self):
        r = self.guardar(usina_lactea="la_serenisima", laser_usuario=" martina ", laser_contrasena="secreta-lm",
                         laser_tambo=" 2001 ")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        for respuesta in (r, self.client.get(f"{URL}?tambo={LM}")):
            cfg = respuesta.get_json()["config"]
            self.assertNotIn("laser_contrasena", cfg)
            self.assertTrue(cfg.get("laser_contrasena_configurada"))
            self.assertEqual((cfg.get("laser_usuario"), cfg.get("laser_tambo"), cfg.get("laser_cuenta")),
                             ("martina", "2001", "tambo"))
            self.assertNotIn("secreta-lm", respuesta.get_data(as_text=True))
        self.assertIsNone(self.guardado("laser_usuario", SJ))

    def test_la_contrasena_en_blanco_se_conserva_y_borrar_el_usuario_la_borra(self):
        self.guardar(laser_usuario="martina", laser_contrasena="secreta-lm")
        self.guardar(laser_usuario="martina", laser_contrasena=None)
        self.assertEqual(self.guardado("laser_contrasena"), "secreta-lm")
        self.guardar(laser_usuario=None, laser_contrasena=None)
        self.assertEqual((self.guardado("laser_usuario"), self.guardado("laser_contrasena")), (None, None))

    def test_el_numero_de_tambo_son_solo_cifras(self):
        r = self.guardar(laser_tambo="La Martina")
        self.assertEqual(r.status_code, 400)
        self.assertIn("número", r.get_json()["error"])
        self.assertIsNone(self.guardado("laser_tambo"))

    def test_la_ponderosa_se_ve_conectada_sin_haber_cargado_nada(self):
        cfg = self.leer(PO)
        self.assertEqual((cfg["usina_lactea"], cfg.get("laser_tambo_conocido"), cfg.get("laser_cuenta")),
                         ("la_serenisima", "1565", "entorno"))
        cfg = self.leer(LM)
        self.assertEqual((cfg["usina_lactea"], cfg.get("laser_tambo_conocido")), ("sin_datos", None))

    def sembrar(self):
        for tambo in (LM, PO):
            app._cache[f"{tambo}:laser:2001"] = (0, {"de_antes": True})
            app._fallos[f"{tambo}:laser:2001"] = (2, 0)

    def test_al_cambiar_algo_de_la_serenisima_se_tira_lo_de_ese_tambo(self):
        self.guardar(usina_lactea="la_serenisima", laser_tambo="2001", laser_usuario="martina", laser_contrasena="una")
        for cambio in ({"laser_contrasena": "otra"}, {"laser_usuario": "martin"}, {"laser_tambo": "2002"},
                       {"usina_lactea": "sin_datos"}):
            with self.subTest(cambio=sorted(cambio)):
                self.sembrar()
                self.assertEqual(self.guardar(**cambio).status_code, 200)
                self.assertNotIn(f"{LM}:laser:2001", app._cache)
                self.assertNotIn(f"{LM}:laser:2001", app._fallos)      # que pruebe ya, no en diez minutos
                self.assertIn(f"{PO}:laser:2001", app._cache)

    def test_si_no_cambia_nada_de_eso_se_conserva(self):
        self.guardar(usina_lactea="la_serenisima", laser_tambo="2001")
        self.sembrar()
        self.guardar(usina_lactea="la_serenisima", laser_tambo="2001", personas=3)
        self.assertIn(f"{LM}:laser:2001", app._cache)


class TestCadaTamboVeLoSuyo(Base):
    def setUp(self):
        super().setUp()
        self.pedidos = []            # (número, usuario) con los que se consultó La Serenísima

        def traer(cx):
            self.pedidos.append((cx["tambo"], cx["usuario"]))
            return {"entregas": [entrega(cx["tambo"])], "actual": [entrega(cx["tambo"])], "anterior": []}
        self.parchar(app, "_laser_traer", traer)
        self.guardar(LM, usina_lactea="la_serenisima", laser_tambo="2001", laser_usuario="martina",
                     laser_contrasena="secreta-lm")

    def test_las_tarjetas_del_comprador_son_las_del_tambo_elegido(self):
        for tambo, numero in ((PO, "1565"), (LM, "2001"), (PO, "1565")):
            d = self.client.get(f"/api/laser/entregas?tambo={tambo}").get_json()
            self.assertEqual((d.get("tambo_serenisima"), d.get("resumen", {}).get("litros_total")),
                             (numero, int(numero)), d)
        self.assertEqual(self.pedidos, [("1565", "del-servidor"), ("2001", "martina")])   # y una sola vez cada uno

    def test_un_tambo_sin_la_serenisima_lo_dice_y_no_consulta(self):
        r = self.client.get(f"/api/laser/entregas?tambo={SJ}")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Usina láctea", r.get_json()["error"])
        self.assertEqual(self.pedidos, [])

    def test_la_composicion_de_la_leche(self):
        self.assertEqual([e["litros"] for e in app._entregas_para_solidos(LM)[0]], [2001.0])
        entregas, motivo = app._entregas_para_solidos(SJ)
        self.assertEqual(entregas, [])
        self.assertIn("Usina láctea", motivo)

    def test_el_ufc_del_tablero(self):
        self.parchar(app, "_base_responde", lambda tambo: "sin base (prueba)")
        self.parchar(app, "_iot_alarmas_tablero", lambda: {"valor": None})
        self.parchar(app, "_refrescar_comida_async", lambda tambo: None)
        self.parchar(app, "_refresh_kpis_async", lambda tambo: None)
        for tambo in (PO, LM, SJ):
            app._poner_al_dia(tambo, {"ufc"})
        self.assertEqual(self.pedidos, [("1565", "del-servidor"), ("2001", "martina")])
        self.assertEqual(app._valores_tablero(PO)["ufc"]["valor"], 1565.0)
        self.assertEqual(app._valores_tablero(LM)["ufc"]["valor"], 2001.0)
        de_san_jose = app._valores_tablero(SJ)["ufc"]
        self.assertEqual((de_san_jose["valor"], de_san_jose["calculando"]), (None, False))
        self.assertIn("Usina láctea", de_san_jose["falta"])

    def test_el_aviso_de_ufc_mira_la_usina_de_ese_tambo(self):
        consultas = []

        def entregas(usuario, password, numero, periodo="actual"):
            consultas.append((numero, usuario))
            return [{"ufc": app.ALERTA_UFC_LASER + 1}]
        self.parchar(app.laserenisima, "obtener_entregas", entregas)
        self.parchar(app.cicla, "credenciales", lambda: (None, None))
        self.parchar(app, "_lineas_alerta_balance", lambda *a, **k: [])
        self.parchar(app, "_scores_rutina_de_hoy", lambda tambo: [])
        self.parchar(app, "_consulta_al_dia", lambda *a, **k: None)
        self.assertEqual(len([x for x in app._lineas_alertas_puntuales(LM) if "Serenísima" in x]), 1)
        self.assertEqual([x for x in app._lineas_alertas_puntuales(SJ) if "Serenísima" in x], [])
        self.assertEqual(consultas, [("2001", "martina")])

    def test_el_camion_del_balance(self):
        self.parchar(app.despachos_delpro, "obtener_cargas", lambda *a, **k: ([], False))
        self.parchar(app.despachos_delpro, "uso_interno", lambda *a, **k: [])
        desde, hasta = datetime.date(2026, 11, 1), datetime.date(2026, 11, 7)
        por_dia, fuente, _ = app._camion_balance(LM, desde, hasta)
        self.assertEqual((fuente, list(por_dia.values())), ("la_serenisima", [2001.0]))
        self.guardar(SJ, usina_lactea="la_serenisima")             # elegida, pero sin su número
        self.assertEqual(app._camion_balance(SJ, desde, hasta), (None, None, {}))
        self.assertEqual([numero for numero, _usuario in self.pedidos], ["2001"])

    def test_la_comparacion_con_el_caudalimetro(self):
        carga = app.cicla._carga_desde_api({"Id": "1", "FechaIni": "2026-11-02T07:00:00", "LitrosTotal": 2100,
                                            "LitrosEstimados": 2100, "Tambo": 5003, "TempPromedio": 3.5})
        self.parchar(app.cicla, "credenciales", lambda: ("milky", "milky"))
        self.parchar(app.cicla, "obtener_cargas", lambda *a, **k: ([carga], False))
        url = "/api/entregas/comparar?desde=2026-11-01&hasta=2026-11-07&tambo="
        r = self.client.get(url + SJ)
        self.assertEqual(r.status_code, 400)
        self.assertIn("caudalímetro", r.get_json()["error"])        # Milky es de otra instalación
        self.guardar(LM, caudalimetro="cicla")
        d = self.client.get(url + LM).get_json()
        self.assertEqual([(x["lts_cicla"], x["lts_serenisima"]) for x in d.get("dias", [])], [(2100, 2001.0)], d)
        self.guardar(SJ, caudalimetro="cicla")
        r = self.client.get(url + SJ)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Usina láctea", r.get_json()["error"])


class TestPantalla(unittest.TestCase):
    def test_la_configuracion_ofrece_los_tres_datos_y_los_guarda(self):
        html = plantilla()
        for campo in ("usuario", "contrasena", "tambo"):
            with self.subTest(campo=campo):
                self.assertTrue(f'id="cfg-laser-{campo}"' in html, "falta el campo en ⚙ Configuración")
                self.assertTrue(f"laser_{campo}:" in html, "no viaja al guardar")
        for fijo in ("tambo 1565", "solo La Ponderosa"):
            self.assertFalse(fijo in html, f"sigue fijo en la pantalla: «{fijo}»")

    def test_al_volver_a_entregas_se_borra_lo_dibujado_antes_de_pedir(self):
        """Los gráficos quedan dibujados aunque se cambie de tambo, y la comparación espera su botón «Calcular»."""
        html = plantilla()
        inicio = html.index("else if (id === 'entregas') {")
        bloque = html[inicio:html.index("\n  }", inicio)]
        for llamada in ("limpiarLaser();", "limpiarComparar();"):
            with self.subTest(llamada=llamada):
                self.assertIn(llamada, bloque)
        self.assertTrue("paginasCargadas.delete('entregas');" in html, "tras guardar la configuración, se vuelve a pedir")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class TestJavaScript(unittest.TestCase):
    """Con las funciones reales de la plantilla."""

    PREPARAR = """
        const els = {}, dibujados = [], borrados = [], pedidos = [], colgados = [];
        const el = id => els[id] || (els[id] = { innerHTML: '', textContent: '', hidden: true, value: '', disabled: false,
          addEventListener() {}, setAttribute() {} });
        const document = { getElementById: el, querySelectorAll: () => [] };
        let tamboActual = 'lamartina_local';
        const escHtml = s => String(s), fmt = v => String(v), hoyISO = () => '2026-12-07', menosDias = () => '2026-12-01';
        const graficaUmbral = id => { dibujados.push(id); return { destroy: () => borrados.push(id) }; };
        const SERIES = [], pedirJSON = url => { pedidos.push(url); return new Promise((si, no) => colgados.push({ si, no })); };
        const de = numero => ({ periodo: 'actual', tambo_serenisima: numero, fuente_label: 'La Serenísima, tambo ' + numero, desde: '1/12/2026', hasta: '2/12/2026',
          aviso: null, resumen: { total_entregas: 1, litros_total: Number(numero) },
          entregas: [{ fecha_entrega: '1/12/2026 10:00', litros: 1, ufc: 1, temperatura: 3 }] });
    """

    def correr(self, codigo):
        html = plantilla()      # las ayudas de fechas y números, las reales
        ayudas = "".join(html[html.index(a):html.index(b, html.index(a)) + len(b)] for a, b in (
            ("function valorTarea(v) {", "\n}\n"), ("function etiquetaDia(iso) {", "\n"), ("function entISO(txt) {", "\n};\n")))
        codigo = codigo.replace("(async () => {", ayudas + "(async () => {", 1) if "(async () => {" in codigo else codigo
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def laser(self, pasos):
        html = plantilla()
        funciones = html[html.index("let chartLaserLitros = null"):html.index("// --- Agente de IA (chat")]
        return self.correr(self.PREPARAR + funciones + "(async () => {" + pasos + "})();")

    def test_pide_las_entregas_del_tambo_elegido(self):
        r = self.laser("""
            const p = cargarLaser(); colgados[0].si(de('2001')); await p;
            process.stdout.write(JSON.stringify([pedidos[0], el('laser-periodo-txt').textContent, dibujados.length]));
        """)
        self.assertEqual(r[0], "/api/laser/entregas?tambo=lamartina_local")
        self.assertIn("tambo 2001", r[1])
        self.assertEqual(r[2], 5)

    def test_si_no_hay_datos_no_queda_a_la_vista_lo_del_tambo_anterior(self):
        r = self.laser("""
            let p = cargarLaser(); colgados[0].si(de('1565')); await p;
            tamboActual = 'san_jose';
            p = cargarLaser(); colgados[1].no(new Error('La Serenísima no está conectada')); await p;
            process.stdout.write(JSON.stringify([borrados.length, el('laser-periodo-txt').textContent,
              el('laser-kpis').innerHTML, el('laser-cuerpo').hidden]));
        """)
        self.assertEqual(r[0], 5)
        self.assertNotIn("1565", r[1])
        self.assertIn("no está conectada", r[1])
        self.assertEqual(r[2:], ["", True])

    def test_una_respuesta_tardia_de_otro_tambo_se_ignora(self):
        r = self.laser("""
            const a = cargarLaser(); tamboActual = 'san_jose'; const b = cargarLaser();
            colgados[1].si(de('2002')); await b; colgados[0].si(de('2001')); await a;
            process.stdout.write(JSON.stringify(el('laser-periodo-txt').textContent));
        """)
        self.assertIn("tambo 2002", r)

    def test_la_comparacion_pide_el_tambo_elegido_y_borra_lo_anterior_si_falla(self):
        html = plantilla()
        funciones = html[html.index("let chartComparar = null"):
                         html.index("document.getElementById('comparar-recalcular').addEventListener")]
        r = self.correr(self.PREPARAR + funciones + """(async () => {
            let p = cargarComparar(); colgados[0].si({ dias: [{ fecha: '2026-12-01', diferencia_pct: 1 }], cargas_venta: 1, cargas_totales: 1 }); await p;
            tamboActual = 'san_jose';
            p = cargarComparar(); colgados[1].no(new Error('Sin caudalímetro')); await p;
            process.stdout.write(JSON.stringify([pedidos[1], borrados, el('comparar-info').textContent]));
        })();""")
        self.assertIn("tambo=san_jose", r[0])
        self.assertEqual(r[1], ["chart-comparar"])
        self.assertIn("Sin caudalímetro", r[2])

    def test_los_datos_de_la_serenisima_se_ven_solo_si_es_la_usina_elegida(self):
        html = plantilla()
        inicio = html.index("function mostrarLaser() {")
        funcion = html[inicio:html.index("\n}\n", inicio) + 3]
        r = self.correr(self.PREPARAR + funcion + """
            el('cfg-usina-lactea').value = 'la_serenisima'; mostrarLaser(); const conElla = el('cfg-laser').hidden;
            el('cfg-usina-lactea').value = 'sin_datos'; mostrarLaser();
            process.stdout.write(JSON.stringify([conElla, el('cfg-laser').hidden]));
        """)
        self.assertEqual(r, [False, True])


if __name__ == "__main__":
    unittest.main()
