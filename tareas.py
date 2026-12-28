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
                       "sola cuando DelPro tiene el secado.",
        # `IsDryingOff = 1` es la vaca que YA está seca. La fecha es la de «Partos y Secados»: inseminación efectiva + gestación - período seco.
        "sql": f"""
            SELECT b.Number AS vaca, r.LactationNumber AS lactancia,
                   CAST(DATEADD(day, {GESTACION} - {PERIODO_SECO}, ae.DateAndTime) AS date) AS secado_esperado,
                   DATEDIFF(day, GETDATE(), DATEADD(day, {GESTACION} - {PERIODO_SECO}, ae.DateAndTime)) AS dias_al_secado,
                   CAST(DATEADD(day, {GESTACION}, ae.DateAndTime) AS date) AS parto_esperado,
                   DATEDIFF(day, r.LastLactationChangeDate, GETDATE()) AS dias_en_leche
            FROM AnimalReproductionInfo r
            JOIN BasicAnimal b ON b.OID = r.Animal
            JOIN AnimalLatestHistoryIndex ix ON ix.Animal = r.Animal AND ix.GCRecord IS NULL
            JOIN AbstractAnimalEvent ae ON ae.OID = ix.EffectiveInsemination AND ae.GCRecord IS NULL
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
