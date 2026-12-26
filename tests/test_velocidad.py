# -*- coding: utf-8 -*-
"""La velocidad de carga: respuestas comprimidas y sin repetir, consultas iguales una sola vez y lo calculado en el disco."""
import gzip
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest import mock

import app
import cache_disco
import db

TAMBO = "lamartina_local"
GZ = {"Accept-Encoding": "gzip"}


class Respuestas(unittest.TestCase):
    def setUp(self):
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as s:
            s["usuario"], s["rol"] = "prueba", "superadmin"

    def test_la_pagina_va_comprimida_y_es_la_misma(self):
        sin, con = self.cliente.get("/"), self.cliente.get("/", headers=GZ)
        self.assertNotIn("Content-Encoding", sin.headers)
        self.assertEqual(con.headers["Content-Encoding"], "gzip")
        self.assertEqual(gzip.decompress(con.data), sin.data)
        self.assertLess(len(con.data) * 3, len(sin.data))
        self.assertIn("Accept-Encoding", con.headers["Vary"])
        self.assertEqual(int(con.headers["Content-Length"]), len(con.data))

    def test_si_la_pagina_no_cambio_no_se_vuelve_a_mandar(self):
        r = self.cliente.get("/", headers=GZ)
        self.assertIn("private", r.headers["Cache-Control"])
        otra = self.cliente.get("/", headers={**GZ, "If-None-Match": r.headers["ETag"]})
        self.assertEqual((otra.status_code, otra.data), (304, b""))

    def test_la_pagina_de_otro_usuario_no_sirve(self):
        r = self.cliente.get("/", headers=GZ)
        with self.cliente.session_transaction() as s:
            s["usuario"] = "otra persona"
        self.assertEqual(self.cliente.get("/", headers={**GZ, "If-None-Match": r.headers["ETag"]}).status_code, 200)

    def test_los_estaticos_con_marca_se_guardan_un_ano_y_sin_marca_se_revalidan(self):
        con = self.cliente.get("/static/js/comparar.js?v=1", headers=GZ)
        self.assertIn("immutable", con.headers["Cache-Control"])
        with open("static/js/comparar.js", "rb") as f:
            self.assertEqual(gzip.decompress(con.data), f.read())
        sin = self.cliente.get("/static/js/comparar.js", headers=GZ)
        self.assertNotIn("immutable", sin.headers["Cache-Control"])
        self.assertEqual(self.cliente.get("/static/js/comparar.js", headers={**GZ, "If-None-Match": sin.headers["ETag"]}).status_code, 304)

    def test_los_graficos_no_dependen_de_internet(self):
        for nombre in os.listdir("templates"):
            if nombre.endswith(".html"):
                with open(f"templates/{nombre}", encoding="utf-8") as f:
                    self.assertNotIn("cdn.jsdelivr", f.read(), nombre)
        for ruta in ("/", "/comparar/"):
            r = self.cliente.get(ruta)
            self.assertRegex(r.get_data(as_text=True), r'src="/static/js/chart\.umd\.min\.js\?v=\d+"', ruta)
        with self.cliente.get("/static/js/chart.umd.min.js?v=1") as r:
            self.assertIn(b"Chart.js v4.4.9", r.data[:100])

    def test_lo_que_no_es_texto_no_se_toca(self):
        nombre = next(n for n in os.listdir("static/fonts") if n.endswith(".woff2"))
        r = self.cliente.get(f"/static/fonts/{nombre}", headers=GZ)
        self.assertNotIn("Content-Encoding", r.headers)
        with open(f"static/fonts/{nombre}", "rb") as f:
            self.assertEqual(r.data, f.read())

    def test_lo_que_se_manda_de_a_partes_no_se_junta(self):
        with app.app.test_request_context("/api/x", headers=GZ):
            r = app.compresion.preparar(app.request, app.Response((x for x in ("a" * 5000,)), mimetype="text/plain"))
        self.assertTrue(r.is_streamed)


class ConsultasIguales(unittest.TestCase):
    def setUp(self):
        self.hechas, self.seguir, self.error = [], threading.Event(), None

        def ejecutar(conn, servidor, sql, tope):
            self.hechas.append(sql)
            self.seguir.wait(5)
            if self.error:
                raise self.error
            return {"columns": ["a"], "rows": [[2], [1]], "truncated": False}
        for nombre, valor in (("_ejecutar", ejecutar), ("_conn_str", lambda t: (f"cadena {t}", "srv"))):
            p = mock.patch.object(db, nombre, valor)
            p.start()
            self.addCleanup(p.stop)

    def pedir(self, *sqls, tambo=TAMBO):
        salidas = [None] * len(sqls)

        def uno(i):
            try:
                salidas[i] = db.run_query(sqls[i], tambo=tambo)
            except Exception as exc:  # noqa: BLE001
                salidas[i] = exc
        hilos = [threading.Thread(target=uno, args=(i,)) for i in range(len(sqls))]
        [h.start() for h in hilos]
        time.sleep(0.1)
        self.seguir.set()
        [h.join(5) for h in hilos]
        return salidas

    def test_doce_iguales_a_la_vez_son_una_y_cada_uno_recibe_su_copia(self):
        salidas = self.pedir(*["SELECT 1 AS a"] * 12)
        self.assertEqual(len(self.hechas), 1)
        salidas[0]["rows"].sort()
        salidas[0]["rows"][0].append("x")
        self.assertEqual(salidas[1]["rows"], [[2], [1]])

    def test_distintas_o_una_despues_de_la_otra_se_hacen_las_dos(self):
        self.pedir("SELECT 1 AS a", "SELECT 2 AS a")
        self.assertEqual(len(self.hechas), 2)
        db.run_query("SELECT 1 AS a", tambo=TAMBO)
        self.assertEqual(len(self.hechas), 3)

    def test_si_falla_se_enteran_todos_y_la_siguiente_prueba_de_nuevo(self):
        self.error = RuntimeError("sin base")
        self.assertEqual([str(s) for s in self.pedir(*["SELECT 1 AS a"] * 4)], ["sin base"] * 4)
        self.error = None
        self.assertEqual(db.run_query("SELECT 1 AS a", tambo=TAMBO)["columns"], ["a"])
        self.assertEqual(db._en_curso, {})


