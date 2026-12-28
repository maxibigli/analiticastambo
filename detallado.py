# -*- coding: utf-8 -*-
"""«Rutina de ordeño › Análisis detallado»: los valores del «Gráfico de rendimiento del ordeño» de DelPro, vuelta por vuelta
(rotativa) o mangada por mangada (convencional), y lo habitual de ese ordeño en los días anteriores. Puro: no lee la base.

No califica nada: son los valores medidos. Lo que la sala no registra queda en None («sin dato»), nunca en 0.

SIN COMPROBAR CONTRA DELPRO (28/12/2026): `carga` e `inactividad` son la definición de acá, por el nombre que les da DelPro;
`anulados` se toma de `BlockOverride`; y los eventos son la SUMA de los contadores, no los ordeños que los tuvieron.
Diseño: docs/superpowers/specs/2026-12-28-analisis-detallado-ordeno-design.md"""
import datetime
import statistics

import rutina
from salas import convencional

DIAS_COMPARACION = 7
MIN_DIAS_HABITUAL = 3              # con menos días, un «habitual» sería el de un día cualquiera
MAX_DIF_INICIO_S = 3 * 3600        # el ordeño comparado empezó a lo sumo así de lejos de la misma hora
MAX_COLOCACION_S = 15 * 60         # una colocación más larga es un registro roto: no entra al promedio

# (clave, nombre, grupo). El orden es el de DelPro.
_MEDIDAS = (
    ("carga", "Carga", "tiempos", "De la primera a la última vaca identificada."),
    ("arranques", "Primer a último arranque", "tiempos", "Del arranque del primer ordeño al arranque del último."),
    ("ordeno", "Ordeño completo", "tiempos", "Del arranque del primer ordeño al fin del último."),
    ("inactividad", "Inactividad", "tiempos", "Suma de las pausas largas entre dos vacas que entran (más de 3 veces lo normal de ese "
                                              "ordeño y al menos 20 segundos)."),
    ("colocacion", "De la identificación a colocar", "tiempos", "Promedio por vaca. En la sala por mangadas, hasta que arranca la leche."),
    ("duracion", "Duración del ordeño", "tiempos", "Promedio por vaca."),
    ("flujo", "Flujo promedio", "flujo", "Promedio por vaca, en kg/min."),
    ("recolocaciones", "Recolocaciones", "eventos", ""),
    ("control_manual", "Control manual", "eventos", "Ordeños."),
    ("retirada_manual", "Retirada manual", "eventos", "Ordeños."),
    ("anulados", "Anular", "eventos", "Ordeños con un bloqueo anulado."),
    ("deslizamientos", "Deslizamientos", "eventos", ""),
    ("bloqueos", "Bloqueos", "eventos", ""),
    ("patadas", "Patadas", "eventos", ""),
    ("alarma_sangre", "Alarma por sangre", "eventos", "Ordeños."),
    ("alarma_conductividad", "Alarma por conductividad", "eventos", "Ordeños."),
    ("segunda_vuelta", "Segunda vuelta", "eventos", "Vacas."),
    ("id_manual", "ID. manual", "eventos", "Vacas."),
)
CLAVES = [m[0] for m in _MEDIDAS]
EVENTOS = [m[0] for m in _MEDIDAS if m[2] == "eventos"]
# Lo que tiene que traer `sql_detallado` de cada sala.
COLUMNAS = ["puesto", "rp", "grupo", "hora_id", "hora_creacion", "hora_pezonera", "hora_leche", "hora_fin", "flujo", "rotacion",
            "sesion_parlor", "turno", "lado", "bloque"] + EVENTOS


def medidas() -> list:
    return [{"clave": c, "nombre": n, "grupo": g, "que": q} for c, n, g, q in _MEDIDAS]


def _visitas(columns, rows) -> list:
    idx, salida = {c: i for i, c in enumerate(columns)}, []
    for r in rows:
        v = {c: r[idx[c]] for c in COLUMNAS}
        for c in ("hora_id", "hora_creacion", "hora_pezonera", "hora_leche", "hora_fin"):
            v[c] = rutina._parse(v[c])
        v["id_real"] = v["hora_id"]
        v["hora_id"] = v["hora_id"] or v["hora_creacion"]     # sin lectura de collar: igual es un ordeño (ver `rutina.sql_rendimiento`)
        if v["hora_id"] is None:
            continue
        v["hora_coloc"] = v["hora_leche"]                     # como la llaman `rutina` y `salas.convencional`
        if v["hora_fin"] and v["hora_leche"] and v["hora_fin"] <= v["hora_leche"]:
            v["hora_fin"] = None
        salida.append(v)
    return sorted(salida, key=lambda v: v["hora_id"])


