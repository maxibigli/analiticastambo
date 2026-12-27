// --- Análisis de gestación ---------------------------------------------------
let chartGsMes = null, chartGsDist = null, gsDatos = null, gsReintento = null;

function pintarGestacion() {
  const d = gsDatos;
  if (!d) return;
  const r = d.resumen || {};
  const labels = (d.meses || []).map(m => etiquetaMes(m));

  document.getElementById('gs-kpis').innerHTML = [
    ['Partos analizados', fmt(r.partos)],
    ['Gestación real promedio', r.dias_promedio == null ? '—' : fmt(r.dias_promedio) + ' d'],
    ['Parámetro configurado', fmt(r.dias_configurados) + ' d'],
    ['Desvío', r.desvio == null ? '—' : (r.desvio > 0 ? '+' : '') + fmt(r.desvio) + ' d'],
  ].map(([l, v]) => `<div class="tile"><div class="label">${l}</div><div class="value">${v}</div></div>`).join('');

  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: 'días de gestación' };
  o.scales.y.beginAtZero = false;
  o.scales.y1 = {
    position: 'right', beginAtZero: true, grid: { drawOnChartArea: false },
    border: { display: false }, title: { display: true, text: 'partos' },
  };
  const cfg = r.dias_configurados;
  chartGsMes = dibujar('chart-gs-mes', chartGsMes, {
    type: 'bar',
    data: { labels, datasets: [
      { type: 'bar', label: 'Días gest. L0', data: d.series['L0'].dias,
        backgroundColor: SERIES[1], borderWidth: 0, maxBarThickness: 26, borderRadius: 3 },
      { type: 'bar', label: 'Días gest. L1+', data: d.series['L1+'].dias,
        backgroundColor: SERIES[5], borderWidth: 0, maxBarThickness: 26, borderRadius: 3 },
      // Referencia: el parámetro que usan las proyecciones.
      { type: 'line', label: `Parámetro (${cfg} d)`, data: labels.map(() => cfg),
        borderColor: SERIES[2], borderDash: [6, 4], borderWidth: 2, pointRadius: 0 },
      { type: 'line', label: 'Partos L0', yAxisID: 'y1', data: d.series['L0'].partos,
        borderColor: SERIES[4], backgroundColor: SERIES[4], borderWidth: 2, pointRadius: 3, tension: .3 },
      { type: 'line', label: 'Partos L1+', yAxisID: 'y1', data: d.series['L1+'].partos,
        borderColor: SERIES[0], backgroundColor: SERIES[0], borderWidth: 2, pointRadius: 3, tension: .3 },
    ] },
    options: o,
  });

  const h = d.histograma || { dias: [] };
  const oH = baseOpts(true);
  oH.interaction = { mode: 'index', intersect: false };
  oH.scales.y.title = { display: true, text: 'partos' };
  oH.scales.x.title = { display: true, text: 'días de gestación' };
  oH.scales.x.stacked = true;
  oH.scales.y.stacked = true;
  chartGsDist = dibujar('chart-gs-dist', chartGsDist, {
    type: 'bar',
    data: { labels: h.dias, datasets: [
      { label: 'L0', data: h['L0'], backgroundColor: SERIES[1], borderWidth: 0 },
      { label: 'L1+', data: h['L1+'], backgroundColor: SERIES[5], borderWidth: 0 },
    ] },
    options: oH,
  });

  tablaInteractiva('gs-tabla', [
    { clave: 'mes', titulo: 'Mes', tipo: 'texto', fmt: v => etiquetaMes(v) },
    { clave: 'grupo', titulo: 'Grupo', tipo: 'texto' },
    { clave: 'partos', titulo: 'Partos', tipo: 'num' },
    { clave: 'dias', titulo: 'Días de gestación', tipo: 'num' },
    { clave: 'dias_min', titulo: 'Mínimo', tipo: 'num', fmt: v => String(v) },
    { clave: 'dias_max', titulo: 'Máximo', tipo: 'num', fmt: v => String(v) },
    { clave: 'desvio', titulo: 'Desvío vs parámetro', tipo: 'num',
      fmt: v => (v > 0 ? '+' : '') + fmt(v) + ' d' },
  ], d.tabla || [], { orden: 'mes' });

  document.getElementById('gs-info').textContent =
    `${fmt(r.partos)} partos entre ${d.desde} y ${d.hasta}.`;
  // Lo que de verdad importa: cuánto se corren las fechas proyectadas.
  const dv = r.desvio;
  document.getElementById('gs-alerta').innerHTML = (dv == null || Math.abs(dv) < 1.5) ? ''
    : `<span style="color:var(--warning)">⚠ Las gestaciones reales promedian ` +
      `<b>${fmt(r.dias_promedio)} días</b> contra los <b>${cfg}</b> configurados en DelPro. ` +
      `Eso corre <b>${fmt(Math.abs(dv))} días</b> ${dv < 0 ? 'hacia adelante' : 'hacia atrás'} ` +
      `todas las fechas de parto y de secado que proyectan Proyección de Rebaños y Partos y ` +
      `Secados. Se corrige cambiando el parámetro en DelPro.</span>`;
}

