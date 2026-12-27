# -*- coding: utf-8 -*-
"""A qué hora empieza el día de cada tambo.

DelPro no corta el día de ordeñe a la medianoche: usa `FarmSetting.DayshiftHour`, y con eso arma `AnimalDaily.Date`. Si vale 9,
el ordeño de las 02:00 es del día ANTERIOR. Medido en las copias locales (27/12/2026): La Ponderosa usa 0 y coincide el 100 % de
los ordeños; La Martina usa 9 y, contando por fecha de reloj, solo coincidía el 66 % (con la hora de DelPro, el 99,3 %).

La hora es la cargada en ⚙ Configuración (`hora_cambio_dia`) y, si está vacía, la de DelPro. Sin ninguna, 0.

Las funciones que arman SQL no saben para qué tambo es, así que escriben dos marcas que `db.run_query` traduce:
  DIA_TAMBO(x)     el día de tambo de la hora x
  DESDE_CORTE(d)   el momento en que empieza el día d
Con la hora en 0 quedan `CAST(x AS date)` y `d`: el mismo SQL de siempre. Una consulta que agrupe ordeños por día usa las marcas,
y el cálculo en Python resta la misma hora (`fecha`)."""
import datetime
import re
import threading
import time

import configuracion_tambo

CADA_CUANTO_S = 6 * 3600
ESPERA_TRAS_FALLO_S = 300
_SQL = """SELECT MAX(fs.DayshiftHour) AS hora FROM FarmSetting fs
          WHERE fs.DayshiftHour IS NOT NULL"""
_MARCA = re.compile(r"\b(DIA_TAMBO|DESDE_CORTE)\(")

_lock = threading.Lock()
_leidas: dict[str, tuple] = {}          # tambo -> (hora o None, cuándo hay que volver a leer)


def _valida(valor):
    try:
        hora = int(valor)
    except (TypeError, ValueError):
        return None
    return hora if 0 <= hora <= 23 else None


def manual(tambo: str):
    return _valida(configuracion_tambo.config_de(tambo).get("hora_cambio_dia"))


def de_delpro(tambo: str):
    """La última hora leída de DelPro; None si todavía no se leyó o la base no la tiene. No va a la base."""
    return _leidas.get(tambo, (None, 0))[0]


def hora(tambo: str) -> int:
    """La hora que rige. No va a la base: la de DelPro se lee con la primera consulta que la necesita (`leer`)."""
    elegida = manual(tambo)
    return elegida if elegida is not None else de_delpro(tambo) or 0


def leer(tambo: str):
    """La hora de DelPro, leída a lo sumo cada `CADA_CUANTO_S`. Si falla queda la anterior y se reintenta a los minutos."""
    anterior, vence = _leidas.get(tambo, (None, 0))
    if time.time() < vence:
        return anterior
    import db
    try:
        filas = db.run_query(_SQL, tambo=tambo, max_rows=1)["rows"]
        nueva, espera = _valida(filas[0][0]) if filas else None, CADA_CUANTO_S
    except db.TablaNoDisponibleError:
        nueva, espera = None, CADA_CUANTO_S
    except Exception:  # noqa: BLE001 - la consulta que la pidió va a decir qué pasa con la base
        nueva, espera = anterior, ESPERA_TRAS_FALLO_S
    with _lock:
        _leidas[tambo] = (nueva, time.time() + espera)
    return nueva


def olvidar(tambo: str) -> None:
    """Al cambiar la configuración del tambo (puede ser otra base): se vuelve a leer con la próxima consulta."""
    with _lock:
        _leidas[tambo] = (de_delpro(tambo), 0)


def fecha(momento: datetime.datetime, corte: int = 0) -> datetime.date:
    """El día de tambo de un momento."""
    return (momento - datetime.timedelta(hours=corte)).date()


def hoy(tambo: str) -> datetime.date:
    return fecha(datetime.datetime.now(), hora(tambo))


def _cierre(sql: str, desde: int) -> int:
    """La posición del paréntesis que cierra al que se abrió justo antes de `desde`."""
    nivel = 1
    for i in range(desde, len(sql)):
        nivel += {"(": 1, ")": -1}.get(sql[i], 0)
        if not nivel:
            return i
    raise ValueError("Marca de día de tambo sin cerrar")


def traducir(sql: str, corte: int) -> str:
    """El SQL con las marcas reemplazadas para un día que empieza a la hora `corte`."""
    while (m := _MARCA.search(sql)):
        fin = _cierre(sql, m.end())
        x = sql[m.end():fin]
        if m[1] == "DIA_TAMBO":
            nuevo = f"CAST(DATEADD(hour, -{corte}, {x}) AS date)" if corte else f"CAST({x} AS date)"
        else:
            nuevo = f"DATEADD(hour, {corte}, CAST({x} AS datetime))" if corte else x
        sql = sql[:m.start()] + nuevo + sql[fin + 1:]
    return sql


def para(sql: str, tambo: str) -> str:
    """Lo que llama `db.run_query`: sin marcas, el SQL vuelve igual y no se lee nada."""
    if not _MARCA.search(sql):
        return sql
    elegida = manual(tambo)
    return traducir(sql, elegida if elegida is not None else leer(tambo) or 0)
