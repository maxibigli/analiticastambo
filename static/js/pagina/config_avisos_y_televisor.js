// --- Números de WhatsApp autorizados a preguntarle a la IA -----------------
// Lista simple (sin versionado, a diferencia del check-list): se edita una
// copia en memoria y se guarda entera, mismo patrón de edición que la tabla
// de arriba, pero cada número queda atado a un tambo fijo (ver whatsapp_ia.py).
let iaWaItems = [];
let iaWaOriginal = '';

async function cargarWhatsappIa() {
  const estado = document.getElementById('config-ia-whatsapp-estado');
  estado.textContent = 'Cargando…';
  try {
    const d = await pedirJSON('/api/whatsapp_ia/autorizados');
    iaWaItems = (d.autorizados || []).map(i => ({ numero: i.numero, nombre: i.nombre, tambo: i.tambo }));
    iaWaOriginal = JSON.stringify(iaWaItems);
    pintarWhatsappIa();
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function pintarWhatsappIa() {
  const t = document.getElementById('config-ia-whatsapp-tabla');
  const opcionesTambo = Object.values(tambosInfo);
  t.innerHTML = `
    <thead><tr><th style="width:190px">Número (con código de país, sin espacios)</th>
      <th>Nombre</th><th style="width:200px">Tambo</th><th style="width:50px"></th></tr></thead>
    <tbody>${iaWaItems.map((it, k) => `<tr>
      <td><input data-campo="numero" data-k="${k}" value="${escHtml(it.numero)}"
          placeholder="+5491122334455" style="width:100%;padding:6px"></td>
      <td><input data-campo="nombre" data-k="${k}" value="${escHtml(it.nombre)}"
          placeholder="(opcional)" style="width:100%;padding:6px"></td>
      <td><select data-campo="tambo" data-k="${k}" style="width:100%;padding:6px">
        ${opcionesTambo.map(op => `<option value="${op.id}"${it.tambo === op.id ? ' selected' : ''}>
          ${escHtml(op.nombre)}</option>`).join('')}
      </select></td>
      <td><button class="secundario" data-quitar="${k}" title="Sacar">✕</button></td></tr>`).join('')}
    </tbody>` + (iaWaItems.length ? '' : '<tfoot><tr><td colspan="4" class="aviso">Nadie autorizado todavía.</td></tr></tfoot>');
  const cambiado = JSON.stringify(iaWaItems) !== iaWaOriginal;
  document.getElementById('config-ia-whatsapp-guardar').disabled = !cambiado;
}

document.getElementById('config-ia-whatsapp-tabla').addEventListener('input', ev => {
  const campo = ev.target.dataset.campo;
  if (!campo) return;
  iaWaItems[Number(ev.target.dataset.k)][campo] = ev.target.value;
  const cambiado = JSON.stringify(iaWaItems) !== iaWaOriginal;
  document.getElementById('config-ia-whatsapp-guardar').disabled = !cambiado;
});

document.getElementById('config-ia-whatsapp-tabla').addEventListener('click', ev => {
  const quitar = ev.target.closest('[data-quitar]');
  if (quitar) {
    iaWaItems.splice(Number(quitar.dataset.quitar), 1);
    pintarWhatsappIa();
  }
});

document.getElementById('config-ia-whatsapp-agregar').addEventListener('click', () => {
  iaWaItems.push({ numero: '', nombre: '', tambo: tamboActual });
  pintarWhatsappIa();
  const inputs = document.querySelectorAll('#config-ia-whatsapp-tabla input[data-campo="numero"]');
  if (inputs.length) inputs[inputs.length - 1].focus();
});

document.getElementById('config-ia-whatsapp-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-ia-whatsapp-estado');
  const vacios = iaWaItems.filter(i => !(i.numero || '').trim());
  if (vacios.length) {
    estado.textContent = 'Hay ' + vacios.length + ' número(s) sin completar: completalos o sacalos.';
    return;
  }
  estado.textContent = 'Guardando…';
  try {
    await pedirJSON('/api/whatsapp_ia/autorizados', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ autorizados: iaWaItems }),
    });
    iaWaOriginal = JSON.stringify(iaWaItems);
    pintarWhatsappIa();
    estado.textContent = '✔ Guardado.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

