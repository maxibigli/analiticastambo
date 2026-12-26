// --- Balance de leche: sala (DelPro) -> tanque (Milky) -> camión (La Serenísima) ---------------
let chartBalance = null, balanceCargando = false;

// `fmt` redondea a 1 decimal y el factor tiene 2 (1,05): se formatea aparte.
function balFactor(v) { return v.toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 3 }); }

function balPct(v) {
  return v == null ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + fmt(Math.abs(v)) + ' %';
}

// Pesos con signo y sin decimales (los centavos son ruido a esta escala). Se define acá y no se reusa `pesos`
// (más abajo en este script) para no depender del orden en que se evalúa el archivo.
function balPesos(v) {
  return v == null ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + '$' + Math.abs(v).toLocaleString('es-AR', { maximumFractionDigits: 0 });
}
function balLitrosSig(v) {
  return v == null ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + fmt(Math.round(Math.abs(v))) + ' L';
}

// Celda "Diferencia tanque → camión, en plata": ESTIMACIÓN que supone que esa diferencia se pudiera recuperar.
// Mismo color que el chip del tramo (desvío > umbral = rojo, fecha corrida = violeta) para que se lea junto.
function balCeldaPlata(x, precio) {
  if (x.lts_dif_camion == null) return '<td class="num"><span class="bal-nd">—</span></td>';
  const estado = x.corrida_tanque_camion ? 'bal-corrida' : x.alerta_tanque_camion ? 'bal-alerta' : '';
  const litros = `<div class="aviso" style="font-size:11px">${balLitrosSig(x.lts_dif_camion)}</div>`;
  if (x.valor_dif_camion == null)      // sin precio no se inventa uno: solo los litros
    return `<td class="num"><span class="bal-nd" title="${escHtml(precio.error || 'Sin precio de la leche')}">sin precio</span>${litros}</td>`;
  const nota = x.corrida_tanque_camion
    ? ' title="Fecha corrida: este día se compensa con el vecino (una carga que cada sistema asigna a otro día). No es plata a recuperar."'
    : '';
  return `<td class="num"><span class="bal-chip ${estado}"${nota}>${balPesos(x.valor_dif_camion)}</span>${litros}</td>`;
}

function balCeldaOtros(x) {
  if (x.lts_otros_destinos == null) return '<td class="num"><span class="bal-nd">—</span></td>';
  const pct = x.lts_milky ? x.lts_otros_destinos / x.lts_milky * 100 : null;
  return `<td class="num">${fmt(Math.round(x.lts_otros_destinos))}` +
    (pct == null ? '' : `<div class="aviso" style="font-size:11px">${fmt(pct)} % del tanque</div>`) + '</td>';
}

function balChip(dia, tramo) {
  const v = dia['desvio_' + tramo + '_pct'];
  if (v == null) return '<span class="bal-chip bal-nd">' + ((tramo === 'sala_tanque' || tramo === 'sala_camion') && !dia.cerrado && dia.kg != null ? 'sin cerrar' : '—') + '</span>';
  if (dia['corrida_' + tramo])
    return `<span class="bal-chip bal-corrida" title="Dos días seguidos con desvío opuesto que se compensan: una carga cambió de día, no es leche perdida.">fecha corrida ${balPct(v)}</span>`;
  return `<span class="bal-chip ${dia['alerta_' + tramo] ? 'bal-alerta' : 'bal-ok'}">${balPct(v)}</span>`;
}

