# -*- coding: utf-8 -*-
"""Lo que midió el VPR un día contra TODOS los ordeños de las dos semanas de antes y de después. Cuentas puras, salvo `traer`.

  * `sala`: cada hallazgo con la medida de DelPro que más se le parece, antes y después, por turno y por sector de la fosa.
  * `unidades`: el puntaje de «Unidades» (`unidades.analizar`, con los pesos del tambo) antes y después, y cuáles se midieron.
  * `vacas`: cuántas veces le pasó lo mismo a cada vaca medida, su rodeo y días en leche de ese día, células y tratamientos.

El día del chequeo no entra ni antes ni después. «Después» arranca con 3 días completos. No se califica: DelPro mide otra cosa que el
VPR (flujo, no vacío) y no hay un límite confirmado para estas medidas; se muestra dónde pasa más, no si está bien o mal.

La bimodalidad es la de «Flujos de ordeño»: el flujo cae entre los 0-15 s y los 15-30 s. El estímulo no está: DelPro no lo registra acá."""
from __future__ import annotations

import collections
import datetime as dt

import chequeo_diagnostico
import comunes
import devolucion
import rutina
import unidades

DIAS = 14
MIN_DIAS_DESPUES = 3
MIN_ORDENOS = 30            # con menos, un turno o un sector no muestra número
MAX_FILAS = 300_000
MAX_TRABAJO = 28            # días después del chequeo hasta los que puede ser el trabajo: más lejos ya conviene otro chequeo
# (clave, título, medida del VPR con la que se compara, unidad)
MEDIDAS = (
    ("bimodal", "El flujo cae apenas arranca (bimodal)", "bimodal", "% de los ordeños"),
    ("bajo_arranque", "Tiempo con flujo bajo", "sobreordeno", "% del ordeño"),
    ("flujo_retiro", "Flujo al retirar la unidad", "sobreordeno", "kg/min"),
    ("deslizamientos", "Ordeños con deslizamientos", "caidas", "% de los ordeños"),
    ("patadas", "Ordeños con patadas", "caidas", "% de los ordeños"),
    ("recolocaciones", "Ordeños con recolocaciones", "caidas", "% de los ordeños"),
    ("flujo_pico", "Flujo pico", "vacio", "kg/min"),
)


def periodos(dia: dt.date, base_hasta: dt.datetime) -> dict:
    """{'antes': (desde, hasta), 'despues': (desde, hasta) o None}. El último día de la base está a medio cargar: no cuenta."""
    hasta = min(dia + dt.timedelta(days=DIAS), base_hasta.date() - dt.timedelta(days=1))
    desde = dia + dt.timedelta(days=1)
    return {"antes": (dia - dt.timedelta(days=DIAS), dia - dt.timedelta(days=1)),
            "despues": (desde, hasta) if (hasta - desde).days + 1 >= MIN_DIAS_DESPUES else None}


def _valores(columnas, filas, sala: str) -> tuple:
    """(columnas por nombre, {medida: valor de cada ordeño o None}) con los mismos valores por ordeño que «Unidades»."""
    traspuestas = list(zip(*filas))
    c = {nombre: traspuestas[i] for i, nombre in enumerate(columnas)}
    v = unidades._valores(c, sala)
    v["bimodal"] = [None if a is None or b is None else 100.0 if a >= rutina.BIMODAL_INICIO_MIN and b < a else 0.0
                    for a, b in zip(v["flujo_0_15"], v["flujo_15_30"])]
    return c, v


def _turnos(c: dict) -> tuple:
    """(número de turno de cada ordeño, [{numero, hora}]) con la misma separación que la «Devolución semanal»."""
    visitas = [{"entrada": h, "leche": h, "numero": n, "sesion_maquina": None, "i": i}
               for i, (h, n) in enumerate(zip(c["hora"], c["numero"])) if h is not None]
    turno, lista = [None] * len(c["hora"]), []
    hechos = devolucion.turnos(visitas, "convencional")
    for t in hechos:
        for x in t["visitas"]:
            turno[x["i"]] = t["numero"]
    for numero, m in sorted(devolucion.horas_habituales(hechos).items()):
        lista.append({"numero": numero, "hora": f"{m // 60:02d}:{m % 60:02d}"})
    return turno, lista


def _media(x: list, minimo: int = 1):
    x = [v for v in x if v is not None]
    return round(sum(x) / len(x), 2) if len(x) >= minimo else None


