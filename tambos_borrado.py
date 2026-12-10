# -*- coding: utf-8 -*-
"""Borrar un tambo de la instalación (⚙ Configuración), para entregar una instalación sin los tambos de otro.

No es la baja: no se puede reactivar. DelPro no se toca. Lo que el tambo había cargado (bitácora, check-list, informes,
fotos) queda en el disco bajo su id, que no se vuelve a usar. Su configuración sale de los archivos activos y queda copiada
en `tambos_borrados.json` ANTES de sacar nada. Esa copia incluye las contraseñas que tenía guardadas: está fuera de git y
es de esta instalación (si la instalación se le entrega a otro, ese archivo se saca de la máquina).
"""
import datetime
import json
import os
import threading

import auth
import configuracion_tambo
import tambos
import tambos_registro
import whatsapp_ia

_RUTA = os.path.join(os.path.dirname(__file__), "tambos_borrados.json")
_lock = threading.Lock()


def _copiar(copia: dict) -> None:
    try:
        with open(_RUTA, "r", encoding="utf-8") as f:
            copias = json.load(f)
    except FileNotFoundError:
        copias = []
    except (OSError, ValueError):
        copias = None
    if not isinstance(copias, list):
        raise ValueError("El archivo tambos_borrados.json está dañado y no se puede leer: no se borró nada.")
    temporal = _RUTA + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(copias + [copia], f, indent=2, ensure_ascii=False)
    os.replace(temporal, _RUTA)


def borrar(tambo_id: str, nombre_escrito, por: str) -> str:
    """Lo borra y devuelve su nombre. Hay que escribir el nombre tal cual: no hay vuelta atrás."""
    with _lock:
        return _borrar(tambo_id, nombre_escrito, por)


def _borrar(tambo_id: str, nombre_escrito, por: str) -> str:
    if not tambos.existe(tambo_id):
        raise ValueError("No existe ese tambo.")
    nombre = tambos.nombre_de(tambo_id)
    if tambo_id == tambos.principal():
        raise ValueError(f"«{nombre}» es el tambo principal: antes elegí otro como principal en 🐄 Tambos.")
    if not isinstance(nombre_escrito, str) or nombre_escrito.strip().casefold() != nombre.strip().casefold():
        raise ValueError(f"No se borró: para borrarlo hay que escribir su nombre, «{nombre}».")
    _copiar({"id": tambo_id, "nombre": nombre, "cuando": datetime.datetime.now().isoformat(timespec="seconds"), "por": por,
             "agregado": tambos_registro.leer()["agregados"].get(tambo_id),
             "configuracion": configuracion_tambo.guardada(tambo_id),
             "usuarios": auth.con_tambo(tambo_id),
             "whatsapp": [i for i in whatsapp_ia.listar() if i.get("tambo") == tambo_id]})
    tambos.marcar_borrado(tambo_id, por)
    configuracion_tambo.quitar(tambo_id)
    auth.quitar_tambo(tambo_id)
    whatsapp_ia.quitar_tambo(tambo_id)
    return nombre
