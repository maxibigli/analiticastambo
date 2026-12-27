// --- Índice de mérito y línea de tiempo --------------------------------------
// Cada tipo de evento con su color y su carril. Los carriles agrupan por lo que
// el que mira está buscando: la carrera reproductiva, la sanitaria y el manejo.
const LT_TIPOS = {
  'Parto':                 {carril: 'repro',  color: 'var(--serie-0)', hito: true},
  'Inseminación':          {carril: 'repro',  color: 'var(--serie-1)'},
  'Celo':                  {carril: 'repro',  color: 'var(--serie-7)'},
  'Control de gestación':  {carril: 'repro',  color: 'var(--serie-6)'},
  'Diagnóstico':           {carril: 'salud',  color: 'var(--serie-0)'},
  'Entrada':               {carril: 'manejo', color: 'var(--serie-0)', hito: true},
  'Salida':                {carril: 'manejo', color: 'var(--text-primary)', hito: true},
  'Cambio de grupo':       {carril: 'manejo', color: 'var(--serie-1)'},
  'Cambio de transponder': {carril: 'manejo', color: 'var(--text-secondary)'},
};
const LT_CARRILES = [
  ['repro',  'Reproducción'],
  ['salud',  'Sanidad'],
  ['manejo', 'Manejo'],
];
const EJES_LABEL = {
  produccion: ['Producción', 'Litros por día contra las vacas de su misma lactancia.'],
  sanidad: ['Sanidad', 'Enfermedades por año, contra el rodeo.'],
  fertilidad: ['Fertilidad', 'Intervalo entre partos, edad al primer parto y servicios por preñez.'],
  longevidad: ['Longevidad', 'Partos por año de vida productiva.'],
};
// Una barra de 0 a 100. Va en azul: es una medida, no un estado.
const fichaBarra = v => `<div class="fic-barra"><i style="width:${Math.max(0, Math.min(100, Number(v) || 0))}%"></i></div>`;

function pintarFichaMerito(m) {
  const card = document.getElementById('ficha-merito-card');
  if (!m || m.error) { card.hidden = true; return; }
  card.hidden = false;
  const esc = m.escala || {}, vida = m.vida || {};
  // Contra qué se compara: sin los cuartiles del rodeo, un 70 no dice nada.
  const ubic = m.score == null || esc.p50 == null ? ''
    : m.score >= esc.p90 ? 'Entre el 10% mejor del rodeo' : m.score >= esc.p75 ? 'En el cuarto superior del rodeo'
    : m.score >= esc.p50 ? 'Por encima de la mitad del rodeo' : m.score >= esc.p25 ? 'Por debajo de la mitad del rodeo'
    : 'En el cuarto inferior del rodeo';
  const cuantos = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  const confianza = String(m.confianza || '—');
  document.getElementById('ficha-merito-kpis').innerHTML = entCifras([
    ['Índice de mérito', m.score == null ? 'Sin índice' : `${fmt(m.score)} de 100`,
      m.score == null ? '' : `${ubic}${esc.n ? `, entre ${fmt(esc.n)} vacas comparadas` : ''}.`],
    m.score == null ? null : ['Confianza', confianza.charAt(0).toUpperCase() + confianza.slice(1),
      `Se midieron ${m.ejes_medidos} de ${m.ejes_totales} partes, el ${m.peso_cubierto}% del índice.`],
    m.score == null || esc.p50 == null ? null : ['La vaca del medio del rodeo', `${fmt(esc.p50)} de 100`,
      `La mitad del rodeo está entre ${fmt(esc.p25)} y ${fmt(esc.p75)}.`],
    ['Vida', vida.anios_vida == null ? '—' : `${fmt(vida.anios_vida)} años`,
      `${cuantos(vida.n_partos || 0, 'parto', 'partos')}, ${cuantos(vida.n_celos || 0, 'celo', 'celos')} y ${cuantos(vida.n_servicios || 0, 'servicio', 'servicios')}.`],
  ]);
  document.getElementById('ficha-merito-aviso').innerHTML = m.score == null ? fichaTexto(m.sin_indice)
    : m.comparable ? '' : cvAviso('Se midió muy poco: este índice no se puede comparar con el de otra vaca.');

  document.getElementById('ficha-merito-cuerpo').innerHTML = Object.entries(EJES_LABEL).map(([k, [lab, sub]]) => {
    const v = (m.ejes || {})[k], det = (m.detalle || {})[k] || {};
    return `<section class="fic-eje"><h4>${lab}<b>${v == null ? 'Sin medir' : `${Math.round(v)} de 100`}</b></h4>
      ${v == null ? '' : fichaBarra(v)}
      <p>${fichaTexto(det.texto)}</p>
      <small>${sub}${v == null || (m.aporte_real || {})[k] == null ? '' : ` Pesa el ${escHtml(m.aporte_real[k])}% del índice.`}</small></section>`;
  }).join('');
  document.getElementById('ficha-merito-extra').innerHTML = pintarMeritoExtra(m);
}