class EnElDisco(unittest.TestCase):
    CLAVE = f"{TAMBO}:mantenimiento"
    DATO = {"columns": ["a"], "rows": [[1, "ñ", None]], "truncated": False}

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for objeto, nombre, valor in ((cache_disco, "RUTA", os.path.join(carpeta.name, "c.db")), (app, "_cache", {}),
                                      (app, "_para_el_disco", set()), (app, "_en_el_disco", {}), (app, "_fallos", {})):
            p = mock.patch.object(objeto, nombre, valor)
            p.start()
            self.addCleanup(p.stop)

    def calcular(self, clave, dato):
        app._cache_set(clave, dato)
        app._anotar_resultado(clave, True)

    def reiniciar(self):
        app._cache_al_disco()
        app._cache.clear(), app._para_el_disco.clear(), app._en_el_disco.clear()
        app._cache_del_disco()

    def test_un_reinicio_conserva_el_dato_con_su_hora(self):
        self.calcular(self.CLAVE, self.DATO)
        hora = app._cache[self.CLAVE][0]
        self.reiniciar()
        self.assertEqual(app._cache[self.CLAVE], (hora, self.DATO))

    def test_lo_que_vino_vencido_se_muestra_y_se_marca_vencido(self):
        self.calcular(self.CLAVE, self.DATO)
        app._cache[self.CLAVE] = (time.time() - 3600, self.DATO)
        self.reiniciar()
        self.assertEqual(app._cache_get(self.CLAVE, allow_stale=True), (self.DATO, False))

    def test_lo_de_hace_mas_de_un_dia_no_vuelve(self):
        self.calcular(self.CLAVE, self.DATO)
        app._cache[self.CLAVE] = (time.time() - 25 * 3600, self.DATO)
        self.reiniciar()
        self.assertEqual(app._cache, {})

    def test_el_ordeno_en_vivo_la_comida_y_lo_de_afuera_no_se_guardan(self):
        claves = [f"{TAMBO}:{c}" for c in ("ordeno_vivo", "ordeno", "sala_turno", "alim_conversion:1:28", "tablero_comida", "laser:x")]
        for clave in claves + ["cicla:a:b", "no_existe:mantenimiento"]:
            self.calcular(clave, self.DATO)
        self.reiniciar()
        self.assertEqual(app._cache, {})

    def test_con_otra_base_otra_consulta_u_otro_codigo_no_sirve(self):
        otra = f"{TAMBO}:salud_x"
        for cambio in (mock.patch.object(app.tambos, "conexion", lambda t: {"server": "otro", "database": "b"}),
                       mock.patch.dict(app._SQL, {"mantenimiento": "SELECT 9"}),
                       mock.patch.object(app, "_huella_del_codigo", lambda: "otro")):
            self.calcular(self.CLAVE, self.DATO), self.calcular(otra, self.DATO)
            app._cache_al_disco()
            app._cache.clear(), app._para_el_disco.clear(), app._en_el_disco.clear()
            with cambio:
                app._cache_del_disco()
            self.assertLess(len(app._cache), 2)
            app._cache.clear()

    def test_lo_que_json_cambiaria_no_se_guarda(self):
        self.calcular(self.CLAVE, {1: (2, 3)})
        self.reiniciar()
        self.assertEqual(app._cache, {})

    def test_lo_que_se_tira_de_la_memoria_se_tira_del_disco(self):
        self.calcular(self.CLAVE, self.DATO)
        app._cache_al_disco()
        app._cache.clear()
        self.reiniciar()
        self.assertEqual(app._cache, {})

    def test_solo_se_escribe_lo_que_cambio(self):
        self.calcular(self.CLAVE, self.DATO)
        app._cache_al_disco()
        with mock.patch.object(cache_disco, "guardar") as guardar:
            app._cache_al_disco()
        guardar.assert_not_called()

    def test_un_archivo_danado_no_frena_el_arranque(self):
        with open(cache_disco.RUTA, "wb") as f:
            f.write(b"no es una base" * 100)
        with mock.patch.object(app.threading, "Thread"):
            app.iniciar_cache_en_disco()
        self.assertEqual(app._cache, {})
        self.calcular(self.CLAVE, self.DATO)
        self.reiniciar()
        self.assertIn(self.CLAVE, app._cache)

    def test_restaurar_una_base_vacia_lo_guardado(self):
        self.calcular(self.CLAVE, self.DATO)
        app._cache_al_disco()
        cache_disco.vaciar()
        con = sqlite3.connect(cache_disco.RUTA)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM guardado").fetchone(), (0,))

    def test_la_restauracion_lo_vacia_despues_de_cambiar_la_base(self):
        with open("restaurar_backup.py", encoding="utf-8") as f:
            fuente = f.read()
        cuerpo = fuente[fuente.index("def restaurar_tambo("):]
        self.assertLess(cuerpo.index("_intercambiar(base, nueva"), cuerpo.index("cache_disco.vaciar()"))


if __name__ == "__main__":
    unittest.main()
