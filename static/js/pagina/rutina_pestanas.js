// --- Pestañas de "Rutina de ordeño" (menú secundario horizontal) -----------
// Mismo patrón que #config-tabs. Cada pestaña puede faltar (cada una tiene su
// permiso en auth.PAGINAS_POR_ROL y la plantilla la omite si no lo tiene), y
// la barra entera puede no existir, así que todo esto tolera ids ausentes.
const RUTINA_TABS = {
  rutina: ['rutina-card'],
  rendimiento: ['panel-rendimiento'],
  flujos: ['panel-flujos'],
  rodeos: ['panel-rodeos'],
  evolucion: ['panel-evolucion'],
  devolucion: ['panel-devolucion'],
  unidades: ['panel-unidades'],
  detallado: ['panel-detallado'],
};

// Rendimiento Sala y Flujos son consultas PESADAS. Cuando eran páginas se
// ofrecían con el botón "▶ Calcular" al entrar; ahora se ofrecen la primera
// vez que se abre su pestaña. Tiene que ser UNA sola vez: `activarAPedido`
// pisa el contenido del contenedor con el botón, así que llamarlo de nuevo
// borraría el resultado ya cargado y lo volvería a pedir.
const RUTINA_TABS_PREPARADAS = new Set();

function prepararTabRutina(tab) {
  if (RUTINA_TABS_PREPARADAS.has(tab)) return;
  RUTINA_TABS_PREPARADAS.add(tab);
  if (tab === 'rendimiento') {
    activarAPedido('rend-dia-info', cargarRendimientoDia, 'rendimiento de ordeño por día', DEMORA);
    activarAPedido('rend-info', cargarRendimiento, 'rendimiento de sala', DEMORA);
  } else if (tab === 'flujos') {
    activarAPedido('flu-info', cargarFlujos, 'flujos de ordeño', DEMORA);
  } else if (tab === 'rodeos') {
    activarAPedido('rod-info', cargarRodeos, 'los rodeos por día', DEMORA);
  } else if (tab === 'detallado') {
    activarAPedido('det-info', () => window.cargarDetallado(), 'el análisis detallado', DEMORA);     // _detallado.html (solo administradores)
  }
  // 'evolucion' no se prepara: espera "Aplicar" / "Ver mes completo".
}

// Al cambiar de tambo: lo que quedó en las pestañas pesadas es del anterior. Se oculta, se cortan los reintentos y la
// pestaña que está a la vista vuelve a ofrecer «▶ Calcular» (las demás, cuando se abran).
function olvidarRutina() {
  [rendReintento, rendDiaReintento, fluReintento, rodReintento, evolucionTimer].forEach(clearTimeout);
  fluDatos = null; rodDatos = null; rodSel = null; rendDiaDatos = null; evolucionDatos = null; evolucionSel = null;
  const infoEvolucion = document.getElementById('evolucion-info');
  if (infoEvolucion) infoEvolucion.textContent = EVOLUCION_INICIO;
  ['rend-cuerpo', 'rend-dia-cuerpo', 'flu-cuerpo', 'rod-cuerpo', 'evolucion-cuerpo'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.hidden = true;
  });
  window.olvidarDetallado?.();
  RUTINA_TABS_PREPARADAS.clear();
  const abierta = document.querySelector('#rutina-tabs [aria-pressed="true"]');
  if (abierta) prepararTabRutina(abierta.dataset.tab);
}

function activarTabRutina(tab) {
  const barra = document.getElementById('rutina-tabs');
  if (!barra) return;                       // sin permisos: una sola vista
  // Una pestaña que el usuario no tiene (link viejo, salto del Tablero) cae
  // en la primera, que siempre está.
  if (!RUTINA_TABS[tab] || !barra.querySelector(`[data-tab="${tab}"]`)) tab = 'rutina';
  barra.querySelectorAll('[data-tab]').forEach(b =>
    b.setAttribute('aria-pressed', String(b.dataset.tab === tab)));
  // En el celular la barra es una sola línea que se desliza: la pestaña abierta queda a la vista.
  barra.scrollLeft = barra.querySelector(`[data-tab="${tab}"]`).offsetLeft - barra.offsetLeft - 16;
  Object.entries(RUTINA_TABS).forEach(([clave, ids]) => ids.forEach(id => {
    const el = document.getElementById(id);
    if (el) el.hidden = clave !== tab;
  }));
  prepararTabRutina(tab);
  if (tab === 'devolucion') window.cargarDevolucion?.();   // _devolucion.html (solo administradores)
  if (tab === 'unidades') window.cargarUnidades?.();       // _unidades.html (solo administradores)
}

document.getElementById('rutina-tabs')?.addEventListener('click', ev => {
  const btn = ev.target.closest('[data-tab]');
  if (btn) activarTabRutina(btn.dataset.tab);
});

function cerrarMenuMovil() {
  document.getElementById('sidebar').classList.remove('abierta');
  document.getElementById('sidebar-fondo').classList.remove('abierta');
}

// Abre la pestaña donde vive ahora una sección que era página (PAGINAS_MUDADAS).
// Rutina tiene su propio activador; para las barras que ya existían —#repro-tabs—
// se dispara un click en el botón, que es como ya lo hace `saltarDesdeTablero`
// con #alim-tabs: así se reusa su handler en vez de duplicar qué mostrar.
// El botón puede no existir (cada pestaña lleva su permiso): entonces no se
// hace nada y queda la pestaña por defecto de esa página.
function abrirTabMudada({ pagina, tab }) {
  if (pagina === 'rutina') { activarTabRutina(tab); return; }
  document.querySelector(`#${pagina}-tabs [data-tab="${tab}"]`)?.click();
}

