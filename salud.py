# -*- coding: utf-8 -*-
"""Salud del rodeo: réplica funcional del reporte "Chi" (add-on HealthIndex.exe
de DeLaval) usando los datos reales de la base DDM.

IMPORTANTE sobre el SCORE: el add-on Chi calcula su índice de salud DENTRO del
ejecutable y NO lo guarda en la base (sus tablas Chi_* son solo temporales de
trabajo: Chi_HerdEvents, Chi_MilkGroups24, Chi_TempRotaryStops24). Por eso el
índice de atención de este módulo es PROPIO: usa las mismas señales que el
reporte declara ("Caída de leche", "Conductividad", "Caída del estado corporal
BCS", "Tendencia de caída de leche", "Baja producción diaria"), pero los
valores NO coinciden con los del Chi oficial y no deben presentarse como tales.

Todo lo demás (RCS/células somáticas, conductividad del rebaño y estadística
de producción por rodeo) sí sale de datos reales y es directamente comparable.
"""
import collections
import datetime
import re

import rebano
import veredicto_baja

# `salas.de(tambo).sql_grupos()` viene armado para correr SOLO (trae su
# propio ORDER BY + OPTION de memoria, ver salas/convencional.py) — SQL Server
# no permite NINGUNO de los dos dentro de una subquery/derived table sin
# TOP/OFFSET ("Incorrect syntax near OPTION" / "The ORDER BY clause is
# invalid in ... derived tables ... subqueries"), así que se sacan acá antes
# de usarlo como JOIN en las consultas de abajo.
_OPTION_CLAUSE = re.compile(r"\s*OPTION\s*\([^)]*\)\s*;?\s*\Z", re.IGNORECASE)
_ORDER_BY_CLAUSE = re.compile(r"\s*ORDER\s+BY\b.*\Z", re.IGNORECASE | re.DOTALL)


def _grupos_subquery(grupos_sql: str) -> str:
    sin_option = _OPTION_CLAUSE.sub("", grupos_sql)
    return _ORDER_BY_CLAUSE.sub("", sin_option)

# OJO CON LAS UNIDADES: MilkTest.SCC se guarda en MILES de células/ml (un valor
# de 4488 en la base son 4.488.000 células/ml). Verificado contra el reporte
# Chi, que muestra "Prom. último RCS 159.000" donde la base tiene ~159.
# Por eso las comparaciones en SQL van contra 300 y el valor se multiplica por
# 1000 recién al mostrarlo.
UMBRAL_RCS_BASE = 300      # umbral en las unidades de la base (= 300.000 cél/ml)
RCS_A_CELULAS = 1000       # factor para pasar de la unidad de la base a cél/ml
UMBRAL_RCS = UMBRAL_RCS_BASE * RCS_A_CELULAS   # umbral "de verdad", para mostrar
MESES_TESTS = 12           # ventana de controles lecheros a considerar
DIAS_CONDUCTIVIDAD = 30    # ventana del gráfico de conductividad del rebaño
COND_ALTA = 115            # conductividad relativa sospechosa (>115)
TOP_ATENCION = 15          # cuántas vacas listar en "Atención vacas"

# El último día con los ORDEÑOS completos. Es el ancla de todas las ventanas en vez de GETDATE(): los datos llegan con
# atraso y el último día de una copia suele estar a medio ordeñar.
#
# Hasta el 08/12/2026 era el último día con algún total diario cerrado, y alcanzaba UNA vaca: en la copia de La Ponderosa
# anclaba en el vie 20/11/2026, que tenía la primera hora de ordeño, y el índice experimental marcaba 1.384 de 1.872 vacas
# (a las que no habían pasado les «faltaban» ordeños).
#
# Completo = al menos `ANCLA_DE_LO_NORMAL` de los ordeños de un día normal (la mediana de las últimas `ANCLA_DIAS` jornadas):
# así, con 2 o 3 ordeños por día, a ninguna vaca le falta más de uno por culpa de la copia. No se mira `IsYieldValid`: en
# La Martina el jue 03/12/2026 tenía los ordeños enteros y casi ningún total cerrado.
ANCLA_DIAS = 14
ANCLA_DE_LO_NORMAL = 0.8
_ANCLA = f"""
      SELECT MAX(z.d) AS d FROM (
        SELECT o.d, o.n, MAX(CASE WHEN o.i = o.t / 2 + 1 THEN o.n END) OVER () AS normal
        FROM (
          SELECT c.d, c.n, ROW_NUMBER() OVER (ORDER BY c.n) AS i, COUNT(*) OVER () AS t
          FROM (
            SELECT DIA_TAMBO(BeginTime) AS d, COUNT(*) AS n
            FROM SessionMilkYield
            WHERE BeginTime <= GETDATE()
              AND BeginTime >= DESDE_CORTE(DATEADD(day, -{ANCLA_DIAS - 1}, (SELECT DIA_TAMBO(MAX(BeginTime))
                                                        FROM SessionMilkYield WHERE BeginTime <= GETDATE())))
            GROUP BY DIA_TAMBO(BeginTime)
          ) c
        ) o
      ) z
      WHERE z.n >= {ANCLA_DE_LO_NORMAL} * z.normal
"""

# La misma cuenta, sola: `app.py` busca la fecha una vez y se la pasa fija a las consultas (`ancla=`). Calculada adentro de
# cada una, en SQL Express les subía la memoria mínima que piden para arrancar.
SQL_ANCLA = _ANCLA


def _sql_ancla(ancla) -> str:
    """El contenido de la CTE `ancla`: la fecha ya buscada ('AAAA-MM-DD') o, sin ella, la cuenta entera."""
    if not ancla:
        return _ANCLA
    fecha = datetime.date.fromisoformat(str(ancla)[:10])      # una fecha de verdad o ValueError: nunca texto suelto en el SQL
    return f"SELECT CAST('{fecha.isoformat()}' AS date) AS d"


# --- Controles lecheros: último y anterior RCS de cada vaca -----------------
# CUIDADO CON ESTE JOIN (se verificó a mano contra el reporte Chi):
#   MilkTest hereda de AnimalHistoricalData (hay FK real MilkTest.OID →
#   AnimalHistoricalData), y de ahí salen el animal (BasicAnimal) y la fecha
#   (DateAndTime) del control.
#   NO se usa MilkingTestAnimal: aunque su OID "matchea" con MilkTest, es pura
#   colisión de OIDs — se comprobó que el animal NO coincide en ninguna de las
#   9.945 filas, y su SampleDateTime está NULL en toda la base.
# Validado: vacas 2441→3718, 463→2825, 17627→2661 (previo 6), 14811→2313
# (previo 2877), todas idénticas al reporte Chi del 2026-07-07.
_CTE_TESTS = f"""
    tests AS (
      SELECT h.BasicAnimal AS Animal, mt.SCC, CAST(h.DateAndTime AS date) AS fecha,
             ROW_NUMBER() OVER (PARTITION BY h.BasicAnimal
                                ORDER BY h.DateAndTime DESC) AS rn
      FROM MilkTest mt
      JOIN AnimalHistoricalData h ON h.OID = mt.OID
      WHERE h.GCRecord IS NULL AND mt.SCC IS NOT NULL
        AND h.DateAndTime >= DATEADD(month, -{MESES_TESTS}, GETDATE())
    ),
    ult AS (
      SELECT t1.Animal, t1.SCC AS scc_ultimo, t1.fecha AS fecha_ultimo,
             t2.SCC AS scc_anterior, t2.fecha AS fecha_anterior
      FROM tests t1
      LEFT JOIN tests t2 ON t2.Animal = t1.Animal AND t2.rn = 2
      WHERE t1.rn = 1
    )
"""

# --- Sección "Mayores RCS": resumen por grupo -------------------------------
# "nuevas" = vacas que superan el umbral en el último control pero NO lo
# superaban en el anterior (casos nuevos, los más accionables).
#
# `grupos_sql`: subquery de "qué [Group] son de ordeñe real" — sale de
# `salas.de(tambo).sql_grupos()` (ver salas/__init__.py), NUNCA se hardcodea
# CMSGroupMilkSetting acá: esa tabla es propia del controlador de una
# rotativa y una sala convencional (San José) no la tiene — la consulta
# tiraría 'Invalid object name' (ver db.TablaNoDisponibleError). Todas las
# consultas de este módulo que necesitan "grupos reales" siguen este mismo
# patrón, con el mismo shape de columna (`gr.grupo`).
def sql_rcs_por_grupo(grupos_sql: str) -> str:
    return f"""
        WITH {_CTE_TESTS}
        SELECT g.Name AS grupo, g.Number AS numero,
               COUNT(*) AS vacas,
               AVG(u.scc_ultimo) AS scc_promedio,
               MAX(u.scc_ultimo) AS scc_maximo,
               SUM(CASE WHEN u.scc_ultimo > {UMBRAL_RCS_BASE} THEN 1 ELSE 0 END) AS altas_ultimo,
               SUM(CASE WHEN u.scc_anterior > {UMBRAL_RCS_BASE} THEN 1 ELSE 0 END) AS altas_anterior,
               SUM(CASE WHEN u.scc_ultimo > {UMBRAL_RCS_BASE}
                         AND (u.scc_anterior IS NULL OR u.scc_anterior <= {UMBRAL_RCS_BASE})
                        THEN 1 ELSE 0 END) AS nuevas,
               SUM(CASE WHEN u.scc_ultimo > {UMBRAL_RCS_BASE} AND u.scc_anterior > {UMBRAL_RCS_BASE}
                        THEN 1 ELSE 0 END) AS cronicas
        FROM ult u
        JOIN BasicAnimal b ON b.OID = u.Animal
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
        WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0
        GROUP BY g.Name, g.Number
        ORDER BY g.Number
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """

