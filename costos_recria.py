# -*- coding: utf-8 -*-
"""Análisis de Rentabilidad › Recría y vaquillona (21/12/2026, etapa 2).

Cuánto cuesta criar una vaquillona desde que nace hasta que pare por primera vez, etapa por etapa (guachera, recría 1, recría 2,
servicio y vaquillona preñada), con lo que se pierde en el camino (terneras que mueren, vaquillonas que quedan vacías y se
venden, preñeces que se caen). Con eso dice cuánto cuesta cada vaquillona PARIDA, si conviene criarla o comprarla preñada, si la
recría alcanza para reponer el rodeo y qué número llevar al costo por litro («vaquillonas a cargo» y «$ por cabeza al mes»).

DE DÓNDE SALE CADA NÚMERO (la misma regla que la etapa 1: nada inventado):
  * `cargado`  lo que el tambo escribió: precios, sueldos, plan sanitario, comida de la recría.
  * `delpro`   lo que LactIA leyó de DelPro con el botón «Traer de DelPro» (terneras nacidas, mortandad, edad al primer servicio,
               gestación): queda marcado como de DelPro hasta que el tambo lo cambie a mano.
Los valores de fábrica son TODOS cero y el plan sanitario arranca vacío: ninguna pantalla muestra un costo que nadie cargó.

LO QUE SE GUARDA son los DATOS (`costos_recria.json`, un juego por tambo, fuera de git: es plata del tambo), no los resultados:
la cuenta se rehace con `calcular` cada vez.

LA CUENTA, la misma de la pantalla y del resumen:
    cabezas que pagan cada etapa, por ternera que entra:  guachera 1 · recría 1 y 2 sobrevivientes · servicio sobrevivientes ·
                                                           vaquillona preñada = las que quedaron preñadas
    por vaquillona parida = Σ (costo por cabeza de cada etapa × cabezas que la pagan) ÷ las que llegan a parir, menos lo que se
                            recupera al vender las vacías
"""
import json
import os
import threading

RUTA = os.path.join(os.path.dirname(__file__), "costos_recria.json")
_lock = threading.Lock()

DM = 365.0 / 12.0                      # días por mes de la cuenta
ETAPAS_SANIDAD = ("Guachera", "Recría 1", "Recría 2", "Vaquillona preñada")
MAX_SANIDAD = 40
ETAPAS = ("r1", "r2", "vp")           # las tres etapas de recría que se cargan con comida y gastos por cabeza
NOMBRE_ETAPA = {"r1": "Recría 1", "r2": "Recría 2", "vp": "Vaquillona preñada"}

