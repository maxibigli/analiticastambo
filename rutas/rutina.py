# -*- coding: utf-8 -*-
"""LactIA — rutas de «rutina». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import math
import os
import queue
import re
import shutil
import subprocess
import threading

import urllib.parse

from flask import Response, jsonify, request
import auth
import calificacion
import conciliacion
import configuracion_tambo
import db
import detallado
import devolucion
import devolucion_config
import dia_tambo
import flujos
import rebano
import rutina
import sala_convencional
import salas
import tambos
import unidades
import unidades_config

import app as nucleo


def _refresh_sin_id_async(tambo: str, fecha: str):
    """Ordeños sin NINGUNA lectura de collar ese día (`rutina.sql_sin_id`) --
    consulta aparte de la principal (`sql_rutina`), mismo patrón de caché
    async. Solo aplica a la rotativa: es donde se confirmó y midió el
    síntoma (ver `salas/rotativa.py::analizar_dia`); la convencional tiene su
    propia causa sin confirmar para el mismo % de identificación faltante y
    no se toca acá."""
    key = nucleo._clave(tambo, f"sin_id:{fecha}")

    def calcular():
        nucleo._cache_set(key, db.run_query(rutina.sql_sin_id(fecha), tambo=tambo,
                                      max_rows=rutina.MAX_FILAS_DIA))

    nucleo._de_fondo(key, calcular)


@nucleo.app.get("/api/rutina/calificacion")
@auth.requiere_rol("admin")
def api_rutina_calificacion():
    try:
        return jsonify(calificacion.para_pantalla(nucleo._tambo_del_request()))
    except ValueError as exc:       # sala sin implementar (robot)
        return jsonify({"error": str(exc)}), 400


@nucleo.app.post("/api/rutina/calificacion")
@auth.requiere_rol("admin")
def api_rutina_calificacion_guardar():
    """Guarda pesos, objetivo y tolerancias de la nota de rutina de este tambo (solo cuerpo JSON)."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "Se espera un cuerpo JSON."}), 400
    tambo = nucleo._tambo_del_request()
    try:
        calificacion.guardar(tambo, cuerpo)
        return jsonify(calificacion.para_pantalla(tambo))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@nucleo.app.get("/api/rutina/camaras")
def api_rutina_camaras():
    """Cámaras configuradas (nombre de sector + plantilla de link YA armada
    con los datos del NVR, ver configuracion_tambo.plantilla_camara), para el
    popover de "elegí una cámara" al hacer click en la línea de tiempo de una
    sesión. A propósito NO pasa por /api/configuracion (admin-only): un
    operario ve "rutina" pero no "configuracion" (ver auth.PAGINAS_POR_ROL) y
    tiene que poder abrir la cámara igual, sin el rol admin.

    OJO DE SEGURIDAD: la plantilla devuelta trae el usuario/contraseña del
    NVR ya insertados (sin ellos el link no sirve para nada) -- cualquiera con
    acceso a "Rutina de ordeño", incluido el operario, puede verlos. Mismo
    criterio ya aceptado por el tambo para la contraseña general de
    configuracion_tambo.py (ver el docstring del módulo): la comodidad de un
    click pesa más que ocultar una credencial que de todos modos hace falta
    para mirar la cámara."""
    tambo = nucleo._tambo_del_request()
    cfg = configuracion_tambo.config_de(tambo)
    camaras = cfg.get("camaras") or []
    salida = [{"nombre": c.get("nombre"),
               "url": configuracion_tambo.plantilla_camara(tambo, c.get("canal"))}
              for c in camaras]
    # Ventana alrededor del click (ver configuracion_tambo.CAMARA_SEG_*),
    # editable por tambo -- el frontend arma {INICIO}/{FIN} con esto, no con
    # un número fijo. `is None`, no `or`: 0 es un valor válido (sin margen)
    # y "0 or DEFECTO" lo pisaría con el de fábrica por tratarlo como vacío.
    seg_antes = cfg.get("camara_seg_antes")
    seg_despues = cfg.get("camara_seg_despues")
    return jsonify({
        "camaras": salida,
        "camara_seg_antes": seg_antes if seg_antes is not None else configuracion_tambo.CAMARA_SEG_ANTES_DEFECTO,
        "camara_seg_despues": seg_despues if seg_despues is not None else configuracion_tambo.CAMARA_SEG_DESPUES_DEFECTO,
    })


# Ruta al binario de ffmpeg -- no se asume que está en el PATH del sistema
# (verificado en la PC de desarrollo: no lo está). FFMPEG_PATH permite
# apuntar al .exe directo sin tener que tocar el PATH de Windows en
# SERVER-DELPRO. Mismo criterio que el resto de la app para todo lo que
# depende de la instalación de CADA máquina: variable de entorno, no una
# ruta hardcodeada (ver CLAUDE.md, sección Credenciales).
FFMPEG_PATH = os.environ.get("FFMPEG_PATH", "ffmpeg")
_FFMPEG_BOUNDARY = b"lactiaframe"


def _sin_clave(texto: str) -> str:
    """Saca el usuario y la contraseña de los links que ffmpeg repite en sus errores: ese texto va a la pantalla."""
    return re.sub(r"(\w+://)[^/\s]*@", r"\1***@", texto)


def _motivo_camara(salida: str, url: str) -> str:
    """El error de ffmpeg dicho para el tambo. `salida` es todo lo que ffmpeg escribió (vacío si no dijo nada)."""
    limpio = _sin_clave(salida).strip()      # antes de recortar: un link cortado al medio ya no se reconoce
    try:
        partes = urllib.parse.urlsplit(url)
        donde = f"{partes.hostname}, puerto {partes.port or 554}"
    except ValueError:
        donde = "la dirección cargada"
    bajo = limpio.lower()
    if "401" in bajo or "unauthorized" in bajo:
        motivo = "El grabador rechazó el usuario o la contraseña."
    elif "404" in bajo or "not found" in bajo:
        motivo = "El grabador contestó, pero no tiene ese canal o no hay grabación en ese momento."
    elif not limpio or ("connection to" in bajo and "failed" in bajo):
        motivo = (f"No se llega al grabador en {donde}. Revisá la IP y el puerto en Configuración, en «Cámaras», "
                  "y que este servidor tenga acceso a esa red.")
    else:
        motivo = "El grabador no mandó video. Puede que no haya grabación en ese momento."
    return motivo + (f" Detalle: {limpio[-300:]}" if limpio else "")


