// --- Tabla con orden y filtro por columna ------------------------------------
// Helper genérico: se le pasa el contenedor, la definición de columnas y las
// filas, y devuelve una tabla donde se puede ordenar clickeando el encabezado
// y filtrar escribiendo debajo de cada uno. El estado (orden y filtros) vive
// en el propio contenedor, así que puede haber varias en la misma página sin
// pisarse.
//
// columnas: [{clave, titulo, tipo: 'texto'|'num'|'bool', fmt?: v => string, buscar?: f => string}]
function tablaInteractiva(contId, columnas, filas, opciones) {
  const cont = document.getElementById(contId);
  if (!cont) return;
  const op = opciones || {};
  const st = cont._tabla = cont._tabla || { orden: op.orden || null, asc: op.asc !== false, filtros: {} };

  function valor(f, c) {
    if (c.buscar) return c.buscar(f);        // lo que se ve no es lo guardado (una fecha con su día): se filtra por lo que se ve
    const v = f[c.clave];
    if (c.tipo === 'bool') return v ? 'sí' : 'no';
    return v == null ? '' : v;
  }
  function texto(f, c) {
    const v = f[c.clave];
    // Con `fmtNulos` la columna se encarga también del valor vacío: lo usan
    // las que renderizan algo igual, como una celda editable. Sin el flag, un
    // vacío es un guion y el formateador nunca ve un null.
    if (v == null && !c.fmtNulos) return '—';
    if (c.fmt) return c.fmt(v, f);
    if (c.clave === 'rp') return enlaceRP(v) ?? String(v);   // el número de la vaca abre su ficha (static/js/enlace_ficha.js)
    if (c.tipo === 'bool') return v ? '✓' : '';
    if (c.tipo === 'num') return fmt(v);
    return escHtml(String(v));
  }

  let vistas = filas.filter(f => columnas.every(c => {
    const q = (st.filtros[c.clave] || '').trim().toLowerCase();
    if (!q) return true;
    return String(valor(f, c)).toLowerCase().includes(q);
  }));
  if (st.orden) {
    const c = columnas.find(x => x.clave === st.orden);
    vistas = vistas.slice().sort((a, b) => {
      const va = a[c.clave], vb = b[c.clave];
      if (va == null && vb == null) return 0;
      if (va == null) return 1;          // los vacíos siempre al final
      if (vb == null) return -1;
      const r = (c.tipo === 'num') ? va - vb : String(va).localeCompare(String(vb), 'es');
      return st.asc ? r : -r;
    });
  }

  const flecha = c => st.orden !== c.clave ? '' : (st.asc ? ' ▲' : ' ▼');
  cont.innerHTML = `<table class="lac-table tabla-interactiva">
    <thead>
      <tr>${columnas.map(c =>
        `<th class="${c.tipo === 'num' ? 'num' : ''}" data-orden="${c.clave}"
             style="cursor:pointer;user-select:none" title="Clic para ordenar"
        >${c.titulo}${flecha(c)}</th>`).join('')}</tr>
      <tr>${columnas.map(c =>
        `<th style="padding:3px 6px"><input data-filtro="${c.clave}" value="${escHtml(st.filtros[c.clave] || '')}"
             placeholder="filtrar" style="width:100%;min-width:60px;padding:3px 5px;font-size:11px"></th>`
        ).join('')}</tr>
    </thead>
    <tbody>${vistas.map(f => `<tr${op.claseFila ? ' class="' + (op.claseFila(f) || '') + '"' : ''}>` +
      columnas.map(c => `<td class="${c.tipo === 'num' ? 'num' : ''}">${texto(f, c)}</td>`).join('') +
      '</tr>').join('')}</tbody>
  </table>
  <div class="aviso" style="margin-top:6px">${fmt(vistas.length)} de ${fmt(filas.length)} filas.</div>`;

  cont.querySelectorAll('th[data-orden]').forEach(th => th.addEventListener('click', () => {
    const k = th.dataset.orden;
    if (st.orden === k) st.asc = !st.asc; else { st.orden = k; st.asc = true; }
    tablaInteractiva(contId, columnas, filas, op);
  }));
  cont.querySelectorAll('input[data-filtro]').forEach(inp => {
    inp.addEventListener('input', () => {
      st.filtros[inp.dataset.filtro] = inp.value;
      tablaInteractiva(contId, columnas, filas, op);
      // Se vuelve a renderizar todo, así que hay que devolver el foco.
      const nuevo = cont.querySelector(`input[data-filtro="${inp.dataset.filtro}"]`);
      if (nuevo) { nuevo.focus(); nuevo.setSelectionRange(nuevo.value.length, nuevo.value.length); }
    });
  });
}

