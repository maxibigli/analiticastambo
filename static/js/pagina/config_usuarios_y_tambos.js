// --- Usuarios (⚙ Configuración › 👥 Usuarios) --------------------------------
// Solo el administrador (el servidor además lo exige). Cada cambio se guarda en el momento.
let cfgUsu = { usuarios: [], niveles: [], yo: '', enlace_checklist: '', min_contrasena: 8, tambos: [], puede_dar_todos: false };
const usuAviso = texto => { document.getElementById('cfg-usu-estado').textContent = texto; };
const usuTipoClave = () => document.getElementById('cfg-usu-ver').checked ? 'text' : 'password';
const usuMandar = (ruta, cuerpo) => pedirJSON(ruta, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo),
});

// Qué tambos ve cada uno. Sin lista (null) = todos, también los que se agreguen después; el superadministrador, siempre.
const usuNombreTambo = id => (cfgUsu.tambos.find(t => t.id === id) || { nombre: id }).nombre;
const usuTambosEnPalabras = u => u.tambos === null ? 'Todos' : (u.tambos.map(usuNombreTambo).join(', ') || 'Ninguno');

function usuCasillas(marcados, rol) {
  // «Todos» no es para un administrador: el que ve todos es el superadministrador.
  const todos = cfgUsu.puede_dar_todos && rol !== 'admin'
    ? `<label class="aviso" style="display:flex;align-items:center;gap:5px;margin:0">
         <input type="checkbox" data-todos${marcados === null ? ' checked' : ''}> Todos (y los que se agreguen)</label>` : '';
  return `<span data-casillas style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">${todos}${cfgUsu.tambos.map(t =>
    `<label class="aviso" style="display:flex;align-items:center;gap:5px;margin:0">
       <input type="checkbox" data-tam="${escHtml(t.id)}"${marcados !== null && marcados.includes(t.id) ? ' checked' : ''}${marcados === null ? ' disabled' : ''}>
       ${escHtml(t.nombre)}${t.activo ? '' : ' (de baja)'}</label>`).join('')}</span>`;
}

// Lo marcado en un grupo de casillas: null = todos.
function usuElegidos(caja) {
  if (caja.querySelector('[data-todos]')?.checked) return null;
  return [...caja.querySelectorAll('[data-tam]:checked')].map(c => c.dataset.tam);
}

// Las casillas del usuario que se está por crear. `previo`: lo que ya había marcado (undefined = primera vez).
function usuPintarNuevo(previo) {
  const caja = document.getElementById('cfg-usu-tambos');
  const rol = document.getElementById('cfg-usu-nivel').value;
  if (rol === 'superadmin') {
    caja.innerHTML = '<span class="aviso">El superadministrador ve todos los tambos.</span>';
    return;
  }
  let marcados = previo === undefined ? [tamboActual] : previo;
  if (marcados === null && (rol === 'admin' || !cfgUsu.puede_dar_todos)) marcados = [tamboActual];
  caja.innerHTML = '<span class="aviso">Tambos que va a ver:</span>' + usuCasillas(marcados, rol);
}

// Las casillas de un usuario que ya está, debajo de su fila.
function usuAbrirTambos(fila, u) {
  const rol = fila.querySelector('[data-nivel]').value;
  // Quien veía todos y pasa a administrador arranca con todo marcado, para sacar lo que no corresponda.
  const marcados = u.tambos ?? (rol === 'admin' ? cfgUsu.tambos.filter(t => t.activo).map(t => t.id) : null);
  const caja = fila.querySelector('[data-editor]');
  caja.innerHTML = usuCasillas(marcados, rol)
    + ' <button type="button" data-acc="guardar-tambos">Guardar</button>'
    + ' <button type="button" class="secundario" data-acc="cerrar-tambos">Cancelar</button>';
  caja.hidden = false;
}

async function cargarUsuarios() {
  try { pintarUsuarios(await pedirJSON('/api/usuarios')); }
  catch (e) { usuAviso('Error: ' + e.message); }
}

