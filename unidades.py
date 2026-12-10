"""Análisis por unidad de ordeño: incidentes, flujos y un puntaje por unidad. Cálculo puro: sin Flask y sin base.

`agregar` junta los ordeños por día, unidad y puesto, y calcula para cada uno lo que esa vaca daría en una unidad típica;
`analizar` saca de ahí el puntaje de un período, el mapa por día y los lados de la espina, con los pesos y las tolerancias que
se le pasen (así cambiarlos no vuelve a leer la base).

Diseño: docs/superpowers/specs/2026-12-05-analisis-unidades-design.md
"""
import collections
import datetime
import statistics

# Lo que devuelve `sql_unidades` de cada sala, una fila por ordeño. `dia` son los días desde el primero pedido y `lado`,
# el que anota DelPro en la espina (la rotativa no tiene).
COLUMNAS = ("dia", "puesto", "lado", "animal", "comodin", "kg", "esperado", "conductividad", "cond_valida", "flujo_medio",
            "flujo_pico", "flujo_0_15", "flujo_15_30", "flujo_30_60", "flujo_60_120", "flujo_retiro", "bajo_arranque",
            "duracion_s", "bloqueos", "deslizamientos", "patadas", "recolocaciones", "forzada", "retiro_manual",
            "modo_manual", "error_medidor", "sobre_bloqueo", "alarma_baja", "alarma_conductividad", "alarma_sangre")

MIN_ORDENOS = 50          # con menos ordeños en el período, la unidad no tiene puntaje
MIN_ORDENOS_DIA = 15      # lo mismo para un día del mapa
MIN_DATOS = 20            # datos de una medida para puntuarla en una unidad o en un puesto...
MIN_DATOS_DIA = 10        # ...y en un día
MIN_VACA = 5              # ordeños de una vaca para usar lo suyo; con menos, lo típico de la sala
VUELTAS = 8               # tope de vueltas de «primero las vacas, después las unidades» (ver `_esperador`)
VARIACION = 2.0           # tolerancia = tantas veces lo que varían normalmente las unidades entre sí (nunca bajo el piso)
MIN_SUCESOS = 3           # un suceso resta recién si pasó en tantos ordeños: con pocos, dos de casualidad ya se pasan
COBERTURA_TOTAL = 0.9     # con menos de esta parte de sus ordeños con duración, una unidad no tiene tiempo total ese día
DIA_ENTERO = 0.8          # con menos de esta parte de los ordeños de un día normal, el día de la sala está a medias
DIAS_CERCANOS = 7         # un día normal es la mediana de los días leídos a no más de estos de distancia

# (clave, nombre, medidas, para dónde va mal, puntos máximos)
FACTORES = (
    ("bloqueos", "Bloqueos", ("bloqueos",), "sube", 20),
    ("deslizamientos", "Deslizamientos", ("deslizamientos",), "sube", 20),
    ("leche", "Leche distinta de la prevista", ("leche", "sin_leche"), "ambos", 20),
    ("flujo", "Flujo medio y pico bajos", ("flujo_medio", "flujo_pico"), "baja", 20),
    ("error_medidor", "Error de medidor", ("error_medidor",), "sube", 15),
    ("patadas", "Patadas", ("patadas",), "sube", 10),
    ("recolocaciones", "Recolocaciones", ("recolocaciones",), "sube", 10),
    ("manual", "Retiro o modo manual", ("manual",), "sube", 10),
    ("bajo_arranque", "Flujo bajo al arrancar", ("bajo_arranque",), "sube", 10),
    ("conductividad", "Conductividad corrida", ("conductividad",), "ambos", 10),
    ("forzada", "Retirada forzada", ("forzada",), "sube", 5),
)
SOLO_ROTATIVA = ("error_medidor",)
_SENTIDOS = {"sin_leche": "sube"}     # las medidas que van mal para otro lado que el resto de su factor
# Las medidas que son «pasó o no pasó» en un ordeño (ver `MIN_SUCESOS`), en el orden en que se muestran. Son las que
# pueden tener un límite de falla crítica.
SUCESOS = ("deslizamientos", "bloqueos", "patadas", "recolocaciones", "forzada", "manual", "sin_leche", "error_medidor")

# «Unidades con fallas» (Ordeño en vivo, Sala en vivo y las tablets): una unidad es CRÍTICA cuando algo de `SUCESOS` pasa
# en más de ese % de sus ordeños, y además se muestran las que pierden puntos. Es de cada tambo (⚙ Configuración ›
# Ordeño en vivo, ver unidades_config.py); un límite en 0 no se usa.
LIMITES_FABRICA = {"deslizamientos": 15, "bloqueos": 6}
PUNTAJE_CORTE = 100       # se muestran las que tienen menos puntos que esto: 100, cualquier descuento; 0, solo las críticas
DIAS_VIVO = 2             # con los ordeños de cuántos días se las juzga...
DIAS_VIVO_RANGO = (2, 14)  # ...entre cuántos se puede elegir (con uno solo, recién empezado el día no habría con qué)

