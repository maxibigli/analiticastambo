// --- ¿Por qué cambió la producción? (Consultas e IA) ----------------------------------
// Un día contra un rango de comparación. El análisis tarda: el servidor lo corre en segundo plano
// y acá se consulta cada 2 s hasta que termina. Ver diagnostico_baja.py.
let diagTimer = null, diagTocoBase = false;
function diagSumarDias(iso, n) {
  const [a, m, d] = iso.split('-').map(Number);
  return isoLocal(new Date(a, m - 1, d + n));
}
function diagBaseSugerida() {   // los 7 días anteriores al analizado, salvo que la persona ya eligió otros
  const dia = document.getElementById('diag-dia').value;
  if (!dia || diagTocoBase) return;
  document.getElementById('diag-desde').value = diagSumarDias(dia, -7);
  document.getElementById('diag-hasta').value = diagSumarDias(dia, -1);
}
function diagEstado(msg, esError) {
  const e = document.getElementById('diag-estado');
  e.textContent = msg || ''; e.style.color = esError ? 'var(--critical)' : '';
}
// [rótulo, estado]. El color es el del estado; sin estado, gris.
const DIAG_NIVEL = {
  normal:    ['Dentro de lo normal', 'bien'],
  atencion:  ['Total normal, pero cada vaca rindió menos', 'atencion'],
  claro:     ['Hay una causa probable', 'mal'],
  posible:   ['Hay una causa posible', 'atencion'],
  sin_causa: ['Bajó y no se encontró la causa', 'mal'],
};
const DIAG_CAUSA = { probable: ['Probable', 'mal'], posible: ['Posible', 'atencion'], sin_dato: ['Sin dato', ''], descartada: ['Descartada', 'bien'] };
// Los síntomas dicen DÓNDE se nota la baja, no su motivo: van sin color, para que no se lean como causas.
const DIAG_SINTOMA = { probable: ['Se nota mucho', ''], posible: ['Se nota', ''], sin_dato: ['Sin dato', ''], descartada: ['No se nota', ''] };

// Los textos del servidor, escapados y escritos como en el resto de la app. Los números ya vienen con punto de miles: no se tocan.
function diagTexto(s) {
  return escHtml(String(s ?? '').replace(/\d+\.\d{4,}/g, n => fmt(Number(n))).replace(/(\d) %/g, '$1%').replace(/ -> /g, ' a ').replace(/--/g, 'sin dato').replace(/es ~(?=\d)/g, 'es a las ')
    .replace(/(\d+) (unidad|boca)\((es|s)\)/g, (_, n, p, fin) => n + ' ' + p + (n === '1' ? '' : fin)));
}
let diagCharts = {};

function diagNum(n) { return typeof n === 'number' ? Math.round(n).toLocaleString('es-AR') : ''; }

// Barras de kg contra la base: rojo si bajó, verde si subió. `horizontal` para los rodeos (nombres largos).
function diagBarras(idCanvas, etiquetas, valores, horizontal) {
  if (diagCharts[idCanvas]) diagCharts[idCanvas].destroy();
  const rojo = css('--critical'), verde = css('--good'), eje = horizontal ? 'x' : 'y';
  const escalaKg = { grid: { color: css('--grid') }, border: { display: false },
                     ticks: { callback: v => Number(v).toLocaleString('es-AR') } };
  const escalaNom = { grid: { display: false }, border: { color: css('--baseline') } };
  diagCharts[idCanvas] = new Chart(document.getElementById(idCanvas), {
    type: 'bar',
    data: { labels: etiquetas, datasets: [{ data: valores, borderRadius: 3,
            backgroundColor: valores.map(v => v < 0 ? rojo : verde) }] },
    options: { indexAxis: horizontal ? 'y' : 'x', responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false },
                 tooltip: { callbacks: { label: c => ' ' + (c.parsed[eje] >= 0 ? '+' : '') + diagNum(c.parsed[eje]) + ' kg' } } },
      scales: horizontal ? { x: escalaKg, y: escalaNom } : { x: escalaNom, y: escalaKg } }
  });
}

