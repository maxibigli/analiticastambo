# -*- coding: utf-8 -*-
"""El chequeo estático: con el equipo en marcha y sin vacas, lo que dan la bomba, el regulador, las líneas y los pulsadores; y las pruebas
con agua: el ordeño simulado, los medidores de leche y el lavado.

Se carga a mano: el archivo del VPR trae esos pasos vacíos. Las pruebas, los límites y la norma que se cita en cada uno son los del chequeo
del CRM (`public/chequeo/calc.js`, `STATIC`, `statics` y `water`); el texto de la ISO 5707 no se leyó acá. Un cambio se hace en los dos lados.
Lo que queda vacío no se juzga. Se guarda lo medido y las cuentas se hacen al leer, en la tabla `estatico` de `chequeos.db`."""
from __future__ import annotations

import datetime as dt
import json
import math
import statistics

import chequeo_maquina as cm
import vpr

MAX_PULSADORES = 200
# Para un chequeo del VPR vale el estático más cercano, hasta tantos días antes o después.
DIAS_ANTES, DIAS_DESPUES = 90, 30
PULSADO = ("f", "ra", "rb", "b", "d")
AGUA, MEDIDOR = ("flow", "line", "claw"), ("real", "read")      # caudal, vacío en la línea y en el colector; pesado y leído
CAIDA_DE_MAS = 3        # kPa por encima de la caída típica: esa unidad frena el paso
# (clave, control, unidad, referencia en palabras, estado del valor, qué hacer, máximo que se acepta al cargar)
LAVADO = (
    ("tini", "Temperatura del agua al empezar el lavado", "°C", "71 a 77 °C", lambda v: "ok" if 71 <= v <= 77 else "at" if 65 <= v <= 85 else "mal",
     "Ajustar la temperatura del termotanque o el termostato a lo que pide el detergente.", 100),
    ("tfin", "Temperatura al terminar de circular", "°C", "al menos 49 °C", lambda v: "ok" if v >= 49 else "at" if v >= 43 else "mal",
     "Acortar la circulación o subir la temperatura de arranque para que el agua no se enfríe de más.", 100),
    ("tmin", "Tiempo de circulación", "min", "según el producto", lambda v: None, "", 120),
    ("vol", "Agua por unidad en cada ciclo", "L", "según el equipo", lambda v: None, "", 200),
    ("alk", "pH de la solución alcalina", "", "según el producto", lambda v: None, "", 14),
    ("acid", "pH de la solución ácida", "", "según el producto", lambda v: None, "", 14),
    ("hard", "Dureza del agua", "ppm", "define la dosis", lambda v: None, "", 5000),
)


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
# El rango de cada prueba en números, para dibujar su vúmetro: (desde, hasta), None = sin límite de ese lado. Tiene que decir lo mismo que `cumple`
# (`tests/test_estatico.py` compara los dos). En «menos de» el borde ya no cumple: en el dibujo no se nota.
_RANGOS = {
    "vtrab": lambda d: (d["nominal"] - 2, d["nominal"] + 2), "gauge": lambda d: (d["vtrab"] - 1, d["vtrab"] + 1), "rese": lambda d: (d["minima"], None),
    "loss": lambda d: (None, max(35, d["resm"] * 0.1)), "rleak": lambda d: (None, max(35, d["resm"] * 0.05)), "vleak": lambda d: (None, d["pump"] * 0.05), "mleak": lambda d: (None, 10 + 2 * d["unidades"]),
    **{k: lambda d, m=m: (None, m) for k, m in (("sens", 1), ("fall", 2), ("shoot", 2), ("drs", 1), ("drp", 3), ("dpl", 2), ("cleak", 2))}, "air": lambda d: (4, 12),
}
_BANDAS_LAVADO = {"tini": (65, 71, 77, 85), "tfin": (43, 49, None, None)}          # [atención desde, bien desde, bien hasta, atención hasta]
CALCULADAS = ("loss",)          # salen de otras: no se cargan


def _peor(estados):
    return next((e for e in ("mal", "at", "ok") if e in estados), None)


