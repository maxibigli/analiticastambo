"""Compilador y ejecutor de informes personalizables.

Una DEFINICIÓN (un dict, que viene como JSON de la pantalla) se valida contra el catálogo y se traduce a consultas SELECT.
Nunca entra SQL escrito por el usuario: los campos salen de una lista cerrada (`informes_catalogo`), los valores de las
condiciones se validan por tipo y se escriben como literales seguros, y las fórmulas de los campos calculados pasan por un
analizador propio (`informes_formula`). Como `db.run_query` no admite parámetros, esa validación es lo único que separa un valor
de la consulta, y por eso es estricta y está probada.

Definición:

    {"columnas":   [{"campo": "Number", "resumen": "count"}, {"campo": "SevenDayAverage", "resumen": "avg"}, {"campo": "calc_1"}],
     "calculados": [{"id": "calc_1", "etiqueta": "Sólidos (kg/día)", "formula": "[SevenDayAverage] * 0,08",
                     "decimales": 2, "unidad": "kg"}],           # cuentas por animal con los campos del catálogo
     "agrupar_por": ["AnimalGroupName", "CurrentLactationNumber"],  # hasta dos niveles; solo campos agrupables
     "detalle":    true,                                         # false = solo grupos y totales, sin la lista de animales
     "condiciones": [{"campo": "AnimalGroupNumber", "op": "=", "valor": 2},            # se cumplen todas («y»)
                     {"o": [[{"campo": "CurrentDIM", "op": "<=", "valor": 30}],         # un grupo «o»: se cumple si se cumple alguna de sus alternativas,
                            [{"campo": "IsPregnant", "op": "es", "valor": "Sí"},        # y cada alternativa es una lista de condiciones que se cumplen todas
                             {"campo": "CurrentLactationNumber", "op": ">=", "valor": 3}]]}],
                                                                 # operadores: ver `OPERADORES`; «en» y «no_en» llevan una lista, «sin_dato» y «con_dato», ningún valor
     "orden":      {"campo": "Number", "dir": 1},                # 1 ascendente, -1 descendente; opcional
     "incluir_descartados": false,                              # como el tilde de DelPro
     "limite": 2000}                                            # filas de detalle; opcional, hasta LIMITE_MAX

Se arman hasta DOS consultas: el DETALLE (un renglón por animal, con tope) y el RESUMEN (grupos y totales, con ROLLUP). Los
resúmenes siempre salen del resumen y no del detalle: así el total cuenta a TODOS los animales del filtro aunque la lista se
corte en el tope, y un promedio es el promedio de los animales y no un promedio de promedios.
"""
import datetime
import math
import re
import time

import informes_catalogo as cat
import informes_formula
import informes_reglas

# Los tipos de campo calculado: una cuenta entre campos (`informes_formula`; sin «tipo» es esto), las reglas «si… entonces…» de una columna del tambo (`informes_reglas`) y el promedio de la leche de cada animal
# entre dos fechas (el `AvgDailyYieldDates` de DelPro).
TIPOS_CALCULADO = ("cuenta", "reglas", "promedio_leche")
PROMEDIO_DIAS_MAX = 1100     # unos 3 años: más es leer la historia entera por cada informe

LIMITE_DEFECTO = 2000
LIMITE_MAX = 5000            # el mismo tope que `db.MAX_ROWS`
COLUMNAS_MAX = 60            # el informe de DelPro más ancho de la base tiene 49
CONDICIONES_MAX = 10         # alcanza para traer el filtro de un informe de DelPro (cada «entre» son dos condiciones); un grupo «o» cuenta como una
ALTERNATIVAS_MAX = 12        # alternativas de un grupo «o» (los filtros de DelPro de animales llegan a 8)
HOJAS_MAX = 60               # comparaciones en total, contando las de adentro de los grupos «o»: más es una consulta que ya no se puede leer
LISTA_MAX = 20               # valores de una condición «es uno de»
CALCULADOS_MAX = 10
AGRUPAR_MAX = 2
GRUPOS_MAX = 2000            # filas que se leen de la consulta de resumen
TEXTO_MAX = 60
ETIQUETA_MAX = 40
CIFRAS_MAX = 40              # cifras de un número escrito como texto: más no es un valor de un campo del tambo, es un error (o un intento de desbordar el cálculo)

