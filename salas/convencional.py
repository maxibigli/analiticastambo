# -*- coding: utf-8 -*-
"""Adaptador de la interfaz de `salas/__init__.py` para una sala convencional
(espina de pescado). A diferencia de `salas/rotativa.py` (que solo reexporta
`rutina.py`), acá SÍ hay lógica nueva: el esquema de esta sala no tiene
`CMSGroupMilkSetting`/`MilkingDeviceVisit`/`CMSMilkYield`, así que "qué grupos
ordeñan de verdad" y "cuándo se colocaron las pezoneras" salen de otro lado.

Verificado contra San José (DelPro 10.11):

    Identificación (rombo, ID)         = SessionMilkYieldEx.IdTimestamp
    Arranque de leche (cuadrado)       = SessionMilkYield.BeginTime
                                          (= SessionMilkYieldEx.MilkStartTimestamp,
                                          idénticos en las 210.074 filas —
                                          mismo dato, dos nombres)
    Fin / retiro (triángulo)           = SessionMilkYield.EndTime, cuando no es
                                          un relleno (ver `_FIN_VALIDO`)
    `SessionMilkYieldEx.IdTime` = -(IdTimestamp → BeginTime) en segundos: es
    LITERALMENTE el mismo "tiempo de colocación" que mide la rotativa, con
    otro nombre de columna. El resto del motor de puntaje (colocación,
    vacas lerdas, huecos entre/dentro de grupo, mezcla de rodeos) es el mismo
    de `rutina.py` sin cambios: no depende de que haya una plataforma.

Lo que SÍ es distinto es qué se puede puntuar, y por eso esta sala tiene sus
propios `PESOS` y sus propios componentes (no son los de la rotativa con otro
reparto):

    prep_90s        entrada a la sala → leche, NO colocación de pezonera, y con
                    el objetivo puesto por el tambo (ver `UMBRAL_PREP_S`)
    identificacion  ordeños que quedaron a nombre del comodín — en la rotativa
                    pesa 0; acá es el 17% de los ordeños
    entre_grupos    huecos entre rodeos, cortando por RODEO y no por tanda
    manejo_corral   demoras dentro del turno del mismo rodeo
    ocupacion       tiempo con un lado de la sala vacío entre mangadas

La "ocupación" es el caso más claro: una rotativa gasta capacidad real cuando un
puesto gira vacío (la plataforma gira al mismo ritmo haya vaca o no); acá los
dos lados ALTERNAN por diseño —uno ordeña mientras el otro carga, medido minuto
a minuto— así que la mitad de los puestos están vacíos todo el tiempo y contra
esa referencia cualquier sala daría pésimo. Lo que sí cuesta plata es que un
lado tarde de más en volver a llenarse: eso es lo que mide
`_vacio_entre_mangadas`, contra la mediana de la propia sesión.
"""
import statistics

import dia_tambo
import resumen
import rutina
import sala_convencional

NOMBRE = "Convencional"

# ESTA SALA NO MIDE "COLOCACIÓN DE PEZONERA", MIDE ENTRADA A LA SALA → LECHE, y
# la diferencia no es de nombre. El único sello anterior a la leche es
# `SessionMilkYieldEx.IdTimestamp`, y la vaca se identifica AL ENTRAR, no en el
# puesto: el tramo incluye la caminata, la espera a que se llene la mangada y
# recién al final la preparación. `MilkStartTimestamp` es el mismo instante que
# `BeginTime`, así que no hay un tercer sello para separarlas.
#
# Medido en La Martina del 05 al 11/08/2026, sobre 12.926 ordeños con ID:
#
#     p05 152s   p25 227s   p50 281s   p75 341s   p95 497s
#     negativos 135 (1,0%)   más de 30 min 49 (0,4%)
#
# O sea que el dato es MEDIBLE y está limpio —no es ruido, como parecía con la
# primera muestra de 2.027 ordeños donde solo se miró el mínimo (-434s)—, pero
# su escala es de minutos, no de segundos. Contra los 90s de DelPro daba 109 de
# 12.926 vacas "en hora" (0,8%): un 0% que no acusa a la rutina, acusa a la
# regla.
#
# POR ESO EL OBJETIVO LO PONE EL TAMBO Y NO ESTE CÓDIGO. `None` = todavía no lo
# definió y el componente no se puntúa (se excluye y su peso se reparte). Elegir
# acá un número —la mediana, por ejemplo— sería calificar a la sala contra sí
# misma: cualquier tambo daría 50 y el componente no diría nada. Es la misma
# regla de CLAUDE.md que rige los umbrales de retirada. Se carga en
# ⚙ Configuración; la pantalla muestra la mediana real de la sala para elegirlo
# con el dato a la vista.
UMBRAL_PREP_S = None

# Fuera de esta banda el tramo no es rutina, es un registro roto: 135 ordeños
# con la ID DESPUÉS de la leche y 49 de más de media hora (hasta 16 h). Esos no
# se puntúan ni para bien ni para mal — entran como "sin dato".
PREP_MAX_S = 3600

PREP_LABEL = "Entrada a la sala → leche"
PREP_SIN_UMBRAL = (
    "Esta sala no registra cuándo se COLOCA la pezonera: la vaca se identifica al entrar, "
    "así que el tramo hasta la leche incluye la caminata y la espera en el puesto. Se puede "
    "medir igual, pero el objetivo NO es el de una rotativa (acá la mediana está en minutos, "
    "no en segundos). Cargá el objetivo de esta sala en Configuración para que se puntúe.")

# CUIDADO: ESTO NO ES IGUAL EN TODAS LAS SALAS CONVENCIONALES. El encabezado de
# este módulo documenta que en SAN JOSÉ `IdTime` SÍ era el tiempo de colocación,
# en el orden de los segundos. Como el objetivo ahora es por tambo y no por
# módulo, las dos instalaciones pueden convivir: San José carga 90 y La Martina
# el suyo. Lo que sigue siendo del módulo es que el tramo se llama
# "entrada → leche"; en una sala donde la ID sea en el puesto, ese nombre queda
# corto pero el número es el mismo.

# Pesos de "Evaluación de Manejo" confirmados por el tambo (24/08/2026,
# reemplazan al reparto anterior). "ocupacion" (tiempo vacío entre mangadas,
# `_vacio_entre_mangadas`) y "flujo" (bimodalidad) quedan en 0: el tambo los
# sacó de Manejo en el rediseño -- la máquina siguen calculándolos (quedan
# disponibles si algún día se los quiere reincorporar), simplemente no
# entran al promedio. "entre_grupos" y "manejo_corral" son los que el tambo
# llama "Tiempos Entre grupos" y "Tiempos entre mangadas" respectivamente.
PESOS = {
    "prep_90s": 30,        # entrada a la sala → leche (objetivo del tambo)
    "identificacion": 30,  # ordeños que quedaron a nombre del comodín
    "lerdas": 5,           # atrasos por vacas lerdas
    "entre_grupos": 15,    # tiempos muertos entre rodeos ("Tiempos Entre grupos")
    "manejo_corral": 15,   # demoras trayendo animales dentro del mismo rodeo ("Tiempos entre mangadas")
    "mezcla_rodeos": 5,    # vacas de un rodeo coladas en el turno de otro
    "ocupacion": 0,        # lado de la sala completamente vacío -- fuera de Manejo en el rediseño
    "flujo": 0,            # estímulo (bimodalidad) -- fuera de Manejo en el rediseño
}

# Lo que se puede configurar de la nota en ⚙ Configuración › Calificación de ordeño (ver `calificacion.py`), con los
# mismos rótulos y en el mismo orden que el detalle de cada sesión (lo comprueba tests/test_calificacion_ordeno.py).
COMPONENTES_CALIFICACION = [
    ("prep_90s", PREP_LABEL),
    ("identificacion", "Vacas identificadas"),
    ("lerdas", "Sin vacas lerdas"),
    ("manejo_corral", "Manejo de corral (entrada fluida)"),
    ("entre_grupos", "Sin tiempos muertos entre grupos"),
    ("mezcla_rodeos", "Sin mezcla de rodeos"),
    ("ocupacion", "Tiempo vacío entre mangadas"),
    ("flujo", "Estímulo (sin bimodalidad)"),
]

# "Evaluación de Incidentes" (ver rutina.componente_incidentes): análisis
# APARTE del de Manejo, sobre lo que registra la máquina en cada ordeño. SIN
# "retiradas_forzadas" a propósito -- es mecánicamente imposible en una sala
# de tandas (ver el docstring de `sql_rutina`), a diferencia de la rotativa
# (`rutina.PESOS_INCIDENTES`), que sí la incluye.
PESOS_INCIDENTES = {
    "recolocaciones": 30, "deslizamientos": 40, "bloqueos": 20, "patadas": 10,
}


