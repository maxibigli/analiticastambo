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
let bjDatos = null, bjReintento = null, bjPedido = 0, bjChartMes = null, bjChartEdad = null, bjChartMotivo = null;

const bjMuerta = f => String(f.motivo || '').includes('(nacida muerta)');
// El motivo tal como está cargado en DelPro; sin motivo, se dice.
const bjMotivo = f => String(f.motivo || '').replace('(nacida muerta)', '').replace(/^(None|sin motivo cargado)\b/i, '').trim() || 'Sin motivo cargado';

function pintarGraficosTerneros(filas) {
  // Por mes de nacimiento: las nacidas muertas aparte de los que salieron vivos.
  const meses = {};
  filas.forEach(f => {
    const k = String(f.nacimiento).slice(0, 7);
    const m = meses[k] || (meses[k] = { muertas: 0, otras: 0 });
    if (bjMuerta(f)) m.muertas++; else m.otras++;
  });
  const claves = Object.keys(meses).sort();
  const barra = (label, data, color, ancho) => ({ label, data, backgroundColor: color, borderWidth: 0, maxBarThickness: ancho, borderRadius: 3 });
  const o1 = baseOpts(true);
  o1.interaction = { mode: 'index', intersect: false };
  o1.scales.x.stacked = true; o1.scales.y.stacked = true;
  o1.scales.y.ticks = { precision: 0 };
  o1.scales.y.title = { display: true, text: 'Terneros' };
  bjChartMes = dibujar('bj-ch-mes', bjChartMes, { type: 'bar', options: o1, data: { labels: claves.map(etiquetaMes), datasets: [
    barra('Nacidos muertos', claves.map(k => meses[k].muertas), SERIES[6], 34),
    barra('Salieron después de nacer', claves.map(k => meses[k].otras), SERIES[0], 34),
  ] } });

  // Los que nacieron vivos: los nacidos muertos salen con 0 días y taparían el resto.
  const TRAMOS = [['0 a 3', 0, 3], ['4 a 7', 4, 7], ['8 a 14', 8, 14], ['15 a 30', 15, 30], ['31 a 60', 31, 60], ['61 a 90', 61, 90]];
  const vivos = filas.filter(f => !bjMuerta(f));
  document.getElementById('bj-vivos').hidden = !vivos.length;
  if (!vivos.length) return;
  const o2 = baseOpts(false);
  o2.scales.y.ticks = { precision: 0 };
  o2.scales.x.title = { display: true, text: 'Días de vida' };
  bjChartEdad = dibujar('bj-ch-edad', bjChartEdad, { type: 'bar', options: o2, data: { labels: TRAMOS.map(t => t[0]), datasets: [
    barra('Terneros', TRAMOS.map(t => vivos.filter(f => f.edad_dias != null && f.edad_dias >= t[1] && f.edad_dias <= t[2]).length), SERIES[0], 40),
  ] } });

  const motivos = {};
  vivos.forEach(f => { const m = bjMotivo(f); motivos[m] = (motivos[m] || 0) + 1; });
  const orden = Object.keys(motivos).sort((a, b) => motivos[b] - motivos[a]);
  const o3 = baseOpts(false); o3.indexAxis = 'y'; o3.scales.x.ticks = { precision: 0 };
  bjChartMotivo = dibujar('bj-ch-motivo', bjChartMotivo, { type: 'bar', options: o3, data: { labels: orden, datasets: [
    barra('Terneros', orden.map(m => motivos[m]), SERIES[0], 22)] } });
}

function pintarBajasTerneros() {
  const d = bjDatos;
  if (!d) return;
  const r = d.resumen || {}, filas = d.filas || [];
  document.getElementById('bj-cuerpo').hidden = false;       // a la vista antes de dibujar
  // El servidor corta ANTES de `hasta`: el último día que cuenta es el anterior.
  document.getElementById('bj-info').textContent =
    `Nacidos del ${valorTarea(r.desde)} al ${valorTarea(menosDias(r.hasta, 1))}. Los de después todavía no cumplieron ${fmt(r.riesgo_dias)} días.`;

  const otras = r.bajas - r.nacidas_muertas;
  const cada = n => r.partos ? `${fmt(Math.round(1000 * n / r.partos) / 10)} cada 100 partos.` : 'Sin partos en el período.';
  document.getElementById('bj-cifras').innerHTML = [
    ['Partos', r.partos, 'en el período.'],
    ['Nacidos muertos', r.nacidas_muertas, cada(r.nacidas_muertas)],
    [`Otras salidas antes de los ${fmt(r.riesgo_dias)} días`, otras, `${cada(otras)} Pueden ser muertes, ventas o traslados.`],
  ].map(([t, n, texto]) => `<section><h3>${escHtml(t)}</h3><p><b>${fmt(n)}</b><span>${escHtml(texto)}</span></p></section>`).join('');

  document.getElementById('bj-detalle').hidden = !filas.length;
  document.getElementById('bj-aviso').textContent = filas.length ? '' : 'No hay bajas de terneros cargadas en este período.';
  if (!filas.length) return;
  pintarGraficosTerneros(filas);
  const fecha = (clave, titulo) => ({ clave, titulo, tipo: 'texto', buscar: f => f[clave] ? valorTarea(f[clave]) : '',
    fmt: v => `<span style="white-space:nowrap">${escHtml(valorTarea(v))}</span>` });
  tablaInteractiva('bj-tabla', [
    { clave: 'rp', titulo: 'Ternero', tipo: 'num' },
    fecha('nacimiento', 'Nació'), fecha('salida', 'Salió'),
    { clave: 'edad_dias', titulo: 'Días de vida', tipo: 'num' },
    { clave: 'que', titulo: 'Qué pasó', tipo: 'texto' },
    { clave: 'motivo', titulo: 'Motivo en DelPro', tipo: 'texto', fmt: v => escHtml(v) },
  ], filas.map(f => ({ ...f, que: bjMuerta(f) ? 'Nació muerto' : 'Salió después', motivo: bjMotivo(f) })), { orden: 'salida', asc: false });
}

async function cargarBajasTerneros() {
  clearTimeout(bjReintento);
  const este = ++bjPedido, info = document.getElementById('bj-info');
  bjDatos = null;                                             // lo de los filtros anteriores no queda al lado de los nuevos
  document.getElementById('bj-cuerpo').hidden = true;
  info.textContent = 'Calculando…';
  await cargarRebanos();
  if (este !== bjPedido) return;
  const sel = document.getElementById('bj-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(x => x.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(x =>
      `<option value="${escHtml(x.herd)}"${x.herd === def ? ' selected' : ''}>${escHtml(x.nombre)}</option>`).join('');
  }
  const meses = document.getElementById('bj-meses').value || 6;
  try {
    const d = await pedirJSON(`/api/reproduccion/bajas_terneros?meses=${meses}` +
      `&rebano=${encodeURIComponent(sel.value)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== bjPedido) return;
    bjDatos = d;
    pintarBajasTerneros();
  } catch (e) {
    if (este !== bjPedido) return;
    if (e.calentando) { info.textContent = e.message; bjReintento = setTimeout(cargarBajasTerneros, 4000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
  }
}
document.getElementById('bj-aplicar').addEventListener('click', cargarBajasTerneros);
['bj-rebano', 'bj-meses'].forEach(id =>
  document.getElementById(id).addEventListener('change', cargarBajasTerneros));
['ps-categoria', 'ps-rebano', 'ps-meses'].forEach(id =>
  document.getElementById(id).addEventListener('change', cargarPartosSecados));

