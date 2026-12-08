# -*- coding: utf-8 -*-
"""Tablero de Diagnóstico: los indicadores del tambo en una sola pantalla.

QUÉ ES. Una portada con tarjetas semáforo. Cada tarjeta muestra un número que
la aplicación YA CALCULA en alguna de sus pantallas, lo pinta de verde a rojo
según los umbrales que fijó el tambo, y lleva de un clic a la pantalla donde
está el detalle, con el último mes ya seleccionado.

NO CALCULA NADA NUEVO, y es a propósito. Cada indicador declara de qué caché
sale su valor, y ese caché es el mismo que alimenta la pantalla de origen. Si el
tablero recalculara por su cuenta, dos pantallas podrían mostrar números
distintos del mismo indicador —que es la peor falla posible en un tablero— y
además nueve consultas pesadas al abrir la portada dejarían la aplicación
inusable con la memoria que tiene esta instalación.

CÓMO SE AGREGA UN INDICADOR NUEVO: una entrada en `INDICADORES`. Nada más. El
endpoint, el semáforo, la pantalla de configuración y la navegación salen todos
de lo que la entrada declara. Si agregar uno obliga a tocar otro archivo, el
registro está mal diseñado.

EL SEMÁFORO. Cada indicador declara `verde` y `rojo` —los dos valores entre los
que interpola— y una `direccion`:

    "bajo_mejor"  el costo por litro: verde 150, rojo 250
    "alto_mejor"  la calificación de rutina: verde 85, rojo 60

O sea que `verde` NO es siempre el número más chico: es el valor que se pinta
verde. Así el tambo carga los umbrales pensando en su significado y no en la
aritmética. Entre los dos, el color pasa por naranja de forma continua.

DOS COSAS QUE UNA TARJETA NUNCA DEBE HACER, y por eso están resueltas acá:

  * INVENTAR UN VALOR. Si el dato no está —falta la planilla de precios, el
    caché todavía no se calentó, el tambo no tiene sensores IoT— la tarjeta dice
    qué falta y en gris. Nunca un 0, que en un semáforo se pinta de un color y
    se lee como una medición.
  * TAPAR AL RESTO. Cada indicador se resuelve por separado y con su propio
    try/except: que falte la planilla de precios no puede dejar el tablero en
    blanco.
"""
import datetime
import json
import os
import threading
from html import escape as _esc

# Umbrales por tambo. Fuera de git como el resto del estado propio de cada
# instalación (`metas_reproductivas.json`, `conciliacion_grupos.json`): los
# umbrales de un tambo no son los de otro, y el del servidor de producción no
# tiene por qué venir de la PC de desarrollo.
_RUTA = os.path.join(os.path.dirname(__file__), "tablero_umbrales.json")
_lock = threading.Lock()

