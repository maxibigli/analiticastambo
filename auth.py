# -*- coding: utf-8 -*-
"""Login y roles de Analítica DelPro (sesión de Flask + usuarios locales).

Los usuarios se guardan en `usuarios.json` (mismo directorio), con la
contraseña ya HASHEADA (nunca en texto plano). Se administran en ⚙ Configuración
› 👥 Usuarios, o con `python gestionar_usuarios.py` — pide la contraseña oculta
(no queda en el historial de la terminal ni la ve nadie más).

Roles:
  "superadmin" -- el administrador general: todo, en TODOS los tambos. En el archivo se guarda como "admin" sin lista de
                 tambos (así los administradores de antes quedan como superadministradores, y una versión anterior del
                 programa los sigue leyendo como administradores).
  "admin"     -- ve todo (Dashboard, Ordeño, Rutina, Evolución, Tareas, Consultas), pero solo de SUS tambos.
  "operario"  -- ve Ordeño, Rutina, Tareas y Consultas. NO ve Dashboard (alertas,
                 integraciones CICLA/La Serenísima) ni Evolución.
  "checklist" -- solo el check-list del celular (ver `app._PANTALLAS_SOLO_CHECKLIST`).
  "revision"  -- la tablet de la sala: abre solo su pantalla (/rotativa/revision en una rotativa, /sala/revision en una
                 convencional; ver `app._NIVELES_RESTRINGIDOS`). Hasta el 06/12/2026 eran tres niveles («palco»,
                 «revision» y «puesto»): los usuarios que ya estaban guardados con los otros dos valen como «revision»
                 (ver `ROLES_ANTIGUOS_DE_TABLET`).

Cada usuario es {"password_hash", "rol", "activo", "sello"} y, si no ve todos
los tambos, "tambos": [ids]. Sin esa clave ve todos, también los que se agreguen
después (así siguen los usuarios que ya estaban). El `sello` cambia al cambiar
la contraseña o al darlo de baja, y con eso se cortan las sesiones que tuviera
abiertas (ver `revisar_sesion`). Los usuarios de antes no tienen "activo" (valen
como activos) ni "sello".
"""
import functools
import json
import os
import re
import secrets
import threading
import time

from flask import jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from tambos import existe as existe_tambo

_RUTA_USUARIOS = os.path.join(os.path.dirname(__file__), "usuarios.json")

ROL_CHECKLIST = "checklist"
ROL_TABLET = "revision"                                 # el mismo nombre que su pantalla (/rotativa o /sala/revision)
ROLES_DE_TABLET = (ROL_TABLET,)
# Los dos niveles de tablet que hubo el 05/12/2026 y se unificaron en «revision». No se pueden elegir (no están en ROLES),
# pero un usuario guardado con ellos sigue entrando y se lo trata como «revision» (ver `_con_niveles_vigentes`).
ROLES_ANTIGUOS_DE_TABLET = ("palco", "puesto")
ROL_SUPERADMIN = "superadmin"
ROLES_DE_ADMINISTRADOR = ("admin", ROL_SUPERADMIN)
ROLES = ("admin", "operario", ROL_CHECKLIST, ROL_TABLET, ROL_SUPERADMIN)
# Cómo se llaman en pantalla, del que menos puede al que más.
NIVELES = ((ROL_CHECKLIST, "Solo check-list"), (ROL_TABLET, "Tablet: revisión"), ("operario", "Operario"),
           ("admin", "Administrador"), (ROL_SUPERADMIN, "Superadministrador"))

# Para las contraseñas que se ponen desde la web (la app está publicada en internet).
MIN_CONTRASENA = 8
MAX_CONTRASENA = 128
# De 2 a 30 letras o números, con punto, guion, guion bajo o espacio en el medio.
_NOMBRE_VALIDO = re.compile(r"(?=.{2,30}\Z)[^\W_](?:[\w .\-]*[^\W_])?")

# Leer y escribir usuarios.json van con candado: en Windows no se puede reemplazar un archivo que otro tiene abierto.
_usuarios_lock = threading.RLock()

