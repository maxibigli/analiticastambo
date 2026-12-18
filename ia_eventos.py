# -*- coding: utf-8 -*-
"""Lo que mide el equipo de visión del tambo, recibido por `POST /api/ia/ingreso/<tambo>` (ver `ia_analiticas`): una fila por
medición («pasada»).

FORMATO (versión 1): un objeto JSON, con la clave del equipo en la cabecera `X-Token`.

    {"version": 1, "equipo": "jetson-1", "modelo": "renguera-0.3",
     "eventos": [{"id": "2026-12-13-0712-0031", "analitica": "renguera", "momento": "2026-12-13T07:12:03", "animal": 1234,
                  "valor": 3.2, "confianza": 0.86, "camara": "manga", "clip": "2026-12-13/071203.mp4", "datos": {}}]}

  * `id` (obligatorio, hasta 64 letras, números, «_», «.», «:» o «-»): lo pone el equipo y no se repite. Si el mismo evento llega
    dos veces (un reintento después de un corte) la segunda cuenta como duplicada y no se guarda;
  * `analitica`: una de `ia_analiticas.CLAVES` y tiene que estar encendida en ese tambo (si no, ese evento se rechaza);
  * `momento`: la hora local del tambo (AAAA-MM-DDTHH:MM:SS); con zona horaria se pasa a la hora local de esta PC. No puede estar
    más de 10 minutos en el futuro (reloj del equipo mal puesto) ni tener más de 90 días;
  * `animal`: el número de la vaca en DelPro (entero mayor que 0). Sin él, o con 0, es una pasada sin identificar;
  * `valor`: la medida (renguera y score corporal: puntaje de 1 a 5, con decimales) y `confianza` de 0 a 1 (opcional). **En el score corporal
    `valor` puede faltar**: es la foto de la pasada, todavía sin puntaje (se guarda con `SIN_PUNTAJE`, 0);
  * `camara` y `clip`: de dónde salió y cómo se llama el recorte en el equipo (solo el nombre: el video no viaja);
  * `datos`: un objeto con lo que el equipo quiera guardar de más (hasta 2 KB).

`eventos` puede venir vacío: es un latido, para que la pantalla muestre que el equipo está conectado. Un evento inválido NO tira
a los demás: la respuesta dice cuáles se rechazaron y por qué (`rechazados`); lo que hay que arreglar en el equipo.

Se guarda en `ia_eventos.db` (SQLite, estado de cada instalación, fuera de git: tiene los números de las vacas y los nombres de los
recortes). No se borra nada solo; si crece, hace falta una retención (hoy no hay).
"""
import contextlib
import datetime
import json
import math
import os
import re
import sqlite3

import ia_analiticas

RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ia_eventos.db")
VERSION_FORMATO = 1
MAX_EVENTOS = 200
MAX_DATOS_BYTES = 2048
FUTURO_MAX_MIN = 10
ANTIGUEDAD_MAX_DIAS = 90
MAX_LISTA = 200                  # vacas que devuelve «a revisar» (el total viene aparte)
FORMATO = "%Y-%m-%d %H:%M:%S"
_RE_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_RE_VACA = re.compile(r"[0-9]{1,9}")

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS eventos (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    tambo TEXT NOT NULL,
    id_origen TEXT NOT NULL,
    analitica TEXT NOT NULL,
    momento TEXT NOT NULL,
    animal INTEGER,
    valor REAL NOT NULL,
    confianza REAL,
    camara TEXT,
    clip TEXT,
    datos TEXT,
    recibido TEXT NOT NULL,
    animal_por TEXT,
    animal_ref INTEGER,
    animal_prob REAL,
    animal_desfase REAL,
    UNIQUE (tambo, id_origen)
);
CREATE INDEX IF NOT EXISTS ix_ia_eventos_analitica ON eventos (tambo, analitica, momento);
CREATE INDEX IF NOT EXISTS ix_ia_eventos_vaca ON eventos (tambo, animal, momento);
CREATE TABLE IF NOT EXISTS contacto (
    tambo TEXT PRIMARY KEY,
    ultimo TEXT NOT NULL,
    equipo TEXT,
    modelo TEXT,
    ultimo_error TEXT,
    ultimo_error_en TEXT
);
CREATE TABLE IF NOT EXISTS identificaciones (
    tambo TEXT NOT NULL,
    analitica TEXT NOT NULL,
    cuando TEXT NOT NULL,
    resumen TEXT NOT NULL,
    PRIMARY KEY (tambo, analitica)
);
"""

# Lo que se sumó después de la primera versión del archivo: una base que ya existe lo recibe al abrirla (`_migrar`).
# `animal_por`: quién le puso el número a la pasada (vacío = lo mandó el equipo; «delpro» = el cruce de `ia_identificacion`, con la lectura de
# DelPro, la probabilidad y la diferencia de hora que se usaron).
#
# `modelo`: la versión del modelo del equipo que midió la pasada (viene en el encabezado del pedido, no en cada evento): sirve para comparar
# lo que medía un modelo contra lo que mide el siguiente. Las pasadas guardadas antes de este cambio quedan sin modelo.
_COLUMNAS_DE_EVENTOS = (("animal_por", "TEXT"), ("animal_ref", "INTEGER"), ("animal_prob", "REAL"), ("animal_desfase", "REAL"),
                        ("modelo", "TEXT"))


class IngresoError(ValueError):
    """El pedido entero está mal (no es un objeto, versión que no se entiende, demasiados eventos): no se guarda nada."""


class EventoInvalido(ValueError):
    """Un evento está mal: se rechaza él solo y el resto entra."""


def _migrar(con: sqlite3.Connection) -> None:
    """Suma a `eventos` las columnas que una base creada antes no tiene (la tabla ya existe, así que `CREATE TABLE IF NOT EXISTS` no las agrega)."""
    existentes = {fila[1] for fila in con.execute("PRAGMA table_info(eventos)")}
    for nombre, tipo in _COLUMNAS_DE_EVENTOS:
        if nombre not in existentes:
            try:
                con.execute(f"ALTER TABLE eventos ADD COLUMN {nombre} {tipo}")
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():          # otro hilo la agregó justo antes
                    raise


def _conectar(ruta: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(ruta or RUTA, timeout=10, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(_ESQUEMA)
    _migrar(con)
    return con


# --------------------------------------------------------------------------- validación de un evento
def _texto(valor, que: str, maximo: int, obligatorio: bool = False):
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if obligatorio:
            raise EventoInvalido(f"«{que}» es obligatorio.")
        return None
    if not isinstance(valor, str):
        raise EventoInvalido(f"«{que}» tiene que ser texto.")
    texto = valor.strip()
    if len(texto) > maximo or any(ord(c) < 32 for c in texto):
        raise EventoInvalido(f"«{que}» tiene que ser texto de una línea, de hasta {maximo} letras.")
    return texto


def _numero(valor, que: str) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        raise EventoInvalido(f"«{que}» tiene que ser un número.")
    return float(valor)


def _momento(valor, ahora: datetime.datetime) -> str:
    if not isinstance(valor, str) or not 16 <= len(valor.strip()) <= 40:
        raise EventoInvalido("«momento» tiene que ser una fecha y hora, como 2026-12-13T07:12:03.")
    try:
        cuando = datetime.datetime.fromisoformat(valor.strip())
    except ValueError:
        raise EventoInvalido("«momento» tiene que ser una fecha y hora, como 2026-12-13T07:12:03.") from None
    if cuando.tzinfo is not None:
        cuando = cuando.astimezone().replace(tzinfo=None)
    if cuando > ahora + datetime.timedelta(minutes=FUTURO_MAX_MIN):
        raise EventoInvalido("«momento» está en el futuro: revisá el reloj del equipo.")
    if cuando < ahora - datetime.timedelta(days=ANTIGUEDAD_MAX_DIAS):
        raise EventoInvalido(f"«momento» tiene más de {ANTIGUEDAD_MAX_DIAS} días.")
    return cuando.strftime(FORMATO)


def _animal(valor):
    """El número de la vaca, o None si no está identificada (sin dato o 0)."""
    if valor is None:
        return None
    if isinstance(valor, bool):
        raise EventoInvalido("«animal» tiene que ser el número de la vaca.")
    if isinstance(valor, str):
        texto = valor.strip()
        if not texto:
            return None
        if not _RE_VACA.fullmatch(texto):
            raise EventoInvalido("«animal» tiene que ser el número de la vaca (un entero mayor que 0), o faltar si no se identificó.")
        numero = int(texto)
    elif isinstance(valor, int):
        numero = valor
    elif isinstance(valor, float) and math.isfinite(valor) and valor.is_integer():
        numero = int(valor)
    else:
        raise EventoInvalido("«animal» tiene que ser el número de la vaca (un entero mayor que 0), o faltar si no se identificó.")
    if numero == 0:
        return None
    if not 0 < numero < 10 ** 9:
        raise EventoInvalido("«animal» tiene que ser el número de la vaca (un entero mayor que 0), o faltar si no se identificó.")
    return numero


def _valor_renguera(valor) -> float:
    numero = _numero(valor, "valor")
    if not 1 <= numero <= 5:
        raise EventoInvalido("«valor» de renguera va de 1 a 5.")
    return numero


SIN_PUNTAJE = 0.0            # lo que se guarda como `valor` de una pasada que es solo la foto: ningún puntaje real es 0 (van de 1 a 5)


def _valor_score_corporal(valor) -> float:
    """El score corporal de 1 a 5. **Puede faltar**: es la foto de una pasada que todavía no se puntuó (la etapa en que se junta el
    material para enseñarle al modelo) y se guarda con `SIN_PUNTAJE`. Las cuentas con puntajes tienen que dejar afuera esas filas."""
    if valor is None:
        return SIN_PUNTAJE
    numero = _numero(valor, "valor")
    if not 1 <= numero <= 5:
        raise EventoInvalido("«valor» del score corporal va de 1 a 5 (o no va, si es solo la foto de la pasada).")
    return numero


# El valor de cada análisis tiene su regla. Un análisis disponible sin regla acá no se recibe (lo cubre la prueba).
KG_MIN, KG_MAX = 20.0, 1500.0


def _valor_peso(valor) -> float:
    """El peso de una vaca en kilos, medido por la balanza de la puerta."""
    numero = _numero(valor, "valor")
    if not KG_MIN <= numero <= KG_MAX:
        raise EventoInvalido(f"«valor» del peso va de {KG_MIN:g} a {KG_MAX:g} kg.")
    return numero


VALIDADORES = {"renguera": _valor_renguera, "score_corporal": _valor_score_corporal, "peso": _valor_peso}


def _datos(valor):
    if valor is None:
        return None
    if not isinstance(valor, dict):
        raise EventoInvalido("«datos» tiene que ser un objeto.")
    try:
        texto = json.dumps(valor, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        raise EventoInvalido("«datos» no se puede guardar: tiene que ser un objeto JSON común.") from None
    if len(texto.encode("utf-8")) > MAX_DATOS_BYTES:
        raise EventoInvalido(f"«datos» pesa más de {MAX_DATOS_BYTES} bytes.")
    return texto


def _evento(crudo, habilitadas: set, ahora: datetime.datetime) -> tuple:
    """`(id, analitica, momento, animal, valor, confianza, camara, clip, datos)` ya validado, o `EventoInvalido`."""
    if not isinstance(crudo, dict):
        raise EventoInvalido("tiene que ser un objeto.")
    id_ = crudo.get("id")
    if not isinstance(id_, str) or not _RE_ID.fullmatch(id_):
        raise EventoInvalido("«id» es obligatorio: hasta 64 letras, números, «_», «.», «:» o «-».")
    analitica = crudo.get("analitica")
    if not isinstance(analitica, str) or analitica not in ia_analiticas.CLAVES:
        raise EventoInvalido("«analitica» no es un análisis que LactIA conozca.")
    if analitica not in habilitadas:
        nombre = next(a["nombre"] for a in ia_analiticas.ANALITICAS if a["clave"] == analitica)
        raise EventoInvalido(f"«{nombre}» no está encendido en este tambo (⚙ Configuración › 🧠 IA).")
    valor = VALIDADORES[analitica](crudo.get("valor"))
    confianza = None
    if crudo.get("confianza") is not None:
        confianza = _numero(crudo["confianza"], "confianza")
        if not 0 <= confianza <= 1:
            raise EventoInvalido("«confianza» va de 0 a 1.")
    return (id_, analitica, _momento(crudo.get("momento"), ahora), _animal(crudo.get("animal")), valor, confianza,
            _texto(crudo.get("camara"), "camara", 40), _texto(crudo.get("clip"), "clip", 200), _datos(crudo.get("datos")))


# --------------------------------------------------------------------------- recibir
def _anotar(con: sqlite3.Connection, tambo: str, ahora: datetime.datetime, equipo=None, modelo=None, error=None) -> None:
    """El último mensaje del equipo (y el último problema, que se conserva hasta que haya otro)."""
    cuando = ahora.isoformat(timespec="seconds")
    con.execute(
        """INSERT INTO contacto (tambo, ultimo, equipo, modelo, ultimo_error, ultimo_error_en) VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(tambo) DO UPDATE SET ultimo = excluded.ultimo,
             equipo = COALESCE(excluded.equipo, equipo), modelo = COALESCE(excluded.modelo, modelo),
             ultimo_error = COALESCE(excluded.ultimo_error, ultimo_error),
             ultimo_error_en = COALESCE(excluded.ultimo_error_en, ultimo_error_en)""",
        (tambo, cuando, equipo, modelo, error[:300] if error else None, cuando if error else None))


def anotar_contacto(tambo: str, ahora: datetime.datetime | None = None, error: str | None = None, ruta: str | None = None) -> None:
    """El equipo habló (pidió su configuración, o mandó algo que no se pudo leer): para la pantalla, que dice si está conectado."""
    with contextlib.closing(_conectar(ruta)) as con, con:
        _anotar(con, tambo, ahora or datetime.datetime.now(), error=error)


def recibir(tambo: str, cuerpo, habilitadas: set, ahora: datetime.datetime | None = None, ruta: str | None = None) -> dict:
    """Guarda los eventos válidos del pedido. `habilitadas`: los análisis encendidos del tambo (`ia_analiticas.habilitadas`).
    Devuelve `{"recibidos", "duplicados", "rechazados": [{"indice", "id", "motivo"}]}`. Un pedido mal formado levanta
    `IngresoError` y no guarda nada."""
    ahora = ahora or datetime.datetime.now()
    if not isinstance(cuerpo, dict):
        raise IngresoError("El cuerpo tiene que ser un objeto JSON.")
    version = cuerpo.get("version")
    if isinstance(version, bool) or version != VERSION_FORMATO:
        raise IngresoError(f"Esta versión de LactIA entiende el formato {VERSION_FORMATO}: falta «version» o es otra.")
    eventos = cuerpo.get("eventos", [])
    if not isinstance(eventos, list):
        raise IngresoError("«eventos» tiene que ser una lista.")
    if len(eventos) > MAX_EVENTOS:
        raise IngresoError(f"Hasta {MAX_EVENTOS} eventos por pedido: mandá el resto en otro.")
    try:
        equipo, modelo = _texto(cuerpo.get("equipo"), "equipo", 40), _texto(cuerpo.get("modelo"), "modelo", 40)
    except EventoInvalido as exc:
        raise IngresoError(str(exc)) from None
    filas, rechazados = [], []
    for indice, crudo in enumerate(eventos):
        try:
            filas.append(_evento(crudo, habilitadas, ahora))
        except EventoInvalido as exc:
            id_ = crudo.get("id") if isinstance(crudo, dict) and isinstance(crudo.get("id"), str) else None
            rechazados.append({"indice": indice, "id": id_[:64] if id_ else None, "motivo": str(exc)})
    nuevos = 0
    with contextlib.closing(_conectar(ruta)) as con, con:
        for fila in filas:
            nuevos += con.execute(
                """INSERT OR IGNORE INTO eventos (tambo, id_origen, analitica, momento, animal, valor, confianza, camara, clip, datos,
                   recibido, modelo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (tambo, *fila, ahora.strftime(FORMATO), modelo)).rowcount
        motivo = None
        if rechazados:
            primero = rechazados[0]
            motivo = f"Evento {primero['indice'] + 1}: {primero['motivo']}" + (
                f" (y {len(rechazados) - 1} más)" if len(rechazados) > 1 else "")
        _anotar(con, tambo, ahora, equipo, modelo, motivo)
    return {"recibidos": nuevos, "duplicados": len(filas) - nuevos, "rechazados": rechazados}


