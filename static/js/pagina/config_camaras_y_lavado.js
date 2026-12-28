// --- Cámaras: UN grabador (NVR) para hasta MAX_CAMARAS canales -------------
// Confirmado con el tambo (2026-09-06): un solo NVR para todas, no una URL
// completa por cámara -- la conexión (ip/puerto/usuario/contraseña +
// plantilla de link) se carga UNA vez, y cada cámara de la lista es sólo
// {nombre, canal}. El backend arma el link final por canal
// (configuracion_tambo.plantilla_camara) y a /api/rutina/camaras ya le llega
// listo para que el frontend solo le sume fecha/hora (ver construirLinkCamara
// más abajo, junto al resto de "Rutina de ordeño").
// Mismo patrón de "lista con filas que se agregan/sacan" que ya usa el editor
// de pasos de Modo televisor, pero UNA sola lista con UN solo "Guardar" (no
// hay nada por cámara que justifique guardarlas una por una). Todo vive en
// configuracion_tambo.py, vía el /api/configuracion que ya existe.
const MAX_CAMARAS = 16;
// Mismo texto que configuracion_tambo.NVR_PLANTILLA_DEFECTO -- se muestra acá
// como punto de partida editable cuando el tambo no puso una propia (ver
// cargarConfigCamaras). Si el default del backend cambia, actualizar acá.
const NVR_PLANTILLA_DEFECTO_FRONT =
  'rtsp://{USUARIO}:{CONTRASENA}@{IP}:{PUERTO}/cam/playback?channel={CANAL}&subtype=0&starttime={INICIO}&endtime={FIN}';
let camarasOriginal = null;

function filaCamara(cam) {
  return `<div class="cam-fila">
    <input type="text" class="cam-nombre" placeholder="Sector (ej: Sala de espera)"
           value="${escHtml(cam.nombre || '')}" style="flex:1 1 220px">
    <input type="number" class="cam-canal" placeholder="Canal" min="1" max="${MAX_CAMARAS}"
           value="${cam.canal ?? ''}" style="flex:0 0 90px">
    <button type="button" class="secundario cam-probar">Probar</button>
    <button type="button" class="secundario cam-quitar" >Quitar</button>
  </div>`;
}

function camarasValores() {
  return [...document.querySelectorAll('#cam-lista .cam-fila')].map(f => ({
    nombre: f.querySelector('.cam-nombre').value.trim(),
    canal: f.querySelector('.cam-canal').value === '' ? null : Number(f.querySelector('.cam-canal').value),
  })).filter(c => c.nombre || c.canal !== null);   // una fila totalmente vacía no cuenta como cámara
}

// Los datos del NVR entran en la misma comparación de "¿cambió algo?" que las
// cámaras: un solo botón "Guardar" para todo el bloque. La contraseña no se
// recarga nunca (mismo criterio que cfg-contrasena), así que lo que importa
// para detectar cambios es si el campo TIENE algo tipeado, no su valor.
function nvrCamposCamaras() {
  return {
    nvr_ip: document.getElementById('cam-nvr-ip').value.trim(),
    nvr_puerto: document.getElementById('cam-nvr-puerto').value,
    nvr_usuario: document.getElementById('cam-nvr-usuario').value.trim(),
    nvr_plantilla: document.getElementById('cam-nvr-plantilla').value.trim(),
    camara_seg_antes: document.getElementById('cam-nvr-seg-antes').value,
    camara_seg_despues: document.getElementById('cam-nvr-seg-despues').value,
  };
}

function snapshotCamaras() {
  return JSON.stringify({
    ...nvrCamposCamaras(),
    nvr_contrasena_tocada: !!document.getElementById('cam-nvr-contrasena').value,
    camaras: camarasValores(),
  });
}