def _por_vuelta(visitas: list) -> list:
    vueltas: dict = {}
    for v in visitas:
        if v["rotacion"] is not None:
            vueltas.setdefault(v["rotacion"], []).append(v)
    return [(None, vs) for vs in vueltas.values()]


def _por_mangada(visitas: list) -> list:
    """`[(lado, visitas)]`: una mangada es cada vez que un lado se llena, con la cuenta de `convencional._rotaciones_tandas`.
    La vaca sin hora de fin va a la mangada que estaba puesta cuando arrancó."""
    salida = []
    for lado in sorted({v["lado"] for v in visitas if v["lado"] is not None}):
        del_lado = [v for v in visitas if v["lado"] == lado and v["hora_leche"]]
        tramos: list = []
        for ini, fin in convencional._tramos_ocupados(del_lado):
            if tramos and (ini - tramos[-1][1]).total_seconds() < rutina.UMBRAL_HUECO_MIN_S:
                tramos[-1][1] = fin
            else:
                tramos.append([ini, fin])
        if tramos:
            mangadas = [[] for _ in tramos]
            for v in del_lado:
                n = max((i for i, t in enumerate(tramos) if t[0] <= v["hora_leche"]), default=0)
                mangadas[n].append(v)
        else:                                                  # ningún fin conocido: la tanda que graba la máquina
            por_tanda: dict = {}
            for v in del_lado:
                por_tanda.setdefault(v["bloque"], []).append(v)
            mangadas = list(por_tanda.values())
        salida += [(lado, vs) for vs in mangadas if vs]
    return salida


def _minutos(a, b):
    return round((b - a).total_seconds() / 60, 2) if a and b else None


def _promedio(valores, decimales=2):
    valores = [v for v in valores if v is not None]
    return round(statistics.fmean(valores), decimales) if valores else None


def _pausas(visitas: list) -> list:
    return [((b["hora_id"] - a["hora_id"]).total_seconds(), b) for a, b in zip(visitas, visitas[1:])]


def _rodeo(visitas: list, nombres: dict):
    votos: dict = {}
    for v in visitas:
        g = v["turno"] if v["turno"] is not None else v["grupo"]
        if g is not None and v["rp"]:
            votos[g] = votos.get(g, 0) + 1
    return rutina._grupo_txt(max(votos, key=votos.get), nombres) if votos else None


def _lote(numero: int, lado, visitas: list, inactividad, nombres: dict) -> dict:
    ids = [v["id_real"] for v in visitas if v["id_real"]]
    arranques = [v["hora_leche"] for v in visitas if v["hora_leche"]]
    fines = [v["hora_fin"] for v in visitas if v["hora_fin"]]
    colocaciones = [(v["hora_pezonera"] - v["id_real"]).total_seconds() for v in visitas if v["hora_pezonera"] and v["id_real"]]
    valores = {
        "carga": _minutos(min(ids), max(ids)) if ids else None,
        "arranques": _minutos(min(arranques), max(arranques)) if arranques else None,
        "ordeno": _minutos(min(arranques), max(fines)) if arranques and fines else None,
        "inactividad": inactividad,
        "colocacion": _promedio([c / 60 for c in colocaciones if 0 <= c <= MAX_COLOCACION_S]),
        "duracion": _promedio([_minutos(v["hora_leche"], v["hora_fin"]) for v in visitas]),
        "flujo": _promedio([v["flujo"] for v in visitas if v["flujo"]]),
    }
    for e in EVENTOS:
        medidos = [v[e] for v in visitas if v[e] is not None]
        valores[e] = int(sum(medidos)) if medidos else None
    vacas = [{"rp": v["rp"] or None, "puesto": v["puesto"], "hora": v["hora_id"].isoformat(),
              "eventos": {e: int(v[e]) for e in EVENTOS if v[e]}} for v in visitas if any(v[e] for e in EVENTOS)]
    return {"numero": numero, "lado": lado, "inicio": visitas[0]["hora_id"].isoformat(), "rodeo": _rodeo(visitas, nombres),
            "vacas": len(visitas), "sin_identificar": sum(1 for v in visitas if not v["rp"]), "valores": valores, "con_eventos": vacas}


