// ---------------------------------------------------------------------------
// Tablero del mixer. Todo viene del proveedor de alimentación del tambo
// (`/api/alimentacion/tablero`); no toca la base DelPro. Las tarjetas y el
// puntaje los calcula el mixer, y se rotulan como suyos.
// ---------------------------------------------------------------------------
let tmDatos = null, chartTmViajes = null, chartTmOperarios = null;

// Triángulo ⚠ con la cantidad de alertas de cada día, arriba del gráfico de viajes (como en el portal del mixer).
// Se activa por gráfico con `plugins.alertasViajes = { valores: [...] }`, uno por punto.
// Si entre un día y el siguiente no entra la etiqueta «⚠ 12» (en el celular), van solo los números, con un único ⚠ al
// principio; y si ni los números entran seguidos, en dos renglones alternados.
function dibujarAlertas(chart) {
  const op = chart.config.options.plugins?.alertasViajes;
  if (!op) return;
  const { ctx, chartArea } = chart;
  const puntos = chart.getDatasetMeta(0).data;
  const dias = op.valores.map((n, i) => ({ n, i, p: puntos[i] })).filter(d => d.n && d.p);
  if (!dias.length) return;
  const letra = css('--lac-font-body') || 'system-ui, sans-serif';
  const paso = puntos.length > 1 ? (puntos[puntos.length - 1].x - puntos[0].x) / (puntos.length - 1) : Infinity;
  ctx.save();
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.font = `600 11px ${letra}`;
  const etiquetas = dias.map(d => ({ ...d, txt: `⚠ ${d.n}`, w: ctx.measureText(`⚠ ${d.n}`).width + 12 }));
  if (Math.max(...etiquetas.map(d => d.w)) + 1 <= paso) {
    etiquetas.forEach(({ txt, w, p }) => {
      const x = p.x, y = chartArea.top - 16;
      ctx.beginPath();
      ctx.roundRect(x - w / 2, y - 10, w, 20, 10);
      ctx.fillStyle = css('--surface-1');
      ctx.fill();
      ctx.strokeStyle = css('--warning');
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.fillStyle = css('--text-primary');
      ctx.fillText(txt, x, y);
    });
  } else {
    ctx.font = `700 10px ${letra}`;
    const nums = dias.map(d => ({ ...d, txt: String(d.n), w: ctx.measureText(String(d.n)).width }));
    const alternados = nums.some((d, k) => k && d.p.x - nums[k - 1].p.x < (d.w + nums[k - 1].w) / 2 + 3);
    ctx.fillStyle = css('--text-primary');
    nums.forEach(({ txt, i, p }) => ctx.fillText(txt, p.x, chartArea.top - (alternados && i % 2 === 0 ? 21 : 9)));
    ctx.font = `700 12px ${letra}`;
    ctx.fillStyle = css('--warning');
    ctx.fillText('⚠', puntos[0].x - Math.max(...nums.map(d => d.w)) / 2 - 9, chartArea.top - (alternados ? 15 : 9));
  }
  ctx.restore();
}
Chart.register({ id: 'alertasViajes', afterDraw: dibujarAlertas });

