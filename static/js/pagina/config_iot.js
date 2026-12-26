// --- Mapa Modbus de las entradas digitales y las salidas del gateway principal ------------------------------------
// mapaActual[clave] = lo que se está editando, campo por campo; '' (o false en «Contacto NC») = valor de fábrica. El servidor
// guarda solo las filas que difieren de fábrica, así que acá se mandan solo las que tienen algo cargado.
let mapaFilas = { entradas: [], salidas: [] };
let mapaActual = {};
let mapaOriginal = '';
let mapaFunciones = [];
const MAPA_CAMPOS = {
  entradas: ['funcion', 'direccion', 'unit_id', 'invertido'],
  salidas: ['direccion', 'unit_id', 'pulso_s'],
};
const MAPA_FUNCION_TXT = {
  discrete_input: 'Entrada discreta (1X)', coil: 'Bobina (0X)',
  input_register: 'Registro de entrada (3X)', holding_register: 'Registro de retención (4X)',
};

function mapaFilaVacia(grupo) {
  const f = {};
  MAPA_CAMPOS[grupo].forEach(c => { f[c] = c === 'invertido' ? false : ''; });
  return f;
}

function mapaFilaCambiada(fila) {
  return Object.values(fila).some(v => v !== '' && v !== false);
}

async function cargarMapaModbus() {
  const estado = document.getElementById('config-iot-mapa-estado');
  estado.textContent = 'Cargando…';
  try {
    const d = await pedirJSON('/api/iot/mapa');
    mapaFunciones = d.funciones || [];
    document.getElementById('config-iot-mapa-pulsomax').textContent = d.pulso_max_s;
    mapaFilas = { entradas: d.entradas || [], salidas: d.salidas || [] };
    mapaActual = {};
    ['entradas', 'salidas'].forEach(grupo => mapaFilas[grupo].forEach(fila => {
      const e = mapaFilaVacia(grupo);
      MAPA_CAMPOS[grupo].forEach(c => {
        if (c === 'invertido') e[c] = !!fila[c];
        else e[c] = (fila[c] === fila.defecto[c]) ? '' : String(fila[c]);
      });
      mapaActual[fila.clave] = e;
    }));
    mapaOriginal = JSON.stringify(mapaActual);
    pintarMapaModbus();
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function mapaActualizarGuardar() {
  document.getElementById('config-iot-mapa-guardar').disabled = JSON.stringify(mapaActual) === mapaOriginal;
}

// El pulso de prueba usa el mapa YA GUARDADO (es lo que lee el gateway): una fila con cambios sin guardar no se prueba.
function mapaSinGuardar(clave, guardado) {
  return JSON.stringify(mapaActual[clave]) !== JSON.stringify((guardado || JSON.parse(mapaOriginal || '{}'))[clave]);
}
function mapaTituloProbar(sinGuardar) {
  return sinGuardar ? 'Guardá el mapa primero: la prueba usa lo que está guardado.'
                    : 'Manda un pulso a esta salida (prende, espera y apaga). Si hay algo conectado, se mueve.';
}

function pintarMapaModbus() {
  const ent = mapaFilas.entradas.map(f => {
    const a = mapaActual[f.clave];
    const opciones = ['<option value="">de fábrica: ' + escHtml(MAPA_FUNCION_TXT[f.defecto.funcion] || f.defecto.funcion) + '</option>']
      .concat(mapaFunciones.map(fn => '<option value="' + escHtml(fn) + '"' + (a.funcion === fn ? ' selected' : '') + '>'
        + escHtml(MAPA_FUNCION_TXT[fn] || fn) + '</option>')).join('');
    return `<tr class="${mapaFilaCambiada(a) ? 'pm-modificado' : ''}">
      <td style="text-align:right;font-variant-numeric:tabular-nums;font-weight:600">${f.numero}</td>
      <td>${escHtml(f.nombre)}</td>
      <td><select data-mapa-clave="${escHtml(f.clave)}" data-mapa-campo="funcion" style="padding:3px 6px">${opciones}</select></td>
      <td><input type="number" min="0" step="1" data-mapa-clave="${escHtml(f.clave)}" data-mapa-campo="direccion"
          value="${escHtml(a.direccion)}" placeholder="${f.defecto.direccion}" style="width:90px;padding:3px 6px"></td>
      <td><input type="number" min="1" max="247" step="1" data-mapa-clave="${escHtml(f.clave)}" data-mapa-campo="unit_id"
          value="${escHtml(a.unit_id)}" placeholder="${f.defecto.unit_id}" style="width:70px;padding:3px 6px"></td>
      <td style="text-align:center"><input type="checkbox" data-mapa-clave="${escHtml(f.clave)}" data-mapa-campo="invertido"${a.invertido ? ' checked' : ''}></td>
    </tr>`;
  }).join('');
  document.getElementById('config-iot-mapa-entradas').innerHTML =
    '<thead><tr><th style="width:34px;text-align:right">N°</th><th>Canal</th><th>Función</th><th>Dirección</th>'
    + '<th>Unit ID</th><th>Contacto NC</th></tr></thead><tbody>' + ent + '</tbody>';
  const guardado = JSON.parse(mapaOriginal || '{}');
  const sal = mapaFilas.salidas.map(f => {
    const a = mapaActual[f.clave];
    return `<tr class="${mapaFilaCambiada(a) ? 'pm-modificado' : ''}">
      <td style="text-align:right;font-variant-numeric:tabular-nums;font-weight:600">${f.numero}</td>
      <td>${escHtml(f.nombre)}</td>
      <td><input type="number" min="0" step="1" data-mapa-clave="${escHtml(f.clave)}" data-mapa-campo="direccion"
          value="${escHtml(a.direccion)}" placeholder="${f.defecto.direccion}" style="width:90px;padding:3px 6px"></td>
      <td><input type="number" min="1" max="247" step="1" data-mapa-clave="${escHtml(f.clave)}" data-mapa-campo="unit_id"
          value="${escHtml(a.unit_id)}" placeholder="${f.defecto.unit_id}" style="width:70px;padding:3px 6px"></td>
      <td><input type="number" min="0" step="0.1" data-mapa-clave="${escHtml(f.clave)}" data-mapa-campo="pulso_s"
          value="${escHtml(a.pulso_s)}" placeholder="${f.defecto.pulso_s}" style="width:80px;padding:3px 6px"></td>
      <td><button type="button" class="secundario" data-mapa-probar="${escHtml(f.clave)}"
          ${mapaSinGuardar(f.clave, guardado) ? 'disabled' : ''} title="${escHtml(mapaTituloProbar(mapaSinGuardar(f.clave, guardado)))}">Probar</button></td>
    </tr>`;
  }).join('');
  document.getElementById('config-iot-mapa-salidas').innerHTML =
    '<thead><tr><th style="width:34px;text-align:right">N°</th><th>Canal</th><th>Bobina</th><th>Unit ID</th>'
    + '<th>Pulso (s)</th><th>Prueba</th></tr></thead><tbody>' + sal + '</tbody>';
  mapaActualizarGuardar();
}

// Un solo oyente por tabla (delegado): no se vuelve a pintar al escribir, para no perder el foco.
['config-iot-mapa-entradas', 'config-iot-mapa-salidas'].forEach(id => {
  document.getElementById(id).addEventListener('input', ev => {
    const clave = ev.target.dataset.mapaClave, campo = ev.target.dataset.mapaCampo;
    if (!clave || !campo || !mapaActual[clave]) return;
    mapaActual[clave][campo] = ev.target.type === 'checkbox' ? ev.target.checked : ev.target.value;
    ev.target.closest('tr').classList.toggle('pm-modificado', mapaFilaCambiada(mapaActual[clave]));
    const probar = ev.target.closest('tr').querySelector('[data-mapa-probar]');   // solo las filas de salidas lo tienen
    if (probar) { const sin = mapaSinGuardar(clave); probar.disabled = sin; probar.title = mapaTituloProbar(sin); }
    mapaActualizarGuardar();
  });
});

// «Probar»: un pulso a esa salida, y se espera a que el gateway diga cómo salió.
let mapaProbando = false;
document.getElementById('config-iot-mapa-salidas').addEventListener('click', async ev => {
  const boton = ev.target.closest('[data-mapa-probar]');
  if (!boton || boton.disabled || mapaProbando) return;
  const clave = boton.dataset.mapaProbar;
  const f = mapaFilas.salidas.find(x => x.clave === clave), a = mapaActual[clave];
  const valor = campo => (a[campo] === '' ? f.defecto[campo] : a[campo]);
  const estado = document.getElementById('config-iot-mapa-estado');
  if (!confirm('Se va a mandar un pulso de ' + valor('pulso_s') + ' s a «' + f.nombre + '» (bobina ' + valor('direccion')
      + ', unit ID ' + valor('unit_id') + ').\n\nSi hay un equipo conectado a esa salida, se va a mover. ¿Seguir?')) return;
  mapaProbando = true;
  document.querySelectorAll('[data-mapa-probar]').forEach(b => { b.dataset.estabaActivo = b.disabled ? '' : '1'; b.disabled = true; });
  const nombre = f.nombre;
  let pedido = null;
  try {
    const r = await pedirJSON('/api/iot/mapa/probar', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ canal: clave }) });
    pedido = r.pedido;
    estado.textContent = '⏳ Pulso a «' + nombre + '» en cola, esperando al gateway…';
    let res = null;
    for (let i = 0; i < 20; i++) {                       // el gateway revisa los pedidos cada ~3 s
      await new Promise(ok => setTimeout(ok, 1000));
      res = await pedirJSON('/api/iot/mapa/probar/' + pedido);
      if (res.ejecutado) break;
    }
    if (res && res.ejecutado) {
      estado.textContent = res.resultado === 'ok' ? '✔ Pulso enviado a «' + nombre + '».'
        : '✖ «' + nombre + '»: ' + (res.resultado || 'sin detalle');
    } else {
      const c = await pedirJSON('/api/iot/mapa/probar/' + pedido, { method: 'DELETE' });
      estado.textContent = c.cancelado
        ? '✖ El gateway no tomó el pedido en 20 s (¿está corriendo iot_lavado.py?). Se canceló: no se va a disparar después.'
        : '⏳ El gateway justo lo tomó: mirá el relé y volvé a tocar «Probar» si hace falta.';
    }
  } catch (e) {
    estado.textContent = '✖ ' + e.message;
  } finally {
    mapaProbando = false;
    document.querySelectorAll('[data-mapa-probar]').forEach(b => { b.disabled = !b.dataset.estabaActivo; });
  }
});