function pintarUsuarios(d) {
  cfgUsu = d;
  const opciones = actual => d.niveles.map(n =>
    `<option value="${escHtml(n.id)}"${n.id === actual ? ' selected' : ''}>${escHtml(n.nombre)}</option>`).join('');
  document.getElementById('cfg-usu-enlace').textContent = d.enlace_checklist;
  document.getElementById('cfg-usu-tablets').innerHTML = (d.enlaces_tablets || []).map(t =>
    `<div class="aviso" style="margin:4px 0;display:flex;gap:8px;flex-wrap:wrap;align-items:center">${escHtml(t.nombre)}:
      <b style="user-select:all;overflow-wrap:anywhere">${escHtml(t.url)}</b>
      <button type="button" class="secundario" data-copiar="${escHtml(t.url)}">Copiar enlace</button></div>`).join('');
  document.getElementById('cfg-usu-clave').placeholder = `Contraseña (${d.min_contrasena} o más)`;
  const nivel = document.getElementById('cfg-usu-nivel');
  if (!nivel.options.length) nivel.innerHTML = opciones('checklist');
  const nuevo = document.getElementById('cfg-usu-tambos');
  usuPintarNuevo(nuevo.querySelector('[data-casillas]') ? usuElegidos(nuevo) : undefined);
  document.getElementById('cfg-usu-tabla').innerHTML = `
    <thead><tr><th>Usuario</th><th>Nivel de acceso</th><th>Tambos</th><th>Estado</th><th></th></tr></thead>
    <tbody>${d.usuarios.map(u => {
      const yo = u.usuario === d.yo;
      return `<tr data-usuario="${escHtml(u.usuario)}">
        <td><b>${escHtml(u.usuario)}</b>${yo ? ' <span class="aviso">(vos)</span>' : ''}</td>
        <td><select data-nivel aria-label="Nivel de ${escHtml(u.usuario)}"${yo ? ' disabled' : ''}>${opciones(u.rol)}</select></td>
        <td>${escHtml(usuTambosEnPalabras(u))}
          ${yo || u.rol === 'superadmin' ? '' : '<button type="button" class="secundario" data-acc="tambos">Cambiar</button>'}
          <div data-editor hidden style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:6px"></div></td>
        <td>${u.activo ? 'Activo' : '<span class="aviso">De baja</span>'}</td>
        <td><div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
          <button type="button" class="secundario" data-acc="clave">Cambiar contraseña</button>
          <input type="${usuTipoClave()}" data-clave data-nueva hidden maxlength="128" autocomplete="new-password"
                 placeholder="Nueva (${d.min_contrasena} o más)" aria-label="Contraseña nueva de ${escHtml(u.usuario)}">
          <button type="button" data-acc="guardar-clave" hidden>Guardar</button>
          ${yo ? '' : `<button type="button" class="secundario" data-acc="activo">${u.activo ? 'Dar de baja' : 'Reactivar'}</button>`}
        </div></td></tr>`;
    }).join('')}</tbody>`;
}

async function usuCambiar(cambio, hecho) {
  try {
    pintarUsuarios(await usuMandar('/api/usuarios/cambiar', cambio));
    usuAviso(hecho);
    return true;
  } catch (e) {
    usuAviso('No se pudo: ' + e.message);
    return false;
  }
}

document.getElementById('cfg-usu-form').addEventListener('submit', async ev => {
  ev.preventDefault();
  const nombre = document.getElementById('cfg-usu-nombre');
  const clave = document.getElementById('cfg-usu-clave');
  const rol = document.getElementById('cfg-usu-nivel').value;
  const tambos = rol === 'superadmin' ? null : usuElegidos(document.getElementById('cfg-usu-tambos'));
  if (tambos && !tambos.length) { usuAviso('Marcá al menos un tambo.'); return; }
  try {
    pintarUsuarios(await usuMandar('/api/usuarios', { usuario: nombre.value, password: clave.value, rol, tambos }));
    const tablet = (cfgUsu.enlaces_tablets || []).some(t => t.rol === rol);
    usuAviso(`Usuario «${nombre.value.trim()}» creado.`
      + (rol === 'checklist' ? ' Pasale el enlace de arriba y su contraseña.'
        : tablet ? ' En su tablet, abrí el enlace de arriba que sea de su sala y entrá con su contraseña.' : ''));
    nombre.value = clave.value = '';
  } catch (e) {
    usuAviso('No se pudo: ' + e.message);
  }
});

