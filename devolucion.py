"""«Devolución semanal» de la rutina de ordeño: el cálculo, sin base de datos ni Flask.

Diseño: docs/superpowers/specs/2026-12-05-devolucion-semanal-design.md
Plan:   docs/superpowers/plans/2026-12-05-devolucion-semanal.md

Entra lo que devuelve `salas.de(tambo).sql_devolucion` (las columnas de COLUMNAS, las mismas en las dos salas) y sale lo
que dibuja la pantalla. NO usa el corte de sesiones de `rutina.py`: aquel alimenta el score del día y no se toca.
"""
import datetime
import math
import statistics
from collections import Counter

import rutina

CORTE_TURNO_S = 90 * 60           # ordeños separados por más de esto son tramos distintos
TURNO_LARGO_S = 9 * 3600          # un ordeño solo no dura tanto (medido: hasta 7 h; dos pegados, 12 h o más)
PAUSA_ENTRE_ORDENOS_S = 45 * 60   # un tramo más largo que eso se parte por su pausa más larga, si es de al menos esto
UNION_MISMO_TURNO_S = 3 * 3600    # un ordeño cortado: dos tramos a menos de esto…
TURNO_ENTERO = 1.3                # …que juntos no pasan de estas veces un tramo normal
FRANJA_MIN = 150                  # minutos de más o de menos alrededor de la hora en que suele arrancar un turno
A_SU_HORA_MIN = 60                # un tramo que arranca a menos de esto de la hora de otro turno es ese turno
ID_VIEJA_S = 3600                 # una identificación anotada antes de esto no es la de este ordeño
CORTE_BRETE_S = 600               # más de 10 minutos entre dos entradas: dos bretes

# Las columnas de la consulta, en las dos salas. La que una sala no tiene viene en NULL.
COLUMNAS = ("hora", "hora_id", "hora_pezonera", "hora_leche", "hora_fin", "puesto", "lado", "tanda", "vuelta",
            "sesion_maquina", "numero", "comodin", "recolocaciones", "deslizamientos", "patadas", "forzada")


def _fecha(v):
    if v is None or isinstance(v, datetime.datetime):
        return v
    return datetime.datetime.fromisoformat(v)


def _entero(v):
    return None if v is None else int(v)


def _seg(a, b):
    return None if a is None or b is None else (b - a).total_seconds()


def preparar(columns: list, rows: list) -> list:
    """Cada fila de la consulta como un ordeño. `entrada` es la hora de identificación (si no se identificó, la de la
    fila). `fin` solo vale si es posterior a la leche; `roto` marca una pezonera registrada antes de que la vaca entre.
    Una identificación de mucho antes de ordeñarse (`id_vieja`) no se toma: la vaca entra cuando le ponen la pezonera."""
    indice = {c: i for i, c in enumerate(columns)}
    visitas = []
    for fila in rows:
        d = {c: fila[indice[c]] if c in indice else None for c in COLUMNAS}
        pezonera, leche, fin = _fecha(d["hora_pezonera"]), _fecha(d["hora_leche"]), _fecha(d["hora_fin"])
        hora_id, puesta = _fecha(d["hora_id"]), pezonera or leche
        vieja = hora_id is not None and puesta is not None and _seg(hora_id, puesta) > ID_VIEJA_S
        if vieja:
            hora_id, entrada = None, puesta
        else:
            entrada = hora_id or _fecha(d["hora"])
        if entrada is None:
            continue
        if fin is not None and (leche is None or fin <= leche):
            fin = None
        visitas.append({
            "entrada": entrada, "hora_id": hora_id, "id_vieja": vieja, "pezonera": pezonera, "leche": leche, "fin": fin,
            "puesto": _entero(d["puesto"]), "lado": _entero(d["lado"]), "tanda": _entero(d["tanda"]),
            "vuelta": _entero(d["vuelta"]), "sesion_maquina": _entero(d["sesion_maquina"]),
            "numero": _entero(d["numero"]), "comodin": bool(d["comodin"]),
            "recoloc": _entero(d["recolocaciones"]) or 0, "desliz": _entero(d["deslizamientos"]) or 0,
            "patada": _entero(d["patadas"]) or 0, "forzada": bool(d["forzada"]),
            "roto": pezonera is not None and pezonera < entrada,
        })
    return visitas


# ---------------------------------------------------------------- turnos

def _minutos(momento) -> int:
    return momento.hour * 60 + momento.minute


def _hhmm(texto: str) -> int:
    h, m = texto.split(":")
    return int(h) * 60 + int(m)


def _distancia(a: int, b: int) -> int:
    """Minutos entre dos horas del día, por el camino más corto."""
    d = abs(a - b) % 1440
    return min(d, 1440 - d)


def _mediana_del_dia(minutos: list) -> int:
    """Mediana de horas del día que no se rompe al cruzar la medianoche."""
    angulos = [2 * math.pi * m / 1440 for m in minutos]
    centro = math.atan2(sum(map(math.sin, angulos)), sum(map(math.cos, angulos))) * 1440 / (2 * math.pi)
    return round(statistics.median(centro + ((m - centro + 720) % 1440 - 720) for m in minutos)) % 1440


def horas_habituales(turnos: list) -> dict:
    """{número de turno: minutos desde la medianoche a los que suele arrancar}."""
    inicios = {}
    for t in turnos:
        inicios.setdefault(t["numero"], []).append(_minutos(t["inicio"]))
    return {numero: _mediana_del_dia(m) for numero, m in inicios.items()}


def _cortar_por_hueco(visitas: list) -> list:
    bloques = []
    for v in visitas:
        if not bloques or (v["entrada"] - bloques[-1][-1]["entrada"]).total_seconds() > CORTE_TURNO_S:
            bloques.append([])
        bloques[-1].append(v)
    return bloques


def _partir_largos(bloques: list) -> list:
    """Un tramo que dura más que cualquier ordeño son dos o tres con poca pausa entre medio: se parte por su pausa más
    larga y cada parte se vuelve a mirar."""
    res, pendientes = [], list(bloques)
    while pendientes:
        b = pendientes.pop(0)
        if _seg(b[0]["entrada"], b[-1]["entrada"]) > TURNO_LARGO_S:
            corte = max(range(1, len(b)), key=lambda i: _seg(b[i - 1]["entrada"], b[i]["entrada"]))
            if _seg(b[corte - 1]["entrada"], b[corte]["entrada"]) >= PAUSA_ENTRE_ORDENOS_S:
                pendientes[:0] = [b[:corte], b[corte:]]
                continue
        res.append(b)
    return res


