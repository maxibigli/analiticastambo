# -*- coding: utf-8 -*-
"""Proveedor de alimentación: MixerOne (https://mixerone.net).

El portal es una aplicación Angular que habla con una API REST con JSON y token. No hay documentación
pública: las rutas y los campos salen de leer el código de la propia página y se VERIFICARON contra la
cuenta de La Ponderosa el 09/11/2026 (los viajes del 07/11 coinciden con el Excel «viajes» que exporta el
portal: mismos horarios y mismos kg).

  - `POST auth/loginuser` con `{username, password}` → `response.access_token` y
    `response.associated_clients` (una cuenta puede tener VARIOS establecimientos; la de La Ponderosa
    tiene cuatro). Respuesta HTTP 201, no 200.
  - El token va como `Authorization: Bearer <token>` y el establecimiento como cabecera `clientid`.
  - `POST trips/GetByFilterPaginated` con `{startDate, endDate, page}` (fechas `AAAA-MM-DD`, ambas
    inclusive) → `response.trips` y `response.pagination`. Un VIAJE es una tanda del mixer: sus
    `details` son las cargas de ingredientes y las descargas a cada corral.
  - `POST corral/getbyfilter` (corrales con sus cabezas), `POST foods/getbyfilter` (alimentos con su
    %MS) y `POST device/getall` (equipos).

CUENTA Y ESTABLECIMIENTO POR TAMBO (07/12/2026): cada tambo carga en ⚙ Configuración › Alimentación su usuario, su
contraseña y el número de SU establecimiento (`configuracion_tambo`, fuera de git). Lo que no cargó cae a las variables
del servidor, como antes: `MIXERONE_USUARIO` y `MIXERONE_PASSWORD` (se leen del registro de Windows si el proceso no las
tiene, como las de Milky) y `MIXERONE_CLIENTE_<TAMBO>` (`MIXERONE_CLIENTE_PONDEROSA` = 623). Nada de eso va en el código.
  - El usuario y la contraseña son un PAR: si el tambo cargó alguno de los dos, el otro NO se toma de las variables.
  - El establecimiento es OBLIGATORIO y nunca se adivina ni se cae al de otro tambo: San José también usa MixerOne, y
    sin esto vería el mixer de La Ponderosa y cruzaría sus grupos contra otro tambo. Un tambo sin el suyo informa el
    motivo (con los establecimientos de la cuenta) en vez de dar datos ajenos.
  - La sesión (el token) y la conexión HTTP se guardan POR CUENTA: con una sola para todos, un tambo con cuenta propia
    consultaba con el token de otro.

SOLO LECTURA, POR REGLA DEL TAMBO: el acceso a MixerOne es de solo lectura y está PROHIBIDO modificar nada ahí
(viajes, corrales, alimentos, precios, usuarios, equipos). Como la API usa POST hasta para consultar, el método HTTP no
frena nada: lo garantiza `RUTAS_DE_LECTURA`, una lista cerrada. `_post` rechaza cualquier ruta que no esté en ella ANTES
de salir a la red (ni siquiera hace el login). Para agregar una consulta nueva hay que sumar su ruta a esa lista a
propósito, verificando que solo lee; una ruta de la API que cree, edite, borre, habilite o recalcule algo no entra nunca.

LO QUE MIXERONE NO DA, y por eso va vacío en vez de inventado:
  - El mapeo corral ↔ grupo de DelPro (`indice_ordene`): se cae a coincidencia de nombre.
  - Los kg de materia seca por cabeza (`kg_ms_cabeza`) del corral.
  - La UNIDAD del precio: la API trae `price` por alimento sin decir si es por kg ni en qué moneda. Por eso `precio`
    es `None` y el valor crudo va en `precio_mixerone`; un número de otra unidad se propagaría como costo real y
    mentiría. La unidad la tiene que confirmar el tambo: ver `precios()`, que solo lo usa donde se sabe que son
    dólares por tonelada.
"""
import datetime
import hashlib
import json
import threading
import time

import requests

NOMBRE = "MixerOne"
BASE = "https://mixerone.net/api/"

VAR_USUARIO = "MIXERONE_USUARIO"
VAR_PASSWORD = "MIXERONE_PASSWORD"
PREFIJO_CLIENTE = "MIXERONE_CLIENTE_"
_EN_CONFIGURACION = "Configuración › Alimentación"

TIMEOUT_S = 45                  # esperando la respuesta
TIMEOUT_CONEXION_S = 10         # abriendo la conexión: con reintentos, 45 s por vez serían demasiado
_TOPES = (TIMEOUT_CONEXION_S, TIMEOUT_S)

# Un corte de conexión (el `ConnectionResetError` 10054 de Windows, un `RemoteDisconnected`, un corte a mitad del
# handshake) se reintenta: una lectura de 28 días son unos 16 pedidos seguidos y con UNO que se corte se perdía todo
# (visto el 07/12/2026 en «Eficiencia de conversión» de SERVER-DELPRO). Ver `_con_reintentos`.
INTENTOS = 3
ESPERAS_ENTRE_INTENTOS_S = (1.0, 3.0)       # antes del 2.º y del 3.º intento

# El servidor devuelve 25 viajes por página (≈13 por día): cuatro meses son unas 65 páginas.
MAX_PAGINAS = 400