def sql_grupos() -> str:
    """Grupos con producción real y sostenida, con nombre y número — mismo
    shape que `rutina.SQL_GRUPOS`, para el selector "qué grupos incluir".

    Los días se cuentan desde el ÚLTIMO día con leche de la base, no desde hoy: con un backup restaurado de más de un
    mes la lista salía vacía (08/12/2026). Lo fechado en el futuro no corre la ventana. Sin `ORDER BY` ni `WITH` adentro:
    `salas.grupos_subquery` la usa como tabla derivada."""
    return f"""
        SELECT ad.AnimalGroup AS grupo, ag.Number AS numero, ag.Name AS nombre,
               COUNT(DISTINCT ad.BasicAnimal) AS cantidad
        FROM AnimalDaily ad
        JOIN AbstractGroup ag ON ag.OID = ad.AnimalGroup AND ag.GCRecord IS NULL
        WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1 AND ad.TotalYield > 0
          AND ad.Date >= DATEADD(day, -{resumen.GRUPO_DIAS}, (
              SELECT MAX(u.Date) FROM AnimalDaily u
              WHERE u.GCRecord IS NULL AND u.IsYieldValid = 1 AND u.TotalYield > 0
                AND u.Date <= CAST(GETDATE() AS date)))
          AND ad.AnimalGroup IS NOT NULL
        GROUP BY ad.AnimalGroup, ag.Number, ag.Name
        HAVING COUNT(DISTINCT ad.BasicAnimal) >= {sala_convencional.GRUPO_MIN_VACAS}
        ORDER BY ag.Number
        OPTION (MAX_GRANT_PERCENT = 20)
    """


# Si ni así aparece un rodeo, no se puede separar por rodeo: se analiza todo y las pantallas lo dicen. Antes la lista
# vacía dejaba afuera todo lo que tenía rodeo y la nota salía solo de las vacas sin identificar.
AVISO_SIN_RODEOS = (f"No se encontraron rodeos de ordeñe (ninguno con {sala_convencional.GRUPO_MIN_VACAS} vacas o más "
                    f"con leche en los últimos {resumen.GRUPO_DIAS} días con datos): se cuentan todos los ordeños, sin "
                    f"separar por rodeo.")


def sql_grupos_resumen(dias: int = 30) -> str:
    return sala_convencional.sql_grupos_reales(dias)


def sql_ordenos_por_dia() -> str:
    return "SELECT MAX(SessionNo) AS ordenos_dia FROM ParlorHistoricalData"


def sql_duraciones_dia(dias: int = 7) -> str:
    return sala_convencional.sql_duraciones_dia(dias)


def armar_duraciones(filas: list, dias: int = 7) -> dict:
    return sala_convencional.armar_duraciones(filas, dias)


def cantidad_puestos(tambo: str) -> int:
    """Puestos REALES de esta instalación (lados × puestos por lado, ver
    `sala_convencional.configuracion`) — a diferencia de la rotativa, acá no
    hay un número fijo: cada sala convencional puede tener otra cantidad de
    lados/puestos por lado."""
    cfg = sala_convencional.configuracion(tambo)
    return cfg["lados"] * cfg["puestos_por_lado"]


# `SessionMilkYield.EndTime` NO SIEMPRE ES UN DATO: el equipo deja dos rellenos en
# lugar del retiro real.
#   * Las 21:00:00 locales (= medianoche UTC): cae ANTES del comienzo en los ordeños
#     que arrancan pasadas las 21:00 (duración de hasta -40.000 s) y DESPUÉS por
#     segundos en los que arrancan en los minutos previos (ver `_DUR_SEG`).
#   * «Comienzo + 480 s», grabado ANTES de que esa hora llegue.
# La regla es la de la sala en vivo (una sola definición para las dos pantallas): el
# fin vale si es posterior al comienzo y el registro no se grabó antes (con 60 s de
# tolerancia). El que no la cumple es DESCONOCIDO (NULL): no se inventa una duración
# ni se reemplaza por otra hora. Los componentes que dependen de conocer el fin de
# CADA vaca exigen además `FIN_VALIDO_MIN` (ver abajo).
#
# NO ATRAPA TODO EL RELLENO. Cuando el registro se grabó después de esa hora no hay
# cómo distinguirlo: medido el 08/12/2026 en las copias locales, la regla descarta
# 14.923 de los ~19.500 «480 s» de La Martina (los demás son cerca del 1,3 % de sus
# ordeños) y 1.137 de ~1.400 de San José. Descartar TODO fin a los 480 s justos los
# sacaría, a cambio de unos ~370 (La Martina) y ~110 (San José) ordeños reales.
_FIN_VALIDO = sala_convencional._FIN_REAL

# Fracción mínima de visitas con fin válido para puntuar lo que depende de los
# intervalos ordeño a ordeño: sala parada (`entre_grupos`, `manejo_corral`),
# ocupación y vacas lerdas. Medido en La Martina el 27/10/2026: una sesión con 15% de
# fines válidos daba "1.651 min de exceso" de sala parada en 380 min de sesión, porque
# una vaca sin fin conocido no ocupa la sala y entonces la sala "está vacía". Las
# sesiones afectadas medidas tenían entre 15% y 56% de fines válidos; las sanas, 100%, y
# las rozadas por el problema, 97-99%. Debajo del mínimo el componente queda SIN DATO y
# su peso se reparte entre el resto, igual que "colocación" cuando falta el dato.
FIN_VALIDO_MIN = 0.9


def _cobertura_fin(visitas: list) -> float:
    """Fracción de las visitas con arranque y fin de ordeño conocidos (el relleno ya llega en NULL: `_FIN_VALIDO`)."""
    if not visitas:
        return 1.0
    ok = sum(1 for v in visitas
             if v.get("hora_coloc") and v.get("hora_fin") and v["hora_fin"] > v["hora_coloc"])
    return ok / len(visitas)


def _sin_fin_suficiente(nombre: str, cobertura: float) -> str:
    return (f"No se puede medir {nombre}: solo el {round(100 * cobertura)}% de los ordeños de esta "
            f"sesión tiene hora de fin válida (el equipo grabó un relleno en el resto), y sin el fin "
            f"no se sabe cuándo quedó libre cada puesto. No se puntúa.")


# Las consultas por visita buscan por la hora del ordeño: la de la identificación y, sin ella, la de la leche.
# `IdTimestamp` no tiene índice, y filtrando solo por esa hora SQL recorre las dos tablas enteras (en la copia local de
# San José, minutos). El recorte por `y.BeginTime`, que sí lo tiene, no cambia qué filas salen: entre las dos horas se
# midieron como mucho 25 (copias de San José y La Martina, 08/12/2026) y entran hasta `_HOLGURA_LECHE_H`.
# Quien ordene por la hora desempata con `y.OID` (como `app._traer_turno_sala`): el resultado cambia según cómo queden.
_HOLGURA_LECHE_H = 66


def _en_ventana(desde: str, hasta: str, antes_h: int, despues_h: int, dia="DESDE_CORTE('{}')") -> str:
    """El WHERE de una consulta por visita: de `antes_h` horas antes de que empiece `desde` a `despues_h` horas después
    de que termine `hasta`. `dia`: cómo se escribe el comienzo de un día (ver `dia_tambo`)."""
    inicio = f"DATEADD(hour, -{antes_h}, {dia.format(desde)})"
    fin = f"DATEADD(hour, {despues_h}, DATEADD(day, 1, {dia.format(hasta)}))"
    return f"""y.BeginTime >= DATEADD(hour, -{_HOLGURA_LECHE_H}, {inicio})
          AND y.BeginTime < DATEADD(hour, {_HOLGURA_LECHE_H}, {fin})
          AND COALESCE(ex.IdTimestamp, y.BeginTime) >= {inicio}
          AND COALESCE(ex.IdTimestamp, y.BeginTime) < {fin}"""


def sql_rutina(fecha: str) -> str:
    """Visitas de un día (+6h de margen a cada lado, mismo criterio que
    `rutina.sql_rutina`). `lado`/`bloque` viajan además de las columnas comunes:
    los necesita `_huecos_por_rodeo`/`_vacio_entre_mangadas`/
    `_rotaciones_tandas` (ver `analizar_dia`).

    NO SE FILTRA `IdTimestamp IS NOT NULL`, y este es el cambio que hace visible
    el problema más grande de esta sala. Ese filtro dejaba afuera a las vacas que
    la sala no logró identificar —2.677 de 2.739 sin sello de ID son del comodín
    RP 0— o sea justo los ordeños que hay que contar para medir la
    identificación. Son ordeños REALES, con leche: en La Martina, 2.728 de
    15.665 en una semana (17,4%), y la mañana del 11/08 llegó al 18,8% contra
    3,3% y 4,1% de las otras dos sesiones de ese mismo día.

    Es el mismo error que ya se había corregido en `rutina.sql_rendimiento` de
    la rotativa, con la misma consecuencia: la pantalla parecía identificar
    mucho mejor de lo que identifica.

    `hora_id` cae a `BeginTime` cuando no hay sello (si no, la fila no tendría
    eje de tiempo y se rompería el corte en sesiones), y `sin_id` viaja al lado
    para que el tramo hasta la leche NO se puntúe en esas filas: sin lectura no
    hay desde dónde medir. Ver `rutina._analizar_sesion`.

    `retirada_forzada` viaja igual que en la rotativa por completitud de
    columnas, pero acá NO SIGNIFICA NADA: es mecánicamente imposible en una
    sala de tandas (no hay una plataforma que lleve a la vaca a una "zona de
    sellado" a horario fijo, esté lista o no) — de ahí que dé 0 en las
    32.051 filas de La Martina. `componente_incidentes` no la incluye para
    esta sala (ver `PESOS_INCIDENTES`). Las otras cuatro SÍ son reales acá:
    `SessionMilkYieldEx` las trae con datos variados y no nulos (medido en
    La Martina: 6,6%/34,2%/17,3%/4,8% de los ordeños con recolocación/
    deslizamiento/bloqueo/patada en dos semanas)."""
    return f"""
        SELECT ex.MPCNo AS puesto, b.Number AS rp, b.[Group] AS grupo,
               COALESCE(ex.IdTimestamp, y.BeginTime) AS hora_id,
               CASE WHEN ex.IdTimestamp IS NULL THEN 1 ELSE 0 END AS sin_id,
               y.BeginTime AS hora_coloc, {_FIN_VALIDO} AS hora_fin,
               CAST(ex.ForcedRetract AS int) AS retirada_forzada,
               ex.NoOfReattaches AS recolocaciones, ex.Slips AS deslizamientos,
               ex.Blocks AS bloqueos, ex.KickOffs AS patadas,
               ex.SideNo AS lado, ex.BatchNo AS bloque,
               -- Curva de flujo para el componente de estimulo, ya en kg/min
               -- (ver ESCALA_FLUJO: en Alpro estos tramos vienen x100).
               ex.FlowZerotoFifteen   * 0.01 AS f0_15,
               ex.FlowFifteentoThirty * 0.01 AS f15_30
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN BasicAnimal b ON b.OID = y.BasicAnimal
        WHERE {_en_ventana(fecha, fecha, 6, 6)}
        ORDER BY COALESCE(ex.IdTimestamp, y.BeginTime), y.OID
        OPTION (MAX_GRANT_PERCENT = 25)
    """


