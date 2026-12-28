# -*- coding: utf-8 -*-
"""Tasa de preñez: el embudo reproductivo por ciclo de 21 días y por mes.

De todas las vacas que estaban en condiciones de recibir servicio, ¿a cuántas
se les detectó celo? De esas, ¿a cuántas se inseminó? Y de esas, ¿cuántas
quedaron preñadas? Cada escalón que se pierde tiene una causa distinta y se
arregla de forma distinta:

    aptas → con celo      detección de celo (observación, podómetros, collares)
    con celo → inseminada  disponibilidad de inseminador, semen, decisión
    inseminada → preñada   calidad del semen, momento del servicio, sanidad

FÓRMULAS, verificadas contra el informe de DelPro (ciclo 1: aptas 1.112, con
celo 563, inseminadas 545, preñadas 229, abortos 33):

    % Celo         = con celo / aptas            563/1112 = 51%  ✓
    % Inseminación = inseminadas / aptas         545/1112 = 49%  ✓
    % Preñadas     = preñadas / aptas            229/1112 = 21%  ✓
    % Concepción   = preñadas / inseminadas      229/545  = 42%  ✓
    % Aborto       = abortos / preñadas          33/229   = 14%  ✓

APTAS es la parte que hubo que reconstruir, porque DDM no guarda una lista de
elegibles por fecha. Reglas de las VACAS, deducidas el 27/12/2026 comparando
cuatro períodos de 22 días de La Ponderosa contra el informe de DelPro (no
están escritas en ningún documento de DelPro). Una vaca es apta si:

  * no estaba preñada al empezar. Un ABORTO termina la preñez igual que un
    parto: la que abortó vuelve a ser apta;
  * seguía en el rodeo y sin decisión de descarte (de esta lactancia) el
    último día del período;
  * estuvo disponible más de la mitad del período: pasada la espera
    voluntaria y sin una inseminación vieja que espera chequeo. Cuando pasan
    más días que «Diagnóstico de gestación 1» desde su último servicio, sin
    celo, chequeo ni aborto posteriores, deja de contar como disponible.

    período de 2026    DelPro (aptas/insem./preñ./abortos)   con estas reglas
    09/01 al 30/01     358 / 184 /  65 /  6                  359 / 182 /  64 /  6
    04/07 al 25/07     399 / 238 / 103 / 16                  400 / 237 / 106 / 17
    08/09 al 29/09     519 / 312 / 167 /  1                  516 / 306 / 165 /  1
    05/12 al 26/12     483 / 222 /   0 /  0                  486 / 222 /   0 /  0

Hasta ese día alcanzaba con cruzar la espera voluntaria el último día y daba
322, 482, 609 y 567 aptas. El rebaño sale de `rebano.filtro_del_animal`.

NOVILLAS: es apta la que al terminar el ciclo ya tenía la edad de primera
inseminación y todavía no había empezado su primera lactancia, aunque haya
parido después (con las mismas condiciones de rodeo y preñez que las vacas). La
fecha de la primera lactancia sale del historial de DelPro
(`HistoryAnimalLactationInfo`, unido por `HistoryAnimal.ReferenceId`), y un
parto cargado antes del final del ciclo la descarta. A la que HOY figura en
lactancia 0 se la cuenta (hay casos con una lactancia 1 vieja en el historial
que nunca dieron leche). Quedan afuera las que ya parieron y no tienen esa
fecha (llegaron paridas). Hasta el 27/11/2026 se pedía lactancia 0 HOY, y las
que después parieron —las que se preñaron— desaparecían de los ciclos viejos.

DelPro TAMBIÉN cuenta a las vacas que se fueron DESPUÉS del período. El informe de
referencia es el de TODOS los rebaños del ciclo del 10/06/2025 al
30/06/2025 (medido con la regla anterior; se identificó el 26/11/2026 porque da exactamente las 522 con
celo y 494 inseminadas que daba la app): contándolas, ese ciclo da 1.119
aptas (el informe, 1.112; copia del 20/11/2026) y con solo las que siguen en
un rodeo daría 742.

El período de espera NO está hardcodeado: sale de `ReproductionSetting` vía
`parametros.py` (este tambo lo tiene en 53 días, no en los 50 por defecto).
Lo mismo la duración del ciclo de celo (21 días).

ABORTOS: son los de las preñeces logradas en el ciclo POR LAS APTAS (igual que
las preñadas), y dentro de la gestación de esa preñez (con eso los ciclos
recientes dan cero, como en DelPro). Hasta el 26/11/2026 no se miraban las
aptas ni el rebaño y se contaban abortos de cualquier animal de la base,
incluidos los de otros tambos: en el ciclo de referencia daba 77 (38 %) contra
los 33 (14 %) del informe. Con las aptas da 31 (15,4 %; copia del
20/11/2026).

LO QUE NO CIERRA:

  * Las NOVILLAS no se compararon con DelPro: de lo de arriba solo toman que
    el aborto termina la preñez.
  * El informe de 2025 mezcla todos los rebaños de la base y se sacó con otra
    espera voluntaria: sirve para preñadas y abortos (229 y 33, ahora
    exactos), no para calibrar las aptas.
"""
import datetime

