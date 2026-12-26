// ---------------------------------------------------------------------------
// Salud del rodeo (réplica del reporte Chi). Cada sección se pide por
// separado: si una tarda o falla, las demás igual se muestran.
// ---------------------------------------------------------------------------
let chartSaludCond = null, saludRcsVacas = null, saludReintento = null;

const milesRCS = n => n == null ? '—' : Math.round(n).toLocaleString('es-AR');

// Pinta una sección; si el backend responde 202 (calculando) reintenta sola.
async function seccionSalud(url, destino, pintar) {
  const tambo = tamboActual;
  try {
    const d = await pedirJSON(url + '?tambo=' + encodeURIComponent(tambo));
    if (tambo !== tamboActual) return true;      // se cambió de tambo mientras leía: esto es del otro
    if (d.no_disponible) {
      // Estructural (p.ej. esta sala no tiene la tabla que hace falta): no
      // es un error real ni "todavía calculando", no tiene sentido reintentar.
      const cont = destino && document.getElementById(destino);
      if (cont) cont.innerHTML = `<div class="aviso" style="margin-top:10px">${d.mensaje}</div>`;
      return true;
    }
    pintar(d);
    return true;
  } catch (e) {
    if (tambo !== tamboActual) return true;
    const cont = destino && document.getElementById(destino);
    if (e.calentando) {
      if (cont) cont.innerHTML = `<div class="aviso" style="margin-top:10px">${e.message}</div>`;
      return false;
    }
    if (cont) cont.innerHTML = `<div class="aviso" style="margin-top:10px">Error: ${e.message}</div>`;
    return true;   // error real: no tiene sentido reintentar en bucle
  }
}

// «19 de 200 vacas con alguna señal»: la lista que sigue está recortada al tope de ⚙ Configuración.
function resumenAtencion(d) {
  const muestra = (d.vacas || []).length;
  if (d.con_alerta == null || !d.evaluadas) return '';
  return `<p class="rend-que"><b>${fmt(d.con_alerta)}</b> de ${fmt(d.evaluadas)} vacas con alguna señal.${
    d.con_alerta > muestra ? ` Se muestran las ${fmt(muestra)} de índice más alto.` : ''}</p>`;
}

