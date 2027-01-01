# -*- coding: utf-8 -*-
"""Configuración de un tambo, editable desde la página "⚙ Configuración".

Consolida en una sola pantalla lo que hoy vive repartido: conexión a la base
(`tambos.py`), tipo de sala, y hardware/proveedores opcionales que hasta ahora
no tenían dónde declararse (cámara BCS, sistema de actividad, caudalímetro,
usina láctea, proveedor de alimentación). NO reemplaza `tambos.py`: un tambo
tiene que existir ahí primero (id, database, rebaños) — esto sólo agrega
overrides opcionales para un tambo ya declarado. Ver `tambos._config_manual`.

CONTRASEÑA: a diferencia del resto de la app (que nunca guarda contraseñas en
archivo, sólo variables de entorno — ver `tambos.py`), ACÁ SÍ se guarda en
este JSON. Fue una decisión explícita del tambo (2026-07-28): la comodidad de
cargar todo desde una sola pantalla pesó más que la regla general. El archivo
queda igual fuera de git (ver `.gitignore`), como `sala_convencional.json` o
`parametros_reproductivos.json`. Lo mismo vale para las del NVR de cámaras, la de
MixerOne (`mixerone_contrasena`) y la de La Serenísima (`laser_contrasena`), las dos
a pedido del 07/12/2026: ninguna vuelve al navegador.

`lados`/`puestos_por_lado`/`ventana_vivo_min` de una sala convencional NO se
duplican acá: siguen viviendo en `sala_convencional.json`/`configuracion()` —
la página de Configuración los lee y guarda ahí directo, para no tener dos
fuentes de verdad para lo mismo.
"""
import json
import math
import os
import re
import threading
import urllib.parse

import comunes

_RUTA = os.path.join(os.path.dirname(__file__), "configuracion_tambos.json")
_lock = threading.Lock()

SISTEMAS_ACTIVIDAD = ["sin_sistema", "delaval_am2", "delaval_ba", "scr", "nedap"]
SISTEMAS_ACTIVIDAD_LABEL = {
    "sin_sistema": "Sin sistema", "delaval_am2": "Delaval AM2", "delaval_ba": "Delaval BA",
    "scr": "SCR", "nedap": "Nedap",
}
# "delpro" no es un caudalímetro: es el ORIGEN de las cargas cuando el tambo las toma de los
# despachos cargados en DelPro (menú Leche > Despachos de leche, ver despachos_delpro.py) en vez
# del caudalímetro. Vive en este mismo campo porque es la misma pregunta -- ¿de dónde salen las
# cargas de leche? -- y así no se agrega un segundo selector que pueda contradecir al primero.
# "planilla" tampoco: es lo que el tambo carga en LactIA por Excel o a mano (ver despachos_planilla.py).
CAUDALIMETROS = ["sin_caudalimetro", "cicla", "haasten", "delpro", "planilla"]
CAUDALIMETROS_LABEL = {
    "sin_caudalimetro": "Sin caudalímetro", "cicla": "CICLA", "haasten": "Haasten (todavía sin conectar)",
    "delpro": "DelPro (despachos cargados en DelPro)", "planilla": "Planilla o carga manual",
}
USINAS_LACTEAS = ["sin_datos", "la_serenisima", "planilla"]
USINAS_LACTEAS_LABEL = {"sin_datos": "Sin datos", "la_serenisima": "La Serenísima",
                        "planilla": "Planilla de control (Excel o a mano)"}

# Mismos ids que espera `proveedores.de()` (ver proveedores/__init__.py).
SISTEMAS_ALIMENTACION = ["haasten", "delpro", "mixerone"]
SISTEMAS_ALIMENTACION_LABEL = {"haasten": "Haasten", "delpro": "DelPro", "mixerone": "Mixerone"}

# Qué hacer con los precios de los alimentos de MixerOne, que vienen sin unidad: tomarlos como dólares por tonelada o no
# usarlos. None = lo confirmado para el tambo (ver proveedores/mixerone.py, `usa_precios_en_usd_tn`).
PRECIOS_MIXERONE = ["usd_tn", "no"]

