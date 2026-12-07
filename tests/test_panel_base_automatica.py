"""Actualización AUTOMÁTICA de la base (pestaña «Base de datos»): al llegar un backup nuevo a la carpeta de un tambo, el
panel lo restaura solo.

Nada toca SQL Server, ni procesos, ni el panel_despliegue.json real: todo es de mentira (reusa las piezas de
tests/test_panel_base_datos.py).

    C:/Python314/python.exe -m unittest tests.test_panel_base_automatica -v
"""
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import panel_despliegue as pd  # noqa: E402
import restaurar_backup as rb  # noqa: E402
from tests import test_panel_base_datos as base_datos  # noqa: E402

GB = 1024 ** 3
BACKUP = datetime.datetime(2026, 12, 5, 3, 10)      # un sábado


class TestAjustes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.ruta = os.path.join(self.dir.name, "aj.json")

    def test_apagada_por_defecto_y_no_se_comparte_entre_cargas(self):
        a = pd.cargar_ajustes(self.ruta)
        self.assertEqual(a["bases_automaticas"], {})
        a["bases_automaticas"]["x"] = True
        self.assertEqual(pd.cargar_ajustes(self.ruta)["bases_automaticas"], {})
        self.assertEqual(pd.AJUSTES_DEFECTO["bases_automaticas"], {})

    def test_ida_y_vuelta_y_basura(self):
        a = pd.cargar_ajustes(self.ruta)
        a["bases_automaticas"] = {"ponderosa": True}
        pd.guardar_ajustes(a, self.ruta)
        self.assertEqual(pd.cargar_ajustes(self.ruta)["bases_automaticas"], {"ponderosa": True})
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({"bases_automaticas": "si"}, f)
        self.assertEqual(pd.cargar_ajustes(self.ruta)["bases_automaticas"], {})


class _Sola(base_datos._ConDespliegue):
    def setUp(self):
        super().setUp()
        self.libre, self.tamano, self.medidas = 100 * GB, 10 * GB, []
        self.ultimo, self.consultadas = None, []        # el último ordeño de la base que está puesta

    def _ultimo(self, base, ejecutar):
        self.consultadas.append(base)
        if isinstance(self.ultimo, Exception):
            raise self.ultimo
        return self.ultimo

    def _medir(self, base, ejecutar):
        self.medidas.append(base)
        if isinstance(self.libre, Exception):
            raise self.libre
        return self.libre, self.tamano

    def _resumen_con_firma(self, estado, firma):
        r = {"estado": estado, "backupdate": BACKUP, "nombre": "b.zip", "restaurado": None, "saltados": [],
             "firma": None if estado == "sin_backup" else firma, "tipo": "zip", "n_bak": 3, "bytes_bak": 2 * GB}
        return lambda *a, **k: r

    def sola(self, estado="nuevo", firma="F1", esperada="F1", anteriores=None, **kw):
        return self.d.actualizar_base_con_motivo(
            "ponderosa", "DDM", ejecutar=self._ejecutar, resumen=self._resumen_con_firma(estado, firma),
            restaurar=self._restaurar, anteriores=anteriores or (lambda b, e: []), medir=self._medir, ultimo=self._ultimo,
            **{"automatico": True, "firma_esperada": esperada, **kw})

    def archivo_log(self):
        ruta = os.path.join(self.d.carpeta_logs, "base_automatica.log")
        if not os.path.isfile(ruta):
            return ""
        with open(ruta, encoding="utf-8") as f:
            return f.read()