def _tramos_ocupados(visitas: list) -> list:
    """Los intervalos [arranque de leche, fin] de una lista de visitas, unidos
    cuando se solapan. Sirve para saber cuándo un lado tuvo AL MENOS una vaca
    puesta."""
    crudos = sorted((v["hora_coloc"], v["hora_fin"]) for v in visitas
                    if v["hora_coloc"] and v["hora_fin"])
    unidos = []
    for ini, fin in crudos:
        if unidos and ini <= unidos[-1][1]:
            unidos[-1][1] = max(unidos[-1][1], fin)
        else:
            unidos.append([ini, fin])
    return unidos


def _vacios_por_lado(visitas: list) -> dict:
    """{lado: [(desde, hasta), ...]} con los tramos en que ese lado NO tuvo
    NINGUNA vaca puesta. Es el cambio de mangada: el lado se vació y todavía no
    volvió a llenarse. Lo usan los dos componentes que necesitan distinguir una
    pausa estructural de una demora real."""
    vacios = {}
    for lado in {v.get("lado") for v in visitas if v.get("lado") is not None}:
        tramos = _tramos_ocupados([v for v in visitas if v.get("lado") == lado])
        vacios[lado] = [(a[1], b[0]) for a, b in zip(tramos, tramos[1:]) if b[0] > a[1]]
    return vacios


def _vacio_entre_mangadas(visitas: list, duracion_seg: float) -> dict:
    """Reemplaza a `rutina._ocupacion_rotativa`: el equivalente real de
    "capacidad girando vacía" en una espina es EL LADO PARADO ENTRE MANGADAS.

    Los dos lados ALTERNAN, y eso está medido, no supuesto: el 11/08/2026,
    minuto a minuto, el lado 1 sube a 30 vacas, baja a 0 y se queda en 0
    mientras el lado 2 sube a 30, y así toda la sesión (60 puestos, MPCNo 1-30
    y 31-60). Por eso NO se puede puntuar como una rotativa —donde el puesto
    vacío gira igual— ni tampoco contra los 60 puestos a la vez: la mitad de la
    sala está vacía por diseño todo el tiempo.

    Lo que sí es una pérdida es que un lado tarde MÁS DE LO NORMAL en volver a
    llenarse. Se mide como todos los demás huecos de este motor: contra la
    mediana de la propia sesión (ver `rutina.FACTOR_HUECO`), no contra un
    objetivo inventado. Un cambio de mangada normal no descuenta nada; los que
    se estiran, sí."""
    lados = {v.get("lado") for v in visitas if v.get("lado") is not None}
    if not lados:
        return {"label": "Tiempo vacío entre mangadas", "score": None,
                "info": "Esta sala no registra el lado de cada ordeño, así que no se puede "
                        "separar el lado que trabaja del que está esperando. No se puntúa.",
                "hallazgos": []}
    cobertura = _cobertura_fin(visitas)
    if cobertura < FIN_VALIDO_MIN:
        return {"label": "Tiempo vacío entre mangadas", "score": None,
                "info": _sin_fin_suficiente("el tiempo vacío entre mangadas", cobertura),
                "hallazgos": []}

    huecos, vacio_total, ventana_total = [], 0.0, 0.0
    for lado, tramos_vacios in sorted(_vacios_por_lado(visitas).items()):
        ocupados = _tramos_ocupados([v for v in visitas if v.get("lado") == lado])
        if len(ocupados) < 2:
            continue
        # La ventana de un lado va de su primera vaca a la última: si ese lado
        # arranca más tarde o termina antes, eso NO es un hueco entre mangadas
        # (es el principio y el fin de su turno, y ya lo miden otros componentes).
        ventana_total += (ocupados[-1][1] - ocupados[0][0]).total_seconds()
        for desde, hasta in tramos_vacios:
            g = (hasta - desde).total_seconds()
            huecos.append((g, lado, desde, hasta))
            vacio_total += g
    if not huecos:
        return {"label": "Tiempo vacío entre mangadas", "score": 100.0,
                "info": "Ningún lado quedó vacío entre mangadas.", "hallazgos": []}

    largos = [g for g, _, _, _ in huecos]
    mediana = statistics.median(largos)
    umbral = max(mediana * rutina.FACTOR_HUECO, rutina.UMBRAL_HUECO_MIN_S)
    exceso = sum(g - mediana for g in largos if g > umbral)
    score = 100.0 * max(0.0, 1 - rutina.K_PENALIZACION * exceso / duracion_seg)
    pct_vacio = 100 * vacio_total / ventana_total if ventana_total else 0

    hallazgos = [{
        "tipo": "vacio", "severidad": g, "puesto": None, "rp": None,
        "texto": f"El lado {lado} quedó {round(g / 60, 1)} min sin ninguna vaca puesta "
                 f"({desde.strftime('%H:%M')}–{hasta.strftime('%H:%M')}), bastante más que el "
                 f"cambio de mangada normal de esta sesión ({round(mediana / 60, 1)} min).",
    } for g, lado, desde, hasta in huecos if g > umbral]

    return {
        "label": "Tiempo vacío entre mangadas", "score": score,
        "info": f"Cada lado pasó {round(pct_vacio)}% de su turno sin ninguna vaca puesta "
                f"(cambio de mangada normal: {round(mediana / 60, 1)} min). Se descuentan solo "
                f"los {round(exceso / 60)} min de más de los cambios que se estiraron.",
        "hallazgos": hallazgos,
    }


def _rotaciones_tandas(visitas: list, duracion_seg: float) -> int | None:
    """Mangadas de la sesión: análogo de `rutina._rotaciones_rotativa` para
    "Rendimiento Sala" (en una sala de tandas no hay vueltas de plataforma).

    UNA MANGADA ES CADA VEZ QUE UN LADO SE LLENA: se cuentan, por lado, los
    tramos seguidos con al menos una vaca puesta. Dos tramos separados por menos
    de `rutina.UMBRAL_HUECO_MIN_S` son la misma mangada (entre el fin de una vaca
    y el enganche de la siguiente puede haber un segundo suelto); uno separado por
    más es un lado que se vació y volvió a llenarse. Es el mismo criterio con el
    que `_vacios_por_lado` mide el cambio de mangada.

    NO se cuentan los (`SideNo`, `BatchNo`) de la máquina, como se hacía antes: ese
    número de bloque se fragmenta (reaparece) y en tres ordeños parecidos del
    11/08/2026 daba 35, 30 y 27 mangadas; por ocupación dan 30, 30 y 27, con 26 a
    30 vacas por mangada, que es lo que cabe en los 30 puestos de cada lado.

    Si la sesión no trae horas de colocación y de fin (sin ellas no se puede saber
    cuándo se llenó un lado) cae a contar las tandas (lado, bloque) distintas."""
    por_lado = {}
    for v in visitas:
        if v.get("lado") is not None:
            por_lado.setdefault(v["lado"], []).append(v)
    if not por_lado:
        return None
    mangadas = 0
    for del_lado in por_lado.values():
        tramos = _tramos_ocupados(del_lado)
        mangadas += (1 if tramos else 0) + sum(
            1 for a, b in zip(tramos, tramos[1:])
            if (b[0] - a[1]).total_seconds() >= rutina.UMBRAL_HUECO_MIN_S)
    if mangadas:
        return mangadas
    tandas = {(v["lado"], v["bloque"]) for v in visitas if v.get("lado") is not None}
    return len(tandas) or None