# Las ÚNICAS rutas que este módulo puede llamar. El login es un POST pero no cambia datos del tambo: abre sesión.
RUTAS_DE_LECTURA = frozenset({
    "auth/loginuser",
    "trips/GetByFilterPaginated",
    "corral/getbyfilter",
    "foods/getbyfilter",
    "device/getall",
    # El tablero principal del portal. Son lecturas: el portal las llama solas, sin tocar nada, al abrir la pantalla
    # de inicio (el método es POST sin cuerpo, como todo en esta API). Verificado el 18/11/2026.
    "dashboard/getCountersDashboard",          # vacas en ordeñe, producción individual, MS por cabeza, conversión
    "dashboard/getTripsDashboard",             # teórica / carga real / descarga real por día, con sus alertas
    "dashboard/getOperatorsScoreDashboard",    # puntaje de los operarios
    "dashboard/getConsumptionDailyDashboard",  # consumo diario por corral
})

# Las ÚNICAS rutas que se piden con GET (lectura de verdad: el método ya lo garantiza, pero la lista es igual de
# cerrada). Autorizada por el tambo el 18/11/2026.
RUTAS_GET_DE_LECTURA = frozenset({
    "notifications/alerts/daily-counts",       # cuántas alertas hubo cada día (los triángulos del gráfico de viajes)
    # El listado de alertas/notificaciones (con filtro por fechas). OJO: marcarlas como leídas es un PATCH a otra ruta
    # (`notifications/<id>/read`, `notifications/read-all`) y NUNCA se llama desde acá: leer no las marca.
    "notifications",
})

# La sesión se reusa: cada login son unos segundos y los lotes casi no cambian.
_TTL_SESION_S = 300
_cache: dict = {}
_lock = threading.Lock()

# Una descarga con una hora MUY anterior a la del inicio del viaje pasó la medianoche.
_SALTO_DE_DIA = datetime.timedelta(hours=6)


class MixerOneError(Exception):
    pass


def _variable(nombre: str):
    """Variable de entorno, o del registro de Windows si el proceso no la tiene (ver `cicla._variable`)."""
    import cicla
    return cicla._variable(nombre)


def var_cliente(tambo) -> str:
    """Nombre de la variable que dice qué establecimiento de MixerOne es de este tambo."""
    return PREFIJO_CLIENTE + str(tambo or "").upper()


def _de_la_configuracion(tambo) -> dict:
    """Lo que el tambo cargó en ⚙ Configuración (vacío sin tambo)."""
    if tambo is None:
        return {}
    import configuracion_tambo
    return configuracion_tambo.config_de(tambo)


def credenciales(tambo=None) -> tuple[str, str, str]:
    """(usuario, contraseña, de dónde salen: "tambo" o "entorno"). Son un par: si el tambo cargó alguno de los dos, el
    otro no se toma de las variables del servidor (sería el usuario de una cuenta con la contraseña de otra)."""
    cfg = _de_la_configuracion(tambo)
    usuario, clave = (cfg.get("mixerone_usuario") or "").strip(), cfg.get("mixerone_contrasena") or ""
    if usuario or clave:
        return usuario, clave, "tambo"
    return _variable(VAR_USUARIO) or "", _variable(VAR_PASSWORD) or "", "entorno"


def _cliente_de_la_variable(tambo) -> str:
    return (_variable(var_cliente(tambo)) or "").strip()


def cliente_de(tambo) -> str:
    """El número del establecimiento de este tambo ("" si no se cargó): el de ⚙ Configuración o, si no, su variable."""
    cargado = (_de_la_configuracion(tambo).get("mixerone_cliente") or "").strip()
    return cargado or _cliente_de_la_variable(tambo)


def resumen_de_la_cuenta(tambo) -> dict:
    """Para la pantalla de Configuración, sin secretos: de dónde sale hoy la cuenta de este tambo ("tambo", "entorno" o
    None) y qué establecimiento dice su variable del servidor (el que vale mientras no se cargue otro)."""
    usuario, clave, origen = credenciales(tambo)
    return {"cuenta": "tambo" if origen == "tambo" else ("entorno" if usuario and clave else None),
            "cliente_variable": _cliente_de_la_variable(tambo) or None}


def _falta_cuenta(tambo) -> str:
    """Por qué no se puede ingresar a MixerOne ("" si están el usuario y la contraseña)."""
    usuario, clave, origen = credenciales(tambo)
    if usuario and clave:
        return ""
    if origen == "tambo":
        falta = "la contraseña" if usuario else "el usuario"
        return f"Falta {falta} de MixerOne de este tambo en {_EN_CONFIGURACION}."
    faltan = [v for v, valor in ((VAR_USUARIO, usuario), (VAR_PASSWORD, clave)) if not valor]
    return (f"Falta la cuenta de MixerOne: cargá el usuario y la contraseña en {_EN_CONFIGURACION} (o las variables de "
            f"entorno {' y '.join(faltan)}; si ya las cargaste, los procesos que estaban abiertos pueden no verlas: "
            f"reiniciá la aplicación).")


