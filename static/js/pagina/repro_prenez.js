// --- Tasa de preñez (embudo reproductivo) ------------------------------------
let chartTasaPrenez = null, tpDatos = null, tpDim = 'ciclo', tpReintento = null;

function pintarTasaPrenez() {
  if (!tpDatos) return;
  const v = tpDatos[tpDim], filas = v.filas || [], t = v.totales || {};
  const etiqueta = f => tpDim === 'ciclo'
    ? `${f.n}` : etiquetaMes(f.desde.slice(0, 7));

  document.getElementById('tp-kpis').innerHTML = [
    ['Aptas (suma)', fmt(t.aptas)],
    ['Detección de celo', t.pct_celo == null ? '—' : fmt(t.pct_celo) + ' %'],
    ['Tasa de servicio', t.pct_insem == null ? '—' : fmt(t.pct_insem) + ' %'],
    ['Tasa de preñez', t.pct_prenadas == null ? '—' : fmt(t.pct_prenadas) + ' %'],
    ['Tasa de concepción', t.pct_concepcion == null ? '—' : fmt(t.pct_concepcion) + ' %'],
    ['Espera voluntaria', fmt(v.espera_voluntaria) + ' d'],
  ].map(([l, x]) => `<div class="tile"><div class="label">${l}</div><div class="value">${x}</div></div>`).join('');

  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: '%' };
  o.scales.y1 = {
    position: 'right', beginAtZero: true, grid: { drawOnChartArea: false },
    border: { display: false }, title: { display: true, text: 'conteos' },
  };
  chartTasaPrenez = dibujar('chart-tasa-prenez', chartTasaPrenez, {
    type: 'bar',
    data: { labels: filas.map(etiqueta), datasets: [
      { type: 'bar', label: '% Inseminación', data: filas.map(f => f.pct_insem),
        backgroundColor: SERIES[2], borderWidth: 0, maxBarThickness: 26, borderRadius: 3 },
      { type: 'bar', label: '% Preñadas', data: filas.map(f => f.pct_prenadas),
        backgroundColor: SERIES[1], borderWidth: 0, maxBarThickness: 26, borderRadius: 3 },
      { type: 'bar', label: '% Aborto', data: filas.map(f => f.pct_aborto),
        backgroundColor: SERIES[5], borderWidth: 0, maxBarThickness: 26, borderRadius: 3 },
      { type: 'line', label: 'Aptas', yAxisID: 'y1', data: filas.map(f => f.aptas),
        borderColor: SERIES[4], backgroundColor: SERIES[4], borderWidth: 2, pointRadius: 3, tension: .3 },
      { type: 'line', label: 'Con celo', yAxisID: 'y1', data: filas.map(f => f.con_celo),
        borderColor: SERIES[0], backgroundColor: SERIES[0], borderWidth: 2, pointRadius: 3, tension: .3 },
    ] },
    options: o,
  });

  tablaInteractiva('tp-tabla', [
    { clave: 'n', titulo: tpDim === 'ciclo' ? 'Ciclo N°' : 'Mes N°', tipo: 'num', fmt: x => String(x) },
    { clave: 'desde', titulo: 'Desde', tipo: 'texto' },
    { clave: 'hasta', titulo: 'Hasta', tipo: 'texto' },
    { clave: 'aptas', titulo: 'Aptas', tipo: 'num' },
    { clave: 'con_celo', titulo: 'Con celo', tipo: 'num' },
    { clave: 'pct_celo', titulo: '% Celo', tipo: 'num', fmt: x => fmt(x) + ' %' },
    { clave: 'inseminadas', titulo: 'Inseminadas', tipo: 'num' },
    { clave: 'pct_insem', titulo: '% Inseminación', tipo: 'num', fmt: x => fmt(x) + ' %' },
    { clave: 'prenadas', titulo: 'Preñadas', tipo: 'num' },
    { clave: 'pct_prenadas', titulo: '% Preñadas', tipo: 'num', fmt: x => fmt(x) + ' %' },
    { clave: 'abortos', titulo: 'Abortos', tipo: 'num' },
    { clave: 'pct_concepcion', titulo: '% Concepción', tipo: 'num', fmt: x => fmt(x) + ' %' },
    { clave: 'pct_aborto', titulo: '% Aborto', tipo: 'num', fmt: x => fmt(x) + ' %' },
  ], filas, { orden: 'n' });

  document.getElementById('tp-info').textContent =
    `${filas.length} ${tpDim === 'ciclo' ? 'ciclos de ' + v.ciclo_dias + ' días' : 'meses'} ` +
    `entre ${tpDatos.desde} y ${tpDatos.hasta} · ${v.tipo_label}. ` +
    `Espera voluntaria de ${v.espera_voluntaria} días, tomada de los parámetros de DelPro.`;
}