_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,60}$")
_ID_CALCULADO = re.compile(r"^calc_[A-Za-z0-9_]{1,24}$")
_UNIDAD = re.compile(r"^[A-Za-z0-9%/·. ºª-]{0,12}$")
_NUMERO = re.compile(rf"^-?[0-9]{{1,{CIFRAS_MAX}}}(\.[0-9]{{1,{CIFRAS_MAX}}})?\Z")      # solo cifras ASCII: un «٢٠٢٦» no es un número de la consulta
_FECHA = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
# Una fecha relativa a «Calcular al»: «dia+N» (ese día más N días) o «semana+N» (el lunes de su semana más N semanas; la semana va de lunes a domingo). Se calcula en cada corrida, así un informe guardado o
# programado no envejece.
_RELATIVA = re.compile(r"^(dia|semana)([+-][0-9]{1,3})\Z")
OPERADORES = {
    "num": ("=", "<>", "<", "<=", ">", ">=", "en", "no_en", "sin_dato", "con_dato"),
    "fecha": ("=", "<", "<=", ">", ">=", "sin_dato", "con_dato"),
    "txt": ("es", "contiene", "en", "no_en", "sin_dato", "con_dato"),
}
# «en» (es uno de) y «no_en» (no es ninguno de) llevan una LISTA de valores: cada uno se valida como si fuera el valor de un «=» o un «es». Como todo operador de SQL, «no_en» deja afuera
# a los animales sin dato.
OPERADOR_LISTA = "en"
OPERADORES_LISTA = ("en", "no_en")
# «sin_dato» y «con_dato» no llevan valor: preguntan si el campo está vacío.
OPERADORES_SIN_VALOR = ("sin_dato", "con_dato")
NOMBRE_OPERADOR = {"en": "es uno de", "no_en": "no es ninguno de", "sin_dato": "sin dato", "con_dato": "con dato"}
# Resúmenes que admite una columna según su tipo (los de DelPro: suma, promedio, mínimo, máximo, conteo). Un «sí/no» además admite la suma: ver `resumenes_de`.
RESUMENES = {"num": ("sum", "avg", "min", "max", "count"), "fecha": ("min", "max", "count"), "txt": ("count",)}
NOMBRE_RESUMEN = {"sum": "Suma", "avg": "Promedio", "min": "Mínimo", "max": "Máximo", "count": "Conteo"}
NOMBRE_SUMA_SI_NO = "Cantidad de «Sí»"
_AUTO = object()


def es_si_no(campo) -> bool:
    """Un «sí/no» (`En ordeño`, `Preñada`…): de texto con la lista cerrada («No», «Sí»)."""
    return campo.tipo == "txt" and tuple(campo.valores) == cat.SI_NO


def resumenes_de(campo) -> tuple:
    """Los resúmenes que admite un campo. DelPro guarda un sí/no como verdadero o falso y su «suma» es cuántos animales dicen «Sí» (el conteo cuenta a todos)."""
    return ("sum", "count") if es_si_no(campo) else RESUMENES[campo.tipo]


def nombre_resumen(columna: dict, kind: str, en_medio: bool = False) -> str:
    """Cómo se llama el resumen de una columna del resultado (`columna` es su ficha, con `si_no` si es un sí/no). `en_medio`: dentro de una frase, con la primera letra en minúscula."""
    nombre = NOMBRE_SUMA_SI_NO if kind == "sum" and columna.get("si_no") else NOMBRE_RESUMEN[kind]
    return nombre[0].lower() + nombre[1:] if en_medio else nombre


class InformeError(ValueError):
    """La definición no es válida (campo desconocido, valor imposible, etc.). El mensaje se le muestra al usuario."""


def _como_lista(x, nombre, maximo):
    if not isinstance(x, list):
        raise InformeError(f"«{nombre}» tiene que ser una lista.")
    if len(x) > maximo:
        raise InformeError(f"«{nombre}»: como mucho {maximo}.")
    return x


def _campo(campos, id_):
    if not isinstance(id_, str) or not _ID.match(id_) or id_ not in campos:
        raise InformeError(f"El campo «{str(id_)[:40]}» no existe en el catálogo.")
    return campos[id_]


def _bloques_de(f) -> list:
    return ([f.bloque] if f.bloque else []) + list(f.bloques)


def _literal_lista(campo, valor, op=OPERADOR_LISTA) -> str:
    """`(1, 2, 3)` o `(N'a', N'b')`: la lista de una condición «es uno de» o «no es ninguno de». Se pide una lista de 1 a `LISTA_MAX` valores, y cada uno
    pasa por `_literal` (el mismo control que un valor suelto); los repetidos se sacan y el orden se conserva."""
    if op not in OPERADORES.get(campo.tipo, ()):
        raise InformeError(f"El operador «{op}» no se puede usar con «{campo.etiqueta}».")
    if not isinstance(valor, (list, tuple)) or not valor:
        raise InformeError(f"«{campo.etiqueta}»: «{NOMBRE_OPERADOR[op]}» necesita una lista con al menos un valor.")
    if len(valor) > LISTA_MAX:
        raise InformeError(f"«{campo.etiqueta}»: «{NOMBRE_OPERADOR[op]}» admite hasta {LISTA_MAX} valores.")
    op_suelto = "=" if campo.tipo == "num" else "es"
    lits = []
    for v in valor:
        lit = _literal(campo, op_suelto, v)
        if lit not in lits:
            lits.append(lit)
    return "(" + ", ".join(lits) + ")"


