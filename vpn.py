# -*- coding: utf-8 -*-
"""VPN (WireGuard) para llegar a equipos que están en OTRA red: la grabadora de cámaras de un local, etc.

Cómo funciona: este servidor escucha en UDP 13232 y el MikroTik de cada local lo llama. Cada local tiene una dirección
propia dentro de la VPN (sitio 1 = 10.201.0.11, sitio 2 = 10.201.0.12...) y su MikroTik traduce esa dirección al equipo
real. Por eso no importa que las dos redes usen los mismos números (192.168.1.x en la oficina y en el local).

Qué se guarda y dónde:
  * `vpn_config.json` (junto a la app, fuera de git): locales, equipos y claves PÚBLICAS. Ningún secreto.
  * `C:\\ProgramData\\LactiaVPN\\wg-lactia.conf`: la configuración de WireGuard con la clave PRIVADA. Solo la leen SYSTEM y los
    Administradores; no se devuelve por la API ni se escribe en ningún otro lado.

El túnel es un servicio de Windows: arranca con la PC y sigue andando aunque LactIA se reinicie. Prenderlo, apagarlo o
cambiarlo exige que LactIA corra como Administrador, y WireGuard para Windows ya instalado.
"""
import base64
import binascii
import copy
import ctypes
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
import unicodedata

RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vpn_config.json")
TUNEL = "wg-lactia"
PUERTO = 13232
RED = "10.201.0"
SERVICIO = "WireGuardTunnel$" + TUNEL
CARPETA = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "LactiaVPN")
CONF = os.path.join(CARPETA, TUNEL + ".conf")
_WG_DIR = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "WireGuard")
WG = os.path.join(_WG_DIR, "wg.exe")
WG_APP = os.path.join(_WG_DIR, "wireguard.exe")

MAX_SITIOS = 99
MAX_EQUIPOS = 20
# Con keepalive de 25 s WireGuard renueva el saludo cada ~2 min: pasados 3 min, el local no está conectado.
SALUDO_VIGENTE_S = 180

_lock = threading.RLock()


class ErrorVpn(Exception):
    """Algo que la persona puede entender y resolver: el texto se muestra tal cual en la pantalla."""


# --- Configuración ----------------------------------------------------------------------------------------------------

def _vacia() -> dict:
    return {"direccion": "", "clave_publica": "", "sitios": []}


def cargar() -> dict:
    try:
        with open(RUTA, "r", encoding="utf-8") as f:
            return {**_vacia(), **json.load(f)}
    except FileNotFoundError:
        return {**_vacia(), "sitios": _sitios_de_conf(_leer_conf())}
    except ValueError as exc:
        # No se sigue como si estuviera vacía: el próximo Guardar borraría los locales cargados.
        raise ErrorVpn("El archivo vpn_config.json está dañado y no se puede leer.") from exc


def _escribir(cfg: dict) -> None:
    tmp = RUTA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, RUTA)


def _clave_valida(clave: str) -> bool:
    try:
        return len(clave) == 44 and len(base64.b64decode(clave, validate=True)) == 32
    except (binascii.Error, ValueError):
        return False


def _nombre(valor, que: str) -> str:
    nombre = " ".join(str(valor or "").split())
    if not nombre or len(nombre) > 40:
        raise ErrorVpn(f"Falta el nombre de {que} (hasta 40 letras).")
    return nombre


def _entero(valor, minimo: int, maximo: int, que: str) -> int:
    try:
        numero = int(str(valor).strip())
    except ValueError:
        numero = None
    if numero is None or not minimo <= numero <= maximo:
        raise ErrorVpn(f"{que}: tiene que ser un número entre {minimo} y {maximo}.")
    return numero


def _validar_direccion(valor) -> str:
    direccion = str(valor or "").strip()
    if direccion and not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", direccion):
        raise ErrorVpn("La dirección de este servidor tiene que ser una IP o un nombre, sin http:// ni puerto.")
    if re.fullmatch(r"[\d.]+", direccion):
        try:
            ipaddress.IPv4Address(direccion)
        except ValueError as exc:
            raise ErrorVpn(f"«{direccion}» no es una IP válida.") from exc
    return direccion


