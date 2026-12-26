// --- Check-list de control: el panel de lo que carga el operario -----------
// Los datos NO salen de DDM: salen de `checklist.db`, la base propia que
// escribe la mini app del celular (ver checklist.py). Por eso esta pantalla
// responde al instante aunque SQL Express esté ocupado.
let chartClDia = null;

function clPct(v) { return v == null ? '—' : fmt(v) + '%'; }

async function cargarChecklist() {
  const info = document.getElementById('cl-info');
  const hasta = document.getElementById('cl-hasta').value || hoyISO();
  const desde = document.getElementById('cl-desde').value || menosDias(hasta, 29);
  document.getElementById('cl-desde').value = desde;
  document.getElementById('cl-hasta').value = hasta;
  info.textContent = 'Calculando…';
  try {
    const d = await pedirJSON(`/api/checklist/estadisticas?tambo=${encodeURIComponent(tamboActual)}`
                              + `&desde=${desde}&hasta=${hasta}`);
    pintarChecklist(d);
    const visitas = d.visitas.length ? ` ${d.visitas.length} visita(s) a lugares.` : '';
    info.textContent = d.resumen.corridas
      ? `${d.resumen.corridas} carga(s) entre ${desde} y ${hasta}.${visitas}`
      : `Todavía no hay ninguna carga del check-list entre ${desde} y ${hasta}. `
        + `El operario las hace desde /checklist/ en el celular.${visitas}`;
  } catch (e) {
    info.textContent = 'Error: ' + e.message;
  }
}
document.getElementById('cl-aplicar').addEventListener('click', cargarChecklist);

function clFotos(base, ids, alt, lado = 110) {
  return ids.length ? `<div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">${
    ids.map(id => `<a href="${base}${id}" target="_blank"><img src="${base}${id}" alt="${alt}" loading="lazy"
      style="width:${lado}px;height:${lado}px;object-fit:cover;border-radius:8px"></a>`).join('')
  }</div>` : '';
}

// Quién estuvo en cada lugar con etiqueta, cuándo y con qué foto.
function pintarVisitas(d) {
  const caja = document.getElementById('cl-visitas');
  if (!d.lugares_activos && !d.visitas.length) {
    caja.innerHTML = '<div class="aviso">Todavía no hay lugares con etiqueta. Se crean en ⚙ Configuración › 📋 Check-list de control.</div>';
    return;
  }
  // La hora de la visita es la del celular; si llegó bastante después (sin señal), se dice cuándo.
  const llego = v => (new Date(v.guardada_en) - new Date(v.tomada_en) > 30 * 60 * 1000
    ? `<div class="aviso">llegó ${fechaCortaIot(v.guardada_en)}</div>` : '');
  const falta = d.lugares_activos ? `<div class="aviso" style="margin-bottom:6px">${d.sin_visitar_hoy.length
    ? `Sin visitar el ${fechaCortaIot(d.hoy + 'T00:00').slice(0, 9)}: ${d.sin_visitar_hoy.map(escHtml).join(', ')}`
    : `El ${fechaCortaIot(d.hoy + 'T00:00').slice(0, 9)} ya se visitaron todos los lugares.`}</div>` : '';
  caja.innerHTML = falta + (d.visitas.length ? `
    <div class="tabla-scroll"><table>
      <thead><tr><th>Cuándo</th><th>Lugar</th><th>Quién</th><th>Cómo estaba</th><th>Foto</th></tr></thead>
      <tbody>${d.visitas.map(v => `<tr>
        <td style="white-space:nowrap">${fechaCortaIot(v.tomada_en)}${llego(v)}</td>
        <td>${escHtml(v.lugar)}</td>
        <td>${escHtml(v.usuario)}</td>
        <td>${v.estado === 'ok' && !v.tareas_mal.length ? '✅ OK' : `<b>⚠ Con problema</b>${
          v.comentario ? `<div>${escHtml(v.comentario)}</div>` : ''}${
          v.tareas_mal.map(t => `<div class="aviso">${escHtml(t.tarea)}: ${escHtml(t.comentario || '')}</div>`).join('')}`}</td>
        <td>${clFotos('/checklist/visita/foto/', v.fotos, 'foto de la visita', 56)}</td></tr>`).join('')}
      </tbody></table></div>`
    : '<div class="aviso">No hay visitas en el período elegido.</div>');
}

