// ---------------------------------------------------------------------------
// Rutina de ordeño: identificación → colocación de pezonera → retiro, por
// sesión, con un score 0-100% que resume la calidad de la rutina.
// ---------------------------------------------------------------------------
// Puestos físicos de la sala ACTIVA (80 en la rotativa, lados×puestos_por_lado
// en una convencional — ver salas.de().cantidad_puestos en el backend). Se usa
// para escalar el eje del gráfico de sesión: sin esto, San José (32 puestos)
// quedaba dibujado contra un eje de 80, con todos los datos apretados abajo.
function rutinaPuestos() {
  return (tambosInfo[tamboActual] || {}).puestos || 80;
}
let rutinaData = null, rutinaSesionIdx = 0, rutinaZoom = 1;

// El score puede venir NULO: cuando la sala no registra lo suficiente como
// para calificarla, el backend devuelve null en vez de un número optimista
// (ver PESO_MINIMO_SCORE en rutina.py). Sin esto la pantalla mostraba "null%".
function textoScore(v, largo) {
  if (v == null) return largo ? 'Sin calificar' : '—';
  return v + '%';
}

function colorScore(v) {
  if (v == null) return 'var(--muted)';
  if (v >= 85) return 'var(--good)';
  if (v >= 65) return 'var(--warning)';
  return 'var(--critical)';
}

// --- Configurar análisis: qué grupos entran en la Rutina. Es lo único de este panel que queda por navegador: los pesos
// de la nota y el objetivo de colocación son de cada tambo (⚙ Configuración › Calificación de ordeño, ver
// calificacion.py), así todos ven la misma nota. Cada tambo recuerda sus propios grupos.
let rutinaGruposDisponibles = [];
let rutinaFechaPendiente = '';      // el día que se estaba mirando cuando se cambió la calificación

function claveGruposRutina() { return 'delpro_rutina_grupos_' + tamboActual; }

// null = todos tildados.
function gruposRutina() {
  try {
    const grupos = JSON.parse(localStorage.getItem(claveGruposRutina()));
    return Array.isArray(grupos) && grupos.length ? grupos : null;
  } catch (e) { return null; }
}

function guardarGruposRutina(grupos) {
  try {
    if (grupos && grupos.length) localStorage.setItem(claveGruposRutina(), JSON.stringify(grupos));
    else localStorage.removeItem(claveGruposRutina());
  } catch (e) { /* storage bloqueado: queda sin filtrar */ }
}

// Query string con el filtro de grupos (vacío si no se filtró nada).
function paramsRutinaConfig() {
  const grupos = gruposRutina();
  return grupos ? '&grupos=' + encodeURIComponent(grupos.join(',')) : '';
}
// --- fin de los grupos de Rutina

async function cargarGruposRutina() {
  const cont = document.getElementById('rutina-grupos-check');
  if (!cont) return;
  const tambo = tamboActual;
  cont.innerHTML = '';
  try {
    const d = await pedirJSON('/api/rutina/grupos?tambo=' + encodeURIComponent(tambo));
    if (tambo !== tamboActual) return;      // llegó tarde: ya se está mirando otro tambo
    const idx = { grupo: d.columns.indexOf('grupo'), cantidad: d.columns.indexOf('cantidad'),
                  nombre: d.columns.indexOf('nombre') };
    // Se muestra el nombre real de DelPro ("Rodeo 1"), pero la clave sigue
    // siendo el OID interno, que es con lo que filtra el backend.
    rutinaGruposDisponibles = d.rows.map(r => ({
      grupo: r[idx.grupo], cantidad: r[idx.cantidad],
      nombre: idx.nombre >= 0 ? r[idx.nombre] : null,
    }));
    const marcados = gruposRutina();
    cont.innerHTML = rutinaGruposDisponibles.map(g => `
      <label class="aviso" style="display:flex;align-items:center;gap:5px">
        <input type="checkbox" data-grupo="${g.grupo}" ${(!marcados || marcados.includes(g.grupo)) ? 'checked' : ''}>
        ${g.nombre || 'Grupo ' + g.grupo} (${g.cantidad})
      </label>`).join('');
  } catch (e) {
    if (tambo === tamboActual) cont.innerHTML = `<span class="aviso">Error cargando grupos: ${e.message}</span>`;
  }
}

