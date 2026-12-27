"""Análisis Reproductivo › «Eficacia de inseminación»: lo que dibuja la pestaña, con su JavaScript REAL y las cuentas de `inseminacion.py`."""
import datetime
import json
import os
import re
import unittest

import inseminacion
from tests.test_inseminacion import analizar, rebano_simulado
from tests.test_podal_pantalla import MALO
from tests.test_repro_resultados import NODE, RAIZ, Pagina


def guion():
    with open(os.path.join(RAIZ, "templates", "_inseminacion.html"), encoding="utf-8") as f:
        return re.search(r"<script>(.*)</script>", f.read(), re.S).group(1)


def datos():
    return json.loads(json.dumps(analizar(rebano_simulado())))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Pantalla(Pagina):
    def ver(self, d, dim="inseminador", pasos=""):
        return self.correr(guion() + f"""
            globalThis.menosDias = (f, n) => new Date(Date.parse(f) - n * 864e5).toISOString().slice(0, 10);
            const cfgs = []; globalThis.dibujar = (id, r, cfg) => {{ cfgs.push(cfg.data); return {{ destroy() {{}} }}; }};
            inseminacion.pintar({json.dumps(d)}, {json.dumps(dim)}); {pasos}
            console.log(JSON.stringify({{ cuerpo: els['ins-cuerpo'].innerHTML, cuadro: (els['in-cuadro'] || {{}}).innerHTML || '',
              detalle: (els['in-detalle'] || {{}}).innerHTML || '', info: els['ins-info'].textContent, cfgs }}));""")

    def test_con_vacas_mas_dificiles_no_dice_que_es_peor(self):
        r = self.ver(datos())
        self.assertIn("Ninguno se aparta de lo esperado", r["cuadro"])
        self.assertNotIn('data-nivel="mal"', r["cuadro"])
        self.assertIn("Qué vacas le tocaron", r["cuadro"])

    def test_nombra_al_que_se_aparta_y_no_a_lo_que_falta_cargar(self):
        d = datos()
        f = d["dimensiones"]["inseminador"]
        f[0].update(senal="peor", nombre=MALO)
        f[1].update(senal="peor", clave=inseminacion.SIN_DATO)
        c = self.ver(d)["cuadro"]
        resumen = c[c.index("Peor que lo esperado: "):c.index("</p>")]
        self.assertNotIn("Sin cargar", resumen)
        self.assertNotIn(MALO, c)

    def test_pocos_servicios_no_se_juzga_ni_se_dibuja(self):
        d = datos()
        for f in d["dimensiones"]["inseminador"]:
            f.update(senal="pocos")
        d["dimensiones"]["inseminador"][0]["resueltos"] = 4
        r = self.ver(d)
        self.assertIn("todavía no se puede decir", r["cuadro"])
        self.assertEqual(len(r["cfgs"][0]["datasets"][0]["data"]), len(d["dimensiones"]["inseminador"]) - 1)

    def test_los_meses_sin_chequear_no_se_dibujan(self):
        d = datos()
        base = d["dimensiones"]["mes"][0]
        d.update(hasta="2026-12-26")
        d["dimensiones"]["mes"] = [dict(base, clave=m, nombre=m) for m in ("2026-09", "2026-10", "2026-11", "2026-12")]
        r = self.ver(d, "mes")
        self.assertEqual([v is None for v in r["cfgs"][0]["datasets"][0]["data"]], [False, True, True, True])   # 26/12 menos 60 días es el 27/10
        self.assertEqual(r["cuadro"].count("faltan chequeos</small>"), 3)

    def test_las_vaquillonas_no_figuran_como_dias_en_leche_sin_cargar(self):
        d = datos()
        d["dimensiones"]["deo"][0].update(clave=inseminacion.SIN_DATO)
        c = self.ver(d, "deo")["cuadro"]
        self.assertIn("Vaquillonas o sin parto cargado", c)
        self.assertNotIn("Sin cargar", c)

    def test_sin_servicios_lo_dice_y_no_dibuja(self):
        r = self.ver(json.loads(json.dumps(analizar([]))))
        self.assertIn("No hay inseminaciones", r["cuerpo"])
        self.assertEqual(r["cfgs"], [])

    def test_el_detalle_usa_las_fechas_de_lo_que_se_ve(self):
        r = self.ver(dict(datos(), consulta="desde=A&hasta=B"), pasos="""document.getElementById('in-desde').value = '1999-01-01';
            responder = async () => ({ valor: 'Ana', servicios: 3, desgloses: {} }); await inseminacion.elegir('Ana'); els['ins-info'].textContent = pedidos.at(-1);""")
        self.assertIn("detalle?desde=A&hasta=B&dim=inseminador&valor=Ana", r["info"])
        self.assertIn("Ana, con cada tipo de vaca", r["detalle"])

    def test_al_cambiar_de_tambo_se_vacia_y_lo_que_llega_tarde_no_entra(self):
        r = self.ver(datos(), pasos=f"""document.getElementById('in-rebano').dataset = {{}}; let soltar; responder = url => url.includes('rebanos') ? Promise.resolve({{}}) : new Promise(si => {{ soltar = si; }});
            const p = inseminacion.cargar(); await pausa(); await pausa();
            inseminacion.olvidar(); soltar({json.dumps(datos())}); await p;""")
        self.assertEqual((r["cuerpo"], r["info"]), ("", ""))


if __name__ == "__main__":
    unittest.main()
