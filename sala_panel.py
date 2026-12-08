# -*- coding: utf-8 -*-
"""El panel en vivo de una sala convencional (espina de pescado): cómo va el turno que se está ordeñando.

Puro: recibe filas (las de `sala_convencional.sql_sala_turno` y las marcas de manejo de las vacas) y devuelve lo que
muestran la pantalla de la sala y la tablet. No consulta nada.

Las cuentas son las de «Rutina»: los turnos se parten igual (`rutina._separar_sesiones` y `rutina._fusionar_hasta`, por
día), una vaca lerda es la que tardó más de `rutina.UMBRAL_LERDA` veces lo normal del turno, y el puntaje y los
hallazgos salen de `rutina.analizar_dia` (ver `resumen_rutina`). El motivo de cada unidad se escribe como en la pestaña
«Unidades» (`templates/_unidades.html`).
"""
import datetime
import re
import statistics

import rutina
from salas.convencional import FIN_VALIDO_MIN

DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MAX_LISTA = 12             # vacas que entran en cada lista de la pantalla; la cuenta es la de todas
MIN_LERDAS = 10            # con menos ordeños terminados no hay «lo normal del turno» contra qué comparar
MIN_RITMO_MIN = 20         # antes, el segundo lado no dio la vuelta y las vacas por hora salen infladas
MARGEN_ANTERIOR_H = 4      # el turno comparable es el que empezó a esa hora (±4 h) un día antes
MARGEN_SESION_H = 2        # para encontrar en «Rutina» la sesión que es este turno
MAX_UNIDADES = 10


def texto_fecha(valor):
    """«mié 09/12» de una fecha (o de su texto «2026-12-09…»). Siempre con día y fecha, nunca «hoy» ni «ayer»."""
    if not valor:
        return None
    d = valor if isinstance(valor, datetime.date) else datetime.date.fromisoformat(str(valor)[:10])
    return f"{DIAS[d.weekday()]} {d:%d/%m}"


def texto_fecha_hora(t):
    return f"{texto_fecha(t)} a las {t:%H:%M}"


def _numero(v):
    return None if v is None else float(v)


def visitas(columns, rows) -> list:
    """Un diccionario por ordeño, en orden. Sin número de vaca (o con 0, el «comodín») es un ordeño sin identificar.

    El fin es `fin_real` (la hora de retiro de verdad) si la consulta lo trae; `hora_fin` queda para «Rutina»."""
    idx = {c: i for i, c in enumerate(columns)}
    fin = idx.get("fin_real", idx.get("hora_fin"))
    salida = []
    for r in rows:
        hora_id = rutina._parse(r[idx["hora_id"]])
        if hora_id is None:
            continue
        rp = r[idx["rp"]] or 0
        salida.append({
            "hora_id": hora_id, "hora_coloc": rutina._parse(r[idx["hora_coloc"]]) or hora_id,
            "hora_fin": rutina._parse(r[fin]), "lado": r[idx["lado"]], "puesto": r[idx["puesto"]],
            "rp": rp, "animal": r[idx["animal"]], "grupo": r[idx["grupo"]] if rp else None,
            "kg": _numero(r[idx["kg"]]), "esperada_kg": _numero(r[idx["esperada_kg"]]),
        })
    salida.sort(key=lambda v: v["hora_id"])
    return salida


def turnos(vs: list, max_sesiones) -> list:
    """Parte los ordeños en turnos igual que «Rutina»: por huecos y, si un día da más turnos que los ordeños que hace el
    tambo, uniendo los más cercanos."""
    bloques = rutina._separar_sesiones(vs)
    if not max_sesiones:
        return bloques
    por_dia = {}
    for bloque in bloques:
        por_dia.setdefault(rutina._dia_de_bloque(bloque), []).append(bloque)
    return [b for dia in sorted(por_dia) for b in rutina._fusionar_hasta(por_dia[dia], max_sesiones)]


def _inicio(bloque):
    return min(v["hora_coloc"] for v in bloque)


def _termino(v):
    return v["hora_fin"] or v["hora_coloc"]


def _vacas(bloque) -> int:
    """Vacas distintas identificadas, más cada ordeño sin identificar (no se sabe de quién es)."""
    return len({v["animal"] for v in bloque if v["rp"]}) + sum(1 for v in bloque if not v["rp"])


