"""Cálculo de la «Devolución semanal» (devolucion.py), con ordeños inventados.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_devolucion -v

Semana usada: del lunes 23/11/2026 al domingo 29/11/2026.
"""
import datetime
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devolucion  # noqa: E402

LUNES = datetime.date(2026, 11, 23)


def hora(dia, h, m=0, s=0):
    """`dia` 0 = lunes 23/11."""
    return datetime.datetime(2026, 11, 23) + datetime.timedelta(days=dia, hours=h, minutes=m, seconds=s)


def fila(entrada, *, numero=1, lado=1, tanda=1, puesto=1, vuelta=None, sesion=None, prep=60, dur=300, con_id=True,
         pezonera=None, leche=None, fin=None, comodin=0, recoloc=0, desliz=0, patada=0, forzada=0):
    """Una fila como la de la consulta, en el orden de devolucion.COLUMNAS. En espina la leche arranca con la pezonera."""
    colocacion = pezonera if pezonera is not None else entrada + datetime.timedelta(seconds=prep)
    baja = leche if leche is not None else colocacion
    retiro = fin if fin is not None else baja + datetime.timedelta(seconds=dur)
    valores = {"hora": entrada, "hora_id": entrada if con_id else None, "hora_pezonera": colocacion,
               "hora_leche": baja, "hora_fin": retiro, "puesto": puesto, "lado": lado, "tanda": tanda,
               "vuelta": vuelta, "sesion_maquina": sesion, "numero": numero, "comodin": comodin,
               "recolocaciones": recoloc, "deslizamientos": desliz, "patadas": patada, "forzada": forzada}
    return [valores[c] for c in devolucion.COLUMNAS]


def visitas(*filas):
    return devolucion.preparar(list(devolucion.COLUMNAS), list(filas))


def turno_de(dia, h, cantidad, numero, m=0, cada=10, **kw):
    """`cantidad` ordeños seguidos (uno cada `cada` segundos) desde las h:m del `dia`."""
    return [fila(hora(dia, h, m) + datetime.timedelta(seconds=cada * i), numero=numero, **kw) for i in range(cantidad)]


class Preparar(unittest.TestCase):
    def test_fin_invalido_y_pezonera_antes_de_la_entrada(self):
        base = hora(0, 10)
        sin_fin, rota, sin_id = visitas(
            fila(base, fin=base + datetime.timedelta(seconds=60)),          # fin = pezonera: relleno
            fila(base, pezonera=base - datetime.timedelta(seconds=30)),     # pezonera antes de entrar
            fila(base, con_id=False))
        self.assertIsNone(sin_fin["fin"])
        self.assertFalse(sin_fin["roto"])
        self.assertTrue(rota["roto"])
        self.assertIsNone(sin_id["hora_id"])
        self.assertEqual(sin_id["entrada"], base)

    def test_acepta_fechas_como_texto(self):
        fila_texto = [v.isoformat() if isinstance(v, datetime.datetime) else v for v in fila(hora(0, 10))]
        (v,) = devolucion.preparar(list(devolucion.COLUMNAS), [fila_texto])
        self.assertEqual(v["entrada"], hora(0, 10))
        self.assertEqual(v["fin"], hora(0, 10, 6))