def _bloques_de_rodeo(visitas: list) -> list:
    """Un número de bloque por visita: sube cada vez que EMPIEZA una corrida
    larga de un rodeo distinto.

    Las corridas cortas (≤ `rutina.UMBRAL_CORRIDA_MEZCLA`) y las vacas sin
    rodeo (el comodín no tiene) NO abren bloque: heredan el de la corrida
    anterior. Es la pieza que faltaba, y sale de un dato medido — el 11/08 en La
    Martina, un bloque de 796 ordeños tenía 109 corridas por rodeo con mediana
    de largo 1 pero máximos de 76 y 122, o sea RODEOS QUE SÍ ENTRAN EN BLOQUE
    con vacas sueltas salpicadas en el medio. Tratando cada suelta como un
    cambio de rodeo, "el hueco entre rodeos" pasaba a ser el hueco entre
    cualquier par de vacas y la métrica no medía nada. Las sueltas ya tienen su
    propio componente: `mezcla_rodeos`."""
    bloques, actual, grupo_actual = [], 0, None
    i = 0
    while i < len(visitas):
        g = visitas[i]["grupo"]
        j = i
        while j < len(visitas) and visitas[j]["grupo"] == g:
            j += 1
        largo = j - i
        if g is not None and largo > rutina.UMBRAL_CORRIDA_MEZCLA and g != grupo_actual:
            actual += 1
            grupo_actual = g
        bloques.extend([actual] * largo)
        i = j
    return bloques


# --- Tiempo muerto de la sala: SALA PARADA --------------------------------
# DEFINICIÓN (acordada con el tambo el 07/10/2026): un tiempo muerto es un
# tramo en que NO HAY NINGUNA VACA ORDEÑÁNDOSE, en los dos lados a la vez,
# entre el primer y el último ordeño de la sesión. La vaca "ordeña" de su
# arranque de leche a su retiro (`hora_coloc` → `hora_fin`).
#
# POR QUÉ NO LA DEFINICIÓN ANTERIOR. Antes se medía el tiempo entre la
# identificación de la última vaca de un rodeo y la primera del siguiente, y se
# penalizaba solo lo que pasara 3 veces la MEDIANA DE LA PROPIA SESIÓN. En San
# José esa mediana es de 8 a 10 minutos (el tramo incluye el ordeño en curso de
# la otra mangada), así que hacían falta ~30 minutos de espera para perder un
# punto: casi todas las sesiones daban 100% con la sala parada varios minutos
# entre rodeos. Era calificar a la sala contra sí misma.
#
# Medido en San José, 42 sesiones de 14 días: la sala parada entre rodeos dura
# una mediana de 2,4 min (p75 3,4, máx 11,9); dentro de un rodeo 1,0 min (p75
# 1,7, máx 15,2); y en total 3,2% de la sesión (máx 11,1%). El arranque llega a
# 8 vacas ordeñándose a la vez en 1,0 min de mediana (máx 1,8).
#
# TOLERANCIAS ABSOLUTAS, que fija el tambo (⚙ Configuración) y no la sesión:
# lo que pasa de la tolerancia es EXCESO, y el puntaje baja hasta 0 cuando el
# exceso acumulado de la sesión llega a EXCESO_CERO_S. Los valores por defecto
# salen de los p75 medidos arriba, no de una regla genérica.
TOL_CAMBIO_RODEO_S = 180     # sala parada aceptable al cambiar de rodeo
TOL_MANGADA_S = 120          # sala parada aceptable dentro de un rodeo
TOL_ARRANQUE_S = 180         # hasta ARRANQUE_VACAS ordeñando a la vez
ARRANQUE_VACAS = 8
EXCESO_CERO_S = 15 * 60      # exceso acumulado con el que el puntaje llega a 0

# (clave en la configuración del tambo, rótulo, valor de fábrica) para ⚙ Configuración › Calificación de ordeño.
TOLERANCIAS = [
    ("tol_cambio_rodeo_s", "Sala parada al cambiar de rodeo", TOL_CAMBIO_RODEO_S),
    ("tol_mangada_s", "Sala parada entre mangadas", TOL_MANGADA_S),
    ("tol_arranque_s", f"Arranque hasta {ARRANQUE_VACAS} vacas", TOL_ARRANQUE_S),
]


def _tolerancias(tambo) -> dict:
    """Las tres tolerancias del tambo (⚙ Configuración), o las de arriba."""
    cfg = {}
    if tambo:
        try:
            import configuracion_tambo
            cfg = configuracion_tambo.config_de(tambo) or {}
        except Exception:  # noqa: BLE001 -- sin config, valen los defectos
            cfg = {}
    return {
        "rodeo": cfg.get("tol_cambio_rodeo_s") or TOL_CAMBIO_RODEO_S,
        "mangada": cfg.get("tol_mangada_s") or TOL_MANGADA_S,
        "arranque": cfg.get("tol_arranque_s") or TOL_ARRANQUE_S,
    }


def _tramos_sala_parada(visitas: list) -> tuple:
    """(huecos, arranque_s): los tramos en que ninguna vaca estuvo ordeñándose
    y cuánto tardó la sala en llegar a `ARRANQUE_VACAS` vacas a la vez.

    Cada hueco es (desde, hasta, indice de la última vaca que terminó antes,
    indice de la primera que empezó después). Los índices sirven para saber si
    el hueco cae en un cambio de rodeo."""
    eventos = []
    for i, v in enumerate(visitas):
        ini, fin = v.get("hora_coloc"), v.get("hora_fin")
        if ini and fin and fin > ini:
            eventos.append((ini, 1, i))
            eventos.append((fin, -1, i))
    if not eventos:
        return [], None
    eventos.sort(key=lambda e: (e[0], e[1]))   # a igual instante, primero los retiros
    huecos, n, desde, i_fin, arranque_s = [], 0, None, None, None
    primero = eventos[0][0]
    for t, delta, i in eventos:
        if delta == -1:
            n -= 1
            if n == 0:
                desde, i_fin = t, i
        else:
            if n == 0 and desde is not None and t > desde:
                huecos.append((desde, t, i_fin, i))
            n += 1
            desde = None
            if arranque_s is None and n >= ARRANQUE_VACAS:
                arranque_s = (t - primero).total_seconds()
    return huecos, arranque_s


def _min(s: float) -> str:
    return f"{round(s / 60, 1):g}".replace(".", ",")


def _huecos_por_rodeo(visitas: list, duracion_seg: float, nombres: dict | None = None,
                      tol: dict | None = None) -> dict:
    """Los dos componentes de tiempo muerto, sobre la SALA PARADA (ver arriba).

    `s3` ("entre grupos") junta los huecos que caen en un cambio de rodeo y el
    arranque tardío de la sesión. `s4` ("manejo de corral") los huecos DENTRO
    del turno de un mismo rodeo. Los dos puntúan contra tolerancias absolutas.

    El corte por rodeo usa `_bloques_de_rodeo`: una corrida corta de otro rodeo
    (una vaca suelta) no cuenta como cambio, ya la mide `mezcla_rodeos`."""
    tol = tol or _tolerancias(None)
    cobertura = _cobertura_fin(visitas)
    if cobertura < FIN_VALIDO_MIN:
        # Con fines desconocidos la sala "parece" parada cuando no lo estuvo
        # (ver `FIN_VALIDO_MIN`): sin dato, no se puntúa ni se listan hallazgos.
        info = _sin_fin_suficiente("la sala parada", cobertura)
        return {"s3": None, "s4": None, "info3": info, "info4": info, "hallazgos": []}
    bloques = _bloques_de_rodeo(visitas)
    huecos, arranque_s = _tramos_sala_parada(visitas)
    nombre = (lambda g: "sin grupo" if g is None else (nombres.get(g, g) if nombres else g))
    cambia_rodeo = len(set(bloques)) > 1
    # El rodeo de cada bloque = el primero que tuvo grupo. Se nombra por BLOQUE y
    # no por la última vaca que terminó: esa puede ser una suelta de otro rodeo, y
    # el texto decía "10 → 10" para el arranque de una sesión (6 vacas sueltas y
    # 25 minutos de pausa antes del flujo real).
    grupo_bloque = {}
    for i, b in enumerate(bloques):
        if grupo_bloque.get(b) is None:
            grupo_bloque[b] = visitas[i].get("grupo")

    inter, intra, hallazgos = [], [], []
    for desde, hasta, i_a, i_b in huecos:
        g = (hasta - desde).total_seconds()
        if bloques[i_a] != bloques[i_b]:
            inter.append(g)
            tope, kind = tol["rodeo"], "hueco_grupo"
            donde = (f"al cambiar de rodeo ({nombre(grupo_bloque[bloques[i_a]])} → "
                     f"{nombre(grupo_bloque[bloques[i_b]])})")
        else:
            intra.append(g)
            tope, kind = tol["mangada"], "vacio"
            donde = "dentro del mismo rodeo"
        if g > tope:
            hallazgos.append({
                "tipo": kind, "severidad": g - tope, "puesto": None, "rp": None,
                "texto": f"Sala parada {_min(g)} min, sin ninguna vaca ordeñándose "
                         f"({desde.strftime('%H:%M')}–{hasta.strftime('%H:%M')}) {donde}: "
                         f"{_min(g - tope)} min más de lo aceptable ({_min(tope)} min)."})

    exceso_arranque = max(0.0, (arranque_s or 0) - tol["arranque"])
    if exceso_arranque > 0:
        hallazgos.append({
            "tipo": "hueco_grupo", "severidad": exceso_arranque, "puesto": None, "rp": None,
            "texto": f"Arranque lento: tardó {_min(arranque_s)} min en tener {ARRANQUE_VACAS} vacas "
                     f"ordeñándose a la vez ({_min(exceso_arranque)} min más de lo aceptable, "
                     f"{_min(tol['arranque'])} min)."})

    exceso_inter = sum(max(0.0, g - tol["rodeo"]) for g in inter) + exceso_arranque
    exceso_intra = sum(max(0.0, g - tol["mangada"]) for g in intra)
    puntaje = lambda exceso: 100.0 * max(0.0, 1 - exceso / EXCESO_CERO_S)  # noqa: E731
    parada = sum((h - d).total_seconds() for d, h, _, _ in huecos)
    resumen = (f" En total la sala estuvo parada {_min(parada)} min "
               f"({round(100 * parada / duracion_seg) if duracion_seg else 0}% de la sesión).")

    if not cambia_rodeo and exceso_arranque == 0:
        s3, info3 = None, "Esta sesión tuvo un solo rodeo, así que no hay cambio de rodeo que medir."
    else:
        s3 = puntaje(exceso_inter)
        info3 = (f"{_min(exceso_inter)} min de exceso sobre lo aceptable en {len(inter)} cambio(s) de "
                 f"rodeo (hasta {_min(tol['rodeo'])} min cada uno) y en el arranque (hasta "
                 f"{_min(tol['arranque'])} min con {ARRANQUE_VACAS} vacas).{resumen}")
    s4 = puntaje(exceso_intra)
    info4 = (f"{_min(exceso_intra)} min de exceso sobre lo aceptable en {len(intra)} hueco(s) dentro de un "
             f"rodeo (hasta {_min(tol['mangada'])} min cada uno).")
    return {"s3": s3, "s4": s4, "info3": info3, "info4": info4, "hallazgos": hallazgos}


