// --- Pestañas de "Salud del rodeo" -----------------------------------------
// Cada pestaña es la lista de tarjetas que muestra; las demás se ocultan. El
// encabezado (título, Actualizar, estado) queda fijo en todas.
const SALUD_TABS = {
  resumen: ['salud-resumen-card', 'salud-mapa-card'],
  atencion: ['salud-atencion-card'],
  atencion2: ['salud-atencion2-card'],
  // Todo lo de células somáticas junto: el último control por rodeo, las vacas
  // con RCS alto, y el análisis en el tiempo.
  rcs: ['salud-rcs-grupo-card', 'salud-rcs-vacas-card', 'salud-rcs-analisis-card', 'salud-rcs-dinamica-card', 'salud-rcs-prod-card'],
  bcs: ['salud-bcs-card', 'salud-bcs-capturas-card', 'salud-peso-card', 'salud-decision-card'],
  cond: ['salud-cond-card'],
  prod: ['salud-caidas-card', 'salud-prod-card'],
  podal: ['salud-podal-card'],
};
let saludTabActual = 'resumen';

function activarTabSalud(tab) {
  if (!SALUD_TABS[tab]) tab = 'resumen';
  saludTabActual = tab;
  document.querySelectorAll('#salud-tabs [data-tab]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.tab === tab)));
  Object.entries(SALUD_TABS).forEach(([clave, ids]) => ids.forEach(id => {
    const el = document.getElementById(id);
    if (el) el.hidden = clave !== tab;
  }));
  if (tab === 'rcs') cargarSaludRcsHist();
  if (tab === 'prod' && paginaActual === 'salud') window.caidas?.preparar();
  // Las cámaras de "Problemas podales" refrescan cada pocos segundos: solo
  // mientras esa pestaña se está mirando.
  if (tab === 'podal' && paginaActual === 'salud') iniciarPodalVivo(); else detenerPodalVivo();
  // Las fotos de la Jetson para el score corporal se cuentan cada 30 s, solo mientras se mira esa pestaña.
  if (tab === 'bcs' && paginaActual === 'salud') { if (window.bcsCapturasIniciar) window.bcsCapturasIniciar(); } else if (window.bcsCapturasDetener) window.bcsCapturasDetener();
  if (tab === 'bcs' && paginaActual === 'salud') { if (window.pesoCamaraIniciar) window.pesoCamaraIniciar(); if (window.pesoDecisionIniciar) window.pesoDecisionIniciar(); } else { if (window.pesoCamaraDetener) window.pesoCamaraDetener(); if (window.pesoDecisionDetener) window.pesoDecisionDetener(); }
  // Un gráfico que se dibujó con su tarjeta oculta quedó con tamaño 0:
  // al mostrarla hay que pedirle que se mida de nuevo.
  requestAnimationFrame(() => Object.values(Chart.instances).forEach(c => c.resize()));
}

// Un gráfico dibujado con el desplegable cerrado queda de 0x0: al abrirlo se vuelve a medir.
document.getElementById('salud-prod-detalle')?.addEventListener('toggle', () => Object.values(Chart.instances).forEach(c => c.resize()));
document.getElementById('salud-tabs')?.addEventListener('click', ev => {
  const btn = ev.target.closest('[data-tab]');
  if (btn) activarTabSalud(btn.dataset.tab);
});
activarTabSalud('resumen');   // el HTML trae todas las tarjetas visibles: dejar solo las de esta pestaña

// Los indicadores de arriba saltan a una tarjeta: si está en otra pestaña,
// primero hay que ir a esa, o el destino está oculto.
function irASeccionSalud(id) {
  const tab = Object.keys(SALUD_TABS).find(t => SALUD_TABS[t].includes(id));
  if (tab && tab !== saludTabActual) activarTabSalud(tab);
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// --- Análisis de RCS: el RCS en el tiempo, por rodeo -----------------------
// El backend manda un renglón por (control lechero, rodeo del día) con la
// cantidad de muestras y la SUMA de RCS, no el promedio: todo lo de acá
// (cualquier rango de fechas, comparación, "todo el rodeo") se arma sumando,
// sin volver a la base. Un promedio de período es suma/cantidad, no un
// promedio de promedios.
let saludRcsHist = null, chartSaludRcsHist = null, saludRcsHistReintento = null;
const rcshOcultos = new Set();
const RCSH_COLORES = ['#38bdf8', '#22c55e', '#f59e0b', '#a78bfa', '#f472b6', '#2dd4bf', '#fb7185', '#84cc16', '#e879f9'];
const RCSH_MIN_MUESTRAS = 30;
// En el GRÁFICO no se dibuja el promedio de un control con menos vacas que esto
// en un rodeo: con 1 o 2 vacas el "promedio" es esa vaca (en La Ponderosa,
// Rodeo 5 dio 495.000 y 5.000 en dos controles seguidos) y estira el eje.
// La tabla sí las cuenta: ahí las muestras suman al período.
const RCSH_MIN_PUNTO = 10;

async function cargarSaludRcsHist() {
  clearTimeout(saludRcsHistReintento);
  if (saludRcsHist && saludRcsDin) { pintarRcsHist(); return; }
  let falta = false;
  if (!saludRcsHist) {
    document.getElementById('rcsh-estado').textContent = 'Cargando…';
    const ok = await seccionSalud('/api/salud/rcs_historico', 'rcsh-estado', d => {
      saludRcsHist = d;
      iniciarRcsHist();
    });
    if (!ok) falta = true;
  }
  if (!saludRcsDin) {
    const ok = await seccionSalud('/api/salud/rcs_dinamica', 'rcsd-estado', d => {
      saludRcsDin = d;
      document.getElementById('rcsd-estado').textContent = '';
      if (saludRcsHist) pintarRcsHist();
    });
    if (!ok) falta = true;
  }
  // Base lenta: los endpoints contestan 202 mientras calculan. Se reintenta
  // solo, pero solo si el usuario sigue mirando esta pestaña.
  if (falta) saludRcsHistReintento = setTimeout(() => {
    if (saludTabActual === 'rcs') cargarSaludRcsHist();
  }, 8000);
}

const rcshSumarDias = (iso, n) => {
  const d = new Date(iso + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};
const rcshDiasEntre = (a, b) => Math.round((new Date(b + 'T00:00:00Z') - new Date(a + 'T00:00:00Z')) / 86400000);

function iniciarRcsHist() {
  const filas = saludRcsHist.filas || [];
  document.getElementById('rcsh-estado').textContent = '';
  if (!filas.length) {
    document.getElementById('rcsh-estado').textContent = 'Sin controles lecheros con RCS registrados.';
    return;
  }
  const fechas = [...new Set(filas.map(f => f.fecha))].sort();
  const hasta = fechas[fechas.length - 1];
  // Por defecto: los últimos 6 controles contra los 6 anteriores. Con un solo
  // control por mes son 6 meses contra 6 meses, pero se cuenta en CONTROLES y
  // no en meses por si el tambo controla con otra frecuencia.
  const desde = fechas[Math.max(0, fechas.length - 6)];
  for (const [id, v] of [['rcsh-a-desde', desde], ['rcsh-a-hasta', hasta]]) {
    const el = document.getElementById(id);
    el.value = v; el.min = fechas[0]; el.max = hasta;
  }
  for (const id of ['rcsh-b-desde', 'rcsh-b-hasta']) {
    const el = document.getElementById(id);
    el.min = fechas[0]; el.max = hasta;
  }
  pintarRcsHist();
}

for (const id of ['rcsh-a-desde', 'rcsh-a-hasta', 'rcsh-b-desde', 'rcsh-b-hasta', 'rcsh-modo', 'rcsh-metrica', 'rcsd-metrica', 'rcsp-ref']) {
  document.getElementById(id)?.addEventListener('change', () => { if (saludRcsHist) pintarRcsHist(); });
}
// Cambiar la agrupación cambia QUÉ SON las series: lo que se ocultó con los chips ya no aplica.
document.getElementById('rcsh-grupo')?.addEventListener('change', () => {
  rcshOcultos.clear();
  if (saludRcsHist) pintarRcsHist();
});
document.getElementById('rcsh-rodeos')?.addEventListener('click', ev => {
  const chip = ev.target.closest('[data-rodeo]');
  if (!chip) return;
  const r = chip.dataset.rodeo;
  if (rcshOcultos.has(r)) rcshOcultos.delete(r); else rcshOcultos.add(r);
  pintarRcsHist();
});

// Cómo se agrupan las series: por rodeo (el del día del control), por lactancia
// o por tramo de días en leche. `rcshModoG` lo fija pintarRcsHist() al empezar.
let rcshModoG = 'rodeo';
const RCSH_LACT = { 1: '1ª lactancia', 2: '2ª lactancia', 3: '3ª o más', 0: 'Sin dato' };
function rcshClave(f) {
  if (rcshModoG === 'lact') return RCSH_LACT[f.lact] || 'Sin dato';
  if (rcshModoG === 'del') return f.banda ? `${(saludRcsHist.bandas_del || {})[f.banda] || f.banda} DEL` : 'Sin dato';
  return f.grupo;
}
// Orden de las series: por número de rodeo, de lactancia o de tramo.
function rcshOrden(f) {
  return rcshModoG === 'lact' ? (f.lact || 99) : rcshModoG === 'del' ? (f.banda || 99) : f.numero;
}

// {n, prom, pct} de una serie (o de todas, con rodeo=null) en [desde, hasta].
function rcshAgregar(filas, desde, hasta, rodeo) {
  let n = 0, suma = 0, altas = 0;
  for (const f of filas) {
    if (f.fecha < desde || f.fecha > hasta) continue;
    if (rodeo != null && rcshClave(f) !== rodeo) continue;
    n += f.vacas; suma += f.suma_scc; altas += f.altas;
  }
  return n ? { n, prom: suma / n, pct: 100 * altas / n } : null;
}

function pintarRcsHist() {
  const filas = saludRcsHist.filas || [];
  const estado = document.getElementById('rcsh-estado');
  rcshModoG = document.getElementById('rcsh-grupo').value;
  const modo = document.getElementById('rcsh-modo').value;
  const metrica = document.getElementById('rcsh-metrica').value;
  const aD = document.getElementById('rcsh-a-desde').value, aH = document.getElementById('rcsh-a-hasta').value;
  document.getElementById('rcsh-b-rango').style.display = modo === 'otro' ? 'flex' : 'none';
  if (!aD || !aH || aD > aH) { estado.textContent = 'Elegí un período válido (desde no puede ser posterior a hasta).'; return; }

  let bD = null, bH = null;
  if (modo === 'anterior') {
    bH = rcshSumarDias(aD, -1);
    bD = rcshSumarDias(bH, -rcshDiasEntre(aD, aH));
    document.getElementById('rcsh-b-desde').value = bD;
    document.getElementById('rcsh-b-hasta').value = bH;
  } else if (modo === 'otro') {
    bD = document.getElementById('rcsh-b-desde').value; bH = document.getElementById('rcsh-b-hasta').value;
    if (!bD || !bH || bD > bH) { estado.textContent = 'Elegí un rango válido para comparar.'; return; }
  }
  const hayB = bD != null;

  // Rodeos que aparecen en alguno de los períodos, en orden de número.
  const enRango = f => (f.fecha >= aD && f.fecha <= aH) || (hayB && f.fecha >= bD && f.fecha <= bH);
  const rodeos = [];
  for (const f of filas.filter(enRango).sort((x, y) => rcshOrden(x) - rcshOrden(y))) {
    const k = rcshClave(f);
    if (!rodeos.includes(k)) rodeos.push(k);
  }
  const colorDe = r => RCSH_COLORES[rodeos.indexOf(r) % RCSH_COLORES.length];
  if (!rodeos.length) {
    estado.textContent = 'No hay controles lecheros en ese rango de fechas.';
    document.getElementById('rcsh-tabla').innerHTML = '';
    document.getElementById('rcsh-rodeos').innerHTML = '';
    if (chartSaludRcsHist) { chartSaludRcsHist.destroy(); chartSaludRcsHist = null; }
    return;
  }
  estado.textContent = '';

  // Chips para mostrar/ocultar rodeos en el gráfico.
  document.getElementById('rcsh-rodeos').innerHTML = rodeos.map(r => {
    const off = rcshOcultos.has(r);
    return `<button type="button" class="secundario" data-rodeo="${escHtml(r)}"
      style="padding:3px 10px;font-size:12px;${off ? 'opacity:.45' : ''}" aria-pressed="${!off}"
      title="${off ? 'Mostrar' : 'Ocultar'} en el gráfico">
      <span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${colorDe(r)};margin-right:6px"></span>${escHtml(r)}</button>`;
  }).join('');

  // --- Gráfico: una línea por rodeo + "Todo el rodeo", todos los controles
  // de los dos períodos. Punto lleno = período elegido, hueco = el comparado.
  const fechas = [...new Set(filas.filter(enRango).map(f => f.fecha))].sort();
  const enA = f => f >= aD && f <= aH;
  let rcshPuntosOmitidos = 0;
  const valor = (a) => a == null ? null : (metrica === 'prom' ? Math.round(a.prom) : Math.round(a.pct * 10) / 10);
  const serie = (rodeo, color, nombre, grueso) => {
    const aggs = fechas.map(f => rcshAgregar(filas, f, f, rodeo));
    const pocos = aggs.filter(a => a && rodeo != null && a.n < RCSH_MIN_PUNTO).length;
    if (pocos) rcshPuntosOmitidos += pocos;
    return {
      label: nombre,
      data: aggs.map(a => (a && rodeo != null && a.n < RCSH_MIN_PUNTO) ? null : valor(a)),
      _n: aggs.map(a => a ? a.n : 0),
      borderColor: color, backgroundColor: color, borderWidth: grueso ? 3.5 : 2,
      pointRadius: grueso ? 5 : 4,
      pointBackgroundColor: fechas.map(f => enA(f) ? color : 'transparent'),
      pointBorderColor: color, tension: 0.2, spanGaps: true,
    };
  };
  const datasets = [serie(null, css('--text-primary') || '#e6edf3', 'Todo el rodeo', true)]
    .concat(rodeos.filter(r => !rcshOcultos.has(r)).map(r => serie(r, colorDe(r), r, false)));
  const unidad = metrica === 'prom' ? ' cél/ml' : '%';
  const opts = baseOpts(true);
  opts.interaction = { mode: 'index', intersect: false };
  opts.plugins.tooltip = { callbacks: { label: c => {
    if (c.parsed.y == null) return null;
    const n = c.dataset._n[c.dataIndex];
    return `${c.dataset.label}: ${c.parsed.y.toLocaleString('es-AR')}${unidad}  (${n} vacas)`;
  } } };
  opts.scales.y.title = { display: true, text: metrica === 'prom' ? 'RCS promedio (cél/ml)' : '% de vacas con RCS > 300.000' };
  if (chartSaludRcsHist) chartSaludRcsHist.destroy();
  chartSaludRcsHist = new Chart(document.getElementById('chart-rcs-hist'), {
    type: 'line', data: { labels: fechas, datasets }, options: opts,
  });
  document.getElementById('rcsh-leyenda').textContent = [
    hayB ? `● punto lleno: período elegido (${aD} a ${aH}) · ○ punto hueco: período comparado (${bD} a ${bH}).` : '',
    rcshPuntosOmitidos ? `No se grafican ${rcshPuntosOmitidos} punto(s) de rodeos con menos de ${RCSH_MIN_PUNTO} vacas en ese control (siguen sumando en la tabla).` : '',
  ].filter(Boolean).join(' ');

  // --- Tabla: un renglón por rodeo, período contra período.
  const celda = a => a == null
    ? '<td colspan="3" class="aviso">sin muestras</td>'
    : `<td>${fmt(a.n)}${a.n < RCSH_MIN_MUESTRAS ? ' <span title="Pocas muestras: el promedio es poco confiable" style="cursor:help">⚠</span>' : ''}</td>
       <td>${milesRCS(a.prom)}</td><td>${fmt(Math.round(a.pct * 10) / 10)}%</td>`;
  const delta = (a, b, campo, esPct) => {
    if (!a || !b) return '<td>—</td>';
    const d = a[campo] - b[campo];
    const rel = b[campo] ? 100 * d / b[campo] : 0;
    const color = Math.abs(rel) < 5 ? '' : (d < 0 ? 'color:var(--good);font-weight:600' : 'color:var(--critical);font-weight:600');
    const flecha = d < 0 ? '▼' : d > 0 ? '▲' : '=';
    const txt = esPct ? `${d > 0 ? '+' : ''}${(Math.round(d * 10) / 10).toLocaleString('es-AR')} pts`
                      : `${d > 0 ? '+' : ''}${Math.round(d).toLocaleString('es-AR')}`;
    return `<td style="${color}">${flecha} ${txt}<span class="aviso"> (${rel > 0 ? '+' : ''}${Math.round(rel)}%)</span></td>`;
  };
  const filaHTML = (nombre, rodeo, color) => {
    const a = rcshAgregar(filas, aD, aH, rodeo);
    const b = hayB ? rcshAgregar(filas, bD, bH, rodeo) : null;
    const punto = color ? `<span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${color};margin-right:6px"></span>` : '';
    return `<tr><td style="white-space:nowrap">${punto}<b>${escHtml(nombre)}</b></td>${celda(a)}`
      + (hayB ? celda(b) + delta(a, b, 'prom', false) + delta(a, b, 'pct', true) : '') + `</tr>`;
  };
  document.getElementById('rcsh-tabla').innerHTML = `<div class="tabla-scroll"><table>
    <thead>
      <tr><th rowspan="2">${rcshModoG === 'lact' ? 'Lactancia' : rcshModoG === 'del' ? 'Días en leche' : 'Rodeo'}</th><th colspan="3">Período elegido<br><span class="aviso">${aD} a ${aH}</span></th>
        ${hayB ? `<th colspan="3">Período comparado<br><span class="aviso">${bD} a ${bH}</span></th>
                  <th colspan="2">Cambio (elegido − comparado)</th>` : ''}</tr>
      <tr><th>Muestras</th><th>RCS prom.</th><th>% &gt; 300.000</th>
        ${hayB ? `<th>Muestras</th><th>RCS prom.</th><th>% &gt; 300.000</th><th>RCS prom.</th><th>% &gt; 300.000</th>` : ''}</tr>
    </thead><tbody>
      ${filaHTML(rcshModoG === 'rodeo' ? 'Todo el rodeo' : 'Todas', null, null)}
      ${rodeos.map(r => filaHTML(r, r, colorDe(r))).join('')}
    </tbody></table></div>`;
  pintarRcsMatriz(filas, aD, aH);
  pintarRcsDin(aD, aH, bD, bH, hayB);
  pintarRcsProd(aD, aH, bD, bH, hayB);
}

// --- Rodeo × lactancia: ¿el rodeo es "malo" o tiene vacas de otra edad? ----
// El RCS sube con la edad de la vaca y con los días en leche, y los rodeos de
// este tambo se arman justamente por eso (Hospital, Vaquillonas...). Esta
// tabla abre cada rodeo por lactancia en el período elegido: si la diferencia
// entre rodeos desaparece dentro de cada columna, era composición, no manejo.
function pintarRcsMatriz(filas, aD, aH) {
  const cont = document.getElementById('rcsh-matriz');
  const LACTS = [[1, '1ª lactancia'], [2, '2ª lactancia'], [3, '3ª o más']];
  const por = {};   // rodeo -> lact -> {n, suma}
  const orden = {};
  for (const f of filas) {
    if (f.fecha < aD || f.fecha > aH) continue;
    orden[f.grupo] = f.numero;
    const r = (por[f.grupo] = por[f.grupo] || {});
    const c = (r[f.lact] = r[f.lact] || { n: 0, suma: 0 });
    c.n += f.vacas; c.suma += f.suma_scc;
  }
  const rodeos = Object.keys(por).sort((a, b) => orden[a] - orden[b]);
  if (!rodeos.length) { cont.innerHTML = ''; return; }
  const tot = {};   // todo el tambo
  for (const r of rodeos) for (const [l, c] of Object.entries(por[r])) {
    const t = (tot[l] = tot[l] || { n: 0, suma: 0 }); t.n += c.n; t.suma += c.suma;
  }
  const celda = (c, totalRodeo, de = 'del rodeo') => {
    if (!c || !c.n) return '<td class="aviso">—</td>';
    const aviso = c.n < RCSH_MIN_MUESTRAS ? ' <span title="Pocas muestras: el promedio es poco confiable" style="cursor:help">⚠</span>' : '';
    return `<td><b>${milesRCS(c.suma / c.n)}</b>${aviso}<br><span class="aviso">${fmt(c.n)} vacas · ${Math.round(100 * c.n / totalRodeo)}% ${de}</span></td>`;
  };
  const totalDe = o => Object.values(o).reduce((a, c) => a + c.n, 0);
  const fila = (nombre, o, color, de) => {
    const punto = color ? `<span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${color};margin-right:6px"></span>` : '';
    const t = totalDe(o);
    const todas = Object.values(o).reduce((a, c) => ({ n: a.n + c.n, suma: a.suma + c.suma }), { n: 0, suma: 0 });
    return `<tr><td style="white-space:nowrap">${punto}<b>${escHtml(nombre)}</b></td>`
      + LACTS.map(([l]) => celda(o[l], t, de)).join('')
      + `<td><b>${milesRCS(todas.suma / todas.n)}</b><br><span class="aviso">${fmt(todas.n)} vacas</span></td></tr>`;
  };
  cont.innerHTML = `<h3 style="margin:0 0 4px">Rodeo × lactancia <span class="aviso">· período elegido (${aD} a ${aH})</span></h3>
    <span class="aviso">RCS promedio de cada rodeo, abierto por la lactancia de la vaca. Si un rodeo se ve peor
    pero dentro de cada columna se parece al resto, la diferencia es de composición (edad), no de manejo.</span>
    <div class="tabla-scroll" style="margin-top:8px"><table>
    <thead><tr><th>Rodeo</th>${LACTS.map(([, t]) => `<th>${t}</th>`).join('')}<th>Todas</th></tr></thead>
    <tbody>${fila('Todo el tambo', tot, null, 'del tambo')}
      ${rodeos.map(r => fila(r, por[r], null)).join('')}</tbody></table></div>`;
}

// --- Dinámica: infecciones nuevas, curación y crónicas ----------------------
// Cada vaca contra SU control anterior (ver salud.sql_rcs_dinamica): de
// sana a alta es una infección nueva, de alta a sana es una curación, alta en
// los dos es crónica. Las tasas de un período salen de SUMAR los pares de sus
// controles, no de promediar tasas.
let saludRcsDin = null, chartRcsDin = null;

function rcsdContar(filas, desde, hasta, rodeo, tipo) {
  const c = { ss: 0, nueva: 0, curada: 0, cronica: 0 };
  for (const f of filas) {
    if (f.tipo !== tipo || f.fecha < desde || f.fecha > hasta) continue;
    if (rodeo != null && f.grupo !== rodeo) continue;
    if (!f.prev_alta && !f.curr_alta) c.ss += f.vacas;
    else if (!f.prev_alta && f.curr_alta) c.nueva += f.vacas;
    else if (f.prev_alta && !f.curr_alta) c.curada += f.vacas;
    else c.cronica += f.vacas;
  }
  const sanas = c.ss + c.nueva, altas = c.curada + c.cronica, tot = sanas + altas;
  return { ...c, sanas, altas, tot,
    nueva_pct: sanas ? 100 * c.nueva / sanas : null,
    cura_pct: altas ? 100 * c.curada / altas : null,
    cron_pct: tot ? 100 * c.cronica / tot : null };
}

// Qué métrica, cuál es su base (el denominador) y para qué lado es "mejor".
const RCSD_METRICAS = {
  nueva:   { pct: 'nueva_pct', base: 'sanas', mejor: -1, titulo: 'Infecciones nuevas', unidad: '% de vacas sanas en el control anterior que pasaron a alta' },
  cura:    { pct: 'cura_pct',  base: 'altas', mejor: +1, titulo: 'Curación',           unidad: '% de vacas altas en el control anterior que pasaron a sanas' },
  cronica: { pct: 'cron_pct',  base: 'tot',   mejor: -1, titulo: 'Crónicas',           unidad: '% de las vacas controladas que estaban altas en los dos controles' },
};

function pintarRcsDin(aD, aH, bD, bH, hayB) {
  const filas = saludRcsDin ? saludRcsDin.filas : null;
  const tablaIntra = document.getElementById('rcsd-tabla-intra'), tablaSeco = document.getElementById('rcsd-tabla-seco');
  if (!filas) { tablaIntra.innerHTML = ''; tablaSeco.innerHTML = ''; return; }
  const enRango = f => (f.fecha >= aD && f.fecha <= aH) || (hayB && f.fecha >= bD && f.fecha <= bH);
  const rodeos = [];
  for (const f of filas.filter(enRango).sort((x, y) => x.numero - y.numero)) if (!rodeos.includes(f.grupo)) rodeos.push(f.grupo);
  const colorDe = r => RCSH_COLORES[rodeos.indexOf(r) % RCSH_COLORES.length];
  if (!rodeos.length) {
    tablaIntra.innerHTML = '<div class="aviso">No hay pares de controles consecutivos en ese rango de fechas.</div>';
    tablaSeco.innerHTML = '';
    if (chartRcsDin) { chartRcsDin.destroy(); chartRcsDin = null; }
    return;
  }

  // Celda "12,3% (n)" con aviso si la base es chica, y celda de cambio en
  // PUNTOS, coloreada según el lado "mejor" de esa métrica. Solo se colorea
  // un cambio de al menos 1 punto Y 10% relativo: estas tasas son más ruidosas
  // que un promedio (se cuentan unas pocas decenas de vacas por rodeo).
  const celdaPct = (c, m) => c[RCSD_METRICAS[m].pct] == null ? '<td class="aviso">—</td>'
    : `<td>${fmt(Math.round(c[RCSD_METRICAS[m].pct] * 10) / 10)}% <span class="aviso">(${fmt(c[RCSD_METRICAS[m].base])})</span>${c[RCSD_METRICAS[m].base] < RCSH_MIN_MUESTRAS ? ' <span title="Pocas vacas: la tasa es poco confiable" style="cursor:help">⚠</span>' : ''}</td>`;
  const celdaDelta = (a, b, m) => {
    const k = RCSD_METRICAS[m];
    // Sin cambio si alguno de los dos lados tiene pocas vacas: con 2 vacas una
    // tasa de 0% o 100% contra una de 13% no es un "cambio", es ruido.
    if (a[k.pct] == null || b[k.pct] == null || a[k.base] < RCSH_MIN_MUESTRAS || b[k.base] < RCSH_MIN_MUESTRAS) return '<td class="aviso">—</td>';
    const d = a[k.pct] - b[k.pct], rel = b[k.pct] ? 100 * d / b[k.pct] : 0;
    const peor = d * k.mejor < 0, mejora = d * k.mejor > 0;
    const color = (Math.abs(d) >= 1 && Math.abs(rel) >= 10) ? (mejora ? 'color:var(--good);font-weight:600' : peor ? 'color:var(--critical);font-weight:600' : '') : '';
    return `<td style="${color}">${d < 0 ? '▼' : d > 0 ? '▲' : '='} ${d > 0 ? '+' : ''}${fmt(Math.round(d * 10) / 10)} pts</td>`;
  };
  const punto = c => c ? `<span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${c};margin-right:6px"></span>` : '';
  const armar = (tipo, metricas, titulos) => {
    const filaDe = (nombre, rodeo, color) => {
      const a = rcsdContar(filas, aD, aH, rodeo, tipo), b = hayB ? rcsdContar(filas, bD, bH, rodeo, tipo) : null;
      return `<tr><td style="white-space:nowrap">${punto(color)}<b>${escHtml(nombre)}</b></td>`
        + metricas.map(m => celdaPct(a, m) + (hayB ? celdaPct(b, m) + celdaDelta(a, b, m) : '')).join('') + '</tr>';
    };
    const span = hayB ? 3 : 1;
    return `<div class="tabla-scroll"><table><thead>
      <tr><th rowspan="${hayB ? 2 : 1}">Rodeo</th>${metricas.map((m, i) => `<th colspan="${span}" title="${escHtml(RCSD_METRICAS[m].unidad)}">${titulos[i]}</th>`).join('')}</tr>
      ${hayB ? `<tr>${metricas.map(() => '<th>Elegido</th><th>Comparado</th><th>Cambio</th>').join('')}</tr>` : ''}
      </thead><tbody>${filaDe('Todo el tambo', null, null)}${rodeos.map(r => filaDe(r, r, colorDe(r))).join('')}</tbody></table></div>`;
  };
  tablaIntra.innerHTML = armar('intra', ['nueva', 'cura', 'cronica'], ['Infecciones nuevas', 'Curación', 'Crónicas']);
  tablaSeco.innerHTML = armar('seco', ['cura', 'nueva'], ['Curación durante el seco', 'Infecciones nuevas al parir']);

  // --- Gráfico por control (dentro de la lactancia), una línea por rodeo.
  const m = document.getElementById('rcsd-metrica').value, k = RCSD_METRICAS[m];
  const fechas = [...new Set(filas.filter(f => f.tipo === 'intra' && enRango(f)).map(f => f.fecha))].sort();
  const enA = f => f >= aD && f <= aH;
  let omitidos = 0;
  const serie = (rodeo, color, nombre, grueso) => {
    const cs = fechas.map(f => rcsdContar(filas, f, f, rodeo, 'intra'));
    omitidos += cs.filter(c => rodeo != null && c[k.base] > 0 && c[k.base] < RCSH_MIN_PUNTO).length;
    return {
      label: nombre,
      data: cs.map(c => (c[k.pct] == null || (rodeo != null && c[k.base] < RCSH_MIN_PUNTO)) ? null : Math.round(c[k.pct] * 10) / 10),
      _n: cs.map(c => c[k.base]),
      borderColor: color, backgroundColor: color, borderWidth: grueso ? 3.5 : 2, pointRadius: grueso ? 5 : 4,
      pointBackgroundColor: fechas.map(f => enA(f) ? color : 'transparent'), pointBorderColor: color,
      tension: 0.2, spanGaps: true,
    };
  };
  const datasets = [serie(null, css('--text-primary') || '#e6edf3', 'Todo el tambo', true)]
    .concat(rodeos.filter(r => !rcshOcultos.has(r)).map(r => serie(r, colorDe(r), r, false)));
  const opts = baseOpts(true);
  opts.interaction = { mode: 'index', intersect: false };
  opts.plugins.tooltip = { callbacks: { label: c => c.parsed.y == null ? null
    : `${c.dataset.label}: ${c.parsed.y.toLocaleString('es-AR')}%  (sobre ${c.dataset._n[c.dataIndex]} vacas)` } };
  opts.scales.y.title = { display: true, text: `${k.titulo} (%)` };
  if (chartRcsDin) chartRcsDin.destroy();
  chartRcsDin = new Chart(document.getElementById('chart-rcs-din'), { type: 'line', data: { labels: fechas, datasets }, options: opts });
  document.getElementById('rcsd-leyenda').textContent = [
    hayB ? `● punto lleno: período elegido · ○ punto hueco: período comparado.` : '',
    omitidos ? `No se grafican ${omitidos} punto(s) de rodeos con menos de ${RCSH_MIN_PUNTO} vacas en la base de esa tasa.` : '',
  ].filter(Boolean).join(' ');
}

// --- RCS y producción de leche ---------------------------------------------
// ¿Cuánta leche cuesta el RCS alto? Se usa la producción del DÍA DEL CONTROL
// (MilkTest.Yield, kg/día; está en el 99,7% de los controles, contra el 67% de
// AnimalDaily.TotalYield válido). Dos miradas distintas, y conviene mirar las dos:
//  1) Entre vacas: cada vaca contra el promedio de vacas SANAS de su misma
//     lactancia y tramo de DEL. Sin esa comparación el RCS y la producción se
//     mezclan con la etapa de la lactancia (las frescas dan más RCS y más
//     leche a la vez). Es una asociación: puede haber vacas que ya venían
//     produciendo menos por otra razón.
//  2) Dentro de la misma vaca: cuánto cambia su producción de un control al
//     siguiente cuando pasa de sana a alta, contra las que siguen sanas, a
//     igual tramo de DEL. Es más confiable, pero con menos casos.
let chartRcsProd = null;

// kg medio de las vacas "sanas" (RCS hasta la banda `refMax`) de cada
// (rodeo, lactancia, tramo de DEL) del período, y el mismo promedio sin separar
// por rodeo. A cada vaca se la compara con las sanas DE SU PROPIO RODEO: los
// rodeos de este tambo se arman por nivel de producción (Rodeo 4 - Baja, o el
// Hospital), y contra el promedio de todo el tambo un rodeo de baja producción
// "perdía" 15 kg por vaca alta sin que el RCS tuviera nada que ver. Si en una
// celda no hay al menos RCSP_MIN_REF vacas sanas, se cae al promedio del tambo
// para esa lactancia y tramo de DEL.
const RCSP_MIN_REF = 10;
function rcspReferencia(filas, desde, hasta, refMax) {
  const porRodeo = {}, global = {};
  const sumar = (o, k, f) => { const a = (o[k] = o[k] || { n: 0, kg: 0 }); a.n += f.n_kg; a.kg += f.suma_kg; };
  for (const f of filas) {
    if (f.fecha < desde || f.fecha > hasta || f.bscc > refMax || !f.n_kg) continue;
    sumar(porRodeo, f.grupo + '|' + f.lact + '|' + f.banda, f);
    sumar(global, f.lact + '|' + f.banda, f);
  }
  return { porRodeo, global };
}
// kg esperados de una fila (vacas sanas comparables), o null si no hay con qué comparar.
function rcspEsperado(ref, f) {
  const r = ref.porRodeo[f.grupo + '|' + f.lact + '|' + f.banda];
  if (r && r.n >= RCSP_MIN_REF) return r.kg / r.n;
  const g = ref.global[f.lact + '|' + f.banda];
  return g && g.n >= RCSP_MIN_REF ? g.kg / g.n : null;
}

// Todo lo que se muestra del período, para el tambo entero (rodeo=null) o un rodeo.
function rcspAnalizar(filas, desde, hasta, refMax, ref, rodeo) {
  const porBanda = {};
  let nTot = 0, kgTot = 0, nAltas = 0, perdAltas = 0;
  const fechas = new Set();
  for (const f of filas) {
    if (f.fecha < desde || f.fecha > hasta || !f.n_kg) continue;
    if (rodeo != null && f.grupo !== rodeo) continue;
    fechas.add(f.fecha);
    const esperado = rcspEsperado(ref, f);
    if (esperado == null) continue;   // sin vacas sanas comparables: no se puede estimar
    const b = (porBanda[f.bscc] = porBanda[f.bscc] || { n: 0, kg: 0, esp: 0 });
    b.n += f.n_kg; b.kg += f.suma_kg; b.esp += f.n_kg * esperado;
    nTot += f.n_kg; kgTot += f.suma_kg;
    if (f.bscc >= 4) { nAltas += f.n_kg; perdAltas += f.n_kg * esperado - f.suma_kg; }
  }
  return { porBanda, nTot, kgTot, nAltas, perdAltas, controles: fechas.size };
}

// Efecto de pasar de sana a alta (y de curarse) comparado con los que no
// cambiaron de estado, a igual tramo de DEL, en kg/día por vaca.
function rcspEfectoDentro(dinFilas, desde, hasta, rodeo) {
  const ss = {}, nu = {}, cu = {}, cr = {};
  const suma = (o, b, f) => { const a = (o[b] = o[b] || { n: 0, d: 0 }); a.n += f.n_dkg; a.d += f.dkg; };
  for (const f of dinFilas) {
    if (f.tipo !== 'intra' || f.fecha < desde || f.fecha > hasta || !f.n_dkg) continue;
    if (rodeo != null && f.grupo !== rodeo) continue;
    suma(!f.prev_alta ? (!f.curr_alta ? ss : nu) : (!f.curr_alta ? cu : cr), f.banda, f);
  }
  // diferencia de medias por tramo de DEL, ponderada por los casos del grupo de interés
  const efecto = (caso, ref) => {
    let num = 0, den = 0;
    for (const [b, c] of Object.entries(caso)) {
      const r = ref[b];
      if (c.n && r && r.n) { num += c.n * (c.d / c.n - r.d / r.n); den += c.n; }
    }
    return den ? { kg: num / den, n: den } : null;
  };
  return { nueva: efecto(nu, ss), curada: efecto(cu, cr) };
}

function pintarRcsProd(aD, aH, bD, bH, hayB) {
  const cont = document.getElementById('rcsp-resumen');
  const filas = saludRcsHist.filas || [];
  if (!filas.some(f => f.n_kg)) {
    cont.innerHTML = '<div class="aviso">Los controles de este tambo no traen producción del día.</div>';
    for (const id of ['rcsp-tabla-banda', 'rcsp-tabla-rodeo', 'rcsp-tabla-infeccion']) document.getElementById(id).innerHTML = '';
    return;
  }
  const refMax = Number(document.getElementById('rcsp-ref').value);
  const bandas = saludRcsHist.bandas_scc || {};
  const fmt1 = n => (Math.round(n * 10) / 10).toLocaleString('es-AR');
  const signo = n => (n > 0 ? '+' : '') + fmt1(n);
  const refA = rcspReferencia(filas, aD, aH, refMax), refB = hayB ? rcspReferencia(filas, bD, bH, refMax) : null;
  const A = rcspAnalizar(filas, aD, aH, refMax, refA, null);
  const B = hayB ? rcspAnalizar(filas, bD, bH, refMax, refB, null) : null;
  if (!A.nTot) {
    cont.innerHTML = '<div class="aviso">No hay controles con producción en ese rango de fechas.</div>';
    for (const id of ['rcsp-tabla-banda', 'rcsp-tabla-rodeo', 'rcsp-tabla-infeccion']) document.getElementById(id).innerHTML = '';
    if (chartRcsProd) { chartRcsProd.destroy(); chartRcsProd = null; }
    return;
  }

  // --- Cifras principales (período elegido; entre paréntesis, el comparado)
  const perdPorVaca = x => x && x.nAltas ? x.perdAltas / x.nAltas : null;
  const perdDia = x => x && x.controles ? x.perdAltas / x.controles : null;
  const pctProd = x => x && x.kgTot ? 100 * x.perdAltas / x.kgTot : null;
  const antes = (b, txt) => (hayB && b != null) ? ` <span class="aviso">(comparado: ${txt(b)})</span>` : '';
  const dentro = rcspEfectoDentro((saludRcsDin && saludRcsDin.filas) || [], aD, aH, null);
  const dentroB = hayB ? rcspEfectoDentro((saludRcsDin && saludRcsDin.filas) || [], bD, bH, null) : null;
  const carta = (titulo, valor, sub) => `<div class="salud-res-card fijo"><span class="salud-res-titulo">${titulo}</span>
      <span class="salud-res-valor">${valor}</span><span class="salud-res-sub">${sub}</span></div>`;
  cont.className = 'salud-res-grid';
  const kgAltasReal = Object.entries(A.porBanda).filter(([b]) => b >= 4).reduce((s, [, v]) => s + v.kg, 0);
  const kgAltasEsp = Object.entries(A.porBanda).filter(([b]) => b >= 4).reduce((s, [, v]) => s + v.esp, 0);
  const pctAltas = kgAltasEsp ? 100 * (kgAltasReal - kgAltasEsp) / kgAltasEsp : null;
  cont.innerHTML =
    carta('Vacas con RCS > 300.000', fmt1(100 * A.nAltas / A.nTot) + '%',
          `${A.nAltas.toLocaleString('es-AR')} de ${A.nTot.toLocaleString('es-AR')} vacas controladas` + antes(B, x => fmt1(100 * x.nAltas / x.nTot) + '%')) +
    carta('Producen de menos', `${fmt1(perdPorVaca(A) ?? 0)} kg/día`,
          `por vaca, contra vacas sanas comparables (${pctAltas == null ? '—' : signo(pctAltas) + '%'})` + antes(B, x => fmt1(perdPorVaca(x) ?? 0) + ' kg/día')) +
    carta('Leche que se pierde en el tambo', `${Math.round(perdDia(A) ?? 0).toLocaleString('es-AR')} kg/día`,
          `${fmt1(pctProd(A) ?? 0)}% de la producción controlada, promedio por control` + antes(B, x => Math.round(perdDia(x) ?? 0).toLocaleString('es-AR') + ' kg/día')) +
    carta('Una infección nueva cuesta',
          dentro.nueva ? `${fmt1(-dentro.nueva.kg)} kg/día` : '—',
          dentro.nueva ? `por vaca, comparada con sí misma (sobre ${dentro.nueva.n.toLocaleString('es-AR')} casos)` + antes(dentroB && dentroB.nueva, x => fmt1(-x.kg) + ' kg/día')
                       : 'sin casos suficientes en el período');

  // --- Producción según el RCS de la vaca (gráfico + tabla)
  const claves = [1, 2, 3, 4, 5, 6];
  const difDe = (x, b) => { const v = x && x.porBanda[b]; return v && v.n ? v.kg / v.n - v.esp / v.n : null; };
  const colorBarra = css('--accent') || '#38bdf8';
  const datasets = [{ label: 'Período elegido', data: claves.map(b => { const d = difDe(A, b); return d == null ? null : Math.round(d * 10) / 10; }),
                      backgroundColor: colorBarra }];
  if (hayB) datasets.push({ label: 'Período comparado', data: claves.map(b => { const d = difDe(B, b); return d == null ? null : Math.round(d * 10) / 10; }),
                            backgroundColor: 'rgba(148,163,184,.55)' });
  const opts = baseOpts(hayB);
  opts.plugins.tooltip = { callbacks: { label: c => c.parsed.y == null ? null
    : `${c.dataset.label}: ${c.parsed.y > 0 ? '+' : ''}${c.parsed.y.toLocaleString('es-AR')} kg/día` } };
  opts.scales.y.title = { display: true, text: 'kg/día contra vacas sanas comparables' };
  opts.scales.y.beginAtZero = false;
  if (chartRcsProd) chartRcsProd.destroy();
  chartRcsProd = new Chart(document.getElementById('chart-rcs-prod'), {
    type: 'bar', data: { labels: claves.map(b => bandas[b] || b), datasets }, options: opts });

  const celdaBanda = (x, b) => {
    const v = x && x.porBanda[b];
    if (!v || !v.n) return '<td colspan="3" class="aviso">sin vacas</td>';
    const dif = (v.kg - v.esp) / v.n, pct = v.esp ? 100 * (v.kg - v.esp) / v.esp : 0;
    const aviso = v.n < RCSH_MIN_MUESTRAS ? ' <span title="Pocas vacas: poco confiable" style="cursor:help">⚠</span>' : '';
    const color = b <= refMax ? '' : (dif < 0 ? 'color:var(--critical);font-weight:600' : '');
    return `<td>${v.n.toLocaleString('es-AR')}${aviso}<br><span class="aviso">${fmt1(100 * v.n / x.nTot)}% de las vacas</span></td>
      <td>${fmt1(v.kg / v.n)} kg<br><span class="aviso">esperado ${fmt1(v.esp / v.n)} kg</span></td>
      <td style="${color}">${signo(dif)} kg<br><span class="aviso">${signo(pct)}%</span></td>`;
  };
  document.getElementById('rcsp-tabla-banda').innerHTML = `<div class="tabla-scroll"><table><thead>
      <tr><th rowspan="2">RCS de la vaca</th><th colspan="3">Período elegido</th>${hayB ? '<th colspan="3">Período comparado</th>' : ''}</tr>
      <tr><th>Vacas</th><th>Producción</th><th>Diferencia</th>${hayB ? '<th>Vacas</th><th>Producción</th><th>Diferencia</th>' : ''}</tr>
      </thead><tbody>${claves.map(b => `<tr><td style="white-space:nowrap"><b>${escHtml(bandas[b] || String(b))}</b>${b <= refMax ? ' <span class="aviso">(referencia)</span>' : ''}</td>${celdaBanda(A, b)}${hayB ? celdaBanda(B, b) : ''}</tr>`).join('')}
      </tbody></table></div>`;

  // --- Leche que se pierde, por rodeo
  const rodeos = [];
  for (const f of filas.filter(f => (f.fecha >= aD && f.fecha <= aH) || (hayB && f.fecha >= bD && f.fecha <= bH)).sort((x, y) => x.numero - y.numero)) {
    if (!rodeos.includes(f.grupo)) rodeos.push(f.grupo);
  }
  const celdaRodeo = x => {
    if (!x || !x.nTot) return '<td colspan="4" class="aviso">sin controles</td>';
    const aviso = x.nAltas < RCSH_MIN_MUESTRAS ? ' <span title="Pocas vacas altas: el promedio es poco confiable" style="cursor:help">⚠</span>' : '';
    return `<td>${fmt1(100 * x.nAltas / x.nTot)}%<br><span class="aviso">${x.nAltas.toLocaleString('es-AR')} de ${x.nTot.toLocaleString('es-AR')}</span></td>
      <td>${x.nAltas ? fmt1(x.perdAltas / x.nAltas) + ' kg' : '—'}${aviso}</td>
      <td><b>${Math.round(perdDia(x) ?? 0).toLocaleString('es-AR')} kg/día</b></td>
      <td>${fmt1(pctProd(x) ?? 0)}%</td>`;
  };
  // La pérdida "por control" de cada rodeo se divide por los controles del PERÍODO
  // (no por los que tuvo ese rodeo): así la suma de los rodeos da la del tambo.
  const deRodeo = (total, d, h, ref, r) => { const x = rcspAnalizar(filas, d, h, refMax, ref, r); x.controles = total.controles; return x; };
  const filaRodeo = (nombre, a, b) => `<tr><td style="white-space:nowrap"><b>${escHtml(nombre)}</b></td>${celdaRodeo(a)}${hayB ? celdaRodeo(b) : ''}</tr>`;
  document.getElementById('rcsp-tabla-rodeo').innerHTML = `<div class="tabla-scroll"><table><thead>
      <tr><th rowspan="2">Rodeo</th><th colspan="4">Período elegido</th>${hayB ? '<th colspan="4">Período comparado</th>' : ''}</tr>
      <tr>${(hayB ? [0, 1] : [0]).map(() => '<th>Vacas &gt; 300.000</th><th>Por vaca alta</th><th>Pérdida del rodeo</th><th>% de su producción</th>').join('')}</tr>
      </thead><tbody>${filaRodeo('Todo el tambo', A, B)}
      ${rodeos.map(r => filaRodeo(r, deRodeo(A, aD, aH, refA, r), hayB ? deRodeo(B, bD, bH, refB, r) : null)).join('')}
      </tbody></table></div>`;

  // --- Costo de una infección nueva, dentro de la misma vaca
  const dinFilas = (saludRcsDin && saludRcsDin.filas) || null;
  const tInf = document.getElementById('rcsp-tabla-infeccion');
  if (!dinFilas) { tInf.innerHTML = '<div class="aviso">Calculando…</div>'; return; }
  const celdaEf = e => !e ? '<td class="aviso">—</td>'
    : `<td>${signo(e.kg)} kg/día <span class="aviso">(${e.n.toLocaleString('es-AR')})</span>${e.n < RCSH_MIN_MUESTRAS ? ' <span title="Pocos casos: poco confiable" style="cursor:help">⚠</span>' : ''}</td>`;
  const filaEf = (nombre, rodeo) => {
    const a = rcspEfectoDentro(dinFilas, aD, aH, rodeo), b = hayB ? rcspEfectoDentro(dinFilas, bD, bH, rodeo) : null;
    return `<tr><td style="white-space:nowrap"><b>${escHtml(nombre)}</b></td>${celdaEf(a.nueva)}${hayB ? celdaEf(b.nueva) : ''}${celdaEf(a.curada)}${hayB ? celdaEf(b.curada) : ''}</tr>`;
  };
  tInf.innerHTML = `<div class="tabla-scroll"><table><thead>
      <tr><th rowspan="${hayB ? 2 : 1}">Rodeo</th><th colspan="${hayB ? 2 : 1}">Vaca que pasa de sana a alta</th><th colspan="${hayB ? 2 : 1}">Vaca que pasa de alta a sana</th></tr>
      ${hayB ? '<tr><th>Elegido</th><th>Comparado</th><th>Elegido</th><th>Comparado</th></tr>' : ''}
      </thead><tbody>${filaEf('Todo el tambo', null)}${rodeos.map(r => filaEf(r, r)).join('')}</tbody></table></div>`;
}

async function cargarSalud(limpiar = true) {
  clearTimeout(saludReintento);
  const tambo = tamboActual;
  if (limpiar) {
    // Cambio de tambo o "Actualizar": el RCS histórico del tambo anterior no sirve.
    saludRcsHist = null;
    saludRcsDin = null;
    rcshOcultos.clear();
    if (saludTabActual === 'rcs') cargarSaludRcsHist();
    window.caidas?.olvidar();
    window.mapaProblemas?.olvidar();
    window.mapaProblemas?.preparar();
    if (saludTabActual === 'prod') window.caidas?.preparar();
  }
  const estado = document.getElementById('salud-estado');
  if (limpiar) estado.textContent = 'Leyendo…';
  let atencionD = null, atencion2D = null, rcsGrupoD = null, bcsD = null,
      podalEstadoD = null, podalVacasD = null, condD = null, prodD = null;
  const SECCIONES = [
    { url: '/api/salud/atencion', destino: 'salud-atencion-cuerpo', pintar: d => {
      atencionD = d; pintarSaludAtencion(d);
    } },
    { url: '/api/salud/atencion_v2', destino: 'salud-atencion2-cuerpo', pintar: d => {
      atencion2D = d; pintarSaludAtencionV2(d);
    } },
    { url: '/api/salud/rcs_grupo', destino: 'salud-rcs-grupo-cuerpo', pintar: d => {
      rcsGrupoD = d; pintarSaludRcsGrupo(d);
    } },
    { url: '/api/salud/rcs_vacas', destino: 'salud-rcs-vacas-cuerpo', pintar: pintarSaludRcsVacas },
    { url: '/api/salud/bcs_vacas', destino: 'bcs-fuera-cuerpo', pintar: d => {
      bcsD = d; pintarSaludBcs(d);
    } },
    { url: '/api/salud/conductividad', destino: null, pintar: d => {
      condD = d; pintarSaludConductividad(d);
    } },
    { url: '/api/salud/produccion_rodeo', destino: 'salud-prod-cuerpo', pintar: d => {
      prodD = d; pintarSaludProduccion(d);
    } },
    { url: '/api/podal/estado', destino: 'podal-camaras', pintar: d => {
      podalEstadoD = d; pintarPodalCamaras(d);
    } },
    { url: '/api/podal/vacas', destino: 'podal-cuerpo', pintar: d => {
      podalVacasD = d.vacas || []; pintarPodal(d);
    } },
  ];
  if (limpiar) {
    pintarSaludResumen({}, SECCIONES.map(() => false));   // todas "calculando" hasta que lleguen
    for (const s of SECCIONES) {
      if (s.destino) document.getElementById(s.destino).innerHTML = '<div class="aviso">Cargando…</div>';
    }
  }
  const listos = await Promise.all(SECCIONES.map(s => seccionSalud(s.url, s.destino, s.pintar)));
  if (tambo !== tamboActual) return;             // se cambió de tambo: el resumen lo pinta la carga del nuevo
  pintarSaludResumen({ atencion: atencionD, atencion2: atencion2D, rcsGrupo: rcsGrupoD, bcs: bcsD,
                       cond: condD, prod: prodD, podalEstado: podalEstadoD, podalVacas: podalVacasD }, listos);
  const faltan = listos.filter(x => !x).length;
  estado.textContent = faltan
    ? `Leyendo la base: ${faltan === 1 ? 'falta 1 sección' : `faltan ${faltan} secciones`}. Se completa sola.`
    : '';
  if (faltan) saludReintento = setTimeout(() => cargarSalud(false), 8000);
}

document.getElementById('salud-refrescar').addEventListener('click', cargarSalud);
document.getElementById('salud-solo-cronicas').addEventListener('change', renderSaludRcsVacas);

let tareasData = [], tareaAbierta = null, tareasTimer = null;

// Primero lo que no puede esperar (leche que no se debe mandar, celos). Lo usa también la portada de Inicio.
const ORDEN_TAREAS = ['retiro_leche', 'celo_sin_inseminar', 'renguera', 'chequeo_prenez', 'para_secar', 'tratamiento_curso', 'para_inseminar'];
function ordenarTareas(lista) {
  const peso = t => { const i = ORDEN_TAREAS.indexOf(t.id); return i < 0 ? ORDEN_TAREAS.length : i; };
  return [...lista].sort((a, b) => peso(a) - peso(b));
}

// A la izquierda, qué hay para hacer; lo que está en cero va aparte, al final. A la derecha, la lista abierta.
function pintarTareas() {
  const lista = ordenarTareas(tareasData);
  const hay = t => t.calculando || t.problema || t.cantidad > 0;
  if (!lista.some(t => t.id === tareaAbierta)) tareaAbierta = (lista.find(t => t.cantidad > 0) || {}).id || null;
  const fila = t => {
    const numero = t.calculando ? '…' : t.problema ? '—' : escHtml(fmt(t.cantidad));    // si no se pudo leer, un 0 se leería como «todo bien»
    return `<button type="button" class="tarea-fila${hay(t) ? '' : ' cero'}" data-id="${escHtml(t.id)}" aria-pressed="${t.id === tareaAbierta}">
      <span class="t-num">${numero}</span><span>${escHtml(t.titulo)}${t.calculando ? '<small>Leyendo…</small>' : t.problema ? '<small>No se pudo leer</small>' : ''}</span></button>`;
  };
  const alDia = lista.filter(t => !hay(t));
  const grid = document.getElementById('tareas-grid');
  grid.innerHTML = lista.filter(hay).map(fila).join('') + (alDia.length ? `<h3>Al día</h3>${alDia.map(fila).join('')}` : '');
  grid.querySelectorAll('.tarea-fila').forEach(el => el.addEventListener('click', () => {
    abrirTarea(el.dataset.id);
    // En el celular la lista abierta queda debajo de todas las demás: se la trae a la vista.
    const detalle = document.getElementById('tareas-detalle');
    if (window.innerWidth <= 1000) detalle.scrollIntoView({ block: 'start' });
  }));
  pintarDetalleTarea();
}

function abrirTarea(id) {
  tareaAbierta = id;
  pintarTareas();
}

const TITULO_COLUMNA = { vaca: 'Vaca', lactancia: 'Lactancia', dias_en_leche: 'Días en leche', celo: 'Celo', horas_desde_el_celo: 'Horas desde el celo',
  fecha_chequeo: 'Chequeo previsto', dias_atraso: 'Días de atraso', ultimo_parto: 'Último parto', diagnostico: 'Diagnóstico',
  fin_tratamiento: 'Fin del tratamiento', fin_retiro: 'Fin del retiro', dias_restantes: 'Días que faltan' };
const tituloColumna = c => TITULO_COLUMNA[c] || String(c).replace(/_/g, ' ').replace(/^./, l => l.toUpperCase());

// «2026-12-24» → «jue 24/12/2026»; con hora, se la agrega. Lo que no es una fecha queda igual.
function valorTarea(v) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?/.exec(typeof v === 'string' ? v : '');
  if (!m) return v == null || v === '' ? '—' : fmt(v);
  const dia = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'][new Date(+m[1], m[2] - 1, +m[3]).getDay()];
  return `${dia} ${m[3]}/${m[2]}/${m[1]}${m[4] ? ' ' + m[4] : ''}`;
}

// Las vacas que dejaron de estar pendientes porque DelPro ya tiene la acción (hoy: renguera con un tratamiento de pata cargado).
function atendidasTareaHTML(t) {
  if (!t.atendidas || !t.atendidas.length) return '';
  return `<details style="margin-top:10px"><summary class="aviso">${t.atendidas.length} ya atendida${t.atendidas.length === 1 ? '' : 's'} (salieron de la lista)</summary>` +
    '<div class="tabla-scroll"><table><thead><tr><th>vaca</th><th>tratamiento en DelPro</th><th>fecha</th></tr></thead><tbody>' +
    t.atendidas.map(a => `<tr><td class="num">${enlaceRP(a.vaca) || escHtml(a.vaca)}</td><td>${escHtml(a.diagnostico)}</td><td>${escHtml(a.fecha)}</td></tr>`).join('') +
    '</tbody></table></div></details>';
}

function pintarDetalleTarea() {
  const cont = document.getElementById('tareas-detalle');
  const t = tareasData.find(x => x.id === tareaAbierta);
  if (!t || t.calculando) { cont.innerHTML = ''; return; }
  if (t.problema) {
    cont.innerHTML = `<h2>${escHtml(t.titulo)}</h2><div class="aviso">${escHtml(t.problema)}</div>`;
    return;
  }
  if (!t.rows.length) {
    // Con los dos límites en 0 no es que ninguna los pase: no hay con qué listar, y lo dice la descripción.
    const sinLimites = t.id === 'unidades' && t.limites && !t.limites.deslizamientos && !t.limites.bloqueos;
    const vacio = sinLimites ? t.descripcion : (t.id === 'mantenimiento' ? 'Sin contadores en alerta.'
      : t.id === 'unidades' ? (t.por_unidad ? 'Ninguna unidad' : 'Ningún puesto') + ' pasa los límites de falla.'
      : 'No hay vacas en esta lista.');
    cont.innerHTML = `<h2>${escHtml(t.titulo)}</h2><div class="aviso">${vacio}</div>` + atendidasTareaHTML(t);
    return;
  }
  if (t.id === 'mantenimiento') {
    cont.innerHTML = `<h2>${escHtml(t.titulo)}</h2><div class="aviso">${t.descripcion}</div>` +
      mantenimientoItemsHTML(t.columns, t.rows);
    return;
  }
  if (t.id === 'unidades') {
    const idx = Object.fromEntries(t.columns.map((c, i) => [c, i]));
    const limites = t.limites || {};                    // los de ⚙ Configuración › Ordeño en vivo; 0 = no se usa
    const pct = (v, limite) => v == null ? '—'
      : limite && v > limite ? `<span style="color:var(--critical);font-weight:700">⚠ ${v}%</span>` : `${v}%`;
    // En la espina se lista la unidad, con los dos puestos que atiende (`por_unidad`); en la rotativa, el puesto.
    const dePuestos = p => ` <span style="color:var(--muted);font-weight:400;font-size:.85em;white-space:nowrap">puesto${p.length === 1 ? ''
      : 's'} ${p.length === 1 ? p[0] : p.slice(0, -1).join(', ') + ' y ' + p[p.length - 1]}</span>`;
    const tabla = `<table><thead><tr><th>${t.por_unidad ? 'Unidad' : 'Puesto'}</th><th>Ordeños</th><th>Deslizamiento</th>
        <th>Bloqueo</th><th>Patadas</th><th>Recolocaciones</th><th>Ret. forzada</th><th>Prod. relativa</th></tr></thead>
      <tbody>` + t.rows.map(r => `<tr>
        <td class="num">${fmt(r[idx.posicion])}${t.por_unidad ? dePuestos(r[idx.puestos]) : ''}</td><td class="num">${fmt(r[idx.ordenos_dia])}</td>
        <td class="num">${pct(r[idx.deslizamiento_pct], limites.deslizamientos)}</td>
        <td class="num">${pct(r[idx.bloqueo_pct], limites.bloqueos)}</td>
        <td class="num">${fmt(r[idx.patadas])}</td><td class="num">${fmt(r[idx.recolocaciones])}</td>
        <td class="num">${fmt(r[idx.retiradas])}</td>
        <td class="num">${r[idx.prod_relativa_pct] == null ? '—' : r[idx.prod_relativa_pct] + '%'}</td>
      </tr>`).join('') + `</tbody></table>`;
    cont.innerHTML = `<h2>${escHtml(t.titulo)}</h2><div class="aviso">${t.descripcion}</div><div class="tabla-scroll">${tabla}</div>`;
    return;
  }
  const numCols = t.columns.map((c, i) => !esColumnaDeVaca(c) && t.rows.some(r => typeof r[i] === 'number'));
  const tabla = '<table><thead><tr>' + t.columns.map((c, i) => `<th class="${numCols[i] ? 'num' : ''}">${escHtml(tituloColumna(c))}</th>`).join('') + '</tr></thead><tbody>' +
    t.rows.map(r => '<tr>' + r.map((v, i) => `<td class="${numCols[i] ? 'num' : ''}">${(esColumnaDeVaca(t.columns[i]) && enlaceRP(v)) || escHtml(valorTarea(v))}</td>`).join('') + '</tr>').join('') +
    '</tbody></table>';
  cont.innerHTML = `<h2>${escHtml(t.titulo)}</h2><div class="aviso">${t.descripcion}</div><div class="tabla-scroll">${tabla}</div>` +
    `<div class="controls" style="margin-top:10px"><button class="secundario" id="btn-csv-tarea">Exportar CSV</button></div>` + atendidasTareaHTML(t);
  document.getElementById('btn-csv-tarea').addEventListener('click', () => exportarCSV(t.columns, t.rows, 'tarea_' + t.id + '.csv'));
}