def disponible(tambo=None) -> tuple[bool, str]:
    """(True, "") si hay cuenta (y, con `tambo`, su establecimiento); si no, (False, por qué)."""
    motivo = _falta_cuenta(tambo)
    if motivo:
        return False, motivo
    if tambo is not None and not cliente_de(tambo):
        return False, (
            f"Falta el establecimiento de este tambo en MixerOne: elegilo en {_EN_CONFIGURACION} (o en la variable "
            f"{var_cliente(tambo)}). La cuenta puede tener varios y sin eso no se sabe de qué mixer son los datos.")
    return True, ""


def _llave(usuario: str, clave: str) -> str:
    """Identifica una cuenta en `_cache` sin dejar la contraseña a la vista."""
    return hashlib.sha256(f"{usuario}\0{clave}".encode("utf-8")).hexdigest()


def _http(llave: str) -> requests.Session:
    """La conexión de UNA cuenta: una `requests.Session` guarda cookies y no se comparte entre cuentas."""
    with _lock:
        s = _cache.get(("http", llave))
        if s is None:
            s = requests.Session()
            s.headers["User-Agent"] = "LactIA/1.0"
            _cache[("http", llave)] = s
        return s


def _descartar_conexiones(llave: str):
    """Tira la sesión HTTP de la cuenta: la próxima consulta abre conexiones nuevas. Una conexión que algo cortó puede
    quedar entre las que se reusan y volver a fallar igual."""
    with _lock:
        sesion = _cache.pop(("http", llave), None)
    if sesion is not None:
        try:
            sesion.close()
        except Exception:  # noqa: BLE001 - cerrar una sesión rota no puede tapar el error de verdad
            pass


def _con_reintentos(ruta: str, llave: str, pedir):
    """Hace `pedir()` (un pedido HTTP a MixerOne) y devuelve su respuesta.

    Si la conexión se corta antes de que llegue la respuesta lo repite hasta `INTENTOS` veces, cada una por una conexión
    nueva y esperando un poco entre un intento y el siguiente. Es seguro porque SOLO se llega acá con rutas de la lista
    cerrada de lectura (el filtro está antes, en `_post` y `_get`): un pedido cuya respuesta no llegó no cambió nada del
    otro lado.

    NO se reintenta un tiempo vencido esperando la respuesta (`ReadTimeout`): el servidor recibió el pedido y está
    lento, y repetirlo triplicaría la espera de una pantalla. Tampoco las respuestas con error (401, 5xx…): esas las
    trata quien llama.
    """
    for intento in range(1, INTENTOS + 1):
        try:
            return pedir()
        except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            _descartar_conexiones(llave)
            if intento == INTENTOS:
                raise MixerOneError(f"No se pudo consultar MixerOne ({ruta}) después de {INTENTOS} intentos: {exc}")
            time.sleep(ESPERAS_ENTRE_INTENTOS_S[intento - 1])
        except requests.RequestException as exc:
            raise MixerOneError(f"No se pudo consultar MixerOne ({ruta}): {exc}")


