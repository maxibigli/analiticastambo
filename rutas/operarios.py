# -*- coding: utf-8 -*-
"""LactIA — rutas de «operarios». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import json
import os

from flask import Response, jsonify, render_template, request, send_from_directory
import auth
import bitacora
import checklist
import config_alertas
import tambos

import app as nucleo


# --- Check-list de control (la mini app del celular) ------------------------
# Es una PANTALLA APARTE, no una sección de index.html: la usa el operario en
# la sala, con el celular, y no tiene por qué ver el resto de la analítica.
# Vive en la misma app Flask a propósito — un servicio separado duplicaría
# login, usuarios, deploy, túnel y backup, y los datos tienen que volver acá
# igual para cruzarlos con el ordeñe.

@nucleo.app.get("/checklist/")
def checklist_pagina():
    tambo = nucleo._tambo_del_request()
    return render_template("checklist.html", usuario=auth.usuario_actual(),
                           rol=auth.rol_actual(), tambo=tambo, nombre_tambo=tambos.nombre_de(tambo))


@nucleo.app.get("/checklist/manifest.webmanifest")
def checklist_manifest():
    """Lo que hace que se instale en el celular como una app (ícono propio,
    pantalla completa, sin barra del navegador)."""
    return jsonify({
        "name": "Check-list del tambo", "short_name": "Check-list",
        "start_url": "/checklist/", "scope": "/checklist/",
        "display": "standalone", "background_color": "#00131F", "theme_color": "#00131F",
        # Se usa el SVG que ya está en el repo. Android prefiere un PNG de 192 y
        # otro de 512 para el ícono del lanzador: si el tambo quiere el logo
        # propio en el escritorio del celular, se agregan esos dos archivos y se
        # suman acá, sin tocar nada más.
        "icons": [{"src": "/static/img/logo.svg", "sizes": "any", "type": "image/svg+xml",
                   "purpose": "any"}],
    })


@nucleo.app.get("/checklist/sw.js")
def checklist_sw():
    """Service worker con scope /checklist/ — NO en la raíz. Con scope "/"
    también interceptaría la app principal, y un caché viejo ahí se ve como
    "el deploy no subió"."""
    js = """