document.getElementById('cfg-usu-ver').addEventListener('change', () => {
  document.querySelectorAll('#config-usuarios-card [data-clave]').forEach(c => { c.type = usuTipoClave(); });
});

async function usuCopiar(texto) {
  // Sin https (por la dirección de la red local) el navegador no deja copiar solo.
  try {
    await navigator.clipboard.writeText(texto);
    usuAviso('Enlace copiado.');
  } catch (e) {
    prompt('Copiá el enlace:', texto);
  }
}
document.getElementById('cfg-usu-copiar').addEventListener('click', () => usuCopiar(cfgUsu.enlace_checklist));
document.getElementById('cfg-usu-tablets').addEventListener('click', ev => {
  const boton = ev.target.closest('[data-copiar]');
  if (boton) usuCopiar(boton.dataset.copiar);
});

document.getElementById('cfg-usu-nivel').addEventListener('change', () => {
  const caja = document.getElementById('cfg-usu-tambos');
  usuPintarNuevo(caja.querySelector('[data-casillas]') ? usuElegidos(caja) : undefined);
});
// «Todos» apaga las casillas sueltas (en el alta y en la fila de un usuario).
document.getElementById('config-usuarios-card').addEventListener('change', ev => {
  const todos = ev.target.closest('[data-todos]');
  if (!todos) return;
  todos.closest('[data-casillas]').querySelectorAll('[data-tam]').forEach(c => {
    c.disabled = todos.checked;
    if (todos.checked) c.checked = false;
  });
});

document.getElementById('cfg-usu-tabla').addEventListener('change', async ev => {
  const select = ev.target.closest('[data-nivel]');
  if (!select) return;
  const fila = select.closest('[data-usuario]');
  const u = cfgUsu.usuarios.find(x => x.usuario === fila.dataset.usuario);
  if (select.value === 'admin' && u.tambos === null) {      // un administrador lleva lista: se pide antes de guardar
    usuAbrirTambos(fila, u);
    usuAviso(`Marcá qué tambos va a ver «${u.usuario}» y apretá Guardar.`);
    return;
  }
  // Si no se pudo, el selector vuelve a lo que está guardado.
  if (!await usuCambiar({ usuario: u.usuario, rol: select.value }, `Nivel de «${u.usuario}» cambiado.`)) pintarUsuarios(cfgUsu);
});

document.getElementById('cfg-usu-tabla').addEventListener('click', async ev => {
  const boton = ev.target.closest('[data-acc]');
  if (!boton) return;
  const fila = boton.closest('[data-usuario]');
  const u = cfgUsu.usuarios.find(x => x.usuario === fila.dataset.usuario);
  if (boton.dataset.acc === 'clave') {
    boton.hidden = true;
    fila.querySelectorAll('[data-nueva], [data-acc="guardar-clave"]').forEach(e => { e.hidden = false; });
    fila.querySelector('[data-nueva]').focus();
  } else if (boton.dataset.acc === 'guardar-clave') {
    await usuCambiar({ usuario: u.usuario, password: fila.querySelector('[data-nueva]').value },
      u.usuario === cfgUsu.yo ? 'Tu contraseña quedó cambiada.'
        : `Contraseña de «${u.usuario}» cambiada: si tenía la sesión abierta, se cerró.`);
  } else if (boton.dataset.acc === 'tambos') {
    usuAbrirTambos(fila, u);
  } else if (boton.dataset.acc === 'cerrar-tambos') {
    pintarUsuarios(cfgUsu);
  } else if (boton.dataset.acc === 'guardar-tambos') {
    const tambos = usuElegidos(fila.querySelector('[data-editor]'));
    if (tambos && !tambos.length) { usuAviso('Marcá al menos un tambo.'); return; }
    const rol = fila.querySelector('[data-nivel]').value;
    await usuCambiar({ usuario: u.usuario, tambos, rol: rol === u.rol ? undefined : rol },
      `Listo: cambiaron los tambos de «${u.usuario}».`);
  } else if (boton.dataset.acc === 'activo') {
    if (u.activo && !confirm(`Dar de baja a «${u.usuario}»: deja de poder entrar, en el momento. `
        + 'Se puede reactivar. ¿Seguir?')) return;
    await usuCambiar({ usuario: u.usuario, activo: !u.activo },
      u.activo ? `«${u.usuario}» quedó de baja.` : `«${u.usuario}» reactivado.`);
  }
});

