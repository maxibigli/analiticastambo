"""Lo calculado no puede quedar fijo desde la primera vez que se calculó (05/12/2026).

El problema: las listas de «Tareas», las incidencias de la sala convencional, el aviso de rutina de ordeño, el Dashboard, la
«última sesión» de Ordeño en vivo, las pantallas de Reproducción y el Tablero de Diagnóstico usaban lo que hubiera guardado
en memoria, sin mirar de cuándo era. Podía ser la foto de cuando arrancó el servidor. De paso, el aviso de rutina y el Tablero
puntúan con el mismo objetivo de colocación que la pantalla (⚙ Configuración).

Sin red ni base de DelPro: la caché se siembra a mano y `app` se importa sin arrancar sus hilos (en la PC de desarrollo el
tambo por defecto apunta a la base de producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_datos_vencidos -v
"""
import datetime
import os
import tempfile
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
        self.parchar(app, "_fallos", {})             # ni lo que una dejó fallando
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
        self.parchar(app, "_conexion_laser", lambda tambo: (None, "sin La Serenísima (prueba)"))   # ni la de ⚙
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

    def test_la_pantalla_usa_el_guardado_aunque_el_navegador_mande_otro(self):
        self.pedir(f"/api/rutina?tambo={TAMBO}&umbral_prep_s=240")      # lo que mandaban los navegadores de antes
        self.pedir(f"/api/rutina?tambo={TAMBO}")
        self.assertEqual(self.objetivos, [300, 300])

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


# --- Tablero de Diagnóstico ----------------------------------------------------------------------------------------

ANCLA = datetime.date(2026, 11, 20)                  # último día con datos de la base de mentira
HERD = app.rebano.por_defecto(TAMBO)
DIA = ANCLA.isoformat()
SEMANA = f"{TAMBO}:rendimiento:{(ANCLA - datetime.timedelta(days=6)).isoformat()}:{DIA}"
ALIM = f"{TAMBO}:alim_conversion:{HERD}:{app.alimentacion.DIAS_DEFECTO}"
# De qué guardado sale cada grupo de tarjetas (lo que no sale de la base de DelPro: comida y UFC).
FUENTES = {
    "alimentación": (ALIM, {"costo_litro", "litros_libres_pct", "conversion", "conversion_lce", "conversion_leche"}),
    "comida": (f"{TAMBO}:tablero_comida", {"retraso_comida"}),
    "rendimiento": (SEMANA, {"pct_identificacion", "ordenos_hora", "litros_hora", "vueltas_hora", "horas_ordeno",
                             "horas_ordeno_total", "vacas_puesto", "vacas_persona"}),
    "rcs": (f"{TAMBO}:salud_rcs_grupo", {"rcs_altas", "rcs_cronicas"}),
    "ufc": (f"{TAMBO}:laser:1565", {"ufc"}),
    "rutina": (f"{TAMBO}:rutina:{DIA}", {"rutina_score"}),
    "días abiertos": (f"{TAMBO}:__tablero_abiertos__", {"dias_abiertos"}),
    "mortandad": (f"{TAMBO}:__tablero_mortandad__", {"mortandad_terneros"}),
}
TODAS = set().union(*(tarjetas for _, tarjetas in FUENTES.values()))