function graficaBalance(canvasId, chartRef, dias, umbral, sinTanque) {
  const etiquetas = dias.map(d => d.fecha.slice(5));
  const serie = (tramo, color, nombre) => ({
    label: nombre, data: dias.map(d => d['desvio_' + tramo + '_pct']),
    borderColor: color, backgroundColor: color, borderWidth: 2, tension: .2, spanGaps: false,
    pointRadius: dias.map(d => (d['alerta_' + tramo] || d['corrida_' + tramo]) ? 6 : 3.5),
    pointBackgroundColor: dias.map(d => d['alerta_' + tramo] ? css('--critical')
      : d['corrida_' + tramo] ? css('--violeta') : color),
  });
  const limite = v => ({ label: `${v > 0 ? '+' : '−'}${umbral} %`, data: dias.map(() => v), borderColor: css('--warning'),
    borderDash: [5, 4], borderWidth: 1.3, pointRadius: 0 });
  const opts = baseOpts(true);
  const series = sinTanque
    ? [serie('sala_camion', SERIES[3], 'Sala → camión')]
    : [serie('sala_tanque', SERIES[0], 'Sala → tanque'), serie('tanque_camion', SERIES[3], 'Tanque → camión')];
  opts.plugins.legend.labels.filter = item => item.datasetIndex < series.length;
  opts.scales.y = { suggestedMin: -5, suggestedMax: 5, grid: { color: css('--grid') }, border: { display: false },
                    ticks: { callback: v => v + ' %' } };
  return dibujar(canvasId, chartRef, {
    type: 'line', options: opts,
    data: { labels: etiquetas, datasets: [...series, limite(umbral), limite(-umbral)] },
  });
}

function pintarBalanceTarjetas(d) {
  const t = d.totales;
  const tile = (titulo, valor, sub) => `<div class="tile"><div class="label">${titulo}</div>` +
    `<div class="value">${valor == null ? '—' : fmt(valor) + ' L'}</div><div class="sub">${sub}</div></div>`;
  const paso = (v, nota) => `<div class="bal-paso"><span class="bal-chip ${v == null ? 'bal-nd' : (Math.abs(v) > d.umbral ? 'bal-alerta' : 'bal-ok')}">${balPct(v)}</span>→` +
    `<span class="aviso" style="font-size:11px;text-align:center">${nota}</span></div>`;
  const fuente = d.camion_fuente_label || 'La Serenísima';
  let html = '<div class="bal-cascada">';
  if (!d.tanque_disponible) {
    // Sin caudalímetro: no hay tanque. El camión es lo entregado + la leche de uso interno (sale de la sala y no va en el camión).
    html += tile('Sala · DelPro', t.lts_delpro_camion, `kg × ${balFactor(d.factor)} · solo días cerrados`) +
      paso(t.desvio_sala_camion_pct, 'período') +
      tile('Camión · ' + fuente, t.lts_camion, `${fmt(t.lts_despachado)} L entregados + ${fmt(t.lts_uso_interno)} L de uso interno`);
  } else {
    html += tile('Sala · DelPro', t.lts_delpro, `kg × ${balFactor(d.factor)} · solo días cerrados`) +
      paso(t.desvio_sala_tanque_pct, 'período') +
      tile('Tanque · Milky', t.lts_milky, 'venta + guachera, los mismos días');
    if (d.comprador_disponible) {
      html += paso(t.desvio_tanque_camion_pct, 'ventas vs. comprador') +
        tile('Camión · ' + fuente, t.lts_comprador, `contra ${fmt(t.lts_venta)} L vendidos según Milky`);
    } else {
      html += '<div class="bal-paso"><span class="aviso">sin datos del camión</span></div>';
    }
  }
  html += '</div>';
  if (d.tramo_mayor) {
    const nombre = { sala_tanque: 'sala → tanque', tanque_camion: 'tanque → camión', sala_camion: 'sala → camión' }[d.tramo_mayor];
    const v = d.totales['desvio_' + d.tramo_mayor + '_pct'];
    html += `<div class="aviso" style="margin-top:8px">El tramo que más se desvía en el período es <b>${nombre}</b> (${balPct(v)}).</div>`;
  }
  if (d.tanque_disponible) html += balResumenPlata(d);
  document.getElementById('balance-cascada').innerHTML = html;
}