# Secciones visibles por rol. El frontend oculta las que no corresponden y el
# backend además bloquea sus endpoints (ver requiere_rol).
#
# NO todas son entradas del menú lateral. Varias pasaron a ser PESTAÑAS dentro
# de otra sección (31/08/2026, para achicar el menú) y siguen acá porque el
# permiso no cambió — es lo que decide si cada pestaña se dibuja:
#   "rendimiento", "flujos", "evolucion"  ->  dentro de "Rutina de ordeño"
#   "proyeccion"                          ->  última pestaña de "Análisis
#                                             Reproductivo"
# El operario tiene "rutina" y "rendimiento" pero NO "flujos" ni "evolucion",
# así que ve dos pestañas y no cuatro; los endpoints de esas dos además exigen
# rol admin. "proyeccion" y "repro" son admin-only enteras.
# "checklist" no tiene ninguna: la página principal ni se le muestra.
PAGINAS_POR_ROL = {
    # El orden sigue al del menú lateral (ver templates/index.html): cosmético
    # para esta lista (solo se usa para membresía, "x in ..."), pero mantenerlo
    # igual evita que alguien lea un orden que ya no es el real.
    "admin": ["dashboard", "consultas", "informes", "comparar", "tablero", "ordeno", "sala_cms", "rutina", "devolucion",
              "unidades", "rendimiento", "flujos", "produccion", "evolucion", "proyeccion", "repro", "alimentacion", "entregas", "rentabilidad",
              "salud", "ficha", "iot", "tareas", "checklist", "sensehub", "configuracion"],
    # "rendimiento" (Rendimiento Sala) estaba dentro de la página "rutina", así
    # que el operario ya lo veía: se le deja al pasar a sección propia.
    "operario": ["ordeno", "sala_cms", "rutina", "rendimiento", "tareas", "consultas"],
}
PAGINAS_POR_ROL[ROL_SUPERADMIN] = PAGINAS_POR_ROL["admin"]


def _con_niveles_vigentes(usuarios):
    """Los usuarios con los niveles de tablet de antes (`ROLES_ANTIGUOS_DE_TABLET`) como el de ahora. Se aplica al leer, así
    que todo lo demás (entrar, la lista del panel, el nivel de una sesión abierta) ve un solo nivel; el archivo se actualiza
    solo la próxima vez que se guarda algo. Un administrador sin lista de tambos ve todos: es el superadministrador."""
    if isinstance(usuarios, dict):
        for datos in usuarios.values():
            if not isinstance(datos, dict):
                continue
            if datos.get("rol") in ROLES_ANTIGUOS_DE_TABLET:
                datos["rol"] = ROL_TABLET
            if datos.get("rol") == "admin" and datos.get("tambos") is None:
                datos["rol"] = ROL_SUPERADMIN
    return usuarios


def _como_se_guarda(datos):
    """El superadministrador se escribe como «admin» sin lista de tambos (ver arriba)."""
    if not isinstance(datos, dict) or datos.get("rol") != ROL_SUPERADMIN:
        return datos
    return {**{k: v for k, v in datos.items() if k != "tambos"}, "rol": "admin"}


def _tambos_guardados(datos):
    """Los tambos de un usuario: None = todos. Cualquier cosa rara en el archivo no da acceso a ninguno."""
    lista = datos.get("tambos")
    if lista is None:
        return None
    return [t for t in lista if isinstance(t, str)] if isinstance(lista, list) else []


def _leer_estricto() -> dict:
    """Los usuarios guardados. Un archivo que existe y no se puede leer es un error, no una lista vacía: con él no se
    pisa nada ni se saca a nadie."""
    with _usuarios_lock:
        try:
            with open(_RUTA_USUARIOS, "r", encoding="utf-8") as f:
                return _con_niveles_vigentes(json.load(f))
        except FileNotFoundError:
            return {}


def _leer_usuarios() -> dict:
    try:
        return _leer_estricto()
    except ValueError:
        return {}


def _guardar_usuarios(usuarios: dict) -> None:
    """Se escribe aparte y se reemplaza de una: un corte a mitad no deja el archivo por la mitad."""
    temporal = _RUTA_USUARIOS + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump({u: _como_se_guarda(d) for u, d in usuarios.items()}, f, indent=2, ensure_ascii=False)
    for intento in range(5):
        try:
            os.replace(temporal, _RUTA_USUARIOS)
            return
        except PermissionError:      # Windows: un antivirus o un editor lo tiene abierto un instante
            if intento == 4:
                raise
            time.sleep(0.2)


