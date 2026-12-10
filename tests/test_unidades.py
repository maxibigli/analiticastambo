"""Análisis por unidad de ordeño (`unidades.py`): el cálculo, con salas inventadas."""
import datetime
import unittest

import unidades

DESDE = datetime.date(2026, 11, 20)
DIAS = 10
HASTA = DESDE + datetime.timedelta(days=DIAS - 1)

SANO = {"dia": 0, "puesto": 1, "lado": None, "animal": 1, "comodin": 0, "kg": 10.0, "esperado": 10.0, "conductividad": 100,
        "cond_valida": 1, "flujo_medio": 2.5, "flujo_pico": 4.0, "flujo_0_15": 0.5, "flujo_15_30": 1.5,
        "flujo_30_60": 2.5, "flujo_60_120": 3.0, "flujo_retiro": 0.8, "bajo_arranque": 5, "duracion_s": 300,
        "bloqueos": 0, "deslizamientos": 0, "patadas": 0, "recolocaciones": 0, "forzada": 0, "retiro_manual": 0,
        "modo_manual": 0, "error_medidor": 0, "sobre_bloqueo": 0, "alarma_baja": 0, "alarma_conductividad": 0,
        "alarma_sangre": 0}


def fila(**cambios):
    datos = {**SANO, **cambios}
    return [datos[c] for c in unidades.COLUMNAS]


def sala_pareja(puestos, vacas=10, veces=DIAS, regla=None):
    """Cada vaca pasa `veces` veces por cada puesto. `regla(datos, vaca, puesto, vez)` cambia lo que haga falta."""
    filas = []
    for vaca in range(1, vacas + 1):
        for puesto in puestos:
            for vez in range(veces):
                datos = {**SANO, "dia": vez % DIAS, "puesto": puesto, "animal": vaca}
                if regla:
                    regla(datos, vaca, puesto, vez)
                filas.append([datos[c] for c in unidades.COLUMNAS])
    return filas


def analizar(filas, sala="rotativa", cfg=None, desde=DESDE, hasta=HASTA, **forma):
    agregado = unidades.agregar(unidades.COLUMNAS, filas, sala, DIAS, **forma)
    return unidades.analizar(agregado, DESDE, desde, hasta, cfg)


def de(resultado, numero):
    return next(u for u in resultado["unidades"] if u["unidad"] == numero)


def perdidas(resultado, numero):
    return {p["factor"]: p["puntos"] for p in de(resultado, numero)["perdidas"]}


def en(puesto_roto, **cambios):
    def regla(datos, vaca, puesto, vez):
        if puesto == puesto_roto:
            datos.update(cambios)
    return regla


class Armado(unittest.TestCase):
    def test_en_la_espina_el_puesto_1_y_el_31_son_la_misma_unidad(self):
        self.assertEqual([unidades.unidad_de(p, True, 30) for p in (1, 30, 31, 32, 60)], [1, 30, 1, 2, 30])

    def test_sin_compartir_cada_puesto_es_su_unidad(self):
        self.assertEqual(unidades.unidad_de(31, False, 30), 31)

    def test_la_rotativa_no_junta_puestos(self):
        r = analizar(sala_pareja(range(1, 5)), lados=2, puestos_por_lado=2)
        self.assertEqual([u["unidad"] for u in r["unidades"]], [1, 2, 3, 4])

    def test_la_espina_junta_los_dos_puestos_de_cada_unidad(self):
        r = analizar(sala_pareja(range(1, 9)), sala="convencional", lados=2, puestos_por_lado=4)
        self.assertEqual([u["unidad"] for u in r["unidades"]], [1, 2, 3, 4])
        self.assertEqual(de(r, 1)["puestos"], [1, 5])
        self.assertEqual(de(r, 1)["ordenos"], 200)

    def test_una_sala_cargada_con_menos_puestos_no_calcula_y_lo_dice(self):
        r = analizar(sala_pareja(range(1, 13)), sala="convencional", lados=2, puestos_por_lado=4)
        self.assertEqual(r["unidades"], [])
        self.assertIn("puesto 12", r["problema_sala"])
        self.assertIn("4 puestos", r["problema_sala"])

    def test_una_sala_cargada_con_demasiados_puestos_no_calcula(self):
        r = analizar(sala_pareja(range(1, 9)), sala="convencional", lados=2, puestos_por_lado=30)
        self.assertEqual(r["unidades"], [])
        self.assertIn("puesto 8", r["problema_sala"])

    def test_un_puesto_que_no_existe_suelto_no_traba_todo(self):
        filas = sala_pareja(range(1, 9)) + [fila(puesto=99)]
        r = analizar(filas, sala="convencional", lados=2, puestos_por_lado=4)
        self.assertIsNone(r["problema_sala"])
        self.assertEqual(len(r["unidades"]), 4)
        self.assertTrue(any("1 ordeño" in a for a in r["avisos"]), r["avisos"])

    def test_se_descartan_las_medidas_imposibles(self):
        filas = [fila(duracion_s=20), fila(duracion_s=5000), fila(esperado=1.0), fila(kg=40.0), fila(conductividad=0),
                 fila(cond_valida=0), fila(flujo_medio=0), fila(flujo_0_15=0)]
        medidas = de(analizar(filas), 1)["medidas"]
        self.assertEqual(medidas["duracion"]["n"], 6)
        self.assertEqual(medidas["leche"]["n"], 6)
        self.assertEqual(medidas["conductividad"]["n"], 6)
        self.assertEqual(medidas["flujo_medio"]["n"], 7)
        self.assertEqual(medidas["flujo_0_15"]["n"], 8)

    def test_los_ordenos_del_comodin_no_cuentan_para_la_leche(self):
        filas = sala_pareja(range(1, 12)) + [fila(puesto=2, animal=999, comodin=1, kg=20.0)]
        medidas = de(analizar(filas), 2)["medidas"]
        self.assertEqual(medidas["leche"]["n"], 100)
        self.assertEqual(medidas["bloqueos"]["n"], 101)


