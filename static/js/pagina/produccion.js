// --- Análisis de Producción -------------------------------------------------
// Los datos se piden UNA vez (`/api/produccion/analisis`: kg y vacas por día y rodeo,
// y por día, tramo de DEL y lactancia) y todo lo demás —período, lactancia, medida,
// rodeos— se arma acá sin volver a la base. El flujo por DEL va aparte
// (`/api/produccion/flujos_del`) porque recorre los ordeños uno por uno y se pide
// recién al abrir su pestaña.
let prodDatos = null, prodFlujo = null, prodReintento = null, prodFlujoReintento = null;
let chartProdRodeo = null, chartProdDel = null, chartProdDelDia = null, chartProdFlujo = null;
let prodRSel = null, prodTabActual = 'rodeo', prodPedido = 0, prodFlujoPedido = 0, prodFMetrica = 'f_prom';
const PROD_TABS = { rodeo: 'prod-panel-rodeo', del: 'prod-panel-del', flujo: 'prod-panel-flujo' };
// Menos que esto no es una medida sino una anécdota (una vaca sola "es" el promedio de su rodeo).
const PROD_MIN_VACAS_DIA = 5;     // vacas de un rodeo/tramo en UN día, para dibujarlo
const PROD_MIN_MUESTRA = 30;      // vacas-día (u ordeños) de un PERÍODO, para mostrar su promedio
const PROD_FLUJO_CLAVES = ['f_0_15', 'f_15_30', 'f_30_60', 'f_60_120', 'f_retirada', 'f_prom', 'f_pico',
                           'pct_bajo', 'coloc_seg', 'dur_seg', 'pct_bimodal', 'pct_arranque_lento'];
const PROD_FLUJO_METRICAS = PROD_FLUJO_CLAVES.map(k => ROD_METRICAS.find(m => m.k === k));

const prodEl = id => document.getElementById(id);
const prodDiaCorto = f => etiquetaDia(f);

// Un día con muy pocos registros contra uno normal es un día a medias (la copia de la base corta
// a mitad de jornada). Mismo criterio del 60% de la mediana que usa "Rodeos por día".
function prodParciales(dias, totalPorDia) {
  const v = dias.map(f => totalPorDia[f] || 0).sort((a, b) => a - b);
  const mediana = v.length ? v[Math.floor(v.length / 2)] : 0;
  return new Set(dias.filter(f => (totalPorDia[f] || 0) < 0.6 * mediana));
}

// Período A = los últimos `n` días completos; B = los `n` completos inmediatamente anteriores.
function prodPeriodos(dias, parciales, n) {
  const ok = dias.filter(f => !parciales.has(f));
  return { A: ok.slice(-n), B: ok.length > n ? ok.slice(-2 * n, -n) : [] };
}
const prodN = () => Number(prodEl('prod-n').value) || 7;