def contacto(tambo: str, ruta: str | None = None) -> dict | None:
    """Lo último que se supo del equipo de ese tambo, o None si nunca habló."""
    with contextlib.closing(_conectar(ruta)) as con:
        fila = con.execute("SELECT ultimo, equipo, modelo, ultimo_error, ultimo_error_en FROM contacto WHERE tambo = ?",
                           (tambo,)).fetchone()
    return dict(fila) if fila else None


# --------------------------------------------------------------------------- ponerle número a las pasadas (ver `ia_identificacion`)
def pasadas_sin_animal(tambo: str, analitica: str, desde: str, hasta: str, ruta: str | None = None, incluir_delpro: bool = False) -> list:
    """`(n, momento)` de las pasadas de ese análisis sin vaca identificada entre dos horas (texto `FORMATO`), por hora. Con `incluir_delpro` también
    las que ya tienen un número puesto por el cruce con DelPro (para volver a calcularlas); las que trajo el equipo con su propio número, nunca."""
    with contextlib.closing(_conectar(ruta)) as con:
        filas = con.execute("""SELECT n, momento FROM eventos WHERE tambo = ? AND analitica = ? AND (animal IS NULL OR (? AND animal_por = 'delpro'))
                               AND momento >= ? AND momento <= ? ORDER BY momento, n""",
                            (tambo, analitica, 1 if incluir_delpro else 0, desde, hasta)).fetchall()
    return [(f[0], f[1]) for f in filas]


