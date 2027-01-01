# -*- coding: utf-8 -*-
"""El archivo .xml del VPR de DeLaval: lo lee, saca los números de cada curva de vacío y arma los hallazgos del chequeo dinámico.

Sin base ni red. Es la MISMA cuenta que la herramienta de chequeo del CRM (public/chequeo/read.js y calc.js), pasada a Python para que
el mismo archivo dé los mismos números en los dos sistemas. **Si se cambia una cuenta acá o allá, cambiarla en los dos lados** y subir
VERSION: los chequeos guardados se vuelven a calcular solos desde el archivo original.

Los límites: 32 a 42 kPa en el colector a flujo máximo (NMC) y 2 kPa de caída en la línea (ISO 5707). Los 60 a 120 s de estímulo y los
30 s de curva bimodal y de sobreordeño son referencias de trabajo, no límites de una norma."""
from __future__ import annotations

import datetime as dt
import math
import re
import statistics as st
import struct
import xml.etree.ElementTree as ET

VERSION = 2
MAX_BYTES = 30 * 1024 * 1024
MAX_MEDICIONES = 60
HZ = 2                      # se guarda el promedio de cada medio segundo
LIM = {"vacio_min": 32, "vacio_max": 42, "estimulo_min": 60, "estimulo_max": 120, "bimodal": 30, "sobreordeno": 30, "linea": 2}
MEDIDAS = ("vacio", "final", "estimulo", "bimodal", "sobreordeno", "duracion")
_MARCAS = {"start": "inicio", "stop": "fin", "kick-off": "patada", "slip": "deslizamiento", "drop": "caida"}
_SISTEMAS = {"midiline": "MidiLine", "herringbone": "Espina de pescado", "parallel": "Paralela", "rotary": "Rotativa"}


class VprError(ValueError):
    """Un archivo que no se puede usar. El texto se muestra tal cual."""


def _r0(x) -> int:          # como Math.round: la mitad va para arriba
    return math.floor(x + 0.5)


def _r1(x) -> float:
    return math.floor(x * 10 + 0.5) / 10


def _suma(valores) -> float:     # `sum` corrige el redondeo y el JavaScript del CRM no: así dan lo mismo
    total = 0.0
    for x in valores:
        total += x
    return total