// --- Línea de tiempo y barras verticales por rodeo y ordeño ---------------------------------------------------------
let diagUltimoD = null;
const diagVista = { serie: 'grupos', medida: 'kg' };
const diagColor = k => SERIES[[0, 6, 1, 7, 2, 3, 4, 5][k % 8]];      // el ámbar, el verde y el rojo al final: son los colores del estado
const diagFmt = (v, m) => v == null ? 'sin dato' : m === 'kv'
  ? Number(v).toLocaleString('es-AR', { maximumFractionDigits: 1 }) + ' kg por vaca' : diagNum(v) + ' kg';
const diagEje = (m, v) => m === 'kv' ? Number(v).toLocaleString('es-AR', { maximumFractionDigits: 1 }) : Number(v).toLocaleString('es-AR');
const diagSigno = x => (x >= 0 ? '+' : '') + (x * 100).toLocaleString('es-AR', { maximumFractionDigits: 1 }) + '%';

// Una serie {kg:[], vacas:[]} en la medida elegida; un día sin dato queda vacío (un hueco, no un cero).
function diagValores(s, medida) {
  return s.kg.map((kg, i) => kg == null ? null : medida === 'kv' ? (s.vacas[i] ? kg / s.vacas[i] : null) : kg);
}

// Sombrea los días de la base y resalta el analizado, por detrás de las líneas.
const diagFondo = { id: 'diagFondo', beforeDatasetsDraw(chart, _args, op) {
  if (!op || !op.dias || op.dias.length < 2) return;
  const { ctx, chartArea: a, scales: { x } } = chart;
  const w = x.getPixelForValue(1) - x.getPixelForValue(0);
  ctx.save();
  op.dias.forEach((f, i) => {
    const marca = f === op.dia ? ['--critical', 0.14] : op.base.includes(f) ? ['--accent', 0.07] : null;
    if (!marca) return;
    ctx.globalAlpha = marca[1]; ctx.fillStyle = css(marca[0]);
    ctx.fillRect(x.getPixelForValue(i) - w / 2, a.top, w, a.bottom - a.top);
  });
  ctx.restore();
} };

function diagLinea(d) {
  const tarjeta = document.getElementById('diag-linea-card'), id = 'diag-ch-linea';
  if (diagCharts[id]) { diagCharts[id].destroy(); delete diagCharts[id]; }
  const sr = d && d.serie;
  tarjeta.hidden = !sr;
  if (!sr) return;
  const m = diagVista.medida;
  const fuentes = diagVista.serie === 'total' ? [['Todo el tambo', sr.total]]
    : diagVista.serie === 'grupos' ? sr.grupos.map(g => [g.nombre, g])
    : sr.sesiones.map(s => [s.sesion + '.º ordeño', s]);
  const hoy = sr.dias.indexOf(sr.dia);
  const etiquetas = sr.dias.map(f => valorTarea(f).slice(0, 9));      // «sáb 07/11»
  const datasets = fuentes.map(([nombre, s], k) => {
    const color = diagColor(k);
    return { label: nombre, data: diagValores(s, m), borderColor: color, backgroundColor: color, borderWidth: 2,
             spanGaps: false, pointHoverRadius: 8,
             pointRadius: sr.dias.map((_f, i) => i === hoy ? 7 : 3),
             pointBorderWidth: sr.dias.map((_f, i) => i === hoy ? 2 : 1),
             pointBorderColor: sr.dias.map((_f, i) => i === hoy ? css('--text-primary') : color) };
  });
  if (diagVista.serie === 'total' && datasets.length) {          // el promedio de la base, para ver la distancia de un vistazo
    const v = datasets[0].data.filter((x, i) => x != null && sr.base.includes(sr.dias[i]));
    if (v.length) datasets.push({ label: 'Promedio de comparación', data: sr.dias.map(() => v.reduce((a, b) => a + b, 0) / v.length),
      borderColor: css('--muted'), borderWidth: 1.5, pointRadius: 0, pointHoverRadius: 0 });
  }
  diagCharts[id] = new Chart(document.getElementById(id), {
    type: 'line', data: { labels: etiquetas, datasets }, plugins: [diagFondo],
    options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
      plugins: { diagFondo: { dias: sr.dias, dia: sr.dia, base: sr.base },
                 legend: { display: datasets.length > 1, position: 'bottom', labels: { usePointStyle: true, boxWidth: 8 } },
                 tooltip: { callbacks: { label: c => ' ' + c.dataset.label + ': ' + diagFmt(c.parsed.y, m) } } },
      scales: { x: { grid: { display: false }, border: { color: css('--baseline') } },
                y: { grid: { color: css('--grid') }, border: { display: false },
                     ticks: { callback: v => diagEje(m, v) } } } }
  });
}

