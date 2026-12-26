# -*- coding: utf-8 -*-
"""LactIA — rutas de «reproduccion». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import threading

from flask import jsonify, request
import auth
import clima
import db
import gestacion
import inseminacion
import parametros
import partos_secados
import performance
import preneces
import proyeccion
import rebano
import reporte_repro
import reporte_repro_envio
import reproduccion
import tambos
import tasa_prenez

import app as nucleo


# --- Proyección de rebaños ---------------------------------------------------
# Depende del estado reproductivo de hoy, que cambia de a poco: TTL largo.
PROYECCION_CACHE_TTL_S = 3600  # 1 hora


def _clave_proyeccion(tambo, desde, hasta):
    return f"{tambo}:proyeccion:{desde}:{hasta}"


def _refresh_proyeccion_async(tambo, desde, hasta):
    herd = rebano.por_defecto(tambo)
    # Los dias de gestacion y el periodo seco salen de lo que tiene
    # configurado el tambo en DelPro, no de constantes del codigo.
    gestacion = parametros.valor("dias_gestacion", tambo)
    seco = parametros.valor("dias_secado", tambo)
    key = _clave_proyeccion(tambo, desde, hasta)
    with nucleo._cache_lock:
        if nucleo._ocupada(key):
            return
        nucleo._refreshing.add(key)

    # El histórico arranca antes de lo pedido para poder comparar contra el
    # mismo mes del año pasado y para reconstruir el balance hacia atrás.
    ini = proyeccion._sumar_meses(desde, -14)
    fin_hist = proyeccion._mes(datetime.date.today())

    def worker():
        try:
            data = {
                "lact": db.run_query(proyeccion.sql_lactantes_hoy(herd), tambo=tambo, max_rows=5),
                "partos_reales": db.run_query(proyeccion.sql_partos_reales(ini, fin_hist, herd),
                                              tambo=tambo, max_rows=200),
                "partos_prev": db.run_query(proyeccion.sql_partos_previstos(herd, gestacion), tambo=tambo, max_rows=200),
                "salidas": db.run_query(proyeccion.sql_salidas_reales(ini, fin_hist, herd),
                                        tambo=tambo, max_rows=200),
                "kg": db.run_query(proyeccion.sql_kg_por_vaca(ini, fin_hist, herd), tambo=tambo, max_rows=200),
                "descartadas": db.run_query(proyeccion.sql_preneces_descartadas(herd), tambo=tambo, max_rows=5),
                "lact_hist": db.run_query(proyeccion.sql_lactantes_historico(ini, fin_hist, herd),
                                          tambo=tambo, max_rows=200),
            }
            nucleo._cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            nucleo._anotar_resultado(key, False, exc)
        else:
            nucleo._anotar_resultado(key, True)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@nucleo.app.get("/api/proyeccion/rebanos")
@auth.requiere_rol("admin")
def api_proyeccion_rebanos():
    """"Proyección de rebaños": evolución mensual de vacas lactantes y
    producción, real hacia atrás y proyectada hacia adelante, con comparación
    contra el mismo mes del año pasado. Réplica del informe de DelPro.

    Ver `proyeccion.py` para el modelo: la ecuación de balance y la fórmula de
    producción están verificadas contra el informe; los partos previstos salen
    solo de preñeces confirmadas, así que a largo plazo quedan por debajo de
    los de DelPro (que además simula preñeces futuras)."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    patron = "%Y-%m"
    try:
        desde = request.args.get("desde") or proyeccion._sumar_meses(proyeccion._mes(hoy), -5)
        hasta = request.args.get("hasta") or proyeccion._sumar_meses(proyeccion._mes(hoy), 11)
        datetime.datetime.strptime(desde, patron)
        datetime.datetime.strptime(hasta, patron)
    except ValueError:
        return jsonify({"error": "Meses inválidos (se espera AAAA-MM)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if len(proyeccion.rango_meses(desde, hasta)) > proyeccion.RANGO_MESES_MAX:
        return jsonify({"error": f"El rango no puede superar {proyeccion.RANGO_MESES_MAX} meses."}), 400

    key = _clave_proyeccion(tambo, desde, hasta)
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=PROYECCION_CACHE_TTL_S)
    if data is None:
        _refresh_proyeccion_async(tambo, desde, hasta)
        return nucleo._esperando(key, "Calculando proyección de rebaños…")
    if not fresh:
        _refresh_proyeccion_async(tambo, desde, hasta)

    resultado = proyeccion.analizar(data["lact"], data["partos_reales"], data["partos_prev"],
                                    data["salidas"], data["kg"], data["descartadas"],
                                    data["lact_hist"], desde, hasta, hoy,
                                    gestacion=parametros.valor("dias_gestacion", tambo),
                                    periodo_seco=parametros.valor("dias_secado", tambo))
    resultado["desde"] = desde
    resultado["hasta"] = hasta
    return jsonify(resultado)


# --- Análisis reproductivo ---------------------------------------------------
REPRO_CACHE_TTL_S = 3600  # 1 hora: el estado reproductivo cambia de a poco


@nucleo.app.get("/api/reproduccion/metas")
@auth.requiere_rol("admin")
def api_reproduccion_metas():
    """Catálogo de indicadores con la meta y condición vigentes de cada uno."""
    return jsonify({"metas": reproduccion.metas(),
                    "condiciones": list(reproduccion.CONDICIONES)})


@nucleo.app.post("/api/reproduccion/metas")
@auth.requiere_rol("admin")
def api_reproduccion_guardar_metas():
    """Guarda metas y condiciones. Body: {"cambios": {clave: {meta, condicion}}}. Valen para todos los tambos."""
    if not auth.es_superadmin():
        return jsonify({"error": "Las metas valen para todos los tambos: las cambia el superadministrador."}), 403
    cambios = (request.json or {}).get("cambios") or {}
    try:
        actualizadas = reproduccion.guardar_metas(cambios)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"metas": actualizadas, "guardados": len(cambios)})