class Turnos(unittest.TestCase):
    def test_madrugada_cuenta_para_el_dia_anterior(self):
        filas = turno_de(0, 10, 20, numero=1) + turno_de(0, 18, 20, numero=2) + turno_de(1, 2, 20, numero=3)
        t = devolucion.turnos(visitas(*filas), "convencional", "06:00")
        self.assertEqual(len(t), 3)
        self.assertEqual((t[2]["fecha"], t[2]["numero"], t[2]["id"]), (LUNES, 3, "2026-11-23|3"))

    def test_turnos_pegados_se_separan_por_numero(self):
        filas = sum((turno_de(d, h, 100, numero=n) for d in range(-4, 0) for h, n in ((10, 1), (18, 2), (26, 3))), [])
        filas += turno_de(0, 10, 100, numero=1) + turno_de(0, 18, 100, numero=2)
        # La madrugada del martes (atrasada por un corte) empalma con el turno siguiente sin ninguna pausa.
        filas += turno_de(1, 2, 100, numero=3, cada=150) + turno_de(1, 6, 100, numero=1, m=10, cada=60)
        t = devolucion.turnos(visitas(*filas), "convencional", "06:00")
        self.assertEqual([(x["fecha"], x["numero"], len(x["visitas"])) for x in t if x["fecha"] >= LUNES],
                         [(LUNES, 1, 100), (LUNES, 2, 100), (LUNES, 3, 100), (LUNES + datetime.timedelta(days=1), 1, 100)])

    def test_pocas_vacas_con_otro_numero_no_parten_el_turno(self):
        filas = turno_de(0, 10, 100, numero=1) + turno_de(0, 18, 100, numero=2)
        filas += turno_de(1, 10, 140, numero=1) + turno_de(1, 10, 20, numero=2, m=25)
        t = devolucion.turnos(visitas(*filas), "convencional", "06:00")
        self.assertEqual([(x["numero"], len(x["visitas"])) for x in t], [(1, 100), (2, 100), (1, 160)])

    def test_corte_largo_dentro_del_turno_se_une(self):
        filas = turno_de(0, 10, 50, numero=1) + turno_de(0, 11, 50, numero=1, m=50)    # pausa de ~101 minutos
        t = devolucion.turnos(visitas(*filas), "convencional", "06:00")
        self.assertEqual([(x["numero"], len(x["visitas"])) for x in t], [(1, 100)])
        self.assertEqual(t[0]["inicio"], hora(0, 10))

    def test_mismo_numero_lejos_toma_el_numero_que_falta(self):
        filas = []
        for dia in (0, 1):
            filas += turno_de(dia, 10, 50, numero=1) + turno_de(dia, 18, 50, numero=2)
        filas += turno_de(2, 10, 50, numero=1) + turno_de(2, 18, 50, numero=1)         # la máquina no cambió de número
        t = devolucion.turnos(visitas(*filas), "convencional", "06:00")
        self.assertEqual([x["id"][-1] for x in t], ["1", "2", "1", "2", "1", "2"])

    def test_rotativa_turno_de_las_23_58_es_del_dia_siguiente(self):
        filas = []
        for dia, sesion in ((0, 11), (1, 12), (2, 13)):
            filas += turno_de(dia, 0, 20, numero=1, m=5, sesion=sesion)
        filas += turno_de(2, 23, 20, numero=1, m=58, sesion=14)
        t = devolucion.turnos(visitas(*filas), "rotativa", "00:00")
        self.assertEqual([x["fecha"].day for x in t], [23, 24, 25, 26])

    def test_rotativa_separa_por_sesion_de_la_maquina_sin_pausa(self):
        filas = turno_de(0, 10, 20, numero=1, cada=600, sesion=11) + turno_de(0, 13, 20, numero=2, m=12, cada=600, sesion=12)
        filas += turno_de(0, 10, 3, numero=1, m=1, sesion=None)                          # sin sesión: va por la hora
        t = devolucion.turnos(visitas(*filas), "rotativa", "00:00")
        self.assertEqual([(x["numero"], len(x["visitas"])) for x in t], [(1, 23), (2, 20)])


def dias_normales(dias, *, numeros=(1, 2), cada=60, cantidad=200):
    """Días con un ordeño a las 10 y otro a las 18, de `cantidad` vacas que entran cada `cada` segundos."""
    return sum((turno_de(d, h, cantidad, numero=n, cada=cada) for d in dias for h, n in zip((10, 18), numeros)), [])


def filas_de_turnos(filas, sala="convencional", dia_arranca="06:00"):
    return [(t["fecha"].day, t["numero"], len(t["visitas"]))
            for t in devolucion.turnos(visitas(*filas), sala, dia_arranca)]


