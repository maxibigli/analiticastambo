// --- Análisis reproductivo ---------------------------------------------------
let reproReintento = null, reproMetas = null, reproCambios = {};

// Marca de confianza del dato. El objetivo es que nadie tome un número
// orientativo por exacto: va pegada al valor, no escondida en una leyenda.
const CONFIANZA = {
  alta: { icono: '●', texto: 'Dato del estado actual del rodeo, verificado contra DelPro.' },
  media: { icono: '◐', texto: 'Ratio sobre eventos reproductivos incompletos: sirve para tendencia, no como número firme.' },
  sin_datos: { icono: '○', texto: 'No se puede calcular con los datos que hay en la base.' },
};

// Resultados contra los objetivos, en gráficos. Cada indicador con meta se mide por su DISTANCIA A LA META
// (en % de la meta, positivo = del lado bueno, sea un objetivo de "al menos" o de "como máximo"): así indicadores
// con otras unidades se leen en el mismo eje y el cero es siempre la meta.
let reproCharts = [], reproPedido = 0;
function rgDist(it, v) {
  if (v == null || it.meta == null || !it.meta) return null;
  const d = (v - it.meta) / Math.abs(it.meta) * 100;
  return (it.condicion === '<=' || it.condicion === '<') ? -d : d;
}
function rgValor(it, v) {
  if (v == null) return '—';
  return v.toLocaleString('es-AR', { minimumFractionDigits: it.decimales || 0, maximumFractionDigits: it.decimales || 0 })
    + (it.unidad === '%' ? '%' : it.unidad === 'd' ? ' días' : '');
}
function rgOpciones(limite) {
  const o = baseOpts(false);
  o.indexAxis = 'y';
  o.scales.x = { min: -limite, max: limite, border: { display: false },
    grid: { color: c => c.tick.value === 0 ? css('--text-secondary') : css('--grid') },
    ticks: { callback: v => (v > 0 ? '+' : '') + v + '%', stepSize: limite / 2, maxRotation: 0, autoSkip: false } };
  o.scales.y = { grid: { display: false }, border: { display: false }, ticks: { autoSkip: false } };
  return o;
}
function rgLimite(valores, minimo) {
  const m = Math.max(minimo, ...valores.filter(v => v != null).map(Math.abs));
  return Math.min(150, Math.ceil(m / 25) * 25);
}

// Verdadero mientras no se cambie de tambo: lo que llega tarde de otro tambo se descarta.
function mismoTambo() {
  const t = tamboActual;
  return () => t === tamboActual;
}