class Comparacion(unittest.TestCase):
    def test_sin_nada_raro_todas_las_unidades_tienen_100(self):
        r = analizar(sala_pareja(range(1, 12)))
        self.assertEqual({u["puntaje"] for u in r["unidades"]}, {100})
        self.assertEqual(r["medidas"]["bloqueos"]["tipica"], 0)

    def test_lo_esperado_es_lo_que_hacen_sus_vacas_en_las_otras_unidades(self):
        r = analizar(sala_pareja(range(1, 12), regla=en(1, flujo_medio=2.0)))
        medida = de(r, 1)["medidas"]["flujo_medio"]
        self.assertEqual((medida["obs"], medida["esp"]), (2.0, 2.5))

    def test_lo_esperado_se_dice_al_nivel_que_tuvo_la_sala_en_el_periodo(self):
        # La sala entera bloqueaba en la primera mitad de la ventana y casi nada en la segunda. Promediando toda la ventana
        # daría «se esperaba 50 %», pero en la segunda mitad una unidad típica no bloquea: contra eso se compara.
        def bajo_toda_la_sala(datos, vaca, puesto, vez):
            primera_mitad = datos["dia"] < DIAS // 2
            datos["duracion_s"] = 400 if primera_mitad else 300
            if primera_mitad or (puesto == 3 and vaca <= 4):
                datos["bloqueos"] = 1
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=bajo_toda_la_sala),
                     desde=DESDE + datetime.timedelta(days=DIAS // 2))
        self.assertEqual(perdidas(r, 3), {"bloqueos": 20})
        self.assertAlmostEqual(de(r, 3)["perdidas"][0]["esp"], 0.0, delta=1)
        self.assertAlmostEqual(de(r, 1)["medidas"]["bloqueos"]["esp"], 0.0, delta=1)
        self.assertAlmostEqual(de(r, 1)["medidas"]["duracion"]["esp"], 300, delta=2)    # también en lo que solo se muestra

    def test_una_vaca_que_patea_no_hunde_a_la_unidad_que_mas_le_toca(self):
        def patea(datos, vaca, puesto, vez):
            if vaca == 3:
                datos.update(patadas=1, flujo_medio=1.2)
        filas = sala_pareja(range(1, 12), regla=patea) + [
            fila(puesto=2, animal=3, patadas=1, flujo_medio=1.2, dia=d % DIAS) for d in range(60)]
        r = analizar(filas)
        self.assertEqual(de(r, 2)["medidas"]["patadas"]["obs"], 43.75)
        self.assertEqual({u["puntaje"] for u in r["unidades"]}, {100})

    def test_una_unidad_muy_rota_no_ensucia_lo_esperado_de_las_demas(self):
        # La vaca 99 cae casi siempre en la unidad rota: su promedio a secas diría que se bloquea sola.
        filas = sala_pareja(range(1, 7), regla=en(6, bloqueos=1))
        filas += [fila(puesto=6, animal=99, bloqueos=1, dia=d % DIAS) for d in range(30)]
        filas += [fila(puesto=1, animal=99, dia=d % DIAS) for d in range(6)]
        r = analizar(filas)
        self.assertAlmostEqual(de(r, 1)["medidas"]["bloqueos"]["esp"], 0.0, delta=0.5)
        self.assertEqual({u["unidad"] for u in r["unidades"] if u["perdidas"]}, {6})

    def test_las_patadas_del_comodin_se_comparan_con_la_sala(self):
        filas = sala_pareja(range(1, 12)) + [fila(puesto=2, animal=999, comodin=1, patadas=1, dia=d % DIAS)
                                             for d in range(10)]
        self.assertEqual(perdidas(analizar(filas), 2), {"patadas": 10})


class Puntaje(unittest.TestCase):
    def test_la_unidad_que_bloquea_queda_primera_y_pierde_el_peso_entero(self):
        def bloquea(datos, vaca, puesto, vez):
            if puesto == 3 and vez % 5:
                datos["bloqueos"] = 2
        r = analizar(sala_pareja(range(1, 12), regla=bloquea))
        peor = r["unidades"][0]
        self.assertEqual((peor["unidad"], peor["puntaje"]), (3, 80))
        self.assertEqual(perdidas(r, 3), {"bloqueos": 20})
        self.assertEqual(peor["perdidas"][0]["obs"], 80.0)
        self.assertEqual(peor["medidas"]["bloqueos"]["total"], 160)
        self.assertEqual({u["puntaje"] for u in r["unidades"][1:]}, {100})

    def test_los_puntos_crecen_con_lo_que_se_pasa_de_la_tolerancia(self):
        def una_de_cada_veinte(datos, vaca, puesto, vez):
            if puesto == 3 and vez == 0:
                datos["bloqueos"] = 1

        def una_de_cada_cuarenta(datos, vaca, puesto, vez):
            if puesto == 3 and vez == 0 and vaca <= 5:
                datos["bloqueos"] = 1
        # 5 % contra 0 %: se pasa 5 puntos de una tolerancia de 3 -> 20 x (5 - 3) / 6 = 7 puntos
        self.assertEqual(perdidas(analizar(sala_pareja(range(1, 12), veces=20, regla=una_de_cada_veinte)), 3),
                         {"bloqueos": 7})
        self.assertEqual(perdidas(analizar(sala_pareja(range(1, 12), veces=20, regla=una_de_cada_cuarenta)), 3), {})

    def test_lo_que_las_unidades_varian_normalmente_no_resta(self):
        def desparejas(datos, vaca, puesto, vez):
            limite = 5 if puesto == 13 else 2 + puesto % 3          # 10, 15 y 20 % en las demás, 25 % en la 13
            if vez < limite:
                datos["deslizamientos"] = 1
        r = analizar(sala_pareja(range(1, 14), veces=20, regla=desparejas))
        self.assertEqual({u["puntaje"] for u in r["unidades"]}, {100})

    def test_la_leche_resta_si_sale_de_mas_o_de_menos(self):
        def leche(datos, vaca, puesto, vez):
            datos["kg"] = {2: 14.0, 5: 8.0}.get(puesto, 10.0)
        r = analizar(sala_pareja(range(1, 12), regla=leche))
        self.assertEqual((perdidas(r, 2), perdidas(r, 5)), ({"leche": 20}, {"leche": 20}))
        self.assertEqual(de(r, 2)["perdidas"][0]["obs"], 140.0)

    def test_el_flujo_solo_resta_si_baja_y_cuenta_el_peor_de_los_dos(self):
        def flujo(datos, vaca, puesto, vez):
            if puesto == 2:
                datos["flujo_pico"] = 3.0
            if puesto == 4:
                datos.update(flujo_medio=3.5, flujo_pico=5.0)
        r = analizar(sala_pareja(range(1, 12), regla=flujo))
        self.assertEqual(perdidas(r, 2), {"flujo": 20})
        self.assertEqual(de(r, 2)["perdidas"][0]["medida"], "flujo_pico")
        self.assertEqual(perdidas(r, 4), {})

    def test_la_conductividad_resta_para_los_dos_lados(self):
        def conductividad(datos, vaca, puesto, vez):
            datos["conductividad"] = {2: 106, 3: 94}.get(puesto, 100)
        r = analizar(sala_pareja(range(1, 12), regla=conductividad))
        self.assertEqual((perdidas(r, 2), perdidas(r, 3)), ({"conductividad": 10}, {"conductividad": 10}))

    def test_el_error_de_medidor_solo_cuenta_en_la_rotativa(self):
        filas = sala_pareja(range(1, 9), regla=en(2, error_medidor=1))
        self.assertEqual(perdidas(analizar(filas), 2), {"error_medidor": 15})
        conv = analizar(filas, sala="convencional", lados=2, puestos_por_lado=4)
        self.assertNotIn("error_medidor", [f["clave"] for f in conv["factores"]])
        self.assertEqual({u["puntaje"] for u in conv["unidades"]}, {100})

    def test_el_puntaje_nunca_baja_de_cero(self):
        todo_mal = en(1, bloqueos=1, deslizamientos=1, patadas=1, recolocaciones=1, forzada=1, retiro_manual=1,
                      error_medidor=1, kg=15.0, flujo_medio=1.0, flujo_pico=2.0, conductividad=120, bajo_arranque=40)
        r = analizar(sala_pareja(range(1, 12), regla=todo_mal))
        self.assertEqual(de(r, 1)["puntaje"], 0)
        self.assertEqual(sum(perdidas(r, 1).values()), 150)

    def test_el_modo_manual_y_el_retiro_manual_son_un_solo_factor(self):
        def manual(datos, vaca, puesto, vez):
            if puesto == 2:
                datos["retiro_manual" if vez % 2 else "modo_manual"] = 1
        r = analizar(sala_pareja(range(1, 12), regla=manual))
        self.assertEqual(perdidas(r, 2), {"manual": 10})
        self.assertEqual(de(r, 2)["medidas"]["manual"]["obs"], 100.0)

    def test_pesos_y_tolerancias_se_pueden_cambiar(self):
        filas = sala_pareja(range(1, 12), regla=en(3, bloqueos=1))
        self.assertEqual(de(analizar(filas, cfg={"pesos": {"bloqueos": 0}}), 3)["puntaje"], 100)
        self.assertEqual(de(analizar(filas, cfg={"pesos": {"bloqueos": 7}}), 3)["puntaje"], 93)
        self.assertEqual(de(analizar(filas, cfg={"tolerancias": {"bloqueos": 200}}), 3)["puntaje"], 100)

    def test_con_pocos_ordenos_no_hay_puntaje_y_va_al_final(self):
        filas = sala_pareja(range(1, 12)) + sala_pareja([12], vacas=3, regla=en(12, bloqueos=1))
        r = analizar(filas)
        ultima = r["unidades"][-1]
        self.assertEqual((ultima["unidad"], ultima["puntaje"], ultima["ordenos"]), (12, None, 30))
        self.assertEqual(ultima["perdidas"], [])
        self.assertEqual(de(analizar(filas, cfg={"min_ordenos": 20}), 12)["puntaje"], 80)

    def test_los_dias_fuera_del_periodo_no_cuentan(self):
        def solo_el_primer_dia(datos, vaca, puesto, vez):
            if puesto == 4 and datos["dia"] == 0:
                datos["bloqueos"] = 1
        filas = sala_pareja(range(1, 12), veces=60, regla=solo_el_primer_dia)
        self.assertEqual(de(analizar(filas, desde=HASTA - datetime.timedelta(days=1)), 4)["puntaje"], 100)
        self.assertLess(de(analizar(filas), 4)["puntaje"], 100)


class MapaYLados(unittest.TestCase):
    def test_el_mapa_muestra_desde_cuando_falla(self):
        def dos_dias(datos, vaca, puesto, vez):
            if puesto == 4 and datos["dia"] in (2, 3):
                datos["bloqueos"] = 1
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=dos_dias))
        self.assertEqual(r["dias"][0], "2026-11-20")
        self.assertEqual(len(r["dias"]), DIAS)
        mapa = r["mapa"]
        fila_4 = mapa["puntaje"][mapa["unidades"].index(4)]
        self.assertEqual(fila_4, [100, 100, 80, 80, 100, 100, 100, 100, 100, 100])
        self.assertEqual(mapa["medidas"]["bloqueos"][mapa["unidades"].index(4)][2], [100.0, 20])

    def test_lo_que_resta_cada_factor_cada_dia_suma_lo_que_falta_para_100(self):
        """La pantalla dibuja el desglose por factor de cada día a partir del mapa: el peor de los datos de cada factor
        (leche y flujo tienen dos) tiene que sumar exactamente lo que le falta al puntaje de ese día."""
        def todo(datos, vaca, puesto, vez):
            if puesto == 4 and datos["dia"] == 1:
                datos.update(bloqueos=1, retiro_manual=1, forzada=1, patadas=int(vaca % 2 == 0))
            if puesto == 5 and datos["dia"] in (2, 3):              # la leche: una mitad casi sin leche y la otra con la mitad
                datos["kg"] = 0.0 if vaca % 2 else 5.0
            if puesto == 6 and datos["dia"] == 4:                   # flujo medio y pico bajos
                datos.update(flujo_medio=1.0, flujo_pico=1.5)
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=todo))
        mapa = r["mapa"]
        restos = 0
        for fila in range(len(mapa["unidades"])):
            for dia in range(len(r["dias"])):
                puntaje = mapa["puntaje"][fila][dia]
                perdido = sum(max([mapa["medidas"][m][fila][dia][1] for m in f["medidas"]
                                   if m in mapa["medidas"] and mapa["medidas"][m][fila][dia]] or [0]) for f in r["factores"])
                self.assertEqual(puntaje, max(0, 100 - perdido), (mapa["unidades"][fila], dia))
                restos += perdido > 0
        self.assertEqual(restos, 4)          # que de verdad hubo de dónde restar: la 4 el día 1, la 5 los días 2 y 3, la 6 el día 4

    def test_un_dia_con_pocos_ordenos_queda_en_blanco(self):
        r = analizar(sala_pareja(range(1, 12)))          # 10 vacas por unidad y día: menos de 15
        self.assertEqual(set(r["mapa"]["puntaje"][0]), {None})

    def test_en_la_espina_se_dice_si_falla_la_unidad_o_un_puesto(self):
        def resbala(datos, vaca, puesto, vez):
            if puesto in (2, 8, 9) and vez % 2:
                datos["deslizamientos"] = 1
        r = analizar(sala_pareja(range(1, 13), regla=resbala), sala="convencional", lados=2, puestos_por_lado=6)
        self.assertEqual(de(r, 2)["donde"], {"deslizamientos": "ambos"})
        self.assertEqual(de(r, 3)["donde"], {"deslizamientos": [9]})
        self.assertEqual([x["puesto"] for x in de(r, 3)["lados"]], [3, 9])
        self.assertEqual([x["medidas"]["deslizamientos"]["obs"] for x in de(r, 3)["lados"]], [0.0, 50.0])

    def test_la_rotativa_no_tiene_lados(self):
        r = analizar(sala_pareja(range(1, 12)))
        self.assertEqual(de(r, 1)["lados"], [])