# clave -> (tope, rótulo). Todos van de 0 a su tope.
NUMEROS = {
    "terneras_anio": (100000, "terneras que entran por año"), "dias_guachera": (365, "días de guachera"),
    "edad_recria2": (60, "edad al pasar a recría 2"), "edad_servicio": (60, "edad al primer servicio"),
    "gestacion_dias": (400, "días de gestación"),
    "mort_guachera_pct": (100, "mortandad en guachera"), "mort_recria_pct": (100, "mortandad en recría"),
    "prenez_pct": (100, "preñez de las vaquillonas servidas"), "perdida_prenez_pct": (100, "pérdida de preñez hasta el parto"),
    "precio_vacia": (1e10, "precio de una vaquillona vacía"), "precio_litro": (1e9, "precio de la usina"),
    "precio_compra_prenada": (1e10, "precio de una vaquillona preñada comprada"),
    "honorarios_anio": (1e13, "honorarios del veterinario"),
    "sueldo_guachero": (1e13, "sueldo del guacherista"), "guachero_pct": (100, "parte del tiempo en la guachera"),
    "sueldo_recria": (1e13, "sueldo de la recría"),
    "vacas_total": (100000, "vacas totales"), "reposicion_pct": (100, "reposición anual"),
    "peso_adulto": (2000, "peso adulto"), "peso_servicio_pct": (100, "peso al servicio"), "peso_desleche": (500, "peso al desleche"),
    # Guachera
    "calostro": (1e9, "calostro y atención al nacer"), "leche_litros_dia": (30, "litros de leche o sustituto por día"),
    "leche_precio": (1e9, "precio del litro de leche o sustituto"), "iniciador_kg_dia": (10, "iniciador por día"),
    "iniciador_precio": (1e9, "precio del iniciador"), "otros_alimentos": (1e9, "otros alimentos de la guachera"),
    "instalaciones_valor": (1e13, "valor de las instalaciones"), "instalaciones_anios": (100, "años de las instalaciones"),
    "otros_gastos_guachera": (1e9, "otros gastos de la guachera"),
    # Servicio
    "srv_evaluacion": (1e9, "evaluación preservicio"), "srv_sincronizacion": (1e9, "sincronización"),
    "srv_semen_precio": (1e9, "precio de la dosis de semen"), "srv_dosis": (20, "dosis por vaquillona"),
    "srv_inseminacion": (1e9, "trabajo de inseminación"), "srv_toro": (1e9, "toro de repaso"),
    "srv_diagnostico": (1e9, "diagnóstico de preñez"), "srv_otros": (1e9, "otros del servicio"),
}
# Lo que se carga por etapa de recría: campo -> (tope, rótulo). La clave guardada es f"{campo}_{etapa}".
POR_ETAPA = {
    "pastura_mes": (1e9, "pastura y verdeos"), "silo_kg": (50, "silo por día"), "silo_precio": (1e9, "precio del silo"),
    "bal_kg": (50, "balanceado por día"), "bal_precio": (1e9, "precio del balanceado"), "rollos_mes": (1e9, "rollos y heno"),
    "minerales_mes": (1e9, "minerales y sales"), "tierra_mes": (1e9, "tierra"), "otros_mes": (1e9, "otros de la recría"),
}
for _e in ETAPAS:
    for _c, (_tope, _rot) in POR_ETAPA.items():
        NUMEROS[f"{_c}_{_e}"] = (_tope, f"{_rot} ({NOMBRE_ETAPA[_e]})")

# Las secciones de la pantalla, con los campos de cada una (la pantalla arma los formularios con esto).
GRUPOS = [
    ("rodeo", "El rodeo y los tiempos", ["terneras_anio", "dias_guachera", "edad_recria2", "edad_servicio", "gestacion_dias",
                                          "vacas_total", "reposicion_pct"]),
    ("perdidas", "Pérdidas, preñez y precios", ["mort_guachera_pct", "mort_recria_pct", "prenez_pct", "perdida_prenez_pct",
                                                  "precio_vacia", "precio_compra_prenada", "precio_litro"]),
    ("mano_de_obra", "Mano de obra y asesor", ["sueldo_guachero", "guachero_pct", "sueldo_recria", "honorarios_anio"]),
    ("peso", "Peso objetivo", ["peso_adulto", "peso_servicio_pct", "peso_desleche"]),
    ("guachera", "Guachera (por ternera)", ["calostro", "leche_litros_dia", "leche_precio", "iniciador_kg_dia", "iniciador_precio",
                                             "otros_alimentos", "instalaciones_valor", "instalaciones_anios", "otros_gastos_guachera"]),
    ("servicio", "Servicio (por vaquillona servida)", ["srv_evaluacion", "srv_sincronizacion", "srv_semen_precio", "srv_dosis",
                                                         "srv_inseminacion", "srv_toro", "srv_diagnostico", "srv_otros"]),
]
# Las etapas de recría con su lista de campos, para armar las tres columnas.
GRUPOS_ETAPA = [(e, NOMBRE_ETAPA[e], [f"{c}_{e}" for c in POR_ETAPA]) for e in ETAPAS]

