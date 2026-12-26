// --- Monitoreo IoT en tiempo real (gateway M300) ----------------------------
const FASE_CLASE = { 'ORDEÑO': 'fase-ordeno', 'LAVANDO': 'fase-lavando',
                     'BARRIDO': 'fase-barrido', 'APAGADO': 'fase-apagado' };
const FASE_ICONO = { 'ORDEÑO': '🥛', 'LAVANDO': '🧼', 'BARRIDO': '💨', 'APAGADO': '⏻' };

function pintarIotEstado(sistema) {
  const cont = document.getElementById('iot-estado-cuerpo');
  // Un estado que dio el tambo (la lavadora, un portón…) no está en la tabla de arriba: se pinta como los de equipo.
  const cls = FASE_CLASE[sistema.estado] || (sistema.equipo ? 'fase-lavando' : 'fase-apagado');
  const desde = sistema.desde ? `desde ${String(sistema.desde).replace('T', ' ').slice(0, 16)}` : '';
  cont.innerHTML = `<div class="iot-estado ${cls}">
    <div class="iot-estado-punto"></div>
    <div>
      <div class="iot-estado-texto">${FASE_ICONO[sistema.estado] || (sistema.equipo ? '⚙️' : '')} ${escHtml(sistema.estado)}</div>
      <div class="iot-estado-desde">${desde}</div>
    </div>
  </div>`;
}

// --- Sensores del panel: digital o dial, zona de color y clic = historial ---------
// Mismo criterio que iot_vumetros.zona (Python): justo en un límite todavía es la zona de adentro.
function zonaIot(v, lim) {
  if (v == null || !lim) return null;
  const { rojo_bajo: rb, amarillo_bajo: ab, amarillo_alto: aa, rojo_alto: ra } = lim;
  if ([rb, ab, aa, ra].every(x => x == null)) return null;
  if ((rb != null && v < rb) || (ra != null && v > ra)) return 'rojo';
  if ((ab != null && v < ab) || (aa != null && v > aa)) return 'amarillo';
  return 'verde';
}
const ZONA_TEXTO = { verde: 'Normal', amarillo: 'Atención', rojo: 'Fuera de rango' };
const ZONA_COLOR = { verde: '--good', amarillo: '--warning', rojo: '--critical' };
const LIMITES_IOT = ['rojo_bajo', 'amarillo_bajo', 'amarillo_alto', 'rojo_alto'];

// Tramos de color de una escala [min, max]: se corta en cada límite y a cada tramo se le pone la zona de su punto medio.
function tramosIot(min, max, lim) {
  const cortes = [...new Set(LIMITES_IOT.map(k => lim && lim[k]).filter(v => v != null && v > min && v < max))]
    .sort((a, b) => a - b);
  const bordes = [min, ...cortes, max];
  const tramos = [];
  for (let i = 0; i < bordes.length - 1; i++) {
    tramos.push({ desde: bordes[i], hasta: bordes[i + 1], zona: zonaIot((bordes[i] + bordes[i + 1]) / 2, lim) });
  }
  return tramos;
}

// Dial semicircular liviano (SVG sin librerías, a propósito: ya se probaron vúmetros pesados y la app se sentía lenta).
function dialIotSVG(s) {
  const cx = 60, cy = 60, r = 46, { min, max } = s;
  const t = v => Math.min(1, Math.max(0, (v - min) / (max - min)));
  const punto = (tt, rad) => { const a = Math.PI * (1 - tt); return [cx + rad * Math.cos(a), cy - rad * Math.sin(a)]; };
  const arco = (t0, t1) => {
    const [x0, y0] = punto(t0, r), [x1, y1] = punto(t1, r);
    return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };
  const tramos = tramosIot(min, max, s.limites).map(tr =>
    `<path d="${arco(t(tr.desde), t(tr.hasta))}" fill="none" stroke-width="9"
       style="stroke:var(${ZONA_COLOR[tr.zona] || '--lac-border'});opacity:.9"/>`).join('');
  let aguja = '';
  if (s.valor != null) {
    const [x, y] = punto(t(s.valor), r - 8);
    aguja = `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(2)}" y2="${y.toFixed(2)}" stroke-width="2.6"
        stroke-linecap="round" style="stroke:var(--text-primary)"/>
      <circle cx="${cx}" cy="${cy}" r="4" style="fill:var(--text-primary)"/>`;
  }
  return `<svg class="iot-dial" viewBox="0 0 120 70" role="img" aria-label="Dial de ${escHtml(s.label)}">
    ${tramos}${aguja}
    <text x="${cx - r}" y="68" font-size="8" text-anchor="middle" style="fill:var(--muted)">${escHtml(fmt(min))}</text>
    <text x="${cx + r}" y="68" font-size="8" text-anchor="middle" style="fill:var(--muted)">${escHtml(fmt(max))}</text>
  </svg>`;
}