def _refresh_repro_async(tambo, rangos, key):
    with nucleo._cache_lock:
        if nucleo._ocupada(key):
            return
        nucleo._refreshing.add(key)

    def worker():
        try:
            hoy = datetime.date.today().isoformat()
            data = {}
            for nombre, (desde, hasta, herd) in rangos.items():
                # Inventario reconstruido a varias fechas del rango y luego
                # promediado: el inventario de un trimestre es el promedio del
                # trimestre, no el de un día suelto.
                data[f"{nombre}:inv"] = db.run_query(
                    reproduccion.sql_inventario_historico(
                        reproduccion.fechas_muestra(desde, hasta), herd,
                        parametros.valor("dias_secado", tambo)),
                    tambo=tambo, max_rows=40)
                data[f"{nombre}:prenez"] = db.run_query(
                    reproduccion.sql_prenez_por_del(desde, hasta, herd), tambo=tambo, max_rows=20)
                # Ventanas de ciclos, contadas hacia atrás desde el fin del rango.
                for suf, ciclos in (("c1", 1), ("c3", 3), ("c12", 18)):
                    data[f"{nombre}:{suf}"] = db.run_query(
                        reproduccion.sql_servicios_por_ciclo(
                            hasta, ciclos, herd, parametros.valor("ciclo_celo", tambo)),
                        tambo=tambo, max_rows=200)
                data[f"{nombre}:ab3c"] = db.run_query(
                    reproduccion.sql_abortos(
                        (datetime.date.fromisoformat(hasta)
                         - datetime.timedelta(days=3 * reproduccion.CICLO_DIAS)).isoformat(),
                        hasta, herd), tambo=tambo, max_rows=20)
                data[f"{nombre}:ab12m"] = db.run_query(
                    reproduccion.sql_abortos(
                        (datetime.date.fromisoformat(hasta)
                         - datetime.timedelta(days=365)).isoformat(),
                        hasta, herd), tambo=tambo, max_rows=20)
                # Indicadores del presente: dependen del rebaño, no del rango.
                data[f"{nombre}:pren"] = db.run_query(
                    reproduccion.sql_pct_prenadas(herd), tambo=tambo, max_rows=5)
                data[f"{nombre}:no_insem"] = db.run_query(
                    reproduccion.sql_no_inseminar(herd), tambo=tambo, max_rows=5)
                data[f"{nombre}:es_actual"] = hasta >= hoy
            nucleo._cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            nucleo._anotar_resultado(key, False, exc)
        else:
            nucleo._anotar_resultado(key, True)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


