# -*- coding: utf-8 -*-
"""LactIA — rutas de «administracion». Lo compartido está en `app` y se usa como `nucleo.…`."""
from urllib.parse import quote
import datetime
import os

from flask import jsonify, request, session
from proveedores import mixerone
import alta_web
import auth
import cicla
import configuracion_tambo
import db
import despachos_delpro
import dia_tambo
import genetica
import laserenisima
import precios_alimentos
import proveedores
import salas
import tambos
import tambos_borrado

import app as nucleo


# --- Usuarios (⚙ Configuración › 👥 Usuarios) --------------------------------
# Solo el administrador. Se aceptan únicamente cuerpos JSON: así un formulario armado en otra página no puede mandarlos.
# Un administrador con tambos propios solo ve y toca usuarios que no ven más que él, y no puede dar lo que no tiene:
# ni otro tambo, ni «todos», ni el nivel de superadministrador.

def _enlaces_de_tablets(base: str) -> list:
    """Dónde abre su pantalla el usuario de una tablet: la de la rueda y una por cada tambo de sala convencional."""
    todos, enlaces = nucleo._tambos_visibles(), []
    for rol, nombre in auth.NIVELES:
        if rol not in auth.ROLES_DE_TABLET:
            continue
        if any(t["sala"] == "rotativa" for t in todos):
            enlaces.append({"rol": rol, "nombre": nombre, "url": f"{base}/rotativa/{rol}"})
        enlaces += [{"rol": rol, "nombre": f"{nombre}, {t['nombre']}", "url": f"{base}/sala/{rol}?tambo={quote(t['id'])}"}
                    for t in todos if t["sala"] == "convencional"]
    return enlaces


def _puede_administrar(usuario: dict) -> bool:
    mios = auth.tambos_permitidos()
    if mios is None:
        return True
    suyos = usuario["tambos"]                      # None = todos
    return usuario["rol"] != auth.ROL_SUPERADMIN and suyos is not None and all(t in mios for t in suyos)


def _tambos_que_se_pueden_dar() -> list:
    """Para las casillas del panel: los propios, con los dados de baja (para que se vea quién los tiene)."""
    return [{"id": i, "nombre": tambos.nombre_de(i), "activo": tambos.activo(i)}
            for i in tambos.ids(incluir_bajas=True) if auth.puede_ver(i)]


def _usuarios_para_el_panel() -> dict:
    base = os.environ.get("LACTIA_URL_PUBLICA", "https://www.analiticastambo.com").rstrip("/")
    de_todos = auth.tambos_permitidos() is None
    return {"usuarios": [u for u in auth.listar() if _puede_administrar(u)], "yo": auth.usuario_actual(),
            "niveles": [{"id": i, "nombre": n} for i, n in auth.NIVELES if de_todos or i != auth.ROL_SUPERADMIN],
            "tambos": _tambos_que_se_pueden_dar(), "puede_dar_todos": de_todos,
            "min_contrasena": auth.MIN_CONTRASENA, "enlace_checklist": f"{base}/checklist/",
            "enlaces_tablets": _enlaces_de_tablets(base)}


def _fuera_de_mi_alcance(rol, tambos_pedidos) -> str | None:
    """Por qué un administrador con tambos propios no puede dar ese nivel o esos tambos; None si puede."""
    mios = auth.tambos_permitidos()
    if mios is None:
        return None
    if rol == auth.ROL_SUPERADMIN:
        return "Solo un superadministrador puede dar ese nivel."
    if tambos_pedidos is not auth.SIN_CAMBIO and not (
            isinstance(tambos_pedidos, list) and tambos_pedidos and all(t in mios for t in tambos_pedidos)):
        return "Elegí al menos un tambo, solo de los que tenés vos."
    return None


@nucleo.app.get("/api/usuarios")
@auth.requiere_rol("admin")
def api_usuarios():
    return jsonify(_usuarios_para_el_panel())


