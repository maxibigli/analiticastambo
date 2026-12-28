# -*- coding: utf-8 -*-
"""Adaptador de la interfaz de `salas/__init__.py` para la rotativa: son
funciones que YA EXISTEN en `rutina.py`/`resumen.py`, de antes de que hubiera
más de un tipo de sala. Este módulo no agrega lógica, solo las expone bajo el
nombre común — así el comportamiento de La Ponderosa no cambia ni un bit."""
import dia_tambo
import flujos
import resumen
import rutina

NOMBRE = "Rotativa"

# La calificación del ordeño de esta sala (ver `calificacion.py`). Sin «flujo»: `rutina.sql_rutina` no trae la curva, así
# que acá nunca puntúa y ofrecerle un peso no serviría de nada. Sin tolerancias de sala parada: son de las salas de tandas.
PESOS = rutina.PESOS
UMBRAL_PREP_S = rutina.UMBRAL_PREP_S
COMPONENTES_CALIFICACION = [
    ("prep_90s", "Colocación"),
    ("identificacion", "Vacas identificadas"),
    ("lerdas", "Sin vacas lerdas"),
    ("manejo_corral", "Manejo de corral (entrada fluida)"),
    ("entre_grupos", "Sin tiempos muertos entre grupos"),
    ("mezcla_rodeos", "Sin mezcla de rodeos"),
    ("ocupacion", "Ocupación de la plataforma"),
    ("paradas_rotativa", "Enganche manual de pezonera"),
]
TOLERANCIAS = []


def sql_grupos() -> str:
    return rutina.SQL_GRUPOS


def sql_grupos_resumen(dias: int = 30) -> str:
    # La rotativa no necesita un umbral por producción: `sql_grupos()` ya da
    # la lista correcta vía CMSGroupMilkSetting. Se expone igual para que el
    # llamador no necesite un `if` por tipo de sala.
    return rutina.SQL_GRUPOS


def sql_ordenos_por_dia() -> str:
    return rutina.SQL_ORDENOS_POR_DIA


def sql_duraciones_dia(dias: int = 7) -> str:
    # La rotativa arma "Duraciones de ordeño" con el mismo caché por día que
    # ya usan Rutina/Evolución (ver `_refresh_rutina_async` en app.py) —no
    # necesita una consulta propia como la convencional. Se deja declarada acá
    # solo por completitud de la interfaz; app.py sigue con su camino actual
    # para este tipo de sala.
    raise NotImplementedError(
        "La rotativa arma duraciones desde el caché de rutina, no desde una "
        "consulta propia — ver api_resumen_duraciones en app.py.")


def armar_duraciones(filas: list, dias: int = 7) -> dict:
    raise NotImplementedError("Ver sql_duraciones_dia.")


def cantidad_puestos(tambo: str) -> int:
    return rutina.PUESTOS_ROTATIVA


def sql_rutina(fecha: str) -> str:
    return rutina.sql_rutina(fecha)


def analizar_dia(tambo: str, columns, rows, fecha: str, grupos=None, pesos=None,
                 max_sesiones=None, nombres=None, umbral_prep_s=None,
                 identificacion_pct=None, pesos_incidentes=None) -> dict:
    # `tambo` no hace falta acá — está en la firma solo para que coincida con
    # la interfaz común (ver salas/convencional.py). `identificacion_pct` SÍ
    # se usa acá: `rutina.sql_rutina` todavía filtra `IDTime IS NOT NULL`
    # (a diferencia de `sql_rendimiento`, que ya se corrigió) y por eso
    # `sin_identificar` daba siempre 0 por sesión — mismo síntoma que tenía
    # convencional, mismo arreglo (ver `app.py::_identificacion_pct_de`).
    # `pesos_incidentes`: None cae a `rutina.PESOS_INCIDENTES`, hecho para
    # esta sala (incluye "retiradas_forzadas").
    return rutina.analizar_dia(columns, rows, fecha, grupos, pesos, max_sesiones, nombres,
                               umbral_prep_s=umbral_prep_s,
                               identificacion_pct=identificacion_pct,
                               pesos_incidentes=pesos_incidentes, corte=dia_tambo.hora(tambo))


