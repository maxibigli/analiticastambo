"""Configuración del análisis por unidad de ordeño: por tambo, cuántos puntos resta cada factor, la tolerancia de cada
medida, el mínimo de ordeños para puntuar una unidad y, en la espina, si los dos lados comparten unidades. Y los criterios
de «Unidades con fallas» (Ordeño en vivo, Sala en vivo y las tablets): desde qué % de ordeños algo es una falla crítica,
con menos de cuántos puntos se muestra una unidad y con los ordeños de cuántos días.

Se guarda solo lo que se cambió; lo vacío vuelve a lo de fábrica (`unidades.py`). Vive en `unidades_config.json`, fuera
de git como lo demás de cada instalación; antes de pisarlo queda `unidades_config.anterior.json`. Un archivo que existe y
no se puede leer no se pisa nunca (`ArchivoDanado`).

Diseño: docs/superpowers/specs/2026-12-05-analisis-unidades-design.md
"""
import json
import math
import os
import re
import threading

import unidades

_AQUI = os.path.dirname(os.path.abspath(__file__))
RUTA = os.path.join(_AQUI, "unidades_config.json")
_lock = threading.Lock()

_CAMBIABLES = ("pesos", "tolerancias", "min_ordenos", "compartidas", "limites", "puntaje_corte", "dias_vivo")
_FACTORES = tuple(f[0] for f in unidades.FACTORES)
_MEDIDAS = tuple(sorted(set(unidades.tolerancias_defecto("rotativa")) | set(unidades.tolerancias_defecto("convencional"))))
_NOMBRES = {clave: m["nombre"] for clave, m in unidades.medidas_de("rotativa").items()}     # para los mensajes de error


class ConfigError(ValueError):
    """Lo que se quiso guardar no es válido."""


class ArchivoDanado(ConfigError):
    """El archivo guardado no se puede leer o no es válido: no se pisa hasta que alguien lo arregle."""


# --------------------------------------------------------------------------- validación
def _vacio(valor) -> bool:
    return valor is None or (isinstance(valor, str) and not valor.strip())


def _numero(valor, que: str) -> float:
    if isinstance(valor, bool):
        raise ConfigError(f"{que}: tiene que ser un número.")
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        raise ConfigError(f"{que}: tiene que ser un número.") from None
    if not math.isfinite(numero):
        raise ConfigError(f"{que}: tiene que ser un número.")
    return int(numero) if numero.is_integer() else numero


def _entero(valor, que: str):
    """Donde no van decimales, el punto separa miles: «10.000» es diez mil, no diez."""
    if isinstance(valor, str) and re.fullmatch(r"\s*[1-9]\d{0,2}(\.\d{3})+\s*", valor):
        valor = valor.replace(".", "")
    return _numero(valor, que)


def _pesos(valor) -> dict:
    if not isinstance(valor, dict) or set(valor) - set(_FACTORES):
        raise ConfigError("Hay un factor del puntaje que no existe.")
    res = {}
    for clave, v in valor.items():
        if _vacio(v):
            continue
        numero = _entero(v, f"Puntos de {clave}")
        if not isinstance(numero, int) or not 0 <= numero <= 100:
            raise ConfigError(f"Puntos de {clave}: van de 0 a 100, sin decimales.")
        res[clave] = numero
    return res


def _tolerancias(valor) -> dict:
    if not isinstance(valor, dict) or set(valor) - set(_MEDIDAS):
        raise ConfigError("Hay una tolerancia que no existe.")
    res = {}
    for clave, v in valor.items():
        if _vacio(v):
            continue
        numero = _numero(v, f"Tolerancia de {clave}")
        if not 0 < numero <= 1000:
            raise ConfigError(f"Tolerancia de {clave}: tiene que ser mayor que 0 (y hasta 1000).")
        res[clave] = numero
    return res


def _min_ordenos(valor):
    if _vacio(valor):
        return None
    numero = _entero(valor, "Mínimo de ordeños")
    if not isinstance(numero, int) or not 1 <= numero <= 10000:
        raise ConfigError("El mínimo de ordeños va de 1 a 10.000, sin decimales.")
    return numero


def _compartidas(valor) -> bool:
    if not isinstance(valor, bool):
        raise ConfigError("«Los dos lados comparten unidades» es sí o no.")
    return valor


def _limites(valor) -> dict:
    if not isinstance(valor, dict) or set(valor) - set(unidades.SUCESOS):
        raise ConfigError("Hay un límite de falla que no existe.")
    res = {}
    for clave, v in valor.items():
        if _vacio(v):
            continue
        numero = _numero(v, f"Límite de {_NOMBRES[clave]}")
        if not 0 <= numero <= 100:
            raise ConfigError(f"Límite de {_NOMBRES[clave]}: es un porcentaje, de 0 a 100 (0 = no se usa).")
        res[clave] = numero
    return res