function pintarChecklist(d) {
  const r = d.resumen, a = d.adherencia;
  // Cumplimiento y adherencia van uno al lado del otro a propósito: leídos por
  // separado se malinterpretan (ver la explicación de la pantalla).
  document.getElementById('cl-kpis').innerHTML = [
    ['Cumplimiento', clPct(r.cumplimiento)],
    ['Respuestas OK / NO', `${fmt(r.ok)} / ${fmt(r.no)}`],
    ['Adherencia por ordeñe', `${clPct(a.sesion.pct)} (${a.sesion.hechas} de ${a.sesion.esperadas})`],
    ['Adherencia diaria', `${clPct(a.diario.pct)} (${a.diario.hechas} de ${a.diario.dias ?? a.dias})`],
    ['Adherencia semanal', `${clPct(a.semanal.pct)} (${a.semanal.hechas} de ${a.semanal.esperadas})`],
    ['Fallas sin resolver', fmt(d.fallas.filter(f => f.abierta).length)],
  ].map(([l, v]) => `<div class="tile"><div class="label">${l}</div><div class="value">${v}</div></div>`).join('');

  pintarVisitas(d);

  // Cumplimiento (línea, 0-100) contra cargas del día (barras): si el
  // cumplimiento sube justo donde bajan las cargas, es que se cargó poco, no
  // que anduvo mejor.
  const o = optsDobleEje('% de cumplimiento', 'cargas del día');
  o.plugins.legend.display = true;
  o.scales.y.min = 0; o.scales.y.max = 100;
  chartClDia = dibujar('chart-cl-dia', chartClDia, {
    type: 'bar',
    data: { labels: d.por_dia.map(x => etiquetaDia(x.fecha)), datasets: [
      { type: 'bar', label: 'Cargas del día', data: d.por_dia.map(x => x.corridas),
        backgroundColor: SERIES[1], yAxisID: 'y1', maxBarThickness: 26, borderRadius: 3, order: 2 },
      linea('Cumplimiento', d.por_dia.map(x => x.cumplimiento), SERIES[4], { order: 1 }),
    ] },
    options: o,
  });

  document.getElementById('cl-ranking').innerHTML = d.ranking.length ? `
    <table><thead><tr><th>Sector</th><th>Tarea</th><th>Veces mal</th><th>OK</th><th>Cumplimiento</th></tr></thead>
    <tbody>${d.ranking.map(x => `<tr>
      <td>${escHtml(x.sector || '')}</td><td>${escHtml(x.tarea)}</td>
      <td style="text-align:right">${fmt(x.no)}</td>
      <td style="text-align:right">${fmt(x.ok)}</td>
      <td style="text-align:right">${clPct(x.cumplimiento)}</td></tr>`).join('')}
    </tbody></table>` : '<div class="aviso">Ninguna tarea dio NO en el período.</div>';

  const tablita = (titulo, filas) => filas.length ? `
    <table><thead><tr><th>${titulo}</th><th>OK</th><th>NO</th><th>Cumplimiento</th></tr></thead>
    <tbody>${filas.map(x => `<tr><td>${escHtml(x.clave)}</td>
      <td style="text-align:right">${fmt(x.ok)}</td>
      <td style="text-align:right">${fmt(x.no)}</td>
      <td style="text-align:right">${clPct(x.cumplimiento)}</td></tr>`).join('')}
    </tbody></table>` : `<div class="aviso">Sin datos de ${titulo.toLowerCase()}.</div>`;
  document.getElementById('cl-sectores').innerHTML = tablita('Sector', d.por_sector);
  document.getElementById('cl-usuarios').innerHTML = tablita('Responsable', d.por_usuario);

  document.getElementById('cl-fallas').innerHTML = d.fallas.length ? d.fallas.map(f => `
    <div class="card" style="margin:0 0 10px;padding:12px;border-left:4px solid ${
      f.abierta ? 'var(--peligro, #d03b3b)' : 'var(--ok, #1baf7a)'}">
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:baseline">
        <b>${escHtml(f.tarea)}</b>
        <span class="aviso">${escHtml(f.sector)} · ${f.fecha}${
          f.dias_mal > 1 ? ' al ' + f.ultimo_dia_mal + ` (${f.dias_mal} días mal)` : ''}${
          f.sesion ? ' · ' + f.sesion + 'º ordeñe' : ''} · ${escHtml(f.usuario)}</span>
        <span class="aviso" style="margin-left:auto">${f.abierta
          ? '⚠ sin resolver'
          : `resuelta el ${f.resuelta_el} (${f.dias_abierta} día/s)`}</span>
      </div>
      <div style="margin-top:6px">${escHtml(f.comentario || '')}</div>
      ${clFotos('/checklist/foto/', f.fotos, 'foto de la falla')}
      ${clFotos('/checklist/visita/foto/', f.fotos_visita || [], 'foto de la visita')}
    </div>`).join('') : '<div class="aviso">Ninguna falla registrada en el período.</div>';

  // Los huecos concretos, para poder reclamarlos con fecha y ordeñe.
  const falt = d.adherencia.faltantes;
  document.getElementById('cl-faltantes').innerHTML = falt.length ? `
    <table><thead><tr><th>Día</th><th>Qué falta</th></tr></thead>
    <tbody>${falt.map(f => `<tr><td>${f.fecha}</td>
      <td>${f.momento === 'sesion' ? f.sesion + 'º ordeñe' : 'Check-list diario'}</td></tr>`).join('')}
    </tbody></table>` : '<div class="aviso">No falta ninguna carga en el período. 👌</div>';
}