class Correcciones(unittest.TestCase):
    """Los casos que encontró la revisión con los datos reales de las dos salas."""

    def test_una_identificacion_de_mas_de_una_hora_antes_no_se_toma(self):
        base = hora(0, 10)
        vieja, justa = visitas(fila(base - datetime.timedelta(hours=1, seconds=1), pezonera=base),
                               fila(base - datetime.timedelta(hours=1), pezonera=base))
        self.assertEqual((vieja["hora_id"], vieja["entrada"], vieja["id_vieja"]), (None, base, True))
        self.assertEqual((justa["hora_id"], justa["id_vieja"]), (base - datetime.timedelta(hours=1), False))

    def test_la_identificacion_vieja_no_se_muestra_como_sin_identificar(self):
        filas = turno_espina(0)
        filas[0] = columna(filas[0], "hora_id", hora(0, 7))
        (turno,) = devolucion.turnos(visitas(*filas), "convencional", "06:00")
        primeras = devolucion.detalle_turno(turno, 4, 0)[0]["vacas"]
        self.assertEqual(sorted((v["id_vieja"], v["sin_id"]) for v in primeras), [(False, False)] * 3 + [(True, False)])

    def test_un_tramo_sin_ninguna_leche_no_es_un_turno(self):
        sola = columna(columna(fila(hora(0, 20)), "hora_leche", None), "hora_fin", None)
        self.assertEqual([t["numero"] for t in analizar(turno_espina(0) + [sola])["turnos"]], [1])

    def test_dos_ordenos_pegados_con_pausa_corta_se_separan_aunque_tengan_el_mismo_numero(self):
        # El jueves el segundo ordeño arrancó 73 minutos después del primero y la máquina no cambió de número.
        filas = dias_normales(range(3), cada=100)
        filas += turno_de(3, 10, 200, numero=2, cada=100) + turno_de(3, 16, 200, numero=2, m=45, cada=100)
        self.assertEqual([f for f in filas_de_turnos(filas) if f[0] == 26], [(26, 1, 200), (26, 2, 200)])

    def test_un_ordeno_largo_con_pausas_cortas_sigue_entero(self):
        filas = turno_de(0, 10, 100, numero=1, cada=170) + turno_de(0, 15, 100, numero=1, m=23, cada=170)
        self.assertEqual(filas_de_turnos(filas), [(23, 1, 200)])

    def test_un_corte_largo_al_final_del_ordeno_no_manda_el_resto_al_turno_siguiente(self):
        filas = dias_normales(range(4), cada=100)
        # El viernes: 100 minutos de corte cuando faltaba un cuarto; el resto entra a las 15:50, más cerca de las 18.
        filas += turno_de(4, 10, 150, numero=1, cada=100) + turno_de(4, 15, 50, numero=1, m=50, cada=100)
        filas += turno_de(4, 19, 200, numero=2, cada=100)
        self.assertEqual([f for f in filas_de_turnos(filas) if f[0] == 27], [(27, 1, 200), (27, 2, 200)])

    def test_un_tramo_que_arranca_a_la_hora_del_turno_siguiente_no_es_la_cola_del_anterior(self):
        filas = sum((turno_de(d, h, 200, numero=n, cada=60)
                     for d in range(4) for h, n in ((10, 1), (18, 2), (26, 3))), [])
        filas += turno_de(4, 10, 200, numero=1, cada=60) + turno_de(4, 18, 200, numero=2, cada=60)
        # La madrugada del viernes terminó 07:33. A las 09:20 arrancó el ordeño de las 10 del sábado, y de ese
        # quedaron cargadas 40 vacas nada más.
        filas += turno_de(4, 26, 200, numero=3, cada=100) + turno_de(5, 9, 40, numero=1, m=20, cada=60)
        self.assertEqual([f for f in filas_de_turnos(filas) if f[0] >= 27],
                         [(27, 1, 200), (27, 2, 200), (27, 3, 200), (28, 1, 40)])

    def test_una_vaca_suelta_horas_despues_no_arma_una_fila_ni_baja_el_ritmo(self):
        r = analizar(dias_normales(range(4)) + [fila(hora(1, 15), numero=1)])
        self.assertEqual([t["numero"] for t in r["turnos"]], [1, 2])
        martes = [t["dias"][1] for t in r["turnos"]]
        self.assertEqual(sorted(d["ordenos"] for d in martes), [200, 201])
        self.assertTrue(all(d["vacas_h"] > 55 for d in martes), martes)     # sin la vaca suelta dan 58,5

    def test_las_filas_van_por_la_hora_aunque_delpro_cambie_los_numeros(self):
        actual = sum((turno_espina(d, h, numero=3 if (d, h) == (4, 10) else n)
                      for d in range(5) for h, n in ((10, 1), (18, 2), (26, 3))), [])
        # La semana anterior el tambo numeraba la madrugada 1, la mañana 2 y la tarde 3.
        previa = sum((turno_espina(d - 7, h, numero=n, paso=paso)
                      for d in range(5) for h, n, paso in ((10, 2, 600), (18, 3, 500), (26, 1, 450))), [])
        r = analizar(actual, previa)
        self.assertEqual([(t["numero"], t["etiqueta"], t["anterior"]["vacas_h"]) for t in r["turnos"]],
                         [(1, "10 hs", 24.7), (2, "18 hs", 28.4), (3, "Madrugada", 30.6)])
        self.assertEqual([sum(1 for d in t["dias"] if d) for t in r["turnos"]], [5, 5, 5])

    def test_la_semana_anterior_fija_las_franjas_tambien_para_el_detalle(self):
        actual = turno_espina(0, h=18, numero=1)
        previa = sum((turno_espina(d - 7, h) for d in range(5) for h in (10, 18)), [])
        t = devolucion.turnos(visitas(*actual), "convencional", "06:00", referencia=visitas(*previa))
        self.assertEqual([x["id"] for x in t], ["2026-11-23|2"])

    def test_dos_sesiones_de_la_maquina_del_mismo_ordeno_no_cuentan_la_pausa(self):
        def sesion(dia, h, numero_de_sesion, primera_vuelta, cuantas):
            seg = datetime.timedelta
            return [fila(hora(dia, h) + seg(seconds=60 * i), lado=None, tanda=None, puesto=i % 10 + 1,
                         vuelta=primera_vuelta + i // 5, sesion=numero_de_sesion,
                         pezonera=hora(dia, h) + seg(seconds=60 * i + 20)) for i in range(cuantas)]

        filas = sum((sesion(d, 10, 600 + d, 100 * d + 1, 20) for d in (1, 2, 3)), [])
        filas += sesion(0, 10, 700, 901, 10) + sesion(0, 11, 701, 903, 10)      # cortada y vuelta a abrir a las 11
        r = analizar(filas, cfg=config(dia_arranca="00:00"), sala="rotativa")
        (t,) = r["turnos"]
        lunes = t["dias"][0]
        # Cada sesión: 840 s del primer inicio de leche al último fin. Los 2.760 s del medio no son ordeño.
        self.assertEqual((lunes["ordenos"], lunes["vacas_h"], lunes["pausa_s"]), (20, 42.9, 2760))
        self.assertEqual([v["duracion_s"] for v in r["detalle"][lunes["id"]]["vueltas"]], [300, None, 300, None])

    def test_la_madrugada_del_lunes_siguiente_no_alcanza_para_dar_la_semana_por_completa(self):
        # El lunes 30 a las 2:00 es todavía el domingo 29: no hay nada que diga que la semana terminó.
        r = analizar(turno_espina(0) + turno_espina(7, h=2, numero=3))
        self.assertTrue(any("completa" in a for a in r["avisos"]), r["avisos"])


