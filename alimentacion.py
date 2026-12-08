# -*- coding: utf-8 -*-
"""Consumo, materia seca y eficiencia de conversión.

Lo que se quiere saber de cada vaca es cuánta leche produce, con qué sólidos, y
cuánto salió darle de comer. Este módulo arma las dos mitades que HOY se pueden
calcular; la tercera —la plata— falta y se explica más abajo.

    kg de sólidos = kg de leche × (% grasa + % proteína) / 100
    conversión    = kg de sólidos / kg de materia seca consumida

LA CONVERSIÓN ES UNA MEDIDA DE GRUPO, NO DE VACA. El TMR se entrega al corral y
no hay comederos individuales: a todas las vacas del grupo se les imputa la
misma materia seca. Entonces, DENTRO de un grupo, ordenar por conversión es
ordenar por kg de sólidos con otro nombre — el dato de comida no agrega nada.
Donde sí agrega es al comparar grupos entre sí y al tambo contra sí mismo en el
tiempo. Medido el 26/07/2026 sobre las cuatro semanas al 21/07:

    Rodeo 2   23,3 kg MS → 3,81 kg sólidos → 0,163
    Rodeo 3   22,3 kg MS → 3,14 kg sólidos → 0,141
    Rodeo 1   23,8 kg MS → 3,24 kg sólidos → 0,136   (vacas frescas, DIM 23)
    Rodeo 5   25,1 kg MS → 2,82 kg sólidos → 0,112   ← come más y convierte peor
    tambo                                    0,129

Los 22 a 25 kg de MS por vaca confirman que el mixer entrega la ración completa:
no hay pastoreo sin contabilizar que arruine la comparación (Haasten tiene el
campo `dryMatterFreeRangePerDay` y para los rodeos de ordeñe está en 0).

SOLO GRUPOS DE ORDEÑE. En preparto el cálculo da 210 kg de MS por vaca, y no es
un error de los datos: el lote alimenta a todas las vacas del corral pero solo
unas pocas están en ordeñe, así que el denominador es una fracción del
numerador. Los grupos que no son de ordeñe quedan EXCLUIDOS del indicador en
vez de mostrarse con un número absurdo.

DE DÓNDE SALE LA MATERIA SECA. Haasten no la entrega hecha: `kgHeads` de cada
lote es el objetivo configurado (24,3 constante), no lo que se entregó. Hay que
calcularla, y se puede porque cada operación del mixer tiene UNA sola receta
(verificado: 314 de 314) y las cargas traen el %MS de cada ingrediente:

    %MS de la receta = Σ(kg del ingrediente × %MS) / Σ(kg del ingrediente)
    kg de MS al lote = kg descargados × %MS de la receta de esa operación

Las cargas y las descargas de una misma operación cierran dentro del 15% en el
74% de los casos y dentro del 4% en los normales, así que la receta identifica
bien la mezcla. Los %MS por receta salen coherentes: ~50,5% las de los rodeos de
ordeñe, 48,8% preparto vaquillonas, 39% preparto vacas y 90,1% recría (que come
balanceado seco, no TMR).

DE DÓNDE SALE LA PLATA. Los 70 ingredientes de Haasten tienen `price: 0` y La
Serenísima solo publica datos físicos, sin importes: ninguno de los dos precios
que hacen falta está en un sistema conectado. Los carga el tambo en una
planilla y los lee `precios_alimentos.py`. Desde el 07/12/2026 los de los
insumos salen además de MixerOne donde el tambo confirmó la unidad, y la
planilla completa los que falten. Con eso este módulo calcula:

    costo de la receta = Σ(kg del ingrediente × $/kg) / Σ(kg del ingrediente)
    costo del lote/día = kg descargados × $/kg de la receta de esa operación
    LITROS LIBRES      = litros producidos − costo del alimento / $ del litro

LOS LITROS LIBRES SON EL MARGEN EXPRESADO EN LITROS, y solo descuentan el
alimento: no hay mano de obra, sanidad, amortizaciones ni estructura. Es el
"litros libres de alimentación" de siempre, no la rentabilidad del tambo.

EL COSTO SE CALCULA SOBRE KG FRESCOS, no sobre materia seca: es como se carga
el mixer, como se factura el insumo y como se descarga al lote. La materia seca
se sigue usando para la conversión, que es otra cuenta.

SI FALTA EL PRECIO DE UN INGREDIENTE, LA RECETA QUEDA SIN COSTO. No se le pone
el promedio de los otros ni se lo cuenta como cero: las dos cosas darían un
costo que parece completo y no lo es, y con eso alguien decide. Se informa qué
proporción de los kg de cada receta tiene precio (`cobertura_precios`) y las
recetas por debajo de `COBERTURA_MIN` no reportan costo.

LA MISMA CONVERSIÓN, CORREGIDA POR LA ENERGÍA DE LA LECHE (06/12/2026). Los kg de
sólidos cuentan grasa y proteína y nada más; la leche también lleva lactosa, y un
kg de leche de 4,2 % de grasa no vale lo que uno de 3,2. La leche corregida por
energía (LCE, «ECM» en inglés) lleva la leche medida a una leche de referencia de
3.140 kJ/kg con la ecuación de Sjaunja et al. (1990), tal como la publican las
tablas de alimentos de Luke (Finlandia), con los componentes en g/kg:

    LCE (kg) = leche (kg) × (38,3·grasa + 24,2·proteína + 16,54·lactosa + 20,7) / 3140
    sin lactosa medida:  × (38,3·grasa + 24,2·proteína + 783,2) / 3140

    eficiencia corregida por energía = kg de LCE / kg de materia seca consumida

Son kJ por gramo de cada componente (16,54 kJ/g = 3,95 kcal/g, la misma lactosa del
NRC 2001). La constante 783,2 = 16,54 × 46,1 + 20,7: la ecuación sin lactosa SUPONE
una lactosa de 4,61 %, y es la que la propia fuente da para cuando no se la midió.

LA LACTOSA SALE DEL CONTROL LECHERO (`MilkTest.Lactose`) Y NO EN TODOS LOS TAMBOS LA
CARGAN. Medido el 06/12/2026 en las copias locales: La Ponderosa 0 de ~14.500
controles desde noviembre de 2025 (la ecuación sin lactosa); San José casi todos
(la mayoría entre 4,8 y 5,3 %); La Martina no tiene ningún control. Por eso se calcula POR VACA: la que tiene lactosa usa la
ecuación completa y la que no, la otra, y la pantalla dice qué parte de la leche
tuvo la lactosa medida (`pct_lactosa_medida`). Nunca se inventa una lactosa.

Es la misma medida de GRUPO que la de sólidos (misma materia seca repartida, mismos
grupos confiables, mismo peso de la leche de cada vaca): sólo cambia cómo se
cuenta lo producido. La de sólidos no se toca.

SIN GRASA NI PROTEÍNA EL ANÁLISIS SALE IGUAL (07/12/2026). Antes, un grupo cuyas vacas
no tenían control lechero desaparecía entero —con su materia seca, su costo y sus
litros libres— y la pantalla decía que no tenía descargas. Ahora la composición puede
venir del control lechero, de lo que informa la usina o cargada a mano (⚙ Configuración,
ver `composicion_leche.py`), y si no hay de ningún lado el grupo sale con la materia
seca, la leche, kg de leche por kg de materia seca y la plata; solo quedan vacías las
columnas de sólidos y de energía.
"""
import collections
import datetime