# --- Secciones "Vacas con RCS altos" y "Crónicas" ---------------------------
# `cronica` = superó el umbral en el último control Y en el anterior.
def sql_rcs_vacas(grupos_sql: str, ancla: str | None = None) -> str:
    return f"""
        WITH ancla AS ({_sql_ancla(ancla)}),
        {_CTE_TESTS},
        dia AS (
          SELECT ad.BasicAnimal, ad.DIM, ad.LactationNumber,
                 ROW_NUMBER() OVER (PARTITION BY ad.BasicAnimal ORDER BY ad.Date DESC) AS rn
          FROM AnimalDaily ad CROSS JOIN ancla
          WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1
            AND ad.Date BETWEEN DATEADD(day, -20, ancla.d) AND ancla.d
        )
        SELECT b.Number AS rp, g.Name AS grupo, d.DIM AS del, d.LactationNumber AS lactancia,
               u.scc_ultimo, u.scc_anterior,
               CONVERT(varchar(10), u.fecha_ultimo, 120) AS fecha_ultimo,
               CONVERT(varchar(10), u.fecha_anterior, 120) AS fecha_anterior,
               CASE WHEN u.scc_anterior > {UMBRAL_RCS_BASE} THEN 1 ELSE 0 END AS cronica
        FROM ult u
        JOIN BasicAnimal b ON b.OID = u.Animal
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
        LEFT JOIN dia d ON d.BasicAnimal = u.Animal AND d.rn = 1
        WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0
          AND u.scc_ultimo > {UMBRAL_RCS_BASE}
        ORDER BY u.scc_ultimo DESC
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """

