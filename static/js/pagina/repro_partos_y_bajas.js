// --- Partos y secados proyectados --------------------------------------------
let chartPsProy = null, psDatos = null, psReintento = null;

function pintarPartosSecados() {
  const d = psDatos;
  if (!d) return;
  const p = d.proyeccion || [], r = d.resumen || {};

  document.getElementById('ps-kpis').innerHTML = [
    ['Vacas en ordeñe hoy', fmt(r.vo_hoy)],
    ['Preñeces vigentes', fmt(r.vigentes)],
    ['Preñeces vencidas', fmt(r.vencidos)],
    ['Descarte estimado', fmt(r.descarte_mensual) + '/mes'],
    ['Bajas últimos 12 meses', fmt(r.bajas_12m)],
  ].map(([l, v]) => `<div class="tile"><div class="label">${l}</div><div class="value">${v}</div></div>`).join('');

  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: 'partos / secados' };
  o.scales.y1 = {
    position: 'right', beginAtZero: false, grid: { drawOnChartArea: false },
    border: { display: false }, title: { display: true, text: 'vacas en ordeñe' },
  };
  chartPsProy = dibujar('chart-ps-proyeccion', chartPsProy, {
    type: 'bar',
    data: { labels: p.map(x => etiquetaMes(x.mes)), datasets: [
      { type: 'bar', label: 'Partos de vacas', data: p.map(x => x.partos_vacas),
        backgroundColor: SERIES[0], borderWidth: 0, maxBarThickness: 30, borderRadius: 3, stack: 'p' },
      { type: 'bar', label: 'Partos de vaquillonas', data: p.map(x => x.partos_vaquillonas),
        backgroundColor: SERIES[1], borderWidth: 0, maxBarThickness: 30, borderRadius: 3, stack: 'p' },
      { type: 'bar', label: 'Secados', data: p.map(x => x.secados),
        backgroundColor: SERIES[3], borderWidth: 0, maxBarThickness: 30, borderRadius: 3, stack: 's' },
      { type: 'line', label: 'Vacas en ordeñe', yAxisID: 'y1', data: p.map(x => x.vo_total),
        borderColor: SERIES[2], backgroundColor: SERIES[2], borderWidth: 3, pointRadius: 4, tension: .2 },
    ] },
    options: o,
  });

  tablaInteractiva('ps-tabla-vo', [
    { clave: 'mes', titulo: 'Mes', tipo: 'texto', fmt: v => etiquetaMes(v) },
    { clave: 'partos_totales', titulo: 'Partos totales', tipo: 'num' },
    { clave: 'partos_vacas', titulo: 'Partos vacas', tipo: 'num' },
    { clave: 'partos_vaquillonas', titulo: 'Partos vaquillonas', tipo: 'num' },
    { clave: 'secados', titulo: 'Secados', tipo: 'num' },
    { clave: 'descarte', titulo: 'Descarte estimado', tipo: 'num' },
    { clave: 'vo_total', titulo: 'Vacas en ordeñe', tipo: 'num' },
  ], p, { orden: 'mes' });

  const fecha = v => v || '—';
  const comunes = [
    // El RP es un identificador, no una cantidad: sin separador de miles (tablaInteractiva además lo enlaza a su ficha).
    { clave: 'rp', titulo: 'Vaca', tipo: 'num' },
    { clave: 'lact', titulo: 'Lact.', tipo: 'num', fmt: v => String(v) },
    { clave: 'deo', titulo: 'DEO', tipo: 'num', fmt: v => String(v) },
  ];
  const marcas = [
    { clave: 'descartar', titulo: 'A descartar', tipo: 'bool' },
    { clave: 'vencido', titulo: 'Dato vencido', tipo: 'bool' },
  ];
  const clase = f => f.vencido ? 'ps-vencido' : '';

  tablaInteractiva('ps-tabla-secados', comunes.concat([
    { clave: 'fecha', titulo: 'Secado esperado', tipo: 'texto', fmt: fecha },
    { clave: 'dias', titulo: 'Días al secado', tipo: 'num' },
    { clave: 'parto_esperado', titulo: 'Parto esperado', tipo: 'texto', fmt: fecha },
    { clave: 'leche_7d', titulo: 'Leche 7d (kg)', tipo: 'num' },
  ], marcas), d.secados || [], { orden: 'dias', claseFila: clase });

  tablaInteractiva('ps-tabla-partos', comunes.concat([
    { clave: 'fecha', titulo: 'Parto esperado', tipo: 'texto', fmt: fecha },
    { clave: 'dias', titulo: 'Días al parto', tipo: 'num' },
  ], marcas), d.partos || [], { orden: 'dias', claseFila: clase });

  document.getElementById('ps-info').textContent =
    `${fmt(r.vigentes)} preñeces vigentes proyectadas sobre ${fmt(p.length)} meses. ` +
    `Descarte estimado en ${fmt(r.descarte_mensual)} por mes, sacado de las ${fmt(r.bajas_12m)} ` +
    `bajas reales de los últimos doce meses.`;
  document.getElementById('ps-aviso').innerHTML = r.vencidos
    ? `⚠ <b>${fmt(r.vencidos)} preñeces tienen datos vencidos</b> (inseminación anterior al último ` +
      `parto, o de hace más de 290 días: ese animal ya tendría que haber parido). Se listan en las ` +
      `tablas marcadas en ámbar, pero <b>no</b> entran en la proyección mensual. Son las que hay que ` +
      `ir a corregir en DelPro.` : '';
}

