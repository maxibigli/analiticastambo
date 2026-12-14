# -*- coding: utf-8 -*-
"""Ponerle el número de la vaca a lo que mide la cámara, cruzando la hora con las lecturas de la puerta de selección de DelPro.

La cámara de la Jetson ve pasar una vaca pero no sabe cuál es. La puerta de selección (DeLaval DSG, con su lector) sí lo sabe: DelPro
guarda cada pasada por la puerta en `CMSSortResultEvent`, con la vaca y la hora. Cruzando las dos listas por la hora se le puede poner
el número a cada pasada de la cámara. **No se toca ni se escucha ningún equipo de DeLaval**: se lee de la base de DelPro lo que DelPro ya
guardó (solo lectura, como el resto de LactIA).

Hasta dónde llega: lo que se cruza es lo que está en la base. Si la base de LactIA es una copia restaurada, las pasadas más nuevas que la
copia esperan (quedan sin número, no se pierden) y se identifican cuando la base se actualiza. Con la base en vivo es casi inmediato.

CÓMO SE CRUZA (el orden importa):

  1. **Un ordeño a la vez.** Las pasadas se agrupan en ordeños (más de 20 minutos sin pasadas = otro ordeño): el reloj de la cámara y el de
     DelPro pueden derivar un poco entre un ordeño y otro, y dentro de uno no.
  2. **La diferencia de hora.** La cámara y DelPro no tienen el mismo reloj, y la cámara ve a la vaca unos segundos antes o después de que la
     puerta la lea. Si el tambo la cargó (⚙ Configuración › 🧠 IA › «Diferencia de hora»), se usa esa. Si no, se calcula sola: se mide la
     diferencia entre CADA pasada y CADA lectura cercana (hasta ±10 minutos) y se busca la diferencia que más se repite; con cientos de pasadas el
     pico se ve clarísimo, y se exige que destaque sobre el ruido (`Z_MIN_SOLA`). Con pocas pasadas no se calcula: no hay con qué.
  3. **Cuál de las dos horas de DelPro.** La puerta guarda dos: cuándo el lector identificó a la vaca y cuándo la puerta la cortó (puede pasar
     mucho entre una y otra). Según dónde esté la cámara coincide mejor con una o con la otra: se prueban las dos y se queda la que encaja
     más fino.
  4. **Qué tan bien encaja.** Ya corregida la diferencia, lo que sobra entre cada pasada y su lectura es el «desvío» (cuánto varía lo que
     tarda una vaca de la cámara a la puerta). Se calcula de los mismos datos.
  5. **A quién se le pone cada número.** Cada pasada compara las lecturas que tiene cerca y calcula, con ese desvío, qué tan probable es cada
     una (también cuenta la chance de que la pasada sea un falso positivo de la cámara). **Solo se pone el número cuando una lectura explica la
     pasada con `PROB_MIN` de probabilidad o más**, y una lectura le sirve a una sola pasada. Si dos vacas pasaron casi juntas y no hay
     cómo distinguirlas, la pasada queda SIN número: es preferible una pasada sin identificar a una atribuida a la vaca equivocada.

QUÉ NO SE ASUME: que la cámara vea a todas las vacas (puede perderse algunas), ni que no tenga falsos positivos, ni que las vacas pasen
en orden. Sí se asume que lo que tarda una vaca de la cámara a la puerta es parecido de una vez a otra (el desvío chico): si no lo es, no
se identifica nada y la respuesta lo dice.

Lo que NO resuelve: la identificación en el momento (la base de DelPro es la que ya pasó). Para eso hace falta un lector propio o la lectura
en vivo de la puerta, que son otro trabajo (ver `docs/ia-equipo-de-vision.md`).

Cada número puesto así queda marcado en `ia_eventos.db` (`animal_por = 'delpro'`, con la lectura de DelPro, la probabilidad y la diferencia
de hora usada), y se puede deshacer: lo que mandó el equipo con su propio número nunca se toca.
"""
import bisect
import collections
import contextlib
import datetime
import logging
import math
import statistics
import threading
from typing import NamedTuple

import pyodbc

import db
import ia_analiticas
import ia_equipo
import ia_eventos
import rebano

log = logging.getLogger("ia_identificacion")

EPOCA = datetime.datetime(2000, 1, 1)
FORMATO_DELPRO = "%Y-%m-%dT%H:%M:%S"

