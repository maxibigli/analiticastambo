# -*- coding: utf-8 -*-
"""Índice de mérito del animal: 0 a 100, para ordenar candidatas a descarte.

QUÉ ES Y QUÉ NO ES. Es un resumen de la VIDA YA VIVIDA de una vaca, comparada
con las vacas de este mismo rodeo. Contesta «de las que tengo, cuáles rindieron
mejor». NO es una predicción, NO es un valor genético, y NO se puede usar para
elegir con qué toro servir: para eso hace falta el pedigrí, que vive aparte en
`herencia.py` y se muestra al lado, sin mezclarse.

    50 = la mediana del rodeo. 100 = la mejor del rodeo en todo.

ES FENOTÍPICO, o sea que mezcla genética con ambiente, manejo, sanidad y suerte.
Dos vacas con la misma genética paridas en meses distintos pueden diferir mucho.
Por eso el índice sirve para decidir sobre EL ANIMAL (venderlo, retenerlo) y no
sobre su familia.

ES RELATIVO AL RODEO, no absoluto. Si el rodeo entero mejora, los índices no
suben: se reacomodan. Un 30 no significa «mala vaca», significa «peor que el 70%
de las de este tambo». Y al agregar o sacar animales, todos los índices se
recalculan.

LOS CUATRO EJES Y POR QUÉ ESOS PESOS. Los índices de selección de la industria
(TPI, Mérito Neto) reparten aproximadamente mitad producción y mitad «el resto»
—salud, fertilidad, longevidad—. Acá se hace lo mismo, con los pesos a la vista
para que el tambo los pueda discutir y cambiar:

    Producción   40   es de lo que vive el tambo
    Sanidad      25   una vaca enferma cuesta plata y leche
    Fertilidad   25   una vaca que no se preña no vuelve a producir
    Longevidad   10   cuántas lactancias sostuvo por año de vida

TODO SE NORMALIZA POR OPORTUNIDAD, y esto es lo que evita el error más grave.
Una vaca de primera lactancia NO PUDO tener tres mastitis en cinco años: sin
normalizar, las jóvenes ganarían siempre en sanidad y perderían siempre en
producción (L1 promedia 35,8 litros y L4 46,4 — medido en este rodeo). Así que:
  * la producción se compara contra las vacas de SU MISMA LACTANCIA;
  * las enfermedades se cuentan por AÑO DE EXPOSICIÓN, no en total;
  * la longevidad es lactancias por año de vida, no lactancias.

CADA EJE INFORMA SU CONFIANZA, y el índice también. Una vaquillona sin partos no
tiene fertilidad medible: ese eje se EXCLUYE y su peso se reparte entre los
demás, en vez de puntuarla con un cero que sería inventado. Un índice armado con
un solo eje se muestra igual, avisando que es un índice flojo.

LO QUE NO SE PUDO USAR, medido el 30/07/2026:
  * `EventCalving.CalvingEase` (la «facilidad de parto» que muestra el historial)
    NO es una escala: 3.046 partos tienen el valor 35, 42 tienen 36 y 2 tienen
    37. Es un identificador, no un puntaje, y por eso el «tipo de parto» no
    entra al índice.
  * Los terneros por parto sí sirven (simple vs. mellizos) pero con cobertura
    pobre: 1.296 de 3.090 partos no tienen ningún ternero cargado. Se informa
    como dato, no se puntúa.
  * El catálogo de diagnósticos es un cajón de sastre: de los 25 más frecuentes,
    «Tratamiento», «Vacia», «I.U.Normal», «Calostrado», «Comentario» y hasta
    movimientos entre establecimientos («Vaq. A San Ricardo») no son
    enfermedades. Se cuenta una lista explícita y el resto se ignora.
  * «Alta Mastitis» (1.291 casos) es el ALTA del tratamiento, no un caso nuevo.
    Contarlo duplicaría cada mastitis.
"""
import datetime
import decimal

import rebano

# --- Pesos del índice --------------------------------------------------------
# A la vista y en un solo lugar, para que el tambo los discuta. Si un eje no se
# puede medir, su peso se reparte entre los que sí (ver `_combinar`).
PESOS = {"produccion": 40, "sanidad": 25, "fertilidad": 25, "longevidad": 10}

