# -*- coding: utf-8 -*-
"""El registro de versiones de LactIA: el número que se ve al pie del menú y qué trajo cada una.

**Cada tanda que se sube a GitHub agrega su entrada ARRIBA de VERSIONES**, en el mismo commit. El segundo número sube con cada
tanda; el primero, con un cambio grande. Los textos los lee el tambo: qué cambió para quien usa la pantalla, sin nombres de
archivos ni nada privado (el repositorio es público).

Además se lee qué commit hay en la carpeta. El que había al arrancar es el que está corriendo: si después cambió, los archivos se
actualizaron pero falta reiniciar, y se dice."""
import datetime as dt
import os

RAIZ = os.path.dirname(os.path.abspath(__file__))
_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")

VERSIONES = (
    ("2.14", "2026-12-28", (
        "Ficha de la vaca: los días en leche se cuentan hasta hoy, como en DelPro. Antes quedaban en el último día con registro, uno o dos menos.",
        "La última inseminación es la de la lactancia actual: una vaca recién parida ya no muestra el servicio de la preñez anterior.",
    )),
    ("2.13", "2026-12-28", (
        "Tasa de preñez de novillas: ahora cuenta a las que se inseminaron antes de la edad de primera inseminación, que faltaban. Los servicios, las preñeces y los abortos salen del mismo historial que usa DelPro.",
        "Van a verse más novillas inseminadas y preñadas que antes, y una concepción algo más baja.",
    )),
    ("2.12", "2026-12-28", (
        "Salud del rodeo, «Células somáticas»: las vacas secas con más de 300.000 se ven en una lista aparte, con la fecha de su último control. No cambian los promedios de los rodeos en ordeñe.",
        "Análisis de Producción: la cantidad de vacas con leche de cada rodeo coincide con DelPro. Suma a la que se ordeñó y quedó con el total del día en cero.",
    )),
    ("2.11", "2026-12-28", (
        "Tasa de preñez de vacas: aptas, inseminadas, preñadas y abortos dan lo mismo que el informe de DelPro. Además muestra cuántas vacas en condiciones no tienen ningún servicio, que DelPro no cuenta.",
        "Eficacia de Inseminación: los servicios de cada inseminador y su resultado son los mismos que en DelPro.",
    )),
    ("2.10", "2026-12-28", (
        "Tareas pendientes: «Chequeos de preñez pendientes» es la misma lista que «Diagnóstico de gestación por hacer» de DelPro. Llega hasta 310 días desde la última inseminación (antes, 120 días de atraso) y dice cuáles están marcadas para descarte.",
    )),
    ("2.9", "2026-12-28", (
        "Tareas pendientes: «Vacas y novillas para inseminar» es la misma lista que «Inseminación esperada» de DelPro. Suma las novillas con edad de servicio, saca las marcadas para descarte y espera al próximo celo de la que tiene uno cargado.",
        "Rendimiento Sala, en la rotativa: las sesiones se separan por los horarios cargados en DelPro. Si una suma ordeños de otra tanda, la pantalla lo avisa y muestra cuánto rindió la tanda principal.",
    )),
    ("2.8", "2026-12-28", (
        "Rutina de ordeño, «Análisis detallado»: los 18 valores del gráfico de rendimiento de DelPro, vuelta por vuelta o mangada por mangada.",
        "Se compara con lo habitual de ese ordeño en los 7 días anteriores y se ve qué vaca y puesto tuvo cada evento. No califica.",
    )),
    ("2.7", "2026-12-27", (
        "Tasa de preñez: las vacas aptas se cuentan casi igual que en DelPro. La que abortó vuelve a contar; la que se fue, se marcó para descarte o estuvo disponible menos de medio período, no.",
        "Dashboard: los machos ya no cuentan como novillas y se ven aparte en la composición del rodeo.",
    )),
    ("2.6", "2026-12-27", (
        "Dashboard: los kg del día, el promedio por vaca y las vacas ordeñadas se cuentan como en DelPro, con todos los ordeños.",
        "Dashboard: la composición del rodeo muestra solo los animales del tambo, aunque la base tenga rebaños de otros.",
        "Reporte semanal: cada evento cuenta en el rebaño donde estaba la vaca ese día, aunque después se haya mudado.",
    )),
    ("2.5", "2026-12-27", (
        "Cada tambo cuenta el día desde la misma hora que DelPro: un ordeño de madrugada puede ser del día anterior.",
        "Configuración, «Sala de ordeño»: se ve esa hora y se puede cambiar.",
    )),
    ("2.4", "2026-12-27", (
        "Reporte semanal: vuelve a mostrar inseminaciones, celos, diagnósticos, partos, abortos y secados.",
        "Tareas pendientes: «Vacas para secar» muestra las que faltan secar en los próximos 15 días, no las que ya están secas.",
    )),
    ("2.3", "2026-12-27", (
        "Genética: ya no se usan los datos de toros inventados para las pruebas. El padre sin datos reales queda «sin dato».",
        "La planilla para completar los padres del rodeo ahora sí se lee.",
    )),
    ("2.2", "2026-12-27", (
        "Consultas e IA: cada respuesta se puede imprimir, guardar en PDF y mandar por WhatsApp o por correo.",
        "El número de versión y lo que trajo cada una, al pie del menú.",
    )),
    ("2.1", "2026-12-27", (
        "Tareas pendientes: cada tambo ve solo sus vacas, y «Vacas para inseminar» usa la espera voluntaria configurada.",
        "La inteligencia artificial usa modelos más nuevos en el chat, los avisos y los informes, y ya no corta las respuestas.",
    )),
    ("2.0", "2026-12-27", (
        "Diseño nuevo en todas las pantallas, en la computadora y en el celular.",
        "Las pantallas cargan más rápido, y un cálculo que falla se avisa.",
        "Análisis de Rentabilidad: costo de la recría y la vaquillona.",
        "Conciliación de grupos: un renglón por rodeo y un solo lugar para elegir su lote.",
    )),
    ("1.0", "2026-12-21", (
        "Análisis de Rentabilidad: costo por litro, punto de equilibrio y los últimos 12 meses.",
        "Desde acá se lleva el registro; lo anterior no tiene número.",
    )),
)


def _leer(ruta: str) -> str:
    try:
        with open(ruta, encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def commit_en_disco(raiz: str = RAIZ) -> str:
    """Los primeros 7 caracteres del commit de la carpeta, o "" si no se puede saber. Sin llamar a git: puede no estar en el PATH."""
    git = os.path.join(raiz, ".git")
    cabeza = _leer(os.path.join(git, "HEAD"))
    if not cabeza.startswith("ref: "):
        return cabeza[:7]
    rama = cabeza[5:]
    suelto = _leer(os.path.join(git, *rama.split("/")))
    if suelto:
        return suelto[:7]
    for linea in _leer(os.path.join(git, "packed-refs")).splitlines():
        if linea.endswith(" " + rama):
            return linea[:7]
    return ""


COMMIT = commit_en_disco()  # el que está corriendo: se lee una vez, al arrancar


def fecha_legible(iso: str) -> str:
    f = dt.date.fromisoformat(iso)
    return f"{_DIAS[f.weekday()]} {f:%d/%m/%Y}"


def para_la_pantalla() -> dict:
    en_disco = commit_en_disco()
    return {"numero": VERSIONES[0][0], "fecha": fecha_legible(VERSIONES[0][1]), "commit": COMMIT,
            "falta_reiniciar": bool(COMMIT and en_disco and en_disco != COMMIT),
            "historial": [{"numero": n, "fecha": fecha_legible(f), "cambios": c} for n, f, c in VERSIONES]}
