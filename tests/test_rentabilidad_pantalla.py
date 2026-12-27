"""«Análisis de Rentabilidad»: el JavaScript real de las dos plantillas en Node, con las cuentas reales del servidor.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rentabilidad_pantalla -v
"""
import json
import os
import re
import unittest

import costos_recria as cr
import costos_tambo as ct
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MES = {"vacas_ordeno": 100, "vacas_total": 120, "litros_vaca_dia": 25, "dias": 30, "precio_litro": 500, "alim_mixer_litro": 200, "sueldos": 6_000_000}
RECRIA = {"terneras_anio": 60, "dias_guachera": 60, "edad_recria2": 6, "edad_servicio": 15, "gestacion_dias": 280, "mort_guachera_pct": 10,
          "prenez_pct": 80, "calostro": 9000, "pastura_mes_r1": 10000}


def _plantilla(nombre):
    with open(os.path.join(RAIZ, "templates", nombre), encoding="utf-8") as f:
        return f.read()


def mes(guardado=True, copiado_de=None, **cambios):
    d = ct.limpiar({**MES, **cambios})
    return {"datos": d, "guardado": guardado, "copiado_de": copiado_de, "calculo": ct.calcular(d),
            "grupos": [{"clave": c, "titulo": t, "campos": f} for c, t, f in ct.GRUPOS]}