def _opciones_score(umbral_prep_s, tambo=None):
    """Los argumentos comunes de `analizar_dia`/`resumen_dia`. El objetivo de
    entrada→leche sale del tambo (`umbral_prep_s`, de ⚙ Configuración) y, si no
    lo definió, el componente no se puntúa: ver `UMBRAL_PREP_S`."""
    umbral = umbral_prep_s or UMBRAL_PREP_S
    tol = _tolerancias(tambo)
    return {"ocupacion_fn": _vacio_entre_mangadas,
            "huecos_fn": lambda visitas, dur, nombres=None: _huecos_por_rodeo(visitas, dur, nombres, tol),
            "umbral_prep_s": umbral, "mide_colocacion": umbral is not None,
            "prep_max_s": PREP_MAX_S, "prep_label": PREP_LABEL,
            "sin_prep_info": PREP_SIN_UMBRAL, "incluir_sin_grupo": True,
            "fin_valido_min": FIN_VALIDO_MIN, "arranque_creible_s": PREP_MAX_S}


def analizar_dia(tambo: str, columns, rows, fecha: str, grupos=None, pesos=None,
                 max_sesiones=None, nombres=None, umbral_prep_s=None,
                 identificacion_pct=None, pesos_incidentes=None) -> dict:
    # `tambo` no hace falta acá — queda en la firma solo para cumplir la
    # interfaz común (ver salas/rotativa.py). `pesos_defecto=PESOS` (el de
    # ESTA sala, no el de rutina.py): sin esto, `rutina.normalizar_pesos`
    # completa contra el universo de la rotativa y le cuela "paradas_rotativa"
    # a la convencional, que no tiene brazo automático que reemplazar a mano.
    # `grupos or None`: una lista vacía es «no se encontró ningún rodeo» (ver AVISO_SIN_RODEOS), no «ninguno».
    return rutina.analizar_dia(columns, rows, fecha, grupos or None, pesos or PESOS, max_sesiones,
                               nombres, identificacion_pct=identificacion_pct,
                               pesos_incidentes=pesos_incidentes or PESOS_INCIDENTES,
                               pesos_defecto=PESOS,
                               **_opciones_score(umbral_prep_s, tambo), corte=dia_tambo.hora(tambo))


def resumen_dia(tambo: str, columns, rows, fecha: str, grupos=None, pesos=None,
                max_sesiones=None, nombres=None, umbral_prep_s=None,
                identificacion_pct=None, pesos_incidentes=None):
    return rutina.resumen_dia(columns, rows, fecha, grupos or None, pesos or PESOS, max_sesiones,
                              nombres, identificacion_pct=identificacion_pct,
                              pesos_incidentes=pesos_incidentes or PESOS_INCIDENTES,
                              pesos_defecto=PESOS,
                              **_opciones_score(umbral_prep_s, tambo), corte=dia_tambo.hora(tambo))


# LOS CUATRO TRAMOS DE FLUJO DE ALPRO VIENEN ×100, y esto es una trampa cara.
# Medido sobre 30.949 ordeños de La Martina contra 643.474 de La Ponderosa:
#
#     tramo      0-15s   15-30s   30-60s   60-120s   AverageFlow   PeakFlow
#     rotativa    0,85     2,71     2,58      3,79       2,84        4,86
#     Alpro         65      138      141       216       2,17        4,39
#
# `AverageFlow` y `PeakFlow` coinciden en escala; los tramos no. Corriendo los
# umbrales de la rotativa tal cual (bimodalidad con inicio ≥0,2 y arranque
# lento <0,5 kg/min) daba 100% de bimodalidad y 0% de arranque lento en TODOS
# los ordeños: el tambo entero diagnosticado como catástrofe por un factor de
# escala. Se normaliza en la consulta para que aguas abajo todo sea kg/min y
# los umbrales sean los mismos para las dos salas.
ESCALA_FLUJO = 0.01


def sql_flujo_ordenios(desde: str, hasta: str) -> str:
    """Un renglón por ordeño con la curva en cuatro tramos, YA convertida a
    kg/min (ver `ESCALA_FLUJO`). Mismo contrato que en la rotativa."""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    e = ESCALA_FLUJO
    return f"""
        SELECT b.Number AS rp,
               ex.FlowZerotoFifteen   * {e} AS f0_15,
               ex.FlowFifteentoThirty * {e} AS f15_30,
               ex.FlowThirtyToSixty   * {e} AS f30_60,
               ex.FlowSixtyTo120      * {e} AS f60_120,
               ex.AverageFlow AS f_prom,
               ex.PeakFlow    AS f_pico
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN BasicAnimal b ON b.OID = y.BasicAnimal
        WHERE ex.FlowZerotoFifteen IS NOT NULL
          AND y.BeginTime >= DESDE_CORTE('{desde}')
          AND y.BeginTime < DATEADD(day, 1, DESDE_CORTE('{hasta}'))
        OPTION (MAX_GRANT_PERCENT = 25)
    """


# --- Pantalla de Flujos -----------------------------------------------------
# ESTA SALA NO PUBLICA SU UMBRAL DE RETIRADA. `CMSMpcSetting` no existe y no hay
# NINGUNA columna TakeoffLimit/LowFlowLimit en todo el esquema (se buscó en
# sys.columns). El flujo al que se retiró cada pezonera SÍ está
# (`TakeOffFlow`, 31.266 filas, 0 a 4,7 kg/min), pero sin el umbral configurado
# del equipo no se puede clasificar cada retirada en temprana / en objetivo /
# tardía, que es la banda ±25% del informe de DelPro.
#
# Se deja en NULL y la pantalla lo dice, en vez de inventar un umbral: un
# número inventado ahí no es un dato incompleto, es un diagnóstico falso sobre
# el equipo. Es la misma regla que ya está en CLAUDE.md ("NO inventarlos ni
# hacerlos editables"), aplicada al caso que esa regla no contemplaba.
PUBLICA_UMBRAL_RETIRADA = False

# La duración del ordeño no viene como columna (no hay `IsoDuration`): se
# calcula del intervalo, que es exactamente lo que esa columna guarda en la
# rotativa (verificado en su momento: IsoDuration = EndTime - BeginTime).
# Con un fin de relleno (`_FIN_VALIDO` en NULL) da NULL, que AVG ignora.
# El de las 21:00, medido en La Martina, backup del 02/11: 26/10 526 ordeños, 27/10
# 1.172 (el 46% del día), 28/10 777, 29/10 53, 30/10 62, 01/11 63; los otros días 0. La
# "duración" daba de -10.000 a -40.000 s y arrastraba el promedio del día a negativo.
# Los 40 ordeños que arrancaron en los minutos previos (20:50-20:59) tienen fin >
# comienzo por 23-204 s: si el registro se grabó después de las 21:00, esa duración
# falsa pasa igual (40 de ~22.400 filas del 24/10 al 01/11, 0,2%). Atraparla pide
# fijar las 21:00 (atado a la zona horaria del tambo), así que queda sin tocar.
_DUR_SEG = f"DATEDIFF(second, y.BeginTime, {_FIN_VALIDO})"

