"""Ponerle el número de la vaca a las pasadas de la cámara cruzando las horas con las lecturas de la puerta de selección de DelPro.

Sin red ni base: las lecturas de DelPro son de mentira (armadas acá con una semilla fija) y la base de eventos va a una carpeta temporal.
Se mide lo que importa: que casi nunca se ponga un número equivocado, y que ante la duda no se ponga ninguno.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_identificacion -v
"""
import datetime
import json
import math
import os
import random
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

import pyodbc

import db
import ia_analiticas
import ia_eventos
import ia_identificacion as ident
import rebano

TAMBO = "ponderosa"
AHORA = datetime.datetime(2026, 12, 13, 8, 0, 0)
BASE = ident.segundos(datetime.datetime(2026, 12, 13, 6, 0, 0))     # el ordeño de mentira empieza a las 6
PRIMERA_LECTURA = 50000                                              # el número de evento (OID) de la primera lectura de mentira


def animal_de(oid: int) -> int:
    """Qué vaca era cada lectura de mentira."""
    return oid - PRIMERA_LECTURA + 1000


def escenario(semilla=1, n=300, desfase=41.4, ruido=0.7, cobertura=1.0, falsas=0.0, referencia="corte"):
    """`(lecturas, pasadas, verdad)`: `n` vacas que pasan por la puerta separadas como en el tambo real (mediana de 5 s, algunas pegadas y
    otras muy espaciadas), y la cámara viendo a cada una `desfase` segundos más tarde (con `ruido` de desvío, redondeado al segundo, como las
    horas de la cámara). `verdad[i]` es el número de evento de la lectura de la pasada `i` (None si es una falsa)."""
    azar = random.Random(semilla)
    lecturas, pasadas, t = [], [], BASE
    for i in range(n):
        t += max(0.75, azar.lognormvariate(1.6, 0.85))
        lectura = t - (3.0 + azar.expovariate(1 / 3.0))
        lecturas.append(ident.Lectura(PRIMERA_LECTURA + i, t, lectura, animal_de(PRIMERA_LECTURA + i), 1 + i % 2, True))
        if azar.random() < cobertura:
            c = (t if referencia == "corte" else lectura) + desfase + azar.gauss(0, ruido)
            pasadas.append((round(c), PRIMERA_LECTURA + i))
    for _ in range(int(falsas * len(pasadas))):
        pasadas.append((round(azar.uniform(BASE, t) + desfase), None))
    pasadas.sort(key=lambda p: p[0])
    return lecturas, [p[0] for p in pasadas], [p[1] for p in pasadas]


def contar(cruce, verdad) -> tuple:
    """`(con número, bien puestos)`."""
    puestos = bien = 0
    for v, (estado, lectura, _) in zip(verdad, cruce.resultados):
        if estado == "identificada":
            puestos += 1
            bien += lectura.oid == v
    return puestos, bien


def estados(cruce) -> dict:
    cuenta = {}
    for r in cruce.resultados:
        cuenta[r[0]] = cuenta.get(r[0], 0) + 1
    return cuenta


# ---------------------------------------------------------------------------------------------------------------- los ordeños
class LosOrdenos(unittest.TestCase):
    def test_sin_pasadas_no_hay_ordenos(self):
        self.assertEqual(ident.ordenos([]), [])

    def test_un_hueco_largo_parte_el_ordeno(self):
        horas = [0, 10, 20, 20 + ident.HUECO_ORDENO_S + 1, 20 + ident.HUECO_ORDENO_S + 5, 100000]
        self.assertEqual(ident.ordenos(horas), [(0, 3), (3, 5), (5, 6)])

    def test_un_hueco_justo_del_largo_permitido_no_lo_parte(self):
        self.assertEqual(ident.ordenos([0, ident.HUECO_ORDENO_S]), [(0, 2)])