def contar_pasadas(tambo: str, analitica: str, desde: str, ruta: str | None = None) -> dict:
    """Las pasadas de ese análisis desde una hora (texto `FORMATO`), según cómo tienen el número de la vaca: `{"total", "del_equipo", "por_delpro",
    "sin_numero"}` (el número que mandó el equipo, el que puso el cruce con DelPro y las que no lo tienen)."""
    with contextlib.closing(_conectar(ruta)) as con:
        filas = con.execute("""SELECT CASE WHEN animal IS NULL THEN 'sin_numero' WHEN animal_por = 'delpro' THEN 'por_delpro' ELSE 'del_equipo' END,
                                      COUNT(*) FROM eventos WHERE tambo = ? AND analitica = ? AND momento >= ? GROUP BY 1""",
                            (tambo, analitica, desde)).fetchall()
    cuentas = {"del_equipo": 0, "por_delpro": 0, "sin_numero": 0, **{f[0]: f[1] for f in filas}}
    return {"total": sum(cuentas.values()), **cuentas}


def contar_identificaciones(tambo: str, analitica: str, desde: str, hasta: str, ruta: str | None = None) -> int:
    """Cuántas pasadas tienen entre dos horas un número puesto por el cruce con DelPro."""
    with contextlib.closing(_conectar(ruta)) as con:
        return con.execute("""SELECT COUNT(*) FROM eventos WHERE tambo = ? AND analitica = ? AND animal_por = 'delpro'
                              AND momento >= ? AND momento <= ?""", (tambo, analitica, desde, hasta)).fetchone()[0]