# --------------------------------------------------------------------------- lo que se puede ajustar
HUECO_ORDENO_S = 1200          # más de 20 minutos sin pasadas: otro ordeño
MIN_PASADAS_SOLA = 60          # para calcular sola la diferencia de hora hacen falta al menos estas (con menos, lo falso se parece a lo cierto)
MIN_PASADAS_A_MANO = 30        # con la diferencia cargada a mano alcanzan menos: igual se comprueba que encaje
Z_MIN_SOLA = 6.0               # cuánto tiene que destacar el pico de coincidencias sobre el ruido (calculándola sola)
Z_MIN_A_MANO = 3.5             # idem con la diferencia cargada a mano (un solo valor a probar, no cientos)
RAZON_PICO_MIN = 1.25          # el pico tiene que ser al menos 1,25 veces el segundo mejor
ENCAJAN_MIN = 0.4              # al menos esta parte de las pasadas tiene que tener su lectura
SIGMA_MIN_S = 0.5              # las horas de la cámara van de a segundo: más fino que esto no hay
SIGMA_MAX_S = 2.5              # si lo que tarda una vaca de la cámara a la puerta varía más que esto, no se identifica
PROB_MIN = 0.90                # con menos probabilidad que esta no se le pone número
FALSAS = 0.10                  # cuánto se supone que la cámara se equivoca (pasadas que no son de ninguna vaca)
RADIO_S = 4.0                  # a qué distancia, ya corregida la diferencia, una lectura puede ser de la pasada
DIAS_POR_DEFECTO = 7
DIAS_MAX = 14
MARGEN_DE_LECTURAS_S = 90      # cuánto más allá de las pasadas se traen lecturas
BIN_S = 0.5
VECINDAD_S = 60.0               # el pico se compara con las diferencias de hora vecinas, hasta esta distancia
ESCALAS_PICO_S = (1.0, 2.0, 4.0)   # anchos de ventana con que se busca el pico: con más ruido el pico es más ancho
VENTANA_MAX_S = 12.0           # hasta dónde se mira alrededor de cada pasada al medir el desvío
REFERENCIAS = ("corte", "lectura")
NOMBRE_DE_REFERENCIA = {"corte": "la hora en que la puerta cortó a la vaca", "lectura": "la hora en que el lector identificó a la vaca"}
MOTIVOS = {                    # por qué un ordeño no se pudo cruzar, listo para mostrarlo
    "pocas_pasadas": "Hubo muy pocas pasadas en ese ordeño para calcular la diferencia de hora entre la cámara y la puerta.",
    "sin_lecturas": "DelPro no tiene lecturas de la puerta de selección en ese horario.",
    "no_encaja": "Las horas de la cámara y las de la puerta no coinciden con ninguna diferencia de hora. Revisá la diferencia cargada a mano, "
                 "las puertas elegidas y que la cámara mire por donde pasan las vacas que van a esa puerta.",
    "impreciso": "Las horas coinciden, pero con tanta dispersión que no se puede asegurar qué vaca es cuál.",
}


class IdentificacionError(ValueError):
    """No se puede identificar (o se pidió algo que no corresponde). El mensaje está listo para mostrarlo."""


class DelProError(IdentificacionError):
    """La base de DelPro no contestó o no tiene lo que hace falta. No es algo mal pedido: más tarde puede andar."""


class EnMarchaError(IdentificacionError):
    """Ya hay una identificación del mismo análisis corriendo (a pedido o sola)."""


class Lectura(NamedTuple):
    """Una pasada de una vaca por la puerta de selección, como la guardó DelPro. Las horas son segundos desde `EPOCA`."""
    oid: int
    corte: float
    lectura: float
    animal: int | None            # None: la puerta no supo quién era
    puerta: int | None
    propio: bool = True           # del rebaño de este tambo


class Cruce(NamedTuple):
    """Cómo salió el cruce de un ordeño: `motivo` None si se pudo; si no, por qué no."""
    motivo: str | None
    desfase_s: float | None
    sigma_s: float | None
    referencia: str | None
    z: float | None
    encajan: float | None
    resultados: list              # uno por pasada: (estado, Lectura | None, probabilidad)


def segundos(momento: datetime.datetime) -> float:
    return (momento - EPOCA).total_seconds()


def momento_de(s: float) -> datetime.datetime:
    return EPOCA + datetime.timedelta(seconds=s)


# --------------------------------------------------------------------------- la diferencia de hora
def _histograma(pasadas: list, tiempos: list, maximo: float) -> list:
    """Cuántas veces aparece cada diferencia (pasada − lectura), de `-maximo` a `+maximo`, de a `BIN_S`."""
    n = int(2 * maximo / BIN_S) + 1
    h = [0] * n
    for c in pasadas:
        a = bisect.bisect_left(tiempos, c - maximo)
        b = bisect.bisect_right(tiempos, c + maximo)
        for g in tiempos[a:b]:
            h[min(n - 1, int((c - g + maximo) / BIN_S))] += 1
    return h


def _ventanas(h: list, k: int) -> list:
    """La suma de cada ventana de ±k casilleros, por centro (de `k` a `len(h) − 1 − k`)."""
    p = [0]
    for v in h:
        p.append(p[-1] + v)
    return [p[i + k + 1] - p[i - k] for i in range(k, len(h) - k)]


def _destaque(ventanas: list, centro: int, k: int) -> tuple:
    """`(pico, z, razón)` de la ventana `centro`. El `z` compara el pico con las ventanas VECINAS (a más de 3 ventanas del centro y hasta
    `VECINDAD_S` de distancia): el piso del histograma no es parejo, baja hacia los costados cuando el ordeño es corto (las pasadas y las
    lecturas dejan de superponerse), y contra todo lo lejano cualquier diferencia chica parecía un pico (6,7 % de falsos en ordeños de 15 a 60
    pasadas al azar; contra las vecinas, ninguno desde 60). La `razón` es contra la mejor de las ventanas lejanas, sean cuales sean."""
    pico = ventanas[centro]
    lejos = [(j, v) for j, v in enumerate(ventanas) if abs(j - centro) > 3 * k]
    if len(lejos) < 10:
        return pico, 0.0, 0.0
    vecindad = int(VECINDAD_S / BIN_S)
    cerca = [v for j, v in lejos if abs(j - centro) <= vecindad]
    if len(cerca) < 10:
        cerca = [v for _, v in lejos]
    media, desvio = statistics.fmean(cerca), statistics.pstdev(cerca)
    z = (pico - media) / max(desvio, math.sqrt(max(media, 1.0)))
    return pico, z, pico / max(max(v for _, v in lejos), 1)