// Texto del precio de la leche con el que se valúa la diferencia ("$1.234 por litro (US$ 0,35 × cambio 1.200)").
function balPrecioTxt(p) {
  if (!p || !p.valor) return null;
  const n = (v, dec) => Number(v).toLocaleString('es-AR', { maximumFractionDigits: dec });
  return '$' + n(p.valor, 2) + ' por litro' +
    (p.via === 'configuracion' ? ` (cargado en ⚙ Configuración${p.origen ? ': ' + escHtml(p.origen) : ''})`
      : p.via === 'usd' && typeof p.usd_litro === 'number' && typeof p.tipo_cambio === 'number'
        ? ` (US$ ${n(p.usd_litro, 3)} × cambio ${n(p.tipo_cambio, 2)}${p.origen ? ', ' + escHtml(p.origen) : ''})` : '');
}

// Resumen del período en plata y en litros que no fueron al comprador, con la aclaración de que la plata es una
// ESTIMACIÓN (supone que la diferencia tanque -> camión se pudiera recuperar). Sin precio no se inventa uno.
function balResumenPlata(d) {
  const t = d.totales, p = d.precio_leche || {}, precio = balPrecioTxt(p);
  const tile = (titulo, valor, sub) => `<div class="tile"><div class="label">${titulo}</div>` +
    `<div class="value">${valor}</div><div class="sub">${sub}</div></div>`;
  let html = '<div class="bal-cascada" style="margin-top:12px">';
  if (d.comprador_disponible) {
    html += tile('Diferencia tanque → camión · estimación en $',
      t.lts_dif_camion == null ? '—' : (t.valor_dif_camion == null ? balLitrosSig(t.lts_dif_camion) : balPesos(t.valor_dif_camion)),
      t.lts_dif_camion == null ? 'sin días con tanque y comprador a la vez'
        : (precio ? `${balLitrosSig(t.lts_dif_camion)} × ${precio}` : 'sin precio de la leche: se muestran los litros, no la plata'));
  }
  html += tile('A otros destinos · guachera',
    t.lts_otros_destinos == null ? '—' : fmt(t.lts_otros_destinos) + ' L',
    t.pct_otros_destinos == null ? 'sin cargas del tanque'
      : `${fmt(t.pct_otros_destinos)} % de lo que salió del tanque no se vendió al comprador`);
  html += '</div>';
  if (d.comprador_disponible) {
    html += '<div class="aviso" style="margin-top:8px"><b>Es una estimación.</b> La plata es la diferencia de litros entre lo que ' +
      'vendió el tanque (caudalímetro de Milky) y lo que reconoció el comprador, por el precio de la leche, <b>suponiendo que esa diferencia ' +
      'se pudiera recuperar</b>. No es plata perdida confirmada: puede ser la calibración del caudalímetro, una carga que cambió de día o merma. ' +
      '<b>+</b> = el tanque vendió más de lo que se reconoció; <b>−</b> = el comprador reconoció más que el tanque.</div>';
    if (precio && p.estimado) {
      html += '<div class="aviso" style="margin-top:6px"><span class="bal-chip bal-alerta">Precio estimado</span>' +
        `<b style="color:var(--critical)">El precio de la leche, ${escHtml(precio)}, está marcado como ESTIMADO en la planilla de precios: ` +
        'la plata sale con ese valor aproximado.</b></div>';
    } else if (!precio) {
      html += '<div class="aviso" style="margin-top:6px;color:var(--critical)"><b>Sin precio de la leche:</b> ' +
        `${escHtml((p.error || 'la planilla de precios no lo tiene').replace(/[.\s]+$/, ''))}. Se muestran solo los litros de diferencia; ` +
        'cargá el precio de la leche en ⚙ Configuración (o en la planilla de precios del tambo) para ver la plata.</div>';
    }
  }
  return html;
}

