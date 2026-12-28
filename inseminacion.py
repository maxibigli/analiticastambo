# -*- coding: utf-8 -*-
"""Eficacia de la inseminación: inseminadores, toros y empresas de semen (16/12/2026).

Pedido del tambo: comparar el desempeño de los inseminadores, de los toros y de las empresas de semen, clasificando
por tipo de vaca y días en leche. Lo que hace «distinto» a este análisis es que NO compara tasas crudas:

  * Un inseminador al que le tocan las vacas difíciles (tercer servicio, 150 días en leche, verano) parece peor
    sin serlo. Cada servicio recibe una **probabilidad esperada** según el tipo de vaca (clase de lactancia, banda de
    días en leche, número de servicio, estación), tomada del propio tambo. La suma de esas probabilidades es lo
    que ESE grupo debía lograr con las vacas que le tocaron (estandarización indirecta: «observadas / esperadas»).
  * **Ajuste cruzado**: al juzgar a un toro se descuenta el efecto del inseminador que lo usó, y al revés. Es una
    sola vuelta, con el factor de cada uno encogido hacia 1 cuando tiene pocos servicios (`_K_ENCOGER`).
  * **Se dice cuándo NO se puede afirmar nada**: con pocos servicios resueltos una diferencia es suerte. Cada fila
    lleva su desvío en unidades de error (`z`) y solo se marca «mejor» o «peor» si pasa 1,96 con al menos
    `MIN_RESUELTOS` servicios. Es la lógica del gráfico de embudo (funnel plot) de los tableros de calidad.

DE DÓNDE SALE: del HISTORIAL de DelPro (`HistoryAnimalReproductionInfo`), que es lo que cuenta su informe «Resumen de
reproducción por inseminador». Comparado el 28/12/2026 con la lista de animales de ese informe en La Ponderosa, un año:
los 6.566 servicios (3.769 en vacas y 2.797 en novillas), uno por uno, y el mismo resultado en los 6.563 que lo tienen. El toro, la empresa y el
semen salen del evento de ese animal y ese día.

CÓMO SE DECIDE EL RESULTADO DE UN SERVICIO (`resultado`), con las clases de DelPro:
  * **preñó** («Preñada»): su chequeo dio positivo. Si después abortó, cuenta igual.
  * **no preñó** («Abierta»): su chequeo dio negativo, o no tiene chequeo y la volvieron a inseminar en la misma lactancia
    (sin importar cuántos días después).
  * **pendiente** y **sin diagnóstico** (juntos, «Otros» de DelPro): sin resultado, con menos de `VENTANA_PENDIENTE` días o
    con más. No cuentan. Un inseminador con muchos «sin diagnóstico» tiene una tasa construida sobre pocos casos.
  Concepción (%) = preñó / (preñó + no preñó). Servicios por concepción = resueltos / preñó.

LO QUE NO SABEMOS (y por eso no se inventa):
  * Las inseminaciones de TOROS (monta natural, `IsAddedByBullGroupChangeEvent = 1`) se dejan afuera.
  * La empresa y el semen sexado son columnas de la tabla `Semen` que pueden no existir en la base de un tambo: se
    buscan por su nombre (`columnas_opcionales`) y, si no están, esa pestaña lo dice en vez de inventar nada.
"""
import datetime
import math

import rebano

MAX_FILAS = 80000          # tope de servicios que se leen de una vez
MIN_RESUELTOS = 30          # con menos servicios resueltos no se afirma «mejor» ni «peor»
Z = 1.96                    # 95 %
VENTANA_PENDIENTE = 60      # días: un servicio más nuevo sin resultado todavía está esperando
RETORNO_REGULAR = (18, 24)  # ventana del retorno a celo normal (ciclo de 21 días)
MIN_ESTRATO = 25            # servicios resueltos para fiarse de la tasa de un estrato
_K_ENCOGER = 10             # «servicios esperados» de relleno al calcular el factor de cada inseminador/toro
_FACTOR_MIN, _FACTOR_MAX = 0.6, 1.6
_P_MIN, _P_MAX = 0.03, 0.97
SIN_DATO = "(sin dato)"
MESES_MAX = 36

