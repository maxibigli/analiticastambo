# -*- coding: utf-8 -*-
"""Despachos de leche cargados por planilla o a mano, para el tambo que no tiene el caudalímetro o la usina conectados.

Dos partes, que se comparan entre sí:
  * `tambo`  lo que midió el tambo al cargar el camión. Su modelo lleva los títulos del Excel «Despachos de leche» de DelPro.
  * `usina`  lo que informó la usina de cada entrega.

Se guarda en `entregas_leche.db` (fuera de git, por tambo) y no en DelPro, que es de solo lectura y se pierde en cada restore.
Una fila no se borra: se anula, y se puede restaurar.

CUÁNDO DOS FILAS SON LA MISMA (`_clave`): con remito, el mismo día, remito y tanque; sin remito, la misma fecha, camión, tanque y
litros. Dos iguales sin remito en un archivo son dos despachos: se cuentan las repeticiones, así repetir el archivo no duplica.

El volumen tiene que venir en litros: del peso no se deduce."""
from __future__ import annotations

import collections
import contextlib
import datetime
import io
import os
import re
import sqlite3
import threading
import unicodedata

import cicla

_DIR = os.path.dirname(os.path.abspath(__file__))
RUTA_DB = os.path.join(_DIR, "entregas_leche.db")
_lock = threading.Lock()

PARTES = {"tambo": "Lo que midió el tambo", "usina": "Lo que informó la usina"}
MAX_BYTES = 5 * 1024 * 1024
MAX_FILAS = 5000
_FILAS_DE_TITULO = 15           # hasta dónde se buscan los títulos

TEXTOS = ("remito", "camion", "tanque", "usina")
# campo -> (mínimo, máximo) que se acepta: fuera de eso es un error de carga o de unidad, no una medición.
RANGOS = {"litros": (1, 100000), "peso": (1, 100000), "temperatura": (0, 45), "grasa": (1, 10), "proteina": (1, 8),
          "lactosa": (2, 8), "rcs": (0, 20000), "ufc": (0, 100000), "dcc": (0, 100), "urea": (0, 200), "acidez": (0, 100)}
NUMEROS = tuple(RANGOS)
CAMPOS = ("fecha",) + TEXTOS + NUMEROS
ROTULOS = {"fecha": "fecha", "remito": "remito", "camion": "camión", "tanque": "tanque", "usina": "usina", "litros": "litros",
           "peso": "peso", "temperatura": "temperatura", "grasa": "grasa", "proteina": "proteína", "lactosa": "lactosa",
           "rcs": "células somáticas", "ufc": "bacterias", "dcc": "DCC", "urea": "urea", "acidez": "acidez"}
_ENTEROS = ("litros", "peso", "rcs", "ufc")      # donde «23.500» son miles y no decimales

# Los títulos de cada modelo, en orden: (título, campo).
MODELOS = {
    "tambo": (("Número de Nota de abastecimiento", "remito"), ("Fecha de suministro", "fecha"),
              ("ID de camión cisterna de leche", "camion"), ("Tanque", "tanque"), ("Nombre de Industria láctea", "usina"),
              ("Volumen", "litros"), ("% de grasa", "grasa"), ("Temperatura de la leche", "temperatura"), ("Peso", "peso"),
              ("% de proteína", "proteina"), ("RCS", "rcs"), ("Recuento de bacteriología", "ufc"), ("DCC", "dcc"),
              ("Despacho de leche completado", "completado"), ("NUL (Urea en leche)", "urea"), ("Acidez", "acidez")),
    "usina": (("Fecha", "fecha"), ("Remito", "remito"), ("Usina", "usina"), ("Litros", "litros"), ("% de grasa", "grasa"),
              ("% de proteína", "proteina"), ("% de lactosa", "lactosa"), ("Células somáticas (miles/ml)", "rcs"),
              ("UFC (miles/ml)", "ufc"), ("Temperatura (°C)", "temperatura"), ("Urea", "urea"), ("Acidez", "acidez")),
}
_OTROS_TITULOS = {
    "fecha": ("fecha de entrega", "fecha entrega", "dia"), "remito": ("nro remito", "numero de remito", "n remito", "nota"),
    "litros": ("volumen litros", "lts", "cantidad de litros"), "grasa": ("grasa", "gb"), "proteina": ("proteina", "proteinas", "pb"),
    "lactosa": ("lactosa",), "rcs": ("celulas", "celulas somaticas", "ccs"),
    "ufc": ("ufc", "bacterias", "recuento bacteriano", "cbt"), "temperatura": ("temperatura", "temp"),
    "camion": ("camion",), "usina": ("industria", "industria lactea"),
}


