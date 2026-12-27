# -*- coding: utf-8 -*-
"""Salud del rodeo › «Caídas de producción»: qué vacas cayeron y qué tienen en común. Solo lectura.

Cada vaca se compara CONTRA SÍ MISMA: su promedio de kg/día en los últimos días completos contra el de la semana de
antes. A cada una se le anota todo lo que se puede cruzar (rodeo, DEL, lactancia, estado, ordeños, conductividad, RCS,
diagnóstico, celo…) y `coincidencias` marca lo que aparece mucho más entre las que cayeron que en el resto.

Una coincidencia NO es una causa: es por dónde empezar a mirar.

PENDIENTE: el diagnóstico y el celo/inseminación vienen vacíos. Leer los eventos dentro de esta consulta no
terminaba nunca en SQL Express (más de 9 minutos la de diagnósticos, medida el 16/12/2026); hay que traerlos aparte.
"""
import datetime
import math
import statistics as st

import salud
import veredicto_baja

DIAS_CONSULTA = 16       # días que trae la consulta (hasta 7 recientes + 7 previos, con lugar para alguno incompleto)
DIAS_PREVIOS = 7
MIN_PREVIOS = 3          # días con leche que hacen falta antes para decir que una vaca cayó
KG_MIN = 5.0             # por debajo de esto un porcentaje no dice nada
DIA_COMPLETO = 0.6       # un día con menos vacas que esto (contra lo normal) está a medio cargar
DIAS_BCS = 90            # una lectura de score más vieja no dice cómo está la vaca
DIAS_RODEO = 10          # contra qué día se mira si cambió de rodeo
MIN_CATEGORIA, MIN_CAIDAS = 20, 5          # para señalar una coincidencia
Z_COINCIDENCIA, VECES_COINCIDENCIA = 2.5, 1.25

DIMENSIONES = [("rodeo", "Rodeo"), ("del", "Días en leche (DEL)"), ("lactancia", "Lactancia"),
               ("reproductivo", "Estado reproductivo"), ("ordenos", "Ordeños por día"),
               ("conductividad", "Conductividad"), ("rcs", "Células somáticas (último control)"),
               ("tratamiento", "Diagnóstico o tratamiento (3 semanas)"), ("celo", "Celo o inseminación reciente"),
               ("cambio_rodeo", "Cambio de rodeo"), ("bcs", "Condición corporal"), ("raza", "Raza"), ("padre", "Padre")]
# Lo que es «no pasó nada»: nunca se señala como coincidencia.
_SIN_SENAL = {"Sin dato", "Los mismos ordeños", "Conductividad normal", "Sin diagnóstico", "Sin celo ni inseminación",
              "Mismo rodeo", "Sin control", "Sin lectura"}