BANDAS_DEO = [(0, 60, "menos de 60"), (60, 90, "60 a 89"), (90, 120, "90 a 119"),
              (120, 150, "120 a 149"), (150, 200, "150 a 199"), (200, 10 ** 6, "200 o más")]
CLASES = ["Vaquillona", "1.ª lactancia", "2.ª lactancia y más"]
SERVICIOS = ["1.º", "2.º", "3.º o más"]
ESTACIONES = ["Verano", "Otoño", "Invierno", "Primavera"]     # hemisferio sur: el verano es diciembre a febrero

DIMENSIONES = [
    ("inseminador", "Inseminador"), ("toro", "Toro"), ("empresa", "Empresa de semen"), ("sexado", "Tipo de semen"),
    ("clase", "Tipo de vaca"), ("deo", "Días en leche"), ("servicio", "Número de servicio"),
    ("estacion", "Estación"), ("mes", "Mes del servicio"),
]
_ORDEN = {"clase": CLASES, "deo": [b[2] for b in BANDAS_DEO], "servicio": SERVICIOS, "estacion": ESTACIONES}

# Candidatos para las columnas opcionales de `Semen` (comparados sin mayúsculas).
_CANDIDATAS_EMPRESA = ("brandname", "supplier", "semensupplier", "company", "semencompany", "vendor", "distributor", "stud",
                       "studname", "provider", "manufacturer", "organization", "origin")
_CANDIDATAS_SEXADO = ("issexed", "sexed", "sexedsemen", "issexedsemen", "semensexed")
_TIPOS_TEXTO = ("char", "varchar", "nchar", "nvarchar")
_TIPOS_ENTERO = ("tinyint", "smallint", "int", "bigint")


# ---------------------------------------------------------------------------------------------------- la consulta

SQL_COLUMNAS_SEMEN = ("SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Semen'")


def columnas_opcionales(columnas, filas) -> dict:
    """De las columnas de `Semen` elige la de la empresa y la del semen sexado, si hay. {'empresa': (col, tipo)|None, ...}"""
    por_nombre = {str(f[0]).lower(): (str(f[0]), str(f[1]).lower()) for f in filas}
    elegido = {"empresa": None, "sexado": None}
    for cand in _CANDIDATAS_EMPRESA:
        c = por_nombre.get(cand)
        if c and (c[1] in _TIPOS_TEXTO or c[1] in _TIPOS_ENTERO):
            elegido["empresa"] = c
            break
    for cand in _CANDIDATAS_SEXADO:
        c = por_nombre.get(cand)
        if c and c[1] in ("bit",) + _TIPOS_TEXTO:
            elegido["sexado"] = c
            break
    return elegido


def _ident(nombre: str) -> str:
    """Un nombre de columna para meter entre corchetes: solo letras, números y guion bajo (viene de la base, no del usuario)."""
    if not nombre or not all(c.isalnum() or c == "_" for c in nombre):
        raise ValueError(f"Nombre de columna no válido: {nombre!r}")
    return nombre