function pintarTableroMixer() {
  const d = tmDatos;
  const kpis = document.getElementById('tm-kpis'), info = document.getElementById('tm-info');
  const avisos = document.getElementById('tm-avisos');
  if (chartTmViajes) { chartTmViajes.destroy(); chartTmViajes = null; }
  if (chartTmOperarios) { chartTmOperarios.destroy(); chartTmOperarios = null; }
  document.getElementById('tm-tabla-operarios').innerHTML = '';
  if (!d.disponible) {
    kpis.innerHTML = '';
    avisos.innerHTML = `<div class="aviso">${escHtml(d.mensaje || 'Este tablero no está disponible.')}</div>`;
    info.textContent = '';
    return;
  }
  info.textContent = `Datos de ${d.proveedor}. Se guardan unos minutos: «Actualizar» los vuelve a pedir.`;
  avisos.innerHTML = (d.avisos || []).map(a =>
    `<div class="alerta-caja" style="margin-top:6px"><b>⚠ No se pudo leer una parte del tablero.</b>
      <div style="margin-top:4px">${escHtml(a)}</div></div>`).join('');

  const k = d.kpis;
  const dec = v => v == null ? '—' : Number(v).toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  kpis.innerHTML = !k ? '' : [
    ['Vacas en ordeñe', k.vacas == null ? '—' : fmt(k.vacas), `según ${escHtml(d.proveedor)}`],
    ['Producción individual', dec(k.leche_vaca), 'kg de leche por vaca y día'],
    ['Consumo MS', dec(k.ms_vaca), 'kg de MS por vaca y día'],
    ['Conversión', dec(k.conversion), 'kg de leche por kg de MS'],
  ].map(([l, v, sub]) => `<div class="tile"><div class="label">${l}</div>` +
    `<div class="value">${v}</div><div class="label">${sub}</div></div>`).join('');

  const v = d.viajes || [];
  if (v.length) {
    const etiqueta = f => f.slice(8, 10) + '/' + f.slice(5, 7);
    const alertas = v.map(x => x.alertas);
    const serie = (label, clave, color, extra) => Object.assign({
      label, data: v.map(x => x[clave]), borderColor: color, backgroundColor: color,
      tension: 0.15, pointRadius: 2, borderWidth: 2.5, fill: false }, extra || {});
    chartTmViajes = dibujar('chart-tm-viajes', chartTmViajes, {
      type: 'line',
      data: { labels: v.map(x => etiqueta(x.fecha)), datasets: [
        serie('Teórica', 'teorica', SERIES[4], { borderDash: [6, 4] }),
        serie('Carga real', 'carga_real', SERIES[3]),
        serie('Descarga real', 'descarga_real', SERIES[0]),
      ] },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        layout: { padding: { top: alertas.some(n => n) ? 30 : 0 } },
        plugins: {
          legend: { position: 'bottom' },
          alertasViajes: alertas.some(n => n) ? { valores: alertas } : null,
          tooltip: { callbacks: {
            label: c => `${c.dataset.label}: ${fmt(Math.round(c.parsed.y))} kg`,
            afterBody: it => alertas[it[0].dataIndex] ? [`⚠ ${alertas[it[0].dataIndex]} alertas ese día`] : [] } },
        },
        scales: { y: { beginAtZero: true, ticks: { callback: n => fmt(n) } } },
      },
    });
  }

  const o = d.operarios;
  if (o) {
    const p = o.porcentajes || {};
    chartTmOperarios = dibujar('chart-tm-operarios', chartTmOperarios, {
      type: 'doughnut',
      data: { labels: ['Bien', 'Regular', 'Mal'], datasets: [{
        data: [p.bien || 0, p.regular || 0, p.mal || 0],
        backgroundColor: [css('--good'), css('--warning'), css('--critical')],
        borderColor: css('--surface-1'), borderWidth: 2 }] },
      options: { responsive: true, maintainAspectRatio: false, cutout: '68%',
        plugins: {
          legend: { position: 'bottom', labels: { boxWidth: 12, boxHeight: 12 } },
          tooltip: { callbacks: { label: c => `${c.label}: ${c.parsed.toLocaleString('es-AR')} %` } },
          centro: { valor: o.puntaje == null ? '—' : dec(o.puntaje), etiqueta: 'puntaje' } } },
    });
    // De mayor a menor puntaje, como el portal del mixer (la tabla guarda su orden en el contenedor).
    document.getElementById('tm-tabla-operarios')._tabla = { orden: 'puntaje', asc: false, filtros: {} };
    tablaInteractiva('tm-tabla-operarios', [
      { clave: 'nombre', titulo: 'Operario', tipo: 'texto' },
      { clave: 'puntaje', titulo: 'Puntaje', tipo: 'num', fmt: x => x == null ? '—' : `<b>${dec(x)}</b>` },
      { clave: 'cargas', titulo: 'Cargas', tipo: 'num' },
      { clave: 'descargas', titulo: 'Descargas', tipo: 'num' },
    ], o.lista || [], { orden: 'puntaje' });
  }
}

// ---- Entrega de comida contra producción, por rodeo (/api/alimentacion/entrega-vs-produccion) -------------------
let evDatos = null, chartEv = null;
const EV_ATRASO_MIN = 60;      // el mismo corte del Tablero: 60 minutos o más de atraso es «tarde»
const EV_ANCHO_ANGOSTO = 600;   // por debajo, el gráfico se arma para el celular (ver graficarEntrega)

