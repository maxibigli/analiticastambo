# -*- coding: utf-8 -*-
"""El panel de la sala convencional (`/api/sala/panel`): lo que trae, lo que pasa si algo falla y quién lo puede ver.

Sin red ni base de DelPro: las consultas las contesta una base de mentira con datos inventados, los usuarios van en una
carpeta temporal y `app` se importa sin arrancar sus hilos (en la PC de desarrollo el tambo por defecto es producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_sala_panel_api -v
"""
import datetime
import os
import re
import tempfile
import threading
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import auth
import calificacion
import sala_convencional
import salas
import tambos
import unidades
import unidades_config
from tests.test_sala_convencional_sql import columnas_de_la_consulta
from tests.test_unidades import sala_pareja

TAMBO = "lamartina_local"
AHORA = datetime.datetime.now().replace(microsecond=0)
TURNO = AHORA - datetime.timedelta(minutes=35)          # el que se está ordeñando
ANTERIOR = TURNO - datetime.timedelta(days=1)
COLUMNAS_TURNO = columnas_de_la_consulta(sala_convencional.sql_sala_turno(), "ventana w")
COLUMNAS_MARCAS = columnas_de_la_consulta(sala_convencional.sql_sala_marcas(), "BasicAnimal b")


def ordenos(inicio, primer_rp=100):
    """Un turno de 40 ordeños, uno cada 40 s, en dos lados de 4 puestos. El 6.º entra sin identificar y el 8.º tarda 15
    minutos."""
    filas = []
    for i in range(40):
        coloc = inicio + datetime.timedelta(seconds=40 * i)
        fin = coloc + datetime.timedelta(seconds=900 if i == 7 else 300)
        lado = 1 + (i // 4) % 2
        rp = 0 if i == 5 else primer_rp + i
        datos = {"puesto": i % 4 + 1 + (lado - 1) * 4, "rp": rp, "grupo": 10 if rp else None, "lado": lado,
                 "hora_id": coloc.isoformat(), "hora_coloc": coloc.isoformat(), "hora_fin": fin.isoformat(),
                 "fin_real": fin.isoformat(), "sin_id": 0 if rp else 1, "bloque": 1 + i // 4, "animal": rp or 1,
                 "kg": 12.0, "esperada_kg": 12.0, "retirada_forzada": 0, "recolocaciones": 0, "deslizamientos": 0,
                 "bloqueos": 0, "patadas": 0, "f0_15": 0.5, "f15_30": 1.5, "registro": int(coloc.timestamp())}
        filas.append([datos[c] for c in COLUMNAS_TURNO])
    return filas


def falla_el_puesto_3(datos, vaca, puesto, vez):
    datos["dia"] = 12 + vez % 2                 # los dos últimos de las dos semanas que se leen
    if puesto == 3:
        datos["bloqueos"] = 1


def no_ordenar(rp):
    datos = {c: None for c in COLUMNAS_MARCAS}
    datos.update(animal=rp, rp=rp, grupo=10, no_ordenar=1, descartar=0, retiro_activo=0)
    return [datos[c] for c in COLUMNAS_MARCAS]


class BaseDeMentira:
    def __init__(self):
        self.fallan, self.pedidos, self.turno = set(), [], None

    def que_es(self, sql: str) -> str:
        sala = salas.de(TAMBO)
        conocidas = {sala_convencional.sql_sala_turno(): "turno", sala_convencional.sql_sala_marcas(): "marcas",
                     app._SQL["rutina_grupos_nombres"]: "nombres", sala.sql_grupos(): "grupos",
                     sala.sql_ordenos_por_dia(): "ordenos_dia", sala_convencional.sql_sala_vivo(TAMBO): "vivo",
                     sala_convencional.sql_sala_sesion(): "sesion", sala_convencional.sql_sala_incidencias(): "incidencias"}
        if sql in conocidas:
            return conocidas[sql]
        if re.search(r"DATEDIFF\(day, '\d{4}-\d{2}-\d{2}'", sql):
            return "unidades"
        raise AssertionError(f"Consulta no esperada: {sql[:200]}")

    def __call__(self, sql, *a, tambo=None, max_rows=None, **k):
        que = self.que_es(sql)
        self.pedidos.append(que)
        if que in self.fallan:
            raise RuntimeError(f"se cortó la lectura de {que}")
        momento = AHORA.strftime("%Y-%m-%d %H:%M:%S")
        filas = {"turno": (COLUMNAS_TURNO, self.turno or ordenos(ANTERIOR) + ordenos(TURNO)),
                 "marcas": (COLUMNAS_MARCAS, [no_ordenar(103)]),
                 "nombres": (["grupo", "nombre"], [[10, "Rodeo 2"]]),
                 "grupos": (["grupo", "vacas"], [[10, 200]]),
                 "ordenos_dia": (["ordenos"], [[3]]),
                 "vivo": (["momento_ordeno", "lado", "puesto", "posicion", "rp", "grupo"],
                          [[momento, 1, 1, 1, 101, 10], [momento, 1, 2, 2, 0, None]]),
                 "incidencias": (["lado", "puesto", *sala_convencional.INC_COLS], [])}
        if que == "unidades":
            columnas, rows = list(unidades.COLUMNAS), sala_pareja(range(1, 9), regla=falla_el_puesto_3)
        else:
            columnas, rows = filas[que]
        return {"columns": list(columnas), "rows": rows, "truncated": False}


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.base = BaseDeMentira()
        for parche in (mock.patch.object(auth, "_RUTA_USUARIOS", os.path.join(carpeta.name, "usuarios.json")),
                       mock.patch.object(unidades_config, "RUTA", os.path.join(carpeta.name, "unidades_config.json")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(app.db, "run_query", self.base),
                       mock.patch.object(app, "_identificacion_pct_de", lambda *a: None),
                       mock.patch.object(app, "_umbral_prep_guardado", lambda tambo: None),
                       mock.patch.object(calificacion, "pesos_guardados", lambda tambo: None),
                       mock.patch.object(tambos, "tipo_sala", lambda tambo: "convencional"),
                       mock.patch.object(sala_convencional, "configuracion",
                                         lambda tambo: {"lados": 2, "puestos_por_lado": 4, "ventana_vivo_min": 15}),
                       mock.patch.object(threading.Thread, "start", lambda hilo: hilo.run()),  # el «segundo plano», ya
                       mock.patch.dict(app._cache, clear=True),
                       mock.patch.dict(app._errores_unidades, clear=True),
                       mock.patch.dict(app._fallos, clear=True)):
            parche.start()
            self.addCleanup(parche.stop)
        auth._intentos_fallidos.clear()
        for usuario, rol in (("jefe", "admin"), ("tambero", "operario"), ("peon", "checklist"), ("pared", "revision")):
            auth.crear_o_actualizar(usuario, f"clave-del-{usuario}", rol)

    def entrar(self, usuario="tambero"):
        c = app.app.test_client()
        c.post("/login", data={"usuario": usuario, "password": f"clave-del-{usuario}"})
        return c

    def pedir(self, cliente):
        return cliente.get("/api/sala/panel", query_string={"tambo": TAMBO})

    def calentado(self, cliente=None):
        """El primer pedido dispara la lectura del turno; las unidades recién se piden cuando se sabe de qué día es."""
        cliente = cliente or self.entrar()
        self.pedir(cliente)
        self.pedir(cliente)
        r = self.pedir(cliente)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()


class OrdenDelTurno(Base):
    def test_queda_por_hora_y_en_el_empate_por_numero_de_registro(self):
        # La consulta no ordena (ver `sql_sala_turno`) y el puntaje de la rutina cambia según cómo queden los empates:
        # así sale igual que en la pantalla «Rutina», y no baila entre un refresco y otro.
        hora, registro = COLUMNAS_TURNO.index("hora_id"), COLUMNAS_TURNO.index("registro")
        filas = ordenos(TURNO)
        filas[3][hora] = filas[2][hora]                    # dos que entraron en el mismo segundo
        self.base.turno = filas[::-1]
        self.assertEqual([f[registro] for f in rutas.sala_en_vivo._traer_turno_sala(TAMBO)["rows"]], [f[registro] for f in filas])


class Panel(Base):
    def test_frio_dice_que_esta_calculando(self):
        r = self.pedir(self.entrar())
        self.assertEqual(r.status_code, 202)
        self.assertTrue(r.get_json()["calentando"])

    def test_trae_el_avance_las_sin_identificar_las_lerdas_y_las_marcas(self):
        d = self.calentado()
        self.assertEqual((d["turno"]["ordenos"], d["turno"]["vacas"]), (40, 40))
        self.assertEqual((d["en_vivo"], d["ordenando"]), (True, True))
        ultima = (TURNO + datetime.timedelta(seconds=40 * 39)).strftime("%Y-%m-%d %H:%M:%S")
        self.assertEqual(d["momento"], ultima)
        self.assertEqual(d["anterior"]["vacas"], 40)
        self.assertEqual([(r["nombre"], r["hechas"]) for r in d["rodeos"]], [("Rodeo 2", 39)])
        self.assertEqual(d["sin_identificar"]["cantidad"], 1)
        self.assertEqual([x["rp"] for x in d["lerdas"]["lista"]], [107])
        marcada = d["restricciones"]["no_ordenar"][0]
        self.assertEqual((marcada["rp"], marcada["paso"]["lado"], marcada["paso"]["puesto"]), (103, 1, 4))
        self.assertEqual(d["avisos"], [])

    def test_las_unidades_a_mirar_y_el_puntaje_de_la_rutina(self):
        d = self.calentado()
        peor = d["unidades"]["lista"][0]
        self.assertEqual((peor["unidad"], peor["marcar"]), (3, [3]))
        self.assertIn("Bloqueos", peor["motivos"][0])
        self.assertFalse(d["unidades_calculando"])
        self.assertIsInstance(d["rutina"]["score"], int)

    def test_dentro_del_plazo_no_vuelve_a_la_base(self):
        c = self.entrar()
        self.calentado(c)
        antes = len(self.base.pedidos)
        self.pedir(c)
        self.assertEqual(len(self.base.pedidos), antes)


class Fallas(Base):
    def test_sin_las_marcas_sale_el_resto_y_lo_avisa(self):
        self.base.fallan = {"marcas"}
        d = self.calentado()
        self.assertNotIn("restricciones", d)
        self.assertTrue(any("no ordeñar" in a for a in d["avisos"]), d["avisos"])
        self.assertEqual(d["turno"]["ordenos"], 40)

    def test_sin_las_unidades_sale_el_resto_y_lo_avisa(self):
        self.base.fallan = {"unidades"}
        d = self.calentado()
        self.assertIsNone(d["unidades"])
        self.assertTrue(any("unidades" in a for a in d["avisos"]), d["avisos"])
        self.assertEqual(d["sin_identificar"]["cantidad"], 1)

    def test_si_no_se_puede_leer_el_turno_lo_dice(self):
        self.base.fallan = {"turno"}
        c = self.entrar()
        self.pedir(c)
        r = self.pedir(c)
        self.assertEqual(r.status_code, 502)
        self.assertIn("se cortó la lectura", r.get_json()["error"])

    def test_si_falla_la_actualizacion_queda_lo_ultimo_leido_y_dice_de_cuando_es(self):
        c = self.entrar()
        self.calentado(c)
        self.base.fallan = {"turno"}
        with mock.patch.object(rutas.sala_en_vivo, "SALA_TURNO_TTL_S", 0):
            self.pedir(c)
            d = self.pedir(c).get_json()
        self.assertEqual(d["turno"]["ordenos"], 40)
        self.assertTrue(any("se leyó el" in a for a in d["avisos"]), d["avisos"])


class LaGrilla(Base):
    """`/api/sala`, la sala dibujada: el nombre del rodeo para la tarjeta y la ficha, y la tablet siempre en vivo."""

    def grilla(self, cliente, **extra):
        parametros = {"tambo": TAMBO, **extra}
        cliente.get("/api/sala", query_string=parametros)
        r = cliente.get("/api/sala", query_string=parametros)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def test_cada_vaca_lleva_el_nombre_de_su_rodeo(self):
        d = self.grilla(self.entrar(), modo="vivo")
        i, j = d["columns"].index("rp"), d["columns"].index("grupo_nombre")
        self.assertEqual({f[i]: f[j] for f in d["rows"]}, {101: "Rodeo 2", 0: None})

    def test_la_tablet_ve_siempre_la_sala_en_vivo(self):
        """El «último ordeño» completo es una consulta pesada: una tablet no la dispara."""
        d = self.grilla(self.entrar("pared"))
        self.assertEqual(d["modo"], "vivo")
        self.assertNotIn("sesion", self.base.pedidos)


class LecturaVieja(Base):
    """Una pantalla recién prendida recibe al instante lo guardado, que puede ser de hace horas: la respuesta lo dice (como
    en la rotativa), así la tablet no lo muestra como de ahora y vuelve a preguntar enseguida."""

    def envejecer(self, minutos):
        for clave, (cuando, valor) in list(app._cache.items()):
            app._cache[clave] = (cuando - 60 * minutos, valor)

    def test_el_panel_dice_de_cuando_es(self):
        c = self.entrar()
        self.assertNotIn("vencido", self.calentado(c))
        self.envejecer(10)
        with mock.patch.object(rutas.sala_en_vivo, "_leer_en_segundo_plano", lambda *a: None):   # la base todavía no contestó
            d = self.pedir(c).get_json()
        self.assertTrue(d["vencido"])
        leido = datetime.datetime.fromisoformat(d["leido"])
        self.assertAlmostEqual((datetime.datetime.now() - leido).total_seconds(), 600, delta=30)

    def test_la_sala_dice_de_cuando_es(self):
        c = self.entrar("pared")
        c.get("/api/sala", query_string={"tambo": TAMBO})
        self.assertNotIn("vencido", c.get("/api/sala", query_string={"tambo": TAMBO}).get_json())
        self.envejecer(10)
        with mock.patch.object(rutas.sala_en_vivo, "_refresh_sala_async", lambda *a, **k: None):
            d = c.get("/api/sala", query_string={"tambo": TAMBO}).get_json()
        self.assertTrue(d["vencido"])
        self.assertIn("leido", d)

    def test_unos_segundos_de_atraso_no_cuentan(self):
        c = self.entrar()
        self.calentado(c)
        self.envejecer(2)
        with mock.patch.object(rutas.sala_en_vivo, "_leer_en_segundo_plano", lambda *a: None):
            self.assertNotIn("vencido", self.pedir(c).get_json())


class Quien(Base):
    def test_administrador_operario_y_tablet_pueden_el_del_checklist_no(self):
        for usuario, esperado in (("jefe", 202), ("tambero", 202), ("pared", 202), ("peon", 403)):
            app._cache.clear()
            self.assertEqual(self.pedir(self.entrar(usuario)).status_code, esperado, usuario)

    def test_en_una_rotativa_no_aplica(self):
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "rotativa"):
            r = self.pedir(self.entrar())
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.get_json()["no_aplica"])


if __name__ == "__main__":
    unittest.main()