def sql_servicios(desde: str, hasta: str, herd=None, opcionales: dict | None = None, borrados: bool = True) -> str:
    """UNA fila por inseminación artificial entre `desde` y `hasta` (inclusive), con lo necesario para juzgarla.

    Las columnas opcionales de `Semen` (empresa, sexado) vienen de `columnas_opcionales`; sin ellas salen NULL.
    `borrados`: ver `rebano.filtro_del_historial`.
    """
    opcionales = opcionales or {}
    emp, sex = opcionales.get("empresa"), opcionales.get("sexado")
    join_emp = ""
    if emp is None:
        expr_emp = "CAST(NULL AS nvarchar(100))"
    elif emp[1] in _TIPOS_ENTERO:
        join_emp = f"LEFT JOIN TextLookupItem emp ON emp.OID = smn.[{_ident(emp[0])}]"
        expr_emp = "emp.ItemValue"
    else:
        expr_emp = f"smn.[{_ident(emp[0])}]"
    if sex is None:
        expr_sex = "CAST(NULL AS nvarchar(30))"
    elif sex[1] == "bit":
        expr_sex = f"CASE WHEN smn.[{_ident(sex[0])}] = 1 THEN 'Sexado' ELSE 'Convencional' END"
    else:
        expr_sex = f"smn.[{_ident(sex[0])}]"
    return f"""
        WITH historial AS (
            -- Las fechas del historial son días desde el comienzo de la lactancia (en las novillas, la 0).
            SELECT ha.ReferenceId AS animal, ha.Number AS rp, h.LactationNumber AS lact, h.EndDay AS fin,
                   r.InseminationNumber AS nro, r.InsemDay AS dia, r.PregCheckDay AS chequeo,
                   r.IsEffectiveInsem AS efectiva, r.Breeder AS inseminador,
                   CAST(DATEADD(day, r.InsemDay, h.StartDate) AS date) AS fecha,
                   LEAD(r.InsemDay) OVER (PARTITION BY r.AnimalLactationInfo
                                          ORDER BY r.InseminationNumber, r.InsemDay) AS dia_siguiente
            FROM HistoryAnimalReproductionInfo r
            JOIN HistoryAnimalLactationInfo h ON h.OID = r.AnimalLactationInfo
            JOIN HistoryAnimal ha ON ha.OID = h.Animal
            WHERE r.InsemDay IS NOT NULL AND h.StartDate IS NOT NULL
              AND {rebano.filtro_del_historial('ha.ReferenceId', herd, borrados)}
        ), eventos AS (
            SELECT ae.BasicAnimal AS animal, CAST(ae.DateAndTime AS date) AS fecha, e.Semen AS semen, e.Bull AS toro_animal,
                   e.IsAddedByBullGroupChangeEvent AS monta,
                   ROW_NUMBER() OVER (PARTITION BY ae.BasicAnimal, CAST(ae.DateAndTime AS date) ORDER BY ae.DateAndTime DESC, ae.OID DESC) AS orden
            FROM EventInsemination e
            JOIN AbstractAnimalEvent ae ON ae.OID = e.OID AND ae.GCRecord IS NULL
            WHERE ae.DateAndTime >= '{desde}' AND ae.DateAndTime < DATEADD(day, 1, '{hasta}')
        )
        SELECT t.rp, CONVERT(varchar(10), t.fecha, 120) AS fecha, t.lact, t.nro,
               CASE WHEN t.lact > 0 THEN t.dia END AS deo,
               t.dia_siguiente - t.dia AS dias_a_siguiente,
               CASE WHEN t.chequeo > 0 THEN 1 ELSE 0 END AS prenez,
               CASE WHEN t.chequeo < 0 THEN 1 ELSE 0 END AS negativo,
               -- La señalada como efectiva y la anotada después de terminada la lactancia no pasan a «no preñó» por un servicio posterior.
               CASE WHEN t.efectiva = 1 OR (t.lact > 0 AND t.dia > t.fin) THEN 1 ELSE 0 END AS sin_retorno,
               t.inseminador,
               COALESCE(NULLIF(smn.SemenName, ''), NULLIF(smn.BullID, ''), NULLIF(tb.BullID, '')) AS toro,
               COALESCE(NULLIF(smn.BullID, ''), NULLIF(tb.BullID, '')) AS toro_id,
               {expr_emp} AS empresa, {expr_sex} AS sexado
        FROM historial t
        LEFT JOIN eventos ev ON ev.animal = t.animal AND ev.fecha = t.fecha AND ev.orden = 1
        LEFT JOIN Semen smn ON smn.OID = ev.semen
        {join_emp}
        LEFT JOIN BasicAnimal tb ON tb.OID = ev.toro_animal
        WHERE t.fecha >= '{desde}' AND t.fecha <= '{hasta}' AND COALESCE(ev.monta, 0) = 0
        ORDER BY t.fecha, t.rp
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 25)
    """


