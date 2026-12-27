// ---------------------------------------------------------------------------
// Tablero del mixer. Todo viene del proveedor de alimentación del tambo
// (`/api/alimentacion/tablero`); no toca la base DelPro. Las tarjetas y el
// puntaje los calcula el mixer, y se rotulan como suyos.
// ---------------------------------------------------------------------------
let tmDatos = null, chartTmViajes = null, tmPedido = 0;

// Una tabla con las celdas YA armadas (y escapadas) por quien llama. `textos`: qué columnas, además de la primera, son texto.
const mxTabla = (cab, filas, textos = []) => {
  const cl = i => textos.includes(i) ? ' class="texto"' : '';
  return `<table class="lac-table rcs-tabla"><thead><tr>${cab.map((x, i) => `<th${cl(i)}>${escHtml(x)}</th>`).join('')}</tr></thead><tbody>${
    filas.map(f => `<tr>${f.map((x, i) => `<td${cl(i)}>${x}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
};
const mxAvisos = lista => (lista || []).map(a => `<p class="rend-info">Falta una parte. ${escHtml(a)}</p>`).join('');
// Minutos contra la hora habitual, en palabras. Desde 60 es tarde: el mismo corte del Tablero de Diagnóstico.
const mxAtraso = x => x == null ? '—' : x === 0 ? 'A la hora habitual' : x > 0 ? `${x} min después` : `${-x} min antes`;
const mxAtrasoHTML = x => x != null && x >= 30 ? `<span class="rp-e" data-nivel="${x >= EV_ATRASO_MIN ? 'mal' : 'atencion'}">${mxAtraso(x)}</span>` : mxAtraso(x);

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

function limpiarTableroMixer() {
  if (chartTmViajes) { chartTmViajes.destroy(); chartTmViajes = null; }
  ['tm-kpis', 'tm-avisos', 'tm-tabla-operarios'].forEach(id => { document.getElementById(id).innerHTML = ''; });
  ['tm-viajes', 'tm-operarios'].forEach(id => { document.getElementById(id).hidden = true; });
}

function pintarTableroMixer() {
  const d = tmDatos, info = document.getElementById('tm-info');
  limpiarTableroMixer();
  if (!d.disponible) { info.textContent = d.mensaje || 'Este tablero no está disponible.'; return; }
  const v = d.viajes || [], k = d.kpis;
  info.textContent = `Lo que informa ${d.proveedor}` + (v.length ? `, del ${valorTarea(v[0].fecha)} al ${valorTarea(v[v.length - 1].fecha)}.` : '.');
  document.getElementById('tm-avisos').innerHTML = mxAvisos(d.avisos);
  if (k) document.getElementById('tm-kpis').innerHTML = entCifras([
    ['Vacas en ordeñe', entNum(k.vacas), 'Las cargadas en los corrales del mixer.'],
    ['Leche por vaca', k.leche_vaca == null ? '—' : `${entNum(k.leche_vaca, 1)} kg`, 'Por día.'],
    ['Comida por vaca', k.ms_vaca == null ? '—' : `${entNum(k.ms_vaca, 1)} kg`, 'De materia seca, por día.'],
    ['Conversión', entNum(k.conversion, 2), 'Kg de leche por kg de materia seca.']]);

  if (v.length) {
    const alertas = v.map(x => x.alertas), hoy = v[v.length - 1].fecha === hoyISO();
    const kg = x => `${fmt(Math.round(x))} kg`;
    const serie = (label, clave, color, extra) => ({ label, data: v.map(x => x[clave]), borderColor: color, backgroundColor: color,
      tension: 0, pointRadius: 2, borderWidth: 2, fill: false, ...extra });
    // Hoy está a medio cargar: no entra en el total.
    const cerrados = hoy ? v.slice(0, -1) : v, suma = c => cerrados.reduce((s, x) => s + (x[c] || 0), 0);
    document.getElementById('tm-viajes-que').textContent = (cerrados.length && suma('teorica')
      ? `En ${cerrados.length} ${cerrados.length === 1 ? 'día' : 'días'} descargó ${entNum(100 * suma('descarga_real') / suma('teorica'), 1)}% de lo que pedía la ración.` : '')
      + (hoy ? ' El de hoy está sin terminar.' : '') + (alertas.some(n => n) ? ' Arriba, con ⚠, las alertas de cada día.' : '');
    document.getElementById('tm-viajes').hidden = false;
    const o = baseOpts(true);
    o.interaction = { mode: 'index', intersect: false };
    o.layout = { padding: { top: alertas.some(n => n) ? 30 : 0 } };
    o.scales.y.ticks = { callback: n => fmt(n) };
    o.scales.y.title = { display: true, text: 'kg' };
    o.plugins.legend.position = 'bottom';
    o.plugins.alertasViajes = alertas.some(n => n) ? { valores: alertas } : null;
    o.plugins.tooltip = { callbacks: {
      title: it => it.length ? valorTarea(v[it[0].dataIndex].fecha) : '',
      label: it => ` ${it.dataset.label}: ${kg(it.parsed.y)}`,
      afterBody: it => { const n = alertas[it[0].dataIndex]; return n ? [`${n} ${n === 1 ? 'alerta' : 'alertas'} ese día`] : []; } } };
    chartTmViajes = dibujar('chart-tm-viajes', chartTmViajes, { type: 'line', options: o, data: { labels: v.map(x => etiquetaDia(x.fecha)), datasets: [
      serie('Lo que pedía la ración', 'teorica', css('--muted'), { borderDash: [6, 4] }),
      serie('Cargó', 'carga_real', SERIES[6]),
      serie('Descargó', 'descarga_real', SERIES[0])] } });
  }

  const op = d.operarios;
  if (op) {
    const p = op.porcentajes || {}, con = ['bien', 'regular', 'mal'].filter(x => p[x] != null);
    document.getElementById('tm-puntaje').textContent = `En conjunto, ${entNum(op.puntaje, 2)}.`
      + (con.length ? ` ${con.map(x => `${entNum(p[x], p[x] % 1 ? 1 : 0)}% ${x}`).join(', ')}.` : '') + ` Lo calcula ${d.proveedor}.`;
    document.getElementById('tm-tabla-operarios').innerHTML = mxTabla(['Operario', 'Puntaje', 'Cargas', 'Descargas'],
      (op.lista || []).slice().sort((a, b) => (b.puntaje ?? -1) - (a.puntaje ?? -1))
        .map(x => [escHtml(x.nombre || 'Sin nombre'), entNum(x.puntaje, 2), entNum(x.cargas), entNum(x.descargas)]));
    document.getElementById('tm-operarios').hidden = false;
  }
}

// ---- Entrega de comida contra producción, por rodeo (/api/alimentacion/entrega-vs-produccion) -------------------
let evDatos = null, chartEv = null, evPedido = 0;
const EV_ATRASO_MIN = 60;      // el mismo corte del Tablero: 60 minutos o más de atraso es «tarde»
const EV_ANCHO_ANGOSTO = 600;   // por debajo, el gráfico se arma para el celular (ver graficarEntrega)

function evEsAngosto(ancho) {
  return ancho > 0 && ancho < EV_ANCHO_ANGOSTO;
}

function pintarEntregaVsProduccion() {
  const d = evDatos, sel = document.getElementById('ev-rodeo');
  const avisos = document.getElementById('ev-avisos'), info = document.getElementById('ev-info');
  if (chartEv) { chartEv.destroy(); chartEv = null; }
  const cuerpo = document.getElementById('ev-cuerpo');
  document.getElementById('ev-tabla').innerHTML = avisos.innerHTML = '';
  cuerpo.hidden = true;
  document.getElementById('ev-bloque').hidden = !!d && !d.disponible;      // el motivo ya lo dice el renglón de arriba
  if (!d || !d.disponible) { sel.innerHTML = ''; info.textContent = d && d.mensaje ? d.mensaje : ''; return; }
  const rodeos = d.rodeos || [];
  const previo = sel.value;
  sel.innerHTML = rodeos.map(r => `<option value="${escHtml(r.rodeo)}">${escHtml(r.rodeo)}</option>`).join('');
  // Queda el que ya estaba elegido; si no hay, el primero con leche al lado. Uno sin grupo asignado en Conciliación muestra
  // solo la entrega, y cuando era el primero de la lista el gráfico parecía no haber cargado.
  const r = rodeos.find(x => x.rodeo === previo) || rodeos.find(x => x.con_leche) || rodeos[0];
  if (r) sel.value = r.rodeo;
  avisos.innerHTML = mxAvisos(d.avisos);
  if (!r) { info.textContent = 'Sin entregas en el período.'; return; }
  const v = d.ventana || {}, dias = r.dias || [], tarde = dias.filter(x => x.atraso >= EV_ATRASO_MIN).length;
  info.textContent = `Del ${valorTarea(v.desde)} al ${valorTarea(v.hasta)}.` +
    (r.habitual != null ? ` La primera comida suele ser a las ${opHora(r.habitual)}. ` + (tarde
      ? `Llegó 60 minutos tarde o más en ${tarde} de ${dias.length} días.` : 'Ningún día llegó 60 minutos tarde.') : '') +
    (r.con_leche ? '' : ' Este rodeo no tiene un grupo de DelPro asignado en Conciliación de grupos: se muestra solo la entrega.');
  cuerpo.hidden = false;
  graficarEntrega(dias);
  document.getElementById('ev-tabla').innerHTML = mxTabla(
    ['Día', 'Leche por vaca', 'Vacas', 'Entregado', 'Pedía la ración', 'Cumplimiento', 'Primera comida', 'Contra lo habitual', 'Alertas'],
    dias.slice().reverse().map(x => [valorTarea(x.fecha), x.leche_vaca == null ? '—' : `${entNum(x.leche_vaca, 1)} kg`, entNum(x.vacas),
      `${entNum(x.kg_real)} kg`, `${entNum(x.kg_teorico)} kg`, x.cumplimiento == null ? '—' : `${entNum(x.cumplimiento, 1)}%`,
      x.primera == null ? 'No comió' : opHora(x.primera), mxAtrasoHTML(x.atraso), entNum(x.alertas)]));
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
        borderColor: SERIES[0], backgroundColor: SERIES[0], tension: 0, borderWidth: 3, spanGaps: false,
        pointRadius: dias.map(x => tarde(x) ? 7 : 3), pointBackgroundColor: dias.map(x => tarde(x) ? css('--warning') : SERIES[0]),
        pointBorderColor: dias.map(x => tarde(x) ? css('--warning') : SERIES[0]) },
      { label: nombre('Cumplimiento de la entrega (%)', 'Cumplimiento (%)'), data: dias.map(x => x.cumplimiento), yAxisID: 'y1',
        borderColor: SERIES[6], backgroundColor: SERIES[6], borderDash: [6, 4], tension: 0, pointRadius: 2,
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
          callbacks: { title: it => it.length ? valorTarea(dias[it[0].dataIndex].fecha) : '', label: c => c.datasetIndex === 2
          ? `${c.dataset.label}: ${c.raw == null ? '—' : c.raw} min` : `${c.dataset.label}: ${c.formattedValue}`,
          afterBody: it => {
          const x = dias[it[0].dataIndex];
          const comida = x.primera == null ? 'Sin comida ese día' : `Primera comida ${opHora(x.primera)}`;
          const contra = x.primera == null || !x.atraso ? '' : `${mxAtraso(x.atraso)} de lo habitual`;
          // En el celular el renglón entero no entra: va en dos.
          const l = !contra ? [comida] : angosto ? [comida, contra] : [`${comida}, ${contra}`];
          l.push(`Entregó ${fmt(Math.round(x.kg_real))} de ${fmt(Math.round(x.kg_teorico))} kg que pedía la ración`);
          if (x.alertas) l.push(`${x.alertas} ${x.alertas === 1 ? 'alerta' : 'alertas'} del mixer`);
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
              grid: { drawOnChartArea: false, ...sinMarcas }, ticks: { callback: n => n + '%', ...chico },
              title: titulo('cumplimiento') },
        y3: { position: 'right', stack: 'der', stackWeight: 2, min: 0, max: evTopeAtraso,
              grid: { drawOnChartArea: false, ...sinMarcas }, border: { display: false }, ticks: { display: false } },
      },
    },
  });
}

async function cargarEntregaVsProduccion(refrescar) {
  const info = document.getElementById('ev-info');
  const este = ++evPedido, tambo = tamboActual, vigente = () => este === evPedido && tambo === tamboActual;
  evDatos = null;
  pintarEntregaVsProduccion();       // nada del tambo anterior mientras se lee, ni después si falla
  info.textContent = 'Leyendo la entrega y la leche…';
  try {
    const d = await pedirJSON('/api/alimentacion/entrega-vs-produccion?tambo=' + encodeURIComponent(tambo) + (refrescar ? '&refrescar=1' : ''));
    if (!vigente()) return;
    evDatos = d;
    pintarEntregaVsProduccion();
  } catch (e) { if (vigente()) info.textContent = 'No se pudo leer la entrega: ' + e.message; }
}

document.getElementById('ev-rodeo').addEventListener('change', () => { if (evDatos) pintarEntregaVsProduccion(); });

async function cargarTableroMixer(refrescar) {
  const info = document.getElementById('tm-info');
  const este = ++tmPedido, tambo = tamboActual, vigente = () => este === tmPedido && tambo === tamboActual;
  tmDatos = null;
  limpiarTableroMixer();
  info.textContent = 'Leyendo el mixer…';
  cargarEntregaVsProduccion(refrescar);
  try {
    const d = await pedirJSON('/api/alimentacion/tablero?tambo=' + encodeURIComponent(tambo) + (refrescar ? '&refrescar=1' : ''));
    if (!vigente()) return;
    tmDatos = d;
    pintarTableroMixer();
  } catch (e) { if (vigente()) info.textContent = 'No se pudo leer el mixer: ' + e.message; }
}

document.getElementById('tm-refrescar').addEventListener('click', () => cargarTableroMixer(true));
document.getElementById('tm-ver-operarios').addEventListener('click', () => {
  document.querySelector('#alim-tabs [data-tab="operarios"]').click();
});

// ---------------------------------------------------------------------------
// Operarios del mixer: calificación (la calcula el mixer) junto con los eventos que detecta, cada alerta atribuida
// al operario de la acción que la provocó (ver operarios.py). Todo viene de `/api/alimentacion/operarios`.
// ---------------------------------------------------------------------------
let opDatos = null, chartOpAlertas = null, opPedido = 0;
const OP_COLORES = [0, 6, 3, 2, 7, 1, 4, 5];        // el verde y el rojo al final: son de los estados

// Nombres cortos de los tipos de alerta de MixerOne (el título completo va en el detalle y en el tooltip).
const OP_TIPO_CORTO = { N02: 'Kg modificados', N04: 'Fuera del corral', N05: 'Stock bajo', N06: 'Carga rápida',
  N07: 'Horario', N09: 'Proyección de stock', N11: 'Viaje malo', N12: 'Variación de oferta', N13: 'Rodeo sin alimentar' };
const opTipo = (cod, tipos) => OP_TIPO_CORTO[cod] || (tipos && tipos[cod]) || cod;
const opDia = iso => new Date(iso + 'T00:00:00').toLocaleDateString('es-AR', { weekday: 'short', day: '2-digit', month: '2-digit' });
const opHora = min => min == null ? '—' :
  `${String(Math.floor(min / 60) % 24).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}`;

function limpiarOperarios() {
  if (chartOpAlertas) { chartOpAlertas.destroy(); chartOpAlertas = null; }
  ['op-kpis', 'op-avisos', 'op-tabla', 'op-tabla-comidas', 'op-tabla-alertas'].forEach(id => { document.getElementById(id).innerHTML = ''; });
  document.getElementById('op-gestion').textContent = '';
  document.getElementById('op-cuerpo').hidden = true;
}

function pintarOperarios() {
  const d = opDatos, info = document.getElementById('op-info');
  limpiarOperarios();
  if (!d.disponible) { info.textContent = d.mensaje || 'Este análisis no está disponible.'; return; }
  const v = d.ventana || {}, r = d.resumen || {}, tipos = d.tipos || {}, ops = d.operarios || [];
  const porTipo = x => Object.entries(x || {}).sort((a, b) => b[1] - a[1]).map(([c, n]) => `${opTipo(c, tipos)} ${fmt(n)}`).join(', ');
  info.textContent = v.desde ? `Del ${valorTarea(v.desde)} al ${valorTarea(v.hasta)}, los mismos días que muestra ${d.proveedor}.` : `Lo que informa ${d.proveedor}.`;
  document.getElementById('op-avisos').innerHTML = mxAvisos(d.avisos);
  document.getElementById('op-kpis').innerHTML = entCifras([
    ['Puntaje de los operarios', entNum(r.puntaje, 2), `Lo calcula ${d.proveedor}.`],
    ['Alertas', entNum(r.alertas), 'Las que detectó el mixer en esos días.'],
    ['Por algo que hizo una persona', entNum(r.atribuidas), r.alertas ? `${Math.round(100 * r.atribuidas / r.alertas)}% de las alertas.` : ''],
    ['De la gestión del tambo', entNum(r.sin_atribuir), 'O sin saber de quién.']]);
  document.getElementById('op-cuerpo').hidden = false;

  document.getElementById('op-tabla').innerHTML = !ops.length ? '<p class="rend-info">No hay cargas ni descargas con operario en esos días.</p>' : mxTabla(
    ['Operario', 'Qué hace', 'Puntaje', 'Cargas', 'Descargas', 'Desvío al cargar', 'Alertas', 'Cada 100 acciones'],
    ops.map(o => [escHtml(o.nombre), escHtml(o.rol || '—'), entNum(o.puntaje, 2), entNum(o.cargas), entNum(o.descargas),
      o.desvio_kg_pct == null ? '—' : `${entNum(o.desvio_kg_pct, 1)}%`, `${entNum(o.alertas)}<small>${escHtml(porTipo(o.alertas_por_tipo))}</small>`,
      entNum(o.alertas_cada_100, 1)]), [1]);

  const con = ops.filter(o => o.alertas), codigos = [...new Set(con.flatMap(o => Object.keys(o.alertas_por_tipo || {})))].sort();
  const caja = document.getElementById('op-caja');
  caja.hidden = !codigos.length;
  if (codigos.length) {
    caja.style.height = `${90 + 38 * con.length}px`;
    const o = baseOpts(true);
    o.indexAxis = 'y';
    o.interaction = { mode: 'index', axis: 'y', intersect: false };
    o.plugins.legend.position = 'bottom';
    o.scales = { x: { stacked: true, beginAtZero: true, ticks: { precision: 0 }, grid: { color: css('--grid') }, title: { display: true, text: 'alertas' } },
                 y: { stacked: true, grid: { display: false } } };
    chartOpAlertas = dibujar('chart-op-alertas', chartOpAlertas, { type: 'bar', options: o, data: { labels: con.map(x => x.nombre),
      datasets: codigos.map((c, i) => ({ label: opTipo(c, tipos), data: con.map(x => (x.alertas_por_tipo || {})[c] || 0),
        backgroundColor: SERIES[OP_COLORES[i % OP_COLORES.length]], maxBarThickness: 22 })) } });
  }
  const g = d.sin_operario || {};
  document.getElementById('op-gestion').textContent = g.total ? `Sin una persona detrás: ${porTipo(g.por_tipo)}.`
    : r.alertas ? 'Todas las alertas son por algo que hizo una persona.' : '';

  const comidas = (d.primeras_comidas || []).slice().sort((a, b) => a.fecha < b.fecha ? 1 : -1);
  document.getElementById('op-comidas').hidden = !comidas.length;
  document.getElementById('op-tabla-comidas').innerHTML = mxTabla(['Día', 'Quién', 'Hora', 'Hora habitual', 'Contra lo habitual'],
    comidas.map(c => [valorTarea(c.fecha), escHtml(c.operario || 'Sin dato'), opHora(c.primera), opHora(c.habitual), mxAtrasoHTML(c.retraso)]), [1]);

  const filas = (d.alertas || []).map(a => ({ momento: `${a.fecha} ${a.hora || ''}`.trim(), tipo: opTipo(a.codigo, tipos), operario: a.operario || 'De la gestión',
    donde: [a.rodeo, a.insumo].filter(Boolean).join(', ') || null, mensaje: a.mensaje || null,
    mx: `https://mixerone.net/app/main/trips?d=${a.fecha.slice(8, 10)}/${a.fecha.slice(5, 7)}/${a.fecha.slice(0, 4)}` }));
  document.getElementById('op-detalle').hidden = !filas.length;
  document.getElementById('op-tabla-alertas')._tabla = { orden: 'momento', asc: false, filtros: {} };
  tablaInteractiva('op-tabla-alertas', [
    { clave: 'momento', titulo: 'Cuándo', tipo: 'texto', fmt: x => escHtml(valorTarea(x)), buscar: f => valorTarea(f.momento) },
    { clave: 'tipo', titulo: 'Tipo', tipo: 'texto' },
    { clave: 'operario', titulo: 'Operario', tipo: 'texto' },
    { clave: 'donde', titulo: 'Rodeo o insumo', tipo: 'texto' },
    { clave: 'mensaje', titulo: 'Detalle', tipo: 'texto' },
    { clave: 'mx', titulo: 'En MixerOne', tipo: 'texto', fmt: x => `<a href="${escHtml(x)}" target="_blank" rel="noopener">Viajes del día</a>`, buscar: () => '' },
  ], filas, { orden: 'momento' });
}

// Estado de la copia local de las alertas (alertas_guardadas.py): que se vea si se están guardando solas.
async function cargarCopiaDeAlertas(vigente) {
  const el = document.getElementById('op-copia');
  el.textContent = '';
  try {
    const c = await pedirJSON('/api/alimentacion/alertas-copia?tambo=' + encodeURIComponent(tamboActual));
    if (!vigente()) return;
    const s = c.ultima_sincronizacion, cuando = s && valorTarea(s.cuando);
    el.textContent = !s ? 'LactIA todavía no copió las alertas. Lo hace sola al arrancar el servidor y cada 6 horas.'
      : s.omitido ? `LactIA no está copiando las alertas: ${s.omitido} (${cuando}).`
      : `LactIA tiene copiadas ${fmt(c.total)} alertas, del ${valorTarea(c.desde)} al ${valorTarea(c.hasta)}. `
        + (s.error ? `La última copia falló, ${cuando}: ${s.error}` : `Última copia: ${cuando}.`);
  } catch (e) { /* es un dato al pie: sin él la pantalla sirve igual */ }
}

async function cargarOperarios(refrescar) {
  const info = document.getElementById('op-info');
  const este = ++opPedido, tambo = tamboActual, vigente = () => este === opPedido && tambo === tamboActual;
  opDatos = null;
  limpiarOperarios();
  info.textContent = 'Leyendo el mixer. Son los viajes de un mes y todas las alertas: puede tardar.';
  cargarCopiaDeAlertas(vigente);
  try {
    const d = await pedirJSON('/api/alimentacion/operarios?tambo=' + encodeURIComponent(tambo) + (refrescar ? '&refrescar=1' : ''));
    if (!vigente()) return;
    opDatos = d;
    pintarOperarios();
  } catch (e) { if (vigente()) info.textContent = 'No se pudo leer el mixer: ' + e.message; }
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