function diagBarrasV(d) {
  const id = 'diag-ch-barras';
  if (diagCharts[id]) { diagCharts[id].destroy(); delete diagCharts[id]; }
  const m = diagVista.medida;
  const val = (kg, vac) => m === 'kv' ? (vac ? kg / vac : null) : kg;
  const grupos = (d.grupos || []).filter(g => g.vacas_b >= 20)
    .sort((a, b) => (a.numero ?? 1e9) - (b.numero ?? 1e9) || String(a.grupo).localeCompare(String(b.grupo), 'es', { numeric: true }));
  const ords = d.ordenos || [];
  const filas = [
    ...grupos.map(g => ({ et: g.grupo, b: val(g.kg_b, g.vacas_b), d: val(g.kg_d, g.vacas_d) })),
    ...(grupos.length && ords.length ? [{ et: '', b: null, d: null }] : []),     // un hueco entre los rodeos y los ordeños
    ...ords.map(o => ({ et: [o.sesion + '.º ordeño', o.ini_d].filter(Boolean), b: val(o.kg_b, o.vacas_b), d: val(o.kg_d, o.vacas_d) })),
  ];
  const dif = f => (f.b && f.d != null) ? f.d / f.b - 1 : 0;
  const rojo = css('--critical'), verde = css('--good');
  diagCharts[id] = new Chart(document.getElementById(id), {
    type: 'bar',
    data: { labels: filas.map(f => f.et), datasets: [
      { label: 'Promedio de comparación', data: filas.map(f => f.b), backgroundColor: SERIES[1], borderRadius: 3 },
      { label: 'Día analizado', data: filas.map(f => f.d), borderRadius: 3,
        backgroundColor: filas.map(f => dif(f) <= -0.03 ? rojo : dif(f) >= 0.03 ? verde : SERIES[0]) } ] },
    options: { responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false },
                 tooltip: { callbacks: { label: c => ' ' + c.dataset.label + ': ' + diagFmt(c.parsed.y, m),
                                         footer: it => { const f = filas[it[0].dataIndex]; return f && f.b ? 'Cambio: ' + diagSigno(dif(f)) : ''; } } } },
      scales: { x: { grid: { display: false }, border: { color: css('--baseline') } },
                y: { grid: { color: css('--grid') }, border: { display: false }, ticks: { callback: v => diagEje(m, v) } } } }
  });
}

function diagGraficosTiempo() { if (diagUltimoD) { diagLinea(diagUltimoD); diagBarrasV(diagUltimoD); } }