def _puntaje_corte(valor):
    if _vacio(valor):
        return None
    numero = _entero(valor, "Puntos para mostrar una unidad")
    if not isinstance(numero, int) or not 0 <= numero <= 100:
        raise ConfigError("Los puntos para mostrar una unidad van de 0 a 100, sin decimales.")
    return numero


def _dias_vivo(valor):
    if _vacio(valor):
        return None
    desde, hasta = unidades.DIAS_VIVO_RANGO
    numero = _entero(valor, "Días que se miran")
    if not isinstance(numero, int) or not desde <= numero <= hasta:
        raise ConfigError(f"Los días que se miran van de {desde} a {hasta}, sin decimales.")
    return numero


_VALIDAR = {"pesos": _pesos, "tolerancias": _tolerancias, "min_ordenos": _min_ordenos, "compartidas": _compartidas,
            "limites": _limites, "puntaje_corte": _puntaje_corte, "dias_vivo": _dias_vivo}


def _limpio(cambios) -> dict:
    if not isinstance(cambios, dict) or set(cambios) - set(_CAMBIABLES):
        raise ConfigError("Hay un dato que no se puede guardar por acá.")
    return {clave: _VALIDAR[clave](valor) for clave, valor in cambios.items()}


def _completa(sala: str, guardado: dict) -> dict:
    """Lo de fábrica de la sala con lo guardado encima."""
    pesos, tolerancias = unidades.pesos_defecto(sala), unidades.tolerancias_defecto(sala)
    limites = unidades.limites_defecto(sala)
    for de_fabrica, clave in ((pesos, "pesos"), (tolerancias, "tolerancias"), (limites, "limites")):
        de_fabrica.update((k, v) for k, v in guardado.get(clave, {}).items() if k in de_fabrica)
    corte = guardado.get("puntaje_corte")
    return {"pesos": pesos, "tolerancias": tolerancias,
            "min_ordenos": guardado.get("min_ordenos") or unidades.MIN_ORDENOS,
            "compartidas": guardado.get("compartidas", True),
            "limites": limites, "puntaje_corte": unidades.PUNTAJE_CORTE if corte is None else corte,
            "dias_vivo": guardado.get("dias_vivo") or unidades.DIAS_VIVO, "guardado": guardado}


# --------------------------------------------------------------------------- lectura y escritura
def _archivo(ruta: str) -> dict:
    """El archivo entero ({tambo: lo guardado}). Sin archivo, vacío; ilegible, `ArchivoDanado`."""
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            crudo = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ArchivoDanado(f"No se pudo leer {os.path.basename(ruta)} ({type(exc).__name__}).") from None
    if not isinstance(crudo, dict):
        raise ArchivoDanado(f"{os.path.basename(ruta)} no tiene la forma esperada.")
    return crudo


def _guardado_de(tambo: str, todo: dict, ruta: str) -> dict:
    try:
        return {k: v for k, v in _limpio(todo.get(tambo, {})).items() if v is not None and v != {}}
    except ConfigError as exc:
        raise ArchivoDanado(f"Lo guardado en {os.path.basename(ruta)} para este tambo no es válido: {exc}") from None


def leer(tambo: str, sala: str, ruta: str | None = None) -> tuple[dict, str | None]:
    """`(configuración, problema)`. Con un archivo roto se devuelve la de fábrica y el motivo, para mostrarlo."""
    ruta = ruta or RUTA
    try:
        return _completa(sala, _guardado_de(tambo, _archivo(ruta), ruta)), None
    except ArchivoDanado as exc:
        return _completa(sala, {}), f"{exc} Se usa el puntaje de fábrica y no se guarda nada encima."


def _escribir(ruta: str, todo: dict) -> None:
    if os.path.exists(ruta):
        base, ext = os.path.splitext(ruta)
        with open(ruta, "rb") as origen, open(f"{base}.anterior{ext}", "wb") as copia:
            copia.write(origen.read())
    temporal = ruta + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(todo, f, ensure_ascii=False, indent=1)
    os.replace(temporal, ruta)


def guardar(tambo: str, sala: str, cambios: dict, ruta: str | None = None) -> dict:
    """Cambia lo que venga en `cambios` (pesos, tolerancias y límites se reemplazan enteros, vacío = fábrica) y deja el resto.
    Devuelve la configuración completa que quedó."""
    limpios = _limpio(cambios)
    ruta = ruta or RUTA
    with _lock:
        todo = _archivo(ruta)
        guardado = _guardado_de(tambo, todo, ruta)
        guardado.update(limpios)
        guardado = {k: v for k, v in guardado.items() if v is not None and v != {}}
        _escribir(ruta, {**todo, tambo: guardado})
    return _completa(sala, guardado)
