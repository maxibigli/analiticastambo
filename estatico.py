# -*- coding: utf-8 -*-
"""El chequeo estático: con el equipo en marcha y sin vacas, lo que dan la bomba, el regulador, las líneas y los pulsadores.

Se carga a mano: el archivo del VPR trae esos pasos vacíos. Las pruebas, los límites y la norma que se cita en cada uno son los del chequeo
del CRM (`public/chequeo/calc.js`, `STATIC` y `statics`); el texto de la ISO 5707 no se leyó acá. Un cambio se hace en los dos lados.
Lo que queda vacío no se juzga. Se guarda lo medido y las cuentas se hacen al leer, en la tabla `estatico` de `chequeos.db`."""
from __future__ import annotations

import datetime as dt
import json
import math

import chequeo_maquina as cm

MAX_PULSADORES = 200
# Para un chequeo del VPR vale el estático más cercano, hasta tantos días antes o después.
DIAS_ANTES, DIAS_DESPUES = 90, 30
PULSADO = ("f", "ra", "rb", "b", "d")


def _n(x) -> str:
    return f"{math.floor(x * 10 + 0.5) / 10:g}".replace(".", ",") if abs(x) < 100000 else f"{x:.0f}"


def reserva_minima(unidades, corta_solo: bool):
    """Reserva efectiva mínima, L/min, según las unidades y si los colectores cortan solos el aire al caerse."""
    return None if not unidades else (200 if corta_solo else 400) + 30 * min(unidades, 10) + 10 * max(0, unidades - 10)


def _hasta(maximo, estricto=False):
    return lambda v, d: v < maximo if estricto else v <= maximo


def _contra(de, tope, falta):
    """Un límite que depende de otro valor: `tope(otro)`; si el otro no está se dice en palabras (`falta`) y no se juzga."""
    return (lambda d: falta if d.get(de) is None else f"hasta {_n(tope(d[de]))}"), (lambda v, d: None if d.get(de) is None else v <= tope(d[de]))


_regulacion = _contra("resm", lambda m: max(35, m * 0.1), "35 o 10 % de la manual")
_fuga_regulador = _contra("resm", lambda m: max(35, m * 0.05), "35 o 5 % de la manual")
_fuga_vacio = _contra("pump", lambda b: b * 0.05, "5 % de la bomba")
_fuga_leche = _contra("unidades", lambda u: 10 + 2 * u, "10 más 2 por unidad")
# (clave, prueba, unidad, límite en palabras (texto o función), cumple (valor, datos) → True | False | None, norma, qué hacer)
PRUEBAS = (
    ("vtrab", "Vacío de trabajo en el recibidor", "kPa", lambda d: "nominal ± 2" if d["nominal"] is None else f"{_n(d['nominal'])} ± 2",
     lambda v, d: None if d["nominal"] is None else abs(v - d["nominal"]) <= 2, "ISO 5707, 5.2.1", "Regular el vacío de trabajo al valor nominal."),
    ("gauge", "Lectura del vacuómetro del tambo", "kPa", lambda d: "medido ± 1" if d.get("vtrab") is None else f"{_n(d['vtrab'])} ± 1", lambda v, d: None if d.get("vtrab") is None else abs(v - d["vtrab"]) <= 1,
     "Referencia de trabajo", "Cambiar o calibrar el vacuómetro."),
    ("sens", "Sensibilidad del regulador", "kPa", "hasta 1", _hasta(1), "ISO 5707, 5.2.2", "Limpiar y hacer el servicio del regulador."),
    ("fall", "Caída al abrir una unidad", "kPa", "menos de 2", _hasta(2, True), "ISO 5707, 5.2.4", "Revisar el regulador y la reserva efectiva."),
    ("shoot", "Sobrepaso al cerrarla", "kPa", "menos de 2", _hasta(2, True), "ISO 5707, 5.2.4", "Revisar la respuesta del regulador."),
    ("resm", "Reserva manual", "L/min", "", lambda v, d: None, "", ""),
    ("rese", "Reserva efectiva", "L/min", lambda d: "según unidades" if d["minima"] is None else f"al menos {_n(d['minima'])}",
     lambda v, d: None if d["minima"] is None else v >= d["minima"], "ISO 5707, tabla A.1",
     "Buscar fugas y revisar el rendimiento de la bomba; si todo está bien, la bomba queda chica para las unidades que hay."),
    ("loss", "Pérdida de regulación (manual menos efectiva)", "L/min", *_regulacion, "ISO 5707, 5.2.3", "Revisar el regulador: está dejando entrar aire cuando no hace falta."),
    ("rleak", "Fuga del regulador", "L/min", *_fuga_regulador, "ISO 5707, 5.4.1", "Hacer el servicio del regulador."),
    ("pump", "Caudal de la bomba de vacío", "L/min", "", lambda v, d: None, "", ""),
    ("vleak", "Fuga en las líneas de vacío", "L/min", *_fuga_vacio, "ISO 5707, 5.9", "Buscar y sellar las entradas de aire de las líneas de vacío."),
    ("mleak", "Fuga en el sistema de leche", "L/min", *_fuga_leche, "ISO 5707, 7.3", "Revisar juntas, uniones y válvulas de la línea de leche."),
    ("drs", "Diferencia entre recibidor y regulador", "kPa", "hasta 1", _hasta(1), "ISO 5707, 5.6.2", "Revisar la cañería entre el recibidor y el regulador."),
    ("drp", "Diferencia entre recibidor y bomba", "kPa", "hasta 3", _hasta(3), "ISO 5707, 5.6.2", "Revisar diámetro y obstrucciones de la cañería principal."),
    ("dpl", "Diferencia entre recibidor y pulsado (fase b)", "kPa", "hasta 2", _hasta(2), "ISO 5707, 6.2", "Limpiar la línea de pulsado y revisar su diámetro."),
    ("air", "Entrada de aire por colector", "L/min", "4 a 12", lambda v, d: 4 <= v <= 12, "ISO 5707, 8.6", "Destapar o cambiar las entradas de aire de los colectores."),
    ("cleak", "Fuga por grupo de ordeñe", "L/min", "hasta 2", _hasta(2), "ISO 5707, 8.6", "Revisar las válvulas de corte y las gomas de los grupos."),
)
_EN_PALABRAS = ("nominal ± 2", "medido ± 1", "según unidades", "35 o 10 % de la manual", "35 o 5 % de la manual", "5 % de la bomba", "10 más 2 por unidad")
CALCULADAS = ("loss",)          # salen de otras: no se cargan


