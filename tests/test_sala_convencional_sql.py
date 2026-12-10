# -*- coding: utf-8 -*-
"""Las consultas de la sala convencional: que traigan lo que la pantalla lee y no se aparten de las de la rotativa."""
import pathlib
import re
import unittest

import db
import ordeno
import sala_convencional
from salas import convencional

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def partes(select: str) -> list:
    """Una lista de columnas SQL cortada por las comas que están fuera de paréntesis."""
    salida, nivel, actual = [], 0, ""
    for c in re.sub(r"--[^\n]*", "", select):
        nivel += (c == "(") - (c == ")")
        if c == "," and nivel == 0:
            salida.append(actual)
            actual = ""
        else:
            actual += c
    salida.append(actual)
    return [p.strip() for p in salida]


def columnas(select: str) -> list:
    """Los nombres que devuelve esa lista."""
    nombres = []
    for parte in partes(select):
        alias = re.search(r"\bAS\s+\[?(\w+)\]?$", parte, re.I)
        nombres.append(alias.group(1) if alias else parte.split(".")[-1].strip("[]"))
    return nombres


def _lista_del_select(sql: str, desde: str) -> str:
    """Lo que está entre el último SELECT y «FROM {desde}»."""
    final = sql.rindex(f"FROM {desde}")
    inicio = sql.rindex("SELECT\n", 0, final) if "SELECT\n" in sql[:final] else sql.rindex("SELECT ", 0, final)
    return sql[inicio + len("SELECT"):final]


def columnas_de_la_consulta(sql: str, desde: str) -> list:
    return columnas(_lista_del_select(sql, desde))


def expresiones(sql: str, desde: str) -> dict:
    """{columna: expresión sin el «AS …», sin diferencias de espacios}."""
    lista = _lista_del_select(sql, desde)
    cuentas = [" ".join(re.sub(r"\s+AS\s+\[?\w+\]?$", "", p, flags=re.I).split()) for p in partes(lista)]
    return dict(zip(columnas(lista), cuentas))


def bloque(sql: str, nombre: str) -> str:
    """El texto de un CTE «nombre AS ( … )», sin diferencias de espacios."""
    inicio = sql.index(f"{nombre} AS (")
    nivel = 0
    for i in range(sql.index("(", inicio), len(sql)):
        nivel += (sql[i] == "(") - (sql[i] == ")")
        if nivel == 0:
            return " ".join(re.sub(r"--[^\n]*", "", sql[inicio:i + 1]).split())
    raise AssertionError(f"CTE {nombre} sin cerrar")


class TestFilasDeLaSala(unittest.TestCase):
    def setUp(self):
        self.vivo = sala_convencional.sql_sala_vivo("ninguno")
        self.sesion = sala_convencional.sql_sala_sesion()

    def test_trae_todo_lo_que_la_tarjeta_y_la_ficha_de_la_rotativa_leen(self):
        leidos = set()
        for archivo in ("rotativa_dibujo.js", "historial_vaca.js"):
            leidos |= set(re.findall(r"\bidx\.(\w+)", (RAIZ / "static" / "js" / archivo).read_text("utf-8")))
        trae = set(columnas_de_la_consulta(self.vivo, "tanda ta")) | set(sala_convencional.INC_COLS)
        # `visita` es de la rotativa (para pegar sus alarmas); `grupo_nombre` lo agrega la app, y `unidad_de_chips`
        # también, solo en la espina con unidades compartidas.
        self.assertEqual(leidos - trae - {"visita", "grupo_nombre", "unidad_de_chips"}, set())

    def test_lo_nuevo_de_cada_fila(self):
        trae = columnas_de_la_consulta(self.vivo, "tanda ta")
        for columna in ("posicion", "permiso", "tratamiento", "descartar", "apartar", "real_kg", "aviso_accion",
                        "aviso_diag", "aviso_trat", "aviso_fin_retiro", "sin_id", "dur_seg", "terminado"):
            self.assertIn(columna, trae)
        self.assertEqual(trae, columnas_de_la_consulta(self.sesion, "tanda ta"))

    def test_en_la_sesion_cada_ordeno_sin_identificar_es_una_fila(self):
        # El «comodín» es un solo animal: agrupando por animal quedaba una sola vaca sin identificar.
        self.assertIn("PARTITION BY y.BasicAnimal, CASE WHEN ISNULL(bb.Number, 0) = 0 THEN y.OID END", self.sesion)

    def test_la_duracion_no_cuenta_el_relleno_que_deja_el_equipo(self):
        self.assertIn("y.EndTime <= DATEADD(second, 60, y.SystemEntryTimeStamp)", self.vivo)


