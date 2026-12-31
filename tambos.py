# -*- coding: utf-8 -*-
"""Configuración de los tambos del cliente.

Cada tambo de DelPro tiene su propia base DDM (una instalación por tambo).
Acá van los tambos «de fábrica». Para sumar otro en una instalación se usa
⚙ Configuración › 🐄 Tambos (queda en `tambos_registro.json`, fuera de git, ver
`tambos_registro.py`); desde la misma pantalla se dan de baja y se reactivan.
También se puede copiar un bloque aquí: el listbox se actualiza solo.

  server:   instancia de SQL Server. Ejemplos:
              "localhost\\DELPRO"        (esta misma PC)
              "192.168.1.20\\DELPRO"     (otra PC en la red, por IP)
              "PC-DONGERMAN\\DELPRO"     (otra PC en la red, por nombre)
  database: nombre de la base (normalmente "DDM").
  auth:     "windows" usa la sesión de Windows (Trusted_Connection).
            "sql"     usa usuario y contraseña de SQL Server.
  rebanos:  QUÉ REBAÑOS de esa base son de este tambo, como lista de OID de
            `Herd`. Una misma base DDM puede tener VARIOS tambos adentro: la de
            La Ponderosa tiene tres (rebaño 1 = La Ponderosa, 6 = Don Germán,
            7 = SB). Sin esta clave, la aplicación deduce el rebaño mirando
            dónde están los grupos de ordeñe, lo que anda mientras haya un solo
            tambo ordeñando pero elige uno solo —y en silencio— si hubiera más.
            Declararlo es siempre preferible.
            Para separar los tambos de una misma base, se agrega un bloque por
            cada uno con el mismo server/database y distintos `rebanos`:

                "ponderosa":  { ..., "rebanos": [1] },
                "don_german": { ..., "rebanos": [6] },

            Un tambo puede tener más de un rebaño: "rebanos": [1, 4].
  produccion: True marca al tambo como base de producción EN VIVO. En ese caso la
            app BLOQUEA las preguntas por IA (lo único que ejecuta SQL generado):
            solo quedan disponibles el dashboard, la rotativa, las tareas y las
            consultas fijas, todas de solo lectura. Recomendado al apuntar a la
            base que graba el ordeño en vivo.
  sala:     "rotativa" (defecto, no hace falta declararlo) o "convencional".
            Una sala convencional (espina de pescado) NO tiene
            `CMSGroupMilkSetting`/`MilkingDeviceVisit`/`CMSMilkYield` —esas
            tablas son propias del controlador de la rotativa—, así que varias
            partes de la app (lista de "grupos de ordeñe reales", duración de
            sesión) necesitan una consulta distinta. Ver `tipo_sala()` abajo y
            `sala_convencional.py`.

CONTRASEÑAS: nunca se escriben en este archivo. Con auth="sql" la contraseña se
lee de una VARIABLE DE ENTORNO (ver `password_de` más abajo):

    setx DELPRO_PWD_PONDEROSA "la-contraseña"      # tambo "ponderosa"
    setx DELPRO_PWD_DON_GERMAN "la-contraseña"     # tambo "don_german"

Es decir: DELPRO_PWD_ + el id del tambo en MAYÚSCULAS. Si preferís otro nombre
de variable, indicalo con la clave "password_env".
"""
import datetime
import os
import re
import socket
import unicodedata

import tambos_registro