// Datos de la vida que NO puntúan pero que el que selecciona quiere ver.
function pintarMeritoExtra(m) {
  const v = m.vida || {}, items = [];
  if (v.primer_parto) items.push(['Primer parto', valorTarea(v.primer_parto)]);
  if (v.ultimo_parto) items.push(['Último parto', valorTarea(v.ultimo_parto)]);
  if (v.mellizos) items.push(['Partos con mellizos', v.mellizos]);
  if (v.partos_sin_ternero) items.push(['Partos sin ternero cargado', `${v.partos_sin_ternero} (falta el dato, no es un mortinato)`]);
  if (v.n_servicios) items.push(['Servicios y preñeces', `${v.n_servicios} y ${v.n_concepciones}`]);
  if (v.salida) items.push(['Salida del rodeo', valorTarea(v.salida)]);
  return items.map(([l, x]) => `<div><dt>${escHtml(l)}</dt><dd>${escHtml(x)}</dd></div>`).join('');
}

function pintarLineaTiempo(eventos, info) {
  const cont = document.getElementById('ficha-linea-cont');
  const evs = (eventos || []).filter(e => e.fecha);
  if (!evs.length) { cont.hidden = true; return; }
  cont.hidden = false;

  const fx = s => new Date(String(s).slice(0, 10) + 'T00:00:00');
  // El eje arranca en el NACIMIENTO, no en el primer evento: así se ve el hueco
  // de crianza, que en una vaquillona atrasada es justamente el dato.
  const nac = info && info.nacimiento ? fx(info.nacimiento) : null;
  const fechas = evs.map(e => fx(e.fecha));
  const t0 = nac && nac < Math.min(...fechas) ? nac : new Date(Math.min(...fechas));
  // Termina hoy, o el día en que se fue del rodeo.
  const salida = evs.filter(e => e.tipo === 'Salida').map(e => fx(e.fecha));
  const fin = salida.length ? new Date(Math.max(...salida)) : new Date();
  const t1 = new Date(Math.max(fin, ...fechas));
  const span = Math.max(1, t1 - t0);
  const pos = d => 100 * (d - t0) / span;

  const porCarril = Object.fromEntries(LT_CARRILES.map(([k]) => [k, []]));
  evs.forEach(e => {
    const cfg = LT_TIPOS[e.tipo] || {carril: 'manejo', color: 'var(--text-secondary)'};
    porCarril[cfg.carril].push({e, cfg, p: pos(fx(e.fecha))});
  });
  // Una marca por año.
  const ticks = [];
  for (let y = t0.getFullYear(); y <= t1.getFullYear(); y++) {
    const d = new Date(y, 0, 1);
    if (d >= t0 && d <= t1) ticks.push({p: pos(d), txt: String(y)});
  }
  const punto = c => `<i class="${c.hito ? 'hito' : ''}" style="background:${c.color}"></i>`;
  const hay = new Set(evs.map(e => e.tipo));
  document.getElementById('ficha-linea').innerHTML = `<div class="lt-wrap"><div class="lt">${
    LT_CARRILES.map(([k, lab]) => `<div class="lt-carril"><span class="lt-lab">${lab}</span><div class="lt-pista">${
      porCarril[k].map(({e, cfg, p}) => `<div class="lt-m${cfg.hito ? ' hito' : ''}" style="left:${p}%;background:${cfg.color}"
        title="${valorTarea(String(e.fecha).slice(0, 10))}: ${escHtml(e.tipo)}${e.detalle ? '. ' + fichaTexto(e.detalle) : ''}"></div>`).join('')
    }</div></div>`).join('')}
    <div class="lt-eje"><div class="lt-pista">${ticks.map(t => {
      // El primero y el último se alinean hacia adentro: centrados quedaban cortados.
      const tr = t.p > 96 ? 'translateX(-100%)' : t.p < 3 ? 'translateX(0)' : 'translateX(-50%)';
      return `<div class="lt-tick" style="left:${t.p}%;transform:${tr}">${t.txt}</div>`;
    }).join('')}</div></div></div></div>` +
    LT_CARRILES.map(([k, lab]) => {
      const tipos = Object.entries(LT_TIPOS).filter(([t, c]) => c.carril === k && hay.has(t));
      return tipos.length ? `<div class="lt-ref"><b>${lab}</b>${tipos.map(([t, c]) => `<span>${punto(c)}${t}</span>`).join('')}</div>` : '';
    }).join('');
}