class TestTurno(unittest.TestCase):
    def test_lee_solo_el_final_de_las_tablas_de_ordenos(self):
        # Sin esto SQL recorre la tabla de ordeños entera (6.100 páginas en La Martina) para traer 48 horas, y la
        # pantalla en vivo lo repite cada 30 s sobre la base de DelPro.
        sql = sala_convencional.sql_sala_turno()
        self.assertIn("y.OID >= w.desde", sql)
        self.assertIn("ex.OID >= w.desde", sql)

    def test_no_le_pide_a_sql_memoria_para_ordenar_ni_para_cruzar(self):
        # Ordenar o cruzar por «hash» pide memoria de trabajo; en SQL Express esa espera puede dejar la consulta
        # trabada varios minutos, y las consultas van de a una. El orden lo pone Python (`test_sala_panel`).
        sql = sala_convencional.sql_sala_turno()
        self.assertNotIn("ORDER BY", sql)
        self.assertIn("LOOP JOIN", sql)

    def test_trae_lo_mismo_que_usa_rutina_mas_el_fin_real_el_animal_y_la_leche(self):
        turno = expresiones(sala_convencional.sql_sala_turno(), "ventana w")
        rutina = expresiones(convencional.sql_rutina("2026-12-03"), "SessionMilkYield y")
        # Las mismas cuentas sobre cada columna: el puntaje del panel tiene que ser el de la pantalla «Rutina».
        # El número de vaca solo cambia en que acá un ordeño sin animal no se pierde.
        self.assertEqual({k: turno.get(k) for k in rutina if k != "rp"}, {k: v for k, v in rutina.items() if k != "rp"})
        self.assertEqual(turno["rp"], "ISNULL(b.Number, 0)")
        self.assertIn("SystemEntryTimeStamp", turno["fin_real"])
        for columna in ("animal", "kg", "esperada_kg", "registro"):
            self.assertIn(columna, turno)


class TestMarcas(unittest.TestCase):
    def test_el_aviso_de_tratamiento_es_el_de_la_rotativa(self):
        self.assertEqual(bloque(sala_convencional.sql_sala_marcas(), "aviso"), bloque(ordeno.ORDENO_SQL, "aviso"))
        self.assertEqual(bloque(sala_convencional.sql_sala_vivo("ninguno"), "aviso"), bloque(ordeno.ORDENO_SQL, "aviso"))

    def test_no_ordenar_y_desechar_con_la_formula_de_delpro_y_sin_las_vacas_que_ya_se_fueron(self):
        sql = sala_convencional.sql_sala_marcas()
        for columna in ("DoNotMilk", "DumpMilk"):
            self.assertIn(f"nm.{columna}StartTime <= GETDATE() AND (nm.{columna}EndTime IS NULL "
                          f"OR nm.{columna}EndTime >= GETDATE())", sql)
        self.assertIn("b.ExitDate IS NULL", sql)
        self.assertEqual(columnas_de_la_consulta(sql, "BasicAnimal b"), [
            "animal", "rp", "grupo", "no_ordenar", "no_ordenar_hasta", "descartar", "descartar_hasta",
            "retiro_activo", "aviso_accion", "aviso_diag", "aviso_trat", "aviso_fin_retiro"])


class TestSoloLectura(unittest.TestCase):
    def test_todas_pasan_el_filtro_de_solo_lectura(self):
        for sql in (sala_convencional.sql_sala_vivo("ninguno"), sala_convencional.sql_sala_sesion(),
                    sala_convencional.sql_sala_turno(), sala_convencional.sql_sala_marcas()):
            db.validate_sql(sql)


if __name__ == "__main__":
    unittest.main()
