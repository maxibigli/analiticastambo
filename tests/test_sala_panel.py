# -*- coding: utf-8 -*-
"""El panel en vivo de la sala convencional: cómo va el turno. Datos inventados."""
import datetime
import unittest

import sala_panel

COLUMNAS = ["puesto", "rp", "grupo", "hora_id", "hora_coloc", "hora_fin", "lado", "animal", "kg", "esperada_kg"]
NOMBRES = {10: "Rodeo 2", 11: "Rodeo 10", 12: "Rodeo 1"}

# jue 03/12/2026 22:00 es el turno que se mira; el comparable es el del mié 02/12 a las 22:00.
HOY = datetime.datetime(2026, 12, 3, 22, 0)
AYER = HOY - datetime.timedelta(days=1)


def fila(inicio, minutos=0.0, lado=1, puesto=1, rp=100, animal=None, grupo=10, dur=300, kg=12.0, esperada=12.0,
         sin_fin=False):
    coloc = inicio + datetime.timedelta(minutes=minutos)
    fin = None if sin_fin else coloc + datetime.timedelta(seconds=dur)
    if animal is None:
        animal = 1 if rp == 0 else rp          # el comodín es UN animal
    return [puesto, rp, grupo if rp else None, coloc.isoformat(), coloc.isoformat(),
            fin.isoformat() if fin else None, lado, animal, kg, esperada]


def analizar(filas, **kw):
    kw.setdefault("max_sesiones", 3)
    kw.setdefault("nombres", NOMBRES)
    return sala_panel.analizar(COLUMNAS, filas, **kw)


def tanda(inicio, cantidad, desde_rp=100, paso_min=0.5, **kw):
    return [fila(inicio, minutos=i * paso_min, puesto=i % 30 + 1, rp=desde_rp + i, **kw) for i in range(cantidad)]


class TestFechas(unittest.TestCase):
    def test_dice_el_dia_y_la_fecha_nunca_hoy_ni_ayer(self):
        self.assertEqual(sala_panel.texto_fecha_hora(HOY), "jue 03/12 a las 22:00")
        self.assertEqual(sala_panel.texto_fecha("2026-12-09"), "mié 09/12")
        self.assertIsNone(sala_panel.texto_fecha(None))


class TestTurnos(unittest.TestCase):
    def test_el_turno_que_se_mira_es_el_ultimo(self):
        r = analizar(tanda(AYER, 20) + tanda(HOY, 12, desde_rp=500))
        self.assertEqual(r["turno"]["ordenos"], 12)
        self.assertEqual(r["turno"]["texto"], "jue 03/12 a las 22:00")
        self.assertEqual(r["turno"]["dia"], "2026-12-03")

    def test_una_pausa_larga_no_parte_el_ordeno_cuando_ya_hay_tres_en_el_dia(self):
        dia = datetime.datetime(2026, 12, 3, 1, 0)
        filas = (tanda(dia, 10) + tanda(dia + datetime.timedelta(hours=7), 10, desde_rp=200)
                 + tanda(dia + datetime.timedelta(hours=15), 10, desde_rp=300)
                 # 100 minutos después del último: sin el tope sería un cuarto turno
                 + tanda(dia + datetime.timedelta(hours=16, minutes=45), 5, desde_rp=400))
        r = analizar(filas)
        self.assertEqual(r["turno"]["ordenos"], 15)

    def test_sin_filas_no_hay_turno(self):
        self.assertIsNone(analizar([])["turno"])

    def test_las_filas_pueden_venir_en_cualquier_orden(self):
        # La consulta del turno no le pide a SQL que ordene (ver `sala_convencional.sql_sala_turno`).
        filas = tanda(AYER, 40) + tanda(HOY, 25, desde_rp=300) + [fila(HOY, minutos=4, rp=0)]
        self.assertEqual(analizar(filas[1::2][::-1] + filas[::2][::-1]), analizar(filas))


