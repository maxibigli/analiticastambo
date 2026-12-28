# -*- coding: utf-8 -*-
"""Listas de tareas pendientes del rodeo, al estilo del To-Do de DelPro.

DelPro no guarda las tareas en una tabla (la tabla `Task` está vacía): las
DERIVA del estado reproductivo y sanitario. Estas consultas reconstruyen las
categorías principales.

LAS CONSULTAS DE ESTE MÓDULO SON PLANTILLAS: la base puede tener rebaños de
varios tambos, así que cada una lleva una marca (`DEL_TAMBO`, `DEL_TAMBO_O_SIN_RODEO`,
`ESPERA`, `GESTACION`, `PERIODO_SECO` y las del celo) que `consulta()` cambia por el rebaño del
tambo y por sus parámetros reproductivos. Nunca se corren sin pasar por ahí (`app._sql_de`).

Todas usan tablas livianas (AnimalReproductionInfo, BasicAnimal,
DiagnosisTreatmentEvent) para no saturar el SQL Express.
"""

import merito
import parametros
import rebano
from proyeccion import PRENEZ_MAX_DIAS
import reporte_repro
import salud
import tambos

DEL_TAMBO = "/*del tambo*/"                              # la vaca está hoy en un rodeo del tambo
DEL_TAMBO_O_SIN_RODEO = "/*del tambo o sin rodeo*/"      # también la que quedó sin rodeo (cuenta el último que tuvo)
ESPERA = "/*espera voluntaria*/"
GESTACION = "/*gestacion*/"
PERIODO_SECO = "/*periodo seco*/"
EDAD_NOVILLA = "/*edad de servicio*/"
CICLO = "/*ciclo de celo*/"
CELO_ANTES = "/*atencion antes del celo*/"
CELO_DESPUES = "/*atencion despues del celo*/"
AVISO_CHEQUEO = "/*aviso antes del chequeo*/"

# Cuántos días hacia adelante entra una vaca en «Vacas para secar»: los mismos de la lista «Secado esperado» de DelPro.
SECADO_DIAS = 15

# «Chequeos de preñez pendientes»: el tope desde la última inseminación, fijo en el filtro `PregCheckDue` de DelPro (no es un parámetro del tambo).
CHEQUEO_MAX_DIAS = 310

# Celo sin inseminar: cuánto hacia atrás se mira. Pasado ese tiempo el momento de inseminar ya se fue (la vaca vuelve al celo a los ~21
# días); un celo más viejo es un dato del historial, no una tarea.
CELO_DIAS = 3

# El nombre del diagnóstico de un tratamiento (`tn`/`dg`), sin mirar mayúsculas ni acentos.
_ES_MASTITIS = "COALESCE(tn.ItemValue, dg.Description, '') COLLATE Latin1_General_CI_AI LIKE '%mastitis%'"
_ES_ALTA = "COALESCE(tn.ItemValue, dg.Description, '') COLLATE Latin1_General_CI_AI LIKE 'alta%'"      # «Alta Mastitis»: el fin de un caso

