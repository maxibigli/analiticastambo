// ---------------------------------------------------------------------------
// Entrega de Leche › «Despachos de leche»: lo que se carga por Excel o a mano (ver despachos_planilla.py). Dos partes: lo que
// midió el tambo y lo que informó la usina. Se muestra solo si el tambo eligió planilla para alguna de las dos.
// ---------------------------------------------------------------------------
let despParte = 'tambo', despPedido = 0, despFilas = [], despArchivo = null, despEditando = null, despVerAnuladas = false;

const DESP_CAMPOS = {        // campo, rótulo, decimales, de qué partes
  litros: ['Litros', 0, 'tambo usina'], remito: ['Remito', null, 'tambo usina'], tanque: ['Tanque', null, 'tambo'], camion: ['Camión', null, 'tambo'], usina: ['Usina', null, 'tambo usina'],
  temperatura: ['Temperatura (°C)', 1, 'tambo usina'], grasa: ['Grasa (%)', 2, 'tambo usina'],
  proteina: ['Proteína (%)', 2, 'tambo usina'], lactosa: ['Lactosa (%)', 2, 'usina'], rcs: ['Células (miles/ml)', 0, 'tambo usina'],
  ufc: ['Bacterias (miles/ml)', 0, 'tambo usina'], peso: ['Peso (kg)', 0, 'tambo'], dcc: ['DCC', 1, 'tambo'],
  urea: ['Urea', 1, 'tambo usina'], acidez: ['Acidez', 1, 'tambo usina'],
};
const despCampos = () => Object.keys(DESP_CAMPOS).filter(c => DESP_CAMPOS[c][2].includes(despParte));
const despValor = (f, c) => DESP_CAMPOS[c][1] == null ? (f[c] || '—') : entNum(f[c], DESP_CAMPOS[c][1]);
const despUrl = (ruta = '', mas = '') => `/api/despachos${ruta}?tambo=${encodeURIComponent(tamboActual)}&parte=${despParte}${mas}`;
const despCuantas = (n, una, varias) => `${n} ${n === 1 ? una : varias}`;

function despCerrar() {
  despArchivo = null; despEditando = null;
  document.getElementById('desp-archivo').value = '';
  document.getElementById('desp-vista').hidden = true;
  document.getElementById('desp-form').hidden = true;
}

function limpiarDespachos() {
  despPedido++;
  despFilas = [];
  despCerrar();
  document.getElementById('despachos-card').hidden = true;
  delete document.getElementById('despachos-card').dataset.elegida;
  document.getElementById('desp-info').textContent = document.getElementById('desp-aviso').textContent = '';
  document.getElementById('desp-tabla').innerHTML = '';
  document.querySelectorAll('[data-ancla="despachos-card"]').forEach(b => { b.hidden = true; });
}

function pintarDespachos(d) {
  const $ = id => document.getElementById(id), filas = d.filas, vivas = filas.filter(f => !f.anulado_en), anuladas = filas.length - vivas.length;
  const nombre = d.parte === 'tambo' ? 'El tambo' : 'La usina', rango = `del ${valorTarea(d.desde)} al ${valorTarea(d.hasta)}`;
  $('desp-info').textContent = (vivas.length
    ? `${nombre}, ${rango}: ${despCuantas(vivas.length, 'despacho', 'despachos')}, ${entNum(vivas.reduce((a, f) => a + f.litros, 0))} litros.`
    : `No hay nada cargado ${rango}.${d.ultima ? ` Lo último es del ${valorTarea(d.ultima)}.` : ''}`)
    + (d.usa[d.parte] ? '' : ` Lo que cargues acá no se usa hasta elegir la planilla en Configuración, ${d.parte === 'tambo' ? 'Caudalímetro' : 'Usina láctea'}.`);
  $('desp-anuladas').hidden = !anuladas;
  $('desp-anuladas').textContent = despVerAnuladas ? 'Ocultar las anuladas' : `Ver ${despCuantas(anuladas, 'anulada', 'anuladas')}`;
  const ver = (despVerAnuladas ? filas : vivas).slice().reverse();
  // Las columnas sin ningún dato no se muestran.
  const col = despCampos().filter(c => c === 'litros' || ver.some(f => f[c] != null && f[c] !== ''));
  const texto = c => DESP_CAMPOS[c][1] == null ? ' class="texto"' : '';
  $('desp-tabla').innerHTML = !ver.length ? '' : `<div class="rend-tabla rcs-lista"><table class="lac-table rcs-tabla"><thead><tr><th>Fecha</th>${
    col.map(c => `<th${texto(c)}>${DESP_CAMPOS[c][0]}</th>`).join('')}<th></th></tr></thead><tbody>${ver.map(f =>
    `<tr class="${f.anulado_en ? 'desp-anulada' : ''}"><td>${escHtml(valorTarea(f.fecha))}</td>${
      col.map(c => `<td${texto(c)}>${escHtml(despValor(f, c))}</td>`).join('')}<td class="desp-acciones">${f.anulado_en
      ? `<button type="button" class="secundario" data-desp="volver" data-id="${Number(f.id)}">Restaurar</button>`
      : `<button type="button" class="secundario" data-desp="editar" data-id="${Number(f.id)}">Corregir</button>
         <button type="button" class="secundario" data-desp="anular" data-id="${Number(f.id)}">Anular</button>`}</td></tr>`).join('')}</tbody></table></div>`;
}

