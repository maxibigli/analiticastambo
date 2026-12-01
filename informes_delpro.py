"""Traer a LactIA los informes que el tambo ya armó en DelPro (Fase 4a de los informes personalizables).

DelPro guarda su propio diseñador de informes dentro de DDM, así que los informes del tambo se pueden LEER (nunca se escribe nada):

    DDMReport              un informe (o una carpeta: el tipo sale de `XPObjectType.TypeName`, no del OID, que cambia de una base a otra)
    DDMReportColumn        una columna del informe: orden (`Index`), grupo (`GroupIndex`), orden de la lista (`SortDirection`, `SortIndex`),
                           resúmenes (`SummaryType`, `GroupSummaryType`, `SummaryTypes`) y filtro propio (`FilterString`)
    DDMReportItemInstance  → DDMReportItem: qué campo es la columna (`DDMReportItem.Name`; los ids del catálogo de LactIA son esos mismos)
    Filter                 el filtro de servidor del informe (`DDMReport.ServerFilter`, texto en el lenguaje de criterios de DevExpress)

`DDMReport.CustomFilter` es el filtro de la grilla: llama a cada columna `C` + su OID (`[C2511]`), comprobado contra la base. Los
códigos de resumen son los `SummaryItemType` de DevExpress: 0 suma, 1 mínimo, 2 máximo, 3 conteo, 4 promedio, 5/6 ninguno; sobre los campos reales
tienen sentido (el conteo cae en `Number`, el promedio en los días en ordeño y las producciones). La «suma» de un campo sí/no (en DelPro, verdadero o falso)
es cuántos animales dicen «Sí».

LO QUE NO SE ADIVINA: de cada informe se trae lo que el catálogo de LactIA (`informes_catalogo`) sabe calcular y lo demás se DICE, con el motivo.
Un campo que no existe acá no se inventa, y un filtro que no se puede traer cambia QUÉ animales aparecen, así que se avisa distinto
(gravedad «contenido») que una columna que falta. Solo se traen informes de animales (`BasicAnimal` y `AnimalExtended`).

Los textos de DelPro son DATOS: pasan por un traductor propio del lenguaje de criterios (sin `eval`, sin SQL) que solo entiende una conjunción
de comparaciones simples sobre campos del catálogo, y cada condición que sale se valida con `informes_motor.compilar`: lo que no aguanta esa
validación (un valor con `;`, `--`, `/*`) se descarta y se avisa. La definición que devuelve `traducir_informe` SIEMPRE se puede correr.
"""
import datetime
import json
import logging
import math
import re
import threading
import time
import unicodedata

import informes_catalogo
import informes_motor

log = logging.getLogger(__name__)

TTL_CACHE_S = 600
NOMBRE_MAX = 60                                  # igual que `informes_guardados.NOMBRE_MAX`
FALTANTES_TOP = 40
TEXTO_FILTRO_MAX = 4000
PROFUNDIDAD_MAX = 40
MUESTRA_MAX = 8                                  # cuántos nombres se listan en un aviso antes de decir «y N más»

MAX_OPERACIONES = 200                            # cuentas (+ - * /) seguidas que acepta el lector: más es un filtro roto, no una cuenta
ALTERNATIVAS_DE_LECTURA = 64                     # al repartir un filtro con «o» en alternativas (se multiplican con los «o» anidados) no se pasa de acá
CLASES_DE_ANIMAL = {"BasicAnimal": "Animal", "AnimalExtended": "Animal extendido"}
# Cómo se llaman en castellano los campos de DelPro que más faltan: se muestran como «En ordeño (InMilk)», para que se reconozcan. Solo los que no tienen duda.
NOMBRE_EN_DELPRO = {"InMilk": "En ordeño", "ToBeCulled": "Para descarte", "IsPregnant": "Preñada", "IsDryingOff": "En secado", "IsExited": "Ya salió del tambo", "GroupNumber": "Número del rodeo",
                    "Sex": "Sexo", "NumberOfInseminations": "Cantidad de inseminaciones", "DaysToCalving": "Días para el parto",
                    "ExpectedCalvingDate": "Fecha esperada de parto", "DaysToDryOff": "Días para el secado", "ExpectedDryOffDate": "Fecha esperada de secado",
                    "DaysSinceLastInsemination": "Días desde la última inseminación", "LastInseminationDate": "Fecha de la última inseminación",
                    "BirthDate": "Fecha de nacimiento", "ExitDate": "Fecha de salida", "DaysDry": "Días en seca", "LastAbortionDate": "Fecha del último aborto",
                    "AgeInMonths": "Edad en meses", "LatestSCC": "Último recuento de células somáticas"}
# Una ruta de DelPro que es EXACTAMENTE un campo del catálogo (misma columna de la base): se traduce sin dudar.
ALIAS_DE_RUTAS = {"ReproductionInfo.LactationNumber": "CurrentLactationNumber",
                  # los ajustes de ordeño de la vaca: el mismo campo, con la ruta por su configuración
                  "CMSMilkConfig.CMSDoNotMilk": "CMSDoNotMilk", "CMSMilkConfig.CMSDumpMilk": "CMSDumpMilk"}
# Las propiedades de la reproducción que DelPro usa en sus filtros (`ReproductionInfo.IsPregnant = True`) y que el catálogo tiene con el MISMO nombre y el mismo dato: columnas de la
# reproducción o cuentas sobre ella (comparadas con su fórmula en `DDMReportItem`). Una que no está acá no se traduce, aunque el nombre exista en el catálogo (ver `_campo_de`).
ALIAS_DE_RUTAS.update({"ReproductionInfo." + n: n for n in ("IsPregnant", "IsDryingOff", "DaysToCalving", "DaysToDryOff", "NumberOfInseminations", "DaysSinceLastInsemination",
                                                              "ExpectedCalvingDate", "ExpectedDryOffDate", "LastInseminationDate", "LastAbortionDate",
                                                              "DaysPregnant", "EffectiveInseminationDate", "LastPregnancyCheckDate", "IsBred",
                                                              # tanda 5: las propiedades de la reproducción que ahora tienen su campo, con la fórmula de DelPro
                                                              "DaysSinceLastHeat", "PregnancyCheckNumber", "LastHeatDate", "DaysSinceLastAbortion", "DaysSinceLastPregnCheck",
                                                              "LastInseminationNumber", "LastInseminationSemen", "InseminatedByUser",
                                                              # tanda 7: las columnas de la reproducción que piden los informes de fábrica
                                                              "IsInseminated", "ExpectedPregnancyCheckDate", "LastInseminationSire", "LastCalvingEase", "DaysSinceLastDryOff", "DaysOpen",
                                                              "DaysSinceLastEffectiveInsemination",
                                                              # 30/11/2026: «por hacer» (la misma fórmula que el campo de acá) y las fechas del índice de últimos eventos (DelPro: `Animal.LatestHistoryIndex.…`;
                                                              # `AnimalReproductionInfo` no tiene una columna aparte con la fecha del último parto)
                                                              "PregCheckDue", "DryOffDue", "LastCalvingDate", "LastDryOffDate",
                                                              # los campos con los plazos del tambo (tests/test_informes_repro_plazos.py)
                                                              "DaysToPregnCheck", "CalvingDue", "IsInHeatWindow", "InseminationCheckDue", "ExpectedBuildUpDate", "DaysToBuildUp", "BuildUpDue",
                                                              "IsOpen", "IsFresh")})
# Los campos cuyo VACÍO acá es el MISMO que en DelPro: se comparó la fórmula de DelPro (`DDMReportItem.Expression`) con la de acá, y para el secado esperado además contra los datos (copia local del
# 20/11/2026: 1.608 animales con secado esperado en las dos y 9.342 en ninguna, sin diferencias). Solo en estos se traduce un «sin dato» (y un «con dato» que no sobre): en otros el vacío no coincide
# (los «Días en ordeño» de una vaca sin lactancia: DelPro da 0 y acá quedan vacíos).
VACIOS_COMO_DELPRO = frozenset(
    ["ExitDate", "BirthDate", "TransponderID",                                                                                                     # columnas del animal
     "LastCalvingDate", "LastPregnancyCheckDate", "LastInseminationDate", "LastInseminationNumber", "LastHeatDate", "LastDryOffDate",            # el índice de últimos eventos
     "ExpectedCalvingDate", "ExpectedDryOffDate", "DaysToDryOff",
     "SevenDayAverage", "CMSFourteenDayAverage", "YieldYesterday", "MilkYieldLast24Hrs",                                                           # leche
     "LastBcsValueDate", "DaysSinceLatestTreatmentFromTimedAITreatmentEvent",
     "AnimalGroupName", "AnimalGroupNumber", "CurrentReproductionStatus"]                                                                          # el rodeo y el estado de la reproducción
    + [id_ for id_, f in informes_catalogo.CATALOGO.items() if f.item in ("IdTimeTodayMilkingNumber", "YieldTodayForAllMilkingInSession", "YieldYesterdayForAllMilkingInSession")])
# Un campo que acá queda vacío justo cuando DelPro tiene este otro valor: los «Días en ordeño» de un animal sin lactancia valen 0 en DelPro (la nota del campo).
VALOR_DE_DELPRO_SI_VACIO = {"CurrentDIM": 0}
# El «rodeo de ordeñe» de DelPro, como lo escriben sus filtros (el rodeo del animal)
ALIAS_DE_RUTAS["Group.CMSIsMilkingGroup"] = "CMSIsMilkingGroup"
# Dos nombres de DelPro para el MISMO campo (la misma fórmula): los ordeños con leche de hoy, y la conductividad relativa de un ordeño (`...TodayMilking2` es `...Today` con el ordeño 2)
_MISMO_CAMPO = {"CMSNumberOfMilkingsToday": "CMSMilkingsTodayCount",
                **{f"RelativeConductivity{dia}Milking{n}": f"CMSRelativeConductivity{dia}_{n}" for dia in ("Today", "Yesterday") for n in (1, 2, 3, 4)}}
ALIAS_DE_RUTAS.update(_MISMO_CAMPO)
# `CurrentDIM` y `CurrentDSLC` de DelPro SON `ReproductionInfo.DIM` y `ReproductionInfo.DSLC` (sus fórmulas dicen eso): el mismo dato con otro nombre.
ALIAS_DE_RUTAS.update({"ReproductionInfo.DIM": "CurrentDIM", "ReproductionInfo.DSLC": "CurrentDSLC"})
# La fórmula de DelPro del campo `CurrentReproductionStatus` ES `ReproductionInfo.BreedingState`: sus filtros lo escriben de las dos maneras
ALIAS_DE_RUTAS["ReproductionInfo.BreedingState"] = "CurrentReproductionStatus"
# Un campo de DelPro que es EXACTAMENTE otro campo del catálogo pero con OTRO nombre: (nombre del ítem, clase del ítem) -> id del catálogo. La clase hace falta porque el nombre solo no alcanza
# (`Name` existe en varias clases, `DIM` también: el de un control lechero es otra cosa). Cada uno se comprobó con la fórmula que DelPro guarda en `DDMReportItem.Expression`:
#   DIM de la reproducción         -> la misma fórmula que `CurrentDIM` (`CurrentDIM = ReproductionInfo.DIM`)
#   LactationNumber de la reproducción -> `ReproductionInfo.LactationNumber`, el `CurrentLactationNumber`
#   GroupNumber del rodeo          -> `Number` del rodeo del animal, el `AnimalGroupNumber` (`Group.GroupNumber`)
#   Name de la finca               -> el nombre de la finca (`FarmName`)
#   BreedingState de la reproducción -> la misma columna que `CurrentReproductionStatus` (su fórmula es `ReproductionInfo.BreedingState`)
#   DSLC de la reproducción         -> la misma fórmula que `CurrentDSLC` (el `DSLC` de un registro diario es otro dato)
#   GroupName del rodeo             -> `Name` del rodeo del animal, el `AnimalGroupName`
ALIAS_DE_ITEMS = {("DIM", "AnimalReproductionInfo"): "CurrentDIM", ("LactationNumber", "AnimalReproductionInfo"): "CurrentLactationNumber",
                  ("GroupNumber", "AnimalGroup"): "AnimalGroupNumber", ("Name", "Farm"): "FarmName",
                  ("BreedingState", "AnimalReproductionInfo"): "CurrentReproductionStatus", ("DSLC", "AnimalReproductionInfo"): "CurrentDSLC",
                  ("GroupName", "AnimalGroup"): "AnimalGroupName"}
ALIAS_DE_ITEMS.update({(nombre, "AnimalExtended"): id_ for nombre, id_ in _MISMO_CAMPO.items()})
NOMBRES_DE_NIVEL = {"SessionMilkYield": "Ordeño por sesión", "AnimalGroup": "Rodeos", "DiagnosisTreatmentEvent": "Diagnósticos y tratamientos",
                    "BcsDailyData": "Condición corporal diaria", "RationCalculationLog": "Cálculo de ración",
                    "AnimalFeedDailyConsumption": "Consumo diario de alimento", "AnimalFeedConsumed": "Alimento consumido",
                    "AnimalLactationSummary": "Resumen de lactancia", "ServiceTimer": "Servicios", "CMSMilkSamplingEvent": "Muestreo de leche",
                    "SCNGSortResultEvent": "Resultado de separación"}