function evEsAngosto(ancho) {
  return ancho > 0 && ancho < EV_ANCHO_ANGOSTO;
}

function pintarEntregaVsProduccion() {
  const d = evDatos, sel = document.getElementById('ev-rodeo');
  const avisos = document.getElementById('ev-avisos'), info = document.getElementById('ev-info');
  if (chartEv) { chartEv.destroy(); chartEv = null; }
  document.getElementById('ev-tabla').innerHTML = '';
  if (!d || !d.disponible) {
    avisos.innerHTML = d && d.mensaje ? `<div class="aviso">${escHtml(d.mensaje)}</div>` : '';
    sel.innerHTML = ''; info.textContent = '';
    return;
  }
  const rodeos = d.rodeos || [];
  const previo = sel.value;
  sel.innerHTML = rodeos.map(r => `<option value="${escHtml(r.rodeo)}">${escHtml(r.rodeo)}</option>`).join('');
  // Queda el que ya estaba elegido; si no hay, el primero con leche al lado. Uno sin grupo asignado en Conciliación muestra
  // solo la entrega, y cuando era el primero de la lista el gráfico parecía no haber cargado.
  const r = rodeos.find(x => x.rodeo === previo) || rodeos.find(x => x.con_leche) || rodeos[0];
  if (r) sel.value = r.rodeo;
  avisos.innerHTML = (d.avisos || []).map(a =>
    `<div class="alerta-caja" style="margin-top:6px"><b>⚠ Falta una parte.</b><div style="margin-top:4px">${escHtml(a)}</div></div>`).join('');
  if (!r) { info.textContent = 'Sin entregas en el período.'; return; }
  const v = d.ventana || {};
  info.textContent = `${v.desde ? v.desde.slice(8, 10) + '/' + v.desde.slice(5, 7) : ''} al ` +
    `${v.hasta ? v.hasta.slice(8, 10) + '/' + v.hasta.slice(5, 7) : ''}` +
    (r.habitual != null ? ` · primera comida habitual de este rodeo: ${opHora(r.habitual)}` : '') +
    (r.con_leche ? '' : ' · este rodeo no tiene un grupo de DelPro asignado en Conciliación: se muestra solo la entrega');

  const dias = r.dias || [];
  graficarEntrega(dias);
  document.getElementById('ev-tabla')._tabla = { orden: 'fecha', asc: false, filtros: {} };
  tablaInteractiva('ev-tabla', [
    { clave: 'fecha', titulo: 'Día', tipo: 'texto', fmt: x => escHtml(opDia(x)) },
    { clave: 'leche_vaca', titulo: 'Leche/vaca', tipo: 'num', fmt: x => x == null ? '—' : x.toLocaleString('es-AR', { maximumFractionDigits: 1 }) },
    { clave: 'vacas', titulo: 'Vacas', tipo: 'num', fmt: x => x == null ? '—' : fmt(x) },
    { clave: 'cumplimiento', titulo: 'Cumplimiento', tipo: 'num', fmt: x => x == null ? '—' : x.toLocaleString('es-AR', { maximumFractionDigits: 1 }) + ' %' },
    { clave: 'kg_real', titulo: 'Kg entregados', tipo: 'num', fmt: (x, f) => `${fmt(Math.round(x))} / ${fmt(Math.round(f.kg_teorico))}` },
    { clave: 'primera', titulo: 'Primera comida', tipo: 'num', fmt: x => x == null ? '<span class="aviso">no comió</span>' : `<b>${opHora(x)}</b>` },
    { clave: 'atraso', titulo: 'Atraso', tipo: 'num', fmt: x => {
        if (x == null) return '—';
        if (x >= EV_ATRASO_MIN) return `<span class="chip rojo">+${x} min</span>`;
        if (x >= 30) return `<span class="chip ambar">+${x} min</span>`;
        return x > 0 ? `+${x} min` : `${x} min`;
      } },
    { clave: 'alertas', titulo: 'Alertas', tipo: 'num', fmt: x => x ? `<b>${x}</b>` : '0' },
  ], dias, { orden: 'fecha' });
}

