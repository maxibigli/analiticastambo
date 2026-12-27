// --- Editor de la plantilla del check-list ---------------------------------
// Se edita una COPIA en memoria y recién al guardar se manda entera: el
// backend crea una versión nueva con lo que llegue (ver
// checklist.guardar_plantilla). Por eso no hay guardado por fila — cada fila
// suelta generaría una versión, y el historial quedaría ilegible.
const CL_MOMENTO_LABEL = { sesion: 'Por ordeñe', diario: 'Diario', semanal: 'Semanal' };
let cfgClItems = [];        // la copia que se está editando
let cfgClOriginal = '';     // JSON de lo guardado, para saber si hay cambios
let cfgClLugares = [];      // [{id, nombre, activo}] para la columna «Lugar»

async function cargarConfigChecklist() {
  const estado = document.getElementById('cfg-cl-estado');
  estado.textContent = 'Cargando…';
  try {
    const d = await pedirJSON('/api/checklist/plantilla_completa?tambo='
                              + encodeURIComponent(tamboActual));
    _clAplicar(d);
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function _clAplicar(d) {
  cfgClItems = (d.items || []).map(i => ({ frecuencia: i.frecuencia, sector: i.sector, tarea: i.tarea,
                                           lugar_id: i.lugar_id ?? null }));
  cfgClLugares = d.lugares || [];
  cfgClOriginal = JSON.stringify(cfgClItems);
  document.getElementById('cfg-cl-version').textContent =
    `Versión ${d.version}, con ${cfgClItems.length} tareas`;
  document.getElementById('cfg-cl-versiones').innerHTML = (d.versiones || []).length ? `
    <table><thead><tr><th>Versión</th><th>Creada</th><th>Por</th><th>Tareas</th><th>Cargas con esta versión</th></tr></thead>
    <tbody>${d.versiones.map(v => `<tr>
      <td>v${v.version}</td><td>${escHtml((v.creada_en || '').replace('T', ' '))}</td>
      <td>${escHtml(v.creada_por || '')}</td>
      <td style="text-align:right">${fmt(v.items)}</td>
      <td style="text-align:right">${fmt(v.corridas)}</td></tr>`).join('')}
    </tbody></table>` : '';
  pintarConfigChecklist();
}

function pintarConfigChecklist() {
  const t = document.getElementById('cfg-cl-tabla');
  // Agrupadas por frecuencia y en el orden en que se van a cargar: así se ve
  // de un vistazo cuántas tareas le estás poniendo a cada ordeñe.
  const orden = ['sesion', 'diario', 'semanal'];
  const cuenta = orden.map(m => `${CL_MOMENTO_LABEL[m]}: ${cfgClItems.filter(i => i.frecuencia === m).length}`);
  // Un lugar dado de baja solo se ofrece en la tarea que ya lo tenía.
  const opcionesLugar = actual => '<option value="">—</option>' + cfgClLugares
    .filter(l => l.activo || l.id === actual)
    .map(l => `<option value="${l.id}"${l.id === actual ? ' selected' : ''}>${escHtml(l.nombre)}${l.activo ? '' : ' (de baja)'}</option>`)
    .join('');
  t.innerHTML = `
    <thead><tr><th style="width:115px">Frecuencia</th><th style="width:120px">Sector</th>
      <th>Tarea</th><th style="width:120px">Lugar</th><th style="width:110px"></th></tr></thead>
    <tbody>${cfgClItems.map((it, k) => `<tr>
      <td><select data-campo="frecuencia" data-k="${k}" style="width:100%;padding:6px">
        ${orden.map(m => `<option value="${m}"${it.frecuencia === m ? ' selected' : ''}>${CL_MOMENTO_LABEL[m]}</option>`).join('')}
      </select></td>
      <td><input data-campo="sector" data-k="${k}" value="${escHtml(it.sector)}" style="width:100%;padding:6px"></td>
      <td><input data-campo="tarea" data-k="${k}" value="${escHtml(it.tarea)}" style="width:100%;padding:6px"></td>
      <td><select data-campo="lugar_id" data-k="${k}" style="width:100%;padding:6px">${opcionesLugar(it.lugar_id)}</select></td>
      <td style="white-space:nowrap">
        <button class="secundario cfg-ico" data-mover="${k}" data-dir="-1" title="Subir" aria-label="Subir" ${k === 0 ? 'disabled' : ''}>↑</button>
        <button class="secundario cfg-ico" data-mover="${k}" data-dir="1" title="Bajar" aria-label="Bajar" ${k === cfgClItems.length - 1 ? 'disabled' : ''}>↓</button>
        <button class="secundario" data-quitar="${k}">Sacar</button>
      </td></tr>`).join('')}
    </tbody>
    <tfoot><tr><td colspan="5" class="aviso">${cuenta.join(', ')}</td></tr></tfoot>`;
  const cambiado = JSON.stringify(cfgClItems) !== cfgClOriginal;
  document.getElementById('cfg-cl-guardar').disabled = !cambiado;
  document.getElementById('cfg-cl-deshacer').disabled = !cambiado;
}

document.getElementById('cfg-cl-tabla').addEventListener('input', ev => {
  const campo = ev.target.dataset.campo;
  if (!campo) return;
  cfgClItems[Number(ev.target.dataset.k)][campo] =
    campo === 'lugar_id' ? (ev.target.value ? Number(ev.target.value) : null) : ev.target.value;
  // Solo se refresca el estado de los botones: repintar la tabla entera en
  // cada tecla le sacaría el foco al campo que se está escribiendo.
  const cambiado = JSON.stringify(cfgClItems) !== cfgClOriginal;
  document.getElementById('cfg-cl-guardar').disabled = !cambiado;
  document.getElementById('cfg-cl-deshacer').disabled = !cambiado;
});

document.getElementById('cfg-cl-tabla').addEventListener('click', ev => {
  const mover = ev.target.closest('[data-mover]');
  if (mover) {
    const k = Number(mover.dataset.mover), d = Number(mover.dataset.dir);
    if (k + d < 0 || k + d >= cfgClItems.length) return;
    [cfgClItems[k], cfgClItems[k + d]] = [cfgClItems[k + d], cfgClItems[k]];
    pintarConfigChecklist();
    return;
  }
  const quitar = ev.target.closest('[data-quitar]');
  if (quitar) {
    cfgClItems.splice(Number(quitar.dataset.quitar), 1);
    pintarConfigChecklist();
  }
});

document.getElementById('cfg-cl-agregar').addEventListener('click', () => {
  cfgClItems.push({ frecuencia: 'sesion', sector: '', tarea: '', lugar_id: null });
  pintarConfigChecklist();
  const inputs = document.querySelectorAll('#cfg-cl-tabla input[data-campo="tarea"]');
  if (inputs.length) inputs[inputs.length - 1].focus();
});

document.getElementById('cfg-cl-deshacer').addEventListener('click', () => {
  cfgClItems = JSON.parse(cfgClOriginal);
  pintarConfigChecklist();
  document.getElementById('cfg-cl-estado').textContent = '';
});

document.getElementById('cfg-cl-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('cfg-cl-estado');
  const vacias = cfgClItems.filter(i => !(i.tarea || '').trim());
  if (vacias.length) {
    estado.textContent = 'Hay ' + vacias.length + ' tarea(s) sin texto: completalas o sacalas.';
    pintarConfigChecklist();   // la tabla y los botones quedan en el mismo estado
    return;
  }
  estado.textContent = 'Guardando…';
  try {
    const d = await pedirJSON('/api/checklist/plantilla?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: cfgClItems }),
    });
    _clAplicar(d);
    estado.textContent = `Guardado como versión ${d.version}. `
      + 'Los celulares la toman en la próxima carga; lo ya cargado no cambia.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

// --- Lugares con etiqueta del check-list (QR / NFC) ------------------------
let cfgLugares = [];

const lugHoja = uno => '/checklist/etiquetas?tambo=' + encodeURIComponent(tamboActual) + (uno ? '&lugar=' + uno : '');
const lugGuardar = (ruta, cuerpo) => pedirJSON(ruta + '?tambo=' + encodeURIComponent(tamboActual), {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo),
});

async function cargarLugares(nuevoId) {
  const estado = document.getElementById('cfg-lug-estado');
  try {
    const d = await pedirJSON('/api/checklist/lugares?tambo=' + encodeURIComponent(tamboActual));
    cfgLugares = d.lugares;
    pintarLugares(nuevoId);
    estado.textContent = d.aviso_qr || '';
    // La columna «Lugar» del editor de tareas usa la misma lista; lo que se esté editando no se toca.
    cfgClLugares = cfgLugares.map(l => ({ id: l.id, nombre: l.nombre, activo: l.activo }));
    if (cfgClOriginal) pintarConfigChecklist();
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function pintarLugares(nuevoId) {
  document.getElementById('cfg-lug-imprimir').href = lugHoja();
  document.getElementById('cfg-lug-lista').innerHTML = cfgLugares.length ? cfgLugares.map(l => `
    <div class="cfg-bloque" data-lugar="${l.id}" style="margin:0;padding:12px;${l.activo ? '' : 'opacity:.65;'}${
      l.id === nuevoId ? 'outline:2px solid var(--accent);' : ''}">
      <b style="overflow-wrap:anywhere">${escHtml(l.nombre)}</b>${l.activo ? '' : ' <span class="aviso">(de baja)</span>'}
      <div class="aviso">${l.tareas === 1 ? '1 tarea' : `${l.tareas} tareas`}, ${l.ultima_visita
        ? `última visita ${fechaCortaIot(l.ultima_visita.tomada_en)}, ${escHtml(l.ultima_visita.usuario)}`
        : 'sin visitas'}</div>
      ${l.activo && l.qr ? `<div class="cfg-lug-qr">${l.qr}</div>` : ''}
      <div class="aviso" style="overflow-wrap:anywhere;user-select:all">${escHtml(l.url)}</div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:8px">
        ${l.activo ? `<a href="${escHtml(lugHoja(l.id))}" target="_blank">Imprimir</a>
        <button class="secundario" data-acc="copiar">Copiar enlace</button>
        <button class="secundario" data-acc="nfc">Grabar NFC</button>` : ''}
        <button class="secundario" data-acc="renombrar">Renombrar</button>
        <button class="secundario" data-acc="activo">${l.activo ? 'Dar de baja' : 'Reactivar'}</button>
      </div>
      <div class="aviso" data-nota style="margin-top:6px"></div>
    </div>`).join('') : '<div class="aviso">Todavía no hay ningún lugar. Escribí un nombre y tocá «Crear lugar».</div>';
}

async function crearLugar() {
  const caja = document.getElementById('cfg-lug-nombre');
  const estado = document.getElementById('cfg-lug-estado');
  try {
    const l = await lugGuardar('/api/checklist/lugares', { nombre: caja.value });
    caja.value = '';
    await cargarLugares(l.id);
    estado.textContent = `Creado «${l.nombre}»: ya podés imprimir su etiqueta o grabarla en un NFC.`;
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}
document.getElementById('cfg-lug-crear').addEventListener('click', crearLugar);
document.getElementById('cfg-lug-nombre').addEventListener('keydown', ev => { if (ev.key === 'Enter') crearLugar(); });

document.getElementById('cfg-lug-lista').addEventListener('click', async ev => {
  const boton = ev.target.closest('[data-acc]');
  if (!boton) return;
  const tarjeta = boton.closest('[data-lugar]');
  const l = cfgLugares.find(x => x.id === Number(tarjeta.dataset.lugar));
  const nota = tarjeta.querySelector('[data-nota]');
  const accion = boton.dataset.acc;
  try {
    if (accion === 'copiar') {
      // Sin https (por la dirección de la red local) el navegador no deja copiar solo.
      if (!navigator.clipboard) { prompt('Copiá el enlace:', l.url); return; }
      await navigator.clipboard.writeText(l.url);
      nota.textContent = 'Enlace copiado.';
    } else if (accion === 'nfc') {
      if (!('NDEFReader' in window)) {
        nota.textContent = 'Este navegador no graba NFC. Hacelo desde Chrome en un Android (entrando por la dirección '
          + 'https) o con una app como NFC Tools: grabá el enlace de arriba como dirección web (URL).';
        return;
      }
      nota.textContent = 'Acercá la etiqueta NFC al celular…';
      await new NDEFReader().write({ records: [{ recordType: 'url', data: l.url }] });
      nota.textContent = 'Etiqueta grabada. Probala acercando el celular.';
    } else if (accion === 'renombrar') {
      const nombre = prompt('Nuevo nombre del lugar:', l.nombre);
      if (nombre === null) return;
      await lugGuardar('/api/checklist/lugares/' + l.id, { nombre });
      await cargarLugares(l.id);
    } else if (accion === 'activo') {
      if (l.activo && !confirm(`Dar de baja «${l.nombre}»: su etiqueta deja de registrar visitas hasta que lo reactives. ¿Seguir?`)) return;
      await lugGuardar('/api/checklist/lugares/' + l.id, { activo: !l.activo });
      await cargarLugares(l.id);
    }
  } catch (e) {
    nota.textContent = 'No se pudo: ' + e.message;
  }
});

