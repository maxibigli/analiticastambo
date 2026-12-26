// --- Unidades con fallas (rotativa) -----------------------------------------
// Las que están fallando según lo que midieron en los últimos días (/api/rotativa/unidades): las mismas tarjetas que en la
// sala convencional, y la llave 🔧 en la rueda y en las tarjetas de los puestos. Cambian muy poco: se piden aparte y de vez
// en cuando; mientras el servidor las calcula, cada pocos segundos.
let rotUnidades = null;
let rotUnidadesError = '', rotUnidadesTambo = null, rotUnidadesPedidasEl = 0, rotUnidadesPidiendo = null;

function pintarUnidadesRotativa() {
  const caja = document.getElementById('rot-unidades');
  const html = !rotUnidades && rotUnidadesError ? sinNada(escHtml(rotUnidadesError)) : htmlUnidadesRotativa(rotUnidades);
  if (caja._html !== html) caja.innerHTML = caja._html = html;     // sin cambios no se toca: no salta lo que se está leyendo
}

async function cargarUnidadesRotativa() {
  const tambo = tamboActual;
  if (tambo !== rotUnidadesTambo) {              // las del otro tambo no se muestran ni un momento
    rotUnidadesTambo = tambo;
    rotUnidades = null;
    rotUnidadesError = '';
    rotUnidadesPedidasEl = 0;
    pintarUnidadesRotativa();
  }
  const cada = rotUnidades && rotUnidades.unidades_calculando ? 5000 : 60000;
  if (rotUnidadesPidiendo === tambo || Date.now() - rotUnidadesPedidasEl < cada) return;
  rotUnidadesPidiendo = tambo;
  rotUnidadesPedidasEl = Date.now();
  let panel = null, motivo = '';
  try {
    panel = await pedirJSON('/api/rotativa/unidades?tambo=' + encodeURIComponent(tambo));
  } catch (e) {
    motivo = e.message;
  }
  if (rotUnidadesPidiendo === tambo) rotUnidadesPidiendo = null;
  if (tambo !== tamboActual) return;             // llegó tarde: ya se está mirando otro tambo
  if (panel) rotUnidades = panel;                // si falló, quedan las que ya estaban
  rotUnidadesError = motivo;
  pintarUnidadesRotativa();
  if (ordenoData && esGrafica()) renderRotativa();       // las llaves de la rueda y de las tarjetas
}
// --- Fin de las unidades con fallas (rotativa)

// El dibujo de la rueda y la tarjeta de cada puesto están en static/js/rotativa_dibujo.js (los comparten las tablets).
pintarLeyendaRotativa();

// «Para mirar ahora»: la lista de al lado de la rueda, con pestañas Alarmas / Tratar / Ordeño.
let panelTab = 'alarmas';