# ---------------------------------------------------------------------------------------------------- las cuentas

def _fecha(texto):
    try:
        return datetime.date.fromisoformat(str(texto)[:10])
    except ValueError:
        return None


def _estacion(mes: int) -> str:
    return ESTACIONES[0] if mes in (12, 1, 2) else ESTACIONES[1] if mes <= 5 else ESTACIONES[2] if mes <= 8 else ESTACIONES[3]


def _clase(lact) -> str:
    return CLASES[0] if not lact else CLASES[1] if lact == 1 else CLASES[2]


def _banda(deo) -> str:
    if deo is None or deo < 0:
        return SIN_DATO
    return next(b[2] for b in BANDAS_DEO if b[0] <= deo < b[1])


def _servicio(nro) -> str:
    return SERVICIOS[0] if not nro or nro <= 1 else SERVICIOS[1] if nro == 2 else SERVICIOS[2]


def resultado(prenez, negativo, dias_a_siguiente, antiguedad_dias, sin_retorno=0) -> str:
    """'si' (preñó), 'no', 'pendiente' o 'sin' (sin diagnóstico). Ver el encabezado del módulo."""
    if prenez:
        return "si"
    if negativo or (dias_a_siguiente is not None and not sin_retorno):
        return "no"
    return "pendiente" if antiguedad_dias < VENTANA_PENDIENTE else "sin"


def preparar(columnas, filas, hasta: datetime.date) -> list:
    """Las filas de la consulta como diccionarios, con el tipo de vaca, la banda, el mes y el resultado ya puestos."""
    idx = {c: i for i, c in enumerate(columnas)}
    salida = []
    for f in filas:
        r = {c: f[i] for c, i in idx.items()}
        fecha = _fecha(r.get("fecha"))
        if fecha is None or fecha > hasta:
            continue
        r["_fecha"] = fecha
        r["clase"] = _clase(r.get("lact"))
        r["deo_b"] = _banda(r.get("deo"))
        r["servicio"] = _servicio(r.get("nro"))
        r["estacion"] = _estacion(fecha.month)
        r["mes"] = fecha.strftime("%Y-%m")
        r["res"] = resultado(r.get("prenez"), r.get("negativo"), r.get("dias_a_siguiente"), (hasta - fecha).days,
                             r.get("sin_retorno"))
        r["inseminador"] = (r.get("inseminador") or "").strip() or None
        r["toro_clave"] = (r.get("toro_id") or r.get("toro") or "").strip() or None
        r["empresa"] = (str(r.get("empresa") or "")).strip() or None
        r["sexado"] = (str(r.get("sexado") or "")).strip() or None
        salida.append(r)
    return salida


def wilson(si: int, n: int, z: float = Z):
    """Intervalo de Wilson del porcentaje si/n (mejor que el normal con pocos casos). (bajo, alto) en %, o (None, None)."""
    if n <= 0:
        return None, None
    p = si / n
    d = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / d
    mitad = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(100 * max(0.0, centro - mitad), 1), round(100 * min(1.0, centro + mitad), 1)