async function cargarTareas() {
  try {
    const d = await pedirJSON('/api/tareas?tambo=' + encodeURIComponent(tamboActual));
    tareasData = d.tareas;
    pintarTareas();
    clearTimeout(tareasTimer);
    if (d.calculando) tareasTimer = setTimeout(cargarTareas, 3000);
  } catch (e) {
    document.getElementById('tareas-grid').innerHTML = '<div class="aviso">No se pudieron cargar las tareas: ' + e.message + '</div>';
  }
}

let tambosInfo = {};   // id -> {nombre, produccion}

function aplicarCandadoProduccion() {
  // En tambos de producción se bloquea el cuadro de preguntas por IA.
  const prod = (tambosInfo[tamboActual] || {}).produccion;
  const card = document.getElementById('ia-card');
  const txt = document.getElementById('txt-pregunta');
  const btn = document.getElementById('btn-preguntar');
  if (!card) return;
  let aviso = document.getElementById('aviso-produccion');
  if (prod) {
    if (txt) txt.disabled = true;
    if (btn) btn.disabled = true;
    if (!aviso) {
      aviso = document.createElement('div');
      aviso.id = 'aviso-produccion';
      aviso.className = 'aviso';
      aviso.style.cssText = 'margin-top:8px;color:var(--warning)';
      card.appendChild(aviso);
    }
    aviso.textContent = '🔒 Preguntas por IA deshabilitadas: base de producción en vivo (solo lectura).';
  } else {
    if (txt) txt.disabled = false;
    if (btn && ia_disp) btn.disabled = false;
    if (aviso) aviso.remove();
  }
}

// Último tambo elegido, para no volver a pagar el "en frío" de SQL Express de
// un tambo que ni se quería mirar: sin esto, cada apertura de la app arranca
// en el tambo por defecto del backend y hay que cambiarlo a mano, calentando
// el caché de un tambo (el default) y después el que realmente se quería ver.
const ULTIMO_TAMBO_KEY = 'delpro_ultimo_tambo';
const MIS_TAMBOS_KEY = 'lactia_mis_tambos';      // los de quien entró: con eso arma su combo la pantalla de ingreso

// La pantalla en vivo de cada tipo de sala. El menú muestra solo la del tambo elegido, y pedir la de la otra lleva a la suya.
const PAGINAS_DE_ORDENO = { rotativa: 'ordeno', convencional: 'sala_cms' };

