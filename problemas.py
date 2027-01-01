"""Salud del rodeo › «Mapa de problemas»: las vacas en ordeñe con problemas de todas las pestañas, cruzadas. Solo lectura.

No lee la base: usa las filas de `caidas.sql` (una por vaca), las curvas de condición corporal de DelPro y las vacas
que marcan las cámaras de renguera. Cada problema usa el MISMO criterio que su pestaña.

PENDIENTE: diagnósticos y celo no entran (ver caidas.py).
"""
import itertools
import math

import caidas
import salud

DIAS, UMBRAL_CAIDA = 3, 15
DEL_VACIA = 150          # vacía más allá de esto: no es un número de DelPro, es el que se usa acá para señalarla
MIN_JUNTAS, VECES_JUNTAS, TOPE_JUNTOS = 5, 1.5, 6

PROBLEMAS = [("caida", "Caída de leche"), ("ordenos", "Perdió ordeños"), ("conductividad", "Conductividad alta"),
             ("rcs", "Células somáticas altas"), ("bcs_bajo", "Condición corporal baja"),
             ("bcs_alto", "Condición corporal alta"), ("renga", "Renguera"),
             ("vacia", f"Vacía con más de {DEL_VACIA} días")]


def _n(x) -> str:
    return f"{x:g}".replace(".", ",")


def _juntos(vacas, evaluadas, titulos) -> list:
    """Los problemas que aparecen en la misma vaca mucho más de lo que daría la casualidad."""
    cuantas = {k: sum(k in v["problemas"] for v in vacas) for k in titulos}
    salida = []
    for tam in (2, 3):
        for combo in itertools.combinations([k for k in titulos if cuantas[k]], tam):
            n = sum(all(k in v["problemas"] for k in combo) for v in vacas)
            if n < MIN_JUNTAS:
                continue
            esperadas = evaluadas * math.prod(cuantas[k] / evaluadas for k in combo)
            if n >= VECES_JUNTAS * esperadas:
                salida.append({"problemas": list(combo), "n": n, "esperadas": round(esperadas),
                               "veces": round(n / esperadas, 1)})
    salida.sort(key=lambda x: x["esperadas"] - x["n"])
    return salida[:TOPE_JUNTOS]


def analizar(columns, rows, filas_curva, rengas=None, tolerancia_bcs=None) -> dict:
    """`tolerancia_bcs`: la del tambo para el score (None = los límites de DelPro).
    `rengas`: números de vaca que las cámaras marcan; None = no hay lecturas de renguera en este tambo."""
    filas = [dict(zip(columns, r)) for r in rows]
    completos = caidas.dias_completos(filas)
    recientes, previos = completos[:DIAS], completos[DIAS:DIAS + caidas.DIAS_PREVIOS]
    filas = [f for f in filas if any(f[f"n{i}"] for i in recientes)]
    if not filas:
        return {"sin_datos": "No hay ordeños completos recientes para armar el mapa."}

    hay_comparacion = len(recientes) == DIAS and len(previos) >= caidas.MIN_PREVIOS
    cayeron = {}
    if hay_comparacion:
        cayeron = {v["rp"]: v for v in caidas.analizar(columns, rows, DIAS, UMBRAL_CAIDA).get("vacas", []) if v["cayo"]}

    con_score = [{"rp": f["rp"], "raza": f["raza_id"], "del": f["del"], "score": float(f["bcs"])}
                 for f in filas if f["bcs"] is not None]
    if con_score:
        salud.evaluar_bcs(con_score, filas_curva, tolerancia_bcs)
    fuera = {v["rp"]: v for v in con_score if v["fuera_de_rango"]}

    disponible = {
        "caida": hay_comparacion,
        "ordenos": hay_comparacion,
        "conductividad": any(f[f"c{i}"] for f in filas for i in recientes),
        "rcs": any(f["scc"] is not None for f in filas),
        "bcs_bajo": bool(con_score),
        "bcs_alto": bool(con_score),
        "renga": rengas is not None,
        "vacia": any(f["del"] is not None for f in filas),
    }

    vacas = []
    for f in filas:
        rp, detalle = f["rp"], {}
        if rp in cayeron:
            c = cayeron[rp]
            detalle["caida"] = f"cayó {c['caida']:.0f} % ({_n(c['antes'])} → {_n(c['ahora'])} kg)"
        if hay_comparacion:
            prom = lambda dias: sum(f[f"n{i}"] or 0 for i in dias) / len(dias)
            if prom(previos) - prom(recientes) >= 0.3:
                detalle["ordenos"] = f"{_n(round(prom(recientes), 1))} ordeños por día (antes {_n(round(prom(previos), 1))})"
        cond = max((f[f"c{i}"] or 0 for i in recientes), default=0)
        if cond > salud.COND_ALTA:
            detalle["conductividad"] = f"conductividad {cond:g}"
        if f["scc"] is not None and f["scc"] > salud.UMBRAL_RCS_BASE:
            antes = f["scc_ant"]
            detalle["rcs"] = f"{f['scc']:g} mil células" + (
                f", y {antes:g} en el control anterior" if antes is not None and antes > salud.UMBRAL_RCS_BASE else "")
        if rp in fuera:
            s = fuera[rp]
            limite = f"mínimo {_n(round(s['banda_inf'], 2))}" if s["desvio"] == "abajo" else f"máximo {_n(round(s['banda_sup'], 2))}"
            detalle["bcs_bajo" if s["desvio"] == "abajo" else "bcs_alto"] = (
                f"score {_n(round(s['score'], 2))} ({limite}, objetivo {_n(round(s['objetivo'], 2))})")
        if rengas is not None and rp in rengas:
            detalle["renga"] = "marcada por la cámara"
        if f["reproductivo"] == "Vacía" and f["del"] is not None and f["del"] > DEL_VACIA:
            detalle["vacia"] = f"vacía con {f['del']} días en leche"
        if detalle:
            vacas.append({"rp": rp, "rodeo": f["rodeo"] or "Sin dato", "del": f["del"],
                          "problemas": [k for k, _ in PROBLEMAS if k in detalle], "detalle": detalle,
                          "_caida": cayeron.get(rp, {}).get("caida", 0)})

    vacas.sort(key=lambda v: (-len(v["problemas"]), -v["_caida"], v["rp"]))
    for v in vacas:
        del v["_caida"]
    return {
        "resumen": {"evaluadas": len(filas), "con_problema": len(vacas),
                    "con_varios": sum(len(v["problemas"]) > 1 for v in vacas)},
        "problemas": [{"clave": k, "titulo": t, "disponible": bool(disponible[k]),
                       "n": sum(k in v["problemas"] for v in vacas)} for k, t in PROBLEMAS],
        "juntos": _juntos(vacas, len(filas), [k for k, _ in PROBLEMAS]),
        "vacas": vacas,
    }