document.getElementById('config-iot-mapa-fabrica').addEventListener('click', () => {
  if (!confirm('¿Volver todas las entradas y salidas a los valores de fábrica del M300? Se aplica recién al tocar «Guardar mapa».')) return;
  mapaFilas.entradas.forEach(f => { mapaActual[f.clave] = mapaFilaVacia('entradas'); });
  mapaFilas.salidas.forEach(f => { mapaActual[f.clave] = mapaFilaVacia('salidas'); });
  pintarMapaModbus();
});

document.getElementById('config-iot-mapa-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-iot-mapa-estado');
  const armar = grupo => {
    const salida = {};
    mapaFilas[grupo].forEach(f => {
      const a = mapaActual[f.clave];
      if (!mapaFilaCambiada(a)) return;
      const fila = {};
      MAPA_CAMPOS[grupo].forEach(c => {
        if (c === 'funcion') fila[c] = a[c] || null;
        else if (c === 'invertido') fila[c] = !!a[c];
        else fila[c] = (a[c] === '' ? null : Number(a[c]));
      });
      salida[f.clave] = fila;
    });
    return salida;
  };
  estado.textContent = 'Guardando…';
  try {
    await pedirJSON('/api/iot/mapa', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ entradas: armar('entradas'), salidas: armar('salidas') }),
    });
    await cargarMapaModbus();
    estado.textContent = '✔ Guardado.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;   // lo escrito queda como está para corregirlo
  }
});

// --- Otros equipos que mandan datos por HTTP (ESP32, LoRaWAN): los orígenes de datos --------------------------
// Las claves de canal de un origen no van en ids ni en selectores CSS: cada fila lleva sus datos en atributos data-.
let orgDatos = { origenes: [], sensores_analogicos: [] };
let orgEdit = {};        // id del origen -> lo que se está editando (textos tal cual se escriben)
let orgOriginal = {};    // id del origen -> JSON de lo guardado, para saber si hay cambios sin guardar
let orgToken = null;     // { nombre, token }: el token recién creado o regenerado, visible UNA sola vez
const ORG_LISTA = document.getElementById('config-iot-origenes-lista');
const ORG_TIPOS = { entrada_digital: 'Digital', entrada_analogica: 'Analógica' };