async function cargarGestacion() {
  clearTimeout(gsReintento);
  const info = document.getElementById('gs-info'), vigente = mismoTambo();
  await cargarRebanos();
  if (!vigente()) return;
  const sel = document.getElementById('gs-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(x => x.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(x =>
      `<option value="${x.herd}"${x.herd === def ? ' selected' : ''}>${escHtml(x.nombre)}</option>`).join('');
  }
  const g = (id, def) => { const e = document.getElementById(id); if (!e.value) e.value = def; return e.value; };
  const hasta = g('gs-hasta', hoyISO());
  const desde = g('gs-desde', menosDias(hasta, 365));
  info.textContent = 'Analizando…';
  try {
    const d = await pedirJSON(`/api/reproduccion/gestacion?desde=${desde}&hasta=${hasta}` +
      `&rebano=${encodeURIComponent(sel.value)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (!vigente()) return;
    gsDatos = d;
    pintarGestacion();
  } catch (e) {
    if (!vigente()) return;
    if (e.calentando) { info.textContent = e.message; gsReintento = setTimeout(cargarGestacion, 4000); return; }
    info.textContent = 'Error: ' + e.message;
  }
}
document.getElementById('gs-aplicar').addEventListener('click', cargarGestacion);
document.getElementById('gs-rebano').addEventListener('change', cargarGestacion);

// --- Performance -------------------------------------------------------------
let chartPerfCurva = null, chartPerfPers = null, chartPerfDist = null, chartPerfConc = null, chartPerfPartes = null;
let perfDatos = null, perfDim = 'lactancia', perfReintento = null, perfPedido = 0;

const PERF_LACT = [['l1', 'Primera lactancia', 0], ['l2', 'Segunda', 1], ['l3', 'Tercera y más', 6], ['todas', 'Todas', null]];
const PERF_CORTE = { lactancia: 'Lactancia', grupo: 'Rodeo de hoy', deo: 'Días en ordeñe' };
const perfPct = v => v == null ? '—' : fmt(v) + '%';
const perfKg = v => v == null ? '—' : fmt(v) + ' kg';
const perfTramo = t => String(t).replace(/^\+(\d+)$/, 'más de $1');      // «+305» → «más de 305»
const perfCifra = (titulo, valor, texto) => `<section><h3>${escHtml(titulo)}</h3><p><b>${valor}</b><span>${texto}</span></p></section>`;

function pintarPerfPeak(d) {
  const nombre = k => (PERF_LACT.find(x => x[0] === k) || [k, k])[1];
  const tabla = d.tabla || [], a = d.arranque || {};
  document.getElementById('perf-cifras').innerHTML = tabla.filter(t => t.clave !== 'todas').map(t =>
    perfCifra(nombre(t.clave), perfKg(t.kg_peak), t.kg_peak == null ? 'Sin vacas con el pico medido.'
      : `de pico promedio${t.dia_peak == null ? '' : `, a los ${fmt(Math.round(t.dia_peak))} días`}.${t.caida_mes_pct == null ? '' :
        ` Después pierde ${perfPct(t.caida_mes_pct)} por mes.`}`)).join('');

  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: 'kg por vaca y día' };
  o.scales.y.beginAtZero = false;
  o.scales.x.title = { display: true, text: 'Días en ordeñe' };
  const comp = d.comparacion, hayComp = !!comp && PERF_LACT.some(([k]) => (comp[k] || []).some(v => v != null));
  const color = ci => ci == null ? css('--text-secondary') : SERIES[ci];
  const ds = PERF_LACT.map(([k, lbl, ci]) => linea(lbl, d.curva[k], color(ci), { tension: 0, borderWidth: k === 'todas' ? 3 : 2 }));
  if (hayComp) PERF_LACT.forEach(([k, lbl, ci]) => ds.push(
    linea(lbl + ', año anterior', comp[k], color(ci), { tension: 0, borderDash: [5, 4], pointRadius: 0, borderWidth: 1.5 })));
  document.getElementById('perf-aviso').textContent = comp && !hayComp ? 'No hay producción cargada del año anterior para comparar.' : '';
  chartPerfCurva = dibujar('chart-perf-curva', chartPerfCurva, { type: 'line', data: { labels: d.tramos.map(perfTramo), datasets: ds }, options: o });

  document.getElementById('perf-tabla').innerHTML = `<table class="lac-table rcs-tabla">
    <thead><tr><th>Lactancia</th><th>Vacas</th><th>Arranque, día ${escHtml(a.desde)} a ${escHtml(a.hasta)}</th><th>Pico de cada vaca</th>
    <th>Arranque sobre pico</th><th>Pico de la curva</th><th>Pierde por mes</th></tr></thead>
    <tbody>${tabla.map(t => `<tr${t.clave === 'todas' ? ' class="total"' : ''}><td>${escHtml(nombre(t.clave))}</td><td>${fmt(t.vacas)}</td>
      <td>${perfKg(t.kg_arranque)}</td><td>${perfKg(t.kg_peak)}${t.dia_peak == null ? '' : `<small>día ${fmt(Math.round(t.dia_peak))}</small>`}</td>
      <td>${perfPct(t.rel_arranque_peak)}</td>
      <td>${perfKg(t.pico_kg)}${t.pico_tramo == null ? '' : `<small>día ${escHtml(perfTramo(t.pico_tramo))}</small>`}</td>
      <td>${perfPct(t.caida_mes_pct)}${t.caida_mes_kg == null ? '' : `<small>${perfKg(t.caida_mes_kg)}</small>`}</td></tr>`).join('')}
    </tbody></table>`;

  const oP = baseOpts(false);
  oP.scales.y.title = { display: true, text: '% que pierde por mes' };
  chartPerfPers = dibujar('chart-perf-persistencia', chartPerfPers, { type: 'bar', options: oP, data: {
    labels: tabla.map(t => nombre(t.clave)),
    datasets: [{ label: 'Pierde por mes', data: tabla.map(t => t.caida_mes_pct), backgroundColor: SERIES[0],
      borderWidth: 0, maxBarThickness: 60, borderRadius: 3 }] } });
}

function pintarPerfDist() {
  const d = perfDatos;
  const corte = d[perfDim] || { segmentos: [] };
  const segs = corte.segmentos, labels = segs.map(s => perfTramo(s.segmento));
  const conc = d.concentracion || [], ultimo = conc[conc.length - 1];
  document.getElementById('perf-aviso').textContent = '';
  document.getElementById('perf-cifras').innerHTML = perfCifra('Rodeo entero', perfKg(corte.kg_vaca_dia_rodeo), 'por vaca y por día.')
    + (conc.length > 1 ? perfCifra('El mejor décimo', perfPct(conc[0].pct_kg), `de la leche, con ${perfKg(conc[0].kg_prom)} por vaca y día.`)
      + perfCifra('El último décimo', perfPct(ultimo.pct_kg), `de la leche, con ${perfKg(ultimo.kg_prom)} por vaca y día.`) : '');

  const oK = baseOpts(true);
  oK.interaction = { mode: 'index', intersect: false };
  oK.scales.y.title = { display: true, text: 'kg por vaca y día' };
  chartPerfDist = dibujar('chart-perf-dist', chartPerfDist, { data: { labels, datasets: [
    { type: 'line', label: 'Rodeo entero', data: segs.map(() => corte.kg_vaca_dia_rodeo), borderColor: css('--text-secondary'),
      backgroundColor: css('--text-secondary'), borderDash: [5, 4], borderWidth: 2, pointRadius: 0, tension: 0 },
    { type: 'bar', label: 'Cada parte', data: segs.map(s => s.kg_vaca_dia), backgroundColor: SERIES[0],
      borderWidth: 0, maxBarThickness: 44, borderRadius: 3 },
  ] }, options: oK });

  const oD = baseOpts(true);
  oD.interaction = { mode: 'index', intersect: false };
  oD.scales.y.title = { display: true, text: '% del rodeo' };
  chartPerfPartes = dibujar('chart-perf-partes', chartPerfPartes, { type: 'bar', data: { labels, datasets: [
    { label: '% de las vacas', data: segs.map(s => s.pct_vacas), backgroundColor: SERIES[1], borderWidth: 0, maxBarThickness: 34, borderRadius: 3 },
    { label: '% de los kilos', data: segs.map(s => s.pct_kg), backgroundColor: SERIES[0], borderWidth: 0, maxBarThickness: 34, borderRadius: 3 },
  ] }, options: oD });

  // El índice es kg por vaca y día contra el rodeo entero. Va en palabras y sin semáforo: rendir menos al final de la
  // lactancia o en primera es lo esperable, no una falla.
  const contra = i => {
    if (i == null) return '—';
    const p = Math.round((i - 1) * 100);
    return p === 0 ? 'Igual' : `${Math.abs(p)}% ${p > 0 ? 'más' : 'menos'}`;
  };
  // Por lactancia y por días en ordeñe una misma vaca pasa por varias partes: la suma no es la cantidad de vacas.
  const unaSola = perfDim === 'grupo';
  document.getElementById('perf-dist-tabla').innerHTML = `<table class="lac-table rcs-tabla">
    <thead><tr><th>${PERF_CORTE[perfDim]}</th><th>kg por vaca y día</th>
    <th>Contra el rodeo entero</th><th>Vacas</th><th>Parte de los kilos</th></tr></thead>
    <tbody>${segs.map((s, i) => `<tr><td>${escHtml(labels[i])}</td><td>${perfKg(s.kg_vaca_dia)}</td><td>${contra(s.indice)}</td>
      <td>${fmt(s.vacas)}<small>${perfPct(s.pct_vacas)}</small></td><td>${perfPct(s.pct_kg)}</td></tr>`).join('')}
    <tr class="total"><td>Rodeo entero</td><td>${perfKg(corte.kg_vaca_dia_rodeo)}</td><td></td><td>${unaSola ? fmt(corte.vacas) : ''}</td><td>100%</td></tr>
    </tbody></table>${unaSola ? '' : '<p class="rend-que" style="margin-top:8px">Una vaca que cambió de parte en el período cuenta en cada una por la que pasó.</p>'}`;

  const oC = baseOpts(true);
  oC.interaction = { mode: 'index', intersect: false };
  oC.scales.y.title = { display: true, text: '% de la leche' };
  oC.scales.x.title = { display: true, text: 'Décimos del rodeo, de la que más da a la que menos' };
  oC.scales.y1 = {
    position: 'right', beginAtZero: true, max: 100, grid: { drawOnChartArea: false },
    border: { display: false }, title: { display: true, text: '% acumulado' },
  };
  chartPerfConc = dibujar('chart-perf-conc', chartPerfConc, { type: 'bar', options: oC, data: { labels: conc.map(x => x.decimo + '.º'), datasets: [
    { type: 'line', label: 'Acumulado', yAxisID: 'y1', data: conc.map(x => x.acumulado), borderColor: css('--text-secondary'),
      backgroundColor: css('--text-secondary'), borderWidth: 2, pointRadius: 3, tension: 0 },
    { type: 'bar', label: '% de la leche', data: conc.map(x => x.pct_kg), backgroundColor: SERIES[0], borderWidth: 0, maxBarThickness: 44, borderRadius: 3 },
  ] } });
}

function pintarPerformance() {
  if (!perfDatos) return;
  const d = perfDatos, esPeak = d.reporte === 'peak', info = document.getElementById('perf-info');
  const hay = esPeak ? d.curva.todas.some(v => v != null) : !!(d.lactancia?.segmentos || []).length;
  document.getElementById('perf-cuerpo').hidden = !hay;       // a la vista antes de dibujar
  if (!hay) { info.textContent = 'No hay producción cargada en este período.'; return; }
  document.getElementById('perf-peak').hidden = !esPeak;
  document.getElementById('perf-distribucion').hidden = esPeak;
  info.textContent = `Del ${valorTarea(d.desde)} al ${valorTarea(d.hasta)}.` +
    (d.comp_desde ? ` En punteado, del ${valorTarea(d.comp_desde)} al ${valorTarea(d.comp_hasta)}.` : '');
  if (esPeak) pintarPerfPeak(d); else pintarPerfDist();
}

async function cargarPerformance() {
  clearTimeout(perfReintento);
  const este = ++perfPedido;
  const info = document.getElementById('perf-info');
  const reporte = document.getElementById('perf-reporte').value;
  document.getElementById('perf-comp-caja').style.display = reporte === 'peak' ? '' : 'none';
  perfDatos = null;                                           // lo de los filtros anteriores no queda al lado de los nuevos
  document.getElementById('perf-cuerpo').hidden = true;
  info.textContent = 'Calculando…';
  await cargarRebanos();
  if (este !== perfPedido) return;
  const sel = document.getElementById('perf-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(r => r.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(r =>
      `<option value="${escHtml(r.herd)}"${r.herd === def ? ' selected' : ''}>${escHtml(r.nombre)}</option>`).join('');
  }
  const g = (id, def) => { const e = document.getElementById(id); if (!e.value) e.value = def; return e.value; };
  const hasta = g('perf-hasta', hoyISO());
  const desde = g('perf-desde', menosDias(hasta, 365));
  const extra = reporte === 'peak' && document.getElementById('perf-comparar').checked
    ? `&comp_desde=${menosDias(desde, 365)}&comp_hasta=${menosDias(hasta, 365)}` : '';
  try {
    const d = await pedirJSON(`/api/reproduccion/performance?reporte=${reporte}` +
      `&desde=${desde}&hasta=${hasta}&rebano=${encodeURIComponent(sel.value)}${extra}` +
      `&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== perfPedido) return;
    perfDatos = d;
    pintarPerformance();
  } catch (e) {
    if (este !== perfPedido) return;
    if (e.calentando) { info.textContent = e.message; perfReintento = setTimeout(cargarPerformance, 4000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
  }
}
document.getElementById('perf-aplicar').addEventListener('click', cargarPerformance);
document.getElementById('perf-reporte').addEventListener('change', cargarPerformance);
document.getElementById('perf-rebano').addEventListener('change', cargarPerformance);
document.getElementById('perf-comparar').addEventListener('change', cargarPerformance);
document.getElementById('perf-dim').addEventListener('click', ev => {
  const btn = ev.target.closest('[data-dim]');
  if (!btn || btn.dataset.dim === perfDim) return;
  perfDim = btn.dataset.dim;
  document.querySelectorAll('#perf-dim [data-dim]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.dim === perfDim)));
  pintarPerfDist();   // los tres cortes vienen juntos: no vuelve a consultar
});

document.getElementById('repro-tabs').addEventListener('click', ev => {
  const btn = ev.target.closest('[data-tab]');
  if (!btn) return;
  document.querySelectorAll('#repro-tabs [data-tab]').forEach(b =>
    b.setAttribute('aria-pressed', String(b === btn)));
  const tab = btn.dataset.tab;
  document.getElementById('repro-panel-resultados').hidden = tab !== 'resultados';
  document.getElementById('repro-card').hidden = ['resultados', 'preneces', 'performance', 'partos', 'terneros', 'tasa', 'proyeccion'].includes(tab);
  document.getElementById('repro-panel-preneces').hidden = tab !== 'preneces';
  document.getElementById('repro-panel-performance').hidden = tab !== 'performance';
  document.getElementById('repro-panel-partos').hidden = tab !== 'partos';
  document.getElementById('repro-panel-terneros').hidden = tab !== 'terneros';
  document.getElementById('repro-panel-tasa').hidden = tab !== 'tasa';
  document.getElementById('repro-panel-gestacion').hidden = tab !== 'gestacion';
  document.getElementById('repro-panel-inseminacion').hidden = tab !== 'inseminacion';
  document.getElementById('repro-panel-reporte').hidden = tab !== 'reporte';
  // "Proyección de Rebaños" (antes una página del menú) no es un panel dentro
  // de esta tarjeta sino una tarjeta hermana, y puede no existir: lleva su
  // propio permiso. Con `tab === 'proyeccion'` los siete paneles de arriba
  // quedan ocultos y se ve el encabezado con las pestañas más esta tarjeta.
  const cardProy = document.getElementById('proyeccion-card');
  if (cardProy) cardProy.hidden = tab !== 'proyeccion';
  // Consulta pesada: se ofrece con "▶ Calcular" la primera vez, igual que las
  // demás de esta barra. `proyDatos` evita volver a pisar lo ya cargado.
  if (tab === 'proyeccion' && !proyDatos)
    activarAPedido('proy-info', cargarProyeccion, 'la proyección', DEMORA);
  if (tab !== 'proyeccion') clearTimeout(proyReintento);
  if (tab === 'gestacion' && !gsDatos)
    activarAPedido('gs-info', cargarGestacion, 'el análisis de gestación', DEMORA);
  if (tab !== 'gestacion') clearTimeout(gsReintento);
  if (tab === 'inseminacion' && !window.inseminacion.tieneDatos())
    activarAPedido('ins-info', window.inseminacion.cargar, 'la eficacia de inseminación', DEMORA);
  if (tab !== 'inseminacion') window.inseminacion.parar();
  if (tab === 'reporte' && !window.reporteRepro.tieneDatos())
    activarAPedido('rr-info', window.reporteRepro.cargar, 'el reporte', 'Lee los eventos de las últimas semanas: puede tardar un rato.');
  if (tab !== 'reporte') window.reporteRepro.parar();
  if (tab === 'partos' && !psDatos)
    activarAPedido('ps-info', cargarPartosSecados, 'partos y secados', DEMORA);
  if (tab === 'terneros' && !bjDatos)
    activarAPedido('bj-info', cargarBajasTerneros, 'bajas de terneros', DEMORA);
  if (tab === 'tasa' && !tpDatos)
    activarAPedido('tp-info', cargarTasaPrenez, 'la tasa de preñez', DEMORA);
  if (tab !== 'partos') clearTimeout(psReintento);
  if (tab !== 'terneros') clearTimeout(bjReintento);
  if (tab !== 'tasa') clearTimeout(tpReintento);
  if (tab === 'preneces' && !prenDatos)
    activarAPedido('pren-info', cargarPreneces, 'los indicadores de preñez', DEMORA);
  if (tab === 'performance' && !perfDatos)
    activarAPedido('perf-info', cargarPerformance, 'la performance productiva', DEMORA);
  if (tab === 'resultados' && !document.getElementById('repro-tabla').innerHTML)
    activarAPedido('repro-info', cargarRepro, 'los indicadores reproductivos', DEMORA);
  if (tab !== 'preneces') clearTimeout(prenReintento);
  if (tab !== 'performance') clearTimeout(perfReintento);
});

async function cargarCanalesAlertas() {
  const cont = document.getElementById('alertas-canales');
  if (!cont) return;
  try {
    const d = await pedirJSON('/api/alertas/canales');
    cont.innerHTML = d.canales.map(c => `
      <label class="aviso" style="display:flex;align-items:center;gap:6px" title="${c.configurado ? '' : 'Sin configurar: faltan variables de entorno (ver INSTALL.md)'}">
        <input type="checkbox" data-canal="${c.id}" ${c.activo ? 'checked' : ''} ${c.configurado ? '' : 'disabled'}>
        ${c.nombre}${c.configurado ? '' : ' — sin configurar'}
      </label>`).join('');
    cont.querySelectorAll('input[data-canal]').forEach(chk => {
      chk.addEventListener('change', async () => {
        chk.disabled = true;
        try {
          await pedirJSON('/api/alertas/canales', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ canal: chk.dataset.canal, activo: chk.checked }),
          });
        } catch (e) {
          chk.checked = !chk.checked;
          document.getElementById('whatsapp-info').textContent = 'Error: ' + e.message;
        } finally {
          chk.disabled = false;
        }
      });
    });
  } catch (e) {
    cont.innerHTML = `<span class="aviso">Error cargando canales: ${e.message}</span>`;
  }
}

