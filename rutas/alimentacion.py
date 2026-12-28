# -*- coding: utf-8 -*-
"""LactIA — rutas de «alimentacion». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import threading

from flask import jsonify, request
import alertas_guardadas
import alimentacion
import auth
import composicion_leche
import conciliacion
import configuracion_tambo
import conversion_historica
import db
import entrega
import precios_alimentos
import proveedores
import rebano
import salas
import tambos

import app as nucleo


# --- Alimentación: conciliación de lotes con grupos --------------------------
# El lado DelPro es barato (25 filas) pero el del proveedor implica un login
# contra un sitio externo, así que se cachea igual que CICLA.
CONCILIACION_CACHE_TTL_S = 600

# Ventana para decidir si un lote se usa. Un mes: alcanza para que un lote real
# aparezca aunque se descargue día por medio, y es corto como para que uno que
# se dejó de usar salga de la lista sin que haya que borrarlo en Haasten.
CONCILIACION_DIAS_USO = 30


def _conciliacion_estado(tambo: str, refrescar: bool = False) -> dict:
    """Los dos lados cruzados, más el estado del proveedor.

    Si el proveedor falla —falta configuración, se cayó el sitio— NO se corta:
    se devuelve igual el lado DelPro y el mapeo guardado, con el motivo en
    `proveedor.error`. La pantalla tiene que servir para mirar los grupos
    aunque el mixer esté incomunicado.
    """
    herd = rebano.por_defecto(tambo)
    key = f"{tambo}:conciliacion_grupos:{herd}"
    data, _ = nucleo._cache_get(key, allow_stale=True, ttl=CONCILIACION_CACHE_TTL_S)
    if data is None or refrescar:
        data = {
            "grupos": db.run_query(conciliacion.sql_grupos(salas.grupos_subquery(tambo), herd),
                                   tambo=tambo, max_rows=500),
            "dias": db.run_query(conciliacion.sql_dias_animaldaily(herd), tambo=tambo, max_rows=60),
            "cambio": db.run_query(conciliacion.sql_ultimo_cambio_grupo(herd),
                                   tambo=tambo, max_rows=5),
        }
        nucleo._cache_set(key, data)

    prov = proveedores.de(tambo)
    key_prov = f"{tambo}:conciliacion_proveedor"
    lotes, kg_lote = [], None
    info = {"nombre": prov.NOMBRE, "error": None, "equipos": [],
            "dias_uso": CONCILIACION_DIAS_USO}
    guardado, _ = nucleo._cache_get(key_prov, allow_stale=True, ttl=CONCILIACION_CACHE_TTL_S)
    if guardado is not None and not refrescar:
        lotes, kg_lote, info = guardado["lotes"], guardado["kg_lote"], guardado["info"]
    else:
        try:
            lotes = prov.lotes()
            info["equipos"] = [{k: v for k, v in e.items() if not k.startswith("_")}
                               for e in prov.equipos()]
            # Qué lotes RECIBEN comida de verdad. Sin esto, los catorce lotes que
            # el tambo dejó configurados y no usa piden grupo y generan catorce
            # alertas falsas que tapan las verdaderas.
            hoy = datetime.date.today()
            kg_lote = conciliacion.kg_por_lote(
                prov.consumos(hoy - datetime.timedelta(days=CONCILIACION_DIAS_USO), hoy))
            nucleo._cache_set(key_prov, {"lotes": lotes, "kg_lote": kg_lote, "info": info})
        except Exception as exc:  # noqa: BLE001
            info["error"] = str(exc)

    grupos = conciliacion.grupos_de(data["grupos"])
    mapeo = conciliacion.mapeo_de(tambo)
    salida = conciliacion.analizar(grupos, lotes, mapeo, kg_lote)
    ultimo_cambio = (data["cambio"]["rows"] or [[None]])[0][0]
    salida.update({
        "tambo": tambo,
        "tambo_nombre": tambos.nombre_de(tambo),
        "mapeo": mapeo,
        "proveedor": info,
        "frescura": {
            "ultimo_cambio_grupo": ultimo_cambio,
            "animaldaily": conciliacion.ultimo_dia_completo(data["dias"]),
            "hoy": datetime.date.today().isoformat(),
        },
    })
    return salida


@nucleo.app.get("/api/alimentacion/conciliacion")
@auth.requiere_rol("admin")
def api_alimentacion_conciliacion():
    """Lotes del proveedor de alimentación contra grupos de DelPro, con el mapeo
    guardado, las diferencias de cabezas y las sugerencias. Ver `conciliacion.py`."""
    tambo = nucleo._tambo_del_request()
    refrescar = request.args.get("refrescar") in ("1", "true", "si")
    try:
        return jsonify(_conciliacion_estado(tambo, refrescar))
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502


TABLERO_MIXER_CACHE_TTL_S = 600


def _del_proveedor_de_alimentacion(metodo: str, que: str):
    """Lo que el proveedor de alimentación del tambo da con `metodo` (`tablero`, `operarios`...). Es OPCIONAL en la
    interfaz de `proveedores` (ver su docstring): un proveedor que no lo ofrece contesta `disponible: false` con el
    motivo, no un error. No toca la base DelPro: todo viene del proveedor. Se guarda 10 minutos (`?refrescar=1` lo
    vuelve a pedir) y un error no se guarda."""
    tambo = nucleo._tambo_del_request()
    refrescar = request.args.get("refrescar") in ("1", "true", "si")
    try:
        prov = proveedores.de(tambo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 502
    nombre = getattr(prov, "NOMBRE", "")
    if not hasattr(prov, metodo):
        return jsonify({"disponible": False, "proveedor": nombre,
                        "mensaje": f"{nombre or 'El sistema de alimentación de este tambo'} todavía no ofrece "
                                   f"{que}."})
    clave = f"{tambo}:alim_{metodo}"
    if not refrescar:
        datos, _ = nucleo._cache_get(clave, ttl=TABLERO_MIXER_CACHE_TTL_S)
        if datos is not None:
            return jsonify(datos)
    try:
        datos = {"disponible": True, **getattr(prov, metodo)()}
    except Exception as exc:  # noqa: BLE001 - el motivo va a la pantalla
        return jsonify({"error": str(exc)}), 502
    nucleo._cache_set(clave, datos)
    return jsonify(datos)


@nucleo.app.get("/api/alimentacion/tablero")
@auth.requiere_rol("admin")
def api_alimentacion_tablero():
    """El tablero del mixer (tarjetas, kg por día con sus alertas, puntaje de operarios), tal como lo da el proveedor."""
    return _del_proveedor_de_alimentacion("tablero", "este tablero")


@nucleo.app.get("/api/alimentacion/alertas-copia")
@auth.requiere_rol("admin")
def api_alimentacion_alertas_copia():
    """Qué hay copiado de las alertas del mixer: cuántas, desde cuándo y cómo salió la última sincronización."""
    return jsonify(alertas_guardadas.resumen(nucleo._tambo_del_request()))


@nucleo.app.get("/api/alimentacion/entrega-vs-produccion")
@auth.requiere_rol("admin")
def api_alimentacion_entrega_vs_produccion():
    """La entrega de comida de cada rodeo (cumplimiento de kg y puntualidad, del proveedor de alimentación) al lado de la
    leche por vaca de ese rodeo (DelPro), día por día. Ver `entrega.py`: con pocos días de historia NO se ve relación entre
    las dos cosas, y la pantalla lo dice; sirve para mirar qué pasó cada día.

    El cruce rodeo del mixer ↔ grupo de DelPro es el de ⚙ Conciliación de grupos. Si falta el mapeo o falla la base la
    entrega sale igual, sin leche y con el motivo en `avisos`: el proveedor es la fuente principal y DelPro el agregado."""
    tambo = nucleo._tambo_del_request()
    refrescar = request.args.get("refrescar") in ("1", "true", "si")
    try:
        prov = proveedores.de(tambo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 502
    nombre = getattr(prov, "NOMBRE", "")
    if not hasattr(prov, "entregas_por_rodeo"):
        return jsonify({"disponible": False, "proveedor": nombre,
                        "mensaje": f"{nombre or 'El sistema de alimentación de este tambo'} todavía no ofrece la entrega "
                                   "de comida por rodeo."})
    clave = f"{tambo}:alim_entrega_vs_produccion"
    if not refrescar:
        datos, _ = nucleo._cache_get(clave, ttl=TABLERO_MIXER_CACHE_TTL_S)
        if datos is not None:
            return jsonify(datos)
    try:
        ent = prov.entregas_por_rodeo()
    except Exception as exc:  # noqa: BLE001 - el motivo va a la pantalla
        return jsonify({"error": str(exc)}), 502

    avisos, leche, ultimo, guardable = list(ent.get("avisos") or []), {}, None, True
    mapeo = conciliacion.lote_de_grupo(tambo)
    if not mapeo:
        avisos.append("No hay rodeos del mixer asignados a grupos de DelPro: sin eso no se puede poner la leche al lado de "
                      "la entrega. Se define en Alimentación › Conciliación de grupos.")
    else:
        try:
            herd = rebano.por_defecto(tambo)
            ultimo = conciliacion.ultimo_dia_completo(
                db.run_query(conciliacion.sql_dias_animaldaily(herd), tambo=tambo, max_rows=60))["fecha"]
            v = ent.get("ventana") or {}
            prod = db.run_query(alimentacion.sql_produccion_grupo_dia(v["desde"], v["hasta"], herd),
                                tambo=tambo, max_rows=4000)
            rodeo_de = conciliacion.alinear_lotes(mapeo, {r["rodeo"] for r in ent["rodeos"]})
            for f in alimentacion._filas(prod):
                rodeo = rodeo_de.get(int(f["grupo"]))
                if rodeo:
                    x = leche.setdefault(rodeo, {}).setdefault(str(f["fecha"])[:10], {"vacas": 0, "kg": 0.0})
                    # Acá es un promedio por vaca (no se reparte comida): solo las que tienen el día completo.
                    x["vacas"] += int(f["vacas_completas"] or 0)
                    x["kg"] += float(f["kg_completas"] or 0)
        except Exception as exc:  # noqa: BLE001 - sin DelPro la entrega sale igual
            avisos.append(f"No se pudo leer la leche de DelPro: {exc}")
            leche, guardable = {}, False
    datos = {"disponible": True, "proveedor": ent.get("proveedor"), "ventana": ent.get("ventana"),
             "ultimo_dia_completo": ultimo, "rodeos": entrega.con_leche(ent["rodeos"], leche, ultimo or ""),
             "avisos": avisos}
    if guardable:
        nucleo._cache_set(clave, datos)
    return jsonify(datos)


@nucleo.app.get("/api/alimentacion/operarios")
@auth.requiere_rol("admin")
def api_alimentacion_operarios():
    """Los operarios del mixer analizados junto con las alertas que detecta el sistema (ver `operarios.py`)."""
    return _del_proveedor_de_alimentacion("operarios", "el análisis de operarios")


@nucleo.app.post("/api/alimentacion/conciliacion")
@auth.requiere_rol("admin")
def api_alimentacion_guardar_conciliacion():
    """Guarda el mapeo lote↔grupo del tambo y devuelve el estado recalculado.

    Body: {"lotes": [{"lote": str, "grupos": [oid], "nota": str}],
           "grupos_sin_alimentacion": [oid], "umbral_pct": n, "umbral_cabezas": n}
    """
    tambo = nucleo._tambo_del_request()
    try:
        conciliacion.guardar_mapeo(tambo, request.json or {},
                                   usuario=auth.usuario_actual(),
                                   ahora=datetime.datetime.now().isoformat(timespec="seconds"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        return jsonify(_conciliacion_estado(tambo))
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502


def _pedir_conversion(key: str, traer):
    """Lo guardado para una pantalla de conversión. Lo que falta, venció o falló se manda a calcular aparte; después de
    dos fallos seguidos espera `ESPERA_TRAS_FALLO_S`.

    Devuelve (lo guardado o None, si quedó calculándose, y —solo si venció— de cuándo es lo que se muestra)."""
    data, fresco = nucleo._cache_get(key, allow_stale=True, ttl=nucleo.CONVERSION_CACHE_TTL_S)
    lectura = nucleo._de_cuando(key, nucleo.CONVERSION_CACHE_TTL_S)      # antes de mandar a calcular: habla de lo que se leyó
    calcular = data is None or ((data.get("error") or not fresco) and not nucleo._en_espera(key))
    if calcular:                                           # si ya hay otro calculándolo, este hilo no hace nada
        threading.Thread(target=nucleo._recalcular_conversion, args=(key, traer), daemon=True).start()
    if lectura:
        lectura["recalculando"] = calcular
    return data, calcular, lectura


def _traer_conversion_historica(tambo: str, herd, desde: datetime.date) -> dict:
    """Lo que se guarda para «Conversión histórica», desde la fecha pedida."""
    # Se corta en el último día COMPLETO de AnimalDaily. Los dos sistemas no van al día parejo —DelPro queda unos cinco
    # días atrás y Haasten tiene lo de hoy—, así que la última semana sale calculada contra dos días de leche y da una
    # barra que no significa nada.
    d_dias = db.run_query(conciliacion.sql_dias_animaldaily(herd), tambo=tambo, max_rows=60)
    ultimo = conciliacion.ultimo_dia_completo(d_dias)
    hasta = (datetime.date.fromisoformat(ultimo["fecha"]) if ultimo["fecha"]
             else datetime.date.today())
    consumos = proveedores.de(tambo).consumos(desde, hasta)
    ms, _diag = alimentacion.ms_por_lote_dia(consumos)
    # Valorización: en su propio try/except, como en la pestaña de conversión. La serie física no puede caerse porque
    # falte una planilla que el tambo mantiene a mano.
    costo, precio_litro, res_precios = {}, None, {}
    try:
        pr = nucleo._precios_para_costear(tambo)
        _dc = {}
        if pr.get("precios"):
            costo, _dc = alimentacion.costo_por_lote_dia(consumos, pr["precios"])
        precio_litro = pr.get("precio_litro")
        res_precios = precios_alimentos.resumen(datos=pr, estimados_en_uso=_dc.get("ingredientes_estimados"))
    except Exception as exc:  # noqa: BLE001
        res_precios = {"error": str(exc)}
    datos = {
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "ms": {f"{l}|{f.isoformat()}": v for (l, f), v in ms.items()},
        "costo": {f"{l}|{f.isoformat()}": v for (l, f), v in costo.items()},
        "precio_litro": precio_litro,
        "precios": res_precios,
        "prod_dia": db.run_query(alimentacion.sql_produccion_grupo_dia(desde, hasta, herd),
                                 tambo=tambo, max_rows=20000),
        "solidos": db.run_query(conversion_historica.sql_solidos_por_control(desde, hasta, herd),
                                tambo=tambo, max_rows=200),
        "ordene": db.run_query(conversion_historica.sql_grupos_ordene(salas.grupos_subquery(tambo), herd),
                               tambo=tambo, max_rows=200),
        "lactancia": db.run_query(
            conversion_historica.sql_produccion_por_lactancia(salas.grupos_subquery(tambo), desde, hasta, herd),
            tambo=tambo, max_rows=20000),
    }
    entregas, sin_dato = nucleo._entregas_para_solidos(tambo)
    datos["usina"] = {"entregas": entregas, "sin_dato": sin_dato}
    return datos


@nucleo.app.get("/api/alimentacion/conversion")
@auth.requiere_rol("admin")
def api_alimentacion_conversion():
    """Eficiencia de conversión: kg de sólidos por kg de materia seca, y kg de leche
    corregida por energía (grasa + proteína + lactosa) por kg de materia seca, por
    grupo y por vaca. Ver `alimentacion.py` — es una medida de GRUPO, la materia seca
    por vaca es un reparto del corral, y la lactosa no está medida en todos los tambos
    (`pct_lactosa_medida` dice cuánto)."""
    tambo = nucleo._tambo_del_request()
    herd = rebano.por_defecto(tambo)
    try:
        dias = min(int(request.args.get("dias") or alimentacion.DIAS_DEFECTO),
                   alimentacion.RANGO_MAX_DIAS)
    except ValueError:
        return jsonify({"error": "Cantidad de días inválida."}), 400

    mapeo = conciliacion.lote_de_grupo(tambo)
    if not mapeo:
        return jsonify({"error": "Todavía no hay ningún lote asignado a un grupo. "
                                 "Definí el mapeo en la pestaña «Conciliación de grupos» "
                                 "y volvé acá."}), 409

    data, calculando, lectura = _pedir_conversion(f"{tambo}:alim_conversion:{herd}:{dias}",
                                                  lambda: nucleo._traer_conversion(tambo, herd, dias))
    if data is None or (data.get("error") and calculando):
        return jsonify({"calentando": True,
                        "mensaje": "Calculando la conversión (leche, sólidos y "
                                   "materia seca de las últimas semanas)…"}), 202

    if data.get("error"):
        return jsonify({"error": data["error"]}), 502

    def _por_lote_fecha(d):
        """El caché guarda las claves como 'lote|fecha' (JSON no admite tuplas)."""
        out = {}
        for clave, v in (d or {}).items():
            lote, fecha = clave.rsplit("|", 1)
            out[(lote, datetime.date.fromisoformat(fecha))] = v
        return out

    salida = alimentacion.analizar(
        data["prod_dia"], data["prod_vaca"], data["solidos"],
        _por_lote_fecha(data["ms"]),
        conciliacion.grupos_de(data["grupos"]), mapeo, data["diagnostico"],
        costo_lote_dia=_por_lote_fecha(data.get("costo")),
        precio_litro=data.get("precio_litro"), composicion=nucleo._composicion_del_tambo(tambo, data))
    salida.update({"desde": data["desde"], "hasta": data["hasta"], "dias": dias, **lectura})
    return jsonify(salida)


@nucleo.app.get("/api/alimentacion/conversion-historica")
@auth.requiere_rol("admin")
def api_alimentacion_conversion_historica():
    """Cómo varió la conversión semana a semana, y los sólidos mes a mes.

    Ver `conversion_historica.py`. La pestaña hermana («Eficiencia de
    conversión») contesta cuánto convierte hoy cada rodeo; esta contesta si
    viene mejorando, que es lo que dice si un cambio de ración sirvió.
    """
    tambo = nucleo._tambo_del_request()
    herd = rebano.por_defecto(tambo)
    hoy = datetime.date.today()
    try:
        desde = datetime.date.fromisoformat(
            request.args.get("desde") or conversion_historica.INICIO_ALIMENTACION)
    except ValueError:
        return jsonify({"error": "Fecha de inicio inválida."}), 400
    # Antes de que arrancara el sistema de alimentación no hay con qué cruzar
    # la leche: pedir más atrás devolvería semanas vacías, no historia.
    desde = max(desde, datetime.date.fromisoformat(
        conversion_historica.INICIO_ALIMENTACION))
    desde = max(desde, hoy - datetime.timedelta(days=conversion_historica.RANGO_MAX_DIAS))

    mapeo = conciliacion.lote_de_grupo(tambo)
    if not mapeo:
        return jsonify({"error": "Todavía no hay ningún lote asignado a un grupo. "
                                 "Definí el mapeo en la pestaña «Conciliación de grupos» "
                                 "y volvé acá."}), 409

    data, calculando, lectura = _pedir_conversion(f"{tambo}:alim_conv_hist:{herd}:{desde.isoformat()}",
                                                  lambda: _traer_conversion_historica(tambo, herd, desde))
    if data is None or (data.get("error") and calculando):
        return jsonify({"calentando": True,
                        "mensaje": "Reconstruyendo la historia de conversión "
                                   "(leche diaria y descargas de mixer)…"}), 202

    if data.get("error"):
        return jsonify({"error": data["error"]}), 502

    def _por_lote_fecha(d):
        out = {}
        for clave, v in (d or {}).items():
            lote, fecha = clave.rsplit("|", 1)
            out[(lote, datetime.date.fromisoformat(fecha))] = v
        return out

    usina = nucleo._usina_guardada(tambo, data)
    composicion = composicion_leche.preparar_historia(configuracion_tambo.config_de(tambo), usina.get("entregas"),
                                                      usina.get("sin_dato"))
    salida = conversion_historica.armar(
        data["prod_dia"], _por_lote_fecha(data["ms"]), mapeo, data["solidos"],
        datetime.date.fromisoformat(data["hasta"]),
        [f[0] for f in data["ordene"]["rows"]],
        costo_lote_dia=_por_lote_fecha(data.get("costo")),
        precio_litro=data.get("precio_litro"), composicion=composicion)
    salida["por_lactancia"] = conversion_historica.lactancia(
        data["lactancia"], datetime.date.fromisoformat(data["hasta"]))
    salida.update({"desde": data["desde"], "hasta": data["hasta"],
                   "composicion": {k: composicion[k] for k in ("fuente", "manual", "sin_usina")},
                   "precios": data.get("precios") or {}, **lectura})
    return jsonify(salida)
