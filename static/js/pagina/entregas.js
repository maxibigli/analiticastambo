// ---------------------------------------------------------------------------
// Entregas de leche (CICLA): litros medidos por el caudalímetro vs. los
// declarados al proveedor, y temperatura de entrega, por carga.
// ---------------------------------------------------------------------------
let chartCiclaDif = null, chartCiclaTemp = null;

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

function graficaUmbral(canvasId, chartRef, valores, etiquetas, alertas, umbrales, tituloY, conLinea) {
  const datasets = [{
    label: tituloY, data: valores.map((v, i) => ({ x: i, y: v })),
    backgroundColor: valores.map((v, i) => alertas[i] ? css('--critical') : css('--accent')),
    borderColor: css('--accent'), pointRadius: conLinea ? 2.5 : 4,
    showLine: !!conLinea, borderWidth: 1.8, tension: .2, spanGaps: true,
  }];
  umbrales.forEach(u => datasets.push({
    label: `${u}`, data: valores.map((_, i) => ({ x: i, y: u })), type: 'line',
    borderColor: css('--warning'), borderDash: [5, 4], borderWidth: 1.3, pointRadius: 0,
  }));
  return dibujar(canvasId, chartRef, {
    type: 'scatter', data: { datasets },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { callback: v => etiquetas[v] || '' }, grid: { display: false }, border: { color: css('--baseline') } },
        y: { grid: { color: css('--grid') }, border: { display: false } },
      },
    },
  });
}