@nucleo.app.get("/api/reproduccion/resultados")
@auth.requiere_rol("admin")
def api_reproduccion_resultados():
    """Evalúa el rodeo contra las metas, para dos rangos comparables.

    Réplica del informe de metas reproductivas de DelPro. Ver
    `reproduccion.py`: la calibración de metas es exacta, los valores medidos
    dependen de los eventos reproductivos de DDM y cada indicador declara su
    nivel de confianza."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    def leer(nombre, defecto):
        val = request.args.get(nombre)
        if not val:
            return defecto
        return datetime.datetime.strptime(val, "%Y-%m-%d").date()
    try:
        d1 = leer("desde1", datetime.date(hoy.year - 1, 1, 1))
        h1 = leer("hasta1", datetime.date(hoy.year - 1, 12, 31))
        d2 = leer("desde2", datetime.date(hoy.year, 1, 1))
        h2 = leer("hasta2", hoy)
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if d1 > h1:
        d1, h1 = h1, d1
    if d2 > h2:
        d2, h2 = h2, d2

    # Rebaño por rango: la base la comparten varios tambos (ver `rebano.py`).
    # Por defecto, el del tambo; "todos" para no filtrar.
    def leer_herd(nombre):
        v = (request.args.get(nombre) or "").strip()
        if not v:
            return rebano.por_defecto(tambo)
        if v.lower() == rebano.TODOS:
            return rebano.TODOS
        try:
            return int(v)
        except ValueError:
            raise ValueError(f"Rebaño inválido: {v!r}")
    try:
        herd1, herd2 = leer_herd("rebano1"), leer_herd("rebano2")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    rangos = {"r1": (d1.isoformat(), h1.isoformat(), herd1),
              "r2": (d2.isoformat(), h2.isoformat(), herd2)}
    key = f"{tambo}:repro:{d1}:{h1}:{herd1}:{d2}:{h2}:{herd2}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if data is None:
        _refresh_repro_async(tambo, rangos, key)
        return nucleo._esperando(key, "Evaluando indicadores reproductivos…")
    if not fresh:
        _refresh_repro_async(tambo, rangos, key)

    def valores(nombre):
        return reproduccion.valores_de_rango(
            data[f"{nombre}:inv"], data[f"{nombre}:pren"], data[f"{nombre}:prenez"],
            data[f"{nombre}:c1"], data[f"{nombre}:c3"], data[f"{nombre}:c12"],
            data[f"{nombre}:ab3c"], data[f"{nombre}:ab12m"], data[f"{nombre}:no_insem"],
            es_actual=data.get(f"{nombre}:es_actual", False))

    resultado = reproduccion.armar(
        valores("r1"), valores("r2"),
        {"desde": rangos["r1"][0], "hasta": rangos["r1"][1], "rebano": herd1},
        {"desde": rangos["r2"][0], "hasta": rangos["r2"][1], "rebano": herd2},
        espera_voluntaria=parametros.valor("espera_voluntaria", tambo),
        ciclo_dias=parametros.valor("ciclo_celo", tambo))
    return jsonify(resultado)


@nucleo.app.get("/api/reproduccion/preneces")
@auth.requiere_rol("admin")
def api_reproduccion_preneces():
    """"Indicadores de Preñez": cuándo quedan preñados los animales, por tramo
    de días en ordeñe y por mes. Réplica del "Gráfico de preñez" de DelPro
    (verificado: 1.382 concepciones en 26/07/2025-26/07/2026, 587 L1 y 795
    L2+). Ver `preneces.py`."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=365))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > preneces.RANGO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {preneces.RANGO_MAX_DIAS} días."}), 400

    tipo = (request.args.get("tipo") or preneces.TIPO_VACAS).lower()
    if tipo not in preneces.TIPOS:
        return jsonify({"error": f"Tipo inválido (esperado: {', '.join(preneces.TIPOS)})."}), 400
    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    key = f"{tambo}:preneces:{desde}:{hasta}:{tipo}:{herd}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    # Lo mismo en todas las pantallas de Reproducción: se muestra lo último que haya y, si venció (o no
    # hay nada), se vuelve a calcular aparte. Solo se contesta «calculando» cuando no hay qué mostrar.
    if not fresh:
        def worker(k=key):
            with nucleo._cache_lock:
                if nucleo._ocupada(k):
                    return
                nucleo._refreshing.add(k)

            def run():
                try:
                    nucleo._cache_set(k, {
                        dim: db.run_query(
                            preneces.sql_concepciones(desde.isoformat(), hasta.isoformat(),
                                                      tipo, dim, herd),
                            tambo=tambo, max_rows=100)
                        for dim in ("deo", "mes")})
                except Exception as exc:  # noqa: BLE001
                    nucleo._anotar_resultado(k, False, exc)
                else:
                    nucleo._anotar_resultado(k, True)
                finally:
                    with nucleo._cache_lock:
                        nucleo._refreshing.discard(k)

            threading.Thread(target=run, daemon=True).start()
        worker()
    if data is None:
        return nucleo._esperando(key, "Calculando indicadores de preñez…")

    return jsonify({
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "tipo": tipo, "rebano": herd,
        "deo": preneces.analizar(data["deo"], "deo", tipo),
        "mes": preneces.analizar(data["mes"], "mes", tipo),
        "tramos_deo": [t[0] for t in preneces.TRAMOS_DEO],
    })