class TestAvance(unittest.TestCase):
    def test_cuenta_vacas_distintas_y_cada_ordeno_sin_identificar(self):
        filas = [fila(HOY, rp=100), fila(HOY, minutos=1, rp=101),
                 fila(HOY, minutos=20, rp=100),                    # la misma vaca otra vez
                 fila(HOY, minutos=2, rp=0), fila(HOY, minutos=3, rp=0)]
        t = analizar(filas)["turno"]
        self.assertEqual((t["ordenos"], t["vacas"]), (5, 4))
        self.assertEqual(t["kg"], 60.0)

    def test_el_porcentaje_de_lo_esperado_no_incluye_a_las_sin_identificar(self):
        filas = [fila(HOY, rp=100, kg=9.0, esperada=10.0), fila(HOY, minutos=1, rp=101, kg=10.0, esperada=10.0),
                 fila(HOY, minutos=2, rp=0, kg=2.0, esperada=15.0),
                 fila(HOY, minutos=3, rp=102, kg=8.0, esperada=None)]
        self.assertEqual(analizar(filas)["turno"]["pct_esperado"], 95)

    def test_las_vacas_por_hora_aparecen_recien_a_los_veinte_minutos(self):
        self.assertIsNone(analizar(tanda(HOY, 20))["turno"]["vacas_por_hora"])          # ~15 minutos
        t = analizar(tanda(HOY, 60))["turno"]                                          # 29,5 + 5 = 34,5 minutos
        self.assertEqual(t["vacas_por_hora"], 104)
        self.assertEqual(t["duracion_min"], 34)

    def test_se_compara_con_el_turno_del_mismo_horario_del_dia_anterior(self):
        otro_horario = HOY - datetime.timedelta(hours=16)             # el de las 06:00: no es comparable
        filas = tanda(AYER, 40) + tanda(otro_horario, 10, desde_rp=200) + tanda(HOY, 21, desde_rp=300)
        a = analizar(filas)["anterior"]
        self.assertEqual(a["texto"], "mié 02/12 a las 22:00")
        self.assertEqual(a["vacas"], 40)
        # A esta altura (el turno lleva 10 + 5 = 15 min) el anterior había terminado las que entraron hasta el minuto 10.
        self.assertEqual(a["a_esta_altura"], 21)

    def test_sin_un_turno_de_ese_horario_no_compara(self):
        filas = tanda(HOY - datetime.timedelta(hours=8), 10) + tanda(HOY, 10, desde_rp=200)
        self.assertIsNone(analizar(filas)["anterior"])


class TestRodeos(unittest.TestCase):
    def test_cuenta_por_rodeo_y_contra_el_turno_anterior_en_orden_natural(self):
        filas = (tanda(AYER, 8, grupo=10) + tanda(AYER + datetime.timedelta(minutes=5), 6, desde_rp=200, grupo=11)
                 + tanda(HOY, 5, desde_rp=300, grupo=11) + tanda(HOY, 3, desde_rp=400, grupo=12)
                 + [fila(HOY, rp=0), fila(HOY, rp=999, grupo=None)])
        r = analizar(filas)["rodeos"]
        self.assertEqual([(x["nombre"], x["hechas"], x["anterior"]) for x in r],
                         [("Rodeo 1", 3, 0), ("Rodeo 2", 0, 8), ("Rodeo 10", 5, 6)])

    def test_sin_turno_comparable_el_anterior_queda_vacio(self):
        r = analizar(tanda(HOY, 5))["rodeos"]
        self.assertEqual(r[0]["anterior"], None)