async function cargarTasaPrenez() {
  clearTimeout(tpReintento);
  const info = document.getElementById('tp-info'), vigente = mismoTambo();
  await cargarRebanos();
  if (!vigente()) return;
  const sel = document.getElementById('tp-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(x => x.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(x =>
      `<option value="${x.herd}"${x.herd === def ? ' selected' : ''}>${escHtml(x.nombre)}</option>`).join('');
  }
  const g = (id, def) => { const e = document.getElementById(id); if (!e.value) e.value = def; return e.value; };
  const hasta = g('tp-hasta', hoyISO());
  const desde = g('tp-desde', menosDias(hasta, 365));
  const tipo = document.getElementById('tp-tipo').value;
  info.textContent = 'Calculando el embudo…';
  try {
    const d = await pedirJSON(`/api/reproduccion/tasa_prenez?desde=${desde}&hasta=${hasta}` +
      `&tipo=${tipo}&rebano=${encodeURIComponent(sel.value)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (!vigente()) return;
    tpDatos = d;
    pintarTasaPrenez();
  } catch (e) {
    if (!vigente()) return;
    if (e.calentando) { info.textContent = e.message; tpReintento = setTimeout(cargarTasaPrenez, 5000); return; }
    info.textContent = 'Error: ' + e.message;
  }
  // El ITH va aparte: usa dos años para tener varios veranos, y no depende
  // del tipo de animal ni de la dimensión elegida arriba.
  cargarIth(sel.value);
}

// --- Estrés calórico contra reproducción -------------------------------------
let chartIth = null, ithReintento = null;

function pintarIth(d) {
  const m = d.meses || [], u = d.umbrales || {};
  const gris = 'rgba(140,140,140,.35)';

  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: 'servicios · % concepción' };
  o.scales.y1 = {
    position: 'right', beginAtZero: false, suggestedMin: 50, suggestedMax: 85,
    grid: { drawOnChartArea: false }, border: { display: false },
    title: { display: true, text: 'ITH' },
  };
  chartIth = dibujar('chart-ith', chartIth, {
    type: 'bar',
    data: {
      labels: m.map(x => etiquetaMes(x.mes)),
      datasets: [
        { type: 'bar', label: 'Servicios', data: m.map(x => x.servicios),
          // Los meses incompletos van en gris: sus servicios son reales pero
          // su resultado todavía no se conoce.
          backgroundColor: m.map(x => x.incompleto ? gris : SERIES[1]),
          borderWidth: 0, maxBarThickness: 26, borderRadius: 3 },
        { type: 'line', label: '% concepción', data: m.map(x => x.pct_concepcion),
          borderColor: SERIES[0], backgroundColor: SERIES[0],
          borderWidth: 2, pointRadius: 3, tension: .25, spanGaps: false },
        { type: 'line', label: 'ITH del mes', yAxisID: 'y1', data: m.map(x => x.ith),
          borderColor: SERIES[4], backgroundColor: SERIES[4],
          borderWidth: 2, pointRadius: 2, tension: .3 },
        { type: 'line', label: `Estrés (ITH ${u.moderado})`, yAxisID: 'y1',
          data: m.map(() => u.moderado), borderColor: SERIES[5],
          borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0 },
      ],
    },
    options: o,
  });

  const c = d.comparacion || {};
  const dif = (c.concepcion_fresco != null && c.concepcion_calor != null)
    ? (c.concepcion_fresco - c.concepcion_calor) : null;
  document.getElementById('ith-resumen').innerHTML = dif == null ? '' :
    `En los <b>${c.meses_calor} meses calurosos</b> (ITH ≥ ${u.moderado}) la concepción fue de ` +
    `<b>${fmt(c.concepcion_calor)}%</b> contra <b>${fmt(c.concepcion_fresco)}%</b> en los ` +
    `${c.meses_fresco} meses frescos: <b>${fmt(dif)} puntos menos</b>. Y se hicieron ` +
    `<b>${fmt(c.servicios_calor)} servicios promedio por mes contra ${fmt(c.servicios_fresco)}</b>. ` +
    `<span class="aviso">Excluye los meses sin servicio y los que todavía no tienen chequeo.</span>`;

  tablaInteractiva('ith-tabla', [
    { clave: 'mes', titulo: 'Mes', tipo: 'texto', fmt: v => etiquetaMes(v) },
    { clave: 'ith', titulo: 'ITH del mes', tipo: 'num' },
    { clave: 'ith_pico', titulo: 'ITH pico', tipo: 'num' },
    { clave: 'dias_estres', titulo: 'Días con estrés', tipo: 'num', fmt: v => String(v) },
    { clave: 'dias_severo', titulo: 'Días severos', tipo: 'num', fmt: v => String(v) },
    { clave: 'servicios', titulo: 'Servicios', tipo: 'num' },
    { clave: 'pct_concepcion', titulo: '% concepción', tipo: 'num',
      fmt: (v, f) => f.incompleto ? '<span class="aviso">sin chequear</span>'
                   : f.sin_servicio ? '<span class="aviso">sin servicio</span>'
                   : fmt(v) + ' %' },
  ], m, { orden: 'mes' });
}

async function cargarIth(herd) {
  clearTimeout(ithReintento);
  const res = document.getElementById('ith-resumen'), vigente = mismoTambo();
  res.textContent = 'Trayendo el clima…';
  const hasta = hoyISO();
  try {
    const d = await pedirJSON(`/api/reproduccion/ith?desde=${menosDias(hasta, 730)}` +
      `&hasta=${hasta}&rebano=${encodeURIComponent(herd)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (!vigente()) return;
    pintarIth(d);
  } catch (e) {
    if (!vigente()) return;
    if (e.calentando) { res.textContent = e.message; ithReintento = setTimeout(() => cargarIth(herd), 5000); return; }
    res.textContent = 'No se pudo traer el clima: ' + e.message;
  }
}
document.getElementById('tp-aplicar').addEventListener('click', cargarTasaPrenez);
['tp-tipo', 'tp-rebano'].forEach(id =>
  document.getElementById(id).addEventListener('change', cargarTasaPrenez));
document.getElementById('tp-dim').addEventListener('click', ev => {
  const btn = ev.target.closest('[data-dim]');
  if (!btn || btn.dataset.dim === tpDim) return;
  tpDim = btn.dataset.dim;
  document.querySelectorAll('#tp-dim [data-dim]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.dim === tpDim)));
  pintarTasaPrenez();   // las dos vistas vienen juntas: no vuelve a consultar
});

// --- Parámetros reproductivos ------------------------------------------------
let pmDatos = null;

// Lo que MilkMetric configura fuera de la base de DelPro. Va como referencia:
// no se lee de ningún lado, se muestra para que quede a la vista qué más
// influye en los números.
const MILKMETRIC = [
  ['Reproducción', 'Vacas – primera IA después de aborto normal', '30 días'],
  ['Reproducción', 'Vacas – primera IA después de aborto al inicio de lactancia', '0 días'],
  ['Reproducción', 'Novillas – primera IA después de aborto normal', '30 días'],
  ['Proyecciones', 'Modo de cálculo de descartes', 'Porcentaje histórico anual'],
  ['Proyecciones', 'Porcentaje manual anual', '24,00 %'],
  ['Meteorología', 'Latitud', '-36,001618'],
  ['Meteorología', 'Longitud', '-62,778799'],
];

let pmCambios = {}, pmTambo = '';

function pintarParametros() {
  tablaInteractiva('pm-tabla', [
    { clave: 'parametro', titulo: 'Parámetro', tipo: 'texto',
      fmt: (v, f) => f.modificado ? `<b>${v}</b>` : v },
    { clave: 'defecto', titulo: 'Por defecto', tipo: 'num', fmt: v => String(v) },
    { clave: 'delpro', titulo: 'En DelPro', tipo: 'num',
      fmt: (v, f) => f.modificado ? `<b>${v}</b>` : String(v) },
    // Editable: lo que usan los cálculos si está cargado.
    { clave: 'ajuste', titulo: 'En LactIA', tipo: 'num', fmtNulos: true,
      fmt: (v, f) => `<input type="number" class="pm-ajuste" data-clave="${f.clave}" ` +
        `min="${f.minimo}" max="${f.maximo}" placeholder="${f.delpro}" ` +
        `value="${v == null ? '' : v}" style="padding:4px 6px;width:78px;text-align:right">` },
    { clave: 'minimo', titulo: 'Mín.', tipo: 'num', fmt: v => String(v) },
    { clave: 'maximo', titulo: 'Máx.', tipo: 'num', fmt: v => String(v) },
    { clave: 'activo', titulo: 'Activo', tipo: 'bool' },
    { clave: 'usado_en', titulo: 'Usado en', tipo: 'texto',
      fmt: v => (v && v.length) ? `<span class="aviso">${v.join(' · ')}</span>` : '' },
  ], pmDatos, { claseFila: f => f.pisado ? 'pm-pisado' : (f.modificado ? 'pm-modificado' : '') });

  document.querySelectorAll('.pm-ajuste').forEach(inp =>
    inp.addEventListener('change', () => {
      pmCambios[inp.dataset.clave] = inp.value;
      document.getElementById('pm-info').textContent =
        `${Object.keys(pmCambios).length} parámetro(s) con cambios sin guardar.`;
    }));

  const g = pmDatos.find(p => p.clave === 'dias_gestacion');
  const s = pmDatos.find(p => p.clave === 'dias_secado');
  const pisados = pmDatos.filter(p => p.pisado).length;
  document.getElementById('pm-alerta').innerHTML =
    `Los cálculos de <b>${pmTambo}</b> están usando <b>${g ? g.vigente : '?'} días de gestación</b> ` +
    `y <b>${s ? s.vigente : '?'} días de período seco</b>` +
    (pisados ? ` · ${pisados} parámetro(s) pisado(s) desde LactIA.` : '.') +
    ` En <b>Análisis de Gestación</b> podés ver cuánto duran las gestaciones de verdad.`;
}

async function cargarParametros() {
  const info = document.getElementById('pm-info');
  info.textContent = 'Leyendo la configuración…';
  try {
    const d = await pedirJSON('/api/reproduccion/parametros?tambo=' + encodeURIComponent(tamboActual));
    pmDatos = d.parametros || [];
    pmTambo = d.tambo_nombre || tamboActual;
    pmCambios = {};
  } catch (e) {
    info.textContent = 'Error: ' + e.message;
    return;
  }
  pintarParametros();

  document.getElementById('pm-milkmetric').innerHTML = `<table class="lac-table">
    <thead><tr><th>Pestaña</th><th>Parámetro</th><th class="num">Valor</th></tr></thead>
    <tbody>${MILKMETRIC.map(([p, n, v]) =>
      `<tr><td>${p}</td><td>${n}</td><td class="num">${v}</td></tr>`).join('')}</tbody></table>`;

  const cambiados = pmDatos.filter(p => p.modificado).length;
  info.textContent = `${pmDatos.length} parámetros de ${pmTambo} · ` +
    `${cambiados} cambiados en DelPro respecto del valor de fábrica.`;
}

document.getElementById('pm-revertir').addEventListener('click', cargarParametros);
document.getElementById('pm-guardar').addEventListener('click', async () => {
  const info = document.getElementById('pm-info');
  if (!Object.keys(pmCambios).length) { info.textContent = 'No hay cambios para guardar.'; return; }
  info.textContent = 'Guardando…';
  try {
    const d = await pedirJSON('/api/reproduccion/parametros?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cambios: pmCambios }),
    });
    pmDatos = d.parametros || [];
    pmCambios = {};
    pintarParametros();
    info.textContent = 'Guardado. Los cálculos de las otras pestañas se van a rehacer con estos valores.';
    // Todo lo cacheado en el navegador quedó hecho con los valores viejos.
    perfDatos = psDatos = tpDatos = gsDatos = prenDatos = proyDatos = null;
    document.getElementById('repro-tabla').innerHTML = '';
  } catch (e) {
    info.textContent = 'Error al guardar: ' + e.message;
  }
});