function pintarPanelAlarmas(porPuesto, idx, N) {
  const cont = document.getElementById('panel-alarmas');
  if (!cont) return;
  // Alarmas
  const alarmas = [];
  for (let p = 1; p <= N; p++) {
    const f = porPuesto[p]; if (!f) continue;
    const de = alarmasDe(f, idx);
    if (de.length) alarmas.push({ p, rp: f[idx.rp], de });
  }
  // Ordeño (todas las vacas de la plataforma, con producción)
  const ordeno = [];
  for (let p = 1; p <= N; p++) {
    const f = porPuesto[p]; if (!f) continue;
    const bp = bajaProduccion(f, idx);
    ordeno.push({ p, rp: f[idx.rp], kg: f[idx.real_kg], pct: bp && bp.pct != null ? bp.pct : null, baja: bp && bp.baja });
  }
  // Tratar / Revisar / Liberar (réplica de D+ Advisor): Tratar primero, después Revisar, después Liberar.
  const ordenAviso = { Tratar: 0, Revisar: 1, Liberar: 2 };
  const tratar = [];
  for (let p = 1; p <= N; p++) {
    const av = avisoDe(porPuesto[p], idx);
    if (av) tratar.push({ p, rp: porPuesto[p][idx.rp], av });
  }
  tratar.sort((a, b) => ordenAviso[a.av.accion] - ordenAviso[b.av.accion] || a.p - b.p);

  // Un renglón: la caravana (abre la ficha), qué pasa y en qué puesto está.
  const renglon = (x, que) => `<li>${x.rp === 0 ? '<span>sin ID</span>' : (botonRP(x.rp, x.p) ?? `<span>${escHtml(fmt(x.rp))}</span>`)}` +
    `<span>${que}</span><span class="pa-puesto">Puesto ${x.p}</span></li>`;
  let cuerpo;
  if (panelTab === 'tratar') {
    cuerpo = tratar.length
      ? `<div class="pa-scroll"><ul class="pa-lista">` +
        tratar.map(x => {
          const detalle = [x.av.diag, x.av.trat].filter(y => y).map(escHtml).join(' | ');
          return renglon(x, `<span class="pa-aviso-${x.av.clase}">${x.av.accion}</span>${detalle ? '<br>' + detalle : ''}`);
        }).join('') + `</ul></div>`
      : `<div class="pa-vacio">Ninguna vaca de la plataforma para tratar, revisar o liberar. ✔</div>`;
  } else if (panelTab === 'alarmas') {
    cuerpo = alarmas.length
      ? `<div class="pa-scroll"><ul class="pa-lista">` + alarmas.map(x => renglon(x, x.de.map(escHtml).join('<br>'))).join('') +
        `</ul></div>`
      : `<div class="pa-vacio">Sin alarmas en la plataforma. ✔</div>`;
  } else {
    cuerpo = `<div class="pa-scroll"><table><thead><tr><th>Puesto</th><th>Vaca</th><th>Producción</th></tr></thead><tbody>` +
      ordeno.map(x => {
        const kg = x.kg != null ? fmt(x.kg) + ' kg' : '—';
        const pct = x.pct != null ? ` · ${x.pct}%` : '';
        const cl = x.baja ? ' style="color:var(--critical);font-weight:600"' : '';
        return `<tr><td class="pa-plaza">${x.p}</td><td>${x.rp === 0 ? 'sin ID' : (botonRP(x.rp, x.p) ?? fmt(x.rp))}</td><td${cl}>${kg}${pct}</td></tr>`;
      }).join('') + `</tbody></table></div>`;
  }

  const tab = (id, txt, n) =>
    `<button class="pa-tab${panelTab === id ? ' activa' : ''}" data-tab="${id}">${txt}${n != null ? ' (' + n + ')' : ''}</button>`;
  cont.innerHTML = `<div class="panel-alarmas">
    <div class="pa-tabs">${tab('alarmas', 'Alarmas', alarmas.length)}${idx.aviso_accion !== undefined ? tab('tratar', 'Tratar', tratar.length) : ''}${tab('ordeno', 'Ordeño', ordeno.length)}</div>
    ${cuerpo}
  </div>`;
  cont.querySelectorAll('.pa-tab').forEach(b => b.addEventListener('click', () => {
    panelTab = b.dataset.tab;
    pintarPanelAlarmas(porPuesto, idx, N);
  }));
}

// Las cifras de arriba de la rueda: lo que se sabe de las vacas que están en la plataforma. La leche del ordeño entero y las
// vacas por hora no están: no vienen con el ordeño en vivo de la rotativa.
function pintarMarcha(porPuesto, idx, N) {
  const cont = document.getElementById('ordeno-marcha');
  const vacas = Object.values(porPuesto).filter(f => f[idx.posicion] >= 1 && f[idx.posicion] <= N);
  const cifra = (n, que) => `<div><b>${n}</b><span>${que}</span></div>`;
  const cuantas = si => vacas.filter(si).length;
  cont.innerHTML = cifra(`${vacas.length} de ${N}`, 'puestos con vaca') +
    cifra(cuantas(f => alarmasDe(f, idx).length), 'con alarma') +
    (idx.aviso_accion !== undefined ? cifra(cuantas(f => avisoDe(f, idx)), 'para tratar, revisar o liberar') : '') +
    cifra(cuantas(f => f[idx.rp] === 0), 'sin identificar');
}