class PlanillaError(ValueError):
    """Un problema con lo cargado, con un texto listo para mostrar."""


def _titulo(texto) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"\(.*?\)", " ", t).replace("u.f.c", "ufc")
    return " ".join(re.sub(r"[^a-z0-9%]+", " ", t).replace("%", "").split())


_CAMPO_DE = {_titulo(t): campo for modelo in MODELOS.values() for t, campo in modelo}
_CAMPO_DE.update({_titulo("de " + t): c for t, c in (("grasa", "grasa"), ("proteína", "proteina"), ("lactosa", "lactosa"))})
_CAMPO_DE.update({t: campo for campo, otros in _OTROS_TITULOS.items() for t in otros})


# --- Entender un valor --------------------------------------------------------------------------------------------------------

def _numero(valor, campo: str):
    if valor is None or isinstance(valor, bool) or str(valor).strip() in ("", "-", "—"):
        return None
    if isinstance(valor, (int, float)):
        n = float(valor)
    else:
        t = str(valor).strip().replace(" ", "").replace("%", "")
        if "," in t:
            t = t.replace(".", "").replace(",", ".")
        elif t.count(".") > 1 or (campo in _ENTEROS and re.fullmatch(r"\d{1,3}\.\d{3}", t)):
            t = t.replace(".", "")
        if not re.fullmatch(r"-?\d+(\.\d+)?", t):
            raise PlanillaError(f"{ROTULOS[campo]}: «{str(valor).strip()[:30]}» no es un número.")
        n = float(t)
    if n == 0 and campo != "litros":
        return None                     # DelPro y las usinas dejan en 0 lo que no se midió
    desde, hasta = RANGOS[campo]
    if not desde <= n <= hasta:
        raise PlanillaError(f"{ROTULOS[campo]}: {n:g} está fuera de lo posible (de {desde:g} a {hasta:g}).")
    return round(n, 3)


def _fecha(valor) -> str:
    """'AAAA-MM-DD' o 'AAAA-MM-DD HH:MM'. El día va antes que el mes: es como se escribe acá."""
    if valor is None or not str(valor).strip():
        raise PlanillaError("falta la fecha.")
    if isinstance(valor, datetime.datetime):
        d = valor
    elif isinstance(valor, datetime.date):
        d = datetime.datetime(valor.year, valor.month, valor.day)
    else:
        t = str(valor).strip().replace("T", " ")
        m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?:\s+(\d{1,2}):(\d{2})(?::\d{2})?)?", t)
        partes = (m[3], m[2], m[1], m[4], m[5]) if m else None
        if not m:
            m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2})(?::\d{2})?)?", t)
            partes = m.groups() if m else None
        try:
            d = datetime.datetime(*(int(x or 0) for x in partes))
        except (TypeError, ValueError):
            raise PlanillaError(f"la fecha «{t[:30]}» no se entiende (va como 28/12/2026 o 28/12/2026 06:30).") from None
    if d.year < 2000 or d.date() > datetime.date.today() + datetime.timedelta(days=1):
        raise PlanillaError(f"la fecha {d:%d/%m/%Y} no es posible.")
    return d.strftime("%Y-%m-%d %H:%M") if (d.hour or d.minute) else d.strftime("%Y-%m-%d")


