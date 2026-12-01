"""Catálogo de campos de los informes personalizables (nivel «Animal»).

Cada campo es una pieza ya VERIFICADA de lo que DelPro muestra: lo que no se compara contra un informe de DelPro del mismo
momento no entra acá. Los identificadores siguen al `Name` que DelPro usa en `DDMReportItem` (`CurrentDIM`,
`CurrentLactationNumber`...): así más adelante se podrán importar los informes que el tambo ya tiene armados.

Un campo apunta a un BLOQUE de datos: un LEFT JOIN a una subconsulta ya agregada por animal. La consulta solo une los bloques que
las columnas pedidas necesitan, así un informe de pocas columnas es barato. Ver `informes_motor.compilar`.

El usuario nunca escribe SQL: elige campos de esta lista cerrada.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Campo:
    id: str                   # estable: lo guardan los informes
    etiqueta: str             # en español, como lo llama DelPro
    categoria: str            # el árbol de campos
    tipo: str                 # 'num' | 'txt' | 'fecha'
    expr: str                 # expresión SQL sobre los alias del núcleo y del bloque
    bloque: str = ""          # bloque de datos que necesita ('' = el núcleo, siempre disponible)
    unidad: str = ""
    decimales: int = 0
    resumenes: tuple = ()     # resúmenes admitidos por columna (Fase 2)
    verificado: bool = True   # False = definido por lectura de DelPro pero SIN comparar contra un informe suyo del mismo momento
    nota: str = ""            # cómo se verificó, o qué falta
    agrupable: bool = False   # se puede agrupar por este campo: pocas categorías (rodeo, lactancia, estado), no un valor continuo
    bloques: tuple = ()       # bloques ADEMÁS de `bloque` (un campo calculado usa los de todos los campos de su fórmula)
    orden_expr: str = ""      # cómo se ORDENA, si no es la misma expresión con la que se muestra (el Número sale como texto y se ordena como número)
    valores: tuple = ()       # un campo de texto CERRADO (el estado de la reproducción): los únicos valores posibles. La IA los ve y se le rechaza otro
    tabla: str = ""           # una tabla de DelPro que no tienen todos los tambos (la cámara de condición corporal): el campo solo se ofrece donde existe
    equivale: tuple = ()      # de un campo de texto: ((lo que escribe DelPro en un filtro, valor de acá), ...). DelPro compara con el código («Sex = '2'») o con el nombre
                              # en inglés de una enumeración («LatestPregCheckResult In ('Uncertain', 'Negative')»); el importador lo traduce con esta tabla (en uno sin lista cerrada, solo esos)
    item: str = ""            # el `Name` de DelPro cuando este campo es UNA VARIANTE de un campo con parámetro (id `CMSTakeOffFlowYesterday_2`, item `CMSTakeOffFlowYesterday`); vacío = el id es el `Name`
    parametros: tuple = ()    # lo que fija esa variante, como lo guarda DelPro en `AbstractSetting` (un `ReportItemParameter` por columna): (("MilkingNumber", "2"),). El importador elige la variante
                              # cuyo (item, parámetros) coincide con la columna de DelPro
    clases: tuple = ()        # las clases de DelPro en las que ese nombre es ESTE dato (`Name` también es el de un medicamento o una mesa de alimento): una columna de otra clase no es este campo.
                              # Vacío = cualquiera
    valores_comunes: bool = False     # sus `valores` son palabras de todos los días («Vaca», «Vaquillona»): que aparezcan en un pedido a la IA no quiere decir que falte una condición


@dataclass(frozen=True)
class Bloque:
    id: str
    join: str                 # un LEFT JOIN completo; usa el alias `b` de BasicAnimal
    requiere: tuple = ()      # bloques que tienen que ir antes (los usa por su alias)


# El núcleo del animal: el grupo (rodeo de HOY, que es lo que usa el informe de DelPro: ver CLAUDE.md, «Los DOS criterios de
# rodeo»). `AnimalGroup` y `AbstractGroup` comparten OID.
BLOQUES_NUCLEO = {
    "grupo": Bloque("grupo", "LEFT JOIN AnimalGroup g ON g.OID = b.[Group] "
                             "LEFT JOIN AbstractGroup ag ON ag.OID = g.OID AND ag.GCRecord IS NULL"),
}

# `@HOY` = el «hoy» de los datos (ver informes_motor.compilar). Las ventanas «últimos 7 días» son [hoy-7, hoy), como el
# `Last7Days() ... < DDMToday()` de DelPro.
BLOQUES: dict = {
    # Estado reproductivo y lactancia actual: una fila por animal.
    "repro": Bloque("repro", "LEFT JOIN AnimalReproductionInfo r ON r.Animal = b.OID AND r.GCRecord IS NULL"),
    # Promedio de los 7 días anteriores: solo días con leche y con el dato válido (IsYieldValid), igual que DelPro.
    "prom7": Bloque("prom7",
                    "LEFT JOIN (SELECT d.BasicAnimal AS animal, AVG(d.TotalYield) AS prom7 FROM AnimalDaily d "
                    "WHERE d.GCRecord IS NULL AND d.Date >= DATEADD(day, -7, @HOY) AND d.Date < @HOY "
                    "AND d.TotalYield > 0 AND d.IsYieldValid = 1 GROUP BY d.BasicAnimal) p7 ON p7.animal = b.OID"),
    # Fecha del último parto: el último evento de parto, que DelPro guarda en su índice por animal (Animal.LatestHistoryIndex.Calving.EventDate). Antes se calculaba agrupando TODOS los
    # eventos de parto de la base (`MAX(...) GROUP BY`): en un SQL Express con poca memoria quedaba esperando el permiso de memoria por minutos, y era lo único pesado del catálogo.
    # Medido en la copia local (30/07/2026): el índice coincide con ese máximo en 1.772 de 1.772 animales con parto, sin ninguna diferencia.
    "parto": Bloque("parto", "LEFT JOIN AbstractAnimalEvent pa ON pa.OID = ix.Calving AND pa.GCRecord IS NULL", requiere=("indice",)),
    # La lactancia ANTERIOR a la actual (pico y días al pico).
    "lactprev": Bloque("lactprev",
                       "LEFT JOIN AnimalLactationSummary sp ON sp.Animal = b.OID AND sp.GCRecord IS NULL "
                       "AND sp.LactationNumber = r.LactationNumber - 1", requiere=("repro",)),
    # El índice de ÚLTIMOS EVENTOS de cada animal: DelPro guarda ahí, por tipo de evento, cuál fue el último (`Animal.LatestHistoryIndex.<Evento>`). Es de donde salen sus campos
    # «última inseminación» y «último aborto». Medido en la copia local (30/07/2026): el índice de inseminación se REINICIA con cada parto (queda vacío en 165 de 165 vacas cuya última
    # inseminación es anterior al último parto) y el de aborto y el de parto coinciden con el máximo de sus eventos en el 100 %.
    "indice": Bloque("indice", "LEFT JOIN AnimalLatestHistoryIndex ix ON ix.Animal = b.OID AND ix.GCRecord IS NULL"),
    "ult_insem": Bloque("ult_insem", "LEFT JOIN AbstractAnimalEvent ei ON ei.OID = ix.Insemination AND ei.GCRecord IS NULL", requiere=("indice",)),
    "ult_aborto": Bloque("ult_aborto", "LEFT JOIN AbstractAnimalEvent ea ON ea.OID = ix.Abortion AND ea.GCRecord IS NULL", requiere=("indice",)),
    "insem_efectiva": Bloque("insem_efectiva", "LEFT JOIN AbstractAnimalEvent ee ON ee.OID = ix.EffectiveInsemination AND ee.GCRecord IS NULL", requiere=("indice",)),
    # Los días de gestación (código 10) y de secado (código 7) que el tambo tiene configurados en DelPro (`ReproductionSetting`, ver `parametros.py`): no se escriben a mano acá.
    # Y los de «atención» (códigos 13 y 14: aviso previo al control de gestación y atención antes del secado, con su casilla de activo), que DelPro lee como `Farm.PregCheckBeforeAttention` y `Farm.DryOffBeforeAttention`.
    "ajustes": Bloque("ajustes", "LEFT JOIN (SELECT MAX(CASE WHEN Parameter = 10 THEN ValueInDays END) AS gest, MAX(CASE WHEN Parameter = 7 THEN ValueInDays END) AS secado, "
                                 "MAX(CASE WHEN Parameter = 13 THEN ValueInDays END) AS aviso_diag, MAX(CASE WHEN Parameter = 13 THEN CAST(Active AS int) END) AS aviso_diag_act, "
                                 "MAX(CASE WHEN Parameter = 14 THEN ValueInDays END) AS aviso_secado, MAX(CASE WHEN Parameter = 14 THEN CAST(Active AS int) END) AS aviso_secado_act, "
                                 # los plazos del celo, la espera voluntaria, la ración preparto y el parto (30/11/2026; códigos del mapa de `parametros.py`)
                                 "MAX(CASE WHEN Parameter = 9 THEN ValueInDays END) AS ciclo, MAX(CASE WHEN Parameter = 0 THEN ValueInDays END) AS pev_novillas, "
                                 "MAX(CASE WHEN Parameter = 2 THEN ValueInDays END) AS pev_vacas, "
                                 "MAX(CASE WHEN Parameter = 11 THEN ValueInDays END) AS celo_antes, MAX(CASE WHEN Parameter = 11 THEN CAST(Active AS int) END) AS celo_antes_act, "
                                 "MAX(CASE WHEN Parameter = 12 THEN ValueInDays END) AS celo_despues, "
                                 "MAX(CASE WHEN Parameter = 8 THEN ValueInDays END) AS preparto, MAX(CASE WHEN Parameter = 8 THEN CAST(Active AS int) END) AS preparto_act, "
                                 "MAX(CASE WHEN Parameter = 15 THEN ValueInDays END) AS aviso_preparto, MAX(CASE WHEN Parameter = 15 THEN CAST(Active AS int) END) AS aviso_preparto_act, "
                                 "MAX(CASE WHEN Parameter = 16 THEN ValueInDays END) AS aviso_parto, MAX(CASE WHEN Parameter = 16 THEN CAST(Active AS int) END) AS aviso_parto_act "
                                 "FROM ReproductionSetting WHERE GCRecord IS NULL) rs ON 1 = 1"),
    # El historial del animal (`HistoryAnimal`: una fila por animal, `ReferenceId` = el OID del animal, sin repetidos). Las tablas del historial (`HistoryAnimalLactationInfo`...) cuelgan de ESTE OID, que
    # NO es el del animal en 2.344 de los 11.548 históricos de la base del 20/11/2026 (71 de las 3.708 vacas con lactancia): unir con `b.OID` leía la lactancia de OTRO animal (medido en esas 71 vacas: el
    # inicio de la lactancia en curso coincide en 71 de 71 uniendo por el historial y en 0 de 71 uniendo por `b.OID`, que además no trae ninguna fila en 39). DelPro lo hace igual
    # (`dbo.GetTotalYieldInLactation`: `HistoryAnimal WHERE ReferenceID = animal`).
    "historia": Bloque("historia", "LEFT JOIN HistoryAnimal ha ON ha.ReferenceId = b.OID"),
    # Cuántas inseminaciones lleva la lactancia en curso: el resumen de lactancia que DelPro guarda por animal (`HistoryAnimalLactationInfo.InsemCount`).
    "insem_lact": Bloque("insem_lact", "LEFT JOIN HistoryAnimalLactationInfo hl ON hl.Animal = ha.OID AND hl.LactationNumber = r.LactationNumber", requiere=("repro", "historia")),
}

_GEN = "Generalidades de animal"
_ORD = "Ordeño"
_REP = "Reproducción"

# Un «sí/no» de DelPro es un texto con la lista cerrada («No», «Sí»): se agrupa, se cuenta, sale en el Excel y en el mensaje sin tocar nada más, y la IA y el importador de DelPro
# ya saben qué valores admite (los filtros de DelPro dicen `IsPregnant = True`). Una columna que falta (un animal sin reproducción) es «No», como en DelPro.
SI_NO = ("No", "Sí")


def _si_no(condicion: str) -> str:
    return f"CASE WHEN {condicion} THEN 'Sí' ELSE 'No' END"


# El estado de la reproducción como lo muestra DelPro: su campo `CurrentReproductionStatus` es `ReproductionInfo.BreedingState` (`DDMReportItem.Expression`), un código que DelPro mismo mantiene. No se deduce de
# los bits (IsPregnant, IsInseminated...): una ternera, una vaquillona y una fresca tienen los tres en 0 y salían todas como «Abierta». (código, nombre acá, nombre en la enumeración `ReproductionStatus` de
# DelPro; vacío = no se vio escrito en la base). La evidencia de cada código está en la nota del campo y en CLAUDE.md.
_ESTADOS_REPRO = ((1, "Ternera", ""), (2, "Vaquillona", "Heifer"), (3, "Fresca", "Fresh"), (4, "Inseminada", "Bred"), (5, "Abierta", "Open"), (6, "Preñada", "Pregnant"), (7, "Seca", "Dry"),
                  (8, "Dada de baja", ""))
_ESTADO_REPRO = "CASE r.BreedingState " + " ".join(f"WHEN {codigo} THEN '{nombre}'" for codigo, nombre, _ in _ESTADOS_REPRO) + " END"
# Los filtros de DelPro escriben el código («'1'») o el nombre de la enumeración («'Fresh'», «##Enum#...ReproductionStatus,Open#»)
_EQUIVALE_ESTADO_REPRO = tuple((str(codigo), nombre) for codigo, nombre, _ in _ESTADOS_REPRO) + tuple((delpro, nombre) for _, nombre, delpro in _ESTADOS_REPRO if delpro)


# El parto esperado: la inseminación efectiva más los días de gestación del tambo, solo de una vaca preñada y con una inseminación posterior a su último parto (una anterior es un dato
# viejo que quedó colgado). Es lo mismo que hacen «Partos y secados» y la proyección (`partos_secados.py`, `proyeccion.py`).
_PRENEZ_VIGENTE = "r.IsPregnant = 1 AND ee.DateAndTime IS NOT NULL AND (r.LastLactationChangeDate IS NULL OR ee.DateAndTime > r.LastLactationChangeDate)"
# La fórmula de DelPro (`DDMReportItem.Expression`): el parto esperado es de un animal que NO salió (`IsNull(Animal.ExitDate)`), está preñado y tiene inseminación efectiva; el secado esperado,
# solo de una vaca que ya parió (`Animal.Type != 'Heifer'`: en la base todo animal con lactancia es del tipo vaca y ninguno sin lactancia) y que todavía no se secó
# (`IsNull(LastDryOffDate)`: el índice de DelPro guarda el último secado y lo reinicia con cada parto; 0 de las 1.873 vacas en ordeño lo tienen).
_PARTO_ESPERADO = f"CASE WHEN b.ExitDate IS NULL AND {_PRENEZ_VIGENTE} THEN DATEADD(day, ISNULL(rs.gest, 280), ee.DateAndTime) END"
_SECADO_ESPERADO = f"CASE WHEN r.LactationNumber >= 1 AND ix.DryOff IS NULL THEN DATEADD(day, -ISNULL(rs.secado, 50), {_PARTO_ESPERADO}) END"
_ADEMAS_PARTO = ("insem_efectiva", "ajustes")                 # además del bloque `repro`, que es el principal de estos campos
_ADEMAS_SECADO = _ADEMAS_PARTO + ("indice",)
# Los días desde el último celo de DelPro: de una preñada, desde la inseminación efectiva; vacío si salió del tambo.
_DIAS_DESDE_CELO = ("CASE WHEN b.ExitDate IS NULL THEN CASE WHEN r.IsPregnant = 1 THEN DATEDIFF(day, ee.DateAndTime, @HOY) WHEN eh.DateAndTime IS NOT NULL "
                    "THEN DATEDIFF(day, CAST(eh.DateAndTime AS date), @HOY) END END")
# Los campos de DelPro que leen los plazos de la finca (`Animal.Group.Herd.Farm.…`) no se cumplen en un animal sin rodeo (en DelPro la finca queda vacía): `b.[Group] IS NOT NULL`.
# La ventana de celo: los días desde «último celo menos la atención previa», módulo el ciclo, dentro de la atención previa más la posterior. El módulo se toma dos veces por los negativos.
_VENTANA_DE_CELO = ("b.[Group] IS NOT NULL AND r.BreedingState <> 6 AND r.IsHeatReported = 1 AND eh.DateAndTime IS NOT NULL AND "
                    "((DATEDIFF(day, DATEADD(day, -rs.celo_antes, CAST(eh.DateAndTime AS date)), @HOY) % NULLIF(rs.ciclo, 0)) + rs.ciclo) % NULLIF(rs.ciclo, 0) <= rs.celo_antes + rs.celo_despues")
# La ración extra preparto: tantos días antes del parto esperado como diga el tambo, si ese plazo está activo y todavía no empezó (el índice de DelPro no tiene un evento de preparto).
_FECHA_PREPARTO = f"CASE WHEN b.[Group] IS NOT NULL AND rs.preparto_act = 1 AND ebu.DateAndTime IS NULL THEN DATEADD(day, -rs.preparto, {_PARTO_ESPERADO}) END"
_ADEMAS_PREPARTO = _ADEMAS_PARTO + ("ult_preparto",)


def _bloque_promedio(n: int) -> Bloque:
    """El promedio de los `n` días anteriores a «Calcular al»: igual que el de 7 días (solo días con leche y con el total válido), con otra ventana."""
    return Bloque(f"prom{n}", f"LEFT JOIN (SELECT d.BasicAnimal AS animal, AVG(d.TotalYield) AS prom{n} FROM AnimalDaily d "
                              f"WHERE d.GCRecord IS NULL AND d.Date >= DATEADD(day, -{n}, @HOY) AND d.Date < @HOY "
                              f"AND d.TotalYield > 0 AND d.IsYieldValid = 1 GROUP BY d.BasicAnimal) p{n} ON p{n}.animal = b.OID")


# Tanda 2. Costo medido con la base real (muestra de 600 animales): el último recuento de células, 3.600 lecturas y 72 ms; los punteros del índice, nada más que un join por clave.
# El último «corte» de la puerta de separación y el último diagnóstico recorren 80 y 340 páginas de eventos por animal: no entraron.
BLOQUES.update({b.id: b for b in (_bloque_promedio(n) for n in (14, 21, 30))})
BLOQUES.update({
    "ult_control": Bloque("ult_control", "LEFT JOIN AbstractAnimalEvent ep ON ep.OID = ix.PregCheck AND ep.GCRecord IS NULL", requiere=("indice",)),
    "ult_descarte": Bloque("ult_descarte", "LEFT JOIN AbstractAnimalEvent ed ON ed.OID = ix.CullDecision AND ed.GCRecord IS NULL", requiere=("indice",)),
    # La leche de UN día: `AnimalDaily` tiene una fila por animal y día (medido: 1.667, 1.680 y 1.665 filas para 1.667, 1.680 y 1.665 animales), así que se une directo.
    "leche_ayer": Bloque("leche_ayer", "LEFT JOIN AnimalDaily ly ON ly.BasicAnimal = b.OID AND ly.GCRecord IS NULL AND ly.Date = DATEADD(day, -1, @HOY)"),
    "leche_hoy": Bloque("leche_hoy", "LEFT JOIN AnimalDaily lh ON lh.BasicAnimal = b.OID AND lh.GCRecord IS NULL AND lh.Date = @HOY"),
    # El ÚLTIMO control lechero que trae cada parámetro (recuento, grasa, proteína, rendimiento), con SU fecha: un control puede traer solo el rendimiento (medido en la copia local: el
    # último control de 26 de 600 vacas no tiene recuento ni grasa) y DelPro guarda una fecha por parámetro. Se busca por animal (una fila), sin agrupar la tabla entera. Los controles
    # cuelgan de `AnimalHistoricalData` (ver CLAUDE.md, «Trampas del esquema»).
    **{f"ult_{nombre}": Bloque(f"ult_{nombre}", f"OUTER APPLY (SELECT TOP 1 m.{col} AS valor, h.DateAndTime AS fecha FROM AnimalHistoricalData h JOIN MilkTest m ON m.OID = h.OID "
                                                f"WHERE h.BasicAnimal = b.OID AND h.GCRecord IS NULL AND m.{col} IS NOT NULL ORDER BY h.DateAndTime DESC) {alias}")
       for nombre, col, alias in (("scc", "SCC", "sc"), ("grasa", "Fat", "gr"), ("proteina", "Protein", "pr"), ("rend", "Yield", "rd"), ("fatprot", "FatProt", "fp"))},
    # El último cambio de rodeo (puntero del índice de DelPro) y el rodeo del que venía.
    "cambio_grupo": Bloque("cambio_grupo", "LEFT JOIN AbstractAnimalEvent eg ON eg.OID = ix.GroupChange AND eg.GCRecord IS NULL LEFT JOIN EventGroupChange egc ON egc.OID = eg.OID "
                                           "LEFT JOIN AbstractGroup gp ON gp.OID = egc.OldGroup AND gp.GCRecord IS NULL", requiere=("indice",)),
    # El resumen de la lactancia ANTERIOR (su inicio es el parto anterior): una fila por (animal, lactancia).
    "lact_ant": Bloque("lact_ant", "LEFT JOIN HistoryAnimalLactationInfo hp ON hp.Animal = ha.OID AND hp.LactationNumber = r.LactationNumber - 1", requiere=("repro", "historia")),
    # La cámara de condición corporal (`BcsDailyData`, solo los tambos que la tienen): el último valor (un `TOP 1` por la fecha: busca en el índice y para; 12.475 lecturas y 0,5 s por 1.913 vacas) y los
    # tres que DelPro MARCA (secado, parto y 190 días de preñez). La marca es única por animal (393 de 393, 62 de 62 y 27 de 27 en la base del 20/11/2026, ningún animal con dos), así que `MAX` es la fila
    # marcada. **Se leen con una tabla derivada, no con un `OUTER APPLY` por animal**: la tabla se recorre UNA vez (2.264 lecturas, 0,3 s) y solo se agrupan las ~480 filas marcadas de 335.000. El `OUTER APPLY`
    # (con `TOP 1` por marca o con agregados) hacía que SQL Server armara un índice temporal de toda la tabla (991.000 lecturas) y, con poca memoria, lo derramara a disco: 23 a 66 s por 1.913 vacas.
    # (tanda 4: el mismo `TOP 1` trae también la fecha y las dos tendencias de esa lectura, que son del mismo día)
    "bcs_ultimo": Bloque("bcs_ultimo", "OUTER APPLY (SELECT TOP 1 x.BcsValue AS valor, x.DateAndTime AS fecha, x.TrendValueTwoWeeks AS t2, x.TrendValueFourWeeks AS t4 "
                                       "FROM BcsDailyData x WHERE x.Animal = b.OID ORDER BY x.DateAndTime DESC) bu"),
    # (tanda 4: suma las otras tres marcas de DelPro: fin del período de espera voluntaria, secado de la lactancia anterior y primera inseminación de la lactancia)
    "bcs_marcados": Bloque("bcs_marcados", "LEFT JOIN (SELECT x.Animal AS animal, MAX(CASE WHEN x.IsValueForLastBcsDryOff = 1 THEN x.BcsValue END) AS secado, "
                                           "MAX(CASE WHEN x.IsValueForLastCalving = 1 THEN x.BcsValue END) AS parto, MAX(CASE WHEN x.IsValueForLastBcs190DaysPregnant = 1 THEN x.BcsValue END) AS p190, "
                                           "MAX(CASE WHEN x.IsValueForLastBcsVWP = 1 THEN x.BcsValue END) AS vwp, MAX(CASE WHEN x.IsValueForLastBcsDryOffPrevLact = 1 THEN x.BcsValue END) AS secado_prev, "
                                           "MAX(CASE WHEN x.IsValueForFirstInseminationCurrentLactation = 1 THEN x.BcsValue END) AS primera_ia "
                                           "FROM BcsDailyData x WHERE x.IsValueForLastBcsDryOff = 1 OR x.IsValueForLastCalving = 1 OR x.IsValueForLastBcs190DaysPregnant = 1 OR x.IsValueForLastBcsVWP = 1 "
                                           "OR x.IsValueForLastBcsDryOffPrevLact = 1 OR x.IsValueForFirstInseminationCurrentLactation = 1 GROUP BY x.Animal) bm ON bm.animal = b.OID"),
})

_SAL = "Salud"
_TRA = "Tránsito de animales"


def _bloque_salud(id_: str, alias: str, clase: str) -> Bloque:
    """El ÚLTIMO evento de salud de cada animal de una clase (`clase`: la condición sobre `t.TreatmentType` de DelPro: 0 o sin tratamiento = diagnóstico, 1 = vacunación, 2 = IA a tiempo fijo).
    Los 100.000 eventos de la base se leen UNA vez: un solo agregado por animal con el máximo de «segundos desde el 2000 × 2^31 + número de evento» (un número que ordena igual que la fecha), y después se traen
    los datos de ESE evento por clave. Medido sobre la base del 20/11/2026: 3.400 páginas y 0,3 s para un informe de 2.000 vacas, contra los ~630.000 de leer el último de cada una.
    Sin funciones de ventana (ordenar 100.000 filas pide mucha memoria), sin agregados de texto (un `MAX` de cadena pide mucho más que uno de número o fecha) y con búsqueda por clave en `AbstractAnimalEvent` (`LOOP JOIN`): en un SQL con poca memoria de trabajo (el de la
    PC de desarrollo tiene 7 MB) una unión por hash grande espera la concesión de memoria minutos. Por eso también van por clave los nombres de ese evento (`LEFT LOOP JOIN`, 30/11/2026): sin eso, pedir el
    tratamiento dejaba un informe de 5 vacas sin terminar en 180 s. Los nombres del diagnóstico, la categoría y la ubicación son códigos de `TextLookupItem`.
    Con empate de fecha gana el evento de mayor número (DelPro toma el máximo del nombre entre los empatados: una diferencia posible, rara)."""
    return Bloque(id_, "LEFT JOIN (SELECT m.animal, a2.DateAndTime AS fecha, tn.ItemValue AS diagnostico, tl.ItemValue AS ubicacion, tc.ItemValue AS categoria, t2.Name AS tratamiento, "
                       "d2.TreatmentEndDate AS fin, d2.DescriptionReport AS descripcion FROM ("
                       "SELECT a.BasicAnimal AS animal, MAX(DATEDIFF(second, '2000-01-01', a.DateAndTime) * CAST(2147483648 AS bigint) + a.OID) AS clave "
                       "FROM DiagnosisTreatmentEvent d INNER LOOP JOIN AbstractAnimalEvent a ON a.OID = d.OID AND a.GCRecord IS NULL LEFT JOIN Treatment t ON t.OID = d.Treatment "
                       f"WHERE {clase} GROUP BY a.BasicAnimal) m "
                       "INNER LOOP JOIN AbstractAnimalEvent a2 ON a2.OID = m.clave % 2147483648 INNER LOOP JOIN DiagnosisTreatmentEvent d2 ON d2.OID = a2.OID "
                       "LEFT LOOP JOIN Treatment t2 ON t2.OID = d2.Treatment LEFT LOOP JOIN Diagnosis dx ON dx.OID = d2.Diagnosis LEFT LOOP JOIN TextLookupItem tn ON tn.OID = dx.DiagnosisName "
                       f"LEFT LOOP JOIN TextLookupItem tc ON tc.OID = dx.Category LEFT LOOP JOIN TextLookupItem tl ON tl.OID = d2.DiagnosisLocation) {alias} ON {alias}.animal = b.OID")


# Tanda 3b: lo «pesado» que se mide barato leyendo cada tabla de eventos UNA vez (ver `tests/test_informes_tanda3b.py`). Las definiciones salen de `DDMReportItem.Expression`, la fórmula
# que DelPro guarda para cada campo.
BLOQUES.update({
    "lact_1": Bloque("lact_1", "LEFT JOIN HistoryAnimalLactationInfo h1 ON h1.Animal = ha.OID AND h1.LactationNumber = 1", requiere=("historia",)),
    # El resultado del último diagnóstico de gestación (`EventPregCheck.Result`: 0 negativo, 1 positivo, 2 dudoso) y si el último aborto lo generó un diagnóstico negativo.
    "pregcheck_result": Bloque("pregcheck_result", "LEFT JOIN EventPregCheck pc ON pc.OID = ep.OID LEFT JOIN EventAbortion ab ON ab.OID = ea.OID", requiere=("ult_control", "ult_aborto")),
    # La puerta de separación: 43.000 eventos (en la base del 20/11/2026 solo hay 8 días). Lo último confirmado es el máximo del corte de los eventos en que el animal se separó; la última
    # identificación (`CutIdTime`), la del evento más nuevo: se toma el MÁXIMO, porque la identificación de un evento posterior nunca es anterior a la de uno previo. Solo agregados de fecha:
    # uno de texto (un `MAX` de cadena compuesta) pedía tanta memoria que en un SQL con poco espacio de trabajo la consulta esperaba minutos.
    "separacion": Bloque("separacion", "LEFT JOIN (SELECT a.BasicAnimal AS animal, MAX(CASE WHEN s.IsAnimalSorted = 1 THEN s.CutDateTime END) AS confirmado, MAX(s.CutIdTime) AS cut_id, MAX(s.CutDateTime) AS ultimo "
                                       "FROM CMSSortResultEvent s INNER LOOP JOIN AbstractAnimalEvent a ON a.OID = s.OID AND a.GCRecord IS NULL GROUP BY a.BasicAnimal) sg ON sg.animal = b.OID"),
    "diag_ult": _bloque_salud("diag_ult", "dgn", "(t.TreatmentType = 0 OR d.Treatment IS NULL)"),
    "diag_vacuna": _bloque_salud("diag_vacuna", "dvc", "t.TreatmentType = 1"),
    "diag_sincro": _bloque_salud("diag_sincro", "dsc", "t.TreatmentType = 2"),
    "diag_todo": Bloque("diag_todo", "LEFT JOIN (SELECT a.BasicAnimal AS animal, MAX(a.DateAndTime) AS fecha FROM DiagnosisTreatmentEvent d INNER LOOP JOIN AbstractAnimalEvent a ON a.OID = d.OID AND a.GCRecord IS NULL "
                                     "GROUP BY a.BasicAnimal) dto ON dto.animal = b.OID"),
    # Cuántos ordeños tuvo ayer: las sesiones de leche (`SessionMilkYield`) con leche del registro diario de AYER del animal (el día lo define DelPro con su propio `AnimalDaily`, no un corte de horas nuestro).
    "ordenos_ayer": Bloque("ordenos_ayer", "LEFT JOIN (SELECT s.AnimalDaily AS dia, COUNT(*) AS n FROM SessionMilkYield s JOIN AnimalDaily d ON d.OID = s.AnimalDaily AND d.GCRecord IS NULL "
                                           "AND d.Date = DATEADD(day, -1, @HOY) WHERE s.TotalYield > 0 GROUP BY s.AnimalDaily) oa ON oa.dia = ly.OID", requiere=("leche_ayer",)),
})

# El resultado de un diagnóstico de gestación: `Result` 0 = negativo (ninguna de las 824 vacas con ese resultado en su último diagnóstico está preñada), 1 = positivo (2.396 de 3.624 preñadas hoy), 2 = dudoso
# (3 eventos en toda la base; DelPro lo llama `Uncertain` en sus filtros). La regla es la de DelPro: si el último aborto lo generó un diagnóstico negativo, el resultado es negativo.
_PREGCHECK = ("CASE (CASE WHEN ix.Abortion IS NULL OR (ea.DateAndTime IS NOT NULL AND ea.DateAndTime < ep.DateAndTime) THEN pc.Result "
              "WHEN ix.PregCheck IS NOT NULL AND ix.Abortion IS NOT NULL AND ab.IsGeneratedByNegativePregnancyCheck = 1 THEN 0 END) "
              "WHEN 0 THEN 'Negativo' WHEN 1 THEN 'Positivo' WHEN 2 THEN 'Dudoso' END")
# El número del transponder: `BasicAnimal.TransponderID` es un texto con ceros a la izquierda («032010031422386») y DelPro lo pasa a número con una función suya (`dbo.StringToNumeric`) que el usuario de
# solo lectura no puede ejecutar: `TRY_CAST` da lo mismo. Se muestra como texto para que no lo parta con separadores de miles.
_TRANSPONDER_NUMERO = "CAST(TRY_CAST(b.TransponderID AS bigint) AS nvarchar(20))"

# ---- Tanda 4 (25/11/2026): los bloques de los campos que el cliente eligió traer de DelPro (la lista «Campos que faltan» de «Traer de DelPro…»). Cada fórmula sale de `DDMReportItem.Expression`.
# Los ordeños de un día se leen UNA vez (5.000 filas de `SessionMilkYield` de un día, no la tabla de 826.000) y se agregan por animal con todas las medidas que piden los campos «de ayer» y «de hoy»:
# una consulta con muchas columnas del mismo día paga una sola lectura. Sin funciones de ventana ni agregados de texto (ver la nota de `_bloque_salud` sobre la memoria de este SQL).
_NUMEROS = (1, 2, 3)            # el 1.º, el 2.º y el 3.º ordeño (o sesión) del día: los que usan los informes del tambo
# La leche de los primeros 2 minutos de un ordeño (tanda 6), como la define DelPro (`DDMReportItem` 310 `YieldFirstTwoMinutes`; su procedimiento `ChiHtmlKPI` hace la misma cuenta): los flujos están en
# kg/min y los tramos de la curva duran 15, 15, 30 y 60 segundos. Sin ningún tramo no hay dato; un tramo que falta cuenta 0.
_PRIMEROS_2MIN = ("CASE WHEN c.Flow0To15 IS NULL AND c.Flow15To30 IS NULL AND c.Flow30To60 IS NULL AND c.Flow60To120 IS NULL THEN NULL "
                  "ELSE ISNULL(c.Flow0To15, 0) * 0.25 + ISNULL(c.Flow15To30, 0) * 0.25 + ISNULL(c.Flow30To60, 0) * 0.5 + ISNULL(c.Flow60To120, 0) END")


def _bloque_ordenos(id_: str, alias: str, dia: str, numeros=_NUMEROS, del_dia=True) -> Bloque:
    """Los ordeños del día `dia` (una expresión de fecha sobre @HOY) agregados por animal. `MilkingNumber` es el ordeño de ESA vaca ese día (1.º, 2.º...) y `SessionNo` la sesión de la sala
    (1 a 3): son cosas distintas (una vaca que faltó a la sesión 2 tiene su 2.º ordeño en la sesión 3), y DelPro tiene un grupo de campos para cada una. «Ayer» y «hoy» son el día del registro
    diario del animal (`AnimalDaily.Date`), igual que «Producción de leche de ayer». Cada medida lleva el filtro de DelPro: con leche (`TotalYield > 0`) salvo el retiro forzado y la hora de
    identificación, que cuentan también un ordeño sin leche. `numeros`: qué ordeños se miden (el 4.º va en un bloque aparte, tanda 7: así los de siempre no piden más memoria); `del_dia`: si
    lleva además las sesiones de la sala y las medidas de todo el día."""
    medidas = []
    for n in numeros:
        en, con_leche = f"s.MilkingNumber = {n}", f"s.MilkingNumber = {n} AND s.TotalYield > 0"
        medidas += [f"MAX(CASE WHEN {con_leche} THEN c.PeakFlow END) AS pico{n}", f"AVG(CASE WHEN {con_leche} THEN c.TakeOffFlow END) AS retiro{n}",
                    f"AVG(CASE WHEN {con_leche} THEN c.AverageFlow END) AS flujo{n}", f"MAX(CASE WHEN {con_leche} THEN DATEDIFF(second, s.BeginTime, s.EndTime) END) AS dur{n}",
                    f"MAX(CASE WHEN {en} AND c.ForcedRetract = 1 THEN 1 ELSE 0 END) AS forz{n}", f"MAX(CASE WHEN {en} THEN v.IDTime END) AS idt{n}",
                    f"SUM(CASE WHEN {con_leche} THEN s.TotalYield END) AS leche{n}",
                    # tanda 5: el flujo en cada tramo del ordeño (0 a 15 s, 15 a 30, 30 a 60 y 60 a 120: así viene la curva resumida en CMSMilkYield), los segundos de flujo bajo y el puesto (MpcNumber)
                    f"MAX(CASE WHEN {con_leche} THEN c.Flow0To15 END) AS tr0{n}", f"MAX(CASE WHEN {con_leche} THEN c.Flow15To30 END) AS tr1{n}",
                    f"MAX(CASE WHEN {con_leche} THEN c.Flow30To60 END) AS tr2{n}", f"MAX(CASE WHEN {con_leche} THEN c.Flow60To120 END) AS tr3{n}",
                    f"MAX(CASE WHEN {con_leche} THEN c.LowFlowDurationInSec END) AS bajo{n}", f"MAX(CASE WHEN {en} THEN mp.MpcNumber END) AS mpc{n}",
                    # tanda 6: la leche de los primeros 2 minutos (DelPro no pide que el ordeño tenga leche) y su porcentaje del ordeño (ítem 285: solo con leche)
                    f"MAX(CASE WHEN {en} THEN {_PRIMEROS_2MIN} END) AS p2{n}", f"MAX(CASE WHEN {con_leche} THEN ({_PRIMEROS_2MIN}) * 100.0 / s.TotalYield END) AS pp2{n}"]
    if del_dia:
        medidas += [f"SUM(CASE WHEN s.SessionNo = {k} AND s.TotalYield > 0 THEN s.TotalYield END) AS sesion{k}" for k in _NUMEROS]
        medidas += ["SUM(s.TotalYield) AS total", "SUM(CASE WHEN s.TotalYield > 0 THEN 1 ELSE 0 END) AS n",
                    # tanda 5: lo que mira de TODOS los ordeños con leche del día (el flujo promedio, y si alguno tuvo retirada forzada o `BlockOverride`)
                    "AVG(CASE WHEN s.TotalYield > 0 THEN c.AverageFlow END) AS flujo_todos", "MAX(CASE WHEN s.TotalYield > 0 AND c.ForcedRetract = 1 THEN 1 ELSE 0 END) AS forz_todos",
                    "MAX(CASE WHEN s.TotalYield > 0 AND c.BlockOverride = 1 THEN 1 ELSE 0 END) AS ovr_todos"]
    return Bloque(id_, "LEFT JOIN (SELECT s.BasicAnimal AS animal, " + ", ".join(medidas) + " FROM SessionMilkYield s "
                       f"INNER JOIN AnimalDaily d ON d.OID = s.AnimalDaily AND d.GCRecord IS NULL AND d.Date = {dia} INNER JOIN CMSMilkYield c ON c.OID = s.OID "
                       f"LEFT JOIN MilkingDeviceVisit v ON v.OID = c.MilkingDeviceVisit LEFT JOIN CMSMpcDevice mp ON mp.OID = s.MilkingDevice GROUP BY s.BasicAnimal) {alias} ON {alias}.animal = b.OID")


def _bloque_bcs_dslc(dias: int) -> Bloque:
    """La condición corporal de la cámara EXACTAMENTE `dias` días después del último parto (DelPro: `GetDate(DateAndTime) = AddDays(LastCalvingDate, N)`; el último parto de la reproducción es el inicio
    de la lactancia en curso, que es lo que usan los días en ordeño). Una sola lectura de la tabla de la cámara, unida a la reproducción por animal."""
    return Bloque(f"bcs_dslc{dias}", "LEFT JOIN (SELECT x.Animal AS animal, MAX(x.BcsValue) AS valor FROM BcsDailyData x INNER JOIN AnimalReproductionInfo q ON q.Animal = x.Animal AND q.GCRecord IS NULL "
                                     f"AND CAST(x.DateAndTime AS date) = CAST(DATEADD(day, {dias}, q.LastLactationChangeDate) AS date) GROUP BY x.Animal) bd{dias} ON bd{dias}.animal = b.OID")


BLOQUES.update({
    "ord_ayer": _bloque_ordenos("ord_ayer", "oy", "DATEADD(day, -1, @HOY)"),
    "ord_hoy": _bloque_ordenos("ord_hoy", "oh", "@HOY"),
    # Los 7 días anteriores a «Calcular al» ([hoy-7, hoy), como el promedio de 7 días). Dos agregados SIMPLES por animal (un solo nivel de GROUP BY cada uno) y no uno en dos niveles: el de dos niveles pedía
    # 3,5 MB de memoria de trabajo y en el SQL de la PC de desarrollo (7 MB) esperaba para siempre. `ord_7d`: los ordeños con más de 100 g y la duración promedio de los que tienen leche; `dias_7d`: los
    # días con leche (para «ordeños por día»).
    "ord_7d": Bloque("ord_7d", "LEFT JOIN (SELECT s.BasicAnimal AS animal, SUM(CASE WHEN s.TotalYield > 0.1 THEN 1 ELSE 0 END) AS ordenos, "
                               "AVG(CASE WHEN s.TotalYield > 0 THEN CAST(DATEDIFF(second, s.BeginTime, s.EndTime) AS float) END) AS dur FROM SessionMilkYield s "
                               "INNER JOIN AnimalDaily d ON d.OID = s.AnimalDaily AND d.GCRecord IS NULL AND d.Date >= DATEADD(day, -7, @HOY) AND d.Date < @HOY GROUP BY s.BasicAnimal) o7 ON o7.animal = b.OID"),
    "dias_7d": Bloque("dias_7d", "LEFT JOIN (SELECT d.BasicAnimal AS animal, COUNT(*) AS dias FROM AnimalDaily d WHERE d.GCRecord IS NULL AND d.Date >= DATEADD(day, -7, @HOY) AND d.Date < @HOY "
                                 "AND d.TotalYield > 0 GROUP BY d.BasicAnimal) d7 ON d7.animal = b.OID"),
    # El último ordeño del animal (`LatestHistoryIndex.SessionMilk`) y su visita a la sala: el rodeo en que pasó y si era el suyo.
    "ult_visita": Bloque("ult_visita", "LEFT JOIN SessionMilkYield lm ON lm.OID = ix.SessionMilk LEFT JOIN CMSMilkYield lc ON lc.OID = lm.OID LEFT JOIN CMSDeviceVisit lv ON lv.OID = lc.MilkingDeviceVisit "
                                       "LEFT JOIN AbstractGroup lg ON lg.OID = lv.VisitedInGroup AND lg.GCRecord IS NULL", requiere=("indice",)),
    # La última identificación en la sala: el máximo de TODAS las visitas del animal (también las que no dieron leche), no solo la del último ordeño.
    "ult_idtime": Bloque("ult_idtime", "LEFT JOIN (SELECT v.Animal AS animal, MAX(v.IDTime) AS fecha FROM MilkingDeviceVisit v WHERE v.GCRecord IS NULL GROUP BY v.Animal) li ON li.animal = b.OID"),
    # La sesión de ordeño en curso: la función de DelPro (`dbo.GetLastOngoingSessionStartTime`) no mira al animal: es el inicio de la última sesión de la sala que todavía no terminó.
    "sesion_actual": Bloque("sesion_actual", "LEFT JOIN (SELECT TOP 1 h.StartTime AS inicio FROM DeviceSessionHistory h WHERE h.EndTime IS NULL ORDER BY h.StartTime DESC) se ON 1 = 1"),
    "ult_secado": Bloque("ult_secado", "LEFT JOIN AbstractAnimalEvent es ON es.OID = ix.DryOff AND es.GCRecord IS NULL", requiere=("indice",)),
    # Todas las inseminaciones del animal (de todas las lactancias; el índice de DelPro se reinicia con cada parto): los eventos del tipo «inseminación» (el 99 en la base de La Ponderosa; se busca por el
    # NOMBRE del tipo, porque el número de cada tipo es de cada base). `AbstractAnimalEvent` tiene un índice que cubre justo esto (GCRecord, ObjectType, BasicAnimal, DateAndTime): se recorre solo ese
    # tramo, ya ordenado por animal, sin tabla temporal. La versión que buscaba cada evento por clave desde `EventInsemination` (42.000 filas) tardaba 13 s y pedía 3 MB de memoria de trabajo.
    "insem_todas": Bloque("insem_todas", "LEFT JOIN (SELECT a.BasicAnimal AS animal, MAX(a.DateAndTime) AS fecha FROM AbstractAnimalEvent a INNER JOIN XPObjectType t ON t.OID = a.ObjectType "
                                         "AND t.TypeName LIKE '%.EventInsemination' WHERE a.GCRecord IS NULL GROUP BY a.BasicAnimal) lie ON lie.animal = b.OID"),
    # La leche de la lactancia en curso (DelPro: `dbo.GetTotalYieldInDIMInLactation`, que suma el historial diario hasta ese día en ordeño): solo los días con leche, que dan lo mismo y son muchos menos.
    "leche_hasta_305": Bloque("leche_hasta_305", "LEFT JOIN (SELECT a.ReferenceId AS animal, dd.LactationNumber AS lact, SUM(dd.DailyYield) AS total FROM HistoryAnimalDailyData dd "
                                                 "INNER JOIN HistoryAnimal a ON a.OID = dd.Animal WHERE dd.DailyYield > 0 AND dd.DIM >= 0 AND dd.DIM <= 305 GROUP BY a.ReferenceId, dd.LactationNumber) ac305 "
                                                 "ON ac305.animal = b.OID AND ac305.lact = r.LactationNumber", requiere=("repro",)),
    "leche_dia_305": Bloque("leche_dia_305", "LEFT JOIN (SELECT d.BasicAnimal AS animal, d.LactationNumber AS lact, MAX(d.TotalYield) AS leche FROM AnimalDaily d WHERE d.GCRecord IS NULL "
                                             "AND d.DIM = 305 AND d.TotalYield > 0 GROUP BY d.BasicAnimal, d.LactationNumber) d305 ON d305.animal = b.OID AND d305.lact = r.LactationNumber", requiere=("repro",)),
    "prom7_hace_30": Bloque("prom7_hace_30", "LEFT JOIN (SELECT d.BasicAnimal AS animal, d.LactationNumber AS lact, MAX(d.AvgYieldPrev7d) AS prom FROM AnimalDaily d WHERE d.GCRecord IS NULL "
                                             "AND d.Date = DATEADD(day, -30, @HOY) GROUP BY d.BasicAnimal, d.LactationNumber) a30 ON a30.animal = b.OID AND a30.lact = r.LactationNumber", requiere=("repro",)),
    # La cámara de condición corporal: el valor de ayer (DelPro: `GetDate(DateAndTime) = Yesterday()`) y el de los días 7, 30, 50, 90 y 200 después del parto.
    "bcs_ayer": Bloque("bcs_ayer", "LEFT JOIN (SELECT x.Animal AS animal, MAX(x.BcsValue) AS valor FROM BcsDailyData x WHERE x.DateAndTime >= DATEADD(day, -1, @HOY) AND x.DateAndTime < @HOY "
                                   "GROUP BY x.Animal) bay ON bay.animal = b.OID"),
    **{f"bcs_dslc{n}": _bloque_bcs_dslc(n) for n in (7, 30, 50, 90, 200)},
    # El último corte confirmado de la puerta de separación (el evento con la fecha más nueva entre los que SÍ separaron al animal): su compuerta, su carril (que lleva al área), el motivo y la regla. Mismo
    # método que el último diagnóstico: un agregado numérico por animal (segundos × 2^31 + número de evento) y los datos de ESE evento por clave.
    "corte_conf": Bloque("corte_conf", "LEFT JOIN (SELECT m.animal, s2.CutGate AS compuerta, s2.SortDecision AS motivo, s2.SortedLane AS carril, s2.LastAutoSortRule AS regla FROM ("
                                       "SELECT a.BasicAnimal AS animal, MAX(DATEDIFF(second, '2000-01-01', s.CutDateTime) * CAST(2147483648 AS bigint) + s.OID) AS clave FROM CMSSortResultEvent s "
                                       "INNER LOOP JOIN AbstractAnimalEvent a ON a.OID = s.OID AND a.GCRecord IS NULL WHERE s.IsAnimalSorted = 1 GROUP BY a.BasicAnimal) m "
                                       "INNER LOOP JOIN CMSSortResultEvent s2 ON s2.OID = m.clave % 2147483648) cf ON cf.animal = b.OID LEFT JOIN CMSSortGateDevice cg ON cg.OID = cf.compuerta "
                                       "LEFT JOIN Device cd ON cd.OID = cg.OID LEFT JOIN CMSSortGateAreaMapping cm ON cm.OID = cf.carril LEFT JOIN CMSSortArea ca ON ca.OID = cm.TargetSortArea "
                                       "LEFT JOIN CMSAutoSortRule cr ON cr.OID = cf.regla"),
    # La separación manual: una fila por animal (`SortOnce`), y la primera de sus dos reglas (DelPro: `dbo.CowsToBeSortedToday`, que numera las reglas por su OID).
    "sep_una_vez": Bloque("sep_una_vez", "LEFT JOIN (SELECT ms.Animal AS animal, MAX(CAST(ms.SortOnce AS int)) AS una_vez FROM CMSManualSorting ms GROUP BY ms.Animal) so ON so.animal = b.OID"),
    "sep_siempre": Bloque("sep_siempre", "LEFT JOIN (SELECT ms.Animal AS animal, MAX(CASE WHEN r1.StartDateTime IS NOT NULL AND r1.EndDateTime IS NULL THEN 1 ELSE 0 END) AS siempre FROM CMSManualSorting ms "
                                         "INNER JOIN (SELECT ManualSorting, MIN(OID) AS primera FROM CMSManualSortingRule GROUP BY ManualSorting) p ON p.ManualSorting = ms.OID "
                                         "INNER JOIN CMSManualSortingRule r1 ON r1.OID = p.primera GROUP BY ms.Animal) sf ON sf.animal = b.OID"),
})

# ---- Tanda 5 (25/11/2026): los 75 campos que quedaban. Cada fórmula sale de `DDMReportItem.Expression`; los bloques siguen las mismas reglas de memoria de la tanda 4 (sin funciones de ventana, sin
# agregados de texto, un solo nivel de GROUP BY por consulta, búsqueda por clave hacia `AbstractAnimalEvent`).
_LACT_MAX = 4                                # hasta la 4.ª lactancia: las que piden los informes del tambo (los días en seca llegan a la 4.ª)
# Una regla de separación manual está VIGENTE si tiene alguna fecha y su fin es nulo o posterior a hoy: es la condición con la que la función de DelPro `dbo.CowsToBeSortedToday` decide qué reglas valen
# hoy (las que no, devuelve NULL). `IsActive` de la propiedad `CMSManualSortingRule` no es una columna: se asume que es esto (todas las reglas de la copia del 20/11/2026 están vencidas).
_REGLA_VIGENTE = "(x.StartDateTime IS NOT NULL OR x.EndDateTime IS NOT NULL) AND (x.EndDateTime IS NULL OR x.EndDateTime > @HOY)"


def _bloque_lact_eventos() -> Bloque:
    """Los eventos de CADA lactancia de un animal (los de reproducción llevan el número de lactancia a la que pertenecen): el último secado, el último diagnóstico de gestación POSITIVO con la inseminación que
    lo causó (`EventPregCheck.EffectiveInsemination`: es la «inseminación efectiva» de esa lactancia, DelPro la define así) y el parto con que EMPEZÓ la lactancia siguiente. Una sola lectura de los eventos de esos
    tres tipos con un agregado por animal (el tipo se busca por NOMBRE: el número de cada tipo es de cada base); la fecha de la inseminación efectiva se trae por clave."""
    cols = []
    for n in range(1, _LACT_MAX + 1):
        cols += [f"MAX(CASE WHEN t.TypeName LIKE '%.EventDryOff' AND a.LactationNumber = {n} THEN a.DateAndTime END) AS sec{n}",
                 f"MAX(CASE WHEN t.TypeName LIKE '%.EventPregCheck' AND pcr.Result = 1 AND a.LactationNumber = {n} THEN a.DateAndTime END) AS pos{n}",
                 f"MAX(CASE WHEN t.TypeName LIKE '%.EventPregCheck' AND pcr.Result = 1 AND a.LactationNumber = {n} THEN pcr.EffectiveInsemination END) AS efe{n}",
                 f"MAX(CASE WHEN t.TypeName LIKE '%.EventCalving' AND a.LactationNumber = {n + 1} THEN a.DateAndTime END) AS par{n + 1}"]
    efectivas = " ".join(f"LEFT JOIN AbstractAnimalEvent ef{n} ON ef{n}.OID = le.efe{n} AND ef{n}.GCRecord IS NULL" for n in range(1, _LACT_MAX + 1))
    return Bloque("lact_eventos", "LEFT JOIN (SELECT a.BasicAnimal AS animal, " + ", ".join(cols) + " FROM AbstractAnimalEvent a INNER JOIN XPObjectType t ON t.OID = a.ObjectType "
                                  "AND (t.TypeName LIKE '%.EventDryOff' OR t.TypeName LIKE '%.EventPregCheck' OR t.TypeName LIKE '%.EventCalving') LEFT JOIN EventPregCheck pcr ON pcr.OID = a.OID "
                                  f"WHERE a.GCRecord IS NULL AND a.LactationNumber BETWEEN 1 AND {_LACT_MAX + 1} GROUP BY a.BasicAnimal) le ON le.animal = b.OID " + efectivas)


BLOQUES.update({
    # La finca y el rodeo del animal: rodeo -> `Herd` -> finca (`AnimalFarm`). Son datos del tambo, iguales para todos los animales de un mismo rodeo.
    "finca": Bloque("finca", "LEFT JOIN Herd hd ON hd.OID = g.Herd LEFT JOIN AnimalFarm fm ON fm.OID = hd.Farm AND fm.GCRecord IS NULL", requiere=("grupo",)),
    # El último celo (`LatestHistoryIndex.Heat`, igual que la última inseminación y el último aborto).
    "ult_celo": Bloque("ult_celo", "LEFT JOIN AbstractAnimalEvent eh ON eh.OID = ix.Heat AND eh.GCRecord IS NULL", requiere=("indice",)),
    # Los datos de la última inseminación (la del índice): su número, el semen y quién la hizo (`Breeder` es el `Oid` de `User`, que apunta al usuario de la aplicación y de ahí a su nombre).
    "ult_insem_det": Bloque("ult_insem_det", "LEFT JOIN EventInsemination ein ON ein.OID = ei.OID LEFT JOIN Semen smn ON smn.OID = ein.Semen LEFT JOIN [User] usr ON usr.Oid = ein.Breeder "
                                             "LEFT JOIN PermissionPolicyUser pup ON pup.Oid = usr.PermissionPolicyUser", requiere=("ult_insem",)),
    # Cuántos diagnósticos de gestación lleva la lactancia en curso DESPUÉS de la última inseminación (DelPro: `PregnancyCheckCount`). Un solo agregado por animal; las uniones son por clave.
    "pregcheck_cuenta": Bloque("pregcheck_cuenta", "LEFT JOIN (SELECT a.BasicAnimal AS animal, COUNT(*) AS n FROM AbstractAnimalEvent a INNER JOIN XPObjectType t ON t.OID = a.ObjectType "
                                                   "AND t.TypeName LIKE '%.EventPregCheck' INNER JOIN AnimalReproductionInfo q ON q.Animal = a.BasicAnimal AND q.GCRecord IS NULL AND q.LactationNumber = a.LactationNumber "
                                                   "INNER JOIN AnimalLatestHistoryIndex qx ON qx.Animal = a.BasicAnimal AND qx.GCRecord IS NULL "
                                                   "INNER JOIN AbstractAnimalEvent qi ON qi.OID = qx.Insemination AND qi.GCRecord IS NULL AND qi.DateAndTime < a.DateAndTime "
                                                   "WHERE a.GCRecord IS NULL GROUP BY a.BasicAnimal) pk ON pk.animal = b.OID"),
    "lact_eventos": _bloque_lact_eventos(),
    # El inicio y el fin de cada lactancia (`AnimalLactationSummary`; una lactancia en curso no tiene fin).
    "lact_resumen": Bloque("lact_resumen", "LEFT JOIN (SELECT s.Animal AS animal, " + ", ".join(f"MAX(CASE WHEN s.LactationNumber = {n} THEN s.StartDate END) AS ini{n}, "
                                           f"MAX(CASE WHEN s.LactationNumber = {n} THEN s.EndDate END) AS fin{n}" for n in range(1, _LACT_MAX + 1)) +
                                           f" FROM AnimalLactationSummary s WHERE s.GCRecord IS NULL AND s.LactationNumber BETWEEN 1 AND {_LACT_MAX} GROUP BY s.Animal) lr ON lr.animal = b.OID"),
    # La lactancia EN CURSO del resumen de lactancias (el pico).
    "lact_actual": Bloque("lact_actual", "LEFT JOIN AnimalLactationSummary sa ON sa.Animal = b.OID AND sa.GCRecord IS NULL AND sa.LactationNumber = r.LactationNumber", requiere=("repro",)),
    # La leche de TODA la vida (suma de las lactancias con leche del historial, `TotalLifetimeYield` de DelPro).
    "leche_vida": Bloque("leche_vida", "LEFT JOIN (SELECT h2.ReferenceId AS animal, SUM(hh.TotalYield) AS total FROM HistoryAnimalLactationInfo hh INNER JOIN HistoryAnimal h2 ON h2.OID = hh.Animal "
                                       "WHERE hh.TotalYield > 0 GROUP BY h2.ReferenceId) lvd ON lvd.animal = b.OID"),
    # El último valor de condición corporal CARGADO A MANO (`EventBCS`, no la cámara): el evento más nuevo, con el mismo método que el último diagnóstico (un agregado numérico y el dato por clave).
    # Si dos eventos caen en el mismo segundo DelPro promedia los dos; acá se toma el de mayor número.
    "bcs_manual": Bloque("bcs_manual", "LEFT JOIN (SELECT m.animal, e.BCSValue AS valor, DATEADD(second, CAST(m.clave / 2147483648 AS int), CAST('2000-01-01' AS datetime)) AS fecha "
                                       "FROM (SELECT a.BasicAnimal AS animal, MAX(DATEDIFF(second, '2000-01-01', a.DateAndTime) * CAST(2147483648 AS bigint) + a.OID) AS clave "
                                       "FROM EventBCS eb INNER LOOP JOIN AbstractAnimalEvent a ON a.OID = eb.OID AND a.GCRecord IS NULL GROUP BY a.BasicAnimal) m "
                                       "INNER LOOP JOIN EventBCS e ON e.OID = m.clave % 2147483648) bs ON bs.animal = b.OID"),
    # La fecha del último evento de CUALQUIER tipo de salud que DelPro cuenta (diagnóstico o tratamiento, muestra de bacterias, condición corporal, temperatura rectal, visita del veterinario).
    "salud_todo": Bloque("salud_todo", "LEFT JOIN (SELECT a.BasicAnimal AS animal, MAX(a.DateAndTime) AS fecha FROM AbstractAnimalEvent a INNER JOIN XPObjectType t ON t.OID = a.ObjectType AND "
                                       "(t.TypeName LIKE '%.DiagnosisTreatmentEvent' OR t.TypeName LIKE '%.EventBacteriaSample' OR t.TypeName LIKE '%.EventBCS' OR t.TypeName LIKE '%.EventRektalTemperature' "
                                       "OR t.TypeName LIKE '%.VetVisitEvent') WHERE a.GCRecord IS NULL GROUP BY a.BasicAnimal) lsh ON lsh.animal = b.OID"),
    # El último chequeo de salud (`HealthCheckEvent`): su fecha y su resultado (código de la enumeración de DelPro).
    "chequeo": Bloque("chequeo", "LEFT JOIN (SELECT m.animal, a2.DateAndTime AS fecha, hc.HealthCheckResult AS resultado FROM (SELECT a.BasicAnimal AS animal, "
                                 "MAX(DATEDIFF(second, '2000-01-01', a.DateAndTime) * CAST(2147483648 AS bigint) + a.OID) AS clave FROM HealthCheckEvent h INNER LOOP JOIN AbstractAnimalEvent a "
                                 "ON a.OID = h.OID AND a.GCRecord IS NULL GROUP BY a.BasicAnimal) m INNER LOOP JOIN AbstractAnimalEvent a2 ON a2.OID = m.clave % 2147483648 "
                                 "INNER LOOP JOIN HealthCheckEvent hc ON hc.OID = a2.OID) hk ON hk.animal = b.OID"),
    # Las listas de animales («selecciones») a las que pertenece, con los nombres juntos y separados por coma (DelPro: `dbo.GetAnimalSelectionsNames`, que no ordena: sale por número de lista).
    "selecciones": Bloque("selecciones", "LEFT JOIN (SELECT x.Animals AS animal, STUFF((SELECT ',' + g2.Name FROM BasicAnimalAnimals_AnimalSelectionSelections y INNER JOIN AbstractGroup g2 ON g2.OID = y.Selections "
                                         "WHERE y.Animals = x.Animals ORDER BY g2.OID FOR XML PATH(''), TYPE).value('.', 'nvarchar(max)'), 1, 1, '') AS nombres "
                                         "FROM BasicAnimalAnimals_AnimalSelectionSelections x GROUP BY x.Animals) sl ON sl.animal = b.OID"),
    # Hasta cuándo hay que descartar la leche por un tratamiento (`DumpMilkEndDate` de los diagnósticos y tratamientos): lo que sigue en el futuro. Usa el reloj de la PC (el `Now()` de DelPro).
    "dump_leche": Bloque("dump_leche", "LEFT JOIN (SELECT a.BasicAnimal AS animal, MAX(d.DumpMilkEndDate) AS fin FROM DiagnosisTreatmentEvent d INNER LOOP JOIN AbstractAnimalEvent a "
                                       "ON a.OID = d.OID AND a.GCRecord IS NULL WHERE d.DumpMilkEndDate > GETDATE() GROUP BY a.BasicAnimal) dm ON dm.animal = b.OID"),
    # Los ordeños de las últimas 24 horas y de las 24 anteriores, y la leche de las últimas 24 (con el reloj de la PC, como el `Now()` de DelPro). `BeginTime` es el `DateAndTime` de un ordeño.
    "ord_24h": Bloque("ord_24h", "LEFT JOIN (SELECT s.BasicAnimal AS animal, SUM(CASE WHEN s.TotalYield > 0 AND s.BeginTime > DATEADD(day, -1, GETDATE()) THEN 1 ELSE 0 END) AS ult24, "
                                 "SUM(CASE WHEN s.TotalYield > 0 AND s.BeginTime > DATEADD(day, -2, GETDATE()) AND s.BeginTime < DATEADD(day, -1, GETDATE()) THEN 1 ELSE 0 END) AS prev24, "
                                 "SUM(CASE WHEN s.BeginTime >= DATEADD(hour, -24, GETDATE()) AND s.BeginTime <= GETDATE() THEN s.TotalYield END) AS leche24, "
                                 "SUM(CASE WHEN s.TotalYield > 0 AND s.BeginTime >= DATEADD(day, -2, GETDATE()) AND s.BeginTime < GETDATE() THEN s.TotalYield END) AS leche48 FROM SessionMilkYield s "
                                 "WHERE s.BeginTime >= DATEADD(day, -2, GETDATE()) AND s.BeginTime <= GETDATE() GROUP BY s.BasicAnimal) o24 ON o24.animal = b.OID"),
    # Los días con leche de la lactancia en curso (DelPro: los registros diarios desde el inicio de la lactancia con más de 0 kg).
    # (un lazo por fila de `AnimalDaily` hacia la reproducción: con un `hash` de las 330.000 filas el SQL de la PC de desarrollo esperaba la memoria para siempre)
    "dias_lact": Bloque("dias_lact", "LEFT JOIN (SELECT d.BasicAnimal AS animal, COUNT(*) AS dias FROM AnimalDaily d INNER LOOP JOIN AnimalReproductionInfo q ON q.Animal = d.BasicAnimal AND q.GCRecord IS NULL "
                                     "WHERE d.GCRecord IS NULL AND d.TotalYield > 0 AND d.Date >= q.LastLactationChangeDate AND d.Date <= @HOY GROUP BY d.BasicAnimal) dl ON dl.animal = b.OID"),
    # La pendiente de la leche de los últimos 7 días: la regresión lineal por mínimos cuadrados que hace la función de DelPro `dbo.GetMilkSlopeLastSevenDays` (x = días desde hoy-7, y = los kg de los días
    # con leche válida). Se guardan las sumas (n, Σx, Σx², Σy, Σxy) y la cuenta se hace en el campo. Los productos van con los tipos de la función de DelPro (`real`).
    "pendiente7": Bloque("pendiente7", "LEFT JOIN (SELECT d.BasicAnimal AS animal, COUNT(*) AS n, SUM(DATEDIFF(day, DATEADD(day, -7, @HOY), d.Date)) AS sx, "
                                       "SUM(DATEDIFF(day, DATEADD(day, -7, @HOY), d.Date) * DATEDIFF(day, DATEADD(day, -7, @HOY), d.Date)) AS sxx, SUM(d.TotalYield) AS sy, "
                                       "SUM(DATEDIFF(day, DATEADD(day, -7, @HOY), d.Date) * d.TotalYield) AS sxy FROM AnimalDaily d WHERE d.GCRecord IS NULL AND d.Date >= DATEADD(day, -7, @HOY) "
                                       "AND d.Date < @HOY AND d.TotalYield > 0 AND d.IsYieldValid = 1 GROUP BY d.BasicAnimal) ps ON ps.animal = b.OID"),
    # «No ordeñar», desechar la leche y tratar (`AnimalTreat`: una fila por animal).
    "no_ordenar": Bloque("no_ordenar", "LEFT JOIN AnimalTreat nm ON nm.Animal = b.OID AND nm.GCRecord IS NULL"),
    # La hora de cambio de día de la finca del rebaño (`FarmSetting.DayshiftHour`; en La Ponderosa, 0): con ella arranca el día de ordeñe de DelPro (`MilkingDayStartTime`).
    "dia_cambio": Bloque("dia_cambio", "LEFT JOIN (SELECT Farm, MAX(DayshiftHour) AS hora FROM FarmSetting WHERE DayshiftHour IS NOT NULL GROUP BY Farm) dsh ON dsh.Farm = hd.Farm", requiere=("finca",)),
    # La configuración de ordeño de cada vaca (`CMSAnimalMilkConfig`, que hereda de `AbstractAnimalConfig`: a lo sumo una por animal).
    "config_ordeno": Bloque("config_ordeno", "LEFT JOIN (SELECT a.Animal AS animal, c.RemindCode1 AS r1, c.RemindCode2 AS r2, c.RemindCode3 AS r3, c.RemindCode4 AS r4 FROM AbstractAnimalConfig a "
                                             "INNER JOIN CMSAnimalMilkConfig c ON c.OID = a.OID WHERE a.GCRecord IS NULL) cfo ON cfo.animal = b.OID"),
    # La separación manual (`CMSManualSortingRule`): cada animal tiene SIEMPRE dos reglas (11.095 de 11.095), la 1.ª y la 2.ª por número (`dbo.CowsToBeSortedToday`). Por animal: el inicio más temprano y el fin
    # más tardío de las vigentes, cuántas empiezan hoy o antes, y de cada una de las dos su hora de inicio y si es «para siempre» (empieza y no termina). Las dos reglas se identifican con el
    # menor y el mayor número; la segunda solo existe si hay al menos dos.
    "reglas_sep": Bloque("reglas_sep", f"LEFT JOIN (SELECT ms.Animal AS animal, MIN(CASE WHEN {_REGLA_VIGENTE} THEN x.StartDateTime END) AS ini, MAX(CASE WHEN {_REGLA_VIGENTE} THEN x.EndDateTime END) AS fin, "
                                       f"SUM(CASE WHEN {_REGLA_VIGENTE} AND x.StartDateTime < DATEADD(day, 1, @HOY) THEN 1 ELSE 0 END) AS hoy, "
                                       + ", ".join(f"MAX(CASE WHEN x.OID = p.r{k} AND {_REGLA_VIGENTE} THEN x.StartTime END) AS hora{k}, MAX(CASE WHEN x.OID = p.r{k} AND {_REGLA_VIGENTE} THEN "
                                                   "CASE WHEN x.EndDateTime IS NULL AND x.StartDateTime IS NOT NULL THEN 1 ELSE 0 END END) AS siempre" + str(k) for k in (1, 2)) +
                                       " FROM CMSManualSorting ms INNER JOIN (SELECT ManualSorting, MIN(OID) AS r1, CASE WHEN COUNT(*) >= 2 THEN MAX(OID) END AS r2 FROM CMSManualSortingRule GROUP BY ManualSorting) p "
                                       "ON p.ManualSorting = ms.OID INNER JOIN CMSManualSortingRule x ON x.ManualSorting = ms.OID GROUP BY ms.Animal) sr ON sr.animal = b.OID"),
})

CATALOGO = {c.id: c for c in (
    Campo("Number", "Número del animal", _GEN, "txt", "CAST(b.Number AS nvarchar(20))", orden_expr="b.Number",
          nota="definición de DelPro: Number; se ordena como número (1, 2, 10), no como texto (1, 10, 2)"),
    Campo("AnimalGroupName", "Nombre del grupo", _GEN, "txt", "ag.Name", bloque="grupo", agrupable=True,
          nota="definición de DelPro: Group.GroupName (el rodeo de HOY)"),
    Campo("AnimalGroupNumber", "Número del grupo", _GEN, "num", "ag.Number", bloque="grupo", agrupable=True),
    Campo("CurrentLactationNumber", "Nº Lactación", _GEN, "num", "r.LactationNumber", bloque="repro", agrupable=True,
          nota="1665 de 1665 vacas coinciden con AnimalDaily.LactationNumber (30/07/2026)"),
    Campo("CurrentDIM", "Días en ordeño", _GEN, "num",
          "CASE WHEN r.IsDryingOff = 1 OR es.DateAndTime IS NOT NULL THEN DATEDIFF(day, r.LastLactationChangeDate, es.DateAndTime) "
          "WHEN b.ExitType IN (6, 7, 8) AND b.ExitDate IS NOT NULL AND @HOY > b.ExitDate THEN DATEDIFF(day, r.LastLactationChangeDate, b.ExitDate) "
          "ELSE DATEDIFF(day, r.LastLactationChangeDate, @HOY) END", bloque="repro", bloques=("ult_secado",),
          nota="la fórmula de DelPro (ReproductionInfo.DIM): de una vaca en ordeño son los días desde el parto hasta «Calcular al» (1664 de 1665 coinciden con AnimalDaily.DIM de DelPro, 30/07/2026); "
               "de una vaca seca, hasta su secado (60 de 60 coinciden con el día de secado que DelPro guarda en el historial de lactancias, HistoryAnimalLactationInfo.DriedDay); de un animal que salió "
               "(descarte, venta o muerte: los tipos de salida 6, 7 y 8 de esta base), hasta su salida. Sin lactancia queda VACÍO (DelPro da 0): así una condición «Días en ordeño ≥ 0» sigue dejando afuera a las terneras y la "
               "recría, que es como la usan los informes guardados. Antes contaba siempre hasta hoy. La parte de los animales que salieron sigue la fórmula "
               "de DelPro pero no se pudo comparar con un dato suyo (el historial casi no trae el fin de la lactancia); falta compararlo con un informe de DelPro"),
    Campo("LastCalvingDate", "Fecha del último parto", _REP, "fecha", "pa.DateAndTime", bloque="parto",
          nota="el último parto del índice de DelPro (coincide con el máximo de los EventCalving en 1.772 de 1.772 animales); difiere de AnimalReproductionInfo.LastLactationChangeDate en ~2% de los animales"),
    Campo("CurrentReproductionStatus", "Estado de la reproducción", _REP, "txt", _ESTADO_REPRO, bloque="repro", verificado=False, agrupable=True,
          valores=tuple(nombre for _, nombre, _ in _ESTADOS_REPRO), equivale=_EQUIVALE_ESTADO_REPRO,
          nota="el código que DelPro guarda en la reproducción (ReproductionInfo.BreedingState, la fórmula del campo en DelPro). Coincide con los datos al 20/11/2026: las 179 con código 1 tienen de 2 a 58 "
               "días de edad y las 2.095 con código 2, 61 o más (el período de ternero del tambo es de 60); las 315 frescas parieron hace 53 días o menos (la espera voluntaria) y las vacas abiertas, hace 54 o "
               "más; y con los eventos desde el 01/06/2026 (después de un parto queda fresca, con un diagnóstico negativo abierta y con uno positivo preñada). Los nombres «Ternera» (código 1) y «Dada de baja» "
               "(código 8: las que salieron) no se vieron escritos en DelPro: falta confirmarlos, y comparar el campo con un informe de DelPro. Las dadas de baja solo aparecen con «Incluir animales descartados»"),
    Campo("SevenDayAverage", "Promedio producción diaria de leche 7 d.", _ORD, "num", "p7.prom7", bloque="prom7",
          unidad="kg", decimales=1,
          nota="1615 de 1615 coinciden con AnimalDaily.AvgYieldPrev7d de DelPro (30/07/2026)"),
    Campo("DaysToPeakLastLactation", "Días al pico en la última lactación", _ORD, "num", "sp.DaysToPeak",
          bloque="lactprev",
          nota="40 de 40 coinciden con dbo.GetDaysToPeakInLactation de DelPro; solo hay datos desde dic-2025"),
    Campo("PeakYieldLastLactation", "Pico en la última lactación", _ORD, "num", "sp.PeakYield", bloque="lactprev",
          unidad="kg", decimales=1, verificado=False,
          nota="de AnimalLactationSummary; la función de DelPro (GetPeakYieldInLactation) no existe en esta base"),

    # ---- Tanda 1 de campos de DelPro (24/11/2026): los «sí/no» de la reproducción, sus fechas y días, y la edad. Cada uno lleva el id que DelPro usa en `DDMReportItem`.
    Campo("InMilk", "En ordeño", _ORD, "txt", _si_no("r.LactationNumber > 0 AND r.IsDryingOff = 0"), bloque="repro", verificado=False, agrupable=True, valores=SI_NO,
          nota="lactancia en curso y no seca (DelPro la filtra así: LactationNumber > 0 AND IsDryingOff = False). Coincide con la leche medida el 29/07/2026: las 1.636 vacas que dieron leche "
               "figuran en ordeño y ninguna de las 3.479 que no figuran dio leche; falta compararla con un informe de DelPro"),
    Campo("ToBeCulled", "Para descarte", _GEN, "txt", _si_no("b.ToBeCulled = 1"), agrupable=True, valores=SI_NO,
          nota="la columna BasicAnimal.ToBeCulled, que es la que DelPro usa en sus filtros (ToBeCulled = False)"),
    Campo("IsPregnant", "Preñada", _REP, "txt", _si_no("r.IsPregnant = 1"), bloque="repro", agrupable=True, valores=SI_NO,
          nota="la columna AnimalReproductionInfo.IsPregnant (DelPro: ReproductionInfo.IsPregnant)"),
    Campo("IsDryingOff", "En secado", _REP, "txt", _si_no("r.IsDryingOff = 1"), bloque="repro", agrupable=True, valores=SI_NO,
          nota="la columna AnimalReproductionInfo.IsDryingOff (DelPro: ReproductionInfo.IsDryingOff); es la vaca seca"),
    Campo("BirthDate", "Fecha de nacimiento", _GEN, "fecha", "b.BirthDate", nota="la columna BasicAnimal.BirthDate"),
    Campo("ExitDate", "Fecha de salida", _GEN, "fecha", "b.ExitDate",
          nota="la columna BasicAnimal.ExitDate; un animal que ya salió solo aparece con «Incluir animales descartados»"),
    Campo("AgeInMonths", "Edad en meses", _GEN, "num", "DATEDIFF(day, b.BirthDate, ISNULL(b.ExitDate, @HOY)) / 30.5", unidad="meses", decimales=1, verificado=False,
          nota="la fórmula de DelPro: la edad en días dividida 30,5 (un decimal); deja de contar cuando el animal salió; falta compararla con un informe de DelPro"),
    Campo("LastInseminationDate", "Fecha de la última inseminación", _REP, "fecha", "ei.DateAndTime", bloque="ult_insem",
          nota="el último evento del índice de DelPro (LatestHistoryIndex.Insemination); DelPro lo reinicia con cada parto, así que una vaca que no se inseminó desde su último parto queda sin fecha "
               "(165 de 165 en la copia local)"),
    Campo("LastAbortionDate", "Fecha del último aborto", _REP, "fecha", "ea.DateAndTime", bloque="ult_aborto",
          nota="el último evento del índice de DelPro (LatestHistoryIndex.Abortion); coincide con el último aborto cargado en 91 de 91 animales"),
    Campo("DaysSinceLastInsemination", "Días desde la última inseminación", _REP, "num", "DATEDIFF(day, ei.DateAndTime, @HOY)", bloque="ult_insem", verificado=False,
          nota="días entre la fecha del índice de DelPro y «Calcular al»; la cuenta es nuestra, falta compararla con un informe de DelPro"),
    Campo("NumberOfInseminations", "Cantidad de inseminaciones", _REP, "num", "ISNULL(hl.InsemCount, 0)", bloque="insem_lact",
          nota="las inseminaciones de la lactancia en curso, del resumen de lactancia de DelPro (InsemCount): coincide con contar los eventos en 433 de 433 vacas; donde DelPro no lo cargó "
               "(167 vacas) no tiene ninguna"),
    Campo("ExpectedCalvingDate", "Fecha esperada de parto", _REP, "fecha", _PARTO_ESPERADO, bloque="repro", bloques=_ADEMAS_PARTO, verificado=False,
          nota="la inseminación efectiva más los días de gestación que el tambo tiene en DelPro, solo de una vaca preñada y que no salió del tambo (la fórmula de DelPro); falta compararla con un informe de DelPro"),
    Campo("DaysToCalving", "Días para el parto", _REP, "num", f"DATEDIFF(day, @HOY, {_PARTO_ESPERADO})", bloque="repro", bloques=_ADEMAS_PARTO, verificado=False,
          nota="días entre «Calcular al» y la fecha esperada de parto (negativo = ya pasó); falta compararlo con un informe de DelPro"),
    Campo("ExpectedDryOffDate", "Fecha esperada de secado", _REP, "fecha", _SECADO_ESPERADO, bloque="repro", bloques=_ADEMAS_SECADO, verificado=False,
          nota="la fecha esperada de parto menos los días de secado que el tambo tiene en DelPro, como la fórmula de DelPro: solo de una vaca que ya parió y que todavía no se secó; falta compararla con un informe de DelPro"),
    Campo("DaysToDryOff", "Días para el secado", _REP, "num", f"DATEDIFF(day, @HOY, {_SECADO_ESPERADO})", bloque="repro", bloques=_ADEMAS_SECADO, verificado=False,
          nota="días entre «Calcular al» y la fecha esperada de secado (negativo = ya pasó); falta compararlo con un informe de DelPro"),

    # ---- Tanda 2 (24/11/2026): punteros del índice de DelPro, el último recuento de células y los promedios de 14, 21 y 30 días.
    Campo("EffectiveInseminationDate", "Fecha de la inseminación efectiva", _REP, "fecha", "ee.DateAndTime", bloque="insem_efectiva",
          nota="el evento al que apunta el índice de DelPro (LatestHistoryIndex.EffectiveInsemination): la inseminación con la que quedó preñada; es la que usan «Partos y secados» y la proyección"),
    Campo("LastPregnancyCheckDate", "Fecha del último diagnóstico de gestación", _REP, "fecha", "CASE WHEN ea.DateAndTime IS NULL OR ep.DateAndTime > ea.DateAndTime THEN ep.DateAndTime END",
          bloque="ult_control", bloques=("ult_aborto",), verificado=False,
          nota="el evento al que apunta el índice de DelPro (LatestHistoryIndex.PregCheck), y vacío si hay un aborto posterior: la fórmula de DelPro; falta compararla con un informe de DelPro"),
    Campo("LastCullDecisionDate", "Fecha de la última decisión de descarte", _GEN, "fecha", "ed.DateAndTime", bloque="ult_descarte", verificado=False,
          nota="la fecha del evento al que apunta el índice de DelPro (LatestHistoryIndex.CullDecision); falta confirmar si DelPro muestra esa fecha o la del descarte previsto"),
    Campo("DaysPregnant", "Días de preñez", _REP, "num", f"CASE WHEN {_PRENEZ_VIGENTE} THEN DATEDIFF(day, ee.DateAndTime, @HOY) END", bloque="repro", bloques=("insem_efectiva",),
          verificado=False, nota="días desde la inseminación efectiva hasta «Calcular al», solo de una vaca preñada; la cuenta es nuestra, falta compararla con un informe de DelPro"),
    Campo("LatestSCC", "Último recuento de células somáticas", _ORD, "num", "sc.valor", bloque="ult_scc", unidad="mil/ml", verificado=False,
          nota="el SCC del último control lechero que trae recuento (MilkTest, en miles de células por ml, como lo guarda DelPro); falta compararlo con un informe de DelPro"),
    # «De ayer» y «de hoy» como los llama DelPro (decisión del usuario, 24/11/2026): ayer es el día anterior a «Calcular al» y hoy, ese día. Quien mira una copia de la base lo sabe.
    Campo("YieldYesterday", "Producción de leche de ayer", _ORD, "num", "CASE WHEN ly.TotalYield > 0 THEN ly.TotalYield END", bloque="leche_ayer", unidad="kg", decimales=1, verificado=False,
          nota="el total del día anterior a «Calcular al» en AnimalDaily (una fila por animal y día); como en DelPro, un día sin leche queda vacío y no en 0. Falta compararlo con un informe de DelPro. "
               "Relativo a esa fecha: en una copia de la base es «ayer» de los datos"),
    Campo("YieldToday", "Producción de leche de hoy", _ORD, "num", "lh.TotalYield", bloque="leche_hoy", unidad="kg", decimales=1, verificado=False,
          nota="el total del día de «Calcular al» en AnimalDaily; el día en curso suele estar a medio cargar (DelPro consolida al cierre); falta compararlo con un informe de DelPro"),
    Campo("CMSFourteenDayAverage", "Promedio producción diaria de leche 14 d.", _ORD, "num", "p14.prom14", bloque="prom14", unidad="kg", decimales=1, verificado=False,
          nota="igual que el de 7 días (días con leche y con el total válido, de los 14 anteriores a «Calcular al»); falta compararlo con un informe de DelPro"),
    Campo("CMSTwentyOneDayAverage", "Promedio producción diaria de leche 21 d.", _ORD, "num", "p21.prom21", bloque="prom21", unidad="kg", decimales=1, verificado=False,
          nota="igual que el de 7 días, con 21 días; falta compararlo con un informe de DelPro"),
    Campo("CMSThirtyDayAverage", "Promedio producción diaria de leche 30 d.", _ORD, "num", "p30.prom30", bloque="prom30", unidad="kg", decimales=1, verificado=False,
          nota="igual que el de 7 días, con 30 días; falta compararlo con un informe de DelPro"),

    # ---- Tanda 3a (24/11/2026): lo barato que queda (ver `tests/test_informes_tanda3a.py`). Todos sin comparar contra un informe de DelPro.
    Campo("LatestSCCTestDate", "Fecha del último recuento de células somáticas", _ORD, "fecha", "sc.fecha", bloque="ult_scc", verificado=False,
          nota="la fecha del último control lechero que trae el recuento; falta compararla con un informe de DelPro"),
    Campo("LatestFat", "Última grasa", _ORD, "num", "gr.valor", bloque="ult_grasa", unidad="%", decimales=1, verificado=False,
          nota="la grasa (%) del último control lechero que la trae; falta compararla con un informe de DelPro"),
    Campo("LatestFatDate", "Fecha de la última grasa", _ORD, "fecha", "gr.fecha", bloque="ult_grasa", verificado=False,
          nota="la fecha del último control lechero que trae la grasa; falta compararla con un informe de DelPro"),
    Campo("LatestProtein", "Última proteína", _ORD, "num", "pr.valor", bloque="ult_proteina", unidad="%", decimales=1, verificado=False,
          nota="la proteína (%) del último control lechero que la trae; falta compararla con un informe de DelPro"),
    Campo("LatestMilkTestYield", "Último rendimiento del control lechero", _ORD, "num", "rd.valor", bloque="ult_rend", unidad="kg", decimales=1, verificado=False,
          nota="los kg del último control lechero que trae el rendimiento; falta compararlo con un informe de DelPro"),
    Campo("LatestMilkTestYieldDate", "Fecha del último rendimiento del control", _ORD, "fecha", "rd.fecha", bloque="ult_rend", verificado=False,
          nota="la fecha del último control lechero que trae el rendimiento; falta compararla con un informe de DelPro"),
    Campo("AgeInDays", "Edad en días", _GEN, "num", "DATEDIFF(day, b.BirthDate, ISNULL(b.ExitDate, @HOY))", verificado=False,
          nota="días entre el nacimiento y «Calcular al», o hasta la salida si el animal salió (DelPro lo corta en la salida de un animal descartado o muerto; acá, de cualquier salida: no se sabe qué "
               "código de ExitType es cada una); falta compararla con un informe de DelPro"),
    Campo("Sex", "Sexo", _GEN, "txt", "CASE b.Sex WHEN 2 THEN 'Hembra' WHEN 1 THEN 'Macho' END", agrupable=True, valores=("Hembra", "Macho"), equivale=(("1", "Macho"), ("2", "Hembra")), verificado=False,
          nota="BasicAnimal.Sex: 2 = hembra (9.934 animales, los 5.911 con lactancia son todos 2) y 1 = macho (492, ninguno con lactancia); es la lectura de los datos, falta confirmarla con un informe de DelPro"),
    Campo("DaysSinceLastGroupChange", "Días desde el último cambio de rodeo", _GEN, "num", "DATEDIFF(day, eg.DateAndTime, @HOY)", bloque="cambio_grupo", verificado=False,
          nota="días entre el último cambio de rodeo (el índice de DelPro) y «Calcular al»; la cuenta es nuestra, falta compararla con un informe de DelPro"),
    Campo("PreviousGroupNumber", "Número del rodeo anterior", _GEN, "num", "gp.Number", bloque="cambio_grupo", verificado=False,
          nota="el número del rodeo del que venía en su último cambio (EventGroupChange.OldGroup); falta compararlo con un informe de DelPro"),
    Campo("PrevCalvingDate", "Fecha del parto anterior", _REP, "fecha", "hp.StartDate", bloque="lact_ant", verificado=False,
          nota="el inicio de la lactancia anterior en el resumen de DelPro: coincide con el penúltimo parto cargado en 382 de 388 vacas; falta compararla con un informe de DelPro"),
    Campo("LastBcsValue", "Última condición corporal (cámara)", "Condición corporal", "num", "bu.valor", bloque="bcs_ultimo", decimales=1, tabla="BcsDailyData", verificado=False,
          nota="el último valor de la cámara (BcsDailyData); solo en los tambos con cámara; falta compararlo con un informe de DelPro"),
    Campo("LastBcsDryOffValue", "Condición corporal al secado", "Condición corporal", "num", "bm.secado", bloque="bcs_marcados", decimales=1, tabla="BcsDailyData", verificado=False,
          nota="el valor de la cámara que DelPro marca para el secado (IsValueForLastBcsDryOff); falta compararlo con un informe de DelPro"),
    Campo("LastBcsCalvingValue", "Condición corporal al parto", "Condición corporal", "num", "bm.parto", bloque="bcs_marcados", decimales=1, tabla="BcsDailyData", verificado=False,
          nota="el valor de la cámara que DelPro marca para el último parto (IsValueForLastCalving); falta compararlo con un informe de DelPro"),
    Campo("LastBcsValue190DaysPregnant", "Condición corporal a los 190 días de preñez", "Condición corporal", "num", "bm.p190", bloque="bcs_marcados", decimales=1, tabla="BcsDailyData",
          verificado=False, nota="el valor de la cámara que DelPro marca a los 190 días de preñez (IsValueForLastBcs190DaysPregnant); falta compararlo con un informe de DelPro"),

    # ---- Tanda 3b (24/11/2026): los «pesados» (se leen con una sola pasada por tabla de eventos) y los que DelPro define con una fórmula que ahora se conoce. Todos ⚠.
    Campo("IsBred", "Inseminada y no preñada", _REP, "txt", _si_no("r.IsInseminated = 1 AND r.IsPregnant = 0"), bloque="repro", agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: IsInseminated = True AND IsPregnant = False, sobre las columnas de AnimalReproductionInfo; falta compararla con un informe de DelPro"),
    Campo("AgeAtFirstCalving", "Edad al primer parto", _REP, "num", "DATEDIFF(month, b.BirthDate, h1.StartDate) - CASE WHEN DAY(b.BirthDate) > DAY(h1.StartDate) THEN 1 ELSE 0 END",
          bloque="lact_1", unidad="meses", verificado=False,
          nota="meses entre el nacimiento y el inicio de la primera lactancia (el resumen de lactancia de DelPro); coincide el mismo día con el primer parto o aborto cargado en 498 de 498 vacas "
               "(25 meses de media). DelPro lo muestra en años y meses; falta compararlo con un informe de DelPro"),
    Campo("LatestPregCheckResult", "Resultado del último diagnóstico de gestación", _REP, "txt", _PREGCHECK, bloque="pregcheck_result", agrupable=True, valores=("Negativo", "Positivo", "Dudoso"),
          equivale=(("Negative", "Negativo"), ("Positive", "Positivo"), ("Uncertain", "Dudoso")), verificado=False,
          nota="la fórmula de DelPro sobre el último diagnóstico de gestación y el último aborto del índice. Resultado 0 = negativo (ninguna de las 824 vacas está preñada), 1 = positivo (2.396 de "
               "3.624 están preñadas hoy), 2 = dudoso (3 en toda la base; DelPro lo llama Uncertain). Los nombres 1 y 2 se deducen: falta compararlo con un informe de DelPro"),
    Campo("TransponderID", "Transponder", _GEN, "txt", "b.TransponderID", nota="la columna BasicAnimal.TransponderID (texto, con ceros a la izquierda)", verificado=False),
    Campo("TransponderIDNumeric", "Número del transponder", _GEN, "txt", _TRANSPONDER_NUMERO, verificado=False,
          nota="BasicAnimal.TransponderID pasado a número (sin los ceros de la izquierda), como la función de DelPro; se muestra como texto para que no lleve separadores de miles"),
    Campo("CMSTransponderID", "Número del transponder (CMS)", _GEN, "txt", _TRANSPONDER_NUMERO, verificado=False,
          nota="lo mismo que el número del transponder: la fórmula de DelPro lo pasa a entero largo; se muestra como texto para que no lleve separadores de miles"),
    Campo("HDXTransponderID", "Transponder HDX", _GEN, "txt", "CASE WHEN b.TransponderType = 1 THEN b.TransponderID END", verificado=False,
          nota="el transponder de los animales con TransponderType = 1 (HDX), como la fórmula de DelPro; falta compararlo con un informe de DelPro"),

    Campo("LastCutDateTimeSortingConfirmed", "Última separación confirmada", _TRA, "fecha", "sg.confirmado", bloque="separacion", verificado=False,
          nota="la fecha y hora del corte más reciente en que la puerta de separación sí separó al animal (CMSSortResultEvent.IsAnimalSorted); en la base del 20/11/2026 el registro solo cubre 8 días"),
    Campo("CMSDaysSinceLastSort", "Días desde la última separación", _TRA, "num", "CASE WHEN sg.confirmado < DATEADD(day, 1, @HOY) THEN DATEDIFF(day, sg.confirmado, @HOY) END", bloque="separacion",
          unidad="días", verificado=False, nota="días entre la última separación confirmada y «Calcular al»; la cuenta es de DelPro, falta compararla con un informe suyo"),
    Campo("LastCutIdTime", "Última identificación en la puerta de separación", _TRA, "fecha", "sg.cut_id", bloque="separacion", verificado=False,
          nota="la hora de identificación (CutIdTime) del evento más nuevo de la puerta de separación del animal; falta compararla con un informe de DelPro"),

    # Salud: el último diagnóstico (un tratamiento de tipo 0 o un evento sin tratamiento), la última vacunación (tipo 1) y el último protocolo de IA a tiempo fijo (tipo 2). La base del 20/11/2026 solo
    # tiene eventos de tipo 0 y sin tratamiento: los campos de vacunación y de IA a tiempo fijo no se pudieron probar con datos (otros tambos sí los usan).
    Campo("DateOfLatestDiagnosisTreatmentEvent", "Fecha del último diagnóstico", _SAL, "fecha", "dgn.fecha", bloque="diag_ult", verificado=False,
          nota="el último evento de diagnóstico y tratamiento del animal (tratamiento de tipo 0 o sin tratamiento, como DelPro); falta compararlo con un informe de DelPro"),
    Campo("DaysSinceLatestTreatmentFromTreatmentEvent", "Días desde el último diagnóstico", _SAL, "num", "DATEDIFF(day, dgn.fecha, @HOY)", bloque="diag_ult", unidad="días", verificado=False,
          nota="días entre el último diagnóstico y «Calcular al»; falta compararlo con un informe de DelPro"),
    Campo("DiagnosisFromDiagnosisTreatmentEvent", "Último diagnóstico", _SAL, "txt", "dgn.diagnostico", bloque="diag_ult", verificado=False,
          nota="el nombre del diagnóstico del último evento (la lista de textos de DelPro: Neumonia, Mastitis…); falta compararlo con un informe de DelPro"),
    Campo("DiagnosisLocationFromDiagnosisTreatmentEvent", "Ubicación del último diagnóstico", _SAL, "txt", "dgn.ubicacion", bloque="diag_ult", verificado=False,
          nota="la ubicación del último diagnóstico (la lista de textos de DelPro; «(-)» es sin ubicación); falta compararla con un informe de DelPro"),
    Campo("LatestDiagnosisCategory", "Categoría del último diagnóstico", _SAL, "txt", "dgn.categoria", bloque="diag_ult", agrupable=True, verificado=False,
          nota="la categoría del diagnóstico del último evento (Probl.Respiratorios, Prob.Ubre…); falta compararla con un informe de DelPro"),
    Campo("TreatmentFromDiagnosisTreatmentEvent", "Último tratamiento", _SAL, "txt", "dgn.tratamiento", bloque="diag_ult", verificado=False,
          nota="el tratamiento del último diagnóstico; vacío si el evento no tiene tratamiento; falta compararlo con un informe de DelPro"),
    Campo("TreatmentStartDate", "Inicio del último tratamiento", _SAL, "fecha", "dgn.fecha", bloque="diag_ult", verificado=False,
          nota="el inicio del tratamiento del último diagnóstico: la fecha del evento; falta compararla con un informe de DelPro"),
    Campo("TreatmentEndDate", "Fin del último tratamiento", _SAL, "fecha", "dgn.fin", bloque="diag_ult", verificado=False,
          nota="DiagnosisTreatmentEvent.TreatmentEndDate del último diagnóstico; falta compararla con un informe de DelPro"),
    Campo("TreatmentDrugsAndDosage", "Medicamentos y dosis del último tratamiento", _SAL, "txt", "dgn.descripcion", bloque="diag_ult", verificado=False,
          nota="DiagnosisTreatmentEvent.DescriptionReport del último diagnóstico; falta compararlo con un informe de DelPro"),
    Campo("TreatmentDaysRemaining", "Días que le quedan al tratamiento", _SAL, "num", "CASE WHEN dgn.fin > @HOY THEN DATEDIFF(hour, @HOY, dgn.fin) / 24.0 END", bloque="diag_ult", unidad="días",
          decimales=1, verificado=False,
          nota="días entre «Calcular al» y el fin del último tratamiento, si todavía no terminó; DelPro lo cuenta hasta el momento exacto, acá desde el día de «Calcular al»"),
    Campo("DateOfLatestVaccinationDiagnosisTreatmentEvent", "Fecha de la última vacunación", _SAL, "fecha", "dvc.fecha", bloque="diag_vacuna", verificado=False,
          nota="el último evento con un tratamiento de tipo 1 (vacunación); sin datos en la base del 20/11/2026: sin probar con datos"),
    Campo("TreatmentFromVaccinationDiagnosisTreatmentEvent", "Última vacuna", _SAL, "txt", "dvc.tratamiento", bloque="diag_vacuna", verificado=False,
          nota="el nombre del tratamiento de la última vacunación; sin datos en la base del 20/11/2026: sin probar con datos"),
    Campo("DaysSinceLatestVaccinationDiagnosisTreatmentEvent", "Días desde la última vacunación", _SAL, "num", "DATEDIFF(day, dvc.fecha, @HOY)", bloque="diag_vacuna", unidad="días", verificado=False,
          nota="días entre la última vacunación y «Calcular al»; sin datos en la base del 20/11/2026: sin probar con datos"),
    Campo("DateOfTimedAITreatmentEvent", "Fecha del último protocolo de IA a tiempo fijo", _SAL, "fecha", "dsc.fecha", bloque="diag_sincro", verificado=False,
          nota="el último evento con un tratamiento de tipo 2 (IA a tiempo fijo); sin datos en la base del 20/11/2026: sin probar con datos"),
    Campo("TreatmentFromTimedAIDiagnosisTreatmentEvent", "Último protocolo de IA a tiempo fijo", _SAL, "txt", "dsc.tratamiento", bloque="diag_sincro", verificado=False,
          nota="el nombre del tratamiento del último protocolo de IA a tiempo fijo; sin datos en la base del 20/11/2026: sin probar con datos"),
    Campo("DaysSinceLatestTreatmentFromTimedAITreatmentEvent", "Días desde el último protocolo de IA a tiempo fijo", _SAL, "num", "DATEDIFF(day, dsc.fecha, @HOY)", bloque="diag_sincro", unidad="días",
          verificado=False, nota="días entre el último protocolo de IA a tiempo fijo y «Calcular al»; sin datos en la base del 20/11/2026: sin probar con datos"),
    Campo("LatestDiagnosisTreatmentEventDate", "Fecha del último evento de salud", _SAL, "fecha", "dto.fecha", bloque="diag_todo", verificado=False,
          nota="la fecha del último evento de diagnóstico y tratamiento de cualquier tipo (diagnóstico, vacunación o IA a tiempo fijo); falta compararla con un informe de DelPro"),

    Campo("MilkingYesterday", "Ordeños de ayer", _ORD, "num", "ISNULL(oa.n, 0)", bloque="ordenos_ayer", verificado=False,
          nota="las sesiones de leche con producción del registro diario de ayer (el día anterior a «Calcular al», como «Producción de leche de ayer»); sin ordeños es 0, como el Count() de DelPro"),
)}


# ====================================================================================================================================================================================
# Tanda 4 (25/11/2026): los campos que el cliente eligió traer de DelPro y todavía faltaban (el cuadro «Campos que faltan» de «Traer de DelPro…»). Todos ⚠: cada uno sale de la fórmula que DelPro
# guarda en `DDMReportItem.Expression`, pero ninguno se comparó con un informe de DelPro. Ver `tests/test_informes_tanda4.py`.
#
# **Los campos con parámetro.** DelPro guarda el valor del parámetro de una columna (el número de ordeño, la sesión, los días en ordeño...) como una fila `ReportItemParameter` de `AbstractSetting`
# (`ReportItemInstance` = la columna): la nota de la tanda 3b que decía que «el informe no guarda el parámetro» era falsa. Acá cada valor que el tambo usa es un campo propio, con el id
# `<campo de DelPro>_<valor>`, y `Campo.item` + `Campo.parametros` le dicen al importador a cuál corresponde cada columna.
# ====================================================================================================================================================================================
_ORD_AYER = "Ordeño de ayer, por número de ordeño"
_ORD_HOY = "Ordeño de hoy, por número de ordeño"
_ORD_SES = "Ordeño por sesión"
_BCS = "Condición corporal"
_SIN_COMPARAR = "falta compararlo con un informe de DelPro"


def _variante(item: str, param: str, valor, etiqueta: str, categoria: str, tipo: str, expr: str, **kw) -> Campo:
    """Un campo de DelPro con parámetro, fijado a UN valor: su id es `<item>_<valor>`."""
    return Campo(f"{item}_{valor}", etiqueta, categoria, tipo, expr, item=item, parametros=((param, str(valor)),), verificado=False, **kw)


# (columna del bloque, campo de DelPro «de ayer», campo de DelPro «de hoy», nombre, tipo, unidad, decimales, qué mide)
_MEDIDAS_ORDENO = (
    ("pico", "PeakFlowYesterdayMilkingNumber", "PeakFlowTodayMilkingNumber", "Flujo máximo", "num", "kg/min", 1, "el flujo máximo del ordeño (CMSMilkYield.PeakFlow), de un ordeño con leche"),
    ("retiro", "CMSTakeOffFlowYesterday", "CMSTakeOffFlowToday", "Flujo de retiro", "num", "kg/min", 2,
     "el flujo al que se soltó la pezonera (CMSMilkYield.TakeOffFlow), promedio de los ordeños con leche"),
    ("flujo", "AvgMilkFlowYesterdayMilking", "AvgFlowTodayMilkingNumber", "Flujo promedio", "num", "kg/min", 1, "el flujo promedio del ordeño (CMSMilkYield.AverageFlow), de los ordeños con leche"),
    ("dur", "MilkDurationYesterdayMilkingNumber", "MilkDurationTodayMilkingNumber", "Duración del ordeño", "num", "s", 0,
     "los segundos entre el comienzo y el fin del ordeño (el mayor, si hubo más de uno con leche); DelPro los muestra como mm:ss"),
    ("leche", "YieldYesterdayMilkingNumber", "YieldTodayMilkingNumber", "Leche del ordeño", "num", "kg", 2, "los kg del ordeño (la suma de los ordeños con leche)"),
    ("forz", "ForcedRetractYesterdayMilking", "ForcedRetractTodayMilking", "Retirada forzada", "txt", "", 0,
     "«Sí» si en ese ordeño se retiró la pezonera a la fuerza (CMSMilkYield.ForcedRetract); sin ordeño es «No», como el Exists() de DelPro"),
    ("idt", "IdTimeYesterdayMilkingNumber", "IdTimeTodayMilkingNumber", "Hora de identificación", "txt", "", 0,
     "la hora (hh:mm:ss) en que se identificó a la vaca para ese ordeño (MilkingDeviceVisit.IDTime)"),
    # Tanda 5. Un campo de DelPro que existe solo de ayer o solo de hoy lleva `None` en el otro día.
    ("tr0", "FlowZeroToFifteenYesterdayForMilking", "FlowZeroToFifteenTodayForMilking", "Flujo de 0 a 15 s", "num", "kg/min", 2,
     "el flujo de los primeros 15 segundos del ordeño (CMSMilkYield.Flow0To15), de un ordeño con leche"),
    ("tr1", "FlowFifteentoThirtyYesterdayForMilking", "FlowFifteentoThirtyTodayForMilking", "Flujo de 15 a 30 s", "num", "kg/min", 2,
     "el flujo de los segundos 15 a 30 del ordeño (CMSMilkYield.Flow15To30), de un ordeño con leche"),
    ("tr2", "FlowThirtyToSixtyYesterdayForMilking", "FlowThirtyToSixtyTodayForMilking", "Flujo de 30 a 60 s", "num", "kg/min", 2,
     "el flujo de los segundos 30 a 60 del ordeño (CMSMilkYield.Flow30To60), de un ordeño con leche"),
    ("tr3", "FlowSixtyTo120YesterdayForMilking", "FlowSixtyTo120TodayForMilking", "Flujo de 60 a 120 s", "num", "kg/min", 2,
     "el flujo de los segundos 60 a 120 del ordeño (CMSMilkYield.Flow60To120), de un ordeño con leche"),
    ("bajo", "CMSLowMilkFlowYesterday", None, "Tiempo con flujo bajo", "num", "%", 1,
     "el porcentaje del ordeño que pasó con flujo bajo: los segundos de flujo bajo (CMSMilkYield.LowFlowDurationInSec) sobre la duración del ordeño, de un ordeño con leche"),
    ("mpc", None, "MpcNumberTodayMilkingNumber", "Puesto de ordeño", "num", "", 0, "el número del puesto de la sala donde se ordeñó (CMSMpcDevice.MpcNumber)"),
    # Tanda 6: los primeros 2 minutos, de la fórmula de DelPro (ver `_PRIMEROS_2MIN`)
    ("p2", "YieldFirst2MinYesterdayMilking", "YieldFirst2MinTodayMilking", "Leche en los primeros 2 min", "num", "kg", 2,
     "los kg de leche de los primeros 2 minutos del ordeño, de los flujos de la curva (DelPro: 0-15 s × 0,25 + 15-30 s × 0,25 + 30-60 s × 0,5 + 60-120 s); el mayor, si hubo más de un ordeño"),
    ("pp2", "YieldFirst2MinPercentageYesterdayMilking", "YieldFirst2MinPercentageTodayMilking", "Leche en los primeros 2 min, % del ordeño", "num", "%", 1,
     "la leche de los primeros 2 minutos sobre la leche total del ordeño (DelPro: solo de un ordeño con leche); el mayor, si hubo más de un ordeño"),
)


def _campos_por_ordeno(numeros=_NUMEROS, bloques=(("ord_ayer", "oy"), ("ord_hoy", "oh"))) -> list:
    """Cada medida de ordeño, de ayer y de hoy, para el 1.º, el 2.º y el 3.º ordeño de la vaca: 7 × 2 × 3 = 42 campos que salen de dos bloques (uno por día). Tanda 5: 4 flujos por tramo × 2 × 3, más
    el flujo bajo (solo de ayer) y el puesto (solo de hoy): 24 + 3 + 3 campos más. Tanda 6: la leche de los primeros 2 minutos y su porcentaje, × 2 × 3: 12 campos más. Tanda 7: las mismas medidas
    del 4.º ordeño (`numeros`), con sus bloques de ayer y de hoy (`bloques`: (id, alias))."""
    campos = []
    (bloque_ayer, alias_ayer), (bloque_hoy, alias_hoy) = bloques
    for col, item_ayer, item_hoy, nombre, tipo, unidad, dec, que in _MEDIDAS_ORDENO:
        for ayer, item, bloque, alias, cat, dia in ((True, item_ayer, bloque_ayer, alias_ayer, _ORD_AYER, "el día anterior a «Calcular al»"),
                                                    (False, item_hoy, bloque_hoy, alias_hoy, _ORD_HOY, "el día de «Calcular al»")):
            if item is None:
                continue
            for n in numeros:
                expr = (_si_no(f"ISNULL({alias}.{col}{n}, 0) = 1") if col == "forz" else f"CONVERT(varchar(8), {alias}.{col}{n}, 108)" if col == "idt"
                        else f"100.0 * {alias}.bajo{n} / NULLIF({alias}.dur{n}, 0)" if col == "bajo" else f"{alias}.{col}{n}")
                extra = dict(valores=SI_NO, agrupable=True) if col == "forz" else {}
                campos.append(_variante(item, "MilkingNumber", n, f"{nombre} · ordeño {n} de {'ayer' if ayer else 'hoy'}", cat, tipo, expr, bloque=bloque, unidad=unidad, decimales=dec, **extra,
                                        nota=f"{que}. Es el ordeño nº {n} de la vaca en {dia} (DelPro: MilkingNumber = {n}); en una copia de la base es el «{'ayer' if ayer else 'hoy'}» de los datos. "
                                             "Falta compararlo con un informe de DelPro"))
    return campos


def _campos_por_sesion() -> list:
    """La leche de cada sesión de la sala (1 a 3), de ayer y de hoy. Una vaca que faltó a una sesión tiene su ordeño en la siguiente: la sesión no es el número de ordeño."""
    return [_variante(item, "SessionNumber", k, f"Leche de la sesión {k} de {'ayer' if ayer else 'hoy'}", _ORD_SES, "num", f"{alias}.sesion{k}", bloque=bloque, unidad="kg", decimales=2,
                      nota=f"la suma de los kg de los ordeños con leche de la sesión {k} de la sala (SessionMilkYield.SessionNo = {k}) en {dia} (DelPro: SessionNumber = {k}); "
                           "falta compararla con un informe de DelPro")
            for ayer, item, bloque, alias, dia in ((True, "YieldYesterdayForAllMilkingInSession", "ord_ayer", "oy", "el día anterior a «Calcular al»"),
                                                    (False, "YieldTodayForAllMilkingInSession", "ord_hoy", "oh", "el día de «Calcular al»"))
            for k in _NUMEROS]


CATALOGO.update({c.id: c for c in (
    # ---- Sí/no y fechas que salen de punteros o de columnas
    Campo("IsExited", "Ya salió del tambo", _GEN, "txt", _si_no("b.ExitDate IS NOT NULL"), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: NOT IsNull(ExitDate). Un animal que ya salió solo aparece con «Incluir animales descartados»; " + _SIN_COMPARAR),
    Campo("PossiblyInWrongGroup", "Posiblemente en el rodeo equivocado", _ORD, "txt", _si_no("lv.CurrentGroup IS NOT NULL AND lv.VisitedInGroup IS NOT NULL AND lv.CurrentGroup <> lv.VisitedInGroup"),
          bloque="ult_visita", agrupable=True, valores=SI_NO, verificado=False,
          nota="la visita de su último ordeño (la fórmula de DelPro): «Sí» si el rodeo de la vaca al pasar (CMSDeviceVisit.CurrentGroup) no es el que se ordeñaba (VisitedInGroup). DelPro no guarda "
               "el resultado en la base: esa comparación es una lectura de los datos (2 % de las últimas visitas) y falta confirmarla con un informe de DelPro; sin rodeo registrado es «No»"),
    Campo("MilkedGroupNumber", "Número del rodeo del último ordeño", _ORD, "num", "lg.Number", bloque="ult_visita", verificado=False,
          nota="el número del rodeo en que pasó en su último ordeño (CMSDeviceVisit.VisitedInGroup), como la fórmula de DelPro; " + _SIN_COMPARAR),
    Campo("CMSDaysSinceLastMilking", "Días desde el último ordeño", _ORD, "num", "DATEDIFF(day, CAST(lm.BeginTime AS date), @HOY)", bloque="ult_visita", unidad="días", verificado=False,
          nota="días entre el día de su último ordeño (el que apunta el índice de DelPro, LatestHistoryIndex.SessionMilk) y «Calcular al»; " + _SIN_COMPARAR),
    Campo("LastIdTime", "Última identificación en la sala", _ORD, "fecha", "li.fecha", bloque="ult_idtime", verificado=False,
          nota="la hora de identificación más nueva de todas sus visitas a la sala (MilkingDeviceVisit.IDTime), también las que no dieron leche; " + _SIN_COMPARAR),
    Campo("LastSessionStartTime", "Inicio de la sesión de ordeño en curso", _ORD, "fecha", "se.inicio", bloque="sesion_actual", verificado=False,
          nota="el inicio de la última sesión de la sala que todavía no terminó (DeviceSessionHistory sin fin): es el MISMO valor para todos los animales, porque la función de DelPro "
               "(dbo.GetLastOngoingSessionStartTime) no mira al animal; vacío si no hay una sesión en curso. En una copia de la base es la sesión que estaba abierta al hacerla"),
    Campo("LastDryOffDate", "Fecha del último secado", _REP, "fecha", "es.DateAndTime", bloque="ult_secado", verificado=False,
          nota="el evento al que apunta el índice de DelPro (LatestHistoryIndex.DryOff); DelPro lo reinicia con cada parto, así que una vaca que no se secó desde su último parto queda sin fecha; " + _SIN_COMPARAR),
    _variante("LatestEventDate", "ObjectType", 99, "Fecha de la última inseminación (todas las lactancias)", _REP, "fecha", "lie.fecha", bloque="insem_todas",
              nota="la fecha del último evento de inseminación del animal, de cualquier lactancia (DelPro: LatestEventDate con el tipo de evento 99, EventInsemination); a diferencia de «Fecha de la "
                   "última inseminación», que DelPro reinicia con cada parto; " + _SIN_COMPARAR),
    Campo("PregCheckDue", "Control de gestación por hacer", _REP, "txt",
          _si_no("r.ExpectedPregnancyCheckDate IS NOT NULL AND rs.aviso_diag_act = 1 AND @HOY >= DATEADD(day, -rs.aviso_diag, CAST(r.ExpectedPregnancyCheckDate AS date))"),
          bloque="repro", bloques=("ajustes",), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: tiene fecha prevista de control de gestación y «Calcular al» llegó a esa fecha menos los días de aviso que el tambo tiene configurados en DelPro (aviso previo al "
               "control de gestación, hoy 0), si ese aviso está activo. Se asume que esos días son el ajuste 13 de ReproductionSetting; " + _SIN_COMPARAR),
    Campo("DryOffDue", "Secado por hacer", _REP, "txt",
          _si_no(f"r.LactationNumber > 0 AND rs.aviso_secado_act = 1 AND {_SECADO_ESPERADO} IS NOT NULL AND @HOY >= DATEADD(day, -rs.aviso_secado, CAST({_SECADO_ESPERADO} AS date))"),
          bloque="repro", bloques=_ADEMAS_SECADO, agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: tiene fecha de secado esperada y «Calcular al» llegó a esa fecha menos los días de atención antes del secado que el tambo tiene en DelPro (hoy 15), si está "
               "activa. Se asume que esos días son el ajuste 14 de ReproductionSetting; " + _SIN_COMPARAR),

    # ---- Leche: días anteriores y lactancia en curso
    Campo("CMSMilkYieldTotalYesterday", "Leche de ayer, suma de los ordeños", _ORD, "num", "oy.total", bloque="ord_ayer", unidad="kg", decimales=2, verificado=False,
          nota="la suma de los kg de TODOS sus ordeños del día anterior a «Calcular al» (SessionMilkYield); difiere de «Producción de leche de ayer» (el total del registro diario) en ~2 % de las vacas; " + _SIN_COMPARAR),
    Campo("CMSMilkingsTodayCount", "Ordeños de hoy", _ORD, "num", "ISNULL(oh.n, 0)", bloque="ord_hoy", verificado=False,
          nota="los ordeños con leche del día de «Calcular al»; sin ordeños es 0, como el Count() de DelPro. El día en curso suele estar a medio cargar; " + _SIN_COMPARAR),
    Campo("SevenDayAvgDuration", "Duración promedio del ordeño, 7 días", _ORD, "num", "o7.dur", bloque="ord_7d", unidad="s", verificado=False,
          nota="los segundos promedio entre el comienzo y el fin de sus ordeños con leche de los 7 días anteriores a «Calcular al»; DelPro lo muestra como días, minutos y segundos; " + _SIN_COMPARAR),
    Campo("AvgMilkingsPerDayLast7Days", "Ordeños por día, 7 días", _ORD, "num", "CAST(o7.ordenos AS float) / NULLIF(d7.dias, 0)", bloque="ord_7d", bloques=("dias_7d",), decimales=1, verificado=False,
          nota="los ordeños con más de 100 g de los 7 días anteriores a «Calcular al» sobre los días con leche de ese período (la fórmula de DelPro); " + _SIN_COMPARAR),
    _variante("AccumulatedTotalYieldInDIMInCurrentLactation", "DIM", 305, "Leche acumulada hasta los 305 días en ordeño", _ORD, "num", "NULLIF(ac305.total, 0)", bloque="leche_hasta_305", unidad="kg", decimales=2,
              nota="la suma de la leche diaria de la lactancia en curso hasta el día 305 en ordeño, del historial de DelPro (HistoryAnimalDailyData, como dbo.GetTotalYieldInDIMInLactation); "
                   "sin leche es vacío; " + _SIN_COMPARAR),
    _variante("TotalYieldInSelectedDIMInCurrentLactation", "DIM", 305, "Leche del día 305 en ordeño", _ORD, "num", "d305.leche", bloque="leche_dia_305", unidad="kg", decimales=2,
              nota="los kg del registro diario de la lactancia en curso en el día 305 en ordeño (AnimalDaily.DIM = 305, con leche); " + _SIN_COMPARAR),
    _variante("AvgDailyYieldOnDayOffset7Days", "DayOffset", 30, "Promedio de 7 días de la leche, hace 30 días", _ORD, "num", "a30.prom", bloque="prom7_hace_30", unidad="kg", decimales=2,
              nota="el promedio de los 7 días anteriores (AnimalDaily.AvgYieldPrev7d) del registro diario de 30 días antes de «Calcular al», de la lactancia en curso; " + _SIN_COMPARAR),

    # ---- Condición corporal de la cámara
    Campo("BcsValueYesterday", "Condición corporal de ayer (cámara)", _BCS, "num", "bay.valor", bloque="bcs_ayer", decimales=1, tabla="BcsDailyData", verificado=False,
          nota="el valor de la cámara (BcsDailyData) del día anterior a «Calcular al»; " + _SIN_COMPARAR),
    Campo("DaysSinceLastBcsValue", "Días desde la última condición corporal", _BCS, "num", "DATEDIFF(day, bu.fecha, @HOY)", bloque="bcs_ultimo", unidad="días", tabla="BcsDailyData", verificado=False,
          nota="días entre la última lectura de la cámara y «Calcular al»; " + _SIN_COMPARAR),
    Campo("LastBcsTrendTwoWeeks", "Tendencia de la condición corporal, 2 semanas", _BCS, "num", "bu.t2", bloque="bcs_ultimo", decimales=2, tabla="BcsDailyData", verificado=False,
          nota="el cambio de condición corporal de las últimas 2 semanas en la última lectura de la cámara (BcsDailyData.TrendValueTwoWeeks). DelPro lo llama TrendTwoWeeksReport y no se sabe si muestra este "
               "número o su categoría (0 a 5); " + _SIN_COMPARAR),
    Campo("LastBcsTrendFourWeeks", "Tendencia de la condición corporal, 4 semanas", _BCS, "num", "bu.t4", bloque="bcs_ultimo", decimales=2, tabla="BcsDailyData", verificado=False,
          nota="el cambio de condición corporal de las últimas 4 semanas en la última lectura de la cámara (BcsDailyData.TrendValueFourWeeks). DelPro lo llama TrendFourWeeksReport y no se sabe si muestra este "
               "número o su categoría (0 a 5); " + _SIN_COMPARAR),
    Campo("LastBcsVWPValue", "Condición corporal al terminar la espera voluntaria", _BCS, "num", "bm.vwp", bloque="bcs_marcados", decimales=1, tabla="BcsDailyData", verificado=False,
          nota="el valor de la cámara que DelPro marca para el fin del período de espera voluntaria (IsValueForLastBcsVWP); " + _SIN_COMPARAR),
    Campo("LastBcsDryOffPrevLactValue", "Condición corporal al secado de la lactancia anterior", _BCS, "num", "bm.secado_prev", bloque="bcs_marcados", decimales=1, tabla="BcsDailyData", verificado=False,
          nota="el valor de la cámara que DelPro marca para el secado de la lactancia anterior (IsValueForLastBcsDryOffPrevLact); " + _SIN_COMPARAR),
    Campo("BcsFirstInseminationCurrentLactValue", "Condición corporal a la primera inseminación", _BCS, "num", "bm.primera_ia", bloque="bcs_marcados", decimales=1, tabla="BcsDailyData", verificado=False,
          nota="el valor de la cámara que DelPro marca para la primera inseminación de la lactancia en curso (IsValueForFirstInseminationCurrentLactation); " + _SIN_COMPARAR),
    *(Campo(id_, f"Condición corporal a los {n} días del parto", _BCS, "num", f"bd{n}.valor", bloque=f"bcs_dslc{n}", decimales=1, tabla="BcsDailyData", verificado=False,
            nota=f"el valor de la cámara exactamente {n} días después del último parto (el inicio de la lactancia en curso); vacío si ese día no hubo lectura; " + _SIN_COMPARAR)
      for id_, n in (("BcsValueDslcSevenDays", 7), ("BcsValueDslcThirtyDays", 30), ("BcsValueDslcFiftyDays", 50), ("BcsValueDslcNinetyDays", 90), ("BcsValueDslcTwoHundredDays", 200))),

    # ---- Puerta de separación
    Campo("LastCutAreaSortingConfirmed", "Área de la última separación confirmada", _TRA, "num", "ca.SortAreaNumber", bloque="corte_conf", verificado=False,
          nota="el número del área a la que la puerta de separación mandó al animal en su último corte confirmado (el carril del evento lleva a un área; vacío si lo mandó a otra puerta); " + _SIN_COMPARAR),
    Campo("LastCutAreaNameSortingConfirmed", "Nombre del área de la última separación confirmada", _TRA, "txt", "ca.SortAreaName", bloque="corte_conf", verificado=False,
          nota="el nombre del área de su último corte confirmado; " + _SIN_COMPARAR),
    Campo("LastCutGateSortingConfirmed", "Puerta de la última separación confirmada", _TRA, "num", "cg.GateNumber", bloque="corte_conf", verificado=False,
          nota="el número de la puerta de separación (CMSSortGateDevice.GateNumber) donde se hizo su último corte confirmado; " + _SIN_COMPARAR),
    Campo("LastCutGateNameSortingConfirmed", "Nombre de la puerta de la última separación confirmada", _TRA, "txt", "cd.DeviceName", bloque="corte_conf", verificado=False,
          nota="el nombre del equipo de la puerta de su último corte confirmado; " + _SIN_COMPARAR),
    Campo("LastCutReasonSortingConfirmed", "Motivo de la última separación confirmada", _TRA, "num", "cf.motivo", bloque="corte_conf", verificado=False,
          nota="el código del motivo de su último corte confirmado (CMSSortResultEvent.SortDecision: 1 y 2 en la base del 20/11/2026; DelPro lo muestra como número); " + _SIN_COMPARAR),
    Campo("LastAutoSortRuleSortingConfirmed", "Regla de la última separación confirmada", _TRA, "txt", "cr.Name", bloque="corte_conf", verificado=False,
          nota="el nombre de la regla de separación automática de su último corte confirmado; vacío si no fue por una regla; " + _SIN_COMPARAR),
    Campo("CMSHoursSinceLastSort", "Horas desde el último corte de la puerta (48 h)", _TRA, "num",
          "CASE WHEN sg.ultimo > DATEADD(hour, -48, GETDATE()) AND sg.ultimo < GETDATE() THEN DATEDIFF(hour, sg.ultimo, GETDATE()) END", bloque="separacion", unidad="h", verificado=False,
          nota="las horas desde el último corte de la puerta de separación (confirmado o no) hasta AHORA, solo si fue en las últimas 48 horas, como la fórmula de DelPro (que usa Now()); vacío si no. "
               "En una copia de la base casi siempre está vacío; " + _SIN_COMPARAR),
    Campo("CMSMinutesSinceLastSort", "Minutos desde el último corte de la puerta (48 h)", _TRA, "num",
          "CASE WHEN sg.ultimo > DATEADD(hour, -48, GETDATE()) AND sg.ultimo < GETDATE() THEN DATEDIFF(minute, sg.ultimo, GETDATE()) END", bloque="separacion", unidad="min", verificado=False,
          nota="lo mismo que las horas, en minutos (DelPro: DateDiffMinute con Now()); vacío si el último corte fue hace más de 48 horas; " + _SIN_COMPARAR),
    Campo("CMSSortOnce", "Separar una vez", _TRA, "txt", _si_no("so.una_vez = 1"), bloque="sep_una_vez", agrupable=True, valores=SI_NO, verificado=False,
          nota="CMSManualSorting.SortOnce: la vaca está marcada para separarla en el próximo paso por la puerta; " + _SIN_COMPARAR),
    Campo("CMSSortCowForever", "Separar siempre", _TRA, "txt", _si_no("sf.siempre = 1"), bloque="sep_siempre", agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de la función de DelPro dbo.IsForeverCowsToBeSortedToday: su primera regla de separación manual tiene fecha de inicio y no tiene fecha de fin; " + _SIN_COMPARAR),

    # ---- Los ordeños de ayer y de hoy, por número de ordeño (7 medidas × 3 ordeños × 2 días) y por sesión (3 × 2)
    *_campos_por_ordeno(),
    *_campos_por_sesion(),
)})


# ====================================================================================================================================================================================
# Tanda 5 (25/11/2026): los 75 campos que quedaban después de la tanda 4. Todos ⚠, como los de la 4: cada uno sale de la fórmula que DelPro guarda en `DDMReportItem.Expression` y de lo que DelPro hace en
# sus funciones de la base (`dbo.GetMilkSlopeLastSevenDays`, `dbo.CowsToBeSortedToday`...), pero ninguno se comparó con un informe de DelPro. Ver `tests/test_informes_tanda5.py`.
# Lo que acá no es un campo del catálogo (CLAUDE.md, «Tanda 5» y «Tanda 6»): desde la tanda 6, `AvgDailyYieldDates` se trae como campo calculado «promedio de leche entre fechas», las columnas que el tambo
# armó en DelPro (reglas «si… entonces…») como campos calculados «reglas» (`informes_reglas`) y `YieldFirst2Min*` son campos (`_PRIMEROS_2MIN`). Quedan sin definir `InseminationDueAbortedOrNotPregnant`
# (dos marcas que DelPro no guarda) y `AllConcentrateFeedsConsYesterday*` (ninguna base tiene consumos).
# ====================================================================================================================================================================================
_FINCA = "Finca y rebaño"
# El último ordeño con leche de las 24 horas anteriores a AHORA (reloj de la PC, como el `Now()` de DelPro) y si hubo una visita a la sala en ese período. Una lectura de los ordeños de los últimos
# 3 días, con el método de «el último» de los diagnósticos (un agregado numérico por animal y el dato por clave).
BLOQUES["ult_24h"] = Bloque("ult_24h", "LEFT JOIN (SELECT s.BasicAnimal AS animal, "
                                       "MAX(CASE WHEN s.TotalYield > 0 AND s.BeginTime >= DATEADD(hour, -24, GETDATE()) AND s.BeginTime <= GETDATE() THEN DATEDIFF(second, '2000-01-01', s.EndTime) * CAST(2147483648 AS bigint) + s.OID END) AS k1, "
                                       "MAX(CASE WHEN s.EndTime >= DATEADD(hour, -24, GETDATE()) AND s.EndTime <= GETDATE() THEN DATEDIFF(second, '2000-01-01', s.EndTime) * CAST(2147483648 AS bigint) + s.OID END) AS k2 "
                                       "FROM SessionMilkYield s WHERE s.BeginTime > DATEADD(day, -3, GETDATE()) AND s.BeginTime <= GETDATE() GROUP BY s.BasicAnimal) u24 ON u24.animal = b.OID "
                                       "LEFT JOIN SessionMilkYield u1 ON u1.OID = u24.k1 % 2147483648 LEFT JOIN CMSMilkYield uc ON uc.OID = u1.OID LEFT JOIN MilkingDeviceVisit uv ON uv.OID = uc.MilkingDeviceVisit "
                                       "LEFT JOIN SessionMilkYield u2 ON u2.OID = u24.k2 % 2147483648 "
                                       "LEFT JOIN (SELECT v.Animal AS animal, 1 AS hay FROM MilkingDeviceVisit v WHERE v.GCRecord IS NULL AND v.CreationTime >= DATEADD(hour, -24, GETDATE()) "
                                       "AND v.CreationTime <= GETDATE() GROUP BY v.Animal) uvs ON uvs.animal = b.OID")
# La última alarma de leche baja de cada animal. Va aparte porque «¿hubo una desde el fin de su último ordeño?», escrito como subconsulta dentro del campo, no se puede contar ni agrupar (errores 130 y 144 de
# SQL Server). Un ordeño que termina después de otro de las últimas 24 horas empezó hace menos de 3 días.
BLOQUES["alarma_baja"] = Bloque("alarma_baja", "LEFT JOIN (SELECT x.BasicAnimal AS animal, MAX(x.EndTime) AS fin FROM SessionMilkYield x INNER JOIN CMSMilkYield y ON y.OID = x.OID "
                                               "WHERE y.LowYieldAlarm = 1 AND x.BeginTime > DATEADD(day, -3, GETDATE()) GROUP BY x.BasicAnimal) ulb ON ulb.animal = b.OID")
_ULT_CONTROL = "CASE WHEN ea.DateAndTime IS NULL OR ep.DateAndTime > ea.DateAndTime THEN ep.DateAndTime END"        # la «Fecha del último diagnóstico de gestación» de la tanda 2
_VIGENTE_TXT = "sr.ini IS NOT NULL AND (sr.fin IS NULL OR sr.fin >= @HOY)"
_PEND7 = "(ps.n * ps.sxy - ps.sx * ps.sy) / NULLIF(ps.n * ps.sxx - ps.sx * ps.sx, 0)"                                   # la pendiente de DelPro (dbo.GetMilkSlopeLastSevenDays)


# El comienzo del día de ordeñe de «Calcular al» (`MilkingDayStartTime('today')` de DelPro). Las fechas de «no ordeñar», desechar y tratar se ven solo si no terminaron antes.
_INICIO_DEL_DIA = "DATEADD(hour, ISNULL(dsh.hora, 0), CAST(@HOY AS datetime))"


def _ajustes_de_ordeno() -> list:
    """Los ajustes de ordeño de cada vaca (`CMSAnimalMilkConfig` de DelPro): las fórmulas de `DDMReportItem`, con las columnas de `AnimalTreat`."""
    campos = []
    for item, columna, nombre, que in (("CMSDoNotMilk", "DoNotMilk", "No ordeñar", "«no ordeñar»"), ("CMSDumpMilk", "DumpMilk", "Desechar la leche", "desecho de leche"),
                                       ("CMSTreatCow", "TreatCow", "Tratar", "«tratar»")):
        ini, fin = f"nm.{columna}StartTime", f"nm.{columna}EndTime"
        campos.append(Campo(f"{item}StartTime", f"{nombre}: inicio", _ORD, "fecha", f"CASE WHEN {ini} < {_INICIO_DEL_DIA} AND {fin} < {_INICIO_DEL_DIA} THEN NULL ELSE {ini} END",
                            bloque="no_ordenar", bloques=("dia_cambio",), verificado=False,
                            nota=f"la fórmula de DelPro: el inicio del {que} de la vaca; vacío si ya había terminado antes del comienzo del día de ordeñe de «Calcular al»; " + _SIN_COMPARAR))
        campos.append(Campo(f"{item}EndTime", f"{nombre}: fin", _ORD, "fecha", f"CASE WHEN {fin} >= {_INICIO_DEL_DIA} THEN {fin} END", bloque="no_ordenar", bloques=("dia_cambio",), verificado=False,
                            nota=f"la fórmula de DelPro: el fin del {que} de la vaca, si no terminó antes del comienzo del día de ordeñe de «Calcular al»; " + _SIN_COMPARAR))
    campos.append(Campo("CMSDoNotMilkMinInterval", "No ordeñar: intervalo mínimo", _ORD, "num",
                        f"CASE WHEN nm.DoNotMilkEndTime > {_INICIO_DEL_DIA} AND nm.DoNotMilkStartTime < {_INICIO_DEL_DIA} THEN nm.DoNotMilkMinInterval END", bloque="no_ordenar", bloques=("dia_cambio",),
                        verificado=False, nota="la fórmula de DelPro: el intervalo mínimo del «no ordeñar» que viene de antes y sigue después del comienzo del día de ordeñe (en la base de La Ponderosa no hay ninguno cargado); "
                                              + _SIN_COMPARAR))
    for item, columna, etiqueta, que in (("CMSDumpMilk", "DumpMilk", "Desechar la leche (ahora)", "un desecho de leche"), ("CMSTreat", "TreatCow", "Tratar (ahora)", "un «tratar»")):
        ini, fin = f"nm.{columna}StartTime", f"nm.{columna}EndTime"
        campos.append(Campo(item, etiqueta, _ORD, "txt", _si_no(f"{ini} IS NOT NULL AND {ini} <= GETDATE() AND ({fin} IS NULL OR {fin} >= GETDATE())"), bloque="no_ordenar", agrupable=True,
                            valores=SI_NO, verificado=False, nota=f"la fórmula de DelPro: «Sí» si tiene {que} que ya empezó y no terminó (AnimalTreat), con el reloj de la PC; " + _SIN_COMPARAR))
    campos += [Campo(f"CMSRemindCode{n}", f"Código de recordatorio {n}", _ORD, "txt", _si_no(f"cfo.r{n} = 1"), bloque="config_ordeno", agrupable=True, valores=SI_NO, verificado=False,
                     nota=f"el RemindCode{n} de la configuración de ordeño de la vaca (CMSAnimalMilkConfig, de DelPro); sin configuración, «No»; " + _SIN_COMPARAR) for n in (1, 2, 3, 4)]
    return campos


def _campos_por_lactancia() -> list:
    """Los días en seca, los días abiertos y los días de preñez de CADA lactancia (1 a `_LACT_MAX`): el parámetro `LactationNumber` de la columna de DelPro. Las tres salen de los eventos de esa lactancia."""
    campos = []
    for n in range(1, _LACT_MAX + 1):
        campos += [
            _variante("DaysDry", "LactationNumber", n, f"Días en seca de la lactancia {n}", _REP, "num", f"DATEDIFF(day, le.sec{n}, ISNULL(lr.fin{n}, @HOY))", bloque="lact_eventos", bloques=("lact_resumen",), unidad="días",
                      nota=f"la fórmula de DelPro: los días entre el secado de la lactancia {n} y su fin (el parto siguiente), o hasta «Calcular al» si todavía no terminó; sin secado en esa lactancia, vacío; " + _SIN_COMPARAR),
            _variante("DaysOpenInLactation", "LactationNumber", n, f"Días abiertos de la lactancia {n}", _REP, "num", f"CASE WHEN le.pos{n} IS NOT NULL THEN DATEDIFF(day, lr.ini{n}, ef{n}.DateAndTime) END",
                      bloque="lact_eventos", bloques=("lact_resumen",), unidad="días",
                      nota=f"la fórmula de DelPro: si la lactancia {n} tuvo un diagnóstico de gestación positivo, los días entre su inicio y la inseminación efectiva (la que ese diagnóstico confirmó); " + _SIN_COMPARAR),
            _variante("DaysPregnantInLactation", "LactationNumber", n, f"Días de preñez de la lactancia {n}", _REP, "num",
                      f"CASE WHEN le.pos{n} IS NOT NULL THEN DATEDIFF(day, ef{n}.DateAndTime, CASE WHEN r.LactationNumber = {n} THEN @HOY WHEN r.LactationNumber < {n} THEN NULL ELSE le.par{n + 1} END) END",
                      bloque="lact_eventos", bloques=("repro",), unidad="días",
                      nota=f"la fórmula de DelPro: si la lactancia {n} tuvo un diagnóstico de gestación positivo, los días entre la inseminación efectiva y «Calcular al» (si es la lactancia en curso) o el parto "
                           "que empezó la siguiente; " + _SIN_COMPARAR)]
    return campos


CATALOGO.update({c.id: c for c in (
    # ---- La finca y el rebaño del animal (rodeo -> rebaño -> finca): el mismo valor para todos los de un rodeo. Las columnas de `Herd` y `AnimalFarm`.
    Campo("HerdIdentifier", "Identificador del rebaño", _FINCA, "txt", "hd.HerdIdentifier", bloque="finca", agrupable=True, verificado=False,
          nota="la columna Herd.HerdIdentifier del rebaño del rodeo del animal; " + _SIN_COMPARAR),
    Campo("HerdLocation", "Ubicación del rebaño", _FINCA, "txt", "hd.LocationID", bloque="finca", agrupable=True, verificado=False, nota="la columna Herd.LocationID (en la base de La Ponderosa está vacía); " + _SIN_COMPARAR),
    Campo("HerdOwnerID", "Dueño del rebaño", _FINCA, "txt", "hd.OwnerID", bloque="finca", agrupable=True, verificado=False,
          nota="la columna Herd.OwnerID: DelPro lo llama OwnerIDValue y no se pudo ver su fórmula, se asume que es esa columna; " + _SIN_COMPARAR),
    Campo("FarmLocation", "Ubicación de la finca", _FINCA, "txt", "fm.LocationID", bloque="finca", agrupable=True, verificado=False,
          nota="la columna AnimalFarm.LocationID de la finca del rebaño (en la base de La Ponderosa está vacía); " + _SIN_COMPARAR),
    Campo("FarmIdentifier", "Identificador de la finca", _FINCA, "txt", "fm.GUID", bloque="finca", agrupable=True, verificado=False,
          nota="DelPro lo llama FarmIdentifier y no es una columna; se asume que es AnimalFarm.GUID (la única con el mismo texto que el identificador del rebaño: «Default Farm»); " + _SIN_COMPARAR),
    Campo("FarmName", "Nombre de la finca", _FINCA, "txt", "fm.Name", bloque="finca", agrupable=True, verificado=False,
          nota="la columna AnimalFarm.Name. En DelPro se llama «Name» (de la clase de la finca): el importador lo reconoce por su clase; " + _SIN_COMPARAR),

    # ---- Reproducción
    Campo("CurrentDSLC", "Días desde el último parto", _REP, "num",
          "CASE WHEN r.LastLactationChangeDate IS NULL THEN NULL WHEN b.ExitType = 6 AND b.ExitDate IS NOT NULL AND @HOY > b.ExitDate THEN DATEDIFF(day, r.LastLactationChangeDate, b.ExitDate) "
          "ELSE DATEDIFF(day, r.LastLactationChangeDate, @HOY) END", bloque="repro", unidad="días", verificado=False,
          nota="la fórmula de DelPro (ReproductionInfo.DSLC): los días desde el inicio de la lactancia hasta «Calcular al», o hasta la salida si el animal fue descartado y ya salió (el tipo de salida 6 es el descarte en esta "
               "base: todos con motivo «DESC. X…»). A diferencia de los días en ordeño, una vaca seca sigue contando; " + _SIN_COMPARAR),
    Campo("DaysSinceLastAbortion", "Días desde el último aborto", _REP, "num", "DATEDIFF(day, ea.DateAndTime, @HOY)", bloque="ult_aborto", unidad="días", verificado=False,
          nota="los días entre la fecha del último aborto (la de «Fecha del último aborto») y «Calcular al»; " + _SIN_COMPARAR),
    Campo("DaysSinceLastPregnCheck", "Días desde el último diagnóstico de gestación", _REP, "num", f"DATEDIFF(day, {_ULT_CONTROL}, @HOY)", bloque="ult_control", bloques=("ult_aborto",), unidad="días", verificado=False,
          nota="los días entre la «Fecha del último diagnóstico de gestación» (que queda vacía si hay un aborto posterior) y «Calcular al»; " + _SIN_COMPARAR),
    Campo("LastHeatDate", "Fecha del último celo", _REP, "fecha", "CAST(CAST(eh.DateAndTime AS date) AS datetime)", bloque="ult_celo", verificado=False,
          nota="el evento al que apunta el índice de DelPro (LatestHistoryIndex.Heat), solo la fecha. Ese índice se REINICIA con cada parto (como el de la inseminación): una vaca cuyo último celo es anterior a su "
               "último parto queda sin fecha (30 de 31 sin índice en una muestra de 201 animales); " + _SIN_COMPARAR),
    Campo("DaysSinceLastHeat", "Días desde el último celo", _REP, "num", _DIAS_DESDE_CELO,
          bloque="ult_celo", bloques=("repro", "insem_efectiva"), unidad="días", verificado=False,
          nota="la fórmula de DelPro: de un animal que no salió, si está preñado son los días desde la inseminación efectiva y si no los días desde su último celo (sin celo, vacío). No distingue la salida temporal "
               "(DelPro la trata como si no hubiera salido): esta base no tiene ninguna; " + _SIN_COMPARAR),
    Campo("LastInseminationNumber", "Número de la última inseminación", _REP, "num", "ein.InseminationNo", bloque="ult_insem_det", verificado=False,
          nota="EventInsemination.InseminationNo de la última inseminación (la del índice de DelPro, que se reinicia con cada parto); " + _SIN_COMPARAR),
    Campo("LastInseminationSemen", "Semen de la última inseminación", _REP, "txt", "smn.SemenName", bloque="ult_insem_det", verificado=False,
          nota="el nombre del semen (Semen.SemenName) de la última inseminación; " + _SIN_COMPARAR),
    Campo("InseminatedByUser", "Quién hizo la última inseminación", _REP, "txt", "pup.UserName", bloque="ult_insem_det", agrupable=True, verificado=False,
          nota="el usuario de DelPro que cargó la última inseminación (EventInsemination.Breeder -> User -> PermissionPolicyUser.UserName, que es el DDMUserName de DelPro); " + _SIN_COMPARAR),
    Campo("PregnancyCheckNumber", "Número del próximo diagnóstico de gestación", _REP, "num", "CASE WHEN ISNULL(pk.n, 0) < 4 AND r.ExpectedPregnancyCheckDate IS NOT NULL THEN ISNULL(pk.n, 0) + 1 END",
          bloque="pregcheck_cuenta", bloques=("repro",), agrupable=True, verificado=False,
          nota="la fórmula de DelPro: los diagnósticos de gestación que lleva la lactancia en curso después de su última inseminación, más uno, si lleva menos de 4 y tiene fecha esperada de diagnóstico; " + _SIN_COMPARAR),
    *_campos_por_lactancia(),
    Campo("LatestFatProt", "Último cociente grasa/proteína", _ORD, "num", "fp.valor", bloque="ult_fatprot", decimales=1, verificado=False,
          nota="el FatProt del último control lechero que lo trae (MilkTest); DelPro promedia los controles de ese día. En la base de La Ponderosa ningún control lo trae (0 de 17.829, aunque sí la grasa y la proteína): "
               "sale vacío y no se pudo probar con datos; " + _SIN_COMPARAR),

    # ---- Salud
    Campo("BodyScore", "Condición corporal (cargada a mano)", _SAL, "num", "bs.valor", bloque="bcs_manual", decimales=2, verificado=False,
          nota="el valor del último evento de condición corporal cargado a mano (EventBCS), no el de la cámara; si dos eventos caen en el mismo segundo DelPro promedia y acá se toma uno; " + _SIN_COMPARAR),
    Campo("LatestHealthEventDate", "Fecha del último evento de salud, con visitas y controles", _SAL, "fecha", "lsh.fecha", bloque="salud_todo", verificado=False,
          nota="el último evento de cualquiera de estos tipos: diagnóstico y tratamiento, muestra de bacterias, condición corporal, temperatura rectal o visita del veterinario (la fórmula de DelPro); a diferencia de "
               "«Fecha del último evento de salud», que mira solo los diagnósticos y tratamientos; " + _SIN_COMPARAR),
    Campo("DumpMilkDaysRemaining", "Días que le quedan a la leche de descarte", _SAL, "num", "DATEDIFF(minute, GETDATE(), dm.fin) / 1440.0", bloque="dump_leche", unidad="días", decimales=1, verificado=False,
          nota="el tiempo que falta hasta el fin del descarte de leche más lejano de sus tratamientos (DumpMilkEndDate), contado desde AHORA con el reloj de la PC (el Now() de DelPro, que lo muestra como días y horas); "
               "vacío si no hay ninguno por venir; " + _SIN_COMPARAR),
    Campo("IsHealthCheckEventInCurrentLactation", "Tuvo un chequeo de salud en esta lactancia", _SAL, "txt", _si_no("hk.fecha IS NOT NULL AND (pa.DateAndTime IS NULL OR hk.fecha >= pa.DateAndTime)"),
          bloque="chequeo", bloques=("parto",), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: «Sí» si tiene un chequeo de salud (HealthCheckEvent) y no es anterior a su último parto; " + _SIN_COMPARAR),
    Campo("LatestHealthCheckEventResult", "Resultado del último chequeo de salud", _SAL, "txt", "CASE WHEN hk.resultado IS NULL THEN NULL WHEN hk.resultado = 0 THEN 'Sana' ELSE 'Código ' + CAST(hk.resultado AS varchar(10)) END",
          bloque="chequeo", agrupable=True, verificado=False, equivale=(("Healthy", "Sana"),),
          nota="el resultado (HealthCheckEvent.HealthCheckResult) del último chequeo de salud. El 0 es «Healthy» en DelPro («Sana»; lo confirmó el usuario el 30/11/2026, y los 1.849 chequeos de la base valen 0); cualquier "
               "otro código se muestra como «Código N» porque la base no guarda el nombre; " + _SIN_COMPARAR),
    Campo("AnimalSelectionsNumberItem", "Listas de animales (selecciones)", _GEN, "txt", "sl.nombres", bloque="selecciones", verificado=False,
          nota="los nombres de las listas de animales («selecciones» de DelPro) a las que pertenece, separados por coma, como la función dbo.GetAnimalSelectionsNames (coincide en 80 de 80 animales, salvo que esa "
               "función corta CADA nombre a 30 letras —usa NVARCHAR sin largo— y acá van completos); sirve para filtrar con «contiene»; " + _SIN_COMPARAR),

    # ---- Ordeño
    Campo("CMSAvgMilkFlowYesterday", "Flujo promedio de ayer, todos los ordeños", _ORD_AYER, "num", "oy.flujo_todos", bloque="ord_ayer", unidad="kg/min", decimales=1, verificado=False,
          nota="el promedio del flujo promedio (CMSMilkYield.AverageFlow) de TODOS los ordeños con leche del día anterior a «Calcular al»; " + _SIN_COMPARAR),
    Campo("CMSNumberOfMilkingsYesterday", "Ordeños con leche de ayer", _ORD_AYER, "num", "ISNULL(oy.n, 0)", bloque="ord_ayer", verificado=False,
          nota="los ordeños con leche (más de 0 kg) del día anterior a «Calcular al»; sin ordeños es 0, como el Count() de DelPro; " + _SIN_COMPARAR),
    Campo("ForcedRetractYesterdayAnyMilking", "Retirada forzada en algún ordeño de ayer", _ORD_AYER, "txt", _si_no("ISNULL(oy.forz_todos, 0) = 1"), bloque="ord_ayer", agrupable=True, valores=SI_NO, verificado=False,
          nota="«Sí» si algún ordeño con leche del día anterior a «Calcular al» tuvo retirada forzada (CMSMilkYield.ForcedRetract); " + _SIN_COMPARAR),
    Campo("ForcedRetractTodayAnyMilking", "Retirada forzada en algún ordeño de hoy", _ORD_HOY, "txt", _si_no("ISNULL(oh.forz_todos, 0) = 1"), bloque="ord_hoy", agrupable=True, valores=SI_NO, verificado=False,
          nota="«Sí» si algún ordeño con leche del día de «Calcular al» tuvo retirada forzada (CMSMilkYield.ForcedRetract); " + _SIN_COMPARAR),
    Campo("OverrideYesterdayAnyMilking", "Bloqueo anulado en algún ordeño de ayer", _ORD_AYER, "txt", _si_no("ISNULL(oy.ovr_todos, 0) = 1"), bloque="ord_ayer", agrupable=True, valores=SI_NO, verificado=False,
          nota="«Sí» si en algún ordeño con leche del día anterior a «Calcular al» se anuló un bloqueo (CMSMilkYield.BlockOverride); " + _SIN_COMPARAR),
    Campo("MilkingDaysLast7Days", "Días con leche, últimos 7 días", _ORD, "num", "ISNULL(d7.dias, 0)", bloque="dias_7d", unidad="días", verificado=False,
          nota="los días con leche de los 7 anteriores a «Calcular al» ([hoy-7, hoy)); sin ninguno es 0, como el Count() de DelPro; " + _SIN_COMPARAR),
    Campo("MilkingDaysInLactationPeriod", "Días con leche de la lactancia en curso", _ORD, "num", "ISNULL(dl.dias, 0)", bloque="dias_lact", unidad="días", verificado=False,
          nota="los registros diarios con leche desde el inicio de la lactancia hasta «Calcular al»; sin ninguno es 0; " + _SIN_COMPARAR),
    Campo("MilkingsLast24Hrs", "Ordeños de las últimas 24 horas", _ORD, "num", "ISNULL(o24.ult24, 0)", bloque="ord_24h", verificado=False,
          nota="los ordeños con leche que empezaron en las últimas 24 horas contadas desde AHORA (el reloj de la PC, el Now() de DelPro): en una copia de la base casi siempre da 0; " + _SIN_COMPARAR),
    Campo("MilkingsPrev24Hrs", "Ordeños de las 24 horas anteriores", _ORD, "num", "ISNULL(o24.prev24, 0)", bloque="ord_24h", verificado=False,
          nota="los ordeños con leche que empezaron entre 48 y 24 horas antes de AHORA (el reloj de la PC): en una copia de la base casi siempre da 0; " + _SIN_COMPARAR),
    Campo("MilkYieldLast24Hrs", "Leche de las últimas 24 horas", _ORD, "num", "o24.leche24", bloque="ord_24h", unidad="kg", decimales=2, verificado=False,
          nota="la suma de los kg de los ordeños de las últimas 24 horas contadas desde AHORA (el reloj de la PC): en una copia de la base casi siempre está vacía; " + _SIN_COMPARAR),
    Campo("LastMilkTime", "Fecha y hora del último ordeño", _ORD, "txt", "CONVERT(varchar(16), lm.BeginTime, 120)", bloque="ult_visita", verificado=False,
          nota="el comienzo del ordeño al que apunta el índice de DelPro (LatestHistoryIndex.SessionMilk), como texto «AAAA-MM-DD hh:mm» porque un campo de fecha de acá muestra solo el día; " + _SIN_COMPARAR),
    Campo("CMSLowYieldLastMilking", "Leche baja en el último ordeño", _ORD, "txt", _si_no("lc.LowYieldAlarm = 1 AND lm.BeginTime >= DATEADD(hour, -24, GETDATE()) AND lm.BeginTime <= GETDATE()"),
          bloque="ult_visita", agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro dice «la última alarma de leche baja fue en su último ordeño y ese ordeño fue en las últimas 24 horas» (reloj de la PC): es lo mismo que mirar si su último ordeño "
               "(LatestHistoryIndex.SessionMilk) tuvo la alarma de leche baja (CMSMilkYield.LowYieldAlarm, que DelPro llama LowYield); " + _SIN_COMPARAR),
    Campo("IdTimeLastMilking", "Identificación del último ordeño", _ORD, "txt", "CONVERT(varchar(19), uv.IDTime, 120)", bloque="ult_24h", verificado=False,
          nota="la hora en que se identificó a la vaca para su último ordeño con leche de las últimas 24 horas (reloj de la PC), como texto «AAAA-MM-DD hh:mm:ss»; " + _SIN_COMPARAR),
    Campo("YieldInLastVisit", "Leche de la última visita a la sala", _ORD, "num", "CASE WHEN uvs.hay = 1 THEN ISNULL(u2.TotalYield, 0) ELSE u1.TotalYield END", bloque="ult_24h", unidad="kg", decimales=2, verificado=False,
          nota="la fórmula de DelPro (dbo.GetYieldInLastVisit): si tuvo una visita a la sala en las últimas 24 horas (reloj de la PC), los kg del ordeño que terminó último en ese período (0 si ninguno); "
               "si no, los del último ordeño con leche; " + _SIN_COMPARAR),
    Campo("MilkSlopeLastSevenDays", "Pendiente de la leche, 7 días", _ORD, "num", _PEND7, bloque="pendiente7", unidad="kg/día", decimales=1, verificado=False,
          nota="la función de DelPro dbo.GetMilkSlopeLastSevenDays: la recta de mínimos cuadrados de los kg de los días con leche válida de los 7 anteriores a «Calcular al»; con menos de 2 días, vacío; " + _SIN_COMPARAR),
    Campo("MilkSlopeLastSevenDaysPercentage", "Pendiente de la leche, 7 días, en %", _ORD, "num", f"CASE WHEN p7.prom7 > 0 THEN ({_PEND7}) / p7.prom7 * 100 ELSE 0 END", bloque="pendiente7", bloques=("prom7",),
          unidad="%", decimales=1, verificado=False,
          nota="la fórmula de DelPro: la pendiente dividida por el promedio de 7 días, por 100; sin promedio es 0; " + _SIN_COMPARAR),
    Campo("AnimalPeakYield", "Pico de la lactancia en curso", _ORD, "num", "sa.PeakYield", bloque="lact_actual", unidad="kg", decimales=2, verificado=False,
          nota="el pico (AnimalLactationSummary.PeakYield) de la lactancia en curso; " + _SIN_COMPARAR),
    Campo("TotalYieldInLactationPeriod", "Leche total de la lactancia en curso", _ORD, "num", "NULLIF(hl.TotalYield, 0)", bloque="insem_lact", unidad="kg", decimales=2, verificado=False,
          nota="la función de DelPro dbo.GetTotalYieldInLactation: el total de la lactancia en curso del historial (HistoryAnimalLactationInfo); 0 es vacío; " + _SIN_COMPARAR),
    Campo("TotalLifetimeYield", "Leche total de toda la vida", _ORD, "num", "lvd.total", bloque="leche_vida", unidad="kg", decimales=0, verificado=False,
          nota="la suma de los totales de todas las lactancias con leche del historial (HistoryAnimalLactationInfo); " + _SIN_COMPARAR),
    Campo("CMSDoNotMilk", "No ordeñar (ahora)", _ORD, "txt", _si_no("nm.DoNotMilkStartTime IS NOT NULL AND nm.DoNotMilkStartTime <= GETDATE() AND (nm.DoNotMilkEndTime IS NULL OR nm.DoNotMilkEndTime >= GETDATE())"),
          bloque="no_ordenar", agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: «Sí» si tiene un «no ordeñar» que ya empezó y no terminó (AnimalTreat), con el reloj de la PC; " + _SIN_COMPARAR),
    Campo("CMSDontMilkForever", "No ordeñar, sin fecha de fin", _ORD, "txt", _si_no("nm.DoNotMilkStartTime <= GETDATE() AND nm.DoNotMilkEndTime IS NULL"), bloque="no_ordenar", agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: «Sí» si su «no ordeñar» ya empezó y no tiene fecha de fin (AnimalTreat), con el reloj de la PC; " + _SIN_COMPARAR),
    # Los demás ajustes de ordeño de cada vaca (los piden informes de fábrica): las fechas de «no ordeñar», desechar la leche y tratar, y los códigos de recordatorio
    *_ajustes_de_ordeno(),

    # ---- Puerta de separación: la separación manual (las dos reglas por animal, `dbo.CowsToBeSortedToday`)
    Campo("CMSSort_Iso", "Con separación manual vigente", _TRA, "txt", _si_no(_VIGENTE_TXT), bloque="reglas_sep", agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: «Sí» si tiene una regla de separación manual vigente (con inicio y sin fin vencido). DelPro no guarda si una regla está «activa» (IsActive): se asume que lo está si tiene alguna fecha, "
               "como hace su función dbo.CowsToBeSortedToday; todas las reglas de la copia del 20/11/2026 están vencidas; " + _SIN_COMPARAR),
    Campo("CMSSortTodayOrLater", "Separación manual desde hoy o más adelante", _TRA, "txt", _si_no(_VIGENTE_TXT), bloque="reglas_sep", agrupable=True, valores=SI_NO, verificado=False,
          nota="la misma fórmula que «Con separación manual vigente» (en DelPro son dos campos con la misma cuenta); " + _SIN_COMPARAR),
    Campo("CMSSortCowDays", "Días que le quedan a la separación manual", _TRA, "num",
          "CASE WHEN sr.ini IS NULL OR sr.fin IS NULL OR sr.fin < @HOY THEN 0 WHEN sr.ini < @HOY THEN DATEDIFF(day, @HOY, sr.fin) ELSE DATEDIFF(day, sr.ini, sr.fin) END", bloque="reglas_sep", unidad="días", verificado=False,
          nota="la fórmula de DelPro: los días desde hoy (o desde el inicio, si todavía no empezó) hasta el fin de la separación manual; sin fin o vencida, 0; " + _SIN_COMPARAR),
    Campo("SortToday", "Se separa hoy", _TRA, "txt", _si_no("ISNULL(sr.hoy, 0) > 0"), bloque="reglas_sep", agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: «Sí» si tiene una regla de separación manual vigente que ya empezó (inicio anterior a mañana); " + _SIN_COMPARAR),
    *(_variante("IsForeverForSort", "RuleIndex", k, f"Separar siempre, regla {k}", _TRA, "txt", _si_no(f"sr.siempre{k} = 1"), bloque="reglas_sep", agrupable=True, valores=SI_NO,
                nota=f"la función de DelPro dbo.IsForeverCowsToBeSortedToday con la regla {k}: «Sí» si esa regla de separación manual está vigente, empieza y no termina; " + _SIN_COMPARAR) for k in (1, 2)),
    *(_variante("StartTimeForSort", "RuleIndex", k, f"Hora de inicio de la separación, regla {k}", _TRA, "num", f"sr.hora{k}", bloque="reglas_sep", unidad="h",
                nota=f"la función de DelPro dbo.StartTimeCowsToBeSortedToday con la regla {k}: la hora del día (StartTime de CMSManualSortingRule) en que empieza a separarse, si esa regla está vigente; " + _SIN_COMPARAR)
      for k in (1, 2)),
)})


# ====================================================================================================================================================================================
# Tanda 7 (30/11/2026): los campos que piden los informes DE FÁBRICA de DeLaval (el usuario: «pongamos foco en los campos que faltan de DeLaval»). Como en las tandas anteriores, cada fórmula sale de
# `DDMReportItem.Expression` y todos van con ⚠ (ninguno se comparó con un informe de DelPro). Ver `tests/test_informes_tanda7.py`.
# ====================================================================================================================================================================================
_DEL_ANIMAL = ("BasicAnimal", "AnimalExtended", "Animal")       # las clases de DelPro del propio animal
# `BasicAnimal.Type`: (código, nombre acá, nombre que usa DelPro en sus filtros). Los códigos se nombran por los datos de La Ponderosa y San José (20/11/2026): 203 son las hembras con lactancia (todas
# la tienen), 202 las hembras sin parir de más de 60 días, 201 las más chicas, 200 las nacidas muertas (número -1); 101 y 100, lo mismo en machos. 102, 104 y 401 no tienen un nombre seguro.
_TIPOS_ANIMAL = ((203, "Vaca", "Cow"), (202, "Vaquillona", "Heifer"), (201, "Ternera", "FemaleCalf"), (200, "Hembra nacida muerta", "FemaleStillborn"),
                 (101, "Ternero", "MaleCalf"), (100, "Macho nacido muerto", "MaleStillborn"))
_TIPOS_SIN_NOMBRE = tuple((c, f"Código {c}") for c in (102, 104, 401))
_TODOS_LOS_TIPOS = tuple((c, n) for c, n, _ in _TIPOS_ANIMAL) + _TIPOS_SIN_NOMBRE
_TIPO_ANIMAL = "CASE b.Type " + " ".join(f"WHEN {c} THEN '{n}'" for c, n in _TODOS_LOS_TIPOS) + " END"
_VALORES_TIPO = tuple(n for _, n in _TODOS_LOS_TIPOS)
_EQUIVALE_TIPO = tuple((str(c), n) for c, n in _TODOS_LOS_TIPOS) + tuple((d, n) for _, n, d in _TIPOS_ANIMAL)
# La edad: hasta la salida si el animal salió (como «Edad en días») o hasta «Calcular al»
_FIN_DE_EDAD = "ISNULL(b.ExitDate, @HOY)"
_EDAD_EN_DIAS = f"DATEDIFF(day, b.BirthDate, {_FIN_DE_EDAD})"
_EDAD_EN_MESES = f"(DATEDIFF(month, b.BirthDate, {_FIN_DE_EDAD}) - CASE WHEN DAY(b.BirthDate) > DAY({_FIN_DE_EDAD}) THEN 1 ELSE 0 END)"

BLOQUES.update({
    # El nombre de la raza: un texto de la lista de textos de DelPro.
    "raza": Bloque("raza", "LEFT JOIN TextLookupItem rz ON rz.OID = b.Breed"),
    # Si el rodeo del animal es un rodeo de ordeñe: el ajuste de ordeño del rodeo habilitado (la única forma correcta de saberlo: ver CLAUDE.md, «Trampas del esquema»).
    "grupo_ordene": Bloque("grupo_ordene", "LEFT JOIN (SELECT x.[Group] AS grupo, MAX(CASE WHEN x.EnableMilking = 1 THEN 1 ELSE 0 END) AS ordene FROM CMSGroupMilkSetting x WHERE x.GCRecord IS NULL "
                                           "GROUP BY x.[Group]) gm ON gm.grupo = b.[Group]"),
})

CATALOGO.update({c.id: c for c in (
    # ---- La ficha del animal
    Campo("Name", "Nombre del animal", _GEN, "txt", "b.Name", clases=_DEL_ANIMAL, verificado=False,
          nota="la columna BasicAnimal.Name; en La Ponderosa la tienen 3.102 de las 8.002 que siguen en el tambo; " + _SIN_COMPARAR),
    Campo("Breed", "Raza", _GEN, "txt", "rz.ItemValue", bloque="raza", agrupable=True, clases=_DEL_ANIMAL, verificado=False,
          nota="el nombre de la raza (BasicAnimal.Breed en la lista de textos de DelPro); " + _SIN_COMPARAR),
    Campo("Type", "Tipo de animal", _GEN, "txt", _TIPO_ANIMAL, agrupable=True, valores=_VALORES_TIPO, equivale=_EQUIVALE_TIPO, valores_comunes=True, clases=_DEL_ANIMAL, verificado=False,
          nota="BasicAnimal.Type. Los nombres se deducen de los datos (203 = vaca: todas tienen lactancia; 202 vaquillona; 201 ternera; 101 ternero; 200 y 100 nacidos muertos). Los códigos 102, 104 "
               "y 401 no tienen un nombre seguro y se muestran como «Código N»: falta confirmarlos en DelPro"),
    Campo("OfficialRegNo", "Número de registro oficial", _GEN, "txt", "b.OfficialRegNo", clases=_DEL_ANIMAL, verificado=False, nota="la columna BasicAnimal.OfficialRegNo; " + _SIN_COMPARAR),
    Campo("AgeInYears", "Edad en años", _GEN, "num", f"{_EDAD_EN_DIAS} / 365", unidad="años", verificado=False,
          nota="la fórmula de DelPro: la edad en días dividida 365, sin decimales; deja de contar cuando el animal salió; " + _SIN_COMPARAR),
    Campo("AgeInYearsAndMonths", "Edad en años y meses", _GEN, "txt", f"CAST({_EDAD_EN_MESES} / 12 AS varchar(4)) + ' a ' + CAST({_EDAD_EN_MESES} % 12 AS varchar(2)) + ' m'",
          orden_expr=_EDAD_EN_DIAS, verificado=False,
          nota="los años y meses cumplidos entre el nacimiento y «Calcular al» (o la salida), como texto «4 a 3 m»; DelPro lo muestra como años y meses; " + _SIN_COMPARAR),
    Campo("IsCulled", "Descartada", _GEN, "txt", _si_no("b.ExitType = 6"), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: la salida del animal es un descarte (ExitType = 6 en esta base). Solo aparece con «Incluir animales descartados»; " + _SIN_COMPARAR),
    Campo("ToBeCulledInternal", "Para descarte (1 o 0)", _GEN, "num", "CASE WHEN b.ToBeCulled = 1 THEN 1 ELSE 0 END", verificado=False,
          nota="la fórmula de DelPro: 1 si el animal está marcado para descarte (BasicAnimal.ToBeCulled) y 0 si no; sirve para sumar; " + _SIN_COMPARAR),
    Campo("ManualRationControl", "Ración manejada a mano", _GEN, "txt", _si_no("b.ManualRationControl = 1"), agrupable=True, valores=SI_NO, verificado=False,
          nota="la columna BasicAnimal.ManualRationControl; en La Ponderosa ninguno la tiene; " + _SIN_COMPARAR),
    Campo("IsInseminated", "Inseminada", _REP, "txt", _si_no("r.IsInseminated = 1"), bloque="repro", agrupable=True, valores=SI_NO, verificado=False,
          nota="la columna AnimalReproductionInfo.IsInseminated; " + _SIN_COMPARAR),
    Campo("ExpectedPregnancyCheckDate", "Fecha prevista del diagnóstico de gestación", _REP, "fecha", "r.ExpectedPregnancyCheckDate", bloque="repro", verificado=False,
          nota="la columna AnimalReproductionInfo.ExpectedPregnancyCheckDate; " + _SIN_COMPARAR),
    Campo("CMSIsMilkingGroup", "En un rodeo de ordeñe", _GEN, "txt", _si_no("gm.ordene = 1"), bloque="grupo_ordene", agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: el rodeo del animal (el de hoy) tiene el ordeño habilitado (CMSGroupMilkSetting.EnableMilking); solo en las salas con esa tabla; " + _SIN_COMPARAR),
)})

# ---- Tanda 7, ordeño: el 4.º ordeño, las alarmas de cada ordeño, la producción relativa (la leche sobre la esperada) y la conductividad. Cada fórmula es la de DelPro (`DDMReportItem.Expression`).
_NUMEROS_7 = (1, 2, 3, 4)
# La producción relativa de UN ordeño, como la calcula DelPro (`SessionMilkYield.RelativeYield`): la leche sobre la esperada, en %; sin leche esperada, 0.
_RELATIVA = "CASE WHEN s.ExpectedYield > 0 THEN s.TotalYield / s.ExpectedYield * 100 ELSE 0 END"


def _bloque_alarmas(id_: str, alias: str, dia: str) -> Bloque:
    """Las alarmas, la conductividad y la producción relativa de los ordeños del día `dia`, por número de ordeño y de todo el día. Aparte de los bloques de `_bloque_ordenos` para no agrandarlos (la
    memoria de este SQL es chica): se lee solo si el informe lo pide. Cada medida lleva el filtro de DelPro (las alarmas y la conductividad, de cualquier ordeño; la producción relativa y la hora,
    de uno con leche)."""
    medidas = []
    for n in _NUMEROS_7:
        en = f"s.MilkingNumber = {n}"
        medidas += [f"MAX(CASE WHEN {en} AND c.BloodAlarm = 1 THEN 1 ELSE 0 END) AS sangre{n}", f"MAX(CASE WHEN {en} AND c.ConductivityAlarm = 1 THEN 1 ELSE 0 END) AS condal{n}",
                    f"MAX(CASE WHEN {en} AND c.LowYieldAlarm = 1 THEN 1 ELSE 0 END) AS baja{n}", f"MAX(CASE WHEN {en} THEN s.AvgConductivity END) AS cond{n}",
                    f"MAX(CASE WHEN {en} THEN s.RelativeConductivity END) AS condrel{n}", f"AVG(CASE WHEN {en} THEN CAST(s.AverageConductivity7Days AS float) END) AS cond7{n}",
                    f"AVG(CASE WHEN {en} AND s.TotalYield > 0 THEN {_RELATIVA} END) AS rel{n}", f"MAX(CASE WHEN {en} AND s.TotalYield > 0 THEN s.BeginTime END) AS hora{n}"]
    medidas += ["MAX(CASE WHEN c.BloodAlarm = 1 THEN 1 ELSE 0 END) AS sangre", "MAX(CASE WHEN c.ConductivityAlarm = 1 THEN 1 ELSE 0 END) AS condal",
                "MAX(CASE WHEN c.LowYieldAlarm = 1 THEN 1 ELSE 0 END) AS baja", "AVG(CASE WHEN s.TotalYield > 0 AND s.ExpectedYield > 0 THEN s.TotalYield / s.ExpectedYield * 100 END) AS rel",
                # la conductividad relativa sin lectura es 0: DelPro no la promedia
                "AVG(CASE WHEN s.RelativeConductivity >= 1 THEN CAST(s.RelativeConductivity AS float) END) AS condrel",
                "MIN(CASE WHEN s.MilkingNumber BETWEEN 1 AND 4 AND s.TotalYield > 0 AND s.ExpectedYield > 0 THEN s.TotalYield / s.ExpectedYield * 100 END) AS relmin"]
    return Bloque(id_, "LEFT JOIN (SELECT s.BasicAnimal AS animal, " + ", ".join(medidas) + " FROM SessionMilkYield s "
                       f"INNER JOIN AnimalDaily d ON d.OID = s.AnimalDaily AND d.GCRecord IS NULL AND d.Date = {dia} INNER JOIN CMSMilkYield c ON c.OID = s.OID "
                       f"GROUP BY s.BasicAnimal) {alias} ON {alias}.animal = b.OID")


def _bloque_relativa_ultimos(n: int) -> Bloque:
    """La producción relativa promedio de los últimos `n` ordeños de las 48 horas anteriores a AHORA, como la función de DelPro `dbo.GetRelativeYieldLastMilkings` (hasta 3 ordeños: con más, la
    función pide además que no haya huecos de más de 25 horas, y ningún informe lo usa). Se busca por animal por su índice (animal, comienzo)."""
    return Bloque(f"rel_ult{n}", "OUTER APPLY (SELECT AVG(CASE WHEN t.ExpectedYield <> 0 THEN t.TotalYield / t.ExpectedYield END) * 100 AS rel FROM "
                                 f"(SELECT TOP {n} s.TotalYield, s.ExpectedYield FROM SessionMilkYield s WHERE s.BasicAnimal = b.OID AND s.BeginTime >= DATEADD(day, -2, GETDATE()) "
                                 f"ORDER BY s.BeginTime DESC) t) ry{n}")


BLOQUES.update({
    "ord_ayer4": _bloque_ordenos("ord_ayer4", "oy4", "DATEADD(day, -1, @HOY)", numeros=(4,), del_dia=False),
    "ord_hoy4": _bloque_ordenos("ord_hoy4", "oh4", "@HOY", numeros=(4,), del_dia=False),
    "alarmas_ayer": _bloque_alarmas("alarmas_ayer", "ay", "DATEADD(day, -1, @HOY)"),
    "alarmas_hoy": _bloque_alarmas("alarmas_hoy", "ah", "@HOY"),
    # La duración y el flujo promedio de cada número de ordeño en los 7 días anteriores a «Calcular al» (los ordeños con leche)
    "ord_7d_num": Bloque("ord_7d_num", "LEFT JOIN (SELECT s.BasicAnimal AS animal, " + ", ".join(
        f"AVG(CASE WHEN s.MilkingNumber = {n} THEN CAST(DATEDIFF(second, s.BeginTime, s.EndTime) AS float) END) AS dur{n}, AVG(CASE WHEN s.MilkingNumber = {n} THEN c.AverageFlow END) AS flujo{n}"
        for n in _NUMEROS_7) + " FROM SessionMilkYield s INNER JOIN AnimalDaily d ON d.OID = s.AnimalDaily AND d.GCRecord IS NULL AND d.Date >= DATEADD(day, -7, @HOY) AND d.Date < @HOY "
        "INNER JOIN CMSMilkYield c ON c.OID = s.OID WHERE s.TotalYield > 0 GROUP BY s.BasicAnimal) o7n ON o7n.animal = b.OID"),
    **{f"rel_ult{n}": _bloque_relativa_ultimos(n) for n in (1, 2, 3)},
})

# (columna del bloque, campo de DelPro «de ayer», campo de DelPro «de hoy», nombre, tipo, unidad, decimales, qué mide)
_MEDIDAS_ALARMA = (
    ("sangre", "CMSBloodAlarmYesterday", "CMSBloodAlarmToday", "Alarma de sangre", "txt", "", 0, "«Sí» si ese ordeño tuvo la alarma de sangre (CMSMilkYield.BloodAlarm); sin ordeño es «No»"),
    ("condal", "CMSConductivityAlarmYesterday", None, "Alarma de conductividad", "txt", "", 0, "«Sí» si ese ordeño tuvo la alarma de conductividad (CMSMilkYield.ConductivityAlarm); sin ordeño es «No»"),
    ("baja", "MilkYesterdayMilkingNumberLYA", "MilkTodayMilkingNumberLYA", "Alarma de leche baja", "txt", "", 0, "«Sí» si ese ordeño tuvo la alarma de leche baja (CMSMilkYield.LowYieldAlarm)"),
    ("cond", "CMSAverageConductivityYesterday", None, "Conductividad", "num", "", 0, "la conductividad promedio del ordeño (SessionMilkYield.AvgConductivity; el mayor, si hubo más de uno)"),
    ("condrel", "CMSRelativeConductivityYesterday", "CMSRelativeConductivityToday", "Conductividad relativa", "num", "%", 0,
     "la conductividad relativa del ordeño (SessionMilkYield.RelativeConductivity; el mayor, si hubo más de uno; 0 = sin lectura)"),
    ("cond7", None, "CMSSevenDayAvgConductivityMilkingNumber", "Conductividad promedio de 7 días", "num", "", 0,
     "el promedio de 7 días de conductividad que el equipo guarda en ese ordeño (SessionMilkYield.AverageConductivity7Days)"),
    ("rel", "RelativeYieldPercentageYesterdayMilkingNumber", "RelativeYieldPercentageTodayMilkingNumber", "Producción relativa", "num", "%", 1,
     "la leche del ordeño sobre la que el equipo esperaba (SessionMilkYield.ExpectedYield), en %, de un ordeño con leche (sin leche esperada cuenta 0)"),
    ("hora", None, "CMSMilkTodayTime", "Hora del ordeño", "txt", "", 0, "la hora (hh:mm:ss) en que empezó ese ordeño, de un ordeño con leche"),
)


def _campos_de_alarmas() -> list:
    """Cada medida de `_MEDIDAS_ALARMA`, de ayer y de hoy, para los ordeños 1 a 4 de la vaca; y la duración y el flujo promedio de 7 días de cada número de ordeño."""
    campos = []
    for col, item_ayer, item_hoy, nombre, tipo, unidad, dec, que in _MEDIDAS_ALARMA:
        si_no = col in ("sangre", "condal", "baja")
        for ayer, item, bloque, alias, categoria, dia in ((True, item_ayer, "alarmas_ayer", "ay", _ORD_AYER, "el día anterior a «Calcular al»"),
                                                          (False, item_hoy, "alarmas_hoy", "ah", _ORD_HOY, "el día de «Calcular al»")):
            if item is None:
                continue
            for n in _NUMEROS_7:
                expr = (_si_no(f"ISNULL({alias}.{col}{n}, 0) = 1") if si_no else f"CONVERT(varchar(8), {alias}.{col}{n}, 108)" if col == "hora" else f"{alias}.{col}{n}")
                extra = dict(valores=SI_NO, agrupable=True) if si_no else {}
                campos.append(_variante(item, "MilkingNumber", n, f"{nombre} · ordeño {n} de {'ayer' if ayer else 'hoy'}", categoria, tipo, expr, bloque=bloque, unidad=unidad, decimales=dec, **extra,
                                        nota=f"{que}. Es el ordeño nº {n} de la vaca en {dia} (DelPro: MilkingNumber = {n}). " + _SIN_COMPARAR[0].upper() + _SIN_COMPARAR[1:]))
    for col, item, nombre, unidad, dec, que in (("dur", "SevenDayAvgDurationMilkingNumber", "Duración promedio 7 d.", "s", 0, "los segundos promedio de sus ordeños con leche de ese número"),
                                                ("flujo", "SevenDayAvgFlowMilkingNumber", "Flujo promedio 7 d.", "kg/min", 2, "el flujo promedio (CMSMilkYield.AverageFlow) de sus ordeños con leche de ese número")):
        campos += [_variante(item, "MilkingNumber", n, f"{nombre} · ordeño {n}", _ORD, "num", f"o7n.{col}{n}", bloque="ord_7d_num", unidad=unidad, decimales=dec,
                             nota=f"{que}, de los 7 días anteriores a «Calcular al»; " + _SIN_COMPARAR) for n in _NUMEROS_7]
    return campos


_AHORA = "contadas desde AHORA (el reloj de la PC, como el Now() de DelPro): en una copia de la base casi siempre está vacío"
CATALOGO.update({c.id: c for c in (
    *_campos_por_ordeno(numeros=(4,), bloques=(("ord_ayer4", "oy4"), ("ord_hoy4", "oh4"))),
    *_campos_de_alarmas(),

    # ---- De todo el día
    Campo("CMSMilkYieldTotalToday", "Leche de hoy, suma de los ordeños", _ORD, "num", "oh.total", bloque="ord_hoy", unidad="kg", decimales=2, verificado=False,
          nota="la suma de los kg de TODOS sus ordeños del día de «Calcular al» (SessionMilkYield), como la de ayer; el día en curso suele estar a medio cargar; " + _SIN_COMPARAR),
    Campo("TotalMilkYieldYesterdayAndToday", "Leche de ayer y de hoy", _ORD, "num", "CASE WHEN oy.total IS NOT NULL OR oh.total IS NOT NULL THEN ISNULL(oy.total, 0) + ISNULL(oh.total, 0) END",
          bloque="ord_ayer", bloques=("ord_hoy",), unidad="kg", decimales=2, verificado=False, nota="la suma de los kg de los ordeños desde el día anterior a «Calcular al»; " + _SIN_COMPARAR),
    Campo("CMSAvgRelativeYieldYesterday", "Producción relativa de ayer", _ORD_AYER, "num", "ay.rel", bloque="alarmas_ayer", unidad="%", decimales=1, verificado=False,
          nota="el promedio de la producción relativa de sus ordeños con leche y con leche esperada del día anterior a «Calcular al»; " + _SIN_COMPARAR),
    Campo("CMSAvgRelativeYieldToday", "Producción relativa de hoy", _ORD_HOY, "num", "ah.rel", bloque="alarmas_hoy", unidad="%", decimales=1, verificado=False,
          nota="el promedio de la producción relativa de sus ordeños con leche y con leche esperada del día de «Calcular al»; " + _SIN_COMPARAR),
    Campo("CMSAverageRelativeConductivityYesterday", "Conductividad relativa de ayer, promedio", _ORD_AYER, "num", "ay.condrel", bloque="alarmas_ayer", unidad="%", decimales=0, verificado=False,
          nota="el promedio de la conductividad relativa de sus ordeños del día anterior a «Calcular al», sin los que no tienen lectura (0); " + _SIN_COMPARAR),
    Campo("BloodAlarmYesterdayAnyMilking", "Alarma de sangre en algún ordeño de ayer", _ORD_AYER, "txt", _si_no("ISNULL(ay.sangre, 0) = 1"), bloque="alarmas_ayer", agrupable=True, valores=SI_NO,
          verificado=False, nota="«Sí» si algún ordeño del día anterior a «Calcular al» tuvo la alarma de sangre; " + _SIN_COMPARAR),
    Campo("BloodAlarmTodayAnyMilking", "Alarma de sangre en algún ordeño de hoy", _ORD_HOY, "txt", _si_no("ISNULL(ah.sangre, 0) = 1"), bloque="alarmas_hoy", agrupable=True, valores=SI_NO,
          verificado=False, nota="«Sí» si algún ordeño del día de «Calcular al» tuvo la alarma de sangre; " + _SIN_COMPARAR),
    Campo("CMSConductivityAlarmYesterdayAnyMilkingNumber", "Alarma de conductividad en algún ordeño de ayer", _ORD_AYER, "txt", _si_no("ISNULL(ay.condal, 0) = 1"), bloque="alarmas_ayer",
          agrupable=True, valores=SI_NO, verificado=False, nota="«Sí» si algún ordeño del día anterior a «Calcular al» tuvo la alarma de conductividad; " + _SIN_COMPARAR),
    Campo("CMSMilkYesterdayAndTodayLYA", "Alarma de leche baja ayer u hoy", _ORD, "txt", _si_no("ISNULL(ay.baja, 0) = 1 OR ISNULL(ah.baja, 0) = 1"), bloque="alarmas_ayer", bloques=("alarmas_hoy",),
          agrupable=True, valores=SI_NO, verificado=False, nota="«Sí» si algún ordeño desde el día anterior a «Calcular al» tuvo la alarma de leche baja; " + _SIN_COMPARAR),
    Campo("RelativeYieldTodayAndYesterdayForMilkingNumber1To4", "Producción relativa más baja de ayer y hoy", _ORD, "num",
          "CASE WHEN ay.relmin IS NULL OR ah.relmin < ay.relmin THEN ah.relmin ELSE ay.relmin END", bloque="alarmas_ayer", bloques=("alarmas_hoy",), unidad="%", decimales=1, verificado=False,
          nota="la menor producción relativa de sus ordeños 1 a 4 con leche y leche esperada, de ayer y de hoy (el Min() de DelPro); " + _SIN_COMPARAR),

    # ---- Lo que mira el reloj
    Campo("LatestRelativeYieldPercentage", "Producción relativa del último ordeño", _ORD, "num",
          "CASE WHEN u1.OID IS NULL THEN NULL WHEN u1.ExpectedYield > 0 THEN u1.TotalYield / u1.ExpectedYield * 100 ELSE 0 END", bloque="ult_24h", unidad="%", decimales=1, verificado=False,
          nota="la del último ordeño con leche de las últimas 24 horas " + _AHORA + "; " + _SIN_COMPARAR),
    Campo("LatestYieldLast24h", "Leche del último ordeño", _ORD, "num", "u1.TotalYield", bloque="ult_24h", unidad="kg", decimales=2, verificado=False,
          nota="los kg del último ordeño con leche de las últimas 24 horas " + _AHORA + "; " + _SIN_COMPARAR),
    Campo("RelativeConductivityLastMilking", "Conductividad relativa del último ordeño", _ORD, "num", "u1.RelativeConductivity", bloque="ult_24h", unidad="%", decimales=0, verificado=False,
          nota="la del último ordeño con leche de las últimas 24 horas " + _AHORA + "; " + _SIN_COMPARAR),
    Campo("LowYieldLastMilkingLast24h", "Alarma de leche baja en el último ordeño", _ORD, "txt",
          _si_no("ulb.fin >= u1.EndTime"), bloque="ult_24h", bloques=("alarma_baja",), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: «Sí» si desde el fin de su último ordeño con leche de las últimas 24 horas (reloj de la PC) hubo una alarma de leche baja; " + _SIN_COMPARAR),
    Campo("AvgDailyYieldLast48h", "Leche por día de las últimas 48 horas", _ORD, "num", "o24.leche48 / 2", bloque="ord_24h", unidad="kg", decimales=1, verificado=False,
          nota="la leche de los ordeños de las últimas 48 horas " + _AHORA + ", dividida 2 (la fórmula de DelPro); " + _SIN_COMPARAR),
    Campo("RelativeYieldLast1Milking", "Producción relativa del último ordeño (48 h)", _ORD, "num", "ry1.rel", bloque="rel_ult1", unidad="%", decimales=1, verificado=False,
          nota="la función de DelPro dbo.GetRelativeYieldLastMilkings con 1 ordeño: los de las últimas 48 horas " + _AHORA + "; " + _SIN_COMPARAR),
    Campo("RelativeYieldLast3Milkings", "Producción relativa de los últimos 3 ordeños", _ORD, "num", "ry3.rel", bloque="rel_ult3", unidad="%", decimales=1, verificado=False,
          nota="la función de DelPro dbo.GetRelativeYieldLastMilkings con 3 ordeños: los de las últimas 48 horas " + _AHORA + "; " + _SIN_COMPARAR),
    *(_variante("RelativeYieldLastMilkings", "NumberOfMilkings", n, f"Producción relativa de los últimos {n} ordeños (elegido en DelPro)", _ORD, "num", f"ry{n}.rel", bloque=f"rel_ult{n}", unidad="%",
                decimales=1, nota=f"la función de DelPro dbo.GetRelativeYieldLastMilkings con {n} ordeño(s): los de las últimas 48 horas " + _AHORA + "; " + _SIN_COMPARAR) for n in (1, 2, 3)),
)})

# ---- Tanda 7, historia: la producción por mes, el pico de cada lactancia, los descartes, la condición corporal anterior y algunos datos de la reproducción. Cada fórmula es la de DelPro.
_MES = "Leche por mes"
_NOMBRE_MES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def _bloque_mes(mes: int, atras: int) -> Bloque:
    """La leche de un mes de un año (el de «Calcular al» menos `atras`): la suma y el promedio de los días con leche, como `AnimalDailys[Month = ... AND YearOffset = ...]` de DelPro. Un bloque por mes:
    leer los dos años juntos pide demasiada memoria."""
    primero = f"DATEFROMPARTS(YEAR(@HOY) - {atras}, {mes}, 1)"
    id_ = f"mes_{mes}_{atras}"
    return Bloque(id_, "LEFT JOIN (SELECT d.BasicAnimal AS animal, SUM(d.TotalYield) AS total, AVG(d.TotalYield) AS prom FROM AnimalDaily d WHERE d.GCRecord IS NULL AND d.TotalYield > 0 "
                       f"AND d.Date >= {primero} AND d.Date < DATEADD(month, 1, {primero}) GROUP BY d.BasicAnimal) {id_} ON {id_}.animal = b.OID")


_LACT_PICOS = 5
BLOQUES.update({
    **{f"mes_{m}_{a}": _bloque_mes(m, a) for m in range(1, 13) for a in (0, 1)},
    # El pico y los días al pico de cada lactancia (1 a 5), del resumen de lactancias
    "lact_picos": Bloque("lact_picos", "LEFT JOIN (SELECT s.Animal AS animal, " + ", ".join(
        f"MAX(CASE WHEN s.LactationNumber = {n} THEN s.PeakYield END) AS pico{n}, MAX(CASE WHEN s.LactationNumber = {n} THEN s.DaysToPeak END) AS dias{n}" for n in range(1, _LACT_PICOS + 1))
        + f" FROM AnimalLactationSummary s WHERE s.GCRecord IS NULL AND s.LactationNumber BETWEEN 1 AND {_LACT_PICOS} GROUP BY s.Animal) lpi ON lpi.animal = b.OID"),
    # El toro de la última inseminación: el del semen o, sin semen, el toro (DelPro: `SireBullID`)
    "ult_insem_toro": Bloque("ult_insem_toro", "LEFT JOIN BasicAnimal tb ON tb.OID = ein.Bull", requiere=("ult_insem_det",)),
    # La facilidad del último parto (un texto de la lista de DelPro: Normal, Hard…)
    "parto_facil": Bloque("parto_facil", "LEFT JOIN EventCalving ecv ON ecv.OID = pa.OID LEFT JOIN TextLookupItem fac ON fac.OID = ecv.CalvingEase", requiere=("parto",)),
    # La salida por descarte del día en que salió (el evento de salida de tipo descarte, como DelPro)
    "salida_descarte": Bloque("salida_descarte", "LEFT JOIN (SELECT a.BasicAnimal AS animal, MAX(a.DateAndTime) AS fecha FROM EventExit x INNER LOOP JOIN AbstractAnimalEvent a ON a.OID = x.OID "
                                                 "AND a.GCRecord IS NULL INNER LOOP JOIN BasicAnimal q ON q.OID = a.BasicAnimal AND q.ExitDate = a.DateAndTime WHERE x.ExitType = 6 "
                                                 "GROUP BY a.BasicAnimal) sad ON sad.animal = b.OID"),
    # Los motivos y la fecha prevista de la última decisión de descarte (la del índice de DelPro)
    "descarte_det": Bloque("descarte_det", "LEFT JOIN EventCullDecision ecd ON ecd.OID = ed.OID LEFT JOIN TextLookupItem mo1 ON mo1.OID = ecd.CullReason1 "
                                           "LEFT JOIN TextLookupItem mo2 ON mo2.OID = ecd.CullReason2", requiere=("ult_descarte",)),
    # Hasta cuándo no se puede faenar por un tratamiento (DelPro lo llama MeatWaitEndDate: se asume que es NotSlaughterEndDate), solo lo que sigue en el futuro (reloj de la PC)
    "carne": Bloque("carne", "LEFT JOIN (SELECT a.BasicAnimal AS animal, MAX(d.NotSlaughterEndDate) AS fin FROM DiagnosisTreatmentEvent d INNER LOOP JOIN AbstractAnimalEvent a ON a.OID = d.OID "
                             "AND a.GCRecord IS NULL WHERE d.NotSlaughterEndDate > GETDATE() GROUP BY a.BasicAnimal) crn ON crn.animal = b.OID"),
    # La última lectura de la cámara de condición corporal ANTERIOR al inicio de la lactancia en curso (DelPro: `dbo.GetLastBcsValuePrevLactation`), buscada por animal en su índice
    "bcs_lact_ant": Bloque("bcs_lact_ant", "OUTER APPLY (SELECT TOP 1 x.BcsValue AS valor, x.DateAndTime AS fecha FROM BcsDailyData x WHERE x.Animal = b.OID "
                                           "AND x.DateAndTime < CAST(CAST(r.LastLactationChangeDate AS date) AS datetime) ORDER BY x.DateAndTime DESC) bpa", requiere=("repro",)),
})

CATALOGO.update({c.id: c for c in (
    *(Campo(f"{item}_{m}_{a}", f"{nombre} de {_NOMBRE_MES[m - 1]} · {'año de «Calcular al»' if a == 0 else 'año anterior'}", _MES, "num", f"mes_{m}_{a}.{col}", bloque=f"mes_{m}_{a}", unidad="kg",
            decimales=1, item=item, parametros=(("Month", str(m)), ("YearOffset", str(a))), verificado=False,
            nota=f"{que} de {_NOMBRE_MES[m - 1]} {'del año de «Calcular al»' if a == 0 else 'del año anterior'}, de los días con leche (DelPro: Month = {m}, YearOffset = {a}; se asume que YearOffset "
                 "cuenta años para atrás); " + _SIN_COMPARAR)
      for item, col, nombre, que in (("YieldInMonth", "total", "Leche", "la suma de la leche"), ("AvgDailyYieldInMonth", "prom", "Leche por día", "el promedio diario de leche"))
      for m in range(1, 13) for a in (0, 1)),
    *(_variante("PeakYieldLactation", "LactationNumber", n, f"Pico de la lactancia {n}", _ORD, "num", f"lpi.pico{n}", bloque="lact_picos", unidad="kg", decimales=1,
                nota=f"el pico (AnimalLactationSummary.PeakYield) de la lactancia {n}; " + _SIN_COMPARAR) for n in range(1, _LACT_PICOS + 1)),
    *(_variante("DaysToPeakLactation", "LactationNumber", n, f"Días al pico de la lactancia {n}", _ORD, "num", f"NULLIF(lpi.dias{n}, 0)", bloque="lact_picos", unidad="días",
                nota=f"los días al pico (AnimalLactationSummary.DaysToPeak) de la lactancia {n}; 0 se muestra vacío, como en DelPro; " + _SIN_COMPARAR) for n in range(1, _LACT_PICOS + 1)),
    Campo("YesterdayDeviationSevenDayAverageYield", "Leche de ayer contra el promedio de 7 días", _ORD, "num", "ly.TotalYield - p7.prom7", bloque="leche_ayer", bloques=("prom7",), unidad="kg",
          decimales=1, verificado=False, nota="la leche de ayer menos el promedio de los 7 días anteriores; vacío sin alguno de los dos; " + _SIN_COMPARAR),
    Campo("YesterdayDeviationSevenDayAveragePercentage", "Leche de ayer contra el promedio de 7 días, en %", _ORD, "num",
          "CASE WHEN p7.prom7 > 0 THEN (ly.TotalYield - p7.prom7) / p7.prom7 * 100 ELSE 0 END", bloque="leche_ayer", bloques=("prom7",), unidad="%", decimales=1, verificado=False,
          nota="la fórmula de DelPro: la diferencia entre la leche de ayer y el promedio de 7 días, sobre ese promedio; sin promedio es 0; " + _SIN_COMPARAR),
    Campo("TotalMilkYieldLastLactation", "Leche total de la lactancia anterior", _ORD, "num", "NULLIF(hp.TotalYield, 0)", bloque="lact_ant", unidad="kg", decimales=2, verificado=False,
          nota="la función de DelPro dbo.GetTotalYieldInLactation de la lactancia anterior (HistoryAnimalLactationInfo); 0 es vacío; " + _SIN_COMPARAR),
    Campo("LastBcsValueDate", "Fecha de la última condición corporal (cámara)", _BCS, "fecha", "bu.fecha", bloque="bcs_ultimo", tabla="BcsDailyData", verificado=False,
          nota="la fecha de la última lectura de la cámara; " + _SIN_COMPARAR),
    Campo("LastBcsValuePrevLactation", "Condición corporal de la lactancia anterior (cámara)", _BCS, "num", "bpa.valor", bloque="bcs_lact_ant", decimales=1, tabla="BcsDailyData", verificado=False,
          nota="la última lectura de la cámara anterior al inicio de la lactancia en curso (dbo.GetLastBcsValuePrevLactation); " + _SIN_COMPARAR),
    Campo("LastBcsValuePrevLactationDate", "Fecha de la condición corporal de la lactancia anterior", _BCS, "fecha", "bpa.fecha", bloque="bcs_lact_ant", tabla="BcsDailyData", verificado=False,
          nota="la fecha de esa lectura (dbo.GetLastBcsDatePrevLactation); " + _SIN_COMPARAR),
    Campo("BodyScoreLatestEventDate", "Fecha de la última condición corporal (a mano)", _SAL, "fecha", "bs.fecha", bloque="bcs_manual", verificado=False,
          nota="la fecha del último evento de condición corporal cargado a mano (EventBCS); " + _SIN_COMPARAR),
    Campo("LatestGroupChangeEventDate", "Fecha del último cambio de rodeo", _GEN, "fecha", "eg.DateAndTime", bloque="cambio_grupo", verificado=False,
          nota="el último cambio de rodeo (el índice de DelPro); " + _SIN_COMPARAR),
    Campo("CullDate", "Fecha de descarte", _GEN, "fecha", "sad.fecha", bloque="salida_descarte", verificado=False,
          nota="la fecha del evento de salida por descarte del día en que salió (la fórmula de DelPro). Solo aparece con «Incluir animales descartados»; " + _SIN_COMPARAR),
    Campo("CullDecisionReason1", "Motivo de descarte", _GEN, "txt", "mo1.ItemValue", bloque="descarte_det", agrupable=True, verificado=False,
          nota="el primer motivo de la última decisión de descarte (la lista de textos de DelPro); " + _SIN_COMPARAR),
    Campo("CullDecisionReason2", "Segundo motivo de descarte", _GEN, "txt", "mo2.ItemValue", bloque="descarte_det", agrupable=True, verificado=False,
          nota="el segundo motivo de la última decisión de descarte; " + _SIN_COMPARAR),
    Campo("ExpectedCullDate", "Fecha prevista de descarte", _GEN, "fecha", "ecd.ExpectedCullDate", bloque="descarte_det", verificado=False,
          nota="la fecha prevista de la última decisión de descarte; casi ninguna la tiene en La Ponderosa; " + _SIN_COMPARAR),
    Campo("MeatWaitDaysRemaining", "Días que faltan para poder faenar", _SAL, "num", "DATEDIFF(minute, GETDATE(), crn.fin) / 1440.0", bloque="carne", unidad="días", decimales=1, verificado=False,
          nota="el tiempo hasta el fin de la espera de carne más lejana de sus tratamientos, contado desde AHORA (el reloj de la PC); DelPro lo llama MeatWaitEndDate y se asume que es la columna "
               "NotSlaughterEndDate (no faenar); " + _SIN_COMPARAR),
    Campo("LastInseminationSire", "Toro de la última inseminación", _REP, "txt", "CASE WHEN ein.Semen IS NULL THEN tb.BullID ELSE smn.BullID END", bloque="ult_insem_toro", verificado=False,
          nota="el identificador del toro del semen de la última inseminación (o del toro, sin semen), como la fórmula de DelPro; " + _SIN_COMPARAR),
    Campo("LastCalvingEase", "Facilidad del último parto", _REP, "txt", "fac.ItemValue", bloque="parto_facil", agrupable=True, verificado=False,
          nota="la facilidad del último parto (la lista de textos de DelPro: Normal, Hard, Dislocation, Caesarean); " + _SIN_COMPARAR),
    Campo("DaysSinceLastDryOff", "Días desde el último secado", _REP, "num", "DATEDIFF(day, es.DateAndTime, @HOY)", bloque="ult_secado", unidad="días", verificado=False,
          nota="días entre el último secado (el índice de DelPro, que se reinicia con cada parto) y «Calcular al»; " + _SIN_COMPARAR),
    Campo("DaysOpen", "Días abiertos", _REP, "num", "CASE WHEN r.IsPregnant = 1 THEN DATEDIFF(day, pa.DateAndTime, ee.DateAndTime) END", bloque="repro", bloques=("parto", "insem_efectiva"),
          unidad="días", verificado=False, nota="la fórmula de DelPro: de una preñada, los días entre su último parto y la inseminación efectiva; " + _SIN_COMPARAR),
    Campo("DaysSinceLastEffectiveInsemination", "Días desde la inseminación efectiva", _REP, "num", "DATEDIFF(day, ee.DateAndTime, @HOY)", bloque="insem_efectiva", unidad="días", verificado=False,
          nota="días entre la inseminación efectiva (el índice de DelPro) y «Calcular al»; " + _SIN_COMPARAR),
)})


# ==================================================================================================================================================================
# La reproducción con los plazos del tambo (30/11/2026): las fórmulas de DelPro (`DDMReportItem.Expression`) con los plazos de `ReproductionSetting` (bloque `ajustes`)
# ==================================================================================================================================================================

BLOQUES.update({
    # El último evento de ración preparto que apunta el índice de DelPro (`LatestHistoryIndex.BuildUp`)
    "ult_preparto": Bloque("ult_preparto", "LEFT JOIN AbstractAnimalEvent ebu ON ebu.OID = ix.BuildUp AND ebu.GCRecord IS NULL", requiere=("indice",)),
})

CATALOGO.update({c.id: c for c in (
    Campo("DaysToPregnCheck", "Días para el control de gestación", _REP, "num", "DATEDIFF(day, @HOY, CAST(r.ExpectedPregnancyCheckDate AS date))", bloque="repro", unidad="días", verificado=False,
          nota="días entre «Calcular al» y la fecha prevista de control de gestación que guarda DelPro (negativo = ya pasó); " + _SIN_COMPARAR),
    Campo("CalvingDue", "Parto por atender", _REP, "txt",
          _si_no(f"b.[Group] IS NOT NULL AND {_PARTO_ESPERADO} IS NOT NULL AND rs.aviso_parto_act = 1 AND @HOY >= DATEADD(day, -rs.aviso_parto, CAST({_PARTO_ESPERADO} AS date))"),
          bloque="repro", bloques=_ADEMAS_PARTO, agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: «Calcular al» llegó a la fecha esperada de parto menos los días de atención antes del parto que el tambo tiene en DelPro (ajuste 16, si está activo); " + _SIN_COMPARAR),
    Campo("IsInHeatWindow", "En ventana de celo", _REP, "txt", _si_no(_VENTANA_DE_CELO), bloque="ult_celo", bloques=("repro", "ajustes"), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: no preñada, con el celo informado, y «Calcular al» cae en la ventana alrededor de un celo esperado (cada ciclo a partir del último, desde la atención antes hasta "
               "la atención después: ajustes 9, 11 y 12 de DelPro); " + _SIN_COMPARAR),
    Campo("InseminationCheckDue", "Control de retorno al celo por hacer", _REP, "txt",
          _si_no(f"b.ToBeCulled = 0 AND ein.IsAddedByBullGroupChangeEvent = 0 AND r.BreedingState = 4 AND {_VENTANA_DE_CELO} AND {_DIAS_DESDE_CELO} >= rs.ciclo - rs.celo_antes "
                 "AND rs.celo_antes_act = 1"),
          bloque="ult_celo", bloques=("repro", "insem_efectiva", "ult_insem_det", "ajustes"), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: una inseminada (no por entrar a un rodeo con toro) que no es para descarte, en ventana de celo, con por lo menos un ciclo menos la atención previa desde el "
               "último celo y con esa atención activa (DelPro: InseminationCheckDue); " + _SIN_COMPARAR),
    Campo("ExpectedBuildUpDate", "Fecha esperada de la ración preparto", _REP, "fecha", _FECHA_PREPARTO, bloque="repro", bloques=_ADEMAS_PREPARTO, verificado=False,
          nota="la fórmula de DelPro: la fecha esperada de parto menos los días de ración extra preparto (ajuste 8), solo si ese plazo está activo en DelPro y el animal todavía no la empezó; "
               "vacía si el tambo no la usa; " + _SIN_COMPARAR),
    Campo("DaysToBuildUp", "Días para la ración preparto", _REP, "num", f"DATEDIFF(day, @HOY, CAST({_FECHA_PREPARTO} AS date))", bloque="repro", bloques=_ADEMAS_PREPARTO, unidad="días",
          verificado=False, nota="días entre «Calcular al» y la fecha esperada de la ración preparto (DelPro: DaysToBuildUp); " + _SIN_COMPARAR),
    Campo("BuildUpDue", "Ración preparto por empezar", _REP, "txt",
          _si_no(f"{_FECHA_PREPARTO} IS NOT NULL AND rs.aviso_preparto_act = 1 AND @HOY >= DATEADD(day, -rs.aviso_preparto, CAST({_FECHA_PREPARTO} AS date))"),
          bloque="repro", bloques=_ADEMAS_PREPARTO, agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro: «Calcular al» llegó a la fecha esperada de la ración preparto menos los días de atención previa (ajuste 15, si está activo); " + _SIN_COMPARAR),
    Campo("IsOpen", "Abierta, pasada la espera voluntaria", _REP, "txt",
          _si_no("b.[Group] IS NOT NULL AND r.IsInseminated = 0 AND r.IsPregnant = 0 AND ((r.LastLactationChangeDate IS NOT NULL AND @HOY >= DATEADD(day, rs.pev_vacas, CAST(r.LastLactationChangeDate AS date))) "
                 "OR (r.LastLactationChangeDate IS NULL AND @HOY >= DATEADD(day, rs.pev_novillas, CAST(b.BirthDate AS date))))"),
          bloque="repro", bloques=("ajustes",), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro (IsOpen): ni inseminada ni preñada, y ya pasó la espera: desde el último cambio de lactancia, los días de primera inseminación de las vacas (ajuste 2); "
               "sin lactancia, desde que nació, los de las vaquillonas (ajuste 0); " + _SIN_COMPARAR),
    Campo("IsFresh", "Fresca, en la espera voluntaria", _REP, "txt",
          _si_no("b.[Group] IS NOT NULL AND r.IsInseminated = 0 AND r.LastLactationChangeDate IS NOT NULL AND @HOY < DATEADD(day, rs.pev_vacas, CAST(r.LastLactationChangeDate AS date))"),
          bloque="repro", bloques=("ajustes",), agrupable=True, valores=SI_NO, verificado=False,
          nota="la fórmula de DelPro (IsFresh): sin inseminar y todavía dentro de los días de primera inseminación de las vacas (ajuste 2) desde el último cambio de lactancia; " + _SIN_COMPARAR),
)})
