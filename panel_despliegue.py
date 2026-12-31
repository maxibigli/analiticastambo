# -*- coding: utf-8 -*-
"""Panel de despliegue de LactIA. Se corre EN SERVER-DELPRO (por RDP); no es parte de la web.

Reemplaza dos cosas que se hacían a mano:
  1. Cargar las variables de entorno (un `setx` por cada una).
  2. Actualizar / iniciar / parar LactIA, el poller del gateway IoT y el túnel de Cloudflare.

POR QUÉ UNA APP DE ESCRITORIO APARTE, Y NO UNA PÁGINA DE LACTIA: tiene que poder parar y
levantar LactIA sin llevarse puesta, y maneja secretos y procesos de producción -- una página
alcanzable por el túnel de Cloudflare sería una puerta que no hace falta abrir. Esto no escucha
en ningún puerto.

LA REGLA QUE ORDENA TODO EL ARCHIVO: nunca confiar en que "el comando anduvo". Cada acción
verifica el estado real después (puerto, procesos, valor leído de vuelta) -- es la lección de
`actualizar.bat` sin Administrador, que falla en silencio y deja corriendo el código viejo.

Las variables van al registro de Windows, igual que `setx`, pero escribiendo directo: `setx`
trunca a 1024 caracteres y se confunde con las comillas. Y como `setx` NO llega a los procesos
que ya existen, al iniciar LactIA se le pasan las variables FRESCAS leídas del registro
(`Entorno.para_hijo`) en vez de las que hereda el panel de cuando se abrió.
"""
from __future__ import annotations

import contextlib
import ctypes
import datetime
import hashlib
import json
import math
import os
import queue
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from typing import Callable, NamedTuple

import versiones

try:
    import winreg
except ImportError:  # solo existe en Windows; el panel no tiene sentido en otro lado
    winreg = None

CARPETA = os.path.dirname(os.path.abspath(__file__))
RUTA_AJUSTES = os.path.join(CARPETA, "panel_despliegue.json")

ATENDER_WEB_MS = 3000           # cada cuánto el panel mira si la web pidió un alta

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


class ErrorPanel(Exception):
    """Un fallo esperable (falta un archivo, no hay permiso...) con un mensaje listo para mostrar."""


# ---------------------------------------------------------------------------
# Ajustes del panel (solo rutas y opciones: NUNCA secretos, ese archivo no es privado)
# ---------------------------------------------------------------------------
AJUSTES_DEFECTO = {
    "python": "",                    # vacío = el intérprete con que se abrió el panel
    "puerto": 5310,
    "script_lactia": "servidor.py",
    "script_iot": "iot_lavado.py",
    "rama": "master",
    "cloudflared_modo": "auto",      # auto | proceso | servicio
    "cloudflared_exe": "",
    "cloudflared_args": "tunnel run",
    "cloudflared_servicio": "cloudflared",
    "url_publica": "",               # vacío = LACTIA_URL_PUBLICA o https://www.analiticastambo.com
    "variables_extra": [],           # nombres que el tambo agregó a mano (para mostrarlas e inyectarlas)
    "carpetas_bases": {},            # {id de tambo: carpeta donde están sus backups de DelPro} (pestaña Base de datos)
    "bases_automaticas": {},         # {id de tambo: true} = restaurar sola cuando llegue un backup nuevo a su carpeta
    "origen_precios": "",            # la planilla de precios nueva que se lleva al servidor (pestaña Precios)
}


def cargar_ajustes(ruta: str = RUTA_AJUSTES) -> dict:
    aj = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
          for k, v in AJUSTES_DEFECTO.items()}
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            guardado = json.load(f)
    except (FileNotFoundError, ValueError, OSError):
        return aj
    if isinstance(guardado, dict):
        for k, defecto in AJUSTES_DEFECTO.items():
            if k in guardado and isinstance(guardado[k], type(defecto)):
                aj[k] = guardado[k]
    return aj


def guardar_ajustes(aj: dict, ruta: str = RUTA_AJUSTES) -> None:
    limpio = {k: aj[k] for k in AJUSTES_DEFECTO if k in aj}
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(limpio, f, indent=2, ensure_ascii=False)


def tambos_del_servidor(config: dict | None = None, equipo: str | None = None) -> list[dict]:
    """Los tambos cuya base está en la instancia SQL de ESTA PC, sin repetir la misma base.

    `ponderosa` (SERVER-DELPRO, instancia DELPRO) y `ponderosa_local` (localhost) apuntan a la misma DDM cuando el
    panel corre en el servidor: sale una sola fila, con el id que no termina en `_local`.
    """
    if config is None:
        import tambos
        config = {i: tambos.conexion(i) for i in tambos.ids()}
    equipo = (equipo if equipo is not None else socket.gethostname()).lower()
    locales = {"localhost", "127.0.0.1", ".", "(local)", equipo}
    por_base: dict[str, dict] = {}
    for tid, c in config.items():
        base = (c.get("database") or "").strip()
        host = re.split(r"[\\,]", (c.get("server") or "").strip(), maxsplit=1)[0].lower()
        if not base or host not in locales:
            continue
        previo = por_base.get(base.lower())
        if previo is None:
            por_base[base.lower()] = {"id": tid, "nombre": c.get("nombre") or tid, "base": base}
        elif previo["id"].endswith("_local") and not tid.endswith("_local"):
            por_base[base.lower()] = {"id": tid, "nombre": c.get("nombre") or tid, "base": base}
    # el orden es el de `config` (no el de la primera aparición de cada base)
    orden = {tid: n for n, tid in enumerate(config)}
    return sorted(por_base.values(), key=lambda t: orden[t["id"]])


# ---------------------------------------------------------------------------
# Catálogo de variables que lee la app
# ---------------------------------------------------------------------------
class Var(NamedTuple):
    nombre: str          # nombre exacto, o prefijo si `prefijo` es True
    grupo: str
    secreta: bool
    ayuda: str
    prefijo: bool = False


# Hay una prueba (tests/test_panel_despliegue.py) que recorre el código y falla si alguna
# variable que la app lee no está acá: este catálogo no se puede desactualizar en silencio.
CATALOGO: tuple[Var, ...] = (
    Var("DELPRO_PWD_", "Base DelPro", True,
        "Contraseña del usuario de lectura de la base DDM. Termina con el id del tambo "
        "(DELPRO_PWD_PONDEROSA, DELPRO_PWD_LAMARTINA...).", True),
    Var("DELPRO_HOST", "Servidor LactIA", False,
        "0.0.0.0 = visible desde la red del tambo; 127.0.0.1 = solo esta PC. Sin valor, "
        "LactIA arranca en 0.0.0.0."),
    Var("DELPRO_PORT", "Servidor LactIA", False, "Puerto de LactIA. Sin valor, 5310."),
    Var("LACTIA_URL_PUBLICA", "Servidor LactIA", False,
        "Dirección pública (con ella se valida la firma del webhook de WhatsApp). "
        "Sin valor, https://www.analiticastambo.com."),
    Var("LACTIA_URL", "Precalentar", False, "Dirección que usa precalentar.py. Sin valor, la local."),
    Var("LACTIA_TAMBO", "Precalentar", False, "Tambo que precalienta precalentar.py. Sin valor, ponderosa."),
    Var("ANTHROPIC_API_KEY", "Inteligencia artificial", True, "Clave de la API de Anthropic (agente y consultas)."),
    Var("FFMPEG_PATH", "Cámaras", False, "Ruta de ffmpeg para las cámaras. Sin valor se busca en el PATH."),
    Var("PODAL_CAM_", "Cámaras", True,
        "Fuente de una cámara podal (URL RTSP, que puede traer usuario y clave). "
        "PODAL_CAM_POSICION_<TAMBO> / PODAL_CAM_MARCHA_<TAMBO>.", True),
    Var("MILKY_USUARIO", "Caudalímetro (Milky)", False, "Usuario de la API de Milky (Controllac)."),
    Var("MILKY_PASSWORD", "Caudalímetro (Milky)", True, "Contraseña de la API de Milky."),
    Var("LASER_USUARIO", "La Serenísima", False, "Usuario del portal de La Serenísima."),
    Var("LASER_PASSWORD", "La Serenísima", True, "Contraseña del portal de La Serenísima."),
    Var("HASTEN_USUARIO", "Haasten (mixer)", False, "Usuario de Haasten (se escribe con UNA 'a')."),
    Var("HASTEN_PASSWORD", "Haasten (mixer)", True, "Contraseña de Haasten."),
    Var("MIXERONE_USUARIO", "MixerOne (mixer)", False, "Usuario de MixerOne."),
    Var("MIXERONE_PASSWORD", "MixerOne (mixer)", True, "Contraseña de MixerOne."),
    # Fila fija para La Ponderosa (se ve «sin definir» hasta cargarla); el resto de los tambos usan el prefijo.
    Var("MIXERONE_CLIENTE_PONDEROSA", "MixerOne (mixer)", False,
        "Id del establecimiento de La Ponderosa en MixerOne (en la cuenta actual: 623). Obligatoria: sin ella "
        "La Ponderosa no recibe datos del mixer."),
    Var("MIXERONE_CLIENTE_", "MixerOne (mixer)", False,
        "Id del establecimiento de MixerOne de cada tambo (la cuenta puede tener varios). "
        "MIXERONE_CLIENTE_<TAMBO>, por ejemplo MIXERONE_CLIENTE_PONDEROSA = 623. Obligatoria: sin ella "
        "ese tambo no recibe datos del mixer.", True),
    Var("SENSEHUB_USER_", "SenseHub (collares)", False, "Usuario del controlador. SENSEHUB_USER_<TAMBO>.", True),
    Var("SENSEHUB_PWD_", "SenseHub (collares)", True, "Contraseña del controlador. SENSEHUB_PWD_<TAMBO>.", True),
    Var("UPS_SNMP_COMMUNITY", "UPS (SNMP)", True,
        "Clave de lectura SNMP («community») de la tarjeta de red de la UPS; por defecto «public». La usa medir_ups.py."),
    Var("UPS_INGESTA_TOKEN", "UPS (SNMP)", True,
        "Clave con la que el agente de la PC del tambo (ups_agente.py) entrega las lecturas de la UPS a LactIA. "
        "Mínimo 20 caracteres; tiene que ser la misma en las dos puntas."),
    Var("TELEGRAM_BOT_TOKEN", "Telegram", True, "Token del bot de Telegram."),
    Var("TELEGRAM_CHAT_ID", "Telegram", False, "Id del chat que recibe los avisos."),
    Var("SMTP_HOST", "Correo", False, "Servidor SMTP (ej. smtp.gmail.com)."),
    Var("SMTP_PORT", "Correo", False, "Puerto SMTP (ej. 587)."),
    Var("SMTP_USUARIO", "Correo", False, "Cuenta desde la que se envía."),
    Var("SMTP_PASSWORD", "Correo", True, "Contraseña de aplicación de esa cuenta."),
    Var("SMTP_DESTINO", "Correo", False, "Dirección que recibe los avisos."),
    Var("SMTP_VERIFICAR_CERTIFICADO", "Correo", False,
        "Último recurso: con 0 (o no, false, off) el correo se manda SIN verificar el certificado del servidor. "
        "Sin valor se verifica. Antes conviene instalar el certificado del firewall en Windows (ver «Email» en INSTALL.md)."),
    Var("TWILIO_ACCOUNT_SID", "WhatsApp (Twilio)", False, "Account SID de Twilio."),
    Var("TWILIO_AUTH_TOKEN", "WhatsApp (Twilio)", True, "Auth token de Twilio."),
    Var("TWILIO_WHATSAPP_FROM", "WhatsApp (Twilio)", False, "Número de origen, ej. whatsapp:+14155238886."),
    Var("WHATSAPP_TELEFONO", "WhatsApp (Twilio)", False, "Teléfono que recibe los avisos, ej. +549341XXXXXXX."),
    Var("TUNNEL_TOKEN", "Cloudflare", True,
        "Solo si el túnel se corre con token. Si usa config.yml, dejarlo vacío. "
        "cloudflared la lee solo del entorno."),
)


def _norm(nombre: str) -> str:
    return nombre.upper()          # los nombres de variable en Windows no distinguen mayúsculas


def en_catalogo(nombre: str) -> Var | None:
    """La entrada del catálogo a la que pertenece `nombre` (exacta, o por prefijo)."""
    n = _norm(nombre)
    for v in CATALOGO:
        if not v.prefijo and _norm(v.nombre) == n:
            return v
    for v in CATALOGO:
        if v.prefijo and n.startswith(_norm(v.nombre)) and len(n) > len(v.nombre):
            return v
    return None


RE_NOMBRE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _expandir(valor: str, env: dict[str, str]) -> str:
    """Resuelve los %VAR% de un valor REG_EXPAND_SZ contra el entorno que se le va a PASAR al
    proceso hijo (no contra el del panel, que puede ser otro). Lo que no existe queda tal cual,
    como hace Windows."""
    return re.sub(r"%([^%]+)%", lambda m: env.get(_norm(m.group(1)), m.group(0)), valor)


def validar_nombre(nombre: str) -> None:
    if not RE_NOMBRE.match(nombre or ""):
        raise ErrorPanel("El nombre solo puede tener letras, números y guión bajo, y no empezar con número.")


def validar_valor(valor: str) -> None:
    if "\x00" in valor:
        raise ErrorPanel("El valor tiene un carácter nulo.")
    if "\n" in valor or "\r" in valor:
        raise ErrorPanel("El valor tiene un salto de línea (¿se pegó con un Enter de más?). "
                         "No lo corrijo solo para no cambiarte una contraseña sin avisar.")


# ---------------------------------------------------------------------------
# Variables de entorno: un "alcance" = una clave del registro
# ---------------------------------------------------------------------------
class Registro:
    """Un alcance de variables de entorno de Windows (Usuario o Equipo)."""

    def __init__(self, raiz, subclave: str, etiqueta: str):
        self.raiz, self.subclave, self.etiqueta = raiz, subclave, etiqueta

    def leer(self) -> dict[str, tuple[str, int]]:
        """{nombre: (valor, tipo)}. Solo textos; el resto de los tipos no son variables de entorno."""
        res: dict[str, tuple[str, int]] = {}
        try:
            with winreg.OpenKey(self.raiz, self.subclave, 0, winreg.KEY_READ) as k:
                i = 0
                while True:
                    try:
                        nombre, valor, tipo = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    if tipo in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and isinstance(valor, str):
                        res[nombre] = (valor, tipo)
        except FileNotFoundError:
            pass
        return res

    def _buscar(self, nombre: str):
        for n, (v, t) in self.leer().items():
            if _norm(n) == _norm(nombre):
                return n, v, t
        return None

    def valor(self, nombre: str) -> str | None:
        previo = self._buscar(nombre)
        return previo[1] if previo else None

    def escribir(self, nombre: str, valor: str) -> None:
        validar_nombre(nombre)
        validar_valor(valor)
        previo = self._buscar(nombre)
        # REG_SZ salvo que ya fuera REG_EXPAND_SZ y el valor siga usando %...%: con REG_EXPAND_SZ
        # un '%' suelto dentro de una contraseña se "expandiría" y la cambiaría sin avisar.
        tipo = winreg.REG_SZ
        if previo and previo[2] == winreg.REG_EXPAND_SZ and "%" in valor:
            tipo = winreg.REG_EXPAND_SZ
        nombre_real = previo[0] if previo else nombre
        try:
            with winreg.CreateKeyEx(self.raiz, self.subclave, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ) as k:
                winreg.SetValueEx(k, nombre_real, 0, tipo, valor)
        except PermissionError as e:
            raise ErrorPanel(f"Sin permiso para escribir en «{self.etiqueta}». "
                             "Abrí el panel como Administrador.") from e
        if self.valor(nombre) != valor:           # leerlo de vuelta: no asumir que se guardó
            raise ErrorPanel(f"Se escribió «{nombre}» pero al leerlo de vuelta no coincide.")

    def borrar(self, nombre: str) -> bool:
        previo = self._buscar(nombre)
        if not previo:
            return False
        try:
            with winreg.OpenKey(self.raiz, self.subclave, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, previo[0])
        except PermissionError as e:
            raise ErrorPanel(f"Sin permiso para borrar de «{self.etiqueta}». "
                             "Abrí el panel como Administrador.") from e
        return True


def difundir_cambio() -> None:
    """Avisa a Windows que cambió el entorno, para que los procesos NUEVOS lo vean sin cerrar sesión."""
    try:
        resultado = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000,
                                                 ctypes.byref(resultado))
    except Exception:  # noqa: BLE001 -- es cortesía: si falla, igual quedó guardado
        pass


