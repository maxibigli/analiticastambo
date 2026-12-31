# -*- coding: utf-8 -*-
"""Alta de un tambo desde la carpeta de sus backups (botón «Nuevo tambo…» del panel de despliegue).

La convención, igual para todos: una carpeta por tambo con SOLO sus backups, la base `DDM_<NOMBRE>` en el SQL de este
servidor y el usuario de solo lectura `delpro_lectura`. El panel restaura primero y recién después da de alta: si algo
falla no queda un tambo a medias. Acá están las reglas; el orden de los pasos está en `panel_despliegue.nuevo_tambo`.
"""
import datetime
import os
import re
import unicodedata
import zipfile
from pathlib import Path

import configuracion_tambo
import restaurar_backup as rb
import tambos

USUARIO = "delpro_lectura"


def nombre_de_carpeta(carpeta: str) -> str:
    """«LasMercedes» → «Las Mercedes». Es una propuesta: el nombre se puede cambiar en el formulario."""
    hoja = re.split(r"[\\/]", str(carpeta).rstrip("\\/"))[-1]
    return " ".join(re.sub(r"(?<=[a-záéíóúñ])(?=[A-ZÁÉÍÓÚÑ])", " ", hoja.replace("_", " ")).split())


def base_para(nombre: str) -> str:
    limpio = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode().upper()
    return "DDM_" + re.sub(r"[^A-Z0-9]", "", limpio)[:40]


def _manifiestos(carpeta: Path):
    """Los .xml del backup más nuevo de la carpeta (dentro del .zip o al lado de las partes)."""
    elegido, _ = rb.elegir_ultimo(rb.buscar(carpeta, datetime.datetime.now()))
    if not elegido:
        return
    if elegido.tipo == "zip":
        with zipfile.ZipFile(elegido.ruta) as z:
            for n in z.namelist():
                if n.lower().endswith(".xml") and "/" not in n:
                    yield z.read(n).decode("utf-8", "replace")
    elif elegido.tipo == "bak":
        for x in Path(elegido.ruta).glob("*.xml"):
            yield x.read_text("utf-8", "replace")


def sala_del_backup(carpeta: str) -> str | None:
    """«convencional» si el DelPro del backup tiene Alpro; «rotativa» si no. None si no se puede saber.

    Es una propuesta para el formulario: `configuration="Parlor, …"` lo dicen todos, también la rotativa."""
    try:
        for texto in _manifiestos(Path(carpeta)):
            m = re.search(r'configuration="([^"]*)"', texto)
            if m:
                return "convencional" if "AddOnAlpro" in m.group(1) else "rotativa"
    except (OSError, zipfile.BadZipFile):
        pass
    return None


def revisar(nombre: str, carpeta: str, carpetas: dict) -> dict:
    """{id, nombre, base, existente} si se puede dar de alta; si no, ValueError con lo que hay que arreglar. No cambia nada.

    `existente`: ya se agregó desde la web, pero sin la carpeta de sus backups. En ese caso se completa ese mismo tambo."""
    from panel_despliegue import problema_de_carpeta
    nombre = tambos.validar_nombre(nombre)
    existentes = tambos.ids(incluir_bajas=True)
    carpetas = {i: c for i, c in carpetas.items() if tambos.existe(i)}      # la de un tambo borrado queda libre
    mismo = next((i for i in existentes if tambos.nombre_de(i).casefold() == nombre.casefold()), None)
    if mismo and not a_completar(mismo, carpetas):
        raise ValueError(f"Ya hay un tambo que se llama «{nombre}» (puede estar dado de baja).")
    base = base_para(nombre)
    if base == "DDM_" or base.endswith(("_NUEVA", "_ANT")):
        raise ValueError(f"Con el nombre «{nombre}» no se puede armar el nombre de la base: probá con otro.")
    for i in existentes:
        if i != mismo and (tambos.conexion(i).get("database") or "").casefold() == base.casefold():
            raise ValueError(f"La base [{base}] ya es la de «{tambos.nombre_de(i)}».")
    if not carpeta or not os.path.isdir(carpeta):
        raise ValueError("Elegí la carpeta donde están los backups de este tambo.")
    tambo_id = mismo or tambos.id_para(nombre)
    problema = problema_de_carpeta(carpeta, tambo_id, carpetas)
    if problema:
        raise ValueError(f"Esa carpeta no sirve: {problema}")
    if rb.resumen_carpeta(carpeta, tambo_id)["estado"] == "sin_backup":
        raise ValueError(f"No hay ningún backup completo en {carpeta}.")
    return {"id": tambo_id, "nombre": nombre, "base": base, "existente": bool(mismo)}


