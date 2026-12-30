// --- Balance de leche: sala (DelPro) -> tanque (caudalímetro) -> camión (comprador) ---------------
let chartBalance = null, balancePedido = 0;

const BAL_TRAMOS = { sala_tanque: 'De la sala al tanque', tanque_camion: 'Del tanque al camión', sala_camion: 'De la sala al camión' };
const balSigno = v => v > 0 ? '+' : v < 0 ? '−' : '';
const balPct = v => v == null ? '—' : `${balSigno(v)}${entNum(Math.abs(v), 1)}%`;
const balPesos = v => v == null ? '—' : `${balSigno(v)}$${entNum(Math.abs(v))}`;
const balLitros = v => v == null ? '—' : `${balSigno(v)}${entNum(Math.abs(v))} litros`;
const balChico = x => x ? `<small>${escHtml(x)}</small>` : '';

function balChip(dia, tramo) {
  const v = dia['desvio_' + tramo + '_pct'];
  if (v == null) return `<span class="bal-nd">${tramo !== 'tanque_camion' && !dia.cerrado && dia.kg != null ? 'Sin cerrar' : '—'}</span>`;
  if (dia['corrida_' + tramo]) return `<span class="bal-chip bal-corrida">${balPct(v)}</span>${balChico('Fecha corrida')}`;
  return `<span class="bal-chip ${dia['alerta_' + tramo] ? 'bal-alerta' : 'bal-ok'}">${balPct(v)}</span>`;
}

function graficaBalance(canvasId, chartRef, dias, umbral, tramos) {
  const series = tramos.map((t, i) => {
    const color = SERIES[i ? 3 : 0];
    const punto = dias.map(d => d['alerta_' + t] ? css('--critical') : d['corrida_' + t] ? css('--violeta') : color);
    return { label: BAL_TRAMOS[t], data: dias.map(d => d['desvio_' + t + '_pct']), borderColor: color, backgroundColor: color, borderWidth: 2, tension: 0,
      spanGaps: false, pointRadius: dias.map(d => (d['alerta_' + t] || d['corrida_' + t]) ? 5 : 3), pointBackgroundColor: punto, pointBorderColor: punto };
  });
  const limite = v => ({ fija: true, type: 'line', label: '', data: dias.map(() => v), borderColor: css('--text-secondary'), borderDash: [5, 4], borderWidth: 1.3, pointRadius: 0, pointHitRadius: 0 });
  const o = baseOpts(tramos.length > 1);
  o.interaction = { mode: 'index', intersect: false };
  o.plugins.legend.labels.filter = it => it.datasetIndex < series.length;
  // Con barras, Chart.js pone en la leyenda el color del primer día (rojo si se pasó): va el de la serie.
  o.plugins.legend.labels.generateLabels = c => Chart.defaults.plugins.legend.labels.generateLabels(c)
    .map(it => ({ ...it, fillStyle: series[it.datasetIndex]?.borderColor || it.fillStyle }));
  o.plugins.tooltip = { filter: it => it.datasetIndex < series.length, callbacks: {
    title: its => its.length ? valorTarea(dias[its[0].dataIndex].fecha) : '', label: it => ` ${it.dataset.label}: ${balPct(it.parsed.y)}` } };
  o.scales.y = { suggestedMin: -5, suggestedMax: 5, grid: { color: css('--grid') }, border: { display: false }, ticks: { callback: v => entNum(v) + '%' } };
  o.scales.x.ticks = { autoSkip: true, maxRotation: 0, autoSkipPadding: 12 };
  return dibujarElegible(canvasId, chartRef, { options: o, data: { labels: dias.map(d => etiquetaDia(d.fecha)), datasets: [...series, limite(umbral), limite(-umbral)] } });
}

