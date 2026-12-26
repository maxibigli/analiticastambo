# -*- coding: utf-8 -*-
"""Análisis de Rentabilidad › Recría: lo que se puede traer de DelPro (21/12/2026, etapa 2). SOLO LEE: cuatro SELECT, sin escribir nada.

Qué trae y de qué columna sale (todas ya usadas por otras pantallas de LactIA; la consulta entera NO se corrió contra SQL Server real,
solo pasó el validador de solo lectura y las pruebas con filas inventadas):
  * Terneras que entran por año   hembras (`BasicAnimal.Sex = 2`) nacidas vivas (número distinto de -1: las nacidas muertas tienen -1) en los
                                  últimos 365 días.
  * Mortandad en guachera/recría  una camada de hembras nacidas hace entre (edad al servicio + 12 meses) y (edad al servicio) meses, o sea
                                  que ya pasaron por toda la recría: cuántas salieron con el motivo «Death» (`EventExit.ExitReason = 50`, el
                                  mismo que usa «Bajas de Terneros») antes del desleche y después. Una salida con otro motivo (venta,
                                  traslado) NO es mortandad y se cuenta aparte; una muerte sin motivo cargado cuenta como «otra salida».
  * Gestación                     el parámetro del tambo en DelPro (`parametros.valor("dias_gestacion")`).
  * Edad al primer servicio       NO se mide directo: es la edad al primer parto (mediana de las primeras lactancias de los últimos 12 meses)
                                  menos la gestación. Se dice «calculada» en la pantalla.
  * Vaquillonas hoy               las hembras activas que todavía no parieron, por tramo de edad: guachera, recría 1, recría 2, servicio
                                  y preñadas.
Lo que DelPro NO tiene (precios, sueldos, plan sanitario, la comida de la recría) lo carga el tambo.
"""
import statistics

import rebano

DM = 365.0 / 12.0
MIN_CAMADA = 30        # con menos terneras en la camada, una mortandad en % no dice nada
MIN_PARTOS = 20        # con menos primeros partos, la mediana de la edad no es confiable
EDAD_PARTO_MIN_DIAS = 450      # una primera lactancia con menos de 15 meses de edad es un dato mal cargado
EDAD_PARTO_MAX_DIAS = 1200


def _dias(meses: float) -> int:
    return max(1, int(round(meses * DM)))


def sql_nacidas_anio(herd=None) -> str:
    return f"""
        SELECT COUNT(*) AS nacidas
        FROM BasicAnimal b
        WHERE b.GCRecord IS NULL AND b.Sex = 2 AND ISNULL(b.Number, 0) <> -1
          AND b.BirthDate >= DATEADD(day, -365, CAST(GETDATE() AS date))
          AND b.BirthDate < DATEADD(day, 1, CAST(GETDATE() AS date))
          AND {rebano.filtro_del_ternero('b.OID', herd)}
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


def sql_camada(dias_guachera: int, dias_servicio: int, herd=None) -> str:
    """La camada que ya terminó la recría y cuántas se perdieron en cada tramo (ver el docstring del módulo). Los días van como enteros."""
    g, s = int(dias_guachera), int(dias_servicio)
    return f"""
        SELECT COUNT(*) AS nacidas,
               SUM(CASE WHEN x.fecha IS NOT NULL AND x.muerte = 1 AND DATEDIFF(day, b.BirthDate, x.fecha) <= {g} THEN 1 ELSE 0 END) AS muertas_guachera,
               SUM(CASE WHEN x.fecha IS NOT NULL AND x.muerte = 1 AND DATEDIFF(day, b.BirthDate, x.fecha) > {g}
                         AND DATEDIFF(day, b.BirthDate, x.fecha) <= {s} THEN 1 ELSE 0 END) AS muertas_recria,
               SUM(CASE WHEN x.fecha IS NOT NULL AND x.muerte = 0 AND DATEDIFF(day, b.BirthDate, x.fecha) <= {s} THEN 1 ELSE 0 END) AS otras_salidas
        FROM BasicAnimal b
        LEFT JOIN (SELECT a.BasicAnimal AS animal, MIN(a.DateAndTime) AS fecha,
                          MAX(CASE WHEN e.ExitReason = 50 THEN 1 ELSE 0 END) AS muerte
                   FROM EventExit e JOIN AbstractAnimalEvent a ON a.OID = e.OID
                   WHERE a.GCRecord IS NULL
                   GROUP BY a.BasicAnimal) x ON x.animal = b.OID
        WHERE b.GCRecord IS NULL AND b.Sex = 2 AND ISNULL(b.Number, 0) <> -1
          AND b.BirthDate >= DATEADD(day, -{s + 365}, CAST(GETDATE() AS date))
          AND b.BirthDate < DATEADD(day, -{s}, CAST(GETDATE() AS date))
          AND {rebano.filtro_del_ternero('b.OID', herd)}
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