function marcarCamarasCambiadas() {
  const sinCambios = camarasOriginal === null || snapshotCamaras() === camarasOriginal;
  document.getElementById('cam-guardar').disabled = sinCambios;
  document.querySelectorAll('#cam-lista .cam-probar').forEach(b => {
    b.disabled = !sinCambios;     // se prueba con lo guardado: la contraseña no vuelve nunca a esta pantalla
    b.title = sinCambios ? 'Ver la grabación de esta cámara' : 'Guardá los cambios para probar';
  });
}

// El momento a probar: el elegido o, vacío, uno reciente cuya ventana completa ya esté grabada.
function momentoDePruebaCamara() {
  const elegido = document.getElementById('cam-probar-momento').value;
  return elegido ? new Date(elegido) : new Date(Date.now() - Math.max(600, camaraSegDespues + 120) * 1000);
}

async function probarCamara(fila) {
  const estado = document.getElementById('cam-estado');
  const i = [...document.querySelectorAll('#cam-lista .cam-fila')].indexOf(fila);
  estado.textContent = '';
  await cargarRutinaCamaras();    // los mismos enlaces y márgenes que usa «Rutina de ordeño»
  const cam = rutinaCamaras[i];
  if (!cam || !cam.url) {
    estado.textContent = 'No se puede probar: falta la dirección IP del grabador o el canal de esta cámara.';
    return;
  }
  mostrarVideoCamara(cam.nombre || 'Cámara ' + (i + 1), cam.url, momentoDePruebaCamara().toISOString());
}

function actualizarCupoCamaras() {
  const cant = document.querySelectorAll('#cam-lista .cam-fila').length;
  document.getElementById('cam-agregar').disabled = cant >= MAX_CAMARAS;
  document.getElementById('cam-cupo').textContent = `${cant}/${MAX_CAMARAS} cámaras`;
}

function ligarFilaCamara(fila) {
  fila.querySelector('.cam-probar').addEventListener('click', () => probarCamara(fila));
  fila.querySelector('.cam-quitar').addEventListener('click', () => {
    fila.remove();
    if (!document.querySelector('#cam-lista .cam-fila')) {
      document.getElementById('cam-lista').innerHTML =
        '<span class="aviso">Sin cámaras configuradas todavía.</span>';
    }
    actualizarCupoCamaras();
    marcarCamarasCambiadas();
  });
  // El resto de los inputs (nombre/canal) se detectan por delegación, ver el
  // listener 'input' de #config-camaras-card más abajo -- no hace falta
  // ligarlos acá uno por uno.
}

function pintarCamaras(camaras) {
  const cont = document.getElementById('cam-lista');
  cont.innerHTML = camaras.length ? camaras.map(filaCamara).join('')
    : '<span class="aviso">Sin cámaras configuradas todavía.</span>';
  cont.querySelectorAll('.cam-fila').forEach(ligarFilaCamara);
  actualizarCupoCamaras();
}

document.getElementById('cam-agregar').addEventListener('click', () => {
  const cont = document.getElementById('cam-lista');
  if (!cont.querySelector('.cam-fila')) cont.innerHTML = '';
  cont.insertAdjacentHTML('beforeend', filaCamara({ nombre: '', canal: null }));
  ligarFilaCamara(cont.querySelector('.cam-fila:last-child'));
  actualizarCupoCamaras();
  marcarCamarasCambiadas();
});

document.getElementById('config-camaras-card').addEventListener('input', marcarCamarasCambiadas);