# De dónde salen primero la grasa, la proteína y la lactosa de la conversión (ver composicion_leche.py). Si a la elegida
# le falta el dato, se usan las otras.
SOLIDOS_FUENTES = ["control", "usina", "manual"]
SOLIDOS_FUENTES_LABEL = {"control": "Control lechero (cada vaca)", "usina": "Usina (leche entregada)",
                         "manual": "Cargados a mano"}

# Mismos ids que espera `tambos.tipo_sala()`. "robot" queda afuera: no hay
# instalación real todavía contra la cual verificar el esquema (ver salas/).
SALAS = ["rotativa", "convencional"]
SALAS_LABEL = {"rotativa": "Rotativa", "convencional": "Convencional (espina de pescado)"}

# None/"" en cualquiera de estos campos = "no lo pisa, usa lo de tambos.py o
# el defecto de cada módulo". Es la clave de que esta config sea de puro
# OVERRIDE opcional, nunca obligatoria.
#
# `ruta_toros` y `ruta_precios` apuntan a los dos Excel que el tambo mantiene a
# mano porque su contenido NO ESTÁ EN NINGÚN SISTEMA CONECTADO:
#   ruta_toros    catálogo genético de los padres del rodeo. DelPro no lo tiene
#                 (`PedigreeIndex` está todo en 0.0 y `GeneticValue` vacío: este
#                 rodeo no tiene genotipado), así que sale del proveedor de
#                 genética. Ver genetica.py.
#   ruta_precios  precios de los insumos y de la leche. Los 70 ingredientes de
#                 Haasten tienen `price: 0` y la usina publica solo datos
#                 físicos. Es lo que habilita el costo y los litros libres.
#                 Ver precios_alimentos.py.
# Las dos aceptan un ARCHIVO o una CARPETA (ahí se buscan los nombres por
# defecto). Vacío = usar el directorio de la app, que es el comportamiento de
# siempre. No se valida al guardar: el tambo puede querer dejar la ruta puesta
# antes de copiar el archivo, y bloquear el guardado por eso sería molesto sin
# necesidad — la pantalla informa el estado con `estado_rutas()`.
_CAMPOS_TEXTO = ("nombre", "ip", "usuario", "contrasena", "base_datos", "ruta_toros", "ruta_precios",
                 "sensehub_ip", "nvr_ip", "nvr_usuario", "nvr_contrasena", "nvr_plantilla",
                 # De dónde salió el precio de la leche / el dólar cargado ("OCLA SEP/2026", "DolarHoy · oficial
                 # (venta) · 09/11/26 01:03"): texto libre que se muestra junto al valor. Vacío si se cargó a mano.
                 "precio_leche_origen", "tipo_cambio_origen",
                 # La cuenta de MixerOne de este tambo y el número de SU establecimiento (ver proveedores/mixerone.py).
                 # Vacío = las variables de entorno del servidor, como antes.
                 "mixerone_usuario", "mixerone_contrasena", "mixerone_cliente",
                 # La cuenta de La Serenísima de este tambo y SU número allá (ver laserenisima.conexion). Mismo criterio.
                 "laser_usuario", "laser_contrasena", "laser_tambo",
                 # La cuenta del caudalímetro (Milky / CICLA) de este tambo (ver cicla.conexion). Mismo criterio.
                 "milky_usuario", "milky_contrasena")
# El establecimiento es el número que MixerOne le pone («623»), no su nombre. El de La Serenísima también es un número:
# va dentro de la dirección que se pide, así que solo cifras.
_RE_MIXERONE_CLIENTE = re.compile(r"[0-9]{1,10}")
_RE_LASER_TAMBO = _RE_MIXERONE_CLIENTE
# El nombre de la base va DENTRO de la cadena de conexión (`DATABASE=...;`): un
# `;` o un `=` colado ahí agregaría atributos de conexión que nadie pidió. Se
# acepta solo lo que SQL Server permite en un nombre común.
_RE_BASE_DATOS = re.compile(r"[A-Za-z0-9_.\-]{1,128}")
_CAMPOS_BOOL = ("tiene_bcs", "tiene_podal")
_CAMPOS_FLOAT = ("factor_kg_litros", "precio_leche", "tipo_cambio", "solidos_grasa", "solidos_proteina",
                 "solidos_lactosa", "bcs_tolerancia")