@nucleo.app.post("/api/usuarios")
@auth.requiere_rol("admin")
def api_usuarios_crear():
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    lista = datos.get("tambos")                    # None = todos
    motivo = _fuera_de_mi_alcance(datos.get("rol"), lista)
    if motivo:
        return jsonify({"error": motivo}), 403
    try:
        auth.crear(datos.get("usuario"), datos.get("password"), datos.get("rol"), lista)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    nucleo.app.logger.warning("usuarios: %r creó el usuario %r (%s, tambos: %s)", auth.usuario_actual(), datos.get("usuario"),
                       datos.get("rol"), lista or "todos")
    return jsonify(_usuarios_para_el_panel())


@nucleo.app.post("/api/usuarios/cambiar")
@auth.requiere_rol("admin")
def api_usuarios_cambiar():
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    usuario, rol, activo = datos.get("usuario"), datos.get("rol"), datos.get("activo")
    lista = datos["tambos"] if "tambos" in datos else auth.SIN_CAMBIO
    yo = usuario == auth.usuario_actual()
    if yo and (activo is False or rol not in (None, auth.rol_actual()) or lista is not auth.SIN_CAMBIO):
        return jsonify({"error": "No podés darte de baja, bajarte de nivel ni cambiarte los tambos: pedíselo a otro "
                                 "administrador."}), 400
    if auth.tambos_permitidos() is not None:
        antes = next((u for u in auth.listar() if u["usuario"] == usuario), None)
        if antes is None or not _puede_administrar(antes):
            return jsonify({"error": "No podés cambiar ese usuario."}), 403
        motivo = _fuera_de_mi_alcance(rol, lista)
        if motivo:
            return jsonify({"error": motivo}), 403
    try:
        auth.cambiar(usuario, rol=rol, password=datos.get("password"), activo=activo, tambos=lista)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if yo and session.permanent:
        session["sello"] = auth.sello_de(usuario)      # cambiar la contraseña propia no saca de esta pantalla
    nucleo.app.logger.warning("usuarios: %r cambió a %r (%s)", auth.usuario_actual(), usuario,
                       ", ".join(sorted(k for k in ("rol", "password", "activo", "tambos") if datos.get(k) is not None)))
    return jsonify(_usuarios_para_el_panel())


@nucleo.app.get("/api/tambos")
def api_tambos():
    """Los tambos que ve esta sesión (los dados de baja no figuran)."""
    lista = nucleo._tambos_visibles()
    for t in lista:
        try:
            t["puestos"] = salas.de(t["id"]).cantidad_puestos(t["id"])
        except Exception as exc:  # noqa: BLE001
            nucleo._registrar("api_tambos", exc)
            t["puestos"] = None
        _cfg = configuracion_tambo.config_de(t["id"])
        t["personas"] = _cfg.get("personas")
        t["arreo_min"] = _cfg.get("arreo_min")
        # Ordeños/día del tambo: lo usa Rendimiento Sala para descartar de sus
        # promedios los días INCOMPLETOS (ver `_dias_completos`).
        t["ordenos_dia"] = _cfg.get("ordenos_dia")
        # "Vacas en ordeñe" para indicadores de dotación (vacas por puesto,
        # vacas por persona) -- se lee del caché de KPIs del dashboard; si todavía
        # no está tibio (recién arrancó el proceso) queda None y el frontend no
        # muestra el indicador. Solo se recalculan, en segundo plano, los que ya
        # estaban y vencieron: esta lista la pide cualquier pantalla al abrir y no
        # tiene que salir a consultar los tambos que nadie miró.
        kpis, fresco = nucleo._cache_get(nucleo._clave(t["id"], "__kpis__"), allow_stale=True)
        if kpis is not None and not fresco:
            nucleo._refresh_kpis_async(t["id"])
        t["vacas_en_ordeno"] = (kpis or {}).get("vacas_en_ordeno")
    return jsonify({"tambos": lista, "default": nucleo._tambo_por_defecto() or ""})