def _validar_equipos(crudos, sitio: str) -> list:
    if not isinstance(crudos, list) or len(crudos) > MAX_EQUIPOS:
        raise ErrorVpn(f"{sitio}: hasta {MAX_EQUIPOS} equipos.")
    equipos, usados = [], set()
    for e in crudos:
        if not isinstance(e, dict):
            raise ErrorVpn(f"{sitio}: equipo inválido.")
        nombre = _nombre(e.get("nombre"), f"un equipo de {sitio}")
        ip = str(e.get("ip") or "").strip()
        try:
            direccion = ipaddress.IPv4Address(ip)
        except ValueError as exc:
            raise ErrorVpn(f"{nombre}: «{ip}» no es una IP válida.") from exc
        if not direccion.is_private or direccion.is_loopback or direccion.is_unspecified or direccion.is_link_local:
            raise ErrorVpn(f"{nombre}: la IP tiene que ser la del equipo dentro de la red del local (por ejemplo 192.168.1.200).")
        puerto = _entero(e.get("puerto"), 1, 65535, f"Puerto de {nombre}")
        pedido = e.get("puerto_vpn")
        equipos.append({"nombre": nombre, "ip": ip, "puerto": puerto,
                        "puerto_vpn": _entero(pedido, 1, 65535, f"Puerto de {nombre}") if pedido else None})
    # Primero los que ya tenían puerto en la VPN: no se les cambia porque se agregue otro equipo.
    for e in equipos:
        if e["puerto_vpn"]:
            if e["puerto_vpn"] in usados:
                e["puerto_vpn"] = None
            else:
                usados.add(e["puerto_vpn"])
    for e in equipos:
        if not e["puerto_vpn"]:
            libre = e["puerto"]
            if libre in usados:
                libre = next(p for p in range(20001, 65536) if p not in usados)
            e["puerto_vpn"] = libre
            usados.add(libre)
    return equipos


def validar(datos, clave_servidor: str = "") -> dict:
    """La configuración limpia, o `ErrorVpn` con el motivo. No escribe nada."""
    if not isinstance(datos, dict) or not isinstance(datos.get("sitios", []), list):
        raise ErrorVpn("Formato inválido.")
    crudos = datos.get("sitios", [])
    if len(crudos) > MAX_SITIOS:
        raise ErrorVpn(f"Hasta {MAX_SITIOS} locales.")
    sitios, ids, claves = [], set(), set()
    for s in crudos:
        if not isinstance(s, dict):
            raise ErrorVpn("Formato inválido.")
        nombre = _nombre(s.get("nombre"), "un local")
        numero = _entero(s.get("id"), 1, MAX_SITIOS, f"Número de {nombre}")
        if numero in ids:
            raise ErrorVpn(f"{nombre}: el número {numero} está repetido.")
        clave = str(s.get("clave") or "").strip()
        if clave:
            if not _clave_valida(clave):
                raise ErrorVpn(f"{nombre}: esa no es una clave pública de WireGuard (44 caracteres, termina en =).")
            if clave == clave_servidor:
                raise ErrorVpn(f"{nombre}: esa es la clave de ESTE servidor. Va la que muestra el MikroTik.")
            if clave in claves:
                raise ErrorVpn(f"{nombre}: esa clave ya la usa otro local.")
            claves.add(clave)
        ids.add(numero)
        sitios.append({"id": numero, "nombre": nombre, "clave": clave,
                       "equipos": _validar_equipos(s.get("equipos") or [], nombre)})
    return {"direccion": _validar_direccion(datos.get("direccion")), "sitios": sitios}


def ip_de(sitio: dict) -> str:
    return f"{RED}.{10 + sitio['id']}"


# --- Archivo de WireGuard ---------------------------------------------------------------------------------------------

