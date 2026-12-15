# -*- coding: utf-8 -*-
"""Peso por cámara/balanza, etapa 4: decidir con el peso. Qué vacas y qué lotes están bajando (o subiendo) de peso, para revisar la ración con el nutricionista.

Parte de los pesajes REALES (los que carga el tambo a mano y los que mide la balanza de la puerta con la vaca ya identificada, `ia_peso.pesajes_todos`):
nunca de los kilos estimados por cámara, que son un promedio de grupo y no sirven para juzgar a una vaca. De cada vaca se compara su primer pesaje de la
ventana con el último (hacen falta `DIAS_ENTRE_MIN` días entre los dos: con menos, la diferencia es ruido de la balanza y del llenado del rumen).

**Los umbrales son un punto de partida, no una regla nutricional**: `PERDIDA_VACA_PCT` (una vaca «baja» si perdió al menos ese % de su peso) y `CAMBIO_LOTE_PCT`
(un lote «baja» o «sube» si el cambio medio de sus vacas llega a ese %) los elige quien consulta y hay que confirmarlos con el nutricionista del tambo. Lo que sale
es una **señal para mirar**, nunca un cambio de dieta: LactIA no toca ninguna ración. Un lote con menos de `VACAS_LOTE_MIN` vacas con dos pesajes no opina.

**Solo lee DelPro** (el lote de hoy de cada vaca, vía `ia_peso.lotes_de_delpro`).
"""
import datetime
import statistics

import ia_peso

DIAS_DE_FABRICA = 60
DIAS_MAX = 180
DIAS_ENTRE_MIN = 14
PERDIDA_VACA_PCT = 3.0
CAMBIO_LOTE_PCT = 2.0
VACAS_LOTE_MIN = 5
LISTA_MAX = 50

SIN_LOTE = "Sin lote"


def _cambios(pesajes: list) -> list:
    """`[{vaca, desde, hasta, kg_inicial, kg_final, dias, cambio_pct, kg_dia}]` de cada vaca con pesajes separados por `DIAS_ENTRE_MIN` días o más."""
    por_vaca: dict = {}
    for vaca, fecha, kg in pesajes:
        por_vaca.setdefault(vaca, []).append((fecha, kg))
    salida = []
    for vaca, lista in por_vaca.items():
        lista.sort()
        (f0, k0), (f1, k1) = lista[0], lista[-1]
        dias = (f1 - f0).days
        if dias < DIAS_ENTRE_MIN or not k0:
            continue
        salida.append({"vaca": vaca, "desde": f0.isoformat(), "hasta": f1.isoformat(), "kg_inicial": round(k0, 1), "kg_final": round(k1, 1), "dias": dias,
                       "cambio_pct": round(100.0 * (k1 / k0 - 1), 1), "kg_dia": round((k1 - k0) / dias, 2)})
    return salida


def _opinion(vacas: int, medio: float, umbral: float) -> tuple:
    if vacas < VACAS_LOTE_MIN:
        return "pocas", f"Hay pocas vacas pesadas dos veces (menos de {VACAS_LOTE_MIN}) para opinar del lote."
    if medio <= -umbral:
        return "baja", "El lote baja de peso: conviene revisar la ración (energía y cantidad) con el nutricionista."
    if medio >= umbral:
        return "sube", "El lote sube de peso: conviene revisar que la ración no se pase."
    return "estable", "El lote se mantiene estable."


def resumen(tambo: str, dias: int = DIAS_DE_FABRICA, perdida_vaca_pct: float = PERDIDA_VACA_PCT, cambio_lote_pct: float = CAMBIO_LOTE_PCT,
            ahora: datetime.datetime | None = None, ruta_eventos: str | None = None, ruta_pesajes: str | None = None, lotes=None) -> dict:
    """Vacas que bajan de peso y estado de cada lote en los últimos `dias` días. `lotes(tambo, vacas)` se puede reemplazar (pruebas)."""
    dias = min(max(int(dias), DIAS_ENTRE_MIN), DIAS_MAX)
    ahora = ahora or datetime.datetime.now()
    desde = ahora.date() - datetime.timedelta(days=dias)
    pesajes, de_balanza = ia_peso.pesajes_todos(tambo, desde, ruta_eventos, ruta_pesajes)
    cambios = _cambios(pesajes)

    problema, nombres = None, {}
    if cambios:
        try:
            nombres = (lotes or ia_peso.lotes_de_delpro)(tambo, {c["vaca"] for c in cambios})
        except ia_peso.DelProError as exc:
            problema = str(exc)
    for c in cambios:
        c["lote"] = nombres.get(c["vaca"]) or SIN_LOTE

    por_lote: dict = {}
    for c in cambios:
        por_lote.setdefault(c["lote"], []).append(c)
    lotes_lista = []
    for nombre, lista in sorted(por_lote.items()):
        medio = statistics.fmean(c["cambio_pct"] for c in lista)
        bajan = sum(1 for c in lista if c["cambio_pct"] <= -perdida_vaca_pct)
        estado, texto = _opinion(len(lista), medio, cambio_lote_pct)
        lotes_lista.append({"lote": nombre, "vacas": len(lista), "cambio_medio_pct": round(medio, 1), "bajan": bajan,
                            "pct_bajan": round(100.0 * bajan / len(lista), 1), "estado": estado, "sugerencia": texto})
    bajando = sorted((c for c in cambios if c["cambio_pct"] <= -perdida_vaca_pct), key=lambda c: c["cambio_pct"])
    return {"dias": dias, "desde": desde.isoformat(), "pesajes": len(pesajes), "de_balanza": de_balanza, "vacas_comparadas": len(cambios),
            "parametros": {"perdida_vaca_pct": perdida_vaca_pct, "cambio_lote_pct": cambio_lote_pct, "dias_entre_min": DIAS_ENTRE_MIN, "vacas_lote_min": VACAS_LOTE_MIN},
            "bajando": bajando[:LISTA_MAX], "bajando_total": len(bajando), "lotes": lotes_lista, "problema": problema}