def _poner(con, tambo: str, filas: list) -> int:
    cambiadas = 0
    for n, animal, lectura, probabilidad, diferencia in filas:
        cambiadas += con.execute(
            """UPDATE eventos SET animal = ?, animal_por = 'delpro', animal_ref = ?, animal_prob = ?, animal_desfase = ?
               WHERE tambo = ? AND n = ? AND animal IS NULL""",
            (int(animal), int(lectura), float(probabilidad), float(diferencia), tambo, int(n))).rowcount
    return cambiadas


def _sacar(con, tambo: str, analitica: str, desde: str, hasta: str) -> int:
    return con.execute(
        """UPDATE eventos SET animal = NULL, animal_por = NULL, animal_ref = NULL, animal_prob = NULL, animal_desfase = NULL
           WHERE tambo = ? AND analitica = ? AND animal_por = 'delpro' AND momento >= ? AND momento <= ?""",
        (tambo, analitica, desde, hasta)).rowcount


def poner_animales(tambo: str, filas: list, ruta: str | None = None) -> int:
    """Le pone el número de la vaca a pasadas que no lo tenían. `filas`: `(n, animal, lectura de DelPro, probabilidad, diferencia de hora)`.
    Una pasada que ya tiene vaca NO se toca (lo que mandó el equipo con su propio número manda). Devuelve cuántas cambió."""
    with contextlib.closing(_conectar(ruta)) as con, con:
        return _poner(con, tambo, filas)


def sacar_identificaciones(tambo: str, analitica: str, desde: str, hasta: str, ruta: str | None = None) -> int:
    """Deshace los números puestos por el cruce con DelPro entre dos horas (vuelven a quedar sin identificar). Lo que mandó el equipo no se toca."""
    with contextlib.closing(_conectar(ruta)) as con, con:
        return _sacar(con, tambo, analitica, desde, hasta)