# `LowFlowDurationInSec` (segundos de flujo bajo al inicio) NO TIENE
# EQUIVALENTE. Lo más parecido es `LowMilkFlowPercentage`, que es un PORCENTAJE
# del ordeño, no segundos: son medidas distintas y convertir una en otra
# requeriría suponer la duración. Va en NULL — el frontend ya sabe mostrar
# "sin datos" cuando falta una serie.
_COLOC_SEG = "NULL"

_FLUJOS_PROM_CONV = f"""
       AVG(ex.FlowZerotoFifteen   * {ESCALA_FLUJO}) AS f_0_15,
       AVG(ex.FlowFifteentoThirty * {ESCALA_FLUJO}) AS f_15_30,
       AVG(ex.FlowThirtyToSixty   * {ESCALA_FLUJO}) AS f_30_60,
       AVG(ex.FlowSixtyTo120      * {ESCALA_FLUJO}) AS f_60_120,
       AVG(ex.TakeOffFlow) AS f_retirada"""

_BIMODAL_CONV = f"""
       100.0 * SUM(CASE WHEN ex.FlowZerotoFifteen * {ESCALA_FLUJO} >= {rutina.BIMODAL_INICIO_MIN}
                         AND ex.FlowFifteentoThirty < ex.FlowZerotoFifteen
                        THEN 1 ELSE 0 END) / COUNT(*) AS pct_bimodal,
       100.0 * SUM(CASE WHEN ex.FlowZerotoFifteen * {ESCALA_FLUJO} < 0.5
                        THEN 1 ELSE 0 END) / COUNT(*) AS pct_arranque_lento"""


def _rango_conv(desde: str, hasta: str) -> str:
    """El rango va sobre `BeginTime` (arranque de leche), no sobre la
    identificación: acá la ID puede caer minutos antes o incluso después
    (ver MIDE_COLOCACION), así que como eje de tiempo no sirve."""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"y.BeginTime >= DESDE_CORTE('{desde}') AND y.BeginTime < DATEADD(day, 1, DESDE_CORTE('{hasta}'))"


def sql_flujos_por_dia(desde: str, hasta: str, retirada_min=None, retirada_max=None) -> str:
    """Serie diaria. `retirada_min`/`retirada_max` se aceptan para respetar la
    interfaz común pero SE IGNORAN: ver PUBLICA_UMBRAL_RETIRADA."""
    return f"""
        SELECT DIA_TAMBO(y.BeginTime) AS fecha,
               COUNT(*) AS ordenos,
               {_FLUJOS_PROM_CONV},
               AVG(ex.AverageFlow) AS f_prom,
               AVG(ex.PeakFlow)    AS f_pico,
               AVG({_DUR_SEG} * 1.0) AS dur_seg,
               {_COLOC_SEG} AS coloc_seg,
               AVG(y.TotalYield) AS litros_bajada,
               NULL AS pct_bajo_min,
               NULL AS pct_sobre_max,
               100.0 * SUM(CASE WHEN ex.ManualMode <> 0 THEN 1 ELSE 0 END)
                     / COUNT(*) AS pct_manual,
               100.0 * SUM(CASE WHEN ex.ManualDetach = 1 THEN 1 ELSE 0 END)
                     / COUNT(*) AS pct_retiro_manual,
               100.0 * SUM(CASE WHEN ex.ForcedRetract = 1 THEN 1 ELSE 0 END)
                     / COUNT(*) AS pct_forzada,
               {_BIMODAL_CONV}
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        WHERE {_rango_conv(desde, hasta)} AND ex.FlowZerotoFifteen IS NOT NULL
        GROUP BY DIA_TAMBO(y.BeginTime)
        ORDER BY fecha
        OPTION (MAX_GRANT_PERCENT = 20)
    """


def sql_flujos_por_grupo(desde: str, hasta: str) -> str:
    """Curva promedio por grupo. Igual que en la rotativa, usa el grupo ACTUAL
    del animal: la base no guarda el grupo del día del ordeño.

    No se filtra por `CMSGroupMilkSetting.EnableMilking` (esa tabla no existe
    acá): se toman los grupos que efectivamente aparecen ordeñando, que es el
    mismo criterio que usa `sql_grupos()` de este módulo."""
    return f"""
        SELECT g.Number AS grupo_num, g.Name AS grupo,
               COUNT(*) AS ordenos,
               {_FLUJOS_PROM_CONV}
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN BasicAnimal b ON b.OID = y.BasicAnimal AND b.GCRecord IS NULL
        JOIN AnimalGroup ag ON ag.OID = b.[Group]
        JOIN AbstractGroup g ON g.OID = ag.OID AND g.GCRecord IS NULL
        WHERE {_rango_conv(desde, hasta)} AND ex.FlowZerotoFifteen IS NOT NULL
        GROUP BY g.Number, g.Name
        ORDER BY g.Number
        OPTION (MAX_GRANT_PERCENT = 20)
    """


def sql_ultimo_dia_ordeno() -> str:
    """Último día con ordeños de la base (`aaaa-mm-dd`). La pestaña "Rodeos por
    día" arma su ventana hacia atrás desde ahí, no desde hoy: las copias suelen
    venir con atraso (la de La Martina termina el 28/8) y una ventana que
    termina en hoy saldría vacía."""
    return "SELECT CONVERT(varchar(10), DIA_TAMBO(MAX(BeginTime)), 120) AS ultimo FROM SessionMilkYield"


def sql_flujos_rodeos_dia(desde: str, hasta: str) -> str:
    """Un renglón por (día, rodeo DEL DÍA): ordeños, vacas, kg y los promedios de
    flujo, duración y bimodalidad. Alimenta la pestaña "Rodeos por día" de
    Rutina de ordeño (cómo evoluciona cada rodeo día a día).

    EL RODEO ES EL DEL DÍA, no el actual: sale de `AnimalDaily.AnimalGroup` (la
    misma fuente que el análisis de RCS). `SessionMilkYieldEx.MilkingGroup`
    viene vacío en TODAS las filas de La Martina (medido: 19.658 de 19.658 en
    NULL), así que no sirve. `AnimalDaily` cubre el 100% de los ordeños (35.975
    de 35.975 en 14 días) y en el 8% el rodeo de ese día era OTRO que el de hoy:
    con el rodeo actual, la historia de un rodeo cambiaría sola cada vez que se
    mueven vacas (ver CLAUDE.md, "Los DOS criterios de rodeo").

    Se devuelven `kg` (suma) y `vacas` (distintas ese día en ese rodeo) además de
    los promedios, para que el frontend arme el total del tambo ponderando por
    ordeños sin volver a la base.

    EL RANGO DE `ad.[Date]` ES OBLIGATORIO aunque parezca redundante con la
    igualdad contra `DIA_TAMBO(y.BeginTime)`: sin él el optimizador no usa el
    índice por fecha de AnimalDaily y la consulta pasa de 0,1 s a 38 s con solo 7
    días (medido en La Martina, `y+ex+ad` con y sin el rango). Con la ventana
    literal en ambos lados la consulta de 7 días (sin agregados) quedó en 0,1 s.
    Medida completa sobre La Martina (backup del 02/11, caché tibia): 7 días 0,8 s,
    30 días 1,6 s, 90 días 5,5 s. En frío la primera pasada lee de disco y tarda 35-45 s."""
    d, h = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT CONVERT(varchar(10), DIA_TAMBO(y.BeginTime), 120) AS fecha,
               g.Name AS grupo, g.Number AS numero,
               COUNT(*) AS ordenos,
               COUNT(DISTINCT y.BasicAnimal) AS vacas,
               SUM(y.TotalYield) AS kg,
               {_FLUJOS_PROM_CONV},
               AVG(ex.AverageFlow) AS f_prom,
               AVG(ex.PeakFlow) AS f_pico,
               AVG(ex.LowMilkFlowPercentage * 1.0) AS pct_bajo,
               AVG({_DUR_SEG} * 1.0) AS dur_seg,
               {_BIMODAL_CONV}
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN BasicAnimal b ON b.OID = y.BasicAnimal AND b.GCRecord IS NULL AND b.Number > 0
        JOIN AnimalDaily ad ON ad.BasicAnimal = y.BasicAnimal
                           AND ad.[Date] >= '{d}' AND ad.[Date] < DATEADD(day, 1, '{h}')
                           AND ad.[Date] = DIA_TAMBO(y.BeginTime) AND ad.GCRecord IS NULL
        JOIN AbstractGroup g ON g.OID = ad.AnimalGroup AND g.GCRecord IS NULL
        WHERE {_rango_conv(desde, hasta)} AND ex.FlowZerotoFifteen IS NOT NULL
        GROUP BY DIA_TAMBO(y.BeginTime), g.Name, g.Number
        ORDER BY fecha, g.Number
        OPTION (MAX_GRANT_PERCENT = 20)
    """


def sql_flujos_distribucion(desde: str, hasta: str) -> str:
    """Histograma conjunto de flujo promedio y pico, en cajones de 1 kg/min.
    `AverageFlow`/`PeakFlow` YA están en kg/min en esta sala (no se escalan:
    los ×100 son solo los cuatro tramos)."""
    bp = "CASE WHEN ex.AverageFlow >= 9.5 THEN 10 ELSE CAST(ROUND(ex.AverageFlow, 0) AS int) END"
    bk = "CASE WHEN ex.PeakFlow >= 9.5 THEN 10 ELSE CAST(ROUND(ex.PeakFlow, 0) AS int) END"
    return f"""
        SELECT {bp} AS bin_prom, {bk} AS bin_pico, COUNT(*) AS n
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        WHERE {_rango_conv(desde, hasta)}
          AND ex.AverageFlow >= 0 AND ex.PeakFlow >= 0
        GROUP BY {bp}, {bk}
        OPTION (MAX_GRANT_PERCENT = 20)
    """


def sql_flujos_por_deo(desde: str, hasta: str) -> str:
    """Bimodalidad y duración por tramo de días en ordeño. Los tramos de DEL
    son los MISMOS que en la rotativa (se reusa `flujos._CASE_DEO`, que ya
    escribe sobre el alias `d`): si cada sala cortara distinto, los dos tambos
    no se podrían comparar."""
    import flujos
    return f"""
        SELECT {flujos._CASE_DEO} AS deo,
               COUNT(*) AS ordenos,
               {_BIMODAL_CONV},
               AVG({_DUR_SEG} * 1.0) AS dur_seg,
               {_COLOC_SEG} AS coloc_seg
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN AnimalDaily d ON d.OID = y.AnimalDaily
        WHERE {_rango_conv(desde, hasta)} AND d.DIM IS NOT NULL
          AND ex.FlowZerotoFifteen IS NOT NULL
        GROUP BY {flujos._CASE_DEO}
        OPTION (MAX_GRANT_PERCENT = 20)
    """


def sql_flujos_del_dia(desde: str, hasta: str) -> str:
    """Flujo por tramo de DEL y por día (Análisis de Producción). Mismas columnas que
    `flujos.sql_por_deo_dia`, con `pct_bajo` (porcentaje de flujo bajo, que es lo que
    mide esta sala) en lugar de `coloc_seg` (segundos, que no tiene).

    El rango de `d.[Date]` se repite aunque el enlace `y.AnimalDaily` ya la
    acote: es el mismo caso que en `sql_flujos_rodeos_dia`, el optimizador no usa
    el índice por fecha de AnimalDaily sin él. La bajada puede estar enlazada al
    `AnimalDaily` del día anterior o siguiente (el enlace directo no coincide
    con la fecha del ordeño en 1/3 de los casos), por eso se ensancha un día."""
    import flujos
    d, h = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT CONVERT(varchar(10), DIA_TAMBO(y.BeginTime), 120) AS fecha,
               {flujos._CASE_DEO} AS banda, COUNT(*) AS ordenos,
               {_FLUJOS_PROM_CONV},
               AVG(ex.AverageFlow) AS f_prom,
               AVG(ex.PeakFlow)    AS f_pico,
               AVG(ex.LowMilkFlowPercentage * 1.0) AS pct_bajo,
               AVG({_DUR_SEG} * 1.0) AS dur_seg,
               {_COLOC_SEG} AS coloc_seg,
               {_BIMODAL_CONV}
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN BasicAnimal b ON b.OID = y.BasicAnimal AND b.GCRecord IS NULL AND b.Number > 0
        JOIN AnimalDaily d ON d.OID = y.AnimalDaily
                          AND d.[Date] >= DATEADD(day, -1, '{d}')
                          AND d.[Date] < DATEADD(day, 2, '{h}')
        WHERE {_rango_conv(desde, hasta)} AND d.DIM IS NOT NULL
          AND ex.FlowZerotoFifteen IS NOT NULL
        GROUP BY DIA_TAMBO(y.BeginTime), {flujos._CASE_DEO}
        ORDER BY fecha
        OPTION (MAX_GRANT_PERCENT = 20)
    """