function pintarBalanceTabla(d) {
  if (!d.tanque_disponible) {
    const filasSC = d.dias.slice().reverse().map(x =>
      `<tr class="${x.cerrado || x.kg == null ? '' : 'bal-sin-cerrar'}"><td>${x.fecha.slice(8)}/${x.fecha.slice(5, 7)}</td>` +
      `<td class="num">${x.lts_delpro == null ? '—' : fmt(x.lts_delpro)}</td>` +
      `<td class="num">${x.lts_comprador == null ? '—' : fmt(Math.round(x.lts_comprador))}</td>` +
      `<td class="num">${x.lts_uso_interno == null ? '—' : fmt(Math.round(x.lts_uso_interno))}</td>` +
      `<td>${balChip(x, 'sala_camion')}</td></tr>`).join('');
    document.getElementById('balance-tabla').innerHTML = d.dias.length
      ? '<table class="lac-table"><thead><tr><th>Día</th><th class="num">DelPro (L)</th><th class="num">Entregado (L)</th>' +
        '<th class="num">Uso interno (L)</th><th>Sala → camión</th></tr></thead><tbody>' + filasSC + '</tbody></table>'
      : '';
    return;
  }
  const filas = d.dias.slice().reverse().map(x =>
    `<tr class="${x.cerrado || x.kg == null ? '' : 'bal-sin-cerrar'}"><td>${x.fecha.slice(8)}/${x.fecha.slice(5, 7)}</td>` +
    `<td class="num">${x.lts_delpro == null ? '—' : fmt(x.lts_delpro)}</td>` +
    `<td class="num">${x.lts_milky == null ? '—' : fmt(Math.round(x.lts_milky))}</td>` +
    (d.comprador_disponible ? `<td class="num">${x.lts_comprador == null ? '—' : fmt(Math.round(x.lts_comprador))}</td>` : '') +
    `<td>${balChip(x, 'sala_tanque')}</td>` +
    (d.comprador_disponible ? `<td>${balChip(x, 'tanque_camion')}</td>` : '') +
    (d.comprador_disponible ? balCeldaPlata(x, d.precio_leche || {}) : '') +
    balCeldaOtros(x) + '</tr>').join('');
  document.getElementById('balance-tabla').innerHTML = d.dias.length
    ? '<table class="lac-table"><thead><tr><th>Día</th><th class="num">DelPro (L)</th><th class="num">Milky (L)</th>' +
      (d.comprador_disponible ? '<th class="num">Comprador (L)</th>' : '') +
      '<th>Sala → tanque</th>' + (d.comprador_disponible ? '<th>Tanque → camión</th>' : '') +
      (d.comprador_disponible
        ? '<th class="num" title="Litros que el tanque vendió de más (+) o de menos (−) que lo que reconoció el comprador, por el precio de la leche. Es una ESTIMACIÓN que supone que esa diferencia se pudiera recuperar.">' +
          'Diferencia en $<div class="aviso" style="font-size:11px;font-weight:400">estimada · si se recuperara</div></th>'
        : '') +
      '<th class="num" title="Lo que salió del tanque y no se vendió al comprador: guachera y cualquier carga que Milky no marca como venta.">' +
      'A otros destinos<div class="aviso" style="font-size:11px;font-weight:400">guachera (L)</div></th>' +
      '</tr></thead><tbody>' + filas + '</tbody></table>'
    : '';
}

