# -*- coding: utf-8 -*-
"""LactIA — rutas de «comparar». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import socket
import threading
import time

from flask import jsonify, render_template, request
from ordeno import PUESTOS as PUESTOS_ROTATIVA
import auth
import comparar
import db
import rebano
import resumen
import rutina
import sala_panel
import salas
import salud
import tambos
import unidades
import unidades_config

import app as nucleo


# ------------------------------------------------------------------------------ «Comparar tambos» (comparar.py)
_COMPARAR_ULTIMO_TTL_S = 900
_COMPARAR_ULTIMO_ESPERA_S = 3        # lo que un pedido espera esa lectura antes de contestar que sigue
_comparar_ultimo: dict = {}          # tambo -> (último día completo o None, problema, cuándo se miró)
_comparar_ultimo_hilos: dict = {}    # tambo -> hilo que lo está leyendo
_comparar_ultimo_cerrojo = threading.Lock()


def _tambos_para_comparar() -> list:
    """Los tambos que se pueden elegir: activos, con conexión cargada, que ESTE usuario puede ver y cada base una sola vez
    (primero se filtra y después se juntan, para no perder el que el usuario sí ve). ÚNICO lugar que arma esa lista."""
    candidatos = []
    for t in tambos.lista():
        con = tambos.conexion(t["id"])
        if auth.puede_ver(t["id"]) and con.get("server") and con.get("database"):
            candidatos.append({**t, "server": con["server"], "database": con["database"],
                               "rebanos": tambos.rebanos_de(t["id"])})
    return comparar.sin_repetir(candidatos, socket.gethostname())


def _comparar_leer_ultimo_dia(tambo: str) -> None:
    """El último día completo, con la regla del Dashboard. La falla también se anota, para no reintentar en cada pedido."""
    fecha, problema = None, None
    try:
        for sql in (resumen.SQL_ULTIMO_DIA_COMPLETO, resumen.SQL_ULTIMO_DIA_COMPLETO_ATRASADO):
            filas = db.run_query(sql, tambo=tambo)["rows"]
            if filas and filas[0][0]:
                fecha = datetime.date.fromisoformat(str(filas[0][0])[:10])
                break
        if fecha is None:
            problema = "la base no tiene ningún día completo de producción."
    except Exception as exc:  # noqa: BLE001
        problema = f"no se pudo leer la base ({str(exc)[:200]})."
    _comparar_ultimo[tambo] = (fecha, problema, time.monotonic())


def _comparar_ultimos_dias(tambos_ids: list, espera_s: float) -> dict:
    """`{tambo: (último día completo, problema)}`; None en el que todavía se está leyendo. Cada uno se lee en un hilo
    aparte: con la base ocupada tarda minutos, y por el túnel un pedido que pasa los 100 s se corta. Lo leído vale 15
    minutos (una falla, 5) y, mientras se vuelve a leer, sirve lo anterior."""
    hilos = []
    for t in tambos_ids:
        guardado = _comparar_ultimo.get(t)
        plazo = comparar.ESPERA_TRAS_FALLO_S if guardado and guardado[1] else _COMPARAR_ULTIMO_TTL_S
        if guardado and time.monotonic() - guardado[2] < plazo:
            continue
        with _comparar_ultimo_cerrojo:
            hilo = _comparar_ultimo_hilos.get(t)
            if hilo is None or not hilo.is_alive():
                hilo = threading.Thread(target=_comparar_leer_ultimo_dia, args=(t,), daemon=True)
                _comparar_ultimo_hilos[t] = hilo
                hilo.start()
        hilos.append(hilo)
    limite = time.monotonic() + espera_s
    for hilo in hilos:
        hilo.join(max(0.0, limite - time.monotonic()))
    return {t: _comparar_ultimo[t][:2] if t in _comparar_ultimo else None for t in tambos_ids}


def _comparar_firma(tambo: str, fuente: str) -> str:
    """Lo del tambo que cambia el resultado de una fuente: si cambia, lo guardado con lo anterior deja de usarse."""
    if fuente == "produccion":
        return ",".join(str(r) for r in tambos.rebanos_de(tambo) or [])
    sala = tambos.tipo_sala(tambo)
    if fuente != "unidades":
        return sala
    lados, por_lado = nucleo._forma_unidades(tambo, sala)
    compartidas = unidades_config.leer(tambo, sala)[0]["compartidas"]
    return f"{sala}-{lados}x{por_lado}-{int(bool(compartidas))}"


def _comparar_leer_produccion(tambo: str, fechas: list, guardar) -> None:
    sql = comparar.sql_produccion(fechas[0], fechas[-1], rebano.por_defecto(tambo))
    data = db.run_query(sql, tambo=tambo, max_rows=(fechas[-1] - fechas[0]).days + 2)
    por_dia = comparar.datos_produccion(data["columns"], data["rows"])
    for f in fechas:
        guardar(f, por_dia.get(f.isoformat()))


def _comparar_leer_rendimiento(tambo: str, fechas: list, guardar) -> None:
    """Las mismas consultas y el mismo análisis que Rendimiento Sala, de a un mes como mucho."""
    sala = salas.de(tambo)
    for tramo in comparar.tramos(fechas, rutina.RANGO_RENDIMIENTO_MAX_DIAS):
        desde, hasta = tramo[0], tramo[-1]
        crudo = nucleo._traer_rendimiento(tambo, desde, hasta)
        visitas, ident = crudo["visitas"], crudo["ident"]
        if visitas.get("truncated"):
            raise RuntimeError("la base devolvió demasiadas filas")
        if ident is None and sala.sql_identificacion(desde.isoformat(), hasta.isoformat()):
            raise RuntimeError("no se pudo leer la identificación de los ordeños")
        sesiones = sala.analizar_rendimiento(tambo, visitas["columns"], visitas["rows"], desde.isoformat(),
                                             hasta.isoformat(), max_sesiones=nucleo._max_sesiones(tambo),
                                             nombres=nucleo._nombres_grupos(tambo), grupos_ordene=nucleo._grupos_ordene(tambo))
        identificacion = sala.armar_identificacion(ident["columns"], ident["rows"]) if ident else []
        por_dia = comparar.datos_rendimiento(sesiones, identificacion)
        for f in tramo:
            guardar(f, por_dia.get(f.isoformat()))


def _comparar_leer_ordenos(tambo: str, fechas: list, guardar) -> None:
    """Lo de cada ordeño, con todas las unidades juntas: la consulta y los valores por ordeño de «Unidades», día por día."""
    sala = tambos.tipo_sala(tambo)
    for dia in fechas:
        time.sleep(nucleo.UNIDADES_PAUSA_ENTRE_DIAS_S)
        data = nucleo._traer_unidades(tambo, dia, dia)
        if data.get("truncated"):
            raise RuntimeError("la base devolvió demasiadas filas")
        guardar(dia, comparar.datos_ordenos(unidades.totales(data["columns"], data["rows"], sala), sala))


def _comparar_leer_unidades(tambo: str, fechas: list, guardar) -> None:
    """Día por día, con los 14 días que mira «Unidades con fallas» para ese día y los criterios de fábrica (los mismos para
    todos los tambos). De cada tambo salen solo la forma de la sala y si las unidades son compartidas."""
    sala = tambos.tipo_sala(tambo)
    lados, por_lado = nucleo._forma_unidades(tambo, sala)
    compartidas = unidades_config.leer(tambo, sala)[0]["compartidas"]
    leidos: dict = {}
    for dia in fechas:
        ventana = [dia - datetime.timedelta(days=n) for n in range(nucleo.UNIDADES_VENTANA_MIN - 1, -1, -1)]
        for anterior in [d for d in leidos if d < ventana[0]]:
            del leidos[anterior]
        columnas, filas = [], []
        for n, d in enumerate(ventana):
            if d not in leidos:
                time.sleep(nucleo.UNIDADES_PAUSA_ENTRE_DIAS_S)
                data = nucleo._traer_unidades(tambo, d, d)
                if data.get("truncated"):
                    raise RuntimeError("la base devolvió demasiadas filas")
                leidos[d] = data
            columnas = leidos[d]["columns"]
            posicion = columnas.index("dia")
            for fila in leidos[d]["rows"]:
                fila[posicion] = n
            filas.extend(leidos[d]["rows"])
        agregado = unidades.agregar(columnas, filas, sala, len(ventana), lados, por_lado, compartidas,
                                    PUESTOS_ROTATIVA if sala == "rotativa" else 0)
        if agregado.get("problema_sala"):
            raise RuntimeError(agregado["problema_sala"])
        analisis = unidades.analizar(agregado, ventana[0], dia - datetime.timedelta(days=unidades.DIAS_VIVO - 1), dia, {})
        guardar(dia, comparar.datos_unidades(analisis, sala_panel.unidades_a_mirar(analisis, {})))


def _comparar_leer_rcs(tambo: str, fechas: list, guardar) -> None:
    sql = salud.sql_rcs_historico(salas.de(tambo).sql_grupos())
    data = db.run_query(sql, tambo=tambo, max_rows=100_000)
    if data.get("truncated"):
        raise RuntimeError("la base devolvió demasiadas filas")
    guardar(comparar.TODO, comparar.datos_rcs(data["columns"], data["rows"]))


_comparar_calculo = comparar.Calculo({"produccion": _comparar_leer_produccion,
                                      "rendimiento": _comparar_leer_rendimiento,
                                      "ordenos": _comparar_leer_ordenos,
                                      "unidades": _comparar_leer_unidades,
                                      "rcs": _comparar_leer_rcs})


def _comparar_pedido():
    """`(tambos disponibles, comparación limpia, None)` o `(None, None, respuesta de error)` del cuerpo JSON."""
    cuerpo = request.get_json(silent=True) if request.is_json else None
    if not isinstance(cuerpo, dict):
        return None, None, (jsonify({"error": "El pedido no es válido."}), 400)
    disponibles = {t["id"]: t for t in _tambos_para_comparar()}
    try:
        return disponibles, comparar.limpiar_config(cuerpo.get("config"), disponibles), None
    except comparar.ErrorDeComparacion as exc:
        return None, None, (jsonify({"error": str(exc)}), 400)


def _comparar_periodo(pedido: dict, nombres: dict, espera_s: float | None = None) -> tuple | None:
    """`(desde, hasta, tambo que frena, {tambo: último día completo}, avisos)`; None si de alguno todavía no se sabe."""
    leidos = _comparar_ultimos_dias(pedido["tambos"], _COMPARAR_ULTIMO_ESPERA_S if espera_s is None else espera_s)
    if None in leidos.values():
        return None
    hasta_de, avisos = {}, []
    for t, (fecha, problema) in leidos.items():
        hasta_de[t] = fecha
        if problema:
            avisos.append(f"{nombres[t]}: {problema}")
    desde, hasta, frena = comparar.resolver_periodo(pedido["periodo"], hasta_de, datetime.date.today())
    return desde, hasta, frena, hasta_de, avisos


@nucleo.app.get("/comparar/")
@auth.requiere_rol("admin")
def comparar_pagina():
    """La pantalla de «Comparar tambos»: plantilla propia, que el menú principal muestra dentro de un marco."""
    return render_template("comparar.html", embebido=request.args.get("embebido") == "1", v=nucleo._version_estaticos())


@nucleo.app.get("/api/comparar/opciones")
@auth.requiere_rol("admin")
def api_comparar_opciones():
    disponibles = _tambos_para_comparar()
    ids = {t["id"] for t in disponibles}
    return jsonify({"tambos": [{"id": t["id"], "nombre": t["nombre"], "sala": t["sala"],
                                # de entrada se marcan todos menos las copias locales de otro que ya está en la lista
                                "marcado": not (t["id"].endswith("_local") and t["id"][:-len("_local")] in ids)}
                               for t in disponibles],
                    "indicadores": comparar.catalogo(), "dias_por_defecto": comparar.DIAS_POR_DEFECTO,
                    "dias_maximos": comparar.DIAS_MAXIMOS})


@nucleo.app.post("/api/comparar/datos")
@auth.requiere_rol("admin")
def api_comparar_datos():
    """La comparación armada. Lo que no está guardado se manda a leer aparte: mientras no haya nada para mostrar se
    contesta 202; después, lo que ya está y en `calculando` lo que falta."""
    disponibles, pedido, error = _comparar_pedido()
    if error:
        return error
    nombres = {i: t["nombre"] for i, t in disponibles.items()}
    periodo = _comparar_periodo(pedido, nombres)
    if periodo is None:                # la base de algún tambo está ocupada: se vuelve a preguntar
        return jsonify({"calculando": True, "faltan": 1, "total": 1, "avisos": []}), 202
    desde, hasta, frena, hasta_de, avisos = periodo
    todos_los_dias = [desde + datetime.timedelta(days=n) for n in range((hasta - desde).days + 1)]
    faltan, total, lecturas, incompletas = 0, 0, [], set()
    for fuente in comparar.fuentes_de(pedido["indicadores"]):   # fuente por fuente: así las rápidas de todos salen antes
        for t in pedido["tambos"]:
            fin = hasta_de[t]
            dias = [d for d in todos_los_dias if fin is None or d <= fin]
            clave = comparar.clave_fuente(fuente, _comparar_firma(t, fuente))
            fechas = [comparar.TODO] if fuente == "rcs" else dias
            lecturas.append((t, fuente, clave, fechas))
            if fin is None:          # no se pudo leer la base: se muestra lo que ya había guardado
                continue
            por_leer = comparar.pendientes(fechas, comparar.leer_guardados(t, clave, fechas), fin,
                                           comparar.FUENTES[fuente]["rehacer"])
            quedan = _comparar_calculo.pedir(t, fuente, clave, por_leer, fin)
            faltan += quedan
            total += len(fechas)
            if quedan:
                incompletas.add(fuente)
            falla = _comparar_calculo.falla(t, fuente, clave)
            if falla:
                avisos.append(f"{nombres[t]}: no se pudo leer {comparar.FUENTES[fuente]['nombre']} ({falla}).")
    listos = comparar.listos(pedido["indicadores"], incompletas)
    if faltan and not listos:
        return jsonify({"calculando": True, "faltan": faltan, "total": total, "avisos": avisos}), 202

    datos: dict = {}
    for t, fuente, clave, fechas in lecturas:
        if fuente in incompletas:
            continue
        guardados = comparar.leer_guardados(t, clave, fechas)
        if fuente == "rcs":
            datos.setdefault(t, {})[fuente] = (guardados.get(comparar.TODO) or (None,))[0] or {}
        else:
            datos.setdefault(t, {})[fuente] = {f: v[0] for f, v in guardados.items() if v[0] is not None}
    res = comparar.armar({**pedido, "indicadores": listos}, desde, hasta, nombres, datos,
                         salas={t: tambos.tipo_sala(t) for t in pedido["tambos"]})
    if faltan:
        res["calculando"] = {"faltan": faltan, "total": total,
                             "indicadores": [{"clave": c, "nombre": comparar.POR_CLAVE[c]["nombre"]}
                                             for c in pedido["indicadores"] if c not in listos]}
    res["texto"] = f"Del {sala_panel.texto_fecha(desde)} al {sala_panel.texto_fecha(hasta)}"
    if frena:
        res["texto"] += f" (hasta donde llegan los datos de {nombres[frena]})"
    res["tambos"] = [{"id": t, "nombre": nombres[t], "hasta": sala_panel.texto_fecha(hasta_de[t])}
                     for t in pedido["tambos"]]
    res["avisos"] = avisos
    return jsonify(res)


@nucleo.app.post("/api/comparar/recalcular")
@auth.requiere_rol("admin")
def api_comparar_recalcular():
    """Tira lo guardado del período pedido para volver a leerlo de DelPro (por si se cargaron datos atrasados)."""
    disponibles, pedido, error = _comparar_pedido()
    if error:
        return error
    for t in pedido["tambos"]:
        _comparar_ultimo.pop(t, None)
    periodo = _comparar_periodo(pedido, {i: t["nombre"] for i, t in disponibles.items()}, espera_s=60)
    if periodo is None:
        return jsonify({"error": "La base está ocupada con otras consultas. Probá de nuevo en un minuto."}), 503
    desde, hasta = periodo[:2]
    comparar.olvidar(pedido["tambos"], desde, hasta)
    _comparar_calculo.reintentar(pedido["tambos"])
    return jsonify({"ok": True})


@nucleo.app.get("/api/comparar/guardadas")
@auth.requiere_rol("admin")
def api_comparar_guardadas():
    return jsonify({"guardadas": comparar.listar_guardadas(puede=auth.puede_ver)})


@nucleo.app.post("/api/comparar/guardadas")
@auth.requiere_rol("admin")
def api_comparar_guardar():
    _, pedido, error = _comparar_pedido()
    if error:
        return error
    try:
        hecha = comparar.guardar_comparacion(request.get_json().get("nombre"), pedido, auth.usuario_actual(),
                                             puede=auth.puede_ver)
    except comparar.ErrorDeComparacion as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(hecha)


@nucleo.app.post("/api/comparar/guardadas/borrar")
@auth.requiere_rol("admin")
def api_comparar_borrar():
    cuerpo = request.get_json(silent=True) if request.is_json else None
    if not isinstance(cuerpo, dict) or not comparar.archivar_comparacion(cuerpo.get("id"), puede=auth.puede_ver):
        return jsonify({"error": "Esa comparación ya no está."}), 404
    return jsonify({"ok": True})