def _modificar(cambio) -> None:
    """Lee, aplica `cambio(usuarios)` y guarda, sin que otro pedido se meta en el medio. Si `cambio` levanta, no se
    guarda nada."""
    with _usuarios_lock:
        try:
            usuarios = _leer_estricto()
        except ValueError:
            raise ValueError("El archivo usuarios.json está dañado y no se puede leer: no se cambió nada.") from None
        cambio(usuarios)
        _guardar_usuarios(usuarios)


def _sello_nuevo() -> str:
    return secrets.token_hex(8)


def _registro(password: str, rol: str, tambos=None) -> dict:
    datos = {"password_hash": generate_password_hash(password), "rol": rol, "activo": True, "sello": _sello_nuevo()}
    if tambos is not None and rol != ROL_SUPERADMIN:
        datos["tambos"] = tambos
    return datos


def _es_superadmin_activo(datos: dict) -> bool:
    return datos["rol"] == ROL_SUPERADMIN and datos.get("activo", True)


def _validar_password(password) -> None:
    if not isinstance(password, str) or not MIN_CONTRASENA <= len(password) <= MAX_CONTRASENA:
        raise ValueError(f"La contraseña tiene que tener entre {MIN_CONTRASENA} y {MAX_CONTRASENA} caracteres.")


def _validar_rol(rol) -> None:
    if rol not in ROLES:
        raise ValueError(f"Nivel de acceso inválido (opciones: {', '.join(ROLES)}).")


def _validar_tambos(rol, tambos):
    """La lista de tambos que se guarda para ese nivel; None = todos."""
    if rol == ROL_SUPERADMIN:
        return None
    if tambos is None:
        if rol == "admin":
            raise ValueError("Elegí los tambos de ese administrador (el que ve todos es el superadministrador).")
        return None
    if not isinstance(tambos, list) or not tambos or not all(isinstance(t, str) and existe_tambo(t) for t in tambos):
        raise ValueError("Elegí al menos un tambo de la lista.")
    return list(dict.fromkeys(tambos))


SIN_CAMBIO = object()          # «los tambos que tenga» (None ya significa «todos»)


def crear_o_actualizar(usuario: str, password: str, rol: str, tambos=SIN_CAMBIO) -> None:
    """La que usa `gestionar_usuarios.py`, desde la consola del servidor: crea o pisa, y lo deja activo. Sin `tambos`,
    uno que ya estaba conserva los suyos y uno nuevo ve todos (un «admin» así es superadministrador)."""
    _validar_rol(rol)

    def alta(usuarios):
        if tambos is SIN_CAMBIO:
            lista = _tambos_guardados(usuarios.get(usuario) or {})
        else:
            lista = None if tambos is None else _validar_tambos(rol, tambos)
        usuarios[usuario] = _registro(password, rol, lista)

    _modificar(alta)


def crear(usuario, password, rol, tambos=None) -> None:
    """Un usuario NUEVO desde la web."""
    usuario = usuario.strip() if isinstance(usuario, str) else ""
    if not _NOMBRE_VALIDO.fullmatch(usuario):
        raise ValueError("El usuario tiene que tener de 2 a 30 letras o números (en el medio puede llevar punto, "
                         "guion, guion bajo o espacio).")
    _validar_rol(rol)
    _validar_password(password)
    lista = _validar_tambos(rol, tambos)

    def alta(usuarios):
        if any(u.casefold() == usuario.casefold() for u in usuarios):
            raise ValueError(f"Ya existe el usuario «{usuario}».")
        usuarios[usuario] = _registro(password, rol, lista)

    _modificar(alta)