const DIAS_SEMANA_LABEL = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'];

function _textoHorarioAlertas(h) {
  const dias = h.dias.length === 7 ? 'todos los días'
    : h.dias.slice().sort((a, b) => a - b).map(d => DIAS_SEMANA_LABEL[d]).join(', ');
  const horas = h.horas.slice().sort().join(' y ');
  document.getElementById('alertas-horario-texto').textContent =
    `Revisa ${dias} a las ${horas}: temp. caudalímetro >5°C, U.F.C. >40, score de rutina <60%, ` +
    'incidencias de la rotativa.';
}

async function cargarHorarioAlertas() {
  const estado = document.getElementById('alertas-horario-estado');
  try {
    const h = await pedirJSON('/api/alertas/horario');
    document.querySelectorAll('#alertas-dias input[data-dia]').forEach(chk => {
      chk.checked = h.dias.includes(Number(chk.dataset.dia));
    });
    const inputsHora = document.querySelectorAll('#alertas-horas input[type="time"]');
    const horasOrdenadas = h.horas.slice().sort();
    inputsHora.forEach((inp, i) => { inp.value = horasOrdenadas[i] || ''; });
    _textoHorarioAlertas(h);
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

document.getElementById('alertas-horario-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('alertas-horario-estado');
  const btn = document.getElementById('alertas-horario-guardar');
  const dias = [...document.querySelectorAll('#alertas-dias input[data-dia]:checked')]
    .map(c => Number(c.dataset.dia));
  const horas = [...document.querySelectorAll('#alertas-horas input[type="time"]')]
    .map(i => i.value).filter(Boolean);
  btn.disabled = true; estado.textContent = 'Guardando…';
  try {
    await pedirJSON('/api/alertas/horario', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dias, horas }),
    });
    estado.innerHTML = '<b style="color:var(--good)">✔ Guardado.</b>';
    await cargarHorarioAlertas();
  } catch (e) {
    estado.innerHTML = `<b style="color:var(--critical)">✗ ${escHtml(e.message)}</b>`;
  } finally {
    btn.disabled = false;
  }
});

