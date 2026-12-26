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

function pintarSaludAtencion(d) {
  const cont = document.getElementById('salud-atencion-cuerpo');
  const vacas = d.vacas || [];
  if (!vacas.length) {
    cont.innerHTML = `<div class="aviso" style="margin-top:10px">Ninguna vaca supera los umbrales de atención. ✔</div>`;
    return;
  }
  cont.innerHTML = `<div class="tabla-scroll" style="max-height:420px;margin-top:12px"><table>
    <thead><tr><th>Vaca</th><th>Rodeo</th><th>DEL</th><th>L</th><th>Índice</th>
      <th>Motivo</th><th>Leche %</th><th>Tendencia</th><th>Cond.</th><th>Últ. ordeño</th></tr></thead>
    <tbody>` + vacas.map(v => `<tr>
      <td>${enlaceRP(v.rp) ?? fmt(v.rp)}</td><td>${v.grupo || '—'}</td><td>${fmt(v.del)}</td><td>${fmt(v.lactancia)}</td>
      <td style="font-weight:700;color:${v.score >= 4 ? 'var(--critical)' : 'var(--warning)'}">${v.score}</td>
      <td>${v.motivos.join(' · ')}</td>
      <td>${v.pct_esperado == null ? '—' : v.pct_esperado + '%'}</td>
      <td>${v.caida_pct == null ? '—' : v.caida_pct + '%'}</td>
      <td>${v.conductividad == null ? '—' : v.conductividad}</td>
      <td>${v.ultimo_ordeno || '—'}</td>
    </tr>`).join('') + `</tbody></table></div>`;
}

const SIS_CLASE = { UBRE: 'sis-ubre', 'METABÓLICO': 'sis-metabolico', GENERAL: 'sis-general' };