// Informes: la pantalla vive en /informes/ y se muestra en un marco. Se carga la primera vez que se entra, y de nuevo si
// cambió el tambo (el marco no ve el selector de esta página, así que el tambo viaja en la dirección).
function cargarInformes() {
  const marco = document.getElementById('informes-marco');
  const destino = '/informes/?embebido=1&tambo=' + encodeURIComponent(tamboActual);
  if (marco.getAttribute('src') !== destino) marco.setAttribute('src', destino);
}

// «Comparar tambos»: se carga una sola vez, y al cambiar el tambo de arriba no se vuelve a pedir (tiene su propia lista).
function cargarComparaTambos() {
  const marco = document.getElementById('comparar-tambos-marco');
  if (!marco.getAttribute('src')) marco.setAttribute('src', '/comparar/?embebido=1');
}

function irAPagina(id) {
  // «ficha/1835» (el enlace del RP en los listados, ver static/js/enlace_ficha.js) es la Ficha Animal con esa vaca.
  const [pedida, numero] = String(id).split('/');
  id = pedida;
  // Traducir los ids de las secciones que se mudaron a una pestaña (ver
  // PAGINAS_MUDADAS): favoritos, links pegados en un chat y los saltos del
  // Tablero tienen que seguir llevando adonde corresponde.
  const mudada = PAGINAS_MUDADAS[id] || null;
  if (mudada) id = mudada.pagina;
  if (!PAGINAS.includes(id)) id = PAGINAS[0];
  // La pantalla en vivo es la de la sala del tambo: la rotativa («ordeno») o la convencional («sala_cms»).
  const deSala = paginaDeLaSala(id);
  if (PAGINAS.includes(deSala)) id = deSala;
  const vaca = id === 'ficha' ? numeroDeVaca(numero) : null;
  if (id === paginaActual) { if (mudada) abrirTabMudada(mudada); if (vaca) abrirFichaDe(vaca); return; }
  paginaActual = id;
  PAGINAS.forEach(p => { document.getElementById('page-' + p).hidden = p !== id; });
  document.querySelectorAll('.nav-item').forEach(el =>
    el.classList.toggle('activa', el.dataset.pagina === id));
  cerrarMenuMovil();
  const direccion = '#' + (vaca ? `${id}/${vaca}` : id);
  if (location.hash !== direccion) history.replaceState(null, '', direccion);
  const yaCargada = paginasCargadas.has(id);
  cargarDatosDePagina(id);
  // La devolución semanal y las unidades pueden haber quedado viejas: al volver a Rutina se preguntan de nuevo (solo la
  // que está a la vista).
  if (yaCargada && id === 'rutina') { window.cargarDevolucion?.(); window.cargarUnidades?.(); }
  // Alimentación deja a la vista la última pestaña: al volver se la toca de nuevo, y pide los datos solo si se tiraron
  // (por ejemplo, al guardar ⚙ Configuración).
  if (yaCargada && id === 'alimentacion') document.querySelector('#alim-tabs [aria-pressed="true"]')?.click();
  // Sólo si vino pedida (id viejo / salto del Tablero): volver a entrar a la
  // página deja la pestaña donde estaba, igual que ⚙ Configuración.
  if (mudada) abrirTabMudada(mudada);
  // El auto-refresco del ordeño solo tiene sentido con esa página a la vista.
  if (id === 'ordeno') reprogramarRefrescoOrdeno(); else clearInterval(ordenoTimer);
  if (id === 'sala_cms') reprogramarRefrescoSala(); else pararRefrescoSala();
  // El reintento de Salud solo tiene sentido con esa página a la vista.
  if (id !== 'salud') clearTimeout(saludReintento);
  if (id !== 'produccion') { clearTimeout(prodReintento); clearTimeout(prodFlujoReintento); }
  // Ídem los reintentos de Flujos y Rendimiento Sala mientras el caché se
  // calienta. Ahora son PESTAÑAS de 'rutina', así que el corte es al salir de
  // esa página — no al cambiar de pestaña, para que una consulta pesada que ya
  // arrancó no se pierda por mirar otra pestaña un segundo.
  if (id !== 'rutina') {
    clearTimeout(fluReintento);
    clearTimeout(rendReintento);
    clearTimeout(rendDiaReintento);
  }
  if (id !== 'sala_cms') clearTimeout(salaReintento);
  // Proyección es ahora una pestaña de 'repro': el corte va al salir de ESA
  // página (el handler de #repro-tabs ya corta al cambiar de pestaña).
  if (id !== 'repro') clearTimeout(proyReintento);
  if (id !== 'repro') clearTimeout(reproReintento);
  if (id !== 'tablero') clearTimeout(tabReintento);
  // Cámaras y actividad en vivo de "Problemas podales": solo mientras se ve la página.
  if (id === 'salud' && saludTabActual === 'podal') iniciarPodalVivo(); else detenerPodalVivo();
  if (id !== 'salud') condicionEnVivo(false);        // al entrar la prende cargarSalud()
  // Estado en vivo de Monitoreo IoT: solo mientras se ve esa página.
  if (id === 'iot') iniciarIotVivo(); else detenerIotVivo();
  if (vaca) abrirFichaDe(vaca);
}