// --- Rentabilidad del animal en la ficha -------------------------------------
let chartFichaRent = null;                // la lista de sus dos gráficos
const fichaRomper = c => [c].flat().forEach(g => g && g.destroy());

function pintarFichaRent(r) {
  const card = document.getElementById('ficha-rent-card'), grafico = document.getElementById('ficha-rent-grafico');
  // El gráfico se saca siempre primero: podía quedar el de otra vaca debajo de un panel que dice que no hay producción.
  grafico.hidden = true;
  fichaRomper(chartFichaRent); chartFichaRent = null;
  // Con error se oculta: un panel de plata que no se pudo calcular es peor que no mostrarlo.
  if (!r || r.error) { card.hidden = true; return; }
  card.hidden = false;
  const res = r.resumen || {}, pr = r.precios || {}, esp = r.espera_primer_parto;
  const periodo = `Del ${valorTarea(r.desde)} al ${valorTarea(r.hasta)}`;
  document.getElementById('ficha-rent-aviso').innerHTML = [pr.aviso_mixer, pr.aviso_estimado, r.falta].filter(Boolean)
    .map(a => `<p class="rend-info">${cvAviso(fichaTexto(a))}</p>`).join('');
  const cifras = lista => { document.getElementById('ficha-rent-cuerpo').innerHTML = `<div class="rcs-cifras">${entCifras(lista)}</div>`; };

  // Vaquillona que todavía no produce: el dato es cuánto lleva comiendo sin haber empezado.
  if (!r.produce) {
    cifras([
      ['Producción', '0 litros', `${periodo}.`],
      esp ? ['Edad', `${Math.floor(esp.meses_edad / 12)} años y ${esp.meses_edad % 12} meses`,
        `La referencia de primer parto es ${esp.meses_referencia} meses.`] : null,
      esp ? ['Atraso del primer parto', `${esp.meses_atraso} ${esp.meses_atraso === 1 ? 'mes' : 'meses'}`,
        esp.meses_atraso ? 'Comiendo sin producir.' : 'Está en tiempo.'] : null,
    ]);
    if (esp) document.getElementById('ficha-rent-cuerpo').innerHTML += `<p class="rend-que">Cada día sin parir cuesta comida y no da ingreso.
      Cuánto, no se puede decir acá: a su grupo de recría no le llega un costo diario del mixer. Se resuelve eligiendo su lote en
      Alimentación, «Conciliación de grupos».</p>`;
    return;
  }

  const hayPlata = res.margen != null;
  cifras([
    ['Margen sobre alimentación', hayPlata ? pesos(res.margen) : '—', hayPlata ? `En ${res.dias_valorizados} días con costo.` : 'Sin costo o sin precios.'],
    ['Margen por día', hayPlata ? pesos(res.margen_dia) : '—',
      hayPlata ? `${pesos(res.ingreso)} de leche menos ${pesos(res.costo)} de comida en el período.` : ''],
    ['Litros libres por día', litros(res.litros_libres_dia), `De ${litros(res.litros_dia)} que produce.`],
    ['Le cuesta cada litro', res.costo_por_litro == null ? '—' : pesos(res.costo_por_litro),
      res.precio_litro == null ? '' : `La usina paga ${pesos(res.precio_litro)}.`],
  ]);

  const semanas = r.semanas || [], sem = semanas.filter(s => s.margen_dia != null);
  if (!sem.length) return;
  grafico.hidden = false;
  // `r.acumulado` viene alineado a TODAS las semanas, también las que no se valorizaron.
  const acum = sem.map(s => (r.acumulado || [])[semanas.indexOf(s)] ?? null);
  const opciones = (leyenda, eje) => {
    const o = baseOpts(leyenda);
    o.interaction = { mode: 'index', intersect: false };
    o.scales.x.ticks = { maxRotation: 0, autoSkipPadding: 12 };
    o.scales.y.title = { display: true, text: eje };
    // Los días en leche ubican cada semana en la curva de lactancia, que es lo que explica el movimiento.
    o.plugins.tooltip = { callbacks: { title: it => {
      const s = sem[it[0].dataIndex];
      return [`Semana del ${valorTarea(s.desde)}`, [s.dim != null ? `${s.dim} días en leche` : '', s.grupo].filter(Boolean).join(', ')].filter(Boolean);
    } } };
    return o;
  };
  const labels = sem.map(s => etiquetaDia(s.desde)), barra = { borderWidth: 0, maxBarThickness: 30 };
  const o = opciones(true, 'Litros por día');
  o.scales.x.stacked = o.scales.y.stacked = true;
  const o2 = opciones(false, 'Pesos');
  o2.scales.y.ticks = { callback: v => Math.abs(v) >= 1e6 ? `${fmt(v / 1e6)} M` : fmt(v) };
  o2.plugins.tooltip.callbacks.label = it => ` ${pesos(it.parsed.y)}`;
  chartFichaRent = [
    dibujar('chart-ficha-rent', null, { type: 'bar', data: { labels, datasets: [
      { ...barra, label: 'Quedan libres', data: sem.map(s => s.litros_libres), backgroundColor: SERIES[0] },
      { ...barra, label: 'Pagan la comida', backgroundColor: SERIES[1],
        data: sem.map(s => s.litros_dia != null && s.litros_libres != null ? +(s.litros_dia - s.litros_libres).toFixed(1) : null) },
    ] }, options: o }),
    dibujar('chart-ficha-rent-acum', null, { type: 'line', data: { labels, datasets: [
      { label: 'Margen acumulado', data: acum, borderColor: SERIES[0], backgroundColor: SERIES[0], borderWidth: 2, pointRadius: 2 },
    ] }, options: o2 }),
  ];
  const huecos = semanas.length - sem.length, dias = r.dias_sin_costo, sinLote = r.grupos_sin_lote || [];
  document.getElementById('ficha-rent-pie').textContent = `${periodo}: ${res.semanas_valorizadas} de ${res.semanas} semanas con costo.` +
    (huecos ? ` Las otras ${huecos} quedan afuera: tienen pocos días con descarga del mixer, y un día sin descarga no es comida gratis.` : '') +
    (dias ? ` Además faltó la descarga de su lote en ${dias} ${dias === 1 ? 'día suelto' : 'días sueltos'}.` : '') +
    (sinLote.length ? ` Pasó por rodeos sin lote del mixer: ${sinLote.join(', ')}.` : '');
}