def en_su_lado(por_lado):
    """El lado que registra DelPro para cada puesto en una sala de `por_lado` puestos por lado."""
    def regla(datos, vaca, puesto, vez):
        datos["lado"] = (puesto - 1) // por_lado + 1
    return regla


class LadosRegistrados(unittest.TestCase):
    def test_puestos_por_lado_de_mas_se_nota_en_el_lado_que_registra_delpro(self):
        # La sala es de 2 x 4 y está cargada como 2 x 5: sin mirar el lado juntaría el puesto 1 con el 6.
        r = analizar(sala_pareja(range(1, 9), regla=en_su_lado(4)), sala="convencional", lados=2, puestos_por_lado=5)
        self.assertEqual(r["unidades"], [])
        self.assertIn("2 lados × 5 puestos", r["problema_sala"])
        self.assertIn("lado 1 en los puestos 1 a 4", r["problema_sala"])
        self.assertIn("lado 2 en los puestos 5 a 8", r["problema_sala"])

    def test_un_lado_mal_anotado_no_traba_una_sala_bien_cargada(self):
        filas = sala_pareja(range(1, 9), regla=en_su_lado(4)) + [fila(puesto=2, lado=2)]
        r = analizar(filas, sala="convencional", lados=2, puestos_por_lado=4)
        self.assertIsNone(r["problema_sala"])
        self.assertEqual(len(r["unidades"]), 4)