@nucleo.app.get("/api/reproduccion/performance")
@auth.requiere_rol("admin")
def api_reproduccion_performance():
    """"Performance": curva de lactancia y peak por número de lactancia, o
    distribución de la producción por lactancia, grupo y días en ordeñe.
    Ver `performance.py`."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()

    def leer(nombre, defecto):
        v = request.args.get(nombre)
        return datetime.datetime.strptime(v, "%Y-%m-%d").date() if v else defecto
    try:
        hasta = leer("hasta", hoy)
        desde = leer("desde", hasta - datetime.timedelta(days=365))
        comp_hasta = leer("comp_hasta", None)
        comp_desde = leer("comp_desde", None)
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > performance.RANGO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {performance.RANGO_MAX_DIAS} días."}), 400

    reporte = (request.args.get("reporte") or performance.REPORTE_PEAK).lower()
    if reporte not in performance.REPORTES:
        return jsonify({"error": f"Reporte inválido (esperado: {', '.join(performance.REPORTES)})."}), 400

    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    comparar = bool(comp_desde and comp_hasta)
    key = (f"{tambo}:perf:{reporte}:{desde}:{hasta}:{herd}"
           f":{comp_desde if comparar else ''}:{comp_hasta if comparar else ''}")
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with nucleo._cache_lock:
            arrancar = not nucleo._ocupada(key)
            if arrancar:
                nucleo._refreshing.add(key)

        def run(k=key):
            d, h = desde.isoformat(), hasta.isoformat()
            try:
                if reporte == performance.REPORTE_PEAK:
                    res = {
                        "curva": db.run_query(performance.sql_curva(d, h, herd),
                                              tambo=tambo, max_rows=100),
                        "peak": db.run_query(performance.sql_peak(d, h, herd),
                                             tambo=tambo, max_rows=20),
                    }
                    if comparar:
                        res["curva_comp"] = db.run_query(
                            performance.sql_curva(comp_desde.isoformat(),
                                                  comp_hasta.isoformat(), herd),
                            tambo=tambo, max_rows=100)
                else:
                    res = {dim: db.run_query(performance.sql_distribucion(d, h, dim, herd),
                                             tambo=tambo, max_rows=100)
                           for dim in ("lactancia", "grupo", "deo")}
                    res["concentracion"] = db.run_query(
                        performance.sql_concentracion(d, h, herd), tambo=tambo, max_rows=20)
                nucleo._cache_set(k, res)
            except Exception as exc:  # noqa: BLE001
                nucleo._anotar_resultado(k, False, exc)
            else:
                nucleo._anotar_resultado(k, True)
            finally:
                with nucleo._cache_lock:
                    nucleo._refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return nucleo._esperando(key, "Calculando performance…")

    base = {"desde": desde.isoformat(), "hasta": hasta.isoformat(),
            "reporte": reporte, "rebano": herd}
    if reporte == performance.REPORTE_PEAK:
        base.update(performance.armar_peak(data["curva"], data["peak"], data.get("curva_comp")))
        if comparar:
            base["comp_desde"] = comp_desde.isoformat()
            base["comp_hasta"] = comp_hasta.isoformat()
    else:
        base.update(performance.armar_distribucion(
            {d: data[d] for d in ("lactancia", "grupo", "deo")}, data["concentracion"]))
    return jsonify(base)


@nucleo.app.get("/api/reproduccion/bajas_terneros")
@auth.requiere_rol("admin")
def api_bajas_terneros():
    """Terneros nacidos en el período que se dieron de baja antes de los 90
    días de vida, con el motivo real. Ver `reproduccion.sql_bajas_terneros`:
    la lista trae cualquier salida temprana (puede incluir ventas/traslados) y
    las nacidas muertas."""
    tambo = nucleo._tambo_del_request()
    try:
        meses = max(1, min(24, int(request.args.get("meses") or 6)))
        riesgo_dias = max(1, min(365, int(request.args.get("riesgo_dias")
                                          or reproduccion.RIESGO_TERNEROS_DIAS)))
    except ValueError:
        return jsonify({"error": "Parámetros numéricos inválidos."}), 400
    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    # La ventana se censura en el extremo reciente: un ternero nacido hace
    # menos de `riesgo_dias` todavía no completó su ventana de riesgo, así que
    # no se sabe si va a tener una salida temprana o no. Incluirlo como "no
    # tuvo baja" infla el número de partos "sanos" con casos que en realidad
    # todavía están en juego — misma trampa que la tasa de concepción censada
    # documentada en CLAUDE.md.
    # El fin de la ventana se ancla en el último día completo con datos, que avanza: se vuelve a
    # consultar al vencer.
    ancla = nucleo._ultimo_dia_datos(tambo, herd, al_dia=True)
    hasta = ancla - datetime.timedelta(days=riesgo_dias)
    desde = hasta - datetime.timedelta(days=30 * meses)

    try:
        dp = db.run_query(reproduccion.sql_partos_periodo(str(desde), str(hasta), herd),
                          tambo=tambo, max_rows=5)
        db_ = db.run_query(reproduccion.sql_bajas_terneros(str(desde), str(hasta),
                                                           riesgo_dias, herd),
                           tambo=tambo, max_rows=5000)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502

    partos = int(dp["rows"][0][0] or 0) if dp["rows"] else 0
    salida = reproduccion.armar_bajas_terneros(
        db_["columns"], db_["rows"], partos, str(desde), str(hasta), riesgo_dias)
    return jsonify(salida)


@nucleo.app.get("/api/reproduccion/partos_secados")
@auth.requiere_rol("admin")
def api_partos_secados():
    """"Partos y Secados Proyectados": qué vaca pare y cuál hay que secar, y la
    proyección mensual de vacas en ordeñe que sale de ahí. Ver
    `partos_secados.py`."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()

    categoria = (request.args.get("categoria") or "todas").lower()
    if categoria not in partos_secados.CATEGORIAS:
        return jsonify({"error": f"Categoría inválida (esperado: "
                                 f"{', '.join(partos_secados.CATEGORIAS)})."}), 400
    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400
    try:
        meses = max(3, min(24, int(request.args.get("meses") or 9)))
        descarte = request.args.get("descarte")
        descarte = int(descarte) if descarte not in (None, "") else None
    except ValueError:
        return jsonify({"error": "Parámetros numéricos inválidos."}), 400

    key = f"{tambo}:partos_secados:{categoria}:{herd}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=PROYECCION_CACHE_TTL_S)
    if not fresh:
        with nucleo._cache_lock:
            arrancar = not nucleo._ocupada(key)
            if arrancar:
                nucleo._refreshing.add(key)

        def run(k=key):
            try:
                nucleo._cache_set(k, {
                    "esperados": db.run_query(partos_secados.sql_esperados(
                        categoria, herd, parametros.valor("dias_gestacion", tambo),
                        parametros.valor("dias_secado", tambo)),
                                              tambo=tambo, max_rows=4000),
                    "descarte": db.run_query(partos_secados.sql_descarte_mensual(herd),
                                             tambo=tambo, max_rows=5),
                    "vo": db.run_query(partos_secados.sql_vo_hoy(herd), tambo=tambo, max_rows=5),
                })
            except Exception as exc:  # noqa: BLE001
                nucleo._anotar_resultado(k, False, exc)
            else:
                nucleo._anotar_resultado(k, True)
            finally:
                with nucleo._cache_lock:
                    nucleo._refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return nucleo._esperando(key, "Proyectando partos y secados…")

    resultado = partos_secados.analizar(data["esperados"], data["descarte"], data["vo"],
                                        hoy, meses=meses, descarte_manual=descarte)
    resultado.update({"categoria": categoria, "rebano": herd,
                      "categorias": partos_secados.CATEGORIAS})
    return jsonify(resultado)