async function cargarBalance() {
  if (balanceCargando) return;
  const info = document.getElementById('balance-info');
  const iDesde = document.getElementById('balance-desde'), iHasta = document.getElementById('balance-hasta');
  const btn = document.getElementById('balance-recalcular');
  const params = new URLSearchParams({ tambo: tamboActual });
  if (iDesde.value) params.set('desde', iDesde.value);
  if (iHasta.value) params.set('hasta', iHasta.value);
  balanceCargando = true; btn.disabled = true;
  info.textContent = 'Consultando DelPro, el tanque y el camión…';
  try {
    const d = await pedirJSON('/api/balance/leche?' + params.toString());
    iDesde.value = d.desde; iHasta.value = d.hasta;
    document.getElementById('balance-factor').value = String(d.factor).replace('.', ',');
    const dif = Math.round((d.factor / d.factor_densidad - 1) * 100);
    document.getElementById('balance-factor-nota').textContent =
      `Medido: ${balFactor(d.factor_defecto)} (17/10 al 02/11/2026). Por la densidad de la leche (≈1,03 kg/L) serían ≈${balFactor(d.factor_densidad)}: ` +
      `DelPro queda ≈${dif}% por debajo de lo que miden Milky y el comprador, por una causa sin determinar.` +
      (d.tanque_disponible ? '' : ' Ese factor se midió en un tambo con caudalímetro: sin tanque no hay con qué ' +
        'calibrarlo acá; ajustalo cuando tengas unas semanas de despachos para comparar.');
    document.getElementById('balance-titulo').textContent = '🧮 Comparación de Cargas (' +
      (d.tanque_disponible ? 'sala → tanque → camión' : 'sala → camión') + ')';
    chartBalance = graficaBalance('chart-balance', chartBalance, d.dias, d.umbral, !d.tanque_disponible);
    pintarBalanceTarjetas(d);
    pintarBalanceTabla(d);
    const cerrados = d.dias.filter(x => x.cerrado).length;
    const alertas = d.dias.filter(x => x.alerta_sala_tanque || x.alerta_tanque_camion || x.alerta_sala_camion).length;
    const corridas = d.dias.filter(x => x.corrida_sala_tanque || x.corrida_tanque_camion || x.corrida_sala_camion).length;
    info.textContent = `${cerrados} día(s) de DelPro cerrados entre ${d.desde} y ${d.hasta} · ${alertas} con desvío >${d.umbral}%` +
      (corridas ? ` · ${corridas} por fecha corrida` : '') + '.' +
      (d.tanque_disponible ? '' : ' Sin caudalímetro: el camión se compara directo con la sala.') +
      (d.camion_fuente === 'delpro' ? ' Camión: despachos cargados en DelPro (litros del remito, no una medición).' : '') +
      (d.tanque_disponible && !d.comprador_disponible ? ' Sin datos del camión: solo se muestra sala → tanque.' : '') +
      (d.cicla_incompleto ? ' ⚠ CICLA puede estar incompleto para este rango.' : '') +
      (d.avisos || []).map(a => ' ⚠ ' + a).join('');
  } catch (e) {
    info.textContent = 'Error: ' + e.message;
  } finally {
    balanceCargando = false; btn.disabled = false;
  }
}
document.getElementById('balance-recalcular').addEventListener('click', cargarBalance);
document.getElementById('balance-factor-guardar').addEventListener('click', async () => {
  const nota = document.getElementById('balance-factor-nota');
  try {
    await pedirJSON('/api/balance/factor?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ factor: document.getElementById('balance-factor').value }),
    });
    await cargarBalance();
  } catch (e) {
    nota.textContent = 'No se guardó: ' + e.message;
  }
});

let chartLaserLitros = null, chartLaserGrasa = null, chartLaserProteinas = null,
    chartLaserUfc = null, chartLaserTemp = null, laserPedido = 0;

// Los números y los gráficos quedan dibujados aunque se cambie de tambo: antes de mostrar otra cosa (o un error) se borran.
function limpiarLaser() {
  laserPedido++;
  [chartLaserLitros, chartLaserGrasa, chartLaserProteinas, chartLaserUfc, chartLaserTemp].forEach(c => c?.destroy());
  chartLaserLitros = chartLaserGrasa = chartLaserProteinas = chartLaserUfc = chartLaserTemp = null;
  document.getElementById('laser-kpis').innerHTML = '';
  document.getElementById('laser-periodo-txt').textContent = 'Datos oficiales del comprador.';
  const av = document.getElementById('laser-aviso');
  av.hidden = true;
  av.textContent = '';
  document.querySelectorAll('#laser-periodo [data-periodo]').forEach(b => b.setAttribute('aria-pressed', 'false'));
}