# --- Agregar, dar de baja y reactivar tambos (⚙ Configuración › 🐄 Tambos) ---------------------------------------------
# Agregar (y cambiar rebaños) es del superadministrador: decide qué datos se leen. Dar de baja y reactivar, de quien ve
# el tambo. La baja no borra nada; «borrar» (solo superadministrador) es otra cosa: ver `tambos_borrado.py`.

def _estado_tambos() -> dict:
    lista = []
    mios = [i for i in tambos.ids() if auth.puede_ver(i)]
    superadmin = auth.es_superadmin()
    usuarios = auth.listar() if superadmin else []
    for i in tambos.ids(incluir_bajas=True):
        if not auth.puede_ver(i):
            continue
        conexion = tambos.conexion(i)
        sin_conexion = not (conexion.get("server") and conexion.get("database"))
        lista.append({"id": i, "nombre": tambos.nombre_de(i), "activo": tambos.activo(i),
                      "por_defecto": i == tambos.DEFAULT_TAMBO, "agregado": i not in tambos.TAMBOS,
                      # la misma regla que hace cumplir /api/tambos/baja
                      "puede_baja": tambos.activo(i) and i != tambos.DEFAULT_TAMBO and mios != [i],
                      "rebanos": tambos.rebanos_de(i), "sala": tambos.tipo_sala(i), "sin_conexion": sin_conexion,
                      # las mismas reglas que hacen cumplir /api/tambos/principal y /api/tambos/borrar
                      "puede_principal": superadmin and tambos.activo(i) and i != tambos.DEFAULT_TAMBO and not sin_conexion,
                      "puede_borrar": superadmin and i != tambos.DEFAULT_TAMBO,
                      "usuarios": sum(1 for u in usuarios if i in (u["tambos"] or []))})
    return {"tambos": lista, "puede_agregar": superadmin}


def _tambo_a_administrar():
    """`(cuerpo, id, None)` del pedido JSON de baja, reactivación o rebaños, o `(None, None, error)`."""
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    tambo = datos.get("tambo")
    if not (isinstance(tambo, str) and tambos.existe(tambo) and auth.puede_ver(tambo)):
        return None, None, (jsonify({"error": "No tenés acceso a ese tambo."}), 403)
    return datos, tambo, None


@nucleo.app.get("/api/tambos/administrar")
@auth.requiere_rol("admin")
def api_tambos_administrar():
    return jsonify(_estado_tambos())


@nucleo.app.post("/api/tambos/agregar")
@auth.requiere_rol("admin")
def api_tambos_agregar():
    if not auth.es_superadmin():
        return jsonify({"error": "Agregar tambos es del superadministrador: la conexión decide qué datos se ven."}), 403
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    conexion = {c: datos.get(c) for c in ("ip", "puerto", "usuario", "contrasena", "base_datos", "sala")}
    conexion = {c: v for c, v in conexion.items() if str(v or "").strip()}
    if "ip" not in conexion or "base_datos" not in conexion:
        return jsonify({"error": "Indicá el servidor y la base de datos del tambo."}), 400
    conexion.setdefault("sala", "rotativa")
    conexion["sistema_alimentacion"] = "delpro"    # sin mixer hasta que lo elijan: la cuenta del servidor es de otro tambo
    try:
        configuracion_tambo.limpiar("", conexion)          # primero se valida, para no dejar un tambo a medio crear
        tambos.exigir_base_propia(conexion["ip"], conexion["base_datos"], tambos.validar_rebanos(datos.get("rebanos")))
        nuevo = tambos.agregar(datos.get("nombre"), datos.get("rebanos"), auth.usuario_actual())
        configuracion_tambo.guardar(nuevo, conexion)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(nuevo)
    nucleo.app.logger.warning("tambos: %r agregó %r", auth.usuario_actual(), nuevo)
    return jsonify({**_estado_tambos(), "nuevo": nuevo})