# --- Qué se cuenta como enfermedad ------------------------------------------
# Lista explícita, no "todo lo que esté en Diagnosis": ese catálogo tiene
# estados reproductivos, comentarios y traslados. Cada grupo lleva su peso
# relativo dentro del eje de sanidad.
#
# Los patrones se comparan en minúsculas y sin acentos (COLLATE en SQL).
ENFERMEDADES = {
    # Mastitis por cuarto: 'Mastitis 1/4 P.D.', 'A.I.', 'P.I.', 'A.D.' y la
    # genérica 'Mastitis'. NO entra 'Alta Mastitis', que es el alta del
    # tratamiento y duplicaría el caso.
    "mastitis": {"peso": 0.40, "label": "Mastitis",
                 "like": ["mastitis 1/4%", "mastitis"],
                 "excluir": ["alta mastitis%"]},
    # Patología podal: es la segunda causa de descarte después de la ubre y
    # afecta producción por menor consumo. 'Desvasada' sola parece ser rutina
    # preventiva (1.031 casos), así que solo entra la correctiva y las lesiones.
    "podal": {"peso": 0.25, "label": "Patología podal",
              "like": ["dermatitis digital%", "renga%", "demat digit%",
                       "desvasado correctivo%"],
              "excluir": []},
    "metritis": {"peso": 0.15, "label": "Metritis",
                 "like": ["metritis%"], "excluir": []},
    # Defecto ESTRUCTURAL, no un episodio: una ubre incompleta no se cura y
    # limita a la vaca toda la vida. Por eso pesa aunque aparezca una sola vez.
    "ubre": {"peso": 0.12, "label": "Ubre incompleta",
             "like": ["ubre incompleta%"], "excluir": []},
    "otras": {"peso": 0.08, "label": "Otras (neumonía, quistes, lesiones)",
              "like": ["neumonia%", "q.o.%", "lesion traumatica%"],
              "excluir": []},
}

# Desde qué edad se cuenta la exposición a enfermarse. Antes de los 2 años la
# vaca no está en ordeñe y no puede tener mastitis clínica — mismo criterio que
# `herencia.EDAD_INICIO_ANIOS`.
EDAD_INICIO_ANIOS = 2
ANIOS_MIN = 0.5      # piso, para que una vaca reciente no dé una tasa infinita

# --- Referencias reproductivas ----------------------------------------------
# Los tramos salen de lo medido en este rodeo, no de una tabla de manual:
#   intervalo entre partos: 449 casos en 340-379 días, 280 en 480+
#   edad al primer parto:   738 en 22-24 meses, 86 en 34+
# Se usan para PUNTUAR de 0 a 1, no para aprobar o desaprobar.
IEP_IDEAL = 380          # días; por debajo de esto no se premia más
IEP_MALO = 480           # días; de acá para arriba es el peor puntaje
EPP_IDEAL = 24           # meses al primer parto
EPP_MALO = 34            # meses
# Un intervalo entre partos por debajo de esto no es una virtud: es un aborto o
# un parto mal cargado. Se descarta en vez de premiarlo.
IEP_MIN_PLAUSIBLE = 300

# Producción: se ignoran los valores imposibles. Se midió un máximo de 149,37
# litros/día en lactancia 1, que no existe.
KG_DIA_MAX_PLAUSIBLE = 100.0
DIAS_MIN_LACTANCIA = 30   # días con dato para que una lactancia cuente

# Confianza: cuántas fuentes tiene el índice. Sin esto una vaquillona con un solo
# eje medido se muestra igual que una vaca con historia completa.
CONFIANZA = {4: "alta", 3: "media", 2: "baja", 1: "muy baja", 0: "sin datos"}

# SIN PRODUCCIÓN MEDIDA NO HAY ÍNDICE DE MÉRITO, y esto no es un detalle: es lo
# que evita el error que hace inútil a un seleccionador.
#
# La regla general del módulo es «un eje que no se puede medir se excluye y su
# peso se reparte». Es correcta cuando falta un eje secundario, y catastrófica
# cuando falta el principal. Medido el 30/07/2026: la vaquillona RP 39 —3 años y
# 8 meses, cero partos, cero litros— sacaba 86,4 porque su único eje medible era
# sanidad (nunca se enfermó, porque nunca estuvo expuesta a enfermarse en
# ordeñe) y ese eje se llevaba el 100% del peso. La vaca RP 16823, que da 66,6
# litros por día, sacaba 70,7. O sea que el índice premiaba NO HABER TENIDO
# OPORTUNIDAD DE FALLAR, que es justo al revés de para lo que sirve.
#
# El mérito de una vaca de tambo es producir. Sin ese eje lo que queda no es un
# mérito menos preciso: es otra cosa. Para un animal sin historia productiva el
# estimador correcto es el pedigrí —padre y madre—, que vive en `herencia.py` y
# se muestra en su propio panel de la ficha.
EJE_OBLIGATORIO = "produccion"

