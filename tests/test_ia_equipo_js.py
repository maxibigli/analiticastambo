"""Lo que hace la tarjeta de ⚙ Configuración › 🧠 IA › 🎥 Jetson y cámaras.

El JavaScript REAL de `templates/_ia_equipo.html` corre con Node sobre un DOM que se parece a uno de verdad: un árbol de elementos que se
arma leyendo el HTML que escribe la pantalla (lo que está adentro de un elemento deja de existir cuando se lo vuelve a escribir, un botón
con `disabled` no se puede pulsar, los eventos suben por los padres, el foco se pierde si el elemento se cambia por otro). Lo que hace el
usuario (tocar, escribir, elegir, tildar) se busca en ESE HTML: un `data-*` mal escrito en la plantilla hace fallar la prueba en vez de
pasar de largo. La zona horaria es la de Argentina y `escHtml` es la de index.html.

Lo que «contesta el servidor» no está escrito a mano: sale de las rutas reales `/api/ia/equipo…`, con una Jetson de mentira detrás (un
servidor HTTP en 127.0.0.1 que revisa la firma). Y lo que la pantalla MANDA se vuelve a mandar después a las rutas reales: si el servidor
no lo acepta, la prueba falla. Al final hay una pasada de punta a punta con un servidor de LactIA de verdad.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_ia_equipo_js -v
"""
import pagina_web
import io
import datetime
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from unittest import mock

import app
import ia_analiticas
import ia_equipo
import ia_identificacion as ident
from tests.test_ia_equipo import Jetson, camara
from tests.test_ia_equipo_api import JPEG, BaseEquipo, llave_de
from tests.test_ia_identificacion_api import BaseIdentificacion
from tests.test_ia_js import HOSTIL, NODE, Revisor, del_index, es_segura, interpolaciones

TAMBO = "lamartina_local"
OTRO = "san_jose"
NOMBRES = {TAMBO: "Tambo Uno", OTRO: "Tambo Dos"}
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ESC_HTML = del_index(r"function escHtml\(s\) \{.*?\n\}")

# ---------------------------------------------------------------------------------------------------------------- el mundo de Node
MUNDO = r"""
process.env.TZ = 'America/Argentina/Buenos_Aires';
const datos = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const problemas = [];                   // lo que el mundo de mentira no pudo hacer (una ruta que no conoce, un dato que falta): cada escenario lo dice al terminar

// ---- un DOM chico pero verdadero: un árbol de elementos que se arma leyendo el HTML que escribe la pantalla ----
const VACIOS = new Set(['input', 'img', 'br', 'hr', 'meta', 'link']);
const CRUDOS = new Set(['style', 'script']);
const ENTIDADES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0' };
const decodificar = s => s.replace(/&(?:#(\d+)|#x([0-9a-f]+)|(\w+));/gi,
  (m, d, h, n) => d ? String.fromCodePoint(Number(d)) : h ? String.fromCodePoint(parseInt(h, 16)) : (ENTIDADES[n] !== undefined ? ENTIDADES[n] : m));
const escTexto = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const escAttr = s => s.replace(/&/g, '&amp;').replace(/"/g, '&quot;');

let activo = null;                      // el elemento con el foco
const desplazamientos = [];             // los elementos a los que se hizo scrollIntoView
const escrituras = [];                  // cada HTML que la pantalla escribió: { id del elemento, html } (se revisa aparte con un lector de HTML independiente)

class Texto {
  constructor(texto) { this.texto = texto; this.padre = null; }
}

class Elemento {
  constructor(tag, atributos = {}) {
    this.tag = tag; this.atributos = atributos; this.hijos = []; this.padre = null; this.oyentes = {};
    this._valor = undefined; this._marcado = undefined;
  }
  get id() { return this.atributos.id || ''; }
  get dataset() {
    const d = {};
    for (const [k, v] of Object.entries(this.atributos)) if (k.startsWith('data-')) d[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = v;
    return d;
  }
  get innerHTML() { return this.hijos.map(serializar).join(''); }
  set innerHTML(v) { const html = String(v); escrituras.push({ id: this.id, html }); this.poner(parsear(html)); }
  get textContent() { return this.hijos.map(h => h instanceof Texto ? h.texto : h.textContent).join(''); }
  set textContent(v) { v = String(v); this.poner(v === '' ? [] : [new Texto(v)]); }
  poner(hijos) { this.hijos.forEach(h => { h.padre = null; }); this.hijos = hijos; hijos.forEach(h => { h.padre = this; }); }
  descendientes() {
    const r = [];
    const ir = e => e.hijos.forEach(h => { if (h instanceof Elemento) { r.push(h); ir(h); } });
    ir(this);
    return r;
  }
  get conectado() { let p = this; while (p.padre) p = p.padre; return p === pagina; }
  opciones() { return this.descendientes().filter(e => e.tag === 'option'); }
  valorDeOpcion() { return this.atributos.value !== undefined ? this.atributos.value : this.textContent; }
  // `value` y `checked` son propiedades: arrancan en lo que dice el HTML y cambian sin tocar el atributo (como en un navegador)
  get value() {
    if (this._valor !== undefined) return this._valor;
    if (this.tag === 'select') {
      const op = this.opciones();
      const elegida = op.find(o => 'selected' in o.atributos) || op[0];
      return elegida ? elegida.valorDeOpcion() : '';
    }
    return this.atributos.value !== undefined ? this.atributos.value : '';
  }
  set value(v) {
    v = String(v);
    if (this.tag === 'select' && !this.opciones().some(o => o.valorDeOpcion() === v)) v = '';
    this._valor = v;
  }
  get checked() { return this._marcado !== undefined ? this._marcado : 'checked' in this.atributos; }
  set checked(v) { this._marcado = !!v; }
  // `disabled` y `hidden` reflejan el atributo
  get disabled() { return 'disabled' in this.atributos; }
  set disabled(v) { if (v) this.atributos.disabled = ''; else delete this.atributos.disabled; }
  get hidden() { return 'hidden' in this.atributos; }
  set hidden(v) { if (v) this.atributos.hidden = ''; else delete this.atributos.hidden; }
  addEventListener(tipo, fn) { (this.oyentes[tipo] = this.oyentes[tipo] || []).push(fn); }
  closest(sel) {
    const m = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(sel);
    if (!m) throw new Error('selector que el DOM de mentira no sabe: ' + sel);
    for (let p = this; p instanceof Elemento; p = p.padre) if (m[1] in p.atributos && (m[2] === undefined || p.atributos[m[1]] === m[2])) return p;
    return null;
  }
  focus() { if (this.conectado) activo = this; }
  scrollIntoView() { desplazamientos.push(this.id); }
}

function serializar(n) {
  if (n instanceof Texto) return n.padre && CRUDOS.has(n.padre.tag) ? n.texto : escTexto(n.texto);
  const abrir = `<${n.tag}${Object.entries(n.atributos).map(([k, v]) => ` ${k}="${escAttr(v)}"`).join('')}>`;
  return VACIOS.has(n.tag) ? abrir : abrir + n.hijos.map(serializar).join('') + `</${n.tag}>`;
}

function parsear(html) {
  const raiz = new Elemento('#raiz');
  const n = html.length;
  let actual = raiz, i = 0;
  while (i < n) {
    if (html[i] === '<' && /[a-zA-Z]/.test(html[i + 1] || '')) {
      let j = i + 1;
      while (j < n && !/[\s\/>]/.test(html[j])) j++;
      const tag = html.slice(i + 1, j).toLowerCase();
      const atributos = {};
      let cerrada = false;
      while (j < n) {
        while (j < n && /\s/.test(html[j])) j++;
        if (html[j] === '>') { j++; break; }
        if (html[j] === '/') { j++; if (html[j] === '>') { j++; cerrada = true; break; } continue; }
        let k = j;
        while (k < n && !/[\s=>\/]/.test(html[k])) k++;
        if (k === j) { j++; continue; }
        const nombre = html.slice(j, k).toLowerCase();
        j = k;
        while (j < n && /\s/.test(html[j])) j++;
        let valor = '';
        if (html[j] === '=') {
          j++;
          while (j < n && /\s/.test(html[j])) j++;
          if (html[j] === '"' || html[j] === "'") {
            const q = html[j], f = html.indexOf(q, j + 1), fin = f < 0 ? n : f;
            valor = html.slice(j + 1, fin);
            j = fin + 1;
          } else {
            let f = j;
            while (f < n && !/[\s>]/.test(html[f])) f++;
            valor = html.slice(j, f);
            j = f;
          }
        }
        if (!(nombre in atributos)) atributos[nombre] = decodificar(valor);
      }
      const el = new Elemento(tag, atributos);
      el.padre = actual;
      actual.hijos.push(el);
      i = j;
      if (VACIOS.has(tag) || cerrada) continue;
      if (CRUDOS.has(tag)) {
        const cierre = html.toLowerCase().indexOf('</' + tag, i), fin = cierre < 0 ? n : cierre;
        if (fin > i) { const t = new Texto(html.slice(i, fin)); t.padre = el; el.hijos.push(t); }
        const gt = html.indexOf('>', fin);
        i = gt < 0 ? n : gt + 1;
        continue;
      }
      actual = el;
    } else if (html[i] === '<' && html[i + 1] === '/') {
      const gt = html.indexOf('>', i);
      const tag = html.slice(i + 2, gt < 0 ? n : gt).trim().toLowerCase();
      let p = actual;
      while (p !== raiz && p.tag !== tag) p = p.padre;
      if (p !== raiz) actual = p.padre;
      i = gt < 0 ? n : gt + 1;
    } else {
      let f = html.indexOf('<', i + 1);
      while (f >= 0 && !/[a-zA-Z\/]/.test(html[f + 1] || '')) f = html.indexOf('<', f + 1);
      if (f < 0) f = n;
      const t = new Texto(decodificar(html.slice(i, f)));
      t.padre = actual;
      actual.hijos.push(t);
      i = f;
    }
  }
  return raiz.hijos;
}

const pagina = new Elemento('body');
pagina.poner(parsear(datos.estatico + '<div id="iaan-equipo"></div>'));       // la tarjeta tal cual la manda el servidor + la de arriba, donde se genera la clave
const document = {
  getElementById: id => (id ? pagina.descendientes().find(e => e.atributos.id === id) : null) || null,
  get activeElement() { return activo && activo.conectado ? activo : pagina; },
};
const window = {};
let tamboActual = datos.tambo;
const tambosInfo = Object.fromEntries(Object.entries(datos.nombres || {}).map(([k, v]) => [k, { nombre: v }]));
const intervalos = [];
const setInterval = fn => intervalos.push(fn);

// ---- lo que ve el que mira y lo que hace el que usa la pantalla ----
const todos = () => pagina.descendientes();
// Un filtro es un objeto sobre lo que tiene el elemento: `id` (vacío = sin id), `tag` o cualquier `data-*` (`{ accion: 'guardar' }`, `{ k: '3', c: 'host' }`).
const cumple = (e, f) => Object.entries(f).every(([k, v]) => k === 'id' ? e.id === v : k === 'tag' ? e.tag === v : e.dataset[k] === v);
const como = f => typeof f === 'string' ? { accion: f } : f;
const buscar = f => {
  const r = todos().filter(e => cumple(e, como(f)));
  if (r.length !== 1) throw new Error(`se esperaba un solo elemento con ${JSON.stringify(f)} y hay ${r.length}`);
  return r[0];
};
const cuantos = f => todos().filter(e => cumple(e, como(f))).length;
const texto = id => { const e = document.getElementById(id); return e ? e.innerHTML : null; };       // el HTML de un elemento que existe
const plano = id => { const e = document.getElementById(id); return e ? e.textContent : null; };      // y el texto que se ve
const despachar = (el, tipo) => {
  const ev = { type: tipo, target: el, preventDefault() {}, stopPropagation() { this.parada = true; } };
  for (let p = el; p && !ev.parada; p = p.padre) (p.oyentes[tipo] || []).slice().forEach(fn => fn(ev));
};
const tocar = f => { const el = buscar(f); if (el.disabled) return false; el.focus(); despachar(el, 'click'); return true; };
const modificar = (f, cambiar) => {
  const el = buscar(f);
  if (el.disabled) throw new Error(`el campo ${JSON.stringify(f)} está deshabilitado`);
  el.focus();
  cambiar(el);
  despachar(el, 'input');
  despachar(el, 'change');
};
const escribir = (f, valor) => modificar(f, el => {
  if (el.tag !== 'input' || el.atributos.type === 'checkbox') throw new Error(`${JSON.stringify(f)} no es un campo de texto`);
  el.value = valor;
});
const elegir = (f, valor) => modificar(f, el => {
  if (el.tag !== 'select' || !el.opciones().some(o => o.valorDeOpcion() === String(valor))) throw new Error(`no hay una opción «${valor}» en ${JSON.stringify(f)}`);
  el.value = valor;
});
const tildar = (f, marcado) => modificar(f, el => {
  if (el.atributos.type !== 'checkbox') throw new Error(`${JSON.stringify(f)} no es una casilla`);
  el.checked = marcado;
});
const ks = () => todos().filter(e => /^iaeq-cam-\d+$/.test(e.id)).map(e => Number(e.id.slice(9)));      // el número de cada cámara que se ve
const dc = (k, c) => ({ k: String(k), c });                                                               // un campo de una cámara
const laClave = k => ({ id: 'iaeq-cam-clave-' + k });                                                     // el de su contraseña

const PERMITIDAS = new Set(['section', 'style', 'h2', 'h3', 'h4', 'div', 'span', 'b', 'code', 'label', 'input', 'select', 'option', 'button', 'img',
                            'table', 'thead', 'tbody', 'tr', 'th', 'td']);
const revisarArbol = () => {                // lo que no tendría que haber en ningún árbol que arma esta pantalla
  const mal = [];
  for (const e of todos()) {
    if (!PERMITIDAS.has(e.tag)) mal.push(`etiqueta inesperada <${e.tag}>`);
    for (const k of Object.keys(e.atributos)) if (k.startsWith('on')) mal.push(`atributo ${k} en <${e.tag}>`);
    if (e.tag === 'img' && !/^blob:/.test(e.atributos.src || '')) mal.push(`<img> con src ${e.atributos.src}`);
  }
  return mal;
};

const respirar = () => new Promise(listo => setImmediate(listo));
const hasta = async (cond, que) => {
  for (let i = 0; i < 1000; i++) { if (cond()) return; await new Promise(listo => setTimeout(listo, 5)); }
  throw new Error('no se cumplió: ' + que);
};
const cargar = async () => { window.cargarIaEquipo(); await respirar(); };
const pedidos = [];                         // lo que la pantalla pidió: { metodo, ruta, url, cuerpo }
const fetches = [];
const creados = [], revocados = [];         // las fotos: direcciones temporales creadas y liberadas
const URL = {
  createObjectURL: blob => { const url = `blob:https://lactia.ejemplo/${creados.length + 1}`; creados.push({ url, tipo: blob.type, tamano: blob.size }); return url; },
  revokeObjectURL: url => revocados.push(url),
};
const en = (ruta, metodo = 'GET') => pedidos.filter(p => p.ruta === ruta && p.metodo === metodo);
const resumen = () => pedidos.map(p => `${p.metodo} ${p.ruta}`);
const estado = () => plano('iaeq-estado');
const fotos = [];                           // lo que había en pantalla en cada momento: por elemento, su HTML y su texto
const foto = () => fotos.push(Object.fromEntries(todos().filter(e => e.id).map(e => [e.id, { html: e.innerHTML, texto: e.textContent }])));
const salida = x => console.log(JSON.stringify({ ...x, _problemas: problemas.concat(revisarArbol()) }));
"""

# El servidor de mentira: contesta lo que el escenario le dio (`equipo`, `guardado`, `probar`, `aplicado`, `rutas`) o lo que se le cambie adentro.
SERVIDOR_FALSO = r"""
const dato = nombre => {
  if (datos[nombre] === undefined) { const m = `el escenario no dio datos.${nombre}`; problemas.push(m); throw new Error(m); }
  return datos[nombre];
};
const rutas = {                             // 'METODO /ruta' -> una función que contesta (o tira un Error)
  'GET /api/ia/equipo': () => dato('equipo'),
  'POST /api/ia/equipo': () => dato('guardado'),
  'POST /api/ia/equipo/probar': () => dato('probar'),
  'POST /api/ia/equipo/aplicar': () => dato('aplicado'),
};
for (const [clave, valor] of Object.entries(datos.rutas || {})) {            // lo que el escenario declara pisa lo de fábrica
  rutas[clave] = () => { if (valor && valor.__error__ !== undefined) throw new Error(valor.__error__); return valor; };
}
const responder = (clave, valor) => { rutas[clave] = () => valor; };
const fallar = (clave, mensaje) => { rutas[clave] = () => { throw new Error(mensaje); }; };
const colgados = [], retener = new Set();   // pedidos que se quedan esperando hasta que el escenario los suelta
const clonar = v => v === undefined ? undefined : JSON.parse(JSON.stringify(v));
const pedirJSON = (url, opts) => {
  const metodo = (opts && opts.method) || 'GET', ruta = url.split('?')[0], clave = `${metodo} ${ruta}`;
  const pedido = { metodo, ruta, url, cuerpo: opts && opts.body ? JSON.parse(opts.body) : null, cabeceras: (opts && opts.headers) || null };
  pedidos.push(pedido);
  const contestar = explicita => {
    if (explicita !== undefined) return clonar(explicita);
    const f = rutas[clave];
    if (!f) { const m = `el servidor de mentira no conoce ${clave}`; problemas.push(m); throw new Error(m); }
    return clonar(f(pedido));
  };
  if (retener.has(clave)) return new Promise((ok, mal) => colgados.push({ pedido, soltar(explicita) { try { ok(contestar(explicita)); } catch (e) { mal(e); } } }));
  return new Promise((ok, mal) => { try { ok(contestar()); } catch (e) { mal(e); } });
};
// La foto de una cámara viene como imagen: no pasa por pedirJSON.
let respuestaFoto = () => ({ ok: true, status: 200, blob: async () => ({ type: 'image/jpeg', size: 1352 }) });
const fetch = async url => { fetches.push(url); return respuestaFoto(url); };
"""