function pintarFichaHerencia(h, aviso) {
  const card = document.getElementById('ficha-herencia-card');
  if (!h) { card.hidden = true; return; }
  card.hidden = false;
  document.getElementById('ficha-herencia-aviso').innerHTML = aviso ? cvAviso(fichaTexto(aviso)) : '';

  const bloque = a => {
    const esToro = a.clase === 'toro';
    const ident = a.id == null ? 'Sin cargar' : esToro ? escHtml(a.id) : enlaceRP(a.id) ?? escHtml(a.id);
    // Salud: filas ya explicadas por el backend (rasgos del toro o historia de la vaca). Con percentil va la barra: más larga es peor.
    const salud = (a.salud || []).map(s => `<div class="fic-rasgo"><b>${escHtml(s.label)}</b>
      ${s.percentil == null ? '' : fichaBarra(s.percentil)}<span>${fichaTexto(s.detalle || s.texto)}</span></div>`).join('');
    const prod = Object.entries(a.produccion || {}).filter(([, v]) => v != null)
      .map(([k, v]) => `<div><dt>${escHtml(PROD_LABEL[k] || k)}</dt><dd>${escHtml(fmt(v))}</dd></div>`).join('');
    return `<section class="rend-g"><h3>${escHtml(a.parentesco)}: ${ident}</h3>
      <p class="rend-que">Aporta el ${escHtml(a.aporte)}% de los genes. ${esToro ? 'Dato genético, del catálogo de toros.' : 'Dato medido en este tambo.'}</p>
      ${a.simulado ? `<p class="rend-info">${cvAviso('Datos ficticios, no sirven para decidir.')}</p>` : ''}
      ${a.riesgo == null ? `<p class="rend-info">${fichaTexto(a.motivo || 'Sin datos de salud.')}</p>`
        : `<div class="fic-rasgo"><b>Riesgo de enfermar: ${Math.round(a.riesgo)} de 100</b>${fichaBarra(a.riesgo)}</div>${salud}`}
      ${prod ? `<dl class="fic-datos">${prod}</dl>` : a.nota_produccion ? `<p class="rend-que">${fichaTexto(a.nota_produccion)}</p>` : ''}
    </section>`;
  };
  const r = h.riesgo_enfermar, ramas = h.ramas || [];
  document.getElementById('ficha-herencia-cuerpo').innerHTML = `
    <div class="rcs-cifras">${entCifras([['Riesgo heredado de enfermar', r == null ? '—' : `${Math.round(r)} de 100`,
      ramas.length ? `Calculado con ${ramas.length > 1 ? 'el padre y la madre' : ramas[0] === 'padre' ? 'el padre solo' : 'la madre sola'}. Más alto es peor.`
        : 'Sin datos de sus padres.']])}</div>
    <h3 class="fic-nivel">Padres</h3><div class="rend-grilla">${(h.padres || []).map(bloque).join('')}</div>
    <h3 class="fic-nivel">Abuelos</h3><p class="rend-que">Su aporte ya está adentro del de cada padre: no se suma.</p>
    <div class="rend-grilla fic-abuelos">${(h.abuelos || []).map(bloque).join('')}</div>`;
}