def analizar(columnas, filas, dia: dt.date, rangos: dict, forma: tuple, cfg: dict, vacas: list, sectores: int = 0,
             mediciones=(), trabajo: dict | None = None, hasta: dt.date | None = None) -> dict:
    """`filas` de `sql_unidades(con_hora=True)` desde el primer día de «antes». `forma`: (lados, puestos por lado). `vacas`: las
    mediciones con su ordeño encontrado, [{n, rp, unidad}]. `mediciones`: todas las del VPR, [{n, usa, a, unidad, puesto, inicio}].
    `trabajo`: {fecha, unidades, que}, y `hasta` el último día completo, para ver si sirvió."""
    desde, (lados, por_lado) = rangos["antes"][0], forma
    res = {"dia": dia.isoformat(), "avisos": [], "diagnostico": None, "trabajo": None, "sala": [], "diario": None, "turnos": [], "sectores": [], "unidades": [], "vacas": {},
           **{k: {"desde": r[0].isoformat(), "hasta": r[1].isoformat(), "ordenos": 0} if r else None for k, r in rangos.items()}}
    i = {k: columnas.index(k) for k in ("hora", "dia", "puesto")}
    filas = [[devolucion._fecha(x) if k == i["hora"] else x for k, x in enumerate(f)] for f in filas if f[i["puesto"]] and f[i["dia"]] is not None]
    en = [desde + dt.timedelta(days=f[i["dia"]]) for f in filas]
    cual = ["antes" if rangos["antes"][0] <= x <= rangos["antes"][1] else
            "despues" if rangos["despues"] and rangos["despues"][0] <= x <= rangos["despues"][1] else None for x in en]
    for k in ("antes", "despues"):
        if res[k]:
            res[k]["ordenos"] = cual.count(k)
    if not res["antes"]["ordenos"]:
        res["avisos"].append("DelPro no tiene ordeños de las dos semanas anteriores.")
        return res
    c, v = _valores(columnas, filas, "convencional")
    turno, res["turnos"] = _turnos(c)
    rangos_fosa = devolucion.sectores(por_lado, sectores)
    sector = [devolucion._sector_de(p, por_lado, rangos_fosa) if rangos_fosa else None for p in c["puesto"]]
    res["sectores"] = [{"numero": n, "puestos": devolucion._texto_puestos(devolucion.tramos_de_sector(r, por_lado, lados))}
                       for n, r in enumerate(rangos_fosa, 1)]

    def grupo(x, marca, numeros):
        junta = collections.defaultdict(list)
        for valor, m, k in zip(x, marca, cual):
            if k == "antes" and m is not None and valor is not None:
                junta[m].append(valor)
        return [_media(junta[n], MIN_ORDENOS) for n in numeros]
    # Día por día, con el del chequeo incluido. Un día con pocos ordeños queda en blanco.
    fechas = [desde + dt.timedelta(days=k) for k in range((max(en) - desde).days + 1)]
    res["diario"] = {"dias": [f.isoformat() for f in fechas], "medidas": {}}
    for clave, titulo, hallazgo, unidad in MEDIDAS:
        x = v[clave]
        del_dia = collections.defaultdict(list)
        for f, valor in zip(en, x):
            if valor is not None:
                del_dia[f].append(valor)
        res["diario"]["medidas"][clave] = [_media(del_dia[f], MIN_ORDENOS) for f in fechas]
        antes = _media([a for a, k in zip(x, cual) if k == "antes"], MIN_ORDENOS)
        if antes is not None:
            res["sala"].append({"clave": clave, "titulo": titulo, "hallazgo": hallazgo, "unidad": unidad, "antes": antes,
                                "despues": _media([a for a, k in zip(x, cual) if k == "despues"], MIN_ORDENOS),
                                "turnos": grupo(x, turno, [t["numero"] for t in res["turnos"]]),
                                "sectores": grupo(x, sector, [s["numero"] for s in res["sectores"]])})

    # Unidades: el mismo análisis de la pestaña, una vez por período.
    dias = (max([r[1] for r in rangos.values() if r] + ([hasta] if trabajo and hasta else [])) - desde).days + 1
    agregado = unidades.agregar(columnas, filas, "convencional", dias, lados, por_lado, cfg.get("compartidas", True))
    if agregado["problema_sala"]:
        res["avisos"].append(agregado["problema_sala"])
        por = {}
    else:
        por = {k: {u["unidad"]: u for u in unidades.analizar(agregado, desde, *r, cfg)["unidades"]} if r else {} for k, r in rangos.items()}
        medidas = collections.defaultdict(list)
        for m in vacas:
            if m["unidad"] is not None:
                medidas[m["unidad"]].append({"n": m["n"], "rp": m["rp"]})
        nombres, de = {f["clave"]: f["nombre"] for f in unidades.factores_de("convencional")}, unidades.medidas_de("convencional")
        for u, x in por["antes"].items():
            res["unidades"].append({"unidad": u, "puestos": x["puestos"], "puntaje": x["puntaje"], "medidas": medidas.get(u, []),
                                    "despues": por["despues"].get(u, {}).get("puntaje"), "ordenos": x["ordenos"],
                                    "perdidas": [{"nombre": nombres[p["factor"]], "factor": p["factor"], "puntos": p["puntos"], "obs": p["obs"], "esp": p["esp"],
                                                  "pct": p["medida"] in unidades.SUCESOS, "unidad": de[p["medida"]]["unidad"],
                                                  "donde": x["donde"].get(p["factor"])} for p in x["perdidas"]]})
        if trabajo and hasta:
            res["trabajo"] = {**trabajo, **chequeo_diagnostico.sirvio(trabajo, lambda d, h: {
                u["unidad"]: u["puntaje"] for u in unidades.analizar(agregado, desde, d, h, cfg)["unidades"]}, hasta, DIAS)}
    unidad = [unidades.unidad_de(p, cfg.get("compartidas", True), por_lado) for p in c["puesto"]]
    fila_de = {(p, str(h)[:19].replace(" ", "T")): j for j, (p, h) in enumerate(zip(c["puesto"], c["hora"]))}
    res["diagnostico"] = chequeo_diagnostico.diagnosticar(
        v, {"unidad": unidad, "turno": turno, "vaca": [None if x else a for a, x in zip(c["animal"], c["comodin"])]}, cual,
        [{**m, "i": fila_de.get((m.get("puesto"), m.get("inicio")))} for m in mediciones], dict(zip(unidad, sector)), por,
        agregado if por else None, desde, rangos, res["unidades"], c["hora"])

    # Cada vaca medida en sus ordeños de antes. Va por el animal y no por el RP: un número se puede repetir.
    for m in vacas:
        suyos = [j for j, (a, k) in enumerate(zip(c["animal"], cual)) if k == "antes" and a == m["animal"]]
        res["vacas"][str(m["n"])] = {
            "animal": m["animal"], "ordenos": len(suyos), "unidades": len({unidades.unidad_de(c["puesto"][j], cfg.get("compartidas", True), por_lado) for j in suyos}),
            **{k: {"veces": sum(1 for j in suyos if v[k][j] == 100.0), "de": sum(1 for j in suyos if v[k][j] is not None)}
               for k in ("bimodal", "deslizamientos", "patadas")},
            # Ordeño por ordeño y su curva habitual, para los gráficos de la vaca. El día del chequeo va en la serie pero no en los promedios.
            "serie": sorted(({"hora": str(c["hora"][j])[:19].replace(" ", "T"), "puesto": c["puesto"][j], "antes": cual[j] == "antes",
                              **{k: None if v[k][j] is None else round(float(v[k][j]), 2) for k in ("kg", "flujo_pico", "conductividad")},
                              **{k: None if v[k][j] is None else v[k][j] == 100.0 for k in ("bimodal", "deslizamientos", "patadas")}}
                             for j, a in enumerate(c["animal"]) if a == m["animal"] and c["hora"][j] is not None and (cual[j] == "antes" or en[j] == dia)), key=lambda x: x["hora"]),
            "flujos": [_media([v[k][j] for j in suyos]) for k in ("flujo_0_15", "flujo_15_30", "flujo_30_60", "flujo_60_120")],
            **{k: _media([v[k][j] for j in suyos]) for k in ("kg", "flujo_pico", "flujo_retiro", "bajo_arranque", "conductividad")}}
    return res