def _texto(valor) -> str:
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)              # Excel guarda el remito 1234 como 1234.0
    return " ".join(str(valor if valor is not None else "").split())[:80]


def limpiar(datos: dict) -> dict:
    """Una fila con cada valor entendido. Lanza PlanillaError con todo lo que está mal junto."""
    fila, males = {}, []
    for campo in CAMPOS:
        try:
            fila[campo] = (_fecha(datos.get(campo)) if campo == "fecha" else
                           _texto(datos.get(campo)) if campo in TEXTOS else _numero(datos.get(campo), campo))
        except PlanillaError as exc:
            males.append(str(exc))
    if "litros" in fila and fila["litros"] is None:
        males.append("faltan los litros.")
    if males:
        texto = " ".join(m[0].upper() + m[1:] for m in males)
        raise PlanillaError(texto)
    return fila


# --- Leer un Excel --------------------------------------------------------------------------------------------------------------

def _hojas_xls(datos: bytes):
    import xlrd                          # adentro: sin esta librería se puede cargar igual un .xlsx o a mano
    libro = xlrd.open_workbook(file_contents=datos, on_demand=True)

    def valor(c):
        if c.ctype == xlrd.XL_CELL_DATE:
            return xlrd.xldate_as_datetime(c.value, libro.datemode)
        if c.ctype == xlrd.XL_CELL_BOOLEAN:
            return bool(c.value)
        return None if c.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR) else c.value

    for hoja in libro.sheets():
        yield ([valor(c) for c in hoja.row(i)] for i in range(hoja.nrows))


def _hojas_xlsx(datos: bytes):
    import openpyxl
    libro = openpyxl.load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
    for hoja in libro.worksheets:
        yield (list(f) for f in hoja.iter_rows(values_only=True, max_col=60))


def _filas_del_archivo(datos: bytes):
    """[(número de renglón en Excel, {campo: valor crudo})] de la primera hoja que tenga los títulos."""
    if datos[:4] == b"PK\x03\x04":
        hojas = _hojas_xlsx(datos)
    elif datos[:4] == b"\xd0\xcf\x11\xe0":
        hojas = _hojas_xls(datos)
    else:
        raise PlanillaError("El archivo no es un Excel (.xls o .xlsx).")
    for hoja in hojas:
        columnas, filas = None, []
        for nro, celdas in enumerate(hoja, start=1):
            if columnas is None:
                if nro > _FILAS_DE_TITULO:
                    break
                vistos = {}
                for i, c in enumerate(celdas):
                    campo = _CAMPO_DE.get(_titulo(c)) if isinstance(c, str) else None
                    if campo and campo not in vistos:
                        vistos[campo] = i
                if "fecha" in vistos and "litros" in vistos:
                    columnas = vistos
                continue
            crudo = {campo: celdas[i] if i < len(celdas) else None for campo, i in columnas.items()}
            if all(v is None or not str(v).strip() for v in crudo.values()):
                continue
            if len(filas) >= MAX_FILAS:
                raise PlanillaError(f"El archivo tiene más de {MAX_FILAS} filas: partilo en varios.")
            filas.append((nro, crudo))
        if columnas is not None:
            return filas
    raise PlanillaError("No se encontraron los títulos de las columnas. Hacen falta por lo menos la fecha y el volumen en litros, "
                        "con los títulos del modelo.")


_NO = {"no", "false", "falso", "0"}


def _clave(f: dict) -> tuple:
    if f["remito"]:
        return (f["fecha"][:10], f["remito"].lower(), f["tanque"].lower())
    return (f["fecha"], "", f["tanque"].lower(), f["camion"].lower(), f["litros"])


def _con_repeticion(filas):
    """A cada fila, su clave con el número de repetición: la 2.ª igual es otro despacho, no la misma."""
    cuantas = collections.Counter()
    for f in filas:
        clave = _clave(f)
        cuantas[clave] += 1
        yield (*clave, cuantas[clave]), f


