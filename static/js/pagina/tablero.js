// --- Configuración del Tablero de Diagnóstico --------------------------------
let tabCfg = null;

async function cargarConfigTablero() {
  const est = document.getElementById('config-tablero-estado');
  try {
    tabCfg = await pedirJSON('/api/tablero/config?tambo=' + encodeURIComponent(tamboActual));
    pintarConfigTablero();
    est.textContent = '';
  } catch (e) { est.textContent = 'Error: ' + e.message; }
}

function pintarConfigTablero() {
  const cat = tabCfg.catalogo || [], cfg = tabCfg.config || {};
  const filas = cat.map(i => {
    const c = cfg[i.clave] || {};
    // Se dice EN CADA FILA para qué lado va la escala. Es el error que la
    // validación rechaza, así que conviene evitarlo antes de que ocurra.
    const dir = i.direccion === 'bajo_mejor'
      ? '<span class="chip">más bajo es mejor</span>'
      : '<span class="chip">más alto es mejor</span>';
    return `<tr data-clave="${escHtml(i.clave)}">
      <td><input type="checkbox" class="tb-cfg-activo" ${c.activo === false ? '' : 'checked'}
            title="Mostrar esta tarjeta en el tablero"></td>
      <td><b>${escHtml(i.nombre)}</b><br>
          <span class="aviso">${dir} ${escHtml(i.unidad)} · ${escHtml(i.destino)}</span><br>
          <span class="aviso" style="opacity:.8">${escHtml(i.ayuda)}</span></td>
      <td><input type="number" step="any" class="tb-cfg-verde" value="${c.verde ?? i.verde ?? ''}"
            ${i.verde == null ? 'placeholder="sin límite" title="Vacío: la tarjeta se ve sin color. Cargá los dos límites o ninguno."' : ''}
            style="width:92px;padding:5px 7px" ${i.color_propio ? 'disabled title="El color sale de los vúmetros"' : ''}></td>
      <td><input type="number" step="any" class="tb-cfg-rojo" value="${c.rojo ?? i.rojo ?? ''}"
            ${i.rojo == null ? 'placeholder="sin límite" title="Vacío: la tarjeta se ve sin color. Cargá los dos límites o ninguno."' : ''}
            style="width:92px;padding:5px 7px" ${i.color_propio ? 'disabled title="El color sale de los vúmetros"' : ''}></td>
      <td class="aviso" style="white-space:nowrap">${i.color_propio ? 'color de los vúmetros'
        : (i.verde == null ? 'sin límites' : `${i.verde} / ${i.rojo}`)}
          ${c.modificado ? '<br><span class="chip rojo">cambiado</span>' : ''}</td>
      <td><div class="tb-escala" style="width:110px"></div></td>
      <td style="text-align:center">
        <input type="checkbox" class="tb-cfg-resumen" ${c.incluir_resumen ? 'checked' : ''}
            title="Incluir en el resumen periódico por WhatsApp/Telegram/Email (8:00 y 20:00)"></td>
    </tr>`;
  }).join('');
  document.getElementById('config-tablero-tabla').innerHTML =
    `<thead><tr><th title="Mostrar en el tablero">Ver</th><th>Indicador</th>
       <th style="color:var(--good)">Verde</th><th style="color:var(--critical)">Rojo</th>
       <th>Por defecto</th><th>Escala</th>
       <th title="Incluir en el resumen periódico por WhatsApp/Telegram/Email">📲 Resumen</th>
       </tr></thead><tbody>${filas}</tbody>`;
}

async function guardarConfigTablero() {
  const est = document.getElementById('config-tablero-estado');
  const umbrales = {};
  // Un campo vacío se manda como null (no como 0): solo las tarjetas que vienen sin límites lo aceptan, y en
  // las demás el servidor lo rechaza con un texto claro en vez de guardar un 0 que nadie escribió.
  const limite = campo => campo.value.trim() === '' ? null : Number(campo.value);
  document.querySelectorAll('#config-tablero-tabla tbody tr').forEach(tr => {
    umbrales[tr.dataset.clave] = {
      verde: limite(tr.querySelector('.tb-cfg-verde')),
      rojo: limite(tr.querySelector('.tb-cfg-rojo')),
      activo: tr.querySelector('.tb-cfg-activo').checked,
      incluir_resumen: tr.querySelector('.tb-cfg-resumen').checked,
    };
  });
  est.textContent = 'Guardando…';
  try {
    tabCfg = await pedirJSON('/api/tablero/config?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({umbrales}),
    });
    pintarConfigTablero();
    est.innerHTML = '<b style="color:var(--good)">Guardado.</b> El tablero usa los nuevos límites.';
    tabDatos = null;   // que el tablero se repinte con la escala nueva
  } catch (e) {
    // El backend rechaza los semáforos invertidos con un texto que se puede
    // mostrar tal cual: dice qué indicador y por qué.
    est.innerHTML = `<b style="color:var(--critical)">No se guardó.</b> ${escHtml(e.message)}`;
  }
}

