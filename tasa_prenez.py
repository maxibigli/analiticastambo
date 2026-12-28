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

VACAS: salen del HISTORIAL de DelPro (`HistoryAnimalReproductionInfo` y
`HistoryAnimalLactationInfo`), que es de donde las cuenta su propio informe. Con
los eventos no se llega: los cargados tarde o borrados después solo quedan
consistentes ahí. Todo es de la lactancia que la vaca tenía al terminar el
período (un aborto avanzado abre una lactancia). Una vaca es apta si:

  * tiene al menos UN servicio en esa lactancia, aunque sea posterior al
    período. DelPro NO cuenta a la que nunca se inseminó. Como eso mejora el
    porcentaje, LactIA muestra al lado cuántas son (`sin_servicio`);
  * seguía en el rodeo el último día y no estaba marcada para descarte antes;
  * no estaba preñada al empezar. Un ABORTO termina la preñez igual que un parto;
  * pasó la espera voluntaria antes de la mitad del período (12 días o más de 22).

Reglas deducidas el 28/12/2026 contra la lista de animales del informe de DelPro
de La Ponderosa (no están escritas en ningún documento suyo): 16 períodos
seguidos de 22 días, 6.180 vacas aptas, 3.233 inseminadas, 1.242 preñadas y 105
abortos, sin ninguna diferencia. Las reglas anteriores (27/12/2026), sobre los
eventos, quedaban a 3 aptas y 6 inseminadas o menos por período.

NOVILLAS: es apta la que al terminar el ciclo ya tenía la edad de primera
inseminación y todavía no había empezado su primera lactancia, aunque haya
parido después (que siguiera en el rodeo y no estuviera preñada al empezar). La
fecha de la primera lactancia sale del historial de DelPro
(`HistoryAnimalLactationInfo`, unido por `HistoryAnimal.ReferenceId`), y un
parto cargado antes del final del ciclo la descarta. A la que HOY figura en
lactancia 0 se la cuenta (hay casos con una lactancia 1 vieja en el historial
que nunca dieron leche). Quedan afuera las que ya parieron y no tienen esa
fecha (llegaron paridas). Hasta el 27/11/2026 se pedía lactancia 0 HOY, y las
que después parieron —las que se preñaron— desaparecían de los ciclos viejos.

DelPro TAMBIÉN cuenta a las vacas que se fueron DESPUÉS del período.

El período de espera NO está hardcodeado: sale de `ReproductionSetting` vía
`parametros.py` (este tambo lo tiene en 53 días, no en los 50 por defecto).
Lo mismo la duración del ciclo de celo (21 días).

ABORTOS: son los de las preñeces logradas en el ciclo POR LAS APTAS, igual que
las preñadas (con eso los ciclos recientes dan cero, como en DelPro).

LO QUE NO CIERRA: las NOVILLAS no se compararon con DelPro y siguen saliendo de
los eventos. «Con celo» tampoco se comparó.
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

# Novillas: tope de días después de la concepción dentro del cual un aborto pertenece a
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
               edad_novilla: int = 447, herd=None, borrados: bool = True) -> str:
    """El embudo de TODAS las ventanas, en una sola consulta.

    `pev`: período de espera voluntario en días (parámetro del tambo).
    `edad_novilla`: edad a la que una novilla entra a servicio (parámetro
    "Novillas de primera inseminación").
    `borrados`: contar las vacas del historial que ya no están en `BasicAnimal`
    (ver `rebano.filtro_del_historial`).

    POR QUÉ TODAS JUNTAS: con una consulta por ventana, 18 ciclos más 13 meses
    eran 31 consultas y unos 166 segundos, casi todo en rearmar los mismos CTE.
    """
    filas = ", ".join(
        "(%d, '%s', '%s')" % (v["n"], v["desde"], v["hasta"]) for v in ventanas_lista)
    if not filas:
        filas = "(0, '1900-01-01', '1900-01-01')"

    partes, ctes = [], []
    if tipo != TIPO_NOVILLA:
        ctes.append(_ctes_vacas(pev, herd, borrados))
        partes.append("SELECT n, animal, servida, inseminada, prenada, abortada FROM vacas")
    if tipo != TIPO_VACA:
        ctes.append(_ctes_novillas(edad_novilla, herd))
        partes.append("SELECT n, animal, 1 AS servida, inseminada, prenada, abortada FROM novillas")
    # Una misma no puede contar dos veces en un período aunque figure en las dos listas.
    juntas = "\n            UNION ALL\n            ".join(partes)
    return f"""
        WITH ventanas(n, desde, hasta) AS (
            SELECT n, CAST(d AS date), CAST(h AS date)
            FROM (VALUES {filas}) AS t(n, d, h)
        ), {", ".join(ctes)}, candidatas AS (
            SELECT u.n, u.animal, MAX(u.servida) AS servida, MAX(u.inseminada) AS inseminada,
                   MAX(u.prenada) AS prenada, MAX(u.abortada) AS abortada
            FROM ({juntas}) u
            GROUP BY u.n, u.animal
        )
        -- `candidatas` se nombra UNA sola vez: SQL Server la vuelve a calcular en cada mención.
        SELECT v.n, COALESCE(SUM(c.servida), 0) AS aptas,
               COALESCE(SUM(CASE WHEN c.servida = 1 AND ce.animal IS NOT NULL THEN 1 ELSE 0 END), 0) AS con_celo,
               COALESCE(SUM(c.inseminada), 0) AS inseminadas, COALESCE(SUM(c.prenada), 0) AS prenadas,
               COALESCE(SUM(c.abortada), 0) AS abortos,
               COALESCE(SUM(1 - c.servida), 0) AS sin_servicio
        FROM ventanas v
        LEFT JOIN candidatas c ON c.n = v.n
        LEFT JOIN (SELECT DISTINCT w.n, ae.BasicAnimal AS animal
                   FROM EventHeat h
                   JOIN AbstractAnimalEvent ae ON ae.OID = h.OID AND ae.GCRecord IS NULL
                   JOIN ventanas w ON ae.DateAndTime >= w.desde AND ae.DateAndTime < DATEADD(day, 1, w.hasta)
                  ) ce ON ce.n = c.n AND ce.animal = c.animal
        GROUP BY v.n
        ORDER BY v.n
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 30)
    """


