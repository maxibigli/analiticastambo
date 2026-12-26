// ---------------------------------------------------------------------------
// ⚙ Configuración › Calificación de ordeño: la nota de rutina de CADA tambo (ver calificacion.py). Los componentes y los
// valores de fábrica llegan del servidor según la sala. La tarjeta solo existe para quien puede configurar.
// ---------------------------------------------------------------------------
let califTambo = null;      // de qué tambo son los valores que están a la vista (null = todavía no llegaron)
let califDatos = null;

async function cargarCalificacion() {
  if (!document.getElementById('config-calificacion-card')) return;
  const tambo = tamboActual;
  const estado = document.getElementById('calif-estado');
  califTambo = null;
  document.getElementById('calif-guardar').disabled = true;
  document.getElementById('calif-fabrica').disabled = true;
  estado.textContent = 'Cargando…';
  try {
    const d = await pedirJSON('/api/rutina/calificacion?tambo=' + encodeURIComponent(tambo));
    if (tambo !== tamboActual) return;      // llegó tarde: ya se está mirando otro tambo
    pintarCalificacion(d, tambo);
    estado.textContent = '';
  } catch (e) {
    if (tambo !== tamboActual) return;
    califDatos = null;
    document.getElementById('calif-pesos').innerHTML = '';
    document.getElementById('calif-tolerancias-cont').hidden = true;
    document.getElementById('calif-umbral').value = '';      // nada del tambo anterior a la vista
    ['calif-tambo', 'calif-suma', 'calif-propios', 'calif-umbral-ayuda'].forEach(id => { document.getElementById(id).textContent = ''; });
    estado.textContent = 'Error: ' + e.message;
  }
}

function pintarCalificacion(d, tambo) {
  califDatos = d;
  califTambo = tambo;
  const nombre = (tambosInfo[tambo] || {}).nombre || tambo;
  document.getElementById('calif-tambo').textContent = `${nombre} · sala ${d.sala}`;
  const umbral = document.getElementById('calif-umbral');
  umbral.value = d.umbral_prep_s ?? '';
  umbral.placeholder = d.umbral_prep_defecto ?? 'sin objetivo';
  document.getElementById('calif-umbral-ayuda').textContent = d.umbral_prep_defecto
    ? `La vaca se identifica en el puesto, así que este tramo es la colocación de la pezonera. Vacío = ${d.umbral_prep_defecto} s, lo que marca DelPro.`
    : 'La vaca se identifica al entrar a la sala, así que este tramo incluye la caminata y la espera a que se llene la mangada: '
      + 'suele ser de minutos y no hay un número que sirva para todos. Vacío = la colocación no se puntúa y su peso se reparte entre los demás.';
  document.getElementById('calif-tolerancias-cont').hidden = !d.tolerancias.length;
  document.getElementById('calif-tolerancias').innerHTML = d.tolerancias.map(t => `
    <label class="aviso" style="display:flex;flex-direction:column;gap:3px">${escHtml(t.label)}
      <input type="number" min="10" max="3600" data-clave="${escHtml(t.clave)}" value="${t.valor ?? ''}" placeholder="${t.defecto}" style="width:130px;padding:7px 8px">
    </label>`).join('');
  document.getElementById('calif-propios').textContent = d.propios ? '· pesos propios de este tambo' : '· los de fábrica';
  document.getElementById('calif-pesos').innerHTML = d.componentes.map(c => `
    <label class="aviso" style="display:flex;flex-direction:column;gap:3px">${escHtml(c.label)}
      <input type="number" min="0" max="100" data-clave="${escHtml(c.clave)}" value="${c.peso}" style="width:100px;padding:7px 8px">
      <span style="color:var(--muted);font-size:11px">de fábrica: ${c.defecto}</span>
    </label>`).join('');
  document.getElementById('calif-guardar').disabled = false;
  document.getElementById('calif-fabrica').disabled = false;
  sumarCalificacion();
}

