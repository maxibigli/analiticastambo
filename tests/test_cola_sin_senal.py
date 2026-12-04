"""Cargas sin señal del check-list y de la bitácora: lo cargado no se pierde (viernes 04/12/2026).

Con la sesión vencida la carga pendiente se descartaba, y al volver la señal el check-list borraba lo que se estaba
contestando.

Además, en un celular compartido: lo que quedó sin enviar es de quien lo llenó y no sale con la sesión de otra persona.

Y con la memoria del celular llena: se avisa que no se pudo guardar y lo cargado queda en pantalla.

Se corre el JavaScript REAL de cada pantalla con Node, en un teléfono de mentira (pantalla, memoria y red).

    C:/Python314/python.exe -X utf8 -m unittest tests.test_cola_sin_senal -v
"""
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)

PANTALLAS = {"checklist.html": ("checklist_cola_v1", "/checklist/"), "bitacora.html": ("bitacora_cola_v1", "/bitacora/")}
VISITAS = "checklist_visitas_v1"
CLAVES = {**{pagina: clave for pagina, (clave, _) in PANTALLAS.items()}, "checklist_lugar.html": VISITAS}
# Lo que el servidor escribe en cada pantalla: quién tiene la sesión abierta y, en la de un lugar, su código.
DEL_SERVIDOR = {"{{ tambo | tojson }}": '"ponderosa"', "{{ usuario | tojson }}": '"ana"', "{{ codigo | tojson }}": '"cod-1"'}

TELEFONO = r"""
globalThis.window = globalThis;
const oyentes = {};
globalThis.addEventListener = (tipo, f) => (oyentes[tipo] = oyentes[tipo] || []).push(f);
globalThis.scrollTo = () => {};
globalThis.setInterval = () => 0;
globalThis.location = { pathname: '/checklist/p/cod-1' };
globalThis.alert = () => {};
const memoria = new Map();
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
  getItem: k => memoria.has(k) ? memoria.get(k) : null, setItem: (k, v) => memoria.set(k, String(v)) } });

function elemento(dataset = {}) {
  return { innerHTML: '', textContent: '', value: '', hidden: false, disabled: false, dataset, oyentes: {},
    addEventListener(tipo, f) { (this.oyentes[tipo] = this.oyentes[tipo] || []).push(f); },
    setAttribute() {}, click() {}, closest() { return null; },
    querySelector() { return elemento(); }, querySelectorAll() { return []; } };
}
const porSelector = {};
const pastillasDeSesion = [1, 2, 3].map(n => elemento({ sesion: String(n) }));
const pastillasDeMomento = ['sesion', 'diario', 'semanal'].map(m => elemento({ momento: m }));
globalThis.document = {
  querySelector: s => porSelector[s] || (porSelector[s] = elemento()),
  querySelectorAll: s => s === '#sesiones .pastilla' ? pastillasDeSesion : s === '#momentos .pastilla' ? pastillasDeMomento : [],
  getElementById: id => document.querySelector('#' + id),
  addEventListener() {},
};
const ver = s => document.querySelector(s);
const texto = s => ver(s).innerHTML + ver(s).textContent;

// La red. `servidor` decide qué contesta cada envío: {status, cuerpo} o 'sin red'.
let sinRed = false;
let hechasHoy = [];
const envios = [];
let servidor = () => ({ status: 200, cuerpo: { id: 1 } });
const contesta = (status, cuerpo) => ({ ok: status >= 200 && status < 300, status,
  json: async () => { if (cuerpo === undefined) throw new SyntaxError('no es JSON'); return cuerpo; } });
globalThis.fetch = async (url, opciones = {}) => {
  if (String(url).startsWith('data:')) return { blob: async () => new Blob(['x'], { type: 'image/jpeg' }) };
  if (sinRed) throw new TypeError('Failed to fetch');
  if (opciones.method === 'POST') {
    const datos = JSON.parse(opciones.body.get('datos'));
    envios.push(datos.offline_id);
    const r = await servidor(datos);
    if (r === 'sin red') throw new TypeError('Failed to fetch');
    return contesta(r.status, r.cuerpo);
  }
  if (url.includes('/api/checklist/plantilla')) {
    return contesta(200, { items: [{ id: 7, sector: 'Sala', tarea: 'Vacío' }], hechas_hoy: hechasHoy, lugares_hoy: [], fecha: '2026-12-04' });
  }
  return contesta(200, url.includes('/api/vigilat/') ? { avisos: [] } : []);
};
const asentar = async () => { for (let i = 0; i < 30; i++) await new Promise(r => setImmediate(r)); };
const volvioLaSenal = async () => { (oyentes.online || []).forEach(f => f()); await asentar(); };
const carga = id => ({ datos: { offline_id: id }, fotos: [] });
const cargaDe = (id, autor) => ({ datos: { offline_id: id, autor }, fotos: [] });
const ids = clave => JSON.parse(localStorage.getItem(clave) || '[]').map(c => c.datos.offline_id);
const tocarGuardar = async () => { await ver('#guardar').oyentes.click[0](); await asentar(); };
"""


