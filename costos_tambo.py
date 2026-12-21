# -*- coding: utf-8 -*-
"""Análisis de Rentabilidad › Costo por litro (21/12/2026, etapa 1).

Cuánto cuesta producir cada litro de leche de un tambo y cuánto queda contra lo que paga la usina, mes a mes. Es la cuenta
clásica del costo por litro: SEIS rubros (alimentación, mano de obra, sanidad y reproducción, energía y ordeñe, gastos
fijos, amortizaciones), menos lo que se vende de carne (terneros y descarte), sobre los litros del mes.

DE DÓNDE SALE CADA NÚMERO. Es lo que más importa de esta pantalla, y la regla es la de todo LactIA: nada inventado.
  * `mixer`    el costo de la comida que LactIA mide con el sistema del mixer y los precios de los insumos (Alimentación›
               «Litros libres»); el tambo lo trae a la carga con un botón y queda guardado como un número del mes.
  * `cargado`  lo que el tambo escribió (sueldos, luz, arriendo…): no hay ningún sistema conectado donde esté.
Cada renglón de la cuenta dice cuál de las dos es, para que nadie lea como medido lo que es una estimación a mano.

LO QUE SE GUARDA son los DATOS del mes (`costos_tambos.json`, por tambo, fuera de git: son plata del tambo, no del repo), no
los resultados: el cálculo se rehace cada vez con `calcular`, así que corregir la fórmula corrige también los meses viejos.
Los valores de fábrica son TODOS cero: ninguna pantalla muestra un costo que nadie cargó.

LA CUENTA (la misma en la pantalla, en el equilibrio y en los 12 meses, porque sale de esta sola función):
    litros      = vacas en ordeñe × litros por vaca por día × días
    ingreso     = litros × precio de la usina
    mediero     = % × (ingreso + % de la carne si cobra también de la carne)     ← sube con el precio
    costo neto  = suma de los seis rubros − venta de carne
    por litro   = costo neto ÷ litros                 queda = precio − costo por litro
    EQUILIBRIO  el precio al que el mes da cero: como el mediero cobra un % de la leche, de cada peso que sube el litro al
                tambo le llega (1 − %), así que no alcanza con dividir el costo por los litros.
"""
import json
import os
import re
import threading

RUTA = os.path.join(os.path.dirname(__file__), "costos_tambos.json")
_lock = threading.Lock()

# Cuántos meses puede tener guardados un tambo: cuatro años sobran para comparar y evitan que un archivo crezca sin tope.
MAX_MESES = 60
MAX_BIENES = 12
MES_RE = re.compile(r"^(20\d\d)-(0[1-9]|1[0-2])$")
# Variaciones del precio de la usina que se muestran en «Equilibrio y escenarios».
ESCENARIOS = (-20, -10, -5, 0, 5, 10)