function pintarSaludAtencionV2(d) {
  const cont = document.getElementById('salud-atencion2-cuerpo');
  const vacas = d.vacas || [];
  const notaSala = d.incluye_alarmas_equipo === false
    ? `<div class="aviso" style="margin-bottom:10px">Esta sala no tiene alarma de bajo rendimiento ni de conductividad del equipo (propias del controlador de la rotativa) — el resto de las señales (caída de leche, conductividad, condición corporal) sí está incluido.</div>`
    : '';
  // Genética: contexto, no evidencia de hoy. Si hay datos ficticios en juego,
  // se avisa FUERTE — nadie puede descartar una vaca por un número inventado.
  const gen = d.genetica || {};
  const notaGen = gen.aviso_simulado
    ? `<div class="aviso" style="margin-bottom:10px;border-left:3px solid var(--critical);padding-left:8px">
         <b>⚠ ${gen.aviso_simulado}</b></div>`
    : (gen.error ? `<div class="aviso" style="margin-bottom:10px">Riesgo genético no disponible: ${gen.error}</div>` : '');
  if (!vacas.length) {
    cont.innerHTML = notaSala + notaGen + `<div class="aviso" style="margin-top:10px">Ninguna vaca supera los umbrales del índice experimental. ✔</div>`;
    return;
  }
  const EXPLIC = {
    'b-ubre': 'UBRE (riesgo de mastitis): combina alarma de conductividad del equipo, pico de conductividad y caída de leche. 0 a 10 — más alto, más evidencia.',
    'b-metab': 'METABÓLICO (riesgo post-parto, ej. metritis): combina caída de condición corporal (BCS) y caída de leche. 0 a 10.',
    'b-sist': 'GENERAL: combina caída de leche contra el propio historial de la vaca y ordeños faltantes en los últimos 3 días. 0 a 10.',
  };
  // --- Vúmetros -------------------------------------------------------------
  // Una fila por parámetro que el índice analiza, con la evidencia 0-1 que
  // aportó y el valor crudo que la produjo. Los que no tienen dato se dibujan
  // rayados y atenuados: "sin dato" NO es evidencia cero.
  const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const vuFila = (label, ev, texto, extra) => {
    const pct = ev == null ? 0 : Math.max(0, Math.min(100, ev * 100));
    const cls = 'vu' + (ev == null ? ' sin' : '') + (extra && extra.cls ? ' ' + extra.cls : '');
    const val = ev == null ? '—' : (extra && extra.crudo ? extra.crudo : Math.round(pct) + '%');
    return `<div class="${cls}" title="${esc(texto || '')}">
      <div>
        <div class="vu-lab"><b>${esc(label)}</b></div>
        <div class="vu-pista"><div class="vu-fill" style="width:${pct}%"></div></div>
      </div>
      <div class="vu-val">${esc(val)}</div>
    </div>`;
  };
  // Sistemas (0-10): el que define el score va remarcado, los otros atenuados.
  const vuSistema = (nombre, valor, cls, esTop) => vuFila(nombre,
    valor == null ? null : valor / 10, EXPLIC[cls],
    { cls: 'vu-sis' + (esTop ? ' top' : ''), crudo: valor == null ? '—' : valor + ' / 10' });
  const desglose = v => {
    const ps = v.parametros || [];
    const sis = [
      vuSistema('UBRE', v.S_ubre, 'b-ubre', v.sistema === 'UBRE'),
      vuSistema('METABÓLICO', v.S_metab, 'b-metab', v.sistema === 'METABÓLICO'),
      vuSistema('GENERAL', v.S_sist, 'b-sist', v.sistema === 'GENERAL'),
    ].join('');
    const filas = ps.map(p => {
      // A qué sistema alimenta y con qué peso, para que se vea la composición.
      const pesos = Object.entries(p.sistemas || {})
        .map(([s, w]) => `${s} ×${w}`).join(' · ');
      const detalle = [p.texto, pesos && ('Alimenta: ' + pesos),
        p.via && 'Se combina primero en "Evidencia de leche"',
        p.contexto && 'CONTEXTO: no suma al score, solo desempata el orden',
        p.simulado && '⚠ DATO FICTICIO de prueba'].filter(Boolean).join(' — ');
      return vuFila(p.label, p.evidencia, detalle, {
        cls: (p.via ? 'vu-sub' : '') + (p.contexto ? ' ctx' : ''),
      });
    }).join('');
    return `<div class="aten2-vu">
      <div class="aten2-vu-tit"><span>Sistemas</span><span>0 – 10</span></div>${sis}
      <div class="aten2-vu-tit" style="margin-top:9px"><span>Qué se analizó</span><span>evidencia</span></div>${filas}
      ${herenciaDetalle(v)}
    </div>`;
  };
  // Detalle de las dos ramas heredadas, en un desplegable para no estirar la
  // tarjeta: rasgo por rasgo del padre (con el valor crudo que reconoce el
  // asesor genético) y la historia clínica real de la madre.
  const herenciaDetalle = v => {
    const dp = v.detalle_padre || [], dm = v.detalle_madre || [];
    if (!dp.length && !dm.length) return '';
    const fila = (label, texto, pct) => `<div class="her-fila">
        <div class="her-lab">${esc(label)}</div>
        <div class="her-txt">${esc(texto)}</div>
        ${pct == null ? '' : `<div class="vu-pista her-mini"><div class="vu-fill" style="width:${Math.max(0, Math.min(100, pct))}%"></div></div>`}
      </div>`;
    const bloquePadre = dp.length ? `
      <div class="her-tit">Padre ${esc(v.padre || '')} — índice genético del catálogo
        ${v.genetica_simulada ? '<b style="color:var(--critical)">⚠ FICTICIO</b>' : ''}</div>
      ${dp.map(p => fila(p.label, `${p.valor} (${p.direccion})`, p.percentil)).join('')}` : '';
    const bloqueMadre = dm.length ? `
      <div class="her-tit" style="margin-top:7px">Madre ${v.madre ? 'RP ' + esc(v.madre) : ''} — enfermedades reales de este tambo</div>
      ${dm.map(p => fila(p.label, p.texto, p.percentil)).join('')}` : '';
    return `<details class="her-det">
      <summary>Ver de dónde sale el riesgo heredado</summary>
      ${bloquePadre}${bloqueMadre}
      <div class="her-nota">Las dos mitades no son el mismo tipo de dato: el padre es
        valor genético estimado sobre muchas hijas; la madre es lo que efectivamente le pasó a
        UNA vaca, que mezcla genética con ambiente. Los percentiles son relativos a este tambo
        y a este catálogo, no valores absolutos. No suma al score: solo desempata el orden.</div>
    </details>`;
  };
  // El riesgo genético NO suma al score: solo puede adelantar la vaca en la
  // lista hasta `gen.peso` puntos (ver PESO_GENETICA en salud.py).
  const TIP_GEN = `Riesgo HEREDADO, 0-100: mitad del PADRE (índice genético del catálogo de `
    + `${gen.toros || '—'} toros) y mitad de la MADRE (sus enfermedades reales por año, medidas acá). `
    + `100 = el peor. No es una probabilidad de enfermarse, y las dos mitades no son el mismo tipo `
    + `de dato: el padre es valor genético estimado, la madre es lo que efectivamente le pasó. `
    + `No suma al score — solo desempata el orden hasta ${gen.peso ?? 0} puntos.`;
  const chipGen = v => {
    if (v.riesgo_genetico == null) {
      return `<span class="aten2-gen sin" title="Sin padre en el catálogo de toros y sin historia clínica de la madre. Sin dato NO es riesgo cero.">her —</span>`;
    }
    const sim = v.genetica_simulada ? ' ⚠' : '';
    // Si falta una rama se marca con ½, para no leer "solo padre" como padre+madre.
    const parcial = v.ramas_herencia && v.ramas_herencia !== 'padre+madre' ? ' ½' : '';
    const det = [v.padre && 'Padre: ' + v.padre + (v.riesgo_padre != null ? ' (' + Math.round(v.riesgo_padre) + ')' : ' — sin catálogo'),
                 v.madre && 'Madre RP ' + v.madre + (v.riesgo_madre != null ? ' (' + Math.round(v.riesgo_madre) + ')' : ' — sin historia'),
                 v.ramas_herencia && 'Calculado con: ' + v.ramas_herencia,
                 v.genetica_simulada && '⚠ el lado del padre es DATO FICTICIO de prueba'].filter(Boolean).join(' · ');
    return `<span class="aten2-gen" title="${esc(TIP_GEN + ' · ' + det)}">her ${Math.round(v.riesgo_genetico)}${parcial}${sim}</span>`;
  };
  cont.innerHTML = notaSala + notaGen + `<div class="aten2-grid">` + vacas.map(v => {
    const cls = SIS_CLASE[v.sistema] || '';
    return `<div class="aten2-card ${cls}">
      <div class="aten2-cab">
        <div><div class="aten2-rp">Vaca ${enlaceRP(v.rp) ?? fmt(v.rp)}</div>
          <div class="aten2-meta">${v.grupo || '—'} · DEL ${fmt(v.del)} · L${fmt(v.lactancia)}</div></div>
        <div class="aten2-score" title="Score del sistema con más evidencia (remarcado abajo). Se lista a partir de 2.0.">${v.score}</div>
      </div>
      <span class="aten2-sis" title="${EXPLIC[cls] || ''}">${v.sistema}</span>
      ${chipGen(v)}
      <ul class="aten2-motivos">${v.motivos.map(m => `<li>${m.texto}</li>`).join('')}</ul>
      ${desglose(v)}
    </div>`;
  }).join('') + `</div>`;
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