class TableroBase(Base):
    """Todas las fuentes del Tablero sembradas a mano y sus análisis de mentira (acá importa DE CUÁNDO es cada número)."""

    def setUp(self):
        super().setUp()
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.parchar(app.tablero, "_RUTA", os.path.join(carpeta.name, "umbrales.json"))
        self.parchar(app.tablero, "_RUTA_LECTURAS", os.path.join(carpeta.name, "lecturas.json"))
        self.caida = None
        self.parchar(app, "_base_responde", lambda tambo: self.caida)
        self.parchar(app, "_refrescar_comida_async", lambda tambo: self.pedidos.append("comida"))
        self.parchar(app, "_iot_alarmas_tablero", lambda: {"valor": None, "falta": "Sin sensores."})
        self.parchar(app, "_grupos_ordene", lambda tambo: [1])
        self.parchar(app, "_nombres_grupos", lambda tambo: {})
        self.parchar(app, "_max_sesiones", lambda tambo: 3)
        self.parchar(app.conciliacion, "lote_de_grupo", lambda tambo: {1: 1})
        self.parchar(app.conciliacion, "grupos_de", lambda data: [])
        self.parchar(app.alimentacion, "analizar", lambda *a, **k: {
            "economia": {"costo_por_litro": 100.0, "pct_litros_libres": 40.0},
            "resumen": {"conversion_tambo": 0.14, "conversion_lce_tambo": 1.65, "pct_lactosa_medida": 0,
                        "conversion_leche_tambo": 1.953, "vacas_ordene_dia": 1743, "kg_leche_vaca_dia": 36.86,
                        "kg_ms_vaca_dia": 18.87}})
        self.parchar(app.alimentacion_dia, "para_el_tablero", lambda comida: (15, "primera comida"))
        self.parchar(app.rutina, "promedio_rotaciones_por_hora", lambda sesiones: (12.0, 1))
        self.parchar(app.configuracion_tambo, "config_de",
                     lambda tambo: {"personas": 5, "ordenos_dia": None, "arreo_min": 0, "umbral_prep_s": None})
        sala = app.salas.de(TAMBO)
        self.parchar(sala, "analizar_dia", lambda *a, **k: {"sesiones": [{"score": 80, "vacas": 100}]})
        self.parchar(sala, "armar_identificacion",
                     lambda columnas, filas: [{"fecha": DIA, "pct_identificacion": 98.0, "desconocidos": 20}])
        self.parchar(sala, "analizar_rendimiento", lambda *a, **k: [{
            "fecha": DIA, "ordenios_por_hora": 300, "kg_por_hora": 4000, "vacas_dia": 1500, "duracion_min": 280,
            "grupos": [{"grupo": "Rodeo 1", "permanencia_min": 60}]}])
        self.parchar(sala, "cantidad_puestos", lambda tambo: 80)

    def sembrar(self, hace_s=0):
        tabla = {"columns": [], "rows": []}
        guardado = {
            ALIM: {"ms": {}, "costo": {}, "precio_litro": 500, "diagnostico": {}, "prod_dia": tabla, "prod_vaca": tabla,
                   "solidos": tabla, "grupos": tabla},
            f"{TAMBO}:tablero_comida": {"comida": {"retraso": 15}},
            SEMANA: {"visitas": tabla, "ident": tabla},
            f"{TAMBO}:salud_rcs_grupo": {"columns": ["altas_ultimo", "cronicas"], "rows": [[90, 30]]},
            f"{TAMBO}:laser:1565": {"entregas": [{"ufc": 50, "fecha_entrega": "19/11/2026 10:00"}]},
            f"{TAMBO}:__kpis__": {"fecha_dato": DIA},
            f"{TAMBO}:rutina:{DIA}": {"columns": ["score"], "rows": [[80]]},
            f"{TAMBO}:identificacion:{DIA}:{DIA}": {DIA: 98.0},
            f"{TAMBO}:__tablero_abiertos__": {"dias_abiertos": 120.0, "detalle": "4000 lactancias"},
            f"{TAMBO}:__tablero_mortandad__": {"mortandad": 8.0, "detalle": "116 de 1452 partos"},
        }
        for clave, valor in guardado.items():
            app._cache[clave] = (time.time() - hace_s, valor)

    def al_dia(self, clave, ttl=60):
        return app._cache_get(clave, allow_stale=True, ttl=ttl)[1]


