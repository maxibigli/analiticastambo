# -*- coding: utf-8 -*-
"""Réplica funcional de los widgets del dashboard 'home' original de DelPro:
resumen de producción diaria (7 días + variación vs. el día anterior),
composición del rodeo (donut vacas/novillas + indicadores de reproducción),
duraciones de las sesiones de ordeño (7 días) y producción media por grupo
(30 días). Usa datos reales de la base DDM, no los números del reporte
original (son de otro tambo, solo sirvió de referencia visual).

Categorías del rodeo (verificadas contra la proporción real del reporte de
referencia — no hay un campo explícito "novilla"/"vaca" en DDM, se infiere):
  Novilla = AnimalReproductionInfo.LactationNumber es NULL o 0 (nunca parió).
  Vaca    = LactationNumber > 0 (parió al menos una vez).
  Vaca en ordeño = vaca AND NOT IsDryingOff.
  Vaca seca      = vaca AND IsDryingOff.
  Novilla preñada     = novilla AND IsPregnant.
  Novilla sin preñar  = novilla AND NOT IsPregnant.
"""

import rebano
from alimentacion import FRACCION_VACAS_COMPLETAS

# La base puede tener rebaños de otros tambos (la de La Ponderosa, tres). Las consultas del Dashboard son plantillas:
# `consulta` les pone el rebaño del tambo. Una marca sin reemplazar rompe el SQL, a propósito: nunca «todos» en silencio.
HOY_DEL_TAMBO = "/*hoy del tambo*/"          # el animal `b`, por su grupo de hoy
DIA_DEL_TAMBO = "/*ese dia del tambo*/"      # el registro diario `ad`, por su grupo de ese día
EVENTO_DEL_TAMBO = "/*evento del tambo*/"    # el evento `a`, por el grupo del animal ese día


def consulta(plantilla: str, tambo: str) -> str:
    filtros = {HOY_DEL_TAMBO: lambda h: rebano.filtro("b", h), DIA_DEL_TAMBO: lambda h: rebano.filtro_del_dia("ad", h),
               EVENTO_DEL_TAMBO: lambda h: rebano.filtro_del_evento("a", h)}
    if not any(marca in plantilla for marca in filtros):
        return plantilla
    herd = rebano.del_tambo(tambo)
    for marca, filtro in filtros.items():
        plantilla = plantilla.replace(marca, filtro(herd))
    return plantilla


PRODUCCION_DIAS = 7          # días a graficar
PRODUCCION_MARGEN_DIAS = 12  # se piden de más por si algún día queda incompleto
GRUPO_DIAS = 30
VACAS_MIN_DIA = 50           # por debajo de esto, el día se considera incompleto (copia parcial)
DIAS_VENTANA_COMPLETOS = 60  # hasta dónde se mira para saber qué días están completos

# Qué días valen para el Dashboard (08/12/2026): por lo menos `VACAS_MIN_DIA` vacas con el total del día cerrado Y que
# sean al menos la mitad de las que dieron leche, como en Alimentación (`alimentacion.dias_sin_total`). Con solo el mínimo
# fijo entraba el jue 03/12/2026 en La Martina: 51 vacas cerradas de 986, 553 kg. En 90 días de las copias locales así
# quedan afuera 5 días de La Martina y ninguno de La Ponderosa ni de San José. Si NINGÚN día llega a la mitad, la marca no
# sirve en ese tambo y valen los que pasan el mínimo. Las tarjetas y las curvas filtran todas con esta misma lista.
# Cuenta FILAS y no vacas distintas: `AnimalDaily` tiene una por vaca y día (sin repetidas en las tres copias desde junio
# de 2026), y contar distintos pide a SQL Express bastante más memoria, que es lo que le falta.
def _sql_dias_completos(ventana_desde: str) -> str:
    """Los días completos de los `DIAS_VENTANA_COMPLETOS` anteriores a `ventana_desde` (una expresión SQL de fecha)."""
    return f"""
    SELECT c.Date FROM (
        SELECT d.Date, d.llega, MAX(d.llega) OVER () AS alguno_llega
        FROM (
            SELECT x.Date,
                   CASE WHEN SUM(CASE WHEN x.IsYieldValid = 1 THEN 1 ELSE 0 END)
                             >= {FRACCION_VACAS_COMPLETAS} * COUNT(*) THEN 1 ELSE 0 END AS llega
            FROM AnimalDaily x
            WHERE x.GCRecord IS NULL AND x.TotalYield > 0
              AND x.Date >= DATEADD(day, -{DIAS_VENTANA_COMPLETOS}, {ventana_desde})
              AND NOT EXISTS (SELECT 1 FROM BasicAnimal w  -- sin la leche sin identificar
                              WHERE w.OID = x.BasicAnimal AND w.Number = 0)
            GROUP BY x.Date
            HAVING SUM(CASE WHEN x.IsYieldValid = 1 THEN 1 ELSE 0 END) >= {VACAS_MIN_DIA}
        ) d
    ) c
    WHERE c.llega = 1 OR c.alguno_llega = 0
"""


