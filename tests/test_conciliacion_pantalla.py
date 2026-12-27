"""«Alimentación › Conciliación de grupos»: el JavaScript real en Node, con las cuentas reales de `conciliacion.analizar`.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_conciliacion_pantalla -v
"""
import json
import re
import unittest

import conciliacion
from tests.test_podal_pantalla import DOM, MALO
from tests.test_repro_resultados import BASE, NODE, _js
from tests.test_salud_resumen import _funcion, _node


def estado(lotes, grupos=None, mixer=None, sin=(), error=None, uso=None):
    g = lambda o, n, c, e=True: {"oid": o, "nombre": n, "numero": o, "cabezas": c, "es_ordene": e}
    grupos = grupos or [g(1, "Rodeo 1", 400), g(2, "Rodeo 2", 300), g(6, "Rodeo 6", 0), g(9, "Rodeo 9", 60), g(20, "Secas LP", 190, False)]
    mixer = mixer if mixer is not None else [("Rodeo 1", 395, None), ("RODEO 2", 330, None), ("Enfermeria", 58, 9), ("Secas", 188, None)]
    mapeo = {"lotes": [{"lote": k, "grupos": v, "nota": "nota " + k} for k, v in lotes.items()], "grupos_sin_alimentacion": list(sin),
             "umbral_pct": 5, "umbral_cabezas": 10, "actualizado": "2026-12-10T09:00:00", "por": "Ana"}
    r = conciliacion.analizar(grupos, [{"lote": n, "cabezas": c, "indice_ordene": i, "activo": True} for n, c, i in mixer], mapeo, uso)
    r.update(tambo="a", mapeo=mapeo, proveedor={"nombre": "MixerOne", "error": error, "dias_uso": 30}, frescura={"ultimo_cambio_grupo": "2026-11-20 08:10:00"})
    return json.loads(json.dumps(r))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Conciliacion(unittest.TestCase):
    def correr(self, pasos):
        flujos, mixer, al = _js("flujos"), _js("mixer"), _js("alimentacion")
        return json.loads(_node(
            DOM + BASE + "".join(_funcion(f) for f in ("function fmt(n) {", "function escHtml(s) {", "function valorTarea(v) {", "function fmtDec(v, dec) {"))
            + """const sueltas = []; globalThis.pedirJSON = (url, op) => new Promise((si, no) => sueltas.push({ url, op, si, no }));
                 document.querySelector = () => null; let cvDatos = 1, llDatos = 1, chDatos = 1, tmDatos = 1, evDatos = 1;
                 const x = id => (els[id] || {}).innerHTML || '', t = id => (els[id] || {}).textContent || '';"""
            + mixer[mixer.index("const mxTabla = "):mixer.index("const mxAvisos")] + re.search(r"const cvAviso = .*?;\n", al, re.S).group(0)
            + al[al.index("let concEstado = null"):al.index("// --- Alimentación: eficiencia de conversión ---")]
            + "\n(async () => {" + pasos + "; process.exit(0); })();"))

    def ver(self, d, antes="", extra="null"):
        return self.correr(f"""cargarConciliacion(); sueltas[0].si({json.dumps(d)}); await pausa(); {antes};
            console.log(JSON.stringify({{ info: t('conc-info'), avisos: x('conc-avisos'), tabla: x('conc-tabla'), otros: x('conc-tabla-otros'), titulo: t('conc-otros-titulo'),
              sucio: !els['conc-acciones'].hidden, extra: {extra} }}));""")

    def fila(self, html, rodeo):
        return next(f for f in html.split("<tr>") if f"<b>{rodeo}</b>" in f)

    def test_lo_guardado(self):
        r = self.ver(estado({"Rodeo 1": [1], "Rodeo 2": [2]}))
        self.assertIn("Guardado el jue 10/12/2026 por Ana", r["info"])
        self.assertIn("Coincide", self.fila(r["tabla"], "Rodeo 1"))
        dos = self.fila(r["tabla"], "Rodeo 2")
        self.assertIn('value="RODEO 2" selected', dos)            # guardado con el nombre del mixer anterior: es el mismo lote
        self.assertIn("El mixer tiene 30 más", dos)
        self.assertIn("Falta elegir el lote de un rodeo", r["avisos"])
        self.assertIn("Rodeo 9: 60 vacas", r["avisos"])
        self.assertIn("2 lotes del mixer no tienen rodeo", r["avisos"])
        self.assertIn("Usar «Enfermeria»", self.fila(r["tabla"], "Rodeo 9"))
        self.assertNotIn("Rodeo 6", r["tabla"])                   # sin vacas no reclama nada
        self.assertIn("Rodeo 6", r["otros"])
        self.assertEqual((r["titulo"], r["sucio"]), ("Secas, recría y otros: 0 de 2 con lote", False))
        self.assertNotRegex(json.dumps(r, ensure_ascii=False), r"undefined|NaN| · |→")

    def test_elegir_guardar_y_descartar(self):
        d = estado({"Rodeo 1": [1], "RODEO 2": [2]})
        r = self.ver(d, "concElegir('9', 'Enfermeria'); concElegir('20', 'Secas')", "concElegido")
        self.assertTrue(r["sucio"])
        self.assertIn("Cada rodeo en ordeñe tiene su lote", r["avisos"])
        self.assertIn("Revisá los que no coinciden", r["avisos"])
        self.assertFalse(self.ver(d, "concElegir('9', 'Enfermeria'); concRecibir(concEstado); concPintar()")["sucio"])
        self.assertFalse(self.ver(d, "concElegir('9', 'Enfermeria'); concElegir('9', '')")["sucio"])      # volver a como estaba no es un cambio

    def test_lo_que_se_manda_lo_acepta_el_servidor(self):
        r = self.correr(f"""cargarConciliacion(); sueltas[0].si({json.dumps(estado({"Rodeo 1": [1], "RODEO 2": [2]}))}); await pausa();
            concElegir('2', 'Rodeo 1'); concElegir('9', '-'); escuchas['conc-guardar:click'](); await pausa();
            sueltas[1].si({json.dumps(estado({"Rodeo 1": [1, 2]}, sin=[9]))}); await pausa();
            console.log(JSON.stringify([sueltas[1].url, sueltas[1].op.body, x('conc-tabla'), els['conc-acciones'].hidden, [cvDatos, llDatos, chDatos, tmDatos, evDatos]]));""")
        cuerpo = json.loads(r[1])
        self.assertIn("tambo=a", r[0])
        self.assertEqual(cuerpo, {"lotes": [{"lote": "Rodeo 1", "grupos": [1, 2], "nota": "nota Rodeo 1"}], "grupos_sin_alimentacion": [9]})
        conciliacion._validar(cuerpo["lotes"], cuerpo["grupos_sin_alimentacion"])
        self.assertIn("Suma Rodeo 1 y Rodeo 2: 700 en DelPro", r[2])
        self.assertEqual(r[3:], [True, [None] * 5])               # las otras pestañas se vuelven a pedir

    def test_un_lote_sin_comida_o_que_ya_no_esta(self):
        r = self.ver(estado({"Rodeo 1": [1], "Viejo": [2]}, uso={"RODEO 2": 900}))
        self.assertIn("Sin comida en 30 días", self.fila(r["tabla"], "Rodeo 1"))
        self.assertIn("ya no está en el mixer", self.fila(r["tabla"], "Rodeo 2"))

    def test_sin_mixer_queda_lo_guardado(self):
        r = self.ver(estado({"Rodeo 1": [1], "Rodeo 2": [2]}, mixer=[], error="MixerOne no contestó"))
        self.assertIn("MixerOne no contestó", r["avisos"])
        self.assertIn('value="Rodeo 1" selected', r["tabla"])
        self.assertNotIn("ya no está en el mixer", r["tabla"])    # no se sabe: no se pudo leer

    def test_los_nombres_van_escapados(self):
        malo = [{"oid": o, "nombre": MALO, "numero": o, "cabezas": 5, "es_ordene": True} for o in (1, 2, 3)]
        for error in (None, MALO):
            r = self.ver(estado({MALO: [1, 2]}, grupos=malo, mixer=[(MALO, 5, None), (MALO + " 3", 5, 3)], error=error))
            todo = r["avisos"] + r["tabla"] + r["otros"]
            self.assertIn("&lt;img", todo)
            self.assertNotIn("<img", todo)

    def test_lo_de_un_tambo_no_se_guarda_en_otro(self):
        r = self.correr(f"""const D = {json.dumps(estado({"Rodeo 1": [1]}))};
            cargarConciliacion(); sueltas[0].si(D); await pausa(); concElegir('9', 'Enfermeria');
            tamboActual = 'b'; cargarConciliacion();
            const enCamino = [els['conc-cuerpo'].hidden, concEstado];
            cargarConciliacion(); sueltas[1].si(D); await pausa(); const tarde = concEstado;
            sueltas[2].no(new Error('sin red')); await pausa();
            console.log(JSON.stringify([enCamino, tarde, t('conc-info'), els['conc-cuerpo'].hidden]));""")
        self.assertEqual(r, [[True, None], None, "No se pudieron leer los rodeos: sin red", True])


if __name__ == "__main__":
    unittest.main()
