/* La pantalla de la tablet de la rotativa (templates/rotativa_tablet.html): la rueda con sus 80 puestos y al lado, en dos
   pestañas, las vacas para revisar y las unidades que están fallando; al tocar una vaca (en la rueda o en la lista), su ficha
   completa, la misma de la web. El dibujo y las tarjetas son los de la web (rotativa_dibujo.js y unidades_dibujo.js) y la
   ficha también (historial_vaca.js): se cargan antes que este guion y usan lo que se declara acá (ordenoData, tamboActual,
   fmt, escHtml, css, hoyISO, menosDias, pedirJSON).
   Acá van los datos en vivo, el cartel de estado, las listas y las pestañas. */

const CONFIG = window.CONFIG_TABLET;                 // {pantalla, tambo, simulacion, puestos, salir}
const PUESTOS = CONFIG.puestos;
// Cada cuánto se vuelve a preguntar, según lo último que contestó el servidor.
const CADA_MS = { ordenando: 8000, quieto: 60000, calentando: 3000, sinRespuesta: 10000 };
let ordenoData = null;                               // la última respuesta de /api/ordeno
const tamboActual = CONFIG.tambo;                    // de qué tambo se pide la ficha de una vaca

// --- Lo mismo que hace la web (templates/index.html), escrito igual para que diga lo mismo ---------------------------
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

function fmt(n) {
  return typeof n === 'number' ? n.toLocaleString('es-AR', {maximumFractionDigits: 1}) : (n ?? '');
}

