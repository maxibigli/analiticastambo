# -*- coding: utf-8 -*-
"""Reporte reproductivo y de salud del período (jue 17/12/2026): qué pasó en el rodeo en la última semana (o el último día).

Lo que cuenta, contra el período anterior de la misma duración:
  * Reproducción: inseminaciones (por toro e inseminador), celos, diagnósticos de gestación (positivos / negativos),
    partos, abortos y secados.
  * Salud: casos y tratamientos cargados (por diagnóstico), vacas con más de un caso en el período y la leche que hoy está
    en retiro por un tratamiento.

Es SOLO LECTURA sobre DelPro y no calcula nada que no sea contar: no hay umbrales ni «alertas» inventadas. Las consultas son
fijas (sin texto de nadie) y se limitan a 2 períodos hacia atrás. Aquí vive todo lo que se puede probar sin base: las consultas,
las cuentas y los textos (`texto`, `html`). El envío programado está en `reporte_repro_envio.py`.

Comparado con DelPro el 27/12/2026 (La Ponderosa, dos semanas). Un evento cuenta en el rebaño donde estaba la vaca ESE día, como en la
«Lista de eventos» de DelPro; la leche en retiro es de hoy y va por el rebaño de hoy.
"""
import datetime
from html import escape as _esc

import rebano

DIAS_MIN, DIAS_MAX = 1, 31
MAX_FILAS = 20000
TOP = 5                                     # cuántos toros / inseminadores / diagnósticos se nombran en el texto
VACAS_EN_TEXTO = 8                          # cuántas vacas se listan en un renglón del texto
TEXTO_MAX = 1500                            # el tope de un mensaje de WhatsApp (Twilio) es 1.600
DIAS_SEMANA = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")

TIPOS_REPRO = ("inseminacion", "celo", "diagnostico", "parto", "aborto", "secado")


# ---------------------------------------------------------------------------------------------------- consultas

def _fecha_sql(d) -> str:
    if isinstance(d, datetime.datetime):
        d = d.date()
    if not isinstance(d, datetime.date):
        d = datetime.date.fromisoformat(str(d))
    return d.isoformat()                                               # ValueError si no es una fecha: nunca texto libre en el SQL


def sql_eventos_repro(desde, hasta, herd=None) -> str:
    """Una fila por evento reproductivo entre `desde` (inclusive) y `hasta` (NO inclusive).

    Columnas: tipo, rp, fecha, detalle, extra1, extra2. En una inseminación `extra1` es el toro y `extra2` el inseminador.
    El secado no tiene tabla propia en DelPro (`EventDryOff` no existe): es un evento general que se reconoce por su tipo."""
    d, h = _fecha_sql(desde), _fecha_sql(hasta)
    filtro = rebano.filtro_del_evento("ae", herd)
    ventana = f"ae.GCRecord IS NULL AND ae.DateAndTime >= '{d}' AND ae.DateAndTime < '{h}' AND {filtro}"
    comunes = "CONVERT(varchar(10), ae.DateAndTime, 120) AS fecha"
    return f"""
        SELECT 'inseminacion' AS tipo, b.Number AS rp, {comunes},
               CAST(CONCAT('Servicio N°', e.InseminationNo) AS nvarchar(200)) AS detalle,
               CAST(COALESCE(NULLIF(smn.SemenName, ''), NULLIF(smn.BullID, '')) AS nvarchar(200)) AS extra1,
               CAST(pup.UserName AS nvarchar(200)) AS extra2
        FROM EventInsemination e
        JOIN AbstractAnimalEvent ae ON ae.OID = e.OID
        JOIN BasicAnimal b ON b.OID = ae.BasicAnimal
        LEFT JOIN Semen smn ON smn.OID = e.Semen
        LEFT JOIN [User] usr ON usr.Oid = e.Breeder
        LEFT JOIN PermissionPolicyUser pup ON pup.Oid = usr.PermissionPolicyUser
        WHERE {ventana} AND e.IsAddedByBullGroupChangeEvent = 0
        UNION ALL
        SELECT 'celo', b.Number, {comunes}, CAST('Celo' AS nvarchar(200)), CAST(NULL AS nvarchar(200)), CAST(NULL AS nvarchar(200))
        FROM EventHeat e
        JOIN AbstractAnimalEvent ae ON ae.OID = e.OID
        JOIN BasicAnimal b ON b.OID = ae.BasicAnimal
        WHERE {ventana}
        UNION ALL
        SELECT 'diagnostico', b.Number, {comunes},
               CAST(CASE WHEN e.Result = 1 THEN 'Positivo' WHEN e.Result = 0 THEN 'Negativo' ELSE 'Sin resultado' END AS nvarchar(200)),
               CAST(NULL AS nvarchar(200)), CAST(NULL AS nvarchar(200))
        FROM EventPregCheck e
        JOIN AbstractAnimalEvent ae ON ae.OID = e.OID
        JOIN BasicAnimal b ON b.OID = ae.BasicAnimal
        WHERE {ventana}
        UNION ALL
        SELECT 'parto', b.Number, {comunes}, CAST('Parto' AS nvarchar(200)), CAST(NULL AS nvarchar(200)), CAST(NULL AS nvarchar(200))
        FROM EventCalving e
        JOIN AbstractAnimalEvent ae ON ae.OID = e.OID
        JOIN BasicAnimal b ON b.OID = ae.BasicAnimal
        WHERE {ventana}
        UNION ALL
        SELECT 'aborto', b.Number, {comunes}, CAST('Aborto' AS nvarchar(200)), CAST(NULL AS nvarchar(200)), CAST(NULL AS nvarchar(200))
        FROM EventAbortion e
        JOIN AbstractAnimalEvent ae ON ae.OID = e.OID
        JOIN BasicAnimal b ON b.OID = ae.BasicAnimal
        WHERE {ventana}
        UNION ALL
        SELECT 'secado', b.Number, {comunes}, CAST('Secado' AS nvarchar(200)), CAST(NULL AS nvarchar(200)), CAST(NULL AS nvarchar(200))
        FROM AbstractAnimalEvent ae
        JOIN XPObjectType t ON t.OID = ae.ObjectType AND t.TypeName LIKE '%.EventDryOff'
        JOIN BasicAnimal b ON b.OID = ae.BasicAnimal
        WHERE {ventana}
        ORDER BY fecha
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 15)
    """