@nucleo.app.get("/api/reproduccion/parametros")
@auth.requiere_rol("admin")
def api_reproduccion_parametros():
    """Parámetros reproductivos configurados en DelPro (`ReproductionSetting`),
    que son los que gobiernan todos los cálculos. Ver `parametros.py`."""
    tambo = nucleo._tambo_del_request()
    key = f"{tambo}:parametros_repro"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=1800)
    if data is None:
        try:
            data = db.run_query(parametros.SQL, tambo=tambo, max_rows=60)
            nucleo._cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": str(exc)}), 502
    elif not fresh:
        nucleo._refresh_async(tambo, "parametros_repro", parametros.SQL)
    return jsonify({"parametros": parametros.listado(data, tambo), "tambo": tambo,
                    "tambo_nombre": tambos.nombre_de(tambo)})


@nucleo.app.post("/api/reproduccion/parametros")
@auth.requiere_rol("admin")
def api_reproduccion_guardar_parametros():
    """Guarda los valores propios del tambo, que pisan a los de DelPro.

    Body: {"cambios": {clave: numero}}. Un valor vacío borra el ajuste y hace
    que ese parámetro vuelva a tomar lo que dice DelPro."""
    tambo = nucleo._tambo_del_request()
    try:
        parametros.guardar_ajustes(tambo, (request.json or {}).get("cambios") or {})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    # Los cálculos cacheados quedaron hechos con los valores viejos.
    with nucleo._cache_lock:
        for k in [k for k in nucleo._cache if k.startswith(f"{tambo}:")]:
            nucleo._cache.pop(k, None)
    key = f"{tambo}:parametros_repro"
    data, _ = nucleo._cache_get(key, allow_stale=True, ttl=1800)
    if data is None:
        data = db.run_query(parametros.SQL, tambo=tambo, max_rows=60)
        nucleo._cache_set(key, data)
    return jsonify({"parametros": parametros.listado(data, tambo),
                    "ajustes": parametros.ajustes_de(tambo)})


@nucleo.app.get("/api/reproduccion/tasa_prenez")
@auth.requiere_rol("admin")
def api_tasa_prenez():
    """"Tasa de preñez": el embudo aptas → celo → servicio → preñez, por ciclo
    de 21 días o por mes. Ver `tasa_prenez.py`."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=365))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > tasa_prenez.RANGO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {tasa_prenez.RANGO_MAX_DIAS} días."}), 400

    tipo = (request.args.get("tipo") or tasa_prenez.TIPO_VACA).lower()
    if tipo not in tasa_prenez.TIPOS:
        return jsonify({"error": f"Tipo inválido (esperado: {', '.join(tasa_prenez.TIPOS)})."}), 400
    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    # Los umbrales salen de la configuración del tambo, no de constantes.
    pev = parametros.valor("espera_voluntaria", tambo)
    ciclo = parametros.valor("ciclo_celo", tambo)
    edad = parametros.valor("novillas_primera_ia", tambo, 447)

    key = f"{tambo}:tasa_prenez:{desde}:{hasta}:{tipo}:{herd}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with nucleo._cache_lock:
            arrancar = not nucleo._ocupada(key)
            if arrancar:
                nucleo._refreshing.add(key)

        def run(k=key):
            try:
                salida = {}
                for dim in (tasa_prenez.DIM_CICLO, tasa_prenez.DIM_MES):
                    vs = tasa_prenez.ventanas(desde.isoformat(), hasta.isoformat(), dim, ciclo)
                    # Una sola consulta para todas las ventanas: antes era una
                    # por ventana y tardaba ~166 s en total.
                    salida[dim] = {
                        "ventanas": vs,
                        "datos": db.run_query(
                            tasa_prenez.sql_embudo(vs, tipo, pev, edad, herd),
                            tambo=tambo, max_rows=100),
                    }
                nucleo._cache_set(k, salida)
            except Exception as exc:  # noqa: BLE001
                nucleo._anotar_resultado(k, False, exc)
            else:
                nucleo._anotar_resultado(k, True)
            finally:
                with nucleo._cache_lock:
                    nucleo._refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return nucleo._esperando(key, "Calculando el embudo reproductivo…")

    return jsonify({
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "tipo": tipo, "rebano": herd,
        "ciclo": tasa_prenez.analizar(data["ciclo"]["datos"], data["ciclo"]["ventanas"],
                                      tipo, ciclo, pev),
        "mes": tasa_prenez.analizar(data["mes"]["datos"], data["mes"]["ventanas"],
                                    tipo, ciclo, pev),
    })


@nucleo.app.get("/api/reproduccion/gestacion")
@auth.requiere_rol("admin")
def api_reproduccion_gestacion():
    """"Análisis de Gestación": duración real de las gestaciones por mes de
    parto, contra el parámetro de días de gestación que usa el tambo.
    Ver `gestacion.py`."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=365))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days > gestacion.RANGO_MAX_DIAS:
        return jsonify({"error": f"El rango no puede superar {gestacion.RANGO_MAX_DIAS} días."}), 400

    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    key = f"{tambo}:gestacion:{desde}:{hasta}:{herd}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with nucleo._cache_lock:
            arrancar = not nucleo._ocupada(key)
            if arrancar:
                nucleo._refreshing.add(key)

        def run(k=key):
            d, h = desde.isoformat(), hasta.isoformat()
            try:
                nucleo._cache_set(k, {
                    "mes": db.run_query(gestacion.sql_por_mes(d, h, herd),
                                        tambo=tambo, max_rows=200),
                    "dist": db.run_query(gestacion.sql_distribucion(d, h, herd),
                                         tambo=tambo, max_rows=300),
                })
            except Exception as exc:  # noqa: BLE001
                nucleo._anotar_resultado(k, False, exc)
            else:
                nucleo._anotar_resultado(k, True)
            finally:
                with nucleo._cache_lock:
                    nucleo._refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return nucleo._esperando(key, "Analizando gestaciones…")

    resultado = gestacion.analizar(data["mes"], data["dist"],
                                   parametros.valor("dias_gestacion", tambo))
    resultado.update({"desde": desde.isoformat(), "hasta": hasta.isoformat(), "rebano": herd})
    return jsonify(resultado)