def vaca(entra, pezonera, retiro, **kw):
    """Una vaca por segundos desde las 10:00 del lunes: cuándo entra, cuándo se le pone la pezonera y cuándo se retira."""
    base = hora(0, 10)
    seg = datetime.timedelta
    return fila(base + seg(seconds=entra), pezonera=base + seg(seconds=pezonera), fin=base + seg(seconds=retiro), **kw)


def lado_de_cuatro(desde, lado, tanda, base_puesto=0, **kw):
    """Cuatro vacas que entran cada 10 s desde `desde`, con pezonera a +100 y retiro a +600."""
    return [vaca(desde + 10 * i, desde + 100 + 10 * i, desde + 600 + 10 * i, lado=lado, tanda=tanda,
                 puesto=base_puesto + i + 1, **kw)
            for i in range(4)]


def turno_espina(dia, h=10, numero=1, n=4, paso=450, **kw):
    """Un turno de `n` bretes de cuatro vacas que alternan de lado cada `paso` s (el mismo lado cada 2 × paso). Los
    puestos del lado 2 son 5 a 8. Vacas/h = 4n × 3600 / (paso × (n − 1) + 530)."""
    base = int((hora(dia, h) - hora(0, 10)).total_seconds())
    filas = []
    for k in range(n):
        lado = 1 + k % 2
        filas += lado_de_cuatro(base + paso * k, lado, 10 + k, base_puesto=4 * (lado - 1), numero=numero, **kw)
    return filas


def config(**cambios):
    base = {"dia_arranca": "06:00", "sectores": 0, "turnos": {}, "reemplazos": {}, "imprevistos": {}, "objetivos": {}}
    base.update(cambios)
    return base


def analizar(filas, anteriores=(), cfg=None, sala="convencional", por_lado=4):
    return devolucion.analizar_semana(visitas(*filas), visitas(*anteriores), LUNES, sala, cfg or config(), por_lado)


def columna(fila_, nombre, valor):
    copia = list(fila_)
    copia[devolucion.COLUMNAS.index(nombre)] = valor
    return copia


