"""Lugares con etiqueta (QR/NFC) del check-list: alta de lugares, visitas con foto y cómo entran en las cuentas (03/12/2026).

Contra una base y una carpeta de fotos temporales. No importa `app`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_checklist_lugares -v
"""
import contextlib
import datetime
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import checklist

HOY = datetime.date.today().isoformat()
AYER = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
FOTO = (b"\xff\xd8foto", "image/jpeg")


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.carpeta = carpeta.name
        for parche in (mock.patch.object(checklist, "_DB_PATH", os.path.join(carpeta.name, "checklist.db")),
                       mock.patch.object(checklist, "DIR_FOTOS", os.path.join(carpeta.name, "fotos"))):
            parche.start()
            self.addCleanup(parche.stop)
        self.n = 0

    def lugar(self, nombre="Sala de vacío", tambo="t"):
        return checklist.crear_lugar(tambo, nombre, "admin")

    def con_tareas(self, lugar, *tareas):
        """Versión nueva de la plantilla: las tareas dadas, asignadas a ese lugar, más una sin lugar."""
        items = [{"frecuencia": "diario", "sector": "Rotativa", "tarea": t, "lugar_id": lugar["id"]} for t in tareas]
        items.append({"frecuencia": "diario", "sector": "Usher", "tarea": "Sin lugar", "lugar_id": None})
        checklist.guardar_plantilla("t", items, "admin")
        return checklist.items_de_lugar("t", lugar["id"])

    def visitar(self, lugar, estado="ok", comentario=None, respuestas=(), fecha=HOY, fotos=1, offline_id=None,
                usuario="pepe", tomada_en=None):
        self.n += 1
        return checklist.guardar_visita(
            codigo=lugar["codigo"], usuario=usuario, fecha=fecha, tomada_en=tomada_en or f"{fecha}T08:10:00",
            respuestas=list(respuestas), estado=estado, comentario=comentario,
            offline_id=offline_id or f"v{self.n}",
            fotos=[(checklist.nombre_de_foto(".jpg"), FOTO[0]) for _ in range(fotos)])


class TestLugares(Base):
    def test_crear_un_lugar_le_da_un_codigo_propio(self):
        a, b = self.lugar("  Sala de vacío  "), self.lugar("Bomba")
        self.assertEqual(a["nombre"], "Sala de vacío")
        self.assertTrue(a["activo"])
        self.assertGreaterEqual(len(a["codigo"]), 10)
        self.assertNotEqual(a["codigo"], b["codigo"])
        self.assertEqual(checklist.lugar_por_codigo(a["codigo"])["nombre"], "Sala de vacío")
        self.assertIsNone(checklist.lugar_por_codigo("no-existe"))

    def test_el_nombre_no_puede_estar_vacio_ni_repetido_entre_los_activos(self):
        a = self.lugar("Bomba")
        for nombre in ("", "   ", None, "x" * 81, "BOMBA"):
            with self.subTest(nombre=nombre), self.assertRaises(ValueError):
                self.lugar(nombre)
        self.lugar("Bomba", tambo="otro")                      # otro tambo, otro mundo
        checklist.actualizar_lugar("t", a["id"], activo=False)
        self.lugar("Bomba")                                    # el dado de baja ya no ocupa el nombre
        with self.assertRaises(ValueError):                    # y reactivarlo chocaría
            checklist.actualizar_lugar("t", a["id"], activo=True)

    def test_cambiar_el_nombre_no_cambia_la_etiqueta(self):
        a = self.lugar("Bomba")
        checklist.actualizar_lugar("t", a["id"], nombre="Bomba de vacío")
        despues = checklist.lugar_por_codigo(a["codigo"])
        self.assertEqual((despues["id"], despues["nombre"]), (a["id"], "Bomba de vacío"))
        with self.assertRaises(ValueError):
            checklist.actualizar_lugar("otro", a["id"], nombre="De otro tambo")

    def test_la_baja_no_borra_nada(self):
        a = self.lugar("Bomba")
        checklist.actualizar_lugar("t", a["id"], activo=False)
        self.assertFalse(checklist.lugar_por_codigo(a["codigo"])["activo"])
        self.assertEqual([(x["nombre"], x["activo"]) for x in checklist.lugares("t")], [("Bomba", False)])