const CACHE = 'checklist-v1';
const SHELL = ['/checklist/', '/checklist/manifest.webmanifest'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  // Solo el armazón se sirve del caché. Los POST y la plantilla NO: una
  // respuesta vieja de la plantilla haría cargar un check-list que ya cambió.
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (!url.pathname.startsWith('/checklist/') || url.pathname.includes('/api/')) return;
  e.respondWith(
    fetch(e.request).then(r => {
      const copia = r.clone();
      caches.open(CACHE).then(c => c.put(e.request, copia));
      return r;
    }).catch(() => caches.match(e.request))
  );
});
"""
    return Response(js, mimetype="application/javascript")


@nucleo.app.get("/api/checklist/plantilla")
def api_checklist_plantilla():
    """Los items que toca cargar en ese momento, más lo que ya se cargó hoy."""
    tambo = nucleo._tambo_del_request()
    momento = request.args.get("momento", "sesion")
    fecha = request.args.get("fecha") or datetime.date.today().isoformat()
    try:
        datos = checklist.items_para(tambo, momento)
        datos["hechas_hoy"] = checklist.hechas_hoy(tambo, fecha)
        datos["lugares_hoy"] = checklist.lugares_hoy(tambo, fecha)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    datos["fecha"] = fecha
    return jsonify(datos)


def _la_lleno_otra_persona(datos):
    """Celular compartido: una carga que quedó sin enviar dice en `autor` quién la llenó. Con la sesión de otra persona no
    se guarda a su nombre: 409, y el celular la conserva hasta que entre quien la hizo. Las guardadas antes de anotar el
    autor no lo traen y entran como siempre. `autor` solo sirve para negar: el nombre que se anota es el de la sesión."""
    autor = datos.get("autor")
    if not autor or autor == auth.usuario_actual():
        return None
    return jsonify({"error": "La llenó otra persona: se manda cuando entre con su usuario.", "de_otro": True}), 409


@nucleo.app.post("/api/checklist/corrida")
def api_checklist_guardar():
    """Guarda una carga del celular. Llega como multipart en UNA sola pieza
    —el JSON en el campo `datos` y las fotos en `foto_<item_id>`— y no en dos
    pasos: del otro lado hay una cola que reintenta cuando vuelve la señal, y
    una carga que entró a medias es peor que una que no entró."""
    tambo = nucleo._tambo_del_request()
    try:
        datos = json.loads(request.form.get("datos") or "{}")
    except ValueError:
        return jsonify({"error": "El cuerpo de la carga no es JSON válido"}), 400
    ajena = _la_lleno_otra_persona(datos)
    if ajena:
        return ajena

    fotos: dict = {}
    try:
        for campo, archivo in request.files.items(multi=True):
            if not campo.startswith("foto_"):
                continue
            try:
                item_id = int(campo[len("foto_"):])
            except ValueError:
                return jsonify({"error": f"Campo de foto inválido: {campo}"}), 400
            contenido = archivo.read()
            ext = checklist.validar_foto(archivo.filename or campo, archivo.mimetype, contenido)
            fotos.setdefault(item_id, []).append((checklist.nombre_de_foto(ext), contenido))

        res = checklist.guardar_corrida(
            tambo=tambo, momento=datos.get("momento"), sesion=datos.get("sesion"),
            usuario=auth.usuario_actual(), fecha=datos.get("fecha"),
            respuestas=datos.get("respuestas") or [], offline_id=datos.get("offline_id"),
            fotos=fotos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(res)


@nucleo.app.get("/api/checklist/plantilla_completa")
@auth.requiere_rol("admin")
def api_checklist_plantilla_completa():
    """La plantilla ENTERA (los tres momentos juntos) más el historial de
    versiones, para el editor de ⚙ Configuración. La otra ruta, la que usa el
    celular, devuelve solo los items del momento que toca."""
    tambo = nucleo._tambo_del_request()
    return jsonify(_plantilla_para_editar(tambo, checklist.plantilla_vigente(tambo)))


def _plantilla_para_editar(tambo: str, plantilla: dict) -> dict:
    return {**plantilla,
            "versiones": checklist.versiones(tambo),
            "momentos": list(checklist.MOMENTOS),
            "lugares": [{k: l[k] for k in ("id", "nombre", "activo")} for l in checklist.lugares(tambo)]}


@nucleo.app.post("/api/checklist/plantilla")
@auth.requiere_rol("admin")
def api_checklist_guardar_plantilla():
    """Guarda la plantilla editada. Siempre crea una VERSIÓN NUEVA: la anterior
    queda intacta y las corridas viejas siguen colgando de ella (ver
    checklist.guardar_plantilla)."""
    tambo = nucleo._tambo_del_request()
    datos = request.json or {}
    try:
        pl = checklist.guardar_plantilla(tambo, datos.get("items") or [], auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(_plantilla_para_editar(tambo, pl))


@nucleo.app.get("/api/checklist/estadisticas")
@auth.requiere_rol("admin")
def api_checklist_estadisticas():
    """Panel del check-list: cumplimiento, adherencia, ranking de lo que más
    falla y las fallas con su tiempo de resolución. No toca DDM salvo para
    saber cuántos ordeñes por día tiene el tambo, que es lo que define cuántas
    cargas se ESPERABAN (ver checklist.estadisticas)."""
    tambo = nucleo._tambo_del_request()
    hasta = request.args.get("hasta") or datetime.date.today().isoformat()
    desde = request.args.get("desde") or (
        datetime.date.fromisoformat(hasta) - datetime.timedelta(days=29)).isoformat()
    try:
        datos = checklist.estadisticas(tambo, desde, hasta, ordenes_por_dia=nucleo._max_sesiones(tambo))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(datos)


@nucleo.app.get("/api/checklist/config/resumen")
@auth.requiere_rol("admin")
def api_checklist_config_resumen():
    """Si las novedades del check-list (fallas abiertas/resueltas) van en el
    resumen periódico por WhatsApp/Telegram/Email."""
    return jsonify({"activo": config_alertas.checklist_resumen_activo()})


@nucleo.app.post("/api/checklist/config/resumen")
@auth.requiere_rol("admin")
def api_checklist_config_resumen_set():
    body = request.json or {}
    config_alertas.set_checklist_resumen(bool(body.get("activo")))
    return jsonify({"ok": True})


@nucleo.app.post("/api/checklist/config/probar_resumen")
@auth.requiere_rol("admin")
def api_checklist_probar_resumen():
    """Manda las novedades del check-list (fallas abiertas y resueltas) ya
    mismo, por los canales activos — sin esperar al horario configurado.
    Mismo criterio que /api/tablero/config/probar_resumen."""
    tambo = nucleo._tambo_del_request()
    datos = checklist.novedades(tambo)
    texto = checklist.texto_novedades(datos, nombre_tambo=tambos.nombre_de(tambo))
    if not texto:
        return jsonify({"error": "No hay fallas abiertas ni resueltas para mandar."}), 400
    html = checklist.html_novedades(datos, nombre_tambo=tambos.nombre_de(tambo))
    try:
        nucleo._enviar_resumen_a_canales_activos(texto, html)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502
    return jsonify({"ok": True})


@nucleo.app.get("/checklist/foto/<int:foto_id>")
def checklist_foto(foto_id: int):
    """Sirve una foto del check-list. La ruta se arma SIEMPRE desde lo que hay
    en la base, nunca con algo del request (ver checklist.ruta_de_foto)."""
    ruta = checklist.ruta_de_foto(foto_id)
    if not ruta:
        return jsonify({"error": "No existe esa foto"}), 404
    nucleo._exigir_tambo_del_objeto(checklist.tambo_de_foto(foto_id))
    carpeta, nombre = os.path.dirname(ruta[0]), ruta[1]
    return send_from_directory(carpeta, nombre)


# --- Lugares con etiqueta (QR / NFC) ----------------------------------------
# El QR y la etiqueta NFC llevan el mismo enlace, /checklist/p/<código>, con la dirección PÚBLICA: la cámara dentro de
# la app solo anda por https. El código va en la ruta y no como parámetro para que sobreviva al paso por el login.

def _con_etiqueta(lugar: dict) -> dict:
    """El lugar más lo que va en su etiqueta: el enlace y el QR dibujado. Sin la librería de QR el enlace sale igual."""
    base = os.environ.get("LACTIA_URL_PUBLICA", "https://www.analiticastambo.com").rstrip("/")
    url = f"{base}/checklist/p/{lugar['codigo']}"
    try:
        return {**lugar, "url": url, "qr": checklist.qr_svg(url), "aviso_qr": None}
    except RuntimeError as e:
        return {**lugar, "url": url, "qr": None, "aviso_qr": str(e)}


@nucleo.app.get("/api/checklist/lugares")
@auth.requiere_rol("admin")
def api_checklist_lugares():
    lista = [_con_etiqueta(l) for l in checklist.lugares(nucleo._tambo_del_request())]
    return jsonify({"lugares": lista, "aviso_qr": next((l["aviso_qr"] for l in lista if l["aviso_qr"]), None)})


@nucleo.app.post("/api/checklist/lugares")
@auth.requiere_rol("admin")
def api_checklist_crear_lugar():
    tambo = nucleo._tambo_del_request()
    try:
        lugar = checklist.crear_lugar(tambo, (request.json or {}).get("nombre"), auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(_con_etiqueta(lugar))


@nucleo.app.post("/api/checklist/lugares/<int:lugar_id>")
@auth.requiere_rol("admin")
def api_checklist_cambiar_lugar(lugar_id: int):
    """Cambia el nombre o da de baja / reactiva. La etiqueta ya pegada sigue sirviendo."""
    tambo = nucleo._tambo_del_request()
    datos = request.json or {}
    try:
        lugar = checklist.actualizar_lugar(tambo, lugar_id, nombre=datos.get("nombre"), activo=datos.get("activo"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(_con_etiqueta(lugar))


@nucleo.app.get("/checklist/etiquetas")
@auth.requiere_rol("admin")
def checklist_etiquetas():
    """La hoja para imprimir: un QR con su nombre por lugar activo (`?lugar=<id>`: solo ese)."""
    tambo = nucleo._tambo_del_request()
    uno = request.args.get("lugar", type=int)
    lista = [_con_etiqueta(l) for l in checklist.lugares(tambo) if l["activo"] and uno in (None, l["id"])]
    return render_template("checklist_etiquetas.html", lugares=lista, nombre_tambo=tambos.nombre_de(tambo))


@nucleo.app.get("/checklist/p/<codigo>")
def checklist_lugar_pagina(codigo: str):
    """Lo que abre el celular al escanear. El tambo sale del lugar, no de la dirección."""
    lugar = checklist.lugar_por_codigo(codigo)
    if lugar:
        nucleo._exigir_tambo_del_objeto(lugar["tambo"])
    return render_template("checklist_lugar.html", usuario=auth.usuario_actual(), codigo=codigo,
                           nombre=lugar["nombre"] if lugar else None), 200 if lugar else 404


@nucleo.app.get("/api/checklist/lugar/<codigo>")
def api_checklist_lugar(codigo: str):
    lugar = checklist.lugar_por_codigo(codigo)
    if not lugar:
        return jsonify({"error": "Esta etiqueta no es de ningún lugar."}), 404
    nucleo._exigir_tambo_del_objeto(lugar["tambo"])
    fecha = request.args.get("fecha") or datetime.date.today().isoformat()
    return jsonify({"lugar": {"nombre": lugar["nombre"], "activo": lugar["activo"],
                              "nombre_tambo": tambos.nombre_de(lugar["tambo"])},
                    "items": checklist.items_de_lugar(lugar["tambo"], lugar["id"]),
                    "ultima_visita": checklist.ultima_visita(lugar["id"]),
                    "recorrido": checklist.lugares_hoy(lugar["tambo"], fecha)})


@nucleo.app.post("/api/checklist/visita")
def api_checklist_visita():
    """Guarda una visita: multipart con el JSON en `datos` y las fotos en `foto_0`, `foto_1`, ..."""
    try:
        datos = json.loads(request.form.get("datos") or "{}")
    except ValueError:
        datos = None
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo de la visita no es JSON válido"}), 400
    ajena = _la_lleno_otra_persona(datos)
    if ajena:
        return ajena
    lugar = checklist.lugar_por_codigo(datos.get("codigo"))      # el tambo de una visita sale de la etiqueta
    if lugar:
        nucleo._exigir_tambo_del_objeto(lugar["tambo"])
    try:
        fotos = []
        for campo, archivo in request.files.items(multi=True):
            if not campo.startswith("foto_"):
                continue
            contenido = archivo.read()
            ext = checklist.validar_foto(archivo.filename or campo, archivo.mimetype, contenido)
            fotos.append((checklist.nombre_de_foto(ext), contenido))
        res = checklist.guardar_visita(
            codigo=datos.get("codigo"), usuario=auth.usuario_actual(), fecha=datos.get("fecha"),
            tomada_en=datos.get("tomada_en"), respuestas=datos.get("respuestas") or [], estado=datos.get("estado"),
            comentario=datos.get("comentario"), offline_id=datos.get("offline_id"), fotos=fotos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    lugar = checklist.lugar_por_codigo(datos.get("codigo"))
    res["recorrido"] = checklist.lugares_hoy(lugar["tambo"], datetime.date.today().isoformat())
    return jsonify(res)


@nucleo.app.get("/checklist/visita/foto/<int:foto_id>")
def checklist_foto_visita(foto_id: int):
    ruta = checklist.ruta_de_foto_visita(foto_id)
    if not ruta:
        return jsonify({"error": "No existe esa foto"}), 404
    nucleo._exigir_tambo_del_objeto(checklist.tambo_de_foto_visita(foto_id))
    carpeta, nombre = os.path.dirname(ruta[0]), ruta[1]
    return send_from_directory(carpeta, nombre)


# ---------------------------------------------------------------------------
# Bitácora de incidentes y reparaciones: la carga rápida de cualquier
# empleado, a cualquier hora, sin la agenda fija del Check-list. Mismo patrón
# de página propia + PWA + cola offline que /checklist/ (ver bitacora.py).
# ---------------------------------------------------------------------------
@nucleo.app.get("/bitacora/")
def bitacora_pagina():
    tambo = nucleo._tambo_del_request()
    return render_template("bitacora.html", usuario=auth.usuario_actual(),
                           rol=auth.rol_actual(), tambo=tambo, nombre_tambo=tambos.nombre_de(tambo))


@nucleo.app.get("/bitacora/manifest.webmanifest")
def bitacora_manifest():
    return jsonify({
        "name": "Bitácora del tambo", "short_name": "Bitácora",
        "start_url": "/bitacora/", "scope": "/bitacora/",
        "display": "standalone", "background_color": "#00131F", "theme_color": "#00131F",
        "icons": [{"src": "/static/img/logo.svg", "sizes": "any", "type": "image/svg+xml",
                   "purpose": "any"}],
    })


@nucleo.app.get("/bitacora/sw.js")
def bitacora_sw():
    """Service worker con scope /bitacora/ -- mismo motivo que checklist_sw:
    con scope "/" interceptaría la app principal."""
    js = """