async function cargarConfigCamaras() {
  const estado = document.getElementById('cam-estado');
  try {
    const d = await pedirJSON('/api/configuracion?tambo=' + encodeURIComponent(tamboActual));
    const cfg = d.config;
    document.getElementById('cam-nvr-ip').value = cfg.nvr_ip || '';
    document.getElementById('cam-nvr-puerto').value = cfg.nvr_puerto || '';
    document.getElementById('cam-nvr-usuario').value = cfg.nvr_usuario || '';
    document.getElementById('cam-nvr-contrasena').value = '';
    document.getElementById('cam-nvr-contrasena-nota').textContent = cfg.nvr_contrasena_configurada
      ? 'Ya hay una contraseña guardada: dejá el campo vacío para conservarla.'
      : 'Sin contraseña guardada todavía.';
    document.getElementById('cam-nvr-plantilla').value = cfg.nvr_plantilla || NVR_PLANTILLA_DEFECTO_FRONT;
    document.getElementById('cam-nvr-seg-antes').value = cfg.camara_seg_antes ?? '';
    document.getElementById('cam-nvr-seg-despues').value = cfg.camara_seg_despues ?? '';
    pintarCamaras(cfg.camaras || []);
    camarasOriginal = snapshotCamaras();
    marcarCamarasCambiadas();
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

document.getElementById('cam-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('cam-estado');
  estado.textContent = 'Guardando…';
  const datos = { ...nvrCamposCamaras(), camaras: camarasValores() };
  const contrasena = document.getElementById('cam-nvr-contrasena').value;
  if (contrasena) datos.nvr_contrasena = contrasena;
  try {
    await pedirJSON('/api/configuracion?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(datos),
    });
    await cargarConfigCamaras();   // recarga: refleja contrasena_configurada y la plantilla efectiva
    estado.textContent = 'Guardado.';
  } catch (e) {
    estado.textContent = 'Error al guardar: ' + e.message;
  }
});

// --- Etapas del lavado automático (hasta 3, cada una con relés + duración) --
let lavadoAutoReles = [];
let lavadoAutoEtapas = [];   // siempre 3 posiciones en memoria; se manda solo las que tienen relés
let lavadoAutoOriginal = '';

async function cargarLavadoAuto() {
  const estado = document.getElementById('config-lavado-auto-estado');
  estado.textContent = 'Cargando…';
  try {
    const d = await pedirJSON('/api/lavado_automatico/programa');
    lavadoAutoReles = d.reles_disponibles || [];
    const guardadas = d.etapas || [];
    lavadoAutoEtapas = [0, 1, 2].map(i => ({
      reles: (guardadas[i] || {}).reles ? [...guardadas[i].reles] : [],
      duracion_s: guardadas[i] ? String(guardadas[i].duracion_s) : '',
    }));
    lavadoAutoOriginal = JSON.stringify(lavadoAutoEtapas);
    pintarLavadoAuto();
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function pintarLavadoAuto() {
  const cont = document.getElementById('config-lavado-auto-etapas');
  cont.innerHTML = lavadoAutoEtapas.map((etapa, i) => `
    <div class="cfg-bloque">
      <h3>Etapa ${i + 1}</h3>
      <div style="display:flex;flex-wrap:wrap;gap:14px;margin-bottom:10px">
        ${lavadoAutoReles.map(r => `
          <label style="display:flex;align-items:center;gap:6px;cursor:pointer">
            <input type="checkbox" data-etapa="${i}" data-rele="${escHtml(r.clave)}"
              ${etapa.reles.includes(r.clave) ? 'checked' : ''}>
            ${escHtml(r.nombre)}
          </label>`).join('')}
      </div>
      <label>Duración (segundos):
        <input type="number" min="1" step="1" data-etapa-duracion="${i}" value="${escHtml(etapa.duracion_s)}"
          placeholder="sin definir" style="width:110px;padding:6px;margin-left:8px">
      </label>
    </div>`).join('');
  const cambiado = JSON.stringify(lavadoAutoEtapas) !== lavadoAutoOriginal;
  document.getElementById('config-lavado-auto-guardar').disabled = !cambiado;
}

document.getElementById('config-lavado-auto-etapas').addEventListener('change', ev => {
  if (ev.target.dataset.etapa !== undefined) {
    const etapa = lavadoAutoEtapas[Number(ev.target.dataset.etapa)];
    const rele = ev.target.dataset.rele;
    etapa.reles = ev.target.checked
      ? [...new Set([...etapa.reles, rele])]
      : etapa.reles.filter(r => r !== rele);
  } else if (ev.target.dataset.etapaDuracion !== undefined) {
    lavadoAutoEtapas[Number(ev.target.dataset.etapaDuracion)].duracion_s = ev.target.value;
  } else {
    return;
  }
  const cambiado = JSON.stringify(lavadoAutoEtapas) !== lavadoAutoOriginal;
  document.getElementById('config-lavado-auto-guardar').disabled = !cambiado;
});

document.getElementById('config-lavado-auto-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-lavado-auto-estado');
  const enUso = lavadoAutoEtapas.filter(e => e.reles.length > 0);
  const sinDuracion = enUso.filter(e => !Number(e.duracion_s) || Number(e.duracion_s) <= 0);
  if (sinDuracion.length) {
    estado.textContent = 'Falta la duración de ' + sinDuracion.length + ' etapa(s) con relés elegidos.';
    return;
  }
  estado.textContent = 'Guardando…';
  try {
    await pedirJSON('/api/lavado_automatico/programa', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ etapas: enUso.map(e => ({ reles: e.reles, duracion_s: Number(e.duracion_s) })) }),
    });
    lavadoAutoOriginal = JSON.stringify(lavadoAutoEtapas);
    pintarLavadoAuto();
    estado.textContent = 'Guardado.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