# Rótulo y unidad de cada campo para la pantalla: clave -> (rótulo, unidad).
ETIQUETAS = {
    "terneras_anio": ("Terneras hembras que entran por año", "cabezas"), "dias_guachera": ("Días de guachera (hasta el desleche)", "días"),
    "edad_recria2": ("Edad al pasar a recría 2", "meses"), "edad_servicio": ("Edad al primer servicio", "meses"),
    "gestacion_dias": ("Días de gestación", "días"), "vacas_total": ("Vacas totales del tambo (ordeñe + secas)", "cabezas"),
    "reposicion_pct": ("Reposición anual que se busca", "% de las vacas"),
    "mort_guachera_pct": ("Mortandad en la guachera", "%"), "mort_recria_pct": ("Mortandad del desleche al servicio", "%"),
    "prenez_pct": ("Preñez de las vaquillonas servidas", "%"), "perdida_prenez_pct": ("Pérdida de preñez hasta el parto", "%"),
    "precio_vacia": ("Lo que se cobra por una vaquillona vacía", "$"), "precio_compra_prenada": ("Precio de una vaquillona preñada comprada", "$"),
    "precio_litro": ("Precio del litro que paga la usina", "$/L"),
    "sueldo_guachero": ("Guacherista: sueldo con cargas", "$/mes"), "guachero_pct": ("Parte de su tiempo en la guachera", "%"),
    "sueldo_recria": ("Mano de obra de la recría (sueldo con cargas)", "$/mes"), "honorarios_anio": ("Honorarios del veterinario para la recría", "$/año"),
    "peso_adulto": ("Peso de una vaca adulta", "kg"), "peso_servicio_pct": ("Peso al servicio", "% del adulto"), "peso_desleche": ("Peso al desleche", "kg"),
    "calostro": ("Calostro y atención al nacer", "$/ternera"), "leche_litros_dia": ("Leche o sustituto por día (promedio)", "L"),
    "leche_precio": ("Precio del litro de leche o sustituto", "$/L"), "iniciador_kg_dia": ("Iniciador por día (promedio)", "kg"),
    "iniciador_precio": ("Precio del iniciador", "$/kg"), "otros_alimentos": ("Otros alimentos (heno, fibra, aditivos)", "$/ternera"),
    "instalaciones_valor": ("Instalaciones de la guachera: lo que valen hoy", "$"), "instalaciones_anios": ("Años que duran las instalaciones", "años"),
    "otros_gastos_guachera": ("Otros gastos (cama, desinfectantes, flete)", "$/ternera"),
    "srv_evaluacion": ("Evaluación preservicio", "$/servida"), "srv_sincronizacion": ("Sincronización de celo", "$/servida"),
    "srv_semen_precio": ("Semen: precio de la dosis", "$"), "srv_dosis": ("Dosis por vaquillona servida (promedio)", "dosis"),
    "srv_inseminacion": ("Inseminación: trabajo", "$/servida"), "srv_toro": ("Toro de repaso", "$/servida"),
    "srv_diagnostico": ("Diagnóstico de preñez", "$/servida"), "srv_otros": ("Otros del servicio", "$/servida"),
}
_POR_ETAPA_ET = {"pastura_mes": ("Pastura y verdeos", "$/cabeza/mes"), "silo_kg": ("Silo: materia seca por día", "kg"),
                 "silo_precio": ("Silo: precio", "$/kg MS"), "bal_kg": ("Balanceado o grano por día", "kg"),
                 "bal_precio": ("Balanceado o grano: precio", "$/kg"), "rollos_mes": ("Rollos y heno", "$/cabeza/mes"),
                 "minerales_mes": ("Minerales y sales", "$/cabeza/mes"), "tierra_mes": ("Tierra (arriendo o lo que se cobraría)", "$/cabeza/mes"),
                 "otros_mes": ("Otros (alambrado, aguadas, fletes)", "$/cabeza/mes")}
for _e in ETAPAS:
    for _c, (_r, _u) in _POR_ETAPA_ET.items():
        ETIQUETAS[f"{_c}_{_e}"] = (_r, _u)


def datos_de_fabrica() -> dict:
    """Un juego en blanco: ceros, sin plan sanitario y sin nada marcado como de DelPro."""
    base = {k: 0.0 for k in NUMEROS}
    base["sanidad"] = []
    base["origen"] = {}
    return base


