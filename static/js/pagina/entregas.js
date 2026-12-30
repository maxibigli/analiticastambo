// ---------------------------------------------------------------------------
// Entrega de Leche. Acá: las cargas (caudalímetro CICLA o despachos de DelPro). La calidad según el comprador y el balance
// están en balance.js; caudalímetro contra comprador, en repro_gestacion_y_performance.js.
// ---------------------------------------------------------------------------
let chartCiclaDif = null, chartCiclaTemp = null, ciclaPedido = 0;

// AAAA-MM-DD en la hora del navegador, para toda fecha de calendario. `toISOString()` la da en UTC: en Argentina,
// de 21:00 a 23:59, es la del día siguiente.
function isoLocal(d) {
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
function hoyISO() { return isoLocal(new Date()); }
function menosDias(fechaISO, n) {
  const d = new Date(fechaISO + 'T00:00:00'); d.setDate(d.getDate() - n);
  return isoLocal(d);
}

// «1/12/2026 7:05:00» (así escriben CICLA y La Serenísima) → «2026-12-01 07:05».
function entISO(txt) {
  const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?/.exec(String(txt ?? '').trim());
  return m ? `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}${m[4] ? ` ${m[4].padStart(2, '0')}:${m[5]}` : ''}` : '';
}
const entFecha = txt => entISO(txt) ? valorTarea(entISO(txt)) : String(txt ?? '—');
const entCorta = txt => entISO(txt) ? etiquetaDia(entISO(txt).slice(0, 10)) : String(txt ?? '');
const entNum = (v, dec = 0) => v == null ? '—' : Number(v).toLocaleString('es-AR', { minimumFractionDigits: dec, maximumFractionDigits: dec });
const entCifras = lista => lista.filter(Boolean).map(([h, v, x]) =>
  `<section><h3>${escHtml(h)}</h3><p><b>${escHtml(v)}</b><span>${escHtml(x || '')}</span></p></section>`).join('');
// `texto`: cuántas columnas del principio son texto (la primera ya va a la izquierda).
const entTabla = (cab, filas, texto = 1) => {
  const cl = i => i && i < texto ? ' class="texto"' : '';
  return `<div class="rend-tabla rcs-lista"><table class="lac-table rcs-tabla"><thead><tr>${cab.map((x, i) => `<th${cl(i)}>${escHtml(x)}</th>`).join('')}</tr></thead><tbody>${
    filas.map(f => `<tr>${f.map((x, i) => `<td${cl(i)}>${escHtml(x)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
};

// Cada gráfico de «Entrega de Leche» tiene su selector Líneas/Barras/Puntos (`data-tipo-graf`, en la plantilla). Las series
// `fija` (los límites) quedan siempre en línea. Una barra arranca en cero: con el eje cortado exagera la diferencia.
const graficosElegibles = {};
const seriesElegidas = (series, tipo) => series.map(s => s.fija ? s : { ...serieTipo(s, tipo), ...(tipo === 'bar' ? { backgroundColor: s.pointBackgroundColor } : {}) });

function dibujarElegible(canvasId, chartRef, cfg) {
  const tipo = tipoGuardado(canvasId), series = cfg.data.datasets;
  cfg.type = tipo === 'bar' ? 'bar' : 'line';
  cfg.options.scales.y.beginAtZero = tipo === 'bar';
  cfg.options.scales.x.offset = tipo === 'bar';
  cfg.data.datasets = seriesElegidas(series, tipo);
  const chart = dibujar(canvasId, chartRef, cfg);
  graficosElegibles[canvasId] = { chart, series };
  return chart;
}

function cambiarTipoGrafico(canvasId, tipo) {
  guardarTipo(canvasId, tipo);
  const g = graficosElegibles[canvasId];
  if (!g?.chart.canvas) return;                 // todavía no se dibujó, o ya se borró
  g.chart.config.type = tipo === 'bar' ? 'bar' : 'line';
  g.chart.options.scales.y.beginAtZero = tipo === 'bar';
  g.chart.options.scales.x.offset = tipo === 'bar';
  g.chart.data.datasets = seriesElegidas(g.series, tipo);
  g.chart.update();
}

document.querySelectorAll('[data-tipo-graf]').forEach(cont => {
  const id = cont.dataset.tipoGraf, elegido = tipoGuardado(id);
  cont.innerHTML = Object.entries(TIPOS_GRAFICO).map(([t, rotulo]) =>
    `<button type="button" class="lac-segment__item" data-tipo="${t}" aria-pressed="${t === elegido}">${rotulo}</button>`).join('');
  cont.addEventListener('click', ev => {
    const b = ev.target.closest('[data-tipo]');
    if (!b || b.getAttribute('aria-pressed') === 'true') return;
    cont.querySelectorAll('[data-tipo]').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
    cambiarTipoGrafico(id, b.dataset.tipo);
  });
});

// Un valor por carga, entrega o día, con sus límites en línea cortada. En rojo, lo que se pasa. La línea une
// los datos que hay (los análisis vienen cada 3 o 4 días): el punto dice cuáles están medidos.
// `op`: `titulos` (fecha completa al tocar), `dec`, `unidad`.
function graficaUmbral(canvasId, chartRef, valores, etiquetas, alertas, umbrales, tituloY, op = {}) {
  const color = alertas.map(a => a ? css('--critical') : SERIES[0]);
  const datasets = [{ label: tituloY, data: valores, backgroundColor: color, pointBackgroundColor: color, pointBorderColor: color, borderColor: SERIES[0],
    borderWidth: 2, pointRadius: 3, tension: 0, spanGaps: true }];
  umbrales.forEach(u => datasets.push({ fija: true, label: '', data: valores.map(() => u), type: 'line', borderColor: css('--text-secondary'),
    borderDash: [5, 4], borderWidth: 1.3, pointRadius: 0, pointHitRadius: 0 }));
  const o = baseOpts(false);
  o.scales.y.title = { display: true, text: tituloY };
  o.scales.x.ticks = { autoSkip: true, maxRotation: 0, autoSkipPadding: 12 };
  o.plugins.tooltip = { filter: it => it.datasetIndex === 0, callbacks: {
    title: its => its.length ? (op.titulos || etiquetas)[its[0].dataIndex] : '',
    label: it => ` ${entNum(it.parsed.y, op.dec || 0)}${op.unidad || ''}` } };
  return dibujarElegible(canvasId, chartRef, { data: { labels: etiquetas, datasets }, options: o });
}

function limpiarCicla() {
  ciclaPedido++;
  document.getElementById('cicla-cuerpo').hidden = true;
  document.getElementById('cicla-info').textContent = '';
}

function pintarCicla(d) {
  const $ = id => document.getElementById(id);
  const esDelpro = d.origen !== 'cicla', r = d.resumen, cargas = d.cargas, uso = d.uso_interno || [];
  const cosa = n => esDelpro ? (n === 1 ? 'despacho' : 'despachos') : (n === 1 ? 'carga' : 'cargas');
  $('cicla-cuerpo').hidden = !cargas.length && !uso.length;

  // Primero lo que importa: la leche que se vendió caliente. La de la guachera se nombra aparte.
  const calientes = cargas.filter(c => c.alerta_temp).sort((a, b) => (b.es_venta - a.es_venta) || (b.temperatura - a.temperatura));
  const venta = calientes.filter(c => c.es_venta), otras = calientes.length - venta.length;
  const sinTemp = cargas.filter(c => c.temperatura == null).length, conTemp = cargas.length - sinTemp;
  $('cicla-aviso').textContent = !conTemp ? (cargas.length ? 'Ninguna carga trae la temperatura.' : '') : [
    venta.length ? `${venta.length} ${cosa(venta.length)} a la venta con más de 4 °C. La más caliente, el ${entFecha(venta[0].fecha)}, con ${entNum(venta[0].temperatura, 1)} °C.`
      : 'Ninguna carga a la venta pasó los 4 °C.',
    otras ? `Además, ${otras} a otros destinos.` : '', sinTemp ? `${sinTemp} sin temperatura.` : ''].filter(Boolean).join(' ');

  const litros = cargas.map(c => c.lts_cicla).filter(v => v != null);
  const prom = litros.length ? litros.reduce((a, b) => a + b, 0) / litros.length : null;
  // Calidad que informa la usina (DelPro y la planilla), con cuántos despachos la informaron.
  const cal = (k, titulo, dec, u) => {
    const q = (d.calidad || {})[k];
    return q && q.promedio != null ? [titulo, entNum(q.promedio, dec) + u, `Informada en ${q.n} de ${cargas.length} despachos.`] : null;
  };
  const otros = (r.lts_total || 0) - (r.lts_venta || 0);
  $('cicla-kpis').innerHTML = entCifras([
    [esDelpro ? 'Litros despachados' : 'Litros cargados', entNum(r.lts_total), `En ${cargas.length} ${cosa(cargas.length)}, ${entNum(prom)} de promedio.`],
    esDelpro ? null : ['Litros a La Serenísima', entNum(r.lts_venta), `Otros ${entNum(otros)} fueron a otros destinos.`],
    ['Temperatura promedio', r.temp_promedio == null ? '—' : `${entNum(r.temp_promedio, 1)} °C`, esDelpro ? '' : 'De todas las cargas, también las de guachera.'],
    cal('grasa', 'Grasa', 2, '%'), cal('proteina', 'Proteína', 2, '%'), cal('rcs', 'Células somáticas', 0, ''), cal('cbt', 'Bacterias (CBT)', 0, ''),
  ]);

  const poner = (id, titulo, html) => { $(id).hidden = !html; $(id).innerHTML = html ? `<h3>${escHtml(titulo)}</h3>${html}` : ''; };
  poner('cicla-hallazgos', 'Las que pasaron los 4 °C', calientes.length ? entTabla(['Fecha', esDelpro ? 'Remito' : 'Carga', 'Destino', 'Temperatura', 'Litros'],
    calientes.map(c => [entFecha(c.fecha), c.remito || c.carga || '—', c.destino_label || '—', `${entNum(c.temperatura, 1)} °C`, entNum(c.lts_cicla)]), 3) : '');

  // No todo lo que mide el caudalímetro se vende. En DelPro es por usina y no hay códigos que clasificar.
  const dest = r.destinos || [], sin = r.destinos_sin_clasificar || [];
  poner('cicla-destinos', esDelpro ? 'Por usina' : 'A dónde fue', dest.length ? entTabla(
    [esDelpro ? 'Usina' : 'Destino', ...(esDelpro ? [] : ['Códigos']), esDelpro ? 'Despachos' : 'Cargas', 'Litros', 'Del total'],
    dest.map(x => [x.label, ...(esDelpro ? [] : [x.codigos.join(', ')]), entNum(x.cargas), entNum(x.lts_cicla), x.pct == null ? '—' : `${entNum(x.pct, 1)}%`]), esDelpro ? 1 : 2)
    + (sin.length ? `<p class="rend-que">Códigos sin clasificar: ${escHtml(sin.join(', '))}. No cuentan como venta hasta asignarles un destino.</p>` : '') : '');

  // DelPro y la planilla: lo que el caudalímetro no trae (tanque, camión, calidad) y la leche que se quedó en el tambo.
  poner('cicla-tabla', 'Despachos', esDelpro && cargas.length ? entTabla(
    ['Fecha', 'Remito', 'Tanque', 'Camión', 'Usina', 'Litros', 'Temperatura', 'Grasa', 'Proteína', 'Células', 'Bacterias'],
    cargas.map(c => [entFecha(c.fecha), c.remito || '—', c.tanque || '—', c.camion || '—', c.destino_label || '—', entNum(c.lts_cicla),
      c.temperatura == null ? '—' : `${entNum(c.temperatura, 1)} °C`, c.calidad.grasa == null ? '—' : `${entNum(c.calidad.grasa, 2)}%`,
      c.calidad.proteina == null ? '—' : `${entNum(c.calidad.proteina, 2)}%`, entNum(c.calidad.rcs), entNum(c.calidad.cbt)]), 5) : '');
  poner('cicla-uso-interno', 'Leche para uso interno', esDelpro && uso.length
    ? `<p class="rend-que">${entNum(uso.reduce((a, u) => a + (u.litros || 0), 0))} litros que no se vendieron.</p>`
      + entTabla(['Fecha', 'Uso', 'Litros'], uso.map(u => [entFecha(u.fecha), u.uso_label, entNum(u.litros)]), 2) : '');

  if (!cargas.length) return;
  const cortas = cargas.map(c => entCorta(c.fecha)), titulos = cargas.map(c => `${entFecha(c.fecha)}, ${c.destino_label || ''}`);
  chartCiclaDif = graficaUmbral('chart-cicla-dif', chartCiclaDif, cargas.map(c => c.lts_cicla), cortas, cargas.map(() => false), [], 'Litros',
    { titulos, unidad: ' litros' });
  chartCiclaTemp = graficaUmbral('chart-cicla-temp', chartCiclaTemp, cargas.map(c => c.temperatura), cortas, cargas.map(c => c.alerta_temp), [4], '°C',
    { titulos, dec: 1, unidad: ' °C' });
}

async function cargarCicla() {
  const $ = id => document.getElementById(id), info = $('cicla-info');
  let desde = $('cicla-desde').value, hasta = $('cicla-hasta').value;
  if (!hasta) hasta = hoyISO();
  if (!desde) desde = menosDias(hasta, 6);
  if (desde > hasta) [desde, hasta] = [hasta, desde];
  $('cicla-desde').value = desde;
  $('cicla-hasta').value = hasta;
  limpiarCicla();
  const pedido = ciclaPedido, tambo = tamboActual, vigente = () => pedido === ciclaPedido && tambo === tamboActual;
  info.textContent = 'Leyendo las cargas…';
  try {
    const origen = ciclaOrigenManual && ciclaOrigenManual.tambo === tambo ? ciclaOrigenManual.origen : '';
    const d = await pedirJSON(`/api/cicla/cargas?desde=${desde}&hasta=${hasta}` +
      `&tambo=${encodeURIComponent(tambo)}` + (origen ? `&origen=${origen}` : ''));
    if (!vigente()) return;
    pintarOrigenCicla(d);
    const esDelpro = d.origen === 'delpro', planilla = d.origen === 'planilla', rango = `del ${valorTarea(desde)} al ${valorTarea(hasta)}`;
    info.textContent = (d.cargas.length ? (planilla ? `Despachos que cargó el tambo, ${rango}.` : esDelpro ? `Despachos cargados en DelPro, ${rango}.` : `Medido por el caudalímetro, ${rango}.`)
      // Un rango sin despachos NO es un error: es la respuesta (¿cargan los despachos en DelPro?).
      : planilla ? `No hay despachos cargados ${rango}. Se cargan arriba, en «Despachos de leche».` : esDelpro ? `DelPro no tiene despachos cargados ${rango} (menú Leche › Despachos de leche).` : `El caudalímetro no registró cargas ${rango}.`)
      + (d.incompleto ? ' Faltan cargas: son demasiadas para traerlas juntas. Probá con menos días.' : '');
    pintarCicla(d);
  } catch (e) {
    if (vigente()) info.textContent = 'No se pudieron leer las cargas: ' + e.message;
  }
}

// Origen de las cargas elegido a mano en esta pantalla. Se recuerda POR TAMBO: otro tambo puede no
// tener el caudalímetro, y arrastrar la elección de uno al otro mostraría la fuente equivocada.
let ciclaOrigenManual = null;   // {tambo, origen}

function pintarOrigenCicla(d) {
  const sel = document.getElementById('cicla-origen');
  const opciones = d.origenes || [];
  document.getElementById('cicla-origen-caja').style.display = opciones.length > 1 ? '' : 'none';
  sel.innerHTML = opciones.map(o =>
    `<option value="${escHtml(o.id)}"${o.id === d.origen ? ' selected' : ''}>${escHtml(o.label)}</option>`).join('');
  const esDelpro = d.origen === 'delpro', planilla = d.origen === 'planilla';
  document.getElementById('cicla-titulo').textContent = esDelpro ? 'Despachos de leche' : 'Cargas de leche';
  document.getElementById('cicla-explica-planilla').style.display = planilla ? '' : 'none';
  document.getElementById('cicla-explica-delpro').style.display = esDelpro ? '' : 'none';
  document.getElementById('cicla-explica-cicla').style.display = esDelpro || planilla ? 'none' : '';
}

document.getElementById('cicla-origen').addEventListener('change', ev => {
  ciclaOrigenManual = { tambo: tamboActual, origen: ev.target.value };
  cargarCicla();
});
document.getElementById('cicla-aplicar').addEventListener('click', cargarCicla);

let chartIncidDia = null, incidReintento = null;

async function cargarIncidentesDia() {
  clearTimeout(incidReintento);
  const info = document.getElementById('incid-info');
  let desde = document.getElementById('incid-desde').value;
  let hasta = document.getElementById('incid-hasta').value;
  if (!hasta) hasta = hoyISO();
  if (!desde) desde = menosDias(hasta, 6);
  document.getElementById('incid-desde').value = desde;
  document.getElementById('incid-hasta').value = hasta;
  info.textContent = 'Calculando…';
  const SERIES_INCID = [
    ['% Bloqueos', 'pct_bloqueos'], ['% Deslizamientos', 'pct_deslizamientos'],
    ['% Patadas', 'pct_patadas'], ['% Modo manual', 'pct_manual'],
    ['% Recolocaciones', 'pct_recolocaciones'],
  ];
  try {
    const d = await pedirJSON(`/api/ordeno/incidentes_dia?desde=${desde}&hasta=${hasta}&tambo=${encodeURIComponent(tamboActual)}`);
    const dias = d.dias || [];
    const labels = dias.map(x => x.fecha);
    const datasets = SERIES_INCID.map(([label, campo], k) => ({
      label, data: dias.map(x => x[campo]),
      borderColor: SERIES[k % SERIES.length], backgroundColor: SERIES[k % SERIES.length],
      borderWidth: 2, pointRadius: labels.length > 20 ? 0 : 3, tension: .25, spanGaps: true,
    }));
    const opts = baseOpts(true);
    opts.scales.y.ticks = { callback: v => v + '%' };
    chartIncidDia = dibujar('chart-incidentes-dia', chartIncidDia, {
      type: 'line', data: { labels, datasets }, options: opts,
    });
    const ultimo = dias[dias.length - 1];
    document.getElementById('incid-kpis').innerHTML = ultimo ? SERIES_INCID.map(([label, campo]) =>
      `<div class="tile"><div class="label">${label}</div><div class="value">${ultimo[campo] == null ? '—' : ultimo[campo] + '%'}</div></div>`
    ).join('') : '';
    info.textContent = dias.length ? `${dias.length} día(s) entre ${desde} y ${hasta}.`
      : 'Sin ordeños registrados en este rango.';
  } catch (e) {
    if (e.calentando) { info.textContent = e.message; incidReintento = setTimeout(cargarIncidentesDia, 4000); return; }
    info.textContent = 'Error: ' + e.message;
  }
}
document.getElementById('incid-aplicar').addEventListener('click', cargarIncidentesDia);