import parametros
import rebano

TIPO_VACA = "vaca"
TIPO_NOVILLA = "novilla"
TIPO_AMBAS = "ambas"
TIPOS = (TIPO_VACA, TIPO_NOVILLA, TIPO_AMBAS)
ETIQUETA_TIPO = {TIPO_VACA: "Vacas", TIPO_NOVILLA: "Novillas",
                 TIPO_AMBAS: "Vacas y novillas"}

DIM_CICLO = "ciclo"
DIM_MES = "mes"

RANGO_MAX_DIAS = 800

# Tope de días después de la concepción dentro del cual un aborto pertenece a
# esa preñez. Pasado eso, la gestación llegó a término.
GESTACION_MAX = 290


def ventanas(desde: str, hasta: str, dimension: str, ciclo_dias: int) -> list:
    """Los períodos en que se parte el rango: ciclos de N días o meses."""
    d0 = datetime.date.fromisoformat(desde)
    d1 = datetime.date.fromisoformat(hasta)
    out = []
    if dimension == DIM_CICLO:
        i, actual = 1, d0
        while actual <= d1 and i <= 60:
            fin = min(actual + datetime.timedelta(days=ciclo_dias - 1), d1)
            out.append({"n": i, "desde": actual.isoformat(), "hasta": fin.isoformat()})
            actual = fin + datetime.timedelta(days=1)
            i += 1
    else:
        i, actual = 1, d0
        while actual <= d1 and i <= 40:
            if actual.month == 12:
                sig = datetime.date(actual.year + 1, 1, 1)
            else:
                sig = datetime.date(actual.year, actual.month + 1, 1)
            fin = min(sig - datetime.timedelta(days=1), d1)
            out.append({"n": i, "desde": actual.isoformat(), "hasta": fin.isoformat()})
            actual = fin + datetime.timedelta(days=1)
            i += 1
    return out


