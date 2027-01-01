# -*- coding: utf-8 -*-
"""Las 23 preguntas de rutina de un chequeo en un Excel: la planilla para contestar y su lectura. Las preguntas son las de `rutina_chequeo.py`.

Cada pregunta se reconoce por su texto y no por su número: Excel convierte «1.10» en 1,1 si alguien toca la celda."""
from __future__ import annotations

import datetime as dt
import io

import chequeo_maquina as cm
import rutina_chequeo as rc
from estatico_planilla import MAX_BYTES, _dia, _llano

MAX_RENGLONES = 200
RESPUESTAS = {"si": "Sí", "no": "No", "na": "No aplica"}
_LEE = {"si": "si", "s": "si", "no": "no", "n": "no", "noaplica": "na", "na": "na"}
TEXTOS = {"extractores": "Ajuste de los extractores", "recomendaciones": "Recomendaciones, una por renglón", "proximo": "Próximo control"}


def armar(datos: dict | None, dia: str | None, tambo: str = "") -> bytes:
    """La planilla con lo que ya esté contestado. `dia`: el del chequeo, que al subirla se compara."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    d, libro = rc.limpiar(datos), Workbook()
    titulo, campo = PatternFill("solid", fgColor="DCE9F7"), PatternFill("solid", fgColor="FFF9E3")
    h = libro.active
    h.title = "Preguntas"
    opciones = DataValidation(type="list", formula1='"%s"' % ",".join(RESPUESTAS.values()), allow_blank=True)
    h.add_data_validation(opciones)

    def fila(*xs, campos=()):
        h.append(xs)
        for c in h[h.max_row]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if isinstance(c.value, str):
                c.data_type = "s"          # un texto que empieza con «=» no es una fórmula
        for i in campos:
            h.cell(h.max_row, i).fill = campo
        return h.max_row

    def cabeza(*xs):
        for c in h[fila(*xs)]:
            c.font, c.fill = Font(bold=True), titulo
    cabeza("", "Rutina y mantenimiento", "Dato", "")
    fila("", "Tambo", tambo, campos=(3,))
    h.cell(fila("", "Día del chequeo", dt.date.fromisoformat(dia) if dia else None, campos=(3,)), 3).number_format = "dd/mm/yyyy"
    for nombre, qs in rc.GRUPOS:
        cabeza("", nombre, "Respuesta", "Observación")
        for k, _, pregunta, _ in qs:
            x = d["resp"].get(k, {})
            n = fila(k, pregunta, RESPUESTAS.get(x.get("r")), x.get("nota") or None, campos=(3, 4))
            opciones.add(h.cell(n, 3))
    cabeza("", "Para cerrar el chequeo", "Texto", "")
    for k, t in TEXTOS.items():
        fila("", t, d[k] or None, campos=(3,))
    for letra, ancho in zip("ABCD", (6, 62, 30, 46)):
        h.column_dimensions[letra].width = ancho
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def leer(contenido: bytes) -> dict:
    """{'rutina', 'dia', 'tambo'}: lo que recibe `chequeo_maquina.responder`, y de quién dice ser la planilla."""
    from openpyxl import load_workbook
    if len(contenido) > MAX_BYTES:
        raise cm.ChequeoError("El archivo es demasiado grande para ser esta planilla.")
    try:
        libro = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
        hojas = {_llano(h.title): list(h.iter_rows(max_row=MAX_RENGLONES, max_col=6, values_only=True)) for h in libro.worksheets if hasattr(h, "iter_rows")}
    except Exception as exc:  # noqa: BLE001 -- openpyxl levanta de todo con un archivo que no es un Excel
        raise cm.ChequeoError("No se pudo leer. Tiene que ser la planilla de las preguntas, en .xlsx.") from exc
    if "preguntas" not in hojas:
        raise cm.ChequeoError("Ese Excel no es la planilla de las preguntas: bajala de este mismo chequeo.")
    claves, textos = {_llano(q[2]): k for k, q in rc.PREGUNTAS.items()}, {_llano(t): k for k, t in TEXTOS.items()}
    c, dia, tambo = {"resp": {}}, None, ""
    for f in hojas["preguntas"]:
        _, que, v, nota = (*f, None, None, None, None)[:4]
        que = _llano(que)
        if que in claves:
            k, r = claves[que], _llano(v)
            if r and r not in _LEE:
                raise cm.ChequeoError(f"Pregunta {k}: «{str(v)[:30]}» no es una respuesta. Va Sí, No o No aplica.")
            c["resp"][k] = {"r": _LEE.get(r, ""), "nota": nota}
        elif que in textos:
            c[textos[que]] = v.strftime("%d/%m/%Y") if isinstance(v, dt.date) else v
        elif que == "diadelchequeo" and v is not None:
            dia = _dia(v)
        elif que == "tambo":
            tambo = str(v or "").strip()
    rutina = rc.limpiar(c)
    if not any(rutina.values()):
        raise cm.ChequeoError("La planilla no tiene ninguna respuesta.")
    return {"rutina": rutina, "dia": dia, "tambo": tambo}


def guardar(tambo: str, nombre: str, id_: int, contenido: bytes) -> None:
    """Reemplaza las respuestas de ese chequeo. Si la planilla dice otro día u otro tambo, no se guarda."""
    chequeo, r = cm.ver(tambo, id_), leer(contenido)
    if r["tambo"]:
        try:
            cm.mismo_tambo(r["tambo"].split("(")[0], nombre)
        except cm.ChequeoError:
            raise cm.ChequeoError(f"La planilla es de «{r['tambo'][:60]}» y este tambo es {nombre}.") from None
    if r["dia"] and r["dia"] != chequeo["dia"]:
        de = lambda x: "/".join(reversed(x.split("-")))  # noqa: E731
        raise cm.ChequeoError(f"La planilla es del chequeo del {de(r['dia'])} y está abierto el del {de(chequeo['dia'])}. Abrí ese y subila ahí.")
    cm.responder(tambo, id_, r["rutina"])
