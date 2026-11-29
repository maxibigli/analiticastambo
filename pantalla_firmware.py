"""Actualización por WiFi de la pantalla táctil (ESP32-P4): qué programa se le ofrece y qué cuenta ella.

El administrador sube en ⚙ Configuración › 📲 Pantalla táctil el archivo que arma el compilador del proyecto de la pantalla;
publicarlo es dar la orden de instalar. La pantalla pregunta cada minuto, baja lo publicado y **solo lo instala si está
firmado con la clave del proyecto**: eso lo comprueba ella. Acá se mira que sea su programa y que venga firmado y entero,
para avisar al subirlo y no cuando ya lo rechazó.

Todo queda en `pantalla_firmware/`, fuera de git (el programa lleva adentro la clave del WiFi). Lo publicado no se borra.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import struct
import threading
import zlib

CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pantalla_firmware")
MAXIMO = 6 * 1024 * 1024        # cada lugar para el programa en la pantalla (partitions.csv del proyecto de la pantalla)
PROYECTO = "pantalla_lactia"
_CHIP_ESP32P4 = 18
_SECTOR = 4096                  # la firma ocupa el último sector de la imagen
_CUBIERTO_POR_CRC = 1196        # bytes del bloque de firma que verifica su CRC
_CAMPOS = ("publicacion", "archivo", "id", "version", "compilado", "idf", "tamano", "quien", "cuando")
_candado = threading.Lock()


class FirmwareError(ValueError):
    """Un archivo que no se puede publicar. El texto es para el administrador."""


def _texto(datos: bytes, desde: int, largo: int) -> str:
    return datos[desde:desde + largo].split(b"\0")[0].decode("ascii", "replace")


def _compilado(texto: str) -> str:
    """«Nov 28 2026 14:02:19», como lo escribe el compilador, en formato ISO. Si no se entiende queda como vino."""
    try:
        return datetime.datetime.strptime(texto.strip(), "%b %d %Y %H:%M:%S").isoformat()
    except ValueError:
        return texto.strip()


def leer_imagen(datos: bytes) -> dict:
    """Qué programa es: `id` (la huella que la pantalla también conoce del suyo), versión, compilación y tamaño.
    Formato de una imagen de ESP-IDF: cabecera (24 B) + cabecera de segmento (8 B) + descripción de la app, y al final
    un sector con la firma (Secure Boot V2, RSA)."""
    if len(datos) > MAXIMO:
        raise FirmwareError(f"El archivo no entra en la pantalla (máximo {MAXIMO // 1048576} MB).")
    if len(datos) < 288 or datos[0] != 0xE9 or datos[32:36] != struct.pack("<I", 0xABCD5432):
        raise FirmwareError("Ese archivo no es un programa de la pantalla. Es el que se llama pantalla_lactia.bin, "
                            "en la carpeta build del proyecto de la pantalla.")
    if struct.unpack_from("<H", datos, 12)[0] != _CHIP_ESP32P4:
        raise FirmwareError("Ese programa es para otro chip, no para la pantalla (ESP32-P4).")
    if _texto(datos, 80, 32) != PROYECTO:
        raise FirmwareError(f"Ese programa es de otro proyecto («{_texto(datos, 80, 32)}»), no de la pantalla.")
    firma = datos[-_SECTOR:]
    if len(datos) % _SECTOR or len(datos) < 2 * _SECTOR or firma[0] != 0xE7 or firma[1] != 0x02:
        raise FirmwareError("El archivo no está firmado (o llegó cortado) y la pantalla lo rechazaría. "
                            "Hay que subir el pantalla_lactia.bin compilado con la clave del proyecto.")
    if (struct.unpack_from("<I", firma, _CUBIERTO_POR_CRC)[0] != zlib.crc32(firma[:_CUBIERTO_POR_CRC])
            or firma[4:36] != hashlib.sha256(datos[:-_SECTOR]).digest()):
        raise FirmwareError("El archivo está dañado: la firma no corresponde a su contenido. Volvé a copiarlo.")
    return {"id": datos[176:208].hex(), "version": _texto(datos, 48, 32), "idf": _texto(datos, 144, 32),
            "compilado": _compilado(f"{_texto(datos, 128, 16)} {_texto(datos, 112, 16)}"), "tamano": len(datos)}


def _escribir(nombre: str, contenido: bytes) -> None:
    """Escribe de una vez (archivo aparte y cambio de nombre): nunca queda uno por la mitad."""
    os.makedirs(CARPETA, exist_ok=True)
    ruta = os.path.join(CARPETA, nombre)
    with open(ruta + ".tmp", "wb") as f:
        f.write(contenido)
    os.replace(ruta + ".tmp", ruta)


def _escribir_json(nombre: str, dato: dict) -> None:
    _escribir(nombre, json.dumps(dato, ensure_ascii=False, indent=1).encode("utf-8"))


def _leer_json(nombre: str) -> dict | None:
    try:
        with open(os.path.join(CARPETA, nombre), "r", encoding="utf-8") as f:
            dato = json.load(f)
    except (OSError, ValueError):
        return None
    return dato if isinstance(dato, dict) else None


def publicar(datos: bytes, quien: str, ahora: datetime.datetime | None = None) -> dict:
    """Guarda el programa y lo deja como el que la pantalla tiene que instalar. El número de publicación (la fecha y hora)
    es lo que distingue dos intentos: volver a publicar el mismo archivo es pedirle que lo pruebe de nuevo."""
    info = leer_imagen(datos)
    ahora = (ahora or datetime.datetime.now()).replace(microsecond=0)
    with _candado:
        os.makedirs(CARPETA, exist_ok=True)
        momento = ahora
        while any(n.startswith(f"pantalla_{momento:%Y%m%d%H%M%S}_") for n in os.listdir(CARPETA)):
            momento += datetime.timedelta(seconds=1)
        publicacion = f"{momento:%Y%m%d%H%M%S}"
        nombre = f"pantalla_{publicacion}_{info['id'][:8]}.bin"
        _escribir(nombre, datos)
        registro = {"publicacion": publicacion, "archivo": nombre, **info, "quien": quien, "cuando": ahora.isoformat()}
        _escribir_json("publicado.json", registro)
    return registro


def retirar(quien: str, ahora: datetime.datetime | None = None) -> None:
    """Deja de ofrecer lo publicado. Los archivos quedan."""
    ahora = (ahora or datetime.datetime.now()).replace(microsecond=0)
    with _candado:
        _escribir_json("publicado.json", {"publicacion": None, "retirado_por": quien, "cuando": ahora.isoformat()})


def publicado() -> dict | None:
    with _candado:
        r = _leer_json("publicado.json")
    if not r or not r.get("publicacion") or any(c not in r for c in _CAMPOS):
        return None
    if not re.fullmatch(r"pantalla_\d{14}_[0-9a-f]{8}\.bin", str(r["archivo"])):
        return None
    ruta = os.path.join(CARPETA, r["archivo"])
    if not os.path.isfile(ruta) or os.path.getsize(ruta) != r["tamano"]:
        return None
    return r


def oferta() -> dict:
    """Lo que se le contesta a la pantalla."""
    p = publicado()
    if not p:
        return {"publicado": False}
    return {"publicado": True, **{c: p[c] for c in ("id", "publicacion", "version", "tamano")}}


def archivo_publicado(publicacion: str) -> str | None:
    """La ruta del archivo vigente, solo si `publicacion` es la vigente: de acá no sale ningún otro archivo."""
    p = publicado()
    if not p or publicacion != p["publicacion"]:
        return None
    return os.path.join(CARPETA, p["archivo"])


def anotar_consulta(ip: str, datos, ahora: datetime.datetime | None = None) -> None:
    """Lo último que contó la pantalla. Llega de la red sin sesión: todo se recorta y se limpia."""
    ahora = (ahora or datetime.datetime.now()).replace(microsecond=0)

    def limpio(clave: str, sobra: str) -> str:
        return re.sub(sobra, "", str(datos.get(clave, "")))[:40]

    huella, rechazada = str(datos.get("id", "")), str(datos.get("rechazada", ""))
    anotacion = {"cuando": ahora.isoformat(), "ip": str(ip)[:45],
                 "id": huella if re.fullmatch(r"[0-9a-f]{64}", huella) else "",
                 "version": limpio("version", r"[^\w.+\- ]"),
                 "compilado": _compilado(limpio("compilado", r"[^\w:\- ]")),
                 "rechazada": rechazada if re.fullmatch(r"\d{14}", rechazada) else "",
                 "en_prueba": datos.get("en_prueba") == "1"}
    with _candado:
        _escribir_json("pantalla.json", anotacion)


def ultima_consulta() -> dict | None:
    with _candado:
        return _leer_json("pantalla.json")


def estado_instalacion(publicacion: dict | None, consulta: dict | None) -> str:
    """En qué anda: sin_publicar, sin_consultas, pendiente, rechazada, probando o instalada."""
    if not publicacion:
        return "sin_publicar"
    if not consulta or not consulta.get("id"):
        return "sin_consultas"
    if consulta["id"] == publicacion["id"]:
        return "probando" if consulta.get("en_prueba") else "instalada"
    if consulta.get("rechazada") == publicacion["publicacion"]:
        return "rechazada"
    return "pendiente"