TAMBOS = {
    "ponderosa": {
        "nombre": "La Ponderosa",
        "server": "SERVER-DELPRO\\DELPRO",
        "database": "DDM",
        #auth": "windows",
        # Al apuntar a la base de producción en vivo, agregar:  "produccion": True
        # (bloquea las preguntas por IA; ver INSTALL.md).
        # Para usar el usuario de solo lectura en producción, reemplazar por:
         "auth": "sql",
         "user": "delpro_lectura",
        # Esta base la comparten tres tambos; La Ponderosa es el rebaño 1.
        # Don Germán (6) y SB (7) se pueden agregar como bloques aparte con el
        # mismo server/database y su propio "rebanos".
         "rebanos": [1],
        # (la contraseña va en la variable de entorno DELPRO_PWD_PONDEROSA)
    },

    # Copia local en esta PC de desarrollo (útil cuando no hay red hacia
    # SERVER-DELPRO, p. ej. la PC recién salió de suspensión). Autenticación
    # de Windows: no hace falta contraseña.
    "ponderosa_local": {
        "nombre": "La Ponderosa (local)",
        "server": "localhost\\DELPRO",
        "database": "DDM",
        "auth": "windows",
        "rebanos": [1],
    },

    # La Martina (Allflex/SenseHub). Copia restaurada en esta PC desde el backup
    # del 06/08/2026 — su DDM es una base APARTE (`DDM_LAMARTINA`), no el rebaño
    # de otro tambo dentro de la misma: acá `Herd` tiene una sola fila.
    "lamartina_local": {
        "nombre": "La Martina (local)",
        "server": "localhost\\DELPRO",
        "database": "DDM_LAMARTINA",
        "auth": "windows",
        # Base propia, restaurada aparte JUSTAMENTE para no compartirla con
        # otro tambo (ver CLAUDE.md, "Base local: sigue al..."): un solo
        # rebaño (`Herd` = 1), verificado. Declararlo evita que `rebano.py`
        # caiga a deducirlo vía `CMSGroupMilkSetting` — una tabla que no
        # existe en este esquema (Alpro/convencional, no rotativa) y que hacía
        # morir con "Invalid object name" cualquier consulta que necesitara
        # filtrar por rebaño (días abiertos, mortandad de terneros, el cruce
        # con SenseHub). Con esto sale sobrando el chequeo ad-hoc que ya tenía
        # `api_sensehub_cruce` para el mismo problema.
        "rebanos": [1],
    },

    # --- Plantilla para agregar otro tambo (descomentar y completar) ---
    # "don_german": {
    #     "nombre": "Don Germán",
    #     "server": "192.168.1.20\\DELPRO",   # IP o nombre de la PC del tambo
    #     "database": "DDM",
    #     "auth": "sql",
    #     "user": "delpro_lectura",
    #     # contraseña en la variable de entorno DELPRO_PWD_DON_GERMAN
    #     # (o indicá otro nombre con "password_env": "MI_VARIABLE")
    # },

    # Tambo San José: sala convencional espina de pescado (2 lados x 16 puestos),
    # copia restaurada en esta PC para desarrollar "Ordeño en Vivo Sala CMS".
    # Un solo rebaño en su base (Herd.OID = 1).
    "san_jose": {
        "nombre": "San José",
        "server": "localhost\\DELPRO",
        "database": "SanJose",
        "auth": "windows",
        "rebanos": [1],
        # Sala convencional: no tiene CMSGroupMilkSetting/MilkingDeviceVisit/
        # CMSMilkYield (tablas de la rotativa). Ver `tipo_sala()` más abajo.
        "sala": "convencional",
    },
}

# Tambo que se muestra por defecto al abrir la aplicación.
# El principal de la instalación: sus cosas (alertas, Vigilat, IoT, pantalla táctil) y a donde cae quien no nombra
# ninguno. Es éste salvo que se haya elegido otro. `tambos.DEFAULT_TAMBO` da siempre el actual (ver `__getattr__`).
PRINCIPAL_DE_FABRICA = "ponderosa"


def principal() -> str:
    registro = tambos_registro.leer()
    existentes = _ids_existentes(registro)
    for candidato in (registro.get("principal"), PRINCIPAL_DE_FABRICA):
        if candidato in existentes:
            return candidato
    return next(iter(existentes), PRINCIPAL_DE_FABRICA)


def __getattr__(nombre: str):
    if nombre == "DEFAULT_TAMBO":
        return principal()
    raise AttributeError(f"module {__name__!r} has no attribute {nombre!r}")


def _ids_existentes(registro: dict) -> list:
    """Los de fábrica y los agregados, sin los borrados."""
    todos = list(TAMBOS) + [i for i in registro["agregados"] if i not in TAMBOS]
    return [i for i in todos if i not in registro["borrados"]]


def _declarado(tambo_id: str) -> dict:
    """Lo declarado del tambo: el bloque de arriba o, si se agregó desde la pantalla, lo de `tambos_registro.json`. Un
    agregado no trae servidor ni base: salen de ⚙ Configuración, y sin ellos no se conecta a nada."""
    if tambo_id in TAMBOS:
        return dict(TAMBOS[tambo_id])
    datos = tambos_registro.leer()["agregados"].get(tambo_id)
    if not datos:
        return {}
    return {"nombre": datos.get("nombre") or tambo_id, "rebanos": datos.get("rebanos") or [], "auth": "windows"}


