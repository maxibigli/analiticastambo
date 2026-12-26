# -*- coding: utf-8 -*-
"""LactIA — rutas de «animal». Lo compartido está en `app` y se usa como `nucleo.…`."""
import datetime
import threading

from flask import jsonify, request
import alimentacion
import auth
import conciliacion
import configuracion_tambo
import conversion_historica
import db
import ficha_animal
import genetica
import herencia
import historial_animal
import merito
import precios_alimentos
import proveedores
import rebano
import rentabilidad

import app as nucleo


RENT_CACHE_TTL_S = 6 * 3600
MERITO_CACHE_TTL_S = 6 * 3600
_costo_mixer_lock = threading.Lock()
_merito_lock = threading.Lock()


def _merito_ctx(tambo: str, herd=None):
    """Contexto del rodeo para el índice de mérito, cacheado.

    El índice es RELATIVO al rodeo, así que para puntuar un animal hay que
    conocer la distribución de los 5.578. Se calcula una vez cada 6 horas y
    sirve para todas las fichas: hacerlo por ficha sería traer el rodeo entero
    en cada búsqueda de RP. Pasado ese plazo se vuelve a calcular: lo vencido
    no se muestra (la solapa dice «Calculando…» y se completa sola).

    Devuelve None si la consulta se truncó: con el rodeo incompleto los
    percentiles saldrían mal y un índice mal calibrado es peor que ninguno.
    """
    clave = nucleo._clave(tambo, "__merito_ctx__")
    data, _ = nucleo._cache_get(clave, ttl=MERITO_CACHE_TTL_S)
    if data is None:
        # De a uno: es todo el rodeo, y quien abra el índice de otra vaca mientras tanto espera esta misma cuenta.
        with _merito_lock:
            data, _ = nucleo._cache_get(clave, ttl=MERITO_CACHE_TTL_S)
            if data is None:
                partes = {nombre: db.run_query(sql, tambo=tambo, max_rows=500000)      # un renglón por evento
                          for nombre, sql in merito.consultas_vida(herd).items()}
                prod = db.run_query(merito.sql_produccion(herd), tambo=tambo, max_rows=20000)
                if prod.get("truncated") or any(p.get("truncated") for p in partes.values()):
                    return None
                data = {"vida": merito.armar_vida(partes), "prod": merito.armar_produccion(prod)}
                nucleo._cache_set(clave, data)
    return merito.preparar(data["vida"], data["prod"])


def _costo_mixer(tambo: str, desde, hasta):
    """({(lote, fecha): $}, precio_litro, resumen_precios), cacheado.

    Se cachea aparte de las pantallas de alimentación porque la ficha de un
    animal se abre de a una y no puede pagar el costo de bajar cuatro meses de
    consumos del mixer cada vez. La clave incluye el rango: dos fichas seguidas
    del mismo tambo comparten el trabajo.
    """
    clave = nucleo._clave(tambo, f"__costo_mixer__{desde}_{hasta}")
    data, _ = nucleo._cache_get(clave, allow_stale=True, ttl=RENT_CACHE_TTL_S)
    if data is None:
        # De a uno: si se abre la rentabilidad de varias vacas mientras la primera baja los consumos, las demás la esperan.
        with _costo_mixer_lock:
            data, _ = nucleo._cache_get(clave, allow_stale=True, ttl=RENT_CACHE_TTL_S)
            if data is None:
                consumos = proveedores.de(tambo).consumos(desde, hasta)
                pr = nucleo._precios_para_costear(tambo)
                costo, diag = {}, {}
                if pr.get("precios"):
                    costo, diag = alimentacion.costo_por_lote_dia(consumos, pr["precios"])
                data = {
                    "costo": {f"{l}|{f.isoformat()}": v for (l, f), v in costo.items()},
                    "precio_litro": pr.get("precio_litro"),
                    "precios": precios_alimentos.resumen(datos=pr, estimados_en_uso=diag.get("ingredientes_estimados")),
                }
                nucleo._cache_set(clave, data)
    salida = {}
    for k, v in (data.get("costo") or {}).items():
        lote, fecha = k.rsplit("|", 1)
        salida[(lote, datetime.date.fromisoformat(fecha))] = v
    return salida, data.get("precio_litro"), data.get("precios") or {}