async function cargarPartosSecados() {
  clearTimeout(psReintento);
  const info = document.getElementById('ps-info'), vigente = mismoTambo();
  await cargarRebanos();
  if (!vigente()) return;
  const sel = document.getElementById('ps-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(x => x.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(x =>
      `<option value="${x.herd}"${x.herd === def ? ' selected' : ''}>${escHtml(x.nombre)}</option>`).join('');
  }
  const cat = document.getElementById('ps-categoria').value;
  const meses = document.getElementById('ps-meses').value || 9;
  info.textContent = 'Proyectando…';
  try {
    const d = await pedirJSON(`/api/reproduccion/partos_secados?categoria=${cat}` +
      `&rebano=${encodeURIComponent(sel.value)}&meses=${meses}` +
      `&tambo=${encodeURIComponent(tamboActual)}`);
    if (!vigente()) return;
    psDatos = d;
    pintarPartosSecados();
  } catch (e) {
    if (!vigente()) return;
    if (e.calentando) { info.textContent = e.message; psReintento = setTimeout(cargarPartosSecados, 4000); return; }
    info.textContent = 'Error: ' + e.message;
  }
}
document.getElementById('ps-aplicar').addEventListener('click', cargarPartosSecados);

// --- Bajas de terneros -------------------------------------------------------
let bjDatos = null, bjReintento = null, bjChartMes = null, bjChartEdad = null, bjChartMotivo = null;

function pintarGraficosTerneros(filas) {
  const esMuerta = f => String(f.motivo || '').includes('(nacida muerta)');
  // Por mes de nacimiento: nacidas muertas aparte del resto de las bajas tempranas.
  const meses = {};
  filas.forEach(f => {
    const k = String(f.nacimiento).slice(0, 7);
    const m = meses[k] || (meses[k] = { muertas: 0, otras: 0 });
    if (esMuerta(f)) m.muertas++; else m.otras++;
  });
  const claves = Object.keys(meses).sort();
  const o1 = baseOpts(true);
  o1.interaction = { mode: 'index', intersect: false };
  o1.scales.x.stacked = true; o1.scales.y.stacked = true;
  o1.scales.y.ticks = { precision: 0 };
  bjChartMes = dibujar('bj-ch-mes', bjChartMes, {
    type: 'bar',
    data: { labels: claves.map(etiquetaMes), datasets: [
      { label: 'Nacidas muertas', data: claves.map(k => meses[k].muertas), backgroundColor: SERIES[5],
        borderWidth: 0, maxBarThickness: 34, borderRadius: 3 },
      { label: 'Otras bajas tempranas', data: claves.map(k => meses[k].otras), backgroundColor: SERIES[0],
        borderWidth: 0, maxBarThickness: 34, borderRadius: 3 },
    ] },
    options: o1,
  });

  // Edad al salir de los terneros que nacieron vivos (las nacidas muertas salen con 0 días y taparían el resto).
  const TRAMOS = [['0-3 d', 0, 3], ['4-7 d', 4, 7], ['8-14 d', 8, 14], ['15-30 d', 15, 30], ['31-60 d', 31, 60], ['61-90 d', 61, 90]];
  const vivos = filas.filter(f => !esMuerta(f) && f.edad_dias != null);
  const o2 = baseOpts(false);
  o2.scales.y.ticks = { precision: 0 };
  bjChartEdad = dibujar('bj-ch-edad', bjChartEdad, {
    type: 'bar',
    data: { labels: TRAMOS.map(t => t[0]), datasets: [
      { label: 'Terneros', data: TRAMOS.map(t => vivos.filter(f => f.edad_dias >= t[1] && f.edad_dias <= t[2]).length),
        backgroundColor: SERIES[2], borderWidth: 0, maxBarThickness: 40, borderRadius: 3 },
    ] },
    options: o2,
  });

  // Motivo cargado.
  const motivos = {};
  filas.forEach(f => { const m = f.motivo || 'Sin motivo'; motivos[m] = (motivos[m] || 0) + 1; });
  const orden = Object.keys(motivos).sort((a, b) => motivos[b] - motivos[a]);
  const o3 = baseOpts(false); o3.indexAxis = 'y'; o3.scales.x.ticks = { precision: 0 };
  bjChartMotivo = dibujar('bj-ch-motivo', bjChartMotivo, {
    type: 'bar',
    data: { labels: orden, datasets: [{ label: 'Terneros', data: orden.map(m => motivos[m]),
      backgroundColor: SERIES[0], borderWidth: 0, maxBarThickness: 22, borderRadius: 3 }] },
    options: o3,
  });
}