class TestSinIdentificar(unittest.TestCase):
    def test_cuantas_en_que_lado_y_las_ultimas_primero(self):
        filas = tanda(HOY, 18) + [fila(HOY, minutos=9, lado=1, puesto=17, rp=0, kg=4.9),
                                  fila(HOY, minutos=12, lado=2, puesto=40, rp=0)]
        s = analizar(filas)["sin_identificar"]
        self.assertEqual((s["cantidad"], s["pct"], s["lados"]), (2, 10.0, {"1": 1, "2": 1}))
        self.assertEqual(s["lista"][0], {"hora": "22:12", "lado": 2, "puesto": 40, "kg": 12.0})
        self.assertEqual(s["lista"][1]["puesto"], 17)

    def test_la_lista_se_corta_pero_la_cuenta_no(self):
        filas = [fila(HOY, minutos=i, rp=0, puesto=i + 1) for i in range(30)]
        s = analizar(filas)["sin_identificar"]
        self.assertEqual((s["cantidad"], len(s["lista"])), (30, sala_panel.MAX_LISTA))


class TestLerdas(unittest.TestCase):
    def test_mas_de_una_vez_y_media_lo_normal_de_este_turno(self):
        filas = tanda(HOY, 20, dur=300) + [
            fila(HOY, minutos=11, puesto=5, lado=2, rp=700, dur=451),       # 1,5 × 300 = 450: pasa
            fila(HOY, minutos=12, puesto=6, rp=701, dur=900),
            fila(HOY, minutos=13, puesto=7, rp=702, dur=450)]               # justo en el límite: no
        r = analizar(filas)["lerdas"]
        self.assertIsNone(r["motivo"])
        self.assertEqual((r["mediana_seg"], r["umbral_seg"], r["cantidad"]), (300, 450, 2))
        self.assertEqual([x["rp"] for x in r["lista"]], [701, 700])
        self.assertEqual(r["lista"][0]["veces"], 3.0)
        self.assertEqual(r["lista"][1], {"rp": 700, "lado": 2, "puesto": 5, "seg": 451, "veces": 1.5, "kg": 12.0,
                                         "hora": "22:11", "rodeo": "Rodeo 2"})

    def test_con_pocos_ordenos_todavia_no_opina(self):
        r = analizar(tanda(HOY, 4))["lerdas"]
        self.assertIsNone(r["cantidad"])
        self.assertIn("pocos ordeños", r["motivo"])

    def test_si_faltan_muchas_horas_de_retiro_lo_dice_en_vez_de_opinar(self):
        filas = tanda(HOY, 20) + [fila(HOY, minutos=i, rp=800 + i, sin_fin=True) for i in range(10)]
        r = analizar(filas)["lerdas"]
        self.assertIsNone(r["cantidad"])
        self.assertIn("67 %", r["motivo"])

    def test_el_fin_real_manda_sobre_el_que_usa_rutina(self):
        # La consulta del turno trae las dos horas: el relleno de 480 s que cuenta «Rutina» no hace lerda a nadie.
        filas = [f + [f[5]] for f in tanda(HOY, 20, dur=300)]
        relleno = fila(HOY, minutos=11, rp=700, dur=480)
        filas.append(relleno + [None])
        r = sala_panel.analizar(COLUMNAS + ["fin_real"], filas, max_sesiones=3, nombres=NOMBRES)
        self.assertEqual((r["lerdas"]["cantidad"], r["lerdas"]["lista"]), (0, []))


MARCAS = ["animal", "rp", "grupo", "no_ordenar", "no_ordenar_hasta", "descartar", "descartar_hasta", "retiro_activo",
          "aviso_accion", "aviso_diag", "aviso_trat", "aviso_fin_retiro"]


def marca(animal, rp=None, grupo=10, **kw):
    base = {"animal": animal, "rp": rp or animal, "grupo": grupo, "no_ordenar": 0, "no_ordenar_hasta": None,
            "descartar": 0, "descartar_hasta": None, "retiro_activo": 0, "aviso_accion": None, "aviso_diag": None,
            "aviso_trat": None, "aviso_fin_retiro": None}
    base.update(kw)
    return [base[c] for c in MARCAS]