_DIAGNOSTICO = """COALESCE(NULLIF(LTRIM(RTRIM(tn.ItemValue)), ''), NULLIF(LTRIM(RTRIM(dg.Description)), ''), 'Sin diagnóstico')"""


def sql_eventos_salud(desde, hasta, herd=None) -> str:
    """Una fila por diagnóstico o tratamiento cargado entre `desde` (inclusive) y `hasta` (NO inclusive).

    Columnas: rp, fecha, diagnostico, tratamiento, fin_retiro (hasta cuándo se descarta la leche, o NULL)."""
    d, h = _fecha_sql(desde), _fecha_sql(hasta)
    filtro = rebano.filtro_del_evento("a", herd)
    return f"""
        SELECT b.Number AS rp, CONVERT(varchar(10), a.DateAndTime, 120) AS fecha,
               CAST({_DIAGNOSTICO} AS nvarchar(200)) AS diagnostico,
               CAST(tr.Name AS nvarchar(200)) AS tratamiento,
               CONVERT(varchar(10), e.DumpMilkEndDate, 120) AS fin_retiro
        FROM DiagnosisTreatmentEvent e
        JOIN AbstractAnimalEvent a ON a.OID = e.OID
        JOIN BasicAnimal b ON b.OID = a.BasicAnimal
        LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
        LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
        LEFT JOIN Treatment tr ON tr.OID = e.Treatment
        WHERE a.GCRecord IS NULL AND a.DateAndTime >= '{d}' AND a.DateAndTime < '{h}' AND {filtro}
        ORDER BY a.DateAndTime
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 15)
    """


def sql_en_retiro(hoy, herd=None) -> str:
    """Las vacas cuya leche sigue en retiro a `hoy` (el fin del retiro es hoy o más adelante) por un tratamiento de los últimos 120 días."""
    t = _fecha_sql(hoy)
    filtro = rebano.filtro_del_animal("a.BasicAnimal", herd)
    return f"""
        SELECT b.Number AS rp, MAX(CONVERT(varchar(10), e.DumpMilkEndDate, 120)) AS fin_retiro,
               MAX(CAST({_DIAGNOSTICO} AS nvarchar(200))) AS diagnostico
        FROM DiagnosisTreatmentEvent e
        JOIN AbstractAnimalEvent a ON a.OID = e.OID
        JOIN BasicAnimal b ON b.OID = a.BasicAnimal
        LEFT JOIN Diagnosis dg ON dg.OID = e.Diagnosis
        LEFT JOIN TextLookupItem tn ON tn.OID = dg.DiagnosisName
        WHERE a.GCRecord IS NULL AND e.DumpMilkEndDate >= '{t}' AND a.DateAndTime >= DATEADD(day, -120, '{t}') AND {filtro}
        GROUP BY b.Number
        ORDER BY MAX(e.DumpMilkEndDate)
        OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 15)
    """