# (nombre, unidad, piso de tolerancia de las que puntúan; None = solo se muestra)
_MEDIDAS = {
    "bloqueos": ("Bloqueos", "%", 3), "deslizamientos": ("Deslizamientos", "%", 3),
    "leche": ("Leche contra lo previsto", "%", 3), "sin_leche": ("Ordeños casi sin leche", "%", 2),
    "flujo_medio": ("Flujo medio", "kg/min", 0.15),
    "flujo_pico": ("Flujo pico", "kg/min", 0.3), "error_medidor": ("Error de medidor", "%", 1),
    "patadas": ("Patadas", "%", 1), "recolocaciones": ("Recolocaciones", "%", 1),
    "manual": ("Retiro o modo manual", "%", 1), "bajo_arranque": ("Flujo bajo al arrancar", "s", 1),
    "conductividad": ("Conductividad", "", 2), "forzada": ("Retirada forzada", "%", 1),
    "alarma_sangre": ("Alarma de sangre", "%", None), "alarma_conductividad": ("Alarma de conductividad", "%", None),
    "alarma_baja": ("Alarma de baja producción", "%", None), "sobre_bloqueo": ("Bloqueo anulado", "%", None),
    "kg": ("Leche por ordeño", "kg", None), "duracion": ("Duración promedio del ordeño", "s", None),
    "flujo_0_15": ("Flujo 0 a 15 s", "kg/min", None), "flujo_15_30": ("Flujo 15 a 30 s", "kg/min", None),
    "flujo_30_60": ("Flujo 30 a 60 s", "kg/min", None), "flujo_60_120": ("Flujo 60 a 120 s", "kg/min", None),
    "flujo_retiro": ("Flujo al retirar", "kg/min", None),
}
# En la espina DelPro no registra los segundos de flujo bajo al arrancar, sino el porcentaje del ordeño con flujo bajo.
_CONVENCIONAL = {"bajo_arranque": ("Tiempo con flujo bajo", "%", 2)}
_CUENTAS = ("bloqueos", "deslizamientos", "patadas", "recolocaciones")     # de estas se suma cuántas veces pasó


def medidas_de(sala: str) -> dict:
    """{clave: {"nombre", "unidad", "piso"}} de la sala."""
    juntas = {**_MEDIDAS, **(_CONVENCIONAL if sala == "convencional" else {})}
    if sala != "rotativa":
        juntas = {k: v for k, v in juntas.items() if k not in SOLO_ROTATIVA}
    return {k: {"nombre": n, "unidad": u, "piso": p} for k, (n, u, p) in juntas.items()}


def factores_de(sala: str) -> list:
    nombres = {"bajo_arranque": _CONVENCIONAL["bajo_arranque"][0]} if sala == "convencional" else {}
    return [{"clave": c, "nombre": nombres.get(c, n), "medidas": list(m), "peso": p,
             "sentidos": {medida: _SENTIDOS.get(medida, s) for medida in m}}
            for c, n, m, s, p in FACTORES if sala == "rotativa" or c not in SOLO_ROTATIVA]


def pesos_defecto(sala: str) -> dict:
    return {f["clave"]: f["peso"] for f in factores_de(sala)}


def tolerancias_defecto(sala: str) -> dict:
    return {clave: m["piso"] for clave, m in medidas_de(sala).items() if m["piso"] is not None}


def limites_defecto(sala: str) -> dict:
    """{medida: % de ordeños desde el que es crítica} de todo lo que en esa sala puede tener un límite; 0 = sin límite."""
    medidas = medidas_de(sala)
    return {medida: LIMITES_FABRICA.get(medida, 0) for medida in SUCESOS if medida in medidas}


def unidad_de(puesto: int, compartidas: bool, puestos_por_lado: int) -> int:
    """En la espina, la misma unidad atiende el puesto k de cada lado."""
    if compartidas and puestos_por_lado:
        return (puesto - 1) % puestos_por_lado + 1
    return puesto


def _en_texto(partes: list) -> str:
    return partes[0] if len(partes) == 1 else f"{', '.join(partes[:-1])} y {partes[-1]}"


def _tramos(numeros: list) -> str:
    """«4, 6 y 7», «9 a 12 y 14»: tres o más seguidos se dicen como tramo."""
    seguidos = []
    for n in numeros:
        if seguidos and n == seguidos[-1][-1] + 1:
            seguidos[-1].append(n)
        else:
            seguidos.append([n])
    partes = []
    for t in seguidos:
        partes += [f"{t[0]} a {t[-1]}"] if len(t) >= 3 else [str(n) for n in t]
    return _en_texto(partes)


_CORREGIR = "Corregí los puestos por lado en ⚙ Configuración y volvé a abrir esta pestaña."


# ------------------------------------------------------------------------------ armado
def _revisar_sala(puestos, lados: int, por_lado: int, corregir: str = _CORREGIR) -> tuple:
    """`(problema que impide calcular, puestos que se dejan afuera)`: si los puestos que aparecen no entran en la sala
    cargada, juntarlos de a dos daría unidades inventadas."""
    conteo = collections.Counter(p for p in puestos if p is not None and p >= 1)
    if not conteo:
        return None, set()
    total = sum(conteo.values())
    usados = [p for p, n in conteo.items() if n >= max(5, total * 0.002)] or list(conteo)
    maximo = max(usados)
    sobran = {p for p in conteo if p > lados * por_lado}
    forma = f"{lados} lados × {por_lado} puestos"
    if sum(conteo[p] for p in sobran) > total * 0.02:
        return f"Hay ordeños hasta el puesto {maximo} y la sala está cargada como {forma}. {corregir}", set()
    if maximo <= (lados - 1) * por_lado:
        return f"La sala está cargada como {forma}, pero no hay ordeños después del puesto {maximo}. {corregir}", set()
    return None, sobran