class SinLeche(unittest.TestCase):
    def test_una_unidad_que_nunca_saca_leche_no_queda_con_100(self):
        r = analizar(sala_pareja(range(1, 12), regla=en(3, kg=0.0)))
        self.assertEqual(perdidas(r, 3), {"leche": 20})
        perdida = de(r, 3)["perdidas"][0]
        self.assertEqual((perdida["medida"], perdida["obs"], perdida["esp"]), ("sin_leche", 100.0, 0.0))

    def test_los_ordenos_casi_sin_leche_restan_aunque_el_resto_salga_bien(self):
        def casi_nada(datos, vaca, puesto, vez):
            if puesto == 3 and vez < 4:                                  # 4 de cada 10 ordeños
                datos["kg"] = 1.0
        r = analizar(sala_pareja(range(1, 12), regla=casi_nada))
        self.assertEqual(perdidas(r, 3), {"leche": 20})
        medidas = de(r, 3)["medidas"]
        self.assertEqual((medidas["sin_leche"]["obs"], medidas["leche"]["obs"]), (40.0, 100.0))

    def test_tener_menos_que_la_sala_no_resta(self):
        def en_las_demas(datos, vaca, puesto, vez):
            if puesto != 5 and vez == 0:
                datos["kg"] = 0.0
        r = analizar(sala_pareja(range(1, 12), regla=en_las_demas))
        self.assertEqual(de(r, 5)["medidas"]["sin_leche"]["obs"], 0.0)
        self.assertEqual({u["puntaje"] for u in r["unidades"]}, {100})

    def test_de_una_vaca_sin_identificar_solo_cuenta_si_no_salio_nada(self):
        filas = sala_pareja(range(1, 12)) + [fila(puesto=2, animal=999, comodin=1, kg=1.0),
                                             fila(puesto=2, animal=999, comodin=1, kg=None)]
        medida = de(analizar(filas), 2)["medidas"]["sin_leche"]
        self.assertEqual((medida["n"], medida["total"]), (102, 1))