# ---------------------------------------------------------------------------------------------------- períodos

def periodo(hasta=None, dias: int = 7) -> dict:
    """El período que se cuenta: los `dias` días COMPLETOS anteriores a `hasta` (por defecto, hoy: o sea hasta ayer inclusive) y el
    período anterior de igual duración. Nunca se cuenta el día de hoy: está a medio cargar."""
    dias = int(dias)
    if not DIAS_MIN <= dias <= DIAS_MAX:
        raise ValueError(f"El período tiene que ser de {DIAS_MIN} a {DIAS_MAX} días.")
    fin = datetime.date.fromisoformat(str(hasta)[:10]) if hasta else datetime.date.today()
    inicio = fin - datetime.timedelta(days=dias)
    return {"dias": dias, "desde": inicio, "hasta": fin, "anterior_desde": inicio - datetime.timedelta(days=dias),
            "ultimo_dia": fin - datetime.timedelta(days=1)}


def fecha_corta(d) -> str:
    """«lun 14/12» (siempre con el día de la semana: no se escribe «ayer» ni «ese día»)."""
    if isinstance(d, str):
        d = datetime.date.fromisoformat(d[:10])
    return f"{DIAS_SEMANA[d.weekday()]} {d.day:02d}/{d.month:02d}"


# ---------------------------------------------------------------------------------------------------- cuentas

def _filas(lectura) -> list:
    """Las filas de una lectura de `db.run_query` como diccionarios."""
    if not lectura:
        return []
    cols = lectura.get("columns") or []
    return [dict(zip(cols, r)) for r in (lectura.get("rows") or [])]


def _de(f, clave):
    v = f.get(clave)
    return None if v is None or str(v).strip() == "" else str(v).strip()


def _rp(f):
    v = f.get("rp")
    try:
        return int(v)
    except (TypeError, ValueError):
        return v