document.getElementById('whatsapp-probar').addEventListener('click', async () => {
  const info = document.getElementById('whatsapp-info');
  const btn = document.getElementById('whatsapp-probar');
  btn.disabled = true; info.textContent = 'Enviando mensaje de prueba…';
  try {
    await pedirJSON('/api/alertas/probar', { method: 'POST' });
    info.textContent = '✅ Mensaje enviado — revisá tu WhatsApp.';
  } catch (e) {
    info.textContent = '❌ ' + e.message;
  } finally {
    btn.disabled = false;
  }
});

document.getElementById('alertas-probar-ciclo').addEventListener('click', async () => {
  const info = document.getElementById('alertas-ciclo-info');
  const btn = document.getElementById('alertas-probar-ciclo');
  btn.disabled = true; info.textContent = 'Armando y mandando el mensaje del ciclo…';
  try {
    await pedirJSON('/api/alertas/probar_ciclo?tambo=' + encodeURIComponent(tamboActual), { method: 'POST' });
    info.textContent = '✅ Mensaje del ciclo enviado (Tablero + alertas puntuales + check-list).';
  } catch (e) {
    info.textContent = '❌ ' + e.message;
  } finally {
    btn.disabled = false;
  }
});

let chartComparar = null, compararCalculado = false, compararCargando = false, compararPedido = 0;