def reemplazar_identificaciones(tambo: str, analitica: str, desde: str, hasta: str, filas: list, deshacer: bool = False,
                                ruta: str | None = None) -> tuple:
    """`(deshechas, puestas)`: con `deshacer` saca los números que había puesto el cruce con DelPro entre dos horas y pone los nuevos, todo en una
    sola transacción: si algo falla no queda a medio hacer (sin números, o con la mitad de los nuevos)."""
    with contextlib.closing(_conectar(ruta)) as con, con:
        deshechas = _sacar(con, tambo, analitica, desde, hasta) if deshacer else 0
        return deshechas, _poner(con, tambo, filas)


def guardar_resumen_identificacion(tambo: str, analitica: str, resumen: dict, ahora: datetime.datetime, ruta: str | None = None) -> None:
    """Lo que salió de la última vez que se identificó (para la pantalla)."""
    with contextlib.closing(_conectar(ruta)) as con, con:
        con.execute("""INSERT INTO identificaciones (tambo, analitica, cuando, resumen) VALUES (?, ?, ?, ?)
                       ON CONFLICT(tambo, analitica) DO UPDATE SET cuando = excluded.cuando, resumen = excluded.resumen""",
                    (tambo, analitica, ahora.isoformat(timespec="seconds"), json.dumps(resumen, ensure_ascii=False, separators=(",", ":"))))


def resumen_identificacion(tambo: str, analitica: str, ruta: str | None = None) -> dict | None:
    """La última identificación de ese análisis, o None si nunca se hizo."""
    with contextlib.closing(_conectar(ruta)) as con:
        fila = con.execute("SELECT resumen FROM identificaciones WHERE tambo = ? AND analitica = ?", (tambo, analitica)).fetchone()
    if not fila:
        return None
    try:
        return json.loads(fila[0])
    except ValueError:
        return None


# --------------------------------------------------------------------------- renguera
LECTURAS_DIAS_MAX = 90
LECTURAS_LIMITE_MAX = 5000
_LECTURAS_FILAS_MAX = 50000          # tope de lo que se lee para el resumen (una ventana de 90 días con muchas pasadas no se carga entera)


def lecturas_renguera(tambo: str, dias: int = 7, limite: int = 100, vaca: int | None = None,
                      ahora: datetime.datetime | None = None, ruta: str | None = None) -> dict:
    """Cada pasada de renguera guardada (la más nueva primero), para la tabla y las estadísticas: vaca, puntaje, confianza, cámara, modelo y
    cómo se identificó la vaca. `resumen` cuenta TODAS las de la ventana (de `dias` días, y de una sola vaca si se pide `vaca`), aunque
    `lecturas` traiga solo las últimas `limite`. Una pasada sin confianza informada tiene `confianza` en None."""
    dias = min(max(int(dias), 1), LECTURAS_DIAS_MAX)
    limite = min(max(int(limite), 1), LECTURAS_LIMITE_MAX)
    ahora = ahora or datetime.datetime.now()
    desde = (ahora - datetime.timedelta(days=dias)).strftime(FORMATO)
    consulta = """SELECT momento, animal, valor, confianza, camara, modelo, animal_por, animal_prob, clip, datos FROM eventos
                  WHERE tambo = ? AND analitica = 'renguera' AND momento >= ?"""
    parametros = [tambo, desde]
    if vaca is not None:
        consulta += " AND animal = ?"
        parametros.append(int(vaca))
    with contextlib.closing(_conectar(ruta)) as con:
        filas = con.execute(consulta + " ORDER BY momento DESC, n DESC LIMIT ?", (*parametros, _LECTURAS_FILAS_MAX)).fetchall()
    distribucion = [0] * 5               # pasadas con puntaje que redondea a 1, 2, 3, 4 y 5
    vacas, suma, suma_conf, con_conf, sin_identificar, por_delpro = set(), 0.0, 0.0, 0, 0, 0
    lecturas = []
    for f in filas:
        distribucion[min(max(round(f["valor"]), 1), 5) - 1] += 1
        suma += f["valor"]
        if f["confianza"] is not None:
            suma_conf += f["confianza"]
            con_conf += 1
        if f["animal"] is None:
            sin_identificar += 1
        else:
            vacas.add(f["animal"])
            por_delpro += f["animal_por"] == "delpro"
        if len(lecturas) < limite:
            try:
                datos = json.loads(f["datos"]) if f["datos"] else None
            except ValueError:
                datos = None
            lecturas.append({"momento": f["momento"].replace(" ", "T"), "vaca": f["animal"], "puntaje": round(f["valor"], 2),
                             "confianza": None if f["confianza"] is None else round(f["confianza"], 3), "camara": f["camara"],
                             "modelo": f["modelo"], "identificada_por": (f["animal_por"] or "equipo") if f["animal"] is not None else None,
                             "probabilidad": None if f["animal_prob"] is None else round(f["animal_prob"], 3),
                             "clip": f["clip"], "datos": datos})
    n = len(filas)
    return {"dias": dias, "desde": desde[:10], "vaca": vaca,
            "resumen": {"pasadas": n, "vacas": len(vacas), "sin_identificar": sin_identificar, "identificadas_delpro": int(por_delpro),
                        "puntaje_promedio": round(suma / n, 2) if n else None,
                        "confianza_promedio": round(suma_conf / con_conf, 3) if con_conf else None,
                        "distribucion": distribucion, "truncado": n >= _LECTURAS_FILAS_MAX},
            "lecturas": lecturas}