def sql_edad_primer_parto(herd=None) -> str:
    return f"""
        SELECT DATEDIFF(day, b.BirthDate, s.StartDate) AS dias
        FROM AnimalLactationSummary s
        JOIN BasicAnimal b ON b.OID = s.Animal
        WHERE s.GCRecord IS NULL AND b.GCRecord IS NULL AND s.LactationNumber = 1
          AND b.BirthDate IS NOT NULL
          AND s.StartDate >= DATEADD(month, -12, CAST(GETDATE() AS date))
          AND {rebano.filtro_del_animal('b.OID', herd)}
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


def sql_vaquillonas_hoy(dias_guachera: int, dias_recria2: int, dias_servicio: int, herd=None) -> str:
    g, r2, s = int(dias_guachera), int(dias_recria2), int(dias_servicio)
    edad = "DATEDIFF(day, b.BirthDate, CAST(GETDATE() AS date))"
    return f"""
        SELECT SUM(CASE WHEN {edad} < {g} THEN 1 ELSE 0 END) AS guachera,
               SUM(CASE WHEN {edad} >= {g} AND {edad} < {r2} THEN 1 ELSE 0 END) AS recria1,
               SUM(CASE WHEN {edad} >= {r2} AND {edad} < {s} THEN 1 ELSE 0 END) AS recria2,
               SUM(CASE WHEN {edad} >= {s} AND ISNULL(r.IsPregnant, 0) = 0 THEN 1 ELSE 0 END) AS servicio,
               SUM(CASE WHEN {edad} >= {s} AND r.IsPregnant = 1 THEN 1 ELSE 0 END) AS prenadas,
               COUNT(*) AS total
        FROM BasicAnimal b
        LEFT JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL
        WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0 AND b.Sex = 2
          AND ISNULL(r.LactationNumber, 0) = 0 AND b.BirthDate IS NOT NULL
          AND {rebano.filtro('b', herd)}
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


def _fila(data) -> dict:
    cols, rows = (data or {}).get("columns") or [], (data or {}).get("rows") or []
    return {c: (rows[0][i] if rows else None) for i, c in enumerate(cols)}


def _n(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def armar(nacidas, camada, partos, hoy, gestacion_dias, dias_guachera: float, edad_servicio_meses: float) -> dict:
    """Las sugerencias y el contexto a partir de lo que devolvieron las consultas (cualquiera puede ser None si falló o no se pidió).

    Cada sugerencia lleva la CLAVE del formulario, el valor y de dónde sale; lo que no se pudo medir o tiene muy pocos casos NO se
    sugiere y se explica en `avisos`: un porcentaje armado con 5 terneras no se trae."""
    sug, avisos, contexto = {}, [], {}
    f = _fila(nacidas) if nacidas is not None else None
    if f is not None:
        n = _n(f.get("nacidas"))
        contexto["nacidas_anio"] = n
        if n > 0:
            sug["terneras_anio"] = {"valor": n, "texto": "Hembras nacidas vivas en los últimos 365 días (todas, también las que ya salieron)."}
        else:
            avisos.append("DelPro no tiene hembras nacidas en el último año para este tambo.")
    if gestacion_dias:
        sug["gestacion_dias"] = {"valor": float(gestacion_dias), "texto": "El parámetro de gestación que el tambo tiene cargado en DelPro."}
    if camada is not None:
        c = _fila(camada)
        nac, mg, mr, otras = _n(c.get("nacidas")), _n(c.get("muertas_guachera")), _n(c.get("muertas_recria")), _n(c.get("otras_salidas"))
        contexto["camada"] = {"nacidas": nac, "muertas_guachera": mg, "muertas_recria": mr, "otras_salidas": otras}
        if nac < MIN_CAMADA:
            avisos.append(f"La camada que ya terminó la recría tiene solo {nac} hembras: con tan pocas, un porcentaje de mortandad no dice nada.")
        else:
            sug["mort_guachera_pct"] = {"valor": round(100.0 * mg / nac, 1),
                                         "texto": f"{mg} muertas en la guachera sobre {nac} nacidas de la camada (motivo «Death» cargado en DelPro)."}
            vivas = nac - mg
            sug["mort_recria_pct"] = {"valor": round(100.0 * mr / vivas, 1) if vivas > 0 else 0.0,
                                       "texto": f"{mr} muertas después del desleche y antes del servicio, sobre {vivas}. {otras} salieron por otro motivo "
                                                "(ventas o traslados) y no se cuentan como muertes."}
    if partos is not None:
        dias = sorted(_n(r[0]) for r in (partos.get("rows") or []) if r and r[0] is not None
                      and EDAD_PARTO_MIN_DIAS <= _n(r[0]) <= EDAD_PARTO_MAX_DIAS)
        contexto["primeros_partos"] = len(dias)
        if len(dias) < MIN_PARTOS:
            avisos.append(f"Hubo solo {len(dias)} primeros partos en el último año: no alcanza para calcular la edad al primer servicio.")
        else:
            mediana_meses = statistics.median(dias) / DM
            contexto["edad_primer_parto_meses"] = round(mediana_meses, 1)
            if gestacion_dias:
                servicio = mediana_meses - float(gestacion_dias) / DM
                sug["edad_servicio"] = {"valor": round(servicio, 1),
                                         "texto": f"Calculada: la mediana de edad al primer parto ({mediana_meses:.1f} meses, {len(dias)} vaquillonas) menos la gestación."}
            else:
                avisos.append("Sin el parámetro de gestación no se puede calcular la edad al primer servicio.")
    if hoy is not None:
        h = _fila(hoy)
        contexto["hoy"] = {k: _n(h.get(k)) for k in ("guachera", "recria1", "recria2", "servicio", "prenadas", "total")}
    contexto["dias_guachera"] = round(dias_guachera)
    contexto["edad_servicio_meses"] = edad_servicio_meses
    return {"sugerencias": sug, "contexto": contexto, "avisos": avisos}