TAREAS = {
    "celo_sin_inseminar": {
        "titulo": "Celos sin inseminar",
        "descripcion": f"Vacas con un celo cargado en DelPro en los últimos {CELO_DIAS} días, sin preñez y sin una inseminación "
                       "posterior. Se sale de la lista sola cuando DelPro tiene la inseminación.",
        "sql": f"""
            SELECT b.Number AS vaca, r.LactationNumber AS lactancia,
                   DATEDIFF(day, r.LastLactationChangeDate, GETDATE()) AS dias_en_leche,
                   CONVERT(varchar(16), h.celo, 120) AS celo,
                   DATEDIFF(hour, h.celo, GETDATE()) AS horas_desde_el_celo
            FROM (SELECT ae.BasicAnimal AS animal, MAX(ae.DateAndTime) AS celo
                  FROM EventHeat e JOIN AbstractAnimalEvent ae ON ae.OID = e.OID
                  WHERE ae.GCRecord IS NULL AND ae.DateAndTime >= DATEADD(day, -{CELO_DIAS}, GETDATE())
                  GROUP BY ae.BasicAnimal) h
            JOIN BasicAnimal b ON b.OID = h.animal
            LEFT JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL
            WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND {DEL_TAMBO} AND b.Number > 0 AND COALESCE(r.IsPregnant, 0) = 0
              AND NOT EXISTS (SELECT 1 FROM EventInsemination ei
                              JOIN AbstractAnimalEvent ai ON ai.OID = ei.OID
                              WHERE ai.BasicAnimal = h.animal AND ai.GCRecord IS NULL AND ai.DateAndTime >= h.celo)
            ORDER BY h.celo DESC
            OPTION (MAXDOP 1)
        """,
    },
    "chequeo_prenez": {
        "titulo": "Chequeos de preñez pendientes",
        "descripcion": "La lista «Diagnóstico de gestación por hacer» de DelPro: vacas y novillas inseminadas, sin confirmar preñez y con la fecha de "
                       f"chequeo ya alcanzada. No están las que llevan más de {CHEQUEO_MAX_DIAS} días desde la última inseminación.",
        # La fórmula `PregCheckDue` y el filtro del mismo nombre. No saca a las marcadas para descarte. Dom 27/12/2026, La Ponderosa: 687, igual que DelPro.
        "sql": f"""
            SELECT b.Number AS vaca, r.LactationNumber AS lactancia,
                   CAST(r.ExpectedPregnancyCheckDate AS date) AS fecha_chequeo,
                   DATEDIFF(day, r.ExpectedPregnancyCheckDate, GETDATE()) AS dias_atraso,
                   DATEDIFF(day, i.DateAndTime, GETDATE()) AS dias_inseminada,
                   DATEDIFF(day, r.LastLactationChangeDate, GETDATE()) AS dias_en_leche,
                   CASE WHEN b.ToBeCulled = 1 THEN 'Sí' ELSE '' END AS para_descarte
            FROM AnimalReproductionInfo r
            JOIN BasicAnimal b ON b.OID = r.Animal
            JOIN AnimalLatestHistoryIndex ix ON ix.Animal = r.Animal AND ix.GCRecord IS NULL
            JOIN AbstractAnimalEvent i ON i.OID = ix.Insemination AND i.GCRecord IS NULL
            WHERE r.GCRecord IS NULL AND b.GCRecord IS NULL AND b.ExitDate IS NULL AND {DEL_TAMBO}
              AND b.Number > 0 AND r.IsInseminated = 1 AND r.IsPregnant = 0
              AND CAST(r.ExpectedPregnancyCheckDate AS date) <= DATEADD(day, {AVISO_CHEQUEO}, CAST(GETDATE() AS date))
              AND DATEDIFF(day, i.DateAndTime, GETDATE()) <= {CHEQUEO_MAX_DIAS}
            ORDER BY r.ExpectedPregnancyCheckDate
        """,
    },
    "para_inseminar": {
        "titulo": "Vacas y novillas para inseminar",
        "descripcion": "La lista «Inseminación esperada» de DelPro: vacas vacías que ya cumplieron la espera voluntaria y novillas con edad de "
                       "servicio, sin inseminar. No están las marcadas para descarte. La que tiene un celo cargado entra alrededor de su próximo celo.",
        # Las fórmulas `ExpectedInseminationDate` e `InseminationDue` de DelPro (`DDMReportItem`). Dom 27/12/2026, La Ponderosa: 470, igual que DelPro.
        # `esperada`: con un celo de más de 2 días, el primer celo siguiente (cada `CICLO` días) cuya ventana no haya pasado; si no, hoy.
        "sql": f"""
            SELECT b.Number AS vaca, CASE WHEN f.parto IS NULL THEN 'Novilla' ELSE 'Vaca' END AS tipo,
                   r.LactationNumber AS lactancia, f.parto AS ultimo_parto,
                   DATEDIFF(day, f.parto, f.hoy) AS dias_en_leche,
                   CASE WHEN f.parto IS NULL THEN DATEDIFF(day, f.nacio, f.hoy) END AS edad_dias,
                   CASE WHEN r.IsHeatReported = 1 THEN f.celo END AS ultimo_celo
            FROM AnimalReproductionInfo r
            JOIN BasicAnimal b ON b.OID = r.Animal
            LEFT JOIN AnimalLatestHistoryIndex ix ON ix.Animal = r.Animal AND ix.GCRecord IS NULL
            LEFT JOIN AbstractAnimalEvent h ON h.OID = ix.Heat AND h.GCRecord IS NULL
            CROSS APPLY (SELECT CAST(GETDATE() AS date) AS hoy, CAST(r.LastLactationChangeDate AS date) AS parto,
                                CAST(b.BirthDate AS date) AS nacio, CAST(h.DateAndTime AS date) AS celo) f
            CROSS APPLY (SELECT DATEADD(day, {ESPERA}, f.parto) AS cumple_espera, DATEADD(day, {EDAD_NOVILLA}, f.nacio) AS cumple_edad) c
            CROSS APPLY (SELECT CASE WHEN r.BreedingState = 2 THEN 1
                                     WHEN r.IsInseminated = 1 THEN 0
                                     WHEN f.parto IS NOT NULL AND f.hoy < c.cumple_espera THEN 1
                                     WHEN r.IsPregnant = 0 AND f.hoy >= COALESCE(c.cumple_espera, c.cumple_edad) THEN 1
                                     ELSE 0 END AS vacia,
                                CASE WHEN r.IsHeatReported = 1 AND DATEDIFF(day, f.celo, f.hoy) > 2 THEN 1 ELSE 0 END AS con_celo,
                                DATEADD(day, -{CELO_DESPUES}, CASE WHEN f.hoy <= c.cumple_espera THEN c.cumple_espera ELSE f.hoy END) AS desde) e
            CROSS APPLY (SELECT CASE WHEN e.vacia = 0 THEN NULL
                                     WHEN e.con_celo = 1 AND f.celo >= e.desde THEN f.celo
                                     WHEN e.con_celo = 1 THEN DATEADD(day, (DATEDIFF(day, f.celo, e.desde) + {CICLO} - 1) / {CICLO} * {CICLO}, f.celo)
                                     WHEN r.BreedingState = 2 THEN c.cumple_edad
                                     WHEN f.hoy < c.cumple_espera THEN c.cumple_espera
                                     ELSE f.hoy END AS esperada) x
            WHERE r.GCRecord IS NULL AND b.GCRecord IS NULL AND b.ExitDate IS NULL AND {DEL_TAMBO}
              AND b.Number > 0 AND ISNULL(b.ToBeCulled, 0) = 0
              AND (c.cumple_edad IS NULL OR x.esperada >= c.cumple_edad)
              AND ((ISNULL(r.IsHeatReported, 0) = 0 AND x.esperada <= f.hoy)
                   OR (r.IsHeatReported = 1 AND f.hoy BETWEEN DATEADD(day, -{CELO_ANTES}, x.esperada) AND DATEADD(day, {CELO_DESPUES}, x.esperada)))
            ORDER BY CASE WHEN f.parto IS NULL THEN 1 ELSE 0 END, f.parto, f.nacio
        """,
    },
    "para_secar": {
        "titulo": "Vacas para secar",
        "descripcion": f"Vacas preñadas en ordeñe con fecha de secado en los próximos {SECADO_DIAS} días, o ya pasada. Se sale de la lista "
                       "sola cuando DelPro tiene el secado. La leche, las células y las mastitis de esta lactancia son para decidir cuándo y cómo secarla. "
                       "Si el último ordeño es viejo o no hay, puede estar seca sin el secado cargado en DelPro.",
        # `IsDryingOff = 1` es la vaca que YA está seca. La fecha es la de «Partos y Secados»: inseminación efectiva + gestación - período seco.
        "sql": f"""
            SELECT b.Number AS vaca,
                   CAST(DATEADD(day, {GESTACION} - {PERIODO_SECO}, ae.DateAndTime) AS date) AS secado_esperado,
                   DATEDIFF(day, GETDATE(), DATEADD(day, {GESTACION} - {PERIODO_SECO}, ae.DateAndTime)) AS dias_al_secado,
                   CAST(leche.kg AS decimal(6,1)) AS leche_por_dia, control.rcs, mast.casos AS mastitis_lactancia,
                   CAST(ordeno.ultimo AS date) AS ultimo_ordeno, r.LactationNumber AS lactancia,
                   DATEDIFF(day, r.LastLactationChangeDate, GETDATE()) AS dias_en_leche,
                   CAST(DATEADD(day, {GESTACION}, ae.DateAndTime) AS date) AS parto_esperado, CAST(control.fecha AS date) AS control_lechero
            FROM AnimalReproductionInfo r
            JOIN BasicAnimal b ON b.OID = r.Animal
            JOIN AnimalLatestHistoryIndex ix ON ix.Animal = r.Animal AND ix.GCRecord IS NULL
            JOIN AbstractAnimalEvent ae ON ae.OID = ix.EffectiveInsemination AND ae.GCRecord IS NULL
            OUTER APPLY (SELECT AVG(d.TotalYield) AS kg
                         FROM (SELECT TOP 7 ad.TotalYield FROM AnimalDaily ad
                               WHERE ad.BasicAnimal = b.OID AND ad.GCRecord IS NULL AND ad.IsYieldValid = 1 AND ad.TotalYield > 0
                                 AND ad.Date >= r.LastLactationChangeDate
                               ORDER BY ad.Date DESC) d) leche
            OUTER APPLY (SELECT MAX(s.BeginTime) AS ultimo FROM SessionMilkYield s WHERE s.BasicAnimal = b.OID) ordeno
            OUTER APPLY (SELECT TOP 1 CAST(mt.SCC * {salud.RCS_A_CELULAS} AS int) AS rcs, h.DateAndTime AS fecha
                         FROM AnimalHistoricalData h JOIN MilkTest mt ON mt.OID = h.OID
                         WHERE h.BasicAnimal = b.OID AND h.GCRecord IS NULL AND mt.SCC IS NOT NULL
                           AND h.DateAndTime >= r.LastLactationChangeDate
                         ORDER BY h.DateAndTime DESC) control
            OUTER APPLY (SELECT COUNT(*) AS casos
                         FROM AbstractAnimalEvent a
                         JOIN DiagnosisTreatmentEvent e ON e.OID = a.OID
                         LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
                         LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
                         WHERE a.BasicAnimal = b.OID AND a.GCRecord IS NULL AND a.DateAndTime >= r.LastLactationChangeDate
                           AND {_ES_MASTITIS} AND NOT {_ES_ALTA}) mast
            WHERE r.GCRecord IS NULL AND b.GCRecord IS NULL AND b.ExitDate IS NULL AND {DEL_TAMBO}
              AND b.Number > 0 AND r.IsPregnant = 1 AND ISNULL(r.IsDryingOff, 0) = 0 AND r.LactationNumber >= 1
              AND DATEDIFF(day, GETDATE(), DATEADD(day, {GESTACION} - {PERIODO_SECO}, ae.DateAndTime)) <= {SECADO_DIAS}
              AND DATEDIFF(day, ae.DateAndTime, GETDATE()) <= {PRENEZ_MAX_DIAS}
              AND (r.LastLactationChangeDate IS NULL OR ae.DateAndTime > r.LastLactationChangeDate)
            ORDER BY secado_esperado, b.Number
        """,
    },
    "tratamiento_curso": {
        "titulo": "Tratamientos en curso",
        "descripcion": "Tratamientos sanitarios activos, con fecha de fin pendiente.",
        "sql": f"""
            SELECT b.Number AS vaca,
                   COALESCE(NULLIF(LTRIM(RTRIM(tn.ItemValue)), ''),
                            NULLIF(LTRIM(RTRIM(dg.Description)), ''),
                            CONCAT('Código ', dg.Code)) AS diagnostico,
                   CAST(e.TreatmentEndDate AS date) AS fin_tratamiento,
                   DATEDIFF(day, GETDATE(), e.TreatmentEndDate) AS dias_restantes
            FROM DiagnosisTreatmentEvent e
            JOIN AbstractAnimalEvent a ON a.OID = e.OID
            JOIN BasicAnimal b ON b.OID = a.BasicAnimal
            LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
            LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
            WHERE a.GCRecord IS NULL AND b.GCRecord IS NULL AND {DEL_TAMBO_O_SIN_RODEO}
              AND e.IsTreatmentStopped = 0 AND e.TreatmentEndDate >= GETDATE()
            ORDER BY e.TreatmentEndDate
        """,
    },
    "retiro_leche": {
        "titulo": "Retiro de leche vigente",
        "descripcion": "Vacas cuya leche NO debe enviarse: período de retiro por "
                       "tratamiento aún vigente.",
        "sql": f"""
            SELECT b.Number AS vaca,
                   COALESCE(NULLIF(LTRIM(RTRIM(tn.ItemValue)), ''),
                            NULLIF(LTRIM(RTRIM(dg.Description)), ''),
                            CONCAT('Código ', dg.Code)) AS diagnostico,
                   CAST(e.MilkWithholdEndDate AS date) AS fin_retiro,
                   DATEDIFF(day, GETDATE(), e.MilkWithholdEndDate) AS dias_restantes
            FROM DiagnosisTreatmentEvent e
            JOIN AbstractAnimalEvent a ON a.OID = e.OID
            JOIN BasicAnimal b ON b.OID = a.BasicAnimal
            LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
            LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
            WHERE a.GCRecord IS NULL AND b.GCRecord IS NULL AND {DEL_TAMBO_O_SIN_RODEO}
              AND e.MilkWithholdEndDate >= GETDATE()
            ORDER BY e.MilkWithholdEndDate
        """,
    },
}