def _literal(campo, op, valor):
    t = campo.tipo
    if op not in OPERADORES.get(t, ()):
        raise InformeError(f"El operador «{op}» no se puede usar con «{campo.etiqueta}».")
    if op in OPERADORES_LISTA:
        raise InformeError(f"«{campo.etiqueta}»: «{NOMBRE_OPERADOR[op]}» necesita una lista de valores.")
    if op in OPERADORES_SIN_VALOR:
        raise InformeError(f"«{campo.etiqueta}»: «{NOMBRE_OPERADOR[op]}» no lleva valor.")
    if t == "num":
        if isinstance(valor, bool):
            raise InformeError(f"El valor de «{campo.etiqueta}» tiene que ser un número.")
        if isinstance(valor, (int, float)):
            try:
                x = float(valor)                                                    # un entero de más de 308 cifras no cabe: OverflowError
            except OverflowError:
                raise InformeError(f"El valor de «{campo.etiqueta}» es un número demasiado grande.") from None
        elif isinstance(valor, str) and _NUMERO.match(valor.strip().replace(",", ".")):
            x = float(valor.strip().replace(",", "."))
        else:
            raise InformeError(f"El valor de «{campo.etiqueta}» tiene que ser un número (hasta {CIFRAS_MAX} cifras).")
        if not math.isfinite(x):                                                    # inf y nan no son números de una consulta
            raise InformeError(f"El valor de «{campo.etiqueta}» no es un número válido.")
        return format(x, ".10g")
    if t == "fecha":
        if es_relativa(valor):
            return _sql_relativa(valor)                                                 # lleva «@HOY»: `_comparacion` lo reemplaza
        if not isinstance(valor, str) or not _FECHA.match(valor):
            raise InformeError(f"El valor de «{campo.etiqueta}» tiene que ser una fecha AAAA-MM-DD.")
        try:
            datetime.date.fromisoformat(valor)
        except ValueError:
            raise InformeError(f"«{valor}» no es una fecha válida.") from None
        return f"CONVERT(date, '{valor}', 23)"
    # texto
    if not isinstance(valor, str):
        raise InformeError(f"El valor de «{campo.etiqueta}» tiene que ser un texto.")
    if len(valor) > TEXTO_MAX:
        raise InformeError(f"El texto es demasiado largo (hasta {TEXTO_MAX} letras).")
    if any(ord(c) < 32 for c in valor) or ";" in valor or "--" in valor or "/*" in valor or "*/" in valor:
        raise InformeError("El texto tiene caracteres que no se pueden usar (; -- /* */ o saltos de línea).")
    lit = valor.replace("'", "''")
    if op == "contiene":
        lit = lit.replace("[", "[[]").replace("%", "[%]").replace("_", "[_]")
        return f"N'%{lit}%'"
    return f"N'{lit}'"


def es_relativa(valor) -> bool:
    return isinstance(valor, str) and bool(_RELATIVA.match(valor))


def _sql_relativa(valor: str) -> str:
    """El SQL de una fecha relativa, con «@HOY». El 1/1/1900 fue lunes: los días desde entonces, módulo 7, son los que pasaron desde el lunes (sin depender de `SET DATEFIRST`)."""
    clase, n = _RELATIVA.match(valor).groups()
    if clase == "dia":
        return f"DATEADD(day, {int(n)}, @HOY)"
    return f"DATEADD(day, {7 * int(n)} - DATEDIFF(day, '19000101', @HOY) % 7, @HOY)"


def fecha_relativa(valor: str, hoy: datetime.date) -> datetime.date:
    """La fecha que resulta de «dia+N» o «semana+N» con ese «Calcular al»."""
    clase, n = _RELATIVA.match(valor).groups()
    if clase == "dia":
        return hoy + datetime.timedelta(days=int(n))
    return hoy + datetime.timedelta(days=7 * int(n) - hoy.weekday())


def relacion_con_calcular_al(valor: str) -> str:
    """En palabras y sin días relativos («hoy», «ayer»): «el día de «Calcular al»», «3 días antes de «Calcular al»», «el lunes de la semana de «Calcular al», 1 semana antes»."""
    clase, n = _RELATIVA.match(valor).groups()
    n = int(n)
    cuando = "antes" if n < 0 else "después"
    if clase == "dia":
        return "el día de «Calcular al»" if n == 0 else f"{abs(n)} día{'' if abs(n) == 1 else 's'} {cuando} de «Calcular al»"
    base = "el lunes de la semana de «Calcular al»"
    return base if n == 0 else f"{base}, {abs(n)} semana{'' if abs(n) == 1 else 's'} {cuando}"


def _fecha_ref(hoy) -> str:
    """El «hoy» de los datos. None = el reloj de la PC; si no, una fecha AAAA-MM-DD."""
    if hoy is None:
        return "CAST(GETDATE() AS date)"
    if not isinstance(hoy, str) or not _FECHA.match(hoy):
        raise InformeError("La fecha de referencia tiene que ser AAAA-MM-DD.")
    try:
        datetime.date.fromisoformat(hoy)
    except ValueError:
        raise InformeError(f"«{hoy}» no es una fecha válida.") from None
    return f"CONVERT(date, '{hoy}', 23)"


def _de_reglas(id_, et, cd, campos):
    """Un campo calculado de reglas «si… entonces…»: un texto (se agrupa, se ordena, se cuenta y se filtra como cualquier campo de texto)."""
    try:
        sql, usados, resultados = informes_reglas.traducir(cd.get("formula"), campos)
    except informes_reglas.ReglasError as e:
        raise InformeError(f"Campo calculado «{et}»: {e}") from None
    si_no = bool(resultados) and set(resultados) <= set(cat.SI_NO)
    return cat.Campo(id_, et, "Calculados", "txt", sql, verificado=all(campos[u].verificado for u in usados), nota="reglas", agrupable=True,
                     bloques=_bloques_juntos(campos, usados), valores=cat.SI_NO if si_no else ())


def _bloques_juntos(campos, usados) -> tuple:
    bloques = []
    for u in usados:
        for b in _bloques_de(campos[u]):
            if b not in bloques:
                bloques.append(b)
    return tuple(bloques)


def _dia_de_calculado(valor, et) -> datetime.date:
    if isinstance(valor, str) and _FECHA.match(valor):
        try:
            return datetime.date.fromisoformat(valor)
        except ValueError:
            pass
    raise InformeError(f"«{et}»: «desde» y «hasta» tienen que ser una fecha AAAA-MM-DD.")


