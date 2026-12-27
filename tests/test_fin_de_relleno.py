# -*- coding: utf-8 -*-
"""Sala convencional: un fin de ordeño de RELLENO es desconocido, en las consultas por visita y en las de duración.

DelPro a veces guarda como fin un relleno: la medianoche UTC, que cae antes del comienzo, o «comienzo + 480 s» grabado
antes de que esa hora llegue. Las consultas se corren de verdad contra una base SQLite en memoria, con las dos funciones
de fecha de SQL Server que usan."""
import datetime
import re
import sqlite3
import unittest

import dia_tambo  # noqa: E402
import rutina
from salas import convencional

DIA = "2026-12-03"

# nombre: (comienzo, fin guardado, cuándo se grabó la fila, ¿el fin es un dato?)
CASOS = {
    "normal": ("05:00:00", "05:05:30", "05:05:32", True),
    "relleno_de_480_s": ("05:10:00", "05:18:00", "05:10:01", False),
    "480_s_de_verdad": ("05:20:00", "05:28:00", "05:28:03", True),
    "grabado_60_s_antes_del_fin": ("05:30:00", "05:35:00", "05:34:00", True),
    "grabado_61_s_antes_del_fin": ("05:40:00", "05:45:00", "05:43:59", False),
    "sin_hora_de_grabado": ("05:50:00", "05:55:00", None, True),
    "medianoche_utc": ("21:05:00", "21:00:00", "21:12:00", False),
}
# La duración media de los que sí tienen fin: 330, 480, 300 y 300 segundos.
DURACION_MEDIA = 352.5


def _texto(momento) -> str:
    return momento.strftime("%Y-%m-%d %H:%M:%S")


def _momento(hora):
    return None if hora is None else datetime.datetime.fromisoformat(f"{DIA} {hora}")


def _dateadd(parte, n, fecha):
    if fecha is None:
        return None
    return _texto(datetime.datetime.fromisoformat(fecha) + datetime.timedelta(**{parte + "s": n}))


def _datediff(parte, desde, hasta):
    if desde is None or hasta is None:
        return None
    a, b = datetime.datetime.fromisoformat(desde), datetime.datetime.fromisoformat(hasta)
    return (b.date() - a.date()).days if parte == "day" else int((b - a).total_seconds())


def _para_sqlite(sql: str) -> str:
    sql = re.sub(r"\b(DATEADD|DATEDIFF)\((second|hour|day),", r"\1('\2',", dia_tambo.traducir(sql, 0))
    sql = sql.replace("CONVERT(varchar(10), CAST(y.BeginTime AS date), 120)", "date(y.BeginTime)")
    sql = sql.replace("CAST(y.BeginTime AS date)", "date(y.BeginTime)")
    return re.sub(r"OPTION\s*\([^()]*\)\s*$", "", sql.strip())


def base_con(ordenos: list):
    """`ordenos`: (comienzo, fin guardado, cuándo se grabó[, cuándo se identificó]) como datetime; el tercero puede ser
    None. Cada uno es de una vaca distinta (número 101 en adelante), en el puesto de su orden; si no se dice otra cosa,
    identificada 4 minutos antes de la leche."""
    base = sqlite3.connect(":memory:")
    base.create_function("DATEADD", 3, _dateadd)
    base.create_function("DATEDIFF", 3, _datediff)
    base.executescript("""
        CREATE TABLE SessionMilkYield (OID, BasicAnimal, AnimalDaily, BeginTime, EndTime, SystemEntryTimeStamp,
            TotalYield, ExpectedYield, RelativeConductivity, SessionNo);
        CREATE TABLE SessionMilkYieldEx (OID, MPCNo, IdTimestamp, ForcedRetract, NoOfReattaches, Slips, Blocks, KickOffs,
            SideNo, BatchNo, FlowZerotoFifteen, FlowFifteentoThirty, FlowThirtyToSixty, FlowSixtyTo120, AverageFlow,
            PeakFlow, TakeOffFlow, LowMilkFlowPercentage, ManualMode, ManualDetach, BlockOverride, LowYield,
            ConductivityAlarm, BloodAlarm);
        CREATE TABLE BasicAnimal (OID, Number, [Group], GCRecord);
        CREATE TABLE AnimalDaily (OID, BasicAnimal, Date, DIM, AnimalGroup, GCRecord);
        CREATE TABLE AbstractGroup (OID, Name, Number, GCRecord);
        INSERT INTO AbstractGroup VALUES (10, 'Rodeo 1', 1, NULL);
    """)
    for n, (comienzo, fin, grabado, *identificada) in enumerate(ordenos, 1):
        base.execute("INSERT INTO SessionMilkYield VALUES (?,?,?,?,?,?,12.0,12.0,100,1)",
                     (n, n, n, _texto(comienzo), _texto(fin), None if grabado is None else _texto(grabado)))
        base.execute("INSERT INTO SessionMilkYieldEx VALUES (?,?,?,0,0,0,0,0,1,1,100,200,250,260,2.2,4.4,0.6,5,0,0,0,0,0,0)",
                     (n, n, _texto(identificada[0] if identificada else comienzo - datetime.timedelta(minutes=4))))
        base.execute("INSERT INTO BasicAnimal VALUES (?,?,10,NULL)", (n, 100 + n))
        base.execute("INSERT INTO AnimalDaily VALUES (?,?,?,100,10,NULL)", (n, n, DIA))
    return base