# --- Renguera para revisar ------------------------------------------------------------------------------------------------------------
# Las vacas las marcan las cámaras (`ia_eventos.renguera`, que vive en la base propia de LactIA). Para saber cuáles ya se atendieron NO se
# les pide a los operarios que lo carguen acá: se mira DelPro, donde el tambo ya anota los tratamientos. Una vaca sale de la lista cuando
# DelPro tiene, desde su última pasada marcada, un diagnóstico o tratamiento de pata (las mismas enfermedades que `merito` cuenta como
# patología podal). Si la cámara la vuelve a marcar después del tratamiento, vuelve a la lista.
PODAL_DIAS = 21                    # cuántos días de tratamientos de pata se traen de DelPro
ID_PODAL = "tarea_podal"           # clave del caché de esa consulta (no es una tarjeta)


def _sql_podal() -> str:
    cfg = merito.ENFERMEDADES["podal"]
    col = "COLLATE Latin1_General_CI_AI"
    diag = "COALESCE(tn.ItemValue, dg.Description, '')"
    condicion = f"({merito._like(diag, cfg['like'], col)})"
    return f"""
        SELECT b.Number AS vaca, CONVERT(varchar(10), a.DateAndTime, 120) AS fecha,
               COALESCE(NULLIF(LTRIM(RTRIM(tn.ItemValue)), ''), NULLIF(LTRIM(RTRIM(dg.Description)), ''), 'Pata') AS diagnostico
        FROM DiagnosisTreatmentEvent e
        JOIN AbstractAnimalEvent a ON a.OID = e.OID
        JOIN BasicAnimal b ON b.OID = a.BasicAnimal
        LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
        LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
        WHERE a.GCRecord IS NULL AND b.GCRecord IS NULL AND b.Number > 0 AND {DEL_TAMBO_O_SIN_RODEO}
          AND a.DateAndTime >= DATEADD(day, -{PODAL_DIAS}, GETDATE()) AND {condicion}
        OPTION (MAXDOP 1)
    """


