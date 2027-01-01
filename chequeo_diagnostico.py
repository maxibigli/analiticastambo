# -*- coding: utf-8 -*-
"""Diagnóstico de ordeño: qué pasa, dónde, qué tan seguro es y qué mirar primero. Cuentas puras, sin base ni Flask.

Junta lo que midió el VPR en unas pocas vacas con todos los ordeños de DelPro de las dos semanas anteriores (`chequeo_cruce`).

  * `_partes`: cuánto aportan la unidad, el turno y la vaca a cada problema, cada uno descontando a los otros dos. Sin eso, una
    unidad que recibe vacas difíciles o el turno de un rodeo difícil quedarían como culpables.
  * Algo «se aparta» si pasa al menos un cuarto más que en el resto (`APARTA`) y eso no se explica por el azar (`ERRORES`). Son
    cortes de esta pantalla, no límites técnicos.
  * Nunca dice «la causa es»: dice dónde conviene revisar. Las causas posibles están en `chequeo_causas`, con su fuente.

Diseño: docs/superpowers/specs/2026-12-31-diagnostico-de-ordeno-design.md"""
from __future__ import annotations

import collections
import datetime as dt
import statistics as st

APARTA = 0.25          # un cuarto más que lo general
ERRORES = 3.5          # ...y tantas veces su error: con 30 unidades y varias medidas, casi nunca sale de casualidad
VACAS_PESAN = 0.5      # la vaca pesa si entre vacas varía la mitad o más de lo general
MIN_GRUPO = 50         # ordeños para juzgar una unidad o un turno
MIN_HALLAZGOS = 3      # ordeños con el hallazgo del VPR para decir si DelPro lo ve
SALTO = 4.0            # cuánto más que el ruido diario tiene que moverse una unidad para decir desde qué día
LADO_MIN = 3           # días de cada lado de ese cambio
DURACION = 0.05        # la duración «no cambió» si se aparta menos que esto
MEJORA = 5             # puntos de mejora, por encima de las unidades sin tocar, para decir que sirvió

# (clave, título, medida de DelPro, cuándo el VPR lo encontró, cuándo un ordeño de DelPro lo tiene, es un % de ordeños)
PROBLEMAS = (
    ("bimodal", "La leche baja tarde (curva bimodal)", "bimodal", lambda a: a.get("bimodal") is not None and a["bimodal"] >= 30, True),
    ("sobreordeno", "Sobreordeño o mucho tiempo con flujo bajo", "bajo_arranque", lambda a: (a.get("sobreordeno") or 0) > 30, False),
    ("deslizamientos", "Deslizamientos y caídas de vacío", "deslizamientos", lambda a: (a.get("caidas") or 0) > 0, True),
    ("recolocaciones", "Unidades que se vuelven a colocar", "recolocaciones", lambda a: (a.get("colocaciones") or 0) > 1, True),
    ("patadas", "Patadas", "patadas", None, True),
    ("vacio_bajo", "Vacío bajo a flujo máximo", None, lambda a: a.get("vacio") is not None and a["vacio"] < 32, None),
    ("vacio_alto", "Vacío alto a flujo máximo", None, lambda a: a.get("vacio") is not None and a["vacio"] > 42, None),
    ("final_alto", "Vacío alto al final del ordeño", None, lambda a: a.get("final") is not None and a["final"] > 42, None),
    ("linea", "El vacío de la línea cae durante el ordeño", None, lambda a: a.get("linea_cae") is not None and a["linea_cae"] > 2, None),
    ("estimulo", "Estímulo fuera de 60 a 120 segundos", None, lambda a: a.get("estimulo") is not None and not 60 <= a["estimulo"] <= 120, None),
)
TITULOS = {p[0]: p[1] for p in PROBLEMAS}
# Lo que resta puntos en «Unidades» y el problema con cuyas causas se explica.
_DE_FACTOR = {"deslizamientos": "deslizamientos", "patadas": "patadas", "recolocaciones": "recolocaciones", "bajo_arranque": "sobreordeno",
              "flujo": "flujo_bajo", "leche": "leche", "bloqueos": "bloqueos", "conductividad": "conductividad", "manual": "manual", "forzada": "manual", "error_medidor": "error_medidor"}


