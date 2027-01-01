# -*- coding: utf-8 -*-
"""Causas posibles de cada problema de ordeño, qué ir a revisar y de dónde sale, y los textos del diagnóstico (pantalla e informe).

  * Cada causa lleva su fuente. Solo se citan documentos que se abrieron y leyeron el 31/12/2026; «criterio propio» es una deducción que
    ninguna fuente dice así. DeLaval no publica una guía para interpretar el VPR, y no se pudo leer ningún número del INTA: no citarlos.
  * `en` dice dónde tiene más sentido cada causa: según dónde esté el problema (`chequeo_diagnostico`), esas van primero.
  * Los límites del chequeo (32 a 42 kPa, 42 al final, 2 kPa en la línea) coinciden con la referencia argentina (`grangetto_din`)."""
from __future__ import annotations

import datetime as dt

import rutina_chequeo

FUENTES = {
    "grangetto_din": ("Grangetto, Chequeo dinámico (Argentina, 2012)", "https://www.produccion-animal.com.ar/produccion_bovina_de_leche/instalaciones_tambo/10-chequeo.pdf"),
    "grangetto": ("Grangetto, Chequeos y mantenimiento (Argentina, 2012)", "https://www.produccion-animal.com.ar/produccion_bovina_de_leche/instalaciones_tambo/12-chequeos_ordenie.pdf"),
    "delaval_ar": ("Departamento técnico de DeLaval Argentina, Recambio de pezoneras (2011)", "https://produccion-animal.com.ar/produccion_bovina_de_leche/instalaciones_tambo/173-recambio_pezoneras.pdf"),
    "delaval_mx": ("Ferrusca, DeLaval México (2016)", "https://www.engormix.com/lecheria/manejo-ordeno/consideraciones-operativas-sistema-ordeno_a39905/"),
    "delaval_service": ("DeLaval, folleto InService (2024)", "https://www.delaval.com/globalassets/uk-ireland/brochures/deg0447-delaval-isai-farmer-brochure-edit-september-2024.pdf"),
    "delaval_mpc": ("DeLaval, folleto de los controladores MPC", "https://delaval.com/globalassets/inriverresources/pdfs/d/delaval-melkplatzcontrolleur-mp5802.pdf"),
    "delaval_mm25": ("DeLaval e ICAR, control periódico del medidor MM25 (2018)", "https://my.icar.org/wp-content/uploads/2026/02/MM25-W-MMSG-DeLaval3.pdf"),
    "delaval_vms": ("DeLaval, manual del operador VMS (2007, robot)", "https://www.icar.org/Documents/Automatic-Milking-Systems/6-DeLaval-VMS-2008-Operator-Manual.pdf"),
    "icar": ("ICAR, guía de medidores de leche (2020)", "https://www.icar.org/Guidelines/11-Milk-Recording-Devices.pdf"),
    "stewart": ("Stewart, Universidad de Minnesota (1998)", "https://bovine-ojs-tamu.tdl.org/AABP/article/view/5687/5533"),
    "mein": ("Mein, Universidad de Wisconsin (1994)", "https://bovine-ojs-tamu.tdl.org/AABP/article/view/6332/6633"),
    "virginia": ("Universidad de Virginia Tech, máquina de ordeño y mastitis", "https://vtechworks.lib.vt.edu/bitstream/handle/10919/80765/VCE404_742.pdf?sequence=1"),
    "cornell": ("Virkler, Universidad de Cornell (2023)", "https://www.uvm.edu/d10-files/documents/2024-09/Detection-Correction-and-Prevention-of-Milking-Equipment-Problems-on-Dairy-Farms-Virkler-2023.pdf"),
    "retirada": ("Virkler, Progressive Dairy, retirada de las unidades (2021)", "https://www.agproud.com/articles/55134-optimize-the-retraction-event-for-milking-units"),
    "patadas": ("Virkler y Pratt, Universidad de Cornell (2019)", "https://www.agproud.com/articles/37569-keep-your-cows-happy-at-milking-time"),
    "pennstate": ("Penn State, tiempos de la rutina (2026)", "https://extension.psu.edu/seconds-do-matter-in-your-milking-routine"),
    "penn_sobre": ("Penn State, sobreordeño (2025)", "https://extension.psu.edu/overmilking-test-yourself"),
    "penn_equipo": ("Penn State, mantenimiento del equipo (2024)", "https://extension.psu.edu/equipment-maintenance-for-milkers"),
    "moore": ("Moore-Foster y otros, J. Dairy Science (2019)", "https://doi.org/10.3168/jds.2018-14561"),
    "wieland25": ("Wieland y Heuwieser, J. Dairy Science (2025)", "https://doi.org/10.3168/jds.2025-26571"),
    "wieland22": ("Wieland y otros, J. Dairy Science (2022)", "https://doi.org/10.3168/jds.2021-21761"),
    "pezones": ("Wieland y otros, J. Dairy Science (2024)", "https://doi.org/10.3168/jds.2024-24354"),
    "ahdb": ("AHDB, mantenimiento de la máquina (Reino Unido)", "https://ahdb.org.uk/knowledge-library/dairy-cow-milking-milking-machine-maintenance"),
    "sensors": ("Wieland y otros, Sensors (2024), medidor MM27BC", "https://pmc.ncbi.nlm.nih.gov/articles/PMC10933921/"),
    "pulsado": ("Walker, Progressive Dairy, pulsado (2017)", "https://www.agproud.com/articles/28176-does-your-pulsation-system-need-a-check-up"),
    "merck": ("Manual Merck de veterinaria (2025)", "https://www.merckvetmanual.com/management-and-nutrition/stray-voltage-in-animal-housing/overview-of-stray-voltage-in-animal-housing"),
    "video": ("Advance Milking, video sobre el ensayo dinámico", "https://www.youtube.com/watch?v=qr5YZskxUyY"),
    "propio": ("Criterio propio, sin fuente publicada", ""),
}
# {problema: [(causa, qué revisar, dónde tiene más sentido, fuente)]}
CAUSAS = {
    "bimodal": [
        ("Poca estimulación", "Cronometrar en 10 vacas por operario el despunte y la limpieza: tienen que sumar 10 segundos o más por vaca.", ("turno", "sector", "sala"), "pennstate"),
        ("La unidad se coloca demasiado pronto o demasiado tarde", "Cronometrar del primer contacto a la colocación: de 60 a 120 segundos. Pasados los 150 también empeora.", ("turno", "sector", "sala"), "wieland25"),
        ("Cada operario o turno prepara distinto", "Comparar el orden de las tareas entre turnos. La rutina tiene que ser la misma en todos.", ("turno", "sector"), "delaval_mx"),
        ("Vacas asustadas o apuradas", "Mirar el arreo y el corral de espera: gritos, palos, perros, piso resbaladizo.", ("turno", "sala"), "patadas"),
        ("Vacas de poca leche, al final de la lactancia o rengas", "Comparar con los días en leche y la producción antes de corregir a los operarios; revisar renguera.", ("vacas",), "wieland22"),
        ("Forma de los pezones", "Mirar si son vacas de pezones con la punta plana.", ("vacas",), "pezones"),
        ("La propia medición asustó a la vaca", "Si hubo alguien maniobrando debajo de la vaca, repetir la medición a distancia.", ("vpr",), "video"),
    ],
    "sobreordeno": [
        ("Retirador que corta tarde", "Comparar el flujo de corte y el retardo cargados con el flujo real al retirar. Cambiarlos de a poco, por semana.", ("sala",), "delaval_mx"),
        ("Unidades en manual", "Contar cuántas se ordeñan en manual y por qué: en un tambo era por placas que fallaban.", ("unidad", "turno", "sala"), "cornell"),
        ("La válvula de corte no cierra o el cilindro está lento", "Con la unidad fuera de la vaca, ver que el vacío se corte y que la soga no se trabe.", ("unidad",), "retirada"),
        ("El flujo bajo es del arranque y no del final", "Mirar si en el mismo lugar también hay curva bimodal: DelPro suma los dos tiempos.", ("turno", "sector", "vacas"), "propio"),
        ("Se vuelve a colocar en vacas ya ordeñadas", "Mirar si los operarios recolocan o aprietan la unidad al final.", ("turno", "sector"), "penn_sobre"),
        ("Unidad mal alineada", "Ver que el colector quede parejo y que la manguera no tire.", ("puesto", "unidad"), "penn_sobre"),
    ],
    "deslizamientos": [
        ("Pezoneras vencidas", "Contar los ordeños desde el último cambio: las de goma van hasta 2.500. Ver labio, cuerpo y si están torcidas.", ("unidad", "sala"), "delaval_ar"),
        ("Aire que entra por un tubo o el colector", "Buscar tubos cortos rajados, tapa del colector floja y mangueras rotas. El medidor anota como deslizamiento el aire que dura 30 segundos o más.", ("unidad",), "sensors"),
        ("Aireador del colector tapado", "Destaparlo con la herramienta que corresponde. Con el orificio tapado baja el vacío y resbala.", ("unidad", "sala"), "ahdb"),
        ("Mala alineación o manguera que tira", "Mirar brazo, largo y torsión de las mangueras. Si pasa en un solo puesto, es lo primero.", ("puesto", "sector", "turno"), "virginia"),
        ("Vacío bajo o falta de reserva", "Si al caerse una pezonera se caen las demás, medir la reserva efectiva.", ("sala",), "grangetto"),
        ("Pezonera que no corresponde al rodeo", "Comparar el modelo con el largo y el ancho de los pezones de estas vacas.", ("sala", "vacas"), "delaval_mx"),
        ("Ubres o pezones difíciles", "Mirar forma de ubre y cuartos secos en las vacas que más lo repiten.", ("vacas",), "sensors"),
    ],
    "recolocaciones": [
        ("Se cae la unidad completa", "Posición, pezoneras en mal estado, ubre deformada o colector inundado.", ("unidad", "puesto", "sala"), "grangetto"),
        ("Se cae una y arrastra a las demás", "Medir la reserva real y la efectiva.", ("sala",), "grangetto"),
        ("Patadas", "Mirar en qué momento patean: al minuto y medio es mala bajada; al final, sobreordeño.", ("vacas", "turno"), "patadas"),
        ("Retiro antes de tiempo", "Si la leche no bajó bien, el retirador corta y hay que volver a colocar.", ("turno", "sala"), "delaval_mx"),
    ],
    "patadas": [
        ("La leche no bajó todavía", "Si patean cerca del minuto y medio, corregir estimulación y tiempos.", ("turno", "sector", "sala"), "patadas"),
        ("Sobreordeño", "Si patean al final, revisar el corte del retirador y el vacío.", ("unidad", "sala"), "patadas"),
        ("Pulsado irregular", "Medir el pulsado de la unidad en los dos lados y mirar tubos y filtros de aire.", ("unidad",), "pulsado"),
        ("Corriente parásita", "Si es siempre en los mismos puestos con distintas vacas y operarios, medir tensión en los puntos de contacto.", ("puesto", "unidad"), "merck"),
        ("Vaquillonas recién paridas o pezones lastimados", "Ver cuántas son de primera lactancia y el estado de los pezones.", ("vacas",), "patadas"),
    ],
    "vacio_bajo": [
        ("Aireador del colector tapado", "Destaparlo y volver a medir: tapado puede costar unos 8 kPa.", ("unidad", "sala"), "stewart"),
        ("Mucho largo, poco diámetro o mucha altura de manguera", "Medir largo, diámetro y altura hasta la línea: cada metro de altura cuesta cerca de 3 kPa.", ("sala", "unidad"), "stewart"),
        ("El medidor u otro accesorio frena la leche", "Medir el vacío antes y después de cada pieza: donde más cae, está el freno.", ("unidad", "sala"), "stewart"),
        ("Entrada de aire en la unidad", "Buscar fugas en colector, tubos y pezoneras.", ("unidad",), "virginia"),
        ("Vacío de trabajo bajo", "Ver primero que la línea se mantenga. Tocar el regulador recién después de descartar lo anterior.", ("sala",), "mein"),
    ],
    "vacio_alto": [
        ("Vacío de trabajo alto", "Contrastar el vacuómetro del tambo con uno de referencia y revisar el regulador. Bajar de a poco y volver a medir.", ("sala",), "cornell"),
        ("Vacas de poca leche", "Con poco flujo el vacío del colector se acerca al de la línea: medir también vacas de más leche.", ("vacas",), "propio"),
    ],
    "final_alto": [
        ("La unidad queda puesta sin leche", "Sin flujo el vacío sube solo hasta el de la línea: revisar cuándo corta el retirador.", ("sala", "unidad"), "grangetto_din"),
        ("Vacío de trabajo alto", "Si pasa en casi todas, revisar regulador y vacuómetro.", ("sala",), "grangetto_din"),
        ("Válvula de corte lenta", "Ver en las unidades medidas que el vacío se corte al retirar.", ("unidad",), "retirada"),
    ],
    "linea": [
        ("La leche tapona la línea", "Revisar pendiente (0,8 % o más), subidas, diámetro y cuántas unidades descargan por tramo.", ("sala",), "cornell"),
        ("Falta de reserva o fugas", "Abrir una unidad: si el vacío cae más de 2 kPa, buscar gomas y mangueras gastadas.", ("sala",), "cornell"),
        ("Regulador sucio o mal ubicado", "Limpiarlo y comparar el vacío en el regulador y en el recibidor.", ("sala",), "mein"),
        ("Aire que entra al colocar", "Ver que doblen el tubo corto al colocar.", ("turno", "sector"), "virginia"),
    ],
    "estimulo": [
        ("El tiempo entre la preparación y la colocación no es parejo", "Cronometrar y achicar la cantidad de vacas que se preparan por vuelta.", ("turno", "sala"), "pennstate"),
    ],
    "flujo_bajo": [
        ("Pezoneras vencidas o torcidas", "Cambiar o enderezar. Vencidas bajan el flujo.", ("unidad",), "delaval_ar"),
        ("Pulsador o tubo de pulsado", "Medir el pulsado; buscar tubos cortos de aire rajados y tomas de aire tapadas.", ("unidad",), "penn_equipo"),
        ("Manguera aplastada o aireador tapado", "Buscar dobleces, precintos apretados y el orificio del colector tapado.", ("unidad",), "penn_equipo"),
        ("Medidor que mide de menos", "El flujo sale del mismo medidor: si el ordeño no dura más, probar la calibración.", ("unidad",), "propio"),
    ],
    "leche": [
        ("Medidor descalibrado", "Confirmar con una prueba de calibración: es lo que corresponde cuando el desvío pasa de 3 %.", ("unidad",), "icar"),
        ("Entrada de aire entre el colector y el medidor", "Arreglar las fugas antes de calibrar: el aire cambia la lectura.", ("unidad",), "delaval_mm25"),
        ("Canal del medidor sucio, o cambió la manguera o la altura", "Limpiar y revisar. Si cambió el diámetro, el largo o la altura, hay que recalibrar con leche.", ("unidad",), "delaval_mm25"),
    ],
    "bloqueos": [
        ("Aireador del colector tapado", "Es lo que detecta el controlador. Destaparlo; si sigue, ver que la pieza sea la correcta.", ("unidad", "sala"), "delaval_mpc"),
    ],
    "conductividad": [
        ("Electrodos sucios", "Hacer un lavado completo y mirar si vuelve a lo normal. Ver que las entradas de aire no estén tapadas.", ("unidad",), "delaval_vms"),
        ("Cable o alimentación del medidor", "Revisar conexiones. Si se corre una sola unidad con muchas vacas distintas, no son las vacas.", ("unidad",), "delaval_vms"),
    ],
    "manual": [
        ("Placa o retirador que falla", "Preguntar por qué se usa en manual y marcar la unidad para el service.", ("unidad",), "cornell"),
        ("Costumbre del turno", "Ver si es siempre el mismo turno o sector.", ("turno", "sector"), "propio"),
    ],
    "error_medidor": [("Comunicación o sensor del medidor", "Revisar cable, conexión y limpieza.", ("unidad",), "delaval_vms")],
    # Las que salen de la combinación de medidas de una unidad (`chequeo_diagnostico._que_parece`).
    "deja_leche": [
        ("La unidad deja leche en la ubre", "Repasar a mano algunas vacas al salir de esta unidad y después revisar pezoneras, pulsado y mangueras.", ("unidad",), "penn_equipo"),
    ],
    "retira_antes": [
        ("El retirador corta antes", "Comparar el flujo de corte y el retardo de esta unidad con los de las demás.", ("unidad",), "retirada"),
    ],
    "sin_leche": [
        ("El medidor no comunica", "Revisar cable y conexión; probar con agua si suma.", ("unidad",), "delaval_vms"),
        ("La válvula de corte no abre", "Ver que la unidad tenga vacío al colocar.", ("unidad",), "propio"),
    ],
}
PARECE = {
    "mide_menos": "Da menos leche, pero el ordeño dura lo mismo{}: parece que el medidor mide de menos.",
    "mide_mas": "Da más leche que la prevista y el ordeño dura lo mismo: parece que el medidor mide de más.",
    "deja_leche": "Las vacas que pasan por acá dan {} % más en el ordeño siguiente: parece que esta unidad deja leche en la ubre.",
    "retira_antes": "Da menos leche, el ordeño es más corto y se retira con más flujo: parece que corta antes de tiempo.",
    "ordena_lento": "El flujo es más bajo y el ordeño dura más: parece que la unidad ordeña lento, no que mida mal.",
    "sensor": "Solo se corre la conductividad, con muchas vacas distintas: parece el sensor y no las vacas.",
    "sin_leche": "Tiene demasiados ordeños casi sin leche anotada.",
    "resbala": "",
}
_PRIMERO = {"mide_menos": "leche", "mide_mas": "leche", "deja_leche": "deja_leche", "ordena_lento": "flujo_bajo", "retira_antes": "retira_antes",
            "sensor": "conductividad", "sin_leche": "sin_leche"}
