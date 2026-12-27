// «Comparar tambos» (templates/comparar.html): arma los filtros, pide la comparación y la dibuja. Las cuentas vienen hechas del
// servidor (comparar.py); acá solo se presentan. Lo que no toca la pantalla (formatos, diferencias, colores, filas) se prueba
// con Node: tests/js/comparar.test.js.
'use strict';

(function () {
  const COLORES = 8;                                   // --serie-0 a --serie-7 de la plantilla

  // Los tiempos (`como`): "mss" llega en segundos y se escribe min:s; "hmm" llega en horas y se escribe h:min.
  const CHICAS = { mss: 1, hmm: 60 };                  // por cuánto se multiplica para pasar a la parte chica del reloj
  const reloj = n => `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`;
  const redondeado = (valor, decimales, como) => como ? Math.round(valor * CHICAS[como]) : Number(valor.toFixed(decimales));

  function formato(valor, decimales, como) {
    if (valor === null || valor === undefined || !Number.isFinite(valor)) return '—';
    if (como) return reloj(redondeado(valor, decimales, como));
    return valor.toLocaleString('es-AR', { minimumFractionDigits: decimales, maximumFractionDigits: decimales });
  }

  // Cuánto más o menos que el de referencia, con signo. Entre porcentajes la diferencia va en puntos.
  function diferencia(valor, base, unidad, decimales, como) {
    if (valor === null || valor === undefined || base === null || base === undefined) return '';
    const resto = redondeado(valor - base, decimales, como);
    if (resto === 0) return 'igual';
    const signo = resto > 0 ? '+' : '−';
    const texto = signo + (como ? reloj(Math.abs(resto)) : formato(Math.abs(resto), decimales));
    if (unidad === '%') return `${texto} puntos`;
    const relativa = base ? Math.round(Math.abs((valor - base) / base) * 100) : 0;
    return relativa ? `${texto} (${signo}${relativa}%)` : texto;
  }

  // Los tambos con el mejor resultado, solo donde `mejor` lo permite. Si todos empatan no hay ninguno que destacar. Un cero
  // que puede ser de un equipo que no lo registra (`en_cero`) no compite.
  function mejores(indicador) {
    if (!indicador.mejor) return [];
    const con = indicador.series.filter(s => s.resumen !== null && !s.en_cero);
    if (con.length < 2) return [];
    const redondo = s => redondeado(s.resumen, indicador.decimales, indicador.como);
    const tope = (indicador.mejor === 'alto' ? Math.max : Math.min)(...con.map(redondo));
    const ganan = con.filter(s => redondo(s) === tope);
    return ganan.length === con.length ? [] : ganan.map(s => s.tambo);
  }

  // A cada tambo un color según su lugar en la lista completa: marcar o desmarcar otro no repinta a los que quedan.
  function colores(disponibles, elegidos) {
    const res = {}, usados = new Set();
    elegidos.forEach(id => {
      const n = disponibles.indexOf(id);
      if (n >= 0 && n < COLORES && !usados.has(n)) { res[id] = n; usados.add(n); }
    });
    elegidos.forEach(id => {
      if (id in res) return;
      let n = 0;
      while (usados.has(n) && n < COLORES - 1) n++;
      res[id] = n; usados.add(n);
    });
    return res;
  }

  // Para el eje: la semana abreviada y, si el período está incompleto, cuántos días tiene en un segundo renglón.
  function etiquetaCorta(periodo, agrupar) {
    const texto = agrupar === 'semana' ? periodo.etiqueta.replace('semana del ', 'sem. ') : periodo.etiqueta;
    return periodo.dias ? [texto, periodo.dias] : texto;
  }

  // Un renglón por período y uno con el período entero; las diferencias son contra el primer tambo que tiene datos.
  function filas(indicador) {
    const celdas = valores => indicador.series.map((s, i) => ({
      valor: valores[i],
      dif: i ? diferencia(valores[i], valores[0], indicador.unidad, indicador.decimales, indicador.como) : null,
    }));
    return {
      periodos: indicador.periodos.map((p, k) => ({ etiqueta: p.dias ? `${p.etiqueta} (${p.dias})` : p.etiqueta,
        celdas: celdas(indicador.series.map(s => s.valores[k])) })),
      total: celdas(indicador.series.map(s => s.resumen)),
    };
  }

  // Qué parte de lo pedido ya está leída. No llega a 100: mientras se siga esperando, falta algo.
  function avance(faltan, total) {
    return total ? Math.max(0, Math.min(99, Math.floor(100 * (total - faltan) / total))) : 0;
  }

  function cuantos(n, deA) {
    const uno = deA === 'controles' ? 'control' : 'día';
    return `${n} ${n === 1 ? uno : deA}`;
  }

  // El renglón de abajo del título: sobre qué días (o meses) está hecha la cuenta.
  function pie(indicador, comun) {
    const cada = { dia: 'por día', semana: 'por semana', mes: 'por mes' }[indicador.agrupar];
    let sobre;
    if (indicador.comunes !== null) {
      const n = indicador.comunes;
      const unidad = indicador.de_a === 'controles' ? (n === 1 ? 'mes' : 'meses') : (n === 1 ? 'día' : 'días');
      sobre = n ? `${n} ${unidad} que tienen todos` : `no hay ${unidad} que tengan todos`;
    } else if (indicador.series.length === 1) {
      sobre = `${cuantos(indicador.series[0].n, indicador.de_a)} con datos`;
    } else {
      sobre = comun ? 'sin datos para comparar' : 'cada tambo con sus propios días';
    }
    return `${sobre}, ${cada}`;
  }

  // El menú de qué comparar: los indicadores ya vienen del servidor ordenados por grupo.
  function grupos(lista) {
    const res = [];
    lista.forEach(i => {
      if (!res.length || res[res.length - 1].nombre !== i.grupo) res.push({ nombre: i.grupo, indicadores: [] });
      res[res.length - 1].indicadores.push(i);
    });
    return res;
  }

  // Para el buscador del menú: sin mayúsculas ni acentos.
  const llano = texto => texto.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  const coincide = (texto, busqueda) => llano(texto).includes(llano(busqueda).trim());

  const puro = { formato, diferencia, mejores, colores, etiquetaCorta, filas, avance, cuantos, pie, grupos, coincide };
  if (typeof module !== 'undefined' && module.exports) module.exports = puro;
  if (typeof document === 'undefined') return;

  // ------------------------------------------------------------------------------ la pantalla
  const $ = id => document.getElementById(id);
  const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  let opciones = null, guardadas = [];
  let turno = 0, espera = null;                        // un pedido nuevo deja sin efecto al anterior
  let dibujados = null;                                // qué indicadores tiene a la vista el pedido en curso
  let respuesta = null, pedida = null, color = {};     // lo que está a la vista
  let graficos = [];

  function el(etiqueta, atributos, ...hijos) {
    const nodo = document.createElement(etiqueta);
    for (const [nombre, valor] of Object.entries(atributos || {})) {
      if (valor === null || valor === undefined || valor === false) continue;
      if (nombre === 'class') nodo.className = valor;
      else if (nombre === 'text') nodo.textContent = valor;
      else nodo.setAttribute(nombre, valor === true ? '' : valor);
    }
    nodo.append(...hijos.filter(h => h !== null && h !== undefined && h !== false));
    return nodo;
  }
  const muestra = lugar => el('i', { class: 'muestra', style: `background:var(--serie-${lugar})`, 'aria-hidden': 'true' });

  async function pedir(url, cuerpo) {
    const r = await fetch(url, cuerpo === undefined ? {} :
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo) });
    if (r.status === 401) throw new Error('La sesión venció: volvé a entrar a LactIA.');
    let datos = null;
    try { datos = await r.json(); } catch (e) { /* no vino JSON */ }
    if (!r.ok) throw new Error((datos && datos.error) || `El servidor contestó con un error (${r.status}).`);
    if (!datos) throw new Error('Respuesta inválida del servidor.');
    return { estado: r.status, datos };
  }

  function avisar(texto, error) {
    $('estado').textContent = texto || '';
    $('estado').classList.toggle('error', !!error);
  }

  function mostrarAvisos(lista) {
    $('avisos').replaceChildren(...(lista || []).map(a => el('li', { text: a })));
    $('avisos').hidden = !(lista && lista.length);
  }

  // ---- los filtros -------------------------------------------------------------------------------------------------------
  const marcados = id => [...$(id).querySelectorAll('input:checked')].map(i => i.value);
  const marcar = (id, valores) => $(id).querySelectorAll('input').forEach(i => { i.checked = valores.includes(i.value); });

  function configDeFormulario() {
    const periodo = $('periodo').value === 'fechas'
      ? { tipo: 'fechas', desde: $('desde').value, hasta: $('hasta').value }
      : { tipo: 'ultimos', dias: Number($('periodo').value) };
    return { tambos: marcados('tambos'), indicadores: marcados('indicadores'), periodo,
      agrupar: $('agrupar').value, vista: $('vista').value, comun: $('comun').checked };
  }

  const sinVista = c => JSON.stringify({ ...c, vista: null });
  const diaLocal = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

  function mostrarFechas() {
    const fechas = $('periodo').value === 'fechas';
    $('campo-desde').hidden = $('campo-hasta').hidden = !fechas;
    if (fechas && !$('hasta').value) {
      const hasta = new Date(); hasta.setDate(hasta.getDate() - 1);
      const desde = new Date(hasta); desde.setDate(desde.getDate() - (opciones.dias_por_defecto - 1));
      $('hasta').value = diaLocal(hasta); $('desde').value = diaLocal(desde);
    }
  }

  function aplicarConfig(c) {
    marcar('tambos', c.tambos || []);
    marcar('indicadores', c.indicadores || []);
    const p = c.periodo || {};
    if (p.tipo === 'fechas') {
      $('periodo').value = 'fechas'; $('desde').value = p.desde; $('hasta').value = p.hasta;
    } else if (p.dias) {
      if (![...$('periodo').options].some(o => o.value === String(p.dias))) {
        $('periodo').insertBefore(new Option(`Últimos ${p.dias} días`, String(p.dias)), $('periodo').options[0]);
      }
      $('periodo').value = String(p.dias);
    }
    mostrarFechas();
    pintarElegidos();
    $('agrupar').value = c.agrupar || 'dia';
    $('vista').value = c.vista || 'lineas';
    $('comun').checked = c.comun !== false;
  }

  // ---- el menú de qué comparar -----------------------------------------------------------------------------------------
  const DE_ENTRADA = ['leche_total', 'leche_vaca', 'vacas_hora'];
  const aLaVista = grupo => [...grupo.querySelectorAll('.item:not([hidden]) input')];

  function armarMenu() {
    $('indicadores').replaceChildren(...grupos(opciones.indicadores).map(g => {
      const todos = el('button', { type: 'button' });
      const caja = el('div', { class: 'grupo', role: 'group', 'aria-label': g.nombre },
        el('h3', {}, el('span', { text: g.nombre }), todos),
        ...g.indicadores.map(i => el('label', { class: 'item', title: i.ayuda, 'data-nombre': i.nombre },
          el('input', { type: 'checkbox', value: i.clave, checked: DE_ENTRADA.includes(i.clave) }),
          el('span', { text: i.nombre }),
          el('small', { text: [i.unidad, i.solo && `solo ${i.solo}`].filter(Boolean).join(', ') }))));
      // Marca (o saca) lo que se está viendo del grupo: con el buscador puesto, solo lo encontrado.
      todos.addEventListener('click', () => {
        const cajas = aLaVista(caja), poner = !cajas.every(c => c.checked);
        cajas.forEach(c => { c.checked = poner; });
        cambiaronElegidos();
      });
      return caja;
    }));
    pintarElegidos();
  }

  // Lo elegido queda a la vista fuera del menú, y cada uno se saca desde ahí.
  function pintarElegidos() {
    const claves = marcados('indicadores');
    $('elegidos').replaceChildren(...claves.map(clave => {
      const nombre = opciones.indicadores.find(i => i.clave === clave).nombre;
      const sacar = el('button', { type: 'button', class: 'chip', 'aria-label': `Sacar ${nombre}` },
        el('span', { text: nombre }), el('span', { class: 'cruz', 'aria-hidden': 'true', text: '×' }));
      sacar.addEventListener('click', e => {
        e.stopPropagation();                            // el botón deja de existir: no cuenta como «afuera del menú»
        marcar('indicadores', marcados('indicadores').filter(c => c !== clave));
        $('menu-boton').focus();
        cambiaronElegidos();
      });
      return sacar;
    }));
    $('menu-boton').textContent = claves.length ? `Elegir qué comparar (${claves.length})` : 'Elegir qué comparar';
    $('indicadores').querySelectorAll('.grupo').forEach(g => {
      const cajas = aLaVista(g);
      g.querySelector('h3 button').textContent = cajas.length && cajas.every(c => c.checked) ? 'ninguno' : 'todos';
    });
  }

  function cambiaronElegidos() {
    pintarElegidos();
    filtrosCambiados();
  }

  function buscarEnElMenu() {
    const texto = $('buscar').value;
    let alguno = false;
    $('indicadores').querySelectorAll('.grupo').forEach(g => {
      g.querySelectorAll('.item').forEach(item => { item.hidden = !coincide(item.dataset.nombre, texto); });
      g.hidden = !aLaVista(g).length;
      alguno = alguno || !g.hidden;
    });
    $('sin-resultados').hidden = alguno;
    pintarElegidos();                                   // «todos» o «ninguno» depende de lo que se ve
  }

  // ---- pedir la comparación ----------------------------------------------------------------------------------------------
  function comparar() {
    clearTimeout(espera);
    turno++;
    const config = configDeFormulario();
    if (!config.tambos.length) return avisar('Elegí al menos un tambo.', true);
    if (config.tambos.length > COLORES) return avisar(`Elegí hasta ${COLORES} tambos.`, true);
    if (!config.indicadores.length) return avisar('Elegí al menos una cosa para comparar.', true);
    $('resultados').classList.add('leyendo');
    avisar('Calculando…');
    dibujados = null;
    consultar(config, turno);
  }

  async function consultar(config, este) {
    try {
      const { estado, datos } = await pedir('/api/comparar/datos', { config });
      if (este !== turno) return;
      mostrarAvisos(datos.avisos);
      if (estado === 202) {
        avisar(`Leyendo los datos de DelPro: va el ${avance(datos.faltan, datos.total)}%. La primera vez puede tardar unos `
          + 'minutos; lo leído queda guardado.');
        espera = setTimeout(() => consultar(config, este), 3000);
        return;
      }
      respuesta = datos;
      pedida = config;
      color = colores(opciones.tambos.map(t => t.id), config.tambos);
      // Mientras falta algo se vuelve a preguntar; lo que ya está a la vista se redibuja solo si apareció algo más.
      const listos = datos.indicadores.map(i => i.clave).join();
      if (listos !== dibujados) {
        const primera = dibujados === null;
        dibujados = listos;
        dibujar();
        if (primera && window.innerWidth <= 640) $('estado').scrollIntoView();   // en el celular los filtros ocupan la pantalla entera
      }
      const falta = datos.calculando;
      if (!falta) return avisar(datos.texto);
      const nombres = falta.indicadores.map(i => i.nombre);
      avisar(`${datos.texto}. Todavía leyendo: ${nombres.length > 3 ? `${nombres.length} cosas más` : nombres.join(', ')} `
        + `(va el ${avance(falta.faltan, falta.total)}%).`);
      espera = setTimeout(() => consultar(config, este), 3000);
    } catch (e) {
      if (este !== turno) return;
      $('resultados').classList.remove('leyendo');
      avisar(e.message, true);
    }
  }

  async function volverALeer() {
    const config = configDeFormulario();
    try {
      await pedir('/api/comparar/recalcular', { config });
    } catch (e) {
      return avisar(e.message, true);
    }
    comparar();
  }

  function filtrosCambiados() {
    if (!respuesta) return;
    avisar(sinVista(configDeFormulario()) === sinVista(pedida) ? respuesta.texto : 'Cambiaste los filtros: tocá «Comparar».');
  }

  // ---- dibujar -------------------------------------------------------------------------------------------------------------
  function dibujar() {
    graficos.forEach(g => g.destroy());
    graficos = [];
    const vista = $('vista').value, caja = $('resultados'), despues = [];
    const pendientes = (respuesta.calculando && respuesta.calculando.indicadores) || [];
    caja.classList.remove('leyendo');
    caja.classList.toggle('ancho', vista === 'tabla' || respuesta.indicadores.length + pendientes.length === 1);
    caja.replaceChildren(...respuesta.indicadores.map(ind => tarjeta(ind, vista, despues)),
      ...pendientes.map(p => el('article', { class: 'card ind' }, el('h2', { text: p.nombre }),
        el('p', { class: 'pie', text: 'Leyendo los datos…' }))));
    despues.forEach(f => f());                          // los gráficos necesitan el lienzo ya puesto en la pantalla
  }

  function tarjeta(ind, vista, despues) {
    const destacados = respuesta.comun ? mejores(ind) : [];
    const resumen = el('ul', { class: 'resumen' });
    ind.series.forEach((s, i) => {
      const dif = i ? diferencia(s.resumen, ind.series[0].resumen, ind.unidad, ind.decimales, ind.como) : '';
      resumen.append(el('li', {},
        muestra(color[s.tambo]),
        el('span', { class: 'nom', text: s.nombre }),
        el('b', {}, formato(s.resumen, ind.decimales, ind.como),
          destacados.includes(s.tambo) && el('span', { class: 'mejor', text: 'mejor' })),
        dif && el('span', { class: 'dif', text: dif === 'igual' ? `igual que ${ind.series[0].nombre}` : `${dif} contra ${ind.series[0].nombre}` }),
        !respuesta.comun && ind.series.length > 1 && el('span', { class: 'dif', text: cuantos(s.n, ind.de_a) })));
    });

    let cuerpo;
    if (!ind.periodos.length) {
      cuerpo = el('p', { class: 'vacio', text: 'No hay datos para mostrar en este período.' });
    } else if (vista === 'tabla') {
      cuerpo = tabla(ind);
    } else {
      const lienzo = el('canvas', { role: 'img', 'aria-label': `${ind.nombre} de ${ind.series.map(s => s.nombre).join(', ')}. Los números están en «Tabla con diferencias».` });
      cuerpo = el('div', { class: 'lienzo' }, lienzo);
      despues.push(() => graficar(lienzo, ind, vista));
    }

    return el('article', { class: 'card ind' },
      el('h2', {}, ind.nombre, el('span', { text: ind.unidad })),
      el('p', { class: 'pie', text: pie(ind, respuesta.comun) }),
      ind.series.length ? resumen : null,
      cuerpo,
      ind.sin_datos.length ? el('p', { class: 'nota', text: `Sin datos: ${ind.sin_datos.join(', ')}.` }) : null,
      ind.no_registran.length ? el('p', { class: 'nota', text: `No lo registra su sala: ${ind.no_registran.join(', ')}.` }) : null,
      ind.en_cero.length ? el('p', { class: 'nota',
        text: `Sin ningún caso en el período: ${ind.en_cero.join(', ')}. Puede que su equipo no lo registre.` }) : null,
      el('details', {}, el('summary', { text: 'Cómo se calcula' }), el('p', { text: ind.ayuda })));
  }

  function tabla(ind) {
    const datos = filas(ind), encabezado = el('tr', {}, el('th', { text: { dia: 'Día', semana: 'Semana', mes: 'Mes' }[ind.agrupar] }));
    ind.series.forEach((s, i) => {
      encabezado.append(el('th', {}, muestra(color[s.tambo]), s.nombre));
      if (i) encabezado.append(el('th', { text: `Dif. contra ${ind.series[0].nombre}` }));
    });
    const fila = (etiqueta, celdas) => el('tr', {}, el('td', { text: etiqueta }), ...celdas.flatMap((c, i) => {
      const valor = el('td', { text: formato(c.valor, ind.decimales, ind.como) });
      return i ? [valor, el('td', { class: 'dif', text: c.dif || '—' })] : [valor];
    }));
    return el('div', { class: 'tabla', tabindex: '0' }, el('table', {},
      el('thead', {}, encabezado),
      el('tbody', {}, ...datos.periodos.map(f => fila(f.etiqueta, f.celdas))),
      el('tfoot', {}, fila('Todo el período', datos.total))));
  }

  function graficar(lienzo, ind, vista) {
    const tinta = css('--lac-fg-muted'), raya = css('--lac-border');
    const colorDe = s => css(`--serie-${color[s.tambo]}`);
    const numero = v => ind.como ? formato(v, 0, ind.como) : v.toLocaleString('es-AR', { maximumFractionDigits: 2 });
    const eje = marcas => ({ grid: { color: raya }, border: { display: false }, ticks: { color: tinta, ...marcas } });
    const totales = vista === 'totales';
    const barras = totales || vista === 'barras' || ind.periodos.length === 1;     // un punto solo no hace una línea
    let datos, escalas;
    if (totales) {
      datos = { labels: ind.series.map(s => s.nombre), datasets: [{ data: ind.series.map(s => s.resumen),
        backgroundColor: ind.series.map(colorDe), borderRadius: 4, maxBarThickness: 26 }] };
      escalas = { x: { ...eje({ callback: numero, maxRotation: 0, autoSkipPadding: 16 }), beginAtZero: true },
        y: { ...eje(), grid: { display: false } } };
    } else {
      // Un total con días de menos se dibuja distinto (barra tenue, tramo punteado) para que no se lea como una caída.
      const flojo = ind.periodos.map(p => Boolean(ind.suma && p.dias));
      datos = { labels: ind.periodos.map(p => etiquetaCorta(p, ind.agrupar)), datasets: ind.series.map(s => ({
        label: s.nombre, data: s.valores, borderColor: colorDe(s),
        backgroundColor: barras ? flojo.map(f => f ? `${colorDe(s)}59` : colorDe(s)) : colorDe(s),
        ...(barras ? { borderWidth: 0, borderRadius: 4, maxBarThickness: 28, categoryPercentage: 0.8, barPercentage: 0.85 }
          : { borderWidth: 2, pointRadius: ind.periodos.length > 31 ? 0 : 3, pointHoverRadius: 5,
            segment: { borderDash: t => flojo[t.p0DataIndex] || flojo[t.p1DataIndex] ? [4, 4] : undefined } }),
      })) };
      escalas = { x: { ...eje({ maxRotation: 0, autoSkip: true, autoSkipPadding: 12 }), grid: { display: false } },
        y: { ...eje({ callback: numero }), beginAtZero: barras } };
    }
    graficos.push(new Chart(lienzo, {
      type: barras ? 'bar' : 'line',
      data: datos,
      options: {
        responsive: true, maintainAspectRatio: false, animation: false, indexAxis: totales ? 'y' : 'x', scales: escalas,
        interaction: { mode: 'index', intersect: false, axis: totales ? 'y' : 'x' },
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: c => `${totales ? ind.series[c.dataIndex].nombre : c.dataset.label}: `
            + `${formato(totales ? c.parsed.x : c.parsed.y, ind.decimales, ind.como)}${ind.unidad === '%' ? '' : ' '}${ind.unidad}`.trim() } },
        },
      },
    }));
  }

  // ---- comparaciones guardadas -----------------------------------------------------------------------------------------
  const elegida = () => guardadas.find(g => String(g.id) === $('guardadas').value);

  async function cargarGuardadas(marcada) {
    guardadas = (await pedir('/api/comparar/guardadas')).datos.guardadas;
    $('guardadas').replaceChildren(new Option(guardadas.length ? 'Elegí una' : 'Todavía no hay ninguna', ''),
      ...guardadas.map(g => new Option(g.nombre, String(g.id))));
    $('guardadas').value = marcada ? String(marcada) : '';
    $('sacar').hidden = !elegida();
  }

  function confirmar(texto, boton, hacer) {
    const caja = $('confirmar');
    const cerrar = () => { caja.hidden = true; caja.replaceChildren(); };
    const si = el('button', { class: 'btn pri', type: 'button', text: boton });
    const no = el('button', { class: 'btn', type: 'button', text: 'Cancelar' });
    si.addEventListener('click', () => { cerrar(); hacer(); });
    no.addEventListener('click', cerrar);
    caja.replaceChildren(el('span', { text: texto }), si, no);
    caja.hidden = false;
    si.focus();
  }

  async function guardar(nombre) {
    try {
      const { datos } = await pedir('/api/comparar/guardadas', { nombre, config: configDeFormulario() });
      await cargarGuardadas(datos.id);
      avisar(`Guardada «${datos.nombre}».`);
    } catch (e) { avisar(e.message, true); }
  }

  function pedirGuardar() {
    const nombre = $('nombre').value.replace(/\s+/g, ' ').trim();
    if (!nombre) return avisar('Ponele un nombre para guardarla.', true);
    const ya = guardadas.find(g => g.nombre.toLocaleLowerCase('es') === nombre.toLocaleLowerCase('es'));
    if (ya) return confirmar(`Ya hay una comparación «${ya.nombre}». ¿Reemplazarla?`, 'Reemplazar', () => guardar(nombre));
    guardar(nombre);
  }

  function pedirSacar() {
    const g = elegida();
    if (!g) return;
    confirmar(`¿Sacar «${g.nombre}» de la lista? No se borra: queda archivada.`, 'Sacar', async () => {
      try {
        await pedir('/api/comparar/guardadas/borrar', { id: g.id });
        $('nombre').value = '';
        await cargarGuardadas();
        avisar(`«${g.nombre}» ya no está en la lista.`);
      } catch (e) { avisar(e.message, true); }
    });
  }

  // ---- el arranque -------------------------------------------------------------------------------------------------------
  function ficha(valor, marcada, ...hijos) {
    $('tambos').append(el('label', { class: 'chip' }, el('input', { type: 'checkbox', value: valor, checked: marcada }), ...hijos));
  }

  async function iniciar() {
    try {
      opciones = (await pedir('/api/comparar/opciones')).datos;
      opciones.tambos.forEach((t, i) => ficha(t.id, t.marcado,
        muestra(i % COLORES), el('span', { text: t.nombre }), el('small', { text: t.sala })));
      armarMenu();
      $('desde').max = $('hasta').max = diaLocal(new Date());
      await cargarGuardadas();
    } catch (e) {
      avisar(e.message, true);
    }
  }

  $('comparar').addEventListener('click', comparar);
  $('recalcular').addEventListener('click', volverALeer);
  $('guardar').addEventListener('click', pedirGuardar);
  $('sacar').addEventListener('click', pedirSacar);
  $('periodo').addEventListener('change', mostrarFechas);
  $('vista').addEventListener('change', () => { if (respuesta) dibujar(); });
  $('guardadas').addEventListener('change', () => {
    const g = elegida();
    $('sacar').hidden = !g;
    if (!g) return;
    aplicarConfig(g.config);
    $('nombre').value = g.nombre;
    comparar();
  });
  ['tambos', 'indicadores', 'periodo', 'desde', 'hasta', 'agrupar', 'comun'].forEach(id => $(id).addEventListener('change', filtrosCambiados));

  // El menú desplegable: se cierra al tocar afuera o con Escape (con texto en el buscador, Escape primero lo borra).
  $('indicadores').addEventListener('change', pintarElegidos);
  $('buscar').addEventListener('input', buscarEnElMenu);
  document.addEventListener('click', e => { if (!$('menu').contains(e.target)) $('menu').open = false; });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || !$('menu').open || (e.target === $('buscar') && $('buscar').value)) return;
    $('menu').open = false;
    $('menu-boton').focus();
  });

  // El tema es el de la aplicación (el botón del encabezado de LactIA): cuando cambia, el evento `storage` lo avisa acá.
  window.addEventListener('storage', e => {
    if (e.key !== 'lactia-tema' && e.key !== null) return;
    let tema = 'dark';
    try { tema = window.localStorage.getItem('lactia-tema') === 'light' ? 'light' : 'dark'; } catch (err) { /* sin almacenamiento */ }
    document.documentElement.setAttribute('data-theme', tema);
    if (respuesta) dibujar();                           // Chart.js guarda los colores adentro de cada gráfico
  });

  iniciar();
}());
