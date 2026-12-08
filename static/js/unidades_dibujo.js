/* Las unidades de ordeño que están fallando, igual en las dos salas: las tarjetas (la unidad adelante y lo que midió en
   barras), la marca 🔧 en el puesto donde se ve y la cantidad. Lo comparten la web (templates/index.html), la tablet de la
   sala convencional y la de la rotativa. Va antes de sala_dibujo.js y de los guiones de cada página. Usa lo que pone cada
   página: `fmt` y `escHtml`. El estilo está en static/css/sala.css.

   `panel` es lo que contestan /api/sala/panel y /api/rotativa/unidades: {unidades: {lista, otras, problema, texto},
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
  return `🔧 Unidad ${u.unidad} a mirar: ${(u.motivos || []).map(escHtml).join(' · ')}`;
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

// Una unidad a mirar: ella adelante, con los puestos que atiende (en color donde se ve la falla) y su puntaje; abajo, lo que
// restó, en renglones como los de la rutina: la barra es lo que midió y la raya, lo esperado. `tope` es el largo de la barra
// de cada medida, el mismo en todas las tarjetas, así se pueden comparar.
function tarjetaUnidad(u, tope) {
  const puestos = (u.puestos || []).map(p =>
    `<span class="sc-uni-puesto${(u.marcar || []).includes(p) ? ' falla' : ''}">${p}</span>`).join('');
  const donde = !tienePuestosAparte(u) ? '<div></div>'
    : `<div class="sc-uni-donde"><span>${u.puestos.length > 1 ? 'puestos' : 'puesto'}</span>${puestos}</div>`;
  const largo = (v, medida) => `${Math.round(1000 * Math.max(0, v || 0) / tope[medida]) / 10}%`;
  const filas = (u.perdidas || []).map(x => `<div class="sc-uni-fila"><span class="sc-uni-que">${escHtml(x.nombre)}</span>` +
    `<span class="sc-uni-barra"><i style="width: ${largo(x.obs, x.medida)}"></i><em style="left: ${largo(x.esp, x.medida)}">` +
    `</em></span><b>${escHtml(x.obs_texto)}</b><span class="sc-uni-det">se esperaba ${escHtml(x.esp_texto)} · ` +
    `−${fmt(x.puntos)} puntos${x.lugar ? ' · ' + escHtml(x.lugar) : ''}</span></div>`).join('');
  // Sin el detalle (el servidor todavía no se reinició), lo escrito.
  const cuerpo = filas || `<div class="sc-item-det">${(u.motivos || []).map(escHtml).join('<br>')}</div>`;
  return `<div class="sc-uni"><div class="sc-uni-cab">` +
    `<div class="sc-uni-quien"><span class="sc-etq">Unidad</span><span class="sc-uni-num">${u.unidad}</span></div>` +
    `${donde}<div class="sc-uni-puntaje"><b>${fmt(u.puntaje)}</b><span>puntos</span></div></div>${cuerpo}</div>`;
}

// La lista de unidades a mirar. `nota`: lo propio de la sala, al final de la explicación.
function htmlUnidades(panel, nota) {
  const u = panel && panel.unidades;
  if (!u) {
    return sinNada(!panel || panel.unidades_calculando ? 'Calculando el puntaje de las unidades…'
      : 'No hay datos de las unidades.');
  }
  const config = panel.problema_config ? `<p class="sc-explica">${escHtml(panel.problema_config)}</p>` : '';
  if (u.problema) return config + sinNada(escHtml(u.problema));
  const enColor = u.lista.some(tienePuestosAparte) ? '; en color, el puesto donde se ve la falla' : '';
  const explica = `<p class="sc-explica">Con los ordeños del ${escHtml(u.texto)}. Las peores primero. La raya marca lo ` +
    `esperado${enColor}.${nota ? ' ' + nota : ''}</p>`;
  if (!u.lista.length) return config + explica + sinNada('Ninguna unidad para mirar. ✔');
  const tope = {};
  u.lista.forEach(x => (x.perdidas || []).forEach(p => {
    tope[p.medida] = Math.max(tope[p.medida] || 0, 1.08 * Math.max(p.obs || 0, p.esp || 0)) || 1;
  }));
  return config + explica + u.lista.map(x => tarjetaUnidad(x, tope)).join('') +
    (u.otras ? `<p class="sc-explica">y ${u.otras} más</p>` : '');
}

// La rotativa: la unidad es el puesto de la rueda, y lo que no se pudo leer lo dice el servidor en `avisos`.
function htmlUnidadesRotativa(panel) {
  const avisos = ((panel && panel.avisos) || []).map(a => `<p class="sc-explica sc-aviso">${escHtml(a)}</p>`).join('');
  if (avisos && !panel.unidades && !panel.unidades_calculando) return avisos;
  return avisos + htmlUnidades(panel, 'La unidad es el puesto de la rueda con ese número.');
}

// Las alarmas por umbral de la web: en cuántos de los ordeños de la unidad hubo un deslizamiento o un bloqueo, con la raya
// en el umbral y en rojo lo que lo pasa. `a` = {unidad, ordenos, medidas: [{nombre, pct, umbral}]}; `topes`, el largo de la
// barra de cada medida.
function tarjetaAlarmaUnidad(a, topes) {
  const largo = (v, i) => `${Math.round(1000 * Math.max(0, v) / topes[i]) / 10}%`;
  const filas = a.medidas.map((m, i) => `<div class="sc-uni-fila ${m.pct > m.umbral ? 'critica' : 'normal'}">` +
    `<span class="sc-uni-que">${m.nombre}</span><span class="sc-uni-barra"><i style="width: ${largo(m.pct, i)}"></i>` +
    `<em style="left: ${largo(m.umbral, i)}"></em></span><b>${fmt(Math.round(m.pct))} %</b>` +
    `<span class="sc-uni-det">umbral ${fmt(m.umbral)} %</span></div>`).join('');
  return `<div class="sc-uni"><div class="sc-uni-cab">` +
    `<div class="sc-uni-quien"><span class="sc-etq">Unidad</span><span class="sc-uni-num">${a.unidad}</span></div>` +
    `<div class="sc-uni-donde"><span>${fmt(a.ordenos)} ordeños</span></div></div>${filas}</div>`;
}
