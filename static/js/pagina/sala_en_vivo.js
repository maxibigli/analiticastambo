// ---------------------------------------------------------------------------
// Sala en vivo (sala convencional, espina de pescado). El dibujo, las cifras y las listas son de
// static/js/sala_dibujo.js (los mismos de la tablet de la sala); acá van los pedidos, el refresco, la forma de la
// sala y la tabla. Los datos: /api/sala y /api/sala/panel (ver `sala_convencional.py` y `sala_panel.py`).
// ---------------------------------------------------------------------------
let salaData = null, salaPanel = null, salaConfig = null, salaTimer = null, salaReintento = null;
let salaErrorSala = '', salaErrorPanel = '', salaSerie = 0, salaPedido = 0;
let salaVista = 'grafica', salaPestania = 'alarmas';
const SALA_REFRESCO_MS = 8000;

function salaEsGrafica() { return salaVista === 'grafica'; }
function salaEsVivo() { return document.getElementById('sala-vivo').checked; }

// Un solo ciclo de refresco. La vuelta siguiente se programa recién cuando termina la anterior (una base lenta no
// amontona pedidos), y `salaSerie` descarta la vuelta que quedó a mitad cuando se reprogramó o se frenó.
function reprogramarRefrescoSala() {
  clearTimeout(salaTimer);
  const serie = ++salaSerie;
  const vuelta = async () => {
    await cargarSala();
    if (serie === salaSerie) salaTimer = setTimeout(vuelta, SALA_REFRESCO_MS);
  };
  salaTimer = setTimeout(vuelta, SALA_REFRESCO_MS);
}

function pararRefrescoSala() {
  salaSerie++;
  clearTimeout(salaTimer);
}

// Al cambiar de tambo no queda a la vista nada del anterior.
function limpiarSala() {
  salaData = salaPanel = null;
  salaErrorSala = salaErrorPanel = '';
  clearTimeout(salaReintento);
  const badge = document.getElementById('sala-badge');
  badge.className = 'badge historico';
  badge.textContent = '—';
  document.getElementById('sala-info').textContent = '';
  document.getElementById('sala-titulo').textContent = 'Sala en vivo';
  renderSala();
}

async function cargarSalaConfig() {
  try {
    salaConfig = await pedirJSON('/api/sala/config?tambo=' + encodeURIComponent(tamboActual));
    document.getElementById('sala-cfg-lados').value = salaConfig.lados;
    document.getElementById('sala-cfg-puestos').value = salaConfig.puestos_por_lado;
    document.getElementById('sala-cfg-ventana').value = salaConfig.ventana_vivo_min;
  } catch (e) { /* la config es secundaria: si falla, se sigue con lo que había */ }
}

async function guardarSalaConfig() {
  const cambios = {
    lados: document.getElementById('sala-cfg-lados').value,
    puestos_por_lado: document.getElementById('sala-cfg-puestos').value,
    ventana_vivo_min: document.getElementById('sala-cfg-ventana').value,
  };
  try {
    salaConfig = await pedirJSON('/api/sala/config?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cambios),
    });
    cargarSala();
  } catch (e) {
    alert('No se pudo guardar: ' + e.message);
  }
}

async function cargarSala() {
  clearTimeout(salaReintento);
  const tambo = tamboActual, mio = ++salaPedido, q = '?tambo=' + encodeURIComponent(tambo);
  const [grilla, panel] = await Promise.allSettled([
    pedirJSON('/api/sala' + q + (salaEsVivo() ? '&modo=vivo' : '')),
    pedirJSON('/api/sala/panel' + q),
  ]);
  if (mio !== salaPedido || tambo !== tamboActual) return;     // llegó tarde: ya hay otro pedido, u otro tambo

  // Lo que ya había llegado queda a la vista: lo que falla solo deja dicho el motivo. «Calentando» no es un error.
  const motivo = r => r.status === 'rejected' && !r.reason.calentando ? r.reason.message : '';
  if (grilla.status === 'fulfilled') salaData = grilla.value;
  if (panel.status === 'fulfilled') salaPanel = panel.value;
  salaErrorSala = motivo(grilla);
  salaErrorPanel = motivo(panel);

  const badge = document.getElementById('sala-badge'), info = document.getElementById('sala-info');
  if (salaErrorSala) {
    badge.className = 'badge historico';
    badge.textContent = 'No disponible';
    info.textContent = salaErrorSala;
  } else if (grilla.status === 'fulfilled') {
    const d = salaData;
    badge.className = d.en_vivo ? 'badge vivo' : 'badge historico';
    badge.textContent = d.en_vivo ? 'EN VIVO' : d.modo === 'vivo' ? 'Sin ordeño ahora' : 'Último ordeño';
    document.getElementById('sala-titulo').textContent = d.ordenando ? 'Ordeño en marcha' : 'Último ordeño';
    info.textContent = (d.momento ? `${d.momento} (${d.hace}) · ` : '') + `${d.vacas} vacas`;
  } else if (!salaData) {
    badge.textContent = 'cargando…';
  }
  renderSala();
  // La base todavía está preparando algo: se vuelve a pedir antes que en la vuelta normal.
  if (paginaActual === 'sala_cms' && [grilla, panel].some(r => r.status === 'rejected' && r.reason.calentando)) {
    salaReintento = setTimeout(cargarSala, 3000);
  }
}