# --------------------------------------------------------------------------- de quién es cada problema
def _partes(y: list, marcas: dict) -> tuple:
    """(valor general, {factor: {nivel: (cuánto se aparta del resto, ordeños, error)}}, {factor: cuánto varía de verdad entre niveles},
    {factor: lo que da el resto}).

    Alterna: el efecto de cada nivel es lo que queda después de sacar el general y lo de los otros factores."""
    con = [i for i, v in enumerate(y) if v is not None]
    if not con:
        return None, {k: {} for k in marcas}, dict.fromkeys(marcas, 0.0), dict.fromkeys(marcas, 0.0)
    general = sum(y[i] for i in con) / len(con)
    efecto = {k: {} for k in marcas}
    for _ in range(6):
        for k, m in marcas.items():
            otros = [(efecto[o], marcas[o]) for o in marcas if o != k]
            suma, n = collections.defaultdict(float), collections.Counter()
            for i in con:
                if m[i] is not None:
                    suma[m[i]] += y[i] - general - sum(e.get(x[i], 0.0) for e, x in otros)
                    n[m[i]] += 1
            efecto[k] = {g: s / n[g] for g, s in suma.items()}
    resto = [y[i] - general - sum(efecto[k].get(marcas[k][i], 0.0) for k in marcas) for i in con]
    libres = max(1, len(con) - sum(len(e) for e in efecto.values()))
    ruido = sum(r * r for r in resto) / libres
    salida, varia, resto_de = {}, {}, {}
    for k, m in marcas.items():
        n = collections.Counter(m[i] for i in con if m[i] is not None)
        # El medio de los niveles con ordeños suficientes, no el promedio: uno muy malo no corre la vara de los demás.
        buenos = [e for g, e in efecto[k].items() if n[g] >= MIN_GRUPO] or list(efecto[k].values()) or [0.0]
        medio = st.median(buenos)
        resto_de[k] = general + medio
        salida[k] = {g: (e - medio, n[g], (ruido / n[g]) ** 0.5) for g, e in efecto[k].items()}
        x = [(e, n[g]) for g, e in efecto[k].items() if n[g] >= 5]
        total = sum(c for _, c in x)
        media = sum(e * c for e, c in x) / total if total else 0.0
        varia[k] = max(0.0, sum(c * (e - media) ** 2 for e, c in x) / total - ruido * len(x) / total) ** 0.5 if total else 0.0
    return general, salida, varia, resto_de


def _aparte(niveles: dict, general: float) -> list:
    """Los niveles que se apartan para el lado malo, del peor al menos malo."""
    return sorted((g for g, (e, n, error) in niveles.items() if n >= MIN_GRUPO and general > 0 and e >= APARTA * general and e >= ERRORES * error),
                  key=lambda g: -niveles[g][0])