def _desfase_de_un_pico(pasadas: list, tiempos: list, maximo: float, fijo: float | None = None) -> tuple | None:
    """`(diferencia, z, razón, ancho)` de la diferencia que más coincidencias junta (o de `fijo`, la cargada a mano), probando varios anchos de
    ventana y quedándose con el que más destaca; o None si no hay con qué. Con poco ruido el pico es finito y angosto, con más se ensancha."""
    h = _histograma(pasadas, tiempos, maximo)
    mejor = None
    for escala in ESCALAS_PICO_S:
        k = max(1, int(round(escala / BIN_S)))
        ventanas = _ventanas(h, k)
        if not ventanas:
            continue
        if fijo is None:
            centro = max(range(len(ventanas)), key=ventanas.__getitem__)
        else:
            centro = min(max(int((fijo + maximo) / BIN_S) - k, 0), len(ventanas) - 1)
        _, z, razon = _destaque(ventanas, centro, k)
        if mejor is None or z > mejor[1]:
            mejor = ((centro + k + 0.5) * BIN_S - maximo, z, razon, escala)
    return mejor


def _normal(r: float, sigma: float) -> float:
    return math.exp(-0.5 * (r / sigma) ** 2) / (sigma * 2.5066282746310002)


def _masa_en_ventana(mu: float, sigma: float, ventana: float) -> float:
    """Qué parte de una normal (media `mu`, desvío `sigma`) cae dentro de ±`ventana` alrededor de cero."""
    raiz2 = sigma * math.sqrt(2.0)
    return max(0.5 * (math.erf((ventana - mu) / raiz2) - math.erf((-ventana - mu) / raiz2)), 1e-9)


def _varianza_truncada(sigma: float, ventana: float) -> float:
    """La varianza de una normal centrada de desvío `sigma` cortada a ±`ventana`."""
    a = ventana / sigma
    masa = math.erf(a / math.sqrt(2.0))
    if masa < 1e-12:
        return ventana ** 2 / 3.0
    return sigma ** 2 * (1.0 - 2.0 * a * math.exp(-0.5 * a * a) / math.sqrt(2.0 * math.pi) / masa)


def _sigma_de_varianza(varianza: float, ventana: float) -> float:
    """El desvío de la normal que, cortada a ±`ventana`, tiene esa varianza (la que se ve es la de la parte que quedó adentro)."""
    bajo, alto = 0.05, 60.0
    for _ in range(60):
        medio = (bajo + alto) / 2
        if _varianza_truncada(medio, ventana) < varianza:
            bajo = medio
        else:
            alto = medio
    return (bajo + alto) / 2


def _ajuste_en_ventana(corridas: list, tiempos: list, ventana: float, mu: float, sigma: float, pi: float) -> tuple:
    """Una pasada de EM con las lecturas hasta ±`ventana` de cada pasada: mezcla de «es su lectura» (normal cortada a la ventana) y «es
    casualidad» (pareja en la ventana). `(mu, sigma, pi, encajan)`."""
    residuos = []
    for c in corridas:
        a = bisect.bisect_left(tiempos, c - ventana)
        b = bisect.bisect_right(tiempos, c + ventana)
        residuos.extend(c - g for g in tiempos[a:b])
    if not residuos:
        return mu, sigma, 0.0, 0.0
    fondo = 1.0 / (2 * ventana)

    def pesos_de(mu_, sigma_, pi_):
        masa = _masa_en_ventana(mu_, sigma_, ventana)
        out = []
        for r in residuos:
            f = pi_ * _normal(r - mu_, sigma_) / masa
            out.append(f / (f + (1 - pi_) * fondo))
        return out

    for _ in range(60):
        pesos = pesos_de(mu, sigma, pi)
        total = sum(pesos)
        if total < 1e-9:
            break
        mu_nuevo = sum(p * r for p, r in zip(pesos, residuos)) / total
        var = sum(p * (r - mu_nuevo) ** 2 for p, r in zip(pesos, residuos)) / total
        sigma_nuevo = min(max(_sigma_de_varianza(var, ventana), SIGMA_MIN_S), 4 * SIGMA_MAX_S)
        pi_nuevo = min(max(total / len(residuos), 0.01), 0.99)
        parado = abs(mu_nuevo - mu) < 1e-4 and abs(sigma_nuevo - sigma) < 1e-4 and abs(pi_nuevo - pi) < 1e-5
        mu, sigma, pi = mu_nuevo, sigma_nuevo, pi_nuevo
        if parado:
            break
    return mu, sigma, pi, min(sum(pesos_de(mu, sigma, pi)) / len(corridas), 1.0)


def _afinar(pasadas: list, tiempos: list, desfase: float, ventana: float = RADIO_S) -> tuple:
    """Afina la diferencia de hora y mide el desvío de lo que tarda una vaca de la cámara a la puerta, con lo que queda entre cada pasada y
    las lecturas cercanas. Se empieza mirando ±`ventana` y, si el desvío resulta grande para esa ventana (la campana quedaría cortada y
    el desvío medido de menos), se agranda y se repite. `(desfase, sigma, encajan)`: `encajan` es la parte de las pasadas que tiene su lectura."""
    corridas = [c - desfase for c in pasadas]
    mu, sigma, pi, encajan = 0.0, 1.0, 0.3, 0.0
    for _ in range(4):
        mu, sigma, pi, encajan = _ajuste_en_ventana(corridas, tiempos, ventana, mu, sigma, pi)
        mas = min(max(RADIO_S, 3.5 * sigma + abs(mu)), VENTANA_MAX_S)
        if mas <= ventana * 1.1 or pi <= 0.011:
            break
        ventana = mas
    return desfase + mu, sigma, encajan