PASADAS_FILAS_MAX = 20000            # tope de las pasadas que se leen de un análisis para contarlas y listarlas


def pasadas_de(tambo: str, analitica: str, desde: str, hasta: str | None = None, ruta: str | None = None) -> tuple:
    """`(pasadas, truncado)`: las pasadas de ese análisis entre dos momentos (`AAAA-MM-DD HH:MM:SS`, `hasta` sin incluir), de la más nueva a la
    más vieja, con lo que hace falta para contarlas y para cruzarlas con DelPro. No mira el puntaje: sirve también para las fotos sin puntaje."""
    consulta = """SELECT id_origen, momento, animal, animal_por, animal_prob, camara, clip, modelo, valor, confianza, datos FROM eventos
                  WHERE tambo = ? AND analitica = ? AND momento >= ?"""
    parametros: list = [tambo, analitica, desde]
    if hasta:
        consulta += " AND momento < ?"
        parametros.append(hasta)
    with contextlib.closing(_conectar(ruta)) as con:
        filas = con.execute(consulta + " ORDER BY momento DESC, n DESC LIMIT ?", (*parametros, PASADAS_FILAS_MAX + 1)).fetchall()
    return [dict(f) for f in filas[:PASADAS_FILAS_MAX]], len(filas) > PASADAS_FILAS_MAX


EVOLUCION_DIAS_MAX = 366            # el largo más grande que se grafica (un año)
_EVOLUCION_FILAS_MAX = 200000
AGRUPACIONES = ("dia", "semana", "mes")


def _inicio_de_periodo(dia: datetime.date, agrupar: str) -> datetime.date:
    if agrupar == "semana":
        return dia - datetime.timedelta(days=dia.weekday())          # la semana empieza el lunes
    if agrupar == "mes":
        return dia.replace(day=1)
    return dia