import composicion_leche
import conciliacion
import rebano

# Referencias de la industria para vacas de alta producción, para que el número
# no quede huérfano en la pantalla. No son metas del tambo: son un contexto.
CONVERSION_BAJA = 0.13
CONVERSION_BUENA = 0.16

# --- Energía de la leche (leche corregida por energía) --------------------------
# Sjaunja et al. (1990), de las tablas de alimentos de Luke. Coeficientes en kJ por
# gramo de cada componente; con el porcentaje (g/kg ÷ 10) la cuenta es 383, 242 y 165,4.
KJ_GRASA, KJ_PROTEINA, KJ_LACTOSA = 38.3, 24.2, 16.54
KJ_OTROS = 20.7                      # kJ/kg del resto de la leche (minerales y demás)
KJ_SIN_LACTOSA = 783.2               # 16,54 × 46,1 + 20,7: la constante de la ecuación sin lactosa
KJ_LECHE_REFERENCIA = 3140.0         # kJ/kg a los que se lleva la leche para ser «corregida»
KJ_POR_MCAL = 4184.0


def energia_leche_kj_kg(grasa_pct, proteina_pct, lactosa_pct=None) -> float:
    """kJ por kg de leche, de su % de grasa, proteína y (si se midió) lactosa.

    Una lactosa en None o en 0 es una lactosa que FALTA —DelPro guarda 0 donde no hubo
    medición—, no una leche sin lactosa: se usa la ecuación sin lactosa de la misma fuente.
    """
    g, p = float(grasa_pct) * 10.0, float(proteina_pct) * 10.0           # % → g/kg
    if lactosa_pct is None or float(lactosa_pct) <= 0:
        return KJ_GRASA * g + KJ_PROTEINA * p + KJ_SIN_LACTOSA
    return KJ_GRASA * g + KJ_PROTEINA * p + KJ_LACTOSA * float(lactosa_pct) * 10.0 + KJ_OTROS


def factor_lce(grasa_pct, proteina_pct, lactosa_pct=None) -> float:
    """Cuántos kg de leche corregida por energía vale 1 kg de esta leche."""
    return energia_leche_kj_kg(grasa_pct, proteina_pct, lactosa_pct) / KJ_LECHE_REFERENCIA


def kj_a_mcal(kj: float) -> float:
    return kj / KJ_POR_MCAL


def _lactosa_de(control):
    """La lactosa medida de una vaca (None si no tiene).

    `.get` y no `["lactosa"]`: lo que ya está guardado en memoria al actualizar la aplicación
    (los cálculos de conversión se guardan media hora) es de antes y no trae la columna."""
    try:
        v = float((control or {}).get("lactosa"))
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _composicion_de_grupo(composicion: dict, del_control: dict = None):
    """La composición que usa un grupo: {pct (grasa+proteína), kj_kg, lactosa_medida, lactosa_manual (partes de la
    leche), fuente}, o None si no hay de ningún lado. `del_control` ya viene promediado de sus vacas controladas."""
    valores, fuente = composicion_leche.elegir(composicion, del_control)
    if fuente is None:
        return None
    if fuente == "control":
        return {**valores, "lactosa_manual": 0.0, "fuente": fuente}
    lactosa = _lactosa_de(valores)
    # La de la usina está medida en el tanque; la cargada a mano no cuenta como medida.
    return {"pct": (valores["grasa"] + valores["proteina"]) / 100.0,
            "kj_kg": energia_leche_kj_kg(valores["grasa"], valores["proteina"], lactosa),
            "lactosa_medida": 1.0 if lactosa is not None and fuente == "usina" else 0.0,
            "lactosa_manual": 1.0 if lactosa is not None and fuente == "manual" else 0.0,
            "fuente": fuente}


# Banda de consumo físicamente posible para una vaca EN ORDEÑE, en kg de materia
# seca por día. Fuera de esta banda el problema no es la vaca: son las descargas
# que no se registraron completas.
#
# No es un umbral inventado para que los números queden lindos. El caso que lo
# motivó: el lote "Enfermeria" (grupo Rodeo 9) tiene 3.142 kg registrados en
# cuatro semanas para 35 vacas — 7,5 kg de MS por vaca y por día — y con eso la
# conversión daba 0,349, más del doble que el mejor rodeo del tambo y por encima
# de lo que permite la biología. Ese número encabezaba el ranking. Una vaca de
# 36 kg de leche necesita más de 20 kg de MS; por debajo de 10 lo que falta son
# datos, no comida. Los grupos fuera de banda se muestran igual, con el motivo,
# pero no entran en el total del tambo ni en la conversión por vaca.
MS_MIN_PLAUSIBLE = 10.0
MS_MAX_PLAUSIBLE = 35.0

# Ventana por defecto: cuatro semanas. Menos que eso y un día de descarga doble
# (o un día sin descargar) mueve mucho el promedio.
DIAS_DEFECTO = 28
RANGO_MAX_DIAS = 120

# Proporción mínima de los kg de una receta que tiene que tener precio para
# reportar su costo. Con menos que esto el número sería una fracción de la
# ración haciéndose pasar por la ración entera, y siempre para abajo: un costo
# subestimado se lee como una ración barata, que es justo la conclusión
# equivocada. Se informa la cobertura real igual, para que se vea qué falta.
COBERTURA_MIN = 0.95


# --- Materia seca entregada, desde el proveedor ------------------------------