def _promedio_leche(id_, et, cd) -> tuple:
    """El promedio de la leche diaria de cada animal entre dos fechas (inclusive): (Campo, el bloque que lo lee). Como el `AvgDailyYieldDates` de DelPro: los días con leche (`TotalYield > 0`),
    sin pedir que el dato esté marcado como válido. Cada campo tiene su propio bloque (sus fechas)."""
    desde, hasta = _dia_de_calculado(cd.get("desde"), et), _dia_de_calculado(cd.get("hasta"), et)
    if desde > hasta:
        raise InformeError(f"«{et}»: la fecha «desde» no puede ser posterior a «hasta».")
    if (hasta - desde).days + 1 > PROMEDIO_DIAS_MAX:
        raise InformeError(f"«{et}»: el período no puede pasar de 3 años.")
    dec = cd.get("decimales", 1)
    if isinstance(dec, bool) or not isinstance(dec, int) or not 0 <= dec <= 6:
        raise InformeError(f"Los decimales de «{et}» tienen que ser un número entre 0 y 6.")
    alias = f"{id_}_l"                       # `id_` ya pasó `_ID_CALCULADO`: solo letras, números y «_»
    bloque = cat.Bloque(f"{id_}_leche", f"LEFT JOIN (SELECT d.BasicAnimal AS animal, AVG(d.TotalYield) AS prom FROM AnimalDaily d WHERE d.GCRecord IS NULL "
                                        f"AND d.Date >= CONVERT(date, '{desde.isoformat()}', 23) AND d.Date < DATEADD(day, 1, CONVERT(date, '{hasta.isoformat()}', 23)) AND d.TotalYield > 0 "
                                        f"GROUP BY d.BasicAnimal) {alias} ON {alias}.animal = b.OID")
    campo = cat.Campo(id_, et, "Calculados", "num", f"{alias}.prom", bloque=bloque.id, unidad="kg", decimales=dec, verificado=False, nota="promedio de leche entre fechas")
    return campo, bloque


def _calculados(defn, campos) -> tuple:
    """Los campos calculados del informe como `Campo`, con su SQL ya armado, y los bloques propios que necesitan: ({id: Campo}, {id de bloque: Bloque}).

    Una cuenta solo puede nombrar campos NUMÉRICOS DEL CATÁLOGO y unas reglas, campos del catálogo: ni uno ni otro otro campo calculado (no hay ciclos que resolver)."""
    out: dict = {}
    bloques_propios: dict = {}
    for cd in _como_lista(defn.get("calculados", []), "calculados", CALCULADOS_MAX):
        if not isinstance(cd, dict):
            raise InformeError("Cada campo calculado necesita su identificador, nombre y fórmula.")
        id_ = cd.get("id")
        if not isinstance(id_, str) or not _ID_CALCULADO.match(id_) or id_ in campos or id_ in out:
            raise InformeError(f"El identificador «{str(id_)[:30]}» de un campo calculado no es válido o está repetido.")
        et = cd.get("etiqueta")
        if not isinstance(et, str) or not et.strip() or len(et.strip()) > ETIQUETA_MAX or any(ord(c) < 32 for c in et):
            raise InformeError(f"El nombre de un campo calculado tiene que tener entre 1 y {ETIQUETA_MAX} letras.")
        et = re.sub(r"\s+", " ", et).strip()
        tipo = cd.get("tipo", "cuenta")
        if tipo not in TIPOS_CALCULADO:
            raise InformeError(f"El tipo del campo calculado «{et}» no existe.")
        if tipo == "reglas":
            out[id_] = _de_reglas(id_, et, cd, campos)
            continue
        if tipo == "promedio_leche":
            out[id_], bloque = _promedio_leche(id_, et, cd)
            bloques_propios[bloque.id] = bloque
            continue
        dec = cd.get("decimales", 2)
        if isinstance(dec, bool) or not isinstance(dec, int) or not 0 <= dec <= 6:
            raise InformeError(f"Los decimales de «{et}» tienen que ser un número entre 0 y 6.")
        unidad = cd.get("unidad", "")
        if not isinstance(unidad, str) or not _UNIDAD.match(unidad):
            raise InformeError(f"La unidad de «{et}» no es válida (hasta 12 letras, números o % / · . -).")
        try:
            sql, usados = informes_formula.traducir(cd.get("formula"), campos)
        except informes_formula.FormulaError as e:
            raise InformeError(f"Campo calculado «{et}»: {e}") from None
        out[id_] = cat.Campo(id_, et, "Calculados", "num", sql, unidad=unidad, decimales=dec,
                             verificado=all(campos[u].verificado for u in usados), nota="calculado", bloques=_bloques_juntos(campos, usados))
    return out, bloques_propios


def _sql_resumen(f, kind, H) -> str:
    """La agregación SQL de un resumen. Los números se pasan a float: `AVG` de enteros devuelve un entero (el promedio de las
    lactancias 1 y 2 daría 1) y `SUM` de enteros se desborda con sumas grandes."""
    e = H(f.expr)
    if kind == "count":
        return f"COUNT({e})"
    if kind == "sum" and es_si_no(f):
        return f"SUM(CASE WHEN ({e}) = 'Sí' THEN 1 ELSE 0 END)"
    if f.tipo == "fecha":
        return f"{kind.upper()}({e})"
    return f"{kind.upper()}(CAST(({e}) AS float))"