# El servidor de verdad: `pedirJSON` y `fetch` le hablan a LactIA por HTTP, con la sesión del administrador.
SERVIDOR_REAL = r"""
const pedirJSON = async (url, opts) => {
  const registro = { metodo: (opts && opts.method) || 'GET', ruta: url.split('?')[0], url, cuerpo: opts && opts.body ? JSON.parse(opts.body) : null };
  pedidos.push(registro);
  const r = await globalThis.fetch(datos.base + url, { ...(opts || {}), headers: { Cookie: datos.cookie, ...((opts && opts.headers) || {}) } });
  registro.codigo = r.status;
  const j = await r.json().catch(() => ({ error: `Respuesta inválida del servidor (código ${r.status})` }));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
};
const fetch = async url => {
  const r = await globalThis.fetch(datos.base + url, { headers: { Cookie: datos.cookie } });
  fetches.push({ url, codigo: r.status });
  return r;
};
"""

# Después de la plantilla: la solapa «🧠 IA» queda abierta (la tarjeta viene oculta de fábrica) salvo que el escenario pida lo contrario.
ARRANQUE = "document.getElementById('config-ia-equipo-card').hidden = !!datos.oculta;"


def plantilla() -> str:
    with open(os.path.join(RAIZ, "templates", "_ia_equipo.html"), encoding="utf-8") as f:
        return f.read()


def guion() -> str:
    return re.search(r"<script>(.*)</script>", plantilla(), re.S).group(1)


def estatico() -> str:
    """El HTML fijo de la tarjeta (todo lo que hay antes del guion), tal cual lo manda el servidor."""
    return re.search(r"\{% raw %\}(.*?)<script>", plantilla(), re.S).group(1)


def armar(servidor: str, escenario: str) -> str:
    return "\n".join([MUNDO, servidor, ESC_HTML, guion(), ARRANQUE, "(async () => {", escenario,
                      "})().catch(e => { console.error(e); process.exit(1); });"])


# ---------------------------------------------------------------------------------------------------------------- lectores de HTML
class Formulario(HTMLParser):
    """Los campos del HTML que armó la pantalla, como los vería un navegador: qué dice cada uno y qué tiene elegido."""

    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.controles, self._select = [], None
        self.feed(html or "")
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("input", "button"):
            self.controles.append({"tag": tag, **a, "marcado": "checked" in a, "apagado": "disabled" in a})
        elif tag == "select":
            self._select = {"tag": "select", **a, "opciones": []}
            self.controles.append(self._select)
        elif tag == "option" and self._select is not None:
            self._select["opciones"].append({"value": a.get("value", ""), "elegida": "selected" in a, "texto": ""})

    def handle_endtag(self, tag):
        if tag == "select":
            self._select = None

    def handle_data(self, dato):
        if self._select is not None and self._select["opciones"]:
            self._select["opciones"][-1]["texto"] += dato

    def todos(self, **filtro) -> list:
        return [c for c in self.controles if all(c.get(k.replace("_", "-")) == v for k, v in filtro.items())]

    def uno(self, **filtro) -> dict:
        encontrados = self.todos(**filtro)
        if len(encontrados) != 1:
            raise AssertionError(f"se esperaba un solo control con {filtro} y hay {len(encontrados)}")
        return encontrados[0]

    def valor(self, **filtro):
        c = self.uno(**filtro)
        if c["tag"] == "select":                      # sin ninguna elegida, el navegador muestra la primera
            elegidas = [o["value"] for o in c["opciones"] if o["elegida"]] or [o["value"] for o in c["opciones"][:1]]
            return elegidas[0] if elegidas else ""
        if c.get("type") == "checkbox":
            return c["marcado"]
        return c.get("value", "")


class SoloTexto(HTMLParser):
    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.partes = []
        self.feed(html or "")
        self.close()

    def handle_data(self, dato):
        if dato.strip():
            self.partes.append(" ".join(dato.split()))

    @property
    def texto(self) -> str:
        return " ".join(self.partes)


def solo_texto(html: str) -> str:
    return SoloTexto(html).texto


class RevisorEquipo(Revisor):
    PERMITIDAS = Revisor.PERMITIDAS | {"select", "option", "img", "h4"}


# Lo que cuenta la Jetson cuando todo anda: la misma forma que `ia_equipo.limpiar_estado`.
ESTADO = {
    "motor": {"version": "0.2.0", "equipo": "jetson-1", "tambo": TAMBO, "inicio": "2026-12-13T22:40:00", "hora": "2026-12-14T01:30:00+00:00"},
    "sistema": {"host": "lactia-vision-01", "so": "Ubuntu 24.04.5 LTS", "kernel": "6.8.12-tegra", "jetpack": "7.2.2-b56 (L4T R39.2.2)",
                "modo_energia": "MAXN_SUPER", "encendido_hace_s": 5400, "temperatura_c": 51.2, "memoria_total_mb": 7600, "memoria_libre_mb": 6200,
                "disco_total_gb": 916, "disco_libre_gb": 844, "ffmpeg": True, "captura": "opencv"},
    "lactia": {"cola": {"pendiente": 3, "enviado": 10, "rechazado": 0, "cuarentena": 0}, "ultimo_envio_ok": "2026-12-14T01:29:00+00:00",
               "reloj_desfase_s": -1.5, "analiticas": {"renguera": True}, "problemas": []},
    "camaras": [{"id": "manga1", "estado": "ok", "detalle": "", "ultima_prueba": "2026-12-13T22:58:00-03:00", "ancho": 1920, "alto": 1080,
                 "tiene_clave": True}],
    "procesos": {"renguera": {"estado": "esperando_modelo", "detalle": "La cámara está lista; falta el modelo de visión."}},
    "config": {"version": 1, "aplicada": "2026-12-13T22:50:00-03:00"},
}


def estado(**cambios) -> dict:
    """El estado de arriba con otras cosas: `estado(config={...})` cambia ese bloque entero."""
    return {**json.loads(json.dumps(ESTADO)), **cambios}


def respuesta_json(datos, codigo=200):
    return (codigo, "application/json", json.dumps(datos).encode("utf-8"), 0)


def visto(r: dict, id_: str) -> str:
    """El texto que se vio en ese elemento en todas las «fotos» de un escenario."""
    return " ".join(f[id_]["texto"] for f in r["fotos"] if id_ in f)