# Porcentajes posibles en leche de vaca: fuera de esto casi siempre se cargó en g/L (36 en vez de 3,6).
_RANGOS = {"solidos_grasa": ("La grasa", 1.5, 8), "solidos_proteina": ("La proteína", 2, 6),
           "solidos_lactosa": ("La lactosa", 3, 6)}
# Margen del score corporal alrededor del objetivo, en puntos de score (ver `salud.evaluar_bcs`).
BCS_TOLERANCIA_MIN, BCS_TOLERANCIA_MAX = 0.05, 1
# El precio de la leche y el dólar, además, tienen que ser mayores que cero (0 no es "gratis": es un dato que falta).
_POSITIVOS = {
    "precio_leche": "el precio por litro tiene que ser mayor que cero; dejalo vacío para usar el de la planilla de precios",
    "tipo_cambio": "el tipo de cambio tiene que ser mayor que cero; dejalo vacío para usar el de la planilla de precios",
}
_CAMPOS_ENUM = {
    "sistema_actividad": SISTEMAS_ACTIVIDAD,
    "caudalimetro": CAUDALIMETROS,
    "usina_lactea": USINAS_LACTEAS,
    "sistema_alimentacion": SISTEMAS_ALIMENTACION,
    "sala": SALAS,
    "precios_mixerone": PRECIOS_MIXERONE,
    "solidos_fuente": SOLIDOS_FUENTES,
}

# Campos enteros simples (no enum, no texto). Ninguno de estos sale de DDM
# (DelPro no tiene noción de personal ni de arreo), los carga el tambo acá:
#   personas   cuántas personas participan del ordeño -> "vacas por persona"
#   arreo_min  minutos que lleva arrear el rodeo desde su corral hasta el
#              corral de espera, POR SESIÓN (el tambo es estabulado, no hay
#              pastoreo). Es tiempo en que la vaca ya salió del corral pero
#              todavía no entró a la sala, así que no hay ningún registro en
#              la base: sin este dato las "horas/día en ordeño" quedan
#              subestimadas. Ver Rendimiento Sala.
#   umbral_prep_s  objetivo, en segundos, del tramo que va de la vaca entrando
#              a la sala hasta que empieza a bajar la leche. NO tiene un valor
#              universal: en la rotativa DelPro marca 90s y ahi se mide la
#              colocacion de la pezonera; en una sala convencional la vaca se
#              identifica AL ENTRAR, asi que el mismo tramo incluye la caminata
#              y la espera en el puesto y la mediana real esta en minutos (281s
#              en La Martina). Por eso lo pone el tambo y no el codigo: elegirlo
#              nosotros seria calificar a la sala contra si misma. Vacio = el
#              componente no se puntua. Ver `salas.convencional.UMBRAL_PREP_S`.
#   tol_cambio_rodeo_s / tol_mangada_s / tol_arranque_s  (sala convencional) cuantos
#              segundos SIN NINGUNA vaca ordenandose se toleran al cambiar de rodeo, dentro
#              de un rodeo (entre mangadas) y hasta tener 8 vacas ordenandose a la vez al
#              arrancar. Lo que pasa de ahi es exceso y baja el puntaje de tiempos muertos.
#              Vacio = los valores por defecto (180 / 120 / 180 s), que salen de los p75
#              medidos en San Jose. Ver `salas.convencional._tolerancias`.
#   pesos_rutina  cuanto pesa cada componente en la nota de rutina de ESTE tambo,
#              {componente: 0-100} con el juego completo de su sala. Vacio = los de
#              fabrica de la sala. Se carga con el objetivo y las tolerancias en
#              ⚙ Configuracion › Calificacion de ordeño (ver `calificacion.py`).
#   top_atencion  cuantas vacas listar en las tarjetas "Atencion" (clasico y
#              experimental) de Salud del rodeo. Vacio = 15 (salud.TOP_ATENCION).
#              Es un techo de PANTALLA, no cambia el calculo: subirlo no hace
#              el indice mas preciso, solo muestra mas candidatas de la misma
#              lista ya ordenada. Se puso configurable porque un rodeo grande
#              con muchos casos reales se queda corto con 15 fijas.
#   ordenos_dia  cuantos ordenes por dia hace el tambo (2 o 3). Sirve para
#              saber que dias estan INCOMPLETOS y sacarlos de las estadisticas
#              que promedian por dia: la copia de la base corta a mitad de un
#              dia, y ese dia a medias entraba al promedio con el mismo peso
#              que uno entero y lo tiraba abajo (medido en produccion el
#              31/08/2026: el 25/08 tenia UNA sesion de 68 min contra los
#              13,1-14,0 h de un dia normal). Un dia con menos sesiones que
#              este numero no se promedia -- se cuenta aparte y se avisa.
#              NO se deduce de `CMSGroupMilkSetting.NumberOfMilkings`: lo pone
#              el tambo, que es quien sabe su rutina. Vacio = no se filtra
#              nada (mismo comportamiento que antes de que esto existiera).
#   hora_cambio_dia  a que hora empieza el dia del tambo (0 a 23). Vacio = la que
#              tiene DelPro (`FarmSetting.DayshiftHour`). Ver `dia_tambo.py`.
_CAMPOS_INT = ("puerto", "personas", "arreo_min", "umbral_prep_s", "top_atencion",
               "tol_cambio_rodeo_s", "tol_mangada_s", "tol_arranque_s",
               "ordenos_dia", "hora_cambio_dia", "nvr_puerto", "camara_seg_antes", "camara_seg_despues")