RESUMEN_DE_CODIGO = {0: "sum", 1: "min", 2: "max", 3: "count", 4: "avg"}
SIN_RESUMEN = (None, 5, 6)
ORDEN_DE_ESTADO = {"completo": 0, "parcial": 1, "no_disponible": 2}

# Cuatro lecturas fijas: no entra nada del usuario ni de DelPro en el SQL.
CONSULTAS = {
    "informes": ("SELECT r.OID, r.Name, r.ParentFolder, r.IsPredefined, r.IsHidden, x.TypeName, r.IncludeCulledAndExitedAnimals, r.ReportClass, "
                 "r.ServerFilter, r.CustomFilter, r.Description, r.Herd, "
                 "CASE WHEN r.FormatRule IS NULL OR DATALENGTH(r.FormatRule) = 0 THEN 0 ELSE 1 END AS ConColores "      # si tiene reglas de color, no el XML de las reglas
                 "FROM DDMReport r LEFT JOIN XPObjectType x ON x.OID = r.ObjectType WHERE r.GCRecord IS NULL"),
    "columnas": ("SELECT c.OID, c.Report, c.[Index], it.Name AS item, it.ReportClass AS ClaseItem, c.GroupIndex, c.SortDirection, c.SortIndex, c.SummaryType, "
                 "c.GroupSummaryType, c.SummaryTypes, c.FilterString, "
                 "CASE WHEN it.IsUserDefined = 1 THEN it.Expression END AS FormulaPropia "         # la fórmula SOLO de un campo que armó el tambo («si… entonces…»): ver `_columnas_calculadas`
                 "FROM DDMReportColumn c JOIN DDMReportItemInstance ii ON ii.OID = c.OID AND ii.GCRecord IS NULL "
                 "JOIN DDMReportItem it ON it.OID = ii.ReportItem AND it.GCRecord IS NULL "
                 "JOIN DDMReport r ON r.OID = c.Report AND r.GCRecord IS NULL"),
    "filtros": "SELECT f.OID, f.Name, f.FilterText FROM Filter f WHERE f.GCRecord IS NULL",
    "clases": "SELECT c.OID, x.TypeName FROM DDMReportClass c LEFT JOIN XPObjectType x ON x.OID = c.ClassType",
}
# Una quinta lectura, APARTE: el parámetro de cada columna (el número de ordeño, la sesión, los días en ordeño...) que DelPro guarda como un `ReportItemParameter` en `AbstractSetting`. Sin ella el importador
# sigue andando igual: solo se pierden los campos con parámetro (`informes_catalogo.Campo.item`).
CONSULTA_PARAMETROS = ("SELECT s.ReportItemInstance AS columna, s.PropertyName AS nombre, s.StoredValue AS valor FROM AbstractSetting s JOIN XPObjectType x ON x.OID = s.ObjectType "
                       "WHERE s.ReportItemInstance IS NOT NULL AND x.TypeName LIKE '%.ReportItemParameter'")


class CriterioError(ValueError):
    """Un texto de filtro de DelPro que este traductor no sabe leer."""


class DelProNoDisponible(RuntimeError):
    """No se pudieron leer los informes de DelPro de este tambo. El mensaje se le muestra al usuario (sin detalles del servidor).
    `vacio`: el tambo simplemente no tiene informes de DelPro (no es una falla): la pantalla lo dice como un estado vacío y no como un error."""

    def __init__(self, mensaje, vacio=False):
        super().__init__(mensaje)
        self.vacio = vacio


class InformeNoEncontrado(KeyError):
    """El número no es el de un informe de DelPro (no existe, o es una carpeta). Es un `KeyError` a propósito: así se distingue de un error de la traducción."""


class _NoTraducible(Exception):
    """Un término del filtro que acá no existe. El mensaje es el motivo, en palabras."""


# ================================================================================================ criterios de DelPro

_TOKENS = re.compile(r"""
    (?P<esp>\s+)
  | (?P<enum>\#\#Enum\#[^#]*\#)
  | (?P<fecha>\#[^#]*\#)
  | (?P<cad>'(?:[^']|'')*')
  | (?P<prop>\[[^\]]*\])
  | (?P<num>[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)(?P<suf>[A-Za-z]{0,2})(?![A-Za-z0-9_])
  | (?P<op><>|<=|>=|==|!=|&&|\|\||[=<>+\-*/%!(),?])
  | (?P<id>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)
""", re.X)
_PALABRAS = {"and", "or", "not", "in", "between", "is", "null", "like", "true", "false"}
_SUFIJOS = {"", "b", "s", "i", "l", "u", "f", "d", "m", "ub", "us", "ui", "ul", "sb"}
_SUFIJOS_DECIMALES = {"f", "d", "m"}
_COMPARADORES = {"=": "=", "==": "=", "<>": "<>", "!=": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
_VUELTA = {"=": "=", "<>": "<>", "<": ">", "<=": ">=", ">": "<", ">=": "<="}
_FECHA_LIT = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})(?:[ T]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.0+)?)?$")      # solo dígitos ASCII (un «٢٠٢٦» no es un año)
_HORA_EN_FECHA = re.compile(r"[0-9]{1,2}:[0-9]{2}")
_ID_COLUMNA = re.compile(r"^(UN-)?C\d+$")


def _tokenizar(texto: str, maximo: int = TEXTO_FILTRO_MAX) -> list:
    if len(texto) > maximo:
        raise CriterioError("el filtro es demasiado largo")
    out, pos = [], 0
    while pos < len(texto):
        m = _TOKENS.match(texto, pos)
        if m is None:
            raise CriterioError(f"no se entiende «{texto[pos:pos + 12]}»")
        k = m.lastgroup if m.lastgroup != "suf" else "num"
        if m.group("esp") is None:
            if m.group("num") is not None:
                if m.group("suf").lower() not in _SUFIJOS:
                    raise CriterioError(f"número con un sufijo desconocido: «{m.group(0)}»")
                out.append(("num", (m.group("num"), m.group("suf").lower()), m.start(), m.end()))
            elif m.group("id") is not None:
                palabra = m.group("id")
                es_palabra = "." not in palabra and palabra.lower() in _PALABRAS
                out.append(("kw" if es_palabra else "id", palabra.lower() if es_palabra else palabra, m.start(), m.end()))
            else:
                out.append((k, m.group(k), m.start(), m.end()))
        pos = m.end()
    return out


def _n(t, ini, fin, **kw) -> dict:
    d = {"t": t, "ini": ini, "fin": fin}
    d.update(kw)
    return d


def _fecha_de(texto: str):
    """`#2026-01-07#` -> '2026-01-07'. Con hora distinta de 00:00:00 (o en otro formato) no se puede representar: None."""
    m = _FECHA_LIT.match(texto.strip())
    if not m:
        return None
    if m.group(4) is not None and (m.group(4), m.group(5), m.group(6)) != ("00", "00", "00"):
        return None
    try:
        datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


class _Lector:
    """Lee el lenguaje de criterios de DevExpress (el que usa DelPro para sus filtros): un árbol, sin evaluar nada."""

    def __init__(self, texto, maximo=TEXTO_FILTRO_MAX):
        self.texto = texto
        self.tok = _tokenizar(texto, maximo)
        self.i = 0
        self.nivel = 0
        self.operaciones = 0                                    # las cuentas de TODO el filtro (no de cada paréntesis): ver `suma`

    # --- utilidades
    def ver(self, k=0):
        return self.tok[self.i + k] if self.i + k < len(self.tok) else None

    def tomar(self):
        t = self.ver()
        if t is None:
            raise CriterioError("el filtro termina antes de tiempo")
        self.i += 1
        return t

    def es_kw(self, *nombres, k=0):
        t = self.ver(k)
        return t is not None and t[0] == "kw" and t[1] in nombres

    def es_op(self, *ops, k=0):
        t = self.ver(k)
        return t is not None and t[0] == "op" and t[1] in ops

    def esperar_op(self, op):
        t = self.tomar()
        if t[0] != "op" or t[1] != op:
            raise CriterioError(f"falta «{op}»")
        return t

    def bajar(self):
        self.nivel += 1
        if self.nivel > PROFUNDIDAD_MAX:
            raise CriterioError("el filtro tiene demasiados niveles")

    def subir(self):
        self.nivel -= 1

    # --- gramática (de menor a mayor precedencia: o, y, no, comparación, suma, unario, primario)
    def leer(self):
        if not self.tok:
            raise CriterioError("el filtro está vacío")
        n = self.o()
        if self.ver() is not None:
            raise CriterioError("sobra texto al final del filtro")
        return n

    def o(self):
        partes = [self.y()]
        while self.es_kw("or") or self.es_op("||"):
            self.tomar()
            partes.append(self.y())
        return partes[0] if len(partes) == 1 else _n("or", partes[0]["ini"], partes[-1]["fin"], items=partes)

    def y(self):
        partes = [self.no()]
        while self.es_kw("and") or self.es_op("&&"):
            self.tomar()
            partes.append(self.no())
        return partes[0] if len(partes) == 1 else _n("and", partes[0]["ini"], partes[-1]["fin"], items=partes)

    def no(self):
        if self.es_kw("not") or self.es_op("!"):
            t = self.tomar()
            self.bajar()
            x = self.no()
            self.subir()
            return _n("not", t[2], x["fin"], x=x)
        return self.comparacion()

    def comparacion(self):
        izq = self.suma()
        t = self.ver()
        if t is None:
            return izq
        if t[0] == "op" and t[1] in _COMPARADORES:
            self.tomar()
            der = self.suma()
            return _n("cmp", izq["ini"], der["fin"], op=_COMPARADORES[t[1]], izq=izq, der=der)
        if self.es_kw("like"):
            self.tomar()
            der = self.suma()
            return _n("like", izq["ini"], der["fin"], x=izq, patron=der)
        if self.es_kw("in"):
            self.tomar()
            self.esperar_op("(")
            valores = [self.suma()]
            while self.es_op(","):
                self.tomar()
                valores.append(self.suma())
            cierre = self.esperar_op(")")
            return _n("in", izq["ini"], cierre[3], x=izq, valores=valores)
        if self.es_kw("between"):
            self.tomar()
            self.esperar_op("(")
            a = self.suma()
            self.esperar_op(",")
            b = self.suma()
            cierre = self.esperar_op(")")
            return _n("between", izq["ini"], cierre[3], x=izq, a=a, b=b)
        if self.es_kw("is"):
            self.tomar()
            negado = False
            if self.es_kw("not"):
                self.tomar()
                negado = True
            if not self.es_kw("null"):
                raise CriterioError("después de «Is» tiene que venir «Null» o «Not Null»")
            return _n("isnull", izq["ini"], self.tomar()[3], x=izq, negado=negado)
        return izq

    def suma(self):
        izq = self.unario()
        while self.es_op("+", "-", "*", "/", "%"):
            # El tope es de TODO el filtro: contado por cada llamada, 10 grupos de 190 cuentas entre paréntesis (3,8 KB) pasaban y armaban un árbol de 1.900
            # niveles, que agotaba la pila al recorrerlo (`RecursionError`) y dejaba al informe entero «no se pudo leer» en vez de «parcial».
            self.operaciones += 1
            if self.operaciones > MAX_OPERACIONES:
                raise CriterioError("demasiadas cuentas en el filtro")
            op = self.tomar()
            der = self.unario()
            izq = _n("arit", izq["ini"], der["fin"], op=op[1], izq=izq, der=der)
        return izq

    def unario(self):
        if self.es_op("-"):
            t = self.tomar()
            self.bajar()
            x = self.unario()
            self.subir()
            if x["t"] == "lit" and x["k"] == "num":
                return _n("lit", t[2], x["fin"], k="num", v=-x["v"])
            return _n("arit", t[2], x["fin"], op="-", izq=None, der=x)
        return self.primario()

    def primario(self):
        t = self.tomar()
        k, v, ini, fin = t
        if k == "prop":
            return _n("prop", ini, fin, path=v[1:-1].strip())
        if k == "cad":
            return _n("lit", ini, fin, k="str", v=v[1:-1].replace("''", "'"))
        if k == "num":
            digitos, sufijo = v
            decimal = "." in digitos or "e" in digitos.lower() or sufijo in _SUFIJOS_DECIMALES
            x = float(digitos) if decimal else int(digitos)
            if isinstance(x, float):
                if not math.isfinite(x):
                    raise CriterioError("un número fuera de rango")
                if x == int(x) and abs(x) < 1e15:
                    x = int(x)
            elif abs(x) > 10 ** 300:
                raise CriterioError("un número fuera de rango")
            return _n("lit", ini, fin, k="num", v=x)
        if k == "fecha":
            return _n("lit", ini, fin, k="fecha", v=_fecha_de(v[1:-1]), raw=v[1:-1].strip())
        if k == "enum":
            cuerpo = v[len("##Enum#"):-1]
            return _n("lit", ini, fin, k="enum", v=cuerpo.rsplit(",", 1)[-1].strip())
        if k == "kw" and v in ("true", "false"):
            return _n("lit", ini, fin, k="bool", v=(v == "true"))
        if k == "kw" and v == "null":
            return _n("lit", ini, fin, k="null", v=None)
        if k == "op" and v == "(":
            self.bajar()
            n = self.o()
            self.subir()
            self.esperar_op(")")
            return n
        if k == "op" and v == "?":
            nxt = self.ver()
            if nxt is not None and nxt[0] == "id" and nxt[2] == fin:
                self.tomar()
            return _n("param", ini, fin)
        if k == "id" and not self.es_op("("):
            return _n("prop", ini, fin, path=v)                      # un campo escrito sin corchetes: `ReproductionInfo.IsDryingOff`
        if k == "id" or (k == "kw" and v in ("between", "in") and self.es_op("(")):
            nombre = v if k == "id" else v.capitalize()
            self.esperar_op("(")
            args = []
            if not self.es_op(")"):
                self.bajar()
                args.append(self.o())
                while self.es_op(","):
                    self.tomar()
                    args.append(self.o())
                self.subir()
            cierre = self.esperar_op(")")
            return _n("func", ini, cierre[3], nombre=nombre, args=args)
        raise CriterioError(f"no se entiende «{self.texto[ini:fin]}»")