# Campos numéricos: clave -> (tope, rótulo para el error). Todos van de 0 a su tope.
NUMEROS = {
    "vacas_ordeno": (100000, "vacas en ordeñe"), "vacas_total": (100000, "vacas totales"),
    "litros_vaca_dia": (200, "litros por vaca por día"), "dias": (31, "días del mes"),
    "precio_litro": (1e9, "precio de la usina"),
    "silo_kg_ms": (100, "kilos de silo"), "silo_precio": (1e9, "precio del silo"),
    "balanceado_kg": (100, "kilos de balanceado"), "balanceado_precio": (1e9, "precio del balanceado"),
    "alim_mixer_litro": (1e9, "costo de alimentación por litro"),
    "pasto_vaca_mes": (1e12, "pastura por vaca"), "seca_vaca_mes": (1e12, "vaca seca por mes"),
    "recria_cabezas": (100000, "vaquillonas en recría"), "recria_mes_cabeza": (1e12, "recría por cabeza"),
    "mediero_pct": (100, "% del tambero"), "sueldos": (1e13, "sueldos"), "cargas_pct": (200, "cargas sociales"),
    "sanidad_vaca_anio": (1e12, "sanidad por vaca"), "repro_vaca_anio": (1e12, "reproducción por vaca"),
    "veterinario_mes": (1e13, "veterinario y asesor"),
    "luz": (1e13, "luz"), "gasoil": (1e13, "gasoil"), "mantenimiento": (1e13, "mantenimiento"),
    "insumos_ordeno": (1e13, "insumos de ordeñe"), "otros_fijos": (1e13, "otros gastos fijos"),
    "arriendo": (1e13, "arriendo"), "venta_carne": (1e13, "venta de carne"),
}
# Qué rubro/renglón de la pantalla alimenta cada campo: la pantalla arma los formularios con esto.
GRUPOS = [
    ("tambo", "El tambo y el mes", ["vacas_ordeno", "vacas_total", "litros_vaca_dia", "dias", "precio_litro"]),
    ("alimentacion", "Alimentación", ["alim_mixer_litro", "silo_kg_ms", "silo_precio", "balanceado_kg", "balanceado_precio",
                                      "pasto_vaca_mes", "seca_vaca_mes", "recria_cabezas", "recria_mes_cabeza"]),
    ("mano_de_obra", "Mano de obra", ["mediero_pct", "mediero_carne", "sueldos", "cargas_pct"]),
    ("sanidad", "Sanidad y reproducción", ["sanidad_vaca_anio", "repro_vaca_anio", "veterinario_mes"]),
    ("energia", "Energía, ordeñe y gastos fijos", ["luz", "gasoil", "mantenimiento", "insumos_ordeno", "otros_fijos", "arriendo"]),
    ("carne", "Ventas de carne", ["venta_carne"]),
]
# Lo que se arrastra de un mes al siguiente al abrir un mes nuevo: todo menos lo del mes en sí (los litros por vaca y el precio
# cambian solos y arrastrarlos pasaría por «medido» un número viejo).
NO_SE_ARRASTRA = {"precio_litro", "alim_mixer_litro", "venta_carne"}


def datos_de_fabrica() -> dict:
    """Un mes en blanco: ceros. `dias` arranca en 30 y el mediero no cobra de la carne."""
    base = {k: 0.0 for k in NUMEROS}
    base["dias"] = 30.0
    base["mediero_carne"] = False
    base["bienes"] = []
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


