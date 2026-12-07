# -*- coding: utf-8 -*-
"""Proveedores de datos de alimentación.

El tambo puede tener un mixer con computadora (hoy Haasten), otro sistema
mañana (MixerOne), o ninguno. El resto de la aplicación —`conciliacion.py` y las
pantallas de costo— no tiene por qué enterarse de cuál es: le pide siempre lo
mismo a un módulo que cumple esta interfaz.

    NOMBRE                      cómo se llama, para mostrarlo
    disponible()                (bool, motivo) — si falta configuración lo DICE,
                                no falla en silencio
    lotes()                     los lotes con sus cabezas
    ingredientes()              los ingredientes con %MS y precio
    consumos(desde, hasta)      kg descargados por lote y por ingrediente
    precios()                   OPCIONAL: [{nombre, usd_tn}] en DÓLARES POR TONELADA de materia fresca, para valorizar la
                                comida. Solo lo que se sabe que está en esa unidad: un número de otra se propagaría como
                                costo real. Vacío si este tambo no usa esos precios; sin el método, solo la planilla.
    tablero()                   OPCIONAL: el tablero del mixer (ver abajo). Un proveedor que no lo tiene simplemente
                                no define el método y la pantalla lo avisa; no es un error.

El tablero es:

    proveedor    NOMBRE
    kpis         {vacas, leche_vaca, ms_vaca, conversion} tal como los informa el proveedor (None si no los da).
                 `conversion` es kg de LECHE por kg de MS, no sólidos: es la que muestra el portal del mixer.
    viajes       [{fecha, teorica, carga_real, descarga_real, alertas}] un renglón por día, kg. `alertas` es la
                 cantidad de alertas de ese día, o None si el proveedor no las pudo dar.
    operarios    {puntaje, porcentajes: {bien, regular, mal}, lista: [{nombre, puntaje, resultado, cargas,
                 descargas}]} o None
    avisos       qué bloque no se pudo leer y por qué (lista de textos)

Cada implementación traduce lo suyo a estas claves comunes. Un lote es:

    lote              nombre, y CLAVE del mapeo (es lo que ve el tambo)
    id                id interno del proveedor
    cabezas           cabezas declaradas en el lote
    kg_ms_cabeza      kg de materia seca por cabeza y por día
    categoria         nombre de la categoría ("Ordeñe", "Secas", "Preparto"…)
    indice_ordene     a qué NÚMERO de grupo del sistema de ordeñe dice el
                      proveedor que corresponde este lote. Vale oro: es el mapeo
                      declarado por el propio tambo, no una adivinanza nuestra.
                      None si no lo declararon.
    activo            si el lote se está alimentando de verdad (ver `haasten.py`)
    pct_alimentacion  fracción de la ración que se entrega realmente

Un ingrediente es `{nombre, ms_pct, precio, stock}`, con `precio = None` cuando
el proveedor no lo tiene cargado — NUNCA 0, que se propagaría como un costo real.
"""

# Proveedor de cada tambo. Se puede declarar acá (código) o desde la página
# "⚙ Configuración" (ver `configuracion_tambo.py`) — lo de la UI manda si
# está cargado, esto queda como respaldo para lo que todavía no se configuró.
#
# San José usa MixerOne, no Haasten — declararlo acá evita que caiga al
# defecto y termine comparando sus grupos contra el mixer de OTRO tambo
# (ver proveedores/mixerone.py: cada tambo apunta a SU cuenta y SU establecimiento de MixerOne,
# cargados en ⚙ Configuración › Alimentación; sin establecimiento informa el motivo, nunca datos
# de otro tambo).
POR_TAMBO: dict[str, str] = {"san_jose": "mixerone"}
POR_DEFECTO = "haasten"

_MODULOS = {"haasten": "haasten", "mixerone": "mixerone", "delpro": "delpro"}


def de(tambo: str):
    """El módulo proveedor que le toca a un tambo."""
    import configuracion_tambo
    nombre = configuracion_tambo.config_de(tambo).get("sistema_alimentacion") \
        or POR_TAMBO.get(tambo, POR_DEFECTO)
    modulo = _MODULOS.get(nombre)
    if modulo is None:
        raise ValueError(f"Proveedor de alimentación desconocido: {nombre!r}")
    import importlib
    mod = importlib.import_module(f".{modulo}", __name__)
    # MixerOne puede tener VARIOS establecimientos en la misma cuenta: el proveedor se liga al tambo.
    return mod.para(tambo) if modulo == "mixerone" else mod