def _config_manual(tambo_id: str) -> dict:
    """Lo declarado del tambo (ver `_declarado`), combinado con los overrides de
    la página "⚙ Configuración" (ver `configuracion_tambo.py`). Lo editable
    desde la UI son la conexión (ip/puerto/usuario/contraseña), la base, el
    nombre y el tipo de sala — si no se configuró nada, esto es exactamente lo
    declarado, sin cambiar un bit el comportamiento de siempre.

    Import adentro de la función (no arriba del archivo): evita un ciclo,
    `configuracion_tambo.py` no importa `tambos` pero podría hacerlo a futuro.
    """
    import configuracion_tambo
    base = _declarado(tambo_id)
    cfg = configuracion_tambo.config_de(tambo_id)

    if cfg.get("nombre"):
        base["nombre"] = cfg["nombre"]
    if cfg.get("ip"):
        base["server"] = f"{cfg['ip']},{cfg['puerto']}" if cfg.get("puerto") else cfg["ip"]
        if cfg.get("usuario"):
            base["auth"] = "sql"
            base["user"] = cfg["usuario"]
            base["password"] = cfg.get("contrasena") or ""
        else:
            base["auth"] = "windows"
    # La base se elige desde ⚙ Configuración (campo "Base de datos") y pisa la de
    # arriba. Va aparte de ip/puerto/usuario: sirve igual con la conexión declarada acá.
    if cfg.get("base_datos"):
        base["database"] = cfg["base_datos"]
    if cfg.get("sala"):
        base["sala"] = cfg["sala"]
    return base


def rebanos_de(tambo_id: str) -> list:
    """OID de los rebaños (`Herd`) que son de este tambo.

    Lista vacía = no está declarado, y quien llame decide qué hacer (ver
    `rebano.por_defecto`, que en ese caso cae a deducirlo).
    """
    cfg = _config_manual(tambo_id)
    valor = cfg.get("rebanos") or cfg.get("rebano")
    if valor is None:
        return []
    if isinstance(valor, (list, tuple, set)):
        return [int(v) for v in valor]
    return [int(valor)]


def nombre_variable_password(tambo_id: str) -> str:
    """Nombre de la variable de entorno donde se espera la contraseña."""
    cfg = _config_manual(tambo_id)
    return cfg.get("password_env") or f"DELPRO_PWD_{tambo_id.upper()}"


def password_de(tambo_id: str) -> str:
    """Contraseña del tambo: variable de entorno primero, y si no, la que se
    haya guardado desde la página "⚙ Configuración" (ver
    `configuracion_tambo.py` — ahí sí se admite en archivo, a diferencia de
    este módulo, por decisión explícita del tambo)."""
    cfg = _config_manual(tambo_id)
    desde_entorno = os.environ.get(nombre_variable_password(tambo_id))
    return desde_entorno or cfg.get("password", "")


def es_produccion(tambo_id: str) -> bool:
    """True si el tambo apunta a una base de producción en vivo (bloquea IA)."""
    return bool(_config_manual(tambo_id).get("produccion"))


def tipo_sala(tambo_id: str) -> str:
    """"rotativa" o "convencional". Ver la nota de la clave "sala" arriba."""
    return _config_manual(tambo_id).get("sala") or "rotativa"


def nombre_de(tambo_id: str) -> str:
    return _config_manual(tambo_id).get("nombre", tambo_id)


def conexion(tambo_id: str) -> dict:
    """server/database/auth/user/password ya combinados con los overrides de
    la UI — lo que usa `db._conn_str` para conectar de verdad."""
    return _config_manual(tambo_id)


def existe(tambo_id: str) -> bool:
    """Es un tambo de esta instalación, esté activo o dado de baja. Uno borrado ya no es."""
    return isinstance(tambo_id, str) and tambo_id in _ids_existentes(tambos_registro.leer())


def borrado(tambo_id: str) -> bool:
    return isinstance(tambo_id, str) and tambo_id in tambos_registro.leer()["borrados"]


def de_baja(tambo_id: str) -> bool:
    """No se usa: lo dieron de baja o lo borraron. El principal no se puede dar de baja."""
    return borrado(tambo_id) or (tambo_id != principal() and tambo_id in tambos_registro.leer()["bajas"])


