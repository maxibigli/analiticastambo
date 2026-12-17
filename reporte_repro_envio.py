# -*- coding: utf-8 -*-
"""Envío programado del reporte reproductivo y de salud (jue 17/12/2026), por los canales de alerta que ya hay (WhatsApp, Telegram, correo).

Viene APAGADO. Se enciende en la pestaña «Reporte semanal» de Análisis Reproductivo. Lo que se elige: los días de la semana, la hora y el
período que se cuenta (1 a 31 días; 7 = «semanal», 1 = «diario»). Los destinatarios son los de siempre (los canales de ⚙ Configuración › Alertas):
no se agregan destinatarios ni datos personales.

Reglas, todas con prueba:
  * NUNCA se manda dos veces el mismo horario: se RECLAMA en el archivo ANTES de mandar (un reinicio, dos pasadas o dos procesos no duplican).
  * Un horario que venció hace más de `GRACIA_MIN` minutos (el servidor estaba apagado) NO sale tarde: queda como «omitido».
  * Si NINGÚN canal pudo mandarlo, se reintenta hasta `MAX_INTENTOS` veces con `REINTENTO_MIN` minutos de espera, dentro de la gracia.
    Un mensaje que salió por algún canal no se repite por los que fallaron.
  * Ningún error guarda ni muestra el texto de la excepción (puede traer el token de Telegram o un teléfono): se guarda una frase fija.
  * «Probar» arma y manda de verdad, pero no reclama ni anota nada.

El hilo (`iniciar_hilo`) lo arranca `servidor.py` DESPUÉS del candado de instancia única, nunca al importar `app`.
Estado en `reporte_repro_config.json` (de cada instalación, fuera de git).
"""
import datetime
import json
import logging
import os
import re
import tempfile
import threading

log = logging.getLogger("reporte_repro_envio")

RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reporte_repro_config.json")
GRACIA_MIN = 180
REINTENTO_MIN = 10
MAX_INTENTOS = 3
TICK_S = 60
PRIMERA_ESPERA_S = 120
HORA_POR_DEFECTO = "07:00"
DIAS_POR_DEFECTO = [0]                                  # los lunes
PERIODO_POR_DEFECTO = 7
_HORA = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")  # fullmatch: con `$` un salto de línea final pasaba como otro horario
FRASE_FALLO = "No salió por ningún canal: revisá los canales de ⚙ Configuración › Alertas."
FRASE_ERROR = "No se pudo armar el reporte (la base no contestó)."
_lock = threading.Lock()


class ConfigError(ValueError):
    """La configuración no es válida; el mensaje se le muestra al usuario."""


def _por_defecto() -> dict:
    return {"activo": False, "dias": list(DIAS_POR_DEFECTO), "hora": HORA_POR_DEFECTO, "periodo_dias": PERIODO_POR_DEFECTO,
            "ultimo": None}


def _leer() -> dict:
    try:
        with open(RUTA, "r", encoding="utf-8") as f:
            x = json.load(f)
    except (FileNotFoundError, ValueError, OSError):
        return _por_defecto()
    if not isinstance(x, dict):
        return _por_defecto()
    base = _por_defecto()
    dias, hora, per = x.get("dias"), x.get("hora"), x.get("periodo_dias")
    if isinstance(dias, list) and dias and all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6 for d in dias):
        base["dias"] = sorted(set(dias))
    if isinstance(hora, str) and _HORA.fullmatch(hora):
        base["hora"] = hora
    if isinstance(per, int) and not isinstance(per, bool) and 1 <= per <= 31:
        base["periodo_dias"] = per
    base["activo"] = x.get("activo") is True
    u = x.get("ultimo")
    if isinstance(u, dict) and isinstance(u.get("slot"), str):
        base["ultimo"] = {"slot": u["slot"], "estado": str(u.get("estado", "")), "intentos": int(u.get("intentos") or 0),
                          "cuando": str(u.get("cuando", "")), "detalle": str(u.get("detalle", ""))[:200]}
    return base