def sql_servicios_mensuales(desde, hasta, herd):
    """Servicios y concepciones por mes. Una concepción es un servicio que
    después tuvo un chequeo de preñez positivo apuntándole. Cuentan también los
    de los animales que ya se fueron (`rebano.filtro_del_animal`)."""
    return f"""
        WITH serv AS (
            SELECT FORMAT(ae.DateAndTime, 'yyyy-MM') AS mes,
                   CASE WHEN EXISTS (SELECT 1 FROM EventPregCheck p
                                     WHERE p.EffectiveInsemination = i.OID AND p.Result = 1)
                        THEN 1 ELSE 0 END AS quedo
            FROM EventInsemination i
            JOIN AbstractAnimalEvent ae ON ae.OID = i.OID AND ae.GCRecord IS NULL
            WHERE ae.DateAndTime >= '{desde}' AND ae.DateAndTime <= '{hasta}'
              AND ae.LactationNumber >= 1
              AND {rebano.filtro_del_animal('ae.BasicAnimal', herd)}
        )
        SELECT mes, COUNT(*) AS servicios, SUM(quedo) AS concepciones
        FROM serv GROUP BY mes
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 25)
    """


@nucleo.app.get("/api/reproduccion/ith")
@auth.requiere_rol("admin")
def api_reproduccion_ith():
    """Estrés calórico contra reproducción: servicios, concepción e ITH por mes.

    Ver `clima.py` — el análisis mostró que la hipótesis simple ("el calor baja
    la concepción") no se sostiene con estos datos, y que lo que se derrumba en
    verano son los servicios. El gráfico está armado para que eso se lea."""
    tambo = nucleo._tambo_del_request()
    hoy = datetime.date.today()
    try:
        hasta = (datetime.datetime.strptime(request.args["hasta"], "%Y-%m-%d").date()
                 if request.args.get("hasta") else hoy)
        desde = (datetime.datetime.strptime(request.args["desde"], "%Y-%m-%d").date()
                 if request.args.get("desde") else hasta - datetime.timedelta(days=730))
    except ValueError:
        return jsonify({"error": "Fechas inválidas (se espera AAAA-MM-DD)."}), 400
    if desde > hasta:
        desde, hasta = hasta, desde

    herd_param = (request.args.get("rebano") or "").strip()
    if not herd_param:
        herd = rebano.por_defecto(tambo)
    elif herd_param.lower() == rebano.TODOS:
        herd = rebano.TODOS
    else:
        try:
            herd = int(herd_param)
        except ValueError:
            return jsonify({"error": f"Rebaño inválido: {herd_param!r}"}), 400

    key = f"{tambo}:ith:{desde}:{hasta}:{herd}"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with nucleo._cache_lock:
            arrancar = not nucleo._ocupada(key)
            if arrancar:
                nucleo._refreshing.add(key)

        def run(k=key):
            try:
                nucleo._cache_set(k, {
                    "servicios": db.run_query(
                        sql_servicios_mensuales(desde.isoformat(), hasta.isoformat(), herd),
                        tambo=tambo, max_rows=100),
                    "diario": clima.ith_diario(desde.isoformat(), hasta.isoformat()),
                })
            except Exception as exc:  # noqa: BLE001
                nucleo._anotar_resultado(k, False, exc)
            else:
                nucleo._anotar_resultado(k, True)
            finally:
                with nucleo._cache_lock:
                    nucleo._refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return nucleo._esperando(key, "Trayendo el clima y cruzándolo…")

    resultado = clima.armar(data["servicios"], data["diario"], hoy)
    resultado.update({"desde": desde.isoformat(), "hasta": hasta.isoformat(), "rebano": herd})
    return jsonify(resultado)


