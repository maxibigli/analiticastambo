"""La rueda de «Ordeño en vivo» no puede mostrar los datos de otra vaca (05/12/2026).

El problema: los kg, las alarmas y las incidencias por puesto se calculaban UNA vez por arranque y se pegaban por NÚMERO de
puesto, así que la vaca que está ahora podía salir con la producción, la «sangre en leche» o el color de la que estuvo antes
ahí. La tarea «Unidades de ordeño a revisar» y el aviso de incidencias leían la misma foto vieja.

Sin red ni base de DelPro: la caché se siembra a mano y `app` se importa sin arrancar sus hilos (en la PC de desarrollo el
tambo por defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_datos -v
"""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import simulador
import unidades_config

TAMBO = "ponderosa_local"
COLS_VIVO = ["momento_ordeno", "posicion", "rp", "grupo", "permiso", "produccion_kg", "conductividad", "visita"]
COLS_ALARMAS = ["visita", "posicion", "rp", "terminado", "real_kg", "esperada_kg", "a_baja", "a_cond", "a_sangre",
                "a_retirada"]
COLS_INC = ["posicion", "desliz", "patadas", "bloqueos", "recoloc", "retiradas", "ordenos_dia", "ordenos_con_desliz",
            "ordenos_con_bloqueo", "prod_relativa_pct"]


def vaca(puesto, rp, visita):
    """Una fila de las consultas del ordeño: quién está en qué puesto, y con qué visita."""
    return ["2026-11-20 01:11:00", puesto, rp, 5, "OK", None, None, visita]


def registro(visita, puesto, rp, hora, real, esperada=30.0, baja=0, cond=0, sangre=0, retirada=0):
    """El registro de leche que DelPro guarda cuando una visita termina."""
    return [visita, puesto, rp, f"2026-11-20 {hora}", real, esperada, baja, cond, sangre, retirada]


def incidencia(puesto, desliz=0, ordenos=60, con_desliz=0):
    return [puesto, desliz, 0, 0, 0, 0, ordenos, con_desliz, 0, 100.0]