class TestActualizarSola(_Sola):
    def test_no_pregunta_nada_y_para_restaura_e_inicia(self):
        self.assertEqual(self.sola(), (True, "restaurado"))
        self.assertEqual(self.orden, ["parar", "restaurar", "iniciar"])
        self.assertEqual(self.preguntas, [])
        self.assertEqual(self.medidas, ["DDM"])

    def test_sin_lugar_en_disco_no_toca_nada(self):
        self.libre = 5 * GB                 # pide unos (2·2 GB + 10 GB) · 1,15 = 16 GB
        self.assertEqual(self.sola(anteriores=lambda b, e: ["DDM_ANT_1", "DDM_ANT_2"]), (False, "sin_espacio"))
        self.assertEqual(self.orden, [])
        self.assertIn("lugar", self.log_texto())
        self.assertIn("DDM_ANT_2", self.log_texto())

    def test_si_no_puede_medir_el_disco_no_toca_nada(self):
        self.libre = rb.RestauracionError("sin permiso para mirar")
        self.assertEqual(self.sola(), (False, "sin_medida"))
        self.assertEqual(self.orden, [])
        self.assertIn("sin permiso", self.log_texto())

    def test_si_la_base_puesta_tiene_ordenos_posteriores_a_la_copia_no_toca_nada(self):
        self.ultimo = BACKUP + datetime.timedelta(minutes=1)
        self.assertEqual(self.sola(), (False, "base_mas_nueva"))
        self.assertEqual((self.orden, self.medidas, self.consultadas), ([], [], ["DDM"]))
        self.assertIn("sáb 05/12 03:11", self.log_texto())          # hasta cuándo llega la que está puesta
        self.assertIn("Actualizar base", self.log_texto())          # y cómo ponerla igual
        self.assertIn("posteriores", self.archivo_log())

    def test_si_la_copia_llega_mas_lejos_o_no_hay_ordenos_restaura(self):
        for ultimo in (BACKUP - datetime.timedelta(days=1), BACKUP, None):
            self.ultimo, self.orden = ultimo, []
            self.assertEqual(self.sola(), (True, "restaurado"), ultimo)

    def test_si_no_puede_comprobar_la_base_puesta_no_toca_nada(self):
        self.ultimo = rb.RestauracionError("la base no responde")
        self.assertEqual(self.sola(), (False, "sin_comprobar"))
        self.assertEqual(self.orden, [])
        self.assertIn("la base no responde", self.log_texto())

    def test_a_mano_no_hay_freno(self):
        self.ultimo = BACKUP + datetime.timedelta(days=3)
        self.assertEqual(self.sola(automatico=False, firma_esperada=None), (True, "restaurado"))
        self.assertEqual((self.orden, self.consultadas), (["parar", "restaurar", "iniciar"], []))

    def test_si_la_carpeta_cambio_desde_que_se_decidio_no_toca_nada(self):
        self.assertEqual(self.sola(firma="F2", esperada="F1"), (False, "carpeta_cambio"))
        self.assertEqual((self.orden, self.medidas), ([], []))

    def test_sin_backup_o_al_dia_no_toca_nada(self):
        self.assertEqual(self.sola("sin_backup"), (False, "sin_backup"))
        self.assertEqual(self.sola("al_dia"), (True, "al_dia"))
        self.assertEqual(self.orden, [])

    def test_restore_que_falla(self):
        self.falla = rb.RestauracionError("falla simulada")
        self.assertEqual(self.sola(), (False, "fallo"))
        self.assertEqual(self.orden, ["parar", "restaurar", "iniciar"])

    def test_si_no_puede_parar_lactia(self):
        self.parar_ok = False
        self.assertEqual(self.sola(), (False, "no_paro"))
        self.assertEqual(self.orden, ["parar"])

    def test_restaurada_pero_lactia_no_vuelve(self):
        self.d.iniciar_lactia = lambda: (self.orden.append("iniciar"), False)[1]
        self.assertEqual(self.sola(), (False, "restaurado_sin_lactia"))

    def test_una_carpeta_que_ya_no_sirve_se_vuelve_a_mirar_sin_excepcion(self):
        self.d.aj["carpetas_bases"] = {}
        self.assertEqual(self.sola(), (False, "carpeta_cambio"))
        self.assertIn("carpeta", self.log_texto())
        self.assertEqual(self.orden, [])

    def test_si_no_puede_leer_la_carpeta_a_ultimo_momento_no_toca_nada_y_se_vuelve_a_mirar(self):
        def rota(*a, **k):
            raise OSError("Drive no responde")
        resultado = self.d.actualizar_base_con_motivo(
            "ponderosa", "DDM", resumen=rota, restaurar=self._restaurar, ejecutar=self._ejecutar, automatico=True,
            firma_esperada="F1", medir=self._medir)
        self.assertEqual(resultado, (False, "carpeta_cambio"))
        self.assertEqual(self.orden, [])
        self.assertIn("Drive no responde", self.archivo_log())

    def test_si_otra_ventana_del_panel_esta_restaurando_no_toca_nada(self):
        otra = pd.Despliegue(dict(self.d.aj), entorno=mock.Mock(), log=lambda t: None, carpeta=self.dir.name)
        with otra._turno_de_restauracion() as suyo:
            self.assertTrue(suyo)
            self.assertEqual(self.sola(), (False, "otra_en_curso"))
            self.assertFalse(self.actualizar())                 # a mano tampoco
        self.assertEqual((self.orden, self.preguntas), ([], []))
        self.assertIn("otra ventana", self.log_texto())
        self.assertEqual(self.sola(), (True, "restaurado"))     # cuando la otra termina, sí

    def test_a_mano_sigue_pidiendo_confirmacion_y_no_mide_nada(self):
        self.permitir = False
        self.assertEqual(self.sola(automatico=False, firma_esperada=None), (False, "cancelado"))
        self.assertEqual(len(self.preguntas), 1)
        self.assertEqual((self.medidas, self.orden), ([], []))