def _siguiente_periodo(inicio: datetime.date, agrupar: str) -> datetime.date:
    if agrupar == "semana":
        return inicio + datetime.timedelta(days=7)
    if agrupar == "mes":
        return (inicio.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return inicio + datetime.timedelta(days=1)


def evolucion_renguera(tambo: str, desde: datetime.date, hasta: datetime.date, agrupar: str = "dia",
                       ahora: datetime.datetime | None = None, ruta: str | None = None) -> dict:
    """Cómo evolucionan en el tiempo las pasadas de renguera: un renglón por día, semana (desde el lunes) o mes entre `desde` y `hasta`
    (los dos días incluidos), también los que no tuvieron ninguna pasada. De cada período: pasadas y vacas distintas, puntaje promedio, las
    pasadas por clase (el puntaje redondeado a 1..5) y las VACAS por clase (cada vaca cuenta una sola vez, en la clase de su peor pasada del
    período; las pasadas sin vaca identificada no cuentan como vacas). `total` es lo mismo para todo el rango, con cada vaca en su peor clase."""
    if agrupar not in AGRUPACIONES:
        raise ValueError("Agrupá por día, semana o mes.")
    if hasta < desde:
        raise ValueError("La fecha «hasta» es anterior a «desde».")
    if (hasta - desde).days + 1 > EVOLUCION_DIAS_MAX:
        raise ValueError(f"El rango puede tener hasta {EVOLUCION_DIAS_MAX} días.")
    ahora = ahora or datetime.datetime.now()
    with contextlib.closing(_conectar(ruta)) as con:
        filas = con.execute("""SELECT momento, animal, valor FROM eventos WHERE tambo = ? AND analitica = 'renguera'
                               AND momento >= ? AND momento < ? ORDER BY momento LIMIT ?""",
                            (tambo, desde.strftime("%Y-%m-%d 00:00:00"),
                             (hasta + datetime.timedelta(days=1)).strftime("%Y-%m-%d 00:00:00"), _EVOLUCION_FILAS_MAX)).fetchall()
    periodos: dict = {}
    inicio = _inicio_de_periodo(desde, agrupar)
    while inicio <= hasta:
        periodos[inicio] = {"inicio": inicio.isoformat(), "pasadas": 0, "suma": 0.0, "por_clase": [0] * 5, "peor": {}}
        inicio = _siguiente_periodo(inicio, agrupar)
    total = {"pasadas": 0, "suma": 0.0, "por_clase": [0] * 5, "peor": {}}
    for momento, animal, valor in filas:
        clase = min(max(round(valor), 1), 5) - 1
        p = periodos[_inicio_de_periodo(datetime.date.fromisoformat(momento[:10]), agrupar)]
        for acumulado in (p, total):
            acumulado["pasadas"] += 1
            acumulado["suma"] += valor
            acumulado["por_clase"][clase] += 1
            if animal is not None:
                acumulado["peor"][animal] = max(acumulado["peor"].get(animal, 0), clase)

    def cerrar(a: dict) -> dict:
        vacas_por_clase = [0] * 5
        for c in a["peor"].values():
            vacas_por_clase[c] += 1
        out = {"pasadas": a["pasadas"], "vacas": len(a["peor"]), "puntaje_promedio": round(a["suma"] / a["pasadas"], 2) if a["pasadas"] else None,
               "pasadas_por_clase": a["por_clase"], "vacas_por_clase": vacas_por_clase}
        if "inicio" in a:
            out["inicio"] = a["inicio"]
        return out

    return {"desde": desde.isoformat(), "hasta": hasta.isoformat(), "agrupar": agrupar, "periodos": [cerrar(p) for p in periodos.values()],
            "total": cerrar(total), "truncado": len(filas) >= _EVOLUCION_FILAS_MAX}


def renguera(tambo: str, parametros: dict, ahora: datetime.datetime | None = None, ruta: str | None = None) -> dict:
    """Las pasadas de los últimos `dias` y las vacas que tienen al menos `pasadas_minimas` con puntaje desde `score_alerta`.
    Solo cuentan las pasadas con confianza de `confianza_minima` % o más (una pasada sin confianza informada cuenta)."""
    ahora = ahora or datetime.datetime.now()
    desde = (ahora - datetime.timedelta(days=parametros["dias"])).strftime(FORMATO)
    minima = parametros["confianza_minima"] / 100
    with contextlib.closing(_conectar(ruta)) as con:
        filas = con.execute("""SELECT animal, momento, valor, confianza, animal_por FROM eventos
                               WHERE tambo = ? AND analitica = 'renguera' AND momento >= ? ORDER BY momento, n""",
                            (tambo, desde)).fetchall()
    contadas = descartadas = sin_identificar = por_delpro = 0
    vacas: dict = {}
    for animal, momento, valor, confianza, animal_por in filas:
        if confianza is not None and confianza < minima:
            descartadas += 1
            continue
        contadas += 1
        if animal is None:
            sin_identificar += 1
            continue
        por_delpro += animal_por == "delpro"
        v = vacas.setdefault(animal, {"vaca": animal, "pasadas": 0, "marcadas": 0, "maximo": valor})
        v["pasadas"] += 1
        if valor >= parametros["score_alerta"]:
            v["marcadas"] += 1
            v["ultima_marcada"] = momento.replace(" ", "T")                # la última pasada que de verdad pasó el umbral
        v["maximo"] = max(v["maximo"], valor)
        v["ultimo"], v["ultima_vez"] = valor, momento.replace(" ", "T")      # van por hora: la última pasada es la última que se ve
    a_revisar = sorted((v for v in vacas.values() if v["marcadas"] >= parametros["pasadas_minimas"]),
                       key=lambda v: (-v["marcadas"], -v["maximo"], v["vaca"]))
    for v in a_revisar:
        v["maximo"], v["ultimo"] = round(v["maximo"], 1), round(v["ultimo"], 1)
    return {"dias": parametros["dias"], "desde": desde[:10], "pasadas": contadas, "descartadas": descartadas,
            "sin_identificar": sin_identificar, "identificadas_delpro": int(por_delpro), "vacas_medidas": len(vacas),
            "a_revisar_total": len(a_revisar), "a_revisar": a_revisar[:MAX_LISTA]}