def _avance(bloque) -> dict:
    inicio, fin = _inicio(bloque), max(_termino(v) for v in bloque)
    minutos = (fin - inicio).total_seconds() / 60
    con_esperada = [v for v in bloque if v["rp"] and v["kg"] is not None and (v["esperada_kg"] or 0) > 0]
    esperado = sum(v["esperada_kg"] for v in con_esperada)
    return {
        "inicio": inicio.isoformat(), "fin": fin.isoformat(), "texto": texto_fecha_hora(inicio),
        "dia": rutina._dia_de_bloque(bloque).isoformat(), "ordenos": len(bloque), "vacas": _vacas(bloque),
        "kg": round(sum(v["kg"] or 0 for v in bloque), 1),
        "pct_esperado": round(100 * sum(v["kg"] for v in con_esperada) / esperado) if esperado else None,
        "duracion_min": int(minutos),
        "vacas_por_hora": round(len(bloque) / (minutos / 60)) if minutos >= MIN_RITMO_MIN else None,
    }


def anterior_comparable(bloques: list):
    """El turno que empezó a la misma hora (±`MARGEN_ANTERIOR_H`) el día antes que el último; None si no hay."""
    if len(bloques) < 2:
        return None
    objetivo = _inicio(bloques[-1]) - datetime.timedelta(days=1)
    margen = datetime.timedelta(hours=MARGEN_ANTERIOR_H)
    cerca = [b for b in bloques[:-1] if abs(_inicio(b) - objetivo) <= margen]
    return min(cerca, key=lambda b: abs(_inicio(b) - objetivo), default=None)


def _comparacion(actual, anterior):
    if not anterior:
        return None
    lleva = max(_termino(v) for v in actual) - _inicio(actual)
    inicio = _inicio(anterior)
    base = _avance(anterior)
    return {**{k: base[k] for k in ("texto", "vacas", "kg", "duracion_min", "vacas_por_hora")},
            "a_esta_altura": _vacas([v for v in anterior if _termino(v) - inicio <= lleva])}


def _rodeo(grupo, nombres):
    if grupo is None:
        return None
    return (nombres or {}).get(grupo) or "Rodeo sin nombre"


def _orden_natural(texto: str) -> list:
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", texto)]


def _por_rodeo(actual, anterior, nombres) -> list:
    def contar(bloque):
        vacas = {}
        for v in bloque or []:
            if v["rp"] and v["grupo"] is not None:
                vacas.setdefault(v["grupo"], set()).add(v["animal"])
        return {grupo: len(animales) for grupo, animales in vacas.items()}

    hechas, antes = contar(actual), contar(anterior)
    salida = [{"grupo": g, "nombre": _rodeo(g, nombres), "hechas": hechas.get(g, 0),
               "anterior": antes.get(g, 0) if anterior else None} for g in set(hechas) | set(antes)]
    return sorted(salida, key=lambda r: _orden_natural(r["nombre"]))


def _sin_identificar(bloque) -> dict:
    lista = sorted((v for v in bloque if not v["rp"]), key=lambda v: v["hora_coloc"], reverse=True)
    lados = {}
    for v in lista:
        lados[str(v["lado"])] = lados.get(str(v["lado"]), 0) + 1
    return {"cantidad": len(lista), "pct": round(100 * len(lista) / len(bloque), 1), "lados": dict(sorted(lados.items())),
            "lista": [{"hora": f"{v['hora_coloc']:%H:%M}", "lado": v["lado"], "puesto": v["puesto"], "kg": v["kg"]}
                      for v in lista[:MAX_LISTA]]}


def _lerdas(bloque, nombres) -> dict:
    con_fin = [(v, (v["hora_fin"] - v["hora_coloc"]).total_seconds()) for v in bloque
               if v["hora_fin"] and v["hora_fin"] > v["hora_coloc"]]
    sin_dato = {"mediana_seg": None, "umbral_seg": None, "cantidad": None, "lista": []}
    if len(con_fin) < MIN_LERDAS:
        return {**sin_dato, "motivo": "Todavía hay pocos ordeños terminados en este turno para saber qué es lo normal."}
    cobertura = len(con_fin) / len(bloque)
    if cobertura < FIN_VALIDO_MIN:
        return {**sin_dato, "motivo": f"Solo el {round(100 * cobertura)} % de los ordeños de este turno tiene hora de "
                                      "retiro real: no alcanza para saber cuáles se alargaron."}
    mediana = statistics.median(segundos for _, segundos in con_fin)
    umbral = mediana * rutina.UMBRAL_LERDA
    lerdas = sorted(((v, s) for v, s in con_fin if s > umbral), key=lambda par: -par[1])
    return {"motivo": None, "mediana_seg": round(mediana), "umbral_seg": round(umbral), "cantidad": len(lerdas),
            "lista": [{"rp": v["rp"], "lado": v["lado"], "puesto": v["puesto"], "seg": round(s),
                       "veces": round(s / mediana, 1), "kg": v["kg"], "hora": f"{v['hora_coloc']:%H:%M}",
                       "rodeo": _rodeo(v["grupo"], nombres)} for v, s in lerdas[:MAX_LISTA]]}