# --------------------------------------------------------------------------- a quién se le pone cada número
def _asignar(pasadas: list, lecturas: list, tiempos: list, desfase: float, sigma: float) -> list:
    """Una entrada por pasada: `(estado, Lectura | None, probabilidad)`. Estados: «identificada», «ambigua», «sin_lectura», «repetida», «sin_numero»,
    «otro_rebano»."""
    n = len(pasadas)
    resultados = [("sin_lectura", None, 0.0)] * n
    candidatas = []                                         # (probabilidad, pasada, lectura) de las que pasan el corte
    radio = max(RADIO_S, 3.0 * sigma)
    for i, c in enumerate(pasadas):
        t = c - desfase
        a = bisect.bisect_left(tiempos, t - radio)
        b = bisect.bisect_right(tiempos, t + radio)
        if a == b:
            continue
        cerca = bisect.bisect_right(tiempos, t + 60) - bisect.bisect_left(tiempos, t - 60)
        densidad = max(cerca / 120.0, 0.01)                 # lecturas por segundo alrededor de esta pasada
        fondo = FALSAS / (1 - FALSAS) * densidad
        pesos = [(_normal(t - tiempos[j], sigma), j) for j in range(a, b)]
        suma = fondo + sum(p for p, _ in pesos)
        p, j = max(pesos)
        prob = p / suma
        if prob < PROB_MIN:
            resultados[i] = ("ambigua", None, prob)
            continue
        lectura = lecturas[j]
        if lectura.animal is None:
            resultados[i] = ("sin_numero", lectura, prob)
        elif not lectura.propio:
            resultados[i] = ("otro_rebano", lectura, prob)
        else:
            candidatas.append((prob, i, j))
    usadas = set()
    for prob, i, j in sorted(candidatas, key=lambda x: (-x[0], x[1])):
        if j in usadas:
            resultados[i] = ("repetida", lecturas[j], prob)
            continue
        usadas.add(j)
        resultados[i] = ("identificada", lecturas[j], prob)
    return resultados


def _ajustar(pasadas: list, tiempos: list, maximo: float, fijo: float | None, hasta: float | None = None) -> tuple | None:
    """`(desfase, sigma, z, encajan)` con una de las dos horas de DelPro; `("poco_claro", z)` si las coincidencias no destacan del ruido; None
    si no hay con qué. `hasta`: hasta dónde llegan las lecturas de la base: las pasadas de después no pueden tener su lectura todavía y no
    cuentan para saber cuántas encajan."""
    pico = _desfase_de_un_pico(pasadas, tiempos, maximo, fijo)
    if pico is None:
        return None
    grueso, z, razon, ancho = pico
    minimo_z = Z_MIN_A_MANO if fijo is not None else Z_MIN_SOLA
    if z < minimo_z or (fijo is None and razon < RAZON_PICO_MIN):
        return ("poco_claro", z)
    inicio = fijo if fijo is not None else grueso
    cubiertas = pasadas if hasta is None else [c for c in pasadas if c - inicio <= hasta]
    if not cubiertas:
        return ("poco_claro", z)
    desfase, sigma, encajan = _afinar(cubiertas, tiempos, inicio, max(RADIO_S, 2.0 * ancho + 1.0))
    return desfase, sigma, z, encajan


def cruzar(pasadas: list, lecturas: list, desfase_a_mano: float | None = None, hasta: float | None = None,
           maximo: float = ia_equipo.DESFASE_MAX_S) -> Cruce:
    """Cruza las pasadas de UN ordeño (horas ordenadas, en segundos) con las lecturas de la puerta de esa franja (ordenadas por `corte`).

    `desfase_a_mano`: la diferencia de hora (cámara − puerta) que cargó el tambo; sin ella se calcula. `hasta`: hasta qué hora llegan las lecturas
    de la base (una pasada posterior todavía no se puede cruzar: queda pendiente, no «sin lectura»)."""
    sin = lambda motivo: Cruce(motivo, None, None, None, None, None, [("sin_cruce", None, 0.0)] * len(pasadas))
    minimo = MIN_PASADAS_A_MANO if desfase_a_mano is not None else MIN_PASADAS_SOLA
    if len(pasadas) < minimo:
        return sin("pocas_pasadas")
    if not lecturas:
        return sin("sin_lecturas")
    mejor = None
    visto_poco_claro = False
    for referencia in REFERENCIAS:
        if desfase_a_mano is not None and referencia != "corte":
            continue                                        # lo cargado a mano es contra la hora en que la puerta cortó
        orden = sorted(range(len(lecturas)), key=lambda j: getattr(lecturas[j], referencia))
        tiempos = [getattr(lecturas[j], referencia) for j in orden]
        ajuste = _ajustar(pasadas, tiempos, maximo, desfase_a_mano, hasta)
        if ajuste is None:
            continue
        if ajuste[0] == "poco_claro":
            visto_poco_claro = True
            continue
        desfase, sigma, z, encajan = ajuste
        if mejor is None or z > mejor[2]:
            mejor = (desfase, sigma, z, encajan, referencia, tiempos, [lecturas[j] for j in orden])
    if mejor is None:
        return sin("no_encaja" if (visto_poco_claro or desfase_a_mano is not None) else "sin_lecturas")
    desfase, sigma, z, encajan, referencia, tiempos, ordenadas = mejor
    if encajan < ENCAJAN_MIN:
        return Cruce("no_encaja", desfase, sigma, referencia, z, encajan, [("sin_cruce", None, 0.0)] * len(pasadas))
    if sigma > SIGMA_MAX_S:
        return Cruce("impreciso", desfase, sigma, referencia, z, encajan, [("sin_cruce", None, 0.0)] * len(pasadas))
    resultados = _asignar(pasadas, ordenadas, tiempos, desfase, sigma)
    if hasta is not None:
        resultados = [("pendiente", None, 0.0) if r[0] != "identificada" and c - desfase > hasta - RADIO_S else r
                      for c, r in zip(pasadas, resultados)]
    return Cruce(None, desfase, sigma, referencia, z, encajan, resultados)