def ms_por_lote_dia(consumos: dict) -> tuple[dict, dict]:
    """({(lote, fecha): kg_de_MS}, diagnóstico).

    El %MS se calcula por RECETA sobre todo el período, no operación por
    operación: una operación suelta puede ser una carga parcial y dar un %MS
    disparatado (se vieron cargas de 91 kg con 74,6%), mientras que la receta
    agregada da valores estables.
    """
    kg_receta = collections.defaultdict(float)
    ms_receta = collections.defaultdict(float)
    receta_de_op = {}
    for c in consumos.get("cargas") or []:
        kg, ms, receta = c.get("kg") or 0, c.get("ms_pct"), c.get("receta")
        if kg <= 0 or not receta:
            continue
        kg_receta[receta] += kg
        if ms is not None:
            ms_receta[receta] += kg * ms / 100.0
        receta_de_op[c.get("operacion")] = receta
    pct = {r: ms_receta[r] / kg_receta[r] for r in kg_receta if kg_receta[r]}

    salida = collections.defaultdict(float)
    kg_sin_receta = 0.0
    kg_negativos = 0.0
    for d in consumos.get("descargas") or []:
        kg = d.get("kg") or 0
        if kg < 0:
            # Correcciones y devoluciones. Son el 0,1% de los kg del período:
            # se descuentan igual, pero se informan.
            kg_negativos += kg
        if kg == 0:
            continue
        p = pct.get(receta_de_op.get(d.get("operacion")))
        if p is None:
            # La mezcla se cargó antes del inicio del período: no se sabe su
            # receta. Se deja afuera y se avisa, en vez de meterle un %MS
            # promedio que no le corresponde.
            kg_sin_receta += kg
            continue
        fecha = _fecha_de(d.get("fecha"))
        if fecha is None:
            kg_sin_receta += kg
            continue
        salida[((d.get("lote") or "").strip(), fecha)] += kg * p
    return dict(salida), {
        "recetas": {r: round(100 * v, 1) for r, v in sorted(pct.items())},
        "kg_sin_receta": round(kg_sin_receta),
        "kg_negativos": round(kg_negativos),
    }


def costo_por_lote_dia(consumos: dict, precios: dict) -> tuple[dict, dict]:
    """({(lote, fecha): $ del alimento}, diagnóstico).

    Espejo de `ms_por_lote_dia`, con la misma estructura y el mismo criterio: el
    costo se resuelve POR RECETA sobre todo el período y después se aplica a los
    kg descargados. Una operación suelta puede ser una carga parcial y dar un
    $/kg disparatado; la receta agregada es estable.

    `precios`: el dict de `precios_alimentos.leer()["precios"]`, indexado por
    nombre normalizado (con los del mixer sumados, ver `aplicar_precios_del_mixer`).

    Se calcula sobre kg FRESCOS a propósito (ver el encabezado del módulo).
    """
    import precios_alimentos    # perezoso: sin planilla el resto del módulo anda igual

    kg_receta = collections.defaultdict(float)
    pesos_receta = collections.defaultdict(float)
    kg_sin_precio = collections.defaultdict(float)
    faltantes = collections.defaultdict(float)
    receta_de_op = {}
    estimados, del_mixer = set(), set()
    faltan_en_receta = collections.defaultdict(set)
    estimados_en_receta = collections.defaultdict(set)
    for c in consumos.get("cargas") or []:
        kg, receta, ingr = c.get("kg") or 0, c.get("receta"), c.get("ingrediente")
        if kg <= 0 or not receta:
            continue
        kg_receta[receta] += kg
        receta_de_op[c.get("operacion")] = receta
        p = precios.get(precios_alimentos._norm(ingr)) if ingr else None
        if p is None or p.get("precio_kg") is None:
            kg_sin_precio[receta] += kg
            if ingr:
                faltantes[ingr] += kg
                faltan_en_receta[receta].add(ingr)
            continue
        pesos_receta[receta] += kg * p["precio_kg"]
        if p.get("estimado"):
            estimados.add(ingr)
            estimados_en_receta[receta].add(ingr)
        if p.get("via") == "mixer":
            del_mixer.add(ingr)

    # $/kg de mezcla por receta, solo donde los precios cubren lo suficiente.
    cobertura = {r: (1 - kg_sin_precio[r] / kg_receta[r]) if kg_receta[r] else 0.0
                 for r in kg_receta}
    por_kg = {r: pesos_receta[r] / kg_receta[r]
              for r in kg_receta
              if kg_receta[r] and cobertura[r] >= COBERTURA_MIN}

    salida = collections.defaultdict(float)
    kg_sin_costo = 0.0
    # Por lote: qué precio le falta a lo que comió y quedó sin costo, y cuáles estimados entraron en el suyo.
    faltan_por_lote = collections.defaultdict(set)
    estimados_por_lote = collections.defaultdict(set)
    for d in consumos.get("descargas") or []:
        kg = d.get("kg") or 0
        if kg == 0:
            continue
        receta = receta_de_op.get(d.get("operacion"))
        lote = (d.get("lote") or "").strip()
        p = por_kg.get(receta)
        fecha = _fecha_de(d.get("fecha"))
        if p is None or fecha is None:
            kg_sin_costo += kg
            if p is None and faltan_en_receta.get(receta):
                faltan_por_lote[lote] |= faltan_en_receta[receta]
            continue
        salida[(lote, fecha)] += kg * p
        if estimados_en_receta.get(receta):
            estimados_por_lote[lote] |= estimados_en_receta[receta]
    return dict(salida), {
        "costo_por_kg_receta": {r: round(v, 2) for r, v in sorted(por_kg.items())},
        "cobertura_precios": {r: round(100 * v) for r, v in sorted(cobertura.items())},
        "recetas_sin_costo": sorted(r for r in kg_receta if r not in por_kg),
        "kg_sin_costo": round(kg_sin_costo),
        # Qué ingrediente falta cargar, ordenado por cuánto pesa: es la lista de
        # trabajo del tambo, no un mensaje genérico de "faltan precios".
        "ingredientes_sin_precio": [
            {"ingrediente": n, "kg": round(k)}
            for n, k in sorted(faltantes.items(), key=lambda kv: -kv[1])],
        "ingredientes_estimados": sorted(estimados),
        "ingredientes_del_mixer": sorted(del_mixer),
        "faltan_por_lote": {l: sorted(v) for l, v in sorted(faltan_por_lote.items())},
        "estimados_por_lote": {l: sorted(v) for l, v in sorted(estimados_por_lote.items())},
    }


def _fecha_de(v):
    """Las descargas traen la fecha como milisegundos desde epoch."""
    if v is None:
        return None
    if isinstance(v, str):
        try:
            return datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    try:
        return datetime.datetime.fromtimestamp(float(v) / 1000).date()
    except (TypeError, ValueError, OSError):
        return None


# --- Producción, del lado DelPro ---------------------------------------------

def sql_produccion_grupo_dia(desde, hasta, herd=None) -> str:
    """Vacas en ordeñe y kg de leche por grupo y por día: TODAS las vacas que dieron leche.

    El denominador de la conversión sale de acá y no de un conteo fijo: en el
    grupo de frescas pasaron 868 vacas distintas en 28 días teniendo ~400 a la
    vez. Con un conteo estático el kg de MS por vaca sale a la mitad.

    La comida se descarga para todo el corral, así que la leche también: una vaca con el total del día incompleto
    (`IsYieldValid` distinto de 1, típicamente 2 ordeños en vez de 3) comió igual. Dejándola afuera, La Martina perdía
    el 10,6 % de la leche y nada de su comida (08/12/2026). `vacas_completas` y `kg_completas` van aparte: son para los
    promedios por vaca y para reconocer los días sin el total completo (`dias_sin_total`).
    """
    cond = rebano.condicion_herd("ag", herd)
    return f"""
        SELECT CAST(ad.Date AS date) AS fecha, ag.OID AS grupo, g.Name AS nombre,
               COUNT(DISTINCT ad.BasicAnimal) AS vacas,
               SUM(ad.TotalYield) AS kg_leche,
               COUNT(DISTINCT CASE WHEN ad.IsYieldValid = 1 THEN ad.BasicAnimal END) AS vacas_completas,
               SUM(CASE WHEN ad.IsYieldValid = 1 THEN ad.TotalYield ELSE 0 END) AS kg_completas
        FROM AnimalDaily ad
        JOIN AnimalGroup ag ON ag.OID = ad.AnimalGroup
        JOIN AbstractGroup g ON g.OID = ag.OID AND g.GCRecord IS NULL
        WHERE ad.GCRecord IS NULL AND ad.TotalYield > 0
          AND ad.Date BETWEEN '{desde}' AND '{hasta}'
          {f"AND {cond}" if cond else ""}
        GROUP BY ad.Date, ag.OID, g.Name
    """


