// --- Índice de mérito y línea de tiempo --------------------------------------
// Cada tipo de evento con su color y su carril. Los carriles agrupan por lo que
// el que mira está buscando: la carrera reproductiva, la sanitaria y el manejo.
const LT_TIPOS = {
  'Parto':                 {carril: 'repro',  color: '#4f9a94', hito: true},
  'Inseminación':          {carril: 'repro',  color: '#2f7ec1', hito: false},
  'Celo':                  {carril: 'repro',  color: '#7fb2d9', hito: false},
  'Control de gestación':  {carril: 'repro',  color: '#8a6fc9', hito: false},
  'Diagnóstico':           {carril: 'salud',  color: '#b3382c', hito: false},
  'Cambio de grupo':       {carril: 'manejo', color: '#8b949e', hito: false},
  'Cambio de transponder': {carril: 'manejo', color: '#5c6570', hito: false},
  'Entrada':               {carril: 'manejo', color: '#d9a066', hito: true},
  'Salida':                {carril: 'manejo', color: '#7a2d24', hito: true},
};
const LT_CARRILES = [
  ['repro',  'Reproducción'],
  ['salud',  'Sanidad'],
  ['manejo', 'Manejo'],
];
const EJES_LABEL = {
  produccion: ['Producción', 'litros por día contra las vacas de su misma lactancia'],
  sanidad: ['Sanidad', 'episodios por año de exposición, contra el rodeo'],
  fertilidad: ['Fertilidad', 'intervalo entre partos, edad al primer parto y servicios por preñez'],
  longevidad: ['Longevidad', 'lactancias sostenidas por año de carrera'],
};