def analizar(texto, maximo=TEXTO_FILTRO_MAX) -> dict:
    """El texto de un filtro de DelPro como árbol. `CriterioError` si no es algo que este traductor entienda. `maximo`: el largo que se acepta (las reglas «si… entonces…» de un campo del tambo son
    más largas que un filtro: ver `informes_reglas`)."""
    if not isinstance(texto, str):
        raise CriterioError("el filtro no es un texto")
    try:
        return _Lector(texto, maximo).leer()
    except CriterioError:
        raise
    except (RecursionError, OverflowError, ValueError):
        raise CriterioError("el filtro es demasiado complejo") from None


def _sin_calificador(path: str) -> str:
    """La ruta de un campo sin el calificador de tipo (`<AnimalExtended>`). El patrón no puede cruzar un «<» ni un «>»: es lineal aun con miles de «<»."""
    return re.sub(r"<[^<>]*>", "", path[:300]).strip()


DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def _fecha_legible(iso: str) -> str:
    """'2026-08-27' -> 'jue 27/08/2026': las fechas de los textos de la app llevan el día de la semana."""
    return f"{DIAS[datetime.date.fromisoformat(iso).weekday()]} {iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def _mostrar_literal(n) -> str:
    k, v = n["k"], n["v"]
    if k == "str":
        return "'" + v.replace("'", "''") + "'"
    if k == "num":
        return repr(v) if isinstance(v, float) else str(v)               # sin redondear: el umbral que se muestra es el de DelPro
    if k == "fecha":
        return _fecha_legible(v) if v else (n.get("raw") or "una fecha")
    if k == "bool":
        return "Verdadero" if v else "Falso"
    if k == "null":
        return "sin dato"
    return str(v)


def mostrar(nodo, nombre_de=None) -> str:
    """Un término de filtro de DelPro en palabras, para decirle al usuario QUÉ no se pudo traer. `nombre_de(ruta)` da el nombre a mostrar de
    un campo (por defecto, la ruta sin el calificador de tipo)."""
    nombre_de = nombre_de or _sin_calificador

    def m(n, ant=0) -> str:
        t = n["t"]
        if t == "prop":
            return f"no ({nombre_de(n['path'])})" if n.get("falso") else nombre_de(n["path"])
        if t == "lit":
            return _mostrar_literal(n)
        if t == "cmp":
            return f"{m(n['izq'])} {n['op']} {m(n['der'])}"
        if t == "in":
            return f"{m(n['x'])} es uno de ({', '.join(m(x) for x in n['valores'])})"
        if t == "between":
            return f"{m(n['x'])} entre {m(n['a'])} y {m(n['b'])}"
        if t == "isnull":
            return f"{m(n['x'])} " + ("con dato" if n["negado"] else "sin dato")
        if t == "like":
            return f"{m(n['x'])} parecido a {m(n['patron'])}"
        if t == "func":
            if n["nombre"].lower() == "indaterange" and len(n["args"]) == 3:
                return f"{m(n['args'][0])} entre {m(n['args'][1])} y {m(n['args'][2])} (sin incluir el último día)"
            return f"{n['nombre']}({', '.join(m(a) for a in n['args'])})"
        if t == "and":
            return " y ".join(m(x, 1) for x in n["items"])
        if t == "or":
            s = " o ".join(m(x, 1) for x in n["items"])
            return f"({s})" if ant else s
        if t == "not":
            return f"no ({m(n['x'])})"
        if t == "notin":
            return f"{m(n['x'])} no es ninguno de ({', '.join(m(x) for x in n['valores'])})"
        if t == "arit":
            return _mostrar_cuenta(n, m)
        return "?"
    return m(nodo)


_PRECEDENCIA = {"+": 1, "-": 1, "*": 2, "/": 2, "%": 2}


def _mostrar_cuenta(n: dict, m) -> str:
    """Una cuenta con los paréntesis que hagan falta para que se lea igual que como se evalúa."""
    def hijo(h, derecho: bool) -> str:
        s = m(h)
        if h["t"] != "arit":
            return s
        if h["izq"] is None:                                        # un «menos» adelante: -(A + B)
            return s
        q, p = _PRECEDENCIA[h["op"]], _PRECEDENCIA[n["op"]]
        return f"({s})" if q < p or (q == p and derecho) else s
    if n["izq"] is None:
        der = m(n["der"])
        return f"-({der})" if n["der"]["t"] == "arit" and n["der"]["izq"] is not None else f"-{der}"
    return f"{hijo(n['izq'], False)} {n['op']} {hijo(n['der'], True)}"


# ================================================================================================ de un término a condiciones

def resolver_por_nombre(catalogo):
    """Para el filtro de servidor: los campos van por su nombre (`[<AnimalExtended>CurrentDIM]`). Devuelve (nombre, id del catálogo o None).
    Una ruta con puntos (`ReproductionInfo.IsPregnant`) no es un campo suelto: solo `ReproductionInfo.` se cuenta como un campo del animal."""
    def res(path):
        limpio = _sin_calificador(path)
        alias = ALIAS_DE_RUTAS.get(limpio)
        if alias in catalogo:
            return alias, alias
        if re.fullmatch(r"[A-Za-z_]\w*", limpio):
            return limpio, (limpio if limpio in catalogo else None)
        if limpio.startswith("ReproductionInfo.") and re.fullmatch(r"[A-Za-z_]\w*", limpio.split(".", 1)[1]):
            suelto = limpio.split(".", 1)[1]
            # Si el catálogo YA tiene un campo con ese nombre, el de la reproducción es otra definición (`_campo_de` lo explica): se queda con su ruta, para
            # que ni el aviso ni el ranking de «campos que faltan» digan que «LastCalvingDate todavía no existe acá».
            return (limpio if suelto in catalogo else suelto), None
        return limpio, None
    return res


def resolver_por_columnas(columnas, catalogo):
    """Para el filtro de la grilla (`CustomFilter`): cada columna se llama `C` + su OID. Devuelve (nombre del campo en DelPro, id del catálogo o None)."""
    por_oid = {c["OID"]: c["item"] for c in columnas}

    def res(path):
        limpio = _sin_calificador(path)
        m = re.fullmatch(r"(?:UN-)?C([0-9]+)", limpio)                              # DelPro también escribe `UN-C2971`: es la misma columna
        if m and int(m.group(1)) in por_oid:
            item = por_oid[int(m.group(1))]
            return item, (item if item in catalogo else None)
        return limpio, None
    return res


_NEGADO = {"=": "<>", "<>": "=", "<": ">=", ">=": "<", ">": "<=", "<=": ">"}


def _normalizar(n, negado=False) -> dict:
    """El mismo árbol sin «no» (la lógica de siempre: «no (a y b)» es «no a» o «no b»; «no entre a y b», «menor que a» o «mayor que b»; «no es uno de», un nodo «notin») y con `IsNull(x)` como
    «x sin dato». Un campo suelto negado lleva `falso`. Lo que no se sabe negar queda con su «no» (y se avisa). Cada nodo conserva el lugar del texto de donde salió."""
    t = n["t"]
    if t == "not":
        return _normalizar(n["x"], not negado)
    if t == "func" and n["nombre"].lower() == "isnull" and len(n["args"]) == 1:
        return _normalizar(_n("isnull", n["ini"], n["fin"], x=n["args"][0], negado=False), negado)
    if t in ("and", "or"):
        return dict(n, t={"and": "or", "or": "and"}[t] if negado else t, items=[_normalizar(x, negado) for x in n["items"]])
    if not negado:
        return n
    if t == "cmp":
        return dict(n, op=_NEGADO[n["op"]])
    if t == "isnull":
        return dict(n, negado=not n["negado"])
    if t == "in":
        return dict(n, t="notin")
    if t == "prop":
        return dict(n, falso=True)
    nombre = n.get("nombre", "").lower()
    if t == "between" or (t == "func" and nombre == "between" and len(n["args"]) == 3):
        x, a, b = (n["x"], n["a"], n["b"]) if t == "between" else tuple(n["args"])
        despues = ">"
    elif t == "func" and nombre == "indaterange" and len(n["args"]) == 3:
        x, a, b = n["args"]
        despues = ">="                                                        # InDateRange es [desde, hasta): fuera del rango, desde `hasta` inclusive
    else:
        return _n("not", n["ini"], n["fin"], x=n)
    ini, fin = n["ini"], n["fin"]
    return _n("or", ini, fin, items=[_n("cmp", ini, fin, op="<", izq=x, der=a), _n("cmp", ini, fin, op=despues, izq=x, der=b)])


def _aplanar_y(n) -> list:
    if n["t"] == "and":
        out = []
        for x in n["items"]:
            out += _aplanar_y(x)
        return out
    return [n]


def _props(n, out) -> None:
    """Los campos (`prop`) que usa un árbol, en el orden en que se leen. SIN recursión: el árbol viene de un texto de DelPro y puede ser mucho más profundo que
    la pila de Python (una recursión acá dejaba al informe entero «no se pudo leer»)."""
    pila = [n]
    while pila:
        x = pila.pop()
        if x is None:
            continue
        if x["t"] == "prop":
            out.append(x)
            continue
        hijos = [x[k] for k in ("izq", "der", "x", "a", "b", "patron") if k in x]
        for k in ("items", "valores", "args"):
            hijos += list(x.get(k, ()))
        pila.extend(reversed(hijos))                                     # al revés, para sacarlos en el mismo orden de siempre


def _faltantes_de(termino, resolver) -> list:
    """Los campos de DelPro que usa un término y que el catálogo no tiene (sin las columnas sueltas que no se pudieron identificar)."""
    props, out = [], []
    _props(termino, props)
    for p in props:
        nombre, id_ = resolver(p["path"])
        if id_ is None and nombre not in out and "." not in nombre and not _ID_COLUMNA.match(nombre):
            out.append(nombre)
    return out


def _cond(campo, op, valor) -> dict:
    return {"campo": campo, "op": op, "valor": valor}


def _campo_de(n, resolver, catalogo):
    if n["t"] != "prop":
        raise _NoTraducible("Compara algo que no es un campo.")
    nombre, id_ = resolver(n["path"])
    if id_ is None:
        suelto = nombre.split(".", 1)[1] if nombre.startswith("ReproductionInfo.") else None
        if suelto in catalogo:                                          # el nombre existe, pero no se comprobó que sea el mismo dato: decir «no existe» sería mentira
            raise _NoTraducible(f"Es un dato de la reproducción de DelPro y no se comprobó que sea el mismo que «{catalogo[suelto].etiqueta}» de acá.")
        if _ID_COLUMNA.match(nombre):                                                # una columna que no es de este informe: no hay nombre que mostrar
            raise _NoTraducible(f"No se pudo identificar a qué campo de DelPro corresponde «{nombre}».")
        raise _NoTraducible(f"El campo «{nombre}» todavía no existe acá.")
    return catalogo[id_]


def _sin_tildes(texto) -> str:
    """Para comparar un texto sin importar mayúsculas, tildes ni espacios de los costados («prenada» = «Preñada»)."""
    return "".join(c for c in unicodedata.normalize("NFD", str(texto)) if not unicodedata.combining(c)).casefold().strip()


def _de_la_lista(campo, texto, parcial=False):
    """Un campo de texto CERRADO (`Campo.valores`: el estado de la reproducción) solo puede valer lo que dice su lista. Un código de DelPro («1») o un nombre en
    inglés («Open») se traducen solo si están en `Campo.equivale`; cualquier otra cosa no es ninguno de esos: traerlo tal cual daba un informe «completo» que no
    devuelve ningún animal. Se devuelve el valor con el nombre de la lista (sin tildes ni mayúsculas se reconoce igual). `parcial`: para «contiene», que alcanza
    con un pedazo de alguno."""
    buscado = _sin_tildes(texto)
    if not parcial:                                                                  # el código o el nombre en inglés que DelPro escribe en sus filtros («Sex = '2'», «'Uncertain'», «'Healthy'»)
        for k, v in campo.equivale:
            if _sin_tildes(k) == buscado:
                return v
    if not campo.valores:
        return texto
    if parcial:
        if buscado and any(buscado in _sin_tildes(v) for v in campo.valores):
            return texto
    else:
        for v in campo.valores:
            if _sin_tildes(v) == buscado:
                return v
    raise _NoTraducible("Compara con un código de DelPro que acá no existe.")