# Debajo de esta proporción del peso total, el índice se muestra pero NO es
# comparable contra otro animal: están hechos con distinta cantidad de
# información. La pantalla lo dice y la tabla no debería ordenar por él.
PESO_MIN_COMPARABLE = 65


def _like(col: str, patrones: list, col_collate: str) -> str:
    return " OR ".join(f"{col} {col_collate} LIKE '{p}'" for p in patrones)


# Cruzando fila por fila, SQL Server igual puede meter un ordenamiento DENTRO del cruce, y para eso pide memoria
# (medido con el plan en la copia de La Ponderosa, 09/12/2026: de 2 a 8 MB las consultas de eventos, y una quedó más de
# dos minutos esperando). Esta opción lo saca. Necesita SQL Server 2016 SP1 o más nuevo; los tambos usan 2022.
SIN_MEMORIA = "USE HINT('DISABLE_OPTIMIZED_NESTED_LOOP')"


def consultas_vida(herd=None) -> dict:
    """{nombre: SQL} con la vida de cada animal; `armar_vida` la cuenta y la junta en una fila por animal.

    SQL SOLO TRAE FILAS: NO AGRUPA NI CRUZA CUENTAS. Con SQL Express sin memoria para ordenar, la consulta que lo hacía
    todo junto esperaba a que se la dieran (08/12/2026: 126 y 153 s en La Martina; en La Ponderosa, agrupar solo los
    partos esperaba más de 35 s). Cada una recorre su tabla de eventos y busca lo demás por índice (`SIN_MEMORIA`).

    Los diagnósticos se clasifican con `COLLATE Latin1_General_CI_AI` explícito, para no depender de la collation de la
    instalación — el mismo criterio que `herencia.consultas_historia`.

    NO se filtra `ExitDate IS NULL`: para calibrar el índice hace falta saber cómo les fue a las que ya se fueron.
    """
    col = "COLLATE Latin1_General_CI_AI"
    diag = "COALESCE(tn.ItemValue, dg.Description, '')"
    condiciones = {}
    for clave, cfg in ENFERMEDADES.items():
        cond = f"({_like(diag, cfg['like'], col)})"
        if cfg["excluir"]:
            cond += f" AND NOT ({_like(diag, cfg['excluir'], col)})"
        condiciones[clave] = cond
    opciones = f"OPTION (MAXDOP 1, LOOP JOIN, FORCE ORDER, {SIN_MEMORIA})"

    def eventos(tabla, columnas, mas="", donde=""):
        return f"""
            SELECT a.BasicAnimal AS animal{columnas}
            FROM {tabla} e
            JOIN AbstractAnimalEvent a ON a.OID = e.OID {mas}
            WHERE a.GCRecord IS NULL {donde}
            {opciones}
        """

    return {
        "animales": f"""
            SELECT b.OID AS animal, b.Number AS rp,
                   CONVERT(varchar(10), b.BirthDate, 120) AS nacimiento,
                   CONVERT(varchar(10), b.ExitDate, 120) AS salida,
                   r.LactationNumber AS lactancia,
                   CAST(DATEDIFF(day, b.BirthDate, COALESCE(b.ExitDate, GETDATE())) / 365.25
                        AS decimal(6,2)) AS anios_vida,
                   -- Años EXPUESTOS a enfermarse: desde los 2 años de edad. Con
                   -- piso, porque una vaca recién entrada daría una tasa absurda.
                   CAST(DATEDIFF(day, DATEADD(year, {EDAD_INICIO_ANIOS}, b.BirthDate),
                                 COALESCE(b.ExitDate, GETDATE())) / 365.25
                        AS decimal(6,2)) AS anios_expuesta
            FROM BasicAnimal b
            LEFT JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL
            WHERE b.GCRecord IS NULL AND b.Number > 0 AND b.BirthDate IS NOT NULL
              AND {rebano.filtro('b', herd)}
            OPTION (MAXDOP 1, LOOP JOIN, {SIN_MEMORIA})
        """,
        "partos": eventos("EventCalving", """,
                   CONVERT(varchar(10), a.DateAndTime, 120) AS fecha,
                   CASE WHEN e.Calf2 IS NOT NULL THEN 1 ELSE 0 END AS mellizos,
                   CASE WHEN e.Calf1 IS NULL THEN 1 ELSE 0 END AS sin_ternero"""),
        "celos": eventos("EventHeat", ""),
        # Servicios que terminaron en preñez, y en qué número de servicio: es
        # la medida directa de fertilidad.
        "inseminaciones": eventos("EventInsemination", """,
                   CASE WHEN e.ConceptionDate IS NOT NULL THEN 1 ELSE 0 END AS concibio,
                   CASE WHEN e.ConceptionDate IS NOT NULL THEN e.InseminationNo END AS numero"""),
        # Solo las filas que cuentan para alguna enfermedad.
        "enfermedades": eventos(
            "DiagnosisTreatmentEvent",
            "".join(f",\n                   CASE WHEN {c} THEN 1 ELSE 0 END AS enf_{k}" for k, c in condiciones.items()),
            mas="""
            LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
            LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName""",
            donde="AND (" + " OR ".join(f"({c})" for c in condiciones.values()) + ")"),
    }