function pintarFichaMerito(m) {
  const card = document.getElementById('ficha-merito-card');
  if (!m || m.error) { card.hidden = true; return; }
  card.hidden = false;
  const cuerpo = document.getElementById('ficha-merito-cuerpo');
  const esc = m.escala || {};

  // --- El número, con su ubicación en el rodeo -----------------------------
  let cab;
  if (m.score == null) {
    cab = `<div class="kpis" style="margin-top:10px">
      <div class="tile" style="grid-column:1/-1;border-top-color:var(--muted)">
        <div class="label">Índice de mérito</div>
        <div class="value" style="font-size:16px">Sin índice</div>
        <div class="label">${escHtml(m.sin_indice || '')}</div></div></div>`;
  } else {
    // Contra qué se compara: sin los cuartiles del rodeo, un 70 no dice nada.
    const ubic = esc.p50 == null ? '' :
      (m.score >= esc.p90 ? `entre el 10% mejor del rodeo`
       : m.score >= esc.p75 ? `en el cuarto superior`
       : m.score >= esc.p50 ? `por encima de la mediana`
       : m.score >= esc.p25 ? `por debajo de la mediana`
       : `en el cuarto inferior`);
    const color = m.score >= (esc.p75 ?? 75) ? 'var(--good)'
                : m.score >= (esc.p25 ?? 25) ? 'var(--warning)' : 'var(--critical)';
    cab = `<div class="kpis" style="margin-top:10px">
      <div class="tile" style="border-top-color:${color}">
        <div class="label">Índice de mérito</div>
        <div class="value" style="font-size:30px">${m.score}<span style="font-size:14px;opacity:.6"> / 100</span></div>
        <div class="label">${ubic}${esc.n ? ` · ${fmt(esc.n)} vacas comparadas` : ''}</div></div>
      <div class="tile"><div class="label">Confianza</div>
        <div class="value" style="font-size:17px">${escHtml(m.confianza)}</div>
        <div class="label">${m.ejes_medidos} de ${m.ejes_totales} ejes · ${m.peso_cubierto}% del peso
          ${m.comparable ? '' : '<b style="color:var(--critical)">· no comparable con otro animal</b>'}</div></div>
      <div class="tile"><div class="label">Mediana del rodeo</div>
        <div class="value" style="font-size:17px">${esc.p50 ?? '—'}</div>
        <div class="label">p25 ${esc.p25 ?? '—'} · p75 ${esc.p75 ?? '—'} · p90 ${esc.p90 ?? '—'}</div></div>
      <div class="tile"><div class="label">Vida</div>
        <div class="value" style="font-size:17px">${(m.vida.anios_vida ?? '—')} años</div>
        <div class="label">${m.vida.n_partos} parto(s) · ${m.vida.n_celos} celos ·
          ${m.vida.n_servicios} servicios</div></div>
    </div>`;
  }

  // --- Los cuatro ejes, con vúmetro y su peso REAL -------------------------
  // Color por tramo, con los cuartiles del rodeo como corte: es lo que el
  // número significa. El p25/p75 salen del rodeo, no de umbrales inventados.
  const colorEje = v => v == null ? 'var(--muted)'
    : v >= (esc.p75 ?? 75) ? 'var(--good)'
    : v >= (esc.p25 ?? 25) ? 'var(--warning)' : 'var(--critical)';

  const ejes = Object.entries(EJES_LABEL).map(([k, [lab, sub]]) => {
    const v = m.ejes[k], ap = (m.aporte_real || {})[k];
    const det = (m.detalle || {})[k] || {};
    // `.vu` es una grilla de DOS columnas: el label y la barra van envueltos en
    // un solo div (columna 1) y el valor va aparte (columna 2). Con los tres
    // sueltos, el valor cae a una segunda fila debajo de la barra.
    return `<div class="vu vu-sis vu-solido${v == null ? ' sin' : ''}">
        <div>
          <div class="vu-lab"><b>${lab}</b>
            <span class="aviso">${v == null ? 'excluido' : `peso ${ap}%`}</span></div>
          <div class="vu-pista"><div class="vu-fill"
            style="width:${v == null ? 0 : v}%;background-color:${colorEje(v)}"></div></div>
        </div>
        <div class="vu-val">${v == null ? '—' : v.toFixed(0) + ' / 100'}</div>
      </div>
      <div class="her-txt" style="margin:-2px 0 9px 0">${escHtml(det.texto || '')}
        <span class="aviso">(${sub})</span></div>`;
  }).join('');

  cuerpo.innerHTML = cab + `<div class="aten2-vu" style="margin-top:14px">
    <div class="aten2-vu-tit"><span>Los cuatro ejes</span><span>0 – 100</span></div>
    ${ejes}</div>` + pintarMeritoExtra(m);
}