async function cargarDespachos() {
  const $ = id => document.getElementById(id), pedido = ++despPedido, tambo = tamboActual;
  const vigente = () => pedido === despPedido && tambo === tamboActual;
  const rango = ($('desp-desde').value ? `&desde=${$('desp-desde').value}` : '') + ($('desp-hasta').value ? `&hasta=${$('desp-hasta').value}` : '');
  try {
    const d = await pedirJSON(despUrl('', rango));
    if (!vigente()) return;
    const alguna = d.usa.tambo || d.usa.usina;
    $('despachos-card').hidden = !alguna;
    document.querySelectorAll('[data-ancla="despachos-card"]').forEach(b => { b.hidden = !alguna; });
    if (!alguna) return;
    if (!d.usa[despParte] && !$('despachos-card').dataset.elegida) {       // abre en la parte que el tambo usa
      despParte = despParte === 'tambo' ? 'usina' : 'tambo';
      return cargarDespachos();
    }
    document.querySelectorAll('#desp-parte [data-parte]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.parte === despParte)));
    $('desp-modelo').href = despUrl('/modelo');
    $('desp-desde').value = d.desde; $('desp-hasta').value = d.hasta;
    despFilas = d.filas;
    pintarDespachos(d);
  } catch (e) {
    if (!vigente()) return;
    $('desp-tabla').innerHTML = '';
    $('desp-info').textContent = 'No se pudo leer lo cargado: ' + e.message;
  }
}

// Lo que ya está dibujado abajo sale de lo que se acaba de cargar.
function despRecalcular() {
  if (!document.getElementById('cicla-cuerpo').hidden) cargarCicla();
  if (compararCalculado) cargarComparar();
  if (!document.getElementById('balance-cuerpo').hidden) cargarBalance();
  if (despParte === 'usina') cargarLaser();
}

async function despMandar(url, opts, seguir) {
  const aviso = document.getElementById('desp-aviso'), tambo = tamboActual, parte = despParte;
  const botones = document.querySelectorAll('#despachos-card button');
  botones.forEach(b => { b.disabled = true; });
  aviso.textContent = '';
  try {
    const d = await pedirJSON(url, opts);
    if (tambo === tamboActual && parte === despParte) await seguir(d, aviso);
  } catch (e) {
    if (tambo === tamboActual && parte === despParte) aviso.textContent = e.message;
  } finally {
    botones.forEach(b => { b.disabled = false; });
  }
}
const despJSON = cuerpo => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo) });

function despPintarVista(d) {
  const lista = (titulo, filas) => !filas.length ? '' : `<h4>${titulo}</h4>` + entTabla(['Renglón', 'Fecha', 'Remito', 'Usina', 'Litros', 'Qué cambia'],
    filas.slice(0, 200).map(f => [f.renglon, valorTarea(f.fecha), f.remito || '—', f.usina || '—', entNum(f.litros), (f.cambios || []).join(', ') || '—']), 4)
    + (filas.length > 200 ? `<p class="rend-que">Y ${filas.length - 200} más.</p>` : '');
  const entran = d.nuevas.length + d.cambian.length;
  const partes = [[d.nuevas.length, 'nueva', 'nuevas'], [d.cambian.length, 'cambia', 'cambian'], [d.iguales.length, 'ya estaba', 'ya estaban'],
    [d.anuladas.length, 'está anulada y no entra', 'están anuladas y no entran'], [d.errores.length, 'tiene un error y no entra', 'tienen un error y no entran']]
    .filter(p => p[0]).map(p => despCuantas(...p));
  document.getElementById('desp-vista-cuerpo').innerHTML = `<p class="rend-que">${partes.length ? escHtml(partes.join(', ')) + '.' : 'El archivo tiene los títulos, pero ninguna fila cargada.'}</p>`
    + (d.errores.length ? '<h4>Con error</h4>' + entTabla(['Renglón', 'Motivo'], d.errores.slice(0, 200).map(e => [e.renglon, e.motivo]), 2) : '')
    + lista('Cambian', d.cambian) + lista('Nuevas', d.nuevas);
  const boton = document.getElementById('desp-confirmar');
  boton.hidden = !entran;
  boton.textContent = `Guardar ${despCuantas(entran, 'fila', 'filas')}`;
  document.getElementById('desp-vista').hidden = false;
}

