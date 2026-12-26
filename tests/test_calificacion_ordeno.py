"""La calificación del ordeño (peso de cada componente, objetivo de colocación y tolerancias) es de cada tambo (07/12/2026).

El problema: los pesos y el objetivo se elegían en «Configurar análisis» de Rutina y quedaban en el navegador (`localStorage`),
iguales para todos los tambos. El Tablero y el aviso de las horas fijas no los veían: puntuaban con los de fábrica.

Sin red ni base de DelPro: la configuración va a un archivo temporal (el real tiene contraseñas), la caché se siembra a mano y
`app` se importa sin arrancar sus hilos.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_calificacion_ordeno -v
"""
import pagina_web
import io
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

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import calificacion
import configuracion_tambo
import rutina
import salas

ROTATIVA = "ponderosa_local"
CONVENCIONAL = "san_jose"
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)


class ConArchivoPropio(unittest.TestCase):
    """Cada prueba guarda en su propio `configuracion_tambos.json` temporal: nunca se toca ni se lee el de la instalación."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = os.path.join(carpeta.name, "configuracion_tambos.json")
        self.parchar(configuracion_tambo, "_RUTA", self.ruta)

    def parchar(self, objeto, nombre, valor):
        parche = mock.patch.object(objeto, nombre, valor)
        parche.start()
        self.addCleanup(parche.stop)

    def archivo(self) -> dict:
        with open(self.ruta, encoding="utf-8") as f:
            return json.load(f)


class Guardado(ConArchivoPropio):
    def test_cada_tambo_guarda_los_suyos(self):
        configuracion_tambo.guardar(CONVENCIONAL, {"pesos_rutina": {"identificacion": 50}})
        self.assertEqual(calificacion.pesos_guardados(CONVENCIONAL)["identificacion"], 50)
        self.assertIsNone(calificacion.pesos_guardados(ROTATIVA))

    def test_se_guarda_el_juego_completo_de_la_sala(self):
        configuracion_tambo.guardar(CONVENCIONAL, {"pesos_rutina": {"identificacion": 50}})
        guardado = self.archivo()[CONVENCIONAL]["pesos_rutina"]
        self.assertEqual(guardado, {**salas.de(CONVENCIONAL).PESOS, "identificacion": 50})
        self.assertNotIn("paradas_rotativa", guardado)

    def test_los_de_fabrica_no_se_guardan_como_propios(self):
        configuracion_tambo.guardar(CONVENCIONAL, {"pesos_rutina": {"identificacion": 50}})
        configuracion_tambo.guardar(CONVENCIONAL, {"pesos_rutina": dict(salas.de(CONVENCIONAL).PESOS)})
        self.assertIsNone(self.archivo()[CONVENCIONAL]["pesos_rutina"])

    def test_null_vuelve_a_los_de_fabrica(self):
        configuracion_tambo.guardar(ROTATIVA, {"pesos_rutina": {"lerdas": 40}})
        configuracion_tambo.guardar(ROTATIVA, {"pesos_rutina": None})
        self.assertIsNone(calificacion.pesos_guardados(ROTATIVA))

    def test_guardar_otra_cosa_no_toca_los_pesos(self):
        configuracion_tambo.guardar(ROTATIVA, {"pesos_rutina": {"lerdas": 40}})
        configuracion_tambo.guardar(ROTATIVA, {"personas": 3})
        self.assertEqual(calificacion.pesos_guardados(ROTATIVA)["lerdas"], 40)

    def test_rechaza_lo_que_no_es_de_la_sala_o_no_tiene_sentido(self):
        malos = [
            (CONVENCIONAL, {"paradas_rotativa": 10}, "paradas_rotativa"),   # es de la rotativa
            (ROTATIVA, {"flujo": 10}, "flujo"),                             # la rotativa no lo puede medir
            (ROTATIVA, {"inventado": 10}, "inventado"),
            (ROTATIVA, {"lerdas": -1}, "0 a 100"),
            (ROTATIVA, {"lerdas": 101}, "0 a 100"),
            (ROTATIVA, {"lerdas": 2.5}, "entero"),
            (ROTATIVA, {"lerdas": "mucho"}, "0 a 100"),
            (ROTATIVA, {"lerdas": True}, "0 a 100"),
            (ROTATIVA, {"lerdas": None}, "0 a 100"),
            (ROTATIVA, [30, 30], "pesos"),
        ]
        for tambo, pesos, dice in malos:
            with self.subTest(tambo=tambo, pesos=pesos):
                with self.assertRaises(ValueError) as caso:
                    configuracion_tambo.guardar(tambo, {"pesos_rutina": pesos})
                self.assertIn(dice, str(caso.exception))
        self.assertFalse(os.path.exists(self.ruta), "un guardado rechazado no puede escribir nada")

    def test_con_menos_de_la_mitad_del_peso_no_habria_nota(self):
        todo_en_cero = {c: 0 for c, _ in salas.de(CONVENCIONAL).COMPONENTES_CALIFICACION}
        with self.assertRaises(ValueError) as caso:
            configuracion_tambo.guardar(CONVENCIONAL, {"pesos_rutina": {**todo_en_cero, "identificacion": 49}})
        self.assertIn(str(rutina.PESO_MINIMO_SCORE), str(caso.exception))
        configuracion_tambo.guardar(CONVENCIONAL, {"pesos_rutina": {**todo_en_cero, "identificacion": 50}})

    def test_un_archivo_con_pesos_de_otra_sala_o_rotos_no_se_usa(self):
        for guardado in ({"paradas_rotativa": 80}, "30", [1], {"lerdas": 40, "otra": 1}):
            with self.subTest(guardado=guardado):
                with open(self.ruta, "w", encoding="utf-8") as f:
                    json.dump({CONVENCIONAL: {"pesos_rutina": guardado}}, f)
                self.assertIsNone(calificacion.pesos_guardados(CONVENCIONAL))


class Catalogo(ConArchivoPropio):
    """La lista de componentes que se configura tiene que ser la que de verdad puntúa cada sala: una lista escrita aparte ya
    mandó los pesos de una sala a la otra."""

    DIA = "2026-11-20"
    COLUMNAS = ["puesto", "rp", "grupo", "hora_id", "hora_coloc", "hora_fin"]

    def filas(self, prep_s=90):
        inicio = datetime.datetime(2026, 11, 20, 8, 0)
        filas = []
        for i in range(40):
            entra = inicio + datetime.timedelta(seconds=12 * i)
            coloca = entra + datetime.timedelta(seconds=prep_s)
            filas.append([1 + i % 20, 100 + i, 1, entra.isoformat(), coloca.isoformat(),
                          (coloca + datetime.timedelta(seconds=300)).isoformat()])
        return filas

    def test_coincide_con_el_detalle_del_analisis(self):
        for tambo in (ROTATIVA, CONVENCIONAL):
            with self.subTest(tambo=tambo):
                sala = salas.de(tambo)
                dia = sala.analizar_dia(tambo, self.COLUMNAS, self.filas(), self.DIA, umbral_prep_s=90)
                detalle = {d["clave"]: d for d in dia["sesiones"][0]["detalle"]}
                catalogo = dict(sala.COMPONENTES_CALIFICACION)
                self.assertLessEqual(set(catalogo), set(sala.PESOS))
                self.assertEqual([c for c, _ in sala.COMPONENTES_CALIFICACION], [c for c in detalle if c in catalogo])
                for clave, label in catalogo.items():
                    self.assertEqual(re.sub(r" ~\d+s$", "", detalle[clave]["label"]), label, clave)
                    self.assertEqual(detalle[clave]["peso"], sala.PESOS[clave], clave)
                for clave in set(detalle) - set(catalogo):
                    self.assertEqual(detalle[clave]["peso"], 0, f"{clave} puntúa y no se puede configurar")

    def test_los_pesos_de_fabrica_no_cambiaron(self):
        """Los confirmó el tambo (24/08/2026): pasar la configuración a cada tambo no los mueve."""
        self.assertEqual(salas.de(ROTATIVA).PESOS, rutina.PESOS)
        self.assertEqual(sum(rutina.PESOS.values()), 100)
        self.assertEqual(sum(salas.de(CONVENCIONAL).PESOS.values()), 100)

    def test_la_sesion_dice_contra_que_objetivo_se_midio(self):
        sala = salas.de(ROTATIVA)
        con = sala.analizar_dia(ROTATIVA, self.COLUMNAS, self.filas(), self.DIA, umbral_prep_s=240)
        self.assertEqual(con["sesiones"][0]["objetivo_prep_s"], 240)
        sin = sala.analizar_dia(ROTATIVA, self.COLUMNAS, self.filas(), self.DIA)
        self.assertEqual(sin["sesiones"][0]["objetivo_prep_s"], rutina.UMBRAL_PREP_S)
        # En la convencional sin objetivo la colocación no se puntúa: no hay objetivo que nombrar.
        conv = salas.de(CONVENCIONAL).analizar_dia(CONVENCIONAL, self.COLUMNAS, self.filas(), self.DIA)
        self.assertIsNone(conv["sesiones"][0]["objetivo_prep_s"])

    def test_sin_objetivo_no_hay_hallazgos_de_colocacion(self):
        """«Colocada 310s tarde (objetivo 90s)» en una sala sin objetivo sería juzgarla con un número que nadie cargó."""
        def hallazgos(**opciones):
            dia = salas.de(CONVENCIONAL).analizar_dia(CONVENCIONAL, self.COLUMNAS, self.filas(prep_s=400), self.DIA, **opciones)
            return {h["tipo"] for h in dia["sesiones"][0]["hallazgos"]}
        self.assertNotIn("prep", hallazgos())
        self.assertIn("prep", hallazgos(umbral_prep_s=90))


class ConLaApp(ConArchivoPropio):
    def setUp(self):
        super().setUp()
        self.parchar(app, "_warmup", lambda *a, **k: None)
        for refresco in ("_refresh_async", "_refresh_kpis_async", "_refresh_rutina_async", "_refresh_identificacion_async",
                         "_refresh_sala_inc_async", "_refrescar_comida_async"):
            self.parchar(app, refresco, lambda *a, **k: None)
        self.parchar(rutas.rutina, "_refresh_sin_id_async", lambda *a, **k: None)
        self.parchar(app.db, "run_query", mock.MagicMock(side_effect=AssertionError("no se esperaba consultar la base")))
        self.parchar(app, "_refreshing", set())
        self.parchar(app, "_fallos", {})
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        self.cliente = self.entrar("admin")

    def entrar(self, rol):
        cliente = app.app.test_client()
        with cliente.session_transaction() as sesion:
            sesion["usuario"] = "prueba"
            sesion["rol"] = rol
        return cliente

    def guardar_en_cache(self, tambo, consulta_id, valor):
        app._cache[app._clave(tambo, consulta_id)] = (time.time(), valor)


class Ruta(ConLaApp):
    def ver(self, tambo):
        r = self.cliente.get(f"/api/rutina/calificacion?tambo={tambo}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.get_json()

    def mandar(self, tambo, cuerpo):
        return self.cliente.post(f"/api/rutina/calificacion?tambo={tambo}", json=cuerpo)

    def test_da_los_componentes_de_la_sala_con_su_peso_y_el_de_fabrica(self):
        d = self.ver(CONVENCIONAL)
        self.assertEqual(d["sala"], "convencional")
        self.assertEqual([c["clave"] for c in d["componentes"]],
                         [c for c, _ in salas.de(CONVENCIONAL).COMPONENTES_CALIFICACION])
        por_clave = {c["clave"]: c for c in d["componentes"]}
        self.assertEqual(por_clave["prep_90s"], {"clave": "prep_90s", "label": "Entrada a la sala → leche",
                                                 "peso": 30, "defecto": 30})
        self.assertFalse(d["propios"])
        self.assertIsNone(d["umbral_prep_s"])
        self.assertIsNone(d["umbral_prep_defecto"])       # sin objetivo, la convencional no puntúa la colocación
        self.assertEqual(d["peso_minimo"], rutina.PESO_MINIMO_SCORE)
        self.assertEqual([(t["clave"], t["valor"], t["defecto"]) for t in d["tolerancias"]],
                         [("tol_cambio_rodeo_s", None, 180), ("tol_mangada_s", None, 120), ("tol_arranque_s", None, 180)])

    def test_la_rotativa_no_tiene_tolerancias_y_su_objetivo_de_fabrica_es_90(self):
        d = self.ver(ROTATIVA)
        self.assertEqual(d["sala"], "rotativa")
        self.assertEqual(d["tolerancias"], [])
        self.assertEqual(d["umbral_prep_defecto"], 90)

    def test_guarda_y_devuelve_lo_guardado(self):
        r = self.mandar(CONVENCIONAL, {"pesos": {"identificacion": 45, "lerdas": 0}, "umbral_prep_s": 300,
                                       "tol_mangada_s": 150, "tol_arranque_s": None})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        d = r.get_json()
        self.assertTrue(d["propios"])
        self.assertEqual({c["clave"]: c["peso"] for c in d["componentes"]}["identificacion"], 45)
        self.assertEqual(d["umbral_prep_s"], 300)
        self.assertEqual({t["clave"]: t["valor"] for t in d["tolerancias"]}["tol_mangada_s"], 150)
        self.assertEqual(self.ver(CONVENCIONAL), d)
        self.assertFalse(self.ver(ROTATIVA)["propios"])

    def test_solo_cambia_lo_que_viene(self):
        self.mandar(ROTATIVA, {"pesos": {"lerdas": 40}, "umbral_prep_s": 120})
        self.mandar(ROTATIVA, {"umbral_prep_s": None})
        d = self.ver(ROTATIVA)
        self.assertEqual({c["clave"]: c["peso"] for c in d["componentes"]}["lerdas"], 40)
        self.assertIsNone(d["umbral_prep_s"])
        self.mandar(ROTATIVA, {"pesos": None})
        self.assertFalse(self.ver(ROTATIVA)["propios"])

    def test_lo_que_no_vale_no_se_guarda(self):
        malos = [
            {"pesos": {"paradas_rotativa": 10}},
            {"umbral_prep_s": 5}, {"umbral_prep_s": 601}, {"umbral_prep_s": "x"}, {"umbral_prep_s": 12.5},
            {"tol_mangada_s": 9}, {"tol_cambio_rodeo_s": 3601},
            {"umbral_prep_s": 300, "tol_mangada_s": 9},       # una mala frena todo
            {"contrasena": "x"}, {"sala": "rotativa"}, {},
        ]
        for cuerpo in malos:
            with self.subTest(cuerpo=cuerpo):
                r = self.mandar(CONVENCIONAL, cuerpo)
                self.assertEqual(r.status_code, 400, r.get_data(as_text=True)[:300])
                self.assertTrue(r.get_json()["error"])
        self.assertFalse(os.path.exists(self.ruta))

    def test_la_rotativa_no_acepta_tolerancias_de_la_espina(self):
        self.assertEqual(self.mandar(ROTATIVA, {"tol_mangada_s": 150}).status_code, 400)

    def test_solo_administradores_y_solo_json(self):
        operario = self.entrar("operario")
        self.assertEqual(operario.get(f"/api/rutina/calificacion?tambo={ROTATIVA}").status_code, 403)
        self.assertEqual(operario.post(f"/api/rutina/calificacion?tambo={ROTATIVA}", json={"pesos": None}).status_code, 403)
        self.assertEqual(self.cliente.post(f"/api/rutina/calificacion?tambo={ROTATIVA}",
                                           data={"umbral_prep_s": "120"}).status_code, 400)
        self.assertFalse(os.path.exists(self.ruta))


class ConLoQuePuntua(ConLaApp):
    """La pantalla de Rutina, Evolución, el Tablero y el aviso de las horas fijas puntúan con lo mismo."""

    DIA = "2026-11-20"

    def setUp(self):
        super().setUp()
        self.usado = []
        self.parchar(app, "_grupos_ordene", lambda tambo: [1])
        self.parchar(app, "_nombres_grupos", lambda tambo: {})
        self.parchar(app, "_max_sesiones", lambda tambo: 3)
        self.parchar(app, "_iot_alarmas_tablero", lambda: {})
        for sala in (salas.de(ROTATIVA), salas.de(CONVENCIONAL)):
            self.parchar(sala, "analizar_dia", self.analizar)
            self.parchar(sala, "resumen_dia", self.resumir)
        self.guardar_en_cache(ROTATIVA, "__kpis__", {"fecha_dato": self.DIA})
        self.guardar_en_cache(ROTATIVA, f"rutina:{self.DIA}", {"columns": ["x"], "rows": []})
        self.guardar_en_cache(ROTATIVA, f"identificacion:{self.DIA}:{self.DIA}", {self.DIA: 98.0})
        configuracion_tambo.guardar(ROTATIVA, {"pesos_rutina": {"lerdas": 40}, "umbral_prep_s": 120})

    def analizar(self, tambo, columns, rows, fecha, grupos=None, pesos=None, **opciones):
        self.usado.append(((pesos or {}).get("lerdas"), opciones.get("umbral_prep_s")))
        return {"fecha": fecha, "sesiones": []}

    def resumir(self, tambo, columns, rows, fecha, grupos=None, pesos=None, **opciones):
        self.analizar(tambo, columns, rows, fecha, grupos, pesos, **opciones)
        return None

    def test_la_pantalla_de_rutina(self):
        self.assertEqual(self.cliente.get(f"/api/rutina?tambo={ROTATIVA}").status_code, 200)
        self.assertEqual(self.usado, [(40, 120)])

    def test_lo_que_mande_el_navegador_ya_no_cuenta(self):
        """Queda guardado en los navegadores de antes: si siguiera valiendo, dos personas verían notas distintas."""
        viejo = "&pesos=%7B%22lerdas%22%3A99%7D&umbral_prep_s=15"
        self.cliente.get(f"/api/rutina?tambo={ROTATIVA}{viejo}")
        self.cliente.get(f"/api/rutina/evolucion?tambo={ROTATIVA}&desde={self.DIA}&hasta={self.DIA}{viejo}")
        self.assertEqual(self.usado, [(40, 120), (40, 120)])

    def test_la_evolucion(self):
        self.cliente.get(f"/api/rutina/evolucion?tambo={ROTATIVA}&desde={self.DIA}&hasta={self.DIA}")
        self.assertEqual(self.usado, [(40, 120)])

    def test_el_tablero(self):
        app._valores_tablero(ROTATIVA)
        self.assertEqual(self.usado, [(40, 120)])

    def test_el_aviso_de_las_horas_fijas(self):
        self.parchar(app, "_consulta_al_dia", lambda *a, **k: {"columns": ["x"], "rows": []})
        self.parchar(app, "_calcular_identificacion", lambda tambo, desde, hasta: {})
        app._scores_rutina_de_hoy(ROTATIVA)
        self.assertEqual(self.usado, [(40, 120)])

    def test_sin_nada_guardado_cada_sala_usa_lo_suyo(self):
        configuracion_tambo.guardar(ROTATIVA, {"pesos_rutina": None, "umbral_prep_s": None})
        self.cliente.get(f"/api/rutina?tambo={ROTATIVA}")
        app._valores_tablero(ROTATIVA)
        self.assertEqual(self.usado, [(None, None), (None, None)])


class Pantalla(ConLaApp):
    def pagina(self, rol="admin"):
        r = self.entrar(rol).get("/")
        self.assertEqual(r.status_code, 200)
        return r.get_data(as_text=True)

    def test_la_configuracion_tiene_su_pestana(self):
        html = self.pagina()
        self.assertRegex(html, r'data-tab="general"[^>]*>[^<]*</button>\s*<button[^>]*data-tab="calificacion"')
        self.assertIn('id="config-calificacion-card"', html)

    def test_desde_rutina_hay_un_boton_que_lleva_ahi(self):
        self.assertIn('id="rutina-ir-calificacion"', self.pagina())
        otra = self.pagina("operario")        # no ve Configuración: no se le ofrece un botón que no abre nada
        self.assertNotIn('id="rutina-ir-calificacion"', otra)
        self.assertNotIn('id="config-calificacion-card"', otra)

    def test_en_rutina_ya_no_se_cargan_pesos_ni_objetivo(self):
        html = self.pagina()
        for viejo in ("rutina-pesos-inputs", "rutina-umbral-prep", "delpro_rutina_config_v1", "&pesos=", "&umbral_prep_s="):
            self.assertNotIn(viejo, html)

    def test_el_formulario_general_no_los_vuelve_a_guardar(self):
        """Con los mismos campos en dos pantallas, guardar la general pisaría lo cargado en la otra con lo que tenía antes."""
        html = self.pagina()
        for viejo in ('id="cfg-umbral-prep"', 'id="cfg-tol-rodeo"', 'id="cfg-tol-mangada"', 'id="cfg-tol-arranque"',
                      "umbral_prep_s: numOrNull"):
            self.assertNotIn(viejo, html)


def _bloque(html, desde, hasta):
    inicio = html.index(desde)
    return html[inicio:html.index(hasta, inicio) + len(hasta)]


@unittest.skipUnless(NODE, "no hay node")
class JavaScript(unittest.TestCase):
    """El código de la plantilla, tal cual, corriendo en node con un `document` de mentira."""

    @classmethod
    def setUpClass(cls):
        with io.StringIO(pagina_web.fuente()) as f:
            cls.html = f.read()

    def correr(self, codigo):
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_los_grupos_elegidos_son_de_cada_tambo(self):
        codigo = """
            const memoria = {};
            const localStorage = { getItem: k => memoria[k] ?? null, setItem: (k, v) => { memoria[k] = String(v); },
              removeItem: k => { delete memoria[k]; } };
            let tamboActual = 'uno';
        """ + _bloque(self.html, "function claveGruposRutina()", "// --- fin de los grupos de Rutina") + """
            guardarGruposRutina([2, 5]);
            const delUno = paramsRutinaConfig();
            tamboActual = 'dos';
            const delDos = paramsRutinaConfig();
            guardarGruposRutina(null);
            tamboActual = 'uno';
            process.stdout.write(JSON.stringify([delUno, delDos, paramsRutinaConfig()]));
        """
        self.assertEqual(self.correr(codigo), ["&grupos=2%2C5", "", "&grupos=2%2C5"])

    def test_lo_que_manda_el_boton_guardar(self):
        codigo = """
            const campo = v => ({ value: v });
            const pesos = [{ dataset: { clave: 'identificacion' }, value: '45' }, { dataset: { clave: 'lerdas' }, value: '' }];
            const tolerancias = [{ dataset: { clave: 'tol_mangada_s' }, value: '150' }, { dataset: { clave: 'tol_arranque_s' }, value: ' ' }];
            const document = { getElementById: () => campo(''),
              querySelectorAll: s => s.includes('data-clave') && s.includes('calif-pesos') ? pesos : tolerancias };
        """ + _bloque(self.html, "function cuerpoCalificacion()", "\n}\n") + """
            process.stdout.write(JSON.stringify(cuerpoCalificacion()));
        """
        self.assertEqual(self.correr(codigo), {"pesos": {"identificacion": 45, "lerdas": 0}, "umbral_prep_s": None,
                                               "tol_mangada_s": 150, "tol_arranque_s": None})


if __name__ == "__main__":
    unittest.main()