def _con_agua(datos: dict) -> tuple:
    """(ordeño simulado, medidores, lavado, hallazgos). Lo cargado antes de la 2.32 no trae estas partes."""
    agua, medidores, hallazgos, tol = [], [], [], datos.get("tolerancia")
    for x in datos.get("agua") or []:
        caida = None if x["line"] is None or x["claw"] is None else round(x["line"] - x["claw"], 1)
        agua.append({**x, "caida": caida, "de_mas": False, "estado": None if x["claw"] is None else vpr.estado("vacio", x["claw"])})
    for x in datos.get("medidores") or []:
        error = None if not x["real"] or x["read"] is None else round((x["read"] - x["real"]) / x["real"] * 100, 1)
        medidores.append({**x, "error": error, "estado": None if error is None or tol is None else "ok" if abs(error) <= tol else "mal"})
    fuera = [x for x in agua if x["estado"] in ("at", "mal")]
    if fuera:
        hallazgos.append({"titulo": "Vacío en el colector con agua", "estado": _peor([x["estado"] for x in fuera]), "texto": f"Fuera de 32 a 42 kPa: {', '.join(str(x['n']) for x in fuera)}.",
                          "accion": "Revisar mangueras, medidor y conexiones de esas unidades, y repetir la prueba.", "por_unidad": True, "clave": "agua"})
    caidas = [x["caida"] for x in agua if x["caida"] is not None]
    if len(caidas) > 2:
        tipica = statistics.median(caidas)
        for x in agua:
            x["de_mas"] = x["caida"] is not None and x["caida"] - tipica > CAIDA_DE_MAS
        if any(x["de_mas"] for x in agua):
            hallazgos.append({"titulo": "Unidades con más caída que el resto", "estado": "at", "accion": "Comparar esas unidades con una buena: algo frena el paso (manguera, medidor o filtro).", "por_unidad": True, "clave": "caida",
                              "texto": f"Pierden más de {CAIDA_DE_MAS} kPa por encima de la caída típica ({_n(tipica)} kPa): {', '.join(str(x['n']) for x in agua if x['de_mas'])}."})
    malos = [x for x in medidores if x["estado"] == "mal"]
    if malos:
        lista = ", ".join(f"{x['n']} ({_n(x['error'])} %)" for x in malos)
        hallazgos.append({"titulo": "Medidores de leche", "estado": "mal", "texto": f"Error mayor a {_n(tol)} %: {lista}.",
                          "accion": "Limpiar y calibrar esos medidores.", "por_unidad": True, "clave": "medidores"})
    lavado = []
    for k, titulo, unidad, limite, juzgar, accion, _ in LAVADO:
        v = (datos.get("lavado") or {}).get(k)
        e = None if v is None else juzgar(v)
        lavado.append({"clave": k, "titulo": titulo, "unidad": unidad, "valor": v, "limite": limite, "estado": e, "bandas": _BANDAS_LAVADO.get(k) if e else None})
        if e in ("at", "mal"):
            hallazgos.append({"titulo": titulo, "estado": e, "texto": f"Dio {_n(v)} {unidad}; la referencia es {limite}.", "accion": accion, "por_unidad": False, "clave": k})
    return agua, medidores, lavado, hallazgos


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
        desde, hasta = _RANGOS[k](d) if bien is not None else (None, None)
        pruebas.append({"clave": k, "titulo": titulo, "unidad": unidad, "valor": v, "limite": lim, "norma": norma, "calculada": k in CALCULADAS,
                        "estado": None if bien is None else "ok" if bien else "mal", "bandas": None if bien is None else (desde, desde, hasta, hasta)})
        if bien is False:
            hallazgos.append({"titulo": titulo, "texto": f"Dio {_n(v)} {unidad}; el límite es {lim} ({norma}).", "accion": accion, "estado": "mal", "por_unidad": False, "clave": k})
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
                          "accion": "Hacer el servicio de esos pulsadores (membranas, filtros y mangueras) y volver a medirlos.", "estado": "mal", "por_unidad": True, "clave": "pulsadores"})
    agua, medidores, lavado, mas = _con_agua(datos)
    hallazgos = sorted(hallazgos + mas, key=lambda h: h["estado"] != "mal")
    estados = [x["estado"] for x in (*pruebas, *pulsadores, *agua, *medidores, *lavado)]
    return {"pruebas": pruebas, "pulsadores": pulsadores, "agua": agua, "medidores": medidores, "lavado": lavado, "hallazgos": hallazgos, "juzgadas": sum(1 for e in estados if e),
            "estado": _peor(estados)}


# --------------------------------------------------------------------------- lo que llega de la pantalla
def _numero(x, que: str, desde=0, hasta=100000):
    if x is None or x == "":
        return None
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not desde <= x <= hasta:
        raise cm.ChequeoError(f"{que}: poné un número de {desde} a {hasta}.")
    return x