# --- Registro de indicadores -------------------------------------------------
# Campos de cada entrada:
#   clave       identificador estable; es la clave con la que se guardan los
#               umbrales del tambo, así que renombrarla pierde su configuración
#   nombre      cómo se muestra
#   unidad      sufijo del valor ("$/litro", "vacas", "%"...)
#   decimales   con cuántos se muestra
#   direccion   "alto_mejor" | "bajo_mejor"
#   verde/rojo  umbrales POR DEFECTO; el tambo los pisa desde Configuración.
#               Los dos en None = «sin límites de fábrica»: la tarjeta muestra el número
#               sin color hasta que el tambo carga los suyos (no se inventan umbrales)
#   fuente      de dónde sale el valor (ver `_FUENTES` en app.py)
#   pagina      a qué sección salta el clic
#   destino     texto de "ver el detalle"
#   ayuda       qué mide y de dónde sale, en criollo — se muestra en la tarjeta
#   grupo       para ordenar la pantalla de configuración
INDICADORES = [
    {
        "clave": "costo_litro",
        "nombre": "Costo de producción por litro",
        "unidad": "$/litro", "decimales": 0,
        "direccion": "bajo_mejor", "verde": 150, "rojo": 250,
        "fuente": "alimentacion", "pagina": "alimentacion", "tab": "libres",
        "destino": "Alimentación › Litros libres",
        "grupo": "Economía",
        "ayuda": ("Lo que cuesta el alimento por cada litro producido. Sale de la "
                  "planilla de precios del tambo; solo descuenta comida."),
    },
    {
        "clave": "litros_libres_pct",
        "nombre": "Litros libres",
        "unidad": "%", "decimales": 1,
        "direccion": "alto_mejor", "verde": 60, "rojo": 40,
        "fuente": "alimentacion", "pagina": "alimentacion", "tab": "libres",
        "destino": "Alimentación › Litros libres",
        "grupo": "Economía",
        "ayuda": ("Qué porcentaje de la producción queda después de pagar la "
                  "comida. Es el margen expresado en litros."),
    },
    {
        "clave": "conversion",
        "nombre": "Índice de conversión de alimento",
        "unidad": "kg sól./kg MS", "decimales": 3,
        "direccion": "alto_mejor", "verde": 0.16, "rojo": 0.13,
        "fuente": "alimentacion", "pagina": "alimentacion", "tab": "conversion",
        "destino": "Alimentación › Eficiencia de conversión",
        "grupo": "Alimentación",
        "ayuda": ("Kg de sólidos producidos por kg de materia seca consumida. Es "
                  "una relación física: no depende de los precios."),
    },
    {
        "clave": "conversion_lce",
        "nombre": "Eficiencia de alimento corregida por energía",
        "unidad": "kg LCE/kg MS", "decimales": 2,
        # SIN LÍMITES DE FÁBRICA, a propósito (06/12/2026): no hay una meta propia del tambo ni un número de
        # referencia verificado para esta unidad, y un semáforo con límites inventados se lee como un diagnóstico.
        # La tarjeta muestra el número sin color hasta que el tambo carga los suyos en ⚙ Configuración › Tablero.
        "direccion": "alto_mejor", "verde": None, "rojo": None,
        "fuente": "alimentacion", "pagina": "alimentacion", "tab": "conversion",
        "destino": "Alimentación › Eficiencia de conversión",
        "grupo": "Alimentación",
        "ayuda": ("Kg de leche corregida por energía (LCE, «ECM» en inglés) por kg de materia seca consumida. La LCE "
                  "cuenta la energía de la leche —grasa, proteína y lactosa— y no solo los sólidos. Es el mismo "
                  "cálculo del Índice de conversión, con otra forma de medir la leche. Sin colores hasta que se "
                  "carguen los límites en Configuración."),
    },
    {
        "clave": "conversion_leche",
        "nombre": "Leche por kg de materia seca",
        "unidad": "kg leche/kg MS", "decimales": 2,
        # Sin límites de fábrica, como la de energía: el tambo no tiene una meta cargada para esta unidad.
        "direccion": "alto_mejor", "verde": None, "rojo": None,
        "fuente": "alimentacion", "pagina": "alimentacion", "tab": "conversion",
        "destino": "Alimentación › Eficiencia de conversión",
        "grupo": "Alimentación",
        "ayuda": ("Kg de leche por kg de materia seca consumida: la misma cuenta que la «Conversión» de MixerOne. Entran "
                  "todas las vacas que dieron leche y no depende de la grasa ni de la proteína. Sin colores hasta que "
                  "se carguen los límites en Configuración."),
    },
    {
        "clave": "retraso_comida",
        "nombre": "Retraso de la primera comida",
        "unidad": "min", "decimales": 0,
        # Los umbrales salen de lo MEDIDO en La Ponderosa (1/10 al 9/11/2026), no de un manual: la primera comida cae
        # entre 06:55 y 07:15 (desvío de media hora) y los días tardíos (08:29 a 09:52, de 85 a 168 min sobre lo
        # habitual) son los que acompañaron bajas de producción. 60 min es el mismo corte que usa el diagnóstico de
        # baja (`veredicto_baja.ALIM_RETRASO_MIN`). Se ajustan por tambo desde ⚙ Configuración.
        "direccion": "bajo_mejor", "verde": 30, "rojo": 60,
        # Lleva a los OPERARIOS del mixer (18/11/2026): quien hace la primera comida es quien la atrasa, y ahí se ve día por día
        # a qué hora arrancó y quién, junto con la calificación y las alertas que detecta el mixer. El diagnóstico de baja
        # de producción (Consultas e IA) sigue siendo donde se mira el efecto sobre la leche.
        "fuente": "mixer", "pagina": "alimentacion", "tab": "operarios",
        "destino": "Alimentación › Operarios del mixer",
        "grupo": "Alimentación",
        "ayuda": ("Cuántos minutos se atrasó la primera comida del último día contra lo habitual de este tambo "
                  "(la mediana de los últimos 30 días). Sale del mixer; si se adelantó vale 0. Solo con MixerOne. "
                  "Toca para ver quién hizo cada primera comida y cómo califica a los operarios; el efecto en la "
                  "leche está en Consultas e IA › Diagnóstico de baja de producción."),
    },
    {
        "clave": "rutina_score",
        "nombre": "Calificación de la última rutina",
        "unidad": "/100", "decimales": 0,
        "direccion": "alto_mejor", "verde": 85, "rojo": 65,
        "fuente": "rutina", "pagina": "rutina",
        "destino": "Rutina de ordeño",
        "grupo": "Ordeño",
        "ayuda": ("Nota de la última rutina de ordeño completa, combinando "
                  "colocación, flujo, repasos y bimodalidad."),
    },
    # Las dos tarjetas de horas son la MISMA cuenta mirada de dos formas, y por
    # eso van juntas: sin la de al lado, cada una se lee mal. La de arriba dice
    # cuánto le lleva el ordeñe a UNA VACA; la de abajo, cuánto le consume al
    # TAMBO. Con seis rodeos, 2,8 h por vaca son unas 17 h de ordeñe en el día.
    {
        "clave": "horas_ordeno",
        "nombre": "Horas de ordeño por día — promedio por rodeo",
        "unidad": "h/día", "decimales": 1,
        # Punto de partida tomado de lo que ya tenía configurado La Ponderosa
        # (6 y 8), no de un manual. Como todos los umbrales del tablero, se
        # ajusta por tambo desde ⚙ Configuración.
        "direccion": "bajo_mejor", "verde": 6, "rojo": 8,
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala",
        "grupo": "Ordeño",
        "ayuda": ("Cuántas horas por día le lleva el ordeñe a una vaca de un rodeo "
                  "PROMEDIO: arreo + espera + ordeño, o sea el tiempo que está fuera "
                  "del corral sin comer ni descansar. Se suman las sesiones del día y "
                  "se promedia entre rodeos. NO es lo que trabaja la sala — para eso "
                  "está la tarjeta del total."),
    },
    {
        "clave": "horas_ordeno_total",
        "nombre": "Horas de ordeño por día — total de la sala",
        "unidad": "h/día", "decimales": 1,
        "direccion": "bajo_mejor", "verde": 12, "rojo": 18,
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala",
        "grupo": "Ordeño",
        "ayuda": ("Cuántas horas por día estuvo FUNCIONANDO la sala: la suma de "
                  "las sesiones de ordeño del día (inicio a fin de cada una), y "
                  "nada más. NO suma el arreo —pasa fuera de la sala, en paralelo "
                  "con el ordeñe de otro grupo— ni las permanencias de cada rodeo, "
                  "que se pisan entre sí y daban más de 24 h en un día. Para saber "
                  "cuánto tiempo está fuera del corral UNA vaca, mirá «promedio por "
                  "rodeo», que es otra pregunta. Es el mismo número que la tarjeta "
                  "«Horas/día en ordeño» de Rendimiento Sala. "
                  "Los días INCOMPLETOS no se promedian: la copia de la base corta a "
                  "mitad de un día y ese día a medias tiraba el número abajo. Un día "
                  "entra si tiene al menos los «ordeños por día» que carga el tambo "
                  "en ⚙ Configuración; el detalle de la tarjeta dice sobre cuántos "
                  "días promedió y cuántos dejó afuera."),
    },
    {
        "clave": "ordenos_hora",
        "nombre": "Vacas ordeñadas por hora",
        "unidad": "vacas/h", "decimales": 1,
        "direccion": "alto_mejor", "verde": 300, "rojo": 200,
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala › por rodeo",
        # Al hacer clic la pantalla baja sola hasta el gráfico por rodeo.
        "ancla": "rend-por-rodeo",
        "grupo": "Ordeño",
        "ayuda": ("Promedio simple entre las sesiones del período: cuántas vacas "
                  "ordeñó la sala por hora de funcionamiento. Es lo que DelPro llama "
                  "«ordeños/hora»: cada ordeño con leche es una vaca que pasó por la "
                  "sala (una vaca ordeñada en dos sesiones cuenta en las dos). "
                  "Cuenta ordeños con leche ÷ horas de la sesión, de la primera "
                  "vaca en ordeñarse a la última en terminar."),
    },
    # Las dos que siguen miden lo mismo —cuántas veces por hora se renueva lo que
    # hay en la sala— y cada tambo ve la de SU tipo de sala (`sala`): una rotativa
    # no tiene mangadas ni una convencional tiene vueltas. Los verdes y rojos son
    # un punto de partida medido en las copias locales (La Ponderosa 4,4 a 5,5
    # vueltas/h; La Martina ~5,5 mangadas/h), no una meta del tambo: se ajustan en
    # ⚙ Configuración como todos los demás.
    {
        "clave": "vueltas_hora",
        "nombre": "Vueltas por hora de la rotativa",
        "unidad": "vueltas/h", "decimales": 1,
        "direccion": "alto_mejor", "verde": 5, "rojo": 4,
        "sala": "rotativa",
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala › vueltas por hora",
        # Al hacer clic la pantalla baja sola hasta el gráfico de vueltas por hora.
        "ancla": "rend-vueltas",
        "grupo": "Ordeño",
        "ayuda": ("Promedio simple entre las sesiones del período: cuántas vueltas "
                  "completas da la plataforma por hora de funcionamiento. El número de "
                  "vuelta lo graba la propia máquina (es exacto, no una estimación). "
                  "Si baja, la rotativa está girando más lenta o parando más."),
    },
    {
        "clave": "mangadas_hora",
        "nombre": "Mangadas por hora",
        "unidad": "mangadas/h", "decimales": 1,
        "direccion": "alto_mejor", "verde": 6, "rojo": 4.5,
        "sala": "convencional",
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala › mangadas por hora",
        "ancla": "rend-vueltas",
        "grupo": "Ordeño",
        "ayuda": ("Promedio simple entre las sesiones del período: cuántas mangadas "
                  "ordeña la sala por hora de funcionamiento. Una mangada es cada vez que "
                  "un lado se llena de vacas (sumando los dos lados). Se cuenta por "
                  "ocupación y no por el número de bloque de la máquina, que se "
                  "fragmenta y daba cifras distintas para ordeños parecidos."),
    },
    {
        "clave": "litros_hora",
        "nombre": "Litros/hora promedio",
        "unidad": "l/h", "decimales": 1,
        "direccion": "alto_mejor", "verde": 4500, "rojo": 3000,
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala › litros por hora",
        # Al hacer clic la pantalla baja sola hasta el gráfico de ordeños y litros por hora.
        "ancla": "rend-throughput",
        "grupo": "Ordeño",
        "ayuda": "Producción de la sala por hora de funcionamiento, promedio simple entre sesiones.",
    },
    {
        "clave": "vacas_puesto",
        "nombre": "Vacas por puesto",
        "unidad": "vacas", "decimales": 1,
        # "Alto mejor" como medida de USO de la capacidad instalada: un valor
        # muy bajo es una sala sobredimensionada para el rodeo. Un valor
        # excesivamente alto también puede señalar cuellos de botella —el
        # tablero no distingue ese matiz, es una escala de dos puntos—, así que
        # conviene mirarlo junto con las horas de ordeño y no de forma aislada.
        "direccion": "alto_mejor", "verde": 25, "rojo": 12,
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala",
        "grupo": "Ordeño",
        "ayuda": ("Vacas distintas ordeñadas por día sobre los puestos de la sala "
                  "(⚙ Configuración). Uso de la capacidad instalada."),
    },
    {
        "clave": "vacas_persona",
        "nombre": "Vacas por persona",
        "unidad": "vacas", "decimales": 0,
        "direccion": "alto_mejor", "verde": 350, "rojo": 200,
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala",
        "grupo": "Ordeño",
        "ayuda": ("Vacas distintas ordeñadas por día sobre la cantidad de personas "
                  "del ordeño (⚙ Configuración). Productividad de la mano de obra."),
    },
    {
        "clave": "mortandad_terneros",
        "nombre": "Bajas tempranas de terneros",
        "unidad": "%", "decimales": 1,
        "direccion": "bajo_mejor", "verde": 5, "rojo": 12,
        "fuente": "reproduccion", "pagina": "repro",
        "destino": "Análisis Reproductivo",
        "grupo": "Reproducción",
        "ayuda": ("Salidas registradas antes de los 90 días de vida, sobre los partos "
                  "del mismo período (6 meses, excluyendo los últimos 90 días para no "
                  "contar crías que todavía no completaron la ventana de riesgo). "
                  "Incluye las nacidas muertas (cargadas como «Death», sin número). "
                  "OJO: se cuenta cualquier salida temprana, que puede incluir "
                  "traslados o ventas además de mortandad real."),
    },
    {
        "clave": "pct_identificacion",
        "nombre": "Identificación de ordeños",
        "unidad": "%", "decimales": 2,
        "direccion": "alto_mejor", "verde": 99, "rojo": 95,
        "fuente": "rendimiento", "pagina": "rendimiento",
        "destino": "Rendimiento Sala",
        "grupo": "Ordeño",
        "ayuda": ("Qué proporción de los ordeños quedó asociada a una vaca. Lo "
                  "que no se identifica no entra a ningún análisis individual."),
    },
    {
        "clave": "rcs_altas",
        "nombre": "Vacas con RCS alto",
        "unidad": "vacas", "decimales": 0,
        "direccion": "bajo_mejor", "verde": 80, "rojo": 250,
        "fuente": "rcs", "pagina": "salud",
        "destino": "Salud del rodeo › RCS",
        "grupo": "Sanidad",
        "ayuda": ("Vacas por encima de 300.000 células/ml en el último control "
                  "lechero."),
    },
    {
        "clave": "rcs_cronicas",
        "nombre": "Casos crónicos de mastitis",
        "unidad": "vacas", "decimales": 0,
        "direccion": "bajo_mejor", "verde": 30, "rojo": 120,
        "fuente": "rcs", "pagina": "salud",
        "destino": "Salud del rodeo › RCS",
        "grupo": "Sanidad",
        "ayuda": ("Vacas con RCS alto en el último control Y en el anterior: la "
                  "infección no se resolvió entre un control y otro."),
    },
    {
        "clave": "ufc",
        "nombre": "Recuento de UFC",
        "unidad": "×1000/ml", "decimales": 0,
        "direccion": "bajo_mejor", "verde": 20, "rojo": 50,
        "fuente": "laserenisima", "pagina": "entregas",
        "destino": "Entregas a la usina",
        "grupo": "Calidad",
        "ayuda": ("La ENTREGA MÁS RECIENTE con resultado de laboratorio (no un "
                  "promedio de la ventana: para actuar hoy importa el último dato, "
                  "no el historial). NO sale de DelPro: lo publica la usina con "
                  "cada remito. Un solo valor alto puede pintar la tarjeta en rojo "
                  "por un día — es la lectura que se pidió, no un error."),
    },
    {
        "clave": "dias_abiertos",
        "nombre": "Días abiertos promedio",
        "unidad": "días", "decimales": 0,
        "direccion": "bajo_mejor", "verde": 110, "rojo": 160,
        "fuente": "reproduccion", "pagina": "repro",
        "destino": "Análisis Reproductivo",
        "grupo": "Reproducción",
        "ayuda": ("Días entre el parto y la concepción. Cada día abierto de más "
                  "es un día de lactancia que no se recupera."),
    },
    {
        "clave": "iot_alarmas",
        "nombre": "Alarmas de monitoreo IoT",
        "unidad": "activas", "decimales": 0,
        "direccion": "bajo_mejor", "verde": 0, "rojo": 3,
        "fuente": "iot", "pagina": "iot",
        "destino": "Monitoreo IoT",
        "grupo": "Instalación",
        # El color NO sale de verde/rojo de esta fila: lo decide el sensor más grave (rojo si hay alguno en rojo,
        # naranja si hay amarillos, verde si no). Y no se rellena con una lectura vieja: es del gateway local.
        "color_propio": True, "sin_ultima_lectura": True,
        "ayuda": ("Cuántos sensores del Monitoreo IoT están en rojo, amarillo y verde según los límites de "
                  "color que se cargan en ⚙ Configuración › Entradas/Salidas, y cuántos están sin datos (no mandaron "
                  "nada en los últimos 30 minutos: eso cuenta como alarma, tengan límites o no). El color de la "
                  "tarjeta es el del sensor más grave."),
    },
]

