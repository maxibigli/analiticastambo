"""Análisis Reproductivo › «Reporte semanal»: lo que dibuja la pestaña, con su JavaScript REAL y las cuentas de `reporte_repro.py`."""
import json
import os
import re
import unittest

import reporte_repro as rr
from tests.test_podal_pantalla import MALO
from tests.test_reporte_repro import C_REPRO, C_RETIRO, C_SALUD, P, dia, lectura
from tests.test_repro_resultados import NODE, RAIZ, Pagina


def guion():
    with open(os.path.join(RAIZ, "templates", "_reporte_repro.html"), encoding="utf-8") as f:
        return re.search(r"<script>(.*)</script>", f.read(), re.S).group(1)


def datos(repro=(), salud=(), retiro=(), nombre="El tambo"):
    r = rr.armar(lectura(C_REPRO, repro), lectura(C_SALUD, salud), None if retiro is None else lectura(C_RETIRO, retiro), P)
    return json.loads(json.dumps({"reporte": r, "texto": rr.texto(r, nombre)}, default=str))


CFG = {"activo": False, "dias": [0], "hora": "07:00", "periodo_dias": 10, "ultimo": None, "proximo": None, "canales": [], "tambo": "El tambo"}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Pantalla(Pagina):
    def ver(self, d, pasos="", salida="{ cuerpo: els['rr-cuerpo'].innerHTML, info: els['rr-info'].textContent }"):
        return self.correr("globalThis.enlaceRP = () => null;" + guion() + f"reporteRepro.pintar({json.dumps(d)}); {pasos} console.log(JSON.stringify({salida}));")

    def test_cada_evento_contra_el_periodo_anterior(self):
        filas = [("inseminacion", 11, dia(2), "Servicio N°1", "Toro A", "Ana"), ("inseminacion", 12, dia(3), "Servicio N°2", "Toro A", "Ana"),
                 ("inseminacion", 13, dia(9), "Servicio N°1", "Toro B", "Ana"), ("diagnostico", 21, dia(2), "Positivo", None, None),
                 ("diagnostico", 22, dia(2), "Negativo", None, None), ("diagnostico", 23, dia(9), "Positivo", None, None)]
        r = self.ver(datos(filas))
        self.assertIn("<td>Inseminaciones<small>1 de primer servicio</small></td><td>2</td><td>1</td><td>1 más</td>", r["cuerpo"])
        self.assertIn("<td>50%</td><td>100%</td><td>50 puntos menos</td>", r["cuerpo"])
        self.assertIn("<b>Diagnóstico negativo</b><span>22</span>", r["cuerpo"])
        self.assertIn("Del jue 10/12/2026 al mié 16/12/2026", r["info"])

    def test_lo_que_no_entra_en_la_lista_de_toros_se_dice(self):
        r = self.ver(datos([("inseminacion", n, dia(2), "Servicio N°1", f"Toro {n}", "Ana") for n in range(8)]))
        self.assertIn("<td>Los demás</td><td>3</td>", r["cuerpo"])

    def test_sin_nada_cargado_y_sin_poder_leer_el_retiro(self):
        c = self.ver(datos(retiro=None))["cuerpo"]
        self.assertIn("Sin inseminaciones en el período", c)
        self.assertIn("No se pudo leer.", c)
        self.assertNotRegex(c.split('<div class="rr-msg">')[0], "undefined|NaN|null| · ")

    def test_todo_lo_que_llega_va_escapado(self):
        d = datos([("inseminacion", MALO, dia(2), "Servicio N°1", MALO, MALO), ("aborto", MALO, dia(2), None, None, None)],
                  [(MALO, dia(2), MALO, MALO, None), (MALO, dia(3), MALO, MALO, None)], [(MALO, dia(-3), MALO)], MALO)
        d["reporte"]["avisos"] = [MALO]
        self.assertNotIn("<img", self.ver(d)["cuerpo"].lower())
        cfg = dict(CFG, tambo=MALO, canales=[MALO], hora=MALO, ultimo={"slot": MALO, "estado": MALO, "detalle": MALO})
        r = self.ver(d, f"globalThis.pedirJSON = async () => ({json.dumps(cfg)}); await reporteRepro.abrirEnvio();", "els['rr-envio-cuerpo'].innerHTML")
        self.assertNotIn("<img", r.lower())

    def test_el_envio_avisa_si_no_hay_canal_y_no_cambia_el_periodo_guardado(self):
        r = self.ver(datos(), f"globalThis.pedirJSON = async () => ({json.dumps(CFG)}); await reporteRepro.abrirEnvio();", "els['rr-envio-cuerpo'].innerHTML")
        self.assertIn("No hay ningún canal tildado", r)
        self.assertIn('<option value="10" selected>', r)

    def test_mandar_pregunta_antes_y_manda_lo_que_se_ve(self):
        pasos = """const pedidos = [], dichos = []; let si = false; const b = {};
            globalThis.confirm = t => { dichos.push(t); return si; };
            globalThis.pedirJSON = async (url, o) => { pedidos.push([url, o.body]); return { canales: ['correo'] }; };
            tamboActual = 'otro'; reporteRepro.pintar(DATOS); await reporteRepro.mandar(b); const sin = pedidos.length; si = true; await reporteRepro.mandar(b);"""
        d = datos()
        r = self.ver(d, pasos.replace("DATOS", json.dumps(d)), "{ sin, pedidos, dichos }")
        self.assertEqual(r["sin"], 0)
        self.assertEqual(r["pedidos"], [["/api/reporte-repro/enviar?tambo=otro", '{"dias":7}']])
        self.assertIn("El tambo", r["dichos"][0])

    def test_al_cambiar_de_tambo_se_vacia_y_lo_que_llega_tarde_no_entra(self):
        d = datos()
        r = self.ver(d, f"""let soltar; globalThis.pedirJSON = () => new Promise(r => {{ soltar = r; }});
            document.getElementById('rr-dias').value = '7'; const p = reporteRepro.cargar(); const antes = els['rr-cuerpo'].innerHTML;
            reporteRepro.olvidar(); soltar({json.dumps(d)}); await p;""", "[antes, els['rr-cuerpo'].innerHTML, els['rr-info'].textContent]")
        self.assertEqual(r, ["", "", ""])


if __name__ == "__main__":
    unittest.main()
