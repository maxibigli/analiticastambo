# -*- coding: utf-8 -*-
"""⚙ Configuración › 🧠 IA: qué análisis con inteligencia artificial tiene encendidos cada tambo, sus parámetros y la clave del
equipo de visión (una Jetson en el tambo) que los hace.

Son dos piezas separadas a propósito:

  * el MOTOR (cámaras, detección, puntaje de cada pasada) corre en el equipo de visión, con otro sistema y otro ritmo de cambios
    que LactIA, y vive en su propio proyecto (con sus videos, sus fotos y su modelo, que no van a este repositorio);
  * LactIA decide acá cuáles análisis están encendidos, recibe lo que el equipo mide (`ia_eventos`), lo cruza con DelPro y lo
    muestra. El equipo le pregunta qué análisis tiene encendidos (`GET /api/ia/ingreso/<tambo>/config`) y le manda eventos chicos
    (`POST /api/ia/ingreso/<tambo>`): nunca video.

`ANALITICAS` está en el orden en que se van a ir sumando. `disponible` quiere decir que LactIA ya sabe recibir y mostrar ese
análisis: uno que no lo está figura en la lista pero no se puede encender.

Se guarda en `ia_config.json`, fuera de git como lo demás de cada instalación: por tambo, lo que se encendió, los parámetros que se
cambiaron (lo vacío vuelve a lo de fábrica, así un cambio de fábrica llega a quien no tocó nada) y el hash de la clave del equipo.
La clave se muestra UNA vez, al generarla, y no queda en ningún archivo. Antes de pisar el archivo queda `ia_config.anterior.json`;
uno que existe y no se puede leer no se pisa nunca (`ArchivoDanado`).
"""
import hashlib
import hmac
import json
import math
import os
import secrets
import threading
from datetime import datetime

import ia_equipo

_AQUI = os.path.dirname(os.path.abspath(__file__))
RUTA = os.path.join(_AQUI, "ia_config.json")
_lock = threading.RLock()
_HASH_DE_RELLENO = hashlib.sha256(b"equipo-sin-clave").hexdigest()

# El orden es el de la lista de la pantalla y el de la puesta en marcha.
ANALITICAS = (
    {"clave": "renguera", "nombre": "Renguera", "icono": "🦶", "disponible": True,
     "descripcion": "Puntúa de 1 a 5 cómo camina cada vaca al salir del ordeño y marca las que conviene revisar."},
    {"clave": "celo", "nombre": "Detección de celo", "icono": "🔥", "disponible": False,
     "descripcion": "Detecta las vacas en celo a partir de las imágenes."},
    {"clave": "mastitis", "nombre": "Detección de mastitis", "icono": "🩺", "disponible": False,
     "descripcion": "Avisa de las vacas con señales de mastitis."},
    {"clave": "score_corporal", "nombre": "Score corporal", "icono": "📏", "disponible": True,
     "descripcion": "Puntúa la condición corporal de cada vaca. Por ahora la cámara solo saca una foto de cada pasada, sin puntaje: "
                    "es el material con el que se le enseña al modelo."},
    {"clave": "peso", "nombre": "Pesaje", "icono": "⚖️", "disponible": True,
     "descripcion": "Pesa cada vaca con la balanza de la puerta de selección (el kilaje lo lee la Jetson del indicador). Esos pesajes sirven también "
                    "para calibrar el peso estimado por cámara."},
)
CLAVES = tuple(a["clave"] for a in ANALITICAS)
_NOMBRES = {a["clave"]: a["nombre"] for a in ANALITICAS}
_DISPONIBLES = {a["clave"]: a["disponible"] for a in ANALITICAS}