def _comparar(con, tambo: str, parte: str, datos: bytes) -> dict:
    if len(datos) > MAX_BYTES:
        raise PlanillaError("El archivo pesa más de 5 MB.")
    try:
        crudas = _filas_del_archivo(datos)
    except PlanillaError:
        raise
    except ImportError:
        raise PlanillaError("Este servidor todavía no puede leer .xls: guardalo como .xlsx, o actualizá LactIA.") from None
    except Exception as exc:  # noqa: BLE001 - un archivo dañado rompe de cualquier manera
        raise PlanillaError(f"No se pudo leer el Excel ({type(exc).__name__}). Probá abrirlo y guardarlo de nuevo.") from exc
    buenas, errores, remitos = [], [], set()
    for nro, crudo in crudas:
        try:
            hecho = crudo.get("completado")
            if hecho is False or (hecho is not None and _titulo(_texto(hecho)) in _NO):
                raise PlanillaError("El despacho figura sin completar.")
            fila = limpiar(crudo)
            if fila["remito"]:
                if _clave(fila) in remitos:
                    raise PlanillaError(f"El remito {fila['remito']} está repetido en el archivo.")
                remitos.add(_clave(fila))
            buenas.append((nro, fila))
        except PlanillaError as exc:
            errores.append({"renglon": nro, "motivo": str(exc)})
    guardadas = dict(_con_repeticion([dict(r) for r in con.execute(
        "SELECT * FROM despacho WHERE tambo = ? AND parte = ? ORDER BY id", (tambo, parte))]))
    salida = {"nuevas": [], "cambian": [], "iguales": [], "anuladas": []}
    for (clave, fila), (nro, _f) in zip(_con_repeticion([f for _n, f in buenas]), buenas):
        fila = {**fila, "renglon": nro}
        antes = guardadas.get(clave)
        if antes is None:
            salida["nuevas"].append(fila)
        elif antes["anulado_en"]:
            salida["anuladas"].append(fila)
        else:
            # Lo que el archivo no trae no borra lo que ya estaba.
            distintos = [c for c in CAMPOS if fila[c] not in (None, "") and fila[c] != antes[c]]
            fila.update({"id": antes["id"], "cambios": [ROTULOS[c] for c in distintos]})
            for c in CAMPOS:
                fila[c] = antes[c] if fila[c] in (None, "") else fila[c]
            salida["cambian" if distintos else "iguales"].append(fila)
    return {**salida, "errores": errores}