(function () {                                          // los selectores de la línea de tiempo y de las barras
  document.querySelectorAll('#diag-card [data-medida]').forEach(b => b.addEventListener('click', () => {
    diagVista.medida = b.dataset.medida;
    document.querySelectorAll('#diag-card [data-medida]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.medida === diagVista.medida)));
    diagGraficosTiempo();
  }));
  document.querySelectorAll('#diag-card [data-serie]').forEach(b => b.addEventListener('click', () => {
    diagVista.serie = b.dataset.serie;
    document.querySelectorAll('#diag-card [data-serie]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.serie === diagVista.serie)));
    diagLinea(diagUltimoD);
  }));
})();

let diagPedido = null;      // las fechas con que se pidió lo que está en pantalla (los campos se pueden cambiar después)
function diagPeriodo() {
  const p = diagPedido;
  return !p ? '' : `<p class="rend-que">${escHtml(valorTarea(p.dia))}${p.desde && p.hasta ? `, contra el promedio del ${escHtml(valorTarea(p.desde))} al ${escHtml(valorTarea(p.hasta))}` : ''}.</p>`;
}

function diagPintar(j) {
  const v = j.veredicto, d = j.datos || {};
  const caja = document.getElementById('diag-veredicto');
  if (!v) {   // el día no tenía producción o faltaba la base: no hay veredicto, solo el texto
    caja.innerHTML = '<div class="diag-titular">No hay datos suficientes para comparar ese día.</div>' +
      '<p class="rend-que">El informe en texto, abajo, dice qué faltó.</p>';
    document.getElementById('diag-graficos').hidden = true;
    document.getElementById('diag-causas').innerHTML = '';
    document.getElementById('diag-sintomas').innerHTML = '';
    document.querySelector('.diag-informe-det').open = true;
    return;
  }
  document.getElementById('diag-graficos').hidden = false;
  const nv = DIAG_NIVEL[v.nivel] || DIAG_NIVEL.sin_causa;
  caja.innerHTML = `<span class="rp-e" data-nivel="${nv[1]}">${nv[0]}</span>` +
    `<div class="diag-titular">${diagTexto(v.titular)}</div>` + diagPeriodo() +
    '<ul class="diag-contexto">' + v.contexto.map(c => `<li>${diagTexto(c)}</li>`).join('') + '</ul>';

  // Cada medición es una tarjeta. Las causas llevan su puesto (1.º, 2.º...) y por qué ocupan ese lugar; los síntomas
  // (rinde, rodeo, ordeño) no compiten: son cómo se ve la baja. Las descartadas quedan plegadas (se abren al imprimir).
  const tarjeta = (c, rotulos) => {
    const t = rotulos[c.nivel] || rotulos.sin_dato;
    const señal = c.nivel === 'probable' || c.nivel === 'posible';
    return `<div class="diag-causa"><div>` +
      (c.puesto ? `<div class="diag-rank">${Number(c.puesto)}.º</div>` : '') +
      `<span class="rp-e" data-nivel="${t[1]}">${t[0]}</span></div><div>` +
      `<div class="diag-causa-t">${diagTexto(c.titulo)}</div>` +
      '<ul>' + c.evidencia.map(e => `<li>${diagTexto(e)}</li>`).join('') + '</ul>' +
      (señal && c.revisar ? `<div class="diag-revisar"><b>Qué mirar:</b> ${diagTexto(c.revisar)}</div>` : '') +
      (c.peso ? `<div class="diag-peso"><b>Por qué en este lugar:</b> ${diagTexto(c.peso)}</div>` : '') + '</div></div>';
  };
  const hay = c => c.nivel === 'probable' || c.nivel === 'posible';
  const sint = v.sintomas || [];
  document.getElementById('diag-sintomas').innerHTML =
    (sint.some(hay) ? sint.filter(hay).map(c => tarjeta(c, DIAG_SINTOMA)).join('')
                    : '<p class="rend-que">La diferencia no se concentra en un rodeo ni en un ordeño, ni se nota en los kg por vaca.</p>') +
    (sint.some(c => !hay(c)) ? `<details class="diag-descartadas"><summary>No se nota (${sint.filter(c => !hay(c)).length})</summary>` +
      sint.filter(c => !hay(c)).map(c => tarjeta(c, DIAG_SINTOMA)).join('') + '</details>' : '');
  const con = v.causas.filter(hay);
  const sin = v.causas.filter(c => c.nivel === 'sin_dato');
  const desc = v.causas.filter(c => c.nivel === 'descartada');
  document.getElementById('diag-causas').innerHTML =
    (con.length ? con.map(c => tarjeta(c, DIAG_CAUSA)).join('') : '<p class="rend-que">Nada de lo que se midió da una señal.</p>') +
    (sin.length ? sin.map(c => tarjeta(c, DIAG_CAUSA)).join('') : '') +
    (desc.length ? `<details class="diag-descartadas"><summary>Descartadas (${desc.length}): se midieron y están normales</summary>` +
      desc.map(c => tarjeta(c, DIAG_CAUSA)).join('') + '</details>' : '');

  // Gráficos
  const r = d.resumen;
  if (r) {
    diagBarras('diag-ch-cascada', ['Vacas', 'Kg por vaca', 'Total'],
               [r.efecto_vacas, r.efecto_rinde, r.kg_d - r.kg_b], false);
  }
  const grupos = (d.grupos || []).filter(g => g.vacas_b >= 20).sort((a, b) => a.delta_kg - b.delta_kg);
  diagBarras('diag-ch-grupos', grupos.map(g => g.grupo), grupos.map(g => g.delta_kg), true);
  const ords = d.ordenos || [];
  diagBarras('diag-ch-ordenos', ords.map(o => [o.sesion + '.º', o.ini_d].filter(Boolean)),
             ords.map(o => o.kg_d - o.kg_b), false);
  diagUltimoD = d;
  diagGraficosTiempo();
}

// Al imprimir se abren las causas descartadas y el informe de texto, para que el PDF no salga con partes plegadas.
(function () {
  const cerrados = [];
  // Tamaño en la hoja de cada gráfico, en px: los de ancho completo ocupan la hoja; los chicos, la mitad.
  const enHoja = c => c.canvas.closest('.diag-ancho') ? [680, 300] : [320, 210];
  const visibles = () => Object.values(diagCharts).filter(c => c.canvas && c.canvas.offsetParent);
  window.addEventListener('beforeprint', () => {
    document.querySelectorAll('.diag-descartadas, .diag-informe-det').forEach(el => { if (!el.open) { el.open = true; cerrados.push(el); } });
    // Si lo que se ve en Consultas es el diagnóstico (y no la respuesta de una consulta), se imprime solo el informe.
    const pagina = document.getElementById('page-consultas');
    const soloInforme = pagina && !pagina.hidden && !document.getElementById('diag-resultado').hidden
      && document.getElementById('resultado').hidden;
    document.body.classList.toggle('imprime-diag', !!soloInforme);
    visibles().forEach(c => { const [w, h] = enHoja(c); c.resize(w, h); });     // se redibujan al tamaño de la hoja
  });
  window.addEventListener('afterprint', () => {
    while (cerrados.length) cerrados.pop().open = false;
    document.body.classList.remove('imprime-diag');
    visibles().forEach(c => c.resize());                                         // y vuelven al de la pantalla
  });
})();

// Al cambiar de tambo el análisis deja de ser de lo que se mira: se tira, y el que estaba en curso ya no se consulta.
function olvidarDiagnostico() {
  clearTimeout(diagTimer);
  Object.values(diagCharts).forEach(g => g.destroy());
  diagCharts = {}; diagUltimoD = null; diagPedido = null;
  document.getElementById('diag-resultado').hidden = true;
  document.getElementById('diag-analizar').disabled = false;
  diagEstado('');
}

async function diagConsultar(id, tambo, turno) {
  clearTimeout(diagTimer);
  try {
    const j = await pedirJSON('/api/diagnostico_baja/' + encodeURIComponent(id) + '?tambo=' + encodeURIComponent(tambo));
    if (turno !== consultasTurno) return;
    if (j.estado === 'calculando') {
      diagEstado('Analizando, van ' + j.segundos + ' segundos.');
      diagTimer = setTimeout(() => diagConsultar(id, tambo, turno), 2000);
      return;
    }
    document.getElementById('diag-analizar').disabled = false;
    if (j.estado === 'error') { diagEstado(j.error || 'No se pudo completar el análisis.', true); return; }
    diagEstado('');
    document.getElementById('diag-informe').textContent = j.informe;
    document.getElementById('diag-resultado').hidden = false;
    diagPintar(j);
  } catch (e) {
    if (turno !== consultasTurno) return;
    document.getElementById('diag-analizar').disabled = false;
    diagEstado(e.message, true);
  }
}
document.getElementById('diag-analizar').addEventListener('click', async () => {
  const dia = document.getElementById('diag-dia').value;
  if (!dia) return diagEstado('Elegí el día a analizar.', true);
  const b = document.getElementById('diag-analizar');
  b.disabled = true;
  document.getElementById('diag-resultado').hidden = true;
  diagEstado('Iniciando el análisis…');
  const tambo = tamboActual, turno = consultasTurno;
  const desde = document.getElementById('diag-desde').value, hasta = document.getElementById('diag-hasta').value;
  try {
    const job = await pedirJSON('/api/diagnostico_baja?tambo=' + encodeURIComponent(tambo), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dia, base_desde: desde, base_hasta: hasta, tambo }) });
    if (turno !== consultasTurno) return;
    diagPedido = { dia, desde, hasta };
    diagConsultar(job.id, tambo, turno);
  } catch (e) { if (turno === consultasTurno) { b.disabled = false; diagEstado(e.message, true); } }
});
document.getElementById('diag-dia').addEventListener('change', diagBaseSugerida);
['diag-desde', 'diag-hasta'].forEach(id =>
  document.getElementById(id).addEventListener('change', () => { diagTocoBase = true; }));
