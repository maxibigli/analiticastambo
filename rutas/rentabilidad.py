# -*- coding: utf-8 -*-
"""LactIA — rutas de «rentabilidad». Lo compartido está en `app` y se usa como `nucleo.…`."""
from flask import jsonify, request
import alimentacion
import auth
import conciliacion
import costos_recria
import costos_tambo
import db
import parametros
import rebano
import recria_delpro
import tambos

import app as nucleo


# --- Análisis de Rentabilidad › costo por litro (21/12/2026) ------------------------------------------------------------
def _rentabilidad_respuesta(tambo: str, mes: str, datos: dict, guardado: bool, copiado_de):
    return jsonify({"tambo": tambo, "nombre": tambos.nombre_de(tambo), "mes": mes, "datos": datos,
                    "guardado": guardado, "copiado_de": copiado_de, "calculo": costos_tambo.calcular(datos),
                    "grupos": [{"clave": c, "titulo": t, "campos": f} for c, t, f in costos_tambo.GRUPOS]})


@nucleo.app.get("/api/rentabilidad/meses")
@auth.requiere_rol("admin")
def api_rentabilidad_meses():
    """Los meses guardados del tambo con su resultado, y los totales de los últimos doce (la pestaña «12 meses»)."""
    tambo = nucleo._tambo_del_request()
    return jsonify({"tambo": tambo, "nombre": tambos.nombre_de(tambo), **costos_tambo.tablero(tambo)})


@nucleo.app.get("/api/rentabilidad/mes")
@auth.requiere_rol("admin")
def api_rentabilidad_mes():
    tambo = nucleo._tambo_del_request()
    try:
        mes = costos_tambo.mes_valido(request.args.get("mes"))
        r = costos_tambo.mes_de(tambo, mes)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return _rentabilidad_respuesta(tambo, mes, r["datos"], r["guardado"], r["copiado_de"])