// El gráfico queda dibujado aunque se cambie de tambo, y la comparación espera su «Calcular»: se borra al volver a pedir.
function limpiarComparar() {
  compararPedido++;
  compararCargando = compararCalculado = false;
  chartComparar?.destroy();
  chartComparar = null;
  document.getElementById('comparar-recalcular').disabled = false;
}

// El rango sale de los selectores de ESTA tarjeta. Antes estaba fijo en "los últimos 7 días",
// así que al cambiar el período en "Entregas de leche (CICLA)" la comparación quedaba en el
// anterior y no había cómo recalcularla. Si todavía no se tocó nada, arranca con el rango de
// la tarjeta de CICLA (si ya se eligió uno) o con la última semana.
async function cargarComparar() {
  if (compararCargando) return;
  const info = document.getElementById('comparar-info');
  const iDesde = document.getElementById('comparar-desde'), iHasta = document.getElementById('comparar-hasta');
  const btn = document.getElementById('comparar-recalcular');
  let hasta = iHasta.value || document.getElementById('cicla-hasta').value || hoyISO();
  let desde = iDesde.value || document.getElementById('cicla-desde').value || menosDias(hasta, 6);
  if (desde > hasta) [desde, hasta] = [hasta, desde];
  iDesde.value = desde; iHasta.value = hasta;
  compararCalculado = true; compararCargando = true; btn.disabled = true;
  const pedido = ++compararPedido, tambo = tamboActual;
  const vigente = () => pedido === compararPedido && tambo === tamboActual;
  info.textContent = 'Consultando CICLA y La Serenísima…';
  try {
    const d = await pedirJSON(`/api/entregas/comparar?desde=${desde}&hasta=${hasta}&tambo=${encodeURIComponent(tambo)}`);
    if (!vigente()) return;
    const etiquetas = d.dias.map(p => p.fecha.slice(5));
    chartComparar = graficaUmbral('chart-comparar', chartComparar,
      d.dias.map(p => p.diferencia_pct), etiquetas, d.dias.map(p => p.alerta), [3, -3], 'Diferencia %');
    const conDatos = d.dias.filter(p => p.diferencia_pct != null);
    const alertas = conDatos.filter(p => p.alerta).length;
    const otros = d.lts_otros_destinos || 0;
    info.textContent = `${conDatos.length} día(s) comparables entre ${desde} y ${hasta} · ${alertas} con desvío >3%. ` +
      `Se comparan ${fmt(d.cargas_venta)} de ${fmt(d.cargas_totales)} cargas: ` +
      (otros ? `quedan afuera ${fmt(otros)} L que no se venden (guachera y otros destinos).`
             : 'todas las del rango salieron a La Serenísima.') +
      (d.cicla_incompleto ? ' ⚠ CICLA puede estar incompleto para este rango (ver tarjeta de arriba).' : '');
  } catch (e) {
    if (!vigente()) return;
    chartComparar?.destroy();
    chartComparar = null;
    info.textContent = 'Error: ' + e.message;
  } finally {
    if (pedido === compararPedido) { compararCargando = false; btn.disabled = false; }
  }
}
document.getElementById('comparar-recalcular').addEventListener('click', cargarComparar);
// "Aplicar" en la tarjeta de CICLA cambia el período de arriba: se lo pasamos a la comparación, y
// si esa ya se calculó alguna vez se recalcula sola (si no, sigue esperando su "Calcular" a pedido).
// Este oyente se registra DESPUÉS del de cargarCicla, así que las fechas ya están normalizadas.
document.getElementById('cicla-aplicar').addEventListener('click', () => {
  const d = document.getElementById('cicla-desde').value, h = document.getElementById('cicla-hasta').value;
  if (d) document.getElementById('comparar-desde').value = d;
  if (h) document.getElementById('comparar-hasta').value = h;
  if (compararCalculado) cargarComparar();
});