class Entorno:
    """Las variables de los dos alcances de Windows. Si una está en los dos, GANA la de Usuario."""

    def __init__(self, usuario: Registro | None = None, equipo: Registro | None = None):
        self.usuario = usuario or Registro(winreg.HKEY_CURRENT_USER, "Environment", "Usuario")
        self.equipo = equipo or Registro(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment", "Equipo")

    def _registro(self, alcance: str) -> Registro:
        if alcance not in ("usuario", "equipo"):
            raise ErrorPanel(f"Alcance desconocido: {alcance}")
        return self.usuario if alcance == "usuario" else self.equipo

    def lectura(self, extras=()) -> list[dict]:
        """Una fila por variable GESTIONADA: las del catálogo (estén o no definidas), las que
        calzan con un prefijo del catálogo y las que el tambo agregó a mano."""
        u, e = self.usuario.leer(), self.equipo.leer()
        por_nombre: dict[str, dict] = {}

        def fila(nombre: str) -> dict:
            return por_nombre.setdefault(_norm(nombre), {
                "nombre": nombre, "usuario": None, "equipo": None, "var": en_catalogo(nombre)})

        for v in CATALOGO:
            if not v.prefijo:
                fila(v.nombre)
        for nombre in list(extras):
            fila(nombre)
        for alcance, datos in (("usuario", u), ("equipo", e)):
            for nombre, (valor, _tipo) in datos.items():
                if en_catalogo(nombre) or _norm(nombre) in por_nombre:
                    fila(nombre)[alcance] = valor
        for f in por_nombre.values():
            f["efectivo"] = f["usuario"] if f["usuario"] is not None else f["equipo"]
            f["en_conflicto"] = (f["usuario"] is not None and f["equipo"] is not None
                                 and f["usuario"] != f["equipo"])
        # En el orden del catálogo (cada grupo junto, usuario antes que contraseña), no alfabético:
        # el alfabeto mezcla los grupos y manda "Cámaras" al final por la tilde.
        orden = {id(v): i for i, v in enumerate(CATALOGO)}
        return sorted(por_nombre.values(),
                      key=lambda f: (orden.get(id(f["var"]), 999), _norm(f["nombre"])))

    def guardar(self, nombre: str, valor: str, alcance: str, quitar_del_otro: bool = False) -> None:
        self._registro(alcance).escribir(nombre, valor)
        if quitar_del_otro:
            self._registro("equipo" if alcance == "usuario" else "usuario").borrar(nombre)
        difundir_cambio()

    def borrar(self, nombre: str, alcance: str) -> bool:
        ok = self._registro(alcance).borrar(nombre)
        if ok:
            difundir_cambio()
        return ok

    def para_hijo(self, extras=(), base: dict | None = None) -> dict[str, str]:
        """Entorno para un proceso que se va a lanzar: el del panel, pisado con las variables
        GESTIONADAS leídas del registro AHORA. Se pisan solo esas -- no PATH, TEMP, etc. -- porque
        el PATH de Usuario se SUMA al del Equipo en Windows, y copiarlo tal cual reemplazaría uno
        por el otro y rompería la búsqueda de `git` y `python`."""
        env = {_norm(k): v for k, v in (os.environ if base is None else base).items()}
        gestionadas = {_norm(x) for x in extras}
        for datos in (self.equipo.leer(), self.usuario.leer()):       # Usuario va último: gana
            for nombre, (valor, tipo) in datos.items():
                if en_catalogo(nombre) or _norm(nombre) in gestionadas:
                    env[_norm(nombre)] = _expandir(valor, env) if tipo == winreg.REG_EXPAND_SZ else valor
        return env


# ---------------------------------------------------------------------------
# Procesos y despliegue (sin pantalla: se prueba sin tkinter)
# ---------------------------------------------------------------------------
def es_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _ps(script: str, timeout: int = 40) -> str:
    """Corre PowerShell y devuelve su salida como texto UTF-8 (la consola de Windows trae
    cp1252 y rompe las tildes y los emojis)."""
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script],
        capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
    return r.stdout.decode("utf-8", "replace").strip()


PS_PROCESOS = r"""
$p = Get-CimInstance Win32_Process |
  Where-Object { $_.Name -in 'python.exe','pythonw.exe','cloudflared.exe' } |
  ForEach-Object { [pscustomobject]@{
      pid = [int]$_.ProcessId; ppid = [int]$_.ParentProcessId; nombre = [string]$_.Name
      cmd = [string]$_.CommandLine
      inicio = $(if ($_.CreationDate) { $_.CreationDate.ToString('s') } else { '' }) } }
if ($null -eq $p) { '[]' } else { ConvertTo-Json -InputObject @($p) -Compress }
"""


def es_script(cmd: str, script: str) -> bool:
    """¿La línea de comandos corre `script`? Se exige que el nombre esté entero: «servidor.py»
    no debe calzar con «dummy_servidor.py»."""
    return re.search(r'(?:^|[\s"\\/])' + re.escape(script) + r'(?:["\s]|$)', cmd or "") is not None


def puerto_abierto(puerto: int, host: str = "127.0.0.1", espera: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, puerto), timeout=espera):
            return True
    except OSError:
        return False