function graficarEntrega(dias) {
  const tarde = x => x.atraso != null && x.atraso >= EV_ATRASO_MIN;
  const alertas = dias.map(x => x.alertas);
  // Tope del eje de atraso: múltiplos de 60 min, al menos 120, para que el corte de «tarde» (60) quede a la vista.
  const evTopeAtraso = Math.max(120, Math.ceil(Math.max(0, ...dias.map(x => x.atraso || 0)) / 60) * 60);
  // En el celular Chart.js le da a cada uno de los cuatro ejes 1/8 del ancho como mucho, y los títulos caían encima de los
  // números: ahí no van (la unidad pasa a la leyenda), los números van más chicos y las fechas derechas.
  const angosto = evEsAngosto(document.getElementById('chart-ev').parentElement?.clientWidth);
  const nombre = (largo, corto) => angosto ? corto : largo;
  const titulo = text => ({ display: !angosto, text });
  const chico = angosto ? { font: { size: 10 }, padding: 2 } : {};
  const sinMarcas = angosto ? { drawTicks: false } : {};
  const lugar = angosto ? { afterFit: eje => { eje.width = Math.max(eje.width, 36); } } : {};    // entran «60 min» y «120 %»
  chartEv = dibujar('chart-ev', chartEv, {
    type: 'line',
    data: { labels: dias.map(x => opDia(x.fecha)), datasets: [
      // Línea y no barras: el eje de la leche no arranca en cero (47 contra 50 kg no se ve desde cero) y unas barras con el
      // eje cortado exagerarían la diferencia. Los puntos ámbar son los días con la primera comida tardía.
      { label: nombre('Leche por vaca (DelPro)', 'Leche/vaca (kg)'), data: dias.map(x => x.leche_vaca), yAxisID: 'y',
        borderColor: SERIES[0], backgroundColor: SERIES[0], tension: 0.15, borderWidth: 3, spanGaps: false,
        pointRadius: dias.map(x => tarde(x) ? 7 : 3), pointBackgroundColor: dias.map(x => tarde(x) ? css('--warning') : SERIES[0]),
        pointBorderColor: dias.map(x => tarde(x) ? css('--warning') : SERIES[0]) },
      { label: nombre('Cumplimiento de la entrega (%)', 'Cumplimiento (%)'), data: dias.map(x => x.cumplimiento), yAxisID: 'y1',
        borderColor: SERIES[4], backgroundColor: SERIES[4], borderDash: [6, 4], tension: 0.15, pointRadius: 2,
        borderWidth: 2, spanGaps: false },
      // Atraso de la primera comida, en una franja propia abajo (eje y2) para no pisar las líneas. Un día que comió ANTES de
      // lo habitual cuenta 0 (no hay atraso); el tooltip y la tabla muestran el número real.
      { type: 'bar', label: nombre('Atraso de la primera comida (min)', 'Atraso 1ª comida (min)'), yAxisID: 'y2',
        data: dias.map(x => x.atraso == null ? null : Math.max(0, x.atraso)),
        backgroundColor: dias.map(x => tarde(x) ? css('--warning') : css('--muted') + '88'),
        borderWidth: 0, borderRadius: 2, maxBarThickness: 26, order: 2 },
    ] },
    options: {
      responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
      // Al girar el celular (o achicar la ventana) se vuelve a armar si cambió de un formato al otro.
      onResize: (ch, tam) => {
        if (tam.width > 0 && evEsAngosto(tam.width) !== angosto) setTimeout(() => { if (chartEv === ch) graficarEntrega(dias); });
      },
      layout: { padding: { top: alertas.some(n => n) ? 30 : 0 } },
      plugins: {
        legend: { position: 'bottom', ...(angosto ? { labels: { boxWidth: 10, boxHeight: 10, font: { size: 11 } } } : {}) },
        alertasViajes: alertas.some(n => n) ? { valores: alertas } : null,
        tooltip: { ...(angosto ? { titleFont: { size: 11 }, bodyFont: { size: 11 }, boxWidth: 8, boxHeight: 8 } : {}),
          callbacks: { label: c => c.datasetIndex === 2
          ? `${c.dataset.label}: ${c.raw == null ? '—' : c.raw} min` : `${c.dataset.label}: ${c.formattedValue}`,
          afterBody: it => {
          const x = dias[it[0].dataIndex];
          const comida = x.primera == null ? 'Sin comida ese día' : `Primera comida ${opHora(x.primera)}`;
          const contra = x.primera == null || x.atraso == null ? '' : `${x.atraso > 0 ? '+' : ''}${x.atraso} min contra lo habitual`;
          // En el celular el renglón entero no entra: va en dos.
          const l = !contra ? [comida] : angosto ? [comida, contra] : [`${comida} (${contra})`];
          l.push(`Entregó ${fmt(Math.round(x.kg_real))} de ${fmt(Math.round(x.kg_teorico))} kg teóricos`);
          if (x.alertas) l.push(`⚠ ${x.alertas} alerta(s) del mixer`);
          return l;
        } } },
      },
      scales: {
        ...(angosto ? { x: { ticks: { maxRotation: 0, autoSkip: true, autoSkipPadding: 6, font: { size: 10 },
                                      callback: i => opDia(dias[i].fecha).split(/,? /) } } } : {}),
        // Dos franjas apiladas (stack): arriba las líneas (leche a la izquierda, cumplimiento a la derecha), abajo las barras de
        // atraso. y3 es el espejo mudo de y2 en el lado derecho: sin él, el cumplimiento ocuparía toda la altura y pisaría las barras.
        // Solo se rotulan el 0 y el corte de «tarde» (60 min): más marcas se pisarían con las del eje de la leche, que está encima.
        // Sin autoSkip: con un atraso de más de 3 h Chart.js salteaba marcas y se llevaba justo la de 60.
        y2: { position: 'left', stack: 'izq', stackWeight: 2, min: 0, max: evTopeAtraso, offset: false, ...lugar,
              ticks: { stepSize: 60, autoSkip: false, callback: n => (n === 0 || n === EV_ATRASO_MIN) ? n + ' min' : '', ...chico },
              grid: { drawOnChartArea: true, ...sinMarcas }, title: titulo('atraso') },
        y: { position: 'left', stack: 'izq', stackWeight: 3, beginAtZero: false, ...lugar, ticks: { ...chico },
             grid: { ...sinMarcas }, title: titulo('kg de leche por vaca') },
        y1: { position: 'right', stack: 'der', stackWeight: 3, beginAtZero: false, suggestedMin: 80, suggestedMax: 120, ...lugar,
              grid: { drawOnChartArea: false, ...sinMarcas }, ticks: { callback: n => n + ' %', ...chico },
              title: titulo('cumplimiento') },
        y3: { position: 'right', stack: 'der', stackWeight: 2, min: 0, max: evTopeAtraso,
              grid: { drawOnChartArea: false, ...sinMarcas }, border: { display: false }, ticks: { display: false } },
      },
    },
  });
}