def _rentabilidad_animal(tambo: str, rp: int, herd=None, info: dict = None) -> dict:
    """Rentabilidad de un animal para la ficha. Ver `rentabilidad.py`."""
    hoy = datetime.date.today()
    # El costo de alimentación no existe antes de que arrancara el mixer: pedir
    # más atrás devolvería semanas de ingreso sin costo, o sea margen inventado.
    desde = max(datetime.date.fromisoformat(conversion_historica.INICIO_ALIMENTACION),
                hoy - datetime.timedelta(days=rentabilidad.RANGO_MAX_DIAS))
    # Se corta en el último día COMPLETO de AnimalDaily, igual que las pantallas
    # de alimentación: los dos sistemas no van al día parejo.
    try:
        d_dias = db.run_query(conciliacion.sql_dias_animaldaily(herd),
                              tambo=tambo, max_rows=60)
        ultimo = conciliacion.ultimo_dia_completo(d_dias)
        hasta = (datetime.date.fromisoformat(ultimo["fecha"]) if ultimo["fecha"] else hoy)
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("_rentabilidad_animal", exc)
        hasta = hoy

    dias = db.run_query(rentabilidad.sql_dias(rp, desde, hasta, herd),
                        tambo=tambo, max_rows=500)
    grupos = sorted({int(f[dias["columns"].index("grupo_oid")])
                     for f in dias["rows"]
                     if f[dias["columns"].index("grupo_oid")] is not None})
    vacas = ({"columns": ["grupo_oid", "fecha", "vacas"], "rows": []} if not grupos
             else db.run_query(rentabilidad.sql_vacas_grupo_dia(desde, hasta, grupos, herd),
                                tambo=tambo, max_rows=20000))
    costo, precio_litro, res_precios = _costo_mixer(tambo, desde, hasta)
    salida = rentabilidad.armar(dias, vacas, costo,
                                 conciliacion.lote_de_grupo(tambo),
                                 precio_litro, info=info)
    salida.update({"desde": desde.isoformat(), "hasta": hasta.isoformat(),
                   "precios": res_precios})
    return salida


# --- La Ficha Animal ----------------------------------------------------------------------------------------------
# La pantalla la pide de a partes, una por solapa (`parte=...`): así lo general aparece enseguida y lo que tarda no frena
# lo demás. Sin `parte` devuelve todo junto, que es como la usa el agente de IA.
FICHA_ESPERA_CORTA_S = 3          # lo que se espera por lo que se calcula aparte antes de contestar «se está calculando»
_errores_ficha: dict[str, str] = {}


def _como_dicts(d: dict) -> list:
    return [dict(zip(d["columns"], r)) for r in d["rows"]]


def _ficha_general(tambo: str, rp: int):
    """Los datos generales y la condición corporal. None si no hay un animal con ese número."""
    info = db.run_query(ficha_animal.sql_info_general(rp), tambo=tambo)
    if not info["rows"]:
        return None
    # La cámara BCS y el detalle diario de conductividad (`_ficha_test`) dependen de equipos que no todos los tambos
    # tienen: sin su tabla salen vacíos, sin tirar abajo el resto de la ficha, que es universal.
    try:
        bcs = db.run_query(ficha_animal.sql_bcs_individual(rp), tambo=tambo)
    except db.TablaNoDisponibleError:
        bcs = {"columns": [], "rows": []}
    return {"info": dict(zip(info["columns"], info["rows"][0])), "bcs": _como_dicts(bcs)}


def _ficha_eventos(tambo: str, rp: int) -> dict:
    return {"eventos": _como_dicts(db.run_query(ficha_animal.sql_eventos(rp), tambo=tambo))}


def _ficha_produccion(tambo: str, rp: int) -> dict:
    return {"produccion": _como_dicts(db.run_query(ficha_animal.sql_produccion_diaria(rp), tambo=tambo))}


def _ficha_test(tambo: str, rp: int) -> dict:
    controles = db.run_query(ficha_animal.sql_test_leche_controles(rp), tambo=tambo)
    try:
        diario = db.run_query(ficha_animal.sql_test_leche_diario(rp), tambo=tambo)
    except db.TablaNoDisponibleError:
        diario = {"columns": [], "rows": []}
    return {"test_diario": _como_dicts(diario), "test_controles": _como_dicts(controles)}


def _ficha_merito(tambo: str, rp: int) -> dict:
    """Índice de mérito: la vida ya vivida del animal comparada con el rodeo."""
    ctx = _merito_ctx(tambo, rebano.por_defecto(tambo))
    if ctx is None:
        return {"merito": {"error": "El rodeo no entró completo en la consulta: los percentiles saldrían mal calibrados."}}
    mer = merito.de_animal(rp, ctx)
    if mer is not None:
        mer["escala"] = merito.escala_rodeo(ctx)
    return {"merito": mer}