def sql_flujos_tiempo_fuera(desde: str, hasta: str) -> str:
    """Por día: segundos promedio POR VACA entre bajadas del mismo día.

    Mismo cálculo en dos pasos que la rotativa (`flujos.sql_tiempo_fuera`), y
    no un promedio de huecos sueltos: primero se SUMAN los huecos de cada vaca
    en el día y recién después se promedia entre vacas. Son números distintos
    -uno responde "cuánto dura un hueco", el otro "cuánto tiempo pasa afuera
    una vaca en el día"- y este último es el que muestra la pantalla. Los
    alias tienen que ser los que espera `flujos.analizar`.

    Es una ESTIMACIÓN, igual que en la rotativa: la base no tiene sensores de
    entrada/salida al corral, así que el hueco mezcla comida, descanso,
    caminata y espera. Mismas guardas de plausibilidad y mismo criterio de
    descartar el hueco nocturno (solo huecos dentro del mismo día)."""
    import flujos
    return f"""
        WITH visitas AS (
          SELECT y.BasicAnimal, DIA_TAMBO(y.BeginTime) AS fecha,
                 y.BeginTime AS inicio,
                 LAG(y.BeginTime) OVER (
                   PARTITION BY y.BasicAnimal ORDER BY y.BeginTime
                 ) AS inicio_anterior
          FROM SessionMilkYield y
          WHERE {_rango_conv(desde, hasta)}
        ),
        huecos AS (
          SELECT BasicAnimal, fecha,
                 DATEDIFF(second, inicio_anterior, inicio) AS gap_seg
          FROM visitas
          WHERE inicio_anterior IS NOT NULL
            AND DIA_TAMBO(inicio_anterior) = fecha
            AND DATEDIFF(second, inicio_anterior, inicio)
                BETWEEN {flujos.GAP_MIN_SEG} AND {flujos.GAP_MAX_SEG}
        ),
        por_vaca_dia AS (
          SELECT BasicAnimal, fecha, SUM(gap_seg) AS seg_fuera
          FROM huecos GROUP BY BasicAnimal, fecha
        )
        SELECT fecha, AVG(seg_fuera * 1.0) AS seg_fuera_prom, COUNT(*) AS vacas_con_dato
        FROM por_vaca_dia
        GROUP BY fecha
        HAVING COUNT(*) >= {flujos.VACAS_FUERA_MIN}
        ORDER BY fecha
        OPTION (MAX_GRANT_PERCENT = 20)
    """

def sql_rendimiento(desde: str, hasta: str) -> str:
    """Igual que `sql_rutina`, + el kg de cada visita — para "Rendimiento Sala".

    NO se filtra `IdTimestamp IS NOT NULL`, por el mismo motivo que en la
    rotativa (ver el detalle medido en `rutina.sql_rendimiento`): un ordeño
    cuya identificación falló sigue siendo un ordeño real con leche, y
    excluirlo desviaba todas las métricas de la pantalla. Acá el respaldo de
    hora es `BeginTime` (arranque de leche), que en esta sala existe siempre
    porque la fila SALE de `SessionMilkYield`.

    OJO: esto está portado del arreglo de la rotativa, donde sí se pudo medir
    contra el reporte de DelPro. En una sala convencional real todavía no se
    verificó cuántas filas tienen `IdTimestamp` nulo — si son cero, el cambio
    no altera nada; si no, las incluye, que es lo correcto."""
    return f"""
        SELECT ex.MPCNo AS puesto, b.Number AS rp, b.[Group] AS grupo,
               ex.IdTimestamp AS hora_id, y.BeginTime AS hora_creacion,
               y.BeginTime AS hora_coloc, {_FIN_VALIDO} AS hora_fin,
               y.TotalYield AS kg, CAST(ex.ForcedRetract AS int) AS retirada_forzada,
               NULL AS rotacion, NULL AS turno,
               ex.SideNo AS lado, ex.BatchNo AS bloque
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN BasicAnimal b ON b.OID = y.BasicAnimal
        WHERE {_en_ventana(desde, hasta, 6, 6)}
        ORDER BY COALESCE(ex.IdTimestamp, y.BeginTime), y.OID
        OPTION (MAX_GRANT_PERCENT = 25)
    """


def sql_devolucion(desde: str, hasta: str) -> str:
    """Los ordeños de una semana para la «Devolución semanal»: las columnas de `devolucion.COLUMNAS`.

    El margen es de 12 h antes y 18 h después de las fechas pedidas: la madrugada del lunes siguiente es del domingo (el
    día de tambo arranca más tarde). Pezonera y leche son `BeginTime`: acá no hay un registro aparte de la colocación.
    No se filtra `IdTimestamp IS NOT NULL` (ver `sql_rutina`)."""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT COALESCE(ex.IdTimestamp, y.BeginTime) AS hora, ex.IdTimestamp AS hora_id,
               y.BeginTime AS hora_pezonera, y.BeginTime AS hora_leche, {_FIN_VALIDO} AS hora_fin,
               ex.MPCNo AS puesto, ex.SideNo AS lado, ex.BatchNo AS tanda,
               NULL AS vuelta, NULL AS sesion_maquina, y.SessionNo AS numero,
               CASE WHEN b.Number = 0 OR b.Number IS NULL THEN 1 ELSE 0 END AS comodin,
               ex.NoOfReattaches AS recolocaciones, ex.Slips AS deslizamientos, ex.KickOffs AS patadas,
               CAST(ex.ForcedRetract AS int) AS forzada
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN BasicAnimal b ON b.OID = y.BasicAnimal
        WHERE {_en_ventana(desde, hasta, 12, 18, dia="'{}'")}
        ORDER BY COALESCE(ex.IdTimestamp, y.BeginTime), y.OID
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


