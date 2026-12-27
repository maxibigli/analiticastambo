# -*- coding: utf-8 -*-
"""Una respuesta del chat «Preguntale a LactIA» como correo: el texto que escribió la IA pasa a HTML con estilos en línea y los gráficos van
como imágenes dentro del mensaje. Todo lo que llega del navegador se escapa acá: el servidor nunca manda HTML armado afuera."""
import base64
import binascii
import re
from html import escape

MAX_TEXTO = 60_000
MAX_PREGUNTA = 2_000
MAX_GRAFICOS = 12
MAX_IMAGEN = 1_500_000             # bytes de cada PNG
MAX_CUERPO = 16_000_000            # bytes del pedido entero
_PNG = b"\x89PNG\r\n\x1a\n"
_CORREO = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+")
_MARCA = re.compile(r"\[\[(g\d+)\]\]")
_CELDA = "border:1px solid #ccc;padding:4px 8px;"


class PedidoInvalido(ValueError):
    """Lo que mandó la pantalla no sirve; el texto se le muestra al usuario."""


def leer(cuerpo: dict) -> dict:
    """Valida lo que manda la pantalla: {para, pregunta, respuesta, graficos: [{id, titulo, aviso, png}]}."""
    def texto(d, clave, largo):
        v = d.get(clave)
        return v.strip()[:largo] if isinstance(v, str) else ""
    para = texto(cuerpo, "para", 255)
    if len(para) > 254 or not _CORREO.fullmatch(para):
        raise PedidoInvalido("Revisá la dirección de correo: tiene que ser una sola, como nombre@dominio.com.")
    respuesta = texto(cuerpo, "respuesta", MAX_TEXTO + 1)
    if not respuesta:
        raise PedidoInvalido("No hay ninguna respuesta para mandar.")
    if len(respuesta) > MAX_TEXTO:
        raise PedidoInvalido("La respuesta es demasiado larga para un correo. Guardala como PDF y adjuntala.")
    lista = cuerpo.get("graficos") or []
    if not isinstance(lista, list) or len(lista) > MAX_GRAFICOS:
        raise PedidoInvalido("No se pudieron leer los gráficos de la respuesta.")
    graficos, vistos = [], set()
    for g in lista:
        gid = g.get("id") if isinstance(g, dict) else None
        if not isinstance(gid, str) or not re.fullmatch(r"g\d{1,4}", gid) or gid in vistos or not isinstance(g.get("png"), str):
            raise PedidoInvalido("No se pudieron leer los gráficos de la respuesta.")
        try:
            datos = base64.b64decode(g["png"], validate=True)
        except (binascii.Error, ValueError):
            datos = b""
        if not datos.startswith(_PNG) or len(datos) > MAX_IMAGEN:
            raise PedidoInvalido("No se pudieron leer los gráficos de la respuesta.")
        vistos.add(gid)
        graficos.append({"id": gid, "titulo": texto(g, "titulo", 300), "aviso": texto(g, "aviso", 1000), "png": datos})
    return {"para": para, "pregunta": texto(cuerpo, "pregunta", MAX_PREGUNTA), "respuesta": respuesta, "graficos": graficos}


def asunto(pedido: dict, nombre_tambo: str) -> str:
    pregunta = " ".join(pedido["pregunta"].split())
    if len(pregunta) > 90:
        pregunta = pregunta[:89].rstrip() + "…"
    return " ".join(f"LactIA, {nombre_tambo}: {pregunta or 'respuesta'}".split())


def texto_plano(pedido: dict, nombre_tambo: str) -> str:
    titulos = {g["id"]: g["titulo"] for g in pedido["graficos"]}
    cuerpo = _MARCA.sub(lambda m: f"(Gráfico: {titulos[m[1]]})" if m[1] in titulos else "", pedido["respuesta"])
    cuerpo = re.sub(r"^#{1,4}\s+", "", cuerpo.replace("**", ""), flags=re.M)
    return "\n\n".join(p for p in (f"LactIA, {nombre_tambo}", pedido["pregunta"], cuerpo) if p)