class TestTareasDeUnLugar(Base):
    def test_la_plantilla_guarda_en_que_lugar_va_cada_tarea(self):
        lugar = self.lugar()
        tareas = self.con_tareas(lugar, "Nivel de vacío", "Fugas")
        self.assertEqual([i["tarea"] for i in tareas], ["Nivel de vacío", "Fugas"])
        lugares = {i["tarea"]: i["lugar_id"] for i in checklist.plantilla_vigente("t")["items"]}
        self.assertEqual(lugares, {"Nivel de vacío": lugar["id"], "Fugas": lugar["id"], "Sin lugar": None})
        self.assertEqual(checklist.lugares("t")[0]["tareas"], 2)

    def test_no_se_puede_usar_un_lugar_de_otro_tambo(self):
        ajeno = self.lugar("Bomba", tambo="otro")
        for lugar_id in (ajeno["id"], 999):
            with self.subTest(lugar_id=lugar_id), self.assertRaises(ValueError):
                checklist.guardar_plantilla("t", [{"frecuencia": "diario", "tarea": "x", "lugar_id": lugar_id}], "a")

    def test_una_base_de_antes_gana_la_columna_sin_perder_nada(self):
        ruta = checklist._DB_PATH
        with contextlib.closing(sqlite3.connect(ruta)) as con, con:
            con.execute("CREATE TABLE plantilla (id INTEGER PRIMARY KEY AUTOINCREMENT, tambo TEXT NOT NULL, "
                        "version INTEGER NOT NULL, creada_en TEXT NOT NULL, creada_por TEXT, UNIQUE (tambo, version))")
            con.execute("CREATE TABLE item (id INTEGER PRIMARY KEY AUTOINCREMENT, plantilla_id INTEGER NOT NULL, "
                        "orden INTEGER NOT NULL, frecuencia TEXT NOT NULL, sector TEXT NOT NULL, tarea TEXT NOT NULL)")
            con.execute("INSERT INTO plantilla (tambo, version, creada_en) VALUES ('t', 1, '2026-08-05T10:00:00')")
            con.execute("INSERT INTO item (plantilla_id, orden, frecuencia, sector, tarea) "
                        "VALUES (1, 1, 'diario', 'Usher', 'La de antes')")
        items = checklist.plantilla_vigente("t")["items"]
        self.assertEqual([(i["tarea"], i["lugar_id"]) for i in items], [("La de antes", None)])


