"""Lo que muestra cada tablet de la rotativa (05/12/2026).

El JavaScript REAL (`static/js/rotativa_dibujo.js`, el mismo dibujo de la web, y `static/js/rotativa_tablet.js`) se ejecuta
con Node sobre un DOM, un servidor y unos temporizadores de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_tablets_js -v
"""
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)

COLUMNAS = ["posicion", "rp", "grupo", "dias", "permiso", "tratamiento", "apartar", "produccion_kg", "reproductivo",
            "diagnostico", "tratamiento_det", "droga_dosis", "fin_tratamiento", "retiro_leche", "no_faenar", "scc",
            "conductividad", "ultimo_parto", "ult_tratamiento", "ult_tratamiento_fecha", "separar", "aviso_accion",
            "aviso_diag", "aviso_trat", "aviso_fin_retiro", "visita", "desliz", "patadas", "bloqueos", "recoloc",
            "real_kg", "esperada_kg", "a_baja", "a_cond", "a_sangre", "a_retirada"]


def vaca(posicion, rp, **otros):
    f = {"posicion": posicion, "rp": rp, "grupo": "Rodeo 1", "dias": 100, "permiso": "OK", "tratamiento": "No",
         "apartar": "", "produccion_kg": None, "reproductivo": "Preñada", "diagnostico": None, "tratamiento_det": None,
         "droga_dosis": None, "fin_tratamiento": None, "retiro_leche": None, "no_faenar": None, "scc": 90,
         "conductividad": 80, "ultimo_parto": "2026-08-01", "ult_tratamiento": None, "ult_tratamiento_fecha": None,
         "separar": None, "aviso_accion": None, "aviso_diag": None, "aviso_trat": None, "aviso_fin_retiro": None,
         "visita": 5000 + posicion, "desliz": 0, "patadas": 0, "bloqueos": 0, "recoloc": 0, "real_kg": None,
         "esperada_kg": 20, "a_baja": 0, "a_cond": 0, "a_sangre": 0, "a_retirada": 0}
    f.update(otros)
    return f


def respuesta(vacas, **otros):
    d = {"modo": "vivo", "simulacion": False, "momento": "2026-12-05 10:00:00", "en_vivo": True, "ordenando": True,
         "hace": "recién", "vacas": len(vacas), "columns": COLUMNAS, "rows": [[v[c] for c in COLUMNAS] for v in vacas],
         "terminadas": [], "truncated": False}
    d.update(otros)
    return {"status": 200, "cuerpo": d}


# El mundo de mentira: DOM por id, un fetch que contesta lo que se le cargó y temporizadores que se disparan a mano.
MUNDO = r"""
const els = {};
function elemento(id) {
  const e = { id, innerHTML: '', textContent: '', hidden: false, className: '', value: '', disabled: false, dataset: {},
    style: {}, oyentes: {}, querySelectorAll: () => [], appendChild() {}, scrollIntoView() {},
    addEventListener(ev, fn) { this.oyentes[ev] = fn; },
    setAttribute(n, v) { this[n] = v; }, getAttribute(n) { return this[n] ?? null; } };
  e.classList = { toggle() {}, add() {}, remove() {} };
  return e;
}
const raiz = elemento('html');
raiz['data-theme'] = 'dark';
const document = { documentElement: raiz, visibilityState: 'visible', fullscreenElement: null, oyentes: {},
  getElementById: id => els[id] || (els[id] = elemento(id)),
  addEventListener(ev, fn) { this.oyentes[ev] = fn; }, exitFullscreen: () => Promise.resolve() };
const idas = [];
const location = { search: '', pathname: '', replace: u => idas.push(u), assign: u => idas.push(u), reload: () => idas.push('recargar') };
const almacen = {};
const localStorage = { getItem: k => k in almacen ? almacen[k] : null, setItem: (k, v) => { almacen[k] = String(v); } };
const window = { addEventListener() {}, location };
const pedidos = [], colaRespuestas = [];
async function fetch(url) {
  pedidos.push(url);
  const r = colaRespuestas.shift();
  if (!r || r.corte) throw new TypeError('Failed to fetch');
  return { status: r.status, ok: r.status >= 200 && r.status < 300, json: async () => r.cuerpo };
}
const temporizadores = [];
const setTimeout = (fn, ms) => { temporizadores.push({ fn, ms }); return temporizadores.length; };
const clearTimeout = id => { if (id) temporizadores[id - 1] = null; };
const pendientes = () => temporizadores.filter(t => t).map(t => t.ms);
const disparar = async () => { const i = temporizadores.findIndex(t => t); if (i < 0) return; const t = temporizadores[i];
  temporizadores[i] = null; t.fn(); await asentar(); };
const asentar = async () => { for (let i = 0; i < 20; i++) await null; };
const html = id => (els[id] || { innerHTML: '' }).innerHTML;
const texto = id => (els[id] || { textContent: '' }).textContent;
"""