document.getElementById('cfg-usu-tabla').addEventListener('keydown', ev => {
  if (ev.key === 'Enter' && ev.target.matches('[data-nueva]')) {
    ev.target.closest('[data-usuario]').querySelector('[data-acc="guardar-clave"]').click();
  }
});

// --- Tambos (⚙ Configuración › 🐄 Tambos) -------------------------------------
// Alta (superadministrador), baja y reactivación; el superadministrador además elige el principal y borra. El nombre, la
// conexión y los proveedores se cambian en la pestaña ⚙ Configuración, con el tambo elegido en el combo.
let cfgTam = { tambos: [], puede_agregar: false };
const tamAviso = texto => { document.getElementById('cfg-tam-estado').textContent = texto; };

async function cargarTambosAdmin() {
  try { pintarTambosAdmin(await pedirJSON('/api/tambos/administrar')); }
  catch (e) { tamAviso('Error: ' + e.message); }
  if (ES_SUPERADMIN) cargarAlta();
}

function pintarTambosAdmin(d) {
  cfgTam = d;
  const boton = (acc, texto) => `<button type="button" class="secundario" data-acc="${acc}">${texto}</button>`;
  document.getElementById('cfg-tam-tabla').innerHTML = `
    <thead><tr><th>Tambo</th><th>Estado</th><th>Sala</th><th>Rebaño</th><th></th></tr></thead>
    <tbody>${d.tambos.map(t => `<tr data-tambo="${escHtml(t.id)}">
      <td><b>${escHtml(t.nombre)}</b>${t.por_defecto ? ' <span class="aviso">(principal)</span>' : ''}</td>
      <td>${!t.activo ? '<span class="aviso">De baja</span>'
        : t.sin_conexion ? '<span style="color:var(--warning)">Falta la conexión</span>' : 'Activo'}</td>
      <td>${t.sala === 'convencional' ? 'Convencional' : 'Rotativa'}</td>
      <td>${t.rebanos.length ? escHtml(t.rebanos.join(', ')) : '<span class="aviso">automático</span>'}</td>
      <td><div style="display:flex;gap:6px;flex-wrap:wrap">
        ${t.activo ? boton('configurar', 'Configurar') : ''}
        ${d.puede_agregar && t.agregado && t.activo ? boton('rebanos', 'Cambiar rebaño') : ''}
        ${!t.activo ? boton('reactivar', 'Reactivar') : t.puede_baja ? boton('baja', 'Dar de baja') : ''}
        ${t.puede_principal ? boton('principal', 'Hacer principal') : ''}
        ${t.puede_borrar ? boton('borrar', 'Borrar') : ''}
      </div></td></tr>`).join('')}</tbody>`;
  pintarBajaDelTambo();
}