class TestArchivoDeLog(_Sola):
    def test_todo_queda_en_un_archivo_con_fecha_y_hora_y_tambien_en_pantalla(self):
        self.sola()
        texto = self.archivo_log()
        self.assertIn("Actualización automática", texto)
        self.assertRegex(texto, r"^\d\d/\d\d/\d{4} \d\d:\d\d:\d\d ")
        self.assertIn("Actualización automática", self.log_texto())
        self.assertEqual(self.d.log, self.log.append)               # el log vuelve a ser el de siempre

    def test_un_error_inesperado_deja_el_detalle_en_el_archivo(self):
        self.falla = RuntimeError("algo raro")
        with self.assertRaises(RuntimeError):
            self.sola()
        self.assertIn("algo raro", self.archivo_log())
        self.assertIn("Traceback", self.archivo_log())
        self.assertEqual(self.orden, ["parar", "restaurar", "iniciar"])

    def test_lo_hecho_a_mano_no_va_a_ese_archivo(self):
        self.actualizar()
        self.assertEqual(self.archivo_log(), "")

    def test_el_archivo_no_crece_sin_fin(self):
        os.makedirs(self.d.carpeta_logs, exist_ok=True)
        ruta = os.path.join(self.d.carpeta_logs, "base_automatica.log")
        with open(ruta, "w", encoding="utf-8") as f:
            f.write("x" * (pd.LOG_AUTOMATICO_MAX + 1))
        self.d.anotar_automatico("línea nueva")
        self.assertTrue(os.path.isfile(ruta + ".anterior"))
        self.assertLess(os.path.getsize(ruta), 1000)

    def test_un_archivo_que_no_se_puede_escribir_no_frena_nada(self):
        os.makedirs(os.path.join(self.d.carpeta_logs, "base_automatica.log"))   # una carpeta con ese nombre
        self.assertEqual(self.sola(), (True, "restaurado"))


class _DespliegueFalso:
    def __init__(self):
        self.aj = {"carpetas_bases": {"ponderosa": "C:/no-importa"}, "bases_automaticas": {"ponderosa": True}}
        self.info, self.miradas, self.anotado = None, 0, []

    def info_base(self, tambo_id):
        self.miradas += 1
        if isinstance(self.info, Exception):
            raise self.info
        return dict(self.info)

    def anotar_automatico(self, texto):
        self.anotado.append(texto)