SQL_PODAL_RECIENTE = _sql_podal()


def consulta(plantilla: str, tambo: str) -> str:
    """La consulta de una tarea para ESE tambo. Puede leer los parámetros reproductivos de la base: llamarla desde el hilo que consulta."""
    herd = rebano.del_tambo(tambo)
    sql = plantilla.replace(DEL_TAMBO, rebano.filtro("b", herd)) \
                   .replace(DEL_TAMBO_O_SIN_RODEO, rebano.filtro_del_animal("b.OID", herd))
    for marca, clave in ((ESPERA, "espera_voluntaria"), (GESTACION, "dias_gestacion"), (PERIODO_SECO, "dias_secado"),
                         (EDAD_NOVILLA, "novillas_primera_ia"), (CICLO, "ciclo_celo"), (CELO_ANTES, "aten_antes_celo"),
                         (CELO_DESPUES, "aten_despues_celo"), (AVISO_CHEQUEO, "aviso_control_gestacion")):
        if marca in sql:
            sql = sql.replace(marca, str(int(parametros.valor(clave, tambo))))
    return sql


# --- Mastitis para revisar -------------------------------------------------------------------------------------------------------------
# Las vacas con conductividad alta Y menos leche que la esperada en los últimos días completos, menos las que DelPro ya muestra con una
# mastitis cargada. Es para ir a mirar la ubre, no un diagnóstico.
#
# POR QUÉ LAS DOS SEÑALES JUNTAS. Medido en la copia de La Ponderosa (30 fechas de agosto a noviembre de 2026, partidas en dos períodos),
# vacas sin mastitis cargada que la tuvieron en los 7 días siguientes:
#     todo el rodeo                               1,6 y 1,7 %
#     conductividad alta en 2 ordeños o más       5,2 y 3,8 %   (9 a 12 vacas por día)
#     conductividad alta y leche 10 % por debajo  15,0 y 11,0 % (7 vacas por día)
# La lista encuentra pocas (3 de cada 100 casos): no reemplaza el despunte, y la pantalla lo dice.
ID_MASTITIS = "tarea_mastitis"
MASTITIS_DIAS = 3                  # días completos que se miran
MASTITIS_LECHE_PCT = 90            # % de la leche esperada (la de DelPro para esa vaca) por debajo del cual cuenta como caída
MASTITIS_ATENDIDA_DIAS = 10        # una mastitis cargada en DelPro en estos días la saca de la lista
MASTITIS_CARGA_DIAS = 90           # sin ninguna cargada en este plazo, el tambo no las anota en DelPro y la pantalla avisa que no se cierra así