def activo(tambo_id: str) -> bool:
    """Existe y no está dado de baja."""
    return existe(tambo_id) and not de_baja(tambo_id)


def ids(incluir_bajas: bool = False) -> list:
    """Los ids de la instalación: los de fábrica y después los agregados, en el orden en que se agregaron."""
    registro = tambos_registro.leer()
    todos = _ids_existentes(registro)
    if incluir_bajas:
        return todos
    actual = principal()
    return [i for i in todos if i == actual or i not in registro["bajas"]]


def resolver(tambo_id: str) -> str:
    """Devuelve un id de tambo válido (usa el principal si no existe). Un tambo BORRADO no cae al principal: lo que
    quedó guardado con su id (un envío programado, un número de WhatsApp) terminaría leyendo los datos de otro."""
    if existe(tambo_id):
        return tambo_id
    if borrado(tambo_id):
        raise RuntimeError("Ese tambo se borró de esta instalación.")
    return principal()


def lista(incluir_bajas: bool = False) -> list:
    return [{"id": k, "nombre": nombre_de(k), "produccion": es_produccion(k), "sala": tipo_sala(k)}
            for k in ids(incluir_bajas)]


# --- Alta, baja y reactivación (⚙ Configuración › 🐄 Tambos) ----------------------------------------------------------

_MAX_NOMBRE = 60


def validar_nombre(nombre) -> str:
    """El nombre limpio, o ValueError. Sin «<» ni «>»: el nombre se dibuja en las pantallas de todos."""
    limpio = nombre.strip() if isinstance(nombre, str) else ""
    if not 2 <= len(limpio) <= _MAX_NOMBRE or any(c in "<>" or c < " " for c in limpio):
        raise ValueError(f"El nombre del tambo tiene que tener de 2 a {_MAX_NOMBRE} caracteres, sin «<» ni «>».")
    return limpio


def validar_rebanos(rebanos) -> list:
    """Los números de rebaño (`Herd`) del tambo, de una lista o de un texto como «1, 4». Hace falta declararlos: sin eso la
    aplicación los deduce de los grupos de ordeñe, y en una base con varios tambos mostraría el de otro."""
    if isinstance(rebanos, str):
        rebanos = [p for p in re.split(r"[,; ]+", rebanos.strip()) if p]
    elif isinstance(rebanos, int):
        rebanos = [rebanos]
    try:
        numeros = [int(str(v)) for v in rebanos]
    except (TypeError, ValueError):
        numeros = []
    if not numeros or any(n <= 0 for n in numeros):
        raise ValueError("Indicá el rebaño (o los rebaños) del tambo en DelPro: un número, por ejemplo 1.")
    return list(dict.fromkeys(numeros))


def _id_libre(nombre: str, usados: set) -> str:
    """Un id que sale del nombre (letras sin acentos, números y «_»). No cambia nunca más: con él se guarda todo."""
    base = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "_", base).strip("_")[:30].strip("_") or "tambo"
    nuevo, n = base, 2
    while nuevo in usados:
        nuevo, n = f"{base}_{n}", n + 1
    return nuevo


def _ahora() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _usados(registro: dict) -> set:
    return set(TAMBOS) | set(registro["agregados"]) | set(registro["borrados"])


def id_para(nombre: str) -> str:
    """El id que `agregar` le daría hoy a un tambo con ese nombre."""
    return _id_libre(validar_nombre(nombre), _usados(tambos_registro.leer()))


def agregar(nombre, rebanos, por: str) -> str:
    """Registra un tambo nuevo y devuelve su id. La conexión se carga aparte (⚙ Configuración)."""
    nombre, rebanos = validar_nombre(nombre), validar_rebanos(rebanos)
    nuevo = []

    def alta(registro):
        if any(nombre_de(i).casefold() == nombre.casefold() for i in _ids_existentes(registro)):
            raise ValueError(f"Ya hay un tambo que se llama «{nombre}» (puede estar dado de baja).")
        # El id de uno borrado no se vuelve a usar: lo que cargó sigue guardado con él.
        nuevo.append(_id_libre(nombre, _usados(registro)))
        registro["agregados"][nuevo[0]] = {"nombre": nombre, "rebanos": rebanos, "creado": _ahora(), "por": por}

    tambos_registro.modificar(alta)
    return nuevo[0]


