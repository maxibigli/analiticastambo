// --- Check-list de control: el panel de lo que carga el operario -----------
// Los datos NO salen de DDM: salen de `checklist.db`, la base propia que
// escribe la mini app del celular (ver checklist.py). Por eso esta pantalla
// responde al instante aunque SQL Express esté ocupado.
let chartClDia = null;

function clPct(v) { return v == null ? '—' : fmt(v) + '%'; }
const clDia = iso => fechaCortaIot(iso.slice(0, 10) + 'T00:00').slice(0, 9);     // '2026-12-27' -> 'dom 27/12'
const clCuantos = (n, uno, varios) => `${fmt(n)} ${n === 1 ? uno : varios}`;

async function cargarChecklist() {
  const info = document.getElementById('cl-info');
  const hasta = document.getElementById('cl-hasta').value || hoyISO();
  const desde = document.getElementById('cl-desde').value || menosDias(hasta, 29);
  document.getElementById('cl-desde').value = desde;
  document.getElementById('cl-hasta').value = hasta;
  info.textContent = 'Calculando…';
  const tambo = tamboActual;
  try {
    const d = await pedirJSON(`/api/checklist/estadisticas?tambo=${encodeURIComponent(tambo)}`
                              + `&desde=${desde}&hasta=${hasta}`);
    if (tambo !== tamboActual) return;
    document.getElementById('cl-cuerpo').hidden = false;      // antes de dibujar: un gráfico oculto queda sin tamaño
    pintarChecklist(d);
    const visitas = d.visitas.length ? ` ${clCuantos(d.visitas.length, 'visita', 'visitas')} a lugares.` : '';
    const periodo = `entre el ${clDia(desde)} y el ${clDia(hasta)}`;
    info.textContent = d.resumen.corridas
      ? `${clCuantos(d.resumen.corridas, 'carga', 'cargas')} ${periodo}.${visitas}`
      : `Todavía no hay ninguna carga del check-list ${periodo}. El operario las hace desde el celular.${visitas}`;
  } catch (e) {
    if (tambo !== tamboActual) return;
    document.getElementById('cl-cuerpo').hidden = true;       // que no queden los números del período o del tambo anterior
    info.textContent = 'No se pudo cargar: ' + e.message;
  }
}
document.getElementById('cl-aplicar').addEventListener('click', cargarChecklist);

function clFotos(base, ids, alt, lado = 110) {
  return ids.length ? `<div class="cl-fotos">${
    ids.map(id => `<a href="${base}${id}" target="_blank"><img src="${base}${id}" alt="${alt}" loading="lazy"
      width="${lado}" height="${lado}"></a>`).join('')
  }</div>` : '';
}

// Quién estuvo en cada lugar con etiqueta, cuándo y con qué foto.
function pintarVisitas(d) {
  const caja = document.getElementById('cl-visitas');
  if (!d.lugares_activos && !d.visitas.length) {
    caja.innerHTML = '<p class="rend-que">Todavía no hay lugares con etiqueta. Se crean en Configuración, en «Check-list de control».</p>';
    return;
  }
  // La hora de la visita es la del celular; si llegó bastante después (sin señal), se dice cuándo.
  const llego = v => (new Date(v.guardada_en) - new Date(v.tomada_en) > 30 * 60 * 1000
    ? `<div class="cl-dato">llegó ${fechaCortaIot(v.guardada_en)}</div>` : '');
  const falta = d.lugares_activos ? `<p class="rend-que">${d.sin_visitar_hoy.length
    ? `Sin visitar el ${clDia(d.hoy)}: ${d.sin_visitar_hoy.map(escHtml).join(', ')}.`
    : `El ${clDia(d.hoy)} ya se visitaron todos los lugares.`}</p>` : '';
  caja.innerHTML = falta + (d.visitas.length ? `
    <div class="tabla-scroll"><table>
      <thead><tr><th>Cuándo</th><th>Lugar</th><th>Quién</th><th>Cómo estaba</th><th>Foto</th></tr></thead>
      <tbody>${d.visitas.map(v => `<tr>
        <td style="white-space:nowrap">${fechaCortaIot(v.tomada_en)}${llego(v)}</td>
        <td>${escHtml(v.lugar)}</td>
        <td>${escHtml(v.usuario)}</td>
        <td>${v.estado === 'ok' && !v.tareas_mal.length ? '<span class="cl-estado">OK</span>' : `<span class="cl-estado mal">Con problema</span>${
          v.comentario ? `<div>${escHtml(v.comentario)}</div>` : ''}${
          v.tareas_mal.map(t => `<div class="cl-dato">${escHtml(t.tarea)}: ${escHtml(t.comentario || '')}</div>`).join('')}`}</td>
        <td>${clFotos('/checklist/visita/foto/', v.fotos, 'foto de la visita', 56)}</td></tr>`).join('')}
      </tbody></table></div>`
    : '<p class="rend-que">No hay visitas en el período elegido.</p>');
}

