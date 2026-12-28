// --- Tasa de preñez (embudo reproductivo) ------------------------------------
let chartTasaPrenez = null, tpDatos = null, tpDim = 'ciclo', tpReintento = null, tpPedido = 0;
const TP_DIAS_CHEQUEO = 45;      // lo que tarda en confirmarse una preñez; el mismo plazo que usa clima.py

const pctTxt = v => v == null ? '—' : `${fmt(v)}%`;

function pintarTasaPrenez() {
  if (!tpDatos) return;
  const v = tpDatos[tpDim], t = v.totales || {}, porCiclo = tpDim === 'ciclo';
  const corte = menosDias(hoyISO(), TP_DIAS_CHEQUEO);
  const filas = (v.filas || []).map(f => ({ ...f, sinChequear: f.hasta > corte }));
  document.getElementById('tp-cuerpo').hidden = false;       // a la vista antes de dibujar
  const vacas = { vaca: 'vacas', novilla: 'novillas' }[v.tipo] || 'vacas y novillas';
  document.getElementById('tp-info').textContent =
    `Del ${valorTarea(tpDatos.desde)} al ${valorTarea(tpDatos.hasta)}, ${porCiclo ? `en ciclos de ${v.ciclo_dias} días` : 'mes por mes'}.` +
    (v.tipo === 'novilla' ? '' : ` Espera voluntaria de ${v.espera_voluntaria} días.`);

  // Preñez y concepción, solo con los períodos ya chequeados: los últimos todavía van a subir.
  const listas = filas.filter(f => !f.sinChequear);
  const suma = k => listas.reduce((s, f) => s + (f[k] || 0), 0);
  const razon = (a, b) => b ? Math.round(1000 * a / b) / 10 : null;
  const unidad = n => porCiclo ? (n === 1 ? 'ciclo' : 'ciclos') : (n === 1 ? 'mes' : 'meses');
  const base = listas.length ? `Con ${listas.length === 1 ? 'el' : 'los'} ${listas.length} ${unidad(listas.length)} ya ${listas.length === 1 ? 'chequeado' : 'chequeados'}.` : 'Todavía no hay períodos chequeados.';
  document.getElementById('tp-cifras').innerHTML = [
    ['Con celo', t.pct_celo, `de las ${vacas} aptas.`],
    ['Inseminadas', t.pct_insem, `de las ${vacas} aptas.`],
    ['Preñadas', razon(suma('prenadas'), suma('aptas')), `de las ${vacas} aptas. ${base}`],
    ['Concepción', razon(suma('prenadas'), suma('inseminadas')), `preñadas sobre inseminadas. ${base}`],
  ].map(([titulo, n, texto]) => `<section><h3>${escHtml(titulo)}</h3><p><b>${escHtml(pctTxt(n))}</b><span>${escHtml(texto)}</span></p></section>`).join('');

  const avisos = [], n = filas.length - listas.length, ultima = filas[filas.length - 1];
  if (n) avisos.push(`${n === 1 ? `Al último ${unidad(1)} le` : `A los últimos ${n} ${unidad(n)} les`} faltan chequeos de preñez: por eso no se ${n === 1 ? 'dibuja' : 'dibujan'} sus preñadas.`);
  const dias = f => Math.round((Date.parse(f.hasta) - Date.parse(f.desde)) / 864e5) + 1;
  if (porCiclo && ultima && dias(ultima) < v.ciclo_dias)
    avisos.push(`El último ciclo tiene ${dias(ultima)} ${dias(ultima) === 1 ? 'día' : 'días'} de ${v.ciclo_dias}: sus celos e inseminaciones están incompletos.`);
  // DelPro deja afuera a la que nunca se inseminó en esta lactancia, y así el porcentaje da mejor de lo que es.
  const conSinServicio = v.tipo !== 'novilla' && filas.some(f => f.sin_servicio);
  if (conSinServicio && ultima.sin_servicio) {
    const k = ultima.sin_servicio;
    avisos.push(`En el último ${unidad(1)}, ${k === 1 ? 'una vaca' : `${fmt(k)} vacas`} en condiciones ${k === 1 ? 'no tiene' : 'no tienen'} ningún servicio en esta lactancia y DelPro no ${k === 1 ? 'la' : 'las'} cuenta entre las aptas. ` +
      `${k === 1 ? 'Contándola' : 'Contándolas'}, se inseminó el ${pctTxt(razon(ultima.inseminadas, ultima.aptas + k))} y no el ${pctTxt(ultima.pct_insem)}.`);
  }
  document.getElementById('tp-aviso').textContent = avisos.join(' ');

  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: '% de las aptas' };
  const serie = (label, datos, color) => ({ label, data: datos, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 3, tension: 0, spanGaps: false });
  const corta = f => `${f.desde.slice(8, 10)}/${f.desde.slice(5, 7)}/${f.desde.slice(2, 4)}`;
  chartTasaPrenez = dibujar('chart-tasa-prenez', chartTasaPrenez, { type: 'line', options: o, data: {
    labels: filas.map(f => porCiclo ? corta(f) : etiquetaMes(f.desde.slice(0, 7))), datasets: [
      serie('Con celo', filas.map(f => f.pct_celo), SERIES[1]),
      serie('Inseminadas', filas.map(f => f.pct_insem), SERIES[0]),
      serie('Preñadas', filas.map(f => f.sinChequear ? null : f.pct_prenadas), SERIES[6]),
    ] } });

  const fecha = (clave, titulo) => ({ clave, titulo, tipo: 'texto', buscar: f => valorTarea(f[clave]),
    fmt: x => `<span style="white-space:nowrap">${escHtml(valorTarea(x))}</span>` });
  const paso = (clave, titulo, cantidad, espera) => ({ clave, titulo, tipo: 'num', fmtNulos: true,
    fmt: (x, f) => `${escHtml(pctTxt(x))}<small>${fmt(f[cantidad])}${espera && f.sinChequear ? ', faltan chequeos' : ''}</small>` });
  tablaInteractiva('tp-tabla', [
    fecha('desde', 'Desde'), fecha('hasta', 'Hasta'),
    { clave: 'aptas', titulo: 'Aptas', tipo: 'num' },
    ...(conSinServicio ? [{ clave: 'sin_servicio', titulo: 'Sin ningún servicio', tipo: 'num' }] : []),
    paso('pct_celo', 'Con celo', 'con_celo'), paso('pct_insem', 'Inseminadas', 'inseminadas'),
    paso('pct_prenadas', 'Preñadas', 'prenadas', true),
    { clave: 'pct_concepcion', titulo: 'Concepción', tipo: 'num', fmt: x => escHtml(pctTxt(x)) },
    paso('pct_aborto', 'Abortos, de las preñadas', 'abortos'),
  ], filas, { orden: 'desde', asc: false });
}