# ---------------------------------------------------------------------------------------------------------------- el cruce
class ElCruce(unittest.TestCase):
    def test_encuentra_la_diferencia_de_hora_y_casi_nunca_se_equivoca(self):
        for semilla in (1, 2, 3):
            with self.subTest(semilla=semilla):
                lecturas, pasadas, verdad = escenario(semilla=semilla)
                c = ident.cruzar(pasadas, lecturas)
                self.assertIsNone(c.motivo)
                self.assertAlmostEqual(c.desfase_s, 41.4, delta=0.5)
                self.assertEqual(c.referencia, "corte")
                puestos, bien = contar(c, verdad)
                self.assertGreaterEqual(puestos, 0.5 * len(pasadas), "tiene que identificar la mayoría de las pasadas")
                self.assertGreaterEqual(bien / puestos, 0.97, "de las que identifica, casi todas bien")
                self.assertTrue(0.5 <= c.sigma_s <= 1.5, c.sigma_s)          # el ruido que se puso es 0,7 s más el redondeo al segundo

    def test_con_mas_ruido_identifica_menos_pero_no_se_equivoca_mas(self):
        lecturas, pasadas, verdad = escenario(semilla=3, ruido=1.0)
        c = ident.cruzar(pasadas, lecturas)
        puestos, bien = contar(c, verdad)
        self.assertIsNone(c.motivo)
        self.assertGreaterEqual(puestos, 0.35 * len(pasadas))
        self.assertGreaterEqual(bien / puestos, 0.97)

    def test_con_la_camara_adelantada_o_atrasada(self):
        for desfase in (41.4, -42.0, 0.0, 593.0):
            with self.subTest(desfase=desfase):
                lecturas, pasadas, verdad = escenario(desfase=desfase)
                c = ident.cruzar(pasadas, lecturas)
                self.assertIsNone(c.motivo)
                self.assertAlmostEqual(c.desfase_s, desfase, delta=0.5)
                puestos, bien = contar(c, verdad)
                self.assertGreaterEqual(bien / puestos, 0.97)

    def test_una_diferencia_mas_grande_que_lo_permitido_no_se_busca(self):
        lecturas, pasadas, verdad = escenario(desfase=ident.ia_equipo.DESFASE_MAX_S + 120)
        c = ident.cruzar(pasadas, lecturas)
        self.assertEqual(contar(c, verdad), (0, 0))
        self.assertIsNotNone(c.motivo)

    def test_usa_la_hora_en_que_el_lector_identifico_si_es_la_que_encaja(self):
        lecturas, pasadas, verdad = escenario(referencia="lectura")
        c = ident.cruzar(pasadas, lecturas)
        self.assertIsNone(c.motivo)
        self.assertEqual(c.referencia, "lectura")
        puestos, bien = contar(c, verdad)
        self.assertGreaterEqual(puestos, 0.5 * len(pasadas))
        self.assertGreaterEqual(bien / puestos, 0.97)

    def test_con_detecciones_falsas_de_la_camara(self):
        lecturas, pasadas, verdad = escenario(cobertura=0.7, falsas=0.05)          # la cámara no vio al 30 % y inventó un 5 % de pasadas
        c = ident.cruzar(pasadas, lecturas)
        puestos, bien = contar(c, verdad)
        self.assertIsNone(c.motivo)
        self.assertGreaterEqual(puestos, 0.4 * len(pasadas))
        self.assertGreaterEqual(bien / puestos, 0.95)

    def test_con_muy_pocas_pasadas_no_se_calcula_la_diferencia(self):
        lecturas, pasadas, verdad = escenario(n=ident.MIN_PASADAS_SOLA - 3)
        c = ident.cruzar(pasadas, lecturas)
        self.assertEqual(c.motivo, "pocas_pasadas")
        self.assertEqual(estados(c), {"sin_cruce": len(pasadas)})
        self.assertEqual(contar(c, verdad), (0, 0))

    def test_sin_lecturas_de_la_puerta(self):
        _, pasadas, _ = escenario()
        c = ident.cruzar(pasadas, [])
        self.assertEqual(c.motivo, "sin_lecturas")
        self.assertEqual(estados(c), {"sin_cruce": len(pasadas)})

    def test_pasadas_que_no_tienen_nada_que_ver_no_se_cruzan(self):
        lecturas, _, _ = escenario()
        fin = max(x.corte for x in lecturas)
        for semilla in (1, 2, 3, 4):
            with self.subTest(semilla=semilla):
                azar = random.Random(100 + semilla)
                al_azar = sorted(round(azar.uniform(BASE, fin)) for _ in range(300))
                c = ident.cruzar(al_azar, lecturas)
                self.assertEqual(c.motivo, "no_encaja")
                self.assertNotIn("identificada", estados(c))

    def test_con_muchas_detecciones_falsas_se_sigue_acertando(self):
        for semilla in (1, 2, 3):
            with self.subTest(semilla=semilla):
                lecturas, pasadas, verdad = escenario(semilla=semilla, falsas=0.6)          # por cada 10 pasadas buenas, 6 inventadas
                c = ident.cruzar(pasadas, lecturas)
                puestos, bien = contar(c, verdad)
                self.assertIsNone(c.motivo)
                self.assertGreaterEqual(bien / puestos, 0.90, "sin contar con que la cámara se equivoca se pondrían muchos números a pasadas falsas")

    def test_si_a_la_mayoria_de_las_pasadas_no_le_corresponde_ninguna_lectura_no_se_pone_nada(self):
        for semilla in (1, 2):
            with self.subTest(semilla=semilla):
                lecturas, pasadas, verdad = escenario(semilla=semilla, falsas=1.5)         # hay una diferencia de hora clara, pero 6 de cada 10 pasadas son falsas
                c = ident.cruzar(pasadas, lecturas)
                self.assertEqual(c.motivo, "no_encaja")
                self.assertGreater(c.z, ident.Z_MIN_SOLA, "el pico es claro: lo que lo frena es que casi nada encaja")
                self.assertLess(c.encajan, ident.ENCAJAN_MIN)
                self.assertEqual(contar(c, verdad), (0, 0))

    def test_pasadas_al_azar_de_ordenos_cortos_no_parecen_tener_una_diferencia_de_hora(self):
        # Con poquitas pasadas, cualquier diferencia de hora "se parece" a un pico si se la compara contra todo lo lejano (en un ordeño corto las
        # pasadas y las lecturas dejan de superponerse hacia los costados y el piso baja). Se aísla ese chequeo: se baja el mínimo de pasadas.
        aceptadas = []
        with mock.patch.object(ident, "MIN_PASADAS_SOLA", 1):
            for semilla in range(100):
                azar = random.Random(7000 + semilla)
                lecturas, _, _ = escenario(semilla=semilla, n=azar.choice((40, 80, 160)))
                fin = max(x.corte for x in lecturas)
                for cantidad in (30, 60, 100):
                    al_azar = sorted(round(azar.uniform(BASE, fin)) for _ in range(cantidad))
                    if ident.cruzar(al_azar, lecturas).motivo is None:
                        aceptadas.append((semilla, cantidad))
        self.assertEqual(aceptadas, [])

    def test_con_demasiado_ruido_no_se_asegura_nada(self):
        lecturas, pasadas, verdad = escenario(ruido=3.0)
        c = ident.cruzar(pasadas, lecturas)
        self.assertIn(c.motivo, ("impreciso", "no_encaja"))
        self.assertEqual(contar(c, verdad), (0, 0))

    # ------------------------------------------------------------------------------- el ruido de la cámara y cómo se mira el pico
    def test_con_poco_ruido_el_pico_se_mira_con_una_ventana_angosta_y_con_mucho_con_una_ancha(self):
        # Con poco ruido el pico de coincidencias es finito, y mirarlo con una ventana ancha lo diluye; con mucho ruido es ancho, y una ventana
        # angosta se queda con un pedazo. Se prueban varios anchos y se queda el que más destaca.
        for ruido, ancho in ((0.3, 1.0), (0.7, 1.0), (2.5, 4.0), (3.0, 4.0)):
            for semilla in (1, 2, 3):
                with self.subTest(ruido=ruido, semilla=semilla):
                    lecturas, pasadas, _ = escenario(semilla=semilla, ruido=ruido)
                    tiempos = sorted(x.corte for x in lecturas)
                    elegido = ident._desfase_de_un_pico(pasadas, tiempos, ident.ia_equipo.DESFASE_MAX_S)[3]
                    self.assertEqual(elegido, ancho)

    def test_con_pocas_pasadas_y_mucho_ruido_igual_se_cruza_y_casi_no_se_equivoca(self):
        # La ventana con que se afina empieza ancha cuando el pico es ancho: con una fija, estos ordeños (todos con 2 s de ruido) no se cruzaban.
        for n, semilla in ((100, 2), (150, 1), (150, 4)):
            with self.subTest(pasadas=n, semilla=semilla):
                lecturas, pasadas, verdad = escenario(semilla=semilla, n=n, ruido=2.0, falsas=0.05)
                c = ident.cruzar(pasadas, lecturas)
                self.assertIsNone(c.motivo)
                puestos, bien = contar(c, verdad)
                self.assertGreaterEqual(puestos, 8)
                self.assertGreaterEqual(bien / puestos, 0.90)

    def test_con_mucho_ruido_el_desvio_se_mide_agrandando_la_ventana(self):
        # Con ±4 s de ventana y 3 s de ruido la campana queda cortada y el desvío da de menos (2 en vez de 3): se agranda y se repite.
        medidos = []
        for semilla in (1, 2, 3, 4, 5):
            lecturas, pasadas, _ = escenario(semilla=semilla, n=900, ruido=3.0)
            _, sigma, _ = ident._afinar(pasadas, sorted(x.corte for x in lecturas), 41.4)
            medidos.append(sigma)
        verdadero = (3.0 ** 2 + 1 / 12) ** 0.5                  # el ruido que se puso más el redondeo al segundo
        self.assertAlmostEqual(sorted(medidos)[2], verdadero, delta=0.4, msg=medidos)

    def test_si_dos_diferencias_de_hora_explican_las_pasadas_igual_de_bien_no_se_elige_una_al_azar(self):
        # La misma tropa vuelve a pasar por la puerta 90 s después: hay dos picos iguales, y los números de uno de ellos son de otras vacas.
        # Mirando solo el más alto se ponían números a ciegas (con la semilla 1, 118 pasadas con número y ninguna bien).
        for semilla in (1, 2, 3):
            with self.subTest(semilla=semilla):
                lecturas, pasadas, verdad = escenario(semilla=semilla)
                vuelta = [x._replace(oid=x.oid + 100000, corte=x.corte + 90, lectura=x.lectura + 90, animal=x.animal + 5000) for x in lecturas]
                c = ident.cruzar(pasadas, lecturas + vuelta)
                self.assertEqual(c.motivo, "no_encaja")
                self.assertEqual(contar(c, verdad), (0, 0))

    def test_un_segundo_pico_mucho_mas_bajo_no_impide_cruzar(self):
        for semilla in (1, 2, 3):
            with self.subTest(semilla=semilla):
                lecturas, pasadas, verdad = escenario(semilla=semilla)
                azar = random.Random(semilla)
                eco = [x._replace(oid=x.oid + 100000, corte=x.corte + 90, lectura=x.lectura + 90, animal=x.animal + 5000)
                       for x in lecturas if azar.random() < 0.5]                  # la mitad de la tropa se repite 90 s después
                c = ident.cruzar(pasadas, lecturas + eco)
                self.assertIsNone(c.motivo)
                puestos, bien = contar(c, verdad)
                self.assertGreaterEqual(puestos, 100)
                self.assertGreaterEqual(bien / puestos, 0.97)

    def test_ningun_motivo_de_no_cruzar_se_queda_sin_explicacion(self):
        self.assertEqual(set(ident.MOTIVOS), {"pocas_pasadas", "sin_lecturas", "no_encaja", "impreciso"})
        for texto in ident.MOTIVOS.values():
            self.assertTrue(texto.endswith("."), texto)

    # ------------------------------------------------------------------------------- la diferencia de hora cargada a mano
    def test_con_la_diferencia_cargada_a_mano_alcanzan_menos_pasadas(self):
        for semilla in (1, 2, 3):
            with self.subTest(semilla=semilla):
                lecturas, pasadas, verdad = escenario(semilla=semilla, n=ident.MIN_PASADAS_A_MANO + 2)
                self.assertLess(len(pasadas), ident.MIN_PASADAS_SOLA)
                self.assertEqual(ident.cruzar(pasadas, lecturas).motivo, "pocas_pasadas")                      # sola no podría
                c = ident.cruzar(pasadas, lecturas, desfase_a_mano=41.4)
                self.assertIsNone(c.motivo)
                puestos, bien = contar(c, verdad)
                self.assertGreaterEqual(puestos, 5)
                self.assertEqual(puestos, bien)

    def test_a_mano_tampoco_se_acepta_con_menos_del_minimo(self):
        lecturas, pasadas, _ = escenario(n=ident.MIN_PASADAS_A_MANO - 1)
        self.assertEqual(ident.cruzar(pasadas, lecturas, desfase_a_mano=41.4).motivo, "pocas_pasadas")

    def test_la_diferencia_a_mano_se_afina_con_los_datos(self):
        lecturas, pasadas, verdad = escenario()
        c = ident.cruzar(pasadas, lecturas, desfase_a_mano=42.4)          # un segundo corrida: se acomoda
        self.assertIsNone(c.motivo)
        self.assertAlmostEqual(c.desfase_s, 41.4, delta=0.5)
        puestos, bien = contar(c, verdad)
        self.assertGreaterEqual(bien / puestos, 0.97)

    def test_una_diferencia_a_mano_equivocada_no_pone_ningun_numero(self):
        lecturas, pasadas, verdad = escenario()
        for equivocada in (60.0, -80.0, 46.4, 0.0):
            with self.subTest(a_mano=equivocada):
                c = ident.cruzar(pasadas, lecturas, desfase_a_mano=equivocada)
                self.assertEqual(c.motivo, "no_encaja")
                self.assertEqual(contar(c, verdad), (0, 0))
                self.assertEqual(estados(c), {"sin_cruce": len(pasadas)})

    # ------------------------------------------------------------------------------- a quién se le pone cada número
    def test_una_base_atrasada_no_hace_pensar_que_las_horas_no_encajan(self):
        lecturas, pasadas, verdad = escenario()
        guardadas = lecturas[:100]                      # la copia de DelPro llega hasta la vaca 100: las otras 200 pasadas todavía no tienen su lectura
        c = ident.cruzar(pasadas, guardadas, hasta=guardadas[-1].corte)
        self.assertIsNone(c.motivo, "lo que todavía no llegó a la base no cuenta como pasadas que no encajan")
        puestos, bien = contar(c, verdad)
        self.assertGreaterEqual(puestos, 50)
        self.assertGreaterEqual(bien / puestos, 0.97)
        self.assertGreaterEqual(estados(c)["pendiente"], 190)
        sin_saber = ident.cruzar(pasadas, guardadas)    # sin saber hasta dónde llega la base, 2 de cada 3 pasadas parecen no tener lectura
        self.assertEqual(sin_saber.motivo, "no_encaja")

    def test_una_lectura_no_le_pone_numero_a_dos_pasadas(self):
        lecturas, pasadas, _ = escenario()
        dobles = sorted(pasadas + [p + 1 for p in pasadas[:60]])            # la cámara contó dos veces a las primeras 60
        c = ident.cruzar(dobles, lecturas)
        usadas = [r[1].oid for r in c.resultados if r[0] == "identificada"]
        self.assertGreater(len(usadas), 100)
        self.assertEqual(len(usadas), len(set(usadas)), "una misma lectura quedó en dos pasadas")
        self.assertGreater(estados(c).get("repetida", 0) + estados(c).get("ambigua", 0), 0)

    def test_las_lecturas_sin_numero_o_de_otro_rebano_compiten_pero_no_ponen_numero(self):
        lecturas, pasadas, verdad = escenario()
        mezcladas = [l._replace(animal=None) if i % 10 < 3 else (l._replace(propio=False) if i % 10 == 3 else l)
                     for i, l in enumerate(lecturas)]
        c = ident.cruzar(pasadas, mezcladas)
        cuenta = estados(c)
        self.assertGreater(cuenta["sin_numero"], 20)
        self.assertGreater(cuenta["otro_rebano"], 5)
        for estado, lectura, _ in c.resultados:
            if estado == "identificada":
                self.assertIsNotNone(lectura.animal)
                self.assertTrue(lectura.propio)
        puestos, bien = contar(c, verdad)
        self.assertGreaterEqual(bien / puestos, 0.97)

    def test_una_pasada_sin_lectura_cerca_queda_sin_lectura(self):
        lecturas, pasadas, _ = escenario()
        sola = sorted(pasadas + [round(BASE + 99999)])                      # una pasada a la que nadie le corresponde
        c = ident.cruzar(sola, lecturas)
        self.assertEqual(c.resultados[-1][0], "sin_lectura")

    def test_lo_que_pasa_despues_de_la_ultima_lectura_de_la_base_queda_pendiente(self):
        lecturas, pasadas, verdad = escenario()
        guardadas = lecturas[:250]                                         # DelPro todavía no tiene las últimas 50
        hasta = guardadas[-1].corte
        c = ident.cruzar(pasadas, guardadas, hasta=hasta)
        de_las_ultimas = [r[0] for v, r in zip(verdad, c.resultados) if v >= PRIMERA_LECTURA + 250]
        self.assertEqual(len(de_las_ultimas), 50)
        self.assertEqual(set(de_las_ultimas), {"pendiente"})
        sin_dato = ident.cruzar(pasadas, guardadas)                         # sin saber hasta cuándo llega la base, serían «sin lectura»
        self.assertEqual({r[0] for v, r in zip(verdad, sin_dato.resultados) if v >= PRIMERA_LECTURA + 250}, {"sin_lectura"})

    def test_cada_resultado_es_del_largo_de_las_pasadas_y_la_probabilidad_pasa_el_corte(self):
        lecturas, pasadas, _ = escenario()
        c = ident.cruzar(pasadas, lecturas)
        self.assertEqual(len(c.resultados), len(pasadas))
        for estado, lectura, prob in c.resultados:
            if estado == "identificada":
                self.assertGreaterEqual(prob, ident.PROB_MIN)
                self.assertLessEqual(prob, 1.0)
                self.assertIsInstance(lectura, ident.Lectura)

    def test_el_corte_de_probabilidad_no_se_baja_sin_volver_a_medir(self):
        # Medido con evaluar_identificacion.py contra las lecturas reales: con 0,90 se identifica el 57 a 75 % con 98 a 99 % de aciertos; bajarlo
        # mete números equivocados. Si se cambia, se vuelve a correr esa medición.
        self.assertGreaterEqual(ident.PROB_MIN, 0.90)