# Un día en que a la mayoría de las vacas le falta el total completo no es un día de poca leche: DelPro no lo tiene. Medido
# en La Martina: esos días suman 19.000 a 27.000 kg contra los 31.000 a 39.000 de uno normal. Puede ser que falten ordeños
# (jue 12/11/2026: 2.191 en vez de unos 2.900) o que el backup se haya sacado antes de que DelPro cerrara el total (jue
# 03/12: los 2.882 ordeños estaban, el total diario no). En La Ponderosa y San José no hubo ninguno en lo medido.
FRACCION_VACAS_COMPLETAS = 0.5


def dias_sin_total(prod_dia) -> list:
    """Fechas («AAAA-MM-DD») en que menos de la mitad de las vacas con leche del TAMBO tiene el día completo.

    Se mira el tambo entero: un rodeo chico puede tener casi todas incompletas sin que falte nada (enfermería). Si
    NINGÚN día pasa, la marca no sirve en ese tambo y no se descarta nada, para no dejar la pantalla vacía."""
    por_dia = collections.defaultdict(lambda: [0, 0])
    for f in _filas(prod_dia):
        if f.get("vacas_completas") is None:
            return []
        dia = por_dia[str(f["fecha"])[:10]]
        dia[0] += int(f["vacas"] or 0)
        dia[1] += int(f["vacas_completas"] or 0)
    sin = sorted(fecha for fecha, (vacas, completas) in por_dia.items() if completas < vacas * FRACCION_VACAS_COMPLETAS)
    return sin if len(sin) < len(por_dia) else []


def sql_produccion_vaca(desde, hasta, herd=None) -> str:
    """Por vaca: leche del período, su grupo actual, lactancia y días en leche."""
    cond = rebano.condicion_herd("ag", herd)
    return f"""
        SELECT b.Number AS rp, b.OID AS animal,
               MAX(ad.AnimalGroup) AS grupo,
               COUNT(*) AS dias,
               SUM(ad.TotalYield) AS kg_leche,
               MAX(ad.DIM) AS dim,
               MAX(ad.LactationNumber) AS lactancia
        FROM AnimalDaily ad
        JOIN BasicAnimal b ON b.OID = ad.BasicAnimal
        JOIN AnimalGroup ag ON ag.OID = ad.AnimalGroup
        WHERE ad.GCRecord IS NULL AND ad.IsYieldValid = 1 AND ad.TotalYield > 0
          AND ad.Date BETWEEN '{desde}' AND '{hasta}'
          AND b.GCRecord IS NULL AND b.Number > 0
          {f"AND {cond}" if cond else ""}
        GROUP BY b.Number, b.OID
    """


# Los controles se toman con una ventana hacia atrás: el control es mensual, así
# que una vaca puede no tener uno DENTRO del período y sí uno reciente que la
# describe bien. `MilkTest` se une por `AnimalHistoricalData`, nunca por
# `MilkingTestAnimal` (colisión de OIDs, ver CLAUDE.md).
DIAS_CONTROL_ATRAS = 45


def sql_solidos_vaca(desde, hasta, herd=None) -> str:
    """Grasa, proteína y lactosa promedio de cada vaca, de sus controles lecheros.

    La lactosa se promedia SOLO entre los controles que la traen (DelPro guarda 0 donde no se midió) y no
    se exige en el WHERE: un tambo que no la carga tiene que seguir trayendo grasa y proteína.
    """
    return f"""
        SELECT b.Number AS rp,
               COUNT(*) AS controles,
               AVG(mt.Fat) AS grasa,
               AVG(mt.Protein) AS proteina,
               AVG(CASE WHEN mt.Lactose > 0 THEN mt.Lactose END) AS lactosa,
               SUM(CASE WHEN mt.Lactose > 0 THEN 1 ELSE 0 END) AS controles_lactosa,
               MAX(CAST(h.DateAndTime AS date)) AS ultimo
        FROM MilkTest mt
        JOIN AnimalHistoricalData h ON h.OID = mt.OID
        JOIN BasicAnimal b ON b.OID = h.BasicAnimal
        WHERE mt.Fat > 0 AND mt.Protein > 0
          AND CAST(h.DateAndTime AS date)
              BETWEEN DATEADD(day, -{DIAS_CONTROL_ATRAS}, '{desde}') AND '{hasta}'
          AND b.GCRecord IS NULL AND b.Number > 0
          AND {rebano.filtro("b", herd)}
        GROUP BY b.Number
    """


# --- Cruce -------------------------------------------------------------------

def _filas(data) -> list:
    idx = {c: i for i, c in enumerate(data["columns"])}
    return [{c: f[i] for c, i in idx.items()} for f in data["rows"]]


def _falta_planilla(diagnostico) -> str:
    """Por qué no hay costo cuando ninguna receta se pudo valorizar.

    Son dos situaciones distintas que se arreglan distinto: no hay planilla (o está vacía), o hay
    planilla pero sus nombres no son los de los ingredientes que manda el mixer (típico al cambiar
    de proveedor: Haasten escribe «silo de maiz» y MixerOne «Silo Maiz 1 24-25»). Con los precios
    de MixerOne sumados, el que falta no está en ninguno de los dos lados."""
    dg = diagnostico or {}
    precios = dg.get("precios") or {}
    insumos = precios.get("insumos") or 0
    sin_precio = dg.get("ingredientes_sin_precio") or []
    principales = ", ".join(f"«{x['ingrediente']}»" for x in sin_precio[:4])
    cobertura = f"al menos el {round(COBERTURA_MIN * 100)} % de la ración de cada receta"
    if precios.get("usa_mixer") and sin_precio:
        return (f"Falta el precio de {principales} (los que más pesan) y el costo solo se calcula si hay precio "
                f"para {cobertura}: cargalo en MixerOne o en la planilla.")
    if not insumos or not sin_precio:
        texto = "No hay planilla de precios cargada, o no tiene ningún precio."
    else:
        texto = (f"La planilla tiene {insumos} insumos, pero los ingredientes que usa el mixer no figuran "
                 f"en ella con ese nombre (los que más pesan: {principales}), y el costo solo se calcula "
                 f"si la planilla cubre {cobertura}.")
    # Si además los de MixerOne tenían que entrar y no entraron, eso va primero.
    return " ".join(t for t in (precios.get("aviso_mixer"), texto) if t)


