// --- Análisis de flujos de ordeño -------------------------------------------
let chartFluRetirada = null, chartFluRutina = null, chartFluGrupo = null,
    chartFluDist = null, chartFluBimodal = null, chartFluLitros = null,
    chartFluFuera = null, fluReintento = null;

function etiquetaDia(iso) { const [, m, d] = iso.split('-'); return `${d}/${m}`; }

function linea(label, datos, color, extra) {
  return Object.assign({
    label, data: datos, borderColor: color, backgroundColor: color,
    borderWidth: 2, pointRadius: 2, tension: .25,
  }, extra || {});
}

// baseOpts + un eje derecho, para mezclar unidades distintas en un mismo
// gráfico (kg/min contra segundos, % contra segundos).
function optsDobleEje(tituloIzq, tituloDer) {
  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: tituloIzq };
  o.scales.y1 = {
    position: 'right', beginAtZero: true,
    grid: { drawOnChartArea: false }, border: { display: false },
    title: { display: true, text: tituloDer },
  };
  return o;
}

// Tipo de gráfico elegido: 'line' | 'bar' | 'point'. Se guarda la última
// respuesta para poder redibujar al cambiarlo sin volver a consultar la base.
let fluTipo = 'line', fluDatos = null;

// Adapta una serie al tipo elegido. Las series del eje derecho (segundos) se
// dejan SIEMPRE como línea: mezcladas de barras con las de kg/min o % el
// gráfico se vuelve ilegible, y Chart.js soporta bien el combinado.
function serieTipo(ds, tipo) {
  if (ds.yAxisID === 'y1') return Object.assign({}, ds, { type: 'line' });
  if (tipo === 'bar') {
    return Object.assign({}, ds, {
      type: 'bar', borderWidth: 0, maxBarThickness: 26, borderRadius: 3, fill: false,
    });
  }
  if (tipo === 'point') {
    return Object.assign({}, ds, {
      type: 'line', showLine: false, pointRadius: 4, pointHoverRadius: 6, fill: false,
    });
  }
  return Object.assign({}, ds, { type: 'line' });
}

// Dibuja respetando el tipo elegido en el selector de la página.
function graficoTipado(canvasId, ref, labels, datasets, options, tipo) {
  return dibujar(canvasId, ref, {
    type: tipo === 'bar' ? 'bar' : 'line',
    data: { labels, datasets: datasets.map(ds => serieTipo(ds, tipo)) },
    options,
  });
}