def _sql_ultimo_de(dias_completos: str) -> str:
    return f"""
    SELECT MAX(dc.Date) AS d FROM ({dias_completos}) dc
    OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 15)
"""


SQL_DIAS_COMPLETOS = _sql_dias_completos("CAST(GETDATE() AS date)")

# El último de esos días: el que muestran las tarjetas (`app._calcular_kpis`).
SQL_ULTIMO_DIA_COMPLETO = _sql_ultimo_de(SQL_DIAS_COMPLETOS)

# Para una base atrasada (un backup restaurado de hace más de dos meses): si la de arriba no da ningún día, los 60 se
# cuentan desde el último día con leche de la base. Sin esto no había fecha y «Rutina» sin elegirla quedaba en
# «Calculando…» para siempre (08/12/2026: San José, datos hasta el lunes 05/10). Lo fechado en el futuro no corre la
# ventana. Va aparte y no en la lista de siempre porque las curvas del Dashboard ya filtran por su cuenta desde hoy.
SQL_ULTIMO_DIA_COMPLETO_ATRASADO = _sql_ultimo_de(_sql_dias_completos("""(
                  SELECT MAX(u.Date) FROM AnimalDaily u
                  WHERE u.GCRecord IS NULL AND u.TotalYield > 0 AND u.Date <= CAST(GETDATE() AS date))"""))

# Los kg salen de los ORDEÑOS (`SessionMilkYield`), como en el tablero de DelPro, y no de `AnimalDaily.TotalYield`: ese total viene
# recortado en algunas vacas (la 166, mié 18/11/2026: 94,8 kg en tres ordeños y 31,9 en el total) y a alguna le falta entero. En La
# Ponderosa son de 200 a 1.500 kg por día; en La Martina, nada. `AnimalDaily` da el día y el rodeo de ese día de cada ordeño.
# La cuenta de DelPro (comprobada con seis días, 20 al 26/12/2026): `kg_total` es TODO lo ordeñado, con `kg_desconocida` (sin vaca
# identificada) adentro; el promedio es (kg_total - kg_desconocida) / vacas con leche, tengan o no el total del día cerrado.
ORDENOS = """AnimalDaily ad
    JOIN SessionMilkYield m ON m.AnimalDaily = ad.OID AND m.TotalYield > 0
    JOIN BasicAnimal b ON b.OID = ad.BasicAnimal"""

SQL_PRODUCCION_DIARIA = f"""
    SELECT CAST(ad.Date AS date) AS fecha,
           SUM(m.TotalYield) AS kg_total,
           SUM(CASE WHEN b.Number = 0 THEN m.TotalYield ELSE 0 END) AS kg_desconocida,
           COUNT(DISTINCT CASE WHEN b.Number > 0 THEN b.OID END) AS vacas_ordenadas
    FROM {ORDENOS}
    WHERE ad.GCRecord IS NULL AND {DIA_DEL_TAMBO}
      AND ad.Date >= DATEADD(day, -{PRODUCCION_DIAS + PRODUCCION_MARGEN_DIAS}, CAST(GETDATE() AS date))
      AND ad.Date IN ({SQL_DIAS_COMPLETOS})
    GROUP BY ad.Date
    ORDER BY ad.Date
    OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 15)
"""

# Los machos (Sex = 1) nunca tienen lactancia: sin esto contaban como novillas sin preñar. DelPro no los cuenta ahí.
ES_NOVILLA = "ISNULL(r.LactationNumber,0) = 0 AND ISNULL(b.Sex,0) <> 1"