# --------------------------------------------------------------------------- lectura
def leer_medicion(hexa: str) -> dict:
    """Hexadecimal, big-endian: 18 bytes, cantidad de lecturas (dos veces), cantidad de marcas, 4 bytes; el canal del colector y el de
    la línea como pares (milisegundos, kPa); las marcas (largo, nombre, un 0, color, ms, kPa) y el RP escrito en el equipo."""
    try:
        b = bytes.fromhex("".join(hexa.split()))
    except ValueError:
        raise VprError("la medición no es válida") from None
    if len(b) < 34:
        raise VprError("la medición está vacía")
    n, n2, cuantas = struct.unpack_from(">III", b, 18)
    if not n or n != n2 or 34 + n * 16 > len(b) or cuantas > 1000:
        raise VprError("la medición tiene un formato que no conozco")

    def canal(desde):
        pares = struct.unpack_from(f">{n * 2}f", b, desde)
        suma, cuenta = {}, {}
        for ms, kpa in zip(pares[::2], pares[1::2]):
            if not 0 <= ms < 4 * 3600e3 or not abs(kpa) <= 110:
                raise VprError("la medición tiene valores imposibles")
            k = int(ms // (1000 / HZ))
            suma[k], cuenta[k] = suma.get(k, 0) + kpa, cuenta.get(k, 0) + 1
        salida = []
        for k in range(max(suma) + 1):
            salida.append(_r1(suma[k] / cuenta[k]) if k in suma else salida[-1] if salida else 0)
        return salida

    colector, linea, marcas, p = canal(34), canal(34 + n * 8), [], 34 + n * 16
    for _ in range(cuantas):
        if p + 4 > len(b):
            break
        largo = struct.unpack_from(">I", b, p)[0]
        if largo > 200 or p + 17 + largo > len(b):
            break
        nombre = re.search(r"new-([a-z-]+)", b[p + 4:p + 4 + largo].decode("latin-1"))
        ms = struct.unpack_from(">f", b, p + 9 + largo)[0]
        if nombre and nombre[1] in _MARCAS and math.isfinite(ms):
            marcas.append([_MARCAS[nombre[1]], _r0(ms / 100) / 10])
        p += 17 + largo
    rp = "".join(chr(c) for c in b[p:].split(b"\0")[0] if 31 < c < 127).strip()[:20]
    return {"rp": rp, "colector": colector, "linea": linea, "marcas": marcas}


def leer(datos: bytes) -> dict:
    """{'sesion', 'info', 'mediciones', 'avisos'} de una sesión del VPR."""
    if len(datos) > MAX_BYTES:
        raise VprError("El archivo pesa más de 30 MB.")
    if datos[:5] == b"%PDF-":
        raise VprError("Ese es el PDF. Subí el .xml de la misma sesión, que trae las curvas completas.")
    if b"<!ENTITY" in datos:
        raise VprError("Ese XML no es una sesión del VPR.")
    try:
        raiz = ET.fromstring(datos)
    except (ET.ParseError, ValueError, LookupError):
        raise VprError("No se pudo leer: tiene que ser el archivo .xml que guarda el VPR, entero.") from None
    if raiz.tag != "cfgsession":
        raise VprError("Ese XML no es una sesión del VPR.")
    granja = {}
    for p in raiz.iter("farmprop"):
        valor, mostrado = (p.findtext("value") or "").strip()[:120], p.find("displaystring")
        if valor and p.get("name"):
            granja[p.get("name")] = (valor, (mostrado.get("value") or valor)[:120] if mostrado is not None else valor)

    def visto(k):
        v = granja.get(k, ("", ""))[1]
        return "" if v.lower() == "unknown" else v
    f = re.fullmatch(r"(\d{4})(\d\d)(\d\d)", raiz.get("startdate") or "")
    try:
        fecha = dt.date(*map(int, f.groups())).isoformat() if f else ""
    except ValueError:
        fecha = ""
    presion = re.match(r"\d+(\.\d+)?", raiz.get("ambientpressure") or "")
    info = {"tambo": granja.get("farm", ("",))[0], "fecha": fecha, "nominal": granja.get("working_vacuum", ("",))[0],
            "unidades": granja.get("milking_units", ("",))[0],
            "linea": {"low_level": "baja", "mid_level": "media", "high_level": "alta"}.get(granja.get("milk_lift", ("",))[0], ""),
            "sistema": _SISTEMAS.get(granja.get("system_type", ("",))[0]) or visto("system_type"), "colector": visto("cluster_type"),
            "ganadero": visto("farmer"), "localidad": visto("city"), "rodeo_total": visto("total_herd_size"), "rodeo_ordeno": visto("milking_herd_size"),
            "ordenos_dia": visto("milkings"), "instalacion": visto("installation_type"), "pulsador": visto("mpc_type"), "medidor": visto("flow_registration"),
            "tecnico": " ".join(x for x in ((raiz.findtext(f"vprtech/{k}") or "").strip()[:60] for k in ("firstname", "lastname")) if x),
            "presion": _r1(float(presion[0])) if presion else None}
    mediciones, avisos, otras = [], [], []
    for paso in raiz.iter("teststep"):
        tipo = (paso.findtext("testtype") or "").strip()
        for r in paso.findall("measrec"):
            if tipo != "longvacuum":
                rotulo = (paso.findtext("label") or "").strip()[:60] or tipo
                if rotulo not in otras:
                    otras.append(rotulo)
                continue
            hexa = (r.findtext("measdata") or "").strip()
            if not hexa:
                continue
            if len(mediciones) >= MAX_MEDICIONES:
                raise VprError(f"El archivo trae más de {MAX_MEDICIONES} mediciones.")
            try:
                m = leer_medicion(hexa)
            except VprError as e:
                avisos.append(f"Una medición no se pudo leer: {e}.")
                continue
            hora = (r.get("savedatetime") or "")[:19]
            mediciones.append({"n": len(mediciones) + 1, "hora": hora if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", hora) else "", **m})
    if otras:
        avisos.append(f"El archivo también trae {', '.join(otras)}: esas mediciones todavía no se leen.")
    if not mediciones:
        raise VprError("El archivo no trae ninguna medición de vacío en el colector.")
    return {"sesion": (raiz.get("name") or "")[:150], "info": info, "mediciones": mediciones, "avisos": avisos}


# --------------------------------------------------------------------------- la curva de una vaca
def analizar(m: dict) -> dict:
    """Los números de un ordeño, en kPa y segundos. `duda` explica una medición que no sirve o que está cortada."""
    v, n, a = m["colector"], len(m["colector"]), {"duda": None, "colocaciones": 0}
    # Puesta: más de 10 kPa durante 5 s. Un corte de menos de 3 s no es una salida de la unidad.
    tramos, i = [], 0
    while i < n:
        if v[i] <= 10:
            i += 1
            continue
        j = i
        while j < n and v[j] > 10:
            j += 1
        if tramos and i - tramos[-1][1] < 3 * HZ:
            tramos[-1][1] = j
        else:
            tramos.append([i, j])
        i = j
    puesta = [t for t in tramos if t[1] - t[0] >= 5 * HZ]
    linea = sorted(x for x in m["linea"] if x > 20)
    if linea:
        a["linea"] = _r1(st.median(linea))
        a["linea_cae"] = _r1(a["linea"] - linea[int(len(linea) * 0.01)])
    if not puesta:
        a["duda"] = "La unidad no llegó a colocarse."
        return a
    ini, fin = puesta[0][0], puesta[-1][1]
    a.update(pone=ini / HZ, saca=fin / HZ, colocaciones=len(puesta), duracion=_r0(sum(t[1] - t[0] for t in puesta) / HZ))
    contacto = next((s for k, s in m["marcas"] if k == "inicio"), None)
    if contacto and contacto < a["pone"]:
        a["estimulo"] = _r0(a["pone"] - contacto)
    # Mediana de 5 s, sin los golpes sueltos. Se mide de 15 s después de colocar a 10 s antes de sacar.
    sm = [st.median(v[max(0, k - 5):k + 6]) for k in range(n)]
    largo, mejor, parejo = 20 * HZ, None, None

    def adentro(k):
        return any(t[0] + 15 * HZ <= k < t[1] - 10 * HZ for t in puesta)
    for k in range(ini, fin - largo + 1):
        if not adentro(k) or not adentro(k + largo - 1) or (len(puesta) > 1 and not any(t[0] <= k and k + largo <= t[1] for t in puesta)):
            continue
        media = _suma(sm[k:k + largo]) / largo
        if mejor is None or media < mejor[0] - 0.05:
            mejor = (media, k)
        if (parejo is None or media < parejo[0] - 0.05) and st.stdev(v[k:k + largo]) <= 2:
            parejo = (media, k)          # con la unidad resbalando el vacío baja sin que sea por la leche
    mejor = parejo or mejor
    if not mejor:
        a["duda"] = "La unidad estuvo colocada muy poco tiempo."
        return a
    a["vacio"], a["pico"] = _r1(mejor[0]), (mejor[1] + largo / 2) / HZ
    a["bimodal"] = _r0(sum(1 for k in range(ini, mejor[1]) if sm[k] > LIM["vacio_max"] and any(t[0] <= k < t[1] for t in puesta)) / HZ)
    ultimo = puesta[-1][0]
    a["final"] = _r1(st.median(sm[max(ultimo, fin - 15 * HZ):max(ultimo + 1, fin - 4 * HZ)]))
    a["sobreordeno"] = 0
    if a["final"] - a["vacio"] >= 3:
        k = fin - 4 * HZ
        while k > mejor[1] and sm[k] >= a["final"] - 1.5:
            k -= 1
        a["sobreordeno"] = max(0, _r0((fin - k) / HZ))
    caidas, k = 0, ini + 10 * HZ
    while k < fin - 6 * HZ:
        venia = st.median(v[max(ini, k - 10 * HZ):k])
        if venia - v[k] >= 10:
            j = k
            while j < fin and venia - v[j] > 5:
                j += 1
            if j < fin - 3 * HZ and j - k <= 15 * HZ:
                caidas += 1
            k = j + 5 * HZ
        k += 1
    a["caidas"] = caidas
    if a["pone"] < 1:
        a["duda"], a["bimodal"] = "El registro empezó con la unidad ya colocada: la duración es la mínima y no hay curva bimodal.", None
    if a["vacio"] < 25:
        a["duda"] = "El vacío medido es demasiado bajo para un ordeño normal. Puede ser la aguja o la manguera."
    return a


def sirve(a: dict) -> bool:
    """Si la medición entra en los promedios."""
    return a.get("vacio") is not None and a["vacio"] >= 25


_ESTADO = {
    "vacio": lambda v: "ok" if 32 <= v <= 42 else "at" if 31 <= v <= 43 else "mal",
    "final": lambda v: "ok" if v <= 42 else "at" if v <= 44 else "mal",
    "estimulo": lambda v: "ok" if 60 <= v <= 120 else "at" if 30 <= v <= 180 else "mal",
    "bimodal": lambda v: "ok" if v < 30 else "at" if v < 60 else "mal",
    "sobreordeno": lambda v: "ok" if v <= 30 else "at" if v <= 60 else "mal",
    "caidas": lambda v: "ok" if not v else "at" if v == 1 else "mal",
}


def estado(medida: str, valor):
    return _ESTADO[medida](valor) if valor is not None and medida in _ESTADO else None


def peor(estados):
    return next((e for e in ("mal", "at", "ok") if e in estados), None)


# --------------------------------------------------------------------------- el chequeo
def _n(x) -> str:
    return f"{_r1(x):g}".replace(".", ",")


def _lista(vacas) -> str:
    t = [str(c["rp"] or f"medición {c['n']}") for c in vacas]
    if len(t) > 6:
        return f"{', '.join(t[:6])} y {len(t) - 6} más"
    return t[0] if len(t) == 1 else f"{', '.join(t[:-1])} y {t[-1]}"


def resumir(vacas: list, nominal=None) -> dict:
    """Promedios y hallazgos de las mediciones que se usan: [{n, rp, a}]."""
    def con(k):
        return [c for c in vacas if c["a"].get(k) is not None]

    def media(k):
        x = [c["a"][k] for c in con(k)]
        return sum(x) / len(x) if x else None
    prom = {k: media(k) for k in MEDIDAS}
    hall = []

    def suma(e, titulo, texto, accion=""):
        hall.append({"estado": e, "titulo": titulo, "texto": texto, "accion": accion if e != "ok" else ""})
    todas = con("vacio")
    if todas:
        bajas, altas = ([c for c in todas if c["a"]["vacio"] < 32], [c for c in todas if c["a"]["vacio"] > 42])
        fuera, v = bajas + altas, [c["a"]["vacio"] for c in todas]
        grave = len(fuera) > len(todas) / 4 or any(estado("vacio", c["a"]["vacio"]) == "mal" for c in fuera)
        suma("ok" if not fuera else "mal" if grave else "at", "Vacío en el colector a flujo máximo",
             f"Promedio {_n(prom['vacio'])} kPa, de {_n(min(v))} a {_n(max(v))}."
             + (f" Debajo de 32 kPa: {_lista(bajas)}." if bajas else "") + (f" Arriba de 42 kPa: {_lista(altas)}." if altas else "")
             + ("" if fuera else " Todas entre 32 y 42 kPa."),
             "Revisar qué frena la leche entre el colector y la línea (manguera, medidor, altura) antes de tocar el vacío de trabajo."
             if bajas and not altas else "Revisar el vacío de trabajo con el equipo a plena carga.")

    def simple(k, fuera, parte, titulo, texto, accion):
        t = con(k)
        if t:
            malas = [c for c in t if fuera(c["a"][k])]
            suma("ok" if not malas else "mal" if len(malas) > len(t) / parte else "at", titulo, texto(t, malas), accion)
    simple("final", lambda v: v > 42, 4, "Vacío al final del ordeño",
           lambda t, x: f"Promedio {_n(prom['final'])} kPa. " + (f"Pasan los 42 kPa: {_lista(x)}." if x else "Ninguna pasa los 42 kPa."),
           "Bajar el tiempo que la unidad queda puesta sin leche y controlar el vacío de trabajo.")
    simple("estimulo", lambda v: not 60 <= v <= 120, 3, "Tiempo de estímulo",
           lambda t, x: f"Promedio {_r0(prom['estimulo'])} s en {len(t)} vaca{'s' if len(t) > 1 else ''} (referencia: 60 a 120 s)."
           + "".join(f" {r}: {_lista(y)}." for r, y in (("Muy corto", [c for c in x if c["a"]["estimulo"] < 60]),
                                                      ("Muy largo", [c for c in x if c["a"]["estimulo"] > 120])) if y),
           "Ordenar la rutina para que entre el primer contacto con el pezón y la colocación pasen de 60 a 120 segundos.")
    simple("bimodal", lambda v: v >= 30, 4, "Curva bimodal",
           lambda t, x: (f"En {len(x)} de {len(t)} la unidad estuvo 30 segundos o más con vacío alto antes del pico, porque la leche todavía "
                         f"no bajaba: {_lista(x)}." if x else "La leche bajó sin demoras en todas."),
           "Reforzar la estimulación (despunte y secado de los cuatro pezones) y respetar la espera antes de colocar.")
    simple("sobreordeno", lambda v: v > 30, 4, "Tiempo de sobreordeño",
           lambda t, x: f"Promedio {_r0(prom['sobreordeno'])} s con la unidad puesta y poco flujo. "
           + (f"Más de 30 s: {_lista(x)}." if x else "Ninguna pasa los 30 s."),
           "Controlar la regulación de los retiradores (flujo de corte y demora).")
    caen, otra_vez = [c for c in vacas if c["a"].get("caidas")], [c for c in vacas if c["a"]["colocaciones"] > 1]
    if con("caidas"):
        suma("ok" if not caen and not otra_vez else "mal" if len(caen) > len(vacas) / 4 else "at", "Caídas de vacío y recolocaciones",
             (f"Con caídas bruscas de más de 10 kPa: {_lista(caen)}." if caen else "Sin caídas bruscas con la unidad puesta.")
             + (f" Hubo que volver a colocarla en: {_lista(otra_vez)}." if otra_vez else ""),
             "Revisar la alineación del grupo, el estado y la medida de las pezoneras, y si las vacas patean.")
    linea, cae = media("linea"), max((c["a"].get("linea_cae") or 0 for c in vacas), default=0)
    if linea is not None:
        lejos = nominal is not None and abs(linea - nominal) > 2
        suma("mal" if lejos or cae > 2 else "ok", "Vacío de trabajo",
             f"{_n(linea)} kPa durante el ordeño" + (f", con {_n(nominal)} kPa nominales" if nominal is not None else "")
             + f". La mayor caída fue de {_n(cae)} kPa" + (", más que los 2 kPa admitidos." if cae > 2 else ", dentro de los 2 kPa admitidos."),
             "Verificar el regulador y el vacuómetro." if lejos else "Medir la reserva efectiva y buscar entradas de aire en la línea.")
    estados = [peor([estado(k, c["a"].get(k)) for k in _ESTADO]) for c in vacas]
    return {"vacas": len(vacas), "estados": {e: estados.count(e) for e in ("ok", "at", "mal")},
            "promedios": {k: None if x is None else round(x, 2) for k, x in {**prom, "linea": linea}.items()},
            "hallazgos": hall, "estado": peor([h["estado"] for h in hall])}