def _json(r, ruta: str):
    try:
        return json.loads(r.content.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise MixerOneError(f"MixerOne devolvió algo que no es JSON en {ruta}.")


def _motivo_del_rechazo(r, clave: str) -> str:
    """Lo que MixerOne dice de por qué no dejó entrar, o "" si no dice nada legible (o si repite la contraseña)."""
    try:
        datos = json.loads(r.content.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ""
    texto = (datos.get("detail") or datos.get("message")) if isinstance(datos, dict) else None
    if not isinstance(texto, str) or (clave and clave in texto):
        return ""
    return texto.strip().rstrip(".")[:200]


def _sesion(tambo=None) -> tuple[str, list, str]:
    """(token, establecimientos, llave) de la cuenta de este tambo. Cacheada unos minutos, POR CUENTA."""
    usuario, clave, origen = credenciales(tambo)
    llave = _llave(usuario, clave)
    with _lock:
        guardado = _cache.get(("sesion", llave))
        if guardado and time.time() - guardado[0] < _TTL_SESION_S:
            return guardado[1], guardado[2], llave

    motivo = _falta_cuenta(tambo)
    if motivo:
        raise MixerOneError(motivo)
    r = _con_reintentos("auth/loginuser", llave, lambda: _http(llave).post(
        BASE + "auth/loginuser", json={"username": usuario, "password": clave},
        headers={"Accept": "application/json"}, timeout=_TOPES))
    if r.status_code not in (200, 201):
        motivo = _motivo_del_rechazo(r, clave)
        if r.status_code == 403 and "tipo de sesi" in motivo.lower():
            # Contesta esto a cualquier usuario, exista o no: no llegó a mirar la contraseña (medido el 28/12/2026).
            raise MixerOneError(
                f"MixerOne no acepta la conexión de LactIA (HTTP 403: «{motivo}»). No es el usuario ni la contraseña: "
                f"hay que pedirle a MixerOne que habilite el acceso para sistemas externos.")
        dice = f": «{motivo}»" if motivo else ""
        revisar = (f"el usuario y la contraseña de este tambo en {_EN_CONFIGURACION}" if origen == "tambo"
                   else f"{VAR_USUARIO} / {VAR_PASSWORD} (o cargá la cuenta del tambo en {_EN_CONFIGURACION})")
        raise MixerOneError(f"MixerOne rechazó el login (HTTP {r.status_code}{dice}). Revisá {revisar}.")
    resp = (_json(r, "auth/loginuser") or {}).get("response") or {}
    token = resp.get("access_token")
    if not token:
        raise MixerOneError("MixerOne no devolvió token: usuario o contraseña incorrectos.")
    clientes = resp.get("associated_clients") or []
    with _lock:
        _cache[("sesion", llave)] = (time.time(), token, clientes)
    return token, clientes, llave


def establecimientos(tambo) -> list:
    """[{id, nombre}] de la cuenta de MixerOne de este tambo, para elegir el suyo en ⚙ Configuración. Ingresa de nuevo (sin
    la sesión guardada), así que son los que la cuenta tiene AHORA. No pide ningún dato."""
    usuario, clave, _ = credenciales(tambo)
    with _lock:
        _cache.pop(("sesion", _llave(usuario, clave)), None)
    _, clientes, _ = _sesion(tambo)
    return [{"id": str(c.get("id")), "nombre": c.get("business_name") or c.get("name") or ""} for c in clientes]


def _cliente(clientes: list, tambo) -> str:
    """El establecimiento de este tambo, SIEMPRE el que él tiene cargado: nunca uno por defecto."""
    if tambo is None:
        raise MixerOneError("MixerOne necesita saber de qué tambo se piden los datos (usá `para(tambo)`).")
    elegido = cliente_de(tambo)
    if not elegido:
        raise MixerOneError(
            f"Falta el establecimiento de este tambo en MixerOne: elegilo en {_EN_CONFIGURACION} (o en la variable "
            f"{var_cliente(tambo)}). Opciones de la cuenta: {_opciones(clientes)}.")
    if elegido not in {str(c.get("id")) for c in clientes}:
        raise MixerOneError(
            f"El establecimiento {elegido} no es de la cuenta de MixerOne de este tambo: corregilo en "
            f"{_EN_CONFIGURACION} (o en {var_cliente(tambo)}). Opciones: {_opciones(clientes)}.")
    return elegido


def _opciones(clientes: list) -> str:
    return "; ".join(f"{c.get('id')} = {c.get('business_name') or c.get('name')}" for c in clientes) or "ninguna"


def _post(ruta: str, cuerpo: dict, tambo, _reintento: bool = True):
    """El `response` de la API. Si el token venció, vuelve a entrar UNA vez. Solo rutas de lectura."""
    if ruta not in RUTAS_DE_LECTURA:
        raise MixerOneError(f"MixerOne es de solo lectura: la ruta {ruta!r} no está permitida.")
    token, clientes, llave = _sesion(tambo)
    cliente = _cliente(clientes, tambo)
    r = _con_reintentos(ruta, llave, lambda: _http(llave).post(
        BASE + ruta, json=cuerpo, timeout=_TOPES,
        headers={"Authorization": f"Bearer {token}", "clientid": cliente, "Accept": "application/json"}))
    if r.status_code == 401 and _reintento:
        with _lock:
            _cache.pop(("sesion", llave), None)
        return _post(ruta, cuerpo, tambo, _reintento=False)
    if r.status_code not in (200, 201):
        raise MixerOneError(f"MixerOne devolvió HTTP {r.status_code} en {ruta}.")
    datos = _json(r, ruta)
    if isinstance(datos, dict) and datos.get("status") is False:
        raise MixerOneError(f"MixerOne rechazó {ruta}: {datos.get('detail') or 'sin detalle'}.")
    return (datos or {}).get("response")


def _get(ruta: str, tambo, params: dict = None, _reintento: bool = True):
    """El `response` de un GET de lectura. Misma idea que `_post`: lista cerrada, se rechaza ANTES de salir a la red."""
    if ruta not in RUTAS_GET_DE_LECTURA:
        raise MixerOneError(f"MixerOne es de solo lectura: la ruta {ruta!r} no está permitida.")
    token, clientes, llave = _sesion(tambo)
    cliente = _cliente(clientes, tambo)
    r = _con_reintentos(ruta, llave, lambda: _http(llave).get(
        BASE + ruta, params=params, timeout=_TOPES,
        headers={"Authorization": f"Bearer {token}", "clientid": cliente, "Accept": "application/json"}))
    if r.status_code == 401 and _reintento:
        with _lock:
            _cache.pop(("sesion", llave), None)
        return _get(ruta, tambo, params, _reintento=False)
    if r.status_code not in (200, 201):
        raise MixerOneError(f"MixerOne devolvió HTTP {r.status_code} en {ruta}.")
    datos = _json(r, ruta)
    if isinstance(datos, dict) and datos.get("status") is False:
        raise MixerOneError(f"MixerOne rechazó {ruta}: {datos.get('detail') or 'sin detalle'}.")
    return (datos or {}).get("response")


def equipos(tambo=None) -> list:
    """Los equipos (tablets del mixer, de la pala...) activos de la cuenta."""
    salida = []
    for e in _post("device/getall", {}, tambo) or []:
        if e.get("is_active") is False:
            continue
        salida.append({"serial": e.get("device_id"), "tipo": "MixerOne",
                       "alias": (e.get("alias") or e.get("fullname") or "").strip(),
                       "ultimo_dato": e.get("date_information_sent"), "_crudo": e})
    return salida


def lotes(tambo=None) -> list:
    """Los corrales activos, en el formato común de `proveedores` (un corral de MixerOne es un lote)."""
    datos = _post("corral/getbyfilter", {"is_active": True}, tambo) or {}
    salida = []
    for c in datos.get("corrals") or []:
        if c.get("deleted_at") or c.get("is_active") is False:
            continue
        manadas = [t for t in c.get("troops") or [] if not t.get("deleted_at") and t.get("is_active") is not False]
        cabezas = sum(int(t.get("quantity") or 0) for t in manadas)
        receta = c.get("recipe_name")
        salida.append({
            "lote": (c.get("name") or "").strip(),
            "id": c.get("id"),
            "cabezas": cabezas,
            "kg_ms_cabeza": None,
            "categoria": None,
            "categoria_id": manadas[0].get("category_id") if manadas else None,
            "indice_ordene": None,
            # Sin cabezas o sin receta asignada no se alimenta: es un corral configurado, no una boca.
            "activo": cabezas > 0 and bool(receta),
            "pct_alimentacion": None,
            "receta": receta,
            "orden": c.get("order"),
        })
    return salida


def ingredientes(tambo=None) -> list:
    """Los alimentos con su %MS. `precio` va siempre `None` (ver el encabezado del módulo)."""
    datos = _post("foods/getbyfilter", {"is_active": True}, tambo) or {}
    alimentos = datos.get("foods") or []
    total = datos.get("total")
    if isinstance(total, int) and total > len(alimentos):
        raise MixerOneError(f"MixerOne devolvió {len(alimentos)} de {total} alimentos: la lista está cortada.")
    salida = []
    for a in alimentos:
        precio = a.get("price")
        ms = a.get("dry_mass")
        salida.append({
            "nombre": (a.get("name") or "").strip(),
            "id": a.get("id"),
            # Acá el %MS ya viene en porcentaje (93), igual que `food_ms` en los viajes.
            "ms_pct": ms if isinstance(ms, (int, float)) else None,
            "precio": None,
            "precio_mixerone": precio if precio else None,
            "stock": a.get("stock"),
            "equipo": None,
        })
    return salida


# Los tambos que CONFIRMARON que el `price` de MixerOne son dólares por tonelada de materia fresca (La Ponderosa, el
# 10/11/2026). Los demás no lo usan hasta que lo elijan en ⚙ Configuración › Alimentación: una cuenta que cargue pesos
# por kilo daría costos disparatados sin ningún aviso.
UNIDAD_DE_PRECIO_CONFIRMADA = {"ponderosa": "usd_tn", "ponderosa_local": "usd_tn"}


def usa_precios_en_usd_tn(tambo) -> bool:
    """¿Se toman los precios de MixerOne de este tambo? Lo elegido en ⚙ Configuración manda sobre lo confirmado."""
    elegido = _de_la_configuracion(tambo).get("precios_mixerone") or UNIDAD_DE_PRECIO_CONFIRMADA.get(tambo)
    return elegido == "usd_tn"


def precios(tambo=None) -> list:
    """[{nombre, usd_tn}] de los alimentos que tienen precio cargado en MixerOne. Vacío, sin consultar nada, si este
    tambo no usa esos precios. Solo LEE la lista de alimentos."""
    if not usa_precios_en_usd_tn(tambo):
        return []
    return [{"nombre": a["nombre"], "usd_tn": float(a["precio_mixerone"])}
            for a in ingredientes(tambo)
            if a["nombre"] and isinstance(a["precio_mixerone"], (int, float)) and a["precio_mixerone"] > 0]


def _dia(v) -> str:
    if isinstance(v, datetime.datetime):
        v = v.date()
    return v.isoformat() if isinstance(v, datetime.date) else str(v)[:10]


def _fecha(viaje: dict, hora: str):
    """Fecha y hora de un movimiento: el día del viaje con la hora del movimiento. Una descarga muy anterior
    a la hora de arranque del viaje pasó la medianoche."""
    creado = str(viaje.get("created") or "")
    try:
        inicio = datetime.datetime.fromisoformat(creado[:19])
        t = datetime.time.fromisoformat(str(hora)[:8])
    except ValueError:
        return None
    momento = datetime.datetime.combine(inicio.date(), t)
    if momento < inicio - _SALTO_DE_DIA:
        momento += datetime.timedelta(days=1)
    return momento.isoformat(timespec="seconds")


def _viajes(desde, hasta, tambo) -> list:
    viajes, pagina = [], 1
    while True:
        datos = _post("trips/GetByFilterPaginated",
                      {"startDate": _dia(desde), "endDate": _dia(hasta), "page": pagina}, tambo) or {}
        viajes.extend(datos.get("trips") or [])
        pag = datos.get("pagination") or {}
        if not pag.get("hasNextPage"):
            return viajes
        pagina += 1
        if pagina > MAX_PAGINAS:
            raise MixerOneError(f"MixerOne devolvió más de {MAX_PAGINAS} páginas de viajes: acotá el período.")


def consumos(desde, hasta, tambo=None) -> dict:
    """Descargas por corral y cargas por ingrediente entre dos fechas (inclusive).

    `descargas`: cada entrega del mixer a un corral, con los kg reales. `cargas`: cada ingrediente cargado,
    con su %MS del momento. `operacion` es el id del viaje: une las cargas de una tanda con sus descargas,
    que es lo que `alimentacion` usa para saber a qué receta pertenece cada descarga.
    """
    salida = {"descargas": [], "cargas": []}
    for v in _viajes(desde, hasta, tambo):
        operacion = v.get("trip_uuid")
        for d in v.get("details") or []:
            fecha = _fecha(v, d.get("hour"))
            if d.get("action") == "Descarga":
                salida["descargas"].append({
                    "fecha": fecha,
                    "lote": (d.get("corral") or "").strip() or None,
                    "lote_id": d.get("corral_id"),
                    "kg": d.get("kg_real") or 0,
                    "cabezas": d.get("heads"),
                    "kg_ms_cabeza": None,
                    "operacion": operacion,
                    "usuario": d.get("operator"),
                    "equipo": d.get("device_id"),
                    # Lo que MixerOne sabe del viaje y Haasten no: la etapa («Ordeñe», «Secas», «Recría») y la
                    # hora a la que estaba PREVISTA la comida. El diagnóstico de producción los usa.
                    "etapa": (v.get("growth_stage") or "").strip() or None,
                    "ciclo": (d.get("feedCycle") or "").strip() or None,
                })
            elif d.get("action") == "Carga":
                ms = d.get("food_ms")
                salida["cargas"].append({
                    "fecha": fecha,
                    "ingrediente": (d.get("food") or "").strip() or None,
                    "receta": (d.get("recipe") or "").strip() or None,
                    "kg": d.get("kg_real") or 0,
                    "ms_pct": ms if isinstance(ms, (int, float)) else None,
                    "precio": None,
                    "operacion": operacion,
                    "usuario": d.get("operator"),
                    "equipo": d.get("device_id"),
                    "etapa": (v.get("growth_stage") or "").strip() or None,
                })
    return salida


def tablero(tambo=None) -> dict:
    """El tablero principal del portal, en la forma neutral de `proveedores` (ver su docstring): tarjetas, kg por
    día de los viajes con sus alertas, y puntaje de los operarios.

    Cada bloque se pide aparte y uno que falla no tira a los demás: va en `avisos` y ese bloque queda en None
    (o, en las alertas, sin dato por día). Solo si NO se pudo leer ninguno es un error.

    Las cifras de las tarjetas (`vacas`, `leche_vaca`, `ms_vaca`, `conversion`) las calcula MixerOne con las cabezas que el
    tambo carga a mano en cada corral: se informan tal cual, rotuladas como suyas, y no se recalculan acá.
    """
    avisos = []

    def leer(etiqueta, pedir):
        try:
            return pedir()
        except MixerOneError as exc:
            avisos.append(f"{etiqueta}: {exc}")
            return None

    contadores = leer("Las tarjetas", lambda: _post("dashboard/getCountersDashboard", None, tambo))
    viajes = leer("El listado de viajes", lambda: _post("dashboard/getTripsDashboard", None, tambo))
    puntaje = leer("El puntaje de operarios", lambda: _post("dashboard/getOperatorsScoreDashboard", None, tambo))
    alertas = leer("Las alertas por día", lambda: _get("notifications/alerts/daily-counts", tambo))
    if contadores is None and viajes is None and puntaje is None:
        raise MixerOneError("MixerOne no devolvió el tablero. " + " ".join(avisos))

    por_dia: dict = {}
    for v in viajes or []:
        dia = str(v.get("created") or "")[:10]
        if not dia:
            continue
        x = por_dia.setdefault(dia, {"teorica": 0.0, "carga_real": 0.0, "descarga_real": 0.0})
        x["teorica"] += v.get("total_kg_theoretical_load") or 0
        x["carga_real"] += (v.get("Carga") or {}).get("Real") or 0
        x["descarga_real"] += (v.get("Descarga") or {}).get("Real") or 0
    cuenta = None if alertas is None else {str(a.get("date") or "")[:10]: a.get("count") or 0 for a in alertas}
    dias = [{"fecha": d, **{k: round(v, 2) for k, v in x.items()},
             "alertas": None if cuenta is None else cuenta.get(d, 0)} for d, x in sorted(por_dia.items())]

    operarios = None
    if puntaje is not None:
        operarios = {
            "puntaje": puntaje.get("score_final"),
            "porcentajes": puntaje.get("score_percentages") or {},
            "lista": [{"nombre": o.get("name"), "puntaje": (o.get("general") or {}).get("score"),
                       "resultado": (o.get("general") or {}).get("score_result"),
                       "cargas": (o.get("loads") or {}).get("total"),
                       "descargas": (o.get("unloads") or {}).get("total")} for o in puntaje.get("operators") or []],
        }
    return {
        "proveedor": NOMBRE,
        "kpis": None if contadores is None else {
            "vacas": contadores.get("milkingCows"), "leche_vaca": contadores.get("generalAverage"),
            "ms_vaca": contadores.get("msRealHead"), "conversion": contadores.get("conversion")},
        "viajes": dias,
        "operarios": operarios,
        "avisos": avisos,
    }


# MixerOne manda los instantes en UTC («...Z»). Argentina no tiene horario de verano: UTC-3 todo el año. Con esta
# conversión el conteo de alertas por día coincide al número con el que muestra el portal.
_UTC_ARGENTINA = datetime.timedelta(hours=-3)

# Qué ACCIÓN del operario dispara cada tipo de alerta (ver `operarios.py`). Lo que no figura acá (stock, variación de
# consumo de un rodeo, rodeo sin alimentar) NO se atribuye a una persona: es de la gestión del tambo.
_ACCION_DE_ALERTA = {"N06": "carga",         # tiempo de carga menor al límite: quien cargó ese insumo
                     "N04": "descarga",      # descarga fuera del corral (GPS): quien descargó en ese rodeo
                     "N07": "descarga",      # horario de alimentación inestable: idem
                     "N11": "descarga",      # viaje malo por puntuación de descarga
                     "N02": "edicion"}       # alguien modificó los kg de un corral: el operario viene en el mensaje


def _local(utc_iso: str):
    return datetime.datetime.fromisoformat(str(utc_iso).replace("Z", "+00:00")).replace(tzinfo=None) + _UTC_ARGENTINA


def _alerta_neutra(x: dict, crudo: bool = False) -> dict:
    md = x.get("metadata") or {}
    codigo = x.get("code")
    accion, operario = _ACCION_DE_ALERTA.get(codigo), None
    if accion == "edicion":
        mensaje = x.get("message") or ""
        operario = mensaje.split(" modificó")[0].strip() if " modificó" in mensaje else None
        accion = "edicion" if operario else None
    momento = _local(x.get("occurred_at") or x.get("created_at"))
    fecha = momento.date().isoformat()
    neutra = {"id": x.get("id"), "codigo": codigo, "tipo": x.get("title"), "severidad": x.get("severity"),
              "mensaje": x.get("message"), "fecha": fecha, "hora": momento.strftime("%H:%M"),
              # El día DEL QUE HABLA la alerta: «rodeo sin alimentar» se detecta al día siguiente (`missing_date`) y la
              # variación de consumo trae el suyo (`date`); el resto es del día en que pasó.
              "dia": md.get("missing_date") or md.get("date") or fecha,
              "viaje": md.get("trip_uuid") or md.get("detected_trip_uuid"),
              # En «kg modificados» el rodeo no está arriba: viene dentro de `after`/`before`.
              "rodeo": md.get("corral_name") or (md.get("after") or {}).get("corral_name")
              or (md.get("before") or {}).get("corral_name"),
              "insumo": md.get("item_name"), "accion": accion, "operario": operario}
    if crudo:
        neutra["crudo"] = x          # el JSON original completo, para la copia local (`alertas_guardadas.py`)
    return neutra


def alertas(desde, hasta, tambo=None, crudo: bool = False) -> list:
    """Las alertas que detectó MixerOne entre dos fechas (inclusive), en la forma neutral de `operarios.py`.
    Con `crudo=True` cada una trae además el JSON original de MixerOne (clave `crudo`).

    Solo LEE el listado (`GET notifications`): marcarlas como leídas es un PATCH a otra ruta y no se llama nunca."""
    salida, pagina = [], 1
    while True:
        r = _get("notifications", tambo, {
            "page": pagina, "limit": 100, "grouped": "true", "unread_only": "false", "is_alert": "true",
            "start_date": _dia(desde), "end_date": _dia(hasta)}) or {}
        salida.extend(_alerta_neutra(x, crudo) for x in r.get("items") or [])
        if pagina >= (r.get("page_count") or 1):
            return salida
        pagina += 1
        if pagina > MAX_PAGINAS:
            raise MixerOneError(f"MixerOne devolvió más de {MAX_PAGINAS} páginas de alertas: acotá el período.")


def entregas_por_rodeo(tambo=None) -> dict:
    """La entrega de comida de cada rodeo de ordeñe, día por día (kg contra teóricos, primera comida, alertas), de la ventana
    del tablero del portal. El cálculo es de `entrega.py`; la leche la pega la app, que es la que tiene DelPro.

    La fecha de cada descarga es el día en que EMPEZÓ el viaje (como el portal) y el minuto cuenta desde la medianoche de ese
    día: una descarga que pasó la medianoche sigue sumando después de las 24:00. Solo etapa «Ordeñe»: el resto (recría, secas)
    no tiene leche con qué compararse. Si fallan las alertas la entrega sale igual (va a `avisos`); sin los viajes es un error."""
    import entrega
    viajes = _post("dashboard/getTripsDashboard", None, tambo) or []
    descargas = []
    for v in viajes:
        if (v.get("growth_stage") or "").strip().lower() not in ("ordeñe", "ordene"):
            continue
        creado = str(v.get("created") or "")[:10]
        for d in v.get("details") or []:
            rodeo = (d.get("corral") or "").strip()
            if d.get("action") != "Descarga" or not rodeo or not creado:
                continue
            momento = _fecha(v, d.get("hour"))
            minuto = None
            if momento:
                m = datetime.datetime.fromisoformat(momento)
                minuto = (m.date() - datetime.date.fromisoformat(creado)).days * 1440 + m.hour * 60 + m.minute
            descargas.append({"fecha": creado, "minuto": minuto, "rodeo": rodeo,
                              "kg_real": d.get("kg_real") or 0, "kg_teorico": d.get("kg_theoretical") or 0})
    fechas = sorted({d["fecha"] for d in descargas})
    avisos, lista = [], []
    if fechas:
        try:
            lista = alertas(datetime.date.fromisoformat(fechas[0]), datetime.date.fromisoformat(fechas[-1]), tambo)
        except MixerOneError as exc:
            avisos.append(f"Las alertas: {exc}")
    return {"proveedor": NOMBRE, "ventana": {"desde": fechas[0] if fechas else None, "hasta": fechas[-1] if fechas else None},
            "rodeos": entrega.por_rodeo(descargas, lista), "avisos": avisos}


def operarios(tambo=None) -> dict:
    """Los operarios del mixer analizados junto con las alertas que detecta MixerOne (ver `operarios.analizar`).

    La ventana es la del tablero del portal (los viajes que devuelve `dashboard/getTripsDashboard`, unos 15 días): el
    puntaje que da MixerOne es de ESA ventana y mezclarlo con otra daría números que no se pueden comparar. Cada bloque
    se pide aparte: uno que falla va a `avisos` y los otros siguen; solo si no hay ni viajes ni puntaje es un error."""
    import operarios as analisis
    avisos = []

    def leer(etiqueta, pedir):
        try:
            return pedir()
        except MixerOneError as exc:
            avisos.append(f"{etiqueta}: {exc}")
            return None

    viajes = leer("El listado de viajes", lambda: _post("dashboard/getTripsDashboard", None, tambo))
    puntaje = leer("El puntaje de operarios", lambda: _post("dashboard/getOperatorsScoreDashboard", None, tambo))
    if viajes is None and puntaje is None:
        raise MixerOneError("MixerOne no devolvió los viajes ni el puntaje de operarios. " + " ".join(avisos))

    movimientos = []
    for v in viajes or []:
        for d in v.get("details") or []:
            accion = {"Carga": "carga", "Descarga": "descarga"}.get(d.get("action"))
            if accion and d.get("operator"):
                movimientos.append({"viaje": v.get("trip_uuid"), "accion": accion, "operario": d["operator"],
                                    "ingrediente": (d.get("food") or "").strip() or None,
                                    "rodeo": (d.get("corral") or "").strip() or None,
                                    "kg_real": d.get("kg_real"), "kg_teorico": d.get("kg_theoretical")})
    fechas = sorted(str(v.get("created") or "")[:10] for v in viajes or [] if v.get("created"))
    ventana = {"desde": fechas[0] if fechas else None, "hasta": fechas[-1] if fechas else None}
    lista = []
    if fechas:
        lista = leer("Las alertas", lambda: alertas(datetime.date.fromisoformat(fechas[0]),
                                                    datetime.date.fromisoformat(fechas[-1]), tambo)) or []
    comidas = []
    if fechas:
        def primera_comida():
            import alimentacion_dia
            desde = datetime.date.fromisoformat(fechas[0])
            c = consumos(desde - datetime.timedelta(days=alimentacion_dia.HISTORIA_DIAS),
                         datetime.date.fromisoformat(fechas[-1]), tambo)
            return alimentacion_dia.primeras_con_operario(c, desde=fechas[0])
        comidas = leer("La primera comida de cada día", primera_comida) or []
    puntajes = None
    if puntaje is not None:
        puntajes = {"puntaje": puntaje.get("score_final"), "porcentajes": puntaje.get("score_percentages") or {},
                    "operarios": {o.get("name"): {"general": (o.get("general") or {}).get("score"),
                                                  "cargas": (o.get("loads") or {}).get("score"),
                                                  "descargas": (o.get("unloads") or {}).get("score")}
                                  for o in puntaje.get("operators") or []}}
    return {**analisis.analizar(movimientos, lista, puntajes), "proveedor": NOMBRE, "ventana": ventana,
            "primeras_comidas": comidas, "avisos": avisos}


class _DeUnTambo:
    """El proveedor ligado a UN tambo: tiene la misma interfaz que cualquier módulo de `proveedores`
    (`NOMBRE`, `disponible()`, `equipos()`, `lotes()`, `ingredientes()`, `consumos(desde, hasta)`), pero cada
    llamada va al establecimiento de ESE tambo."""

    NOMBRE = NOMBRE

    def __init__(self, tambo: str):
        self.tambo = tambo

    def disponible(self):
        return disponible(self.tambo)

    def equipos(self):
        return equipos(self.tambo)

    def lotes(self):
        return lotes(self.tambo)

    def ingredientes(self):
        return ingredientes(self.tambo)

    def precios(self):
        return precios(self.tambo)

    def consumos(self, desde, hasta):
        return consumos(desde, hasta, self.tambo)

    def tablero(self):
        return tablero(self.tambo)

    def operarios(self):
        return operarios(self.tambo)

    def entregas_por_rodeo(self):
        return entregas_por_rodeo(self.tambo)

    def alertas(self, desde, hasta, crudo=False):
        return alertas(desde, hasta, self.tambo, crudo)


def para(tambo: str) -> _DeUnTambo:
    return _DeUnTambo(tambo)