SEGURO = {3: "Lo vieron el VPR y DelPro", 2: "Lo ve uno de los dos", 1: "Falta confirmarlo"}
_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def _n(x, dec=1) -> str:
    t = f"{x:,.{dec}f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return t.rstrip("0").rstrip(",") if "," in t else t


def _fecha(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{_DIAS[d.weekday()]} {d:%d/%m}"


def _lista(x) -> str:
    x = [str(i) for i in x]
    return x[0] if len(x) == 1 else f"{', '.join(x[:-1])} y {x[-1]}"


def causas(problemas: list, lugares: list, tope: int = 5) -> list:
    """Las causas de esos problemas: primero las que tienen sentido en ese lugar, sin repetir. De cada una, qué, qué revisar y fuente."""
    res, vistas = [], set()
    for p in problemas:
        suyas = CAUSAS.get(p, [])
        # Las del lugar más preciso van antes: «puesto» antes que «unidad». Las que no son de ahí, al final.
        for causa, revisar, en, fuente in sorted(suyas, key=lambda c: min([lugares.index(x) for x in c[2] if x in lugares] or [99])):
            if causa not in vistas and (not lugares or any(x in lugares for x in en)):
                vistas.add(causa)
                res.append({"causa": causa, "revisar": revisar, "fuente": FUENTES[fuente][0], "url": FUENTES[fuente][1]})
    # Con varios problemas, que ninguno tape a los demás: los primeros de cada uno ya vienen en orden.
    return res[:tope] or (causas(problemas, [], tope) if lugares and any(CAUSAS.get(p) for p in problemas) else [])


def _titulo(t: dict, a: dict) -> str:
    if t["tipo"] == "unidad":
        u = next(x for x in a["unidades"] if x["unidad"] == t["cual"])
        return f"Unidad {t['cual']}" + (f", puestos {_lista(u['puestos'])}" if len(u["puestos"]) > 1 else "")
    if t["tipo"] == "turno":
        return f"Turno {t['cual']}, desde las {next((x['hora'] for x in a['turnos'] if x['numero'] == t['cual']), '—')}"
    if t["tipo"] == "sector":
        return f"Sector {t['cual']}, puestos {next((x['puestos'] for x in a['sectores'] if x['numero'] == t['cual']), '—')}"
    return "Toda la sala" if t["tipo"] == "sala" else "Algunas vacas"


def _que_es(clave: str) -> str:
    from chequeo_diagnostico import TITULOS
    return TITULOS.get(clave, clave)


_MEDIDA = {"bimodal": "% de los ordeños con el flujo que cae al arrancar", "sobreordeno": "% del ordeño con flujo bajo", "deslizamientos": "% de los ordeños con deslizamientos",
           "recolocaciones": "% de los ordeños con recolocaciones", "patadas": "% de los ordeños con patadas"}


def _de_unidad(t: dict, a: dict, dg: dict) -> tuple:
    """(por qué, causas) de una unidad."""
    u, x = next(x for x in a["unidades"] if x["unidad"] == t["cual"]), dg["unidades"].get(str(t["cual"]), {})
    porque, un_puesto = [], False
    for p in u["perdidas"]:
        if p["puntos"] < 5:
            continue
        unidad = "" if not p["unidad"] else f" {p['unidad']}" + (" de los ordeños" if p["pct"] else "")
        donde = f" Solo en el puesto {p['donde'][0]}." if isinstance(p["donde"], list) and len(p["donde"]) == 1 else \
            " En los dos puestos." if p["donde"] == "ambos" else ""
        un_puesto = un_puesto or "Solo" in donde
        porque.append(f"{p['nombre']}: {_n(p['obs'])}{unidad}, y se esperaba {_n(p['esp'])}.{donde}")
    dichos = {p["factor"] for p in u["perdidas"] if p["puntos"] >= 5}
    for p in dg["problemas"]:
        for l in p["lugares"]:
            if l["tipo"] == "unidad" and l["cual"] == t["cual"] and p["clave"] not in dichos and not (p["clave"] == "sobreordeno" and "bajo_arranque" in dichos):
                porque.append(f"{p['titulo']}: {_n(l['valor'])} {_MEDIDA[p['clave']]}, contra {_n(l['resto'])} en el resto.")
    if x.get("desde"):
        porque.append(f"Empezó el {_fecha(x['desde'])}.")
    parece = x.get("parece")
    if parece and PARECE[parece]:
        s = x.get("siguiente")
        porque.append(PARECE[parece].format(_n(s["dif"]) if parece == "deja_leche" else " y en el ordeño siguiente esas vacas dan lo normal" if s else ""))
    # Lo que es de un turno o de un sector no se le carga a la unidad donde justo se midió.
    tambien = [p["titulo"].lower() for p in dg["problemas"] if t["cual"] in p["unidades_vpr"] and not any(x["tipo"] != "unidad" for x in p["lugares"])]
    if tambien:
        porque.append(f"En la vaca que se midió acá, el VPR encontró: {'; '.join(tambien)}.")
    if parece in ("mide_menos", "mide_mas"):
        return porque, causas(["leche"], ["unidad"])
    return porque, causas(([_PRIMERO[parece]] if parece in _PRIMERO else []) + t["problemas"], ["puesto", "unidad"] if un_puesto else ["unidad"])


def _lo_ve(p: dict) -> str:
    v = p["lo_ve"]
    if v["que"] == "solo_delpro":
        return "Sale de los ordeños de DelPro; el VPR no lo mide aparte."
    vpr = f"El VPR lo encontró en {v['encontro']} de {v['midio']} ordeños medidos." if v["encontro"] else f"El VPR no lo encontró en los {v['midio']} ordeños medidos."
    if v["que"] == "sin_medida":
        return vpr + " DelPro no registra esto, así que no se sabe si pasa siempre."
    de = f"DelPro {'también ' if v['vistos'] else ''}lo registra en {v['vistos']} de {'esos' if v['buscados'] == v['encontro'] else 'los'} {v['buscados']} que se encontraron"
    no = "El medidor anota solo las entradas de aire de 30 segundos o más: las cortas las ve nada más que el VPR." if p["clave"] == "deslizamientos" else \
        "Los dos métodos ven cosas distintas; conviene repetir la medición."
    return vpr + {"confirma": f" {de}: los dos ven lo mismo.", "en_parte": f" {de}: coinciden en parte.",
                  "no_se_ve": f" {de}: no coinciden. {no}",
                  "no_alcanza": "" if not v["encontro"] else " Son muy pocos para saber si DelPro ve lo mismo."}[v["que"]]


def _donde(p: dict, a: dict) -> str:
    if p["general"] is None:
        return f"Se vio en {'la unidad' if len(p['unidades_vpr']) == 1 else 'las unidades'} {_lista(p['unidades_vpr'])}." if p["unidades_vpr"] else ""
    base = f"En general: {_n(p['general'])} {_MEDIDA[p['clave']]}."
    if p["lugares"]:
        base += " Se junta en " + _lista([f"{'la unidad' if x['tipo'] == 'unidad' else 'el ' + x['tipo']} {x['cual']} ({_n(x['valor'])})" for x in p["lugares"][:5]]) + "."
    else:
        base += " No se junta en ninguna unidad, sector ni turno."
    if p["vacas"]:
        base += f" Depende mucho de la vaca: una de cada diez junta el {p['vacas']['parte']} % de los casos."
    return base


def _barras(t: dict, a: dict, dg: dict) -> list:
    """Lo que se dibuja de un trabajo: cada medida suya contra lo que se esperaba o contra el resto."""
    if t["tipo"] != "unidad":
        p = next(p for p in dg["problemas"] if p["clave"] == t["problemas"][0])
        return [] if t["resto"] is None else [{"titulo": _MEDIDA[p["clave"]], "valor": t["valor"], "ref": t["resto"], "contra": "El resto"}]
    u = next(x for x in a["unidades"] if x["unidad"] == t["cual"])
    res = [{"titulo": f"{p['nombre']}" + (f", {p['unidad']}" + (" de los ordeños" if p["pct"] else "") if p["unidad"] else ""), "valor": p["obs"], "ref": p["esp"], "contra": "Se esperaba"}
           for p in u["perdidas"] if p["puntos"] >= 5]
    dichos = {p["factor"] for p in u["perdidas"] if p["puntos"] >= 5}
    return res + [{"titulo": _MEDIDA[p["clave"]], "valor": l["valor"], "ref": l["resto"], "contra": "El resto"} for p in dg["problemas"] for l in p["lugares"]
                  if l["tipo"] == "unidad" and l["cual"] == t["cual"] and p["clave"] not in dichos and not (p["clave"] == "sobreordeno" and "bajo_arranque" in dichos)]


def _con_estatico(trabajos: list, est: dict | None) -> list:
    """Suma lo que dio mal en el chequeo estático: un pulsador, a su unidad; lo demás, a un trabajo de toda la sala. Va primero en su
    nivel de seguridad: es una medición contra una norma, no una comparación."""
    if not est or not est["hallazgos"]:
        return trabajos
    dia = _fecha(est["dia"])
    que = {"f": "la frecuencia", "ra": "la relación delantera", "rb": "la relación trasera", "b": "la fase b", "d": "la fase d"}
    pulsador = {"causa": "Pulsador fuera de límites", "revisar": "Hacer el servicio (membranas, filtros y mangueras) y volver a medirlo.", "fuente": f"Chequeo estático del {dia}", "url": ""}
    frena = {"causa": "Algo frena la leche en esa unidad", "revisar": "Comparar manguera, medidor y filtro con los de una unidad buena, y repetir la prueba con agua.", "fuente": pulsador["fuente"], "url": ""}
    medidor = {"causa": "Medidor descalibrado", "revisar": "Limpiarlo, calibrarlo y volver a probarlo.", "fuente": pulsador["fuente"], "url": ""}
    # (unidad, problema, por qué, qué revisar, barras)
    suyos = [(p["n"], "pulsado", f"En el estático del {dia}, el pulsador dio fuera de límites en {_lista([que[k] for k in p['mal']])}.", pulsador, []) for p in est["pulsadores"] if p["mal"]]
    for x in est.get("agua", []):
        if x["estado"] in ("at", "mal") or x["de_mas"]:
            suyos.append((x["n"], "agua", f"En la prueba con agua del {dia}" + (f", el colector quedó en {_n(x['claw'])} kPa" if x["claw"] is not None else "")
                          + (f"{' y' if x['claw'] is not None else ','} perdió {_n(x['caida'])} kPa desde la línea" if x["caida"] is not None else "") + ".", frena, []))
    suyos += [(x["n"], "medidor", f"En la prueba del {dia}, el medidor leyó {_n(x['read'])} kg y se pesaron {_n(x['real'])}: {_n(abs(x['error']))} % de {'más' if x['error'] > 0 else 'menos'}.", medidor,
               [{"titulo": "Prueba del medidor, kg", "valor": x["read"], "ref": x["real"], "contra": "Pesado"}]) for x in est.get("medidores", []) if x["estado"] == "mal"]
    nuevos = []
    for n, problema, texto, revisar, barras in suyos:
        suyo = next((t for t in trabajos + nuevos if t["tipo"] == "unidad" and t["cual"] == n), None)
        if suyo is None:
            nuevos.append({"titulo": f"Unidad {n}", "tipo": "unidad", "cual": n, "seguro": 2, "seguro_texto": "Lo midió el estático", "casos": None,
                           "problemas": [problema], "barras": barras, "porque": [texto], "revisar": [revisar]})
            continue
        suyo["porque"].append(texto)
        suyo["barras"] = suyo.get("barras", []) + barras
        suyo["revisar"] = [revisar] + [x for x in suyo["revisar"] if x["causa"] != revisar["causa"]]
        if suyo in trabajos and "estático" not in suyo["seguro_texto"] and suyo["seguro_texto"] != "Lo ven los tres":
            suyo["seguro_texto"] = "Lo ven los tres" if suyo["seguro"] == 3 else "Lo ven DelPro y el estático"
            suyo["seguro"] = 3
    sala = [h for h in est["hallazgos"] if not h["por_unidad"]]
    if sala:
        nuevos.append({"titulo": "El equipo, para toda la sala", "tipo": "sala", "cual": None, "seguro": 3 if any(h["estado"] == "mal" for h in sala) else 2, "seguro_texto": f"Lo midió el estático del {dia}", "casos": None,
                       "problemas": ["estatico"], "barras": [], "porque": [f"{h['titulo']}: {h['texto']}" for h in sala],
                       "revisar": [{"causa": h["titulo"], "revisar": h["accion"], "fuente": f"Chequeo estático del {dia}", "url": ""} for h in sala]})
    return sorted(nuevos + trabajos, key=lambda t: (-t["seguro"], t["problemas"] != ["estatico"]))


def armar(a: dict | None, est: dict | None = None, rutina: dict | None = None) -> dict | None:
    """Los textos del diagnóstico a partir del análisis guardado. Se arma al leer: una causa nueva vale también para los chequeos viejos."""
    dg = (a or {}).get("diagnostico")
    if not dg:
        return None
    trabajos = []
    for t in dg["trabajos"]:
        if t["tipo"] == "unidad":
            porque, rev = _de_unidad(t, a, dg)
        else:
            p = next(p for p in dg["problemas"] if p["clave"] == t["problemas"][0])
            porque = [f"{p['titulo']}." if t["resto"] is None else f"{p['titulo']}: {_n(t['valor'])} {_MEDIDA[p['clave']]}, contra {_n(t['resto'])} en el resto.", _lo_ve(p)]
            if t["tipo"] in ("sala", "vacas") and p["general"] is not None:
                porque.append(_donde(p, a))
            rev = causas(t["problemas"], [t["tipo"]])
        trabajos.append({"titulo": _titulo(t, a), "tipo": t["tipo"], "cual": t["cual"], "seguro": t["seguro"], "seguro_texto": SEGURO[t["seguro"]],
                         "casos": t["casos"], "problemas": t["problemas"], "barras": _barras(t, a, dg), "porque": porque, "revisar": rev})
    problemas = []
    for p in dg["problemas"]:
        lugares = list(dict.fromkeys(x["tipo"] for x in p["lugares"])) + (["vacas"] if p["vacas"] else [])
        suyas = causas([p["clave"]], lugares or ["sala"], 4)
        if p["clave"] == "bimodal" and p["lo_ve"]["que"] == "no_se_ve":
            suyas = causas(["bimodal"], ["vpr"]) + suyas
        problemas.append({"clave": p["clave"], "titulo": p["titulo"], "lo_ve": p["lo_ve"], "general": p["general"], "medida": _MEDIDA.get(p["clave"], ""), "lugares": p["lugares"][:4], "textos": [x for x in (_lo_ve(p), _donde(p, a), rutina_chequeo.por_problema(rutina, p["clave"])) if x], "causas": suyas})
    r, representan = dg["representan"], ""
    if r:
        raras = [x for x in r if not x["parecidas"]]
        representan = f"Las {r[0]['vacas']} vacas medidas se parecen al rodeo en leche, flujo y duración." if not raras else \
            "Las vacas medidas no son las típicas del rodeo: " + _lista([f"en {x['titulo']} están por {'encima' if x['percentil'] > 50 else 'debajo'} del {x['percentil'] if x['percentil'] > 50 else 100 - x['percentil']} % de los ordeños" for x in raras]) \
            + ". En el próximo chequeo conviene medir también otras."
    return {"trabajos": _con_estatico(trabajos, est), "problemas": problemas, "representan": representan}