COLUMNAS_VIDA = ["rp", "nacimiento", "salida", "lactancia", "anios_vida", "anios_expuesta", "n_partos", "primer_parto",
                 "ultimo_parto", "mellizos", "partos_sin_ternero", "meses_primer_parto", "iep", "n_celos", "n_servicios",
                 "n_concepciones", "serv_x_conc"] + ["enf_" + clave for clave in ENFERMEDADES]


def _por_animal(data) -> dict:
    grupos = {}
    for f in _filas(data):
        grupos.setdefault(f["animal"], []).append(f)
    return grupos


def armar_vida(partes: dict) -> dict:
    """Cuenta lo que trae `consultas_vida` y arma una fila por animal: {"columns": COLUMNAS_VIDA, "rows": [...]}.

    Las cuentas hacen lo mismo que hacía SQL Server: `DATEDIFF` cuenta cambios de mes (o de día), la división de enteros
    descarta los decimales y el promedio de servicios se redondea a dos decimales (la mitad, para arriba).
    """
    de = {nombre: _por_animal(partes[nombre]) for nombre in ("partos", "celos", "inseminaciones", "enfermedades")}
    filas = []
    for a in _filas(partes["animales"]):
        partos, celos, servicios, diagnosticos = (
            de[n].get(a["animal"], []) for n in ("partos", "celos", "inseminaciones", "enfermedades"))
        fechas = sorted(p["fecha"] for p in partos if p["fecha"])
        primero, ultimo = (fechas[0], fechas[-1]) if fechas else (None, None)
        meses = iep = None
        if primero:
            desde, nacio = datetime.date.fromisoformat(primero), datetime.date.fromisoformat(a["nacimiento"])
            meses = (desde.year - nacio.year) * 12 + desde.month - nacio.month
            if len(partos) > 1:       # el intervalo promedio: del primero al último sobre los intervalos que hubo
                iep = (datetime.date.fromisoformat(ultimo) - desde).days // (len(partos) - 1)
        numeros = [s["numero"] for s in servicios if s["concibio"] and s["numero"] is not None]
        promedio = None
        if numeros:
            promedio = float(decimal.Decimal(repr(sum(numeros) / len(numeros))).quantize(
                decimal.Decimal("0.01"), rounding=decimal.ROUND_HALF_UP))
        fila = dict(a, n_partos=len(partos), primer_parto=primero, ultimo_parto=ultimo,
                    mellizos=sum(p["mellizos"] for p in partos), partos_sin_ternero=sum(p["sin_ternero"] for p in partos),
                    meses_primer_parto=meses, iep=iep, n_celos=len(celos), n_servicios=len(servicios),
                    n_concepciones=sum(s["concibio"] for s in servicios), serv_x_conc=promedio)
        fila.update({"enf_" + clave: sum(d["enf_" + clave] for d in diagnosticos) for clave in ENFERMEDADES})
        filas.append([fila[col] for col in COLUMNAS_VIDA])
    return {"columns": list(COLUMNAS_VIDA), "rows": filas}


