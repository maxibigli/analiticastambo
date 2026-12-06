/* Las tres pantallas de las tablets de la rotativa (templates/rotativa_tablet.html): la rueda para el palco, las vacas para
   revisar y la ficha de un puesto. El dibujo y las tarjetas son los de la web (rotativa_dibujo.js, que se carga antes);
   acá van los datos, el cartel de estado y lo propio de cada pantalla. */

const CONFIG = window.CONFIG_TABLET;                 // {pantalla, tambo, simulacion, puestos, salir}
const PUESTOS = CONFIG.puestos;
// Cada cuánto se vuelve a preguntar, según lo último que contestó el servidor.
const CADA_MS = { ordenando: 8000, quieto: 60000, calentando: 3000, sinRespuesta: 10000 };
const CLAVE_PUESTO = 'lactia-tablet-puesto';
let ordenoData = null;                               // la última respuesta de /api/ordeno

// `fmt` y `escHtml` son las de la web (templates/index.html): rotativa_dibujo.js las espera.
function fmt(n) {
  return typeof n === 'number' ? n.toLocaleString('es-AR', {maximumFractionDigits: 1}) : (n ?? '');
}

function escHtml(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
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

// --- Las pantallas -----------------------------------------------------------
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

// La tarjeta de la web con las alarmas del ordeño al pie (la web las muestra en el panel de al lado).
function fichaDe(p, f, idx) {
  const alarmas = alarmasDe(f, idx);
  return tarjetaPuesto(p, f, idx, false, alarmas.length ? `<div class="alarmas">⚠ ${alarmas.join(' · ')}</div>` : '');
}

function pintarPalco(porPuesto, idx) {
  document.getElementById('rueda').innerHTML = dibujoRueda(porPuesto, idx);
}

function pintarRevision(porPuesto, idx) {
  const vacas = [];
  for (let p = 1; p <= PUESTOS; p++) {
    const u = porPuesto[p] ? urgencia(porPuesto[p], idx) : null;
    if (u !== null) vacas.push({ p, u });
  }
  vacas.sort((a, b) => a.u - b.u || a.p - b.p);
  document.getElementById('resumen').textContent =
    vacas.length === 1 ? '1 vaca para revisar' : `${vacas.length} vacas para revisar`;
  document.getElementById('lista').innerHTML = vacas.length
    ? vacas.map(v => fichaDe(v.p, porPuesto[v.p], idx)).join('')
    : '<div class="nada">Ninguna vaca de la rueda para revisar ✔</div>';
}

// El puesto elegido queda guardado en la tablet.
let puesto = 1;
try {
  const guardado = Number(localStorage.getItem(CLAVE_PUESTO));
  if (Number.isInteger(guardado) && guardado >= 1 && guardado <= PUESTOS) puesto = guardado;
} catch (e) { /* sin almacenamiento: empieza en el 1 */ }

function pintarPuesto(porPuesto, idx) {
  document.getElementById('numero').textContent = String(puesto);
  const f = porPuesto[puesto];
  document.getElementById('detalle').innerHTML = !ordenoData ? '' : f ? fichaDe(puesto, f, idx)
    : `<div class="puesto-card vacio"><div class="pnum">${puesto}</div><div class="prp">Puesto ${puesto}: vacío</div></div>`;
  let botones = '';
  for (let p = 1; p <= PUESTOS; p++) {
    const color = ordenoData ? colorPlaza(porPuesto[p], idx) : null;
    botones += `<button type="button" data-puesto="${p}"${p === puesto ? ' class="elegido" aria-pressed="true"' : ''}` +
      `${color ? ` style="background:${color.fill};color:${color.txt}"` : ''}>${p}</button>`;
  }
  document.getElementById('grilla').innerHTML = botones;
}

function elegirPuesto(n) {
  puesto = (n - 1 + PUESTOS) % PUESTOS + 1;          // después del 80 viene el 1
  try { localStorage.setItem(CLAVE_PUESTO, String(puesto)); } catch (e) { /* sin almacenamiento: no se recuerda */ }
  pintar();
}

function pintar() {
  const idx = ordenoData ? Object.fromEntries(ordenoData.columns.map((c, i) => [c, i])) : {};
  const porPuesto = {};
  if (ordenoData) ordenoData.rows.forEach(r => { porPuesto[r[idx.posicion]] = r; });
  if (CONFIG.pantalla === 'puesto') pintarPuesto(porPuesto, idx);
  else if (ordenoData) (CONFIG.pantalla === 'palco' ? pintarPalco : pintarRevision)(porPuesto, idx);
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
      location.replace('/login?siguiente=' + encodeURIComponent('/rotativa/' + CONFIG.pantalla));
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

if (CONFIG.pantalla === 'palco') pintarLeyendaRotativa();
if (CONFIG.pantalla === 'puesto') {
  document.getElementById('menos').addEventListener('click', () => elegirPuesto(puesto - 1));
  document.getElementById('mas').addEventListener('click', () => elegirPuesto(puesto + 1));
  document.getElementById('grilla').addEventListener('click', ev => {
    const boton = ev.target.closest('button[data-puesto]');
    if (boton) elegirPuesto(Number(boton.dataset.puesto));
  });
}
pintar();
actualizar();