def sql_embudo(ventanas_lista: list, tipo: str, pev: int,
               edad_novilla: int = 447, herd=None, diag: int = 35) -> str:
    """El embudo de TODAS las ventanas, en una sola consulta.

    `pev`: período de espera voluntario en días (parámetro del tambo).
    `edad_novilla`: edad a la que una novilla entra a servicio (parámetro
    "Novillas de primera inseminación").
    `diag`: días al primer diagnóstico de gestación (parámetro del tambo).

    POR QUÉ TODAS JUNTAS. La primera versión hacía una consulta por ventana y
    tardaba 5,4 segundos cada una: con 18 ciclos más 13 meses eran 31
    consultas y unos 166 segundos de espera. El costo no estaba en contar los
    eventos de la ventana sino en armar el CTE `prenez`, que recorre los 25.789
    chequeos de preñez buscando para cada uno el parto que cierra esa preñez —
    y eso se recalculaba entero 31 veces para devolver siempre lo mismo.

    Acá los CTE caros (`prenez`, `partos`) se arman UNA vez y las ventanas
    entran como una tabla contra la que se cruzan.
    """
    filas = ", ".join(
        "(%d, '%s', '%s')" % (v["n"], v["desde"], v["hasta"]) for v in ventanas_lista)
    if not filas:
        filas = "(0, '1900-01-01', '1900-01-01')"

    # Elegibilidad al FIN de la ventana (ver encabezado del módulo).
    ref = "DATEADD(day, 1, v.hasta)"
    # No estaba preñada al empezar: si ya lo estaba, no era candidata.
    libre = ("NOT EXISTS (SELECT 1 FROM prenez pz WHERE pz.animal = {col}"
             " AND pz.concep < v.desde AND (pz.parto IS NULL OR pz.parto > v.desde))")

    # Día del período en que se cumple «más de la mitad» (12.º de 22, 11.º de 21).
    mitad = "((DATEDIFF(day, v.desde, v.hasta) + 1) / 2)"

    # Vaca: ver «APTAS» en el encabezado del módulo.
    aptas_vaca = f"""
        SELECT v.n, b.OID AS animal
        FROM ventanas v
        JOIN BasicAnimal b ON b.GCRecord IS NULL AND b.Number > 0
                          AND (b.ExitDate IS NULL OR b.ExitDate >= v.hasta)
        CROSS APPLY (SELECT MAX(pa.fecha) AS f FROM partos pa
                     WHERE pa.animal = b.OID AND pa.fecha < {ref}) up
        WHERE up.f IS NOT NULL
          AND DATEDIFF(day, up.f, v.hasta) >= {pev} + {mitad} + 1
          AND NOT EXISTS (SELECT 1 FROM descartes de
                          WHERE de.animal = b.OID AND de.fecha >= up.f AND de.fecha < v.hasta)
          AND NOT EXISTS (SELECT 1 FROM en_espera es
                          WHERE es.n = v.n AND es.animal = b.OID AND es.fecha >= up.f)
          AND {libre.format(col='b.OID')}
          AND {rebano.filtro_del_animal('b.OID', herd)}
    """
    # Novilla: al terminar la ventana todavía no había empezado su primera
    # lactancia (aunque haya parido después), así que es apta por EDAD. Ver
    # «NOVILLAS» en el encabezado del módulo.
    aptas_novilla = f"""
        SELECT v.n, b.OID AS animal
        FROM ventanas v
        JOIN BasicAnimal b ON b.GCRecord IS NULL AND b.Number > 0
                          AND (b.ExitDate IS NULL OR b.ExitDate >= v.desde)
        JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL
        WHERE b.BirthDate IS NOT NULL
          AND DATEDIFF(day, b.BirthDate, {ref}) >= {edad_novilla}
          AND (r.LactationNumber = 0
               OR EXISTS (SELECT 1 FROM primera_lactancia pl
                          WHERE pl.animal = b.OID AND pl.inicio >= {ref}))
          AND NOT EXISTS (SELECT 1 FROM partos pa
                          WHERE pa.animal = b.OID AND pa.fecha < {ref})
          AND {libre.format(col='b.OID')}
          AND {rebano.filtro_del_animal('b.OID', herd)}
    """
    if tipo == TIPO_VACA:
        aptas = aptas_vaca
    elif tipo == TIPO_NOVILLA:
        aptas = aptas_novilla
    else:
        aptas = aptas_vaca + "\n            UNION\n" + aptas_novilla

    # NO acotar por fecha los CTE `partos` y `prenez`. Se probó recortarlos al
    # período analizado para que no recorran toda la historia: no mejoró el
    # tiempo y CAMBIÓ los números (aptas 365 contra 361 en el primer ciclo).
    # La razón es que esta base tiene preñeces viejas que siguen figurando
    # abiertas; al recortarlas, esas vacas dejan de detectarse como preñadas y
    # pasan a contarse como aptas.
    return f"""
        WITH ventanas(n, desde, hasta) AS (
            SELECT n, CAST(d AS date), CAST(h AS date)
            FROM (VALUES {filas}) AS t(n, d, h)
        ), partos AS (
            SELECT ae.BasicAnimal AS animal, ae.DateAndTime AS fecha
            FROM EventCalving c
            JOIN AbstractAnimalEvent ae ON ae.OID = c.OID AND ae.GCRecord IS NULL
        ), abortadas AS (
            SELECT ae.BasicAnimal AS animal, ae.DateAndTime AS fecha
            FROM EventAbortion ab
            JOIN AbstractAnimalEvent ae ON ae.OID = ab.OID AND ae.GCRecord IS NULL
        ), finales AS (
            SELECT animal, fecha FROM partos UNION ALL SELECT animal, fecha FROM abortadas
        ), descartes AS (
            SELECT ae.BasicAnimal AS animal, ae.DateAndTime AS fecha
            FROM EventCullDecision cd
            JOIN AbstractAnimalEvent ae ON ae.OID = cd.OID AND ae.GCRecord IS NULL
        ), marcas AS (
            -- Todo lo que dice algo de un servicio, en una sola pasada (buscarlo vaca por vaca no
            -- terminaba). A la misma hora el servicio va después del celo que lo motivó.
            SELECT x.animal, x.fecha, x.tipo,
                   LEAD(x.fecha) OVER (PARTITION BY x.animal ORDER BY x.fecha, x.tipo) AS siguiente,
                   MAX(CASE WHEN x.tipo = 1 THEN x.fecha END) OVER (PARTITION BY x.animal) AS resuelta
            FROM (SELECT ae.BasicAnimal AS animal, ae.DateAndTime AS fecha, 2 AS tipo
                  FROM EventInsemination i
                  JOIN AbstractAnimalEvent ae ON ae.OID = i.OID AND ae.GCRecord IS NULL
                  UNION ALL
                  SELECT ae.BasicAnimal, ae.DateAndTime, 0
                  FROM EventHeat h
                  JOIN AbstractAnimalEvent ae ON ae.OID = h.OID AND ae.GCRecord IS NULL
                  UNION ALL
                  SELECT ae.BasicAnimal, ae.DateAndTime, 1
                  FROM EventPregCheck c
                  JOIN AbstractAnimalEvent ae ON ae.OID = c.OID AND ae.GCRecord IS NULL
                  UNION ALL
                  SELECT animal, fecha, 1 FROM abortadas) x
        ), en_espera AS (
            -- Servicio sin chequeo ni aborto posterior, y sin celo ni otro servicio hasta el final del período.
            SELECT v.n, m.animal, m.fecha
            FROM marcas m
            JOIN ventanas v ON m.fecha < v.desde AND (m.siguiente IS NULL OR m.siguiente >= {ref})
                           AND DATEDIFF(day, m.fecha, v.desde) + {mitad} > {diag} + 1
            WHERE m.tipo = 2 AND (m.resuelta IS NULL OR m.resuelta <= m.fecha)
        ), prenez AS (
            -- Cada preñez, desde la concepción hasta el parto o el aborto que la cierra (el primero
            -- posterior). En una sola pasada: con una búsqueda por preñez era lo más caro de todo.
            SELECT DISTINCT y.animal, y.fecha AS concep, y.parto
            FROM (SELECT x.animal, x.fecha, x.tipo,
                         MIN(CASE WHEN x.tipo = 0 THEN x.fecha END) OVER (
                             PARTITION BY x.animal ORDER BY x.fecha, x.tipo
                             ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) AS parto
                  FROM (SELECT pc.BasicAnimal AS animal, ins.DateAndTime AS fecha, 1 AS tipo
                        FROM EventPregCheck p
                        JOIN AbstractAnimalEvent pc ON pc.OID = p.OID AND pc.GCRecord IS NULL
                        JOIN AbstractAnimalEvent ins ON ins.OID = p.EffectiveInsemination
                                                    AND ins.GCRecord IS NULL
                        WHERE p.Result = 1
                        UNION ALL
                        SELECT animal, fecha, 0 FROM finales) x) y
            WHERE y.tipo = 1
        ), primera_lactancia AS (
            -- Cuándo empezó la lactancia 1 según el historial de DelPro. Se une
            -- por HistoryAnimal.ReferenceId: el OID del historial NO es el del
            -- animal. Solo la usan las novillas.
            SELECT ha.ReferenceId AS animal, h.StartDate AS inicio
            FROM HistoryAnimalLactationInfo h
            JOIN HistoryAnimal ha ON ha.OID = h.Animal
            WHERE h.LactationNumber = 1
        ), aptas AS ({aptas})
        -- `aptas` se nombra UNA sola vez: SQL Server la vuelve a calcular en cada mención.
        SELECT v.n, COUNT(a.animal) AS aptas, COUNT(ce.animal) AS con_celo,
               COUNT(ia.animal) AS inseminadas, COUNT(pr.animal) AS prenadas, COUNT(ab.animal) AS abortos
        FROM ventanas v
        LEFT JOIN aptas a ON a.n = v.n
        LEFT JOIN (SELECT DISTINCT w.n, ae.BasicAnimal AS animal
                   FROM EventHeat h
                   JOIN AbstractAnimalEvent ae ON ae.OID = h.OID AND ae.GCRecord IS NULL
                   JOIN ventanas w ON ae.DateAndTime >= w.desde AND ae.DateAndTime < DATEADD(day, 1, w.hasta)
                  ) ce ON ce.n = a.n AND ce.animal = a.animal
        LEFT JOIN (SELECT DISTINCT w.n, ae.BasicAnimal AS animal
                   FROM EventInsemination i
                   JOIN AbstractAnimalEvent ae ON ae.OID = i.OID AND ae.GCRecord IS NULL
                   JOIN ventanas w ON ae.DateAndTime >= w.desde AND ae.DateAndTime < DATEADD(day, 1, w.hasta)
                  ) ia ON ia.n = a.n AND ia.animal = a.animal
        LEFT JOIN (SELECT DISTINCT w.n, pz.animal
                   FROM prenez pz
                   JOIN ventanas w ON pz.concep >= w.desde AND pz.concep < DATEADD(day, 1, w.hasta)
                  ) pr ON pr.n = a.n AND pr.animal = a.animal
        -- Abortos DE las preñeces logradas en la ventana por las APTAS, como las preñadas: sin las
        -- aptas se contaban los de cualquier animal de la base, incluidos otros tambos. Tiene que caer
        -- después de esa concepción y antes de que la gestación llegara a término.
        LEFT JOIN (SELECT DISTINCT w.n, pz.animal
                   FROM prenez pz
                   JOIN ventanas w ON pz.concep >= w.desde AND pz.concep < DATEADD(day, 1, w.hasta)
                   JOIN abortadas ae ON ae.animal = pz.animal AND ae.fecha > pz.concep
                                         AND ae.fecha <= DATEADD(day, {GESTACION_MAX}, pz.concep)
                  ) ab ON ab.n = a.n AND ab.animal = a.animal
        GROUP BY v.n
        ORDER BY v.n
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 30)
    """