def correr(base, sql: str) -> tuple:
    cursor = base.execute(_para_sqlite(sql))
    return [d[0] for d in cursor.description], [list(f) for f in cursor.fetchall()]


def por_columna(base, sql: str, clave: str, valor: str) -> dict:
    columnas, filas = correr(base, sql)
    return {f[columnas.index(clave)]: f[columnas.index(valor)] for f in filas}


class TestFinDeCadaVisita(unittest.TestCase):
    def setUp(self):
        self.base = base_con([tuple(_momento(h) for h in caso[:3]) for caso in CASOS.values()])
        self.nombre = dict(enumerate(CASOS, 1))          # puesto → caso

    def test_en_rutina_rendimiento_y_devolucion(self):
        esperado = {nombre: f"{DIA} {fin}" if es_dato else None for nombre, (_, fin, _, es_dato) in CASOS.items()}
        for consulta in (convencional.sql_rutina(DIA), convencional.sql_rendimiento(DIA, DIA),
                         convencional.sql_devolucion(DIA, DIA)):
            fines = por_columna(self.base, consulta, "puesto", "hora_fin")
            self.assertEqual({self.nombre[p]: f for p, f in fines.items()}, esperado)

    def test_la_duracion_de_cada_ordeno_en_unidades(self):
        esperado = {nombre: int((_momento(fin) - _momento(comienzo)).total_seconds()) if es_dato else None
                    for nombre, (comienzo, fin, _, es_dato) in CASOS.items()}
        duraciones = por_columna(self.base, convencional.sql_unidades(DIA, DIA), "puesto", "duracion_s")
        self.assertEqual({self.nombre[p]: d for p, d in duraciones.items()}, esperado)

    def test_los_promedios_de_duracion_de_flujos_no_lo_cuentan(self):
        for consulta in (convencional.sql_flujos_por_dia(DIA, DIA), convencional.sql_flujos_rodeos_dia(DIA, DIA),
                         convencional.sql_flujos_por_deo(DIA, DIA), convencional.sql_flujos_del_dia(DIA, DIA)):
            columnas, filas = correr(self.base, consulta)
            self.assertEqual([f[columnas.index("dur_seg")] for f in filas], [DURACION_MEDIA])


def turno(con_relleno: tuple) -> dict:
    """20 vacas que entran cada 30 s y se ordeñan 300 s; las de `con_relleno` (posiciones desde 0) quedaron con el
    «comienzo + 480 s» grabado al arrancar. Devuelve los componentes del puntaje de esa sesión, por clave."""
    ordenos = []
    for n in range(20):
        comienzo = _momento("05:00:00") + datetime.timedelta(seconds=30 * n)
        relleno = n in con_relleno
        fin = comienzo + datetime.timedelta(seconds=480 if relleno else 300)
        grabado = comienzo + datetime.timedelta(seconds=1) if relleno else fin + datetime.timedelta(seconds=2)
        ordenos.append((comienzo, fin, grabado))
    columnas, filas = correr(base_con(ordenos), convencional.sql_rutina(DIA))
    sesion, = convencional.analizar_dia("ninguno", columnas, filas, DIA, max_sesiones=3)["sesiones"]
    return {c["clave"]: c for c in sesion["detalle"]}


