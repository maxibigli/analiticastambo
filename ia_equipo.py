# -*- coding: utf-8 -*-
"""El equipo de visión del tambo (la Jetson) visto desde LactIA: dónde está, qué cámaras tiene, qué se le pide y cómo se le habla.

LactIA le habla a la Jetson por HTTP, dentro de la red del tambo, con pedidos FIRMADOS. El motor de la Jetson es otro proyecto (privado);
lo que se acuerda entre los dos está en `docs/ia-equipo-de-vision.md` (sección «Control desde LactIA»).

  * **Qué se guarda acá** (`ia_analiticas`, en `ia_config.json`, fuera de git): la dirección y el puerto de la Jetson, sus cámaras (nombre,
    dónde está cada una, usuario) y a qué cámara mira cada análisis. **Las contraseñas de las cámaras NO se guardan en LactIA**: se mandan
    a la Jetson en el momento (`PUT .../camaras/<id>/clave`) y quedan solo allá.
  * **Cómo se firma**: no hace falta una segunda clave. La Jetson ya tiene la clave del tambo (`LACTIA_CLAVE`) y LactIA guarda su hash
    SHA-256 (`ia_analiticas.clave_de_control`): los dos pueden calcular lo mismo, y ese hash es la llave de la firma HMAC-SHA256 de cada
    pedido (momento, número único, método, ruta y cuerpo). La llave no viaja nunca; una firma sirve una sola vez y solo unos minutos. Con
    el hash solo no se puede mandar eventos a LactIA (ahí se compara el hash de lo que llega, y el hash de un hash no coincide).
  * **Adónde se habla**: solo a la dirección guardada, y solo si es de la red del tambo (192.168.x.x, 10.x.x.x, 172.16-31.x.x, local): LactIA
    no es un puente hacia internet. Un nombre se resuelve en cada pedido y se conecta a la dirección que salió, no al nombre.
  * **Qué NO hace**: no sigue redirecciones, no usa proxies, no manda la firma a ningún otro lado y lee como mucho una cantidad acotada de
    bytes de lo que conteste. Lo que la Jetson cuenta de sí misma se vuelve a armar campo por campo (`limpiar_estado`): lo que no está en la
    lista se descarta y todo lo que se muestra se escapa en la pantalla.
  * **No cifra**: el pedido viaja por la red del tambo en claro (autenticado e íntegro, pero legible para quien esté en esa red). La
    contraseña de una cámara pasa por ahí una vez; las cámaras mismas ya mandan su video y su clave por esa red.
"""
import hashlib
import hmac
import http.client
import ipaddress
import json
import re
import secrets
import socket
import time
from typing import NamedTuple

PUERTO_DE_FABRICA = 8780
VENTANA_S = 300                       # una firma sirve este tiempo (la Jetson usa el mismo número)
MAX_CAMARAS = 8
MAX_JSON_BYTES = 262_144
MAX_FOTO_BYTES = 3_000_000
ROLES = (("manga", "Manga de salida"), ("entrada", "Entrada de la rotativa"), ("apartadora", "Apartadora"), ("otra", "Otra"))
PROTOCOLOS = ("rtsp", "http")
PUERTO_DE_PROTOCOLO = {"rtsp": 554, "http": 80}
FPS_MAX = 30
# Cómo se le pone el número a las vacas que mide la cámara (ver `ia_identificacion`). Hoy: cruzando la hora con las lecturas de la
# puerta de selección de DelPro, o dejándolas sin número. «lector» (un lector propio en la Jetson) se suma cuando exista.
IDENTIFICACIONES = (("delpro", "Cruzando la hora con las lecturas de la puerta de DelPro"), ("ninguna", "Sin número de vaca"))
PUERTAS_MAX = 9
MOTORES_DE_CAPTURA = ("ffmpeg", "opencv")      # con qué abre la Jetson las cámaras de red (el `ffmpeg` de NVIDIA, por ejemplo, no puede)
DESFASE_MAX_S = 600
_CAMPOS_DE_CAMARA = ("id", "nombre", "rol", "protocolo", "host", "puerto", "ruta", "usuario", "activa", "fps")
_CAMPOS_DE_PROCESO = ("camara", "identificacion", "puertas", "desfase_s")