# Lo que se ajusta de cada análisis. `entero`: sin decimales. Los de fábrica son un punto de partida a probar con datos reales.
PARAMETROS = {
    "renguera": (
        {"clave": "score_alerta", "nombre": "Se marca la pasada desde el puntaje", "entero": False,
         "defecto": 3, "minimo": 1, "maximo": 5,
         "ayuda": "De 1 (camina bien) a 5 (renguea mucho). Desde 3 la vaca ya renguea."},
        {"clave": "pasadas_minimas", "nombre": "La vaca va a revisar si tiene al menos", "entero": True,
         "defecto": 2, "minimo": 1, "maximo": 50, "unidad": "pasadas marcadas",
         "ayuda": "Una sola pasada puede ser un mal paso: se pide que se repita."},
        {"clave": "dias", "nombre": "…dentro de los últimos", "entero": True,
         "defecto": 7, "minimo": 1, "maximo": 60, "unidad": "días", "ayuda": ""},
        {"clave": "confianza_minima", "nombre": "Solo cuentan las pasadas con confianza de al menos", "entero": True,
         "defecto": 60, "minimo": 0, "maximo": 100, "unidad": "%",
         "ayuda": "Las pasadas medidas con menos confianza se guardan pero no se cuentan."},
    ),
}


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
        numero = float(valor.strip().replace(",", ".")) if isinstance(valor, str) else float(valor)
    except (TypeError, ValueError, OverflowError):
        raise ConfigError(f"{que}: tiene que ser un número.") from None
    if not math.isfinite(numero):
        raise ConfigError(f"{que}: tiene que ser un número.")
    return int(numero) if numero.is_integer() else numero


def _parametro(especificacion: dict, valor):
    """El valor ya validado; `None` = vacío (vuelve a lo de fábrica)."""
    if _vacio(valor):
        return None
    que = especificacion["nombre"]
    numero = _numero(valor, que)
    desde, hasta = especificacion["minimo"], especificacion["maximo"]
    if especificacion["entero"] and not isinstance(numero, int):
        raise ConfigError(f"«{que}»: va sin decimales.")
    if not desde <= numero <= hasta:
        raise ConfigError(f"«{que}»: va de {desde} a {hasta}.")
    return numero


def _parametros(clave_analitica: str, valor) -> dict:
    especificaciones = {p["clave"]: p for p in PARAMETROS.get(clave_analitica, ())}
    if not isinstance(valor, dict) or set(valor) - set(especificaciones):
        raise ConfigError(f"Hay un parámetro de «{_NOMBRES[clave_analitica]}» que no existe.")
    limpio = {}
    for clave, v in valor.items():
        numero = _parametro(especificaciones[clave], v)
        if numero is not None:
            limpio[clave] = numero
    return limpio


def _analitica(clave: str, cambios, estricto: bool) -> dict:
    """Lo guardado de UN análisis. `estricto` (al guardar): no se puede encender uno que no está disponible; al leer el archivo
    ese `habilitada` simplemente no cuenta."""
    if not isinstance(cambios, dict) or set(cambios) - {"habilitada", "parametros"}:
        raise ConfigError(f"Hay un dato de «{_NOMBRES[clave]}» que no se puede guardar por acá.")
    res = {}
    if "habilitada" in cambios:
        if not isinstance(cambios["habilitada"], bool):
            raise ConfigError(f"«{_NOMBRES[clave]}»: encendido o apagado.")
        if cambios["habilitada"] and estricto and not _DISPONIBLES[clave]:
            raise ConfigError(f"«{_NOMBRES[clave]}» todavía no está disponible: no se puede encender.")
        res["habilitada"] = cambios["habilitada"]
    if "parametros" in cambios:
        res["parametros"] = _parametros(clave, cambios["parametros"])
    return res


def _limpio(cambios, estricto: bool) -> dict:
    if not isinstance(cambios, dict) or set(cambios) - set(CLAVES):
        raise ConfigError("Hay un análisis que no existe.")
    return {clave: _analitica(clave, valor, estricto) for clave, valor in cambios.items()}


def _equipo_guardado(valor) -> dict:
    """Lo guardado de la clave del equipo: el hash (64 letras y números) y cuándo se generó."""
    if not isinstance(valor, dict):
        raise ConfigError("La clave del equipo no tiene la forma esperada.")
    token_hash, creada = valor.get("token_hash"), valor.get("creada")
    if (not isinstance(token_hash, str) or len(token_hash) != 64 or set(token_hash) - set("0123456789abcdef")
            or not isinstance(creada, str)):
        raise ConfigError("La clave del equipo no tiene la forma esperada.")
    return {"token_hash": token_hash, "creada": creada}