def sql_mastitis(grupos_sql: str, herd=None, ancla: str | None = None) -> str:
    """Una fila por vaca con las dos señales. La primera parte (`t`) es una sola fila que está SIEMPRE: `medidas` son las vacas que
    tienen las dos medidas, para no mostrar un 0 en un tambo donde no se miden; `cargadas`, las mastitis que el tambo anotó en DelPro."""
    return f"""
        WITH ancla AS ({salud._sql_ancla(ancla)}),
        ord AS (
          SELECT s.BasicAnimal AS animal, COUNT(s.RelativeConductivity) AS con_conductividad,
                 SUM(CASE WHEN s.RelativeConductivity > {salud.COND_ALTA} THEN 1 ELSE 0 END) AS altas, COUNT(*) AS ordenos,
                 MAX(s.RelativeConductivity) AS cond_max, 100.0 * SUM(s.TotalYield) / NULLIF(SUM(s.ExpectedYield), 0) AS pct
          FROM SessionMilkYield s CROSS JOIN ancla
          WHERE DIA_TAMBO(s.BeginTime) BETWEEN DATEADD(day, -{MASTITIS_DIAS - 1}, ancla.d) AND ancla.d AND s.TotalYield IS NOT NULL
          GROUP BY s.BasicAnimal
        ),
        vacas AS (
          SELECT o.*, b.Number AS vaca, g.Name AS rodeo
          FROM ord o
          JOIN BasicAnimal b ON b.OID = o.animal AND b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0
          JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
          JOIN ({salud._grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
          WHERE o.con_conductividad > 0 AND o.pct IS NOT NULL AND {rebano.filtro('b', herd)}
        )
        SELECT CONVERT(varchar(10), t.hasta, 120) AS hasta, t.medidas, t.cargadas, v.vaca, v.rodeo, r.LactationNumber AS lactancia,
               DATEDIFF(day, r.LastLactationChangeDate, t.hasta) AS dias_en_leche, v.altas, v.ordenos, v.cond_max,
               CAST(ROUND(v.pct, 0) AS int) AS leche_pct, CONVERT(varchar(10), m.fecha, 120) AS atendida, m.diagnostico
        FROM (SELECT (SELECT d FROM ancla) AS hasta, (SELECT COUNT(*) FROM vacas) AS medidas,
                     (SELECT COUNT(*) FROM DiagnosisTreatmentEvent e
                      JOIN AbstractAnimalEvent a ON a.OID = e.OID
                      JOIN BasicAnimal b ON b.OID = a.BasicAnimal
                      LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
                      LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
                      WHERE a.GCRecord IS NULL AND {_ES_MASTITIS} AND {rebano.filtro_del_animal('b.OID', herd)}
                        AND a.DateAndTime >= DATEADD(day, -{MASTITIS_CARGA_DIAS}, (SELECT d FROM ancla))) AS cargadas) t
        LEFT JOIN vacas v ON v.altas > 0 AND v.pct < {MASTITIS_LECHE_PCT}
        LEFT JOIN AnimalReproductionInfo r ON r.Animal = v.animal AND r.GCRecord IS NULL
        OUTER APPLY (SELECT TOP 1 a.DateAndTime AS fecha, COALESCE(tn.ItemValue, dg.Description) AS diagnostico
                     FROM AbstractAnimalEvent a
                     JOIN DiagnosisTreatmentEvent e ON e.OID = a.OID
                     LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
                     LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
                     WHERE a.BasicAnimal = v.animal AND a.GCRecord IS NULL AND {_ES_MASTITIS}
                       AND (a.DateAndTime >= DATEADD(day, -{MASTITIS_ATENDIDA_DIAS}, t.hasta)
                            OR (e.IsTreatmentStopped = 0 AND e.TreatmentEndDate >= t.hasta) OR e.MilkWithholdEndDate >= t.hasta)
                     ORDER BY a.DateAndTime DESC) m
        ORDER BY v.pct, v.vaca
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


COLUMNAS_MASTITIS = ["vaca", "rodeo", "leche_pct", "conductividad_max", "ordenos_conductividad_alta", "lactancia", "dias_en_leche"]


def armar_mastitis(data: dict) -> dict:
    """Lo que trae `sql_mastitis`, partido en pendientes y atendidas: `{"hasta", "medidas", "cargadas", "columns", "rows", "atendidas"}`."""
    filas = [dict(zip(data["columns"], f)) for f in data["rows"]]
    pendientes, atendidas = [], []
    for f in filas:
        if f["vaca"] is None:
            continue
        if f["atendida"]:
            atendidas.append({"vaca": f["vaca"], "fecha": f["atendida"], "diagnostico": f["diagnostico"]})
        else:
            pendientes.append([f["vaca"], f["rodeo"], f["leche_pct"], f["cond_max"], f"{f['altas']} de {f['ordenos']}", f["lactancia"],
                               f["dias_en_leche"]])
    return {"hasta": filas[0]["hasta"] if filas else None, "medidas": filas[0]["medidas"] if filas else 0,
            "cargadas": filas[0]["cargadas"] if filas else 0,
            "columns": COLUMNAS_MASTITIS, "rows": pendientes, "atendidas": atendidas}


COLUMNAS_RENGUERA = ["vaca", "pasadas_marcadas", "peor_puntaje", "ultima_pasada_marcada", "ultimo_puntaje"]


def armar_renguera(a_revisar: list, podal: dict | None) -> dict:
    """Parte las vacas que marcan las cámaras en las que SIGUEN pendientes y las que DelPro ya muestra atendidas.

    `a_revisar`: `ia_eventos.renguera()["a_revisar"]`. `podal`: lo que trae `SQL_PODAL_RECIENTE` (`{"columns", "rows"}`), o None si todavía
    no se pudo leer (entonces todas quedan pendientes y `sin_delpro` es True). Devuelve `{"columns", "rows", "atendidas", "sin_delpro"}`;
    `atendidas` es `[{"vaca", "fecha", "diagnostico"}]`, de la fecha del tratamiento más nueva de cada vaca."""
    ultimo = {}                                    # vaca -> (fecha, diagnóstico) del tratamiento de pata más nuevo
    if podal:
        iv, ifecha, idiag = (podal["columns"].index(c) for c in ("vaca", "fecha", "diagnostico"))
        for fila in podal["rows"]:
            try:
                vaca = int(fila[iv])
            except (TypeError, ValueError):
                continue
            if fila[ifecha] and (vaca not in ultimo or str(fila[ifecha])[:10] > ultimo[vaca][0]):
                ultimo[vaca] = (str(fila[ifecha])[:10], fila[idiag])
    pendientes, atendidas = [], []
    for v in a_revisar:
        marcada = v.get("ultima_marcada") or v.get("ultima_vez") or ""
        tratamiento = ultimo.get(int(v["vaca"]))
        if tratamiento and tratamiento[0] >= marcada[:10]:
            atendidas.append({"vaca": v["vaca"], "fecha": tratamiento[0], "diagnostico": tratamiento[1]})
            continue
        cuando = f"{reporte_repro.fecha_corta(marcada[:10])} {marcada[11:16]}".strip() if marcada else None
        pendientes.append([v["vaca"], v["marcadas"], v["maximo"], cuando, v["ultimo"]])
    return {"columns": COLUMNAS_RENGUERA, "rows": pendientes, "atendidas": atendidas, "sin_delpro": podal is None}