// --- Direccion IP/puerto del gateway M300 -----------------------------------
async function cargarConexionIot() {
  const estado = document.getElementById('config-iot-conexion-estado');
  try {
    const d = await pedirJSON('/api/iot/conexion');
    document.getElementById('config-iot-conexion-host').value = d.host || '';
    document.getElementById('config-iot-conexion-port').value = d.port || '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

document.getElementById('config-iot-conexion-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-iot-conexion-estado');
  const host = document.getElementById('config-iot-conexion-host').value.trim();
  const port = document.getElementById('config-iot-conexion-port').value;
  estado.textContent = 'Guardando…';
  try {
    await pedirJSON('/api/iot/conexion', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ host, port }),
    });
    estado.textContent = '✔ Guardado (reiniciá iot_lavado.py para aplicarlo).';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

// --- Nombres de las entradas/salidas del gateway IoT (M300) -----------------
// Lista de 16 canales FIJOS (no se agregan ni se sacan filas, a diferencia de
// la tabla de arriba): se edita {clave: nombre} directo, sin array intermedio.
let canalesGatewayTodos = [];
let canalesGatewayActual = {};
let canalesGatewayOriginal = '';

// --- ⚙ Configuración › 📺 Modo televisor ----------------------------------
// La dirección con el token se muestra para copiarla al televisor. Rotarla
// invalida la pantalla que estuviera andando, así que se pide confirmación.
let tvOriginal = null;