def _separar_pegados(bloques: list) -> list:
    """Dos turnos que quedaron pegados (sin una pausa que los separe) se separan por el número de ordeño de DelPro. Solo
    si el bloque es mucho más grande que lo normal Y los dos números tienen vacas de sobra: unas pocas con otro número
    (el contador que cambia sobre el final) no parten nada."""
    if not bloques:
        return []
    normal = statistics.median(len(b) for b in bloques)
    res = []
    for bloque in bloques:
        numeros = Counter(v["numero"] for v in bloque if v["numero"] is not None)
        grandes = [n for n, cantidad in numeros.items() if cantidad >= 0.3 * normal]
        if len(bloque) <= 1.5 * normal or len(grandes) < 2:
            res.append(bloque)
            continue
        partes = {n: [v for v in bloque if v["numero"] == n] for n in grandes}
        for v in bloque:
            if v["numero"] not in partes:
                cerca = min(partes, key=lambda n: min(abs((v["entrada"] - x["entrada"]).total_seconds())
                                                      for x in partes[n]))
                partes[cerca].append(v)
        res.extend(sorted(p, key=lambda v: v["entrada"]) for p in partes.values())
    return res


def _por_sesion_de_maquina(visitas: list) -> list:
    """Rotativa: la sesión la declara la máquina. La visita que no la trae va al turno que estaba pasando a esa hora."""
    por_sesion, sin_sesion = {}, []
    for v in visitas:
        if v["sesion_maquina"] is None:
            sin_sesion.append(v)
        else:
            por_sesion.setdefault(v["sesion_maquina"], []).append(v)
    bloques = list(por_sesion.values())
    tramos = [(min(x["entrada"] for x in b), max(x["entrada"] for x in b)) for b in bloques]
    resto = []
    for v in sin_sesion:
        lejos = [max((ini - v["entrada"]).total_seconds(), (v["entrada"] - fin).total_seconds(), 0)
                 for ini, fin in tramos]
        if lejos and min(lejos) <= CORTE_TURNO_S:
            bloques[lejos.index(min(lejos))].append(v)
        else:
            resto.append(v)
    bloques += _cortar_por_hueco(resto)
    return [sorted(b, key=lambda v: v["entrada"]) for b in bloques]


def _dia(inicio, arranque: int, habitual: int) -> datetime.date:
    """Día de tambo. Con una hora de arranque configurada, lo anterior cuenta para el día anterior. Con 00:00, el turno
    que suele arrancar junto a la medianoche y esta vez arrancó antes de las 12 de la noche cuenta para el siguiente."""
    fecha = inicio.date()
    if arranque:
        return fecha - datetime.timedelta(days=1) if _minutos(inicio) < arranque else fecha
    if inicio.hour >= 22 and _distancia(habitual, 0) <= 60:
        return fecha + datetime.timedelta(days=1)
    return fecha


def _normal(tramos: list) -> float:
    """Ordeños de un tramo normal (la mediana)."""
    return statistics.median(len(t["visitas"]) for t in tramos)


def _juntar(turno: dict, otro: dict) -> None:
    turno["visitas"] = sorted(turno["visitas"] + otro["visitas"], key=lambda v: v["entrada"])
    turno["piezas"] = turno["piezas"] + otro["piezas"]
    turno["inicio"] = min(turno["inicio"], otro["inicio"])


def _arranca_otro_turno(antes: dict, despues: dict, centros: list) -> bool:
    """El segundo tramo empieza a la hora de otro turno: es ese turno, no la cola del anterior."""
    if not centros:
        return False

    def cual(t):
        return min(range(len(centros)), key=lambda i: _distancia(_minutos(t["inicio"]), centros[i]))

    n = cual(despues)
    return n != cual(antes) and _distancia(_minutos(despues["inicio"]), centros[n]) <= A_SU_HORA_MIN


def _juntar_cortados(tramos: list, centros: list = ()) -> list:
    """Un ordeño cortado (una pausa larga, o dos sesiones de la máquina): dos tramos seguidos a menos de 3 horas que
    juntos no pasan de un tramo normal ni duran más que un ordeño. Con las horas de los turnos (`centros`), además, el
    segundo no puede estar arrancando a la hora de otro."""
    if not tramos:
        return []
    tope = TURNO_ENTERO * _normal(tramos)
    res = [dict(tramos[0])]
    for t in tramos[1:]:
        antes = res[-1]
        if (_seg(antes["visitas"][-1]["entrada"], t["inicio"]) <= UNION_MISMO_TURNO_S
                and len(antes["visitas"]) + len(t["visitas"]) <= tope
                and _seg(antes["inicio"], t["visitas"][-1]["entrada"]) <= TURNO_LARGO_S
                and not _arranca_otro_turno(antes, t, centros)):
            _juntar(antes, t)
        else:
            res.append(dict(t))
    return res


def _tramos(visitas: list, sala: str) -> list:
    """Los ordeños de corrido, todavía sin juntar ni numerar: {inicio, visitas, piezas}. `piezas` son las partes de un
    turno que quedó cortado: las pausas entre una y otra no son tiempo de ordeño. Un tramo sin nada de leche no es
    nada."""
    visitas = sorted(visitas, key=lambda v: v["entrada"])
    if sala == "rotativa":
        bloques = _por_sesion_de_maquina(visitas)
    else:
        bloques = _separar_pegados(_partir_largos(_cortar_por_hueco(visitas)))
    bloques = sorted((b for b in bloques if any(v["leche"] for v in b)), key=lambda b: b[0]["entrada"])
    return [{"inicio": b[0]["entrada"], "visitas": b, "piezas": [b]} for b in bloques]


def franjas(tramos: list, dia_arranca: str = "00:00") -> list:
    """Las horas (minutos desde la medianoche) a las que suele arrancar cada turno, en el orden del día de ordeño: la
    primera es la del turno 1. El número de ordeño de DelPro no sirve para esto: es un contador que con el tiempo se
    corre. Cuentan los tramos de medio turno normal para arriba, y una hora es de un turno si arrancan cerca al menos 1
    de cada 4 días (así un día atrasado no agrega una fila)."""
    if not tramos:
        return []
    arranque = _hhmm(dia_arranca)
    mitad = _normal(tramos) / 2
    inicios = sorted({t["inicio"] for t in tramos if len(t["visitas"]) >= mitad})
    dias = len({(i - datetime.timedelta(minutes=arranque)).date() for i in inicios})
    minimo = max(1, round(0.25 * dias))
    sueltos, centros = [_minutos(i) for i in inicios], []
    while sueltos:
        centro = max(sueltos, key=lambda m: sum(_distancia(m, x) <= FRANJA_MIN for x in sueltos))
        cerca = [x for x in sueltos if _distancia(centro, x) <= FRANJA_MIN]
        if centros and len(cerca) < minimo:
            break
        centros.append(_mediana_del_dia(cerca))
        sueltos = [x for x in sueltos if _distancia(centro, x) > FRANJA_MIN]
    return sorted(centros, key=lambda c: (c - arranque if arranque else c + 120) % 1440)