function pintarFichaEventos(eventos) {
  document.getElementById('ficha-eventos-cuerpo').innerHTML = !eventos.length ? '<p class="rend-info">No tiene eventos cargados.</p>'
    : `<div class="rend-tabla rcs-lista">${mxTabla(['Fecha', 'Evento', 'Detalle'], eventos.map(e =>
      [valorTarea(String(e.fecha).slice(0, 10)), escHtml(e.tipo), e.detalle ? fichaTexto(e.detalle) : '—']), [1, 2])}</div>`;
}

// Una serie en el tiempo, para la producción y los test de leche. `datos` = [{fecha, v}]; null si no hay nada que dibujar.
function fichaSerie(id, datos, unidad, { dec = 1, puntos = false, cero = true, series } = {}) {
  const con = (series || [{ label: unidad, datos }]);
  const fechas = [...new Set(con.flatMap(s => s.datos.map(d => d.fecha)))].sort();
  const o = baseOpts(con.length > 1);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.x.ticks = { maxRotation: 0, autoSkipPadding: 14 };
  o.scales.y.beginAtZero = cero;
  o.plugins.tooltip = { callbacks: { title: it => valorTarea(fechas[it[0].dataIndex]),
    label: it => ` ${con.length > 1 ? it.dataset.label + ': ' : ''}${entNum(it.parsed.y, dec)}${unidad === '%' ? '%' : ' ' + unidad}` } };
  return dibujar(id, null, { type: 'line', options: o, data: { labels: fechas.map(etiquetaDia), datasets: con.map((s, i) => {
    const por = new Map(s.datos.map(d => [d.fecha, d.v]));
    return { label: s.label, data: fechas.map(f => por.get(f) ?? null), borderColor: SERIES[i * 6], backgroundColor: SERIES[i * 6],
      borderWidth: 2, pointRadius: puntos ? 4 : 1.5, spanGaps: puntos };
  }) } });
}
const fichaValores = (filas, campo, por = 1) => filas.filter(d => d[campo] != null).map(d => ({ fecha: d.fecha, v: Number(d[campo]) * por }));