document.getElementById('rutina-config-toggle').addEventListener('click', () => {
  const panel = document.getElementById('rutina-config-panel');
  panel.hidden = !panel.hidden;
  if (!panel.hidden && !rutinaGruposDisponibles.length) cargarGruposRutina();
});

document.getElementById('rutina-config-aplicar').addEventListener('click', () => {
  const checks = Array.from(document.querySelectorAll('#rutina-grupos-check input[type=checkbox]'));
  if (!checks.length) return;
  const todos = checks.every(chk => chk.checked);
  guardarGruposRutina(todos ? null : checks.filter(chk => chk.checked).map(chk => Number(chk.dataset.grupo)));
  cargarRutina(document.getElementById('rutina-fecha').value);
});

document.getElementById('rutina-config-reset').addEventListener('click', () => {
  guardarGruposRutina(null);
  cargarGruposRutina();
  cargarRutina(document.getElementById('rutina-fecha').value);
});

// Solo existe para quien puede entrar a ⚙ Configuración.
document.getElementById('rutina-ir-calificacion')?.addEventListener('click', () => {
  irAPagina('configuracion');
  document.querySelector('#config-tabs [data-tab="calificacion"]')?.click();
  window.scrollTo(0, 0);
});

async function cargarRutina(fecha) {
  const info = document.getElementById('rutina-info');
  cargarRutinaCamaras();   // en paralelo: no bloquea el gráfico si tarda o falla
  try {
    let url = '/api/rutina?tambo=' + encodeURIComponent(tamboActual) + paramsRutinaConfig();
    if (fecha) url += '&fecha=' + encodeURIComponent(fecha);
    const d = await pedirJSON(url);
    rutinaData = d;
    const inp = document.getElementById('rutina-fecha');
    if (inp.value !== d.fecha) inp.value = d.fecha;
    rutinaSesionIdx = Math.min(rutinaSesionIdx, Math.max(0, d.sesiones.length - 1));
    pintarRutinaSesiones();
    pintarRutinaSesion();
    info.textContent = (d.sesiones.length
      ? `${d.sesiones.length} sesión(es) el ${d.fecha}`
      : `Sin ordeños registrados el ${d.fecha}.`)
      + (d.incompleto ? ' ⚠ Día con muchísimo movimiento: el análisis puede estar incompleto.' : '')
      + (d.aviso_rodeos ? ' ⚠ ' + d.aviso_rodeos : '');
    // "Sin identificar" sale de una consulta aparte que se calienta en
    // segundo plano (ver api_rutina en app.py): a diferencia de la consulta
    // principal, esta NO frena la pantalla con un 202 "calentando" -- llega
    // ya con las sesiones armadas, solo que sin ese dato todavía. Sin este
    // reintento quedaba pegado en 0 hasta que alguien recargaba a mano
    // (reportado 09/09/2026).
    if (d.sin_id_pendiente) setTimeout(() => cargarRutina(fecha), 3000);
  } catch (e) {
    if (e.calentando) { info.textContent = e.message; setTimeout(() => cargarRutina(fecha), 3000); }
    else { info.textContent = 'Error: ' + e.message; document.getElementById('rutina-cuerpo').innerHTML = ''; }
  }
}

// Sin identificar de una sesión, de las DOS fuentes que existen (ver
// app.py::api_rutina): el comodín normal (`v.sin_duenio`, tiene toda la
// info de una visita) y los ordeños SIN NINGUNA lectura de collar
// (`s.sin_lectura`, invisibles para `sql_rutina` a propósito -- ver
// rutina.sql_sin_id). El tambo no distingue las dos al mirar la pantalla,
// así que se muestran juntas, ordenadas por hora.
function sinIdentificarDe(s) {
  const deVisitas = s.visitas.filter(v => v.sin_duenio)
    .map(v => ({ puesto: v.puesto, rp: v.rp, hora: v.hora_id }));
  const deSinLectura = s.sin_lectura || [];
  return [...deVisitas, ...deSinLectura].sort((a, b) => new Date(a.hora) - new Date(b.hora));
}