function pintarRepro(d) {
  const r1 = d.rango1, r2 = d.rango2;
  const nombreReb = h => {
    if (h === 'todos') return 'Todos los rebaños';
    const lista = reproRebanos || [];
    const r = h == null ? lista.find(x => x.es_el_tambo) : lista.find(x => String(x.herd) === String(h));
    return r ? r.nombre : (h == null ? 'Rebaño del tambo' : 'Rebaño ' + h);
  };
  const frase = s => { const t = String(s || ''); return t.charAt(0) + t.slice(1).toLowerCase(); };   // «TASA DE PREÑEZ» → «Tasa de preñez»
  const conMeta = it => it.meta != null && it.meta !== 0;
  const medido = it => it.rango1 != null || it.rango2 != null;
  const todas = (d.secciones || []).map(sec => ({ nombre: frase(sec.seccion), items: sec.subsecciones.flatMap(sub => sub.items) }));
  const sinDato = todas.flatMap(s => s.items.filter(it => !medido(it)).map(it => `${s.nombre}: ${it.label}`));
  const secs = todas.map(s => ({ nombre: s.nombre, items: s.items.filter(medido) })).filter(s => s.items.length);
  const condDe = it => ({ '>=': '≥', '<=': '≤' }[it.condicion] || it.condicion);
  const metaDe = it => conMeta(it) ? `meta ${escHtml(condDe(it))} ${escHtml(rgValor(it, it.meta))}` : 'sin meta cargada';
  reproCharts.forEach(c => c.destroy());
  reproCharts = [];

  const cuenta = (items, n) => {
    const ev = items.filter(it => it['cumple' + n] != null);
    return { si: ev.filter(it => it['cumple' + n] === true).length, de: ev.length };
  };
  // 'bien' cumple; 'atencion' a menos de un 20% de la meta; 'mal' más lejos.
  const nivelDe = (it, n) => {
    const c = it['cumple' + n];
    if (c === true) return 'bien';
    if (c !== false) return '';
    const dd = rgDist(it, it['rango' + n]);
    return dd != null && dd >= -20 ? 'atencion' : 'mal';
  };
  const CHIP = { bien: 'Cumple', atencion: 'Cerca', mal: 'Lejos', '': 'Sin meta' };
  // Variables CSS y no el color suelto: siguen al tema sin volver a dibujar.
  const VAR_NIVEL = { bien: 'var(--good)', atencion: 'var(--warning)', mal: 'var(--critical)', '': 'var(--accent)' };
  const COLOR_NIVEL = { bien: css('--good'), atencion: css('--warning'), mal: css('--critical'), '': css('--accent') };

  // ---- arriba: los dos períodos y lo que está más lejos de la meta ----
  const cifra = (n, r, res) => `<section><h3>Período ${n}</h3><p><b>${res.evaluados ? `${fmt(res.cumplen)} de ${fmt(res.evaluados)}` : 'Sin datos'}</b>
    <span>${res.evaluados ? 'metas cumplidas' : 'para comparar con las metas'}, del ${escHtml(valorTarea(r.desde))} al ${escHtml(valorTarea(r.hasta))}. ${escHtml(nombreReb(r.rebano))}.</span></p></section>`;
  const cifras = `<div class="rcs-cifras">${cifra(1, r1, d.resumen1)}${cifra(2, r2, d.resumen2)}</div>`;

  const lejos = secs.flatMap(s => s.items.filter(it => it.cumple2 === false && rgDist(it, it.rango2) != null).map(it => ({ it, sec: s.nombre })))
    .sort((a, b) => rgDist(a.it, a.it.rango2) - rgDist(b.it, b.it.rango2));
  const lejosHTML = !d.resumen2.evaluados ? '' : `<section class="rend-g rend-ancho"><h3>Lo que está más lejos de la meta</h3>
    ${lejos.length ? `<p class="rend-que">${lejos.length > 6 ? `Los 6 más alejados de ${lejos.length} que no llegan` : 'Los que no llegan'} en el período 2.</p>
    <div class="tabla-scroll" style="max-height:none"><table class="lac-table rcs-tabla"><thead><tr><th>Indicador</th><th>Período 2</th><th>Meta</th><th>Período 1</th></tr></thead><tbody>
    ${lejos.slice(0, 6).map(({ it, sec }) => `<tr><td style="white-space:normal">${escHtml(it.label)}<small>${escHtml(sec)}</small></td>
      <td><span class="rp-e" data-nivel="${nivelDe(it, 2)}">${rgValor(it, it.rango2)}</span></td><td>${escHtml(condDe(it))} ${rgValor(it, it.meta)}</td><td>${rgValor(it, it.rango1)}</td></tr>`).join('')}
    </tbody></table></div>` : '<p class="rend-que">En el período 2 se cumplen todas las metas que se pudieron medir.</p>'}</section>`;

  // Cambio entre los dos períodos, medido en distancia a la meta.
  // «Lact=1, últimos 12 meses» está en varias tasas: sola no dice de cuál es.
  const nombreCon = (it, sec) => /^(Lact[=>]|1er)/.test(it.label) ? `${sec}: ${it.label}` : it.label;
  const cambios = secs.flatMap(s => s.items.map(it => ({ it, nombre: nombreCon(it, s.nombre) }))).map(({ it, nombre }) => ({ it, nombre, a: rgDist(it, it.rango1), b: rgDist(it, it.rango2) }))
    .filter(x => x.a != null && x.b != null).map(x => ({ it: x.it, nombre: x.nombre, delta: x.b - x.a })).sort((x, y) => y.delta - x.delta);

  // ---- las cuatro maneras de ver todos los indicadores ----
  const maxDe = it => {
    const vals = [it.rango1, it.rango2].filter(v => v != null);
    return conMeta(it) ? Math.max(it.meta * 1.5, ...vals.map(v => v * 1.08)) : Math.max(1, ...vals.map(v => v * 1.2));
  };
  const N_SEG = 36;
  const zonaDe = it => x => {
    if (!conMeta(it)) return VAR_NIVEL[''];
    const m = it.meta, alMenos = it.condicion === '>=' || it.condicion === '>';
    if (alMenos) return x >= m ? VAR_NIVEL.bien : x >= m * 0.8 ? VAR_NIVEL.atencion : VAR_NIVEL.mal;
    return x <= m ? VAR_NIVEL.bien : x <= m * 1.2 ? VAR_NIVEL.atencion : VAR_NIVEL.mal;
  };
  const vuBarra = (v, max, color) => {
    let h = '';
    for (let k = 0; k < N_SEG; k++) {
      const x = (k + 0.5) / N_SEG * max;
      h += `<i style="background:${color(x)};opacity:${v != null && x <= v ? 1 : 0.16}"></i>`;
    }
    return `<div class="vu-barra">${h}</div>`;
  };
  const vuFila = it => {
    const max = maxDe(it), zona = zonaDe(it);
    const una = n => `<div class="vu-linea"><span class="vu-tag">Per. ${n}</span>${vuBarra(it['rango' + n], max, zona)}
      <span class="vu-val">${rgValor(it, it['rango' + n])}</span></div>`;
    const marca = conMeta(it) ? `<div class="vu-marca" style="left:calc(54px + (100% - 138px) * ${(it.meta / max).toFixed(4)})" title="Meta"></div>` : '';
    return `<div class="vu-item"><div class="vu-et">${escHtml(it.label)}<small>${metaDe(it)}</small></div>
      <div class="vu-escala">${marca}${una(1)}${una(2)}</div></div>`;
  };
  const cuantas = s => {
    const a = cuenta(s.items, 1), b = cuenta(s.items, 2);
    return a.de || b.de ? `Metas cumplidas: ${a.si} de ${a.de} en el período 1 y ${b.si} de ${b.de} en el período 2.` : 'Sin metas cargadas.';
  };
  const verBarras = () => `<p class="rend-que">Cada barra es la escala del indicador y se enciende hasta el valor: verde cumple la meta, ámbar está a menos
      de un 20%, rojo está más lejos. La raya vertical es la meta.</p>`
    + secs.map(s => `<details class="rend-g rend-cuenta" open style="margin-bottom:12px"><summary>${escHtml(s.nombre)}</summary>
      <p class="rend-que">${cuantas(s)}</p><div class="vu-panel">${s.items.map(vuFila).join('')}</div></details>`).join('');

  const numDe = (it, v) => v == null ? '—' : v.toLocaleString('es-AR', { minimumFractionDigits: it.decimales || 0, maximumFractionDigits: it.decimales || 0 });
  const unidadDe = it => it.unidad === '%' ? '%' : it.unidad === 'd' ? 'días' : '';
  const deltaDe = it => {
    if (it.rango1 == null || it.rango2 == null) return 'Sin dato en uno de los períodos';
    const dif = it.rango2 - it.rango1;
    if (!dif) return 'Igual que en el período 1';
    return `${dif > 0 ? 'Subió' : 'Bajó'} ${it.unidad === '%' ? numDe(it, Math.abs(dif)) + ' puntos' : rgValor(it, Math.abs(dif))} contra el período 1`;
  };
  const porSeccion = (fn, ancho) => secs.map(s => `<h3 class="rp-sec-t">${escHtml(s.nombre)}</h3>
    <div class="tb-grid"${ancho ? ` style="grid-template-columns:repeat(auto-fill,minmax(${ancho}px,1fr))"` : ''}>${s.items.map(fn).join('')}</div>`).join('');
  const tarjeta = it => {
    const n = nivelDe(it, 2), max = maxDe(it), v = it.rango2;
    const pct = v == null ? 0 : Math.max(2, Math.min(100, v / max * 100));
    const marca = conMeta(it) ? `<i style="left:${(it.meta / max * 100).toFixed(1)}%"></i>` : '';
    return `<div class="tb-card" data-nivel="${n}" style="cursor:default"><span class="tb-chip">${CHIP[n]}</span>
      <div class="tb-nom" style="padding-right:76px">${escHtml(it.label)}</div>
      <div class="tb-val">${numDe(it, v)}<small>${unidadDe(it)}</small></div>
      <div class="tb-sub">Período 1: ${rgValor(it, it.rango1)}</div>
      <div class="tb-avance"><span style="width:${pct.toFixed(1)}%"></span>${marca}</div>
      <div class="tb-lims"><span>${metaDe(it)}</span></div>
      <div class="tb-leido">${deltaDe(it)}</div></div>`;
  };
  const polar = (r, deg) => { const a = (deg - 90) * Math.PI / 180; return [50 + r * Math.cos(a), 50 + r * Math.sin(a)]; };
  const arco = (r, d0, d1) => {
    const [x0, y0] = polar(r, d0), [x1, y1] = polar(r, d1);
    return `M${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 ${(d1 - d0) > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };
  const anillo = (r, grosor, v, max, nivel, opacidad) => {
    const f = v == null ? 0 : Math.max(0, Math.min(1, v / max));
    return `<path d="${arco(r, -135, 135)}" class="rd-pista" stroke-width="${grosor}"/>` +
      (f > 0.005 ? `<path d="${arco(r, -135, -135 + 270 * f)}" style="stroke:${VAR_NIVEL[nivel]};opacity:${opacidad}" stroke-width="${grosor}" fill="none" stroke-linecap="round"/>` : '');
  };
  const redondo = it => {
    const max = maxDe(it), n2 = nivelDe(it, 2);
    let tick = '';
    if (conMeta(it)) {
      const g = -135 + 270 * Math.min(1, it.meta / max), [xa, ya] = polar(24, g), [xb, yb] = polar(48, g);
      tick = `<line x1="${xa.toFixed(2)}" y1="${ya.toFixed(2)}" x2="${xb.toFixed(2)}" y2="${yb.toFixed(2)}" class="rd-meta"/>`;
    }
    return `<div class="tb-card" data-nivel="${n2}" style="cursor:default;align-items:center;text-align:center"><span class="tb-chip">${CHIP[n2]}</span>
      <div class="tb-nom" style="align-self:flex-start;text-align:left;padding-right:76px">${escHtml(it.label)}</div>
      <svg viewBox="0 0 100 100" width="150" height="150" style="margin:6px 0 0" role="img" aria-label="Período 2: ${rgValor(it, it.rango2)}. Período 1: ${rgValor(it, it.rango1)}.">
        ${anillo(43, 8, it.rango2, max, n2, 1)}${anillo(31, 5, it.rango1, max, nivelDe(it, 1), .5)}${tick}
        <text x="50" y="53" text-anchor="middle" class="rd-num">${numDe(it, it.rango2)}</text>
        <text x="50" y="62" text-anchor="middle" class="rd-sub">${unidadDe(it)}</text></svg>
      <div class="tb-lims" style="width:100%"><span>${metaDe(it)}</span><span>Período 1: ${rgValor(it, it.rango1)}</span></div></div>`;
  };
  const enLineas = secs.map(s => ({ nombre: s.nombre, items: s.items.filter(conMeta) })).filter(s => s.items.length);
  const verLineas = () => '<p class="rend-que">Cuánto se aparta cada indicador de su meta, en % de la meta. La línea punteada es la meta: arriba cumple, abajo no.</p>'
    + (enLineas.length ? enLineas.map((s, i) => `<section class="rend-g" style="margin-bottom:12px"><h3>${escHtml(s.nombre)}</h3>
      <div class="chart-box" style="height:260px"><canvas id="rp-ln-${i}"></canvas></div></section>`).join('') : '<p class="rend-que">No hay metas cargadas.</p>');
  const dibujarLineas = () => enLineas.forEach((s, i) => {
    const con = s.items;
    const lim = rgLimite(con.flatMap(it => [rgDist(it, it.rango1), rgDist(it, it.rango2)]), 50);
    const o = baseOpts(true);
    o.scales.y = { min: -lim, max: lim, border: { display: false },
      grid: { color: c => c.tick.value === 0 ? css('--text-secondary') : css('--grid') },
      ticks: { callback: v => (v > 0 ? '+' : '') + v + '%' } };
    o.scales.x = { grid: { display: false }, ticks: { autoSkip: false, maxRotation: 60 } };
    o.plugins.tooltip = { callbacks: { label: c => {
      if (c.datasetIndex > 1) return null;
      const it = con[c.dataIndex], n = c.datasetIndex + 1;
      return `Período ${n}: ${rgValor(it, it['rango' + n])} (meta ${condDe(it)} ${rgValor(it, it.meta)})`;
    } } };
    o.plugins.legend = { labels: { boxWidth: 12, boxHeight: 12, filter: l => l.datasetIndex < 2 } };
    reproCharts.push(new Chart(document.getElementById('rp-ln-' + i), { type: 'line', data: { labels: con.map(it => it.label), datasets: [
      { label: 'Período 1', data: con.map(it => rgDist(it, it.rango1)), borderColor: SERIES[1], backgroundColor: SERIES[1],
        borderWidth: 2, tension: 0, pointRadius: 4, spanGaps: true },
      { label: 'Período 2', data: con.map(it => rgDist(it, it.rango2)), borderColor: SERIES[0], backgroundColor: SERIES[0],
        borderWidth: 3, tension: 0, pointRadius: 5, spanGaps: true, pointBackgroundColor: con.map(it => COLOR_NIVEL[nivelDe(it, 2)]) },
      { label: 'Meta', data: con.map(() => 0), borderColor: css('--text-secondary'), borderDash: [5, 4], borderWidth: 1.5, pointRadius: 0 },
    ] }, options: o }));
  });

  const VISTAS = { vu: ['Barras', verBarras], tarj: ['Tarjetas', () => porSeccion(tarjeta)],
    red: ['Redondos', () => '<p class="rend-que">El anillo de afuera es el período 2, el de adentro el período 1 y la raya, la meta. El color es el estado contra la meta.</p>' + porSeccion(redondo, 210)],
    lin: ['Líneas', verLineas] };
  const guardada = localStorage.getItem('repro_vista'), modo = Object.hasOwn(VISTAS, guardada || '') ? guardada : 'vu';
  const cambiosHTML = !cambios.length ? '' : `<section class="rend-g rend-ancho"><h3>Cómo cambió cada indicador contra su meta</h3>
    <p class="rend-que">Hacia la derecha, en el período 2 está mejor que en el período 1; hacia la izquierda, peor.${cambios.some(c => Math.abs(c.delta) > 150) ? ' Los cambios de más de 150% se cortan en el borde.' : ''}</p>
    <div class="chart-box" style="height:${Math.max(120, 34 + cambios.length * 26)}px"><canvas id="rp-ch-cambio"></canvas></div></section>`;
  document.getElementById('repro-tabla').innerHTML = !secs.length
    ? cifras + '<p class="rend-que">No hay datos para medir ningún indicador en estos períodos.</p>'
    : `${cifras}<div class="rend-grilla">${lejosHTML}${cambiosHTML}</div>
    <h2 class="tb-tramo">Todos los indicadores</h2>
    <div class="lac-segment" role="group" aria-label="Cómo ver los indicadores" style="margin-bottom:12px">${Object.entries(VISTAS).map(([k, [t]]) =>
      `<button type="button" class="lac-segment__item" data-rv="${k}" aria-pressed="${k === modo}">${t}</button>`).join('')}</div>
    ${VISTAS[modo][1]()}`
    + (sinDato.length ? `<p class="rend-que" style="margin-top:12px">Sin dato para medir: ${escHtml(sinDato.join('; '))}.</p>` : '');

  if (secs.length && cambios.length) {
    const oc = rgOpciones(rgLimite(cambios.map(c => c.delta), 25));
    oc.plugins.tooltip = { callbacks: { label: c => {
      const { it } = cambios[c.dataIndex];
      return `De ${rgValor(it, it.rango1)} a ${rgValor(it, it.rango2)} (meta ${condDe(it)} ${rgValor(it, it.meta)})`;
    } } };
    reproCharts.push(new Chart(document.getElementById('rp-ch-cambio'), { type: 'bar', data: { labels: cambios.map(c => c.nombre), datasets: [
      { data: cambios.map(c => c.delta), backgroundColor: cambios.map(c => c.delta >= 0 ? css('--good') : css('--critical')),
        borderWidth: 0, maxBarThickness: 16, borderRadius: 3 }] }, options: oc }));
  }
  if (modo === 'lin') dibujarLineas();
  document.querySelectorAll('#repro-tabla [data-rv]').forEach(b => { b.onclick = () => {
    try { localStorage.setItem('repro_vista', b.dataset.rv); } catch (e) { /* modo privado, etc. */ }
    const y = window.scrollY;
    pintarRepro(d);
    window.scrollTo(0, y);
  }; });
  document.getElementById('repro-info').textContent =
    `Ciclo de celo de ${d.ciclo_dias} días y espera voluntaria de ${d.espera_voluntaria_dias} días.`;
}

// La base puede tener más de un rebaño: cada período elige el suyo. La lista es de cada tambo.
let reproRebanos = null;

async function cargarRebanos() {
  if (reproRebanos) return;
  const vigente = mismoTambo();
  let lista;
  try {
    lista = (await pedirJSON('/api/reproduccion/rebanos?tambo=' + encodeURIComponent(tamboActual))).rebanos || [];
  } catch (e) { return; }      // sin lista el servidor usa el rebaño del tambo; se vuelve a pedir la próxima vez
  if (!vigente()) return;
  reproRebanos = lista;
  const porDefecto = (reproRebanos.find(r => r.es_el_tambo) || {}).herd;
  ['repro-r1', 'repro-r2'].forEach(id => {
    const sel = document.getElementById(id);
    if (sel.options.length) return;
    sel.innerHTML = reproRebanos.map(r =>
      `<option value="${escHtml(r.herd)}"${r.herd === porDefecto ? ' selected' : ''}>` +
      `${escHtml(r.nombre)} (${fmt(r.animales)})</option>`).join('');
  });
}

// Al cambiar de tambo: nada del anterior queda a la vista en ninguna pestaña, tampoco sus rebaños.
function olvidarRepro() {
  [reproReintento, prenReintento, perfReintento, psReintento, bjReintento, tpReintento, ithReintento, gsReintento, proyReintento].forEach(clearTimeout);
  reproPedido++; prenPedido++; perfPedido++; psPedido++; bjPedido++; tpPedido++; ithPedido++; gsPedido++; proyPedido++;
  reproRebanos = null;
  ['pren-cuerpo', 'perf-cuerpo', 'ps-cuerpo', 'bj-cuerpo', 'tp-cuerpo', 'tp-ith', 'ith-cuerpo', 'gs-cuerpo', 'proy-cuerpo'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.hidden = true;
  });
  prenDatos = perfDatos = psDatos = bjDatos = tpDatos = gsDatos = proyDatos = null;
  reproCharts = [];
  chartPreneces = chartTasaPrenez = chartIthServ = chartIth = ithDe = chartPsProy = bjChartMes = bjChartEdad = bjChartMotivo = null;
  chartGsMes = chartGsDist = chartPerfCurva = chartPerfPers = chartPerfDist = chartPerfConc = chartPerfPartes = null;
  chartProyLact = chartProyProd = chartProyMov = null;
  document.querySelectorAll('#page-repro canvas').forEach(c => Chart.getChart(c)?.destroy());
  ['repro-r1', 'repro-r2', 'pren-rebano', 'perf-rebano', 'ps-rebano', 'bj-rebano', 'tp-rebano', 'gs-rebano',
   'repro-tabla', 'repro-info', 'pren-cifras', 'pren-tabla', 'pren-aviso', 'pren-info', 'perf-cifras', 'perf-aviso', 'perf-tabla', 'perf-dist-tabla', 'perf-info',
   'ps-cifras', 'ps-aviso', 'ps-info', 'ps-tabla-vo', 'ps-tabla-secados', 'ps-tabla-partos', 'ps-tabla-secas', 'ps-tabla-corregir', 'bj-cifras', 'bj-aviso', 'bj-tabla', 'bj-info',
   'tp-cifras', 'tp-aviso', 'tp-tabla', 'tp-info', 'ith-resumen', 'ith-aviso', 'ith-tabla', 'gs-cifras', 'gs-aviso', 'gs-tabla', 'gs-info',
   'proy-cifras', 'proy-aviso', 'proy-alerta', 'proy-tabla', 'proy-info'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = '';
  });
  globalThis.inseminacion?.olvidar();
  globalThis.reporteRepro?.olvidar();
}

async function cargarRepro() {
  clearTimeout(reproReintento);
  const este = ++reproPedido;
  const info = document.getElementById('repro-info');
  info.textContent = 'Evaluando…';
  await cargarRebanos();
  if (este !== reproPedido) return;
  const hoy = new Date(), a = hoy.getFullYear();
  const g = (id, def) => { const e = document.getElementById(id); if (!e.value) e.value = def; return e.value; };
  const d1 = g('repro-d1', `${a - 1}-01-01`), h1 = g('repro-h1', `${a - 1}-12-31`);
  const d2 = g('repro-d2', `${a}-01-01`), h2 = g('repro-h2', hoyISO());
  const r1 = document.getElementById('repro-r1').value;
  const r2 = document.getElementById('repro-r2').value;
  try {
    const d = await pedirJSON(`/api/reproduccion/resultados?desde1=${d1}&hasta1=${h1}` +
      `&desde2=${d2}&hasta2=${h2}&rebano1=${encodeURIComponent(r1)}&rebano2=${encodeURIComponent(r2)}` +
      `&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== reproPedido) return;
    pintarRepro(d);
  } catch (e) {
    if (este !== reproPedido) return;
    if (e.calentando) { info.textContent = e.message; reproReintento = setTimeout(cargarRepro, 4000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
  }
}

function pintarMetas() {
  let filas = '', sec = null, sub = null;
  reproMetas.forEach(m => {
    if (m.seccion !== sec) { sec = m.seccion; sub = null; filas += `<tr class="repro-sec"><td colspan="4">${sec}</td></tr>`; }
    if (m.subseccion !== sub) { sub = m.subseccion; if (sub) filas += `<tr class="repro-sub"><td colspan="4">${sub}</td></tr>`; }
    const c = CONFIANZA[m.confianza] || CONFIANZA.media;
    const opciones = (reproCondiciones || ['>=', '<=', '>', '<'])
      .map(o => `<option value="${o}"${o === m.condicion ? ' selected' : ''}>${o}</option>`).join('');
    filas += `<tr><td style="padding-left:22px" title="${c.texto}">${m.label} <span class="aviso">${c.icono}</span></td>` +
      `<td class="num"><input type="number" step="any" class="repro-meta" data-clave="${m.clave}" ` +
      `value="${m.meta == null ? '' : m.meta}" style="padding:5px 7px;width:90px;text-align:right"></td>` +
      `<td><select class="repro-cond" data-clave="${m.clave}" style="padding:5px 7px">${opciones}</select></td>` +
      `<td class="aviso">${m.unidad === '%' ? '%' : (m.unidad === 'd' ? 'días' : '')}</td></tr>`;
  });
  document.getElementById('repro-metas-tabla').innerHTML = `<table class="lac-table">
    <thead><tr><th>Sección / Ítem</th><th class="num">Meta</th><th>Condición</th><th>Unidad</th></tr></thead>
    <tbody>${filas}</tbody></table>`;
  document.querySelectorAll('.repro-meta, .repro-cond').forEach(el =>
    el.addEventListener('change', () => {
      const clave = el.dataset.clave;
      const e = reproCambios[clave] = reproCambios[clave] || {};
      if (el.classList.contains('repro-meta')) e.meta = el.value;
      else e.condicion = el.value;
      document.getElementById('repro-metas-info').textContent =
        `${Object.keys(reproCambios).length} indicador(es) con cambios sin guardar.`;
    }));
}

let reproCondiciones = null;

async function cargarMetas() {
  const info = document.getElementById('repro-metas-info');
  info.textContent = 'Cargando objetivos…';
  try {
    const d = await pedirJSON('/api/reproduccion/metas');
    reproMetas = d.metas; reproCondiciones = d.condiciones; reproCambios = {};
    pintarMetas();
    info.textContent = `${reproMetas.length} indicadores.`;
  } catch (e) {
    info.textContent = 'Error: ' + e.message;
  }
}

document.getElementById('repro-aplicar').addEventListener('click', cargarRepro);
document.getElementById('repro-metas-revertir').addEventListener('click', cargarMetas);
document.getElementById('repro-metas-guardar').addEventListener('click', async () => {
  const info = document.getElementById('repro-metas-info');
  if (!Object.keys(reproCambios).length) { info.textContent = 'No hay cambios para guardar.'; return; }
  info.textContent = 'Guardando…';
  try {
    const d = await pedirJSON('/api/reproduccion/metas', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cambios: reproCambios }),
    });
    reproMetas = d.metas; reproCambios = {};
    pintarMetas();
    info.textContent = `Guardado. ${d.guardados} indicador(es) actualizado(s).`;
    // Los resultados dependen de las metas: se recalculan al volver a la pestaña.
    document.getElementById('repro-tabla').innerHTML = '';
  } catch (e) {
    info.textContent = 'Error al guardar: ' + e.message;
  }
});
// --- Indicadores de preñez ---------------------------------------------------
let chartPreneces = null, prenDatos = null, prenDim = 'deo', prenReintento = null, prenPedido = 0;