class UnidadesSinOrdenos(unittest.TestCase):
    def avisos(self, r):
        return [a for a in r["avisos"] if "ningún ordeño" in a]

    def test_en_la_rotativa_se_listan_y_se_avisan(self):
        r = analizar(sala_pareja([1, 2, 3, 5]), puestos=7)
        self.assertEqual(sorted(u["unidad"] for u in r["unidades"]), [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual((de(r, 4)["ordenos"], de(r, 4)["puntaje"]), (0, None))
        self.assertIn("4, 6 y 7", self.avisos(r)[0])
        self.assertIn("9 a 12 y 14", self.avisos(analizar(sala_pareja([1, 2, 3, 4, 5, 6, 7, 8, 13]), puestos=14))[0])

    def test_en_la_espina_la_unidad_sin_ordenos_tiene_sus_dos_puestos(self):
        r = analizar(sala_pareja([1, 2, 4, 5, 6, 8]), sala="convencional", lados=2, puestos_por_lado=4)
        self.assertEqual((de(r, 3)["puestos"], de(r, 3)["ordenos"]), ([3, 7], 0))
        self.assertIn("unidad 3", self.avisos(r)[0])

    def test_con_todas_ordenando_no_hay_aviso(self):
        self.assertEqual(self.avisos(analizar(sala_pareja(range(1, 6)), puestos=5)), [])

    def test_si_en_el_periodo_no_hubo_ningun_ordeno_no_lista_unidades(self):
        filas = [f for f in sala_pareja(range(1, 5)) if f[unidades.COLUMNAS.index("dia")] < 5]
        r = analizar(filas, desde=DESDE + datetime.timedelta(days=5))
        self.assertEqual((r["unidades"], r["mapa"]["unidades"]), ([], []))
        self.assertEqual(self.avisos(r), [])


class PocosSucesos(unittest.TestCase):
    def test_dos_sucesos_sueltos_no_culpan_a_una_unidad_pero_tres_si(self):
        def sueltos(cuantas):
            def regla(datos, vaca, puesto, vez):
                if puesto == 3 and vez == 0 and vaca <= cuantas:
                    datos.update(bloqueos=1, patadas=1)
            return regla
        con = lambda cuantas: perdidas(analizar(sala_pareja(range(1, 12), vacas=5, regla=sueltos(cuantas))), 3)
        self.assertEqual(con(2), {})                                     # 2 de 50 ordeños puede ser casualidad
        self.assertEqual(con(3), {"bloqueos": 10, "patadas": 10})

    def test_con_dos_en_cada_puesto_no_se_dice_que_falla_en_los_dos(self):
        def repartidos(datos, vaca, puesto, vez):
            if puesto in (3, 9) and vez == 0 and vaca <= 2:
                datos["deslizamientos"] = 1
        r = analizar(sala_pareja(range(1, 13), vacas=5, regla=repartidos), sala="convencional", lados=2,
                     puestos_por_lado=6)
        self.assertEqual(perdidas(r, 3), {"deslizamientos": 3})
        self.assertEqual(de(r, 3)["donde"], {"deslizamientos": "repartido"})


class DondeYMapa(unittest.TestCase):
    def test_si_los_dos_puestos_se_apartan_al_reves_no_es_la_unidad(self):
        def al_reves(datos, vaca, puesto, vez):
            datos["kg"] = {3: 15.0, 9: 8.0}.get(puesto, 10.0)
        r = analizar(sala_pareja(range(1, 13), regla=al_reves), sala="convencional", lados=2, puestos_por_lado=6)
        self.assertEqual(perdidas(r, 3), {"leche": 20})
        self.assertEqual(de(r, 3)["donde"], {"leche": "opuestos"})

    def test_el_mapa_no_se_rompe_si_la_unica_con_puntaje_no_tiene_una_medida(self):
        def sin_conductividad(datos, vaca, puesto, vez):
            if puesto == 1:
                datos["conductividad"] = None
        filas = sala_pareja(range(1, 4), vacas=20, regla=sin_conductividad)
        filas += [fila(puesto=1, animal=1 + k % 20, conductividad=None, dia=k % DIAS) for k in range(100)]
        r = analizar(filas, cfg={"min_ordenos": 250})
        self.assertEqual([u["unidad"] for u in r["unidades"] if u["puntaje"] is not None], [1])
        self.assertEqual(r["medidas"]["conductividad"]["tipica"], 100)
        self.assertIn("conductividad", r["mapa"]["medidas"])


class Tiempos(unittest.TestCase):
    """«Duración promedio del ordeño» y «Tiempo total de ordeño»: se miran día por día y no restan puntos. Cada celda es
    `[valor, 0, ordeños con duración]` (el promedio, en segundos) o `[valor, 0, ordeños, sin duración]` (el total, en
    horas)."""

    def celdas(self, resultado, medida, unidad):
        return resultado["mapa"]["medidas"][medida][resultado["mapa"]["unidades"].index(unidad)]

    def test_el_mapa_trae_el_promedio_y_el_total_de_cada_unidad_por_dia(self):
        def lenta(datos, vaca, puesto, vez):
            if puesto == 3 and datos["dia"] == 1:
                datos["duracion_s"] = 360
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=lenta))      # 20 ordeños por unidad y día
        self.assertEqual(self.celdas(r, "duracion", 3)[:2], [[300.0, 0, 20], [360.0, 0, 20]])
        self.assertEqual(self.celdas(r, "tiempo_total", 3)[:2], [[1.667, 0, 20, 0], [2.0, 0, 20, 0]])   # 20 × 360 s = 2 h
        self.assertEqual(set(r["mapa"]["puntaje"][r["mapa"]["unidades"].index(3)]), {100})          # tardar no resta
        self.assertEqual((r["medidas"]["duracion"]["nombre"], r["medidas"]["duracion"]["puntua"]),
                         ("Duración promedio del ordeño", False))
        total = r["medidas"]["tiempo_total"]
        self.assertEqual((total["nombre"], total["unidad"], total["puntua"], total["por_dia"]),
                         ("Tiempo total de ordeño", "h", False, True))

    def test_en_la_espina_el_total_suma_los_dos_puestos_de_la_unidad(self):
        r = analizar(sala_pareja(range(1, 9), veces=20), sala="convencional", lados=2, puestos_por_lado=4)
        self.assertEqual(self.celdas(r, "tiempo_total", 1)[0], [3.333, 0, 40, 0])     # 2 puestos × 20 × 300 s

    def test_si_faltan_muchas_duraciones_el_total_queda_en_blanco_y_el_promedio_no(self):
        def sin_fin(datos, vaca, puesto, vez):
            if puesto == 2 and datos["dia"] == 0 and vaca <= 2:                     # 4 de 20 sin duración
                datos["duracion_s"] = None
            if puesto == 5 and datos["dia"] == 0 and vaca == 1 and vez < DIAS:      # 1 de 20
                datos["duracion_s"] = None
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=sin_fin))
        self.assertIsNone(self.celdas(r, "tiempo_total", 2)[0])                     # una suma a medias parecería poco uso
        self.assertEqual(self.celdas(r, "duracion", 2)[0], [300.0, 0, 16])
        self.assertEqual(self.celdas(r, "tiempo_total", 5)[0], [1.667, 0, 20, 1])

    def test_a_los_ordenos_sin_duracion_el_total_les_cuenta_el_promedio_de_los_demas(self):
        # Sumando solo lo que hay, a la que le faltan unos pocos fines parece que se usó menos (con 8 de 100 sin fin, el
        # mapa la pintaba como a una que ordeñó un 8 % menos).
        def disparejas(datos, vaca, puesto, vez):
            if puesto == 4:
                datos["duracion_s"] = None if vez == 0 and vaca == 1 else 360 if vaca % 2 else 240
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=disparejas))
        n, sin = 20, 1
        con = [360 if v % 2 else 240 for v in range(1, 11) for k in range(2) if not (k == 0 and v == 1)]
        self.assertEqual(len(con), n - sin)
        self.assertEqual(self.celdas(r, "tiempo_total", 4)[0], [round(sum(con) / len(con) * n / 3600, 3), 0, n, sin])

    def test_un_dia_con_pocos_ordenos_no_tiene_promedio_pero_si_total(self):
        r = analizar(sala_pareja(range(1, 12)))                                     # 10 ordeños por unidad y día
        self.assertIsNone(self.celdas(r, "duracion", 1)[0])
        self.assertEqual(self.celdas(r, "tiempo_total", 1)[0], [0.833, 0, 10, 0])   # poco uso es justo lo que se mira

    def test_sin_ninguna_duracion_no_se_ofrecen_los_tiempos(self):
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=lambda datos, *_: datos.update(duracion_s=None)))
        self.assertNotIn("duracion", r["mapa"]["medidas"])
        self.assertNotIn("tiempo_total", r["mapa"]["medidas"])
        self.assertNotIn("tiempo_total", r["medidas"])

    # ------------------------------------------------------------ un día que no está entero
    @staticmethod
    def sin_estos(cuales):
        """Regla que deja afuera los ordeños que cumplan `cuales(dia, vaca, puesto, vez)`."""
        def regla(datos, vaca, puesto, vez):
            if cuales(datos["dia"], vaca, puesto, vez):
                datos["dia"] = None
        return regla

    def test_un_dia_a_medio_cargar_no_tiene_tiempo_total_y_se_avisa(self):
        # Un backup sacado durante el día trae una parte de los ordeños: el total de todas las unidades se vería bajo.
        # Del dom 29/11 quedan 6 de los 20 de cada unidad, y ninguno de la 5.
        ultimo = DIAS - 1
        r = analizar(sala_pareja(range(1, 12), veces=20,
                                 regla=self.sin_estos(lambda dia, vaca, puesto, vez: dia == ultimo and (vaca > 3 or puesto == 5))))
        self.assertEqual([c[ultimo] for c in r["mapa"]["medidas"]["tiempo_total"]], [None] * 11)      # ni 0 h para la 5
        self.assertEqual(self.celdas(r, "tiempo_total", 3)[0], [1.667, 0, 20, 0])
        self.assertIn("El dom 29/11 está incompleto (la sala tiene menos del 80 % de los ordeños de un día normal): "
                      "no entra en el tiempo total de ordeño.", r["avisos"])

    def test_dos_dias_incompletos_se_avisan_juntos(self):
        r = analizar(sala_pareja(range(1, 12), veces=20,
                                 regla=self.sin_estos(lambda dia, vaca, puesto, vez: dia in (0, 9) and vaca > 3)))
        self.assertIn("El vie 20/11 y el dom 29/11 están incompletos (la sala tiene menos del 80 % de los ordeños de un "
                      "día normal): no entran en el tiempo total de ordeño.", r["avisos"])

    def test_un_dia_con_la_mayoria_de_los_ordenos_si_cuenta(self):
        r = analizar(sala_pareja(range(1, 12), veces=20,                                   # 17 de 20: el 85 %
                                 regla=self.sin_estos(lambda dia, vaca, puesto, vez: dia == 9 and vaca <= 3 and vez >= DIAS)))
        self.assertEqual(self.celdas(r, "tiempo_total", 3)[9], [1.417, 0, 17, 0])
        self.assertFalse([a for a in r["avisos"] if "incompleto" in a], r["avisos"])

    def test_una_unidad_parada_en_un_dia_completo_tiene_cero_horas(self):
        r = analizar(sala_pareja(range(1, 12), veces=20,
                                 regla=self.sin_estos(lambda dia, vaca, puesto, vez: puesto == 7 and dia < 3)))
        self.assertEqual(self.celdas(r, "tiempo_total", 7)[:4], [[0.0, 0, 0, 0]] * 3 + [[1.667, 0, 20, 0]])
        self.assertEqual(self.celdas(r, "duracion", 7)[0], None)                           # sin ordeños no hay promedio

    def test_la_que_no_ordeno_en_todo_el_periodo_queda_en_blanco_y_no_en_cero(self):
        r = analizar(sala_pareja(range(1, 12), veces=20), puestos=12)
        self.assertEqual(self.celdas(r, "tiempo_total", 12), [None] * DIAS)

    def test_si_a_casi_todas_les_falta_la_duracion_la_parada_no_queda_en_cero(self):
        # El 0:00 sería casi el único número del día: la media del tambo y la mediana de la sala darían 0:00 h.
        def regla(datos, vaca, puesto, vez):
            if datos["dia"] == 9:
                if puesto == 5:
                    datos["dia"] = None
                elif vaca <= 3 and vez < DIAS:                      # 3 de 20 sin duración: ninguna tiene total
                    datos["duracion_s"] = None
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=regla))
        self.assertEqual([c[9] for c in r["mapa"]["medidas"]["tiempo_total"]], [None] * 11)
        self.assertEqual(self.celdas(r, "tiempo_total", 3)[0], [1.667, 0, 20, 0])

    def test_un_cambio_de_nivel_del_rodeo_no_deja_dias_completos_sin_total(self):
        # La Martina pasó de unos 2.450 a 3.070 ordeños por día: contra la mediana de toda la ventana, días enteros de
        # antes del salto salían como incompletos. Cada día se compara contra los días cercanos.
        def regla(datos, vaca, puesto, vez):
            datos["dia"] = vez % 28
            if datos["dia"] < 8 and vez >= 3 * 28:                  # los primeros 8 días, 15 ordeños por unidad y no 20
                datos["dia"] = None
        filas = sala_pareja(range(1, 12), vacas=5, veces=4 * 28, regla=regla)
        agregado = unidades.agregar(unidades.COLUMNAS, filas, "rotativa", 28)
        r = unidades.analizar(agregado, DESDE, DESDE, DESDE + datetime.timedelta(days=27), None)
        self.assertEqual(self.celdas(r, "tiempo_total", 3)[:9], [[1.25, 0, 15, 0]] * 8 + [[1.667, 0, 20, 0]])
        self.assertFalse([a for a in r["avisos"] if "incompleto" in a], r["avisos"])

    # ------------------------------------------------------------ los cortes
    def test_con_18_de_20_hay_total_y_con_17_no(self):
        def sin_fin(datos, vaca, puesto, vez):
            if datos["dia"] == 0 and vez < DIAS and vaca <= {2: 3, 4: 2}.get(puesto, 0):
                datos["duracion_s"] = None
        r = analizar(sala_pareja(range(1, 12), veces=20, regla=sin_fin))
        self.assertIsNone(self.celdas(r, "tiempo_total", 2)[0])                             # 17 de 20
        self.assertEqual(self.celdas(r, "tiempo_total", 4)[0], [1.667, 0, 20, 2])           # 18 de 20

    def test_el_promedio_pide_15_ordenos_y_10_con_duracion(self):
        def regla(datos, vaca, puesto, vez):
            if (puesto == 1 and vaca <= 5) or (puesto == 2 and vaca <= 6):                  # 10 y 9 con duración, de 15
                datos["duracion_s"] = None
            if puesto == 3 and vaca == 15:                                                  # 14 ordeños
                datos["dia"] = None
        r = analizar(sala_pareja(range(1, 12), vacas=15, regla=regla))
        self.assertEqual(self.celdas(r, "duracion", 1)[0], [300.0, 0, 10])
        self.assertIsNone(self.celdas(r, "duracion", 2)[0])
        self.assertIsNone(self.celdas(r, "duracion", 3)[0])
        self.assertEqual(self.celdas(r, "tiempo_total", 3)[0], [1.167, 0, 14, 0])           # el total no pide mínimo