# ---------------------------------------------------------------------------------------------------------------- cuánto destaca un pico
class ElDestaqueDelPico(unittest.TestCase):
    """`_destaque(ventanas, centro, k)`: el pico se compara con las ventanas VECINAS, no con todas las lejanas (el piso del histograma no es
    parejo: en un ordeño corto baja hacia los costados). Las listas de acá son armadas a mano, con cuentas que se pueden hacer con lápiz."""
    K, CENTRO = 2, 500

    def vecindad(self):
        return int(ident.VECINDAD_S / ident.BIN_S)

    def test_el_piso_es_el_de_las_ventanas_vecinas_y_no_el_de_todas_las_lejanas(self):
        v = [0] * 1000
        for j in range(1000):
            if 3 * self.K < abs(j - self.CENTRO) <= self.vecindad():
                v[j] = 20 if j % 2 == 0 else 0                 # alrededor del pico el piso vale 10 en promedio, con mucho vaivén (desvío 10)
        v[self.CENTRO] = 30
        pico, z, razon = ident._destaque(v, self.CENTRO, self.K)
        self.assertEqual(pico, 30)
        self.assertAlmostEqual(z, (30 - 10) / 10)               # contra todo lo lejano (que es casi todo ceros) daría más del doble
        self.assertAlmostEqual(razon, 30 / 20, msg="la razón sí es contra la mejor de todas las lejanas")

    def test_la_vecindad_llega_hasta_donde_dice_y_ni_un_casillero_mas(self):
        for distancia, entra in ((self.vecindad(), True), (self.vecindad() + 1, False)):
            with self.subTest(distancia=distancia):
                v = [0] * 1000
                v[self.CENTRO] = 30
                v[self.CENTRO + distancia] = 1000               # un pico de otra cosa
                _, z, _ = ident._destaque(v, self.CENTRO, self.K)
                if entra:
                    self.assertLess(z, 1, "adentro de la vecindad ensucia el piso")
                else:
                    self.assertAlmostEqual(z, 30.0, msg="afuera de la vecindad no cuenta para el piso")

    def test_las_ventanas_pegadas_al_pico_no_cuentan_para_el_piso(self):
        # El propio pico se ve en las ventanas de al lado (se superponen): son parte del pico, no del piso.
        v = [0] * 1000
        for j in range(self.CENTRO - 3 * self.K, self.CENTRO + 3 * self.K + 1):
            v[j] = 25
        v[self.CENTRO] = 30
        _, z, razon = ident._destaque(v, self.CENTRO, self.K)
        self.assertAlmostEqual(z, 30.0)
        self.assertEqual(razon, 30.0)

    def test_si_hay_pocos_vecinos_se_compara_contra_todo_lo_lejano(self):
        v = [0] * 60
        v[0] = 100                                              # lejos del pico (30 casilleros), pero único entre los lejanos
        v[30] = 30
        with mock.patch.object(ident, "VECINDAD_S", 4.0):       # 8 casilleros: solo 4 vecinos, no alcanzan
            _, z, _ = ident._destaque(v, 30, self.K)
        lejos = 60 - (2 * 3 * self.K + 1)
        media = 100 / lejos
        desvio = math.sqrt(100 ** 2 / lejos - media ** 2)
        self.assertAlmostEqual(z, (30 - media) / desvio)

    def test_con_muy_pocas_ventanas_lejanas_no_se_opina(self):
        v = [0] * 20
        v[10] = 5
        self.assertEqual(ident._destaque(v, 10, self.K), (5, 0.0, 0.0))

    def test_un_piso_parejo_y_en_cero_no_da_un_destaque_infinito(self):
        v = [0] * 1000
        v[self.CENTRO] = 30
        _, z, _ = ident._destaque(v, self.CENTRO, self.K)
        self.assertAlmostEqual(z, 30.0, msg="el desvío mínimo es la raíz de la media (con piso 0, se toma 1)")


# ---------------------------------------------------------------------------------------------------------------- qué tan seguro es cada número
def una_lectura(oid, t, animal=None):
    return ident.Lectura(oid, t, t, animal if animal is not None else oid + 1000, 1, True)


class LaProbabilidadDeCadaNumero(unittest.TestCase):
    """`_asignar`: con la diferencia de hora y el desvío ya medidos, a cada pasada le toca la lectura más cercana si es muy probable que sea la suya."""

    T = 1000.0

    def asignar(self, otras):
        """Una pasada en `T` y una lectura justo ahí, más `otras` lecturas (todas a más de 4 s)."""
        lecturas = sorted([una_lectura(1, self.T)] + [una_lectura(10 + i, t) for i, t in enumerate(otras)], key=lambda x: x.corte)
        tiempos = [x.corte for x in lecturas]
        return ident._asignar([self.T], lecturas, tiempos, 0.0, 1.0)[0]

    def test_con_pocas_lecturas_alrededor_una_coincidencia_exacta_alcanza(self):
        otras = [self.T + d for d in range(5, 60, 6)] + [self.T - d for d in range(5, 60, 6)]               # unas 20 en dos minutos
        estado, lectura, prob = self.asignar(otras)
        self.assertEqual((estado, lectura.oid), ("identificada", 1))
        self.assertGreaterEqual(prob, ident.PROB_MIN)

    def test_con_muchas_lecturas_alrededor_la_misma_coincidencia_ya_no_alcanza(self):
        # Donde la puerta lee a una vaca por segundo, que una lectura caiga cerca de la pasada es casi casualidad: se pide más que eso.
        otras = [self.T + d for d in range(5, 60)] + [self.T - d for d in range(5, 60)]                      # ~110 en dos minutos
        estado, lectura, prob = self.asignar(otras)
        self.assertEqual((estado, lectura), ("ambigua", None))
        self.assertLess(prob, ident.PROB_MIN)

    def test_cuanto_mas_densa_la_zona_menos_probable_es_el_mismo_numero(self):
        probabilidades = []
        for cada in (30, 10, 3, 1):
            otras = [self.T + d for d in range(5, 60, cada)] + [self.T - d for d in range(5, 60, cada)]
            probabilidades.append(self.asignar(otras)[2])
        self.assertEqual(probabilidades, sorted(probabilidades, reverse=True))
        self.assertGreater(probabilidades[0] - probabilidades[-1], 0.1)