def cambiar(usuario, rol=None, password=None, activo=None, tambos=SIN_CAMBIO) -> None:
    """Cambia el nivel, los tambos, la contraseña o da de baja / reactiva. Lo que no viene no se toca. No se borra a
    nadie: la baja se puede deshacer, y las cargas que hizo siguen teniendo su nombre."""
    if rol is not None:
        _validar_rol(rol)
    if password is not None:
        _validar_password(password)
    if activo is not None and not isinstance(activo, bool):
        raise ValueError("«activo» tiene que ser sí o no.")

    def modificacion(usuarios):
        antes = usuarios.get(usuario) if isinstance(usuario, str) else None
        if not antes:
            raise ValueError("No existe ese usuario.")
        datos = dict(antes)
        if rol is not None:
            datos["rol"] = rol
        if rol is not None or tambos is not SIN_CAMBIO:
            if tambos is not SIN_CAMBIO:
                lista = tambos
            else:       # cambia solo el nivel: conserva los que tenía (los que todavía existen)
                guardados = _tambos_guardados(antes)
                lista = None if guardados is None else [t for t in guardados if existe_tambo(t)]
            lista = _validar_tambos(datos["rol"], lista)
            if lista is None:
                datos.pop("tambos", None)
            else:
                datos["tambos"] = lista
        if password is not None:
            datos["password_hash"] = generate_password_hash(password)
            datos["sello"] = _sello_nuevo()
        if activo is not None:
            if not activo and antes.get("activo", True):
                datos["sello"] = _sello_nuevo()
            datos["activo"] = activo
        if (_es_superadmin_activo(antes) and not _es_superadmin_activo(datos)
                and not any(u != usuario and _es_superadmin_activo(d) for u, d in usuarios.items())):
            raise ValueError("Tiene que quedar al menos un administrador general (superadministrador) activo.")
        usuarios[usuario] = datos

    _modificar(modificacion)


def con_tambo(tambo_id: str) -> list:
    """Los usuarios que lo tienen en su lista (los que ven todos no cuentan). Con usuarios.json dañado levanta: no se
    borra un tambo sin poder sacarlo de sus listas."""
    try:
        usuarios = _leer_estricto()
    except ValueError:
        raise ValueError("El archivo usuarios.json está dañado y no se puede leer: no se cambió nada.") from None
    return [u for u, d in usuarios.items() if tambo_id in (_tambos_guardados(d) or [])]


def quitar_tambo(tambo_id: str) -> None:
    """Saca un tambo borrado de las listas. Quien se queda sin ninguno NO pasa a ver todos: queda sin ninguno."""
    def cambio(usuarios):
        for datos in usuarios.values():
            if tambo_id in (datos.get("tambos") or []):
                datos["tambos"] = [t for t in datos["tambos"] if t != tambo_id]

    _modificar(cambio)


def eliminar(usuario: str) -> None:
    _modificar(lambda usuarios: usuarios.pop(usuario, None))


def listar() -> list:
    return [{"usuario": u, "rol": d["rol"], "activo": d.get("activo", True), "tambos": _tambos_guardados(d)}
            for u, d in _leer_usuarios().items()]


def tambos_de(usuario: str):
    """Los tambos de un usuario guardado (None = todos); ninguno si no existe."""
    datos = _leer_usuarios().get(usuario)
    return _tambos_guardados(datos) if datos else []


def hay_usuarios() -> bool:
    return bool(_leer_usuarios())


def verificar(usuario: str, password: str):
    """Devuelve el rol si usuario/contraseña son correctos y no está dado de baja, si no None."""
    datos = _leer_usuarios().get(usuario)
    if not datos or not datos.get("activo", True) or not check_password_hash(datos["password_hash"], password):
        return None
    return datos["rol"]


def sello_de(usuario: str):
    return _leer_usuarios().get(usuario, {}).get("sello")


def revisar_sesion() -> None:
    """Una sesión iniciada en /login dura 30 días. En cada pedido se mira que siga valiendo: se corta si al usuario lo
    dieron de baja, lo borraron o le cambiaron la contraseña; un cambio de nivel o de tambos se aplica en el momento. Las
    sesiones que el programa arma para sí mismo (agente de IA, modo televisor, pruebas) no son permanentes y no se
    tocan."""
    if "usuario" not in session or not session.permanent:
        return
    try:
        datos = _leer_estricto().get(session["usuario"])
    except (OSError, ValueError):
        return                       # no se pudo leer: no se echa a todos por eso
    if not datos or not datos.get("activo", True) or datos.get("sello") != session.get("sello"):
        session.clear()
        return
    if session.get("rol") != datos["rol"]:
        session["rol"] = datos["rol"]
    lista = _tambos_guardados(datos)
    if session.get("tambos") != lista:
        session["tambos"] = lista