def leer(*partes) -> str:
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


def guion(pagina: str) -> str:
    """El JavaScript de la pantalla: la cola de visitas si la usa y su propio <script>, sin la sintaxis de Jinja."""
    html = leer("templates", pagina)
    partes = [leer("static", "js", "checklist_visitas.js")] if "checklist_visitas.js" in html else []
    propio = re.findall(r"<script>\n(.*?)</script>", html, re.S)[-1]
    for marca, valor in DEL_SERVIDOR.items():
        propio = propio.replace(marca, valor)
    assert "{{" not in propio and "{%" not in propio, "quedó sintaxis de Jinja sin reemplazar"
    return "\n".join(partes + [propio])


def correr(pagina: str, pasos: str):
    """Abre la pantalla, corre `pasos` (que termina devolviendo algo con `return`) y devuelve eso."""
    clave = CLAVES[pagina]
    codigo = (TELEFONO + guion(pagina) + f"\nconst CLAVE = '{clave}';\n"
              "(async () => {\nawait asentar();\n" + pasos + "\n})().then(r => console.log(JSON.stringify(r)));\n")
    r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


def mandar_pendiente(pagina: str, respuesta: str) -> dict:
    """Hay una carga pendiente («A»), vuelve la señal y el servidor contesta `respuesta`."""
    return correr(pagina, "localStorage.setItem(CLAVE, JSON.stringify([carga('A')]));\n"
                          f"servidor = () => ({respuesta});\n"
                          "await volvioLaSenal();\n"
                          "return { cola: ids(CLAVE), aviso: texto('#pendientes-aviso') };")