# Cámaras del NVR para revisar en video lo que marcó "Rutina de ordeño" (hasta
# MAX_CAMARAS, un NVR de 16 canales es lo típico). UN SOLO grabador para todas
# (confirmado con el tambo, 2026-09-06): la conexión (ip/puerto/usuario/
# contraseña) se carga UNA vez en `nvr_*`, y cada cámara de la lista es sólo
# {nombre, canal} -- el sector que cubre y el número de canal en el NVR. Antes
# cada cámara guardaba su propia URL completa; con un solo grabador eso era
# repetir las mismas credenciales 16 veces (cambiar la contraseña del NVR
# implicaba editar 16 filas). Ver `plantilla_camara`.
MAX_CAMARAS = 16

# Formato RTSP estándar de los NVR Dahua (y muchos compatibles/OEM) para pedir
# la grabación de un canal en un rango de fecha/hora. {INICIO}/{FIN} los pone
# el frontend al hacer click (ver construirLinkCamara en index.html, formato
# AAAA_MM_DD_HH_MM_SS que exige Dahua). NO ESTÁ VALIDADO CONTRA HARDWARE REAL
# todavía (el tambo no tenía el NVR instalado al escribir esto) -- es el punto
# de partida documentado, editable por el tambo en `nvr_plantilla` si su
# modelo/firmware exacto necesita otra sintaxis.
NVR_PLANTILLA_DEFECTO = (
    "rtsp://{USUARIO}:{CONTRASENA}@{IP}:{PUERTO}/cam/playback?"
    "channel={CANAL}&subtype=0&starttime={INICIO}&endtime={FIN}"
)

# Ventana alrededor del click para pedirle al NVR (ver {INICIO}/{FIN} arriba):
# cuántos segundos ANTES y DESPUÉS del momento exacto se trae. Editable por
# tambo (⚙ Configuración → 🎥 Cámaras) porque es una cuestión de gusto/uso, no
# algo que el código pueda saber de antemano -- "antes" para no arrancar
# después de que ya pasó el evento, "después" para ver cómo sigue.
CAMARA_SEG_ANTES_DEFECTO = 10
CAMARA_SEG_DESPUES_DEFECTO = 300