class TestVisitas(Base):
    def test_una_visita_necesita_foto(self):
        lugar = self.lugar()
        for fotos in (0, 5):
            with self.subTest(fotos=fotos), self.assertRaises(ValueError):
                self.visitar(lugar, fotos=fotos)

    def test_la_etiqueta_tiene_que_servir(self):
        lugar = self.lugar()
        with self.assertRaises(ValueError):
            self.visitar({"codigo": "no-existe"})
        checklist.actualizar_lugar("t", lugar["id"], activo=False)
        with self.assertRaisesRegex(ValueError, "baja"):
            self.visitar(lugar)

    def test_hay_que_decir_como_esta_el_lugar_y_que_paso_si_esta_mal(self):
        lugar = self.lugar()
        for estado, comentario in ((None, None), ("na", None), ("no", None), ("no", "  ")):
            with self.subTest(estado=estado, comentario=comentario), self.assertRaises(ValueError):
                self.visitar(lugar, estado=estado, comentario=comentario)
        self.assertFalse(self.visitar(lugar, estado="no", comentario="pierde aceite")["duplicada"])

    def test_hay_que_contestar_todas_las_tareas_del_lugar_y_ninguna_de_otro(self):
        lugar = self.lugar()
        a, b = self.con_tareas(lugar, "A", "B")
        sin_lugar = [i for i in checklist.plantilla_vigente("t")["items"] if i["tarea"] == "Sin lugar"][0]
        ok = lambda item: {"item_id": item["id"], "estado": "ok"}
        casos = {"falta una": [ok(a)], "una de otro lado": [ok(a), ok(b), ok(sin_lugar)],
                 "repetida": [ok(a), ok(a), ok(b)], "mal sin comentario": [ok(a), {"item_id": b["id"], "estado": "no"}]}
        for nombre, respuestas in casos.items():
            with self.subTest(caso=nombre), self.assertRaises(ValueError):
                self.visitar(lugar, respuestas=respuestas)
        self.visitar(lugar, respuestas=[ok(a), ok(b)])

    def test_un_reintento_no_la_guarda_dos_veces_aunque_la_plantilla_haya_cambiado(self):
        lugar = self.lugar()
        a, = self.con_tareas(lugar, "A")
        primera = self.visitar(lugar, respuestas=[{"item_id": a["id"], "estado": "ok"}], offline_id="mismo")
        self.con_tareas(lugar, "Otra cosa")
        segunda = self.visitar(lugar, respuestas=[{"item_id": a["id"], "estado": "ok"}], offline_id="mismo")
        self.assertEqual((segunda["id"], segunda["duplicada"]), (primera["id"], True))
        self.assertEqual(len(checklist.corridas("t", HOY, HOY)), 1)

    def test_lo_que_se_contesto_antes_de_editar_la_plantilla_entra_igual(self):
        """Quedó en la cola del celular sin señal y se manda después de que alguien cambió las tareas."""
        lugar = self.lugar()
        a, = self.con_tareas(lugar, "Pregunta vieja")
        self.con_tareas(lugar, "Pregunta nueva")
        self.visitar(lugar, respuestas=[{"item_id": a["id"], "estado": "ok"}])
        guardada = checklist.corridas("t", HOY, HOY)[0]
        self.assertEqual([r["tarea"] for r in guardada["respuestas"]], ["Pregunta vieja"])

    def test_queda_quien_cuando_donde_y_la_foto(self):
        lugar = self.lugar("Bomba")
        self.visitar(lugar, usuario="ana", tomada_en=f"{HOY}T07:45:00", fotos=2)
        corrida = checklist.corridas("t", HOY, HOY)[0]
        visita = corrida["visita"]
        self.assertEqual((corrida["momento"], corrida["usuario"], visita["lugar"], visita["tomada_en"]),
                         ("lugar", "ana", "Bomba", f"{HOY}T07:45:00"))
        self.assertEqual(len(visita["fotos"]), 2)
        ruta, _nombre = checklist.ruta_de_foto_visita(visita["fotos"][0])
        with open(ruta, "rb") as f:
            self.assertEqual(f.read(), FOTO[0])
        self.assertIsNone(checklist.ruta_de_foto_visita(999))

    def test_una_hora_ilegible_del_celular_se_reemplaza_por_la_del_servidor(self):
        lugar = self.lugar()
        self.visitar(lugar, tomada_en="ayer a la tarde")
        tomada = checklist.corridas("t", HOY, HOY)[0]["visita"]["tomada_en"]
        self.assertEqual(datetime.datetime.fromisoformat(tomada).date().isoformat(), HOY)