class Semana(unittest.TestCase):
    def test_vacas_h_promedio_simple_y_semana_anterior(self):
        r = analizar(turno_espina(0, n=4) + turno_espina(1, n=6), turno_espina(-7, n=4))
        (t,) = r["turnos"]
        self.assertEqual((t["numero"], t["etiqueta"]), (1, "10 hs"))
        self.assertEqual([d and (d["fecha"], d["ordenos"], d["vacas_h"], d["imprevisto"]) for d in t["dias"][:3]],
                         [("2026-11-23", 16, 30.6, False), ("2026-11-24", 24, 31.1, False), None])
        self.assertEqual(t["semana"]["vacas_h"]["valor"], 30.9)     # media de 30,64 y 31,08, sin ponderar
        self.assertEqual(t["anterior"]["vacas_h"], 30.6)
        self.assertEqual(t["semana"]["vacas_h"]["flecha"], "=")
        self.assertEqual((r["total"]["vacas_h"], r["total"]["vacas_h_anterior"]), (30.9, 30.6))
        self.assertEqual(r["semana"], {"desde": "2026-11-23", "hasta": "2026-11-29"})

    def test_turnos_en_el_orden_del_dia_de_tambo(self):
        r = analizar(turno_espina(1, h=2, numero=3) + turno_espina(0, h=10, numero=1) + turno_espina(0, h=18, numero=2))
        self.assertEqual([(t["numero"], t["etiqueta"]) for t in r["turnos"]],
                         [(1, "10 hs"), (2, "18 hs"), (3, "Madrugada")])
        self.assertEqual(r["turnos"][2]["dias"][0]["fecha"], "2026-11-23")

    def test_imprevisto_automatico_bajo_90_por_ciento_no_entra_en_el_promedio(self):
        filas = sum((turno_espina(d, n=5) for d in range(4)), []) + turno_espina(4, n=3)
        (t,) = analizar(filas)["turnos"]
        self.assertEqual([(d["imprevisto"], d["auto"]) for d in t["dias"][:5]], [(False, False)] * 4 + [(True, True)])
        self.assertEqual(t["semana"]["vacas_h"]["valor"], 30.9)

    def test_marca_a_mano_pisa_la_automatica_en_los_dos_sentidos(self):
        filas = sum((turno_espina(d, n=5) for d in range(4)), []) + turno_espina(4, n=3)
        marcas = {"2026-11-27|1": {"imprevisto": False, "nota": ""},
                  "2026-11-23|1": {"imprevisto": True, "nota": "corte de luz"}}
        (t,) = analizar(filas, cfg=config(imprevistos=marcas))["turnos"]
        self.assertEqual((t["dias"][0]["imprevisto"], t["dias"][0]["auto"], t["dias"][0]["nota"]),
                         (True, False, "corte de luz"))
        self.assertEqual((t["dias"][4]["imprevisto"], t["dias"][4]["auto"]), (False, True))

    def test_las_fases_no_incluyen_turnos_con_imprevisto(self):
        filas = turno_espina(0, n=4) + turno_espina(1, n=4, paso=600)
        (t,) = analizar(filas)["turnos"]
        self.assertEqual(t["semana"]["completo_s"]["valor"], 1050)
        self.assertEqual((t["bretes_completos"], t["bretes_total"]), (4, 8))
        marcas = {"2026-11-24|1": {"imprevisto": True}}
        (t,) = analizar(filas, cfg=config(imprevistos=marcas))["turnos"]
        self.assertEqual(t["semana"]["completo_s"]["valor"], 900)
        self.assertEqual((t["bretes_completos"], t["bretes_total"]), (2, 4))

    def test_fases_y_porcentajes(self):
        (t,) = analizar(turno_espina(0, n=4))["turnos"]
        valores = {k: v["valor"] for k, v in t["semana"].items()}
        self.assertEqual([valores[k] for k in ("ingreso_s", "primera_s", "colocacion_s", "ordene_s", "salida_s",
                                              "retiro_s", "completo_s", "pct_rapidos", "pct_lentos")],
                         [30, 100, 30, 530, 270, 630, 900, 100, 0])

    def test_un_brete_cuenta_con_la_duracion_que_se_ve(self):
        # Bretes de 900,4 s: en la pantalla son de 15:00, así que con el tope en 15 minutos cuentan como rápidos.
        (t,) = analizar(turno_espina(0, n=4, paso=450.2), cfg=config(objetivos={"brete_verde_s": 900}))["turnos"]
        self.assertEqual(t["semana"]["pct_rapidos"]["valor"], 100)

    def test_sin_objetivo_no_hay_color(self):
        r = analizar(turno_espina(0), turno_espina(-7))
        (t,) = r["turnos"]
        self.assertEqual({v["color"] for v in t["semana"].values()}, {None})
        self.assertIsNone(t["dias"][0]["color"])
        self.assertIsNone(r["total"]["color"])
        self.assertEqual([m["objetivo"] for m in r["metricas"]], [None] * len(r["metricas"]))

    def test_objetivos_pintan_dia_semana_y_total(self):
        r = analizar(turno_espina(0), cfg=config(objetivos={"vacas_h_verde": 30, "vacas_h_rojo": 20, "salida_s": 180}))
        (t,) = r["turnos"]
        self.assertEqual((t["dias"][0]["color"], t["semana"]["vacas_h"]["color"], r["total"]["color"]),
                         ("verde", "verde", "verde"))
        self.assertEqual(t["semana"]["salida_s"]["color"], "rojo")
        self.assertIsNone(t["semana"]["ingreso_s"]["color"])

    def test_mejor_dia_no_es_un_imprevisto(self):
        filas = turno_espina(0, n=4) + turno_espina(1, n=6) + turno_espina(2, n=8)
        marcas = {"2026-11-25|1": {"imprevisto": True}, "2026-11-23|1": {"imprevisto": False}}
        (t,) = analizar(filas, cfg=config(imprevistos=marcas))["turnos"]
        self.assertEqual(t["mejor_dia"], "2026-11-24")

    def test_semana_sin_ordenos(self):
        r = analizar([])
        self.assertEqual((r["turnos"], r["operarios"], r["detalle"]), ([], [], {}))
        self.assertIsNone(r["total"]["vacas_h"])
        self.assertIsNone(r["datos_hasta"])
        self.assertTrue(any("No hay ordeños" in a for a in r["avisos"]))

    def test_semana_sin_terminar_lo_dice_con_fecha(self):
        r = analizar(turno_espina(0))
        self.assertEqual(r["datos_hasta"], "2026-11-23T10:23:00")
        self.assertTrue(any("completa" in a and "lun 23/11" in a for a in r["avisos"]), r["avisos"])
        con_la_siguiente = analizar(turno_espina(0) + turno_espina(7))
        self.assertFalse(any("completa" in a for a in con_la_siguiente["avisos"]))
        self.assertEqual([d and d["ordenos"] for d in con_la_siguiente["turnos"][0]["dias"]], [16] + [None] * 6)

    def test_turno_sin_ningun_retiro_no_rompe(self):
        filas = [columna(f, "hora_fin", None) for f in turno_espina(0)]
        (t,) = analizar(filas)["turnos"]
        self.assertIsNone(t["dias"][0]["vacas_h"])
        self.assertIsNone(t["semana"]["vacas_h"]["valor"])
        self.assertIsNone(t["semana"]["ordene_s"]["valor"])

    def test_aviso_si_los_puestos_no_entran(self):
        filas = [vaca(10 * i, 100 + 10 * i, 600, lado=1, tanda=1, puesto=i + 1) for i in range(6)]
        self.assertTrue(any("puestos por lado" in a for a in analizar(filas)["avisos"]))
        self.assertFalse(any("puestos por lado" in a for a in analizar(turno_espina(0))["avisos"]))

    def test_se_puede_mandar_como_json(self):
        r = analizar(turno_espina(0), turno_espina(-7), cfg=config(sectores=2))
        json.dumps(r)
        detalle = r["detalle"]["2026-11-23|1"]["bretes"]
        self.assertEqual([(b["n"], b["lado"], b["vacas"], b["completo_s"]) for b in detalle],
                         [(1, 1, 4, 900), (2, 2, 4, 900), (3, 1, 4, None), (4, 2, 4, None)])


