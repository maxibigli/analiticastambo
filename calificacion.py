# -*- coding: utf-8 -*-
"""La calificación del ordeño de cada tambo: cuánto pesa cada componente, contra qué objetivo de colocación se mide y cuánta
sala parada se acepta. Se configura en ⚙ Configuración › ⏱️ Calificación de ordeño y la usan Rutina, Evolución, el Tablero y
el aviso de las horas fijas.

Se guarda en la configuración de cada tambo (`configuracion_tambo`): `pesos_rutina`, `umbral_prep_s` y las `tol_*`. Los
componentes, sus rótulos y los valores de fábrica salen de cada sala (`COMPONENTES_CALIFICACION`, `PESOS`, `UMBRAL_PREP_S` y
`TOLERANCIAS` en `salas/rotativa.py` y `salas/convencional.py`): acá no hay una segunda lista.
"""
import configuracion_tambo
import rutina
import salas
import tambos

UMBRAL_PREP_MIN_S, UMBRAL_PREP_MAX_S = 10, 600
TOLERANCIA_MIN_S, TOLERANCIA_MAX_S = 10, 3600


def _entero(valor, minimo: int, maximo: int, que: str) -> int:
    """`valor` como entero entre `minimo` y `maximo`; si no, ValueError que empieza con `que`."""
    try:
        if isinstance(valor, bool):
            raise ValueError
        numero = float(valor)
    except (TypeError, ValueError):
        raise ValueError(f"{que}: llegó {valor!r}.") from None
    if not (numero.is_integer() and minimo <= numero <= maximo):
        raise ValueError(f"{que}, en números enteros: llegó {valor!r}.")
    return int(numero)


def validar_pesos(tambo: str, pesos) -> dict | None:
    """Lo que se guarda como `pesos_rutina`: el juego completo de la sala del tambo, o None si son los de fábrica. Un
    componente que no venga queda con el de fábrica. Lanza ValueError."""
    if pesos is None:
        return None
    if not isinstance(pesos, dict):
        raise ValueError("Los pesos van como {componente: valor}.")
    sala = salas.de(tambo)
    rotulos = dict(sala.COMPONENTES_CALIFICACION)
    ajenos = [str(c) for c in pesos if c not in rotulos]
    if ajenos:
        raise ValueError(f"Esta sala no puntúa: {', '.join(ajenos)}.")
    fabrica = {c: sala.PESOS[c] for c in rotulos}
    nuevos = dict(fabrica)
    for clave, valor in pesos.items():
        nuevos[clave] = _entero(valor, 0, 100, f"El peso de «{rotulos[clave]}» va de 0 a 100")
    if sum(nuevos.values()) < rutina.PESO_MINIMO_SCORE:
        raise ValueError(f"Los pesos tienen que sumar {rutina.PESO_MINIMO_SCORE} o más: con menos no se publica la nota.")
    return None if nuevos == fabrica else {**sala.PESOS, **nuevos}


def pesos_guardados(tambo: str) -> dict | None:
    """Los pesos propios del tambo; None si usa los de fábrica o si lo guardado no es de su sala."""
    guardados = (configuracion_tambo.config_de(tambo) or {}).get("pesos_rutina")
    if not isinstance(guardados, dict) or not guardados or not set(guardados) <= set(salas.de(tambo).PESOS):
        return None
    return dict(guardados)


def para_pantalla(tambo: str) -> dict:
    """Lo que muestra ⚙ Configuración › Calificación de ordeño."""
    sala = salas.de(tambo)
    cfg = configuracion_tambo.config_de(tambo) or {}
    propios = pesos_guardados(tambo)
    pesos = rutina.normalizar_pesos(propios, sala.PESOS)
    return {
        "sala": tambos.tipo_sala(tambo),
        "componentes": [{"clave": c, "label": label, "peso": round(pesos[c]), "defecto": sala.PESOS[c]}
                        for c, label in sala.COMPONENTES_CALIFICACION],
        "propios": propios is not None,
        "peso_minimo": rutina.PESO_MINIMO_SCORE,
        "umbral_prep_s": cfg.get("umbral_prep_s"),
        "umbral_prep_defecto": sala.UMBRAL_PREP_S,
        "tolerancias": [{"clave": c, "label": label, "valor": cfg.get(c), "defecto": defecto}
                        for c, label, defecto in sala.TOLERANCIAS],
    }


def guardar(tambo: str, cambios: dict) -> None:
    """Guarda solo lo que viene: `pesos` (null = los de fábrica), `umbral_prep_s` y las tolerancias de la sala (null = el
    valor de fábrica). Lanza ValueError sin escribir nada."""
    rotulos = {c: label for c, label, _ in salas.de(tambo).TOLERANCIAS}
    cambios = {k: v for k, v in (cambios or {}).items() if k != "tambo"}
    ajenos = [k for k in cambios if k not in ("pesos", "umbral_prep_s") and k not in rotulos]
    if ajenos:
        raise ValueError(f"Esto no es parte de la calificación de esta sala: {', '.join(ajenos)}.")
    if not cambios:
        raise ValueError("No vino nada para guardar.")
    datos = {}
    if "pesos" in cambios:
        datos["pesos_rutina"] = cambios["pesos"]      # los valida configuracion_tambo.guardar, antes de escribir
    if "umbral_prep_s" in cambios:
        valor = cambios["umbral_prep_s"]
        datos["umbral_prep_s"] = None if valor in (None, "") else _entero(
            valor, UMBRAL_PREP_MIN_S, UMBRAL_PREP_MAX_S,
            f"El objetivo de colocación va de {UMBRAL_PREP_MIN_S} a {UMBRAL_PREP_MAX_S} segundos")
    for clave, label in rotulos.items():
        if clave in cambios:
            valor = cambios[clave]
            datos[clave] = None if valor in (None, "") else _entero(
                valor, TOLERANCIA_MIN_S, TOLERANCIA_MAX_S,
                f"«{label}» va de {TOLERANCIA_MIN_S} a {TOLERANCIA_MAX_S} segundos")
    configuracion_tambo.guardar(tambo, datos)
