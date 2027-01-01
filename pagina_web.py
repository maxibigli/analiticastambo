# -*- coding: utf-8 -*-
"""El guion y los estilos de la página principal, en archivos por tema.

El guion vive partido en `static/js/pagina/`, y el navegador recibe UN archivo con las partes pegadas en el orden de PARTES.
Va unido a propósito: así una función sigue pudiendo usarse antes del lugar donde está escrita, aunque sea de otra parte.
Lo que depende de quién entró (permisos, IA) queda en `templates/index.html`, antes de ese archivo."""
import os
import re

RAIZ = os.path.dirname(os.path.abspath(__file__))
CARPETA = os.path.join(RAIZ, "static", "js", "pagina")
RUTA = "/static/js/pagina.js"
PARTES = (
    "base", "marcas_chequeo", "entregas", "despachos", "rendimiento", "flujos", "produccion", "proyeccion", "reproduccion", "tabla_con_filtros",
    "repro_partos_y_bajas", "repro_prenez", "repro_gestacion_y_performance", "balance", "agente_ia", "por_que_cambio",
    "ordeno_en_vivo", "mantenimiento", "salud", "ficha", "tablero", "ficha_merito_y_rentabilidad", "iot", "salud_rcs",
    "sensehub", "checklist", "rutina", "camaras", "evolucion", "alimentacion", "mixer", "navegacion", "sala_en_vivo",
    "rutina_pestanas", "config_tambo", "config_ordeno", "config_checklist", "config_usuarios_y_tambos",
    "config_avisos_y_televisor", "config_iot", "config_camaras_y_lavado", "menu_y_tema", "voz",
)


def _leer(*partes) -> str:
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


def guion() -> str:
    """Las partes, una atrás de otra. Se lee del disco cada vez: se pide una vez por versión (el navegador lo guarda)."""
    return "".join(_leer("static", "js", "pagina", f"{nombre}.js") for nombre in PARTES)


def unir(pagina: str) -> str:
    """`pagina` (la plantilla o ya armada) con sus estilos y su guion escritos adentro en vez de enlazados."""
    for enlace, contenido in (
            (r'<link rel="stylesheet" href="/static/css/pagina\.css\?v=[^"]*">', "<style>\n" + _leer("static", "css", "pagina.css") + "</style>"),
            (rf'<script src="{re.escape(RUTA)}\?v=[^"]*"></script>', "<script>\n" + guion() + "</script>")):
        pagina, veces = re.subn(enlace, lambda _, c=contenido: c, pagina)
        if veces != 1:
            raise ValueError(f"la página tiene que enlazar una sola vez {enlace}")
    return pagina


def fuente() -> str:
    """La página como si todo estuviera escrito en `index.html`. La usan las pruebas, que buscan funciones y estilos."""
    return unir(_leer("templates", "index.html"))