# ---------------------------------------------------------------------------------------------------------------- las consultas
class FalsaBase:
    """Una base de DelPro de mentira: contesta las dos consultas del cruce y anota qué se le pidió."""

    def __init__(self, puerta=(), animales=(), truncada=False, falla=None, ultima=None):
        self.puerta, self.animales, self.truncada, self.falla, self.ultima = list(puerta), list(animales), truncada, falla, ultima
        self.pedidos = []

    def __call__(self, sql, validate=True, tambo=None, max_rows=5000):
        self.pedidos.append((sql, tambo, max_rows))
        if self.falla:
            raise self.falla
        if "MAX(CutDateTime)" in sql:
            return {"columns": ["m"], "rows": [[self.ultima]], "truncated": False}
        if "AbstractAnimalEvent" in sql:
            pedidos = {int(x) for x in sql.split("a.OID IN (")[1].split(")")[0].split(",")}
            return {"columns": [], "rows": [f for f in self.animales if f[0] in pedidos], "truncated": False}
        return {"columns": [], "rows": self.puerta, "truncated": self.truncada}


PUERTA = [[1001, "2026-12-13T06:00:10", "2026-12-13T06:00:05", 1],
          [1002, "2026-12-13T06:00:20", None, None],
          [1003, "2026-12-13T06:00:31", "2026-12-13T06:00:26", 2],
          [1004, "2026-12-13T06:00:40", "2026-12-13T06:00:34", 2],
          [1005, "2026-12-13T06:00:52", "2026-12-13T06:00:47", 1]]
ANIMALES = [[1001, 1234, 1], [1003, 0, 1], [1004, 77, 0], [1005, 4321, 1]]           # el 1002 no tiene evento de vaca; 1003 es un comodín


class LasConsultasDeDelPro(unittest.TestCase):
    def setUp(self):
        patrulla = mock.patch.object(rebano, "por_defecto", return_value=[1])
        patrulla.start()
        self.addCleanup(patrulla.stop)

    def leer(self, base, desde=datetime.datetime(2026, 12, 13, 5, 0), hasta=datetime.datetime(2026, 12, 13, 7, 0), puertas=()):
        with mock.patch.object(db, "run_query", base):
            return ident.leer_lecturas(TAMBO, desde, hasta, puertas)

    def test_cada_lectura_trae_su_vaca_y_si_es_del_rebano(self):
        lecturas = self.leer(FalsaBase(PUERTA, ANIMALES))
        self.assertEqual([x.oid for x in lecturas], [1001, 1002, 1003, 1004, 1005])
        a = {x.oid: x for x in lecturas}
        self.assertEqual((a[1001].animal, a[1001].puerta, a[1001].propio), (1234, 1, True))
        self.assertEqual(a[1001].corte - a[1001].lectura, 5.0)
        self.assertEqual((a[1002].animal, a[1002].propio), (None, False), "sin evento de vaca: pasó alguien, pero no se sabe quién")
        self.assertEqual(a[1002].lectura, a[1002].corte, "sin la hora del lector se usa la del corte")
        self.assertIsNone(a[1002].puerta)
        self.assertEqual((a[1003].animal, a[1003].propio), (None, False), "el número 0 es el comodín de «no se identificó»")
        self.assertEqual((a[1004].animal, a[1004].propio), (77, False), "una vaca de otro rebaño compite pero no sirve para ponerle número")
        self.assertEqual((a[1005].animal, a[1005].propio), (4321, True))

    def test_primero_las_horas_de_la_puerta_y_despues_la_vaca_de_a_lotes(self):
        base = FalsaBase(PUERTA, ANIMALES)
        with mock.patch.object(ident, "LOTE_DE_OID", 2):
            self.leer(base)
        sqls = [p[0] for p in base.pedidos]
        self.assertEqual(len(sqls), 1 + 3, "una consulta de la puerta y tres lotes de a 2 (cinco lecturas)")
        self.assertIn("CMSSortResultEvent", sqls[0])
        self.assertNotIn("AbstractAnimalEvent", sqls[0], "la tabla grande de eventos no se cruza con la puerta en una sola consulta")
        self.assertTrue(all("AbstractAnimalEvent" in s and "CMSSortResultEvent" not in s for s in sqls[1:]))
        lotes = [[int(x) for x in s.split("a.OID IN (")[1].split(")")[0].split(",")] for s in sqls[1:]]
        self.assertEqual(lotes, [[1001, 1002], [1003, 1004], [1005]])
        self.assertTrue(all(p[1] == TAMBO for p in base.pedidos))

    def test_pide_de_a_un_dia_para_no_cargarle_de_mas_a_la_base(self):
        base = FalsaBase([], [])
        self.leer(base, datetime.datetime(2026, 12, 10, 18, 0), datetime.datetime(2026, 12, 13, 6, 0))
        rangos = [s.split("s.CutDateTime >= '")[1].split("' AND s.CutDateTime < '") for s, _, _ in base.pedidos]
        rangos = [(d, h.split("'")[0]) for d, h in rangos]
        self.assertEqual(rangos, [("2026-12-10T18:00:00", "2026-12-11T18:00:00"), ("2026-12-11T18:00:00", "2026-12-12T18:00:00"),
                                  ("2026-12-12T18:00:00", "2026-12-13T06:00:00")])
        self.assertTrue(all(m == ident.MAX_LECTURAS_POR_DIA for _, _, m in base.pedidos))

    def test_las_puertas_se_piden_en_la_consulta_y_solo_como_numeros(self):
        base = FalsaBase([], [])
        self.leer(base, puertas=[2, 1])
        self.assertIn("g.GateNumber IN (1, 2)", base.pedidos[0][0])
        sin_filtro = FalsaBase([], [])
        self.leer(sin_filtro)
        self.assertNotIn("GateNumber IN", sin_filtro.pedidos[0][0])

    def test_nada_de_lo_que_entra_llega_al_sql_sin_pasar_por_int(self):
        for malo in ("1; DROP TABLE x", "1) OR (1=1", None):
            with self.subTest(malo=malo), self.assertRaises((ValueError, TypeError)):
                ident._sql_de_animales([malo], [1])
            with self.subTest(puerta=malo), self.assertRaises((ValueError, TypeError)):
                ident._sql_de_puerta(datetime.datetime(2026, 12, 13), datetime.datetime(2026, 12, 14), [malo])

    def test_el_rebano_del_tambo_va_en_la_consulta_de_la_vaca(self):
        self.assertIn("g_tb.Herd = 1", ident._sql_de_animales([5, 3, 3], [1]))
        self.assertIn("IN (3, 5)", ident._sql_de_animales([5, 3, 3], [1]))
        self.assertIn("SELECT TOP 1 g_h.Herd", ident._sql_de_animales([5], None), "sin rebaños declarados se deduce el de los grupos de ordeñe")
        self.assertIn("1 AS propio", ident._sql_de_animales([5], "todos"), "sin filtro de rebaño todas valen")

    def test_las_horas_que_no_se_pueden_leer_descartan_esa_lectura(self):
        base = FalsaBase([[1, "no es una hora", None, 1], [2, "2026-12-13T06:00:10", "x", 1], [None, "2026-12-13T06:00:11", None, 1]], [])
        lecturas = self.leer(base)
        self.assertEqual([x.oid for x in lecturas], [2], "la sin hora y la sin número de evento se descartan; la hora del lector rota se reemplaza")

    def test_si_hay_demasiadas_lecturas_en_un_dia_lo_dice(self):
        with self.assertRaisesRegex(ident.IdentificacionError, "demasiadas lecturas") as c:
            self.leer(FalsaBase(PUERTA, ANIMALES, truncada=True))
        self.assertNotIsInstance(c.exception, ident.DelProError, "esto se arregla pidiendo menos días: no es que DelPro no conteste")

    def test_si_la_base_no_tiene_la_tabla_de_la_puerta_lo_dice(self):
        with self.assertRaisesRegex(ident.DelProError, "no tiene las lecturas de la puerta"):
            self.leer(FalsaBase(falla=db.TablaNoDisponibleError("Invalid object name 'CMSSortResultEvent'")))

    def test_si_la_base_tarda_demasiado_o_falla_lo_dice_sin_mostrar_el_error_de_sql(self):
        with self.assertRaisesRegex(ident.DelProError, "tardó demasiado") as c:
            self.leer(FalsaBase(falla=pyodbc.OperationalError("HYT00", "[HYT00] Login timeout expired 'secreto-de-la-base'")))
        self.assertNotIn("secreto", str(c.exception))
        with self.assertRaisesRegex(ident.DelProError, "No se pudo leer la base de DelPro") as c:
            self.leer(FalsaBase(falla=pyodbc.Error("08001", "no se puede conectar a 'servidor-interno'")))
        self.assertNotIn("servidor-interno", str(c.exception))

    def test_lo_de_delpro_que_no_contesta_sigue_siendo_un_error_de_identificacion(self):
        for clase in (ident.DelProError, ident.EnMarchaError):
            self.assertTrue(issubclass(clase, ident.IdentificacionError))
        self.assertFalse(issubclass(ident.DelProError, ident.EnMarchaError) or issubclass(ident.EnMarchaError, ident.DelProError))

    def test_hasta_cuando_llega_la_base(self):
        with mock.patch.object(db, "run_query", FalsaBase(ultima="2026-12-13T07:45:10")):
            self.assertEqual(ident.ultima_lectura(TAMBO), datetime.datetime(2026, 12, 13, 7, 45, 10))
        with mock.patch.object(db, "run_query", FalsaBase(ultima=None)):
            self.assertIsNone(ident.ultima_lectura(TAMBO))
        with mock.patch.object(db, "run_query", FalsaBase(falla=db.TablaNoDisponibleError("x"))):
            self.assertIsNone(ident.ultima_lectura(TAMBO))

    def test_si_la_base_tarda_demasiado_o_falla_al_preguntar_hasta_cuando_llega_lo_dice_igual_que_al_leer(self):
        with mock.patch.object(db, "run_query", FalsaBase(falla=pyodbc.OperationalError("HYT00", "[HYT00] Query timeout expired 'secreto-de-la-base'"))):
            with self.assertRaisesRegex(ident.DelProError, "tardó demasiado") as c:
                ident.ultima_lectura(TAMBO)
        self.assertNotIn("secreto", str(c.exception))
        with mock.patch.object(db, "run_query", FalsaBase(falla=pyodbc.Error("08001", "no se puede conectar a 'servidor-interno'"))):
            with self.assertRaisesRegex(ident.DelProError, "No se pudo leer la base de DelPro") as c:
                ident.ultima_lectura(TAMBO)
        self.assertNotIn("servidor-interno", str(c.exception))