def _ctes_vacas(pev: int, herd, borrados: bool) -> str:
    """`vacas`: las que estaban en condiciones en cada ventana y lo que les pasó. Ver «VACAS» en el encabezado del módulo."""
    return f"""lactancias AS (
            -- Cada lactancia rige hasta que empieza la siguiente. `Animal` es el OID del historial, no el del animal.
            SELECT h.OID AS lac, ha.ReferenceId AS animal, CAST(h.StartDate AS date) AS inicio, h.EndDay AS fin,
                   ha.ExitDate AS salida, ha.CullDecisionDate AS descarte,
                   LEAD(CAST(h.StartDate AS date)) OVER (PARTITION BY h.Animal
                                                          ORDER BY h.StartDate, h.LactationNumber) AS siguiente
            FROM HistoryAnimalLactationInfo h
            JOIN HistoryAnimal ha ON ha.OID = h.Animal
            WHERE h.LactationNumber > 0 AND h.StartDate IS NOT NULL
              AND {rebano.filtro_del_historial('ha.ReferenceId', herd, borrados)}
        ), disponibles AS (
            SELECT v.n, v.desde, v.hasta, la.animal, la.lac, la.inicio, la.fin
            FROM ventanas v
            JOIN lactancias la ON la.inicio <= v.hasta AND (la.siguiente IS NULL OR la.siguiente > v.hasta)
            WHERE (la.salida IS NULL OR la.salida >= v.hasta)
              AND (la.descarte IS NULL OR la.descarte >= v.hasta)
              -- Más de la mitad del período pasada la espera voluntaria (12 días de 22, 11 de 21).
              AND DATEDIFF(day, la.inicio, v.hasta) >= {pev} + ((DATEDIFF(day, v.desde, v.hasta) + 1) / 2)
        ), servicios AS (
            -- Las fechas del historial son días desde el comienzo de la lactancia. Chequeo positivo: día mayor que cero.
            SELECT d.n, d.animal, d.desde, d.hasta, r.InsemDay AS dia,
                   DATEADD(day, r.InsemDay, d.inicio) AS fecha,
                   CASE WHEN r.PregCheckDay > 0 THEN 1 ELSE 0 END AS positivo, r.AbortDay AS aborto,
                   DATEADD(day, COALESCE(r.AbortDay, d.fin), d.inicio) AS cierre
            FROM disponibles d
            LEFT JOIN HistoryAnimalReproductionInfo r ON r.AnimalLactationInfo = d.lac AND r.InsemDay IS NOT NULL
        ), vacas AS (
            SELECT s.n, s.animal, MAX(CASE WHEN s.dia IS NULL THEN 0 ELSE 1 END) AS servida,
                   MAX(CASE WHEN s.fecha >= s.desde AND s.fecha <= s.hasta THEN 1 ELSE 0 END) AS inseminada,
                   MAX(CASE WHEN s.fecha >= s.desde AND s.fecha <= s.hasta THEN s.positivo ELSE 0 END) AS prenada,
                   MAX(CASE WHEN s.fecha >= s.desde AND s.fecha <= s.hasta AND s.aborto IS NOT NULL
                            THEN s.positivo ELSE 0 END) AS abortada
            FROM servicios s
            GROUP BY s.n, s.animal
            -- No estaba preñada al empezar.
            HAVING MAX(CASE WHEN s.positivo = 1 AND s.fecha < s.desde AND (s.cierre IS NULL OR s.cierre > s.desde)
                            THEN 1 ELSE 0 END) = 0
               -- De una borrada sin servicios no se sabe si seguía en el tambo: no va a «sin ningún servicio».
               AND (COUNT(s.dia) > 0 OR s.animal IN (SELECT b_v.OID FROM BasicAnimal b_v))
        )"""