function ultimaLecturaIot(s) {
  if (!s.fecha_hora) return 'nunca mandó datos';
  const d = new Date(s.fecha_hora);
  const cuando = d.toLocaleString('es-AR', { weekday: 'short', day: '2-digit', month: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false });
  const ultimo = s.tipo === 'digital' ? (s.ultimo_estado ? ` (${s.ultimo_estado})` : '')
    : (s.ultimo_valor != null ? ` (${fmt(s.ultimo_valor)}${s.unidad || ''})` : '');
  return 'último dato: ' + cuando + ultimo;
}

// OJO: la pantalla ESP32 muestra estas mismas tarjetas con los textos armados en `iot_pantalla.py` (valor, zona, detalle y
// dial). Si cambia una tarjeta acá, cambiar también allá.
// Un sensor digital muestra el texto de su estado (el que le puso el tambo) en el color de ese estado. No tiene dial ni
// historial: es un contacto de dos estados.
function iotTarjetaDigitalHTML(s) {
  const sub = s.sin_datos ? ultimaLecturaIot(s)
    : !s.entrada ? 'sin entrada asignada'
    : s.fecha_hora ? String(s.fecha_hora).replace('T', ' ').slice(0, 16) : 'esperando lectura';
  const chip = s.sin_datos ? '<div class="iot-zona sin-datos">Sin datos</div>' : '';
  // Con entrada asignada es un botón: clic = historial de cambios. Sin entrada no hay nada que mostrar.
  const clic = s.entrada ? `data-sensor="${escHtml(s.clave)}" aria-label="Ver el historial de ${escHtml(s.label)}"` : '';
  const etiqueta = s.entrada ? 'button type="button"' : 'div';
  return `<${etiqueta} class="lac-metric iot-tarjeta dig${s.entrada ? '' : ' fija'} t-${s.tamano || 'mediano'}${s.zona ? ' zona-' + s.zona : ''}${s.sin_datos ? ' sin-datos' : ''}" ${clic}>
    <div class="lac-metric__label">${escHtml(s.label)}</div>
    <div class="lac-metric__value">${escHtml(s.estado || '—')}</div>
    ${chip}
    <div class="lac-caption" style="margin-top:4px">${escHtml(sub)}</div>
  </${s.entrada ? 'button' : 'div'}>`;
}

function iotTarjetaHTML(s) {
  if (s.tipo === 'digital') return iotTarjetaDigitalHTML(s);
  const sinDato = s.valor == null;
  const valor = sinDato ? '—' : fmt(s.valor) + (s.unidad || '');
  // Un sensor mudo NO muestra su última medición como si fuera la de ahora: «Sin datos», con cuándo habló por última vez
  // (fecha con día de la semana, no «hace 3 h»: el panel puede quedar abierto).
  const sub = s.sin_datos ? ultimaLecturaIot(s) : sinDato ? 'sin instalar'
    : (s.fecha_hora ? String(s.fecha_hora).replace('T', ' ').slice(0, 16) : '');
  const chip = s.sin_datos ? '<div class="iot-zona sin-datos">Sin datos</div>'
    : s.zona ? `<div class="iot-zona ${s.zona}">${ZONA_TEXTO[s.zona]}</div>` : '';
  return `<button type="button" class="lac-metric iot-tarjeta t-${s.tamano || 'mediano'}${s.zona ? ' zona-' + s.zona : ''}${s.sin_datos ? ' sin-datos' : ''}"
      data-sensor="${escHtml(s.clave)}" aria-label="Ver el historial de ${escHtml(s.label)}">
    <div class="lac-metric__label">${escHtml(s.label)}</div>
    ${s.estilo === 'analogico' ? dialIotSVG(s) : ''}
    <div class="lac-metric__value">${escHtml(valor)}</div>
    ${chip}
    <div class="lac-caption" style="margin-top:4px">${escHtml(sub)}</div>
  </button>`;
}

let iotSensoresUltimo = '';
function pintarIotSensores(sensores) {
  // Se vuelve a dibujar solo si algo cambió: el refresco es cada 5 s y un redibujado le saca el foco a quien navega
  // con el teclado.
  const firma = JSON.stringify(sensores || []);
  if (firma === iotSensoresUltimo) return;
  iotSensoresUltimo = firma;
  document.getElementById('iot-sensores-cuerpo').innerHTML = (sensores || []).map(iotTarjetaHTML).join('');
}

document.getElementById('iot-sensores-cuerpo').addEventListener('click', ev => {
  const b = ev.target.closest('[data-sensor]');
  if (b) abrirHistorialIot(b.dataset.sensor);
});