function pintarFichaProduccion(produccion) {
  const datos = fichaValores(produccion, 'kg');
  fichaRomper(chartFichaProd); chartFichaProd = null;
  document.getElementById('ficha-prod-caja').hidden = !datos.length;
  document.getElementById('ficha-prod-info').textContent = !datos.length ? 'No tiene leche registrada en los últimos 60 días.'
    : `${datos.length} ${datos.length === 1 ? 'día' : 'días'} con leche registrada, del ${valorTarea(datos[0].fecha)} al ${valorTarea(datos[datos.length - 1].fecha)}.`;
  if (datos.length) chartFichaProd = fichaSerie('chart-ficha-prod', datos, 'kg');
}

function pintarFichaBcs(bcs) {
  const con = bcs.filter(b => b.del != null), antes = con.some(b => b.del < 0), ultima = bcs[bcs.length - 1];
  document.getElementById('ficha-bcs-que').textContent = `Última lectura: ${fmtDec(ultima.score, 2)} el ${valorTarea(ultima.fecha)}.` +
    (!con.length ? ' Todavía no parió, así que no se pueden ubicar por días en leche.'
      : antes ? ' Lo que queda a la izquierda del cero es de antes de su último parto.' : '');
  document.getElementById('ficha-bcs-caja').hidden = !con.length;
  fichaRomper(chartFichaBcs); chartFichaBcs = null;
  if (!con.length) return;
  const o = baseOpts(false);
  o.scales.x = { ...o.scales.x, title: { display: true, text: 'Días desde el último parto' } };
  o.scales.y = { ...o.scales.y, beginAtZero: false, min: 1, max: 5, title: { display: true, text: 'Condición corporal, de 1 a 5' } };
  o.plugins.tooltip = { callbacks: { label: it => ` ${fmtDec(it.parsed.y, 2)} el ${valorTarea(con[it.dataIndex].fecha)}, a los ${it.parsed.x} días` } };
  chartFichaBcs = dibujar('chart-ficha-bcs', null, { type: 'scatter', options: o, data: { datasets: [
    { label: 'Condición corporal', data: con.map(b => ({ x: b.del, y: b.score })), backgroundColor: SERIES[0], pointRadius: 3.5 }] } });
}

// Cada medida en su gráfico: juntas en un solo eje, las células (cientos) aplastaban la grasa y la proteína (3 o 4).
function pintarFichaTest(diario, controles) {
  fichaRomper(chartFichaTest);
  chartFichaTest = [];
  const uno = (que, id, datos, unidad, op) => {
    const hay = (op && op.series ? op.series.some(s => s.datos.length) : datos.length) > 0;
    document.getElementById(`ficha-${que}-cont`).hidden = !hay;
    if (hay) chartFichaTest.push(fichaSerie(id, datos, unidad, op));
    return hay;
  };
  const hay = [
    uno('celulas', 'chart-ficha-celulas', fichaValores(controles, 'scc'), 'mil células', { dec: 0, puntos: true }),
    uno('solidos', 'chart-ficha-solidos', [], '%', { dec: 2, puntos: true, cero: false, series: [
      { label: 'Grasa', datos: fichaValores(controles, 'grasa') }, { label: 'Proteína', datos: fichaValores(controles, 'proteina') }] }),
    uno('cond', 'chart-ficha-cond', fichaValores(diario, 'cond_max'), 'de conductividad', { dec: 0, cero: false }),
    uno('leche', 'chart-ficha-leche', fichaValores(diario, 'kg'), 'kg'),
  ];
  const alarma = (campo, que) => {
    const d = diario.filter(x => x[campo]);
    return d.length ? `Alarma de ${que} en ${d.length} ${d.length === 1 ? 'día' : 'días'}, la última el ${valorTarea(d[d.length - 1].fecha)}.` : '';
  };
  document.getElementById('ficha-test-info').textContent = !hay.some(Boolean) ? 'No tiene controles lecheros ni mediciones por ordeño cargadas.'
    : [controles.length ? '' : 'No tiene controles lecheros en los últimos dos años.', alarma('alarma_cond', 'conductividad'), alarma('alarma_sangre', 'sangre')]
      .filter(Boolean).join(' ');
  document.getElementById('ficha-controles-cont').hidden = !controles.length;
  document.getElementById('ficha-controles').innerHTML = !controles.length ? '' : mxTabla(
    ['Fecha', 'Células, miles', 'Grasa', 'Proteína', 'Lactosa', 'Urea'], [...controles].reverse().map(c => [valorTarea(c.fecha), entNum(c.scc),
      ...['grasa', 'proteina', 'lactosa'].map(k => c[k] ? `${entNum(c[k], 2)}%` : '—'), c.urea ? entNum(c.urea, 1) : '—']));
}

