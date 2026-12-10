# -*- coding: utf-8 -*-
"""Check-list de control del tambo: la carga que hace el operario en el celular.

QUÉ ES. El tambo tiene dos planillas de papel —"Control Diario" (11 puntos) y
"Control Semanal" (9)— con OK / NO / Comentarios por cada punto. Esto es esa
planilla, en el teléfono, con foto cuando algo está mal.

DÓNDE SE GUARDA, Y POR QUÉ NO EN DDM. En una base SQLite propia
(`checklist.db`), igual criterio que `podal.py` e `iot_monitoreo.py`. DDM es de
solo lectura para esta app (`delpro_lectura` es `db_datareader`) y además es la
base de DeLaval: lo que se escriba ahí **se pierde en el próximo restore**, que
es exactamente lo que pasó el 05/08/2026. La base es estado propio de cada
instalación y no va al repo (ver `.gitignore`).

LA PLANTILLA SE VERSIONA, y no es un detalle. Cuando el tambo agregue o saque
una tarea, las corridas viejas tienen que seguir mostrando lo que se preguntó
ESE día: si los items se editaran en el lugar, un "95% de cumplimiento" del mes
pasado pasaría a calcularse sobre preguntas que entonces no existían. Por eso
`guardar_plantilla` crea una versión nueva y deja la anterior intacta; las
corridas apuntan a la versión con la que se cargaron.

TRES MOMENTOS, NO DOS. El PDF diario trae 11 puntos, pero hacerlos completos en
cada ordeñe son 33 checks por día: eso termina en tildar OK sin mirar, y el
dato deja de servir. Cada item lleva su `frecuencia`:

    sesion   -> se pregunta en CADA ordeñe (lo que cambia entre turnos)
    diario   -> una vez al día
    semanal  -> el día de la semana que corresponda

El reparto inicial de los 11 puntos del PDF diario entre `sesion` y `diario`
está abajo, en SEMILLA, y es una PROPUESTA para que el tambo corrija: es
conocimiento de ellos, no del código.

LUGARES CON ETIQUETA (03/12/2026). Cada lugar a revisar tiene un código propio
que va en un QR o en una etiqueta NFC. Al escanearlo se carga una VISITA: cómo
está el lugar, sus tareas y una foto obligatoria. La visita es una corrida más
con `momento = 'lugar'`, y **no cuenta** para el cumplimiento ni la adherencia
del check-list (si contara, un recorrido haría parecer cumplido un ordeñe que
nadie cargó); lo que sí hace lo que se ve mal en un lugar es abrir una falla.
"""
from __future__ import annotations

import datetime
import json
import os
import secrets
import sqlite3
import threading
import uuid
from html import escape as _esc

_DIR = os.path.dirname(__file__)
_DB_PATH = os.path.join(_DIR, "checklist.db")
DIR_FOTOS = os.path.join(_DIR, "checklist_fotos")

_db_lock = threading.Lock()

MOMENTOS = ("sesion", "diario", "semanal")
ESTADOS = ("ok", "no", "na")
# La visita a un lugar. A propósito fuera de MOMENTOS: no se elige en el celular ni se le asigna a una tarea.
MOMENTO_LUGAR = "lugar"
MAX_FOTOS_VISITA = 4
MAX_NOMBRE_LUGAR = 80

# Tamaño máximo aceptado por foto YA redimensionada en el navegador (ver
# checklist.html). Una foto de celular pesa 4-8 MB y por el túnel, con señal de
# campo, no sube; el cliente la baja a ~1600px / ~300 KB. Este tope es la red
# de contención del servidor, no el objetivo.
MAX_BYTES_FOTO = 3 * 1024 * 1024
TIPOS_FOTO = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


# --- Semilla: los dos PDF del tambo, transcriptos ---------------------------
# (frecuencia, sector, tarea). El texto se mantiene como en la planilla de
# papel para que el operario reconozca cada punto; solo se corrigieron dos
# erratas evidentes ("tengas" -> "tengan", "ect" -> "etc").
SEMILLA = [
    # Control diario (11 puntos). Van a `sesion` los que dependen del ordeñe y
    # pueden cambiar de un turno a otro; a `diario` los de inspección de equipo,
    # que no cambian tres veces por día. PROPUESTA, a corregir por el tambo.
    ("sesion", "Rotativa", "Verificación del nivel de vacío"),
    ("sesion", "Rotativa", "Escuche si hay ruidos inusuales"),
    ("sesion", "Rotativa", "Limpieza de la cubierta de la plataforma, área de entrada/salida "
                           "y foso de la plataforma"),
    ("sesion", "Rotativa", "Confirmación de que el dispositivo de lavado funciona (lavado "
                           "completado, las unidades se lavan correctamente)"),
    ("sesion", "Rotativa", "Controlar que todos los puestos tengan sus partes (gancho, corrugado)"),
    ("sesion", "Piatinero", "Comprobar que el mismo está limpio"),
    ("diario", "Rotativa", "Comprobar si existen fugas (aire, agua, aceite, etc)"),
    ("diario", "Rotativa", "Limpieza de pantalla del controlador de rotativa"),
    ("diario", "Usher", "Inspección visual de todo el producto (tranquera, estado de cadenas)"),
    ("diario", "Usher", "Comprobar funcionamiento de elevación por medio de los cilindros neumáticos"),
    ("diario", "Usher", "Comprobación de que la usher se traslade de forma pareja y homogénea "
                        "sobre todo el trayecto (en ambas direcciones)"),
    # Control semanal (9 puntos), tal cual el PDF.
    ("semanal", "Rotativa", "Registro y control del software de DelPro"),
    ("semanal", "Usher", "Inspección de nivel de aceite (gabinete de acero inox)"),
    ("semanal", "Usher", "Constatar que el lubricador tenga grasa (cartucho plástico arriba "
                         "de la tranquera)"),
    ("semanal", "Usher", "Inspección de las cadenas de guía (cada 15 días limpiarlas de suciedad "
                         "o excedente de grasa y engrasar nuevamente)"),
    ("semanal", "Usher", "Inspección de los bujes de las ruedas — limpiarlas de suciedad o "
                         "excedente de grasa (cada 15 días engrasar)"),
    ("semanal", "Usher", "Inspección visual de línea de aire"),
    ("semanal", "Usher", "Comprobar la tensión de los cables de la puerta"),
    ("semanal", "TSR", "Lavado general de los protectores del robot"),
    ("semanal", "Piatinero", "Controlar el estado de dosificación de líquido"),
]


