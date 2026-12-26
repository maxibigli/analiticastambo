# -*- coding: utf-8 -*-
"""Copia en disco de lo que LactIA ya calculó, para que un reinicio no arranque de cero (`cache_consultas.db`, fuera de git).

Solo guarda y devuelve; qué se guarda y con qué huella lo decide `app`. La huella dice con qué código y contra qué base se
calculó: si algo de eso cambió, lo guardado no sirve y se borra. Si el archivo no se puede usar, LactIA anda igual que antes."""
import json
import os
import sqlite3
import time
import zlib

RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache_consultas.db")
VIDA_S = 24 * 3600                 # lo de hace más de un día no se muestra ni un rato
MAX_BYTES = 8_000_000              # por dato, sin comprimir


_TABLA = "CREATE TABLE IF NOT EXISTS guardado (clave TEXT PRIMARY KEY, cuando REAL, huella TEXT, valor BLOB)"


def _abrir(ruta):
    con = sqlite3.connect(ruta, timeout=5)
    try:
        con.execute(_TABLA)
        return con
    except sqlite3.OperationalError:          # ocupado o sin permiso: no está dañado
        con.close()
        raise
    except sqlite3.DatabaseError:             # dañado: es una copia que se vuelve a armar sola
        con.close()
    os.remove(ruta)
    con = sqlite3.connect(ruta, timeout=5)
    con.execute(_TABLA)
    return con


def leer(huella_de, ruta: str = None) -> dict:
    """{clave: (cuándo se calculó, valor)} de lo que sigue sirviendo; lo demás se borra. `huella_de(clave)` = la de ahora."""
    ahora, sirven, sobran = time.time(), {}, []
    con = _abrir(ruta or RUTA)
    try:
        for clave, cuando, huella, valor in con.execute("SELECT clave, cuando, huella, valor FROM guardado"):
            if not 0 <= ahora - cuando < VIDA_S or huella != huella_de(clave):
                sobran.append((clave,))
                continue
            try:
                sirven[clave] = (cuando, json.loads(zlib.decompress(valor)))
            except (ValueError, zlib.error):
                sobran.append((clave,))
        with con:
            con.executemany("DELETE FROM guardado WHERE clave = ?", sobran)
    finally:
        con.close()
    return sirven


def guardar(datos: dict, ruta: str = None) -> set:
    """Guarda `{clave: (cuándo, huella, valor)}` y devuelve las claves guardadas. Lo que no vuelve IGUAL de JSON (tuplas, claves
    que no son texto) o es enorme no se guarda: mejor recalcularlo que devolverlo cambiado."""
    filas = []
    for clave, (cuando, huella, valor) in datos.items():
        try:
            texto = json.dumps(valor, ensure_ascii=False, separators=(",", ":"))
            if len(texto) > MAX_BYTES or json.loads(texto) != valor:
                continue
        except (TypeError, ValueError):
            continue
        filas.append((clave, cuando, huella, zlib.compress(texto.encode("utf-8"), 3)))
    con = _abrir(ruta or RUTA)
    try:
        with con:
            con.executemany("INSERT OR REPLACE INTO guardado VALUES (?, ?, ?, ?)", filas)
    finally:
        con.close()
    return {f[0] for f in filas}


def quitar(claves, ruta: str = None):
    con = _abrir(ruta or RUTA)
    try:
        with con:
            con.executemany("DELETE FROM guardado WHERE clave = ?", [(c,) for c in claves])
    finally:
        con.close()


def vaciar(ruta: str = None):
    """Después de restaurar una base: lo guardado es de la anterior."""
    if os.path.exists(ruta or RUTA):
        con = _abrir(ruta or RUTA)
        try:
            with con:
                con.execute("DELETE FROM guardado")
        finally:
            con.close()