def resumen_dia(tambo: str, columns, rows, fecha: str, grupos=None, pesos=None,
                max_sesiones=None, nombres=None, umbral_prep_s=None,
                identificacion_pct=None, pesos_incidentes=None):
    return rutina.resumen_dia(columns, rows, fecha, grupos, pesos, max_sesiones, nombres,
                              umbral_prep_s=umbral_prep_s,
                              identificacion_pct=identificacion_pct,
                              pesos_incidentes=pesos_incidentes, corte=dia_tambo.hora(tambo))


# La curva de flujo YA viene en kg/min en `CMSMilkYield`, así que no hay que
# escalar nada. La constante existe igual para que las dos salas expongan la
# misma interfaz (ver `salas/convencional.py`, donde vale 0.01).
ESCALA_FLUJO = 1.0

# Esta sala SÍ publica el umbral de retirada configurado en el equipo
# (`CMSMpcSetting.TakeoffLimit`), así que la pantalla de Flujos puede clasificar
# cada retirada contra la banda ±25%. Ver `salas.convencional`, donde no.
PUBLICA_UMBRAL_RETIRADA = True


# Las consultas de la pantalla de Flujos se delegan tal cual a `flujos.py`, que
# está escrito contra el esquema de esta sala. Existen acá solo para que las dos
# salas expongan la misma interfaz y `app.py` no tenga que preguntar de qué tipo
# es cada tambo (ver `salas/convencional.py`, donde son consultas propias).
def sql_flujos_por_dia(desde: str, hasta: str, retirada_min=None, retirada_max=None) -> str:
    return flujos.sql_por_dia(desde, hasta, retirada_min, retirada_max)


def sql_flujos_por_grupo(desde: str, hasta: str) -> str:
    return flujos.sql_por_grupo(desde, hasta)


def sql_flujos_distribucion(desde: str, hasta: str) -> str:
    return flujos.sql_distribucion(desde, hasta)


def sql_flujos_por_deo(desde: str, hasta: str) -> str:
    return flujos.sql_por_deo(desde, hasta)


def sql_ultimo_dia_ordeno() -> str:
    """Último día con leche (`aaaa-mm-dd`): la ventana de "Rodeos por día" se arma hacia
    atrás desde ahí y no desde hoy, porque las copias de la base vienen con atraso. Sale de
    `AnimalDaily` (índice por fecha) y no de `MilkingDeviceVisit` (escaneo)."""
    return ("SELECT CONVERT(varchar(10), MAX(d.[Date]), 120) AS ultimo FROM AnimalDaily d "
            "WHERE d.GCRecord IS NULL AND d.TotalYield > 0")


def sql_flujos_rodeos_dia(desde: str, hasta: str) -> str:
    return flujos.sql_rodeos_dia(desde, hasta)


def sql_flujos_del_dia(desde: str, hasta: str) -> str:
    return flujos.sql_por_deo_dia(desde, hasta)


def sql_flujos_tiempo_fuera(desde: str, hasta: str) -> str:
    return flujos.sql_tiempo_fuera(desde, hasta)