// Fondo del gráfico del historial: las zonas de color del sensor, detrás de las líneas.
Chart.register({
  id: 'iotZonas',
  beforeDatasetsDraw(chart) {
    const o = chart.config.options.plugins?.iotZonas, y = chart.scales.y;
    if (!o || !y) return;
    const a = chart.chartArea, ctx = chart.ctx;
    ctx.save();
    ctx.globalAlpha = 0.13;
    for (const tr of tramosIot(y.min, y.max, o.limites)) {
      if (!tr.zona) continue;
      const arriba = y.getPixelForValue(tr.hasta), abajo = y.getPixelForValue(tr.desde);
      ctx.fillStyle = css(ZONA_COLOR[tr.zona]);
      ctx.fillRect(a.left, arriba, a.right - a.left, abajo - arriba);
    }
    ctx.restore();
  }
});

// --- Historial al hacer clic en una tarjeta: día, semana, mes y año ---------------
let iotHistSensor = null, iotHistRango = 'dia', chartIotHist = null, iotHistPedido = 0;

function etiquetaHistIot(t, rango) {   // t = '2026-11-22T15:10'
  const dm = `${t.slice(8, 10)}/${t.slice(5, 7)}`;
  if (rango === 'dia') return t.slice(11, 16);
  if (rango === 'anio') return dm;
  return `${dm} ${t.slice(11, 13)}h`;
}