SESION_VENCIDA = "{ status: 401, cuerpo: { error: 'No autenticado' } }"


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de las pantallas")
class TestLaColaNoPierdeNada(unittest.TestCase):
    def test_con_la_sesion_vencida_la_pendiente_se_guarda_y_se_pide_entrar(self):
        for pagina, (_, vuelve) in PANTALLAS.items():
            with self.subTest(pagina=pagina):
                r = mandar_pendiente(pagina, SESION_VENCIDA)
                self.assertEqual(r["cola"], ["A"])
                self.assertIn("sesión venció", r["aviso"])
                self.assertIn(f'href="/login?siguiente={vuelve}"', r["aviso"])
                self.assertNotIn("Se descartaron", r["aviso"])

    def test_lo_que_el_servidor_rechaza_por_mal_armado_se_descarta_avisando(self):
        for pagina in PANTALLAS:
            for estado in (400, 413):
                with self.subTest(pagina=pagina, estado=estado):
                    r = mandar_pendiente(pagina, f"{{ status: {estado}, cuerpo: {{ error: 'No va' }} }}")
                    self.assertEqual(r["cola"], [])
                    self.assertIn("Se descartaron: No va", r["aviso"])

    def test_si_no_se_pudo_mandar_queda_pendiente(self):
        casos = {"sin red": "'sin red'", "servidor caído": "{ status: 500 }", "bloqueo del túnel": "{ status: 403 }",
                 "portal del wifi, que contesta 200 con otra cosa": "{ status: 200 }"}
        for pagina in PANTALLAS:
            for nombre, respuesta in casos.items():
                with self.subTest(pagina=pagina, caso=nombre):
                    self.assertEqual(mandar_pendiente(pagina, respuesta)["cola"], ["A"])

    def test_lo_enviado_sale_de_la_cola(self):
        for pagina in PANTALLAS:
            with self.subTest(pagina=pagina):
                self.assertEqual(mandar_pendiente(pagina, "{ status: 200, cuerpo: { id: 5 } }"), {"cola": [], "aviso": ""})

    # «A» tarda en subir (las fotos, con poca señal); `soltar()` la termina.
    A_TARDA = ("const sueltas = [];\n"
               "const soltar = async () => { sueltas.forEach(f => f()); await asentar(); };\n"
               "servidor = d => d.offline_id !== 'A' ? 'sin red'\n"
               "  : new Promise(r => sueltas.push(() => r({ status: 200, cuerpo: { id: 1 } })));\n"
               "localStorage.setItem(CLAVE, JSON.stringify([carga('A')]));\n"
               "await volvioLaSenal();\n")

    def test_lo_que_se_encola_mientras_se_manda_no_se_pierde(self):
        pasos = self.A_TARDA + "await encolar(carga('B'));\nawait soltar();\nreturn ids(CLAVE);"
        for pagina in PANTALLAS:
            with self.subTest(pagina=pagina):
                self.assertEqual(correr(pagina, pasos), ["B"])

    def test_si_la_senal_va_y_viene_no_se_manda_dos_veces(self):
        pasos = self.A_TARDA + "await volvioLaSenal();\nawait soltar();\nreturn envios;"
        for pagina in PANTALLAS:
            with self.subTest(pagina=pagina):
                self.assertEqual(correr(pagina, pasos), ["A"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de las pantallas")
class TestGuardarConLaSesionVencida(unittest.TestCase):
    PASOS = ("servidor = () => (" + SESION_VENCIDA + ");\n"
             "await tocarGuardar();\n"
             "return { cola: JSON.parse(localStorage.getItem(CLAVE) || '[]'), mensaje: texto('#mensaje'),\n"
             "         aviso: texto('#pendientes-aviso') };")

    def revisar(self, r: dict, vuelve: str):
        self.assertEqual(len(r["cola"]), 1)
        for donde in ("mensaje", "aviso"):
            self.assertIn("sesión venció", r[donde])
            self.assertIn(f'href="/login?siguiente={vuelve}"', r[donde])

    def test_el_check_list_queda_guardado_en_el_celular(self):
        r = correr("checklist.html", "sesion = 2; respuestas.set(7, { estado: 'ok' });\n" + self.PASOS)
        self.revisar(r, "/checklist/")
        self.assertEqual(r["cola"][0]["datos"]["respuestas"], [{"item_id": 7, "estado": "ok", "comentario": None}])

    def test_el_registro_de_la_bitacora_queda_guardado_en_el_celular(self):
        r = correr("bitacora.html", "ver('#sector').value = 'Rotativa'; ver('#descripcion').value = 'Manguera rota';\n"
                   + self.PASOS)
        self.revisar(r, "/bitacora/")
        self.assertEqual(r["cola"][0]["datos"]["descripcion"], "Manguera rota")


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de las pantallas")
class TestVuelveLaSenalEnElCheckList(unittest.TestCase):
    def test_no_se_borra_lo_que_se_esta_contestando(self):
        r = correr("checklist.html",
                   "respuestas.set(7, { estado: 'no', comentario: 'pierde vacío', fotos: [] });\n"
                   "ver('#lista').innerHTML = 'lo que está en pantalla';\n"
                   "hechasHoy = [{ momento: 'sesion', sesion: 1 }];\n"
                   "localStorage.setItem(CLAVE, JSON.stringify([carga('A')]));\n"
                   "await volvioLaSenal();\n"
                   "return { cola: ids(CLAVE), respuesta: respuestas.get(7) || null, lista: ver('#lista').innerHTML,\n"
                   "         primerOrdeneHecho: pastillasDeSesion[0].dataset.hecha };")
        self.assertEqual(r["cola"], [])
        self.assertEqual(r["respuesta"], {"estado": "no", "comentario": "pierde vacío", "fotos": []})
        self.assertEqual(r["lista"], "lo que está en pantalla")      # ni se redibuja: no se cierra el teclado
        self.assertEqual(r["primerOrdeneHecho"], "1")                # pero el ✓ de lo que se mandó aparece

    def test_la_lista_que_habia_quedado_vacia_sin_senal_vuelve_sola(self):
        r = correr("checklist.html",
                   "sinRed = true; sesion = 1; respuestas.set(7, { estado: 'ok' });\n"
                   "await tocarGuardar();\n"
                   "const antes = ver('#lista').innerHTML, pie = ver('#estado').textContent;\n"
                   "sinRed = false;\n"
                   "await volvioLaSenal();\n"
                   "return { antes, pie, despues: ver('#lista').innerHTML, cola: ids(CLAVE) };")
        self.assertEqual(r["antes"], "")
        self.assertEqual(r["pie"], "")                              # sin lista no dice «1 de 1 respondidas»
        self.assertIn('data-item="7"', r["despues"])
        self.assertEqual(r["cola"], [])

    def test_las_visitas_pendientes_con_la_sesion_vencida_piden_entrar(self):
        r = correr("checklist.html",
                   "localStorage.setItem('checklist_visitas_v1', JSON.stringify([carga('V')]));\n"
                   "servidor = () => (" + SESION_VENCIDA + ");\n"
                   "await volvioLaSenal();\n"
                   "return { visitas: ids('checklist_visitas_v1'), aviso: texto('#pendientes-aviso') };")
        self.assertEqual(r["visitas"], ["V"])
        self.assertIn('href="/login?siguiente=/checklist/"', r["aviso"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de las pantallas")
class TestCelularCompartido(unittest.TestCase):
    """La sesión abierta es de «ana». Lo que dejó «beto» sin enviar quedaría anotado a nombre de ana si saliera."""

    DE_OTRA_SESION = "{ status: 409, cuerpo: { de_otro: true, error: 'La llenó otra persona' } }"

    def volver_la_senal(self, pagina: str, colas: dict, antes: str = "") -> dict:
        """`colas`: {clave: [expresiones JS con cada carga pendiente]}."""
        pasos = "".join(f"localStorage.setItem('{k}', JSON.stringify([{', '.join(v)}]));\n" for k, v in colas.items())
        claves = ", ".join(f"'{k}': ids('{k}')" for k in colas)
        return correr(pagina, pasos + antes + "await volvioLaSenal();\n"
                      f"return {{ envios, colas: {{ {claves} }}, aviso: texto('#pendientes-aviso') }};")

    def test_lo_de_otra_persona_no_sale_y_se_dice_quien_tiene_que_entrar(self):
        for pagina, clave in CLAVES.items():
            with self.subTest(pagina=pagina):
                r = self.volver_la_senal(pagina, {clave: ["cargaDe('B', 'beto')"]})
                self.assertEqual(r["envios"], [])
                self.assertEqual(r["colas"][clave], ["B"])
                self.assertIn("beto tiene", r["aviso"])
                self.assertIn("entre con su usuario", r["aviso"])
                self.assertNotIn("vuelva la señal", r["aviso"])
                self.assertNotIn("cuando se pueda", r["aviso"])

    def test_lo_propio_y_lo_guardado_sin_autor_salen_como_siempre(self):
        for pagina, clave in CLAVES.items():
            with self.subTest(pagina=pagina):
                r = self.volver_la_senal(pagina, {clave: ["carga('VIEJA')", "cargaDe('B', 'beto')", "cargaDe('A', 'ana')"]})
                self.assertEqual(r["envios"], ["VIEJA", "A"])
                self.assertEqual(r["colas"][clave], ["B"])

    def test_el_check_list_junta_cargas_y_visitas_de_cada_persona(self):
        r = self.volver_la_senal("checklist.html", {
            "checklist_cola_v1": ["cargaDe('B1', 'beto')", "cargaDe('C1', 'carla')"],
            VISITAS: ["cargaDe('B2', 'beto')", "cargaDe('A', 'ana')"]})
        self.assertEqual(r["envios"], ["A"])
        self.assertEqual(r["colas"], {"checklist_cola_v1": ["B1", "C1"], VISITAS: ["B2"]})
        self.assertIn("beto tiene sin enviar en este celular: 1 carga(s) y 1 visita(s)", r["aviso"])
        self.assertIn("carla tiene sin enviar en este celular: 1 carga(s).", r["aviso"])

    def test_el_nombre_no_se_interpreta_como_html(self):
        for pagina, (clave, _) in PANTALLAS.items():
            with self.subTest(pagina=pagina):
                r = self.volver_la_senal(pagina, {clave: ["cargaDe('B', '<img src=x>')"]})
                self.assertNotIn("<img", r["aviso"])
                self.assertIn("&lt;img", r["aviso"])

    def test_si_la_sesion_ya_es_de_otra_persona_queda_guardada(self):
        """Una pantalla de ana que quedó abierta mientras entró otra persona: el servidor contesta 409."""
        for pagina, clave in CLAVES.items():
            with self.subTest(pagina=pagina):
                r = self.volver_la_senal(pagina, {clave: ["cargaDe('A', 'ana')"]},
                                         antes=f"servidor = () => ({self.DE_OTRA_SESION});\n")
                self.assertEqual(r["colas"][clave], ["A"])
                self.assertIn("ana tiene", r["aviso"])
                self.assertNotIn("Se descartaron", r["aviso"])
                self.assertNotIn("vuelva la señal", r["aviso"])

    # Dejar la pantalla lista para tocar «Guardar».
    LLENAR = {"checklist.html": "sesion = 2; respuestas.set(7, { estado: 'ok' });\n",
              "bitacora.html": "ver('#sector').value = 'Rotativa'; ver('#descripcion').value = 'Manguera rota';\n",
              "checklist_lugar.html": "fotos = [{ dataUrl: 'data:image/jpeg;base64,eA==', tomada: new Date() }];\n"
                                      "respuestas.set('general', { estado: 'ok' });\n"}

    def guardar(self, pagina: str, respuesta: str) -> dict:
        return correr(pagina, self.LLENAR[pagina] + f"servidor = () => ({respuesta});\nawait tocarGuardar();\n"
                      "return { cola: JSON.parse(localStorage.getItem(CLAVE) || '[]'), mensaje: texto('#mensaje') };")

    def test_lo_que_se_carga_queda_anotado_a_nombre_de_quien_lo_lleno(self):
        for pagina in CLAVES:
            with self.subTest(pagina=pagina):
                r = self.guardar(pagina, "'sin red'")
                self.assertEqual([c["datos"].get("autor") for c in r["cola"]], ["ana"])

    def test_al_guardar_con_la_sesion_de_otra_persona_no_dice_que_falta_senal(self):
        for pagina in CLAVES:
            with self.subTest(pagina=pagina):
                r = self.guardar(pagina, self.DE_OTRA_SESION)
                self.assertEqual(len(r["cola"]), 1)
                self.assertIn("otra persona", r["mensaje"])
                self.assertIn("ana vuelva a entrar", r["mensaje"].replace("</a>", ""))
                self.assertNotIn("señal", r["mensaje"])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de las pantallas")
class TestCelularSinLugar(unittest.TestCase):
    """La memoria del celular está llena: lo nuevo no entra en la cola y lo cargado solo está en la pantalla."""

    FOTO = "{ dataUrl: 'data:image/jpeg;base64,eA==', tomada: new Date(2026, 11, 4, 8, 10) }"
    LLENAR = {"checklist.html": f"sesion = 2; respuestas.set(7, {{ estado: 'ok', fotos: [{FOTO}] }});\n"
                                "ver('#lista').innerHTML = 'lo que está en pantalla';\n",
              "bitacora.html": "ver('#sector').value = 'Rotativa'; ver('#descripcion').value = 'Manguera rota';\n"
                               f"fotos = [{FOTO}];\n",
              "checklist_lugar.html": f"respuestas.set('general', {{ estado: 'ok' }}); fotos = [{FOTO}];\n"}
    EN_PANTALLA = {"checklist.html": "JSON.stringify([sesion, respuestas.get(7), ver('#lista').innerHTML])",
                   "bitacora.html": "JSON.stringify([ver('#sector').value, ver('#descripcion').value, fotos])",
                   "checklist_lugar.html": "JSON.stringify([respuestas.get('general'), fotos])"}
    # Cómo nombra cada pantalla lo que no entró y su botón, adónde manda a entrar y qué dice cuando por fin sale.
    PANTALLA = {"checklist.html": ("guardarla", "«Guardar»", "/checklist/", "Guardado"),
                "bitacora.html": ("guardarlo", "«Guardar registro»", "/bitacora/", "Guardado"),
                "checklist_lugar.html": ("guardarla", "«Registrar visita»", "%2Fchecklist%2Fp%2Fcod-1",
                                         "Visita registrada")}
    NO_SALE = {"sin señal": "'sin red'", "sesión vencida": SESION_VENCIDA,
               "sesión de otra persona": TestCelularCompartido.DE_OTRA_SESION}
    # Si falta señal se espera. Si es la sesión hay que entrar en OTRA pestaña: en esta se perdería lo cargado.
    AVISO = {
        "sin señal": "No se pudo mandar y el celular no tiene lugar para {0}: no cierres esta pantalla y volvé a tocar "
                     "{1} cuando haya señal.",
        "sesión vencida": "La sesión venció y el celular no tiene lugar para {0}: no cierres esta pantalla. Entrá de "
                          "nuevo en otra pestaña, volvé acá y tocá {1}.",
        "sesión de otra persona": "La sesión abierta ahora es de otra persona y el celular no tiene lugar para {0}: no "
                                  "cierres esta pantalla. Cuando ana vuelva a entrar en otra pestaña, tocá {1} acá.",
    }

    @staticmethod
    def lleno(autor: str = "beto") -> str:
        """Una pendiente de `autor` ocupa el lugar. Como en una cuota llena, una clave solo se puede reescribir con algo
        que no ocupe más que lo que ya tenía."""
        return (f"localStorage.setItem(CLAVE, JSON.stringify([cargaDe('B', '{autor}')]));\n"
                "localStorage.setItem = (k, v) => {\n"
                "  if (String(v).length > (memoria.get(k) || '').length) throw new DOMException('lleno', 'QuotaExceededError');\n"
                "  memoria.set(k, String(v));\n"
                "};\n")

    def test_avisa_que_no_hay_lugar_y_no_borra_lo_cargado(self):
        for pagina, (guardar, boton, vuelve, _) in self.PANTALLA.items():
            for motivo, respuesta in self.NO_SALE.items():
                with self.subTest(pagina=pagina, motivo=motivo):
                    en_pantalla = self.EN_PANTALLA[pagina]
                    r = correr(pagina, self.LLENAR[pagina] + self.lleno() + f"const antes = {en_pantalla};\n"
                               f"servidor = () => ({respuesta});\n"
                               "let rechazo = null;\n"
                               "try { await tocarGuardar(); } catch (e) { rechazo = e.name; }\n"
                               f"return {{ rechazo, antes, despues: {en_pantalla}, mensaje: ver('#mensaje').innerHTML,\n"
                               "         trabado: ver('#guardar').disabled, cola: ids(CLAVE) };")
                    self.assertEqual((r["rechazo"], r["trabado"], r["cola"]), (None, False, ["B"]))
                    self.assertEqual(r["despues"], r["antes"])
                    self.assertTrue(r["mensaje"].startswith('<div class="aviso err">'), r["mensaje"])
                    self.assertEqual(re.sub(r"<[^>]+>", "", r["mensaje"]), self.AVISO[motivo].format(guardar, boton))
                    otra_pestana = f'<a href="/login?siguiente={vuelve}" target="_blank" rel="noopener">'
                    self.assertEqual(re.findall(r"<a [^>]*>", r["mensaje"]),
                                     [] if motivo == "sin señal" else [otra_pestana])

    def test_resuelto_lo_que_pasaba_el_mismo_boton_lo_manda(self):
        for pagina, (_, _, _, listo) in self.PANTALLA.items():
            for motivo, respuesta in self.NO_SALE.items():
                with self.subTest(pagina=pagina, motivo=motivo):
                    r = correr(pagina, self.LLENAR[pagina] + self.lleno() + f"servidor = () => ({respuesta});\n"
                               "await tocarGuardar().catch(() => {});\n"
                               "const trabado = ver('#guardar').disabled;\n"
                               "servidor = () => ({ status: 200, cuerpo: { id: 1 } });\n"
                               "envios.length = 0;\n"
                               "await tocarGuardar();\n"
                               "return { trabado, envios: envios.length, mensaje: texto('#mensaje'), cola: ids(CLAVE) };")
                    self.assertFalse(r["trabado"])      # con el botón trabado no habría segundo toque
                    self.assertEqual((r["envios"], r["cola"]), (1, ["B"]))
                    self.assertIn(listo, r["mensaje"])

    def test_salir_de_la_pantalla_pide_confirmacion_mientras_haya_algo_sin_guardar(self):
        """Por si el enlace no abre otra pestaña (hay navegadores que no pueden), o se recarga o se toca «Salir»."""
        for pagina in CLAVES:
            with self.subTest(pagina=pagina):
                r = correr(pagina, "const frena = () => { let f = false; (oyentes.beforeunload || []).forEach(o => "
                           "o({ preventDefault() { f = true; } })); return f; };\n"
                           + self.LLENAR[pagina] + self.lleno() + "const antes = frena();\n"
                           f"servidor = () => ({SESION_VENCIDA});\n"
                           "await tocarGuardar();\n"
                           "const sinGuardar = frena();\n"
                           "servidor = () => ({ status: 200, cuerpo: { id: 1 } });\n"
                           "await tocarGuardar();\n"
                           "return { antes, sinGuardar, despues: frena() };")
                self.assertEqual(r, {"antes": False, "sinGuardar": True, "despues": False})

    def test_con_pendientes_propias_el_otro_enlace_para_entrar_tampoco_saca_de_la_pantalla(self):
        """El aviso de arriba también ofrece entrar. Mientras haya algo sin guardar, tiene que ser en otra pestaña."""
        for pagina in PANTALLAS:
            with self.subTest(pagina=pagina):
                r = correr(pagina, self.LLENAR[pagina] + self.lleno("ana") + f"servidor = () => ({SESION_VENCIDA});\n"
                           "await volvioLaSenal();\n"
                           "const antes = ver('#pendientes-aviso').innerHTML;\n"
                           "await tocarGuardar();\n"
                           "const sinLugar = ver('#pendientes-aviso').innerHTML;\n"
                           "servidor = () => ({ status: 200, cuerpo: { id: 1 } });\n"
                           "memoria.set(CLAVE, '[]');      // la otra pestaña, al abrirse, mandó lo pendiente\n"
                           "await tocarGuardar();\n"
                           "return { antes, sinLugar, despues: ver('#pendientes-aviso').innerHTML };")
                self.assertIn("<a href=", r["antes"])
                self.assertNotIn("_blank", r["antes"])          # sin nada que perder, como siempre
                self.assertIn('target="_blank"', r["sinLugar"])
                self.assertEqual(r["despues"], "")              # y no queda diciendo que la sesión venció


class TestElEnlaceSeLee(unittest.TestCase):
    def test_el_enlace_de_los_avisos_no_queda_en_azul_sobre_oscuro(self):
        for pagina in ("checklist.html", "bitacora.html", "checklist_lugar.html"):
            with self.subTest(pagina=pagina):
                self.assertRegex(leer("templates", pagina), r"\.aviso a \{[^}]*color:")


if __name__ == "__main__":
    unittest.main()