// Datos de la vida que NO puntúan pero que el que selecciona quiere ver.
function pintarMeritoExtra(m) {
  const v = m.vida || {};
  const items = [];
  if (v.primer_parto) items.push(['Primer parto', v.primer_parto]);
  if (v.ultimo_parto) items.push(['Último parto', v.ultimo_parto]);
  if (v.mellizos) items.push(['Partos con mellizos', v.mellizos]);
  if (v.partos_sin_ternero) {
    items.push(['Partos sin ternero cargado',
      `${v.partos_sin_ternero} <span class="aviso">(dato faltante, no un mortinato)</span>`]);
  }
  if (v.n_servicios) {
    items.push(['Servicios / preñeces', `${v.n_servicios} / ${v.n_concepciones}`]);
  }
  if (v.salida) items.push(['Salida del rodeo', v.salida]);
  if (!items.length) return '';
  return `<div class="her-nota" style="margin-top:12px">
    <b>Otros datos de su vida</b> (no entran al índice)<br>` +
    items.map(([l, x]) => `${l}: <b>${x}</b>`).join(' · ') + `</div>`;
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
  const t1 = fin > new Date(Math.max(...fechas)) ? fin : new Date(Math.max(...fechas));
  const span = Math.max(1, t1 - t0);
  const pos = d => 100 * (d - t0) / span;

  const porCarril = {};
  LT_CARRILES.forEach(([k]) => { porCarril[k] = []; });
  evs.forEach(e => {
    const cfg = LT_TIPOS[e.tipo] || {carril: 'manejo', color: '#8b949e', hito: false};
    (porCarril[cfg.carril] || porCarril.manejo).push({e, cfg, p: pos(fx(e.fecha))});
  });

  // Ticks: uno por año, más el nacimiento.
  const ticks = [];
  for (let y = t0.getFullYear(); y <= t1.getFullYear(); y++) {
    const d = new Date(y, 0, 1);
    if (d >= t0 && d <= t1) ticks.push({p: pos(d), txt: String(y)});
  }

  const carriles = LT_CARRILES.map(([k, lab]) => {
    const marcas = (porCarril[k] || []).map(({e, cfg, p}) =>
      `<div class="lt-m${cfg.hito ? ' hito' : ''}" style="left:${p}%;background:${cfg.color}"
         title="${escHtml(e.fecha)} · ${escHtml(e.tipo)}${e.detalle ? ' — ' + escHtml(e.detalle) : ''}"></div>`
    ).join('');
    return `<div class="lt-carril"><span class="lt-lab">${lab}</span>
      <div class="lt-pista">${marcas}</div></div>`;
  }).join('');

  document.getElementById('ficha-linea').innerHTML = `
    <div class="lt-wrap"><div class="lt">
      ${carriles}
      <div class="lt-carril" style="height:0;margin:0"><div class="lt-pista"></div></div>
      <div class="lt-eje"><div class="lt-pista" style="position:relative;left:96px;right:6px;height:100%">
        ${ticks.map(t => {
          // Los ticks van centrados sobre su marca, pero el primero y el último
          // se saldrían del contenedor y quedaban cortados ("20" en vez de
          // "2026"): en los bordes se alinean hacia adentro.
          const tr = t.p > 96 ? 'translateX(-100%)' : t.p < 3 ? 'translateX(0)' : 'translateX(-50%)';
          return `<div class="lt-tick" style="left:${t.p}%;transform:${tr}">${t.txt}</div>`;
        }).join('')}
      </div></div>
    </div></div>
    <div class="lt-ref">
      ${Object.entries(LT_TIPOS).map(([t, c]) =>
        `<span><i class="${c.hito ? 'hito' : ''}" style="background:${c.color}"></i>${t}</span>`).join('')}
    </div>
    <span class="aviso" style="display:block;margin-top:8px">La distancia entre dos marcas es
      tiempo real: tres celos en un mes se ven juntos y tres celos en tres años, separados. El eje
      arranca en el <b>nacimiento</b>${info && info.nacimiento ? ` (${info.nacimiento})` : ''}, así
      que el tramo vacío del principio es la crianza.</span>`;
}

// --- Rentabilidad del animal en la ficha -------------------------------------
let chartFichaRent = null;