function renderRotativa() {
  const cont = document.getElementById('rotativa');
  if (!ordenoData || !ordenoData.rows) { cont.innerHTML = ''; return; }
  const idx = Object.fromEntries(ordenoData.columns.map((c, i) => [c, i]));
  const porPuesto = {};
  ordenoData.rows.forEach(r => { porPuesto[r[idx.posicion]] = r; });
  const N = 80, [desde, hasta] = rangoRotativa();
  pintarResumenIncidencias(porPuesto, idx, N);
  pintarMarcha(porPuesto, idx, N);
  pintarPanelAlarmas(porPuesto, idx, N);
  cont.innerHTML = dibujoRueda(porPuesto, idx, [desde, hasta], puestosAMirar(rotUnidades));
  renderRotativaDetalle(porPuesto, idx, desde, hasta);
}

function renderRotativaDetalle(porPuesto, idx, desde, hasta) {
  let html = '';
  for (let p = desde; p <= hasta; p++) {
    const unidad = unidadDelPuesto(p, rotUnidades);
    html += tarjetaPuesto(p, porPuesto[p], idx, true,
      unidad ? `<div class="pmeta unidad-aviso">${lineaUnidad(unidad)}</div>` : '');
  }
  document.getElementById('rotativa-detalle').innerHTML = html;
}

// ---- Histórico gráfico de la vaca ------------------------------------------------------------
// La ficha (producción, eventos, células somáticas, reproducción y tratamientos de la vaca) vive en
// static/js/historial_vaca.js, que se carga antes de este guion y comparte la tablet de la rotativa.
// Clic en un puesto (aro o tarjeta) o en el número de una vaca de las listas → ficha de esa vaca, sin dejar el ordeño.
hvEnlazar('#rotativa [data-p], #rotativa-detalle [data-p], #panel-alarmas [data-p], #ordeno-tabla [data-rp]');

const COLS_DETALLE = new Set(['diagnostico', 'tratamiento_det', 'droga_dosis', 'fin_tratamiento',
  'retiro_leche', 'no_faenar', 'ultimo_parto', 'ult_tratamiento', 'ult_tratamiento_fecha',
  'separar', 'desliz', 'patadas', 'bloqueos', 'recoloc', 'ordenos_dia',
  'real_kg', 'esperada_kg', 'a_baja', 'a_cond', 'a_sangre', 'a_retirada',
  'aviso_diag', 'aviso_trat', 'aviso_fin_retiro',
  // Número interno de la visita: sirve para pegarle la producción a la vaca, no para mirarlo.
  'visita']);

// Total de incidencias del equipo en el día para un puesto.
function incidenciasTotal(f, idx) {
  if (!f) return 0;
  return (f[idx.desliz] || 0) + (f[idx.patadas] || 0) + (f[idx.bloqueos] || 0) + (f[idx.recoloc] || 0);
}