const _DIAS_SEM = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
function fechaCortaIot(t) {          // '2026-11-22T21:56:00' -> 'dom 22/11 21:56' (siempre con el día de la semana)
  const d = new Date(t);
  return `${_DIAS_SEM[d.getDay()]} ${t.slice(8, 10)}/${t.slice(5, 7)} ${t.slice(11, 16)}`;
}
function duracionIot(seg) {          // 5400 -> '1 h 30 min'
  const h = Math.floor(seg / 3600), m = Math.round((seg % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
}

// Historial de un sensor digital: una línea escalonada (arriba = activo) y la lista de los últimos cambios.
function pintarHistorialDigitalIot(d) {
  const r = d.resumen;
  document.getElementById('iot-hist-resumen').innerHTML = [
    [`Tiempo «${d.texto_activo}»`, r.pct_activo == null ? '—' : `${duracionIot(r.activo_s)} (${fmt(r.pct_activo)} %)`],
    ['Activaciones', r.activaciones.toLocaleString('es-AR')],
    ['Última activación', r.ultima_activacion ? fechaCortaIot(r.ultima_activacion) : '—'],
  ].map(([t, v]) => `<div><span class="lac-caption">${escHtml(t)}</span><b>${escHtml(String(v))}</b></div>`).join('');
  const t0 = new Date(d.desde).getTime(), t1 = new Date(d.hasta).getTime();
  const puntos = [];
  d.tramos.forEach(t => { puntos.push({ x: new Date(t.desde).getTime(), y: t.activo ? 1 : 0 }); });
  if (d.tramos.length) puntos.push({ x: new Date(d.tramos[d.tramos.length - 1].hasta).getTime(), y: d.tramos[d.tramos.length - 1].activo ? 1 : 0 });
  const opts = baseOpts(false);
  const aLocal = v => new Date(v - new Date().getTimezoneOffset() * 60000).toISOString();   // epoch -> hora de pared
  opts.scales.x = { ...opts.scales.x, type: 'linear', min: t0, max: t1,
    ticks: { ...(opts.scales.x && opts.scales.x.ticks), maxTicksLimit: 8, maxRotation: 0, callback: v => etiquetaHistIot(aLocal(v).slice(0, 16), d.rango) } };
  opts.scales.y = { ...opts.scales.y, min: -0.1, max: 1.1, beginAtZero: false,
    ticks: { ...(opts.scales.y && opts.scales.y.ticks), stepSize: 1, callback: v => v === 1 ? d.texto_activo : v === 0 ? d.texto_inactivo : '' } };
  opts.plugins.tooltip = { callbacks: {
    title: items => fechaCortaIot(aLocal(items[0].parsed.x).slice(0, 19)),
    label: c => c.parsed.y ? d.texto_activo : d.texto_inactivo } };
  chartIotHist = dibujar('iot-hist-canvas', chartIotHist, { type: 'line', data: { datasets: [{
    label: d.label, data: puntos, stepped: 'after', borderColor: css('--accent'), backgroundColor: css('--accent') + '26',
    fill: 'origin', borderWidth: 2, pointRadius: 0 }] }, options: opts });
  const caja = document.getElementById('iot-hist-cambios');
  caja.innerHTML = d.cambios.length
    ? '<table style="font-size:13px"><tbody>' + d.cambios.map(c =>
        `<tr><td style="padding:2px 18px 2px 0;white-space:nowrap">${escHtml(fechaCortaIot(c.fecha_hora))}</td>
         <td><span class="iot-zona ${c.zona || ''}" style="margin:0">${escHtml(c.estado)}</span></td></tr>`).join('') + '</tbody></table>'
    : '';
}

function pintarHistorialIot(d) {
  const dig = d.tipo === 'digital';
  document.getElementById('iot-hist-explica-an').hidden = dig;
  document.getElementById('iot-hist-explica-dig').hidden = !dig;
  document.getElementById('iot-hist-cambios').hidden = !dig;
  document.getElementById('iot-hist-titulo').textContent = `Historial · ${d.label}`;
  if (dig) return pintarHistorialDigitalIot(d);
  const u = d.unidad ? ' ' + d.unidad : '';
  const r = d.resumen;
  document.getElementById('iot-hist-resumen').innerHTML = [['Mínimo', r.min], ['Promedio', r.prom], ['Máximo', r.max]]
    .map(([t, v]) => `<div><span class="lac-caption">${t}</span><b>${v == null ? '—' : escHtml(fmt(v) + u)}</b></div>`)
    .join('') + `<div><span class="lac-caption">${d.sensor === 'ith' ? 'Tramos' : 'Lecturas'}</span><b>${r.n.toLocaleString('es-AR')}</b></div>`;

  const etiquetas = d.puntos.map(p => etiquetaHistIot(p.t, d.rango));
  const conRango = d.puntos.some(p => p.min != null);
  const datasets = [];
  if (conRango) {
    datasets.push({ label: 'Mínimo', data: d.puntos.map(p => p.min), borderWidth: 0, pointRadius: 0, fill: false });
    datasets.push({ label: 'Máximo', data: d.puntos.map(p => p.max), borderWidth: 0, pointRadius: 0, fill: '-1',
                    backgroundColor: css('--accent') + '1f' });
  }
  datasets.push({ label: 'Promedio', data: d.puntos.map(p => p.prom), borderColor: css('--accent'),
                  backgroundColor: css('--accent'), borderWidth: 2, pointRadius: 0, tension: .2, spanGaps: true });

  // El eje incluye los límites de color, aunque los datos no lleguen: así se ve cuánto falta para cada zona.
  const lims = LIMITES_IOT.map(k => d.limites[k]).filter(v => v != null);
  const opts = baseOpts(false);
  opts.scales.y.beginAtZero = false;
  opts.scales.x.ticks = { maxTicksLimit: 8, autoSkip: true, maxRotation: 0 };
  if (lims.length) { opts.scales.y.suggestedMin = Math.min(...lims); opts.scales.y.suggestedMax = Math.max(...lims); }
  opts.interaction = { mode: 'index', intersect: false };
  opts.plugins.iotZonas = { limites: d.limites };
  opts.plugins.tooltip = { callbacks: { label: c => `${c.dataset.label}: ${fmt(c.parsed.y)}${u}` } };
  chartIotHist = dibujar('iot-hist-canvas', chartIotHist, { type: 'line', data: { labels: etiquetas, datasets }, options: opts });
}

async function cargarHistorialIot() {
  const estado = document.getElementById('iot-hist-estado');
  const pedido = ++iotHistPedido;     // si se toca otra pestaña antes de que llegue, la respuesta vieja se descarta
  estado.textContent = 'Cargando…';
  try {
    const d = await pedirJSON(`/api/iot/historial?sensor=${encodeURIComponent(iotHistSensor)}&rango=${iotHistRango}`);
    if (pedido !== iotHistPedido) return;
    pintarHistorialIot(d);
    const hay = d.tipo === 'digital' ? d.tramos.length : d.puntos.length;
    estado.textContent = hay ? '' : (d.tipo === 'digital' ? 'Todavía no hay cambios registrados en este período.' : 'Todavía no hay lecturas en este período.');
  } catch (e) {
    if (pedido === iotHistPedido) estado.textContent = 'Error: ' + e.message;
  }
}

function abrirHistorialIot(clave) {
  iotHistSensor = clave;
  iotHistRango = 'dia';
  document.querySelectorAll('#iot-hist-tabs [data-rango]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.rango === 'dia')));
  document.getElementById('iot-hist-dialogo').showModal();
  cargarHistorialIot();
}

document.getElementById('iot-hist-tabs').addEventListener('click', ev => {
  const b = ev.target.closest('[data-rango]');
  if (!b) return;
  iotHistRango = b.dataset.rango;
  document.querySelectorAll('#iot-hist-tabs [data-rango]').forEach(x =>
    x.setAttribute('aria-pressed', String(x === b)));
  cargarHistorialIot();
});
document.getElementById('iot-hist-cerrar').addEventListener('click', () => document.getElementById('iot-hist-dialogo').close());
document.getElementById('iot-hist-dialogo').addEventListener('click', ev => {
  if (ev.target.id === 'iot-hist-dialogo') ev.target.close();   // clic en el fondo oscuro
});
document.getElementById('iot-hist-dialogo').addEventListener('close', () => {
  iotHistPedido++;                                              // lo que venga en camino ya no se pinta
  if (chartIotHist) { chartIotHist.destroy(); chartIotHist = null; }
});

const IOT_REFRESCO_MS = 5000;
let iotTimer = null;

async function cargarIot() {
  try {
    const d = await pedirJSON('/api/iot/estado?tambo=' + encodeURIComponent(tamboActual));
    pintarIotEstado(d.sistema);
    pintarIotSensores(d.sensores);
  } catch (e) {
    document.getElementById('iot-estado-cuerpo').innerHTML =
      `<div class="aviso">Error: ${e.message}</div>`;
  }
}

function iniciarIotVivo() {
  clearInterval(iotTimer);
  refrescoSinSolape(cargarIot, IOT_REFRESCO_MS, id => { iotTimer = id; }, true);
}

function detenerIotVivo() {
  clearInterval(iotTimer);
}

function pintarSaludConductividad(d) {
  const idx = { fecha: d.columns.indexOf('fecha'), grupo: d.columns.indexOf('grupo'),
                cond: d.columns.indexOf('cond_promedio') };
  const fechas = [...new Set(d.rows.map(r => String(r[idx.fecha]).slice(0, 10)))].sort();
  const grupos = [...new Set(d.rows.map(r => r[idx.grupo]))];
  const porGrupo = {};
  d.rows.forEach(r => {
    const g = r[idx.grupo];
    (porGrupo[g] = porGrupo[g] || {})[String(r[idx.fecha]).slice(0, 10)] = r[idx.cond];
  });
  const datasets = grupos.map((g, i) => ({
    label: g, data: fechas.map(f => porGrupo[g][f] ?? null),
    borderColor: SERIES[i % SERIES.length], backgroundColor: SERIES[i % SERIES.length],
    pointRadius: 0, borderWidth: 1.8, tension: .25, spanGaps: true,
  }));
  // Línea de referencia del umbral de sospecha.
  datasets.push({
    label: `Umbral ${d.umbral}`, data: fechas.map(() => d.umbral),
    borderColor: css('--critical'), borderDash: [6, 4], borderWidth: 1.4, pointRadius: 0,
  });
  chartSaludCond = dibujar('chart-salud-cond', chartSaludCond, {
    type: 'line', data: { labels: fechas, datasets }, options: baseOpts(true),
  });
}

// --- Indicadores: número grande, sin gráfico ---------------------------
// Se probaron dos vúmetros gráficos (dial de aguja, barra de LEDs) y la app
// se sentía pesada igual — se prioriza velocidad por sobre el gráfico:
// misma tarjeta simple que ya se usa en el Dashboard (etiqueta + cifra
// grande), nada de SVG ni de reconstrucción por refresco.
function vumetroHTML(key, { valor, unidad, label, sub, target, disabled }) {
  const click = (!disabled && target)
    ? ` onclick="irASeccionSalud('${target}')" style="cursor:pointer"`
    : '';
  return `<div class="lac-metric" style="min-width:160px"${click}>
    <div class="lac-metric__label">${label}</div>
    <div class="lac-metric__value" id="vu-${key}-val">${disabled ? '—' : fmt(valor) + (unidad || '')}</div>
    <div class="lac-caption" id="vu-${key}-sub" style="margin-top:4px">${disabled ? 'sin instalar' : (sub || '')}</div>
  </div>`;
}

function pintarVumetros(contId, specs) {
  document.getElementById(contId).innerHTML = specs.map(s => vumetroHTML(s.key, s)).join('');
}

// Resumen de Salud: una tarjeta por sección con SU porcentaje, que abre la
// pestaña de esa sección. `d` trae lo que ya cargó cada sección (null si no
// llegó) y `listos[i]` dice si esa sección TERMINÓ (ver el orden de SECCIONES
// en cargarSalud): terminada y sin datos = "no disponible" (p.ej. la sala no
// tiene cámara BCS), no terminada = "calculando".
//
// A propósito NO hay colores de semáforo: ninguno de estos porcentajes tiene un
// umbral confirmado por el tambo, y ponerle verde/rojo a un número sin umbral
// es inventarlo. La barra solo muestra la proporción.
function pintarSaludResumen(d, listos) {
  const fmt1 = n => (Math.round(n * 10) / 10).toLocaleString('es-AR');
  const pct = (a, b) => b ? 100 * a / b : null;
  const cartas = [];
  const base = (tab, titulo, i) => ({ tab, titulo, estado: listos[i] ? 'nd' : 'calc' });

  // Atención (clásico y experimental): vacas con alguna señal / vacas evaluadas.
  for (const [clave, tab, titulo, i, motivo] of [['atencion', 'atencion', 'Atención vacas', 0, 'con alguna señal'],
                                                  ['atencion2', 'atencion2', 'Atención (experimental)', 1, 'con score ≥ 2 (experimental)']]) {
    const c = base(tab, titulo, i), x = d[clave];
    if (x) {
      const n = x.con_alerta ?? (x.vacas || []).length, tot = x.evaluadas;
      c.estado = 'ok';
      if (tot) { c.pct = pct(n, tot); c.sub = `${n.toLocaleString('es-AR')} de ${tot.toLocaleString('es-AR')} vacas ${motivo}`; }
      else { c.valorTxt = String(n); c.sub = 'vacas a revisar'; }
    }
    cartas.push(c);
  }

  // Células somáticas: % de vacas con RCS > 300.000 en su último control.
  {
    const c = base('rcs', 'Células somáticas', 2), x = d.rcsGrupo;
    if (x && x.filas) {
      const tot = x.filas.reduce((a, f) => a + (f.vacas || 0), 0);
      const altas = x.filas.reduce((a, f) => a + (f.altas_ultimo || 0), 0);
      const nuevas = x.filas.reduce((a, f) => a + (f.nuevas || 0), 0);
      c.estado = 'ok'; c.pct = pct(altas, tot);
      c.sub = `${altas} de ${tot.toLocaleString('es-AR')} vacas con RCS > 300.000 · ${nuevas} casos nuevos`;
    }
    cartas.push(c);
  }

  // Condición corporal: % de vacas fuera de su rango para el DEL (el backend
  // ya compara contra la curva objetivo; sin DEL no hay con qué comparar).
  {
    const c = base('bcs', 'Condición corporal', 4), x = d.bcs;
    if (x && x.vacas) {
      const evaluables = x.vacas.filter(v => v.fuera_de_rango != null);
      const fuera = evaluables.filter(v => v.fuera_de_rango).length;
      c.estado = 'ok'; c.pct = pct(fuera, evaluables.length);
      c.sub = `${fuera.toLocaleString('es-AR')} de ${evaluables.length.toLocaleString('es-AR')} vacas fuera de su rango para el DEL`;
    } else if (listos[4]) c.sub = 'esta sala no tiene cámara BCS';
    cartas.push(c);
  }

  // Conductividad: % de ordeños con conductividad relativa > umbral, el último
  // día COMPLETO (el último suele estar a medio cargar: se descarta con el
  // mismo criterio que la estadística de producción, 60% de lo habitual).
  {
    const c = base('cond', 'Conductividad', 5), x = d.cond;
    if (x && x.rows && x.rows.length) {
      const ix = Object.fromEntries(x.columns.map((n, k) => [n, k]));
      const dias = {};
      for (const r of x.rows) {
        const f = String(r[ix.fecha]).slice(0, 10);
        dias[f] = dias[f] || { n: 0, altas: 0 };
        dias[f].n += r[ix.ordenos] || 0; dias[f].altas += r[ix.vacas_altas] || 0;
      }
      const cuentas = Object.values(dias).map(v => v.n).sort((a, b) => a - b);
      const tipico = cuentas[Math.floor(cuentas.length / 2)] || 0;
      const fechas = Object.keys(dias).filter(f => dias[f].n >= tipico * 0.6).sort();
      const f = fechas[fechas.length - 1];
      if (f) {
        c.estado = 'ok'; c.pct = pct(dias[f].altas, dias[f].n);
        c.sub = `de los ordeños del ${f.split('-').reverse().join('/')} con conductividad > ${x.umbral ?? 115}`;
      }
    }
    cartas.push(c);
  }

  // Producción: kg por ordeño del tambo en las dos últimas fechas que hay
  // (ponderado por los ordeños de cada rodeo y solo con los rodeos que tienen
  // las dos), nombradas porque los datos pueden ser de hace días.
  {
    const c = base('prod', 'Producción de leche', 6), x = d.prod;
    if (x && x.rodeos) {
      const dia = iso => `${_DIAS_SEM[new Date(iso + 'T00:00:00').getDay()]} ${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
      const [ultima, previa] = [...new Set(x.rodeos.flatMap(r => (r.filas || []).map(f => f.fecha)).filter(Boolean))].sort().reverse();
      let kg = 0, n = 0, kgPrevia = 0, nPrevia = 0;
      for (const r of x.rodeos) {
        const [a, b] = [ultima, previa].map(fecha => (r.filas || []).find(f => f.fecha === fecha));
        if (a?.kg_por_ordeno != null && a.ordenos && b?.kg_por_ordeno != null && b.ordenos) {
          kg += a.kg_por_ordeno * a.ordenos; n += a.ordenos;
          kgPrevia += b.kg_por_ordeno * b.ordenos; nPrevia += b.ordenos;
        }
      }
      if (n && kgPrevia) {
        const actual = kg / n, antes = kgPrevia / nPrevia, v = 100 * (actual - antes) / antes;
        c.estado = 'ok'; c.valorTxt = `${v > 0 ? '+' : ''}${fmt1(v)}%`; c.sinBarra = true;
        c.sub = `kg por ordeño del tambo: ${fmt1(actual)} el ${dia(ultima)} y ${fmt1(antes)} el ${dia(previa)}`;
      }
    }
    cartas.push(c);
  }

  // Problemas podales: sin denominador (la cámara solo lista las vacas con
  // alerta), así que va la cantidad y no un porcentaje inventado.
  {
    const c = base('podal', 'Problemas podales', 7);
    if (d.podalEstado && d.podalEstado.habilitado) {
      const n = (d.podalVacas || []).length;
      c.estado = 'ok'; c.valorTxt = String(n); c.sinBarra = true; c.sub = 'vacas con alerta (la cámara no informa el total evaluado)';
    } else if (d.podalEstado) { c.estado = 'nd'; c.sub = 'cámaras de la rotativa (a instalar)'; }
    cartas.push(c);
  }
  // Placeholders: sensores todavía no conectados en este tambo.
  cartas.push({ tab: null, titulo: 'Rumia', estado: 'nd', sub: 'collar DeLaval (a conectar)' });
  cartas.push({ tab: null, titulo: 'Ingesta', estado: 'nd', sub: 'collar DeLaval (a conectar)' });

  document.getElementById('salud-resumen-card').innerHTML = cartas.map(c => {
    const nd = c.estado === 'nd' || !c.tab;
    const valor = c.estado === 'ok' ? (c.valorTxt ?? (c.pct == null ? '—' : fmt1(c.pct) + '%'))
                : c.estado === 'calc' ? '…' : '—';
    const sub = c.estado === 'calc' ? 'calculando…' : (c.sub || 'sin datos');
    const barra = (c.estado === 'ok' && c.pct != null && !c.sinBarra)
      ? `<span class="salud-res-barra"><i style="width:${Math.min(100, Math.max(0, c.pct))}%"></i></span>` : '';
    const ver = nd ? '' : '<span class="salud-res-ver">Ver detalle ›</span>';
    const attrs = nd ? '' : ` data-tab="${c.tab}"`;
    return `<${nd ? 'div' : 'button type="button"'} class="salud-res-card${nd ? ' nd' : ''}"${attrs}>
      <span class="salud-res-titulo">${escHtml(c.titulo)}</span>
      <span class="salud-res-valor">${valor}</span>${barra}
      <span class="salud-res-sub">${escHtml(sub)}</span>${ver}
    </${nd ? 'div' : 'button'}>`;
  }).join('');
}

document.getElementById('salud-resumen-card')?.addEventListener('click', ev => {
  const card = ev.target.closest('[data-tab]');
  if (!card) return;
  activarTabSalud(card.dataset.tab);
  document.getElementById('salud-tabs')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
});


function pintarPodalCamaras(estado) {
  const cont = document.getElementById('podal-camaras');
  // El módulo anterior solo se ve si el tambo lo tiene configurado; si no, queda lo que mide la Jetson (templates/_podal_jetson.html).
  document.getElementById('podal-legado').hidden = !(estado && estado.habilitado);
  if (!estado || !estado.habilitado) {
    cont.innerHTML = 'Sin cámaras configuradas para este tambo (ver <code>config_podal.py</code>).';
    return;
  }
  const punto = ok => `<span style="color:${ok ? 'var(--good)' : 'var(--critical)'}">●</span>`;
  cont.innerHTML = `${punto(estado.camara_marcha_conectada)} Cámara de marcha
    ${punto(estado.camara_posicion_conectada)} Cámara de posición
    ${estado.activa && estado.detectando ? '<span class="chip ambar" style="margin-left:6px">detectando…</span>' : ''}
    <button class="secundario" id="podal-toggle" style="margin-left:10px">
      ${estado.activa ? 'Detener captura' : 'Iniciar captura'}
    </button>
    ${estado.ultimo_error ? `<span style="color:var(--critical)"> — ${estado.ultimo_error}</span>` : ''}`;
  document.getElementById('podal-toggle').addEventListener('click', async () => {
    await pedirJSON(`/api/podal/${estado.activa ? 'detener' : 'iniciar'}?tambo=${encodeURIComponent(tamboActual)}`,
      { method: 'POST' });
    cargarPodalVivo();
  });
}

function pintarPodalSnapshots(estado) {
  const cache = Date.now();
  [['posicion', estado && estado.camara_posicion_conectada],
   ['marcha', estado && estado.camara_marcha_conectada]].forEach(([cam, conectada]) => {
    const img = document.getElementById('podal-img-' + cam);
    const vacio = document.getElementById('podal-img-' + cam + '-vacio');
    if (estado && estado.activa && conectada) {
      img.src = `/api/podal/snapshot/${cam}?tambo=${encodeURIComponent(tamboActual)}&_=${cache}`;
      img.hidden = false; vacio.hidden = true;
    } else {
      img.hidden = true; vacio.hidden = false;
    }
  });
}

function pintarPodalRecientes(lecturas) {
  const cont = document.getElementById('podal-recientes');
  if (!lecturas.length) {
    cont.innerHTML = `<div class="aviso">Todavía no se registró ninguna pasada.</div>`;
    return;
  }
  const colorScore = s => s >= 4 ? 'var(--critical)' : (s >= 3 ? 'var(--warning)' : 'var(--good)');
  cont.innerHTML = `<div class="tabla-scroll" style="max-height:240px"><table>
    <thead><tr><th>Hora</th><th>Vaca</th><th>Score</th><th>Motivo</th></tr></thead>
    <tbody>` + lecturas.map(l => `<tr>
      <td>${l.ts}</td>
      <td>${l.rp != null ? (enlaceRP(l.rp) ?? fmt(l.rp)) : '<span class="aviso">sin identificar</span>'}</td>
      <td style="font-weight:700;color:${colorScore(l.score)}">${l.score}</td>
      <td>${(l.motivos || []).join(' · ') || '—'}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}

function pintarPodal(d) {
  const cont = document.getElementById('podal-cuerpo');
  const vacas = d.vacas || [];
  if (!vacas.length) {
    cont.innerHTML = `<div class="aviso" style="margin-top:6px">Ninguna vaca con alerta de renguera. ✔</div>`;
    return;
  }
  cont.innerHTML = `<div class="tabla-scroll" style="max-height:360px"><table>
    <thead><tr><th>Vaca</th><th>Score reciente</th><th>Referencia</th><th>Tendencia</th>
      <th>Lecturas</th><th>Motivo</th></tr></thead>
    <tbody>` + vacas.map(v => `<tr>
      <td>${enlaceRP(v.rp) ?? fmt(v.rp)}</td>
      <td style="font-weight:700;color:${v.score_reciente >= 4 ? 'var(--critical)' : 'var(--warning)'}">${v.score_reciente}</td>
      <td>${v.score_referencia == null ? '—' : v.score_referencia}</td>
      <td>${v.tendencia == null ? '—' : (v.tendencia > 0 ? '+' : '') + v.tendencia}</td>
      <td>${v.n_lecturas}</td>
      <td>${(v.motivos || []).join(' · ') || '—'}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}

let chartPodal = null;

async function verTendenciaPodal(rp) {
  const box = document.getElementById('podal-chart-box');
  try {
    const d = await pedirJSON(`/api/podal/historial/${encodeURIComponent(rp)}?tambo=${encodeURIComponent(tamboActual)}`);
    const lecturas = (d.lecturas || []).slice().reverse();
    if (!lecturas.length) {
      box.hidden = true;
      alert(`Sin lecturas guardadas para la vaca ${rp}.`);
      return;
    }
    box.hidden = false;
    chartPodal = dibujar('chart-podal', chartPodal, {
      type: 'line',
      data: {
        labels: lecturas.map(l => l.ts),
        datasets: [{ label: `Score renguera — vaca ${rp}`, data: lecturas.map(l => l.score),
          borderColor: css('--accent'), pointRadius: 2 }],
      },
      options: baseOpts(true),
    });
  } catch (e) {
    box.hidden = true;
    alert(e.message || 'No se pudo cargar la tendencia.');
  }
}

document.getElementById('podal-buscar-btn').addEventListener('click', () => {
  const rp = document.getElementById('podal-buscar-rp').value.trim();
  if (rp) verTendenciaPodal(rp);
});

const PODAL_REFRESCO_MS = 4000;
let podalTimer = null;

async function cargarPodalVivo() {
  try {
    const est = await pedirJSON('/api/podal/estado?tambo=' + encodeURIComponent(tamboActual));
    pintarPodalCamaras(est);
    pintarPodalSnapshots(est);
  } catch (e) { /* la tarjeta de salud ya muestra errores generales */ }
  try {
    const rec = await pedirJSON('/api/podal/recientes?tambo=' + encodeURIComponent(tamboActual) + '&limite=15');
    pintarPodalRecientes(rec.lecturas || []);
  } catch (e) { /* idem */ }
}

function iniciarPodalVivo() {
  clearInterval(podalTimer);
  refrescoSinSolape(cargarPodalVivo, PODAL_REFRESCO_MS, id => { podalTimer = id; }, true);
  if (window.podalJetsonIniciar) window.podalJetsonIniciar();      // lo que mide la Jetson (templates/_podal_jetson.html)
}

function detenerPodalVivo() {
  clearInterval(podalTimer);
  if (window.podalJetsonDetener) window.podalJetsonDetener();
}

// `limpiar`: false SOLO en el reintento automático de abajo. Al cambiar de
// tambo (o entrar a la pantalla, o tocar "Actualizar") tiene que ser true:
// SIN esto, las tarjetas grandes (RCS, BCS, Atención) se quedaban con el
// último número pintado —el del tambo anterior— hasta que la consulta nueva
// terminaba, y en una base lenta eso puede tardar minutos. Con dos tambos que
// dan números bien distintos (uno con controles de RCS cargados y el otro
// sin ninguno) el resultado se leía como "da lo mismo en los dos", cuando en
// realidad eran los mismos números viejos todavía pegados en pantalla.
// El reintento SÍ pasa `false`: ahí no hay que borrar lo que ya cargó bien
// solo porque una sección lenta todavía no terminó.