class TableroEnPantalla(TableroBase):
    """Lo vencido se muestra con la hora en que se calculó (no como «recién») y se manda a calcular aparte."""

    def setUp(self):
        super().setUp()
        # La UFC sale solo si el tambo tiene cuenta de La Serenísima (el corredor seguro borra las `LASER_*`).
        entorno = mock.patch.dict(os.environ, {"LASER_USUARIO": "prueba", "LASER_PASSWORD": "prueba"})
        entorno.start()
        self.addCleanup(entorno.stop)
        self.calentados = []
        self.parchar(app, "_calentar_tablero", lambda tambo, faltan: self.calentados.append(set(faltan)))
        self.parchar(app, "_ultimo_dia_datos", lambda tambo, herd=None, **opciones: ANCLA)
        for nombre in ("_tablero_dias_abiertos", "_tablero_mortandad_terneros"):
            self.parchar(app, nombre, mock.MagicMock(side_effect=AssertionError("la pantalla no puede esperar este cálculo")))

    def tarjetas(self):
        return {t["clave"]: t for t in self.pedir(f"/api/tablero?tambo={TAMBO}")["tarjetas"]}

    def test_cada_fuente_vencida_se_muestra_con_su_hora_y_se_manda_a_calcular(self):
        self.sembrar(hace_s=TRES_DIAS)
        antes = datetime.datetime.now() - datetime.timedelta(seconds=TRES_DIAS - 60)
        tarjetas = self.tarjetas()
        for fuente, (_, claves) in FUENTES.items():
            for clave in sorted(claves):
                with self.subTest(fuente=fuente, tarjeta=clave):
                    t = tarjetas[clave]
                    self.assertIsNotNone(t["valor"], "mientras se recalcula se muestra lo último")
                    self.assertTrue(t["viejo"], "tiene que decir que es un dato viejo")
                    self.assertLess(datetime.datetime.fromisoformat(t["leido"]), antes, "la hora es la del cálculo")
                    self.assertIn(clave, self.calentados[0])
        self.assertEqual(len(self.calentados), 1)

    def test_al_dia_no_se_manda_nada_a_calcular(self):
        self.sembrar()
        tarjetas = self.tarjetas()
        self.assertEqual([c for c in sorted(TODAS) if tarjetas[c]["viejo"] or tarjetas[c]["valor"] is None], [])
        self.assertEqual(self.calentados, [])

    def test_la_tarjeta_de_leche_dice_las_vacas_y_lo_de_cada_una(self):
        """Las mismas tres cifras que da el mixer, para compararlas de un vistazo; con coma decimal y punto de miles."""
        self.sembrar()
        t = self.tarjetas()["conversion_leche"]
        self.assertEqual(t["valor"], 1.953)
        self.assertEqual(t["detalle"], "1.743 vacas · 36,9 kg de leche y 18,9 kg de MS por vaca")

    def test_la_tarjeta_de_energia_sin_lactosa_medida_lo_dice(self):
        """Sin lactosa medida el número no es «con lactosa»: el detalle lo dice (el análisis de mentira trae 0 %)."""
        self.sembrar()
        self.assertIn("sin lactosa medida (se supone 4,61 %)", self.tarjetas()["conversion_lce"]["detalle"])

    def test_la_tarjeta_de_energia_con_lactosa_parcial_usa_coma_decimal(self):
        self.parchar(app.alimentacion, "analizar", lambda *a, **k: {
            "economia": {"costo_por_litro": 100.0, "pct_litros_libres": 40.0},
            "resumen": {"conversion_tambo": 0.14, "conversion_lce_tambo": 1.65, "pct_lactosa_medida": 93.4}})
        self.sembrar()
        detalle = self.tarjetas()["conversion_lce"]["detalle"]
        self.assertIn("lactosa medida en el 93,4 % de la leche", detalle)
        self.assertNotIn("93.4", detalle)

    def test_vence_segun_el_plazo_de_cada_fuente(self):
        self.sembrar(hace_s=20 * 60)                 # 20 min: vencen las de 10 y 15 min, no las de media hora
        tarjetas = self.tarjetas()
        viejas = {c for c in TODAS if tarjetas[c]["viejo"]}
        de_media_hora = {"costo_litro", "litros_libres_pct", "conversion", "conversion_lce", "conversion_leche",
                         "dias_abiertos", "mortandad_terneros"}
        self.assertEqual(viejas, TODAS - de_media_hora)

    def test_la_hora_que_queda_guardada_es_la_del_calculo(self):
        self.sembrar(hace_s=TRES_DIAS)
        antes = datetime.datetime.now() - datetime.timedelta(seconds=TRES_DIAS - 60)
        self.tarjetas()
        leido = app.tablero.lecturas_de(TAMBO)["dias_abiertos"]["leido"]
        self.assertLess(datetime.datetime.fromisoformat(leido), antes)

    def test_una_tarjeta_apagada_no_se_recalcula(self):
        app.tablero.guardar(TAMBO, {"dias_abiertos": {"activo": False}})
        self.sembrar(hace_s=TRES_DIAS)
        self.tarjetas()
        self.assertNotIn("dias_abiertos", self.calentados[0])
        self.assertIn("mortandad_terneros", self.calentados[0])

    def test_con_la_base_caida_se_muestra_lo_ultimo_y_no_se_manda_nada(self):
        self.caida = "No hay conexión con el servidor de la base."
        self.sembrar(hace_s=TRES_DIAS)
        tarjetas = self.tarjetas()
        self.assertEqual((tarjetas["dias_abiertos"]["valor"], tarjetas["dias_abiertos"]["viejo"]), (120.0, True))
        self.assertEqual(self.calentados, [])