async function cargarTasaPrenez() {
  clearTimeout(tpReintento);
  const este = ++tpPedido, info = document.getElementById('tp-info');
  tpDatos = null;                                             // lo de los filtros anteriores no queda al lado de los nuevos
  document.getElementById('tp-cuerpo').hidden = true;
  info.textContent = 'Calculando…';
  await cargarRebanos();
  if (este !== tpPedido) return;
  const sel = document.getElementById('tp-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(x => x.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(x =>
      `<option value="${escHtml(x.herd)}"${x.herd === def ? ' selected' : ''}>${escHtml(x.nombre)}</option>`).join('');
  }
  const g = (id, def) => { const e = document.getElementById(id); if (!e.value) e.value = def; return e.value; };
  const hasta = g('tp-hasta', hoyISO());
  const desde = g('tp-desde', menosDias(hasta, 365));
  const tipo = document.getElementById('tp-tipo').value;
  try {
    const d = await pedirJSON(`/api/reproduccion/tasa_prenez?desde=${desde}&hasta=${hasta}` +
      `&tipo=${tipo}&rebano=${encodeURIComponent(sel.value)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== tpPedido) return;
    tpDatos = d;
    pintarTasaPrenez();
  } catch (e) {
    if (este !== tpPedido) return;
    if (e.calentando) { info.textContent = e.message; tpReintento = setTimeout(cargarTasaPrenez, 5000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
  }
  // El calor va aparte: usa dos años, y no depende del animal ni de las fechas de arriba.
  if (ithDe !== sel.value) cargarIth(sel.value);
}

// --- Estrés calórico contra reproducción -------------------------------------
let chartIthServ = null, chartIth = null, ithReintento = null, ithPedido = 0, ithDe = null;   // ithDe: el rebaño que está pintado

function pintarIth(d) {
  const m = d.meses || [], u = d.umbrales || {}, c = d.comparacion || {};
  document.getElementById('ith-cuerpo').hidden = false;
  const etiquetas = m.map(x => etiquetaMes(x.mes));

  const o1 = baseOpts(false);
  o1.scales.y.title = { display: true, text: 'Servicios' };
  chartIthServ = dibujar('chart-ith-servicios', chartIthServ, { type: 'bar', options: o1, data: { labels: etiquetas, datasets: [
    { label: 'Servicios', data: m.map(x => x.servicios), backgroundColor: SERIES[0], borderWidth: 0, maxBarThickness: 26, borderRadius: 3 }] } });

  const o2 = baseOpts(true);
  o2.interaction = { mode: 'index', intersect: false };
  o2.scales.y.title = { display: true, text: '% de concepción' };
  o2.scales.y1 = { position: 'right', beginAtZero: false, suggestedMin: 50, suggestedMax: 85, grid: { drawOnChartArea: false },
    border: { display: false }, title: { display: true, text: 'ITH' } };
  const serie = (label, data, color, extra) => ({ label, data, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 3, tension: 0, spanGaps: false, ...extra });
  chartIth = dibujar('chart-ith', chartIth, { type: 'line', options: o2, data: { labels: etiquetas, datasets: [
    serie('Concepción', m.map(x => x.pct_concepcion), SERIES[0]),
    serie('ITH del mes', m.map(x => x.ith), SERIES[6], { yAxisID: 'y1' }),
    serie(`Estrés por calor (ITH ${u.moderado})`, m.map(() => u.moderado), SERIES[6], { yAxisID: 'y1', borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0 }),
  ] } });

  const meses = n => n === 1 ? '1 mes' : `${fmt(n)} meses`;
  let texto = 'Todavía no hay meses calurosos y frescos con servicios chequeados para comparar.';
  if (c.concepcion_fresco != null && c.concepcion_calor != null) {
    const dif = Math.round(10 * (c.concepcion_fresco - c.concepcion_calor)) / 10;
    texto = `Con calor (${meses(c.meses_calor)} de ITH ${u.moderado} o más) la concepción fue de ${pctTxt(c.concepcion_calor)}, contra ` +
      `${pctTxt(c.concepcion_fresco)} en ${meses(c.meses_fresco)} por debajo de ${u.leve}: ` +
      `${dif ? `${fmt(Math.abs(dif))} puntos ${dif > 0 ? 'menos' : 'más'}` : 'igual'}. ` +
      `Los servicios fueron ${fmt(c.servicios_calor)} por mes con calor y ${fmt(c.servicios_fresco)} sin calor.`;
  }
  document.getElementById('ith-resumen').textContent = texto;
  const de = filtro => m.filter(filtro).map(x => etiquetaMes(x.mes)).join(', ');
  const incompletos = de(x => x.incompleto), sin = de(x => x.sin_servicio);
  document.getElementById('ith-aviso').textContent = [
    incompletos && `Faltan chequeos de preñez: ${incompletos}. Su concepción no se dibuja.`,
    m.every(x => x.sin_servicio) ? 'No hay servicios cargados en estos dos años.' : sin && `Sin servicios: ${sin}. Puede ser una parada planificada.`].filter(Boolean).join(' ');

  tablaInteractiva('ith-tabla', [
    { clave: 'mes', titulo: 'Mes', tipo: 'texto', buscar: f => etiquetaMes(f.mes), fmt: v => escHtml(etiquetaMes(v)) },
    { clave: 'servicios', titulo: 'Servicios', tipo: 'num' },
    { clave: 'pct_concepcion', titulo: 'Concepción', tipo: 'num', fmtNulos: true,
      fmt: (v, f) => f.incompleto ? 'Faltan chequeos' : f.sin_servicio ? 'Sin servicios' : escHtml(pctTxt(v)) },
    { clave: 'ith', titulo: 'ITH del mes', tipo: 'num' },
    { clave: 'ith_pico', titulo: 'ITH más alto', tipo: 'num' },
    { clave: 'dias_estres', titulo: `Días con ${u.moderado} o más`, tipo: 'num' },
    { clave: 'dias_severo', titulo: `Días con ${u.severo} o más`, tipo: 'num' },
  ], m, { orden: 'mes', asc: false });
}

async function cargarIth(herd) {
  clearTimeout(ithReintento);
  const este = ++ithPedido, res = document.getElementById('ith-resumen');
  ithDe = null;
  document.getElementById('tp-ith').hidden = false;
  document.getElementById('ith-cuerpo').hidden = true;
  document.getElementById('ith-aviso').textContent = '';
  res.textContent = 'Trayendo el clima…';
  const hasta = hoyISO();
  try {
    const d = await pedirJSON(`/api/reproduccion/ith?desde=${menosDias(hasta, 730)}` +
      `&hasta=${hasta}&rebano=${encodeURIComponent(herd)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== ithPedido) return;
    pintarIth(d);
    ithDe = herd;
  } catch (e) {
    if (este !== ithPedido) return;
    if (e.calentando) { res.textContent = e.message; ithReintento = setTimeout(() => cargarIth(herd), 5000); return; }
    res.textContent = 'No se pudo comparar con el clima: ' + e.message;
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

