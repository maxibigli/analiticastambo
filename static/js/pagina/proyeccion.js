// --- Proyección de rebaños ---------------------------------------------------
let chartProyLact = null, chartProyProd = null, chartProyMov = null;
let proyTipo = 'line', proyDatos = null, proyReintento = null;

function etiquetaMes(clave) {
  const MESES = ['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'];
  const [a, m] = clave.split('-');
  return `${MESES[+m - 1]}-${a.slice(2)}`;
}

function pintarProyeccion(d) {
  const meses = d.meses || [];
  const info = document.getElementById('proy-info');
  if (!meses.length) { info.textContent = 'Sin datos en este rango.'; return; }
  const b = d.base || {}, t = d.totales || {}, p = d.promedios || {};
  const labels = meses.map(x => etiquetaMes(x.mes));
  const miles = n => n == null ? '—' : Math.round(n).toLocaleString('es-AR');

  document.getElementById('proy-kpis').innerHTML = [
    ['Vacas lactantes hoy', miles(b.lactantes_hoy)],
    ['Vacas a parir', miles(t.vacas_parir)],
    ['Novillas a parir', miles(t.novillas_parir)],
    ['Secados previstos', miles(t.secados)],
    ['Salidas previstas', miles(t.salidas)],
    ['Producción del período', miles(t.produccion) + ' kg'],
    ['Promedio kg/vaca/día', p.kg_vaca_dia_ant != null ? fmt(p.kg_vaca_dia_ant) : '—'],
    ['Preñeces descartadas', miles(b.prenadas_descartadas) + ' de ' + miles(b.prenadas)],
  ].map(([l, v]) => `<div class="tile"><div class="label">${l}</div><div class="value">${v}</div></div>`).join('');

  const oLact = baseOpts(true);
  oLact.interaction = { mode: 'index', intersect: false };
  oLact.scales.y.title = { display: true, text: 'vacas' };
  oLact.scales.y.beginAtZero = false;
  chartProyLact = graficoTipado('chart-proy-lactantes', chartProyLact, labels, [
    linea('Vacas lactantes', meses.map(x => x.lactantes), SERIES[0]),
    linea('Mismo mes del año pasado', meses.map(x => x.lactantes_ant), SERIES[1]),
    linea('Conteo medido por partos', meses.map(x => x.lactantes_medido), SERIES[4],
          { borderDash: [4, 4], pointRadius: 0 }),
  ], oLact, proyTipo);

  const oProd = baseOpts(true);
  oProd.interaction = { mode: 'index', intersect: false };
  oProd.scales.y.title = { display: true, text: 'kg de leche' };
  chartProyProd = graficoTipado('chart-proy-produccion', chartProyProd, labels, [
    linea('Producción de leche', meses.map(x => x.produccion || null), SERIES[0]),
    linea('Mismo mes del año pasado', meses.map(x => x.produccion_ant || null), SERIES[3]),
  ], oProd, proyTipo);

  const oMov = baseOpts(true);
  oMov.interaction = { mode: 'index', intersect: false };
  oMov.scales.y.title = { display: true, text: 'animales' };
  chartProyMov = graficoTipado('chart-proy-movimiento', chartProyMov, labels, [
    linea('Vacas a parir', meses.map(x => x.vacas_parir), SERIES[0]),
    linea('Novillas a parir', meses.map(x => x.novillas_parir), SERIES[2]),
    linea('Secados', meses.map(x => x.secados), SERIES[3]),
    linea('Salidas', meses.map(x => x.salidas), SERIES[5]),
  ], oMov, proyTipo);

  const filas = meses.map(x => `<tr${x.futuro ? ' class="proy-futuro"' : ''}>
    <td>${etiquetaMes(x.mes)}${x.futuro ? ' <span class="aviso">·proy</span>' : ''}</td>
    <td class="num">${miles(x.vacas_parir)}</td><td class="num">${miles(x.novillas_parir)}</td>
    <td class="num">${miles(x.secados)}</td><td class="num">${miles(x.salidas)}</td>
    <td class="num">${x.tasa_salida_ant == null ? '—' : fmt(x.tasa_salida_ant) + '%'}</td>
    <td class="num">${miles(x.lactantes)}</td><td class="num">${miles(x.lactantes_ant)}</td>
    <td class="num">${x.cambio == null ? '—' : (x.cambio > 0 ? '+' : '') + miles(x.cambio)}</td>
    <td class="num">${x.kg_vaca_dia_ant == null ? '—' : fmt(x.kg_vaca_dia_ant)}</td>
    <td class="num">${miles(x.produccion)}</td><td class="num">${miles(x.produccion_ant)}</td>
  </tr>`).join('');
  document.getElementById('proy-tabla').innerHTML = `
    <table class="lac-table">
      <thead><tr><th>Mes</th><th class="num">Vacas a parir</th><th class="num">Novillas a parir</th>
      <th class="num">Secados</th><th class="num">Salidas</th><th class="num">Tasa salida AA</th>
      <th class="num">Lactantes</th><th class="num">Lactantes AA</th><th class="num">Cambio</th>
      <th class="num">kg/vaca/día AA</th><th class="num">Producción</th><th class="num">Producción AA</th></tr></thead>
      <tbody>${filas}</tbody>
      <tfoot><tr><th>Suma</th><th class="num">${miles(t.vacas_parir)}</th>
      <th class="num">${miles(t.novillas_parir)}</th><th class="num">${miles(t.secados)}</th>
      <th class="num">${miles(t.salidas)}</th><th class="num">—</th><th class="num">—</th>
      <th class="num">—</th><th class="num">—</th><th class="num">—</th>
      <th class="num">${miles(t.produccion)}</th><th class="num">${miles(t.produccion_ant)}</th></tr>
      <tr><th>Media</th><th class="num">—</th><th class="num">—</th><th class="num">—</th>
      <th class="num">—</th><th class="num">${p.tasa_salida_ant == null ? '—' : fmt(p.tasa_salida_ant) + '%'}</th>
      <th class="num">${miles(p.lactantes)}</th><th class="num">${miles(p.lactantes_ant)}</th>
      <th class="num">${p.cambio == null ? '—' : fmt(p.cambio)}</th>
      <th class="num">${p.kg_vaca_dia_ant == null ? '—' : fmt(p.kg_vaca_dia_ant)}</th>
      <th class="num">${miles(p.produccion)}</th><th class="num">${miles(p.produccion_ant)}</th></tr></tfoot>
    </table>`;

  const desc = b.prenadas_descartadas || 0;
  document.getElementById('proy-alerta').innerHTML = desc
    ? `⚠ <b>${miles(desc)} de ${miles(b.prenadas)} preñeces quedaron fuera del cálculo de partos</b>
       porque su inseminación es anterior al último parto o tiene más de ${d.parametros.gestacion_dias + 10}
       días — ese animal ya tendría que haber parido. Mientras eso no se corrija en DelPro, los partos
       previstos de acá van a quedar por debajo de los reales.` : '';

  info.textContent = `${meses.length} meses entre ${d.desde} y ${d.hasta}. ` +
    `Punto de partida: ${miles(b.lactantes_hoy)} vacas lactantes hoy.`;
}