// Lo que se manda al guardar: peso vacío = 0; objetivo o tolerancia vacíos = el valor de fábrica.
function cuerpoCalificacion() {
  const campos = s => Array.from(document.querySelectorAll(s));
  const numero = v => v.trim() === '' ? null : Number(v);
  const datos = { pesos: {}, umbral_prep_s: numero(document.getElementById('calif-umbral').value) };
  campos('#calif-pesos input[data-clave]').forEach(i => { datos.pesos[i.dataset.clave] = numero(i.value) ?? 0; });
  campos('#calif-tolerancias input[data-clave]').forEach(i => { datos[i.dataset.clave] = numero(i.value); });
  return datos;
}

// La suma a la vista mientras se escribe, y el aviso si así no habría nota.
function sumarCalificacion() {
  if (!califDatos) return;
  const { pesos, umbral_prep_s } = cuerpoCalificacion();
  const total = Object.values(pesos).reduce((a, b) => a + b, 0);
  const sinObjetivo = !califDatos.umbral_prep_defecto && umbral_prep_s == null && pesos.prep_90s > 0;
  const cuentan = total - (sinObjetivo ? pesos.prep_90s : 0);
  const falta = cuentan < califDatos.peso_minimo;
  const nota = document.getElementById('calif-suma');
  nota.textContent = `Suman ${total}.`
    + (sinObjetivo ? ` Sin objetivo la colocación no se puntúa: cuentan ${cuentan}.` : '')
    + (falta ? ` Con menos de ${califDatos.peso_minimo} las sesiones quedan sin calificar.` : '');
  nota.style.color = falta ? 'var(--critical)' : '';
}

// Lo que ya está dibujado se puntuó con lo anterior.
function calificacionCambio() {
  rutinaFechaPendiente = document.getElementById('rutina-fecha').value;
  paginasCargadas.delete('rutina');
  paginasCargadas.delete('tablero');
  if (chartEvolucion) document.getElementById('evolucion-info').textContent = 'La calificación cambió: apretá «Aplicar» para recalcular las notas.';
  if (chartRendRfRutina) document.getElementById('rend-rf-rutina-nota').textContent = 'La calificación cambió: volvé a calcular para ver las notas nuevas.';
}

document.getElementById('config-calificacion-card')?.addEventListener('input', () => {
  document.getElementById('calif-estado').textContent = '';
  sumarCalificacion();
});

document.getElementById('calif-fabrica')?.addEventListener('click', () => {
  (califDatos?.componentes || []).forEach(c => {
    const campo = document.querySelector(`#calif-pesos input[data-clave="${c.clave}"]`);
    if (campo) campo.value = c.defecto;
  });
  sumarCalificacion();
  document.getElementById('calif-estado').textContent = 'Puestos los de fábrica: falta «Guardar calificación».';
});

document.getElementById('calif-guardar')?.addEventListener('click', async () => {
  const tambo = califTambo;
  if (!tambo || tambo !== tamboActual) return;
  const boton = document.getElementById('calif-guardar');
  const estado = document.getElementById('calif-estado');
  boton.disabled = true;
  estado.textContent = 'Guardando…';
  try {
    const d = await pedirJSON('/api/rutina/calificacion?tambo=' + encodeURIComponent(tambo), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpoCalificacion()),
    });
    if (tambo !== tamboActual) return;      // al cambiar de tambo ya se tiró todo lo que había dibujado
    calificacionCambio();
    pintarCalificacion(d, tambo);
    estado.textContent = 'Guardado.';
  } catch (e) {
    if (tambo === tamboActual) estado.textContent = 'No se guardó: ' + e.message;
  } finally {
    boton.disabled = false;
  }
});

// ---------------------------------------------------------------------------
// ⚙ Configuración › Ordeño en vivo: con qué criterios «Unidades con fallas» marca una unidad y cómo se puntúan (los de la
// pestaña «Unidades», que ya no tiene editor propio). Por tambo (ver unidades_config.py). La tarjeta solo existe para quien
// puede configurar. Se guarda solo lo escrito: lo vacío usa lo de fábrica.
// ---------------------------------------------------------------------------
let ovTambo = null;      // de qué tambo son los valores que están a la vista (null = todavía no llegaron)
let ovDatos = null;

const ovTexto = v => v == null ? '' : String(v).replace('.', ',');