function pintarBalanceTarjetas(d) {
  const t = d.totales, fuente = d.camion_fuente_label || 'La Serenísima', p = d.precio_leche || {};
  const l = v => v ? `${entNum(v)} litros` : '—';           // 0 = ningún día para comparar
  const contra = (v, x) => v == null ? 'Sin días para comparar.' : v === 0 ? `Igual que ${x}.` : `${entNum(Math.abs(v), 1)}% ${v > 0 ? 'más' : 'menos'} que ${x}.`;
  const cifras = [];
  if (!d.tanque_disponible) {
    cifras.push(['Sala, según DelPro', l(t.lts_delpro_camion), 'Solo los días cerrados.'],
      [`Camión, según ${fuente}`, l(t.lts_camion), `${contra(t.desvio_sala_camion_pct, 'la sala')} Son ${entNum(t.lts_despachado)} entregados y ${entNum(t.lts_uso_interno)} de uso interno.`]);
  } else {
    cifras.push(['Sala, según DelPro', l(t.lts_delpro), 'Solo los días cerrados.'],
      [`Tanque, según ${d.tanque_fuente === 'planilla' ? 'la planilla del tambo' : 'el caudalímetro'}`, l(t.lts_milky), contra(t.desvio_sala_tanque_pct, 'la sala')]);
    if (d.comprador_disponible) cifras.push([`Camión, según ${fuente}`, l(t.lts_comprador),
      t.desvio_tanque_camion_pct == null ? 'Sin días para comparar.' : `El tanque vendió ${entNum(t.lts_venta)}: ${contra(t.desvio_tanque_camion_pct, 'lo reconocido')}`]);
    if (t.lts_otros_destinos != null && d.tanque_fuente !== 'planilla') cifras.push(['A otros destinos', `${entNum(t.lts_otros_destinos)} litros`,
      t.pct_otros_destinos == null ? '' : `${entNum(t.pct_otros_destinos, 1)}% de lo que salió del tanque: guachera y cargas sin clasificar.`]);
    if (d.comprador_disponible && t.valor_dif_camion != null) cifras.push(['Diferencia en plata, estimada', balPesos(t.valor_dif_camion),
      `${balLitros(t.lts_dif_camion)} entre tanque y camión, a $${entNum(p.valor, 2)} por litro${p.estimado ? ', un precio estimado' : ''}.`]);
  }
  const notas = [];
  const v = d.tramo_mayor && t['desvio_' + d.tramo_mayor + '_pct'];
  if (v != null && d.tramo_mayor) notas.push(Math.abs(v) > d.umbral
    ? `La diferencia más grande del período está ${BAL_TRAMOS[d.tramo_mayor].toLowerCase()}: ${balPct(v)}.`
    : `En todo el período ningún tramo se pasa del ${entNum(d.umbral)}%.`);
  if (t.valor_dif_camion != null) notas.push('La plata no es una pérdida confirmada: puede ser la calibración de los equipos, una carga que cambió de día o merma.');
  else if (d.tanque_disponible && d.comprador_disponible && t.lts_dif_camion != null && !p.valor)
    notas.push('Falta el precio de la leche para pasar la diferencia a plata: se carga en Configuración.');
  document.getElementById('balance-cascada').innerHTML = (notas.length ? `<p class="rend-que">${escHtml(notas.join(' '))}</p>` : '')
    + `<div class="rcs-cifras">${entCifras(cifras)}</div>`;
}