async function cargarEntregaVsProduccion(refrescar) {
  const info = document.getElementById('ev-info');
  info.textContent = 'Consultando la entrega y la leche…';
  try {
    evDatos = await pedirJSON('/api/alimentacion/entrega-vs-produccion?tambo=' + encodeURIComponent(tamboActual) +
      (refrescar ? '&refrescar=1' : ''));
    pintarEntregaVsProduccion();
  } catch (e) {
    evDatos = null;
    info.textContent = 'Error: ' + e.message;
  }
}

document.getElementById('ev-rodeo').addEventListener('change', () => { if (evDatos) pintarEntregaVsProduccion(); });

async function cargarTableroMixer(refrescar) {
  const info = document.getElementById('tm-info');
  info.textContent = 'Consultando al mixer…';
  cargarEntregaVsProduccion(refrescar);
  try {
    tmDatos = await pedirJSON('/api/alimentacion/tablero?tambo=' + encodeURIComponent(tamboActual) +
      (refrescar ? '&refrescar=1' : ''));
    pintarTableroMixer();
  } catch (e) {
    tmDatos = null;
    info.textContent = 'Error: ' + e.message;
  }
}

document.getElementById('tm-refrescar').addEventListener('click', () => cargarTableroMixer(true));
document.getElementById('tm-ver-operarios').addEventListener('click', (ev) => {
  ev.preventDefault();
  document.querySelector('#alim-tabs [data-tab="operarios"]').click();
});