class Operarios(unittest.TestCase):
    def test_sectores_en_partes_iguales(self):
        self.assertEqual(devolucion.sectores(30, 3), [(1, 10), (11, 20), (21, 30)])
        self.assertEqual(devolucion.sectores(16, 3), [(1, 6), (7, 11), (12, 16)])
        self.assertEqual(devolucion.sectores(30, 0), [])

    def test_cada_sector_junta_los_dos_lados(self):
        # Espina de 30 puestos por lado y 3 operarios: el 1 toma 1–10 y 31–40; el 2, 11–20 y 41–50; el 3, 21–30 y 51–60.
        rangos = devolucion.sectores(30, 3)
        self.assertEqual([devolucion.tramos_de_sector(r, 30, 2) for r in rangos],
                         [[[1, 10], [31, 40]], [[11, 20], [41, 50]], [[21, 30], [51, 60]]])
        self.assertEqual([devolucion._sector_de(p, 30, rangos) for p in (1, 10, 31, 40, 11, 50, 21, 60)],
                         [1, 1, 1, 1, 2, 2, 3, 3])

    def test_si_solo_hay_puestos_de_un_lado_no_inventa_el_otro(self):
        r = analizar(lado_de_cuatro(0, 1, 10, base_puesto=0), cfg=config(sectores=2))
        self.assertEqual(r["sectores"], [[[1, 2]], [[3, 4]]])

    def test_por_sector_con_nombre_reemplazo_y_los_dos_lados(self):
        filas = turno_espina(0) + turno_espina(1)
        # Una recolocación en el puesto 3 de cada lado (el 7 es el puesto 3 del lado 2).
        indice = devolucion.COLUMNAS.index("puesto")
        filas = [columna(f, "recolocaciones", 1) if f[indice] in (3, 7) else f for f in filas]
        cfg = config(sectores=2, turnos={"1": {"nombre": "", "sectores": ["Persona uno", ""]}},
                     reemplazos={"2026-11-24|1|1": "Persona dos"})
        r = analizar(filas, cfg=cfg)
        self.assertEqual(r["sectores"], [[[1, 2], [5, 6]], [[3, 4], [7, 8]]])
        self.assertEqual(r["operarios"][-1]["puestos"], [[3, 4], [7, 8]])
        resumen = [(o["sector"], o["etiqueta"], o["reemplazo"], o["bretes"], o["arranca_s"], o["coloca_s"],
                    o["termina_s"], o["pct_ultimo"], o["pct_recoloc"], o["pct_desliz"]) for o in r["operarios"]]
        self.assertEqual(resumen, [
            (1, "Persona uno", False, 2, 100, 10, 110, 0, 0, 0),
            (1, "Persona dos", True, 2, 100, 10, 110, 0, 0, 0),
            (2, "Sector 2 (puestos 3–4 y 7–8)", False, 4, 120, 10, 130, 100, 50, 0),
        ])
        self.assertEqual(r["operarios"][1]["fechas"], ["2026-11-24"])

    def test_sin_sectores_configurados_no_hay_tabla(self):
        self.assertEqual(analizar(turno_espina(0))["operarios"], [])

    def test_un_brete_vaca_por_vaca(self):
        (turno,) = devolucion.turnos(visitas(*turno_espina(0)), "convencional", "06:00")
        b = devolucion.detalle_turno(turno, 4, 2)
        self.assertEqual(len(b), 4)
        # El brete del lado 2 muestra el número de puesto de la sala (5 a 8) y el sector que le toca a ese puesto.
        self.assertEqual([(v["puesto"], v["sector"], v["entra_s"], v["pezonera_s"], v["retiro_s"], v["sin_id"])
                          for v in b[1]["vacas"]],
                         [(5, 1, 0, 100, 600, False), (6, 1, 10, 110, 610, False),
                          (7, 2, 20, 120, 620, False), (8, 2, 30, 130, 630, False)])
        self.assertEqual((b[1]["n"], b[1]["lado"], b[1]["completo_s"]), (2, 2, 900))
        json.dumps(b)


