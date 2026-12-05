"""Lo calculado no puede quedar fijo desde la primera vez que se calculó (05/12/2026).

El problema: las listas de «Tareas», las incidencias de la sala convencional y el aviso de rutina de ordeño usaban lo que
hubiera guardado en memoria, sin mirar de cuándo era. Podía ser la foto de cuando arrancó el servidor.

Sin red ni base de DelPro: la caché se siembra a mano y `app` se importa sin arrancar sus hilos (en la PC de desarrollo el
tambo por defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_datos_vencidos -v
"""
import datetime
import os
import threading
import time
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

TAMBO = "ponderosa_local"            # rotativa
CONVENCIONAL = "lamartina_local"
VENCIDO = app._CACHE_TTL_S + 1


class Base(unittest.TestCase):
    def setUp(self):
        self.pedidos = []            # lo que se mandó a recalcular en segundo plano
        self.base = mock.MagicMock(side_effect=AssertionError("no se esperaba consultar la base"))
        self.parchar(app, "_warmup", lambda *a, **k: None)
        self.parchar(app, "_refresh_async", lambda tambo, consulta_id, sql=None: self.pedidos.append(consulta_id))
        self.parchar(app, "_refresh_sala_inc_async", lambda tambo: self.pedidos.append("sala_inc"))
        self.parchar(app, "_refresh_rutina_async", lambda tambo, fecha: self.pedidos.append(f"rutina:{fecha}"))
        self.parchar(app, "_refresh_identificacion_async",
                     lambda tambo, desde, hasta: self.pedidos.append(f"identificacion:{desde}:{hasta}"))
        self.parchar(app.db, "run_query", self.base)
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"] = "prueba"
            sesion["rol"] = "admin"

    def parchar(self, objeto, nombre, valor):
        parche = mock.patch.object(objeto, nombre, valor)
        parche.start()
        self.addCleanup(parche.stop)

    def guardar(self, consulta_id, valor, hace_s=0, tambo=TAMBO):
        app._cache[app._clave(tambo, consulta_id)] = (time.time() - hace_s, valor)

    def pedir(self, ruta):
        r = self.cliente.get(ruta)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.get_json()


class ListasDeTareas(Base):
    IDS = [f"tarea:{t}" for t in app.TAREAS] + ["mantenimiento", "ordeno_inc"]

    def guardar_todas(self, hace_s=0):
        for t in app.TAREAS:
            self.guardar(f"tarea:{t}", {"columns": ["vaca"], "rows": [[101], [102]]}, hace_s)
        self.guardar("mantenimiento", {"columns": ["limite", "acumulado", "alarma"], "rows": [[100, 90, 0]]}, hace_s)
        self.guardar("ordeno_inc", {"columns": ["posicion", "ordenos_dia"], "rows": []}, hace_s)

    def listas(self):
        return {t["id"]: t for t in self.pedir(f"/api/tareas?tambo={TAMBO}")["tareas"]}

    def test_las_vencidas_se_muestran_y_se_vuelven_a_calcular(self):
        self.guardar_todas(hace_s=VENCIDO)
        listas = self.listas()
        self.assertEqual([listas[t]["cantidad"] for t in app.TAREAS], [2] * len(app.TAREAS),
                         "mientras se recalculan se muestra lo último")
        self.assertEqual(listas["mantenimiento"]["cantidad"], 1)
        self.assertEqual(sorted(self.pedidos), sorted(self.IDS))

    def test_con_todo_al_dia_no_se_recalcula_nada(self):
        self.guardar_todas()
        self.listas()
        self.assertEqual(self.pedidos, [])

    def test_sin_calcular_todavia_dice_calculando_y_las_pide(self):
        listas = self.listas()
        self.assertTrue(all(t["calculando"] for t in listas.values()), listas)
        self.assertEqual(sorted(self.pedidos), sorted(self.IDS))


