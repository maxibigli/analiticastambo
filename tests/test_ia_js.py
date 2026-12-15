"""Lo que escribe la tarjeta de ⚙ Configuración › 🧠 IA.

El JavaScript REAL de `templates/_ia_config.html` se ejecuta con Node sobre un DOM, un servidor y unos temporizadores de mentira.
Lo que «contesta el servidor» no está escrito a mano: sale de las rutas reales (`/api/ia/config`, `/api/ia/clave`,
`/api/ia/renguera`) con la configuración y los eventos en una carpeta temporal. `escHtml` y `fechaCortaIot` son las de index.html.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_js -v
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from unittest import mock

import app
import ia_analiticas
import ia_eventos
import tambos_registro

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node")
                                     if os.path.exists(n)), None)
TAMBO, OTRO = "lamartina_local", "san_jose"
NOMBRES = {TAMBO: "Tambo Uno", OTRO: "Tambo Dos"}
DIAS_SEMANA = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def del_index(patron: str) -> str:
    """Un trozo de index.html, tal cual (las funciones que la tarjeta toma del script principal)."""
    with open(os.path.join(RAIZ, "templates", "index.html"), encoding="utf-8") as f:
        return re.search(patron, f.read(), re.S).group(0)


FECHA_CORTA = del_index(r"const _DIAS_SEM = .*?;\nfunction fechaCortaIot\(t\) \{.*?\n\}")
ESC_HTML = del_index(r"function escHtml\(s\) \{.*?\n\}")
with open(os.path.join(RAIZ, "static", "js", "enlace_ficha.js"), encoding="utf-8") as _f:
    ENLACE_FICHA = _f.read()                                    # el verdadero: también es lo que decide qué es una vaca

# El mundo de mentira: elementos por id, un servidor que contesta lo que se le cargó (y que puede retener un pedido hasta que el
# escenario lo suelte), y los avisos del navegador (confirm, portapapeles, temporizadores) anotados.
MUNDO = r"""
const datos = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const els = {};
// Un elemento de mentira. Lo que se le pone en `textContent` queda en `innerHTML` como lo serializaría un navegador: con &, < y >
// escapados, porque nunca lo toma como etiquetas.
const elemento = id => {
  let contenido = '';
  const escapado = v => String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  return { id, hidden: false, disabled: false, value: '', dataset: {}, oyentes: {},
    get innerHTML() { return contenido; }, set innerHTML(v) { contenido = String(v); },
    get textContent() { return contenido; }, set textContent(v) { contenido = escapado(v); },
    addEventListener(ev, fn) { this.oyentes[ev] = fn; } };
};
const document = { getElementById: id => els[id] || (els[id] = elemento(id)) };
const window = {};
let tamboActual = datos.tambo;
const tambosInfo = datos.nombres ? Object.fromEntries(Object.entries(datos.nombres).map(([k, v]) => [k, { nombre: v }])) : {};
const location = { origin: 'https://lactia.ejemplo' };
%(ESC_HTML)s
%(FECHA_CORTA)s
%(ENLACE_FICHA)s
const confirmaciones = []; let respuestaConfirm = true;
const confirm = msg => { confirmaciones.push(msg); return respuestaConfirm; };
const copiado = []; let fallaCopiar = false;
const navigator = { clipboard: { writeText: async t => { if (fallaCopiar) throw new Error('sin permiso'); copiado.push(t); } } };
const intervalos = [];
const setInterval = fn => intervalos.push(fn);

const pedidos = [];                 // lo que se pidió: { metodo, ruta, url, cuerpo }
const servidor = {                  // 'GET /api/ia/config' -> lo que contesta (una función puede tirar un Error)
  'GET /api/ia/config': () => datos.config,
  'POST /api/ia/config': () => datos.guardado,
  'POST /api/ia/clave': () => datos.clave,
  'GET /api/ia/renguera': () => datos.renguera,
};
const colgados = [];                // pedidos retenidos: el escenario los suelta con `.soltar()`
const retener = new Set();
const pedirJSON = (url, opts) => {
  const metodo = (opts && opts.method) || 'GET';
  const ruta = url.split('?')[0];
  const pedido = { metodo, ruta, url, cuerpo: opts && opts.body ? JSON.parse(opts.body) : null, cabeceras: opts && opts.headers || null };
  pedidos.push(pedido);
  const clave = `${metodo} ${ruta}`;
  const contestar = () => {
    const f = servidor[clave];
    if (!f) throw new Error(`el servidor de mentira no conoce ${clave}`);
    const r = f(pedido);
    return typeof r === 'object' && r !== null ? JSON.parse(JSON.stringify(r)) : r;
  };
  if (retener.has(clave)) {
    return new Promise((ok, mal) => colgados.push({ pedido, soltar() { try { ok(contestar()); } catch (e) { mal(e); } } }));
  }
  return new Promise((ok, mal) => { try { ok(contestar()); } catch (e) { mal(e); } });
};