_RE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,23}")
_RE_NOMBRE_DE_RED = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")
_RE_RUTA = re.compile(r"/[A-Za-z0-9._~!$&'()*+,;=:@%/?-]{0,199}")
_RE_USUARIO = re.compile(r"[A-Za-z0-9._@+-]{1,60}")
MAX_CLAVE_CAMARA = 128
# Las únicas redes con las que LactIA habla: la del tambo (privadas) y esta misma PC. Nada de lo que `ipaddress` llama «privado» por
# otras razones (link-local de la nube, documentación, reservadas): una lista corta y explícita.
_REDES_LOCALES = tuple(ipaddress.ip_network(red) for red in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"))


class ConfigEquipoError(ValueError):
    """Algo de lo que se quiso guardar está mal. El mensaje está listo para mostrarlo."""


class ErrorDeEquipo(Exception):
    """No se pudo hablar con la Jetson, o contestó algo que no sirve. El mensaje está listo para mostrarlo."""


class RespuestaEquipo(NamedTuple):
    codigo: int
    datos: dict | None        # el cuerpo, si era un objeto JSON
    cuerpo: bytes
    tipo: str                 # el Content-Type que dijo


# --------------------------------------------------------------------------- direcciones
def es_de_la_red_local(ip) -> bool:
    return bool(ip.version == 4 and any(ip in red for red in _REDES_LOCALES))


def validar_host(valor, que: str = "La dirección") -> str:
    """Una IP de la red del tambo o un nombre (sin `http://`, sin puerto, sin ruta). Devuelve el texto limpio."""
    if not isinstance(valor, str):
        raise ConfigEquipoError(f"{que} tiene que ser texto.")
    texto = valor.strip()
    if not texto:
        raise ConfigEquipoError(f"{que} no puede quedar vacía.")
    if len(texto) > 253 or any(not 33 <= ord(c) <= 126 for c in texto):
        raise ConfigEquipoError(f"{que} tiene letras que no sirven: tiene que ser una IP (192.168.1.50) o un nombre sin espacios.")
    if any(c in texto for c in "/:@?#\\"):
        raise ConfigEquipoError(f"{que} va sola, sin «http://», sin puerto y sin ruta (el puerto se escribe aparte).")
    try:
        ip = ipaddress.ip_address(texto)
    except ValueError:
        ip = None
    if ip is not None:
        if ip.version != 4:
            raise ConfigEquipoError(f"{que} tiene que ser una dirección IPv4 (como 192.168.1.50).")
        if not es_de_la_red_local(ip):
            raise ConfigEquipoError(f"{que} tiene que ser de la red del tambo (192.168.x.x, 10.x.x.x o 172.16 a 31.x.x): LactIA no habla "
                                    "con equipos de internet.")
        return str(ip)
    if not _RE_NOMBRE_DE_RED.fullmatch(texto) or texto.replace(".", "").isdigit():
        raise ConfigEquipoError(f"{que} tiene que ser una IP (192.168.1.50) o un nombre de la red, solo con letras, números y guiones.")
    return texto.lower()


def validar_puerto(valor, que: str = "El puerto", defecto: int | None = None) -> int:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if defecto is None:
            raise ConfigEquipoError(f"{que} no puede quedar vacío.")
        return defecto
    if isinstance(valor, bool):
        raise ConfigEquipoError(f"{que} tiene que ser un número de 1 a 65535.")
    if isinstance(valor, str):
        texto = valor.strip()
        if not texto.isdigit() or not texto.isascii():
            raise ConfigEquipoError(f"{que} tiene que ser un número de 1 a 65535.")
        valor = int(texto)
    elif isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    if not isinstance(valor, int) or not 1 <= valor <= 65535:
        raise ConfigEquipoError(f"{que} tiene que ser un número de 1 a 65535.")
    return valor


def resolver(host: str, puerto: int) -> str:
    """La IPv4 a la que hay que conectarse. Si `host` es un nombre, tiene que resolver SOLO a direcciones de la red del tambo."""
    try:
        ip = ipaddress.ip_address(host)
        if not es_de_la_red_local(ip):
            raise ErrorDeEquipo(f"La dirección {host} no es de la red del tambo.")
        return str(ip)
    except ValueError:
        pass
    try:
        encontradas = {i[4][0] for i in socket.getaddrinfo(host, puerto, socket.AF_INET, socket.SOCK_STREAM)}
    except OSError:
        raise ErrorDeEquipo(f"No se encuentra «{host}» en la red: revisá el nombre o usá la dirección IP.") from None
    if not encontradas or not all(es_de_la_red_local(ipaddress.ip_address(a)) for a in encontradas):
        raise ErrorDeEquipo(f"«{host}» apunta fuera de la red del tambo: LactIA solo habla con equipos de la red local.")
    return sorted(encontradas)[0]


# --------------------------------------------------------------------------- lo que se guarda
def _texto_corto(valor, que: str, maximo: int, obligatorio: bool = True) -> str:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if obligatorio:
            raise ConfigEquipoError(f"{que} no puede quedar vacío.")
        return ""
    if not isinstance(valor, str):
        raise ConfigEquipoError(f"{que} tiene que ser texto.")
    texto = valor.strip()
    if len(texto) > maximo or any(ord(c) < 32 for c in texto):
        raise ConfigEquipoError(f"{que} tiene que ser texto de una línea, de hasta {maximo} letras.")
    return texto


def validar_id_de_camara(valor) -> str:
    if not isinstance(valor, str) or not _RE_ID.fullmatch(valor):
        raise ConfigEquipoError("El identificador de una cámara va en minúsculas, números, «-» o «_» (hasta 24), por ejemplo manga1.")
    return valor


def _sobrantes(crudo: dict, permitidos, que: str) -> None:
    """Al GUARDAR no se acepta un dato que no se sabe guardar (mejor un error que perderlo en silencio). Una contraseña que venga
    en la cámara lo dice con todas las letras: va por su ruta, no se guarda en LactIA."""
    de_mas = sorted(str(c)[:30] for c in set(crudo) - set(permitidos))
    if not de_mas:
        return
    if any(parte in c.lower() for c in de_mas for parte in ("clave", "contra", "pass", "pwd", "token", "key", "secret")):
        raise ConfigEquipoError(f"{que} no puede llevar contraseñas ni claves: la de una cámara se manda aparte a la Jetson y LactIA no la guarda.")
    raise ConfigEquipoError(f"{que} lleva datos que no se pueden guardar: {', '.join(de_mas)}.")


def validar_camara(crudo, estricto: bool = True) -> dict:
    """Una cámara como se guarda: sin contraseña (esa vive solo en la Jetson). `estricto` (al guardar): un dato de más es un error;
    al leer el archivo se ignora (puede ser de otra versión)."""
    if not isinstance(crudo, dict):
        raise ConfigEquipoError("Cada cámara tiene que ser un objeto.")
    if estricto:
        _sobrantes(crudo, _CAMPOS_DE_CAMARA, "Una cámara")
    id_ = validar_id_de_camara(crudo.get("id"))
    nombre = _texto_corto(crudo.get("nombre"), f"El nombre de la cámara {id_}", 60)
    roles = [r for r, _ in ROLES]
    rol = crudo.get("rol", "otra")
    if rol not in roles:
        raise ConfigEquipoError(f"El rol de la cámara {id_} tiene que ser uno de: {', '.join(roles)}.")
    protocolo = crudo.get("protocolo", "rtsp")
    if protocolo not in PROTOCOLOS:
        raise ConfigEquipoError(f"El protocolo de la cámara {id_} tiene que ser rtsp o http.")
    host = validar_host(crudo.get("host"), f"La dirección de la cámara {id_}")
    puerto = validar_puerto(crudo.get("puerto"), f"El puerto de la cámara {id_}", PUERTO_DE_PROTOCOLO[protocolo])
    ruta = crudo.get("ruta", "")
    ruta = "" if ruta is None else ruta
    if not isinstance(ruta, str) or (ruta.strip() and not _RE_RUTA.fullmatch(ruta.strip())):
        raise ConfigEquipoError(f"La ruta de la cámara {id_} tiene que empezar con «/» y no puede llevar espacios ni «://» "
                                "(por ejemplo /Streaming/Channels/101).")
    ruta = ruta.strip()
    if "://" in ruta:
        raise ConfigEquipoError(f"La ruta de la cámara {id_} no puede llevar «://»: va solo la parte que sigue a la dirección.")
    usuario = crudo.get("usuario", "")
    usuario = "" if usuario is None else usuario
    if not isinstance(usuario, str) or (usuario.strip() and not _RE_USUARIO.fullmatch(usuario.strip())):
        raise ConfigEquipoError(f"El usuario de la cámara {id_} tiene letras que no sirven (hasta 60: letras, números y . _ @ + -).")
    activa = crudo.get("activa", True)
    if not isinstance(activa, bool):
        raise ConfigEquipoError(f"«activa» de la cámara {id_} tiene que ser sí o no.")
    fps = crudo.get("fps", 10)
    if isinstance(fps, bool) or not isinstance(fps, (int, float)) or not 1 <= fps <= FPS_MAX or int(fps) != fps:
        raise ConfigEquipoError(f"Los cuadros por segundo de la cámara {id_} van de 1 a {FPS_MAX}.")
    return {"id": id_, "nombre": nombre, "rol": rol, "protocolo": protocolo, "host": host, "puerto": puerto, "ruta": ruta,
            "usuario": usuario.strip(), "activa": activa, "fps": int(fps)}


def validar_camaras(crudo, estricto: bool = True) -> list:
    if not isinstance(crudo, list):
        raise ConfigEquipoError("«camaras» tiene que ser una lista.")
    if len(crudo) > MAX_CAMARAS:
        raise ConfigEquipoError(f"Hasta {MAX_CAMARAS} cámaras por equipo.")
    camaras, vistos = [], set()
    for c in crudo:
        camara = validar_camara(c, estricto)
        if camara["id"] in vistos:
            raise ConfigEquipoError(f"Hay dos cámaras con el identificador «{camara['id']}»: cada una tiene que tener el suyo.")
        vistos.add(camara["id"])
        camaras.append(camara)
    return camaras


def _puertas(valor, clave: str) -> list:
    """Las puertas de selección de DelPro (`GateNumber`) que se cruzan con la cámara: una lista de números; vacía = todas."""
    if valor is None:
        return []
    if not isinstance(valor, list) or len(valor) > PUERTAS_MAX:
        raise ConfigEquipoError(f"Las puertas de «{clave}» son una lista de números del 1 al {PUERTAS_MAX} (vacía = todas).")
    puertas = []
    for p in valor:
        if isinstance(p, bool) or not isinstance(p, int) or not 1 <= p <= PUERTAS_MAX:
            raise ConfigEquipoError(f"Las puertas de «{clave}» son números del 1 al {PUERTAS_MAX}.")
        if p not in puertas:
            puertas.append(p)
    return sorted(puertas)


def _desfase(valor, clave: str):
    """Los segundos que la hora de la cámara se adelanta a la de la puerta; `None` = que LactIA lo calcule sola."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor != valor or abs(valor) > DESFASE_MAX_S:
        raise ConfigEquipoError(f"La diferencia de hora de «{clave}» es un número de segundos de -{DESFASE_MAX_S} a {DESFASE_MAX_S} "
                                "(vacío = que LactIA la calcule).")
    return int(valor) if float(valor).is_integer() else round(float(valor), 1)


def proceso_de_fabrica() -> dict:
    return {"camara": None, "identificacion": IDENTIFICACIONES[0][0], "puertas": [], "desfase_s": None}


def validar_procesos(crudo, camaras: list, claves_validas, estricto: bool = True) -> dict:
    """Lo que se le pide a la Jetson de cada análisis: a qué cámara mira, cómo se le pone el número a cada vaca, con qué puertas de
    DelPro se cruza y la diferencia de hora entre la cámara y la puerta. Una cámara que no existe no sirve."""
    if not isinstance(crudo, dict):
        raise ConfigEquipoError("«procesos» tiene que ser un objeto.")
    ids = {c["id"] for c in camaras}
    procesos = {}
    for clave, valor in crudo.items():
        if clave not in claves_validas:
            raise ConfigEquipoError("Hay un análisis que no existe.")
        if not isinstance(valor, dict):
            raise ConfigEquipoError(f"Lo del análisis «{clave}» tiene que ser un objeto.")
        if estricto:
            _sobrantes(valor, _CAMPOS_DE_PROCESO, f"El análisis «{clave}»")
        proceso = proceso_de_fabrica()
        camara = valor.get("camara")
        if camara in (None, ""):
            camara = None
        elif not isinstance(camara, str) or camara not in ids:
            raise ConfigEquipoError(f"El análisis «{clave}» apunta a una cámara que no está en la lista.")
        proceso["camara"] = camara
        if valor.get("identificacion") is not None:
            if valor["identificacion"] not in [i for i, _ in IDENTIFICACIONES]:
                raise ConfigEquipoError(f"«Cómo se identifica la vaca» de «{clave}» tiene que ser una de las opciones de la lista.")
            proceso["identificacion"] = valor["identificacion"]
        proceso["puertas"] = _puertas(valor.get("puertas"), clave)
        proceso["desfase_s"] = _desfase(valor.get("desfase_s"), clave)
        procesos[clave] = proceso
    return procesos


def vacio() -> dict:
    return {"host": "", "puerto": PUERTO_DE_FABRICA, "camaras": [], "procesos": {}, "version": 0}


def validar_guardado(valor, claves_validas) -> dict:
    """Lo guardado de la Jetson en `ia_config.json`, validado. Lo que sobra se ignora (un archivo de otra versión)."""
    if not isinstance(valor, dict):
        raise ConfigEquipoError("La configuración de la Jetson no tiene la forma esperada.")
    res = vacio()
    if valor.get("host"):
        res["host"] = validar_host(valor["host"])
    if "puerto" in valor:
        res["puerto"] = validar_puerto(valor["puerto"], defecto=PUERTO_DE_FABRICA)
    res["camaras"] = validar_camaras(valor.get("camaras", []), estricto=False)
    res["procesos"] = validar_procesos(valor.get("procesos", {}), res["camaras"], claves_validas, estricto=False)
    version = valor.get("version", 0)
    if isinstance(version, bool) or not isinstance(version, int) or not 0 <= version < 10 ** 9:
        raise ConfigEquipoError("La versión de la configuración de la Jetson no tiene la forma esperada.")
    res["version"] = version
    return res


def documento(jetson: dict) -> dict:
    """Lo que se le manda a la Jetson (`PUT /api/v1/config`): sin dirección ni puerto (eso es de LactIA) y sin contraseñas."""
    return {"version": jetson["version"], "camaras": [dict(c) for c in jetson["camaras"]],
            "procesos": {k: dict(v) for k, v in jetson["procesos"].items()}}


def combinar(actual: dict, cambios, claves_validas) -> dict:
    """`actual` (ya válido) con lo que venga en `cambios` encima. Lo que se le manda a la Jetson sube de versión si cambió."""
    if not isinstance(cambios, dict):
        raise ConfigEquipoError("Se esperaba un objeto con los cambios.")
    desconocidos = set(cambios) - {"host", "puerto", "camaras", "procesos"}
    if desconocidos:
        raise ConfigEquipoError("Hay algo que no se puede guardar acá: " + ", ".join(sorted(str(c)[:30] for c in desconocidos)) + ".")
    nuevo = {**actual}
    if "host" in cambios:
        crudo = cambios["host"]
        nuevo["host"] = "" if crudo is None or (isinstance(crudo, str) and not crudo.strip()) else validar_host(crudo)
    if "puerto" in cambios:
        nuevo["puerto"] = validar_puerto(cambios["puerto"], defecto=PUERTO_DE_FABRICA)
    if "camaras" in cambios:
        nuevo["camaras"] = validar_camaras(cambios["camaras"])
    if "procesos" in cambios:
        procesos = cambios["procesos"]
    else:                                  # se sacó una cámara que miraba un análisis: ese análisis queda sin cámara (no es un error)
        ids = {c["id"] for c in nuevo["camaras"]}
        procesos = {k: {**p, "camara": p["camara"] if p["camara"] in ids else None} for k, p in actual["procesos"].items()}
    nuevo["procesos"] = validar_procesos(procesos, nuevo["camaras"], claves_validas)
    if documento({**nuevo, "version": 0}) != documento({**actual, "version": 0}):
        nuevo["version"] = actual["version"] + 1
    return nuevo


def validar_clave_de_camara(valor) -> str:
    """La contraseña de una cámara, para mandarla a la Jetson (no se guarda en LactIA)."""
    if not isinstance(valor, str) or not valor or len(valor) > MAX_CLAVE_CAMARA or any(ord(c) < 32 or ord(c) == 127 for c in valor):
        raise ConfigEquipoError(f"La contraseña de la cámara tiene que ser texto de una línea, de 1 a {MAX_CLAVE_CAMARA} letras.")
    return valor


# --------------------------------------------------------------------------- la firma
def firmar(llave: str, metodo: str, ruta: str, cuerpo: bytes = b"", ahora: float | None = None, nonce: str | None = None) -> dict:
    """Las cabeceras que firman un pedido. `llave`: el hash de la clave del tambo (`ia_analiticas.clave_de_control`). La Jetson recalcula
    lo mismo con el hash de su `LACTIA_CLAVE` y compara; el texto firmado lleva el momento, un número de un solo uso, el método, la ruta
    (con su `?…`) y el hash del cuerpo."""
    momento = str(int(time.time() if ahora is None else ahora))
    nonce = nonce or secrets.token_hex(16)
    texto = "\n".join((momento, nonce, metodo.upper(), ruta, hashlib.sha256(cuerpo).hexdigest()))
    firma = hmac.new(llave.encode("ascii"), texto.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"X-Lactia-Momento": momento, "X-Lactia-Nonce": nonce, "X-Lactia-Firma": firma}


# --------------------------------------------------------------------------- hablarle a la Jetson
def _explicar(exc: BaseException, destino: str) -> str:
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return f"La Jetson no contestó a tiempo en {destino}: ¿está encendida y en la red?"
    if isinstance(exc, ConnectionRefusedError):
        return f"La Jetson rechazó la conexión en {destino}: está encendida pero el motor de visión no está andando (o el puerto es otro)."
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected)):
        return f"Se cortó la conexión con la Jetson ({destino}) a mitad de camino."
    if isinstance(exc, OSError):
        return f"No se pudo conectar con la Jetson en {destino} ({exc.__class__.__name__}): revisá la dirección y que esté en la misma red."
    return f"Falló la comunicación con la Jetson en {destino} ({exc.__class__.__name__})."


def llamar(jetson: dict, llave: str, metodo: str, ruta: str, cuerpo=None, timeout: float = 8.0,
           max_bytes: int = MAX_JSON_BYTES, resolver_host=resolver) -> RespuestaEquipo:
    """Un pedido firmado a la Jetson. `cuerpo`: un objeto que viaja como JSON. Levanta `ErrorDeEquipo` si no hubo respuesta; un código de
    error de la Jetson NO es una excepción (lo decide quien llama, con `explicar_error`)."""
    if not jetson.get("host"):
        raise ErrorDeEquipo("Todavía no está cargada la dirección de la Jetson.")
    if not llave:
        raise ErrorDeEquipo("Este tambo todavía no tiene la clave del equipo: generala primero (sin ella LactIA no puede firmar).")
    destino = f"{jetson['host']}:{jetson['puerto']}"
    ip = resolver_host(jetson["host"], jetson["puerto"])
    datos = b"" if cuerpo is None else json.dumps(cuerpo, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cabeceras = {**firmar(llave, metodo, ruta, datos), "Accept": "application/json, image/jpeg", "Connection": "close",
                 "User-Agent": "lactia-ia-equipo/1"}
    if cuerpo is not None:
        cabeceras["Content-Type"] = "application/json; charset=utf-8"
    conexion = http.client.HTTPConnection(ip, jetson["puerto"], timeout=timeout)
    try:
        try:
            conexion.request(metodo.upper(), ruta, body=datos if cuerpo is not None else None, headers=cabeceras)
            respuesta = conexion.getresponse()
            crudo = respuesta.read(max_bytes + 1)
            tipo = (respuesta.getheader("Content-Type") or "").split(";")[0].strip().lower()
            codigo = respuesta.status
        except (OSError, http.client.HTTPException) as exc:
            raise ErrorDeEquipo(_explicar(exc, destino)) from None
    finally:
        conexion.close()
    if len(crudo) > max_bytes:
        raise ErrorDeEquipo(f"La Jetson contestó algo demasiado grande (más de {max_bytes // 1000} KB): no se lee.")
    leido = None
    if tipo == "application/json":
        try:
            leido = json.loads(crudo.decode("utf-8"))
        except (ValueError, RecursionError):
            leido = None
    return RespuestaEquipo(codigo, leido if isinstance(leido, dict) else None, crudo, tipo)


def explicar_error(respuesta: RespuestaEquipo) -> str:
    """Qué le pasó a un pedido que la Jetson contestó con error, en una frase para quien administra el tambo."""
    dicho = ""
    if respuesta.datos and isinstance(respuesta.datos.get("error"), str):
        dicho = " ".join(respuesta.datos["error"].split())[:300]
    codigo = respuesta.codigo
    if codigo in (401, 403):
        return ("La Jetson no aceptó el pedido: la clave que tiene cargada (LACTIA_CLAVE en su .env) no es la actual de este tambo, o su "
                "reloj está corrido. Generá la clave en LactIA y cargala en la Jetson." + (f" ({dicho})" if dicho else ""))
    if codigo == 503:
        return dicho or "La Jetson todavía no está lista (por ejemplo, no tiene cargada la clave del tambo)."
    if codigo == 404:
        return dicho or "La Jetson no tiene esa función: probablemente tiene una versión vieja del motor de visión."
    if codigo == 429:
        return "La Jetson pide esperar unos minutos: hubo demasiados pedidos rechazados."
    if codigo >= 500:
        return f"La Jetson tuvo un error interno ({codigo})." + (f" {dicho}" if dicho else "")
    return dicho or f"La Jetson contestó {codigo}, algo que no se esperaba."


# --------------------------------------------------------------------------- lo que cuenta la Jetson de sí misma
def _s(valor, maximo: int = 120) -> str | None:
    if not isinstance(valor, str):
        return None
    texto = " ".join(valor.split())
    return texto[:maximo] if texto else None


def _n(valor, minimo: float = -1e12, maximo: float = 1e12, decimales: int | None = None):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor != valor or not minimo <= valor <= maximo:
        return None
    return round(valor, decimales) if decimales is not None else valor


def _entero(valor, maximo: int = 10 ** 9):
    n = _n(valor, 0, maximo)
    return int(n) if n is not None else None


def limpiar_estado(crudo) -> dict:
    """El estado que cuenta la Jetson, vuelto a armar campo por campo: solo lo que está en la lista, con su tipo y su largo. Lo demás se
    descarta, así lo que se muestre no puede traer nada inesperado ni pesar de más."""
    crudo = crudo if isinstance(crudo, dict) else {}
    motor, sistema, lactia = (crudo.get(k) if isinstance(crudo.get(k), dict) else {} for k in ("motor", "sistema", "lactia"))
    cola = lactia.get("cola") if isinstance(lactia.get("cola"), dict) else {}
    problemas = []
    for p in (lactia.get("problemas") if isinstance(lactia.get("problemas"), list) else []):
        if len(problemas) >= 10:
            break
        if isinstance(p, dict) and _s(p.get("mensaje"), 300):
            problemas.append({"clave": _s(p.get("clave"), 30), "desde": _s(p.get("desde"), 30), "mensaje": _s(p.get("mensaje"), 300)})
    camaras = []
    for c in (crudo.get("camaras") if isinstance(crudo.get("camaras"), list) else []):
        if len(camaras) >= MAX_CAMARAS:
            break
        if isinstance(c, dict) and _s(c.get("id"), 24):
            camaras.append({"id": _s(c.get("id"), 24), "estado": _s(c.get("estado"), 20), "detalle": _s(c.get("detalle"), 200),
                            "ultima_prueba": _s(c.get("ultima_prueba"), 30), "ancho": _entero(c.get("ancho"), 20000),
                            "alto": _entero(c.get("alto"), 20000), "tiene_clave": c.get("tiene_clave") is True})
    procesos = {}
    for clave, p in (crudo.get("procesos") if isinstance(crudo.get("procesos"), dict) else {}).items():
        if isinstance(clave, str) and len(clave) <= 30 and isinstance(p, dict):
            procesos[clave] = {"estado": _s(p.get("estado"), 30), "detalle": _s(p.get("detalle"), 200)}
    config = crudo.get("config") if isinstance(crudo.get("config"), dict) else {}
    return {
        "motor": {"version": _s(motor.get("version"), 30), "equipo": _s(motor.get("equipo"), 40), "tambo": _s(motor.get("tambo"), 64),
                  "inicio": _s(motor.get("inicio"), 30), "hora": _s(motor.get("hora"), 40)},
        "sistema": {"host": _s(sistema.get("host"), 64), "so": _s(sistema.get("so"), 80), "kernel": _s(sistema.get("kernel"), 60),
                    "jetpack": _s(sistema.get("jetpack"), 40), "modo_energia": _s(sistema.get("modo_energia"), 40),
                    "encendido_hace_s": _entero(sistema.get("encendido_hace_s")),
                    "temperatura_c": _n(sistema.get("temperatura_c"), -50, 200, 1),
                    "memoria_total_mb": _entero(sistema.get("memoria_total_mb")), "memoria_libre_mb": _entero(sistema.get("memoria_libre_mb")),
                    "disco_total_gb": _entero(sistema.get("disco_total_gb")), "disco_libre_gb": _entero(sistema.get("disco_libre_gb")),
                    "ffmpeg": sistema.get("ffmpeg") is True,
                    "captura": sistema.get("captura") if sistema.get("captura") in MOTORES_DE_CAPTURA else None},
        "lactia": {"cola": {k: _entero(cola.get(k)) for k in ("pendiente", "enviado", "rechazado", "cuarentena") if k in cola},
                   "ultimo_envio_ok": _s(lactia.get("ultimo_envio_ok"), 30), "reloj_desfase_s": _n(lactia.get("reloj_desfase_s"), -10 ** 7, 10 ** 7),
                   "analiticas": {k: v is True for k, v in (lactia.get("analiticas") if isinstance(lactia.get("analiticas"), dict) else {}).items()
                                  if isinstance(k, str) and len(k) <= 30},
                   "problemas": problemas},
        "camaras": camaras,
        "procesos": procesos,
        "config": {"version": _entero(config.get("version")), "aplicada": _s(config.get("aplicada"), 30)},
    }


def limpiar_prueba_de_camara(crudo) -> dict:
    """El resultado de probar una cámara: si anduvo, cuánto tardó, qué imagen da, o por qué no."""
    crudo = crudo if isinstance(crudo, dict) else {}
    return {"ok": crudo.get("ok") is True, "ms": _entero(crudo.get("ms"), 10 ** 7), "ancho": _entero(crudo.get("ancho"), 20000),
            "alto": _entero(crudo.get("alto"), 20000), "motivo": _s(crudo.get("motivo"), 300)}


def foto_valida(cuerpo: bytes, tipo: str) -> bool:
    """¿Es un JPEG de verdad (y no otra cosa con otro nombre)? Es lo único que LactIA reenvía al navegador como imagen."""
    return tipo == "image/jpeg" and 0 < len(cuerpo) <= MAX_FOTO_BYTES and cuerpo[:3] == b"\xff\xd8\xff"