function pintarChecklist(d) {
  const r = d.resumen, a = d.adherencia;
  // Cumplimiento y adherencia van uno al lado del otro a propósito: leídos por
  // separado se malinterpretan (ver la explicación de la pantalla).
  document.getElementById('cl-kpis').innerHTML = entCifras([
    ['Problemas sin resolver', fmt(d.fallas.filter(f => f.abierta).length), `de ${fmt(d.fallas.length)} en el período`],
    ['Cumplimiento', clPct(r.cumplimiento), `${fmt(r.ok)} OK y ${fmt(r.no)} NO`],
    ['Adherencia por ordeñe', clPct(a.sesion.pct), `${fmt(a.sesion.hechas)} de ${fmt(a.sesion.esperadas)} cargas`],
    ['Adherencia diaria', clPct(a.diario.pct), `${fmt(a.diario.hechas)} de ${fmt(a.diario.dias ?? a.dias)} días`],
    ['Adherencia semanal', clPct(a.semanal.pct), `${fmt(a.semanal.hechas)} de ${fmt(a.semanal.esperadas)} semanas`],
  ]);

  pintarVisitas(d);

  // Cumplimiento (línea, 0-100) contra cargas del día (barras): si el
  // cumplimiento sube justo donde bajan las cargas, es que se cargó poco, no
  // que anduvo mejor.
  const o = optsDobleEje('% de cumplimiento', 'cargas del día');
  o.plugins.legend.display = true;
  o.scales.y.min = 0; o.scales.y.max = 100;
  o.scales.y1.ticks = { ...o.scales.y1.ticks, precision: 0 };
  chartClDia = dibujar('chart-cl-dia', chartClDia, {
    type: 'bar',
    data: { labels: d.por_dia.map(x => clDia(x.fecha)), datasets: [
      { type: 'bar', label: 'Cargas del día', data: d.por_dia.map(x => x.corridas),
        backgroundColor: SERIES[1] + '59', yAxisID: 'y1', maxBarThickness: 26, borderRadius: 3, order: 2 },
      linea('Cumplimiento', d.por_dia.map(x => x.cumplimiento), SERIES[0], { type: 'line', order: 1, tension: 0 }),
    ] },
    options: o,
  });

  document.getElementById('cl-ranking').innerHTML = d.ranking.length ? `
    <table><thead><tr><th>Sector</th><th>Tarea</th><th class="n">Veces mal</th><th class="n">OK</th><th class="n">Cumplimiento</th></tr></thead>
    <tbody>${d.ranking.map(x => `<tr>
      <td>${escHtml(x.sector || '')}</td><td>${escHtml(x.tarea)}</td>
      <td class="n">${fmt(x.no)}</td><td class="n">${fmt(x.ok)}</td><td class="n">${clPct(x.cumplimiento)}</td></tr>`).join('')}
    </tbody></table>` : '<p class="rend-que">Ninguna tarea dio NO en el período.</p>';

  const tablita = (titulo, filas) => filas.length ? `
    <table><thead><tr><th>${titulo}</th><th class="n">OK</th><th class="n">NO</th><th class="n">Cumplimiento</th></tr></thead>
    <tbody>${filas.map(x => `<tr><td>${escHtml(x.clave)}</td>
      <td class="n">${fmt(x.ok)}</td><td class="n">${fmt(x.no)}</td><td class="n">${clPct(x.cumplimiento)}</td></tr>`).join('')}
    </tbody></table>` : '<p class="rend-que">Sin cargas en el período.</p>';
  document.getElementById('cl-sectores').innerHTML = tablita('Sector', d.por_sector);
  document.getElementById('cl-usuarios').innerHTML = tablita('Responsable', d.por_usuario);

  const falla = f => `
    <div class="cl-falla">
      <div class="cl-falla-cab"><b>${escHtml(f.tarea)}</b>
        <span class="cl-estado${f.abierta ? ' mal' : ''}">${f.abierta ? 'Sin resolver'
          : `Resuelto el ${clDia(f.resuelta_el)}, en ${clCuantos(f.dias_abierta, 'día', 'días')}`}</span></div>
      <p class="cl-dato">${escHtml(f.sector)}, ${f.dias_mal > 1
        ? `del ${clDia(f.fecha)} al ${clDia(f.ultimo_dia_mal)} (${fmt(f.dias_mal)} días mal)` : clDia(f.fecha)}${
        f.sesion ? `, ${f.sesion}º ordeñe` : ''}. Lo cargó ${escHtml(f.usuario)}.</p>
      ${f.comentario ? `<p>${escHtml(f.comentario)}</p>` : ''}
      ${clFotos('/checklist/foto/', f.fotos, 'foto del problema')}
      ${clFotos('/checklist/visita/foto/', f.fotos_visita || [], 'foto de la visita')}
    </div>`;
  const abiertas = d.fallas.filter(f => f.abierta), resueltas = d.fallas.filter(f => !f.abierta);
  document.getElementById('cl-fallas').innerHTML = !d.fallas.length
    ? '<p class="rend-que">Ningún problema registrado en el período.</p>'
    : (abiertas.map(falla).join('') || '<p class="rend-que">No queda ninguno sin resolver.</p>')
      + (resueltas.length ? `<details class="explica-det"><summary>${clCuantos(resueltas.length, 'problema resuelto', 'problemas resueltos')}</summary>${
        resueltas.map(falla).join('')}</details>` : '');

  // Los huecos concretos, para poder reclamarlos con fecha y ordeñe: un renglón por día.
  const dias = new Map();
  d.adherencia.faltantes.forEach(f => dias.set(f.fecha, [...(dias.get(f.fecha) || []),
    f.momento === 'sesion' ? `${f.sesion}º ordeñe` : 'check-list diario']));
  document.getElementById('cl-faltantes').innerHTML = dias.size ? `
    <div class="tabla-scroll"><table><thead><tr><th>Día</th><th>Qué falta</th></tr></thead>
    <tbody>${[...dias].map(([fecha, que]) => `<tr><td>${clDia(fecha)}</td><td>${que.join(', ')}</td></tr>`).join('')}
    </tbody></table></div>` : '<p class="rend-que">No falta ninguna carga en el período.</p>';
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
      aviso.className = 'rend-info';
      card.appendChild(aviso);
    }
    aviso.textContent = 'En este tambo no se puede: es la base en vivo de DelPro. Usá las consultas listas o preguntale a LactIA, arriba.';
  } else {
    if (txt) txt.disabled = !ia_disp;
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
      tareaAbierta = null;
      rutinaSesionIdx = 0;
      rutinaFechaPendiente = '';
      rutinaGruposDisponibles = [];      // los grupos de Rutina son de cada tambo
      olvidarConsultas(); // la conversación con la IA, la consulta y el análisis son del tambo anterior
      aplicarCandadoProduccion();
      // Solo se recarga la página actual (las demás son datos de otro tambo,
      // pero recién se vuelven a pedir si el usuario realmente las visita).
      paginasCargadas.clear();
      olvidarRutina();     // las pestañas pesadas de Rutina también son del tambo anterior
      tmDatos = null;      // el tablero del mixer también es del tambo anterior: se vuelve a pedir al abrir la pestaña
      cvDatos = cvMixer = llDatos = chDatos = null;    // ídem las tres de conversión
      [cvReintento, llReintento, chReintento].forEach(clearTimeout);
      opDatos = null;      // ídem los operarios del mixer
      evDatos = null;      // y la entrega contra producción por rodeo
      globalThis.dashboard?.limpiar();     // tarjetas y elección son del tambo anterior
      limpiarSala();      // la sala en vivo es del tambo anterior
      olvidarProduccion();
      window.olvidarChequeo?.();     // los chequeos de máquina son de cada tambo
      olvidarRepro();     // resultados y rebaños de Análisis Reproductivo, de todas sus pestañas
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