def ordenos(horas: list) -> list:
    """Los tramos `(desde, hasta)` de índices de una lista de horas ordenadas: más de `HUECO_ORDENO_S` sin pasadas es otro ordeño."""
    tramos, inicio = [], 0
    for i in range(1, len(horas)):
        if horas[i] - horas[i - 1] > HUECO_ORDENO_S:
            tramos.append((inicio, i))
            inicio = i
    if horas:
        tramos.append((inicio, len(horas)))
    return tramos


# --------------------------------------------------------------------------- las lecturas de DelPro
# La lectura va en DOS pedidos a propósito. Las lecturas de la puerta (`CMSSortResultEvent`) y sus puertas son dos tablas chicas y salen al
# instante; el número de la vaca está en la tabla grande de eventos (`AbstractAnimalEvent`) y se pide después, solo de los eventos que
# hacen falta y de a lotes. Un solo pedido con todo junto dejaba al plan de SQL Server decidir cómo cruzarlas, y en una base con poca
# memoria ese cruce llegó a tardar minutos para lo que en otra corrida tardaba décimas.
LOTE_DE_OID = 500
MAX_LECTURAS_POR_DIA = 40000


def _sql_de_puerta(desde: datetime.datetime, hasta: datetime.datetime, puertas) -> str:
    """Primer pedido: las lecturas de la puerta entre dos horas, con la hora en que el lector identificó a la vaca, la hora en que la
    puerta la cortó y qué puerta fue. Las fechas y las puertas se arman acá, de datetimes y enteros: nada de lo que escribe un usuario
    llega al SQL."""
    cond_puertas = ""
    if puertas:
        cond_puertas = " AND g.GateNumber IN (" + ", ".join(str(int(p)) for p in sorted(puertas)) + ")"
    return f"""SELECT s.OID, s.CutDateTime, s.CutIdTime, g.GateNumber
        FROM CMSSortResultEvent s
        LEFT JOIN CMSSortGateDevice g ON g.OID = s.CutGate
        WHERE s.CutDateTime >= '{desde.strftime(FORMATO_DELPRO)}' AND s.CutDateTime < '{hasta.strftime(FORMATO_DELPRO)}'{cond_puertas}
        ORDER BY s.CutDateTime"""


def _sql_de_animales(oids, rebanos) -> str:
    """Segundo pedido: de esos eventos, qué vaca era (su número en DelPro) y si hoy es del rebaño del tambo (una vaca que ya no está en
    ningún rodeo, vendida o muerta, no lo es). Los OID salen del primer pedido y se pasan por `int`."""
    propio = rebano.condicion_herd("g_tb", rebanos)
    es_propio = "1" if propio is None else f"CASE WHEN {propio} THEN 1 ELSE 0 END"
    lista = ", ".join(str(int(o)) for o in sorted(set(oids)))
    return f"""SELECT a.OID, b.Number, {es_propio} AS propio
        FROM AbstractAnimalEvent a
        INNER JOIN BasicAnimal b ON b.OID = a.BasicAnimal
        LEFT JOIN AnimalGroup g_tb ON g_tb.OID = b.[Group]
        WHERE a.OID IN ({lista}) AND a.GCRecord IS NULL"""


def _hora(valor) -> datetime.datetime | None:
    if not valor:
        return None
    try:
        return datetime.datetime.fromisoformat(str(valor))
    except ValueError:
        return None


def _entero(valor) -> int | None:
    return int(valor) if isinstance(valor, (int, float)) and not isinstance(valor, bool) else None


def _lectura_de(fila: list, animales: dict) -> Lectura | None:
    """Una lectura de la puerta. Si DelPro no tiene a qué vaca corresponde (evento borrado, o sin vaca), queda como una lectura de
    vaca desconocida: sigue siendo algo que pasó por la puerta, y por eso compite con las demás, pero no sirve para ponerle número a nadie."""
    oid, corte, lectura, puerta = fila[:4]
    h_corte = _hora(corte)
    if h_corte is None or _entero(oid) is None:
        return None
    h_lectura = _hora(lectura) or h_corte
    numero, propio = animales.get(int(oid), (None, False))
    numero = int(numero) if _entero(numero) is not None and numero > 0 else None
    return Lectura(int(oid), segundos(h_corte), segundos(h_lectura), numero, _entero(puerta), bool(propio) and numero is not None)


def _error_de_delpro(exc: pyodbc.Error) -> DelProError:
    """Un error de la base de DelPro dicho de una forma que se le puede mostrar a quien lo pidió: el texto de SQL trae nombres internos del
    servidor y no sale de acá. Lo usan todas las preguntas a la base, para que ninguna deje pasar el error crudo (el botón lo mostraría como un 500)."""
    demora = bool(exc.args) and exc.args[0] == "HYT00"
    return DelProError("DelPro tardó demasiado en contestar. Probá de nuevo en unos minutos." if demora else
                       "No se pudo leer la base de DelPro. Probá de nuevo en unos minutos.")