def _ins_fechas():
    """(desde, hasta) del pedido: por defecto los últimos 18 meses. None si no son fechas válidas o el rango es absurdo."""
    hoy = datetime.date.today()
    try:
        hasta = datetime.date.fromisoformat(request.args["hasta"]) if request.args.get("hasta") else hoy
        desde = datetime.date.fromisoformat(request.args["desde"]) if request.args.get("desde") else hasta - datetime.timedelta(days=548)
    except ValueError:
        return None
    if desde > hasta:
        desde, hasta = hasta, desde
    return None if (hasta - desde).days > 1100 else (desde, hasta)


def _ins_rebano(tambo):
    """El rebaño pedido: el del tambo por defecto, «todos» o un número. False si no sirve."""
    texto = (request.args.get("rebano") or "").strip()
    if not texto:
        return rebano.por_defecto(tambo)
    if texto.lower() == rebano.TODOS:
        return rebano.TODOS
    try:
        return int(texto)
    except ValueError:
        return False


def _ins_clave(tambo, desde, hasta, herd):
    return f"{tambo}:inseminacion:{desde}:{hasta}:{herd}"


@nucleo.app.get("/api/reproduccion/inseminacion")
@auth.requiere_rol("admin")
def api_reproduccion_inseminacion():
    """Eficacia de la inseminación por inseminador, toro y empresa de semen, ajustada por tipo de vaca (ver `inseminacion.py`).

    La lectura de la base (una fila por servicio) se guarda entera y tarda: se calcula en segundo plano y la pantalla
    reintenta (202). La consulta NO se verificó contra SQL Server real."""
    tambo = nucleo._tambo_del_request()
    fechas = _ins_fechas()
    herd = _ins_rebano(tambo)
    if fechas is None or herd is False:
        return jsonify({"error": "Fechas o rebaño inválidos (fechas AAAA-MM-DD, hasta 3 años)."}), 400
    desde, hasta = fechas
    key = _ins_clave(tambo, desde, hasta, herd)
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if not fresh:
        with nucleo._cache_lock:
            arrancar = not nucleo._ocupada(key)
            if arrancar:
                nucleo._refreshing.add(key)

        def run(k=key):
            try:
                try:
                    cols = db.run_query(inseminacion.SQL_COLUMNAS_SEMEN, tambo=tambo, max_rows=200)
                    opcionales = inseminacion.columnas_opcionales(cols["columns"], cols["rows"])
                except Exception as exc:  # noqa: BLE001  (sin poder mirar la tabla de semen se sigue sin empresa)
                    nucleo._registrar("inseminacion (columnas de semen)", exc)
                    opcionales = {"empresa": None, "sexado": None}
                lectura = db.run_query(inseminacion.sql_servicios(desde.isoformat(), hasta.isoformat(), herd, opcionales),
                                       tambo=tambo, max_rows=inseminacion.MAX_FILAS)
                nucleo._cache_set(k, {"columns": lectura["columns"], "rows": lectura["rows"], "opcionales": opcionales,
                               "truncado": bool(lectura.get("truncated")), "desde": desde.isoformat(),
                               "hasta": hasta.isoformat()})
                nucleo._anotar_resultado(k, True)
            except Exception as exc:  # noqa: BLE001
                nucleo._anotar_resultado(k, False, exc)
            finally:
                with nucleo._cache_lock:
                    nucleo._refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return nucleo._esperando(key, "Leyendo las inseminaciones…")
    salida = inseminacion.analizar(data["columns"], data["rows"], data["desde"], data["hasta"], data["opcionales"])
    if data.get("truncado"):
        salida["avisos"].insert(0, f"Había más de {inseminacion.MAX_FILAS} inseminaciones: se leyó solo una parte. Acortá el período.")
    salida["rebano"] = herd
    return jsonify(salida)


@nucleo.app.get("/api/reproduccion/inseminacion/detalle")
@auth.requiere_rol("admin")
def api_reproduccion_inseminacion_detalle():
    """Cómo le va a un inseminador, toro o empresa según tipo de vaca, días en leche, servicio y estación. Usa lo ya leído."""
    tambo = nucleo._tambo_del_request()
    fechas = _ins_fechas()
    herd = _ins_rebano(tambo)
    dim, valor = request.args.get("dim") or "", request.args.get("valor") or ""
    if fechas is None or herd is False or not valor:
        return jsonify({"error": "Pedido inválido."}), 400
    data, _fresca = nucleo._cache_get(_ins_clave(tambo, fechas[0], fechas[1], herd), allow_stale=True, ttl=REPRO_CACHE_TTL_S)
    if data is None:
        return jsonify({"error": "Primero calculá la eficacia de inseminación."}), 409
    try:
        return jsonify(inseminacion.detalle(data["columns"], data["rows"], data["hasta"], dim, valor))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------------------------------------------------------------------------------------------- Reporte reproductivo y de salud (17/12/2026)
# Qué pasó en el rodeo en la última semana (o el último día): inseminaciones, celos, diagnósticos de gestación, partos, abortos, secados,
# tratamientos y enfermedades, leche en retiro. Ver `reporte_repro.py` (consultas, cuentas y textos) y `reporte_repro_envio.py` (el envío programado).

_rr_errores: dict = {}
REPORTE_REPRO_CACHE_TTL_S = 1800