DEFAULT = {
    "nombre": None, "ip": None, "puerto": None, "usuario": None, "contrasena": None,
    "base_datos": None,
    "tiene_bcs": False, "tiene_podal": False,
    "sistema_actividad": "sin_sistema",
    "caudalimetro": "sin_caudalimetro",
    "usina_lactea": "sin_datos",
    # Verdadero desde que alguien guarda la usina: antes, «sin_datos» podía estar escrito sin que nadie lo eligiera.
    "usina_elegida": False,
    # La Serenísima de este tambo (⚙ Configuración › Usina láctea). None = variables LASER_USUARIO / LASER_PASSWORD
    # del servidor y, en La Ponderosa, su número (ver laserenisima.TAMBOS_CONOCIDOS).
    "laser_usuario": None, "laser_contrasena": None, "laser_tambo": None,
    # El caudalímetro de este tambo (⚙ Configuración › Caudalímetro). None = MILKY_USUARIO / MILKY_PASSWORD del servidor.
    "milky_usuario": None, "milky_contrasena": None,
    "sistema_alimentacion": None,
    "sala": None,
    "personas": None,
    "arreo_min": None,
    "umbral_prep_s": None,
    "tol_cambio_rodeo_s": None,
    "tol_mangada_s": None,
    "tol_arranque_s": None,
    "pesos_rutina": None,
    "top_atencion": None,
    # Score corporal: ± alrededor del objetivo (Salud del rodeo › Condición corporal). None = los límites de DelPro.
    "bcs_tolerancia": None,
    "ordenos_dia": None,
    "hora_cambio_dia": None,
    "ruta_toros": None,
    "ruta_precios": None,
    # IP del controlador SenseHub/Allflex en la red del tambo (ver
    # `sensehub.py`). Va acá y no como constante porque CAMBIA: los dos tambos
    # mirados tenían una IP distinta en el caché de 2025 que hoy. El usuario y
    # la contraseña NO se guardan acá: van por variable de entorno
    # (`SENSEHUB_USER_<TAMBO>` / `SENSEHUB_PWD_<TAMBO>`).
    "sensehub_ip": None,
    # Conexión al NVR de cámaras (ver el comentario de MAX_CAMARAS arriba).
    # `nvr_plantilla` vacío = usar NVR_PLANTILLA_DEFECTO.
    "nvr_ip": None, "nvr_puerto": None, "nvr_usuario": None, "nvr_contrasena": None,
    "nvr_plantilla": None,
    "camara_seg_antes": None, "camara_seg_despues": None,
    "camaras": [],
    # Litros por kg de DelPro para el "Balance de leche" (ver balance_leche.py).
    # None = el defecto medido (balance_leche.FACTOR_DEFECTO). El rango válido lo
    # controla balance_leche.guardar_factor.
    "factor_kg_litros": None,
    # Precio de la leche en $ por litro. Si está cargado MANDA sobre el de la planilla de precios (que suele venir
    # marcado ESTIMADO) en todo lo que valúa leche: Balance de leche, Alimentación, Rentabilidad, informe de RCS.
    # None = se usa la planilla, como siempre. Ver precios_alimentos.aplicar_precio_leche.
    "precio_leche": None,
    "precio_leche_origen": None,
    # Dólar ($ por US$) para todo lo que la planilla de precios convierte de dólares (insumos en USD/tonelada y la
    # leche en USD/litro). Si está cargado MANDA sobre el de la planilla; None = el de la planilla. Ver
    # precios_alimentos.aplicar_tipo_cambio. Se puede traer de DolarHoy desde la pantalla (cotizaciones_externas).
    "tipo_cambio": None,
    "tipo_cambio_origen": None,
    # MixerOne de este tambo (⚙ Configuración › Alimentación). None = variables MIXERONE_USUARIO / MIXERONE_PASSWORD /
    # MIXERONE_CLIENTE_<TAMBO> del servidor.
    "mixerone_usuario": None, "mixerone_contrasena": None, "mixerone_cliente": None,
    # Ver PRECIOS_MIXERONE arriba.
    "precios_mixerone": None,
    # Grasa, proteína y lactosa de la conversión: ver SOLIDOS_FUENTES. Los tres porcentajes son los «cargados a mano».
    "solidos_fuente": "control", "solidos_grasa": None, "solidos_proteina": None, "solidos_lactosa": None,
}