def _leer_conf() -> str:
    try:
        with open(CONF, "r", encoding="ascii") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ""


def _privada_de(texto: str) -> str:
    m = re.search(r"^PrivateKey\s*=\s*(\S+)", texto, re.M)
    return m.group(1) if m else ""


def _sitios_de_conf(texto: str) -> list:
    """Los locales cargados con `vpn-lactia.ps1` antes de que existiera esta pantalla (mismo archivo y mismo túnel)."""
    return [{"id": int(n), "nombre": f"Local {int(n)}", "clave": clave, "equipos": []}
            for n, clave in re.findall(r"^# sitio (\d+)\s+\[Peer\]\s+PublicKey = (\S+)", texto, re.M)]


def armar_conf(privada: str, sitios: list) -> str:
    lineas = ["[Interface]", f"PrivateKey = {privada}", f"Address = {RED}.1/24", f"ListenPort = {PUERTO}", "MTU = 1380"]
    for s in sitios:
        if s["clave"]:
            lineas += ["", f"# sitio {s['id']}", "[Peer]", f"PublicKey = {s['clave']}", f"AllowedIPs = {ip_de(s)}/32"]
    return "\n".join(lineas) + "\n"


# --- Windows ----------------------------------------------------------------------------------------------------------

def _correr(args: list, entrada: str = None, timeout: int = 30):
    try:
        return subprocess.run(args, input=entrada, capture_output=True, text=True, errors="replace", timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ErrorVpn(f"No se pudo ejecutar {os.path.basename(args[0])} en este servidor.") from exc


def _powershell(script: str):
    return _correr(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=60)


def instalado() -> bool:
    return os.path.exists(WG) and os.path.exists(WG_APP)


def es_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _servicio() -> str:
    """'no' (no existe), 'andando' o 'parado'. `RUNNING` sale igual en Windows en español."""
    r = _correr(["sc.exe", "query", SERVICIO])
    if r.returncode != 0:
        return "no"
    return "andando" if re.search(r":\s*4\s+RUNNING", r.stdout) else "parado"


def _exigir_permisos() -> None:
    if not instalado():
        raise ErrorVpn("Falta instalar WireGuard para Windows en este servidor (wireguard.com/install).")
    if not es_admin():
        raise ErrorVpn("LactIA no está corriendo como Administrador, y Windows lo exige para manejar la VPN. "
                       "Cerrala y volvé a abrirla con «Ejecutar como administrador».")


def _bajar_tunel() -> None:
    if _servicio() == "no":
        return
    _correr([WG_APP, "/uninstalltunnelservice", TUNEL])
    for _ in range(30):
        if _servicio() == "no":
            return
        time.sleep(0.5)
    raise ErrorVpn("La VPN no se terminó de apagar. Esperá un minuto y volvé a probar.")


def _subir_tunel() -> None:
    _correr([WG_APP, "/installtunnelservice", CONF])
    for _ in range(20):
        if _servicio() == "andando":
            return
        time.sleep(0.5)
    raise ErrorVpn("La VPN no arrancó. El motivo está en la ventana de WireGuard del servidor, pestaña Registro.")


def _preparar_carpeta() -> None:
    os.makedirs(CARPETA, exist_ok=True)
    # Solo SYSTEM y Administradores, por SID: sirve en Windows en cualquier idioma.
    r = _correr(["icacls.exe", CARPETA, "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"])
    if r.returncode != 0:
        raise ErrorVpn(f"No se pudieron restringir los permisos de {CARPETA}.")


def _escribir_conf(texto: str) -> None:
    tmp = CONF + ".tmp"
    with open(tmp, "w", encoding="ascii") as f:
        f.write(texto)
    os.replace(tmp, CONF)


def _abrir_firewall() -> None:
    # La segunda regla bloquea lo que INICIEN los locales: pueden contestarle a LactIA, no entrar al servidor.
    r = _powershell(
        "$ErrorActionPreference='Stop';"
        "if(-not(Get-NetFirewallRule -Name 'LactiaVPN-entrada' -ErrorAction SilentlyContinue)){"
        "New-NetFirewallRule -Name 'LactiaVPN-entrada' -DisplayName 'LactIA VPN (WireGuard)' -Direction Inbound "
        f"-Protocol UDP -LocalPort {PUERTO} -Action Allow|Out-Null}};"
        "if(-not(Get-NetFirewallRule -Name 'LactiaVPN-bloqueo' -ErrorAction SilentlyContinue)){"
        "New-NetFirewallRule -Name 'LactiaVPN-bloqueo' -DisplayName 'LactIA VPN: los locales no entran al servidor' "
        f"-Direction Inbound -RemoteAddress '{RED}.0/24' -Action Block|Out-Null}}")
    if r.returncode != 0:
        raise ErrorVpn("No se pudieron crear las reglas del firewall de Windows. La VPN no se prendió.")


def _cerrar_firewall() -> None:
    _powershell("Remove-NetFirewallRule -Name 'LactiaVPN-entrada','LactiaVPN-bloqueo' -ErrorAction SilentlyContinue")


def _aplicar(sitios: list) -> None:
    """Escribe la configuración y reinicia el túnel. Si con la nueva no arranca, vuelve a la anterior."""
    anterior = _leer_conf()
    privada = _privada_de(anterior)
    if not privada:
        raise ErrorVpn("No se encontró la clave de este servidor.")
    nueva = armar_conf(privada, sitios)
    if nueva == anterior and _servicio() == "andando":
        return
    _bajar_tunel()
    _escribir_conf(nueva)
    try:
        _subir_tunel()
    except ErrorVpn:
        if nueva != anterior:
            _bajar_tunel()
            _escribir_conf(anterior)
            _subir_tunel()
        raise


# --- Lo que usa la pantalla -------------------------------------------------------------------------------------------

def guardar(datos) -> str:
    """Guarda y, si la VPN está prendida, la deja andando con lo nuevo. Devuelve un aviso, o ''."""
    with _lock:
        actual = cargar()
        cfg = validar(datos, actual["clave_publica"])
        cfg["clave_publica"] = actual["clave_publica"]
        prendida = _servicio() != "no"
        pares = [{(s["id"], s["clave"]) for s in c["sitios"] if s["clave"]} for c in (cfg, actual)]
        if prendida and pares[0] != pares[1]:
            # Antes de escribir: si no se puede aplicar, la pantalla no tiene que mostrar como activo algo que no lo está.
            _exigir_permisos()
            _aplicar(cfg["sitios"])
        _escribir(cfg)
        return "" if prendida else "La VPN está apagada: se usa cuando la actives."


def activar() -> None:
    with _lock:
        _exigir_permisos()
        cfg = cargar()
        if _servicio() == "no":
            red = _powershell("(Get-NetIPAddress -AddressFamily IPv4).IPAddress")
            if any(ip.strip().startswith(RED + ".") for ip in red.stdout.splitlines()):
                raise ErrorVpn(f"La red {RED}.x ya se usa en este servidor.")
        _preparar_carpeta()
        texto = _leer_conf()
        privada = _privada_de(texto)
        if not privada:
            if os.path.exists(CONF):
                raise ErrorVpn(f"{CONF} existe pero no se puede leer la clave. No se tocó.")
            privada = _correr([WG, "genkey"]).stdout.strip()
            if not _clave_valida(privada):
                raise ErrorVpn("WireGuard no pudo crear la clave.")
            _escribir_conf(armar_conf(privada, []))
        publica = _correr([WG, "pubkey"], entrada=privada + "\n").stdout.strip()
        if not _clave_valida(publica):
            raise ErrorVpn("WireGuard no pudo calcular la clave pública.")
        _abrir_firewall()
        _aplicar(cfg["sitios"])
        cfg["clave_publica"] = publica
        _escribir(cfg)


def apagar() -> None:
    """Apaga el túnel y saca las reglas del firewall. La clave y los locales quedan guardados."""
    with _lock:
        _exigir_permisos()
        _bajar_tunel()
        _cerrar_firewall()


def _saludos() -> dict:
    """{clave pública: hora del último saludo}. Nunca se usa `wg show dump`: imprime la clave privada."""
    r = _correr([WG, "show", TUNEL, "latest-handshakes"])
    salida = {}
    for linea in r.stdout.splitlines() if r.returncode == 0 else []:
        partes = linea.split()
        if len(partes) == 2 and partes[1].isdigit():
            salida[partes[0]] = int(partes[1])
    return salida


def estado() -> dict:
    cfg = copy.deepcopy(cargar())
    esta_instalado, admin, servicio = instalado(), es_admin(), _servicio()
    saludos = _saludos() if esta_instalado and admin and servicio == "andando" else None
    ahora = time.time()
    for s in cfg["sitios"]:
        s["ip_vpn"] = ip_de(s)
        if saludos is None or not s["clave"]:
            s["conectado"], s["saludo_hace_s"] = None, None
        else:
            hora = saludos.get(s["clave"], 0)
            s["saludo_hace_s"] = max(0, int(ahora - hora)) if hora else None
            s["conectado"] = bool(hora) and ahora - hora <= SALUDO_VIGENTE_S
    return {"config": cfg, "instalado": esta_instalado, "admin": admin, "servicio": servicio, "puerto": PUERTO}


def _responde(ip: str, puerto: int) -> bool:
    try:
        with socket.create_connection((ip, puerto), timeout=3):
            return True
    except OSError:
        return False


def probar(numero: int) -> list:
    """Prueba cada equipo guardado de un local, de a uno: solo abre y cierra la conexión."""
    sitio = _sitio(cargar(), numero)
    if _servicio() != "andando":
        raise ErrorVpn("La VPN está apagada.")
    ip = ip_de(sitio)
    return [{"nombre": e["nombre"], "direccion": f"{ip}:{e['puerto_vpn']}", "responde": _responde(ip, e["puerto_vpn"])}
            for e in sitio["equipos"]]


def _sitio(cfg: dict, numero: int) -> dict:
    for s in cfg["sitios"]:
        if s["id"] == numero:
            return s
    raise ErrorVpn("Ese local no está guardado.")


# --- Archivo para el MikroTik -----------------------------------------------------------------------------------------

def _ascii(texto: str) -> str:
    """Los nombres van dentro de comillas en un script de RouterOS: solo letras, números, espacio, punto y guion."""
    plano = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^A-Za-z0-9 .-]", " ", plano).split())