def _ctes_novillas(edad_novilla: int, herd) -> str:
    """`novillas`: las aptas por edad en cada ventana y lo que les pasó, según los eventos. Ver «NOVILLAS» en el encabezado."""
    ref = "DATEADD(day, 1, v.hasta)"
    # NO acotar por fecha los CTE `partos` y `prenez`: hay preñeces viejas que siguen figurando
    # abiertas y, al recortarlas, esas pasan a contarse como aptas (y no mejora el tiempo).
    return f"""partos AS (
            SELECT ae.BasicAnimal AS animal, ae.DateAndTime AS fecha
            FROM EventCalving c
            JOIN AbstractAnimalEvent ae ON ae.OID = c.OID AND ae.GCRecord IS NULL
        ), abortadas AS (
            SELECT ae.BasicAnimal AS animal, ae.DateAndTime AS fecha
            FROM EventAbortion ab
            JOIN AbstractAnimalEvent ae ON ae.OID = ab.OID AND ae.GCRecord IS NULL
        ), finales AS (
            SELECT animal, fecha FROM partos UNION ALL SELECT animal, fecha FROM abortadas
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
            -- por HistoryAnimal.ReferenceId: el OID del historial NO es el del animal.
            SELECT ha.ReferenceId AS animal, h.StartDate AS inicio
            FROM HistoryAnimalLactationInfo h
            JOIN HistoryAnimal ha ON ha.OID = h.Animal
            WHERE h.LactationNumber = 1
        ), aptas AS (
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
              AND NOT EXISTS (SELECT 1 FROM prenez pz WHERE pz.animal = b.OID
                              AND pz.concep < v.desde AND (pz.parto IS NULL OR pz.parto > v.desde))
              AND {rebano.filtro_del_animal('b.OID', herd)}
        ), novillas AS (
            SELECT a.n, a.animal, CASE WHEN ia.animal IS NULL THEN 0 ELSE 1 END AS inseminada,
                   CASE WHEN pr.animal IS NULL THEN 0 ELSE 1 END AS prenada,
                   CASE WHEN ab.animal IS NULL THEN 0 ELSE 1 END AS abortada
            FROM aptas a
            LEFT JOIN (SELECT DISTINCT w.n, ae.BasicAnimal AS animal
                       FROM EventInsemination i
                       JOIN AbstractAnimalEvent ae ON ae.OID = i.OID AND ae.GCRecord IS NULL
                       JOIN ventanas w ON ae.DateAndTime >= w.desde AND ae.DateAndTime < DATEADD(day, 1, w.hasta)
                      ) ia ON ia.n = a.n AND ia.animal = a.animal
            LEFT JOIN (SELECT DISTINCT w.n, pz.animal
                       FROM prenez pz
                       JOIN ventanas w ON pz.concep >= w.desde AND pz.concep < DATEADD(day, 1, w.hasta)
                      ) pr ON pr.n = a.n AND pr.animal = a.animal
            -- Abortos DE las preñeces logradas en la ventana por las APTAS, como las preñadas: después de
            -- esa concepción y antes de que la gestación llegara a término.
            LEFT JOIN (SELECT DISTINCT w.n, pz.animal
                       FROM prenez pz
                       JOIN ventanas w ON pz.concep >= w.desde AND pz.concep < DATEADD(day, 1, w.hasta)
                       JOIN abortadas ae ON ae.animal = pz.animal AND ae.fecha > pz.concep
                                             AND ae.fecha <= DATEADD(day, {GESTACION_MAX}, pz.concep)
                      ) ab ON ab.n = a.n AND ab.animal = a.animal
        )"""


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
            # Vacas en condiciones que nunca se inseminaron en esta lactancia: DelPro no las cuenta entre las aptas.
            "sin_servicio": int(f.get("sin_servicio") or 0),
        })

    tot = {k: sum(f[k] for f in filas)
           for k in ("aptas", "con_celo", "inseminadas", "prenadas", "abortos", "sin_servicio")}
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