def _top(cuenta: dict, n: int = TOP) -> list:
    return [{"nombre": k, "n": v} for k, v in sorted(cuenta.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def _en(f, p, actual: bool) -> bool:
    fecha = _de(f, "fecha")
    if not fecha:
        return False
    d = datetime.date.fromisoformat(fecha[:10])
    return (p["desde"] <= d < p["hasta"]) if actual else (p["anterior_desde"] <= d < p["desde"])


def _variacion(n: int, prev: int):
    """(diferencia, texto corto): «+3», «−2», «igual». Sin período anterior con datos no hay cambio que decir."""
    d = n - prev
    return d, ("igual" if d == 0 else f"{'+' if d > 0 else '−'}{abs(d)}")


def armar(repro, salud, retiro, p: dict, hoy=None) -> dict:
    """El reporte. `repro`, `salud` y `retiro` son las lecturas de `db.run_query` (o None si esa parte no se pudo leer: se nombra en
    `avisos` y la parte queda en None, no en cero). Nada se inventa: son cuentas."""
    avisos = []
    r = {"periodo": {"dias": p["dias"], "desde": p["desde"].isoformat(), "hasta": p["ultimo_dia"].isoformat(),
                     "etiqueta": f"{fecha_corta(p['desde'])} al {fecha_corta(p['ultimo_dia'])}" if p["dias"] > 1 else fecha_corta(p["ultimo_dia"]),
                     "anterior": f"{fecha_corta(p['anterior_desde'])} al {fecha_corta(p['desde'] - datetime.timedelta(days=1))}" if p["dias"] > 1
                                 else fecha_corta(p["desde"] - datetime.timedelta(days=1))},
         "repro": None, "salud": None, "avisos": avisos}

    if repro is not None:
        filas = _filas(repro)
        if repro.get("truncated"):
            avisos.append("Había más eventos reproductivos de los que se pueden leer: las cifras pueden estar incompletas.")
        r["repro"] = _armar_repro(filas, p)
    else:
        avisos.append("No se pudieron leer los eventos reproductivos.")
    if salud is not None:
        if salud.get("truncated"):
            avisos.append("Había más tratamientos de los que se pueden leer: las cifras pueden estar incompletas.")
        r["salud"] = _armar_salud(_filas(salud), _filas(retiro) if retiro is not None else None, p, hoy)
        if retiro is None:
            avisos.append("No se pudo leer qué leche está en retiro.")
    else:
        avisos.append("No se pudieron leer los diagnósticos y tratamientos.")
    return r


def _armar_repro(filas: list, p: dict) -> dict:
    por = {t: ([], []) for t in TIPOS_REPRO}                     # (período, anterior)
    for f in filas:
        t = _de(f, "tipo")
        if t not in por:
            continue
        if _en(f, p, True):
            por[t][0].append(f)
        elif _en(f, p, False):
            por[t][1].append(f)

    def cuenta(t):
        a, b = por[t]
        return {"n": len(a), "prev": len(b), "var": _variacion(len(a), len(b))[1], "vacas": sorted({_rp(f) for f in a if _rp(f) is not None}, key=str)}

    ins, ins_prev = por["inseminacion"]
    toros, inseminadores = {}, {}
    for f in ins:
        toros[_de(f, "extra1") or "Sin toro cargado"] = toros.get(_de(f, "extra1") or "Sin toro cargado", 0) + 1
        inseminadores[_de(f, "extra2") or "Sin inseminador cargado"] = inseminadores.get(_de(f, "extra2") or "Sin inseminador cargado", 0) + 1
    primeras = sum(1 for f in ins if (_de(f, "detalle") or "").endswith("N°1"))
    inseminaciones = cuenta("inseminacion")
    inseminaciones.update({"por_toro": _top(toros), "por_inseminador": _top(inseminadores), "primer_servicio": primeras})

    dg, dg_prev = por["diagnostico"], None
    pos = [f for f in dg[0] if _de(f, "detalle") == "Positivo"]
    neg = [f for f in dg[0] if _de(f, "detalle") == "Negativo"]
    pos_prev = [f for f in dg[1] if _de(f, "detalle") == "Positivo"]
    neg_prev = [f for f in dg[1] if _de(f, "detalle") == "Negativo"]
    resueltos, resueltos_prev = len(pos) + len(neg), len(pos_prev) + len(neg_prev)
    diagnosticos = cuenta("diagnostico")
    diagnosticos.update({"positivos": len(pos), "negativos": len(neg), "sin_resultado": len(dg[0]) - resueltos,
                         "pct_positivo": round(100 * len(pos) / resueltos, 1) if resueltos else None,
                         "pct_positivo_prev": round(100 * len(pos_prev) / resueltos_prev, 1) if resueltos_prev else None,
                         "vacas_negativas": sorted({_rp(f) for f in neg if _rp(f) is not None}, key=str)})
    return {"inseminaciones": inseminaciones, "celos": cuenta("celo"), "diagnosticos": diagnosticos, "partos": cuenta("parto"),
            "abortos": cuenta("aborto"), "secados": cuenta("secado")}


def _armar_salud(filas: list, retiro, p: dict, hoy) -> dict:
    actual = [f for f in filas if _en(f, p, True)]
    previo = [f for f in filas if _en(f, p, False)]
    por_dx, por_dx_prev = {}, {}
    for f in actual:
        k = _de(f, "diagnostico") or "Sin diagnóstico"
        por_dx[k] = por_dx.get(k, 0) + 1
    for f in previo:
        k = _de(f, "diagnostico") or "Sin diagnóstico"
        por_dx_prev[k] = por_dx_prev.get(k, 0) + 1
    diagnosticos = [{"nombre": x["nombre"], "n": x["n"], "prev": por_dx_prev.get(x["nombre"], 0),
                     "var": _variacion(x["n"], por_dx_prev.get(x["nombre"], 0))[1]} for x in _top(por_dx, 10)]
    trat = {}
    for f in actual:
        k = _de(f, "tratamiento")
        if k:
            trat[k] = trat.get(k, 0) + 1
    por_vaca = {}
    for f in actual:
        por_vaca.setdefault(_rp(f), []).append(_de(f, "diagnostico") or "Sin diagnóstico")
    repetidas = [{"rp": rp, "casos": len(dx), "diagnosticos": sorted(set(dx))} for rp, dx in por_vaca.items() if len(dx) >= 2 and rp is not None]
    repetidas.sort(key=lambda x: (-x["casos"], str(x["rp"])))
    vacas = len({k for k in por_vaca if k is not None})
    vacas_prev = len({_rp(f) for f in previo if _rp(f) is not None})
    en_retiro = None
    if retiro is not None:
        en_retiro = [{"rp": _rp(f), "hasta": (_de(f, "fin_retiro") or "")[:10] or None, "diagnostico": _de(f, "diagnostico")} for f in retiro]
    return {"casos": {"n": len(actual), "prev": len(previo), "var": _variacion(len(actual), len(previo))[1], "vacas": vacas, "vacas_prev": vacas_prev},
            "por_diagnostico": diagnosticos, "por_tratamiento": _top(trat), "vacas_repetidas": repetidas, "en_retiro": en_retiro}


# ---------------------------------------------------------------------------------------------------- textos

def _n(v) -> str:
    return "—" if v is None else str(v)


def _vacas(lista: list, max_n: int = VACAS_EN_TEXTO) -> str:
    lista = list(lista)
    corte = ", ".join(str(x) for x in lista[:max_n])
    return corte + (f" y {len(lista) - max_n} más" if len(lista) > max_n else "")


def _titulo(r: dict, nombre_tambo: str) -> str:
    per = r["periodo"]
    cual = "Reporte semanal" if per["dias"] == 7 else ("Reporte diario" if per["dias"] == 1 else f"Reporte de {per['dias']} días")
    return f"*{cual} reproductivo y de salud — {nombre_tambo}*\n{per['etiqueta']} (contra {per['anterior']})"


def lineas_repro(r: dict) -> list:
    x = r.get("repro")
    if x is None:
        return []
    out = ["*Reproducción*"]
    i = x["inseminaciones"]
    linea = f"• Inseminaciones: {i['n']} ({i['var']}; antes {i['prev']})"
    if i["n"]:
        linea += f" · primer servicio: {i['primer_servicio']}"
    out.append(linea)
    if i["por_toro"] and i["n"]:
        out.append("   Toros: " + ", ".join(f"{t['nombre']} {t['n']}" for t in i["por_toro"]))
    if i["por_inseminador"] and i["n"]:
        out.append("   Inseminadores: " + ", ".join(f"{t['nombre']} {t['n']}" for t in i["por_inseminador"]))
    out.append(f"• Celos detectados: {x['celos']['n']} ({x['celos']['var']}; antes {x['celos']['prev']})")
    d = x["diagnosticos"]
    linea = f"• Diagnósticos de gestación: {d['n']} — {d['positivos']} preñadas, {d['negativos']} vacías"
    if d["sin_resultado"]:
        linea += f", {d['sin_resultado']} sin resultado"
    if d["pct_positivo"] is not None:
        linea += f" ({str(d['pct_positivo']).replace('.', ',')} % positivos"
        linea += f"; antes {str(d['pct_positivo_prev']).replace('.', ',')} %)" if d["pct_positivo_prev"] is not None else ")"
    out.append(linea)
    if d["vacas_negativas"]:
        out.append(f"   Vacías: {_vacas(d['vacas_negativas'])}")
    out.append(f"• Partos: {x['partos']['n']} ({x['partos']['var']}) · Secados: {x['secados']['n']} ({x['secados']['var']})")
    a = x["abortos"]
    out.append(f"• Abortos: {a['n']} ({a['var']})" + (f" — vacas {_vacas(a['vacas'])}" if a["n"] else ""))
    return out


def lineas_salud(r: dict) -> list:
    x = r.get("salud")
    if x is None:
        return []
    c = x["casos"]
    out = ["*Salud*", f"• Diagnósticos y tratamientos: {c['n']} en {c['vacas']} vacas ({c['var']}; antes {c['prev']} en {c['vacas_prev']})"]
    if x["por_diagnostico"]:
        out.append("   " + ", ".join(f"{d['nombre']} {d['n']} ({d['var']})" for d in x["por_diagnostico"][:TOP]))
    if x["por_tratamiento"]:
        out.append("   Tratamientos: " + ", ".join(f"{t['nombre']} {t['n']}" for t in x["por_tratamiento"][:3]))
    if x["vacas_repetidas"]:
        out.append("• Con más de un caso en el período: " + _vacas([f"{v['rp']} ({v['casos']})" for v in x["vacas_repetidas"]]))
    if x["en_retiro"] is not None:
        if x["en_retiro"]:
            out.append(f"• Leche en retiro hoy: {len(x['en_retiro'])} {'vaca' if len(x['en_retiro']) == 1 else 'vacas'} — " + _vacas([f"{v['rp']}" + (f" hasta {fecha_corta(v['hasta'])}" if v['hasta'] else "") for v in x["en_retiro"]], 6))
        else:
            out.append("• Leche en retiro hoy: ninguna vaca")
    return out


def texto(r: dict, nombre_tambo: str = "", limite: int = TEXTO_MAX) -> str:
    """El mensaje de WhatsApp / Telegram / correo de texto: *negrita* con asterisco, sin emojis de color. Si no entra en `limite`, se acorta
    sacando renglones de detalle (toros, inseminadores, vacas) de atrás para adelante y se dice."""
    partes = [_titulo(r, nombre_tambo)]
    for sec in (lineas_repro(r), lineas_salud(r)):
        if sec:
            partes.append("\n".join(sec))
    if r.get("avisos"):
        partes.append("\n".join(f"⚠ {a}" for a in r["avisos"]))
    t = "\n\n".join(partes)
    if len(t) <= limite:
        return t
    # Recorte: se sacan primero los renglones de detalle (los que empiezan con espacios) y por último se corta.
    resumido = "\n".join(l for l in t.split("\n") if not l.startswith("   "))
    if len(resumido) <= limite - 40:
        return resumido + "\n(Detalle completo en LactIA.)"
    return resumido[:limite - 40].rstrip() + "…\n(Detalle completo en LactIA.)"


def asunto(r: dict, nombre_tambo: str = "") -> str:
    per = r["periodo"]
    cual = "Reporte semanal" if per["dias"] == 7 else ("Reporte diario" if per["dias"] == 1 else f"Reporte de {per['dias']} días")
    return f"LactIA — {cual} reproductivo y de salud ({nombre_tambo}, {per['etiqueta']})"


def _tabla_html(titulo: str, lineas: list) -> str:
    filas = ""
    for l in lineas[1:]:
        sangria = l.startswith("   ")
        filas += (f'<tr><td style="padding:5px 0;border-bottom:1px solid #eef1f4;color:{"#64748b" if sangria else "#334155"};font-size:{"12" if sangria else "13"}px;'
                  f'{"padding-left:14px;" if sangria else ""}">{_esc(l.strip().lstrip("•").strip())}</td></tr>')
    return (f'<tr><td style="background:#e8f1fb;padding:8px 20px;color:#0072CE;font-weight:700;font-size:14px;">{_esc(titulo)}</td></tr>'
            f'<tr><td style="padding:2px 20px 12px;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{filas}</table></td></tr>')


def html(r: dict, nombre_tambo: str = "") -> str:
    """La versión de correo: una tarjeta con las dos secciones (mismas cifras que `texto`, sin recortes)."""
    cuerpo = ""
    if r.get("repro"):
        cuerpo += _tabla_html("🧬 Reproducción", lineas_repro(r))
    if r.get("salud"):
        cuerpo += _tabla_html("🩺 Salud", lineas_salud(r))
    if r.get("avisos"):
        cuerpo += f'<tr><td style="padding:8px 20px;color:#b45309;font-size:12px;">{"<br>".join("⚠ " + _esc(a) for a in r["avisos"])}</td></tr>'
    per = r["periodo"]
    return f"""<div style="background:#f1f5f9;padding:24px 12px;font-family:-apple-system,'Segoe UI',Arial,sans-serif;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:10px;border:1px solid #e2e8f0;overflow:hidden;">
<tr><td style="background:#0072CE;padding:16px 20px;"><span style="color:#ffffff;font-size:17px;font-weight:700;">{_esc(asunto(r, nombre_tambo).replace('LactIA — ', ''))}</span><br>
<span style="color:#dbeafe;font-size:12px;">{_esc(per['etiqueta'])} · contra {_esc(per['anterior'])}</span></td></tr>
{cuerpo}
</table>
</div>"""