// El tambo elegido arriba, en ⚙ Configuración: baja, principal y borrado (los mismos botones de 🐄 Tambos). Qué se puede
// lo dice el servidor (`puede_baja`, `puede_principal`, `puede_borrar`), que además lo hace cumplir. La baja queda a la
// vista aunque no se pueda, y dice por qué; principal y borrado son del superadministrador.
function pintarBajaDelTambo() {
  const t = cfgTam.tambos.find(x => x.id === tamboActual);
  const poner = (id, texto) => { document.getElementById(id).textContent = texto; };
  document.getElementById('cfg-baja-btn').disabled = !t?.puede_baja;
  poner('cfg-baja-motivo', !t ? ''
    : t.puede_baja ? `Dar de baja no borra ningún dato: «${t.nombre}» deja de verse y de mandar avisos, y se puede reactivar desde «Tambos».`
    : !t.activo ? `«${t.nombre}» está dado de baja.`
    : t.por_defecto ? `No se puede dar de baja: «${t.nombre}» es el tambo principal de la instalación.`
    : `No se puede dar de baja: «${t.nombre}» es tu único tambo, lo tiene que hacer otro administrador.`);
  const superadmin = !!cfgTam.puede_agregar;
  document.getElementById('cfg-principal-btn').hidden = !t?.puede_principal;
  const borrar = document.getElementById('cfg-borrar-btn');
  borrar.hidden = !superadmin;
  borrar.disabled = !t?.puede_borrar;
  poner('cfg-borrar-motivo', !superadmin || !t ? ''
    : t.puede_borrar ? 'Borrar es para siempre: no se puede reactivar. DelPro no se toca.'
    : 'El principal no se borra: antes hacé principal a otro tambo (elegilo arriba).');
}

// Elegir un tambo desde la pantalla es lo mismo que elegirlo en el combo de arriba.
function elegirTambo(id) {
  if (id === tamboActual) return;
  const sel = document.getElementById('sel-tambo');
  sel.value = id;
  sel.onchange();
}

async function cambiarTambos(ruta, cuerpo, hecho, aviso = tamAviso) {
  aviso('Guardando…');
  try {
    const d = await usuMandar(ruta, cuerpo);
    pintarTambosAdmin(d);
    // La lista cambió: se vuelve a armar el combo y, si el tambo elegido ya no está, se cargan los datos del que quede.
    const antes = tamboActual;
    await cargarTambos();
    if (antes !== tamboActual) document.getElementById('sel-tambo').onchange();
    aviso(hecho);
    return d;
  } catch (e) {
    aviso('No se pudo: ' + e.message);
    return null;
  }
}

const darDeBaja = (t, aviso) => confirm(`Dar de baja «${t.nombre}»: deja de verse y de mandar avisos. No se borra nada y se puede reactivar. ¿Seguir?`)
  ? cambiarTambos('/api/tambos/baja', { tambo: t.id }, `«${t.nombre}» quedó de baja. Se reactiva desde «Tambos».`, aviso)
  : null;
const hacerPrincipal = (t, aviso) => confirm(`Hacer de «${t.nombre}» el tambo principal: las alertas, Vigilat, el Monitoreo IoT y la pantalla táctil pasan a ser de este tambo. ¿Seguir?`)
  ? cambiarTambos('/api/tambos/principal', { tambo: t.id }, `«${t.nombre}» es ahora el tambo principal.`, aviso)
  : null;
// Borrar no se deshace: se confirma escribiendo el nombre (el servidor lo vuelve a comparar).
const borrarTambo = (t, aviso) => {
  const nombre = prompt(`BORRAR «${t.nombre}» de esta instalación. No se puede deshacer; si solo querés dejar de verlo, está «Dar de baja». `
    + `DelPro no se toca y en el servidor queda una copia de su configuración.`
    + (t.usuarios ? ` Usuarios que lo tienen asignado y dejan de verlo: ${t.usuarios}.` : '')
    + `\n\nPara confirmar, escribí su nombre:`);
  return nombre === null ? null : cambiarTambos('/api/tambos/borrar', { tambo: t.id, nombre }, `«${t.nombre}» se borró.`, aviso);
};

