// --- Proyección de rebaños ---------------------------------------------------
let chartProyLact = null, chartProyProd = null, chartProyMov = null;
let proyDatos = null, proyReintento = null, proyPedido = 0;
const PROY_CHEQUEO_DIAS = 45;                 // lo que tarda en confirmarse una preñez (el mismo plazo de Tasa de Preñez)

function etiquetaMes(clave) {
  const MESES = ['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'];
  const [a, m] = clave.split('-');
  return `${MESES[+m - 1]}-${a.slice(2)}`;
}

// Los partos salen solo de las preñeces ya confirmadas y los secados de esos partos: pasado este día falta gente en la cuenta.
function proyCompletoHasta(d) {
  const p = d.parametros;
  return menosDias(hoyISO(), PROY_CHEQUEO_DIAS + p.periodo_seco_dias - p.gestacion_dias);
}

function pintarProyeccion(d) {
  const meses = d.meses || [], b = d.base || {}, t = d.totales || {}, p = d.promedios || {};
  document.getElementById('proy-cuerpo').hidden = false;       // a la vista antes de dibujar
  const miles = n => n == null ? '—' : Math.round(n).toLocaleString('es-AR');
  const cambio = n => n == null ? '' : n === 0 ? 'igual que el mes anterior' : `${miles(Math.abs(n))} ${n > 0 ? 'más' : 'menos'}`;
  const limite = proyCompletoHasta(d);
  const fin = m => { const [a, n] = m.split('-').map(Number); return `${m}-${String(new Date(a, n, 0).getDate()).padStart(2, '0')}`; };
  const parcial = x => x.futuro && fin(x.mes) > limite;
  document.getElementById('proy-info').textContent = meses.length
    ? `De ${etiquetaMes(d.desde)} a ${etiquetaMes(d.hasta)}. Los meses que ya pasaron también son una cuenta hacia atrás desde las vacas de hoy.` : 'Sin datos en este rango.';

  const firmes = meses.filter(x => x.futuro && !parcial(x)), ultimo = firmes[firmes.length - 1];
  const suma = (f, c) => f.reduce((s, x) => s + (x[c] || 0), 0);
  const cifras = [['En ordeñe hoy', `${miles(b.lactantes_hoy)} vacas`, 'Es el punto de partida de toda la cuenta.']];
  let aviso = '';
  const hayPartos = meses.some(x => x.futuro && x.vacas_parir + x.novillas_parir);
  if (ultimo && !hayPartos) aviso = 'No hay partos previstos: no se puede proyectar sin preñeces confirmadas cargadas en DelPro.';
  if (ultimo && hayPartos) {
    const dif = ultimo.lactantes - b.lactantes_hoy, vacas = suma(firmes, 'vacas_parir'), novillas = suma(firmes, 'novillas_parir');
    cifras.push([`En ordeñe en ${etiquetaMes(ultimo.mes)}`, `${miles(ultimo.lactantes)} vacas`, dif ? `${miles(Math.abs(dif))} ${dif > 0 ? 'más' : 'menos'} que hoy.` : 'Las mismas que hoy.']);
    cifras.push([`Partos hasta ${etiquetaMes(ultimo.mes)}`, miles(vacas + novillas), `${miles(vacas)} de vacas y ${miles(novillas)} de novillas, desde el mes que viene.`]);
    const conKg = firmes.filter(x => x.produccion && x.produccion_ant);
    if (conKg.length) {
      const pc = Math.round(100 * (suma(conKg, 'produccion') / suma(conKg, 'produccion_ant') - 1));
      cifras.push(['Leche contra el año pasado', pc ? `${Math.abs(pc)}% ${pc > 0 ? 'más' : 'menos'}` : 'Igual', `En ${conKg.length === 1 ? 'el mes' : `los ${conKg.length} meses`} que se puede comparar, solo por la cantidad de vacas.`]);
    }
    const piso = firmes.reduce((a, x) => x.lactantes < a.lactantes ? x : a);
    if (piso.lactantes < b.lactantes_hoy) aviso = `El mes con menos vacas en ordeñe sería ${etiquetaMes(piso.mes)}, con ${miles(piso.lactantes)}.`;
  }
  document.getElementById('proy-cifras').innerHTML = cifras.map(([h, n, x]) =>
    `<section><h3>${escHtml(h)}</h3><p><b>${escHtml(n)}</b><span>${escHtml(x)}</span></p></section>`).join('');
  const primero = meses.find(parcial);
  if (primero && (hayPartos || !ultimo)) aviso += ` Desde ${etiquetaMes(primero.mes)} la cuenta está incompleta: faltan las preñeces que todavía no se confirmaron. Va en línea cortada.`;
  document.getElementById('proy-aviso').textContent = aviso.trim();
  const desc = b.prenadas_descartadas || 0;
  document.getElementById('proy-alerta').innerHTML = desc ? `<span class="rp-e" data-nivel="atencion">${escHtml(`${miles(desc)} de ${miles(b.prenadas)} preñeces quedaron afuera: ` +
    'no tienen inseminación, es anterior al último parto o es demasiado vieja. Hay que corregirlas en DelPro.')}</span>` : '';

  const labels = meses.map(x => x.mes === b.mes_actual ? [etiquetaMes(x.mes), 'hoy'] : etiquetaMes(x.mes));
  const cortada = { segment: { borderDash: c => parcial(meses[c.p1DataIndex]) ? [5, 4] : undefined } };
  const serie = (label, data, color, extra) => ({ label, data, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 2, tension: 0, spanGaps: false, ...extra });
  const opciones = titulo => {
    const o = baseOpts(true);
    o.interaction = { mode: 'index', intersect: false };
    o.scales.y.title = { display: true, text: titulo };
    return o;
  };
  const oLact = opciones('Vacas'), oProd = opciones('Miles de kg por mes'), oMov = opciones('Animales');
  oLact.scales.y.beginAtZero = oProd.scales.y.beginAtZero = false;
  chartProyLact = dibujar('chart-proy-lactantes', chartProyLact, { type: 'line', options: oLact, data: { labels, datasets: [
    serie('En ordeñe', meses.map(x => x.lactantes), SERIES[0], cortada),
    serie('Mismo mes del año anterior', meses.map(x => x.lactantes_ant), SERIES[3]),
    serie('Contando partos', meses.map(x => x.futuro ? null : x.lactantes_medido), SERIES[6], { borderWidth: 1.5, pointRadius: 0 }),
  ] } });
  const enMiles = v => v ? Math.round(v / 100) / 10 : null;   // 0 es «sin kilos medidos», no un mes sin leche
  chartProyProd = dibujar('chart-proy-produccion', chartProyProd, { type: 'line', options: oProd, data: { labels, datasets: [
    serie('Leche estimada', meses.map(x => enMiles(x.produccion)), SERIES[0], cortada),
    serie('Mismo mes del año anterior', meses.map(x => enMiles(x.produccion_ant)), SERIES[3]),
  ] } });
  document.getElementById('proy-prod').hidden = !meses.some(x => x.produccion);
  oMov.scales.x.stacked = oMov.scales.y.stacked = true;
  oMov.scales.y.ticks = { ...oMov.scales.y.ticks, precision: 0, callback: v => miles(Math.abs(v)) };
  (oMov.plugins ||= {}).tooltip = { ...oMov.plugins.tooltip, callbacks: { label: c => `${c.dataset.label}: ${miles(Math.abs(c.raw))}` } };
  const barra = (label, c, signo, color) => ({ label, data: meses.map(x => signo * x[c]), backgroundColor: color, borderWidth: 0 });
  chartProyMov = dibujar('chart-proy-movimiento', chartProyMov, { type: 'bar', options: oMov, data: { labels, datasets: [
    barra('Paren vacas', 'vacas_parir', 1, SERIES[0]), barra('Paren novillas', 'novillas_parir', 1, SERIES[1]),
    barra('Se secan', 'secados', -1, SERIES[3]), barra('Salen del rodeo', 'salidas', -1, SERIES[6]),
  ] } });

  const chico = x => x ? `<small>${escHtml(x)}</small>` : '';
  const estado = x => parcial(x) ? 'incompleto' : x.futuro ? 'previsto' : x.mes === b.mes_actual ? 'en curso' : '';
  const hace = v => v == null ? '' : `${fmt(v)}% un año antes`;
  const fila = (cl, celdas) => `<tr${cl}>${celdas.map(c => `<td>${c}</td>`).join('')}</tr>`;
  document.getElementById('proy-tabla').innerHTML = `<table class="lac-table rcs-tabla"><thead><tr><th>Mes</th><th>En ordeñe</th><th>Año anterior</th><th>Paren vacas</th>
    <th>Paren novillas</th><th>Se secan</th><th>Salen</th><th>Kg por vaca y día</th><th>Leche estimada (kg)</th><th>Año anterior (kg)</th></tr></thead><tbody>${
    meses.map(x => fila('', [escHtml(etiquetaMes(x.mes)) + chico(estado(x)), miles(x.lactantes) + chico(cambio(x.cambio)), miles(x.lactantes_ant), miles(x.vacas_parir),
      miles(x.novillas_parir), miles(x.secados), miles(x.salidas) + chico(hace(x.tasa_salida_ant)), x.kg_vaca_dia_ant == null ? '—' : fmt(x.kg_vaca_dia_ant),
      x.produccion ? miles(x.produccion) : '—', x.produccion_ant ? miles(x.produccion_ant) : '—'])).join('')}${
    fila(' class="total"', ['Suma', '', '', miles(t.vacas_parir), miles(t.novillas_parir), miles(t.secados), miles(t.salidas), '', miles(t.produccion), miles(t.produccion_ant)])}${
    fila(' class="total"', ['Promedio por mes', miles(p.lactantes), miles(p.lactantes_ant), '', '', '', p.tasa_salida_ant == null ? '' : hace(p.tasa_salida_ant), p.kg_vaca_dia_ant == null ? '' : fmt(p.kg_vaca_dia_ant),
      miles(p.produccion), miles(p.produccion_ant)])}</tbody></table>`;
  document.getElementById('proy-plazos').textContent = `Acá se usan ${d.parametros.gestacion_dias} días de gestación y ${d.parametros.periodo_seco_dias} de seca, los parámetros del tambo.`;
}

async function cargarProyeccion() {
  clearTimeout(proyReintento);
  const este = ++proyPedido, info = document.getElementById('proy-info');
  proyDatos = null;                                           // lo de los meses anteriores no queda al lado de los nuevos
  document.getElementById('proy-cuerpo').hidden = true;
  // Por defecto, el mes en curso y los once siguientes, más unos meses hacia atrás para tener contexto.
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
    const d = await pedirJSON(`/api/proyeccion/rebanos?desde=${encodeURIComponent(desde)}&hasta=${encodeURIComponent(hasta)}` +
      `&tambo=${encodeURIComponent(tamboActual)}`);
    if (este !== proyPedido) return;
    proyDatos = d;
    pintarProyeccion(proyDatos);
  } catch (e) {
    if (este !== proyPedido) return;
    if (e.calentando) { info.textContent = e.message; proyReintento = setTimeout(cargarProyeccion, 4000); return; }
    info.textContent = 'No se pudo calcular: ' + e.message;
  }
}
document.getElementById('proy-aplicar').addEventListener('click', cargarProyeccion);