def _sesion(visitas: list, sala: str, nombres: dict) -> dict:
    grupos = _por_mangada(visitas) if sala == "convencional" else _por_vuelta(visitas)
    grupos.sort(key=lambda g: statistics.median(v["hora_id"].timestamp() for v in g[1]))
    # En la rotativa las vacas entran de corrido: una pausa entre dos vueltas es de la que empieza. En una sala de mangadas esa
    # espera es la del otro lado ordeñando, así que solo cuentan las de adentro.
    if sala == "convencional":
        pausas = [p for _, vs in grupos for p in _pausas(vs)]
    else:
        pausas = _pausas(visitas)
    umbral = max(statistics.median(s for s, _ in pausas) * rutina.FACTOR_HUECO, rutina.UMBRAL_HUECO_MIN_S) if pausas else 0
    largas: dict = {}
    for segundos, v in pausas:
        if segundos > umbral:
            largas[id(v)] = segundos
    lotes = [_lote(i, lado, vs, round(sum(largas.get(id(v), 0) for v in vs) / 60, 2), nombres)
             for i, (lado, vs) in enumerate(grupos, 1)]
    arranques = [v["hora_leche"] for v in visitas if v["hora_leche"]]
    en_lotes = sum(len(vs) for _, vs in grupos)
    return {"inicio": (min(arranques) if arranques else visitas[0]["hora_id"]).isoformat(),
            "fin": max(v["hora_fin"] or v["hora_id"] for v in visitas).isoformat(),
            "vacas": len(visitas), "sin_lote": len(visitas) - en_lotes,
            "pct_con_fin": round(100 * sum(1 for v in visitas if v["hora_fin"]) / len(visitas)), "lotes": lotes}


def analizar_dia(columns, rows, fecha: str, sala: str, max_sesiones=None, nombres=None, corte: int = 0) -> list:
    """Los ordeños de `fecha`, con los mismos cortes que las otras pantallas de Rutina."""
    dia = datetime.date.fromisoformat(fecha)
    bloques = [b for b in rutina._separar_sesiones(_visitas(columns, rows)) if b and rutina._dia_de_bloque(b, corte) == dia]
    if max_sesiones:
        bloques = rutina._fusionar_hasta(bloques, max_sesiones)
    bloques.sort(key=lambda b: b[0]["hora_id"])
    sesiones = [_sesion(b, sala, nombres or {}) for b in bloques]
    for n, s in enumerate(sesiones, 1):
        s["numero"] = n
    return sesiones


def _la_misma(sesion: dict, fecha: str, otras: list, otra_fecha: str):
    """El ordeño de otro día que empezó a la hora más parecida, o None."""
    corrido = datetime.date.fromisoformat(fecha) - datetime.date.fromisoformat(otra_fecha)
    inicio = datetime.datetime.fromisoformat(sesion["inicio"])

    def distancia(s):
        return abs((datetime.datetime.fromisoformat(s["inicio"]) + corrido - inicio).total_seconds())

    cerca = min(otras, key=distancia, default=None)
    return cerca if cerca and distancia(cerca) <= MAX_DIF_INICIO_S else None


def comparar(sesion: dict, fecha: str, dias: dict) -> dict:
    """Lo habitual de cada vuelta: el promedio de la misma vuelta de ese ordeño en `dias` (`{fecha: sesiones}`)."""
    usados, parecidas = [], []
    for otra in sorted(dias):
        s = _la_misma(sesion, fecha, dias[otra], otra)
        if s:
            usados.append(otra)
            parecidas.append(s["lotes"])
    habitual = []
    for n in range(len(sesion["lotes"])):
        fila = {}
        for c in CLAVES:
            valores = [ls[n]["valores"][c] for ls in parecidas if n < len(ls) and ls[n]["valores"][c] is not None]
            fila[c] = _promedio(valores) if len(valores) >= MIN_DIAS_HABITUAL else None
        habitual.append(fila)
    return {"dias": usados, "lotes": habitual}