class _Esperada:
    """La probabilidad de preñar de un servicio según el tipo de vaca, con los datos del propio tambo.

    Cadena de estratos, del más fino al más grueso, usando el primero con `MIN_ESTRATO` servicios resueltos:
    (tipo, banda, servicio, estación) → (tipo, servicio) → (tipo) → todo el tambo."""

    def __init__(self, filas):
        self.niveles = [{}, {}, {}]
        self.si = self.n = 0
        for r in filas:
            if r["res"] not in ("si", "no"):
                continue
            ok = 1 if r["res"] == "si" else 0
            self.n += 1
            self.si += ok
            for nivel, clave in zip(self.niveles, self._claves(r)):
                a = nivel.setdefault(clave, [0, 0])
                a[0] += ok
                a[1] += 1
        self.global_ = self.si / self.n if self.n else 0.0

    @staticmethod
    def _claves(r):
        return ((r["clase"], r["deo_b"], r["servicio"], r["estacion"]), (r["clase"], r["servicio"]), (r["clase"],))

    def __call__(self, r) -> float:
        for nivel, clave in zip(self.niveles, self._claves(r)):
            a = nivel.get(clave)
            if a and a[1] >= MIN_ESTRATO:
                return a[0] / a[1]
        return self.global_


def _clave_de(dim):
    if dim == "inseminador":
        return lambda r: r["inseminador"]
    if dim == "toro":
        return lambda r: r["toro_clave"]
    if dim == "deo":
        return lambda r: r["deo_b"] if r["deo_b"] != SIN_DATO else None
    return lambda r: r.get(dim) or None


def _factores(filas, clave, esperada) -> dict:
    """Cuánto rinde cada valor de `clave` contra lo esperado, encogido hacia 1 si tiene pocos servicios: {valor: factor}."""
    cuenta = {}
    for r in filas:
        if r["res"] not in ("si", "no"):
            continue
        k = clave(r)
        if k is None:
            continue
        a = cuenta.setdefault(k, [0, 0.0])
        a[0] += 1 if r["res"] == "si" else 0
        a[1] += _acotar(esperada(r))
    return {k: min(_FACTOR_MAX, max(_FACTOR_MIN, (si + _K_ENCOGER) / (esp + _K_ENCOGER))) for k, (si, esp) in cuenta.items()}


def _acotar(p: float) -> float:
    return min(_P_MAX, max(_P_MIN, p))


def _evaluar(filas, clave, esperada, ajuste=None, nombre_de=None) -> list:
    """Una fila por valor de `clave`: servicios, concepción con su intervalo, y lo observado contra lo esperado.

    `ajuste`: función servicio → factor (el efecto de la OTRA persona/toro que intervino); None = sin ajuste cruzado."""
    grupos = {}
    for r in filas:
        k = clave(r)
        k = SIN_DATO if k is None else k
        g = grupos.setdefault(k, {"servicios": 0, "si": 0, "no": 0, "pendiente": 0, "sin": 0, "esp": 0.0, "var": 0.0,
                                  "deo": [], "primer": 0, "vaquillonas": 0, "retorno": 0, "nombres": {}})
        g["servicios"] += 1
        g[r["res"]] += 1
        if r.get("deo") is not None and r["deo"] >= 0:
            g["deo"].append(r["deo"])
        g["primer"] += 1 if r["servicio"] == SERVICIOS[0] else 0
        g["vaquillonas"] += 1 if r["clase"] == CLASES[0] else 0
        if nombre_de:
            n = nombre_de(r)
            if n:
                g["nombres"][n] = g["nombres"].get(n, 0) + 1
        if r["res"] in ("si", "no"):
            p = _acotar(esperada(r) * (ajuste(r) if ajuste else 1.0))
            g["esp"] += p
            g["var"] += p * (1 - p)
            d = r.get("dias_a_siguiente")
            if r["res"] == "no" and d is not None and RETORNO_REGULAR[0] <= d <= RETORNO_REGULAR[1]:
                g["retorno"] += 1
    base = esperada.global_
    filas_out = []
    for k, g in grupos.items():
        res = g["si"] + g["no"]
        lo, hi = wilson(g["si"], res)
        z = (g["si"] - g["esp"]) / math.sqrt(g["var"]) if g["var"] > 0 else None
        if res < MIN_RESUELTOS or z is None:
            senal = "pocos"
        else:
            senal = "mejor" if z >= Z else "peor" if z <= -Z else "igual"
        nombre = k
        if g["nombres"]:
            nombre = max(g["nombres"].items(), key=lambda kv: kv[1])[0]
            if nombre != k and k != SIN_DATO:
                nombre = f"{nombre} ({k})"
        filas_out.append({
            "clave": k, "nombre": nombre, "servicios": g["servicios"], "resueltos": res, "si": g["si"], "no": g["no"],
            "pendientes": g["pendiente"], "sin_diagnostico": g["sin"],
            "cr": round(100 * g["si"] / res, 1) if res else None, "ic_bajo": lo, "ic_alto": hi,
            "sc": round(res / g["si"], 2) if g["si"] else None,
            "esperado": round(g["esp"], 1), "o_e": round(g["si"] / g["esp"], 2) if g["esp"] else None,
            "cr_aj": round(100 * (base + (g["si"] - g["esp"]) / res), 1) if res else None,
            "z": round(z, 2) if z is not None else None, "senal": senal,
            "retorno_regular_pct": round(100 * g["retorno"] / res, 1) if res else None,
            "deo_prom": round(sum(g["deo"]) / len(g["deo"])) if g["deo"] else None,
            "primeros_pct": round(100 * g["primer"] / g["servicios"], 1) if g["servicios"] else None,
            "vaquillonas_pct": round(100 * g["vaquillonas"] / g["servicios"], 1) if g["servicios"] else None,
        })
    return filas_out