function pintarFichaRent(r) {
  const card = document.getElementById('ficha-rent-card');
  if (!r || r.error) {
    // Con error se oculta: un panel de plata que no se pudo calcular es peor
    // que no mostrarlo. El motivo queda en el log del servidor.
    card.hidden = true;
    // El gráfico se oculta explícitamente: si venía de otra vaca que sí
    // producía, quedaría el canvas anterior debajo de un panel que dice que no
    // hay producción.
    document.getElementById('ficha-rent-grafico').hidden = true;
    if (chartFichaRent) { chartFichaRent.destroy(); chartFichaRent = null; }
    return;
  }
  card.hidden = false;
  const res = r.resumen || {}, pr = r.precios || {};
  const avisos = [];
  if (pr.aviso_mixer) avisos.push(`<b style="color:var(--critical)">⚠ ${escHtml(pr.aviso_mixer)}</b>`);
  if (pr.aviso_estimado) {
    avisos.push(`<span class="chip rojo">Estimado</span> <b style="color:var(--critical)">${escHtml(pr.aviso_estimado)}</b>`);
  }
  if (r.falta) avisos.push(`<b>${escHtml(r.falta)}</b>`);
  document.getElementById('ficha-rent-aviso').innerHTML =
    avisos.map(a => `<div class="aviso" style="padding:3px 0">${a}</div>`).join('');

  const cuerpo = document.getElementById('ficha-rent-cuerpo');

  // --- Caso vaquillona que todavía no produce -----------------------------
  // No hay ni un litro que graficar, y el dato importante es otro: cuánto lleva
  // comiendo sin haber empezado a producir. Es donde este panel dice más.
  const esp = r.espera_primer_parto;
  if (!r.produce) {
    cuerpo.innerHTML = `
      <div class="kpis">
        <div class="tile" style="border-top-color:var(--warning)">
          <div class="label">Producción en el período</div>
          <div class="value">0 litros</div>
          <div class="label">${r.desde} a ${r.hasta}</div></div>
        ${esp ? `
        <div class="tile" style="border-top-color:var(--warning)">
          <div class="label">Edad</div>
          <div class="value">${Math.floor(esp.meses_edad / 12)} a ${esp.meses_edad % 12} m</div>
          <div class="label">referencia de primer parto: ${esp.meses_referencia} meses</div></div>
        <div class="tile" style="border-top-color:${esp.meses_atraso ? 'var(--critical)' : 'var(--good)'}">
          <div class="label">Atraso sobre el primer parto</div>
          <div class="value">${esp.meses_atraso} ${esp.meses_atraso === 1 ? 'mes' : 'meses'}</div>
          <div class="label">${esp.meses_atraso ? 'comiendo sin producir' : 'en tiempo'}</div></div>` : ''}
      </div>
      ${esp ? `<p class="explica" style="margin-top:12px"><b>Lectura.</b> ${escHtml(esp.texto)}
        Una vaquillona que no parió no genera ingreso pero sí costo todos los días, así que el
        atraso <b>es plata</b>. No se puede poner el número exacto acá: su grupo de recría no
        recibe descargas registradas del mixer con lote asignado, así que no hay un costo diario
        que imputarle. Se resuelve mapeando ese lote en «Conciliación de grupos».</p>` : ''}`;
    // El gráfico se oculta explícitamente: si venía de otra vaca que sí
    // producía, quedaría el canvas anterior debajo de un panel que dice que no
    // hay producción.
    document.getElementById('ficha-rent-grafico').hidden = true;
    if (chartFichaRent) { chartFichaRent.destroy(); chartFichaRent = null; }
    return;
  }

  // --- Caso vaca en producción --------------------------------------------
  const hayPlata = res.margen != null;
  cuerpo.innerHTML = `
    <div class="kpis">
      <div class="tile" style="border-top-color:${hayPlata && res.margen >= 0 ? 'var(--good)' : 'var(--critical)'}">
        <div class="label">Margen sobre alimentación</div>
        <div class="value">${hayPlata ? pesos(res.margen) : '—'}</div>
        <div class="label">${hayPlata ? `en ${res.dias_valorizados} días valorizados` : 'sin precios'}</div></div>
      <div class="tile"><div class="label">Por día</div>
        <div class="value">${hayPlata ? pesos(res.margen_dia) : '—'}</div>
        <div class="label">${hayPlata ? `${pesos(res.ingreso)} de leche − ${pesos(res.costo)} de comida` : ''}</div></div>
      <div class="tile"><div class="label">Litros libres por día</div>
        <div class="value">${res.litros_libres_dia == null ? '—' : litros(res.litros_libres_dia)}</div>
        <div class="label">de ${litros(res.litros_dia)} que produce</div></div>
      <div class="tile"><div class="label">Le cuesta el litro</div>
        <div class="value">${res.costo_por_litro == null ? '—' : pesos(res.costo_por_litro)}</div>
        <div class="label">la usina paga ${pesos(res.precio_litro)}</div></div>
    </div>`;

  const sem = (r.semanas || []).filter(s => s.margen_dia != null);
  document.getElementById('ficha-rent-grafico').hidden = !sem.length;
  if (!sem.length) return;

  // Reconstruir el acumulado alineado a las semanas graficadas: `r.acumulado`
  // viene alineado a TODAS las semanas, incluidas las que no se valorizaron.
  const idx = new Map((r.semanas || []).map((s, i) => [s.semana, i]));
  const acum = sem.map(s => (r.acumulado || [])[idx.get(s.semana)] ?? null);

  const o = baseOpts(true);
  o.scales.x.stacked = true;
  o.scales.y.stacked = true;
  o.scales.y.title = { display: true, text: 'litros / día' };
  o.plugins = o.plugins || {};
  // El DEL en el tooltip: ubica cada semana en la curva de lactancia, que es lo
  // que explica el movimiento (una vaca recién parida produce poco y su margen
  // es bajo sin que nada esté mal).
  o.plugins.tooltip = {
    callbacks: {
      afterTitle: (items) => {
        const s = sem[items[0].dataIndex];
        return [`${s.desde} a ${s.hasta}`,
                s.dim != null ? `DEL ${s.dim} · ${s.grupo || ''}` : (s.grupo || '')].filter(Boolean);
      },
    },
  };
  chartFichaRent = dibujar('chart-ficha-rent', chartFichaRent, {
    data: {
      labels: sem.map(s => s.semana),
      datasets: [
        { type: 'bar', label: 'Litros libres', data: sem.map(s => s.litros_libres),
          backgroundColor: '#4f9a94', borderWidth: 0, maxBarThickness: 30, borderRadius: 3,
          order: 3 },
        { type: 'bar', label: 'Se van en el alimento',
          data: sem.map(s => s.litros_dia != null && s.litros_libres != null
            ? +(s.litros_dia - s.litros_libres).toFixed(1) : null),
          backgroundColor: '#b3382c', borderWidth: 0, maxBarThickness: 30, borderRadius: 3,
          order: 3 },
        { type: 'line', label: 'Margen acumulado', yAxisID: 'y1', data: acum,
          borderColor: '#d9a066', borderWidth: 2.5, pointRadius: 2.5, tension: .35,
          fill: true, backgroundColor: 'rgba(217,160,102,.13)', order: 1 },
      ],
    },
    options: { ...o, scales: { ...o.scales,
      y1: { position: 'right', beginAtZero: true, grid: { drawOnChartArea: false },
            title: { display: true, text: '$ acumulado' },
            ticks: { callback: v => (Math.abs(v) >= 1e6
              ? (v / 1e6).toLocaleString('es-AR', {maximumFractionDigits: 1}) + ' M'
              : (v / 1000).toLocaleString('es-AR', {maximumFractionDigits: 0}) + ' k') } } } },
  });

  const huecos = (r.semanas || []).length - sem.length;
  document.getElementById('ficha-rent-pie').innerHTML =
    `Período: <b>${r.desde}</b> a <b>${r.hasta}</b>. ${res.semanas_valorizadas} de ` +
    `${res.semanas} semana(s) valorizadas` +
    (huecos ? `; ${huecos} quedaron afuera del gráfico por no tener suficientes días con ` +
              `descarga registrada — un día sin descarga no es un día de ayuno, así que se ` +
              `excluye en vez de contarse como comida gratis.` : '.') +
    (r.dias_sin_costo ? ` ${r.dias_sin_costo} día(s) sueltos sin descarga a su lote.` : '') +
    // Los paréntesis importan: sin ellos `A + B.length ? C : D` se agrupa como
    // `(A + B.length) ? C : D` y todo el texto anterior se pierde.
    ((r.grupos_sin_lote || []).length
      ? ` Grupos sin lote asignado por los que pasó: ` +
        `<b>${r.grupos_sin_lote.map(escHtml).join(', ')}</b>.`
      : '');
}