# Hasta qué lactancia se mira (una vaca no llega: en las bases del tambo la mayor es la 10).
LACTANCIAS_MAX = 12


def sql_produccion(herd=None) -> str:
    """Una fila por animal con cada lactancia en sus columnas; `armar_produccion` la pasa a una por animal y lactancia.

    Por LACTANCIA y no por animal porque es contra las vacas de su misma
    lactancia que hay que comparar: en este rodeo L1 promedia 35,8 litros/día y
    L4 46,4, así que un ranking sin separar por lactancia ordena por edad.

    De a un animal (CROSS APPLY con `LOOP JOIN`) y SIN `GROUP BY`: agrupar pide memoria para ordenar y SQL Express no
    siempre la tiene (08/12/2026: esperando 9 MB; juntando toda `AnimalDaily`, en La Ponderosa se cortaba a los 180 s).
    """
    columnas = []
    for n in range(1, LACTANCIAS_MAX + 1):
        de_esta = f"CASE WHEN ad.LactationNumber = {n} THEN"
        columnas += [f"CAST(AVG({de_esta} CAST(ad.TotalYield AS float) END) AS decimal(6,2)) AS kg_dia_{n}",
                     f"COUNT({de_esta} 1 END) AS dias_{n}",
                     f"CAST(MAX({de_esta} ad.TotalYield END) AS decimal(6,2)) AS kg_dia_max_{n}"]
    return f"""
        SELECT b.Number AS rp, p.*
        FROM BasicAnimal b
        CROSS APPLY (
          SELECT {", ".join(columnas)}
          FROM AnimalDaily ad
          WHERE ad.BasicAnimal = b.OID AND ad.GCRecord IS NULL AND ad.IsYieldValid = 1
            AND ad.TotalYield > 0 AND ad.TotalYield < {KG_DIA_MAX_PLAUSIBLE}
            AND ad.LactationNumber BETWEEN 1 AND {LACTANCIAS_MAX}
          HAVING COUNT(*) >= {DIAS_MIN_LACTANCIA}
        ) p
        WHERE {rebano.filtro('b', herd)}
        OPTION (MAXDOP 1, LOOP JOIN, {SIN_MEMORIA})
    """


def armar_produccion(data) -> dict:
    """(rp, lactancia, kg_dia, dias, kg_dia_max) de las lactancias con días suficientes."""
    filas = []
    for f in _filas(data):
        filas += [[f["rp"], n, f[f"kg_dia_{n}"], f[f"dias_{n}"], f[f"kg_dia_max_{n}"]]
                  for n in range(1, LACTANCIAS_MAX + 1) if f[f"dias_{n}"] >= DIAS_MIN_LACTANCIA]
    return {"columns": ["rp", "lactancia", "kg_dia", "dias", "kg_dia_max"], "rows": filas}


# --- Cálculo -----------------------------------------------------------------

def _percentil(valor, ordenados: list) -> float:
    """Posición de `valor` en `ordenados` (ascendente), 0-100. Con menos de dos
    puntos de comparación devuelve 50: decir "es la mejor" con N=1 es inventar."""
    n = len(ordenados)
    if n <= 1:
        return 50.0
    menores = sum(1 for v in ordenados if v < valor)
    iguales = sum(1 for v in ordenados if v == valor)
    return 100.0 * (menores + (iguales - 1) / 2.0) / (n - 1)


def _tramo(valor, ideal, malo) -> float:
    """0-100 lineal entre `ideal` (=100) y `malo` (=0), recortado.

    Se usa donde hay una referencia biológica —intervalo entre partos, edad al
    primer parto— en vez del percentil: ahí no interesa el ranking sino la
    distancia a lo que corresponde. Un rodeo entero con mal intervalo no debería
    dar percentiles cómodos.
    """
    if valor is None:
        return None
    if malo == ideal:
        return 50.0
    v = 100.0 * (malo - valor) / (malo - ideal)
    return max(0.0, min(100.0, v))