def http_codigo(url: str, timeout: float = 4) -> tuple[int | None, str]:
    """(código HTTP, detalle). Sin código = no se pudo ni conectar."""
    req = urllib.request.Request(url, headers={"User-Agent": "LactIA-panel"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, ""
    except urllib.error.HTTPError as e:
        return e.code, ""
    except (urllib.error.URLError, OSError) as e:
        return None, str(getattr(e, "reason", e))


def _python_por_defecto() -> str:
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":     # pythonw no tiene consola: el log sería ciego
        alt = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.isfile(alt):
            return alt
    return exe


def _hash_archivo(ruta: str) -> str:
    try:
        with open(ruta, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


def cola_de_log(ruta: str, lineas: int = 25) -> str:
    try:
        with open(ruta, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 6000))
            texto = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    return "\n".join(texto.splitlines()[-lineas:])


def problema_de_carpeta(carpeta: str, tambo_id: str, carpetas: dict) -> str | None:
    """Por qué esta carpeta NO sirve como la de `tambo_id` (o None). El restore busca hasta 3 niveles hacia abajo y toma
    el backup más nuevo: con la raíz vieja (`C:\\backupsdelpro`, que tiene una subcarpeta por tambo) o con una carpeta
    compartida, se restauraría el backup de OTRO tambo sin que nada lo avise."""
    def norma(p):
        return os.path.normcase(os.path.normpath(p))
    for otro, ruta in carpetas.items():
        if otro != tambo_id and ruta and norma(ruta) == norma(carpeta):
            return f"Esa carpeta ya es la de «{otro}»: cada tambo necesita la suya, con solo sus backups."
    import restaurar_backup as rb
    ajenos = {n.lower() for n in rb.TAMBOS} | {i.lower() for i in carpetas if i != tambo_id}
    try:
        for hijo in os.listdir(carpeta):
            if hijo.lower() in ajenos and os.path.isdir(os.path.join(carpeta, hijo)):
                return (f"La carpeta tiene una subcarpeta «{hijo}», que parece de otro tambo: se podría restaurar "
                        "su backup por error. Elegí la carpeta que tiene SOLO los backups de este tambo.")
    except OSError as e:
        return f"No puedo leer la carpeta: {e}"
    return None


def _leer_planilla(ruta: str) -> dict:
    """La planilla de precios tal cual está en el archivo (sin el caché de `precios_alimentos.leer`)."""
    try:
        import precios_alimentos
        return precios_alimentos._leer_excel(ruta)
    except ImportError as e:
        raise ErrorPanel(f"Falta una librería para leer la planilla de precios: {e}")
    except Exception as e:  # noqa: BLE001 - un archivo que no es una planilla no tiene que tirar el panel
        return {"error": str(e), "precios": {}}


def comparar_precios(nueva: dict, actual: dict | None) -> dict:
    """Qué cambia si la planilla `nueva` reemplaza a la `actual` (ambas como las devuelve `precios_alimentos`)."""
    pn = (nueva or {}).get("precios") or {}
    pa = (actual or {}).get("precios") or {}
    return {
        "insumos_nueva": len(pn), "insumos_actual": len(pa),
        "agregados": [pn[k]["nombre"] for k in pn if k not in pa],
        "quitados": [pa[k]["nombre"] for k in pa if k not in pn],
        "cambiados": [(pn[k]["nombre"], pa[k].get("precio_kg"), pn[k].get("precio_kg"))
                      for k in pn if k in pa
                      and round(pn[k].get("precio_kg") or 0, 6) != round(pa[k].get("precio_kg") or 0, 6)],
        "estimados_nueva": sum(1 for v in pn.values() if v.get("estimado")),
        "estimados_actual": sum(1 for v in pa.values() if v.get("estimado")),
    }


def _lista_corta(nombres: list[str], maximo: int = 6) -> str:
    resto = len(nombres) - maximo
    return ", ".join(nombres[:maximo]) + (f" (y {resto} más)" if resto > 0 else "")


def _insumos(n: int) -> str:
    return f"{n} insumo" + ("" if n == 1 else "s")


_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def _fecha_con_dia(d: datetime.datetime) -> str:
    return f"{_DIAS[d.weekday()]} {d:%d/%m %H:%M}"


def _momento_legible(iso: str) -> str:
    return f"{versiones.fecha_legible(iso[:10])} {iso[11:16]}"


def _gb(octetos: int) -> str:
    return f"{octetos / 1024 ** 3:.1f}".replace(".", ",") + " GB"


LOG_AUTOMATICO = "base_automatica.log"      # en logs_panel/: lo que hizo «Actualizar sola» sin nadie mirando
LOG_AUTOMATICO_MAX = 512 * 1024             # al pasarlo se guarda como .anterior y se empieza de nuevo


class Despliegue:
    """Todo lo que el panel hace sobre el servidor. `log` recibe cada línea; `confirmar` recibe
    una pregunta y devuelve True/False (la pantalla lo resuelve con un cuadro de diálogo)."""

    def __init__(self, ajustes: dict, entorno: Entorno, log: Callable[[str], None] = print,
                 confirmar: Callable[[str], bool] = lambda m: True, carpeta: str = CARPETA,
                 carpeta_logs: str | None = None):
        self.aj, self.entorno, self.log, self.confirmar = ajustes, entorno, log, confirmar
        self._log_pantalla = log
        self.carpeta = carpeta
        self.carpeta_logs = carpeta_logs or os.path.join(carpeta, "logs_panel")

    # -- piezas ------------------------------------------------------------
    def _python(self) -> str:
        return self.aj.get("python") or _python_por_defecto()

    def _ruta_log(self, nombre: str) -> str:
        return os.path.join(self.carpeta_logs, nombre)

    def _entorno_hijo(self) -> dict[str, str]:
        env = self.entorno.para_hijo(self.aj.get("variables_extra", []))
        env.setdefault("DELPRO_HOST", "0.0.0.0")           # igual que iniciar.bat
        env.setdefault("DELPRO_PORT", str(self.aj["puerto"]))
        # Con la salida a un archivo Python usa cp1252: un emoji en un print tumbaría el servidor.
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        return env

    def listar_procesos(self) -> list[dict]:
        try:
            datos = json.loads(_ps(PS_PROCESOS) or "[]")
        except (ValueError, subprocess.TimeoutExpired) as e:
            raise ErrorPanel(f"No pude listar los procesos: {e}") from e
        yo = os.getpid()
        return [p for p in datos if p.get("pid") != yo]

    def _del_script(self, script: str, procesos=None) -> list[dict]:
        procesos = self.listar_procesos() if procesos is None else procesos
        return [p for p in procesos if p["nombre"].lower() != "cloudflared.exe" and es_script(p.get("cmd"), script)]

    def _de_cloudflared(self, procesos=None) -> list[dict]:
        procesos = self.listar_procesos() if procesos is None else procesos
        return [p for p in procesos if p["nombre"].lower() == "cloudflared.exe"]

    def _matar(self, procesos: list[dict], que: str) -> bool:
        """Cierra los procesos y VERIFICA que no queden. Devuelve True si quedó todo cerrado."""
        for p in procesos:
            self.log(f"  cerrando {que}: PID {p['pid']} ({p['nombre']})")
            subprocess.run(["taskkill", "/PID", str(p["pid"]), "/T", "/F"],
                           capture_output=True, creationflags=CREATE_NO_WINDOW)
        pids = {p["pid"] for p in procesos}
        for _ in range(12):
            time.sleep(0.5)
            if not [p for p in self.listar_procesos() if p["pid"] in pids]:
                return True
        self.log(f"ERROR: siguen vivos: {sorted(pids)}. ¿El panel está abierto como Administrador?")
        return False

    # -- estado ------------------------------------------------------------
    def estado(self) -> dict:
        procesos = self.listar_procesos()
        lac = self._del_script(self.aj["script_lactia"], procesos)
        iot = self._del_script(self.aj["script_iot"], procesos)
        cf = self._de_cloudflared(procesos)
        codigo, _ = http_codigo(f"http://127.0.0.1:{self.aj['puerto']}/login", 3) if lac else (None, "")
        return {
            "lactia": {"procesos": lac, "puerto": puerto_abierto(self.aj["puerto"]), "http": codigo},
            "iot": {"procesos": iot},
            "cloudflared": {"procesos": cf, "servicio": self._servicio_estado()},
            "admin": es_admin(),
        }

    # -- LactIA e IoT (mismo mecanismo: un script de Python) ----------------
    def _iniciar_script(self, que: str, script: str, archivo_log: str, esperar_puerto: int | None) -> bool:
        ya = self._del_script(script)
        if ya:
            self.log(f"{que} ya está corriendo (PID {', '.join(str(p['pid']) for p in ya)}). No inicio otro.")
            return True
        ruta = os.path.join(self.carpeta, script)
        if not os.path.isfile(ruta):
            raise ErrorPanel(f"No existe {ruta}.")
        os.makedirs(self.carpeta_logs, exist_ok=True)
        ruta_log = self._ruta_log(archivo_log)
        py = self._python()
        self.log(f"Iniciando {que}: {py} {script}  (log: {ruta_log})")
        with open(ruta_log, "ab") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} iniciado por el panel =====\n".encode())
            f.flush()
            proc = subprocess.Popen([py, script], cwd=self.carpeta, env=self._entorno_hijo(),
                                    stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                    creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        limite = time.time() + (90 if esperar_puerto else 5)
        while time.time() < limite:
            time.sleep(0.5)
            if proc.poll() is not None:
                self.log(f"ERROR: {que} se cerró enseguida (código {proc.returncode}). Últimas líneas del log:")
                self.log(cola_de_log(ruta_log) or "  (el log está vacío)")
                return False
            if esperar_puerto and puerto_abierto(esperar_puerto):
                codigo, _ = http_codigo(f"http://127.0.0.1:{esperar_puerto}/login", 5)
                self.log(f"OK: {que} escuchando en el puerto {esperar_puerto} (HTTP {codigo}). PID {proc.pid}.")
                return True
        if esperar_puerto:
            self.log(f"ERROR: {que} no abrió el puerto {esperar_puerto} en 90 s. Últimas líneas del log:")
            self.log(cola_de_log(ruta_log) or "  (el log está vacío)")
            return False
        self.log(f"OK: {que} sigue corriendo (PID {proc.pid}).")
        return True

    def _parar_script(self, que: str, script: str) -> bool:
        procs = self._del_script(script)
        if not procs:
            self.log(f"{que} ya estaba parado.")
            return True
        ok = self._matar(procs, que)
        if ok:
            self.log(f"OK: {que} parado.")
        return ok

    def iniciar_lactia(self) -> bool:
        return self._iniciar_script("LactIA", self.aj["script_lactia"], "lactia.log", self.aj["puerto"])

    def parar_lactia(self) -> bool:
        ok = self._parar_script("LactIA", self.aj["script_lactia"])
        if ok and puerto_abierto(self.aj["puerto"]):
            self.log(f"AVISO: el puerto {self.aj['puerto']} sigue ocupado por OTRO programa (no es LactIA).")
        return ok

    def reiniciar_lactia(self) -> bool:
        return self.parar_lactia() and self.iniciar_lactia()

    def iniciar_iot(self) -> bool:
        return self._iniciar_script("Poller IoT", self.aj["script_iot"], "iot.log", None)

    def parar_iot(self) -> bool:
        return self._parar_script("Poller IoT", self.aj["script_iot"])

    def reiniciar_iot(self) -> bool:
        return self.parar_iot() and self.iniciar_iot()

    # -- versiones ----------------------------------------------------------
    def version_en_disco(self) -> tuple[str, str]:
        """(número, commit) de los archivos de la carpeta."""
        historial = versiones.en_disco(self.carpeta)
        return (historial[0][0] if historial else "", versiones.commit_en_disco(self.carpeta))

    def version_corriendo(self) -> tuple[str, str]:
        """(número, commit) del último arranque de LactIA, según su propio registro."""
        filas = versiones.registro(self.carpeta)
        return (filas[-1]["version"], filas[-1].get("commit", "")) if filas else ("", "")

    # -- actualizar ---------------------------------------------------------
    def _correr(self, cmd: list[str], timeout: int) -> int:
        self.log("$ " + " ".join(cmd))
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"       # que falle en vez de quedarse esperando un usuario
        p = subprocess.Popen(cmd, cwd=self.carpeta, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
        vencio = threading.Event()

        def cortar():
            vencio.set()
            p.kill()
        timer = threading.Timer(timeout, cortar)
        timer.start()
        try:
            for linea in iter(p.stdout.readline, b""):
                self.log("  " + linea.decode("utf-8", "replace").rstrip())
            p.wait()
        finally:
            timer.cancel()
            p.stdout.close()
        if vencio.is_set():
            self.log(f"ERROR: se cortó por pasar de {timeout} s.")
            return -1
        return p.returncode

    def actualizar(self) -> bool:
        """Lo mismo que actualizar.bat -- fetch, reset --hard, pip -- y reinicia lo que estaba corriendo."""
        git = shutil.which("git")
        if not git:
            raise ErrorPanel("No encuentro git en el PATH.")
        rama = self.aj["rama"]
        propio_antes = _hash_archivo(os.path.abspath(__file__))
        version_antes = self.version_en_disco()

        sucios = subprocess.run([git, "status", "--short", "--untracked-files=no"], cwd=self.carpeta,
                                capture_output=True, creationflags=CREATE_NO_WINDOW
                                ).stdout.decode("utf-8", "replace").strip()
        if sucios:
            self.log("Hay cambios locales en archivos del repo; el reset los descarta:")
            self.log(sucios)
            if not self.confirmar("Hay cambios locales sin commitear en el servidor (están en el log).\n\n"
                                  "Actualizar los DESCARTA. ¿Seguir?"):
                self.log("Cancelado: no se tocó nada.")
                return False

        if self._correr([git, "fetch", "origin"], 180) != 0:
            self.log("ERROR: git fetch falló (¿sin internet o pide iniciar sesión en GitHub?). No se tocó nada.")
            return False
        self._correr([git, "log", "--oneline", f"HEAD..origin/{rama}"], 30)
        if self._correr([git, "reset", "--hard", f"origin/{rama}"], 60) != 0:
            self.log("ERROR: git reset falló.")
            return False
        version_nueva = self.version_en_disco()
        cambio = versiones.texto_del_cambio(*version_antes, *version_nueva)
        if cambio:
            self.log(cambio)
        if self._correr([self._python(), "-m", "pip", "install", "-q", "-r", "requirements.txt"], 900) != 0:
            self.log("AVISO: pip falló. Si el código nuevo usa una librería nueva, LactIA puede no arrancar.")

        habia_iot = bool(self._del_script(self.aj["script_iot"]))
        ok = self.reiniciar_lactia()
        if habia_iot:                      # lo que no estaba corriendo no se arranca solo
            ok = self.reiniciar_iot() and ok
        if ok and version_nueva[0]:
            u = self.version_corriendo()
            if u == version_nueva:
                self.log(f"OK: LactIA está corriendo la versión {u[0]} ({u[1]}).")
            else:
                self.log(f"AVISO: LactIA arrancó, pero no quedó anotada la versión {version_nueva[0]}. Mirá el número al pie del menú.")
        if _hash_archivo(os.path.abspath(__file__)) != propio_antes:
            self.log("AVISO: el propio panel cambió con esta actualización. Cerralo y volvelo a abrir.")
        self.log("Actualización terminada." if ok else "Actualización terminada CON ERRORES (ver arriba).")
        return ok

    # -- base de datos (pestaña «Base de datos») -------------------------------
    def _carpeta_de_base(self, tambo_id: str) -> str:
        carpeta = (self.aj.get("carpetas_bases") or {}).get(tambo_id, "")
        if not carpeta:
            raise ErrorPanel(f"Elegí la carpeta de los backups de «{tambo_id}» (botón Examinar).")
        if not os.path.isdir(carpeta):
            raise ErrorPanel(f"La carpeta de «{tambo_id}» no existe: {carpeta}")
        problema = problema_de_carpeta(carpeta, tambo_id, self.aj.get("carpetas_bases") or {})
        if problema:
            raise ErrorPanel(f"La carpeta de «{tambo_id}» no sirve: {problema}")
        return carpeta

    def info_base(self, tambo_id: str, resumen=None) -> dict:
        """Qué hay en la carpeta del tambo (solo lee). Para pintar la fila de la pestaña."""
        carpeta = (self.aj.get("carpetas_bases") or {}).get(tambo_id, "")
        if not carpeta:
            return {"estado": "sin_carpeta"}
        if not os.path.isdir(carpeta):
            return {"estado": "carpeta_inexistente", "carpeta": carpeta}
        problema = problema_de_carpeta(carpeta, tambo_id, self.aj.get("carpetas_bases") or {})
        if problema:
            return {"estado": "error", "error": problema}
        if resumen is None:
            import restaurar_backup as rb
            resumen = rb.resumen_carpeta
        return resumen(carpeta, tambo_id)

    def actualizar_base(self, tambo_id: str, base: str, solo_ver: bool = False, forzar: bool = False, *,
                        ejecutar=None, resumen=None, restaurar=None, anteriores=None) -> bool:
        """Lo que hace el botón «Actualizar base» (ver `actualizar_base_con_motivo`)."""
        return self.actualizar_base_con_motivo(tambo_id, base, solo_ver=solo_ver, forzar=forzar, ejecutar=ejecutar,
                                               resumen=resumen, restaurar=restaurar, anteriores=anteriores)[0]

    def actualizar_base_con_motivo(self, tambo_id: str, base: str, solo_ver: bool = False, forzar: bool = False, *,
                                   ejecutar=None, resumen=None, restaurar=None, anteriores=None,
                                   automatico: bool = False, firma_esperada: str | None = None,
                                   medir=None, ultimo=None, base_nueva: bool = False,
                                   confirmar: Callable[[str], bool] | None = None) -> tuple[bool, str]:
        """Restaura en `base` el backup más nuevo de la carpeta del tambo. Devuelve (¿terminó bien?, motivo).

        Si LactIA estaba corriendo la para, y la vuelve a iniciar SIEMPRE al terminar (incluso si el restore falló: en
        ese caso la base actual quedó intacta y LactIA tiene que seguir sirviendo). Si no hay un backup nuevo, no toca
        a LactIA. Con la nueva puesta y verificada, las `<base>_ANT_<fecha>` se borran (la base es una réplica).

        `automatico` («Actualizar sola»): no pregunta, porque no hay nadie para contestar, y a cambio no toca nada si el
        backup ya no es el que se decidió restaurar (`firma_esperada`), si la base que está puesta ya tiene ordeños
        posteriores a la copia (el freno) o si no está probado que entra en el disco; todo queda además en
        logs_panel/base_automatica.log.

        `base_nueva` (alta de un tambo): la base todavía no existe, así que no se reemplaza nada: no pregunta ni para LactIA.
        `confirmar` reemplaza al cuadro de diálogo del panel (un pedido que llegó de la web no tiene a nadie adelante).

        Motivos: restaurado, restaurado_sin_lactia, al_dia, sin_backup, solo_ver, cancelado, no_paro, fallo,
        base_mas_nueva, sin_comprobar, sin_espacio, sin_medida, carpeta_cambio, otra_en_curso."""
        import restaurar_backup as rb
        turno = contextlib.nullcontext(True) if solo_ver else self._turno_de_restauracion()
        with self._registro_automatico(automatico), turno as me_toca:
            if not me_toca:
                self.log("Hay otra ventana del panel restaurando una base: esperá a que termine. No se tocó nada.")
                return False, "otra_en_curso"
            try:
                carpeta = self._carpeta_de_base(tambo_id)
            except ErrorPanel as e:
                if not automatico:
                    raise
                self.log(f"ERROR: {e}")
                return False, "carpeta_cambio"
            ejecutar = ejecutar or rb.sqlcmd(rb.INSTANCIA)
            restaurar = restaurar or rb.restaurar_tambo
            anteriores = anteriores or rb.bases_anteriores
            try:
                info = (resumen or rb.resumen_carpeta)(carpeta, tambo_id, forzar=forzar)
            except Exception as e:  # noqa: BLE001
                if not automatico:
                    raise
                self.log(f"ERROR: no pude leer la carpeta ({e}). No se tocó nada; vuelvo a mirar.")
                return False, "carpeta_cambio"
            for saltado in info.get("saltados", []):
                self.log(f"  se salta {saltado}")
            if info["estado"] == "sin_backup":
                self.log(f"No hay ningún backup completo en {carpeta}. No se tocó nada.")
                return False, "sin_backup"
            if info["estado"] == "al_dia":
                self.log(f"La base [{base}] ya tiene el backup más nuevo ({info['backupdate']:%d/%m/%Y %H:%M}). "
                         "No se tocó nada.")
                return True, "al_dia"
            if solo_ver:
                self.log("(solo ver) no se cambia nada: LactIA sigue como está.")
                restaurar(tambo_id, base, carpeta, ejecutar, forzar=forzar, solo_ver=True, log=self.log,
                          carpeta_propia=True)
                return True, "solo_ver"

            if automatico:
                motivo = self._por_que_no_restaurar_sola(info, base, firma_esperada, ejecutar, anteriores, medir, ultimo)
                if motivo:
                    return False, motivo
            elif not base_nueva and not (confirmar or self.confirmar)(
                    f"Se va a restaurar el backup del {info['backupdate']:%d/%m/%Y %H:%M} ({info['nombre']}) "
                    f"como la base [{base}].\n\n"
                    "• LactIA se para y se vuelve a iniciar sola.\n"
                    f"• La base actual se reemplaza y se BORRA, junto con las anteriores: queda solo la nueva.\n"
                    "• Puede tardar varios minutos.\n\n¿Seguir?"):
                self.log("Cancelado: no se tocó nada.")
                return False, "cancelado"

            habia = not base_nueva and bool(self._del_script(self.aj["script_lactia"]))
            if habia and not self.parar_lactia():
                self.log("ERROR: no pude parar LactIA. No se restauró nada.")
                if not self._del_script(self.aj["script_lactia"]):      # murió a medias: que no quede apagada
                    self.log("LactIA quedó parada: la vuelvo a iniciar.")
                    self.iniciar_lactia()
                return False, "no_paro"
            restauro = False
            try:
                r = restaurar(tambo_id, base, carpeta, ejecutar, forzar=forzar, log=self.log, carpeta_propia=True)
                restauro = (r or {}).get("estado") == "restaurado"
                if not restauro:      # entre la confirmación y acá cambió la carpeta: no se restauró nada
                    self.log(f"AVISO: no restauró nada (estado: {(r or {}).get('estado')}). La base sigue como estaba.")
            except rb.RestauracionError as e:
                self.log(f"ERROR: {e}")
            finally:
                inicio = self.iniciar_lactia() if habia else True
            if not restauro:
                return False, "fallo"
            return (True, "restaurado") if inicio else (False, "restaurado_sin_lactia")

    def nuevo_tambo(self, datos: dict, solo_ver: bool = False, *, ejecutar=None, restaurar=None, anteriores=None,
                    probar=None, guardar=None, confirmar=None, preguntar=None) -> dict | None:
        """Lo que hace «Nuevo tambo…»: restaura el backup de la carpeta como `DDM_<NOMBRE>` y DESPUÉS da de alta el tambo.

        `datos`: nombre, carpeta, sala, rebanos (vacío = el que tenga la base), clave (vacía = la que LactIA ya usa) y
        automatica. Si el tambo ya se agregó desde la web y no tiene carpeta, se completa ese (hace falta `completar`).
        `preguntar(que, detalle)` avisa que falta un dato: hoy solo el rebaño. Devuelve {id, nombre, base} o None si no se dio de alta (el motivo queda en el log). Lo que está mal
        cargado levanta ErrorPanel antes de tocar nada."""
        import alta_tambo
        import restaurar_backup as rb
        import tambos
        nombre, carpeta, sala = datos.get("nombre", ""), datos.get("carpeta", ""), datos.get("sala", "")
        try:
            alta = alta_tambo.revisar(nombre, carpeta, self.aj.get("carpetas_bases") or {})
            puestos = str(datos.get("rebanos") or "").strip()
            puestos = tambos.validar_rebanos(puestos) if puestos else []
        except ValueError as e:
            raise ErrorPanel(str(e)) from None
        if sala not in ("rotativa", "convencional"):
            raise ErrorPanel("Elegí el tipo de sala.")
        if alta["existente"] and not datos.get("completar"):
            raise ErrorPanel(alta_tambo.aviso_existente(alta["id"], alta["base"]) + " Confirmalo para seguir.")
        if solo_ver:
            self.log(f"(solo ver) se crearía «{alta['nombre']}», sala {sala}, con la base [{alta['base']}] restaurada "
                     f"desde {carpeta}. No se cambió nada.")
            return alta
        clave = datos.get("clave") or alta_tambo.clave_en_uso(self.entorno.para_hijo())
        if not clave:
            raise ErrorPanel("No encontré la contraseña de delpro_lectura: escribila en el formulario.")

        ejecutar = ejecutar or rb.sqlcmd(rb.INSTANCIA)
        ya_esta = alta_tambo.base_existe(alta["base"], ejecutar)
        antes = dict(self.aj.get("carpetas_bases") or {})
        self.aj["carpetas_bases"] = {**antes, alta["id"]: carpeta}
        nuevo = None
        try:
            # Sin la base, lo anotado en la carpeta («ya restaurado», quizá en otra PC) no vale: se restaura igual.
            _, motivo = self.actualizar_base_con_motivo(alta["id"], alta["base"], forzar=not ya_esta,
                                                        ejecutar=ejecutar, restaurar=restaurar, anteriores=anteriores,
                                                        base_nueva=not ya_esta, confirmar=confirmar)
            if motivo not in ("restaurado", "restaurado_sin_lactia", "al_dia"):
                self.log("No se creó el tambo.")
                return None
            rebanos = puestos
            if not rebanos:
                hay = alta_tambo.rebanos_de_la_base(alta["base"], ejecutar)
                if len(hay) != 1:
                    if preguntar and hay:
                        preguntar("rebano", [{"rebano": h, "animales": n} for h, n in hay])
                    detalle = ", ".join(f"{h} ({n} animales)" for h, n in hay) or "ninguno"
                    self.log(f"La base [{alta['base']}] quedó restaurada, pero no puedo saber cuál es el rebaño. "
                             f"Tiene: {detalle}." + ("" if preguntar else
                                                      " Volvé a tocar «Nuevo tambo…» y escribí el número."))
                    return None
                rebanos = [hay[0][0]]
            try:
                conexion = alta_tambo.conexion_de(alta["base"], sala, clave)
                nuevo = (alta_tambo.completar(alta["id"], rebanos, conexion) if alta["existente"]
                         else alta_tambo.registrar(alta["nombre"], rebanos, conexion))
            except ValueError as e:
                self.log(f"ERROR: no pude dar de alta el tambo: {e}")
                return None
        finally:
            if nuevo is None:
                self.aj["carpetas_bases"] = antes
        if datos.get("automatica"):
            self.aj["bases_automaticas"] = {**(self.aj.get("bases_automaticas") or {}), nuevo: True}
        (guardar or guardar_ajustes)(self.aj)
        self.log(f"LISTO: «{alta['nombre']}» quedó dado de alta (rebaño {', '.join(map(str, rebanos))}, sala {sala}, "
                 f"base [{alta['base']}]). Falta darle acceso a los usuarios en «Usuarios».")
        falla = (probar or alta_tambo.probar_acceso)(nuevo)
        if falla:
            self.log("AVISO: delpro_lectura no pudo entrar a la base. Revisá la contraseña en Configuración de ese "
                     f"tambo. SQL Server contestó: {falla}")
        if alta["existente"] and self._del_script(self.aj["script_lactia"]):
            self.log("El tambo ya estaba agregado: reinicio LactIA para que olvide lo que había leído de la base anterior.")
            self.reiniciar_lactia()
        return {**alta, "id": nuevo, "rebanos": rebanos, "acceso": not falla}

    def alta_de_la_web(self, pedido: dict, avance=None, **piezas) -> dict | None:
        """Un pedido de «Agregar un tambo» de la web. Lo que haya que preguntar vuelve a la pantalla y no se hace nada."""
        import alta_web
        avance = avance or alta_web.Avance(pedido, self.carpeta_logs)
        datos, preguntas, pantalla = pedido["datos"], {}, self.log

        def log(texto):
            pantalla(texto)
            avance.anotar(texto)

        def confirmar(_mensaje):
            if datos.get("reemplazar"):
                return True
            preguntas["reemplazar"] = True
            return False
        self.log = log
        try:
            r = self.nuevo_tambo(datos, confirmar=confirmar, preguntar=preguntas.__setitem__, **piezas)
        except ErrorPanel as e:
            log(f"ERROR: {e}")
            r = None
        except Exception as e:  # noqa: BLE001 - el detalle queda en el servidor; a la pantalla va qué clase de falla fue
            pantalla("ERROR inesperado:\n" + traceback.format_exc())
            avance.anotar(f"ERROR inesperado ({type(e).__name__}). El detalle está en el panel del servidor.")
            r = None
        finally:
            self.log = pantalla
        if r:
            avance.terminar("listo", tambo=r["id"], base=r["base"], acceso=r["acceso"])
        elif preguntas:
            avance.terminar("pregunta", preguntas=preguntas)
        else:
            avance.terminar("error")
        return r

    def _por_que_no_restaurar_sola(self, info, base, firma_esperada, ejecutar, anteriores, medir,
                                   ultimo) -> str | None:
        """None = adelante. Si no, el motivo (ya anotado). Va ANTES de parar LactIA: sin nadie mirando solo se la toca
        si todo indica que la restauración puede terminar."""
        import restaurar_backup as rb
        self.log(f"Actualización automática de [{base}]: backup del {_fecha_con_dia(info['backupdate'])} "
                 f"({info['nombre']}).")
        if firma_esperada and info.get("firma") != firma_esperada:
            self.log("El backup cambió desde que se decidió restaurarlo: vuelvo a esperar. No se tocó nada.")
            return "carpeta_cambio"
        # El freno: una base que llega más lejos que la copia está en uso (DelPro conectado en vivo) o es más nueva.
        try:
            hasta = (ultimo or rb.ultimo_ordeno)(base, ejecutar)
        except Exception as e:  # noqa: BLE001 - sin saber qué hay puesto, no se pisa
            self.log(f"ERROR: no pude comprobar hasta cuándo llega la base que está puesta ({e}). No se tocó nada.")
            return "sin_comprobar"
        if hasta and hasta > info["backupdate"]:
            self.log(f"NO se restaura: la base [{base}] que está puesta tiene ordeños posteriores a la copia (llega al "
                     f"{_fecha_con_dia(hasta)}). No se tocó nada. Si igual querés poner esa copia, usá «Actualizar base».")
            return "base_mas_nueva"
        try:
            libre, tamano = (medir or rb.medir_espacio)(base, ejecutar)
            necesario = rb.espacio_necesario(info, tamano)
        except Exception as e:  # noqa: BLE001 - sin saber si entra, no se restaura
            self.log(f"ERROR: no pude medir el lugar libre en el disco de SQL Server ({e}). No se tocó nada.")
            return "sin_medida"
        if necesario is None:
            self.log("ERROR: no puedo calcular cuánto lugar pide este backup. No se tocó nada.")
            return "sin_medida"
        if libre < necesario:
            self.log(f"ERROR: no hay lugar en el disco de SQL Server: quedan {_gb(libre)} libres y hacen falta unos "
                     f"{_gb(necesario)}. No se tocó nada.")
            try:
                viejas = (anteriores or rb.bases_anteriores)(base, ejecutar)
                if viejas:
                    self.log(f"Hay {len(viejas)} base(s) anterior(es) ocupando lugar ({', '.join(viejas)}): se sacan "
                             "con «Borrar anteriores…».")
            except rb.RestauracionError as e:
                self.log(f"AVISO: no pude ver las bases anteriores: {e}")
            return "sin_espacio"
        return None

    def limpiar_anteriores(self, bases: list[str], solo_ver: bool = False, *, ejecutar=None) -> bool:
        """«Borrar anteriores…»: saca las `<base>_ANT_*` que ya se juntaron. Pregunta nombrando cada una."""
        import restaurar_backup as rb
        ejecutar = ejecutar or rb.sqlcmd(rb.INSTANCIA)
        with self._turno_de_restauracion() as me_toca:
            if not me_toca:
                self.log("Hay otra ventana del panel restaurando una base: esperá a que termine. No se tocó nada.")
                return False
            viejas = {b: rb.bases_anteriores(b, ejecutar) for b in bases}
            nombres = [n for lista in viejas.values() for n in lista]
            if not nombres:
                self.log("No hay bases anteriores para borrar.")
                return True
            if solo_ver:
                self.log(f"(solo ver) se borrarían {len(nombres)}: {', '.join(nombres)}")
                return True
            if not self.confirmar(f"Se van a BORRAR {len(nombres)} base(s) anterior(es):\n\n" + "\n".join(nombres)
                                  + "\n\nQuedan solo las operativas. No se puede deshacer.\n\n¿Borrar?"):
                self.log("Cancelado: no se borró nada.")
                return False
            borradas = [n for b, lista in viejas.items() if lista for n in rb.borrar_anteriores(b, ejecutar, self.log)]
            self.log(f"Listo: se borraron {len(borradas)} base(s).")
            return True

    @contextlib.contextmanager
    def _registro_automatico(self, activo: bool):
        """Mientras dura, cada línea del log (también las de parar e iniciar LactIA) va además al archivo."""
        pantalla = self.log
        if activo:
            def pantalla_y_archivo(texto):
                pantalla(texto)
                self._al_archivo_automatico(texto)
            self.log = pantalla_y_archivo
        try:
            yield
        except Exception:
            if activo:                      # sin nadie mirando, el archivo es lo único que queda
                self._al_archivo_automatico("ERROR inesperado:\n" + traceback.format_exc())
            raise
        finally:
            self.log = pantalla

    @contextlib.contextmanager
    def _turno_de_restauracion(self):
        """Una restauración a la vez en este servidor, aunque haya dos ventanas del panel abiertas: comparten la carpeta
        de trabajo y una le borraría el .bak a la otra. Da False si el turno lo tiene otra. Si el panel se cierra o se
        cae, Windows suelta el candado solo."""
        import msvcrt
        try:
            os.makedirs(self.carpeta_logs, exist_ok=True)
            archivo = open(self._ruta_log("restaurando.lock"), "a+b")
        except OSError:
            archivo = None                  # sin poder crear el archivo no se traba todo: queda como antes
        if archivo is None:
            yield True
            return
        with archivo:
            archivo.seek(0)
            try:
                msvcrt.locking(archivo.fileno(), msvcrt.LK_NBLCK, 1)
                mio = True
            except OSError:
                mio = False
            try:
                yield mio
            finally:
                if mio:
                    archivo.seek(0)
                    msvcrt.locking(archivo.fileno(), msvcrt.LK_UNLCK, 1)

    def anotar_automatico(self, texto: str) -> None:
        """Una línea de «Actualizar sola»: en la pantalla y en logs_panel/base_automatica.log."""
        self._log_pantalla(texto)
        self._al_archivo_automatico(texto)

    def _al_archivo_automatico(self, texto: str) -> None:
        ruta = self._ruta_log(LOG_AUTOMATICO)
        try:
            os.makedirs(self.carpeta_logs, exist_ok=True)
            if os.path.isfile(ruta) and os.path.getsize(ruta) > LOG_AUTOMATICO_MAX:
                os.replace(ruta, ruta + ".anterior")
            with open(ruta, "a", encoding="utf-8") as f:
                f.write(f"{datetime.datetime.now():%d/%m/%Y %H:%M:%S} {texto}\n")
        except OSError:
            pass            # el registro no puede frenar una restauración

    # -- planilla de precios --------------------------------------------------
    def destino_precios(self) -> str:
        """Dónde lee LactIA la planilla de precios: la que configuró el tambo, o la de la carpeta de la app."""
        import configuracion_tambo
        import tambos
        return (configuracion_tambo.ruta_precios(tambos.DEFAULT_TAMBO, self.carpeta)
                or os.path.join(self.carpeta, "Precios_alimentos.xlsx"))

    def info_precios(self, destino: str | None = None, leer=None) -> dict:
        """La planilla que usa LactIA ahora (solo lee). Para pintar la pestaña."""
        destino = destino or self.destino_precios()
        if not os.path.isfile(destino):
            return {"destino": destino, "existe": False}
        datos = (leer or _leer_planilla)(destino)
        return {"destino": destino, "existe": True, "error": datos.get("error"),
                "insumos": len(datos.get("precios") or {}),
                "estimados": comparar_precios(datos, None)["estimados_nueva"],
                "modificado": datetime.datetime.fromtimestamp(os.path.getmtime(destino))}

    def actualizar_precios(self, origen: str, destino: str | None = None, solo_ver: bool = False, *,
                           leer=None) -> bool:
        """Reemplaza la planilla de precios de LactIA por `origen`.

        El archivo no está en git (es de cada instalación): un `git pull` nunca lo trae. La anterior NO se borra: queda
        en `precios_anteriores/`. LactIA guarda los costos en memoria (30 minutos o más), así que si estaba corriendo
        se la reinicia para que tome los precios nuevos de inmediato."""
        destino = destino or self.destino_precios()
        leer = leer or _leer_planilla
        origen = (origen or "").strip()
        if not origen:
            raise ErrorPanel("Elegí la planilla de precios nueva (botón Examinar).")
        if not os.path.isfile(origen):
            raise ErrorPanel(f"La planilla elegida no existe: {origen}")
        existe = os.path.isfile(destino)
        if existe and os.path.samefile(origen, destino):
            raise ErrorPanel("La planilla elegida es la misma que ya usa LactIA: elegí el archivo nuevo, no ese.")
        nueva = leer(origen)
        if nueva.get("error"):
            raise ErrorPanel(f"La planilla elegida no se puede leer: {nueva['error']}")
        if not nueva.get("precios"):
            raise ErrorPanel("La planilla elegida no tiene ningún precio de insumos (¿es la correcta?).")
        if existe and _hash_archivo(origen) == _hash_archivo(destino):
            self.log("La planilla de LactIA ya está al día (es idéntica a la elegida). No se tocó nada.")
            return True

        actual = None
        if existe:
            actual = leer(destino)
            if actual.get("error"):
                self.log(f"AVISO: la planilla actual no se pudo leer ({actual['error']}); se reemplaza igual.")
                actual = None
        c = comparar_precios(nueva, actual)
        self.log(f"Planilla nueva: {_insumos(c['insumos_nueva'])} ({c['estimados_nueva']} con precio estimado)")
        self.log(f"Planilla actual: {_insumos(c['insumos_actual'])} ({c['estimados_actual']} con precio estimado)"
                 if existe else "Planilla actual: no hay (se crea).")
        if c["agregados"]:
            self.log(f"  se agregan {_insumos(len(c['agregados']))}: {_lista_corta(c['agregados'])}")
        if c["cambiados"]:
            self.log(f"  cambia el precio de {_insumos(len(c['cambiados']))}: "
                     f"{_lista_corta([n for n, _a, _d in c['cambiados']])}")
        if c["quitados"]:
            self.log(f"  la nueva NO tiene {_insumos(len(c['quitados']))} que la actual sí: "
                     f"{_lista_corta(c['quitados'])}")
        if solo_ver:
            self.log("(solo ver) no se cambia nada: LactIA sigue como está.")
            return True

        habia = bool(self._del_script(self.aj["script_lactia"]))
        pregunta = [f"Se va a reemplazar la planilla de precios de LactIA:\n{destino}\n"]
        if c["agregados"]:
            pregunta.append(f"• Se agregan {_insumos(len(c['agregados']))}: {_lista_corta(c['agregados'])}.")
        if c["cambiados"]:
            pregunta.append(f"• Cambia el precio de {_insumos(len(c['cambiados']))}.")
        if c["quitados"]:
            pregunta.append(f"• OJO: la nueva NO tiene {_insumos(len(c['quitados']))} que la actual sí tiene: "
                            f"{_lista_corta(c['quitados'])}. ¿Elegiste una planilla más vieja?")
        if existe:
            pregunta.append("• La actual NO se borra: queda en la carpeta precios_anteriores.")
        pregunta.append("• LactIA se reinicia (unos segundos) para tomar los precios de inmediato."
                        if habia else "• LactIA está parada: no se toca.")
        if not self.confirmar("\n".join(pregunta) + "\n\n¿Seguir?"):
            self.log("Cancelado: no se tocó nada.")
            return False

        carpeta = os.path.dirname(destino)
        copia = None
        tmp = destino + ".nuevo"
        try:
            if existe:
                guardadas = os.path.join(carpeta, "precios_anteriores")
                os.makedirs(guardadas, exist_ok=True)
                base, ext = os.path.splitext(os.path.basename(destino))
                copia = os.path.join(guardadas, f"{base}_{datetime.datetime.now():%Y%m%d_%H%M%S}{ext}")
                shutil.copyfile(destino, copia)
                self.log(f"La planilla anterior quedó guardada en {copia}")
            shutil.copyfile(origen, tmp)         # copyfile (no copy2): la fecha de hoy, así nada la toma por vieja
            os.replace(tmp, destino)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise ErrorPanel(f"No pude copiar la planilla: {e}. (¿Está abierta en Excel? Cerrala y probá de nuevo.) "
                             "La planilla de LactIA quedó como estaba.")
        chequeo = leer(destino)
        if chequeo.get("error") or len(chequeo.get("precios") or {}) != c["insumos_nueva"]:
            self.log("ERROR: la planilla copiada no se lee bien; vuelvo a la anterior.")
            try:
                if copia:
                    shutil.copyfile(copia, tmp)
                    os.replace(tmp, destino)
                else:
                    os.remove(destino)
            except OSError as e:
                self.log(f"ERROR: no pude volver a la anterior: {e}. Está en {copia}")
            return False
        self.log(f"OK: LactIA ahora usa la planilla nueva ({_insumos(c['insumos_nueva'])}).")
        if not habia:
            return True
        self.log("Reiniciando LactIA para que tome los precios…")
        return self.reiniciar_lactia()

    def dar_acceso_lectura(self, base: str, ejecutar=None) -> bool:
        """Vuelve a dar a `delpro_lectura` el acceso a `base` (se pierde en cada restore). No para LactIA."""
        import restaurar_backup as rb
        try:
            rb.dar_acceso_lectura(base, ejecutar or rb.sqlcmd(rb.INSTANCIA))
        except rb.RestauracionError as e:
            self.log(f"ERROR: {e}")
            return False
        self.log(f"OK: delpro_lectura tiene acceso de lectura a [{base}].")
        return True

    # -- Cloudflare ---------------------------------------------------------
    def _servicio_estado(self) -> str:
        nombre = self.aj["cloudflared_servicio"]
        if not re.match(r"^[\w .\-]+$", nombre or ""):
            return ""
        try:
            return _ps(f"(Get-Service -Name '{nombre}' -ErrorAction SilentlyContinue).Status", 15)
        except subprocess.TimeoutExpired:
            return ""

    def modo_cloudflared(self) -> str:
        modo = self.aj["cloudflared_modo"]
        if modo in ("proceso", "servicio"):
            return modo
        # auto: manda lo que está pasando, no lo que existe. En SERVER-DELPRO el servicio de
        # Windows EXISTE pero está detenido (se reiniciaba en bucle) y el túnel corre como un
        # proceso suelto: decidir por "existe" hacía que Parar detuviera un servicio ya parado,
        # dijera OK y dejara el túnel andando.
        return "servicio" if self._servicio_estado().lower() == "running" else "proceso"

    def _exe_cloudflared(self) -> str:
        candidatos = [self.aj.get("cloudflared_exe"), shutil.which("cloudflared"),
                      r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
                      r"C:\Program Files\cloudflared\cloudflared.exe", r"C:\cloudflared\cloudflared.exe",
                      os.path.expandvars(r"%USERPROFILE%\cloudflared.exe")]
        for c in candidatos:
            if c and os.path.isfile(c):
                return c
        raise ErrorPanel("No encuentro cloudflared.exe. Indicá la ruta en Ajustes (o, si lo corrés como "
                         "servicio de Windows, poné el modo «servicio»).")

    def _esperar_servicio(self, estado: str) -> bool:
        for _ in range(40):
            if self._servicio_estado().lower() == estado.lower():
                return True
            time.sleep(0.5)
        return False

    def iniciar_cloudflared(self) -> bool:
        modo = self.modo_cloudflared()
        if self._de_cloudflared():
            self.log("Cloudflare ya está corriendo. No inicio otro conector.")
            return True
        if modo == "servicio":
            nombre = self.aj["cloudflared_servicio"]
            self.log(f"Iniciando el servicio de Windows «{nombre}»")
            _ps(f"Start-Service -Name '{nombre}'", 60)
            ok = self._esperar_servicio("Running")
            self.log("OK: servicio en marcha." if ok else
                     "ERROR: el servicio no quedó en marcha. Si ya falló antes, probá el modo «proceso» en Ajustes.")
            return ok
        if self._servicio_estado().lower() == "running":
            self.log("AVISO: el servicio cloudflared está en marcha: iniciar otro proceso deja DOS conectores.")
        exe = self._exe_cloudflared()
        os.makedirs(self.carpeta_logs, exist_ok=True)
        ruta_log = self._ruta_log("cloudflared.log")
        cmd = [exe] + shlex.split(self.aj["cloudflared_args"], posix=False)
        self.log("Iniciando Cloudflare: " + " ".join(cmd))
        with open(ruta_log, "ab") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} iniciado por el panel =====\n".encode())
            f.flush()
            proc = subprocess.Popen(cmd, cwd=os.path.dirname(exe), env=self._entorno_hijo(),
                                    stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                    creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        time.sleep(4)
        if proc.poll() is not None:
            self.log(f"ERROR: cloudflared se cerró enseguida (código {proc.returncode}). Últimas líneas del log:")
            self.log(cola_de_log(ruta_log) or "  (el log está vacío)")
            return False
        self.log(f"OK: cloudflared corriendo (PID {proc.pid}). Probando el acceso público...")
        return self.verificar_publico(espera=40)

    def parar_cloudflared(self) -> bool:
        """Para el túnel sea como corra: si el servicio de Windows está en marcha lo detiene (matarlo
        como proceso haría que Windows lo vuelva a levantar), y después cierra cualquier proceso que
        quede, que es el caso del túnel corrido a mano. Termina verificando que no quede ninguno."""
        servicio_andaba = self._servicio_estado().lower() == "running"
        if servicio_andaba:
            nombre = self.aj["cloudflared_servicio"]
            self.log(f"Parando el servicio de Windows «{nombre}»")
            _ps(f"Stop-Service -Name '{nombre}' -Force", 60)
            if not self._esperar_servicio("Stopped"):
                self.log("ERROR: el servicio no se detuvo (¿Administrador?).")
                return False
        procs = self._de_cloudflared()
        if procs and not self._matar(procs, "Cloudflare"):
            return False
        if self._de_cloudflared():
            self.log("ERROR: cloudflared sigue corriendo.")
            return False
        self.log("OK: Cloudflare parado." if (servicio_andaba or procs) else "Cloudflare ya estaba parado.")
        return True

    def reiniciar_cloudflared(self) -> bool:
        return self.parar_cloudflared() and self.iniciar_cloudflared()

    def url_publica(self) -> str:
        url = self.aj.get("url_publica") or self.entorno.usuario.valor("LACTIA_URL_PUBLICA") \
            or self.entorno.equipo.valor("LACTIA_URL_PUBLICA") or "https://www.analiticastambo.com"
        return url.rstrip("/")

    def verificar_publico(self, espera: int = 0) -> bool:
        """Pide /login por la dirección pública. Con `espera`, reintenta ese tiempo (el túnel tarda en subir)."""
        url = self.url_publica() + "/login"
        limite = time.time() + espera
        while True:
            codigo, detalle = http_codigo(url, 10)
            if codigo in (200, 302):
                self.log(f"OK: {url} responde {codigo}. El acceso público anda.")
                return True
            if time.time() >= limite:
                break
            time.sleep(3)
        if codigo is None:
            self.log(f"ERROR: no se pudo conectar a {url}: {detalle}")
        elif codigo in (502, 503, 504):
            self.log(f"AVISO: Cloudflare responde {codigo}: el túnel está, pero LactIA no contesta (¿está iniciada?).")
        elif codigo in (530, 1033, 1016):
            self.log(f"ERROR: Cloudflare responde {codigo}: el túnel está caído.")
        else:
            self.log(f"AVISO: {url} respondió {codigo}.")
        return False


# ---------------------------------------------------------------------------
# «Actualizar sola»: cuándo restaurar (sin pantalla: se prueba con un reloj y una carpeta de mentira)
# ---------------------------------------------------------------------------
INTERVALO_VIGIA_S = 60          # cada cuánto se miran las carpetas de los tambos con «Actualizar sola»
PRIMERA_MIRADA_S = 15           # la primera, al ratito de abrir el panel
ESTABLE_MIN_S = 240             # un .zip/.7z se restaura cuando lleva este rato sin cambiar
ESTABLE_PARTES_S = 900          # las partes .bak sueltas se suben de a una: más margen, para no tomar el juego a medias
REVISAR_ERROR_S = 600           # carpeta que no está o no se puede leer: cada cuánto se vuelve a probar
REINTENTO_ESPACIO_S = 1800      # sin lugar en el disco (o sin poder medirlo): cada cuánto se vuelve a probar


class VigiaDeBases:
    """Decide CUÁNDO restaurar sola la base de un tambo; no restaura nada (eso es `Despliegue.actualizar_base_con_motivo`).

    Solo mira los tambos con «Actualizar sola» encendida. Un backup se restaura cuando lleva un rato quieto (Drive los
    baja de a poco); uno que FALLÓ no se vuelve a intentar solo, porque pararía LactIA una y otra vez, y uno nuevo sí.
    Mientras los archivos de la carpeta no cambien no se vuelve a abrir ningún .zip."""

    def __init__(self, despliegue: Despliegue, ahora: Callable[[], float] = time.time, huella=None):
        self.d, self.ahora, self.huella = despliegue, ahora, huella
        self._tambos: dict[str, dict] = {}

    def activo(self, tambo_id: str) -> bool:
        return (self.d.aj.get("bases_automaticas") or {}).get(tambo_id) is True

    def olvidar(self, tambo_id: str) -> None:
        self._tambos.pop(tambo_id, None)

    def texto(self, tambo_id: str) -> str:
        """Qué está haciendo, para la fila de la pestaña."""
        return self._tambos.get(tambo_id, {}).get("texto", "")

    def _estado(self, tambo_id: str) -> dict:
        return self._tambos.setdefault(tambo_id, {
            "huella": None, "proxima": 0.0, "firma": None, "desde": 0.0, "fallidas": set(), "atrasadas": set(),
            "avisado": None, "texto": "", "decision": {"accion": "nada", "motivo": "", "firma": None}})

    @staticmethod
    def _queda(e: dict, proxima: float, texto: str, accion: str, motivo: str, firma: str | None = None) -> dict:
        """Anota qué se contesta (y se muestra) hasta `proxima` si la carpeta no cambia."""
        e.update(proxima=proxima, texto=texto, decision={"accion": accion, "motivo": motivo, "firma": firma})
        return e["decision"]

    def _marca(self, tambo_id: str):
        carpeta = (self.d.aj.get("carpetas_bases") or {}).get(tambo_id, "")
        if not carpeta:                     # sin esto se recorrería la carpeta del propio panel
            return ()
        if self.huella:
            return self.huella(carpeta)
        import restaurar_backup as rb
        return rb.huella_carpeta(carpeta)

    def revisar(self, tambo_id: str) -> dict:
        """{"accion": "restaurar" | "esperar" | "nada", "motivo", "firma"}. «restaurar» solo sale de mirar en el momento."""
        if not self.activo(tambo_id):
            return {"accion": "nada", "motivo": "apagada", "firma": None}
        e, t = self._estado(tambo_id), self.ahora()
        try:
            marca = self._marca(tambo_id)
        except OSError:
            marca = None                    # no se pudo listar: `info_base` dirá por qué
        if marca == e["huella"] and t < e["proxima"]:
            return e["decision"]
        e["huella"] = marca
        try:
            info = self.d.info_base(tambo_id)
        except Exception as ex:  # noqa: BLE001 - Drive caído, permiso, un zip raro: se avisa y se reintenta
            info = {"estado": "error", "error": str(ex)}

        estado = info.get("estado")
        if estado in ("sin_carpeta", "carpeta_inexistente", "error"):
            que = {"sin_carpeta": "no hay carpeta elegida", "carpeta_inexistente": "la carpeta no existe"}.get(
                estado) or f"no pude leer la carpeta: {info.get('error', '')}"
            if que != e["avisado"]:
                e["avisado"] = que
                self.d.anotar_automatico(f"Automática («{tambo_id}»): {que}. Vuelvo a probar cada "
                                         f"{REVISAR_ERROR_S // 60} min.")
            return self._queda(e, t + REVISAR_ERROR_S, f"Automática: {que}.", "nada", estado)
        e["avisado"] = None
        # Con archivos salteados (bajándose, recién tocados) hay que volver a mirar aunque la carpeta ya no cambie.
        proxima = t + INTERVALO_VIGIA_S if info.get("saltados") else math.inf
        if estado == "sin_backup":
            return self._queda(e, proxima, "Automática: esperando un backup completo en la carpeta.", "nada", estado)
        cuando = _fecha_con_dia(info["backupdate"])
        if estado == "al_dia":
            return self._queda(e, proxima, f"Automática: al día (backup del {cuando}).", "nada", estado)

        firma = info.get("firma")
        if firma in e["atrasadas"]:
            return self._queda(e, proxima, f"Automática: no restaura el backup del {cuando}: la base puesta tiene ordeños "
                               "posteriores («Actualizar base» lo pone igual).", "nada", "base_mas_nueva", firma)
        if firma in e["fallidas"]:
            return self._queda(e, proxima, f"Automática: el backup del {cuando} FALLÓ y no se reintenta solo "
                               "(mirá el log; «Actualizar base» lo vuelve a probar).", "nada", "fallo", firma)
        espera = ESTABLE_PARTES_S if info.get("tipo") == "bak" else ESTABLE_MIN_S
        if firma != e["firma"]:
            e["firma"], e["desde"] = firma, t
            self.d.anotar_automatico(f"Automática («{tambo_id}»): llegó un backup nuevo, del {cuando} "
                                     f"({info['nombre']}); lo restauro cuando lleve {espera // 60} min sin cambiar.")
        if t < e["desde"] + espera:
            return self._queda(e, e["desde"] + espera, f"Automática: llegó el backup del {cuando}; se restaura cuando "
                               f"lleve {espera // 60} min sin cambiar.", "esperar", "nuevo", firma)
        self._queda(e, 0.0, f"Automática: va a restaurar el backup del {cuando}.", "nada", "nuevo", firma)
        return {"accion": "restaurar", "motivo": "nuevo", "firma": firma}

    def registrar_resultado(self, tambo_id: str, firma: str | None, motivo: str) -> None:
        """Qué pasó con la restauración que se había decidido (`motivo` de `actualizar_base_con_motivo`)."""
        e, t = self._estado(tambo_id), self.ahora()
        if motivo in ("sin_espacio", "sin_medida", "sin_comprobar"):
            que = {"sin_espacio": "no hay lugar en el disco", "sin_medida": "no pudo medir el lugar libre",
                   "sin_comprobar": "no pudo comprobar la base que está puesta"}[motivo]
            self._queda(e, t + REINTENTO_ESPACIO_S, f"Automática: {que} (mirá el log); vuelve a probar en "
                        f"{REINTENTO_ESPACIO_S // 60} min.", "nada", motivo, firma)
        elif motivo == "base_mas_nueva":        # esa copia quedó atrás: no cambia por volver a probar
            e["atrasadas"].add(firma)
            self._queda(e, math.inf, "Automática: no restaura: la base puesta tiene ordeños posteriores a la copia "
                        "(«Actualizar base» la pone igual).", "nada", motivo, firma)
        elif motivo in ("restaurado", "restaurado_sin_lactia", "al_dia", "sin_backup", "carpeta_cambio", "otra_en_curso"):
            e["firma"] = None
            self._queda(e, 0.0, "Automática: mirando la carpeta.", "nada", motivo)
        else:                                   # fallo, no_paro o lo que no se esperaba
            e["fallidas"].add(firma)
            self.d.anotar_automatico(f"Automática («{tambo_id}»): la restauración falló ({motivo}). Ese backup no se "
                                     "reintenta solo.")
            self._queda(e, math.inf, "Automática: la restauración FALLÓ (mirá el log); ese backup no se reintenta "
                        "solo.", "nada", "fallo", firma)


# ---------------------------------------------------------------------------
# Pantalla
# ---------------------------------------------------------------------------
def reabrir_como_admin() -> bool:
    params = " ".join(f'"{a}"' for a in [os.path.abspath(__file__)] + sys.argv[1:])
    try:
        return ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, CARPETA, 1) > 32
    except Exception:  # noqa: BLE001
        return False


class Panel:
    def __init__(self, ajustes: dict | None = None, entorno: Entorno | None = None, visible: bool = True):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.aj = ajustes if ajustes is not None else cargar_ajustes()
        self.entorno = entorno or Entorno()
        self.cola: queue.Queue = queue.Queue()
        self.ocupado = False
        self.cambio_pendiente = False
        self.mostrar_secretos = False
        self.d = Despliegue(self.aj, self.entorno, log=self._log, confirmar=self._confirmar_desde_hilo)
        self.vigia = VigiaDeBases(self.d)
        self._mirando = False               # hay un hilo mirando las carpetas

        self.raiz = tk.Tk()
        self.raiz.title("LactIA — Panel de despliegue")
        self.raiz.geometry("980x700")
        self.raiz.minsize(820, 560)
        if not visible:
            self.raiz.withdraw()
        self._id_bombear = self._id_sondeo = self._id_vigia = self._id_web = None
        self._web = {"carpetas": [], "memoria": {}, "mirado": 0.0, "mirando": False, "completo": False}
        self.raiz.protocol("WM_DELETE_WINDOW", self.cerrar)
        self._armar()
        self._refrescar_variables()
        self._id_bombear = self.raiz.after(100, self._bombear)
        self._id_sondeo = self.raiz.after(300, self._sondear)
        self._id_vigia = self.raiz.after(PRIMERA_MIRADA_S * 1000, self._vigilar_bases)

    def cerrar(self) -> None:
        """Cancela lo que quedó programado antes de destruir la ventana (si no, Tk intenta correr
        esos callbacks sobre una ventana que ya no existe)."""
        for ident in (self._id_bombear, self._id_sondeo, self._id_vigia, self._id_web):
            if ident:
                try:
                    self.raiz.after_cancel(ident)
                except Exception:  # noqa: BLE001
                    pass
        self.raiz.destroy()

    # -- hilos ----------------------------------------------------------------
    def _log(self, texto: str) -> None:
        self.cola.put(("log", texto))

    def _confirmar_desde_hilo(self, mensaje: str) -> bool:
        resultado, listo = [False], threading.Event()
        self.cola.put(("confirmar", mensaje, resultado, listo))
        listo.wait()
        return resultado[0]

    def _bombear(self) -> None:
        from tkinter import messagebox
        try:
            while True:
                item = self.cola.get_nowait()
                if item[0] == "log":
                    for caja in (self.txt, self.txt_base, self.txt_precios):    # el mismo log se ve en las tres
                        caja.configure(state="normal")
                        caja.insert("end", item[1] + "\n")
                        caja.see("end")
                        caja.configure(state="disabled")
                elif item[0] == "base":
                    self._pintar_info_base(item[1], item[2])
                elif item[0] == "tambo_nuevo":
                    self._fila_base(item[1])        # si ya tenía fila, la reemplaza: puede haber cambiado de base
                    self._refrescar_bases([item[1]["id"]])
                    self._web["mirado"] = 0.0       # esa carpeta ya no está libre
                elif item[0] == "vigia_texto":
                    self._texto_automatica(item[1], item[2])
                elif item[0] == "vigia_restaurar":
                    self._restaurar_sola(item[1], item[2])
                elif item[0] == "vigia_fin":
                    self._mirando = False
                elif item[0] == "precios":
                    self._pintar_info_precios(item[1])
                elif item[0] == "confirmar":
                    item[2][0] = messagebox.askyesno("Confirmar", item[1], parent=self.raiz)
                    item[3].set()
                elif item[0] == "estado":
                    self._pintar_estado(item[1])
                elif item[0] == "fin":
                    self.ocupado = False
                    self._botones(True)
                    self._sondear(forzar=True)
        except queue.Empty:
            pass
        self._id_bombear = self.raiz.after(100, self._bombear)

    def _botones(self, habilitar: bool) -> None:
        for b in self.botones_accion:
            b.configure(state="normal" if habilitar else "disabled")

    def correr(self, titulo: str, fn: Callable[[], object]) -> None:
        if self.ocupado:
            return
        self.ocupado = True
        self._botones(False)
        self._log(f"\n=== {titulo} ({time.strftime('%H:%M:%S')}) ===")

        def trabajo():
            try:
                fn()
            except ErrorPanel as e:
                self._log(f"ERROR: {e}")
            except Exception:  # noqa: BLE001
                self._log("ERROR inesperado:\n" + traceback.format_exc())
            finally:
                self.cola.put(("fin",))
        threading.Thread(target=trabajo, daemon=True).start()

    def _sondear(self, forzar: bool = False) -> None:
        def trabajo():
            try:
                self.cola.put(("estado", self.d.estado()))
            except Exception as e:  # noqa: BLE001
                self.cola.put(("estado", {"error": str(e)}))
        if not self.ocupado or forzar:
            threading.Thread(target=trabajo, daemon=True).start()
        if not forzar:
            self._id_sondeo = self.raiz.after(10000, self._sondear)

    # -- armado -------------------------------------------------------------------
    def _armar(self) -> None:
        tk, ttk = self.tk, self.ttk
        self.aviso_admin = tk.Label(self.raiz, text="", fg="white", bg="#b03a2e", anchor="w", justify="left",
                                    padx=10, pady=4, wraplength=940)
        self.aviso_admin.pack(fill="x")
        self.cuaderno = ttk.Notebook(self.raiz)
        self.cuaderno.pack(fill="both", expand=True, padx=8, pady=8)
        self._armar_variables(ttk.Frame(self.cuaderno))
        self._armar_servidor(ttk.Frame(self.cuaderno))
        self._armar_base_datos(ttk.Frame(self.cuaderno))
        self._armar_precios(ttk.Frame(self.cuaderno))
        self._armar_versiones(ttk.Frame(self.cuaderno))

    def _armar_variables(self, marco) -> None:
        tk, ttk = self.tk, self.ttk
        self.cuaderno.add(marco, text="  Variables de entorno  ")
        barra = ttk.Frame(marco)
        barra.pack(fill="x", padx=8, pady=(8, 4))
        ttk.Button(barra, text="Editar…", command=self._editar_sel).pack(side="left")
        ttk.Button(barra, text="Agregar…", command=lambda: self._dialogo_variable(None)).pack(side="left", padx=6)
        ttk.Button(barra, text="Borrar…", command=self._borrar_sel).pack(side="left")
        ttk.Button(barra, text="Refrescar", command=self._refrescar_variables).pack(side="left", padx=6)
        self.var_mostrar = tk.BooleanVar(value=False)
        ttk.Checkbutton(barra, text="Mostrar secretos", variable=self.var_mostrar,
                        command=self._alternar_secretos).pack(side="right")

        cols = ("variable", "valor", "alcance", "grupo")
        self.tabla = ttk.Treeview(marco, columns=cols, show="headings", selectmode="browse")
        for c, t, a in (("variable", "Variable", 230), ("valor", "Valor", 290),
                        ("alcance", "Dónde está", 135), ("grupo", "Grupo", 190)):
            self.tabla.heading(c, text=t)
            self.tabla.column(c, width=a, anchor="w")
        self.tabla.tag_configure("conflicto", background="#fdebd0")
        self.tabla.tag_configure("vacia", foreground="#8a8a8a")
        self.tabla.pack(fill="both", expand=True, padx=8, pady=4)
        self.tabla.bind("<Double-1>", lambda e: self._editar_sel())
        self.lbl_ayuda = ttk.Label(marco, text="Doble clic para editar. Naranja = la variable está en Usuario y en "
                                   "Equipo con valores distintos (gana la de Usuario).", wraplength=900)
        self.lbl_ayuda.pack(fill="x", padx=8)
        self.marco_reinicio = tk.Frame(marco, bg="#fcf3cf")
        tk.Label(self.marco_reinicio, bg="#fcf3cf", anchor="w", padx=8,
                 text="Cambiaste variables. LactIA, si ya estaba corriendo, sigue con las anteriores hasta reiniciarla."
                 ).pack(side="left", pady=6)
        ttk.Button(self.marco_reinicio, text="Reiniciar LactIA ahora",
                   command=lambda: self.correr("Reiniciar LactIA", self.d.reiniciar_lactia)).pack(side="right", padx=8)

    def _armar_servidor(self, marco) -> None:
        tk, ttk = self.tk, self.ttk
        self.cuaderno.add(marco, text="  Servidor  ")
        self.botones_accion = []
        self.est = {}
        for clave, titulo, ini, par, rei in (
                ("lactia", "LactIA (servidor web)", self.d.iniciar_lactia, self.d.parar_lactia, self.d.reiniciar_lactia),
                ("iot", "Poller del gateway IoT", self.d.iniciar_iot, self.d.parar_iot, self.d.reiniciar_iot),
                ("cloudflared", "Cloudflare (acceso desde internet)", self.d.iniciar_cloudflared,
                 self.d.parar_cloudflared, self.d.reiniciar_cloudflared)):
            caja = ttk.LabelFrame(marco, text=titulo)
            caja.pack(fill="x", padx=8, pady=5)
            punto = tk.Label(caja, text="●", font=("Segoe UI", 16), fg="#999999")
            punto.pack(side="left", padx=(10, 6), pady=6)
            texto = ttk.Label(caja, text="consultando…")
            texto.pack(side="left", fill="x", expand=True)
            for etiqueta, fn in (("Reiniciar", rei), ("Parar", par), ("Iniciar", ini)):
                b = ttk.Button(caja, text=etiqueta,
                               command=lambda f=fn, t=f"{etiqueta} {titulo}": self.correr(t, f))
                b.pack(side="right", padx=4, pady=6)
                self.botones_accion.append(b)
            self.est[clave] = (punto, texto)
        pie = ttk.Frame(marco)
        pie.pack(fill="x", padx=8, pady=6)
        b = ttk.Button(pie, text="Actualizar LactIA (git + reiniciar)",
                       command=lambda: self.correr("Actualizar LactIA", self.d.actualizar))
        b.pack(side="left")
        self.botones_accion.append(b)
        b2 = ttk.Button(pie, text="Verificar acceso público",
                        command=lambda: self.correr("Verificar acceso público", self.d.verificar_publico))
        b2.pack(side="left", padx=6)
        self.botones_accion.append(b2)
        ttk.Button(pie, text="Ajustes…", command=self._dialogo_ajustes).pack(side="right")
        ttk.Button(pie, text="Limpiar log", command=self._limpiar_log).pack(side="right", padx=6)
        from tkinter import scrolledtext
        self.txt = scrolledtext.ScrolledText(marco, height=14, state="disabled", font=("Consolas", 9),
                                             background="#111820", foreground="#d6e2f0", insertbackground="#d6e2f0")
        self.txt.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _limpiar_log(self) -> None:
        for caja in (self.txt, self.txt_base, self.txt_precios):
            caja.configure(state="normal")
            caja.delete("1.0", "end")
            caja.configure(state="disabled")

    # -- base de datos ---------------------------------------------------------------
    def _armar_base_datos(self, marco) -> None:
        tk, ttk = self.tk, self.ttk
        self.cuaderno.add(marco, text="  Base de datos  ")
        self.filas_base = {}
        self.var_solo_ver = tk.BooleanVar(value=False)
        barra = ttk.Frame(marco)
        barra.pack(fill="x", padx=8, pady=(8, 2))
        ttk.Checkbutton(barra, text="Solo ver (no cambia nada)", variable=self.var_solo_ver).pack(side="left")
        ttk.Button(barra, text="Buscar backups", command=self._refrescar_bases).pack(side="left", padx=10)
        self.b_nuevo = ttk.Button(barra, text="Nuevo tambo…", command=self._dialogo_nuevo_tambo)
        self.b_nuevo.pack(side="left")
        self.botones_accion.append(self.b_nuevo)
        b_borrar = ttk.Button(barra, text="Borrar anteriores…", command=self._borrar_anteriores)
        b_borrar.pack(side="left", padx=10)
        self.botones_accion.append(b_borrar)
        ttk.Button(barra, text="Limpiar log", command=self._limpiar_log).pack(side="right")
        ttk.Label(marco, wraplength=900, foreground="#666666", text=(
            "Elegí la carpeta donde están los backups de cada tambo. «Actualizar base» restaura el más nuevo: para LactIA, "
            "restaura y la vuelve a iniciar sola. Queda solo la base operativa: las anteriores se borran. "
            "Con «Actualizar sola» el panel hace eso mismo, sin preguntar, cuando llega un backup nuevo (tiene que quedar "
            "abierto). «Dar acceso» solo vuelve a darle lectura a delpro_lectura.")).pack(fill="x", padx=8, pady=(0, 4))
        try:
            tambos = tambos_del_servidor()
        except Exception as e:  # noqa: BLE001
            tambos = []
            ttk.Label(marco, text=f"No pude leer la lista de tambos: {e}").pack(padx=8, anchor="w")
        self.aj.setdefault("carpetas_bases", {})
        self.marco_filas = ttk.Frame(marco)
        self.marco_filas.pack(fill="x")
        for t in tambos:
            self._fila_base(t)
        if not tambos:
            ttk.Label(marco, text="No hay tambos cuya base esté en este servidor.").pack(padx=8, pady=6, anchor="w")
        from tkinter import scrolledtext
        self.txt_base = scrolledtext.ScrolledText(marco, height=12, state="disabled", font=("Consolas", 9),
                                                  background="#111820", foreground="#d6e2f0",
                                                  insertbackground="#d6e2f0")
        self.txt_base.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self._refrescar_bases()

    def _fila_base(self, t: dict) -> None:
        """El recuadro de un tambo en la pestaña Base de datos."""
        tk, ttk = self.tk, self.ttk
        vieja = self.filas_base.pop(t["id"], None)
        if vieja:
            self.botones_accion = [b for b in self.botones_accion if b not in (vieja["actualizar"], vieja["acceso"])]
            vieja["caja"].destroy()
            self.vigia.olvidar(t["id"])
        caja = ttk.LabelFrame(self.marco_filas, text=f"{t['nombre']} · base [{t['base']}]")
        caja.pack(fill="x", padx=8, pady=4)
        caja.columnconfigure(0, weight=1)
        var = tk.StringVar(value=self.aj["carpetas_bases"].get(t["id"], ""))
        ttk.Entry(caja, textvariable=var, state="readonly").grid(row=0, column=0, sticky="we", padx=(8, 4), pady=(6, 2))
        ttk.Button(caja, text="Examinar…",
                   command=lambda i=t["id"]: self._elegir_carpeta_base(i)).grid(row=0, column=1, padx=(0, 8), pady=(6, 2))
        info = ttk.Label(caja, text="consultando…")
        info.grid(row=1, column=0, columnspan=2, sticky="w", padx=8)
        botones = ttk.Frame(caja)
        botones.grid(row=2, column=0, columnspan=2, sticky="we", padx=8, pady=(2, 6))
        var_auto = tk.BooleanVar(value=self.vigia.activo(t["id"]))
        ttk.Checkbutton(botones, text="Actualizar sola cuando llegue un backup nuevo", variable=var_auto,
                        command=lambda i=t["id"]: self._cambiar_automatica(i)).pack(side="left")
        auto = ttk.Label(caja, text="Automática: encendida; mira la carpeta cada minuto.", foreground="#1f5f99",
                         wraplength=900)
        auto.grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        if not var_auto.get():
            auto.grid_remove()
        b_acceso = ttk.Button(botones, text="Dar acceso a delpro_lectura",
                              command=lambda i=t["id"]: self._dar_acceso(i))
        b_acceso.pack(side="right", padx=(6, 0))
        b_act = ttk.Button(botones, text="Actualizar base", command=lambda i=t["id"]: self._actualizar_base(i))
        b_act.pack(side="right")
        self.botones_accion += [b_act, b_acceso]
        self.filas_base[t["id"]] = {"var": var, "info": info, "actualizar": b_act, "acceso": b_acceso,
                                    "caja": caja, "base": t["base"], "var_auto": var_auto, "auto": auto, "info_actual": {}}

    def _borrar_anteriores(self) -> None:
        bases, solo_ver = [f["base"] for f in self.filas_base.values()], self.var_solo_ver.get()
        self.correr("Borrar bases anteriores" + (" (solo ver)" if solo_ver else ""),
                    lambda: self.d.limpiar_anteriores(bases, solo_ver=solo_ver))

    # -- «Nuevo tambo…» ----------------------------------------------------------------
    def _dialogo_nuevo_tambo(self) -> dict:
        """El formulario de alta. Devuelve sus piezas (lo usan las pruebas)."""
        import alta_tambo
        from tkinter import filedialog, messagebox
        tk, ttk = self.tk, self.ttk
        v = tk.Toplevel(self.raiz)
        v.title("Nuevo tambo")
        v.transient(self.raiz)
        v.resizable(False, False)
        marco = ttk.Frame(v, padding=12)
        marco.pack(fill="both", expand=True)
        carpeta, nombre, base = tk.StringVar(v), tk.StringVar(v), tk.StringVar(v)
        sala, rebanos, clave = tk.StringVar(v), tk.StringVar(v), tk.StringVar(v)
        automatica = tk.BooleanVar(v, value=True)

        def fila(n, texto, control):
            ttk.Label(marco, text=texto).grid(row=n, column=0, sticky="w", padx=(0, 8), pady=3)
            control.grid(row=n, column=1, sticky="we", pady=3)
            return control

        def poner_carpeta(ruta):
            carpeta.set(os.path.normpath(ruta))
            nombre.set(alta_tambo.nombre_de_carpeta(ruta))
            sala.set(alta_tambo.sala_del_backup(ruta) or "")

        def examinar():
            ruta = filedialog.askdirectory(parent=v, title="Carpeta con los backups del tambo nuevo")
            if ruta:
                poner_carpeta(ruta)

        nombre.trace_add("write",
                         lambda *_: base.set(alta_tambo.base_para(nombre.get()) if nombre.get().strip() else ""))
        fila(0, "Carpeta de sus backups", ttk.Entry(marco, textvariable=carpeta, state="readonly", width=52))
        ttk.Button(marco, text="Examinar…", command=examinar).grid(row=0, column=2, padx=(6, 0))
        fila(1, "Nombre del tambo", ttk.Entry(marco, textvariable=nombre))
        fila(2, "Base de datos", ttk.Entry(marco, textvariable=base, state="readonly"))
        fila(3, "Tipo de sala", ttk.Combobox(marco, textvariable=sala, values=("convencional", "rotativa"),
                                             state="readonly"))
        fila(4, "Rebaño (vacío = el de la base)", ttk.Entry(marco, textvariable=rebanos))
        entrada = fila(5, "Contraseña de delpro_lectura", ttk.Entry(marco, textvariable=clave, show="•"))
        ttk.Label(marco, text="Dejala vacía para usar la que LactIA ya tiene.", foreground="#666666").grid(
            row=6, column=1, sticky="w")
        ttk.Checkbutton(marco, text="Actualizar sola cuando llegue un backup nuevo", variable=automatica).grid(
            row=7, column=1, sticky="w", pady=(8, 0))

        def crear():
            if self.ocupado:
                messagebox.showinfo("Nuevo tambo", "Esperá a que termine lo que se está haciendo.", parent=v)
                return
            solo_ver = self.var_solo_ver.get()
            datos = {"nombre": nombre.get(), "carpeta": carpeta.get(), "sala": sala.get(), "rebanos": rebanos.get(),
                     "clave": clave.get(), "automatica": automatica.get()}
            try:
                alta = alta_tambo.revisar(datos["nombre"], datos["carpeta"], self.aj.get("carpetas_bases") or {})
            except ValueError as e:
                messagebox.showerror("Nuevo tambo", str(e), parent=v)
                return
            if alta["existente"]:
                if not messagebox.askyesno("Nuevo tambo", alta_tambo.aviso_existente(alta["id"], alta["base"])
                                           + "\n\n¿Seguir?", parent=v):
                    return
                datos["completar"] = True
            v.destroy()

            def trabajo():
                nuevo = self.d.nuevo_tambo(datos, solo_ver=solo_ver)
                if nuevo and not solo_ver:
                    self.cola.put(("tambo_nuevo", nuevo))
            self.correr(f"Nuevo tambo «{datos['nombre']}»" + (" (solo ver)" if solo_ver else ""), trabajo)

        botones = ttk.Frame(marco)
        botones.grid(row=8, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(botones, text="Cancelar", command=v.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(botones, text="Crear tambo", command=crear).pack(side="right")
        return {"ventana": v, "poner_carpeta": poner_carpeta, "nombre": nombre, "base": base, "sala": sala,
                "entrada_clave": entrada}

    # -- altas pedidas desde la web ------------------------------------------------------
    def atender_web(self) -> None:
        """Cada pocos segundos: le dice a la web que el panel está abierto y toma el alta que haya pedido. La arranca
        `main`, no el constructor: una ventana de prueba no tiene que hacerse pasar por el panel del servidor."""
        import alta_web
        self._id_web = self.raiz.after(ATENDER_WEB_MS, self.atender_web)
        solo_ver = self.var_solo_ver.get()
        try:
            alta_web.publicar_panel({"admin": es_admin(), "solo_ver": solo_ver, "carpetas": self._web["carpetas"],
                                     "mirando": not self._web["completo"]}, self.d.carpeta_logs)
            pedido = None if self.ocupado or solo_ver else alta_web.tomar_pedido(self.d.carpeta_logs)
        except OSError:
            return                              # el archivo ocupado un instante: la próxima vuelta
        if pedido:
            def trabajo():
                nuevo = self.d.alta_de_la_web(pedido)
                if nuevo:
                    self.cola.put(("tambo_nuevo", nuevo))
            self.correr(f"Nuevo tambo «{pedido['datos'].get('nombre')}», pedido desde la web por {pedido.get('por')}", trabajo)
        elif not self._web["mirando"] and time.time() - self._web["mirado"] > INTERVALO_VIGIA_S:
            self._web.update(mirando=True, mirado=time.time())
            threading.Thread(target=self._mirar_carpetas_libres, daemon=True).start()

    def _mirar_carpetas_libres(self) -> None:
        import alta_web
        try:
            self._web["carpetas"] = alta_web.carpetas_libres(dict(self.aj.get("carpetas_bases") or {}),
                                                             self._web["memoria"])
            self._web["completo"] = True
        except Exception as e:  # noqa: BLE001 - Drive caído: se vuelve a mirar en un minuto
            self._log(f"AVISO: no pude mirar las carpetas de backups sin tambo: {e}")
        finally:
            self._web["mirando"] = False

    def _elegir_carpeta_base(self, tambo_id: str) -> None:
        from tkinter import filedialog
        actual = self.aj.get("carpetas_bases", {}).get(tambo_id) or CARPETA
        ruta = filedialog.askdirectory(parent=self.raiz, initialdir=actual,
                                       title="Carpeta con los backups de este tambo")
        if not ruta:
            return
        ruta = os.path.normpath(ruta)
        problema = problema_de_carpeta(ruta, tambo_id, self.aj.get("carpetas_bases", {}))
        if problema:
            from tkinter import messagebox
            messagebox.showerror("Esa carpeta no sirve", problema, parent=self.raiz)
            return
        anterior = self.aj.get("carpetas_bases", {}).get(tambo_id, "")
        self.aj.setdefault("carpetas_bases", {})[tambo_id] = ruta
        self.filas_base[tambo_id]["var"].set(ruta)
        if self.vigia.activo(tambo_id) and os.path.normcase(os.path.normpath(anterior or ".")) != os.path.normcase(ruta):
            # En otra carpeta puede haber una copia MÁS VIEJA que la que está puesta, y ahí figuraría como nueva.
            self._poner_automatica(tambo_id, False)
            self._log(f"Cambió la carpeta de «{tambo_id}»: «Actualizar sola» quedó apagada. Volvé a tildarla si querés.")
        guardar_ajustes(self.aj)
        self._refrescar_bases()

    # -- «Actualizar sola» ------------------------------------------------------------
    def _poner_automatica(self, tambo_id: str, encendida: bool) -> None:
        """Enciende o apaga sin guardar el archivo. Con un diccionario nuevo: el de los ajustes puede ser el de fábrica."""
        otros = {k: v for k, v in (self.aj.get("bases_automaticas") or {}).items() if k != tambo_id}
        self.aj["bases_automaticas"] = {**otros, tambo_id: True} if encendida else otros
        self.vigia.olvidar(tambo_id)
        fila = self.filas_base[tambo_id]
        fila["var_auto"].set(encendida)
        if encendida:
            fila["auto"].configure(text="Automática: encendida; mira la carpeta cada minuto.")
            fila["auto"].grid()
        else:
            fila["auto"].grid_remove()

    def _cambiar_automatica(self, tambo_id: str) -> None:
        from tkinter import messagebox
        fila = self.filas_base[tambo_id]
        encendida = fila["var_auto"].get()
        if encendida:
            if not (self.aj.get("carpetas_bases") or {}).get(tambo_id):
                messagebox.showerror("Actualizar sola", "Primero elegí la carpeta de los backups de este tambo "
                                     "(botón «Examinar…»).", parent=self.raiz)
                fila["var_auto"].set(False)
                return
            base, info = fila["base"], fila.get("info_actual") or {}
            aviso = (f"El panel va a restaurar SOLO, sin preguntar, cada backup nuevo que llegue a la carpeta como la "
                     f"base [{base}].\n\n"
                     "• LactIA se para mientras restaura (varios minutos) y se vuelve a iniciar sola.\n"
                     f"• Al terminar bien borra la base anterior y las [{base}_ANT_<fecha>] viejas: queda solo la nueva. Si no "
                     "hay lugar, no restaura.\n"
                     "• Tampoco restaura si la base que está puesta tiene ordeños posteriores a la copia.\n"
                     "• Solo funciona mientras este panel esté abierto como Administrador.")
            if info.get("estado") == "nuevo":
                aviso += (f"\n\nYa hay un backup sin restaurar, del {_fecha_con_dia(info['backupdate'])}: se va a "
                          "restaurar en unos minutos.")
            if not es_admin():
                aviso += "\n\nOJO: ahora NO está abierto como Administrador: cerralo y abrilo con iniciar_panel.bat."
            if not messagebox.askyesno("Actualizar sola", aviso + "\n\n¿Encender?", parent=self.raiz):
                fila["var_auto"].set(False)
                return
        self._poner_automatica(tambo_id, encendida)
        guardar_ajustes(self.aj)
        self._log(f"«Actualizar sola» de «{tambo_id}»: " + ("encendida." if encendida else "apagada."))

    def _texto_automatica(self, tambo_id: str, texto: str) -> None:
        fila = self.filas_base.get(tambo_id)
        if fila and texto and self.vigia.activo(tambo_id):
            fila["auto"].configure(text=texto)

    def _vigilar_bases(self) -> None:
        """Cada minuto: si algún tambo tiene «Actualizar sola», mira su carpeta (en un hilo: es un Drive)."""
        if self._id_vigia:
            self.raiz.after_cancel(self._id_vigia)
        self._id_vigia = self.raiz.after(INTERVALO_VIGIA_S * 1000, self._vigilar_bases)
        ids = [tid for tid in self.filas_base if self.vigia.activo(tid)]
        if not ids:
            return
        if self.var_solo_ver.get():
            for tid in ids:
                self._texto_automatica(tid, "Automática: en pausa mientras «Solo ver» esté tildado.")
            return
        if self.ocupado or self._mirando:
            return
        self._mirando = True
        threading.Thread(target=self._mirar_bases, args=(ids,), daemon=True).start()

    def _mirar_bases(self, ids: list[str]) -> None:
        try:
            for tid in ids:
                try:
                    decision = self.vigia.revisar(tid)
                except Exception as e:  # noqa: BLE001 - el vigía no puede morirse callado
                    self.d.anotar_automatico(f"Automática («{tid}»): no pude revisar: {e}")
                    continue
                self.cola.put(("vigia_texto", tid, self.vigia.texto(tid)))
                if decision["accion"] == "restaurar":
                    self.cola.put(("vigia_restaurar", tid, decision["firma"]))
                    break                       # de a una: las demás quedan para la próxima vuelta
        finally:
            self.cola.put(("vigia_fin",))

    def _restaurar_sola(self, tambo_id: str, firma: str) -> None:
        fila = self.filas_base.get(tambo_id)
        if not fila or self.ocupado or self.var_solo_ver.get() or not self.vigia.activo(tambo_id):
            return                              # la próxima vuelta vuelve a decidir
        base = fila["base"]

        def trabajo():
            motivo = "fallo"                    # si revienta, queda anotado así y no se reintenta solo
            try:
                motivo = self.d.actualizar_base_con_motivo(tambo_id, base, automatico=True, firma_esperada=firma)[1]
            finally:
                self.vigia.registrar_resultado(tambo_id, firma, motivo)
                self.cola.put(("vigia_texto", tambo_id, self.vigia.texto(tambo_id)))
                self._refrescar_bases([tambo_id], en_hilo=False)
        self.correr(f"Actualización automática de [{base}] (llegó un backup nuevo)", trabajo)

    def _actualizar_base(self, tambo_id: str) -> None:
        base, solo_ver = self.filas_base[tambo_id]["base"], self.var_solo_ver.get()

        def trabajo():
            try:
                if self.d.actualizar_base(tambo_id, base, solo_ver=solo_ver) and not solo_ver:
                    self.vigia.olvidar(tambo_id)        # lo hecho a mano puede haber resuelto lo que había fallado
            finally:
                self._refrescar_bases([tambo_id], en_hilo=False)
        self.correr(f"Actualizar base [{base}]" + (" (solo ver)" if solo_ver else ""), trabajo)

    def _dar_acceso(self, tambo_id: str) -> None:
        base = self.filas_base[tambo_id]["base"]
        self.correr(f"Dar acceso a delpro_lectura en [{base}]", lambda: self.d.dar_acceso_lectura(base))

    def _refrescar_bases(self, ids: list[str] | None = None, en_hilo: bool = True) -> None:
        """Lee qué hay en cada carpeta (en un hilo: mirar un .zip grande no tiene que trabar la ventana)."""
        ids = list(self.filas_base) if ids is None else ids

        def trabajo():
            for tid in ids:
                try:
                    info = self.d.info_base(tid)
                except Exception as e:  # noqa: BLE001
                    info = {"estado": "error", "error": str(e)}
                self.cola.put(("base", tid, info))
        if en_hilo:
            threading.Thread(target=trabajo, daemon=True).start()
        else:
            trabajo()

    def _pintar_info_base(self, tambo_id: str, info: dict) -> None:
        fila = self.filas_base.get(tambo_id)
        if not fila:
            return
        fila["info_actual"] = info
        estado = info.get("estado")
        if estado == "sin_carpeta":
            texto = "sin carpeta: elegila con «Examinar…»"
        elif estado == "carpeta_inexistente":
            texto = "la carpeta no existe"
        elif estado == "error":
            texto = f"no pude leer la carpeta: {info.get('error', '')}"
        elif estado == "sin_backup":
            texto = "sin backup completo en la carpeta"
            if info.get("saltados"):
                texto += f" (se saltó: {'; '.join(info['saltados'])})"
        else:
            texto = f"backup más nuevo: {info['backupdate']:%d/%m %H:%M} ({info['nombre']})"
            if estado == "al_dia":
                texto += " · ya restaurado"
            elif info.get("restaurado"):
                texto += f" · restaurado: {datetime.datetime.fromisoformat(info['restaurado']):%d/%m}"
            else:
                texto += " · todavía sin restaurar"
        fila["info"].configure(text=texto)

    # -- precios -----------------------------------------------------------------------
    def _armar_precios(self, marco) -> None:
        tk, ttk = self.tk, self.ttk
        self.cuaderno.add(marco, text="  Precios  ")
        self.var_solo_ver_precios = tk.BooleanVar(value=False)
        barra = ttk.Frame(marco)
        barra.pack(fill="x", padx=8, pady=(8, 2))
        ttk.Checkbutton(barra, text="Solo ver (no cambia nada)", variable=self.var_solo_ver_precios).pack(side="left")
        ttk.Button(barra, text="Limpiar log", command=self._limpiar_log).pack(side="right")
        ttk.Label(marco, wraplength=900, foreground="#666666", text=(
            "La planilla de precios (Precios_alimentos.xlsx) no viaja con «Actualizar»: es de cada instalación. Elegí acá "
            "la planilla nueva (por ejemplo la de la PC de desarrollo, por Drive o por el disco compartido del RDP) y "
            "«Actualizar planilla» la deja como la que usa LactIA. La anterior NO se borra (queda en "
            "precios_anteriores) y LactIA se reinicia sola para tomar los precios.")).pack(fill="x", padx=8, pady=(0, 4))
        origen = ttk.LabelFrame(marco, text="Planilla nueva")
        origen.pack(fill="x", padx=8, pady=4)
        origen.columnconfigure(0, weight=1)
        self.var_origen_precios = tk.StringVar(value=self.aj.get("origen_precios", ""))
        ttk.Entry(origen, textvariable=self.var_origen_precios, state="readonly").grid(
            row=0, column=0, sticky="we", padx=(8, 4), pady=8)
        ttk.Button(origen, text="Examinar…", command=self._elegir_origen_precios).grid(row=0, column=1, padx=(0, 8))
        actual = ttk.LabelFrame(marco, text="La que usa LactIA ahora")
        actual.pack(fill="x", padx=8, pady=4)
        self.lbl_precios_actual = ttk.Label(actual, text="consultando…", wraplength=880, justify="left")
        self.lbl_precios_actual.pack(fill="x", padx=8, pady=8)
        botones = ttk.Frame(marco)
        botones.pack(fill="x", padx=8, pady=2)
        self.btn_actualizar_precios = ttk.Button(botones, text="Actualizar planilla", command=self._actualizar_precios)
        self.btn_actualizar_precios.pack(side="right")
        self.botones_accion.append(self.btn_actualizar_precios)
        from tkinter import scrolledtext
        self.txt_precios = scrolledtext.ScrolledText(marco, height=12, state="disabled", font=("Consolas", 9),
                                                     background="#111820", foreground="#d6e2f0",
                                                     insertbackground="#d6e2f0")
        self.txt_precios.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self._refrescar_precios()

    def _elegir_origen_precios(self) -> None:
        from tkinter import filedialog
        actual = self.aj.get("origen_precios") or ""
        ruta = filedialog.askopenfilename(
            parent=self.raiz, title="Planilla de precios nueva",
            initialdir=os.path.dirname(actual) if actual else CARPETA,
            filetypes=[("Planilla de Excel", "*.xlsx *.xlsm"), ("Todos los archivos", "*.*")])
        if not ruta:
            return
        ruta = os.path.normpath(ruta)
        self.aj["origen_precios"] = ruta
        self.var_origen_precios.set(ruta)
        guardar_ajustes(self.aj)

    def _actualizar_precios(self) -> None:
        origen, solo_ver = self.aj.get("origen_precios", ""), self.var_solo_ver_precios.get()

        def trabajo():
            try:
                self.d.actualizar_precios(origen, solo_ver=solo_ver)
            finally:
                self._refrescar_precios(en_hilo=False)
        self.correr("Actualizar planilla de precios" + (" (solo ver)" if solo_ver else ""), trabajo)

    def _refrescar_precios(self, en_hilo: bool = True) -> None:
        def trabajo():
            try:
                info = self.d.info_precios()
            except Exception as e:  # noqa: BLE001
                info = {"error": str(e), "existe": False, "destino": ""}
            self.cola.put(("precios", info))
        if en_hilo:
            threading.Thread(target=trabajo, daemon=True).start()
        else:
            trabajo()

    def _pintar_info_precios(self, info: dict) -> None:
        if not info.get("existe"):
            texto = f"no hay planilla en {info.get('destino', '')}" if info.get("destino") else \
                f"no pude consultar: {info.get('error', '')}"
        elif info.get("error"):
            texto = f"{info['destino']}\nno se puede leer: {info['error']}"
        else:
            texto = (f"{info['destino']}\n{_insumos(info['insumos'])} ({info['estimados']} con precio estimado) · "
                     f"modificada el {info['modificado']:%d/%m/%Y %H:%M}")
        self.lbl_precios_actual.configure(text=texto)

    # -- versiones -------------------------------------------------------------------
    def _armar_versiones(self, marco) -> None:
        tk, ttk = self.tk, self.ttk
        self.cuaderno.add(marco, text="  Versiones  ")
        self.lbl_version = ttk.Label(marco, font=("Segoe UI", 11, "bold"))
        self.lbl_version.pack(fill="x", padx=8, pady=(10, 2))
        ttk.Label(marco, wraplength=900, foreground="#666666", text=(
            "Cada actualización de este servidor, anotada cuando LactIA arranca con la versión nueva. Las de «Historial de git» son "
            "anteriores a este registro: la hora es la de la bajada de los archivos.")).pack(fill="x", padx=8, pady=(0, 6))
        tabla = ttk.Frame(marco)
        tabla.pack(fill="both", expand=True, padx=8)
        columnas = (("momento", "Día y hora", 170), ("version", "Versión", 80), ("antes", "Antes", 80),
                    ("commit", "Commit", 90), ("origen", "De dónde sale", 160))
        self.tabla_versiones = ttk.Treeview(tabla, columns=[c[0] for c in columnas], show="headings", height=9, selectmode="browse")
        for clave, titulo, ancho in columnas:
            self.tabla_versiones.heading(clave, text=titulo, anchor="w")
            self.tabla_versiones.column(clave, width=ancho, anchor="w")
        barra = ttk.Scrollbar(tabla, command=self.tabla_versiones.yview)
        self.tabla_versiones.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.tabla_versiones.pack(side="left", fill="both", expand=True)
        self.tabla_versiones.bind("<<TreeviewSelect>>", self._mostrar_novedades)
        from tkinter import scrolledtext
        self.txt_versiones = scrolledtext.ScrolledText(marco, height=11, state="disabled", wrap="word", font=("Segoe UI", 10))
        self.txt_versiones.pack(fill="both", expand=True, padx=8, pady=8)
        self._versiones_vistas = None
        self._pintar_versiones()

    def _pintar_versiones(self) -> None:
        """Se llama con cada mirada al estado: solo vuelve a dibujar si algo cambió."""
        filas, disco = versiones.registro(self.d.carpeta), self.d.version_en_disco()
        if (filas, disco) == self._versiones_vistas:
            return
        self._versiones_vistas = (filas, disco)
        if not filas:
            texto = f"Versión {disco[0]} en la carpeta. El registro empieza cuando LactIA arranque con esta versión."
        elif self.d.version_corriendo() == disco:
            texto = f"Versión {disco[0]}, desde el {_momento_legible(filas[-1]['momento'])}"
        else:
            texto = (f"El último arranque fue con la {filas[-1]['version']} ({filas[-1].get('commit') or 'sin commit'}) y en la carpeta "
                     f"está la {disco[0]} ({disco[1] or 'sin commit'}): falta reiniciar LactIA.")
        self.lbl_version.configure(text=texto)
        self.tabla_versiones.delete(*self.tabla_versiones.get_children())
        for i in reversed(range(len(filas))):
            f = filas[i]
            self.tabla_versiones.insert("", "end", iid=str(i), values=(
                _momento_legible(f["momento"]), f["version"],
                filas[i - 1]["version"] if i else "", f.get("commit", ""),
                "Historial de git" if f.get("origen") == "git" else "Arranque de LactIA"))
        if filas:
            self.tabla_versiones.selection_set(str(len(filas) - 1))

    def _mostrar_novedades(self, _evento=None) -> None:
        elegida = self.tabla_versiones.selection()
        if not elegida:
            return
        filas, i = self._versiones_vistas[0], int(elegida[0])
        entradas = versiones.novedades(filas[i]["version"], filas[i - 1]["version"] if i else None, self.d.carpeta)
        texto = "\n\n".join(f"Versión {n} ({versiones.fecha_legible(f)})\n" + "\n".join("• " + c for c in cambios)
                            for n, f, cambios in entradas)
        self.txt_versiones.configure(state="normal")
        self.txt_versiones.delete("1.0", "end")
        self.txt_versiones.insert("end", texto or "Esta versión no tiene novedades anotadas.")
        self.txt_versiones.configure(state="disabled")

    # -- estado ----------------------------------------------------------------------
    def _pintar_estado(self, e: dict) -> None:
        self._pintar_versiones()
        if "error" in e:
            self.aviso_admin.configure(text=f"No pude consultar el estado: {e['error']}")
            self.aviso_admin.pack(fill="x", before=self.cuaderno)
            return
        if e.get("admin"):
            self.aviso_admin.pack_forget()
        else:
            self.aviso_admin.configure(
                text="No estás como Administrador: no se pueden guardar variables de Equipo ni cerrar procesos "
                     "de otro usuario. Cerrá el panel y abrilo con «Ejecutar como administrador».")
            self.aviso_admin.pack(fill="x", before=self.cuaderno)

        def hora(p):
            return p.get("inicio", "")[11:16]
        verde, rojo, ambar = "#2e9e5b", "#c0392b", "#d68910"

        lac = e["lactia"]
        if lac["procesos"]:
            pids = ", ".join(str(p["pid"]) for p in lac["procesos"])
            ok = lac["puerto"] and lac["http"] in (200, 302)
            version = self.d.version_corriendo()[0]
            txt = (f"Versión {version} · " if version else "") + f"Corriendo · PID {pids} · desde {hora(lac['procesos'][0])} · " + \
                  (f"responde HTTP {lac['http']}" if ok else "pero NO responde en el puerto (¿arrancando?)")
            self._poner("lactia", verde if ok else ambar, txt)
        elif lac["puerto"]:
            self._poner("lactia", ambar, f"Parado, pero el puerto {self.aj['puerto']} lo usa OTRO programa")
        else:
            self._poner("lactia", rojo, "Parado")

        iot = e["iot"]["procesos"]
        self._poner("iot", verde if iot else rojo,
                    f"Corriendo · PID {', '.join(str(p['pid']) for p in iot)} · desde {hora(iot[0])}" if iot else "Parado")

        cf = e["cloudflared"]
        servicio = cf["servicio"]
        if cf["procesos"]:
            pids = ", ".join(str(p["pid"]) for p in cf["procesos"])
            if servicio.lower() == "running":
                self._poner("cloudflared", verde, f"Corriendo como servicio de Windows · PID {pids}")
            else:
                nota = f" (el servicio de Windows existe pero está {servicio})" if servicio else ""
                self._poner("cloudflared", verde, f"Corriendo como proceso suelto · PID {pids}{nota}")
        else:
            self._poner("cloudflared", rojo, "Parado" + (f" · servicio de Windows: {servicio}" if servicio else ""))

    def _poner(self, clave: str, color: str, texto: str) -> None:
        punto, lbl = self.est[clave]
        punto.configure(fg=color)
        lbl.configure(text=texto)

    # -- variables ----------------------------------------------------------------------
    def _alternar_secretos(self) -> None:
        self.mostrar_secretos = self.var_mostrar.get()
        self._refrescar_variables()

    def _refrescar_variables(self) -> None:
        self.tabla.delete(*self.tabla.get_children())
        for f in self.entorno.lectura(self.aj.get("variables_extra", [])):
            v = f["var"]
            secreta = bool(v and v.secreta)
            valor = f["efectivo"]
            if valor is None:
                mostrado, donde, tags = "— sin definir —", "", ("vacia",)
            else:
                mostrado = "•" * 8 if (secreta and not self.mostrar_secretos) else valor
                donde = "Usuario + Equipo" if f["usuario"] is not None and f["equipo"] is not None else \
                        ("Usuario" if f["usuario"] is not None else "Equipo")
                tags = ("conflicto",) if f["en_conflicto"] else ()
            self.tabla.insert("", "end", iid=f["nombre"], values=(
                f["nombre"], mostrado, donde, v.grupo if v else "Agregadas a mano"), tags=tags)

    def _seleccion(self) -> str | None:
        sel = self.tabla.selection()
        return sel[0] if sel else None

    def _editar_sel(self) -> None:
        nombre = self._seleccion()
        if nombre:
            self._dialogo_variable(nombre)

    def _borrar_sel(self) -> None:
        from tkinter import messagebox
        nombre = self._seleccion()
        if not nombre:
            return
        fila = next((f for f in self.entorno.lectura(self.aj.get("variables_extra", []))
                     if _norm(f["nombre"]) == _norm(nombre)), None)
        if not fila or fila["efectivo"] is None:
            messagebox.showinfo("Borrar", "Esa variable no tiene valor guardado.", parent=self.raiz)
            return
        donde = [a for a in ("usuario", "equipo") if fila[a] is not None]
        if not messagebox.askyesno("Borrar", f"¿Borrar «{nombre}» de {' y '.join(d.capitalize() for d in donde)}?\n\n"
                                   "Se pierde el valor guardado.", parent=self.raiz):
            return
        try:
            for a in donde:
                self.entorno.borrar(nombre, a)
        except ErrorPanel as e:
            messagebox.showerror("No se pudo borrar", str(e), parent=self.raiz)
            return
        self._avisar_cambio(f"Variable {nombre} borrada.")

    def _avisar_cambio(self, texto: str) -> None:
        self._log(texto)
        self._refrescar_variables()
        if not self.cambio_pendiente:
            self.cambio_pendiente = True
            self.marco_reinicio.pack(fill="x", padx=8, pady=6)

    def _dialogo_variable(self, nombre: str | None) -> None:
        from tkinter import messagebox
        tk, ttk = self.tk, self.ttk
        extras = self.aj.get("variables_extra", [])
        fila = next((f for f in self.entorno.lectura(extras) if nombre and _norm(f["nombre"]) == _norm(nombre)), None)
        v = fila["var"] if fila else None
        win = tk.Toplevel(self.raiz)
        win.title("Variable de entorno")
        win.transient(self.raiz)
        win.grab_set()
        win.columnconfigure(1, weight=1)

        ttk.Label(win, text="Nombre").grid(row=0, column=0, sticky="w", padx=10, pady=(10, 2))
        if nombre:
            var_nombre = tk.StringVar(value=nombre)
            ttk.Label(win, text=nombre, font=("Segoe UI", 10, "bold")).grid(row=0, column=1, sticky="w", pady=(10, 2))
        else:
            var_nombre = tk.StringVar()
            combo = ttk.Combobox(win, textvariable=var_nombre, width=40,
                                 values=[x.nombre + ("<TAMBO>" if x.prefijo else "") for x in CATALOGO])
            combo.grid(row=0, column=1, sticky="we", padx=(0, 10), pady=(10, 2))
        if v:
            ttk.Label(win, text=v.ayuda, wraplength=460, foreground="#666666").grid(
                row=1, column=0, columnspan=2, sticky="w", padx=10, pady=2)

        ttk.Label(win, text="Valor").grid(row=2, column=0, sticky="w", padx=10, pady=6)
        secreta = bool(v and v.secreta) or not nombre
        var_valor = tk.StringVar(value=(fila["efectivo"] or "") if fila else "")
        entrada = ttk.Entry(win, textvariable=var_valor, width=52, show="•" if secreta else "")
        entrada.grid(row=2, column=1, sticky="we", padx=(0, 10), pady=6)
        var_ver = tk.BooleanVar(value=False)
        ttk.Checkbutton(win, text="Mostrar", variable=var_ver,
                        command=lambda: entrada.configure(show="" if var_ver.get() else ("•" if secreta else ""))
                        ).grid(row=3, column=1, sticky="w")

        ttk.Label(win, text="Guardar en").grid(row=4, column=0, sticky="w", padx=10, pady=6)
        por_defecto = "usuario" if (fila and fila["usuario"] is not None) else "equipo"
        var_alc = tk.StringVar(value=por_defecto)
        marco_a = ttk.Frame(win)
        marco_a.grid(row=4, column=1, sticky="w")
        ttk.Radiobutton(marco_a, text="Equipo (lo ven todos los usuarios y tareas)", variable=var_alc,
                        value="equipo").pack(anchor="w")
        ttk.Radiobutton(marco_a, text="Usuario (solo este usuario de Windows)", variable=var_alc,
                        value="usuario").pack(anchor="w")
        var_quitar = tk.BooleanVar(value=False)
        chk = ttk.Checkbutton(win, text="Quitar el valor del otro alcance (si no, el de Usuario pisa al de Equipo)",
                              variable=var_quitar)
        otro_con_valor = fila and ((fila["usuario"] is not None) != (fila["equipo"] is not None) or fila["en_conflicto"])
        if otro_con_valor:
            chk.grid(row=5, column=0, columnspan=2, sticky="w", padx=10, pady=4)
            var_quitar.set(True)

        def guardar():
            n = var_nombre.get().strip().replace("<TAMBO>", "")
            valor = var_valor.get()
            try:
                validar_nombre(n)
                validar_valor(valor)
                if valor != valor.strip() and not messagebox.askyesno(
                        "Espacios", "El valor empieza o termina con un espacio. ¿Es a propósito?", parent=win):
                    return
                if valor == "":
                    raise ErrorPanel("El valor está vacío. Para quitar la variable usá «Borrar…».")
                self.entorno.guardar(n, valor, var_alc.get(),
                                     quitar_del_otro=bool(otro_con_valor and var_quitar.get()))
                if not en_catalogo(n) and _norm(n) not in {_norm(x) for x in extras}:
                    self.aj.setdefault("variables_extra", []).append(n)
                    guardar_ajustes(self.aj)
            except ErrorPanel as e:
                messagebox.showerror("No se pudo guardar", str(e), parent=win)
                return
            win.destroy()
            self._avisar_cambio(f"Variable {n} guardada en {var_alc.get().capitalize()}.")

        botones = ttk.Frame(win)
        botones.grid(row=6, column=0, columnspan=2, sticky="e", padx=10, pady=10)
        ttk.Button(botones, text="Cancelar", command=win.destroy).pack(side="right", padx=4)
        ttk.Button(botones, text="Guardar", command=guardar).pack(side="right")
        entrada.focus_set()

    # -- ajustes ---------------------------------------------------------------------------
    def _dialogo_ajustes(self) -> None:
        from tkinter import messagebox
        tk, ttk = self.tk, self.ttk
        win = tk.Toplevel(self.raiz)
        win.title("Ajustes del panel")
        win.transient(self.raiz)
        win.grab_set()
        win.columnconfigure(1, weight=1)
        campos = (("python", "Python (vacío = el del panel)"), ("puerto", "Puerto de LactIA"),
                  ("rama", "Rama de git"), ("cloudflared_modo", "Cloudflare: modo (auto / proceso / servicio)"),
                  ("cloudflared_exe", "Cloudflare: ruta de cloudflared.exe"),
                  ("cloudflared_args", "Cloudflare: argumentos (sin secretos: el token va en TUNNEL_TOKEN)"),
                  ("cloudflared_servicio", "Cloudflare: nombre del servicio de Windows"),
                  ("url_publica", "Dirección pública (vacío = la de siempre)"))
        vars_ = {}
        for i, (clave, etiqueta) in enumerate(campos):
            ttk.Label(win, text=etiqueta).grid(row=i, column=0, sticky="w", padx=10, pady=4)
            vars_[clave] = tk.StringVar(value=str(self.aj[clave]))
            ttk.Entry(win, textvariable=vars_[clave], width=58).grid(row=i, column=1, sticky="we", padx=(0, 10))

        def guardar():
            try:
                puerto = int(vars_["puerto"].get())
                if not 1 <= puerto <= 65535:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Ajustes", "El puerto tiene que ser un número entre 1 y 65535.", parent=win)
                return
            if vars_["cloudflared_modo"].get() not in ("auto", "proceso", "servicio"):
                messagebox.showerror("Ajustes", "El modo de Cloudflare es auto, proceso o servicio.", parent=win)
                return
            for clave, var in vars_.items():
                self.aj[clave] = puerto if clave == "puerto" else var.get().strip()
            guardar_ajustes(self.aj)
            win.destroy()
            self._log("Ajustes guardados.")
        b = ttk.Frame(win)
        b.grid(row=len(campos), column=0, columnspan=2, sticky="e", padx=10, pady=10)
        ttk.Button(b, text="Cancelar", command=win.destroy).pack(side="right", padx=4)
        ttk.Button(b, text="Guardar", command=guardar).pack(side="right")

    def correr_ventana(self) -> None:
        self.raiz.mainloop()


def main() -> int:
    if winreg is None:
        print("Este panel es solo para Windows.")
        return 1
    if not es_admin() and "--sin-admin" not in sys.argv:
        if reabrir_como_admin():
            return 0                    # sigue en la ventana elevada
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)    # sin esto, con escala de pantalla el texto sale borroso
    except Exception:  # noqa: BLE001
        pass
    panel = Panel()
    panel.atender_web()
    panel.correr_ventana()
    return 0


if __name__ == "__main__":
    sys.exit(main())