def _restricciones(columns, rows, actual, todas, grupos_ordene, nombres) -> dict:
    """Las vacas con una marca de manejo: no ordeñar, leche aparte, tratar y liberar. Solo las de los rodeos de ordeñe o
    las que pasaron por la sala (las secas y los otros tambos de la base no van). `paso` dice dónde está si ya entró en
    este turno."""
    idx = {c: i for i, c in enumerate(columns)}
    en_sala = {v["animal"] for v in todas if v["rp"]}
    paso = {v["animal"]: v for v in actual if v["rp"]}          # en orden: queda la última vez que pasó
    ordene = set(grupos_ordene or [])
    salida = {"no_ordenar": [], "descartar": [], "tratar": [], "liberar": []}
    for fila in rows:
        m = {c: fila[i] for c, i in idx.items()}
        if m["animal"] not in en_sala and m["grupo"] not in ordene:
            continue
        v = paso.get(m["animal"])
        base = {"rp": m["rp"], "rodeo": _rodeo(m["grupo"], nombres),
                "motivo": " | ".join(t for t in (m["aviso_diag"], m["aviso_trat"]) if t) or None,
                "paso": {"lado": v["lado"], "puesto": v["puesto"], "hora": f"{v['hora_coloc']:%H:%M}"} if v else None,
                "_cuando": v["hora_coloc"] if v else None}
        if m["no_ordenar"]:
            salida["no_ordenar"].append({**base, "hasta": texto_fecha(m["no_ordenar_hasta"])})
        if m["descartar"] or m["retiro_activo"]:
            fechas = (m["descartar_hasta"], m["aviso_fin_retiro"] if m["retiro_activo"] else None)
            hasta = max((str(f)[:10] for f in fechas if f), default=None)
            salida["descartar"].append({**base, "hasta": texto_fecha(hasta)})
        if m["aviso_accion"] == "Tratar":
            salida["tratar"].append(dict(base))
        elif m["aviso_accion"] == "Liberar":
            salida["liberar"].append(dict(base))

    def primero_las_que_acaban_de_pasar(x):
        cuando = x.pop("_cuando")
        return (0, -cuando.timestamp(), x["rp"] or 0) if cuando else (1, 0, x["rp"] or 0)

    return {clave: sorted(lista, key=primero_las_que_acaban_de_pasar) for clave, lista in salida.items()}


def analizar(columns, rows, *, max_sesiones=None, nombres=None, marcas=None, grupos_ordene=None) -> dict:
    """El turno que se está ordeñando (el último de `rows`) contra el comparable del día antes. `marcas`: {"columns",
    "rows"} de `sala_convencional.sql_sala_marcas`; sin ellas no hay sección de restricciones."""
    vs = visitas(columns, rows)
    if not vs:
        return {"turno": None}
    bloques = turnos(vs, max_sesiones)
    actual, anterior = bloques[-1], anterior_comparable(bloques)
    salida = {"turno": _avance(actual), "anterior": _comparacion(actual, anterior),
              "rodeos": _por_rodeo(actual, anterior, nombres), "sin_identificar": _sin_identificar(actual),
              "lerdas": _lerdas(actual, nombres)}
    if marcas is not None:
        salida["restricciones"] = _restricciones(marcas["columns"], marcas["rows"], actual, vs, grupos_ordene, nombres)
    return salida


def _num(v, decimales: int) -> str:
    """Como `toLocaleString('es-AR')`: coma decimal, punto de miles y sin ceros de más."""
    texto = f"{v:,.{decimales}f}"
    if "." in texto:
        texto = texto.rstrip("0").rstrip(".")
    return texto.translate(str.maketrans(",.", ".,"))