def _ficha_herencia(tambo: str, rp: int) -> dict:
    """Árbol de ancestros: padre (genético, del catálogo de toros) + línea materna (fenotípica, de la propia base).
    Depende del pedigrí cargado y de que exista el catálogo: si algo falla sale sin árbol, que es un agregado."""
    arbol = None
    try:
        ped = db.run_query(ficha_animal.sql_pedigri(rp), tambo=tambo, max_rows=5)
        if ped["rows"]:
            pedigri = dict(zip(ped["columns"], ped["rows"][0]))
            # Producción real de las ancestras hembras (la "tendencia a producir" medida, no estimada de un catálogo).
            rps = [pedigri.get("madre_rp"), pedigri.get("abuela_rp")]
            rps = [int(x) for x in rps if x is not None]
            prod_anc = {}
            if rps:
                dp = db.run_query(ficha_animal.sql_produccion_ancestras(rps), tambo=tambo, max_rows=10)
                idxp = {c: i for i, c in enumerate(dp["columns"])}
                prod_anc = {r[idxp["rp"]]: dict(zip(dp["columns"], r)) for r in dp["rows"]}
            arbol = herencia.arbol(pedigri, nucleo._historia_madres(tambo), prod_anc,
                                   genetica.buscador(configuracion_tambo.rutas_toros(tambo)))
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("_ficha_herencia", exc)
        arbol = None
    try:
        aviso = genetica.resumen(configuracion_tambo.rutas_toros(tambo)).get("aviso_simulado")
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("_ficha_herencia", exc)
        aviso = None      # falta el Excel de toros: la ficha se muestra igual
    return {"herencia": arbol, "genetica_aviso": aviso}


def _ficha_rentabilidad(tambo: str, rp: int) -> dict:
    """Lo que produjo contra lo que costó darle de comer. Depende de tres cosas de afuera: el proveedor del mixer, el
    mapeo de lotes y la planilla de precios."""
    info = db.run_query(ficha_animal.sql_info_general(rp), tambo=tambo)
    if not info["rows"]:
        return {"rentabilidad": None}
    return {"rentabilidad": _rentabilidad_animal(tambo, rp, herd=rebano.por_defecto(tambo),
                                                 info=dict(zip(info["columns"], info["rows"][0])))}


def _aparte(que: str, calcular, tambo: str, rp: int):
    """`calcular(tambo, rp)` en un hilo, para lo que puede pasar los 100 s a los que Cloudflare corta un pedido: el índice
    de mérito compara contra todo el rodeo y la rentabilidad trae del mixer todo lo entregado desde que arrancó. Devuelve
    el dato, o None si todavía se está calculando (la pantalla vuelve a preguntar, sin tocar la base). Si falló, levanta
    el motivo una vez."""
    key = nucleo._clave(tambo, f"__ficha_{que}__{rp}")
    dato, _ = nucleo._cache_get(key)
    if dato is not None:
        return dato
    with nucleo._cache_lock:
        error = _errores_ficha.pop(key, None)
        arrancar = error is None and key not in nucleo._refreshing
        if arrancar:
            nucleo._refreshing.add(key)

    def worker():
        try:
            nucleo._cache_set(key, calcular(tambo, rp))
        except Exception as exc:  # noqa: BLE001
            with nucleo._cache_lock:
                _errores_ficha[key] = str(exc)
            nucleo._registrar(key, exc)
        finally:
            with nucleo._cache_lock:
                nucleo._refreshing.discard(key)

    if arrancar:
        hilo = threading.Thread(target=worker, daemon=True)
        hilo.start()
        hilo.join(FICHA_ESPERA_CORTA_S)      # lo normal es que salga enseguida
        with nucleo._cache_lock:
            error = _errores_ficha.pop(key, None)
    if error is not None:
        raise RuntimeError(error)
    return nucleo._cache_get(key)[0]


def _parte_merito(tambo: str, rp: int):
    """El índice, aparte; los eventos (con ellos se dibuja su línea de tiempo) se leen recién al contestar."""
    dato = _aparte("merito", _ficha_merito, tambo, rp)
    return None if dato is None else {**dato, **_ficha_eventos(tambo, rp)}


