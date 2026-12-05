"""Lo calculado no puede quedar fijo desde la primera vez que se calculó (05/12/2026).

El problema: las listas de «Tareas», las incidencias de la sala convencional, el aviso de rutina de ordeño, el Dashboard, la
«última sesión» de Ordeño en vivo y las pantallas de Reproducción usaban lo que hubiera guardado en memoria, sin mirar de
cuándo era. Podía ser la foto de cuando arrancó el servidor. De paso, el aviso de rutina y el Tablero puntúan con el mismo
objetivo de colocación que la pantalla (⚙ Configuración).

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
TRES_DIAS = 3 * 24 * 3600            # vencido para cualquier pantalla, cada una con su plazo


class Base(unittest.TestCase):
    def setUp(self):
        self.pedidos = []            # lo que se mandó a recalcular en segundo plano
        self.base = mock.MagicMock(side_effect=AssertionError("no se esperaba consultar la base"))
        self.parchar(app, "_warmup", lambda *a, **k: None)
        self.kpis_de = []            # tambos cuyos indicadores se mandaron a recalcular
        self.parchar(app, "_refresh_kpis_async",
                     lambda tambo: (self.pedidos.append("__kpis__"), self.kpis_de.append(tambo)))
        self.parchar(app, "_refresh_async", lambda tambo, consulta_id, sql=None: self.pedidos.append(consulta_id))
        self.parchar(app, "_refresh_sala_inc_async", lambda tambo: self.pedidos.append("sala_inc"))
        self.parchar(app, "_refresh_rutina_async", lambda tambo, fecha: self.pedidos.append(f"rutina:{fecha}"))
        self.parchar(app, "_refresh_identificacion_async",
                     lambda tambo, desde, hasta: self.pedidos.append(f"identificacion:{desde}:{hasta}"))
        self.parchar(app.db, "run_query", self.base)
        self.parchar(app, "_refreshing", set())      # lo que una prueba deja «en marcha» no frena a la siguiente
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
        self.analizado.append({"scores": [r[0] for r in rows], "identificacion": opciones.get("identificacion_pct"),
                               "objetivo": opciones.get("umbral_prep_s")})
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

    def test_puntua_con_el_objetivo_de_colocacion_cargado_en_configuracion(self):
        self.parchar(app.configuracion_tambo, "config_de", lambda tambo: {"umbral_prep_s": 300})
        self.guardar_rutina(40)
        self.guardar_identificacion(98.0)
        self.lineas_de_rutina()
        self.assertEqual([a["objetivo"] for a in self.analizado], [300])


class ObjetivoDeColocacion(Base):
    """La pantalla de Rutina, el Tablero y el aviso tienen que puntuar con el mismo objetivo: el de ⚙ Configuración."""

    DIA = "2026-11-20"

    def setUp(self):
        super().setUp()
        self.objetivos = []
        self.configurado = {"umbral_prep_s": 300}
        self.parchar(app.configuracion_tambo, "config_de", lambda tambo: dict(self.configurado))
        self.parchar(app, "_grupos_ordene", lambda tambo: [1])
        self.parchar(app, "_nombres_grupos", lambda tambo: {})
        self.parchar(app, "_max_sesiones", lambda tambo: 3)
        self.parchar(app, "_refrescar_comida_async", lambda tambo: None)
        self.parchar(app, "_iot_alarmas_tablero", lambda: {})
        self.parchar(app.salas.de(TAMBO), "analizar_dia", self.analizar)
        self.guardar("__kpis__", {"fecha_dato": self.DIA})
        self.guardar(f"rutina:{self.DIA}", {"columns": ["score"], "rows": [[80]]})
        self.guardar(f"identificacion:{self.DIA}:{self.DIA}", {self.DIA: 98.0})

    def analizar(self, tambo, columns, rows, fecha, grupos=None, pesos=None, **opciones):
        self.objetivos.append(opciones.get("umbral_prep_s"))
        return {"fecha": fecha, "sesiones": []}

    def test_el_tablero_usa_el_guardado(self):
        app._valores_tablero(TAMBO)     # también corre sin ningún pedido web: es el resumen de las horas fijas
        self.assertEqual(self.objetivos, [300])

    def test_el_tablero_sin_nada_cargado_no_inventa_uno(self):
        self.configurado = {}
        app._valores_tablero(TAMBO)
        self.assertEqual(self.objetivos, [None])

    def test_en_la_pantalla_lo_que_se_elige_ahi_le_gana_al_guardado(self):
        self.pedir(f"/api/rutina?tambo={TAMBO}&umbral_prep_s=240")
        self.pedir(f"/api/rutina?tambo={TAMBO}")
        self.assertEqual(self.objetivos, [240, 300])

    def test_un_valor_fuera_de_rango_se_recorta_y_uno_ilegible_se_ignora(self):
        for cargado, esperado in ((5, 10), (9000, 600), ("mucho", None)):
            with self.subTest(cargado=cargado):
                self.objetivos.clear()
                self.configurado = {"umbral_prep_s": cargado}
                app._valores_tablero(TAMBO)
                self.assertEqual(self.objetivos, [esperado])


class IndicadoresDelDashboard(Base):
    """Los indicadores del Dashboard (y la fecha por defecto de Rutina, que sale de ellos) no quedan en la foto del arranque."""

    TABLA = {"columns": ["fecha", "kg_leche"], "rows": [["2026-11-20", 60000]]}

    def setUp(self):
        super().setUp()
        self.parchar(app, "_grupos_ordene", lambda tambo: [1])
        self.parchar(app, "_nombres_grupos", lambda tambo: {})
        self.parchar(app, "_max_sesiones", lambda tambo: 3)

    def guardar_todo(self, hace_s=0):
        self.guardar("__kpis__", {"fecha_dato": "2026-11-20", "vacas_en_ordeno": 1500}, hace_s)
        self.guardar("produccion_30d", self.TABLA, hace_s)
        self.guardar("estado_reproductivo", self.TABLA, hace_s)

    def test_vencidos_se_muestran_y_se_vuelven_a_calcular(self):
        self.guardar_todo(hace_s=VENCIDO)
        datos = self.pedir(f"/api/dashboard?tambo={TAMBO}")
        self.assertEqual(datos["kpis"]["fecha_dato"], "2026-11-20", "mientras se recalcula se muestra lo último")
        self.assertEqual(sorted(self.pedidos), ["__kpis__", "estado_reproductivo", "produccion_30d"])

    def test_al_dia_no_se_recalculan(self):
        self.guardar_todo()
        self.pedir(f"/api/dashboard?tambo={TAMBO}")
        self.assertEqual(self.pedidos, [])

    def test_sin_calcular_todavia_dice_calculando_y_los_pide(self):
        r = self.cliente.get(f"/api/dashboard?tambo={TAMBO}")
        self.assertEqual((r.status_code, r.get_json()["progreso"]), (202, "0/3"))
        self.assertEqual(sorted(self.pedidos), ["__kpis__", "estado_reproductivo", "produccion_30d"])

    def test_las_pantallas_que_toman_de_ahi_la_fecha_tambien_los_vuelven_a_pedir(self):
        for ruta in ("/api/rutina", "/api/rutina/evolucion", "/api/resumen/duraciones"):
            with self.subTest(ruta=ruta):
                self.pedidos.clear()
                self.guardar_todo(hace_s=VENCIDO)
                r = self.cliente.get(f"{ruta}?tambo={TAMBO}")
                self.assertLess(r.status_code, 300, r.get_data(as_text=True)[:300])
                self.assertIn("__kpis__", self.pedidos)

    def test_el_tablero_tambien(self):
        self.parchar(app, "_refrescar_comida_async", lambda tambo: None)
        self.parchar(app, "_iot_alarmas_tablero", lambda: {})
        self.guardar("__kpis__", {"fecha_dato": "2026-11-20"}, hace_s=VENCIDO)
        app._valores_tablero(TAMBO)
        self.assertIn("__kpis__", self.pedidos)

    def test_la_lista_de_tambos_no_consulta_el_que_nadie_miro(self):
        self.guardar("__kpis__", {"vacas_en_ordeno": 1500}, hace_s=VENCIDO)
        lista = {t["id"]: t for t in self.pedir("/api/tambos")["tambos"]}
        self.assertEqual(lista[TAMBO]["vacas_en_ordeno"], 1500)
        self.assertEqual(self.kpis_de, [TAMBO], "solo el que ya tenía indicadores y vencieron")


class UltimaSesionDelOrdeno(Base):
    """«Última sesión» (y la Simulación, que parte de esas filas) se vuelve a pedir. Es una consulta pesada, que frena a las
    demás mientras corre: vence cada media hora y no cada diez minutos como las otras."""

    def setUp(self):
        super().setUp()
        self.guardar("ordeno_inc", {"columns": ["posicion"] + app._INC_COLS, "rows": []})
        self.guardar("ordeno_alarmas", {"columns": ["visita", "posicion", "rp", "terminado"] + app._ALARMA_COLS, "rows": []})

    def guardar_sesion(self, hace_s):
        self.guardar("ordeno", {"columns": ["momento_ordeno", "posicion", "rp", "visita"],
                                "rows": [["2026-11-20 03:00:00", 1, 101, 7]]}, hace_s)

    def test_vencida_se_muestra_y_se_vuelve_a_pedir(self):
        self.guardar_sesion(hace_s=TRES_DIAS)
        datos = self.pedir(f"/api/ordeno?tambo={TAMBO}&modo=sesion")
        self.assertEqual(datos["momento"], "2026-11-20 03:00:00", "mientras se recalcula se muestra lo último")
        self.assertEqual(self.pedidos.count("ordeno"), 1)

    def test_pasada_media_hora_se_vuelve_a_pedir_y_antes_no(self):
        for minutos, pedidas in ((29, 0), (31, 1)):
            with self.subTest(minutos=minutos):
                self.pedidos.clear()
                self.guardar_sesion(hace_s=minutos * 60)
                self.pedir(f"/api/ordeno?tambo={TAMBO}&modo=sesion")
                self.assertEqual(self.pedidos.count("ordeno"), pedidas)

    def test_la_simulacion_tambien_la_vuelve_a_pedir(self):
        self.parchar(app.simulador, "simular", lambda tambo, columnas, filas: (
            columnas[1:], [f[1:] for f in filas], [[None, None, 0, 0, 0, 0] for _ in filas], []))
        self.guardar_sesion(hace_s=TRES_DIAS)
        self.pedir(f"/api/ordeno?tambo={TAMBO}&modo=simulacion")
        self.assertEqual(self.pedidos.count("ordeno"), 1)

    def test_sin_calcular_todavia_dice_calculando_y_la_pide(self):
        r = self.cliente.get(f"/api/ordeno?tambo={TAMBO}&modo=sesion")
        self.assertEqual(r.status_code, 202)
        self.assertEqual(self.pedidos, ["ordeno"])


class PantallasDeReproduccion(Base):
    """Cada pantalla muestra lo último y lo vuelve a calcular aparte cuando venció; antes quedaba fijo hasta reiniciar."""

    RANGO = "desde=2025-01-01&hasta=2025-12-31&rebano=1"
    FILAS = {"columns": [], "rows": [], "truncated": False}
    # nombre: (ruta, clave guardada, lo guardado, cómo se lee de la respuesta que se mostró lo guardado)
    PANTALLAS = {
        "preñeces": (f"/api/reproduccion/preneces?{RANGO}", "preneces:2025-01-01:2025-12-31:vacas:1",
                     {"deo": "viejo", "mes": "viejo"}, lambda d: d["deo"]),
        "performance": (f"/api/reproduccion/performance?{RANGO}", "perf:peak:2025-01-01:2025-12-31:1::",
                        {"curva": "viejo", "peak": "viejo"}, lambda d: d["curva"]),
        "partos y secados": ("/api/reproduccion/partos_secados?rebano=1", "partos_secados:todas:1",
                             {"esperados": "viejo", "descarte": None, "vo": None}, lambda d: d["esperados"]),
        "tasa de preñez": (f"/api/reproduccion/tasa_prenez?{RANGO}", "tasa_prenez:2025-01-01:2025-12-31:vaca:1",
                           {"ciclo": {"datos": "viejo", "ventanas": []}, "mes": {"datos": "viejo", "ventanas": []}},
                           lambda d: d["ciclo"]),
        "gestación": (f"/api/reproduccion/gestacion?{RANGO}", "gestacion:2025-01-01:2025-12-31:1",
                      {"mes": "viejo", "dist": None}, lambda d: d["mes"]),
        "calor": (f"/api/reproduccion/ith?{RANGO}", "ith:2025-01-01:2025-12-31:1",
                  {"servicios": "viejo", "diario": {}}, lambda d: d["servicios"]),
    }

    def setUp(self):
        super().setUp()
        self.hilos = []                 # cálculos en segundo plano que se arrancaron (no corren solos)
        hilos = self.hilos

        class Hilo:
            def __init__(self, target=None, args=(), daemon=None):
                self.target, self.args = target, args

            def start(self):
                hilos.append(self)

        self.parchar(app.threading, "Thread", Hilo)
        self.parchar(app.parametros, "valor", lambda clave, tambo, defecto=None: 21)
        self.parchar(app.preneces, "analizar", lambda data, dimension, tipo: data)
        self.parchar(app.performance, "armar_peak", lambda curva, peak, comparada=None: {"curva": curva})
        self.parchar(app.partos_secados, "analizar", lambda esperados, *a, **k: {"esperados": esperados})
        self.parchar(app.tasa_prenez, "analizar", lambda datos, *a: datos)
        self.parchar(app.gestacion, "analizar", lambda mes, dist, dias: {"mes": mes})
        self.parchar(app.clima, "armar", lambda servicios, diario, hoy: {"servicios": servicios})
        self.parchar(app.clima, "ith_diario", lambda desde, hasta: {})
        self.base.side_effect = lambda *a, **k: dict(self.FILAS)

    def test_vencida_se_muestra_y_se_vuelve_a_calcular(self):
        for nombre, (ruta, clave, guardado, mostrado) in self.PANTALLAS.items():
            with self.subTest(pantalla=nombre):
                self.hilos.clear()
                self.guardar(clave, guardado, hace_s=TRES_DIAS)
                self.assertEqual(mostrado(self.pedir(f"{ruta}&tambo={TAMBO}")), "viejo",
                                 "mientras se recalcula se muestra lo último")
                self.assertEqual(len(self.hilos), 1)
                self.pedir(f"{ruta}&tambo={TAMBO}")
                self.assertEqual(len(self.hilos), 1, "una sola vez mientras está en marcha")
                self.hilos[0].target()
                _, al_dia = app._cache_get(app._clave(TAMBO, clave), allow_stale=True, ttl=60)
                self.assertTrue(al_dia, "lo calculado reemplaza a lo guardado")

    def test_al_dia_no_se_recalcula(self):
        for nombre, (ruta, clave, guardado, _) in self.PANTALLAS.items():
            with self.subTest(pantalla=nombre):
                self.guardar(clave, guardado)
                self.pedir(f"{ruta}&tambo={TAMBO}")
                self.assertEqual(self.hilos, [])

    def test_sin_calcular_todavia_dice_calculando_y_la_pide(self):
        for nombre, (ruta, _, _, _) in self.PANTALLAS.items():
            with self.subTest(pantalla=nombre):
                self.hilos.clear()
                r = self.cliente.get(f"{ruta}&tambo={TAMBO}")
                self.assertEqual(r.status_code, 202, r.get_data(as_text=True)[:300])
                self.assertEqual(len(self.hilos), 1)

    def test_los_rebanos_y_los_parametros_de_delpro_tambien_se_vuelven_a_leer(self):
        self.parchar(app.rebano, "listar", lambda data: data["rows"])
        self.parchar(app.parametros, "listado", lambda data, tambo=None: data["rows"])
        self.guardar("rebanos", {"columns": [], "rows": ["viejo"]}, hace_s=TRES_DIAS)
        self.guardar("parametros_repro", {"columns": [], "rows": ["viejo"]}, hace_s=TRES_DIAS)
        self.assertEqual(self.pedir(f"/api/reproduccion/rebanos?tambo={TAMBO}")["rebanos"], ["viejo"])
        self.assertEqual(self.pedir(f"/api/reproduccion/parametros?tambo={TAMBO}")["parametros"], ["viejo"])
        self.assertEqual(self.pedidos, ["rebanos", "parametros_repro"])

    def test_las_bajas_de_terneros_avanzan_con_los_datos(self):
        """La ventana termina 90 días antes del último día con datos: ese día no puede quedar fijo."""
        ultimo = {"fecha": "2026-11-20"}
        ventanas = []

        def base(sql, **opciones):
            if "AS animales" in sql:                    # los días con registro diario
                return {"columns": ["fecha", "animales"], "rows": [[ultimo["fecha"], 1500]]}
            return {"columns": [], "rows": []}

        self.base.side_effect = base
        self.parchar(app.reproduccion, "sql_partos_periodo",
                     lambda desde, hasta, herd: ventanas.append(hasta) or "PARTOS")
        self.parchar(app.reproduccion, "sql_bajas_terneros", lambda *a: "BAJAS")
        self.parchar(app.reproduccion, "armar_bajas_terneros", lambda *a: {})
        ruta = f"/api/reproduccion/bajas_terneros?rebano=1&riesgo_dias=90&tambo={TAMBO}"
        self.pedir(ruta)
        ultimo["fecha"] = "2026-11-25"
        self.pasar_el_tiempo(TRES_DIAS)
        self.pedir(ruta)
        self.assertEqual(ventanas, ["2026-08-22", "2026-08-27"])

    def pasar_el_tiempo(self, segundos):
        """Envejece todo lo guardado, como si hubiera pasado ese rato."""
        for clave, (momento, valor) in list(app._cache.items()):
            app._cache[clave] = (momento - segundos, valor)


if __name__ == "__main__":
    unittest.main()