def _valor(medida: str, v, medidas: dict) -> str:
    if v is None:
        return "—"
    unidad = (medidas.get(medida) or {}).get("unidad", "")
    if unidad == "%":
        return f"{_num(v, 1 if abs(v) < 10 else 0)} %"
    if unidad == "kg/min":
        return f"{_num(v, 2)} kg/min"
    if unidad == "kg":
        return f"{_num(v, 1)} kg"
    if unidad == "s":
        if medida == "duracion":
            segundos = round(v)
            return f"{segundos // 60}:{segundos % 60:02d}"
        return f"{_num(v, 0 if v >= 10 else 1)} s"
    return _num(v, 1)


def _lugar(donde) -> str:
    """En la espina, una unidad atiende dos puestos: dónde se ve la falla."""
    if not donde:
        return ""
    if donde == "ambos":
        return "en los dos puestos"
    if donde == "opuestos":
        return "un puesto para arriba y el otro para abajo"
    if donde == "repartido":
        return "repartido entre los dos"
    return f"{'puestos' if len(donde) > 1 else 'solo el puesto'} {' y '.join(str(p) for p in donde)}"


def _motivo(unidad: dict, perdida: dict, factores: dict, medidas: dict) -> str:
    factor = factores[perdida["factor"]]
    medida = perdida["medida"]
    que = f"{medidas[medida]['nombre'].lower()} " if len(factor["medidas"]) > 1 and medida != "leche" else ""
    previsto = " de lo previsto" if medida == "leche" else ""
    texto = (f"{factor['nombre']} −{perdida['puntos']} · {que}{_valor(medida, perdida['obs'], medidas)}{previsto}"
             f" (se esperaba {_valor(medida, perdida['esp'], medidas)})")
    lugar = _lugar((unidad.get("donde") or {}).get(perdida["factor"]))
    return f"{texto} · {lugar}" if lugar else texto


def _perdida(unidad: dict, perdida: dict, medidas: dict) -> dict:
    """Lo mismo que dice `_motivo`, por partes, para dibujarlo en barras."""
    medida = perdida["medida"]
    return {"medida": medida, "nombre": medidas[medida]["nombre"], "puntos": perdida["puntos"],
            "obs": perdida["obs"], "esp": perdida["esp"], "obs_texto": _valor(medida, perdida["obs"], medidas),
            "esp_texto": _valor(medida, perdida["esp"], medidas),
            "lugar": _lugar((unidad.get("donde") or {}).get(perdida["factor"]))}


def unidades_a_mirar(analisis: dict, maximo: int = MAX_UNIDADES) -> dict:
    """Las unidades que perdieron puntos (lo que devuelve `unidades.analizar`, peores primero), con el porqué y los
    puestos de la sala a marcar. `perdidas` es todo lo que restó (para dibujarlo); `motivos`, lo principal escrito."""
    factores = {f["clave"]: f for f in analisis.get("factores") or []}
    medidas = analisis.get("medidas") or {}
    con_falla = [u for u in analisis.get("unidades") or [] if u.get("puntaje") is not None and u["puntaje"] < 100]
    lista = []
    for u in con_falla[:maximo]:
        marcar = set()
        for perdida in u["perdidas"]:
            donde = (u.get("donde") or {}).get(perdida["factor"])
            marcar.update(donde if isinstance(donde, list) else u["puestos"])
        lista.append({"unidad": u["unidad"], "puestos": u["puestos"], "marcar": sorted(marcar), "puntaje": u["puntaje"],
                      "motivos": [_motivo(u, p, factores, medidas) for p in u["perdidas"][:2]],
                      "perdidas": [_perdida(u, p, medidas) for p in u["perdidas"]]})
    return {"lista": lista, "otras": len(con_falla) - len(lista), "problema": analisis.get("problema_sala")}


def resumen_rutina(analisis: dict, inicio: datetime.datetime):
    """De `rutina.analizar_dia` del día del turno, la sesión que es este turno: su puntaje, lo que puntúa y los primeros
    hallazgos (las sin identificar tienen su propia tarjeta). None si ninguna sesión es el turno."""
    sesiones = (analisis or {}).get("sesiones") or []
    if not sesiones:
        return None

    def distancia(sesion):
        return abs(rutina._parse(sesion["inicio"]) - inicio)

    sesion = min(sesiones, key=distancia)
    if distancia(sesion) > datetime.timedelta(hours=MARGEN_SESION_H):
        return None
    return {
        "score": sesion.get("score"),
        "detalle": [{k: d[k] for k in ("clave", "label", "valor", "info")} for d in sesion.get("detalle") or []
                    if d.get("peso") and d.get("valor") is not None],
        "hallazgos": [h["texto"] for h in sesion.get("hallazgos") or [] if h.get("tipo") != "sin_duenio"][:4],
    }