def _ordenar(filas, dim, grupo_minimo=True):
    orden = _ORDEN.get(dim)
    if orden:
        pos = {n: i for i, n in enumerate(orden)}
        return sorted(filas, key=lambda f: pos.get(f["clave"], 99))
    if dim == "mes":
        return sorted(filas, key=lambda f: f["clave"])
    # inseminadores, toros, empresas: primero lo que se puede juzgar, y adentro lo mejor ajustado arriba
    return sorted(filas, key=lambda f: (f["senal"] == "pocos", f["clave"] == SIN_DATO, -(f["cr_aj"] or 0), -f["resueltos"]))


def _tambo(filas, esperada) -> dict:
    res = sum(1 for r in filas if r["res"] in ("si", "no"))
    si = sum(1 for r in filas if r["res"] == "si")
    lo, hi = wilson(si, res)
    return {"servicios": len(filas), "resueltos": res, "si": si,
            "pendientes": sum(1 for r in filas if r["res"] == "pendiente"),
            "sin_diagnostico": sum(1 for r in filas if r["res"] == "sin"),
            "cr": round(100 * si / res, 1) if res else None, "ic_bajo": lo, "ic_alto": hi,
            "sc": round(res / si, 2) if si else None,
            "animales": len({r["rp"] for r in filas}),
            "inseminadores": len({r["inseminador"] for r in filas if r["inseminador"]}),
            "toros": len({r["toro_clave"] for r in filas if r["toro_clave"]})}