function pintarSalaTabla() {
  const d = salaData;
  if (!d) { document.getElementById('sala-tabla').innerHTML = ''; return; }
  const soloAlerta = document.getElementById('sala-alertas').checked;
  const buscar = (document.getElementById('sala-buscar').value || '').trim();
  let filas = d.rows.map(f => Object.fromEntries(d.columns.map((c, i) => [c, f[i]])));
  if (soloAlerta) filas = filas.filter(f => f.a_baja || f.a_cond || f.a_sangre || f.a_retirada);
  if (buscar) filas = filas.filter(f => String(f.rp || '').includes(buscar));
  tablaInteractiva('sala-tabla', [
    { clave: 'lado', titulo: 'Lado', tipo: 'num' },
    { clave: 'puesto', titulo: 'Puesto', tipo: 'num' },
    { clave: 'bloque', titulo: 'Bloque', tipo: 'num' },
    // En vivo: abre la ventana de la vaca, sin salir del ordeño.
    { clave: 'rp', titulo: 'RP', tipo: 'num', fmt: v => botonRP(v) ?? fmt(v) },
    { clave: 'grupo_nombre', titulo: 'Rodeo' },
    { clave: 'dias', titulo: 'Días', tipo: 'num' },
    { clave: 'produccion_kg', titulo: 'Kg', fmt: v => fmtDec(v, 1) },
    { clave: 'esperada_kg', titulo: 'Esperada', fmt: v => fmtDec(v, 1) },
    { clave: 'conductividad', titulo: 'Cond.', tipo: 'num' },
    { clave: 'scc', titulo: 'SCC', tipo: 'num' },
    { clave: 'reproductivo', titulo: 'Reproductivo' },
    { clave: 'tratamiento_det', titulo: 'Tratamiento' },
    { clave: 'retiro_leche', titulo: 'Retiro leche' },
    { clave: 'a_baja', titulo: 'Baja', tipo: 'bool' },
    { clave: 'a_cond', titulo: 'Cond.', tipo: 'bool' },
    { clave: 'a_sangre', titulo: 'Sangre', tipo: 'bool' },
    { clave: 'a_retirada', titulo: 'Retirada', tipo: 'bool' },
  ], filas, { orden: 'lado' });
}

function renderSala() {
  document.getElementById('sala-grafica-wrap').hidden = !salaEsGrafica();
  document.getElementById('sala-tabla-wrap').hidden = salaEsGrafica();
  pintarSalaEnVivo({ d: salaData, panel: salaPanel, pestania: salaPestania, errorPanel: salaErrorPanel, errorSala: salaErrorSala });
  if (!salaEsGrafica()) pintarSalaTabla();
}

