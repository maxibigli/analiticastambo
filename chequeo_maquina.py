# -*- coding: utf-8 -*-
"""Los chequeos de la máquina de ordeñar hechos con el VPR: se guardan con su archivo original y se miran en el tiempo.

`vpr.py` lee el archivo y hace las cuentas; acá se guarda, por tambo, en `chequeos.db` (fuera de git: DelPro es de solo lectura).
  * Queda el .xml original comprimido. Los números salen de él: si cambia `vpr.VERSION` se vuelven a calcular al abrir.
  * **Una sesión del VPR es un solo chequeo** (`sesion`). Subir el mismo archivo no duplica; uno de la misma sesión con más mediciones
    la completa; uno con menos se rechaza.
  * Lo que corrige una persona (RP, si se usa en los promedios, una nota) va aparte y no toca el archivo.
  * Un chequeo se anula (y se puede restaurar) o, si se cargó por error, se elimina: escribiendo el nombre del tambo. Queda anotado en
    `eliminado` qué se sacó, quién y cuándo, sin las mediciones.
  * El cruce con DelPro (`probar_cruce_vpr.cruzar`) busca el ordeño de cada vaca por RP y hora y guarda lo encontrado, así el histórico
    no depende de que esos ordeños sigan en la base. Cambiar un RP lo tira.
  * `analisis` es lo que se cruzó con todos los ordeños de las dos semanas de antes y de después (`chequeo_cruce.py`)."""
from __future__ import annotations

import contextlib
import datetime as dt
import gzip
import hashlib
import json
import os
import sqlite3
import statistics
import threading

import probar_cruce_vpr as cruce_vpr
import rutina_chequeo
import vpr

RUTA_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chequeos.db")
_lock = threading.Lock()
DEL_ORDENO = ("kg", "pico", "f15", "f30", "f60", "f120", "retiro", "deslizamientos", "patadas", "recolocaciones")


class ChequeoError(ValueError):
    """Algo que se puede corregir desde la pantalla. El texto se muestra tal cual."""


class OtroTambo(ChequeoError):
    """El archivo dice otro tambo: se pregunta antes de guardar."""


class FaltanUnidades(ChequeoError):
    """El archivo no dice cuántas bajadas tiene el equipo: se pregunta."""