def _bien(b, i):
    if not isinstance(b, dict):
        raise ValueError(f"Bien {i + 1}: formato inválido.")
    nombre = str(b.get("nombre") or "").strip()[:80]
    try:
        valor = float(str(b.get("valor") or 0).replace(",", "."))
        anios = float(str(b.get("anios") or 0).replace(",", "."))
        residual = float(str(b.get("residual_pct") or 0).replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(f"Bien {i + 1}: valor, años y residual tienen que ser números.") from None
    if not (0 <= valor <= 1e13) or not (0 <= anios <= 100) or not (0 <= residual <= 100):
        raise ValueError(f"Bien {i + 1}: valor, años (hasta 100) y residual (0 a 100 %) fuera de rango.")
    return {"nombre": nombre, "valor": valor, "anios": anios, "residual_pct": residual}


def limpiar(datos) -> dict:
    """Los datos de un mes ya validados y completos (lo que falta queda en cero). Levanta ValueError con el motivo en
    castellano si algo no es válido: la pantalla lo muestra tal cual."""
    if not isinstance(datos, dict):
        raise ValueError("Datos inválidos.")
    salida = datos_de_fabrica()
    for clave in NUMEROS:
        if clave in datos:
            salida[clave] = _numero(datos[clave], clave)
    if salida["dias"] < 1:
        raise ValueError("Días del mes: tiene que ser de 1 a 31.")
    salida["mediero_carne"] = bool(datos.get("mediero_carne"))
    bienes = datos.get("bienes") or []
    if not isinstance(bienes, list) or len(bienes) > MAX_BIENES:
        raise ValueError(f"Bienes: hasta {MAX_BIENES}.")
    salida["bienes"] = [_bien(b, i) for i, b in enumerate(bienes)]
    return salida


def mes_valido(mes) -> str:
    mes = str(mes or "")
    if not MES_RE.match(mes):
        raise ValueError("El mes tiene que ser AAAA-MM, por ejemplo 2026-11.")
    return mes


# --------------------------------------------------------------------------------------------------------------------
# La cuenta
# --------------------------------------------------------------------------------------------------------------------
def _calcular_con_precio(d: dict, precio: float) -> dict:
    vo = d["vacas_ordeno"]
    vt = max(d["vacas_total"], vo)
    secas = vt - vo
    dias = d["dias"] or 30.0
    litros = vo * d["litros_vaca_dia"] * dias
    ingreso = litros * precio
    pct = d["mediero_pct"] / 100.0
    pct_carne = pct if d["mediero_carne"] else 0.0
    carne = d["venta_carne"]

    # Alimentación: si el tambo trajo el costo medido con el mixer, ese número reemplaza al silo y el balanceado de las vacas
    # en ordeñe (el mixer ya los incluye); lo demás (pastura, secas, recría) no pasa por el mixer y se carga igual.
    usa_mixer = d["alim_mixer_litro"] > 0
    if usa_mixer:
        del_mixer = litros * d["alim_mixer_litro"]
        silo = balanceado = 0.0
    else:
        del_mixer = 0.0
        silo = vo * dias * d["silo_kg_ms"] * d["silo_precio"]
        balanceado = vo * dias * d["balanceado_kg"] * d["balanceado_precio"]
    pasto = vo * d["pasto_vaca_mes"]
    secas_costo = secas * d["seca_vaca_mes"]
    recria = d["recria_cabezas"] * d["recria_mes_cabeza"]
    alimentacion = del_mixer + silo + balanceado + pasto + secas_costo + recria

    mediero = pct * ingreso + pct_carne * carne
    sueldos = d["sueldos"] * (1 + d["cargas_pct"] / 100.0)
    mano_de_obra = mediero + sueldos
    sanidad = vt * (d["sanidad_vaca_anio"] + d["repro_vaca_anio"]) / 12.0 + d["veterinario_mes"]
    energia = d["luz"] + d["gasoil"] + d["mantenimiento"] + d["insumos_ordeno"]
    fijos = d["otros_fijos"] + d["arriendo"]
    bienes = []
    for b in d["bienes"]:
        anual = b["valor"] * (1 - b["residual_pct"] / 100.0) / b["anios"] if b["anios"] > 0 else 0.0
        bienes.append({**b, "por_anio": anual, "por_mes": anual / 12.0})
    amortizaciones = sum(b["por_mes"] for b in bienes)

    total = alimentacion + mano_de_obra + sanidad + energia + fijos + amortizaciones
    neto = total - carne
    costo_litro = neto / litros if litros > 0 else 0.0
    queda_litro = precio - costo_litro
    return {
        "litros": litros, "ingreso": ingreso, "precio": precio, "vacas_ordeno": vo, "vacas_total": vt, "secas": secas,
        "alimentacion": alimentacion, "mano_de_obra": mano_de_obra, "mediero": mediero, "sueldos_con_cargas": sueldos,
        "sanidad": sanidad, "energia": energia, "fijos": fijos, "amortizaciones": amortizaciones, "bienes": bienes,
        "detalle_alimentacion": {"mixer": del_mixer, "silo": silo, "balanceado": balanceado, "pastura": pasto,
                                 "secas": secas_costo, "recria": recria, "usa_mixer": usa_mixer},
        "total": total, "carne": carne, "neto": neto, "costo_litro": costo_litro, "queda_litro": queda_litro,
        "resultado": ingreso - neto, "pct_mediero": pct, "pct_carne": pct_carne,
    }


def calcular(d: dict) -> dict:
    """La cuenta completa de un mes ya limpiado (`limpiar`): rubros, por litro, equilibrio y escenarios de precio.

    Sin litros o sin precio NO hay costo por litro: `completo` es False y la pantalla dice qué falta en vez de mostrar un cero
    que parece una medición."""
    c = _calcular_con_precio(d, d["precio_litro"])
    falta = []
    if c["litros"] <= 0:
        falta.append("las vacas en ordeñe y los litros por vaca")
    if d["precio_litro"] <= 0:
        falta.append("el precio de la usina")
    c["completo"] = not falta
    c["falta"] = ("Falta cargar " + " y ".join(falta) + ".") if falta else None

    total = c["total"] or 0.0
    rubros = [("alimentacion", "Alimentación", c["alimentacion"]),
              ("mano_de_obra", "Mano de obra (tambero y sueldos)", c["mano_de_obra"]),
              ("sanidad", "Sanidad y reproducción", c["sanidad"]),
              ("energia", "Energía y ordeñe", c["energia"]),
              ("fijos", "Gastos fijos y arrendamiento", c["fijos"]),
              ("amortizaciones", "Amortizaciones", c["amortizaciones"])]
    mixer = c["detalle_alimentacion"]["usa_mixer"]
    c["rubros"] = [{"clave": k, "nombre": n, "mes": v,
                    "litro": v / c["litros"] if c["litros"] > 0 else None,
                    "pct": v / total * 100 if total > 0 else None,
                    "origen": "mixer" if (k == "alimentacion" and mixer) else "cargado"} for k, n, v in rubros]

    # Equilibrio: el precio al que el resultado del mes da cero. Lo que cobra el mediero depende del precio, así que se
    # despeja:  precio·L·(1−%) = costos sin el mediero − carne·(1 − % de la carne)
    sin_mediero = c["total"] - c["mediero"]
    resto = sin_mediero - c["carne"] * (1 - c["pct_carne"])
    base = c["litros"] * (1 - c["pct_mediero"])
    c["precio_equilibrio"] = resto / base if base > 0 else None
    # Litros por vaca por día que hacen falta para empatar al precio de hoy. El costo variable (comida por litro, mediero) sigue
    # a los litros, así que esta cuenta es una aproximación: se calcula con el mismo despeje, dejando fijos los rubros que no
    # dependen de los litros (todo menos el mixer, silo, balanceado y el mediero).
    c["litros_equilibrio_vaca_dia"] = None
    if d["vacas_ordeno"] > 0 and d["precio_litro"] > 0 and c["pct_mediero"] < 1:
        det = c["detalle_alimentacion"]
        variable_litro = (d["alim_mixer_litro"] if det["usa_mixer"] else 0.0)
        por_vaca_dia = 0.0 if det["usa_mixer"] else (d["silo_kg_ms"] * d["silo_precio"] + d["balanceado_kg"] * d["balanceado_precio"])
        fijo = (c["total"] - c["mediero"] - det["mixer"] - det["silo"] - det["balanceado"]) - c["carne"] * (1 - c["pct_carne"])
        # fijo + (por_vaca_dia × vacas × días) = ingreso·(1−%) − litros·variable_litro ; litros = vacas × lpd × días
        vacas_dias = d["vacas_ordeno"] * (d["dias"] or 30.0)
        denom = vacas_dias * (d["precio_litro"] * (1 - c["pct_mediero"]) - variable_litro)
        numer = fijo + por_vaca_dia * vacas_dias
        if denom > 0:
            c["litros_equilibrio_vaca_dia"] = numer / denom * 1.0
            # (denom ya incluye vacas·días; numer/denom da litros por vaca por día)
    c["escenarios"] = [{"pct": p, "precio": c["precio"] * (1 + p / 100.0),
                        **{k: v for k, v in _calcular_con_precio(d, d["precio_litro"] * (1 + p / 100.0)).items()
                           if k in ("costo_litro", "queda_litro", "resultado")}}
                       for p in ESCENARIOS]
    return c


def resumen_mes(mes: str, d: dict) -> dict:
    """Una fila del tablero de 12 meses."""
    c = calcular(d)
    return {"mes": mes, "completo": c["completo"], "litros": c["litros"], "precio": c["precio"],
            "costo_litro": c["costo_litro"] if c["completo"] else None,
            "queda_litro": c["queda_litro"] if c["completo"] else None,
            "resultado": c["resultado"] if c["completo"] else None}


def anual(filas: list) -> dict:
    """Los totales del tablero: litros y resultado de los meses COMPLETOS, y el costo por litro promedio ponderado por litros
    (un mes con más litros pesa más: promediar los costos por litro sin ponderar da otro número)."""
    ok = [f for f in filas if f["completo"]]
    litros = sum(f["litros"] for f in ok)
    return {"meses": len(ok), "litros": litros, "resultado": sum(f["resultado"] for f in ok),
            "costo_litro": (sum(f["costo_litro"] * f["litros"] for f in ok) / litros) if litros > 0 else None,
            "precio": (sum(f["precio"] * f["litros"] for f in ok) / litros) if litros > 0 else None}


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


def meses_guardados(tambo: str) -> dict:
    """{mes: datos limpios} del tambo. Un mes que no se pueda leer se saltea: un archivo tocado a mano no tira la pantalla."""
    salida = {}
    with _lock:
        guardado = ((_leer_todo().get(tambo) or {}).get("meses")) or {}
    for mes, datos in guardado.items():
        try:
            salida[mes_valido(mes)] = limpiar(datos)
        except ValueError:
            continue
    return dict(sorted(salida.items()))


def mes_de(tambo: str, mes: str) -> dict:
    """({datos, guardado, copiado_de}). Si el mes no está guardado, sale del último mes anterior (menos lo que no se arrastra:
    el precio, el costo del mixer y la venta de carne) o, sin ninguno, en blanco: `copiado_de` dice de cuál."""
    mes = mes_valido(mes)
    todos = meses_guardados(tambo)
    if mes in todos:
        return {"datos": todos[mes], "guardado": True, "copiado_de": None}
    anteriores = [m for m in todos if m < mes]
    if not anteriores:
        return {"datos": datos_de_fabrica(), "guardado": False, "copiado_de": None}
    origen = anteriores[-1]
    datos = dict(todos[origen])
    for clave in NO_SE_ARRASTRA:
        datos[clave] = 0.0
    return {"datos": datos, "guardado": False, "copiado_de": origen}


def guardar(tambo: str, mes: str, datos) -> dict:
    mes = mes_valido(mes)
    limpios = limpiar(datos)
    with _lock:
        todo = _leer_todo()
        meses = todo.setdefault(tambo, {}).setdefault("meses", {})
        if mes not in meses and len(meses) >= MAX_MESES:
            raise ValueError(f"Hay {MAX_MESES} meses guardados: quitá alguno antes de agregar otro.")
        meses[mes] = limpios
        _escribir_todo(todo)
    return limpios


def borrar(tambo: str, mes: str) -> bool:
    mes = mes_valido(mes)
    with _lock:
        todo = _leer_todo()
        meses = (todo.get(tambo) or {}).get("meses") or {}
        if mes not in meses:
            return False
        del meses[mes]
        _escribir_todo(todo)
    return True


def tablero(tambo: str) -> dict:
    """Los meses guardados con su resultado y los totales (la pestaña «12 meses»: los últimos doce)."""
    filas = [resumen_mes(m, d) for m, d in meses_guardados(tambo).items()][-12:]
    return {"filas": filas, "anual": anual(filas)}