def a_completar(tambo_id: str, carpetas: dict) -> bool:
    """Se agregó desde la web, está activo y todavía no tiene la carpeta de sus backups."""
    return tambo_id not in tambos.TAMBOS and tambos.activo(tambo_id) and not carpetas.get(tambo_id)


def aviso_existente(tambo_id: str, base: str) -> str:
    c = tambos.conexion(tambo_id)
    hoy = f"la base [{c.get('database')}] de {c.get('server')}" if c.get("database") else "ninguna base"
    return (f"«{tambos.nombre_de(tambo_id)}» ya está agregado y hoy lee {hoy}. Va a pasar a leer [{base}], restaurada desde "
            "esta carpeta. Lo demás que tenga configurado se conserva.")


def clave_en_uso(entorno: dict) -> str:
    """La contraseña de `delpro_lectura` que LactIA ya usa en algún tambo, o "" si no hay. No se muestra ni se anota."""
    for i in tambos.ids(incluir_bajas=True):
        c = tambos.conexion(i)
        if c.get("auth") == "sql" and c.get("user") == USUARIO:
            clave = entorno.get(tambos.nombre_variable_password(i)) or tambos.password_de(i)
            if clave:
                return clave
    return ""


def base_existe(base: str, ejecutar) -> bool:
    return any(f and f[0].casefold() == base.casefold()
               for f in ejecutar(f"SELECT name FROM sys.databases WHERE name = N'{rb._nombre(base)}';"))


def rebanos_de_la_base(base: str, ejecutar) -> list:
    """[(rebaño, animales)] de la base recién restaurada, el más grande primero."""
    b = rb._nombre(base)
    filas = ejecutar(f"SELECT g.Herd, COUNT(*) FROM [{b}].dbo.BasicAnimal a "
                     f"JOIN [{b}].dbo.AnimalGroup g ON g.OID = a.[Group] "
                     "WHERE g.Herd IS NOT NULL GROUP BY g.Herd ORDER BY COUNT(*) DESC;")
    return [(int(f[0]), int(f[1])) for f in filas if len(f) >= 2 and f[0].strip().isdigit()]


def conexion_de(base: str, sala: str, clave: str) -> dict:
    """Lo mismo que carga el formulario «Agregar un tambo» de la web."""
    return {"ip": rb.INSTANCIA, "usuario": USUARIO, "contrasena": clave, "base_datos": base, "sala": sala,
            "sistema_alimentacion": "delpro"}       # sin mixer hasta que lo elijan: la cuenta del servidor es de otro


def completar(tambo_id: str, rebanos, conexion: dict) -> str:
    """Pone la conexión nueva en un tambo ya agregado. No toca lo demás: puede tener el mixer ya configurado."""
    datos = {c: v for c, v in conexion.items() if c != "sistema_alimentacion"}
    datos["puerto"] = None                          # el que tuviera era de la conexión anterior
    configuracion_tambo.limpiar(tambo_id, datos)
    tambos.cambiar_rebanos(tambo_id, rebanos)
    configuracion_tambo.guardar(tambo_id, datos)
    return tambo_id


def registrar(nombre: str, rebanos, conexion: dict) -> str:
    configuracion_tambo.limpiar("", conexion)       # primero se valida, para no dejar un tambo a medio crear
    nuevo = tambos.agregar(nombre, rebanos, "panel")
    configuracion_tambo.guardar(nuevo, conexion)
    return nuevo


def probar_acceso(tambo_id: str) -> str | None:
    """None si `delpro_lectura` puede entrar a la base; si no, qué contestó SQL Server."""
    try:
        import db
        import pyodbc
        cadena, _ = db._conn_str(tambo_id)
        pyodbc.connect(cadena, timeout=15).close()
    except Exception as e:  # noqa: BLE001 - es un aviso, el alta ya está hecha
        return str(e)[:300]
    return None
