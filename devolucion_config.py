"""Configuración de la «Devolución semanal»: por tambo, a qué hora arranca el día, nombre de cada turno, cuántos sectores
tiene la fosa, quién está en cada uno, los objetivos y los turnos marcados con un imprevisto.

Vive en `devolucion_config.json`, **fuera de git** porque tiene nombres de personas. Antes de pisarlo queda una copia en
`devolucion_config.anterior.json`. Un archivo que existe y no se puede leer no se pisa nunca (`ArchivoDanado`).

Diseño: docs/superpowers/specs/2026-12-05-devolucion-semanal-design.md
"""
import datetime
import json
import math
import os
import re
import threading

_AQUI = os.path.dirname(os.path.abspath(__file__))
RUTA = os.path.join(_AQUI, "devolucion_config.json")
_lock = threading.Lock()

MAX_NOMBRE, MAX_NOTA, MAX_SECTORES = 40, 200, 10

OBJETIVOS = ("vacas_h_verde", "vacas_h_rojo", "brete_verde_s", "brete_rojo_s", "completo_s", "salida_s", "retiro_s",
             "ingreso_s", "primera_s", "colocacion_s", "ordene_s", "pct_rapidos", "pct_lentos", "vuelta_s",
             "id_pezonera_s", "pct_forzadas", "pct_sin_id")

# De arranque, solo para el tambo cuyo informe se tomó de modelo. Los demás empiezan sin objetivos: un objetivo que nadie
# fijó no puede pintar nada de verde ni de rojo.
_ARRANQUE = {
    "lamartina_local": {
        "dia_arranca": "06:00", "sectores": 3,
        "objetivos": {"vacas_h_verde": 198, "vacas_h_rojo": 190, "brete_verde_s": 1080, "brete_rojo_s": 1320,
                      "completo_s": 1020, "salida_s": 180, "retiro_s": 780, "ingreso_s": 120, "primera_s": 210,
                      "colocacion_s": 120, "ordene_s": 570, "pct_rapidos": 60, "pct_lentos": 5},
    },
}

_CAMBIABLES = ("dia_arranca", "sectores", "turnos", "reemplazos", "objetivos")
_HORA = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_TURNO = re.compile(r"(\d{4}-\d{2}-\d{2})\|\d{1,3}")
_REEMPLAZO = re.compile(r"(\d{4}-\d{2}-\d{2})\|\d{1,3}\|([1-9]|10)")


class ConfigError(ValueError):
    """Lo que se quiso guardar no es válido."""


class ArchivoDanado(ConfigError):
    """El archivo guardado no se puede leer o no es válido: no se pisa hasta que alguien lo arregle."""


# --------------------------------------------------------------------------- validación
def _texto(valor, maximo: int, que: str) -> str:
    if not isinstance(valor, str):
        raise ConfigError(f"{que}: tiene que ser un texto.")
    limpio = " ".join("".join(c if c.isprintable() else " " for c in valor).split())
    if len(limpio) > maximo:
        raise ConfigError(f"{que}: hasta {maximo} caracteres.")
    return limpio


def _fecha_valida(texto: str) -> bool:
    try:
        datetime.date.fromisoformat(texto)
    except ValueError:
        return False
    return True


def _dia_arranca(valor) -> str:
    if not isinstance(valor, str) or not _HORA.fullmatch(valor):
        raise ConfigError("La hora en que arranca el día va como HH:MM (por ejemplo 06:00).")
    return valor


def _sectores(valor) -> int:
    if isinstance(valor, str) and valor.strip().isdigit():
        valor = int(valor)
    if isinstance(valor, bool) or not isinstance(valor, int) or not 0 <= valor <= MAX_SECTORES:
        raise ConfigError(f"La cantidad de sectores va de 0 a {MAX_SECTORES}.")
    return valor


def _numero(valor, clave: str):
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    if isinstance(valor, bool):
        raise ConfigError(f"Objetivo {clave}: tiene que ser un número.")
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        raise ConfigError(f"Objetivo {clave}: tiene que ser un número.") from None
    if not math.isfinite(numero) or numero < 0 or (clave.startswith("pct_") and numero > 100):
        raise ConfigError(f"Objetivo {clave}: fuera de rango.")
    return int(numero) if numero.is_integer() else numero


def _objetivos(valor) -> dict:
    if not isinstance(valor, dict) or set(valor) - set(OBJETIVOS):
        raise ConfigError("Hay un objetivo que no existe.")
    return {clave: _numero(v, clave) for clave, v in valor.items()}


def _turnos(valor) -> dict:
    if not isinstance(valor, dict):
        raise ConfigError("Los turnos no tienen la forma esperada.")
    res = {}
    for numero, turno in valor.items():
        if not str(numero).isdigit() or not isinstance(turno, dict) or set(turno) - {"nombre", "sectores"}:
            raise ConfigError("Los turnos no tienen la forma esperada.")
        nombres = turno.get("sectores") or []
        if not isinstance(nombres, list) or len(nombres) > MAX_SECTORES:
            raise ConfigError(f"Cada turno tiene hasta {MAX_SECTORES} sectores.")
        res[str(numero)] = {"nombre": _texto(turno.get("nombre") or "", MAX_NOMBRE, "Nombre del turno"),
                            "sectores": [_texto(n or "", MAX_NOMBRE, "Nombre") for n in nombres]}
    return res


def _reemplazos(valor) -> dict:
    if not isinstance(valor, dict):
        raise ConfigError("Los reemplazos no tienen la forma esperada.")
    res = {}
    for clave, nombre in valor.items():
        partes = _REEMPLAZO.fullmatch(str(clave))
        if not partes or not _fecha_valida(partes.group(1)):
            raise ConfigError("Un reemplazo tiene mal el día, el turno o el sector.")
        limpio = _texto(nombre or "", MAX_NOMBRE, "Nombre")
        if limpio:
            res[str(clave)] = limpio
    return res