class IncidenciasDeLaSalaConvencional(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(app.tambos.tipo_sala(CONVENCIONAL), "convencional")
        self.parchar(app.sala_convencional, "configuracion", lambda tambo: {"ventana_vivo_min": 15})
        self.guardar("sala_sesion", {"columns": ["momento_ordeno", "lado", "puesto", "rp"],
                                     "rows": [["2026-11-20 01:11:00", 1, 4, 111]]}, tambo=CONVENCIONAL)

    def guardar_incidencias(self, hace_s=0):
        columnas = ["lado", "puesto"] + app.sala_convencional.INC_COLS
        fila = [1, 4] + [3] + [0] * (len(app.sala_convencional.INC_COLS) - 1)     # 3 deslizamientos
        self.guardar("sala_inc", {"columns": columnas, "rows": [fila]}, hace_s, tambo=CONVENCIONAL)

    def vaca(self):
        datos = self.pedir(f"/api/sala?tambo={CONVENCIONAL}&modo=sesion")
        return dict(zip(datos["columns"], datos["rows"][0]))

    def test_las_vencidas_se_muestran_y_se_vuelven_a_calcular(self):
        self.guardar_incidencias(hace_s=VENCIDO)
        self.assertEqual(self.vaca()["desliz"], 3, "mientras se recalculan se muestra lo último")
        self.assertEqual(self.pedidos.count("sala_inc"), 1)

    def test_al_dia_no_se_recalculan(self):
        self.guardar_incidencias()
        self.vaca()
        self.assertNotIn("sala_inc", self.pedidos)


class AvisoDeRutina(Base):
    """El aviso corre solo, a las horas fijas: no puede puntuar con la rutina de cuando alguien abrió la pantalla."""

    def setUp(self):
        super().setUp()
        self.hoy = datetime.date.today().strftime("%Y-%m-%d")
        self.consultas = []          # (sql, opciones) que llegaron a la base
        self.analizado = []          # lo que recibió el análisis de la rutina
        sin_laser = {k: v for k, v in os.environ.items() if not k.startswith("LASER_")}
        entorno = mock.patch.dict(os.environ, sin_laser, clear=True)
        entorno.start()
        self.addCleanup(entorno.stop)
        self.parchar(app.cicla, "credenciales", lambda: (None, None))
        self.parchar(app, "_lineas_alerta_balance", lambda *a, **k: [])
        self.parchar(app, "_grupos_ordene", lambda tambo: [1])
        self.parchar(app, "_nombres_grupos", lambda tambo: {})
        self.parchar(app, "_max_sesiones", lambda tambo: 3)
        sala = app.salas.de(TAMBO)
        self.parchar(sala, "sql_rutina", lambda fecha: f"RUTINA {fecha}")
        self.parchar(sala, "sql_identificacion", lambda desde, hasta: f"IDENTIFICACION {desde} {hasta}")
        self.parchar(sala, "analizar_dia", self.analizar)
        self.guardar("ordeno_inc", {"columns": ["posicion", "desliz", "patadas", "bloqueos", "recoloc"], "rows": []})

    def analizar(self, tambo, columns, rows, fecha, grupos=None, **opciones):
        """Análisis de mentira: cada fila ES el score de una sesión, así se ve con qué datos se puntuó."""
        self.analizado.append({"scores": [r[0] for r in rows], "identificacion": opciones.get("identificacion_pct")})
        return {"fecha": fecha, "sesiones": [{"score": r[0]} for r in rows]}

    def base_con(self, *scores, identificados=975, ordenos=1000):
        def consultar(sql, **opciones):
            self.consultas.append((sql, opciones))
            if sql == f"RUTINA {self.hoy}":
                return {"columns": ["score"], "rows": [[s] for s in scores]}
            if sql == f"IDENTIFICACION {self.hoy} {self.hoy}":
                return {"columns": ["fecha", "ordenos", "desconocidos", "kg_desconocidos"],
                        "rows": [[self.hoy, ordenos, ordenos - identificados, 0]]}
            raise AssertionError(f"consulta inesperada: {sql}")
        self.base.side_effect = consultar

    def guardar_rutina(self, *scores, hace_s=0):
        self.guardar(f"rutina:{self.hoy}", {"columns": ["score"], "rows": [[s] for s in scores]}, hace_s)

    def guardar_identificacion(self, pct, hace_s=0):
        self.guardar(f"identificacion:{self.hoy}:{self.hoy}", {self.hoy: pct}, hace_s)

    def lineas_de_rutina(self):
        return [x for x in app._lineas_alertas_puntuales(TAMBO) if "Rutina" in x]

    def test_consulta_de_nuevo_si_lo_guardado_vencio(self):
        self.guardar_rutina(90, hace_s=VENCIDO)
        self.base_con(40)
        lineas = self.lineas_de_rutina()
        self.assertEqual(len(lineas), 1, lineas)
        self.assertIn("1 sesión(es) hoy con score bajo (40%", lineas[0])
        pedida = dict(self.consultas)[f"RUTINA {self.hoy}"]
        self.assertEqual((pedida.get("tambo"), pedida.get("max_rows")), (TAMBO, app.rutina.MAX_FILAS_DIA))

    def test_sin_nada_guardado_consulta_en_vez_de_saltearlo(self):
        self.base_con(40)
        lineas = self.lineas_de_rutina()
        self.assertEqual(len(lineas), 1, lineas)
        self.assertIn("(40%", lineas[0])

    def test_usa_la_identificacion_de_ahora(self):
        self.guardar_rutina(90)
        self.guardar_identificacion(100.0, hace_s=VENCIDO)
        self.base_con(90, identificados=975, ordenos=1000)
        self.lineas_de_rutina()
        self.assertEqual([a["identificacion"] for a in self.analizado], [97.5])

    def test_si_no_puede_consultar_lo_dice_en_vez_de_avisar_con_lo_viejo(self):
        self.guardar_rutina(40, hace_s=VENCIDO)
        self.base.side_effect = RuntimeError("sin base")
        lineas = self.lineas_de_rutina()
        self.assertEqual(len(lineas), 1, lineas)
        self.assertIn("no se pudo evaluar", lineas[0])
        self.assertNotIn("score bajo", lineas[0])

    def test_una_sesion_que_no_se_puede_calificar_no_tapa_a_las_demas(self):
        self.guardar_rutina(None, 40)
        self.guardar_identificacion(98.0)
        lineas = self.lineas_de_rutina()
        self.assertEqual(len(lineas), 1, lineas)
        self.assertIn("1 sesión(es) hoy con score bajo (40%", lineas[0])

    def test_con_lo_guardado_al_dia_no_consulta(self):
        self.guardar_rutina(40)
        self.guardar_identificacion(98.0)
        self.assertEqual(len(self.lineas_de_rutina()), 1)
        self.base.assert_not_called()


if __name__ == "__main__":
    unittest.main()