def _consultar(sql: str, tambo: str, max_filas: int) -> dict:
    """Un pedido a la base de DelPro con los errores traducidos a algo que se le puede mostrar a quien lo pidió."""
    try:
        return db.run_query(sql, tambo=tambo, max_rows=max_filas)
    except db.TablaNoDisponibleError:
        raise DelProError("La base de DelPro de este tambo no tiene las lecturas de la puerta de selección: no hay con qué "
                          "identificar.") from None
    except pyodbc.Error as exc:
        raise _error_de_delpro(exc) from None


def leer_tiempos_de_puerta(tambo: str, desde: datetime.datetime, hasta: datetime.datetime, puertas=()) -> list:
    """Solo el primer pedido: cuándo pasó cada vaca por la puerta, sin saber cuál era (`animal` queda vacío). Sirve para medir el
    cruce, que solo necesita las horas."""
    filas, corte = [], desde
    while corte < hasta:
        siguiente = min(corte + datetime.timedelta(days=1), hasta)
        r = _consultar(_sql_de_puerta(corte, siguiente, puertas), tambo, MAX_LECTURAS_POR_DIA)
        if r["truncated"]:
            raise IdentificacionError("DelPro tiene demasiadas lecturas en un día para esta consulta: probá con menos días.")
        filas.extend(r["rows"])
        corte = siguiente
    return [x for x in (_lectura_de(f, {}) for f in filas) if x is not None]


def leer_lecturas(tambo: str, desde: datetime.datetime, hasta: datetime.datetime, puertas=()) -> list:
    """Las lecturas de la puerta de selección que DelPro tiene entre `desde` y `hasta`, con la vaca de cada una."""
    rebanos = rebano.por_defecto(tambo)
    filas, corte = [], desde
    while corte < hasta:                                   # de a un día, para no pedirle de más a la base
        siguiente = min(corte + datetime.timedelta(days=1), hasta)
        r = _consultar(_sql_de_puerta(corte, siguiente, puertas), tambo, MAX_LECTURAS_POR_DIA)
        if r["truncated"]:
            raise IdentificacionError("DelPro tiene demasiadas lecturas en un día para esta consulta: probá con menos días.")
        filas.extend(r["rows"])
        corte = siguiente
    oids = [int(f[0]) for f in filas if _entero(f[0]) is not None]
    animales: dict = {}
    for i in range(0, len(oids), LOTE_DE_OID):
        r = _consultar(_sql_de_animales(oids[i:i + LOTE_DE_OID], rebanos), tambo, 2 * LOTE_DE_OID)
        for oid, numero, propio in r["rows"]:
            if _entero(oid) is not None:
                animales[int(oid)] = (numero, propio)
    return [x for x in (_lectura_de(f, animales) for f in filas) if x is not None]


def ultima_lectura(tambo: str) -> datetime.datetime | None:
    """Hasta cuándo llega lo que DelPro tiene guardado de la puerta (la base puede ser una copia de hace horas)."""
    try:
        r = db.run_query("SELECT MAX(CutDateTime) FROM CMSSortResultEvent", tambo=tambo)
    except db.TablaNoDisponibleError:
        return None
    except pyodbc.Error as exc:
        raise _error_de_delpro(exc) from None
    return _hora(r["rows"][0][0]) if r["rows"] else None


# --------------------------------------------------------------------------- identificar
def _proceso(tambo: str, analitica: str, ruta: str | None) -> dict:
    jetson, problema = ia_analiticas.jetson_de(tambo, ruta)
    if problema:
        raise IdentificacionError(problema)
    if analitica not in ia_analiticas.CLAVES:
        raise IdentificacionError("Ese análisis no existe.")
    if not any(a["disponible"] for a in ia_analiticas.ANALITICAS if a["clave"] == analitica):
        raise IdentificacionError("Ese análisis todavía no está disponible.")
    proceso = jetson["procesos"].get(analitica) or ia_equipo.proceso_de_fabrica()
    if proceso["identificacion"] != "delpro":
        raise IdentificacionError("Este análisis no está configurado para identificar a las vacas con DelPro "
                                  "(⚙ Configuración › 🧠 IA › Jetson y cámaras › «Cómo se identifica la vaca»).")
    return proceso


_EN_MARCHA: set = set()
_CANDADO = threading.Lock()


@contextlib.contextmanager
def _una_a_la_vez(tambo: str, analitica: str):
    """Una sola identificación por tambo y análisis a la vez, sea a pedido o sola: dos juntas leerían lo mismo de DelPro dos veces y se pisarían
    al guardar."""
    clave = (tambo, analitica)
    with _CANDADO:
        if clave in _EN_MARCHA:
            raise EnMarchaError("Ya hay una identificación en marcha para este análisis. Esperá a que termine y volvé a mirar.")
        _EN_MARCHA.add(clave)
    try:
        yield
    finally:
        with _CANDADO:
            _EN_MARCHA.discard(clave)


def identificar(tambo: str, analitica: str = "renguera", dias: int = DIAS_POR_DEFECTO, rehacer: bool = False, simular: bool = False,
                ahora: datetime.datetime | None = None, ruta: str | None = None, ruta_config: str | None = None,
                lecturas_de=None, hasta_de=None, origen: str = "a_pedido") -> dict:
    """Le pone el número de la vaca a las pasadas sin identificar de los últimos `dias` días y devuelve qué pasó.

    `rehacer`: se vuelve a calcular todo, también lo que este cruce ya había puesto (los números que mandó el equipo no se tocan): sirve si se
    cambió la diferencia de hora o las puertas. Lo anterior se reemplaza recién cuando el cálculo nuevo está listo. `simular`: hace todo menos
    guardar (y en `deshechas` cuenta los números que se desharían). `origen`: «a_pedido» o «automatica» (queda en el resumen, para la pantalla).
    `lecturas_de(desde, hasta, puertas)` y `hasta_de()` son para las pruebas (por defecto leen la base de DelPro del tambo)."""
    ahora = ahora or datetime.datetime.now()
    if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= DIAS_MAX:
        raise IdentificacionError(f"Los días tienen que ser un número de 1 a {DIAS_MAX}.")
    proceso = _proceso(tambo, analitica, ruta_config)
    with _una_a_la_vez(tambo, analitica):
        return _identificar(tambo, analitica, proceso, dias, rehacer, simular, ahora, ruta, lecturas_de, hasta_de, origen)