const avisoDeConfiguracion = texto => { document.getElementById('cfg-baja-estado').textContent = texto; };
const tamboElegidoEnCfg = () => cfgTam.tambos.find(x => x.id === tamboActual);
document.getElementById('cfg-baja-btn').addEventListener('click', async () => {
  const t = tamboElegidoEnCfg();
  if (t?.puede_baja) await darDeBaja(t, avisoDeConfiguracion);
});
document.getElementById('cfg-principal-btn').addEventListener('click', async () => {
  const t = tamboElegidoEnCfg();
  if (t?.puede_principal) await hacerPrincipal(t, avisoDeConfiguracion);
});
document.getElementById('cfg-borrar-btn').addEventListener('click', async () => {
  const t = tamboElegidoEnCfg();
  if (t?.puede_borrar) await borrarTambo(t, avisoDeConfiguracion);
});

document.getElementById('cfg-tam-tabla').addEventListener('click', async ev => {
  const boton = ev.target.closest('[data-acc]');
  if (!boton) return;
  const t = cfgTam.tambos.find(x => x.id === boton.closest('[data-tambo]').dataset.tambo);
  const acc = boton.dataset.acc;
  if (acc === 'configurar') {
    elegirTambo(t.id);
    document.querySelector('#config-tabs [data-tab="general"]').click();
  } else if (acc === 'rebanos') {
    const rebanos = prompt(`Rebaño de «${t.nombre}» en DelPro (varios, separados por coma):`, t.rebanos.join(', '));
    if (rebanos !== null) await cambiarTambos('/api/tambos/rebanos', { tambo: t.id, rebanos }, `Rebaño de «${t.nombre}» cambiado.`);
  } else if (acc === 'baja') {
    await darDeBaja(t, tamAviso);
  } else if (acc === 'principal') {
    await hacerPrincipal(t, tamAviso);
  } else if (acc === 'borrar') {
    await borrarTambo(t, tamAviso);
  } else if (acc === 'reactivar') {
    await cambiarTambos('/api/tambos/reactivar', { tambo: t.id }, `«${t.nombre}» reactivado.`);
  }
});

document.getElementById('cfg-tam-form').addEventListener('submit', async ev => {
  ev.preventDefault();
  const form = ev.target;
  const v = id => document.getElementById(id).value.trim();
  const nombre = v('cfg-tam-nombre');
  const d = await cambiarTambos('/api/tambos/agregar', {
    nombre, rebanos: v('cfg-tam-rebanos'), sala: v('cfg-tam-sala'), ip: v('cfg-tam-ip'), puerto: v('cfg-tam-puerto'),
    usuario: v('cfg-tam-usuario'), contrasena: document.getElementById('cfg-tam-clave').value, base_datos: v('cfg-tam-base'),
  }, `Tambo «${nombre}» agregado. Con «Configurar» se le cargan los proveedores; en «Usuarios» se elige quién lo ve.`);
  if (d) form.reset();
});

// --- Agregar un tambo desde la carpeta de sus backups ---------------------------------------------------------------------
// La web deja el pedido y el panel de despliegue, que está abierto en el servidor, lo hace (`alta_web.py`). Mientras dura se
// vuelve a preguntar cada 3 segundos; si en el medio LactIA se reinicia, se sigue preguntando.
let alta = { carpetas: [], pedido: null, esperando: null, visto: null };
const altaEl = id => document.getElementById('cfg-alta-' + id);
const ALTA_EN_MARCHA = ['esperando', 'en_curso'];

async function cargarAlta() {
  clearTimeout(alta.esperando);
  let d;
  try { d = await pedirJSON('/api/tambos/alta'); }
  catch (e) {
    const marcha = ALTA_EN_MARCHA.includes(alta.pedido?.estado);
    altaEl('panel').textContent = marcha ? 'LactIA no contesta: puede estar reiniciándose. Vuelvo a probar…' : 'Error: ' + e.message;
    if (marcha) alta.esperando = setTimeout(cargarAlta, 3000);
    return;
  }
  pintarAlta(d);
  const p = d.pedido;
  // Recién terminado: el tambo entra en la lista y en el combo de arriba.
  if (p?.estado === 'listo' && alta.visto === p.id) {
    alta.visto = null;
    try { pintarTambosAdmin(await pedirJSON('/api/tambos/administrar')); await cargarTambos(); }
    catch (e) { tamAviso('Error: ' + e.message); }
  }
  if (ALTA_EN_MARCHA.includes(p?.estado)) alta.visto = p.id;
  if (ALTA_EN_MARCHA.includes(p?.estado) || (d.abierto && d.mirando)) alta.esperando = setTimeout(cargarAlta, 3000);
}