// La ficha se pide de a partes: al buscar, solo la información general; cada otra solapa, recién cuando se la toca. El
// índice de mérito y la rentabilidad, que la primera vez tardan, contestan 202 mientras se calculan y se vuelve a preguntar.
const FICHA_REINTENTO_MS = 5000;
let fichaSeq = 0, fichaVista = null;      // fichaVista = {rp, info} del animal que está en pantalla
const fichaPedidas = new Set();           // las solapas de ese animal ya traídas (o pidiéndose)
const urlFicha = (rp, parte) => `/api/animal/ficha?rp=${encodeURIComponent(rp)}&tambo=${encodeURIComponent(tamboActual)}&parte=${parte}`;

// Qué hacer con cada solapa cuando llega lo suyo. `avisar` escribe en ella por qué no hay nada que mostrar.
const FICHA_SOLAPAS = {
  eventos: d => {
    document.getElementById('ficha-eventos-card').hidden = false;
    pintarLineaTiempo(d.eventos, fichaVista.info);
    pintarFichaEventos(d.eventos);
  },
  merito: (d, avisar) => {
    pintarFichaMerito(d.merito);
    if (!d.merito) avisar('Este animal no está entre los que compara el índice (solo entran los que están en un rodeo).');
    else if (d.merito.error) avisar('No se pudo calcular el índice: ' + d.merito.error);
  },
  produccion: d => { document.getElementById('ficha-prod-card').hidden = false; pintarFichaProduccion(d.produccion); },
  test: d => { document.getElementById('ficha-test-card').hidden = false; pintarFichaTest(d.test_diario, d.test_controles); },
  herencia: (d, avisar) => {
    pintarFichaHerencia(d.herencia, d.genetica_aviso);
    if (!d.herencia) avisar('No hay datos de sus ancestros para mostrar.');
  },
  rentabilidad: (d, avisar) => {
    pintarFichaRent(d.rentabilidad);
    if (!d.rentabilidad) avisar('No hay datos para calcular la rentabilidad de este animal.');
    else if (d.rentabilidad.error) avisar('No se pudo calcular la rentabilidad: ' + d.rentabilidad.error);
  },
};

// Saca de la pantalla todo lo del animal anterior (al buscar otro, o al cambiar de tambo).
function limpiarFicha() {
  fichaSeq++;                  // lo que todavía esté en camino se descarta
  fichaVista = null;
  fichaPedidas.clear();
  fichaRomper([chartFichaProd, chartFichaBcs, chartFichaTest, chartFichaRent].flat());
  chartFichaProd = chartFichaBcs = chartFichaTest = chartFichaRent = null;
  ['bcs', 'eventos', 'merito', 'prod', 'test', 'herencia', 'rent'].forEach(c => {
    document.getElementById(`ficha-${c}-card`).hidden = true;
  });
  document.getElementById('ficha-linea-cont').hidden = true;
  document.querySelectorAll('#ficha-resultado [data-estado]').forEach(el => { el.textContent = ''; el.hidden = true; });
  document.getElementById('ficha-resultado').hidden = true;
  document.getElementById('ficha-estado').textContent = '';
}

// Al cambiar de tambo: la ficha en pantalla es de un animal del anterior, y el mismo número en este es otro. Se saca.
function olvidarFicha() {
  limpiarFicha();
  document.getElementById('ficha-rp').value = '';
  if (location.hash.startsWith('#ficha/')) history.replaceState(null, '', '#ficha');
}