// ---------------------------------------------------------------------------
// Operarios del mixer: calificación (la calcula el mixer) junto con los eventos que detecta, cada alerta atribuida
// al operario de la acción que la provocó (ver operarios.py). Todo viene de `/api/alimentacion/operarios`.
// ---------------------------------------------------------------------------
let opDatos = null, chartOpAlertas = null;

// Nombres cortos de los tipos de alerta de MixerOne (el título completo va en el detalle y en el tooltip).
const OP_TIPO_CORTO = { N02: 'Kg modificados', N04: 'Fuera del corral', N05: 'Stock bajo', N06: 'Carga rápida',
  N07: 'Horario', N09: 'Proyección de stock', N11: 'Viaje malo', N12: 'Variación de oferta', N13: 'Rodeo sin alimentar' };
const opTipo = (cod, tipos) => OP_TIPO_CORTO[cod] || (tipos && tipos[cod]) || cod;
const opDia = iso => new Date(iso + 'T00:00:00').toLocaleDateString('es-AR', { weekday: 'short', day: '2-digit', month: '2-digit' });
const opHora = min => min == null ? '—' :
  `${String(Math.floor(min / 60) % 24).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}`;

function pintarOperarios() {
  const d = opDatos;
  const kpis = document.getElementById('op-kpis'), info = document.getElementById('op-info');
  const avisos = document.getElementById('op-avisos');
  if (chartOpAlertas) { chartOpAlertas.destroy(); chartOpAlertas = null; }
  ['op-tabla', 'op-tabla-comidas', 'op-tabla-alertas', 'op-gestion'].forEach(id => document.getElementById(id).innerHTML = '');
  if (!d.disponible) {
    kpis.innerHTML = '';
    avisos.innerHTML = `<div class="aviso">${escHtml(d.mensaje || 'Este análisis no está disponible.')}</div>`;
    info.textContent = '';
    return;
  }
  const v = d.ventana || {}, r = d.resumen || {}, tipos = d.tipos || {};
  const dmy = iso => iso ? iso.slice(8, 10) + '/' + iso.slice(5, 7) : '—';
  info.textContent = `Datos de ${d.proveedor}, del ${dmy(v.desde)} al ${dmy(v.hasta)}` +
    (v.hasta ? '/' + v.hasta.slice(0, 4) : '') + '. Es la misma ventana que muestra el tablero del mixer.';
  avisos.innerHTML = (d.avisos || []).map(a =>
    `<div class="alerta-caja" style="margin-top:6px"><b>⚠ No se pudo leer una parte.</b>
      <div style="margin-top:4px">${escHtml(a)}</div></div>`).join('');

  const dec = x => x == null ? '—' : Number(x).toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const pct = r.alertas ? Math.round(100 * r.atribuidas / r.alertas) : null;
  kpis.innerHTML = [
    ['Puntaje de operarios', dec(r.puntaje), `lo calcula ${escHtml(d.proveedor)}`],
    ['Alertas detectadas', fmt(r.alertas), `en el período`],
    ['De una persona', fmt(r.atribuidas), pct == null ? '' : `${pct} % de las alertas`],
    ['De la gestión', fmt(r.sin_atribuir), 'stock, consumo de un rodeo, rodeo sin alimentar'],
  ].map(([l, x, sub]) => `<div class="tile"><div class="label">${l}</div>` +
    `<div class="value">${x}</div><div class="label">${sub}</div></div>`).join('');

  const ops = d.operarios || [];
  document.getElementById('op-tabla')._tabla = { orden: 'alertas', asc: false, filtros: {} };
  tablaInteractiva('op-tabla', [
    { clave: 'nombre', titulo: 'Operario', tipo: 'texto' },
    { clave: 'rol', titulo: 'Hace', tipo: 'texto', fmt: x => x || '—' },
    { clave: 'puntaje', titulo: 'Puntaje', tipo: 'num', fmt: x => x == null ? '—' : `<b>${dec(x)}</b>` },
    { clave: 'cargas', titulo: 'Cargas', tipo: 'num' },
    { clave: 'descargas', titulo: 'Descargas', tipo: 'num' },
    { clave: 'desvio_kg_pct', titulo: 'Desvío de kg en cargas', tipo: 'num',
      fmt: x => x == null ? '—' : x.toLocaleString('es-AR', { maximumFractionDigits: 1 }) + ' %' },
    { clave: 'alertas', titulo: 'Alertas', tipo: 'num', fmt: x => `<b>${fmt(x)}</b>` },
    { clave: 'alertas_cada_100', titulo: 'Cada 100 acciones', tipo: 'num',
      fmt: x => x == null ? '—' : x.toLocaleString('es-AR', { maximumFractionDigits: 1 }) },
    { clave: 'alertas_por_tipo', titulo: 'Qué tipo', tipo: 'texto',
      fmt: (x, f) => Object.entries(x || {}).sort((a, b) => b[1] - a[1])
        .map(([c, n]) => `${escHtml(opTipo(c, tipos))} ${n}`).join(' · ') || '—' },
  ], ops, { orden: 'alertas' });

  const codigos = [...new Set(ops.flatMap(o => Object.keys(o.alertas_por_tipo || {})))].sort();
  if (codigos.length) {
    chartOpAlertas = dibujar('chart-op-alertas', chartOpAlertas, {
      type: 'bar',
      data: { labels: ops.map(o => o.nombre), datasets: codigos.map((c, i) => ({
        label: opTipo(c, tipos), data: ops.map(o => (o.alertas_por_tipo || {})[c] || 0),
        backgroundColor: SERIES[i % SERIES.length], stack: 'alertas' })) },
      options: { responsive: true, maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom' }, title: { display: true, text: 'Alertas por operario y por tipo' } },
        scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } } },
    });
  }

  const comidas = (d.primeras_comidas || []).map(c => ({ ...c, dia: opDia(c.fecha),
    retraso_txt: c.retraso == null ? null : c.retraso }));
  document.getElementById('op-tabla-comidas')._tabla = { orden: 'fecha', asc: false, filtros: {} };
  tablaInteractiva('op-tabla-comidas', [
    { clave: 'fecha', titulo: 'Día', tipo: 'texto', fmt: (x, f) => escHtml(f.dia) },
    { clave: 'primera', titulo: 'Primera comida', tipo: 'num', fmt: x => `<b>${opHora(x)}</b>` },
    { clave: 'operario', titulo: 'Quién', tipo: 'texto', fmt: x => x ? escHtml(x) : '<span class="aviso">sin dato</span>' },
    { clave: 'habitual', titulo: 'Lo habitual', tipo: 'num', fmt: x => opHora(x) },
    { clave: 'retraso', titulo: 'Atraso', tipo: 'num', fmt: x => {
        if (x == null) return '<span class="aviso">sin historia</span>';
        if (x >= 60) return `<span class="chip rojo">+${x} min</span>`;
        if (x >= 30) return `<span class="chip ambar">+${x} min</span>`;
        return x > 0 ? `+${x} min` : `${x} min`;
      } },
  ], comidas, { orden: 'fecha' });

  const g = d.sin_operario || {};
  document.getElementById('op-gestion').innerHTML = g.total
    ? `<div class="aviso">${fmt(g.total)} alertas que no se atribuyen a una persona: ` +
      Object.entries(g.por_tipo || {}).map(([c, n]) => `<b>${escHtml(opTipo(c, tipos))}</b> ${n}`).join(' · ') + '.</div>'
    : '<div class="aviso">Todas las alertas del período se atribuyeron a una persona.</div>';

  const filas = (d.alertas || []).map(a => ({
    fecha: a.fecha, hora: a.hora, tipo: opTipo(a.codigo, tipos), titulo: a.tipo || '', operario: a.operario || '',
    donde: [a.rodeo, a.insumo].filter(Boolean).join(' · '), mensaje: a.mensaje || '',
    mx: `https://mixerone.net/app/main/trips?d=${a.fecha.slice(8, 10)}/${a.fecha.slice(5, 7)}/${a.fecha.slice(0, 4)}`,
  }));
  document.getElementById('op-tabla-alertas')._tabla = { orden: 'fecha', asc: false, filtros: {} };
  tablaInteractiva('op-tabla-alertas', [
    { clave: 'fecha', titulo: 'Día', tipo: 'texto', fmt: (x, f) => escHtml(opDia(x) + ' ' + f.hora) },
    { clave: 'tipo', titulo: 'Tipo', tipo: 'texto', fmt: (x, f) => `<span title="${escHtml(f.titulo)}">${escHtml(x)}</span>` },
    { clave: 'operario', titulo: 'Operario', tipo: 'texto', fmt: x => x ? escHtml(x) : '<span class="aviso">gestión</span>' },
    { clave: 'donde', titulo: 'Rodeo / insumo', tipo: 'texto' },
    { clave: 'mensaje', titulo: 'Detalle', tipo: 'texto' },
    { clave: 'mx', titulo: 'MixerOne', tipo: 'texto', fmt: x => `<a href="${escHtml(x)}" target="_blank" rel="noopener">viajes del día ↗</a>` },
  ], filas, { orden: 'fecha' });
}