def sql_flujo_ordenios(desde: str, hasta: str) -> str:
    """Un renglón por ordeño con la curva de flujo en sus cuatro tramos, ya en
    kg/min. Es la base para calificar la rutina por flujo — ver
    `rutina.componente_flujo`."""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT b.Number AS rp,
               y.Flow0To15   AS f0_15,
               y.Flow15To30  AS f15_30,
               y.Flow30To60  AS f30_60,
               y.Flow60To120 AS f60_120,
               y.AverageFlow AS f_prom,
               y.PeakFlow    AS f_pico
        FROM CMSMilkYield y
        JOIN MilkingDeviceVisit m ON m.OID = y.MilkingDeviceVisit
        JOIN BasicAnimal b ON b.OID = m.Animal
        WHERE m.GCRecord IS NULL AND y.Flow0To15 IS NOT NULL
          AND m.CreationTime >= DESDE_CORTE('{desde}')
          AND m.CreationTime < DATEADD(day, 1, DESDE_CORTE('{hasta}'))
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 25)
    """


def sql_rendimiento(desde: str, hasta: str) -> str:
    return rutina.sql_rendimiento(desde, hasta)


def sql_devolucion(desde: str, hasta: str) -> str:
    """Los ordeños de una semana para la «Devolución semanal»: las columnas de `devolucion.COLUMNAS`.

    Mismos JOIN que `rutina.sql_rendimiento` (y como ella, sin exigir `IDTime`): pezonera es `VerifiedTime`, leche es
    `SessionMilkYield.BeginTime` y la sesión la declara la máquina (`ParlorSession`). Margen de 12 h antes y 18 h
    después de las fechas pedidas, como en la convencional."""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT COALESCE(m.IDTime, m.CreationTime) AS hora, m.IDTime AS hora_id,
               c.VerifiedTime AS hora_pezonera, s.BeginTime AS hora_leche,
               CASE WHEN s.EndTime > s.BeginTime THEN s.EndTime END AS hora_fin,
               m.Place AS puesto, NULL AS lado, NULL AS tanda,
               c.BatchOrRotation AS vuelta, c.ParlorSession AS sesion_maquina, s.SessionNo AS numero,
               CASE WHEN b.Number = 0 OR b.Number IS NULL THEN 1 ELSE 0 END AS comodin,
               y.NoOfReattaches AS recolocaciones, y.Slips AS deslizamientos, y.KickOffs AS patadas,
               CAST(y.ForcedRetract AS int) AS forzada
        FROM MilkingDeviceVisit m
        JOIN BasicAnimal b ON b.OID = m.Animal
        LEFT JOIN CMSDeviceVisit c ON c.OID = m.OID
        LEFT JOIN CMSMilkYield y ON y.MilkingDeviceVisit = m.OID
        LEFT JOIN SessionMilkYield s ON s.OID = y.OID
        WHERE m.GCRecord IS NULL
          AND COALESCE(m.IDTime, m.CreationTime) >= DATEADD(hour, -12, '{desde}')
          AND COALESCE(m.IDTime, m.CreationTime) < DATEADD(hour, 18, DATEADD(day, 1, '{hasta}'))
        ORDER BY COALESCE(m.IDTime, m.CreationTime)
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 25)
    """


UNIDADES_DE_A_UN_DIA = True    # las dos semanas en una consulta tardan minutos (ver `app._traer_unidades`)


def sql_unidades(desde: str, hasta: str) -> str:
    """Un renglón por ordeño con lo que registró la unidad (las columnas de `unidades.COLUMNAS`), para el análisis por
    unidad de ordeño. En la rotativa la unidad es el puesto de la plataforma (`MilkingDeviceVisit.Place`)."""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT DATEDIFF(day, '{desde}', DIA_TAMBO(s.BeginTime)) AS dia, v.Place AS puesto, NULL AS lado,
               s.BasicAnimal AS animal,
               CASE WHEN b.Number = 0 OR b.Number IS NULL THEN 1 ELSE 0 END AS comodin,
               s.TotalYield AS kg, s.ExpectedYield AS esperado,
               s.RelativeConductivity AS conductividad, CAST(y.IsValidConductivity AS int) AS cond_valida,
               y.AverageFlow AS flujo_medio, y.PeakFlow AS flujo_pico,
               y.Flow0To15 AS flujo_0_15, y.Flow15To30 AS flujo_15_30,
               y.Flow30To60 AS flujo_30_60, y.Flow60To120 AS flujo_60_120,
               y.TakeOffFlow AS flujo_retiro, y.LowFlowDurationInSec AS bajo_arranque,
               CASE WHEN s.EndTime > s.BeginTime THEN DATEDIFF(second, s.BeginTime, s.EndTime) END AS duracion_s,
               y.Blocks AS bloqueos, y.Slips AS deslizamientos, y.KickOffs AS patadas,
               y.NoOfReattaches AS recolocaciones,
               CAST(y.ForcedRetract AS int) AS forzada, CAST(y.ManualDetach AS int) AS retiro_manual,
               CAST(y.ManualMode AS int) AS modo_manual, CAST(y.PossibleMilkMeterError AS int) AS error_medidor,
               CAST(y.BlockOverride AS int) AS sobre_bloqueo, CAST(y.LowYieldAlarm AS int) AS alarma_baja,
               CAST(y.ConductivityAlarm AS int) AS alarma_conductividad, CAST(y.BloodAlarm AS int) AS alarma_sangre
        FROM SessionMilkYield s
        JOIN CMSMilkYield y ON y.OID = s.OID
        JOIN MilkingDeviceVisit v ON v.OID = y.MilkingDeviceVisit
        LEFT JOIN BasicAnimal b ON b.OID = s.BasicAnimal
        WHERE s.BeginTime >= DESDE_CORTE('{desde}') AND s.BeginTime < DATEADD(day, 1, DESDE_CORTE('{hasta}'))
          AND v.GCRecord IS NULL AND v.Place >= 1
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


