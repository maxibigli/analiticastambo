/* La pantalla de la tablet de la sala convencional (templates/sala_tablet.html): la sala puesto por puesto, cómo va el
   ordeño y la rutina, y al lado lo que hay que atender (alarmas, lerdas, sin identificar, no ordeñar y tratar, unidades).
   Al tocar un puesto o una vaca se abre su ficha completa, la misma de la web. El dibujo y las listas son los de la web
   (sala_dibujo.js, que usa rotativa_dibujo.js) y la ficha también (historial_vaca.js): los tres se cargan antes que este
   guion y usan lo que se declara acá (ordenoData, tamboActual, fmt, escHtml, css, hoyISO, menosDias, pedirJSON).
   Acá van los datos en vivo y el cartel de estado. */

const CONFIG = window.CONFIG_TABLET;                 // {pantalla, tambo, salir}
// Cada cuánto se vuelve a preguntar, según lo último que contestó el servidor.
const CADA_MS = { ordenando: 8000, quieto: 60000, calentando: 3000, sinRespuesta: 10000 };
let ordenoData = null;                               // es de la rotativa; lo compartido espera que exista
const tamboActual = CONFIG.tambo;                    // de qué tambo se pide la ficha de una vaca
let salaData = null, salaPanel = null;               // las últimas respuestas de /api/sala y /api/sala/panel
let salaPestania = 'alarmas', salaErrorSala = '', salaErrorPanel = '';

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

// --- La sala -----------------------------------------------------------------
function pintar() {
  pintarSalaEnVivo({ d: salaData, panel: salaPanel, pestania: salaPestania, errorPanel: salaErrorPanel,
    errorSala: salaErrorSala });
}

// --- Los datos ---------------------------------------------------------------
let proxima = null, pidiendo = false, saliendo = false;
let leidaSala = null, leidoPanel = null;             // de cuándo es lo que está a la vista de cada una

// El servidor dice `vencido` cuando contesta con una lectura vieja (la tablet recién prendida, la base trabada).
const leidaEl = d => d.vencido ? new Date(d.leido) : new Date();
const masVieja = fechas => fechas.filter(Boolean).sort((a, b) => a - b)[0] || null;

// Una pregunta al servidor: {datos}, {calentando: mensaje} o {error: motivo, corto}. null si hay que irse de la pantalla.
async function pedir(url) {
  let r = null, d;
  try {
    r = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout ? AbortSignal.timeout(20000) : undefined });
    // La sesión se cortó (venció, dieron de baja al usuario o le cambiaron la contraseña): a entrar de nuevo y volver acá.
    if (r.status === 401) {
      if (!saliendo) {
        saliendo = true;
        location.replace('/login?siguiente=' +
          encodeURIComponent('/sala/' + CONFIG.pantalla + '?tambo=' + encodeURIComponent(CONFIG.tambo)));
      }
      return null;
    }
    // Le cambiaron el nivel: al recargar, el servidor lo manda a donde le toca.
    if (r.status === 403) {
      if (!saliendo) { saliendo = true; location.reload(); }
      return null;
    }
    d = await r.json();
    if (r.status === 202) return { calentando: d.mensaje || 'Cargando…' };
    if (!r.ok) throw new Error(d.error);
    return { datos: d };
  } catch (e) {
    const corto = r ? `El servidor no pudo contestar (código ${r.status})` : 'Sin conexión';
    return { corto, error: (d && d.error) || corto };
  }
}

// Lo que se está mostrando de /api/sala y /api/sala/panel, y si algo de eso es viejo o dice que se está ordeñando.
const aLaVista = () => [salaData, salaPanel].filter(Boolean);
const hayVieja = () => aLaVista().some(d => d.vencido);
const ordenando = () => aLaVista().some(d => d.ordenando);

function estadoDe(grilla, panel) {
  const falla = grilla.error ? grilla : panel.error ? panel : null;
  if (falla) {
    const leido = masVieja([leidaSala, leidoPanel]);
    return estado(`${falla.corto} · ${leido ? 'datos ' + deCuando(leido) : 'todavía no hay datos'}`, 'mal');
  }
  if (!salaData && grilla.calentando) return estado(grilla.calentando, 'espera');
  if (hayVieja()) {
    return estado(`Actualizando… lo que se ve es ${deCuando(masVieja([leidaSala, leidoPanel]))}`, 'espera');
  }
  const ultimo = (salaData && salaData.hace) || (salaPanel && salaPanel.hace);
  const cola = ultimo ? ` · último dato: ${ultimo}` : '';
  if (ordenando()) return estado('Ordeñando ahora' + cola, 'vivo');
  return estado('No hay ordeño en curso' + cola, 'quieto');
}

// Pregunta una vez y dice en cuántos ms hay que volver a preguntar (0: no volver). Lo que ya había llegado queda a la
// vista: lo que falla solo deja dicho el motivo.
async function leer() {
  const q = '?tambo=' + encodeURIComponent(CONFIG.tambo);
  const [grilla, panel] = await Promise.all([pedir(`/api/sala${q}&modo=vivo`), pedir(`/api/sala/panel${q}`)]);
  if (saliendo) return 0;
  if (grilla.datos) { salaData = grilla.datos; leidaSala = leidaEl(salaData); }
  if (panel.datos) { salaPanel = panel.datos; leidoPanel = leidaEl(salaPanel); }
  salaErrorSala = grilla.error || '';
  salaErrorPanel = panel.error || '';
  pintar();
  estadoDe(grilla, panel);
  if (grilla.error || panel.error) return CADA_MS.sinRespuesta;
  if (grilla.calentando || panel.calentando) return CADA_MS.calentando;
  return ordenando() || hayVieja() ? CADA_MS.ordenando : CADA_MS.quieto;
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

// Elegir otro tambo vuelve a abrir la pantalla con ese tambo: cada uno tiene su sala, sus vacas y su ficha.
const selectorTambo = document.getElementById('tambo');
if (selectorTambo) {
  selectorTambo.addEventListener('change', () => {
    location.assign('/sala/' + CONFIG.pantalla + '?tambo=' + encodeURIComponent(selectorTambo.value));
  });
}

document.getElementById('sala-pestanias').addEventListener('click', e => {
  const b = e.target.closest('[data-tab]');
  if (!b) return;
  salaPestania = b.dataset.tab;
  pintar();
});

// Tocar un puesto o una vaca de las listas abre su ficha, con lo de este ordeño arriba.
hvEnlazar('#sala-grafica [data-p], #sala-lista [data-p], #sala-lista [data-rp]',
  { datos: () => salaVisible(salaData), ahora: (p, f, idx) => ahoraSala(p, f, idx, salaPanel) });
pintar();
actualizar();