# ---------------------------------------------------------------------------------------------------------------- la base
@unittest.skipUnless(NODE, "no hay node")
class Base(BaseEquipo):
    def ver(self, tambo=TAMBO) -> dict:
        r = self.pedir("get", "", tambo=tambo)
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def probar(self, tambo=TAMBO) -> dict:
        r = self.pedir("post", "/probar", tambo=tambo)
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def jetson_viva(self, estado_remoto=None, con_camara=True, respuestas=None):
        """Una Jetson de mentira que contesta el estado y que LactIA ya conoce (clave, dirección y, si se pide, una cámara y un análisis)."""
        todas = {("GET", "/api/v1/estado"): respuesta_json(estado_remoto or ESTADO), **(respuestas or {})}
        return self.con_jetson(todas, con_camara=con_camara)

    def jetson_sin_direccion(self):
        """Con la clave generada, una Jetson viva y SIN dirección guardada. Devuelve (jetson, inicio, respuestas): el punto de partida y cómo
        contestan las rutas de verdad una vez guardada la dirección."""
        clave = self.clave()
        jetson = Jetson(llave_de(clave), {("GET", "/api/v1/estado"): respuesta_json(ESTADO)})
        jetson.__enter__()
        self.addCleanup(jetson.__exit__, None, None, None)
        inicio = self.instantanea()
        guardado = self.guardar(host=jetson.datos["host"], puerto=jetson.puerto)
        probar = self.probar()
        self.restaurar(inicio)
        return jetson, inicio, {"guardado": guardado, "probar": probar}

    def instantanea(self):
        try:
            with open(ia_analiticas.RUTA, "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def restaurar(self, instantanea):
        if instantanea is None:
            if os.path.exists(ia_analiticas.RUTA):
                os.remove(ia_analiticas.RUTA)
        else:
            with open(ia_analiticas.RUTA, "wb") as f:
                f.write(instantanea)

    def reproducir(self, instantanea, cambios, tambo=TAMBO):
        """Lo que la pantalla mandó, mandado de nuevo al servidor de verdad a partir del mismo punto de partida. Tiene que aceptarlo."""
        self.restaurar(instantanea)
        r = self.admin.post(f"/api/ia/equipo?tambo={tambo}", json={"cambios": cambios})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def correr(self, escenario: str, servidor: str = SERVIDOR_FALSO, **datos) -> dict:
        """Corre el escenario (JavaScript que termina con UNA llamada a `salida({...})`) sobre la pantalla y devuelve lo que dijo."""
        datos.setdefault("tambo", TAMBO)
        datos.setdefault("nombres", NOMBRES)
        datos["estatico"] = estatico()
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "pantalla.js")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(armar(servidor, escenario))
            p = subprocess.run([NODE, ruta], input=json.dumps(datos), capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        lineas = [linea for linea in p.stdout.splitlines() if linea.strip()]
        self.assertEqual(len(lineas), 1, p.stdout[-2000:])
        r = json.loads(lineas[0])
        self.assertEqual(r.pop("_problemas"), [], "el mundo de mentira o el árbol de elementos tuvo problemas")
        return r

    def abrir(self, **datos) -> dict:
        """Abre la pantalla con lo que dicen las rutas de verdad en este momento y devuelve el HTML de cada parte."""
        datos.setdefault("equipo", self.ver())
        datos.setdefault("probar", None)
        return self.correr(r"""
            await cargar();
            salida({ aviso: texto('iaeq-aviso'), tambo: plano('iaeq-tambo'), cuerpo: texto('iaeq-cuerpo'), resultado: texto('iaeq-resultado'),
                     camaras: texto('iaeq-camaras'), procesos: texto('iaeq-procesos'), pedidos: resumen() });
        """, **datos)


# ---------------------------------------------------------------------------------------------------------------- al abrir
class AlAbrir(Base):
    def test_sin_nada_cargado_explica_que_falta_la_clave_y_no_le_pregunta_a_nadie(self):
        p = self.abrir()
        self.assertEqual(p["pedidos"], ["GET /api/ia/equipo"])
        self.assertEqual(p["tambo"], "Tambo Uno")
        self.assertIn("todavía no tiene la clave del equipo", solo_texto(p["resultado"]))
        self.assertIn("Todavía no hay ninguna cámara cargada", p["camaras"])
        self.assertIn("Renguera", solo_texto(p["procesos"]))
        f = Formulario(p["cuerpo"])
        self.assertEqual(f.valor(data_campo="host"), "")
        self.assertEqual(f.uno(data_campo="puerto")["placeholder"], "8780")

    def test_el_enlace_a_la_clave_lleva_a_la_tarjeta_de_arriba(self):
        r = self.correr(r"""
            await cargar();
            tocar('ir-a-la-clave');
            salida({ desplazamientos });
        """, equipo=self.ver())
        self.assertEqual(r["desplazamientos"], ["iaan-equipo"])

    def test_con_clave_y_sin_direccion_pide_escribirla(self):
        self.clave()
        p = self.abrir()
        self.assertEqual(p["pedidos"], ["GET /api/ia/equipo"])
        self.assertIn("Escribí la dirección de la Jetson", solo_texto(p["resultado"]))

    def test_con_la_jetson_viva_muestra_como_anda(self):
        jetson, _ = self.jetson_viva()
        p = self.abrir(probar=self.probar())
        self.assertEqual(p["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo/probar"])
        t = solo_texto(p["resultado"])
        self.assertIn("Conectada", t)
        self.assertRegex(t, rf"127\.0\.0\.1:{jetson.puerto} · contestó en \d+ ms")
        for esperado in ("Equipo jetson-1 · motor 0.2.0", "Tambo que atiende lamartina_local",
                         "Sistema Ubuntu 24.04.5 LTS · 7.2.2-b56 (L4T R39.2.2)", "Modo de energía MAXN_SUPER",
                         "Encendida hace 1 h 30 min", "Temperatura 51,2 °C", "Memoria 6.200 MB libres de 7.600", "Disco 844 GB libres de 916",
                         "Video de las cámaras OpenCV", "Reloj -1,5 s respecto de LactIA",
                         "Hacia LactIA 3 pendientes · 10 enviados · 0 rechazados · 0 en cuarentena",
                         "Último envío a LactIA dom 13/12 22:29"):
            self.assertIn(esperado, t)
        self.assertNotIn('class="mal"', p["resultado"])

    def test_lo_que_no_anda_bien_se_marca_en_rojo(self):
        malo = estado()
        malo["sistema"].update(captura=None, ffmpeg=True)
        malo["lactia"].update(reloj_desfase_s=400, cola={"pendiente": 0, "enviado": 5, "rechazado": 2, "cuarentena": 1})
        malo["motor"]["tambo"] = "otro_tambo"
        self.jetson_viva(malo)
        p = self.abrir(probar=self.probar())
        marcados = re.findall(r'<div><span class="k">([^<]+)</span><span class="mal">([^<]+)</span>', p["resultado"])
        self.assertEqual({k for k, _ in marcados}, {"Tambo que atiende", "Video de las cámaras", "Reloj", "Hacia LactIA"})
        self.assertIn("sin motor: el ffmpeg instalado no abre cámaras de red", solo_texto(p["resultado"]))

    def test_los_problemas_que_cuenta_la_jetson_se_ven_con_su_fecha(self):
        con_problema = estado()
        con_problema["lactia"]["problemas"] = [{"clave": "config", "desde": "2026-12-14T01:00:00+00:00", "mensaje": "LactIA no contesta"}]
        self.jetson_viva(con_problema)
        p = self.abrir(probar=self.probar())
        self.assertIn("dom 13/12 22:00: LactIA no contesta", solo_texto(p["resultado"]))

    def test_pendiente_de_aplicar_cuando_la_jetson_tiene_otra_version(self):
        for config, esperado in (({"version": None, "aplicada": None}, "La Jetson no tiene ninguna configuración aplicada; acá está guardada la n.º 1."),
                                 ({"version": 0, "aplicada": "2026-12-01T10:00:00-03:00"}, "La Jetson tiene la configuración n.º 0; acá está guardada la n.º 1.")):
            with self.subTest(config=config):
                self.jetson_viva(estado(config=config))
                p = self.abrir(probar=self.probar())
                self.assertIn(esperado, solo_texto(p["resultado"]))
                self.assertFalse(Formulario(p["resultado"]).uno(data_accion="aplicar")["apagado"])

    def test_al_dia_dice_cuando_se_aplico(self):
        self.jetson_viva()
        p = self.abrir(probar=self.probar())
        self.assertIn("La Jetson tiene la configuración al día (n.º 1, aplicada dom 13/12 22:50).", solo_texto(p["resultado"]))
        self.assertNotIn("Aplicar en la Jetson", p["resultado"])

    def test_sin_conexion_dice_por_que(self):
        self.clave()
        r = self.guardar(host="127.0.0.1", puerto=socket_libre())
        probar = self.probar()
        p = self.abrir(equipo=r, probar=probar)
        self.assertIn("Sin conexión", p["resultado"])
        self.assertIn("lac-badge--danger", p["resultado"])
        self.assertIn(probar["error"], solo_texto(p["resultado"]))

    def test_si_la_jetson_contesta_pero_no_acepta_lo_dice_distinto(self):
        self.con_jetson({("GET", "/api/v1/estado"): respuesta_json({"error": "firma mala"}, 403)}, con_camara=False)
        probar = self.probar()
        self.assertEqual((probar["conectado"], probar["alcanzable"]), (False, True))
        p = self.abrir(probar=probar)
        self.assertIn("No aceptó el pedido", p["resultado"])
        self.assertIn("lac-badge--warn", p["resultado"])
        self.assertIn(probar["error"], solo_texto(p["resultado"]))

    def test_si_el_archivo_esta_danado_lo_dice_y_no_deja_guardar_ni_probar(self):
        with open(ia_analiticas.RUTA, "w", encoding="utf-8") as f:
            f.write("{esto no es json")
        r = self.correr(r"""
            await cargar();
            const guardar = tocar('guardar'), aplicar = tocar({ accion: 'aplicar', id: 'iaeq-aplicar' });
            salida({ aviso: texto('iaeq-aviso'), cuerpo: texto('iaeq-cuerpo'), guardar, aplicar, pedidos: resumen() });
        """, equipo=self.ver())
        self.assertIn("ia_config.json", solo_texto(r["aviso"]))
        f = Formulario(r["cuerpo"])
        self.assertTrue(f.uno(id="iaeq-guardar")["apagado"])
        self.assertTrue(f.uno(id="iaeq-aplicar")["apagado"])
        self.assertEqual((r["guardar"], r["aplicar"]), (False, False))                  # un botón apagado no se puede pulsar
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo"])

    def test_si_la_lectura_falla_dice_por_que_y_no_pinta_nada(self):
        r = self.correr(r"""
            fallar('GET /api/ia/equipo', 'No se pudo leer la configuración.');
            await cargar();
            salida({ aviso: plano('iaeq-aviso'), cuerpo: texto('iaeq-cuerpo') });
        """)
        self.assertEqual((r["aviso"], r["cuerpo"]), ("No se pudo leer la configuración.", ""))

    def test_con_la_solapa_cerrada_o_sin_tambo_no_pide_nada(self):
        r = self.correr(r"""
            const tarjeta = document.getElementById('config-ia-equipo-card');
            tarjeta.hidden = true;
            await cargar();
            tamboActual = '';
            tarjeta.hidden = false;
            await cargar();
            salida({ pedidos: pedidos.length });
        """, equipo=self.ver())
        self.assertEqual(r["pedidos"], 0)

    def test_la_tarjeta_viene_cerrada_hasta_que_se_abre_la_solapa(self):
        r = self.correr(r"""
            salida({ oculta: document.getElementById('config-ia-equipo-card').hidden, ids: ['iaeq-tambo', 'iaeq-aviso', 'iaeq-cuerpo'].map(i => !!document.getElementById(i)) });
        """, oculta=True)
        self.assertTrue(r["oculta"])
        self.assertEqual(r["ids"], [True, True, True])


def socket_libre() -> int:
    """Un puerto en el que no escucha nadie."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------------------------------------------------------- la conexión
class LaConexion(Base):
    def test_probar_guarda_primero_la_direccion_y_despues_pregunta(self):
        jetson, inicio, respuestas = self.jetson_sin_direccion()
        r = self.correr(r"""
            await cargar();
            escribir({ campo: 'host' }, ' 127.0.0.1 ');
            escribir({ campo: 'puerto' }, datos.puerto);
            tocar('probar-conexion'); await respirar();
            salida({ pedidos: resumen(), cuerpos: pedidos.map(p => p.cuerpo), resultado: texto('iaeq-resultado'),
                     boton: buscar({ id: 'iaeq-probar' }).disabled, host: buscar({ campo: 'host' }).value });
        """, equipo=self.ver(), puerto=str(jetson.puerto), **respuestas)
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo", "POST /api/ia/equipo/probar"])
        self.assertEqual(r["cuerpos"][1], {"cambios": {"host": "127.0.0.1", "puerto": str(jetson.puerto)}})
        self.assertIn("Conectada", r["resultado"])
        self.assertFalse(r["boton"])                                               # el botón vuelve a estar disponible
        self.assertEqual(r["host"], "127.0.0.1")                                   # y la dirección quedó como la normalizó el servidor
        guardado = self.reproducir(inicio, r["cuerpos"][1]["cambios"])             # el servidor de verdad acepta lo que se mandó
        self.assertEqual((guardado["jetson"]["host"], guardado["jetson"]["puerto"]), ("127.0.0.1", jetson.puerto))
        self.assertEqual(guardado["jetson"]["version"], 0)                         # la dirección sola no cambia lo que se aplica

    def dejar_la_direccion_guardada(self):
        """La respuesta real del servidor al guardar la dirección con el puerto vacío (queda el de fábrica), sin que quede guardada."""
        self.clave()
        inicio = self.instantanea()
        guardado = self.guardar(host="127.0.0.1", puerto="")
        self.restaurar(inicio)
        self.assertEqual(guardado["jetson"]["puerto"], ia_equipo.PUERTO_DE_FABRICA)
        return guardado

    def test_los_campos_pasan_a_mostrar_lo_que_el_servidor_guardo(self):
        """Los espacios de la dirección se van y el puerto vacío pasa a ser el de fábrica: el campo tiene que decir lo mismo que lo guardado."""
        guardado = self.dejar_la_direccion_guardada()
        r = self.correr(r"""
            await cargar();
            escribir({ campo: 'host' }, '  127.0.0.1 ');
            escribir({ campo: 'puerto' }, '');                           // el puerto vacío: el servidor deja el de fábrica
            tocar('probar-conexion'); await respirar();
            salida({ host: buscar({ id: 'iaeq-host' }).value, puerto: buscar({ id: 'iaeq-puerto' }).value, pedidos: resumen() });
        """, equipo=self.ver(), guardado=guardado, probar={"conectado": False, "alcanzable": False, "error": "No se pudo conectar con la Jetson."})
        self.assertEqual((r["host"], r["puerto"]), ("127.0.0.1", str(ia_equipo.PUERTO_DE_FABRICA)))
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo", "POST /api/ia/equipo/probar"])

    def test_lo_que_se_sigue_escribiendo_mientras_se_guarda_la_direccion_no_se_pisa(self):
        guardado = self.dejar_la_direccion_guardada()
        r = self.correr(r"""
            await cargar();
            escribir({ campo: 'host' }, '127.0.0.1');
            escribir({ campo: 'puerto' }, '');
            retener.add('POST /api/ia/equipo');
            tocar('probar-conexion'); await respirar();
            escribir({ campo: 'host' }, '127.0.0.1x');                   // se siguió escribiendo mientras se guardaba
            colgados[0].soltar(); await respirar();
            salida({ host: buscar({ id: 'iaeq-host' }).value, puerto: buscar({ id: 'iaeq-puerto' }).value });
        """, equipo=self.ver(), guardado=guardado, probar={"conectado": False, "alcanzable": False, "error": "No se pudo conectar con la Jetson."})
        self.assertEqual(r["host"], "127.0.0.1x")                         # lo que se estaba escribiendo sigue ahí
        self.assertEqual(r["puerto"], str(ia_equipo.PUERTO_DE_FABRICA))   # el que no se tocó pasa a lo guardado

    def test_si_se_cambia_de_tambo_mientras_se_guarda_la_direccion_la_respuesta_no_cae_en_el_otro(self):
        guardado = self.dejar_la_direccion_guardada()
        otro = json.loads(json.dumps(self.ver()))
        otro.update(tambo="san_jose", con_clave=False)
        otro["jetson"] = {"host": "", "puerto": 8780, "camaras": [], "procesos": {}, "version": 0}
        r = self.correr(r"""
            await cargar();
            escribir({ campo: 'host' }, '127.0.0.1');
            retener.add('POST /api/ia/equipo');
            tocar('probar-conexion'); await respirar();
            tamboActual = 'san_jose';
            responder('GET /api/ia/equipo', datos.otro);
            window.cargarIaEquipo(); await respirar();                   // el otro tambo termina de leerse
            colgados[0].soltar(); await respirar();                      // y recién después llega la respuesta del primero
            const alLlegar = { tambo: plano('iaeq-tambo'), host: buscar({ id: 'iaeq-host' }).value, pedidos: resumen() };
            intervalos[0](); await respirar();                           // el repaso de cada tanto: si el otro tambo hubiera adoptado la dirección y la clave del primero, le preguntaría a una Jetson
            const alRepasar = { pedidos: resumen(), resultado: texto('iaeq-resultado') };
            tocar('probar-conexion'); await respirar();                  // el estado del otro tambo no tiene que haber quedado con la dirección del primero
            salida({ alLlegar, alRepasar, estado: estado(), pedidos: resumen(), boton: buscar({ id: 'iaeq-probar' }).disabled });
        """, equipo=self.ver(), guardado=guardado, otro=otro)
        self.assertEqual(r["alLlegar"]["tambo"], "Tambo Dos")
        self.assertEqual(r["alLlegar"]["host"], "")
        self.assertEqual(r["alRepasar"]["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo", "GET /api/ia/equipo"])     # nadie le preguntó nada a ninguna Jetson
        self.assertIn("todavía no tiene la clave del equipo", solo_texto(r["alRepasar"]["resultado"]))                      # y el otro tambo sigue sin clave
        self.assertEqual(r["estado"], "Escribí la dirección de la Jetson.")
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo", "GET /api/ia/equipo"])      # y nunca se le preguntó nada a ninguna Jetson
        self.assertFalse(r["boton"])

    def test_si_la_direccion_no_cambio_no_vuelve_a_guardarla(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            tocar('probar-conexion'); await respirar();
            salida({ pedidos: resumen() });
        """, equipo=self.ver(), probar=self.probar())
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo/probar", "POST /api/ia/equipo/probar"])

    def test_sin_direccion_no_hace_nada_y_lo_dice(self):
        self.clave()
        r = self.correr(r"""
            await cargar();
            tocar('probar-conexion'); await respirar();
            salida({ pedidos: resumen(), estado: estado(), boton: buscar({ id: 'iaeq-probar' }).disabled });
        """, equipo=self.ver())
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo"])
        self.assertEqual(r["estado"], "Escribí la dirección de la Jetson.")
        self.assertFalse(r["boton"])

    def test_una_direccion_que_el_servidor_rechaza_muestra_el_motivo_y_no_pregunta(self):
        self.clave()
        malo = self.admin.post(f"/api/ia/equipo?tambo={TAMBO}", json={"cambios": {"host": "8.8.8.8"}})
        self.assertEqual(malo.status_code, 400)
        r = self.correr(r"""
            await cargar();
            escribir({ campo: 'host' }, '8.8.8.8');
            tocar('probar-conexion'); await respirar();
            salida({ pedidos: resumen(), estado: estado(), host: buscar({ campo: 'host' }).value, boton: buscar({ id: 'iaeq-probar' }).disabled });
        """, equipo=self.ver(), rutas={"POST /api/ia/equipo": {"__error__": malo.get_json()["error"]}})
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo"])
        self.assertEqual(r["estado"], malo.get_json()["error"])
        self.assertEqual(r["host"], "8.8.8.8")                                       # lo escrito no se pierde
        self.assertFalse(r["boton"])

    def test_una_jetson_que_no_contesta_se_ve_sin_conexion(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            fallar('POST /api/ia/equipo/probar', 'No se pudo hablar con LactIA.');
            tocar('probar-conexion'); await respirar();
            salida({ resultado: texto('iaeq-resultado') });
        """, equipo=self.ver(), probar=self.probar())
        self.assertIn("Sin conexión", r["resultado"])
        self.assertIn("No se pudo hablar con LactIA.", solo_texto(r["resultado"]))


# ---------------------------------------------------------------------------------------------------------------- las cámaras
class LasCamaras(Base):
    def test_las_guardadas_se_ven_con_todos_sus_datos(self):
        self.jetson_viva()
        p = self.abrir(probar=self.probar())
        f = Formulario(p["camaras"])
        self.assertEqual(len(re.findall(r'id="iaeq-cam-\d+"', p["camaras"])), 1)
        k = re.search(r'id="iaeq-cam-(\d+)"', p["camaras"]).group(1)
        dato = lambda c: f.valor(data_k=k, data_c=c)
        self.assertEqual((dato("nombre"), dato("rol"), dato("protocolo"), dato("host"), dato("puerto"), dato("ruta"), dato("usuario"), dato("fps"),
                          dato("activa")),
                         ("Manga de salida", "manga", "rtsp", "192.168.1.60", "554", "/Streaming/Channels/101", "admin", "10", True))
        self.assertEqual(f.todos(data_k=k, data_c="id"), [])                                   # una cámara guardada no cambia de identificador
        clave = f.uno(id=f"iaeq-cam-clave-{k}")
        self.assertEqual(clave["type"], "password")
        self.assertEqual(clave["autocomplete"], "new-password")
        self.assertNotIn("value", clave)                                                       # la contraseña nunca viene escrita en el HTML
        t = solo_texto(p["camaras"])
        self.assertIn("Anda", t)
        self.assertIn("Con contraseña en la Jetson", t)
        self.assertIn("manga1", t)

    def test_cada_estado_de_la_camara_tiene_su_rotulo(self):
        casos = (("ok", "Anda"), ("falla", "Con falla"), ("sin_probar", "Sin probar"), ("inactiva", "Desactivada"), ("rara", "rara"))
        for codigo, rotulo in casos:
            with self.subTest(codigo=codigo):
                e = estado()
                e["camaras"][0].update(estado=codigo, tiene_clave=False)
                self.jetson_viva(e)
                t = solo_texto(self.abrir(probar=self.probar())["camaras"])
                self.assertIn(rotulo, t)
                self.assertIn("Sin contraseña en la Jetson", t)

    def test_agregar_una_camara_le_pone_un_identificador_libre(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            tocar('agregar-camara'); tocar('agregar-camara');
            const f = ks();
            salida({ ids: todos().filter(e => e.dataset.c === 'id').map(e => e.atributos.value), ks: f,
                     etiquetas: f.map(k => plano('iaeq-cam-etiqueta-' + k)), pedidos: pedidos.length });
        """, equipo=self.ver(), probar=self.probar())
        self.assertEqual(r["ids"], ["camara1", "camara2"])
        self.assertEqual(len(r["ks"]), 3)
        self.assertEqual([("Sin guardar" in e) for e in r["etiquetas"]], [False, True, True])
        self.assertEqual(r["pedidos"], 2)                                                      # agregar no le habla al servidor

    def test_hay_un_maximo_de_camaras(self):
        self.clave()
        r = self.correr(r"""
            await cargar();
            for (let i = 0; i < 12; i++) tocar('agregar-camara');
            salida({ n: ks().length, aviso: plano('iaeq-camaras-aviso') });
        """, equipo=self.ver())
        self.assertEqual(r["n"], ia_equipo.MAX_CAMARAS)
        self.assertEqual(r["aviso"], "Es el máximo de cámaras.")

    def test_cambiar_el_protocolo_cambia_el_puerto_que_se_sugiere_y_deja_el_foco_donde_estaba(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            const antes = texto('iaeq-cam-campos-' + k);
            elegir(dc(k, 'protocolo'), 'http');
            salida({ antes, despues: texto('iaeq-cam-campos-' + k), foco: document.activeElement.id,
                     esElNuevo: document.activeElement === buscar(dc(k, 'protocolo')) });
        """, equipo=self.ver(), probar=self.probar())
        antes, despues = Formulario(r["antes"]), Formulario(r["despues"])
        self.assertEqual(antes.uno(data_c="puerto")["placeholder"], "554")
        self.assertEqual(despues.uno(data_c="puerto")["placeholder"], "80")
        self.assertEqual(despues.valor(data_c="protocolo"), "http")
        self.assertRegex(r["foco"], r"^iaeq-cam-protocolo-\d+$")
        self.assertTrue(r["esElNuevo"])                                                        # el foco quedó en el campo nuevo, no en el que se tiró

    def test_lo_que_se_escribe_en_el_nombre_cambia_el_titulo_y_las_listas_de_los_analisis(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            escribir(dc(k, 'nombre'), 'La manga de afuera');
            salida({ titulo: plano('iaeq-cam-titulo-' + k), procesos: texto('iaeq-procesos') });
        """, equipo=self.ver(), probar=self.probar())
        self.assertEqual(r["titulo"], "La manga de afuera")
        self.assertIn("La manga de afuera (manga1)", solo_texto(r["procesos"]))

    def test_una_camara_nueva_que_el_servidor_acepta(self):
        self.jetson_viva()
        inicio = self.instantanea()
        r = self.correr(r"""
            await cargar();
            tocar('agregar-camara');
            const k = ks()[1];
            escribir(dc(k, 'nombre'), '  Entrada al brete ');
            elegir(dc(k, 'rol'), 'entrada');
            elegir(dc(k, 'protocolo'), 'http');
            escribir(dc(k, 'host'), ' 192.168.1.61 ');
            escribir(dc(k, 'ruta'), '/snapshot.jpg');
            escribir(dc(k, 'usuario'), 'visor');
            escribir(dc(k, 'fps'), '5');
            tildar(dc(k, 'activa'), false);
            tocar('guardar'); await respirar();
            salida({ enviado: en('/api/ia/equipo', 'POST')[0].cuerpo.cambios.camaras });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver())
        nueva = r["enviado"][1]
        self.assertEqual(nueva, {"id": "camara1", "nombre": "Entrada al brete", "rol": "entrada", "protocolo": "http", "host": "192.168.1.61", "puerto": "",
                                 "ruta": "/snapshot.jpg", "usuario": "visor", "activa": False, "fps": 5})
        guardado = self.reproducir(inicio, {"camaras": r["enviado"]})
        c = guardado["jetson"]["camaras"][1]
        self.assertEqual((c["id"], c["puerto"], c["fps"], c["activa"], c["rol"]), ("camara1", 80, 5, False, "entrada"))

    def test_los_numeros_escritos_con_espacios_se_mandan_como_numeros(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            escribir(dc(k, 'fps'), ' 15 ');
            escribir(dc(k, 'puerto'), ' 8554 ');
            escribir({ campo: 'puerto' }, ' 8780 ');
            tocar('guardar'); await respirar();
            salida({ enviado: en('/api/ia/equipo', 'POST')[0].cuerpo.cambios });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver())
        c = r["enviado"]["camaras"][0]
        self.assertEqual((c["fps"], c["puerto"], r["enviado"]["puerto"]), (15, "8554", "8780"))

    def test_quitar_una_camara_deja_sin_camara_al_analisis_que_la_miraba(self):
        self.jetson_viva()
        inicio = self.instantanea()
        r = self.correr(r"""
            await cargar();
            const antes = texto('iaeq-procesos');
            tocar({ accion: 'quitar-camara', k: String(ks()[0]) });
            const medio = { antes, despues: texto('iaeq-procesos'), camaras: texto('iaeq-camaras') };
            tocar('guardar'); await respirar();
            salida({ medio, enviado: en('/api/ia/equipo', 'POST')[0].cuerpo.cambios });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver())
        medio = r["medio"]
        self.assertNotEqual(Formulario(medio["antes"]).valor(data_a="renguera", data_c="camara"), "")
        self.assertEqual(Formulario(medio["despues"]).valor(data_a="renguera", data_c="camara"), "")
        self.assertIn("Todavía no hay ninguna cámara cargada", medio["camaras"])
        self.assertEqual(r["enviado"]["camaras"], [])
        self.assertIsNone(r["enviado"]["procesos"]["renguera"]["camara"])
        guardado = self.reproducir(inicio, r["enviado"])
        self.assertEqual(guardado["jetson"]["camaras"], [])
        self.assertIsNone(guardado["jetson"]["procesos"]["renguera"]["camara"])

    def test_un_dato_malo_lo_dice_el_servidor_y_no_se_pierde_lo_escrito(self):
        self.jetson_viva()
        malo = self.admin.post(f"/api/ia/equipo?tambo={TAMBO}", json={"cambios": {"camaras": [camara(fps=99)]}})
        self.assertEqual(malo.status_code, 400)
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            escribir(dc(k, 'fps'), '99');
            tocar('guardar'); await respirar();
            salida({ estado: estado(), fps: buscar(dc(k, 'fps')).value,
                     botones: [buscar({ id: 'iaeq-guardar' }).disabled, buscar({ id: 'iaeq-aplicar' }).disabled] });
        """, equipo=self.ver(), probar=self.probar(), rutas={"POST /api/ia/equipo": {"__error__": malo.get_json()["error"]}})
        self.assertEqual(r["estado"], malo.get_json()["error"])
        self.assertEqual(r["fps"], "99")
        self.assertEqual(r["botones"], [False, False])


# ---------------------------------------------------------------------------------------------------------------- los análisis
class LosAnalisis(Base):
    def test_cada_analisis_disponible_tiene_su_tarjeta(self):
        self.jetson_viva()
        p = self.abrir(probar=self.probar())
        f = Formulario(p["procesos"])
        identificacion = f.uno(data_a="renguera", data_c="identificacion")
        self.assertEqual(identificacion["tag"], "select")
        self.assertEqual([o["value"] for o in identificacion["opciones"]], [c for c, _ in ia_equipo.IDENTIFICACIONES])
        self.assertEqual([o["texto"] for o in f.uno(data_a="renguera", data_c="camara")["opciones"]], ["— ninguna —", "Manga de salida (manga1)"])
        self.assertEqual(f.valor(data_a="renguera", data_c="desfase_s"), "")
        self.assertEqual(f.uno(data_a="renguera", data_c="desfase_s")["placeholder"], "sola")
        puertas = [c for c in f.controles if c.get("data-puerta") and c.get("data-a") == "renguera"]
        self.assertEqual([c["data-puerta"] for c in puertas], [str(n) for n in range(1, ia_equipo.PUERTAS_MAX + 1)])
        self.assertFalse(any(c["marcado"] for c in puertas))
        self.assertIn("sin tildar ninguna = todas", solo_texto(p["procesos"]))
        self.assertIn("Esperando el modelo", p["procesos"])
        self.assertIn("En la Jetson: La cámara está lista; falta el modelo de visión.", solo_texto(p["procesos"]))

    def test_cada_estado_de_un_analisis_tiene_su_rotulo(self):
        casos = (("ok", "Andando"), ("apagado", "Apagado"), ("esperando_modelo", "Esperando el modelo"), ("capturando", "Sacando fotos"), ("sin_camara", "Sin cámara"),
                 ("camara_con_falla", "Cámara con falla"), ("otro", "otro"))
        for codigo, rotulo in casos:
            with self.subTest(codigo=codigo):
                e = estado()
                e["procesos"]["renguera"] = {"estado": codigo, "detalle": ""}
                self.jetson_viva(e)
                p = self.abrir(probar=self.probar())
                self.assertIn(rotulo, solo_texto(p["procesos"]))

    def test_sin_estado_de_la_jetson_no_hay_rotulo_en_los_analisis(self):
        self.jetson_viva()
        p = self.abrir()                                               # la Jetson todavía no contestó
        self.assertNotIn("Esperando el modelo", p["procesos"])

    def test_lo_que_se_elige_se_manda_y_el_servidor_lo_acepta(self):
        self.jetson_viva()
        inicio = self.instantanea()
        r = self.correr(r"""
            await cargar();
            elegir({ a: 'renguera', c: 'identificacion' }, 'ninguna');
            tildar({ a: 'renguera', puerta: '3' }, true);
            tildar({ a: 'renguera', puerta: '1' }, true);
            tildar({ a: 'renguera', puerta: '3' }, false);
            tildar({ a: 'renguera', puerta: '3' }, true);
            escribir({ a: 'renguera', c: 'desfase_s' }, '3,5');
            tocar('guardar'); await respirar();
            salida({ enviado: en('/api/ia/equipo', 'POST')[0].cuerpo.cambios.procesos });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver())
        self.assertEqual(r["enviado"]["renguera"], {"camara": "manga1", "identificacion": "ninguna", "puertas": [1, 3], "desfase_s": 3.5})
        self.assertEqual(r["enviado"]["score_corporal"], {"camara": None, "identificacion": "delpro", "puertas": [], "desfase_s": None})     # el otro, como estaba
        guardado = self.reproducir(inicio, {"procesos": r["enviado"]})
        self.assertEqual(guardado["jetson"]["procesos"]["renguera"], r["enviado"]["renguera"])

    def test_cambiar_la_camara_que_mira_un_analisis(self):
        self.jetson_viva()
        self.guardar(camaras=[camara(), camara(id="entrada1", nombre="Entrada", host="192.168.1.61")])
        r = self.correr(r"""
            await cargar();
            const segunda = ks()[1];
            elegir({ a: 'renguera', c: 'camara' }, String(segunda));
            tocar('guardar'); await respirar();
            salida({ enviado: en('/api/ia/equipo', 'POST')[0].cuerpo.cambios.procesos.renguera.camara });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver())
        self.assertEqual(r["enviado"], "entrada1")

    def test_la_diferencia_de_hora_vacia_es_que_lactia_la_calcule(self):
        self.jetson_viva()
        self.guardar(procesos={"renguera": {"camara": "manga1", "desfase_s": 4}})
        r = self.correr(r"""
            await cargar();
            const antes = texto('iaeq-procesos');
            escribir({ a: 'renguera', c: 'desfase_s' }, '');
            tocar('guardar'); await respirar();
            salida({ antes, enviado: en('/api/ia/equipo', 'POST')[0].cuerpo.cambios.procesos.renguera.desfase_s });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver())
        self.assertEqual(Formulario(r["antes"]).valor(data_a="renguera", data_c="desfase_s"), "4")
        self.assertIsNone(r["enviado"])

    def test_lo_guardado_vuelve_a_verse_igual(self):
        self.jetson_viva()
        self.guardar(procesos={"renguera": {"camara": "manga1", "identificacion": "ninguna", "puertas": [2, 5], "desfase_s": -3.5}})
        p = self.abrir(probar=self.probar())
        f = Formulario(p["procesos"])
        self.assertEqual((f.valor(data_a="renguera", data_c="camara") != "", f.valor(data_a="renguera", data_c="identificacion"),
                          f.valor(data_a="renguera", data_c="desfase_s")), (True, "ninguna", "-3,5"))
        self.assertEqual([c["data-puerta"] for c in f.controles if c.get("data-puerta") and c["marcado"]], ["2", "5"])