class Rotativa(unittest.TestCase):
    def turno(self):
        seg = datetime.timedelta
        filas = []
        for i in range(10):
            entra = hora(0, 10, 0, 12 * i)
            filas.append(fila(entra, lado=None, tanda=None, puesto=i + 1, vuelta=1 if i < 5 else 2, sesion=700,
                              pezonera=entra + seg(seconds=20), leche=entra + seg(seconds=110), dur=300,
                              comodin=1 if i == 3 else 0, forzada=1 if i == 4 else 0))
        return filas

    def test_metricas_de_la_rotativa(self):
        r = analizar(self.turno(), cfg=config(dia_arranca="00:00", sectores=3,
                                              objetivos={"id_pezonera_s": 90, "pct_sin_id": 5}), sala="rotativa")
        (t,) = r["turnos"]
        self.assertEqual(t["dias"][0]["ordenos"], 10)
        self.assertEqual({k: v["valor"] for k, v in t["semana"].items()},
                         {"vacas_h": 88.2, "vueltas": 2, "vuelta_s": 60, "id_pezonera_s": 20, "ordene_s": 300,
                          "pct_forzadas": 10, "pct_sin_id": 10})
        self.assertEqual((t["semana"]["id_pezonera_s"]["color"], t["semana"]["pct_sin_id"]["color"]), ("rojo", "rojo"))
        self.assertEqual(r["operarios"], [])
        self.assertEqual([v["duracion_s"] for v in r["detalle"][t["dias"][0]["id"]]["vueltas"]], [60, None])
        self.assertEqual([m["clave"] for m in r["metricas"]],
                         ["vacas_h", "vueltas", "vuelta_s", "id_pezonera_s", "ordene_s", "pct_forzadas", "pct_sin_id"])
        json.dumps(r)


class Comparar(unittest.TestCase):
    def test_semaforo(self):
        objetivos = {"vacas_h_verde": 198, "vacas_h_rojo": 190, "salida_s": 180, "pct_rapidos": 60, "pct_lentos": 5}
        color = lambda clave, valor: devolucion.color(clave, valor, objetivos)
        # Se juzga el número que se ve, entero: 197,5 se muestra 198 y no puede pintarse como si fuera menos.
        self.assertEqual([color("vacas_h", v) for v in (197.5, 197.4, 189.5, 189.4)], ["verde", "neutro", "neutro", "rojo"])
        self.assertEqual([color("salida_s", v) for v in (180.4, 180.5)], ["verde", "rojo"])
        self.assertEqual([color("pct_rapidos", v) for v in (59.5, 59.4)], ["verde", "rojo"])
        self.assertEqual([color("pct_lentos", v) for v in (4.4, 4.6)], ["verde", "rojo"])
        self.assertIsNone(color("ingreso_s", 100))
        self.assertIsNone(devolucion.color("vacas_h", 200, {}))
        self.assertIsNone(color("salida_s", None))

    def test_flechas_contra_la_semana_anterior(self):
        f = devolucion.flecha
        self.assertEqual([f("vacas_h", 199.4, 198), f("vacas_h", 199.9, 198), f("vacas_h", 196, 198)], ["=", "▲", "▼"])
        self.assertEqual([f("salida_s", 184.4, 180), f("salida_s", 184.9, 180), f("salida_s", 175, 180)], ["=", "▼", "▲"])
        self.assertEqual([f("pct_lentos", 4, 5), f("pct_rapidos", 59, 60)], ["▲", "▼"])
        self.assertIsNone(f("vacas_h", 200, None))
        rot = lambda actual, anterior, **kw: f("id_pezonera_s", actual, anterior, sala="rotativa", **kw)
        self.assertIsNone(rot(80, 70))
        self.assertEqual(rot(95, 70, objetivos={"id_pezonera_s": 90}), "▲")
        self.assertEqual(rot(120, 95, objetivos={"id_pezonera_s": 90}), "▼")
        self.assertIsNone(f("vueltas", 22, 20, sala="rotativa"))