# Nombres que se buscan cuando la ruta configurada es una CARPETA. Los de toros
# son varios a propósito y en este orden (ver genetica.RUTAS).
ARCHIVOS_TOROS = ("Toros.xlsx", "Padres_del_rodeo.xlsx")
ARCHIVOS_PRECIOS = ("Precios_alimentos.xlsx",)


def _leer() -> dict:
    return comunes.leer_json(_RUTA)


def guardada(tambo_id: str) -> dict:
    """Lo cargado de ese tambo tal como está en el archivo, sin valores por defecto."""
    return _leer().get(tambo_id) or {}


def quitar(tambo_id: str) -> None:
    """Saca lo cargado de un tambo borrado (antes lo copió `tambos_borrado`)."""
    with _lock:
        todo = _leer()
        if todo.pop(tambo_id, None) is not None:
            with open(_RUTA, "w", encoding="utf-8") as f:
                json.dump(todo, f, ensure_ascii=False, indent=1)


def config_de(tambo_id: str) -> dict:
    """Config guardada del tambo, con los valores por defecto ya puestos.
    Todo en None/False = "no hay override", el llamador cae a tambos.py."""
    guardado = _leer().get(tambo_id) or {}
    return {**DEFAULT, **guardado}


def plantilla_camara(tambo_id: str, canal) -> str | None:
    """Plantilla de link de la cámara de UN canal, con {IP}/{PUERTO}/
    {USUARIO}/{CONTRASENA}/{CANAL} ya reemplazados por los datos del NVR y
    {INICIO}/{FIN} todavía literales -- esos los pone el frontend con la
    fecha/hora del punto donde se hizo click (ver construirLinkCamara en
    index.html). None si el tambo todavía no cargó los datos del NVR, o si
    esta cámara no tiene canal asignado (fila a medio cargar).

    Usuario/contraseña se url-encodean: van dentro de un `rtsp://usuario:
    contraseña@...` y un `@` o `:` sueltos en la contraseña romperían la URL."""
    if canal is None:
        return None
    cfg = config_de(tambo_id)
    if not cfg.get("nvr_ip"):
        return None
    plantilla = cfg.get("nvr_plantilla") or NVR_PLANTILLA_DEFECTO
    reemplazos = {
        "{IP}": cfg["nvr_ip"],
        "{PUERTO}": str(cfg.get("nvr_puerto") or 554),
        "{USUARIO}": urllib.parse.quote(cfg.get("nvr_usuario") or "", safe=""),
        "{CONTRASENA}": urllib.parse.quote(cfg.get("nvr_contrasena") or "", safe=""),
        "{CANAL}": str(canal),
    }
    for clave, valor in reemplazos.items():
        plantilla = plantilla.replace(clave, valor)
    return plantilla


def _resolver(ruta, nombres, dir_defecto) -> list:
    """Rutas de archivo a usar, en orden de prioridad.

    Acepta las tres formas en que alguien puede llenar el campo, sin obligarlo a
    saber cuál esperamos:
      * un ARCHIVO           -> ese archivo primero, y después los de siempre
                                (así se puede agregar un catálogo sin perder los
                                que ya estaban)
      * una CARPETA          -> los `nombres` que existan ahí
      * vacío / inexistente  -> los `nombres` del directorio de la app
    Devuelve solo rutas que EXISTEN, sin repetir.
    """
    salida = []
    if ruta:
        ruta = os.path.expanduser(os.path.expandvars(str(ruta).strip()))
        if os.path.isdir(ruta):
            salida += [os.path.join(ruta, n) for n in nombres]
        elif ruta:
            salida.append(ruta)
    salida += [os.path.join(dir_defecto, n) for n in nombres]
    vistas, out = set(), []
    for r in salida:
        real = os.path.abspath(r)
        if real not in vistas and os.path.exists(real):
            vistas.add(real)
            out.append(real)
    return out