# ---------------------------------------------------------------------------------------------------------------- de punta a punta
def camara(**kw):
    base = {"id": "manga1", "nombre": "Manga de salida", "rol": "manga", "protocolo": "rtsp", "host": "192.168.1.60",
            "puerto": 554, "ruta": "/Streaming/Channels/101", "usuario": "admin", "activa": True, "fps": 10}
    base.update(kw)
    return base


class BaseDePasadas(unittest.TestCase):
    """Eventos de la cámara en una base de verdad (temporal), la configuración de la Jetson en su archivo, y las lecturas de DelPro de mentira."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.addCleanup(ident._EN_MARCHA.clear)          # que una prueba que falle a mitad de camino no deje trabado el candado de las demás
        self.ruta = os.path.join(carpeta.name, "ia_eventos.db")
        self.config = os.path.join(carpeta.name, "ia_config.json")
        self.lecturas, self.pasadas, self.verdad = escenario()
        self.verdad_de = {}
        self.pedidos_de_lecturas = []
        self.configurar()
        self.cargar_pasadas()

    # --- armado
    def configurar(self, **proceso):
        completo = {"camara": "manga1", "identificacion": "delpro", "puertas": [], "desfase_s": None, **proceso}
        ia_analiticas.guardar_jetson(TAMBO, {"host": "192.168.1.50", "camaras": [camara()], "procesos": {"renguera": completo}}, self.config)

    def cargar_pasadas(self, con_animal=()):
        eventos = []
        for i, (c, v) in enumerate(zip(self.pasadas, self.verdad)):
            e = {"id": f"p{i}", "analitica": "renguera", "momento": ident.momento_de(c).isoformat(timespec="seconds"), "valor": 3.2}
            if i in con_animal:
                e["animal"] = 777
            eventos.append(e)
            self.verdad_de[f"p{i}"] = animal_de(v)
        for i in range(0, len(eventos), ia_eventos.MAX_EVENTOS):
            r = ia_eventos.recibir(TAMBO, {"version": 1, "eventos": eventos[i:i + ia_eventos.MAX_EVENTOS]}, {"renguera"}, ahora=AHORA, ruta=self.ruta)
            self.assertEqual(r["rechazados"], [])

    def lecturas_de(self, desde, hasta, puertas):
        self.pedidos_de_lecturas.append((desde, hasta, list(puertas)))
        return list(self.lecturas)

    def identificar(self, **kw):
        base = dict(dias=1, ahora=AHORA, ruta=self.ruta, ruta_config=self.config, lecturas_de=self.lecturas_de,
                    hasta_de=lambda: ident.momento_de(self.lecturas[-1].corte + 600))
        base.update(kw)
        return ident.identificar(TAMBO, "renguera", **base)

    def filas(self):
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        return con.execute("SELECT id_origen, animal, animal_por, animal_ref, animal_prob, animal_desfase FROM eventos ORDER BY n").fetchall()


class IdentificarDeAPunta(BaseDePasadas):
    # --- lo que tiene que pasar
    def test_le_pone_el_numero_a_las_pasadas_y_anota_de_donde_salio(self):
        r = self.identificar()
        self.assertEqual((r["analitica"], r["dias"], r["simulado"], r["rehecho"]), ("renguera", 1, False, False))
        self.assertEqual(r["pasadas"], len(self.pasadas))
        self.assertGreater(r["identificadas"], 0.5 * len(self.pasadas))
        self.assertEqual(r["identificadas"] + r["ambiguas"] + r["sin_lectura"] + r["sin_numero"] + r["sin_cruce"] + r["pendientes"], r["pasadas"])
        con_numero = [f for f in self.filas() if f[1] is not None]
        self.assertEqual(len(con_numero), r["identificadas"])
        bien = 0
        for id_origen, animal, por, ref, prob, desfase in con_numero:
            self.assertEqual(por, "delpro")
            self.assertGreaterEqual(prob, ident.PROB_MIN)
            self.assertAlmostEqual(desfase, 41.4, delta=0.5)
            self.assertEqual(animal_de(ref), animal, "el número sale de la lectura que se anotó como origen")
            bien += animal == self.verdad_de[id_origen]
        self.assertGreaterEqual(bien / len(con_numero), 0.97)
        self.assertEqual([f for f in self.filas() if f[1] is None and (f[2] or f[3] or f[4] or f[5])], [], "las que quedaron sin número no llevan marcas")

    def test_el_resumen_por_ordeno_y_lo_que_se_guarda_para_la_pantalla(self):
        r = self.identificar()
        self.assertEqual(len(r["ordenos"]), 1)
        o = r["ordenos"][0]
        self.assertIsNone(o["motivo"])
        self.assertEqual(o["pasadas"], len(self.pasadas))
        self.assertEqual(o["identificadas"], r["identificadas"])
        self.assertAlmostEqual(o["desfase_s"], 41.4, delta=0.5)
        self.assertEqual(o["referencia"], "corte")
        self.assertEqual(r["ultima_lectura"], ident.momento_de(self.lecturas[-1].corte + 600).isoformat(timespec="seconds"))
        self.assertEqual(r["puertas"], [])
        self.assertIsNone(r["desfase_a_mano"])
        guardado = ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta)
        self.assertEqual(guardado, json.loads(json.dumps(r)))

    def test_el_resumen_dice_si_se_pidio_o_si_fue_sola(self):
        self.assertEqual(self.identificar(simular=True)["origen"], "a_pedido")
        r = self.identificar(origen="automatica")
        self.assertEqual(r["origen"], "automatica")
        self.assertEqual(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta)["origen"], "automatica")

    def test_lo_que_se_explica_con_una_lectura_sin_numero_o_de_otro_rebano_cuenta_como_sin_numero_y_no_se_identifica(self):
        self.lecturas = [l._replace(animal=None) if i % 10 < 3 else (l._replace(propio=False) if i % 10 == 3 else l)
                         for i, l in enumerate(self.lecturas)]
        hasta = ident.segundos(ident.momento_de(self.lecturas[-1].corte + 600))
        cuenta = estados(ident.cruzar(self.pasadas, self.lecturas, hasta=hasta))
        self.assertGreater(cuenta["otro_rebano"], 5, "el caso tiene que traer pasadas que se explican con una lectura de otro rebaño")
        self.assertGreater(cuenta["sin_numero"], 20)
        r = self.identificar()
        self.assertEqual(r["sin_numero"], cuenta["sin_numero"] + cuenta["otro_rebano"], "las de otro rebaño también quedan «sin número»")
        self.assertEqual(r["identificadas"], cuenta.get("identificada", 0))
        self.assertEqual(r["identificadas"] + r["ambiguas"] + r["sin_lectura"] + r["sin_numero"] + r["sin_cruce"] + r["pendientes"], r["pasadas"],
                         "cada pasada cae en una sola cuenta")
        lectura_de = {l.oid: l for l in self.lecturas}
        con_numero = [f for f in self.filas() if f[1] is not None]
        self.assertEqual(len(con_numero), r["identificadas"])
        for _, animal, _, ref, _, _ in con_numero:
            self.assertTrue(lectura_de[ref].propio and lectura_de[ref].animal == animal, "el número sale de una lectura de una vaca de este rebaño")

    def test_el_resumen_guarda_solo_los_ultimos_ordenos_y_dice_cuantas_pasadas_hubo_en_total(self):
        antes = ident.segundos(AHORA - datetime.timedelta(days=3))
        solas = [{"id": f"sola{k}", "analitica": "renguera", "valor": 3.0,
                  "momento": ident.momento_de(antes + 1500 * k).isoformat(timespec="seconds")} for k in range(44)]       # cada una es un ordeño
        r = ia_eventos.recibir(TAMBO, {"version": 1, "eventos": solas}, {"renguera"}, ahora=AHORA, ruta=self.ruta)
        self.assertEqual(r["rechazados"], [])
        resumen = self.identificar(dias=5)
        self.assertEqual(resumen["pasadas"], len(self.pasadas) + 44)
        self.assertEqual(len(resumen["ordenos"]), 40, "de los 45 ordeños queda lo de los últimos 40")
        self.assertEqual(resumen["ordenos"][0]["desde"], ident.momento_de(antes + 1500 * 5).isoformat(timespec="seconds"),
                         "se pierden los más viejos, no los más nuevos")
        self.assertEqual(resumen["ordenos"][-1]["pasadas"], len(self.pasadas), "el último es el de hoy, entero")
        self.assertEqual(len(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta)["ordenos"]), 40)

    # --- una a la vez
    def test_mientras_corre_una_identificacion_no_corre_otra_del_mismo_analisis(self):
        choques = []

        def pide_otra_vez(desde, hasta, puertas):
            with self.assertRaises(ident.EnMarchaError) as c:
                self.identificar(simular=True)                       # por ejemplo el botón, mientras corre la de cada media hora
            choques.append(str(c.exception))
            with ident._una_a_la_vez("lamartina_local", "renguera"):     # otro tambo: no se estorban
                pass
            with ident._una_a_la_vez(TAMBO, "celo"):                     # otro análisis del mismo tambo: tampoco
                pass
            return list(self.lecturas)
        r = self.identificar(lecturas_de=pide_otra_vez)
        self.assertEqual(len(choques), 1)
        self.assertIn("Ya hay una identificación en marcha", choques[0])
        self.assertGreater(r["identificadas"], 0, "la primera siguió y terminó")
        self.identificar(simular=True)                                   # y al terminar, el candado quedó libre

    def test_dos_hilos_a_la_vez_uno_solo_corre(self):
        adentro, soltar, resultado = threading.Event(), threading.Event(), []

        def lenta(desde, hasta, puertas):
            adentro.set()
            if not soltar.wait(20):
                raise AssertionError("nadie la soltó")
            return list(self.lecturas)
        hilo = threading.Thread(target=lambda: resultado.append(self.identificar(lecturas_de=lenta)), daemon=True)
        hilo.start()
        try:
            self.assertTrue(adentro.wait(20))
            with self.assertRaises(ident.EnMarchaError):
                self.identificar()
        finally:
            soltar.set()
            hilo.join(20)
        self.assertEqual(len(resultado), 1)
        self.assertGreater(resultado[0]["identificadas"], 0)

    def test_si_una_identificacion_falla_el_candado_se_libera(self):
        def sin_delpro(desde, hasta, puertas):
            raise ident.DelProError("DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos.")
        with self.assertRaises(ident.DelProError):
            self.identificar(lecturas_de=sin_delpro)
        self.assertGreater(self.identificar()["identificadas"], 0)

    def test_un_pedido_mal_hecho_no_deja_trabado_el_candado(self):
        with self.assertRaises(ident.IdentificacionError):
            self.identificar(dias=0)
        with self.assertRaises(ident.IdentificacionError):
            ident.identificar(TAMBO, "celo-de-mentira", ahora=AHORA, ruta=self.ruta, ruta_config=self.config)
        self.assertFalse(ident._EN_MARCHA)

    def test_se_traen_lecturas_con_margen_a_los_lados_y_solo_de_las_puertas_elegidas(self):
        self.configurar(puertas=[2, 1])
        self.identificar()
        (desde, hasta, puertas), = self.pedidos_de_lecturas
        self.assertEqual(puertas, [1, 2])
        primera, ultima = ident.momento_de(self.pasadas[0]), ident.momento_de(self.pasadas[-1])
        margen = datetime.timedelta(seconds=ident.ia_equipo.DESFASE_MAX_S)         # la diferencia de hora puede ser de hasta eso, para un lado o el otro
        self.assertLessEqual(desde, primera - margen)
        self.assertGreaterEqual(hasta, ultima + margen)

    def test_volver_a_correrlo_no_cambia_lo_ya_puesto(self):
        self.identificar()
        antes = {f[0]: f for f in self.filas() if f[1] is not None}
        r2 = self.identificar()
        despues = {f[0]: f for f in self.filas() if f[1] is not None}
        for id_origen, fila in antes.items():
            self.assertEqual(despues[id_origen], fila, "un número puesto no se pisa")
        self.assertEqual(r2["pasadas"], len(self.pasadas) - len(antes), "la segunda vuelta mira solo las que quedaron sin número")

    def test_rehacer_deshace_lo_puesto_por_el_cruce_y_vuelve_a_empezar(self):
        r1 = self.identificar()
        antes = self.filas()
        r2 = self.identificar(rehacer=True)
        self.assertTrue(r2["rehecho"])
        self.assertEqual(r2["deshechas"], r1["identificadas"])
        self.assertEqual(r2["identificadas"], r1["identificadas"])
        self.assertEqual(self.filas(), antes, "con los mismos datos sale lo mismo")

    def test_simular_hace_todo_menos_guardar(self):
        antes = self.filas()
        r = self.identificar(simular=True)
        self.assertTrue(r["simulado"])
        self.assertGreater(r["identificadas"], 0)
        self.assertEqual(self.filas(), antes)
        self.assertIsNone(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta), "ni siquiera el resumen")
        self.assertEqual(self.identificar()["identificadas"], r["identificadas"], "y después, de verdad, sale lo mismo")

    def test_simular_con_rehacer_cuenta_lo_que_se_desharia_pero_no_deshace_nada(self):
        r1 = self.identificar()
        antes = self.filas()
        r2 = self.identificar(simular=True, rehacer=True)
        self.assertTrue(r2["simulado"])
        self.assertEqual(r2["deshechas"], r1["identificadas"])
        self.assertEqual(r2["pasadas"], len(self.pasadas), "para rehacer se miran de nuevo también las que ya tenían número del cruce")
        self.assertEqual(self.filas(), antes)

    def test_si_delpro_no_contesta_rehacer_no_pierde_lo_que_ya_estaba_puesto(self):
        self.identificar()
        antes = self.filas()

        def sin_delpro(desde, hasta, puertas):
            raise ident.IdentificacionError("DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos.")
        with self.assertRaises(ident.IdentificacionError):
            self.identificar(rehacer=True, lecturas_de=sin_delpro)
        self.assertEqual(self.filas(), antes)

    def test_rehacer_con_una_diferencia_equivocada_saca_los_numeros_que_ya_no_valen(self):
        r1 = self.identificar()
        self.assertGreater(r1["identificadas"], 0)
        self.configurar(desfase_s=90.0)                                  # se corrigió mal la diferencia de hora
        r2 = self.identificar(rehacer=True)
        self.assertEqual((r2["identificadas"], r2["deshechas"]), (0, r1["identificadas"]))
        self.assertEqual([f for f in self.filas() if f[1] is not None], [], "ningún número viejo queda dando vueltas")

    def test_el_numero_que_mando_el_equipo_no_se_toca(self):
        self.ruta = os.path.join(os.path.dirname(self.ruta), "con_numero_propio.db")          # una base nueva, con parte de las pasadas ya con vaca
        propias_esperadas = len(range(0, len(self.pasadas), 3))
        self.cargar_pasadas(con_animal=range(0, len(self.pasadas), 3))
        for rehacer in (False, True):
            with self.subTest(rehacer=rehacer):
                r = self.identificar(rehacer=rehacer)
                propias = [f for f in self.filas() if f[1] == 777]
                self.assertEqual(len(propias), propias_esperadas)
                self.assertTrue(all(f[2:] == (None, None, None, None) for f in propias))
                self.assertEqual(r["pasadas"], len(self.pasadas) - propias_esperadas, "solo se miran las que no tenían número del equipo")

    def test_la_diferencia_cargada_a_mano_se_usa_y_se_dice(self):
        self.configurar(desfase_s=41.4)
        r = self.identificar()
        self.assertEqual(r["desfase_a_mano"], 41.4)
        self.assertIsNone(r["ordenos"][0]["motivo"])
        self.assertGreater(r["identificadas"], 0.5 * len(self.pasadas))

    def test_una_diferencia_cargada_a_mano_equivocada_no_pone_numeros_y_lo_explica(self):
        self.configurar(desfase_s=90.0)
        r = self.identificar()
        self.assertEqual(r["identificadas"], 0)
        self.assertEqual(r["ordenos"][0]["motivo"], "no_encaja")
        self.assertEqual(r["sin_cruce"], len(self.pasadas))
        self.assertEqual([f for f in self.filas() if f[1] is not None], [])

    def test_lo_que_pasa_despues_de_lo_ultimo_que_tiene_la_base_queda_pendiente(self):
        ultima = ident.momento_de(self.lecturas[249].corte)
        self.lecturas = self.lecturas[:250]                              # a la base de DelPro todavía no llegaron las últimas 50 lecturas
        r = self.identificar(hasta_de=lambda: ultima)
        self.assertGreaterEqual(r["pendientes"], 45)
        self.assertEqual(r["sin_lectura"], 0, "no se las da por perdidas: la base de DelPro puede ser de hace unas horas")
        self.assertEqual(r["ultima_lectura"], ultima.isoformat(timespec="seconds"))
        self.assertEqual(len([f for f in self.filas() if f[1] is not None]), r["identificadas"])

    def test_si_no_hay_pasadas_sin_numero_ni_se_lee_delpro(self):
        self.identificar()
        pendientes = [f for f in self.filas() if f[1] is None]
        self.assertTrue(pendientes)
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        with con:
            con.execute("UPDATE eventos SET animal = 5 WHERE animal IS NULL")
        self.pedidos_de_lecturas.clear()
        r = self.identificar()
        self.assertEqual(r["pasadas"], 0)
        self.assertEqual(self.pedidos_de_lecturas, [], "sin nada que identificar no se le pide nada a DelPro")
        self.assertEqual(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta)["pasadas"], 0)

    def test_si_delpro_no_contesta_no_se_guarda_nada(self):
        def sin_delpro(desde, hasta, puertas):
            raise ident.IdentificacionError("DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos.")
        antes = self.filas()
        with self.assertRaisesRegex(ident.IdentificacionError, "tardó demasiado"):
            self.identificar(lecturas_de=sin_delpro)
        self.assertEqual(self.filas(), antes)
        self.assertIsNone(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta))

    def test_si_delpro_no_contesta_al_preguntar_hasta_cuando_llega_tampoco_se_guarda_nada_y_el_error_es_el_de_siempre(self):
        """El botón «Identificar ahora» traduce `DelProError` a un 502 con un texto que se le puede mostrar: un error suelto de la base (que trae
        nombres internos) se vería como un 500 en HTML. La segunda pregunta (hasta dónde llega la base) tiene que fallar igual que la primera."""
        antes = self.filas()
        falla = FalsaBase(falla=pyodbc.OperationalError("HYT00", "[HYT00] Query timeout expired 'secreto-de-la-base'"))
        with mock.patch.object(db, "run_query", falla):
            with self.assertRaisesRegex(ident.DelProError, "tardó demasiado") as c:
                self.identificar(hasta_de=None)
        self.assertNotIn("secreto", str(c.exception))
        self.assertEqual(self.filas(), antes)
        self.assertIsNone(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta))

    def test_sin_nada_configurado_se_identifica_con_delpro_que_es_lo_de_fabrica(self):
        os.remove(self.config)
        r = self.identificar()
        self.assertGreater(r["identificadas"], 0)

    def test_si_el_analisis_no_se_identifica_con_delpro_se_niega_y_dice_donde_cambiarlo(self):
        self.configurar(identificacion="ninguna")
        with self.assertRaisesRegex(ident.IdentificacionError, "no está configurado para identificar a las vacas con DelPro"):
            self.identificar()
        self.assertEqual([f for f in self.filas() if f[1] is not None], [])

    def test_un_analisis_que_no_existe(self):
        with self.assertRaisesRegex(ident.IdentificacionError, "no existe"):
            ident.identificar(TAMBO, "celo-de-mentira", ahora=AHORA, ruta=self.ruta, ruta_config=self.config, lecturas_de=self.lecturas_de)

    def test_un_analisis_que_todavia_no_esta_disponible_no_se_identifica(self):
        todavia = [a["clave"] for a in ia_analiticas.ANALITICAS if not a["disponible"]]
        self.assertTrue(todavia, "esta prueba necesita algún análisis que todavía no esté disponible")
        for clave in todavia:
            with self.subTest(analitica=clave), self.assertRaisesRegex(ident.IdentificacionError, "todavía no está disponible"):
                ident.identificar(TAMBO, clave, ahora=AHORA, ruta=self.ruta, ruta_config=self.config, lecturas_de=self.lecturas_de)
        self.assertEqual(self.pedidos_de_lecturas, [])
        self.assertIsNone(ia_eventos.resumen_identificacion(TAMBO, todavia[0], ruta=self.ruta), "ni siquiera se anota un resumen vacío")

    def test_los_dias_tienen_que_ser_un_entero_de_1_al_maximo(self):
        for malo in (0, -1, ident.DIAS_MAX + 1, True, 2.5, "7", None):
            with self.subTest(dias=malo), self.assertRaises(ident.IdentificacionError):
                self.identificar(dias=malo)
        for bueno in (1, ident.DIAS_MAX):
            self.identificar(dias=bueno, simular=True)

    def test_un_archivo_de_configuracion_roto_se_dice_y_no_se_sigue(self):
        with open(self.config, "w", encoding="utf-8") as f:
            f.write("{esto no es json")
        with self.assertRaises(ident.IdentificacionError):
            self.identificar()

    def test_cada_tambo_tiene_lo_suyo(self):
        self.identificar()
        otro = ident.identificar("lamartina_local", "renguera", ahora=AHORA, ruta=self.ruta, ruta_config=self.config,
                                 lecturas_de=self.lecturas_de, hasta_de=lambda: AHORA)
        self.assertEqual(otro["pasadas"], 0, "las pasadas de un tambo no son de otro")
        self.assertEqual(ia_eventos.resumen_identificacion("lamartina_local", "renguera", ruta=self.ruta)["pasadas"], 0)
        self.assertEqual(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta)["pasadas"], len(self.pasadas))

    def test_la_lista_de_renguera_cuenta_las_que_se_identificaron_con_delpro(self):
        antes = ia_eventos.renguera(TAMBO, {c["clave"]: c["defecto"] for c in ia_analiticas.PARAMETROS["renguera"]}, ahora=AHORA, ruta=self.ruta)
        self.assertEqual((antes["identificadas_delpro"], antes["sin_identificar"]), (0, len(self.pasadas)))
        r = self.identificar()
        despues = ia_eventos.renguera(TAMBO, {c["clave"]: c["defecto"] for c in ia_analiticas.PARAMETROS["renguera"]}, ahora=AHORA, ruta=self.ruta)
        self.assertEqual(despues["identificadas_delpro"], r["identificadas"])
        self.assertEqual(despues["sin_identificar"], len(self.pasadas) - r["identificadas"])


# ---------------------------------------------------------------------------------------------------------------- sola, cada media hora
class LaIdentificacionSola(BaseDePasadas):
    """`pasada_automatica`: una vuelta del hilo de fondo. Mira lo que quedó sin número en los últimos días y, si a DelPro le llegó algo nuevo desde
    la última vez, lo identifica (lo mismo que el botón, sin rehacer nada). La base de eventos es de verdad; las lecturas y «hasta cuándo llega
    DelPro» son de mentira."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(ident._vistas, clear=True))             # lo que se «vio» no se arrastra de una prueba a otra
        ia_analiticas.guardar(TAMBO, {"renguera": {"habilitada": True}}, self.config)
        self.ultima = ident.momento_de(self.lecturas[-1].corte + 600)            # la base de DelPro llega hasta después de la última pasada

    def vuelta(self, **kw):
        base = dict(tambos=[TAMBO], ahora=AHORA, ruta=self.ruta, ruta_config=self.config, ultima_de=lambda: self.ultima, lecturas_de=self.lecturas_de)
        base.update(kw)
        return ident.pasada_automatica(**base)

    def agregar_pasada(self, momento, id_origen, tambo=TAMBO):
        r = ia_eventos.recibir(tambo, {"version": 1, "eventos": [{"id": id_origen, "analitica": "renguera", "valor": 3.2,
                                                                   "momento": momento.isoformat(timespec="seconds")}]},
                               {"renguera"}, ahora=AHORA, ruta=self.ruta)
        self.assertEqual(r["rechazados"], [])

    # --- lo que hace
    def test_identifica_lo_que_quedo_sin_numero_y_anota_que_fue_sola(self):
        r = self.vuelta()[TAMBO]["renguera"]
        self.assertEqual((r["origen"], r["dias"], r["rehecho"], r["simulado"]), ("automatica", ident.DIAS_AUTOMATICO, False, False))
        self.assertGreater(r["identificadas"], 0.5 * len(self.pasadas))
        self.assertEqual(len([f for f in self.filas() if f[1] is not None]), r["identificadas"])
        self.assertEqual(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta)["origen"], "automatica")

    def test_nunca_toca_lo_que_ya_estaba_puesto(self):
        ident.identificar(TAMBO, "renguera", dias=1, ahora=AHORA, ruta=self.ruta, ruta_config=self.config, lecturas_de=self.lecturas_de,
                          hasta_de=lambda: self.ultima)
        antes = [f for f in self.filas() if f[1] is not None]
        self.assertTrue(antes)
        self.vuelta()
        self.assertEqual(set(antes) - set(self.filas()), set(), "ninguna de las identificadas antes cambió")

    def test_solo_mira_los_ultimos_dias(self):
        self.agregar_pasada(AHORA - datetime.timedelta(days=ident.DIAS_AUTOMATICO + 1), "muy-vieja")
        self.agregar_pasada(AHORA - datetime.timedelta(days=1), "de-ayer-nomas")
        self.vuelta()
        (desde, _, _), = self.pedidos_de_lecturas
        margen = datetime.timedelta(seconds=ident.ia_equipo.DESFASE_MAX_S + ident.MARGEN_DE_LECTURAS_S)
        self.assertGreaterEqual(desde, AHORA - datetime.timedelta(days=ident.DIAS_AUTOMATICO) - margen, "la pasada de hace más días no se mira")
        self.assertLessEqual(desde, AHORA - datetime.timedelta(days=1) - margen + datetime.timedelta(seconds=1), "pero la de hace un día sí")
        self.assertLessEqual(ident.DIAS_AUTOMATICO, ident.DIAS_MAX)

    # --- cuándo no vuelve a mirar
    def test_si_no_hay_novedades_no_le_vuelve_a_pedir_nada_a_delpro(self):
        self.vuelta()
        pedidos = len(self.pedidos_de_lecturas)
        self.assertGreater(pedidos, 0)
        self.assertEqual(self.vuelta()[TAMBO]["renguera"], {"omitido": "Sin novedades desde la última vez."})
        self.assertEqual(len(self.pedidos_de_lecturas), pedidos)

    def test_si_a_delpro_le_llegaron_lecturas_nuevas_vuelve_a_probar(self):
        self.vuelta()
        pedidos = len(self.pedidos_de_lecturas)
        self.ultima += datetime.timedelta(hours=1)
        r = self.vuelta()[TAMBO]["renguera"]
        self.assertIn("identificadas", r)
        self.assertEqual(len(self.pedidos_de_lecturas), pedidos + 1)

    def test_si_llegan_pasadas_que_la_base_ya_podria_tener_vuelve_a_probar(self):
        self.vuelta()
        pedidos = len(self.pedidos_de_lecturas)
        self.agregar_pasada(self.ultima - datetime.timedelta(minutes=30), "nueva-1")
        self.assertIn("identificadas", self.vuelta()[TAMBO]["renguera"])
        self.assertEqual(len(self.pedidos_de_lecturas), pedidos + 1)

    def test_las_pasadas_mas_nuevas_que_la_base_no_hacen_volver_a_mirar(self):
        # Esas pasadas todavía no pueden tener su lectura: DelPro la va a tener cuando la base avance, y recién ahí hay algo que probar.
        self.vuelta()
        pedidos = len(self.pedidos_de_lecturas)
        mas_alla = ident.ia_equipo.DESFASE_MAX_S + ident.MARGEN_DE_LECTURAS_S + 600
        for i in range(3):
            self.agregar_pasada(self.ultima + datetime.timedelta(seconds=mas_alla + i), f"de-despues-{i}")
        self.assertEqual(self.vuelta()[TAMBO]["renguera"], {"omitido": "Sin novedades desde la última vez."})
        self.assertEqual(len(self.pedidos_de_lecturas), pedidos)

    def test_la_firma_cuenta_solo_lo_que_la_base_ya_podria_tener(self):
        ultima = datetime.datetime(2026, 12, 13, 7, 0, 0)
        limite = ultima + datetime.timedelta(seconds=ident.ia_equipo.DESFASE_MAX_S + ident.MARGEN_DE_LECTURAS_S)

        def pasada(n, momento):
            return n, momento.strftime(ia_eventos.FORMATO)
        pendientes = [pasada(1, limite - datetime.timedelta(seconds=1)), pasada(2, limite), pasada(3, limite + datetime.timedelta(seconds=1))]
        self.assertEqual(ident._firma(ultima, pendientes), (ultima, 2), "justo en el límite todavía cuenta; un segundo después, no")

    def test_sin_pasadas_sin_numero_no_pide_nada_y_deja_el_ultimo_resumen(self):
        self.vuelta()
        con = sqlite3.connect(self.ruta)
        self.addCleanup(con.close)
        with con:
            con.execute("UPDATE eventos SET animal = 5 WHERE animal IS NULL")
        resumen = ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta)
        self.pedidos_de_lecturas.clear()
        self.assertEqual(self.vuelta()[TAMBO]["renguera"], {"omitido": "No hay pasadas sin número."})
        self.assertEqual(self.pedidos_de_lecturas, [])
        self.assertEqual(ia_eventos.resumen_identificacion(TAMBO, "renguera", ruta=self.ruta), resumen,
                         "un resumen vacío no tapa el último que tenía algo para mostrar")

    def test_si_delpro_no_tiene_lecturas_de_la_puerta_no_hace_nada(self):
        self.assertEqual(self.vuelta(ultima_de=lambda: None)[TAMBO]["renguera"], {"omitido": "DelPro no tiene lecturas de la puerta de selección."})
        self.assertEqual(self.pedidos_de_lecturas, [])

    # --- qué análisis y qué tambos entran
    def test_un_analisis_apagado_no_se_identifica(self):
        ia_analiticas.guardar(TAMBO, {"renguera": {"habilitada": False}}, self.config)
        self.assertEqual(self.vuelta(), {})
        self.assertEqual(self.pedidos_de_lecturas, [])

    def test_un_analisis_que_no_se_identifica_con_delpro_se_deja_como_esta(self):
        self.configurar(identificacion="ninguna")
        r = self.vuelta()[TAMBO]["renguera"]
        self.assertIn("no está configurado para identificar a las vacas con DelPro", r["omitido"])
        self.assertEqual(self.pedidos_de_lecturas, [])
        self.assertEqual([f for f in self.filas() if f[1] is not None], [])

    def test_sin_decir_que_tambos_usa_los_activos_y_no_los_dados_de_baja(self):
        with mock.patch("tambos.ids", return_value=[TAMBO]) as ids:
            salida = self.vuelta(tambos=None)
        ids.assert_called_once_with()                                  # sin `incluir_bajas`
        self.assertEqual(list(salida), [TAMBO])
        self.assertIn("identificadas", salida[TAMBO]["renguera"])

    # --- cuando algo sale mal
    def test_si_delpro_no_contesta_se_dice_y_la_siguiente_vuelta_lo_vuelve_a_intentar(self):
        def sin_delpro(desde, hasta, puertas):
            raise ident.DelProError("DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos.")
        with self.assertLogs("ia_identificacion", "WARNING"):
            r = self.vuelta(lecturas_de=sin_delpro)[TAMBO]["renguera"]
        self.assertEqual(r, {"error": "DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos."})
        self.assertEqual([f for f in self.filas() if f[1] is not None], [])
        self.assertGreater(self.vuelta()[TAMBO]["renguera"]["identificadas"], 0, "una falla no se da por «ya vista»")

    def test_lo_que_falla_en_un_tambo_no_frena_a_los_otros(self):
        otro = "lamartina_local"
        ia_analiticas.guardar(otro, {"renguera": {"habilitada": True}}, self.config)
        self.agregar_pasada(self.ultima - datetime.timedelta(minutes=5), "de-otro", tambo=otro)
        llamadas = []

        def ultima_de():
            llamadas.append(1)
            if len(llamadas) == 1:
                raise RuntimeError("falla rara")
            return self.ultima
        with self.assertLogs("ia_identificacion", "ERROR"):
            salida = self.vuelta(tambos=[otro, TAMBO], ultima_de=ultima_de)
        self.assertEqual(salida[otro]["renguera"], {"error": "RuntimeError: falla rara"})
        self.assertGreater(salida[TAMBO]["renguera"]["identificadas"], 0)

    def test_si_ya_hay_una_identificacion_en_marcha_la_deja_terminar(self):
        vistas = []

        def mientras_tanto(desde, hasta, puertas):
            vistas.append(self.vuelta())                              # la de cada media hora justo cuando alguien apretó el botón
            return list(self.lecturas)
        a_pedido = ident.identificar(TAMBO, "renguera", dias=1, ahora=AHORA, ruta=self.ruta, ruta_config=self.config,
                                     lecturas_de=mientras_tanto, hasta_de=lambda: self.ultima)
        (salida,) = vistas
        self.assertIn("Ya hay una identificación en marcha", salida[TAMBO]["renguera"]["omitido"])
        self.assertGreater(a_pedido["identificadas"], 0)