def _celdas(linea):
    return [c.strip() for c in linea.strip().removeprefix("|").removesuffix("|").split("|")]


def _es_fila(linea):
    return re.fullmatch(r"\s*\|.*\|\s*", linea) is not None


def _es_separador(linea):
    return re.fullmatch(r"\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*", linea) is not None


def _es_numero(celda):
    return re.fullmatch(r"[~≈+\-−]?\s*\d[\d.,]*\s*(%|[^\W\d_/$.]{0,10})?", celda) is not None


def _grafico(g):
    aviso = f'<div style="color:#9a5b00;font-size:12px">{escape(g["aviso"])}</div>' if g["aviso"] else ""
    return (f'<div style="margin:10px 0 16px"><div style="font-weight:bold;margin-bottom:4px">{escape(g["titulo"])}</div>'
            f'<img src="cid:{g["id"]}" alt="{escape(g["titulo"])}" style="max-width:100%;height:auto">{aviso}</div>')


def html(pedido: dict, nombre_tambo: str) -> str:
    por_id, usados = {g["id"]: g for g in pedido["graficos"]}, set()
    lineas, salida, items, i = escape(pedido["respuesta"]).split("\n"), [], [], 0

    def cerrar_lista():
        if items:
            salida.append('<ul style="margin:4px 0 10px;padding-left:20px">' + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            items.clear()
    while i < len(lineas):
        linea = lineas[i]
        i += 1
        marca, item = _MARCA.fullmatch(linea.strip()), re.match(r"[-*]\s+(.*)", linea)
        titulo = re.match(r"#{1,4}\s+(.*)", linea)
        if item:
            items.append(item[1])
            continue
        cerrar_lista()
        if _es_fila(linea) and i < len(lineas) and _es_separador(lineas[i]):
            cab = _celdas(linea)
            i += 1
            filas = []
            while i < len(lineas) and _es_fila(lineas[i]):
                fila = _celdas(lineas[i])
                filas.append((fila + [""] * len(cab))[:len(cab)])
                i += 1
            derecha = [bool(filas) and all(not f[k] or _es_numero(f[k]) for f in filas) for k in range(len(cab))]
            lado = ["right" if d else "left" for d in derecha]
            salida.append('<table style="border-collapse:collapse;margin:6px 0 14px;font-size:13px"><tr>'
                          + "".join(f'<th style="{_CELDA}background:#eaf3fb;text-align:{a}">{c}</th>' for c, a in zip(cab, lado)) + "</tr>"
                          + "".join("<tr>" + "".join(f'<td style="{_CELDA}text-align:{a}">{c}</td>' for c, a in zip(f, lado)) + "</tr>" for f in filas)
                          + "</table>")
        elif marca:
            g = por_id.get(marca[1])
            if g and g["id"] not in usados:
                usados.add(g["id"])
                salida.append(_grafico(g))
        elif titulo:
            salida.append(f'<h3 style="font-size:16px;color:#0072CE;margin:18px 0 6px">{titulo[1]}</h3>')
        elif linea.strip():
            salida.append(f'<p style="margin:0 0 9px">{linea}</p>')
    cerrar_lista()
    cuerpo = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", _MARCA.sub("", "".join(salida)))
    cuerpo += "".join(_grafico(g) for g in pedido["graficos"] if g["id"] not in usados)
    pregunta = f'<p style="margin:0 0 14px;font-size:16px;font-weight:bold">{escape(pedido["pregunta"])}</p>' if pedido["pregunta"] else ""
    return ('<div style="font:14px/1.5 Arial,Helvetica,sans-serif;color:#111;max-width:760px">'
            f'<div style="border-bottom:2px solid #0072CE;padding-bottom:6px;margin-bottom:14px;color:#0072CE;font-size:18px;font-weight:bold">LactIA, {escape(nombre_tambo)}</div>'
            f"{pregunta}{cuerpo}</div>")