async function cargarOrdenoVivo() {
  if (!document.getElementById('config-ordeno-vivo-card')) return;
  const tambo = tamboActual;
  const estado = document.getElementById('ov-estado');
  ovTambo = null;
  document.getElementById('ov-guardar').disabled = true;
  document.getElementById('ov-fabrica').disabled = true;
  estado.textContent = 'Cargando…';
  try {
    const d = await pedirJSON('/api/rutina/unidades/config?tambo=' + encodeURIComponent(tambo));
    if (tambo !== tamboActual) return;      // llegó tarde: ya se está mirando otro tambo
    pintarOrdenoVivo(d, tambo);
    estado.textContent = '';
  } catch (e) {
    if (tambo !== tamboActual) return;
    ovDatos = null;                          // nada del tambo anterior a la vista
    ['ov-limites', 'ov-puntaje'].forEach(id => { document.getElementById(id).innerHTML = ''; });
    ['ov-dias', 'ov-corte'].forEach(id => { document.getElementById(id).value = ''; });
    ['ov-tambo', 'ov-problema', 'ov-dias-ayuda', 'ov-limites-ayuda'].forEach(id => { document.getElementById(id).textContent = ''; });
    estado.textContent = 'Error: ' + e.message;
  }
}

function pintarOrdenoVivo(d, tambo) {
  ovDatos = d;
  ovTambo = tambo;
  const guardado = d.config.guardado || {};
  const nombre = (tambosInfo[tambo] || {}).nombre || tambo;
  document.getElementById('ov-tambo').textContent = `${nombre} · sala ${d.sala}`;
  document.getElementById('ov-problema').textContent = d.problema || '';
  [['ov-dias', guardado.dias_vivo, d.dias_fabrica], ['ov-corte', guardado.puntaje_corte, d.puntaje_corte_fabrica]]
    .forEach(([id, valor, fabrica]) => {
      const campo = document.getElementById(id);
      campo.value = ovTexto(valor);
      campo.placeholder = fabrica;
    });
  document.getElementById('ov-dias-ayuda').textContent = `De ${d.dias_rango[0]} a ${d.dias_rango[1]}, contando el último ` +
    'con ordeños. Con pocos se entera antes y puede ser casualidad; con muchos tarda más en notar un arreglo.';
  const limites = guardado.limites || {};
  document.getElementById('ov-limites').innerHTML = d.limites.map(l => `
    <label class="aviso" style="display:flex;flex-direction:column;gap:3px">${escHtml(l.nombre)}
      <span><input type="text" inputmode="decimal" data-limite="${escHtml(l.medida)}" value="${ovTexto(limites[l.medida])}"
        placeholder="${ovTexto(l.fabrica)}" aria-label="Límite de ${escHtml(l.nombre)}" style="width:90px;padding:7px 8px"> %</span>
    </label>`).join('');
  document.getElementById('ov-limites-ayuda').textContent = 'Con 0 no se tiene en cuenta. Se pide además que haya pasado ' +
    `al menos ${d.min_sucesos} veces, con ${d.min_datos} ordeños o más: con menos puede ser casualidad.`;
  const pesos = d.factores.map(f => `<tr><th scope="row">${escHtml(f.nombre)}</th><td>
    <input type="text" inputmode="numeric" data-peso="${escHtml(f.clave)}" aria-label="Puntos de ${escHtml(f.nombre)}"
      value="${ovTexto((guardado.pesos || {})[f.clave])}" placeholder="${f.peso}" style="width:80px;padding:6px 8px"></td></tr>`).join('');
  const tolerancias = d.factores.flatMap(f => f.medidas).filter(m => d.medidas[m] && d.medidas[m].piso != null)
    .map(m => `<tr><th scope="row">${escHtml(d.medidas[m].nombre)}</th><td>
      <input type="text" inputmode="decimal" data-tolerancia="${escHtml(m)}" aria-label="Tolerancia de ${escHtml(d.medidas[m].nombre)}"
        value="${ovTexto((guardado.tolerancias || {})[m])}" placeholder="${ovTexto(d.medidas[m].piso)}" style="width:80px;padding:6px 8px">
      <span class="aviso">${d.medidas[m].unidad === '%' ? 'puntos' : escHtml(d.medidas[m].unidad)}</span></td></tr>`).join('');
  const compartir = d.sala !== 'convencional' ? '' : `<label class="aviso" style="display:flex;gap:6px;align-items:center;margin-top:10px">
      <input type="checkbox" id="ov-compartidas"${d.config.compartidas ? ' checked' : ''}>
      Los dos lados comparten unidades (la 1 atiende el puesto 1 y el ${d.por_lado + 1})</label>
    <span class="aviso" style="display:block">La sala está cargada como ${d.lados} lados × ${d.por_lado} puestos.</span>`;
  document.getElementById('ov-puntaje').innerHTML = `
    <p class="aviso" style="margin-top:8px">Es el puntaje de «Unidades con fallas» y el de Rutina de ordeño › 🔧 Unidades.
      Cada factor resta puntos cuando la unidad se aparta de lo esperado más que su tolerancia.</p>
    ${compartir}
    <label class="aviso" style="display:flex;flex-direction:column;gap:3px;width:fit-content;margin-top:10px">
      Ordeños mínimos para puntuar una unidad
      <input type="text" inputmode="numeric" id="ov-min" value="${ovTexto(guardado.min_ordenos)}"
        placeholder="${d.min_ordenos_fabrica}" style="width:110px;padding:7px 8px"></label>
    <div style="display:flex;flex-wrap:wrap;gap:4px 28px;align-items:flex-start;margin-top:10px">
      <div class="tabla-scroll" style="max-height:none"><table><thead><tr><th>Factor</th><th>Puntos que puede restar</th></tr></thead>
        <tbody>${pesos}</tbody></table></div>
      <div class="tabla-scroll" style="max-height:none"><table><thead><tr><th>Medida</th><th>Tolerancia mínima</th></tr></thead>
        <tbody>${tolerancias}</tbody></table></div>
    </div>`;
  document.getElementById('ov-guardar').disabled = false;
  document.getElementById('ov-fabrica').disabled = false;
}