function pintarBalanceTabla(d, tramos) {
  const con = d.comprador_disponible, tq = d.tanque_disponible, precio = (d.precio_leche || {}).valor;
  const col = [
    ['Día', x => escHtml(valorTarea(x.fecha))],
    ['Sala (litros)', x => entNum(x.lts_delpro)],
    tq && ['Tanque (litros)', x => entNum(x.lts_milky)],
    con && ['Camión (litros)', x => entNum(x.lts_comprador)],
    !tq && ['Uso interno (litros)', x => entNum(x.lts_uso_interno)],
    ...tramos.map(t => [BAL_TRAMOS[t], x => balChip(x, t)]),
    tq && con && ['Diferencia tanque y camión', x => precio && x.valor_dif_camion != null
      ? escHtml(balPesos(x.valor_dif_camion)) + balChico(balLitros(x.lts_dif_camion)) : escHtml(balLitros(x.lts_dif_camion))],
    tq && d.tanque_fuente !== 'planilla' && ['A otros destinos (litros)', x => entNum(x.lts_otros_destinos)],
  ].filter(Boolean);
  document.getElementById('balance-tabla').innerHTML = `<table class="lac-table rcs-tabla"><thead><tr>${col.map(c => `<th>${c[0]}</th>`).join('')}</tr></thead><tbody>${
    d.dias.slice().reverse().map(x => `<tr class="${x.cerrado || x.kg == null ? '' : 'bal-sin-cerrar'}">${col.map(c => `<td>${c[1](x)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}

function limpiarBalance() {
  balancePedido++;
  document.getElementById('balance-cuerpo').hidden = true;
  document.getElementById('balance-info').textContent = '';
}

async function cargarBalance() {
  const $ = id => document.getElementById(id), info = $('balance-info'), iDesde = $('balance-desde'), iHasta = $('balance-hasta');
  limpiarBalance();
  const pedido = balancePedido, tambo = tamboActual, vigente = () => pedido === balancePedido && tambo === tamboActual;
  const params = new URLSearchParams({ tambo });
  if (iDesde.value) params.set('desde', iDesde.value);
  if (iHasta.value) params.set('hasta', iHasta.value);
  info.textContent = 'Leyendo la sala, el tanque y el camión…';
  try {
    const d = await pedirJSON('/api/balance/leche?' + params.toString());
    if (!vigente()) return;
    iDesde.value = d.desde; iHasta.value = d.hasta;
    const f = v => Number(v).toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 3 });
    $('balance-factor').value = String(d.factor).replace('.', ',');
    $('balance-factor-ver').textContent = f(d.factor);
    $('balance-factor-nota').textContent = `El medido del 17/10 al 02/11/2026 es ${f(d.factor_defecto)}. Por la densidad de la leche serían ${f(d.factor_densidad)}: `
      + 'DelPro da menos que el caudalímetro y el comprador, por una causa sin determinar.'
      + (d.tanque_disponible ? '' : ' Se midió en un tambo con caudalímetro: ajustalo acá cuando haya unas semanas de despachos para comparar.');
    const tramos = !d.tanque_disponible ? ['sala_camion'] : d.comprador_disponible ? ['sala_tanque', 'tanque_camion'] : ['sala_tanque'];
    const hay = pre => d.dias.filter(x => tramos.some(t => x[pre + t])).length;
    const cerrados = d.dias.filter(x => x.cerrado).length, pasan = hay('alerta_'), corridas = hay('corrida_');
    info.textContent = [
      d.dias.length ? `Del ${valorTarea(d.desde)} al ${valorTarea(d.hasta)}: ${cerrados} ${cerrados === 1 ? 'día cerrado' : 'días cerrados'} en DelPro, ${pasan} con más de ${entNum(d.umbral)}% de diferencia`
        + `${corridas ? ` y ${corridas} con la fecha corrida` : ''}.` : `No hay datos del ${valorTarea(d.desde)} al ${valorTarea(d.hasta)}.`,
      d.tanque_disponible && !d.comprador_disponible ? 'Sin datos del camión.' : '',
      d.tanque_fuente === 'planilla' ? 'La leche que no se despachó (guachera) no está en la planilla y aparece como diferencia de la sala al tanque.' : '',
      d.camion_fuente === 'delpro' ? 'Los litros del camión son los cargados en DelPro, no una medición.' : '',
      d.cicla_incompleto ? 'Pueden faltar cargas del caudalímetro: probá con menos días.' : '', ...(d.avisos || [])].filter(Boolean).join(' ');
    $('balance-cuerpo').hidden = !d.dias.length;
    if (!d.dias.length) return;
    chartBalance = graficaBalance('chart-balance', chartBalance, d.dias, d.umbral, tramos);
    pintarBalanceTarjetas(d);
    pintarBalanceTabla(d, tramos);
  } catch (e) {
    if (vigente()) info.textContent = 'No se pudo calcular: ' + e.message;
  }
}
document.getElementById('balance-recalcular').addEventListener('click', cargarBalance);
document.getElementById('balance-factor-guardar').addEventListener('click', async () => {
  const nota = document.getElementById('balance-factor-nota'), tambo = tamboActual;
  try {
    await pedirJSON('/api/balance/factor?tambo=' + encodeURIComponent(tambo), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ factor: document.getElementById('balance-factor').value }),
    });
    if (tambo === tamboActual) await cargarBalance();
  } catch (e) {
    if (tambo === tamboActual) nota.textContent = 'No se guardó: ' + e.message;
  }
});

let chartLaserLitros = null, chartLaserGrasa = null, chartLaserProteinas = null,
    chartLaserUfc = null, chartLaserTemp = null, laserPedido = 0;

// Los números y los gráficos quedan dibujados aunque se cambie de tambo: antes de mostrar otra cosa (o un error) se borran.
function limpiarLaser() {
  laserPedido++;
  [chartLaserLitros, chartLaserGrasa, chartLaserProteinas, chartLaserUfc, chartLaserTemp].forEach(c => c?.destroy());
  chartLaserLitros = chartLaserGrasa = chartLaserProteinas = chartLaserUfc = chartLaserTemp = null;
  document.getElementById('laser-cuerpo').hidden = true;
  document.getElementById('laser-kpis').innerHTML = '';
  document.getElementById('laser-periodo-txt').textContent = '';
  document.getElementById('laser-aviso').hidden = true;
  document.querySelectorAll('#laser-periodo [data-periodo]').forEach(b => b.setAttribute('aria-pressed', 'false'));
}

document.getElementById('laser-periodo')?.addEventListener('click', ev => {
  const b = ev.target.closest('[data-periodo]');
  if (b) cargarLaser(b.dataset.periodo);
});

async function cargarLaser(periodo) {
  limpiarLaser();
  const pedido = laserPedido, tambo = tamboActual, vigente = () => pedido === laserPedido && tambo === tamboActual;
  const txt = document.getElementById('laser-periodo-txt');
  txt.textContent = 'Leyendo lo que informó la usina…';
  try {
    // Sin `periodo` el servidor elige: el actual, o el anterior si el actual todavía no tiene
    // entregas (arranca vacío cada mes). Con `periodo` (botones de la tarjeta) respeta lo pedido.
    const d = await pedirJSON('/api/laser/entregas?tambo=' + encodeURIComponent(tambo)
      + (periodo ? '&periodo=' + periodo : ''));
    if (!vigente()) return;     // llegó tarde: ya se pidió otra cosa u otro tambo
    const r = d.resumen, ent = d.entregas;
    document.querySelectorAll('#laser-periodo [data-periodo]').forEach(b =>
      b.setAttribute('aria-pressed', String(b.dataset.periodo === d.periodo)));
    txt.textContent = `${d.fuente_label}${d.desde ? `, del ${entFecha(d.desde)} al ${entFecha(d.hasta)}` : ''}.`;
    const av = document.getElementById('laser-aviso');
    av.hidden = !d.aviso;
    av.textContent = d.aviso || '';
    if (!ent.length) return;
    document.getElementById('laser-cuerpo').hidden = false;
    // La última que INFORMÓ las bacterias, con su fecha (como el Tablero): sin dato no se dice que está normal.
    const conUfc = ent.filter(e => e.ufc != null), ultima = conUfc[conUfc.length - 1];
    const calientes = ent.filter(e => e.temperatura != null && e.temperatura > 4).length;
    document.getElementById('laser-kpis').innerHTML = entCifras([
      ['Litros recibidos', entNum(r.litros_total), `En ${r.total_entregas} ${r.total_entregas === 1 ? 'entrega' : 'entregas'}.`],
      ['Grasa, promedio', r.grasa_promedio == null ? '—' : `${entNum(r.grasa_promedio, 2)}%`],
      ['Proteína, promedio', r.proteinas_promedio == null ? '—' : `${entNum(r.proteinas_promedio, 2)}%`],
      ['Bacterias (U.F.C.), última', ultima ? entNum(ultima.ufc) : '—', ultima ? `Entrega del ${entFecha(ultima.fecha_entrega)}.` : 'Ninguna entrega la informó.'],
      ['Temperatura, promedio', r.temp_promedio == null ? '—' : `${entNum(r.temp_promedio, 1)} °C`,
        r.temp_promedio == null ? '' : calientes ? `${calientes} ${calientes === 1 ? 'entrega pasó' : 'entregas pasaron'} los 4 °C.` : 'Ninguna pasó los 4 °C.'],
    ]);

    const cortas = ent.map(e => entCorta(e.fecha_entrega)), titulos = ent.map(e => entFecha(e.fecha_entrega)), nada = ent.map(() => false);
    chartLaserLitros = graficaUmbral('chart-laser-litros', chartLaserLitros, ent.map(e => e.litros), cortas, nada, [], 'Litros', { titulos, unidad: ' litros' });
    chartLaserGrasa = graficaUmbral('chart-laser-grasa', chartLaserGrasa, ent.map(e => e.grasa), cortas, nada, [], '%', { titulos, dec: 2, unidad: '%' });
    chartLaserProteinas = graficaUmbral('chart-laser-proteinas', chartLaserProteinas, ent.map(e => e.proteinas), cortas, nada, [], '%', { titulos, dec: 2, unidad: '%' });
    chartLaserUfc = graficaUmbral('chart-laser-ufc', chartLaserUfc, ent.map(e => e.ufc), cortas, nada, [], 'U.F.C.', { titulos });
    chartLaserTemp = graficaUmbral('chart-laser-temp', chartLaserTemp, ent.map(e => e.temperatura), cortas,
      ent.map(e => e.temperatura != null && e.temperatura > 4), [4], '°C', { titulos, dec: 1, unidad: ' °C' });
  } catch (e) {
    if (!vigente()) return;
    limpiarLaser();
    txt.textContent = e.message;
  }
}