# El alta desde la carpeta de los backups la hace el panel de despliegue, que corre en el servidor: ver `alta_web.py`.

@nucleo.app.get("/api/tambos/alta")
@auth.requiere_rol("admin")
def api_tambos_alta():
    if not auth.es_superadmin():
        return jsonify({"error": "Agregar tambos es del superadministrador."}), 403
    return jsonify(alta_web.situacion())


@nucleo.app.post("/api/tambos/alta")
@auth.requiere_rol("admin")
def api_tambos_pedir_alta():
    if not auth.es_superadmin():
        return jsonify({"error": "Agregar tambos es del superadministrador."}), 403
    datos = request.json
    datos = datos if isinstance(datos, dict) else {}
    try:
        pedido = alta_web.pedir(datos, auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    nucleo.app.logger.warning("tambos: %r pidió el alta de %r", auth.usuario_actual(), str(datos.get("nombre"))[:60])
    return jsonify({"pedido": pedido})


@nucleo.app.post("/api/tambos/rebanos")
@auth.requiere_rol("admin")
def api_tambos_rebanos():
    if not auth.es_superadmin():
        return jsonify({"error": "Los rebaños deciden qué datos se ven: los cambia el superadministrador."}), 403
    datos, tambo, error = _tambo_a_administrar()
    if error:
        return error
    try:
        actual = tambos.conexion(tambo)
        tambos.exigir_base_propia(actual.get("server"), actual.get("database"), tambos.validar_rebanos(datos.get("rebanos")), tambo)
        tambos.cambiar_rebanos(tambo, datos.get("rebanos"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(tambo)
    nucleo.app.logger.warning("tambos: %r cambió los rebaños de %r", auth.usuario_actual(), tambo)
    return jsonify(_estado_tambos())


@nucleo.app.post("/api/tambos/baja")
@auth.requiere_rol("admin")
def api_tambos_baja():
    _, tambo, error = _tambo_a_administrar()
    if error:
        return error
    if [i for i in tambos.ids() if auth.puede_ver(i)] == [tambo] and tambo != tambos.DEFAULT_TAMBO:
        return jsonify({"error": "Es tu único tambo: lo tiene que dar de baja otro administrador."}), 400
    try:
        tambos.dar_de_baja(tambo, auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(tambo)
    nucleo.app.logger.warning("tambos: %r dio de baja %r", auth.usuario_actual(), tambo)
    return jsonify(_estado_tambos())


@nucleo.app.post("/api/tambos/principal")
@auth.requiere_rol("admin")
def api_tambos_principal():
    if not auth.es_superadmin():
        return jsonify({"error": "El tambo principal lo cambia el superadministrador."}), 403
    _, tambo, error = _tambo_a_administrar()
    if error:
        return error
    anterior = tambos.principal()
    try:
        tambos.hacer_principal(tambo)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(anterior)
    _olvidar_datos_de(tambo)
    nucleo.app.logger.warning("tambos: %r hizo principal a %r (antes %r)", auth.usuario_actual(), tambo, anterior)
    return jsonify(_estado_tambos())


@nucleo.app.post("/api/tambos/borrar")
@auth.requiere_rol("admin")
def api_tambos_borrar():
    if not auth.es_superadmin():
        return jsonify({"error": "Borrar un tambo es del superadministrador."}), 403
    datos, tambo, error = _tambo_a_administrar()
    if error:
        return error
    try:
        nombre = tambos_borrado.borrar(tambo, datos.get("nombre"), auth.usuario_actual())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(tambo)
    nucleo.app.logger.warning("tambos: %r borró %r", auth.usuario_actual(), tambo)
    return jsonify({**_estado_tambos(), "borrado": nombre})


@nucleo.app.post("/api/tambos/reactivar")
@auth.requiere_rol("admin")
def api_tambos_reactivar():
    _, tambo, error = _tambo_a_administrar()
    if error:
        return error
    try:
        tambos.reactivar(tambo)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    _olvidar_datos_de(tambo)
    nucleo.app.logger.warning("tambos: %r reactivó %r", auth.usuario_actual(), tambo)
    return jsonify(_estado_tambos())


def _estado_archivos(tambo: str) -> dict:
    """Qué archivos Excel se están usando de verdad, y en qué estado.

    Va junto con la configuración porque es la única forma de que el tambo vea
    si la ruta que escribió sirvió: una ruta con un error de tipeo cae en
    silencio a los archivos por defecto (ver `configuracion_tambo._resolver`), y
    sin mostrarlo uno cree que está leyendo la carpeta nueva. También trae los
    avisos de datos ESTIMADOS/SIMULADOS: son la advertencia de que hay números
    inventados en juego.
    """
    salida = {"archivos": configuracion_tambo.estado_rutas(tambo)}
    try:
        salida["genetica"] = genetica.resumen(configuracion_tambo.rutas_toros(tambo))
    except Exception as exc:  # noqa: BLE001
        salida["genetica"] = {"error": str(exc)}
    try:
        salida["precios"] = precios_alimentos.resumen(
            configuracion_tambo.ruta_precios(tambo), datos=nucleo._precios_del_tambo(tambo))
    except Exception as exc:  # noqa: BLE001
        salida["precios"] = {"error": str(exc)}
    return salida


_CONTRASENAS_DE_CONFIGURACION = ("contrasena", "nvr_contrasena", "mixerone_contrasena", "laser_contrasena", "milky_contrasena")

# Lo que decide DE DÓNDE salen los datos de un tambo (la base, las cuentas de los proveedores, los archivos). Cambiarlo es
# poder ver los de otro: solo el superadministrador.
_CAMPOS_DE_ORIGEN_DE_DATOS = ("ip", "puerto", "usuario", "contrasena", "base_datos", "caudalimetro", "usina_lactea",
                              "sistema_alimentacion", "mixerone_usuario", "mixerone_contrasena", "mixerone_cliente",
                              "laser_usuario", "laser_contrasena", "laser_tambo", "milky_usuario", "milky_contrasena", "sensehub_ip", "ruta_toros",
                              "ruta_precios")


def _sacar_campos_de_origen(tambo: str, datos: dict, cfg: dict) -> bool:
    """Saca de `datos` los campos de origen que vienen sin cambios; False si alguno cambia. Una contraseña nueva es
    siempre un cambio (compararla serviría para adivinar la guardada)."""
    for campo in _CAMPOS_DE_ORIGEN_DE_DATOS:
        if campo not in datos:
            continue
        nuevo = str(datos.pop(campo) or "").strip()
        if campo in _CONTRASENAS_DE_CONFIGURACION:
            if nuevo:
                return False
            continue
        actuales = {str(cfg.get(campo) or "")}
        if campo == "usina_lactea":                    # la pantalla muestra la que rige, que puede no estar guardada
            actuales.add("la_serenisima" if laserenisima.elegida(tambo, cfg) else "sin_datos")
        if nuevo not in actuales:
            return False
    return True


def _campos_bloqueados() -> list:
    return [] if auth.es_superadmin() else list(_CAMPOS_DE_ORIGEN_DE_DATOS)


def _config_para_el_navegador(tambo: str, cfg: dict) -> dict:
    """La configuración como viaja a la pantalla: SIN contraseñas (solo si hay una guardada, para no reexponerlas en cada
    carga; se pisan escribiendo una nueva) y con lo que la pantalla necesita para explicarse."""
    for campo in _CONTRASENAS_DE_CONFIGURACION:
        cfg[f"{campo}_configurada"] = bool(cfg.pop(campo, None))
    cfg["tambo"] = tambo
    cfg["sala_efectiva"] = tambos.tipo_sala(tambo)
    cfg["hora_cambio_dia_delpro"] = dia_tambo.de_delpro(tambo)
    cfg["sistema_alimentacion_por_defecto"] = proveedores.POR_TAMBO.get(tambo, proveedores.POR_DEFECTO)
    cuenta = mixerone.resumen_de_la_cuenta(tambo)
    cfg["mixerone_cuenta"], cfg["mixerone_cliente_variable"] = cuenta["cuenta"], cuenta["cliente_variable"]
    # Lo que rige hoy (lo elegido o, si no se eligió, lo confirmado para este tambo), para el selector.
    cfg["precios_mixerone_en_uso"] = "usd_tn" if mixerone.usa_precios_en_usd_tn(tambo) else "no"
    # La Serenísima: lo que rige hoy (La Ponderosa viene conectada sin haberlo elegido) y con qué cuenta entra.
    cfg["laser_tambo_conocido"] = laserenisima.TAMBOS_CONOCIDOS.get(tambo)
    cfg["laser_cuenta"] = ("tambo" if cfg.get("laser_usuario") or cfg["laser_contrasena_configurada"] else
                           "entorno" if laserenisima.cuenta_del_entorno()[0] else None)
    cfg["milky_cuenta"] = ("tambo" if cfg.get("milky_usuario") or cfg["milky_contrasena_configurada"] else
                           "entorno" if all(cicla.credenciales()) else None)
    cfg["usina_lactea"] = ("la_serenisima" if laserenisima.elegida(tambo, cfg) else
                           "planilla" if cfg.get("usina_lactea") == "planilla" else "sin_datos")
    return cfg


@nucleo.app.get("/api/configuracion")
@auth.requiere_rol("admin")
def api_configuracion():
    """Config editable del tambo (conexión, hardware, proveedores) + los
    catálogos de opciones para los selectores. Las contraseñas NUNCA se
    devuelven (ver `_config_para_el_navegador`)."""
    tambo = nucleo._tambo_del_request()
    return jsonify({"config": _config_para_el_navegador(tambo, configuracion_tambo.config_de(tambo)),
                    "catalogos": nucleo.CATALOGOS_CONFIGURACION, "campos_bloqueados": _campos_bloqueados(),
                    "agregado": tambo not in tambos.TAMBOS, **_estado_archivos(tambo)})


@nucleo.app.get("/api/configuracion/mixerone/establecimientos")
@auth.requiere_rol("admin")
def api_configuracion_mixerone_establecimientos():
    """Los establecimientos de la cuenta de MixerOne del tambo, para elegir el suyo en ⚙ Configuración. Usa lo GUARDADO: si
    se cambió el usuario o la contraseña hay que guardar antes. Solo ingresa y lee la lista: no pide datos de nadie."""
    tambo = nucleo._tambo_del_request()
    if not auth.es_superadmin():
        return jsonify({"error": "La cuenta del mixer la carga el superadministrador."}), 403
    try:
        return jsonify({"establecimientos": mixerone.establecimientos(tambo)})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502


@nucleo.app.get("/api/configuracion/bases")
@auth.requiere_rol("admin")
def api_configuracion_bases():
    """Bases del servidor a las que el usuario del tambo puede entrar, para el
    selector "Base de datos" de ⚙ Configuración. Usa la conexión GUARDADA: si se
    cambió la IP o el usuario hay que guardar antes de pedir la lista."""
    tambo = nucleo._tambo_del_request()
    if not auth.es_superadmin():
        return jsonify({"error": "La base de cada tambo la elige el superadministrador."}), 403
    try:
        return jsonify({"bases": db.listar_bases(tambo),
                        "actual": tambos.conexion(tambo).get("database")})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"No se pudo leer la lista de bases: {exc}"}), 502


def _olvidar_datos_de(tambo: str):
    """Tira lo que se calculó antes de un cambio de configuración de este tambo. Se llama al
    guardar la configuración: si cambió la base, el caché (30-60 min de vida) y los
    hechos "esta base tiene tal tabla" seguirían describiendo la otra; si cambió el precio de
    la leche, los costos cacheados seguirían valuados con el viejo; si cambió el mixer (sistema,
    cuenta o establecimiento), lo de alimentación sería de otro lado. También se olvidan los
    fallos: lo recién corregido se prueba ya, sin esperar los diez minutos."""
    prefijo = tambo + ":"
    with nucleo._cache_lock:
        for k in [k for k in nucleo._cache if k.startswith(prefijo)]:
            nucleo._cache.pop(k, None)
        for k in [k for k in nucleo._errores_tabla if k.startswith(prefijo)]:
            nucleo._errores_tabla.pop(k, None)
        for k in [k for k in nucleo._fallos if k.startswith(prefijo)]:
            nucleo._fallos.pop(k, None)
            nucleo._motivos.pop(k, None)
    with nucleo._tiene_bcs_lock:
        nucleo._tiene_bcs.pop(tambo, None)
    dia_tambo.olvidar(tambo)


def _acomodar_contrasenas(datos: dict):
    """Lo que la pantalla quiere decir con sus campos de contraseña, sobre `datos`: en blanco conserva la guardada (nunca
    viaja al navegador), y borrar el usuario de MixerOne, La Serenísima o el caudalímetro es volver a la cuenta del
    servidor: la contraseña guardada se va con él (suelta, dejaría al tambo sin ninguna de las dos cuentas)."""
    for campo in _CONTRASENAS_DE_CONFIGURACION:
        if not datos.get(campo):
            datos.pop(campo, None)
    for proveedor in ("mixerone", "laser", "milky"):
        usuario, contrasena = f"{proveedor}_usuario", f"{proveedor}_contrasena"
        if usuario in datos and not str(datos[usuario] or "").strip() and contrasena not in datos:
            datos[contrasena] = None


def _probar_caudalimetro(tambo: str, cfg: dict) -> str:
    if cfg.get("caudalimetro") == "delpro":
        hoy = datetime.date.today()
        cargas, _incompleto = despachos_delpro.obtener_cargas(tambo, hoy - datetime.timedelta(days=30), hoy)
        return (f"DelPro contestó: {len(cargas)} despachos cargados en los últimos 30 días." if cargas else
                "DelPro contestó, pero no tiene despachos cargados en los últimos 30 días.")
    if cfg.get("caudalimetro") != "cicla":
        raise cicla.CiclaError("Elegí primero el origen de las cargas.")
    cuenta, motivo = cicla.conexion(cfg)
    if cuenta is None:
        raise cicla.CiclaError(motivo)
    return cicla.probar(*cuenta)


def _probar_usina(tambo: str, cfg: dict) -> str:
    cx, motivo = laserenisima.conexion(tambo, cfg)
    if cx is None:
        raise laserenisima.LaserError(motivo)
    return laserenisima.probar(cx)


# Qué prueba cada botón «Probar» y qué campos de la pantalla mira.
_PRUEBAS = {
    "caudalimetro": (_probar_caudalimetro, ("caudalimetro", "milky_usuario", "milky_contrasena")),
    "usina": (_probar_usina, ("usina_lactea", "laser_usuario", "laser_contrasena", "laser_tambo")),
}


@nucleo.app.post("/api/configuracion/probar/<sector>")
@auth.requiere_rol("admin")
def api_configuracion_probar(sector):
    """Prueba el caudalímetro o la usina con lo ESCRITO en la pantalla, sin guardarlo (una contraseña en blanco es la
    guardada). Solo lee. Que no ande no es un error de este servidor: contesta 200 con `ok` falso y el motivo."""
    tambo = nucleo._tambo_del_request()
    if sector not in _PRUEBAS:
        return jsonify({"error": "No hay nada con ese nombre para probar."}), 404
    if not auth.es_superadmin():
        return jsonify({"error": "Las cuentas de cada tambo las maneja el superadministrador."}), 403
    prueba, campos = _PRUEBAS[sector]
    enviados = request.json or {}
    datos = {c: enviados[c] for c in campos if c in enviados}
    _acomodar_contrasenas(datos)
    guardada = configuracion_tambo.config_de(tambo)
    try:
        nuevos = configuracion_tambo.limpiar(tambo, datos)
        texto = prueba(tambo, {**guardada, **nuevos, **({"usina_elegida": True} if "usina_lactea" in nuevos else {})})
    except (ValueError, cicla.CiclaError, laserenisima.LaserError, despachos_delpro.DespachosError) as exc:
        return jsonify({"ok": False, "texto": str(exc)})
    except Exception as exc:  # noqa: BLE001
        nucleo._registrar("api_configuracion_probar", exc)
        return jsonify({"ok": False, "texto": f"La prueba falló ({type(exc).__name__})."})
    if laserenisima.elegida(tambo, guardada):
        guardada["usina_lactea"] = "la_serenisima"         # La Ponderosa la tiene sin haberla guardado
    if any(nuevos[c] != guardada.get(c) for c in nuevos):
        texto += " Falta guardar la configuración."
    return jsonify({"ok": True, "texto": texto})


@nucleo.app.post("/api/configuracion")
@auth.requiere_rol("admin")
def api_guardar_configuracion():
    tambo = nucleo._tambo_del_request()
    datos = dict(request.json or {})
    base_anterior = tambos.conexion(tambo).get("database")
    cfg_anterior = configuracion_tambo.config_de(tambo)
    # Lo que, si cambia, deja viejo lo ya calculado: el precio de la leche y el dólar (Alimentación y Rentabilidad
    # cachean 6 horas el costo con eso adentro) y de qué mixer son los datos de alimentación.
    sensibles = ("precio_leche", "tipo_cambio", "sistema_alimentacion",
                 "mixerone_usuario", "mixerone_contrasena", "mixerone_cliente", "precios_mixerone",
                 "hora_cambio_dia", "caudalimetro", "usina_lactea", "milky_usuario", "milky_contrasena")
    antes = [cfg_anterior.get(c) for c in sensibles]
    usina_antes = nucleo._conexion_laser(tambo)             # con qué se consultaba La Serenísima (o por qué no se podía)
    if not auth.es_superadmin() and not _sacar_campos_de_origen(tambo, datos, cfg_anterior):
        return jsonify({"error": "La conexión y las cuentas de un tambo deciden qué datos se ven: las cambia el "
                                 "superadministrador."}), 403
    _acomodar_contrasenas(datos)
    try:
        propuesta = {**cfg_anterior, **configuracion_tambo.limpiar(tambo, datos)}
        if (propuesta.get("ip"), propuesta.get("base_datos")) != (cfg_anterior.get("ip"), cfg_anterior.get("base_datos")):
            declarada = tambos.TAMBOS.get(tambo, {})
            tambos.exigir_base_propia(propuesta.get("ip") or declarada.get("server"),
                                      propuesta.get("base_datos") or declarada.get("database"), tambos.rebanos_de(tambo), tambo)
        cfg = configuracion_tambo.guardar(tambo, datos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if (tambos.conexion(tambo).get("database") != base_anterior or [cfg.get(c) for c in sensibles] != antes
            or nucleo._conexion_laser(tambo) != usina_antes):
        _olvidar_datos_de(tambo)
    return jsonify({"config": _config_para_el_navegador(tambo, cfg), "catalogos": nucleo.CATALOGOS_CONFIGURACION,
                    "campos_bloqueados": _campos_bloqueados(), "agregado": tambo not in tambos.TAMBOS,
                    **_estado_archivos(tambo)})