// El cambio se dice con palabras y sin color: que baje puede ser solo que entraron vacas más frescas o más viejas.
function prodDelta(m, a, b) {
  if (a == null || b == null) return '';
  const dif = a - b, red = m.dur ? Math.round(dif) : Number(dif.toFixed(m.dec));
  if (red === 0) return 'igual';
  return `${m.dur ? fmtMinSeg(Math.abs(red)) : prodNum(Math.abs(dif), m.dec)} ${dif > 0 ? 'más' : 'menos'}`;
}
function prodPct(a, b) {
  if (a == null || !b) return '';
  const p = 100 * (a - b) / b;
  return Math.abs(p) < 0.05 ? 'igual' : `${prodNum(Math.abs(p), 1)}% ${p > 0 ? 'más' : 'menos'}`;
}
const prodChico = x => x ? `<small>${escHtml(x)}</small>` : '';
const prodUltimos = l => `${l.length === 1 ? 'Último día completo' : `Últimos ${l.length} días`}`;
const prodAnteriores = l => l.length === 1 ? 'Día anterior' : `${l.length} días anteriores`;
const prodSerie = (label, data, color, extra) => ({ label, data, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 2, tension: 0, spanGaps: false, ...extra });
function prodTexto(A, B) {
  const rango = l => l.length === 1 ? valorTarea(l[0]) : `${valorTarea(l[0])} al ${valorTarea(l[l.length - 1])}`;
  if (!A.length) return 'No hay días completos en este período.';
  return `Del ${rango(A)}, ${B.length ? `contra ${B.length === 1 ? 'el día anterior' : `los ${B.length} días anteriores`}: del ${rango(B)}` : 'sin días anteriores completos para comparar'}.`;
}
const prodIncompletos = P => P.size ? `* Días incompletos: ${[...P].map(prodDiaCorto).join(', ')}. No entran en la comparación.` : '';
const prodTabla = (cab, filas) => `<table class="lac-table rcs-tabla"><thead><tr>${cab.map(x => `<th>${escHtml(x)}</th>`).join('')}</tr></thead><tbody>${
  filas.map(f => `<tr${f.total ? ' class="total"' : ''}>${f.celdas.map(x => `<td>${x}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
const prodNum = (v, dec) => v == null ? '—' : Number(v).toLocaleString('es-AR', { minimumFractionDigits: dec, maximumFractionDigits: dec });

function prodArmar(d) {
  const nombres = new Map(), por = { total: {} };
  (d.rodeo || []).forEach(f => {
    nombres.set(String(f.numero), f.grupo);
    // `vv`/`kgs`: vacas con el total del día VÁLIDO y sus kg; con eso se calcula el kg por vaca.
    // `kg` es la producción ESTIMADA del rodeo (todas sus vacas con leche al promedio de las válidas).
    (por[String(f.numero)] ||= {})[f.fecha] = { vacas: f.vacas, vv: f.vacas_v, kgs: f.kg_v, dim: f.dim_prom,
      kg: f.vacas_v ? f.vacas * f.kg_v / f.vacas_v : null };
  });
  const dias = [...new Set((d.rodeo || []).map(f => f.fecha))].sort();
  const totalValidas = {};
  dias.forEach(fecha => {
    let v = 0, vv = 0, kgs = 0, est = 0, dw = 0;
    Object.keys(por).forEach(c => {
      const x = c === 'total' ? null : por[c][fecha];
      if (x) { v += x.vacas; vv += x.vv; kgs += x.kgs; est += x.kg || 0; dw += (x.dim || 0) * x.vacas; }
    });
    por.total[fecha] = { vacas: v, vv, kgs, kg: est, dim: v ? dw / v : null };
    totalValidas[fecha] = vv;
  });
  // Por tramo de DEL: fecha -> banda -> lactancia -> {vacas, kg}
  const delIdx = {};
  (d.del || []).forEach(f => {
    (((delIdx[f.fecha] ||= {})[f.banda] ||= {})[f.lact] = { vacas: f.vacas, vv: f.vacas_v, kg: f.kg_v });
  });
  return { desde: d.desde, hasta: d.hasta, dias, nombres, por, delIdx, bandas: d.bandas || [],
           parciales: prodParciales(dias, totalValidas),
           claves: [...nombres.keys()].sort((a, b) => Number(a) - Number(b)) };
}

function prodAgg(c, lista) {
  const D = prodDatos;
  let v = 0, vv = 0, ks = 0, est = 0, dw = 0, nd = 0;
  lista.forEach(f => {
    const x = D.por[c][f];
    if (x) { v += x.vacas; vv += x.vv; ks += x.kgs; est += x.kg || 0; dw += (x.dim || 0) * x.vacas; nd++; }
  });
  return { vacas: nd ? v / nd : null, kg: nd ? est / nd : null,
           kgv: vv >= PROD_MIN_MUESTRA ? ks / vv : null, dim: v ? dw / v : null };
}

function prodNombre(c) { return c === 'total' ? 'Todo el tambo' : prodDatos.nombres.get(c); }
function prodColor(c) { return c === 'total' ? css('--text-primary') : SERIES[prodDatos.claves.indexOf(c) % SERIES.length]; }

function pintarProd() {
  const D = prodDatos, info = prodEl('prod-info');
  ['prod-r-cuerpo', 'prod-d-cuerpo'].forEach(id => { prodEl(id).hidden = !D.dias.length; });
  if (!D.dias.length) { info.textContent = 'No hay producción registrada en este período.'; return; }
  info.textContent = `Datos hasta el ${valorTarea(D.hasta)}.`;
  if (!prodRSel) prodRSel = new Set(['total', ...D.claves]);
  pintarProdTab(prodTabActual);
}

function pintarProdTab(tab) {
  if (!prodDatos || !prodDatos.dias.length) return;
  const F = tab === 'flujo' ? prodFlujo : prodDatos;        // el flujo tiene sus propios días completos
  const P = F && F.dias.length ? prodPeriodos(F.dias, F.parciales, prodN()) : null;
  prodEl('prod-periodos').textContent = P ? prodTexto(P.A, P.B) : '';
  if (tab === 'rodeo') pintarProdRodeo();
  else if (tab === 'del') pintarProdDel();
  else if (tab === 'flujo' && prodFlujo) pintarProdFlujo();
}

// ---- Pestaña: producción por rodeo ----------------------------------------
function pintarProdRodeo() {
  const D = prodDatos, n = prodN();
  const { A, B } = prodPeriodos(D.dias, D.parciales, n);
  const a = prodAgg('total', A), b = prodAgg('total', B);
  const contra = x => x ? `${x[0].toUpperCase()}${x.slice(1)} que en ${B.length === 1 ? 'el día anterior' : `los ${B.length} días anteriores`}.` : '';
  prodEl('prod-cifras').innerHTML = [
    ['Kg por vaca y día', prodNum(a.kgv, 1), contra(prodPct(a.kgv, b.kgv))],
    ['Vacas con leche por día', prodNum(a.vacas, 0), contra(prodPct(a.vacas, b.vacas))],
    ['Leche estimada por día', a.kg == null ? '—' : `${prodNum(a.kg, 0)} kg`, contra(prodPct(a.kg, b.kg))],
    ['Días en leche, promedio', prodNum(a.dim, 0), contra(prodDelta({ dec: 0 }, a.dim, b.dim))],
  ].map(([h, v, x]) => `<section><h3>${escHtml(h)}</h3><p><b>${escHtml(v)}</b><span>${escHtml(x)}</span></p></section>`).join('');

  const cambios = D.claves.map(c => ({ c, x: prodAgg(c, A), y: prodAgg(c, B) })).filter(z => z.x.kgv != null && z.y.kgv != null)
    .map(z => ({ ...z, dif: z.x.kgv - z.y.kgv })).sort((p, q) => p.dif - q.dif);
  const peor = cambios[0];
  prodEl('prod-aviso').textContent = peor && peor.dif <= -0.05
    ? `El rodeo que más bajó es ${prodNombre(peor.c)}: ${prodNum(-peor.dif, 1)} kg menos por vaca, con ${prodNum(peor.x.dim, 0)} días en leche contra ${prodNum(peor.y.dim, 0)} antes.`
    : cambios.length ? 'Ningún rodeo bajó sus kg por vaca.' : '';

  prodEl('prod-r-chips').innerHTML = ['total', ...D.claves].map(c => `<label><input type="checkbox" data-prod-rod="${escHtml(c)}"${prodRSel.has(c) ? ' checked' : ''}>
      <i style="background:${c === 'total' ? 'var(--text-primary)' : varSerie(D.claves.indexOf(c))}"></i>${escHtml(prodNombre(c))}</label>`).join('');

  const met = prodEl('prod-r-metrica').value;
  const MET = { kg_vaca: ['Kg por vaca y día', 1, 'kg'], vacas: ['Vacas', 0, 'vacas'], kg: ['Kg estimados', 0, 'kg'], dim: ['Días en leche', 0, 'días'] }[met];
  const valor = x => {
    if (!x) return null;
    if (met === 'kg_vaca') return x.vv >= PROD_MIN_VACAS_DIA ? x.kgs / x.vv : null;
    if (met === 'dim') return x.vacas >= PROD_MIN_VACAS_DIA ? x.dim : null;
    return x[met];
  };
  const claves = ['total', ...D.claves].filter(c => prodRSel.has(c));
  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.beginAtZero = met !== 'kg_vaca' && met !== 'dim';
  o.scales.y.title = { display: true, text: MET[0] };
  o.plugins.legend = { display: false };                      // la leyenda son las casillas
  o.plugins.tooltip = { ...o.plugins.tooltip, callbacks: { label: it => ` ${it.dataset.label}: ${prodNum(it.parsed.y, MET[1])} ${MET[2]}` } };
  chartProdRodeo = dibujar('chart-prod-rodeo', chartProdRodeo, { type: 'line', options: o, data: {
    labels: D.dias.map(f => prodDiaCorto(f) + (D.parciales.has(f) ? '*' : '')),
    datasets: claves.map(c => prodSerie(prodNombre(c), D.dias.map(f => valor(D.por[c][f])), prodColor(c),
      c === 'total' ? { borderDash: [6, 4], borderWidth: 2.5, pointRadius: 0 } : {})) } });
  prodEl('prod-r-parciales').textContent = prodIncompletos(D.parciales);

  const dec = (m, x, y) => prodNum(x, m) + prodChico(y == null ? '' : `antes ${prodNum(y, m)}`);
  const fila = c => {
    const x = prodAgg(c, A), y = prodAgg(c, B);
    return { total: c === 'total', celdas: [escHtml(prodNombre(c)), dec(1, x.kgv, y.kgv), prodDelta({ dec: 1 }, x.kgv, y.kgv) || '—',
      dec(0, x.vacas, y.vacas), dec(0, x.dim, y.dim)] };
  };
  prodEl('prod-r-tabla').innerHTML = prodTabla(['Rodeo', 'Kg por vaca y día', 'Cambio en kg', 'Vacas por día', 'Días en leche'], [...D.claves, 'total'].map(fila));
}

// ---- Pestaña: producción por días en leche --------------------------------
function prodDelAgg(lista, lact) {
  const D = prodDatos, out = {};
  D.bandas.forEach(bd => { out[bd] = { vacasDia: 0, vv: 0, kg: 0 }; });
  lista.forEach(f => {
    const dia = D.delIdx[f];
    if (!dia) return;
    Object.keys(dia).forEach(bd => {
      if (!out[bd]) return;
      Object.keys(dia[bd]).forEach(l => {
        if (lact === 0 || Number(l) === lact) {
          out[bd].vacasDia += dia[bd][l].vacas; out[bd].vv += dia[bd][l].vv; out[bd].kg += dia[bd][l].kg;
        }
      });
    });
  });
  return out;
}

function pintarProdDel() {
  const D = prodDatos, n = prodN(), lact = Number(prodEl('prod-d-lact').value);
  const { A, B } = prodPeriodos(D.dias, D.parciales, n);
  const a = prodDelAgg(A, lact), b = prodDelAgg(B, lact);
  const kgv = (x) => x.vv >= PROD_MIN_MUESTRA ? x.kg / x.vv : null;
  const vacasA = D.bandas.map(bd => A.length ? a[bd].vacasDia / A.length : null);
  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.title = { display: true, text: 'Kg por vaca y día' };
  o.scales.x.title = { display: true, text: 'Días en leche' };
  o.scales.y1 = { position: 'right', beginAtZero: true, grid: { drawOnChartArea: false }, border: { display: false },
                  title: { display: true, text: 'Vacas por día' } };
  chartProdDel = dibujar('chart-prod-del', chartProdDel, {
    type: 'bar',
    data: { labels: D.bandas, datasets: [
      { type: 'bar', label: 'Vacas por día', data: vacasA, yAxisID: 'y1', order: 3,
        backgroundColor: SERIES[1] + '55', borderWidth: 0, maxBarThickness: 46 },
      prodSerie(prodUltimos(A), D.bandas.map(bd => kgv(a[bd])), SERIES[0], { type: 'line', order: 1, pointRadius: 3.5 }),
      ...(B.length ? [prodSerie(prodAnteriores(B), D.bandas.map(bd => kgv(b[bd])), SERIES[3], { type: 'line', order: 2, borderDash: [6, 4] })] : []),
    ] },
    options: o,
  });

  const fila = bd => {
    const x = kgv(a[bd]), y = kgv(b[bd]);
    return { celdas: [escHtml(bd), prodNum(x, 1) + prodChico(y == null ? '' : `antes ${prodNum(y, 1)}`), prodDelta({ dec: 1 }, x, y) || '—',
      prodNum(A.length ? a[bd].vacasDia / A.length : null, 0)] };
  };
  prodEl('prod-d-tabla').innerHTML = prodTabla(['Días en leche', 'Kg por vaca y día', 'Cambio en kg', 'Vacas por día'], D.bandas.map(fila));

  // Día por día, un tramo por línea.
  const dato = (f, bd) => {
    const celda = (D.delIdx[f] || {})[bd];
    if (!celda) return null;
    let v = 0, kg = 0;
    Object.keys(celda).forEach(l => { if (lact === 0 || Number(l) === lact) { v += celda[l].vv; kg += celda[l].kg; } });
    return v >= PROD_MIN_VACAS_DIA ? kg / v : null;
  };
  const o2 = baseOpts(true);
  o2.interaction = { mode: 'index', intersect: false };
  o2.scales.y.beginAtZero = false;
  o2.scales.y.title = { display: true, text: 'Kg por vaca y día' };
  chartProdDelDia = dibujar('chart-prod-del-dia', chartProdDelDia, {
    type: 'line',
    data: { labels: D.dias.map(f => prodDiaCorto(f) + (D.parciales.has(f) ? '*' : '')),
            datasets: D.bandas.map((bd, i) => prodSerie(bd + ' días', D.dias.map(f => dato(f, bd)), SERIES[i % SERIES.length],
              { pointRadius: 1.5, borderWidth: 1.8 })) },
    options: o2,
  });
  prodEl('prod-d-parciales').textContent = prodIncompletos(D.parciales);
}

// ---- Pestaña: flujo por días en leche -------------------------------------
function prodFlujoArmar(d) {
  const idx = {}, totalPorDia = {};
  (d.filas || []).forEach(f => { (idx[f.fecha] ||= {})[f.banda] = f; totalPorDia[f.fecha] = (totalPorDia[f.fecha] || 0) + f.ordenos; });
  const dias = Object.keys(idx).sort();
  // Solo las medidas que esta sala registra: una columna entera en NULL no se ofrece.
  const metricas = PROD_FLUJO_METRICAS.filter(m => (d.filas || []).some(f => f[m.k] != null));
  return { desde: d.desde, hasta: d.hasta, dias, idx, bandas: d.bandas || [], metricas,
           parciales: prodParciales(dias, totalPorDia) };
}

// Promedio de la medida en un tramo de DEL durante un período, ponderado por ordeños.
function prodFlujoAgg(lista, bd) {
  const F = prodFlujo, out = { ordenos: 0 }, num = {}, den = {};
  lista.forEach(fe => {
    const r = (F.idx[fe] || {})[bd];
    if (!r) return;
    out.ordenos += r.ordenos;
    F.metricas.forEach(m => { if (r[m.k] != null) { num[m.k] = (num[m.k] || 0) + r[m.k] * r.ordenos; den[m.k] = (den[m.k] || 0) + r.ordenos; } });
  });
  F.metricas.forEach(m => { out[m.k] = out.ordenos >= PROD_MIN_MUESTRA && den[m.k] ? num[m.k] / den[m.k] : null; });
  return out;
}

function pintarProdFlujo() {
  const F = prodFlujo, info = prodEl('prod-f-info');
  if (!F.dias.length || !F.metricas.length) { info.textContent = 'No hay ordeños con días en leche en este período.'; prodEl('prod-f-cuerpo').hidden = true; return; }
  const { A, B } = prodPeriodos(F.dias, F.parciales, prodN());
  info.textContent = '';
  prodEl('prod-f-cuerpo').hidden = false;

  const sel = prodEl('prod-f-metrica');
  if (!sel.options.length) {
    sel.innerHTML = F.metricas.map(m => `<option value="${escHtml(m.k)}">${escHtml(m.t)}</option>`).join('');
    sel.value = (F.metricas.find(m => m.k === prodFMetrica) || F.metricas.find(m => m.k === 'f_prom') || F.metricas[0]).k;
  }
  const m = F.metricas.find(x => x.k === sel.value) || F.metricas[0];
  const a = {}, b = {};
  F.bandas.forEach(bd => { a[bd] = prodFlujoAgg(A, bd); b[bd] = prodFlujoAgg(B, bd); });
  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.beginAtZero = !!m.cero;
  o.scales.y.title = { display: true, text: m.u };
  if (m.dur) o.scales.y.ticks = { callback: v => fmtMinSeg(v) };
  o.scales.x.title = { display: true, text: 'Días en leche' };
  o.plugins.tooltip = { ...o.plugins.tooltip, callbacks: { label: it => ` ${it.dataset.label}: ${rodNum(m, it.parsed.y)} ${m.dur ? '' : m.u}` } };
  chartProdFlujo = dibujar('chart-prod-flujo', chartProdFlujo, {
    type: 'line',
    data: { labels: F.bandas, datasets: [
      prodSerie(prodUltimos(A), F.bandas.map(bd => a[bd][m.k]), SERIES[0], { pointRadius: 3.5 }),
      ...(B.length ? [prodSerie(prodAnteriores(B), F.bandas.map(bd => b[bd][m.k]), SERIES[3], { borderDash: [6, 4] })] : []),
    ] },
    options: o,
  });

  prodEl('prod-f-tabla').innerHTML = prodTabla(['Días en leche', 'Ordeños por día', ...F.metricas.map(mm => mm.t + (mm.u && !mm.dur ? ` (${mm.u})` : ''))],
    F.bandas.map(bd => ({ celdas: [escHtml(bd), prodNum(A.length ? a[bd].ordenos / A.length : null, 0),
      ...F.metricas.map(mm => rodNum(mm, a[bd][mm.k]) + prodChico(prodDelta(mm, a[bd][mm.k], b[bd][mm.k])))] })));
}

async function cargarProdFlujo() {
  clearTimeout(prodFlujoReintento);
  const este = ++prodFlujoPedido, info = prodEl('prod-f-info');
  prodFlujo = null;
  prodEl('prod-f-cuerpo').hidden = true;
  info.textContent = 'Agrupando los flujos por días en leche…';
  try {
    const d = await pedirJSON(`/api/produccion/flujos_del?dias=${prodEl('prod-dias').value}`
      + `&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== prodFlujoPedido) return;
    if (d.no_disponible) { info.textContent = d.mensaje; return; }
    prodEl('prod-f-metrica').innerHTML = '';
    prodFlujo = prodFlujoArmar(d);
    if (!prodFlujo.dias.length) pintarProdFlujo();
    else if (prodTabActual === 'flujo') pintarProdTab('flujo');      // si ya se fue a otra pestaña, se dibuja al volver
  } catch (e) {
    if (este !== prodFlujoPedido) return;
    if (e.calentando) { info.textContent = e.message; prodFlujoReintento = setTimeout(cargarProdFlujo, 4000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
  }
}

// Saca lo que hay en pantalla y descarta lo que esté en camino: es de otro tambo o de otro período.
function olvidarProduccion() {
  [prodReintento, prodFlujoReintento].forEach(clearTimeout);
  prodPedido++; prodFlujoPedido++;
  prodDatos = prodFlujo = null;
  ['prod-r-cuerpo', 'prod-d-cuerpo', 'prod-f-cuerpo'].forEach(id => { const el = prodEl(id); if (el) el.hidden = true; });
  ['prod-info', 'prod-periodos', 'prod-f-info'].forEach(id => { const el = prodEl(id); if (el) el.textContent = ''; });
}

async function cargarProduccion() {
  olvidarProduccion();
  const este = prodPedido, info = prodEl('prod-info');
  info.textContent = 'Leyendo la producción…';
  try {
    const d = await pedirJSON(`/api/produccion/analisis?dias=${prodEl('prod-dias').value}`
      + `&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== prodPedido) return;
    prodDatos = prodArmar(d);
    prodRSel = null;
    pintarProd();
    if (prodTabActual === 'flujo' && prodDatos.dias.length) cargarProdFlujo();
  } catch (e) {
    if (este !== prodPedido) return;
    if (e.calentando) { info.textContent = e.message; prodReintento = setTimeout(cargarProduccion, 4000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
  }
}

function activarTabProd(tab) {
  if (!PROD_TABS[tab]) tab = 'rodeo';
  prodTabActual = tab;
  document.querySelectorAll('#prod-tabs [data-tab]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tab === tab)));
  Object.entries(PROD_TABS).forEach(([k, id]) => { prodEl(id).hidden = k !== tab; });
  // Un gráfico dibujado con su tarjeta oculta queda de 0x0: se dibuja recién cuando se ve.
  pintarProdTab(tab);
  if (tab === 'flujo' && prodDatos?.dias.length && !prodFlujo) cargarProdFlujo();
}

prodEl('prod-tabs')?.addEventListener('click', ev => {
  const btn = ev.target.closest('[data-tab]');
  if (btn) activarTabProd(btn.dataset.tab);
});
prodEl('prod-aplicar')?.addEventListener('click', cargarProduccion);
prodEl('prod-dias')?.addEventListener('change', cargarProduccion);
prodEl('prod-n')?.addEventListener('change', () => { if (prodDatos) { pintarProd(); } });
prodEl('prod-r-metrica')?.addEventListener('change', () => prodDatos && pintarProdRodeo());
prodEl('prod-d-lact')?.addEventListener('change', () => prodDatos && pintarProdDel());
prodEl('prod-f-metrica')?.addEventListener('change', () => { prodFMetrica = prodEl('prod-f-metrica').value; if (prodFlujo) pintarProdFlujo(); });
prodEl('prod-r-chips')?.addEventListener('change', ev => {
  const c = ev.target.dataset.prodRod;
  if (!c || !prodDatos) return;
  if (ev.target.checked) prodRSel.add(c); else prodRSel.delete(c);
  pintarProdRodeo();
});