def tambos_permitidos():
    """Los ids de tambo que puede ver esta sesión; None = todos. Sin sesión (rutas públicas) no hay límite: lo que
    abren es público a propósito."""
    if "usuario" not in session or session.get("rol") == ROL_SUPERADMIN:
        return None
    lista = session.get("tambos")
    return lista if lista is None or isinstance(lista, list) else []


def puede_ver(tambo: str) -> bool:
    permitidos = tambos_permitidos()
    return permitidos is None or tambo in permitidos


def es_superadmin() -> bool:
    """Un administrador sin límite de tambos (también las sesiones de administrador que el programa arma para sí)."""
    rol = session.get("rol")
    return rol == ROL_SUPERADMIN or (rol == "admin" and session.get("tambos") is None)


def usuario_actual():
    return session.get("usuario")


def rol_actual():
    return session.get("rol")


def paginas_visibles() -> list:
    return PAGINAS_POR_ROL.get(rol_actual(), [])


def destino_propio(siguiente):
    """`siguiente` solo si es una ruta de esta misma app; si no, None.

    Es a dónde se vuelve después de entrar y viaja en la dirección del login, así que cualquiera puede escribirlo en un
    enlace. Una ruta propia empieza con UNA sola «/». «//sitio» es otro sitio, y «/\\sitio» el navegador lo lee igual.
    Los caracteres de control se descartan antes de leer la dirección: «/<tab>/sitio» termina siendo «//sitio».
    """
    if not siguiente or not siguiente.startswith("/") or siguiente.startswith("//"):
        return None
    if "\\" in siguiente or any(c < " " for c in siguiente):
        return None
    return siguiente


# --- Bloqueo por intentos fallidos de login (defensa mínima al exponer la app
# a internet vía túnel). En memoria: alcanza para frenar fuerza bruta básica;
# se reinicia si se reinicia el servidor.
_LIMITE_INTENTOS = 5
_BLOQUEO_S = 10 * 60  # 10 minutos
_intentos_fallidos: dict = {}
_intentos_lock = threading.Lock()


def ip_cliente() -> str:
    """IP real del cliente. Detrás de un túnel (Cloudflare) o proxy, la conexión
    TCP que ve Flask es siempre la del túnel/proxy local — la IP real viaja en
    la cabecera CF-Connecting-IP (o X-Forwarded-For como respaldo)."""
    return (request.headers.get("CF-Connecting-IP")
            or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.remote_addr or "desconocida")


def login_bloqueado(ip: str) -> bool:
    with _intentos_lock:
        cant, ultimo = _intentos_fallidos.get(ip, (0, 0))
        if cant < _LIMITE_INTENTOS:
            return False
        if time.time() - ultimo > _BLOQUEO_S:
            _intentos_fallidos.pop(ip, None)
            return False
        return True


def registrar_intento_fallido(ip: str) -> None:
    with _intentos_lock:
        cant, _ = _intentos_fallidos.get(ip, (0, 0))
        _intentos_fallidos[ip] = (cant + 1, time.time())


def limpiar_intentos(ip: str) -> None:
    with _intentos_lock:
        _intentos_fallidos.pop(ip, None)


def requiere_rol(*roles_permitidos):
    """Decorador para endpoints de una sección restringida a ciertos roles
    (ej. Dashboard/Evolución solo para 'admin'; el superadministrador entra
    donde entra el admin). El login en sí ya lo exige `_requerir_login` en
    app.py para toda la app."""
    def decorador(vista):
        @functools.wraps(vista)
        def envoltorio(*args, **kwargs):
            if "usuario" not in session:
                return jsonify({"error": "No autenticado"}), 401
            rol = session.get("rol")
            if rol == ROL_SUPERADMIN and "admin" in roles_permitidos:
                rol = "admin"
            if rol not in roles_permitidos:
                return jsonify({"error": "No tenés permiso para acceder a esta sección."}), 403
            return vista(*args, **kwargs)
        return envoltorio
    return decorador