document.getElementById('config-tablero-guardar').addEventListener('click', guardarConfigTablero);
document.getElementById('config-tablero-probar-resumen').addEventListener('click', async () => {
  const est = document.getElementById('config-tablero-resumen-estado');
  est.textContent = 'Enviando…';
  try {
    // Manda con lo tildado AHORA en la tabla, aunque todavía no se haya
    // guardado — si no, "probar" antes de "guardar" mandaría el resumen
    // viejo y confundiría más que ayudar.
    await guardarConfigTablero();
    await pedirJSON('/api/tablero/config/probar_resumen?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: {'Content-Type': 'application/json'},
    });
    est.innerHTML = '<b style="color:var(--good)">✔ Resumen enviado.</b>';
  } catch (e) {
    est.innerHTML = `<b style="color:var(--critical)">✗ ${escHtml(e.message)}</b>`;
  }
});

async function cargarConfigChecklistResumen() {
  try {
    const d = await pedirJSON('/api/checklist/config/resumen');
    document.getElementById('cfg-cl-resumen').checked = !!d.activo;
  } catch (e) {
    document.getElementById('cfg-cl-resumen-estado').textContent = 'Error: ' + e.message;
  }
}

document.getElementById('cfg-cl-resumen').addEventListener('change', async ev => {
  const chk = ev.target;
  const est = document.getElementById('cfg-cl-resumen-estado');
  chk.disabled = true;
  try {
    await pedirJSON('/api/checklist/config/resumen', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ activo: chk.checked }),
    });
    est.textContent = '';
  } catch (e) {
    chk.checked = !chk.checked;
    est.innerHTML = `<b style="color:var(--critical)">✗ ${escHtml(e.message)}</b>`;
  } finally {
    chk.disabled = false;
  }
});

document.getElementById('cfg-cl-probar-resumen').addEventListener('click', async () => {
  const est = document.getElementById('cfg-cl-resumen-estado');
  est.textContent = 'Enviando…';
  try {
    await pedirJSON('/api/checklist/config/probar_resumen?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: {'Content-Type': 'application/json'},
    });
    est.innerHTML = '<b style="color:var(--good)">✔ Novedades enviadas.</b>';
  } catch (e) {
    est.innerHTML = `<b style="color:var(--critical)">✗ ${escHtml(e.message)}</b>`;
  }
});
document.getElementById('config-tablero-reset').addEventListener('click', async () => {
  const est = document.getElementById('config-tablero-estado');
  try {
    tabCfg = await pedirJSON('/api/tablero/config?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({restablecer: true}),
    });
    pintarConfigTablero();
    est.innerHTML = '<b>Listo.</b> Todos los indicadores volvieron a sus valores por defecto.';
    tabDatos = null;
  } catch (e) { est.textContent = 'Error: ' + e.message; }
});

// --- Tablero de Diagnóstico --------------------------------------------------
let tabDatos = null, tabReintento = null;