// Estado de la copia local de las alertas (alertas_guardadas.py): que se vea que se están guardando sola.
async function cargarCopiaDeAlertas() {
  const el = document.getElementById('op-copia');
  try {
    const c = await pedirJSON('/api/alimentacion/alertas-copia?tambo=' + encodeURIComponent(tamboActual));
    const dmy = iso => iso ? iso.slice(8, 10) + '/' + iso.slice(5, 7) + '/' + iso.slice(0, 4) : '—';
    const s = c.ultima_sincronizacion;
    if (!s) { el.textContent = 'Copia de seguridad de las alertas: todavía no se copió nada. Se copia sola unos minutos ' +
      'después de que arranca el servidor y después cada 6 horas.'; return; }
    const cuando = new Date(s.cuando).toLocaleString('es-AR', { weekday: 'short', day: '2-digit', month: '2-digit',
      hour: '2-digit', minute: '2-digit' });
    if (s.omitido) {            // el tambo no está configurado con un sistema que dé alertas: se dice por qué
      el.innerHTML = `Copia de seguridad de las alertas: <b style="color:var(--critical)">no se está copiando</b> — ` +
        `${escHtml(s.omitido)} (${escHtml(cuando)}).`;
      return;
    }
    el.innerHTML = `Copia de seguridad de las alertas: <b>${fmt(c.total)}</b> guardadas (del ${dmy(c.desde)} al ` +
      `${dmy(c.hasta)}). Última sincronización: ${escHtml(cuando)}` +
      (s.error ? ` — <b style="color:var(--critical)">falló: ${escHtml(s.error)}</b>` : '') + '.';
  } catch (e) { el.textContent = ''; }
}