def rutas_toros(tambo_id: str, dir_defecto: str = None) -> list:
    """Catálogos de toros a leer, en orden (el primero que traiga un toro gana)."""
    cfg = config_de(tambo_id)
    return _resolver(cfg.get("ruta_toros"), ARCHIVOS_TOROS,
                      dir_defecto or os.path.dirname(__file__))


def ruta_precios(tambo_id: str, dir_defecto: str = None):
    """Planilla de precios a leer, o None si no hay ninguna."""
    cfg = config_de(tambo_id)
    encontradas = _resolver(cfg.get("ruta_precios"), ARCHIVOS_PRECIOS,
                             dir_defecto or os.path.dirname(__file__))
    return encontradas[0] if encontradas else None


def estado_rutas(tambo_id: str) -> dict:
    """Qué archivos se van a usar de verdad, para mostrarlo en la pantalla de
    configuración. Se informa lo CONFIGURADO y lo ENCONTRADO por separado: una
    ruta escrita con un error de tipeo cae en silencio a los archivos por
    defecto, y sin verlo al lado uno cree que está usando la carpeta nueva."""
    cfg = config_de(tambo_id)
    toros = rutas_toros(tambo_id)
    precios = ruta_precios(tambo_id)
    return {
        "toros": {
            "configurada": cfg.get("ruta_toros"),
            "existe": bool(cfg.get("ruta_toros")) and os.path.exists(
                os.path.expanduser(os.path.expandvars(str(cfg["ruta_toros"]).strip()))),
            "archivos": [os.path.basename(r) for r in toros],
            "rutas": toros,
        },
        "precios": {
            "configurada": cfg.get("ruta_precios"),
            "existe": bool(cfg.get("ruta_precios")) and os.path.exists(
                os.path.expanduser(os.path.expandvars(str(cfg["ruta_precios"]).strip()))),
            "archivo": os.path.basename(precios) if precios else None,
            "ruta": precios,
        },
    }


