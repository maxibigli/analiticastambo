# -*- coding: utf-8 -*-
"""El chequeo estático en un Excel: la planilla para completar en el tambo y su lectura. Las reglas y los límites son los de `estatico.py`.

Hoja «Chequeo»: un dato por renglón (A, el nombre; B, el valor). Hoja «Por unidad»: un renglón por unidad. Se reconoce cada dato por su
nombre, así que se pueden borrar renglones o columnas, o cambiarlos de orden. Lo vacío queda sin medir."""
from __future__ import annotations

import datetime as dt
import io
import re
import unicodedata

import chequeo_maquina as cm
import estatico

MAX_BYTES = 2 * 1024 * 1024
MAX_RENGLONES = 400
GENERALES = (("dia", "Día del chequeo", "día/mes/año"), ("nominal", "Vacío nominal", "kPa"), ("unidades", "Cantidad de unidades", ""),
             ("corta_solo", "Los colectores cortan solos el aire al caerse", "sí o no"), ("ppm", "Frecuencia nominal", "pulsos por minuto"),
             ("relacion", "Relación nominal", "%"), ("tolerancia", "Tolerancia de los medidores que indica el fabricante", "%"), ("nota", "Nota", ""))
COLUMNAS = (("pulsadores", "f", "Pulsos por minuto"), ("pulsadores", "ra", "Relación delantera, %"), ("pulsadores", "rb", "Relación trasera, %"),
            ("pulsadores", "b", "Fase b, %"), ("pulsadores", "d", "Fase d, ms"), ("agua", "flow", "Con agua: caudal, kg/min"),
            ("agua", "line", "Con agua: vacío en la línea, kPa"), ("agua", "claw", "Con agua: vacío en el colector, kPa"),
            ("medidores", "real", "Medidor: pesado, kg"), ("medidores", "read", "Medidor: leído, kg"))


def _llano(x) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFD", str(x or "").lower()))


def _secciones():
    """[(título, parte, [(clave, nombre, unidad)])]"""
    return (("Datos", None, GENERALES), ("Bomba, regulador y líneas", "medidas", [(k, t, u) for k, t, u, *_ in estatico.PRUEBAS if k not in estatico.CALCULADAS]),
            ("Lavado", "lavado", [(k, t, u) for k, t, u, *_ in estatico.LAVADO]))