document.getElementById('laser-periodo')?.addEventListener('click', ev => {
  const b = ev.target.closest('[data-periodo]');
  if (b) cargarLaser(b.dataset.periodo);
});

async function cargarLaser(periodo) {
  const pedido = ++laserPedido, tambo = tamboActual;
  const vigente = () => pedido === laserPedido && tambo === tamboActual;
  try {
    // Sin `periodo` el servidor elige: el actual, o el anterior si el actual todavía no tiene
    // entregas (arranca vacío cada mes). Con `periodo` (botones de la tarjeta) respeta lo pedido.
    const d = await pedirJSON('/api/laser/entregas?tambo=' + encodeURIComponent(tambo)
      + (periodo ? '&periodo=' + periodo : ''));
    if (!vigente()) return;     // llegó tarde: ya se pidió otra cosa u otro tambo
    const r = d.resumen;
    const etiquetaPeriodo = d.periodo === 'anterior' ? 'período anterior' : 'período actual';
    document.querySelectorAll('#laser-periodo [data-periodo]').forEach(b =>
      b.setAttribute('aria-pressed', String(b.dataset.periodo === d.periodo)));
    document.getElementById('laser-periodo-txt').textContent =
      `Datos oficiales del comprador — ${etiquetaPeriodo}` + (d.desde ? ` (${d.desde} al ${d.hasta})` : '')
      + `, tambo ${d.tambo_serenisima}.`;
    const av = document.getElementById('laser-aviso');
    av.hidden = !d.aviso;
    av.textContent = d.aviso ? '⚠ ' + d.aviso : '';
    const ultima = d.entregas[d.entregas.length - 1];
    const ufcUltimo = (ultima && ultima.ufc != null) ? ultima.ufc : 'NORMAL';
    document.getElementById('laser-kpis').innerHTML = [
      [`Entregas (${etiquetaPeriodo})`, r.total_entregas],
      ['Litros totales', r.litros_total],
      ['Grasa % promedio', r.grasa_promedio],
      ['Proteínas % promedio', r.proteinas_promedio],
      ['U.F.C. Último', ufcUltimo],
      ['Temperatura promedio', r.temp_promedio],
    ].map(([l, v]) => `<div class="tile"><div class="label">${l}</div><div class="value">${fmt(v)}</div></div>`).join('');

    const etiquetas = d.entregas.map(e => e.fecha_entrega.split(' ')[0]);
    const sinAlerta = d.entregas.map(() => false);
    chartLaserLitros = graficaUmbral('chart-laser-litros', chartLaserLitros,
      d.entregas.map(e => e.litros), etiquetas, sinAlerta, [], 'Litros', true);
    chartLaserGrasa = graficaUmbral('chart-laser-grasa', chartLaserGrasa,
      d.entregas.map(e => e.grasa), etiquetas, sinAlerta, [], 'Grasa %', true);
    chartLaserProteinas = graficaUmbral('chart-laser-proteinas', chartLaserProteinas,
      d.entregas.map(e => e.proteinas), etiquetas, sinAlerta, [], 'Proteínas %', true);
    chartLaserUfc = graficaUmbral('chart-laser-ufc', chartLaserUfc,
      d.entregas.map(e => e.ufc), etiquetas, sinAlerta, [], 'U.F.C.', true);
    chartLaserTemp = graficaUmbral('chart-laser-temp', chartLaserTemp,
      d.entregas.map(e => e.temperatura), etiquetas, d.entregas.map(e => e.temperatura != null && e.temperatura > 4),
      [4], 'Temperatura °C', true);
  } catch (e) {
    if (!vigente()) return;
    limpiarLaser();
    document.getElementById('laser-kpis').innerHTML = `<div class="aviso">${escHtml(e.message)}</div>`;
  }
}