def _equipo_de(server) -> str:
    """El equipo de una dirección de SQL Server, con el propio siempre igual: «localhost\\X», su nombre o su IP."""
    host = re.split(r"[\\\\,]", str(server or "").strip(), maxsplit=1)[0].lower()
    propio = socket.gethostname().lower()
    locales = {"localhost", "127.0.0.1", ".", "(local)", propio}
    try:
        locales |= set(socket.gethostbyname_ex(propio)[2])
    except OSError:
        pass
    return propio if host in locales else host


def lee_lo_mismo_que(server, base, rebanos, excepto: str | None = None) -> str | None:
    """El tambo que ya lee esa base con alguno de esos rebaños, o None. Dos así muestran las mismas vacas con otro nombre."""
    if not server or not base:
        return None
    equipo = _equipo_de(server)
    for i in ids(incluir_bajas=True):
        c = conexion(i)
        if (i != excepto and (c.get("database") or "").casefold() == base.casefold()
                and _equipo_de(c.get("server")) == equipo and set(rebanos_de(i)) & set(rebanos)):
            return i
    return None


def exigir_base_propia(server, base, rebanos, excepto: str | None = None) -> None:
    otro = lee_lo_mismo_que(server, base, rebanos, excepto)
    if otro:
        raise ValueError(f"La base {base} con ese rebaño ya es la de «{nombre_de(otro)}»: se verían sus vacas con otro nombre. "
                         "Si es un tambo nuevo, su backup va en una base propia.")


def cambiar_rebanos(tambo_id: str, rebanos) -> list:
    """Solo en un tambo agregado desde la pantalla: los de fábrica los declaran arriba."""
    rebanos = validar_rebanos(rebanos)

    def cambio(registro):
        datos = registro["agregados"].get(tambo_id)
        if not datos or tambo_id in TAMBOS:
            raise ValueError("Los rebaños de ese tambo están fijos en el programa.")
        datos["rebanos"] = rebanos

    tambos_registro.modificar(cambio)
    return rebanos


def dar_de_baja(tambo_id: str, por: str) -> None:
    """Deja de aparecer y de poder consultarse. No se borra nada y se puede reactivar."""
    if tambo_id == principal():
        raise ValueError(f"«{nombre_de(tambo_id)}» es el tambo principal de la instalación: no se puede dar de baja.")
    if not existe(tambo_id):
        raise ValueError("No existe ese tambo.")

    def baja(registro):
        if tambo_id in registro["bajas"]:
            raise ValueError("Ese tambo ya está dado de baja.")
        registro["bajas"][tambo_id] = {"cuando": _ahora(), "por": por}

    tambos_registro.modificar(baja)


def hacer_principal(tambo_id: str) -> None:
    """Las alertas, Vigilat, el Monitoreo IoT y la pantalla táctil pasan a ser de este tambo."""
    if not activo(tambo_id):
        raise ValueError("Ese tambo no existe o está dado de baja.")
    datos = conexion(tambo_id)
    if not (datos.get("server") and datos.get("database")):
        raise ValueError(f"«{nombre_de(tambo_id)}» todavía no tiene cargada la conexión: cargala antes en Configuración.")
    tambos_registro.modificar(lambda registro: registro.update(principal=tambo_id))


def marcar_borrado(tambo_id: str, por: str) -> None:
    """Lo saca de la instalación para siempre. La copia de lo suyo la hace antes `tambos_borrado.borrar`."""
    actual = principal()

    def borrar(registro):
        if tambo_id not in _ids_existentes(registro):
            raise ValueError("No existe ese tambo.")
        if tambo_id == actual:
            raise ValueError("Es el tambo principal: antes elegí otro como principal.")
        registro["principal"] = actual          # queda escrito: el de fábrica puede ser el que se borra
        registro["agregados"].pop(tambo_id, None)
        registro["bajas"].pop(tambo_id, None)
        registro["borrados"][tambo_id] = {"cuando": _ahora(), "por": por}

    tambos_registro.modificar(borrar)


def reactivar(tambo_id: str) -> None:
    def alta(registro):
        if registro["bajas"].pop(tambo_id, None) is None:
            raise ValueError("Ese tambo no está dado de baja.")

    tambos_registro.modificar(alta)