function despSubir(confirmar) {
  if (!despArchivo) return;
  const cuerpo = new FormData();
  cuerpo.append('archivo', despArchivo);
  despMandar(despUrl('/excel', confirmar ? '&confirmar=1' : ''), { method: 'POST', body: cuerpo }, async (d, aviso) => {
    if (!confirmar) return despPintarVista(d);
    const todas = [...d.nuevas, ...d.cambian].map(f => f.fecha.slice(0, 10)).sort();
    despCerrar();
    if (todas.length) {                       // que se vea lo que se acaba de guardar
      document.getElementById('desp-desde').value = todas[0];
      document.getElementById('desp-hasta').value = todas[todas.length - 1];
    }
    await cargarDespachos();
    aviso.textContent = `Se guardó: ${despCuantas(d.nuevas.length, 'nueva', 'nuevas')} y ${despCuantas(d.cambian.length, 'corregida', 'corregidas')}.`;
    despRecalcular();
  });
}

function despAbrirForm(f) {
  despCerrar();
  despEditando = f ? f.id : null;
  document.getElementById('desp-form-titulo').textContent = f ? 'Corregir el despacho' : 'Cargar un despacho';
  const campo = (id, rotulo, tipo, valor) => `<label class="cfg-campo">${rotulo}<input type="${tipo}" data-campo="${id}" value="${escHtml(valor)}"${
    tipo === 'text' ? ` autocomplete="off"${DESP_CAMPOS[id][1] == null ? '' : ' inputmode="decimal"'}` : ''}></label>`;
  document.getElementById('desp-form-campos').innerHTML = campo('dia', 'Fecha', 'date', f ? f.fecha.slice(0, 10) : hoyISO())
    + campo('hora', 'Hora (si se sabe)', 'time', f ? f.fecha.slice(11) : '')
    + despCampos().map(c => campo(c, DESP_CAMPOS[c][0], 'text', f && f[c] != null ? String(f[c]).replace('.', DESP_CAMPOS[c][1] == null ? '.' : ',') : '')).join('');
  document.getElementById('desp-form').hidden = false;
  document.querySelector('#desp-form-campos [data-campo="dia"]').focus();
}

document.getElementById('desp-form').addEventListener('submit', ev => {
  ev.preventDefault();
  const v = Object.fromEntries([...document.querySelectorAll('#desp-form-campos [data-campo]')].map(i => [i.dataset.campo, i.value.trim()]));
  const previa = despFilas.find(f => f.id === despEditando) || {};
  // Lo que esta parte no muestra se conserva; no se borra por corregir otra cosa.
  const cuerpo = { ...Object.fromEntries(Object.keys(DESP_CAMPOS).map(c => [c, previa[c] ?? null])), ...v,
    parte: despParte, fecha: v.dia + (v.hora ? ' ' + v.hora : '') };
  if (despEditando != null) cuerpo.id = despEditando;
  despMandar(despUrl(), despJSON(cuerpo), async (d, aviso) => {
    despCerrar();
    const $ = id => document.getElementById(id);
    if (v.dia < $('desp-desde').value) $('desp-desde').value = v.dia;
    if (v.dia > $('desp-hasta').value) $('desp-hasta').value = v.dia;
    await cargarDespachos();
    aviso.textContent = 'Se guardó.';
    despRecalcular();
  });
});
document.getElementById('desp-parte').addEventListener('click', ev => {
  const b = ev.target.closest('[data-parte]');
  if (!b) return;
  document.getElementById('despachos-card').dataset.elegida = '1';
  despParte = b.dataset.parte;
  despCerrar();
  document.getElementById('desp-aviso').textContent = '';
  cargarDespachos();
});
document.getElementById('desp-tabla').addEventListener('click', ev => {
  const b = ev.target.closest('[data-desp]');
  if (!b) return;
  const id = Number(b.dataset.id);
  if (b.dataset.desp === 'editar') return despAbrirForm(despFilas.find(f => f.id === id));
  const volver = b.dataset.desp === 'volver';
  despMandar(despUrl('/anular'), despJSON({ id, volver }), async (d, aviso) => {
    await cargarDespachos();
    aviso.textContent = volver ? 'Se restauró.' : 'Se anuló: no cuenta más. Se puede restaurar desde el botón de abajo de la lista.';
    despRecalcular();
  });
});
document.getElementById('desp-archivo').addEventListener('change', ev => {
  const archivo = ev.target.files[0];
  despCerrar();
  despArchivo = archivo || null;
  despSubir(false);
});
document.getElementById('desp-subir').addEventListener('click', () => document.getElementById('desp-archivo').click());
document.getElementById('desp-confirmar').addEventListener('click', () => despSubir(true));
document.getElementById('desp-mano').addEventListener('click', () => despAbrirForm(null));
document.querySelectorAll('#despachos-card [data-desp-cerrar]').forEach(b => b.addEventListener('click', despCerrar));
document.getElementById('desp-anuladas').addEventListener('click', () => { despVerAnuladas = !despVerAnuladas; cargarDespachos(); });
document.getElementById('desp-actualizar').addEventListener('click', cargarDespachos);
