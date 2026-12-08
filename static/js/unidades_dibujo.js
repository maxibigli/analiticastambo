/* Las unidades de ordeño con fallas, igual en las dos salas: las tarjetas (la unidad adelante y lo que midió en barras),
   la marca 🔧 en el puesto donde se ve y la cantidad. Las críticas (algo pasa en más ordeños que su límite) van primero y
   en rojo; con qué criterios, lo elige el tambo (⚙ Configuración › Ordeño en vivo). Lo comparten la web
   (templates/index.html), la tablet de la sala convencional y la de la rotativa. Va antes de sala_dibujo.js y de los
   guiones de cada página. Usa lo que pone cada página: `fmt` y `escHtml`. El estilo está en static/css/sala.css.

   `panel` es lo que contestan /api/sala/panel y /api/rotativa/unidades: {unidades: {lista, criterios, problema, texto},
   unidades_calculando, problema_config, avisos}, o null mientras no llegó. */

// Una caja que no tiene nada que listar: por qué.
const sinNada = texto => `<div class="sc-vacio">${texto}</div>`;

// {puesto: unidad} de los puestos a marcar: aquellos donde se ve la falla.
function puestosAMirar(panel) {
  const lista = (panel && panel.unidades && panel.unidades.lista) || [];
  return Object.fromEntries(lista.flatMap(u => (u.marcar || []).map(p => [p, u])));
}

function unidadDelPuesto(p, panel) {
  return puestosAMirar(panel)[p] || null;
}

function lineaUnidad(u) {
  return `🔧 Unidad ${u.unidad} ${u.critica ? 'con falla crítica' : 'a mirar'}: ${(u.motivos || []).map(escHtml).join(' · ')}`;
}

// Cuántas unidades hay para mirar; null mientras no se sabe (no es cero).
function cuantasUnidades(panel) {
  const u = panel && panel.unidades;
  return u && !u.problema ? u.lista.length + (u.otras || 0) : null;
}

// ¿La unidad atiende puestos que no son «ella misma»? En la rotativa la unidad es el puesto: no hay nada que aclarar.
function tienePuestosAparte(u) {
  const puestos = u.puestos || [];
  return puestos.length > 1 || (puestos.length === 1 && puestos[0] !== u.unidad);
}

// Una unidad con fallas: ella adelante, con los puestos que atiende (en color donde se ve la falla) y su puntaje; abajo, sus
// renglones como los de la rutina: la barra es lo que midió y la raya, lo esperado (en lo que pasa un límite de falla
// crítica, el límite). `tope` es el largo de la barra de cada medida, el mismo en todas las tarjetas, así se comparan.
function tarjetaUnidad(u, tope) {
  const puestos = (u.puestos || []).map(p =>
    `<span class="sc-uni-puesto${(u.marcar || []).includes(p) ? ' falla' : ''}">${p}</span>`).join('');
  // Los puestos van juntos: si no entran al lado de «Crítica», bajan todos.
  const donde = (u.critica ? '<b class="sc-uni-chip">Crítica</b>' : '') + (!tienePuestosAparte(u) ? ''
    : `<span class="sc-uni-puestos"><span class="sc-uni-etq">${u.puestos.length > 1 ? 'puestos' : 'puesto'}</span>${puestos}</span>`);
  const largo = (v, medida) => `${Math.round(1000 * Math.max(0, v || 0) / tope[medida]) / 10}%`;
  const filas = (u.perdidas || []).map(x => {
    const critico = x.limite != null;
    const detalle = [critico ? `límite ${escHtml(x.limite_texto)}` : '', `se esperaba ${escHtml(x.esp_texto)}`,
      x.puntos ? `−${fmt(x.puntos)} puntos` : '', x.lugar ? escHtml(x.lugar) : ''].filter(t => t).join(' · ');
    return `<div class="sc-uni-fila${critico ? ' critica' : ''}"><span class="sc-uni-que">${escHtml(x.nombre)}</span>` +
      `<span class="sc-uni-barra"><i style="width: ${largo(x.obs, x.medida)}"></i>` +
      `<em style="left: ${largo(critico ? x.limite : x.esp, x.medida)}"></em></span><b>${escHtml(x.obs_texto)}</b>` +
      `<span class="sc-uni-det">${detalle}</span></div>`;
  }).join('');
  // Sin el detalle (el servidor todavía no se reinició), lo escrito.
  const cuerpo = filas || `<div class="sc-item-det">${(u.motivos || []).map(escHtml).join('<br>')}</div>`;
  return `<div class="sc-uni${u.critica ? ' critica' : ''}"><div class="sc-uni-cab">` +
    `<div class="sc-uni-quien"><span class="sc-etq">Unidad</span><span class="sc-uni-num">${u.unidad}</span></div>` +
    (donde ? `<div class="sc-uni-donde">${donde}</div>` : '<div></div>') +
    `<div class="sc-uni-puntaje"><b>${u.puntaje != null ? fmt(u.puntaje) : '—'}</b><span>puntos</span></div></div>${cuerpo}</div>`;
}

// Todas las unidades con fallas, las críticas primero. `nota`: lo propio de la sala, al final de la explicación.
function htmlUnidades(panel, nota) {
  const u = panel && panel.unidades;
  if (!u) {
    return sinNada(!panel || panel.unidades_calculando ? 'Calculando el puntaje de las unidades…'
      : 'No hay datos de las unidades.');
  }
  const config = panel.problema_config ? `<p class="sc-explica">${escHtml(panel.problema_config)}</p>` : '';
  if (u.problema) return config + sinNada(escHtml(u.problema));
  const criticas = u.lista.filter(x => x.critica), resto = u.lista.filter(x => !x.critica);
  const raya = criticas.length ? 'La raya marca lo esperado (en lo crítico, el límite)' : 'La raya marca lo esperado';
  const enColor = u.lista.some(tienePuestosAparte) ? '; en color, el puesto donde se ve la falla' : '';
  const explica = `<p class="sc-explica">Con los ordeños del ${escHtml(u.texto)}. ` +
    `${u.criterios ? escHtml(u.criterios) + ' ' : ''}${raya}${enColor}.${nota ? ' ' + nota : ''}</p>`;
  if (!u.lista.length) return config + explica + sinNada('Ninguna unidad con fallas. ✔');
  const tope = {};
  u.lista.forEach(x => (x.perdidas || []).forEach(p => {
    tope[p.medida] = Math.max(tope[p.medida] || 0, 1.08 * Math.max(p.obs || 0, p.esp || 0, p.limite || 0)) || 1;
  }));
  const grupo = (nombre, cuales) => !cuales.length ? ''
    : `<h4 class="sc-grupo">${nombre} <b>${cuales.length}</b></h4>` + cuales.map(x => tarjetaUnidad(x, tope)).join('');
  // `otras`: solo la manda un servidor sin reiniciar, que cortaba la lista.
  return config + explica + grupo('Críticas', criticas) + grupo('A mirar', resto) +
    (u.otras ? `<p class="sc-explica">y ${u.otras} más</p>` : '');
}

// La rotativa: la unidad es el puesto de la rueda, y lo que no se pudo leer lo dice el servidor en `avisos`.
function htmlUnidadesRotativa(panel) {
  const avisos = ((panel && panel.avisos) || []).map(a => `<p class="sc-explica sc-aviso">${escHtml(a)}</p>`).join('');
  if (avisos && !panel.unidades && !panel.unidades_calculando) return avisos;
  return avisos + htmlUnidades(panel, 'La unidad es el puesto de la rueda con ese número.');
}