def _escribir(cfg: dict) -> None:
    carpeta = os.path.dirname(RUTA)
    fd, tmp = tempfile.mkstemp(dir=carpeta, prefix=".reporte_repro_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        os.replace(tmp, RUTA)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def config() -> dict:
    with _lock:
        return _leer()


def guardar(activo, dias, hora, periodo_dias) -> dict:
    """Valida y guarda lo que eligió el usuario. No toca el registro del último envío."""
    try:
        dias = sorted({int(d) for d in dias})
    except (TypeError, ValueError):
        raise ConfigError("Los días tienen que ser números.") from None
    if not dias or any(d < 0 or d > 6 for d in dias):
        raise ConfigError("Elegí al menos un día de la semana.")
    if not isinstance(hora, str) or not _HORA.fullmatch(hora):
        raise ConfigError("La hora tiene que tener formato HH:MM.")
    try:
        periodo_dias = int(periodo_dias)
    except (TypeError, ValueError):
        raise ConfigError("El período tiene que ser un número de días.") from None
    if not 1 <= periodo_dias <= 31:
        raise ConfigError("El período tiene que ser de 1 a 31 días.")
    with _lock:
        cfg = _leer()
        cfg.update({"activo": activo is True, "dias": dias, "hora": hora, "periodo_dias": periodo_dias})
        _escribir(cfg)
        return cfg


def slot_de(cfg: dict, ahora: datetime.datetime):
    """El horario que le toca salir ahora: hoy a la hora elegida, si hoy es uno de los días y ya pasó. None si no toca."""
    if ahora.weekday() not in cfg["dias"]:
        return None
    hh, mm = cfg["hora"].split(":")
    slot = ahora.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    return slot if ahora >= slot else None


def proximo(cfg: dict, ahora: datetime.datetime):
    """El próximo horario en que sale (None si está apagado)."""
    if not cfg["activo"]:
        return None
    hh, mm = cfg["hora"].split(":")
    for i in range(8):
        base = (ahora + datetime.timedelta(days=i)).replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        if base.weekday() in cfg["dias"] and base > ahora:
            return base
    return None


def _iso(dt: datetime.datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M")


def pasada(armar, enviar, ahora=None) -> dict:
    """Una vuelta del hilo. `armar(periodo_dias)` devuelve el reporte (levanta si la base no contesta) y `enviar(reporte)` lo manda por los
    canales (levanta si NINGUNO lo pudo mandar). Devuelve {estado, detalle}: «nada», «omitido», «enviado», «reintento», «fallido»."""
    ahora = ahora or datetime.datetime.now()
    with _lock:
        cfg = _leer()
        if not cfg["activo"]:
            return {"estado": "nada", "detalle": ""}
        slot = slot_de(cfg, ahora)
        if slot is None:
            return {"estado": "nada", "detalle": ""}
        marca = _iso(slot)
        u = cfg["ultimo"]
        if u and u["slot"] == marca:
            if u["estado"] != "reintento":
                return {"estado": "nada", "detalle": ""}                 # ya salió, ya se agotó o se omitió: nunca dos veces
            try:
                ultimo = datetime.datetime.fromisoformat(u["cuando"])
            except ValueError:
                ultimo = ahora
            if (ahora - ultimo).total_seconds() < REINTENTO_MIN * 60:
                return {"estado": "nada", "detalle": ""}
            intentos = u["intentos"]
        else:
            intentos = 0
        if (ahora - slot).total_seconds() > GRACIA_MIN * 60:
            cfg["ultimo"] = {"slot": marca, "estado": "omitido", "intentos": intentos, "cuando": ahora.isoformat(timespec="seconds"),
                             "detalle": f"No salió: el servidor estaba apagado a esa hora y no se manda con más de {GRACIA_MIN} minutos de atraso."}
            _escribir(cfg)
            return {"estado": "omitido", "detalle": cfg["ultimo"]["detalle"]}
        # RECLAMAR antes de mandar: si el proceso muere a mitad del envío, queda «en curso» y no se repite solo.
        intentos += 1
        cfg["ultimo"] = {"slot": marca, "estado": "en curso", "intentos": intentos, "cuando": ahora.isoformat(timespec="seconds"), "detalle": ""}
        _escribir(cfg)
        periodo = cfg["periodo_dias"]
    estado, detalle = "enviado", ""
    try:
        reporte = armar(periodo)
    except Exception:  # noqa: BLE001  -- nunca el texto de la excepción
        log.exception("reporte_repro: no se pudo armar")
        estado, detalle = "reintento", FRASE_ERROR
    else:
        try:
            enviar(reporte)
        except Exception:  # noqa: BLE001
            log.exception("reporte_repro: no salió por ningún canal")
            estado, detalle = "reintento", FRASE_FALLO
    if estado == "reintento" and intentos >= MAX_INTENTOS:
        estado = "fallido"
    with _lock:
        cfg = _leer()
        cfg["ultimo"] = {"slot": marca, "estado": estado, "intentos": intentos, "cuando": ahora.isoformat(timespec="seconds"), "detalle": detalle}
        _escribir(cfg)
    return {"estado": estado, "detalle": detalle}


def iniciar_hilo(armar, enviar, parar: threading.Event = None, espera_s: float = None, primera_espera_s: float = None):
    """Arranca el hilo (daemon). Cada `TICK_S` segundos llama a `pasada`. Una excepción nunca lo mata."""
    parar = parar or threading.Event()

    def bucle():
        if parar.wait(PRIMERA_ESPERA_S if primera_espera_s is None else primera_espera_s):
            return
        while not parar.is_set():
            try:
                pasada(armar, enviar)
            except Exception:  # noqa: BLE001
                log.exception("reporte_repro: falló una pasada")
            parar.wait(TICK_S if espera_s is None else espera_s)

    t = threading.Thread(target=bucle, name="reporte-repro", daemon=True)
    t.start()
    return t