async function cargarOperarios(refrescar) {
  const info = document.getElementById('op-info');
  info.textContent = 'Consultando al mixer… (puede tardar unos segundos: son los viajes de un mes y todas las alertas)';
  cargarCopiaDeAlertas();
  try {
    opDatos = await pedirJSON('/api/alimentacion/operarios?tambo=' + encodeURIComponent(tamboActual) +
      (refrescar ? '&refrescar=1' : ''));
    pintarOperarios();
  } catch (e) {
    opDatos = null;
    info.textContent = 'Error: ' + e.message;
  }
}

document.getElementById('op-refrescar').addEventListener('click', () => cargarOperarios(true));

// Pestañas de Alimentación.
document.getElementById('alim-tabs').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-tab]');
  if (!b) return;
  const tab = b.dataset.tab;
  document.querySelectorAll('#alim-tabs [data-tab]').forEach(x =>
    x.setAttribute('aria-pressed', String(x.dataset.tab === tab)));
  document.getElementById('alim-panel-conciliacion').hidden = tab !== 'conciliacion';
  document.getElementById('alim-panel-conversion').hidden = tab !== 'conversion';
  document.getElementById('alim-panel-libres').hidden = tab !== 'libres';
  document.getElementById('alim-panel-historica').hidden = tab !== 'historica';
  document.getElementById('alim-panel-tablero').hidden = tab !== 'tablero';
  document.getElementById('alim-panel-operarios').hidden = tab !== 'operarios';
  if (tab === 'tablero' && !tmDatos) cargarTableroMixer();
  if (tab === 'operarios' && !opDatos) cargarOperarios();
  if (tab === 'conversion' && !cvDatos) cargarConversion();
  if (tab === 'libres' && !llDatos) cargarLitrosLibres();
  if (tab === 'historica' && !chDatos) cargarConversionHistorica();
});