// Conecta un selector Líneas/Barras/Puntos con la función que repinta.
// Lo elegido se recuerda en este navegador.
function conectarSelectorTipo(contId, alCambiar) {
  const marcar = tipo => document.querySelectorAll('#' + contId + ' [data-tipo]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.tipo === tipo)));
  document.getElementById(contId).addEventListener('click', ev => {
    const btn = ev.target.closest('[data-tipo]');
    if (!btn || btn.getAttribute('aria-pressed') === 'true') return;
    marcar(btn.dataset.tipo);
    guardarTipo(contId, btn.dataset.tipo);
    alCambiar(btn.dataset.tipo);
  });
  const antes = tipoGuardado(contId);
  if (antes !== 'line') { marcar(antes); alCambiar(antes); }
}

const graficoFlujos = (canvasId, ref, labels, datasets, options) =>
  graficoTipado(canvasId, ref, labels, datasets, options, fluTipo);

// 0.6 -> "0,60". El guardado contra null NO es decorativo: sin él,
// `Number(null).toFixed(2)` da "0,00", que en pantalla se lee como un umbral
// de retirada real de cero. Las salas que no publican su umbral mandan null.
const kgFlu = v => v == null ? '—' : Number(v).toFixed(2).replace('.', ',');

// Una serie sin un solo dato no se dibuja. Si no, la leyenda anuncia una medida
// que esta sala no registra: le pasa al tiempo de colocación en la convencional,
// que no tiene `LowFlowDurationInSec`.
const conDatos = (...ds) => ds.filter(d => d && (d.data || []).some(v => v != null));

// 21600 -> "6h 00min" (para el tiempo entre ordeños, en segundos).
function fmtHoras(seg) {
  if (seg == null) return '—';
  const h = Math.floor(seg / 3600), m = Math.round((seg % 3600) / 60);
  return `${h}h ${String(m).padStart(2, '0')}min`;
}

function pintarFlujos(d) {
  const dias = d.dias || [];
  const info = document.getElementById('flu-info');
  if (!dias.length) {
    info.textContent = 'Sin ordeños registrados en este rango.';
    document.getElementById('flu-kpis').innerHTML = '';
    document.getElementById('flu-cuerpo').hidden = true;
    return;
  }
  document.getElementById('flu-cuerpo').hidden = false;   // antes de dibujar: oculto, un gráfico queda de 0x0
  const r = d.resumen || {}, u = d.umbrales || {};
  const pct = v => v != null ? fmt(v) + '%' : '—';

  // El umbral de retirada lo configura el equipo, y no todas las salas lo
  // guardan en la base (la convencional no tiene `CMSMpcSetting`). Cuando no
  // está, se dice que falta en vez de mostrar la banda de respaldo: un umbral
  // inventado ahí no es un dato incompleto, es un diagnóstico falso sobre la
  // máquina. Ver `PUBLICA_UMBRAL_RETIRADA` en salas/.
  const hayUmbral = !!u.publicado_por_el_equipo;
  document.getElementById('flu-umbrales').textContent = hayUmbral
    ? `Retirada según DelPro: ${kgFlu(u.retirada_delpro)} kg/min ` +
      `(banda ${kgFlu(u.retirada_min)}–${kgFlu(u.retirada_max)}, ±${u.tolerancia_pct}%)`
    : 'Este equipo no publica su umbral de retirada: no se puede clasificar cada ' +
      'retirada en prematura o tardía.';

  const con = (v, unidad) => v != null ? `${fmt(v)} ${unidad}` : '—';
  document.getElementById('flu-kpis').innerHTML = [
    ['Cómo baja la leche', [
      ['flujo promedio', con(r.f_prom, 'kg/min')],
      ['flujo pico', con(r.f_pico, 'kg/min')],
      ['arranque lento', pct(r.pct_arranque_lento)],
      ['leche por ordeño', con(r.litros_bajada, 'L')]]],
    ['Tiempos', [
      ['duración del ordeño', r.dur_seg != null ? fmtMinSeg(r.dur_seg) + ' min' : '—'],
      ...(r.coloc_seg != null ? [['colocación (flujo bajo)', con(r.coloc_seg, 's')]] : []),   // la convencional no la mide
      ['entre ordeños (estimado)', fmtHoras(r.seg_fuera_prom)]]],
    ['Al retirar la pezonera', [
      ...(hayUmbral ? [[`tardía (menos de ${kgFlu(u.retirada_min)} kg/min)`, pct(r.pct_bajo_min)]] : []),
      ['retirada forzada', pct(r.pct_forzada)]]],
  ].map(([t, cifras]) => `<section><h3>${t}</h3><div>${cifras.map(([l, v]) =>
    `<p><b>${v}</b><span>${l}</span></p>`).join('')}</div></section>`).join('');

  const labels = conFechas(dias.map(x => x.fecha), dias.map(x => etiquetaDia(x.fecha)));

  const oRet = baseOpts(true);
  oRet.interaction = { mode: 'index', intersect: false };
  oRet.scales.y.title = { display: true, text: '% de ordeños' };
  chartFluRetirada = graficoFlujos('chart-flu-retirada', chartFluRetirada, labels, conDatos(
    hayUmbral && linea(`< ${kgFlu(u.retirada_min)} kg/min (tardía)`, dias.map(x => x.pct_bajo_min), SERIES[0]),
    hayUmbral && linea(`> ${kgFlu(u.retirada_max)} kg/min (prematura)`, dias.map(x => x.pct_sobre_max), SERIES[2]),
    linea('Retirada forzada', dias.map(x => x.pct_forzada), SERIES[7]),
    linea('Modo manual', dias.map(x => x.pct_manual), SERIES[1]),
    linea('Retiro manual', dias.map(x => x.pct_retiro_manual), SERIES[6]),
  ), oRet);

  const pnt = { yAxisID: 'y1', borderDash: [5, 4], pointRadius: 0 };
  chartFluRutina = graficoFlujos('chart-flu-rutina', chartFluRutina, labels, conDatos(
    linea('0-15 s', dias.map(x => x.f_0_15), SERIES[1]),
    linea('15-30 s', dias.map(x => x.f_15_30), SERIES[2]),
    linea('30-60 s', dias.map(x => x.f_30_60), SERIES[3]),
    linea('60-120 s', dias.map(x => x.f_60_120), SERIES[6]),
    linea('Duración de ordeño (s)', dias.map(x => x.dur_seg), SERIES[7], pnt),
    linea('Tiempo de colocación (s)', dias.map(x => x.coloc_seg), SERIES[4], pnt),
  ), optsDobleEje('kg/min', 'segundos'));

  chartFluLitros = graficoFlujos('chart-flu-litros', chartFluLitros, labels, conDatos(
    linea('Litros por ordeño', dias.map(x => x.litros_bajada), SERIES[0]),
    linea('Duración de ordeño (s)', dias.map(x => x.dur_seg), SERIES[7], pnt),
    linea('Tiempo de colocación (s)', dias.map(x => x.coloc_seg), SERIES[4], pnt),
  ), optsDobleEje('litros', 'segundos'));

  const oFue = baseOpts(true);
  oFue.scales.y.title = { display: true, text: 'horas por vaca por día' };
  oFue.plugins = oFue.plugins || {};
  oFue.plugins.tooltip = Object.assign({}, oFue.plugins.tooltip, {
    callbacks: { label: ctx => `${ctx.dataset.label}: ${fmtHoras(ctx.parsed.y * 3600)}` },
  });
  chartFluFuera = graficoFlujos('chart-flu-fuera', chartFluFuera, labels, [
    linea('Tiempo entre ordeños (estimado)', dias.map(x => x.seg_fuera_prom != null ? x.seg_fuera_prom / 3600 : null), SERIES[3]),
  ], oFue);

  const oGru = baseOpts(true);
  oGru.scales.y.title = { display: true, text: 'kg/min' };
  chartFluGrupo = graficoFlujos('chart-flu-grupo', chartFluGrupo, d.tramos || [],
    (d.grupos || []).map((g, i) => linea(g.grupo, g.curva, SERIES[i % SERIES.length])), oGru);

  const dist = d.distribucion || { bins: [] };
  const oDis = baseOpts(true);
  oDis.interaction = { mode: 'index', intersect: false };
  oDis.scales.y.title = { display: true, text: '% de ordeños' };
  oDis.scales.x.title = { display: true, text: 'kg/min' };
  // El relleno solo tiene sentido con líneas; en barras y puntos lo apaga serieTipo.
  chartFluDist = graficoFlujos('chart-flu-distribucion', chartFluDist, dist.bins, [
    linea('Flujo promedio', dist.promedio_pct, SERIES[0], { fill: true, backgroundColor: SERIES[0] + '33' }),
    linea('Flujo pico', dist.pico_pct, SERIES[3], { fill: true, backgroundColor: SERIES[3] + '33' }),
  ], oDis);

  const deo = d.deo || [];
  chartFluBimodal = graficoFlujos('chart-flu-bimodal', chartFluBimodal, deo.map(x => x.deo), conDatos(
    linea('% bimodalidad (caída de flujo)', deo.map(x => x.pct_bimodal), SERIES[0]),
    linea(`% arranque lento (< ${kgFlu(u.arranque_lento)} kg/min en 0-15 s)`,
          deo.map(x => x.pct_arranque_lento), SERIES[3]),
    linea('Duración de ordeño (s)', deo.map(x => x.dur_seg), SERIES[7], pnt),
    linea('Tiempo de colocación (s)', deo.map(x => x.coloc_seg), SERIES[4], pnt),
  ), optsDobleEje('% de ordeños', 'segundos'));

  const dia = f => opDia(f).replace('-', '/');
  info.textContent = `${fmt(r.ordenos)} ordeños entre el ${dia(d.desde)} y el ${dia(d.hasta)}, ${dias.length} ${dias.length === 1 ? 'día' : 'días'}.`;
}

async function cargarFlujos() {
  clearTimeout(fluReintento);
  const info = document.getElementById('flu-info');
  let desde = document.getElementById('flu-desde').value;
  let hasta = document.getElementById('flu-hasta').value;
  if (!hasta) hasta = hoyISO();
  if (!desde) desde = menosDias(hasta, 29);
  document.getElementById('flu-desde').value = desde;
  document.getElementById('flu-hasta').value = hasta;
  info.textContent = 'Analizando…';
  const tambo = tamboActual;
  try {
    const d = await pedirJSON(`/api/flujos/analisis?desde=${desde}&hasta=${hasta}` +
      `&tambo=${encodeURIComponent(tambo)}`);
    if (tambo !== tamboActual) return;      // se cambió de tambo mientras se leía: esto es del anterior
    fluDatos = d;
    pintarFlujos(fluDatos);
  } catch (e) {
    if (tambo !== tamboActual) return;
    if (e.calentando) { info.textContent = e.message; fluReintento = setTimeout(cargarFlujos, 4000); return; }
    info.textContent = 'Error: ' + e.message;
    document.getElementById('flu-cuerpo').hidden = true;
  }
}
document.getElementById('flu-aplicar').addEventListener('click', cargarFlujos);
conectarSelectorTipo('flu-tipo', tipo => {
  fluTipo = tipo;
  if (fluDatos) pintarFlujos(fluDatos);   // redibuja, no vuelve a consultar
});

// --- Rodeos por día (pestaña de Rutina de ordeño) ---------------------------
// El backend manda una fila por (día, rodeo del día). Acá se arma el total del
// tambo, el gráfico de evolución y la planilla con comparación día A vs día B:
// cambiar de medida, de rodeos o de día NO vuelve a consultar la base.
let chartRodEvol = null, rodDatos = null, rodReintento = null, rodTipo = 'line', rodSel = null;

const ROD_METRICAS = [
  { k: 'kg_vaca', t: 'kg por vaca por día', col: 'kg/vaca', u: 'kg', dec: 1, cero: true },
  { k: 'ordenos', t: 'Ordeños', col: 'Ordeños', u: '', dec: 0, cero: true },
  { k: 'vacas', t: 'Vacas', col: 'Vacas', u: '', dec: 0, cero: true },
  { k: 'kg', t: 'Producción total', col: 'kg', u: 'kg', dec: 0, cero: true },
  { k: 'f_0_15', t: 'Flujo 0–15 s', col: '0–15 s', u: 'kg/min', dec: 2 },
  { k: 'f_15_30', t: 'Flujo 15–30 s', col: '15–30 s', u: 'kg/min', dec: 2 },
  { k: 'f_30_60', t: 'Flujo 30–60 s', col: '30–60 s', u: 'kg/min', dec: 2 },
  { k: 'f_60_120', t: 'Flujo 60–120 s', col: '60–120 s', u: 'kg/min', dec: 2 },
  { k: 'f_retirada', t: 'Flujo de retirada', col: 'Retirada', u: 'kg/min', dec: 2 },
  { k: 'f_prom', t: 'Flujo promedio', col: 'Prom.', u: 'kg/min', dec: 2 },
  { k: 'f_pico', t: 'Flujo pico', col: 'Pico', u: 'kg/min', dec: 2 },
  { k: 'pct_bajo', t: '% de flujo bajo', col: '% bajo', u: '%', dec: 1 },
  // La rotativa mide SEGUNDOS de flujo bajo (colocación) y la convencional un PORCENTAJE: cada sala
  // trae una de las dos y la otra viene en NULL; `rodArmar` deja afuera la que no tenga datos.
  { k: 'coloc_seg', t: 'Tiempo de flujo bajo (colocación)', col: 'Colocación', u: 's', dec: 0 },
  { k: 'dur_seg', t: 'Duración del ordeño', col: 'Duración', u: 'min:s', dec: 0, dur: true },
  { k: 'pct_bimodal', t: 'Bimodalidad', col: 'Bimodal', u: '%', dec: 1 },
  { k: 'pct_arranque_lento', t: 'Arranque lento', col: 'Arr. lento', u: '%', dec: 1 },
];
// Las que se SUMAN para armar el total del tambo; el resto se pondera por ordeños.
const ROD_SUMAS = ['ordenos', 'vacas', 'kg'];
// Medidas que se calculan en el navegador (no vienen en las filas): se ofrecen siempre.
const ROD_DERIVADAS = ['kg_vaca', 'ordenos', 'vacas', 'kg'];

const rodNum = (m, v) => v == null ? '—' : m.dur ? fmtMinSeg(v)
  : Number(v).toLocaleString('es-AR', { minimumFractionDigits: m.dec, maximumFractionDigits: m.dec });

function rodArmar(d) {
  const filas = d.filas || [];
  const dias = [...new Set(filas.map(f => f.fecha))].sort();
  const nombres = new Map();
  filas.forEach(f => nombres.set(String(f.numero), f.grupo));   // el último nombre pisa
  const por = { total: {} };
  filas.forEach(f => {
    (por[String(f.numero)] ||= {})[f.fecha] =
      Object.assign({}, f, { kg_vaca: f.vacas ? f.kg / f.vacas : null });
  });
  const ponderadas = ROD_METRICAS.map(m => m.k).filter(k => !ROD_SUMAS.includes(k) && k !== 'kg_vaca');
  const ordenosDia = {};
  dias.forEach(fecha => {
    const items = filas.filter(f => f.fecha === fecha);
    const t = { fecha, grupo: 'Todo el tambo' };
    ROD_SUMAS.forEach(k => { t[k] = items.reduce((a, f) => a + (f[k] || 0), 0); });
    t.kg_vaca = t.vacas ? t.kg / t.vacas : null;
    ponderadas.forEach(k => {
      let sw = 0, w = 0;
      items.forEach(f => { if (f[k] != null) { sw += f[k] * f.ordenos; w += f.ordenos; } });
      t[k] = w ? sw / w : null;
    });
    por.total[fecha] = t;
    ordenosDia[fecha] = t.ordenos;
  });
  // Día parcial: la copia de la base corta a mitad de jornada y ese día tiene una fracción
  // de los ordeños de uno normal (mismo problema que `_dias_completos` en Rendimiento Sala).
  const orden = Object.values(ordenosDia).sort((a, b) => a - b);
  const mediana = orden.length ? orden[Math.floor(orden.length / 2)] : 0;
  const parciales = new Set(dias.filter(f => ordenosDia[f] < 0.6 * mediana));
  const claves = [...nombres.keys()].sort((a, b) => Number(a) - Number(b));
  // Solo las medidas que esta sala registra: una columna entera en NULL no se ofrece.
  const metricas = ROD_METRICAS.filter(m => ROD_DERIVADAS.includes(m.k) || filas.some(f => f[m.k] != null));
  return { desde: d.desde, hasta: d.hasta, dias, nombres, por, parciales, claves, metricas };
}

function rodColor(clave) {
  if (clave === 'total') return css('--text-primary');
  return SERIES[rodDatos.claves.indexOf(clave) % SERIES.length];
}

function rodDiaTexto(iso) {
  return opDia(iso).replace('-', '/') + (rodDatos.parciales.has(iso) ? ' (parcial)' : '');
}

function pintarRodeos() {
  const D = rodDatos, info = document.getElementById('rod-info');
  if (!D.dias.length) {
    info.textContent = 'No hay ordeños con rodeo asignado en este período.';
    document.getElementById('rod-cuerpo').hidden = true;
    return;
  }
  info.textContent = `${D.claves.length} ${D.claves.length === 1 ? 'rodeo' : 'rodeos'}, del ${opDia(D.desde).replace('-', '/')} al ${opDia(D.hasta).replace('-', '/')}`
    + ` (${D.dias.length} ${D.dias.length === 1 ? 'día' : 'días'} con ordeños).`;
  document.getElementById('rod-cuerpo').hidden = false;

  const selM = document.getElementById('rod-metrica');
  const elegida = selM.value;
  selM.innerHTML = D.metricas.map(m => `<option value="${m.k}">${m.t}</option>`).join('');
  if (D.metricas.some(m => m.k === elegida)) selM.value = elegida;
  if (!rodSel) rodSel = new Set(['total', ...D.claves]);
  document.getElementById('rod-chips').innerHTML = ['total', ...D.claves].map(c => `
    <label>
      <input type="checkbox" data-rod="${c}"${rodSel.has(c) ? ' checked' : ''}>
      <i style="background:${c === 'total' ? 'var(--text-primary)' : varSerie(D.claves.indexOf(c))}"></i>
      ${escHtml(c === 'total' ? 'Todo el tambo' : D.nombres.get(c))}
    </label>`).join('');

  // Día A: el último día completo. Día B: el anterior a ese, o ninguno.
  const completos = D.dias.filter(f => !D.parciales.has(f));
  const a = (completos.length ? completos : D.dias).slice(-1)[0];
  const opts = D.dias.slice().reverse().map(f => `<option value="${f}">${rodDiaTexto(f)}</option>`).join('');
  const ia = D.dias.indexOf(a);
  document.getElementById('rod-dia-a').innerHTML = opts;
  document.getElementById('rod-dia-a').value = a;
  document.getElementById('rod-dia-b').innerHTML = '<option value="">— sin comparar —</option>' + opts;
  document.getElementById('rod-dia-b').value = ia > 0 ? D.dias[ia - 1] : '';

  dibujarRodeos();
  pintarRodeosTabla();
}

function dibujarRodeos() {
  const D = rodDatos;
  const m = ROD_METRICAS.find(x => x.k === document.getElementById('rod-metrica').value) || ROD_METRICAS[0];
  const claves = ['total', ...D.claves].filter(c => rodSel.has(c));
  const datasets = claves.map(c => linea(c === 'total' ? 'Todo el tambo' : D.nombres.get(c),
    D.dias.map(f => (D.por[c][f] || {})[m.k] ?? null), rodColor(c),
    c === 'total' ? { borderDash: [6, 4], borderWidth: 2.5, pointRadius: 0 } : {}));
  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.beginAtZero = !!m.cero;
  o.scales.y.title = { display: !!m.u, text: m.u };
  if (m.dur) o.scales.y.ticks = { callback: v => fmtMinSeg(v) };
  o.plugins.legend.display = false;      // las casillas de arriba ya dicen qué rodeo es cada color
  o.plugins.tooltip = { callbacks: { label: it => ` ${it.dataset.label}: ${rodNum(m, it.parsed.y)} ${m.dur ? '' : m.u}` } };
  chartRodEvol = graficoTipado('chart-rod-evolucion', chartRodEvol,
    conFechas(D.dias, D.dias.map(f => etiquetaDia(f) + (D.parciales.has(f) ? '*' : ''))), datasets, o, rodTipo);
  document.getElementById('rod-parciales').textContent = D.parciales.size
    ? `* Día parcial (${[...D.parciales].map(f => opDia(f).replace('-', '/')).join(', ')}): tiene muy pocos ordeños contra un día normal. `
      + 'Los flujos y la duración son comparables; ordeños, vacas y kg no.'
    : '';
}

function pintarRodeosTabla() {
  const D = rodDatos;
  const a = document.getElementById('rod-dia-a').value, b = document.getElementById('rod-dia-b').value;
  const delta = (m, va, vb) => {
    if (!b || va == null || vb == null) return '';
    const dif = va - vb, redond = m.dur ? Math.round(dif) : Number(dif.toFixed(m.dec));
    if (redond === 0) return '<small>= igual</small>';
    const txt = m.dur ? fmtMinSeg(Math.abs(dif)) : Math.abs(dif).toLocaleString('es-AR',
      { minimumFractionDigits: m.dec, maximumFractionDigits: m.dec });
    return `<small>${dif > 0 ? '▲ +' : '▼ −'}${txt}</small>`;
  };
  const fila = c => {
    const fa = D.por[c][a], fb = D.por[c][b];
    const nombre = c === 'total' ? 'Todo el tambo' : D.nombres.get(c);
    return `<tr><td>${escHtml(nombre)}</td>`
      + D.metricas.filter(m => m.k !== 'kg').map(m => `<td>${rodNum(m, fa ? fa[m.k] : null)}`
        + `${fa ? delta(m, fa[m.k], fb ? fb[m.k] : null) : ''}</td>`).join('') + '</tr>';
  };
  document.getElementById('rod-tabla').innerHTML = '<thead><tr><th>Rodeo</th>'
    + D.metricas.filter(m => m.k !== 'kg').map(m => `<th title="${m.t}${m.u && !m.dur ? ' (' + m.u + ')' : ''}">${m.col}</th>`).join('')
    + '</tr></thead><tbody>' + [...D.claves, 'total'].map(fila).join('') + '</tbody>';
}

async function cargarRodeos() {
  clearTimeout(rodReintento);
  const info = document.getElementById('rod-info');
  info.textContent = 'Analizando…';
  const tambo = tamboActual;
  try {
    const d = await pedirJSON(`/api/rutina/rodeos_dia?dias=${document.getElementById('rod-dias').value}`
      + `&tambo=${encodeURIComponent(tambo)}`);
    if (tambo !== tamboActual) return;      // se cambió de tambo mientras se leía: esto es del anterior
    if (d.no_disponible) {
      info.textContent = d.mensaje;
      document.getElementById('rod-cuerpo').hidden = true;
      return;
    }
    rodDatos = rodArmar(d);
    pintarRodeos();
  } catch (e) {
    if (tambo !== tamboActual) return;
    if (e.calentando) { info.textContent = e.message; rodReintento = setTimeout(cargarRodeos, 4000); return; }
    info.textContent = 'Error: ' + e.message;
    document.getElementById('rod-cuerpo').hidden = true;
  }
}
document.getElementById('rod-aplicar')?.addEventListener('click', cargarRodeos);
document.getElementById('rod-metrica')?.addEventListener('change', () => rodDatos && dibujarRodeos());
document.getElementById('rod-chips')?.addEventListener('change', ev => {
  const c = ev.target.dataset.rod;
  if (!c || !rodDatos) return;
  if (ev.target.checked) rodSel.add(c); else rodSel.delete(c);
  dibujarRodeos();
});
document.getElementById('rod-dia-a')?.addEventListener('change', () => rodDatos && pintarRodeosTabla());
document.getElementById('rod-dia-b')?.addEventListener('change', () => rodDatos && pintarRodeosTabla());
if (document.getElementById('rod-tipo')) conectarSelectorTipo('rod-tipo', tipo => {
  rodTipo = tipo;
  if (rodDatos) dibujarRodeos();
});