function paginaDeLaSala(id) {
  const sala = (tambosInfo[tamboActual] || {}).sala;
  if (!sala || (id !== 'ordeno' && id !== 'sala_cms')) return id;
  return PAGINAS_DE_ORDENO[sala] || id;
}

function aplicarMenuDeSala() {
  const sala = (tambosInfo[tamboActual] || {}).sala;
  Object.entries(PAGINAS_DE_ORDENO).forEach(([tipo, pagina]) => {
    const boton = document.querySelector(`.nav-item[data-pagina="${pagina}"]`);
    if (boton) boton.hidden = !!sala && tipo !== sala;      // sin saber el tipo, se ven las dos
  });
}

// El botón «📱 Vista tablet» del encabezado abre la sala del tambo elegido en la pantalla para tablet o pantalla táctil.
function actualizarBotonTablet() {
  const boton = document.getElementById('btn-vista-tablet');
  const sala = (tambosInfo[tamboActual] || {}).sala;
  boton.hidden = !sala;
  boton.href = (sala === 'convencional' ? '/sala/revision' : '/rotativa/revision') + '?tambo=' + encodeURIComponent(tamboActual);
}

async function cargarTambos() {
  const sel = document.getElementById('sel-tambo');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);   // los nombres los carga la gente
  try {
    const d = await pedirJSON('/api/tambos');
    tambosInfo = Object.fromEntries(d.tambos.map(t => [t.id, t]));
    // Esto corre de nuevo después de cada «Guardar configuración»: ahí se sigue en el tambo que se está mirando. El
    // recordado lo comparten todas las pestañas del navegador y puede ser otro: se pasaría a él con la pantalla vieja.
    // Lo elegido al ingresar (el paso que sigue a la clave) manda sobre lo recordado.
    const delIngreso = sel.dataset?.ingreso || '';
    let ultimo = tamboActual || delIngreso;
    if (!ultimo) {
      try { ultimo = localStorage.getItem(ULTIMO_TAMBO_KEY); } catch (e) { /* modo privado, etc. */ }
    }
    // Solo se respeta si sigue siendo una opción válida para este usuario --
    // un tambo dado de baja, o que el rol actual ya no ve, no debe dejar el
    // selector en blanco.
    tamboActual = (ultimo && d.tambos.some(t => t.id === ultimo)) ? ultimo
      : d.default || (d.tambos[0] && d.tambos[0].id) || '';
    sel.innerHTML = d.tambos.map(t =>
      `<option value="${esc(t.id)}"${t.id === tamboActual ? ' selected' : ''}>${esc(t.nombre)}${t.produccion ? ' (producción)' : ''}</option>`).join('');
    if (delIngreso) {
      sel.dataset.ingreso = '';       // vale una sola vez: queda como el último elegido, y después manda el selector
      try { localStorage.setItem(ULTIMO_TAMBO_KEY, tamboActual); } catch (e) { /* modo privado, etc. */ }
    }
    // La pantalla de ingreso ofrece estos, con el último puesto (ver login.html). Quedan guardados en este equipo.
    try {
      localStorage.setItem(MIS_TAMBOS_KEY, JSON.stringify(d.tambos.map(t =>
        ({ id: t.id, nombre: t.nombre + (t.produccion ? ' (producción)' : '') }))));
      if (!d.tambos.some(t => t.id === localStorage.getItem(ULTIMO_TAMBO_KEY))) localStorage.setItem(ULTIMO_TAMBO_KEY, tamboActual);
    } catch (e) { /* modo privado, etc. */ }
    aplicarCandadoProduccion();
    actualizarBotonTablet();
    aplicarMenuDeSala();
    // `onchange` y no `addEventListener`: cada vuelta sumaba otro oyente y cambiar de tambo repetía todos los pedidos.
    sel.onchange = () => {
      tamboActual = sel.value;
      document.getElementById('cfg-baja-estado').textContent = '';   // el aviso de una baja era de lo que se miraba antes
      actualizarBotonTablet();
      aplicarMenuDeSala();
      try { localStorage.setItem(ULTIMO_TAMBO_KEY, tamboActual); } catch (e) { /* modo privado, etc. */ }
      document.getElementById('resultado').hidden = true;  // el resultado era de otro tambo
      ultimoResultado = null;
      tareaAbierta = null;
      rutinaSesionIdx = 0;
      rutinaFechaPendiente = '';
      rutinaGruposDisponibles = [];      // los grupos de Rutina son de cada tambo
      aplicarCandadoProduccion();
      // Solo se recarga la página actual (las demás son datos de otro tambo,
      // pero recién se vuelven a pedir si el usuario realmente las visita).
      paginasCargadas.clear();
      // Ídem las pestañas pesadas de Rutina (Rendimiento Sala, Flujos): lo que
      // esté cargado es de OTRO tambo, así que hay que volver a ofrecer el
      // botón "▶ Calcular" la próxima vez que se abra cada una.
      RUTINA_TABS_PREPARADAS.clear();
      // Lo cargado en "Rodeos por día" es del tambo anterior: se oculta hasta volver a pedirlo.
      rodDatos = null; rodSel = null;
      tmDatos = null;      // el tablero del mixer también es del tambo anterior: se vuelve a pedir al abrir la pestaña
      cvDatos = cvMixer = llDatos = chDatos = null;    // ídem las tres de conversión
      [cvReintento, llReintento, chReintento].forEach(clearTimeout);
      opDatos = null;      // ídem los operarios del mixer
      evDatos = null;      // y la entrega contra producción por rodeo
      const rodCuerpo = document.getElementById('rod-cuerpo'); if (rodCuerpo) rodCuerpo.hidden = true;
      globalThis.dashboard?.limpiar();     // tarjetas y elección son del tambo anterior
      limpiarSala();      // la sala en vivo es del tambo anterior
      olvidarFicha();     // la ficha en pantalla es de un animal del tambo anterior
      // En un tambo con otro tipo de sala, la pantalla en vivo que estaba a la vista no es la suya: irAPagina la cambia.
      if (paginaDeLaSala(paginaActual) !== paginaActual) irAPagina(paginaActual);
      else cargarDatosDePagina(paginaActual);
      // La pestaña de Alimentación que está a la vista todavía muestra lo del tambo anterior: se la pide de nuevo.
      if (paginaActual === 'alimentacion') document.querySelector('#alim-tabs [aria-pressed="true"]')?.click();
      // La evolución NO se recarga sola: es pesada, se dispara solo con
      // "Aplicar" o "Ver mes completo".
      // Si el panel de "Configurar análisis" está abierto, mostrar ya los grupos de este tambo.
      const panelCfg = document.getElementById('rutina-config-panel');
      if (panelCfg && !panelCfg.hidden) cargarGruposRutina();
    };
  } catch (e) {
    sel.innerHTML = '<option>—</option>';
  }
}