function pintarAlta(d) {
  // El panel tarda hasta un minuto en volver a mirar: la carpeta que se acaba de usar ya no se ofrece.
  if (d.pedido?.estado === 'listo') d.carpetas = d.carpetas.filter(c => c.carpeta !== d.pedido.datos?.carpeta);
  const enMarcha = ALTA_EN_MARCHA.includes(d.pedido?.estado);
  const cambio = JSON.stringify(d.carpetas) !== JSON.stringify(alta.carpetas);
  alta = { ...alta, carpetas: d.carpetas, pedido: d.pedido };
  const hay = d.carpetas.some(c => c.backup);
  altaEl('panel').innerHTML = !d.abierto
      ? 'El panel de despliegue no está abierto en el servidor. Abrí <b>iniciar_panel.bat</b> ahí, como Administrador, y tocá «Volver a mirar».'
    : d.solo_ver ? 'El panel del servidor tiene tildado «Solo ver»: destildalo en la pestaña «Base de datos».'
    : d.mirando && !d.carpetas.length ? 'Buscando carpetas de backups…'
    : !hay ? 'No hay ninguna carpeta con un backup completo que no tenga ya su tambo. Se buscan al lado de las de los otros tambos: '
        + 'poné la nueva ahí y esperá a que termine de bajar. Si es el primero, elegí su carpeta en el panel del servidor, con «Nuevo tambo…».'
    : !d.admin ? 'Ojo: el panel del servidor no está abierto como Administrador y puede no lograrlo.' : '';
  if (!enMarcha) altaEl('panel').innerHTML += ' <button type="button" class="secundario" data-alta="mirar">Volver a mirar</button>';
  altaEl('form').hidden = !d.abierto || d.solo_ver || !hay || enMarcha;
  if (cambio) {
    const antes = altaEl('carpeta').value;
    altaEl('carpeta').innerHTML = '<option value="">Elegí…</option>' + d.carpetas.map(c =>
      `<option value="${escHtml(c.carpeta)}" ${c.backup ? '' : 'disabled'}>${escHtml(c.carpeta.split(/[\\/]/).pop())}, ${
        c.backup ? 'backup del ' + escHtml(altaFecha(c.backup)) : escHtml(c.error || 'sin un backup completo')}</option>`).join('');
    altaEl('carpeta').value = antes;
    if (altaEl('carpeta').value !== antes) altaEl('carpeta').value = '';
  }
  pintarAvance(d.pedido);
}

function altaFecha(iso) {
  const f = new Date(iso);
  const dos = n => String(n).padStart(2, '0');
  return `${['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'][f.getDay()]} ${dos(f.getDate())}/${dos(f.getMonth() + 1)}/${f.getFullYear()} ${dos(f.getHours())}:${dos(f.getMinutes())}`;
}

