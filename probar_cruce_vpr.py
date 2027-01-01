"""Prueba, SOLO LECTURA, si las vacas medidas con el VPR se encuentran en DelPro, y en qué unidad se midieron.

Es la etapa 0 de «Chequeo de máquina» (docs/superpowers/specs/2026-12-31-chequeo-de-maquina-design.md): el archivo del VPR trae el RP
y la hora, pero no la unidad. Si el ordeño de cada vaca se encuentra por RP y hora, la unidad, el flujo y los kilos salen de DelPro.

    probar_cruce_vpr.bat                          # arrastrarle encima el .xml del VPR
    python probar_cruce_vpr.py <archivo.xml> [tambo]

Hace dos SELECT, no escribe en ninguna base y no cambia nada de LactIA. El resultado sale en pantalla y en `cruce_vpr_<fecha>.txt`
(fuera de git: lleva RP). Solo para salas convencionales.

Cómo cruza. No se sabe si la hora del VPR es la local o la UTC, ni cuánto se corre cada reloj. Por eso no se supone: se busca la
diferencia que hace coincidir a la mayor cantidad de vacas a la vez, y se mira cuántas coincidirían con la segunda mejor. Una medición
se guarda al terminar, así que su colocación es esa hora menos lo que duró. La duración no se usa para elegir: sirve de control.

Las cuentas del chequeo (vacío, curva bimodal, sobreordeño) NO se hacen acá: son del CRM. Esto solo busca cuándo se colocó la unidad."""
import datetime as dt
import os
import re
import statistics as st
import struct
import sys
import unicodedata
import xml.etree.ElementTree as ET

RAIZ = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RAIZ)

TOLERANCIA_S = 120        # lo que se puede apartar una vaca de la diferencia de reloj común
DURACION_S = 45           # hasta acá la duración «coincide»
BUSCAR_H = 6              # diferencia de reloj máxima que se prueba
MIN_COINCIDENCIAS = 4     # con menos vacas no se afirma nada
META = 0.8                # parte de las mediciones con RP que hay que encontrar
_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