# ---------------------------------------------------------------------------------------------------------------- guardar y aplicar
class GuardarYAplicar(Base):
    def test_guardar_dice_guardado_y_deja_de_haber_cambios(self):
        self.jetson_viva()
        antes = self.instantanea()
        guardado = self.guardar(camaras=[camara(nombre="Manga nueva")])
        self.restaurar(antes)
        r = self.correr(r"""
            await cargar();
            escribir(dc(ks()[0], 'nombre'), 'Manga nueva');
            tocar('guardar'); await respirar();
            const despues = { estado: estado(), botones: [buscar({ id: 'iaeq-guardar' }).disabled, buscar({ id: 'iaeq-aplicar' }).disabled] };
            responder('GET /api/ia/equipo', datos.guardado);          // el servidor ya tiene lo guardado
            window.cargarIaEquipo(); await respirar();               // sin nada sin guardar, abrir la solapa de nuevo vuelve a leer
            salida({ despues, nombre: buscar(dc(ks()[0], 'nombre')).atributos.value, lecturas: en('/api/ia/equipo', 'GET').length });
        """, equipo=self.ver(), probar=self.probar(), guardado=guardado)
        self.assertEqual(r["despues"]["estado"], "Guardado.")
        self.assertEqual(r["despues"]["botones"], [False, False])
        self.assertEqual(r["nombre"], "Manga nueva")
        self.assertEqual(r["lecturas"], 2)

    def test_lo_que_se_escribe_mientras_se_guarda_no_se_pierde(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            escribir(dc(k, 'nombre'), 'Primero');
            retener.add('POST /api/ia/equipo');
            tocar('guardar'); await respirar();
            const durante = [buscar({ id: 'iaeq-guardar' }).disabled, estado()];
            escribir(dc(k, 'nombre'), 'Segundo');
            colgados[0].soltar(); await respirar();
            salida({ durante, estado: estado(), nombre: buscar(dc(k, 'nombre')).atributos.value,
                     botones: [buscar({ id: 'iaeq-guardar' }).disabled, buscar({ id: 'iaeq-aplicar' }).disabled] });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver())
        self.assertEqual(r["durante"], [True, "Guardando…"])
        self.assertEqual(r["estado"], "Guardado, menos lo que cambiaste mientras se guardaba: tocá Guardar otra vez.")
        self.assertEqual(r["nombre"], "Segundo")
        self.assertEqual(r["botones"], [False, False])

    def test_el_cartel_de_pendiente_nota_los_cambios_sin_guardar(self):
        self.jetson_viva(estado(config={"version": 0, "aplicada": "2026-12-01T10:00:00-03:00"}))
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            const limpio = texto('iaeq-resultado');
            escribir(dc(k, 'nombre'), 'Otra');
            const sucio = texto('iaeq-resultado');
            const toque = tocar({ accion: 'aplicar', id: '' });                  // el botón del cartel, que no tiene id
            escribir(dc(k, 'nombre'), 'Manga de salida');
            salida({ limpio, sucio, toque, devuelto: texto('iaeq-resultado'), pedidos: resumen() });
        """, equipo=self.ver(), probar=self.probar())
        self.assertFalse(Formulario(r["limpio"]).uno(data_accion="aplicar")["apagado"])
        self.assertTrue(Formulario(r["sucio"]).uno(data_accion="aplicar")["apagado"])
        self.assertIn("Hay cambios sin guardar: usá «Guardar y aplicar».", solo_texto(r["sucio"]))
        self.assertFalse(r["toque"])                                                            # apagado: no se puede pulsar
        self.assertFalse(Formulario(r["devuelto"]).uno(data_accion="aplicar")["apagado"])      # volver a escribir lo mismo no es un cambio
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo/probar"])

    def test_despues_de_guardar_sin_aplicar_el_cartel_pide_aplicar(self):
        self.jetson_viva()
        antes = self.instantanea()
        guardado = self.guardar(camaras=[camara(fps=12)])
        self.restaurar(antes)
        r = self.correr(r"""
            await cargar();
            const alDia = texto('iaeq-resultado');
            escribir(dc(ks()[0], 'fps'), '12');
            tocar('guardar'); await respirar();
            salida({ alDia, despues: texto('iaeq-resultado') });
        """, equipo=self.ver(), probar=self.probar(), guardado=guardado)
        self.assertIn("La Jetson tiene la configuración al día (n.º 1", solo_texto(r["alDia"]))
        self.assertIn("La Jetson tiene la configuración n.º 1; acá está guardada la n.º 2.", solo_texto(r["despues"]))
        self.assertFalse(Formulario(r["despues"]).uno(data_accion="aplicar")["apagado"])

    def test_aplicar_guarda_primero_si_hay_cambios_y_despues_aplica(self):
        self.jetson_viva()
        antes = self.instantanea()
        guardado = self.guardar(camaras=[camara(fps=12)])
        aplicado = self.admin.post(f"/api/ia/equipo/aplicar?tambo={TAMBO}").get_json()
        self.restaurar(antes)
        r = self.correr(r"""
            await cargar();
            escribir(dc(ks()[0], 'fps'), '12');
            tocar({ accion: 'aplicar', id: 'iaeq-aplicar' }); await respirar();
            salida({ pedidos: resumen(), estado: estado() });
        """, equipo=self.ver(), probar=self.probar(), guardado=guardado, aplicado=aplicado)
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo/probar", "POST /api/ia/equipo", "POST /api/ia/equipo/aplicar",
                                        "POST /api/ia/equipo/probar"])
        self.assertEqual(r["estado"], f"Aplicado en la Jetson: tiene la configuración n.º {aplicado['version']}.")

    def test_aplicar_sin_cambios_no_vuelve_a_guardar(self):
        self.jetson_viva()
        aplicado = self.admin.post(f"/api/ia/equipo/aplicar?tambo={TAMBO}").get_json()
        self.assertTrue(aplicado["ok"])
        r = self.correr(r"""
            await cargar();
            tocar({ accion: 'aplicar', id: 'iaeq-aplicar' }); await respirar();
            salida({ pedidos: resumen(), estado: estado() });
        """, equipo=self.ver(), probar=self.probar(), aplicado=aplicado)
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo", "POST /api/ia/equipo/probar", "POST /api/ia/equipo/aplicar", "POST /api/ia/equipo/probar"])
        self.assertEqual(r["estado"], "Aplicado en la Jetson: tiene la configuración n.º 1.")

    def test_si_la_jetson_no_aplica_dice_por_que_y_deja_todo_como_estaba(self):
        self.jetson_viva(respuestas={("PUT", "/api/v1/config"): respuesta_json({"error": "no pude"}, 500)})
        error = self.admin.post(f"/api/ia/equipo/aplicar?tambo={TAMBO}")
        self.assertEqual(error.status_code, 502)
        r = self.correr(r"""
            await cargar();
            tocar({ accion: 'aplicar', id: 'iaeq-aplicar' }); await respirar();
            salida({ estado: estado(), botones: [buscar({ id: 'iaeq-guardar' }).disabled, buscar({ id: 'iaeq-aplicar' }).disabled] });
        """, equipo=self.ver(), probar=self.probar(), rutas={"POST /api/ia/equipo/aplicar": {"__error__": error.get_json()["error"]}})
        self.assertEqual(r["estado"], error.get_json()["error"])
        self.assertEqual(r["botones"], [False, False])

    def test_aplicar_sin_clave_o_sin_direccion_lo_explica_sin_llamar(self):
        r = self.correr(r"""
            await cargar();
            tocar({ accion: 'aplicar', id: 'iaeq-aplicar' }); await respirar();
            salida({ estado: estado(), pedidos: pedidos.map(p => p.ruta) });
        """, equipo=self.ver())
        self.assertEqual(r["estado"], "Falta la clave del equipo: generala primero.")
        self.assertEqual(r["pedidos"], ["/api/ia/equipo"])
        self.clave()
        r = self.correr(r"""
            await cargar();
            tocar({ accion: 'aplicar', id: 'iaeq-aplicar' }); await respirar();
            salida({ estado: estado(), pedidos: pedidos.map(p => p.ruta) });
        """, equipo=self.ver())
        self.assertEqual(r["estado"], "Escribí la dirección de la Jetson y guardá.")
        self.assertEqual(r["pedidos"], ["/api/ia/equipo"])


# ---------------------------------------------------------------------------------------------------------------- cada cámara
class PorCamara(Base):
    def test_una_camara_sin_guardar_no_se_puede_probar_ni_mandarle_la_contrasena(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            tocar('agregar-camara');
            const k = ks()[1];
            const dicen = [];
            for (const accion of ['probar-camara', 'foto-camara', 'enviar-clave']) {
              tocar({ accion, k: String(k) }); await respirar();
              dicen.push(plano('iaeq-cam-estado-' + k));
            }
            salida({ dicen, pedidos: pedidos.length, fetches: fetches.length });
        """, equipo=self.ver(), probar=self.probar())
        for dicho in r["dicen"]:
            self.assertIn("Guardá la cámara primero", dicho)
        self.assertEqual((r["pedidos"], r["fetches"]), (2, 0))

    def test_una_camara_que_la_jetson_todavia_no_conoce_pide_aplicar(self):
        e = estado()
        e["camaras"] = []
        self.jetson_viva(e)
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            tocar({ accion: 'probar-camara', k: String(k) }); await respirar();
            salida({ dice: plano('iaeq-cam-estado-' + k), pedidos: pedidos.map(p => p.ruta) });
        """, equipo=self.ver(), probar=self.probar())
        self.assertIn("todavía no conoce esta cámara", r["dice"])
        self.assertEqual(r["pedidos"], ["/api/ia/equipo", "/api/ia/equipo/probar"])

    def test_probar_la_camara(self):
        self.jetson_viva(respuestas={("POST", "/api/v1/camaras/manga1/probar"): respuesta_json({"ok": True, "ms": 1474, "ancho": 160, "alto": 96})})
        prueba = self.admin.post(f"/api/ia/equipo/camaras/manga1/probar?tambo={TAMBO}").get_json()
        self.assertTrue(prueba["ok"])
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            retener.add('POST /api/ia/equipo/camaras/manga1/probar');
            tocar({ accion: 'probar-camara', k: String(k) }); await respirar();
            const mientras = texto('iaeq-cam-estado-' + k);
            tocar({ accion: 'probar-camara', k: String(k) }); await respirar();           // otro toque mientras tanto no hace nada
            colgados[0].soltar(); await respirar();
            salida({ mientras, despues: texto('iaeq-cam-estado-' + k), pruebas: pedidos.filter(p => p.ruta.includes('/camaras/')).length,
                     refrescos: en('/api/ia/equipo/probar', 'POST').length });
        """, equipo=self.ver(), probar=self.probar(), rutas={"POST /api/ia/equipo/camaras/manga1/probar": prueba})
        self.assertIn("Probando la cámara", solo_texto(r["mientras"]))
        self.assertIn("Anduvo imagen de 160×96 en 1474 ms", solo_texto(r["despues"]))
        self.assertEqual(r["pruebas"], 1)
        self.assertEqual(r["refrescos"], 2)                                                     # y después se vuelve a preguntar cómo anda todo

    def test_una_camara_que_no_anda_dice_por_que(self):
        self.jetson_viva(respuestas={("POST", "/api/v1/camaras/manga1/probar"):
                                     respuesta_json({"ok": False, "ms": 80, "motivo": "La cámara rechazó el usuario o la contraseña."})})
        prueba = self.admin.post(f"/api/ia/equipo/camaras/manga1/probar?tambo={TAMBO}").get_json()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            tocar({ accion: 'probar-camara', k: String(k) }); await respirar();
            const primero = texto('iaeq-cam-estado-' + k);
            fallar('POST /api/ia/equipo/camaras/manga1/probar', 'No se pudo probar la cámara: la Jetson no contesta.');
            tocar({ accion: 'probar-camara', k: String(k) }); await respirar();
            salida({ primero, segundo: texto('iaeq-cam-estado-' + k) });
        """, equipo=self.ver(), probar=self.probar(), rutas={"POST /api/ia/equipo/camaras/manga1/probar": prueba})
        self.assertEqual(solo_texto(r["primero"]), "La cámara rechazó el usuario o la contraseña.")
        self.assertEqual(solo_texto(r["segundo"]), "No se pudo probar la cámara: la Jetson no contesta.")

    def test_la_contrasena_se_manda_sola_a_la_jetson_y_se_borra_de_la_pantalla(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            escribir(laClave(k), datos.secreta);
            tocar({ accion: 'enviar-clave', k: String(k) }); await respirar();
            const campo = buscar(laClave(k)).value, dice = texto('iaeq-cam-estado-' + k);
            tocar('agregar-camara');                                  // se vuelve a dibujar todo: la contraseña ya enviada no puede reaparecer
            salida({ campo, despues: buscar(laClave(k)).value, valores: JSON.stringify(todos().filter(e => e.tag === 'input').map(e => e.value)), dice,
                     enviado: pedidos.filter(p => p.ruta.endsWith('/clave')).map(p => ({ metodo: p.metodo, ruta: p.ruta, cuerpo: p.cuerpo })),
                     arbol: JSON.stringify(todos().map(e => [e.id, e.innerHTML, e.atributos])), escrito: JSON.stringify(escrituras),
                     otrosPedidos: JSON.stringify(pedidos.filter(p => !p.ruta.endsWith('/clave'))) });
        """, equipo=self.ver(), probar=self.probar(), secreta="se-cre-ta-2026",
            rutas={"POST /api/ia/equipo/camaras/manga1/clave": {"ok": True}})
        self.assertEqual((r["campo"], r["despues"]), ("", ""))
        self.assertNotIn("se-cre-ta-2026", r["valores"])                                      # ni en el valor de ningún campo
        self.assertIn("La Jetson guardó la contraseña", solo_texto(r["dice"]))
        self.assertEqual(r["enviado"], [{"metodo": "POST", "ruta": "/api/ia/equipo/camaras/manga1/clave", "cuerpo": {"clave": "se-cre-ta-2026"}}])
        for donde in ("arbol", "escrito", "otrosPedidos"):
            self.assertNotIn("se-cre-ta-2026", r[donde], donde)                                 # no queda escrita en ninguna parte ni viaja en otro pedido

    def test_la_contrasena_tipeada_no_se_pierde_ni_viaja_al_guardar(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            escribir(laClave(k), datos.secreta);                      // lo único «sin guardar» es la contraseña escrita
            window.cargarIaEquipo(); await respirar();                // una recarga en segundo plano no la pisa: ni siquiera vuelve a leer
            const tras_recarga = buscar(laClave(k)).value, lecturas = en('/api/ia/equipo', 'GET').length;
            tocar('agregar-camara');                                  // y si se vuelve a dibujar todo, tampoco se pierde
            const tras_dibujar = buscar(laClave(k)).value;
            tocar('guardar'); await respirar();
            salida({ tras_recarga, lecturas, tras_dibujar, cuerpos: JSON.stringify(en('/api/ia/equipo', 'POST').map(p => p.cuerpo)) });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver(), secreta="no-me-pierdas-9")
        self.assertEqual((r["tras_recarga"], r["lecturas"], r["tras_dibujar"]), ("no-me-pierdas-9", 1, "no-me-pierdas-9"))
        self.assertNotIn("no-me-pierdas-9", r["cuerpos"])                                     # y nunca viaja con lo que se guarda

    def test_sin_contrasena_escrita_avisa_y_no_manda_nada(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            tocar({ accion: 'enviar-clave', k: String(k) }); await respirar();
            salida({ dice: plano('iaeq-cam-estado-' + k), pedidos: pedidos.filter(p => p.ruta.endsWith('/clave')).length });
        """, equipo=self.ver(), probar=self.probar())
        self.assertEqual(r["dice"], "Escribí la contraseña de la cámara.")
        self.assertEqual(r["pedidos"], 0)

    def test_si_la_jetson_no_guarda_la_contrasena_lo_dice_y_la_conserva(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            escribir(laClave(k), 'abc');
            tocar({ accion: 'enviar-clave', k: String(k) }); await respirar();
            salida({ dice: plano('iaeq-cam-estado-' + k), campo: buscar(laClave(k)).value });
        """, equipo=self.ver(), probar=self.probar(),
            rutas={"POST /api/ia/equipo/camaras/manga1/clave": {"__error__": "La Jetson no guardó la contraseña: no pude."}})
        self.assertEqual(r["dice"], "La Jetson no guardó la contraseña: no pude.")
        self.assertEqual(r["campo"], "abc")

    def test_ver_una_foto(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            tocar({ accion: 'foto-camara', k: String(k) }); await respirar();
            const primera = texto('iaeq-cam-estado-' + k);
            tocar({ accion: 'foto-camara', k: String(k) }); await respirar();
            const segunda = texto('iaeq-cam-estado-' + k);
            tocar({ accion: 'quitar-camara', k: String(k) });
            salida({ primera, segunda, fetches, creados, revocados });
        """, equipo=self.ver(), probar=self.probar())
        self.assertEqual(len(r["fetches"]), 2)
        self.assertRegex(r["fetches"][0], rf"^/api/ia/equipo/camaras/manga1/foto\?tambo={TAMBO}&_=\d+$")
        self.assertIn('<img class="iaeq-foto" src="blob:https://lactia.ejemplo/1" alt="Foto de la cámara Manga de salida">', r["primera"])
        self.assertIn('src="blob:https://lactia.ejemplo/2"', r["segunda"])
        self.assertEqual(r["revocados"], ["blob:https://lactia.ejemplo/1", "blob:https://lactia.ejemplo/2"])       # la de antes se libera, y la última al quitar la cámara

    def test_si_la_foto_no_se_puede_sacar_o_no_es_una_imagen_lo_dice(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const k = ks()[0];
            respuestaFoto = () => ({ ok: false, status: 502, json: async () => ({ error: 'No se pudo sacar la foto: la cámara no contesta.' }) });
            tocar({ accion: 'foto-camara', k: String(k) }); await respirar();
            const uno = plano('iaeq-cam-estado-' + k);
            respuestaFoto = () => ({ ok: false, status: 500, json: async () => { throw new Error('no es JSON'); } });
            tocar({ accion: 'foto-camara', k: String(k) }); await respirar();
            const dos = plano('iaeq-cam-estado-' + k);
            respuestaFoto = () => ({ ok: true, status: 200, blob: async () => ({ type: 'text/html', size: 10 }) });
            tocar({ accion: 'foto-camara', k: String(k) }); await respirar();
            salida({ uno, dos, tres: plano('iaeq-cam-estado-' + k), html: texto('iaeq-cam-estado-' + k), creados });
        """, equipo=self.ver(), probar=self.probar())
        self.assertEqual(r["uno"], "No se pudo sacar la foto: la cámara no contesta.")
        self.assertEqual(r["dos"], "No se pudo sacar la foto (código 500).")
        self.assertEqual(r["tres"], "La Jetson no mandó una imagen.")
        self.assertEqual(r["creados"], [])
        self.assertNotIn("<img", r["html"])