class TestCuentas(Base):
    def cargar_diario(self, fecha=HOY):
        items = checklist.items_para("t", "diario")["items"]
        self.n += 1
        checklist.guardar_corrida("t", "diario", None, "pepe", fecha,
                                  [{"item_id": i["id"], "estado": "ok"} for i in items], f"c{self.n}")

    def test_las_visitas_no_cambian_el_cumplimiento_ni_la_adherencia(self):
        lugar = self.lugar()
        a, = self.con_tareas(lugar, "A")
        self.cargar_diario()
        antes = checklist.estadisticas("t", HOY, HOY)
        self.visitar(lugar, estado="no", comentario="mal", respuestas=[{"item_id": a["id"], "estado": "no",
                                                                        "comentario": "rota"}])
        despues = checklist.estadisticas("t", HOY, HOY)
        for clave in ("resumen", "adherencia", "por_sector", "por_usuario", "ranking", "por_dia"):
            with self.subTest(clave=clave):
                self.assertEqual(despues[clave], antes[clave])
        self.assertEqual(checklist.hechas_hoy("t", HOY), [{"momento": "diario", "sesion": None}])
        self.assertEqual([v["corridas"] for v in checklist.versiones("t")][0], 1)

    def test_un_problema_en_un_lugar_queda_como_falla_hasta_que_otra_visita_lo_ve_bien(self):
        lugar = self.lugar("Bomba")
        self.visitar(lugar, estado="no", comentario="pierde aceite", fecha=AYER)
        falla, = checklist.estadisticas("t", AYER, HOY)["fallas"]
        self.assertEqual((falla["tarea"], falla["sector"], falla["comentario"], falla["abierta"]),
                         ("Revisión de Bomba", "Lugares", "pierde aceite", True))
        self.assertEqual(len(falla["fotos_visita"]), 1)
        self.assertEqual([f["tarea"] for f in checklist.novedades("t")["abiertas"]], ["Revisión de Bomba"])
        self.visitar(lugar, fecha=HOY)
        falla, = checklist.estadisticas("t", AYER, HOY)["fallas"]
        self.assertEqual((falla["abierta"], falla["resuelta_el"]), (False, HOY))

    def test_una_tarea_mal_en_una_visita_abre_la_falla_de_esa_tarea(self):
        lugar = self.lugar()
        a, = self.con_tareas(lugar, "Nivel de vacío")
        self.visitar(lugar, respuestas=[{"item_id": a["id"], "estado": "no", "comentario": "bajo"}])
        falla, = checklist.estadisticas("t", HOY, HOY)["fallas"]
        self.assertEqual((falla["tarea"], falla["comentario"]), ("Nivel de vacío", "bajo"))
        self.assertEqual(len(falla["fotos_visita"]), 1)

    def test_el_recorrido_marca_con_problema_tambien_por_una_tarea_mal(self):
        """La misma visita no puede figurar «con problema» en el panel y bien en el celular."""
        lugar = self.lugar()
        a, = self.con_tareas(lugar, "Nivel de vacío")
        self.visitar(lugar, estado="ok", respuestas=[{"item_id": a["id"], "estado": "no", "comentario": "bajo"}])
        self.assertEqual(checklist.lugares_hoy("t", HOY)[0]["estado"], "no")
        self.assertEqual(checklist.ultima_visita(lugar["id"])["estado"], "no")

    def test_el_panel_lista_las_visitas_y_lo_que_falta_visitar_hoy(self):
        bomba, usher, vieja = self.lugar("Bomba"), self.lugar("Usher"), self.lugar("Vieja")
        checklist.actualizar_lugar("t", vieja["id"], activo=False)
        self.visitar(usher, fecha=AYER)
        self.visitar(bomba, usuario="ana", tomada_en=f"{HOY}T09:00:00")
        d = checklist.estadisticas("t", AYER, HOY)
        self.assertEqual([(v["lugar"], v["fecha"], v["usuario"], v["estado"]) for v in d["visitas"]],
                         [("Bomba", HOY, "ana", "ok"), ("Usher", AYER, "pepe", "ok")])
        self.assertEqual(d["sin_visitar_hoy"], ["Usher"])
        self.assertEqual(d["lugares_activos"], 2)
        hoy = checklist.lugares_hoy("t", HOY)
        self.assertEqual([(x["nombre"], x["visitado"], x["hora"]) for x in hoy],
                         [("Bomba", True, "09:00"), ("Usher", False, None)])
        ultima = {x["nombre"]: x["ultima_visita"] for x in checklist.lugares("t")}
        self.assertEqual((ultima["Usher"]["fecha"], ultima["Usher"]["usuario"]), (AYER, "pepe"))
        self.assertIsNone(ultima["Vieja"])


class TestCodigoQR(unittest.TestCase):
    def test_el_qr_es_un_dibujo_con_fondo_blanco(self):
        svg = checklist.qr_svg("https://ejemplo.invalid/checklist/p/abc")
        self.assertTrue(svg.startswith("<svg "))
        self.assertIn("viewBox", svg)
        self.assertIn("#fff", svg)                 # sin fondo, en la pantalla oscura no se podría escanear


if __name__ == "__main__":
    unittest.main()