UNIDADES_DE_A_UN_DIA = False   # las dos semanas juntas salen en un segundo (ver `app._traer_unidades`)


def sql_unidades(desde: str, hasta: str, con_hora: bool = False) -> str:
    """Un renglón por ordeño con lo que registró el puesto (las columnas de `unidades.COLUMNAS`), para el análisis por
    unidad de ordeño. `puesto` es `MPCNo` (de 1 a lados × puestos por lado): quién comparte unidad lo decide el cálculo.
    Los tramos de flujo vienen ×100 y se pasan a kg/min. Acá no hay aviso de error del medidor, y el «flujo bajo» es el
    porcentaje del ordeño (`LowMilkFlowPercentage`), no los segundos al arrancar de la rotativa.
    `con_hora` agrega cuándo fue, el número de ordeño de DelPro y el RP (lo usa `chequeo_cruce`)."""
    extra = ", y.BeginTime AS hora, y.SessionNo AS numero, b.Number AS rp" if con_hora else ""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT DATEDIFF(day, '{desde}', DIA_TAMBO(y.BeginTime)) AS dia, ex.MPCNo AS puesto, ex.SideNo AS lado,
               y.BasicAnimal AS animal,
               CASE WHEN b.Number = 0 OR b.Number IS NULL THEN 1 ELSE 0 END AS comodin,
               y.TotalYield AS kg, y.ExpectedYield AS esperado,
               y.RelativeConductivity AS conductividad, 1 AS cond_valida,
               ex.AverageFlow AS flujo_medio, ex.PeakFlow AS flujo_pico,
               ex.FlowZerotoFifteen * 0.01 AS flujo_0_15, ex.FlowFifteentoThirty * 0.01 AS flujo_15_30,
               ex.FlowThirtyToSixty * 0.01 AS flujo_30_60, ex.FlowSixtyTo120 * 0.01 AS flujo_60_120,
               ex.TakeOffFlow AS flujo_retiro, ex.LowMilkFlowPercentage AS bajo_arranque,
               {_DUR_SEG} AS duracion_s,
               ex.Blocks AS bloqueos, ex.Slips AS deslizamientos, ex.KickOffs AS patadas,
               ex.NoOfReattaches AS recolocaciones,
               CAST(ex.ForcedRetract AS int) AS forzada, CAST(ex.ManualDetach AS int) AS retiro_manual,
               CAST(ex.ManualMode AS int) AS modo_manual, NULL AS error_medidor,
               CAST(ex.BlockOverride AS int) AS sobre_bloqueo, CAST(ex.LowYield AS int) AS alarma_baja,
               CAST(ex.ConductivityAlarm AS int) AS alarma_conductividad, CAST(ex.BloodAlarm AS int) AS alarma_sangre{extra}
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        LEFT JOIN BasicAnimal b ON b.OID = y.BasicAnimal
        WHERE y.BeginTime >= DESDE_CORTE('{desde}') AND y.BeginTime < DATEADD(day, 1, DESDE_CORTE('{hasta}'))
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


SQL_COLUMNAS_DETALLADO = None       # acá `ManualID` se sabe dónde está


def sql_detallado(desde: str, hasta: str, tablas_con_manual=()) -> str:
    """Un renglón por ordeño con las columnas de `detallado.COLUMNAS`. No hay registro aparte de la colocación (va el arranque
    de la leche) ni segunda vuelta: queda en NULL."""
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT ex.MPCNo AS puesto, b.Number AS rp, b.[Group] AS grupo, ex.IdTimestamp AS hora_id, y.BeginTime AS hora_creacion,
               y.BeginTime AS hora_pezonera, y.BeginTime AS hora_leche, {_FIN_VALIDO} AS hora_fin, ex.AverageFlow AS flujo,
               NULL AS rotacion, NULL AS sesion_parlor, NULL AS turno, ex.SideNo AS lado, ex.BatchNo AS bloque,
               ex.NoOfReattaches AS recolocaciones, CAST(ex.ManualMode AS int) AS control_manual,
               CAST(ex.ManualDetach AS int) AS retirada_manual, CAST(ex.BlockOverride AS int) AS anulados,
               ex.Slips AS deslizamientos, ex.Blocks AS bloqueos, ex.KickOffs AS patadas,
               CAST(ex.BloodAlarm AS int) AS alarma_sangre, CAST(ex.ConductivityAlarm AS int) AS alarma_conductividad,
               NULL AS segunda_vuelta, CAST(ex.ManualID AS int) AS id_manual
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        LEFT JOIN BasicAnimal b ON b.OID = y.BasicAnimal
        WHERE {_en_ventana(desde, hasta, 6, 6)}
        ORDER BY COALESCE(ex.IdTimestamp, y.BeginTime), y.OID
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


def sql_identificacion(desde: str, hasta: str) -> str:
    """Ordeños que la sala no logró atribuir a una vaca, por día.

    YA SE PUDO MEDIR, y el criterio terminó siendo EL MISMO que el de la
    rotativa: el comodín es `BasicAnimal.Number = 0`. Verificado en La Martina
    del 05 al 11/08/2026: es UN solo animal (un `BasicAnimal` distinto) y se
    lleva 2.728 de 15.665 ordeños, el 17,4%.

    Las dos formas de quedar sin dueño se separan igual que en el reporte de
    DelPro (ver `rutina.sql_identificacion`), y acá también dan distinto:

        sin_lectura   2.677  nunca se leyó el collar (no hay IdTimestamp)
        desconocido      51  se leyó algo, pero no es de ninguna vaca del rodeo

    Y hay 62 ordeños con RP real y sin sello de hora: esos SÍ están
    identificados, solo les falta el momento, así que no cuentan como perdidos.
    """
    desde, hasta = rutina.validar_fecha(desde), rutina.validar_fecha(hasta)
    return f"""
        SELECT DIA_TAMBO(y.BeginTime) AS fecha,
               COUNT(*) AS visitas,
               SUM(CASE WHEN b.Number = 0 THEN 1 ELSE 0 END) AS sin_duenio,
               SUM(CASE WHEN b.Number = 0 THEN y.TotalYield ELSE 0 END) AS kg_sin_duenio,
               SUM(CASE WHEN b.Number = 0 AND ex.IdTimestamp IS NULL
                        THEN 1 ELSE 0 END) AS sin_lectura,
               SUM(CASE WHEN b.Number = 0 AND ex.IdTimestamp IS NOT NULL
                        THEN 1 ELSE 0 END) AS desconocido
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        JOIN BasicAnimal b ON b.OID = y.BasicAnimal
        WHERE y.BeginTime >= DESDE_CORTE('{desde}') AND y.BeginTime < DATEADD(day, 1, DESDE_CORTE('{hasta}'))
        GROUP BY DIA_TAMBO(y.BeginTime)
        ORDER BY fecha
        OPTION (MAX_GRANT_PERCENT = 20)
    """


def armar_identificacion(columns, rows) -> list:
    """Filas de `sql_identificacion` (de ESTA sala) -> mismo shape que
    `rutina.armar_identificacion` (`ordenos`/`desconocidos`/`kg_desconocidos`/
    `pct_identificacion`), para que `/api/rutina/rendimiento` no tenga que
    saber qué sala está mirando — MÁS los dos motivos separados
    (`sin_lectura`/`desconocido_transponder`) que la consulta de esta sala sí
    puede distinguir y la de la rotativa no."""
    idx = {c: i for i, c in enumerate(columns)}
    salida = []
    for r in rows:
        ordenos = int(r[idx["visitas"]] or 0)
        desc = int(r[idx["sin_duenio"]] or 0)
        salida.append({
            "fecha": str(r[idx["fecha"]])[:10],
            "ordenos": ordenos,
            "desconocidos": desc,
            "kg_desconocidos": round(float(r[idx["kg_sin_duenio"]] or 0), 1),
            "pct_identificacion": round(100.0 * (ordenos - desc) / ordenos, 2) if ordenos else None,
            "sin_lectura": int(r[idx["sin_lectura"]] or 0),
            "desconocido_transponder": int(r[idx["desconocido"]] or 0),
        })
    return salida


def analizar_rendimiento(tambo: str, columns, rows, desde: str, hasta: str, max_sesiones=None,
                         nombres=None, grupos_ordene=None) -> list:
    return rutina.analizar_rendimiento(columns, rows, desde, hasta, max_sesiones,
                                       rotaciones_fn=_rotaciones_tandas, nombres=nombres,
                                       grupos_ordene=grupos_ordene, arranque_creible_s=PREP_MAX_S,
                                       corte=dia_tambo.hora(tambo))


def resumen_grupos_dia(tambo: str, columns, rows, fecha: str, grupos_ordene=None, nombres=None) -> dict:
    return rutina.resumen_grupos_dia(columns, rows, fecha, grupos_ordene=grupos_ordene, nombres=nombres,
                                     ocupacion_fn=_vacio_entre_mangadas, corte=dia_tambo.hora(tambo))