def armar(datos: dict | None = None) -> bytes:
    """La planilla vacía, o completa con `datos` (la misma forma que recibe `estatico.guardar`)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    d, libro = datos or {}, Workbook()
    titulo, campo = PatternFill("solid", fgColor="DCE9F7"), PatternFill("solid", fgColor="FFF9E3")
    h = libro.active
    h.title = "Chequeo"
    h.append(["Chequeo estático, agua y lavado. Completá la columna B; lo que no se midió queda vacío."])
    for nombre, parte, campos in _secciones():
        h.append([])
        h.append([nombre, "Valor", "Unidad"])
        for c in h[h.max_row]:
            c.font, c.fill = Font(bold=True), titulo
        for k, t, u in campos:
            v = (d.get(parte) or {} if parte else d).get(k)
            if k == "dia" and v:
                v = dt.date.fromisoformat(v)
            elif k == "corta_solo" and v is not None:
                v = "sí" if v else "no"
            h.append([t, v, u])
            b = h.cell(h.max_row, 2)
            b.fill, b.alignment = campo, Alignment(horizontal="left", wrap_text=k == "nota")
            if k == "dia":
                b.number_format = "dd/mm/yyyy"
            elif k == "nota" and v:
                b.data_type = "s"          # una nota que empieza con «=» es texto
    h.column_dimensions["A"].width, h.column_dimensions["B"].width, h.column_dimensions["C"].width = 52, 24, 20
    p = libro.create_sheet("Por unidad")
    p.append(["Unidad", *(t for *_, t in COLUMNAS)])
    for c in p[1]:
        c.font, c.fill, c.alignment = Font(bold=True), titulo, Alignment(wrap_text=True, vertical="top")
    por = {(g, x["n"]): x for g in ("pulsadores", "agua", "medidores") for x in d.get(g) or []}
    for n in range(1, int(d.get("unidades") or 60) + 1):
        p.append([n, *(por.get((g, n), {}).get(k) for g, k, _ in COLUMNAS)])
    for i in range(len(COLUMNAS) + 1):
        p.column_dimensions["ABCDEFGHIJKLMN"[i]].width = 15
    p.freeze_panes = "B2"
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _valor(x, que: str):
    """Un número. El que se escribió como texto («45,2») también vale; cualquier otra cosa se dice."""
    if x is None or isinstance(x, str) and not x.strip():
        return None
    if isinstance(x, str) and re.fullmatch(r"\s*-?\d+([.,]\d+)?\s*", x):
        return float(x.replace(",", "."))
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise cm.ChequeoError(f"{que}: «{str(x)[:30]}» no es un número.")
    return x


def _dia(x) -> str:
    if isinstance(x, dt.datetime):
        return x.date().isoformat()
    if isinstance(x, dt.date):
        return x.isoformat()
    m = re.fullmatch(r"\s*(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s*", str(x or ""))
    try:
        return dt.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
    except (TypeError, ValueError):
        raise cm.ChequeoError("Falta el día del chequeo, o no se entiende. Va como día/mes/año.") from None


def leer(contenido: bytes) -> dict:
    """Lo que recibe `estatico.guardar`."""
    from openpyxl import load_workbook
    if len(contenido) > MAX_BYTES:
        raise cm.ChequeoError("El archivo es demasiado grande para ser esta planilla.")
    try:
        libro = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
        hojas = {_llano(h.title): list(h.iter_rows(max_row=MAX_RENGLONES, max_col=30, values_only=True)) for h in libro.worksheets if hasattr(h, "iter_rows")}
    except Exception as exc:  # noqa: BLE001 -- openpyxl levanta de todo con un archivo que no es un Excel
        raise cm.ChequeoError("No se pudo leer. Tiene que ser la planilla del chequeo estático, en .xlsx.") from exc
    if "chequeo" not in hojas:
        raise cm.ChequeoError("Ese Excel no es la planilla del chequeo estático: bajala de esta pantalla.")
    donde = {_llano(t): (parte, k, t) for _, parte, campos in _secciones() for k, t, _ in campos}
    c = {"medidas": {}, "lavado": {}, "pulsadores": [], "agua": [], "medidores": []}
    for fila in hojas["chequeo"]:
        parte, k, t = donde.get(_llano(fila[0] if fila else ""), (None, None, None))
        if k is None:
            continue
        v = fila[1] if len(fila) > 1 else None
        if k == "nota":
            c[k] = str(v or "")
        elif k == "corta_solo":
            c[k] = v is True or _llano(v) in ("si", "s", "x", "1")
        elif k == "dia":
            c[k] = _dia(v)
        else:
            (c[parte] if parte else c)[k] = _valor(v, t)
    c.setdefault("dia", None)
    if c["dia"] is None:
        _dia(None)
    filas = hojas.get("porunidad") or []
    titulos = {_llano(t): (g, k, t) for g, k, t in COLUMNAS}
    de = {i: titulos[_llano(x)] for i, x in enumerate(filas[0] if filas else ()) if _llano(x) in titulos}
    for fila in filas[1:]:
        suyo = {}
        for i, (g, k, t) in de.items():
            v = _valor(fila[i] if i < len(fila) else None, f"Unidad {fila[0]}, {t}")
            if v is not None:
                suyo.setdefault(g, {})[k] = v
        if suyo:
            n = _valor(fila[0], "Unidad")
            if n is None or n != int(n):
                raise cm.ChequeoError("En «Por unidad» hay mediciones sin el número de unidad.")
            for g, x in suyo.items():
                c[g].append({"n": int(n), **x})
    return c


def guardar(tambo: str, contenido: bytes, usuario: str, revisar=None) -> dict:
    """{'id', 'que'}: «nuevo», o «repetido» si ya está uno igual del mismo día. `revisar(datos)` puede rechazarlo."""
    c = leer(contenido)
    datos = estatico.validar(c)
    if revisar:
        revisar(datos)
    for x in estatico.listar(tambo):
        if x["dia"] == c["dia"] and x["datos"] == datos and not x["anulado_en"]:
            return {"id": x["id"], "que": "repetido"}
    return {"id": estatico.guardar(tambo, c, usuario), "que": "nuevo"}