function orgFecha(iso, largo) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString('es-AR', { weekday: largo ? 'long' : 'short', day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit', hour12: false });
}

function orgCopia(o) {
  const comunes = c => ({ clave: c.clave, grupo: c.grupo, nombre: c.nombre || '',
    factor: c.factor === 1 ? '' : String(c.factor), offset: c.offset === 0 ? '' : String(c.offset), sensor: c.sensor || '' });
  if (o.tipo === 'modbus_tcp') {
    return { tipo: 'modbus_tcp', nombre: o.nombre, host: o.host, port: String(o.port), unit_id: String(o.unit_id),
      ventana: String(o.ventana_lectura_min),
      canales: o.canales.map(c => ({ ...comunes(c), funcion: c.funcion, direccion: String(c.direccion),
        unit_id: c.unit_id == null ? '' : String(c.unit_id), tipo_dato: c.tipo_dato || '', invertido: !!c.invertido })) };
  }
  return { tipo: 'http', nombre: o.nombre, formato: o.formato, ventana: String(o.ventana_lectura_min),
    puede_comandar: !!o.puede_comandar, vencimiento: o.vencimiento_orden_s == null ? '' : String(o.vencimiento_orden_s),
    canales: o.canales.map(c => ({ ...comunes(c), modo: c.modo || '', pulso: c.pulso_s == null ? '' : String(c.pulso_s) })) };
}

function orgCambiado(id) { return JSON.stringify(orgEdit[id]) !== orgOriginal[id]; }

async function cargarOrigenes() {
  const estado = document.getElementById('config-iot-origenes-estado');
  try {
    const d = await pedirJSON('/api/iot/origenes');
    const nuevos = {}, originales = {};
    d.origenes.forEach(o => {
      const copia = orgCopia(o);
      originales[o.id] = JSON.stringify(copia);
      // Lo que se está escribiendo y no se guardó no se pisa al volver a leer.
      nuevos[o.id] = (orgEdit[o.id] && orgOriginal[o.id] !== undefined && orgCambiado(o.id)) ? orgEdit[o.id] : copia;
    });
    orgDatos = d; orgEdit = nuevos; orgOriginal = originales;
    pintarOrigenes();
    estado.textContent = '';
    orgVigilarOrdenes();
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function orgUrl(o) {
  const chirp = orgEdit[o.id].formato === 'chirpstack';
  return location.origin + o.url_ingreso + (chirp ? '?event=up&token=<TOKEN>' : '');
}

// ¿Se abrió LactIA por un nombre (el público, por ejemplo) y no por una IP o «localhost»?
function orgNombrePublico() {
  return !/^[\d.:\[\]]+$/.test(location.hostname) && location.hostname !== 'localhost';
}

function orgCurl(o) {
  const clave = (orgEdit[o.id].canales[0] || {}).clave || 'canal';
  if (orgEdit[o.id].formato === 'chirpstack') {
    return 'curl -X POST "' + orgUrl(o) + '" -H "Content-Type: application/json" -d \'{"deviceInfo": {}, "object": {"' + clave + '": 21.5}}\'';
  }
  return 'curl -X POST ' + orgUrl(o) + ' -H "X-Token: <TOKEN>" -H "Content-Type: application/json" -d \'{"lecturas": {"' + clave + '": 21.5}}\'';
}

// Los sensores que ya lee otro canal (de este u otro equipo): no se ofrecen dos veces.
function orgSensoresUsados(idActual, iActual) {
  const usados = {};
  Object.keys(orgEdit).forEach(id => orgEdit[id].canales.forEach((c, i) => {
    if (c.sensor && !(id === idActual && i === iActual)) usados[c.sensor] = true;
  }));
  return usados;
}

// Un canal de un equipo Modbus: función, dirección, unit ID, tipo de dato, factor, offset, contacto NC y sensor.
function orgFilaModbus(id, c, i) {
  const guardado = (orgDatos.origenes.find(o => o.id === id) || { canales: [] }).canales.find(x => x.clave === c.clave);
  const ultimo = guardado && guardado.ultimo;
  const dig = c.grupo === 'entrada_digital';
  const attrs = 'data-org="' + escHtml(id) + '" data-i="' + i + '"';
  const campo = (k, valor, ancho, extra) => '<input ' + attrs + ' data-campo="' + k + '" value="' + escHtml(valor) + '" style="width:'
    + ancho + 'px;padding:3px 6px" ' + (extra || '') + '>';
  const lista = (k, opciones, actual, vacio) => '<select ' + attrs + ' data-campo="' + k + '" style="padding:3px 6px">'
    + (vacio ? '<option value="">' + escHtml(vacio) + '</option>' : '') + opciones.map(v => '<option value="' + escHtml(v) + '"'
      + (actual === v ? ' selected' : '') + '>' + escHtml(MAPA_FUNCION_TXT[v] || v) + '</option>').join('') + '</select>';
  let sensor = '<span class="aviso" style="margin:0">—</span>', analogico = '<td></td><td></td><td></td>';
  let nc = '<td><input type="checkbox" ' + attrs + ' data-campo="invertido"' + (c.invertido ? ' checked' : '') + '></td>';
  if (!dig) {
    const usados = orgSensoresUsados(id, i);
    sensor = '<select ' + attrs + ' data-campo="sensor" style="padding:3px 6px"><option value="">(ninguno)</option>'
      + orgDatos.sensores_analogicos.map(s => {
        const ocupado = usados[s.clave] && c.sensor !== s.clave;
        return '<option value="' + escHtml(s.clave) + '"' + (c.sensor === s.clave ? ' selected' : '') + (ocupado ? ' disabled' : '') + '>'
          + escHtml(s.label) + (ocupado ? ' (ya asignado)' : '') + '</option>';
      }).join('') + '</select>';
    analogico = '<td>' + lista('tipo_dato', orgDatos.tipos_dato || [], c.tipo_dato, '(elegir)') + '</td><td>'
      + campo('factor', c.factor, 56, 'inputmode="decimal" placeholder="1"') + '</td><td>'
      + campo('offset', c.offset, 56, 'inputmode="decimal" placeholder="0"') + '</td>';
    nc = '<td></td>';
  }
  const funciones = dig ? (orgDatos.funciones_entrada || []) : (orgDatos.funciones_analogica || []);
  const ult = !ultimo ? '—' : (dig ? (ultimo.valor ? 'activo' : 'inactivo') : fmt(ultimo.valor)) + ' · ' + orgFecha(ultimo.fecha_hora);
  return '<tr><td>' + campo('clave', c.clave, 90, 'maxlength="40"') + '</td><td>' + (ORG_TIPOS[c.grupo] || c.grupo) + '</td><td>'
    + campo('nombre', c.nombre, 110, 'maxlength="40"') + '</td><td>' + lista('funcion', funciones, c.funcion) + '</td><td>'
    + campo('direccion', c.direccion, 64, 'inputmode="numeric" placeholder="obligatoria"') + '</td><td>'
    + campo('unit_id', c.unit_id, 44, 'inputmode="numeric" placeholder="' + escHtml(orgEdit[id].unit_id) + '"') + '</td>' + analogico + nc
    + '<td>' + sensor + '</td><td class="aviso" style="margin:0">' + escHtml(ult) + '</td><td><button class="secundario" type="button" '
    + 'data-org-accion="borrar-canal" ' + attrs + ' title="Sacar este canal">✕</button></td></tr>';
}

function orgBloqueModbus(o) {
  const e = orgEdit[o.id], id = escHtml(o.id), st = o.estado || {};
  const entrada = (k, valor, ancho, extra) => '<input data-org="' + id + '" data-campo-origen="' + k + '" value="' + escHtml(valor)
    + '" style="width:' + ancho + 'px;padding:6px" ' + (extra || '') + '>';
  const estado = !st.ultima_recepcion ? 'Todavía no leyó nada.' : 'Última lectura: ' + orgFecha(st.ultima_recepcion, true);
  const error = st.ultimo_error ? '<div class="aviso" style="margin:4px 0;color:var(--lac-danger,#e5534b)">Último error ('
    + escHtml(orgFecha(st.error_fecha, true)) + '): ' + escHtml(st.ultimo_error) + '</div>' : '';
  const canales = e.canales.length
    ? '<div style="overflow:auto"><table class="tabla" style="width:100%"><thead><tr><th>Clave</th><th>Tipo</th><th>Nombre</th><th>Función</th>'
      + '<th>Dirección</th><th>Unit ID</th><th>Tipo de dato</th><th>Factor</th><th>Offset</th><th>NC</th><th>Sensor</th>'
      + '<th>Último valor leído</th><th></th></tr></thead><tbody>' + e.canales.map((c, i) => orgFilaModbus(o.id, c, i)).join('')
      + '</tbody></table></div>'
    : '<div class="aviso">Sin canales todavía: agregá lo que querés leer del equipo.</div>';
  return '<div style="border:1px solid var(--border);border-radius:8px;padding:10px"><div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">'
    + '<span class="aviso" style="margin:0;font-weight:600">Modbus TCP</span>'
    + '<label class="aviso" style="margin:0">Nombre ' + entrada('nombre', e.nombre, 170, 'maxlength="40"') + '</label>'
    + '<label class="aviso" style="margin:0">IP o nombre ' + entrada('host', e.host, 140, 'maxlength="253"') + '</label>'
    + '<label class="aviso" style="margin:0">Puerto ' + entrada('port', e.port, 64, 'inputmode="numeric" placeholder="502"') + '</label>'
    + '<label class="aviso" style="margin:0" title="El de los canales que no ponen otro">Unit ID ' + entrada('unit_id', e.unit_id, 52, 'inputmode="numeric" placeholder="1"') + '</label>'
    + '<label class="aviso" style="margin:0" title="Si no hay ninguna lectura de este equipo en este tiempo, sus sensores figuran «Sin datos»">Ventana (minutos) '
    + entrada('ventana', e.ventana, 80, 'inputmode="numeric"') + '</label></div>'
    + '<div class="aviso" style="margin:6px 0 2px">' + escHtml(estado) + '</div>' + error + canales
    + '<div style="margin-top:10px;display:flex;gap:10px;flex-wrap:wrap">'
    + '<button class="secundario" type="button" data-org-accion="canal-an" data-org="' + id + '">➕ Canal analógico</button>'
    + '<button class="secundario" type="button" data-org-accion="canal-dig" data-org="' + id + '">➕ Canal digital</button>'
    + '<button type="button" data-org-accion="guardar" data-org="' + id + '"' + (orgCambiado(o.id) ? '' : ' disabled') + '>Guardar equipo</button>'
    + '<button class="secundario" type="button" data-org-accion="eliminar" data-org="' + id + '">Eliminar equipo</button></div></div>';
}

const ESTADO_ORDEN = {
  pendiente: 'pendiente (el equipo todavía no la levantó)', entregada: 'enviada, esperando que el equipo confirme',
  ejecutada: 'ejecutada', error: 'con error', vencida: 'vencida (nadie la levantó a tiempo)',
  sin_confirmar: 'sin confirmar (el equipo no avisó)' };

// «pulso, ejecutada · lun, 23/11/2026, 10:15»: lo que se SABE de la última orden. Nunca el estado real de un relé: LactIA no lo ve.
function orgTextoOrden(o) {
  const cuando = orgFecha(o.resuelta || o.entregada || o.creada);
  return o.accion + ', ' + (ESTADO_ORDEN[o.estado] || o.estado) + ' · ' + cuando + (o.estado === 'error' && o.resultado ? ': ' + o.resultado : '');
}

function orgFilaSalida(id, c, i) {
  const o = orgDatos.origenes.find(x => x.id === id) || { canales: [] };
  const guardado = o.canales.find(x => x.clave === c.clave && x.grupo === 'salida');
  const attrs = 'data-org="' + escHtml(id) + '" data-i="' + i + '"';
  const campo = (k, valor, ancho, extra) => '<input ' + attrs + ' data-campo="' + k + '" value="' + escHtml(valor) + '" style="width:'
    + ancho + 'px;padding:3px 6px" ' + (extra || '') + '>';
  const modo = '<select ' + attrs + ' data-campo="modo" style="padding:3px 6px"><option value="">(elegir)</option>'
    + '<option value="pulso"' + (c.modo === 'pulso' ? ' selected' : '') + '>Pulso</option>'
    + '<option value="sostenida"' + (c.modo === 'sostenida' ? ' selected' : '') + '>Sostenida</option></select>';
  const pulso = c.modo === 'pulso' ? campo('pulso', c.pulso, 56, 'inputmode="decimal" placeholder="segundos"') : '<span class="aviso" style="margin:0">—</span>';
  // Los botones valen para lo GUARDADO: con cambios sin guardar (otra salida, otro modo) se pediría algo distinto de lo que se ve.
  const listo = guardado && o.puede_comandar && !orgCambiado(id) && guardado.modo === c.modo;
  const deshab = listo ? '' : ' disabled title="Guardá el equipo primero"';
  const boton = (que, texto) => '<button type="button" class="secundario" data-org-accion="orden" data-org="' + escHtml(id) + '" data-canal="'
    + escHtml(c.clave) + '" data-orden="' + que + '"' + deshab + '>' + texto + '</button>';
  const botones = c.modo === 'pulso' ? boton('pulso', '⚡ Pulso') : (c.modo === 'sostenida' ? boton('prender', 'Prender') + ' ' + boton('apagar', 'Apagar') : '');
  const ultima = guardado && guardado.ultima_orden ? orgTextoOrden(guardado.ultima_orden) : 'sin órdenes todavía';
  return '<tr><td>' + campo('clave', c.clave, 96, 'maxlength="40"') + '</td><td>Salida</td><td>' + campo('nombre', c.nombre, 120, 'maxlength="40"')
    + '</td><td>' + modo + '</td><td>' + pulso + '</td><td><span class="aviso" style="margin:0">—</span></td><td>' + botones
    + '<div class="aviso" style="margin:2px 0 0">última orden: ' + escHtml(ultima) + '</div></td><td><button class="secundario" type="button" '
    + 'data-org-accion="borrar-canal" ' + attrs + ' title="Sacar este canal">✕</button></td></tr>';
}

function orgTablaOrdenes(o) {
  const ordenes = o.ordenes || [];
  if (!ordenes.length) return '';
  return '<details open style="margin:8px 0"><summary class="aviso" style="cursor:pointer">Últimas órdenes</summary><div style="overflow:auto">'
    + '<table class="tabla" style="width:100%"><thead><tr><th>N.º</th><th>Salida</th><th>Acción</th><th>Estado</th><th>Cuándo</th><th>Quién</th>'
    + '<th>Detalle</th><th></th></tr></thead><tbody>' + ordenes.map(x => '<tr><td>' + x.id + '</td><td>' + escHtml(x.canal) + '</td><td>' + escHtml(x.accion)
      + '</td><td>' + escHtml(ESTADO_ORDEN[x.estado] || x.estado) + '</td><td>' + escHtml(orgFecha(x.creada)) + '</td><td>' + escHtml(x.usuario || '')
      + '</td><td>' + escHtml(x.resultado || '') + '</td><td>'
      + (x.estado === 'pendiente' || x.estado === 'entregada'
        ? '<button type="button" class="secundario" data-org-accion="cancelar-orden" data-org="' + escHtml(o.id) + '" data-orden-id="' + x.id
          + '" title="Retirar esta orden">Cancelar</button>' : '') + '</td></tr>').join('') + '</tbody></table></div></details>';
}

// Una orden cambia de estado cuando el equipo la consulta y la confirma: mientras haya una viva se vuelve a leer cada 3 s (hasta 2 minutos).
let orgVigilando = null;
function orgVigilarOrdenes() {
  if (orgVigilando) return;                                 // ya hay una cadena: nunca dos
  const vivas = orgDatos.origenes.some(o => (o.ordenes || []).some(x => x.estado === 'pendiente' || x.estado === 'entregada'));
  if (!vivas) return;                                       // toda orden viva termina sola (vence): la cadena también
  orgVigilando = setTimeout(async () => {
    orgVigilando = null;
    const a = document.activeElement;
    // Si se está escribiendo en la tarjeta no se vuelve a dibujar (se perdería el foco): se espera al próximo turno.
    if (a && ORG_LISTA.contains(a) && ['INPUT', 'SELECT'].includes(a.tagName)) return orgVigilarOrdenes();
    await cargarOrigenes();                                 // al terminar vuelve a llamar a orgVigilarOrdenes
  }, 3000);
}

function orgFilaCanal(id, c, i) {
  if (orgEdit[id].tipo === 'modbus_tcp') return orgFilaModbus(id, c, i);
  if (c.grupo === 'salida') return orgFilaSalida(id, c, i);
  const guardado = (orgDatos.origenes.find(o => o.id === id) || { canales: [] }).canales.find(x => x.clave === c.clave);
  const ultimo = guardado && guardado.ultimo;
  const dig = c.grupo === 'entrada_digital';
  const attrs = 'data-org="' + escHtml(id) + '" data-i="' + i + '"';
  const campo = (k, valor, ancho, extra) => '<input ' + attrs + ' data-campo="' + k + '" value="' + escHtml(valor) + '" style="width:'
    + ancho + 'px;padding:3px 6px" ' + (extra || '') + '>';
  let sensor = '<span class="aviso" style="margin:0">—</span>', ajuste = '<td></td><td></td>';
  if (!dig) {
    const usados = orgSensoresUsados(id, i);
    sensor = '<select ' + attrs + ' data-campo="sensor" style="padding:3px 6px"><option value="">(ninguno)</option>'
      + orgDatos.sensores_analogicos.map(s => {
        const ocupado = usados[s.clave] && c.sensor !== s.clave;
        return '<option value="' + escHtml(s.clave) + '"' + (c.sensor === s.clave ? ' selected' : '') + (ocupado ? ' disabled' : '') + '>'
          + escHtml(s.label) + (ocupado ? ' (ya asignado)' : '') + '</option>';
      }).join('') + '</select>';
    // Texto y no «number»: un valor mal escrito tiene que llegar al servidor y rechazarse, no convertirse en vacío (= 1 o 0).
    ajuste = '<td>' + campo('factor', c.factor, 56, 'inputmode="decimal" placeholder="1"') + '</td><td>'
      + campo('offset', c.offset, 56, 'inputmode="decimal" placeholder="0"') + '</td>';
  }
  const ult = !ultimo ? '—' : (dig ? (ultimo.valor ? 'activo' : 'inactivo') : fmt(ultimo.valor)) + ' · ' + orgFecha(ultimo.fecha_hora);
  return '<tr><td>' + campo('clave', c.clave, 96, 'maxlength="40"') + '</td><td>' + (ORG_TIPOS[c.grupo] || c.grupo) + '</td><td>'
    + campo('nombre', c.nombre, 120, 'maxlength="40"') + '</td>' + ajuste + '<td>' + sensor + '</td><td class="aviso" style="margin:0">'
    + escHtml(ult) + '</td><td><button class="secundario" type="button" data-org-accion="borrar-canal" ' + attrs
    + ' title="Sacar este canal">✕</button></td></tr>';
}

function pintarOrigenes() {
  ORG_LISTA.innerHTML = orgDatos.origenes.map(o => {
    if (o.tipo === 'modbus_tcp') return orgBloqueModbus(o);
    const e = orgEdit[o.id], id = escHtml(o.id), st = o.estado || {};
    const fila = 'style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"';
    let estado = !st.ultima_recepcion ? 'Todavía no llegó nada.'
      : 'Última recepción: ' + orgFecha(st.ultima_recepcion, true) + ' · ' + (st.recibidas || 0) + ' recibidas · ' + (st.ignorados || 0) + ' ignoradas';
    const error = st.ultimo_error ? '<div class="aviso" style="margin:4px 0;color:var(--lac-danger,#e5534b)">Último error ('
      + escHtml(orgFecha(st.error_fecha, true)) + '): ' + escHtml(st.ultimo_error) + '</div>' : '';
    const canales = e.canales.length
      ? '<div style="overflow:auto"><table class="tabla" style="width:100%"><thead><tr><th>Clave</th><th>Tipo</th><th>Nombre</th><th>Factor · Modo</th><th>Offset · Pulso (s)</th>'
        + '<th>Sensor</th><th>Último valor recibido · Órdenes</th><th></th></tr></thead><tbody>' + e.canales.map((c, i) => orgFilaCanal(o.id, c, i)).join('')
        + '</tbody></table></div>'
      : '<div class="aviso">Sin canales todavía: agregá los que manda el equipo (la clave es la que usa el equipo en su envío).</div>';
    return '<div style="border:1px solid var(--border);border-radius:8px;padding:10px"><div ' + fila + '>'
      + '<label class="aviso" style="margin:0">Nombre <input data-org="' + id + '" data-campo-origen="nombre" value="' + escHtml(e.nombre)
      + '" maxlength="40" style="width:190px;padding:6px"></label>'
      + '<label class="aviso" style="margin:0">Formato <select data-org="' + id + '" data-campo-origen="formato" style="padding:6px">'
      + '<option value="generico"' + (e.formato === 'generico' ? ' selected' : '') + '>ESP32 / genérico</option>'
      + '<option value="chirpstack"' + (e.formato === 'chirpstack' ? ' selected' : '') + '>ChirpStack (LoRaWAN)</option></select></label>'
      + '<label class="aviso" style="margin:0" title="Si no llega nada de este equipo en este tiempo, sus sensores figuran «Sin datos»">Ventana (minutos) '
      + '<input type="number" min="1" step="1" data-org="' + id + '" data-campo-origen="ventana" value="' + escHtml(e.ventana)
      + '" style="width:90px;padding:6px"></label>'
      + '<label class="aviso" style="margin:0"' + (e.formato === 'generico' ? '' : ' title="Un nodo LoRaWAN no se comanda: sus mensajes esperan a que el nodo hable"') + '>'
      + '<input type="checkbox" data-org="' + id + '" data-campo-origen="puede_comandar"' + (e.puede_comandar ? ' checked' : '')
      + (e.formato === 'generico' ? '' : ' disabled') + '> Puede recibir órdenes</label>'
      + (e.puede_comandar ? '<label class="aviso" style="margin:0" title="Cuánto puede esperar una orden a que el equipo la levante: mayor que cada cuánto consulta tu equipo">'
        + 'Vence a los (segundos) <input data-org="' + id + '" data-campo-origen="vencimiento" inputmode="numeric" placeholder="obligatorio" value="'
        + escHtml(e.vencimiento) + '" style="width:90px;padding:6px"></label>' : '') + '</div>'
      + '<div class="aviso" style="margin:8px 0 2px">Dirección de envío: <code style="user-select:all;word-break:break-all">' + escHtml(orgUrl(o))
      + '</code> <button class="secundario" type="button" data-org-accion="copiar-url" data-org="' + id + '">Copiar</button>'
      + (orgNombrePublico() ? '<div style="margin-top:4px">⚠ Esta dirección usa el nombre con el que abriste LactIA. Un equipo dentro de la red del tambo tiene que usar la IP de esta PC en su lugar (y, en ChirpStack, el token no debería viajar por internet).</div>' : '')
      + '</div>'
      + '<details style="margin:4px 0"><summary class="aviso" style="cursor:pointer">Ejemplo para probar con curl</summary>'
      + '<pre style="white-space:pre-wrap;word-break:break-all;margin:6px 0">' + escHtml(orgCurl(o)) + '</pre>'
      + '<button class="secundario" type="button" data-org-accion="copiar-curl" data-org="' + id + '">Copiar ejemplo</button></details>'
      + '<div class="aviso" style="margin:6px 0 2px">' + escHtml(estado) + '</div>' + error + canales + orgTablaOrdenes(o)
      + '<div style="margin-top:10px;display:flex;gap:10px;flex-wrap:wrap">'
      + '<button class="secundario" type="button" data-org-accion="canal-an" data-org="' + id + '">➕ Canal analógico</button>'
      + '<button class="secundario" type="button" data-org-accion="canal-dig" data-org="' + id + '">➕ Canal digital</button>'
      + (e.puede_comandar ? '<button class="secundario" type="button" data-org-accion="canal-sal" data-org="' + id + '">➕ Salida</button>' : '')
      + '<button type="button" data-org-accion="guardar" data-org="' + id + '"' + (orgCambiado(o.id) ? '' : ' disabled') + '>Guardar equipo</button>'
      + '<button class="secundario" type="button" data-org-accion="token" data-org="' + id + '">Nuevo token</button>'
      + '<button class="secundario" type="button" data-org-accion="eliminar" data-org="' + id + '">Eliminar equipo</button></div></div>';
  }).join('') || '<div class="aviso">Todavía no hay equipos. Agregá uno con el botón de abajo.</div>';
  pintarTokenOrigen();
}

function pintarTokenOrigen() {
  const cont = document.getElementById('config-iot-origenes-token');
  if (!orgToken) { cont.innerHTML = ''; return; }
  cont.innerHTML = '<div style="border:2px solid var(--lac-warn,#d9a21b);border-radius:8px;padding:10px;margin-bottom:12px">'
    + '<div style="font-weight:600">Token de «' + escHtml(orgToken.nombre) + '»</div>'
    + '<div class="aviso" style="margin:6px 0">No se vuelve a mostrar. Copialo ahora y cargalo en el equipo.</div>'
    + '<code style="user-select:all;word-break:break-all">' + escHtml(orgToken.token) + '</code>'
    + '<div style="margin-top:8px;display:flex;gap:10px"><button type="button" data-token-accion="copiar">Copiar</button>'
    + '<button type="button" class="secundario" data-token-accion="cerrar">Ya lo copié</button></div></div>';
}

async function orgCopiar(texto, boton) {
  let ok = false;
  try { await navigator.clipboard.writeText(texto); ok = true; } catch (e) { /* sin HTTPS no hay portapapeles: se prueba el método viejo */ }
  if (!ok) {
    const t = document.createElement('textarea');
    t.value = texto; t.style.position = 'fixed'; t.style.opacity = '0';
    document.body.appendChild(t); t.select();
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    t.remove();
  }
  if (boton) {
    const antes = boton.textContent;
    boton.textContent = ok ? '✔ Copiado' : 'Seleccionalo y copialo a mano';
    setTimeout(() => { boton.textContent = antes; }, 2000);
  }
}

// Las entradas digitales del editor de sensores incluyen las de los orígenes: se vuelven a pedir sin tocar lo que se edita.
async function orgRefrescarSensores() {
  try {
    const d = await pedirJSON('/api/iot/sensores');
    senEntradas = d.entradas || [];
    senAsignadosOrigen = d.asignados_origen || {};
    pintarSensoresConfig();
  } catch (e) { /* el editor de sensores se actualiza solo la próxima vez que se abra la pantalla */ }
}

function orgActualizarBoton(id) {
  ORG_LISTA.querySelectorAll('[data-org-accion="guardar"]').forEach(b => { if (b.dataset.org === id) b.disabled = !orgCambiado(id); });
}

['input', 'change'].forEach(evento => ORG_LISTA.addEventListener(evento, ev => {
  const t = ev.target, id = t.dataset.org;
  if (!id || !orgEdit[id]) return;
  if (t.dataset.campoOrigen) {
    orgEdit[id][t.dataset.campoOrigen] = t.type === 'checkbox' ? t.checked : t.value;
    if (evento === 'change' && t.dataset.campoOrigen === 'formato') {                    // cambia la dirección y el ejemplo
      if (t.value !== 'generico') orgEdit[id].puede_comandar = false;                    // un nodo LoRaWAN no se comanda
      pintarOrigenes(); return;
    }
    if (evento === 'change' && t.dataset.campoOrigen === 'puede_comandar') { pintarOrigenes(); return; }   // aparece (o se va) el vencimiento
  } else if (t.dataset.campo && t.dataset.i != null) {
    const c = orgEdit[id].canales[Number(t.dataset.i)];
    if (!c) return;
    c[t.dataset.campo] = t.type === 'checkbox' ? t.checked : t.value;
    if (evento === 'change' && (t.dataset.campo === 'sensor' || t.dataset.campo === 'modo')) { pintarOrigenes(); return; }   // «(ya asignado)»; el pulso solo va con el modo pulso
  } else return;
  orgActualizarBoton(id);
}));

ORG_LISTA.addEventListener('click', async ev => {
  const b = ev.target.closest('[data-org-accion]');
  if (!b) return;
  const id = b.dataset.org, accion = b.dataset.orgAccion, o = orgDatos.origenes.find(x => x.id === id);
  const estado = document.getElementById('config-iot-origenes-estado');
  if (!o || !orgEdit[id]) return;
  if (accion === 'copiar-url') return orgCopiar(orgUrl(o), b);
  if (accion === 'copiar-curl') return orgCopiar(orgCurl(o), b);
  if (accion === 'canal-an' || accion === 'canal-dig') {
    const analogico = accion === 'canal-an';
    const nuevo = { clave: '', grupo: analogico ? 'entrada_analogica' : 'entrada_digital', nombre: '', factor: '', offset: '', sensor: '' };
    if (orgEdit[id].tipo === 'modbus_tcp') {     // la función es un desplegable (arranca en la primera); la dirección y el tipo de dato, a elegir
      Object.assign(nuevo, { funcion: (analogico ? orgDatos.funciones_analogica : orgDatos.funciones_entrada)[0], direccion: '',
        unit_id: '', tipo_dato: '', invertido: false });
    }
    orgEdit[id].canales.push(nuevo);
    return pintarOrigenes();
  }
  if (accion === 'canal-sal') {
    orgEdit[id].canales.push({ clave: '', grupo: 'salida', nombre: '', factor: '', offset: '', sensor: '', modo: '', pulso: '' });
    return pintarOrigenes();
  }
  if (accion === 'borrar-canal') {
    orgEdit[id].canales.splice(Number(b.dataset.i), 1);
    return pintarOrigenes();
  }
  try {
    if (accion === 'guardar') {
      const e = orgEdit[id];
      estado.textContent = 'Guardando…';
      const ventana = e.ventana.trim() === '' ? null : Number(e.ventana);
      const comunes = c => ({ clave: c.clave.trim(), grupo: c.grupo, nombre: c.nombre,
        factor: c.factor.trim().replace(',', '.'), offset: c.offset.trim().replace(',', '.'), sensor: c.sensor || null });
      // Los números van como texto: uno mal escrito tiene que rechazarlo el servidor, no convertirse en vacío (= el valor de siempre).
      const cuerpo = e.tipo === 'modbus_tcp'
        ? { nombre: e.nombre, host: e.host.trim(), port: e.port.trim(), unit_id: e.unit_id.trim(), ventana_lectura_min: ventana,
            canales: e.canales.map(c => ({ ...comunes(c), funcion: c.funcion, direccion: c.direccion.trim(), unit_id: c.unit_id.trim(),
              tipo_dato: c.tipo_dato || null, invertido: !!c.invertido })) }
        : { nombre: e.nombre, formato: e.formato, ventana_lectura_min: ventana, puede_comandar: !!e.puede_comandar,
            vencimiento_orden_s: !e.puede_comandar || e.vencimiento.trim() === '' ? null : Number(e.vencimiento),
            canales: e.canales.map(c => c.grupo === 'salida'
              ? { clave: c.clave.trim(), grupo: 'salida', nombre: c.nombre, modo: c.modo || null,
                  pulso_s: c.modo === 'pulso' ? c.pulso.trim().replace(',', '.') : null }
              : comunes(c)) };
      await pedirJSON('/api/iot/origenes/' + encodeURIComponent(id), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo),
      });
      orgOriginal[id] = JSON.stringify(e);      // lo guardado deja de contar como «cambiado» aunque falle la relectura
      await cargarOrigenes();
      await orgRefrescarSensores();
      estado.textContent = '✔ Guardado.';
    } else if (accion === 'orden') {
      const canal = b.dataset.canal, que = b.dataset.orden;
      const texto = { pulso: 'un PULSO en', prender: 'PRENDER', apagar: 'APAGAR' }[que] || que;
      if (!confirm('Esto activa un equipo real: ' + texto + ' «' + canal + '» de «' + o.nombre + '». El equipo lo hace cuando consulta sus órdenes. ¿Seguir?')) return;
      await pedirJSON('/api/iot/origenes/' + encodeURIComponent(id) + '/ordenes', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ canal: canal, accion: que }),
      });
      await cargarOrigenes();
      estado.textContent = '✔ Orden enviada: queda pendiente hasta que el equipo la consulte.';
      orgVigilarOrdenes();
    } else if (accion === 'cancelar-orden') {
      const n = b.dataset.ordenId;
      if (!confirm('¿Cancelar la orden n.º ' + n + '? Si el equipo ya la levantó, puede haberla ejecutado igual (queda «sin confirmar»).')) return;
      await pedirJSON('/api/iot/origenes/' + encodeURIComponent(id) + '/ordenes/' + encodeURIComponent(n), { method: 'DELETE' });
      await cargarOrigenes();
      estado.textContent = '✔ Orden cancelada.';
    } else if (accion === 'token') {
      if (!confirm('El token anterior deja de servir YA: el equipo no va a poder mandar datos hasta que le cargues el nuevo. ¿Seguir?')) return;
      const r = await pedirJSON('/api/iot/origenes/' + encodeURIComponent(id) + '/token', { method: 'POST' });
      orgToken = { nombre: o.nombre, token: r.token };
      pintarTokenOrigen();
      estado.textContent = '';
    } else if (accion === 'eliminar') {
      if (!confirm('¿Eliminar el equipo «' + o.nombre + '»? Deja de recibir sus datos. Lo ya guardado de sus sensores no se borra.')) return;
      await pedirJSON('/api/iot/origenes/' + encodeURIComponent(id), { method: 'DELETE' });
      delete orgEdit[id];
      await cargarOrigenes();
      await orgRefrescarSensores();
      estado.textContent = '✔ Equipo eliminado.';
    }
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;     // lo escrito queda como está para corregirlo
  }
});