function pintarBajasTerneros() {
  const d = bjDatos, r = d.resumen || {};
  document.getElementById('bj-info').innerHTML =
    `Terneros nacidos entre <b>${r.desde}</b> y <b>${r.hasta}</b> (se excluyen los últimos ` +
    `${r.riesgo_dias} días de nacimientos: todavía no cumplieron la ventana de riesgo).`;

  document.getElementById('bj-kpis').innerHTML = [
    ['Partos en el período', fmt(r.partos), ''],
    ['Bajas tempranas', fmt(r.bajas), `antes de los ${r.riesgo_dias} días de vida`],
    ['De ellas, nacidas muertas', fmt(r.nacidas_muertas), 'motivo «Death», sin número'],
    ['% sobre los partos', r.pct != null ? r.pct + '%' : '—',
      'cualquier motivo — puede incluir ventas o traslados'],
  ].map(([l, v, sub]) => `<div class="tile"><div class="label">${l}</div>` +
    `<div class="value">${v}</div><div class="label">${sub}</div></div>`).join('');

  pintarGraficosTerneros(d.filas || []);

  tablaInteractiva('bj-tabla', [
    { clave: 'rp', titulo: 'RP', tipo: 'num' },
    { clave: 'nacimiento', titulo: 'Nacimiento' },
    { clave: 'salida', titulo: 'Salida' },
    { clave: 'edad_dias', titulo: 'Edad (días)', tipo: 'num' },
    { clave: 'motivo', titulo: 'Motivo cargado' },
  ], d.filas || [], { orden: 'salida' });
}

async function cargarBajasTerneros() {
  const info = document.getElementById('bj-info'), vigente = mismoTambo();
  clearTimeout(bjReintento);
  await cargarRebanos();
  if (!vigente()) return;
  const sel = document.getElementById('bj-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(x => x.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(x =>
      `<option value="${x.herd}"${x.herd === def ? ' selected' : ''}>${escHtml(x.nombre)}</option>`).join('');
  }
  const meses = document.getElementById('bj-meses').value || 6;
  info.textContent = 'Calculando…';
  try {
    const d = await pedirJSON(`/api/reproduccion/bajas_terneros?meses=${meses}` +
      `&rebano=${encodeURIComponent(sel.value)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (!vigente()) return;
    bjDatos = d;
    pintarBajasTerneros();
  } catch (e) {
    if (!vigente()) return;
    if (e.calentando) { info.textContent = e.message; bjReintento = setTimeout(cargarBajasTerneros, 4000); return; }
    info.textContent = 'Error: ' + e.message;
  }
}
document.getElementById('bj-aplicar').addEventListener('click', cargarBajasTerneros);
['ps-categoria', 'ps-rebano', 'ps-meses'].forEach(id =>
  document.getElementById(id).addEventListener('change', cargarPartosSecados));