def sql(grupos_sql: str, con_bcs: bool, ancla: str | None = None) -> str:
    """Una fila por vaca en ordeñe: sus kg, sus ordeños y su conductividad de cada día (0 = el ancla) y sus datos.

    Los kg del día son la suma de sus ordeños. `AnimalDaily` se lee solo en dos días (DEL, lactancia y rodeo): leer
    los 16 costaba minutos en SQL Express. Las fechas van escritas en la consulta para que use los índices.
    """
    ancla = str(ancla or datetime.date.today().isoformat())[:10]
    hoy = datetime.date.fromisoformat(ancla)
    fecha = lambda atras: f"CAST('{(hoy - datetime.timedelta(days=atras)).isoformat()}' AS date)"  # noqa: E731
    dias = range(DIAS_CONSULTA)
    desde, manana = fecha(DIAS_CONSULTA - 1), fecha(-1)
    del_dia = lambda i: f"DATEDIFF(day, DIA_TAMBO(s.BeginTime), {fecha(0)}) = {i}"  # noqa: E731
    leche = ",\n".join(f"SUM(CASE WHEN {del_dia(i)} AND s.TotalYield > 0 THEN s.TotalYield END) AS k{i}" for i in dias)
    ordenos = ",\n".join(f"COUNT(CASE WHEN {del_dia(i)} THEN 1 END) AS n{i}" for i in dias)
    cond = ",\n".join(f"MAX(CASE WHEN {del_dia(i)} THEN s.RelativeConductivity END) AS c{i}" for i in dias)
    cte_bcs, col_bcs, join_bcs = "", "CAST(NULL AS float) AS bcs", ""
    if con_bcs:
        cte_bcs = f""",
        bcs AS (
          SELECT Animal, BcsValue, ROW_NUMBER() OVER (PARTITION BY Animal ORDER BY DateAndTime DESC) AS rn
          FROM BcsDailyData WHERE BcsValue IS NOT NULL AND DateAndTime >= {fecha(DIAS_BCS)}
        )"""
        col_bcs, join_bcs = "bc.BcsValue AS bcs", "LEFT JOIN bcs bc ON bc.Animal = b.OID AND bc.rn = 1"
    columnas = ", ".join([f"o.k{i}" for i in dias] + [f"o.n{i}" for i in dias] + [f"o.c{i}" for i in dias])
    return f"""
        WITH ancla AS ({salud._sql_ancla(ancla)}),
        ordenos AS (
          SELECT s.BasicAnimal,
                 {leche},
                 {ordenos},
                 {cond}
          FROM SessionMilkYield s
          WHERE s.BeginTime >= DESDE_CORTE({desde}) AND s.BeginTime < DESDE_CORTE({manana})
          GROUP BY s.BasicAnimal
        ),
        ficha AS (
          SELECT ad.BasicAnimal, MIN(ad.AnimalGroup) AS rodeo_min, MAX(ad.AnimalGroup) AS rodeo_max,
                 MAX(ad.DIM) AS dim, MAX(ad.LactationNumber) AS lact
          FROM AnimalDaily ad
          WHERE ad.GCRecord IS NULL
            AND ((ad.Date >= {fecha(0)} AND ad.Date < {manana}) OR (ad.Date >= {fecha(DIAS_RODEO)} AND ad.Date < {fecha(DIAS_RODEO - 1)}))
          GROUP BY ad.BasicAnimal
        ),
        tests AS (
          SELECT h.BasicAnimal, mt.SCC, ROW_NUMBER() OVER (PARTITION BY h.BasicAnimal ORDER BY h.DateAndTime DESC) AS rn
          FROM MilkTest mt JOIN AnimalHistoricalData h ON h.OID = mt.OID CROSS JOIN ancla
          WHERE h.GCRecord IS NULL AND mt.SCC IS NOT NULL AND h.DateAndTime >= DATEADD(month, -{salud.MESES_TESTS}, {fecha(0)})
        ){cte_bcs}
        SELECT b.Number AS rp, g.Name AS rodeo, raza.ItemValue AS raza, f.rodeo_min, f.rodeo_max,
               f.dim AS del, f.lact AS lactancia,
               CASE WHEN r.IsDryingOff = 1 THEN 'En secado' WHEN r.IsPregnant = 1 THEN 'Preñada'
                    WHEN r.IsInseminated = 1 THEN 'Inseminada' WHEN r.Animal IS NULL THEN 'Sin dato'
                    ELSE 'Vacía' END AS reproductivo,
               t.SCC AS scc, ta.SCC AS scc_ant, b.Breed AS raza_id, {col_bcs}, pd.FatherId AS padre, CAST(NULL AS nvarchar(80)) AS tratamiento, CAST(NULL AS int) AS dias_servicio,
               CONVERT(varchar(10), ancla.d, 120) AS ancla,
               {columnas}
        FROM ordenos o CROSS JOIN ancla
        JOIN BasicAnimal b ON b.OID = o.BasicAnimal
        JOIN AbstractGroup g ON g.OID = b.[Group] AND g.GCRecord IS NULL
        JOIN ({salud._grupos_subquery(grupos_sql)}) gr ON gr.grupo = b.[Group]
        LEFT JOIN ficha f ON f.BasicAnimal = b.OID
        LEFT JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL
        LEFT JOIN tests t ON t.BasicAnimal = b.OID AND t.rn = 1
        LEFT JOIN tests ta ON ta.BasicAnimal = b.OID AND ta.rn = 2
        LEFT JOIN PedigreeInfo pd ON pd.OID = b.PedigreeInfo
        LEFT JOIN TextLookupItem raza ON raza.OID = b.Breed
        {join_bcs}
        WHERE b.GCRecord IS NULL AND b.ExitDate IS NULL AND b.Number > 0
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 20)
    """


def _banda_del(dim):
    if dim is None:
        return "Sin dato"
    n = 1 if dim <= 30 else 2 if dim <= 100 else 3 if dim <= 200 else 4 if dim <= 305 else 5
    return salud.BANDAS_DEL[n]


def _rango(ancla, offsets):
    """«del mar 17/11 al jue 19/11» (o «el jue 19/11»)."""
    fechas = [veredicto_baja.fecha_corta(ancla - datetime.timedelta(days=o)) for o in (max(offsets), min(offsets))]
    return f"el {fechas[0]}" if len(offsets) == 1 else f"del {fechas[0]} al {fechas[1]}"


def _factores(d, recientes, previos):
    """Todo lo que se sabe de una vaca para cruzar con la caída."""
    prom = lambda dias: sum(d[f"n{i}"] or 0 for i in dias) / len(dias)
    cond = max((d[f"c{i}"] or 0 for i in recientes), default=0)
    scc, bcs, lact, servicio = d["scc"], d["bcs"], d["lactancia"], d["dias_servicio"]
    return {
        "rodeo": d["rodeo"] or "Sin dato",
        "del": _banda_del(d["del"]),
        "lactancia": "Sin dato" if not lact else "3ª o más" if lact >= 3 else f"{lact}ª",
        "reproductivo": d["reproductivo"] or "Sin dato",
        "ordenos": "Perdió ordeños" if prom(previos) - prom(recientes) >= 0.3 else "Los mismos ordeños",
        "conductividad": "Conductividad alta" if cond > salud.COND_ALTA else "Conductividad normal",
        "rcs": ("Sin control" if scc is None else "Más de 300.000" if scc > salud.UMBRAL_RCS_BASE
                else "200.000 a 300.000" if scc > 200 else "Hasta 200.000"),
        "tratamiento": d["tratamiento"] or "Sin diagnóstico",
        "celo": ("En celo o inseminada" if servicio is not None and servicio <= max(recientes) + 1
                 else "Sin celo ni inseminación"),
        "cambio_rodeo": "Cambió de rodeo" if d["rodeo_min"] != d["rodeo_max"] else "Mismo rodeo",
        "bcs": ("Sin lectura" if bcs is None else "Menos de 2,75" if bcs < 2.75
                else "Más de 3,25" if bcs > 3.25 else "2,75 a 3,25"),
        "raza": d["raza"] or "Sin dato",
        "padre": d["padre"] or "Sin dato",
    }