def _identificar(tambo: str, analitica: str, proceso: dict, dias: int, rehacer: bool, simular: bool, ahora: datetime.datetime,
                 ruta: str | None, lecturas_de, hasta_de, origen: str) -> dict:
    puertas = proceso["puertas"]
    a_mano = proceso["desfase_s"]
    desde = (ahora - datetime.timedelta(days=dias)).strftime(ia_eventos.FORMATO)
    hasta = ahora.strftime(ia_eventos.FORMATO)
    # Con `rehacer` se vuelven a calcular también las que ya tenían un número del cruce, pero NO se las deshace hasta tener el resultado nuevo:
    # si DelPro no contesta, lo que estaba puesto sigue puesto.
    deshechas = ia_eventos.contar_identificaciones(tambo, analitica, desde, hasta, ruta=ruta) if rehacer else 0
    pendientes = ia_eventos.pasadas_sin_animal(tambo, analitica, desde, hasta, ruta=ruta, incluir_delpro=rehacer)
    resumen = {"analitica": analitica, "desde": desde.replace(" ", "T"), "hasta": hasta.replace(" ", "T"), "dias": dias, "simulado": bool(simular),
               "rehecho": bool(rehacer), "deshechas": deshechas, "pasadas": len(pendientes), "identificadas": 0, "ambiguas": 0, "sin_lectura": 0,
               "sin_numero": 0, "sin_cruce": 0, "pendientes": 0, "ordenos": [], "ultima_lectura": None, "desfase_a_mano": a_mano,
               "puertas": list(puertas), "origen": origen, "cuando": ahora.isoformat(timespec="seconds")}
    if not pendientes:
        _guardar_resumen(tambo, analitica, resumen, simular, ahora, ruta)
        return resumen
    horas = [segundos(datetime.datetime.strptime(m, ia_eventos.FORMATO)) for _, m in pendientes]
    margen = ia_equipo.DESFASE_MAX_S + MARGEN_DE_LECTURAS_S
    lecturas = (lecturas_de or (lambda d, h, p: leer_lecturas(tambo, d, h, p)))(
        momento_de(horas[0] - margen), momento_de(horas[-1] + margen), puertas)
    ultima = (hasta_de or (lambda: ultima_lectura(tambo)))()
    resumen["ultima_lectura"] = ultima.isoformat(timespec="seconds") if ultima else None
    lecturas = sorted(lecturas, key=lambda x: x.corte)
    cortes = [x.corte for x in lecturas]
    para_guardar = []
    for inicio, fin in ordenos(horas):
        franja = horas[inicio:fin]
        a = bisect.bisect_left(cortes, franja[0] - margen)
        b = bisect.bisect_right(cortes, franja[-1] + margen)
        cruce = cruzar(franja, lecturas[a:b], a_mano, segundos(ultima) if ultima else None)
        conteo = collections.Counter()
        for (n, _), (estado, lectura, prob) in zip(pendientes[inicio:fin], cruce.resultados):
            conteo[estado] += 1
            if estado == "identificada":
                para_guardar.append((n, lectura.animal, lectura.oid, round(prob, 4), round(cruce.desfase_s, 2)))
        resumen["identificadas"] += conteo["identificada"]
        resumen["ambiguas"] += conteo["ambigua"] + conteo["repetida"]
        resumen["sin_lectura"] += conteo["sin_lectura"]
        resumen["sin_numero"] += conteo["sin_numero"] + conteo["otro_rebano"]
        resumen["sin_cruce"] += conteo["sin_cruce"]
        resumen["pendientes"] += conteo["pendiente"]
        resumen["ordenos"].append({
            "desde": momento_de(franja[0]).isoformat(timespec="seconds"), "hasta": momento_de(franja[-1]).isoformat(timespec="seconds"),
            "pasadas": len(franja), "identificadas": conteo["identificada"], "motivo": cruce.motivo,
            "desfase_s": None if cruce.desfase_s is None else round(cruce.desfase_s, 1),
            "sigma_s": None if cruce.sigma_s is None else round(cruce.sigma_s, 2),
            "referencia": cruce.referencia, "z": None if cruce.z is None else round(cruce.z, 1),
            "encajan": None if cruce.encajan is None else round(cruce.encajan, 2)})
    resumen["ordenos"] = resumen["ordenos"][-40:]
    if not simular:
        ia_eventos.reemplazar_identificaciones(tambo, analitica, desde, hasta, para_guardar, deshacer=rehacer, ruta=ruta)
    _guardar_resumen(tambo, analitica, resumen, simular, ahora, ruta)
    return resumen


def _guardar_resumen(tambo: str, analitica: str, resumen: dict, simular: bool, ahora: datetime.datetime, ruta: str | None) -> None:
    if not simular:
        ia_eventos.guardar_resumen_identificacion(tambo, analitica, resumen, ahora, ruta=ruta)


