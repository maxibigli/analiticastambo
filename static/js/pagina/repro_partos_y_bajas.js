// --- Partos y secados proyectados --------------------------------------------
let chartPsProy = null, psDatos = null, psReintento = null, psPedido = 0;

// Qué hacer con cada preñez, solo con lo que ya vino. `sinLeche` = la fecha de secado pasó y no dio leche en 7 días: lo más
// probable es que ya esté seca. Si ninguna tiene leche cargada (base atrasada) no se puede saber, y no se aparta a ninguna.
function psSeparar(d) {
  const secados = d.secados || [], partos = d.partos || [];
  const hayLeche = secados.some(f => f.leche_7d != null);
  const sinLeche = f => hayLeche && f.dias < 0 && f.leche_7d == null;
  const vigentes = secados.filter(f => !f.vencido);
  return {
    hayLeche, haySecados: !!vigentes.length,
    porSecar: vigentes.filter(f => !sinLeche(f)), secas: vigentes.filter(sinLeche),
    partos: partos.filter(f => !f.vencido), corregir: partos.filter(f => f.vencido),
  };
}

function pintarPartosSecados() {
  const d = psDatos;
  if (!d) return;
  const p = d.proyeccion || [], r = d.resumen || {}, g = psSeparar(d);
  const enTreinta = f => f.dias >= 0 && f.dias <= 30;
  // Una preñez se confirma unos dos meses después: del octavo mes en adelante faltan partos, y como el secado va unos dos
  // meses antes que el parto, del sexto en adelante faltan secados. Ahí la línea se corre: arriba va el quinto.
  // Las vacas en ordeñe son las de todo el rodeo: con una sola categoría de partos y secados la cuenta no cierra.
  const entero = (d.categoria || 'todas') === 'todas', ultimo = p[Math.min(4, p.length - 1)];
  document.getElementById('ps-cuerpo').hidden = false;       // a la vista antes de dibujar

  const atrasadas = g.hayLeche ? g.porSecar.filter(f => f.dias < 0).length : 0;
  const partos30 = g.partos.filter(enTreinta), pasados = g.partos.filter(f => f.dias < 0).length;
  const vaquillonas = partos30.filter(f => !Number(f.lact)).length;
  const cifra = (titulo, valor, texto) => `<section><h3>${escHtml(titulo)}</h3><p><b>${valor}</b><span>${texto}</span></p></section>`;
  document.getElementById('ps-cifras').innerHTML =
    cifra('En ordeñe hoy', fmt(r.vo_hoy), entero && ultimo ? `vacas. En ${escHtml(etiquetaMes(ultimo.mes))} serían ${fmt(ultimo.vo_total)}.` : 'vacas.') +
    cifra('A secar en 30 días', fmt(g.porSecar.filter(enTreinta).length),
      `vacas.${atrasadas ? atrasadas === 1 ? ' Otra pasó la fecha y sigue dando leche.' : ` Otras ${fmt(atrasadas)} pasaron la fecha y siguen dando leche.` : ''}`) +
    cifra('Partos en 30 días', fmt(partos30.length),
      `${fmt(vaquillonas)} de vaquillonas.${pasados ? pasados === 1 ? ' Otro pasó la fecha sin parto cargado.' : ` Otros ${fmt(pasados)} pasaron la fecha sin parto cargado.` : ''}`);

  const avisos = [];
  if (!entero) avisos.push('Con una sola categoría no se proyectan las vacas en ordeñe: para eso, elegí «Todas».');
  if (p.length > 5) avisos.push(`Desde ${etiquetaMes(p[5].mes)} faltan secados${p.length > 7 ? ` y desde ${etiquetaMes(p[7].mes)} también partos` : ''}: ` +
    'son de preñeces que todavía no se confirmaron. Ahí la cuenta de vacas en ordeñe no es confiable.');
  if (g.haySecados && !g.hayLeche) avisos.push('No hay leche cargada de los últimos 7 días: no se puede saber cuáles ya están secas.');
  document.getElementById('ps-aviso').innerHTML = avisos.map(a => escHtml(a)).join('<br>');

  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: 'Partos y secados' };
  if (entero) o.scales.y1 = {
    position: 'right', beginAtZero: false, grid: { drawOnChartArea: false },
    border: { display: false }, title: { display: true, text: 'Vacas en ordeñe' },
  };
  const barra = (label, clave, color, stack) => ({ type: 'bar', label, data: p.map(x => x[clave]), backgroundColor: color,
    borderWidth: 0, maxBarThickness: 30, borderRadius: 3, stack });
  const series = [barra('Partos de vacas', 'partos_vacas', SERIES[0], 'p'), barra('Partos de vaquillonas', 'partos_vaquillonas', SERIES[1], 'p'),
    barra('Secados', 'secados', SERIES[6], 's')];
  if (entero) series.unshift({ type: 'line', label: 'Vacas en ordeñe', yAxisID: 'y1', data: p.map(x => x.vo_total),
    borderColor: css('--text-secondary'), backgroundColor: css('--text-secondary'), borderWidth: 2, pointRadius: 3, tension: 0 });
  chartPsProy = dibujar('chart-ps-proyeccion', chartPsProy, { type: 'bar', data: { labels: p.map(x => etiquetaMes(x.mes)), datasets: series }, options: o });

  document.getElementById('ps-tabla-vo').innerHTML = `<table class="lac-table rcs-tabla">
    <thead><tr><th>Mes</th><th>Partos</th><th>Secados</th>${entero ? '<th>Bajas estimadas</th><th>Vacas en ordeñe</th>' : ''}</tr></thead>
    <tbody>${p.map(x => `<tr><td>${escHtml(etiquetaMes(x.mes))}</td><td>${fmt(x.partos_totales)}<small>${fmt(x.partos_vaquillonas)} de vaquillonas</small></td>
      <td>${fmt(x.secados)}</td>${entero ? `<td>${fmt(x.descarte)}</td><td>${fmt(x.vo_total)}</td>` : ''}</tr>`).join('')}</tbody></table>`;

  const dia = v => `<span style="white-space:nowrap">${escHtml(valorTarea(v))}</span>`;
  const fecha = (clave, titulo) => ({ clave, titulo, tipo: 'texto', fmt: dia, buscar: f => f[clave] ? valorTarea(f[clave]) : '' });
  const comunes = [
    { clave: 'rp', titulo: 'Vaca', tipo: 'num' },             // un identificador: sin separador de miles y con enlace a su ficha
    { clave: 'lact', titulo: 'Lactancia', tipo: 'num', fmt: v => escHtml(v) },
    { clave: 'deo', titulo: 'Días en ordeñe', tipo: 'num', fmt: v => escHtml(v) },
  ];
  const leche = { clave: 'leche_7d', titulo: 'kg por día, últimos 7', tipo: 'num' };
  const descartar = { clave: 'descartar', titulo: 'A descartar', tipo: 'bool', fmt: v => v ? 'Sí' : '' };
  // Lo plegado va con su cantidad, y si no hay nada ni aparece.
  const lista = (id, filas, columnas, vacio) => {
    const cont = document.getElementById(id), plegado = document.getElementById(id + '-det');
    if (plegado) { plegado.hidden = !filas.length; document.getElementById(id + '-n').textContent = fmt(filas.length); }
    if (filas.length) tablaInteractiva(id, columnas, filas, { orden: 'dias' }); else cont.innerHTML = `<p class="rend-que">${escHtml(vacio)}</p>`;
  };
  const deSecado = comunes.concat([fecha('fecha', 'Secado esperado'), { clave: 'dias', titulo: 'Días que faltan', tipo: 'num' },
    fecha('parto_esperado', 'Parto esperado')]);
  const deParto = comunes.concat([fecha('fecha', 'Parto esperado'), { clave: 'dias', titulo: 'Días que faltan', tipo: 'num' }, descartar]);
  lista('ps-tabla-secados', g.porSecar, deSecado.concat([leche, descartar]), 'No hay vacas para secar en esta categoría.');
  lista('ps-tabla-secas', g.secas, deSecado, '');
  lista('ps-tabla-partos', g.partos, deParto, 'No hay partos esperados en esta categoría.');
  lista('ps-tabla-corregir', g.corregir, deParto, '');

  document.getElementById('ps-info').textContent = `${fmt(r.vigentes)} preñeces en curso.` +
    (entero ? ` Las bajas se estiman en ${fmt(r.descarte_mensual)} por mes: hubo ${fmt(r.bajas_12m)} en los últimos doce meses.` : '');
}

async function cargarPartosSecados() {
  clearTimeout(psReintento);
  const este = ++psPedido, info = document.getElementById('ps-info');
  psDatos = null;                                             // lo de los filtros anteriores no queda al lado de los nuevos
  document.getElementById('ps-cuerpo').hidden = true;
  info.textContent = 'Proyectando…';
  await cargarRebanos();
  if (este !== psPedido) return;
  const sel = document.getElementById('ps-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(x => x.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(x =>
      `<option value="${escHtml(x.herd)}"${x.herd === def ? ' selected' : ''}>${escHtml(x.nombre)}</option>`).join('');
  }
  const cat = document.getElementById('ps-categoria').value;
  const meses = document.getElementById('ps-meses').value || 9;
  try {
    const d = await pedirJSON(`/api/reproduccion/partos_secados?categoria=${encodeURIComponent(cat)}` +
      `&rebano=${encodeURIComponent(sel.value)}&meses=${meses}` +
      `&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== psPedido) return;
    psDatos = d;
    pintarPartosSecados();
  } catch (e) {
    if (este !== psPedido) return;
    if (e.calentando) { info.textContent = e.message; psReintento = setTimeout(cargarPartosSecados, 4000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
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

