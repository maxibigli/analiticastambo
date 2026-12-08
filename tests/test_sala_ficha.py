# -*- coding: utf-8 -*-
"""La ficha de la vaca abierta desde la sala convencional: la misma ventana de la rotativa, con lo de este ordeño arriba.

Pedido del martes 08/12/2026: «datos de la vaca del mismo tipo cuando haces click».

    C:/Python314/python.exe -X utf8 -m unittest tests.test_sala_ficha -v
"""
import json
import subprocess
import unittest

from tests.test_rotativa_tablets_js import MUNDO, historico
from tests.test_sala_dibujo import NODE, grilla, leer, vaca

# Lo que pone cada página y usan las partes compartidas.
PAGINA = r"""
const fmt = n => typeof n === 'number' ? n.toLocaleString('es-AR', {maximumFractionDigits: 1}) : (n ?? '');
const escHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const tamboActual = 'lamartina_local';
const css = v => v;
const hoyISO = () => '2026-12-08';
const menosDias = f => f;
let ordenoData = null;
async function pedirJSON(url) { pedidos.push(url); return CUERPO; }
const toqueRp = (rp, donde) => ({ id: '', closest: sel => sel.split(',').map(s => s.trim()).some(s => s.startsWith('#' + donde + ' '))
  ? { dataset: { rp: String(rp) } } : null });
"""

ENLACE = ("hvEnlazar('#sala-grafica [data-p], #sala-lateral [data-p], #sala-lateral [data-rp]',"
          " { datos: () => salaData, ahora: (p, f, idx) => ahoraSala(p, f, idx, null) });")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaFichaEnLaSala(unittest.TestCase):
    VACAS = [vaca(1, 111, tratamiento="Sí", tratamiento_det="Mastitis", aviso_accion="Tratar", aviso_trat="Antibiótico"),
             vaca(3, 0, sin_id=1, kg=11.2, grupo=None, grupo_nombre=None, dias=None, reproductivo="-")]

    def tocar(self, objetivo, antes=""):
        codigo = [MUNDO, PAGINA, f"const CUERPO = {json.dumps(historico()['cuerpo'])};",
                  leer("static", "js", "rotativa_dibujo.js"), leer("static", "js", "unidades_dibujo.js"),
                  leer("static", "js", "sala_dibujo.js"),
                  leer("static", "js", "historial_vaca.js"), f"let salaData = {json.dumps(grilla(self.VACAS))};", ENLACE,
                  "(async () => {\n" + antes + f"\nawait tocar({objetivo});\n"
                  "console.log(JSON.stringify({ abierta: !els['hv-fondo'].hidden, titulo: texto('hv-titulo'), sub: texto('hv-sub'),"
                  " ahora: html('hv-ahora'), cuerpo: html('hv-cuerpo'), pedidos }));\n})();"]
        r = subprocess.run([NODE, "-"], input="\n".join(codigo), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_tocar_un_puesto_abre_la_ficha_con_lo_de_este_ordeno_arriba(self):
        r = self.tocar("toque(1, 'sala-grafica')")
        self.assertTrue(r["abierta"])
        self.assertEqual(r["titulo"], "Vaca RP 111 · puesto 1")
        self.assertIn("Rodeo 3", r["sub"])
        self.assertNotIn("Grupo", r["sub"])
        for texto in ('class="puesto-card', "RP 111", "Mastitis", "Antibiótico"):
            self.assertIn(texto, r["ahora"], texto)
        self.assertEqual(r["pedidos"], ["/api/animal/historico?rp=111&tambo=lamartina_local"])
        self.assertIn("Toro Alfa", r["cuerpo"])
        self.assertNotIn('class="aviso-trat', r["cuerpo"])          # el aviso ya está en la tarjeta: no se repite

    def test_el_numero_de_la_vaca_va_sin_punto_de_miles(self):
        # Se veía «Vaca RP 1994» en el título y «RP 1.994» en la tarjeta de abajo.
        self.VACAS = [vaca(1, 1994)]
        r = self.tocar("toque(1, 'sala-grafica')")
        self.assertIn("RP 1994", r["ahora"])
        self.assertNotIn("1.994", r["ahora"])

    def test_una_vaca_de_la_lista_que_ya_se_fue_se_abre_por_su_numero(self):
        r = self.tocar("toqueRp(999, 'sala-lateral')")
        self.assertEqual(r["titulo"], "Vaca RP 999")
        self.assertEqual(r["sub"], "")
        self.assertEqual(r["ahora"], "")
        self.assertEqual(r["pedidos"], ["/api/animal/historico?rp=999&tambo=lamartina_local"])

    def test_lo_de_la_vaca_anterior_no_queda_pegado(self):
        r = self.tocar("toqueRp(999, 'sala-lateral')",
                       antes="await tocar(toque(1, 'sala-grafica'));\nawait tocar(toqueEn('hv-cerrar'));")
        self.assertEqual(r["ahora"], "")
        self.assertEqual(r["titulo"], "Vaca RP 999")

    def test_sin_identificar_muestra_lo_que_midio_el_equipo_y_no_pide_historial(self):
        r = self.tocar("toque(3, 'sala-grafica')")
        self.assertEqual(r["titulo"], "Puesto 3 · sin identificar")
        self.assertEqual(r["sub"], "")
        self.assertIn("11,2 kg", r["ahora"])
        self.assertIn("no fue identificada", r["cuerpo"])
        self.assertEqual(r["pedidos"], [])

    def test_el_hueco_para_lo_de_este_ordeno_esta_en_la_ventana_compartida(self):
        ventana = leer("templates", "_historial_vaca.html")
        self.assertLess(ventana.index('id="hv-ahora"'), ventana.index('id="hv-cuerpo"'))


if __name__ == "__main__":
    unittest.main()