class TableroCalcula(TableroBase):
    """Lo que se manda a calcular se calcula de verdad: lo vencido o lo que falta, y solo de las tarjetas pedidas."""

    def setUp(self):
        super().setUp()
        self.hechas = []
        sala = app.salas.de(TAMBO)
        self.parchar(app.conciliacion, "sql_dias_animaldaily", lambda herd=None, dias=30: "DIAS")
        self.parchar(app.salud, "sql_rcs_por_grupo", lambda grupos: "RCS")
        self.parchar(sala, "sql_grupos", lambda: "GRUPOS")
        self.parchar(sala, "sql_rutina", lambda fecha: f"RUTINA {fecha}")
        self.parchar(sala, "sql_rendimiento", lambda desde, hasta: f"RENDIMIENTO {desde} {hasta}")
        self.parchar(sala, "sql_identificacion", lambda desde, hasta: f"IDENTIFICACION {desde} {hasta}")
        self.parchar(app, "_calcular_kpis", self.kpis)
        self.parchar(app, "_tablero_dias_abiertos", self.hacer("días abiertos", {"dias_abiertos": 130.0}))
        self.parchar(app, "_tablero_mortandad_terneros", self.hacer("mortandad", {"mortandad": 7.0}))
        self.parchar(app, "_calentar_alimentacion", lambda tambo, herd: self.hechas.append("alimentación"))
        self.parchar(app, "_laser_traer", self.hacer("ufc", {"entregas": []}))
        self.parchar(app.alimentacion_dia, "desde_el_proveedor", self.hacer("comida", {"comida": {"retraso": 5}}))
        self.parchar(app.proveedores, "de", lambda tambo: object())
        entorno = mock.patch.dict(os.environ, {"LASER_USUARIO": "prueba", "LASER_PASSWORD": "prueba"})
        entorno.start()
        self.addCleanup(entorno.stop)
        self.base.side_effect = self.consultar
        self.assertEqual(app._ultimo_dia_datos(TAMBO, HERD), ANCLA)

    def consultar(self, sql, **opciones):
        self.hechas.append(sql)
        if sql == "DIAS":
            return {"columns": ["fecha", "animales"], "rows": [[DIA, 1500]]}
        return {"columns": ["fecha"], "rows": []}

    def hacer(self, nombre, resultado):
        def traer(*a, **k):
            self.hechas.append(nombre)
            return resultado
        return traer

    def kpis(self, tambo):
        self.hechas.append("kpis")
        app._cache_set(app._clave(tambo, "__kpis__"), {"fecha_dato": DIA})
        return {"fecha_dato": DIA}

    def envejecer(self):
        for clave, (momento, valor) in list(app._cache.items()):
            app._cache[clave] = (momento - TRES_DIAS, valor)

    def esperado(self):
        semana = (ANCLA - datetime.timedelta(days=6)).isoformat()
        return sorted(["DIAS", "RCS", "alimentación", "comida", "días abiertos", f"IDENTIFICACION {DIA} {DIA}",
                       f"IDENTIFICACION {semana} {DIA}", "kpis", "mortandad", f"RENDIMIENTO {semana} {DIA}",
                       f"RUTINA {DIA}", "ufc"])

    def test_todo_lo_vencido_se_vuelve_a_calcular(self):
        self.sembrar()
        self.envejecer()
        self.hechas.clear()
        app._poner_al_dia(TAMBO, TODAS)
        self.assertEqual(sorted(self.hechas), self.esperado())
        for fuente, (clave, _) in FUENTES.items():
            if fuente != "alimentación":             # su cálculo está reemplazado: lo cubre `test_alimentacion_…`
                with self.subTest(fuente=fuente):
                    self.assertTrue(self.al_dia(clave))

    def test_con_todo_al_dia_no_se_consulta_nada(self):
        self.sembrar()
        self.hechas.clear()
        app._poner_al_dia(TAMBO, TODAS)
        self.assertEqual(self.hechas, [])

    def test_solo_lo_de_las_tarjetas_pedidas(self):
        self.sembrar(hace_s=TRES_DIAS)
        self.hechas.clear()
        app._poner_al_dia(TAMBO, {"dias_abiertos", "rcs_cronicas"})
        self.assertEqual(sorted(self.hechas), ["RCS", "días abiertos"])

    def test_una_fuente_que_falla_conserva_lo_anterior_y_no_frena_a_las_demas(self):
        self.parchar(app, "_tablero_dias_abiertos", mock.MagicMock(side_effect=RuntimeError("sin memoria")))
        self.sembrar(hace_s=TRES_DIAS)
        self.hechas.clear()
        app._poner_al_dia(TAMBO, {"dias_abiertos", "mortandad_terneros"})
        self.assertIn("mortandad", self.hechas)
        valor, al_dia = app._cache_get(f"{TAMBO}:__tablero_abiertos__", allow_stale=True, ttl=60)
        self.assertEqual((valor["dias_abiertos"], al_dia), (120.0, False))

    def test_lo_que_falla_dos_veces_seguidas_espera_antes_de_volver_a_probar(self):
        # El modo televisor pide el Tablero cada 30 s: una consulta que siempre vence tendría la base ocupada.
        consulta = mock.MagicMock(side_effect=RuntimeError("se cortó por tiempo"))
        self.parchar(app, "_tablero_dias_abiertos", consulta)
        self.sembrar(hace_s=TRES_DIAS)
        for _ in range(4):
            app._poner_al_dia(TAMBO, {"dias_abiertos"})
        self.assertEqual(consulta.call_count, 2, "un reintento, y después espera")
        self.parchar(app, "ESPERA_TRAS_FALLO_S", 0)                # pasó el rato
        app._poner_al_dia(TAMBO, {"dias_abiertos"})
        self.assertEqual(consulta.call_count, 3)

    def test_un_acierto_borra_los_fallos_anteriores(self):
        mal = RuntimeError("sin memoria")
        consulta = mock.MagicMock(side_effect=[mal, {"dias_abiertos": 130.0}, mal, mal])
        self.parchar(app, "_tablero_dias_abiertos", consulta)
        self.sembrar(hace_s=TRES_DIAS)
        app._poner_al_dia(TAMBO, {"dias_abiertos"})
        app._poner_al_dia(TAMBO, {"dias_abiertos"})
        self.envejecer()
        app._poner_al_dia(TAMBO, {"dias_abiertos"})
        app._poner_al_dia(TAMBO, {"dias_abiertos"})
        self.assertEqual(consulta.call_count, 4)

    def test_el_resumen_que_se_manda_solo_prueba_igual(self):
        consulta = mock.MagicMock(side_effect=RuntimeError("sin memoria"))
        self.parchar(app, "_tablero_dias_abiertos", consulta)
        self.sembrar(hace_s=TRES_DIAS)
        for _ in range(3):
            app._poner_al_dia(TAMBO, {"dias_abiertos"})
        app._valores_tablero(TAMBO, al_dia={"dias_abiertos"})
        self.assertEqual(consulta.call_count, 3)

    def test_sin_usuario_de_la_usina_no_se_la_consulta(self):
        self.sembrar(hace_s=TRES_DIAS)
        self.hechas.clear()
        del os.environ["LASER_USUARIO"]              # `mock.patch.dict` del setUp lo repone
        app._poner_al_dia(TAMBO, {"ufc"})
        self.assertEqual(self.hechas, [])

    def test_sin_base_solo_se_calcula_lo_que_no_la_necesita(self):
        self.sembrar(hace_s=TRES_DIAS)
        self.hechas.clear()
        self.caida = "sin conexión"
        app._poner_al_dia(TAMBO, TODAS)
        self.assertEqual(sorted(self.hechas), ["comida", "ufc"])

    def test_lo_que_falta_se_calcula_en_segundo_plano_como_antes(self):
        hilos = []

        class Hilo:
            def __init__(self, target=None, args=(), daemon=None):
                self.target, self.args = target, args

            def start(self):
                hilos.append(self)

        self.parchar(app.threading, "Thread", Hilo)
        self.parchar(app, "_calentando_tablero", set())
        app._calentar_tablero(TAMBO, {"dias_abiertos"})
        app._calentar_tablero(TAMBO, {"dias_abiertos"})
        self.assertEqual(len(hilos), 1, "una sola vez mientras está en marcha")
        self.assertNotIn("días abiertos", self.hechas, "no se espera en el pedido de la pantalla")
        hilos[0].target(*hilos[0].args)
        self.assertIn("días abiertos", self.hechas)
        self.assertEqual(app._calentando_tablero, set())