function escHtml(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// AAAA-MM-DD en la hora de la tablet (`toISOString()` la da en UTC: en Argentina, de 21:00 a 23:59, es la del día siguiente).
function isoLocal(d) {
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
function hoyISO() { return isoLocal(new Date()); }
function menosDias(fechaISO, n) {
  const d = new Date(fechaISO + 'T00:00:00'); d.setDate(d.getDate() - n);
  return isoLocal(d);
}

// Como la de la web, sin su cartel de procesos. Una base ocupada no se espera para siempre: la ficha avisa y se vuelve a tocar.
async function pedirJSON(url) {
  let r;
  try {
    r = await fetch(url, { signal: AbortSignal.timeout ? AbortSignal.timeout(90000) : undefined });
  } catch (e) {
    throw new Error(e && (e.name === 'TimeoutError' || e.name === 'AbortError')
      ? 'La base tardó demasiado en contestar, probá de nuevo.' : 'Sin conexión con el servidor.');
  }
  const j = await r.json().catch(() => ({ error: `Respuesta inválida del servidor (código ${r.status})` }));
  if (r.status === 202) { const e = new Error(j.mensaje || 'calentando'); e.calentando = true; e.info = j; throw e; }
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

// --- El cartel de arriba -----------------------------------------------------
// «de las 06:00»; si es de otro día, con la fecha: «del vie 04/12 a las 06:00».
function deCuando(fecha) {
  const dos = n => String(n).padStart(2, '0');
  const hora = `${dos(fecha.getHours())}:${dos(fecha.getMinutes())}`;
  if (fecha.toDateString() === new Date().toDateString()) return `de las ${hora}`;
  const dia = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'][fecha.getDay()];
  return `del ${dia} ${dos(fecha.getDate())}/${dos(fecha.getMonth() + 1)} a las ${hora}`;
}

function estado(mensaje, clase) {
  const cartel = document.getElementById('estado');
  cartel.textContent = mensaje;
  cartel.className = 'estado ' + clase;
}

function estadoDe(d) {
  if (d.simulacion) return estado('Simulación · vacas del último ordeño', 'sim');
  if (d.vencido) return estado(`Actualizando… lo que se ve es ${deCuando(new Date(d.leido))}`, 'espera');
  const ultimo = d.hace ? ` · último dato: ${d.hace}` : '';
  if (d.ordenando) return estado('Girando ahora' + ultimo, 'vivo');
  return estado('No hay ordeño en curso' + ultimo, 'quieto');
}

// --- La rueda y las vacas para revisar ---------------------------------------
// Qué tan urgente es ir a mirar a la vaca (0, lo primero); null si no hay nada que mirarle.
function urgencia(f, idx) {
  const aviso = avisoDe(f, idx), accion = aviso && aviso.accion;
  if (f[idx.permiso] === 'NO ordeñar') return 0;
  if (accion === 'Tratar') return 1;
  if (accion === 'Revisar' || f[idx.tratamiento] === 'Sí') return 2;
  if (f[idx.apartar] === 'Apartar') return 3;
  if (alarmasDe(f, idx).length) return 4;
  return accion === 'Liberar' ? 5 : null;
}

// La tarjeta de la web con las alarmas del ordeño al pie (la web las muestra en el panel de al lado) y, si la unidad de
// ese puesto está fallando, cuál es y por qué.
function fichaDe(p, f, idx) {
  const alarmas = alarmasDe(f, idx), unidad = unidadDelPuesto(p, unidadesData);
  return tarjetaPuesto(p, f, idx, false, (unidad ? `<div class="pmeta unidad-aviso">${lineaUnidad(unidad)}</div>` : '') +
    (alarmas.length ? `<div class="alarmas">⚠ ${alarmas.join(' · ')}</div>` : ''));
}

function pintarLista(porPuesto, idx) {
  const vacas = [];
  for (let p = 1; p <= PUESTOS; p++) {
    const u = porPuesto[p] ? urgencia(porPuesto[p], idx) : null;
    if (u !== null) vacas.push({ p, u });
  }
  vacas.sort((a, b) => a.u - b.u || a.p - b.p);
  document.getElementById('resumen').textContent =
    vacas.length === 1 ? '1 vaca para revisar' : `${vacas.length} vacas para revisar`;
  contar('n-vacas', vacas.length);
  document.getElementById('lista').innerHTML = vacas.length
    ? vacas.map(v => fichaDe(v.p, porPuesto[v.p], idx)).join('')
    : '<div class="nada">Ninguna vaca de la rueda para revisar ✔</div>';
}

function pintar() {
  if (!ordenoData) return;
  const idx = Object.fromEntries(ordenoData.columns.map((c, i) => [c, i]));
  const porPuesto = {};
  ordenoData.rows.forEach(r => { porPuesto[r[idx.posicion]] = r; });
  document.getElementById('rueda').innerHTML = dibujoRueda(porPuesto, idx, null, puestosAMirar(unidadesData));
  pintarLista(porPuesto, idx);
}

// --- Las pestañas ------------------------------------------------------------
// La cantidad al lado del nombre de la pestaña; sin número mientras no se sabe (no es cero).
function contar(id, cuantas) {
  const marca = document.getElementById(id);
  marca.hidden = cuantas === null;
  marca.textContent = cuantas === null ? '' : String(cuantas);
  marca.className = cuantas ? 'hay' : '';
}

function elegirPestania(cual) {
  for (const p of ['vacas', 'unidades']) {
    document.getElementById('tab-' + p).className = 'sc-tab' + (p === cual ? ' activa' : '');
    document.getElementById('vista-' + p).hidden = p !== cual;
  }
}

// --- Las unidades que están fallando -----------------------------------------
// Salen de lo que midió cada una en los últimos días (/api/rotativa/unidades): cambian muy poco, así que se piden aparte y
// de vez en cuando. Mientras el servidor las calcula, cada pocos segundos.
const CADA_UNIDADES_MS = { listas: 60000, calculando: 5000 };
let unidadesData = null, unidadesError = '', unidadesPedidasEl = 0, pidiendoUnidades = false, otraVezUnidades = null;

function pintarUnidades() {
  const caja = document.getElementById('unidades');
  const html = !unidadesData && unidadesError ? sinNada(escHtml(unidadesError)) : htmlUnidadesRotativa(unidadesData);
  if (caja._html !== html) caja.innerHTML = caja._html = html;     // sin cambios no se toca: no salta lo que se está leyendo
  contar('n-unidades', cuantasUnidades(unidadesData));
}

async function leerUnidades() {
  if (pidiendoUnidades || saliendo || document.visibilityState === 'hidden') return;
  pidiendoUnidades = true;
  clearTimeout(otraVezUnidades);
  unidadesPedidasEl = Date.now();
  let calculando = false;
  try {
    unidadesData = await pedirJSON('/api/rotativa/unidades?tambo=' + encodeURIComponent(CONFIG.tambo));
    unidadesError = '';
    calculando = unidadesData.unidades_calculando;
  } catch (e) {                                       // quedan las que ya estaban
    unidadesError = e.message;
    calculando = e.calentando;
  } finally {
    pidiendoUnidades = false;
  }
  if (calculando) otraVezUnidades = setTimeout(leerUnidades, CADA_UNIDADES_MS.calculando);
  pintarUnidades();
  pintar();                                           // las marcas de la rueda y de las tarjetas
}

// --- Los datos ---------------------------------------------------------------
let proxima = null, pidiendo = false, saliendo = false, leidoEl = null;

// Pregunta una vez y dice en cuántos ms hay que volver a preguntar (0: no volver).
async function leer() {
  let r = null, d;
  try {
    const modo = CONFIG.simulacion ? 'simulacion' : 'vivo';
    r = await fetch(`/api/ordeno?tambo=${encodeURIComponent(CONFIG.tambo)}&modo=${modo}`,
      { cache: 'no-store', signal: AbortSignal.timeout ? AbortSignal.timeout(20000) : undefined });
    // La sesión se cortó (venció, dieron de baja al usuario o le cambiaron la contraseña): a entrar de nuevo y volver acá.
    if (r.status === 401) {
      saliendo = true;
      location.replace('/login?siguiente=' +
        encodeURIComponent('/rotativa/' + CONFIG.pantalla + '?tambo=' + encodeURIComponent(CONFIG.tambo)));
      return 0;
    }
    // Le cambiaron el nivel: al recargar, el servidor lo manda a donde le toca.
    if (r.status === 403) { saliendo = true; location.reload(); return 0; }
    d = await r.json();
    if (r.status === 202) { estado(d.mensaje || 'Cargando…', 'espera'); return CADA_MS.calentando; }
    if (!r.ok) throw new Error(d.error);
  } catch (e) {
    const motivo = r ? `El servidor no pudo contestar (código ${r.status})` : 'Sin conexión';
    estado(`${motivo} · ${leidoEl ? 'datos ' + deCuando(leidoEl) : 'todavía no hay datos'}`, 'mal');
    return CADA_MS.sinRespuesta;
  }
  ordenoData = d;
  leidoEl = d.vencido ? new Date(d.leido) : new Date();
  pintar();
  estadoDe(d);
  return d.ordenando || d.vencido ? CADA_MS.ordenando : CADA_MS.quieto;
}

// Una sola pregunta a la vez; la siguiente se programa cuando contestó la anterior. Con la pantalla apagada no se pregunta
// (cada pregunta puede mandar a la base de DelPro una consulta pesada): al volver a prenderla sigue.
async function actualizar() {
  if (pidiendo || saliendo || document.visibilityState === 'hidden') return;
  pidiendo = true;
  clearTimeout(proxima);
  let espera = CADA_MS.sinRespuesta;
  try {
    espera = await leer();
  } finally {
    pidiendo = false;
    if (espera) proxima = setTimeout(actualizar, espera);
  }
  // Las unidades van detrás de la rueda y sin esperarlas: la primera vez el servidor puede tardar en calcularlas.
  if (Date.now() - unidadesPedidasEl >= CADA_UNIDADES_MS.listas) leerUnidades();
}

// --- Arranque ----------------------------------------------------------------
// Al volver a prender la pantalla, pregunta ya mismo.
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') actualizar(); });

const botonCompleta = document.getElementById('completa');
if (!document.documentElement.requestFullscreen) botonCompleta.hidden = true;
botonCompleta.addEventListener('click', () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen().catch(() => {});
});

// Elegir otro tambo vuelve a abrir la pantalla con ese tambo: cada uno tiene su rueda, sus vacas y su ficha.
const selectorTambo = document.getElementById('tambo');
if (selectorTambo) {
  selectorTambo.addEventListener('change', () => {
    location.assign('/rotativa/' + CONFIG.pantalla + '?tambo=' + encodeURIComponent(selectorTambo.value) +
      (CONFIG.simulacion ? '&sim=1' : ''));
  });
}

document.getElementById('tab-vacas').addEventListener('click', () => elegirPestania('vacas'));
document.getElementById('tab-unidades').addEventListener('click', () => elegirPestania('unidades'));
// Tocar la llave de una unidad en la rueda abre su lista. En una pantalla angosta está debajo de la rueda y sube hasta
// arriba (el corte es el de las dos columnas, en rotativa_tablet.html).
document.getElementById('rueda').addEventListener('click', ev => {
  if (!ev.target.closest('[data-unidad]')) return;
  elegirPestania('unidades');
  document.getElementById('tab-unidades').scrollIntoView({ block: window.innerWidth < 900 ? 'start' : 'nearest' });
});

pintarLeyendaRotativa();
hvEnlazar('#rueda [data-p], #lista [data-p]');       // tocar una vaca abre su ficha (historial_vaca.js)
pintarUnidades();
pintar();
actualizar();