class Bretes(unittest.TestCase):
    def test_fases_de_un_brete(self):
        b = devolucion.bretes(visitas(*lado_de_cuatro(0, 1, 1), *lado_de_cuatro(900, 1, 2)), 4)
        uno = b[0]
        self.assertEqual((uno["vacas"], uno["lado"], uno["hora"]), (4, 1, hora(0, 10)))
        self.assertEqual([uno[k] for k in ("ingreso_s", "primera_s", "colocacion_s", "ordene_s", "retiro_s", "salida_s",
                                           "completo_s")], [30, 100, 30, 530, 630, 270, 900])
        self.assertTrue(uno["registro_completo"])
        self.assertTrue(uno["medible"])

    def test_retiro_posterior_al_brete_siguiente_no_cuenta(self):
        filas = lado_de_cuatro(0, 1, 1)
        filas[3] = vaca(30, 130, 950, lado=1, tanda=1, puesto=4)
        uno = devolucion.bretes(visitas(*filas, *lado_de_cuatro(900, 1, 2)), 4)[0]
        self.assertEqual((uno["retiro_s"], uno["ordene_s"], uno["salida_s"]), (620, 520, 280))

    def test_ultimo_brete_de_cada_lado_sin_salida(self):
        filas = lado_de_cuatro(0, 1, 1) + lado_de_cuatro(200, 2, 2) + lado_de_cuatro(900, 1, 3)
        b = devolucion.bretes(visitas(*filas), 4)
        self.assertEqual([(x["lado"], x["completo_s"], x["registro_completo"]) for x in b],
                         [(1, 900, True), (2, None, False), (1, None, False)])
        self.assertEqual([x["n"] for x in b], [1, 2, 3])

    def test_mas_de_diez_minutos_entre_entradas_son_dos_bretes(self):
        filas = lado_de_cuatro(0, 1, 1) + lado_de_cuatro(700, 1, 1)
        self.assertEqual(len(devolucion.bretes(visitas(*filas), 4)), 2)

    def test_sin_identificar_no_fija_la_entrada_ni_da_registro_completo(self):
        filas = lado_de_cuatro(100, 1, 1) + [vaca(40, 200, 700, lado=1, tanda=1, puesto=4, con_id=False)]
        uno = devolucion.bretes(visitas(*filas, *lado_de_cuatro(900, 1, 2)), 4)[0]
        self.assertEqual(uno["hora"], hora(0, 10, 1, 40))
        self.assertFalse(uno["registro_completo"])

    def test_comodin_rota_o_sin_retiro_no_dan_registro_completo(self):
        siguiente = lado_de_cuatro(900, 1, 2)
        for cambio in (vaca(30, 130, 630, comodin=1), vaca(30, 10, 630), vaca(30, 130, 130)):
            cambio_en_lado = list(cambio)
            cambio_en_lado[devolucion.COLUMNAS.index("tanda")] = 1
            filas = lado_de_cuatro(0, 1, 1)[:3] + [cambio_en_lado]
            self.assertFalse(devolucion.bretes(visitas(*filas, *siguiente), 4)[0]["registro_completo"])

    def test_vaca_suelta_se_suma_al_brete_que_estaba_en_la_fosa(self):
        suelta = vaca(400, 460, 700, lado=1, tanda=0, puesto=2)
        b = devolucion.bretes(visitas(*lado_de_cuatro(0, 1, 1), suelta, *lado_de_cuatro(900, 1, 2)), 4)
        self.assertEqual(len(b), 2)
        self.assertEqual((b[0]["vacas"], b[0]["completo_s"], b[0]["retiro_s"]), (5, 900, 630))
        self.assertEqual(len(b[0]["sueltas"]), 1)
        self.assertTrue(b[0]["registro_completo"])

    def test_minimos_por_puestos(self):
        self.assertEqual([devolucion.minimo_completo(30), devolucion.minimo_medible(30), devolucion.maximo_suelto(30)],
                         [24, 20, 3])
        self.assertEqual([devolucion.minimo_completo(16), devolucion.minimo_medible(16), devolucion.maximo_suelto(16)],
                         [13, 11, 1])


class Vueltas(unittest.TestCase):
    def test_cada_vuelta_dura_hasta_que_arranca_la_siguiente(self):
        filas = [fila(hora(0, 10, 0, 10 * i), vuelta=5, lado=None, tanda=None) for i in range(3)]
        filas += [fila(hora(0, 10, 12, 10 * i), vuelta=6, lado=None, tanda=None) for i in range(2)]
        v = devolucion.vueltas(visitas(*filas))
        self.assertEqual([(x["n"], x["ordenos"], x["duracion_s"]) for x in v], [(5, 3, 720), (6, 2, None)])
        self.assertEqual(v[0]["hora"], hora(0, 10, 1))


class SemanaPorDefecto(unittest.TestCase):
    def test_la_ultima_semana_completa(self):
        d = datetime.date
        self.assertEqual(devolucion.semana_defecto(d(2026, 12, 3)), d(2026, 11, 23))
        self.assertEqual(devolucion.semana_defecto(d(2026, 11, 29)), d(2026, 11, 16))
        self.assertEqual(devolucion.semana_defecto(d(2026, 11, 30)), d(2026, 11, 23))


if __name__ == "__main__":
    unittest.main()