class AlimentacionDelTablero(TableroBase):
    """Si el recálculo falla (el mixer no responde) no puede reemplazar los últimos números buenos por un error."""

    def setUp(self):
        super().setUp()
        self.base.side_effect = RuntimeError("el mixer no responde")

    def test_un_fallo_conserva_lo_ultimo_bueno(self):
        self.sembrar(hace_s=TRES_DIAS)
        app._calentar_alimentacion(TAMBO, HERD)
        valor, al_dia = app._cache_get(ALIM, allow_stale=True, ttl=60)
        self.assertNotIn("error", valor)
        self.assertFalse(al_dia)

    def test_si_sigue_fallando_no_se_reintenta_sin_parar(self):
        self.sembrar(hace_s=TRES_DIAS)
        for _ in range(4):
            app._poner_al_dia(TAMBO, {"costo_litro"})
        self.assertEqual(self.base.call_count, 2)

    def test_sin_nada_bueno_deja_el_error_para_mostrarlo(self):
        for anterior in (None, {"error": "uno de antes"}):
            with self.subTest(anterior=anterior):
                app._cache.clear()
                if anterior:
                    app._cache[ALIM] = (time.time() - TRES_DIAS, anterior)
                app._calentar_alimentacion(TAMBO, HERD)
                self.assertIn("el mixer no responde", app._cache_get(ALIM, allow_stale=True)[0]["error"])