// Estado real de las dos planillas. Lo importante no es repetir la ruta que el
// tambo escribió, es decir QUÉ ARCHIVOS SE ESTÁN LEYENDO: una ruta con un error
// de tipeo cae en silencio a los archivos de al lado de la app, y sin verlo uno
// cree que está usando la carpeta nueva. Y si hay datos inventados en juego
// —precios estimados— se avisa acá, que es donde se cargan.
function pintarEstadoArchivos(d) {
  const a = d.archivos || {};
  const rojo = t => `<b style="color:var(--critical)">${t}</b>`;

  const t = a.toros || {}, g = d.genetica || {};
  let ht = [];
  if (t.configurada && !t.existe) ht.push(rojo('La ruta que pusiste no existe.'));
  ht.push(t.archivos && t.archivos.length
    ? `Leyendo: <b>${t.archivos.map(escHtml).join(' + ')}</b>`
    : rojo('No se encontró ningún catálogo de toros.'));
  if (g.error) ht.push(rojo('' + escHtml(g.error)));
  else if (g.toros != null) ht.push(`${g.toros} toros, ${g.con_riesgo} con datos de salud`);
  document.getElementById('cfg-estado-toros').innerHTML = ht.join('<br>');

  const p = a.precios || {}, pr = d.precios || {};
  let hp = [];
  if (p.configurada && !p.existe) hp.push(rojo('La ruta que pusiste no existe.'));
  hp.push(p.archivo ? `Leyendo: <b>${escHtml(p.archivo)}</b>`
                    : rojo('No se encontró la planilla de precios.'));
  if (pr.error) hp.push(rojo('' + escHtml(pr.error)));
  else {
    if (pr.insumos != null) hp.push(`${pr.insumos} insumos con precio`);
    // Sin el precio de la leche hay costo en pesos pero no litros libres, y eso
    // hay que decirlo acá y no dejar que la pantalla de Alimentación aparezca
    // vacía sin explicación.
    hp.push(pr.precio_litro
      ? `leche $${Number(pr.precio_litro).toLocaleString('es-AR', {maximumFractionDigits: 2})}/litro` +
        (pr.leche_via === 'configuracion' ? ' (la de Configuración)' : '')
      : rojo('falta el precio de la leche: sin él no hay litros libres'));
    if (pr.tipo_cambio) hp.push(`TC $${Number(pr.tipo_cambio).toLocaleString('es-AR')}`);
    if (pr.aviso_estimado) hp.push(rojo('' + escHtml(pr.aviso_estimado)));
  }
  document.getElementById('cfg-estado-precios').innerHTML = hp.join('<br>');
}