def _revisar_lados(puestos, anotados, lados: int, por_lado: int, corregir: str = _CORREGIR):
    """Con los puestos por lado bien cargados, cada lado que anota DelPro cae entero en una tanda de `por_lado` puestos.
    Si no, la sala tiene otra cantidad y se juntarían puestos que no comparten unidad. `None` si cierra o no se sabe."""
    conteo = collections.defaultdict(collections.Counter)
    for puesto, lado in zip(puestos, anotados):
        if puesto is not None and 1 <= puesto <= lados * por_lado and lado is not None:
            conteo[puesto][lado] += 1
    # De cada puesto, el lado que más veces se le anotó: un dato suelto mal cargado no cambia nada.
    de_puesto = {p: c.most_common(1)[0][0] for p, c in conteo.items() if sum(c.values()) >= 5}
    if len(set(de_puesto.values())) < 2:
        return None
    pares = {((p - 1) // por_lado, lado) for p, lado in de_puesto.items()}
    if len(pares) == len({tanda for tanda, _ in pares}) == len({lado for _, lado in pares}):
        return None
    por_numero = collections.defaultdict(list)
    for p, lado in de_puesto.items():
        por_numero[lado].append(p)
    donde = _en_texto([f"el lado {lado} en los puestos {min(ps)} a {max(ps)}" for lado, ps in sorted(por_numero.items())])
    return f"La sala está cargada como {lados} lados × {por_lado} puestos, pero DelPro registra {donde}. {corregir}"


def _si_no(columna) -> list:
    return [None if v is None else (100.0 if v > 0 else 0.0) for v in columna]


def _entre(columna, desde, hasta, sin_cero=False) -> list:
    return [v if v is not None and desde <= v <= hasta and not (sin_cero and v == 0) else None for v in columna]


def _valores(c: dict, sala: str) -> dict:
    """Por medida, el valor de cada ordeño (None: no sirve para esa medida). Los sí/no valen 100 o 0, así el promedio es
    un porcentaje."""
    sueltas = ("bloqueos", "deslizamientos", "patadas", "recolocaciones", "forzada", "error_medidor", "sobre_bloqueo",
               "alarma_baja", "alarma_conductividad", "alarma_sangre")
    res = {m: _si_no(c[m]) for m in sueltas}
    res["manual"] = [None if a is None and b is None else (100.0 if (a or 0) > 0 or (b or 0) > 0 else 0.0)
                     for a, b in zip(c["retiro_manual"], c["modo_manual"])]
    # La previsión de DelPro de una vaca sin identificar no es de nadie, y las absurdas no dicen nada de la unidad.
    res["leche"] = [100.0 * k / e if not x and k is not None and e is not None and 3 <= e <= 60 and 0.2 <= k / e <= 2.5
                    else None for k, e, x in zip(c["kg"], c["esperado"], c["comodin"])]
    # Lo que casi no sacó (nada, o menos del 20 % de lo previsto) no dice cuánto saca la unidad y queda afuera de lo de
    # arriba: se cuenta aparte, así una unidad que no saca leche no queda como si no tuviera nada raro.
    res["sin_leche"] = [100.0 if k is None or k <= 0 or (not x and e is not None and 3 <= e <= 60 and k / e < 0.2)
                        else 0.0 for k, e, x in zip(c["kg"], c["esperado"], c["comodin"])]
    res["conductividad"] = [v if v is not None and v > 0 and valida != 0 else None
                            for v, valida in zip(c["conductividad"], c["cond_valida"])]
    res["flujo_medio"] = _entre(c["flujo_medio"], 0, 15, sin_cero=True)
    res["flujo_pico"] = _entre(c["flujo_pico"], 0, 15, sin_cero=True)
    res["bajo_arranque"] = _entre(c["bajo_arranque"], 0, 900 if sala == "rotativa" else 100)
    res["duracion"] = _entre(c["duracion_s"], 30, 1800)        # la convencional graba fines de relleno
    res["kg"] = _entre(c["kg"], 0, 100, sin_cero=True)
    for m in ("flujo_0_15", "flujo_15_30", "flujo_30_60", "flujo_60_120", "flujo_retiro"):
        res[m] = _entre(c[m], 0, 15)
    return res


def _esperador(pares: list, cuantos: list, suma: list, vacas: int, unidades: int, paso: float) -> list:
    """Lo que daría cada vaca en una unidad típica: una lista por número de vaca, con una posición más al final (la -1)
    para los ordeños sin dueño. `pares` son los (vaca, unidad) que hay (vaca -1: sin dueño); `cuantos` y `suma`, los
    ordeños con dato de cada par y cuánto sumaron.

    No alcanza con el promedio de la vaca en las demás: una unidad muy rota se lo ensuciaría y haría quedar mal a las
    sanas. Por eso se alterna: cuánto hace cada vaca descontando lo que sus unidades tienen de distinto, y cuánto tiene de
    distinto cada unidad descontando lo que hacen sus vacas, midiendo contra la del medio (la mediana), hasta que ningún
    efecto cambie más que `paso` (en los datos reales, 3 o 4 vueltas)."""
    con_datos = [k for k, n in enumerate(cuantos) if n]
    if not con_datos:
        return [0.0] * (vacas + 1)
    veces = [0] * vacas
    for k in con_datos:
        a = pares[k][0]
        if a >= 0:
            veces[a] += cuantos[k]
    datos = []
    for k in con_datos:
        a, u = pares[k]
        datos.append((a if a >= 0 and veces[a] >= MIN_VACA else -1, u, cuantos[k], suma[k]))
    del_conjunto = sum(d[3] for d in datos) / sum(d[2] for d in datos)
    con_dueno = [d for d in datos if d[0] >= 0]
    efecto = [0.0] * unidades
    base, tipico, medio = [None] * vacas, del_conjunto, 0.0
    for _ in range(VUELTAS):
        de_vaca, ordenos_vaca = [0.0] * vacas, [0] * vacas
        for a, u, n, s in con_dueno:
            de_vaca[a] += s - n * efecto[u]
            ordenos_vaca[a] += n
        base = [t / n if n else None for t, n in zip(de_vaca, ordenos_vaca)]
        identificados = sum(ordenos_vaca)
        tipico = sum(de_vaca) / identificados if identificados else del_conjunto
        resto, ordenos = [0.0] * unidades, [0] * unidades
        for a, u, n, s in datos:
            resto[u] += s - n * (base[a] if a >= 0 else tipico)
            ordenos[u] += n
        medio = statistics.median(r / n for r, n in zip(resto, ordenos) if n)
        nuevo = [r / n - medio if n else 0.0 for r, n in zip(resto, ordenos)]
        cambio = max(abs(x - y) for x, y in zip(nuevo, efecto))
        efecto = nuevo
        if cambio <= paso:
            break
    return [(tipico if b is None else b) + medio for b in base] + [tipico + medio]


def agregar(columnas, filas, sala: str, dias: int, lados: int = 1, puestos_por_lado: int = 0,
            compartidas: bool = True, puestos: int = 0) -> dict:
    """Los ordeños de `dias` días juntados por (día, unidad, puesto): cuántos hubo y, por medida,
    `[datos, suma de lo que pasó, suma de lo esperado, veces]`. `puestos` son los de la rotativa: con eso (o con los
    puestos por lado de la espina) las unidades que no tuvieron ningún ordeño también quedan en la lista."""
    compartidas = bool(compartidas and sala == "convencional" and lados > 1 and puestos_por_lado)
    res = {"sala": sala, "compartidas": compartidas, "dias": dias, "problema_sala": None, "avisos": [],
           "puestos": {}, "celdas": {}}
    if not filas:
        return res
    posicion = {c: list(columnas).index(c) for c in COLUMNAS}
    traspuestas = list(zip(*filas))
    c = {nombre: traspuestas[posicion[nombre]] for nombre in COLUMNAS}

    afuera = set()
    if compartidas:
        res["problema_sala"], afuera = _revisar_sala(c["puesto"], lados, puestos_por_lado)
        res["problema_sala"] = res["problema_sala"] or _revisar_lados(c["puesto"], c["lado"], lados, puestos_por_lado)
        if res["problema_sala"]:
            return res
    indices = [i for i, (p, d) in enumerate(zip(c["puesto"], c["dia"]))
               if p is not None and p >= 1 and p not in afuera and d is not None and 0 <= d < dias]
    if afuera:
        sueltos = sum(1 for p in c["puesto"] if p in afuera)
        cuales = ", ".join(str(p) for p in sorted(afuera))
        res["avisos"].append(f"1 ordeño en un puesto que no existe en la sala ({cuales}) no se cuenta." if sueltos == 1
                             else f"{sueltos} ordeños en puestos que no existen en la sala ({cuales}) no se cuentan.")

    # Cada ordeño con el número de su unidad, de su vaca (-1: sin dueño), de su par (vaca, unidad) y de su celda
    # (día, unidad, puesto): con esos números las cuentas van sobre listas, mucho más rápido que sobre diccionarios.
    de_unidad = [unidad_de(c["puesto"][i], compartidas, puestos_por_lado) for i in indices]
    numero_unidad = {u: k for k, u in enumerate(sorted(set(de_unidad)))}
    animales = [None if c["comodin"][i] else c["animal"][i] for i in indices]
    numero_vaca = {a: k for k, a in enumerate(dict.fromkeys(a for a in animales if a is not None))}
    vaca = [numero_vaca.get(a, -1) for a in animales]
    numero_par, numero_celda = {}, {}
    par = [numero_par.setdefault((v, numero_unidad[u]), len(numero_par)) for v, u in zip(vaca, de_unidad)]
    celda = [numero_celda.setdefault((c["dia"][i], u, c["puesto"][i]), len(numero_celda))
             for i, u in zip(indices, de_unidad)]
    pares = list(numero_par)
    ordenos = collections.Counter(celda)
    res["celdas"] = {clave: {"ordenos": ordenos[k], "m": {}} for clave, k in numero_celda.items()}
    de_celda = [x["m"] for x in res["celdas"].values()]          # en el orden de los números de celda
    if compartidas:
        previstas = range(1, puestos_por_lado + 1)
    else:
        previstas = range(1, (lados * puestos_por_lado if sala == "convencional" else puestos) + 1)
    for u in sorted(set(numero_unidad) | set(previstas)):
        res["puestos"][u] = ([u + lado * puestos_por_lado for lado in range(lados)] if compartidas else [u])

    valores = _valores(c, sala)
    for medida, info in medidas_de(sala).items():
        x = [valores[medida][i] for i in indices]
        cuantos, suma = [0] * len(pares), [0.0] * len(pares)
        for p, valor in zip(par, x):
            if valor is not None:
                cuantos[p] += 1
                suma[p] += valor
        esperado = _esperador(pares, cuantos, suma, len(numero_vaca), len(numero_unidad), (info["piso"] or 1) / 100)
        cuenta = [c[medida][i] or 0 for i in indices] if medida in _CUENTAS else [1 if v == 100.0 else 0 for v in x]
        n, s, e, t = [0] * len(de_celda), [0.0] * len(de_celda), [0.0] * len(de_celda), [0] * len(de_celda)
        for j, valor, a, veces in zip(celda, x, vaca, cuenta):
            if valor is not None:
                n[j] += 1
                s[j] += valor
                e[j] += esperado[a]
                t[j] += veces
        for j, m in enumerate(de_celda):
            if n[j]:
                m[medida] = [n[j], s[j], e[j], t[j]]
    return res


def totales(columnas, filas, sala: str) -> dict:
    """Todos los ordeños juntos, sin separar por unidad: cuántos hubo y, por medida, `[datos, suma]`. Son los mismos
    valores por ordeño con que se comparan las unidades (`_valores`), así que lo de la sala es suma / datos (en los sí/no,
    el % de ordeños en que pasó). Lo usa «Comparar tambos»; la forma de la sala acá no importa."""
    res = {"ordenos": 0, "medidas": {}}
    if not filas:
        return res
    posicion = {c: list(columnas).index(c) for c in COLUMNAS}
    traspuestas = list(zip(*filas))
    c = {nombre: traspuestas[posicion[nombre]] for nombre in COLUMNAS}
    indices = [i for i, p in enumerate(c["puesto"]) if p is not None and p >= 1]
    res["ordenos"] = len(indices)
    valores = _valores(c, sala)
    for medida in medidas_de(sala):
        x = [valores[medida][i] for i in indices if valores[medida][i] is not None]
        if x:
            res["medidas"][medida] = [len(x), sum(x)]
    return res


def revisar_forma(puestos, anotados, lados: int, por_lado: int) -> tuple:
    """Para quien junta de a dos en el momento («Tareas», el diagnóstico): `(problema o None, puestos que se dejan
    afuera)`, con la misma revisión que la pestaña «Unidades». `puestos` y `anotados` (el lado) van uno por ordeño."""
    corregir = "Corregí los puestos por lado en ⚙ Configuración."
    problema, afuera = _revisar_sala(puestos, lados, por_lado, corregir)
    return problema or _revisar_lados(puestos, anotados, lados, por_lado, corregir), afuera


# ------------------------------------------------------------------------------ incidencias de las últimas 24 horas
_SE_SUMAN = ("desliz", "patadas", "bloqueos", "recoloc", "retiradas", "ordenos_dia", "ordenos_con_desliz",
             "ordenos_con_bloqueo", "ordenos_con_esperado")


def incidencias_por_unidad(columnas, filas, lados: int, puestos_por_lado: int, compartidas: bool) -> tuple:
    """`(unidades, problema)` a partir de las incidencias por puesto de una espina (`sala_convencional.sql_sala_incidencias`):
    cada unidad suma el puesto k de cada lado, como la pestaña «Unidades». De cada una, `unidad`, `puestos` y los conteos;
    `prod_relativa_pct` pesa cada puesto por los ordeños que tenían producción esperada (None: ninguno la tenía). La que no
    ordeñó en las 24 horas no se lista. Si los puestos de la última semana (`ordenos_forma`) no entran en la sala cargada,
    no junta nada y dice por qué (`problema`)."""
    di = {c: i for i, c in enumerate(columnas)}
    juntar = bool(compartidas and lados > 1 and puestos_por_lado)
    puestos, anotados = [], []                      # uno por ordeño, como los espera la revisión de la pestaña
    for f in filas:
        puestos += [f[di["puesto"]]] * (f[di["ordenos_forma"]] or 0)
        anotados += [f[di["lado"]]] * (f[di["ordenos_forma"]] or 0)
    afuera = set()
    if juntar:
        problema, afuera = revisar_forma(puestos, anotados, lados, puestos_por_lado)
        if problema:
            return [], problema

    sumas, pesos = {}, {}
    for f in filas:
        puesto = f[di["puesto"]]
        if puesto is None or puesto < 1 or puesto in afuera:
            continue
        u = unidad_de(puesto, juntar, puestos_por_lado)
        suma = sumas.setdefault(u, dict.fromkeys(_SE_SUMAN, 0))
        for c in _SE_SUMAN:
            suma[c] += f[di[c]] or 0
        con_esperado, relativa = f[di["ordenos_con_esperado"]] or 0, f[di["prod_relativa_pct"]]
        if con_esperado and relativa is not None:
            peso = pesos.setdefault(u, [0.0, 0])
            peso[0] += relativa * con_esperado
            peso[1] += con_esperado
    return [{"unidad": u, "puestos": [u + lado * puestos_por_lado for lado in range(lados)] if juntar else [u],
             **sumas[u], "prod_relativa_pct": pesos[u][0] / pesos[u][1] if u in pesos else None}
            for u in sorted(sumas) if sumas[u]["ordenos_dia"]], None


# ------------------------------------------------------------------------------ puntaje
def _sumar(destino: dict, celda: dict) -> None:
    destino["ordenos"] += celda["ordenos"]
    for medida, valores in celda["m"].items():
        acumulado = destino["m"].get(medida)
        if acumulado is None:
            destino["m"][medida] = list(valores)
        else:
            for k in range(4):
                acumulado[k] += valores[k]


def _al_nivel(acumulado: list, corrido: float) -> float:
    """«Se esperaba», al nivel que tuvo la sala en el período. Lo esperado de cada vaca sale de toda la ventana; `corrido` es
    lo que se apartó de eso la unidad del medio en el período (si la sala entera subió o bajó, no es de ninguna unidad).
    Contra este número compara el puntaje."""
    return round(max(0.0, acumulado[2] / acumulado[0] + corrido), 2)


def _penalidad(diferencia: float, referencia: tuple, sentido: str) -> float:
    """0 hasta la tolerancia, 1 a las tres tolerancias, en línea recta."""
    centro, tolerancia = referencia
    exceso = (diferencia - centro if sentido == "sube" else centro - diferencia if sentido == "baja"
              else abs(diferencia - centro))
    if exceso - tolerancia <= 1e-9:
        return 0.0
    return min(1.0, (exceso - tolerancia) / (2 * tolerancia))


def _diferencia(acumulado: list) -> float:
    """Lo que dio menos lo que se esperaba, por ordeño."""
    return (acumulado[1] - acumulado[2]) / acumulado[0]


def _penalidad_de(medida: str, acumulado: list, referencia: tuple, sentido: str) -> float:
    # De un suceso, `acumulado[1]` es 100 por cada ordeño en que pasó.
    if medida in SUCESOS and acumulado[1] < 100 * MIN_SUCESOS - 0.5:
        return 0.0
    return _penalidad(_diferencia(acumulado), referencia, sentido)


def _puntos(peso: float, penalidad: float) -> int:
    """Puntos enteros, así «100 menos lo perdido» da exacto; al menos 1 si se pasó de la tolerancia."""
    if penalidad <= 0 or peso <= 0:
        return 0
    return max(1, int(peso * penalidad + 0.5))


def _evaluar(sumas: dict, unidades: list, factores: list, cfg: dict, min_ordenos: int, min_datos: int) -> tuple:
    """`(referencia por medida, evaluación por unidad)` de un período (o de un día)."""
    vacio = {"ordenos": 0, "m": {}}
    puntuables = [u for u in unidades if sumas.get(u, vacio)["ordenos"] >= max(1, min_ordenos)]

    def datos(u, medida):
        acumulado = sumas.get(u, vacio)["m"].get(medida)
        return acumulado if acumulado and acumulado[0] >= min_datos else None

    referencia = {}
    for factor in factores:
        for medida in factor["medidas"]:
            diferencias = [_diferencia(a) for a in (datos(u, medida) for u in puntuables) if a]
            if not diferencias:
                continue
            centro = statistics.median(diferencias)
            dispersion = statistics.median(abs(d - centro) for d in diferencias)
            referencia[medida] = (centro, max(cfg["tolerancias"][medida], VARIACION * 1.4826 * dispersion))

    res = {}
    for u in unidades:
        evaluacion = res[u] = {"puntaje": None, "perdidas": [], "puntos": {}}
        if u not in puntuables:
            continue
        perdido = 0
        for factor in factores:
            peso, peor = cfg["pesos"][factor["clave"]], None
            for medida in factor["medidas"]:
                a = datos(u, medida)
                if not a or medida not in referencia:
                    continue
                penalidad = _penalidad_de(medida, a, referencia[medida], factor["sentidos"][medida])
                evaluacion["puntos"][medida] = _puntos(peso, penalidad)
                if peor is None or penalidad > peor[0]:
                    peor = (penalidad, medida, a)
            if peor and _puntos(peso, peor[0]):
                penalidad, medida, a = peor
                puntos = _puntos(peso, penalidad)
                perdido += puntos
                evaluacion["perdidas"].append({"factor": factor["clave"], "puntos": puntos, "medida": medida,
                                               "obs": round(a[1] / a[0], 2), "esp": _al_nivel(a, referencia[medida][0])})
        evaluacion["perdidas"].sort(key=lambda p: -p["puntos"])
        evaluacion["puntaje"] = max(0, 100 - perdido)
    return referencia, res


def _resumen_medidas(acumulado: dict, corridos: dict) -> dict:
    return {medida: {"obs": round(a[1] / a[0], 2), "esp": _al_nivel(a, corridos.get(medida, 0.0)), "n": a[0], "total": a[3]}
            for medida, a in acumulado["m"].items() if a[0]}


def _donde_falla(acumulado, unidad, puestos, por_puesto, evaluacion, referencia, factores) -> dict:
    """Por factor que restó: "ambos" (es la unidad), [puesto] (es ese puesto), "opuestos" (se apartan los dos, cada uno
    para un lado) o "repartido"."""
    res = {}
    sentidos = {f["clave"]: f["sentidos"] for f in factores}
    for perdida in evaluacion["perdidas"]:
        medida = perdida["medida"]
        centro = referencia[medida][0]
        arriba = _diferencia(acumulado["m"][medida]) > centro          # para dónde se fue la unidad entera
        con_datos, fallan, al_reves = [], [], []
        for p in puestos:
            a = por_puesto.get((unidad, p), {"m": {}})["m"].get(medida)
            if not a or a[0] < MIN_DATOS:
                continue
            con_datos.append(p)
            if _penalidad_de(medida, a, referencia[medida], sentidos[perdida["factor"]][medida]) > 0:
                (fallan if (_diferencia(a) > centro) == arriba else al_reves).append(p)
        if len(con_datos) < 2:
            continue
        res[perdida["factor"]] = ("opuestos" if al_reves else "ambos" if fallan == con_datos else fallan if fallan
                                  else "repartido")
    return res


def analizar(agregado: dict, ventana_desde: datetime.date, desde: datetime.date, hasta: datetime.date,
             cfg: dict | None = None) -> dict:
    """El análisis del período `desde`–`hasta` (dentro de la ventana agregada, que arranca en `ventana_desde`)."""
    sala = agregado["sala"]
    cfg = cfg or {}
    completa = {"pesos": {**pesos_defecto(sala), **(cfg.get("pesos") or {})},
                "tolerancias": {**tolerancias_defecto(sala), **(cfg.get("tolerancias") or {})},
                "min_ordenos": cfg.get("min_ordenos") or MIN_ORDENOS}
    factores = [{**f, "peso": completa["pesos"][f["clave"]]} for f in factores_de(sala)]
    primero = max(0, (desde - ventana_desde).days)
    ultimo = min(agregado["dias"] - 1, (hasta - ventana_desde).days)
    indices = list(range(primero, ultimo + 1))
    res = {"sala": sala, "compartidas": agregado["compartidas"], "problema_sala": agregado["problema_sala"],
           "avisos": list(agregado["avisos"]), "factores": factores, "min_ordenos": completa["min_ordenos"],
           "min_sucesos": MIN_SUCESOS,
           "dias": [(ventana_desde + datetime.timedelta(days=d)).isoformat() for d in indices],
           "medidas": {}, "unidades": [], "mapa": {"unidades": [], "puntaje": [], "medidas": {}}}

    periodo, por_puesto, por_dia = {}, {}, {d: {} for d in indices}
    for (dia, u, puesto), celda in agregado["celdas"].items():
        if dia not in por_dia:
            continue
        for destino, clave in ((periodo, u), (por_puesto, (u, puesto)), (por_dia[dia], u)):
            _sumar(destino.setdefault(clave, {"ordenos": 0, "m": {}}), celda)

    # Sin ningún ordeño en esos días no se lista ninguna; con ordeños, las que no tuvieron se listan y se dicen.
    numeros = sorted(agregado["puestos"]) if periodo else []
    sin = [u for u in numeros if u not in periodo]
    if sin:
        una = len(sin) == 1
        res["avisos"].append(f"Sin ningún ordeño en esos días: {'unidad' if una else 'unidades'} {_tramos(sin)}. Fijate si "
                             f"{'estuvo' if una else 'estuvieron'} fuera de servicio.")

    referencia, evaluadas = _evaluar(periodo, numeros, factores, completa, completa["min_ordenos"], MIN_DATOS)
    puntuables = [u for u in numeros if evaluadas[u]["puntaje"] is not None]
    corridos = {}
    for medida, info in medidas_de(sala).items():
        def juntar(cuales):
            return [a for a in (periodo.get(u, {"m": {}})["m"].get(medida) for u in cuales) if a and a[0]]
        con_datos = juntar(puntuables) or juntar(numeros)      # si ninguna con puntaje la tiene, lo de todas
        if not con_datos:
            continue
        centro, tolerancia = referencia.get(medida, (None, None))
        corridos[medida] = statistics.median(map(_diferencia, con_datos)) if centro is None else centro
        res["medidas"][medida] = {
            "nombre": info["nombre"], "unidad": info["unidad"], "puntua": info["piso"] is not None,
            "tipica": round(statistics.median(a[1] / a[0] for a in con_datos), 2),
            "centro": None if centro is None else round(centro, 3),
            "tolerancia": None if tolerancia is None else round(tolerancia, 3)}

    for u in numeros:
        acumulado = periodo.get(u, {"ordenos": 0, "m": {}})
        evaluacion = evaluadas[u]
        medidas = _resumen_medidas(acumulado, corridos)
        for medida, puntos in evaluacion["puntos"].items():
            medidas[medida]["puntos"] = puntos
        lados, donde = [], {}
        if agregado["compartidas"]:
            for p in agregado["puestos"][u]:
                del_puesto = por_puesto.get((u, p), {"ordenos": 0, "m": {}})
                lados.append({"puesto": p, "ordenos": del_puesto["ordenos"],
                              "medidas": _resumen_medidas(del_puesto, corridos)})
            donde = _donde_falla(acumulado, u, agregado["puestos"][u], por_puesto, evaluacion, referencia, factores)
        res["unidades"].append({"unidad": u, "puestos": agregado["puestos"][u], "ordenos": acumulado["ordenos"],
                                "puntaje": evaluacion["puntaje"], "perdidas": evaluacion["perdidas"],
                                "medidas": medidas, "lados": lados, "donde": donde})
    res["unidades"].sort(key=lambda x: (x["puntaje"] is None, x["puntaje"] or 0, x["unidad"]))

    # El mapa: cada día es un período de un día, con su propia unidad del medio y su propia variación.
    puntuadas = [m for f in factores for m in f["medidas"] if m in res["medidas"]]
    mapa = res["mapa"]
    mapa["unidades"] = numeros
    mapa["puntaje"] = [[None] * len(indices) for _ in numeros]
    mapa["medidas"] = {m: [[None] * len(indices) for _ in numeros] for m in puntuadas}
    for columna, dia in enumerate(indices):
        _, del_dia = _evaluar(por_dia[dia], numeros, factores, completa, MIN_ORDENOS_DIA, MIN_DATOS_DIA)
        for fila, u in enumerate(numeros):
            mapa["puntaje"][fila][columna] = del_dia[u]["puntaje"]
            for medida, puntos in del_dia[u]["puntos"].items():
                a = por_dia[dia][u]["m"][medida]
                mapa["medidas"][medida][fila][columna] = [round(a[1] / a[0], 2), puntos]
    if "duracion" in res["medidas"]:
        _tiempos(res, por_dia, indices, _dias_enteros(agregado["celdas"]))
    return res


def _dias_enteros(celdas: dict) -> set:
    """Los días de la ventana (contados desde su comienzo) en los que la sala tiene casi todos sus ordeños: al menos
    `DIA_ENTERO` de los de un día normal, que es la mediana de los días cercanos (el 80 % es la regla de `salud._ANCLA`).
    Quedan afuera el día de un backup sacado a mitad de camino y los días sin ningún ordeño. Contra la mediana de TODA la
    ventana, cuando el rodeo cambió de golpe (La Martina: de unos 2.450 a 3.070 ordeños por día) los días enteros de antes
    salían como incompletos."""
    por_dia = collections.Counter()
    for (dia, _, _), celda in celdas.items():
        por_dia[dia] += celda["ordenos"]
    return {dia for dia, ordenos in por_dia.items()
            if ordenos >= DIA_ENTERO * statistics.median(n for d, n in por_dia.items() if abs(d - dia) <= DIAS_CERCANOS)}


def _fecha_corta(iso: str) -> str:
    """«dom 29/11»: en los textos de la app el día va con su nombre."""
    fecha = datetime.date.fromisoformat(iso)
    return f"{('lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom')[fecha.weekday()]} {fecha:%d/%m}"


def _tiempos(res: dict, por_dia: dict, indices: list, enteros: set) -> None:
    """Suma al mapa los dos tiempos de cada unidad por día, que no restan puntos: cuánto duró en promedio un ordeño
    (segundos) y cuánto estuvo ordeñando en total (horas). La celda del promedio es `[valor, 0, ordeños con duración]` y
    la del total `[valor, 0, ordeños, sin duración]`.

    El total no pide un mínimo de ordeños (un día de poco uso es justo lo que se mira), y la unidad que no ordeñó en todo
    el día vale 0 (la que no ordeñó en todo el período queda en blanco: ya se avisa aparte; y si ese día a la mayoría le
    falta la duración, también: el 0 sería casi el único número y la media del tambo daría 0). Si el día de la SALA está a
    medias (`enteros`) no hay total para nadie: se vería como poco uso. A los ordeños sin duración se les cuenta el
    promedio de los demás de esa unidad en el día: sumando solo lo que hay, parecería que se usó menos (en La Martina,
    1 de cada 5 celdas pintadas lo estaba solo por eso). Con demasiados sin duración queda en blanco."""
    numeros = res["mapa"]["unidades"]
    promedio = [[None] * len(indices) for _ in numeros]
    total = [[None] * len(indices) for _ in numeros]
    en_uso = {u for dia in indices for u in por_dia[dia]}
    for columna, dia in enumerate(indices):
        con_total = sum(c["m"].get("duracion", [0])[0] >= COBERTURA_TOTAL * c["ordenos"] for c in por_dia[dia].values())
        hay_ceros = dia in enteros and 2 * con_total >= len(por_dia[dia])
        for fila, u in enumerate(numeros):
            celda = por_dia[dia].get(u)
            if not celda:
                if hay_ceros and u in en_uso:
                    total[fila][columna] = [0.0, 0, 0, 0]
                continue
            a = celda["m"].get("duracion")
            if not a:
                continue
            if celda["ordenos"] >= MIN_ORDENOS_DIA and a[0] >= MIN_DATOS_DIA:
                promedio[fila][columna] = [round(a[1] / a[0], 1), 0, a[0]]
            if dia in enteros and a[0] >= COBERTURA_TOTAL * celda["ordenos"]:
                ordenos = celda["ordenos"]
                total[fila][columna] = [round(a[1] / a[0] * ordenos / 3600, 3), 0, ordenos, ordenos - a[0]]
    a_medias = [f"el {_fecha_corta(res['dias'][columna])}" for columna, dia in enumerate(indices)
                if por_dia[dia] and dia not in enteros]
    if a_medias:
        varios = len(a_medias) > 1
        lista = f"{', '.join(a_medias[:-1])} y {a_medias[-1]}" if varios else a_medias[0]
        res["avisos"].append(f"{lista[0].upper()}{lista[1:]} {'están incompletos' if varios else 'está incompleto'} (la sala "
                             f"tiene menos del {DIA_ENTERO * 100:.0f} % de los ordeños de un día normal): "
                             f"{'no entran' if varios else 'no entra'} en el tiempo total de ordeño.")
    res["mapa"]["medidas"]["duracion"] = promedio
    if any(map(any, total)):
        res["mapa"]["medidas"]["tiempo_total"] = total
        res["medidas"]["tiempo_total"] = {"nombre": "Tiempo total de ordeño", "unidad": "h", "puntua": False,
                                          "por_dia": True,          # es del día entero: no va en el detalle por ordeño
                                          "tipica": None, "centro": None, "tolerancia": None}