class TestRestricciones(unittest.TestCase):
    def analizar(self, marcas, filas=None):
        filas = filas if filas is not None else tanda(HOY, 5)
        return analizar(filas, marcas={"columns": MARCAS, "rows": marcas}, grupos_ordene=[10, 11])["restricciones"]

    def test_la_que_no_se_puede_ordenar_y_paso_igual_va_primero_y_con_su_puesto(self):
        r = self.analizar([marca(900, no_ordenar=1, no_ordenar_hasta="2026-12-09", aviso_diag="Mastitis"),
                           marca(102, no_ordenar=1)])
        self.assertEqual([x["rp"] for x in r["no_ordenar"]], [102, 900])
        self.assertEqual(r["no_ordenar"][0]["paso"], {"lado": 1, "puesto": 3, "hora": "22:01"})
        self.assertEqual((r["no_ordenar"][1]["paso"], r["no_ordenar"][1]["hasta"], r["no_ordenar"][1]["motivo"]),
                         (None, "mié 09/12", "Mastitis"))

    def test_leche_aparte_por_la_marca_de_delpro_o_por_el_retiro_vigente(self):
        r = self.analizar([marca(101, descartar=1, descartar_hasta="2026-12-05"),
                           marca(103, retiro_activo=1, aviso_accion="Revisar", aviso_fin_retiro="2026-12-07",
                                 aviso_trat="Cefalexina")])
        # La que acaba de pasar va primero.
        self.assertEqual([(x["rp"], x["hasta"]) for x in r["descartar"]], [(103, "lun 07/12"), (101, "sáb 05/12")])
        self.assertEqual(r["descartar"][0]["motivo"], "Cefalexina")

    def test_tratar_y_liberar(self):
        r = self.analizar([marca(101, aviso_accion="Tratar", aviso_diag="Pietín", aviso_trat="Antibiótico"),
                           marca(104, aviso_accion="Liberar")])
        self.assertEqual([(x["rp"], x["motivo"]) for x in r["tratar"]], [(101, "Pietín | Antibiótico")])
        self.assertEqual([x["rp"] for x in r["liberar"]], [104])
        self.assertEqual(r["descartar"], [])

    def test_no_trae_vacas_secas_ni_de_otro_tambo_que_no_pasan_por_la_sala(self):
        r = self.analizar([marca(950, grupo=99, no_ordenar=1),          # un corral que no se ordeña
                           marca(102, grupo=99, no_ordenar=1)])         # mal ubicada, pero hoy pasó por la sala
        self.assertEqual([x["rp"] for x in r["no_ordenar"]], [102])

    def test_sin_marcas_no_hay_seccion(self):
        self.assertNotIn("restricciones", analizar(tanda(HOY, 5)))


