# -*- coding: utf-8 -*-
"""Lo que se dicen la web y el panel de despliegue para dar de alta un tambo desde la carpeta de sus backups.

La web no restaura: deja un pedido y el panel, que corre como Administrador, lo hace y va contando. Son tres archivos en
`logs_panel/` (fuera de git), cada uno con un solo dueño que escribe:

  * `alta_panel.json` (panel): que está abierto y qué carpetas de backups todavía no tienen tambo.
  * `alta_pedido.json` (web): el pedido. El panel lo saca al tomarlo, así nunca corre dos veces.
  * `alta_estado.json` (panel): cómo va el último pedido.

El pedido nombra una carpeta de la lista del panel, no una ruta cualquiera, y no lleva la contraseña.
"""
import json
import os
import time
import uuid

import alta_tambo
import restaurar_backup as rb
import tambos

CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs_panel")
VIVO_S = 45                 # sin señales del panel hace más que esto, está cerrado
PEDIDO_VENCE_S = 600        # un pedido que nadie tomó no se ejecuta horas después, sin nadie mirando
LINEAS_MAX = 200


def _ruta(nombre: str, carpeta: str | None) -> str:
    return os.path.join(carpeta or CARPETA, nombre)


def _leer(nombre: str, carpeta: str | None = None) -> dict:
    try:
        with open(_ruta(nombre, carpeta), encoding="utf-8") as f:
            datos = json.load(f)
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _escribir(nombre: str, datos: dict, carpeta: str | None = None) -> None:
    os.makedirs(carpeta or CARPETA, exist_ok=True)
    ruta = _ruta(nombre, carpeta)
    temporal = f"{ruta}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
        for intento in range(10):
            try:
                os.replace(temporal, ruta)
                return
            except PermissionError:         # Windows: el otro lado lo está leyendo en ese instante
                if intento == 9:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(temporal):
            os.remove(temporal)


# --- lado del panel ---------------------------------------------------------------------------------------------------

def carpetas_libres(carpetas: dict, memoria: dict | None = None) -> list:
    """Las carpetas de backups sin tambo: las que están al lado de las que ya se usan, con lo que se propone para cada una.

    `memoria` evita volver a abrir los .zip de una carpeta que no cambió."""
    memoria = memoria if memoria is not None else {}
    norma = lambda p: os.path.normcase(os.path.normpath(p))
    vigentes = {i: c for i, c in carpetas.items() if c and tambos.existe(i)}
    usadas = {norma(c) for c in vigentes.values()}
    madres = {}
    for c in vigentes.values():
        madre = os.path.dirname(os.path.normpath(c))
        if madre and os.path.dirname(madre) != madre:       # la raíz de un disco no es una carpeta de backups
            madres.setdefault(norma(madre), madre)
    lista = []
    for madre in madres.values():
        try:
            hijas = sorted(e.path for e in os.scandir(madre) if e.is_dir() and not e.name.startswith((".", "_", "$")))
        except OSError:
            continue
        for ruta in hijas:
            if norma(ruta) in usadas:
                continue
            try:
                huella = rb.huella_carpeta(ruta)
                if ruta in memoria and memoria[ruta][0] == huella:
                    dato = memoria[ruta][1]
                else:
                    r = rb.resumen_carpeta(ruta, "")
                    dato = {"sala": alta_tambo.sala_del_backup(ruta) or "",
                            "backup": r["backupdate"].isoformat(timespec="minutes") if r["backupdate"] else None}
                    if not r["saltados"]:           # con algo bajándose hay que volver a mirar
                        memoria[ruta] = (huella, dato)
            except Exception as e:  # noqa: BLE001 - una carpeta rara no esconde a las demás
                dato = {"sala": "", "backup": None, "error": f"no se pudo leer ({type(e).__name__})"}
            lista.append({**dato, "carpeta": ruta, "nombre": alta_tambo.nombre_de_carpeta(ruta)})
    return lista


def publicar_panel(datos: dict, carpeta: str | None = None) -> None:
    _escribir("alta_panel.json", {**datos, "vivo": time.time()}, carpeta)


