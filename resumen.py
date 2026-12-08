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

from alimentacion import FRACCION_VACAS_COMPLETAS

PRODUCCION_DIAS = 7          # días a graficar
PRODUCCION_MARGEN_DIAS = 12  # se piden de más por si algún día queda incompleto
GRUPO_DIAS = 30
GRUPOS_TOP_N = 6             # grupos más numerosos a graficar (evita saturar el gráfico)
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

# Dos conteos de vacas, a propósito (ver también `produccion.py`):
#   `vacas_con_leche`  todas las vacas con leche ese día, tengan o no el total del día
#                      cerrado. Es "cuántas vacas se ordeñaron".
#   `vacas_ordenadas`  solo las de total VÁLIDO (`IsYieldValid = 1`). Es el divisor del kg por
#                      vaca: una vaca a la que le faltan ordeños tiene un total parcial y
#                      bajaría el promedio. Antes este era el ÚNICO conteo y la tarjeta
#                      "Vacas ordeñadas" mostraba 1.608 mientras Análisis de Producción
#                      mostraba 1.730 para el mismo tambo: la diferencia son las vacas con
#                      el día sin cerrar. `kg_total`/`kg_desconocida` siguen siendo solo de
#                      días válidos.
SQL_PRODUCCION_DIARIA = f"""
    SELECT CAST(ad.Date AS date) AS fecha,
           SUM(CASE WHEN b.Number > 0 AND ad.IsYieldValid = 1 THEN ad.TotalYield ELSE 0 END) AS kg_total,
           SUM(CASE WHEN b.Number = 0 AND ad.IsYieldValid = 1 THEN ad.TotalYield ELSE 0 END) AS kg_desconocida,
           COUNT(DISTINCT CASE WHEN b.Number > 0 AND ad.IsYieldValid = 1 THEN b.OID END) AS vacas_ordenadas,
           COUNT(DISTINCT CASE WHEN b.Number > 0 THEN b.OID END) AS vacas_con_leche
    FROM AnimalDaily ad
    JOIN BasicAnimal b ON b.OID = ad.BasicAnimal
    WHERE ad.GCRecord IS NULL AND ad.TotalYield > 0
      AND ad.Date >= DATEADD(day, -{PRODUCCION_DIAS + PRODUCCION_MARGEN_DIAS}, CAST(GETDATE() AS date))
      AND ad.Date IN ({SQL_DIAS_COMPLETOS})
    GROUP BY ad.Date
    ORDER BY ad.Date
    OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 15)
"""

SQL_ANIMALES = """
    SELECT
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) > 0 AND ISNULL(r.IsDryingOff,0) = 0 THEN 1 ELSE 0 END) AS vacas_ordeno,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) > 0 AND r.IsDryingOff = 1 THEN 1 ELSE 0 END) AS vacas_secas,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) = 0 AND ISNULL(r.IsPregnant,0) = 1 THEN 1 ELSE 0 END) AS novillas_prenadas,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) = 0 AND ISNULL(r.IsPregnant,0) = 0 THEN 1 ELSE 0 END) AS novillas_sin_prenar,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) > 0 AND ISNULL(r.IsPregnant,0) = 1 THEN 1 ELSE 0 END) AS vacas_prenadas,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) > 0 THEN 1 ELSE 0 END) AS vacas_total,
      SUM(CASE WHEN ISNULL(r.LactationNumber,0) = 0 THEN 1 ELSE 0 END) AS novillas_total,
      COUNT(*) AS total
    FROM BasicAnimal b
    LEFT JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL
    WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0
"""

# Variación del rodeo vs. ayer: altas y bajas registradas el último día (no hay
# una foto histórica del total de animales para comparar directamente).
SQL_ALTAS_BAJAS_AYER = """
    SELECT
      (SELECT COUNT(*) FROM EventEntry e JOIN AbstractAnimalEvent a ON a.OID = e.OID
        WHERE a.GCRecord IS NULL
          AND CAST(a.DateAndTime AS date) = CAST(DATEADD(day, -1, GETDATE()) AS date)) AS altas,
      (SELECT COUNT(*) FROM EventExit e JOIN AbstractAnimalEvent a ON a.OID = e.OID
        WHERE a.GCRecord IS NULL
          AND CAST(a.DateAndTime AS date) = CAST(DATEADD(day, -1, GETDATE()) AS date)) AS bajas
"""


def sql_dim_promedio(fecha: str) -> str:
    """DIM (días en leche) promedio del día más reciente con datos completos
    (se le pasa `fecha` = el mismo 'fecha_dato' que ya usan los KPIs del
    dashboard, para no duplicar la lógica de "último día completo")."""
    return f"""
        SELECT AVG(CAST(ad.DIM AS float)) AS dim_promedio
        FROM AnimalDaily ad
        WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1 AND ad.TotalYield > 0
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
           AVG(ad.TotalYield) AS promedio_kg, COUNT(*) AS animales_dia
    FROM AnimalDaily ad
    WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1 AND ad.TotalYield > 0
      AND ad.Date >= DATEADD(day, -{GRUPO_DIAS}, CAST(GETDATE() AS date))
      AND ad.Date IN ({SQL_DIAS_COMPLETOS})
      AND ad.AnimalGroup IS NOT NULL
    GROUP BY ad.Date, ad.AnimalGroup
    ORDER BY ad.Date, ad.AnimalGroup
    OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
"""


SQL_PRODUCCION_PROMEDIO_GENERAL = f"""
    SELECT CAST(ad.Date AS date) AS fecha, AVG(ad.TotalYield) AS promedio_kg
    FROM AnimalDaily ad
    WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1 AND ad.TotalYield > 0
      AND ad.Date >= DATEADD(day, -{GRUPO_DIAS}, CAST(GETDATE() AS date))
      AND ad.Date IN ({SQL_DIAS_COMPLETOS})
    GROUP BY ad.Date
    ORDER BY ad.Date
    OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
"""