def mikrotik(numero: int) -> str:
    """El .rsc de un local. Se puede volver a importar cuando cambian los equipos: rehace lo de LactIA y conserva la clave."""
    cfg = cargar()
    sitio = _sitio(cfg, numero)
    if not cfg["clave_publica"]:
        raise ErrorVpn("Primero activá la VPN: el archivo lleva la clave de este servidor.")
    if not cfg["direccion"]:
        raise ErrorVpn("Falta guardar la dirección a la que llaman los locales.")
    if not sitio["equipos"]:
        raise ErrorVpn("Falta cargar al menos un equipo de ese local.")
    ip, servidor, c = ip_de(sitio), f"{RED}.1", 'comment="LactIA VPN"'
    lineas = [
        f"# LactIA - VPN del MikroTik de: {_ascii(sitio['nombre'])}   (RouterOS 7)",
        "# Solo agrega o rehace lo que dice \"LactIA VPN\". No toca otras VPN ni el resto de la configuracion.",
        "# Antes:   /system backup save name=antes-de-lactia",
        f"# Cargar:  Winbox -> Files -> subir el archivo -> Terminal:  /import {nombre_archivo(numero)}",
        "#",
        "# Deshacer:",
        '#   /ip firewall filter remove [find where comment~"^LactIA VPN"]',
        '#   /ip firewall nat remove [find where comment~"^LactIA VPN"]',
        '#   /ip firewall mangle remove [find where comment~"^LactIA VPN"]',
        '#   /ip address remove [find where comment="LactIA VPN"]',
        '#   /interface wireguard peers remove [find where comment="LactIA VPN"]',
        f'#   /interface wireguard remove [find where name="{TUNEL}"]',
        "",
        "# Tunel: lo inicia este lado, no hace falta abrir ningun puerto aca",
        f':if ([:len [/interface wireguard find where name="{TUNEL}"]] = 0) do={{ '
        f"/interface wireguard add name={TUNEL} mtu=1380 {c} }}",
        '/interface wireguard peers remove [find where comment="LactIA VPN"]',
        f'/interface wireguard peers add interface={TUNEL} public-key="{cfg["clave_publica"]}" '
        f'endpoint-address={cfg["direccion"]} endpoint-port={PUERTO} allowed-address={servidor}/32 '
        f"persistent-keepalive=25s {c}",
        '/ip address remove [find where comment="LactIA VPN"]',
        f"/ip address add address={ip}/24 interface={TUNEL} {c}",
        "",
        "# LactIA pide a la direccion de la VPN y este router lo trae del equipo real",
        '/ip firewall nat remove [find where comment~"^LactIA VPN"]',
    ]
    for e in sitio["equipos"]:
        lineas.append(f"/ip firewall nat add chain=dstnat in-interface={TUNEL} src-address={servidor} dst-address={ip} "
                      f"protocol=tcp dst-port={e['puerto_vpn']} action=dst-nat to-addresses={e['ip']} "
                      f"to-ports={e['puerto']} comment=\"LactIA VPN: {_ascii(e['nombre'])}\"")
    for destino in dict.fromkeys(e["ip"] for e in sitio["equipos"]):
        lineas.append(f"/ip firewall nat add chain=srcnat src-address={servidor} dst-address={destino} "
                      f"action=masquerade {c}")
    lineas.append('/ip firewall mangle remove [find where comment~"^LactIA VPN"]')
    for lado in ("out", "in"):
        lineas.append(f"/ip firewall mangle add chain=forward protocol=tcp tcp-flags=syn {lado}-interface={TUNEL} "
                      f"action=change-mss new-mss=clamp-to-pmtu passthrough=yes {c}")
    reglas = [f"chain=forward in-interface={TUNEL} src-address={servidor} dst-address={e['ip']} protocol=tcp "
              f"dst-port={e['puerto']} action=accept comment=\"LactIA VPN: {_ascii(e['nombre'])}\""
              for e in sitio["equipos"]]
    reglas += [f'chain=forward in-interface={TUNEL} connection-state=new action=drop comment="LactIA VPN: nada mas"',
               f'chain=input in-interface={TUNEL} protocol=icmp action=accept comment="LactIA VPN: ping"',
               f'chain=input in-interface={TUNEL} connection-state=new action=drop comment="LactIA VPN: sin acceso al router"']
    lineas += ["", "# Firewall: por la VPN pasa solo eso. Se agregan al final y despues se suben arriba",
               "/ip firewall filter", 'remove [find where comment~"^LactIA VPN"]']
    lineas += [f":local r{i} [add {regla}]" for i, regla in enumerate(reglas, 1)]
    lineas += [":local primera",
               ':foreach r in=[find where !dynamic] do={ :if ([:typeof $primera] = "nothing") do={ :set primera $r } }',
               ":if ($primera != $r1) do={"]
    lineas += [f"    move $r{i} destination=$primera" for i in range(1, len(reglas) + 1)]
    lineas += ["}", "", ':put "Listo. Clave publica de este MikroTik (pegala en LactIA, Configuracion, VPN):"',
               f':put [/interface wireguard get [find where name="{TUNEL}"] public-key]']
    return "\r\n".join(lineas) + "\r\n"


def nombre_archivo(numero: int) -> str:
    return f"mikrotik-lactia-{int(numero)}.rsc"