class ResumenDelTablero(TableroBase):
    """El resumen de las horas fijas corre solo: calcula lo vencido antes de mandar. «Probar» no espera, pero lo dice."""

    def setUp(self):
        super().setUp()
        self.calculos = []
        self.parchar(app, "_ultimo_dia_datos", lambda tambo, herd=None, **opciones: ANCLA)
        self.parchar(app, "_lineas_alertas_puntuales", lambda *a, **k: [])
        self.parchar(app, "_lineas_vigilante_retenidos", lambda *a, **k: [])
        self.parchar(app.config_alertas, "checklist_resumen_activo", lambda: False)
        self.parchar(app, "_tablero_dias_abiertos", self.dias_abiertos)
        self.parchar(app, "_tablero_mortandad_terneros",
                     lambda tambo, herd: self.calculos.append("mortandad") or {"mortandad": 7.0})
        app.tablero.guardar(TAMBO, {"dias_abiertos": {"incluir_resumen": True}})
        self.sembrar(hace_s=TRES_DIAS)
        self.falla = None

    def dias_abiertos(self, tambo, herd):
        self.calculos.append("días abiertos")
        if self.falla:
            raise RuntimeError(self.falla)
        return {"dias_abiertos": 130.0}

    def linea(self, registrar):
        texto, _ = app._construir_mensaje_alertas(TAMBO, registrar=registrar)
        return next(x for x in texto.splitlines() if "Días abiertos" in x)

    def test_el_de_las_horas_fijas_calcula_antes_de_mandar(self):
        linea = self.linea(registrar=True)
        self.assertIn("130", linea)
        self.assertNotIn("dato viejo", linea)
        self.assertEqual(self.calculos, ["días abiertos"], "solo lo que va en el resumen")

    def test_si_no_puede_calcular_manda_lo_ultimo_diciendo_que_es_viejo(self):
        self.falla = "sin memoria"
        linea = self.linea(registrar=True)
        self.assertIn("120", linea)
        self.assertIn("dato viejo", linea)

    def test_probar_el_ciclo_no_espera_y_dice_que_es_viejo(self):
        linea = self.linea(registrar=False)
        self.assertIn("120", linea)
        self.assertIn("dato viejo", linea)
        self.assertEqual(self.calculos, [])

    def test_probar_el_resumen_dice_que_es_viejo(self):
        enviados = []
        self.parchar(app, "_enviar_resumen_a_canales_activos", lambda texto, html: enviados.append(texto))
        r = self.cliente.post("/api/tablero/config/probar_resumen", json={"tambo": TAMBO})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        self.assertIn("dato viejo", enviados[0])