def _contexto(defn, campos, bloques, hoy) -> tuple:
    """Lo que necesitan todas las consultas de un informe: (reemplazo de `@HOY`, bloques, campos del catálogo, catálogo + calculados).

    `@HOY` se reemplaza SOLO en el texto del catálogo, nunca dentro de un valor puesto por el usuario."""
    ref = _fecha_ref(hoy)
    H = lambda s: s.replace("@HOY", ref)
    base = cat.CATALOGO if campos is None else campos
    todos = dict(cat.BLOQUES_NUCLEO)
    todos.update(cat.BLOQUES if bloques is None else bloques)
    if not isinstance(defn, dict):
        raise InformeError("La definición del informe no es válida.")
    calculados, bloques_propios = _calculados(defn, base)
    todos.update(bloques_propios)
    todos_los_campos = dict(base)
    todos_los_campos.update(calculados)
    return H, todos, base, todos_los_campos


def hojas_de_condiciones(defn) -> list:
    """Las comparaciones de las condiciones, también las de adentro de los grupos «o» (para saber qué campos y valores usa un informe). No valida: lo que no es una comparación se saltea."""
    out = []
    for cd in (defn.get("condiciones") if isinstance(defn, dict) else None) or []:
        if not isinstance(cd, dict):
            continue
        if "o" not in cd:
            out.append(cd)
            continue
        alternativas = cd["o"] if isinstance(cd["o"], list) else []
        out += [h for a in alternativas if isinstance(a, list) for h in a if isinstance(h, dict) and "o" not in h]
    return out


def _comparacion(cd, campos, H) -> tuple:
    """Una comparación («campo, operador, valor») como (condición SQL, bloques de datos que necesita)."""
    if not isinstance(cd, dict):
        raise InformeError("Cada condición tiene que indicar campo, operador y valor.")
    if "o" in cd:
        raise InformeError("Un grupo «o» no puede llevar otro grupo adentro.")
    f = _campo(campos, cd.get("campo"))
    op = cd.get("op")
    if op in OPERADORES_SIN_VALOR and op in OPERADORES.get(f.tipo, ()):
        if cd.get("valor") not in (None, ""):
            raise InformeError(f"«{f.etiqueta}»: «{NOMBRE_OPERADOR[op]}» no lleva valor.")
        return f"({H(f.expr)}) IS {'NULL' if op == 'sin_dato' else 'NOT NULL'}", _bloques_de(f)
    if op in OPERADORES_LISTA:
        return f"{H(f.expr)} {'IN' if op == OPERADOR_LISTA else 'NOT IN'} {_literal_lista(f, cd.get('valor'), op)}", _bloques_de(f)
    lit = _literal(f, op, cd.get("valor"))
    if f.tipo == "txt":
        return f"{H(f.expr)} {'LIKE' if op == 'contiene' else '='} {lit}", _bloques_de(f)
    if f.tipo == "fecha":
        if es_relativa(cd.get("valor")):
            lit = H(lit)                                                                # solo el SQL que arma el motor para una fecha relativa lleva «@HOY»
        # Se compara el DÍA: un campo de fecha puede traer hora (el último parto es `MAX(DateAndTime)`), y contra `CONVERT(date, ...)` un datetime se mide contra las 00:00 de ese
        # día: «=» solo calzaba con la medianoche exacta y «<=» dejaba afuera los partos de ese mismo día. Solo se toca la condición, no lo que se muestra ni se ordena.
        return f"CAST({H(f.expr)} AS date) {op} {lit}", _bloques_de(f)
    return f"{H(f.expr)} {op} {lit}", _bloques_de(f)


def _grupo_o(cd, campos, H) -> tuple:
    """Un grupo «o» como (condición SQL entre paréntesis, bloques, cuántas comparaciones lleva): se cumple si se cumple alguna alternativa, y cada alternativa pide todas las suyas."""
    if set(cd) != {"o"}:
        raise InformeError("Un grupo «o» solo lleva sus alternativas.")
    alternativas = _como_lista(cd["o"], "alternativas del grupo «o»", ALTERNATIVAS_MAX)
    if not alternativas:
        raise InformeError("Un grupo «o» necesita al menos una alternativa.")
    partes, bloques, hojas = [], [], 0
    for alt in alternativas:
        if not isinstance(alt, list) or not alt:
            raise InformeError("Cada alternativa de un grupo «o» es una lista con al menos una condición.")
        sqls = []
        for h in alt:
            sql, bl = _comparacion(h, campos, H)
            sqls.append(sql)
            bloques += bl
        partes.append("(" + " AND ".join(sqls) + ")")
        hojas += len(alt)
    return "(" + " OR ".join(partes) + ")", bloques, hojas


def _donde(defn, campos, H, herd) -> tuple:
    """La POBLACIÓN del informe, o sea qué animales entran: (cláusulas del WHERE, bloques que sus condiciones necesitan).

    Las mismas reglas para la lista, los resúmenes y el gráfico: no puede haber dos criterios de «los animales de este informe»."""
    where = ["b.GCRecord IS NULL", "b.Number > 0"]
    bloques_cond, hojas = [], 0
    for cd in _como_lista(defn.get("condiciones", []), "condiciones", CONDICIONES_MAX):
        if isinstance(cd, dict) and "o" in cd:
            sql, bl, n = _grupo_o(cd, campos, H)
        else:
            (sql, bl), n = _comparacion(cd, campos, H), 1
        hojas += n
        if hojas > HOJAS_MAX:
            raise InformeError(f"Un informe admite hasta {HOJAS_MAX} condiciones en total, contando las de adentro de los grupos «o».")
        where.append(sql)
        bloques_cond += bl
    import rebano
    incluir = defn.get("incluir_descartados", False)
    if not isinstance(incluir, bool):
        raise InformeError("«incluir_descartados» tiene que ser verdadero o falso.")
    h = None if herd is _AUTO else herd
    if incluir:
        # Los de hoy MÁS los que ya se fueron DE ESTE tambo: `filtro_del_animal` toma el rodeo de hoy y, a quien ya no tiene, el de su último registro diario (un conjunto `b.OID IN (...)`,
        # no una condición por fila). Hasta el 27/11/2026 se unía `filtro_historico` («alguna vez tuvo un registro en el rebaño»), que sumaba animales vivos que hoy están en otros rebaños.
        where.append(rebano.filtro_del_animal("b.OID", h))
    else:
        where.append(rebano.filtro("b", h))
    return where, bloques_cond