class TotalesDeLaSala(unittest.TestCase):
    """`totales`: todos los ordeños juntos, sin separar por unidad (lo usa «Comparar tambos»)."""

    def totales(self, filas, sala="rotativa"):
        return unidades.totales(unidades.COLUMNAS, filas, sala)

    def test_suma_cada_medida_sobre_los_ordenos_que_la_tienen(self):
        r = self.totales([fila(deslizamientos=2, kg=12.0), fila(bloqueos=1, kg=8.0, puesto=2),
                          fila(duracion_s=None, flujo_medio=0, puesto=3)])
        self.assertEqual(r["ordenos"], 3)
        self.assertEqual(r["medidas"]["deslizamientos"], [3, 100.0])      # 100 por ordeño en que pasó, no por cada vez
        self.assertEqual(r["medidas"]["bloqueos"], [3, 100.0])
        self.assertEqual(r["medidas"]["kg"], [3, 30.0])
        self.assertEqual(r["medidas"]["duracion"], [2, 600.0])
        self.assertEqual(r["medidas"]["flujo_medio"], [2, 5.0])            # un 0 de flujo no es un flujo

    def test_lo_que_ningun_ordeno_tiene_no_figura(self):
        r = self.totales([fila(error_medidor=None, conductividad=0)], "convencional")
        self.assertNotIn("error_medidor", r["medidas"])
        self.assertNotIn("conductividad", r["medidas"])

    def test_los_ordenos_sin_puesto_quedan_afuera_como_en_la_pestana(self):
        self.assertEqual(self.totales([fila(puesto=None), fila(puesto=0), fila(puesto=1)])["ordenos"], 1)

    def test_sin_ordenos(self):
        self.assertEqual(self.totales([]), {"ordenos": 0, "medidas": {}})

    def test_da_lo_mismo_que_juntar_las_unidades_de_la_pestana(self):
        filas = sala_pareja(range(1, 5), regla=en(2, deslizamientos=1))
        datos, suma = self.totales(filas)["medidas"]["deslizamientos"]
        de_las_unidades = [u["medidas"]["deslizamientos"] for u in analizar(filas)["unidades"]]
        self.assertEqual(datos, sum(m["n"] for m in de_las_unidades))
        self.assertAlmostEqual(suma / datos, sum(m["obs"] * m["n"] for m in de_las_unidades) / datos, places=6)