def tomar_pedido(carpeta: str | None = None) -> dict | None:
    """El pedido que esté esperando, sacándolo del archivo ANTES de hacerlo."""
    pedido = _leer("alta_pedido.json", carpeta)
    if not pedido:
        return None
    os.remove(_ruta("alta_pedido.json", carpeta))
    edad = time.time() - float(pedido.get("cuando") or 0)
    if not isinstance(pedido.get("datos"), dict) or not -60 <= edad <= PEDIDO_VENCE_S:
        return None
    return pedido


class Avance:
    """Cómo va un pedido, para la pantalla. `anotar` se puede llamar desde el hilo que restaura."""

    def __init__(self, pedido: dict, carpeta: str | None = None):
        self.carpeta = carpeta
        self.datos = {"id": pedido.get("id"), "nombre": str(pedido["datos"].get("nombre") or ""), "estado": "en_curso",
                      "lineas": [], "datos": pedido["datos"]}
        self._guardar()

    def _guardar(self) -> None:
        try:
            _escribir("alta_estado.json", {**self.datos, "cuando": time.time()}, self.carpeta)
        except OSError:
            pass                    # contar cómo va no puede frenar la restauración

    def anotar(self, texto: str) -> None:
        self.datos["lineas"] = (self.datos["lineas"] + [str(texto).strip()])[-LINEAS_MAX:]
        self._guardar()

    def terminar(self, estado: str, **extra) -> None:
        self.datos.update(extra, estado=estado)
        self._guardar()


# --- lado de la web ---------------------------------------------------------------------------------------------------

def situacion(carpeta: str | None = None) -> dict:
    """Qué puede hacer la pantalla ahora: {abierto, admin, solo_ver, carpetas, pedido}."""
    panel, pedido, estado = (_leer(n, carpeta) for n in ("alta_panel.json", "alta_pedido.json", "alta_estado.json"))
    ahora = time.time()
    abierto = ahora - float(panel.get("vivo") or 0) < VIVO_S
    if pedido and ahora - float(pedido.get("cuando") or 0) <= PEDIDO_VENCE_S:
        estado = {"id": pedido.get("id"), "nombre": pedido["datos"].get("nombre"), "estado": "esperando", "lineas": []}
    elif estado.get("estado") == "en_curso" and not abierto:
        estado["estado"] = "cortado"        # el panel se cerró en el medio
    return {"abierto": abierto, "admin": bool(panel.get("admin")), "solo_ver": bool(panel.get("solo_ver")),
            "carpetas": panel.get("carpetas") or [], "mirando": bool(panel.get("mirando")), "pedido": estado or None}


def pedir(datos: dict, por: str, carpeta: str | None = None) -> str:
    """Deja el pedido para el panel y devuelve su id. ValueError con lo que hay que arreglar."""
    s = situacion(carpeta)
    if not s["abierto"]:
        raise ValueError("El panel de despliegue no está abierto en el servidor: abrí iniciar_panel.bat como Administrador.")
    if s["solo_ver"]:
        raise ValueError("El panel tiene tildado «Solo ver»: destildalo en la pestaña «Base de datos».")
    if (s["pedido"] or {}).get("estado") in ("esperando", "en_curso"):
        raise ValueError("Ya hay un alta en marcha: esperá a que termine.")
    elegida = next((c for c in s["carpetas"] if c["carpeta"] == datos.get("carpeta")), None)
    if not elegida or not elegida.get("backup"):
        raise ValueError("Elegí una carpeta de la lista que tenga un backup completo.")
    if datos.get("sala") not in ("rotativa", "convencional"):
        raise ValueError("Elegí el tipo de sala.")
    rebanos = str(datos.get("rebanos") or "").strip()
    if rebanos:
        tambos.validar_rebanos(rebanos)
    limpio = {"nombre": tambos.validar_nombre(datos.get("nombre")), "carpeta": elegida["carpeta"], "sala": datos["sala"],
              "rebanos": rebanos, "automatica": datos.get("automatica") is not False,
              "completar": datos.get("completar") is True, "reemplazar": datos.get("reemplazar") is True}
    nuevo = uuid.uuid4().hex
    _escribir("alta_pedido.json", {"id": nuevo, "datos": limpio, "por": por, "cuando": time.time()}, carpeta)
    return nuevo