def calcular(datos: dict) -> dict:
    """Cada prueba con su límite y si cumple (`estado`: «ok», «mal» o None), los pulsadores y lo que hay que corregir."""
    m = dict(datos["medidas"])
    if m.get("resm") is not None and m.get("rese") is not None:
        m["loss"] = round(m["resm"] - m["rese"], 1)
    d = {**m, "nominal": datos["nominal"], "unidades": datos["unidades"], "minima": reserva_minima(datos["unidades"], datos["corta_solo"])}
    pruebas, hallazgos = [], []
    for k, titulo, unidad, limite, cumple, norma, accion in PRUEBAS:
        v, lim = m.get(k), limite(d) if callable(limite) else limite
        # El límite va con su unidad, salvo cuando falta el dato del que sale: ahí es una regla en palabras.
        lim = f"{lim} {unidad}" if lim and lim not in _EN_PALABRAS else lim
        bien = None if v is None else cumple(v, d)
        pruebas.append({"clave": k, "titulo": titulo, "unidad": unidad, "valor": v, "limite": lim, "norma": norma, "calculada": k in CALCULADAS,
                        "estado": None if bien is None else "ok" if bien else "mal"})
        if bien is False:
            hallazgos.append({"titulo": titulo, "texto": f"Dio {_n(v)} {unidad}; el límite es {lim} ({norma}).", "accion": accion})
    # Pulsadores: frecuencia ±5 % de la nominal, relación ±5 puntos de la nominal y entre los dos lados, fase b ≥ 30 % y fase d ≥ 150 ms.
    ppm, rel, pulsadores = datos["ppm"], datos["relacion"], []
    for p in datos["pulsadores"]:
        x = {k: p.get(k) for k in PULSADO}
        mal = []
        if x["f"] is not None and ppm is not None and abs(x["f"] - ppm) > ppm * 0.05:
            mal.append("f")
        mal += [k for k in ("ra", "rb") if x[k] is not None and rel is not None and abs(x[k] - rel) > 5]
        if x["ra"] is not None and x["rb"] is not None and abs(x["ra"] - x["rb"]) > 5:
            mal = list(dict.fromkeys([*mal, "ra", "rb"]))
        mal += [k for k, minimo in (("b", 30), ("d", 150)) if x[k] is not None and x[k] < minimo]
        juzga = any(x[k] is not None for k in ("b", "d")) or x["f"] is not None and ppm is not None or any(x[k] is not None and rel is not None for k in ("ra", "rb")) \
            or x["ra"] is not None and x["rb"] is not None
        pulsadores.append({"n": p["n"], **x, "mal": mal, "estado": "mal" if mal else "ok" if juzga else None})
    malos = [p["n"] for p in pulsadores if p["mal"]]
    if malos:
        hallazgos.append({"titulo": "Pulsado", "texto": f"Fuera de los límites en {len(malos)} de {len(pulsadores)}: {', '.join(map(str, malos))}.",
                          "accion": "Hacer el servicio de esos pulsadores (membranas, filtros y mangueras) y volver a medirlos."})
    estados = [x["estado"] for x in (*pruebas, *pulsadores)]
    return {"pruebas": pruebas, "pulsadores": pulsadores, "hallazgos": hallazgos, "juzgadas": sum(1 for e in estados if e),
            "estado": "mal" if "mal" in estados else "ok" if "ok" in estados else None}


