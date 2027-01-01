# -*- coding: utf-8 -*-
"""El registro de versiones de LactIA: el número que se ve al pie del menú y qué trajo cada una.

**Cada tanda que se sube a GitHub agrega su entrada ARRIBA de VERSIONES**, en el mismo commit. El segundo número sube con cada
tanda; el primero, con un cambio grande. Los textos los lee el tambo: qué cambió para quien usa la pantalla, sin nombres de
archivos ni nada privado (el repositorio es público).

Además se lee qué commit hay en la carpeta. El que había al arrancar es el que está corriendo: si después cambió, los archivos se
actualizaron pero falta reiniciar, y se dice."""
import ast
import datetime as dt
import json
import os
import subprocess
import sys

RAIZ = os.path.dirname(os.path.abspath(__file__))
_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")

VERSIONES = (
    ("2.47", "2027-01-01", (
        "Chequeo de máquina, estático y lavado: «Informe para el cliente», resumido y en palabras simples, e «Informe completo», con los relojes y las tablas de cada unidad.",
        "El informe completo del dinámico trae los valores de todas las vacas, todas las unidades, todo lo que hay para revisar y el límite debajo de cada reloj.",
        "Para tenerlos en PDF, al imprimir elegí «Guardar como PDF»: el archivo ya sale con el nombre del tambo y la fecha.",
    )),
    ("2.46", "2027-01-01", (
        "Salud del rodeo, Condición corporal: las vacas por debajo y por arriba de la banda se ven por separado, en el gráfico y en dos listas.",
        "La tolerancia que se elige ahí queda guardada para ese tambo, y la usan también el Resumen y el Mapa de problemas. Con un botón se vuelve a la de DelPro.",
        "En el Mapa de problemas, la condición corporal baja y la alta son dos problemas distintos.",
    )),
    ("2.45", "2027-01-01", (
        "Salud del rodeo, «Mapa de problemas»: vista nueva en anillos. Cuantos más problemas junta una vaca, más al centro está; al tocarla se ve todo lo que tiene.",
        "A la derecha, qué problemas coinciden en las mismas vacas y la lista, que se filtra por coincidencia, problema o nivel. La vista anterior sigue en el botón «Puntos».",
    )),
    ("2.44", "2027-01-01", (
        "Chequeo de máquina, estático y lavado: cada control que tiene límite se ve en un reloj como los del dinámico, con el límite, lo que dio el chequeo anterior y qué hacer si está mal.",
        "Los relojes salen también al imprimir.",
    )),
    ("2.43", "2027-01-01", (
        "Chequeo de máquina: la lista de chequeos está arriba de todo, en el dinámico y en el estático. Al tocar una fecha, lo de abajo es de ese chequeo, también los relojes.",
    )),
    ("2.42", "2027-01-01", (
        "Chequeo de máquina: el dinámico y el estático con el lavado tienen cada uno su solapa, y cada uno su propia evolución.",
        "Las 23 preguntas de rutina y mantenimiento se pueden contestar en un Excel y subirlo al chequeo. La planilla se baja del mismo chequeo y, si es de otro día o de otro tambo, no se guarda.",
        "El chequeo estático se puede imprimir solo.",
    )),
    ("2.41", "2027-01-01", (
        "Chequeo de máquina: si el tambo no tiene cargados sus puestos por lado en Configuración, el chequeo ya no se rechaza por las bajadas. Avisa que no las puede comprobar.",
    )),
    ("2.40", "2027-01-01", (
        "Chequeo de máquina: un chequeo cargado por error se puede eliminar desde la web, escribiendo el nombre del tambo. «Anular» sigue estando, para sacarlo de las cuentas sin perderlo.",
        "Antes de cargar se escribe el nombre del tambo, y la cantidad de bajadas del chequeo tiene que ser la de ese tambo. Si no coincide, no se guarda.",
    )),
    ("2.39", "2027-01-01", (
        "Chequeo de máquina: el chequeo estático, el agua y el lavado se pueden cargar desde un Excel, desde cualquier PC. La planilla vacía se baja de la misma pantalla y se pueden subir varias juntas.",
    )),
    ("2.38", "2027-01-01", (
        "Chequeo de máquina: «Qué dice DelPro de esta vaca» ahora también en gráficos: el flujo de ese ordeño contra el de ella de siempre, y su leche, flujo y conductividad ordeño por ordeño.",
        "Una tira muestra en cuáles de sus ordeños cayó el flujo, deslizó o pateó. También sale en el informe para imprimir.",
    )),
    ("2.37", "2027-01-01", (
        "Chequeo de máquina › Evolución: se suman los chequeos estáticos, con la prueba de agua, los medidores y el lavado, comparados en gráficos de líneas.",
        "Una tabla muestra qué unidades fallaron en cada chequeo y en qué. Los controles que alguna vez dieron mal tienen su propio gráfico.",
    )),
    ("2.36", "2027-01-01", (
        "Chequeo de máquina: nueva solapa «Evolución», con los chequeos comparados en gráficos de líneas. Se elige cuáles entran y se ve el promedio y cada vaca medida.",
        "Una tabla dice cuánto cambió cada medida del primero al último, y si el cambio es claro o puede ser por las vacas que se midieron. Se puede imprimir.",
    )),
    ("2.35", "2027-01-01", (
        "Chequeo de máquina: «Informe para el cliente», una versión corta en palabras simples con lo que hay que revisar. El completo sigue en su propio botón.",
    )),
    ("2.34", "2027-01-01", (
        "Chequeo de máquina: el informe para imprimir lleva todos los gráficos de la pantalla, cada uno con su explicación.",
        "También suma lo que encontró el VPR y, debajo de la curva de cada vaca, lo que DelPro dice de ella.",
    )),
    ("2.33", "2027-01-01", (
        "Chequeo de máquina: las 23 preguntas de rutina y mantenimiento, con el cuadro de a qué afecta cada «no». Si la respuesta no coincide con lo medido, lo dice.",
        "Ensayo dinámico: una tabla por vaca con rodeo, lactancia, días en leche, leche, vacío, estímulo y flujos, con promedio y desvío.",
        "El informe para imprimir suma los vúmetros, los datos del tambo, el ensayo dinámico, la rutina, las recomendaciones del técnico y la firma.",
    )),
    ("2.32", "2027-01-01", (
        "Chequeo de máquina: lo que midió el VPR y lo que registra DelPro se comparan en gráficos, problema por problema. Los textos quedan plegados y se abren al tocarlos.",
        "En la curva de cada vaca se ve también el flujo que DelPro guardó en los primeros dos minutos.",
        "El chequeo estático suma la prueba con agua, los medidores de leche y el lavado, con un gráfico por unidad. Lo que da mal se agrega a lo que hay que revisar de esa unidad.",
    )),
    ("2.31", "2026-12-31", (
        "Chequeo de máquina: cada medida se ve en un vúmetro circular, con los colores del rango y una marca en el chequeo anterior.",
        "Chequeo estático: se cargan la bomba, el regulador, las reservas, las fugas y los pulsadores, y dice qué está fuera de límite mientras se escribe. Los pulsadores se pueden pegar desde Excel.",
        "Lo que da mal en el estático entra en la lista de qué revisar primero: un pulsador, en su unidad. También sale en el informe para imprimir.",
    )),
    ("2.30", "2026-12-31", (
        "Chequeo de máquina: un gráfico de líneas por cada medida, con todos los chequeos, y dice si mejoró contra el anterior.",
        "También muestra día por día lo que registra DelPro, de dos semanas antes a dos después del chequeo.",
        "Los días de chequeo y de trabajo quedan marcados en los gráficos por día de Rutina y en Unidades.",
    )),
    ("2.29", "2026-12-31", (
        "Chequeo de máquina: dice qué conviene revisar primero. Cruza el VPR con todos los ordeños y separa si el problema es de una unidad, un puesto, un sector, un turno, las vacas o toda la sala.",
        "Cada problema trae causas posibles y qué ir a mirar, con la fuente de donde sale. También avisa desde qué día falla una unidad y si parece la unidad o el medidor.",
        "Podés anotar qué unidades se arreglaron y qué día: compara antes y después contra las que no se tocaron.",
        "«Informe para imprimir»: el chequeo completo en hojas A4, para dejar en el tambo.",
    )),
    ("2.28", "2026-12-31", (
        "Chequeo de máquina: lo que midió el VPR se compara con todos los ordeños de las dos semanas de antes y de después, por turno y por sector de la fosa, para ver si pasa siempre y dónde.",
        "Muestra el puntaje de las unidades medidas antes y después del chequeo, y cuáles conviene medir la próxima vez.",
        "Cada vaca medida trae su rodeo y días en leche, cuántas veces le pasó lo mismo, sus células y sus mastitis.",
    )),
    ("2.27", "2026-12-31", (
        "Nueva página «Chequeo de máquina», en Ordeño: se carga el archivo del VPR, LactIA lo procesa y queda guardado con las curvas de cada vaca, lo que hay que corregir y el archivo original.",
        "El histórico muestra cómo cambia cada medida de un chequeo al otro. Se puede corregir el RP de una medición, sacarla de los promedios y dejar una nota.",
        "En salas convencionales busca solo el ordeño de cada vaca en DelPro y agrega en qué unidad se midió, los kilos y el flujo.",
    )),
    ("2.26", "2026-12-31", (
        "Para el servidor: una prueba de solo lectura que busca en DelPro las vacas medidas con el VPR y dice en qué unidad se ordeñó cada una. Es el primer paso para cruzar los chequeos de la máquina con Unidades y Rutina. En las pantallas no cambia nada.",
    )),
    ("2.25", "2026-12-30", (
        "Configuración, «Tambos»: para agregar uno alcanza con elegir la carpeta de sus backups. El servidor arma su base, le da acceso de solo lectura y la deja actualizándose sola; el avance se ve ahí mismo. El panel del servidor tiene que estar abierto.",
        "Un tambo que ya se había agregado a mano se puede completar con su carpeta, sin borrarlo.",
        "Ya no se puede agregar un tambo con la misma base y el mismo rebaño de otro.",
    )),
    ("2.24", "2026-12-30", (
        "Entrega de Leche: cada gráfico tiene su selector de líneas, barras o puntos, y lo que elegís queda recordado en ese equipo para la próxima vez.",
        "También quedan recordados los selectores que ya había en Flujos de ordeño, Rodeos por día y Conversión histórica.",
    )),
    ("2.23", "2026-12-29", (
        "Entrega de Leche: todos los gráficos son de líneas, también los de litros. Los de grasa, proteína y bacterias unen los análisis aunque haya entregas sin analizar en el medio; cada punto es un dato medido.",
    )),
    ("2.22", "2026-12-28", (
        "Entrega de Leche: «Despachos de leche», para cargar por Excel o a mano lo que midió el tambo y lo que informó la usina. Antes de guardar se ve qué entra y qué tiene error, y repetir un archivo no duplica.",
        "Configuración: el caudalímetro puede ser «Planilla o carga manual» y la usina, «Planilla de control». Con eso el tambo tiene la comparación diaria, el balance de leche y la grasa y proteína en Alimentación.",
        "La comparación con el comprador también sirve con los despachos cargados en DelPro, no solo con el caudalímetro.",
    )),
    ("2.21", "2026-12-28", (
        "Ficha de la vaca: el mérito y la herencia cuentan todas las mastitis cargadas en DelPro, con cualquiera de sus nombres. Antes faltaban las tóxicas, las clínicas y las sépticas, y en La Martina todas. Las vacas que las tuvieron bajan de puntaje.",
        "La Martina: el mérito también cuenta sus metritis («MET») y sus rengueras («RENCA»).",
        "Tareas pendientes: en La Martina, «Mastitis para revisar» y «Vacas para secar» ya reconocen las mastitis cargadas.",
    )),
    ("2.20", "2026-12-28", (
        "Configuración: «Caudalímetro» y «Usina láctea» son dos sectores aparte. El caudalímetro ahora tiene su usuario y su contraseña para cada tambo; vacíos, sigue la cuenta del servidor.",
        "Cada sector tiene un botón para probar la cuenta antes de guardar: dice si conectó y cuántas cargas o entregas ve, o por qué no.",
        "Entregas de leche: un tambo sin caudalímetro ya no muestra las cargas de otro.",
    )),
    ("2.19", "2026-12-28", (
        "Configuración, «Cámaras»: cada cámara tiene un botón «Probar» que abre su grabación ahí mismo, sin pasar por «Rutina de ordeño».",
        "Cuando un video no abre, el mensaje dice qué revisar y ya no muestra la contraseña del grabador.",
    )),
    ("2.18", "2026-12-28", (
        "Configuración, pestaña «VPN»: permite llegar a equipos que están en otra red, como la grabadora de cámaras de un local. Arma el archivo para el MikroTik y prueba si los equipos responden.",
    )),
    ("2.17", "2026-12-28", (
        "Tareas pendientes, lista nueva «Mastitis para revisar»: vacas con conductividad alta y menos leche que la esperada en los últimos tres días completos. Se sale sola cuando DelPro tiene la mastitis cargada o cuando la vaca se normaliza. Es para mirarles la ubre: no es un diagnóstico ni reemplaza el despunte.",
        "Vacas para secar: ahora muestra la leche por día, el último ordeño, las células del último control y las mastitis cargadas en la lactancia, para decidir cuándo y cómo secar cada una.",
    )),
    ("2.16", "2026-12-28", (
        "Inicio: la parte de arriba también se personaliza. Con «Personalizar» se elige qué bloques se ven, en qué orden y con qué ancho, qué listas muestra «Para resolver» y cuántas vacas de cada una.",
        "Renguera para revisar: cuando todavía no llegaron pasadas de las cámaras lo dice así, y no como una falla de lectura.",
    )),
    ("2.15", "2026-12-28", (
        "Panel de despliegue: pestaña «Versiones» con cada actualización de este servidor, el día y la hora, y qué trajo. El estado de LactIA dice qué versión está corriendo.",
        "Al actualizar, el log dice de qué versión a cuál se pasó.",
    )),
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


def en_disco(raiz: str = RAIZ) -> tuple:
    """El VERSIONES del archivo de la carpeta, sin importarlo: el panel sigue abierto mientras la actualización lo cambia."""
    return _del_texto(_leer(os.path.join(raiz, "versiones.py")))


def _del_texto(codigo: str) -> tuple:
    try:
        for nodo in ast.parse(codigo).body:
            if isinstance(nodo, ast.Assign) and getattr(nodo.targets[0], "id", "") == "VERSIONES":
                return ast.literal_eval(nodo.value)
    except (SyntaxError, ValueError):
        pass
    return ()


COMMIT = commit_en_disco()  # el que está corriendo: se lee una vez, al arrancar


def fecha_legible(iso: str) -> str:
    f = dt.date.fromisoformat(iso)
    return f"{_DIAS[f.weekday()]} {f:%d/%m/%Y}"


def para_la_pantalla() -> dict:
    en_disco = commit_en_disco()
    return {"numero": VERSIONES[0][0], "fecha": fecha_legible(VERSIONES[0][1]), "commit": COMMIT,
            "falta_reiniciar": bool(COMMIT and en_disco and en_disco != COMMIT),
            "historial": [{"numero": n, "fecha": fecha_legible(f), "cambios": c} for n, f, c in VERSIONES]}


# -- El registro de este servidor: cuándo empezó a correr cada versión -------------------------------------------------------------
REGISTRO = "versiones_instaladas.json"      # estado propio de cada instalación, fuera de git


def registro(raiz: str = RAIZ) -> list[dict]:
    """Las actualizaciones, de la más vieja a la más nueva. Vacío si todavía no hay registro o no se puede leer."""
    try:
        with open(os.path.join(raiz, REGISTRO), encoding="utf-8") as f:
            filas = json.load(f)
        return [x for x in filas if isinstance(x, dict) and x.get("version") and x.get("momento")]
    except (OSError, ValueError, TypeError):
        return []


def _del_historial_de_git(raiz: str) -> list[dict]:
    """Las actualizaciones anteriores al registro, según los movimientos que git anotó en esta carpeta. La hora es la de la bajada
    de los archivos, no la del reinicio."""
    filas = []
    for linea in reversed(_leer(os.path.join(raiz, ".git", "logs", "HEAD")).splitlines()):
        datos = linea.split("\t")[0].split()
        commit, segundos = datos[1], int(datos[-2])
        r = subprocess.run(["git", "show", f"{commit}:versiones.py"], cwd=raiz, capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        historial = _del_texto(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else ()
        if not historial:
            break                           # de antes de que hubiera números de versión
        fila = {"momento": dt.datetime.fromtimestamp(segundos).isoformat(timespec="seconds"),
                "version": historial[0][0], "commit": commit[:7], "origen": "git"}
        if filas and filas[-1]["version"] == fila["version"]:
            filas[-1] = fila                # varios movimientos con la misma versión: vale el primero
        else:
            filas.append(fila)
    return filas[::-1]


def registrar_arranque(raiz: str = RAIZ, ahora: dt.datetime | None = None) -> bool:
    """Lo llama `servidor.py` al arrancar: si la versión o el commit no son los del último arranque, lo anota. Así queda registrada
    la que de verdad corre, se haya actualizado con `actualizar.bat`, con el panel o a mano."""
    version, ruta = VERSIONES[0][0], os.path.join(raiz, REGISTRO)
    filas = registro(raiz)
    if filas and (filas[-1]["version"], filas[-1].get("commit")) == (version, COMMIT):
        return False
    if os.path.exists(ruta) and not filas:
        os.replace(ruta, ruta + ".ilegible")
    if not filas:
        try:
            filas = _del_historial_de_git(raiz)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            filas = []
        if filas and filas[-1]["version"] == version:
            filas.pop()
    filas.append({"momento": (ahora or dt.datetime.now()).isoformat(timespec="seconds"), "version": version, "commit": COMMIT,
                  "origen": "arranque"})
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(filas, f, ensure_ascii=False, indent=1)
    os.replace(ruta + ".tmp", ruta)
    return True


def ultima_que_corrio(raiz: str = RAIZ) -> dict:
    """La del último arranque; si este servidor todavía no tiene registro, la anterior según git."""
    filas = registro(raiz)
    if filas:
        return filas[-1]
    try:
        return (_del_historial_de_git(raiz)[:-1] or [{}])[-1]
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return {}


def novedades(version: str, anterior: str | None, raiz: str = RAIZ) -> list[tuple]:
    """Las entradas de VERSIONES que entraron al pasar de `anterior` a `version` (puede saltear varias)."""
    entradas = en_disco(raiz)
    numeros = [n for n, _, _ in entradas]
    if version not in numeros:
        return []
    desde = numeros.index(version)
    hasta = numeros.index(anterior) if anterior in numeros else desde + 1
    return list(entradas[desde:max(hasta, desde + 1)])


def texto_del_cambio(antes: str, commit_antes: str, ahora: str, commit_ahora: str) -> str:
    """La línea del log de actualización."""
    if not ahora:
        return ""
    if (antes, commit_antes) == (ahora, commit_ahora):
        return f"Versión {ahora} ({commit_ahora}): ya era la última, no había nada nuevo."
    return f"Versión: {antes or 'sin número'} ({commit_antes or '?'}) -> {ahora} ({commit_ahora or '?'})"


if __name__ == "__main__":                  # lo corre actualizar.bat después de bajar los archivos
    sys.stdout.reconfigure(errors="replace")
    ultima = ultima_que_corrio()
    print(texto_del_cambio(ultima.get("version", ""), ultima.get("commit", ""), VERSIONES[0][0], COMMIT))