class TestUnidades(unittest.TestCase):
    ANALISIS = {
        "factores": [{"clave": "bloqueos", "nombre": "Bloqueos", "medidas": ["bloqueos"]},
                     {"clave": "flujo", "nombre": "Flujo y leche", "medidas": ["bajo_arranque", "leche"]}],
        "medidas": {"bloqueos": {"nombre": "Bloqueos", "unidad": "%"},
                    "bajo_arranque": {"nombre": "Tiempo con flujo bajo", "unidad": "%"},
                    "leche": {"nombre": "Leche", "unidad": "%"}},
        "unidades": [
            {"unidad": 21, "puestos": [21, 51], "puntaje": 62, "ordenos": 180, "donde": {"bloqueos": "ambos",
             "flujo": [51]}, "perdidas": [
                {"factor": "bloqueos", "puntos": 30, "medida": "bloqueos", "obs": 78.4, "esp": 2.13},
                {"factor": "flujo", "puntos": 8, "medida": "bajo_arranque", "obs": 14.0, "esp": 6.0}]},
            {"unidad": 6, "puestos": [6, 36], "puntaje": 91, "ordenos": 170, "donde": {"flujo": "repartido"},
             "perdidas": [{"factor": "flujo", "puntos": 9, "medida": "leche", "obs": 88.0, "esp": 100.0}]},
            {"unidad": 1, "puestos": [1, 31], "puntaje": 100, "ordenos": 200, "donde": {}, "perdidas": []},
            {"unidad": 2, "puestos": [2, 32], "puntaje": None, "ordenos": 10, "donde": {}, "perdidas": []},
        ],
        "problema_sala": None,
    }

    def test_las_que_perdieron_puntos_con_el_motivo_como_lo_dice_la_pestana_unidades(self):
        r = sala_panel.unidades_a_mirar(self.ANALISIS)
        self.assertEqual([u["unidad"] for u in r["lista"]], [21, 6])
        self.assertEqual([u["critica"] for u in r["lista"]], [False, False])
        self.assertEqual(r["lista"][0]["motivos"], [
            "Bloqueos −30 · 78 % (se esperaba 2,1 %) · en los dos puestos",
            "Flujo y leche −8 · tiempo con flujo bajo 14 % (se esperaba 6 %) · solo el puesto 51"])
        self.assertEqual(r["lista"][1]["motivos"],
                         ["Flujo y leche −9 · 88 % de lo previsto (se esperaba 100 %) · repartido entre los dos"])

    def test_cada_perdida_va_ademas_por_separado_para_dibujarla(self):
        perdidas = sala_panel.unidades_a_mirar(self.ANALISIS)["lista"][0]["perdidas"]
        self.assertEqual(perdidas, [
            {"medida": "bloqueos", "nombre": "Bloqueos", "puntos": 30, "obs": 78.4, "esp": 2.13, "obs_texto": "78 %",
             "esp_texto": "2,1 %", "lugar": "en los dos puestos"},
            {"medida": "bajo_arranque", "nombre": "Tiempo con flujo bajo", "puntos": 8, "obs": 14.0, "esp": 6.0,
             "obs_texto": "14 %", "esp_texto": "6 %", "lugar": "solo el puesto 51"}])

    def test_se_dibuja_todo_lo_que_resto_aunque_el_motivo_escrito_nombre_solo_dos(self):
        # El puntaje es 100 menos todo lo perdido: con dos barras solas no cerraría.
        tres = [{"factor": "bloqueos", "puntos": p, "medida": "bloqueos", "obs": 50.0, "esp": 2.0} for p in (20, 10, 5)]
        analisis = {**self.ANALISIS, "unidades": [
            {"unidad": 9, "puestos": [9, 39], "puntaje": 65, "ordenos": 180, "donde": {}, "perdidas": tres}]}
        u = sala_panel.unidades_a_mirar(analisis)["lista"][0]
        self.assertEqual([x["puntos"] for x in u["perdidas"]], [20, 10, 5])
        self.assertEqual(len(u["motivos"]), 2)
        self.assertEqual(u["perdidas"][0]["lugar"], "")

    def test_marca_en_la_sala_los_puestos_donde_se_ve_la_falla(self):
        r = sala_panel.unidades_a_mirar(self.ANALISIS)
        self.assertEqual(r["lista"][0]["marcar"], [21, 51])      # los bloqueos se ven en los dos
        self.assertEqual(r["lista"][1]["marcar"], [6, 36])

    def test_la_falla_de_un_solo_lado_marca_ese_puesto(self):
        analisis = {**self.ANALISIS, "unidades": [
            {"unidad": 21, "puestos": [21, 51], "puntaje": 92, "ordenos": 180, "donde": {"flujo": [51]},
             "perdidas": [{"factor": "flujo", "puntos": 8, "medida": "bajo_arranque", "obs": 14.0, "esp": 6.0}]}]}
        self.assertEqual(sala_panel.unidades_a_mirar(analisis)["lista"][0]["marcar"], [51])

    def test_estan_todas_por_muchas_que_sean(self):
        perdida = {"factor": "bloqueos", "puntos": 5, "medida": "bloqueos", "obs": 5.0, "esp": 2.0}
        analisis = {**self.ANALISIS, "unidades": [
            {"unidad": n, "puestos": [n], "puntaje": 95, "ordenos": 180, "donde": {}, "perdidas": [perdida]}
            for n in range(1, 81)]}
        r = sala_panel.unidades_a_mirar(analisis)
        self.assertEqual([u["unidad"] for u in r["lista"]], list(range(1, 81)))
        self.assertNotIn("otras", r)

    def test_el_corte_de_puntaje_deja_afuera_las_que_perdieron_poco(self):
        r = sala_panel.unidades_a_mirar(self.ANALISIS, {"limites": {}, "puntaje_corte": 80})
        self.assertEqual([u["unidad"] for u in r["lista"]], [21])
        self.assertEqual(sala_panel.unidades_a_mirar(self.ANALISIS, {"limites": {}, "puntaje_corte": 0})["lista"], [])

    def test_con_que_se_arma_la_lista_dicho_para_la_pantalla(self):
        def dicho(**criterios):
            return sala_panel.unidades_a_mirar(self.ANALISIS, criterios or None)["criterios"]

        limites = {"deslizamientos": 15, "bloqueos": 6}
        criticas = "Críticas: deslizamientos en más del 15 % de los ordeños o bloqueos en más del 6 %."
        self.assertEqual(dicho(), f"{criticas} Además, las que pierden puntos.")
        self.assertEqual(dicho(limites=limites, puntaje_corte=80), f"{criticas} Además, las que tienen menos de 80 puntos.")
        self.assertEqual(dicho(limites=limites, puntaje_corte=0), criticas)
        self.assertEqual(dicho(limites={"bloqueos": 2.5, "deslizamientos": 0}, puntaje_corte=0),
                         "Críticas: bloqueos en más del 2,5 % de los ordeños.")
        self.assertEqual(dicho(limites={}, puntaje_corte=100), "Las que pierden puntos.")
        self.assertEqual(dicho(limites={}, puntaje_corte=0), "No hay ningún criterio de falla cargado.")