# --------------------------------------------------------------------------- DelPro
def _in(animales) -> str:
    return ", ".join(str(int(a)) for a in sorted(animales))


def sql_ese_dia(animales, dia: dt.date) -> str:
    """Rodeo, lactancia y días en leche de ese día (o del anterior: la madrugada puede ser del día de ordeño de ayer)."""
    return f"""
        SELECT ad.BasicAnimal AS animal, g.Name AS rodeo, ad.LactationNumber AS lactancia, ad.DIM AS del
        FROM AnimalDaily ad LEFT JOIN AbstractGroup g ON g.OID = ad.AnimalGroup AND g.GCRecord IS NULL
        WHERE ad.BasicAnimal IN ({_in(animales)}) AND ad.GCRecord IS NULL
          AND ad.[Date] >= '{dia - dt.timedelta(days=1):%Y-%m-%d}' AND ad.[Date] <= '{dia:%Y-%m-%d}'
        ORDER BY ad.[Date]
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 10)"""


def sql_celulas(animales, dia: dt.date) -> str:
    """Los controles lecheros del último año hasta ese día. `SCC` está en miles por ml."""
    return f"""
        SELECT h.BasicAnimal AS animal, CONVERT(varchar(10), h.DateAndTime, 120) AS fecha, mt.SCC AS scc
        FROM MilkTest mt JOIN AnimalHistoricalData h ON h.OID = mt.OID
        WHERE h.BasicAnimal IN ({_in(animales)}) AND h.GCRecord IS NULL AND mt.SCC IS NOT NULL
          AND h.DateAndTime >= '{dia - dt.timedelta(days=365):%Y-%m-%d}' AND h.DateAndTime < '{dia + dt.timedelta(days=1):%Y-%m-%d}'
        ORDER BY h.DateAndTime
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 10)"""


