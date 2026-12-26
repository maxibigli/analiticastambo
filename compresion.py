# -*- coding: utf-8 -*-
"""Lo que se manda al navegador va comprimido, y no se vuelve a mandar lo que ya tiene.

La página principal pesa 1,6 MB: por la red del tambo salía entera cada vez. Los archivos de /static con `?v=` se guardan un año
(la marca cambia sola con el archivo, ver `app._version_estaticos`); la página se revalida siempre y, si no cambió, contesta 304."""
import collections
import gzip
import hashlib
import threading

MINIMO = 1000
NIVEL = 5
TIPOS = {"text/html", "text/css", "text/javascript", "application/javascript", "application/json", "application/manifest+json",
         "image/svg+xml", "text/csv", "text/plain"}
_GUARDADOS = 32
_hechos: collections.OrderedDict = collections.OrderedDict()      # huella del contenido -> comprimido (la página y los estáticos)
_candado = threading.Lock()


def _comprimir(datos: bytes, guardar: bool) -> bytes:
    if not guardar:
        return gzip.compress(datos, NIVEL, mtime=0)
    huella = hashlib.sha256(datos).digest()
    with _candado:
        if huella in _hechos:
            _hechos.move_to_end(huella)
            return _hechos[huella]
    listo = gzip.compress(datos, NIVEL, mtime=0)
    with _candado:
        _hechos[huella] = listo
        while len(_hechos) > _GUARDADOS:
            _hechos.popitem(last=False)
    return listo


def preparar(pedido, respuesta):
    """La respuesta con su caché de navegador y, si el navegador lo acepta, comprimida. Lo que se manda de a partes (video,
    descargas grandes) y lo que no es texto no se toca."""
    estatico = pedido.path.startswith("/static/")
    if estatico and pedido.args.get("v") and respuesta.status_code in (200, 304):
        respuesta.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    if respuesta.status_code != 200 or respuesta.mimetype not in TIPOS or respuesta.headers.get("Content-Encoding"):
        return respuesta
    if respuesta.is_streamed and not estatico:
        return respuesta
    respuesta.direct_passthrough = False
    datos = respuesta.get_data()
    pagina = respuesta.mimetype == "text/html" and pedido.method == "GET"
    if pagina and "Cache-Control" not in respuesta.headers:
        respuesta.headers["Cache-Control"] = "private, no-cache"
        respuesta.set_etag(hashlib.sha256(datos).hexdigest()[:32], weak=True)
        respuesta.make_conditional(pedido)
        if respuesta.status_code == 304:
            return respuesta
    if len(datos) < MINIMO:
        return respuesta
    respuesta.vary.add("Accept-Encoding")
    if pedido.accept_encodings["gzip"] > 0:
        etiqueta, _ = respuesta.get_etag()
        respuesta.set_data(_comprimir(datos, estatico or pagina))
        respuesta.headers["Content-Encoding"] = "gzip"
        if etiqueta:
            respuesta.set_etag(etiqueta, weak=True)      # el mismo contenido con otra codificación: ya no es idéntico byte a byte
    return respuesta