def _rr_dias(valor, defecto):
    try:
        dias = int(valor) if valor not in (None, "") else int(defecto)
    except (TypeError, ValueError):
        return None
    return dias if reporte_repro.DIAS_MIN <= dias <= reporte_repro.DIAS_MAX else None


@nucleo.app.get("/api/reporte-repro")
@auth.requiere_rol("admin")
def api_reporte_repro():
    """El reporte del período para ver en pantalla (con el MISMO texto que se manda). Se calcula en segundo plano: 202 y la pantalla reintenta."""
    tambo = nucleo._tambo_del_request()
    dias = _rr_dias(request.args.get("dias"), reporte_repro_envio.config()["periodo_dias"])
    if dias is None:
        return jsonify({"error": f"El período tiene que ser de {reporte_repro.DIAS_MIN} a {reporte_repro.DIAS_MAX} días."}), 400
    key = f"{tambo}:reporte_repro:{dias}:{datetime.date.today().isoformat()}"
    if request.args.get("refrescar") == "1":
        with nucleo._cache_lock:
            nucleo._cache.pop(key, None)
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=REPORTE_REPRO_CACHE_TTL_S)
    if not fresh:
        with nucleo._cache_lock:
            falla = _rr_errores.pop(key, None) if (data is None and key not in nucleo._refreshing) else None
            if falla is None:
                arrancar = key not in nucleo._refreshing
                if arrancar:
                    nucleo._refreshing.add(key)
        if falla is not None:                                   # el último intento falló: se dice una vez, y el próximo pedido vuelve a probar
            return jsonify({"error": f"No se pudo leer el reporte: {falla}"}), 502

        def run(k=key):
            try:
                nucleo._cache_set(k, nucleo._reporte_repro_leer(tambo, dias))
            except Exception as exc:  # noqa: BLE001
                with nucleo._cache_lock:
                    _rr_errores[k] = str(exc)
                nucleo._registrar(k, exc)
            finally:
                with nucleo._cache_lock:
                    nucleo._refreshing.discard(k)

        if arrancar:
            threading.Thread(target=run, daemon=True).start()
    if data is None:
        return jsonify({"calentando": True, "mensaje": "Leyendo los eventos del período…"}), 202
    return jsonify({"reporte": data, "texto": reporte_repro.texto(data, tambos.nombre_de(tambo))})


def _rr_estado() -> dict:
    cfg = reporte_repro_envio.config()
    prox = reporte_repro_envio.proximo(cfg, datetime.datetime.now())
    return {**cfg, "proximo": prox.isoformat(timespec="minutes") if prox else None,
            "canales": nucleo._ids_de_canales_disponibles(), "tambo": tambos.nombre_de(tambos.principal())}


@nucleo.app.get("/api/reporte-repro/config")
@auth.requiere_rol("admin")
def api_reporte_repro_config():
    return jsonify(_rr_estado())


@nucleo.app.post("/api/reporte-repro/config")
@auth.requiere_rol("admin")
def api_reporte_repro_config_set():
    body = request.json or {}
    try:
        reporte_repro_envio.guardar(body.get("activo"), body.get("dias") or [], body.get("hora"), body.get("periodo_dias"))
    except reporte_repro_envio.ConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(_rr_estado())


@nucleo.app.post("/api/reporte-repro/enviar")
@auth.requiere_rol("admin")
def api_reporte_repro_enviar():
    """«Mandar ahora»: arma el reporte con la base y lo manda de verdad por los canales tildados. No anota nada (no cuenta como el envío programado)."""
    tambo = nucleo._tambo_del_request()
    dias = _rr_dias((request.json or {}).get("dias"), reporte_repro_envio.config()["periodo_dias"])
    if dias is None:
        return jsonify({"error": "El período tiene que ser de 1 a 31 días."}), 400
    if not nucleo._canales_disponibles():
        return jsonify({"error": "No hay ningún canal de alerta configurado y activado (⚙ Configuración › Alertas)."}), 409
    try:
        reporte = nucleo._reporte_repro_leer(tambo, dias)
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("api_reporte_repro_enviar", exc)
        return jsonify({"error": reporte_repro_envio.FRASE_ERROR}), 502
    try:
        nucleo._enviar_reporte_repro(reporte, tambo)
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("api_reporte_repro_enviar", exc)
        return jsonify({"error": reporte_repro_envio.FRASE_FALLO}), 502
    return jsonify({"ok": True, "canales": nucleo._ids_de_canales_disponibles()})



@nucleo.app.get("/api/reproduccion/rebanos")
@auth.requiere_rol("admin")
def api_reproduccion_rebanos():
    """Rebaños de la base, para el desplegable de cada rango. La base está
    compartida con otros tambos: ver `rebano.py`."""
    tambo = nucleo._tambo_del_request()
    key = f"{tambo}:rebanos"
    data, fresh = nucleo._cache_get(key, allow_stale=True, ttl=3600)
    if data is None:
        try:
            data = db.run_query(rebano.SQL_LISTA, tambo=tambo, max_rows=20)
            nucleo._cache_set(key, data)
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": str(exc)}), 502
    elif not fresh:
        nucleo._refresh_async(tambo, "rebanos", rebano.SQL_LISTA)
    return jsonify({"rebanos": rebano.listar(data)})