def _del_tambo(valor) -> dict:
    """Lo guardado de un tambo, validado. Una clave que sobra se ignora (un archivo de otra versión)."""
    if not isinstance(valor, dict):
        raise ConfigError("no tiene la forma esperada.")
    res = {}
    analiticas = valor.get("analiticas", {})
    if not isinstance(analiticas, dict):
        raise ConfigError("«analiticas» no tiene la forma esperada.")
    for clave, v in analiticas.items():
        if clave in CLAVES:
            res.setdefault("analiticas", {})[clave] = _analitica(clave, v, estricto=False)
    if "equipo" in valor:
        res["equipo"] = _equipo_guardado(valor["equipo"])
    if "jetson" in valor:                    # dónde está la Jetson y sus cámaras (ver `ia_equipo`): se conserva al guardar lo demás
        try:
            res["jetson"] = ia_equipo.validar_guardado(valor["jetson"], CLAVES)
        except ia_equipo.ConfigEquipoError as exc:
            raise ConfigError(str(exc)) from None
    return res


def _completa(guardado: dict) -> dict:
    """Lo de fábrica con lo guardado encima: de cada análisis del catálogo, si está encendido y todos sus parámetros."""
    analiticas = {}
    for a in ANALITICAS:
        clave = a["clave"]
        propio = guardado.get("analiticas", {}).get(clave, {})
        parametros = {p["clave"]: p["defecto"] for p in PARAMETROS.get(clave, ())}
        parametros.update(propio.get("parametros", {}))
        analiticas[clave] = {"habilitada": bool(propio.get("habilitada", False)) and a["disponible"], "parametros": parametros,
                             "personalizados": sorted(propio.get("parametros", {}))}
    equipo = guardado.get("equipo")
    return {"analiticas": analiticas, "equipo": {"con_clave": equipo is not None, "creada": equipo["creada"] if equipo else None}}


# --------------------------------------------------------------------------- lectura y escritura
def _archivo(ruta: str) -> dict:
    """El archivo entero ({tambo: lo guardado}). Sin archivo, vacío; ilegible, `ArchivoDanado`."""
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            crudo = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise ArchivoDanado(f"No se pudo leer {os.path.basename(ruta)}.") from None
    if not isinstance(crudo, dict):
        raise ArchivoDanado(f"{os.path.basename(ruta)} no tiene la forma esperada.")
    return crudo


def _guardado_de(tambo: str, todo: dict, ruta: str) -> dict:
    try:
        return _del_tambo(todo.get(tambo, {}))
    except ConfigError as exc:
        raise ArchivoDanado(f"Lo guardado en {os.path.basename(ruta)} para este tambo no es válido: {exc}") from None


def _escribir(ruta: str, todo: dict) -> None:
    if os.path.exists(ruta):
        base, ext = os.path.splitext(ruta)
        with open(ruta, "rb") as origen, open(f"{base}.anterior{ext}", "wb") as copia:
            copia.write(origen.read())
    temporal = ruta + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(todo, f, ensure_ascii=False, indent=1)
    os.replace(temporal, ruta)


def leer(tambo: str, ruta: str | None = None) -> tuple[dict, str | None]:
    """`(configuración, problema)`. Con un archivo roto se devuelve todo apagado y el motivo, para mostrarlo."""
    ruta = ruta or RUTA
    try:
        return _completa(_guardado_de(tambo, _archivo(ruta), ruta)), None
    except ArchivoDanado as exc:
        return _completa({}), f"{exc} Se muestra todo apagado y no se guarda nada encima hasta que se arregle."


def habilitada(tambo: str, clave: str, ruta: str | None = None) -> bool:
    return leer(tambo, ruta)[0]["analiticas"].get(clave, {}).get("habilitada", False)


def habilitadas(tambo: str, ruta: str | None = None) -> set:
    return {c for c, a in leer(tambo, ruta)[0]["analiticas"].items() if a["habilitada"]}


def parametros(tambo: str, clave: str, ruta: str | None = None) -> dict:
    return dict(leer(tambo, ruta)[0]["analiticas"][clave]["parametros"])


def catalogo() -> list:
    """El catálogo con las especificaciones de los parámetros: lo que la pantalla necesita para dibujarse sin repetirlo."""
    return [{**a, "parametros": [dict(p) for p in PARAMETROS.get(a["clave"], ())]} for a in ANALITICAS]