def _ahora() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _conectar() -> sqlite3.Connection:
    con = sqlite3.connect(_DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    # WAL: la carga del operario escribe mientras el panel de estadísticas lee.
    # Sin esto, un lector bloquea al que está guardando en el celular.
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("""
        CREATE TABLE IF NOT EXISTS plantilla (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tambo TEXT NOT NULL,
            version INTEGER NOT NULL,
            creada_en TEXT NOT NULL,
            creada_por TEXT,
            UNIQUE (tambo, version)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS item (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plantilla_id INTEGER NOT NULL REFERENCES plantilla(id),
            orden INTEGER NOT NULL,
            frecuencia TEXT NOT NULL,
            sector TEXT NOT NULL,
            tarea TEXT NOT NULL
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS ix_item_plantilla ON item(plantilla_id)")
    con.execute("""
        CREATE TABLE IF NOT EXISTS corrida (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tambo TEXT NOT NULL,
            plantilla_id INTEGER NOT NULL REFERENCES plantilla(id),
            fecha TEXT NOT NULL,
            momento TEXT NOT NULL,
            sesion INTEGER,
            usuario TEXT NOT NULL,
            guardada_en TEXT NOT NULL,
            -- Identificador que genera el CELULAR antes de mandar. Si el envío
            -- se reintenta al volver la señal (ver la cola de checklist.html),
            -- el UNIQUE evita que la misma carga entre dos veces.
            offline_id TEXT NOT NULL UNIQUE
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS ix_corrida_tambo_fecha ON corrida(tambo, fecha)")
    con.execute("""
        CREATE TABLE IF NOT EXISTS respuesta (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            corrida_id INTEGER NOT NULL REFERENCES corrida(id),
            item_id INTEGER NOT NULL REFERENCES item(id),
            estado TEXT NOT NULL,
            comentario TEXT
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS ix_respuesta_corrida ON respuesta(corrida_id)")
    con.execute("""
        CREATE TABLE IF NOT EXISTS foto (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            respuesta_id INTEGER NOT NULL REFERENCES respuesta(id),
            archivo TEXT NOT NULL,
            bytes INTEGER NOT NULL,
            creada_en TEXT NOT NULL
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS ix_foto_respuesta ON foto(respuesta_id)")
    # --- Lugares con etiqueta -----------------------------------------------
    # `codigo` es lo que va en el QR/NFC: no cambia nunca, así renombrar un
    # lugar no obliga a imprimir de nuevo. Un lugar no se borra, se da de baja.
    con.execute("""
        CREATE TABLE IF NOT EXISTS lugar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tambo TEXT NOT NULL,
            nombre TEXT NOT NULL,
            codigo TEXT NOT NULL UNIQUE,
            activo INTEGER NOT NULL DEFAULT 1,
            creado_en TEXT NOT NULL,
            creado_por TEXT
        )
    """)
    # Lo propio de una corrida con momento 'lugar'. `tomada_en` es la hora del
    # CELULAR al sacar la foto; la de llegada al servidor es corrida.guardada_en.
    con.execute("""
        CREATE TABLE IF NOT EXISTS visita (
            corrida_id INTEGER PRIMARY KEY REFERENCES corrida(id),
            lugar_id INTEGER NOT NULL REFERENCES lugar(id),
            estado TEXT NOT NULL,
            comentario TEXT,
            tomada_en TEXT NOT NULL
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS ix_visita_lugar ON visita(lugar_id)")
    # Las fotos de una visita son del lugar, no de una respuesta: tabla aparte.
    con.execute("""
        CREATE TABLE IF NOT EXISTS visita_foto (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            corrida_id INTEGER NOT NULL REFERENCES corrida(id),
            archivo TEXT NOT NULL,
            bytes INTEGER NOT NULL,
            creada_en TEXT NOT NULL
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS ix_visita_foto ON visita_foto(corrida_id)")
    # La base ya existe en el tambo: la columna se agrega sin tocar lo guardado.
    if "lugar_id" not in {c["name"] for c in con.execute("PRAGMA table_info(item)")}:
        con.execute("ALTER TABLE item ADD COLUMN lugar_id INTEGER REFERENCES lugar(id)")
    return con


# --- Plantilla --------------------------------------------------------------

def plantilla_vigente(tambo: str) -> dict:
    """La última versión de la plantilla del tambo. Si no hay ninguna, siembra
    la v1 con los dos PDF del tambo (ver SEMILLA)."""
    with _db_lock, _conectar() as con:
        fila = con.execute(
            "SELECT * FROM plantilla WHERE tambo = ? ORDER BY version DESC LIMIT 1",
            (tambo,)).fetchone()
        if fila is None:
            fila = _sembrar(con, tambo)
        items = con.execute(
            "SELECT id, orden, frecuencia, sector, tarea, lugar_id FROM item "
            "WHERE plantilla_id = ? ORDER BY orden", (fila["id"],)).fetchall()
    return {"id": fila["id"], "version": fila["version"], "tambo": tambo,
            "items": [dict(i) for i in items]}


def _sembrar(con: sqlite3.Connection, tambo: str) -> sqlite3.Row:
    cur = con.execute("INSERT INTO plantilla (tambo, version, creada_en, creada_por) "
                      "VALUES (?, 1, ?, 'semilla')", (tambo, _ahora()))
    pid = cur.lastrowid
    con.executemany("INSERT INTO item (plantilla_id, orden, frecuencia, sector, tarea) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(pid, i, f, s, t) for i, (f, s, t) in enumerate(SEMILLA, start=1)])
    return con.execute("SELECT * FROM plantilla WHERE id = ?", (pid,)).fetchone()


def guardar_plantilla(tambo: str, items: list, usuario: str) -> dict:
    """Crea una VERSIÓN NUEVA con los items dados. No edita la anterior: las
    corridas viejas tienen que seguir apuntando a lo que se preguntó ese día
    (ver la nota de arriba). `items`: [{frecuencia, sector, tarea, lugar_id}, ...];
    `lugar_id` es opcional: en qué lugar con etiqueta se revisa la tarea."""
    limpios = []
    for it in items:
        frec = str(it.get("frecuencia", "")).strip()
        if frec not in MOMENTOS:
            raise ValueError(f"Frecuencia inválida: {frec} (opciones: {', '.join(MOMENTOS)})")
        tarea = str(it.get("tarea", "")).strip()
        if not tarea:
            raise ValueError("Hay un item sin tarea")
        lugar_id = int(it["lugar_id"]) if it.get("lugar_id") else None
        limpios.append((frec, str(it.get("sector", "")).strip() or "General", tarea, lugar_id))
    if not limpios:
        raise ValueError("La plantilla no puede quedar vacía")

    with _db_lock, _conectar() as con:
        # Un lugar dado de baja se acepta (si se reactiva vuelve con sus tareas); uno ajeno o inexistente, no.
        propios = {f["id"] for f in con.execute("SELECT id FROM lugar WHERE tambo = ?", (tambo,))}
        if any(l is not None and l not in propios for _f, _s, _t, l in limpios):
            raise ValueError("Hay una tarea con un lugar que no existe en este tambo")
        ver = con.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM plantilla WHERE tambo = ?",
                          (tambo,)).fetchone()[0]
        cur = con.execute("INSERT INTO plantilla (tambo, version, creada_en, creada_por) "
                          "VALUES (?, ?, ?, ?)", (tambo, ver, _ahora(), usuario))
        pid = cur.lastrowid
        con.executemany("INSERT INTO item (plantilla_id, orden, frecuencia, sector, tarea, lugar_id) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        [(pid, i, f, s, t, l) for i, (f, s, t, l) in enumerate(limpios, start=1)])
    return plantilla_vigente(tambo)


def versiones(tambo: str) -> list:
    """El historial de plantillas del tambo, con cuántos items tenía cada una y
    cuántas cargas quedaron apuntando a ella. Se muestra en el editor para que
    se vea que versionar NO pierde nada: las corridas viejas siguen colgando de
    su versión."""
    with _db_lock, _conectar() as con:
        filas = con.execute("""
            SELECT p.id, p.version, p.creada_en, p.creada_por,
                   (SELECT COUNT(*) FROM item i WHERE i.plantilla_id = p.id) AS items,
                   (SELECT COUNT(*) FROM corrida c WHERE c.plantilla_id = p.id AND c.momento <> ?) AS corridas
            FROM plantilla p WHERE p.tambo = ? ORDER BY p.version DESC""", (MOMENTO_LUGAR, tambo)).fetchall()
    return [dict(f) for f in filas]


def items_para(tambo: str, momento: str) -> dict:
    """Los items que toca cargar en ese momento. `sesion` trae SOLO los de cada
    ordeñe; `diario` trae los diarios; `semanal`, los semanales. Se devuelven
    junto con el id y la versión de la plantilla, que viajan de vuelta al
    guardar para no depender de que el celular la tenga fresca."""
    if momento not in MOMENTOS:
        raise ValueError(f"Momento inválido: {momento} (opciones: {', '.join(MOMENTOS)})")
    pl = plantilla_vigente(tambo)
    pl["momento"] = momento
    pl["items"] = [i for i in pl["items"] if i["frecuencia"] == momento]
    return pl


# --- Carga ------------------------------------------------------------------

def guardar_corrida(tambo: str, momento: str, sesion, usuario: str, fecha: str,
                    respuestas: list, offline_id: str, fotos: dict | None = None) -> dict:
    """Guarda una carga completa del celular. ATÓMICA a propósito: la respuesta
    y sus fotos entran juntas o no entra nada, porque del otro lado hay una
    cola que reintenta cuando vuelve la señal y una carga a medias sería peor
    que ninguna.

    `respuestas`: [{item_id, estado, comentario}, ...].
    `fotos`: {item_id: [(nombre_archivo, bytes), ...]} — ya validadas por el
    llamador (ver `validar_foto`).
    `offline_id`: lo genera el celular. Si la misma carga llega dos veces
    (reintento después de un timeout que en realidad había entrado), la segunda
    se ignora y se devuelve la que ya estaba: `duplicada=True`.
    """
    if momento not in MOMENTOS:
        raise ValueError(f"Momento inválido: {momento}")
    if not str(offline_id or "").strip():
        raise ValueError("Falta el identificador de la carga (offline_id)")
    try:
        datetime.date.fromisoformat(fecha)
    except (TypeError, ValueError):
        raise ValueError(f"Fecha inválida: {fecha}")
    sesion = int(sesion) if str(sesion or "").strip() else None
    if momento == "sesion" and not sesion:
        raise ValueError("Falta indicar de qué ordeñe es el check-list")

    fotos = fotos or {}
    pl = plantilla_vigente(tambo)
    validos = {i["id"] for i in pl["items"]}
    limpias = []
    for r in respuestas:
        item_id = int(r.get("item_id", 0))
        if item_id not in validos:
            raise ValueError(f"El item {item_id} no es de la plantilla vigente")
        estado = str(r.get("estado", "")).strip().lower()
        if estado not in ESTADOS:
            raise ValueError(f"Estado inválido: {estado} (opciones: {', '.join(ESTADOS)})")
        comentario = (r.get("comentario") or "").strip() or None
        # Un "NO" sin decir qué pasó no sirve para nada después: es justo el
        # dato que el panel de estadísticas necesita para mostrar el problema.
        if estado == "no" and not comentario:
            raise ValueError("Cuando algo está mal hay que escribir qué pasó")
        limpias.append((item_id, estado, comentario))
    if not limpias:
        raise ValueError("No hay ninguna respuesta cargada")

    with _db_lock, _conectar() as con:
        ya = con.execute("SELECT id FROM corrida WHERE offline_id = ?", (offline_id,)).fetchone()
        if ya:
            return {"id": ya["id"], "duplicada": True}
        cur = con.execute(
            "INSERT INTO corrida (tambo, plantilla_id, fecha, momento, sesion, usuario, "
            "guardada_en, offline_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (tambo, pl["id"], fecha, momento, sesion, usuario, _ahora(), offline_id))
        cid = cur.lastrowid
        guardadas = 0
        for item_id, estado, comentario in limpias:
            rid = con.execute(
                "INSERT INTO respuesta (corrida_id, item_id, estado, comentario) "
                "VALUES (?, ?, ?, ?)", (cid, item_id, estado, comentario)).lastrowid
            for nombre, datos in fotos.get(item_id, []):
                ruta_rel = _escribir_foto(nombre, datos)
                con.execute("INSERT INTO foto (respuesta_id, archivo, bytes, creada_en) "
                            "VALUES (?, ?, ?, ?)", (rid, ruta_rel, len(datos), _ahora()))
                guardadas += 1
    return {"id": cid, "duplicada": False, "respuestas": len(limpias), "fotos": guardadas}


def validar_foto(nombre: str, tipo: str, datos: bytes) -> str:
    """Devuelve la extensión a usar, o levanta ValueError. El archivo no se
    guarda con el nombre que mandó el cliente: se genera uno propio (ver
    `_escribir_foto`), así que no hay forma de escribir fuera de DIR_FOTOS."""
    if not datos:
        raise ValueError(f"La foto {nombre} llegó vacía")
    if len(datos) > MAX_BYTES_FOTO:
        raise ValueError(f"La foto {nombre} pesa {len(datos) // 1024} KB, el máximo son "
                         f"{MAX_BYTES_FOTO // 1024} KB")
    ext = TIPOS_FOTO.get((tipo or "").split(";")[0].strip().lower())
    if not ext:
        raise ValueError(f"La foto {nombre} no es una imagen soportada ({tipo})")
    return ext


def _escribir_foto(nombre_con_ext: str, datos: bytes) -> str:
    """Guarda la foto EN DISCO y devuelve su ruta relativa. Al disco y no
    adentro de SQLite: unos pocos MB por día de blobs hacen crecer la base y el
    backup se vuelve impracticable, y encima cada lectura del panel se lleva la
    imagen puesta. Se reparte por año/mes para que ninguna carpeta junte miles
    de archivos."""
    hoy = datetime.date.today()
    sub = os.path.join(f"{hoy.year:04d}", f"{hoy.month:02d}")
    os.makedirs(os.path.join(DIR_FOTOS, sub), exist_ok=True)
    ruta_rel = os.path.join(sub, nombre_con_ext).replace("\\", "/")
    with open(os.path.join(DIR_FOTOS, ruta_rel), "wb") as f:
        f.write(datos)
    return ruta_rel


def nombre_de_foto(ext: str) -> str:
    return f"{uuid.uuid4().hex}{ext}"


def ruta_de_foto(foto_id: int) -> tuple | None:
    """(ruta absoluta, nombre) de una foto, o None si no existe. La ruta se
    arma desde DIR_FOTOS con lo guardado en la base, nunca con algo que venga
    del request."""
    return _ruta_en_disco("SELECT archivo FROM foto WHERE id = ?", foto_id)


def _ruta_en_disco(consulta: str, foto_id: int) -> tuple | None:
    with _db_lock, _conectar() as con:
        fila = con.execute(consulta, (foto_id,)).fetchone()
    if not fila:
        return None
    ruta = os.path.normpath(os.path.join(DIR_FOTOS, fila["archivo"]))
    if not ruta.startswith(os.path.normpath(DIR_FOTOS)) or not os.path.exists(ruta):
        return None
    return ruta, os.path.basename(ruta)


# --- Lugares con etiqueta (QR / NFC) ----------------------------------------

def _como_lugar(fila: sqlite3.Row) -> dict:
    return {"id": fila["id"], "tambo": fila["tambo"], "nombre": fila["nombre"], "codigo": fila["codigo"],
            "activo": bool(fila["activo"])}


def _nombre_de_lugar(con: sqlite3.Connection, tambo: str, nombre, salvo_id: int | None = None) -> str:
    """El nombre ya limpio, o ValueError. No puede repetirse entre los activos: en la lista y en la etiqueta no habría
    forma de saber cuál es cuál."""
    limpio = str(nombre or "").strip()
    if not limpio:
        raise ValueError("Falta el nombre del lugar")
    if len(limpio) > MAX_NOMBRE_LUGAR:
        raise ValueError(f"El nombre del lugar no puede pasar de {MAX_NOMBRE_LUGAR} letras")
    for f in con.execute("SELECT id, nombre FROM lugar WHERE tambo = ? AND activo = 1", (tambo,)):
        if f["id"] != salvo_id and f["nombre"].casefold() == limpio.casefold():
            raise ValueError(f"Ya hay un lugar activo que se llama «{f['nombre']}»")
    return limpio


def crear_lugar(tambo: str, nombre: str, usuario: str) -> dict:
    with _db_lock, _conectar() as con:
        limpio = _nombre_de_lugar(con, tambo, nombre)
        lid = con.execute("INSERT INTO lugar (tambo, nombre, codigo, creado_en, creado_por) VALUES (?, ?, ?, ?, ?)",
                          (tambo, limpio, secrets.token_urlsafe(9), _ahora(), usuario)).lastrowid
        return _como_lugar(con.execute("SELECT * FROM lugar WHERE id = ?", (lid,)).fetchone())


def actualizar_lugar(tambo: str, lugar_id: int, nombre=None, activo=None) -> dict:
    """Cambia el nombre y/o da de baja o reactiva. El código de la etiqueta no cambia nunca."""
    with _db_lock, _conectar() as con:
        fila = con.execute("SELECT * FROM lugar WHERE id = ? AND tambo = ?", (lugar_id, tambo)).fetchone()
        if fila is None:
            raise ValueError("Ese lugar no existe en este tambo")
        nuevo_activo = bool(fila["activo"]) if activo is None else bool(activo)
        nuevo_nombre = fila["nombre"] if nombre is None else str(nombre).strip()
        if nuevo_activo or nombre is not None:
            nuevo_nombre = _nombre_de_lugar(con, tambo, nuevo_nombre, salvo_id=lugar_id)
        con.execute("UPDATE lugar SET nombre = ?, activo = ? WHERE id = ?",
                    (nuevo_nombre, int(nuevo_activo), lugar_id))
        return _como_lugar(con.execute("SELECT * FROM lugar WHERE id = ?", (lugar_id,)).fetchone())


def lugar_por_codigo(codigo: str) -> dict | None:
    with _db_lock, _conectar() as con:
        fila = con.execute("SELECT * FROM lugar WHERE codigo = ?", (str(codigo or ""),)).fetchone()
    return _como_lugar(fila) if fila else None


# Cómo quedó una visita en los resúmenes: «no» si el lugar se vio mal en general o si alguna de sus tareas dio NO.
_ESTADO_DE_VISITA = """CASE WHEN v.estado = 'no' OR EXISTS
    (SELECT 1 FROM respuesta r WHERE r.corrida_id = v.corrida_id AND r.estado = 'no') THEN 'no' ELSE 'ok' END AS estado"""


def _ultima_visita(con: sqlite3.Connection, lugar_id: int) -> dict | None:
    fila = con.execute(f"""
        SELECT c.fecha, c.usuario, v.tomada_en, {_ESTADO_DE_VISITA} FROM visita v JOIN corrida c ON c.id = v.corrida_id
        WHERE v.lugar_id = ? ORDER BY v.tomada_en DESC, c.id DESC LIMIT 1""", (lugar_id,)).fetchone()
    return dict(fila) if fila else None


def lugares(tambo: str) -> list:
    """Todos los lugares del tambo (primero los activos), con cuántas tareas de la plantilla vigente tienen y la última
    visita."""
    tareas: dict = {}
    for i in plantilla_vigente(tambo)["items"]:
        tareas[i["lugar_id"]] = tareas.get(i["lugar_id"], 0) + 1
    with _db_lock, _conectar() as con:
        filas = con.execute("SELECT * FROM lugar WHERE tambo = ? ORDER BY activo DESC, id", (tambo,)).fetchall()
        return [{**_como_lugar(f), "tareas": tareas.get(f["id"], 0), "ultima_visita": _ultima_visita(con, f["id"])}
                for f in filas]


def ultima_visita(lugar_id: int) -> dict | None:
    with _db_lock, _conectar() as con:
        return _ultima_visita(con, lugar_id)


def items_de_lugar(tambo: str, lugar_id: int) -> list:
    return [i for i in plantilla_vigente(tambo)["items"] if i["lugar_id"] == lugar_id]


def lugares_hoy(tambo: str, fecha: str) -> list:
    """El recorrido del día: cada lugar activo y si ya se lo visitó en esa fecha."""
    with _db_lock, _conectar() as con:
        salida = []
        for lugar in con.execute("SELECT * FROM lugar WHERE tambo = ? AND activo = 1 ORDER BY id", (tambo,)).fetchall():
            v = con.execute(f"""
                SELECT v.tomada_en, {_ESTADO_DE_VISITA}, c.usuario FROM visita v JOIN corrida c ON c.id = v.corrida_id
                WHERE v.lugar_id = ? AND c.fecha = ? ORDER BY v.tomada_en DESC, c.id DESC LIMIT 1""",
                            (lugar["id"], fecha)).fetchone()
            salida.append({"nombre": lugar["nombre"], "visitado": v is not None,
                           "hora": v["tomada_en"][11:16] if v else None,
                           "usuario": v["usuario"] if v else None, "estado": v["estado"] if v else None})
    return salida


def qr_svg(url: str) -> str:
    """El QR como dibujo SVG con fondo blanco. Corrección de error alta: en el tambo las etiquetas se ensucian."""
    try:
        import segno
    except ImportError:
        # Se importa acá y no arriba: sin la librería LactIA tiene que arrancar igual.
        raise RuntimeError("Falta instalar la librería de códigos QR (segno): correr actualizar.bat.")
    return segno.make(url, error="h").svg_inline(omitsize=True, border=4, dark="#000", light="#fff")


def _hora_del_celular(tomada_en) -> str:
    try:
        return datetime.datetime.fromisoformat(str(tomada_en)).replace(tzinfo=None).isoformat(timespec="seconds")
    except ValueError:
        return _ahora()


def guardar_visita(codigo: str, usuario: str, fecha: str, tomada_en: str, respuestas: list, estado: str,
                   comentario: str | None, offline_id: str, fotos: list) -> dict:
    """Guarda lo que se cargó al escanear la etiqueta de un lugar. Atómica, igual que `guardar_corrida`.

    `respuestas`: [{item_id, estado, comentario}] de las tareas del lugar, TODAS. `estado` ('ok' / 'no') y `comentario`
    son del lugar en general. `fotos`: [(nombre_archivo, bytes)] ya validadas; sin foto no hay visita.

    Las tareas pueden ser de una versión anterior de la plantilla: la visita pudo quedar en la cola del celular
    mientras alguien la editaba, y rechazarla ahí sería perderla. La corrida queda apuntando a la versión contestada.
    """
    lugar = lugar_por_codigo(codigo)
    if lugar is None:
        raise ValueError("Esta etiqueta no es de ningún lugar")
    if not str(offline_id or "").strip():
        raise ValueError("Falta el identificador de la visita (offline_id)")
    with _db_lock, _conectar() as con:                     # el reintento se reconoce antes de validar nada
        ya = con.execute("SELECT id FROM corrida WHERE offline_id = ?", (offline_id,)).fetchone()
    if ya:
        return {"id": ya["id"], "duplicada": True}
    if not lugar["activo"]:
        raise ValueError(f"La etiqueta de «{lugar['nombre']}» está dada de baja")
    try:
        datetime.date.fromisoformat(fecha)
    except (TypeError, ValueError):
        raise ValueError(f"Fecha inválida: {fecha}")
    estado = str(estado or "").strip().lower()
    comentario = str(comentario or "").strip() or None
    if estado not in ("ok", "no"):
        raise ValueError("Falta decir cómo está el lugar (OK o NO)")
    if estado == "no" and not comentario:
        raise ValueError("Cuando algo está mal hay que escribir qué pasó")
    if not fotos:
        raise ValueError("Falta la foto del lugar")
    if len(fotos) > MAX_FOTOS_VISITA:
        raise ValueError(f"Como máximo {MAX_FOTOS_VISITA} fotos por visita")

    limpias = {}
    for r in respuestas:
        item_id = int(r.get("item_id", 0))
        est = str(r.get("estado", "")).strip().lower()
        com = str(r.get("comentario") or "").strip() or None
        if est not in ESTADOS:
            raise ValueError(f"Estado inválido: {est} (opciones: {', '.join(ESTADOS)})")
        if est == "no" and not com:
            raise ValueError("Cuando algo está mal hay que escribir qué pasó")
        if item_id in limpias:
            raise ValueError("Hay una tarea contestada dos veces")
        limpias[item_id] = (est, com)

    pid = _plantilla_contestada(lugar, list(limpias))

    with _db_lock, _conectar() as con:
        ya = con.execute("SELECT id FROM corrida WHERE offline_id = ?", (offline_id,)).fetchone()
        if ya:                                            # dos reintentos a la vez
            return {"id": ya["id"], "duplicada": True}
        cid = con.execute(
            "INSERT INTO corrida (tambo, plantilla_id, fecha, momento, sesion, usuario, guardada_en, offline_id) "
            "VALUES (?, ?, ?, ?, NULL, ?, ?, ?)",
            (lugar["tambo"], pid, fecha, MOMENTO_LUGAR, usuario, _ahora(), offline_id)).lastrowid
        con.execute("INSERT INTO visita (corrida_id, lugar_id, estado, comentario, tomada_en) VALUES (?, ?, ?, ?, ?)",
                    (cid, lugar["id"], estado, comentario, _hora_del_celular(tomada_en)))
        con.executemany("INSERT INTO respuesta (corrida_id, item_id, estado, comentario) VALUES (?, ?, ?, ?)",
                        [(cid, item_id, est, com) for item_id, (est, com) in limpias.items()])
        for nombre, datos in fotos:
            con.execute("INSERT INTO visita_foto (corrida_id, archivo, bytes, creada_en) VALUES (?, ?, ?, ?)",
                        (cid, _escribir_foto(nombre, datos), len(datos), _ahora()))
    return {"id": cid, "duplicada": False, "estado": estado, "fotos": len(fotos)}


def _plantilla_contestada(lugar: dict, item_ids: list) -> int:
    """El id de la versión de la plantilla a la que corresponden esas respuestas, o ValueError si no son exactamente
    las tareas que ese lugar tenía en alguna versión."""
    vigente = plantilla_vigente(lugar["tambo"])
    if not item_ids:
        if any(i["lugar_id"] == lugar["id"] for i in vigente["items"]):
            raise ValueError("Faltan contestar las tareas de este lugar: volvé a escanear la etiqueta")
        return vigente["id"]
    marcas = ",".join("?" * len(item_ids))
    with _db_lock, _conectar() as con:
        filas = con.execute(
            f"SELECT i.id, i.lugar_id, i.plantilla_id FROM item i JOIN plantilla p ON p.id = i.plantilla_id "
            f"WHERE p.tambo = ? AND i.id IN ({marcas})", (lugar["tambo"], *item_ids)).fetchall()
        versiones_ = {f["plantilla_id"] for f in filas}
        if len(filas) != len(item_ids) or len(versiones_) != 1 or any(f["lugar_id"] != lugar["id"] for f in filas):
            raise ValueError("Esas tareas no son las de este lugar: volvé a escanear la etiqueta")
        pid = versiones_.pop()
        total = con.execute("SELECT COUNT(*) FROM item WHERE plantilla_id = ? AND lugar_id = ?",
                            (pid, lugar["id"])).fetchone()[0]
    if total != len(item_ids):
        raise ValueError("Faltan contestar tareas de este lugar")
    return pid


def ruta_de_foto_visita(foto_id: int) -> tuple | None:
    return _ruta_en_disco("SELECT archivo FROM visita_foto WHERE id = ?", foto_id)


# De qué tambo es cada foto: se mira antes de entregarla, para no mostrarle a nadie la de un tambo que no ve.
def tambo_de_foto(foto_id: int) -> str | None:
    return _tambo_de("SELECT c.tambo FROM foto f JOIN respuesta r ON r.id = f.respuesta_id "
                     "JOIN corrida c ON c.id = r.corrida_id WHERE f.id = ?", foto_id)


def tambo_de_foto_visita(foto_id: int) -> str | None:
    return _tambo_de("SELECT c.tambo FROM visita_foto f JOIN corrida c ON c.id = f.corrida_id WHERE f.id = ?", foto_id)


def _tambo_de(consulta: str, foto_id: int) -> str | None:
    with _db_lock, _conectar() as con:
        fila = con.execute(consulta, (foto_id,)).fetchone()
    return fila["tambo"] if fila else None


# --- Lectura (la usa la etapa 2, y la pantalla para saber qué falta hoy) -----

def corridas(tambo: str, desde: str, hasta: str) -> list:
    """Las cargas del rango, con sus respuestas y fotos. Una fila por corrida."""
    with _db_lock, _conectar() as con:
        cs = con.execute(
            "SELECT * FROM corrida WHERE tambo = ? AND fecha BETWEEN ? AND ? "
            "ORDER BY fecha DESC, sesion, guardada_en", (tambo, desde, hasta)).fetchall()
        salida = []
        for c in cs:
            rs = con.execute("""
                SELECT r.id, r.estado, r.comentario, i.sector, i.tarea, i.frecuencia
                FROM respuesta r JOIN item i ON i.id = r.item_id
                WHERE r.corrida_id = ? ORDER BY i.orden""", (c["id"],)).fetchall()
            detalle = []
            for r in rs:
                fotos = con.execute("SELECT id FROM foto WHERE respuesta_id = ?",
                                    (r["id"],)).fetchall()
                d = dict(r)
                d["fotos"] = [f["id"] for f in fotos]
                detalle.append(d)
            fila = dict(c)
            fila["respuestas"] = detalle
            if c["momento"] == MOMENTO_LUGAR:
                v = con.execute("""
                    SELECT v.lugar_id, l.nombre AS lugar, v.estado, v.comentario, v.tomada_en
                    FROM visita v JOIN lugar l ON l.id = v.lugar_id WHERE v.corrida_id = ?""", (c["id"],)).fetchone()
                fila["visita"] = {**dict(v), "fotos": [f["id"] for f in con.execute(
                    "SELECT id FROM visita_foto WHERE corrida_id = ? ORDER BY id", (c["id"],))]}
            salida.append(fila)
    return salida


def estadisticas(tambo: str, desde: str, hasta: str, ordenes_por_dia: int = 3) -> dict:
    """Todo lo que muestra el panel del check-list, en una sola pasada.

    DOS PREGUNTAS DISTINTAS, y las dos importan:

      * **Cumplimiento**: de lo que se cargó, cuánto dio OK.
      * **Adherencia**: cuántas de las cargas ESPERADAS se hicieron.

    Un 100% de cumplimiento sobre el 40% de las sesiones no vale nada, y es el
    error clásico de estos tableros: se mira solo lo primero y el número queda
    hermoso justamente porque casi no se carga. Por eso van juntas y la
    adherencia se calcula contra lo esperado, no contra lo cargado.

    `ordenes_por_dia`: cuántos ordeñes tiene el día en este tambo. Sale de
    DelPro (`CMSGroupMilkSetting.NumberOfMilkings`) — el llamador lo pasa, acá
    no se asume un 3 fijo.

    Los N/A NO cuentan como incumplimiento ni como cumplimiento: salen del
    denominador. Marcar "no aplica" en una tarea que ese día no correspondía no
    es un error del tambo y no tiene por qué ensuciar el porcentaje.

    Las visitas a lugares con etiqueta NO entran en ninguna de las dos cuentas;
    sí en las fallas, y van aparte en `visitas`.
    """
    todas = corridas(tambo, desde, hasta)
    corrs = [c for c in todas if c["momento"] != MOMENTO_LUGAR]

    total_ok = total_no = total_na = 0
    por_sector: dict = {}
    por_usuario: dict = {}
    por_tarea: dict = {}
    por_dia: dict = {}
    for c in corrs:
        dia = por_dia.setdefault(c["fecha"], {"ok": 0, "no": 0, "na": 0, "corridas": 0})
        dia["corridas"] += 1
        for r in c["respuestas"]:
            est = r["estado"]
            if est == "ok":
                total_ok += 1
            elif est == "no":
                total_no += 1
            else:
                total_na += 1
            dia[est] = dia.get(est, 0) + 1
            for clave, dic in ((r["sector"], por_sector), (c["usuario"], por_usuario),
                               (r["tarea"], por_tarea)):
                d = dic.setdefault(clave, {"ok": 0, "no": 0, "na": 0})
                d[est] += 1
            if est == "no":
                por_tarea[r["tarea"]].setdefault("sector", r["sector"])

    def _pct(d: dict):
        base = d["ok"] + d["no"]
        return round(100 * d["ok"] / base, 1) if base else None

    evaluadas = total_ok + total_no
    resumen = {
        "respuestas": evaluadas + total_na, "ok": total_ok, "no": total_no, "na": total_na,
        "cumplimiento": round(100 * total_ok / evaluadas, 1) if evaluadas else None,
        "corridas": len(corrs),
    }

    # --- Adherencia: lo esperado contra lo cargado -------------------------
    # Esperado por día = un check-list por ordeñe + uno diario. El semanal se
    # cuenta aparte (uno por semana) para no castigar los seis días que no toca.
    d0 = datetime.date.fromisoformat(desde)
    d1 = datetime.date.fromisoformat(hasta)
    dias = (d1 - d0).days + 1
    hechas_ses = {(c["fecha"], c["sesion"]) for c in corrs if c["momento"] == "sesion"}
    hechas_dia = {c["fecha"] for c in corrs if c["momento"] == "diario"}
    semanas = {datetime.date.fromisoformat(c["fecha"]).isocalendar()[:2]
               for c in corrs if c["momento"] == "semanal"}
    esperado_ses = dias * max(1, ordenes_por_dia)
    semanas_rango = len({(d0 + datetime.timedelta(days=k)).isocalendar()[:2] for k in range(dias)})
    adherencia = {
        "dias": dias,
        "sesion": {"esperadas": esperado_ses, "hechas": len(hechas_ses),
                   "pct": round(100 * len(hechas_ses) / esperado_ses, 1) if esperado_ses else None},
        "diario": {"esperadas": dias, "hechas": len(hechas_dia),
                   "pct": round(100 * len(hechas_dia) / dias, 1) if dias else None},
        "semanal": {"esperadas": semanas_rango, "hechas": len(semanas),
                    "pct": round(100 * len(semanas) / semanas_rango, 1) if semanas_rango else None},
    }
    # Los huecos concretos, para poder reclamarlos: qué día y qué ordeñe falta.
    faltantes = []
    for k in range(dias):
        f = (d0 + datetime.timedelta(days=k)).isoformat()
        for s in range(1, max(1, ordenes_por_dia) + 1):
            if (f, s) not in hechas_ses:
                faltantes.append({"fecha": f, "momento": "sesion", "sesion": s})
        if f not in hechas_dia:
            faltantes.append({"fecha": f, "momento": "diario", "sesion": None})
    adherencia["faltantes"] = faltantes

    return {
        "desde": desde, "hasta": hasta, "resumen": resumen, "adherencia": adherencia,
        "por_sector": [{"clave": k, **v, "cumplimiento": _pct(v)}
                       for k, v in sorted(por_sector.items(), key=lambda x: -x[1]["no"])],
        "por_usuario": [{"clave": k, **v, "cumplimiento": _pct(v)}
                        for k, v in sorted(por_usuario.items(), key=lambda x: -x[1]["no"])],
        # Ranking de lo que más falla: es lo que dice DÓNDE está el problema.
        "ranking": [{"tarea": k, "sector": v.get("sector"), "ok": v["ok"], "no": v["no"],
                     "na": v["na"], "cumplimiento": _pct(v)}
                    for k, v in sorted(por_tarea.items(), key=lambda x: -x[1]["no"]) if v["no"]],
        "por_dia": [{"fecha": f, **v, "cumplimiento": _pct(v)} for f, v in sorted(por_dia.items())],
        "fallas": _fallas(_para_fallas(todas)),
        **_resumen_de_visitas(tambo, todas),
    }


def _para_fallas(todas: list) -> list:
    """Las corridas como las mira `_fallas`: a cada visita se le suma cómo se vio el lugar en general, como si fuera
    una tarea más («Revisión de <lugar>»). Así un problema abre una falla y la próxima visita en la que está bien la
    cierra."""
    salida = []
    for c in todas:
        if c["momento"] == MOMENTO_LUGAR:
            v = c["visita"]
            general = {"tarea": f"Revisión de {v['lugar']}", "sector": "Lugares", "estado": v["estado"],
                       "comentario": v["comentario"], "fotos": []}
            c = {**c, "respuestas": c["respuestas"] + [general], "fotos_visita": v["fotos"]}
        salida.append(c)
    return salida


def _resumen_de_visitas(tambo: str, todas: list) -> dict:
    visitas = [{
        "fecha": c["fecha"], "usuario": c["usuario"], "guardada_en": c["guardada_en"],
        **{k: c["visita"][k] for k in ("lugar", "estado", "comentario", "tomada_en", "fotos")},
        "tareas_mal": [{"tarea": r["tarea"], "comentario": r["comentario"]}
                       for r in c["respuestas"] if r["estado"] == "no"],
    } for c in todas if c["momento"] == MOMENTO_LUGAR]
    visitas.sort(key=lambda v: (v["fecha"], v["tomada_en"]), reverse=True)
    hoy = datetime.date.today().isoformat()
    recorrido = lugares_hoy(tambo, hoy)
    return {"visitas": visitas, "lugares_activos": len(recorrido), "hoy": hoy,
            "sin_visitar_hoy": [x["nombre"] for x in recorrido if not x["visitado"]]}


def _fallas(corrs: list) -> list:
    """Los problemas del período: cada tarea que estuvo mal, desde cuándo hasta
    cuándo, con el comentario y la foto de la primera vez.

    SE MIDE POR DÍA, NO POR SESIÓN, y hay un motivo. El check-list se llena en
    cada ordeñe, así que lo normal es que una tarea dé NO a la mañana y OK al
    mediodía; si se cerrara la falla en el primer OK, TODO daría "resuelta en 0
    días" y la medida no serviría para nada. Además, dentro del mismo día un NO
    y un OK sobre la misma tarea son dos lecturas contradictorias del mismo
    estado: puede que se haya arreglado entre ordeñes, o que el del turno
    siguiente no lo haya mirado. No hay forma de distinguirlo en el dato.

    Entonces: un día "está mal" si tuvo al menos un NO. Los días malos SEGUIDOS
    son UN problema (una racha), y se cierra el primer día posterior CON CARGA
    en el que no hubo ningún NO. Los días sin carga no cortan la racha: no
    saber no es lo mismo que estar bien.

    Consecuencia a tener presente al leer: una falla que de verdad se arregló
    entre ordeñes figura como "1 día", no como 0.
    """
    # Por tarea: qué días tuvieron NO, cuáles tuvieron carga, y el detalle del
    # primer NO de cada racha (que es el que lleva el comentario y la foto).
    dias_con_carga: dict = {}     # tarea -> {fecha}
    dias_malos: dict = {}         # tarea -> {fecha}
    primer_no: dict = {}          # (tarea, fecha) -> detalle
    for c in corrs:
        for r in c["respuestas"]:
            t = r["tarea"]
            dias_con_carga.setdefault(t, set()).add(c["fecha"])
            if r["estado"] == "no":
                dias_malos.setdefault(t, set()).add(c["fecha"])
                clave = (t, c["fecha"])
                # El primero del día en orden real (las corridas vienen de la
                # más nueva a la más vieja, así que la última que se ve gana).
                primer_no[clave] = {
                    "momento": c["momento"], "sesion": c["sesion"], "usuario": c["usuario"],
                    "sector": r["sector"], "comentario": r["comentario"], "fotos": r["fotos"],
                    "fotos_visita": c.get("fotos_visita", []),
                }

    fallas = []
    for tarea, malos in dias_malos.items():
        con_carga = sorted(dias_con_carga.get(tarea, set()))
        malos_ord = sorted(malos)
        # Racha = días malos consecutivos DENTRO de los días con carga: un día
        # sin cargar en el medio no corta el problema.
        idx = {f: i for i, f in enumerate(con_carga)}
        rachas, actual = [], [malos_ord[0]]
        for prev, f in zip(malos_ord, malos_ord[1:]):
            if idx[f] == idx[prev] + 1:
                actual.append(f)
            else:
                rachas.append(actual)
                actual = [f]
        rachas.append(actual)

        for racha in rachas:
            ini, fin = racha[0], racha[-1]
            posteriores = [f for f in con_carga if f > fin]
            resuelta = posteriores[0] if posteriores else None
            det = primer_no[(tarea, ini)]
            fallas.append({
                "fecha": ini, "ultimo_dia_mal": fin, "dias_mal": len(racha),
                "tarea": tarea, **det,
                "resuelta_el": resuelta,
                "dias_abierta": ((datetime.date.fromisoformat(resuelta)
                                  - datetime.date.fromisoformat(ini)).days
                                 if resuelta else None),
                "abierta": resuelta is None,
            })
    # Las abiertas primero (es la lista de reclamo) y dentro de cada grupo, las
    # más viejas arriba: una falla vieja sin resolver es la que más urge.
    fallas.sort(key=lambda f: (not f["abierta"], f["fecha"]))
    return fallas


def hechas_hoy(tambo: str, fecha: str) -> list:
    """Qué se cargó ya ese día: [{momento, sesion}]. La pantalla lo usa para
    marcar lo que falta y no pedir dos veces lo mismo."""
    with _db_lock, _conectar() as con:
        fs = con.execute("SELECT momento, sesion FROM corrida WHERE tambo = ? AND fecha = ? AND momento <> ?",
                         (tambo, fecha, MOMENTO_LUGAR)).fetchall()
    return [{"momento": f["momento"], "sesion": f["sesion"]} for f in fs]


# --- Novedades del check-list, para el resumen periódico por WhatsApp/------
# Telegram/Email (ver app.py::_revisar_novedades_checklist). Reusa `_fallas`,
# no duplica el criterio de "qué es una falla abierta".
# ---------------------------------------------------------------------------
def novedades(tambo: str, dias_atras: int = 90, dias_resueltas: int = 2) -> dict:
    """{"abiertas": [...], "resueltas": [...]} -- fallas abiertas AHORA MISMO
    y las que se resolvieron en los últimos `dias_resueltas` días.

    `dias_atras` mira bastante para atrás (90 días, no la ventana corta del
    resumen) al calcular las fallas: una que sigue abierta desde hace mucho
    tiene que mostrar cuánto hace de verdad, no recortado a los últimos días.
    `dias_resueltas` sí es corto, es la ventana de "novedad": una falla
    resuelta hace un mes ya no es noticia."""
    hoy = datetime.date.today()
    desde = (hoy - datetime.timedelta(days=dias_atras)).isoformat()
    fallas = estadisticas(tambo, desde, hoy.isoformat())["fallas"]
    limite = (hoy - datetime.timedelta(days=dias_resueltas)).isoformat()
    return {
        "abiertas": [f for f in fallas if f["abierta"]],
        "resueltas": [f for f in fallas if not f["abierta"] and f["resuelta_el"] and f["resuelta_el"] >= limite],
    }


def _dias_desde(fecha: str) -> int:
    return (datetime.date.today() - datetime.date.fromisoformat(fecha)).days + 1


def texto_novedades(datos: dict, nombre_tambo: str = None) -> str | None:
    """Mensaje de texto con las fallas abiertas y resueltas (ver `novedades`).
    None si no hay nada que contar, para que el llamador no mande un mensaje
    vacío -- mismo criterio que `tablero.texto_resumen`."""
    if not datos["abiertas"] and not datos["resueltas"]:
        return None
    encabezado = "📋 Check-list de control" + (f" — {nombre_tambo}" if nombre_tambo else "")
    partes = [encabezado]
    if datos["abiertas"]:
        partes.append("\n*Fallas abiertas*")
        for f in datos["abiertas"]:
            dias = _dias_desde(f["fecha"])
            coment = f" — {f['comentario']}" if f.get("comentario") else ""
            partes.append(f"🔴 {f['tarea']} ({f['sector']}): hace {dias} día{'s' if dias != 1 else ''}{coment}")
    if datos["resueltas"]:
        partes.append("\n*Resueltas*")
        for f in datos["resueltas"]:
            dias = f["dias_abierta"]
            partes.append(f"✅ {f['tarea']} ({f['sector']}): resuelta el {f['resuelta_el']} "
                          f"({dias} día{'s' if dias != 1 else ''} abierta)")
    return "\n".join(partes)


def html_novedades(datos: dict, nombre_tambo: str = None) -> str | None:
    """Como texto_novedades, pero en HTML para el mail (ver correo.enviar_html)
    -- mismo criterio visual que tablero.html_resumen: badges de color reales,
    fondo claro. None si no hay nada que contar."""
    if not datos["abiertas"] and not datos["resueltas"]:
        return None
    filas = []
    for f in datos["abiertas"]:
        dias = _dias_desde(f["fecha"])
        coment = (f' <span style="color:#94a3b8;font-size:12px;">— {_esc(f["comentario"])}</span>'
                  if f.get("comentario") else "")
        filas.append(f"""<tr>
  <td style="padding:7px 0;border-bottom:1px solid #eef1f4;">
    <span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:#E4002B;margin-right:8px;"></span>
    <span style="color:#334155;font-size:13px;">{_esc(f['tarea'])} <span style="color:#94a3b8;font-size:12px;">({_esc(f['sector'])})</span></span>{coment}
  </td>
  <td style="padding:7px 0;border-bottom:1px solid #eef1f4;text-align:right;white-space:nowrap;">
    <span style="color:#0f172a;font-size:13px;font-weight:700;">hace {dias} día{'s' if dias != 1 else ''}</span>
  </td>
</tr>""")
    for f in datos["resueltas"]:
        dias = f["dias_abierta"]
        filas.append(f"""<tr>
  <td style="padding:7px 0;border-bottom:1px solid #eef1f4;">
    <span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:#00875A;margin-right:8px;"></span>
    <span style="color:#334155;font-size:13px;">{_esc(f['tarea'])} <span style="color:#94a3b8;font-size:12px;">({_esc(f['sector'])})</span></span>
  </td>
  <td style="padding:7px 0;border-bottom:1px solid #eef1f4;text-align:right;white-space:nowrap;">
    <span style="color:#0f172a;font-size:13px;font-weight:700;">resuelta ({dias} día{'s' if dias != 1 else ''})</span>
  </td>
</tr>""")
    titulo = "Check-list de control" + (f" — {nombre_tambo}" if nombre_tambo else "")
    return f"""<div style="background:#f1f5f9;padding:24px 12px;font-family:-apple-system,'Segoe UI',Arial,sans-serif;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;margin:0 auto;background:#ffffff;border-radius:10px;border:1px solid #e2e8f0;overflow:hidden;">
<tr><td style="background:#0072CE;padding:16px 20px;">
<span style="color:#ffffff;font-size:17px;font-weight:700;">📋 {_esc(titulo)}</span>
</td></tr>
<tr><td style="padding:4px 20px 20px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">
{''.join(filas)}
</table>
</td></tr>
</table>
</div>"""