document.getElementById('config-iot-origenes-token').addEventListener('click', ev => {
  const accion = ev.target.dataset.tokenAccion;
  if (accion === 'copiar' && orgToken) orgCopiar(orgToken.token, ev.target);
  if (accion === 'cerrar') { orgToken = null; pintarTokenOrigen(); }
});

function orgCerrarAlta() {
  document.getElementById('config-iot-origenes-nuevo').style.display = 'none';
  ['nombre', 'ventana', 'host', 'port', 'unit'].forEach(k => { document.getElementById('config-iot-origenes-nuevo-' + k).value = ''; });
  document.getElementById('config-iot-origenes-nuevo-tipo').value = 'http';
  orgAltaSegunTipo();
}
// El alta pide otros datos según el tipo: formato para HTTP; IP, puerto y unit ID para Modbus.
function orgAltaSegunTipo() {
  const tipo = document.getElementById('config-iot-origenes-nuevo-tipo').value;
  document.querySelectorAll('#config-iot-origenes-nuevo [data-nuevo]').forEach(el => {
    el.style.display = el.dataset.nuevo === tipo ? '' : 'none';
  });
}
document.getElementById('config-iot-origenes-nuevo-tipo').addEventListener('change', orgAltaSegunTipo);
orgAltaSegunTipo();      // el navegador puede restaurar el desplegable en «Modbus» al recargar: los campos tienen que coincidir
document.getElementById('config-iot-origenes-agregar').addEventListener('click', () => {
  document.getElementById('config-iot-origenes-nuevo').style.display = 'flex';
  document.getElementById('config-iot-origenes-nuevo-nombre').focus();
});
document.getElementById('config-iot-origenes-cancelar').addEventListener('click', orgCerrarAlta);
document.getElementById('config-iot-origenes-actualizar').addEventListener('click', cargarOrigenes);
document.getElementById('config-iot-origenes-crear').addEventListener('click', async () => {
  const estado = document.getElementById('config-iot-origenes-estado');
  const ventana = document.getElementById('config-iot-origenes-nuevo-ventana').value.trim();
  estado.textContent = 'Creando…';
  try {
    const tipo = document.getElementById('config-iot-origenes-nuevo-tipo').value;
    const dato = k => document.getElementById('config-iot-origenes-nuevo-' + k).value.trim();
    const cuerpo = { tipo, nombre: document.getElementById('config-iot-origenes-nuevo-nombre').value,
      ventana_lectura_min: ventana === '' ? null : Number(ventana) };
    if (tipo === 'modbus_tcp') Object.assign(cuerpo, { host: dato('host'), port: dato('port'), unit_id: dato('unit') });
    else cuerpo.formato = dato('formato');
    const r = await pedirJSON('/api/iot/origenes', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo),
    });
    if (r.token) orgToken = { nombre: r.origen.nombre, token: r.token };     // solo los equipos HTTP tienen token
    orgCerrarAlta();
    await cargarOrigenes();
    estado.textContent = r.token ? '✔ Equipo creado. Copiá el token de arriba: no se vuelve a mostrar.'
      : '✔ Equipo creado. Agregale los canales que querés leer.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

// --- Entradas analógicas (4-20 mA) del M300 -> vúmetros del panel IoT --------
// El servidor manda la configuración guardada MÁS la lectura en vivo de cada entrada. Lo que se está editando vive
// aparte (anaActual) para que el refresco de cada 3 s solo toque la columna «En vivo» y nunca pise lo que se escribe.
let anaCanales = [];
let anaSensores = [];
let anaActual = {};
let anaOriginal = '';
let anaTimer = null;
const ANA_REFRESCO_MS = 3000;
const ANA_CAMPOS = ['sensor', 'direccion', 'raw_4', 'raw_20', 'min', 'max'];

function anaTexto(v) { return v == null ? '' : String(v); }

function anaEnVivo(c) {
  if (c.raw == null) return 'sin lectura';
  if (c.sin_senal) return `${c.raw} · ⚠ sin señal (${String(c.ma).replace('.', ',')} mA)`;
  if (c.ma == null) return `${c.raw} · sin calibrar`;
  const sens = anaSensores.find(s => s.clave === c.sensor);
  const valor = c.valor == null ? '' : ` · ${fmt(c.valor)}${sens && sens.unidad ? ' ' + sens.unidad : ''}`;
  return `${c.raw} · ${String(c.ma).replace('.', ',')} mA${valor}`;
}

function anaCambiado() { return JSON.stringify(anaActual) !== anaOriginal; }

function pintarAnalogicas() {
  const t = document.getElementById('config-iot-ana-tabla');
  const num = (c, campo, ancho, ph) => `<input type="number" step="any" data-ana="${campo}"
      value="${escHtml(anaTexto(anaActual[c.clave][campo]))}" placeholder="${escHtml(ph || '')}"
      style="width:${ancho}px;padding:6px">`;
  t.innerHTML = `
    <thead><tr><th>Entrada</th><th>Sensor</th><th>Dirección Modbus (3X)</th><th>Crudo a 4 mA</th>
      <th>Crudo a 20 mA</th><th>Valor a 4 mA</th><th>Valor a 20 mA</th><th>En vivo (crudo · mA · valor)</th>
      <th></th></tr></thead>
    <tbody>${anaCanales.map(c => {
      const a = anaActual[c.clave];
      const s = anaSensores.find(x => x.clave === a.sensor);
      return `<tr data-clave="${escHtml(c.clave)}">
        <td>${escHtml(c.label)}</td>
        <td><select data-ana="sensor" style="padding:6px">
          <option value="">— sin asignar —</option>
          ${anaSensores.map(x => `<option value="${escHtml(x.clave)}"${x.clave === a.sensor ? ' selected' : ''}>${escHtml(x.label)}</option>`).join('')}
        </select></td>
        <td>${num(c, 'direccion', 90)}</td>
        <td style="white-space:nowrap">${num(c, 'raw_4', 90)} <button class="secundario" data-tomar="raw_4">tomar</button></td>
        <td style="white-space:nowrap">${num(c, 'raw_20', 90)} <button class="secundario" data-tomar="raw_20">tomar</button></td>
        <td>${num(c, 'min', 80, s ? String(s.min) : '')}</td>
        <td>${num(c, 'max', 80, s ? String(s.max) : '')}</td>
        <td data-vivo>${escHtml(anaEnVivo(c))}</td>
        <td><button class="secundario" data-microamperios="1">Escala en µA</button></td>
      </tr>`;
    }).join('')}</tbody>`;
  document.getElementById('config-iot-ana-guardar').disabled = !anaCambiado();
}

function pintarAnalogicasEnVivo() {
  anaCanales.forEach(c => {
    const td = document.querySelector(`#config-iot-ana-tabla tr[data-clave="${c.clave}"] [data-vivo]`);
    if (td) td.textContent = anaEnVivo(c);
  });
}

async function cargarAnalogicas(reiniciarEdicion) {
  const estado = document.getElementById('config-iot-ana-estado');
  try {
    const d = await pedirJSON('/api/iot/analogicas');
    anaCanales = d.canales || [];
    anaSensores = d.sensores || [];
    if (reiniciarEdicion || !Object.keys(anaActual).length) {
      anaActual = {};
      anaCanales.forEach(c => {
        anaActual[c.clave] = {};
        ANA_CAMPOS.forEach(k => { anaActual[c.clave][k] = anaTexto(c[k]); });
      });
      anaOriginal = JSON.stringify(anaActual);
      pintarAnalogicas();
      estado.textContent = '';
    } else {
      pintarAnalogicasEnVivo();
    }
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
  clearInterval(anaTimer);
  anaTimer = setInterval(() => {
    // Solo mientras se mira esta tarjeta: no vale la pena pegarle al servidor cada 3 s desde otra pestaña.
    if (document.hidden || document.getElementById('config-iot-canales-card').hidden) return;
    cargarAnalogicas(false);
  }, ANA_REFRESCO_MS);
}

document.getElementById('config-iot-ana-tabla').addEventListener('input', ev => {
  const campo = ev.target.dataset.ana;
  const clave = ev.target.closest('tr') && ev.target.closest('tr').dataset.clave;
  if (!campo || !clave) return;
  anaActual[clave][campo] = ev.target.value;
  document.getElementById('config-iot-ana-guardar').disabled = !anaCambiado();
});

// El desplegable de sensor cambia los rangos que se sugieren, así que se vuelve a dibujar la tabla.
document.getElementById('config-iot-ana-tabla').addEventListener('change', ev => {
  if (ev.target.dataset.ana !== 'sensor') return;
  const fila = ev.target.closest('tr');
  if (fila) anaActual[fila.dataset.clave].sensor = ev.target.value;   // se anota ANTES de redibujar, o se pierde
  pintarAnalogicas();
});

document.getElementById('config-iot-ana-tabla').addEventListener('click', ev => {
  const fila = ev.target.closest('tr');
  const clave = fila && fila.dataset.clave;
  if (!clave) return;
  const estado = document.getElementById('config-iot-ana-estado');
  if (ev.target.dataset.tomar) {
    const c = anaCanales.find(x => x.clave === clave);
    if (!c || c.raw == null) { estado.textContent = 'Esa entrada todavía no tiene lectura: revisá la dirección Modbus.'; return; }
    anaActual[clave][ev.target.dataset.tomar] = String(c.raw);
    estado.textContent = '';
    pintarAnalogicas();
  } else if (ev.target.dataset.microamperios) {
    anaActual[clave].raw_4 = '4000';
    anaActual[clave].raw_20 = '20000';
    pintarAnalogicas();
  }
});

document.getElementById('config-iot-ana-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-iot-ana-estado');
  estado.textContent = 'Guardando…';
  // Las direcciones largas del M300 (30001…39999) el servidor las guarda como la de protocolo (30001 -> 0).
  const convertidas = Object.values(anaActual).map(c => Number(c.direccion))
    .filter(d => d >= 30001 && d <= 39999).map(d => `${d} → ${d - 30001}`);
  try {
    await pedirJSON('/api/iot/analogicas', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ canales: anaActual }),
    });
    await cargarAnalogicas(true);   // vuelve a leer: el servidor completa el rango en blanco con el del sensor
    estado.textContent = '✔ Guardado.' + (convertidas.length ? ` Direcciones convertidas: ${convertidas.join(', ')}.` : '');
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