# --- La base ----------------------------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def _abrir():
    con = sqlite3.connect(RUTA_DB, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.execute(f"""CREATE TABLE IF NOT EXISTS despacho (
            id INTEGER PRIMARY KEY AUTOINCREMENT, tambo TEXT NOT NULL, parte TEXT NOT NULL, fecha TEXT NOT NULL,
            {', '.join(f'{c} TEXT NOT NULL' for c in TEXTOS)}, {', '.join(f'{c} REAL' for c in NUMEROS)},
            origen TEXT NOT NULL, usuario TEXT NOT NULL, creado_en TEXT NOT NULL,
            modificado_en TEXT, modificado_por TEXT, anulado_en TEXT, anulado_por TEXT)""")
        con.execute("CREATE INDEX IF NOT EXISTS ix_despacho ON despacho(tambo, parte, fecha)")
        with con:                        # todo o nada
            yield con
    finally:
        con.close()


def _ahora() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _parte(parte: str) -> str:
    if parte not in PARTES:
        raise PlanillaError("Esa parte no existe.")
    return parte


def _insertar(con, tambo, parte, fila, origen, usuario) -> int:
    cols = CAMPOS + ("tambo", "parte", "origen", "usuario", "creado_en")
    valores = [fila[c] for c in CAMPOS] + [tambo, parte, origen, usuario, _ahora()]
    return con.execute(f"INSERT INTO despacho ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", valores).lastrowid


def _cambiar(con, tambo, nro, fila, usuario) -> int:
    return con.execute(f"UPDATE despacho SET {', '.join(f'{c} = ?' for c in CAMPOS)}, modificado_en = ?, modificado_por = ? "
                       "WHERE id = ? AND tambo = ? AND anulado_en IS NULL",
                       [fila[c] for c in CAMPOS] + [_ahora(), usuario, nro, tambo]).rowcount


def excel(tambo: str, parte: str, datos: bytes, usuario: str, confirmar: bool = False) -> dict:
    """Qué haría ese Excel con lo ya cargado y, con `confirmar`, además lo hace."""
    with _lock, _abrir() as con:
        r = _comparar(con, tambo, _parte(parte), datos)
        if confirmar:
            for fila in r["nuevas"]:
                _insertar(con, tambo, parte, fila, "excel", usuario)
            for fila in r["cambian"]:
                _cambiar(con, tambo, fila["id"], fila, usuario)
        return {**r, "guardado": bool(confirmar)}


def guardar(tambo: str, parte: str, datos: dict, usuario: str) -> int:
    """Una fila cargada a mano, o la corrección de una (`id`). Devuelve su número."""
    fila, nro = limpiar(datos), datos.get("id")
    if nro is not None and (isinstance(nro, bool) or not isinstance(nro, int) or not 0 < nro < 2 ** 63):
        raise PlanillaError("Esa fila no existe.")
    with _lock, _abrir() as con:
        if fila["remito"]:
            for r in con.execute("SELECT * FROM despacho WHERE tambo = ? AND parte = ? AND anulado_en IS NULL AND id IS NOT ? "
                                 "AND substr(fecha, 1, 10) = ?", (tambo, _parte(parte), nro, fila["fecha"][:10])):
                if _clave(dict(r)) == _clave(fila):
                    raise PlanillaError(f"El remito {fila['remito']} de ese día ya está cargado.")
        if nro is None:
            return _insertar(con, tambo, _parte(parte), fila, "mano", usuario)
        if not _cambiar(con, tambo, nro, fila, usuario):
            raise PlanillaError("Esa fila ya no está, o está anulada.")
        return nro


def anular(tambo: str, nro, usuario: str, volver: bool = False) -> None:
    """Saca una fila de todas las cuentas, o la vuelve a poner (`volver`)."""
    if isinstance(nro, bool) or not isinstance(nro, int) or not 0 < nro < 2 ** 63:
        raise PlanillaError("Esa fila no existe.")
    with _lock, _abrir() as con:
        if volver:
            r = con.execute("SELECT * FROM despacho WHERE id = ? AND tambo = ?", (nro, tambo)).fetchone()
            if r and r["remito"] and any(_clave(dict(o)) == _clave(dict(r)) for o in con.execute(
                    "SELECT * FROM despacho WHERE tambo = ? AND parte = ? AND anulado_en IS NULL AND id <> ?",
                    (tambo, r["parte"], nro))):
                raise PlanillaError(f"El remito {r['remito']} de ese día ya está cargado en otra fila.")
        hecho = con.execute("UPDATE despacho SET anulado_en = ?, anulado_por = ? WHERE id = ? AND tambo = ?",
                            (None if volver else _ahora(), None if volver else usuario, nro, tambo)).rowcount
    if not hecho:
        raise PlanillaError("Esa fila no existe.")


def listar(tambo: str, parte: str, desde: datetime.date = None, hasta: datetime.date = None, anuladas: bool = False) -> list:
    """Las filas de esos días (incluidos), por fecha. Sin las anuladas, salvo que se pidan."""
    sql, args = "SELECT * FROM despacho WHERE tambo = ? AND parte = ?", [tambo, _parte(parte)]
    if desde:
        sql, args = sql + " AND fecha >= ?", args + [desde.isoformat()]
    if hasta:
        sql, args = sql + " AND fecha < ?", args + [(hasta + datetime.timedelta(days=1)).isoformat()]
    if not anuladas:
        sql += " AND anulado_en IS NULL"
    if not os.path.exists(RUTA_DB):
        return []
    with _abrir() as con:
        return [{k: r[k] for k in r.keys() if k != "tambo"} for r in con.execute(sql + " ORDER BY fecha, id", args)]


def ultima_fecha(tambo: str, parte: str):
    if not os.path.exists(RUTA_DB):
        return None
    with _abrir() as con:
        r = con.execute("SELECT MAX(fecha) FROM despacho WHERE tambo = ? AND parte = ? AND anulado_en IS NULL", (tambo, parte)).fetchone()
    return r[0][:10] if r[0] else None


def modelo(parte: str) -> bytes:
    """El Excel vacío para completar, con los títulos que se reconocen al subirlo."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Despachos" if _parte(parte) == "tambo" else "Usina"
    for i, (titulo, campo) in enumerate(MODELOS[parte], start=1):
        c = hoja.cell(1, i, titulo)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0B4F8A")
        letra = c.column_letter
        hoja.column_dimensions[letra].width = max(12, len(titulo) + 2)
        if campo == "fecha":
            hoja.column_dimensions[letra].number_format = "dd/mm/yyyy hh:mm"
            for n in range(2, 202):
                hoja.cell(n, i).number_format = "dd/mm/yyyy hh:mm"
    hoja.freeze_panes = "A2"
    ayuda = libro.create_sheet("Cómo se completa")
    for renglon in ("Una fila por despacho. Lo obligatorio es la fecha y los litros; lo demás se deja vacío si no se sabe.",
                    "El volumen va en litros, no en kilos.", "La fecha va como 28/12/2026, o 28/12/2026 06:30 con la hora.",
                    "Las células y las bacterias van en miles por ml: 250.000 se escribe 250.",
                    "No cambies los títulos de la primera fila. El orden de las columnas no importa."):
        ayuda.append([renglon])
    ayuda.column_dimensions["A"].width = 100
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


# --- Con la forma que usa el resto de LactIA ------------------------------------------------------------------------------------

def _fecha_ar(f: str) -> str:
    return f"{f[8:10]}/{f[5:7]}/{f[:4]}{f[10:]}"


def cargas(tambo: str, desde: datetime.date, hasta: datetime.date) -> list:
    """Lo que midió el tambo, con las claves de `despachos_delpro.carga_desde_fila`."""
    salida = []
    for f in listar(tambo, "tambo", desde, hasta):
        usina, temp = f["usina"], f["temperatura"]
        salida.append({
            "turno": "", "carga": f["remito"], "fecha": _fecha_ar(f["fecha"]), "cliente": usina, "equipo": f["tanque"],
            "remito": f["remito"], "nro_cliente": usina or "?", "destino": _titulo(usina).replace(" ", "_") or "sin_usina",
            "destino_label": usina or "Sin usina", "es_venta": True, "lts_cicla": f["litros"], "lts_declarados": None,
            "diferencia": None, "diferencia_pct": None, "temperatura": temp, "ph": None, "alerta_diferencia": False,
            "alerta_temp": temp is not None and temp > cicla.UMBRAL_TEMP_C, "tanque": f["tanque"], "camion": f["camion"],
            "calidad": {"grasa": f["grasa"], "proteina": f["proteina"], "rcs": f["rcs"], "dcc": f["dcc"], "cbt": f["ufc"],
                        "mun": f["urea"], "acidez": f["acidez"], "sangre": None, "inhibidores": None}})
    return salida


def entregas(tambo: str, desde: datetime.date = None, hasta: datetime.date = None) -> list:
    """Lo que informó la usina, con las claves de `laserenisima._leer_periodo`."""
    return [{"fecha": _fecha_ar(f["fecha"][:10]), "fecha_entrega": _fecha_ar(f["fecha"][:10]) + (f["fecha"][10:] or " 00:00"),
             "estado_sanitario": "", "litros": f["litros"], "grasa": f["grasa"], "proteinas": f["proteina"], "s_utiles": None,
             "criosc": None, "celulas": f["rcs"], "ufc": f["ufc"], "temperatura": f["temperatura"], "lactosa": f["lactosa"]}
            for f in listar(tambo, "usina", desde, hasta)]