const CACHE = 'bitacora-v1';
const SHELL = ['/bitacora/', '/bitacora/manifest.webmanifest'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (!url.pathname.startsWith('/bitacora/') || url.pathname.includes('/api/')) return;
  e.respondWith(
    fetch(e.request).then(r => {
      const copia = r.clone();
      caches.open(CACHE).then(c => c.put(e.request, copia));
      return r;
    }).catch(() => caches.match(e.request))
  );
});
"""
    return Response(js, mimetype="application/javascript")


@nucleo.app.get("/api/bitacora/abiertos")
def api_bitacora_abiertos():
    tambo = nucleo._tambo_del_request()
    return jsonify(bitacora.abiertos(tambo))


@nucleo.app.get("/api/bitacora/trabajos")
def api_bitacora_trabajos():
    """Reparaciones y mantenimientos de los últimos días: no quedan abiertos, se muestran aparte."""
    return jsonify(bitacora.trabajos_recientes(nucleo._tambo_del_request()))


@nucleo.app.post("/api/bitacora/registro")
def api_bitacora_guardar():
    """Guarda un registro nuevo. Llega como multipart en UNA sola pieza --el
    JSON en el campo `datos` y las fotos en `foto_0`, `foto_1`, ...-- mismo
    criterio que /api/checklist/corrida: del otro lado hay una cola que
    reintenta, y un registro a medias es peor que ninguno."""
    tambo = nucleo._tambo_del_request()
    try:
        datos = json.loads(request.form.get("datos") or "{}")
    except ValueError:
        return jsonify({"error": "El cuerpo del registro no es JSON válido"}), 400
    ajena = _la_lleno_otra_persona(datos)
    if ajena:
        return ajena

    fotos = []
    try:
        for campo, archivo in request.files.items(multi=True):
            if not campo.startswith("foto_"):
                continue
            contenido = archivo.read()
            ext = bitacora.validar_foto(archivo.filename or campo, archivo.mimetype, contenido)
            fotos.append((bitacora.nombre_de_foto(ext), contenido))

        res = bitacora.crear_registro(
            tambo=tambo, tipo=datos.get("tipo"), sector=datos.get("sector"),
            puesto=datos.get("puesto"), descripcion=datos.get("descripcion"),
            usuario=auth.usuario_actual(), fecha=datos.get("fecha"),
            offline_id=datos.get("offline_id"), fotos=fotos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(res)


@nucleo.app.post("/api/bitacora/registro/<int:registro_id>/resolver")
def api_bitacora_resolver(registro_id: int):
    nucleo._exigir_tambo_del_objeto(bitacora.tambo_de_registro(registro_id))
    if not bitacora.resolver(registro_id, auth.usuario_actual()):
        return jsonify({"error": "Ese registro no existe, ya estaba resuelto o no es un incidente."}), 400
    return jsonify({"ok": True})


@nucleo.app.get("/bitacora/foto/<int:foto_id>")
def bitacora_foto(foto_id: int):
    """Sirve una foto de la bitácora. Mismo criterio que checklist_foto: la
    ruta se arma SIEMPRE desde lo que hay en la base."""
    ruta = bitacora.ruta_de_foto(foto_id)
    if not ruta:
        return jsonify({"error": "No existe esa foto"}), 404
    nucleo._exigir_tambo_del_objeto(bitacora.tambo_de_foto(foto_id))
    carpeta, nombre = os.path.dirname(ruta[0]), ruta[1]
    return send_from_directory(carpeta, nombre)