@contextlib.contextmanager
def _con():
    con = sqlite3.connect(RUTA_DB, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS chequeo (
            id INTEGER PRIMARY KEY AUTOINCREMENT, tambo TEXT NOT NULL, sesion TEXT NOT NULL, huella TEXT NOT NULL, dia TEXT NOT NULL,
            archivo TEXT NOT NULL, xml BLOB NOT NULL, version INTEGER NOT NULL, calculo BLOB NOT NULL, resumen TEXT NOT NULL,
            cambios TEXT NOT NULL DEFAULT '{}', nota TEXT NOT NULL DEFAULT '', cruce TEXT,
            subido_en TEXT NOT NULL, subido_por TEXT NOT NULL, anulado_en TEXT, anulado_por TEXT, UNIQUE (tambo, sesion))""")
        con.execute("""CREATE TABLE IF NOT EXISTS estatico (
            id INTEGER PRIMARY KEY AUTOINCREMENT, tambo TEXT NOT NULL, dia TEXT NOT NULL, datos TEXT NOT NULL, nota TEXT NOT NULL DEFAULT '',
            cargado_en TEXT NOT NULL, cargado_por TEXT NOT NULL, anulado_en TEXT)""")          # ver estatico.py
        con.execute("""CREATE TABLE IF NOT EXISTS eliminado (
            id INTEGER PRIMARY KEY AUTOINCREMENT, tambo TEXT NOT NULL, que TEXT NOT NULL, dia TEXT NOT NULL, archivo TEXT NOT NULL,
            cargado_en TEXT NOT NULL, cargado_por TEXT NOT NULL, eliminado_en TEXT NOT NULL, eliminado_por TEXT NOT NULL)""")
        for c in {"analisis", "trabajo", "rutina"} - {c[1] for c in con.execute("PRAGMA table_info(chequeo)")}:      # las bases de antes
            con.execute(f"ALTER TABLE chequeo ADD COLUMN {c} TEXT")
        with con:
            yield con
    finally:
        con.close()


def _ahora() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _comprimir(x) -> bytes:
    return gzip.compress(json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode())


def _nominal(info: dict):
    try:
        v = float(str(info.get("nominal")).replace(",", "."))
    except ValueError:
        return None
    return v if 20 <= v <= 70 else None


def _calcular(datos: bytes) -> dict:
    d = vpr.leer(datos)
    for m in d["mediciones"]:
        m["a"] = vpr.analizar(m)
    return d


def _con_cambios(calculo: dict, cambios: dict) -> list:
    """Las mediciones con lo que corrigió una persona. `usa`: si entra en los promedios; una que no sirve no se puede forzar."""
    salida = []
    for m in calculo["mediciones"]:
        c = cambios.get(str(m["n"]), {})
        salida.append({**m, "rp": c.get("rp", m["rp"]), "rp_archivo": m["rp"], "sirve": vpr.sirve(m["a"]),
                       "usa": vpr.sirve(m["a"]) and c.get("usa", True)})
    return salida


def _resumen(calculo: dict, cambios: dict) -> dict:
    return vpr.resumir([m for m in _con_cambios(calculo, cambios) if m["usa"]], _nominal(calculo["info"]))


def _dia(calculo: dict) -> str:
    horas = [m["hora"] for m in calculo["mediciones"] if m["hora"]]
    dia = calculo["info"]["fecha"] or (min(horas)[:10] if horas else "")
    if not dia:
        raise ChequeoError("El archivo no dice de qué día es.")
    return dia


def guardar(tambo: str, nombre_tambo: str, archivo: str, datos: bytes, usuario: str, igual: bool = False, revisar=None) -> dict:
    """{'id', 'que'}: «nuevo», «completado» (misma sesión con más mediciones) o «repetido». `revisar(info)` puede rechazar el archivo."""
    calculo = _calcular(datos)
    if revisar:
        revisar(calculo["info"])
    suyo, este = cruce_vpr._llano(calculo["info"]["tambo"]), cruce_vpr._llano(nombre_tambo)
    if suyo and not igual and suyo not in este and este not in suyo:
        raise OtroTambo(f"El archivo dice que es de «{calculo['info']['tambo']}» y estás en «{nombre_tambo}».")
    huella, dia = hashlib.sha256(datos).hexdigest(), _dia(calculo)
    sesion = calculo["sesion"] or huella
    nuevo = {"huella": huella, "dia": dia, "archivo": os.path.basename(str(archivo or "").replace("\\", "/"))[:150], "xml": gzip.compress(datos),
             "version": vpr.VERSION, "calculo": _comprimir(calculo)}
    with _lock, _con() as con:
        ya = con.execute("SELECT * FROM chequeo WHERE tambo = ? AND sesion = ?", (tambo, sesion)).fetchone()
        if ya is None:
            campos = {**nuevo, "tambo": tambo, "sesion": sesion, "resumen": json.dumps(_resumen(calculo, {})), "subido_en": _ahora(),
                      "subido_por": usuario}
            return {"id": con.execute(f"INSERT INTO chequeo ({', '.join(campos)}) VALUES ({', '.join('?' * len(campos))})",
                                      tuple(campos.values())).lastrowid, "que": "nuevo"}
        que = "repetido"
        if ya["huella"] != huella:
            antes = json.loads(gzip.decompress(ya["calculo"]))["mediciones"]
            # Los cambios a mano van por número de medición: solo se completa si las de antes siguen siendo las mismas.
            if [m["hora"] for m in calculo["mediciones"][:len(antes)]] != [m["hora"] for m in antes]:
                raise ChequeoError("Ya está guardado otro archivo de esa misma sesión del VPR, con mediciones que en este faltan. Se deja el que estaba.")
            campos = {**nuevo, "resumen": json.dumps(_resumen(calculo, json.loads(ya["cambios"]))), "cruce": None, "analisis": None}
            con.execute(f"UPDATE chequeo SET {', '.join(f'{k} = ?' for k in campos)} WHERE id = ?", (*campos.values(), ya["id"]))
            que = "completado"
        con.execute("UPDATE chequeo SET anulado_en = NULL, anulado_por = NULL WHERE id = ?", (ya["id"],))
        return {"id": ya["id"], "que": que}


def _fila(con, tambo: str, id_) -> sqlite3.Row:
    fila = con.execute("SELECT * FROM chequeo WHERE id = ? AND tambo = ?", (id_, tambo)).fetchone()
    if fila is None:
        raise LookupError("No existe ese chequeo.")
    return fila


def _al_dia(con, fila) -> tuple:
    """(cálculo, resumen) de un chequeo; si las cuentas cambiaron desde que se guardó, se rehacen desde el archivo."""
    if fila["version"] == vpr.VERSION:
        return json.loads(gzip.decompress(fila["calculo"])), json.loads(fila["resumen"])
    calculo = _calcular(gzip.decompress(fila["xml"]))
    resumen = _resumen(calculo, json.loads(fila["cambios"]))
    con.execute("UPDATE chequeo SET version = ?, calculo = ?, resumen = ? WHERE id = ?",
                (vpr.VERSION, _comprimir(calculo), json.dumps(resumen), fila["id"]))
    return calculo, resumen


def listar(tambo: str) -> list:
    """El histórico, del más nuevo al más viejo, con los anulados."""
    with _con() as con:
        filas = con.execute("SELECT * FROM chequeo WHERE tambo = ? ORDER BY dia DESC, id DESC", (tambo,)).fetchall()
        return [{**{k: f[k] for k in ("id", "dia", "nota", "subido_en", "subido_por", "anulado_en", "anulado_por")},
                 "resumen": _al_dia(con, f)[1] if f["version"] != vpr.VERSION else json.loads(f["resumen"])} for f in filas]


def dias(tambo: str) -> list:
    """Los días de chequeo y los del trabajo que se hizo después, para marcarlos en otros gráficos. Sin los anulados."""
    with _con() as con:
        filas = con.execute("SELECT dia, trabajo FROM chequeo WHERE tambo = ? AND anulado_en IS NULL", (tambo,)).fetchall()
        estaticos = con.execute("SELECT dia FROM estatico WHERE tambo = ? AND anulado_en IS NULL", (tambo,)).fetchall()
    marcas = {(f["dia"], "Estático") for f in estaticos} | {(f["dia"], "Chequeo") for f in filas} | {(json.loads(f["trabajo"])["fecha"], "Trabajo") for f in filas if f["trabajo"]}
    return [{"dia": dia, "que": que} for dia, que in sorted(marcas)]


DEL_CRUCE = ("kg", "pico", "medio")        # lo que de cada vaca medida sale de DelPro


def _tabla(mediciones: list) -> dict:
    """{medida: {media, desvio, n}} de las vacas que cuentan: lo del VPR y lo que dio DelPro. El desvío es el de la muestra, desde dos."""
    usadas, res = [m for m in mediciones if m["usa"]], {}
    for k in ("duracion", "estimulo", "bimodal", "vacio", "final", "sobreordeno", *DEL_CRUCE):
        # `pico` también está en la curva: ahí es un segundo, no un flujo.
        vs = [x for x in ((m["delpro"] or {} if k in DEL_CRUCE else m["a"]).get(k) for m in usadas) if x is not None]
        if vs:
            res[k] = {"media": round(statistics.fmean(vs), 2), "desvio": round(statistics.stdev(vs), 2) if len(vs) > 1 else None, "n": len(vs)}
    return res


def _mediciones(calculo: dict, fila) -> list:
    """Cada medición con lo corregido a mano, su estado y el ordeño que se le encontró en DelPro."""
    cruce, mediciones = json.loads(fila["cruce"]) if fila["cruce"] else None, []
    for m in _con_cambios(calculo, json.loads(fila["cambios"])):
        m["estados"] = {k: vpr.estado(k, m["a"].get(k)) for k in vpr._ESTADO}
        m["estado"] = vpr.peor(list(m["estados"].values())) if m["sirve"] else None
        m["delpro"] = (cruce or {}).get("mediciones", {}).get(str(m["n"]))
        if m["delpro"] and m["delpro"].get("kg") is not None and m["a"].get("duracion"):          # como en el ensayo DDA: la leche sobre los minutos puesta
            m["delpro"]["medio"] = round(m["delpro"]["kg"] / (m["a"]["duracion"] / 60), 2)
        mediciones.append(m)
    return mediciones


def evolucion(tambo: str) -> list:
    """Los chequeos sin anular, del más viejo al más nuevo, con cada medida resumida y el valor de cada vaca que cuenta.

    `error` es el error estándar del promedio (con dos vacas o más): sirve para no tomar por un cambio de la máquina lo que puede ser solo
    que se midieron otras vacas. La duración va en minutos."""
    res = []
    with _con() as con:
        for fila in con.execute("SELECT * FROM chequeo WHERE tambo = ? AND anulado_en IS NULL ORDER BY dia, id", (tambo,)).fetchall():
            calculo, resumen = _al_dia(con, fila)
            usadas, medidas = [m for m in _mediciones(calculo, fila) if m["usa"]], {}
            for k in (*vpr.MEDIDAS, "linea", *DEL_CRUCE):
                por = 60 if k == "duracion" else 1
                vs = [(m["rp"], x / por) for m in usadas if (x := (m["delpro"] or {} if k in DEL_CRUCE else m["a"]).get(k)) is not None]
                if vs:
                    media = statistics.fmean(v for _, v in vs)
                    estados = [vpr.estado(k, v) for _, v in vs]
                    medidas[k] = {"media": round(media, 4), "n": len(vs), "estado": vpr.estado(k, media), "fuera": sum(e != "ok" for e in estados) if estados[0] else None,
                                  "error": round(statistics.stdev(v for _, v in vs) / len(vs) ** .5, 4) if len(vs) > 1 else None,
                                  "vacas": [{"rp": rp, "v": round(v, 2)} for rp, v in vs]}
            res.append({"id": fila["id"], "dia": fila["dia"], "nota": fila["nota"], "vacas": resumen["vacas"], "estado": resumen["estado"], "estados": resumen["estados"],
                        "trabajo": json.loads(fila["trabajo"]) if fila["trabajo"] else None, "medidas": medidas})
    return res


def ver(tambo: str, id_) -> dict:
    with _con() as con:
        fila = _fila(con, tambo, id_)
        calculo, resumen = _al_dia(con, fila)
        antes = con.execute("SELECT id, dia, resumen FROM chequeo WHERE tambo = ? AND anulado_en IS NULL AND (dia, id) < (?, ?) "
                            "ORDER BY dia DESC, id DESC LIMIT 1", (tambo, fila["dia"], fila["id"])).fetchone()
    cruce = json.loads(fila["cruce"]) if fila["cruce"] else None
    mediciones = _mediciones(calculo, fila)
    return {**{k: fila[k] for k in ("id", "dia", "archivo", "nota", "subido_en", "subido_por", "anulado_en", "anulado_por")},
            "info": calculo["info"], "avisos": calculo["avisos"], "mediciones": mediciones, "resumen": resumen, "tabla": _tabla(mediciones), "limites": vpr.LIM,
            "rutina": json.loads(fila["rutina"]) if fila["rutina"] else None,
            "analisis": json.loads(fila["analisis"]) if fila["analisis"] else None, "trabajo": json.loads(fila["trabajo"]) if fila["trabajo"] else None,
            "cruce": {k: v for k, v in cruce.items() if k != "mediciones"} if cruce else None,
            "anterior": {"id": antes["id"], "dia": antes["dia"], "promedios": json.loads(antes["resumen"])["promedios"]} if antes else None}


def original(tambo: str, id_) -> tuple:
    with _con() as con:
        fila = _fila(con, tambo, id_)
        return fila["archivo"] or "chequeo.xml", gzip.decompress(fila["xml"])


def corregir(tambo: str, id_, n, rp=None, usa=None) -> None:
    """El RP de una medición (vacío = sin RP) y si entra en los promedios."""
    with _lock, _con() as con:
        fila = _fila(con, tambo, id_)
        calculo, _ = _al_dia(con, fila)
        m = next((m for m in calculo["mediciones"] if m["n"] == n and not isinstance(n, bool)), None)
        if m is None:
            raise ChequeoError("No existe esa medición.")
        cambios = json.loads(fila["cambios"])
        c, cruce, analisis = cambios.setdefault(str(n), {}), fila["cruce"], fila["analisis"]
        if rp is not None:
            rp = str(rp).strip()
            if rp and cruce_vpr._rp(rp) is None:
                raise ChequeoError("El RP tiene que ser un número.")
            if rp != c.get("rp", m["rp"]):
                cruce = analisis = None
            c["rp"] = rp
        if usa is not None:
            if usa is not True and usa is not False:
                raise ChequeoError("Dato inválido.")
            if usa and not vpr.sirve(m["a"]):
                raise ChequeoError("Esa medición no sirve para los promedios.")
            c["usa"], analisis = usa, None
        con.execute("UPDATE chequeo SET cambios = ?, resumen = ?, cruce = ?, analisis = ? WHERE id = ?",
                    (json.dumps(cambios, ensure_ascii=False), json.dumps(_resumen(calculo, cambios)), cruce, analisis, fila["id"]))


def anotar(tambo: str, id_, nota) -> None:
    with _lock, _con() as con:
        con.execute("UPDATE chequeo SET nota = ? WHERE id = ?", (str(nota or "").strip()[:4000], _fila(con, tambo, id_)["id"]))


def responder(tambo: str, id_, rutina) -> None:
    """Las respuestas de rutina, el ajuste de los extractores, las recomendaciones y el próximo control."""
    with _lock, _con() as con:
        con.execute("UPDATE chequeo SET rutina = ? WHERE id = ?", (json.dumps(rutina_chequeo.limpiar(rutina), ensure_ascii=False), _fila(con, tambo, id_)["id"]))


def trabajar(tambo: str, id_, fecha, unidades, que) -> None:
    """Lo que se hizo después del chequeo: qué día, en qué unidades y qué. Sin fecha se borra. La comparación se vuelve a hacer."""
    with _lock, _con() as con:
        fila, trabajo = _fila(con, tambo, id_), None
        if fecha:
            try:
                f, dia = dt.date.fromisoformat(str(fecha)), dt.date.fromisoformat(fila["dia"])
            except ValueError:
                raise ChequeoError("La fecha del trabajo no es válida.") from None
            if not 0 <= (f - dia).days <= 28:
                raise ChequeoError("El trabajo tiene que ser del día del chequeo o de las cuatro semanas siguientes.")
            if not isinstance(unidades, list) or not unidades or len(unidades) > 200 or any(type(u) is not int or not 1 <= u <= 200 for u in unidades):
                raise ChequeoError("Decí en qué unidades se trabajó, separadas por comas.")
            trabajo = json.dumps({"fecha": f.isoformat(), "unidades": sorted(set(unidades)), "que": str(que or "").strip()[:300]}, ensure_ascii=False)
        con.execute("UPDATE chequeo SET trabajo = ?, analisis = NULL WHERE id = ?", (trabajo, fila["id"]))


def anular(tambo: str, id_, usuario: str, volver: bool = False) -> None:
    with _lock, _con() as con:
        con.execute("UPDATE chequeo SET anulado_en = ?, anulado_por = ? WHERE id = ?",
                    (None if volver else _ahora(), None if volver else usuario, _fila(con, tambo, id_)["id"]))


def mismo_tambo(escrito, nombre_tambo: str) -> None:
    """Que se haya escrito el nombre del tambo. Lo que va entre paréntesis en el nombre se puede omitir."""
    valen = {cruce_vpr._llano(nombre_tambo), cruce_vpr._llano(nombre_tambo.split("(")[0])} - {""}
    if cruce_vpr._llano(escrito or "") not in valen:
        raise ChequeoError(f"Para confirmar hay que escribir el nombre del tambo: {nombre_tambo}.")


def mismas_bajadas(del_chequeo, del_tambo: list) -> None:
    """`del_tambo`: las cantidades que valen (unidades y, si dos puestos comparten una, también los puestos). Vacía: no se sabe."""
    if del_chequeo is None:
        raise FaltanUnidades("El chequeo no dice cuántas bajadas tiene el equipo.")
    if del_tambo and del_chequeo not in del_tambo:
        raise ChequeoError(f"El chequeo es de un equipo de {del_chequeo:g} bajadas y este tambo tiene {' o '.join(map(str, del_tambo))}. Parece de otro tambo. "
                           "Si es de este, corregí la cantidad en el chequeo o los puestos por lado en Configuración, Sala de ordeño.")


def eliminar(tambo: str, id_, usuario: str, tabla: str = "chequeo") -> None:
    """Lo saca para siempre. `tabla`: «chequeo» (el del VPR, con su archivo) o «estatico»."""
    if tabla not in ("chequeo", "estatico"):
        raise ValueError(tabla)
    with _lock, _con() as con:
        fila = con.execute(f"SELECT * FROM {tabla} WHERE id = ? AND tambo = ?", (id_, tambo)).fetchone()
        if fila is None:
            raise LookupError("No existe ese chequeo.")
        vpr_ = tabla == "chequeo"
        con.execute("INSERT INTO eliminado (tambo, que, dia, archivo, cargado_en, cargado_por, eliminado_en, eliminado_por) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (tambo, tabla, fila["dia"], fila["archivo"] if vpr_ else "", fila["subido_en" if vpr_ else "cargado_en"], fila["subido_por" if vpr_ else "cargado_por"], _ahora(), usuario))
        con.execute(f"DELETE FROM {tabla} WHERE id = ?", (id_,))


def _que_paso(res: dict, ultimo, mediciones: list) -> str:
    """Cómo salió el cruce: «base» (no llega a ese día), «sin_ordenos», «dudoso», «parcial» o «bien»."""
    horas = [m["saca"] for m in mediciones if m["saca"]]
    if ultimo and horas and ultimo < max(horas) - dt.timedelta(hours=cruce_vpr.BUSCAR_H):
        return "base"
    if res["reloj"]["segundos"] is None:
        return "sin_ordenos"
    return "bien" if res["sirve"] else "parcial" if res["seguro"] else "dudoso"


def cruzar(tambo: str, id_, unidad_de) -> None:
    """Busca los ordeños en DelPro y guarda lo encontrado. `unidad_de(puesto)`: qué unidad atiende ese puesto."""
    with _con() as con:
        fila = _fila(con, tambo, id_)
        calculo, _ = _al_dia(con, fila)
    mediciones = cruce_vpr.para_cruzar(_con_cambios(calculo, json.loads(fila["cambios"])))
    if not any(m["pone"] for m in mediciones):
        raise ChequeoError("No hay ninguna medición con la unidad puesta.")
    ordenos, ultimo = cruce_vpr.traer(tambo, mediciones)
    res = cruce_vpr.cruzar(mediciones, ordenos)

    def suyo(o):
        return {"puesto": o["puesto"], "unidad": unidad_de(o["puesto"]) if o["puesto"] else None, "inicio": o["inicio"].isoformat(timespec="seconds"),
                **{k: None if o[k] is None else float(o[k]) for k in DEL_ORDENO}}
    guardar_ = {"que": _que_paso(res, ultimo, mediciones), "halladas": res["halladas"], "con_rp": res["con_rp"],
                "base_hasta": ultimo.isoformat(timespec="minutes") if ultimo else None, "en": _ahora(),
                "mediciones": {str(f["m"]["n"]): {**(suyo(f["ordeno"]) if f["ordeno"] else {}), "nota": f["nota"],
                                                  "posibles": [{"rp": o["rp"], "puesto": o["puesto"]} for o in f["posibles"][:4] if o["rp"]]}
                               for f in res["filas"]}}
    with _lock, _con() as con:        # si mientras tanto cambió un RP o el archivo, este cruce ya no vale
        con.execute("UPDATE chequeo SET cruce = ? WHERE id = ? AND cambios = ? AND huella = ?",
                    (json.dumps(guardar_, ensure_ascii=False), fila["id"], fila["cambios"], fila["huella"]))


def analizar(tambo: str, id_, hacer) -> None:
    """Guarda `hacer(chequeo, base_hasta)`, el cruce con todos los ordeños. Sin los ordeños de ese día en la base no hay con qué."""
    with _con() as con:
        fila = _fila(con, tambo, id_)
    d = ver(tambo, id_)
    if not d["cruce"] or d["cruce"]["que"] == "base" or not d["cruce"]["base_hasta"]:
        return
    analisis = {**hacer(d, dt.datetime.fromisoformat(d["cruce"]["base_hasta"])), "en": _ahora()}
    with _lock, _con() as con:
        con.execute("UPDATE chequeo SET analisis = ? WHERE id = ? AND cambios = ? AND huella = ? AND trabajo IS ?",
                    (json.dumps(analisis, ensure_ascii=False), fila["id"], fila["cambios"], fila["huella"], fila["trabajo"]))