def limpiar(tambo_id: str, datos: dict) -> dict:
    """Lo que `guardar` escribiría, ya validado y sin escribirlo (ValueError si algo está mal)."""
    entrantes = {}
    for clave, valor in (datos or {}).items():
        if clave in _CAMPOS_TEXTO:
            entrantes[clave] = (str(valor).strip() or None) if valor is not None else None
            if clave == "nombre" and entrantes[clave] and (len(entrantes[clave]) > 60
                                                           or any(c in "<>" or c < " " for c in entrantes[clave])):
                raise ValueError("El nombre del tambo va de hasta 60 caracteres, sin «<» ni «>».")
            if clave == "base_datos" and entrantes[clave] and not _RE_BASE_DATOS.fullmatch(entrantes[clave]):
                raise ValueError(f"Nombre de base inválido: {entrantes[clave]!r} (solo letras, números, "
                                 "guion, guion bajo y punto).")
            if clave == "mixerone_cliente" and entrantes[clave] and not _RE_MIXERONE_CLIENTE.fullmatch(entrantes[clave]):
                raise ValueError(f"El establecimiento de MixerOne es un número (por ejemplo 623), no {entrantes[clave]!r}. "
                                 "Tocá «Ver establecimientos» para ver el de cada uno.")
            if clave == "laser_tambo" and entrantes[clave] and not _RE_LASER_TAMBO.fullmatch(entrantes[clave]):
                raise ValueError(f"El tambo de La Serenísima es un número (por ejemplo 1565), no {entrantes[clave]!r}.")
        elif clave in _CAMPOS_INT:
            if valor in (None, ""):
                entrantes[clave] = None
            else:
                try:
                    entrantes[clave] = int(valor)
                except (TypeError, ValueError):
                    raise ValueError(f"Valor inválido para {clave}: {valor!r} (se espera un entero)")
                if clave == "hora_cambio_dia" and not 0 <= entrantes[clave] <= 23:
                    raise ValueError("La hora en que empieza el día va de 0 a 23.")
        elif clave in _CAMPOS_FLOAT:
            if valor in (None, ""):
                entrantes[clave] = None
            else:
                try:
                    numero = float(str(valor).replace(",", "."))
                except (TypeError, ValueError):
                    raise ValueError(f"Valor inválido para {clave}: {valor!r} (se espera un número)")
                if not math.isfinite(numero):
                    raise ValueError(f"Valor inválido para {clave}: {valor!r} (se espera un número finito)")
                if clave in _POSITIVOS and numero <= 0:
                    raise ValueError(f"Valor inválido para {clave}: {valor!r} ({_POSITIVOS[clave]})")
                if clave == "bcs_tolerancia" and not BCS_TOLERANCIA_MIN <= numero <= BCS_TOLERANCIA_MAX:
                    raise ValueError("La tolerancia del score corporal va de 0,05 a 1 punto.")
                if clave in _RANGOS:
                    nombre, minimo, maximo = _RANGOS[clave]
                    if not minimo <= numero <= maximo:
                        desde, hasta = (f"{n:g}".replace(".", ",") for n in (minimo, maximo))
                        raise ValueError(f"{nombre} va en porcentaje, entre {desde} y {hasta} (por ejemplo 3,7): "
                                         f"llegó {valor}.")
                entrantes[clave] = numero
        elif clave in _CAMPOS_BOOL:
            entrantes[clave] = bool(valor)
        elif clave in _CAMPOS_ENUM:
            opciones = _CAMPOS_ENUM[clave]
            if valor not in opciones and not (valor is None and
                                              clave in ("sistema_alimentacion", "sala", "precios_mixerone")):
                raise ValueError(f"Valor inválido para {clave}: {valor!r} (opciones: {opciones})")
            entrantes[clave] = valor
        elif clave == "camaras":
            if not isinstance(valor, list):
                raise ValueError(f"Valor inválido para camaras: {valor!r} (se espera una lista)")
            if len(valor) > MAX_CAMARAS:
                raise ValueError(f"Máximo {MAX_CAMARAS} cámaras (llegaron {len(valor)})")
            limpias = []
            for cam in valor:
                if not isinstance(cam, dict):
                    raise ValueError(f"Cámara inválida: {cam!r} (se espera {{nombre, canal}})")
                nombre = str(cam.get("nombre") or "").strip()
                canal_crudo = cam.get("canal")
                try:
                    canal = int(canal_crudo) if canal_crudo not in (None, "") else None
                except (TypeError, ValueError):
                    raise ValueError(f"Canal inválido para la cámara {nombre!r}: {canal_crudo!r}")
                if nombre or canal is not None:   # una fila vacía de la UI no se guarda
                    limpias.append({"nombre": nombre, "canal": canal})
            entrantes[clave] = limpias
        elif clave == "pesos_rutina":
            import calificacion   # adentro: calificacion lee de este módulo, y la sala depende del tambo
            entrantes[clave] = calificacion.validar_pesos(tambo_id, valor)
        # claves desconocidas: se ignoran (URL manual mal armada no rompe nada)
    return entrantes


def guardar(tambo_id: str, datos: dict) -> dict:
    """Guarda (mergea) la config del tambo. Ignora claves desconocidas en vez
    de fallar; valida los enum y el puerto."""
    actual = config_de(tambo_id)
    entrantes = limpiar(tambo_id, datos)
    if "usina_lactea" in entrantes:
        entrantes["usina_elegida"] = True
    nueva = {**actual, **entrantes}
    if {"solidos_fuente", "solidos_grasa", "solidos_proteina", "solidos_lactosa"} & set(entrantes):
        grasa, proteina = nueva.get("solidos_grasa"), nueva.get("solidos_proteina")
        if (grasa is None) != (proteina is None) or (grasa is None and nueva.get("solidos_lactosa") is not None):
            raise ValueError("Cargá la grasa y la proteína juntas (la lactosa es opcional, pero sola no sirve).")
        if nueva.get("solidos_fuente") == "manual" and grasa is None:
            raise ValueError("Para usar los valores cargados a mano hacen falta la grasa y la proteína.")
    with _lock:
        todo = _leer()
        todo[tambo_id] = nueva
        with open(_RUTA, "w", encoding="utf-8") as f:
            json.dump(todo, f, ensure_ascii=False, indent=1)
    return nueva