document.getElementById('diag-copiar').addEventListener('click', async () => {
  const txt = document.getElementById('diag-informe').textContent;
  try { await navigator.clipboard.writeText(txt); diagEstado('Informe copiado.'); }
  catch (e) { diagEstado('No se pudo copiar: seleccioná el texto y copialo a mano.', true); }
});
(function diagInicial() {   // por defecto: el último día terminado contra los 7 días anteriores
  document.getElementById('diag-dia').value = diagSumarDias(hoyISO(), -1);
  diagBaseSugerida();
})();

let ordenoData = null, ordenoTimer = null, ordenoReintento = null;
let ordenoVista = 'rotativa';       // 'rotativa' (gráfica) | 'tabla'
const ORDENO_REFRESCO_MS = 25000;   // sesión completa
const VIVO_REFRESCO_MS = 8000;      // en vivo / rotativa: más ágil

function modoVivo() { return document.getElementById('ordeno-vivo').checked; }
function modoSim() { return document.getElementById('ordeno-sim').checked; }
let simReiniciar = false;   // al activar el toggle, la 1ª petición reinicia la simulación
function esGrafica() { return ordenoVista === 'rotativa'; }

function reprogramarRefrescoOrdeno() {
  clearInterval(ordenoTimer);
  const ms = (esGrafica() || modoVivo() || modoSim()) ? VIVO_REFRESCO_MS : ORDENO_REFRESCO_MS;
  refrescoSinSolape(cargarOrdeno, ms, id => { ordenoTimer = id; });
}