// --- Vúmetros del panel IoT: estilo, escala y zonas de color de cada sensor -------
let vuSensores = [];
let vuActual = {};
let vuOriginal = '';
const VU_CAMPOS = ['estilo', 'min', 'max', 'rojo_bajo', 'amarillo_bajo', 'amarillo_alto', 'rojo_alto'];

async function cargarVumetrosConfig() {
  const estado = document.getElementById('config-iot-vu-estado');
  try {
    const d = await pedirJSON('/api/iot/vumetros');
    vuSensores = d.sensores || [];
    vuActual = {};
    vuSensores.forEach(s => {
      vuActual[s.clave] = {};
      VU_CAMPOS.forEach(k => { vuActual[s.clave][k] = anaTexto(s[k]); });
    });
    vuOriginal = JSON.stringify(vuActual);
    pintarVumetrosConfig();
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function pintarVumetrosConfig() {
  const num = (s, campo, ancho, ph) => `<input type="number" step="any" data-vu="${campo}" style="width:${ancho}px;padding:6px"
      value="${escHtml(anaTexto(vuActual[s.clave][campo]))}" placeholder="${escHtml(ph || '')}">`;
  document.getElementById('config-iot-vu-tabla').innerHTML = `
    <thead><tr><th>Sensor</th><th>Estilo</th><th>Dial desde</th><th>Dial hasta</th><th>Rojo si baja de</th>
      <th>Amarillo si baja de</th><th>Amarillo si sube de</th><th>Rojo si sube de</th></tr></thead>
    <tbody>${vuSensores.map(s => `<tr data-clave="${escHtml(s.clave)}">
      <td>${escHtml(s.label)}${s.unidad ? ` <span class="aviso">(${escHtml(s.unidad)})</span>` : ''}</td>
      <td><select data-vu="estilo" style="padding:6px">
        <option value="digital"${vuActual[s.clave].estilo !== 'analogico' ? ' selected' : ''}>Digital (número)</option>
        <option value="analogico"${vuActual[s.clave].estilo === 'analogico' ? ' selected' : ''}>Analógico (dial)</option>
      </select></td>
      <td>${num(s, 'min', 80, String(s.escala_defecto.min))}</td>
      <td>${num(s, 'max', 80, String(s.escala_defecto.max))}</td>
      <td>${num(s, 'rojo_bajo', 90)}</td><td>${num(s, 'amarillo_bajo', 90)}</td>
      <td>${num(s, 'amarillo_alto', 90)}</td><td>${num(s, 'rojo_alto', 90)}</td>
    </tr>`).join('')}</tbody>`;
  document.getElementById('config-iot-vu-guardar').disabled = JSON.stringify(vuActual) === vuOriginal;
}

// 'input' y 'change' a la vez: el desplegable dispara los dos, el campo numérico solo 'input'.
['input', 'change'].forEach(evento => document.getElementById('config-iot-vu-tabla').addEventListener(evento, ev => {
  const campo = ev.target.dataset.vu, fila = ev.target.closest('tr');
  if (!campo || !fila) return;
  vuActual[fila.dataset.clave][campo] = ev.target.value;
  document.getElementById('config-iot-vu-guardar').disabled = JSON.stringify(vuActual) === vuOriginal;
}));

document.getElementById('config-iot-vu-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-iot-vu-estado');
  estado.textContent = 'Guardando…';
  try {
    await pedirJSON('/api/iot/vumetros', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sensores: vuActual }),
    });
    await cargarVumetrosConfig();
    iotSensoresUltimo = '';       // que el panel IoT se redibuje con lo nuevo en el próximo refresco
    estado.textContent = '✔ Guardado.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