function pintarFichaHerencia(h, aviso) {
  const card = document.getElementById('ficha-herencia-card');
  if (!h) { card.hidden = true; return; }
  card.hidden = false;
  document.getElementById('ficha-herencia-aviso').innerHTML = aviso
    ? `<b style="color:var(--critical)">⚠ ${escHtml(aviso)}</b>` : '';

  const bloque = a => {
    const esToro = a.clase === 'toro';
    const ident = a.id == null ? '—' : (esToro ? escHtml(a.id) : 'RP ' + a.id);
    const clase = esToro ? 'genético (catálogo)' : 'fenotípico (medido acá)';
    const riesgo = a.riesgo == null ? null : Math.round(a.riesgo);
    // Salud: filas ya explicadas por el backend (rasgos del toro o historia de la
    // vaca), con el MISMO layout que la tarjeta de atención — label arriba y
    // texto abajo. Sin el label dos filas de la madre salían idénticas ("sin
    // episodios en 2.02 años") y no se sabía cuál era mastitis y cuál metritis.
    // Donde hay percentil va la barrita: más larga es peor, en las dos clases.
    const salud = (a.salud || []).map(s => {
      const p = s.percentil;
      const txt = s.detalle || s.texto || '';
      return `<div class="her-fila"><div class="her-lab">${escHtml(s.label)}</div>`
        + (p == null ? '' : `<div class="vu-pista her-mini"><div class="vu-fill" style="width:${Math.max(0, Math.min(100, p))}%"></div></div>`)
        + `<div class="her-txt">${escHtml(txt)}</div></div>`;
    }).join('');
    const prod = Object.entries(a.produccion || {})
      .filter(([, v]) => v != null)
      .map(([k, v]) => `<span class="ped-prod">${escHtml(PROD_LABEL[k] || k)}: <b>${escHtml(v)}</b></span>`).join('');
    return `<div class="ped-caja${a.riesgo == null ? ' sin' : ''}">
      <div class="ped-cab">
        <div><b>${escHtml(a.parentesco)}</b> · ${ident}
          <span class="ped-clase">${clase}${a.simulado ? ' · <b style="color:var(--critical)">⚠ FICTICIO</b>' : ''}</span></div>
        <div class="ped-aporte" title="Proporción de genes que aporta.">${a.aporte}%</div>
      </div>
      ${riesgo == null
        ? `<div class="her-txt" style="opacity:.7">${escHtml(a.motivo || 'Sin datos.')}</div>`
        : `<div class="vu-pista ped-riesgo"><div class="vu-fill" style="width:${riesgo}%"></div></div>
           <div class="her-txt"><b>Riesgo de enfermar ${riesgo}/100</b></div>${salud}`}
      ${prod ? `<div class="ped-prods">${prod}</div>`
             : (a.nota_produccion ? `<div class="ped-prods"><span class="ped-prod" style="opacity:.75">${escHtml(a.nota_produccion)}</span></div>` : '')}
    </div>`;
  };

  const r = h.riesgo_enfermar;
  document.getElementById('ficha-herencia-cuerpo').innerHTML = `
    <div class="kpis" style="margin-bottom:12px">
      <div class="tile"><div class="label">Riesgo heredado de enfermar</div>
        <div class="value" style="font-size:17px">${r == null ? '—' : Math.round(r) + ' / 100'}</div>
        <div class="label">${h.ramas && h.ramas.length ? 'con: ' + h.ramas.join(' + ') : 'sin datos de ancestros'}</div></div>
    </div>
    <div class="ped-nivel">Padres — aportan el 100% entre los dos</div>
    <div class="ped-grid">${h.padres.map(bloque).join('')}</div>
    <div class="ped-nivel">Abuelos — 25% cada uno, ADENTRO del aporte de su hijo/a</div>
    <div class="ped-grid">${h.abuelos.map(bloque).join('')}</div>`;
}