def _nombres(lista, tope: int = 3) -> str:
    """«A», «B» y «C» · «A», «B», «C» y 2 más."""
    citados = [f"«{n}»" for n in lista[:tope]]
    if len(lista) > tope:
        return f"{', '.join(citados)} y {len(lista) - tope} más"
    return " y ".join(filter(None, (", ".join(citados[:-1]), citados[-1])))


def avisos_de_plata(economia: dict, diagnostico: dict = None) -> dict:
    """{"costo_litro": texto | None, "litros_libres_pct": texto | None}: lo que hay que saber antes de creer esos dos
    números del Tablero. Un costo que sale de un solo rodeo, o de un precio de ejemplo, se lee igual que uno completo."""
    ec = economia or {}
    precios = (diagnostico or {}).get("precios") or {}
    comunes = []
    sin_costo, total = ec.get("vacas_sin_costo") or 0, ec.get("vacas_analizadas") or 0
    # Menos del 1 % es un día suelto: avisar por eso haría que el aviso se deje de leer.
    if total and sin_costo / total >= 0.01:
        miles = lambda n: f"{round(n):,}".replace(",", ".")
        texto = f"No incluye {miles(sin_costo)} de {miles(total)} vacas"
        if ec.get("falta_precio_de"):
            texto += f": falta el precio de {_nombres(ec['falta_precio_de'])}"
        comunes.append(texto)
    if ec.get("precios_estimados"):
        comunes.append(f"Con precios estimados: {_nombres(ec['precios_estimados'])}")
    if precios.get("mixer_error"):
        comunes.append("No se pudieron leer los precios de MixerOne")
    elif precios.get("mixer_sin_dolar"):
        comunes.append("Falta el dólar para usar los precios de MixerOne")
    libres = comunes + (["El precio de la leche es estimado"] if precios.get("leche_estimada") else [])
    return {"costo_litro": " · ".join(comunes) or None, "litros_libres_pct": " · ".join(libres) or None}