function renderTabla() {
  const t = document.getElementById('ordeno-tabla');
  if (!ordenoData) { t.innerHTML = ''; return; }
  const cols = ordenoData.columns;
  const idx = Object.fromEntries(cols.map((c, i) => [c, i]));
  const vis = cols.map((c, i) => i).filter(i => !COLS_DETALLE.has(cols[i]));  // columnas visibles
  const soloAlerta = document.getElementById('ordeno-alertas').checked;
  const buscar = document.getElementById('ordeno-buscar').value.trim();
  let filas = ordenoData.rows;
  if (soloAlerta) filas = filas.filter(r => filaConAlerta(r, idx));
  if (buscar) filas = filas.filter(r => String(r[idx.rp] ?? '').includes(buscar));
  const numCols = cols.map((c, i) => ordenoData.rows.some(r => typeof r[i] === 'number'));
  const cellClase = (col, val) => {
    if (col === 'permiso' && val === 'NO ordeñar') return ' cell-alerta';
    if (col === 'apartar' && val === 'Apartar') return ' cell-alerta';
    if (col === 'tratamiento' && val === 'Sí') return ' cell-aviso';
    return '';
  };
  t.innerHTML = '<thead><tr>' + vis.map(i => `<th>${cols[i]}</th>`).join('') + '</tr></thead><tbody>' +
    filas.map(r => {
      const alerta = filaConAlerta(r, idx) ? ' class="fila-alerta"' : '';
      return `<tr${alerta}>` + vis.map(i =>
        `<td class="${numCols[i] ? 'num' : ''}${cellClase(cols[i], r[i])}">${(cols[i] === 'rp' && botonRP(r[i])) || fmt(r[i])}</td>`).join('') + '</tr>';
    }).join('') + '</tbody>';
}

function actualizarInfoOrdeno() {
  if (!ordenoData) { document.getElementById('ordeno-info').textContent = ''; return; }
  const cuenta = `${ordenoData.rows ? ordenoData.rows.length : 0} vacas`;
  let texto;
  if (ordenoData.simulacion) {
    texto = `Simulación con vacas reales del último ordeño · ${cuenta} en la plataforma`;
  } else if (ordenoData.modo === 'vivo') {
    texto = ordenoData.ordenando
      ? `Girando ahora · ${cuenta} en la plataforma`
      : `⚠ No hay ordeño en curso — última vuelta: ${ordenoData.momento || '—'} (${ordenoData.hace}) · ${cuenta}`;
  } else {
    const cab = ordenoData.momento ? `${ordenoData.momento} (${ordenoData.hace}) · ` : '';
    texto = cab + cuenta;
  }
  document.getElementById('ordeno-info').textContent = texto;
  document.getElementById('ordeno-titulo').textContent = ordenoData.simulacion ? 'Ordeño simulado'
    : ordenoData.ordenando ? 'Ordeño en marcha' : 'Último ordeño';
}

function renderOrdeno() {
  document.getElementById('rotativa-wrap').hidden = !esGrafica();
  document.getElementById('tabla-wrap').hidden = esGrafica();
  if (esGrafica()) renderRotativa(); else renderTabla();
  actualizarInfoOrdeno();
}

async function cargarOrdeno() {
  clearTimeout(ordenoReintento);
  cargarUnidadesRotativa();                 // sin esperarlas: la primera vez el servidor puede tardar en calcularlas
  const vivo = esGrafica() || modoVivo();   // la rotativa gráfica siempre usa la plataforma
  let modo = '';
  if (modoSim()) {
    modo = '&modo=simulacion' + (simReiniciar ? '&reiniciar=1' : '');
    simReiniciar = false;
  } else if (vivo) { modo = '&modo=vivo'; }
  try {
    const d = await pedirJSON('/api/ordeno?tambo=' + encodeURIComponent(tamboActual) + modo);
    ordenoData = d;
    const badge = document.getElementById('ordeno-badge');
    if (d.simulacion) { badge.className = 'badge vivo'; badge.textContent = '🎬 SIMULACIÓN'; }
    else if (d.en_vivo) { badge.className = 'badge vivo'; badge.textContent = 'EN VIVO'; }
    else { badge.className = 'badge historico'; badge.textContent = 'Último ordeño'; }
    renderOrdeno();
  } catch (e) {
    if (e.calentando) {
      document.getElementById('ordeno-badge').textContent = 'cargando…';
      ordenoReintento = setTimeout(cargarOrdeno, 3000);
    } else {
      document.getElementById('ordeno-info').textContent = 'Error: ' + e.message;
    }
  }
}