POR_CLAVE = {i["clave"]: i for i in INDICADORES}

# Cuántos días atrás abre el histórico al saltar desde una tarjeta.
DIAS_HISTORICO = 30


def _num(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


# Colores de los tres niveles, los mismos extremos que usa `color_de` (verde, naranja y rojo del semáforo).
_CSS_NIVEL = {"bien": "rgb(0, 135, 90)", "atencion": "rgb(242, 169, 0)", "mal": "rgb(228, 0, 43)"}


def color_de(valor, verde, rojo) -> dict | None:
    """Semáforo continuo verde → naranja → rojo. None si no hay valor.

    `verde` y `rojo` son los VALORES que se pintan de cada color, no un mínimo y
    un máximo: cuál de los dos es mayor depende de la dirección del indicador
    (en el costo por litro, verde=150 y rojo=250; en la calificación de rutina,
    verde=85 y rojo=65). Interpolando entre ellos sin asumir cuál es mayor, la
    misma función sirve para los dos casos y no hay que invertir nada.
    """
    v, g, r = _num(valor), _num(verde), _num(rojo)
    if v is None or g is None or r is None or g == r:
        return None
    # 0 = está en el valor "verde"; 1 = está en el valor "rojo".
    t = (v - g) / (r - g)
    t = max(0.0, min(1.0, t))
    if t <= 0.5:                       # verde -> naranja
        f = t / 0.5
        rgb = (int(0 + f * (242 - 0)), int(135 + f * (169 - 135)), int(90 + f * (0 - 90)))
        nivel = "bien" if t < 0.25 else "atencion"
    else:                              # naranja -> rojo
        f = (t - 0.5) / 0.5
        rgb = (int(242 + f * (228 - 242)), int(169 + f * (0 - 169)), int(0 + f * (43 - 0)))
        nivel = "atencion" if t < 0.75 else "mal"
    return {"css": f"rgb({rgb[0]}, {rgb[1]}, {rgb[2]})", "t": round(t, 3), "nivel": nivel}


def rango_historico(hasta: datetime.date = None) -> dict:
    """El mes que abre una tarjeta al hacer clic."""
    hasta = hasta or datetime.date.today()
    return {"desde": (hasta - datetime.timedelta(days=DIAS_HISTORICO)).isoformat(),
            "hasta": hasta.isoformat(), "dias": DIAS_HISTORICO}


def aplica(ind: dict, sala: str = None) -> bool:
    """¿Este indicador es de este tipo de sala? Los que no declaran `sala` sirven
    para cualquiera; sin decir la sala (`None`) se ven todos."""
    return sala is None or ind.get("sala") in (None, sala)


def armar(valores: dict, config: dict = None, lecturas: dict = None,
          base_caida: str = None, sala: str = None) -> dict:
    """Las tarjetas del tablero, listas para pintar.

    `valores`: {clave: {"valor": x} | {"falta": "por qué"}} — lo resuelve app.py
        leyendo los cachés de cada pantalla. Si lo leído estaba vencido trae
        además `vencido` y `leido` (cuándo se calculó).
    `config`: {clave: {"verde", "rojo", "activo", "orden"}} del tambo.
    `lecturas`: la última lectura buena de cada indicador (ver `lecturas_de`).
    `base_caida`: si la base no responde, el motivo — para explicar de una vez
        por qué todo el tablero está mostrando datos viejos.
    `sala`: "rotativa" | "convencional" — deja afuera los indicadores de la otra
        sala (ver `aplica`). None = todos.

    SI NO HAY VALOR FRESCO SE MUESTRA EL ÚLTIMO CONOCIDO, rotulado con cuándo se
    leyó. Un número de ayer con su fecha sirve para decidir; un guion que no se
    mueve, no. La tarjeta queda marcada `viejo: true` para que la pantalla lo
    distinga a simple vista y nadie lo confunda con una medición de ahora.
    """
    config = config or {}
    lecturas = lecturas or {}
    tarjetas = []
    for ind in INDICADORES:
        if not aplica(ind, sala):
            continue
        cfg = config.get(ind["clave"]) or {}
        if cfg.get("activo") is False:
            continue
        verde = cfg.get("verde", ind["verde"])
        rojo = cfg.get("rojo", ind["rojo"])
        dato = valores.get(ind["clave"]) or {}
        valor, detalle, aviso = dato.get("valor"), dato.get("detalle"), dato.get("aviso")
        viejo, leido, hace = False, None, None

        if valor is None:
            prev = {} if ind.get("sin_ultima_lectura") else (lecturas.get(ind["clave"]) or {})
            if prev.get("valor") is not None:
                valor = prev["valor"]
                detalle, aviso = prev.get("detalle"), prev.get("aviso")
                leido = prev.get("leido")
                hace, _ = _antiguedad(leido)
                viejo = True
        elif dato.get("vencido"):
            leido = dato.get("leido")
            hace, _ = _antiguedad(leido)
            viejo = True
        else:
            leido = datetime.datetime.now().isoformat(timespec="seconds")
            hace = "recién"

        if ind.get("color_propio"):
            # El nivel lo trae el dato (ver app._iot_alarmas_tablero); sin dato, la tarjeta queda gris.
            nivel_propio = dato.get("nivel") if valor is not None else None
            col = ({"css": _CSS_NIVEL[nivel_propio], "t": None, "nivel": nivel_propio}
                   if nivel_propio in _CSS_NIVEL else None)
        else:
            col = color_de(valor, verde, rojo)
        tarjetas.append({
            **{k: ind[k] for k in ("clave", "nombre", "unidad", "decimales",
                                    "direccion", "pagina", "destino", "ayuda", "grupo")},
            "tab": ind.get("tab"),
            "ancla": ind.get("ancla"),
            "valor": valor,
            "verde": verde, "rojo": rojo,
            "color": (col or {}).get("css"),
            "nivel": (col or {}).get("nivel", "sin_dato"),
            "posicion": (col or {}).get("t"),
            # Por qué no hay número, cuando no hay. Es lo que evita que una
            # tarjeta en gris parezca un error de la aplicación.
            "falta": dato.get("falta") if valor is None else None,
            # `calculando` solo si de verdad hay algo en curso: con la base
            # caída no se está calculando nada y decirlo sería mentir.
            "calculando": bool(dato.get("calculando")) and not base_caida,
            "detalle": detalle,
            # Lo que hay que saber antes de creer el número (vacas que no incluye, precios estimados). Sin número va
            # solo `falta`.
            "aviso": aviso if valor is not None else None,
            # Solo las tarjetas que cuentan por colores (hoy las alarmas IoT): {rojo, amarillo, verde, ...}.
            "conteo": dato.get("conteo") if valor is not None else None,
            "leido": leido, "hace": hace, "viejo": viejo,
            "orden": cfg.get("orden", 999),
            "incluir_resumen": bool(cfg.get("incluir_resumen")),
        })
    tarjetas.sort(key=lambda t: (t["orden"], t["grupo"], t["nombre"]))
    con_dato = [t for t in tarjetas if t["valor"] is not None]
    return {
        "tarjetas": tarjetas,
        "historico": rango_historico(),
        "base_caida": base_caida,
        "resumen": {
            "total": len(tarjetas),
            "con_dato": len(con_dato),
            "viejos": sum(1 for t in tarjetas if t["viejo"]),
            "calculando": sum(1 for t in tarjetas if t["calculando"]),
            "en_rojo": sum(1 for t in con_dato if t["nivel"] == "mal"),
            "en_naranja": sum(1 for t in con_dato if t["nivel"] == "atencion"),
            "en_verde": sum(1 for t in con_dato if t["nivel"] == "bien"),
        },
    }


_EMOJI_NIVEL = {"bien": "🟢", "atencion": "🟠", "mal": "🔴", "sin_dato": "⚪"}


def _num_ar(valor: float, decimales: int) -> str:
    return f"{valor:,.{decimales}f}".replace(",", "§").replace(".", ",").replace("§", ".")


def _desglose(t: dict) -> str:
    """«1 en rojo · 1 en amarillo · 3 en verde» para las tarjetas que cuentan por colores; '' para las demás."""
    c = t.get("conteo")
    if not c:
        return ""
    partes = [f"{c[k]} en {k}" for k in ("rojo", "amarillo", "verde")]
    if c.get("sin_datos"):
        partes.append(f"{c['sin_datos']} sin datos")
    return " · ".join(partes)


def texto_resumen(armado: dict, nombre_tambo: str = None) -> str | None:
    """Mensaje de texto con los indicadores tildados para el resumen periódico
    (ver `app.py::_revisar_resumen_tablero`) — agrupados igual que la pantalla,
    con el mismo semáforo en emoji. None si el tambo no tildó ninguno: así el
    llamador sabe que no hay nada que mandar, en vez de mandar un mensaje vacío.
    """
    tarjetas = [t for t in armado["tarjetas"] if t.get("incluir_resumen")]
    if not tarjetas:
        return None
    grupos: dict = {}
    for t in tarjetas:
        grupos.setdefault(t["grupo"], []).append(t)
    encabezado = f"📊 Tablero de Diagnóstico" + (f" — {nombre_tambo}" if nombre_tambo else "")
    partes = [encabezado]
    for grupo, items in grupos.items():
        partes.append(f"\n*{grupo}*")
        for t in items:
            if t["valor"] is None:
                partes.append(f"⚪ {t['nombre']}: {t.get('falta') or 'sin dato'}")
                continue
            emoji = _EMOJI_NIVEL.get(t["nivel"], "⚪")
            valor_txt = _num_ar(t["valor"], t["decimales"])
            vieja = " (dato viejo)" if t.get("viejo") else ""
            desglose = f" ({_desglose(t)})" if _desglose(t) else ""
            partes.append(f"{emoji} {t['nombre']}: {valor_txt} {t['unidad']}{desglose}{vieja}")
            if t.get("aviso"):
                partes.append(f"   ⚠ {t['aviso']}")
    return "\n".join(partes)


_COLOR_NIVEL = {"bien": "#00875A", "atencion": "#F2A900", "mal": "#E4002B", "sin_dato": "#94A3B8"}


def html_resumen(armado: dict, nombre_tambo: str = None) -> str | None:
    """Como texto_resumen, pero en HTML para el mail (ver `correo.enviar_html`):
    mismos datos y mismo agrupamiento, con badges de color REALES (`<span>`
    con background-color) en vez de emoji semáforo — así el color se ve
    siempre, sin depender de que la fuente del cliente de correo tenga esos
    glifos. Fondo claro a propósito: un mail HTML oscuro puede quedar
    ilegible si el cliente le aplica su propio modo oscuro encima. None si no
    hay nada tildado, igual que texto_resumen."""
    tarjetas = [t for t in armado["tarjetas"] if t.get("incluir_resumen")]
    if not tarjetas:
        return None
    grupos: dict = {}
    for t in tarjetas:
        grupos.setdefault(t["grupo"], []).append(t)

    bloques = []
    for grupo, items in grupos.items():
        filas = []
        for t in items:
            if t["valor"] is None:
                filas.append(f"""<tr>
  <td style="padding:7px 0;border-bottom:1px solid #eef1f4;">
    <span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:{_COLOR_NIVEL['sin_dato']};margin-right:8px;"></span>
    <span style="color:#334155;font-size:13px;">{_esc(t['nombre'])}</span>
  </td>
  <td style="padding:7px 0;border-bottom:1px solid #eef1f4;text-align:right;">
    <span style="color:#94a3b8;font-size:13px;">{_esc(t.get('falta') or 'sin dato')}</span>
  </td>
</tr>""")
                continue
            color = _COLOR_NIVEL.get(t["nivel"], _COLOR_NIVEL["sin_dato"])
            valor_txt = _num_ar(t["valor"], t["decimales"])
            vieja = ' <span style="color:#94a3b8;font-size:12px;">(dato viejo)</span>' if t.get("viejo") else ""
            if _desglose(t):
                vieja = f' <span style="color:#64748b;font-size:12px;">({_esc(_desglose(t))})</span>' + vieja
            aviso = (f'<div style="color:#b45309;font-size:11px;margin-top:3px;">⚠ {_esc(t["aviso"])}</div>'
                     if t.get("aviso") else "")
            filas.append(f"""<tr>
  <td style="padding:7px 0;border-bottom:1px solid #eef1f4;">
    <span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:{color};margin-right:8px;"></span>
    <span style="color:#334155;font-size:13px;">{_esc(t['nombre'])}</span>{aviso}
  </td>
  <td style="padding:7px 0;border-bottom:1px solid #eef1f4;text-align:right;white-space:nowrap;">
    <span style="color:#0f172a;font-size:13px;font-weight:700;">{_esc(valor_txt)} {_esc(t['unidad'])}</span>{vieja}
  </td>
</tr>""")
        bloques.append(f"""<tr><td colspan="2" style="padding:16px 0 4px;font-size:11px;font-weight:700;
  text-transform:uppercase;letter-spacing:.05em;color:#64748b;">{_esc(grupo)}</td></tr>
{''.join(filas)}""")

    titulo = "Tablero de Diagnóstico" + (f" — {nombre_tambo}" if nombre_tambo else "")
    return f"""<div style="background:#f1f5f9;padding:24px 12px;font-family:-apple-system,'Segoe UI',Arial,sans-serif;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;margin:0 auto;background:#ffffff;border-radius:10px;border:1px solid #e2e8f0;overflow:hidden;">
<tr><td style="background:#0072CE;padding:16px 20px;">
<span style="color:#ffffff;font-size:17px;font-weight:700;">📊 {_esc(titulo)}</span>
</td></tr>
<tr><td style="padding:4px 20px 20px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">
{''.join(bloques)}
</table>
</td></tr>
</table>
</div>"""


def catalogo(sala: str = None) -> list:
    """Los indicadores con sus defaults, para la pantalla de configuración.
    `sala`: solo los de ese tipo de sala (ver `aplica`); None = todos."""
    return [{**{k: i[k] for k in ("clave", "nombre", "unidad", "decimales",
                                  "direccion", "verde", "rojo", "grupo", "ayuda",
                                  "destino")},
             "color_propio": bool(i.get("color_propio"))}
            for i in INDICADORES if aplica(i, sala)]


# --- Última lectura buena de cada indicador ---------------------------------
# EL TABLERO TIENE QUE SEGUIR SIRVIENDO CON LA BASE CAÍDA. Este tambo se conecta
# a SERVER-DELPRO por red: cuando el servidor no está, cada consulta se cuelga 11
# segundos en el timeout de conexión y el tablero quedaba en «calculando» para
# siempre, reintentando cada 8 segundos sin que nada avanzara nunca.
#
# Así que cada valor que se resuelve bien se guarda en disco con su fecha y hora,
# y cuando la base no responde se sirve ESE, diciendo de cuándo es. Un número de
# ayer rotulado «leído ayer a las 14:30» es útil; un guion que no se mueve, no.
#
# En disco y no en memoria porque el caso que importa es justamente el de
# reiniciar el proceso con el servidor caído: en memoria se perdería todo.
_RUTA_LECTURAS = os.path.join(os.path.dirname(__file__), "tablero_lecturas.json")


def _leer_lecturas() -> dict:
    try:
        with open(_RUTA_LECTURAS, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def lecturas_de(tambo_id: str) -> dict:
    """{clave: {"valor", "leido" ISO, "detalle", "aviso"}} — la última lectura buena."""
    return (_leer_lecturas().get(tambo_id) or {})


def guardar_lecturas(tambo_id: str, valores: dict) -> dict:
    """Guarda los indicadores que SÍ tienen valor, con su fecha y hora.

    Solo los que tienen valor: si se guardara un None se pisaría la última
    lectura buena justo cuando más falta hace. Un valor que salió de algo
    vencido queda con la hora en que se calculó (`leido`), no con la de ahora.
    """
    ahora = datetime.datetime.now().isoformat(timespec="seconds")
    with _lock:
        todo = _leer_lecturas()
        del_tambo = todo.get(tambo_id) or {}
        for clave, d in (valores or {}).items():
            if (d or {}).get("valor") is None:
                continue
            del_tambo[clave] = {"valor": d["valor"], "leido": d.get("leido") or ahora,
                                "detalle": d.get("detalle"), "aviso": d.get("aviso")}
        todo[tambo_id] = del_tambo
        try:
            with open(_RUTA_LECTURAS, "w", encoding="utf-8") as f:
                json.dump(todo, f, ensure_ascii=False, indent=1)
        except OSError:
            pass          # no poder guardar el histórico no puede romper el tablero
    return del_tambo


def _antiguedad(iso: str) -> tuple:
    """(texto, minutos) de hace cuánto se leyó. ('', None) si no hay fecha."""
    try:
        t = datetime.datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return "", None
    mins = max(0, int((datetime.datetime.now() - t).total_seconds() // 60))
    if mins < 1:
        txt = "recién"
    elif mins < 60:
        txt = f"hace {mins} min"
    elif mins < 60 * 24:
        txt = f"hace {mins // 60} h"
    else:
        txt = f"hace {mins // (60 * 24)} día(s)"
    return txt, mins


# --- Umbrales guardados por tambo -------------------------------------------

def _leer() -> dict:
    try:
        with open(_RUTA, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def config_de(tambo_id: str) -> dict:
    """{clave: {verde, rojo, activo, orden}} del tambo, con los defaults del
    registro ya aplicados. Un indicador que nunca se tocó sale con lo que
    declara `INDICADORES`, así el tablero funciona sin configurar nada."""
    guardado = (_leer().get(tambo_id) or {})
    salida = {}
    for i, ind in enumerate(INDICADORES):
        g = guardado.get(ind["clave"]) or {}
        salida[ind["clave"]] = {
            "verde": g.get("verde", ind["verde"]),
            "rojo": g.get("rojo", ind["rojo"]),
            "activo": g.get("activo", True),
            "orden": g.get("orden", i),
            # Aparte de "activo" (se ve en el tablero): si este indicador va en
            # el resumen periódico por WhatsApp/Telegram/Email (ver
            # `texto_resumen`). Apagado por defecto — el tambo elige qué
            # mandar, no se le llena el celular de indicadores sin pedirlo.
            "incluir_resumen": g.get("incluir_resumen", False),
            # Para que la pantalla pueda marcar qué se cambió y ofrecer volver
            # al valor original sin tener que recordarlo.
            "verde_defecto": ind["verde"], "rojo_defecto": ind["rojo"],
            "modificado": ("verde" in g and g["verde"] != ind["verde"])
                          or ("rojo" in g and g["rojo"] != ind["rojo"]),
        }
    return salida


def guardar(tambo_id: str, datos: dict) -> dict:
    """Guarda (mergea) los umbrales del tambo.

    VALIDA QUE VERDE Y ROJO NO SEAN IGUALES y que respeten la dirección del
    indicador. Sin esto se puede guardar «verde 200, rojo 150» en un indicador
    donde más bajo es mejor, y el semáforo queda al revés: el tablero pinta de
    verde justo lo que hay que mirar. Es un error fácil de cometer cargando
    números a mano y muy difícil de notar después.
    """
    entrantes = {}
    for clave, v in (datos or {}).items():
        ind = POR_CLAVE.get(clave)
        if not ind:
            continue                       # clave desconocida: se ignora
        actual = {}
        for campo in ("verde", "rojo"):
            if campo in v:
                n = _num(v[campo])
                if n is None:
                    # Un campo vacío solo vale en los indicadores que vienen SIN límites de fábrica
                    # (`verde`/`rojo` en None): ahí «vacío» es «todavía no los definí». En los demás
                    # un vacío es un error de carga, y sigue rechazándose como siempre.
                    if not (ind[campo] is None and v[campo] in (None, "")):
                        raise ValueError(f"{ind['nombre']}: «{campo}» tiene que ser un número.")
                actual[campo] = n
        verde = actual.get("verde", ind["verde"])
        rojo = actual.get("rojo", ind["rojo"])
        if verde is None and rojo is None:
            pass                           # sin límites: la tarjeta se ve sin color
        elif verde is None or rojo is None:
            raise ValueError(f"{ind['nombre']}: cargá los dos límites (verde y rojo) o ninguno. "
                             f"Con uno solo no hay escala.")
        else:
            if verde == rojo:
                raise ValueError(f"{ind['nombre']}: verde y rojo no pueden ser iguales "
                                 f"(no habría escala).")
            if ind["direccion"] == "bajo_mejor" and verde > rojo:
                raise ValueError(
                    f"{ind['nombre']}: en este indicador MÁS BAJO ES MEJOR, así que el "
                    f"valor verde ({verde:g}) tiene que ser menor que el rojo ({rojo:g}). "
                    f"Como está, el tablero pintaría de verde lo que hay que mirar.")
            if ind["direccion"] == "alto_mejor" and verde < rojo:
                raise ValueError(
                    f"{ind['nombre']}: en este indicador MÁS ALTO ES MEJOR, así que el "
                    f"valor verde ({verde:g}) tiene que ser mayor que el rojo ({rojo:g}). "
                    f"Como está, el tablero pintaría de verde lo que hay que mirar.")
        actual["verde"], actual["rojo"] = verde, rojo
        if "activo" in v:
            actual["activo"] = bool(v["activo"])
        if "incluir_resumen" in v:
            actual["incluir_resumen"] = bool(v["incluir_resumen"])
        if "orden" in v and v["orden"] is not None:
            try:
                actual["orden"] = int(v["orden"])
            except (TypeError, ValueError):
                pass
        entrantes[clave] = actual

    with _lock:
        todo = _leer()
        del_tambo = todo.get(tambo_id) or {}
        for clave, v in entrantes.items():
            del_tambo[clave] = {**(del_tambo.get(clave) or {}), **v}
        todo[tambo_id] = del_tambo
        with open(_RUTA, "w", encoding="utf-8") as f:
            json.dump(todo, f, ensure_ascii=False, indent=1)
    return config_de(tambo_id)


def restablecer(tambo_id: str, clave: str = None) -> dict:
    """Vuelve a los umbrales por defecto: uno solo, o todos si `clave` es None."""
    with _lock:
        todo = _leer()
        if clave:
            (todo.get(tambo_id) or {}).pop(clave, None)
        else:
            todo.pop(tambo_id, None)
        with open(_RUTA, "w", encoding="utf-8") as f:
            json.dump(todo, f, ensure_ascii=False, indent=1)
    return config_de(tambo_id)