def _filas(data) -> list:
    idx = {c: i for i, c in enumerate(data["columns"])}
    return [{c: f[i] for c, i in idx.items()} for f in data["rows"]]


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def preparar(vida_data, prod_data) -> dict:
    """Precalcula el contexto del rodeo: las distribuciones contra las que se
    posiciona cada animal. Se hace UNA vez y sirve para todos los animales, que
    es lo que permite cachearlo (ver app.py)."""
    vida = {int(f["rp"]): f for f in _filas(vida_data) if f["rp"] is not None}
    prod = {}
    for f in _filas(prod_data):
        prod.setdefault(int(f["rp"]), {})[int(f["lactancia"])] = f

    # Distribución de kg/día POR LACTANCIA.
    por_lact = {}
    for rp, lacts in prod.items():
        for lact, f in lacts.items():
            por_lact.setdefault(lact, []).append(_num(f["kg_dia"]))
    for lact in por_lact:
        por_lact[lact] = sorted(v for v in por_lact[lact] if v is not None)

    # Distribución de la tasa de enfermedad y de la longevidad, sobre los
    # animales que tienen exposición suficiente para que la tasa signifique algo.
    tasas, longev = [], []
    for rp, f in vida.items():
        t = _tasa_enfermedad(f)
        if t is not None:
            tasas.append(t)
        lg = _longevidad_bruta(f)
        if lg is not None:
            longev.append(lg)
    return {"vida": vida, "prod": prod, "por_lact": por_lact,
            "tasas": sorted(tasas), "longev": sorted(longev),
            "animales": len(vida)}


def _tasa_enfermedad(f: dict):
    """Episodios ponderados por año de exposición. None = no se puede calcular."""
    anios = _num(f.get("anios_expuesta"))
    if anios is None or anios < ANIOS_MIN:
        return None
    total = 0.0
    for clave, cfg in ENFERMEDADES.items():
        total += cfg["peso"] * (int(f.get("enf_" + clave) or 0))
    return total / max(anios, ANIOS_MIN)


def _longevidad_bruta(f: dict):
    """Lactancias por año de vida a partir de los 2 años. Mide si la vaca
    SOSTUVO su carrera, no cuánto vivió: una vaca de 8 años con 2 lactancias
    ocupó lugar sin producir."""
    anios = _num(f.get("anios_expuesta"))
    n = int(f.get("n_partos") or 0)
    if anios is None or anios < ANIOS_MIN or not n:
        return None
    return n / max(anios, ANIOS_MIN)


def _combinar(ejes: dict) -> tuple:
    """Combina los ejes disponibles renormalizando los pesos.

    UN EJE SECUNDARIO QUE NO SE PUEDE MEDIR SE EXCLUYE Y SU PESO SE REPARTE. No
    se cuenta como cero: una vaquillona sin partos no tiene fertilidad "mala",
    tiene fertilidad desconocida, y ponerle 0 la mandaría al fondo del ranking
    por no haber tenido tiempo.

    PERO SIN EL EJE OBLIGATORIO NO HAY ÍNDICE (ver `EJE_OBLIGATORIO`): con la
    redistribución sola, un animal sin producción quedaba puntuado por lo único
    que tenía y podía ganarle a una vaca que produce.
    """
    usables = {k: v for k, v in ejes.items() if v is not None}
    if not usables or ejes.get(EJE_OBLIGATORIO) is None:
        return None, 0.0, {}
    total = sum(PESOS[k] for k in usables)
    aporte = {k: round(PESOS[k] * 100.0 / total, 1) for k in usables}
    score = sum(PESOS[k] * v for k, v in usables.items()) / total
    return round(score, 1), total, aporte