def analizar(columnas, filas, desde: str, hasta: str, opcionales: dict | None = None) -> dict:
    """Todo lo que muestra la pestaña, a partir de las filas de `sql_servicios`."""
    h = datetime.date.fromisoformat(hasta)
    datos = preparar(columnas, filas, h)
    esperada = _Esperada(datos)
    f_ins = _factores(datos, _clave_de("inseminador"), esperada)
    f_toro = _factores(datos, _clave_de("toro"), esperada)
    f_emp = _factores(datos, _clave_de("empresa"), esperada)

    def mult(*pares):
        # Producto de los factores de OTRAS dimensiones (nunca la propia).
        return lambda r: math.prod(f.get(clave(r), 1.0) for f, clave in pares)

    ins, toro, emp = _clave_de("inseminador"), _clave_de("toro"), _clave_de("empresa")
    dims = {
        "inseminador": _evaluar(datos, ins, esperada, mult((f_toro, toro))),
        "toro": _evaluar(datos, toro, esperada, mult((f_ins, ins)),
                         nombre_de=lambda r: r.get("toro")),
        "empresa": _evaluar(datos, emp, esperada, mult((f_ins, ins))) if any(r["empresa"] for r in datos) else None,
        "sexado": _evaluar(datos, _clave_de("sexado"), esperada, mult((f_ins, ins))) if any(r["sexado"] for r in datos) else None,
    }
    for dim in ("clase", "deo", "servicio", "estacion", "mes"):
        dims[dim] = _evaluar(datos, _clave_de(dim), esperada)
    for dim, lista in list(dims.items()):
        if lista is not None:
            dims[dim] = _ordenar(lista, dim)
    if dims["mes"]:
        dims["mes"] = dims["mes"][-MESES_MAX:]

    avisos = []
    if not datos:
        avisos.append("No hay inseminaciones en el período elegido.")
    if datos and not any(r["inseminador"] for r in datos):
        avisos.append("Las inseminaciones no tienen inseminador cargado (el usuario de DelPro que las registró): "
                      "sin eso no se puede comparar a las personas.")
    if datos and not any(r["toro_clave"] for r in datos):
        avisos.append("Las inseminaciones no tienen toro ni semen cargado.")
    if opcionales is not None and opcionales.get("empresa") is None:
        avisos.append("La tabla de semen de esta base no tiene una columna de empresa: la comparación por empresa no está disponible.")
    elif dims["empresa"] is None and opcionales is not None:
        avisos.append("Hay columna de empresa en el semen, pero está vacía en las inseminaciones del período.")
    return {"desde": desde, "hasta": hasta, "tambo": _tambo(datos, esperada), "dimensiones": dims, "avisos": avisos,
            "reglas": {"min_resueltos": MIN_RESUELTOS, "z": Z, "ventana_pendiente": VENTANA_PENDIENTE},
            "etiquetas": dict(DIMENSIONES)}


def detalle(columnas, filas, hasta: str, dim: str, valor: str) -> dict:
    """Cómo le va a UN inseminador, toro o empresa según el tipo de vaca, contra lo que logra el tambo con ese mismo tipo.

    Es lo que contesta «¿es bueno con todas o solo con algunas?»: para cada tipo de vaca, días en leche, número de
    servicio y estación, la concepción de esa persona, la del tambo en el mismo grupo y si la diferencia se puede
    afirmar (`senal`)."""
    if dim not in ("inseminador", "toro", "empresa", "sexado"):
        raise ValueError("Dimensión no válida")
    h = datetime.date.fromisoformat(hasta)
    datos = preparar(columnas, filas, h)
    clave = _clave_de(dim)
    propios = [r for r in datos if (clave(r) if clave(r) is not None else SIN_DATO) == valor]
    salida = {"dim": dim, "valor": valor, "servicios": len(propios), "desgloses": {}}
    for sub in ("clase", "deo", "servicio", "estacion"):
        cl = _clave_de(sub)
        # Contra el tambo en ese mismo grupo (no contra su estrato fino: acá lo que se compara ES el grupo).
        tasas = {}
        for r in datos:
            if r["res"] in ("si", "no"):
                a = tasas.setdefault(cl(r), [0, 0])
                a[0] += 1 if r["res"] == "si" else 0
                a[1] += 1
        total = sum(a[1] for a in tasas.values())
        base = sum(a[0] for a in tasas.values()) / total if total else 0.0

        class _P:                      # misma interfaz que _Esperada, pero por el grupo que se está mirando
            global_ = base

            def __call__(self, r, _t=tasas, _c=cl, _b=base):
                a = _t.get(_c(r))
                return a[0] / a[1] if a and a[1] else _b
        filas_sub = _evaluar(propios, cl, _P())
        for f in filas_sub:
            a = tasas.get(f["clave"])
            f["cr_tambo"] = round(100 * a[0] / a[1], 1) if a and a[1] else None
        salida["desgloses"][sub] = _ordenar(filas_sub, sub)
    return salida