def _es_si_no(campo) -> bool:
    """Un campo «sí/no» (`En ordeño`, `Preñada`…): ver `informes_motor.es_si_no`. DelPro lo compara con `True` o `False`."""
    return informes_motor.es_si_no(campo)


_OPUESTO = {"Sí": "No", "No": "Sí"}


# Las funciones de fecha de los filtros de DelPro que se calculan acá, como condiciones relativas a «Calcular al» (`informes_motor.es_relativa`). «La semana anterior» de DevExpress es la semana calendario
# anterior; en una PC con la configuración regional de Argentina, de lunes a domingo. Ninguna deja pasar a un animal sin dato.
_FUNCIONES_DE_FECHA = {"isoutlookintervaltoday": (("=", "dia+0"),), "isoutlookintervaltomorrow": (("=", "dia+1"),),
                       "isoutlookintervallastweek": ((">=", "semana-1"), ("<", "semana+0"))}


def _es_el_dia_de_delpro(n) -> bool:
    """`DDMToday()`: el día de hoy de DelPro; acá, el de «Calcular al»."""
    return n.get("t") == "func" and str(n.get("nombre", "")).lower() == "ddmtoday" and not n.get("args")


def _valor_de(campo, lit, parcial=False):
    if campo.tipo == "fecha" and _es_el_dia_de_delpro(lit):
        return "dia+0"
    if lit["t"] != "lit":
        raise _NoTraducible("Compara con algo que no es un valor fijo.")
    k = lit["k"]
    if _es_si_no(campo):                                                             # un sí/no solo se compara con verdadero o falso, no con un número ni con un texto
        if k != "bool":
            raise _NoTraducible(f"«{campo.etiqueta}» se compara con verdadero o falso.")
        return "Sí" if lit["v"] else "No"
    if k == "enum" and campo.tipo == "txt" and not parcial:                          # «##Enum#...ReproductionStatus,Open#»: el nombre de la enumeración, solo si el campo lo tiene en `equivale`
        for clave, valor in campo.equivale:
            if _sin_tildes(clave) == _sin_tildes(lit["v"]):
                return valor
    if k in ("null", "bool", "enum"):
        raise _NoTraducible("Compara con un estado o un valor especial de DelPro que acá no se puede traer.")
    if campo.tipo == "num" and k == "num":
        return lit["v"]
    if campo.tipo == "txt" and k == "str":
        return _de_la_lista(campo, lit["v"], parcial)
    if campo.tipo == "txt" and k == "num" and campo.equivale and not parcial:        # `Sex = 2` sin comillas: el mismo código
        return _de_la_lista(campo, str(int(lit["v"])) if float(lit["v"]) == int(lit["v"]) else str(lit["v"]))
    if campo.tipo == "fecha" and k == "fecha":
        if lit["v"] is None:
            raise _NoTraducible("La fecha tiene una hora: acá se compara solo por día." if _HORA_EN_FECHA.search(lit.get("raw") or "")
                                else "No se entiende cómo está escrita la fecha.")
        return lit["v"]
    raise _NoTraducible(f"El valor no es del tipo de «{campo.etiqueta}».")


def _siempre_se_cumple_el_numero(op, lit) -> bool:
    """«Número ≥ 1», «> 0» o «<> 0»: acá los informes ya traen solo animales con número (`b.Number > 0` en `informes_motor._donde`), así que el término se cumple siempre."""
    if lit.get("t") != "lit" or lit.get("k") != "num":
        return False
    v = lit["v"]
    return (op == ">=" and v <= 1) or (op == ">" and v < 1) or (op == "<>" and v <= 0)


def _traducir_termino(n, resolver, catalogo):
    """Un término del filtro -> (condiciones de LactIA, id del campo que tiene que tener dato o None, ¿un animal SIN dato pasa este término en DelPro?).
    `_NoTraducible` si no se puede. Un «menor que» o un «distinto de» evaluado EN MEMORIA (el filtro de la lista) deja pasar a los nulos; en SQL no."""
    t = n["t"]
    if t == "cmp":
        izq, der, op = n["izq"], n["der"], n["op"]
        if (izq["t"] == "lit" or _es_el_dia_de_delpro(izq)) and der["t"] == "prop":
            izq, der, op = der, izq, _VUELTA[op]
        campo = _campo_de(izq, resolver, catalogo)
        if campo.id == "Number" and _siempre_se_cumple_el_numero(op, der):
            return [], None, False
        valor = _valor_de(campo, der)
        if campo.tipo == "txt":
            if _es_si_no(campo) and op in ("=", "<>"):                               # `X <> True` es «No»; un sí/no nunca queda vacío (sin reproducción es «No»), así que no hay animales sin dato
                return [_cond(campo.id, "es", valor if op == "=" else _OPUESTO[valor])], None, False
            if op == "<>":                                                          # «distinto de uno»; sin dato: como en un «distinto de»
                return [_no_es_ninguno(campo, [valor])], None, True
            if op != "=":
                raise _NoTraducible("De un texto solo se puede traer «es igual a» o «distinto de».")
            return [_cond(campo.id, "es", valor)], None, False
        if campo.tipo == "fecha" and op == "<>":
            raise _NoTraducible("De una fecha no se puede traer «distinto de».")
        return [_cond(campo.id, op, valor)], None, op in ("<", "<=", "<>")
    if t == "in":
        campo = _campo_de(n["x"], resolver, catalogo)
        if campo.tipo not in ("num", "txt"):
            raise _NoTraducible(f"«{campo.etiqueta}» no admite «es uno de».")
        if len(n["valores"]) > informes_motor.LISTA_MAX:
            raise _NoTraducible(f"«Es uno de» admite hasta {informes_motor.LISTA_MAX} valores.")
        return [_cond(campo.id, "en", [_valor_de(campo, v) for v in n["valores"]])], None, False
    if t == "notin":                                                                 # un «no es uno de» (de un «no» de DelPro): en memoria, un animal sin dato pasa
        campo = _campo_de(n["x"], resolver, catalogo)
        if campo.tipo not in ("num", "txt"):
            raise _NoTraducible(f"«{campo.etiqueta}» no admite «es uno de».")
        if len(n["valores"]) > informes_motor.LISTA_MAX:
            raise _NoTraducible(f"«No es ninguno de» admite hasta {informes_motor.LISTA_MAX} valores.")
        return [_no_es_ninguno(campo, [_valor_de(campo, v) for v in n["valores"]])], None, True
    if t == "prop":                                                                  # un sí/no escrito solo («[InMilk]»), o negado («no [InMilk]»)
        campo = _campo_de(n, resolver, catalogo)
        if _es_si_no(campo):
            return [_cond(campo.id, "es", "No" if n.get("falso") else "Sí")], None, False
        raise _NoTraducible("No es una condición.")
    if t == "between" or (t == "func" and n["nombre"].lower() == "between" and len(n["args"]) == 3):
        x, a, b = (n["x"], n["a"], n["b"]) if t == "between" else tuple(n["args"])
        campo = _campo_de(x, resolver, catalogo)
        if campo.tipo not in ("num", "fecha"):
            raise _NoTraducible(f"«{campo.etiqueta}» no admite «entre».")
        return [_cond(campo.id, ">=", _valor_de(campo, a)), _cond(campo.id, "<=", _valor_de(campo, b))], None, False
    if t == "func":
        nombre, args = n["nombre"], n["args"]
        if nombre.lower() == "indaterange" and len(args) == 3:
            campo = _campo_de(args[0], resolver, catalogo)
            if campo.tipo != "fecha":
                raise _NoTraducible(f"«{campo.etiqueta}» no es una fecha.")
            # InDateRange de DevExpress es [desde, hasta): incluye el primer día y no el último.
            return [_cond(campo.id, ">=", _valor_de(campo, args[1])), _cond(campo.id, "<", _valor_de(campo, args[2]))], None, False
        if nombre.lower() == "contains" and len(args) == 2:
            campo = _campo_de(args[0], resolver, catalogo)
            if campo.tipo != "txt":
                raise _NoTraducible(f"«{campo.etiqueta}» no es un texto.")
            return [_cond(campo.id, "contiene", _valor_de(campo, args[1], parcial=True))], None, False
        if nombre.lower() in _FUNCIONES_DE_FECHA and len(args) == 1:
            campo = _campo_de(args[0], resolver, catalogo)
            if campo.tipo != "fecha":
                raise _NoTraducible(f"«{campo.etiqueta}» no es una fecha.")
            return [_cond(campo.id, op, valor) for op, valor in _FUNCIONES_DE_FECHA[nombre.lower()]], None, False
        raise _NoTraducible(f"Usa «{nombre}», que acá no existe.")
    if t == "isnull":
        campo = _campo_de(n["x"], resolver, catalogo)
        if n["negado"]:
            return [], campo.id, False
        if campo.id in VACIOS_COMO_DELPRO:
            return [{"campo": campo.id, "op": "sin_dato"}], None, False
        raise _NoTraducible("Pide los animales SIN dato en ese campo: acá no se puede (no se comprobó que quede vacío en los mismos animales que en DelPro).")
    motivos = {"or": "Combina condiciones con «o»: acá todas se cumplen a la vez.", "not": "Tiene un «no» que acá no se puede traer.",
               "like": "Usa «parecido a», que acá no existe.", "arit": "Hace cuentas adentro del filtro.",
               "lit": "No es una condición.", "param": "Pide un valor que se elige al abrir el informe."}
    raise _NoTraducible(motivos.get(t, "No se entiende."))


def _no_es_ninguno(campo, valores) -> dict:
    """«Distinto de» o «no es uno de»: en una lista cerrada (el estado de la reproducción, un sí/no) es «es uno de los demás»; en el resto, «no es ninguno de»."""
    if not campo.valores:
        return _cond(campo.id, "no_en", valores)
    otros = [v for v in campo.valores if v not in valores]
    if not otros or len(otros) > informes_motor.LISTA_MAX:
        raise _NoTraducible(f"Deja afuera todos los valores de «{campo.etiqueta}».")
    return _cond(campo.id, "en", otros)


def _invalida(condicion, catalogo, bloques=None):
    """Una condición ya armada, probada con el compilador de informes Y con la validación de solo lectura de la app: el motivo si no la acepta, o None.
    Lo que viene de DelPro es un dato: un valor con `;`, `--`, `/*` o una palabra como «Backup» (que `validate_sql` rechaza hasta dentro de un texto) no llega a una consulta. `bloques`: los del
    catálogo más los propios de los campos calculados."""
    import db
    try:
        c = informes_motor.compilar({"columnas": [{"campo": condicion["campo"]}], "condiciones": [condicion]}, campos=catalogo, bloques=bloques, herd=1)
        db.validate_sql(c["sql"])
    except informes_motor.InformeError as e:
        return str(e)
    except db.UnsafeQueryError:
        return "El valor lleva una palabra que no se puede usar en una consulta."
    except (ArithmeticError, ValueError):
        return "El valor no es válido."
    return None