# --------------------------------------------------------------------------- lo que llega de la pantalla
def _numero(x, que: str, desde=0, hasta=100000):
    if x is None or x == "":
        return None
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not desde <= x <= hasta:
        raise cm.ChequeoError(f"{que}: poné un número de {desde} a {hasta}.")
    return x


def validar(c) -> dict:
    if not isinstance(c, dict):
        raise cm.ChequeoError("No llegaron los datos.")
    medidas, unidades, pulsadores = c.get("medidas") or {}, _numero(c.get("unidades"), "Unidades", 1, 200), c.get("pulsadores") or []
    if not isinstance(medidas, dict) or not isinstance(pulsadores, list) or len(pulsadores) > MAX_PULSADORES:
        raise cm.ChequeoError("No se entienden los datos.")
    if unidades is not None and unidades != int(unidades):
        raise cm.ChequeoError("Las unidades tienen que ser un número entero.")
    res = {"nominal": _numero(c.get("nominal"), "Vacío nominal", 20, 70), "unidades": unidades, "corta_solo": c.get("corta_solo") is True,
           "ppm": _numero(c.get("ppm"), "Frecuencia nominal", 30, 200), "relacion": _numero(c.get("relacion"), "Relación nominal", 30, 90),
           "medidas": {k: _numero(medidas.get(k), titulo, hasta=100 if unidad == "kPa" else 100000) for k, titulo, unidad, *_ in PRUEBAS if k not in CALCULADAS}, "pulsadores": []}
    vistos = set()
    for p in pulsadores:
        if not isinstance(p, dict) or type(p.get("n")) is not int or not 1 <= p["n"] <= 200 or p["n"] in vistos:
            raise cm.ChequeoError("Cada pulsador va una sola vez, con su número de unidad.")
        vistos.add(p["n"])
        x = {k: _numero(p.get(k), f"Pulsador {p['n']}", hasta={"f": 200, "d": 2000}.get(k, 100)) for k in PULSADO}
        if any(v is not None for v in x.values()):
            res["pulsadores"].append({"n": p["n"], **x})
    res["pulsadores"].sort(key=lambda p: p["n"])
    return res


# --------------------------------------------------------------------------- guardado
def guardar(tambo: str, c, usuario: str, id_=None) -> int:
    """Uno nuevo, o el `id_` corregido."""
    datos = validar(c)
    if all(v is None for v in datos["medidas"].values()) and not datos["pulsadores"]:
        raise cm.ChequeoError("Cargá al menos una medición.")
    try:
        dia = dt.date.fromisoformat(str(c.get("dia")))
    except ValueError:
        raise cm.ChequeoError("La fecha no es válida.") from None
    if not dt.date(2000, 1, 1) <= dia <= dt.date.today() + dt.timedelta(days=1):
        raise cm.ChequeoError("La fecha no puede ser futura.")
    valores = (dia.isoformat(), json.dumps(datos), str(c.get("nota") or "").strip()[:4000])
    with cm._lock, cm._con() as con:
        if id_ is not None:
            _fila(con, tambo, id_)
            con.execute("UPDATE estatico SET dia = ?, datos = ?, nota = ? WHERE id = ?", (*valores, id_))
            return id_
        return con.execute("INSERT INTO estatico (dia, datos, nota, tambo, cargado_en, cargado_por) VALUES (?, ?, ?, ?, ?, ?)",
                           (*valores, tambo, cm._ahora(), usuario)).lastrowid


def _fila(con, tambo: str, id_):
    fila = con.execute("SELECT * FROM estatico WHERE id = ? AND tambo = ?", (id_, tambo)).fetchone()
    if fila is None:
        raise LookupError("Ese chequeo estático no existe.")
    return fila


def _armado(fila) -> dict:
    datos = json.loads(fila["datos"])
    return {**{k: fila[k] for k in ("id", "dia", "nota", "cargado_en", "cargado_por", "anulado_en")}, "datos": datos, **calcular(datos)}


def listar(tambo: str) -> list:
    with cm._con() as con:
        return [_armado(f) for f in con.execute("SELECT * FROM estatico WHERE tambo = ? ORDER BY dia DESC, id DESC", (tambo,))]


def anular(tambo: str, id_, volver: bool = False) -> None:
    with cm._lock, cm._con() as con:
        con.execute("UPDATE estatico SET anulado_en = ? WHERE id = ?", (None if volver else cm._ahora(), _fila(con, tambo, id_)["id"]))


def cercano(tambo: str, dia: str):
    """El estático que corresponde a un chequeo del VPR de ese día: el más cercano que no esté anulado, o None."""
    d = dt.date.fromisoformat(dia)
    with cm._con() as con:
        filas = con.execute("SELECT * FROM estatico WHERE tambo = ? AND anulado_en IS NULL AND dia BETWEEN ? AND ?",
                            (tambo, (d - dt.timedelta(days=DIAS_ANTES)).isoformat(), (d + dt.timedelta(days=DIAS_DESPUES)).isoformat())).fetchall()
    return _armado(min(filas, key=lambda f: (abs((dt.date.fromisoformat(f["dia"]) - d).days), -f["id"]))) if filas else None