// Tira horizontal de una sesión: los mismos bloques de rodeo del gráfico de
// detalle, más una marca por retiro lerdo — para leer de un vistazo cómo vino
// la sesión sin tener que abrir el detalle primero.
function rutinaTiraSVG(s) {
  const W = 700, H = 30;
  const inicio = new Date(s.inicio).getTime(), fin = new Date(s.fin).getTime();
  const dur = Math.max(fin - inicio, 1000);
  const x = t => Math.min(W, Math.max(0, ((t - inicio) / dur) * W));
  let rects = '';
  s.grupos.forEach(g => {
    const x0 = x(new Date(g.inicio).getTime()), x1 = x(new Date(g.fin).getTime());
    rects += `<rect x="${x0.toFixed(1)}" y="0" width="${Math.max(1, x1 - x0).toFixed(1)}" height="${H}" fill="${g.color}" opacity=".3"/>`;
  });
  let marcas = '';
  s.visitas.forEach(v => {
    if (v.lerda && v.hora_fin) {
      const xt = x(new Date(v.hora_fin).getTime());
      marcas += `<rect x="${(xt - 1.2).toFixed(1)}" y="3" width="2.4" height="${H - 6}" fill="var(--critical)"/>`;
    }
  });
  // Sin identificar (las dos fuentes, ver sinIdentificarDe) en violeta, arriba
  // de la tira (mitad superior) para no pisarse con la marca roja de retiro
  // lerdo si caen en el mismo instante -- las dos son visibles por separado.
  sinIdentificarDe(s).forEach(r => {
    const xt = x(new Date(r.hora).getTime());
    marcas += `<rect x="${(xt - 1.2).toFixed(1)}" y="3" width="2.4" height="${H / 2 - 3}" fill="var(--sinid)"/>`;
  });
  return `<svg class="rs-tira" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img"
    aria-label="Bloques de rodeo de la sesión, con marcas de retiro lerdo y de vacas sin identificar">${rects}${marcas}</svg>`;
}

// Estadísticas rápidas de una sesión, leídas de lo que YA calculó el backend
// (mismo `s.detalle` que arma el detalle de abajo) — nada nuevo se consulta.
function statsRutinaFila(s) {
  const prep = s.detalle.find(d => d.clave === 'prep_90s');
  // Igual que en pintarRutinaSesion: un componente con peso 0 es uno que el
  // tambo apagó a propósito, no se reintroduce acá.
  const ident = s.detalle.find(d => d.clave === 'identificacion' && d.peso > 0);
  const lerdas = s.visitas.filter(v => v.lerda).length;
  const sinId = sinIdentificarDe(s).length;
  let html = '';
  if (prep && prep.valor != null) {
    html += `<div class="rs-stat"><b style="color:${colorScore(prep.valor)}">${prep.valor}%</b>colocación</div>`;
  }
  if (ident && ident.valor != null) {
    html += `<div class="rs-stat"><b style="color:${colorScore(ident.valor)}">${ident.valor}%</b>identificación</div>`;
  }
  html += `<div class="rs-stat"><b style="color:${lerdas ? 'var(--critical)' : 'var(--good)'}">${lerdas}</b>retiro(s) lento(s)</div>`;
  html += `<div class="rs-stat"><b style="color:${sinId ? 'var(--sinid)' : 'var(--good)'}">${sinId}</b>sin identificar</div>`;
  return html;
}