class AnclaDelTablero(Base):
    """El último día con datos avanza (se cargó un backup nuevo): quedaba el primero que vio, hasta reiniciar."""

    def setUp(self):
        super().setUp()
        self.ultimo = DIA
        self.parchar(app.conciliacion, "sql_dias_animaldaily", lambda herd=None, dias=30: f"DIAS {herd}")
        self.base.side_effect = lambda sql, **k: {"columns": ["fecha", "animales"], "rows": [[self.ultimo, 1500]]}
        self.hilos = []
        hilos = self.hilos

        class Hilo:
            def __init__(self, target=None, args=(), daemon=None):
                self.target, self.args = target, args

            def start(self):
                hilos.append(self)

        self.parchar(app.threading, "Thread", Hilo)

    def pedir_ancla(self, **opciones):
        return app._ultimo_dia_datos(TAMBO, 1, **opciones).isoformat()

    def envejecer(self):
        for clave, (momento, valor) in list(app._cache.items()):
            app._cache[clave] = (momento - TRES_DIAS, valor)

    def test_vencido_se_sirve_y_se_vuelve_a_consultar_aparte(self):
        self.assertEqual(self.pedir_ancla(), DIA)
        self.ultimo = "2026-11-25"
        self.envejecer()
        self.assertEqual(self.pedir_ancla(), DIA, "la pantalla no espera")
        self.assertEqual(len(self.hilos), 1)
        self.hilos[0].target(*self.hilos[0].args)
        self.assertEqual(self.pedir_ancla(), "2026-11-25")

    def test_para_lo_que_corre_solo_se_consulta_en_el_momento(self):
        self.pedir_ancla()
        self.ultimo = "2026-11-25"
        self.envejecer()
        self.assertEqual(self.pedir_ancla(al_dia=True), "2026-11-25")

    def test_si_falla_queda_el_anterior(self):
        self.pedir_ancla()
        self.envejecer()
        self.base.side_effect = RuntimeError("sin base")
        self.assertEqual(self.pedir_ancla(al_dia=True), DIA)

    def test_si_falla_sin_nada_guardado_no_se_queda_con_hoy(self):
        responder = self.base.side_effect
        self.base.side_effect = RuntimeError("sin base")
        self.assertEqual(self.pedir_ancla(), datetime.date.today().isoformat())
        self.base.side_effect = responder
        self.assertEqual(self.pedir_ancla(), DIA)

    def test_si_otro_hilo_la_esta_consultando_no_se_conforma_con_hoy(self):
        app._refreshing.add(app._clave(TAMBO, "__ultimo_dia_datos__:1"))     # en cola detrás de una consulta pesada
        self.assertEqual(self.pedir_ancla(), DIA)

    def test_cada_rebano_tiene_el_suyo(self):
        self.pedir_ancla()
        self.ultimo = "2026-11-25"
        self.assertEqual(app._ultimo_dia_datos(TAMBO, 6).isoformat(), "2026-11-25")
        self.assertEqual(self.pedir_ancla(), DIA)

    def test_sin_base_no_se_consulta(self):
        self.pedir_ancla()
        self.envejecer()
        self.base.reset_mock()
        self.assertEqual(self.pedir_ancla(consultar=False), DIA)
        self.base.assert_not_called()
        self.assertEqual(self.hilos, [])


# --- Pantallas de conversión (Alimentación) ------------------------------------------------------------------------