# --------------------------------------------------------------------------- sola, cada tanto
DIAS_AUTOMATICO = 2            # hasta cuántos días hacia atrás repasa lo que quedó sin número
CADA_AUTOMATICO_S = 1800       # cada cuánto mira (si DelPro no tiene nada nuevo, cada vuelta es una sola pregunta chica)
PRIMERA_ESPERA_S = 300         # al arrancar el servidor, unos minutos de gracia antes de la primera vuelta
_vistas: dict = {}             # (tambo, análisis) -> lo que había la última vez que se identificó: para no repetir lo mismo cada media hora


def _firma(ultima: datetime.datetime, pendientes: list) -> tuple:
    """Qué se podría identificar hoy: hasta dónde llega lo que DelPro tiene guardado y cuántas pasadas sin número ya podrían tener su lectura. Las
    pasadas más nuevas que la base no cuentan: llegan solas, y con ellas no hay nada nuevo que probar hasta que la base avance."""
    limite = segundos(ultima) + ia_equipo.DESFASE_MAX_S + MARGEN_DE_LECTURAS_S
    alcanzables = sum(1 for _, m in pendientes if segundos(datetime.datetime.strptime(m, ia_eventos.FORMATO)) <= limite)
    return ultima, alcanzables


def _sin_numero(tambo: str, analitica: str, ahora: datetime.datetime, ruta: str | None) -> list:
    desde = (ahora - datetime.timedelta(days=DIAS_AUTOMATICO)).strftime(ia_eventos.FORMATO)
    return ia_eventos.pasadas_sin_animal(tambo, analitica, desde, ahora.strftime(ia_eventos.FORMATO), ruta=ruta)


def _vuelta_de(tambo: str, analitica: str, ahora: datetime.datetime, ruta: str | None, ruta_config: str | None, ultima_de, lecturas_de) -> dict:
    try:
        _proceso(tambo, analitica, ruta_config)
    except IdentificacionError as exc:
        return {"omitido": str(exc)}
    pendientes = _sin_numero(tambo, analitica, ahora, ruta)
    if not pendientes:
        return {"omitido": "No hay pasadas sin número."}
    ultima = (ultima_de or (lambda: ultima_lectura(tambo)))()
    if ultima is None:
        return {"omitido": "DelPro no tiene lecturas de la puerta de selección."}
    antes = _firma(ultima, pendientes)
    if _vistas.get((tambo, analitica)) == antes:
        return {"omitido": "Sin novedades desde la última vez."}
    resumen = identificar(tambo, analitica, DIAS_AUTOMATICO, ahora=ahora, ruta=ruta, ruta_config=ruta_config, lecturas_de=lecturas_de,
                          hasta_de=lambda: ultima, origen="automatica")
    _vistas[(tambo, analitica)] = _firma(ultima, _sin_numero(tambo, analitica, ahora, ruta))      # lo que quedó sin número ya se probó con esta base
    return resumen


def pasada_automatica(tambos=None, ahora: datetime.datetime | None = None, ruta: str | None = None, ruta_config: str | None = None,
                      ultima_de=None, lecturas_de=None) -> dict:
    """Una vuelta del hilo de fondo: para cada tambo y análisis encendido que se identifica con DelPro, si hay pasadas sin número y DelPro tiene algo
    nuevo desde la última vez, las identifica (lo mismo que el botón, de los últimos `DIAS_AUTOMATICO` días). Devuelve `{tambo: {análisis: lo que
    pasó}}`: el resumen, `{"omitido": motivo}` o `{"error": texto}`. Lo que falle en un tambo no frena a los demás."""
    ahora = ahora or datetime.datetime.now()
    if tambos is None:
        import tambos as _tambos
        tambos = _tambos.ids()                              # los dados de baja no se identifican
    salida: dict = {}
    for tambo in tambos:
        for analitica in sorted(ia_analiticas.habilitadas(tambo, ruta_config)):
            try:
                resultado = _vuelta_de(tambo, analitica, ahora, ruta, ruta_config, ultima_de, lecturas_de)
            except EnMarchaError as exc:
                resultado = {"omitido": str(exc)}
            except IdentificacionError as exc:
                log.warning("identificación automática de %s/%s: %s", tambo, analitica, exc)
                resultado = {"error": str(exc)}
            except Exception as exc:  # noqa: BLE001 - un tambo que falla no puede tirar el hilo ni frenar a los demás
                log.exception("identificación automática de %s/%s falló", tambo, analitica)
                resultado = {"error": f"{type(exc).__name__}: {exc}"}
            salida.setdefault(tambo, {})[analitica] = resultado
    return salida


def iniciar_hilo(parar: threading.Event | None = None, espera_s: float | None = None, primera_espera_s: float | None = None,
                 vuelta=None):
    """Arranca el hilo que identifica solo, cada `CADA_AUTOMATICO_S` (y una vez poco después de arrancar). Cada vuelta va en su propio try/except.
    `parar`, `espera_s`, `primera_espera_s` y `vuelta` son para las pruebas.

    NO se arranca al importar `app`: lo llama `servidor.py` después de tomar el candado de instancia única, para que `precalentar.py`, los
    diagnósticos y las pruebas no tengan cada uno el suyo."""
    parar = parar or threading.Event()
    vuelta = vuelta or pasada_automatica

    def bucle():
        parar.wait(PRIMERA_ESPERA_S if primera_espera_s is None else primera_espera_s)
        while not parar.is_set():
            try:
                vuelta()
            except Exception:  # noqa: BLE001
                log.exception("identificación automática: la vuelta falló")
            parar.wait(CADA_AUTOMATICO_S if espera_s is None else espera_s)

    hilo = threading.Thread(target=bucle, name="identificacion-ia", daemon=True)
    hilo.start()
    return hilo