COLS_INC_SALA = ["lado", "puesto", "desliz", "patadas", "bloqueos", "recoloc", "retiradas", "ordenos_dia",
                 "ordenos_con_desliz", "ordenos_con_bloqueo", "ordenos_con_esperado", "prod_relativa_pct", "ordenos_forma"]


def incidencias_de(lado, puesto, ordenos=50, **cambios):
    datos = {"lado": lado, "puesto": puesto, "ordenos_dia": ordenos, "ordenos_con_esperado": ordenos, "ordenos_forma": ordenos,
             "prod_relativa_pct": 100.0, **{c: 0 for c in COLS_INC_SALA[2:7]}, "ordenos_con_desliz": 0,
             "ordenos_con_bloqueo": 0}
    datos.update(cambios)
    return [datos[c] for c in COLS_INC_SALA]


class IncidenciasPorUnidad(unittest.TestCase):
    """«Tareas» y la ficha del puesto en la espina: lo de las últimas 24 h, sumando los dos puestos de cada unidad."""

    def juntar(self, filas, lados=2, por_lado=4, compartidas=True):
        return unidades.incidencias_por_unidad(COLS_INC_SALA, filas, lados, por_lado, compartidas)

    def test_junta_el_puesto_p_con_el_de_enfrente(self):
        lista, problema = self.juntar([
            incidencias_de(1, 1, 60, desliz=2, bloqueos=1, ordenos_con_desliz=2, ordenos_con_bloqueo=1,
                           ordenos_con_esperado=50, prod_relativa_pct=100.0),
            incidencias_de(2, 5, 40, desliz=8, patadas=1, recoloc=3, retiradas=2, ordenos_con_desliz=8,
                           ordenos_con_esperado=25, prod_relativa_pct=70.0),
            incidencias_de(1, 2), incidencias_de(2, 7)])
        self.assertIsNone(problema)
        self.assertEqual([u["unidad"] for u in lista], [1, 2, 3])
        una = lista[0]
        self.assertEqual(una["puestos"], [1, 5])
        self.assertEqual([una[c] for c in ("ordenos_dia", "desliz", "patadas", "bloqueos", "recoloc", "retiradas",
                                           "ordenos_con_desliz", "ordenos_con_bloqueo")], [100, 10, 1, 1, 3, 2, 10, 1])
        self.assertAlmostEqual(una["prod_relativa_pct"], 90.0)        # pesada por los ordeños que tenían esperado
        self.assertEqual(lista[1]["puestos"], [2, 6])                 # aunque el de enfrente no tenga ordeños
        self.assertEqual((lista[2]["puestos"], lista[2]["ordenos_dia"]), ([3, 7], 50))

    def test_con_un_corte_no_dice_que_la_sala_esta_mal(self):
        # En las 24 horas solo se había cargado el lado 1 (3 ordeños por puesto); en la semana están los dos.
        filas = [incidencias_de(1, p, 3, ordenos_forma=500) for p in range(1, 5)]
        lista, problema = self.juntar(filas + [incidencias_de(2, p, 0, ordenos_forma=500) for p in range(5, 9)])
        self.assertIsNone(problema)
        self.assertEqual([(u["unidad"], u["puestos"], u["ordenos_dia"]) for u in lista],
                         [(p, [p, p + 4], 3) for p in range(1, 5)])

    def test_la_unidad_sin_ordenos_en_las_24_horas_no_se_lista(self):
        lista, problema = self.juntar([incidencias_de(1, 1), incidencias_de(2, 5),
                                       incidencias_de(1, 3, 0, ordenos_forma=300), incidencias_de(2, 7, 0, ordenos_forma=300)])
        self.assertIsNone(problema)
        self.assertEqual([u["unidad"] for u in lista], [1])

    def test_la_sala_mal_cargada_se_ve_con_la_semana_aunque_hoy_haya_pocos_ordenos(self):
        # Sala de 2 × 4 cargada como 2 × 6: con 4 ordeños por puesto la revisión no llegaba a contarlos y juntaba mal.
        filas = [incidencias_de(1 + (p > 4), p, 4, ordenos_forma=500) for p in range(1, 9)]
        lista, problema = self.juntar(filas, por_lado=6)
        self.assertEqual(lista, [])
        self.assertIn("2 lados × 6 puestos", problema)

    def test_lo_que_no_es_de_la_sala_no_se_le_suma_a_ninguna_unidad(self):
        # Un ordeño suelto anotado en el puesto 9 (la sala tiene 8) y otro en el 0.
        filas = [incidencias_de(1 + (p > 4), p, 100) for p in range(1, 9)]
        lista, problema = self.juntar(filas + [incidencias_de(2, 9, 1, desliz=7), incidencias_de(1, 0, 1, desliz=7)])
        self.assertIsNone(problema)
        self.assertEqual([(u["unidad"], u["desliz"], u["ordenos_dia"]) for u in lista], [(p, 0, 200) for p in range(1, 5)])

    def test_sin_unidades_compartidas_no_se_revisa_la_forma_de_la_sala(self):
        # Cada puesto es su unidad: no importa cuántos puestos por lado estén cargados.
        lista, problema = self.juntar([incidencias_de(1, p) for p in (1, 9, 40)], compartidas=False)
        self.assertIsNone(problema)
        self.assertEqual([u["unidad"] for u in lista], [1, 9, 40])

    def test_sin_unidades_compartidas_cada_puesto_es_su_unidad(self):
        lista, problema = self.juntar([incidencias_de(1, 1, desliz=2), incidencias_de(2, 5, desliz=3)],
                                      compartidas=False)
        self.assertIsNone(problema)
        self.assertEqual([(u["unidad"], u["puestos"], u["desliz"]) for u in lista], [(1, [1], 2), (5, [5], 3)])

    def test_con_la_sala_mal_cargada_no_se_junta_nada(self):
        filas = [incidencias_de(1 + (p > 30), p) for p in range(1, 61)]
        lista, problema = self.juntar(filas, por_lado=4)
        self.assertEqual(lista, [])
        self.assertIn("2 lados × 4 puestos", problema)
        self.assertIn("puesto 60", problema)

    def test_sin_dato_de_esperado_no_inventa_la_produccion(self):
        lista, _ = self.juntar([incidencias_de(1, 1, ordenos_con_esperado=0, prod_relativa_pct=None),
                                incidencias_de(2, 5, ordenos_con_esperado=0, prod_relativa_pct=None)])
        self.assertIsNone(lista[0]["prod_relativa_pct"])


if __name__ == "__main__":
    unittest.main()