async function _actualizarPuestosConfig(mostrar) {
  const cont = document.getElementById('config-puestos-cont');
  cont.hidden = !mostrar;
  if (!mostrar) return;
  try {
    const d = await pedirJSON('/api/sala/config?tambo=' + encodeURIComponent(tamboActual));
    document.getElementById('cfg-lados').value = d.lados || '';
    document.getElementById('cfg-puestos-por-lado').value = d.puestos_por_lado || '';
    document.getElementById('cfg-ventana-vivo').value = d.ventana_vivo_min || '';
  } catch (e) { /* todavía no es convencional del lado del backend: se completa al guardar */ }
}

document.getElementById('cfg-sala').addEventListener('change', (e) => {
  _actualizarPuestosConfig(e.target.value === 'convencional');
});

document.getElementById('cfg-bases-ver').addEventListener('click', async () => {
  const nota = document.getElementById('config-bases-nota');
  const lista = document.getElementById('cfg-bases-lista');
  nota.textContent = 'Consultando el servidor…';
  try {
    const d = await pedirJSON('/api/configuracion/bases?tambo=' + encodeURIComponent(tamboActual));
    lista.innerHTML = d.bases.map(b => `<option value="${escHtml(b)}">`).join('');
    nota.innerHTML = `Bases que este usuario puede abrir: <b>${d.bases.map(escHtml).join(', ') || '(ninguna)'}</b>. `
      + `Tocá el campo "Base de datos" para elegir una. En uso ahora: <b>${escHtml(d.actual || '?')}</b>.`;
  } catch (e) {
    nota.textContent = e.message;
  }
});

document.getElementById('cfg-sistema-alimentacion').addEventListener('change', mostrarMixerOne);
document.getElementById('cfg-usina-lactea').addEventListener('change', mostrarLaser);
document.getElementById('cfg-caudalimetro').addEventListener('change', mostrarMilky);

// «Probar» del caudalímetro y de la usina: con lo escrito en la pantalla, sin guardarlo. Una contraseña vacía es la guardada.
const PRUEBAS_LECHE = {
  caudalimetro: { caudalimetro: 'cfg-caudalimetro', milky_usuario: 'cfg-milky-usuario', milky_contrasena: 'cfg-milky-contrasena' },
  usina: { usina_lactea: 'cfg-usina-lactea', laser_usuario: 'cfg-laser-usuario', laser_contrasena: 'cfg-laser-contrasena',
           laser_tambo: 'cfg-laser-tambo' },
};
const pruebaLecheNro = { caudalimetro: 0, usina: 0 };
async function probarLeche(sector) {
  const boton = document.getElementById('cfg-probar-' + sector), salida = document.getElementById('cfg-prueba-' + sector);
  const datos = Object.fromEntries(Object.entries(PRUEBAS_LECHE[sector])
    .map(([campo, id]) => [campo, campo.endsWith('_contrasena') ? document.getElementById(id).value || null
                                                               : document.getElementById(id).value.trim() || null]));
  const tambo = tamboActual, nro = ++pruebaLecheNro[sector];
  const vigente = () => tambo === tamboActual && nro === pruebaLecheNro[sector];   // no cambió el tambo ni lo escrito
  boton.disabled = true;
  salida.textContent = 'Probando…';
  try {
    const d = await pedirJSON(`/api/configuracion/probar/${sector}?tambo=` + encodeURIComponent(tambo), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos),
    });
    if (vigente()) salida.textContent = (d.ok ? '' : 'No anduvo. ') + d.texto;
  } catch (e) {
    if (vigente()) salida.textContent = 'No anduvo. ' + e.message;
  } finally {
    boton.disabled = false;
  }
}
for (const [sector, campos] of Object.entries(PRUEBAS_LECHE)) {
  document.getElementById('cfg-probar-' + sector).addEventListener('click', () => probarLeche(sector));
  for (const id of Object.values(campos)) {
    document.getElementById(id).addEventListener('input', () => {     // el resultado de antes ya no es de lo que se ve
      pruebaLecheNro[sector]++;
      document.getElementById('cfg-prueba-' + sector).textContent = '';
    });
  }
}
document.getElementById('cfg-mixerone-ver').addEventListener('click', async () => {
  const boton = document.getElementById('cfg-mixerone-ver');
  const lista = document.getElementById('config-mixerone-lista');
  // Usa lo GUARDADO: con un usuario o una contraseña recién escritos mostraría los tambos de la cuenta anterior.
  if (document.getElementById('cfg-mixerone-contrasena').value
      || document.getElementById('cfg-mixerone-usuario').value.trim() !== mixeroneUsuarioGuardado) {
    lista.textContent = 'Cambiaste el usuario o la contraseña: guardá primero (botón «Guardar configuración») y volvé a tocar.';
    return;
  }
  const tambo = tamboActual;
  boton.disabled = true;
  lista.textContent = 'Entrando a MixerOne…';
  try {
    const d = await pedirJSON('/api/configuracion/mixerone/establecimientos?tambo=' + encodeURIComponent(tambo));
    if (tambo !== tamboActual) return;        // mientras contestaba se cambió de tambo
    lista.innerHTML = d.establecimientos.length
      ? 'Tambos de esta cuenta, tocá el de acá: ' + d.establecimientos.map(e =>
          `<button type="button" class="secundario" data-id="${escHtml(e.id)}">${escHtml(e.id)}, ${escHtml(e.nombre)}</button>`).join(' ')
      : 'La cuenta no tiene ningún establecimiento.';
  } catch (e) {
    if (tambo === tamboActual) lista.textContent = e.message;
  } finally {
    boton.disabled = false;
  }
});
document.getElementById('config-mixerone-lista').addEventListener('click', ev => {
  const elegido = ev.target.closest('button[data-id]');
  if (!elegido) return;
  document.getElementById('cfg-mixerone-cliente').value = elegido.dataset.id;
  document.getElementById('config-mixerone-lista').innerHTML =
    `Elegiste <b>${escHtml(elegido.textContent)}</b>. Falta guardar (botón «Guardar configuración»).`;
});