class TestVigia(unittest.TestCase):
    """Solo decide CUÁNDO restaurar: con un reloj y una carpeta de mentira."""

    def setUp(self):
        self.reloj, self.marca = 1_800_000_000.0, ("nada",)
        self.d = _DespliegueFalso()
        self.v = pd.VigiaDeBases(self.d, ahora=lambda: self.reloj, huella=lambda carpeta: self.marca)
        self.al_dia()

    def al_dia(self):
        self.d.info = {"estado": "al_dia", "backupdate": BACKUP, "nombre": "b.zip", "saltados": [], "firma": "F0",
                       "tipo": "zip"}

    def llega(self, firma="F1", tipo="zip"):
        self.d.info = {"estado": "nuevo", "backupdate": BACKUP, "nombre": "b.zip", "saltados": [], "firma": firma,
                       "tipo": tipo}
        self.marca = (firma,)

    def pasan(self, segundos):
        self.reloj += segundos

    def accion(self):
        return self.v.revisar("ponderosa")["accion"]

    def listo(self, firma="F1"):
        self.llega(firma)
        self.accion()
        self.pasan(pd.ESTABLE_MIN_S)
        self.assertEqual(self.accion(), "restaurar")

    def test_apagada_ni_mira(self):
        self.d.aj["bases_automaticas"] = {}
        self.assertEqual(self.accion(), "nada")
        self.assertEqual(self.d.miradas, 0)

    def test_solo_el_true_la_enciende(self):
        self.d.aj["bases_automaticas"] = {"ponderosa": "si"}
        self.assertFalse(self.v.activo("ponderosa"))

    def test_sin_cambios_en_la_carpeta_no_vuelve_a_abrir_los_backups(self):
        for _ in range(5):
            self.assertEqual(self.accion(), "nada")
            self.pasan(3600)
        self.assertEqual(self.d.miradas, 1)

    def test_un_backup_nuevo_espera_a_quedar_estable(self):
        self.llega()
        self.assertEqual(self.accion(), "esperar")
        self.pasan(pd.ESTABLE_MIN_S - 1)
        self.assertEqual(self.accion(), "esperar")
        self.assertEqual(self.d.miradas, 1)                     # mientras espera tampoco abre nada
        self.pasan(1)
        self.assertEqual(self.v.revisar("ponderosa"), {"accion": "restaurar", "motivo": "nuevo", "firma": "F1"})
        self.assertEqual(len([t for t in self.d.anotado if "llegó un backup" in t]), 1)

    def test_si_el_archivo_cambia_mientras_espera_vuelve_a_contar(self):
        self.llega("F1")
        self.accion()
        self.pasan(200)
        self.llega("F2")
        self.assertEqual(self.accion(), "esperar")
        self.pasan(100)
        self.assertEqual(self.accion(), "esperar")
        self.pasan(pd.ESTABLE_MIN_S - 100)
        self.assertEqual(self.v.revisar("ponderosa")["firma"], "F2")

    def test_las_partes_sueltas_esperan_mas(self):
        self.llega(tipo="bak")
        self.accion()
        self.pasan(pd.ESTABLE_MIN_S + 1)
        self.assertEqual(self.accion(), "esperar")
        self.pasan(pd.ESTABLE_PARTES_S - pd.ESTABLE_MIN_S)
        self.assertEqual(self.accion(), "restaurar")

    def test_un_archivo_bajandose_se_mira_en_cada_vuelta(self):
        self.d.info["saltados"] = ["nuevo.zip: todavía bajando"]
        self.accion()
        self.pasan(pd.INTERVALO_VIGIA_S)
        self.accion()
        self.assertEqual(self.d.miradas, 2)

    def test_si_no_se_llego_a_restaurar_la_vuelta_siguiente_decide_de_nuevo(self):
        self.listo()
        self.pasan(60)
        self.assertEqual(self.accion(), "restaurar")

    def test_despues_de_restaurar_queda_al_dia(self):
        self.listo()
        self.v.registrar_resultado("ponderosa", "F1", "restaurado")
        self.al_dia()
        self.pasan(60)
        self.assertEqual(self.accion(), "nada")
        self.assertIn("al día", self.v.texto("ponderosa"))

    def test_un_backup_que_fallo_no_se_reintenta_solo_pero_uno_nuevo_si(self):
        for motivo in ("fallo", "no_paro"):
            self.v.olvidar("ponderosa")
            self.listo("F1")
            self.v.registrar_resultado("ponderosa", "F1", motivo)
            self.pasan(7200)
            self.assertEqual(self.accion(), "nada", motivo)
            self.assertIn("FALLÓ", self.v.texto("ponderosa"))
            self.llega("F2")
            self.assertEqual(self.accion(), "esperar", motivo)

    def test_la_misma_copia_fallida_sigue_sin_reintentarse_aunque_cambie_otra_cosa_en_la_carpeta(self):
        self.listo("F1")
        self.v.registrar_resultado("ponderosa", "F1", "fallo")
        self.marca = ("F1", "otro")
        self.pasan(60)
        self.assertEqual(self.accion(), "nada")
        self.assertEqual(self.d.miradas, 3)

    def test_sin_espacio_vuelve_a_probar_mas_tarde_sin_esperar_de_nuevo(self):
        self.listo()
        self.v.registrar_resultado("ponderosa", "F1", "sin_espacio")
        self.pasan(pd.REINTENTO_ESPACIO_S - 1)
        self.assertEqual(self.accion(), "nada")
        self.pasan(1)
        self.assertEqual(self.accion(), "restaurar")

    def test_una_copia_que_quedo_atras_de_la_base_no_se_reintenta_y_la_siguiente_si(self):
        self.listo("F1")
        self.v.registrar_resultado("ponderosa", "F1", "base_mas_nueva")
        self.pasan(7200)
        self.assertEqual(self.accion(), "nada")
        self.marca = ("F1", "otro")                             # cambió otra cosa: se vuelve a mirar, no a restaurar
        self.assertEqual(self.accion(), "nada")
        self.assertIn("ordeños posteriores", self.v.texto("ponderosa"))
        self.assertNotIn("FALLÓ", self.v.texto("ponderosa"))
        self.llega("F2")
        self.assertEqual(self.accion(), "esperar")

    def test_si_no_pudo_comprobar_la_base_vuelve_a_probar_mas_tarde(self):
        self.listo()
        self.v.registrar_resultado("ponderosa", "F1", "sin_comprobar")
        self.assertIn("comprobar", self.v.texto("ponderosa"))
        self.pasan(pd.REINTENTO_ESPACIO_S - 1)
        self.assertEqual(self.accion(), "nada")
        self.pasan(1)
        self.assertEqual(self.accion(), "restaurar")

    def test_si_la_carpeta_cambio_a_ultimo_momento_vuelve_a_contar(self):
        self.listo()
        self.v.registrar_resultado("ponderosa", "F1", "carpeta_cambio")
        self.assertEqual(self.accion(), "esperar")

    def test_si_otra_ventana_estaba_restaurando_vuelve_a_mirar_sin_darlo_por_fallido(self):
        self.listo()
        self.v.registrar_resultado("ponderosa", "F1", "otra_en_curso")
        self.assertEqual(self.accion(), "esperar")

    def test_un_error_al_mirar_se_avisa_una_sola_vez_y_se_recupera(self):
        self.d.info = rb.RestauracionError("Drive caído")
        for _ in range(3):
            self.assertEqual(self.accion(), "nada")
            self.pasan(pd.REVISAR_ERROR_S)
        self.assertEqual(self.d.miradas, 3)             # se vuelve a mirar cada tanto aunque la carpeta no cambie
        self.assertEqual(len(self.d.anotado), 1)
        self.assertIn("Drive caído", self.d.anotado[0])
        self.llega()
        self.assertEqual(self.accion(), "esperar")

    def test_si_el_problema_vuelve_se_avisa_de_nuevo(self):
        self.d.info = {"estado": "carpeta_inexistente"}
        self.accion()
        self.assertIn("no existe", self.v.texto("ponderosa"))
        self.al_dia()
        self.marca = ("volvió",)
        self.pasan(1)
        self.accion()
        self.d.info = {"estado": "carpeta_inexistente"}
        self.marca = ()
        self.pasan(1)
        self.accion()
        self.assertEqual(len(self.d.anotado), 2)

    def test_el_texto_dice_la_fecha_con_el_dia(self):
        self.llega()
        self.accion()
        self.assertIn("sáb 05/12 03:10", self.v.texto("ponderosa"))