# En qué tabla está `ManualID` no está comprobado: se busca antes de nombrarla (nombrar una columna que no existe tira toda la consulta).
SQL_COLUMNAS_DETALLADO = """SELECT TABLE_NAME, COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
    WHERE COLUMN_NAME = 'ManualID' AND TABLE_NAME IN ('MilkingDeviceVisit', 'CMSDeviceVisit')"""


def sql_detallado(desde: str, hasta: str, tablas_con_manual=()) -> str:
    """Un renglón por visita con las columnas de `detallado.COLUMNAS`. Mismos JOIN y mismo margen que `rutina.sql_rendimiento`:
    sin exigir `IDTime`. `tablas_con_manual`: dónde está `ManualID` en esta base (ver `SQL_COLUMNAS_DETALLADO`)."""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    alias = "m" if "MilkingDeviceVisit" in tablas_con_manual else "c" if "CMSDeviceVisit" in tablas_con_manual else None
    manual = f"CAST({alias}.ManualID AS int)" if alias else "CAST(NULL AS int)"
    return f"""
        SELECT m.Place AS puesto, b.Number AS rp, b.[Group] AS grupo, m.IDTime AS hora_id, m.CreationTime AS hora_creacion,
               c.VerifiedTime AS hora_pezonera, s.BeginTime AS hora_leche, s.EndTime AS hora_fin, y.AverageFlow AS flujo,
               c.BatchOrRotation AS rotacion, c.ParlorSession AS sesion_parlor, c.VisitedInGroup AS turno,
               NULL AS lado, NULL AS bloque,
               y.NoOfReattaches AS recolocaciones, CASE WHEN y.ManualMode <> 0 THEN 1 WHEN y.ManualMode = 0 THEN 0 END AS control_manual,
               CAST(y.ManualDetach AS int) AS retirada_manual, CAST(y.BlockOverride AS int) AS anulados,
               y.Slips AS deslizamientos, y.Blocks AS bloqueos, y.KickOffs AS patadas,
               CAST(y.BloodAlarm AS int) AS alarma_sangre, CAST(y.ConductivityAlarm AS int) AS alarma_conductividad,
               CAST(m.SecondLap AS int) AS segunda_vuelta, {manual} AS id_manual
        FROM MilkingDeviceVisit m
        LEFT JOIN BasicAnimal b ON b.OID = m.Animal
        LEFT JOIN CMSDeviceVisit c ON c.OID = m.OID
        LEFT JOIN CMSMilkYield y ON y.MilkingDeviceVisit = m.OID
        LEFT JOIN SessionMilkYield s ON s.OID = y.OID
        WHERE m.GCRecord IS NULL
          AND COALESCE(m.IDTime, m.CreationTime) >= DATEADD(hour, -6, DESDE_CORTE('{desde}'))
          AND COALESCE(m.IDTime, m.CreationTime) < DATEADD(hour, 6, DATEADD(day, 1, DESDE_CORTE('{hasta}')))
        ORDER BY COALESCE(m.IDTime, m.CreationTime)
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 25)
    """


def sql_identificacion(desde: str, hasta: str) -> str:
    return rutina.sql_identificacion(desde, hasta)


def armar_identificacion(columns, rows) -> list:
    return rutina.armar_identificacion(columns, rows)


def analizar_rendimiento(tambo: str, columns, rows, desde: str, hasta: str, max_sesiones=None,
                         nombres=None, grupos_ordene=None) -> list:
    return rutina.analizar_rendimiento(columns, rows, desde, hasta, max_sesiones, nombres=nombres,
                                       grupos_ordene=grupos_ordene, corte=dia_tambo.hora(tambo))


def resumen_grupos_dia(tambo: str, columns, rows, fecha: str, grupos_ordene=None, nombres=None) -> dict:
    return rutina.resumen_grupos_dia(columns, rows, fecha, grupos_ordene=grupos_ordene, nombres=nombres,
                                     corte=dia_tambo.hora(tambo))