@nucleo.app.get("/api/rutina/camara_stream")
def api_rutina_camara_stream():
    """Reemite un link RTSP (armado por /api/rutina/camaras, ver
    plantilla_camara) como MJPEG por HTTP -- lo único que un navegador puede
    mostrar sin plugins. Ningún navegador reproduce rtsp:// directo; ffmpeg
    hace la conversión al vuelo, sin guardar nada en disco.

    VERIFICADO 09/09/2026 contra el Dahua real de producción (instalando
    ffmpeg 9.0.1 en la PC de desarrollo y probando el mismo pipeline
    stdout→cola→recorte de frames de acá abajo, sin pasar por Flask): 5
    frames JPEG reales de la cámara, con sus marcadores FFD8/FFD9 intactos.
    Ahí se encontró que "-stimeout" (usado en un intento anterior) ya no
    existe en ffmpeg moderno -- tira "Unrecognized option" y no arranca
    nada; el nombre actual es "-timeout" (ver más abajo).

    Un proceso de ffmpeg por pedido, sin cola ni límite de concurrencia (a
    diferencia de las consultas a DDM): no pega contra la misma SQL Express
    frágil, y el uso esperado es un operario mirando una cámara a la vez, no
    tráfico concurrente. Se mata el proceso apenas el navegador cierra la
    conexión (al cerrar la ventanita, ver el generador más abajo) para no
    dejar ffmpeg corriendo de fondo en una máquina que ya anda justa de
    recursos."""
    url = request.args.get("url")
    if not url:
        return jsonify({"error": "Falta el parámetro url"}), 400
    if not shutil.which(FFMPEG_PATH) and not os.path.isfile(FFMPEG_PATH):
        return jsonify({"error": f"No se encontró ffmpeg ({FFMPEG_PATH!r}). "
                                  "Instalalo y, si no queda en el PATH del sistema, "
                                  "seteá la variable de entorno FFMPEG_PATH con la ruta al .exe."}), 500

    proc = subprocess.Popen(
        [FFMPEG_PATH,
         "-rtsp_transport", "tcp",  # más confiable que UDP para esto -- menos frames rotos
         # 5s de timeout de conexión RTSP (en microsegundos). "-stimeout" (el
         # nombre viejo) YA NO EXISTE en ffmpeg moderno -- probado en la
         # práctica (09/09/2026, build 9.0.1 de winget): tira "Unrecognized
         # option" y no arranca nada. "-timeout" es el nombre actual.
         "-timeout", "5000000",
         "-i", url,
         "-an",                      # sin audio: no hace falta para revisar rutina, y es más liviano
         "-f", "mjpeg", "-q:v", "6", "-r", "8",
         "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )

    # `proc.stdout.read()` bloquea sin límite si el NVR no contesta -- el
    # "-timeout" de arriba debería cortarlo solo, pero no hay que confiar
    # SOLO en que ffmpeg lo respete (varía según versión/build). Un hilo
    # aparte hace la lectura bloqueante y la vuelca a una cola; `_proximo_frame`
    # espera con un tope (`TIMEOUT_SIN_DATOS_S`) -- si no llega NADA en ese
    # lapso, se da por muerta la conexión y se corta. Sin esto, un pedido
    # colgado se queda ocupando un worker de Waitress para siempre, y con
    # pocos workers eso frena el resto de la app entera, no solo la ventanita
    # (bug real, reportado 09/09/2026: "queda pegado y bloquea todo").
    TIMEOUT_SIN_DATOS_S = 8
    cola: "queue.Queue[bytes]" = queue.Queue(maxsize=64)
    stderr_lineas: list[str] = []

    def leer_stdout():
        try:
            while True:
                trozo = proc.stdout.read(4096)
                cola.put(trozo)
                if not trozo:
                    break
        except Exception as exc:  # noqa: BLE001
            nucleo._registrar("leer_stdout", exc)
            cola.put(b"")

    def leer_stderr():
        # Para poder devolver el motivo REAL cuando ffmpeg no da ningún frame
        # (antes se descartaba con DEVNULL y solo quedaba adivinar entre "no
        # está instalado" / "no llega a la red" / nada más específico).
        # 60 líneas alcanzan de sobra: el cartel de versión son ~15 y el
        # error real aparece enseguida después.
        try:
            for _ in range(60):
                linea = proc.stderr.readline()
                if not linea:
                    break
                stderr_lineas.append(linea.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=leer_stdout, daemon=True).start()
    threading.Thread(target=leer_stderr, daemon=True).start()

    buffer = b""

    def proximo_frame():
        """Un frame JPEG completo (bytes, con sus propios FFD8/FFD9 -- ver
        más abajo por qué), o None si se agotó el tiempo sin datos o ffmpeg
        cerró sin dar nada más. Se llama tanto ANTES de decidir la respuesta
        (para no mandar un 200 vacío si en realidad falló) como DESPUÉS, ya
        en el generador, para cada frame siguiente."""
        nonlocal buffer
        while True:
            # ffmpeg con "-f mjpeg" larga frames JPEG crudos, sin envolver --
            # cada uno se reconoce por sus propios marcadores FFD8 (inicio) /
            # FFD9 (fin).
            inicio = buffer.find(b"\xff\xd8")
            fin = buffer.find(b"\xff\xd9", inicio + 2) if inicio != -1 else -1
            if inicio != -1 and fin != -1:
                frame = buffer[inicio:fin + 2]
                buffer = buffer[fin + 2:]
                return frame
            try:
                trozo = cola.get(timeout=TIMEOUT_SIN_DATOS_S)
            except queue.Empty:
                return None
            if not trozo:
                return None
            buffer += trozo

    # Se espera el PRIMER frame antes de devolver nada: si no llega, se puede
    # todavía contestar un error de verdad (con el motivo real de ffmpeg) en
    # vez de un 200 "exitoso" con el cuerpo vacío -- una vez que arranca la
    # respuesta multipart no se puede cambiar de código de estado.
    primer_frame = proximo_frame()
    if primer_frame is None:
        proc.kill()
        proc.wait()
        return jsonify({"error": _motivo_camara("".join(stderr_lineas), url)}), 502

    def generar():
        try:
            frame = primer_frame
            while frame is not None:
                yield (b"--" + _FFMPEG_BOUNDARY + b"\r\n"
                       b"Content-Type: image/jpeg\r\n"
                       b"Content-Length: " + str(len(frame)).encode() + b"\r\n\r\n"
                       + frame + b"\r\n")
                frame = proximo_frame()
        finally:
            # Se ejecuta al terminar solo, si el navegador cierra la conexión
            # a mitad de camino (Werkzeug cierra el generador, lo que dispara
            # este finally), o si se cortó por el timeout de arriba -- ffmpeg
            # no debe quedar corriendo de más en ningún caso.
            proc.kill()
            proc.wait()

    return Response(generar(),
                     mimetype=f"multipart/x-mixed-replace; boundary={_FFMPEG_BOUNDARY.decode()}")


@nucleo.app.get("/api/rutina/grupos")
def api_rutina_grupos():
    """Grupos activos hoy (con cantidad de animales), para el selector de
    'qué grupos incluir' en el análisis de rutina."""
    tambo = nucleo._tambo_del_request()
    data = nucleo._run_consulta("rutina_grupos", tambo, salas.de(tambo).sql_grupos())
    return jsonify(data)


@nucleo.app.get("/api/rutina")
def api_rutina():
    """Análisis de rutina de ordeño (identificación → colocación → retiro) de
    un día completo, separado en sesiones y puntuado 0-100%."""
    tambo = nucleo._tambo_del_request()
    grupos = nucleo._grupos_de_request(tambo)
    fecha = request.args.get("fecha")
    if not fecha:
        kpis = nucleo._kpis(tambo)
        if not kpis or not kpis.get("fecha_dato"):
            return nucleo._sin_fecha_por_defecto(tambo, kpis, "Elegí una fecha.")
        fecha = str(kpis["fecha_dato"])[:10]
    try:
        fecha = rutina.validar_fecha(fecha)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    key = nucleo._clave(tambo, f"rutina:{fecha}")
    data, fresh = nucleo._cache_get(key, allow_stale=True)
    if data is None:
        nucleo._refresh_rutina_async(tambo, fecha)
        return nucleo._esperando(key, "Calculando rutina de ordeño…")
    if not fresh:
        nucleo._refresh_rutina_async(tambo, fecha)

    identificacion_pct = nucleo._identificacion_pct_de(tambo, fecha, fecha, fecha)
    try:
        resultado = salas.de(tambo).analizar_dia(tambo, data["columns"], data["rows"], fecha,
                                                 grupos, calificacion.pesos_guardados(tambo),
                                                 max_sesiones=nucleo._max_sesiones(tambo),
                                                 nombres=nucleo._nombres_grupos(tambo),
                                                 umbral_prep_s=nucleo._umbral_prep_guardado(tambo),
                                                 identificacion_pct=identificacion_pct)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 500
    resultado["incompleto"] = data.get("truncated", False)
    resultado["aviso_rodeos"] = nucleo._aviso_rodeos(tambo, grupos)
    # Ordeños sin NINGUNA lectura de collar (ver rutina.sql_sin_id): invisibles
    # para `sql_rutina` a propósito (no hay tramo identificación→colocación
    # que puntuar), pero el tambo necesita verlos para investigar la causa, no
    # solo el % agregado. Solo rotativa (ver _refresh_sin_id_async); se asigna
    # cada uno a SU sesión por ventana de horario, igual que ya se separan las
    # sesiones del día en `_separar_sesiones`.
    if tambos.tipo_sala(tambo) == "rotativa" and resultado.get("sesiones"):
        sin_id_key = nucleo._clave(tambo, f"sin_id:{fecha}")
        sin_id_data, _ = nucleo._cache_get(sin_id_key, allow_stale=True)
        if sin_id_data is None:
            _refresh_sin_id_async(tambo, fecha)
            # A diferencia de la consulta principal (que responde 202
            # "calentando" y el frontend reintenta solo), esta va aparte y
            # SÍ devuelve 200 con la sesión ya armada -- para no bloquear
            # toda la pantalla por un dato secundario. Pero eso dejaba al
            # frontend sin forma de saber que tenía que reintentar, y
            # "sin identificar" quedaba pegado en 0 hasta que el usuario
            # recargaba a mano (reportado 09/09/2026). Esta bandera es la
            # señal para que reintente solo, ver cargarRutina en index.html.
            resultado["sin_id_pendiente"] = True
        else:
            # `db.run_query` ya devuelve las fechas como string ISO (ver
            # db._to_jsonable), así que comparan cronológicamente con `<`/`<=`
            # tal cual, sin volver a parsear -- mismo truco que ya usa
            # `s["inicio"]`/`s["fin"]`, que salen igual de `_analizar_sesion`.
            for s in resultado["sesiones"]:
                s["sin_lectura"] = [
                    {"puesto": r[0], "rp": r[1], "hora_coloc": r[2], "hora_fin": r[3], "hora": r[4]}
                    for r in sin_id_data["rows"] if s["inicio"] <= r[4] < s["fin"]]
    return jsonify(resultado)


EVOLUCION_DIAS_DEFECTO = 365      # rango por defecto si no se pide uno explícito
EVOLUCION_MAX_PUNTOS = 60         # tope de muestras: a más rango, intervalo más grande


@nucleo.app.get("/api/rutina/evolucion")
@auth.requiere_rol("admin")
def api_rutina_evolucion():
    """Evolución del score de rutina en un rango de fechas: si el rango es
    corto se muestra día por día, si es largo se muestrea (mismo intervalo en
    días, tope ~60 puntos) para no lanzar cientos de consultas pesadas. Cada
    punto reutiliza el mismo caché por fecha que /api/rutina y se completa
    progresivamente en segundo plano."""
    tambo = nucleo._tambo_del_request()
    grupos = nucleo._grupos_de_request(tambo)

    hasta = request.args.get("hasta")
    if hasta:
        try:
            hasta = rutina.validar_fecha(hasta)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        fecha_fin = datetime.datetime.strptime(hasta, "%Y-%m-%d")
    else:
        kpis = nucleo._kpis(tambo)
        if not kpis or not kpis.get("fecha_dato"):
            return nucleo._sin_fecha_por_defecto(tambo, kpis, "Elegí la fecha «Hasta» y tocá «Aplicar».")
        fecha_fin = datetime.datetime.strptime(str(kpis["fecha_dato"])[:10], "%Y-%m-%d")

    desde = request.args.get("desde")
    if desde:
        try:
            desde = rutina.validar_fecha(desde)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        fecha_ini = datetime.datetime.strptime(desde, "%Y-%m-%d")
    else:
        fecha_ini = fecha_fin - datetime.timedelta(days=EVOLUCION_DIAS_DEFECTO)

    if fecha_ini > fecha_fin:
        fecha_ini, fecha_fin = fecha_fin, fecha_ini

    total_dias = (fecha_fin - fecha_ini).days
    intervalo_dias = max(1, math.ceil((total_dias + 1) / EVOLUCION_MAX_PUNTOS))
    fechas, f = [], fecha_fin
    while f >= fecha_ini:
        fechas.append(f.strftime("%Y-%m-%d"))
        f -= datetime.timedelta(days=intervalo_dias)
    fechas.reverse()

    tope = nucleo._max_sesiones(tambo)
    nombres_grupos = nucleo._nombres_grupos(tambo)
    pesos, umbral_prep_s = calificacion.pesos_guardados(tambo), nucleo._umbral_prep_guardado(tambo)
    # Un solo caché de identificación para TODO el rango (no uno por fecha):
    # `sql_identificacion` ya trae un renglón por día, así que alcanza con
    # pedirla una vez — ver `_identificacion_pct_de`.
    rango_desde, rango_hasta = (fechas[0], fechas[-1]) if fechas else (None, None)
    puntos, sesiones_todas, lanzadas, dias_incompletos, con_fallo = [], [], 0, [], []
    for fecha in fechas:
        data, _ = nucleo._cache_get(nucleo._clave(tambo, f"rutina:{fecha}"), allow_stale=True, ttl=nucleo.EVOLUCION_TTL_S)
        if data is None:
            fallo = nucleo._fallo_de(nucleo._clave(tambo, f"rutina:{fecha}"))
            if fallo:
                con_fallo.append(fallo)
            elif lanzadas < 3:  # de a poco: es un solo SQL Express compartido
                nucleo._refresh_rutina_async(tambo, fecha)
                lanzadas += 1
            continue
        if data.get("truncated"):
            dias_incompletos.append(fecha)
        identificacion_pct = nucleo._identificacion_pct_de(tambo, rango_desde, rango_hasta, fecha)
        try:
            punto = salas.de(tambo).resumen_dia(tambo, data["columns"], data["rows"], fecha, grupos, pesos,
                                                max_sesiones=tope, nombres=nombres_grupos,
                                                umbral_prep_s=umbral_prep_s,
                                                identificacion_pct=identificacion_pct)
        except Exception as exc:  # noqa: BLE001
            nucleo._registrar("api_rutina_evolucion", exc)
            punto = None
        if punto:
            sesiones_todas.extend(punto.pop("detalle_sesiones"))
            puntos.append(punto)

    listas = sum(1 for f in fechas
                 if nucleo._cache_get(nucleo._clave(tambo, f"rutina:{f}"), allow_stale=True, ttl=nucleo.EVOLUCION_TTL_S)[0] is not None)
    if con_fallo and len(con_fallo) == len(fechas):
        return jsonify({"error": con_fallo[0]}), 503
    aviso = " ".join(t for t in (nucleo._aviso_rodeos(tambo, grupos), f"{len(con_fallo)} fecha(s) sin leer. {con_fallo[0]}" if con_fallo else None) if t)
    return jsonify({
        "puntos": puntos, "sesiones": sesiones_todas, "desde": fechas[0] if fechas else None,
        "hasta": fechas[-1] if fechas else None, "intervalo_dias": intervalo_dias,
        "total_puntos": len(fechas), "listas": listas, "calculando": listas + len(con_fallo) < len(fechas),
        "dias_incompletos": dias_incompletos, "aviso_rodeos": aviso or None,
    })


def _refresh_rendimiento_async(tambo, desde, hasta):
    key = f"{tambo}:rendimiento:{desde.isoformat()}:{hasta.isoformat()}"

    def calcular():
        nucleo._cache_set(key, nucleo._traer_rendimiento(tambo, desde, hasta))

    nucleo._de_fondo(key, calcular)


@nucleo.app.get("/api/rutina/rendimiento")
@auth.requiere_rol("admin")
def api_rutina_rendimiento():
    """"Rendimiento Sala": throughput de la rotativa por sesión, para un
    rango de fechas elegible — rotaciones, ordeños/hora, producción,
    identificados/desconocidos. Réplica gráfica del reporte denso de DelPro."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=6))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > rutina.RANGO_RENDIMIENTO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {rutina.RANGO_RENDIMIENTO_MAX_DIAS} días "
                                 "(la consulta escanea todas las visitas)."}), 400

    key = f"{tambo}:rendimiento:{desde.isoformat()}:{hasta.isoformat()}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=nucleo.RENDIMIENTO_CACHE_TTL_S)
    if data is None:
        _refresh_rendimiento_async(tambo, desde, hasta)
        return nucleo._esperando(key, "Calculando rendimiento de sala…")
    if not fresh:
        _refresh_rendimiento_async(tambo, desde, hasta)

    visitas, ident = data["visitas"], data.get("ident")
    sesiones = salas.de(tambo).analizar_rendimiento(tambo, visitas["columns"], visitas["rows"],
                                                    desde.isoformat(), hasta.isoformat(),
                                                    max_sesiones=nucleo._max_sesiones(tambo),
                                                    nombres=nucleo._nombres_grupos(tambo),
                                                    grupos_ordene=nucleo._grupos_ordene(tambo))
    # None = esta sala no calcula identificación, o la consulta falló: el
    # frontend muestra "no disponible" en vez de un 100% que no midió nada.
    # Dispatch por sala: la consulta y las columnas que arma cada una son
    # distintas (`salas.convencional.sql_identificacion` separa sin_lectura de
    # desconocido; `rutina.sql_identificacion` no) — un `armar_identificacion`
    # fijo rompía con KeyError en cuanto la convencional dejó de mandar `None`.
    identificacion = (salas.de(tambo).armar_identificacion(ident["columns"], ident["rows"])
                      if ident else None)
    return jsonify({"desde": desde.isoformat(), "hasta": hasta.isoformat(), "sesiones": sesiones,
                    "identificacion": identificacion,
                    "truncated": visitas.get("truncated", False)})


@nucleo.app.get("/api/rutina/resumen_dia")
@auth.requiere_rol("admin")
def api_rutina_resumen_dia():
    """Réplica del reporte "Rendimiento de Ordeño" de DelPro para UN día:
    una fila por grupo (ordeños, producción, velocidad, tiempos, retiradas)
    más los totales (identificación, ocupación) y, además, `sesiones`: una
    fila por sesión de ordeño de ese día (rotaciones, horas, producción, igual
    que la tabla densa "por sala/fecha/sesión" del reporte de DelPro). Mismo
    caché que /api/rutina/rendimiento (mismas visitas, pidiendo
    desde=hasta=fecha) — no es una consulta nueva."""
    tambo = nucleo._tambo_del_request()
    try:
        fecha = (datetime.datetime.strptime(request.args["fecha"], "%Y-%m-%d").date()
                 if request.args.get("fecha") else nucleo._ultimo_dia_datos(tambo))
    except ValueError:
        return jsonify({"error": "Fecha inválida (se espera AAAA-MM-DD)."}), 400

    key = f"{tambo}:rendimiento:{fecha.isoformat()}:{fecha.isoformat()}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=nucleo.RENDIMIENTO_CACHE_TTL_S)
    if data is None:
        _refresh_rendimiento_async(tambo, fecha, fecha)
        return nucleo._esperando(key, "Calculando rendimiento de ordeño…")
    if not fresh:
        _refresh_rendimiento_async(tambo, fecha, fecha)

    visitas = data["visitas"]
    resumen = salas.de(tambo).resumen_grupos_dia(tambo, visitas["columns"], visitas["rows"],
                                                 fecha.isoformat(),
                                                 grupos_ordene=nucleo._grupos_ordene(tambo),
                                                 nombres=nucleo._nombres_grupos(tambo))
    sesiones = salas.de(tambo).analizar_rendimiento(tambo, visitas["columns"], visitas["rows"],
                                                    fecha.isoformat(), fecha.isoformat(),
                                                    max_sesiones=nucleo._max_sesiones(tambo),
                                                    nombres=nucleo._nombres_grupos(tambo),
                                                    grupos_ordene=nucleo._grupos_ordene(tambo))
    return jsonify({"fecha": fecha.isoformat(), "sesiones": sesiones, **resumen})


# --- Devolución semanal de la rutina de ordeño -------------------------------
# El cálculo es `devolucion.py` (puro) y lo que carga el tambo, `devolucion_config.py`. Acá se guardan los ordeños crudos
# de cada semana (lunes a domingo, con márgenes) y se calcula en cada pedido: así un nombre o un imprevisto recién
# guardado se ve sin volver a la base.
DEVOLUCION_CACHE_TTL_S = 900
DEVOLUCION_SEMANAS_GUARDADAS = 4          # por tambo: cada una son decenas de miles de ordeños en memoria
_errores_devolucion: dict[str, str] = {}  # consulta que falló sin tener nada guardado: se informa una vez


def _ultimo_dia_devolucion(tambo: str) -> datetime.date:
    """El último día completo, para saber qué semana mostrar sin que la pidan. Va aparte de `_ultimo_dia_datos` (el del
    Tablero) y se vuelve a leer cada `DEVOLUCION_CACHE_TTL_S`: así la semana nueva aparece sola. Se podrían unir."""
    def traer():
        # Con el rebaño declarado del tambo: sin él se deduce de una tabla que una sala en espina no tiene.
        data = db.run_query(conciliacion.sql_dias_animaldaily(rebano.por_defecto(tambo)), tambo=tambo, max_rows=60)
        return {"fecha": conciliacion.ultimo_dia_completo(data)["fecha"]}

    try:
        fecha = nucleo._cache_o_traer(f"{tambo}:devolucion_ultimo_dia", DEVOLUCION_CACHE_TTL_S, traer)["fecha"]
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("_ultimo_dia_devolucion", exc)
        fecha = None
    return datetime.date.fromisoformat(str(fecha)[:10]) if fecha else datetime.date.today()


def _semana_devolucion(tambo: str) -> datetime.date:
    """El lunes de la semana pedida en `?semana=` (sirve cualquier día de ella); sin pedirla, la última completa."""
    texto = request.args.get("semana", "")
    if not texto:
        return devolucion.semana_defecto(_ultimo_dia_devolucion(tambo))
    dia = datetime.date.fromisoformat(texto)
    if not 2000 <= dia.year <= 2100:
        raise ValueError(texto)
    return dia - datetime.timedelta(days=dia.weekday())


def _clave_devolucion(tambo: str, lunes: datetime.date) -> str:
    return f"{tambo}:devolucion:{lunes.isoformat()}"


def _refrescar_devolucion(tambo: str, lunes: datetime.date, en_uso: set):
    """Trae en segundo plano los ordeños de una semana. `en_uso`: las claves del pedido, que no se sueltan al hacer
    lugar."""
    clave = _clave_devolucion(tambo, lunes)
    with nucleo._cache_lock:
        if clave in nucleo._refreshing:
            return
        nucleo._refreshing.add(clave)

    def worker():
        try:
            domingo = lunes + datetime.timedelta(days=6)
            data = db.run_query(salas.de(tambo).sql_devolucion(lunes.isoformat(), domingo.isoformat()),
                                tambo=tambo, max_rows=rutina.MAX_FILAS_DIA * 9)
            nucleo._cache_set(clave, data)
            prefijo = f"{tambo}:devolucion:"
            with nucleo._cache_lock:
                _errores_devolucion.pop(clave, None)
                guardadas = [k for k in nucleo._cache if k.startswith(prefijo)]
                prescindibles = sorted((k for k in guardadas if k not in en_uso), key=lambda k: nucleo._cache[k][0])
                for k in prescindibles[:max(0, len(guardadas) - DEVOLUCION_SEMANAS_GUARDADAS)]:
                    del nucleo._cache[k]
        except Exception as exc:  # noqa: BLE001
            with nucleo._cache_lock:
                if clave not in nucleo._cache:
                    _errores_devolucion[clave] = str(exc)
            nucleo._registrar(clave, exc)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(clave)

    threading.Thread(target=worker, daemon=True).start()


def _semanas_devolucion(tambo: str, lunes: list):
    """`(datos de cada semana pedida, actualizando, None)`: `actualizando` es True si alguna estaba vencida (se muestra
    lo guardado mientras se vuelve a leer). Mientras falte alguna, `(None, False, respuesta)`: 202 «calculando», o 502 si
    su consulta falló (el pedido siguiente vuelve a probar)."""
    claves = [_clave_devolucion(tambo, d) for d in lunes]
    leidas = [nucleo._cache_get(c, allow_stale=True, ttl=DEVOLUCION_CACHE_TTL_S) for c in claves]
    with nucleo._cache_lock:
        errores = [_errores_devolucion.pop(c) for c, (data, _) in zip(claves, leidas)
                   if data is None and c in _errores_devolucion]
    if errores:
        return None, False, (jsonify({"error": f"No se pudo leer la base de datos: {errores[0]}"}), 502)
    for dia, (data, fresca) in zip(lunes, leidas):
        if data is None or not fresca:
            _refrescar_devolucion(tambo, dia, set(claves))
    if any(data is None for data, _ in leidas):
        return None, False, (jsonify({"calentando": True, "semana": lunes[-1].isoformat(),
                                      "mensaje": "Leyendo los ordeños de la semana…"}), 202)
    return [data for data, _ in leidas], not all(fresca for _, fresca in leidas), None


def _por_lado_devolucion(tambo: str, sala: str) -> int:
    return sala_convencional.configuracion(tambo)["puestos_por_lado"] if sala == "convencional" else 0


@nucleo.app.get("/api/rutina/devolucion")
@auth.requiere_rol("admin")
def api_rutina_devolucion():
    """«Devolución semanal»: vacas por hora por turno y día, bretes o vueltas, fases contra los objetivos del tambo y
    operarios de fosa por sector, de una semana contra la anterior (ver `devolucion.analizar_semana`)."""
    tambo = nucleo._tambo_del_request()
    try:
        lunes = _semana_devolucion(tambo)
    except ValueError:
        return jsonify({"error": "Semana inválida (se espera AAAA-MM-DD)."}), 400
    datos, actualizando, espera = _semanas_devolucion(tambo, [lunes - datetime.timedelta(days=7), lunes])
    if espera:
        return espera
    anterior, actual = datos
    sala = tambos.tipo_sala(tambo)
    cfg, problema = devolucion_config.leer(tambo)
    resultado = devolucion.analizar_semana(
        devolucion.preparar(actual["columns"], actual["rows"]),
        devolucion.preparar(anterior["columns"], anterior["rows"]),
        lunes, sala, cfg, _por_lado_devolucion(tambo, sala),
        cortada=bool(actual.get("truncated") or anterior.get("truncated")))
    return jsonify({**resultado, "problema_config": problema, "actualizando": actualizando})


@nucleo.app.get("/api/rutina/devolucion/turno")
@auth.requiere_rol("admin")
def api_rutina_devolucion_turno():
    """Un turno de la semana, brete por brete y vaca por vaca (solo la sala en espina)."""
    tambo = nucleo._tambo_del_request()
    if tambos.tipo_sala(tambo) != "convencional":
        return jsonify({"error": "El detalle por brete es de la sala en espina."}), 404
    try:
        lunes = _semana_devolucion(tambo)
    except ValueError:
        return jsonify({"error": "Semana inválida (se espera AAAA-MM-DD)."}), 400
    # Las mismas dos semanas que la pantalla: de ellas salen las horas que numeran los turnos.
    datos, _, espera = _semanas_devolucion(tambo, [lunes - datetime.timedelta(days=7), lunes])
    if espera:
        return espera
    cfg, _ = devolucion_config.leer(tambo)
    anterior, actual = (devolucion.preparar(d["columns"], d["rows"]) for d in datos)
    pedido = request.args.get("turno", "")
    turno = next((t for t in devolucion.turnos(actual, "convencional", cfg["dia_arranca"], referencia=anterior)
                  if t["id"] == pedido), None)
    if turno is None:
        return jsonify({"error": "Ese turno no está en la semana."}), 404
    por_lado = _por_lado_devolucion(tambo, "convencional")
    return jsonify({"turno": pedido, "bretes": devolucion.detalle_turno(turno, por_lado, cfg["sectores"])})


@nucleo.app.get("/api/rutina/devolucion/config")
@auth.requiere_rol("admin")
def api_rutina_devolucion_config():
    tambo = nucleo._tambo_del_request()
    sala = tambos.tipo_sala(tambo)
    cfg, problema = devolucion_config.leer(tambo)
    return jsonify({"config": cfg, "problema": problema, "sala": sala, "por_lado": _por_lado_devolucion(tambo, sala)})


def _guardar_en_devolucion(guardar):
    """Los POST de la devolución: solo cuerpo JSON; `guardar(tambo, cuerpo)` devuelve la configuración que quedó."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "Se espera un cuerpo JSON."}), 400
    try:
        return jsonify({"config": guardar(nucleo._tambo_del_request(), cuerpo)})
    except devolucion_config.ArchivoDanado as exc:
        return jsonify({"error": str(exc)}), 409
    except devolucion_config.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400


@nucleo.app.post("/api/rutina/devolucion/config")
@auth.requiere_rol("admin")
def api_rutina_devolucion_config_guardar():
    return _guardar_en_devolucion(lambda tambo, c: devolucion_config.guardar(tambo, c.get("cambios")))


@nucleo.app.post("/api/rutina/devolucion/imprevisto")
@auth.requiere_rol("admin")
def api_rutina_devolucion_imprevisto():
    """Marca o saca a mano el imprevisto de un turno (`imprevisto` null: vuelve a lo automático)."""
    return _guardar_en_devolucion(lambda tambo, c: devolucion_config.marcar_imprevisto(
        tambo, c.get("turno"), c.get("imprevisto"), c.get("nota") or ""))


# --- Análisis por unidad de ordeño ------------------------------------------
# El cálculo es `unidades.py` (puro) y lo que se ajusta, `unidades_config.py`. Se guarda el armado por día, unidad y
# puesto de una ventana de al menos dos semanas, y el puntaje se calcula en cada pedido: así otras fechas dentro de esa
# ventana, o un peso recién cambiado, no vuelven a la base.
UNIDADES_CACHE_TTL_S = 900
UNIDADES_DIAS = 7                  # lo que se muestra sin pedir fechas
UNIDADES_MAX_DIAS = 28


def _fechas_unidades(tambo: str) -> tuple:
    """`(desde, hasta)` pedidos; sin pedirlos, los últimos `UNIDADES_DIAS` días completos."""
    textos = request.args.get("desde", ""), request.args.get("hasta", "")
    try:
        desde, hasta = (datetime.date.fromisoformat(t) if t else None for t in textos)
    except ValueError:
        raise ValueError("Fecha inválida (se espera AAAA-MM-DD).") from None
    # Antes de hacer cuentas con ellas: una fecha del año 1 se sale del calendario al restarle días.
    if any(d is not None and not 2000 <= d.year <= 2100 for d in (desde, hasta)):
        raise ValueError("Fecha fuera de rango.")
    hasta = hasta or _ultimo_dia_devolucion(tambo)
    desde = desde or hasta - datetime.timedelta(days=UNIDADES_DIAS - 1)
    if desde > hasta:
        raise ValueError("La fecha de inicio es posterior a la de fin.")
    if (hasta - desde).days >= UNIDADES_MAX_DIAS:
        raise ValueError(f"Se pueden ver hasta {UNIDADES_MAX_DIAS} días por vez.")
    return desde, hasta


@nucleo.app.get("/api/rutina/unidades")
@auth.requiere_rol("admin")
def api_rutina_unidades():
    """«Unidades»: puntaje de cada unidad de ordeño (incidentes, flujos y leche, contra la unidad típica y por vaca), el
    detalle de cada una, el mapa por día y, en la espina, cada lado (ver `unidades.analizar`)."""
    tambo = nucleo._tambo_del_request()
    try:
        desde, hasta = _fechas_unidades(tambo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    sala = tambos.tipo_sala(tambo)
    cfg, problema = unidades_config.leer(tambo, sala)
    lados, por_lado = nucleo._forma_unidades(tambo, sala)
    ventana_desde = min(desde, hasta - datetime.timedelta(days=nucleo.UNIDADES_VENTANA_MIN - 1))
    clave = nucleo._clave_unidades(tambo, ventana_desde, hasta, sala, lados, por_lado, cfg["compartidas"])
    if request.args.get("reintentar"):                    # lo pidió una persona: no espera
        with nucleo._cache_lock:
            nucleo._fallos.pop(clave, None)
            nucleo._motivos.pop(clave, None)
            nucleo._errores_unidades.pop(clave, None)
    datos, fresca = nucleo._cache_get(clave, allow_stale=True, ttl=UNIDADES_CACHE_TTL_S)
    esperar = nucleo._en_espera(clave)                           # falló dos veces seguidas: no se insiste por un rato
    if datos is None:
        with nucleo._cache_lock:
            error = nucleo._errores_unidades.get(clave) if esperar else nucleo._errores_unidades.pop(clave, None)
        if error or esperar:
            motivo = (error or "la lectura falló").rstrip(". ")
            luego = " Se vuelve a probar en unos minutos." if esperar else ""
            return jsonify({"error": f"No se pudo leer la base de datos: {motivo}.{luego}"}), 502
    if (datos is None or not fresca) and not esperar:
        nucleo._refrescar_unidades(tambo, clave, ventana_desde, hasta, sala, lados, por_lado, cfg["compartidas"])
    fechas = {"desde": desde.isoformat(), "hasta": hasta.isoformat()}
    if datos is None:
        return jsonify({"calentando": True, **fechas, "mensaje": "Leyendo los ordeños de esos días…"}), 202
    resultado = unidades.analizar(datos["agregado"], ventana_desde, desde, hasta, cfg)
    if datos["truncado"]:
        resultado["avisos"].append("La base devolvió demasiadas filas: faltan ordeños en el análisis. Pedí menos días.")
    with nucleo._cache_lock:
        fallo = clave in nucleo._errores_unidades
    if fallo:
        resultado["avisos"].append("No se pudo actualizar desde la base: lo que se ve se leyó el "
                                   f"{nucleo._fecha_y_hora(datos['leido'])}.")
    return jsonify({**resultado, **fechas, "problema_config": problema,
                    "actualizando": not fresca and not nucleo._en_espera(clave)})


@nucleo.app.get("/api/rutina/unidades/config")
@auth.requiere_rol("admin")
def api_rutina_unidades_config():
    tambo = nucleo._tambo_del_request()
    sala = tambos.tipo_sala(tambo)
    cfg, problema = unidades_config.leer(tambo, sala)
    lados, por_lado = nucleo._forma_unidades(tambo, sala)
    medidas = unidades.medidas_de(sala)
    limites = [{"medida": m, "nombre": medidas[m]["nombre"], "fabrica": v} for m, v in unidades.limites_defecto(sala).items()]
    return jsonify({"config": cfg, "problema": problema, "sala": sala, "lados": lados, "por_lado": por_lado,
                    "factores": unidades.factores_de(sala), "medidas": medidas,
                    "min_ordenos_fabrica": unidades.MIN_ORDENOS,
                    # Lo de «Unidades con fallas» (⚙ Configuración › Ordeño en vivo): los de fábrica, para mostrarlos.
                    "limites": limites, "puntaje_corte_fabrica": unidades.PUNTAJE_CORTE,
                    "dias_fabrica": unidades.DIAS_VIVO, "dias_rango": list(unidades.DIAS_VIVO_RANGO),
                    "min_sucesos": unidades.MIN_SUCESOS, "min_datos": unidades.MIN_DATOS})


@nucleo.app.post("/api/rutina/unidades/config")
@auth.requiere_rol("admin")
def api_rutina_unidades_config_guardar():
    """Guarda lo que se ajusta de las unidades de ordeño (ver `unidades_config.py`): solo cuerpo JSON."""
    cuerpo = nucleo._cuerpo_json_o_400()
    if cuerpo is None:
        return jsonify({"error": "Se espera un cuerpo JSON."}), 400
    tambo = nucleo._tambo_del_request()
    try:
        cfg = unidades_config.guardar(tambo, tambos.tipo_sala(tambo), cuerpo.get("cambios"))
    except unidades_config.ArchivoDanado as exc:
        return jsonify({"error": str(exc)}), 409
    except unidades_config.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"config": cfg})


# --- Análisis detallado: los valores de DelPro, vuelta por vuelta ------------
# Se guarda cada día ya analizado: sirve para verlo y para lo habitual de los días siguientes. La comparación va en otro hilo, de
# a un día, para que el ordeño elegido se vea sin esperarla y entre día y día pasen las demás consultas.
DETALLADO_TTL_S = 900
DETALLADO_TTL_COMPARADO_S = 6 * 3600        # los días anteriores ya están cerrados
DETALLADO_DIAS_GUARDADOS = 24               # por tambo
_tablas_con_manual: dict[str, tuple] = {}   # tambo -> dónde tiene `ManualID` (estructural: no cambia)


def _clave_detallado(tambo: str, dia: datetime.date) -> str:
    return nucleo._clave(tambo, f"detallado:{dia}")


def _leer_detallado(tambo: str, dia: datetime.date) -> None:
    """Lee y analiza un día, y lo deja en el caché."""
    sala, texto = salas.de(tambo), dia.isoformat()
    if sala.SQL_COLUMNAS_DETALLADO and tambo not in _tablas_con_manual:
        _tablas_con_manual[tambo] = tuple(f[0] for f in db.run_query(sala.SQL_COLUMNAS_DETALLADO, tambo=tambo)["rows"])
    data = db.run_query(sala.sql_detallado(texto, texto, _tablas_con_manual.get(tambo, ())), tambo=tambo,
                        max_rows=rutina.MAX_FILAS_DIA)
    sesiones = detallado.analizar_dia(data["columns"], data["rows"], texto, tambos.tipo_sala(tambo),
                                      nucleo._max_sesiones(tambo), nucleo._nombres_grupos(tambo), dia_tambo.hora(tambo))
    nucleo._cache_set(_clave_detallado(tambo, dia), {"sesiones": sesiones, "truncado": bool(data.get("truncated"))})
    prefijo = nucleo._clave(tambo, "detallado:")
    with nucleo._cache_lock:
        guardados = sorted((k for k in nucleo._cache if k.startswith(prefijo)), key=lambda k: nucleo._cache[k][0])
        for k in guardados[:-DETALLADO_DIAS_GUARDADOS]:
            del nucleo._cache[k]


@nucleo.app.get("/api/rutina/detallado")
@auth.requiere_rol("admin")
def api_rutina_detallado():
    """Los ordeños de un día, vuelta por vuelta o mangada por mangada, y lo habitual de cada uno (ver `detallado.py`).
    `comparacion.leyendo`: todavía se están leyendo los días anteriores, hay que volver a preguntar."""
    tambo = nucleo._tambo_del_request()
    texto = request.args.get("fecha", "")
    try:
        dia = datetime.date.fromisoformat(texto) if texto else _ultimo_dia_devolucion(tambo)
        if not 2000 <= dia.year <= 2100:
            raise ValueError(texto)
    except ValueError:
        return jsonify({"error": "Fecha inválida (se espera AAAA-MM-DD)."}), 400
    clave = _clave_detallado(tambo, dia)
    datos, fresca = nucleo._cache_get(clave, allow_stale=True, ttl=DETALLADO_TTL_S)
    if not fresca:
        nucleo._de_fondo(clave, lambda: _leer_detallado(tambo, dia))
    if datos is None:
        return nucleo._esperando(clave, "Leyendo los ordeños de ese día…", fecha=dia.isoformat())
    comparacion, sesiones = None, datos["sesiones"]
    if request.args.get("comparar") == "1" and sesiones:
        anteriores, faltan = {}, []
        for n in range(1, detallado.DIAS_COMPARACION + 1):
            otro = dia - datetime.timedelta(days=n)
            leido, vigente = nucleo._cache_get(_clave_detallado(tambo, otro), allow_stale=True, ttl=DETALLADO_TTL_COMPARADO_S)
            if leido:
                anteriores[otro.isoformat()] = leido["sesiones"]
            if not vigente:
                faltan.append(otro)
        clave_comp = nucleo._clave(tambo, f"detallado_comparar:{dia}")
        if faltan:
            def leer_los_que_faltan():
                for otro in faltan:
                    _leer_detallado(tambo, otro)

            nucleo._de_fondo(clave_comp, leer_los_que_faltan)
        sin_leer = [d for d in faltan if d.isoformat() not in anteriores]
        fallo = nucleo._fallo_de(clave_comp) if faltan else None
        comparacion = {"leyendo": len(sin_leer) if not fallo else 0, "fallo": fallo}
        sesiones = [{**s, "habitual": detallado.comparar(s, dia.isoformat(), anteriores)} for s in sesiones]
    return jsonify({"fecha": dia.isoformat(), "sala": tambos.tipo_sala(tambo), "medidas": detallado.medidas(), "sesiones": sesiones,
                    "truncado": datos["truncado"], "comparacion": comparacion, "min_dias": detallado.MIN_DIAS_HABITUAL})


# --- Análisis de flujos de ordeño -------------------------------------------
# Son cuatro escaneos de CMSMilkYield sobre el rango pedido (hasta 120 días),
# así que el TTL es largo: los flujos de días cerrados no cambian, y el único
# día que se mueve es el de hoy.
FLUJOS_CACHE_TTL_S = 1800  # 30 min


def _clave_flujos(tambo, desde, hasta):
    return f"{tambo}:flujos:{desde.isoformat()}:{hasta.isoformat()}"


def _refresh_flujos_async(tambo, desde, hasta):
    key = _clave_flujos(tambo, desde, hasta)
    with nucleo._cache_lock:
        if key in nucleo._refreshing:
            return
        nucleo._refreshing.add(key)

    d, h = desde.isoformat(), hasta.isoformat()

    def worker():
        try:
            # Los umbrales de retirada NO son elegibles: salen de la
            # configuración de la rotativa. Se leen primero porque la consulta
            # diaria los necesita, y se guardan junto a los datos para que la
            # página muestre exactamente con qué valores se calculó.
            # El umbral de retirada sale del equipo, y NO todas las salas lo
            # publican: una Alpro no tiene `CMSMpcSetting` ni ninguna columna
            # equivalente en todo el esquema. Ahí la banda ±25% no se calcula y
            # la pantalla lo dice, en vez de inventar un umbral -- que no seria
            # un dato incompleto sino un diagnostico falso sobre el equipo.
            sala = salas.de(tambo)
            if getattr(sala, "PUBLICA_UMBRAL_RETIRADA", True):
                try:
                    cfg = db.run_query(flujos.SQL_CONFIG_RETIRADA, tambo=tambo, max_rows=5)
                except Exception as exc:  # noqa: BLE001
                    nucleo._registrar("flujos (parte)", exc)
                    cfg = None
            else:
                cfg = None
            umbrales = flujos.umbrales_retirada(cfg)
            umbrales["publicado_por_el_equipo"] = getattr(
                sala, "PUBLICA_UMBRAL_RETIRADA", True)
            if not umbrales["publicado_por_el_equipo"]:
                # `umbrales_retirada` cae a un valor de respaldo cuando no
                # puede leer la configuracion, y ese numero en pantalla se lee
                # como "el umbral del equipo". Si la sala no lo publica se
                # anulan los tres: mejor un hueco declarado que un umbral
                # inventado con cara de dato.
                for k in ("retirada_delpro", "retirada_min", "retirada_max",
                          "low_flow_limit"):
                    umbrales[k] = None
            rmin, rmax = umbrales["retirada_min"], umbrales["retirada_max"]
            # En serie a propósito: db.py ya serializa por servidor, y lanzarlas
            # en paralelo solo agregaría presión de memoria sobre SQL Express.
            data = {
                "umbrales": umbrales,
                "dia": db.run_query(sala.sql_flujos_por_dia(d, h, rmin, rmax), tambo=tambo,
                                    max_rows=flujos.RANGO_FLUJOS_MAX_DIAS + 2),
                "grupo": db.run_query(sala.sql_flujos_por_grupo(d, h), tambo=tambo, max_rows=100),
                "dist": db.run_query(sala.sql_flujos_distribucion(d, h), tambo=tambo, max_rows=200),
                "deo": db.run_query(sala.sql_flujos_por_deo(d, h), tambo=tambo, max_rows=50),
            }
            # "Tiempo fuera" (sql_tiempo_fuera) es la consulta más pesada de
            # las cinco -- ordena TODAS las bajadas del período por vaca para
            # el LAG, en vez de escanear y sumar. Medido contra la base real:
            # puede superar el timeout con el rango completo de 120 días,
            # aunque las demás respondan en segundos. Por eso corre sobre un
            # tramo más corto (el más reciente del rango elegido) y en su
            # propio try/except: si igual se pasa del timeout, el resto de la
            # página no se ve afectado -- "tiempo fuera" queda sin datos, no
            # toda la pantalla en "calentando" para siempre.
            desde_fuera = max(desde, hasta - datetime.timedelta(days=flujos.RANGO_FUERA_MAX_DIAS - 1))
            try:
                data["fuera"] = db.run_query(
                    sala.sql_flujos_tiempo_fuera(desde_fuera.isoformat(), h), tambo=tambo,
                    max_rows=flujos.RANGO_FUERA_MAX_DIAS + 2)
            except Exception as exc:  # noqa: BLE001
                nucleo._registrar("flujos (parte)", exc)
                data["fuera"] = None
            nucleo._cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            nucleo._anotar_resultado(key, False, exc)
        else:
            nucleo._anotar_resultado(key, True)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@nucleo.app.get("/api/flujos/analisis")
@auth.requiere_rol("admin")
def api_flujos_analisis():
    """"Análisis de flujos de ordeño": curva de flujo por tramos, problemas de
    retirada, distribución de flujo promedio/pico y bimodalidad por DEO, para
    un rango de fechas amplio. Réplica de los informes de flujo de DelPro.

    Los umbrales de retirada no se reciben por parámetro: se leen de la
    configuración de la rotativa (`CMSMpcSetting.TakeoffLimit`) dentro del
    refresco, y viajan en la respuesta para que la página los muestre."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=29))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > flujos.RANGO_FLUJOS_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {flujos.RANGO_FLUJOS_MAX_DIAS} días "
                                 "(la consulta escanea todos los ordeños del período)."}), 400

    key = _clave_flujos(tambo, desde, hasta)
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=FLUJOS_CACHE_TTL_S)
    if data is None:
        _refresh_flujos_async(tambo, desde, hasta)
        return nucleo._esperando(key, "Analizando flujos de ordeño…")
    if not fresh:
        _refresh_flujos_async(tambo, desde, hasta)

    resultado = flujos.analizar(data["dia"], data["grupo"], data["dist"], data["deo"],
                                data["fuera"], data["umbrales"])
    resultado["desde"] = desde.isoformat()
    resultado["hasta"] = hasta.isoformat()
    return jsonify(resultado)


@nucleo.app.get("/api/rutina/rodeos_dia")
@auth.requiere_rol("admin")
def api_rutina_rodeos_dia():
    """Una fila por (día, rodeo DEL DÍA) para la pestaña "Rodeos por día" de Rutina
    de ordeño. Solo las salas que definen `sql_flujos_rodeos_dia` (hoy la
    convencional); en la rotativa contesta `no_disponible` en vez de dar un error."""
    tambo = nucleo._tambo_del_request()
    sala = salas.de(tambo)
    if not hasattr(sala, "sql_flujos_rodeos_dia"):
        return jsonify({"no_disponible": True, "mensaje": nucleo._MSG_NO_DISPONIBLE_SALA})
    dias = nucleo._dias_del_request()
    if dias is None:
        return jsonify({"error": "`dias` debe ser un número."}), 400

    def armar():
        desde, hasta = nucleo._ventana(tambo, dias, sala.sql_ultimo_dia_ordeno())
        if desde is None:
            return {"hasta": None, "desde": None, "filas": []}
        data = db.run_query(sala.sql_flujos_rodeos_dia(desde.isoformat(), hasta.isoformat()),
                            tambo=tambo, max_rows=dias * 30)
        filas = nucleo._filas(data)
        # Solo los rodeos de ordeñe de ESTE tambo: la base DDM la comparten varios tambos y
        # en la rotativa aparecían "Animals SB" y "VO Don German" (y rodeos que no ordeñan,
        # como Secas o PreParto, con un puñado de ordeños). Si la lista de rodeos no se puede
        # armar, se deja todo en vez de dejar la pantalla vacía.
        grupos = db.run_query(sala.sql_grupos(), tambo=tambo, max_rows=200)
        if "numero" in grupos["columns"]:
            i = grupos["columns"].index("numero")
            numeros = {r[i] for r in grupos["rows"]}
            if numeros:
                filas = [f for f in filas if f["numero"] in numeros]
        return {"hasta": hasta.isoformat(), "desde": desde.isoformat(), "filas": filas}

    return nucleo._servir_analisis(tambo, f"rodeos_dia:{dias}", armar,
                            "Agrupando ordeños por rodeo y día…")