def _turno_id(valor) -> str:
    partes = _TURNO.fullmatch(str(valor))
    if not partes or not _fecha_valida(partes.group(1)):
        raise ConfigError("El turno no es válido.")
    return str(valor)


def _imprevistos(valor) -> dict:
    if not isinstance(valor, dict):
        raise ConfigError("Las marcas de imprevisto no tienen la forma esperada.")
    res = {}
    for clave, marca in valor.items():
        if not isinstance(marca, dict) or not isinstance(marca.get("imprevisto"), bool):
            raise ConfigError("Las marcas de imprevisto no tienen la forma esperada.")
        res[_turno_id(clave)] = {"imprevisto": marca["imprevisto"],
                                 "nota": _texto(marca.get("nota") or "", MAX_NOTA, "Nota")}
    return res


_VALIDAR = {"dia_arranca": _dia_arranca, "sectores": _sectores, "turnos": _turnos, "reemplazos": _reemplazos,
            "objetivos": _objetivos, "imprevistos": _imprevistos}


def defectos(tambo: str) -> dict:
    arranque = _ARRANQUE.get(tambo, {})
    return {"dia_arranca": arranque.get("dia_arranca", "00:00"), "sectores": arranque.get("sectores", 0),
            "turnos": {}, "reemplazos": {}, "imprevistos": {},
            "objetivos": {clave: arranque.get("objetivos", {}).get(clave) for clave in OBJETIVOS}}


def _completa(tambo: str, guardado) -> dict:
    """Lo de arranque con lo guardado encima, validado entero. Un objetivo guardado vacío queda vacío; uno que nunca se
    guardó toma el de arranque."""
    if not isinstance(guardado, dict) or set(guardado) - set(_VALIDAR):
        raise ConfigError("No tiene la forma esperada.")
    cfg = defectos(tambo)
    for clave, valor in guardado.items():
        limpio = _VALIDAR[clave](valor)
        cfg[clave] = {**cfg[clave], **limpio} if clave == "objetivos" else limpio
    o = cfg["objetivos"]
    if None not in (o["vacas_h_verde"], o["vacas_h_rojo"]) and o["vacas_h_rojo"] > o["vacas_h_verde"]:
        raise ConfigError("Vacas por hora: el rojo no puede estar por encima del verde.")
    if None not in (o["brete_verde_s"], o["brete_rojo_s"]) and o["brete_verde_s"] > o["brete_rojo_s"]:
        raise ConfigError("Brete: el verde no puede durar más que el rojo.")
    return cfg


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
    guardado = todo.get(tambo, {})
    try:
        _completa(tambo, guardado)
    except ConfigError as exc:
        raise ArchivoDanado(f"Lo guardado en {os.path.basename(ruta)} para este tambo no es válido: {exc}") from None
    return guardado


def leer(tambo: str, ruta: str | None = None) -> tuple[dict, str | None]:
    """`(configuración, problema)`. Con un archivo roto se devuelve la de arranque y el motivo, para mostrarlo."""
    ruta = ruta or RUTA
    try:
        return _completa(tambo, _guardado_de(tambo, _archivo(ruta), ruta)), None
    except ArchivoDanado as exc:
        return defectos(tambo), f"{exc} Se muestra la configuración de arranque y no se guarda nada encima."


def _escribir(ruta: str, todo: dict) -> None:
    if os.path.exists(ruta):
        base, ext = os.path.splitext(ruta)
        with open(ruta, "rb") as origen, open(f"{base}.anterior{ext}", "wb") as copia:
            copia.write(origen.read())
    temporal = ruta + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(todo, f, ensure_ascii=False, indent=1)
    os.replace(temporal, ruta)


def guardar(tambo: str, cambios: dict, ruta: str | None = None) -> dict:
    """Cambia lo que venga en `cambios` (turnos y reemplazos se reemplazan enteros; los objetivos, uno por uno) y deja el
    resto. Devuelve la configuración completa que quedó."""
    if not isinstance(cambios, dict) or set(cambios) - set(_CAMBIABLES):
        raise ConfigError("Hay un dato que no se puede guardar por acá.")
    limpios = {clave: _VALIDAR[clave](valor) for clave, valor in cambios.items()}
    ruta = ruta or RUTA
    with _lock:
        todo = _archivo(ruta)
        guardado = dict(_guardado_de(tambo, todo, ruta))
        for clave, valor in limpios.items():
            guardado[clave] = {**guardado.get(clave, {}), **valor} if clave == "objetivos" else valor
        cfg = _completa(tambo, guardado)
        _escribir(ruta, {**todo, tambo: guardado})
    return cfg


def marcar_imprevisto(tambo: str, turno_id: str, imprevisto: bool | None, nota: str = "",
                      ruta: str | None = None) -> dict:
    """Marca (True) o desmarca (False) un turno a mano; None vuelve a lo automático."""
    turno_id = _turno_id(turno_id)
    if imprevisto is not None and not isinstance(imprevisto, bool):
        raise ConfigError("La marca tiene que ser sí, no o automática.")
    nota = _texto(nota or "", MAX_NOTA, "Nota")
    ruta = ruta or RUTA
    with _lock:
        todo = _archivo(ruta)
        guardado = dict(_guardado_de(tambo, todo, ruta))
        marcas = dict(guardado.get("imprevistos", {}))
        if imprevisto is None:
            marcas.pop(turno_id, None)
        else:
            marcas[turno_id] = {"imprevisto": imprevisto, "nota": nota}
        guardado["imprevistos"] = marcas
        cfg = _completa(tambo, guardado)
        _escribir(ruta, {**todo, tambo: guardado})
    return cfg
