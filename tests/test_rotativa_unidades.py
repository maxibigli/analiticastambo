# -*- coding: utf-8 -*-
"""Las unidades de ordeño en la rotativa: el pedido que usan la tablet y «Ordeño en vivo» (`/api/rotativa/unidades`) y la
lectura de la base de a un día (las dos semanas de la rotativa en una sola consulta tardaban 131 s en la copia local; de a un
día, alrededor de 1 s cada una).

Pedido del martes 08/12/2026: «ahora deberiamos poner lo mismo en la sala rotativa con respecto a falla de unidades y formato
mas grafico».

Sin red ni base de DelPro: las consultas las contesta una base de mentira que sabe de fechas, los usuarios van en una carpeta
temporal y `app` se importa sin arrancar sus hilos (en la PC de desarrollo el tambo por defecto es producción).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_unidades -v
"""
import datetime
import os
import re
import tempfile
import threading
import time
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app
    import rutas

import dia_tambo  # noqa: E402
import auth
import tambos
import unidades
import unidades_config
from tests.test_unidades import sala_pareja

TAMBO = "ponderosa_local"
ULTIMO = datetime.date(2026, 12, 6)                  # el día de la última visita
DOS_DIAS = {ULTIMO, ULTIMO - datetime.timedelta(days=1)}
PEDIDO = re.compile(r"DATEDIFF\(day, '(\d{4}-\d{2}-\d{2})'.*?DATEADD\(day, 1, '(\d{4}-\d{2}-\d{2})'\)", re.S)


def un_dia(fecha):
    """Un día de una rueda de 80 puestos con las 10 primeras unidades en uso: la 3 se bloquea los dos últimos días."""
    def regla(datos, vaca, puesto, vez):
        if puesto == 3 and fecha in DOS_DIAS:
            datos["bloqueos"] = 1

    return sala_pareja(range(1, 11), vacas=30, veces=1, regla=regla)