@nucleo.app.post("/api/rentabilidad/calcular")
@auth.requiere_rol("admin")
def api_rentabilidad_calcular():
    """Vista previa de la cuenta con lo que hay en el formulario, sin guardar nada (una sola implementación del cálculo)."""
    tambo = nucleo._tambo_del_request()
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "Datos inválidos."}), 400
    try:
        mes = costos_tambo.mes_valido(cuerpo.get("mes"))
        datos = costos_tambo.limpiar(cuerpo.get("datos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return _rentabilidad_respuesta(tambo, mes, datos, False, None)


@nucleo.app.post("/api/rentabilidad/mes")
@auth.requiere_rol("admin")
def api_rentabilidad_guardar():
    tambo = nucleo._tambo_del_request()
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "Datos inválidos."}), 400
    try:
        mes = costos_tambo.mes_valido(cuerpo.get("mes"))
        datos = costos_tambo.guardar(tambo, mes, cuerpo.get("datos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError:
        return jsonify({"error": "No se pudo escribir el archivo de costos."}), 500
    return _rentabilidad_respuesta(tambo, mes, datos, True, None)


@nucleo.app.post("/api/rentabilidad/mes/borrar")
@auth.requiere_rol("admin")
def api_rentabilidad_borrar():
    tambo = nucleo._tambo_del_request()
    cuerpo = request.get_json(silent=True)
    try:
        mes = costos_tambo.mes_valido((cuerpo or {}).get("mes"))
        borrado = costos_tambo.borrar(tambo, mes)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError:
        return jsonify({"error": "No se pudo escribir el archivo de costos."}), 500
    return jsonify({"borrado": borrado})


@nucleo.app.get("/api/rentabilidad/sugerencias")
@auth.requiere_rol("admin")
def api_rentabilidad_sugerencias():
    """Lo que LactIA ya sabe del tambo para traerlo a la carga: SOLO lee el caché de Alimentación (nunca dispara una cuenta
    pesada). Si todavía no se calculó o falta algo, lo dice en vez de poner un número."""
    tambo = nucleo._tambo_del_request()
    herd = rebano.por_defecto(tambo)
    k = f"{tambo}:alim_conversion:{herd}:{alimentacion.DIAS_DEFECTO}"
    out = {"alim_mixer_litro": None, "vacas_ordeno": None, "litros_vaca_dia": None, "precio_litro": None,
           "avisos": [], "calculando": False}
    try:
        data, _ = nucleo._cache_get(k, allow_stale=True, ttl=nucleo.CONVERSION_CACHE_TTL_S)
        if data is None:
            out["calculando"] = True
            out["avisos"].append("La pantalla de Alimentación todavía no se calculó: abrila una vez y volvé.")
        elif data.get("error"):
            out["avisos"].append(str(data["error"])[:200])
        else:
            sal = alimentacion.analizar(
                data["prod_dia"], data["prod_vaca"], data["solidos"], nucleo._tablero_por_lote(data.get("ms")),
                conciliacion.grupos_de(data["grupos"]), conciliacion.lote_de_grupo(tambo), data.get("diagnostico"),
                costo_lote_dia=nucleo._tablero_por_lote(data.get("costo")), precio_litro=data.get("precio_litro"),
                composicion=nucleo._composicion_del_tambo(tambo, data))
            ec = sal.get("economia") or {}
            out["alim_mixer_litro"] = ec.get("costo_por_litro")
            out["vacas_ordeno"] = ec.get("vacas")
            out["litros_vaca_dia"] = ec.get("kg_leche_vaca_dia")
            out["precio_litro"] = data.get("precio_litro")
            if ec.get("costo_por_litro") is None:
                out["avisos"].append(ec.get("falta") or "Falta la planilla de precios.")
            aviso = alimentacion.avisos_de_plata(ec, data.get("diagnostico")).get("costo_litro")
            if aviso:
                out["avisos"].append(aviso)
    except Exception as exc:  # noqa: BLE001 - una sugerencia que no se puede armar no tira la pantalla
        nucleo._registrar("api_rentabilidad_sugerencias", exc)
        out["avisos"].append("No se pudo leer lo calculado en Alimentación.")
    return jsonify(out)


# --- Análisis de Rentabilidad › recría y vaquillona (21/12/2026, etapa 2) -----------------------------------------------
def _recria_respuesta(tambo: str, datos: dict, guardado: bool):
    return jsonify({
        "tambo": tambo, "nombre": tambos.nombre_de(tambo), "datos": datos, "guardado": guardado,
        "calculo": costos_recria.calcular(datos),
        "grupos": [{"clave": c, "titulo": t, "campos": f} for c, t, f in costos_recria.GRUPOS],
        "grupos_etapa": [{"clave": c, "titulo": t, "campos": f} for c, t, f in costos_recria.GRUPOS_ETAPA],
        "etiquetas": {k: {"rotulo": r, "unidad": u} for k, (r, u) in costos_recria.ETIQUETAS.items()},
        "etapas_sanidad": list(costos_recria.ETAPAS_SANIDAD)})


@nucleo.app.get("/api/rentabilidad/recria")
@auth.requiere_rol("admin")
def api_recria_leer():
    tambo = nucleo._tambo_del_request()
    r = costos_recria.leer(tambo)
    return _recria_respuesta(tambo, r["datos"], r["guardado"])


@nucleo.app.post("/api/rentabilidad/recria/calcular")
@auth.requiere_rol("admin")
def api_recria_calcular():
    """Vista previa de la cuenta con lo que hay en el formulario, sin guardar nada."""
    tambo = nucleo._tambo_del_request()
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "Datos inválidos."}), 400
    try:
        datos = costos_recria.limpiar(cuerpo.get("datos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return _recria_respuesta(tambo, datos, False)


@nucleo.app.post("/api/rentabilidad/recria")
@auth.requiere_rol("admin")
def api_recria_guardar():
    tambo = nucleo._tambo_del_request()
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict):
        return jsonify({"error": "Datos inválidos."}), 400
    try:
        datos = costos_recria.guardar(tambo, cuerpo.get("datos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError:
        return jsonify({"error": "No se pudo escribir el archivo de costos de la recría."}), 500
    return _recria_respuesta(tambo, datos, True)


@nucleo.app.post("/api/rentabilidad/recria/borrar")
@auth.requiere_rol("admin")
def api_recria_borrar():
    tambo = nucleo._tambo_del_request()
    try:
        borrado = costos_recria.borrar(tambo)
    except OSError:
        return jsonify({"error": "No se pudo escribir el archivo de costos de la recría."}), 500
    return jsonify({"borrado": borrado})


@nucleo.app.get("/api/rentabilidad/recria/para-el-costo")
@auth.requiere_rol("admin")
def api_recria_para_el_costo():
    """Las vaquillonas a cargo y lo que cuesta cada una por mes, de la recría GUARDADA: es lo que se lleva al costo por litro.
    Sin recría guardada (o incompleta) dice por qué en vez de poner un número."""
    tambo = nucleo._tambo_del_request()
    r = costos_recria.leer(tambo)
    if not r["guardado"]:
        return jsonify({"disponible": False, "motivo": "Todavía no hay una recría guardada: armala en la pestaña «Recría»."})
    c = costos_recria.calcular(r["datos"])
    if not c["completo"]:
        return jsonify({"disponible": False, "motivo": c["falta"]})
    return jsonify({"disponible": True, **c["para_el_costo"]})


@nucleo.app.get("/api/rentabilidad/recria/delpro")
@auth.requiere_rol("admin")
def api_recria_delpro():
    """Lo que se puede traer de DelPro para la recría (SOLO LEE; ver `recria_delpro.py`). Se pide con un botón, nunca al abrir la pantalla.
    Cada bloque se consulta aparte: uno que falla va a `avisos` y los demás salen."""
    tambo = nucleo._tambo_del_request()
    herd = rebano.por_defecto(tambo)

    def _num(nombre, defecto):
        try:
            v = float(request.args.get(nombre) or 0)
        except ValueError:
            v = 0.0
        return v if 0 < v <= 120 else defecto

    # La camada para medir la mortandad se arma con la guachera y el servicio que figuran en el formulario; si no hay, con 60 días y 15 meses
    # (solo elige QUÉ camada mirar: no es un dato del tambo y la respuesta dice cuál se usó).
    dias_g = _num("dias_guachera", 60.0)
    r2_m = _num("edad_recria2", 6.0)
    serv_m = _num("edad_servicio", 15.0)
    avisos, nacidas, camada, partos, hoy = [], None, None, None, None
    pedidos = (("nacidas", recria_delpro.sql_nacidas_anio(herd), 5), ("camada", recria_delpro.sql_camada(dias_g, recria_delpro._dias(serv_m), herd), 5),
               ("partos", recria_delpro.sql_edad_primer_parto(herd), 3000),
               ("hoy", recria_delpro.sql_vaquillonas_hoy(dias_g, recria_delpro._dias(r2_m), recria_delpro._dias(serv_m), herd), 5))
    resultados = {}
    for nombre, sql, tope in pedidos:
        try:
            resultados[nombre] = db.run_query(sql, tambo=tambo, max_rows=tope)
        except Exception as exc:  # noqa: BLE001 - un bloque que no se puede leer no tira los demás
            nucleo._registrar("api_recria_delpro", exc)
            resultados[nombre] = None
            avisos.append({"nacidas": "No se pudieron leer las terneras nacidas.", "camada": "No se pudo medir la mortandad.",
                           "partos": "No se pudo leer la edad al primer parto.", "hoy": "No se pudieron contar las vaquillonas de hoy."}[nombre])
    nacidas, camada, partos, hoy = (resultados[k] for k in ("nacidas", "camada", "partos", "hoy"))
    try:
        gestacion = parametros.valor("dias_gestacion", tambo)
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("api_recria_delpro", exc)
        gestacion = None
    salida = recria_delpro.armar(nacidas, camada, partos, hoy, gestacion, dias_g, serv_m)
    salida["avisos"] = avisos + salida["avisos"]
    return jsonify(salida)