# --------------------------------------------------------------------------- el archivo del VPR
def leer_medicion(hexa: str) -> dict:
    """RP, duración del registro y cuándo estuvo puesta la unidad (segundos desde que empezó a grabar). El formato es el que lee el CRM:
    34 bytes de cabecera y dos canales de pares (milisegundos, kPa); después las marcas y el RP escrito en el equipo."""
    b = bytes.fromhex("".join(hexa.split()))
    if len(b) < 34:
        raise ValueError("la medición está vacía")
    n, n2, marcas = struct.unpack_from(">III", b, 18)
    if not n or n != n2 or 34 + n * 16 > len(b) or marcas > 1000:
        raise ValueError("tiene un formato que no conozco")
    pares = struct.unpack_from(f">{n * 2}f", b, 34)
    suma, cuenta = {}, {}
    for ms, kpa in zip(pares[::2], pares[1::2]):
        if not 0 <= ms < 4 * 3600e3 or not abs(kpa) <= 110:
            raise ValueError("tiene valores imposibles")
        k = int(ms // 500)
        suma[k], cuenta[k] = suma.get(k, 0) + kpa, cuenta.get(k, 0) + 1
    vacio, previo = [], 0.0
    for k in range(max(suma) + 1):
        previo = suma[k] / cuenta[k] if k in suma else previo
        vacio.append(previo)
    p = 34 + n * 16
    for _ in range(marcas):
        if p + 4 > len(b):
            break
        largo = struct.unpack_from(">I", b, p)[0]
        if largo > 200 or p + 17 + largo > len(b):
            break
        p += 17 + largo
    rp = "".join(chr(c) for c in b[p:].split(b"\0")[0] if 31 < c < 127).strip()[:20]
    # Puesta: más de 10 kPa durante 5 s. Un corte de menos de 3 s no es una salida.
    tramos, i = [], 0
    while i < len(vacio):
        if vacio[i] <= 10:
            i += 1
            continue
        j = i
        while j < len(vacio) and vacio[j] > 10:
            j += 1
        if tramos and i - tramos[-1][1] < 6:
            tramos[-1][1] = j
        else:
            tramos.append([i, j])
        i = j
    puesta = [t for t in tramos if t[1] - t[0] >= 10]
    return {"rp": rp, "largo": len(vacio) / 2, "pone": puesta[0][0] / 2 if puesta else None,
            "saca": puesta[-1][1] / 2 if puesta else None}


def leer_vpr(ruta: str) -> dict:
    """{'tambo', 'mediciones': [{n, rp, pone, saca, cortada}]} con `pone` y `saca` en la hora del VPR."""
    raiz = ET.parse(ruta).getroot()
    if raiz.tag != "cfgsession":
        raise ValueError("Ese archivo no es una sesión del VPR.")
    nombre = next((p.findtext("value") or "" for p in raiz.iter("farmprop") if p.get("name") == "farm"), "")
    salida = []
    for paso in raiz.iter("teststep"):
        if (paso.findtext("testtype") or "").strip() != "longvacuum":
            continue
        for r in paso.findall("measrec"):
            datos = (r.findtext("measdata") or "").strip()
            if not datos:
                continue
            m = {"n": len(salida) + 1, "rp": "", "pone": None, "saca": None, "cortada": False, "error": ""}
            salida.append(m)
            try:
                x = leer_medicion(datos)
                guardada = dt.datetime.strptime((r.get("savedatetime") or "")[:19], "%Y-%m-%dT%H:%M:%S")
            except (ValueError, struct.error) as e:
                m["error"] = str(e)
                continue
            m["rp"] = x["rp"]
            if x["pone"] is None:
                m["error"] = "la unidad no llegó a colocarse"
                continue
            arranque = guardada - dt.timedelta(seconds=x["largo"])
            m["pone"], m["saca"] = (arranque + dt.timedelta(seconds=x[k]) for k in ("pone", "saca"))
            m["cortada"] = x["pone"] < 1       # empezó a grabar con la unidad ya puesta: la colocación fue antes
    return {"tambo": nombre.strip(), "mediciones": salida}


# --------------------------------------------------------------------------- el cruce (puro)
def _rp(valor):
    t = str(valor or "").strip()
    return int(t) if re.fullmatch(r"[0-9]{1,9}", t) and int(t) else None


def _falta(m: dict, o: dict):
    """Segundos que hay que sumarle al reloj del VPR para llegar al de DelPro, según este par. Una medición cortada se compara por
    el retiro; None si no se puede."""
    if m["cortada"]:
        return (o["fin"] - m["saca"]).total_seconds() if o["fin"] else None
    return (o["inicio"] - m["pone"]).total_seconds()


def diferencia_de_reloj(mediciones: list, ordenos: list) -> dict:
    """La diferencia que explica más vacas a la vez, y cuántas explicaría la mejor de las otras (a más de 10 minutos)."""
    pares = []
    for m in mediciones:
        rp = _rp(m["rp"])
        for o in ordenos if m["pone"] and rp else ():
            d = _falta(m, o) if o["rp"] == rp else None
            if d is not None and abs(d) <= BUSCAR_H * 3600:
                pares.append((d, m["n"]))

    def de(centro):
        cerca = {}
        for d, n in pares:
            if abs(d - centro) <= TOLERANCIA_S and (n not in cerca or abs(d - centro) < abs(cerca[n] - centro)):
                cerca[n] = d
        return cerca
    if not pares:
        return {"segundos": None, "vacas": 0, "segunda": 0}
    centro, cerca = max(((c, de(c)) for c, _ in pares), key=lambda x: (len(x[1]), -sum(abs(d - x[0]) for d in x[1].values())))
    medio = st.median(cerca.values())
    segunda = max((len(de(c)) for c, _ in pares if abs(c - medio) > 600), default=0)
    return {"segundos": medio, "vacas": len(cerca), "segunda": segunda}


def cruzar(mediciones: list, ordenos: list) -> dict:
    reloj = diferencia_de_reloj(mediciones, ordenos)
    seguro = reloj["vacas"] >= MIN_COINCIDENCIAS and reloj["segunda"] <= reloj["vacas"] / 2
    filas = []
    for m in mediciones:
        f = {"m": m, "ordeno": None, "aparte": None, "dur_vpr": None, "dur_igual": None, "posibles": [], "nota": m["error"]}
        filas.append(f)
        if not m["pone"] or not seguro:
            continue
        f["dur_vpr"] = (m["saca"] - m["pone"]).total_seconds()
        rp, cerca = _rp(m["rp"]), []
        for o in ordenos:
            d = _falta(m, o)
            if d is not None and abs(d - reloj["segundos"]) <= TOLERANCIA_S:
                cerca.append((abs(d - reloj["segundos"]), d - reloj["segundos"], o))
        cerca.sort(key=lambda x: x[0])
        suyo = next((c for c in cerca if rp and c[2]["rp"] == rp), None)
        if suyo:
            f["aparte"], f["ordeno"] = suyo[1], suyo[2]
            if suyo[2]["fin"] and not m["cortada"]:
                f["dur_igual"] = abs((suyo[2]["fin"] - suyo[2]["inicio"]).total_seconds() - f["dur_vpr"]) <= DURACION_S
            continue
        # Sin su RP a esa hora: se proponen los ordeños de esa hora que además duraron lo mismo. Los confirma una persona.
        if not m["cortada"]:
            f["posibles"] = [o for _, _, o in cerca if o["fin"]
                             and abs((o["fin"] - o["inicio"]).total_seconds() - f["dur_vpr"]) <= DURACION_S]
        if rp:
            f["nota"] = ("DelPro tiene ordeños de ese RP, pero no a esa hora" if any(o["rp"] == rp for o in ordenos)
                         else "DelPro no tiene ningún ordeño de ese RP ese día")
        else:
            f["nota"] = "sin RP en el VPR"
    con_rp = [f for f in filas if _rp(f["m"]["rp"]) and f["m"]["pone"]]
    halladas = sum(1 for f in con_rp if f["ordeno"])
    return {"reloj": reloj, "seguro": seguro, "filas": filas, "con_rp": len(con_rp), "halladas": halladas,
            "sirve": bool(seguro and con_rp and halladas / len(con_rp) >= META)}


# --------------------------------------------------------------------------- DelPro
def sql_ordenos(desde: dt.datetime, hasta: dt.datetime) -> str:
    """Los ordeños de toda la sala entre dos horas. Los tramos de flujo vienen ×100 (ver `salas.convencional.sql_unidades`)."""
    from sala_convencional import _FIN_REAL
    return f"""
        SELECT b.Number AS rp, y.BeginTime AS inicio, {_FIN_REAL} AS fin, ex.MPCNo AS puesto, y.TotalYield AS kg,
               ex.PeakFlow AS pico, ex.FlowZerotoFifteen * 0.01 AS f15, ex.FlowFifteentoThirty * 0.01 AS f30,
               ex.FlowThirtyToSixty * 0.01 AS f60, ex.FlowSixtyTo120 * 0.01 AS f120, ex.TakeOffFlow AS retiro,
               ex.Slips AS deslizamientos, ex.KickOffs AS patadas, ex.NoOfReattaches AS recolocaciones
        FROM SessionMilkYield y
        JOIN SessionMilkYieldEx ex ON ex.OID = y.OID
        LEFT JOIN BasicAnimal b ON b.OID = y.BasicAnimal
        WHERE y.BeginTime >= '{desde:%Y-%m-%dT%H:%M:%S}' AND y.BeginTime < '{hasta:%Y-%m-%dT%H:%M:%S}'
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)"""


def _momento(v):
    return v if v is None or isinstance(v, dt.datetime) else dt.datetime.fromisoformat(str(v))


def traer(tambo: str, mediciones: list) -> tuple:
    import db
    horas = [m["pone"] for m in mediciones if m["pone"]]
    margen = dt.timedelta(hours=BUSCAR_H + 1)
    r = db.run_query(sql_ordenos(min(horas) - margen, max(horas) + margen), tambo=tambo, max_rows=20000)
    if r["truncated"]:
        raise RuntimeError("DelPro devolvió más ordeños de los que se pueden leer.")
    ordenos = [dict(zip(r["columns"], f)) for f in r["rows"]]
    for o in ordenos:
        o["inicio"], o["fin"] = _momento(o["inicio"]), _momento(o["fin"])
    ultimo = db.run_query("SELECT MAX(BeginTime) AS ultimo FROM SessionMilkYield WHERE BeginTime < DATEADD(day, 1, GETDATE())",
                          tambo=tambo)["rows"]
    return [o for o in ordenos if o["inicio"]], _momento(ultimo[0][0]) if ultimo else None


def _llano(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFD", str(s).lower()))


def elegir_tambo(del_archivo: str, pedido: str, tambos_: list):
    """El id pedido, o el único tambo cuyo nombre coincide con el del archivo. None si hay que preguntar."""
    if pedido:
        return next((i for i, n in tambos_ if pedido.lower() == i.lower() or _llano(pedido) == _llano(n)), None)
    igual = [i for i, n in tambos_ if _llano(del_archivo) and _llano(n).startswith(_llano(del_archivo))]
    return igual[0] if len(igual) == 1 else None


# --------------------------------------------------------------------------- informe
def _n(v, dec=1) -> str:
    return "—" if v is None else f"{float(v):.{dec}f}".replace(".", ",")


def _min(s) -> str:
    return "—" if s is None else f"{int(round(s)) // 60}:{int(round(s)) % 60:02d}"


def _reloj(s: float) -> str:
    h, m = divmod(int(round(abs(s) / 60)), 60)
    return f"{h} h {m:02d} min " + ("más" if s < 0 else "menos")


def informe(vpr: dict, res: dict, unidad=lambda p: p, ultimo=None) -> str:
    ms = vpr["mediciones"]
    t = [f"Mediciones del VPR: {len(ms)}. Con RP y usables: {res['con_rp']}."]
    horas = [m["saca"] for m in ms if m["saca"]]
    if ultimo:
        t.append(f"Último ordeño en la base: {_DIAS[ultimo.weekday()]} {ultimo:%d/%m/%Y %H:%M}.")
    if ultimo and horas and ultimo < min(horas) - dt.timedelta(hours=BUSCAR_H):
        return "\n".join(t + ["", "LA BASE NO LLEGA AL DÍA DEL CHEQUEO. Hay que repetir la prueba con una base más nueva."])
    r = res["reloj"]
    if r["segundos"] is None:
        return "\n".join(t + ["", "NO SE PUDO CRUZAR: DelPro no tiene ordeños de esos RP cerca de esas horas. ¿Es el tambo correcto?"])
    t.append(f"Reloj: el VPR marca {_reloj(r['segundos'])} que DelPro. Lo explican {r['vacas']} vacas; la segunda mejor diferencia, {r['segunda']}.")
    if not res["seguro"]:
        return "\n".join(t + ["", "NO ALCANZA PARA AFIRMAR NADA: muy pocas vacas coinciden con una misma diferencia de reloj."])
    t += ["", "Med.  RP      Hora    Unidad  Puesto  Aparte  Dura VPR/DelPro  Kg     Pico  Flujo 0-15/15-30/30-60/60-120  Retiro  Desl/Pat/Recol"]
    for f in res["filas"]:
        m, o = f["m"], f["ordeno"]
        cab = f"{m['n']:>3}   {m['rp'] or '—':<7} "
        if not o:
            posibles = "; ".join(f"RP {p['rp'] or 'sin identificar'} en el puesto {p['puesto']}" for p in f["posibles"][:4])
            t.append(cab + f["nota"] + (f". Mismo momento y duración: {posibles}" if posibles else ""))
            continue
        dur = (o["fin"] - o["inicio"]).total_seconds() if o["fin"] else None
        marca = {True: "igual", False: "DISTINTA", None: ""}[f["dur_igual"]]
        t.append(cab + f"{o['inicio']:%H:%M}   {unidad(o['puesto']):<6}  {o['puesto']:<6}  {f['aparte']:+5.0f} s  "
                 f"{_min(f['dur_vpr'])}/{_min(dur)} {marca:<8} {_n(o['kg']):<6} {_n(o['pico']):<5} "
                 f"{' / '.join(_n(o[k]) for k in ('f15', 'f30', 'f60', 'f120')):<30} {_n(o['retiro']):<7} "
                 f"{o['deslizamientos']}/{o['patadas']}/{o['recolocaciones']}")
    comparadas = [f["dur_igual"] for f in res["filas"] if f["dur_igual"] is not None]
    t += ["", f"ENCONTRADAS: {res['halladas']} de {res['con_rp']} vacas con RP. Duración parecida en {sum(comparadas)} de {len(comparadas)}.",
          "RESULTADO: " + ("el cruce sirve, se puede seguir con la conexión." if res["sirve"] else
                           "no llega a 8 de cada 10. Conviene anotar la unidad en el CRM al medir.")]
    return "\n".join(t)


def main(argv: list) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not argv or len(argv) > 2:
        print("Uso: probar_cruce_vpr.py <archivo.xml del VPR> [tambo]")
        return 2
    try:
        vpr = leer_vpr(argv[0])
    except (OSError, ValueError, ET.ParseError) as e:
        print(f"No se pudo leer el archivo del VPR: {e}")
        return 2
    if not any(m["pone"] for m in vpr["mediciones"]):
        print("El archivo no trae ninguna medición con la unidad puesta.")
        return 2
    import tambos
    todos = [(i, tambos.nombre_de(i)) for i in tambos.ids()]
    tambo = elegir_tambo(vpr["tambo"], argv[1] if len(argv) > 1 else "", todos)
    if not tambo:
        print(f"No sé qué tambo es «{argv[1] if len(argv) > 1 else vpr['tambo']}». Repetí el comando con uno de estos al final:")
        print("\n".join(f"  {i}   ({n})" for i, n in todos))
        return 2
    if tambos.tipo_sala(tambo) != "convencional":
        print("Por ahora la prueba es solo para salas convencionales.")
        return 2
    print(f"Tambo: {tambos.nombre_de(tambo)}. Leyendo DelPro…")
    try:
        ordenos, ultimo = traer(tambo, vpr["mediciones"])
    except Exception as e:
        print(f"No se pudo leer DelPro: {type(e).__name__}: {e}")
        return 1
    import sala_convencional
    import unidades
    por_lado = sala_convencional.configuracion(tambo)["puestos_por_lado"]
    texto = informe(vpr, cruzar(vpr["mediciones"], ordenos), lambda p: unidades.unidad_de(p, True, por_lado) if p else "—", ultimo)
    dia = min(m["pone"] for m in vpr["mediciones"] if m["pone"])
    texto = f"Cruce del VPR con DelPro. {tambos.nombre_de(tambo)}, {_DIAS[dia.weekday()]} {dia:%d/%m/%Y}\n\n{texto}\n"
    print("\n" + texto)
    salida = os.path.join(RAIZ, f"cruce_vpr_{dia:%Y-%m-%d}.txt")
    with open(salida, "w", encoding="utf-8-sig") as f:
        f.write(texto)
    print(f"Guardado en {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