const PREN_SERIES = {
  l1: { label: 'Primera lactancia', color: 0 },
  l2: { label: 'Segunda y más', color: 1 },
  vaquillonas: { label: 'Vaquillonas', color: 6 },
};

function pintarPreneces() {
  if (!prenDatos) return;
  const porDias = prenDim === 'deo';
  const vista = prenDatos[prenDim];
  const filas = vista.filas || [], series = vista.series || [], t = vista.totales || {};
  const pct = v => v == null ? '—' : fmt(v) + '%';
  const nombre = f => f.tramo === 'sin dato' ? 'Sin dato' : porDias ? f.tramo : etiquetaMes(f.tramo);

  // ---- arriba: cuántas y qué tan temprano ----
  const temprano = (prenDatos.deo.filas || []).find(f => f.tramo === '0-100') || {};
  const cifra = (titulo, valor, texto) => `<section><h3>${titulo}</h3><p><b>${valor}</b><span>${texto}</span></p></section>`;
  document.getElementById('pren-cifras').innerHTML = cifra('Preñeces', fmt(t.total || 0),
    `${escHtml(vista.tipo_label)}, concebidas del ${escHtml(valorTarea(prenDatos.desde))} al ${escHtml(valorTarea(prenDatos.hasta))}.`)
    + series.map(s => s === 'vaquillonas'
      ? cifra(PREN_SERIES[s].label, fmt(t[s] || 0), 'preñeces en el período.')
      : cifra(PREN_SERIES[s].label, t[s] ? pct(temprano['pct_' + s] ?? 0) : '—',
        t[s] ? `de sus ${fmt(t[s])} preñeces fueron antes de los 101 días en ordeñe.` : 'Sin preñeces en el período.')).join('');

  // ---- lo que hay que saber para leerlo ----
  // Sin el parto que abrió la lactancia no hay días en ordeñe; una vaquillona todavía no parió, así que nunca los tiene.
  const sinDato = filas.find(f => f.tramo === 'sin dato') || {};
  const avisos = [], sinParto = (sinDato.l1 || 0) + (sinDato.l2 || 0);
  const soloVaquillonas = porDias && series.length === 1 && series[0] === 'vaquillonas';
  if (porDias && t.vaquillonas) avisos.push(soloVaquillonas
    ? 'Las vaquillonas todavía no parieron: no tienen días en ordeñe. Miralas por mes.'
    : `Las ${fmt(t.vaquillonas)} preñeces de vaquillonas van en «Sin dato»: todavía no parieron, no tienen días en ordeñe.`);
  if (porDias && sinParto) avisos.push(`De ${fmt(sinParto)} preñeces de vacas no está cargado el parto: van en «Sin dato».`);
  if (prenDatos.hasta > menosDias(hoyISO(), 60))
    avisos.push('Las preñeces de los últimos dos meses están incompletas: se suman cuando se carga el chequeo positivo.');
  document.getElementById('pren-aviso').innerHTML = avisos.map(a => `<p class="rend-que">${escHtml(a)}</p>`).join('');
  document.getElementById('pren-info').textContent = '';
  document.getElementById('pren-cuerpo').hidden = false;      // a la vista antes de dibujar: oculto, el gráfico queda en 0

  const hay = !!t.total && !soloVaquillonas;
  document.getElementById('pren-detalle').hidden = !hay;
  document.getElementById('pren-titulo').textContent = porDias ? 'A cuántos días en ordeñe quedaron preñadas' : 'En qué mes quedaron preñadas';
  chartPreneces?.destroy();
  chartPreneces = null;
  document.getElementById('pren-tabla').innerHTML = '';
  if (!hay) {
    if (!t.total) document.getElementById('pren-info').textContent = 'No hay preñeces confirmadas en este período.';
    return;
  }

  const opts = baseOpts(true);
  opts.interaction = { mode: 'index', intersect: false };
  opts.scales.y.beginAtZero = true;
  opts.scales.y.title = { display: true, text: '% de sus preñeces' };
  opts.scales.x.title = { display: porDias, text: 'Días en ordeñe' };
  opts.scales.y1 = {
    position: 'right', beginAtZero: true, max: 100,
    grid: { drawOnChartArea: false }, border: { display: false },
    title: { display: true, text: '% acumulado' },
  };
  opts.plugins.tooltip = { callbacks: { label: c => {
    const f = filas[c.dataIndex], s = series[c.datasetIndex];
    return s ? `${PREN_SERIES[s].label}: ${pct(f['pct_' + s])} (${fmt(f[s])})` : `Acumulado: ${pct(f.acumulado)}`;
  } } };
  chartPreneces = dibujar('chart-preneces', null, { type: 'bar', options: opts, data: { labels: filas.map(nombre), datasets: [
    ...series.map(s => ({ type: 'bar', label: PREN_SERIES[s].label, data: filas.map(f => f['pct_' + s]),
      backgroundColor: SERIES[PREN_SERIES[s].color], borderWidth: 0, maxBarThickness: 34, borderRadius: 3 })),
    { type: 'line', label: 'Acumulado de todas', yAxisID: 'y1', data: filas.map(f => f.acumulado),
      borderColor: css('--text-secondary'), backgroundColor: css('--text-secondary'), borderWidth: 2, pointRadius: 3, tension: 0 },
  ] } });

  document.getElementById('pren-tabla').innerHTML = `<table class="lac-table rcs-tabla">
    <thead><tr><th>${porDias ? 'Días en ordeñe' : 'Mes'}</th>${series.map(s => `<th>${PREN_SERIES[s].label}</th>`).join('')}
    <th>Todas</th><th>Acumulado</th></tr></thead>
    <tbody>${filas.map(f => `<tr><td>${escHtml(nombre(f))}</td>${series.map(s => `<td>${fmt(f[s])}<small>${pct(f['pct_' + s])}</small></td>`).join('')}
      <td>${fmt(f.total)}<small>${pct(f.pct_total)}</small></td><td>${pct(f.acumulado)}</td></tr>`).join('')}
    <tr class="total"><td>Total</td>${series.map(s => `<td>${fmt(t[s])}<small>${pct(t['pct_' + s])} de todas</small></td>`).join('')}
      <td>${fmt(t.total)}</td><td></td></tr></tbody></table>`;
}