def _unir(todos, H, ids_bloques) -> str:
    """Los LEFT JOIN de esos bloques (y de los que ellos requieren), en orden y sin repetir."""
    joins = []

    def uno(id_b, pila=()):
        if not id_b or any(id_b == j for j, _ in joins):
            return
        if id_b not in todos or id_b in pila:
            raise InformeError(f"Falta el bloque de datos «{id_b}» en el catálogo.")
        for req in todos[id_b].requiere:
            uno(req, pila + (id_b,))
        joins.append((id_b, H(todos[id_b].join)))
    for id_b in ids_bloques:
        uno(id_b)
    return "".join(j + "\n" for _, j in joins)


def poblacion_sql(defn, campos=None, bloques=None, herd=_AUTO, hoy=None) -> str:
    """`SELECT b.OID ...`: los animales que cumplen las condiciones del informe, para usar como subconsulta (`... IN (...)`).

    Solo mira las condiciones, los descartados y el rebaño; ignora columnas, orden, límite y agrupación. Lo usa el gráfico para
    seguir, día por día, a los animales del informe."""
    H, todos, _, campos = _contexto(defn, campos, bloques, hoy)
    where, bloques_cond = _donde(defn, campos, H, herd)
    return "SELECT b.OID\nFROM BasicAnimal b\n" + _unir(todos, H, bloques_cond) + "WHERE " + "\n  AND ".join(where)


def compilar(defn, campos=None, bloques=None, herd=_AUTO, hoy=None) -> dict:
    """Valida `defn` y arma las consultas.

    Devuelve {"sql": detalle o None, "sql_resumen": resumen o None, "columnas": [meta de cada columna], "agrupar": [meta de cada
    nivel de agrupación], "resumenes": [{"alias": "s0", "columna": "c3", "resumen": "avg"}], "limite": n}.

    `hoy`: el «hoy» de los datos. Las expresiones del catálogo usan la marca `@HOY` para los días en ordeño y los promedios
    de los últimos días; se reemplaza SOLO en el texto del catálogo, nunca dentro de un valor puesto por el usuario."""
    H, todos, base, campos = _contexto(defn, campos, bloques, hoy)

    cols = _como_lista(defn.get("columnas"), "columnas", COLUMNAS_MAX)
    if not cols:
        raise InformeError("El informe necesita al menos una columna.")
    usados, metas, exprs, con_resumen = [], [], [], []
    for i, c in enumerate(cols):
        if not isinstance(c, dict):
            raise InformeError("Cada columna tiene que indicar su campo.")
        f = _campo(campos, c.get("campo"))
        if f.id in usados:
            raise InformeError(f"El campo «{f.etiqueta}» está repetido.")
        usados.append(f.id)
        kind = "none"
        if "resumen" in c:
            kind = c["resumen"]
            if not isinstance(kind, str) or (kind != "none" and kind not in resumenes_de(f)):
                raise InformeError(f"«{f.etiqueta}» no admite el resumen «{str(kind)[:20]}».")
        if kind != "none":
            con_resumen.append((i, f, kind))
        exprs.append(f"{H(f.expr)} AS c{i}")
        metas.append({"id": f.id, "alias": f"c{i}", "etiqueta": f.etiqueta, "tipo": f.tipo, "unidad": f.unidad,
                      "decimales": f.decimales, "categoria": f.categoria, "verificado": f.verificado,
                      "calculado": f.id not in base, "resumen": kind, **({"si_no": True} if es_si_no(f) else {})})

    grupos = []
    for k, g in enumerate(_como_lista(defn.get("agrupar_por", []), "agrupar_por", AGRUPAR_MAX)):
        f = _campo(campos, g)
        if not f.agrupable:
            raise InformeError(f"No se puede agrupar por «{f.etiqueta}»: solo por campos con pocas categorías (rodeo, lactancia...).")
        if any(f.id == x.id for x in grupos):
            raise InformeError(f"Ya se agrupa por «{f.etiqueta}».")
        grupos.append(f)
    metas_grupo = [{"id": f.id, "alias": f"g{k}", "etiqueta": f.etiqueta, "tipo": f.tipo, "decimales": f.decimales}
                   for k, f in enumerate(grupos)]

    detalle = defn.get("detalle", True)
    if not isinstance(detalle, bool):
        raise InformeError("«detalle» tiene que ser verdadero o falso.")
    if not detalle and not grupos and not con_resumen:
        raise InformeError("Un informe sin detalle necesita agrupar o tener al menos una columna con resumen.")

    where, bloques_cond = _donde(defn, campos, H, herd)

    orden = defn.get("orden")
    if orden is None:
        o_expr, o_dir = H(campos[usados[0]].orden_expr or campos[usados[0]].expr), "ASC"
    else:
        if not isinstance(orden, dict) or orden.get("dir") not in (1, -1) or isinstance(orden.get("dir"), bool):
            raise InformeError("El orden no es válido.")
        f = _campo(campos, orden.get("campo"))
        if f.id not in usados:
            raise InformeError("Solo se puede ordenar por una columna del informe.")
        o_expr, o_dir = H(f.orden_expr or f.expr), "ASC" if orden["dir"] == 1 else "DESC"

    limite = defn.get("limite", LIMITE_DEFECTO)
    if isinstance(limite, bool) or not isinstance(limite, int) or not 1 <= limite <= LIMITE_MAX:
        raise InformeError(f"El límite de filas tiene que estar entre 1 y {LIMITE_MAX}.")

    bloques_grupo = [b for f in grupos for b in _bloques_de(f)]
    clausula_where = "WHERE " + "\n  AND ".join(where)
    gexprs = [H(f.expr) for f in grupos]

    sql = None
    if detalle:
        bloques_det = [b for u in usados for b in _bloques_de(campos[u])] + bloques_cond + bloques_grupo
        sel = exprs + [f"{ge} AS g{k}" for k, ge in enumerate(gexprs)]
        orden_sql = "".join(f"CASE WHEN {ge} IS NULL THEN 1 ELSE 0 END, {ge}, " for ge in gexprs)
        sql = (f"SELECT TOP ({limite + 1}) " + ", ".join(sel) + "\nFROM BasicAnimal b\n" + _unir(todos, H, bloques_det) + clausula_where +
               f"\nORDER BY {orden_sql}CASE WHEN {o_expr} IS NULL THEN 1 ELSE 0 END, {o_expr} {o_dir}")

    sql_resumen, resumenes = None, []
    if grupos or con_resumen:
        sel = []
        for k, ge in enumerate(gexprs):
            sel += [f"{ge} AS g{k}", f"GROUPING({ge}) AS gr{k}"]
        sel.append("COUNT(*) AS n")
        for j, (i, f, kind) in enumerate(con_resumen):
            sel.append(f"{_sql_resumen(f, kind, H)} AS s{j}")
            resumenes.append({"alias": f"s{j}", "columna": f"c{i}", "resumen": kind})
        bloques_res = [b for _, f, _ in con_resumen for b in _bloques_de(f)] + bloques_cond + bloques_grupo
        sql_resumen = ("SELECT " + ", ".join(sel) + "\nFROM BasicAnimal b\n" + _unir(todos, H, bloques_res) + clausula_where +
                       (f"\nGROUP BY ROLLUP({', '.join(gexprs)})" if gexprs else ""))
    return {"sql": sql, "sql_resumen": sql_resumen, "columnas": metas, "agrupar": metas_grupo, "resumenes": resumenes,
            "limite": limite}