class Pantalla(unittest.TestCase):
    def correr(self, pantalla, respuestas, despues="", simulacion=False, guardado=None):
        """Carga la tablet `pantalla`, le contesta `respuestas` en orden y devuelve lo que imprime `despues`."""
        codigo = [MUNDO]
        for clave, valor in (guardado or {}).items():
            codigo.append(f"almacen[{json.dumps(clave)}] = {json.dumps(valor)};")
        codigo.append(f"colaRespuestas.push(...{json.dumps(respuestas)});")
        config = {"pantalla": pantalla, "tambo": "ponderosa", "simulacion": simulacion, "puestos": 80, "salir": True}
        codigo.append(f"window.CONFIG_TABLET = {json.dumps(config)};")
        for nombre in ("rotativa_dibujo.js", "rotativa_tablet.js"):
            with open(os.path.join(RAIZ, "static", "js", nombre), encoding="utf-8") as f:
                codigo.append(f.read())
        codigo.append("(async () => {\nawait asentar();\n" + despues + "\n})();")
        # Por la entrada estándar y no con -e: las dos pantallas enteras no entran en una línea de comandos de Windows.
        r = subprocess.run([NODE, "-"], input="\n".join(codigo), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Palco(Pantalla):
    VACAS = [vaca(5, 3456), vaca(6, 3457, permiso="NO ordeñar"), vaca(7, 3458, aviso_accion="Tratar")]

    def test_dibuja_la_rueda_sin_franja_de_foco_y_la_leyenda(self):
        r = self.correr("palco", [respuesta(self.VACAS)], despues=
                        "console.log(JSON.stringify({ rueda: html('rueda'), leyenda: html('rot-leyenda'), pedidos }));")
        self.assertIn("<svg", r["rueda"])
        for rp in ("3456", "3457", "3458"):
            self.assertIn(f">{rp}</text>", r["rueda"])
        self.assertNotIn('class="foco"', r["rueda"])
        self.assertIn("80 puestos<", r["rueda"])
        self.assertNotIn("foco ", r["rueda"])
        self.assertIn("ordeñando", r["leyenda"])
        self.assertEqual(len(r["pedidos"]), 1)
        self.assertIn("/api/ordeno?", r["pedidos"][0])
        self.assertIn("modo=vivo", r["pedidos"][0])
        self.assertIn("tambo=ponderosa", r["pedidos"][0])

    def test_la_simulacion_la_pide_como_tal(self):
        r = self.correr("palco", [respuesta(self.VACAS, simulacion=True)], simulacion=True,
                        despues="console.log(JSON.stringify({ pedidos, estado: texto('estado') }));")
        self.assertIn("modo=simulacion", r["pedidos"][0])
        self.assertIn("Simulación", r["estado"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Revision(Pantalla):
    def lista(self, vacas):
        r = self.correr("revision", [respuesta(vacas)], despues="console.log(JSON.stringify({ lista: html('lista'), resumen: texto('resumen') }));")
        puestos = [int(p) for p in re.findall(r'<div class="puesto-card[^"]*" data-p="(\d+)"', r["lista"])]
        return puestos, r

    def test_solo_las_que_hay_que_mirar_y_primero_lo_mas_urgente(self):
        vacas = [vaca(1, 1001),                                                   # sin novedad: no va
                 vaca(2, 1002, aviso_accion="Liberar"),
                 vaca(3, 1003, a_sangre=1),
                 vaca(4, 1004, apartar="Apartar"),
                 vaca(5, 1005, aviso_accion="Revisar"),
                 vaca(6, 1006, tratamiento="Sí", tratamiento_det="Mastitis"),
                 vaca(7, 1007, aviso_accion="Tratar", aviso_trat="Antibiótico"),
                 vaca(8, 1008, permiso="NO ordeñar"),
                 vaca(9, 1009, conductividad=130),
                 vaca(10, 1010, real_kg=5, esperada_kg=20)]                       # en curso: no es baja todavía
        puestos, r = self.lista(vacas)
        self.assertEqual(puestos, [8, 7, 5, 6, 4, 3, 9, 2])
        self.assertIn("8 vacas para revisar", r["resumen"])
        self.assertIn("Sangre en leche", r["lista"])
        self.assertIn("Mastitis", r["lista"])
        self.assertIn("Antibiótico", r["lista"])
        self.assertNotIn("Clic: histórico", r["lista"])

    def test_sin_nada_para_mirar_lo_dice(self):
        puestos, r = self.lista([vaca(1, 1001), vaca(2, 1002)])
        self.assertEqual(puestos, [])
        self.assertIn("Ninguna vaca de la rueda", r["lista"])

    def test_lo_que_viene_de_delpro_va_escapado(self):
        _, r = self.lista([vaca(1, 1001, tratamiento="Sí", tratamiento_det='<img src=x onerror="a()">',
                                droga_dosis="<b>x</b>", diagnostico="<i>y</i>", reproductivo="<u>z</u>",
                                grupo="<s>w</s>", aviso_accion="Tratar", aviso_diag="<p>q</p>")])
        for crudo in ("<img", "<b>x", "<i>y", "<u>z", "<s>w", "<p>q"):
            self.assertNotIn(crudo, r["lista"])
        self.assertIn("&lt;img", r["lista"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Puesto(Pantalla):
    VACAS = [vaca(5, 3456, tratamiento="Sí", tratamiento_det="Mastitis"), vaca(7, 3458)]

    def test_muestra_el_puesto_elegido_y_lo_recuerda(self):
        r = self.correr("puesto", [respuesta(self.VACAS), respuesta(self.VACAS)], guardado={"lactia-tablet-puesto": "5"},
                        despues="""
  const antes = html('detalle'), numero = texto('numero');
  els['mas'].oyentes.click(); els['mas'].oyentes.click();
  await asentar();
  console.log(JSON.stringify({ antes, numero, despues: html('detalle'), ahora: texto('numero'), guardado: almacen['lactia-tablet-puesto'] }));
""")
        self.assertEqual(r["numero"], "5")
        self.assertIn("RP 3.456", r["antes"])
        self.assertIn("Mastitis", r["antes"])
        self.assertEqual((r["ahora"], r["guardado"]), ("7", "7"))
        self.assertIn("RP 3.458", r["despues"])

    def test_un_puesto_vacio_lo_dice(self):
        r = self.correr("puesto", [respuesta(self.VACAS)], guardado={"lactia-tablet-puesto": "6"},
                        despues="console.log(JSON.stringify({ detalle: html('detalle') }));")
        self.assertIn("Puesto 6: vacío", r["detalle"])

    def test_empieza_en_el_1_y_da_la_vuelta(self):
        r = self.correr("puesto", [respuesta(self.VACAS)], guardado={"lactia-tablet-puesto": "basura"}, despues="""
  const inicial = texto('numero');
  els['menos'].oyentes.click();
  const atras = texto('numero');
  els['mas'].oyentes.click();
  console.log(JSON.stringify({ inicial, atras, adelante: texto('numero'), grilla: html('grilla') }));
""")
        self.assertEqual((r["inicial"], r["atras"], r["adelante"]), ("1", "80", "1"))
        self.assertEqual(len(re.findall(r'<button[^>]*data-puesto="\d+"', r["grilla"])), 80)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class Estado(Pantalla):
    def estado(self, respuestas, despues=""):
        return self.correr("palco", respuestas, despues=despues + """
  console.log(JSON.stringify({ estado: texto('estado'), espera: pendientes(), idas, rueda: html('rueda') }));""")

    def test_ordenando_pregunta_seguido(self):
        r = self.estado([respuesta([vaca(1, 1)])])
        self.assertIn("Girando ahora", r["estado"])
        self.assertEqual(r["espera"], [8000])

    def test_sin_ordeno_lo_dice_y_pregunta_menos(self):
        r = self.estado([respuesta([vaca(1, 1)], ordenando=False, hace="hace 3 h", momento="2026-12-05 07:10:00")])
        self.assertIn("No hay ordeño en curso", r["estado"])
        self.assertIn("hace 3 h", r["estado"])
        self.assertEqual(r["espera"], [60000])

    def test_con_datos_atrasados_dice_de_cuando_son_y_vuelve_pronto(self):
        r = self.estado([respuesta([vaca(1, 1)], ordenando=False, vencido=True, leido="2026-12-05T06:00:00")])
        self.assertIn("06:00", r["estado"])
        self.assertEqual(r["espera"], [8000])

    def test_mientras_el_servidor_calcula_vuelve_a_preguntar(self):
        r = self.estado([{"status": 202, "cuerpo": {"calentando": True, "mensaje": "Cargando ordeño en vivo…"}}])
        self.assertIn("Cargando ordeño en vivo…", r["estado"])
        self.assertEqual(r["espera"], [3000])

    def test_sin_conexion_deja_lo_que_se_veia_y_dice_de_cuando_es(self):
        r = self.estado([respuesta([vaca(5, 3456)]), {"corte": True}], despues="await disparar();")
        self.assertIn("Sin conexión", r["estado"])
        self.assertRegex(r["estado"], r"datos de las \d\d:\d\d")
        self.assertIn(">3456</text>", r["rueda"])
        self.assertEqual(r["espera"], [10000])

    def test_con_la_sesion_vencida_manda_a_entrar_de_nuevo(self):
        r = self.estado([{"status": 401, "cuerpo": {"error": "No autenticado"}}])
        self.assertEqual(r["idas"], ["/login?siguiente=%2Frotativa%2Fpalco"])
        self.assertEqual(r["espera"], [])

    def test_si_le_cambiaron_el_nivel_recarga(self):
        r = self.estado([{"status": 403, "cuerpo": {"error": "No"}}])
        self.assertEqual(r["idas"], ["recargar"])

    def test_no_pide_dos_veces_a_la_vez_y_vuelve_al_mirar_la_pantalla(self):
        r = self.correr("palco", [respuesta([vaca(1, 1)]), respuesta([vaca(1, 1)])], despues="""
  const antes = pedidos.length;
  document.oyentes.visibilitychange(); document.oyentes.visibilitychange();
  await asentar();
  console.log(JSON.stringify({ antes, despues: pedidos.length, espera: pendientes() }));
""")
        self.assertEqual((r["antes"], r["despues"]), (1, 2))
        self.assertEqual(r["espera"], [8000])

    def test_con_la_pantalla_apagada_no_consulta_la_base(self):
        r = self.correr("palco", [respuesta([vaca(1, 1)]), respuesta([vaca(1, 1)])], despues="""
  document.visibilityState = 'hidden';
  await disparar();
  const apagada = [pedidos.length, pendientes()];
  document.visibilityState = 'visible';
  document.oyentes.visibilitychange();
  await asentar();
  console.log(JSON.stringify({ apagada, prendida: [pedidos.length, pendientes()] }));
""")
        self.assertEqual(r["apagada"], [1, []])
        self.assertEqual(r["prendida"], [2, [8000]])


if __name__ == "__main__":
    unittest.main()