_PARTES_FICHA = {
    "general": _ficha_general,
    "eventos": _ficha_eventos,
    "merito": _parte_merito,
    "produccion": _ficha_produccion,
    "test": _ficha_test,
    "herencia": _ficha_herencia,
    "rentabilidad": lambda tambo, rp: _aparte("rentabilidad", _ficha_rentabilidad, tambo, rp),
}
# Para las que se calculan aparte: qué decir mientras tanto y qué fue lo que falló.
_FICHA_APARTE = {
    "merito": ("calcular el índice", "Calculando el índice de mérito… Compara contra todo el rodeo y puede tardar unos "
                                     f"minutos; se rehace cada {MERITO_CACHE_TTL_S // 3600} horas."),
    "rentabilidad": ("calcular la rentabilidad", "Calculando la rentabilidad… La primera vez puede tardar unos minutos: "
                                                 "trae todo lo que entregó el mixer desde que arrancó."),
}


@nucleo.app.get("/api/animal/ficha")
@auth.requiere_rol("admin")
def api_animal_ficha():
    """Ficha individual de un animal por RP: datos generales, historial de
    eventos, producción diaria, condición corporal (BCS), test de leche, índice
    de mérito, herencia y rentabilidad. Con `parte`, solo lo de esa solapa."""
    tambo = nucleo._tambo_del_request()
    rp_raw = request.args.get("rp", "").strip()
    if not rp_raw.isdigit():
        return jsonify({"error": "Ingresá un número de RP válido."}), 400
    rp = int(rp_raw)
    parte = request.args.get("parte")
    if parte is not None and parte not in _PARTES_FICHA:
        return jsonify({"error": "La ficha no tiene esa parte."}), 400

    no_esta = {"error": f"No se encontró el animal RP {rp}."}
    if parte is not None:
        try:
            dato = _PARTES_FICHA[parte](tambo, rp)
        except Exception as exc:  # noqa: BLE001
            que = _FICHA_APARTE.get(parte, ("consultar la base",))[0]
            return jsonify({"error": f"No se pudo {que}: {exc}"}), 502
        if dato is not None:
            return jsonify(dato)
        if parte == "general":
            return jsonify(no_esta), 404
        return jsonify({"calentando": True, "mensaje": _FICHA_APARTE[parte][1]}), 202

    # La ficha entera. Los paneles que dependen de cosas de afuera (rentabilidad, índice) van cada uno en su
    # try/except: ninguno puede tirar abajo la ficha, que es universal.
    try:
        salida = _ficha_general(tambo, rp)
        if salida is None:
            return jsonify(no_esta), 404
        salida.update(_ficha_eventos(tambo, rp))
        salida.update(_ficha_produccion(tambo, rp))
        salida.update(_ficha_test(tambo, rp))
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo consultar la base: {exc}"}), 502
    for clave, traer in (("rentabilidad", _ficha_rentabilidad), ("merito", _ficha_merito)):
        try:
            salida.update(traer(tambo, rp))
        except Exception as exc:  # noqa: BLE001
            salida[clave] = {"error": str(exc)}
    salida.update(_ficha_herencia(tambo, rp))
    return jsonify(salida)


@nucleo.app.get("/api/animal/historico")
def api_animal_historico():
    """PRUEBA DE CONCEPTO: histórico gráfico de una vaca para el operario de la
    sala (tratamientos con medicamentos, producción, eventos reproductivos,
    controles lecheros). Liviano y SIN restricción de rol a propósito: lo abre
    quien trabaja en la rotativa, no solo el admin. Solo lectura."""
    tambo = nucleo._tambo_del_request()
    rp_raw = request.args.get("rp", "").strip()
    if not rp_raw.isdigit() or int(rp_raw) <= 0:
        return jsonify({"error": "RP inválido (la vaca sin identificar no tiene historial)."}), 400
    rp = int(rp_raw)

    def filas(d):
        return [dict(zip(d["columns"], r)) for r in d["rows"]]

    try:
        trat = db.run_query(historial_animal.sql_tratamientos(rp), tambo=tambo)
        prod = db.run_query(historial_animal.sql_produccion(rp), tambo=tambo)
        repro = db.run_query(historial_animal.sql_reproduccion(rp), tambo=tambo)
        ctrl = db.run_query(historial_animal.sql_controles(rp), tambo=tambo)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo consultar la base: {exc}"}), 502
    # Quién es (rodeo, días en leche, estado): va bajo el título cuando se abre desde un listado. Si falla, sale sin eso.
    try:
        quien = filas(db.run_query(historial_animal.sql_quien_es(rp), tambo=tambo))
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("api_animal_historico", exc)
        quien = []
    return jsonify({"rp": rp, "tratamientos": filas(trat), "produccion": filas(prod),
                    "reproduccion": filas(repro), "controles": filas(ctrl), "animal": quien[0] if quien else None})