# ---------------------------------------------------------------------------------------------------------------- el refresco y las carreras
class ElRefresco(Base):
    def test_cada_tanto_vuelve_a_preguntar_sin_mostrar_conectando(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const antes = texto('iaeq-resultado');
            retener.add('POST /api/ia/equipo/probar');
            intervalos[0](); await respirar();
            const durante = texto('iaeq-resultado');
            colgados[0].soltar(); await respirar();
            salida({ antes, durante, intervalos: intervalos.length, pedidos: en('/api/ia/equipo/probar', 'POST').length });
        """, equipo=self.ver(), probar=self.probar())
        self.assertEqual(r["intervalos"], 1)
        self.assertEqual(r["pedidos"], 2)
        self.assertEqual(r["durante"], r["antes"])                                              # no titila: sigue mostrando lo último
        self.assertNotIn("Conectando", r["durante"])

    def test_al_volver_a_abrir_la_solapa_sigue_mostrando_lo_ultimo_que_se_supo_de_la_jetson(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const antes = texto('iaeq-resultado');
            retener.add('POST /api/ia/equipo/probar');
            window.cargarIaEquipo(); await respirar();               // vuelve a leer y a preguntarle a la Jetson, que tarda
            const durante = texto('iaeq-resultado');
            colgados[0].soltar(); await respirar();
            salida({ antes, durante, despues: texto('iaeq-resultado') });
        """, equipo=self.ver(), probar=self.probar())
        self.assertIn("Conectada", r["antes"])
        self.assertEqual(r["durante"], r["antes"])                                              # en vez de volver a «Todavía no se probó la conexión»
        self.assertEqual(r["despues"], r["antes"])

    def test_no_pregunta_con_la_solapa_cerrada_ni_mientras_guarda(self):
        self.jetson_viva()
        r = self.correr(r"""
            await cargar();
            const base = en('/api/ia/equipo/probar', 'POST').length;
            document.getElementById('config-ia-equipo-card').hidden = true;
            intervalos[0](); await respirar();
            const cerrada = en('/api/ia/equipo/probar', 'POST').length;
            document.getElementById('config-ia-equipo-card').hidden = false;
            retener.add('POST /api/ia/equipo');
            escribir(dc(ks()[0], 'nombre'), 'Otra');
            tocar('guardar'); await respirar();
            intervalos[0](); await respirar();
            const guardando = en('/api/ia/equipo/probar', 'POST').length;
            colgados[0].soltar(); await respirar();
            salida({ base, cerrada, guardando });
        """, equipo=self.ver(), probar=self.probar(), guardado=self.ver())
        self.assertEqual((r["base"], r["cerrada"], r["guardando"]), (1, 1, 1))

    def test_sin_direccion_el_refresco_no_pregunta(self):
        self.clave()
        r = self.correr(r"""
            await cargar();
            intervalos[0](); await respirar();
            salida({ pedidos: resumen() });
        """, equipo=self.ver())
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo"])

    def test_una_respuesta_vieja_no_pisa_a_una_nueva(self):
        self.jetson_viva()
        viejo = self.probar()
        nuevo = json.loads(json.dumps(viejo))
        nuevo["estado"]["motor"]["equipo"] = "equipo-nuevo"
        r = self.correr(r"""
            await cargar();
            retener.add('POST /api/ia/equipo/probar');
            intervalos[0](); await respirar();
            intervalos[0](); await respirar();
            colgados[1].soltar(datos.nuevo); await respirar();          // la más nueva llega primero…
            colgados[0].soltar(datos.viejo); await respirar();          // …y la vieja después: no tiene que pisarla
            salida({ resultado: texto('iaeq-resultado') });
        """, equipo=self.ver(), probar=viejo, viejo=viejo, nuevo=nuevo)
        self.assertIn("equipo-nuevo", r["resultado"])

    def test_al_cambiar_de_tambo_lo_que_llega_tarde_del_anterior_no_se_pinta(self):
        self.jetson_viva()
        otro = json.loads(json.dumps(self.ver()))
        otro["tambo"] = "san_jose"
        otro["con_clave"] = False
        otro["jetson"] = {"host": "", "puerto": 8780, "camaras": [], "procesos": {}, "version": 0}
        r = self.correr(r"""
            retener.add('GET /api/ia/equipo');
            window.cargarIaEquipo(); await respirar();                  // pide el del primer tambo y queda esperando
            tamboActual = 'san_jose';
            retener.delete('GET /api/ia/equipo');
            responder('GET /api/ia/equipo', datos.otro);
            window.cargarIaEquipo(); await respirar();                  // el segundo contesta enseguida
            colgados[0].soltar(datos.equipo); await respirar();         // y el del primero llega tarde, con lo del primero (no con lo que contesta ahora el servidor)
            salida({ tambo: plano('iaeq-tambo'), camaras: texto('iaeq-camaras'), resultado: texto('iaeq-resultado') });
        """, equipo=self.ver(), otro=otro)
        self.assertEqual(r["tambo"], "Tambo Dos")
        self.assertIn("Todavía no hay ninguna cámara cargada", r["camaras"])
        self.assertIn("todavía no tiene la clave del equipo", solo_texto(r["resultado"]))

    def test_cambiar_de_tambo_con_cambios_sin_guardar_lee_el_otro(self):
        self.jetson_viva()
        otro = json.loads(json.dumps(self.ver()))
        otro["tambo"] = "san_jose"
        otro["jetson"] = {"host": "192.168.1.70", "puerto": 8780, "camaras": [], "procesos": {}, "version": 0}
        otro["con_clave"] = False
        r = self.correr(r"""
            await cargar();
            escribir({ campo: 'host' }, '10.0.0.9');
            window.cargarIaEquipo(); await respirar();              // el mismo tambo con cambios sin guardar: no se pisa
            const mismo = buscar({ campo: 'host' }).value;
            tamboActual = 'san_jose';
            responder('GET /api/ia/equipo', datos.otro);
            window.cargarIaEquipo(); await respirar();              // otro tambo: se lee el suyo
            salida({ mismo, host: buscar({ campo: 'host' }).atributos.value, lecturas: en('/api/ia/equipo').length });
        """, equipo=self.ver(), probar=self.probar(), otro=otro)
        self.assertEqual(r["mismo"], "10.0.0.9")
        self.assertEqual((r["host"], r["lecturas"]), ("192.168.1.70", 2))


# ---------------------------------------------------------------------------------------------------------------- fechas
class LasFechas(Base):
    def test_el_dia_de_la_semana_y_la_hora_salen_de_la_misma_conversion(self):
        casos = {"2026-12-14T01:30:00+00:00": "dom 13/12 22:30", "2026-12-14T01:30:00-03:00": "lun 14/12 01:30",
                 "2026-12-13T22:40:00": "dom 13/12 22:40", "2026-12-14T00:05:00+00:00": "dom 13/12 21:05"}
        for texto_fecha, esperado in casos.items():
            with self.subTest(fecha=texto_fecha):
                e = estado()
                e["lactia"]["ultimo_envio_ok"] = texto_fecha
                self.jetson_viva(e)
                t = solo_texto(self.abrir(probar=self.probar())["resultado"])
                self.assertIn(f"Último envío a LactIA {esperado}", t)

    def test_una_fecha_que_no_se_entiende_no_rompe_nada(self):
        e = estado()
        e["lactia"]["ultimo_envio_ok"] = "ayer a la tarde"
        self.jetson_viva(e)
        self.assertIn("Último envío a LactIA —", solo_texto(self.abrir(probar=self.probar())["resultado"]))


# ---------------------------------------------------------------------------------------------------------------- el guion y la página
# Lo único que entra a un texto HTML sin pasar por escHtml, y por qué (además de lo que ya acepta `tests.test_ia_js.es_segura`: `escHtml(…)`,
# `enc(x)` y la elección entre dos textos fijos). Una `${…}` nueva que no sea de estas formas hace fallar la prueba: se la escapa, o se la suma
# acá con su motivo.
SIN_ESCAPAR = {
    "c.k", "n",                                                  # números: el número interno de cada cámara y el de cada puerta (1 a 9)
    "queTiene", "desde", "datos", "problemas", "pendiente",       # piezas armadas más arriba con estas mismas reglas (cada dato viene con escHtml)
    "nuevoId", "camposDe(c)", "camarasDe", "marcas", "campoCamara",              # el HTML de los campos de una cámara y de las opciones, armado con escHtml adentro
    "clase",                                                      # sale de una tabla fija de la propia pantalla (o de un texto fijo)
    "celdas", "como", "diasElegibles", "avisos", "ultimo",        # «Ponerle el número de vaca con DelPro»: piezas armadas más arriba con estas mismas reglas
    "htmlDeCifras(r, simulada)", "htmlDeOrdenos(r)",              # (cada dato adentro pasa por escHtml)
    "opciones(E.catalogo.roles, c.rol)", "opciones(protocolos, c.protocolo)",
    "opciones(E.catalogo.identificaciones, p.identificacion)",    # `opciones` escapa cada valor y cada nombre adentro
    "DIAS_SEM[d.getDay()]", "dos(d.getDate())", "dos(d.getMonth() + 1)", "dos(d.getHours())", "dos(d.getMinutes())",     # la fecha: una tabla fija y números
    "Date.now()", "r.status",                                     # números
}