function pintarRutinaSesiones() {
  const cont = document.getElementById('rutina-sesiones');
  if (!rutinaData || !rutinaData.sesiones.length) { cont.innerHTML = ''; return; }
  const hora = iso => new Date(iso).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' });
  cont.innerHTML = rutinaData.sesiones.map((s, i) => {
    const activa = i === rutinaSesionIdx;
    const grupitos = s.grupos.filter((g, gi) => s.grupos.findIndex(g2 => g2.grupo === g.grupo) === gi)
      .map(g => `<span><i style="background:${g.color}"></i>${g.nombre || 'Grupo ' + (g.grupo ?? '—')}</span>`).join('');
    return `
    <button class="rutina-sesion-fila${activa ? ' activa' : ''}" data-i="${i}">
      <div>
        <div class="rs-score" style="color:${colorScore(s.score)}">${textoScore(s.score)}</div>
        <div class="rs-hora">${hora(s.inicio)}–${hora(s.fin)}<br>${s.vacas} vacas</div>
      </div>
      <div class="rs-mid">
        ${rutinaTiraSVG(s)}
        <div class="rs-tira-leyenda">${grupitos}</div>
      </div>
      <div class="rs-stats">
        ${statsRutinaFila(s)}
        <div class="rs-chevron">${activa ? 'Detalle abierto ▾' : 'Ver detalle ›'}</div>
      </div>
    </button>`;
  }).join('');
  cont.querySelectorAll('.rutina-sesion-fila').forEach(b => b.addEventListener('click', () => {
    rutinaSesionIdx = Number(b.dataset.i);
    pintarRutinaSesiones();
    pintarRutinaSesion();
    document.getElementById('rutina-chart').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }));
  // Click en la tira mini -> el popover de cámaras directo, SIN esperar a
  // abrir el detalle de esa sesión (pedido del tambo: elegir la cámara desde
  // el resumen de arriba, no solo desde el gráfico grande de abajo).
  // stopPropagation: la tira vive DENTRO del <button> de la fila -- sin esto
  // el click también dispararía el listener de arriba (seleccionar la
  // sesión y scrollear al detalle), que acá no corresponde.
  cont.querySelectorAll('.rs-tira').forEach((svg, i) => {
    svg.addEventListener('click', (e) => {
      e.stopPropagation();
      const s = rutinaData.sesiones[i];
      const rect = svg.getBoundingClientRect();
      const inicio = new Date(s.inicio).getTime(), fin = new Date(s.fin).getTime();
      const dur = Math.max(fin - inicio, 1000);
      // El viewBox (0 0 700 30) SÍ está escalado por CSS acá (width:100% del
      // ancho disponible, a diferencia del gráfico grande donde width===
      // viewBox) -- por eso se divide por rect.width, no por 700 a secas.
      const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      mostrarPopoverCamaras(e.clientX, e.clientY, new Date(inicio + frac * dur).toISOString());
    });
  });
}