function rangoRotativa() {
  let d = parseInt(document.getElementById('rot-desde').value) || 1;
  let h = parseInt(document.getElementById('rot-hasta').value) || 80;
  d = Math.min(Math.max(d, 1), 80); h = Math.min(Math.max(h, 1), 80);
  if (d > h) [d, h] = [h, d];
  return [d, h];
}

// El total de incidencias del día en la rueda. Cuáles son las unidades que fallan lo dice «Unidades con fallas».
function pintarResumenIncidencias(porPuesto, idx, N) {
  const cont = document.getElementById('rotativa-resumen');
  if (!cont) return;
  let d = 0, pa = 0, b = 0, re = 0;
  const totales = [];
  for (let p = 1; p <= N; p++) {
    const f = porPuesto[p]; if (!f) continue;
    d += f[idx.desliz] || 0; pa += f[idx.patadas] || 0;
    b += f[idx.bloqueos] || 0; re += f[idx.recoloc] || 0;
    totales.push(incidenciasTotal(f, idx));
  }
  if (!totales.length) { cont.innerHTML = ''; return; }
  const mediana = totales.sort((x, y) => x - y)[Math.floor(totales.length / 2)];
  cont.innerHTML = `🔧 <b>Incidencias del día</b>: ${d} deslizamientos · ${re} recolocaciones · ` +
    `${b} bloqueos · ${pa} patadas. Mediana por puesto: ${mediana}`;
}