async function cargarConfigTv() {
  const estado = document.getElementById('tv-estado');
  try {
    const d = await pedirJSON('/api/tv/config?tambo=' + encodeURIComponent(tamboActual));
    document.getElementById('tv-url').value = d.url || '';
    document.getElementById('tv-segundos').value = d.segundos ?? '';
    const activas = d.vistas_activas || [];
    document.getElementById('tv-vistas').innerHTML = (d.vistas || []).map(v =>
      `<label class="aviso" style="display:flex;align-items:center;gap:6px">
         <input type="checkbox" class="tv-vista" value="${v.clave}"
                ${activas.includes(v.clave) ? 'checked' : ''}> ${v.label}
       </label>`).join('');
    tvOriginal = JSON.stringify(tvValores());
    document.getElementById('tv-guardar').disabled = true;
    estado.textContent = '';
    castAppId = d.cast_app_id || null;
    pintarCanalesCast(d.vistas);
    pintarSecciones(d.secciones || [], d.vistas || []);
    actualizarBotonCast();
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function tvValores() {
  const s = document.getElementById('tv-segundos').value;
  return {
    segundos: s === '' ? null : Number(s),
    vistas: [...document.querySelectorAll('.tv-vista:checked')].map(c => c.value),
  };
}

document.getElementById('config-tv-card').addEventListener('input', () => {
  if (tvOriginal === null) return;
  document.getElementById('tv-guardar').disabled =
    JSON.stringify(tvValores()) === tvOriginal;
});

document.getElementById('tv-copiar').addEventListener('click', () => {
  const inp = document.getElementById('tv-url');
  inp.select();
  // `execCommand` de respaldo: el portapapeles moderno sólo funciona en
  // contextos seguros, y el tambo entra por HTTP en la red local.
  navigator.clipboard?.writeText(inp.value).catch(() => document.execCommand('copy'));
  document.getElementById('tv-estado').textContent = 'Dirección copiada.';
});

document.getElementById('tv-abrir').addEventListener('click', () => {
  window.open(document.getElementById('tv-url').value, '_blank');
});

// --- Transmitir a Chromecast, por sector --------------------------------
// El SDK avisa por acá cuando terminó de cargar (puede tardar más que
// cargarConfigTv, así que los dos lados se avisan solos con esta variable en
// vez de asumir un orden). `castAppId` sale de `pantalla_tv.CAST_APP_ID`: en
// null (todavía no se registró ninguna aplicación en la consola de Google
// Cast) el bloque se queda oculto.
//
// UNA SOLA aplicación registrada, no cinco. El motivo no es de costo (el
// registro es una vez por cuenta, no por app) sino de mantenimiento: el
// receiver que registra la consola de Google Cast apunta a una URL FIJA, y
// esa URL sólo puede llevar el token vigente — cada vez que se rota el
// token (⚙ Configuración lo ofrece explícitamente) TODAS las apps
// registradas con ese token quedarían mudas hasta volver a registrarlas a
// mano. En vez de eso, los 5 sectores (`pantalla_tv.VISTAS`, vía
// `/api/tv/config`) se transmiten con la MISMA app ya cargada: el botón le
// manda un MENSAJE por un namespace de Cast al receiver que ya está
// corriendo (ver el listener en tv.html), y éste fija el sector sin
// recargar la página ni depender de qué URL quedó registrada.
const CAST_NS = 'urn:x-cast:com.analiticastambo.tv';
let castAppId = null;
let castSdkListo = false;
let castContextoListo = false;

window['__onGCastApiAvailable'] = function (disponible) {
  castSdkListo = !!disponible;
  actualizarBotonCast();
};

// `castSdkListo` avisa que Chrome detectó el componente de Cast, pero el
// script es `async` -- puede haber una carrera donde ese aviso llegue antes
// de que `window.cast` (el objeto que arma el propio script) ya exista.
// Por eso esta función SIEMPRE vuelve a chequear `window.cast` posta, no
// confía solo en la bandera.
function castListo() {
  return !!(window.cast && window.cast.framework);
}

function actualizarBotonCast() {
  const bloque = document.getElementById('tv-cast-bloque');
  const bloqueSecciones = document.getElementById('tv-secciones-bloque');
  if (!bloque) return;
  if (!castSdkListo || !castAppId) {
    bloque.hidden = true;
    if (bloqueSecciones) bloqueSecciones.hidden = true;
    return;
  }
  if (!castListo()) {
    // `disponible` ya llegó pero `window.cast` todavía no -- es la carrera
    // de arriba. Reintenta solo, no se pierde el aviso.
    bloque.hidden = true;
    if (bloqueSecciones) bloqueSecciones.hidden = true;
    setTimeout(actualizarBotonCast, 300);
    return;
  }
  if (!castContextoListo) {
    cast.framework.CastContext.getInstance().setOptions({
      receiverApplicationId: castAppId,
      autoJoinPolicy: chrome.cast.AutoJoinPolicy.ORIGIN_SCOPED,
    });
    castContextoListo = true;
  }
  bloque.hidden = false;
  if (bloqueSecciones) bloqueSecciones.hidden = false;
}

// Un botón por sector + "Rotación completa" (clave vacía = el receiver
// vuelve a rotar solo, comportamiento de siempre). `vistas` viene de
// `/api/tv/config` con las 5 CLAVES REALES (`pantalla_tv.VISTAS`), no de
// las tildadas para la rotación: un sector que hoy no rota en la pantalla
// principal igual se puede transmitir fijo a otra.
function pintarCanalesCast(vistas) {
  const cont = document.getElementById('tv-canales');
  if (!cont) return;
  const opciones = [{ clave: '', label: '🔁 Rotación completa' }, ...(vistas || [])];
  cont.innerHTML = opciones.map(v =>
    `<button class="secundario" type="button" data-vista="${escHtml(v.clave)}" data-label="${escHtml(v.label)}">📡 ${escHtml(v.label)}</button>`).join('');
  cont.querySelectorAll('button').forEach(btn =>
    btn.addEventListener('click', () => transmitirCanal(btn.dataset.vista, btn.dataset.label)));
}

async function transmitirCanal(vista, label) {
  const estado = document.getElementById('tv-transmitir-estado');
  if (!castListo()) {
    estado.textContent = 'El componente de Chromecast todavía no cargó, esperá un segundo y probá de nuevo.';
    return;
  }
  estado.textContent = 'Buscando Chromecasts en la red…';
  try {
    // Si esta pestaña YA está transmitiendo, `requestSession` no vuelve a
    // preguntar el dispositivo: resuelve con la sesión que ya está — el
    // click sólo cambia de sector la MISMA pantalla, sin recastear.
    await cast.framework.CastContext.getInstance().requestSession();
    const sesion = cast.framework.CastContext.getInstance().getCurrentSession();
    // Sin este mensaje la pantalla queda en lo que ya tenía (rotando, o el
    // sector que se hubiera fijado antes) hasta el próximo click: conectar
    // solo no alcanza para fijar el sector.
    if (sesion) await sesion.sendMessage(CAST_NS, { vista: vista || null });
    estado.textContent = `✔ Transmitiendo: ${label}.`;
  } catch (e) {
    // Cerrar el selector de dispositivos sin elegir uno también cae acá
    // ('cancel'): no es un error real, no hace falta mostrar nada.
    estado.textContent = e === 'cancel' ? ''
      : 'No se encontró ningún Chromecast en la red (¿está registrado en la consola de Google Cast?).';
  }
}

// --- Secciones: 5 rondas propias, cada una a su Chromecast --------------
// A diferencia de `transmitirCanal` (un sector fijo) o "Qué muestra y cada
// cuánto" (una rotación con un solo tiempo para TODAS las vistas), cada
// sección arma su propia lista de {vista, segundos} — se guarda en
// `pantalla_tv.json` (`pantalla_tv.guardar_seccion`) y se transmite con
// `{pasos: [...]}` por el MISMO namespace de Cast (`fijarRonda` en
// tv.html), sin relanzar la sesión.
let vistasDisponiblesTv = [];
// Snapshot (JSON) de {nombre, pasos} por sección, para el mismo patrón de
// "Guardar deshabilitado hasta que cambia algo" que ya usa `tv-guardar`.
const seccionesOriginal = [null, null, null, null, null];

function filaPasoTv(paso) {
  const opciones = vistasDisponiblesTv.map(v =>
    `<option value="${escHtml(v.clave)}"${v.clave === paso.vista ? ' selected' : ''}>${escHtml(v.label)}</option>`
  ).join('');
  return `<div class="tv-paso-fila" style="display:flex;gap:8px;align-items:center;margin-bottom:6px">
    <select class="tv-paso-vista" style="flex:1 1 200px;padding:6px 8px">${opciones}</select>
    <input type="number" class="tv-paso-segundos" value="${paso.segundos}" min="5" max="300"
           style="width:75px;padding:6px 8px">
    <span class="aviso">seg</span>
    <button type="button" class="secundario tv-paso-quitar" style="padding:4px 10px">✕</button>
  </div>`;
}

const AVISO_SIN_PASOS = '<span class="aviso">Sin pasos — agregá al menos uno para poder transmitir esta sección.</span>';

function pintarPasosTv(indice, pasos) {
  const cont = document.getElementById(`tv-seccion-${indice}-pasos`);
  cont.innerHTML = pasos.length ? pasos.map(filaPasoTv).join('') : AVISO_SIN_PASOS;
}

function pasosDeSeccionTv(indice) {
  const filas = document.querySelectorAll(`#tv-seccion-${indice}-pasos .tv-paso-fila`);
  return [...filas].map(f => ({
    vista: f.querySelector('.tv-paso-vista').value,
    segundos: Number(f.querySelector('.tv-paso-segundos').value),
  }));
}

function valoresSeccionTv(indice) {
  const nombre = document.querySelector(`.tv-seccion[data-indice="${indice}"] .tv-seccion-nombre`).value;
  return { nombre, pasos: pasosDeSeccionTv(indice) };
}

function marcarSeccionCambiada(indice) {
  const btn = document.querySelector(`.tv-seccion[data-indice="${indice}"] .tv-seccion-guardar`);
  btn.disabled = JSON.stringify(valoresSeccionTv(indice)) === seccionesOriginal[indice];
}

function plantillaSeccionTv(indice, s) {
  return `<div class="tv-seccion" data-indice="${indice}"
      style="border:1px solid var(--baseline);border-radius:10px;padding:12px;margin-top:10px">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <input type="text" class="tv-seccion-nombre" value="${escHtml(s.nombre)}"
             style="font-weight:600;flex:1 1 160px;padding:6px 8px">
      <span class="aviso" id="tv-seccion-${indice}-dispositivo">${
        s.ultimo_dispositivo ? `última vez: ${escHtml(s.ultimo_dispositivo)}` : ''}</span>
    </div>
    <div class="tv-seccion-pasos" id="tv-seccion-${indice}-pasos" style="margin-top:10px"></div>
    <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">
      <button type="button" class="secundario tv-seccion-agregar" style="padding:6px 12px">+ Agregar paso</button>
      <button type="button" class="tv-seccion-guardar" disabled>Guardar</button>
      <button type="button" class="secundario tv-seccion-transmitir">📡 Transmitir</button>
    </div>
    <span class="aviso tv-seccion-estado" style="display:block;margin-top:6px"></span>
  </div>`;
}

function pintarSecciones(secciones, vistas) {
  vistasDisponiblesTv = vistas;
  const cont = document.getElementById('tv-secciones');
  if (!cont) return;
  cont.innerHTML = secciones.map((s, i) => plantillaSeccionTv(i, s)).join('');
  secciones.forEach((s, i) => {
    pintarPasosTv(i, s.pasos);
    seccionesOriginal[i] = JSON.stringify({ nombre: s.nombre, pasos: s.pasos });
    const bloque = document.querySelector(`.tv-seccion[data-indice="${i}"]`);
    // Delegado en el contenedor: cubre también las filas que se agreguen
    // después con "+ Agregar paso", sin tener que reenganchar listeners.
    bloque.addEventListener('input', () => marcarSeccionCambiada(i));
    bloque.querySelector(`#tv-seccion-${i}-pasos`).addEventListener('click', ev => {
      if (!ev.target.classList.contains('tv-paso-quitar')) return;
      ev.target.closest('.tv-paso-fila').remove();
      const contPasos = document.getElementById(`tv-seccion-${i}-pasos`);
      if (!contPasos.querySelector('.tv-paso-fila')) contPasos.innerHTML = AVISO_SIN_PASOS;
      marcarSeccionCambiada(i);
    });
    bloque.querySelector('.tv-seccion-agregar').addEventListener('click', () => {
      const contPasos = document.getElementById(`tv-seccion-${i}-pasos`);
      if (!contPasos.querySelector('.tv-paso-fila')) contPasos.innerHTML = '';
      contPasos.insertAdjacentHTML('beforeend',
        filaPasoTv({ vista: (vistasDisponiblesTv[0] || {}).clave, segundos: 20 }));
      marcarSeccionCambiada(i);
    });
    bloque.querySelector('.tv-seccion-guardar').addEventListener('click', () => guardarSeccionTv(i));
    bloque.querySelector('.tv-seccion-transmitir').addEventListener('click', () => transmitirSeccionTv(i));
  });
}

async function guardarSeccionTv(indice) {
  const bloque = document.querySelector(`.tv-seccion[data-indice="${indice}"]`);
  const estado = bloque.querySelector('.tv-seccion-estado');
  const valores = valoresSeccionTv(indice);
  try {
    await pedirJSON(`/api/tv/secciones/${indice}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(valores),
    });
    seccionesOriginal[indice] = JSON.stringify(valores);
    bloque.querySelector('.tv-seccion-guardar').disabled = true;
    estado.textContent = 'Guardado.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

async function transmitirSeccionTv(indice) {
  const bloque = document.querySelector(`.tv-seccion[data-indice="${indice}"]`);
  const estado = bloque.querySelector('.tv-seccion-estado');
  const nombre = bloque.querySelector('.tv-seccion-nombre').value || `Sección ${indice + 1}`;
  const pasos = pasosDeSeccionTv(indice);
  if (!pasos.length) { estado.textContent = 'Agregá al menos un paso antes de transmitir.'; return; }
  if (!castListo()) {
    estado.textContent = 'El componente de Chromecast todavía no cargó, esperá un segundo y probá de nuevo.';
    return;
  }
  estado.textContent = 'Buscando Chromecasts en la red…';
  try {
    await cast.framework.CastContext.getInstance().requestSession();
    const sesion = cast.framework.CastContext.getInstance().getCurrentSession();
    if (sesion) await sesion.sendMessage(CAST_NS, { pasos });
    // Se recuerda el dispositivo SOLO como recordatorio en pantalla (ver el
    // docstring de `pantalla_tv.guardar_dispositivo_seccion`) -- el selector
    // nativo de Chrome sigue apareciendo igual la próxima vez, el SDK no deja
    // saltearlo.
    const dispositivo = sesion && sesion.getCastDevice ? sesion.getCastDevice().friendlyName : null;
    estado.textContent = `✔ Transmitiendo: ${nombre}` + (dispositivo ? ` → ${dispositivo}.` : '.');
    if (dispositivo) {
      pedirJSON(`/api/tv/secciones/${indice}/dispositivo`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nombre: dispositivo }),
      }).then(() => {
        const spanDisp = document.getElementById(`tv-seccion-${indice}-dispositivo`);
        if (spanDisp) spanDisp.textContent = `última vez: ${dispositivo}`;
      }).catch(() => {});
    }
  } catch (e) {
    estado.textContent = e === 'cancel' ? ''
      : 'No se encontró ningún Chromecast en la red (¿está registrado en la consola de Google Cast?).';
  }
}

document.getElementById('tv-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('tv-estado');
  try {
    await pedirJSON('/api/tv/config', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(tvValores()),
    });
    estado.textContent = 'Guardado. La pantalla lo toma en el próximo refresco.';
    cargarConfigTv();
  } catch (e) { estado.textContent = 'Error: ' + e.message; }
});

document.getElementById('tv-rotar').addEventListener('click', async () => {
  if (!confirm('Se genera una dirección nueva y la pantalla que esté andando DEJA DE '
             + 'funcionar hasta que le cargues la nueva. ¿Seguimos?')) return;
  const estado = document.getElementById('tv-estado');
  try {
    await pedirJSON('/api/tv/config', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rotar_token: true }),
    });
    await cargarConfigTv();
    estado.textContent = 'Dirección nueva generada: cargala en el televisor.';
  } catch (e) { estado.textContent = 'Error: ' + e.message; }
});

async function cargarCanalesGateway() {
  const estado = document.getElementById('config-iot-canales-estado');
  estado.textContent = 'Cargando…';
  try {
    const d = await pedirJSON('/api/iot/canales');
    canalesGatewayTodos = [
      ...(d.analogicas || []).map(c => ({ ...c, tipo: 'Entradas analógicas' })),
      ...(d.digitales || []).map(c => ({ ...c, tipo: 'Entradas digitales' })),
      ...(d.salidas || []).map(c => ({ ...c, tipo: 'Salidas' })),
    ];
    canalesGatewayActual = {};
    canalesGatewayTodos.forEach(c => {
      canalesGatewayActual[c.clave] = (c.nombre !== c.default) ? c.nombre : '';
    });
    canalesGatewayOriginal = JSON.stringify(canalesGatewayActual);
    pintarCanalesGateway();
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function pintarCanalesGateway() {
  const t = document.getElementById('config-iot-canales-tabla');
  // Tres columnas lado a lado (analógicas, digitales, salidas); cada fila lleva su número (1 a 32) al costado y, como
  // texto de ejemplo del campo, el nombre genérico del canal.
  const grupos = ['Entradas analógicas', 'Entradas digitales', 'Salidas'];
  t.innerHTML = grupos.map(g => `<div>
    <div style="font-weight:600;margin-bottom:6px">${escHtml(g)}</div>
    <table class="tabla" style="width:100%"><thead><tr><th style="width:34px;text-align:right">N°</th><th>Nombre personalizado</th></tr></thead>
    <tbody>${canalesGatewayTodos.filter(c => c.tipo === g).map(c => `<tr>
      <td style="text-align:right;font-variant-numeric:tabular-nums;font-weight:600">${c.numero}</td>
      <td><input data-clave="${escHtml(c.clave)}" value="${escHtml(canalesGatewayActual[c.clave] || '')}"
          placeholder="${escHtml(c.default)}" style="width:100%;padding:3px 6px"></td>
    </tr>`).join('')}</tbody></table></div>`).join('');
  const cambiado = JSON.stringify(canalesGatewayActual) !== canalesGatewayOriginal;
  document.getElementById('config-iot-canales-guardar').disabled = !cambiado;
}

document.getElementById('config-iot-canales-tabla').addEventListener('input', ev => {
  const clave = ev.target.dataset.clave;
  if (!clave) return;
  canalesGatewayActual[clave] = ev.target.value;
  const cambiado = JSON.stringify(canalesGatewayActual) !== canalesGatewayOriginal;
  document.getElementById('config-iot-canales-guardar').disabled = !cambiado;
});

document.getElementById('config-iot-canales-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-iot-canales-estado');
  estado.textContent = 'Guardando…';
  try {
    await pedirJSON('/api/iot/canales', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nombres: canalesGatewayActual }),
    });
    canalesGatewayOriginal = JSON.stringify(canalesGatewayActual);
    estado.textContent = '✔ Guardado.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