class TestLargoDeLaSesionEnRendimiento(unittest.TestCase):
    """Si los últimos ordeños quedaron sin fin, la sesión no termina en el último fin que sí quedó."""

    def setUp(self):
        ordenos = []
        for n in range(20):                                  # uno por minuto desde las 05:00, de 300 s
            comienzo = _momento("05:00:00") + datetime.timedelta(minutes=n)
            if n < 10:
                ordenos.append((comienzo, comienzo + datetime.timedelta(seconds=300),
                                comienzo + datetime.timedelta(seconds=302)))
            else:                                            # los diez últimos, con el relleno de 480 s
                ordenos.append((comienzo, comienzo + datetime.timedelta(seconds=480),
                                comienzo + datetime.timedelta(seconds=1)))
        self.ordenos = ordenos
        self.columnas, self.filas = correr(base_con(ordenos), convencional.sql_rendimiento(DIA, DIA))

    def test_un_ordeno_sin_fin_cuenta_por_lo_menos_hasta_que_arranco(self):
        sesion, = convencional.analizar_rendimiento("ninguno", self.columnas, self.filas, DIA, DIA)
        # La última vaca arrancó 05:19. El último fin conocido es 05:14 y daría 840 s en vez de 1.140.
        self.assertEqual((sesion["fin"], sesion["duracion_seg"]), (f"{DIA}T05:19:00", 1140))

    def test_un_registro_roto_no_estira_la_sesion(self):
        # Identificada durante el ordeño de las 5 pero con la leche anotada a las 12 y sin fin: no es de esta sesión.
        roto = (_momento("12:00:00"), _momento("12:08:00"), _momento("12:00:01"), _momento("05:05:00"))
        columnas, filas = correr(base_con(self.ordenos + [roto]), convencional.sql_rendimiento(DIA, DIA))
        sesion, = convencional.analizar_rendimiento("ninguno", columnas, filas, DIA, DIA)
        self.assertEqual(sesion["fin"], f"{DIA}T05:19:00")

    def test_la_rotativa_no_cambia(self):
        sesion, = rutina.analizar_rendimiento(self.columnas, self.filas, DIA, DIA)
        self.assertEqual(sesion["fin"], f"{DIA}T05:14:00")


class TestLargoDeLaSesionEnRutina(unittest.TestCase):
    """Lo mismo en «Rutina», que además arranca cada tramo en la identificación: sin fin, la vaca cuenta hasta la leche."""

    def setUp(self):
        self.ordenos = []
        for n in range(20):                                  # uno por minuto desde las 05:00; identificadas 4 min antes
            comienzo = _momento("05:00:00") + datetime.timedelta(minutes=n)
            segundos, grabado = (300, 302) if n < 10 else (480, 1)          # los diez últimos, con el relleno
            self.ordenos.append((comienzo, comienzo + datetime.timedelta(seconds=segundos),
                                 comienzo + datetime.timedelta(seconds=grabado)))

    def sesion(self, ordenos):
        columnas, filas = correr(base_con(ordenos), convencional.sql_rutina(DIA))
        sesion, = convencional.analizar_dia("ninguno", columnas, filas, DIA, max_sesiones=3)["sesiones"]
        return sesion

    def test_un_ordeno_sin_fin_cuenta_por_lo_menos_hasta_que_arranco(self):
        # De la primera identificación (04:56) a la última leche (05:19); sin esto terminaba en 05:15, cuando la
        # identificaron.
        sesion = self.sesion(self.ordenos)
        self.assertEqual((sesion["fin"], sesion["duracion_min"]), (f"{DIA}T05:19:00", 23))

    def test_un_registro_roto_no_estira_la_sesion(self):
        roto = (_momento("12:00:00"), _momento("12:08:00"), _momento("12:00:01"), _momento("05:05:00"))
        self.assertEqual(self.sesion(self.ordenos + [roto])["fin"], f"{DIA}T05:19:00")

    def test_la_rotativa_no_cambia(self):
        columnas, filas = correr(base_con(self.ordenos), convencional.sql_rutina(DIA))
        sesion, = rutina.analizar_dia(columnas, filas, DIA, max_sesiones=3)["sesiones"]
        self.assertEqual(sesion["fin"], f"{DIA}T05:15:00")


class TestPuntajeDeRutina(unittest.TestCase):
    def test_un_relleno_no_hace_lerda_a_la_vaca(self):
        lerdas = turno(con_relleno=(7,))["lerdas"]
        self.assertEqual(lerdas["valor"], 100)
        self.assertIn("0 vaca(s)", lerdas["info"])
        self.assertIn("(300s)", lerdas["info"])

    def test_con_demasiados_rellenos_lo_que_depende_del_fin_queda_sin_dato(self):
        # 3 de 20 = 85 % con fin: por debajo de FIN_VALIDO_MIN.
        componentes = turno(con_relleno=(3, 7, 11))
        for clave in ("lerdas", "manejo_corral", "ocupacion"):
            self.assertIsNone(componentes[clave]["valor"], clave)
        self.assertIn("85%", componentes["manejo_corral"]["info"])


if __name__ == "__main__":
    unittest.main()