class BaseDeMentira:
    """Contesta `sql_unidades` con los ordeños de las fechas pedidas (`dia` contado desde la primera de ellas)."""

    def __init__(self):
        self.pedidos, self.falla, self.cortados = [], None, set()

    def __call__(self, sql, *a, tambo=None, max_rows=None, **k):
        pedido = PEDIDO.search(dia_tambo.traducir(sql, 0))
        if not pedido:
            raise AssertionError(f"Consulta no esperada: {sql[:120]}")
        desde, hasta = (datetime.date.fromisoformat(t) for t in pedido.groups())
        self.pedidos.append((tambo, desde, hasta))
        if self.falla and desde <= self.falla <= hasta:
            raise RuntimeError("se cortó la lectura")
        filas, columna = [], unidades.COLUMNAS.index("dia")
        for n in range((hasta - desde).days + 1):
            for fila in un_dia(desde + datetime.timedelta(days=n)):
                fila[columna] = n
                filas.append(fila)
        return {"columns": list(unidades.COLUMNAS), "rows": filas,
                "truncated": any(desde <= d <= hasta for d in self.cortados)}


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.base = BaseDeMentira()
        self.refrescos = []                           # lo que se mandó a recalcular del ordeño en vivo
        for parche in (mock.patch.object(auth, "_RUTA_USUARIOS", os.path.join(carpeta.name, "usuarios.json")),
                       mock.patch.object(unidades_config, "RUTA", os.path.join(carpeta.name, "unidades_config.json")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(app, "_refresh_async", lambda tambo, consulta, *a: self.refrescos.append(consulta)),
                       mock.patch.object(app.db, "run_query", self.base),
                       mock.patch.object(app, "UNIDADES_PAUSA_ENTRE_DIAS_S", 0),
                       mock.patch.object(tambos, "tipo_sala", lambda tambo: "rotativa"),
                       mock.patch.object(threading.Thread, "start", lambda hilo: hilo.run()),  # el «segundo plano», ya
                       mock.patch.dict(app._cache, clear=True),
                       mock.patch.dict(app._errores_unidades, clear=True),
                       mock.patch.dict(app._fallos, clear=True)):
            parche.start()
            self.addCleanup(parche.stop)
        auth._intentos_fallidos.clear()
        for usuario, rol in (("jefe", "admin"), ("tambero", "operario"), ("peon", "checklist"), ("pared", "revision")):
            auth.crear_o_actualizar(usuario, f"clave-del-{usuario}", rol)

    def ordeno_en_vivo(self, momento=f"{ULTIMO} 22:40:00", consulta="ordeno_vivo", hace_s=0):
        """Lo que la app ya tiene guardado del ordeño en vivo: de ahí sale hasta qué día se analizan las unidades."""
        filas = [[momento, 7, 4521]] if momento else []
        app._cache[app._clave(TAMBO, consulta)] = (time.time() - hace_s,
                                                   {"columns": ["momento_ordeno", "posicion", "rp"], "rows": filas})

    def entrar(self, usuario="tambero"):
        c = app.app.test_client()
        c.post("/login", data={"usuario": usuario, "password": f"clave-del-{usuario}"})
        return c

    def pedir(self, cliente=None):
        return (cliente or self.entrar()).get("/api/rotativa/unidades", query_string={"tambo": TAMBO})

    def calentado(self, cliente=None):
        """El primer pedido dispara la lectura (acá corre en el acto); el segundo ya la trae."""
        cliente = cliente or self.entrar()
        self.pedir(cliente)
        r = self.pedir(cliente)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()


class ElPedido(Base):
    def test_las_unidades_a_mirar_con_los_dos_ultimos_dias(self):
        self.ordeno_en_vivo()
        d = self.calentado()
        self.assertEqual([u["unidad"] for u in d["unidades"]["lista"]], [3])
        peor = d["unidades"]["lista"][0]
        self.assertEqual((peor["puestos"], peor["marcar"]), ([3], [3]))
        self.assertEqual(peor["perdidas"][0]["nombre"], "Bloqueos")
        self.assertEqual(d["unidades"]["texto"], "sáb 05/12 y dom 06/12")
        self.assertFalse(d["unidades_calculando"])
        self.assertIsNone(d["problema_config"])
        # Las 70 que no tuvieron ordeños se avisan en la pestaña «Unidades»; acá solo van las que hay que mirar.
        self.assertEqual(d["avisos"], [])

    def test_lee_las_dos_semanas_de_a_un_dia(self):
        self.ordeno_en_vivo()
        self.calentado()
        self.assertEqual([(t, d1, d2) for t, d1, d2 in self.base.pedidos],
                         [(TAMBO, ULTIMO - datetime.timedelta(days=n), ULTIMO - datetime.timedelta(days=n))
                          for n in range(13, -1, -1)])

    def test_dentro_del_plazo_no_vuelve_a_la_base(self):
        self.ordeno_en_vivo()
        c = self.entrar()
        self.calentado(c)
        antes = len(self.base.pedidos)
        self.pedir(c)
        self.assertEqual(len(self.base.pedidos), antes)

    def test_sirve_la_sesion_si_no_hay_vivo(self):
        self.ordeno_en_vivo(consulta="ordeno")
        self.assertEqual([u["unidad"] for u in self.calentado()["unidades"]["lista"]], [3])

    def test_sin_el_ordeno_en_vivo_todavia_lo_pide_y_dice_que_calcula(self):
        d = self.pedir().get_json()
        self.assertEqual((d["unidades"], d["unidades_calculando"]), (None, True))
        self.assertEqual(self.refrescos, ["ordeno_vivo"])
        self.assertEqual(self.base.pedidos, [])

    def test_con_el_vivo_atrasado_lo_vuelve_a_pedir_y_usa_lo_que_hay(self):
        self.ordeno_en_vivo(hace_s=300)
        d = self.calentado()
        self.assertIn("ordeno_vivo", self.refrescos)
        self.assertEqual([u["unidad"] for u in d["unidades"]["lista"]], [3])

    def test_sin_ninguna_visita_lo_dice_y_no_queda_calculando(self):
        self.ordeno_en_vivo(momento=None)
        d = self.pedir().get_json()
        self.assertEqual((d["unidades"], d["unidades_calculando"]), (None, False))
        self.assertTrue(any("ordeños" in a for a in d["avisos"]), d["avisos"])
        self.assertEqual(self.base.pedidos, [])

    def test_si_falla_la_lectura_lo_dice_y_no_queda_calculando(self):
        self.ordeno_en_vivo()
        self.base.falla = ULTIMO - datetime.timedelta(days=6)
        d = self.calentado()
        self.assertEqual((d["unidades"], d["unidades_calculando"]), (None, False))
        self.assertTrue(any("No se pudieron leer las unidades" in a for a in d["avisos"]), d["avisos"])
        self.assertEqual(len(self.base.pedidos), 8 * 2)            # corta en el día que falla (dos intentos)

    def test_un_dia_con_demasiadas_filas_se_avisa(self):
        self.ordeno_en_vivo()
        self.base.cortados = {ULTIMO - datetime.timedelta(days=3)}
        d = self.calentado()
        self.assertTrue(any("demasiadas" in a for a in d["avisos"]), d["avisos"])
        self.assertEqual([u["unidad"] for u in d["unidades"]["lista"]], [3])

    def guardar(self, cliente, cambios):
        r = cliente.post(f"/api/rutina/unidades/config?tambo={TAMBO}", json={"cambios": cambios})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def test_usa_los_pesos_que_se_cargaron_para_la_sala(self):
        self.ordeno_en_vivo()
        c = self.entrar("jefe")
        self.assertEqual(self.calentado(c)["unidades"]["lista"][0]["unidad"], 3)
        # Sin que los bloqueos resten puntos sigue en la lista: pasa en más ordeños que su límite de falla crítica.
        self.guardar(c, {"pesos": {"bloqueos": 0}})
        (queda,) = self.pedir(c).get_json()["unidades"]["lista"]
        self.assertEqual((queda["unidad"], queda["critica"], queda["puntaje"]), (3, True, 100))
        # Sin el límite tampoco: ya no hay por qué listarla.
        self.guardar(c, {"limites": {"bloqueos": 0}})
        self.assertEqual(self.pedir(c).get_json()["unidades"]["lista"], [])

    def test_con_que_se_arma_la_lista_lo_dice_y_sale_de_la_configuracion(self):
        self.ordeno_en_vivo()
        c = self.entrar("jefe")
        d = self.calentado(c)["unidades"]
        (u,) = d["lista"]
        self.assertEqual((u["unidad"], u["critica"], u["perdidas"][0]["limite_texto"]), (3, True, "6 %"))
        self.assertIn("bloqueos en más del 6 %", d["criterios"])
        # 100 % no es MÁS que 100 %: deja de ser crítica, pero sigue por los puntos que pierde.
        self.guardar(c, {"limites": {"bloqueos": 100}})
        (u,) = self.pedir(c).get_json()["unidades"]["lista"]
        self.assertEqual((u["unidad"], u["critica"]), (3, False))
        # Y con el corte en 0 los puntos no listan a nadie.
        self.guardar(c, {"puntaje_corte": 0})
        self.assertEqual(self.pedir(c).get_json()["unidades"]["lista"], [])

    def test_cuantos_dias_se_miran_se_elige_en_la_configuracion_sin_volver_a_la_base(self):
        self.ordeno_en_vivo()
        c = self.entrar("jefe")
        self.calentado(c)
        antes = len(self.base.pedidos)
        self.guardar(c, {"dias_vivo": 4})
        d = self.pedir(c).get_json()["unidades"]
        self.assertEqual(d["texto"], "jue 03/12 al dom 06/12")
        self.assertEqual([u["unidad"] for u in d["lista"]], [3])
        self.assertEqual(len(self.base.pedidos), antes)

    def test_los_dias_que_se_pueden_elegir_entran_en_lo_que_se_lee(self):
        self.assertLessEqual(unidades.DIAS_VIVO_RANGO[1], app.UNIDADES_VENTANA_MIN)

    def test_comparte_lo_leido_con_la_pestania_unidades(self):
        self.ordeno_en_vivo()
        c = self.entrar("jefe")
        self.calentado(c)
        antes = len(self.base.pedidos)
        with mock.patch.object(rutas.rutina, "_ultimo_dia_devolucion", lambda tambo: ULTIMO):
            r = c.get("/api/rutina/unidades", query_string={"tambo": TAMBO})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(len(self.base.pedidos), antes)


class Quien(Base):
    def test_administrador_operario_y_tablet_pueden_el_del_checklist_no(self):
        for usuario, esperado in (("jefe", 200), ("tambero", 200), ("pared", 200), ("peon", 403)):
            app._cache.clear()
            self.ordeno_en_vivo()
            self.assertEqual(self.pedir(self.entrar(usuario)).status_code, esperado, usuario)

    def test_en_una_convencional_no_aplica(self):
        with mock.patch.object(tambos, "tipo_sala", lambda tambo: "convencional"):
            r = self.pedir()
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.get_json()["no_aplica"])


if __name__ == "__main__":
    unittest.main()