def coincidencias(vacas, tope: int = 8) -> list:
    """Lo que está mucho más entre las que cayeron que en el resto, ordenado por cuántas caídas «de más» junta."""
    total, caidas_total = len(vacas), sum(v["cayo"] for v in vacas)
    salida = []
    for clave, titulo in DIMENSIONES:
        cuenta = {}
        for v in vacas:
            n, c = cuenta.get(v["f"][clave], (0, 0))
            cuenta[v["f"][clave]] = (n + 1, c + v["cayo"])
        for categoria, (n, c) in cuenta.items():
            resto = total - n
            if categoria in _SIN_SENAL or n < MIN_CATEGORIA or c < MIN_CAIDAS or not resto:
                continue
            p1, p2 = c / n, (caidas_total - c) / resto
            junta = caidas_total / total
            desvio = math.sqrt(junta * (1 - junta) * (1 / n + 1 / resto))
            if not desvio or (p1 - p2) / desvio < Z_COINCIDENCIA or p1 < VECES_COINCIDENCIA * p2:
                continue
            salida.append({"dimension": clave, "titulo": titulo, "categoria": categoria, "n": n, "caidas": c,
                           "pct": round(100 * p1), "pct_resto": round(100 * p2), "de_mas": round(c - n * p2)})
    salida.sort(key=lambda x: -x["de_mas"])
    return salida[:tope]


def dias_completos(filas) -> list:
    """Los días (0 = el ancla) con la leche de casi todas las vacas: uno a medio cargar no se compara."""
    cuantas = {i: sum(f[f"k{i}"] is not None for f in filas) for i in range(DIAS_CONSULTA)}
    con_datos = [n for n in cuantas.values() if n]
    normal = st.median(con_datos) if con_datos else 0
    return [i for i in range(DIAS_CONSULTA) if cuantas[i] and cuantas[i] >= DIA_COMPLETO * normal]


def analizar(columns, rows, dias: int = 3, umbral: float = 15) -> dict:
    """Compara los últimos `dias` completos con los `DIAS_PREVIOS` anteriores, vaca por vaca."""
    filas = [dict(zip(columns, r)) for r in rows]
    completos = dias_completos(filas)
    recientes, previos = completos[:dias], completos[dias:dias + DIAS_PREVIOS]
    base = {"dias": dias, "umbral": umbral}
    sin_datos = {**base, "sin_datos": "No hay días suficientes de producción completa para comparar."}
    if len(recientes) < dias or len(previos) < MIN_PREVIOS:
        return sin_datos

    vacas = []
    for f in filas:
        ahora = [f[f"k{i}"] for i in recientes if f[f"k{i}"] is not None]
        antes = [f[f"k{i}"] for i in previos if f[f"k{i}"] is not None]
        if len(ahora) < (len(recientes) + 1) // 2 or len(antes) < MIN_PREVIOS:
            continue
        a, b = sum(antes) / len(antes), sum(ahora) / len(ahora)
        if a < KG_MIN:
            continue
        caida = (a - b) / a * 100
        vacas.append({"rp": f["rp"], "antes": round(a, 1), "ahora": round(b, 1), "caida": round(caida, 1),
                      "cayo": caida >= umbral, "f": _factores(f, recientes, previos)})
    if not vacas:
        return sin_datos
    vacas.sort(key=lambda v: -v["caida"])
    caidas = [v for v in vacas if v["cayo"]]
    total_antes, total_ahora = sum(v["antes"] for v in vacas), sum(v["ahora"] for v in vacas)
    ancla = datetime.date.fromisoformat(str(filas[0]["ancla"])[:10])
    return {
        **base,
        "periodos": {"recientes": _rango(ancla, recientes), "previos": _rango(ancla, previos)},
        "resumen": {"evaluadas": len(vacas), "caidas": len(caidas),
                    "kg_perdidos": round(sum(v["antes"] - v["ahora"] for v in caidas)),
                    "cambio_general": round(100 * (total_ahora - total_antes) / total_antes, 1)},
        "dimensiones": [{"clave": k, "titulo": t} for k, t in DIMENSIONES if len({v["f"][k] for v in vacas}) > 1],
        "coincidencias": coincidencias(vacas),
        "vacas": vacas,
    }