document.getElementById('config-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-estado');
  const numOrNull = v => (v === '' || v == null) ? null : Number(v);
  const datos = {
    nombre: document.getElementById('cfg-nombre').value.trim() || null,
    ip: document.getElementById('cfg-ip').value.trim() || null,
    puerto: numOrNull(document.getElementById('cfg-puerto').value),
    usuario: document.getElementById('cfg-usuario').value.trim() || null,
    base_datos: document.getElementById('cfg-base').value.trim() || null,
    contrasena: document.getElementById('cfg-contrasena').value || null,
    tiene_bcs: document.getElementById('cfg-tiene-bcs').checked,
    tiene_podal: document.getElementById('cfg-tiene-podal').checked,
    sistema_actividad: document.getElementById('cfg-sistema-actividad').value,
    caudalimetro: document.getElementById('cfg-caudalimetro').value,
    milky_usuario: document.getElementById('cfg-milky-usuario').value.trim() || null,
    milky_contrasena: document.getElementById('cfg-milky-contrasena').value || null,
    usina_lactea: document.getElementById('cfg-usina-lactea').value,
    laser_usuario: document.getElementById('cfg-laser-usuario').value.trim() || null,
    laser_contrasena: document.getElementById('cfg-laser-contrasena').value || null,
    laser_tambo: document.getElementById('cfg-laser-tambo').value.trim() || null,
    precio_leche: document.getElementById('cfg-precio-leche').value.trim() || null,
    precio_leche_origen: document.getElementById('cfg-precio-leche').value.trim() ? (cotizOrigen.leche || null) : null,
    tipo_cambio: document.getElementById('cfg-tipo-cambio').value.trim() || null,
    tipo_cambio_origen: document.getElementById('cfg-tipo-cambio').value.trim() ? (cotizOrigen.dolar || null) : null,
    sistema_alimentacion: document.getElementById('cfg-sistema-alimentacion').value || null,
    mixerone_usuario: document.getElementById('cfg-mixerone-usuario').value.trim() || null,
    mixerone_contrasena: document.getElementById('cfg-mixerone-contrasena').value || null,
    mixerone_cliente: document.getElementById('cfg-mixerone-cliente').value.trim() || null,
    solidos_fuente: document.getElementById('cfg-solidos-fuente').value || 'control',
    solidos_grasa: document.getElementById('cfg-solidos-grasa').value.trim() || null,
    solidos_proteina: document.getElementById('cfg-solidos-proteina').value.trim() || null,
    solidos_lactosa: document.getElementById('cfg-solidos-lactosa').value.trim() || null,
    sala: document.getElementById('cfg-sala').value || null,
    personas: numOrNull(document.getElementById('cfg-personas').value),
    arreo_min: numOrNull(document.getElementById('cfg-arreo').value),
    ordenos_dia: numOrNull(document.getElementById('cfg-ordenos-dia').value),
    hora_cambio_dia: numOrNull(document.getElementById('cfg-hora-cambio-dia').value),
    top_atencion: numOrNull(document.getElementById('cfg-top-atencion').value),
    ruta_toros: document.getElementById('cfg-ruta-toros').value.trim() || null,
    ruta_precios: document.getElementById('cfg-ruta-precios').value.trim() || null,
  };
  const preciosMixer = document.getElementById('cfg-mixerone-precios').value;
  if (preciosMixer !== mixeronePreciosEnUso) datos.precios_mixerone = preciosMixer;
  // Lo que este usuario no puede cambiar quedó deshabilitado (ver cargarConfiguracion): no se manda.
  (document.querySelectorAll?.('#config-general-card [data-origen]:disabled') || []).forEach(e => { delete datos[e.dataset.origen]; });
  estado.textContent = 'Guardando…';
  const postJSON = (url, body) => pedirJSON(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  try {
    await postJSON('/api/configuracion?tambo=' + encodeURIComponent(tamboActual), datos);
    // Lo que Alimentación ya tenía cargado se calculó con la configuración anterior (de dónde salen grasa, proteína y
    // lactosa, los precios, la cuenta del mixer): se vuelve a pedir al volver.
    cvDatos = cvMixer = llDatos = chDatos = null;
    [cvReintento, llReintento, chReintento].forEach(clearTimeout);
    tmDatos = opDatos = evDatos = null;
    // Se manda si la sección de puestos está VISIBLE (la sala es convencional
    // ya sea por tambos.py o por el override recién guardado arriba), no solo
    // cuando se tocó el combo "Tipo de sala" — si no, un tambo que ya es
    // convencional por defecto (San José) nunca guardaría sus puestos.
    // El pedido va DESPUÉS de esperar el de arriba (no en paralelo) porque
    // _no_es_sala_convencional en app.py necesita el override ya guardado.
    if (!document.getElementById('config-puestos-cont').hidden) {
      const puestos = {
        lados: numOrNull(document.getElementById('cfg-lados').value),
        puestos_por_lado: numOrNull(document.getElementById('cfg-puestos-por-lado').value),
        ventana_vivo_min: numOrNull(document.getElementById('cfg-ventana-vivo').value),
      };
      const limpio = Object.fromEntries(Object.entries(puestos).filter(([, v]) => v != null));
      if (Object.keys(limpio).length) {
        await postJSON('/api/sala/config?tambo=' + encodeURIComponent(tamboActual), limpio);
      }
    }
    estado.textContent = 'Guardado.';
    paginasCargadas.delete('configuracion');
    paginasCargadas.delete('entregas');     // la usina o su cuenta pueden haber cambiado
    await cargarConfiguracion();
    // El tipo de sala / puestos pueden haber cambiado: refresca el listado
    // de tambos (cambia "puestos" en el selector) sin recargar toda la página.
    cargarTambos();
  } catch (e) {
    estado.textContent = 'Error al guardar: ' + e.message;
  }
});

document.querySelectorAll('.nav-item').forEach(el =>
  el.addEventListener('click', () => irAPagina(el.dataset.pagina)));