def segura(expr: str) -> bool:
    return es_segura(expr) or " ".join(expr.split()) in SIN_ESCAPAR


class ElGuion(unittest.TestCase):
    def test_nada_de_lo_que_viene_del_servidor_entra_a_un_texto_html_sin_escapar(self):
        interpolados = interpolaciones(guion())
        self.assertGreater(len(interpolados), 40)                     # que de verdad se esté mirando el guion
        for expr in interpolados:
            with self.subTest(expr=" ".join(expr.split())[:80]):
                self.assertTrue(segura(expr), "pasalo por escHtml(…) o, si es un número o un texto fijo, sumalo a SIN_ESCAPAR con su motivo")

    def test_el_revisor_de_interpolaciones_atrapa_lo_que_no_se_escapa(self):
        def todo_seguro(fuente):
            return all(segura(e) for e in interpolaciones(fuente))
        self.assertTrue(todo_seguro("`<b>${escHtml(r.problema)}</b> ${vivo ? 'Sí' : 'No'}`"))
        self.assertFalse(todo_seguro("`<b>${r.problema}</b>`"))
        self.assertFalse(todo_seguro("`<td>${c.nombre}</td>`"))
        self.assertFalse(todo_seguro("`${escHtml(a) + b}`"))

    def test_las_funciones_de_index_que_usa_existen(self):
        usa = set(re.findall(r"\b(pedirJSON|escHtml|tamboActual|tambosInfo)\b", guion()))
        self.assertEqual(usa, {"pedirJSON", "escHtml", "tamboActual", "tambosInfo"})
        with io.StringIO(pagina_web.fuente()) as f:
            index = f.read()
        for patron in (r"async function pedirJSON\(", r"function escHtml\(", r"\b(let|const|var) tambosInfo\b", r"\b(let|const|var) tamboActual\b"):
            with self.subTest(patron=patron):
                self.assertRegex(index, patron)

    def test_cada_boton_del_html_tiene_su_manejador_y_cada_manejador_su_boton(self):
        fuente = guion()
        en_html = set(re.findall(r'data-accion="([\w-]+)"', fuente))
        manejados = set(re.findall(r"case '([\w-]+)':", fuente))
        self.assertEqual(en_html, manejados)

    def test_cada_campo_con_data_c_lo_atiende_la_funcion_que_anota_lo_escrito(self):
        fuente = guion()
        campos = set(re.findall(r'data-c="(\w+)"', fuente))
        anotar = re.search(r"function anotar\(el\) \{(.*?)\n  \$\('iaeq-cuerpo'\)\.addEventListener", fuente, re.S).group(1)
        atendidos = set(re.findall(r"'(\w+)'", anotar))
        self.assertGreaterEqual(len(campos), 12)
        self.assertEqual(campos - atendidos, set())

    def test_el_guion_no_toca_nada_de_afuera_de_su_tarjeta_salvo_lo_que_se_le_da(self):
        fuente = guion()
        ids = set(re.findall(r"\$\('([\w-]+)'\)", fuente))
        ids |= set(re.findall(r"getElementById\('([\w-]+)'\)", fuente))
        propios = {i for i in ids if i.startswith("iaeq-") or i == "config-ia-equipo-card"}
        self.assertEqual(ids - propios, {"iaan-equipo"})                       # la tarjeta de arriba, donde se genera la clave


class ElEstilo(unittest.TestCase):
    def test_un_campo_no_puede_ser_mas_ancho_que_la_pantalla(self):
        """Un desplegable con una opción larga («Cruzando la hora con las lecturas de la puerta de DelPro») hacía a su campo —un elemento flex que se
        ajusta al contenido— más ancho que un celular (386 px en uno de 375), y toda la página se corría a un costado. Las pruebas no tienen motor de
        maquetado: se mira que el tope siga en la regla del campo."""
        regla = re.search(r"#config-ia-equipo-card \.iaeq-campo \{([^}]*)\}", plantilla())
        self.assertIsNotNone(regla, "no está la regla de los campos de la tarjeta")
        cuerpo = " ".join(regla.group(1).split())
        self.assertIn("max-width: 100%", cuerpo)
        self.assertIn("min-width: 0", cuerpo)


class LaPagina(BaseEquipo):
    def test_la_pagina_incluye_la_tarjeta_y_su_guion_ya_sin_marcas_de_jinja(self):
        r = self.admin.get(f"/?tambo={TAMBO}")
        self.assertEqual(r.status_code, 200)
        pagina = pagina_web.unir(r.get_data(as_text=True))
        self.assertEqual(pagina.count('id="config-ia-equipo-card"'), 1)
        self.assertRegex(pagina, r'<section class="card" id="config-ia-equipo-card" hidden>')
        self.assertIn("window.cargarIaEquipo = cargar;", pagina)
        self.assertNotIn("{% raw %}", pagina)
        self.assertNotIn("{% endraw %}", pagina)
        self.assertRegex(pagina, r"config-ia-equipo-card[\s\S]{0,300}'ia_analiticas'")                       # la solapa «🧠 IA» la muestra y la oculta
        self.assertRegex(pagina, r"window\.cargarIaEquipo\?\.\(\);")                                            # y la carga al abrirla y al cambiar de tambo

    def test_el_operario_no_recibe_la_tarjeta_ni_su_guion_ni_la_solapa(self):
        """La página del operario solo trae la referencia que el manejador de solapas hace por nombre (`getElementById`): ni la tarjeta, ni el
        código que habla con las rutas de administrador, ni el botón de la solapa «🧠 IA»."""
        admin = pagina_web.unir(self.admin.get(f"/?tambo={TAMBO}").get_data(as_text=True))
        operario = self.operario.get(f"/?tambo={TAMBO}")
        self.assertEqual(operario.status_code, 200)
        operario = pagina_web.unir(operario.get_data(as_text=True))
        self.assertIn('data-tab="ia_analiticas"', admin)
        self.assertEqual(admin.count("window.cargarIaEquipo = cargar;"), 1)
        for lo_que_no_tiene in ('id="config-ia-equipo-card"', "window.cargarIaEquipo = cargar;", 'data-tab="ia_analiticas"', 'id="iaeq-cuerpo"',
                                "/api/ia/equipo?tambo="):
            self.assertNotIn(lo_que_no_tiene, operario, lo_que_no_tiene)

    def test_se_incluye_justo_donde_se_incluye_la_tarjeta_de_la_ia(self):
        with io.StringIO(pagina_web.fuente()) as f:
            index = f.read()
        self.assertIn("{% include '_ia_config.html' %}{% include '_ia_equipo.html' %}", index)


# ---------------------------------------------------------------------------------------------------------------- ponerle el número con DelPro
DIAS_SEMANA = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def con_puntos(n) -> str:
    """12345 -> '12.345', como la pantalla."""
    return f"{n:,}".replace(",", ".")


def coma(v) -> str:
    """2.5 -> '2,5' y 2.0 -> '2', como la pantalla."""
    return f"{v:g}".replace(".", ",")


def porcentaje(n, total) -> int:
    return int(100 * n / total + 0.5)                      # como Math.round


def fecha_vista(iso: str) -> str:
    """'2026-12-13T22:30:00' -> 'dom 13/12 22:30': como la muestra la pantalla."""
    d = datetime.datetime.fromisoformat(iso)
    return f"{DIAS_SEMANA[d.weekday()]} {d:%d/%m %H:%M}"


def cifras(html: str) -> dict:
    """Las cifras «rótulo → valor» del bloque, tal como se ven."""
    return dict(re.findall(r'<div><span class="k">([^<]+)</span><span>([^<]*)</span></div>', html))