_SIMBOLO = {">=": "≥", "<=": "≤"}


DIAS_SEMANA = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def _fecha_texto(iso: str, con_dia: bool) -> str:
    """'2026-08-27' -> '27/08/2026', o 'jue 27/08/2026' con `con_dia` (las fechas de los textos nuevos de la app llevan el día de la semana)."""
    s = f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"
    if not con_dia:
        return s
    try:
        return f"{DIAS_SEMANA[datetime.date.fromisoformat(iso).weekday()]} {s}"
    except ValueError:
        return s


def _dia_de(hoy) -> datetime.date:
    """El «Calcular al» como fecha; sin él (o si no se entiende: es solo para un texto), el día de la PC."""
    try:
        return datetime.date.fromisoformat(hoy)
    except (TypeError, ValueError):
        return datetime.date.today()


def describir_condiciones(defn, campos=None, con_dia=False, con_limite=False, hoy=None) -> list:
    """Las condiciones de un informe en palabras («Producción 24 h < 30»), para el Excel y la pantalla. Lo que no entiende lo
    omite: es solo texto de ayuda, no valida (para eso está `compilar`). `con_dia`: las fechas con el día de la semana. `con_limite`: agrega
    «Lista limitada a las primeras N filas» si el informe eligió un límite (el Excel y el envío programado lo piden: «Se lee así» de la IA ya dice el suyo).
    `hoy`: el «Calcular al», para decir qué fecha es cada fecha relativa."""
    campos = cat.CATALOGO if campos is None else campos
    if not isinstance(defn, dict):
        return []
    etiquetas = {k: (f.etiqueta, f.tipo) for k, f in campos.items()}
    for cd in defn.get("calculados") or []:
        if isinstance(cd, dict) and isinstance(cd.get("id"), str) and isinstance(cd.get("etiqueta"), str):
            etiquetas[cd["id"]] = (cd["etiqueta"][:ETIQUETA_MAX], "txt" if cd.get("tipo") == "reglas" else "num")
    def en_palabras(cd):
        if not isinstance(cd, dict) or cd.get("campo") not in etiquetas:
            return None
        et, tipo = etiquetas[cd["campo"]]
        op, v = cd.get("op"), cd.get("valor")
        if op in OPERADORES_SIN_VALOR:
            return f"{et} {NOMBRE_OPERADOR[op]}"
        if op in OPERADORES_LISTA:
            if isinstance(v, (list, tuple)) and v:
                return f"{et} {NOMBRE_OPERADOR[op]} " + ", ".join(f"«{x}»" if tipo == "txt" else str(x) for x in v)
            return None
        if tipo == "fecha" and es_relativa(v):
            v = f"{_fecha_texto(fecha_relativa(v, _dia_de(hoy)).isoformat(), True)} ({relacion_con_calcular_al(v)})"
        elif tipo == "fecha" and isinstance(v, str) and _FECHA.match(v):
            v = _fecha_texto(v, con_dia)
        v = f"«{v}»" if tipo == "txt" else v
        return f"{et} {_SIMBOLO.get(op, op)} {v}"

    out = []
    for cd in defn.get("condiciones") or []:
        if isinstance(cd, dict) and isinstance(cd.get("o"), list):                      # un grupo «o»: sus alternativas en una sola línea
            alternativas = [" y ".join(t for t in map(en_palabras, alt) if t) for alt in cd["o"] if isinstance(alt, list)]
            if any(alternativas):
                out.append("Alguna de estas: " + " — o — ".join(a for a in alternativas if a))
            continue
        texto = en_palabras(cd)
        if texto:
            out.append(texto)
    if defn.get("incluir_descartados") is True:
        out.append("Incluye animales descartados")
    agrupar = [etiquetas[g][0] for g in (defn.get("agrupar_por") or []) if isinstance(g, str) and g in etiquetas]
    if agrupar:
        out.append("Agrupado por " + " y luego por ".join(agrupar))
    lim = defn.get("limite")
    if con_limite and isinstance(lim, int) and not isinstance(lim, bool) and lim >= 1:
        out.append("Lista limitada a la primera fila" if lim == 1 else f"Lista limitada a las primeras {lim} filas")
    return out