# --- Vacas secas ------------------------------------------------------------
# Las dos consultas de arriba miran los rodeos de ordeñe. Las secas van aparte, para no mezclarlas en los promedios de los
# rodeos ni en el Tablero: su último control es de antes de secarse y no describe la leche de hoy.
def sql_rcs_secas(grupos_sql: str, herd=None) -> str:
    """Una fila por vaca seca del rebaño con control lechero en los últimos `MESES_TESTS` meses."""
    return f"""
        WITH {_CTE_TESTS}
        SELECT b.Number AS rp, g.Name AS grupo, r.LactationNumber AS lactancia, u.scc_ultimo, u.scc_anterior,
               CONVERT(varchar(10), u.fecha_ultimo, 120) AS fecha_ultimo
        FROM ult u
        JOIN BasicAnimal b ON b.OID = u.Animal
        JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL AND r.IsDryingOff = 1
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0 AND {rebano.filtro('b', herd)}
          AND NOT EXISTS (SELECT 1 FROM ({_grupos_subquery(grupos_sql)}) gr WHERE gr.grupo = b.[Group])
        ORDER BY u.scc_ultimo DESC, b.Number
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


def resumen_secas(filas: list) -> dict:
    """De las filas de `sql_rcs_secas` (dicts, en miles) al resumen y la lista de altas, en células/ml."""
    cel = lambda v: None if v is None else round(v * RCS_A_CELULAS)  # noqa: E731
    altas = [{**f, "scc_ultimo": cel(f["scc_ultimo"]), "scc_anterior": cel(f["scc_anterior"]),
              "cronica": f["scc_anterior"] is not None and f["scc_anterior"] > UMBRAL_RCS_BASE}
             for f in filas if f["scc_ultimo"] > UMBRAL_RCS_BASE]
    return {"vacas": len(filas), "altas": altas, "umbral": UMBRAL_RCS,
            "scc_promedio": cel(sum(f["scc_ultimo"] for f in filas) / len(filas)) if filas else None}


# --- Análisis de RCS en el tiempo: un renglón por (control, rodeo) ----------
# Alimenta la pestaña "Análisis de RCS". Devuelve AGREGADOS por control lechero
# y rodeo (suma y cantidad, no el promedio ya hecho) para que el frontend pueda
# promediar cualquier rango de fechas sin volver a la base: el promedio de un
# período es sum(suma_scc)/sum(vacas), no un promedio de promedios.
#
# EL RODEO ES EL DEL DÍA DEL CONTROL, no el de hoy. Medido en La Ponderosa
# (10.840 controles, todos con AnimalDaily enlazado): solo el 20% de las vacas
# sigue hoy en el rodeo donde estaba cuando se controló. Agrupar por
# `BasicAnimal.[Group]` (como hacen las consultas de "último control" de arriba,
# donde sí corresponde: miran el estado de HOY) movería el 80% de las muestras
# a un rodeo equivocado y haría pasar un cambio de rodeo por un cambio de RCS.
# El rodeo del día sale de `AnimalHistoricalData.AnimalDaily → AnimalDaily.AnimalGroup`.
#
# No se filtra `ExitDate`: una vaca vendida después del control sigue
# contando en el control en que estaba. Sí `Number > 0` (el comodín no es
# una vaca).
MESES_RCS_HISTORICO = 36   # tope de la ventana que se manda al frontend


# Tramos de días en leche (DEL) del desglose. Los extremos importan: el RCS
# sube con los DEL y es mucho más alto en las vacas recién paridas, así que un
# rodeo "malo" muchas veces es un rodeo con más vacas de fin de lactancia.
# 1: 0-30 (frescas) · 2: 31-100 · 3: 101-200 · 4: 201-305 · 5: más de 305.
BANDAS_DEL = {1: "0-30", 2: "31-100", 3: "101-200", 4: "201-305", 5: "más de 305"}

# Tramos de RCS (en las unidades de la base: miles de células/ml) para cruzar con
# producción. Los cortes 300 es el mismo umbral del resto del módulo. La
# referencia "sana" para medir cuánta leche se pierde es hasta BANDA_SANA_MAX
# (200.000): por debajo de eso la ubre se considera no infectada.
# 1: ≤100 · 2: 101-200 · 3: 201-300 · 4: 301-500 · 5: 501-1000 · 6: >1000.
BANDAS_SCC = {1: "hasta 100.000", 2: "101.000 a 200.000", 3: "201.000 a 300.000",
              4: "301.000 a 500.000", 5: "501.000 a 1.000.000", 6: "más de 1.000.000"}
BANDA_SANA_MAX = 2
_SQL_BANDA_SCC = (f"CASE WHEN mt.SCC <= 100 THEN 1 WHEN mt.SCC <= 200 THEN 2 "
                  f"WHEN mt.SCC <= {UMBRAL_RCS_BASE} THEN 3 WHEN mt.SCC <= 500 THEN 4 "
                  f"WHEN mt.SCC <= 1000 THEN 5 ELSE 6 END")


def sql_rcs_historico(grupos_sql: str) -> str:
    # Un renglón por (control, rodeo del día, lactancia, tramo de DEL). La
    # lactancia se junta en 1, 2 y 3 (= 3 o más): con 4+ quedan muestras
    # sueltas. Se agrega PRIMERO y recién después se cruza con "qué rodeos
    # ordeñan" + el nombre. FORCE ORDER es necesario, no decorativo: medido en
    # SQL Express, sin él el optimizador cruzaba la subconsulta de rodeos (que
    # cuenta animales) contra los 10.840 controles y la consulta tardaba 159 s;
    # con el orden forzado, 0,6 s. El agregado solo (la CTE) tarda 0,3 s.
    return f"""
        WITH t AS (
          SELECT CAST(h.DateAndTime AS date) AS fecha, ad.AnimalGroup AS grp,
                 CASE WHEN ad.LactationNumber >= 3 THEN 3
                      WHEN ad.LactationNumber IN (1, 2) THEN ad.LactationNumber ELSE 0 END AS lact,
                 CASE WHEN ad.DIM IS NULL THEN 0 WHEN ad.DIM <= 30 THEN 1 WHEN ad.DIM <= 100 THEN 2
                      WHEN ad.DIM <= 200 THEN 3 WHEN ad.DIM <= 305 THEN 4 ELSE 5 END AS banda,
                 {_SQL_BANDA_SCC} AS bscc,
                 COUNT(*) AS vacas,
                 SUM(CAST(mt.SCC AS float)) AS suma_scc,
                 SUM(CASE WHEN mt.SCC > {UMBRAL_RCS_BASE} THEN 1 ELSE 0 END) AS altas,
                 MAX(mt.SCC) AS maximo,
                 SUM(CASE WHEN mt.Yield > 0 THEN 1 ELSE 0 END) AS n_kg,
                 SUM(CASE WHEN mt.Yield > 0 THEN CAST(mt.Yield AS float) ELSE 0 END) AS suma_kg
          FROM MilkTest mt
          JOIN AnimalHistoricalData h ON h.OID = mt.OID
          JOIN AnimalDaily ad ON ad.OID = h.AnimalDaily AND ad.GCRecord IS NULL
          JOIN BasicAnimal b ON b.OID = h.BasicAnimal AND b.GCRecord IS NULL AND b.Number > 0
          WHERE h.GCRecord IS NULL AND mt.SCC IS NOT NULL
            AND h.DateAndTime >= DATEADD(month, -{MESES_RCS_HISTORICO}, GETDATE())
          GROUP BY CAST(h.DateAndTime AS date), ad.AnimalGroup,
                   CASE WHEN ad.LactationNumber >= 3 THEN 3
                        WHEN ad.LactationNumber IN (1, 2) THEN ad.LactationNumber ELSE 0 END,
                   CASE WHEN ad.DIM IS NULL THEN 0 WHEN ad.DIM <= 30 THEN 1 WHEN ad.DIM <= 100 THEN 2
                        WHEN ad.DIM <= 200 THEN 3 WHEN ad.DIM <= 305 THEN 4 ELSE 5 END,
                   {_SQL_BANDA_SCC}
        )
        SELECT CONVERT(varchar(10), t.fecha, 120) AS fecha,
               g.Name AS grupo, g.Number AS numero, t.lact, t.banda, t.bscc,
               t.vacas, t.suma_scc, t.altas, t.maximo, t.n_kg, t.suma_kg
        FROM t
        JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = t.grp
        JOIN AbstractGroup g ON g.OID = t.grp AND g.GCRecord IS NULL
        ORDER BY t.fecha, g.Number, t.lact, t.banda, t.bscc
        OPTION (MAXDOP 1, FORCE ORDER, MAX_GRANT_PERCENT = 20)
    """


# --- Dinámica del RCS entre controles consecutivos --------------------------
# Para cada vaca se compara cada control con SU control anterior y se cuenta en
# cuál de cuatro casos cayó (umbral = el mismo 300.000 del resto del módulo):
#   sana → sana    sana → alta (INFECCIÓN NUEVA)
#   alta → sana (CURADA)    alta → alta (CRÓNICA)
# Y se separan DOS situaciones que no se pueden mezclar:
#   'intra' = los dos controles son de la MISMA lactancia (gap típico ~31 días).
#   'seco'  = la lactancia SUBIÓ entre los dos controles, o sea la vaca pasó por
#             el período seco y parió (gap típico ~86 días). Ahí "curada" es la
#             curación durante el seco y "alta" a continuación es una infección
#             que arrastró o agarró al parir: la métrica clásica para decidir
#             la terapia de secado. Es otra pregunta, con otro intervalo.
# Cada renglón también trae la SUMA del cambio de producción entre los dos
# controles (`dkg`, en kg/día, y `n_dkg` pares con producción en los dos) y el
# tramo de DEL del control actual (`banda`): sirve para medir cuánta leche
# pierde una vaca que pasa de sana a alta COMPARADA CON SÍ MISMA, y
# estandarizando por DEL (las infecciones nuevas se juntan en las vacas
# frescas, que todavía están subiendo su producción: sin separar por DEL el
# costo de una infección se subestimaría).
# Los pares 'intra' con más de MAX_GAP_INTRA_DIAS entre controles se descartan
# (se salteó un control: ya no es "el control anterior" y un mes sin medir se
# leería como curación). El rodeo es el del control ACTUAL (el del día).
MAX_GAP_INTRA_DIAS = 60
MAX_GAP_SECO_DIAS = 400


def sql_rcs_dinamica(grupos_sql: str) -> str:
    return f"""
        WITH t AS (
          SELECT h.BasicAnimal AS animal, CAST(h.DateAndTime AS date) AS fecha,
                 MAX(mt.SCC) AS scc, MAX(ad.LactationNumber) AS lact,
                 MAX(ad.AnimalGroup) AS grp, MAX(ad.DIM) AS dim,
                 MAX(CASE WHEN mt.Yield > 0 THEN mt.Yield END) AS kg
          FROM MilkTest mt
          JOIN AnimalHistoricalData h ON h.OID = mt.OID
          JOIN AnimalDaily ad ON ad.OID = h.AnimalDaily AND ad.GCRecord IS NULL
          JOIN BasicAnimal b ON b.OID = h.BasicAnimal AND b.GCRecord IS NULL AND b.Number > 0
          WHERE h.GCRecord IS NULL AND mt.SCC IS NOT NULL
            AND h.DateAndTime >= DATEADD(month, -{MESES_RCS_HISTORICO}, GETDATE())
          GROUP BY h.BasicAnimal, CAST(h.DateAndTime AS date)
        ),
        par AS (
          SELECT fecha, grp, scc, lact, dim, kg,
                 LAG(kg)    OVER (PARTITION BY animal ORDER BY fecha) AS kg_prev,
                 LAG(fecha) OVER (PARTITION BY animal ORDER BY fecha) AS f_prev,
                 LAG(scc)   OVER (PARTITION BY animal ORDER BY fecha) AS scc_prev,
                 LAG(lact)  OVER (PARTITION BY animal ORDER BY fecha) AS lact_prev
          FROM t
        ),
        agg AS (
          SELECT fecha, grp,
                 CASE WHEN lact = lact_prev AND DATEDIFF(day, f_prev, fecha) <= {MAX_GAP_INTRA_DIAS} THEN 'intra'
                      WHEN lact > lact_prev AND DATEDIFF(day, f_prev, fecha) <= {MAX_GAP_SECO_DIAS} THEN 'seco'
                      ELSE NULL END AS tipo,
                 CASE WHEN scc_prev > {UMBRAL_RCS_BASE} THEN 1 ELSE 0 END AS prev_alta,
                 CASE WHEN scc > {UMBRAL_RCS_BASE} THEN 1 ELSE 0 END AS curr_alta,
                 CASE WHEN dim IS NULL THEN 0 WHEN dim <= 30 THEN 1 WHEN dim <= 100 THEN 2
                      WHEN dim <= 200 THEN 3 WHEN dim <= 305 THEN 4 ELSE 5 END AS banda,
                 COUNT(*) AS vacas,
                 SUM(CASE WHEN kg IS NOT NULL AND kg_prev IS NOT NULL THEN kg - kg_prev ELSE 0 END) AS dkg,
                 SUM(CASE WHEN kg IS NOT NULL AND kg_prev IS NOT NULL THEN 1 ELSE 0 END) AS n_dkg
          FROM par
          WHERE f_prev IS NOT NULL
          GROUP BY fecha, grp,
                 CASE WHEN lact = lact_prev AND DATEDIFF(day, f_prev, fecha) <= {MAX_GAP_INTRA_DIAS} THEN 'intra'
                      WHEN lact > lact_prev AND DATEDIFF(day, f_prev, fecha) <= {MAX_GAP_SECO_DIAS} THEN 'seco'
                      ELSE NULL END,
                 CASE WHEN scc_prev > {UMBRAL_RCS_BASE} THEN 1 ELSE 0 END,
                 CASE WHEN scc > {UMBRAL_RCS_BASE} THEN 1 ELSE 0 END,
                 CASE WHEN dim IS NULL THEN 0 WHEN dim <= 30 THEN 1 WHEN dim <= 100 THEN 2
                      WHEN dim <= 200 THEN 3 WHEN dim <= 305 THEN 4 ELSE 5 END
        )
        SELECT CONVERT(varchar(10), a.fecha, 120) AS fecha, g.Name AS grupo, g.Number AS numero,
               a.tipo, a.prev_alta, a.curr_alta, a.banda, a.vacas, a.dkg, a.n_dkg
        FROM agg a
        JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = a.grp
        JOIN AbstractGroup g ON g.OID = a.grp AND g.GCRecord IS NULL
        WHERE a.tipo IS NOT NULL
        ORDER BY a.fecha, g.Number, a.tipo
        OPTION (MAXDOP 1, FORCE ORDER, MAX_GRANT_PERCENT = 20)
    """


# --- Condición corporal (BCS) por vaca --------------------------------------
# Réplica del gráfico de DelPro "Score corporal" (cámara BCS): un punto por
# vaca (su ÚLTIMA lectura), DEL en el eje X y score 1-5 en el eje Y. Escala
# real verificada en esta base: 1,6 a 4,6 (promedio ~3,1).
#
# CURVA OBJETIVO POR DEL, no un umbral parejo para toda la lactancia. Hasta
# el 17/08/2026 esta sección usaba un mínimo/máximo fijo (2,5 a 4,25) para
# CUALQUIER vaca sea cual sea su estado de lactancia — con eso, una vaca recién
# parida en la caída fisiológica normal de condición corporal (que llega a
# ~2,75 al pico de producción, ~DEL 100) podía marcar "fuera de rango" sin
# estar mal, y una vaca a punto de secarse con 3,4 —sana para su DEL— podía no
# saltar si el máximo fijo estaba puesto más alto. La condición corporal SIEMPRE
# se lee contra dónde debería estar la vaca en SU lactancia, no contra un
# número parejo para el rodeo entero.
#
# LA CURVA ES LA QUE ESTÁ CARGADA EN DELPRO (desde el 08/12/2026, pedido del
# usuario): cada raza apunta a un modelo (`BcsBreedModelMapping`) y el modelo
# tiene, para algunos DEL, el objetivo y los límites inferior y superior
# (`BcsBreedGoals`); entre esos puntos se interpola. Los límites no tienen por
# qué ser parejos (hay modelos de DelPro con más margen de un lado).
#
# La de abajo queda SOLO de respaldo, para una base sin esas tablas: es la que
# el usuario confirmó el 17/08/2026 leída de su gráfico (±0,25), con 3,25 a los
# 300 días, igual a la que La Ponderosa tiene en DelPro.
_OBJETIVO_BCS_PUNTOS = [
    (0, 3.50),      # preparto/seca: objetivo estable, no depende del DEL
    (30, 3.00),     # caída post-parto en marcha
    (100, 2.75),    # mínimo fisiológico, pico de producción
    (200, 3.00),    # recuperación
    (300, 3.25),
    (350, 3.50),    # de vuelta al objetivo de seca, y se mantiene
]
TOLERANCIA_BCS = 0.25  # margen de la curva de referencia: objetivo ± esto
_CURVA_BCS_REFERENCIA = [(d, v, v - TOLERANCIA_BCS, v + TOLERANCIA_BCS) for d, v in _OBJETIVO_BCS_PUNTOS]

# Los puntos de la curva de cada raza, en la escala de score que el tambo tiene
# elegida en DelPro.
SQL_BCS_CURVAS = """
    SELECT m.Breed AS raza, t.ItemValue AS raza_nombre, e.DSLC AS del,
           g.GoalBcs AS objetivo, g.MinBcs AS minimo, g.MaxBcs AS maximo
    FROM BcsBreedModelMapping m
    JOIN BcsBreedGoals g ON g.BcsBreedModel = m.BcsBreedModel AND g.GCRecord IS NULL
    JOIN BcsLactationStageData e ON e.OID = g.LactationStageData AND e.GCRecord IS NULL
    LEFT JOIN TextLookupItem t ON t.OID = m.Breed
    WHERE m.GCRecord IS NULL AND g.GoalBcs IS NOT NULL AND g.MinBcs IS NOT NULL AND g.MaxBcs IS NOT NULL
      AND CAST(g.BcsScale AS nvarchar(20)) = COALESCE(
            (SELECT MIN(s.StoredValue) FROM BcsScaleSetting x JOIN AbstractSetting s ON s.OID = x.OID), '0')
    ORDER BY m.Breed, e.DSLC