function pintarFichaEventos(eventos) {
  const cont = document.getElementById('ficha-eventos-cuerpo');
  if (!eventos.length) { cont.innerHTML = '<div class="aviso">Sin eventos registrados.</div>'; return; }
  cont.innerHTML = `<div class="tabla-scroll" style="max-height:360px"><table>
    <thead><tr><th>Fecha</th><th>Evento</th><th>Detalle</th></tr></thead>
    <tbody>` + eventos.map(e => `<tr>
      <td>${String(e.fecha).slice(0, 10)}</td><td>${e.tipo}</td><td>${e.detalle || '—'}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}

function pintarFichaProduccion(produccion) {
  chartFichaProd = dibujar('chart-ficha-prod', chartFichaProd, {
    type: 'line',
    data: { labels: produccion.map(p => p.fecha), datasets: [
      { label: 'Kg/día', data: produccion.map(p => p.kg),
        borderColor: SERIES[0], backgroundColor: SERIES[0], borderWidth: 2, pointRadius: 2, tension: .2 },
    ] },
    options: baseOpts(false),
  });
}

function pintarFichaBcs(bcs) {
  chartFichaBcs = dibujar('chart-ficha-bcs', chartFichaBcs, {
    type: 'scatter',
    data: { datasets: [{ label: 'Score BCS', data: bcs.map(b => ({ x: b.del, y: b.score })),
      backgroundColor: SERIES[2], pointRadius: 3.5 }] },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { title: { display: true, text: 'Días desde el último parto (DEL)' },
             grid: { color: css('--grid') }, border: { color: css('--baseline') } },
        y: { title: { display: true, text: 'Score corporal (BCS)' }, min: 1, max: 5,
             grid: { color: css('--grid') }, border: { display: false } },
      },
    },
  });
}

function pintarFichaTest(testDiario, testControles) {
  const fechas = [...new Set([...testDiario.map(d => d.fecha), ...testControles.map(d => d.fecha)])].sort();
  const diaPorFecha = Object.fromEntries(testDiario.map(d => [d.fecha, d]));
  const ctrlPorFecha = Object.fromEntries(testControles.map(d => [d.fecha, d]));
  const serie = campo => fechas.map(f => (diaPorFecha[f] || {})[campo] ?? null);
  const serieCtrl = campo => fechas.map(f => (ctrlPorFecha[f] || {})[campo] ?? null);
  chartFichaTest = dibujar('chart-ficha-test', chartFichaTest, {
    type: 'line',
    data: { labels: fechas, datasets: [
      { label: 'Producción (kg)', data: serie('kg'), borderColor: SERIES[0], backgroundColor: SERIES[0],
        borderWidth: 2, pointRadius: 0, tension: .2, spanGaps: true },
      { label: 'Conductividad', data: serie('cond_max'), borderColor: SERIES[1], backgroundColor: SERIES[1],
        borderWidth: 1.5, pointRadius: 0, tension: .2, spanGaps: true },
      { label: 'RCS (miles)', data: serieCtrl('scc'), borderColor: SERIES[5], backgroundColor: SERIES[5],
        borderWidth: 0, pointRadius: 5, showLine: false },
      { label: '% Grasa', data: serieCtrl('grasa'), borderColor: SERIES[3], backgroundColor: SERIES[3],
        borderWidth: 0, pointRadius: 4, showLine: false },
      { label: '% Proteína', data: serieCtrl('proteina'), borderColor: SERIES[4], backgroundColor: SERIES[4],
        borderWidth: 0, pointRadius: 4, showLine: false },
    ] },
    options: baseOpts(true),
  });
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
  [chartFichaProd, chartFichaBcs, chartFichaTest, chartFichaRent].forEach(c => c && c.destroy());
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
  requestAnimationFrame(() => [chartFichaProd, chartFichaBcs, chartFichaTest, chartFichaRent].forEach(c => c && c.resize()));
  fichaTraer(solapa);
}

// `deNuevo`: la repregunta sola de lo que se está calculando, que deja a la vista el aviso de por qué tarda.
async function fichaTraer(solapa, deNuevo = false) {
  if (!fichaVista || !FICHA_SOLAPAS[solapa] || fichaPedidas.has(solapa)) return;
  fichaPedidas.add(solapa);
  const mi = fichaSeq;
  const estado = document.querySelector(`#ficha-resultado [data-estado="${solapa}"]`);
  const avisar = texto => { estado.textContent = texto; estado.hidden = !texto; };
  if (!deNuevo) avisar('Cargando…');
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
    avisar(`Error: ${e.message} · Tocá de nuevo la solapa para reintentar.`);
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
    estado.textContent = 'Error: ' + e.message;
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