class Base(unittest.TestCase):
    def setUp(self):
        self.pedidos = []          # consultas que se mandaron a recalcular en segundo plano
        self.base = mock.MagicMock(side_effect=AssertionError("no se esperaba consultar la base"))
        for parche in (
                mock.patch.object(app, "_warmup", lambda *a, **k: None),
                mock.patch.object(app, "_refresh_async",
                                  lambda tambo, consulta_id, sql=None: self.pedidos.append(consulta_id)),
                mock.patch.object(app.db, "run_query", self.base),
                mock.patch.dict(app._cache, clear=True)):
            parche.start()
            self.addCleanup(parche.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"] = "prueba"
            sesion["rol"] = "admin"

    def sembrar(self, consulta_id, columnas, filas, hace_s=0):
        app._cache[app._clave(TAMBO, consulta_id)] = (
            time.time() - hace_s, {"columns": list(columnas), "rows": [list(f) for f in filas]})

    def ordeno(self, modo="vivo"):
        r = self.cliente.get(f"/api/ordeno?tambo={TAMBO}&modo={modo}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        datos = r.get_json()
        datos["puestos"] = {f[datos["columns"].index("posicion")]: dict(zip(datos["columns"], f)) for f in datos["rows"]}
        return datos


class DatosDeCadaPuesto(Base):
    def sembrar_todo(self, alarmas=(), hace_alarmas=0, hace_inc=0):
        self.sembrar("ordeno_vivo", COLS_VIVO, [vaca(5, 111, 900), vaca(7, 222, 700)])
        self.sembrar("ordeno_alarmas", COLS_ALARMAS, alarmas, hace_s=hace_alarmas)
        self.sembrar("ordeno_inc", COLS_INC, [incidencia(5, desliz=2)], hace_s=hace_inc)

    def test_lo_de_la_vaca_anterior_no_pasa_a_la_que_esta_ahora(self):
        self.sembrar_todo(alarmas=[
            registro(100, 5, 999, "00:50:00", 31.0, baja=1, sangre=1),        # otra vaca, antes, en el puesto 5
            registro(700, 7, 222, "01:05:00", 28.4, cond=1)])                 # la que está ahora en el 7
        puestos = self.ordeno()["puestos"]
        self.assertEqual([puestos[5][c] for c in ("real_kg", "esperada_kg", "a_baja", "a_sangre")], [None, None, 0, 0])
        self.assertEqual([puestos[7][c] for c in ("real_kg", "esperada_kg", "a_cond")], [28.4, 30.0, 1])
        self.assertEqual(puestos[5]["desliz"], 2, "las incidencias sí son del puesto, no de la vaca")

    def test_los_avisos_de_si_o_no_llegan_como_0_o_1(self):
        # La base los entrega como sí/no y la pantalla compara contra el número 1: la alarma de baja no se pintaba nunca.
        self.sembrar_todo(alarmas=[registro(700, 7, 222, "01:05:00", 20.0, baja=True, cond=False)])
        datos = self.ordeno()
        como_numeros = [("int", 1), ("int", 0)]
        self.assertEqual([(type(datos["puestos"][7][c]).__name__, datos["puestos"][7][c]) for c in ("a_baja", "a_cond")],
                         como_numeros)
        self.assertEqual([(type(datos["terminadas"][0][c]).__name__, datos["terminadas"][0][c]) for c in ("a_baja", "a_cond")],
                         como_numeros)

    def test_alarmas_vencidas_se_vuelven_a_pedir(self):
        self.sembrar_todo(hace_alarmas=rutas.sala_en_vivo._VIVO_TTL_S + 1)
        self.ordeno()
        self.assertIn("ordeno_alarmas", self.pedidos)
        self.assertNotIn("ordeno_inc", self.pedidos)

    def test_incidencias_vencidas_se_vuelven_a_pedir(self):
        self.sembrar_todo(hace_inc=app._CACHE_TTL_S + 1)
        datos = self.ordeno()
        self.assertIn("ordeno_inc", self.pedidos)
        self.assertNotIn("ordeno_alarmas", self.pedidos)
        self.assertEqual(datos["puestos"][5]["desliz"], 2, "mientras se recalculan se muestra lo último")

    def test_con_todo_al_dia_no_se_pide_nada(self):
        self.sembrar_todo()
        self.ordeno()
        self.assertEqual(self.pedidos, [])


class RecienTerminadas(Base):
    def test_las_cinco_ultimas_con_leche_aunque_ya_se_hayan_bajado(self):
        self.sembrar("ordeno_vivo", COLS_VIVO, [vaca(1, 11, 10)])
        self.sembrar("ordeno_inc", COLS_INC, [])
        self.sembrar("ordeno_alarmas", COLS_ALARMAS, [
            registro(10, 1, 11, "01:01:00", 20.0), registro(20, 2, 12, "01:06:00", 25.5, baja=1),
            registro(30, 3, 13, "01:02:00", 22.0), registro(40, 4, 14, "01:07:00", None),     # sin kg: no cuenta
            registro(50, 5, 15, "01:05:00", 30.0), registro(60, 6, 16, "01:03:00", 24.0),
            registro(70, 7, 17, "01:04:00", 18.0, sangre=1)])
        terminadas = self.ordeno()["terminadas"]
        self.assertEqual([t["rp"] for t in terminadas], [12, 15, 17, 16, 13])
        self.assertEqual({k: terminadas[0][k] for k in ("posicion", "real_kg", "esperada_kg", "a_baja")},
                         {"posicion": 2, "real_kg": 25.5, "esperada_kg": 30.0, "a_baja": 1})
        self.assertEqual(terminadas[2]["a_sangre"], 1)

    def test_sin_calcular_todavia_la_lista_va_vacia_y_se_pide(self):
        self.sembrar("ordeno_vivo", COLS_VIVO, [vaca(1, 11, 10)])
        self.sembrar("ordeno_inc", COLS_INC, [])
        datos = self.ordeno()
        self.assertEqual(datos["terminadas"], [])
        self.assertIn("ordeno_alarmas", self.pedidos)


class TareaDeUnidades(Base):
    def setUp(self):
        super().setUp()
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)           # los límites de esta instalación no cuentan para la prueba
        parche = mock.patch.object(unidades_config, "RUTA", os.path.join(carpeta.name, "unidades_config.json"))
        parche.start()
        self.addCleanup(parche.stop)

    def tarea(self):
        r = self.cliente.get(f"/api/tareas?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200)
        return next(t for t in r.get_json()["tareas"] if t["id"] == "unidades")

    def test_los_puestos_se_listan_con_los_limites_de_falla_critica_del_tambo(self):
        # De 60 ordeños, el 33 deslizó en 12 (20 %) y el 5 se bloqueó en 5 (8,3 %).
        self.sembrar("ordeno_inc", COLS_INC, [[5, 0, 0, 0, 0, 0, 60, 0, 5, 100.0], [33, 0, 0, 0, 0, 0, 60, 12, 0, 100.0]])
        tarea = self.tarea()
        self.assertEqual([f[0] for f in tarea["rows"]], [33, 5])      # primero el que más se pasa
        self.assertEqual(tarea["limites"], {"deslizamientos": 15, "bloqueos": 6})
        self.assertIn("deslizamiento en más del 15 % o bloqueo en más del 6 %", tarea["descripcion"])
        unidades_config.guardar(TAMBO, "rotativa", {"limites": {"deslizamientos": 25, "bloqueos": 7.5}})
        tarea = self.tarea()
        self.assertEqual([f[0] for f in tarea["rows"]], [5])
        self.assertIn("deslizamiento en más del 25 % o bloqueo en más del 7,5 %", tarea["descripcion"])
        unidades_config.guardar(TAMBO, "rotativa", {"limites": {"deslizamientos": 0, "bloqueos": 0}})
        tarea = self.tarea()
        self.assertEqual((tarea["cantidad"], tarea["rows"]), (0, []))
        self.assertIn("están en 0", tarea["descripcion"])

    def test_vuelve_a_pedir_las_incidencias_vencidas(self):
        self.sembrar("ordeno_inc", COLS_INC, [incidencia(33, desliz=20, con_desliz=20)], hace_s=app._CACHE_TTL_S + 1)
        r = self.cliente.get(f"/api/tareas?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200)
        unidades = next(t for t in r.get_json()["tareas"] if t["id"] == "unidades")
        self.assertEqual(unidades["cantidad"], 1, "mientras se recalculan se muestra lo último")
        self.assertIn("ordeno_inc", self.pedidos)


class AvisoDeIncidencias(Base):
    """El aviso corre solo, a las horas fijas: no puede decidir con lo que había cuando arrancó el servidor."""

    def setUp(self):
        super().setUp()
        sin_laser = {k: v for k, v in os.environ.items() if not k.startswith("LASER_")}
        for parche in (mock.patch.object(app.cicla, "credenciales", lambda: (None, None)),
                       mock.patch.dict(os.environ, sin_laser, clear=True),
                       mock.patch.object(app, "_lineas_alerta_balance", lambda *a, **k: []),
                       mock.patch.object(app, "_scores_rutina_de_hoy", lambda tambo: []),
                       mock.patch.object(app.bitacora, "abiertos_por_puesto", lambda tambo: {})):
            parche.start()
            self.addCleanup(parche.stop)

    def tabla(self, puesto_malo):
        return {"columns": list(COLS_INC),
                "rows": [incidencia(puesto_malo, desliz=20)] + [incidencia(p) for p in range(1, 8)]}

    def test_consulta_de_nuevo_si_lo_guardado_vencio(self):
        self.sembrar("ordeno_inc", COLS_INC, [incidencia(p) for p in range(1, 8)], hace_s=app._CACHE_TTL_S + 1)
        self.base.side_effect = None
        self.base.return_value = self.tabla(33)
        lineas = app._lineas_alertas_puntuales(TAMBO)
        self.assertTrue(any("puesto 33" in x for x in lineas), lineas)

    def test_si_no_puede_consultar_lo_dice_en_vez_de_avisar_con_lo_viejo(self):
        viejo = self.tabla(8)
        self.sembrar("ordeno_inc", viejo["columns"], viejo["rows"], hace_s=app._CACHE_TTL_S + 1)
        self.base.side_effect = RuntimeError("sin base")
        lineas = app._lineas_alertas_puntuales(TAMBO)
        self.assertTrue(any("Incidencias: no se pudo evaluar" in x for x in lineas), lineas)
        self.assertFalse(any("puesto 8" in x for x in lineas), lineas)

    def test_con_lo_guardado_al_dia_no_consulta(self):
        al_dia = self.tabla(8)
        self.sembrar("ordeno_inc", al_dia["columns"], al_dia["rows"])
        self.assertTrue(any("puesto 8" in x for x in app._lineas_alertas_puntuales(TAMBO)))
        self.base.assert_not_called()


class Simulacion(Base):
    COLS = ["momento_ordeno", "posicion", "rp", "grupo", "permiso", "produccion_kg", "conductividad", "visita"]

    def filas(self):
        return [["2026-11-20 01:11:00", p, 100 + p, 5, "OK", 20.0, None, p] for p in range(1, 41)]

    def test_entrega_las_que_ya_se_bajaron_de_la_mas_reciente_a_la_mas_vieja(self):
        # 600 s de simulación: la vuelta dura 480 y sube una cada 6, así que ya se bajaron las de la 0 a la 20.
        self.sembrar("ordeno", self.COLS, self.filas())
        self.sembrar("ordeno_inc", COLS_INC, [])
        with mock.patch.dict(simulador._inicio, {TAMBO: time.time() - 600}):
            terminadas = self.ordeno("simulacion")["terminadas"]
        self.assertEqual([t["posicion"] for t in terminadas], [21, 20, 19, 18, 17])
        for t in terminadas:
            lenta = t["rp"] % 12 == 5
            self.assertEqual(t["real_kg"], round(t["esperada_kg"] * (0.6 if lenta else 1.0), 1))
            self.assertEqual(t["a_baja"], 1 if lenta else 0)

    def test_antes_de_la_primera_vuelta_no_se_bajo_ninguna(self):
        self.sembrar("ordeno", self.COLS, self.filas())
        self.sembrar("ordeno_inc", COLS_INC, [])
        with mock.patch.dict(simulador._inicio, {TAMBO: time.time() - 100}):
            self.assertEqual(self.ordeno("simulacion")["terminadas"], [])


if __name__ == "__main__":
    unittest.main()