document.getElementById('sala-vista-grafica').addEventListener('click', () => {
  salaVista = 'grafica';
  document.getElementById('sala-vista-grafica').classList.add('activa');
  document.getElementById('sala-vista-tabla').classList.remove('activa');
  renderSala();
});
document.getElementById('sala-vista-tabla').addEventListener('click', () => {
  salaVista = 'tabla';
  document.getElementById('sala-vista-tabla').classList.add('activa');
  document.getElementById('sala-vista-grafica').classList.remove('activa');
  renderSala();
});
document.getElementById('sala-vivo').addEventListener('change', cargarSala);
document.getElementById('sala-refrescar').addEventListener('click', cargarSala);
document.getElementById('sala-config-toggle').addEventListener('click', () => {
  const c = document.getElementById('sala-config');
  c.hidden = !c.hidden;
});
document.getElementById('sala-cfg-guardar').addEventListener('click', guardarSalaConfig);
document.getElementById('sala-alertas').addEventListener('change', renderSala);
document.getElementById('sala-buscar').addEventListener('input', renderSala);
document.getElementById('sala-pestanias').addEventListener('click', e => {
  const b = e.target.closest('[data-tab]');
  if (!b) return;
  salaPestania = b.dataset.tab;
  renderSala();
});
// Tocar un puesto o una vaca de las listas abre su ficha, con lo de este ordeño arriba.
hvEnlazar('#sala-grafica [data-p], #sala-lista [data-p], #sala-lista [data-rp], #sala-tabla [data-rp]',
  { datos: () => salaVisible(salaData), ahora: (p, f, idx) => ahoraSala(p, f, idx, salaPanel) });

function cargarDatosDePagina(id) {
  if (paginasCargadas.has(id)) return;
  paginasCargadas.add(id);
  if (id === 'dashboard') globalThis.dashboard?.cargar();
  else if (id === 'ordeno') { cargarOrdeno(); cargarMantenimiento(); cargarIncidentesDia(); }
  else if (id === 'sala_cms') { cargarSalaConfig().then(cargarSala); }
  // Sólo la pestaña "Análisis de Rutina" carga al entrar. Rendimiento Sala y
  // Flujos son consultas pesadas y ahora viven en pestañas: las prepara
  // `prepararTabRutina` la primera vez que se abre cada una, para no disparar
  // tres consultas grandes por entrar a la sección.
  else if (id === 'rutina') { cargarRutina(rutinaFechaPendiente); rutinaFechaPendiente = ''; window.cargarDevolucion?.(); window.cargarUnidades?.(); }   // miran si están a la vista
  else if (id === 'chequeo') window.cargarChequeo?.();      // _chequeo.html (solo administradores)
  else if (id === 'produccion') cargarProduccion();
  // 'proyeccion' pasó a ser la última pestaña de 'repro': la ofrece el
  // handler de #repro-tabs al abrirla, igual que las demás pestañas pesadas
  // de esa barra.
  // Parámetros Reproductivos y Calibración de Objetivos se movieron a
  // ⚙ Configuración (24/08/2026: son configuración del tambo, no un análisis
  // que se compare entre períodos). Arranca en Resultados, la primera
  // pestaña que queda acá; el resto carga al entrar en cada una.
  else if (id === 'repro') document.querySelector('#repro-tabs [aria-pressed="true"]')?.click();   // ofrece la pestaña que está abierta
  else if (id === 'alimentacion') cargarConciliacion(false);
  else if (id === 'rentabilidad') { if (window.rentabilidad) window.rentabilidad.abrir(); }
  else if (id === 'entregas') {
    // Lo del comprador que haya dibujado puede ser de otro tambo, o de antes de cambiar la configuración.
    limpiarLaser();
    limpiarComparar();
    limpiarCicla();
    limpiarBalance();
    limpiarDespachos();
    activarAPedido('cicla-info', cargarCicla, 'las cargas de leche', DEMORA);
    activarAPedido('comparar-info', cargarComparar, 'la comparación con el comprador', DEMORA);
    activarAPedido('balance-info', cargarBalance, 'el balance de leche', DEMORA);
    cargarLaser();
    cargarDespachos();
  }
  else if (id === 'salud') cargarSalud();
  else if (id === 'tareas') cargarTareas();
  else if (id === 'checklist') cargarChecklist();
  else if (id === 'sensehub') cargarSenseHub();
  else if (id === 'consultas') cargarPredefinidas();
  else if (id === 'informes') cargarInformes();
  else if (id === 'comparar') cargarComparaTambos();
  else if (id === 'tablero') cargarTablero();
  else if (id === 'configuracion') cargarConfiguracion();
  // La pestaña "Evolución" (dentro de 'rutina') NO se autocarga: sigue
  // esperando "Aplicar" / "Ver mes completo", igual que cuando era página.
}