def _clave_natural(v):
    """Para ordenar grupos: los números como números, el texto sin importar mayúsculas y con los números adentro como números
    («Rodeo 2» antes de «Rodeo 10»), y «sin dato» al final."""
    if v is None:
        return (2, ())
    if isinstance(v, bool):
        v = int(v)
    if isinstance(v, (int, float)):
        return (0, (v,))
    trozos = re.split(r"(\d+)", str(v).casefold())
    return (1, tuple((0, int(t)) if t.isdigit() else (1, t) for t in trozos if t != ""))


def _armar_grupos(filas, c):
    """Las filas del resumen (g0, gr0, [g1, gr1,] n, s0, s1...) como grupos por nivel y la fila de totales."""
    ng = len(c["agrupar"])
    grupos, totales = [], None
    for f in filas:
        nivel = sum(1 for k in range(ng) if not f[2 * k + 1])
        res = {r["columna"]: f[2 * ng + 1 + j] for j, r in enumerate(c["resumenes"])}
        item = {"n": f[2 * ng], "resumenes": res}
        if nivel == 0:
            totales = item
        else:
            grupos.append(dict(item, nivel=nivel, claves=[f[2 * k] for k in range(nivel)]))
    grupos.sort(key=lambda g: tuple(_clave_natural(v) for v in g["claves"]))
    if totales is None:
        totales = {"n": 0, "resumenes": {r["columna"]: None for r in c["resumenes"]}}
    return grupos, totales


def ejecutar(defn, tambo, campos=None, bloques=None, run=None, herd=_AUTO, hoy=None) -> dict:
    """Compila y corre el informe contra el tambo.

    {"columnas", "filas", "claves_filas" (la clave de grupo de cada fila, solo si se agrupa), "truncado", "detalle" (si trae la
    lista de animales: un informe «solo resumen» no la trae), "agrupar", "grupos", "totales" (None si no hay resúmenes ni grupos),
    "limite_pedido" (True si la definición trae `limite`: el corte lo pidió el informe y no es el tope), "sql", "segundos"}."""
    if herd is _AUTO:
        import rebano
        herd = rebano.por_defecto(tambo)
    c = compilar(defn, campos, bloques, herd, hoy)
    t0 = time.perf_counter()
    if run is None:
        import db
        run = db.run_query

    def correr(sql, max_rows):
        try:
            return run(sql, tambo=tambo, max_rows=max_rows)
        except Exception as e:
            import db
            if isinstance(e, db.UnsafeQueryError):
                raise InformeError("Algún valor del informe contiene una palabra que no se puede usar en una consulta.") from e
            raise

    filas, claves, truncado = [], None, False
    if c["sql"] is not None:
        # Se pidió UNA fila de más (ver `compilar`): si llega, hay más que el tope y se devuelven solo las primeras.
        r = correr(c["sql"], c["limite"] + 1)
        todas = r["rows"]
        truncado = len(todas) > c["limite"] or bool(r.get("truncated"))
        todas = todas[:c["limite"]]
        n = len(c["columnas"])
        filas = [f[:n] for f in todas]
        if c["agrupar"]:
            claves = [list(f[n:]) for f in todas]
    grupos, totales = [], None
    if c["sql_resumen"] is not None:
        grupos, totales = _armar_grupos(correr(c["sql_resumen"], GRUPOS_MAX)["rows"], c)
    return {"columnas": c["columnas"], "filas": filas, "claves_filas": claves, "truncado": truncado, "detalle": c["sql"] is not None,
            "agrupar": c["agrupar"], "grupos": grupos, "totales": totales, "sql": c["sql"] or c["sql_resumen"],
            # El corte de la lista puede ser el tope (un aviso) o el límite que ELIGIÓ el informe (lo que pidió): el Excel y el mensaje programado dicen cuál.
            "limite_pedido": defn.get("limite") is not None,
            "segundos": round(time.perf_counter() - t0, 2)}