function pintarSaludAtencion(d) {
  const cont = document.getElementById('salud-atencion-cuerpo');
  const vacas = d.vacas || [];
  if (!vacas.length) {
    cont.innerHTML = '<p class="rend-que">Ninguna vaca supera los umbrales de atención.</p>';
    return;
  }
  const hora = t => {
    const m = /^(\d{4})-(\d\d)-(\d\d)[ T](\d\d:\d\d)/.exec(t || '');
    return m ? `${_DIAS_SEM[new Date(+m[1], m[2] - 1, +m[3]).getDay()]} ${m[3]}/${m[2]} ${m[4]}` : (t || '—');
  };
  const pct = v => v == null ? '—' : fmt(v) + '%';
  cont.innerHTML = resumenAtencion(d) + `<div class="rend-tabla"><table class="aten-tabla">
    <thead><tr><th>Vaca</th><th>Índice</th><th>Motivo</th><th>Rodeo</th><th>DEL</th><th>Lactancia</th>
      <th>Leche contra lo esperado</th><th>Contra sus 7 días previos</th><th>Conductividad</th><th>Último ordeño</th></tr></thead>
    <tbody>` + vacas.map(v => `<tr>
      <td>${enlaceRP(v.rp) ?? escHtml(fmt(v.rp))}</td>
      <td style="font-weight:700;color:${v.score >= 4 ? 'var(--critical)' : 'var(--warning)'}">${fmt(v.score)}</td>
      <td>${escHtml(v.motivos.join(', '))}</td>
      <td>${escHtml(v.grupo || '—')}</td><td>${fmt(v.del)}</td><td>${fmt(v.lactancia)}</td>
      <td>${pct(v.pct_esperado)}</td><td>${pct(v.caida_pct)}</td>
      <td>${v.conductividad == null ? '—' : fmt(v.conductividad)}</td>
      <td>${escHtml(hora(v.ultimo_ordeno))}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}

function pintarSaludAtencionV2(d) {
  const cont = document.getElementById('salud-atencion2-cuerpo');
  const vacas = d.vacas || [];
  const gen = d.genetica || {};
  const aviso = t => `<p class="rend-que">${t}</p>`;
  // Con datos genéticos ficticios se avisa FUERTE: nadie puede descartar una vaca por un número inventado.
  const notas = (gen.aviso_simulado
      ? `<p class="rend-que" style="color:var(--critical)"><b>${escHtml(gen.aviso_simulado)}</b></p>`
      : gen.error ? aviso(`Riesgo heredado no disponible: ${escHtml(gen.error)}`) : '')
    + (d.incluye_alarmas_equipo === false
      ? aviso('Esta sala no tiene las alarmas del equipo de la rotativa: el índice usa las demás señales.') : '');
  if (!vacas.length) {
    cont.innerHTML = notas + aviso('Ninguna vaca supera los umbrales del índice experimental.');
    return;
  }
  const NOMBRE = { UBRE: 'Ubre', 'METABÓLICO': 'Metabólico', GENERAL: 'General' };
  // Una fila por señal, con la evidencia 0-1 que aportó. Sin dato va rayada: NO es evidencia cero.
  const fila = (label, ev, texto, valor, cls = '') => {
    const pct = ev == null ? 0 : Math.max(0, Math.min(100, ev * 100));
    return `<div class="vu${ev == null ? ' sin' : ''} ${cls}">
      <div><div class="vu-lab"><b>${escHtml(label)}</b></div>
        <div class="vu-pista"><div class="vu-fill" style="width:${pct}%"></div></div>
        ${texto ? `<div class="aten2-nota">${escHtml(texto)}</div>` : ''}</div>
      <div class="vu-val">${ev == null ? '—' : escHtml(valor ?? Math.round(pct) + '%')}</div>
    </div>`;
  };
  // El detalle de las dos ramas heredadas: rasgo por rasgo del padre y la historia clínica de la madre.
  const herencia = v => {
    const rasgo = (label, texto, pct) => `<div class="her-fila"><div class="her-lab">${escHtml(label)}</div>
      <div class="her-txt">${escHtml(texto)}</div>
      ${pct == null ? '' : `<div class="vu-pista her-mini"><div class="vu-fill" style="width:${Math.max(0, Math.min(100, pct))}%"></div></div>`}</div>`;
    const riesgo = r => r == null ? 'sin dato' : `${Math.round(r)} de 100`;
    const dp = v.detalle_padre || [], dm = v.detalle_madre || [];
    if (v.riesgo_genetico == null) {
      return '<h4>Riesgo heredado</h4><div class="aten2-nota">Sin dato: ni el padre está en el catálogo de toros ni la madre tiene historia clínica. No quiere decir que no haya riesgo.</div>';
    }
    return `<h4>Riesgo heredado: ${Math.round(v.riesgo_genetico)} de 100</h4>
      <div class="aten2-nota">100 es el peor. No suma al índice: solo desempata el orden.${
        v.genetica_simulada ? ' <b style="color:var(--critical)">El lado del padre es un dato ficticio de prueba.</b>' : ''}</div>
      <div class="aten2-nota">Padre ${escHtml(v.padre || 'sin cargar')}: ${riesgo(v.riesgo_padre)}</div>
      ${dp.map(p => rasgo(p.label, `${p.valor} (${p.direccion})`, p.percentil)).join('')}
      <div class="aten2-nota">Madre ${escHtml(v.madre || 'sin cargar')}: ${riesgo(v.riesgo_madre)}</div>
      ${dm.map(p => rasgo(p.label, p.texto, p.percentil)).join('')}`;
  };
  const desglose = v => `<details class="explica-det aten2-det"><summary>De dónde sale</summary>
      <h4>Sistemas, de 0 a 10</h4>
      ${[['UBRE', v.S_ubre], ['METABÓLICO', v.S_metab], ['GENERAL', v.S_sist]].map(([s, n]) =>
        fila(NOMBRE[s], n == null ? null : n / 10, '', n == null ? null : fmt(n), v.sistema === s ? 'top' : '')).join('')}
      <h4>Evidencia de cada señal</h4>
      ${(v.parametros || []).map(p => fila(p.label, p.evidencia,
        [p.texto, p.contexto && 'no suma al índice', p.simulado && 'dato ficticio de prueba'].filter(Boolean).join('; '),
        null, p.via ? 'vu-sub' : '')).join('')}
      ${herencia(v)}
    </details>`;
  cont.innerHTML = notas + resumenAtencion(d) + `<div class="aten2-grid">` + vacas.map(v => `<article class="aten2-card">
      <div class="aten2-cab">
        <div class="aten2-rp">${enlaceRP(v.rp) ?? escHtml(fmt(v.rp))}</div>
        <div class="aten2-score">${fmt(v.score)}</div>
      </div>
      <div class="aten2-meta">${escHtml(v.grupo || '—')}, ${fmt(v.del)} DEL, lactancia ${fmt(v.lactancia)}</div>
      <div class="aten2-sis">${escHtml(NOMBRE[v.sistema] || v.sistema)}</div>
      <ul class="aten2-motivos">${v.motivos.map(m => `<li>${escHtml(m.texto)}</li>`).join('')}</ul>
      ${desglose(v)}
    </article>`).join('') + `</div>`;
}

function pintarSaludRcsGrupo(d) {
  const cont = document.getElementById('salud-rcs-grupo-cuerpo');
  const filas = d.filas || [];
  if (!filas.length) {
    cont.innerHTML = `<div class="aviso" style="margin-top:10px">Sin controles lecheros registrados en el último año.</div>`;
    return;
  }
  const colorRcs = v => v == null ? '' : (v > 300000 ? 'color:var(--critical);font-weight:700'
                        : v > 200000 ? 'color:var(--warning);font-weight:600' : '');
  cont.innerHTML = `<div class="tabla-scroll" style="max-height:360px;margin-top:12px"><table>
    <thead><tr><th>Rodeo</th><th>Vacas</th><th>Prom. último RCS</th>
      <th>&gt;300.000 último</th><th>&gt;300.000 previo</th><th>Crónicas</th><th>Máx. RCS</th></tr></thead>
    <tbody>` + filas.map(f => `<tr>
      <td>${f.grupo}</td><td>${fmt(f.vacas)}</td>
      <td style="${colorRcs(f.scc_promedio)}">${milesRCS(f.scc_promedio)}</td>
      <td>${f.pct_altas_ultimo == null ? '—' : `${f.pct_altas_ultimo}% (${f.altas_ultimo} vacas, ${f.nuevas} nuevas)`}</td>
      <td>${f.pct_altas_anterior == null ? '—' : `${f.pct_altas_anterior}% (${f.altas_anterior} vacas)`}</td>
      <td>${f.pct_cronicas == null ? '—' : `${f.pct_cronicas}% (${f.cronicas} vacas)`}</td>
      <td style="${colorRcs(f.scc_maximo)}">${milesRCS(f.scc_maximo)}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}

function pintarSaludRcsVacas(d) {
  saludRcsVacas = d;
  renderSaludRcsVacas();
}

function renderSaludRcsVacas() {
  const cont = document.getElementById('salud-rcs-vacas-cuerpo');
  if (!saludRcsVacas) return;
  const solo = document.getElementById('salud-solo-cronicas').checked;
  const filas = solo ? (saludRcsVacas.cronicas || []) : (saludRcsVacas.altas || []);
  if (!filas.length) {
    cont.innerHTML = `<div class="aviso" style="margin-top:10px">Ninguna vaca supera el umbral. ✔</div>`;
    return;
  }
  cont.innerHTML = `<div class="aviso" style="margin-top:10px">${filas.length} vaca(s)${solo ? ' crónicas' : ''}.</div>
    <div class="tabla-scroll" style="max-height:420px;margin-top:8px"><table>
    <thead><tr><th>Vaca</th><th>Rodeo</th><th>DEL</th><th>L</th>
      <th>Último RCS</th><th>RCS anterior</th><th>Estado</th></tr></thead>
    <tbody>` + filas.map(v => `<tr>
      <td>${enlaceRP(v.rp) ?? fmt(v.rp)}</td><td>${v.grupo || '—'}</td><td>${fmt(v.del)}</td><td>${fmt(v.lactancia)}</td>
      <td style="color:var(--critical);font-weight:700">${milesRCS(v.scc_ultimo)}</td>
      <td>${milesRCS(v.scc_anterior)}</td>
      <td>${v.cronica ? '<span class="chip rojo">crónica</span>' : '<span class="chip ambar">nueva</span>'}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}

let saludBcs = null, chartBcs = null;
const BCS_REPRO_ORDEN = ['Vacía', 'Inseminada', 'Preñada', 'En secado', '-'];

const bcsNum = v => v.toFixed(2).replace('.', ',');

function pintarSaludBcs(d) {
  saludBcs = d;
  // El casillero sigue a la referencia del tambo que se está mirando, salvo que le hayan escrito otro número.
  // Queda vacío si los límites no son un «± X» parejo.
  const casillero = document.getElementById('bcs-tolerancia');
  const referencia = d.tolerancia == null ? '' : String(d.tolerancia);
  if (casillero.value === (casillero.dataset.referencia || '')) casillero.value = referencia;
  casillero.dataset.referencia = referencia;
  casillero.placeholder = d.tolerancia == null ? 'DelPro' : '';
  const deDelPro = d.fuente === 'delpro';
  document.getElementById('bcs-fuente').textContent = !deDelPro
    ? 'DelPro no tiene la curva cargada en esta base: se usa la de referencia de LactIA.'
    : `La curva y sus límites son los cargados en DelPro${d.raza ? ` (raza ${d.raza})` : ''}.`
      + (d.otras_curvas ? ' Hay razas con otra curva: cada vaca se compara contra la suya y el gráfico dibuja la de la más común.' : '');
  document.getElementById('bcs-referencia').textContent = (deDelPro ? 'La referencia es la banda de DelPro' : 'La referencia es')
    + (d.tolerancia == null ? '.' : deDelPro ? ` (± ${bcsNum(d.tolerancia)}).` : ` ± ${bcsNum(d.tolerancia)}.`);
  const presentes = [...new Set((d.vacas || []).map(v => v.reproductivo))];
  const cont = document.getElementById('bcs-repro-check');
  if (!cont.dataset.armado) {
    cont.innerHTML = BCS_REPRO_ORDEN.filter(r => presentes.includes(r)).map(r => `
      <label class="aviso" style="display:flex;align-items:center;gap:5px">
        <input type="checkbox" data-repro="${r}" checked> ${r === '-' ? 'Sin dato' : r}
      </label>`).join('');
    cont.dataset.armado = '1';
  }
  renderSaludBcs();
}

// La vaca del punto tocado (las líneas no son de ninguna). Las rojas van al final de las series: ganan si hay encimadas.
function bcsVacaDe(puntos, chart) {
  return [...puntos].reverse().map(p => numeroDeVaca(chart.data.datasets[p.datasetIndex].data[p.index]?.rp))
    .find(rp => rp != null) ?? null;
}

function actualizarGaugeBcs(n) {
  const el = document.getElementById('vu-bcs-val');
  if (el) el.textContent = fmt(n);   // sigue null si la tarjeta todavía no se pintó (primera carga)
}

function renderSaludBcs() {
  const cont = document.getElementById('bcs-fuera-cuerpo');
  const info = document.getElementById('bcs-info');
  if (!saludBcs) return;
  const reproActivos = [...document.querySelectorAll('#bcs-repro-check input:checked')].map(c => c.dataset.repro);
  const vacas = (saludBcs.vacas || []).filter(v => reproActivos.includes(v.reproductivo));
  // La tarjeta resumen de arriba SIEMPRE usa la referencia del tambo
  // (v.fuera_de_rango, calculado en el backend con los límites de DelPro) — no
  // se toca acá, pase lo que pase con el input de tolerancia. Ese numero tiene
  // que ser el mismo lo mires desde donde lo mires; lo que se explora es aparte.
  actualizarGaugeBcs(vacas.filter(v => v.fuera_de_rango).length);
  if (!vacas.length) {
    info.textContent = 'Sin vacas con lectura de BCS para este filtro.';
    cont.innerHTML = ''; chartBcs = dibujar('chart-bcs', chartBcs, { type: 'scatter', data: { datasets: [] } });
    return;
  }
  // Sin tocar el casillero (o con la referencia escrita) mandan los límites que
  // calculó el servidor para cada vaca. Otro número es solo para mirar: ± eso
  // alrededor del objetivo — es una resta, no una consulta nueva.
  const escrito = parseFloat(document.getElementById('bcs-tolerancia').value);
  const explora = escrito > 0 && escrito !== saludBcs.tolerancia;
  const limites = v => explora ? [v.objetivo - escrito, v.objetivo + escrito] : [v.banda_inf, v.banda_sup];
  // `objetivo` viene null cuando la vaca no tiene DEL (sin ningún registro
  // diario): no hay con qué comparar, así que ni entra ni sale de rango —
  // se pinta aparte para que no desaparezca en silencio del gráfico.
  const sinDel = vacas.filter(v => v.objetivo == null);
  const conDel = vacas.filter(v => v.objetivo != null);
  const afuera = v => explora ? Math.abs(v.score - v.objetivo) > escrito : v.fuera_de_rango;
  const fuera = conDel.filter(afuera);
  const enRango = conDel.filter(v => !afuera(v));
  const curva = (saludBcs.curva || []).slice().sort((a, b) => a.del - b.del);
  const margen = explora ? escrito : saludBcs.tolerancia;
  const nombreBanda = margen == null ? 'Banda de DelPro' : `Banda (± ${bcsNum(margen)})`;
  chartBcs = dibujar('chart-bcs', chartBcs, {
    type: 'scatter',
    data: { datasets: [
      { type: 'line', label: 'Objetivo', data: curva.map(p => ({ x: p.del, y: p.objetivo })),
        borderColor: css('--accent'), backgroundColor: 'transparent', borderWidth: 2,
        pointRadius: 0, tension: .25, order: 3 },
      { type: 'line', label: nombreBanda, data: curva.map(p => ({ x: p.del, y: limites(p)[1] })),
        borderColor: css('--border'), backgroundColor: css('--accent') + '18', borderWidth: 1,
        borderDash: [4, 3], pointRadius: 0, tension: .25, fill: '+1', order: 4 },
      { type: 'line', label: 'Banda inferior', data: curva.map(p => ({ x: p.del, y: limites(p)[0] })),
        borderColor: css('--border'), backgroundColor: 'transparent', borderWidth: 1,
        borderDash: [4, 3], pointRadius: 0, tension: .25, order: 5 },
      { label: 'En rango', data: enRango.map(v => ({ x: v.del, y: v.score, rp: v.rp })),
        backgroundColor: css('--muted'), pointRadius: 3.5, order: 1 },
      { label: 'Fuera de rango', data: fuera.map(v => ({ x: v.del, y: v.score, rp: v.rp })),
        backgroundColor: css('--critical'), pointRadius: 4.5, order: 0 },
    ] },
    options: {
      responsive: true, maintainAspectRatio: false,
      // Cada punto es una vaca: el cartel dice cuál es y tocarlo abre su ficha corta. Si hay dos encimadas, la roja.
      onHover: (e, puntos, chart) => { chart.canvas.style.cursor = bcsVacaDe(puntos, chart) == null ? '' : 'pointer'; },
      onClick: (e, puntos, chart) => { const rp = bcsVacaDe(puntos, chart); if (rp != null) abrirFichaCorta(rp); },
      plugins: { legend: { display: true, labels: { boxWidth: 12, boxHeight: 12,
        filter: item => item.text !== 'Banda inferior' } },   // superior+inferior arman UN solo relleno visual
        tooltip: { callbacks: { title: () => '', label: it => it.raw.rp == null
          ? `${it.dataset.label}: ${bcsNum(it.raw.y)}`
          : `${it.dataset.label}: vaca ${it.raw.rp} · DEL ${it.raw.x} · score ${bcsNum(it.raw.y)}` } } },
      scales: {
        x: { title: { display: true, text: 'Días desde el último parto (DEL)' },
             grid: { color: css('--grid') }, border: { color: css('--baseline') } },
        y: { title: { display: true, text: 'Score corporal (BCS)' }, min: 1, max: 5,
             grid: { color: css('--grid') }, border: { display: false } },
      },
    },
  });
  const nota = sinDel.length ? ` · ${sinDel.length} sin DEL (no se pudieron evaluar)` : '';
  const avisoTol = explora
    ? ` (vista con ± ${bcsNum(escrito)} — la tarjeta resumen sigue usando la referencia)` : '';
  info.textContent = `${conDel.length} vaca(s) evaluadas · ${fuera.length} fuera de lo esperable para su DEL${avisoTol}${nota}.`;
  if (!fuera.length) {
    cont.innerHTML = `<div class="aviso">Ninguna vaca fuera de la banda esperada para su DEL. ✔</div>`;
    return;
  }
  fuera.sort((a, b) => Math.abs(b.score - b.objetivo) - Math.abs(a.score - a.objetivo));
  cont.innerHTML = `<div class="tabla-scroll" style="max-height:360px"><table>
    <thead><tr><th>Vaca</th><th>Rodeo</th><th>DEL</th><th>L</th><th>Score</th><th>Objetivo</th><th>Estado</th><th>Fecha lectura</th></tr></thead>
    <tbody>` + fuera.map(v => `<tr>
      <td>${enlaceRP(v.rp) ?? fmt(v.rp)}</td><td>${v.grupo || '—'}</td><td>${fmt(v.del)}</td><td>${fmt(v.lactancia)}</td>
      <td style="color:var(--critical);font-weight:700">${v.score.toFixed(2)}</td>
      <td>${limites(v).map(x => x.toFixed(2)).join('–')}</td>
      <td>${v.reproductivo === '-' ? '—' : v.reproductivo}</td>
      <td>${v.fecha_score || '—'}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}
document.getElementById('bcs-aplicar').addEventListener('click', renderSaludBcs);

