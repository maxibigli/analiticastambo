# -*- coding: utf-8 -*-
"""Lo chico que usan varios módulos: archivos de configuración, números, percentiles y fotos."""
import datetime
import json
import os


def leer_json(ruta: str) -> dict:
    """El archivo, o vacío si no está o no se entiende."""
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def leer_json_o_fallar(ruta: str, error: type) -> dict:
    """El archivo entero ({tambo: lo guardado}). Sin archivo, vacío; ilegible, `error`: así no se lo pisa al guardar."""
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            crudo = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise error(f"No se pudo leer {os.path.basename(ruta)} ({type(exc).__name__}).") from None
    if not isinstance(crudo, dict):
        raise error(f"{os.path.basename(ruta)} no tiene la forma esperada.")
    return crudo


def escribir_json(ruta: str, todo: dict) -> None:
    """Guarda dejando el anterior al lado (`x.anterior.json`), y reemplaza de una vez."""
    if os.path.exists(ruta):
        base, ext = os.path.splitext(ruta)
        with open(ruta, "rb") as origen, open(f"{base}.anterior{ext}", "wb") as copia:
            copia.write(origen.read())
    temporal = ruta + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(todo, f, ensure_ascii=False, indent=1)
    os.replace(temporal, ruta)


def numero_de_pantalla(valor, tope, rotulo: str) -> float:
    """Un número que llegó de la pantalla (vacío = 0), o ValueError con el motivo listo para mostrar."""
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


def numero_argentino(txt):
    """'20.374' o '8,19' -> float. Vacío o ilegible -> None."""
    if txt is None:
        return None
    txt = txt.strip().replace(".", "").replace(",", ".")
    if not txt:
        return None
    try:
        return float(txt)
    except ValueError:
        return None


def percentil(valor, ordenados: list) -> float:
    """Posición de `valor` en `ordenados` (ascendente), 0-100. Con menos de dos puntos de comparación devuelve 50: decir
    «es la mejor» con uno solo es inventar."""
    n = len(ordenados)
    if n <= 1:
        return 50.0
    menores = sum(1 for v in ordenados if v < valor)
    iguales = sum(1 for v in ordenados if v == valor)
    # Percentil medio del empate, para que dos idénticos den lo mismo.
    return 100.0 * (menores + (iguales - 1) / 2.0) / (n - 1)


def extension_de_foto(nombre: str, tipo: str, datos: bytes, tipos: dict, maximo: int) -> str:
    """La extensión a usar, o ValueError. El archivo no se guarda con el nombre que mandó el cliente: no hay forma de
    escribir fuera de la carpeta de fotos."""
    if not datos:
        raise ValueError(f"La foto {nombre} llegó vacía")
    if len(datos) > maximo:
        raise ValueError(f"La foto {nombre} pesa {len(datos) // 1024} KB, el máximo son "
                         f"{maximo // 1024} KB")
    ext = tipos.get((tipo or "").split(";")[0].strip().lower())
    if not ext:
        raise ValueError(f"La foto {nombre} no es una imagen soportada ({tipo})")
    return ext


def guardar_foto(carpeta: str, nombre_con_ext: str, datos: bytes) -> str:
    """Guarda la foto EN DISCO y devuelve su ruta relativa. Al disco y no adentro de SQLite: los blobs hacen crecer la base y
    el backup se vuelve impracticable. Se reparte por año/mes para que ninguna carpeta junte miles de archivos."""
    hoy = datetime.date.today()
    sub = os.path.join(f"{hoy.year:04d}", f"{hoy.month:02d}")
    os.makedirs(os.path.join(carpeta, sub), exist_ok=True)
    ruta_rel = os.path.join(sub, nombre_con_ext).replace("\\", "/")
    with open(os.path.join(carpeta, ruta_rel), "wb") as f:
        f.write(datos)
    return ruta_rel


# --- Cómo se llama cada enfermedad en DelPro -----------------------------------------------------------------------------------------
# El nombre del diagnóstico lo escribe cada tambo, o lo trae el DelPro nuevo: «Mastitis 1/4 P.D.», «Mastitis Tóx. Aguda», «Clinical
# mastitis», «Septic mastitis», «MAST» (La Martina). Mérito, Herencia y Tareas usan ESTA lista: con una cada uno, a cada cual le faltaban
# otros. «Alta Mastitis» es el fin del tratamiento, no un caso.
MASTITIS_LIKE = ["%mastitis%", "mast"]
MASTITIS_NO_LIKE = ["alta%"]
# «MET» es la metritis de La Martina (confirmado por el tambo el 28/12/2026). Exacto, sin comodín: otros nombres empiezan igual.
METRITIS_LIKE = ["metritis%", "met"]


def sql_diagnostico(patrones: list) -> str:
    """Condición de SQL: el nombre del diagnóstico (alias `tn` y `dg`) coincide con alguno, sin mirar mayúsculas ni acentos."""
    diag = "COALESCE(tn.ItemValue, dg.Description, '') COLLATE Latin1_General_CI_AI"
    return "(" + " OR ".join(f"{diag} LIKE '{p}'" for p in patrones) + ")"
