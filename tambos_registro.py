# -*- coding: utf-8 -*-
"""Los tambos agregados desde ⚙ Configuración, los dados de baja, los borrados y cuál es el principal, de ESTA instalación.

Los de fábrica siguen declarados en `tambos.py`; las reglas (qué se puede dar de baja, cómo sale el id) están ahí. Acá
solo se lee y se guarda `tambos_registro.json`, que queda fuera de git como `usuarios.json`:

    {"agregados": {"don_german": {"nombre": "Don Germán", "rebanos": [6], "creado": "...", "por": "..."}},
     "bajas": {"lamartina_local": {"cuando": "...", "por": "..."}},
     "borrados": {"san_jose": {"cuando": "...", "por": "..."}},
     "principal": "don_german"}

Nada se destruye: una baja se puede deshacer; borrar un tambo lo saca de la instalación, pero lo que cargó sigue guardado
con su id (que no se vuelve a usar) y su configuración queda copiada (ver `tambos_borrado.py`). Un archivo que existe y no
se puede leer no se pisa: se avisa y se espera a que alguien lo arregle.
"""
import json
import os
import threading
import time

_RUTA = os.path.join(os.path.dirname(__file__), "tambos_registro.json")
_lock = threading.RLock()      # en Windows no se puede reemplazar un archivo que otro tiene abierto

DANADO = "El archivo tambos_registro.json está dañado y no se puede leer: no se cambió nada."


def _vacio() -> dict:
    return {"agregados": {}, "bajas": {}, "borrados": {}}


def _leer_estricto() -> dict:
    with _lock:
        try:
            with open(_RUTA, "r", encoding="utf-8") as f:
                datos = json.load(f)
        except FileNotFoundError:
            return _vacio()
    if not isinstance(datos, dict) or not all(isinstance(datos.get(k, {}), dict) for k in _vacio()):
        raise ValueError(DANADO)
    return {**_vacio(), **datos}


def leer() -> dict:
    """Lo guardado; vacío si no hay archivo o no se puede leer (ver `problema`)."""
    try:
        return _leer_estricto()
    except (OSError, ValueError):
        return _vacio()


def problema() -> str | None:
    """Por qué no se puede leer el archivo, para mostrarlo en la pantalla; None si está bien."""
    try:
        _leer_estricto()
    except (OSError, ValueError):
        return DANADO
    return None


def modificar(cambio) -> None:
    """Lee, aplica `cambio(registro)` y guarda sin que otro pedido se meta en el medio. Si `cambio` levanta, no se guarda."""
    with _lock:
        try:
            datos = _leer_estricto()
        except ValueError:
            raise ValueError(DANADO) from None
        cambio(datos)
        temporal = _RUTA + ".tmp"
        with open(temporal, "w", encoding="utf-8") as f:
            json.dump(datos, f, indent=2, ensure_ascii=False)
        for intento in range(5):
            try:
                os.replace(temporal, _RUTA)
                return
            except PermissionError:      # Windows: un antivirus o un editor lo tiene abierto un instante
                if intento == 4:
                    raise
                time.sleep(0.2)
