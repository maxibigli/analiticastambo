/* La ficha de una vaca (historial gráfico): producción diaria y eventos, células somáticas, reproducción y tratamientos con
   medicamentos, todo sobre el mismo eje de fechas para leerlo de corrido. Se abre al tocar un puesto (de la rueda o de la sala
   convencional, o su tarjeta) o una vaca de una lista. La comparten la web (templates/index.html) y las tablets
   (rotativa_tablet.html y sala_tablet.html).
   Datos: /api/animal/historico. El marcado está en templates/_historial_vaca.html y el estilo en static/css/historial_vaca.css.

   Se carga ANTES que el guion de la página y usa lo que ese guion (y static/js/rotativa_dibujo.js) declara, recién al abrir una
   ficha: ordenoData (la última respuesta de /api/ordeno), tamboActual, pedirJSON, css, hoyISO, menosDias, escHtml y avisoDe.
   La página lo conecta con hvEnlazar(<qué se puede tocar>); la sala convencional le pasa además de dónde salen sus filas y
   la tarjeta con lo de este ordeño. Los gráficos son de Chart.js: si no se pudo cargar (sin internet), la ficha sale igual,
   sin ellos. */
let hvChartProd = null, hvChartScc = null, hvSeq = 0, hvPluginListo = false;

// Lo que Chart.js necesita antes del primer gráfico de la ficha, una sola vez y recién cuando ya se bajó (sin internet no hay):
// los colores y la letra de la página (la web los fija al arrancar con los mismos valores; la tablet, no) y las marcas
// verticales de eventos sobre el gráfico (una por evento, con forma y fila).
function hvPrepararGraficos() {
  if (hvPluginListo || typeof Chart === 'undefined') return;
  hvPluginListo = true;
  Chart.defaults.color = css('--muted');
  Chart.defaults.borderColor = css('--grid');
  Chart.defaults.font.family = css('--lac-font-body') || 'system-ui, -apple-system, "Segoe UI", sans-serif';
  Chart.register({
    id: 'eventosVaca',
    afterDatasetsDraw(chart, _args, opts) {
      const ev = opts && opts.eventos;
      if (!ev || !ev.length || !chart.scales.x) return;
      const { ctx, chartArea, scales } = chart;
      ctx.save();
      ev.forEach(e => {
        const x = scales.x.getPixelForValue(e.idx);
        if (!(x >= chartArea.left && x <= chartArea.right)) return;
        ctx.strokeStyle = e.color; ctx.globalAlpha = 0.35; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(x, chartArea.top); ctx.lineTo(x, chartArea.bottom); ctx.stroke();
        ctx.globalAlpha = 1; ctx.setLineDash([]); ctx.fillStyle = e.color;
        const y = chartArea.top + 8 + (e.fila || 0) * 15, r = 5;
        ctx.beginPath();
        if (e.forma === 'tri') { ctx.moveTo(x, y - r); ctx.lineTo(x + r, y + r); ctx.lineTo(x - r, y + r); ctx.closePath(); }
        else if (e.forma === 'rombo') { ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath(); }
        else if (e.forma === 'cuad') { ctx.rect(x - r + 1, y - r + 1, 2 * r - 2, 2 * r - 2); }
        else { ctx.arc(x, y, r, 0, 2 * Math.PI); }
        ctx.fill();
      });
      ctx.restore();
    }
  });
}

function hvDias(desdeISO, hastaISO) {
  const out = []; let d = new Date(desdeISO + 'T00:00:00Z'); const h = new Date(hastaISO + 'T00:00:00Z');
  while (d <= h) { out.push(d.toISOString().slice(0, 10)); d = new Date(d.getTime() + 864e5); }
  return out;
}
const hvFechaCorta = iso => { const [a, m, d] = iso.split('-'); return `${d}/${m}/${a.slice(2)}`; };

function cerrarHistorialVaca() {
  document.getElementById('hv-fondo').hidden = true;
  hvSeq++;
  if (hvChartProd) { hvChartProd.destroy(); hvChartProd = null; }
  if (hvChartScc) { hvChartScc.destroy(); hvChartScc = null; }
}