def _unir_repetidos(tramos: list, centros: list) -> list:
    """Dos tramos con el mismo día y número. Si juntos no pasan de un tramo normal son uno solo; si no, son dos ordeños y
    el que sobra (el más chico) toma el número libre de ese día cuya hora le quede más cerca. Sin ninguno libre se junta:
    nunca se inventa una fila."""
    tope = TURNO_ENTERO * _normal(tramos)
    grupos = {}
    for t in sorted(tramos, key=lambda t: (-len(t["visitas"]), t["inicio"])):
        grupos.setdefault((t["fecha"], t["numero"]), []).append(t)
    res, sobran = [], []
    for grupo in grupos.values():
        enteros = []
        for t in grupo:
            donde = next((x for x in enteros if len(x["visitas"]) + len(t["visitas"]) <= tope), None)
            if donde:
                _juntar(donde, t)
            else:
                enteros.append(t)
        res.append(enteros[0])
        sobran += [(enteros[0], t) for t in enteros[1:]]
    usados = {(t["fecha"], t["numero"]) for t in res}
    for principal, t in sobran:
        libres = [n for n in range(1, len(centros) + 1) if (t["fecha"], n) not in usados]
        if not libres:
            _juntar(principal, t)
            continue
        t["numero"] = min(libres, key=lambda n: _distancia(_minutos(t["inicio"]), centros[n - 1]))
        usados.add((t["fecha"], t["numero"]))
        res.append(t)
    return res


def _numerar(tramos: list, centros: list, dia_arranca: str) -> list:
    """Junta los cortados y a cada turno le pone el número (el de la hora habitual más cercana a la que arrancó) y su día
    de tambo."""
    if not tramos:
        return []
    arranque = _hhmm(dia_arranca)
    tramos = _juntar_cortados(tramos, centros)
    for t in tramos:
        t["numero"] = min(range(1, len(centros) + 1), key=lambda n: _distancia(_minutos(t["inicio"]), centros[n - 1]))
        t["fecha"] = _dia(t["inicio"], arranque, centros[t["numero"] - 1])
    res = _unir_repetidos(tramos, centros)
    for t in res:
        t["id"] = f"{t['fecha'].isoformat()}|{t['numero']}"
    return sorted(res, key=lambda t: t["inicio"])


def _dos_semanas(visitas: list, de_antes: list, sala: str, dia_arranca: str):
    """Los turnos de cada una, numerados con las mismas horas (salen de las dos juntas): así el mismo número es el mismo
    turno en las dos."""
    propios, previos = _tramos(visitas, sala), _tramos(de_antes, sala)
    centros = franjas(_juntar_cortados(propios) + _juntar_cortados(previos), dia_arranca)
    return _numerar(propios, centros, dia_arranca), _numerar(previos, centros, dia_arranca)


def turnos(visitas: list, sala: str, dia_arranca: str = "00:00", referencia: list = ()) -> list:
    """Los turnos de ordeño, ordenados por inicio: {id "AAAA-MM-DD|N", fecha, numero, inicio, visitas, piezas}. El número
    sale de la hora en que arrancan (ver `franjas`); `referencia` son ordeños de otras fechas que ayudan a fijar esas
    horas (la semana anterior)."""
    return _dos_semanas(visitas, referencia, sala, dia_arranca)[0]


# ---------------------------------------------------------------- bretes (espina) y vueltas (rotativa)

def minimo_completo(por_lado: int) -> int:
    """Vacas que hacen falta para que un brete cuente en los promedios de fases: 8 de cada 10 puestos del lado."""
    return (8 * por_lado + 9) // 10


def minimo_medible(por_lado: int) -> int:
    """Vacas que hacen falta para contar un brete como rápido o lento: 2 de cada 3 puestos del lado."""
    return (2 * por_lado + 2) // 3