async function cargarPreneces() {
  clearTimeout(prenReintento);
  const este = ++prenPedido;
  const info = document.getElementById('pren-info');
  prenDatos = null;                                          // lo de los filtros anteriores no queda al lado de los nuevos
  document.getElementById('pren-cuerpo').hidden = true;
  info.textContent = 'Calculando…';
  await cargarRebanos();
  if (este !== prenPedido) return;
  const sel = document.getElementById('pren-rebano');
  if (!sel.options.length && reproRebanos) {
    const def = (reproRebanos.find(r => r.es_el_tambo) || {}).herd;
    sel.innerHTML = reproRebanos.map(r =>
      `<option value="${escHtml(r.herd)}"${r.herd === def ? ' selected' : ''}>${escHtml(r.nombre)}</option>`).join('');
  }
  const g = (id, def) => { const e = document.getElementById(id); if (!e.value) e.value = def; return e.value; };
  const hasta = g('pren-hasta', hoyISO());
  const desde = g('pren-desde', menosDias(hasta, 365));
  const tipo = document.getElementById('pren-tipo').value;
  try {
    const d = await pedirJSON(`/api/reproduccion/preneces?desde=${desde}&hasta=${hasta}` +
      `&tipo=${tipo}&rebano=${encodeURIComponent(sel.value)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== prenPedido) return;
    prenDatos = d;
    pintarPreneces();
  } catch (e) {
    if (este !== prenPedido) return;
    if (e.calentando) { info.textContent = e.message; prenReintento = setTimeout(cargarPreneces, 4000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
  }
}
document.getElementById('pren-aplicar').addEventListener('click', cargarPreneces);
document.getElementById('pren-tipo').addEventListener('change', cargarPreneces);
document.getElementById('pren-rebano').addEventListener('change', cargarPreneces);
document.getElementById('pren-dim').addEventListener('click', ev => {
  const btn = ev.target.closest('[data-dim]');
  if (!btn || btn.dataset.dim === prenDim) return;
  prenDim = btn.dataset.dim;
  document.querySelectorAll('#pren-dim [data-dim]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.dim === prenDim)));
  pintarPreneces();   // las dos vistas vienen juntas: no vuelve a consultar
});