def de_animal(rp: int, ctx: dict) -> dict | None:
    """Índice de mérito de un animal y su desglose. None = el animal no está."""
    f = ctx["vida"].get(int(rp))
    if not f:
        return None
    lacts = ctx["prod"].get(int(rp)) or {}
    detalle = {}

    # --- Producción: percentil dentro de SU MISMA lactancia -----------------
    # Se toma su MEJOR lactancia con dato suficiente: es lo que la vaca demostró
    # que puede. Usar la actual castigaría a una vaca recién parida por estar en
    # el arranque de la curva.
    eje_prod, pd = None, None
    if lacts:
        cands = []
        for lact, fila in lacts.items():
            kg = _num(fila["kg_dia"])
            dist = ctx["por_lact"].get(lact) or []
            if kg is None or len(dist) < 2:
                continue
            cands.append((_percentil(kg, dist), lact, kg, int(fila["dias"]), len(dist)))
        if cands:
            p, lact, kg, dias, n = max(cands)
            eje_prod = p
            pd = {"percentil": round(p, 1), "lactancia": lact, "kg_dia": round(kg, 1),
                  "dias": dias, "pares": n,
                  "texto": (f"{kg:.1f} litros/día en su lactancia {lact}: mejor que el "
                            f"{round(p)}% de las {n} vacas del rodeo que hicieron esa "
                            f"misma lactancia ({dias} días medidos).")}
    detalle["produccion"] = pd or {
        "texto": ("Sin ninguna lactancia con al menos "
                  f"{DIAS_MIN_LACTANCIA} días de producción medidos.")}

    # --- Sanidad: tasa por año de exposición, invertida --------------------
    eje_san, sd = None, None
    tasa = _tasa_enfermedad(f)
    if tasa is not None and len(ctx["tasas"]) > 1:
        # Más enfermedades es peor: el percentil se invierte para que el eje se
        # lea como los demás (más alto = mejor).
        eje_san = 100.0 - _percentil(tasa, ctx["tasas"])
        episodios = {cfg["label"]: int(f.get("enf_" + k) or 0)
                     for k, cfg in ENFERMEDADES.items() if int(f.get("enf_" + k) or 0)}
        anios = _num(f.get("anios_expuesta"))
        sd = {"percentil": round(eje_san, 1), "tasa": round(tasa, 3),
              "anios_expuesta": anios, "episodios": episodios,
              "texto": (("Sin episodios registrados en "
                         f"{anios:.1f} años de exposición: "
                         f"mejor que el {round(eje_san)}% del rodeo.")
                        if not episodios else
                        (", ".join(f"{v} {k.lower()}" for k, v in episodios.items())
                         + f" en {anios:.1f} años"
                         + f" — mejor que el {round(eje_san)}% del rodeo."))}
    detalle["sanidad"] = sd or {
        "texto": (f"Todavía no cumplió {ANIOS_MIN} año(s) desde los "
                  f"{EDAD_INICIO_ANIOS} de edad: no hay exposición suficiente "
                  "para que una tasa de enfermedad signifique algo.")}

    # --- Fertilidad: tres señales con referencia biológica -----------------
    partes, textos = [], []
    n_partos = int(f.get("n_partos") or 0)
    iep = _num(f.get("iep"))
    if n_partos > 1 and iep is not None and iep >= IEP_MIN_PLAUSIBLE:
        v = _tramo(iep, IEP_IDEAL, IEP_MALO)
        partes.append(("iep", v, 0.45))
        textos.append(f"intervalo entre partos de {round(iep)} días "
                      f"(lo bueno es {IEP_IDEAL} o menos)")
    elif n_partos > 1 and iep is not None:
        # Por debajo de 300 días no es una virtud: es un aborto o un parto mal
        # cargado. No se premia ni se castiga, se informa.
        textos.append(f"intervalo entre partos de {round(iep)} días, "
                      f"por debajo de lo biológicamente posible: no se puntúa")
    epp = _num(f.get("meses_primer_parto"))
    if epp is not None:
        v = _tramo(epp, EPP_IDEAL, EPP_MALO)
        partes.append(("primer_parto", v, 0.30))
        textos.append(f"primer parto a los {round(epp)} meses "
                      f"(la referencia es {EPP_IDEAL})")
    sxc = _num(f.get("serv_x_conc"))
    if sxc:
        # 1 servicio por preñez = 100; 5 o más = 0.
        v = _tramo(sxc, 1.0, 5.0)
        partes.append(("serv_x_conc", v, 0.25))
        textos.append(f"{sxc:.1f} servicios por preñez")
    eje_fer, fd = None, None
    if partes:
        peso = sum(p[2] for p in partes)
        eje_fer = sum(v * w for _, v, w in partes) / peso
        fd = {"percentil": round(eje_fer, 1),
              "componentes": {k: round(v, 1) for k, v, _ in partes},
              "n_celos": int(f.get("n_celos") or 0),
              "n_servicios": int(f.get("n_servicios") or 0),
              "n_partos": n_partos,
              "texto": "Se midió con " + "; ".join(textos) + "."}
    detalle["fertilidad"] = fd or {
        "texto": ("Todavía no parió ni tiene servicios efectivos: no hay con qué "
                  "medir fertilidad. No cuenta como mala, se excluye del índice.")}

    # --- Longevidad --------------------------------------------------------
    eje_lon, ld = None, None
    lg = _longevidad_bruta(f)
    if lg is not None and len(ctx["longev"]) > 1:
        eje_lon = _percentil(lg, ctx["longev"])
        ld = {"percentil": round(eje_lon, 1), "lactancias_por_anio": round(lg, 2),
              "n_partos": n_partos, "anios_vida": _num(f.get("anios_vida")),
              "texto": (f"{n_partos} parto(s) en {_num(f.get('anios_expuesta')):.1f} años "
                        f"de carrera ({lg:.2f} por año): mejor que el "
                        f"{round(eje_lon)}% del rodeo.")}
    detalle["longevidad"] = ld or {
        "texto": "Sin partos todavía: no hay carrera que medir."}

    ejes = {"produccion": eje_prod, "sanidad": eje_san,
            "fertilidad": eje_fer, "longevidad": eje_lon}
    score, peso_usado, aporte = _combinar(ejes)
    n_ejes = sum(1 for v in ejes.values() if v is not None)

    # Por qué no hay índice, cuando no hay. El motivo importa: «todavía no
    # produjo» manda al panel de Herencia; «se fue del rodeo antes de que hubiera
    # datos» no manda a ninguna parte.
    sin_indice = None
    if score is None:
        sin_indice = (
            "Este animal todavía no tiene historia productiva medida, y sin eso no "
            "hay índice de mérito: el mérito de una vaca de tambo es producir. "
            "Puntuarla por lo poco que sí se puede medir la premiaría por no haber "
            "tenido oportunidad de fallar. Para un animal sin lactancias, el "
            "estimador que corresponde es el pedigrí — está en el panel de Herencia."
            if ejes.get(EJE_OBLIGATORIO) is None else
            "No se pudo medir ningún eje.")

    return {
        "rp": int(rp),
        "score": score,
        "sin_indice": sin_indice,
        # Un índice armado con poca información no se compara con otro: la
        # pantalla lo marca y la tabla no debería ordenar por él.
        "comparable": bool(score is not None
                            and 100 * peso_usado / sum(PESOS.values()) >= PESO_MIN_COMPARABLE),
        "ejes": {k: (round(v, 1) if v is not None else None) for k, v in ejes.items()},
        "pesos": dict(PESOS),
        # Con qué peso entró cada eje DE VERDAD: si se excluyó alguno, los otros
        # pesan más que lo que dice `pesos`, y eso hay que poder verlo.
        "aporte_real": aporte,
        "detalle": detalle,
        # Sin índice la confianza no es "muy baja": es que no hay índice. Decir
        # "1 de 4 ejes, 0% del peso" al mismo tiempo se contradice.
        "confianza": (CONFIANZA.get(n_ejes, "sin datos") if score is not None
                      else "sin índice"),
        "ejes_medidos": n_ejes,
        "ejes_totales": len(PESOS),
        "peso_cubierto": round(100 * peso_usado / sum(PESOS.values())),
        "rodeo": ctx["animales"],
        # Datos de contexto que no puntúan pero se muestran.
        "vida": {
            "nacimiento": f.get("nacimiento"), "salida": f.get("salida"),
            "anios_vida": _num(f.get("anios_vida")),
            "lactancia": f.get("lactancia"),
            "n_partos": n_partos,
            "primer_parto": f.get("primer_parto"),
            "ultimo_parto": f.get("ultimo_parto"),
            "mellizos": int(f.get("mellizos") or 0),
            "partos_sin_ternero": int(f.get("partos_sin_ternero") or 0),
            "n_celos": int(f.get("n_celos") or 0),
            "n_servicios": int(f.get("n_servicios") or 0),
            "n_concepciones": int(f.get("n_concepciones") or 0),
        },
    }


def escala_rodeo(ctx: dict) -> dict:
    """Distribución del índice en el rodeo, para ubicar un animal sin tener que
    calcular los 4.000. Se calculan todos una vez y se resumen en cuartiles."""
    todos = []
    for rp in ctx["vida"]:
        d = de_animal(rp, ctx)
        if d and d["score"] is not None:
            todos.append(d["score"])
    todos.sort()
    if not todos:
        return {"n": 0}

    def pct(p):
        return todos[min(len(todos) - 1, max(0, int(round(p / 100 * (len(todos) - 1)))))]

    return {"n": len(todos), "p10": pct(10), "p25": pct(25), "p50": pct(50),
            "p75": pct(75), "p90": pct(90)}