def ordenos_vistos(html: str) -> list:
    """Cada fila de la tabla de ordeños, de arriba para abajo: [cuándo, pasadas, con número, cómo salió]."""
    cuerpo = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    if not cuerpo:
        return []
    return [[solo_texto(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", fila, re.S)] for fila in re.findall(r"<tr>(.*?)</tr>", cuerpo.group(1), re.S)]


def cifras_esperadas(s: dict) -> dict:
    """Lo que tiene que decir el bloque de un resumen de `ia_identificacion.identificar`."""
    pct = f" ({porcentaje(s['identificadas'], s['pasadas'])} %)" if s["pasadas"] else ""
    cifras = {"Pasadas revisadas": con_puntos(s["pasadas"]), "Con número de vaca": con_puntos(s["identificadas"]) + pct,
              "Dudosas: no se puso ninguno": con_puntos(s["ambiguas"]), "Sin lectura de la puerta": con_puntos(s["sin_lectura"]),
              "Con lectura sin número de vaca": con_puntos(s["sin_numero"]), "En ordeños que no se pudieron cruzar": con_puntos(s["sin_cruce"]),
              "Esperando que DelPro tenga más lecturas": con_puntos(s["pendientes"])}
    if s["rehecho"]:
        cifras["Números que se desharían" if s["simulado"] else "Números deshechos para volver a calcular"] = con_puntos(s["deshechas"])
    return cifras


@unittest.skipUnless(NODE, "no hay node")
class BaseIdent(BaseIdentificacion, Base):
    """«Ponerle el número de vaca con DelPro» con las respuestas de verdad de las rutas, un ordeño de mentira ya guardado y la puerta de DelPro de
    mentira (`BaseIdentificacion`). Identificar no le habla a la Jetson y acá tampoco: no se usa `jetson_viva`, y `con_jetson` es el de
    `BaseIdentificacion` (solo guarda la configuración, con DelPro para ponerle el número a la vaca)."""

    def setUp(self):
        super().setUp()
        self.con_jetson()

    def bloque(self, **datos) -> str:
        """El HTML del bloque de renguera al abrir la pantalla."""
        datos.setdefault("equipo", self.ver())
        datos.setdefault("probar", None)
        return self.correr(r"""
            await cargar();
            salida({ bloque: texto('iaeq-ident-renguera') });
        """, **datos)["bloque"]


class PonerleElNumeroConDelPro(BaseIdent):
    def test_cuenta_las_pasadas_y_deja_elegir_que_se_hace(self):
        b = self.bloque()
        t = solo_texto(b)
        n = re.escape(con_puntos(len(self.pasadas)))
        self.assertIn("Ponerle el número de vaca con DelPro", t)
        self.assertRegex(t, rf"Últimos 7 días \(desde \w{{3}} \d\d/\d\d \d\d:\d\d\): {n} pasadas\. Con el número que mandó el equipo: 0\. "
                            rf"Con el número que puso DelPro: 0\. Sin número: {n}\.")
        self.assertIn("Solo lee la base de DelPro, no se conecta a ningún equipo.", t)
        self.assertIn("además lo repite sola cada 30 minutos con las pasadas de los últimos 2 días", t)
        self.assertIn("Todavía no se identificó nada.", t)
        f = Formulario(b)
        dias = f.uno(data_ident="renguera", data_que="dias")
        self.assertEqual([(o["value"], o["texto"]) for o in dias["opciones"]],
                         [("1", "1 día"), ("2", "2 días"), ("3", "3 días"), ("7", "7 días"), ("14", "14 días")])
        self.assertEqual(f.valor(data_ident="renguera", data_que="dias"), "7")
        self.assertFalse(f.valor(data_ident="renguera", data_que="rehacer"))
        self.assertEqual([f.uno(data_accion=a, data_ident="renguera")["apagado"] for a in ("probar-identificacion", "identificar")], [False, False])

    def test_identificar_ahora_manda_lo_elegido_y_muestra_lo_que_salio(self):
        equipo = self.ver()
        real = self.identificar({"dias": 3}).get_json()                  # lo que contesta el servidor de verdad (y deja guardado)
        r = self.correr(r"""
            await cargar();
            elegir({ ident: 'renguera', que: 'dias' }, '3');
            const clic = tocar({ accion: 'identificar', ident: 'renguera' }); await respirar();
            salida({ clic, pedidos: en('/api/ia/identificacion', 'POST').map(p => ({ url: p.url, cuerpo: p.cuerpo })), bloque: texto('iaeq-ident-renguera') });
        """, equipo=equipo, probar=None, rutas={"POST /api/ia/identificacion": real})
        self.assertTrue(r["clic"])
        self.assertEqual(r["pedidos"], [{"url": f"/api/ia/identificacion?tambo={TAMBO}",
                                         "cuerpo": {"analitica": "renguera", "dias": 3, "rehacer": False, "simular": False}}])
        s, t = real["resumen"], solo_texto(r["bloque"])
        self.assertGreater(s["identificadas"], 0)                         # que la prueba mire algo
        self.assertIn(f"La última vez · {fecha_vista(s['cuando'])} · a pedido · 3 días", t)
        self.assertNotIn("Así saldría", t)
        self.assertEqual(cifras(r["bloque"]), cifras_esperadas(s))
        puso = real["identificacion"]["analiticas"]["renguera"]["pasadas"]["por_delpro"]
        self.assertEqual(puso, s["identificadas"])
        self.assertIn(f"Con el número que puso DelPro: {con_puntos(puso)}.", t)          # el conteo de arriba es el de DESPUÉS de identificar
        self.assertIn(f"La base de DelPro llega hasta {fecha_vista(s['ultima_lectura'])}.", t)
        o = s["ordenos"][-1]
        self.assertEqual(ordenos_vistos(r["bloque"]), [[
            f"{fecha_vista(o['desde'])} a {fecha_vista(o['hasta'])[-5:]}", con_puntos(o["pasadas"]), con_puntos(o["identificadas"]),
            f"Diferencia de hora {coma(o['desfase_s'])} s, desvío {coma(o['sigma_s'])} s; encajan el {porcentaje(o['encajan'], 1)} % de las pasadas."]])

    def test_el_resumen_que_quedo_guardado_se_ve_al_abrir(self):
        real = self.identificar({"dias": 2}).get_json()
        b = self.bloque()                                                  # se abre de nuevo: lo de la última vez viene del servidor
        t = solo_texto(b)
        self.assertIn(f"La última vez · {fecha_vista(real['resumen']['cuando'])} · a pedido · 2 días", t)
        self.assertEqual(cifras(b), cifras_esperadas(real["resumen"]))
        self.assertNotIn("Todavía no se identificó nada.", t)

    def test_probar_sin_guardar_muestra_lo_que_saldria_y_lo_guardado_no_cambia(self):
        equipo = self.ver()
        prueba = self.identificar({"simular": True}).get_json()          # no escribe nada
        real = self.identificar({}).get_json()                            # esta sí
        r = self.correr(r"""
            responder('POST /api/ia/identificacion', datos.prueba);
            await cargar();
            tocar({ accion: 'probar-identificacion', ident: 'renguera' }); await respirar();
            const probado = texto('iaeq-ident-renguera');
            responder('POST /api/ia/identificacion', datos.real);
            tocar({ accion: 'identificar', ident: 'renguera' }); await respirar();
            salida({ probado, hecho: texto('iaeq-ident-renguera'), cuerpos: en('/api/ia/identificacion', 'POST').map(p => p.cuerpo) });
        """, equipo=equipo, probar=None, prueba=prueba, real=real)
        base = {"analitica": "renguera", "dias": 7, "rehacer": False}
        self.assertEqual(r["cuerpos"], [{**base, "simular": True}, {**base, "simular": False}])
        t = solo_texto(r["probado"])
        self.assertIn(f"Así saldría (no se guardó nada) · {fecha_vista(prueba['resumen']['cuando'])} · a pedido · 7 días", t)
        self.assertNotIn("La última vez", t)
        self.assertEqual(cifras(r["probado"]), cifras_esperadas(prueba["resumen"]))
        self.assertIn("Con el número que puso DelPro: 0.", t)              # lo guardado sigue igual: una prueba no escribe
        t = solo_texto(r["hecho"])
        self.assertIn("La última vez", t)
        self.assertNotIn("Así saldría", t)                                  # y la de verdad reemplaza a la prueba
        self.assertIn(f"Con el número que puso DelPro: {con_puntos(real['resumen']['identificadas'])}.", t)

    def test_rehacer_se_manda_y_cuenta_los_numeros_que_se_deshacen(self):
        self.identificar({})                                               # DelPro ya les puso número a las pasadas
        equipo = self.ver()
        prueba = self.identificar({"rehacer": True, "simular": True}).get_json()
        real = self.identificar({"rehacer": True}).get_json()
        r = self.correr(r"""
            await cargar();
            tildar({ ident: 'renguera', que: 'rehacer' }, true);
            responder('POST /api/ia/identificacion', datos.prueba);
            tocar({ accion: 'probar-identificacion', ident: 'renguera' }); await respirar();
            const probado = texto('iaeq-ident-renguera');
            responder('POST /api/ia/identificacion', datos.real);
            tocar({ accion: 'identificar', ident: 'renguera' }); await respirar();
            salida({ probado, hecho: texto('iaeq-ident-renguera'), cuerpos: en('/api/ia/identificacion', 'POST').map(p => p.cuerpo) });
        """, equipo=equipo, probar=None, prueba=prueba, real=real)
        self.assertEqual([c["rehacer"] for c in r["cuerpos"]], [True, True])
        self.assertGreater(prueba["resumen"]["deshechas"], 0)
        self.assertEqual(cifras(r["probado"]), cifras_esperadas(prueba["resumen"]))
        self.assertEqual(cifras(r["hecho"]), cifras_esperadas(real["resumen"]))
        self.assertEqual(cifras(r["probado"])["Números que se desharían"], con_puntos(prueba["resumen"]["deshechas"]))
        self.assertIn("Números deshechos para volver a calcular", cifras(r["hecho"]))

    def test_lo_elegido_sobrevive_a_volver_a_leer_la_pantalla(self):
        r = self.correr(r"""
            await cargar();
            elegir({ ident: 'renguera', que: 'dias' }, '14');
            tildar({ ident: 'renguera', que: 'rehacer' }, true);
            await cargar();                                                 // la solapa se vuelve a abrir: se lee todo de nuevo
            salida({ lecturas: en('/api/ia/equipo').length, dias: buscar({ ident: 'renguera', que: 'dias' }).value,
                     rehacer: buscar({ ident: 'renguera', que: 'rehacer' }).checked });
        """, equipo=self.ver(), probar=None)
        self.assertEqual(r, {"lecturas": 2, "dias": "14", "rehacer": True})

    def test_cada_ordeno_se_ve_con_su_hora_y_por_que_no_se_pudo_cruzar(self):
        equipo = self.ver()
        real = self.identificar({"simular": True}).get_json()
        bueno = real["resumen"]["ordenos"][0]
        malos = [dict(bueno, desde=f"2026-12-1{i}T05:10:00", hasta=f"2026-12-1{i}T07:40:00", pasadas=12 + i, identificadas=0, motivo=m,
                      desfase_s=None, sigma_s=None, z=None, encajan=None) for i, m in enumerate(ident.MOTIVOS)]
        real["resumen"]["ordenos"] = malos + [bueno]                       # del más viejo al más nuevo, como los manda el servidor
        equipo["identificacion"]["analiticas"]["renguera"]["resumen"] = real["resumen"]
        filas = ordenos_vistos(self.bloque(equipo=equipo))
        esperadas = [[f"{fecha_vista(o['desde'])} a {fecha_vista(o['hasta'])[-5:]}", con_puntos(o["pasadas"]), con_puntos(o["identificadas"]),
                      ident.MOTIVOS[o["motivo"]]] for o in reversed(malos)]
        esperadas.insert(0, [f"{fecha_vista(bueno['desde'])} a {fecha_vista(bueno['hasta'])[-5:]}", con_puntos(bueno["pasadas"]),
                             con_puntos(bueno["identificadas"]),
                             f"Diferencia de hora {coma(bueno['desfase_s'])} s, desvío {coma(bueno['sigma_s'])} s; "
                             f"encajan el {porcentaje(bueno['encajan'], 1)} % de las pasadas."])
        self.assertEqual(filas, esperadas)                                   # el más nuevo arriba, y cada motivo con su texto

    def test_sin_pasadas_ni_nada_que_mostrar(self):
        equipo = self.ver(OTRO)
        real = self.identificar(tambo=OTRO).get_json()                       # este tambo no tiene ninguna pasada
        self.assertEqual(real["resumen"]["pasadas"], 0)
        r = self.correr(r"""
            await cargar();
            const antes = texto('iaeq-ident-renguera');
            tocar({ accion: 'identificar', ident: 'renguera' }); await respirar();
            salida({ antes, despues: texto('iaeq-ident-renguera') });
        """, tambo=OTRO, equipo=equipo, probar=None, rutas={"POST /api/ia/identificacion": real})
        self.assertIn("Todavía no llegó ninguna pasada de la cámara en los últimos 7 días.", solo_texto(r["antes"]))
        t = solo_texto(r["despues"])
        self.assertIn("No había pasadas sin número en esos días.", t)
        self.assertEqual(cifras(r["despues"]), {})
        self.assertEqual(ordenos_vistos(r["despues"]), [])

    def test_si_no_se_pudieron_contar_las_pasadas_lo_dice(self):
        equipo = self.ver()
        equipo["identificacion"]["analiticas"]["renguera"] = {"pasadas": None, "resumen": None}      # la base de eventos estaba ocupada
        b = self.bloque(equipo=equipo)
        self.assertIn("No se pudieron contar las pasadas: la base de eventos está ocupada.", solo_texto(b))
        self.assertFalse(Formulario(b).uno(data_accion="identificar")["apagado"])                     # pero se puede identificar igual

    def test_un_servidor_sin_esta_parte_no_rompe_la_pantalla(self):
        equipo = self.ver()
        del equipo["identificacion"]
        self.assertEqual(self.bloque(equipo=equipo), "")


class CuandoSePuedeIdentificar(BaseIdent):
    def test_con_cambios_sin_guardar_los_botones_esperan_y_no_se_manda_nada(self):
        equipo = self.ver()
        r = self.correr(r"""
            await cargar();
            const botones = () => [buscar({ accion: 'probar-identificacion', ident: 'renguera' }).disabled, buscar({ accion: 'identificar', ident: 'renguera' }).disabled];
            const antes = botones();
            escribir({ campo: 'host' }, '192.168.1.99');
            const conOtraDireccion = { botones: botones(), aviso: plano('iaeq-ident-renguera'),
                                       clics: [tocar({ accion: 'identificar', ident: 'renguera' }), tocar({ accion: 'probar-identificacion', ident: 'renguera' })] };
            escribir({ campo: 'host' }, datos.host);                       // vuelve a lo que estaba guardado: ya no hay cambios
            const vuelto = botones();
            elegir({ a: 'renguera', c: 'identificacion' }, 'ninguna');     // y un cambio en otra parte de la tarjeta también cuenta
            const conOtroNumero = botones();
            elegir({ a: 'renguera', c: 'identificacion' }, 'delpro');
            salida({ antes, conOtraDireccion, vuelto, conOtroNumero, al_final: botones(), pedidos: en('/api/ia/identificacion', 'POST').length });
        """, equipo=equipo, probar=None, host=equipo["jetson"]["host"])
        self.assertEqual(r["antes"], [False, False])
        self.assertEqual(r["conOtraDireccion"]["botones"], [True, True])
        self.assertIn("Hay cambios sin guardar: guardalos primero, porque se identifica con lo que está guardado.", r["conOtraDireccion"]["aviso"])
        self.assertEqual(r["conOtraDireccion"]["clics"], [False, False])
        self.assertEqual(r["vuelto"], [False, False])
        self.assertEqual(r["conOtroNumero"], [True, True])
        self.assertEqual(r["al_final"], [False, False])
        self.assertEqual(r["pedidos"], 0)

    def test_con_el_archivo_danado_no_se_identifica(self):
        with open(ia_analiticas.RUTA, "w", encoding="utf-8") as f:
            f.write("{esto no es json")
        r = self.correr(r"""
            await cargar();
            salida({ botones: [buscar({ accion: 'probar-identificacion', ident: 'renguera' }).disabled, buscar({ accion: 'identificar', ident: 'renguera' }).disabled],
                     clics: [tocar({ accion: 'identificar', ident: 'renguera' }), tocar({ accion: 'probar-identificacion', ident: 'renguera' })], pedidos: resumen() });
        """, equipo=self.ver(), probar=None)
        self.assertEqual(r["botones"], [True, True])
        self.assertEqual(r["clics"], [False, False])
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo"])

    def test_si_el_analisis_no_usa_delpro_explica_donde_cambiarlo_y_al_guardar_aparece(self):
        self.con_jetson(identificacion="ninguna")
        equipo = self.ver()
        inicio = self.instantanea()
        guardado = self.guardar(procesos={"renguera": {"identificacion": "delpro"}})
        self.restaurar(inicio)
        r = self.correr(r"""
            await cargar();
            const sin = texto('iaeq-ident-renguera');
            elegir({ a: 'renguera', c: 'identificacion' }, 'delpro');       // todavía sin guardar: el bloque sigue con lo que está guardado
            const sinGuardar = texto('iaeq-ident-renguera');
            tocar('guardar'); await respirar();
            salida({ sin, sinGuardar, guardado: texto('iaeq-ident-renguera'),
                     enviado: en('/api/ia/equipo', 'POST')[0].cuerpo.cambios.procesos.renguera.identificacion });
        """, equipo=equipo, probar=None, guardado=guardado)
        self.assertEqual(r["enviado"], "delpro")
        for html in (r["sin"], r["sinGuardar"]):
            self.assertIn("Para ponerle el número de vaca con DelPro, elegí esa opción en «Cómo se le pone el número a la vaca» y guardá.", solo_texto(html))
            self.assertEqual(Formulario(html).todos(data_accion="identificar"), [])
        t = solo_texto(r["guardado"])
        self.assertIn("Ponerle el número de vaca con DelPro", t)
        self.assertFalse(Formulario(r["guardado"]).uno(data_accion="identificar")["apagado"])

    def test_un_error_se_ve_y_se_puede_volver_a_intentar(self):
        with mock.patch.object(ident, "leer_lecturas", side_effect=ident.DelProError("No se pudo leer la base de DelPro: sin conexión.")):
            malo = self.identificar({})
        self.assertEqual(malo.status_code, 502)
        real = self.identificar({}).get_json()
        r = self.correr(r"""
            await cargar();
            fallar('POST /api/ia/identificacion', datos.error);
            tocar({ accion: 'identificar', ident: 'renguera' }); await respirar();
            const fallo = { bloque: texto('iaeq-ident-renguera'),
                            botones: [buscar({ accion: 'probar-identificacion', ident: 'renguera' }).disabled, buscar({ accion: 'identificar', ident: 'renguera' }).disabled] };
            responder('POST /api/ia/identificacion', datos.real);
            tocar({ accion: 'identificar', ident: 'renguera' }); await respirar();
            salida({ fallo, despues: texto('iaeq-ident-renguera') });
        """, equipo=self.ver(), probar=None, error=malo.get_json()["error"], real=real)
        fallo = r["fallo"]
        self.assertIn(f'<div class="iaeq-problema">{malo.get_json()["error"]}</div>', fallo["bloque"])
        self.assertNotIn("Identificando", solo_texto(fallo["bloque"]))                                 # ya no está «identificando»
        self.assertEqual(fallo["botones"], [False, False])                                              # y se puede volver a intentar
        self.assertNotIn("iaeq-problema", r["despues"])                                                 # al reintentar, el error se va
        self.assertIn("La última vez", solo_texto(r["despues"]))

    def test_mientras_identifica_no_se_puede_volver_a_tocar_ni_se_vuelve_a_leer(self):
        real = self.identificar({}).get_json()
        r = self.correr(r"""
            await cargar();
            retener.add('POST /api/ia/identificacion');
            tocar({ accion: 'identificar', ident: 'renguera' }); await respirar();
            const durante = { bloque: texto('iaeq-ident-renguera'),
                              botones: [buscar({ accion: 'probar-identificacion', ident: 'renguera' }).disabled, buscar({ accion: 'identificar', ident: 'renguera' }).disabled] };
            const otroToque = [tocar({ accion: 'identificar', ident: 'renguera' }), tocar({ accion: 'probar-identificacion', ident: 'renguera' })];
            await cargar();                                                 // la solapa se vuelve a abrir mientras tanto: no se lee de nuevo
            const lecturas = en('/api/ia/equipo').length;
            colgados[0].soltar(); await respirar();
            salida({ durante, otroToque, lecturas, pedidos: en('/api/ia/identificacion', 'POST').length,
                     despues: texto('iaeq-ident-renguera'), botones: [buscar({ accion: 'identificar', ident: 'renguera' }).disabled] });
        """, equipo=self.ver(), probar=None, rutas={"POST /api/ia/identificacion": real})
        self.assertEqual(r["durante"]["botones"], [True, True])
        self.assertIn("Identificando… puede tardar un rato: lee la base de DelPro.", solo_texto(r["durante"]["bloque"]))
        self.assertEqual(r["otroToque"], [False, False])
        self.assertEqual((r["lecturas"], r["pedidos"]), (1, 1))
        self.assertIn("La última vez", solo_texto(r["despues"]))
        self.assertEqual(r["botones"], [False])

    def test_probar_sin_guardar_dice_que_esta_probando(self):
        r = self.correr(r"""
            await cargar();
            retener.add('POST /api/ia/identificacion');
            tocar({ accion: 'probar-identificacion', ident: 'renguera' }); await respirar();
            const durante = texto('iaeq-ident-renguera');
            colgados[0].soltar(datos.real); await respirar();
            salida({ durante });
        """, equipo=self.ver(), probar=None, real=self.identificar({"simular": True}).get_json())
        self.assertIn("Probando sin guardar… puede tardar un rato", solo_texto(r["durante"]))

    def test_si_se_cambia_de_tambo_mientras_tanto_la_respuesta_vieja_no_se_pinta(self):
        real = self.identificar({}).get_json()
        r = self.correr(r"""
            await cargar();
            retener.add('POST /api/ia/identificacion');
            tocar({ accion: 'identificar', ident: 'renguera' }); await respirar();
            tamboActual = 'san_jose';
            responder('GET /api/ia/equipo', datos.otro);
            window.cargarIaEquipo(); await respirar();                       // el otro tambo termina de leerse
            colgados[0].soltar(datos.real); await respirar();                // y recién después llega la respuesta del primero
            const enseguida = texto('iaeq-ident-renguera');
            escribir({ campo: 'host' }, '10.0.0.9');                          // algo que obliga a volver a escribir el bloque con lo que tenga guardado en memoria
            salida({ tambo: plano('iaeq-tambo'), enseguida, repintado: texto('iaeq-ident-renguera'),
                     botones: [buscar({ accion: 'identificar', ident: 'renguera' }).disabled] });
        """, equipo=self.ver(), probar=None, otro=self.ver(OTRO), real=real)
        self.assertEqual(r["tambo"], "Tambo Dos")
        for html in (r["enseguida"], r["repintado"]):                         # ni al momento ni cuando se vuelve a escribir: el estado del otro tambo no se contamina
            t = solo_texto(html)
            self.assertIn("Todavía no se identificó nada.", t)
            self.assertNotIn("La última vez", t)
        self.assertEqual(r["botones"], [True])                                  # (con la dirección tocada esperan al guardado, pero no por una identificación que siga en curso)
        self.assertNotIn("Identificando", solo_texto(r["repintado"]))

    def test_lo_elegido_en_un_tambo_no_pasa_al_otro(self):
        r = self.correr(r"""
            await cargar();
            elegir({ ident: 'renguera', que: 'dias' }, '14');
            tildar({ ident: 'renguera', que: 'rehacer' }, true);
            tamboActual = 'san_jose';
            responder('GET /api/ia/equipo', datos.otro);
            window.cargarIaEquipo(); await respirar();
            salida({ tambo: plano('iaeq-tambo'), dias: buscar({ ident: 'renguera', que: 'dias' }).value,
                     rehacer: buscar({ ident: 'renguera', que: 'rehacer' }).checked });
        """, equipo=self.ver(), probar=None, otro=self.ver(OTRO))
        self.assertEqual(r, {"tambo": "Tambo Dos", "dias": "7", "rehacer": False})


@unittest.skipUnless(NODE, "no hay node")
class IdentificarDePuntaAPunta(BaseIdent):
    """La pantalla de verdad contra un servidor de LactIA de verdad (en 127.0.0.1): lo único de mentira son las pasadas de la cámara que ya
    estaban guardadas y la puerta de DelPro."""

    def setUp(self):
        super().setUp()
        from werkzeug.serving import make_server
        self.servidor = make_server("127.0.0.1", 0, app.app, threaded=True)
        self.hilo = threading.Thread(target=self.servidor.serve_forever, daemon=True)
        self.hilo.start()
        self.addCleanup(self.cerrar)
        self.base = f"http://127.0.0.1:{self.servidor.server_port}"
        self.cookie = "session=" + self.admin.get_cookie("session").value

    def cerrar(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.hilo.join(timeout=5)

    def test_probar_sin_guardar_y_despues_identificar(self):
        r = self.correr(r"""
            await cargar();
            await hasta(() => /Ponerle el número/.test(plano('iaeq-ident-renguera') || ''), 'el bloque de identificación');
            const abierta = texto('iaeq-ident-renguera');
            tocar({ accion: 'probar-identificacion', ident: 'renguera' });
            await hasta(() => /Así saldría/.test(plano('iaeq-ident-renguera') || ''), 'la prueba');
            const probada = texto('iaeq-ident-renguera');
            tocar({ accion: 'identificar', ident: 'renguera' });
            await hasta(() => /La última vez/.test(plano('iaeq-ident-renguera') || ''), 'identificar');
            await hasta(() => pedidos.every(p => p.codigo !== undefined), 'que terminen los pedidos');
            salida({ abierta, probada, hecha: texto('iaeq-ident-renguera'),
                     pedidos: pedidos.map(p => `${p.metodo} ${p.ruta} ${p.codigo}`), cuerpos: en('/api/ia/identificacion', 'POST').map(p => p.cuerpo) });
        """, servidor=SERVIDOR_REAL, base=self.base, cookie=self.cookie)
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo 200", "POST /api/ia/identificacion 200", "POST /api/ia/identificacion 200"])
        self.assertEqual([c["simular"] for c in r["cuerpos"]], [True, False])
        n = len(self.pasadas)
        self.assertIn(f"Sin número: {con_puntos(n)}.", solo_texto(r["abierta"]))
        self.assertIn("Con el número que puso DelPro: 0.", solo_texto(r["probada"]))                  # la prueba no escribió nada
        # lo que quedó en la base es lo que dice la pantalla
        hechas = self.cuentas()
        self.assertGreater(hechas["por_delpro"], 0)
        self.assertEqual(hechas["por_delpro"] + hechas["sin_numero"], n)
        t = solo_texto(r["hecha"])
        self.assertIn(f"Con el número que puso DelPro: {con_puntos(hechas['por_delpro'])}. Sin número: {con_puntos(hechas['sin_numero'])}.", t)
        self.assertEqual(cifras(r["hecha"])["Pasadas revisadas"], con_puntos(n))
        self.assertTrue(cifras(r["hecha"])["Con número de vaca"].startswith(con_puntos(hechas["por_delpro"])))


# ---------------------------------------------------------------------------------------------------------------- texto hostil
@unittest.skipUnless(NODE, "no hay node")
class LoQueVieneDelServidorNuncaEsHtml(Base):
    """A cada campo que la pantalla lee del servidor se le pone una etiqueta con un manejador de eventos y una comilla que cierra el
    atributo: tiene que verse como texto, sin etiquetas ni atributos nuevos. Se revisa de dos maneras: cada HTML que la pantalla ESCRIBIÓ (con
    un lector de HTML independiente, el de Python) y el árbol de elementos que quedó."""

    def hostiles(self, con_problema: bool):
        """Las respuestas reales con ese texto en todo lo que la pantalla muestra."""
        self.jetson_viva()
        equipo, probar = self.ver(), self.probar()
        cat = equipo["catalogo"]
        cat["roles"] = [{"clave": HOSTIL + "r", "nombre": HOSTIL + "rol"}]
        cat["identificaciones"] = [{"clave": HOSTIL + "i", "nombre": HOSTIL + "identificación"}]
        cat["protocolos"] = [HOSTIL + "p"]
        cat["analiticas"] = [{"clave": HOSTIL + "a", "nombre": HOSTIL + "análisis", "icono": HOSTIL + "icono"}]
        cat["puerto_de_fabrica"] = HOSTIL
        cat["max_camaras"] = HOSTIL
        j = equipo["jetson"]
        j["host"] = HOSTIL + "h"
        j["camaras"] = [{"id": HOSTIL + "c", "nombre": HOSTIL + "nombre", "rol": HOSTIL + "r", "protocolo": HOSTIL + "p", "host": HOSTIL + "ch",
                         "puerto": HOSTIL, "ruta": HOSTIL + "ruta", "usuario": HOSTIL + "usuario", "activa": True, "fps": HOSTIL}]
        j["procesos"] = {HOSTIL + "a": {"camara": HOSTIL + "c", "identificacion": HOSTIL + "i", "puertas": [], "desfase_s": HOSTIL}}
        j["puerto"] = HOSTIL
        j["version"] = HOSTIL
        equipo["problema"] = HOSTIL if con_problema else None
        e = probar["estado"]
        for grupo in ("motor", "sistema"):
            for campo, valor in e[grupo].items():
                if isinstance(valor, str):
                    e[grupo][campo] = HOSTIL + campo
        e["sistema"].update(captura=None, temperatura_c=HOSTIL, memoria_total_mb=HOSTIL, memoria_libre_mb=HOSTIL, disco_total_gb=HOSTIL,
                            disco_libre_gb=HOSTIL, encendido_hace_s=HOSTIL)
        e["lactia"].update(ultimo_envio_ok=HOSTIL, reloj_desfase_s=HOSTIL, cola={"pendiente": HOSTIL, "enviado": HOSTIL, "rechazado": HOSTIL, "cuarentena": HOSTIL},
                           problemas=[{"clave": HOSTIL, "desde": HOSTIL, "mensaje": HOSTIL + "mensaje"}])
        e["camaras"] = [{"id": HOSTIL + "c", "estado": HOSTIL + "estado", "detalle": HOSTIL, "ultima_prueba": HOSTIL, "ancho": HOSTIL, "alto": HOSTIL, "tiene_clave": False}]
        e["procesos"] = {HOSTIL + "a": {"estado": HOSTIL + "estado", "detalle": HOSTIL + "detalle"}}
        e["config"] = {"version": HOSTIL, "aplicada": HOSTIL}
        probar.update(ms=HOSTIL, version_guardada=HOSTIL, pendiente=True)
        return equipo, probar

    def revisar(self, escenario: str, **datos) -> dict:
        """Corre el escenario (que termina con `salida({ fotos, escrituras })`) y revisa cada HTML que la pantalla escribió."""
        r = self.correr(escenario, **datos)
        self.assertGreater(len(r["escrituras"]), 5)
        for e in r["escrituras"]:
            lector = RevisorEquipo()
            lector.feed(e["html"])
            lector.close()
            self.assertEqual(lector.problemas, [], f"{e['id']}: {lector.problemas}\n{e['html'][:500]}")
        return r

    def test_lo_que_muestra_la_pantalla_con_la_jetson_conectada(self):
        equipo, probar = self.hostiles(con_problema=False)
        r = self.revisar(r"""
            await cargar(); foto();
            const k = ks()[0];
            tocar('agregar-camara'); foto();
            tocar({ accion: 'quitar-camara', k: String(ks()[1]) });
            responder('POST /api/ia/equipo/camaras/' + encodeURIComponent(datos.idCamara) + '/probar', { ok: false, ms: 1, ancho: 0, alto: 0, motivo: datos.hostil });
            tocar({ accion: 'probar-camara', k: String(k) }); await respirar(); foto();
            tocar({ accion: 'foto-camara', k: String(k) }); await respirar(); foto();
            salida({ fotos, escrituras });
        """, equipo=equipo, probar=probar, nombres={TAMBO: HOSTIL}, idCamara=HOSTIL + "c", hostil=HOSTIL)
        for id_ in ("iaeq-tambo", "iaeq-resultado", "iaeq-camaras", "iaeq-procesos"):
            self.assertIn(HOSTIL, visto(r, id_), id_)                                    # y se ve como texto: no se perdió ni se interpretó

    def test_el_aviso_de_un_archivo_danado_tambien_es_texto(self):
        equipo, probar = self.hostiles(con_problema=True)
        r = self.revisar(r"""
            await cargar(); foto();
            const clics = [tocar('guardar'), tocar('probar-conexion')];
            salida({ fotos, escrituras, clics, pedidos: resumen() });
        """, equipo=equipo, probar=probar)
        self.assertIn(HOSTIL, visto(r, "iaeq-aviso"))
        self.assertEqual(r["clics"], [False, True])                                       # «Guardar» está apagado; «Probar conexión» no
        self.assertEqual(r["pedidos"], ["GET /api/ia/equipo"])                            # y con el archivo dañado no se le pregunta nada a nadie

    def test_los_errores_que_cuenta_el_servidor_tambien_son_texto(self):
        self.jetson_viva()
        r = self.revisar(r"""
            await cargar();
            const k = ks()[0];
            fallar('POST /api/ia/equipo', datos.hostil);
            responder('POST /api/ia/equipo/camaras/manga1/probar', { ok: false, ms: 1, ancho: 0, alto: 0, motivo: datos.hostil });
            fallar('POST /api/ia/equipo/camaras/manga1/clave', datos.hostil);
            fallar('POST /api/ia/equipo/aplicar', datos.hostil);
            tocar('guardar'); await respirar(); foto();
            tocar({ accion: 'aplicar', id: 'iaeq-aplicar' }); await respirar(); foto();
            tocar({ accion: 'probar-camara', k: String(k) }); await respirar(); foto();
            escribir(laClave(k), 'x');
            tocar({ accion: 'enviar-clave', k: String(k) }); await respirar(); foto();
            respuestaFoto = () => ({ ok: false, status: 502, json: async () => ({ error: datos.hostil }) });
            tocar({ accion: 'foto-camara', k: String(k) }); await respirar(); foto();
            salida({ fotos, escrituras });
        """, equipo=self.ver(), probar=self.probar(), hostil=HOSTIL)
        self.assertIn(HOSTIL, visto(r, "iaeq-estado"))
        estados = [i for i in set().union(*[f.keys() for f in r["fotos"]]) if i.startswith("iaeq-cam-estado-")]
        self.assertEqual(len(estados), 1)
        self.assertGreaterEqual(visto(r, estados[0]).count(HOSTIL), 2)                     # el motivo de la prueba y el de la foto

    def test_una_jetson_que_no_contesta_con_un_error_hostil(self):
        self.jetson_viva()
        r = self.revisar(r"""
            await cargar();
            fallar('POST /api/ia/equipo/probar', datos.hostil);
            tocar('probar-conexion'); await respirar(); foto();
            salida({ fotos, escrituras });
        """, equipo=self.ver(), probar=self.probar(), hostil=HOSTIL)
        self.assertIn(HOSTIL, visto(r, "iaeq-resultado"))

    def test_lo_que_cuenta_la_identificacion_con_delpro_tambien_es_texto(self):
        equipo, probar = self.hostiles(con_problema=False)
        clave = HOSTIL + "a"
        equipo["jetson"]["procesos"][clave]["identificacion"] = "delpro"        # con DelPro es que se ven los botones y lo que salió
        orden = {"desde": HOSTIL, "hasta": HOSTIL, "pasadas": HOSTIL, "identificadas": HOSTIL, "referencia": HOSTIL, "z": HOSTIL}
        resumen = {"analitica": clave, "desde": HOSTIL, "hasta": HOSTIL, "dias": HOSTIL, "simulado": False, "rehecho": True, "deshechas": HOSTIL,
                   "pasadas": HOSTIL, "identificadas": HOSTIL, "ambiguas": HOSTIL, "sin_lectura": HOSTIL, "sin_numero": HOSTIL, "sin_cruce": HOSTIL,
                   "pendientes": HOSTIL, "ultima_lectura": HOSTIL, "desfase_a_mano": HOSTIL, "puertas": [HOSTIL], "origen": HOSTIL, "cuando": HOSTIL,
                   "ordenos": [dict(orden, motivo=HOSTIL, desfase_s=None, sigma_s=None, encajan=None),
                               dict(orden, motivo="pocas_pasadas", desfase_s=None, sigma_s=None, encajan=None),
                               dict(orden, motivo=None, desfase_s=HOSTIL, sigma_s=HOSTIL, encajan=HOSTIL)]}
        equipo["identificacion"] = {
            "analiticas": {clave: {"pasadas": {"total": HOSTIL, "del_equipo": HOSTIL, "por_delpro": HOSTIL, "sin_numero": HOSTIL}, "resumen": resumen}},
            "motivos": {"pocas_pasadas": HOSTIL + "motivo"}, "desde": HOSTIL, "dias": {"por_defecto": HOSTIL, "max": HOSTIL},
            "automatica": {"dias": HOSTIL, "cada_min": HOSTIL}}
        r = self.revisar(r"""
            await cargar(); foto();
            const clics = [];
            responder('POST /api/ia/identificacion', { resumen: datos.resumen, identificacion: datos.identificacion });
            clics.push(tocar({ accion: 'probar-identificacion', ident: datos.clave })); await respirar(); foto();
            fallar('POST /api/ia/identificacion', datos.hostil);
            clics.push(tocar({ accion: 'identificar', ident: datos.clave })); await respirar(); foto();
            salida({ fotos, escrituras, clics });
        """, equipo=equipo, probar=probar, resumen=resumen, identificacion=equipo["identificacion"], hostil=HOSTIL, clave=clave)
        self.assertEqual(r["clics"], [True, True])
        visible = visto(r, "iaeq-ident-" + clave)
        self.assertGreaterEqual(visible.count(HOSTIL), 12)                       # todo se ve como texto: el aviso, las cifras, cada ordeño y el error
        self.assertIn(HOSTIL + "motivo", visible)                                # el motivo conocido, con el texto que mandó el servidor
        self.assertIn("Así saldría", visible)

    def test_el_revisor_ve_una_inyeccion_de_verdad(self):
        """Que la prueba tenga dientes: el mismo HTML sin escapar tiene que fallar."""
        for codigo in ('<td>' + HOSTIL + '</td>', '<div data-a="' + HOSTIL + '"></div>', '<select onchange="alert(1)"></select>',
                       '<img src="javascript:alert(1)">', '<script>alert(1)</script>'):
            with self.subTest(codigo=codigo):
                lector = RevisorEquipo()
                lector.feed(codigo)
                lector.close()
                self.assertTrue(lector.problemas)

    def test_el_arbol_de_mentira_tampoco_deja_pasar_una_inyeccion(self):
        """El DOM de mentira lee el HTML como un navegador: una etiqueta o un manejador colado se ve en el árbol y la prueba falla."""
        self.jetson_viva()
        with self.assertRaises(AssertionError) as visto:
            self.correr(r"""
                await cargar();
                document.getElementById('iaeq-aviso').innerHTML = datos.inyeccion;
                salida({});
            """, equipo=self.ver(), probar=self.probar(), inyeccion='<b>ok</b><img src=x onerror=alert(1)><div onclick="alert(2)">')
        for lo_que_ve in ("atributo onerror en <img>", "atributo onclick en <div>", "<img> con src x"):
            self.assertIn(lo_que_ve, str(visto.exception))


# ---------------------------------------------------------------------------------------------------------------- de punta a punta
@unittest.skipUnless(NODE, "no hay node")
class DePuntaAPunta(Base):
    """La pantalla de verdad contra un servidor de LactIA de verdad (en 127.0.0.1) y una Jetson de mentira firmada: sin ningún dato de
    mentira en el medio."""

    def setUp(self):
        super().setUp()
        from werkzeug.serving import make_server
        self.servidor = make_server("127.0.0.1", 0, app.app, threaded=True)
        self.hilo = threading.Thread(target=self.servidor.serve_forever, daemon=True)
        self.hilo.start()
        self.addCleanup(self.cerrar)
        self.base = f"http://127.0.0.1:{self.servidor.server_port}"
        self.cookie = "session=" + self.admin.get_cookie("session").value

    def cerrar(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.hilo.join(timeout=5)

    def test_abrir_agregar_una_camara_guardar_aplicar_foto_y_contrasena(self):
        secreta = "contrasena-de-la-camara-777"
        jetson, clave = self.jetson_viva(respuestas={("GET", "/api/v1/camaras/manga1/foto"): (200, "image/jpeg", JPEG, 0),
                                                     ("PUT", "/api/v1/camaras/manga1/clave"): respuesta_json({"ok": True})})
        r = self.correr(r"""
            await cargar();
            await hasta(() => /Conectada/.test(texto('iaeq-resultado') || ''), 'la conexión con la Jetson');
            const abierta = texto('iaeq-resultado');
            tocar('agregar-camara');
            const k = ks()[1];
            escribir(dc(k, 'nombre'), 'Entrada');
            escribir(dc(k, 'host'), '192.168.1.61');
            escribir(dc(k, 'ruta'), '/video');
            elegir({ a: 'renguera', c: 'camara' }, String(k));
            tildar({ a: 'renguera', puerta: '2' }, true);
            tocar('guardar');
            await hasta(() => estado() === 'Guardado.', 'guardar');
            const guardado = estado();
            tocar({ accion: 'aplicar', id: 'iaeq-aplicar' });
            await hasta(() => /^Aplicado/.test(estado() || ''), 'aplicar');
            const aplicado = estado();
            const primera = ks()[0];
            escribir(laClave(primera), datos.secreta);
            tocar({ accion: 'enviar-clave', k: String(primera) });
            await hasta(() => /La Jetson guardó la contraseña/.test(plano('iaeq-cam-estado-' + primera) || ''), 'enviar la contraseña');
            tocar({ accion: 'foto-camara', k: String(primera) });
            await hasta(() => creados.length === 1, 'la foto');
            await hasta(() => pedidos.every(p => p.codigo !== undefined), 'que terminen los pedidos que quedaron en vuelo');
            salida({ abierta, guardado, aplicado, campo: buscar(laClave(primera)).value, creados, imagen: texto('iaeq-cam-estado-' + primera),
                     pedidos: pedidos.map(p => `${p.metodo} ${p.ruta} ${p.codigo}`), fetches });
        """, servidor=SERVIDOR_REAL, base=self.base, cookie=self.cookie, secreta=secreta)
        self.assertIn("Conectada", r["abierta"])
        self.assertEqual(r["guardado"], "Guardado.")
        self.assertEqual(r["aplicado"], "Aplicado en la Jetson: tiene la configuración n.º 2.")
        self.assertEqual(r["campo"], "")
        self.assertTrue(all(p.endswith(" 200") for p in r["pedidos"]), r["pedidos"])
        self.assertEqual([f["codigo"] for f in r["fetches"]], [200])
        self.assertEqual([(c["tipo"], c["tamano"]) for c in r["creados"]], [("image/jpeg", len(JPEG))])      # la imagen que sacó la Jetson, entera
        self.assertIn('<img class="iaeq-foto"', r["imagen"])
        # LactIA guardó la cámara y el análisis, y no tiene ninguna contraseña
        guardada = self.ver()["jetson"]
        self.assertEqual([c["id"] for c in guardada["camaras"]], ["manga1", "camara1"])
        self.assertEqual(guardada["procesos"]["renguera"]["camara"], "camara1")
        self.assertEqual(guardada["procesos"]["renguera"]["puertas"], [2])
        for nombre in os.listdir(self.carpeta):
            with open(os.path.join(self.carpeta, nombre), "rb") as f:
                self.assertNotIn(secreta.encode(), f.read(), nombre)
        # y la Jetson recibió, firmado, el documento de la configuración y la contraseña (solo ahí)
        recibidos = {(c["metodo"], c["ruta"].split("?")[0]): c for c in jetson.recibidos}
        self.assertTrue(all(jetson.firmas_buenas))
        documento = json.loads(recibidos[("PUT", "/api/v1/config")]["cuerpo"])
        self.assertEqual([c["id"] for c in documento["camaras"]], ["manga1", "camara1"])
        self.assertEqual(json.loads(recibidos[("PUT", "/api/v1/camaras/manga1/clave")]["cuerpo"]), {"clave": secreta})
        self.assertNotIn(secreta.encode(), recibidos[("PUT", "/api/v1/config")]["cuerpo"])


if __name__ == "__main__":
    unittest.main()