def recria(guardado=True, **cambios):
    d = cr.limpiar({**RECRIA, **cambios})
    return {"datos": d, "guardado": guardado, "calculo": cr.calcular(d), "etapas_sanidad": list(cr.ETAPAS_SANIDAD),
            "grupos": [{"titulo": t, "campos": f} for _c, t, f in cr.GRUPOS], "grupos_etapa": [{"titulo": t, "campos": f} for _c, t, f in cr.GRUPOS_ETAPA],
            "etiquetas": {k: {"rotulo": r, "unidad": u} for k, (r, u) in cr.ETIQUETAS.items()}}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Pantalla(unittest.TestCase):
    def correr(self, pasos, hoy=None):
        flujos = _js("flujos")
        guion = "".join(re.search(r"<script>\n(.*?)</script>", _plantilla(n), re.S).group(1) for n in ("_rentabilidad.html", "_recria.html"))
        reloj = f"const Real = Date; globalThis.Date = class extends Real {{ constructor(...a) {{ super(...(a.length ? a : ['{hoy}'])); }} }};" if hoy else ""
        previo = reloj + """const doc = {}; document.addEventListener = (t, f) => { (doc[t] ||= []).push(f); }; globalThis.confirm = () => true;
            const llamadas = [], sueltas = []; let contestar = null;
            globalThis.pedirJSON = (url, op) => { llamadas.push([url, op ? JSON.parse(op.body) : null]);
              return contestar ? Promise.resolve().then(() => contestar(url, op)) : new Promise((si, no) => sueltas.push({ si, no })); };
            const cfgs = {}; globalThis.dibujar = (id, r, c) => { cfgs[id] = c; return { destroy() {} }; };
            const x = id => (els[id] || {}).innerHTML || '', t = id => (els[id] || {}).textContent || '';
            const escribir = form => doc.input.forEach(f => f({ target: { closest: s => s === form ? {} : null } }));
            const tab = n => doc.click.forEach(f => f({ target: { closest: s => s.startsWith('#rent-tabs') ? { dataset: { tab: n } } : null } }));"""
        return json.loads(_node(DOM + BASE.replace("globalThis.hoyISO = () => '2026-12-24'; globalThis.menosDias = () => '2025-12-24';", "")
                                + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {"))
                                + flujos[flujos.index("function etiquetaDia("):flujos.index("function linea(")] + _js("entregas")
                                + previo + guion + "\n(async () => {" + pasos + "})();"))

    def abrir(self, r):
        return self.correr(f"""contestar = async () => ({json.dumps(r)}); els['rt-mes'].value = '2026-11'; rentabilidad.abrir(); await pausa();
            console.log(JSON.stringify({{ estado: t('rt-estado'), form: x('rt-form'), sale: x('rt-resultado'), eq: x('rt-equilibrio') }}));""")

    def test_dice_cuanto_queda_y_que_falta_cargar(self):
        r = self.abrir(mes())
        self.assertIn("$280,00 por litro", r["sale"])            # 200 de comida + 6.000.000 / 75.000 litros
        self.assertIn("Quedan", r["sale"])
        self.assertIn("Sin cargar: sanidad y reproducción", r["sale"])
        self.assertIn("noviembre de 2026 tiene 30", r["form"])
        self.assertIn("ya está en lo del mixer", r["form"])
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN| · |▲|▼")

    def test_la_perdida_se_dice_con_palabras(self):
        r = self.abrir(mes(precio_litro=250))
        self.assertIn("Se pierden", r["sale"])
        self.assertIn("de pérdida en el mes", r["sale"])
        self.assertIn("−$30,00", r["eq"])

    def test_lo_que_llega_del_servidor_va_escapado(self):
        d = mes(bienes=[{"nombre": MALO, "valor": 1, "anios": 1, "residual_pct": 0}])
        d["calculo"]["rubros"][0]["nombre"] = d["grupos"][0]["titulo"] = MALO
        r = self.abrir(d)
        self.assertNotIn("<img", (r["form"] + r["sale"]).lower())

    def test_nunca_guarda_lo_de_un_tambo_en_otro(self):
        r = self.correr(f"""els['rt-mes'].value = '2026-11'; rentabilidad.abrir(); sueltas[0].si({json.dumps(mes())}); await pausa();
            tamboActual = 'b'; rentabilidad.abrir(); escuchas['rt-guardar:click'](); await pausa();
            const enCamino = [llamadas.length, els['rt-guardar'].disabled, x('rt-form'), x('rt-resultado')];
            sueltas[1].no(new Error('sin red')); await pausa(); escuchas['rt-guardar:click'](); await pausa();
            console.log(JSON.stringify([enCamino, llamadas.length, t('rt-estado')]));""")
        self.assertEqual(r, [[2, True, "", ""], 2, "No se pudo leer el mes: sin red"])

    def test_se_guarda_en_el_mes_que_esta_abierto(self):
        r = self.correr(f"""els['rt-mes'].value = '2026-11'; contestar = async () => ({json.dumps(mes())}); rentabilidad.abrir(); await pausa();
            els['rt-mes'].value = '2026-10'; escuchas['rt-guardar:click'](); await pausa();
            console.log(JSON.stringify([llamadas.at(-1)[1].mes, t('rt-estado')]));""")
        self.assertEqual(r, ["2026-11", "Guardado: noviembre de 2026."])

    def test_volver_a_la_pantalla_no_borra_lo_que_se_cargaba(self):
        r = self.correr(f"""els['rt-mes'].value = '2026-11'; contestar = async () => ({json.dumps(mes())}); rentabilidad.abrir(); await pausa();
            escribir('#rt-form'); rentabilidad.abrir(); await pausa(); const igual = llamadas.length;
            confirm = () => false; els['rt-mes'].value = '2026-10'; escuchas['rt-mes:change'](); await pausa(); const quedo = els['rt-mes'].value;
            tamboActual = 'b'; rentabilidad.abrir(); await pausa();
            console.log(JSON.stringify([igual, quedo, t('rt-estado')])); process.exit(0);""")
        self.assertEqual(r[:2], [1, "2026-11"])
        self.assertIn("se descartaron", r[2])

    def test_lo_traido_no_cae_en_otro_tambo(self):
        r = self.correr(f"""els['rt-mes'].value = '2026-11'; rentabilidad.abrir(); sueltas[0].si({json.dumps(mes())}); await pausa();
            escuchas['rt-mixer:click'](); tamboActual = 'b'; rentabilidad.abrir(); sueltas[2].si({json.dumps(mes(precio_litro=600))}); await pausa();
            sueltas[1].si({{ avisos: [], precio_litro: 999 }}); await pausa();
            console.log(JSON.stringify([llamadas.length, x('rt-form').includes('999'), x('rt-resultado').includes('$600,00')]));""")
        self.assertEqual(r, [3, False, True])

    def test_arranca_en_el_mes_anterior_aunque_hoy_sea_31(self):
        for hoy, esperado in (("2026-12-31T23:30:00", "2026-11"), ("2026-03-31T10:00:00", "2026-02"), ("2027-01-15T10:00:00", "2026-12")):
            with self.subTest(hoy=hoy):
                self.assertEqual(self.correr("rentabilidad.abrir(); console.log(JSON.stringify(els['rt-mes'].value));", hoy), esperado)

    def test_los_doce_meses_se_piden_de_nuevo_al_cambiar_de_tambo(self):
        filas = [ct.resumen_mes("2026-10", ct.limpiar({**MES, "precio_litro": 0})), ct.resumen_mes("2026-11", ct.limpiar(MES))]
        r = self.correr(f"""const m = {json.dumps({"filas": filas, "anual": ct.anual(filas)})}, uno = {json.dumps(mes())};
            contestar = async u => u.includes('/meses') ? (u.includes('tambo=b') ? {{ filas: [], anual: {{}} }} : m) : uno;
            els['rt-mes'].value = '2026-11'; rentabilidad.abrir(); await pausa(); tab('meses'); await pausa();
            const a = [t('rt-meses-info'), els['rt-meses-cuerpo'].hidden, x('rt-meses-tabla'), cfgs['chart-rt-meses'].data.datasets.map(d => d.data)];
            tamboActual = 'b'; rentabilidad.abrir(); await pausa();
            console.log(JSON.stringify([a, els['rt-meses-cuerpo'].hidden, t('rt-meses-info')]));""")
        self.assertIn("de octubre de 2026 a noviembre de 2026. 1 sin litros o sin precio", r[0][0])
        self.assertEqual(r[0][3], [[None, 500], [None, 280]])
        self.assertIn("Incompleto", r[0][2])
        self.assertEqual((r[0][1], r[1]), (False, True))
        self.assertIn("Todavía no hay meses", r[2])

    def recria_(self, r, mas=""):
        return self.correr(f"""contestar = async () => ({json.dumps(r)}); recria.abrir(); await pausa(); {mas}
            console.log(JSON.stringify({{ estado: t('rc-estado'), form: x('rc-form'), sale: x('rc-resultado'), matriz: x('rc-matriz'), tabla: x('rc-meses-tabla'),
              puntos: (cfgs['chart-rc-meses']?.data.labels || []).length, meses: els['rc-meses'].hidden }}));""")

    def test_la_recria_no_opina_de_lo_que_no_se_cargo(self):
        r = self.recria_(recria())
        self.assertIn("De cada 100 terneras, 72 llegan a parir", r["sale"])
        self.assertIn("Cargá las vacas y la reposición", r["sale"])
        self.assertIn("Cargá el precio de una preñada", r["sale"])
        self.assertIn("Sin cargar: sanidad", r["sale"])
        self.assertIn("Por vaquillona parida", r["matriz"])
        self.assertEqual((r["puntos"], r["meses"]), (25, False))
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN| · ")
        self.assertIn("comprarla cuesta", self.recria_(recria(precio_compra_prenada=1000))["sale"])
        self.assertTrue(self.recria_(recria(prenez_pct=0))["meses"])

    def test_la_recria_tampoco_se_cruza_de_tambo_ni_pisa_lo_cargado(self):
        r = self.correr(f"""recria.abrir(); sueltas[0].si({json.dumps(recria())}); await pausa();
            escuchas['rc-delpro:click'](); sueltas[1].si({{ sugerencias: {{ terneras_anio: {{ valor: 99 }}, mort_recria_pct: {{ valor: 3 }} }}, avisos: [] }}); await pausa();
            const enviado = llamadas[2][1].datos; sueltas[2].si({json.dumps(recria())}); await pausa(); const dicho = t('rc-estado');
            escuchas['rc-delpro:click'](); tamboActual = 'b'; recria.abrir(); escuchas['rc-guardar:click'](); await pausa();
            console.log(JSON.stringify([enviado.terneras_anio, enviado.mort_recria_pct, enviado.origen, dicho, llamadas.length, x('rc-form')]));""")
        self.assertEqual(r[:3], [60, 3, {"mort_recria_pct": "delpro"}])
        self.assertIn("Quedó lo que ya estaba cargado: terneras hembras que entran por año (DelPro dice 99,0)", r[3])
        self.assertEqual(r[4:], [5, ""])

    def test_la_grilla_no_le_gana_a_hidden(self):
        self.assertNotRegex(_plantilla("_rentabilidad.html"), r"\.rt-grid\s*\{[^}]*(display|template)")

    def test_cada_campo_del_servidor_tiene_su_rotulo(self):
        rotulos = set(re.findall(r"(\w+): \['", _plantilla("_rentabilidad.html")))
        self.assertEqual({c for _k, _t, campos in ct.GRUPOS for c in campos} - rotulos, set())


if __name__ == "__main__":
    unittest.main()