// Lo que se manda al guardar: lo escrito (con coma o punto); lo vacío no va y queda lo de fábrica.
function cuerpoOrdenoVivo() {
  const escritos = (atributo, clave) => Object.fromEntries(
    Array.from(document.querySelectorAll(`#config-ordeno-vivo-card [${atributo}]`))
      .map(i => [i.dataset[clave], i.value.trim().replace(',', '.')]).filter(([, v]) => v !== ''));
  const valor = id => document.getElementById(id).value.trim();
  const cambios = { dias_vivo: valor('ov-dias'), puntaje_corte: valor('ov-corte'), limites: escritos('data-limite', 'limite'),
                    pesos: escritos('data-peso', 'peso'), tolerancias: escritos('data-tolerancia', 'tolerancia'),
                    min_ordenos: valor('ov-min') };
  const compartidas = document.getElementById('ov-compartidas');
  if (compartidas) cambios.compartidas = compartidas.checked;
  return { cambios };
}

document.getElementById('config-ordeno-vivo-card')?.addEventListener('input', () => {
  document.getElementById('ov-estado').textContent = '';
});

document.getElementById('ov-fabrica')?.addEventListener('click', () => {
  document.querySelectorAll('#config-ordeno-vivo-card input[type=text]').forEach(i => { i.value = ''; });
  const compartidas = document.getElementById('ov-compartidas');
  if (compartidas) compartidas.checked = true;
  document.getElementById('ov-estado').textContent = 'Puesto lo de fábrica: falta «Guardar criterios».';
});