class TestUnidadesCriticas(unittest.TestCase):
    """Críticas: algo pasa en más ordeños que su límite (⚙ Configuración › Ordeño en vivo), reste o no puntos."""

    MEDIDAS = {"bloqueos": {"nombre": "Bloqueos", "unidad": "%"},
               "deslizamientos": {"nombre": "Deslizamientos", "unidad": "%"}}

    @staticmethod
    def unidad(numero, puntaje=100, perdidas=(), lados=(), puestos=None, **medidas):
        """Como la entrega `unidades.analizar`; cada medida es (datos que tiene, % de los ordeños en que pasó)."""
        return {"unidad": numero, "puestos": puestos or [numero], "puntaje": puntaje, "ordenos": 100, "donde": {},
                "perdidas": list(perdidas), "lados": list(lados),
                "medidas": {m: {"n": n, "obs": obs, "esp": 2.0} for m, (n, obs) in medidas.items()}}

    def lista(self, *filas, criterios=None):
        analisis = {"factores": [{"clave": "bloqueos", "nombre": "Bloqueos", "medidas": ["bloqueos"]}],
                    "medidas": self.MEDIDAS, "unidades": list(filas), "problema_sala": None}
        return sala_panel.unidades_a_mirar(analisis, criterios)["lista"]

    def test_van_primero_la_que_mas_se_pasa_adelante_y_despues_las_que_perdieron_puntos(self):
        perdida = {"factor": "bloqueos", "puntos": 60, "medida": "bloqueos", "obs": 5.0, "esp": 2.0}
        r = self.lista(self.unidad(1, 40, [perdida], bloqueos=(100, 5.0)),
                       self.unidad(2, 60, bloqueos=(100, 8.0)),
                       self.unidad(3, None, deslizamientos=(100, 30.0)),
                       self.unidad(4, 100, bloqueos=(100, 1.0)))
        self.assertEqual([(u["unidad"], u["critica"]) for u in r], [(3, True), (2, True), (1, False)])

    def test_el_renglon_dice_el_limite_y_cuantos_puntos_resto(self):
        perdida = {"factor": "bloqueos", "puntos": 30, "medida": "bloqueos", "obs": 20.0, "esp": 2.0}
        (u,) = self.lista(self.unidad(7, 70, [perdida], bloqueos=(100, 20.0), deslizamientos=(100, 25.0)))
        self.assertEqual([(x["medida"], x["limite_texto"], x["puntos"]) for x in u["perdidas"]],
                         [("bloqueos", "6 %", 30), ("deslizamientos", "15 %", 0)])
        self.assertEqual(u["motivos"], ["Bloqueos 20 % (límite 6 %)", "Deslizamientos 25 % (límite 15 %)"])

    def test_con_pocos_datos_o_pocos_casos_o_justo_en_el_limite_no_es_critica(self):
        self.assertEqual(self.lista(self.unidad(1, bloqueos=(19, 50.0)),        # pocos ordeños
                                    self.unidad(2, bloqueos=(20, 10.0)),        # dos casos
                                    self.unidad(3, bloqueos=(100, 6.0))), [])   # no es MÁS que 6 %
        self.assertEqual([u["unidad"] for u in self.lista(self.unidad(3, bloqueos=(100, 7.0)))], [3])

    def test_con_el_limite_en_cero_esa_medida_no_se_mira(self):
        self.assertEqual(self.lista(self.unidad(1, bloqueos=(100, 90.0)),
                                    criterios={"limites": {"bloqueos": 0}}), [])

    def test_en_la_espina_marca_el_puesto_que_se_pasa(self):
        lados = [{"puesto": p, "medidas": {"bloqueos": {"n": 100, "obs": obs}}} for p, obs in ((21, 20.0), (51, 2.0))]
        (u,) = self.lista(self.unidad(21, puestos=[21, 51], lados=lados, bloqueos=(200, 11.0)))
        self.assertEqual((u["marcar"], u["perdidas"][0]["lugar"]), ([21], "solo el puesto 21"))
        self.assertEqual(u["motivos"], ["Bloqueos 11 % (límite 6 %) · solo el puesto 21"])