function fichaSolapa(solapa) {
  document.querySelectorAll('#ficha-tabs [data-tab]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.tab === solapa)));
  document.querySelectorAll('#ficha-resultado .ficha-panel').forEach(p => { p.hidden = p.dataset.panel !== solapa; });
  // Un gráfico que se dibujó con su solapa oculta queda de 0x0: se vuelve a medir al mostrarla.
  requestAnimationFrame(() => [chartFichaProd, chartFichaBcs, chartFichaTest, chartFichaRent].flat().forEach(c => c && c.resize()));
  fichaTraer(solapa);
}

// `deNuevo`: la repregunta sola de lo que se está calculando, que deja a la vista el aviso de por qué tarda.
async function fichaTraer(solapa, deNuevo = false) {
  if (!fichaVista || !FICHA_SOLAPAS[solapa] || fichaPedidas.has(solapa)) return;
  fichaPedidas.add(solapa);
  const mi = fichaSeq;
  const estado = document.querySelector(`#ficha-resultado [data-estado="${solapa}"]`);
  const avisar = texto => { estado.textContent = texto; estado.hidden = !texto; };
  if (!deNuevo) avisar('Leyendo…');
  try {
    const d = await pedirJSON(urlFicha(fichaVista.rp, solapa));
    if (mi !== fichaSeq) return;
    avisar('');
    FICHA_SOLAPAS[solapa](d, avisar);
  } catch (e) {
    if (mi !== fichaSeq) return;
    if (e.calentando) {
      avisar(e.message);
      setTimeout(() => { if (mi === fichaSeq) { fichaPedidas.delete(solapa); fichaTraer(solapa, true); } }, FICHA_REINTENTO_MS);
      return;
    }
    fichaPedidas.delete(solapa);
    avisar(`${String(e.message).replace(/\.$/, '')}. Tocá de nuevo la solapa para reintentar.`);
  }
}

async function buscarFicha() {
  const rp = document.getElementById('ficha-rp').value.trim();
  const estado = document.getElementById('ficha-estado');
  if (!rp) { estado.textContent = 'Ingresá un número de RP.'; return; }
  // La dirección dice qué vaca está en pantalla: así recargar o volver con «Atrás» la trae de nuevo.
  if (numeroDeVaca(rp)) history.replaceState(null, '', '#ficha/' + numeroDeVaca(rp));
  limpiarFicha();
  const mi = fichaSeq;         // si mientras tanto se pide otra vaca, esta respuesta se descarta
  fichaSolapa('general');
  estado.textContent = 'Buscando…';
  try {
    const d = await pedirJSON(urlFicha(rp, 'general'));
    if (mi !== fichaSeq) return;
    fichaVista = { rp, info: d.info };
    document.getElementById('ficha-resultado').hidden = false;      // visible antes de dibujar el gráfico
    pintarFichaInfo(d.info);
    document.getElementById('ficha-bcs-card').hidden = !d.bcs.length;    // sin cámara BCS no hay gráfico vacío
    if (d.bcs.length) pintarFichaBcs(d.bcs);
    estado.textContent = '';
  } catch (e) {
    if (mi !== fichaSeq) return;
    estado.textContent = e.message;
  }
}
document.getElementById('ficha-buscar').addEventListener('click', buscarFicha);
document.getElementById('ficha-rp').addEventListener('keydown', e => { if (e.key === 'Enter') buscarFicha(); });
document.getElementById('ficha-tabs').addEventListener('click', e => {
  const b = e.target.closest('[data-tab]');
  if (b) fichaSolapa(b.dataset.tab);
});

// La Ficha Animal de un número que llegó por la dirección («#ficha/1835»: «Ver la ficha completa» o un enlace aparte).
function abrirFichaDe(rp) {
  cerrarHistorialVaca();   // si el enlace estaba en la ventana de la vaca
  document.getElementById('ficha-rp').value = String(rp);
  window.scrollTo(0, 0);
  buscarFicha();
}

// El «Ver la ficha completa» de la ventana de la vaca (static/js/historial_vaca.js): solo para quien tiene esa página.
function hvFichaCompleta(rp) { return PAGINAS.includes('ficha') ? `#ficha/${rp}` : null; }