document.getElementById('ov-guardar')?.addEventListener('click', async () => {
  const tambo = ovTambo;
  if (!tambo || tambo !== tamboActual) return;
  const boton = document.getElementById('ov-guardar');
  const estado = document.getElementById('ov-estado');
  boton.disabled = true;
  estado.textContent = 'Guardando…';
  try {
    const r = await pedirJSON('/api/rutina/unidades/config?tambo=' + encodeURIComponent(tambo), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpoOrdenoVivo()),
    });
    if (tambo !== tamboActual) return;
    rotUnidadesPedidasEl = 0;               // «Ordeño en vivo» las vuelve a pedir ya
    paginasCargadas.delete('tareas');       // la lista de puestos usa los límites
    pintarOrdenoVivo({ ...ovDatos, config: r.config, problema: null }, tambo);
    estado.textContent = 'Guardado.';
  } catch (e) {
    if (tambo === tamboActual) estado.textContent = 'No se guardó: ' + e.message;
  } finally {
    boton.disabled = false;
  }
});

// El atajo desde «Unidades con fallas» y desde la pestaña «Unidades» (solo existe para quien puede configurar).
function irACriteriosOrdeno() {
  if (!document.getElementById('config-ordeno-vivo-card')) return;
  irAPagina('configuracion');
  document.querySelector('#config-tabs [data-tab="ordeno_vivo"]')?.click();
  window.scrollTo(0, 0);
}
window.irACriteriosOrdeno = irACriteriosOrdeno;
document.getElementById('rot-ir-criterios')?.addEventListener('click', irACriteriosOrdeno);

// Las tarjetas de Configuración se cargan todas de una (arriba, en
// cargarConfiguracion) — las solapas son solo de visibilidad, no disparan
// carga nueva al cambiar.
document.getElementById('config-tabs').addEventListener('click', ev => {
  const btn = ev.target.closest('[data-tab]');
  if (!btn) return;
  document.querySelectorAll('#config-tabs [data-tab]').forEach(b =>
    b.setAttribute('aria-pressed', String(b === btn)));
  const tab = btn.dataset.tab;
  document.getElementById('config-general-card').hidden = tab !== 'general';
  document.getElementById('config-tambos-card').hidden = tab !== 'tambos';
  if (tab === 'tambos') cargarTambosAdmin();
  document.getElementById('config-tablero-card').hidden = tab !== 'tablero';
  document.getElementById('alertas-whatsapp-card').hidden = tab !== 'tablero';
  document.getElementById('config-checklist-card').hidden = tab !== 'checklist';
  document.getElementById('config-lugares-card').hidden = tab !== 'checklist';
  document.getElementById('config-usuarios-card').hidden = tab !== 'usuarios';
  document.getElementById('config-parametros-card').hidden = tab !== 'parametros';
  document.getElementById('config-metas-card').hidden = tab !== 'metas';
  document.getElementById('config-ia-whatsapp-card').hidden = tab !== 'ia_whatsapp';
  document.getElementById('config-vigilat-card').hidden = tab !== 'vigilante';
  document.getElementById('config-pantalla-card').hidden = tab !== 'pantalla';
  document.getElementById('config-iot-canales-card').hidden = tab !== 'iot_canales';
  document.getElementById('config-lavado-auto-card').hidden = tab !== 'lavado_auto';
  document.getElementById('config-tv-card').hidden = tab !== 'tv';
  document.getElementById('config-camaras-card').hidden = tab !== 'camaras';
  const calificacion = document.getElementById('config-calificacion-card');   // solo existe para administradores
  if (calificacion) calificacion.hidden = tab !== 'calificacion';
  const ordenoVivo = document.getElementById('config-ordeno-vivo-card');   // solo existe para administradores
  if (ordenoVivo) ordenoVivo.hidden = tab !== 'ordeno_vivo';
  const devolucion = document.getElementById('config-devolucion-card');   // solo existe para administradores
  if (devolucion) {
    devolucion.hidden = tab !== 'devolucion';
    if (tab === 'devolucion') window.cargarDevolucionConfig?.();
  }
  const ia = document.getElementById('config-ia-analiticas-card');        // solo existe para administradores
  if (ia) {
    ia.hidden = tab !== 'ia_analiticas';
    if (tab === 'ia_analiticas') window.cargarIaConfig?.();
  }
  const iaEquipo = document.getElementById('config-ia-equipo-card');       // solo existe para administradores
  if (iaEquipo) {
    iaEquipo.hidden = tab !== 'ia_analiticas';
    if (tab === 'ia_analiticas') window.cargarIaEquipo?.();
  }
});