def analizar(data, ventanas_lista: list, tipo: str, ciclo_dias: int, pev: int) -> dict:
    """Arma las filas del embudo con sus porcentajes.

    `data`: el resultado ÚNICO de `sql_embudo`, con una fila por ventana
    identificada por su número (ver por qué en el docstring de esa función).
    """
    por_n = {}
    for fila in (data.get("rows") or []):
        d = dict(zip(data["columns"], fila))
        por_n[int(d["n"])] = d

    filas = []
    for v in ventanas_lista:
        f = por_n.get(v["n"], {})
        aptas = int(f.get("aptas") or 0)
        celo = int(f.get("con_celo") or 0)
        insem = int(f.get("inseminadas") or 0)
        pren = int(f.get("prenadas") or 0)
        ab = int(f.get("abortos") or 0)
        pct = lambda a, b: round(100.0 * a / b, 1) if b else None
        filas.append({
            "n": v["n"], "desde": v["desde"], "hasta": v["hasta"],
            "aptas": aptas, "con_celo": celo, "pct_celo": pct(celo, aptas),
            "inseminadas": insem, "pct_insem": pct(insem, aptas),
            "prenadas": pren, "pct_prenadas": pct(pren, aptas),
            "abortos": ab, "pct_concepcion": pct(pren, insem),
            "pct_aborto": pct(ab, pren),
        })

    tot = {k: sum(f[k] for f in filas)
           for k in ("aptas", "con_celo", "inseminadas", "prenadas", "abortos")}
    pct = lambda a, b: round(100.0 * a / b, 1) if b else None
    return {
        "filas": filas,
        "totales": {
            **tot,
            "pct_celo": pct(tot["con_celo"], tot["aptas"]),
            "pct_insem": pct(tot["inseminadas"], tot["aptas"]),
            "pct_prenadas": pct(tot["prenadas"], tot["aptas"]),
            "pct_concepcion": pct(tot["prenadas"], tot["inseminadas"]),
            "pct_aborto": pct(tot["abortos"], tot["prenadas"]),
        },
        "tipo": tipo, "tipo_label": ETIQUETA_TIPO.get(tipo, tipo),
        "ciclo_dias": ciclo_dias, "espera_voluntaria": pev,
    }