function pintarRutinaSesion() {
  const cuerpo = document.getElementById('rutina-cuerpo');
  if (!rutinaData || !rutinaData.sesiones.length) { cuerpo.innerHTML = ''; return; }
  const s = rutinaData.sesiones[rutinaSesionIdx];
  // Peso 0 = el tambo lo sacó de "Evaluación de Manejo" en el rediseño (ver
  // CLAUDE.md) -- sigue calculándose (el editor de pesos en ⚙ Configurar
  // análisis lo puede reactivar sin tocar código) pero no se muestra acá,
  // para que la lista coincida con los componentes que el tambo definió.
  const barras = s.detalle.filter(d => d.peso > 0).map(d => `
    <div class="rm-fila">
      <div class="rm-cab"><span>${d.label} <span style="opacity:.6">(${d.peso}%)</span></span><span class="rm-val" style="color:${colorScore(d.valor)}">${d.valor == null ? 'sin datos' : d.valor + '%'}</span></div>
      <div class="rm-barra"><div style="width:${d.valor == null ? 0 : d.valor}%;background:${colorScore(d.valor)}"></div></div>
    </div>`).join('');
  // "Evaluación de Incidentes": análisis APARTE del de manejo, sobre lo que
  // registra la máquina en cada ordeño (recolocaciones/deslizamientos/
  // bloqueos/retiradas forzadas/patadas) — ver rutina.componente_incidentes.
  const incidentes = s.incidentes || { score: null, detalle: [] };
  const barrasIncidentes = incidentes.detalle.map(d => `
    <div class="rm-fila">
      <div class="rm-cab"><span>${d.label} <span style="opacity:.6">(${d.peso}%)</span></span><span class="rm-val" style="color:${colorScore(d.valor)}">${d.valor == null ? 'sin datos' : d.valor + '%'}</span></div>
      <div class="rm-barra"><div style="width:${d.valor == null ? 0 : d.valor}%;background:${colorScore(d.valor)}"></div></div>
      <div class="aviso" style="font-size:11px;margin-top:2px;opacity:.8">${d.info}</div>
    </div>`).join('');
  const hallazgos = s.hallazgos.length
    ? '<ul class="rutina-hallazgos">' + s.hallazgos.map(h => `<li>${h.texto}</li>`).join('') + '</ul>'
    : '<div class="aviso">Sin hallazgos relevantes en esta sesión.</div>';
  // Listado COMPLETO (no los 5 de hallazgos) de vacas sin identificar, para
  // poder investigar de verdad qué está fallando -- puesto y hora exacta de
  // cada una, ordenadas por hora. Cada fila abre el popover de cámaras (ver
  // más abajo) en ese momento puntual, para cruzar contra la grabación.
  const sinIdentificar = sinIdentificarDe(s);
  const listaSinId = sinIdentificar.map(r => `
    <button type="button" class="rutina-sinid-fila" data-hora="${r.hora}">
      <span>Puesto ${r.puesto}</span><span>${new Date(r.hora).toLocaleTimeString('es-AR')}</span>
    </button>`).join('');
  cuerpo.innerHTML = `
    <div style="flex-basis:100%;display:flex;align-items:center;gap:8px;margin-bottom:2px">
      <label class="aviso" style="display:flex;align-items:center;gap:8px">🔍 Zoom
        <input type="range" id="rutina-zoom" min="1" max="15" step="0.5" value="${rutinaZoom}" style="width:160px">
        <span id="rutina-zoom-val">${rutinaZoom}×</span>
      </label>
      <button class="secundario" id="rutina-zoom-reset" style="margin-left:6px">Restablecer</button>
    </div>
    <div id="rutina-chart"></div>
    <div class="rutina-panel">
      <div class="rutina-panel-col">
        <div>
          <div class="aviso">Puntaje de la sesión</div>
          <div class="rutina-score-nota" style="color:${colorScore(s.score)}">${textoScore(s.score, true)}</div>
          <div class="aviso">${s.duracion_min} min · ${s.vacas} vacas</div>
          ${s.score == null ? `<div class="aviso" style="margin-top:6px">Esta sala no registra
            lo suficiente como para calificar la rutina: mirá el detalle de abajo para ver qué
            componente no se pudo evaluar y por qué.</div>` : ''}
        </div>
        <div class="rutina-medidor">${barras}</div>
      </div>
      <div class="rutina-panel-col">
        <div>
          <div class="aviso">Evaluación de Incidentes</div>
          <div class="rutina-score-nota" style="color:${colorScore(incidentes.score)}">${textoScore(incidentes.score, true)}</div>
          <div class="aviso">Lo que registra la máquina en cada ordeño, aparte del manejo del corral.</div>
        </div>
        <div class="rutina-medidor">${barrasIncidentes}</div>
      </div>
      ${sinIdentificar.length ? `
      <div class="rutina-panel-col">
        <div class="aviso" style="margin-bottom:4px">Sin identificar (${sinIdentificar.length}) —
          click en una fila para ver la cámara de ese momento</div>
        <div class="rutina-sinid-lista">${listaSinId}</div>
      </div>` : ''}
      <div class="rutina-panel-col">
        <div class="aviso" style="margin-bottom:4px">Hallazgos</div>
        ${hallazgos}
      </div>
    </div>`;
  document.getElementById('rutina-zoom').addEventListener('input', (e) => {
    rutinaZoom = Number(e.target.value);
    document.getElementById('rutina-zoom-val').textContent = rutinaZoom + '×';
    renderRutinaChart(rutinaData.sesiones[rutinaSesionIdx]);
  });
  document.getElementById('rutina-zoom-reset').addEventListener('click', () => {
    rutinaZoom = 1;
    document.getElementById('rutina-zoom').value = 1;
    document.getElementById('rutina-zoom-val').textContent = '1×';
    renderRutinaChart(rutinaData.sesiones[rutinaSesionIdx]);
  });
  renderRutinaChart(s);
}