SQL_ANIMALES = f"""
    SELECT
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) > 0 AND ISNULL(r.IsDryingOff,0) = 0 THEN 1 ELSE 0 END) AS vacas_ordeno,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) > 0 AND r.IsDryingOff = 1 THEN 1 ELSE 0 END) AS vacas_secas,
      SUM(CASE WHEN {ES_NOVILLA} AND ISNULL(r.IsPregnant,0) = 1 THEN 1 ELSE 0 END) AS novillas_prenadas,
      SUM(CASE WHEN {ES_NOVILLA} AND ISNULL(r.IsPregnant,0) = 0 THEN 1 ELSE 0 END) AS novillas_sin_prenar,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) > 0 AND ISNULL(r.IsPregnant,0) = 1 THEN 1 ELSE 0 END) AS vacas_prenadas,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) > 0 THEN 1 ELSE 0 END) AS vacas_total,
      SUM(CASE WHEN {ES_NOVILLA} THEN 1 ELSE 0 END) AS novillas_total,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) = 0 AND b.Sex = 1 THEN 1 ELSE 0 END) AS machos,
      COUNT(*) AS total
    FROM BasicAnimal b
    LEFT JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL
    WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0 AND {HOY_DEL_TAMBO}
"""

# Variación del rodeo vs. ayer: altas y bajas registradas el último día (no hay
# una foto histórica del total de animales para comparar directamente).
SQL_ALTAS_BAJAS_AYER = f"""
    SELECT
      (SELECT COUNT(*) FROM EventEntry e JOIN AbstractAnimalEvent a ON a.OID = e.OID
        WHERE a.GCRecord IS NULL AND {EVENTO_DEL_TAMBO}
          AND CAST(a.DateAndTime AS date) = CAST(DATEADD(day, -1, GETDATE()) AS date)) AS altas,
      (SELECT COUNT(*) FROM EventExit e JOIN AbstractAnimalEvent a ON a.OID = e.OID
        WHERE a.GCRecord IS NULL AND {EVENTO_DEL_TAMBO}
          AND CAST(a.DateAndTime AS date) = CAST(DATEADD(day, -1, GETDATE()) AS date)) AS bajas
"""


def sql_dim_promedio(fecha: str) -> str:
    """DIM (días en leche) promedio del día más reciente con datos completos
    (se le pasa `fecha` = el mismo 'fecha_dato' que ya usan los KPIs del
    dashboard, para no duplicar la lógica de "último día completo")."""
    return f"""
        SELECT AVG(CAST(ad.DIM AS float)) AS dim_promedio
        FROM AnimalDaily ad
        JOIN BasicAnimal b ON b.OID = ad.BasicAnimal
        WHERE ad.GCRecord IS NULL AND ad.TotalYield > 0 AND b.Number > 0 AND {DIA_DEL_TAMBO}
          AND ad.Date = '{fecha}'
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 15)
    """


# OJO: AnimalDaily.AnimalGroup (grupo histórico del animal ESE día) puede no
# coincidir con BasicAnimal.[Group] (grupo actual) si hubo una reorganización
# del rodeo — se vio en la práctica que casi no pisan. Por eso los grupos a
# graficar se eligen DIRECTO de AnimalDaily del propio rango de 30 días (los
# que más animales-día acumulan), no de la foto actual del rodeo.
SQL_PRODUCCION_GRUPO_30D = f"""
    SELECT CAST(ad.Date AS date) AS fecha, ad.AnimalGroup AS grupo,
           SUM(m.TotalYield) / COUNT(DISTINCT b.OID) AS promedio_kg, COUNT(DISTINCT b.OID) AS animales_dia
    FROM {ORDENOS}
    WHERE ad.GCRecord IS NULL AND b.Number > 0 AND {DIA_DEL_TAMBO}
      AND ad.Date >= DATEADD(day, -{GRUPO_DIAS}, CAST(GETDATE() AS date))
      AND ad.Date IN ({SQL_DIAS_COMPLETOS})
      AND ad.AnimalGroup IS NOT NULL
    GROUP BY ad.Date, ad.AnimalGroup
    ORDER BY ad.Date, ad.AnimalGroup
    OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
"""


SQL_PRODUCCION_PROMEDIO_GENERAL = f"""
    SELECT CAST(ad.Date AS date) AS fecha, SUM(m.TotalYield) / COUNT(DISTINCT b.OID) AS promedio_kg
    FROM {ORDENOS}
    WHERE ad.GCRecord IS NULL AND b.Number > 0 AND {DIA_DEL_TAMBO}
      AND ad.Date >= DATEADD(day, -{GRUPO_DIAS}, CAST(GETDATE() AS date))
      AND ad.Date IN ({SQL_DIAS_COMPLETOS})
    GROUP BY ad.Date
    ORDER BY ad.Date
    OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
"""