function pintarTablero() {
  const d = tabDatos, r = d.resumen || {};
  // El aviso de base caída va PRIMERO y en rojo: explica de una vez por qué
  // todo el tablero muestra datos viejos, en vez de que haya que deducirlo
  // tarjeta por tarjeta.
  document.getElementById('tab-info').innerHTML =
    (d.base_caida
      ? `<div style="padding:6px 0"><span class="chip rojo">Sin conexión</span>
         <b style="color:var(--critical)">${escHtml(d.base_caida)}</b></div>` : '') +
    `${r.con_dato} de ${r.total} indicadores con dato` +
    (r.viejos ? `, <b>${r.viejos} de la última lectura</b>` : '') + '.' +
    (r.calculando ? ` <b>${r.calculando} calculándose</b>: aparecen solos.` : '') +
    ` Al tocar uno se abre su detalle desde el ${escHtml(opDia(d.historico.desde).replace('-', '/'))}.`;

  document.getElementById('tab-resumen').innerHTML = [
    ['fuera de rango', r.en_rojo, 'var(--critical)'],
    ['en atención', r.en_naranja, 'var(--warning)'],
    ['en rango', r.en_verde, 'var(--good)'],
    ['sin dato', r.total - r.con_dato, 'var(--muted)'],
  ].map(([l, v, c]) => `<div><b>${escHtml(v)}</b><span class="tb-punto" style="--e:${c}">${l}</span></div>`).join('');

  // Por urgencia: primero lo que hay que mirar (rojo y después ámbar), después lo que está bien y al final lo que no
  // tiene color. Adentro de cada tramo se conserva el orden por área; el área la dice cada tarjeta.
  const grupos = {};
  (d.tarjetas || []).forEach(t => { (grupos[t.grupo] = grupos[t.grupo] || []).push(t); });
  const todas = Object.values(grupos).flat();
  document.getElementById('tab-grupos').innerHTML =
    [['Para mirar ahora', ['mal', 'atencion']], ['En rango', ['bien']], ['Sin límites o sin dato', ['sin_dato']]]
      .map(([titulo, niveles]) => [titulo, niveles.flatMap(n => todas.filter(t => nivelTablero(t) === n))])
      .filter(([, lista]) => lista.length)
      .map(([titulo, lista]) => `<h2 class="tb-tramo">${titulo}</h2>
        <div class="tb-grid">${lista.map(tarjetaTablero).join('')}</div>`).join('');

  document.querySelectorAll('#tab-grupos .tb-card').forEach(el => {
    el.addEventListener('click', () => saltarDesdeTablero(el.dataset.pagina, el.dataset.tab, el.dataset.ancla));
  });
}

// Texto de la etiqueta de estado de cada tarjeta. El estado se dice con palabras
// además del color, para que no dependa de distinguir verde de naranja.
const ETIQUETA_NIVEL = { bien: 'En rango', atencion: 'Atención', mal: 'Fuera de rango' };
const nivelTablero = t => t.valor != null && ETIQUETA_NIVEL[t.nivel] ? t.nivel : 'sin_dato';

function tarjetaTablero(t) {
  const hayValor = t.valor != null;
  const val = hayValor ? Number(t.valor).toLocaleString('es-AR',
      {minimumFractionDigits: t.decimales, maximumFractionDigits: t.decimales}) : '—';
  // La marca en la escala usa `posicion` (0 = verde, 1 = rojo), que ya viene
  // calculada por el backend con la dirección del indicador aplicada. Calcularla
  // acá otra vez sería una segunda implementación del semáforo que puede
  // desincronizarse de la primera.
  const marca = t.posicion == null ? '' :
    `<div class="tb-avance"><span style="width:${Math.min(100, Math.max(8, t.posicion * 100)).toFixed(1)}%"></span>
     <i style="left:33.3%"></i><i style="left:66.6%"></i></div>
     <div class="tb-lims"><span>verde ${escHtml(Number(t.verde).toLocaleString('es-AR'))}</span><span>rojo ${escHtml(Number(t.rojo).toLocaleString('es-AR'))}</span></div>`;
  // Las tarjetas que cuentan por colores (alarmas IoT) muestran los tres contadores, aunque alguno sea 0.
  const contadores = (hayValor && t.conteo)
    ? `<div class="tb-conteo">${[['rojo', '--critical', 'rojo'], ['amarillo', '--warning', 'amarillo'], ['verde', '--good', 'verde'],
        ['sin_datos', '--muted', 'sin datos']].map(([k, c, txt]) =>
        `<span class="tb-cnt${t.conteo[k] ? '' : ' cero'}"><i style="background:var(${c})"></i><b>${t.conteo[k] || 0}</b> ${txt}</span>`
      ).join('')}</div>` : '';
  const sub = hayValor ? (t.detalle ? escHtml(t.detalle) : '')
    : `<span style="color:var(--muted)">${escHtml(t.calculando ? 'Calculando…' : (t.falta || 'Sin dato'))}</span>`;
  // Cuándo se leyó el dato, siempre que haya uno. Con el servidor caído es lo
  // que separa "esto es de ahora" de "esto es de ayer", y sin eso un número
  // viejo se lee como actual.
  const leido = t.leido
    ? `<div class="tb-leido${t.viejo ? ' viejo' : ''}">${t.viejo ? '⏳ ' : ''}última lectura: ` +
      `${escHtml(fechaHora(t.leido))}${t.hace ? ` <span style="opacity:.75">(${escHtml(t.hace)})</span>` : ''}</div>`
    : '';
  return `<button class="tb-card${hayValor ? '' : ' sin'}${t.viejo ? ' viejo' : ''}"
      data-pagina="${escHtml(t.pagina)}" data-tab="${escHtml(t.tab || '')}" data-ancla="${escHtml(t.ancla || '')}"
      ${hayValor && ETIQUETA_NIVEL[t.nivel] ? `data-nivel="${escHtml(t.nivel)}"` : ''}
      title="${escHtml(t.ayuda)}">
    ${t.calculando ? '<span class="tb-chip calc">calculando</span>'
      : (hayValor && ETIQUETA_NIVEL[t.nivel] ? `<span class="tb-chip">${ETIQUETA_NIVEL[t.nivel]}</span>` : '')}
    <div class="tb-grupo-tag">${escHtml(t.grupo)}</div>
    <div class="tb-nom">${escHtml(t.nombre)}</div>
    <div class="tb-val" style="${hayValor ? '' : 'color:var(--muted);font-size:19px'}">${val}${
      hayValor ? `<small>${escHtml(t.unidad)}</small>` : ''}</div>
    ${contadores}
    <div class="tb-sub">${sub}</div>
    ${hayValor && t.aviso ? `<div class="tb-aviso">⚠ ${escHtml(t.aviso)}</div>` : ''}
    ${marca}
    ${leido}
    <div class="tb-ir">Ver ${escHtml(t.destino)}</div>
  </button>`;
}