# --------------------------------------------------------------------------------------------------------------------
# Validar lo que llega de la pantalla
# --------------------------------------------------------------------------------------------------------------------
def _numero(valor, clave):
    tope, rotulo = NUMEROS[clave]
    if valor is None or valor == "":
        return 0.0
    if isinstance(valor, bool):
        raise ValueError(f"{rotulo}: tiene que ser un número.")
    try:
        n = float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(f"{rotulo}: tiene que ser un número.") from None
    if n != n or n in (float("inf"), float("-inf")):
        raise ValueError(f"{rotulo}: tiene que ser un número.")
    if n < 0:
        raise ValueError(f"{rotulo}: no puede ser negativo.")
    if n > tope:
        raise ValueError(f"{rotulo}: es demasiado grande.")
    return n


def _item_sanidad(it, i):
    if not isinstance(it, dict):
        raise ValueError(f"Plan sanitario, renglón {i + 1}: formato inválido.")
    etapa = str(it.get("etapa") or "")
    if etapa not in ETAPAS_SANIDAD:
        raise ValueError(f"Plan sanitario, renglón {i + 1}: elegí la etapa.")
    try:
        dosis = float(str(it.get("dosis") or 0).replace(",", "."))
        precio = float(str(it.get("precio") or 0).replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(f"Plan sanitario, renglón {i + 1}: dosis y precio tienen que ser números.") from None
    if not (0 <= dosis <= 100) or not (0 <= precio <= 1e9) or dosis != dosis or precio != precio:
        raise ValueError(f"Plan sanitario, renglón {i + 1}: dosis (hasta 100) o precio fuera de rango.")
    return {"nombre": str(it.get("nombre") or "").strip()[:80], "etapa": etapa, "dosis": dosis, "precio": precio}


def limpiar(datos) -> dict:
    """Los datos ya validados y completos (lo que falta queda en cero). Levanta ValueError con el motivo en castellano."""
    if not isinstance(datos, dict):
        raise ValueError("Datos inválidos.")
    salida = datos_de_fabrica()
    for clave in NUMEROS:
        if clave in datos:
            salida[clave] = _numero(datos[clave], clave)
    items = datos.get("sanidad") or []
    if not isinstance(items, list) or len(items) > MAX_SANIDAD:
        raise ValueError(f"Plan sanitario: hasta {MAX_SANIDAD} renglones.")
    salida["sanidad"] = [_item_sanidad(it, i) for i, it in enumerate(items)]
    origen = datos.get("origen") or {}
    if isinstance(origen, dict):
        salida["origen"] = {k: "delpro" for k, v in origen.items() if k in NUMEROS and v == "delpro"}
    return salida


# --------------------------------------------------------------------------------------------------------------------
# La cuenta
# --------------------------------------------------------------------------------------------------------------------
def _div(a, b):
    return a / b if b else 0.0


def _solape(a, b, m):
    """Cuánto del mes de vida `m` (el intervalo (m-1, m]) cae dentro de [a, b]."""
    return max(0.0, min(float(m), b) - max(m - 1.0, a))


def calcular(d: dict) -> dict:
    """La cuenta completa de un juego ya limpiado. Sin lo mínimo (o con edades que no cierran) `completo` es False y `falta` dice qué:
    nunca un costo armado con ceros que parezca una medición."""
    t = d["terneras_anio"]
    mg = d["dias_guachera"] / DM
    r1 = d["edad_recria2"] - mg
    r2 = d["edad_servicio"] - d["edad_recria2"]
    mp = d["gestacion_dias"] / DM
    edad_parto = d["edad_servicio"] + mp

    falta = []
    for clave, texto in (("terneras_anio", "las terneras que entran por año"), ("dias_guachera", "los días de guachera"),
                         ("edad_recria2", "la edad al pasar a recría 2"), ("edad_servicio", "la edad al primer servicio"),
                         ("gestacion_dias", "los días de gestación"), ("prenez_pct", "la preñez de las vaquillonas servidas")):
        if d[clave] <= 0:
            falta.append(texto)
    problemas = []
    if d["edad_recria2"] > 0 and d["dias_guachera"] > 0 and r1 <= 0:
        problemas.append("La edad de pasar a recría 2 tiene que ser mayor que lo que dura la guachera.")
    if d["edad_servicio"] > 0 and d["edad_recria2"] > 0 and r2 <= 0:
        problemas.append("La edad al primer servicio tiene que ser mayor que la de pasar a recría 2.")
    if falta or problemas:
        partes = []
        if falta:
            partes.append("Falta cargar " + ", ".join(falta) + ".")
        partes.extend(problemas)
        return {"completo": False, "falta": " ".join(partes)}

    sobreviven_g = 1 - d["mort_guachera_pct"] / 100.0
    llegan_servicio = sobreviven_g * (1 - d["mort_recria_pct"] / 100.0)
    prenadas = llegan_servicio * d["prenez_pct"] / 100.0
    paren = prenadas * (1 - d["perdida_prenez_pct"] / 100.0)
    vacias = llegan_servicio - prenadas
    if paren <= 0:
        return {"completo": False, "falta": "Con esa mortandad y esa preñez ninguna ternera llega a parir: revisá los porcentajes."}
    cabezas_recria = t * (sobreviven_g * (r1 + r2) + prenadas * mp) / 12.0
    terneras_guachera = t * mg / 12.0

    # Plan sanitario por etapa (lo que cuesta cada cabeza en toda la etapa).
    san = {e: 0.0 for e in ETAPAS_SANIDAD}
    for it in d["sanidad"]:
        san[it["etapa"]] += it["dosis"] * it["precio"]

    # Guachera, por ternera.
    alim_g = (d["calostro"] + d["leche_litros_dia"] * d["leche_precio"] * d["dias_guachera"]
              + d["iniciador_kg_dia"] * d["iniciador_precio"] * d["dias_guachera"] + d["otros_alimentos"])
    mano_g = _div(d["sueldo_guachero"] * d["guachero_pct"] / 100.0 * 12.0, t)
    instal_g = _div(_div(d["instalaciones_valor"], d["instalaciones_anios"]), t)
    otros_g = d["otros_gastos_guachera"]
    total_g = alim_g + san["Guachera"] + mano_g + instal_g + otros_g
    guachera = {"alimentacion": alim_g, "sanidad": san["Guachera"], "mano_de_obra": mano_g, "instalaciones": instal_g + otros_g,
                "total": total_g, "mes": _div(total_g, mg), "dia": _div(total_g, d["dias_guachera"]),
                "litros_por_ternera": d["leche_litros_dia"] * d["dias_guachera"]}

    # Recría y vaquillona preñada, por cabeza (al mes y en toda la etapa).
    mano_cab_mes = _div(d["sueldo_recria"], cabezas_recria)
    meses_de = {"r1": r1, "r2": r2, "vp": mp}
    san_de = {"r1": san["Recría 1"], "r2": san["Recría 2"], "vp": san["Vaquillona preñada"]}
    etapas = {}
    for e in ETAPAS:
        g = lambda c, e=e: d[f"{c}_{e}"]  # noqa: E731 - lector corto del campo de esta etapa
        meses = meses_de[e]
        alim_mes = g("pastura_mes") + g("silo_kg") * g("silo_precio") * DM + g("bal_kg") * g("bal_precio") * DM + g("rollos_mes") + g("minerales_mes")
        mes = {"alimentacion": alim_mes, "sanidad": _div(san_de[e], meses), "mano_de_obra": mano_cab_mes,
               "tierra": g("tierra_mes"), "otros": g("otros_mes")}
        mes["total"] = sum(mes.values())
        etapa = {k: v * meses for k, v in mes.items()}
        etapa["sanidad"] = san_de[e]
        etapa["total"] = sum(v for k, v in etapa.items() if k != "total")
        etapas[e] = {"nombre": NOMBRE_ETAPA[e], "meses": meses, "por_mes": mes, "en_etapa": etapa}

    # Servicio.
    srv_servida = (d["srv_evaluacion"] + d["srv_sincronizacion"] + d["srv_semen_precio"] * d["srv_dosis"] + d["srv_inseminacion"]
                   + d["srv_toro"] + d["srv_diagnostico"] + d["srv_otros"])
    prenez = d["prenez_pct"] / 100.0
    servicio = {"por_servida": srv_servida, "por_prenada": _div(srv_servida, prenez),
                "semen_por_prenez": _div(d["srv_semen_precio"] * d["srv_dosis"], prenez)}

    # La matriz rubro × etapa (columnas: guachera, recría 1, recría 2, servicio, vaquillona preñada).
    vet_g = _div(d["honorarios_anio"], t)
    cab = [1.0, sobreviven_g, sobreviven_g, llegan_servicio, prenadas]
    columnas = ["Guachera", "Recría 1", "Recría 2", "Servicio", "Vaquillona preñada"]
    e1, e2, e3 = etapas["r1"]["en_etapa"], etapas["r2"]["en_etapa"], etapas["vp"]["en_etapa"]
    filas_def = [
        ("alimentacion", "Alimentación", [alim_g, e1["alimentacion"], e2["alimentacion"], 0.0, e3["alimentacion"]]),
        ("sanidad", "Sanidad", [san["Guachera"], e1["sanidad"], e2["sanidad"], 0.0, e3["sanidad"]]),
        ("mano_de_obra", "Mano de obra", [mano_g, e1["mano_de_obra"], e2["mano_de_obra"], 0.0, e3["mano_de_obra"]]),
        ("tierra", "Tierra", [0.0, e1["tierra"], e2["tierra"], 0.0, e3["tierra"]]),
        ("instalaciones", "Instalaciones y otros", [instal_g + otros_g, e1["otros"], e2["otros"], 0.0, e3["otros"]]),
        ("servicio", "Servicio", [0.0, 0.0, 0.0, srv_servida, 0.0]),
        ("veterinario", "Veterinario o asesor", [vet_g, 0.0, 0.0, 0.0, 0.0]),
    ]
    rubros = []
    for clave, nombre, vals in filas_def:
        por_cabeza = sum(vals)
        por_parida = sum(v * c for v, c in zip(vals, cab)) / paren
        rubros.append({"clave": clave, "nombre": nombre, "etapas": vals, "por_cabeza": por_cabeza, "por_parida": por_parida})
    col_totales = [sum(r["etapas"][i] for r in rubros) for i in range(5)]
    sin_recupero = sum(r["por_parida"] for r in rubros)
    recupero = -_div(vacias * d["precio_vacia"], paren)
    costo_parida = sin_recupero + recupero
    for r in rubros:
        r["pct"] = _div(r["por_parida"], costo_parida) * 100.0 if costo_parida > 0 else None

    # ¿Criarla o comprarla preñada? (la cuenta termina en el diagnóstico de preñez: la comprada también hay que alimentarla hasta el parto)
    criar_prenada = (sum(c * k for c, k in zip(col_totales[:4], cab[:4])) - vacias * d["precio_vacia"]) / prenadas if prenadas > 0 else None
    comprar = d["precio_compra_prenada"] or None
    # Reposición del rodeo.
    paren_anio = t * paren
    necesarias = d["vacas_total"] * d["reposicion_pct"] / 100.0
    # Lo que va al costo por litro.
    costo_anio = t * (sum(c * k for c, k in zip(col_totales, cab)) - vacias * d["precio_vacia"])
    cabezas_a_cargo = terneras_guachera + cabezas_recria

    # Mes a mes de una vaquillona viva (sin pérdidas): lo que se gasta en cada mes de vida y lo acumulado.
    vet_mes = _div(vet_g, edad_parto)
    mes_servicio = int(-(-d["edad_servicio"] // 1))  # techo: el mes de vida que contiene la edad al servicio
    meses_tabla, acumulado = [], 0.0
    for m in range(1, int(-(-edad_parto // 1)) + 1):
        costo = (_solape(0, mg, m) * guachera["mes"] + _solape(mg, d["edad_recria2"], m) * etapas["r1"]["por_mes"]["total"]
                 + _solape(d["edad_recria2"], d["edad_servicio"], m) * etapas["r2"]["por_mes"]["total"]
                 + _solape(d["edad_servicio"], edad_parto, m) * etapas["vp"]["por_mes"]["total"]
                 + _solape(0, edad_parto, m) * vet_mes + (srv_servida if m == mes_servicio else 0.0))
        acumulado += costo
        etapa_m = ("Guachera" if m - 1 < mg else "Recría 1" if m - 1 < d["edad_recria2"] else "Recría 2" if m - 1 < d["edad_servicio"]
                   else "Vaquillona preñada")
        meses_tabla.append({"mes": m, "etapa": etapa_m, "costo": costo, "acumulado": acumulado,
                            "litros": _div(acumulado, d["precio_litro"]) if d["precio_litro"] > 0 else None})

    peso_servicio = d["peso_adulto"] * d["peso_servicio_pct"] / 100.0
    dias_a_servicio = (d["edad_servicio"] - mg) * DM
    return {
        "completo": True, "falta": None,
        "tiempos": {"meses_guachera": mg, "meses_recria1": r1, "meses_recria2": r2, "meses_prenez": mp, "edad_primer_parto": edad_parto},
        "supervivencia": {"sobreviven_guachera": sobreviven_g, "llegan_servicio": llegan_servicio, "prenadas": prenadas,
                          "paren": paren, "vacias": vacias},
        "cabezas": {"terneras_guachera": terneras_guachera, "recria": cabezas_recria, "a_cargo": cabezas_a_cargo},
        "peso": {"servicio": peso_servicio if peso_servicio > 0 else None,
                 "ganancia_diaria": ((peso_servicio - d["peso_desleche"]) / dias_a_servicio) if peso_servicio > 0 and dias_a_servicio > 0 else None},
        "guachera": guachera, "etapas": etapas, "servicio": servicio,
        "columnas": columnas, "cabezas_por_etapa": cab, "rubros": rubros, "totales_etapa": col_totales,
        "por_cabeza_total": sum(col_totales), "sin_recupero": sin_recupero, "recupero_vacias": recupero,
        "costo_parida": costo_parida, "por_mes": _div(costo_parida, edad_parto),
        "litros_equivalentes": _div(costo_parida, d["precio_litro"]) if d["precio_litro"] > 0 else None,
        "criar_o_comprar": {"criar": criar_prenada, "comprar": comprar,
                            "diferencia": (comprar - criar_prenada) if (comprar and criar_prenada is not None) else None},
        "reposicion": {"paren_anio": paren_anio, "necesarias": necesarias, "balance": paren_anio - necesarias},
        "anual": {"costo": costo_anio, "por_mes": costo_anio / 12.0},
        "para_el_costo": {"recria_cabezas": cabezas_a_cargo, "recria_mes_cabeza": _div(costo_anio / 12.0, cabezas_a_cargo)},
        "mes_a_mes": meses_tabla,
    }


# --------------------------------------------------------------------------------------------------------------------
# Lo guardado
# --------------------------------------------------------------------------------------------------------------------
def _leer_todo() -> dict:
    try:
        with open(RUTA, encoding="utf-8") as f:
            datos = json.load(f)
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def _escribir_todo(todo: dict) -> None:
    temporal = RUTA + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(todo, f, ensure_ascii=False, indent=1)
    os.replace(temporal, RUTA)


def leer(tambo: str) -> dict:
    """({datos, guardado}). Sin nada guardado (o con un archivo dañado) sale en blanco."""
    with _lock:
        guardado = _leer_todo().get(tambo)
    if isinstance(guardado, dict):
        try:
            return {"datos": limpiar(guardado), "guardado": True}
        except ValueError:
            pass
    return {"datos": datos_de_fabrica(), "guardado": False}


def guardar(tambo: str, datos) -> dict:
    limpios = limpiar(datos)
    with _lock:
        todo = _leer_todo()
        todo[tambo] = limpios
        _escribir_todo(todo)
    return limpios


def borrar(tambo: str) -> bool:
    with _lock:
        todo = _leer_todo()
        if tambo not in todo:
            return False
        del todo[tambo]
        _escribir_todo(todo)
    return True