// La vaca del puesto `p`. `datos`: de dónde salen las filas (por defecto, la rotativa). `ahora(p, fila, idx)`: la tarjeta
// con lo de este ordeño, que va arriba del historial.
function abrirHistorialVaca(p, datos = ordenoData, ahora = null) {
  if (!datos || !datos.rows) return;
  const idx = Object.fromEntries(datos.columns.map((c, i) => [c, i]));
  const f = datos.rows.find(r => r[idx.posicion] === p);
  if (!f) return;
  const rp = f[idx.rp];
  const titulo = rp ? `Vaca RP ${rp} · puesto ${p}` : `Puesto ${p} · sin identificar`;
  const rodeo = f[idx.grupo_nombre] || (f[idx.grupo] != null ? 'Grupo ' + f[idx.grupo] : null);
  // Sin identificar, los datos de la fila son del «comodín» de DelPro: no se muestran.
  const sub = !rp ? '' : [rodeo, f[idx.dias] != null ? f[idx.dias] + ' días en leche' : null, f[idx.reproductivo]]
    .filter(x => x).join(' · ');
  const tarjeta = ahora ? ahora(p, f, idx) : '';
  // La tarjeta ya trae el aviso (tratar, revisar, liberar): no se repite abajo.
  return abrirFichaVaca(rp, titulo, sub, tarjeta, tarjeta ? null : avisoDe(f, idx));
}

// Una vaca de una lista que ya no está en ningún puesto: solo su historial.
function abrirHistorialRp(rp) {
  return abrirFichaVaca(rp, `Vaca RP ${rp}`, '', '', null);
}

async function abrirFichaVaca(rp, titulo, sub, tarjeta, aviso) {
  const fondo = document.getElementById('hv-fondo'), cuerpo = document.getElementById('hv-cuerpo');
  document.getElementById('hv-titulo').textContent = titulo;
  document.getElementById('hv-sub').textContent = sub;
  document.getElementById('hv-ahora').innerHTML = tarjeta;
  // El enlace a la página Ficha Animal: solo donde la página dice que la hay (la web, para quien la tiene; las tablets no).
  const completa = document.getElementById('hv-completa');
  const destino = rp && typeof hvFichaCompleta === 'function' ? hvFichaCompleta(rp) : null;
  completa.hidden = !destino;
  if (destino) { completa.href = destino; completa.dataset.ficha = rp; }
  fondo.hidden = false;
  if (hvChartProd) { hvChartProd.destroy(); hvChartProd = null; }
  if (hvChartScc) { hvChartScc.destroy(); hvChartScc = null; }
  const mi = ++hvSeq;
  if (!rp) { cuerpo.innerHTML = '<div class="aviso">Esta vaca no fue identificada (sin ID): no hay historial para mostrar.</div>'; return; }
  cuerpo.innerHTML = '<div class="aviso">Cargando historial…</div>';
  try {
    const d = await pedirJSON(`/api/animal/historico?rp=${encodeURIComponent(rp)}&tambo=${encodeURIComponent(tamboActual)}`);
    if (mi !== hvSeq) return;
    hvPintar(d, aviso);
  } catch (e) {
    if (mi !== hvSeq) return;
    cuerpo.innerHTML = `<div class="aviso" style="color:var(--critical)">${e.calentando ? 'La base está ocupada, probá de nuevo en unos segundos.' : escHtml(e.message)}</div>`;
  }
}

// Quién es la vaca, bajo el título, para quien llegó desde un listado (desde la sala ya está dicho con lo del ordeño).
// De una que salió del tambo, el rodeo, los días en leche y el estado ya no dicen nada: se dice cuándo salió.
function hvQuienEs(a) {
  if (!a) return '';
  const repetido = a.con_este_numero > 1 ? `el número lo tuvieron ${a.con_este_numero} animales` : null;
  const partes = a.salida
    ? [`Salió del tambo el ${new Date(a.salida + 'T00:00:00')
        .toLocaleDateString('es-AR', { weekday: 'short', day: '2-digit', month: '2-digit', year: 'numeric' })}`, repetido]
    : [a.grupo, a.del != null ? a.del + ' días en leche' : null, a.reproductivo, repetido];
  return partes.filter(x => x).join(' · ');
}