def _filas(lista, que: str, campos: dict) -> list:
    """Las filas por unidad de una tabla: cada unidad una sola vez, sin las vacías. `campos`: {clave: máximo}."""
    if not isinstance(lista, list) or len(lista) > MAX_PULSADORES:
        raise cm.ChequeoError("No se entienden los datos.")
    res = {}
    for p in lista:
        if not isinstance(p, dict) or type(p.get("n")) is not int or not 1 <= p["n"] <= 200 or p["n"] in res:
            raise cm.ChequeoError(f"{que}: cada unidad va una sola vez, con su número.")
        res[p["n"]] = {"n": p["n"], **{k: _numero(p.get(k), f"{que} {p['n']}", hasta=m) for k, m in campos.items()}}
    return [x for _, x in sorted(res.items()) if any(x[k] is not None for k in campos)]


def validar(c) -> dict:
    if not isinstance(c, dict):
        raise cm.ChequeoError("No llegaron los datos.")
    medidas, unidades, lavado = c.get("medidas") or {}, _numero(c.get("unidades"), "Unidades", 1, 200), c.get("lavado") or {}
    if not isinstance(medidas, dict) or not isinstance(lavado, dict):
        raise cm.ChequeoError("No se entienden los datos.")
    if unidades is not None and unidades != int(unidades):
        raise cm.ChequeoError("Las unidades tienen que ser un número entero.")
    res = {"nominal": _numero(c.get("nominal"), "Vacío nominal", 20, 70), "unidades": unidades, "corta_solo": c.get("corta_solo") is True,
           "ppm": _numero(c.get("ppm"), "Frecuencia nominal", 30, 200), "relacion": _numero(c.get("relacion"), "Relación nominal", 30, 90),
           "medidas": {k: _numero(medidas.get(k), titulo, hasta=100 if unidad == "kPa" else 100000) for k, titulo, unidad, *_ in PRUEBAS if k not in CALCULADAS},
           "pulsadores": _filas(c.get("pulsadores") or [], "Pulsador", {"f": 200, "ra": 100, "rb": 100, "b": 100, "d": 2000}),
           "agua": _filas(c.get("agua") or [], "Ordeño con agua, unidad", {"flow": 50, "line": 100, "claw": 100}),
           "medidores": _filas(c.get("medidores") or [], "Medidor", {"real": 200, "read": 200}), "tolerancia": _numero(c.get("tolerancia"), "Tolerancia de los medidores", 0, 50),
           "lavado": {k: _numero(lavado.get(k), titulo, hasta=m) for k, titulo, *_, m in LAVADO}}
    return res


# --------------------------------------------------------------------------- guardado
def guardar(tambo: str, c, usuario: str, id_=None) -> int:
    """Uno nuevo, o el `id_` corregido."""
    datos = validar(c)
    if all(v is None for v in datos["medidas"].values()) and not (datos["pulsadores"] or datos["agua"] or datos["medidores"]) and all(v is None for v in datos["lavado"].values()):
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


POR_UNIDAD = (("pulsadores", "pulsador"), ("agua", "vacío con agua"), ("medidores", "medidor"))


def evolucion(tambo: str) -> list:
    """Los estáticos sin anular, del más viejo al más nuevo, para la solapa «Evolución»: cada control con su límite, y qué falló en cada unidad."""
    res = []
    for x in reversed(listar(tambo)):
        if x["anulado_en"]:
            continue
        partes, fallas = [x["pruebas"], x["lavado"]], {}
        for parte, nombre in POR_UNIDAD:
            partes.append(x[parte])
            for p in x[parte]:
                if p["estado"] in ("at", "mal") or p.get("de_mas"):
                    fallas.setdefault(p["n"], []).append(nombre)
        estados = [p["estado"] for parte in partes for p in parte]
        controles = [{**{k: p[k] for k in ("clave", "titulo", "unidad", "valor", "limite", "estado")}, "parte": parte}
                     for parte in ("pruebas", "lavado") for p in x[parte] if p["valor"] is not None]
        res.append({"id": x["id"], "dia": x["dia"], "nota": x["nota"], "estado": x["estado"], "juzgadas": x["juzgadas"],
                    "estados": {e: estados.count(e) for e in ("ok", "at", "mal")}, "controles": controles,
                    # Cuántas unidades se midieron de cada cosa y cuántas fallaron: sin ninguna medida no hay un cero que mostrar.
                    "unidades": {parte: {"medidas": len(x[parte]), "fallan": sum(nombre in f for f in fallas.values())} for parte, nombre in POR_UNIDAD if x[parte]},
                    "medidas_en": sorted({p["n"] for parte, _ in POR_UNIDAD for p in x[parte]}), "fallas": {str(n): f for n, f in sorted(fallas.items())}})
    return res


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