class PantallaDeConversion(Base):
    """«Eficiencia de conversión» y «Litros libres»: lo calculado quedaba fijo, errores incluidos, hasta reiniciar."""

    RUTA = f"/api/alimentacion/conversion?tambo={TAMBO}"
    CLAVE = ALIM

    def setUp(self):
        super().setUp()
        self.parchar(app.threading.Thread, "start", lambda hilo: hilo.run())      # lo «de fondo», en el acto
        self.lectura = 0                         # cambia en cada cálculo: así se ve cuál se está mostrando
        self.rota = None                         # con un texto, la base falla con ese mensaje

        def base(sql, **kwargs):
            if self.rota:
                raise RuntimeError(self.rota)
            self.lectura += 1
            return {"columns": ["n"], "rows": [[self.lectura]]}

        self.base.side_effect = base
        # La conversión también pide las entregas de la usina: nunca la de verdad.
        self.parchar(app, "_laser_traer", lambda cx: {"entregas": [], "actual": [], "anterior": []})
        self.parchar(app.conciliacion, "lote_de_grupo", lambda tambo: {1: 1})
        self.parchar(app.conciliacion, "grupos_de", lambda data: [])
        self.parchar(app.conciliacion, "ultimo_dia_completo", lambda data: {"fecha": DIA})
        self.parchar(app.proveedores, "de", lambda tambo: mock.Mock(consumos=lambda desde, hasta: []))
        self.parchar(app.alimentacion, "ms_por_lote_dia", lambda consumos: ({}, {}))
        self.parchar(app, "_precios_del_tambo", lambda tambo: {})
        self.parchar(app.precios_alimentos, "resumen", lambda *a, **k: {})
        self.parchar(app.alimentacion, "analizar", lambda prod_dia, *a, **k: {"marca": prod_dia["rows"][0][0]})
        self.parchar(app.conversion_historica, "armar", lambda prod_dia, *a, **k: {"marca": prod_dia["rows"][0][0]})
        self.parchar(app.conversion_historica, "lactancia", lambda *a: {})
        self.parchar(app.conversion_historica, "RANGO_MAX_DIAS", 100_000)       # la clave no depende del día de hoy

    def abrir(self, estado=200):
        r = self.cliente.get(self.RUTA)
        self.assertEqual(r.status_code, estado, r.get_data(as_text=True)[:300])
        return r.get_json()

    def envejecer(self):
        momento, valor = app._cache[self.CLAVE]
        app._cache[self.CLAVE] = (momento - TRES_DIAS, valor)

    def test_la_primera_vez_calcula_y_despues_lo_muestra(self):
        self.assertTrue(self.abrir(202)["calentando"])
        d = self.abrir()
        self.assertGreater(d["marca"], 0)
        self.assertNotIn("vencido", d)

    def test_al_dia_no_se_vuelve_a_calcular(self):
        self.abrir(202)
        antes, consultas = self.abrir(), self.base.call_count
        self.assertEqual(self.abrir(), antes)
        self.assertEqual(self.base.call_count, consultas)

    def test_lo_vencido_se_muestra_con_su_hora_y_se_calcula_de_nuevo(self):
        self.abrir(202)
        vieja = self.abrir()["marca"]
        self.envejecer()
        limite = datetime.datetime.now() - datetime.timedelta(seconds=TRES_DIAS - 60)
        d = self.abrir()
        self.assertEqual((d["marca"], d["vencido"], d["recalculando"]), (vieja, True, True))
        self.assertLess(datetime.datetime.fromisoformat(d["leido"]), limite, "la hora es la del cálculo")
        d = self.abrir()
        self.assertGreater(d["marca"], vieja)
        self.assertNotIn("vencido", d)

    def test_si_el_recalculo_falla_queda_lo_ultimo_y_deja_de_insistir(self):
        self.abrir(202)
        vieja = self.abrir()["marca"]
        self.envejecer()
        self.rota = "el mixer no responde"
        self.base.reset_mock()
        respuestas = [self.abrir() for _ in range(4)]
        self.assertEqual([d["marca"] for d in respuestas], [vieja] * 4)
        self.assertEqual([d["recalculando"] for d in respuestas], [True, True, False, False])
        self.assertEqual(self.base.call_count, 2)

    def test_un_error_no_queda_fijo(self):
        self.rota = "el mixer no responde"
        self.abrir(202)
        self.rota = None
        self.abrir(202)                        # estaba guardado el error: se vuelve a probar
        self.assertGreater(self.abrir()["marca"], 0)

    def test_si_sigue_fallando_muestra_el_error_y_despues_vuelve_a_probar(self):
        self.rota = "el mixer no responde"
        self.abrir(202)
        self.abrir(202)
        for _ in range(3):
            self.assertIn("el mixer no responde", self.abrir(502)["error"])
        self.assertEqual(self.base.call_count, 2)
        self.rota = None
        clave = self.CLAVE
        veces, ultimo = app._fallos[clave]
        app._fallos[clave] = (veces, ultimo - app.ESPERA_TRAS_FALLO_S - 1)     # ya pasó la espera
        self.abrir(202)
        self.assertGreater(self.abrir()["marca"], 0)


class PantallaDeConversionHistorica(PantallaDeConversion):
    """«Conversión histórica»: el mismo problema en la pestaña hermana."""

    RUTA = f"/api/alimentacion/conversion-historica?tambo={TAMBO}"
    CLAVE = f"{TAMBO}:alim_conv_hist:{HERD}:{app.conversion_historica.INICIO_ALIMENTACION}"


if __name__ == "__main__":
    unittest.main()