class TestRutina(unittest.TestCase):
    ANALISIS = {"sesiones": [
        {"inicio": "2026-12-03T06:00:00", "score": 40, "detalle": [], "hallazgos": []},
        {"inicio": "2026-12-03T22:00:30", "score": 82, "mediana_ordeño_seg": 292,
         "detalle": [{"clave": "identificacion", "label": "Vacas identificadas", "valor": 81, "peso": 20, "info": "…"},
                     {"clave": "flujo", "label": "Estímulo", "valor": None, "peso": 10, "info": "…"},
                     {"clave": "paradas_rotativa", "label": "Enganche manual", "valor": 99, "peso": 0, "info": "…"}],
         "hallazgos": [{"texto": f"hallazgo {i}"} for i in range(8)], "visitas": [{}] * 500}]}

    def test_toma_la_sesion_del_turno_y_deja_solo_lo_que_puntua(self):
        r = sala_panel.resumen_rutina(self.ANALISIS, HOY)
        self.assertEqual(r["score"], 82)
        self.assertEqual(r["detalle"], [{"clave": "identificacion", "label": "Vacas identificadas", "valor": 81,
                                         "info": "…"}])
        self.assertEqual(r["hallazgos"], ["hallazgo 0", "hallazgo 1", "hallazgo 2", "hallazgo 3"])
        self.assertNotIn("visitas", r)

    def test_si_ninguna_sesion_es_la_del_turno_no_hay_resumen(self):
        self.assertIsNone(sala_panel.resumen_rutina(self.ANALISIS, HOY + datetime.timedelta(hours=8)))
        self.assertIsNone(sala_panel.resumen_rutina({"sesiones": []}, HOY))


if __name__ == "__main__":
    unittest.main()