"""


def _banda_bcs(dim, puntos) -> tuple:
    """(objetivo, mínimo, máximo) para ese DEL, interpolando entre los `puntos`
    [(DEL, objetivo, mínimo, máximo), …] ordenados por DEL. Antes del primero y
    después del último queda constante: no tiene sentido extrapolar una curva de
    lactancia más allá de sus puntos."""
    if dim <= puntos[0][0]:
        valores = puntos[0][1:]
    elif dim >= puntos[-1][0]:
        valores = puntos[-1][1:]
    else:
        a, b = next((a, b) for a, b in zip(puntos, puntos[1:]) if a[0] <= dim < b[0])
        parte = (dim - a[0]) / (b[0] - a[0])
        valores = [va + parte * (vb - va) for va, vb in zip(a[1:], b[1:])]
    return tuple(round(v, 3) for v in valores)


def evaluar_bcs(vacas: list[dict], filas_curva: list[dict], tolerancia: float | None = None) -> dict:
    """Anota cada vaca (`raza`, `del`, `score`) con su objetivo, sus límites y si
    está fuera, contra la curva de DelPro de SU raza (`filas_curva`: las de
    `SQL_BCS_CURVAS`; vacías = la de referencia), y arma lo que pinta la
    pantalla. Sin DEL no hay con qué comparar. Una raza sin curva usa la de la
    raza más común de la lista, que es también la que dibuja el gráfico.
    `tolerancia`: la que guardó el tambo; reemplaza los límites de DelPro por
    objetivo ± eso (el objetivo sigue siendo el de DelPro). `desvio` dice para
    qué lado está fuera: «abajo», «arriba» o None."""
    curvas, nombres = {}, {}
    for f in filas_curva:
        curvas.setdefault(f["raza"], []).append((f["del"], f["objetivo"], f["minimo"], f["maximo"]))
        nombres[f["raza"]] = f["raza_nombre"]
    for puntos in curvas.values():
        puntos.sort()
    principal = None
    if curvas:
        cuantas = collections.Counter(v["raza"] for v in vacas if v["raza"] in curvas)
        principal = cuantas.most_common(1)[0][0] if cuantas else min(curvas)
    por_defecto = curvas.get(principal, _CURVA_BCS_REFERENCIA)

    def banda(dim, puntos):
        objetivo, minimo, maximo = _banda_bcs(dim, puntos)
        if tolerancia is not None:
            minimo, maximo = round(objetivo - tolerancia, 3), round(objetivo + tolerancia, 3)
        return objetivo, minimo, maximo

    usadas = []
    for v in vacas:
        v["desvio"] = None
        if v["del"] is None:
            v["objetivo"] = v["banda_inf"] = v["banda_sup"] = v["fuera_de_rango"] = None
            continue
        puntos = curvas.get(v["raza"], por_defecto)
        if puntos not in usadas:
            usadas.append(puntos)
        v["objetivo"], v["banda_inf"], v["banda_sup"] = banda(v["del"], puntos)
        if v["score"] is not None:
            v["desvio"] = "abajo" if v["score"] < v["banda_inf"] else "arriba" if v["score"] > v["banda_sup"] else None
        v["fuera_de_rango"] = v["desvio"] is not None
    usadas = usadas or [por_defecto]
    # Hay un solo «± X» únicamente si las curvas en uso lo tienen igual en todos sus puntos.
    margenes = {round(m, 3) for puntos in usadas for _, obj, mn, mx in puntos for m in (obj - mn, mx - obj)}
    grafico = [dict(zip(("del", "objetivo", "banda_inf", "banda_sup"), (d, *banda(d, por_defecto))))
               for d in range(-30, 451, 10)]
    de_la_curva = margenes.pop() if len(margenes) == 1 else None
    return {"vacas": vacas, "curva": grafico,
            "tolerancia": de_la_curva if tolerancia is None else tolerancia,
            "tolerancia_propia": tolerancia is not None, "tolerancia_curva": de_la_curva,
            "fuente": "delpro" if curvas else "lactia",
            "raza": nombres.get(principal), "otras_curvas": len(usadas) > 1}

# Además del grupo (ver nota de sql_rcs_por_grupo), esta consulta depende de
# BcsDailyData: existe solo si el tambo tiene la cámara BCS instalada (es un
# add-on de hardware, independiente del tipo de sala). Si no está, tira
# 'Invalid object name' → db.TablaNoDisponibleError; el llamador (app.py) lo
# captura puntualmente y muestra "sin cámara BCS" en vez de reintentar para
# siempre.
#
# El DEL y la lactancia salen del último registro diario de cada vaca SIN pedir
# `IsYieldValid`: ese campo habla de la leche, no del DEL, y una recién parida
# todavía no tiene leche válida (quedaba sin DEL, o con el de la lactancia
# anterior; visto el 08/12/2026).
def sql_bcs_vacas(grupos_sql: str) -> str:
    return f"""
        WITH bcs AS (
          SELECT Animal, BcsValue, CAST(DateAndTime AS date) AS fecha,
                 ROW_NUMBER() OVER (PARTITION BY Animal ORDER BY DateAndTime DESC) AS rn
          FROM BcsDailyData
          WHERE BcsValue IS NOT NULL
        ),
        dia AS (
          SELECT ad.BasicAnimal, ad.DIM, ad.LactationNumber,
                 ROW_NUMBER() OVER (PARTITION BY ad.BasicAnimal ORDER BY ad.Date DESC) AS rn
          FROM AnimalDaily ad
          WHERE ad.GCRecord IS NULL
        )
        SELECT b.Number AS rp, g.Name AS grupo, d.DIM AS del, d.LactationNumber AS lactancia,
               bc.BcsValue AS score, CONVERT(varchar(10), bc.fecha, 120) AS fecha_score,
               CASE WHEN r.IsDryingOff = 1 THEN 'En secado' WHEN r.IsPregnant = 1 THEN 'Preñada'
                    WHEN r.IsInseminated = 1 THEN 'Inseminada' WHEN r.Animal IS NULL THEN '-'
                    ELSE 'Vacía' END AS reproductivo,
               b.Breed AS raza
        FROM bcs bc
        JOIN BasicAnimal b ON b.OID = bc.Animal
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
        LEFT JOIN dia d ON d.BasicAnimal = bc.Animal AND d.rn = 1
        LEFT JOIN AnimalReproductionInfo r ON r.Animal = bc.Animal AND r.GCRecord IS NULL
        WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0 AND bc.rn = 1
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