class ElHiloDeFondo(unittest.TestCase):
    def test_hace_una_vuelta_cada_tanto_y_termina_cuando_se_le_pide(self):
        parar, tres_vueltas, vueltas = threading.Event(), threading.Event(), []

        def vuelta():
            vueltas.append(1)
            if len(vueltas) >= 3:
                tres_vueltas.set()
        hilo = ident.iniciar_hilo(parar=parar, espera_s=0.01, primera_espera_s=0.0, vuelta=vuelta)
        try:
            self.assertTrue(tres_vueltas.wait(20))
        finally:
            parar.set()
            hilo.join(20)
        self.assertFalse(hilo.is_alive())
        self.assertTrue(hilo.daemon, "no tiene que impedir que el servidor se cierre")

    def test_una_vuelta_que_falla_no_mata_al_hilo(self):
        parar, siguio, vueltas = threading.Event(), threading.Event(), []

        def vuelta():
            vueltas.append(1)
            if len(vueltas) == 1:
                raise RuntimeError("falla rara")
            siguio.set()
        with self.assertLogs("ia_identificacion", "ERROR"):
            hilo = ident.iniciar_hilo(parar=parar, espera_s=0.01, primera_espera_s=0.0, vuelta=vuelta)
            try:
                self.assertTrue(siguio.wait(20))
            finally:
                parar.set()
                hilo.join(20)
        self.assertGreaterEqual(len(vueltas), 2)

    def test_si_se_pide_parar_antes_de_la_primera_espera_no_hace_ninguna_vuelta(self):
        parar, vueltas = threading.Event(), []
        parar.set()
        hilo = ident.iniciar_hilo(parar=parar, primera_espera_s=60.0, vuelta=lambda: vueltas.append(1))
        hilo.join(20)
        self.assertFalse(hilo.is_alive())
        self.assertEqual(vueltas, [])

    def test_por_defecto_espera_unos_minutos_antes_de_la_primera_vuelta_y_repasa_cada_media_hora(self):
        self.assertGreaterEqual(ident.PRIMERA_ESPERA_S, 60)
        self.assertGreaterEqual(ident.CADA_AUTOMATICO_S, 600)
        self.assertLessEqual(ident.CADA_AUTOMATICO_S, 3600)


if __name__ == "__main__":
    unittest.main()
