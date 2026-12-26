# -*- coding: utf-8 -*-
"""LactIA — rutas de «entregas». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import threading

from flask import jsonify, request
import auth
import balance_leche
import cicla
import configuracion_tambo
import despachos_delpro
import laserenisima

import app as nucleo


def _refresh_cicla_async(desde, hasta):
    key = f"cicla:{desde.isoformat()}:{hasta.isoformat()}"
    with nucleo._cache_lock:
        if nucleo._ocupada(key):
            return
        nucleo._refreshing.add(key)

    def worker():
        try:
            usuario, password = cicla.credenciales()
            cargas, incompleto = cicla.obtener_cargas(desde, hasta, usuario, password)
            nucleo._cache_set(key, {"cargas": cargas, "incompleto": incompleto})
        except Exception as exc:  # noqa: BLE001
            nucleo._anotar_resultado(key, False, exc)
        else:
            nucleo._anotar_resultado(key, True)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


ORIGENES_CARGAS = {"cicla": "Caudalímetro (CICLA / Milky)", "delpro": "DelPro (despachos)"}


def _origen_cargas(tambo: str, pedido: str | None = None) -> str:
    """De dónde salen las cargas de leche de la pantalla "Entregas de leche": lo que pida la propia
    pantalla (`?origen=`, para comparar las dos fuentes sin tocar la configuración) y, si no pide
    nada, lo configurado para el tambo en ⚙ Configuración (`caudalimetro == "delpro"`). Sin
    configurar es el caudalímetro, que es lo que hacía siempre."""
    if pedido in ORIGENES_CARGAS:
        return pedido
    return "delpro" if configuracion_tambo.config_de(tambo).get("caudalimetro") == "delpro" else "cicla"


def _origenes_disponibles(tambo: str) -> list[dict]:
    """Las fuentes que tiene sentido ofrecer en el selector de la pantalla: el caudalímetro solo si
    el tambo tiene el de Milky (ver `_tambo_con_milky`); DelPro siempre, que es su propia base."""
    ids = (["cicla"] if nucleo._tambo_con_milky(tambo) else []) + ["delpro"]
    return [{"id": i, "label": ORIGENES_CARGAS[i]} for i in ids]


def _respuesta_despachos_delpro(tambo: str, desde: datetime.date, hasta: datetime.date):
    """La misma respuesta que `/api/cicla/cargas`, con las cargas sacadas de los despachos de DelPro."""
    def traer():
        cargas, incompleto = despachos_delpro.obtener_cargas(tambo, desde, hasta)
        return {"cargas": cargas, "incompleto": incompleto,
                "uso_interno": despachos_delpro.uso_interno(tambo, desde, hasta)}
    try:
        data = nucleo._cache_o_traer(f"{tambo}:despachos_delpro:{desde.isoformat()}:{hasta.isoformat()}",
                              nucleo.CICLA_CACHE_TTL_S, traer)
    except despachos_delpro.DespachosError as exc:
        return jsonify({"error": str(exc)}), 502
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudieron leer los despachos de DelPro: {exc}"}), 502
    return jsonify({
        "origen": "delpro", "origen_label": ORIGENES_CARGAS["delpro"], "origenes": _origenes_disponibles(tambo),
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "cargas": data["cargas"], "resumen": cicla.resumen(data["cargas"]),
        "incompleto": data.get("incompleto", False),
        "uso_interno": data["uso_interno"], "calidad": despachos_delpro.calidad_resumen(data["cargas"]),
    })


@nucleo.app.get("/api/cicla/cargas")
@auth.requiere_rol("admin")
def api_cicla_cargas():
    """Cargas de leche del tambo: litros medidos (CICLA) vs declarados y temperatura de entrega, por
    carga del caudalímetro, o los despachos cargados en DelPro (ver `_origen_cargas`). El de CICLA
    se lee de la API de Milky (ver cicla.py), con las credenciales MILKY_USUARIO/MILKY_PASSWORD
    (env). OJO: "declarados" = LitrosEstimados, supuesto sin verificar."""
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

    tambo = nucleo._tambo_del_request()
    if _origen_cargas(tambo, request.args.get("origen")) == "delpro":
        return _respuesta_despachos_delpro(tambo, desde, hasta)

    usuario, password = cicla.credenciales()
    if not usuario or not password:
        return jsonify({"error": "Faltan las variables de entorno MILKY_USUARIO / "
                                 "MILKY_PASSWORD (ver INSTALL.md)."}), 400

    key = f"cicla:{desde.isoformat()}:{hasta.isoformat()}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=nucleo.CICLA_CACHE_TTL_S)
    if data is None:
        try:
            cargas, incompleto = cicla.obtener_cargas(desde, hasta, usuario, password)
        except cicla.CiclaError as exc:
            return jsonify({"error": str(exc)}), 502
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": f"No se pudo consultar CICLA: {exc}"}), 502
        data = {"cargas": cargas, "incompleto": incompleto}
        nucleo._cache_set(key, data)
    elif not fresh:
        _refresh_cicla_async(desde, hasta)

    return jsonify({
        "origen": "cicla", "origen_label": ORIGENES_CARGAS["cicla"], "origenes": _origenes_disponibles(tambo),
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "cargas": data["cargas"], "resumen": cicla.resumen(data["cargas"]),
        "incompleto": data.get("incompleto", False),
    })


def _promedio(items, clave):
    vals = [x[clave] for x in items if x.get(clave) is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _fecha_ar_a_iso(txt):
    """'1/7/2026' -> '2026-07-01'."""
    d, m, a = txt.strip().split("/")
    return f"{a}-{m.zfill(2)}-{d.zfill(2)}"


def _refresh_laser_async(tambo, cx):
    key = nucleo._clave_laser(tambo, cx)
    with nucleo._cache_lock:
        if nucleo._ocupada(key):
            return
        nucleo._refreshing.add(key)

    def worker():
        try:
            nucleo._cache_set(key, nucleo._laser_traer(cx))
        except Exception as exc:  # noqa: BLE001
            nucleo._anotar_resultado(key, False, exc)
        else:
            nucleo._anotar_resultado(key, True)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@nucleo.app.get("/api/laser/entregas")
@auth.requiere_rol("admin")
def api_laser_entregas():
    """Litros/grasa/proteínas/UFC/temperatura OFICIALES de La Serenísima (comprador) del tambo elegido, con su cuenta y
    su número de ⚙ Configuración (ver `laserenisima.conexion`).

    `?periodo=actual|anterior` pide uno a mano. Sin parámetro devuelve el actual, y si
    todavía no tiene entregas (el mes recién arranca y La Serenísima publica con días de
    demora) devuelve el anterior con un `aviso`, en vez de una pantalla en cero."""
    tambo = nucleo._tambo_del_request()
    cx, motivo = nucleo._conexion_laser(tambo)
    if cx is None:
        return jsonify({"error": motivo}), 400

    key = nucleo._clave_laser(tambo, cx)
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=nucleo.LASER_CACHE_TTL_S)
    if data is None:
        try:
            data = nucleo._laser_traer(cx)
        except laserenisima.LaserError as exc:
            return jsonify({"error": str(exc)}), 502
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": f"No se pudo consultar La Serenísima: {exc}"}), 502
        nucleo._cache_set(key, data)
    elif not fresh:
        _refresh_laser_async(tambo, cx)

    actual, anterior = data.get("actual") or [], data.get("anterior") or []
    pedido = request.args.get("periodo")
    if pedido not in ("actual", "anterior"):
        pedido = None
    mostrado = pedido or ("actual" if actual else "anterior")
    entregas = actual if mostrado == "actual" else anterior
    aviso = None
    if pedido is None and mostrado == "anterior":
        aviso = ("El período actual todavía no tiene entregas publicadas (La Serenísima las carga "
                 "con unos días de demora): se muestra el período anterior.")
    elif not entregas:
        aviso = "Este período no tiene entregas publicadas."
    litros = [e["litros"] for e in entregas if e["litros"] is not None]
    return jsonify({
        "periodo": mostrado, "aviso": aviso, "tambo_serenisima": cx["tambo"],
        "desde": entregas[0]["fecha"] if entregas else None,
        "hasta": entregas[-1]["fecha"] if entregas else None,
        "entregas": entregas,
        "resumen": {
            "total_entregas": len(entregas),
            "litros_total": round(sum(litros)) if litros else None,
            "grasa_promedio": _promedio(entregas, "grasa"),
            "proteinas_promedio": _promedio(entregas, "proteinas"),
            "ufc_promedio": _promedio(entregas, "ufc"),
            "temp_promedio": _promedio(entregas, "temperatura"),
        },
    })


@nucleo.app.get("/api/entregas/comparar")
@auth.requiere_rol("admin")
def api_entregas_comparar():
    """Compara, por día, los litros medidos por el caudalímetro (CICLA) contra
    los litros OFICIALES recibidos por el comprador (La Serenísima)."""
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

    tambo = nucleo._tambo_del_request()
    if not nucleo._tambo_con_milky(tambo):
        return jsonify({"error": "Milky (el caudalímetro CICLA) no está configurado para este tambo "
                                 "(⚙ Configuración › Entrega de leche)."}), 400
    cicla_usuario, cicla_pw = cicla.credenciales()
    if not (cicla_usuario and cicla_pw):
        return jsonify({"error": "Faltan las variables de entorno de Milky (MILKY_USUARIO/MILKY_PASSWORD)."}), 400
    cx, motivo = nucleo._conexion_laser(tambo)
    if cx is None:
        return jsonify({"error": motivo}), 400

    try:
        data_c = nucleo._cargas_cicla(desde, hasta, cicla_usuario, cicla_pw)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"CICLA: {exc}"}), 502
    try:
        data_l = nucleo._entregas_laser(tambo, cx)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"La Serenísima: {exc}"}), 502

    desde_s, hasta_s = desde.isoformat(), hasta.isoformat()
    # Solo las cargas que salieron a La Serenísima. Las de guachera las mide el
    # mismo caudalímetro pero no se venden: contarlas haría aparecer un desvío
    # contra el comprador que no existe.
    cargas_venta = cicla.solo_ventas(data_c["cargas"])
    cicla_por_dia, excluidos_por_dia = {}, {}
    for c in data_c["cargas"]:
        clave = _fecha_ar_a_iso(c["fecha"].split(" ")[0])
        if not (desde_s <= clave <= hasta_s) or c["lts_cicla"] is None:
            continue
        destino = excluidos_por_dia if not c.get("es_venta") else cicla_por_dia
        destino[clave] = destino.get(clave, 0) + c["lts_cicla"]

    laser_por_dia = {}
    for e in data_l["entregas"]:
        clave = _fecha_ar_a_iso(e["fecha"])
        if desde_s <= clave <= hasta_s and e["litros"] is not None:
            laser_por_dia[clave] = laser_por_dia.get(clave, 0) + e["litros"]

    dias = sorted(set(cicla_por_dia) | set(laser_por_dia))
    puntos = []
    for dia in dias:
        lc, ll = cicla_por_dia.get(dia), laser_por_dia.get(dia)
        dif = (lc - ll) if (lc is not None and ll is not None) else None
        dif_pct = round(dif / ll * 100, 1) if (dif is not None and ll) else None
        puntos.append({
            "fecha": dia, "lts_cicla": lc, "lts_serenisima": ll,
            "lts_otros_destinos": excluidos_por_dia.get(dia),
            "diferencia": dif, "diferencia_pct": dif_pct,
            "alerta": dif_pct is not None and abs(dif_pct) > cicla.UMBRAL_DIF_PCT,
        })

    resumen_c = cicla.resumen(data_c["cargas"])
    return jsonify({"desde": desde_s, "hasta": hasta_s, "dias": puntos,
                    "cicla_incompleto": data_c.get("incompleto", False),
                    "cargas_venta": len(cargas_venta),
                    "cargas_totales": len(data_c["cargas"]),
                    "lts_otros_destinos": round(sum(excluidos_por_dia.values())),
                    "destinos": resumen_c["destinos"],
                    "destinos_sin_clasificar": resumen_c["destinos_sin_clasificar"]})


@nucleo.app.get("/api/balance/leche")
@auth.requiere_rol("admin")
def api_balance_leche():
    """Balance de leche por día: DelPro (kg x factor) -> tanque de Milky -> La Serenísima."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=nucleo.BALANCE_DIAS_DEFECTO))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    try:
        return jsonify(nucleo._balance_leche(tambo, desde, hasta))
    except nucleo.BalanceError as exc:
        return jsonify({"error": exc.mensaje}), exc.status


@nucleo.app.post("/api/balance/factor")
@auth.requiere_rol("admin")
def api_balance_factor():
    """Guarda el factor litros/kg del tambo (calibración de DelPro, ver balance_leche.py)."""
    tambo = nucleo._tambo_del_request()
    try:
        return jsonify({"factor": balance_leche.guardar_factor(tambo, (request.json or {}).get("factor"))})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