class TestPantallaAutomatica(unittest.TestCase):
    """Humo de la casilla y de la vuelta del vigía, con tkinter de verdad (sin escritorio gráfico se saltea)."""

    TAMBOS = base_datos.TestPantallaBase.TAMBOS
    setUp = base_datos.TestPantallaBase.setUp
    esperar = base_datos.TestPantallaBase.esperar

    def fila(self, tid="ponderosa"):
        return self.panel.filas_base[tid]

    def encender(self, responde=True, info=None):
        self.assertTrue(self.esperar(lambda: "sin carpeta" in self.fila()["info"].cget("text")))
        self.panel.aj["carpetas_bases"] = {"ponderosa": self.dir.name}
        if info:
            self.panel._pintar_info_base("ponderosa", info)
        with mock.patch("tkinter.messagebox.askyesno", return_value=responde) as pregunta:
            self.fila()["var_auto"].set(True)
            self.panel._cambiar_automatica("ponderosa")
        return pregunta

    def test_apagada_por_defecto(self):
        for fila in self.panel.filas_base.values():
            self.assertFalse(fila["var_auto"].get())

    def test_sin_carpeta_no_se_puede_encender(self):
        with mock.patch("tkinter.messagebox.showerror") as error:
            self.fila()["var_auto"].set(True)
            self.panel._cambiar_automatica("ponderosa")
        self.assertTrue(error.called)
        self.assertFalse(self.fila()["var_auto"].get())
        self.assertEqual(self.guardar.call_count, 0)

    def test_encender_pide_confirmacion_avisando_lo_pendiente_y_se_guarda(self):
        pregunta = self.encender(info={"estado": "nuevo", "backupdate": BACKUP, "nombre": "b.zip", "restaurado": None,
                                       "saltados": []})
        mensaje = pregunta.call_args[0][1]
        for esperado in ("DDM", "_ANT_", "Administrador", "sáb 05/12 03:10", "ordeños posteriores"):
            self.assertIn(esperado, mensaje)
        self.assertIs(self.panel.aj["bases_automaticas"]["ponderosa"], True)
        self.assertEqual(pd.AJUSTES_DEFECTO["bases_automaticas"], {})
        self.assertEqual(self.guardar.call_count, 1)

    def test_si_dice_que_no_queda_destildada_y_no_se_guarda(self):
        self.encender(responde=False)
        self.assertFalse(self.fila()["var_auto"].get())
        self.assertFalse(self.panel.aj["bases_automaticas"].get("ponderosa"))
        self.assertEqual(self.guardar.call_count, 0)

    def test_apagarla_se_guarda_sin_preguntar(self):
        self.encender()
        with mock.patch("tkinter.messagebox.askyesno") as pregunta:
            self.fila()["var_auto"].set(False)
            self.panel._cambiar_automatica("ponderosa")
        self.assertFalse(pregunta.called)
        self.assertNotIn("ponderosa", self.panel.aj["bases_automaticas"])

    def test_cambiar_la_carpeta_la_apaga(self):
        self.encender()
        with tempfile.TemporaryDirectory() as otra, mock.patch("tkinter.filedialog.askdirectory", return_value=otra):
            self.panel._elegir_carpeta_base("ponderosa")
        self.assertFalse(self.fila()["var_auto"].get())
        self.assertNotIn("ponderosa", self.panel.aj["bases_automaticas"])

    def vuelta(self, decision, solo_ver=False):
        capturado = []
        self.panel.correr = lambda titulo, fn: capturado.append((titulo, fn))
        self.panel.vigia.revisar = mock.Mock(return_value=decision)
        self.panel.var_solo_ver.set(solo_ver)
        self.panel._vigilar_bases()
        return capturado

    RESTAURAR = {"accion": "restaurar", "motivo": "nuevo", "firma": "F1"}

    def test_cuando_el_vigia_dice_restaurar_se_corre_como_una_accion_del_panel(self):
        self.encender()
        capturado = self.vuelta(self.RESTAURAR)
        self.assertTrue(self.esperar(lambda: capturado))
        titulo, fn = capturado[0]
        self.assertIn("automática", titulo)
        self.panel.d.actualizar_base_con_motivo = mock.Mock(return_value=(True, "restaurado"))
        self.panel.d.info_base = mock.Mock(return_value={"estado": "sin_carpeta"})
        self.panel.vigia.registrar_resultado = mock.Mock()
        fn()
        self.panel.d.actualizar_base_con_motivo.assert_called_with("ponderosa", "DDM", automatico=True,
                                                                  firma_esperada="F1")
        self.panel.vigia.registrar_resultado.assert_called_with("ponderosa", "F1", "restaurado")

    def test_si_revienta_queda_anotado_como_fallo(self):
        self.encender()
        capturado = self.vuelta(self.RESTAURAR)
        self.assertTrue(self.esperar(lambda: capturado))
        self.panel.d.actualizar_base_con_motivo = mock.Mock(side_effect=RuntimeError("x"))
        self.panel.d.info_base = mock.Mock(return_value={"estado": "sin_carpeta"})
        self.panel.vigia.registrar_resultado = mock.Mock()
        with self.assertRaises(RuntimeError):
            capturado[0][1]()
        self.panel.vigia.registrar_resultado.assert_called_with("ponderosa", "F1", "fallo")

    def test_con_solo_ver_tildado_no_hace_nada(self):
        self.encender()
        capturado = self.vuelta(self.RESTAURAR, solo_ver=True)
        self.assertFalse(self.esperar(lambda: capturado, vueltas=6))
        self.panel.vigia.revisar.assert_not_called()
        self.assertIn("Solo ver", self.fila()["auto"].cget("text"))

    def test_mientras_corre_otra_accion_no_mira(self):
        self.encender()
        self.panel.ocupado = True
        self.vuelta(self.RESTAURAR)
        self.panel.vigia.revisar.assert_not_called()
        self.panel.ocupado = False

    def test_lo_que_dice_el_vigia_se_ve_en_la_fila(self):
        self.encender()
        self.panel.vigia.revisar = mock.Mock(return_value={"accion": "nada", "motivo": "al_dia", "firma": None})
        self.panel.vigia.texto = mock.Mock(return_value="Automática: al día.")
        self.panel._vigilar_bases()
        self.assertTrue(self.esperar(lambda: "al día" in self.fila()["auto"].cget("text")))

    def test_actualizar_a_mano_con_exito_borra_la_marca_de_fallo(self):
        capturado = []
        self.panel.correr = lambda titulo, fn: capturado.append(fn)
        self.panel.d.info_base = mock.Mock(return_value={"estado": "sin_carpeta"})
        self.panel.vigia.olvidar = mock.Mock()
        for ok, solo_ver, veces in ((False, False, 0), (True, True, 0), (True, False, 1)):
            self.panel.d.actualizar_base = mock.Mock(return_value=ok)
            self.panel.var_solo_ver.set(solo_ver)
            self.panel._actualizar_base("ponderosa")
            capturado[-1]()
            self.assertEqual(self.panel.vigia.olvidar.call_count, veces, (ok, solo_ver))

    def test_cerrar_cancela_la_proxima_vuelta(self):
        pendiente = self.panel._id_vigia
        self.assertIsNotNone(pendiente)
        with mock.patch.object(self.panel.raiz, "destroy"), \
                mock.patch.object(self.panel.raiz, "after_cancel") as cancelar:
            self.panel.cerrar()
        self.assertIn(mock.call(pendiente), cancelar.call_args_list)


if __name__ == "__main__":
    unittest.main()