async function cargarCicla() {
  const info = document.getElementById('cicla-info');
  let desde = document.getElementById('cicla-desde').value;
  let hasta = document.getElementById('cicla-hasta').value;
  if (!hasta) hasta = hoyISO();
  if (!desde) desde = menosDias(hasta, 6);
  document.getElementById('cicla-desde').value = desde;
  document.getElementById('cicla-hasta').value = hasta;
  info.textContent = 'Consultando…';
  try {
    const pedido = ciclaOrigenManual && ciclaOrigenManual.tambo === tamboActual ? ciclaOrigenManual.origen : '';
    const d = await pedirJSON(`/api/cicla/cargas?desde=${desde}&hasta=${hasta}` +
      `&tambo=${encodeURIComponent(tamboActual)}` + (pedido ? `&origen=${pedido}` : ''));
    pintarOrigenCicla(d);
    const esDelpro = d.origen === 'delpro';
    const r = d.resumen;
    const litros = d.cargas.map(c => c.lts_cicla).filter(v => v != null);
    const litrosProm = litros.length ? Math.round(litros.reduce((a, b) => a + b, 0) / litros.length) : null;
    // Calidad que informa la usina (solo DelPro). `n` = cuántos despachos la informaron: sin eso, un
    // promedio de 1 despacho se lee como si fueran todos.
    const cal = (k, etiqueta) => {
      const q = (d.calidad || {})[k];
      return q && q.promedio != null ? [`${etiqueta} (${q.n} desp.)`, q.promedio] : null;
    };
    document.getElementById('cicla-kpis').innerHTML = (esDelpro ? [
      ['Despachos', r.total_cargas],
      ['Litros despachados', r.lts_total],
      ['Litros promedio por despacho', litrosProm],
      ['Alertas de temperatura (>4°C)', r.alertas_temperatura],
      ['Temperatura promedio', r.temp_promedio],
      cal('grasa', 'Grasa %'), cal('proteina', 'Proteína %'), cal('rcs', 'RCS'), cal('cbt', 'CBT'),
    ] : [
      ['Cargas', r.total_cargas],
      ['Litros totales', r.lts_total],
      ['Litros a La Serenísima', r.lts_venta],
      ['Litros a otros destinos', (r.lts_total || 0) - (r.lts_venta || 0)],
      ['Litros promedio por carga', litrosProm],
      ['Alertas de temperatura (>4°C)', r.alertas_temperatura],
      ['Temperatura promedio', r.temp_promedio],
    ]).filter(Boolean).map(([l, v]) => `<div class="tile"><div class="label">${l}</div><div class="value">${fmt(v)}</div></div>`).join('');

    // Reparto por destino: no todo lo que mide el caudalímetro se vende. En DelPro es por usina, y no
    // hay códigos que clasificar.
    const dest = r.destinos || [];
    document.getElementById('cicla-destinos').innerHTML = dest.length
      ? `<div class="aviso" style="margin-bottom:6px">${esDelpro ? 'Reparto por usina' : 'Reparto por destino (columna "Nro Cliente" de CICLA)'}</div>` +
        `<table class="lac-table"><thead><tr><th>${esDelpro ? 'Usina' : 'Destino'}</th><th class="num">${esDelpro ? 'Despachos' : 'Cargas'}</th>` +
        `<th class="num">Litros</th><th class="num">% del total</th>${esDelpro ? '' : '<th>Códigos</th>'}</tr></thead><tbody>` +
        dest.map(x => `<tr><td>${escHtml(x.label)}</td><td class="num">${fmt(x.cargas)}</td>` +
          `<td class="num">${fmt(Math.round(x.lts_cicla))}</td><td class="num">${x.pct == null ? '—' : fmt(x.pct) + '%'}</td>` +
          (esDelpro ? '' : `<td>${x.codigos.join(', ')}</td>`) + '</tr>').join('') + '</tbody></table>' +
        ((r.destinos_sin_clasificar || []).length
          ? `<div class="aviso" style="margin-top:6px;color:var(--warning)">⚠ Códigos sin clasificar: ` +
            `${r.destinos_sin_clasificar.join(', ')}. No se cuentan como venta hasta asignarles destino.</div>` : '')
      : '';

    // Solo DelPro: cada despacho con lo que el caudalímetro no trae (tanque, camión, calidad), y la
    // leche que se quedó en el tambo.
    const n = (v, dec) => v == null ? '—' : fmt(dec == null ? v : Math.round(v * 10 ** dec) / 10 ** dec);
    document.getElementById('cicla-tabla').innerHTML = esDelpro && d.cargas.length
      ? '<div class="aviso" style="margin-bottom:6px">Despachos cargados en DelPro</div>' +
        '<table class="lac-table"><thead><tr><th>Fecha</th><th>Remito</th><th>Tanque</th><th>Camión</th><th>Usina</th>' +
        '<th class="num">Litros</th><th class="num">Temp °C</th><th class="num">Grasa %</th><th class="num">Prot. %</th>' +
        '<th class="num">RCS</th><th class="num">CBT</th></tr></thead><tbody>' +
        d.cargas.map(c => `<tr><td>${escHtml(c.fecha.split(' ')[0])}</td><td>${escHtml(c.remito)}</td>` +
          `<td>${escHtml(c.tanque)}</td><td>${escHtml(c.camion)}</td><td>${escHtml(c.destino_label)}</td>` +
          `<td class="num">${n(c.lts_cicla, 0)}</td>` +
          `<td class="num"${c.alerta_temp ? ' style="color:var(--critical);font-weight:600"' : ''}>${n(c.temperatura, 1)}</td>` +
          `<td class="num">${n(c.calidad.grasa, 2)}</td><td class="num">${n(c.calidad.proteina, 2)}</td>` +
          `<td class="num">${n(c.calidad.rcs, 0)}</td><td class="num">${n(c.calidad.cbt, 0)}</td></tr>`).join('') +
        '</tbody></table>'
      : '';
    const uso = d.uso_interno || [];
    document.getElementById('cicla-uso-interno').innerHTML = esDelpro && uso.length
      ? '<div class="aviso" style="margin-bottom:6px">Leche para uso interno (no se vende) · ' +
        `${fmt(Math.round(uso.reduce((a, u) => a + (u.litros || 0), 0)))} L en total</div>` +
        '<table class="lac-table"><thead><tr><th>Fecha</th><th>Tipo de uso</th><th class="num">Litros</th></tr></thead><tbody>' +
        uso.map(u => `<tr><td>${escHtml(u.fecha.split(' ')[0])}</td><td>${escHtml(u.uso_label)}</td>` +
          `<td class="num">${n(u.litros, 0)}</td></tr>`).join('') + '</tbody></table>'
      : '';

    const etiquetas = d.cargas.map(c => c.fecha.split(' ')[0]);
    chartCiclaDif = graficaUmbral('chart-cicla-dif', chartCiclaDif,
      d.cargas.map(c => c.lts_cicla), etiquetas, d.cargas.map(() => false), [], 'Litros');
    chartCiclaTemp = graficaUmbral('chart-cicla-temp', chartCiclaTemp,
      d.cargas.map(c => c.temperatura), etiquetas, d.cargas.map(c => c.alerta_temp),
      [4], 'Temperatura °C');

    const peores = d.cargas.filter(c => c.alerta_temp)
      .sort((a, b) => (b.temperatura || 0) - (a.temperatura || 0)).slice(0, 8);
    document.getElementById('cicla-hallazgos').innerHTML = peores.length
      ? '<div class="aviso" style="margin-bottom:4px">Cargas con temperatura fuera de rango</div><ul class="rutina-hallazgos">' +
        peores.map(c => `<li>${c.fecha} · carga ${c.carga} · ${fmt(c.lts_cicla)} L · temp ${c.temperatura}°C</li>`).join('') + '</ul>'
      : '<div class="aviso">Sin cargas con alerta de temperatura en este rango. ✔</div>';

    if (esDelpro) {
      // Un rango sin despachos NO es un error: es la respuesta (¿cargan los despachos en DelPro?).
      info.textContent = d.cargas.length
        ? `${d.cargas.length} despacho(s) entre ${desde} y ${hasta}, cargados en DelPro.` +
          (d.incompleto ? ' ⚠ La consulta llegó al tope de filas: probá un rango más corto.' : '')
        : `DelPro no tiene despachos cargados entre ${desde} y ${hasta} (menú Leche › Despachos de leche).` +
          (uso.length ? '' : ' Tampoco leche de uso interno.');
    } else {
      info.textContent = `${d.cargas.length} cargas entre ${desde} y ${hasta}.` +
        (d.incompleto ? ' ⚠ CICLA tiene más páginas de datos que no se pudieron traer automáticamente '
          + '(intentá un rango más corto, p. ej. una semana, para ver todo).' : '');
    }
  } catch (e) {
    info.textContent = 'Error: ' + e.message;
  }
}

