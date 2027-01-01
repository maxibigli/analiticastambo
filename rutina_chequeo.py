# -*- coding: utf-8 -*-
"""Las 23 preguntas de rutina y mantenimiento del chequeo, a qué afecta cada una y qué dicen los datos medidos de las que se pueden comparar.

Las preguntas son las del chequeo del CRM (`calc.js`, `ROUTINE`) y las del informe que imprime el VPR; el cuadro de «a qué afecta» es el de ese
informe («Impacto en»), tal cual: 1.12, 1.13 y 3.7 no tienen ninguna marca ahí. Se guarda en `chequeos.db`, con el chequeo (`chequeo.rutina`)."""
from __future__ import annotations

AFECTA = ("Células", "Mastitis", "Producción", "Tiempo de ordeño", "Descarte", "Enfermedad")
_C, _M, _P, _T, _D, _E = AFECTA
# (número, nombre corto, pregunta, a qué afecta)
GRUPOS = (
    ("Rutina de ordeño", (
        ("1.1", "Orden de ordeño", "¿Se ordeñan primero las vacas jóvenes, después las adultas y al final las enfermas o en tratamiento?", (_M,)),
        ("1.2", "Estrés de las vacas", "¿Las vacas están tranquilas, sin estrés?", (_P, _T)),
        ("1.3", "Limpieza de la ubre", "¿Las ubres y los pezones llegan limpios a la sala?", (_M, _T, _E)),
        ("1.4", "Manos limpias", "¿Los ordeñadores usan guantes y mantienen la higiene?", (_M, _E)),
        ("1.5", "Pezones limpios y secos", "¿Los pezones quedan limpios y secos antes de colocar?", (_C, _M, _T, _E)),
        ("1.6", "Despunte", "¿Se hace el despunte y se miran los primeros chorros?", (_M, _T)),
        ("1.7", "Preparación", "¿Se coloca entre 60 y 90 segundos después de preparar la ubre?", (_C, _T)),
        ("1.8", "Alineación del grupo", "¿Las unidades quedan bien alineadas?", (_M, _T)),
        ("1.9", "Deslizamientos", "¿Hay menos de 5 % de deslizamientos de pezoneras?", (_M, _T)),
        ("1.10", "Sobreordeño", "¿Hay poco o nada de sobreordeño?", (_P,)),
        ("1.11", "Sellado de pezones", "¿Se sellan los pezones después del ordeño?", (_M, _P)),
        ("1.12", "Estado de los pezones", "¿Los pezones están sanos y suaves?", ()),
        ("1.13", "Rutina pareja", "¿La rutina es igual entre ordeñadores y entre vacas?", ()))),
    ("Después del ordeño", (
        ("2.1", "Lavado del equipo", "¿La máquina se lava y se drena bien?", (_M,)),
        ("2.2", "Enfriado de la leche", "¿La leche baja a 4,4 °C o menos dentro de los 30 minutos?", (_C,)),
        ("2.3", "Seguimiento", "¿Se siguen la producción, el recuento de bacterias y las células somáticas?", (_C, _M, _P)))),
    ("Mantenimiento preventivo", (
        ("3.1", "Mantenimiento al día", "¿El equipo tiene el mantenimiento al día?", (_M, _T, _E)),
        ("3.2", "Entradas de aire de los colectores", "¿Las entradas de aire de los colectores están limpias y abiertas?", (_M, _T)),
        ("3.3", "Cambio de pezoneras", "¿Las pezoneras se cambian a tiempo?", (_C, _M, _P, _T)),
        ("3.4", "Cambio de mangueras", "¿Las mangueras se cambian a tiempo?", (_P, _T)),
        ("3.5", "Medida de la pezonera", "¿La pezonera es la adecuada para el pezón promedio del rodeo?", (_C, _M, _P, _T)),
        ("3.6", "Largo de las mangueras", "¿El largo de las mangueras permite alinear bien el colector?", (_C, _M, _P, _T)),
        ("3.7", "Chequeo estático", "¿El equipo tiene aprobado un chequeo estático?", ()))),
)
PREGUNTAS = {q[0]: q for _, qs in GRUPOS for q in qs}
# Qué «no» de la rutina puede explicar cada problema del diagnóstico (criterio propio: sigue las causas de `chequeo_causas`).
EXPLICA = {"bimodal": ("1.2", "1.5", "1.6", "1.7", "1.13"), "estimulo": ("1.6", "1.7", "1.13"), "sobreordeno": ("1.10", "3.1"), "deslizamientos": ("1.8", "1.9", "3.2", "3.3", "3.5", "3.6"),
           "recolocaciones": ("1.2", "1.8", "3.3", "3.5", "3.6"), "patadas": ("1.2", "1.12", "1.13"), "vacio_bajo": ("3.2", "3.4", "3.6")}