document.getElementById('ordeno-refrescar').addEventListener('click', cargarOrdeno);
document.getElementById('ordeno-alertas').addEventListener('change', renderOrdeno);
document.getElementById('ordeno-buscar').addEventListener('input', renderOrdeno);
document.getElementById('ordeno-vivo').addEventListener('change', () => {
  cargarOrdeno(); reprogramarRefrescoOrdeno();
});
document.getElementById('ordeno-sim').addEventListener('change', () => {
  simReiniciar = modoSim();       // al encender, arranca la simulación de cero
  cargarOrdeno(); reprogramarRefrescoOrdeno();
});
document.getElementById('rot-desde').addEventListener('input', renderRotativa);
document.getElementById('rot-hasta').addEventListener('input', renderRotativa);
function cambiarVistaOrdeno(v) {
  ordenoVista = v;
  document.getElementById('vista-rotativa').classList.toggle('activa', v === 'rotativa');
  document.getElementById('vista-tabla').classList.toggle('activa', v === 'tabla');
  cargarOrdeno();                 // recarga con el modo correcto (rotativa → plataforma)
  reprogramarRefrescoOrdeno();
}
document.getElementById('vista-rotativa').addEventListener('click', () => cambiarVistaOrdeno('rotativa'));
document.getElementById('vista-tabla').addEventListener('click', () => cambiarVistaOrdeno('tabla'));
// El auto-refresco arranca/para solo mientras la página "Ordeño en vivo" está
// activa (ver irAPagina): no tiene sentido consultar de fondo una sección oculta.