const respirar = () => new Promise(listo => setImmediate(listo));
const texto = id => document.getElementById(id).innerHTML;
// Una «foto» del HTML de todos los elementos, para revisarlo después con un lector de HTML de verdad.
const fotos = [];
const foto = () => fotos.push(Object.fromEntries(Object.entries(els).map(([k, e]) => [k, e.innerHTML])));
const cargar = async () => { window.cargarIaConfig(); await respirar(); };
const en = (ruta, metodo = 'GET') => pedidos.filter(p => p.ruta === ruta && p.metodo === metodo);
const cuerpo = () => els['iaan-cuerpo'].oyentes;
// Un botón de la tarjeta (el evento sube hasta el cuerpo, que busca el [data-accion] más cercano).
const tocar = (accion, extra = {}) => {
  const el = { dataset: { accion }, textContent: '', ...extra };
  cuerpo().click({ target: { closest: s => s === '[data-accion]' ? el : null } });
  return el;
};
// Una casilla tildada o un campo escrito (cada uno manda `input` y `change`, como el navegador).
const tildar = (a, checked) => {
  const objetivo = { dataset: { campo: 'habilitada', a }, checked };
  cuerpo().input({ target: objetivo }); cuerpo().change({ target: objetivo });
};
const escribir = (a, p, value) => {
  const objetivo = { dataset: { campo: 'parametro', a, p }, value };
  cuerpo().input({ target: objetivo }); cuerpo().change({ target: objetivo });
};
""" % {"ESC_HTML": ESC_HTML, "FECHA_CORTA": FECHA_CORTA, "ENLACE_FICHA": ENLACE_FICHA}


def guion() -> str:
    with open(os.path.join(RAIZ, "templates", "_ia_config.html"), encoding="utf-8") as f:
        return re.search(r"<script>(.*)</script>", f.read(), re.S).group(1)


def hace(**kw) -> datetime.datetime:
    return datetime.datetime.now().replace(microsecond=0) - datetime.timedelta(**kw)


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        en = lambda nombre: os.path.join(carpeta.name, nombre)
        for parche in (mock.patch.object(ia_analiticas, "RUTA", en("ia_config.json")),
                       mock.patch.object(ia_eventos, "RUTA", en("ia_eventos.db")),
                       mock.patch.object(tambos_registro, "_RUTA", en("tambos_registro.json")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None)):
            parche.start()
            self.addCleanup(parche.stop)
        self.admin = app.app.test_client()
        with self.admin.session_transaction() as s:
            s["usuario"], s["rol"] = "jefe", "admin"
        self.publico = app.app.test_client()
        self.n = 0

    # --- lo que contesta el servidor de verdad -----------------------------------------------------------------------
    def ver(self, tambo=TAMBO) -> dict:
        r = self.admin.get(f"/api/ia/config?tambo={tambo}")
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def guardar(self, cambios, tambo=TAMBO) -> dict:
        r = self.admin.post(f"/api/ia/config?tambo={tambo}", json={"cambios": cambios})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def clave(self, tambo=TAMBO) -> dict:
        r = self.admin.post(f"/api/ia/clave?tambo={tambo}")
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def renguera(self, tambo=TAMBO) -> dict:
        r = self.admin.get(f"/api/ia/renguera?tambo={tambo}")
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def mandar(self, clave, *eventos, tambo=TAMBO):
        r = self.publico.post(f"/api/ia/ingreso/{tambo}", headers={"X-Token": clave}, json={"version": 1, "eventos": list(eventos)})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def pasada(self, vaca, valor, **kw):
        self.n += 1
        momento = (hace(**kw.pop("hace", {"minutes": 10 + self.n}))).isoformat()
        return {"id": f"p{self.n}", "analitica": "renguera", "momento": momento, "animal": vaca, "valor": valor, **kw}

    # --- Node ---------------------------------------------------------------------------------------------------------
    def correr(self, escenario: str, **datos) -> dict:
        datos.setdefault("tambo", TAMBO)
        datos.setdefault("nombres", NOMBRES)
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "pantalla.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(f"{MUNDO}\n{guion()}\n(async () => {{\n{escenario}\n}})().catch(e => {{ console.error(e); process.exit(1); }});\n")
            p = subprocess.run([NODE, ruta], input=json.dumps(datos), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        return json.loads(p.stdout)


@unittest.skipUnless(NODE, "no hay node")
class LaLista(Base):
    def abrir(self, **datos) -> dict:
        return self.correr("""
            await cargar();
            console.log(JSON.stringify({ lista: texto('iaan-lista'), equipo: texto('iaan-equipo'), aviso: texto('iaan-aviso'),
              renguera: texto('iaan-renguera'), tambo: texto('iaan-tambo'), params: texto('iaan-params-renguera'),
              guardar: texto('iaan-cuerpo'), pedidos: pedidos.map(p => `${p.metodo} ${p.url}`) }));
        """, **datos)

    def test_los_cinco_en_el_orden_pedido_y_solo_la_renguera_se_puede_encender(self):
        p = self.abrir(config=self.ver())
        self.assertEqual(re.findall(r'data-fila="(\w+)"', p["lista"]), ["renguera", "celo", "mastitis", "score_corporal", "peso"])
        self.assertEqual(re.findall(r'<span class="iaan-num">(\d)</span>', p["lista"]), ["1", "2", "3", "4", "5"])
        nombres = re.findall(r"<b>([^<]+)</b>", p["lista"])
        self.assertEqual(nombres, ["Renguera", "Detección de celo", "Detección de mastitis", "Score corporal", "Pesaje"])
        casillas = {a: resto for a, resto in re.findall(r'<input type="checkbox" data-campo="habilitada" data-a="(\w+)"([^>]*)>', p["lista"])}
        self.assertEqual({a for a, resto in casillas.items() if "disabled" not in resto}, {"renguera", "score_corporal", "peso"})
        self.assertFalse(any("checked" in resto for resto in casillas.values()))
        self.assertEqual(p["lista"].count("Disponible"), 3)
        self.assertEqual(p["lista"].count("Próximamente"), 2)

    def test_apagado_no_pide_la_renguera_ni_muestra_parametros(self):
        p = self.abrir(config=self.ver())
        self.assertEqual(p["pedidos"], [f"GET /api/ia/config?tambo={TAMBO}"])
        self.assertEqual(p["params"], "")
        self.assertEqual(p["renguera"], "")
        self.assertEqual(p["tambo"], "Tambo Uno")

    def test_encendido_muestra_los_parametros_con_lo_de_fabrica_en_el_recuadro(self):
        self.guardar({"renguera": {"habilitada": True}})
        p = self.abrir(config=self.ver(), renguera=self.renguera())
        self.assertIn(f"GET /api/ia/renguera?tambo={TAMBO}", p["pedidos"])
        campos = re.findall(r'data-p="(\w+)" inputmode="decimal"\s+value="([^"]*)" placeholder="([^"]*)"', p["params"])
        self.assertEqual(campos, [("score_alerta", "", "3"), ("pasadas_minimas", "", "2"), ("dias", "", "7"), ("confianza_minima", "", "60")])
        self.assertIn("de fábrica: 3", p["params"])
        for parametro in self.ver()["catalogo"][0]["parametros"]:                    # cada campo dice qué es y en qué se mide
            self.assertIn(parametro["nombre"], p["params"])
            if parametro.get("unidad"):
                self.assertIn(parametro["unidad"], p["params"])
        self.assertTrue(re.search(r'data-a="renguera"[^>]*\bchecked', p["lista"]))

    def test_un_parametro_cambiado_se_ve_con_coma_y_los_demas_vacios(self):
        self.guardar({"renguera": {"habilitada": True, "parametros": {"score_alerta": "3,5", "dias": 10}}})
        p = self.abrir(config=self.ver(), renguera=self.renguera())
        campos = {c: v for c, v in re.findall(r'data-p="(\w+)" inputmode="decimal"\s+value="([^"]*)"', p["params"])}
        self.assertEqual(campos, {"score_alerta": "3,5", "pasadas_minimas": "", "dias": "10", "confianza_minima": ""})

    def test_si_el_archivo_esta_danado_lo_dice_y_no_deja_guardar(self):
        with open(ia_analiticas.RUTA, "w", encoding="utf-8") as f:
            f.write("{esto no es json")
        p = self.abrir(config=self.ver())
        self.assertIn("iaan-problema", p["aviso"])
        self.assertIn("ia_config.json", p["aviso"])
        self.assertTrue(re.search(r'id="iaan-guardar"[^>]*\bdisabled', p["guardar"]))

    def test_con_la_solapa_cerrada_o_sin_tambo_no_pide_nada(self):
        r = self.correr("""
            const tarjeta = document.getElementById('config-ia-analiticas-card');
            tarjeta.hidden = true;
            await cargar();
            tamboActual = '';
            tarjeta.hidden = false;
            await cargar();
            console.log(JSON.stringify({ pedidos: pedidos.length }));
        """, config=self.ver())
        self.assertEqual(r["pedidos"], 0)

    def test_si_la_lectura_falla_dice_por_que_y_no_pinta_nada(self):
        r = self.correr("""
            servidor['GET /api/ia/config'] = () => { throw new Error('No se pudo leer la configuración.'); };
            await cargar();
            console.log(JSON.stringify({ aviso: texto('iaan-aviso'), cuerpo: texto('iaan-cuerpo') }));
        """)
        self.assertEqual((r["aviso"], r["cuerpo"]), ("No se pudo leer la configuración.", ""))


@unittest.skipUnless(NODE, "no hay node")
class ElEquipo(Base):
    def equipo(self, contacto_en=None, error=None, **resto) -> dict:
        """El recuadro del equipo con el último mensaje recibido `contacto_en` (un datetime) y, si se pide, un último problema."""
        if contacto_en is not None:
            ia_eventos.recibir(TAMBO, {"version": 1, "equipo": "jetson-1", "modelo": "renguera-0.3", "eventos": []}, set(),
                               ahora=contacto_en)
        if error:
            ia_eventos.anotar_contacto(TAMBO, ahora=contacto_en or hace(minutes=1), error=error)
        return self.correr("""
            await cargar();
            console.log(JSON.stringify({ equipo: texto('iaan-equipo') }));
        """, config=self.ver(), **resto)

    def test_sin_haber_hablado_nunca(self):
        e = self.equipo()["equipo"]
        self.assertIn("Sin conexión", e)
        self.assertIn("Todavía no se conectó ningún equipo", e)
        self.assertIn("Generar la clave del equipo", e)
        self.assertIn("Todavía no hay clave", e)

    def test_conectado_si_hablo_hace_hasta_5_minutos(self):
        for minutos, texto in ((0, "hace menos de 1 min"), (2, "hace 2 min"), (5, "hace 5 min")):
            with self.subTest(minutos=minutos):
                e = self.equipo(hace(minutes=minutos))["equipo"]
                self.assertIn("lac-badge--ok\">Conectado", e)
                self.assertIn(texto, e)
                self.assertIn("equipo jetson-1", e)
                self.assertIn("modelo renguera-0.3", e)

    def test_sin_novedades_pasados_los_5_minutos_con_el_dia_de_la_semana_y_cuanto_hace(self):
        for delta, texto in ((dict(minutes=6), "hace 6 min"), (dict(hours=2), "hace 2 h"), (dict(days=3), "hace 3 días")):
            with self.subTest(delta=delta):
                momento = hace(**delta)
                e = self.equipo(momento)["equipo"]
                self.assertIn("lac-badge--warn\">Sin novedades", e)
                self.assertIn(texto, e)
                self.assertIn(f"{DIAS_SEMANA[momento.weekday()]} {momento:%d/%m %H:%M}", e)

    def test_el_ultimo_problema_sale_con_su_fecha_y_escapado(self):
        e = self.equipo(hace(minutes=1), error='Evento 1: «valor» <img src=x onerror=alert(1)> "malo"')["equipo"]
        self.assertIn("Último problema (", e)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", e)
        self.assertNotIn("<img src=x", e)
        self.assertIn("&quot;malo&quot;", e)

    def test_las_direcciones_son_las_de_esta_instalacion_y_nombran_la_cabecera_y_el_documento(self):
        e = self.equipo()["equipo"]
        self.assertIn(f"POST https://lactia.ejemplo/api/ia/ingreso/{TAMBO}</code>", e)
        self.assertIn(f"GET https://lactia.ejemplo/api/ia/ingreso/{TAMBO}/config</code>", e)
        self.assertIn("X-Token", e)
        self.assertIn("docs/ia-equipo-de-vision.md", e)

    def test_una_clave_ya_generada_cambia_el_boton_y_dice_cuando(self):
        self.clave()
        e = self.equipo()["equipo"]
        self.assertIn("Generar una clave nueva", e)
        self.assertIn("Hay una clave generada el ", e)
        self.assertIn("la anterior deja de servir", e)
        self.assertNotIn("iaan-clave-texto", e)                  # la clave de antes nunca vuelve a mostrarse


@unittest.skipUnless(NODE, "no hay node")
class LaClave(Base):
    def test_la_primera_se_genera_sin_preguntar_y_se_ve_una_vez(self):
        inicial = self.ver()
        generada = self.clave()
        r = self.correr("""
            await cargar();
            tocar('generar-clave');
            await respirar();
            const equipo = texto('iaan-equipo');
            // Volver a cargar el tambo (por ejemplo al cambiar de tambo y volver) ya no la muestra.
            tamboActual = 'otro'; servidor['GET /api/ia/config'] = () => datos.config; await cargar();
            tamboActual = datos.tambo; await cargar();
            console.log(JSON.stringify({ equipo, despues: texto('iaan-equipo'), confirmaciones, pedido: en('/api/ia/clave', 'POST') }));
        """, config=inicial, clave=generada)
        self.assertEqual(r["confirmaciones"], [])                                       # no había clave: no se pregunta
        self.assertEqual(len(r["pedido"]), 1)
        self.assertEqual(r["pedido"][0]["url"], f"/api/ia/clave?tambo={TAMBO}")
        self.assertIn(f'<code id="iaan-clave-texto">{generada["clave"]}</code>', r["equipo"])
        self.assertIn("Se ve esta única vez", r["equipo"])
        self.assertIn("Generar una clave nueva", r["equipo"])
        self.assertNotIn(generada["clave"], r["despues"])
        self.assertNotIn("iaan-clave-texto", r["despues"])

    def test_la_segunda_pregunta_antes_y_si_se_dice_que_no_no_pide_nada(self):
        primera = self.clave()
        segunda = self.clave()
        r = self.correr("""
            await cargar();
            respuestaConfirm = false;
            tocar('generar-clave'); await respirar();
            const sinCambios = { pedidos: en('/api/ia/clave', 'POST').length, equipo: texto('iaan-equipo') };
            respuestaConfirm = true;
            tocar('generar-clave'); await respirar();
            console.log(JSON.stringify({ sinCambios, pedidos: en('/api/ia/clave', 'POST').length, equipo: texto('iaan-equipo'),
                                         confirmaciones }));
        """, config=primera, clave=segunda)
        self.assertEqual(len(r["confirmaciones"]), 2)
        self.assertIn("la anterior deja de servir", r["confirmaciones"][0])
        self.assertEqual(r["sinCambios"]["pedidos"], 0)
        self.assertNotIn("iaan-clave-texto", r["sinCambios"]["equipo"])
        self.assertEqual(r["pedidos"], 1)
        self.assertIn(segunda["clave"], r["equipo"])
        self.assertNotIn(primera["clave"], r["equipo"])

    def test_si_falla_dice_por_que_y_no_muestra_ninguna_clave(self):
        r = self.correr("""
            await cargar();
            servidor['POST /api/ia/clave'] = () => { throw new Error('LactIA no puede leer la configuración de IA.'); };
            tocar('generar-clave'); await respirar();
            console.log(JSON.stringify({ equipo: texto('iaan-equipo') }));
        """, config=self.ver())
        self.assertIn("LactIA no puede leer la configuración de IA.", r["equipo"])
        self.assertNotIn("iaan-clave-texto", r["equipo"])

    def test_copiar_usa_el_portapapeles_y_si_no_puede_lo_dice(self):
        generada = self.clave()
        r = self.correr("""
            await cargar();
            tocar('generar-clave'); await respirar();
            const bien = tocar('copiar-clave'); await respirar();
            fallaCopiar = true;
            const mal = tocar('copiar-clave'); await respirar();
            console.log(JSON.stringify({ copiado, bien: bien.textContent, mal: mal.textContent }));
        """, config=self.ver(), clave=generada)
        self.assertEqual(r["copiado"], [generada["clave"]])
        self.assertEqual(r["bien"], "Copiada")
        self.assertIn("No se pudo copiar", r["mal"])


@unittest.skipUnless(NODE, "no hay node")
class AlGuardar(Base):
    PARAMETROS_VACIOS = {"score_alerta": "", "pasadas_minimas": "", "dias": "", "confianza_minima": ""}

    def test_manda_solo_lo_disponible_con_los_campos_como_se_escribieron_y_el_servidor_lo_acepta(self):
        inicial = self.ver()
        esperado = {"cambios": {"renguera": {"habilitada": True, "parametros": {**self.PARAMETROS_VACIOS, "score_alerta": "3,5",
                                                                                  "dias": "10"}}}}
        guardado = self.guardar(esperado["cambios"])
        esperado["cambios"]["score_corporal"] = {"habilitada": False, "parametros": {}}
        esperado["cambios"]["peso"] = {"habilitada": False, "parametros": {}}      # también se manda el otro análisis disponible, tal como está          # lo que el servidor de verdad contesta a ESE cuerpo
        r = self.correr("""
            await cargar();
            tildar('renguera', true);
            escribir('renguera', 'score_alerta', '3,5');
            escribir('renguera', 'dias', '10');
            tocar('guardar'); await respirar();
            const campos = Object.fromEntries([...texto('iaan-params-renguera').matchAll(/data-p="(\\w+)" inputmode="decimal"\\s+value="([^"]*)"/g)]
              .map(m => [m[1], m[2]]));
            console.log(JSON.stringify({ post: en('/api/ia/config', 'POST'), estado: texto('iaan-estado'), campos,
                                         pedidos: pedidos.map(p => `${p.metodo} ${p.ruta}`), boton: els['iaan-guardar'].disabled }));
        """, config=inicial, guardado=guardado, renguera=self.renguera())
        self.assertEqual(len(r["post"]), 1)
        self.assertEqual(r["post"][0]["cuerpo"], esperado)
        self.assertEqual(r["post"][0]["url"], f"/api/ia/config?tambo={TAMBO}")
        self.assertEqual(r["post"][0]["cabeceras"], {"Content-Type": "application/json"})
        self.assertEqual(r["estado"], "Guardado.")
        self.assertEqual(r["campos"], {"score_alerta": "3,5", "pasadas_minimas": "", "dias": "10", "confianza_minima": ""})
        self.assertFalse(r["boton"])
        self.assertEqual(r["pedidos"][-1], "GET /api/ia/renguera")             # recién encendida: pide las vacas a revisar

    def test_lo_que_se_escribe_como_3_0_queda_como_lo_guardo_el_servidor(self):
        guardado = self.guardar({"renguera": {"habilitada": True, "parametros": {**self.PARAMETROS_VACIOS, "score_alerta": "3,0"}}})
        r = self.correr("""
            await cargar();
            tildar('renguera', true);
            escribir('renguera', 'score_alerta', '3,0');
            tocar('guardar'); await respirar();
            console.log(JSON.stringify({ params: texto('iaan-params-renguera') }));
        """, config=self.ver(), guardado=guardado, renguera=self.renguera())
        self.assertRegex(r["params"], r'data-p="score_alerta" inputmode="decimal"\s+value="3"')

    def test_un_error_del_servidor_se_ve_y_lo_escrito_no_se_pierde(self):
        inicial = self.ver()
        guardado = self.guardar({"renguera": {"habilitada": True}})
        r = self.correr("""
            await cargar();
            tildar('renguera', true);
            escribir('renguera', 'dias', '999');
            servidor['POST /api/ia/config'] = () => { throw new Error('«Días a mirar» va de 1 a 60.'); };
            tocar('guardar'); await respirar();
            const falla = { estado: texto('iaan-estado'), boton: els['iaan-guardar'].disabled };
            servidor['POST /api/ia/config'] = () => datos.guardado;          // se corrige del otro lado y se vuelve a tocar Guardar
            tocar('guardar'); await respirar();
            console.log(JSON.stringify({ falla, estado: texto('iaan-estado'), cuerpos: en('/api/ia/config', 'POST').map(p => p.cuerpo) }));
        """, config=inicial, guardado=guardado, renguera=self.renguera())
        self.assertEqual(r["falla"], {"estado": "«Días a mirar» va de 1 a 60.", "boton": False})
        self.assertEqual(len(r["cuerpos"]), 2)
        self.assertEqual(r["cuerpos"][0], r["cuerpos"][1])                      # el reintento lleva lo mismo que se había escrito
        self.assertEqual(r["cuerpos"][0]["cambios"]["renguera"]["parametros"]["dias"], "999")
        self.assertEqual(r["estado"], "Guardado.")

    def test_lo_que_se_cambia_mientras_se_guarda_no_se_pierde(self):
        guardado = self.guardar({"renguera": {"habilitada": True, "parametros": {**self.PARAMETROS_VACIOS, "score_alerta": "3,5"}}})
        r = self.correr("""
            await cargar();
            tildar('renguera', true);
            escribir('renguera', 'score_alerta', '3,5');
            retener.add('POST /api/ia/config');
            tocar('guardar'); await respirar();
            const durante = { estado: texto('iaan-estado'), boton: els['iaan-guardar'].disabled };
            escribir('renguera', 'dias', '10');                 // se cambia algo mientras el servidor todavía no contestó
            colgados.shift().soltar(); await respirar();
            const campos = Object.fromEntries([...texto('iaan-params-renguera').matchAll(/data-p="(\\w+)" inputmode="decimal"\\s+value="([^"]*)"/g)]
              .map(m => [m[1], m[2]]));
            // La lectura que llega después (la renguera) no pisa lo escrito, ni tampoco recargar la solapa.
            const antes = pedidos.length; await cargar();
            console.log(JSON.stringify({ durante, estado: texto('iaan-estado'), campos, recargo: pedidos.length - antes }));
        """, config=self.ver(), guardado=guardado, renguera=self.renguera())
        self.assertEqual(r["durante"], {"estado": "Guardando…", "boton": True})
        self.assertEqual(r["estado"], "Guardado, menos lo que cambiaste mientras se guardaba: tocá Guardar otra vez.")
        self.assertEqual(r["campos"]["dias"], "10")
        self.assertEqual(r["campos"]["score_alerta"], "3,5")
        self.assertEqual(r["recargo"], 0)

    def test_apagar_oculta_los_parametros_y_el_guardado_apaga_la_lista_de_vacas(self):
        self.guardar({"renguera": {"habilitada": True}})
        encendida = self.ver()
        apagada = self.guardar({"renguera": {"habilitada": False}})
        r = self.correr("""
            await cargar();
            const antes = { params: texto('iaan-params-renguera'), vacas: texto('iaan-renguera') };
            tildar('renguera', false);
            const sin = texto('iaan-params-renguera');
            tocar('guardar'); await respirar();
            console.log(JSON.stringify({ antes, sin, vacas: texto('iaan-renguera'), cuerpo: en('/api/ia/config', 'POST')[0].cuerpo }));
        """, config=encendida, guardado=apagada, renguera=self.renguera())
        self.assertIn("data-p=\"dias\"", r["antes"]["params"])
        self.assertIn("Renguera: vacas para revisar", r["antes"]["vacas"])
        self.assertEqual(r["sin"], "")
        self.assertEqual(r["vacas"], "")
        self.assertEqual(r["cuerpo"]["cambios"]["renguera"]["habilitada"], False)
        self.assertEqual(list(r["cuerpo"]["cambios"]), ["renguera", "score_corporal", "peso"])


@unittest.skipUnless(NODE, "no hay node")
class LasVacasParaRevisar(Base):
    def preparar(self, *pasadas, **parametros):
        clave = self.clave()["clave"]
        self.guardar({"renguera": {"habilitada": True, **({"parametros": parametros} if parametros else {})}})
        if pasadas:
            self.mandar(clave, *pasadas)
        return clave

    def vacas(self, **datos) -> str:
        r = self.correr("""
            await cargar();
            console.log(JSON.stringify({ vacas: texto('iaan-renguera') }));
        """, config=self.ver(), renguera=self.renguera(), **datos)
        return r["vacas"]

    def test_la_tabla_con_el_enlace_a_la_ficha_los_numeros_con_coma_y_el_resumen(self):
        self.preparar(self.pasada(10, 4.0, hace={"days": 2}), self.pasada(10, 3.5), self.pasada(10, 1.5, hace={"minutes": 3}),
                      self.pasada(11, 1.2), self.pasada(12, 2.0), self.pasada(None, 5.0))
        html = self.vacas()
        self.assertIn('<a class="rp-link" href="#ficha/10"', html)
        self.assertNotIn('href="#ficha/11"', html)                        # solo la 10 cumple
        self.assertIn("<td>2 de 3</td><td>4</td><td>1,5</td>", re.sub(r"\s+", " ", html).replace("> <", "><"))
        self.assertIn("<b>1</b> vaca para revisar", html)
        self.assertIn("6 pasadas contadas · 3 vacas medidas · 1 sin identificar.", html)
        r = ia_eventos.renguera(TAMBO, {**{c["clave"]: c["defecto"] for c in ia_analiticas.PARAMETROS["renguera"]}})
        d = datetime.date.fromisoformat(r["desde"])
        self.assertIn(f"Desde el {DIAS_SEMANA[d.weekday()]} {d:%d/%m}:", html)           # siempre con el día de la semana

    def test_con_decimales_en_el_puntaje_maximo(self):
        self.preparar(self.pasada(10, 3.4), self.pasada(10, 4.6, hace={"hours": 1}))       # la última pasada (3,4) es la más reciente
        self.assertIn("<td>2 de 2</td><td>4,6</td><td>3,4</td>", re.sub(r">\s+<", "><", self.vacas()))

    def test_la_lista_se_corta_y_dice_cuantas_son(self):
        self.preparar(*[p for vaca in range(1, 5) for p in (self.pasada(vaca, 4.0), self.pasada(vaca, 4.0, hace={"hours": 1}))])
        with mock.patch.object(ia_eventos, "MAX_LISTA", 2):
            html = self.vacas()
        self.assertIn("<b>4</b> vacas para revisar", html)
        self.assertIn("Se muestran 2 de 4.", html)
        self.assertEqual(html.count('class="rp-link"'), 2)

    def test_ninguna_cumple(self):
        self.preparar(self.pasada(10, 1.5), self.pasada(11, 2.0))
        html = self.vacas()
        self.assertIn("Ninguna vaca cumple los criterios de arriba.", html)
        self.assertIn("<b>0</b> vacas para revisar", html)
        self.assertIn("2 pasadas contadas · 2 vacas medidas.", html)

    def test_una_sola_pasada_y_una_sola_vaca_van_en_singular(self):
        self.preparar(self.pasada(10, 2.0))
        html = self.vacas()
        self.assertIn("1 pasada contada · 1 vaca medida.", html)

    def test_las_descartadas_por_confianza_se_cuentan_aparte(self):
        self.preparar(self.pasada(10, 4.0, confianza=0.2), self.pasada(10, 4.0, confianza=0.9), self.pasada(11, 1.0, confianza=0.1))
        html = self.vacas()
        self.assertIn("1 pasada contada · 1 vaca medida · 2 pasadas descartadas por confianza baja.", html)

    def test_sin_ninguna_pasada_lo_dice_con_los_dias_que_mira(self):
        self.preparar()
        self.assertIn("Todavía no llegó ninguna pasada de este tambo en los últimos 7 días.", self.vacas())
        self.guardar({"renguera": {"parametros": {"dias": 1}}})
        self.assertIn("en el último día.", self.vacas())

    def test_si_no_se_pueden_leer_dice_por_que(self):
        self.preparar()
        r = self.correr("""
            servidor['GET /api/ia/renguera'] = () => { throw new Error('La base de datos está ocupada. Reintentá en unos segundos.'); };
            await cargar();
            console.log(JSON.stringify({ vacas: texto('iaan-renguera'), lista: texto('iaan-lista').length }));
        """, config=self.ver())
        self.assertIn("La base de datos está ocupada.", r["vacas"])
        self.assertGreater(r["lista"], 0)                           # el resto de la pantalla sigue ahí

    def test_mientras_lee_dice_leyendo(self):
        self.preparar()
        r = self.correr("""
            retener.add('GET /api/ia/renguera');
            await cargar();
            const leyendo = texto('iaan-renguera');
            colgados.shift().soltar(); await respirar();
            console.log(JSON.stringify({ leyendo, despues: texto('iaan-renguera') }));
        """, config=self.ver(), renguera=self.renguera())
        self.assertIn("Leyendo…", r["leyendo"])
        self.assertNotIn("Leyendo…", r["despues"])


@unittest.skipUnless(NODE, "no hay node")
class ConVariosTambosYElTiempo(Base):
    def test_una_respuesta_tardia_de_otro_tambo_no_pisa_la_pantalla(self):
        self.guardar({"renguera": {"habilitada": True}}, tambo=TAMBO)
        del_uno, del_dos = self.ver(TAMBO), self.ver(OTRO)
        r = self.correr("""
            servidor['GET /api/ia/config'] = p => p.url.includes('%(otro)s') ? datos.dos : datos.uno;
            retener.add('GET /api/ia/config');
            tamboActual = '%(uno)s'; window.cargarIaConfig();
            tamboActual = '%(otro)s'; window.cargarIaConfig();
            colgados[1].soltar(); await respirar();                 // el segundo contesta primero
            const viendo = { tambo: texto('iaan-tambo'), lista: texto('iaan-lista') };
            colgados[0].soltar(); await respirar();                 // y el primero llega tarde
            console.log(JSON.stringify({ viendo, tambo: texto('iaan-tambo'), lista: texto('iaan-lista'),
                                         renguera: en('/api/ia/renguera').map(p => p.url) }));
        """ % {"uno": TAMBO, "otro": OTRO}, uno=del_uno, dos=del_dos, tambo=TAMBO, renguera=self.renguera(TAMBO))
        self.assertEqual(r["viendo"]["tambo"], "Tambo Dos")
        self.assertEqual(r["tambo"], "Tambo Dos")
        self.assertEqual(r["lista"], r["viendo"]["lista"])
        self.assertFalse(re.search(r'data-a="renguera"[^>]*\bchecked', r["lista"]))
        self.assertEqual(r["renguera"], [])                          # el tambo en pantalla no tiene la renguera encendida

    def test_cambiar_de_tambo_tira_lo_que_se_estaba_escribiendo_y_volver_a_abrir_el_mismo_no(self):
        self.guardar({"renguera": {"habilitada": True}}, tambo=TAMBO)
        r = self.correr("""
            servidor['GET /api/ia/config'] = p => p.url.includes('%(otro)s') ? datos.dos : datos.uno;
            tamboActual = '%(uno)s'; await cargar();
            escribir('renguera', 'dias', '30');
            const antes = pedidos.length;
            await cargar();                                          // el mismo tambo, con algo sin guardar: no se recarga
            const mismo = pedidos.length - antes;
            tamboActual = '%(otro)s'; await cargar();                // otro tambo: se descarta lo escrito
            tamboActual = '%(uno)s'; await cargar();
            console.log(JSON.stringify({ mismo, params: texto('iaan-params-renguera') }));
        """ % {"uno": TAMBO, "otro": OTRO}, uno=self.ver(TAMBO), dos=self.ver(OTRO), renguera=self.renguera(TAMBO))
        self.assertEqual(r["mismo"], 0)
        self.assertRegex(r["params"], r'data-p="dias" inputmode="decimal"\s+value=""')

    def test_el_temporizador_refresca_el_equipo_y_las_vacas_sin_tocar_lo_escrito(self):
        self.guardar({"renguera": {"habilitada": True}})
        con_equipo = None

        def contacto_reciente():
            ia_eventos.recibir(TAMBO, {"version": 1, "equipo": "jetson-9", "eventos": []}, set())
            return self.ver()

        sin_equipo = self.ver()
        con_equipo = contacto_reciente()
        r = self.correr("""
            await cargar();
            escribir('renguera', 'dias', '30');
            const lista = texto('iaan-lista');
            const antes = { equipo: texto('iaan-equipo'), pedidos: pedidos.length };
            servidor['GET /api/ia/config'] = () => datos.despues;
            await intervalos[0](); await respirar();
            console.log(JSON.stringify({ antes, equipo: texto('iaan-equipo'), igual: texto('iaan-lista') === lista,
                                         nuevos: pedidos.slice(antes.pedidos).map(p => p.ruta), intervalos: intervalos.length }));
        """, config=sin_equipo, despues=con_equipo, renguera=self.renguera())
        self.assertEqual(r["intervalos"], 1)
        self.assertIn("Sin conexión", r["antes"]["equipo"])
        self.assertIn("lac-badge--ok\">Conectado", r["equipo"])
        self.assertIn("equipo jetson-9", r["equipo"])
        self.assertTrue(r["igual"])
        self.assertEqual(r["nuevos"], ["/api/ia/config", "/api/ia/renguera"])

    def test_el_temporizador_no_hace_nada_con_la_solapa_cerrada(self):
        r = self.correr("""
            await cargar();
            document.getElementById('config-ia-analiticas-card').hidden = true;
            const antes = pedidos.length;
            await intervalos[0](); await respirar();
            console.log(JSON.stringify({ nuevos: pedidos.length - antes }));
        """, config=self.ver())
        self.assertEqual(r["nuevos"], 0)

    def test_si_el_temporizador_falla_no_rompe_la_pantalla(self):
        self.guardar({"renguera": {"habilitada": True}})
        r = self.correr("""
            await cargar();
            const lista = texto('iaan-lista');
            servidor['GET /api/ia/config'] = () => { throw new Error('sin red'); };
            await intervalos[0](); await respirar();
            console.log(JSON.stringify({ igual: texto('iaan-lista') === lista, aviso: texto('iaan-aviso') }));
        """, config=self.ver(), renguera=self.renguera())
        self.assertTrue(r["igual"])
        self.assertEqual(r["aviso"], "")


def interpolaciones(fuente: str) -> list[str]:
    """Cada `${…}` del guion, con las llaves bien emparejadas. Las que van adentro de otra también cuentan por su cuenta."""
    salida, i = [], 0
    while (i := fuente.find("${", i)) >= 0:
        nivel, j = 1, i + 2
        while j < len(fuente) and nivel:
            nivel += {"{": 1, "}": -1}.get(fuente[j], 0)
            j += 1
        salida.append(fuente[i + 2:j - 1])
        i += 2
    return salida


def sin_anidadas(expr: str) -> str:
    """La expresión con cada `${…}` de adentro cambiada por «§» (esas se revisan por separado)."""
    salida, i = "", 0
    while i < len(expr):
        if expr.startswith("${", i):
            nivel, j = 1, i + 2
            while j < len(expr) and nivel:
                nivel += {"{": 1, "}": -1}.get(expr[j], 0)
                j += 1
            salida, i = salida + "§", j
        else:
            salida, i = salida + expr[i], i + 1
    return salida


def es_llamada_unica(expr: str, nombre: str) -> bool:
    """`nombre(…)` y nada más: el paréntesis que se abre se cierra justo al final."""
    if not expr.startswith(nombre + "("):
        return False
    nivel = 0
    for i in range(len(nombre), len(expr)):
        nivel += {"(": 1, ")": -1}.get(expr[i], 0)
        if nivel == 0:
            return i == len(expr) - 1
    return False


# Lo único que entra a un texto HTML sin pasar por escHtml, y por qué. Una `${…}` nueva que no sea de estas formas hace fallar la prueba:
# se la escapa, o se la suma acá con su motivo.
SIN_ESCAPAR = {
    "n", "min", "Math.floor(min / 60)", "Math.floor(min / 1440)",   # números adentro de las funciones que arman texto plano (quien las usa escapa lo que devuelven)
    "i + 1",                                                         # el número de orden de cada análisis
    "location.origin",                                               # la dirección de esta página; va dentro de `base`, que se escapa entera
    "haceCuanto(min)",                                               # minutos calculados acá, con texto fijo
    "estado", "problema", "titulo", "cuerpo", "filas",               # piezas armadas más arriba con estas mismas reglas
    "r.vacas_medidas", "r.sin_identificar",                          # van dentro de `resumen`, que se escapa entero
    "enlaceRP(v.vaca) || escHtml(v.vaca)",                           # enlaceRP solo devuelve algo con el número de una vaca; si no, se escapa
}
_TEXTO_FIJO = r"(?:'[^'`$]*'|`[^`$]*`|escHtml\([^()]*\))"
_DOS_TEXTOS = re.compile(rf"[^'`$?:]+\?\s*{_TEXTO_FIJO}\s*:\s*{_TEXTO_FIJO}")


def es_segura(expr: str) -> bool:
    e = sin_anidadas(expr).strip()
    return (es_llamada_unica(e, "escHtml") or e in SIN_ESCAPAR or re.fullmatch(r"enc\([\w.]+\)", e) is not None
            or _DOS_TEXTOS.fullmatch(e) is not None)


class ElGuion(unittest.TestCase):
    """Cosas del propio archivo que no necesitan ejecutarlo."""

    def test_las_funciones_de_index_que_usa_existen(self):
        usa = set(re.findall(r"\b(pedirJSON|escHtml|fechaCortaIot|enlaceRP|tambosInfo|tamboActual)\b", guion()))
        self.assertEqual(usa, {"pedirJSON", "escHtml", "fechaCortaIot", "enlaceRP", "tambosInfo", "tamboActual"})
        with open(os.path.join(RAIZ, "templates", "index.html"), encoding="utf-8") as f:
            index = f.read()
        for nombre, patron in (("pedirJSON", r"async function pedirJSON\("), ("escHtml", r"function escHtml\("),
                               ("fechaCortaIot", r"function fechaCortaIot\("), ("tambosInfo", r"\b(let|const|var) tambosInfo\b"),
                               ("tamboActual", r"\b(let|const|var) tamboActual\b")):
            with self.subTest(nombre=nombre):
                self.assertRegex(index, patron)
        with open(os.path.join(RAIZ, "static", "js", "enlace_ficha.js"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"function enlaceRP\(")

    def test_nada_de_lo_que_viene_del_servidor_entra_a_un_texto_html_sin_escapar(self):
        """Cada `${…}` del guion pasa por escHtml, elige entre dos textos fijos o está en SIN_ESCAPAR con su motivo."""
        interpolados = interpolaciones(guion())
        self.assertGreater(len(interpolados), 50)                  # que de verdad se esté mirando el guion
        for expr in interpolados:
            with self.subTest(expr=" ".join(expr.split())[:70]):
                self.assertTrue(es_segura(expr), "pasalo por escHtml(…) o, si es un número o un texto fijo, sumalo a SIN_ESCAPAR con su motivo")

    def test_el_revisor_de_interpolaciones_atrapa_lo_que_no_se_escapa(self):
        def todo_seguro(fuente):
            return all(es_segura(e) for e in interpolaciones(fuente))
        self.assertTrue(todo_seguro("`<b>${escHtml(r.problema)}</b> ${vivo ? 'Sí' : 'No'} ${enc(tambo)}`"))
        self.assertTrue(todo_seguro("`${c.equipo ? ` · equipo ${escHtml(c.equipo)}` : ''}`"))
        self.assertTrue(todo_seguro("`${p.unidad ? escHtml(p.unidad) : ''}`"))
        self.assertFalse(todo_seguro("`<b>${r.problema}</b>`"))
        self.assertFalse(todo_seguro("`<td>${v.marcadas} de ${v.pasadas}</td>`"))
        self.assertFalse(todo_seguro("`${c.equipo ? ` · equipo ${c.equipo}` : ''}`"))          # la de adentro no se escapa
        self.assertFalse(todo_seguro("`${escHtml(a) + b}`"))                                   # escHtml no cubre todo lo que sigue
        self.assertFalse(todo_seguro("`${x ? y : 'z'}`"))                                      # una rama no es un texto fijo
        self.assertFalse(todo_seguro("`${a.nombre.toUpperCase()}`"))


HOSTIL = "\"><img src=x onerror=alert(1)><b a='"


class Revisor(HTMLParser):
    """Lee el HTML que armó la pantalla como lo leería un navegador: qué etiquetas y atributos trae, y qué texto muestra."""
    PERMITIDAS = {"h3", "div", "span", "code", "br", "button", "input", "label", "b", "table", "thead", "tbody", "tr", "th", "td", "a"}

    def __init__(self):
        super().__init__()
        self.problemas, self.texto = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in self.PERMITIDAS:
            self.problemas.append(f"etiqueta inesperada <{tag}>")
        for nombre, valor in attrs:
            if nombre.startswith("on"):
                self.problemas.append(f"atributo {nombre} en <{tag}>")
            if nombre in ("href", "src", "action", "formaction") and (valor or "").strip().lower().startswith(("javascript:", "data:")):
                self.problemas.append(f"{nombre}={valor!r} en <{tag}>")

    handle_startendtag = handle_starttag

    def handle_data(self, dato):
        self.texto.append(dato)


@unittest.skipUnless(NODE, "no hay node")
class LoQueVieneDelServidorNuncaEsHtml(Base):
    """A cada campo que la pantalla lee del servidor se le pone una etiqueta con un manejador de eventos y una comilla que cierra
    el atributo: tiene que verse como texto, sin etiquetas ni atributos nuevos."""

    def con_hostiles(self) -> dict:
        """La respuesta real de /api/ia/config con ese texto en todo lo que la pantalla muestra."""
        r = self.ver()
        for a in r["catalogo"]:
            for campo in ("nombre", "descripcion", "icono"):
                a[campo] = HOSTIL + a[campo]
            for p in a["parametros"]:
                p["defecto"] = HOSTIL
                for campo in ("nombre", "unidad", "ayuda"):
                    p[campo] = HOSTIL + p.get(campo, "")
        renguera = r["config"]["analiticas"]["renguera"]
        renguera["habilitada"] = True
        renguera["parametros"]["dias"] = HOSTIL
        renguera["personalizados"] = ["dias"]
        r["config"]["equipo"] = {"con_clave": True, "creada": HOSTIL}
        r["contacto"] = {"ultimo": r["ahora"], "equipo": HOSTIL, "modelo": HOSTIL, "ultimo_error": HOSTIL, "ultimo_error_en": HOSTIL}
        r["problema"] = HOSTIL
        return r

    def revisar(self, escenario: str, **datos) -> dict:
        """Corre el escenario (que termina con `foto()` y `console.log(JSON.stringify({ fotos }))`), revisa el HTML de cada foto y
        devuelve, por elemento, el texto que se ve."""
        textos = {}
        for foto in self.correr(escenario, **datos)["fotos"]:
            for id_, codigo in foto.items():
                lector = Revisor()
                lector.feed(codigo)
                lector.close()
                self.assertEqual(lector.problemas, [], f"{id_}: {lector.problemas}\n{codigo[:500]}")
                textos[id_] = textos.get(id_, "") + "".join(lector.texto)
        return textos

    def test_todo_lo_que_muestra_la_pantalla(self):
        renguera = {"habilitada": True, "dias": HOSTIL, "desde": HOSTIL, "pasadas": HOSTIL, "descartadas": HOSTIL,
                    "vacas_medidas": HOSTIL, "sin_identificar": HOSTIL, "a_revisar_total": HOSTIL,
                    "a_revisar": [{"vaca": HOSTIL, "marcadas": HOSTIL, "pasadas": HOSTIL, "maximo": HOSTIL, "ultimo": HOSTIL,
                                   "ultima_vez": HOSTIL}]}
        textos = self.revisar("await cargar(); foto(); console.log(JSON.stringify({ fotos }));", config=self.con_hostiles(),
                              renguera=renguera)
        for id_ in ("iaan-aviso", "iaan-equipo", "iaan-lista", "iaan-params-renguera", "iaan-renguera"):
            self.assertIn(HOSTIL, textos[id_], id_)                      # y se ve como texto: no se perdió

    def test_la_lista_vacia_con_los_dias_hostiles(self):
        vacia = {"habilitada": True, "dias": HOSTIL, "desde": "2026-12-06", "pasadas": 0, "descartadas": 0, "vacas_medidas": 0,
                 "sin_identificar": 0, "a_revisar": [], "a_revisar_total": 0}
        textos = self.revisar("await cargar(); foto(); console.log(JSON.stringify({ fotos }));", config=self.con_hostiles(),
                              renguera=vacia)
        self.assertIn(HOSTIL, textos["iaan-renguera"])

    def test_un_error_hostil_al_leer_las_vacas(self):
        textos = self.revisar("""
            servidor['GET /api/ia/renguera'] = () => { throw new Error(datos.hostil); };
            await cargar(); foto();
            console.log(JSON.stringify({ fotos }));
        """, config=self.con_hostiles(), hostil=HOSTIL)
        self.assertIn(HOSTIL, textos["iaan-renguera"])

    def test_una_clave_y_un_error_de_clave_hostiles(self):
        inicial = self.ver()
        generada = self.clave()                                   # la respuesta de verdad (trae también la configuración)…
        generada["clave"] = HOSTIL                                # …pero con una clave que no es una clave
        textos = self.revisar("""
            await cargar();
            tocar('generar-clave'); await respirar(); foto();
            servidor['POST /api/ia/clave'] = () => { throw new Error(datos.hostil); };
            tocar('generar-clave'); await respirar(); foto();
            console.log(JSON.stringify({ fotos }));
        """, config=inicial, clave=generada, hostil=HOSTIL)
        self.assertGreaterEqual(textos["iaan-equipo"].count(HOSTIL), 2)       # la clave y el error, los dos como texto

    def test_un_error_hostil_al_guardar(self):
        textos = self.revisar("""
            await cargar();
            tildar('renguera', true);
            servidor['POST /api/ia/config'] = () => { throw new Error(datos.hostil); };
            tocar('guardar'); await respirar(); foto();
            console.log(JSON.stringify({ fotos }));
        """, config=self.ver(), hostil=HOSTIL)
        self.assertIn(HOSTIL, textos["iaan-estado"])

    def test_el_revisor_ve_una_inyeccion_de_verdad(self):
        """Que la prueba tenga dientes: el mismo HTML sin escapar tiene que fallar."""
        for codigo in ('<td>' + HOSTIL + '</td>', '<div data-a="' + HOSTIL + '"></div>', '<a href="javascript:alert(1)">x</a>',
                       '<input onfocus="alert(1)">'):
            with self.subTest(codigo=codigo):
                lector = Revisor()
                lector.feed(codigo)
                lector.close()
                self.assertTrue(lector.problemas)


if __name__ == "__main__":
    unittest.main()