async function cargarProyeccion() {
  clearTimeout(proyReintento);
  const info = document.getElementById('proy-info'), vigente = mismoTambo();
  // Por defecto, la misma ventana que muestra DelPro: el mes en curso y los
  // once siguientes, más unos meses hacia atrás para tener contexto.
  const hoy = new Date();
  const corrido = n => {
    const t = hoy.getFullYear() * 12 + hoy.getMonth() + n;
    return `${String(Math.floor(t / 12)).padStart(4, '0')}-${String(t % 12 + 1).padStart(2, '0')}`;
  };
  let desde = document.getElementById('proy-desde').value || corrido(-5);
  let hasta = document.getElementById('proy-hasta').value || corrido(11);
  if (desde > hasta) { const x = desde; desde = hasta; hasta = x; }
  document.getElementById('proy-desde').value = desde;
  document.getElementById('proy-hasta').value = hasta;
  info.textContent = 'Calculando…';
  try {
    const d = await pedirJSON(`/api/proyeccion/rebanos?desde=${desde}&hasta=${hasta}` +
      `&tambo=${encodeURIComponent(tamboActual)}`);
    if (!vigente()) return;
    proyDatos = d;
    pintarProyeccion(proyDatos);
  } catch (e) {
    if (!vigente()) return;
    if (e.calentando) { info.textContent = e.message; proyReintento = setTimeout(cargarProyeccion, 4000); return; }
    info.textContent = 'Error: ' + e.message;
  }
}
document.getElementById('proy-aplicar').addEventListener('click', cargarProyeccion);
conectarSelectorTipo('proy-tipo', tipo => {
  proyTipo = tipo;
  if (proyDatos) pintarProyeccion(proyDatos);
});