function hvPintar(d, av) {
  const cuerpo = document.getElementById('hv-cuerpo');
  const sub = document.getElementById('hv-sub');
  if (!sub.textContent) sub.textContent = hvQuienEs(d.animal);
  const hoy = hoyISO();
  const prod = d.produccion || [], trat = d.tratamientos || [], rep = d.reproduccion || [], ctrl = d.controles || [];
  // Sin Chart.js (no hubo internet para bajarlo) la ficha sale igual, con todo lo que no es gráfico.
  const hayGraficos = typeof Chart !== 'undefined';
  const sinGraficos = '<div class="aviso">No se pudieron cargar los gráficos (hace falta internet). Lo demás de la ficha está completo.</div>';
  // Eje de fechas común: desde la primera producción conocida (o 1 año atrás) hasta hoy.
  const desde = prod.length ? prod[0].fecha : menosDias(hoy, 365);
  const labels = hvDias(desde, hoy);
  const pos = Object.fromEntries(labels.map((l, i) => [l, i]));
  const kg = new Array(labels.length).fill(null);
  prod.forEach(r => { if (r.kg > 0 && pos[r.fecha] != null) kg[pos[r.fecha]] = r.kg; });

  // Marcas de eventos (cada tipo con su forma/color/fila para que no se pisen).
  const eventos = [];
  const cCrit = css('--critical'), cAzul = '#42a5f5', cLila = '#b39ddb', cVerde = '#66bb6a', cGris = '#9e9e9e', cCian = '#26c6da';
  trat.forEach(t => { if (pos[t.fecha] != null) eventos.push({ idx: pos[t.fecha], color: cCrit, forma: 'circ', fila: 0 }); });
  rep.forEach(r => {
    if (pos[r.fecha] == null) return;
    const i = pos[r.fecha];
    if (r.tipo === 'Inseminación') eventos.push({ idx: i, color: cAzul, forma: 'tri', fila: 1 });
    else if (r.tipo === 'Celo') eventos.push({ idx: i, color: cLila, forma: 'rombo', fila: 1 });
    else if (r.tipo === 'Control de gestación') eventos.push({ idx: i, color: String(r.detalle).includes('+') ? cVerde : cGris, forma: 'cuad', fila: 2 });
    else if (r.tipo === 'Parto') eventos.push({ idx: i, color: cCian, forma: 'circ', fila: 2 });
  });

  // Recurrencia: mismo diagnóstico en el último año (dato clave para decidir).
  const hace1a = menosDias(hoy, 365), conteo = {};
  trat.forEach(t => { if (t.diagnostico && t.fecha >= hace1a) conteo[t.diagnostico] = (conteo[t.diagnostico] || 0) + 1; });
  const chips = Object.entries(conteo).sort((a, b) => b[1] - a[1])
    .map(([n, c]) => `<span class="hv-chip${c >= 3 ? ' rep' : ''}">${escHtml(n)} ×${c}</span>`).join('');

  const ultimo = tipo => { const l = rep.filter(r => r.tipo === tipo); return l.length ? l[l.length - 1] : null; };
  const partes = [];
  const parto = ultimo('Parto'), ins = ultimo('Inseminación'), pg = ultimo('Control de gestación'), celo = ultimo('Celo');
  if (parto) partes.push(`Último parto <b>${hvFechaCorta(parto.fecha)}</b>`);
  if (ins) partes.push(`Última inseminación <b>${hvFechaCorta(ins.fecha)}</b> (${escHtml(ins.detalle)})`);
  if (pg) partes.push(`Último control de gestación <b>${hvFechaCorta(pg.fecha)}</b>: ${escHtml(pg.detalle)}`);
  if (celo) partes.push(`Último celo <b>${hvFechaCorta(celo.fecha)}</b>`);

  const filasTrat = trat.map(t => {
    const vig = (t.fin_tratamiento && t.fin_tratamiento >= hoy) || (t.fin_retiro && t.fin_retiro >= hoy);
    return `<tr class="${vig ? 'vigente' : ''}"><td>${hvFechaCorta(t.fecha)}</td><td>${escHtml(t.diagnostico || '—')}</td>` +
      `<td>${escHtml(t.tratamiento || '—')}</td><td>${escHtml(t.medicamentos || '—')}</td>` +
      `<td>${t.fin_retiro ? hvFechaCorta(t.fin_retiro) : '—'}</td></tr>`;
  }).join('');

  cuerpo.innerHTML = `
    ${av ? `<div class="aviso-trat ${av.clase}" style="margin-top:10px"><b>${av.accion}</b>${av.diag ? ' | ' + escHtml(av.diag) : ''}${av.trat ? ' | ' + escHtml(av.trat) : ''}${av.fin ? ` · retiro hasta ${av.fin}` : ''}</div>` : ''}
    ${chips ? `<div class="hv-h">Diagnósticos del último año (3 o más = recurrente)</div><div class="hv-chips">${chips}</div>` : ''}
    <div class="hv-h">Producción diaria (kg) y eventos</div>
    <div class="hv-leyenda">
      <span style="color:${cCrit}">● Tratamiento</span><span style="color:${cAzul}">▲ Inseminación</span>
      <span style="color:${cLila}">◆ Celo</span><span style="color:${cVerde}">■ Gestación + </span>
      <span style="color:${cGris}">■ Gestación −</span><span style="color:${cCian}">● Parto</span>
    </div>
    ${hayGraficos ? '<div class="hv-graf"><canvas id="hv-canvas-prod"></canvas></div>' : sinGraficos}
    <div class="hv-h">Células somáticas por control lechero (miles/ml)</div>
    ${hayGraficos ? '<div class="hv-graf chico"><canvas id="hv-canvas-scc"></canvas></div>' : sinGraficos}
    ${partes.length ? `<div class="hv-h">Reproducción</div><div class="hv-resumen">${partes.join('<br>')}</div>` : ''}
    <div class="hv-h">Tratamientos y medicamentos (30 meses)</div>
    ${filasTrat ? `<div class="tabla-scroll" style="max-height:300px"><table class="hv-tabla"><thead><tr><th>Fecha</th><th>Diagnóstico</th><th>Tratamiento</th><th>Medicamentos aplicados</th><th>Retiro leche hasta</th></tr></thead><tbody>${filasTrat}</tbody></table></div>`
      : '<div class="aviso">Sin tratamientos registrados en los últimos 30 meses.</div>'}`;
  if (!hayGraficos) return;

  hvPrepararGraficos();
  const ejeX = { grid: { display: false }, border: { color: css('--baseline') },
    ticks: { maxTicksLimit: 10, maxRotation: 0, callback: (v, i) => hvFechaCorta(labels[i]) } };
  const ejeY = { beginAtZero: true, grid: { color: css('--grid') }, border: { display: false } };
  hvChartProd = new Chart(document.getElementById('hv-canvas-prod'), {
    type: 'line',
    data: { labels, datasets: [{ label: 'kg/día', data: kg, borderColor: css('--accent'), backgroundColor: css('--accent'),
      borderWidth: 1.6, pointRadius: 0, tension: 0.2, spanGaps: false }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false,
      plugins: { legend: { display: false }, eventosVaca: { eventos },
        tooltip: { callbacks: { title: it => hvFechaCorta(labels[it[0].dataIndex]) } } },
      scales: { x: ejeX, y: { ...ejeY, title: { display: true, text: 'kg/día' }, grace: '18%' } } }
  });

  const scc = new Array(labels.length).fill(null);
  ctrl.forEach(c => { if (c.scc != null && pos[c.fecha] != null) scc[pos[c.fecha]] = c.scc; });
  const colPunto = scc.map(v => v == null ? 'transparent' : v > 400 ? css('--critical') : v > 200 ? css('--warning') : css('--good'));
  const linea = (v, col) => ({ data: new Array(labels.length).fill(v), borderColor: col, borderDash: [4, 4], borderWidth: 1, pointRadius: 0, label: '' + v });
  hvChartScc = new Chart(document.getElementById('hv-canvas-scc'), {
    type: 'line',
    data: { labels, datasets: [
      { label: 'RCS (miles/ml)', data: scc, borderColor: css('--text-secondary'), borderWidth: 1.4, pointRadius: 5,
        pointBackgroundColor: colPunto, pointBorderColor: colPunto, spanGaps: true },
      linea(200, css('--warning')), linea(400, css('--critical'))] },
    options: { responsive: true, maintainAspectRatio: false, animation: false,
      plugins: { legend: { display: false }, tooltip: { filter: it => it.datasetIndex === 0,
        callbacks: { title: it => hvFechaCorta(labels[it[0].dataIndex]) } } },
      scales: { x: ejeX, y: ejeY } }
  });
}

// Tocar un puesto (el aro de la rueda o su tarjeta) abre la ficha de esa vaca; tocar el fondo o la ✕, o Escape, la cierra.
// `puestos` dice cuáles se pueden tocar en la página (un selector de CSS); lo tocado dice el puesto (`data-p`) o, si la vaca
// ya no está en ninguno, su número (`data-rp`). Va delegado en el documento porque todo se vuelve a dibujar en cada refresco.
function hvEnlazar(puestos, { datos = () => ordenoData, ahora = null } = {}) {
  document.addEventListener('click', e => {
    const el = e.target.closest && e.target.closest(puestos);
    if (el && el.dataset.p != null) abrirHistorialVaca(Number(el.dataset.p), datos(), ahora);
    else if (el) abrirHistorialRp(Number(el.dataset.rp));
    else if (e.target.id === 'hv-fondo' || e.target.id === 'hv-cerrar') cerrarHistorialVaca();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !document.getElementById('hv-fondo').hidden) cerrarHistorialVaca();
  });
}
