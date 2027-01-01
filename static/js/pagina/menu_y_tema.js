// --- Menú lateral en árbol (06/11/2026) -------------------------------------------------------
// El menú se REARMA acá, a partir de los botones que ya trae la plantilla (que ya vienen filtrados
// por permiso con `paginas_visibles`): se agrupan por sección y, a las páginas que tienen barra de
// pestañas, se les cuelga un submenú LEÍDO de esa barra. Así el árbol nunca se desfasa de las
// pestañas reales, y una pestaña que el usuario no tiene permiso de ver tampoco aparece en el árbol.
(function armarMenuArbol() {
  const GRUPOS = [
    ['', ['dashboard', 'tablero', 'consultas', 'informes', 'comparar']],
    ['Ordeño', ['ordeno', 'sala_cms', 'rutina', 'chequeo']],
    ['Leche', ['produccion', 'entregas', 'rentabilidad']],
    ['Rodeo', ['salud', 'repro', 'alimentacion', 'ficha']],
    ['Instalación', ['iot', 'sensehub']],
    ['Gestión', ['tareas', 'checklist', 'configuracion']],
  ];
  // Página -> id de su barra de pestañas (el submenú se lee de ahí).
  const BARRAS = { rutina: 'rutina-tabs', chequeo: 'chq-tabs', produccion: 'prod-tabs', repro: 'repro-tabs',
                   alimentacion: 'alim-tabs', rentabilidad: 'rent-tabs', salud: 'salud-tabs', configuracion: 'config-tabs' };
  // Páginas sin pestañas pero con varias tarjetas: el submenú salta a cada una.
  const ANCLAS = { entregas: [['Despachos de leche', 'despachos-card'], ['Cargas de leche', 'cicla-card'], ['Calidad según el comprador', 'laser-card'], ['El tambo contra el comprador', 'comparar-card'],
                              ['De la sala al camión', 'balance-card']] };
  const sidebar = document.getElementById('sidebar');
  const items = {}, subs = {}, grupoDe = {}, cuerpos = {}, titulos = {};
  sidebar.querySelectorAll('.nav-item').forEach(el => { items[el.dataset.pagina] = el; });
  let guardado = {};
  try { guardado = JSON.parse(localStorage.getItem('lactia_menu_grupos') || '{}'); } catch (e) { /* modo privado */ }
  const guardarGrupos = () => {
    try { localStorage.setItem('lactia_menu_grupos', JSON.stringify(guardado)); } catch (e) { /* idem */ }
  };
  // Quita lo que no sea letra o número al principio del rótulo (los botones viejos llevaban un emoji adelante; hoy llevan
  // un SVG sin texto, pero así el nombre sale limpio aunque alguien vuelva a poner uno).
  const limpiar = t => t.trim().replace(/^[^\p{L}\p{N}]+/u, '').trim();
  // Flecha de plegar/desplegar: un <use> del juego de íconos de _menu_iconos.html (toma el color del texto).
  const chevron = () => {
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('class', 'nav-chev');
    svg.setAttribute('aria-hidden', 'true');
    const uso = document.createElementNS(NS, 'use');
    uso.setAttribute('href', '#i-chev');
    svg.appendChild(uso);
    return svg;
  };

  function crearSub(p) {
    const botones = [];
    const barra = BARRAS[p] && document.getElementById(BARRAS[p]);
    if (barra) {
      barra.querySelectorAll('[data-tab]').forEach(b => {
        // Tampoco lo que el CSS esconde a quien no ve todos los tambos (secciones de la instalación).
        if (b.hidden || b.matches?.('body.sin-instalacion [data-instalacion], body.sin-superadmin [data-superadmin]')) return;
        let rotulo = limpiar(b.textContent);
        if (rotulo === limpiar(items[p].textContent)) rotulo = 'General';
        botones.push({ rotulo, tab: b.dataset.tab });
      });
    } else if (ANCLAS[p]) {
      ANCLAS[p].forEach(([rotulo, ancla]) => { if (document.getElementById(ancla)) botones.push({ rotulo, ancla }); });
    }
    if (botones.length < 2) return null;
    const div = document.createElement('div');
    div.className = 'nav-sub';
    botones.forEach(b => {
      const el = document.createElement('button');
      el.className = 'nav-subitem';
      el.type = 'button';
      el.dataset.pagina = p;
      if (b.tab) el.dataset.tab = b.tab; else el.dataset.ancla = b.ancla;
      el.textContent = b.rotulo;
      div.appendChild(el);
    });
    return div;
  }

  const frag = document.createDocumentFragment();
  const usados = new Set();
  GRUPOS.forEach(([nombre, paginas]) => {
    const presentes = paginas.filter(p => items[p]);
    if (!presentes.length) return;
    const cuerpo = document.createElement('div');
    cuerpo.className = 'nav-grupo-cuerpo' + (nombre ? ' con-titulo' : '');
    if (nombre) {
      const tit = document.createElement('button');
      tit.type = 'button';
      tit.className = 'nav-grupo-tit';
      const rotulo = document.createElement('span');
      rotulo.textContent = nombre;
      tit.append(rotulo, chevron());
      tit.setAttribute('aria-expanded', 'true');
      tit.addEventListener('click', () => {
        guardado[nombre] = !guardado[nombre];   // true = plegado
        guardarGrupos();
        aplicarGrupos();
      });
      titulos[nombre] = tit; cuerpos[nombre] = cuerpo;
      frag.appendChild(tit);
    }
    frag.appendChild(cuerpo);
    presentes.forEach(p => {
      usados.add(p); grupoDe[p] = nombre;
      cuerpo.appendChild(items[p]);
      const sub = crearSub(p);
      if (sub) {
        subs[p] = sub;
        items[p].classList.add('con-sub');
        items[p].appendChild(chevron());
        items[p].setAttribute('aria-expanded', 'false');
        cuerpo.appendChild(sub);
      }
    });
  });
  // Una página que algún día no esté en el mapa no desaparece: queda al final.
  Object.keys(items).filter(p => !usados.has(p)).forEach(p => frag.appendChild(items[p]));
  sidebar.appendChild(frag);
  const version = document.getElementById('nav-version');   // la versión, siempre última
  if (version) {
    sidebar.appendChild(version);
    version.addEventListener('click', () => document.getElementById('version-dialogo').showModal());
  }

  let actual = null;
  function aplicarGrupos() {
    Object.keys(cuerpos).forEach(g => {
      // El grupo de la página que se está mirando nunca queda plegado: se perdería de vista dónde se está.
      const plegado = !!guardado[g] && grupoDe[actual] !== g;
      cuerpos[g].hidden = plegado;
      titulos[g].classList.toggle('cerrado', plegado);
      titulos[g].classList.toggle('con-activa', grupoDe[actual] === g);   // el rótulo de la sección donde se está, en acento
      titulos[g].setAttribute('aria-expanded', String(!plegado));
    });
  }
  function sincronizar() {
    const act = (sidebar.querySelector('.nav-item.activa') || {}).dataset?.pagina || null;
    if (act !== actual) {
      actual = act;
      Object.keys(subs).forEach(p => {   // acordeón: un solo submenú abierto, el de la página activa
        subs[p].classList.toggle('abierto', p === act);
        items[p].classList.toggle('abierto', p === act);
        items[p].setAttribute('aria-expanded', String(p === act));
      });
    }
    Object.keys(items).forEach(p => {   // «dónde estoy» también para el lector de pantalla
      if (p === act) items[p].setAttribute('aria-current', 'page'); else items[p].removeAttribute('aria-current');
    });
    document.querySelectorAll('#barra-abajo [data-ir]').forEach(b => {
      const aca = b.dataset.ir === act || (b.dataset.ir === 'ordeno' && act === 'sala_cms');
      if (aca) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
    aplicarGrupos();
    Object.keys(subs).forEach(p => {
      const barra = BARRAS[p] && document.getElementById(BARRAS[p]);
      subs[p].querySelectorAll('[data-tab]').forEach(b => {
        const orig = barra && barra.querySelector('[data-tab="' + b.dataset.tab + '"]');
        const activa = p === act && !!orig && orig.getAttribute('aria-pressed') === 'true';
        b.classList.toggle('activa', activa);
        if (activa) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current');
      });
    });
    // Si la página o la pestaña cambiaron, el menú se corre para que «dónde estoy» quede a la vista: en una pantalla baja
    // (tablet de costado) el árbol es más alto que la ventana y la página activa podía quedar abajo, fuera de la vista.
    const marca = (act || '') + '|' + ((sidebar.querySelector('.nav-subitem.activa') || {}).dataset?.tab || '');
    if (marca !== ultimaMarca) { ultimaMarca = marca; verLaActiva(); }
  }
  let ultimaMarca = '';
  function verLaActiva() {
    const destino = sidebar.querySelector('.nav-subitem.activa') || (actual && items[actual]);
    if (!destino) return;
    const caja = sidebar.getBoundingClientRect(), fila = destino.getBoundingClientRect(), aire = 24;
    if (fila.top < caja.top + aire) sidebar.scrollTop -= caja.top + aire - fila.top;
    else if (fila.bottom > caja.bottom - aire) sidebar.scrollTop += fila.bottom - (caja.bottom - aire);
  }

  // Tocar una página que ya está abierta pliega/despliega su submenú en vez de volver a navegar.
  sidebar.addEventListener('click', ev => {
    const it = ev.target.closest('.nav-item.con-sub');
    if (!it || !it.classList.contains('activa')) return;
    const sub = subs[it.dataset.pagina];
    sub.classList.toggle('abierto');
    it.classList.toggle('abierto', sub.classList.contains('abierto'));
    it.setAttribute('aria-expanded', String(sub.classList.contains('abierto')));
    ev.stopPropagation();
  }, true);
  // Tocar un submenú: ir a la página y a esa pestaña (o tarjeta).
  sidebar.addEventListener('click', ev => {
    const sb = ev.target.closest('.nav-subitem');
    if (!sb) return;
    const p = sb.dataset.pagina;
    irAPagina(p);
    if (sb.dataset.tab) {
      const orig = document.querySelector('#' + BARRAS[p] + ' [data-tab="' + sb.dataset.tab + '"]');
      if (orig) orig.click();
    } else if (sb.dataset.ancla) {
      requestAnimationFrame(() => {
        const el = document.getElementById(sb.dataset.ancla);
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    }
    cerrarMenuMovil();   // si ya estaba en esa página, irAPagina sale antes de cerrarlo
  });

  // Se mantiene al día solo: cuando cambia de página (irAPagina) o de pestaña (aria-pressed de la barra).
  const _irAPagina = irAPagina;
  irAPagina = function () { const r = _irAPagina.apply(this, arguments); sincronizar(); return r; };
  const obs = new MutationObserver(sincronizar);
  Object.values(BARRAS).forEach(id => {
    const barra = document.getElementById(id);
    if (barra) obs.observe(barra, { subtree: true, attributes: true, attributeFilter: ['aria-pressed'] });
  });
  sincronizar();
})();
// Tocar el número de una vaca en un listado (enlaceRP) abre primero la ficha reducida, la misma ventana de la sala en
// vivo, sin salir del listado; desde ahí, «Ver la ficha completa». Con Ctrl, Shift o el botón del medio el enlace abre la
// ficha completa aparte, como cualquier enlace.
let listadoEn = null;      // dónde estaba el listado, para que «Atrás» desde la ficha completa vuelva ahí
function abrirFichaCorta(rp) {          // también la llama Informes desde su marco
  abrirHistorialRp(rp);
  document.getElementById('hv-cerrar').focus();      // para que Escape la cierre aunque se haya tocado dentro del marco
}
document.addEventListener('click', e => {
  const a = e.target.closest && e.target.closest('a[data-ficha]');
  if (!a) return;
  if (a.id === 'hv-completa') {
    // Si ya se está en la ficha de esa misma vaca, la dirección no cambia y el enlace solo no haría nada.
    if (location.hash === '#ficha/' + a.dataset.ficha) { e.preventDefault(); abrirFichaDe(Number(a.dataset.ficha)); }
    else listadoEn = { pagina: paginaActual, y: window.scrollY };
    return;
  }
  if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
  e.preventDefault();
  abrirFichaCorta(Number(a.dataset.ficha));
});
window.addEventListener('hashchange', () => {
  irAPagina(location.hash.slice(1));
  if (listadoEn && listadoEn.pagina === paginaActual) { window.scrollTo(0, listadoEn.y); listadoEn = null; }
});
function alternarMenuMovil() {
  document.getElementById('sidebar').classList.toggle('abierta');
  document.getElementById('sidebar-fondo').classList.toggle('abierta');
}
document.getElementById('btn-hamburguesa').addEventListener('click', alternarMenuMovil);
document.getElementById('barra-abajo').addEventListener('click', ev => {
  const b = ev.target.closest('button');
  if (!b) return;
  if (b.dataset.ir) { irAPagina(b.dataset.ir); window.scrollTo(0, 0); } else alternarMenuMovil();
});
document.getElementById('sidebar-fondo').addEventListener('click', cerrarMenuMovil);

// Primero se resuelve el tambo, luego se muestra la página inicial (la de la
// URL si hay hash, si no el Dashboard) y se cargan solo SUS datos.
cargarTambos().then(() => irAPagina(location.hash.slice(1) || PAGINAS[0]));

// --- Selector de tema claro/oscuro ----------------------------------------
// El tema YA se aplicó en el <head> (para no parpadear); acá solo va el
// botón que lo cambia y lo guarda. Los tokens de lactia-tokens.css ya
// definen las dos paletas completas, así que no hace falta tocar colores.
(function () {
  const btn = document.getElementById('btn-tema');
  if (!btn) return;
  const raiz = document.documentElement;

  function pintar() {
    const oscuro = raiz.getAttribute('data-theme') !== 'light';
    // El ícono muestra a qué se va a cambiar, no en qué está: es lo que
    // espera la gente de un botón (una acción, no un estado).
    btn.textContent = oscuro ? '☀️' : '🌙';
    btn.title = oscuro ? 'Cambiar a tema claro' : 'Cambiar a tema oscuro';
  }

  btn.addEventListener('click', () => {
    const nuevo = raiz.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    raiz.setAttribute('data-theme', nuevo);
    try { localStorage.setItem('lactia-tema', nuevo); } catch (e) {}
    pintar();
    // La rueda del ordeño y su leyenda tienen colores propios para cada tema.
    pintarLeyendaRotativa();
    if (ordenoData && esGrafica()) renderRotativa();
    // Chart.js dibuja sobre canvas: los colores ya renderizados NO se
    // actualizan solos al cambiar el CSS.
    if (window.Chart && Chart.instances) repintarGraficos();
  });

  pintar();
})();