def guardar(tambo: str, cambios, ruta: str | None = None) -> dict:
    """Cambia lo que venga en `cambios` ({análisis: {habilitada, parametros}}) y deja el resto. Los parámetros de un análisis se
    reemplazan enteros (vacío = fábrica). Devuelve la configuración completa que quedó."""
    limpios = _limpio(cambios, estricto=True)
    ruta = ruta or RUTA
    with _lock:
        todo = _archivo(ruta)
        guardado = _guardado_de(tambo, todo, ruta)
        analiticas = guardado.setdefault("analiticas", {})
        for clave, nuevo in limpios.items():
            analiticas[clave] = {**analiticas.get(clave, {}), **nuevo}
            if not analiticas[clave].get("parametros"):
                analiticas[clave].pop("parametros", None)
        _escribir(ruta, {**todo, tambo: guardado})
    return _completa(guardado)


# --------------------------------------------------------------------------- la clave del equipo de visión
def _hash(clave) -> str:
    return hashlib.sha256((clave if isinstance(clave, str) else "").encode("utf-8")).hexdigest()


def clave_nueva(tambo: str, ruta: str | None = None) -> str:
    """Genera la clave del equipo de ese tambo (la anterior deja de servir) y la devuelve: es la ÚNICA vez que se ve."""
    ruta = ruta or RUTA
    clave = secrets.token_urlsafe(32)
    with _lock:
        todo = _archivo(ruta)
        guardado = _guardado_de(tambo, todo, ruta)
        guardado["equipo"] = {"token_hash": _hash(clave), "creada": datetime.now().isoformat(timespec="seconds")}
        _escribir(ruta, {**todo, tambo: guardado})
    return clave


def clave_valida(tambo: str, candidato, ruta: str | None = None) -> bool:
    """¿Es la clave del equipo de ese tambo? Siempre hace UNA comparación de hashes (con uno de relleno si el tambo no tiene
    clave) para que no se distinga por el tiempo de respuesta. Con el archivo roto, no."""
    ruta = ruta or RUTA
    try:
        equipo = _guardado_de(tambo, _archivo(ruta), ruta).get("equipo")
    except ArchivoDanado:
        equipo = None
    esperado = equipo["token_hash"] if equipo else _HASH_DE_RELLENO
    coincide = hmac.compare_digest(_hash(candidato), esperado)
    return bool(coincide and equipo is not None and isinstance(candidato, str) and candidato != "")


# --------------------------------------------------------------------------- la Jetson: dónde está, sus cámaras y qué mira cada análisis
def clave_de_control(tambo: str, ruta: str | None = None) -> str | None:
    """Con qué se firman los pedidos a la Jetson de ese tambo: el hash SHA-256 de su clave (el mismo que se guarda para reconocerla).
    La Jetson calcula el mismo hash de su `LACTIA_CLAVE`. `None` si el tambo todavía no generó la clave, o si el archivo está roto."""
    try:
        equipo = _guardado_de(tambo, _archivo(ruta or RUTA), ruta or RUTA).get("equipo")
    except ArchivoDanado:
        return None
    return equipo["token_hash"] if equipo else None


def jetson_de(tambo: str, ruta: str | None = None) -> tuple[dict, str | None]:
    """`(lo guardado de la Jetson, problema)`. Con el archivo roto se devuelve lo vacío y el motivo, para mostrarlo."""
    ruta = ruta or RUTA
    try:
        return _guardado_de(tambo, _archivo(ruta), ruta).get("jetson") or ia_equipo.vacio(), None
    except ArchivoDanado as exc:
        return ia_equipo.vacio(), f"{exc} Se muestra todo vacío y no se guarda nada encima hasta que se arregle."


def guardar_jetson(tambo: str, cambios, ruta: str | None = None) -> dict:
    """Cambia lo que venga en `cambios` (`host`, `puerto`, `camaras`, `procesos`) y deja el resto. Si cambia lo que se le manda a la
    Jetson (cámaras o a qué cámara mira cada análisis) sube la versión. Devuelve lo que quedó. Las contraseñas de las cámaras no pasan
    por acá: no se guardan."""
    ruta = ruta or RUTA
    with _lock:
        todo = _archivo(ruta)
        guardado = _guardado_de(tambo, todo, ruta)
        try:
            nuevo = ia_equipo.combinar(guardado.get("jetson") or ia_equipo.vacio(), cambios, CLAVES)
        except ia_equipo.ConfigEquipoError as exc:
            raise ConfigError(str(exc)) from None
        guardado["jetson"] = nuevo
        _escribir(ruta, {**todo, tambo: guardado})
    return nuevo