def sql_mastitis(animales, dia: dt.date) -> str:
    """Las mastitis cargadas de 90 días antes a 14 después, con los nombres de `comunes.MASTITIS_LIKE`."""
    return f"""
        SELECT a.BasicAnimal AS animal, CONVERT(varchar(10), a.DateAndTime, 120) AS fecha
        FROM DiagnosisTreatmentEvent e
        JOIN AbstractAnimalEvent a ON a.OID = e.OID
        LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
        LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
        WHERE a.BasicAnimal IN ({_in(animales)}) AND a.GCRecord IS NULL
          AND a.DateAndTime >= '{dia - dt.timedelta(days=90):%Y-%m-%d}' AND a.DateAndTime < '{dia + dt.timedelta(days=DIAS + 1):%Y-%m-%d}'
          AND {comunes.sql_diagnostico(comunes.MASTITIS_LIKE)} AND NOT {comunes.sql_diagnostico(comunes.MASTITIS_NO_LIKE)}
        ORDER BY a.DateAndTime
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 10)"""


def traer(tambo: str, chequeo: dict, base_hasta: dt.datetime, forma: tuple, cfg: dict, sectores: int, al_fallar=lambda que, exc: None) -> dict:
    """Lee DelPro y cruza. La historia de las vacas va aparte: si una consulta falla, queda «sin dato» (None) y lo demás sale igual."""
    import db
    import salas.convencional as sala
    dia = dt.date.fromisoformat(chequeo["dia"])
    rangos = periodos(dia, base_hasta)
    trabajo, hasta = chequeo.get("trabajo"), max(r[1] for r in (*rangos.values(), (None, dia)) if r)
    if trabajo:
        hasta = max(hasta, min(dt.date.fromisoformat(trabajo["fecha"]) + dt.timedelta(days=DIAS), base_hasta.date() - dt.timedelta(days=1)))
    r = db.run_query(sala.sql_unidades(rangos["antes"][0].isoformat(), hasta.isoformat(), con_hora=True), tambo=tambo, max_rows=MAX_FILAS)
    columnas, filas = r["columns"], r["rows"]
    # El animal de cada medición: el del ordeño encontrado (mismo puesto y misma hora).
    i = {k: columnas.index(k) for k in ("hora", "puesto", "animal")}
    por_ordeno = {(f[i["puesto"]], str(f[i["hora"]]).replace(" ", "T")[:19]): f[i["animal"]] for f in filas}
    vacas = []
    for m in chequeo["mediciones"]:
        o = m.get("delpro") or {}
        animal = por_ordeno.get((o.get("puesto"), o.get("inicio")))
        if animal is not None:
            vacas.append({"n": m["n"], "rp": m["rp"], "unidad": o.get("unidad"), "animal": animal})
    mediciones = [{"n": m["n"], "usa": m["usa"], "a": m["a"], **{k: (m.get("delpro") or {}).get(k) for k in ("unidad", "puesto", "inicio")}}
                  for m in chequeo["mediciones"]]
    res = analizar(columnas, filas, dia, rangos, forma, cfg, vacas, sectores, mediciones, trabajo, hasta)
    if r["truncated"]:
        res["avisos"].append("DelPro devolvió demasiados ordeños: faltan algunos en la cuenta.")
    animales = {m["animal"] for m in vacas}
    for que, sql in (("ese_dia", sql_ese_dia), ("celulas", sql_celulas), ("mastitis", sql_mastitis)) if animales else ():
        try:
            x = db.run_query(sql(animales, dia), tambo=tambo)
        except Exception as exc:  # noqa: BLE001
            al_fallar(f"chequeo:{que}", exc)
            continue
        de = collections.defaultdict(list)
        for f in x["rows"]:
            de[f[0]].append(dict(zip(x["columns"][1:], f[1:])))
        for v in res["vacas"].values():
            suyas = de[v["animal"]]
            v[que] = [s["fecha"] for s in suyas] if que == "mastitis" else suyas[-1] if suyas else {}
    for v in res["vacas"].values():
        del v["animal"]
    return res