// El clic abre la pantalla de origen con el último mes ya puesto. Si el destino
// tiene un selector de período propio, se le pide el rango más cercano al mes
// en vez de dejarlo en su valor por defecto: la tarjeta prometió un histórico.
function saltarDesdeTablero(pagina, tab, ancla) {
  if (!pagina) return;
  const dias = (tabDatos && tabDatos.historico && tabDatos.historico.dias) || 30;
  irAPagina(pagina);
  setTimeout(() => {
    // Selector de días (Alimentación): se elige la opción más cercana al mes.
    ['cv-dias', 'll-dias'].forEach(id => {
      const s = document.getElementById(id);
      if (!s) return;
      const op = [...s.options].map(o => Number(o.value))
        .reduce((a, b) => Math.abs(b - dias) < Math.abs(a - dias) ? b : a);
      if (String(op) !== s.value) { s.value = String(op); s.dispatchEvent(new Event('change')); }
    });
    // Pestaña dentro de la página (Alimentación tiene varias).
    if (tab) {
      const b = document.querySelector(`#alim-tabs [data-tab="${tab}"]`);
      if (b) b.click();
    }
    // Rango por fechas (Rendimiento Sala).
    const desde = document.getElementById('rend-desde');
    const hasta = document.getElementById('rend-hasta');
    if (desde && hasta && tabDatos && tabDatos.historico) {
      desde.value = tabDatos.historico.desde;
      hasta.value = tabDatos.historico.hasta;
      const btn = document.getElementById('rend-aplicar');
      if (btn) btn.click();
    }
    // Sección puntual dentro de la página (ej. la tasa por rodeo). Se espera un
    // poco más que el resto: el rango recién aplicado redibuja la pantalla y el
    // scroll hecho antes quedaría corrido.
    if (ancla) {
      setTimeout(() => {
        const el = document.getElementById(ancla);
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 500);
    }
  }, 60);
}

async function cargarTablero() {
  const info = document.getElementById('tab-info');
  clearTimeout(tabReintento);
  try {
    tabDatos = await pedirJSON('/api/tablero?tambo=' + encodeURIComponent(tamboActual));
    pintarTablero();
    // Se reintenta SOLO si hay algo realmente en curso. Con el servidor caído no
    // se está calculando nada, así que reintentar cada 8 segundos era girar en
    // falso: no avanzaba nunca y encima cada llamada esperaba el timeout de
    // conexión, apilando peticiones hasta colgar la pantalla. Con la base caída
    // se espera un minuto, que es lo que tarda en volver a probar el servidor.
    const r = tabDatos.resumen || {};
    if (tabDatos.base_caida) tabReintento = setTimeout(cargarTablero, 60000);
    else if (r.calculando) tabReintento = setTimeout(cargarTablero, 8000);
  } catch (e) {
    if (e.calentando) { info.textContent = e.message; tabReintento = setTimeout(cargarTablero, 5000); return; }
    info.textContent = 'Error: ' + e.message;
  }
}

document.getElementById('tab-refrescar').addEventListener('click', () => {
  tabDatos = null;
  cargarTablero();
});