def _partir_en_y(texto: str) -> list:
    """El texto cortado en los términos unidos por «y» de PRIMER NIVEL (fuera de comillas, corchetes, #fechas# y paréntesis), para que un término que no se
    entiende no se lleve puestos a los demás. Si no se puede partir con seguridad (un «o» de primer nivel cambiaría el sentido por la precedencia, o hay
    una comilla, un corchete o un paréntesis sin cerrar) devuelve [texto]."""
    partes, ini, nivel, i, n = [], 0, 0, 0, len(texto)
    while i < n:
        c = texto[i]
        if c == "'":
            j = i + 1
            while j < n:
                if texto[j] == "'":
                    if j + 1 < n and texto[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            else:
                return [texto]
            i = j + 1
            continue
        if c == "[":
            j = texto.find("]", i)
            if j < 0:
                return [texto]
            i = j + 1
            continue
        if c == "#":
            j = texto.find("#", i + 7) if texto.startswith("##Enum#", i) else texto.find("#", i + 1)
            if j < 0:
                return [texto]
            i = j + 1
            continue
        if c == "(":
            nivel += 1
        elif c == ")":
            nivel -= 1
            if nivel < 0:
                return [texto]
        elif nivel == 0 and texto.startswith("||", i):
            return [texto]
        elif nivel == 0 and texto.startswith("&&", i):
            partes.append(texto[ini:i])
            ini = i + 2
            i += 2
            continue
        elif nivel == 0 and (c.isalpha() or c == "_") and (i == 0 or not (texto[i - 1].isalnum() or texto[i - 1] in "_.")):
            m = re.match(r"[A-Za-z_][A-Za-z0-9_.]*", texto[i:])
            palabra = (m.group(0) if m else c).lower()
            if palabra == "or":
                return [texto]
            if palabra == "and":
                partes.append(texto[ini:i])
                ini = i + 3
            i += len(m.group(0)) if m else 1
            continue
        i += 1
    if nivel != 0:
        return [texto]
    partes.append(texto[ini:])
    return [p.strip() for p in partes if p.strip()]


def _corto(texto: str, largo: int = 300) -> str:
    return re.sub(r"\s+", " ", str(texto)).strip()[:largo]


def _para_mostrar(nombre: str) -> str:
    """El nombre de un campo de DelPro en un aviso: «En ordeño (InMilk)» si se sabe cómo se llama en castellano; si no, tal cual (una ruta no se toca)."""
    return f"{NOMBRE_EN_DELPRO[nombre]} ({nombre})" if nombre in NOMBRE_EN_DELPRO else nombre


def _pendiente(texto: str, motivo: str, campos=()) -> dict:
    return {"texto": texto, "motivo": motivo, "campos": list(campos)}


def _texto_de_termino(nodo: dict, fuente: str, nombre_de) -> str:
    try:
        return mostrar(nodo, nombre_de)
    except (RecursionError, ValueError, KeyError, TypeError):                 # un árbol que no se puede escribir en palabras: el texto original, acotado
        return _corto(fuente[nodo["ini"]:nodo["fin"]], 200)


def _alternativas(n, tope=ALTERNATIVAS_DE_LECTURA) -> list:
    """Un árbol de «o» e «y» como lista de alternativas, cada una una lista de comparaciones que se cumplen todas (`a y (b o c)` = `a y b` o `a y c`). Con muchos «o» anidados las alternativas se
    multiplican: pasado `tope` no se sigue."""
    if n["t"] == "or":
        out = []
        for h in n["items"]:
            out += _alternativas(h, tope)
            if len(out) > tope:
                raise _NoTraducible("Combina demasiadas alternativas con «o».")
        return out
    if n["t"] == "and":
        out = [[]]
        for h in n["items"]:
            nuevas = _alternativas(h, tope)
            out = [a + b for a in out for b in nuevas]
            if len(out) > tope:
                raise _NoTraducible("Combina demasiadas alternativas con «o».")
        return out
    return [[n]]


def _comparaciones_de(n, resolver, catalogo, bloques) -> tuple:
    """`_traducir_termino` de una comparación, con cada condición probada contra el compilador (`_invalida`)."""
    nuevas, exige, nulos = _traducir_termino(n, resolver, catalogo)
    for c in nuevas:
        motivo = _invalida(c, catalogo, bloques)
        if motivo:
            raise _NoTraducible(motivo)
    return nuevas, exige, nulos


def _traducir_grupo(nodo, resolver, catalogo, bloques) -> list:
    """Las alternativas de un término con «o»: cada una, la lista de (condiciones, campo que pide dato, pasa sin dato) de sus comparaciones. Si una comparación no se puede, se deja afuera el término
    ENTERO: media «o» mostraría MENOS animales que DelPro."""
    alternativas = _alternativas(nodo)
    try:
        return [[_comparaciones_de(h, resolver, catalogo, bloques) for h in alternativa] for alternativa in alternativas]
    except _NoTraducible as e:
        raise _NoTraducible(f"Una alternativa del «o» no se puede traer: {e}") from None


def _pide_dato(condicion) -> bool:
    """Una comparación en SQL deja afuera a los animales sin dato en su campo; un «sin dato» pide justo a esos."""
    return condicion["op"] != "sin_dato"


def _cubiertos_por(comparaciones) -> set:
    """Los campos que estas comparaciones (que se cumplen todas) exigen con dato: «con dato», o una comparación que DelPro tampoco deja pasar sin dato."""
    return ({exige for _, exige, _ in comparaciones if exige}
            | {c["campo"] for nuevas, exige, nulos in comparaciones if not exige and not nulos for c in nuevas if _pide_dato(c)})


def _campos_obligados(condiciones) -> set:
    """Los campos que las condiciones ya aceptadas (que corren en SQL: ningún dato vacío pasa) dejan afuera sin dato: los de cada comparación suelta y los que están en TODAS las alternativas de un grupo «o»."""
    out = set()
    for c in condiciones:
        if "o" in c:
            alternativas = [{h["campo"] for h in a if _pide_dato(h)} for a in c["o"]]
            out |= set.intersection(*alternativas) if alternativas else set()
        elif _pide_dato(c):
            out.add(c["campo"])
    return out


def _grupo_a_condiciones(alternativas, cubiertos, afuera, en_memoria):
    """Un grupo «o» ya traducido como condiciones de LactIA: (lista de condiciones, None) o (None, motivo). La lista vacía: se cumple siempre. Una sola alternativa distinta: sus condiciones sueltas;
    varias: un grupo `{"o": [...]}`. `cubiertos`: los campos que el resto del filtro ya exige con dato; `afuera`: los de las condiciones sueltas aceptadas."""
    listas, vistas = [], set()
    for comparaciones in alternativas:
        propios = cubiertos | _cubiertos_por(comparaciones)
        if en_memoria and any(nulos and not exige and not all(c["campo"] in propios for c in nuevas) for nuevas, exige, nulos in comparaciones):
            return None, "En DelPro los animales sin dato también pasan una alternativa de este «o»: traerla solo mostraría menos animales."
        propias = _sin_repetir([c for nuevas, exige, _ in comparaciones if not exige for c in nuevas])
        con_dato = {c["campo"] for c in propias if _pide_dato(c)} | afuera
        for _, exige, _ in comparaciones:                                                  # «con dato» sobra si otra comparación del campo ya deja afuera a los que no lo tienen
            if exige and exige not in con_dato:
                if exige not in VACIOS_COMO_DELPRO:
                    return None, "Una alternativa del «o» pide que un campo tenga dato: acá no se puede pedir solo eso."
                propias.append({"campo": exige, "op": "con_dato"})
                con_dato.add(exige)
        if not propias:                                                                    # una alternativa que se cumple siempre: el grupo entero se cumple siempre
            return [], None
        clave = tuple(sorted(json.dumps(c, sort_keys=True, ensure_ascii=False) for c in propias))
        if clave not in vistas:
            vistas.add(clave)
            listas.append(propias)
    if len(listas) == 1:
        return listas[0], None
    if len(listas) > informes_motor.ALTERNATIVAS_MAX:
        return None, f"Un grupo «o» admite hasta {informes_motor.ALTERNATIVAS_MAX} alternativas y este tiene {len(listas)}."
    return [{"o": listas}], None


_CUMPLE = {"=": lambda v, x: v == x, "<>": lambda v, x: v != x, "<": lambda v, x: v < x, "<=": lambda v, x: v <= x, ">": lambda v, x: v > x, ">=": lambda v, x: v >= x,
           "en": lambda v, x: v in x, "no_en": lambda v, x: v not in x}


def _con_los_vacios(condiciones):
    """Un término del filtro de la lista que en DelPro (en memoria) también cumple un animal SIN dato, como condiciones de acá: «sin dato» o el término, si el vacío es el mismo que el de DelPro; el
    término solo, si el valor que DelPro tiene en esos casos no lo cumple; None si no se puede saber."""
    if len(condiciones) != 1:
        return None
    c = condiciones[0]
    campo = c["campo"]
    if campo in VALOR_DE_DELPRO_SI_VACIO:
        if not _CUMPLE[c["op"]](VALOR_DE_DELPRO_SI_VACIO[campo], c["valor"]):
            return [c]
    elif campo not in VACIOS_COMO_DELPRO:
        return None
    return [{"o": [[{"campo": campo, "op": "sin_dato"}], [c]]}]


def _sin_repetir(condiciones) -> list:
    out = []
    for c in condiciones:
        if c not in out:
            out.append(c)
    return out


def condiciones_de(texto, resolver, catalogo, maximo, previas=(), en_memoria=False, bloques=None):
    """El texto de un filtro de DelPro -> (condiciones de LactIA, lo que NO se pudo traer).

    Se traen los términos unidos por «y»: comparaciones simples sobre campos del catálogo, un «es uno de», un «entre» (dos condiciones), un rango de fechas, y un término con «o» como un grupo
    `{"o": [alternativa, ...]}` (o sus condiciones sueltas, si queda una sola alternativa). Cada término que no se puede traer queda en la segunda lista como {"texto", "motivo", "campos"} (campos =
    los de DelPro que acá no existen); un término con «o» se trae entero o no se trae. Si faltan términos, el informe va a mostrar MÁS animales que en DelPro, nunca menos. Un término que ni se puede
    leer no se lleva puestos a los otros: el texto se parte en sus «y» de primer nivel. `maximo` = cuántas condiciones caben EN TOTAL (un grupo cuenta una; las de adentro, hasta `HOJAS_MAX` en total),
    y `previas` las que ya se aceptaron de otra fuente (lo repetido no ocupa lugar). `en_memoria`: el filtro lo evalúa DelPro en memoria (el de la lista), donde un animal SIN dato pasa un «menor que»
    o un «distinto de»; SQL lo deja afuera, así que esos términos solo se traen si el mismo campo pide «con dato» o ya tiene otra condición que deja afuera a los nulos."""
    if texto is None or not str(texto).strip():
        return [], []
    texto = str(texto)
    nombre_de = lambda p: _para_mostrar(resolver(p)[0])
    nodos = []                                                                      # (nodo, texto de donde salió); nodo None = un término ilegible
    try:
        nodos = [(n, texto) for n in _aplanar_y(_normalizar(analizar(texto)))]
    except CriterioError:
        partes = _partir_en_y(texto)
        if len(partes) < 2:
            return [], [_pendiente(_corto(texto), "No se pudo leer este filtro de DelPro.")]
        for parte in partes:
            try:
                nodos += [(n, parte) for n in _aplanar_y(_normalizar(analizar(parte)))]
            except CriterioError:
                nodos.append((None, parte))
    pend, items, grupos = [], [], []
    for nodo, fuente in nodos:
        if nodo is None:
            pend.append(_pendiente(_corto(fuente), "No se pudo leer esta condición de DelPro."))
            continue
        try:
            if nodo["t"] == "or":
                grupos.append((nodo, fuente, _traducir_grupo(nodo, resolver, catalogo, bloques)))
                continue
            nuevas, exige, nulos = _comparaciones_de(nodo, resolver, catalogo, bloques)
        except _NoTraducible as e:
            pend.append(_pendiente(_texto_de_termino(nodo, fuente, nombre_de), str(e), _faltantes_de(nodo, resolver)))
            continue
        except (ArithmeticError, RecursionError, ValueError):
            pend.append(_pendiente(_texto_de_termino(nodo, fuente, nombre_de), "No se pudo leer esta condición de DelPro."))
            continue
        items.append((nodo, fuente, nuevas, exige, nulos))
    # Un campo está «cubierto» si DelPro ya deja afuera a sus animales sin dato por otro lado: un «con dato» de la misma lista, una comparación de otro tipo sobre el
    # mismo campo (un «mayor que», un «igual», un «entre», «es uno de»: un rango escrito con dos comparaciones), un grupo «o» que lo exige en todas sus alternativas, o una condición que ya se aceptó
    # antes (`previas`, que en DelPro también dejó afuera a los nulos). Un «menor que» o un «distinto de» no cubre a otro: los dos dejan pasar al animal sin dato.
    cubiertos = _cubiertos_por([(nuevas, exige, nulos) for _, _, nuevas, exige, nulos in items]) | _campos_obligados(previas)
    for _, _, alternativas in grupos:
        por_alternativa = [_cubiertos_por(a) for a in alternativas]
        cubiertos |= set.intersection(*por_alternativa) if por_alternativa else set()
    conds, previos = [], list(previas)

    def agregar(nodo, fuente, nuevas):
        nuevas = [c for c in nuevas if c not in previos and c not in conds]
        if len(previos) + len(conds) + len(nuevas) > maximo:
            pend.append(_pendiente(_texto_de_termino(nodo, fuente, nombre_de), f"Un informe admite hasta {maximo} condiciones y ya tiene {len(previos) + len(conds)}."))
        elif len(informes_motor.hojas_de_condiciones({"condiciones": previos + conds + nuevas})) > informes_motor.HOJAS_MAX:
            pend.append(_pendiente(_texto_de_termino(nodo, fuente, nombre_de),
                                   f"Un informe admite hasta {informes_motor.HOJAS_MAX} condiciones en total, contando las de adentro de los grupos «o»."))
        else:
            conds.extend(nuevas)

    for nodo, fuente, nuevas, exige, nulos in items:
        if exige:
            continue
        if en_memoria and nulos and not all(c["campo"] in cubiertos for c in nuevas):
            nuevas = _con_los_vacios(nuevas)
            if nuevas is None:
                pend.append(_pendiente(_texto_de_termino(nodo, fuente, nombre_de),
                                       "En DelPro los animales sin dato también pasan este filtro: traerlo solo mostraría menos animales."))
                continue
        agregar(nodo, fuente, nuevas)
    for nodo, fuente, alternativas in grupos:
        afuera = {c["campo"] for c in previos + conds if "o" not in c and _pide_dato(c)}
        nuevas, motivo = _grupo_a_condiciones(alternativas, cubiertos, afuera, en_memoria)
        if motivo:
            pend.append(_pendiente(_texto_de_termino(nodo, fuente, nombre_de), motivo))
        elif nuevas:
            agregar(nodo, fuente, nuevas)
    for nodo, fuente, nuevas, exige, nulos in items:
        if exige and exige not in _campos_obligados(previos + conds):              # «con dato» sobra si ya hay una comparación del mismo campo: SQL deja afuera a los nulos
            if exige in VACIOS_COMO_DELPRO:
                agregar(nodo, fuente, [{"campo": exige, "op": "con_dato"}])
            else:
                pend.append(_pendiente(_texto_de_termino(nodo, fuente, nombre_de), "Pide que el campo tenga dato: acá no se puede pedir solo eso."))
    return conds, pend


# ================================================================================================ la lectura de la base

_CACHE: dict = {}
_LOCK = threading.Lock()


def armar_datos(informes, columnas, filtros, clases, parametros=()) -> dict:
    """Las filas de las cuatro tablas (listas de dicts) como un solo bloque de datos para traducir. `parametros`: las filas de `CONSULTA_PARAMETROS` (opcional): {columna: {nombre: valor}}."""
    por_informe: dict = {}
    for c in columnas:
        por_informe.setdefault(c["Report"], []).append(c)
    for lista in por_informe.values():
        lista.sort(key=lambda c: (c["Index"] if c["Index"] is not None else 10 ** 9, c["OID"]))
    por_columna: dict = {}
    for p in parametros:
        if p.get("nombre") is not None and p.get("valor") is not None:
            por_columna.setdefault(p["columna"], {})[str(p["nombre"])] = str(p["valor"])
    return {"informes": {r["OID"]: r for r in informes}, "columnas": por_informe,
            "filtros": {f["OID"]: {"nombre": f["Name"], "texto": f["FilterText"]} for f in filtros},
            "clases": {c["OID"]: (c["TypeName"] or "").rsplit(".", 1)[-1] for c in clases}, "parametros": por_columna}


FILAS_MAX = 20000


def _leer(run, sql, tambo) -> list:
    r = run(sql, validate=True, tambo=tambo, max_rows=FILAS_MAX)
    if r.get("truncated"):                                                          # una lista cortada a la mitad se vería «completa» y no lo es
        raise DelProNoDisponible("Este tambo tiene demasiados informes o columnas de DelPro para traerlos a la vez: no se muestra una lista a medias.")
    return [dict(zip(r["columns"], fila)) for fila in r["rows"]]


def cargar(tambo, run=None, refrescar=False) -> dict:
    """Lee (solo lectura) los informes de DelPro del tambo y los guarda en memoria `TTL_CACHE_S` segundos. `DelProNoDisponible` si no se puede."""
    with _LOCK:
        guardado = _CACHE.get(tambo)
        if guardado and not refrescar and time.monotonic() - guardado[0] < TTL_CACHE_S:
            return guardado[1]
    if run is None:
        import db
        run = db.run_query
    try:
        filas = {k: _leer(run, sql, tambo) for k, sql in CONSULTAS.items()}
    except DelProNoDisponible:
        raise
    except Exception as e:  # noqa: BLE001 -- el detalle (servidor, usuario) no se le muestra a nadie
        if type(e).__name__ == "TablaNoDisponibleError" or "Invalid object name" in str(e):
            raise DelProNoDisponible("Este tambo no tiene informes de DelPro para traer.", vacio=True) from e
        raise DelProNoDisponible("No se pudieron leer los informes de DelPro. Tocá «Volver a leer» para intentar de nuevo; "
                                 "si sigue igual, avisale a quien administra LactIA.") from e
    try:
        parametros = _leer(run, CONSULTA_PARAMETROS, tambo)
    except Exception as e:  # noqa: BLE001 -- sin los parámetros se pierden solo los campos que los llevan; el resto del importador sigue igual
        log.warning("informes de DelPro: no se pudieron leer los parámetros de las columnas (%s)", type(e).__name__)
        parametros = []
    datos = armar_datos(filas["informes"], filas["columnas"], filas["filtros"], filas["clases"], parametros)
    with _LOCK:
        _CACHE[tambo] = (time.monotonic(), datos)
    return datos


def vaciar_cache() -> None:
    with _LOCK:
        _CACHE.clear()


# ================================================================================================ un informe

def _tipo(fila) -> str:
    tn = fila.get("TypeName") or ""
    if tn.endswith(".DDMReportFolder"):
        return "carpeta"
    return "informe" if tn.endswith(".DDMReport") else "otro"


def _limpio(texto, largo=NOMBRE_MAX) -> str:
    """Un texto de DelPro para mostrar: los espacios, tabulaciones y saltos de línea quedan en un solo espacio y se sacan los caracteres de control."""
    s = re.sub(r"\s+", " ", str(texto or ""))
    return "".join(ch for ch in s if ord(ch) >= 32).strip()[:largo]


def _carpeta(datos, fila) -> str:
    nombres, visto, oid = [], set(), fila.get("ParentFolder")
    while oid is not None and oid not in visto and oid in datos["informes"] and len(nombres) < 12:
        visto.add(oid)
        f = datos["informes"][oid]
        nombres.append(_limpio(f.get("Name")))
        oid = f.get("ParentFolder")
    return " › ".join(reversed(nombres))


def _lista(nombres, tope=MUESTRA_MAX) -> str:
    nombres = list(nombres)
    return ", ".join(nombres[:tope]) + (f" y {len(nombres) - tope} más" if len(nombres) > tope else "")


def _nombre_de_campo(item) -> str:
    """«En ordeño (InMilk)» si se sabe cómo se llama en castellano; si no, el nombre interno de DelPro."""
    n = _limpio(item, 60)
    return f"{NOMBRE_EN_DELPRO[item]} ({n})" if item in NOMBRE_EN_DELPRO else n


def _lista_de_campos(items) -> str:
    return _lista(_nombre_de_campo(x) for x in items)


def _nombre_resumen(codigo) -> str:
    k = RESUMEN_DE_CODIGO.get(codigo)
    return informes_motor.NOMBRE_RESUMEN[k].lower() if k else f"un resumen desconocido (código {codigo})"


def _codigos(col) -> tuple:
    """(códigos del TOTAL en el orden de DelPro, código de los GRUPOS o None) de una columna. `SummaryTypes` es la lista del total («4,0»); si no se entiende,
    se usa `SummaryType`. 5 y 6 quieren decir «ninguno»."""
    total = []
    s = col.get("SummaryTypes")
    if isinstance(s, str) and s.strip():
        total = [int(x) for x in re.split(r"[,;\s]+", s.strip()) if re.fullmatch(r"[0-9]{1,3}", x)]
    if not total and col.get("SummaryType") not in SIN_RESUMEN:
        total = [col["SummaryType"]]
    g = col.get("GroupSummaryType")
    return [c for c in total if c not in SIN_RESUMEN], (None if g in SIN_RESUMEN else g)


def _resumen_de_campo(dups: list, campo, hay_grupos: bool = True) -> tuple:
    """(resumen elegido o None, frase de lo que se pierde o None, ¿se veía solo en el total o solo en los grupos?). `dups` = las columnas de DelPro que son
    este mismo campo (repetir una columna es cómo DelPro muestra dos resúmenes del mismo campo; acá una columna lleva uno solo).
    `hay_grupos`: ¿el informe de DelPro tenía alguna columna agrupada? Si no, el resumen «de grupo» no se muestra NUNCA: su 0 («suma») es el valor por defecto de
    la columna (1.450 de las 2.244 columnas de informes sin grupos del volcado real; en los que sí tienen grupos casi nunca es 0) y no una elección: se ignora."""
    totales, grupos = [], []
    for d in dups:
        t, g = _codigos(d)
        totales += [x for x in t if x not in totales]
        if hay_grupos and g is not None and g not in grupos:
            grupos.append(g)
    posibles = [c for c in totales + grupos if c in RESUMEN_DE_CODIGO and RESUMEN_DE_CODIGO[c] in informes_motor.resumenes_de(campo)]
    elegido = posibles[0] if posibles else None
    todos = totales + [g for g in grupos if g not in totales]
    if any(c != elegido for c in todos):
        tenia = " y ".join(dict.fromkeys(_nombre_resumen(c) for c in todos))
        if elegido is not None:
            frase = f"«{campo.etiqueta}»: en DelPro tenía {tenia}; acá cada columna lleva un solo resumen y se usa {_nombre_resumen(elegido)}"
        else:
            frase = f"«{campo.etiqueta}»: en DelPro tenía {tenia}, que acá no se puede calcular para ese campo"
        return (RESUMEN_DE_CODIGO[elegido] if elegido is not None else None), frase, False
    asimetria = hay_grupos and elegido is not None and bool(totales) != bool(grupos)
    return (RESUMEN_DE_CODIGO[elegido] if elegido is not None else None), None, asimetria


def _dif(tipo, gravedad, texto, detalle=None) -> dict:
    d = {"tipo": tipo, "gravedad": gravedad, "texto": texto}
    if detalle:
        d["detalle"] = detalle
    return d


def _aviso_de_filtro(origen, pend) -> dict:
    """Lo que no se pudo traer de un filtro. El texto es corto; cada término y su motivo van en `detalle` (la pantalla los muestra debajo)."""
    n = len(pend)
    cuerpo = "tiene una condición que no se pudo traer" if n == 1 else f"tiene {n} condiciones que no se pudieron traer"
    detalle = [f"{p['texto']} — {p['motivo']}" for p in pend[:12]]
    if n > 12:
        detalle.append(f"…y {n - 12} más.")
    return _dif("filtro", "contenido", f"{origen} {cuerpo}. Sin {'ella' if n == 1 else 'ellas'} este informe puede mostrar más animales que en DelPro.", detalle)


# El reloj del tambo en los filtros de DelPro: `Farm.HourOfDay` es `GetHour(Now())` y `Farm.DayOfWeek` es `GetDayOfWeek(DDMToday())` (su fórmula en `DDMReportItem`).
_RELOJ = re.compile(r"(?:^|\.)Farm\.(?:HourOfDay|DayOfWeek)$")


def _terminos_si_mira_el_reloj(texto, resolver) -> list:
    """Si un filtro de SERVIDOR pide, unido por «y» a lo demás, un día de la semana o una hora (un término que solo mira el reloj del tambo), devuelve TODOS sus términos escritos en palabras; si no, [].

    Un filtro así es el de una tarea programada, no el contenido del informe: «Separación de Vacas Mezcladas» (la separación automática) pide además una vaca posiblemente en rodeo equivocado, rodeo < 6,
    hembra y que no haya salido, y está puesto en informes de otra cosa (Producción, Velocidad de ordeño...). Se ignora ENTERO (decisión del usuario, 25/11/2026): dejar las otras condiciones y sacar solo
    las del reloj dejaba a «Producción» con 6 vacas en vez de 1.459 (copia del 20/11/2026). Un reloj metido en un «o» o en un «no» junto con un dato del animal no cuenta: queda como cualquier condición."""
    texto = str(texto)
    nodos = []
    try:
        nodos = [(n, texto) for n in _aplanar_y(analizar(texto))]
    except CriterioError:
        for parte in _partir_en_y(texto):                                   # un término ilegible no esconde a los demás (con un «o» de primer nivel no se parte)
            try:
                nodos += [(n, parte) for n in _aplanar_y(analizar(parte))]
            except CriterioError:
                nodos.append((None, parte))

    def solo_reloj(nodo) -> bool:
        props = []
        _props(nodo, props)
        return bool(props) and all(_RELOJ.search(_sin_calificador(p["path"])) for p in props)

    if not any(n is not None and solo_reloj(n) for n, _ in nodos):
        return []
    nombre_de = lambda p: _para_mostrar(resolver(p)[0])
    return [_corto(fuente) if n is None else _texto_de_termino(n, fuente, nombre_de) for n, fuente in nodos]


def _aviso_de_filtro_del_reloj(nombre, terminos) -> dict:
    """El aviso de un filtro del reloj que se ignoró entero. Es «contenido» (cambia qué animales aparecen: queda en la nota del informe y en sus mensajes programados) pero `aceptada`: no lo deja «parcial»."""
    detalle = terminos[:12] + ([f"…y {len(terminos) - 12} más."] if len(terminos) > 12 else [])
    texto = (f"Se ignoró el filtro «{nombre}» de DelPro, que depende del día y la hora: acá no se aplica ninguna de sus condiciones, "
             "así que pueden salir muchos más animales que en DelPro.")
    return dict(_dif("filtro", "contenido", texto, detalle), aceptada=True)


def _variantes(catalogo) -> dict:
    """{(campo de DelPro, sus parámetros): id del campo de acá} de las variantes del catálogo: un campo de DelPro con parámetro (el 2.º ordeño, la sesión 3...) son varios campos de acá, uno por valor."""
    return {(c.item, tuple(sorted(c.parametros))): c.id for c in catalogo.values() if getattr(c, "item", "")}


def _columnas_con_su_campo(datos, oid, catalogo) -> list:
    """Las columnas del informe. Una columna de un campo CON PARÁMETRO se vuelve la columna de la variante del catálogo que le corresponde (`item` pasa a ser el id de esa variante), así el resto de la
    traducción (repetidas, agrupación, orden, filtros) trata a «Flujo ayer, ordeño 1» y «ordeño 2» como los dos campos distintos que son. Si el catálogo no tiene ese valor del parámetro, la columna
    queda con el nombre de DelPro y cuenta entre los campos que faltan. Una columna de un campo que es otro campo del catálogo con otro nombre (`ALIAS_DE_ITEMS`: el `DIM` de la reproducción es
    `CurrentDIM`) pasa a ese campo."""
    cols = datos["columnas"].get(oid, [])
    parametros = datos.get("parametros")
    variantes = _variantes(catalogo) if parametros else None
    clases = datos.get("clases") or {}
    salida = []
    for c in cols:
        if c.get("FormulaPropia"):                # una columna que armó el tambo se calcula con SU fórmula, se llame como se llame (`_columnas_calculadas`)
            salida.append(c)
            continue
        # Un campo de DelPro que es otro campo del catálogo con otro nombre (la clase del ítem lo distingue de un homónimo): `ALIAS_DE_ITEMS`.
        clase = clases.get(c.get("ClaseItem"))
        alias = ALIAS_DE_ITEMS.get((c["item"], clase))
        if alias in catalogo:
            c = dict(c, item=alias)
        elif variantes:
            params = parametros.get(c.get("OID"))
            id_ = variantes.get((c["item"], tuple(sorted(params.items())))) if params else None
            if id_:
                c = dict(c, item=id_)
        # Un homónimo de OTRA clase no es ese campo (`Campo.clases`: el `Name` de un medicamento no es el nombre del animal): queda entre los que faltan, con su clase.
        campo = catalogo.get(c["item"])
        if campo is not None and campo.clases and clase and clase not in campo.clases:
            c = dict(c, item=f"{c['item']} ({clase})")
        salida.append(c)
    return salida


# ---- los campos calculados que se arman al traer un informe (tanda 6): las columnas propias del tambo («si… entonces…») y el promedio de leche entre fechas (`AvgDailyYieldDates`)
_CAMPO_PROMEDIO = "AvgDailyYieldDates"
_TICKS_POR_DIA = 864_000_000_000        # un día en «ticks» de .NET (100 ns): así guarda DelPro la fecha de un parámetro de columna
_PREFIJO_CALCULADO = re.compile(r"^Campo calculado «[^»]*»: ")


def _fecha_de_ticks(texto):
    """La fecha (AAAA-MM-DD) de un parámetro de fecha de una columna de DelPro, o None si no es un día entero que exista."""
    s = str(texto or "").strip()
    if not s.isascii() or not s.isdigit() or len(s) > 19:
        return None
    dias, resto = divmod(int(s), _TICKS_POR_DIA)
    if resto:
        return None
    try:
        return (datetime.date(1, 1, 1) + datetime.timedelta(days=dias)).isoformat()
    except OverflowError:
        return None


def _fecha_corta(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def _calculado_de_columna(c, parametros):
    """El campo calculado que puede reemplazar a una columna de DelPro que el catálogo no tiene: (clave, definición sin «id», None), o (None, None, motivo) si no se puede, o (None, None, None)
    si no es de las que se calculan."""
    if c["item"] == _CAMPO_PROMEDIO:
        p = parametros.get(c.get("OID")) or {}
        desde, hasta = _fecha_de_ticks(p.get("FromDate")), _fecha_de_ticks(p.get("ToDate"))
        if desde is None or hasta is None or desde > hasta:
            return None, None, "No se pudieron leer las fechas «desde» y «hasta» de esa columna."
        nombre = f"Leche prom. del {_fecha_corta(desde)}" if desde == hasta else f"Leche prom. {_fecha_corta(desde)} a {_fecha_corta(hasta)}"
        return ("promedio_leche", desde, hasta), {"etiqueta": nombre, "tipo": "promedio_leche", "desde": desde, "hasta": hasta}, None
    formula = c.get("FormulaPropia")
    if formula:
        return ("reglas", formula), {"etiqueta": c["item"], "tipo": "reglas", "formula": formula}, None
    return None, None, None


def _nombre_libre(nombre, usados) -> str:
    """Un nombre de campo calculado que entre en el compilador y no repita otro (dos columnas distintas de DelPro pueden llamarse igual)."""
    base = _limpio(nombre, informes_motor.ETIQUETA_MAX) or "Columna del tambo"
    candidato, n = base, 1
    while candidato.casefold() in usados:
        n += 1
        candidato = f"{base[:informes_motor.ETIQUETA_MAX - 4].rstrip()} ({n})"
    usados.add(candidato.casefold())
    return candidato


def _columnas_calculadas(cols, parametros, catalogo):
    """Las columnas que armó el tambo, y las que el catálogo no tiene pero se pueden calcular, pasan a ser campos calculados del informe, y el resto de la traducción (grupos, orden, resúmenes,
    filtros) las trata como a cualquier campo: (columnas, catálogo con esos campos, sus bloques, sus definiciones, {campo de DelPro: motivo} de las que no se pudieron)."""
    calculados, por_clave, motivos, nombres, salida = [], {}, {}, set(), []
    for c in cols:
        propia = bool(c.get("FormulaPropia"))
        if propia or c["item"] not in catalogo:
            clave, definicion, motivo = _calculado_de_columna(c, parametros)
            if clave is not None and clave not in por_clave:
                if len(calculados) >= informes_motor.CALCULADOS_MAX:
                    motivo = f"Un informe admite hasta {informes_motor.CALCULADOS_MAX} campos calculados."
                else:
                    definicion = dict({"id": f"calc_{len(calculados) + 1}"}, **definicion)
                    definicion["etiqueta"] = _nombre_libre(definicion["etiqueta"], nombres)
                    try:
                        informes_motor.compilar({"columnas": [{"campo": definicion["id"]}], "calculados": [definicion]}, campos=catalogo, herd=1)
                    except informes_motor.InformeError as e:
                        motivo = _PREFIJO_CALCULADO.sub("", str(e))
                    else:
                        calculados.append(definicion)
                        por_clave[clave] = definicion["id"]
            if clave in por_clave:
                c = dict(c, item=por_clave[clave])
            else:
                if propia and c["item"] in catalogo:                  # se llama como un campo de acá pero es otro dato: queda entre los que faltan
                    c = dict(c, item=f"{c['item']} (del tambo)")
                if motivo:
                    motivos.setdefault(c["item"], motivo)
        salida.append(c)
    if not calculados:
        return salida, catalogo, {}, calculados, motivos
    propios, bloques = informes_motor._calculados({"calculados": calculados}, catalogo)
    return salida, {**catalogo, **propios}, bloques, calculados, motivos


def _avisos_de_calculados(calculados, usados) -> list:
    """Lo que hay que saber de los campos calculados que se armaron (son datos, no cambian qué animales salen)."""
    avisos = []
    reglas = [c["etiqueta"] for c in calculados if c["tipo"] == "reglas" and c["id"] in usados]
    if reglas:
        una = len(reglas) == 1
        avisos.append(_dif("columna", "info", f"{'La columna' if una else 'Las columnas'} {_lista([f'«{n}»' for n in reglas])} {'se calcula' if una else 'se calculan'} con las reglas "
                                              f"«si… entonces…» que {'tiene' if una else 'tienen'} en DelPro, copiadas al traer el informe. Si cambian en DelPro, hay que volver a traerlo."))
    for c in calculados:
        if c["tipo"] == "promedio_leche" and c["id"] in usados:
            avisos.append(_dif("columna", "info", f"«{c['etiqueta']}»: promedio de la leche de cada animal entre las fechas que tenía la columna en DelPro ({_fecha_corta(c['desde'])} a "
                                                  f"{_fecha_corta(c['hasta'])}); las fechas se cambian editando el campo."))
    return avisos


def traducir_informe(datos, oid, catalogo=None, rebanos=None) -> dict:
    """Un informe de DelPro como definición de LactIA, más todo lo que no se pudo traer.

    {"oid", "nombre", "carpeta", "nivel", "del_tambo", "descripcion", "estado" (completo | parcial | no_disponible), "motivo" (si no_disponible),
     "definicion" (None si no_disponible), "columnas": {"traidas", "total"}, "diferencias": [{"tipo", "gravedad", "texto", "detalle"?}],
     "faltan": [campos de DelPro que el catálogo no tiene]}. Gravedad: «contenido» (cambia qué animales o qué totales), «columnas» (falta algo del diseño),
    «presentacion» (orden, colores) o «info». Una diferencia «contenido» o «columnas» deja el informe «parcial», salvo la `aceptada` (el filtro del reloj, que se
    ignora a propósito). `rebanos`: los rebaños de este tambo (un informe de otro rebaño de la base no se trae). `KeyError` si no es un informe."""
    catalogo = informes_catalogo.CATALOGO if catalogo is None else catalogo
    fila = datos["informes"].get(oid)
    if fila is None or _tipo(fila) != "informe":
        raise InformeNoEncontrado(oid)
    clase = datos["clases"].get(fila.get("ReportClass"), "")
    nombre = _limpio(fila.get("Name")) or "Informe de DelPro"
    salida = {"oid": oid, "nombre": nombre, "carpeta": _carpeta(datos, fila), "del_tambo": not fila.get("IsPredefined"),
              "nivel": CLASES_DE_ANIMAL.get(clase) or NOMBRES_DE_NIVEL.get(clase) or "Otro tipo",
              "descripcion": _limpio(fila.get("Description"), 300), "definicion": None, "diferencias": [], "faltan": [],
              "columnas": {"traidas": 0, "total": len(datos["columnas"].get(oid, []))}}
    if clase not in CLASES_DE_ANIMAL:
        salida.update(estado="no_disponible", motivo=f"Es un informe de {salida['nivel'].lower()}, no de animales: por ahora LactIA solo trae los informes de animales.")
        return salida
    herd = fila.get("Herd")
    if rebanos and isinstance(herd, int) and not isinstance(herd, bool) and herd > 0 and herd not in rebanos:
        salida.update(estado="no_disponible", motivo="Es un informe de otro tambo de esta base de datos (otro rebaño).")
        return salida

    base = catalogo                        # sin los campos calculados que se arman acá: es contra el que compila la definición final
    cols = _columnas_con_su_campo(datos, oid, catalogo)
    cols, catalogo, bloques_propios, calculados, motivos = _columnas_calculadas(cols, datos.get("parametros") or {}, base)
    faltan, difs = [], []

    def falta(nombre_campo):
        n = _limpio(nombre_campo, 60)
        if n and n not in faltan:
            faltan.append(n)

    # --- columnas
    elegidas, sin_campo, repetidas, de_mas = [], [], [], []
    for c in cols:
        item = c["item"]
        if item not in catalogo:
            sin_campo.append(item)
            falta(item)
        elif any(item == e["item"] for e in elegidas):
            repetidas.append(item)
        elif len(elegidas) >= informes_motor.COLUMNAS_MAX:
            de_mas.append(item)
        else:
            elegidas.append(c)
    if sin_campo:
        n = len(sin_campo)
        difs.append(_dif("columna", "columnas", (f"No se trajo 1 columna porque ese campo todavía no existe acá: {_lista_de_campos(sin_campo)}." if n == 1 else
                                                  f"No se trajeron {n} columnas porque esos campos todavía no existen acá: {_lista_de_campos(sin_campo)}.")))
    for item, motivo in motivos.items():
        difs.append(_dif("columna", "columnas", f"La columna «{_nombre_de_campo(item)}» de DelPro no se pudo calcular: {motivo}"))
    if de_mas:
        difs.append(_dif("columna", "columnas", f"Un informe admite hasta {informes_motor.COLUMNAS_MAX} columnas: no se trajeron {_lista_de_campos(de_mas)}."))
    salida["columnas"]["traidas"] = len(elegidas)
    salida["faltan"] = faltan
    if not elegidas:
        salida.update(estado="no_disponible", diferencias=difs,
                      motivo=("Ninguna de sus columnas existe todavía acá" + (f" ({_lista_de_campos(sin_campo)})" if sin_campo else "") + "."
                              if cols else "No tiene columnas."))
        return salida
    usados = {e["item"] for e in elegidas}
    etiqueta = lambda campo_id: catalogo[campo_id].etiqueta

    # --- agrupar
    agrupar = []
    for c in sorted((c for c in cols if (c.get("GroupIndex") if c.get("GroupIndex") is not None else -1) >= 0), key=lambda c: c["GroupIndex"]):
        item = c["item"]
        if item not in catalogo:
            difs.append(_dif("agrupacion", "columnas", f"Agrupaba por «{_nombre_de_campo(item)}», que todavía no existe acá."))
        elif not catalogo[item].agrupable:
            difs.append(_dif("agrupacion", "columnas", f"Agrupaba por «{etiqueta(item)}»: acá no se puede agrupar por ese campo (tiene demasiados valores distintos)."))
        elif item in agrupar:
            continue
        elif len(agrupar) >= informes_motor.AGRUPAR_MAX:
            difs.append(_dif("agrupacion", "columnas", f"Agrupaba en más de {informes_motor.AGRUPAR_MAX} niveles: acá se trae hasta el segundo; falta «{etiqueta(item)}»."))
        else:
            agrupar.append(item)
            if c.get("SortDirection") == 2:
                difs.append(_dif("orden", "presentacion", f"Los grupos de «{etiqueta(item)}» se ordenaban de mayor a menor; acá salen de menor a mayor."))

    # --- orden de la lista: acá hay una sola columna de orden
    claves = sorted((c for c in cols if c.get("SortDirection") in (1, 2) and (c.get("SortIndex") if c.get("SortIndex") is not None else -1) >= 0
                     and (c.get("GroupIndex") if c.get("GroupIndex") is not None else -1) < 0), key=lambda c: c["SortIndex"])
    orden = None
    if claves:
        primera = claves[0]
        if primera["item"] in usados:
            orden = {"campo": primera["item"], "dir": 1 if primera["SortDirection"] == 1 else -1}
        else:
            difs.append(_dif("orden", "presentacion", f"Ordenaba por «{_nombre_de_campo(primera['item'])}», que no se trajo: acá la lista sale ordenada por la primera columna."))
        resto = [c["item"] for c in claves[1:]]
        if resto:
            difs.append(_dif("orden", "presentacion", f"También ordenaba por {_lista_de_campos(resto)}: acá se puede ordenar por una sola columna."))

    # --- resúmenes por columna (una columna repetida es un resumen más del mismo campo)
    columnas_def, perdidos, asimetria = [], [], False
    hay_grupos = any((c.get("GroupIndex") if c.get("GroupIndex") is not None else -1) >= 0 for c in cols)       # de cualquier campo, se lo traiga o no
    for e in elegidas:
        campo, col_def = catalogo[e["item"]], {"campo": e["item"]}
        resumen, frase, asim = _resumen_de_campo([c for c in cols if c["item"] == e["item"]], campo, hay_grupos)
        if resumen:
            col_def["resumen"] = resumen
        if frase:
            perdidos.append(frase)
        asimetria = asimetria or asim
        columnas_def.append(col_def)
    if repetidas and not perdidos:
        n = len(set(repetidas))
        difs.append(_dif("columna", "info", f"{'Estaba repetida' if n == 1 else 'Estaban repetidas'} y se trajo una sola vez: {_lista_de_campos(dict.fromkeys(repetidas))}."))
    if perdidos:
        texto = ("No se pudo traer igual un resumen: " + "; ".join(perdidos) + "." if len(perdidos) <= 2
                 else f"En {len(perdidos)} columnas el resumen no se pudo traer igual que en DelPro.")
        difs.append(_dif("resumen", "columnas", texto, [p + "." for p in perdidos]))
    if asimetria:
        difs.append(_dif("resumen", "info", "En DelPro algunos resúmenes se veían solo en el total o solo en los grupos; acá se ven en los dos."))

    # --- filtros: el de la lista (grilla; DelPro lo evalúa en memoria), el propio de cada columna si no hay de lista, y el de servidor (SQL)
    condiciones, maximo = [], informes_motor.CONDICIONES_MAX
    por_columna = dict(((c["OID"], c) for c in cols))
    resolver_grilla = resolver_por_columnas(cols, catalogo)
    fuentes = []
    if str(fila.get("CustomFilter") or "").strip():
        fuentes.append(("El filtro de la lista de DelPro (el de las columnas)", fila["CustomFilter"], resolver_grilla, True))
    else:
        for c in cols:
            if str(c.get("FilterString") or "").strip():
                fuentes.append((f"El filtro de la columna «{_nombre_de_campo(c['item'])}» de DelPro", str(c["FilterString"]).replace("[{0}]", f"[C{c['OID']}]"), resolver_grilla, True))
    sf, del_reloj = datos["filtros"].get(fila.get("ServerFilter")), []
    if sf and sf.get("texto"):
        nombre_filtro = _limpio(sf.get("nombre"), 60) or "sin nombre"
        # Un informe que se llama como su filtro es el de esa tarea (el de la separación misma): ahí las condiciones son el contenido y no se ignoran.
        if _sin_tildes(nombre) != _sin_tildes(nombre_filtro):
            del_reloj = _terminos_si_mira_el_reloj(sf["texto"], resolver_por_nombre(catalogo))
        if not del_reloj:                                                       # uno que mira el reloj se ignora entero (y se avisa, abajo)
            fuentes.append((f"El filtro «{nombre_filtro}» de DelPro", sf["texto"], resolver_por_nombre(catalogo), False))
    bloques = {**informes_catalogo.BLOQUES, **bloques_propios} if bloques_propios else None
    for origen, texto, resolver, en_memoria in fuentes:
        cs, pend = condiciones_de(texto, resolver, catalogo, maximo, previas=condiciones, en_memoria=en_memoria, bloques=bloques)
        condiciones += cs
        if pend:
            difs.append(_aviso_de_filtro(origen, pend))
            for p in pend:
                for f in p["campos"]:
                    falta(f)
    if del_reloj:
        difs.append(_aviso_de_filtro_del_reloj(nombre_filtro, del_reloj))

    # --- alcance: DelPro puede mirar TODOS los rebaños de la base; acá siempre es el de este tambo. Es lo que el tambo quiere (no ver los animales de los otros tambos
    # de la base) y el caso habitual (26 de 58 informes de animales del tambo), así que es un dato («info») y no vuelve «parcial» al informe.
    if herd == 0:
        difs.append(_dif("alcance", "info", "En DelPro este informe mira todos los rebaños de la base de datos (también los animales de otros tambos). "
                         "Acá solo salen los animales de este tambo, así que los totales pueden ser menores que los de DelPro."))
    if fila.get("IncludeCulledAndExitedAnimals"):
        # Acá «incluir descartados» suma a los que se fueron de ESTE tambo (`rebano.filtro_del_animal`: sin rodeo, el de su último registro diario; en las copias del 20/11/2026 todos los salidos con número
        # tienen alguno, terneras y recría incluidas). No se comparó con DelPro cuáles pone él; el usuario decidió (30/11/2026) darlos por completos, así que queda como dato.
        difs.append(_dif("alcance", "info", "En DelPro este informe incluía también los animales descartados y los que ya salieron del tambo; acá se suman los que se fueron de este tambo "
                         "(se los ubica por su último rodeo). No se comparó con DelPro que sean los mismos."))
    if fila.get("ConColores"):
        difs.append(_dif("formato", "presentacion", "En DelPro este informe pintaba celdas con reglas de color; acá no se traen."))

    definicion = {"columnas": columnas_def, "incluir_descartados": bool(fila.get("IncludeCulledAndExitedAnimals"))}
    if agrupar:
        definicion["agrupar_por"] = agrupar
    if condiciones:
        definicion["condiciones"] = condiciones
    if orden:
        definicion["orden"] = orden
    comparadas = [c["campo"] for c in informes_motor.hojas_de_condiciones({"condiciones": condiciones})]       # también las de adentro de los grupos «o»
    en_uso = {c["campo"] for c in columnas_def} | set(agrupar) | set(comparadas)
    if any(c["id"] in en_uso for c in calculados):
        definicion["calculados"] = [c for c in calculados if c["id"] in en_uso]
        difs += _avisos_de_calculados(calculados, en_uso)
    try:
        informes_motor.compilar(definicion, campos=base, herd=1)
    except informes_motor.InformeError as e:            # no debería pasar: cada pieza se validó. Si pasa, no se ofrece un informe que no corre.
        salida.update(estado="no_disponible", diferencias=difs, motivo=f"No se pudo armar el informe: {e}")
        return salida
    sin_verificar = [catalogo[c].etiqueta for c in dict.fromkeys([c["campo"] for c in columnas_def] + agrupar + comparadas) if not catalogo[c].verificado]
    if sin_verificar:
        difs.append(_dif("verificacion", "info", "Incluye campos que todavía no se compararon con DelPro (⚠): " + ", ".join(sin_verificar) + ". Sus valores pueden diferir."))
    salida.update(definicion=definicion, diferencias=difs, faltan=faltan,
                  estado="parcial" if any(d["gravedad"] in ("contenido", "columnas") and not d.get("aceptada") for d in difs) else "completo")
    return salida


# ================================================================================================ el listado

def _informe_ilegible(datos, oid, fila) -> dict:
    """Lo que se muestra de un informe que no se pudo traducir por un error inesperado: no se cae la lista por uno solo."""
    return {"oid": oid, "nombre": _limpio(fila.get("Name")) or "Informe de DelPro", "carpeta": _carpeta(datos, fila), "del_tambo": not fila.get("IsPredefined"),
            "nivel": "Otro tipo", "descripcion": "", "estado": "no_disponible", "motivo": "No se pudo leer este informe de DelPro.", "definicion": None,
            "diferencias": [], "faltan": [], "columnas": {"traidas": 0, "total": 0}}


def listar(datos, solo_tambo=False, catalogo=None, rebanos=None) -> dict:
    """Todos los informes de DelPro (menos las carpetas, los fijos y los ocultos) con su estado de importación, y los campos que más faltan (de los informes de animales)."""
    catalogo = informes_catalogo.CATALOGO if catalogo is None else catalogo
    items, cuenta, faltantes = [], {"completo": 0, "parcial": 0, "no_disponible": 0}, {}
    for oid, fila in datos["informes"].items():
        if _tipo(fila) != "informe" or fila.get("IsHidden") or (solo_tambo and fila.get("IsPredefined")):
            continue
        try:
            t = traducir_informe(datos, oid, catalogo, rebanos)
        except Exception as exc:  # noqa: BLE001 -- un informe raro de DelPro no tumba la lista de los demás
            log.warning("informe de DelPro %s: no se pudo traducir (%s)", oid, type(exc).__name__)
            t = _informe_ilegible(datos, oid, fila)
        cuenta[t["estado"]] += 1
        for f in t["faltan"]:
            faltantes[f] = faltantes.get(f, 0) + 1
        items.append({"oid": oid, "nombre": t["nombre"], "carpeta": t["carpeta"], "nivel": t["nivel"], "del_tambo": t["del_tambo"],
                      "estado": t["estado"], "motivo": t.get("motivo", ""), "columnas": t["columnas"], "descripcion": t["descripcion"],
                      # «filtro sin traer: puede mostrar MÁS animales»: solo un filtro.
                      "filtro_sin_traer": any(d["tipo"] == "filtro" and d["gravedad"] == "contenido" for d in t["diferencias"]), "n_diferencias": len(t["diferencias"]),
                      # lo que le falta al catálogo para ESTE informe: con eso la pantalla calcula qué le falta a los que se eligieron
                      "faltan": list(t["faltan"])})
    items.sort(key=lambda i: (ORDEN_DE_ESTADO[i["estado"]], not i["del_tambo"], i["nombre"].casefold()))
    top = sorted(faltantes.items(), key=lambda kv: (-kv[1], kv[0].casefold()))[:FALTANTES_TOP]
    return {"informes": items, "cuenta": cuenta, "faltantes": [{"campo": k, "informes": v, "nombre": NOMBRE_EN_DELPRO.get(k)} for k, v in top]}


# ================================================================================================ traer varios de una vez

TRAER_MAX = 200                                  # cuántos informes se traen en un pedido (un tambo tiene unas decenas)
ORIGEN_TITULO = "Traído de DelPro"


def origen_de(t):
    """La «nota de origen» de un informe traído: las diferencias que cambian QUÉ animales aparecen (un filtro que no se trajo, los animales descartados...), o None si no hay ninguna.
    Es lo que `informes_guardados` recuerda con el informe, para avisarlo al reabrirlo, al programar su envío y en cada mensaje."""
    avisos = [d["texto"] for d in t.get("diferencias", []) if d.get("gravedad") == "contenido"]
    if not avisos:
        return None
    return {"titulo": ORIGEN_TITULO, "sub": "«" + str(t.get("nombre") or "") + "»" + (" · " + str(t["carpeta"]) if t.get("carpeta") else ""), "avisos": avisos}


def traer_varios(datos, oids, guardar, catalogo=None, rebanos=None) -> list:
    """Traduce y GUARDA varios informes de DelPro, uno por uno, y dice qué pasó con cada uno: [{"oid", "nombre", "estado", "id"? , "motivo"?}].

    `guardar(nombre, definicion, origen)` -> ("traido", id) o ("ya_estaba", None): lo pone quien llama (acá no se sabe dónde se guarda). Estados: traido, ya_estaba, no_se_puede
    (con su motivo), no_existe y error. **No ejecuta nada contra la base**: solo traduce y guarda la definición. Un informe que falla no frena a los demás, y de un error nunca se
    devuelve el texto (puede traer datos de la base o una clave)."""
    salida, vistos = [], set()
    for oid in oids:
        if oid in vistos:
            continue
        vistos.add(oid)
        try:
            t = traducir_informe(datos, oid, catalogo, rebanos)
        except InformeNoEncontrado:
            salida.append({"oid": oid, "nombre": "", "estado": "no_existe"})
            continue
        except Exception as exc:  # noqa: BLE001 -- un informe raro de DelPro no frena a los otros
            log.warning("informe de DelPro %s: no se pudo traducir para traerlo (%s)", oid, type(exc).__name__)
            salida.append({"oid": oid, "nombre": "", "estado": "error", "motivo": "No se pudo leer este informe de DelPro."})
            continue
        if t["definicion"] is None:
            salida.append({"oid": oid, "nombre": t["nombre"], "estado": "no_se_puede", "motivo": t.get("motivo") or "Este informe no se puede traer todavía."})
            continue
        try:
            estado, id_ = guardar(t["nombre"], t["definicion"], origen_de(t))
        except Exception as exc:  # noqa: BLE001
            log.warning("informe de DelPro %s: no se pudo guardar (%s)", oid, type(exc).__name__)
            salida.append({"oid": oid, "nombre": t["nombre"], "estado": "error", "motivo": "No se pudo guardar este informe."})
            continue
        fila = {"oid": oid, "nombre": t["nombre"], "estado": estado}
        if id_ is not None:
            fila["id"] = id_
        salida.append(fila)
    return salida