function pintarAvance(p) {
  // Uno terminado hace más de una hora ya no es novedad.
  const viejo = p && !ALTA_EN_MARCHA.includes(p.estado) && Date.now() / 1000 - (p.cuando || 0) > 3600;
  if (!p || viejo) { altaEl('avance').innerHTML = ''; return; }
  const nombre = `«${escHtml(p.nombre || '')}»`;
  const boton = (extra, texto) => `<button type="button" class="secundario" data-alta="seguir" data-extra="${escHtml(JSON.stringify(extra))}">${escHtml(texto)}</button>`;
  const q = p.preguntas || {};
  const titulo = {
    esperando: `Esperando que el panel del servidor tome el pedido de ${nombre}…`,
    en_curso: `Creando ${nombre}. Puede tardar varios minutos; podés cerrar esta pantalla.`,
    listo: `${nombre} quedó andando con la base ${escHtml(p.base || '')}. Falta elegir quién lo ve, en «Usuarios».`
      + (p.acceso === false ? ' LactIA todavía no puede entrar a la base: mirá el detalle.' : ''),
    error: `No se pudo crear ${nombre}. El motivo está abajo; corregilo y volvé a intentar.`,
    cortado: `El panel del servidor se cerró mientras creaba ${nombre}. Abrilo y volvé a intentar.`,
    pregunta: q.rebano ? `La base de ${nombre} tiene varios rebaños. ¿Cuál es el de este tambo?`
      : `En el servidor ya hay una base con el nombre que le toca a ${nombre}. Si seguís, se borra y se reemplaza por la de este backup.`,
  }[p.estado] || '';
  const respuestas = p.estado !== 'pregunta' ? ''
    : q.rebano ? q.rebano.map(r => boton({ rebanos: String(r.rebano) }, `Rebaño ${r.rebano} (${r.animales} animales)`)).join(' ')
    : boton({ reemplazar: true }, 'Reemplazarla');
  const lineas = (p.lineas || []).filter(Boolean);
  altaEl('avance').innerHTML = `<p><b>${titulo}</b></p>${respuestas ? `<p>${respuestas}</p>` : ''}${lineas.length
    ? `<pre style="white-space:pre-wrap;max-height:220px;overflow:auto;font-size:12px;margin:8px 0 0">${escHtml(lineas.join('\n'))}</pre>` : ''}`;
  const pre = altaEl('avance').querySelector('pre');
  if (pre) pre.scrollTop = pre.scrollHeight;
}

// El tambo que ya se agregó con ese nombre pero sin backups: se completa en vez de crear otro.
const altaRepetido = () => {
  const nombre = altaEl('nombre').value.trim().toLowerCase();
  return nombre && cfgTam.tambos.find(t => t.nombre.toLowerCase() === nombre);
};

function altaNota() {
  const t = altaRepetido();
  altaEl('nota').textContent = t ? `«${t.nombre}» ya está agregado: se le pone la base de esta carpeta y se conserva lo demás que tenga configurado.` : '';
}

async function pedirAlta(datos) {
  altaEl('panel').textContent = 'Mandando el pedido…';
  try {
    await usuMandar('/api/tambos/alta', datos);
    alta.pedido = { estado: 'esperando' };
  } catch (e) {
    altaEl('panel').textContent = 'No se pudo: ' + e.message;
    return;
  }
  await cargarAlta();
}

altaEl('carpeta').addEventListener('change', () => {
  const c = alta.carpetas.find(x => x.carpeta === altaEl('carpeta').value);
  altaEl('nombre').value = c?.nombre || '';
  altaEl('sala').value = c?.sala || '';
  altaNota();
});
altaEl('nombre').addEventListener('input', altaNota);

altaEl('form').addEventListener('submit', async ev => {
  ev.preventDefault();
  const t = altaRepetido();
  if (t && !confirm(`«${t.nombre}» ya está agregado. Va a pasar a leer la base de esta carpeta, en lugar de la que tenga hoy, y LactIA se reinicia al terminar. ¿Seguir?`)) return;
  await pedirAlta({ carpeta: altaEl('carpeta').value, nombre: altaEl('nombre').value.trim(), sala: altaEl('sala').value,
    automatica: altaEl('auto').checked, completar: !!t });
});

document.getElementById('cfg-alta').addEventListener('click', async ev => {
  const boton = ev.target.closest('[data-alta]');
  if (!boton) return;
  if (boton.dataset.alta === 'mirar') await cargarAlta();
  else await pedirAlta({ ...alta.pedido.datos, ...JSON.parse(boton.dataset.extra) });
});