# --- Sección "Vista del rebaño (conductividad)" -----------------------------
# Promedio diario de conductividad relativa por grupo. >115 es sospecha de
# mastitis, así que la curva por rodeo muestra si un lote se está yendo.
def sql_conductividad_rebanio(grupos_sql: str, ancla: str | None = None) -> str:
    return f"""
        WITH ancla AS ({_sql_ancla(ancla)})
        SELECT DIA_TAMBO(s.BeginTime) AS fecha, g.Name AS grupo,
               AVG(CAST(s.RelativeConductivity AS float)) AS cond_promedio,
               SUM(CASE WHEN s.RelativeConductivity > {COND_ALTA} THEN 1 ELSE 0 END) AS vacas_altas,
               COUNT(*) AS ordenos
        FROM SessionMilkYield s CROSS JOIN ancla
        JOIN BasicAnimal b ON b.OID = s.BasicAnimal
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
        WHERE DIA_TAMBO(s.BeginTime) BETWEEN DATEADD(day, -{DIAS_CONDUCTIVIDAD}, ancla.d) AND ancla.d
          AND s.RelativeConductivity IS NOT NULL AND b.Number > 0
        GROUP BY DIA_TAMBO(s.BeginTime), g.Name
        ORDER BY fecha, grupo
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """

# --- Índice de atención (PROPIO, no es el score Chi) ------------------------
# Datos crudos por vaca de los últimos días: producción real vs. esperada,
# conductividad, y la referencia de los 7 días previos. Con esto se arma en
# Python el índice (ver calcular_atencion), para poder explicar cada motivo.
DIAS_ATENCION = 3          # días COMPLETOS de ordeño a mirar hacia atrás
def sql_atencion_datos(grupos_sql: str, ancla: str | None = None) -> str:
    return f"""
        WITH ancla AS ({_sql_ancla(ancla)}),
        reciente AS (
          SELECT s.BasicAnimal,
                 SUM(s.TotalYield) AS kg_real,
                 SUM(s.ExpectedYield) AS kg_esperado,
                 MAX(s.RelativeConductivity) AS cond_max,
                 AVG(CAST(s.RelativeConductivity AS float)) AS cond_prom,
                 MAX(s.BeginTime) AS ultimo_ordeno,
                 COUNT(*) AS ordenos
          FROM SessionMilkYield s CROSS JOIN ancla
          -- Solo días COMPLETOS: el último día cargado suele estar a medio ordeñar
          -- y compararlo contra la expectativa del día entero da caídas falsas.
          WHERE DIA_TAMBO(s.BeginTime) BETWEEN DATEADD(day, -{DIAS_ATENCION - 1}, ancla.d) AND ancla.d
            AND s.TotalYield IS NOT NULL
          GROUP BY s.BasicAnimal
        ),
        dia AS (
          SELECT ad.BasicAnimal, ad.TotalYield AS kg_dia, ad.AvgYieldPrev7d AS kg_prev7,
                 ad.DIM, ad.LactationNumber,
                 ROW_NUMBER() OVER (PARTITION BY ad.BasicAnimal ORDER BY ad.Date DESC) AS rn
          FROM AnimalDaily ad CROSS JOIN ancla
          WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1 AND ad.TotalYield > 0
            AND ad.Date BETWEEN DATEADD(day, -10, ancla.d) AND ancla.d
        )
        SELECT b.Number AS rp, g.Name AS grupo, d.DIM AS del, d.LactationNumber AS lactancia,
               r.kg_real, r.kg_esperado, r.cond_max, r.cond_prom, r.ordenos,
               d.kg_dia, d.kg_prev7,
               CONVERT(varchar(16), r.ultimo_ordeno, 120) AS ultimo_ordeno
        FROM reciente r
        JOIN BasicAnimal b ON b.OID = r.BasicAnimal
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
        LEFT JOIN dia d ON d.BasicAnimal = r.BasicAnimal AND d.rn = 1
        WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


def calcular_atencion(columns, rows, top: int = TOP_ATENCION) -> list:
    """Índice de atención PROPIO (0-10), con el motivo de cada punto.

    No reproduce el score del add-on Chi (su cálculo es interno y no está en
    la base): usa las señales que el propio reporte declara, con pesos
    elegidos acá. Sirve para priorizar a qué vaca mirar, pero sus números no
    son comparables con los del reporte original.
    """
    idx = {c: i for i, c in enumerate(columns)}
    fichas = []
    for r in rows:
        motivos, score = [], 0.0

        # 1) Produce menos de lo esperado para su curva de lactancia.
        real, esperado = r[idx["kg_real"]], r[idx["kg_esperado"]]
        pct_esperado = None
        if real is not None and esperado:
            pct_esperado = round(100 * real / esperado)
            if pct_esperado < 85:
                # cada 10 puntos por debajo de 85% suma ~1 punto (tope 4)
                score += min((85 - pct_esperado) / 10.0, 4.0)
                motivos.append("Caída de leche")

        # 2) Conductividad alta: sospecha de mastitis.
        cond = r[idx["cond_max"]]
        if cond and cond > COND_ALTA:
            score += min((cond - COND_ALTA) / 10.0, 3.0)
            motivos.append("Conductividad")

        # 3) Viene cayendo respecto de su propio promedio de los 7 días previos.
        kg_dia, kg_prev7 = r[idx["kg_dia"]], r[idx["kg_prev7"]]
        caida_pct = None
        if kg_dia is not None and kg_prev7:
            caida_pct = round(100 * (kg_dia - kg_prev7) / kg_prev7)
            if caida_pct < -15:
                score += min(abs(caida_pct + 15) / 10.0, 3.0)
                motivos.append("Tendencia de caída de leche")

        if not motivos:
            continue
        fichas.append({
            "rp": r[idx["rp"]], "grupo": r[idx["grupo"]], "del": r[idx["del"]],
            "lactancia": r[idx["lactancia"]], "score": round(score, 2),
            "motivos": motivos, "pct_esperado": pct_esperado, "caida_pct": caida_pct,
            "conductividad": round(cond) if cond else None,
            "kg_dia": round(kg_dia, 1) if kg_dia is not None else None,
            "ultimo_ordeno": r[idx["ultimo_ordeno"]],
        })
    fichas.sort(key=lambda f: -f["score"])
    return fichas[:top]


# --- Atención vacas v2: índice multi-sistema EXPERIMENTAL -------------------
# Construido y afinado en una sesión de trabajo con backtest contra 568 casos
# reales de mastitis y 79 de metritis de este mismo tambo (3 meses). Quedó
# demostrado que las señales individuales SÍ son reales (caída de leche vs el
# propio baseline, LowYieldAlarm, ConductivityAlarm, BCS para metritis), pero
# la comparación rigurosa (igual % de falsos positivos) mostró que combinarlas
# en un único score, con la fórmula que se probó, NO supera de forma
# concluyente al índice simple de abajo. Por eso se muestra separado y
# rotulado como EXPERIMENTAL — el objetivo es validarlo con evidencia real de
# campo (¿las vacas que marca son las que el veterinario/operario también
# encuentran?), no reemplazar el índice de arriba todavía.
#
# Ventanas: R = últimos 3 días (incluye hoy) · B = 3 días de referencia, con
# 4 días de hueco antes de R (así el propio proceso de la enfermedad no
# contamina el baseline). Es la misma ventana con la que se midió el lift
# de 4,16x en el backtest.
#
# De las señales de acá, SOLO DOS son propias del controlador de una rotativa:
# LowYieldAlarm y ConductivityAlarm (tabla CMSMilkYield). El resto (caída de
# leche, ratio esperado y conductividad de sesión, de SessionMilkYield; BCS,
# de BcsDailyData) sale de tablas comunes a cualquier tipo de sala. Por eso
# `con_alarmas_rotativa` gatilla SOLO esas dos columnas — en sala convencional
# se arma la misma consulta con `CAST(NULL AS bit)` en su lugar, en vez de
# tirar `db.TablaNoDisponibleError` para el índice entero como pasaba antes.
# El filtro de grupos ahora sí usa `_grupos_subquery` como el resto del
# módulo (antes hardcodeaba `CMSGroupMilkSetting`, que tampoco existe en
# convencional) — ver api_salud_atencion_v2 en app.py para quién decide
# `con_alarmas_rotativa` (tambos.tipo_sala(tambo) == "rotativa").
#
# `con_bcs` es el MISMO caso, para OTRA tabla: `BcsDailyData` existe solo si
# el tambo tiene la cámara BCS instalada, y eso NO depende del tipo de sala
# (ver la nota de `sql_bcs_vacas`) — San José (convencional, sin cámara) lo
# dejó en evidencia: sin este `if`, faltar esa UNA tabla tiraba
# `TablaNoDisponibleError` para el índice ENTERO, aunque caída de leche y
# conductividad —lo que sí tiene esa base— estuvieran perfectas. `app.py`
# decide `con_bcs` chequeando `OBJECT_ID('BcsDailyData')` una vez por proceso
# (ver `_tiene_bcs_de`), no por tipo de sala.
def sql_atencion_v2(grupos_sql: str, con_alarmas_rotativa: bool, con_bcs: bool = True, ancla: str | None = None) -> str:
    if con_alarmas_rotativa:
        columnas_alarma = "c.LowYieldAlarm, c.ConductivityAlarm"
        join_alarma = "JOIN CMSMilkYield c ON c.OID = s.OID"
    else:
        columnas_alarma = ("CAST(NULL AS bit) AS LowYieldAlarm, "
                            "CAST(NULL AS bit) AS ConductivityAlarm")
        join_alarma = ""
    if con_bcs:
        cte_bcs = """,
        bcs AS (
          SELECT Animal, TrendValueFourWeeks, TrendValueTwoWeeks,
                 ROW_NUMBER() OVER (PARTITION BY Animal ORDER BY DateAndTime DESC) AS rn
          FROM BcsDailyData CROSS JOIN ancla
          WHERE DateAndTime >= DATEADD(day, -10, ancla.d)     -- desde el ancla y no desde hoy: si no, atrasada la base se pierde
        )"""
        columnas_bcs = "bc.TrendValueFourWeeks, bc.TrendValueTwoWeeks"
        join_bcs = "LEFT JOIN bcs bc ON bc.Animal = a.BasicAnimal AND bc.rn = 1"
    else:
        cte_bcs = ""
        columnas_bcs = ("CAST(NULL AS float) AS TrendValueFourWeeks, "
                        "CAST(NULL AS float) AS TrendValueTwoWeeks")
        join_bcs = ""
    return f"""
        WITH ancla AS ({_sql_ancla(ancla)}),
        ses AS (
          SELECT s.BasicAnimal,
                 CASE WHEN DIA_TAMBO(s.BeginTime) BETWEEN DATEADD(day, -2, ancla.d) AND ancla.d THEN 'R'
                      WHEN DIA_TAMBO(s.BeginTime) BETWEEN DATEADD(day, -9, ancla.d) AND DATEADD(day, -7, ancla.d) THEN 'B'
                 END AS ventana,
                 s.TotalYield, s.ExpectedYield, s.RelativeConductivity, s.MaxBlood,
                 {columnas_alarma}
          FROM SessionMilkYield s CROSS JOIN ancla
          {join_alarma}
          JOIN BasicAnimal b ON b.OID = s.BasicAnimal
          JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
          WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0
            AND s.BeginTime >= DESDE_CORTE(DATEADD(day, -9, ancla.d)) AND DIA_TAMBO(s.BeginTime) <= ancla.d
        ),
        agg AS (
          SELECT BasicAnimal,
            COUNT(CASE WHEN ventana = 'R' THEN 1 END) AS n_ses_r,
            AVG(CASE WHEN ventana = 'R' THEN TotalYield END) AS kg_r,
            COUNT(CASE WHEN ventana = 'B' THEN 1 END) AS n_ses_b,
            AVG(CASE WHEN ventana = 'B' THEN TotalYield END) AS kg_b,
            AVG(CASE WHEN ventana = 'R' THEN CAST(LowYieldAlarm AS float) END) AS tasa_lya_r,
            AVG(CASE WHEN ventana = 'B' THEN CAST(LowYieldAlarm AS float) END) AS tasa_lya_b,
            AVG(CASE WHEN ventana = 'R' AND ExpectedYield >= 1 THEN TotalYield / ExpectedYield END) AS ratio_r,
            AVG(CASE WHEN ventana = 'B' AND ExpectedYield >= 1 THEN TotalYield / ExpectedYield END) AS ratio_b,
            MAX(CASE WHEN ventana = 'R' AND RelativeConductivity > 0 THEN RelativeConductivity END) AS cond_max_r,
            MAX(CASE WHEN ventana = 'B' AND RelativeConductivity > 0 THEN RelativeConductivity END) AS cond_max_b,
            MAX(CASE WHEN ventana = 'R' THEN MaxBlood END) AS blood_max_r,
            AVG(CASE WHEN ventana = 'B' THEN CAST(MaxBlood AS float) END) AS blood_avg_b,
            SUM(CASE WHEN ventana = 'R' AND ConductivityAlarm = 1 THEN 1 ELSE 0 END) AS n_alarmas_r
          FROM ses
          WHERE ventana IS NOT NULL
          GROUP BY BasicAnimal
        ){cte_bcs},
        dia AS (
          SELECT ad.BasicAnimal, ad.DIM, ad.LactationNumber,
                 ROW_NUMBER() OVER (PARTITION BY ad.BasicAnimal ORDER BY ad.Date DESC) AS rn
          FROM AnimalDaily ad CROSS JOIN ancla
          WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1
            AND ad.Date BETWEEN DATEADD(day, -15, ancla.d) AND ancla.d
        )
        SELECT b.Number AS rp, g.Name AS grupo, d.DIM AS del, d.LactationNumber AS lactancia,
               a.n_ses_r, a.kg_r, a.n_ses_b, a.kg_b, a.tasa_lya_r, a.tasa_lya_b,
               a.ratio_r, a.ratio_b, a.cond_max_r, a.cond_max_b, a.blood_max_r, a.blood_avg_b,
               a.n_alarmas_r, {columnas_bcs},
               pd.FatherId AS padre, pd.MotherId AS madre
        FROM agg a
        JOIN BasicAnimal b ON b.OID = a.BasicAnimal
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        LEFT JOIN dia d ON d.BasicAnimal = a.BasicAnimal AND d.rn = 1
        {join_bcs}
        -- Padre de la vaca, para el riesgo genético (ver genetica.py). LEFT
        -- JOIN: 76 de 7.314 vacas activas no tienen padre cargado y NO deben
        -- desaparecer del índice por eso -- salen sin dato genético, nada más.
        LEFT JOIN PedigreeInfo pd ON pd.OID = b.PedigreeInfo
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 25)
    """


def _clip(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


# Cuánto puede mover la genética el ORDEN de la lista, en puntos de score
# (que va de 0 a 10). Con 0,3 un riesgo genético del 100% adelanta a la vaca
# como máximo 0,3 puntos: alcanza para desempatar entre vacas que hoy dan una
# señal parecida, y no alcanza para tapar una diferencia real de evidencia.
#
# POR QUÉ TAN POCO, y por qué NO entra al score:
#   * La heredabilidad de estos rasgos es baja (mastitis ~0,03-0,12), y del
#     catálogo solo se conoce al PADRE: la mitad de la genética de la vaca.
#   * La genética NO CAMBIA día a día. Si pesara fuerte, las mismas vacas
#     encabezarían la lista para siempre pase lo que pase, y "Atención vacas"
#     dejaría de servir para lo único que sirve: decir a quién mirar HOY.
#   * El umbral de entrada (score >= 2.0) se aplica al score CRUDO, antes del
#     ajuste: la genética nunca mete una vaca a la lista, solo reordena las que
#     ya entraron por evidencia propia.
# El `score` que se muestra y se compara con el backtest queda intacto.
PESO_GENETICA = 0.3


def _texto_herencia(gen, padre, madre) -> str:
    """Explicación en criollo del riesgo heredado, diciendo con qué ramas se
    calculó — para que no se lea un "solo padre" como si fuera padre+madre."""
    if not gen or gen.get("riesgo") is None:
        falta = []
        if not padre:
            falta.append("padre")
        if not madre:
            falta.append("madre")
        if falta:
            return f"Sin {' ni '.join(falta)} cargado en DelPro."
        return (f"Ni el padre ({padre}) está en el catálogo de toros, ni la madre "
                f"(RP {madre}) tiene historia clínica registrada.")
    partes = [f"{gen['riesgo']} sobre 100 ({gen['ramas']})"]
    if gen.get("riesgo_padre") is not None:
        partes.append(f"padre {padre}: {round(gen['riesgo_padre'])}")
    if gen.get("riesgo_madre") is not None:
        det = f"madre RP {gen['madre_rp']}: {round(gen['riesgo_madre'])}"
        m, t = gen.get("madre_mastitis") or 0, gen.get("madre_metritis") or 0
        if m or t:
            det += f" ({m} mastitis, {t} metritis en {gen.get('madre_anios')} años)"
        else:
            det += " (sin enfermedades registradas)"
        partes.append(det)
    return " · ".join(partes)


def calcular_atencion_v2(columns, rows, top: int = TOP_ATENCION,
                         genetica_fn=None) -> list:
    """Índice EXPERIMENTAL multi-sistema (UBRE / METABÓLICO / SISTÉMICO), ver
    la nota arriba de sql_atencion_v2. Score 0-10 por sistema (noisy-OR), se
    muestra el peor sistema y la evidencia de cada uno en criollo.

    `genetica_fn(padre) -> dict | None`: riesgo genético del padre de la vaca
    (ver `genetica.de_toro`). Se inyecta desde app.py para no acoplar este
    módulo a la lectura del Excel. None = sin genética, y el índice queda
    exactamente como antes. Ver `PESO_GENETICA` para qué hace y qué NO hace."""
    idx = {c: i for i, c in enumerate(columns)}
    fichas = []
    for r in rows:
        g = lambda campo: r[idx[campo]]  # noqa: E731

        e_terms = []
        kg_r, kg_b = g("kg_r"), g("kg_b")
        if kg_r is not None and kg_b:
            drop_pct = 100 * (kg_r - kg_b) / kg_b
            e_terms.append(("Caída de leche", _clip((-drop_pct - 6) / 16), drop_pct,
                             f"{kg_r:.1f} kg/ordeño (venía en {kg_b:.1f}, {drop_pct:+.0f}%)"))
        tasa_r, tasa_b = g("tasa_lya_r"), g("tasa_lya_b")
        if (g("n_ses_r") and g("n_ses_r") >= 2 and g("n_ses_b") and g("n_ses_b") >= 2
                and tasa_r is not None and tasa_b is not None):
            # tasa_lya_* viene NULL en sala convencional (no tiene CMSMilkYield,
            # ver sql_atencion_v2) — se excluye el término, nunca se trata como
            # evidencia negativa, mismo criterio que el resto del motor.
            e_lya = _clip((tasa_r - max(tasa_b, 0.05) - 0.05) / 0.35)
            e_terms.append(("Alarma de bajo rendimiento", e_lya, tasa_r,
                             f"{round(tasa_r * g('n_ses_r'))} de {g('n_ses_r')} ordeños con alarma"))
        ratio_r, ratio_b = g("ratio_r"), g("ratio_b")
        if ratio_r is not None and ratio_b:
            e_exp = _clip((0.93 * ratio_b - ratio_r) / (0.20 * ratio_b))
            e_terms.append(("Por debajo de lo esperado", e_exp, ratio_r,
                             f"{round(100*ratio_r)}% de lo esperado (su normal: {round(100*ratio_b)}%)"))
        E_LECHE, motivo_leche = None, None
        if e_terms:
            e_terms.sort(key=lambda t: -t[1])
            E_LECHE = min(1.0, e_terms[0][1] + 0.15 * sum(1 for t in e_terms[1:] if t[1] >= 0.40))
            motivo_leche = e_terms[0]

        def noisy_or(pares):
            disp = [(p, e) for p, e in pares if e is not None]
            if not disp:
                return None
            prod = 1.0
            for p, e in disp:
                prod *= (1 - p * e)
            return 10 * (1 - prod)

        cond_max_r, cond_max_b = g("cond_max_r"), g("cond_max_b")
        e_cond = None
        motivos_ubre = []
        if cond_max_r:
            e_abs = _clip((cond_max_r - 112) / 13)
            e_rel = _clip((cond_max_r - (cond_max_b or cond_max_r) - 5) / 10)
            e_cond = max(e_abs, e_rel)
            if e_cond > 0.3:
                motivos_ubre.append(("Conductividad alta", e_cond,
                                      f"pico de {round(cond_max_r)} (su normal: {round(cond_max_b) if cond_max_b else '—'})"))
        n_alarmas = g("n_alarmas_r")
        e_alarm = min(1.0, (n_alarmas or 0) / 2)
        if e_alarm > 0.3:
            motivos_ubre.append(("Alarma de conductividad del equipo", e_alarm,
                                  f"{n_alarmas} ordeño(s) con alarma en 3 días"))
        if E_LECHE and E_LECHE > 0.3:
            motivos_ubre.append((motivo_leche[0], 0.20 * E_LECHE, motivo_leche[3]))
        S_ubre = noisy_or([(0.35, e_alarm), (0.35, e_cond), (0.20, E_LECHE)])

        trend4, trend2 = g("TrendValueFourWeeks"), g("TrendValueTwoWeeks")
        e_bcs, motivo_bcs = None, None
        if trend4 is not None:
            e_bcs = _clip((-trend4 - 0.15) / 0.35)
            motivo_bcs = f"perdió {abs(trend4):.2f} puntos de condición en 4 semanas"
        elif trend2 is not None:
            e_bcs = _clip((-trend2 - 0.10) / 0.25)
            motivo_bcs = f"perdió {abs(trend2):.2f} puntos de condición en 2 semanas"
        S_metab = noisy_or([(0.40, e_bcs), (0.20, E_LECHE)])

        # Ordeños perdidos: contra el PROPIO historial de la vaca (n_ses_b, la
        # misma ventana de 3 días de referencia), no un número fijo -- este
        # tambo ordeña 3 veces/día, otro tambo podría ordeñar 2.
        e_s2, n_esperado = None, None
        n_ses_b = g("n_ses_b")
        if n_ses_b and n_ses_b >= 2:
            n_esperado = n_ses_b
            e_s2 = _clip((n_ses_b - (g("n_ses_r") or 0) - 1) / 3)
        S_sist = noisy_or([(0.55, E_LECHE), (0.35, e_s2)])

        candidatos = {"UBRE": S_ubre, "METABÓLICO": S_metab, "GENERAL": S_sist}
        candidatos = {k: v for k, v in candidatos.items() if v is not None}
        if not candidatos:
            continue
        sistema_principal = max(candidatos, key=candidatos.get)
        score = candidatos[sistema_principal]
        if score < 2.0:
            continue

        motivos = []
        if sistema_principal == "UBRE":
            motivos = [{"texto": t[0] + ": " + t[2]} for t in
                       sorted(motivos_ubre, key=lambda x: -x[1])[:3]]
        elif sistema_principal == "METABÓLICO" and motivo_bcs:
            motivos = [{"texto": "Caída de condición corporal: " + motivo_bcs}]
            if E_LECHE and E_LECHE > 0.3:
                motivos.append({"texto": motivo_leche[0] + ": " + motivo_leche[3]})
        elif sistema_principal == "GENERAL":
            motivos = []
            if motivo_leche:
                motivos.append({"texto": motivo_leche[0] + ": " + motivo_leche[3]})
            if e_s2 and e_s2 > 0.3:
                motivos.append({"texto": f"Faltó a ordeños: {g('n_ses_r') or 0} de ~{n_esperado} esperados en 3 días (su normal)"})
        if not motivos:
            continue

        # Riesgo genético del padre: CONTEXTO, no evidencia de hoy. No entra al
        # score (que ya quedó fijado arriba, y el umbral de entrada ya se
        # aplicó), solo desplaza el orden hasta PESO_GENETICA puntos.
        padre = g("padre") if "padre" in idx else None
        padre = padre.strip() if isinstance(padre, str) else None
        madre = g("madre") if "madre" in idx else None
        madre = madre.strip() if isinstance(madre, str) else None
        # `genetica_fn(padre, madre)` -> riesgo heredado combinado (mitad
        # padre por catálogo genético, mitad madre por su historia clínica).
        # Ver herencia.py; app.py es quien arma la función.
        gen = genetica_fn(padre, madre) if genetica_fn and (padre or madre) else None
        riesgo_gen = gen.get("riesgo") if gen else None

        # --- Desglose para los vúmetros de la tarjeta -----------------------
        # Cada término con su evidencia 0-1, el valor crudo en criollo, y a qué
        # sistema(s) alimenta con qué peso. Es EXACTAMENTE lo que ya se usó
        # arriba para calcular: acá no se recalcula nada, solo se expone, para
        # que la pantalla pueda mostrar de dónde sale el score en vez de un
        # número suelto. `evidencia: None` = sin dato (no es evidencia cero).
        por_label = {t[0]: t for t in e_terms}

        def _p(clave, label, ev, texto, sistemas, sin_dato):
            return {"clave": clave, "label": label,
                    "evidencia": round(ev, 3) if ev is not None else None,
                    "texto": texto if ev is not None else sin_dato,
                    "sistemas": sistemas}

        def _sub(clave, label, sin_dato):
            """Sub-término de leche: no alimenta un sistema directo, primero se
            combina en `E_LECHE` (ver más abajo) y ESE va a los sistemas."""
            t = por_label.get(label)
            p = _p(clave, label, t[1] if t else None, t[3] if t else None, {}, sin_dato)
            p["via"] = "leche"
            return p

        parametros = [
            _sub("leche_caida", "Caída de leche",
                 "Sin dato: falta el promedio reciente o el de referencia."),
            _sub("leche_alarma", "Alarma de bajo rendimiento",
                 "No disponible en esta sala (es del controlador de la rotativa)."),
            _sub("leche_esperada", "Por debajo de lo esperado",
                 "Sin dato: no hay producción esperada para comparar."),
            _p("leche", "Evidencia de leche (combinada)", E_LECHE,
               (motivo_leche[3] if motivo_leche else None),
               {"UBRE": 0.20, "METABÓLICO": 0.20, "GENERAL": 0.55},
               "Sin ninguna señal de leche disponible."),
            _p("conductividad", "Conductividad", e_cond,
               (f"pico de {round(cond_max_r)}"
                + (f" (su normal: {round(cond_max_b)})" if cond_max_b else "")) if cond_max_r else None,
               {"UBRE": 0.35}, "Sin lectura de conductividad en la ventana."),
            _p("alarma_equipo", "Alarma de conductividad del equipo",
               e_alarm if n_alarmas is not None else None,
               f"{n_alarmas or 0} ordeño(s) con alarma en 3 días",
               {"UBRE": 0.35}, "No disponible en esta sala."),
            _p("bcs", "Condición corporal (BCS)", e_bcs, motivo_bcs,
               {"METABÓLICO": 0.40},
               "Sin cámara BCS o sin lectura reciente."),
            _p("ordenos_perdidos", "Ordeños perdidos", e_s2,
               (f"{g('n_ses_r') or 0} de ~{n_esperado} esperados en 3 días"
                if n_esperado else None),
               {"GENERAL": 0.35}, "Sin historial suficiente para saber su normal."),
            # La herencia va última y marcada `contexto`: NO entra al score.
            {"clave": "genetica", "label": "Riesgo heredado (padre + madre)",
             "evidencia": round(riesgo_gen / 100.0, 3) if riesgo_gen is not None else None,
             "texto": _texto_herencia(gen, padre, madre),
             "sistemas": {}, "contexto": True},
        ]

        fichas.append({
            "rp": g("rp"), "grupo": g("grupo"), "del": g("del"), "lactancia": g("lactancia"),
            "score": round(score, 1), "sistema": sistema_principal, "motivos": motivos,
            "S_ubre": round(S_ubre, 1) if S_ubre is not None else None,
            "S_metab": round(S_metab, 1) if S_metab is not None else None,
            "S_sist": round(S_sist, 1) if S_sist is not None else None,
            "padre": padre,
            "madre": madre,
            "riesgo_genetico": riesgo_gen,
            "riesgo_padre": gen.get("riesgo_padre") if gen else None,
            "riesgo_madre": gen.get("riesgo_madre") if gen else None,
            "ramas_herencia": gen.get("ramas") if gen else None,
            "detalle_padre": gen.get("detalle_padre") if gen else [],
            "detalle_madre": gen.get("detalle_madre") if gen else [],
            "parametros": parametros,
            # True = el riesgo sale de datos FICTICIOS de prueba. La pantalla
            # TIENE que decirlo: nadie puede descartar una vaca por esto.
            "_orden": score + PESO_GENETICA * (riesgo_gen / 100.0 if riesgo_gen is not None else 0),
        })
    # Se ordena por el score ajustado, pero el que se muestra es el crudo.
    fichas.sort(key=lambda f: -f["_orden"])
    for f in fichas:
        del f["_orden"]
    return fichas[:top]


# --- Sección "Estadística de producción de leche" ---------------------------
# Producción por ordeño de cada rodeo, día por día, para calcular después en
# Python la tendencia (día vs día anterior) y comparar semanas.
def sql_produccion_por_rodeo(grupos_sql: str, ancla: str | None = None) -> str:
    return f"""
        WITH ancla AS ({_sql_ancla(ancla)})
        SELECT DIA_TAMBO(s.BeginTime) AS fecha, g.Name AS grupo,
               AVG(s.TotalYield) AS kg_por_ordeno,
               AVG(CAST(s.RelativeConductivity AS float)) AS cond_promedio,
               COUNT(*) AS ordenos
        FROM SessionMilkYield s CROSS JOIN ancla
        JOIN BasicAnimal b ON b.OID = s.BasicAnimal
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        JOIN ({_grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
        WHERE DIA_TAMBO(s.BeginTime) BETWEEN DATEADD(day, -{DIAS_CONDUCTIVIDAD}, ancla.d) AND ancla.d
          AND s.TotalYield > 0 AND b.Number > 0
        GROUP BY DIA_TAMBO(s.BeginTime), g.Name
        ORDER BY fecha, grupo
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """

DIAS_DETALLE_RODEO = 6     # días sueltos que se muestran antes de los promedios


def _variacion_pct(actual, previo):
    if actual is None or not previo:
        return None
    return round(100 * (actual - previo) / previo, 1)


def resumen_por_rodeo(columns, rows) -> list:
    """Arma la tabla "Estadística de producción de leche": por cada rodeo, la
    producción por ordeño de los últimos días sueltos + los promedios de los 7
    más recientes y de los 7 anteriores a esos, cada uno con su variación.

    La variación se calcula contra el período inmediatamente anterior de la
    misma duración (día vs. día anterior, semana vs. semana previa), que es la
    lectura útil: "¿venimos mejor o peor que recién?".

    `periodo` es lo que se lee en la pantalla y dice fechas: los datos pueden ser
    de hace días y «Ayer» querría decir otra cosa para quien lo lee."""
    idx = {c: i for i, c in enumerate(columns)}
    por_grupo: dict = {}
    for r in rows:
        g = r[idx["grupo"]]
        por_grupo.setdefault(g, {})[str(r[idx["fecha"]])[:10]] = {
            "kg": r[idx["kg_por_ordeno"]], "cond": r[idx["cond_promedio"]],
            "ordenos": r[idx["ordenos"]],
        }

    salida = []
    for grupo, dias in sorted(por_grupo.items()):
        # Se descartan los días a medio cargar (el último día suele tener solo
        # una parte de los ordeños): mezclarlos daría tendencias falsas, como
        # un +10% que en realidad es "todavía no terminó de ordeñarse el día".
        cuentas = sorted(d["ordenos"] or 0 for d in dias.values())
        if cuentas:
            tipico = cuentas[len(cuentas) // 2]
            dias = {f: d for f, d in dias.items()
                    if (d["ordenos"] or 0) >= tipico * 0.6}
        if not dias:
            continue
        fechas = sorted(dias, reverse=True)
        filas = []
        # Días sueltos, cada uno comparado con el día anterior.
        for i, f in enumerate(fechas[:DIAS_DETALLE_RODEO]):
            hoy_d, ayer_d = dias[f], dias.get(fechas[i + 1]) if i + 1 < len(fechas) else None
            filas.append({
                "periodo": veredicto_baja.fecha_corta(f), "fecha": f,
                "kg_por_ordeno": round(hoy_d["kg"], 2) if hoy_d["kg"] is not None else None,
                "ordenos": hoy_d["ordenos"],
                "var_leche": _variacion_pct(hoy_d["kg"], ayer_d["kg"] if ayer_d else None),
                "var_cond": _variacion_pct(hoy_d["cond"], ayer_d["cond"] if ayer_d else None),
            })

        # Promedios semanales (última semana vs. la previa).
        def _prom(lista, clave):
            vals = [dias[f][clave] for f in lista if dias[f][clave] is not None]
            return sum(vals) / len(vals) if vals else None

        def _rotulo(lista):          # `lista` va de la fecha más nueva a la más vieja
            nueva = veredicto_baja.fecha_corta(lista[0])
            return f"Promedio {nueva}" if len(lista) == 1 else f"Promedio {veredicto_baja.fecha_corta(lista[-1])} a {nueva}"

        sem1, sem2 = fechas[:7], fechas[7:14]
        if sem1:
            filas.append({
                "periodo": _rotulo(sem1), "fecha": None,
                "kg_por_ordeno": round(_prom(sem1, "kg"), 2) if _prom(sem1, "kg") else None,
                "ordenos": None,
                "var_leche": _variacion_pct(_prom(sem1, "kg"), _prom(sem2, "kg")),
                "var_cond": _variacion_pct(_prom(sem1, "cond"), _prom(sem2, "cond")),
            })
        if sem2:
            sem3 = fechas[14:21]
            filas.append({
                "periodo": _rotulo(sem2), "fecha": None,
                "kg_por_ordeno": round(_prom(sem2, "kg"), 2) if _prom(sem2, "kg") else None,
                "ordenos": None,
                "var_leche": _variacion_pct(_prom(sem2, "kg"), _prom(sem3, "kg")),
                "var_cond": _variacion_pct(_prom(sem2, "cond"), _prom(sem3, "cond")),
            })
        # La serie completa, para los gráficos (los mismos días que la tabla: sin los que están a medio cargar).
        serie = [{"fecha": f, "kg": None if dias[f]["kg"] is None else round(dias[f]["kg"], 2),
                  "cond": None if dias[f]["cond"] is None else round(dias[f]["cond"], 1), "ordenos": dias[f]["ordenos"]}
                 for f in reversed(fechas)]
        salida.append({"grupo": grupo, "filas": filas, "serie": serie})
    return salida