TEXTOS = {"extractores": 1000, "recomendaciones": 6000, "proximo": 200}


def limpiar(c) -> dict:
    """Lo que llega de la pantalla, campo por campo: lo que no se conoce no se guarda."""
    c = c if isinstance(c, dict) else {}
    resp, res = c.get("resp") if isinstance(c.get("resp"), dict) else {}, {}
    for k in PREGUNTAS:
        x = resp.get(k) if isinstance(resp.get(k), dict) else {}
        r, nota = x.get("r") if x.get("r") in ("si", "no", "na") else "", str(x.get("nota") or "").strip()[:300]
        if r or nota:
            res[k] = {"r": r, "nota": nota}
    return {"resp": res, **{k: str(c.get(k) or "").strip()[:n] for k, n in TEXTOS.items()}}


def _n(x) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def medido(d: dict, est: dict | None) -> dict:
    """{pregunta: {'dice': 'si'|'no', 'texto'}} de las que tienen con qué compararse en este chequeo."""
    res, p, ms = {}, d["resumen"]["promedios"], [m for m in d["mediciones"] if m["usa"]]
    if p.get("estimulo") is not None:
        con = [m["a"]["estimulo"] for m in ms if m["a"].get("estimulo") is not None]
        res["1.7"] = {"dice": "si" if 60 <= p["estimulo"] <= 90 else "no", "texto": f"El VPR midió {_n(p['estimulo'])} s en promedio; {sum(60 <= x <= 90 for x in con)} de {len(con)} vacas entre 60 y 90."}
    general = next((x["general"] for x in ((d["analisis"] or {}).get("diagnostico") or {}).get("problemas", []) if x["clave"] == "deslizamientos"), None)
    if general is None:
        general = next((x["antes"] for x in (d["analisis"] or {}).get("sala", []) if x["clave"] == "deslizamientos"), None)
    if general is not None:
        res["1.9"] = {"dice": "si" if general < 5 else "no", "texto": f"DelPro registra deslizamientos en {_n(general)} % de los ordeños."}
    if p.get("sobreordeno") is not None:
        res["1.10"] = {"dice": "si" if p["sobreordeno"] <= 30 else "no", "texto": f"El VPR midió {_n(p['sobreordeno'])} s en promedio; {sum((m['a'].get('sobreordeno') or 0) > 30 for m in ms)} de {len(ms)} vacas con más de 30."}
    if est:
        aire = next(x for x in est["pruebas"] if x["clave"] == "air")
        if aire["estado"]:
            res["3.2"] = {"dice": "si" if aire["estado"] == "ok" else "no", "texto": f"En el estático entraron {_n(aire['valor'])} L/min por colector; tienen que ser de 4 a 12."}
        equipo = [x["estado"] for x in (*est["pruebas"], *est["pulsadores"]) if x["estado"]]
        if equipo:
            mal = equipo.count("mal")
            res["3.7"] = {"dice": "no" if mal else "si", "texto": f"El estático cargado tiene {mal} de {len(equipo)} controles fuera de límite."}
    return res


def armar(datos: dict | None, d: dict, est: dict | None) -> dict:
    """Las preguntas con su respuesta, lo medido y el resultado: lo que la pantalla y el informe muestran."""
    datos, med = limpiar(datos), medido(d, est)
    grupos, no, si = [], [], 0
    for titulo, qs in GRUPOS:
        filas = []
        for k, corto, pregunta, afecta in qs:
            x, m = datos["resp"].get(k, {"r": "", "nota": ""}), med.get(k)
            filas.append({"clave": k, "corto": corto, "pregunta": pregunta, "afecta": list(afecta), **x, "medido": m, "choca": bool(m and x["r"] in ("si", "no") and x["r"] != m["dice"])})
            si += x["r"] == "si"
            if x["r"] == "no":
                no.append(k)
        grupos.append({"titulo": titulo, "preguntas": filas})
    return {"datos": datos, "columnas": list(AFECTA), "grupos": grupos, "total": len(PREGUNTAS), "contestadas": si + len(no), "si": si, "no": no,
            "estado": None if not si + len(no) else "mal" if len(no) > 4 else "at" if no else "ok"}


def por_problema(datos: dict | None, clave: str) -> str:
    """Qué se contestó que no y puede explicar ese problema, o vacío."""
    resp = limpiar(datos)["resp"]
    suyas = [PREGUNTAS[k][1].lower() for k in EXPLICA.get(clave, ()) if resp.get(k, {}).get("r") == "no"]
    return f"En la rutina se contestó que no a: {', '.join(suyas)}. Puede ser parte de la causa." if suyas else ""