// --- Sensores del tambo: la lista dinámica (analógicos, alarmas e indicadores digitales) -------------------------
let senLista = [];
let senOriginal = '';
let senEntradas = [];
let senAsignados = [];
let senAsignadosOrigen = {};   // sensor -> nombre del equipo (origen HTTP) que lo alimenta
const SEN_COLORES = [['neutro', 'sin color'], ['verde', 'verde'], ['amarillo', 'amarillo'], ['rojo', 'rojo']];

async function cargarSensoresConfig() {
  const estado = document.getElementById('config-iot-sen-estado');
  try {
    const d = await pedirJSON('/api/iot/sensores');
    senLista = d.sensores || [];
    senEntradas = d.entradas || [];
    senAsignados = d.asignados || [];
    senAsignadosOrigen = d.asignados_origen || {};
    senOriginal = JSON.stringify(senLista);
    pintarSensoresConfig();
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

function pintarSensoresConfig() {
  const campo = (i, k, valor, ancho, tipo, extra) => `<input type="${tipo || 'text'}" ${tipo === 'number' ? 'step="any"' : ''}
      data-i="${i}" data-sen="${k}" value="${escHtml(valor == null ? '' : String(valor))}" ${extra || ''}
      style="width:${ancho}px;padding:6px">`;
  const colores = (i, k, actual, bloqueado) => `<select data-i="${i}" data-sen="${k}" style="padding:6px"${bloqueado ? ' disabled' : ''}>
      ${SEN_COLORES.map(([v, t]) => `<option value="${v}"${actual === v ? ' selected' : ''}>${t}</option>`).join('')}</select>`;
  document.getElementById('config-iot-sen-lista').innerHTML = senLista.map((s, i) => {
    const enOrigen = s.clave && senAsignadosOrigen[s.clave];
    const enUso = s.clave && (senAsignados.includes(s.clave) || enOrigen);
    const borrar = `<button class="secundario" type="button" data-i="${i}" data-sen-borrar="1"
        ${enUso ? 'disabled title="Tiene una entrada asignada: sacalo de ahí primero"' : 'title="Sacar este sensor"'}>✕</button>`;
    // Las entradas digitales: las del M300 y las de cada equipo que manda por HTTP, cada grupo con su nombre. Una entrada
    // que el sensor tiene guardada y ya no existe (se sacó el canal o el equipo) se ve igual, marcada, en vez de desaparecer.
    const opcionEntrada = (e, texto) => `<option value="${escHtml(e.clave)}"${s.entrada === e.clave ? ' selected' : ''}>${escHtml(texto)}</option>`;
    const gruposOrigen = {};
    senEntradas.filter(e => e.origen).forEach(e => {
      (gruposOrigen[e.origen] = gruposOrigen[e.origen] || { nombre: e.origen_nombre || e.origen, filas: [] }).filas.push(opcionEntrada(e, e.label));
    });
    const delM300 = senEntradas.filter(e => !e.origen)
      .map(e => opcionEntrada(e, e.numero + '. ' + e.label.replace(/^Entrada \d+/, 'Entrada'))).join('');
    const opcionesEntrada = '<option value="">(sin entrada)</option>'
      + (Object.keys(gruposOrigen).length ? '<optgroup label="Equipo principal (M300)">' + delM300 + '</optgroup>' : delM300)
      + Object.values(gruposOrigen).map(g => '<optgroup label="' + escHtml(g.nombre) + '">' + g.filas.join('') + '</optgroup>').join('')
      + (s.entrada && !senEntradas.some(e => e.clave === s.entrada)
        ? '<option value="' + escHtml(s.entrada) + '" selected>⚠ ' + escHtml(s.entrada) + ' (ya no existe)</option>' : '');
    const lugar = `<span class="sen-asa" data-i="${i}" title="Arrastrá para cambiar de lugar (el orden de acá es el del panel)"
        style="cursor:grab;font-size:18px;line-height:1;user-select:none;padding:0 4px">⠿</span>
      <span style="display:flex;flex-direction:column;gap:2px">
        <button class="secundario" type="button" data-i="${i}" data-sen-mover="-1" style="padding:0 6px;line-height:1.1" title="Subir un lugar"${i === 0 ? ' disabled' : ''}>▲</button>
        <button class="secundario" type="button" data-i="${i}" data-sen-mover="1" style="padding:0 6px;line-height:1.1" title="Bajar un lugar"${i === senLista.length - 1 ? ' disabled' : ''}>▼</button></span>
      <label class="aviso" style="margin:0" title="Cuánto lugar ocupa la tarjeta en el panel: chico = solo la cifra, grande = el doble con el dial grande">Tamaño
        <select data-i="${i}" data-sen="tamano" style="padding:6px">
          ${[['grande', 'Grande'], ['mediano', 'Mediano'], ['chico', 'Chico']].map(([v, t]) =>
            `<option value="${v}"${(s.tamano || 'mediano') === v ? ' selected' : ''}>${t}</option>`).join('')}</select></label>`;
    const base = `${lugar}<label class="aviso" style="margin:0">Nombre ${campo(i, 'label', s.label, 190, 'text', 'maxlength="40"')}</label>`;
    if (s.tipo === 'analogico') {
      return `<div class="sen-fila" data-i="${i}" style="border:1px solid var(--border);border-radius:8px;padding:10px;display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        ${base}
        <span class="aviso" style="min-width:70px;font-weight:600;margin:0">Analógico</span>
        ${enOrigen ? `<span class="aviso" style="margin:0">asignado en ${escHtml(enOrigen)}</span>` : ''}
        <label class="aviso" style="margin:0">Unidad ${campo(i, 'unidad', s.unidad, 64, 'text', 'maxlength="12"')}</label>
        <label class="aviso" style="margin:0">Dial desde ${campo(i, 'min', s.min, 74, 'number')}</label>
        <label class="aviso" style="margin:0">hasta ${campo(i, 'max', s.max, 74, 'number')}</label>
        ${borrar}</div>`;
    }
    const alarma = s.rol === 'alarma', equipo = s.rol === 'estado';
    // La prioridad de los estados de equipo es el orden de la lista: si dos están activos a la vez, gana el de más arriba.
    const orden = equipo ? '<span class="aviso" style="margin:0" title="Si dos estados están activos a la vez, gana el que está más arriba en la lista">↑ gana el de arriba</span>' : '';
    return `<div class="sen-fila" data-i="${i}" style="border:1px solid var(--border);border-radius:8px;padding:10px;display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        ${base}
        <span class="aviso" style="min-width:70px;font-weight:600;margin:0">Digital</span>
        <select data-i="${i}" data-sen="rol" style="padding:6px">
          <option value="alarma"${alarma ? ' selected' : ''}>Alarma</option>
          <option value="indicador"${s.rol === 'indicador' ? ' selected' : ''}>Indicador</option>
          <option value="estado"${equipo ? ' selected' : ''}>Estado de un equipo</option></select>
        ${equipo ? `<label class="aviso" style="margin:0" title="Lo que dice el cartel de la rotativa mientras este equipo está activo">Cartel ${campo(i, 'estado_nombre', s.estado_nombre, 120, 'text', 'maxlength="24" placeholder="(igual al nombre)"')}</label>` : ''}
        <label class="aviso" style="margin:0">Entrada <select data-i="${i}" data-sen="entrada" style="padding:6px;min-width:150px">
          ${opcionesEntrada}
        </select></label>
        <label class="aviso" style="margin:0">Activo dice ${campo(i, 'texto_activo', s.texto_activo, 110, 'text', 'maxlength="24"')}</label>
        ${equipo ? '' : colores(i, 'color_activo', s.color_activo, alarma)}
        <label class="aviso" style="margin:0">Inactivo dice ${campo(i, 'texto_inactivo', s.texto_inactivo, 110, 'text', 'maxlength="24"')}</label>
        ${equipo ? '' : colores(i, 'color_inactivo', s.color_inactivo, alarma)}
        <label class="aviso" style="margin:0"><input type="checkbox" data-i="${i}" data-sen="invertido"${s.invertido ? ' checked' : ''}> Contacto NC</label>
        ${equipo ? '' : `<label class="aviso" style="margin:0"><input type="checkbox" data-i="${i}" data-sen="avisar"${s.avisar ? ' checked' : ''}> Avisar</label>`}
        ${orden}${borrar}</div>`;
  }).join('') || '<div class="aviso">No hay sensores. Agregá uno con los botones de abajo.</div>';
  document.getElementById('config-iot-sen-guardar').disabled = JSON.stringify(senLista) === senOriginal;
}

// 'input' y 'change': los campos de texto disparan solo 'input'; los desplegables y casillas, 'change'.
['input', 'change'].forEach(evento => document.getElementById('config-iot-sen-lista').addEventListener(evento, ev => {
  const k = ev.target.dataset.sen, i = ev.target.dataset.i;
  if (!k || i == null || ev.target.dataset.senBorrar) return;
  const s = senLista[Number(i)];
  if (!s) return;
  if (ev.target.type === 'checkbox') s[k] = ev.target.checked;
  else s[k] = ev.target.value;
  if (k === 'rol' && evento === 'change') {
    // Una alarma es siempre roja/verde; al pasar a indicador los colores quedan como estaban; un estado de equipo no
    // lleva color ni aviso.
    if (s.rol === 'alarma') { s.color_activo = 'rojo'; s.color_inactivo = 'verde'; s.avisar = true; }
    if (s.rol === 'estado') { s.color_activo = 'neutro'; s.color_inactivo = 'neutro'; s.avisar = false; }
    pintarSensoresConfig();
    return;
  }
  document.getElementById('config-iot-sen-guardar').disabled = JSON.stringify(senLista) === senOriginal;
}));

document.getElementById('config-iot-sen-lista').addEventListener('click', ev => {
  if (ev.target.dataset.senMover) {
    const i = Number(ev.target.dataset.i), j = i + Number(ev.target.dataset.senMover);
    if (!senLista[j]) return;
    [senLista[i], senLista[j]] = [senLista[j], senLista[i]];
    pintarSensoresConfig();
    return;
  }
  if (!ev.target.dataset.senBorrar) return;
  senLista.splice(Number(ev.target.dataset.i), 1);
  pintarSensoresConfig();
});

// Arrastrar y soltar: la fila solo se puede agarrar del asa (⠿), para no pelearse con los campos de texto.
(() => {
  const lista = document.getElementById('config-iot-sen-lista');
  let origen = null;
  const fila = el => el.closest('.sen-fila');
  const limpiar = () => lista.querySelectorAll('.sen-fila').forEach(f => { f.style.outline = ''; f.draggable = false; });
  lista.addEventListener('mousedown', ev => { const f = ev.target.closest('.sen-asa') && fila(ev.target); if (f) f.draggable = true; });
  lista.addEventListener('dragstart', ev => {
    const f = fila(ev.target);
    if (!f || !f.draggable) return;
    origen = Number(f.dataset.i);
    ev.dataTransfer.effectAllowed = 'move';
    ev.dataTransfer.setData('text/plain', String(origen));
  });
  lista.addEventListener('dragover', ev => {
    const f = origen != null && fila(ev.target);
    if (!f) return;
    ev.preventDefault();
    lista.querySelectorAll('.sen-fila').forEach(x => { x.style.outline = ''; });
    f.style.outline = '2px solid var(--accent)';
  });
  lista.addEventListener('drop', ev => {
    const f = origen != null && fila(ev.target);
    if (!f) return;
    ev.preventDefault();
    const destino = Number(f.dataset.i);
    const [movido] = senLista.splice(origen, 1);
    senLista.splice(destino, 0, movido);
    origen = null;
    pintarSensoresConfig();
  });
  lista.addEventListener('dragend', () => { origen = null; limpiar(); });
})();

document.getElementById('config-iot-sen-agregar-an').addEventListener('click', () => {
  senLista.push({ label: '', tipo: 'analogico', unidad: '', min: 0, max: 100 });
  pintarSensoresConfig();
});

document.getElementById('config-iot-sen-agregar-dig').addEventListener('click', () => {
  senLista.push({ label: '', tipo: 'digital', rol: 'alarma', entrada: '', invertido: false, texto_activo: '',
    texto_inactivo: '', color_activo: 'rojo', color_inactivo: 'verde', avisar: true });
  pintarSensoresConfig();
});

document.getElementById('config-iot-sen-agregar-est').addEventListener('click', () => {
  senLista.push({ label: '', tipo: 'digital', rol: 'estado', entrada: '', invertido: false, estado_nombre: '',
    texto_activo: '', texto_inactivo: '', color_activo: 'neutro', color_inactivo: 'neutro', avisar: false });
  pintarSensoresConfig();
});

document.getElementById('config-iot-sen-guardar').addEventListener('click', async () => {
  const estado = document.getElementById('config-iot-sen-estado');
  estado.textContent = 'Guardando…';
  try {
    await pedirJSON('/api/iot/sensores', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sensores: senLista }),
    });
    await Promise.all([cargarSensoresConfig(), cargarAnalogicas(true), cargarVumetrosConfig()]);
    iotSensoresUltimo = '';       // que el panel IoT se redibuje con lo nuevo en el próximo refresco
    estado.textContent = '✔ Guardado.';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
});