def _donde(y: list, marcas: dict, sector_de: dict, es_pct: bool, semanas: float) -> dict:
    """Dónde se junta un problema. `sector_de`: {unidad: sector}."""
    general, niveles, varia, resto = _partes(y, marcas)
    res = {"general": None if general is None else round(general, 1), "lugares": [], "vacas": None}
    if general is None:
        return res

    def casos(e, n):                 # ordeños de más por semana; en una medida que no es un sí/no, todos los de ese lugar
        return round((e / 100 if es_pct else 1) * n / semanas)

    def lugar(tipo, g, e, n):
        de = "unidad" if tipo == "sector" else tipo
        res["lugares"].append({"tipo": tipo, "cual": g, "valor": round(resto[de] + e, 1), "resto": round(resto[de], 1), "casos": casos(e, n)})
    malas = _aparte(niveles["unidad"], resto["unidad"])
    # Un sector entero: la mayoría de sus unidades se aparta. Ahí la pista es quien lo atiende o lo que comparte ese tramo.
    por_sector = collections.defaultdict(list)
    for u in niveles["unidad"]:
        if sector_de.get(u) is not None:
            por_sector[sector_de[u]].append(u)
    for s, us in sorted(por_sector.items()):
        suyas = [u for u in us if u in malas]
        if len(por_sector) > 1 and len(us) >= 3 and len(suyas) > len(us) * 0.6:
            n = sum(niveles["unidad"][u][1] for u in us)
            lugar("sector", s, sum(niveles["unidad"][u][0] * niveles["unidad"][u][1] for u in us) / n, n)
            malas = [u for u in malas if u not in suyas]
    for u in malas:
        lugar("unidad", u, *niveles["unidad"][u][:2])
    for t in _aparte(niveles["turno"], resto["turno"]):
        lugar("turno", t, *niveles["turno"][t][:2])
    if general > 0 and varia["vaca"] >= VACAS_PESAN * general:
        vacas = sorted(((e, n) for e, n, _ in niveles["vaca"].values() if n >= 5), reverse=True)
        if len(vacas) >= 20:
            peores, total = vacas[:max(1, len(vacas) // 10)], sum(max(0.0, general + e) * n for e, n in vacas)
            res["vacas"] = {"vacas": len(peores), "parte": round(100 * sum(max(0.0, general + e) * n for e, n in peores) / total) if total else 0}
    res["lugares"].sort(key=lambda x: -x["casos"])
    return res


# --------------------------------------------------------------------------- ¿DelPro lo ve?
def _lo_ve(encontro, medida, es_pct, mediciones: list, v: dict) -> dict:
    """En los mismos ordeños que midió el VPR: de los que tuvieron el hallazgo, en cuántos DelPro lo registra. En una medida que no
    es un sí/no, «lo registra» es dar más que el ordeño del medio de la sala."""
    usan = [m for m in mediciones if m["usa"]]
    suyos = [m for m in usan if encontro and encontro(m["a"])]
    res = {"midio": len(usan), "encontro": len(suyos), "buscados": 0, "vistos": 0, "que": "sin_medida" if medida is None else "no_alcanza"}
    if medida is None:
        return res
    if encontro is None:
        return {**res, "que": "solo_delpro"}
    corte = 50.0 if es_pct else st.median([x for x in v[medida] if x is not None] or [0.0])
    valores = [v[medida][m["i"]] for m in suyos if m["i"] is not None and v[medida][m["i"]] is not None]
    res["buscados"], res["vistos"] = len(valores), sum(1 for x in valores if x > corte)
    if len(valores) >= MIN_HALLAZGOS:
        parte = res["vistos"] / len(valores)
        res["que"] = "confirma" if parte >= 2 / 3 else "en_parte" if parte >= 1 / 3 else "no_se_ve"
    return res


def _representan(mediciones: list, v: dict, cual: list) -> list:
    """Dónde caen las vacas medidas entre todos los ordeños: 50 es el del medio."""
    res = []
    for k, titulo in (("kg", "leche"), ("flujo_pico", "flujo pico"), ("duracion", "duración")):
        todos = sorted(x for x, c in zip(v[k], cual) if c == "antes" and x is not None)
        suyos = [v[k][m["i"]] for m in mediciones if m["usa"] and m["i"] is not None and v[k][m["i"]] is not None]
        if len(suyos) >= 5 and len(todos) >= MIN_GRUPO:
            p = st.median(100 * sum(1 for x in todos if x < s) / len(todos) for s in suyos)
            res.append({"clave": k, "titulo": titulo, "percentil": round(p), "vacas": len(suyos), "parecidas": 25 <= p <= 75})
    return res


# --------------------------------------------------------------------------- las unidades
def _desde_cuando(agregado: dict, unidad: int, medida: str, primero: int, ultimo: int, sube: bool):
    """El día (número) en que la unidad empezó a apartarse, o None si no hay un cambio claro."""
    dias = {}
    for (d, u, _), celda in agregado["celdas"].items():
        m = celda["m"].get(medida)
        if u == unidad and primero <= d <= ultimo and m:
            x = dias.setdefault(d, [0, 0.0])
            x[0] += m[0]
            x[1] += m[1] - m[2]
    serie = [(d, s / n) for d, (n, s) in sorted(dias.items()) if n >= 10]
    mejor = None
    for k in range(LADO_MIN, len(serie) - LADO_MIN + 1):
        a, b = [x for _, x in serie[:k]], [x for _, x in serie[k:]]
        salto = (st.mean(b) - st.mean(a)) * (1 if sube else -1)
        ruido = ((st.pvariance(a) * len(a) + st.pvariance(b) * len(b)) / max(1, len(serie) - 2)) ** 0.5
        z = salto / max(ruido * (1 / len(a) + 1 / len(b)) ** 0.5, 1e-9)
        if salto > 0 and z >= SALTO and (mejor is None or z > mejor[0]):
            mejor = (z, serie[k][0])
    return mejor[1] if mejor else None


def _que_parece(x: dict) -> str | None:
    """Qué dice la combinación de medidas de una unidad. Cada caso está explicado en `chequeo_causas.PARECE`."""
    m, pierde = x["medidas"], {p["factor"]: p for p in x["perdidas"]}

    def relativo(k):
        a = m.get(k)
        return (a["obs"] - a["esp"]) / a["esp"] if a and a["esp"] else 0.0
    duracion, retiro = relativo("duracion"), relativo("flujo_retiro")
    golpes = any(k in pierde for k in ("deslizamientos", "patadas", "recolocaciones"))
    leche = pierde.get("leche")
    if leche and leche["medida"] == "sin_leche":
        return "sin_leche"
    if leche and leche["obs"] < leche["esp"]:
        if retiro >= APARTA and duracion <= 0:
            return "retira_antes"
        if abs(duracion) < DURACION and not golpes:
            return "mide_menos"
    if leche and leche["obs"] > leche["esp"] and abs(duracion) < DURACION:
        return "mide_mas"
    if "flujo" in pierde and duracion >= DURACION:
        return "ordena_lento"
    if set(pierde) == {"conductividad"}:
        return "sensor"
    if "deslizamientos" in pierde:
        return "resbala"
    return None


def _ordeno_siguiente(unidad: int, v: dict, marcas: dict, horas: list):
    """Cuánto más leche dan las vacas de esa unidad en su ordeño SIGUIENTE, en otra (puntos sobre lo previsto). Si la unidad deja leche
    en la ubre, aparece ahí; si dan lo normal, la que falta es la que el medidor no contó. None: no alcanza para saber."""
    de = collections.defaultdict(list)
    for i, (a, h) in enumerate(zip(marcas["vaca"], horas)):
        if a is not None and h is not None:
            de[a].append((h, i))
    despues, otras = [], []
    for suyos in de.values():
        suyos.sort()
        for (h1, i), (h2, j) in zip(suyos, suyos[1:]):
            x = v["leche"][j]
            if x is not None and marcas["unidad"][j] != unidad and h2 - h1 < dt.timedelta(hours=16):
                (despues if marcas["unidad"][i] == unidad else otras).append(x)
    if len(despues) < MIN_GRUPO or len(otras) < MIN_GRUPO:
        return None
    dif = st.mean(despues) - st.mean(otras)
    return {"dif": round(dif, 1), "ordenos": len(despues), "queda": dif >= 3 and dif >= ERRORES * st.pstdev(despues) / len(despues) ** 0.5}


def _unidades(por: dict, agregado: dict, desde: dt.date, rangos: dict, sala: str, v: dict, marcas: dict, horas: list) -> dict:
    from unidades import factores_de
    sentidos = {f["clave"]: f["sentidos"] for f in factores_de(sala)}
    res, ini, fin = {}, *((r - desde).days for r in rangos["antes"])
    for u, x in por["antes"].items():
        if x["puntaje"] is None or not x["perdidas"]:
            continue
        p = x["perdidas"][0]
        sentido = sentidos[p["factor"]][p["medida"]]
        sube = p["obs"] > p["esp"] if sentido == "ambos" else sentido == "sube"
        d = _desde_cuando(agregado, u, p["medida"], ini, fin, sube)
        parece = _que_parece(x)
        siguiente = _ordeno_siguiente(u, v, marcas, horas) if parece in ("mide_menos", "retira_antes") else None
        if parece == "mide_menos" and siguiente and siguiente["queda"]:
            parece = "deja_leche"
        res[u] = {"parece": parece, "siguiente": siguiente, "desde": (desde + dt.timedelta(days=d)).isoformat() if d is not None else None}
    return res


# --------------------------------------------------------------------------- qué hacer primero
_SEGURIDAD = {"confirma": 3, "en_parte": 2, "solo_delpro": 2, "sin_medida": 1, "no_alcanza": 1, "no_se_ve": 1}


def _trabajos(problemas: list, unidades: list, semanas: float) -> list:
    """Uno por unidad (con todo lo suyo junto) y uno por cada otro lugar o problema general. Primero lo más seguro, después lo que
    afecta a más ordeños."""
    res, de_unidad = [], collections.defaultdict(list)
    encontrados = collections.defaultdict(set)
    for p in problemas:
        for u in p["unidades_vpr"]:
            encontrados[u].add(p["clave"])
        for x in p["lugares"]:
            if x["tipo"] == "unidad":
                de_unidad[x["cual"]].append((p, x))
            else:
                res.append({"tipo": x["tipo"], "cual": x["cual"], "problemas": [p["clave"]], "valor": x["valor"], "resto": x["resto"],
                            "casos": x["casos"], "seguro": _SEGURIDAD[p["lo_ve"]["que"]]})
        if not p["lugares"] and p["lo_ve"]["encontro"] >= MIN_HALLAZGOS and p["lo_ve"]["que"] != "no_se_ve":
            vacas = bool(p["vacas"])
            res.append({"tipo": "vacas" if vacas else "sala", "cual": None, "problemas": [p["clave"]], "valor": p["general"], "resto": None,
                        "casos": None, "seguro": 2 if p["lo_ve"]["que"] == "sin_medida" and 2 * p["lo_ve"]["encontro"] >= p["lo_ve"]["midio"] else _SEGURIDAD[p["lo_ve"]["que"]]})
    for u in unidades:
        suyos = de_unidad.get(u["unidad"], [])
        pierde = [x for x in u["perdidas"] if x["puntos"] >= 5]
        if not suyos and not pierde:
            continue
        claves = list(dict.fromkeys([_DE_FACTOR.get(x["factor"], x["factor"]) for x in pierde] + [p["clave"] for p, _ in suyos]))
        casos = [x["casos"] for _, x in suyos] + [round((abs(x["obs"] - x["esp"]) / 100 if x["pct"] else 1) * u["ordenos"] / semanas) for x in pierde]
        res.append({"tipo": "unidad", "cual": u["unidad"], "problemas": claves, "valor": None, "resto": None, "casos": max(casos),
                    "seguro": 3 if encontrados[u["unidad"]] & set(claves) else 2})
    return sorted(res, key=lambda t: (-t["seguro"], -(t["casos"] or 0), str(t["cual"])))


# --------------------------------------------------------------------------- ¿sirvió?
def sirvio(trabajo: dict, analizar_periodo, hasta: dt.date, dias: int) -> dict | None:
    """Las unidades tocadas antes y después del trabajo contra las que no se tocaron, que es lo que descuenta lo que le pasó a toda la
    sala. `analizar_periodo(desde, hasta)` → {unidad: puntaje}."""
    dia = dt.date.fromisoformat(trabajo["fecha"])
    fin = min(dia + dt.timedelta(days=dias), hasta)
    antes, despues = (dia - dt.timedelta(days=dias), dia - dt.timedelta(days=1)), (dia + dt.timedelta(days=1), fin)
    res = {"antes": [d.isoformat() for d in antes], "despues": None, "unidades": [], "resto": None}
    if (fin - dia).days < 3:
        return res
    a, d = analizar_periodo(*antes), analizar_periodo(*despues)
    res["despues"] = [x.isoformat() for x in despues]
    cambio = {u: d[u] - a[u] for u in a if a[u] is not None and d.get(u) is not None}
    otras = [c for u, c in cambio.items() if u not in trabajo["unidades"]]
    res["resto"] = round(st.median(otras), 1) if otras else None
    for u in trabajo["unidades"]:
        c = cambio.get(u)
        neto = None if c is None else c - (res["resto"] or 0)
        res["unidades"].append({"unidad": u, "antes": a.get(u), "despues": d.get(u),
                                "que": "sin_dato" if neto is None else "mejoro" if neto >= MEJORA else "empeoro" if neto <= -MEJORA else "igual"})
    return res


# --------------------------------------------------------------------------- todo junto
def diagnosticar(v: dict, marcas: dict, cual: list, mediciones: list, sector_de: dict, por: dict, agregado, desde: dt.date, rangos: dict,
                 unidades: list, horas: list, sala: str = "convencional") -> dict:
    """`v`: valores por ordeño de `chequeo_cruce`. `marcas`: {"unidad", "turno", "vaca"} de cada ordeño. `mediciones`: todas las del
    VPR, [{n, usa, a, unidad, i}] con `i` = su ordeño en `v` (None: no se encontró)."""
    semanas = ((rangos["antes"][1] - rangos["antes"][0]).days + 1) / 7
    en = [k == "antes" for k in cual]
    solo = {k: [x if s else None for x, s in zip(m, en)] for k, m in marcas.items()}
    problemas = []
    for clave, titulo, medida, encontro, es_pct in PROBLEMAS:
        ve = _lo_ve(encontro, medida, es_pct, mediciones, v)
        donde = _donde([x if s else None for x, s in zip(v[medida], en)], solo, sector_de, es_pct, semanas) if medida else \
            {"general": None, "lugares": [], "vacas": None}
        suyas = [m for m in mediciones if m["usa"] and encontro and encontro(m["a"])]
        if suyas or donde["lugares"]:
            problemas.append({"clave": clave, "titulo": titulo, "lo_ve": ve, **donde,
                              "unidades_vpr": sorted({m["unidad"] for m in suyas if m["unidad"] is not None})})
    de_unidad = _unidades(por, agregado, desde, rangos, sala, v, solo, horas) if agregado else {}
    return {"problemas": problemas, "representan": _representan(mediciones, v, cual), "unidades": {str(u): x for u, x in de_unidad.items()},
            "trabajos": _trabajos(problemas, unidades, semanas)}