def analizar(prod_dia, prod_vaca, solidos, ms_lote_dia: dict, grupos: list,
             lote_de_grupo: dict, diagnostico: dict = None,
             costo_lote_dia: dict = None, precio_litro: float = None, composicion: dict = None) -> dict:
    """Conversión por grupo y sólidos por vaca, y —si hay precios— costo de
    alimentación y litros libres.

    SIN GRASA NI PROTEÍNA EL ANÁLISIS SALE IGUAL (07/12/2026): materia seca, leche, kg de leche por kg de materia
    seca, costo y litros libres no dependen de la composición; solo quedan en None las columnas de sólidos y energía.
    `composicion`: {"fuente", "usina", "manual"} de `composicion_leche.preparar`. None = solo el control lechero.

    `grupos`: la lista de `conciliacion.grupos_de`, que trae `es_ordene`.
    `lote_de_grupo`: {oid_grupo: nombre_de_lote}, de `conciliacion.lote_de_grupo`.
    `costo_lote_dia`: salida de `costo_por_lote_dia`. None = sin planilla de
        precios; todo lo físico se calcula igual y las columnas de plata quedan
        en None, que es distinto de cero y así lo tiene que mostrar la pantalla.
    `precio_litro`: $ por litro de leche, de `precios_alimentos`. Sin él hay
        costo en pesos pero NO litros libres.
    """
    costo_lote_dia = costo_lote_dia or {}
    composicion = composicion or {"fuente": "control", "usina": None, "manual": None}
    # El mapeo puede tener los nombres de otro proveedor («Rodeo 2» de Haasten, «RODEO 2» de
    # MixerOne): se lo lleva a como los escribe el proveedor actual antes de cruzar por nombre.
    lote_de_grupo = conciliacion.alinear_lotes(
        lote_de_grupo, {l for (l, _f) in ms_lote_dia} | {l for (l, _f) in costo_lote_dia})
    info = {g["oid"]: g for g in grupos}
    # Se suman por grupo solo los días en que HAY las dos cosas: producción y
    # descarga. Un día sin descarga registrada no es un día de ayuno, es un
    # agujero de datos, y contarlo hundiría la conversión del grupo. Lo mismo al
    # revés: un día sin el total de leche completo en DelPro no entra con su comida.
    sin_total = dias_sin_total(prod_dia)
    acum = collections.defaultdict(lambda: {"ms": 0.0, "leche": 0.0, "vacas_dia": 0,
                                            "dias": 0, "costo": 0.0, "dias_costo": 0})
    for f in _filas(prod_dia):
        oid = int(f["grupo"])
        lote = lote_de_grupo.get(oid)
        g = info.get(oid)
        # Solo grupos de ordeñe: en preparto el lote alimenta a vacas que no
        # ordeñan y el indicador da cualquier cosa.
        if not lote or not g or not g["es_ordene"]:
            continue
        fecha = f["fecha"]
        if isinstance(fecha, str):
            fecha = datetime.date.fromisoformat(fecha)
        ms = ms_lote_dia.get((lote, fecha))
        if ms is None or str(fecha)[:10] in sin_total:
            continue
        a = acum[oid]
        a["ms"] += ms
        a["leche"] += float(f["kg_leche"] or 0)
        a["vacas_dia"] += int(f["vacas"] or 0)
        a["dias"] += 1
        # El costo se acumula aparte y con su propio contador de días: puede
        # faltar el precio de una receta y no de otra, y mezclando los días la
        # división daría un costo diluido en jornadas que no se valorizaron.
        costo = costo_lote_dia.get((lote, fecha))
        if costo is not None:
            a["costo"] += costo
            a["dias_costo"] += 1

    # Sólidos: el % de cada vaca, promediado por grupo con el peso de su leche.
    sol_vaca = {int(f["rp"]): f for f in _filas(solidos)}
    prod = _filas(prod_vaca)
    leche_grupo = collections.defaultdict(float)
    solidos_grupo = collections.defaultdict(float)
    # Lo mismo con la energía: kJ = kg de leche de la vaca × kJ/kg de SU composición, y cuánta de esa
    # leche es de vacas con la lactosa medida (el resto se calculó con la ecuación sin lactosa).
    energia_grupo = collections.defaultdict(float)
    leche_lactosa_grupo = collections.defaultdict(float)
    for p in prod:
        oid = int(p["grupo"]) if p["grupo"] is not None else None
        s = sol_vaca.get(int(p["rp"]))
        if oid is None or not s:
            continue
        kg = float(p["kg_leche"] or 0)
        leche_grupo[oid] += kg
        solidos_grupo[oid] += kg * (float(s["grasa"]) + float(s["proteina"])) / 100.0
        lactosa = _lactosa_de(s)
        energia_grupo[oid] += kg * energia_leche_kj_kg(s["grasa"], s["proteina"], lactosa)
        if lactosa is not None:
            leche_lactosa_grupo[oid] += kg

    filas_grupo, tot_ms, tot_leche = [], 0.0, 0.0
    # Las vacas de esos grupos: las vacas-día (para las cifras por vaca) y cuántas ordeñan por día (para el total).
    tot_vacas_dia, tot_vacas_por_dia = 0, 0.0
    # Los sólidos y la energía se dividen SOLO por la materia seca de los grupos que tienen composición.
    tot_ms_comp, tot_sol, tot_lce, tot_leche_comp = 0.0, 0.0, 0.0, 0.0
    tot_leche_lactosa, tot_leche_manual, fuentes_grupos = 0.0, 0.0, []
    tot_costo, tot_leche_costo = 0.0, 0.0
    for oid, a in acum.items():
        g = info[oid]
        if not a["vacas_dia"]:
            continue
        ms_vaca = a["ms"] / a["vacas_dia"]
        leche_vaca = a["leche"] / a["vacas_dia"]
        # Composición del grupo: la de sus vacas controladas o, según lo elegido, la de la usina o la cargada a mano.
        del_control = ({"pct": solidos_grupo[oid] / leche_grupo[oid], "kj_kg": energia_grupo[oid] / leche_grupo[oid],
                        "lactosa_medida": leche_lactosa_grupo[oid] / leche_grupo[oid]}
                       if leche_grupo.get(oid) else None)
        comp = _composicion_de_grupo(composicion, del_control)
        pct = sol_vaca_dia = kj_kg = factor_grupo = lce_vaca_dia = None
        if comp:
            pct = comp["pct"]
            sol_vaca_dia = leche_vaca * pct
            # La leche corregida por energía del grupo: la leche por el factor de SU composición (kJ/kg del grupo
            # sobre los 3.140 de la leche de referencia), igual que los sólidos usan su % de grupo.
            kj_kg = comp["kj_kg"]
            factor_grupo = kj_kg / KJ_LECHE_REFERENCIA
            lce_vaca_dia = leche_vaca * factor_grupo

        # Costo por vaca y por día. El denominador son las vacas-día DE LOS DÍAS
        # VALORIZADOS, no del período entero: si se valorizaron 20 de 28 días,
        # dividir por los 28 daría un costo 30% más bajo del real.
        costo_vaca, litros_pagar, litros_libres, pct_libres = None, None, None, None
        if a["dias_costo"]:
            vacas_dia_costo = a["vacas_dia"] * a["dias_costo"] / a["dias"]
            costo_vaca = a["costo"] / vacas_dia_costo if vacas_dia_costo else None
        if costo_vaca is not None and precio_litro:
            litros_pagar = costo_vaca / precio_litro
            litros_libres = leche_vaca - litros_pagar
            pct_libres = 100 * litros_libres / leche_vaca if leche_vaca else None

        motivo = None
        if ms_vaca < MS_MIN_PLAUSIBLE:
            motivo = (f"Solo {ms_vaca:.1f} kg de materia seca por vaca y por día: una vaca "
                      f"en ordeñe come más del doble. Faltan descargas sin registrar en "
                      f"el lote, así que la conversión de este grupo saldría inflada.")
        elif ms_vaca > MS_MAX_PLAUSIBLE:
            motivo = (f"{ms_vaca:.1f} kg de materia seca por vaca y por día es más de lo "
                      f"que come una vaca: el lote debe estar alimentando a más animales "
                      f"de los que ordeñan en este grupo.")
        confiable = motivo is None
        if confiable:
            tot_ms += a["ms"]
            tot_leche += a["leche"]
            tot_vacas_dia += a["vacas_dia"]
            tot_vacas_por_dia += a["vacas_dia"] / a["dias"]
            if comp:
                tot_ms_comp += a["ms"]
                tot_sol += a["leche"] * pct
                tot_lce += a["leche"] * factor_grupo
                tot_leche_comp += a["leche"]
                tot_leche_lactosa += a["leche"] * comp["lactosa_medida"]
                tot_leche_manual += a["leche"] * comp["lactosa_manual"]
                fuentes_grupos.append(comp["fuente"])
            if costo_vaca is not None:
                tot_costo += a["costo"]
                # Litros del mismo subconjunto de días que el costo, para que el
                # total del tambo divida cosas comparables.
                tot_leche_costo += a["leche"] * a["dias_costo"] / a["dias"]
        filas_grupo.append({
            "oid": oid, "grupo": g["nombre"], "numero": g["numero"],
            "lote": lote_de_grupo.get(oid),
            "dias": a["dias"],
            "vacas_promedio": round(a["vacas_dia"] / a["dias"], 1) if a["dias"] else None,
            "kg_ms_vaca_dia": round(ms_vaca, 1),
            "kg_leche_vaca_dia": round(leche_vaca, 1),
            # Leche por kg de materia seca: sale siempre, haya o no grasa y proteína.
            "conversion_leche": round(leche_vaca / ms_vaca, 3) if ms_vaca else None,
            "fuente_solidos": comp["fuente"] if comp else None,
            "pct_solidos": round(100 * pct, 2) if comp else None,
            "kg_solidos_vaca_dia": round(sol_vaca_dia, 2) if comp else None,
            "conversion": round(sol_vaca_dia / ms_vaca, 3) if comp and ms_vaca else None,
            # La misma conversión con la leche corregida por energía (grasa + proteína + lactosa).
            "energia_mcal_kg": round(kj_a_mcal(kj_kg), 3) if comp else None,
            "kg_lce_vaca_dia": round(lce_vaca_dia, 2) if comp else None,
            "conversion_lce": round(lce_vaca_dia / ms_vaca, 3) if comp and ms_vaca else None,
            "pct_lactosa_medida": round(100 * comp["lactosa_medida"], 1) if comp else None,
            "dias_con_costo": a["dias_costo"],
            "costo_vaca_dia": round(costo_vaca, 2) if costo_vaca is not None else None,
            "costo_por_litro": (round(costo_vaca / leche_vaca, 2)
                                if costo_vaca is not None and leche_vaca else None),
            "litros_para_pagar": round(litros_pagar, 1) if litros_pagar is not None else None,
            "litros_libres": round(litros_libres, 1) if litros_libres is not None else None,
            "pct_litros_libres": round(pct_libres, 1) if pct_libres is not None else None,
            "confiable": confiable,
            "motivo": motivo,
        })
    # Los no confiables al final: si no, encabezan el ranking justamente por
    # estar mal (menos materia seca registrada = conversión más alta).
    filas_grupo.sort(key=lambda f: (not f["confiable"], -(f["conversion"] or 0), -(f["conversion_leche"] or 0)))

    # Grupos que tienen lote asignado pero ninguna descarga en el período: son
    # vacas comiendo sin que quede registro. No aparecerían en ningún lado si no
    # se las buscara a propósito.
    lotes_con_descargas = {lote for (lote, _fecha) in ms_lote_dia}
    sin_descargas = [
        {"grupo": g["nombre"], "numero": g["numero"], "lote": lote_de_grupo[g["oid"]],
         "cabezas": g["cabezas"]}
        for g in grupos
        if g["es_ordene"] and g["cabezas"] > 0 and g["oid"] in lote_de_grupo
        and lote_de_grupo[g["oid"]] not in lotes_con_descargas]

    # Por vaca: los sólidos son medidos e individuales. La materia seca es la de
    # su grupo, repartida en partes iguales — y eso hay que decirlo en pantalla.
    # Solo de los grupos confiables: en los otros la materia seca es incompleta
    # y arrastraría a cada vaca del grupo.
    ms_de_grupo = {f["oid"]: f["kg_ms_vaca_dia"] for f in filas_grupo if f["confiable"]}
    # El costo por vaca sale del costo de SU GRUPO, igual que la materia seca y
    # con la misma advertencia: es un reparto en partes iguales, no una medición.
    # Adentro de un grupo, ordenar por litros libres es ordenar por producción
    # con otro nombre — lo único que varía entre esas vacas es la leche.
    costo_de_grupo = {f["oid"]: f["costo_vaca_dia"] for f in filas_grupo
                      if f["confiable"] and f["costo_vaca_dia"] is not None}
    filas_vaca = []
    for p in prod:
        oid = int(p["grupo"]) if p["grupo"] is not None else None
        g = info.get(oid)
        s = sol_vaca.get(int(p["rp"]))
        dias = int(p["dias"] or 0)
        if not g or not dias:
            continue
        leche_dia = float(p["kg_leche"] or 0) / dias
        ms_dia = ms_de_grupo.get(oid)
        # Su control o, según lo elegido en ⚙ Configuración, la composición de la usina o la cargada a mano.
        propio = ({"grasa": float(s["grasa"]), "proteina": float(s["proteina"]), "lactosa": _lactosa_de(s)}
                  if s else None)
        valores, fuente = composicion_leche.elegir(composicion, propio)
        grasa, proteina = (valores["grasa"], valores["proteina"]) if valores else (None, None)
        lactosa_vaca = _lactosa_de(valores) if valores else None
        sol_dia = leche_dia * (grasa + proteina) / 100.0 if valores else None
        lce_dia = leche_dia * factor_lce(grasa, proteina, lactosa_vaca) if valores else None
        costo_dia = costo_de_grupo.get(oid)
        libres = (leche_dia - costo_dia / precio_litro
                  if costo_dia is not None and precio_litro else None)
        filas_vaca.append({
            "rp": int(p["rp"]),
            "grupo": g["nombre"],
            "lote": lote_de_grupo.get(oid),
            "lactancia": p["lactancia"], "dim": p["dim"], "dias": dias,
            "kg_leche_dia": round(leche_dia, 1),
            "grasa": round(grasa, 2) if valores else None,
            "proteina": round(proteina, 2) if valores else None,
            "controles": int(s["controles"]) if s else 0,
            "fuente_solidos": fuente,
            "kg_solidos_dia": round(sol_dia, 2) if sol_dia is not None else None,
            "lactosa": round(lactosa_vaca, 2) if lactosa_vaca is not None else None,
            "lactosa_medida": lactosa_vaca is not None and fuente != "manual",
            "kg_lce_dia": round(lce_dia, 2) if lce_dia is not None else None,
            "kg_ms_dia": ms_dia,
            "conversion_leche": round(leche_dia / ms_dia, 3) if ms_dia else None,
            "conversion": (round(sol_dia / ms_dia, 3)
                           if (sol_dia is not None and ms_dia) else None),
            "conversion_lce": (round(lce_dia / ms_dia, 3)
                               if (lce_dia is not None and ms_dia) else None),
            "costo_vaca_dia": costo_dia,
            "litros_libres": round(libres, 1) if libres is not None else None,
            "pct_litros_libres": (round(100 * libres / leche_dia, 1)
                                  if libres is not None and leche_dia else None),
        })
    filas_vaca.sort(key=lambda f: (-(f["conversion"] or -1), -(f["conversion_leche"] or -1)))

    sin_control = sum(1 for f in filas_vaca if not f["controles"])
    vacas_por_fuente = {f: sum(1 for v in filas_vaca if v["fuente_solidos"] == f) for f in composicion_leche.FUENTES}
    no_confiables = [f for f in filas_grupo if not f["confiable"]]

    # --- Economía del tambo -------------------------------------------------
    # Se pondera por VACAS-DÍA de los grupos que tienen costo, no por el promedio
    # simple de los grupos: un rodeo de 400 vacas y otro de 40 no pesan igual, y
    # el promedio simple le daría al chico diez veces la influencia que le toca.
    # Todo en None cuando falta la planilla o el precio: la pantalla tiene que
    # poder decir "no hay dato", nunca "costo cero".
    con_costo = [f for f in filas_grupo
                 if f["confiable"] and f["costo_vaca_dia"] is not None
                 and f["vacas_promedio"]]
    vd = sum(f["vacas_promedio"] for f in con_costo)
    costo_tambo = (sum(f["costo_vaca_dia"] * f["vacas_promedio"] for f in con_costo) / vd
                   if vd else None)
    leche_tambo = (sum(f["kg_leche_vaca_dia"] * f["vacas_promedio"] for f in con_costo) / vd
                   if vd else None)
    libres_tambo = (leche_tambo - costo_tambo / precio_litro
                    if costo_tambo is not None and leche_tambo and precio_litro else None)

    # Lo que estos números dejan afuera o dan por bueno sin serlo: las vacas (en proporción a sus días) cuya comida no
    # se pudo valorizar, qué precio falta (primero el que más pesa) y qué precios estimados entraron.
    analizados_ec = [f for f in filas_grupo if f["confiable"] and f["vacas_promedio"]]
    vacas_sin_costo = sum(f["vacas_promedio"] * (1 - f["dias_con_costo"] / f["dias"]) for f in analizados_ec)
    dg = diagnostico or {}
    sin_precio = {n for f in analizados_ec if f["dias_con_costo"] < f["dias"]
                  for n in (dg.get("faltan_por_lote") or {}).get(f["lote"], [])}
    falta_precio_de = [x["ingrediente"] for x in dg.get("ingredientes_sin_precio") or []
                       if x["ingrediente"] in sin_precio]
    precios_estimados = sorted({n for f in con_costo
                                for n in (dg.get("estimados_por_lote") or {}).get(f["lote"], [])})
    economia = {
        "vacas_analizadas": round(sum(f["vacas_promedio"] for f in analizados_ec)),
        "vacas_sin_costo": round(vacas_sin_costo),
        "falta_precio_de": falta_precio_de,
        "precios_estimados": precios_estimados,
        "precio_litro": precio_litro,
        "costo_vaca_dia": round(costo_tambo, 2) if costo_tambo is not None else None,
        "costo_por_litro": (round(costo_tambo / leche_tambo, 2)
                            if costo_tambo is not None and leche_tambo else None),
        "kg_leche_vaca_dia": round(leche_tambo, 1) if leche_tambo is not None else None,
        "litros_para_pagar": (round(costo_tambo / precio_litro, 1)
                              if costo_tambo is not None and precio_litro else None),
        "litros_libres": round(libres_tambo, 1) if libres_tambo is not None else None,
        "pct_litros_libres": (round(100 * libres_tambo / leche_tambo, 1)
                              if libres_tambo is not None and leche_tambo else None),
        # Sobre cuántas vacas se calculó: sin esto un costo sacado de un solo
        # rodeo se lee como el costo del tambo entero.
        "vacas": round(vd) if vd else 0,
        "grupos_con_costo": len(con_costo),
        "grupos_confiables": len(filas_grupo) - len(no_confiables),
        "hay_costo": costo_tambo is not None,
        # El motivo tiene que apuntar a la causa REAL, no a la primera plausible.
        # Se probó con el mapeo de lotes vacío y el mensaje culpaba a la
        # cobertura de precios, que estaba al 100%: se manda a revisar el lugar
        # equivocado. Son casos distintos y se arreglan en pantallas distintas
        # (conciliación de grupos / registro del mixer / planilla de precios).
        "falta": None if costo_tambo is not None else (
            ("Ningún grupo de ordeñe tiene a la vez descargas del mixer y leche en DelPro en el período: no hay "
             "materia seca ni costo que repartir."
             if any(g["es_ordene"] and g["oid"] in lote_de_grupo for g in grupos) else
             "Ningún grupo de ordeñe tiene lote asignado: hay que mapearlos en la conciliación de grupos.")
            if not filas_grupo else
            _falta_planilla(diagnostico) if not costo_lote_dia else
            "Hay precios y hay grupos, pero ninguna descarga de sus lotes se "
            "pudo valorizar (mirá la cobertura de precios por receta)."
            + (f" Falta el precio de {_nombres(falta_precio_de)}." if falta_precio_de else "")),
    }

    # Cobertura sobre el rodeo EN ORDEÑE. Es la pregunta que importa —"¿estoy
    # analizando bien a las vacas que producen?"— y sin esto queda escondida:
    # las tablas muestran lo que sí se pudo calcular, nunca lo que falta.
    ordene = {g["oid"]: g for g in grupos if g["es_ordene"] and g["cabezas"] > 0}
    analizados = {f["oid"] for f in filas_grupo if f["confiable"]}
    cab_total = sum(g["cabezas"] for g in ordene.values())
    cab_ok = sum(g["cabezas"] for oid, g in ordene.items() if oid in analizados)
    motivo_de = {f["oid"]: f["motivo"] for f in no_confiables}
    sin_lote_oids = {g["oid"] for g in ordene.values() if g["oid"] not in lote_de_grupo}
    fuera = []
    for oid, g in ordene.items():
        if oid in analizados:
            continue
        if oid in motivo_de:
            motivo = motivo_de[oid]
        elif oid in sin_lote_oids:
            motivo = "No tiene lote asignado en la conciliación de grupos."
        elif lote_de_grupo[oid] in lotes_con_descargas:
            motivo = (f"El lote «{lote_de_grupo[oid]}» tiene descargas, pero ningún día del período con leche de este "
                      "grupo en DelPro.")
        else:
            motivo = (f"No hay ninguna descarga registrada al lote «{lote_de_grupo[oid]}» en el período: "
                      "esas vacas comen sin que quede registro.")
        fuera.append({"grupo": g["nombre"], "cabezas": g["cabezas"], "motivo": motivo})
    fuera.sort(key=lambda x: -x["cabezas"])

    return {
        "grupos": filas_grupo,
        "vacas": filas_vaca,
        # Días del período que no se contaron porque DelPro no tiene su total completo (la pantalla los nombra).
        "dias_sin_total": sin_total,
        "sin_descargas": sin_descargas,
        "cobertura": {
            "cabezas_ordene": cab_total,
            "cabezas_analizadas": cab_ok,
            "pct": round(100 * cab_ok / cab_total) if cab_total else None,
            "fuera": fuera,
        },
        "economia": economia,
        # De dónde se pidió sacar la grasa y la proteína, y qué había de la usina y cargado a mano.
        "composicion": composicion,
        "resumen": {
            "conversion_tambo": round(tot_sol / tot_ms_comp, 3) if tot_ms_comp else None,
            "conversion_leche_tambo": round(tot_leche / tot_ms, 3) if tot_ms else None,
            # Las mismas cifras que muestran los mixers en su pantalla de inicio, para ponerlas al lado: cuántas vacas
            # ordeñan por día y cuánta leche y materia seca le toca a cada una.
            "vacas_ordene_dia": round(tot_vacas_por_dia) if tot_vacas_dia else None,
            "kg_leche_vaca_dia": round(tot_leche / tot_vacas_dia, 2) if tot_vacas_dia else None,
            "kg_ms_vaca_dia": round(tot_ms / tot_vacas_dia, 2) if tot_vacas_dia else None,
            "kg_ms_total": round(tot_ms),
            "kg_solidos_total": round(tot_sol),
            # Corregida por energía. `pct_lactosa_medida`: de la leche que entró al cálculo, cuánta tiene la lactosa
            # medida (control o usina); la cargada a mano va aparte y el resto usó la ecuación sin lactosa (4,61 %).
            "conversion_lce_tambo": round(tot_lce / tot_ms_comp, 3) if tot_ms_comp else None,
            "kg_lce_total": round(tot_lce),
            "pct_lactosa_medida": (round(100 * tot_leche_lactosa / tot_leche_comp, 1)
                                   if tot_leche_comp else None),
            "pct_lactosa_manual": (round(100 * tot_leche_manual / tot_leche_comp, 1)
                                   if tot_leche_comp else None),
            "lce_referencia_kj_kg": KJ_LECHE_REFERENCIA,
            "grupos_con_solidos": len(fuentes_grupos),
            "fuentes_usadas": [f for f in composicion_leche.FUENTES if f in fuentes_grupos],
            "vacas": len(filas_vaca),
            "vacas_sin_control": sin_control,
            "vacas_con_solidos": sum(vacas_por_fuente.values()),
            "vacas_por_fuente": vacas_por_fuente,
            "grupos": len(filas_grupo),
            "grupos_confiables": len(filas_grupo) - len(no_confiables),
            "grupos_no_confiables": len(no_confiables),
            "grupos_sin_descargas": len(sin_descargas),
            "cabezas_sin_descargas": sum(g["cabezas"] for g in sin_descargas),
            "referencia_baja": CONVERSION_BAJA,
            "referencia_buena": CONVERSION_BUENA,
        },
        "diagnostico": diagnostico or {},
    }