def maximo_suelto(por_lado: int) -> int:
    """Hasta cuántas vacas son sueltas y no un brete: una de cada 10 puestos."""
    return max(1, por_lado // 10)


def _grupos_de_brete(visitas: list) -> list:
    """Vacas del mismo lado y número de tanda, partidas si entre dos entradas pasan más de 10 minutos."""
    por_clave = {}
    for v in sorted(visitas, key=lambda v: v["entrada"]):
        por_clave.setdefault((v["lado"], v["tanda"]), []).append(v)
    grupos = []
    for (lado, _), del_grupo in por_clave.items():
        parte = [del_grupo[0]]
        for v in del_grupo[1:]:
            if _seg(parte[-1]["entrada"], v["entrada"]) > CORTE_BRETE_S:
                grupos.append({"lado": lado, "visitas": parte})
                parte = []
            parte.append(v)
        grupos.append({"lado": lado, "visitas": parte})
    for g in grupos:
        con_id = [v["hora_id"] for v in g["visitas"] if v["hora_id"]]
        g["entrada"] = min(con_id or [v["entrada"] for v in g["visitas"]])
        g["sueltas"] = []
    return sorted(grupos, key=lambda g: g["entrada"])


def _sumar_sueltas(grupos: list, por_lado: int) -> list:
    """Unas pocas vacas con otra tanda no son un brete: se suman al del mismo lado que había empezado a entrar antes de
    que se les pusiera la pezonera. Sin esto cortan la duración y la salida del brete de al lado."""
    chico = maximo_suelto(por_lado)
    enteros = [g for g in grupos if len(g["visitas"]) > chico]
    res = list(enteros)
    for g in grupos:
        if len(g["visitas"]) > chico:
            continue
        del_lado = [x for x in enteros if x["lado"] == g["lado"]]
        if not del_lado:
            res.append(g)
            continue
        for v in g["visitas"]:
            momento = v["pezonera"] or v["entrada"]
            antes = [x for x in del_lado if x["entrada"] <= momento]
            (antes[-1] if antes else del_lado[0])["sueltas"].append(v)
    return sorted(res, key=lambda g: g["entrada"])


def bretes(visitas_turno: list, por_lado: int) -> list:
    """Los bretes de un turno en espina, por hora de entrada, con las fases de cada uno en segundos (None si no se puede
    medir). `siguiente` es la entrada del brete que vino después en el mismo lado."""
    grupos = _sumar_sueltas(_grupos_de_brete([v for v in visitas_turno if v["lado"] is not None]), por_lado)
    res = []
    for k, g in enumerate(grupos):
        vacas, entrada = g["visitas"], g["entrada"]
        con_id = [v["hora_id"] for v in vacas if v["hora_id"]]
        sanas = [v for v in vacas if not v["roto"]] or vacas
        puestas = [v["pezonera"] for v in sanas if v["pezonera"]]
        primera, ultima = (min(puestas), max(puestas)) if puestas else (None, None)
        siguiente = next((x["entrada"] for x in grupos[k + 1:] if x["lado"] == g["lado"]), None)
        # Un retiro posterior a la entrada del brete siguiente del mismo lado es imposible.
        retiros = [v["fin"] for v in sanas if v["fin"] and (siguiente is None or v["fin"] <= siguiente)]
        retiro = max(retiros) if retiros else None
        salida, completo = _seg(retiro, siguiente), _seg(entrada, siguiente)
        registro = (len(vacas) >= minimo_completo(por_lado) and salida is not None
                    and all(v["hora_id"] and v["fin"] and not v["comodin"] and not v["roto"] for v in vacas))
        res.append({
            "n": k + 1, "hora": entrada, "lado": g["lado"], "vacas": len(vacas) + len(g["sueltas"]),
            "ingreso_s": _seg(entrada, max(con_id)) if con_id else None,
            "primera_s": _seg(entrada, primera), "colocacion_s": _seg(primera, ultima),
            "ordene_s": _seg(primera, retiro), "salida_s": salida, "retiro_s": _seg(entrada, retiro),
            "completo_s": completo, "registro_completo": registro,
            "medible": completo is not None and len(vacas) >= minimo_medible(por_lado),
            "sin_identificar": sum(1 for v in vacas + g["sueltas"] if v["comodin"]),
            "visitas": vacas, "sueltas": g["sueltas"], "siguiente": siguiente,
        })
    return res


def vueltas(visitas_turno: list) -> list:
    """Las vueltas de la plataforma en un turno: hora de arranque, ordeños y duración hasta el arranque de la siguiente
    (la última queda sin duración). Mismo criterio que Rendimiento Sala."""
    por_vuelta = {}
    for v in visitas_turno:
        if v["vuelta"] is not None:
            por_vuelta.setdefault(v["vuelta"], []).append(v)
    if not por_vuelta:
        return []
    duraciones = rutina._duraciones_de_vuelta(
        [{"rotacion": n, "hora_coloc": v["leche"], "hora_id": v["entrada"], "hora_fin": v["fin"]}
         for n, del_n in por_vuelta.items() for v in del_n])
    res = sorted(({"n": n, "hora": min(v["leche"] or v["entrada"] for v in del_n),
                   "ordenos": sum(1 for v in del_n if v["leche"]), "duracion_s": duraciones[n]}
                  for n, del_n in por_vuelta.items()), key=lambda x: x["hora"])
    res[-1]["duracion_s"] = None
    return res


def _vueltas_del_turno(turno: dict) -> list:
    """Cada parte por su lado: la última vuelta antes de una pausa no dura lo que duró la pausa."""
    return sorted((x for pieza in turno["piezas"] for x in vueltas(pieza)), key=lambda x: x["hora"])


def _bretes_del_turno(turno: dict, por_lado: int) -> list:
    """Cada parte por su lado, por lo mismo que las vueltas, numerados de corrido."""
    res = sorted((b for pieza in turno["piezas"] for b in bretes(pieza, por_lado)), key=lambda b: b["hora"])
    for n, b in enumerate(res, 1):
        b["n"] = n
    return res


# ---------------------------------------------------------------- operarios y un brete vaca por vaca

def sectores(por_lado: int, cantidad: int) -> list:
    """Los puestos de cada lado repartidos en `cantidad` sectores parejos (los primeros llevan uno más)."""
    if cantidad <= 0 or por_lado <= 0:
        return []
    cantidad = min(cantidad, por_lado)
    base, resto = divmod(por_lado, cantidad)
    res, desde = [], 1
    for i in range(cantidad):
        largo = base + (1 if i < resto else 0)
        res.append((desde, desde + largo - 1))
        desde += largo
    return res


def _puesto_del_lado(puesto: int, por_lado: int) -> int:
    """El lado 2 sigue la numeración del 1 (31 a 60): acá se vuelve al puesto dentro de su lado."""
    return (puesto - 1) % por_lado + 1


def _sector_de(puesto: int, por_lado: int, rangos: list):
    en_el_lado = _puesto_del_lado(puesto, por_lado)
    return next((i for i, (a, z) in enumerate(rangos, 1) if a <= en_el_lado <= z), None)


def tramos_de_sector(rango: tuple, por_lado: int, lados: int) -> list:
    """Los números de puesto de un sector en cada lado: el operario del 1 al 10 atiende también del 31 al 40."""
    a, z = rango
    return [[a + k * por_lado, z + k * por_lado] for k in range(lados)]


def _lados_con_puestos(visitas: list, por_lado: int) -> int:
    """Cuántos lados muestran los números de puesto: en espina el lado 2 sigue la numeración del 1."""
    return 2 if any((v["puesto"] or 0) > por_lado for v in visitas) else 1


def _texto_puestos(tramos: list) -> str:
    return " y ".join(f"{a}–{z}" for a, z in tramos)


def _redondo(x):
    return None if x is None else round(x, 1)


def _iso(momento):
    return None if momento is None else momento.isoformat(timespec="seconds")


_FASES_DE_UN_BRETE = ("ingreso_s", "primera_s", "colocacion_s", "ordene_s", "salida_s", "retiro_s", "completo_s")


def _resumen_brete(b: dict) -> dict:
    return {"n": b["n"], "lado": b["lado"], "hora": _iso(b["hora"]), "vacas": b["vacas"],
            "registro_completo": b["registro_completo"], "medible": b["medible"],
            "sin_identificar": b["sin_identificar"],
            **{k: _redondo(b[k]) for k in _FASES_DE_UN_BRETE}}


def _vacas_texto(cantidad: int) -> str:
    return f"{cantidad} vaca" if cantidad == 1 else f"{cantidad} vacas"


def _motivos_registro(b: dict, por_lado: int) -> list:
    """Por qué un brete no tiene registro completo y queda afuera de los promedios de fases (vacío si lo tiene): una frase
    por causa, con cuántas vacas toca. Son las mismas condiciones de `bretes`."""
    if b["registro_completo"]:
        return []
    vacas = b["visitas"]
    motivos = []
    minimo = minimo_completo(por_lado)
    if len(vacas) < minimo:
        motivos.append(f"tiene {_vacas_texto(len(vacas))}{' (sin contar las sueltas)' if b['sueltas'] else ''} "
                       f"y hacen falta al menos {minimo}")
    for cuantas, que in ((sum(1 for v in vacas if v["comodin"]), "sin identificar"),
                         (sum(1 for v in vacas if not v["comodin"] and not v["hora_id"]), "sin hora de identificación"),
                         (sum(1 for v in vacas if not v["fin"]), "sin hora de retiro"),
                         (sum(1 for v in vacas if v["roto"]), "con la pezonera anotada antes de entrar")):
        if cuantas:
            motivos.append(f"{_vacas_texto(cuantas)} {que}")
    if b["salida_s"] is None:
        if b["siguiente"] is None:
            motivos.append("es el último brete de su lado y no hay otro después para medir la salida")
        elif any(v["fin"] for v in vacas):
            motivos.append("los retiros quedaron anotados cuando ya había entrado el brete siguiente")
    return motivos


def _primer_puesto_de_cada_lado(visitas: list, por_lado: int) -> dict:
    """{lado: primer puesto de ese lado}: los `por_lado` puestos siguientes son los del lado. Se parte del más bajo que se
    usó en el turno, llevado al comienzo de su bloque: así vale con el lado 2 siguiendo la numeración del 1 (31 a 60) y
    con el que empieza otra vez en 1, y un puesto sin usar todo el turno no lo corre."""
    if por_lado <= 0:
        return {}
    menores = {}
    for v in visitas:
        if v["lado"] is not None and v["puesto"]:
            menores[v["lado"]] = min(menores.get(v["lado"], v["puesto"]), v["puesto"])
    return {lado: (p - 1) // por_lado * por_lado + 1 for lado, p in menores.items()}


def _huecos_del_brete(b: dict, por_lado: int, primeros: dict) -> list:
    """Los puestos del lado del brete en los que no hay ningún ordeño anotado: vacíos, o sin registro. Nada si no se sabe
    en qué puesto estuvo cada vaca."""
    desde = primeros.get(b["lado"])
    if desde is None:
        return []
    ocupados = {v["puesto"] for v in b["visitas"] + b["sueltas"] if v["puesto"]}
    return [p for p in range(desde, desde + por_lado) if p not in ocupados]


def detalle_turno(turno: dict, por_lado: int, cantidad_sectores: int) -> list:
    """Cada brete del turno con sus vacas: a los cuántos segundos de la primera entrada entra, le ponen la pezonera y se
    retira cada una. El puesto es el número que tiene en la sala (el lado 2 va del 31 al 60 con 30 por lado).

    La que DelPro no reconoció (`sin_id`) se ve aparte: si ni siquiera se leyó el collar (`sin_lectura`) no hay hora de
    entrada, y no se inventa una (la fila trae la de la pezonera). Además, los puestos del lado sin ningún ordeño
    (`huecos`) y por qué el brete queda afuera de los promedios de fases (`motivos`)."""
    rangos = sectores(por_lado, cantidad_sectores)
    primeros = _primer_puesto_de_cada_lado(turno["visitas"], por_lado)
    res = []
    for b in _bretes_del_turno(turno, por_lado):
        filas = []
        for v, suelta in [(v, False) for v in b["visitas"]] + [(v, True) for v in b["sueltas"]]:
            posible = v["fin"] and (b["siguiente"] is None or v["fin"] <= b["siguiente"])
            sin_lectura = v["comodin"] and v["hora_id"] is None
            entra = _redondo(_seg(b["hora"], v["entrada"]))
            filas.append(((suelta, entra, v["puesto"] or 0), {
                "puesto": v["puesto"] or None,
                "sector": _sector_de(v["puesto"], por_lado, rangos) if v["puesto"] else None,
                "entra_s": None if sin_lectura else entra,
                "pezonera_s": _redondo(_seg(b["hora"], v["pezonera"])),
                "retiro_s": _redondo(_seg(b["hora"], v["fin"])) if posible else None,
                "sin_id": v["comodin"], "sin_lectura": sin_lectura, "id_vieja": v["id_vieja"],
                "suelta": suelta,
            }))
        vacas = [vaca for _, vaca in sorted(filas, key=lambda f: f[0])]
        res.append({**_resumen_brete(b), "vacas": vacas, "huecos": _huecos_del_brete(b, por_lado, primeros),
                    "motivos": _motivos_registro(b, por_lado)})
    return res


def _operarios(turnos_semana: list, cfg: dict, por_lado: int, rangos: list, tramos: list) -> list:
    """Por turno y sector, en los turnos sin imprevisto. Los tiempos salen de los bretes con registro completo. Las vacas
    sin identificar, en cambio, se cuentan en TODOS los bretes: una vaca que no se identifica saca a su brete de los
    tiempos, y si solo se contaran los completos, el operario que más las tiene sería al que menos se le verían. Las
    vacas de un sector son de quien figure en ese turno (o en el reemplazo de ese día). `tramos`: los puestos de cada
    sector en la sala."""
    filas = {}
    for t in turnos_semana:
        if t["imprevisto"]:
            continue
        nombres = (cfg.get("turnos", {}).get(str(t["numero"])) or {}).get("sectores") or []
        for b in t["bretes"]:
            ultima_del_brete = max((v["pezonera"] for v in b["visitas"] if v["pezonera"]), default=None)
            del_sector, con_pezonera = {}, {}
            for v in b["visitas"] + b["sueltas"]:
                if v["puesto"]:
                    del_sector.setdefault(_sector_de(v["puesto"], por_lado, rangos), []).append(v)
            for v in b["visitas"]:
                if v["puesto"] and v["pezonera"]:
                    con_pezonera.setdefault(_sector_de(v["puesto"], por_lado, rangos), []).append(v)
            for i, (a, z) in enumerate(rangos, 1):
                en_el_sector = del_sector.get(i, [])
                if 2 * len(en_el_sector) < z - a + 1:
                    continue
                reemplazo = cfg.get("reemplazos", {}).get(f"{t['fecha'].isoformat()}|{t['numero']}|{i}")
                persona = reemplazo or (nombres[i - 1] if i <= len(nombres) else "")
                fila = filas.setdefault((t["numero"], i, persona), {
                    "reemplazo": bool(reemplazo), "fechas": set(), "arranca": [], "coloca": [], "termina": [],
                    "ultimo": [], "vacas": [], "bretes_total": 0, "ordenos": 0, "sin_id": 0})
                fila["fechas"].add(t["fecha"].isoformat())
                fila["bretes_total"] += 1
                fila["ordenos"] += len(en_el_sector)
                fila["sin_id"] += sum(1 for v in en_el_sector if v["comodin"])
                vacas = con_pezonera.get(i, [])
                if not b["registro_completo"] or 2 * len(vacas) < z - a + 1:
                    continue
                puestas = [v["pezonera"] for v in vacas]
                fila["arranca"].append(_seg(b["hora"], min(puestas)))
                fila["coloca"].append(_seg(min(puestas), max(puestas)))
                fila["termina"].append(_seg(b["hora"], max(puestas)))
                fila["ultimo"].append(max(puestas) == ultima_del_brete)
                fila["vacas"].extend(vacas)
    res = []
    for (numero, i, persona), f in filas.items():
        mediana = lambda valores: _redondo(statistics.median(valores)) if valores else None
        pct = lambda campo: (_redondo(100 * sum(1 for v in f["vacas"] if v[campo] > 0) / len(f["vacas"]))
                             if f["vacas"] else None)
        res.append({
            "numero": numero, "sector": i, "puestos": tramos[i - 1], "persona": persona,
            "etiqueta": persona or f"Sector {i} (puestos {_texto_puestos(tramos[i - 1])})", "reemplazo": f["reemplazo"],
            "fechas": sorted(f["fechas"]), "bretes": len(f["arranca"]), "bretes_total": f["bretes_total"],
            "arranca_s": mediana(f["arranca"]), "coloca_s": mediana(f["coloca"]), "termina_s": mediana(f["termina"]),
            "pct_ultimo": _redondo(100 * sum(f["ultimo"]) / len(f["ultimo"])) if f["ultimo"] else None,
            "pct_recoloc": pct("recoloc"), "pct_desliz": pct("desliz"), "pct_patadas": pct("patada"),
            "ordenos": f["ordenos"], "sin_id": f["sin_id"],
            "pct_sin_id": _redondo(100 * f["sin_id"] / f["ordenos"]) if f["ordenos"] else None,
        })
    return sorted(res, key=lambda o: (o["numero"], o["sector"], o["reemplazo"], o["persona"]))


# ---------------------------------------------------------------- la semana

DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
BRETE_RAPIDO_S, BRETE_LENTO_S = 1080, 1320    # 18 y 22 minutos, si el tambo no cargó los suyos
MARGEN_PEZONERA_S = 15                       # rotativa: «en objetivo» a 15 s de más o de menos
ORDENOS_NORMALES = 0.9                       # menos de esto de lo habitual del turno: imprevisto

# Qué es mejorar en cada medida: «sube», «baja», «cerca» (del objetivo) o None (solo informativa).
MEJOR = {
    "convencional": {"vacas_h": "sube", "completo_s": "baja", "salida_s": "baja", "retiro_s": "baja",
                     "ingreso_s": "baja", "primera_s": "baja", "colocacion_s": "baja", "ordene_s": "baja",
                     "pct_rapidos": "sube", "pct_lentos": "baja", "pct_sin_id": "baja"},
    "rotativa": {"vacas_h": "sube", "vueltas": None, "vuelta_s": "baja", "id_pezonera_s": "cerca",
                 "ordene_s": None, "pct_forzadas": "baja", "pct_sin_id": "baja"},
}

_TEXTOS = {
    "vacas_h": ("Vacas por hora", "vacas/h"), "completo_s": ("Brete completo", "s"), "salida_s": ("Salida", "s"),
    "retiro_s": ("Hasta el último retiro", "s"), "ingreso_s": ("Ingreso", "s"),
    "primera_s": ("Hasta la 1ª pezonera", "s"), "colocacion_s": ("Colocación", "s"), "ordene_s": ("Ordeñe", "s"),
    "pct_rapidos": ("Bretes rápidos", "%"), "pct_lentos": ("Bretes lentos", "%"),
    "vueltas": ("Vueltas por turno", ""), "vuelta_s": ("Duración de la vuelta", "s"),
    "id_pezonera_s": ("Identificación → pezonera", "s"), "pct_forzadas": ("Retiradas forzadas", "%"),
    "pct_sin_id": ("Sin identificar", "%"),
}


def _mostrado(x):
    """El número como se ve en la pantalla: entero, con el medio para arriba, sobre el valor con un decimal que viaja.
    Los colores, las flechas y los conteos se deciden sobre él, así nunca contradicen a lo que se lee."""
    return None if x is None else math.floor(round(x, 1) + 0.5)


def color(clave: str, valor, objetivos: dict, sala: str = "convencional"):
    """«verde», «rojo», «neutro» (solo vacas/h) o None cuando no hay valor o no hay objetivo cargado."""
    valor = _mostrado(valor)
    if valor is None:
        return None
    if clave == "vacas_h":
        verde, rojo = objetivos.get("vacas_h_verde"), objetivos.get("vacas_h_rojo")
        if verde is None and rojo is None:
            return None
        if verde is not None and valor >= verde:
            return "verde"
        return "rojo" if rojo is not None and valor < rojo else "neutro"
    objetivo, mejor = objetivos.get(clave), MEJOR[sala].get(clave)
    if objetivo is None:
        return None
    if clave == "pct_lentos":
        return "verde" if valor < objetivo else "rojo"
    if mejor == "sube":
        return "verde" if valor >= objetivo else "rojo"
    if mejor == "cerca":
        return "verde" if abs(valor - objetivo) <= MARGEN_PEZONERA_S else "rojo"
    return "verde" if valor <= objetivo else "rojo"


def flecha(clave: str, actual, anterior, objetivos: dict | None = None, sala: str = "convencional"):
    """Contra la semana anterior: ▲ mejoró, ▼ empeoró, = casi igual (menos de 2 vacas/h, 1 punto o 5 s)."""
    mejor = MEJOR[sala].get(clave)
    actual, anterior = _mostrado(actual), _mostrado(anterior)
    if actual is None or anterior is None or mejor is None:
        return None
    if mejor == "cerca":
        objetivo = (objetivos or {}).get(clave)
        if objetivo is None:
            return None
        cambio = abs(anterior - objetivo) - abs(actual - objetivo)
    else:
        cambio = actual - anterior if mejor == "sube" else anterior - actual
    umbral = 2 if clave == "vacas_h" else 1 if clave.startswith("pct_") else 5
    if abs(cambio) < umbral:
        return "="
    return "▲" if cambio > 0 else "▼"


def _media(valores):
    valores = [v for v in valores if v is not None]
    return sum(valores) / len(valores) if valores else None


def _arranques_y_retiros(visitas: list, sala: str):
    """Las horas de pezonera (en la rotativa, de inicio de leche) y de retiro de una parte de un turno."""
    if sala == "rotativa":
        con_leche = [v for v in visitas if v["leche"]]
        return [v["leche"] for v in con_leche], [v["fin"] for v in con_leche if v["fin"]]
    arranques = ([v["leche"] for v in visitas if v["leche"] and not v["roto"]]
                 or [v["leche"] for v in visitas if v["leche"]])
    return arranques, [v["fin"] for v in visitas if v["fin"]]


def _resumen_turno(t: dict, sala: str) -> None:
    """Ordeños, primera pezonera, último retiro y vacas/h de un turno (se guardan en el mismo turno). Si quedó en
    partes, el tiempo es el que cubren las partes: `pausa_s` es lo que quedó en el medio."""
    contados = [v for v in t["visitas"] if v["leche"]] if sala == "rotativa" else t["visitas"]
    t["ordenos"], t["sin_id"] = len(contados), sum(1 for v in contados if v["comodin"])
    partes = [_arranques_y_retiros(pieza, sala) for pieza in t["piezas"]]
    if sala != "rotativa" and any(retiros for _, retiros in partes):
        # Un retiro sin registrar (relleno del equipo) no acorta el turno: esa vaca se estaba ordeñando por lo menos
        # cuando empezó a dar leche. Sin NINGÚN retiro en el turno no se estima nada.
        partes = [(arranques, retiros + [v["leche"] for v in pieza if v["leche"] and not v["fin"]])
                  for (arranques, retiros), pieza in zip(partes, t["piezas"])]
    t["desde"] = min((x for arranques, _ in partes for x in arranques), default=None)
    t["hasta"] = max((x for _, retiros in partes for x in retiros), default=None)
    segundos, cubierto = 0, None
    for a, z in sorted((min(arranques), max(retiros)) for arranques, retiros in partes if arranques and retiros):
        desde = a if cubierto is None else max(a, cubierto)
        if z > desde:
            segundos += _seg(desde, z)
            cubierto = z
    t["vacas_h"] = t["ordenos"] * 3600 / segundos if segundos > 0 else None
    t["pausa_s"] = max(_seg(t["desde"], t["hasta"]) - segundos, 0) if segundos > 0 else 0


def _valores(turnos_validos: list, sala: str, objetivos: dict) -> dict:
    """El valor de la semana de cada medida, para los turnos de un mismo número sin imprevisto."""
    res = {"vacas_h": _media(t["vacas_h"] for t in turnos_validos)}
    if sala == "rotativa":
        visitas = [v for t in turnos_validos for v in t["visitas"] if v["leche"]]
        esperas = [_seg(v["hora_id"], v["pezonera"]) for v in visitas]
        res.update(
            vueltas=_media(len(t["vueltas"]) for t in turnos_validos if t["vueltas"]),
            vuelta_s=_media(x["duracion_s"] for t in turnos_validos for x in t["vueltas"]),
            id_pezonera_s=_media(s for s in esperas if s is not None and 0 <= s <= 600),
            ordene_s=_media(_seg(v["leche"], v["fin"]) for v in visitas),
            pct_forzadas=100 * sum(v["forzada"] for v in visitas) / len(visitas) if visitas else None,
            pct_sin_id=100 * sum(v["comodin"] for v in visitas) / len(visitas) if visitas else None)
        return res
    completos = [b for t in turnos_validos for b in t["bretes"] if b["registro_completo"]]
    for clave in _FASES_DE_UN_BRETE:
        res[clave] = _media(b[clave] for b in completos)
    duraciones = [_mostrado(b["completo_s"]) for t in turnos_validos for b in t["bretes"] if b["medible"]]
    rapido = objetivos.get("brete_verde_s") or BRETE_RAPIDO_S
    lento = objetivos.get("brete_rojo_s") or BRETE_LENTO_S
    total = len(duraciones)
    res["pct_rapidos"] = 100 * sum(d <= rapido for d in duraciones) / total if total else None
    res["pct_lentos"] = 100 * sum(d > lento for d in duraciones) / total if total else None
    ordenos = sum(t["ordenos"] for t in turnos_validos)
    res["pct_sin_id"] = 100 * sum(t["sin_id"] for t in turnos_validos) / ordenos if ordenos else None
    return res


def _de_la_semana(turnos_numerados: list, lunes: datetime.date, sala: str, por_lado: int) -> list:
    res = [t for t in turnos_numerados if lunes <= t["fecha"] < lunes + datetime.timedelta(days=7)]
    for t in res:
        _resumen_turno(t, sala)
        if sala == "rotativa":
            t["vueltas"] = _vueltas_del_turno(t)
        else:
            t["bretes"] = _bretes_del_turno(t, por_lado)
    return res


def _marcar_imprevistos(todos: list, marcas: dict) -> None:
    """Automático: menos del 90 % de los ordeños habituales de ese turno en las dos semanas. A mano manda."""
    por_numero = {}
    for t in todos:
        por_numero.setdefault(t["numero"], []).append(t["ordenos"])
    habituales = {numero: statistics.median(cantidades) for numero, cantidades in por_numero.items()}
    for t in todos:
        marca = marcas.get(t["id"]) or {}
        t["auto"] = t["ordenos"] < ORDENOS_NORMALES * habituales[t["numero"]]
        t["imprevisto"] = t["auto"] if marca.get("imprevisto") is None else bool(marca["imprevisto"])
        t["nota"] = marca.get("nota") or ""


def _avisos(visitas_semana: list, datos_hasta, terminada: bool, sala: str, por_lado: int, cortada: bool) -> list:
    """`terminada`: ya hay algún turno de la semana siguiente, así que de esta no falta nada por ordeñar."""
    avisos = []
    if cortada:
        avisos.append("La consulta llegó al máximo de filas: puede faltar el final de la semana.")
    if not visitas_semana:
        avisos.append("No hay ordeños cargados para esa semana.")
        return avisos
    if not terminada:
        avisos.append(f"La semana todavía no está completa: hay datos hasta el {DIAS[datos_hasta.weekday()]} "
                      f"{datos_hasta:%d/%m} a las {datos_hasta:%H:%M}.")
    if sala != "rotativa":
        por_lado_usados = {}
        for v in visitas_semana:
            if v["lado"] is not None and v["puesto"]:
                por_lado_usados.setdefault(v["lado"], set()).add(v["puesto"])
        usados = max((len(p) for p in por_lado_usados.values()), default=0)
        if not por_lado_usados:
            avisos.append("Los ordeños no traen lado ni número de puesto: no se pueden armar los bretes.")
        elif usados > por_lado:
            avisos.append(f"Un lado registra {usados} puestos distintos y la sala está configurada con {por_lado} "
                          f"puestos por lado: revisá la configuración de la sala antes de leer los sectores.")
    return avisos


def analizar_semana(visitas: list, visitas_anterior: list, lunes: datetime.date, sala: str, cfg: dict, por_lado: int,
                    cortada: bool = False) -> dict:
    """Todo lo que muestra la pantalla de una semana (lunes a domingo), ya en JSON. `visitas` y `visitas_anterior` son
    los ordeños preparados de la semana y de la anterior, con sus márgenes."""
    sala = "rotativa" if sala == "rotativa" else "convencional"
    arranca = cfg.get("dia_arranca") or "00:00"
    objetivos = cfg.get("objetivos") or {}
    antes = lunes - datetime.timedelta(days=7)
    numerados, de_antes = _dos_semanas(visitas, visitas_anterior, sala, arranca)
    semana = _de_la_semana(numerados, lunes, sala, por_lado)
    anterior = _de_la_semana(de_antes, antes, sala, por_lado)
    _marcar_imprevistos(semana + anterior, cfg.get("imprevistos") or {})
    habituales = horas_habituales(semana + anterior)
    corrida = _hhmm(arranca)
    mejores = MEJOR[sala]

    filas = []
    for numero in sorted({t["numero"] for t in semana}):
        de_la_semana = [t for t in semana if t["numero"] == numero]
        validos = [t for t in de_la_semana if not t["imprevisto"]]
        actual = _valores(validos, sala, objetivos)
        previo = _valores([t for t in anterior if t["numero"] == numero and not t["imprevisto"]], sala, objetivos)
        por_fecha = {t["fecha"]: t for t in de_la_semana}
        dias = []
        for i in range(7):
            t = por_fecha.get(lunes + datetime.timedelta(days=i))
            dias.append(t and {
                "fecha": t["fecha"].isoformat(), "id": t["id"], "ordenos": t["ordenos"], "sin_id": t["sin_id"],
                "vacas_h": _redondo(t["vacas_h"]), "inicio": _iso(t["desde"]), "fin": _iso(t["hasta"]),
                "pausa_s": _redondo(t["pausa_s"]),
                "imprevisto": t["imprevisto"], "auto": t["auto"], "nota": t["nota"],
                "color": color("vacas_h", t["vacas_h"], objetivos, sala)})
        con_ritmo = [t for t in validos if t["vacas_h"] is not None]
        habitual = habituales[numero]
        filas.append({
            "numero": numero,
            "etiqueta": "Madrugada" if corrida and habitual < corrida else f"{round(habitual / 60) % 24} hs",
            "nombre": ((cfg.get("turnos") or {}).get(str(numero)) or {}).get("nombre", ""),
            "dias": dias,
            "semana": {clave: {"valor": _redondo(actual[clave]),
                               "color": color(clave, actual[clave], objetivos, sala),
                               "flecha": flecha(clave, actual[clave], previo[clave], objetivos, sala)}
                       for clave in mejores},
            "anterior": {clave: _redondo(previo[clave]) for clave in mejores},
            "bretes_completos": sum(b["registro_completo"] for t in validos for b in t.get("bretes", [])),
            "bretes_total": sum(len(t.get("bretes", [])) for t in validos),
            "bretes_con_sin_id": sum(1 for t in validos for b in t.get("bretes", []) if b["sin_identificar"]),
            "mejor_dia": max(con_ritmo, key=lambda t: t["vacas_h"])["fecha"].isoformat() if con_ritmo else None,
        })

    def total(de):
        por_numero = [_media(t["vacas_h"] for t in de if t["numero"] == n and not t["imprevisto"])
                      for n in {t["numero"] for t in de}]
        return _media(por_numero)

    actual, previo = total(semana), total(anterior)
    rangos = [] if sala == "rotativa" else sectores(por_lado, cfg.get("sectores") or 0)
    visitas_semana = [v for t in semana for v in t["visitas"]]
    lados = _lados_con_puestos(visitas_semana, por_lado)
    tramos = [tramos_de_sector(r, por_lado, lados) for r in rangos]
    todas = visitas + visitas_anterior
    datos_hasta = max((v["entrada"] for v in todas), default=None)
    if sala == "rotativa":
        detalle = {t["id"]: {"vueltas": [{**x, "hora": _iso(x["hora"]), "duracion_s": _redondo(x["duracion_s"])}
                                         for x in t["vueltas"]]} for t in semana}
    else:
        detalle = {t["id"]: {"bretes": [_resumen_brete(b) for b in t["bretes"]]} for t in semana}
    return {
        "sala": sala,
        "semana": {"desde": lunes.isoformat(), "hasta": (lunes + datetime.timedelta(days=6)).isoformat()},
        "anterior": {"desde": antes.isoformat(), "hasta": (antes + datetime.timedelta(days=6)).isoformat()},
        "datos_hasta": _iso(datos_hasta),
        "dia_arranca": arranca,
        "turnos": filas,
        "total": {"vacas_h": _redondo(actual), "vacas_h_anterior": _redondo(previo),
                  "color": color("vacas_h", actual, objetivos, sala),
                  "flecha": flecha("vacas_h", actual, previo, objetivos, sala)},
        "metricas": [{"clave": clave, "texto": _TEXTOS[clave][0], "unidad": _TEXTOS[clave][1], "mejor": mejor,
                      "objetivo": objetivos.get("vacas_h_verde" if clave == "vacas_h" else clave)}
                     for clave, mejor in mejores.items()],
        "objetivos": objetivos,
        "detalle": detalle,
        "operarios": _operarios(semana, cfg, por_lado, rangos, tramos) if rangos else [],
        "sectores": tramos,
        "avisos": _avisos(visitas_semana, datos_hasta,
                          any(t["fecha"] >= lunes + datetime.timedelta(days=7) for t in numerados),
                          sala, por_lado, cortada),
    }


def semana_defecto(ultima: datetime.date) -> datetime.date:
    """El lunes de la última semana completa: la madrugada del domingo llega recién el lunes siguiente."""
    lunes = ultima - datetime.timedelta(days=ultima.weekday())
    while lunes + datetime.timedelta(days=7) > ultima:
        lunes -= datetime.timedelta(days=7)
    return lunes