// Origen de las cargas elegido a mano en esta pantalla. Se recuerda POR TAMBO: otro tambo puede no
// tener el caudalímetro, y arrastrar la elección de uno al otro mostraría la fuente equivocada.
let ciclaOrigenManual = null;   // {tambo, origen}

function pintarOrigenCicla(d) {
  const sel = document.getElementById('cicla-origen');
  const opciones = d.origenes || [];
  document.getElementById('cicla-origen-caja').style.display = opciones.length > 1 ? 'flex' : 'none';
  sel.innerHTML = opciones.map(o =>
    `<option value="${escHtml(o.id)}"${o.id === d.origen ? ' selected' : ''}>${escHtml(o.label)}</option>`).join('');
  const esDelpro = d.origen === 'delpro';
  document.getElementById('cicla-titulo').textContent = esDelpro
    ? '🥛 Despachos de Leche (DelPro)' : '🥛 Entregas de Leche (CICLA)';
  document.getElementById('cicla-subtitulo').textContent = esDelpro
    ? 'Despachos cargados en DelPro: litros, temperatura y calidad por remito.'
    : 'Litros medidos por el caudalímetro y temperatura de entrega, por carga y por destino.';
  document.getElementById('cicla-explica-delpro').style.display = esDelpro ? '' : 'none';
  document.getElementById('cicla-explica-cicla').style.display = esDelpro ? 'none' : '';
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

