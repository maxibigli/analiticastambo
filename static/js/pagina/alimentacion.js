// --- Alimentación: conciliación de lotes con grupos --------------------------
// `concEstado` es lo último que devolvió el servidor y `concMapeo` lo que el
// usuario viene editando sin guardar. Se mantienen separados a propósito: así
// "Descartar cambios" es volver a pedir, sin estado intermedio raro.
let concEstado = null, concMapeo = null;

const CONC_ESTADOS = {
  ok: ['chip', 'Coincide'],
  revisar: ['chip ambar', 'Revisar'],
  grave: ['chip rojo', 'No coincide'],
  sin_grupos: ['chip violeta', 'Sin grupo'],
};

// Qué grupo está en qué lote, según lo que se está editando ahora.
function concLoteDeGrupo() {
  const m = {};
  (concMapeo.lotes || []).forEach(l => (l.grupos || []).forEach(o => { m[o] = l.lote; }));
  return m;
}

// Asignar un grupo a un lote lo saca de cualquier otro: un grupo en dos lotes
// dejaría su costo ambiguo, y el backend lo rechaza igual.
function concAsignar(lote, oids) {
  concMapeo.lotes.forEach(l => {
    if (l.lote !== lote) l.grupos = (l.grupos || []).filter(o => !oids.includes(o));
  });
  let entrada = concMapeo.lotes.find(l => l.lote === lote);
  if (!entrada) { entrada = { lote, grupos: [], nota: '' }; concMapeo.lotes.push(entrada); }
  entrada.grupos = oids;
  concMapeo.grupos_sin_alimentacion =
    (concMapeo.grupos_sin_alimentacion || []).filter(o => !oids.includes(o));
  concPintar(true);
}

function concPintar(sucio) {
  const d = concEstado, r = d.resumen || {};
  const asignado = concLoteDeGrupo();

  document.getElementById('conc-kpis').innerHTML = [
    ['Cabezas en DelPro', fmt(r.cabezas_delpro_total), `${r.grupos} grupos`],
    ['Cabezas en el proveedor', fmt(r.cabezas_proveedor),
      `${r.lotes} lotes en uso` + (r.lotes_inactivos ? ` · ${r.lotes_inactivos} sin uso` : '')],
    ['Vacas de ordeñe sin lote', fmt(r.cabezas_sin_lote),
      r.grupos_sin_lote ? `${r.grupos_sin_lote} grupo(s)` : 'todos asignados'],
    ['Lotes sin grupo', fmt(r.lotes_sin_grupo), 'su costo no se reparte'],
  ].map(([l, v, sub]) => `<div class="tile"><div class="label">${l}</div>` +
    `<div class="value">${v}</div><div class="label">${sub}</div></div>`).join('');

  document.getElementById('conc-alertas').innerHTML = (d.alertas || []).length
    ? (d.alertas || []).map(a =>
        `<div class="aviso" style="padding:6px 0"><span class="${
          a.nivel === 'grave' ? 'chip rojo' : 'chip ambar'}">${
          a.nivel === 'grave' ? 'Grave' : 'Revisar'}</span> ${a.texto}</div>`).join('')
    : '<div class="aviso">Sin diferencias por encima del umbral.</div>';

  // Sugerencias: se aceptan de a una y cada una dice por qué se propone.
  const sug = (d.sugerencias || []).filter(s => !(concMapeo.lotes || [])
    .some(l => l.lote === s.lote && (l.grupos || []).length));
  document.getElementById('conc-sugerencias').innerHTML = sug.length ? `
    <h3 class="g-titulo">Sugerencias sin confirmar (${sug.length})</h3>
    <span class="aviso">La aplicación no las aplica sola. Mirá el motivo y aceptá las que
      correspondan.</span>
    <div class="tabla-scroll" style="max-height:260px;margin-top:8px"><table class="lac-table">
      <thead><tr><th>Lote</th><th>Se propone</th><th>Por qué</th><th></th></tr></thead>
      <tbody>${sug.map(s => s.candidatos.map((c, i) => `<tr>
        <td>${i === 0 ? s.lote : ''}</td>
        <td>${c.nombre} <span class="aviso">(${fmt(c.cabezas)} cabezas)</span></td>
        <td class="aviso">${c.motivo}${s.ambigua ? ' <span class="chip ambar">ambigua</span>' : ''}</td>
        <td><button class="secundario conc-aceptar" data-lote="${encodeURIComponent(s.lote)}"
             data-oid="${c.oid}">Aceptar</button></td>
      </tr>`).join('')).join('')}</tbody></table></div>` : '';

  // Selector de grupos por lote: CASILLAS, no un <select multiple>. Con el
  // select, un clic simple reemplaza toda la selección y la primera opción de
  // la lista es siempre "Rodeo 1": un clic de más lo sacaba de su propio lote
  // sin que se notara. Pasó de verdad. Con casillas cada clic afecta a un solo
  // grupo. Las cabezas van a la vista para comparar a ojo, que es lo que
  // reemplaza a la sugerencia por cantidad (se sacó por inventar parejas).
  const opciones = (lote, oids) => (d.grupos || []).map(g => {
    const otro = asignado[g.oid];
    const ocupado = otro && !oids.includes(g.oid);
    return `<label style="display:block;white-space:nowrap;font-size:12.5px;padding:1px 0">
      <input type="checkbox" class="conc-grupo" data-lote="${encodeURIComponent(lote)}"
        value="${g.oid}"${oids.includes(g.oid) ? ' checked' : ''}>
      ${g.numero} · ${g.nombre} <span class="aviso">(${fmt(g.cabezas)}${
        g.es_ordene ? ' · ordeñe' : ''}${ocupado ? ' · ya está en ' + otro : ''})</span>
    </label>`;
  }).join('');

  const lotes = (d.lotes || []).slice().sort((a, b) =>
    (a.activo === b.activo ? 0 : (a.activo ? -1 : 1)) || a.lote.localeCompare(b.lote));
  const activos = lotes.filter(l => l.activo), relleno = lotes.filter(l => !l.activo);
  const filaLote = (f) => {
    const oids = (concMapeo.lotes.find(l => l.lote === f.lote) || {}).grupos || [];
    const cabDel = oids.reduce((s, o) => s + ((d.grupos.find(g => g.oid === o) || {}).cabezas || 0), 0);
    const dif = f.cabezas_proveedor == null || !oids.length ? null : f.cabezas_proveedor - cabDel;
    const pct = dif != null && cabDel ? (dif / cabDel * 100) : null;
    // Mismo criterio que `_estado` en conciliacion.py. `dif` nulo con grupos
    // asignados es el lote que desapareció del proveedor: no es "coincide".
    const est = (!oids.length || dif == null) ? 'sin_grupos'
      : (Math.abs(dif) <= r.umbral_cabezas || (pct != null && Math.abs(pct) <= r.umbral_pct)) ? 'ok'
      : (pct == null || Math.abs(pct) > 2 * r.umbral_pct) ? 'grave' : 'revisar';
    const [cls, txt] = CONC_ESTADOS[est];
    return `<tr>
      <td><b>${f.lote}</b>${f.en_proveedor ? '' : ' <span class="chip ambar">ya no está en el proveedor</span>'}
        ${f.en_uso === false ? ' <span class="chip rojo">sin descargas</span>' : ''}
        ${f.indice_ordene != null ? `<div class="aviso">${escHtml((d.proveedor || {}).nombre || 'El mixer')} lo asocia al grupo N° ${f.indice_ordene}</div>` : ''}</td>
      <td class="aviso">${f.categoria || '—'}</td>
      <td class="num">${f.cabezas_proveedor == null ? '—' : fmt(f.cabezas_proveedor)}</td>
      <td class="num">${f.kg_ms_cabeza == null ? '—' : fmt(f.kg_ms_cabeza)}</td>
      <td><div style="max-height:104px;overflow:auto;min-width:260px;padding:4px;
           border:1px solid var(--border);border-radius:6px">${opciones(f.lote, oids)}</div></td>
      <td class="num">${oids.length ? fmt(cabDel) : '—'}</td>
      <td class="num">${dif == null ? '—' : (dif > 0 ? '+' : '') + fmt(dif) +
        (pct == null ? '' : ` <span class="aviso">(${pct > 0 ? '+' : ''}${pct.toFixed(1)}%)</span>`)}</td>
      <td><span class="${cls}">${txt}</span></td></tr>`;
  };
  const cabecera = `<thead><tr><th>Lote</th><th>Categoría</th><th class="num">Cabezas prov.</th>
      <th class="num">kg MS/cab</th><th>Grupos de DelPro</th><th class="num">Cabezas DelPro</th>
      <th class="num">Diferencia</th><th>Estado</th></tr></thead>`;
  document.getElementById('conc-tabla-lotes').innerHTML =
    `<table class="lac-table">${cabecera}<tbody>${activos.map(filaLote).join('')}</tbody></table>` +
    (relleno.length ? `<details style="margin-top:10px"><summary class="aviso">
        ${relleno.length} lote(s) que <b>no alimentan a nadie</b> — o no tienen ración configurada,
        o hace ${d.proveedor && d.proveedor.dias_uso || 30} días que no reciben una descarga.
        No hace falta mapearlos: son configuración vieja del mixer, no corrales.
        Se listan por si alguno se empieza a usar.</summary>
      <table class="lac-table" style="margin-top:6px">${cabecera}
        <tbody>${relleno.map(filaLote).join('')}</tbody></table></details>` : '');

  // Grupos: primero los de ordeñe, que son los que obligan.
  const filaGrupo = (g) => {
    const lote = asignado[g.oid];
    const silenciado = (concMapeo.grupos_sin_alimentacion || []).includes(g.oid);
    return `<tr${g.falta_lote && !lote ? ' class="pm-pisado"' : ''}>
      <td class="num">${g.numero}</td><td>${g.nombre}</td>
      <td class="num">${fmt(g.cabezas)}</td>
      <td>${g.es_ordene ? '<span class="chip violeta">ordeñe</span>' : ''}</td>
      <td>${lote ? lote : '<span class="aviso">sin asignar</span>'}</td>
      <td><label class="aviso" style="display:flex;align-items:center;gap:5px"
          title="${lote ? 'Un grupo no puede tener lote y a la vez no alimentarse desde acá: al tildarlo se le saca el lote ' + escHtml(lote) + '.' : 'Este grupo no come del mixer (por ejemplo, pastoreo): no se le reclama lote.'}">
        <input type="checkbox" class="conc-silenciar" data-oid="${g.oid}"
          ${silenciado ? 'checked' : ''}> no se alimenta desde acá${lote ? ' <span class="aviso">(le saca el lote)</span>' : ''}
      </label></td></tr>`;
  };
  const grupos = (d.grupos || []).slice().sort((a, b) => a.numero - b.numero);
  const ordene = grupos.filter(g => g.es_ordene), otros = grupos.filter(g => !g.es_ordene);
  const cabG = `<thead><tr><th class="num">N°</th><th>Grupo</th><th class="num">Cabezas</th>
      <th></th><th>Lote</th><th></th></tr></thead>`;
  document.getElementById('conc-tabla-grupos').innerHTML =
    `<table class="lac-table">${cabG}<tbody>${ordene.map(filaGrupo).join('')}</tbody></table>` +
    `<details style="margin-top:10px"${otros.some(g => asignado[g.oid]) ? ' open' : ''}>
      <summary class="aviso">${otros.length} grupo(s) que no son de ordeñe (secas, recría,
        crianza, vaquillonas)</summary>
      <table class="lac-table" style="margin-top:6px">${cabG}
        <tbody>${otros.map(filaGrupo).join('')}</tbody></table></details>`;

  if (sucio) document.getElementById('conc-info').innerHTML =
    '<b>Hay cambios sin guardar.</b> Las diferencias de arriba se recalculan al guardar.';
}

// Los listeners van UNA vez sobre los contenedores, no sobre cada control:
// `concPintar` reescribe el innerHTML en cada cambio y volver a enganchar
// cientos de casillas en cada repintado es tan lento como frágil.
document.getElementById('conc-tabla-lotes').addEventListener('change', (ev) => {
  const c = ev.target.closest('.conc-grupo');
  if (!c) return;
  const lote = decodeURIComponent(c.dataset.lote);
  const previos = (concMapeo.lotes.find(l => l.lote === lote) || {}).grupos || [];
  const oid = Number(c.value);
  concAsignar(lote, c.checked ? [...new Set([...previos, oid])]
                              : previos.filter(o => o !== oid));
});

document.getElementById('conc-sugerencias').addEventListener('click', (ev) => {
  const b = ev.target.closest('.conc-aceptar');
  if (!b) return;
  const lote = decodeURIComponent(b.dataset.lote);
  const previos = (concMapeo.lotes.find(l => l.lote === lote) || {}).grupos || [];
  concAsignar(lote, [...new Set([...previos, Number(b.dataset.oid)])]);
});

document.getElementById('conc-tabla-grupos').addEventListener('change', (ev) => {
  const c = ev.target.closest('.conc-silenciar');
  if (!c) return;
  const oid = Number(c.dataset.oid);
  const lista = new Set(concMapeo.grupos_sin_alimentacion || []);
  c.checked ? lista.add(oid) : lista.delete(oid);
  concMapeo.grupos_sin_alimentacion = [...lista];
  // Las dos cosas se excluyen (el servidor rechaza un grupo con lote que además «no se alimenta
  // desde acá»): al tildarlo se lo saca del lote que tuviera, igual que asignarle un lote lo saca
  // de esta lista (`concAsignar`). Antes la casilla quedaba deshabilitada y no había forma de
  // tildarla sin desasignar el lote a mano primero.
  if (c.checked) concMapeo.lotes.forEach(l => { l.grupos = (l.grupos || []).filter(o => o !== oid); });
  concPintar(true);
});

function concFrescura(d) {
  const f = d.frescura || {};
  const dias = (a, b) => (a && b) ? Math.round((new Date(b) - new Date(a)) / 86400000) : null;
  const dCambio = dias(f.ultimo_cambio_grupo, f.hoy);
  const eq = (d.proveedor || {}).equipos || [];
  const ultProv = eq.map(e => e.ultimo_dato).filter(Boolean).sort().pop();
  const dProv = dias(ultProv, f.hoy);
  document.getElementById('conc-frescura').innerHTML =
    `<b>Frescura de cada lado.</b> DelPro: último cambio de grupo registrado el ` +
    `${f.ultimo_cambio_grupo ? f.ultimo_cambio_grupo.slice(0, 10) : '—'}` +
    `${dCambio != null ? ` (hace ${dCambio} día${dCambio === 1 ? '' : 's'})` : ''}` +
    `, último día completo de datos diarios el ${(f.animaldaily || {}).fecha || '—'}. ` +
    `Proveedor: ${ultProv ? ultProv.slice(0, 10) : '—'}` +
    `${dProv != null ? ` (hace ${dProv} día${dProv === 1 ? '' : 's'})` : ''}. ` +
    (dCambio > 1
      ? `<b>Las cabezas de DelPro no son de hoy</b>: son de la última vez que se registró un
         movimiento. Parte de las diferencias de abajo pueden ser solo eso.`
      : '');
}

async function cargarConciliacion(refrescar) {
  const info = document.getElementById('conc-info');
  info.textContent = refrescar ? 'Volviendo a leer del proveedor…' : 'Leyendo grupos y lotes…';
  let d;
  try {
    d = await pedirJSON('/api/alimentacion/conciliacion?tambo=' +
      encodeURIComponent(tamboActual) + (refrescar ? '&refrescar=1' : ''));
  } catch (e) { info.textContent = 'Error: ' + e.message; return; }
  concEstado = d;
  concMapeo = {
    lotes: (d.mapeo.lotes || []).map(l => ({ ...l, grupos: [...(l.grupos || [])] })),
    grupos_sin_alimentacion: [...(d.mapeo.grupos_sin_alimentacion || [])],
  };
  concPintar(false);
  concFrescura(d);
  const err = (d.proveedor || {}).error;
  const eq = (d.proveedor || {}).equipos || [];
  info.innerHTML = err
    ? `<span class="chip rojo">Sin datos del proveedor</span> ${err}<br>
       Igual podés ver los grupos de DelPro y el mapeo que ya estaba guardado.`
    : `${d.proveedor.nombre}: ${eq.map(e => `${e.alias || e.serial} (${e.tipo})`).join(', ') || '—'}` +
      ` · mapeo guardado ${d.mapeo.actualizado
        ? `el ${d.mapeo.actualizado.replace('T', ' ')}${d.mapeo.por ? ' por ' + d.mapeo.por : ''}`
        : '<b>nunca</b> — todavía no se confirmó ninguna asignación'}.`;
}

document.getElementById('conc-revertir').addEventListener('click', () => cargarConciliacion(false));
document.getElementById('conc-refrescar').addEventListener('click', () => cargarConciliacion(true));
document.getElementById('conc-guardar').addEventListener('click', async () => {
  const info = document.getElementById('conc-info');
  info.textContent = 'Guardando…';
  try {
    const d = await pedirJSON('/api/alimentacion/conciliacion?tambo=' +
      encodeURIComponent(tamboActual), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        // Se mandan solo los lotes con grupos: los vacíos no son un mapeo.
        body: JSON.stringify({
          lotes: concMapeo.lotes.filter(l => (l.grupos || []).length),
          grupos_sin_alimentacion: concMapeo.grupos_sin_alimentacion,
        }),
      });
    concEstado = d;
    concMapeo = {
      lotes: (d.mapeo.lotes || []).map(l => ({ ...l, grupos: [...(l.grupos || [])] })),
      grupos_sin_alimentacion: [...(d.mapeo.grupos_sin_alimentacion || [])],
    };
    concPintar(false);
    info.textContent = 'Mapeo guardado.';
  } catch (e) { info.textContent = 'Error al guardar: ' + e.message; }
});

// --- Alimentación: eficiencia de conversión ----------------------------------
let cvDatos = null, chartCv = null, chartCvLce = null, cvReintento = null, cvPedido = 0;
let cvMixer = null;             // las cifras de la pantalla de inicio del mixer (null = hay que pedirlas)

// $ con separador de miles y sin decimales: los pesos por vaca/día andan en los
// miles y los centavos son ruido a esa escala.
const pesos = v => v == null ? '—'
  : '$' + Number(v).toLocaleString('es-AR', {maximumFractionDigits: 0});
const litros = v => v == null ? '—' : fmtDec(v, 1) + ' l';

// De dónde salieron la grasa, la proteína y la lactosa (ver composicion_leche.py).
const CV_ORIGEN = { control: 'control', usina: 'La Serenísima', manual: 'a mano' };
const CV_ORIGEN_LARGO = { control: 'el control lechero', usina: 'La Serenísima', manual: 'lo cargado a mano' };
const cvValores = v => `grasa ${fmtDec(v.grasa, 2)}%, proteína ${fmtDec(v.proteina, 2)}%` +
  (v.lactosa ? `, lactosa ${fmtDec(v.lactosa, 2)}%` : '');
const cvAviso = (texto, nivel = 'atencion') => `<span class="rp-e" data-nivel="${nivel}">${texto}</span>`;

function cvTextoComposicion(d) {
  const comp = d.composicion || {}, r = d.resumen || {}, porVaca = r.vacas_por_fuente || {};
  const usadas = ['control', 'usina', 'manual'].filter(f => (r.fuentes_usadas || []).includes(f) || porVaca[f]);
  if (!usadas.length) {
    if (!r.grupos_confiables) return '';
    return `${cvAviso('Sin grasa ni proteína.')} No hay control lechero, ni dato de La Serenísima, ni valores cargados a mano
      para el período. Para ver los sólidos, cargalos en Configuración, Alimentación, o cargá el control lechero en DelPro.` +
      (comp.sin_usina ? ` ${escHtml(comp.sin_usina)}` : '');
  }
  const partes = [];
  if (usadas.includes('control')) partes.push('control lechero, medido en cada vaca' + (porVaca.control ? ` (${fmt(porVaca.control)})` : ''));
  // Con control lechero de por medio, la usina o lo cargado a mano completan solo a las vacas que no lo tienen.
  const paraQuienes = `el mismo para ${usadas.includes('control') ? 'las vacas sin control' : 'todas las vacas'}`;
  if (usadas.includes('usina') && comp.usina) {
    const u = comp.usina;
    partes.push(`La Serenísima: ${cvValores(u)}, ${paraQuienes} (promedio de ${fmt(u.entregas)} ` +
      `entregas del ${valorTarea(u.desde)} al ${valorTarea(u.hasta)}` +
      (u.fuera_del_periodo ? '; no hay entregas con análisis dentro del período' : '') + ')');
  }
  if (usadas.includes('manual') && comp.manual) partes.push(`cargado a mano: ${cvValores(comp.manual)}, ${paraQuienes}`);
  const sinDato = (r.vacas || 0) - (r.vacas_con_solidos || 0);
  let texto = `<b>Grasa, proteína y lactosa:</b> ${partes.join('; ')}.` + (sinDato > 0 ? ` ${sinDato === 1 ? 'Una vaca queda' : `${fmt(sinDato)} vacas quedan`} sin dato.` : '');
  if (comp.fuente && !usadas.includes(comp.fuente)) {
    texto = `${cvAviso(`Sin dato de ${CV_ORIGEN_LARGO[comp.fuente]}.`)} ${texto}` +
      (comp.fuente === 'usina' && comp.sin_usina ? ` ${escHtml(comp.sin_usina)}` : '');
  }
  return texto;
}

// Las cifras de la pantalla de inicio del mixer, tal como él las da, y debajo de cada una la misma cuenta hecha por
// LactIA (pedido del tambo, 07/12/2026). `m`: lo que contesta /api/alimentacion/tablero (null o vacío: en camino);
// `d`: el análisis de conversión (null: todavía no llegó, las de LactIA quedan en raya).
function cvComparacionMixer(m, d) {
  if (!m || m.disponible === false) return '';          // este sistema de alimentación no da esas cifras
  const quien = escHtml(m.proveedor || 'el mixer');
  const falla = m.error || (m.kpis === null ? (m.avisos || []).join(' ') : '');
  if (falla) return `<p class="rend-info">${cvAviso(`Sin las cifras ${m.proveedor ? 'de ' + quien : 'del mixer'}.`)} ${escHtml(falla)}</p>`;
  const k = m.kpis;
  if (!k) return '';
  const r = (d && d.resumen) || {};
  const dec = v => fmtDec(v, 2), entero = v => v == null ? '—' : fmt(Math.round(v));
  const filas = [
    ['Vacas en ordeñe', entero(k.vacas), entero(r.vacas_ordene_dia)],
    ['Leche por vaca y día, kg', dec(k.leche_vaca), dec(r.kg_leche_vaca_dia)],
    ['Materia seca por vaca y día, kg', dec(k.ms_vaca), dec(r.kg_ms_vaca_dia)],
    ['Leche por kg de materia seca, kg', dec(k.conversion), dec(r.conversion_leche_tambo)],
  ].map(f => `<tr>${f.map(x => `<td>${x}</td>`).join('')}</tr>`).join('');
  const fechas = d && d.desde ? `, del ${valorTarea(d.desde)} al ${valorTarea(d.hasta)}` : '';
  return `<section class="rend-g mx-g"><h3>La cuenta de ${quien} y la de LactIA</h3>
    <div class="rend-tabla"><table class="lac-table rcs-tabla"><thead><tr><th></th><th>${quien}</th><th>LactIA</th></tr></thead><tbody>${filas}</tbody></table></div>
    <details class="explica-det"><summary>Por qué pueden diferir</summary><p>La de ${quien} va tal cual y no cambia con el período: sus vacas y su consumo
      salen de las cabezas cargadas a mano en sus corrales. La de LactIA sale de la leche de DelPro y de las descargas del
      mixer${fechas}, solo en los grupos de ordeñe con materia seca confiable.</p></details></section>`;
}

function pintarComparacionMixer() {
  document.getElementById('cv-mixer').innerHTML = cvComparacionMixer(cvMixer, cvDatos);
}

// Los días que no se contaron porque DelPro no tiene completo su total de leche (`dias`: «AAAA-MM-DD», en orden). Se
// nombran si son pocos; si son muchos, cuántos y el último.
function textoDiasSinTotal(dias) {
  const n = (dias || []).length;
  if (!n) return '';
  const cuales = n > 5 ? `${n} días, el último ${valorTarea(dias[n - 1])}`
    : n === 1 ? valorTarea(dias[0]) : `${dias.slice(0, -1).map(valorTarea).join(', ')} y ${valorTarea(dias[n - 1])}`;
  return ` No se ${n === 1 ? 'contó' : 'contaron'} ${cuales}: DelPro no tiene completo el total de leche de ` +
    `${n === 1 ? 'ese día' : 'esos días'}, así que no entran ni su leche ni su comida.`;
}

function limpiarConversion() {
  if (chartCv) { chartCv.destroy(); chartCv = null; }
  if (chartCvLce) { chartCvLce.destroy(); chartCvLce = null; }
  ['cv-kpis', 'cv-avisos', 'cv-composicion', 'cv-energia', 'cv-tabla-grupos', 'cv-tabla-vacas', 'cv-diagnostico']
    .forEach(id => { document.getElementById(id).innerHTML = ''; });
  document.getElementById('cv-tabla-vacas')._tabla = null;      // los filtros escritos eran para otras vacas
  document.getElementById('cv-cuerpo').hidden = true;
}

function pintarConversion() {
  const d = cvDatos, r = d.resumen || {}, cob = d.cobertura || {}, g = d.grupos || [];
  const conv = r.conversion_tambo, lce = r.conversion_lce_tambo, pctLac = r.pct_lactosa_medida, pctMano = r.pct_lactosa_manual;
  const porVaca = r.vacas_por_fuente || {};
  document.getElementById('cv-cuerpo').hidden = false;          // antes de dibujar: oculto, el gráfico queda de 0 × 0
  document.getElementById('cv-info').textContent =
    `Del ${valorTarea(d.desde)} al ${valorTarea(d.hasta)}. Termina en el último día ` +
    `${(d.dias_sin_total || []).includes(d.hasta) ? 'cargado' : 'completo'} de DelPro.` + textoDiasSinTotal(d.dias_sin_total) + avisoDeLectura(d);

  // Hay grupos para analizar pero ninguna grasa ni proteína de ningún lado: la leche por kg de MS toma su lugar.
  const sinSolidos = !!r.grupos_confiables && !r.grupos_con_solidos;
  const porQueNo = sinSolidos ? 'Sin grasa ni proteína.' : 'Ningún grupo con materia seca confiable.';
  const juicio = conv == null ? '' : conv >= r.referencia_buena ? 'Buena.' : conv >= r.referencia_baja ? 'En la banda habitual.' : 'Por debajo de la banda habitual.';
  document.getElementById('cv-kpis').innerHTML = entCifras([
    ['Conversión del tambo', fmtDec(conv, 3), conv == null ? porQueNo : `Kg de sólidos por kg de materia seca. ${juicio}`],
    ['Leche por kg de materia seca', r.conversion_leche_tambo == null ? '—' : `${fmtDec(r.conversion_leche_tambo, 2)} kg`, 'Sin corregir.'],
    ['Corregida por energía', lce == null ? '—' : `${fmtDec(lce, 2)} kg`, lce == null ? porQueNo : 'De leche corregida por kg de materia seca.'],
    ['Comida entregada', `${entNum(r.kg_ms_total)} kg`, 'De materia seca, en el período.'],
    ['Sólidos producidos', sinSolidos ? '—' : `${entNum(r.kg_solidos_total)} kg`, 'Grasa y proteína.'],
    ['Rodeo en ordeñe analizado', cob.pct == null ? '—' : `${cob.pct}%`, `${entNum(cob.cabezas_analizadas)} de ${entNum(cob.cabezas_ordene)} vacas.`]]);
  document.getElementById('cv-composicion').innerHTML = cvTextoComposicion(d);
  pintarComparacionMixer();

  // Si la lactosa no se midió, el número usa la ecuación sin lactosa y no hay que leerlo como si la incluyera.
  document.getElementById('cv-energia').innerHTML = lce == null || pctLac >= 100 ? ''
    : pctLac > 0
      ? `${cvAviso(`Lactosa medida en el ${fmtDec(pctLac, 0)}% de la leche.`)} El resto ${pctMano ? 'la tiene cargada a mano o ' : ''}usa la ecuación sin lactosa, que supone 4,61%.`
    : pctMano > 0
      ? `${cvAviso('Lactosa cargada a mano.')} No está medida: es la de Configuración` +
        (pctMano >= 100 ? '.' : ` en el ${fmtDec(pctMano, 0)}% de la leche; el resto usa la ecuación sin lactosa, que supone 4,61%.`)
      : `${cvAviso('Sin lactosa medida.')} La corrección por energía supone 4,61%: no mide la lactosa del rodeo. Para que entre, hay que cargarla en el
        control lechero de DelPro` + (porVaca.manual ? ' o en Configuración, Alimentación («Lactosa a mano»).' : '.');

  // Qué vacas de ordeñe NO se están analizando y por qué: las tablas de abajo muestran solo lo que se pudo calcular.
  const fuera = cob.fuera || [];
  document.getElementById('cv-avisos').innerHTML = !fuera.length ? '' :
    `<p class="rend-info">${cvAviso(`${fmt(fuera.reduce((s, x) => s + x.cabezas, 0))} vacas en ordeñe quedan sin analizar.`)}</p>` +
    fuera.map(x => `<p class="rend-info"><b>${escHtml(x.grupo)}</b>, ${fmt(x.cabezas)} vacas. ${escHtml(String(x.motivo).replace(/(\d)\.(\d)/g, '$1,$2'))}</p>`).join('');

  // Al gráfico van SOLO los confiables: un grupo con descargas incompletas da la barra más alta justamente por estar mal.
  const gc = g.filter(x => x.confiable), haySolidos = gc.some(x => x.conversion != null);
  document.getElementById('cv-titulo-grupo').textContent = haySolidos ? 'Sólidos por kg de materia seca' : 'Leche por kg de materia seca';
  document.getElementById('cv-referencia').textContent = haySolidos
    ? `Verde, desde ${fmtDec(r.referencia_buena, 2)}. Ámbar, desde ${fmtDec(r.referencia_baja, 2)}. Rojo, por debajo.` : 'Kg de leche por cada kg que comieron.';
  const barras = (canvas, ref, clave, dec, color, pie) => {
    const o = baseOpts(false);
    o.scales.y.ticks = { callback: v => fmtDec(v, 2) };
    o.plugins.tooltip = { callbacks: { label: it => ` ${fmtDec(it.parsed.y, dec)}`, afterBody: it => pie ? pie(gc[it[0].dataIndex]) : [] } };
    return dibujar(canvas, ref, { type: 'bar', options: o, data: { labels: gc.map(x => x.grupo),
      datasets: [{ data: gc.map(x => x[clave]), backgroundColor: color, maxBarThickness: 56 }] } });
  };
  chartCv = haySolidos
    ? barras('chart-cv', chartCv, 'conversion', 3, gc.map(x => css(x.conversion >= r.referencia_buena ? '--good' : x.conversion >= r.referencia_baja ? '--warning' : '--critical')))
    : barras('chart-cv', chartCv, 'conversion_leche', 2, SERIES[0]);
  const conLce = gc.some(x => x.conversion_lce != null);
  document.getElementById('cv-lce-cont').hidden = !conLce;
  if (conLce) chartCvLce = barras('chart-cv-lce', chartCvLce, 'conversion_lce', 2, SERIES[0], x => x.conversion_lce == null ? ['Sin composición de la leche']
    : [`${fmtDec(x.kg_lce_vaca_dia, 1)} kg corregidos por vaca y día`, `Lactosa medida en el ${fmtDec(x.pct_lactosa_medida, 0)}% de la leche`]);

  const kg = (v, dec) => v == null ? '—' : `${fmtDec(v, dec)} kg`;
  document.getElementById('cv-tabla-grupos').innerHTML = !g.length ? '<p class="rend-info">Ningún grupo de ordeñe tiene a la vez descargas y leche en el período.</p>' : mxTabla(
    ['Grupo', 'Vacas', 'Come por vaca', 'Leche por vaca', 'Leche por kg de MS', 'Sólidos', 'Conversión', 'Corregida por vaca', 'Corregida por kg de MS'],
    g.map(x => [`${escHtml(x.grupo)}<small>${x.confiable ? `Lote ${escHtml(x.lote)}, ${entNum(x.dias)} días` : cvAviso('No confiable', 'mal')}</small>`,
      entNum(x.vacas_promedio), kg(x.kg_ms_vaca_dia, 1), kg(x.kg_leche_vaca_dia, 1), fmtDec(x.conversion_leche, 2),
      x.pct_solidos == null ? '—' : `${fmtDec(x.pct_solidos, 2)}%<small>${CV_ORIGEN[x.fuente_solidos] || ''}, ${kg(x.kg_solidos_vaca_dia, 2)}</small>`,
      `<b>${fmtDec(x.conversion, 3)}</b>`, x.kg_lce_vaca_dia == null ? '—' : `${kg(x.kg_lce_vaca_dia, 1)}<small>${fmtDec(x.energia_mcal_kg, 3)} Mcal por kg</small>`,
      `<b>${fmtDec(x.conversion_lce, 2)}</b>${x.pct_lactosa_medida == null ? '' : `<small>${fmtDec(x.pct_lactosa_medida, 0)}% con lactosa</small>`}`]));

  const num = (clave, titulo, dec) => ({ clave, titulo, tipo: 'num', fmt: v => fmtDec(v, dec) });
  // La primera vez, de mayor a menor; después se respeta lo que se haya ordenado o filtrado.
  document.getElementById('cv-tabla-vacas')._tabla ||= { orden: haySolidos ? 'kg_solidos_dia' : 'kg_leche_dia', asc: false, filtros: {} };
  tablaInteractiva('cv-tabla-vacas', [
    { clave: 'rp', titulo: 'Vaca', tipo: 'num' },
    { clave: 'grupo', titulo: 'Grupo', tipo: 'texto' },
    { clave: 'lactancia', titulo: 'Lactancia', tipo: 'num' },
    { clave: 'dim', titulo: 'Días en leche', tipo: 'num' },
    num('kg_leche_dia', 'Leche, kg por día', 1),
    { clave: 'origen', titulo: 'Composición', tipo: 'texto' },
    num('grasa', 'Grasa, %', 2), num('proteina', 'Proteína, %', 2), num('lactosa', 'Lactosa, %', 2),
    num('kg_solidos_dia', 'Sólidos, kg por día', 2), num('kg_lce_dia', 'Corregida, kg por día', 1),
    num('kg_ms_dia', 'Come, kg (reparto)', 1), num('conversion_leche', 'Leche por kg de MS', 2),
    num('conversion', 'Conversión', 3), num('conversion_lce', 'Corregida por kg de MS', 2),
  ], (d.vacas || []).map(v => ({ ...v, origen: CV_ORIGEN[v.fuente_solidos] || 'sin dato' })), { orden: haySolidos ? 'kg_solidos_dia' : 'kg_leche_dia' });

  const dg = d.diagnostico || {}, recetas = Object.entries(dg.recetas || {});
  document.getElementById('cv-diagnostico').innerHTML = '<b>Materia seca.</b> Sale del porcentaje de materia seca de cada receta, aplicado a los kg descargados a cada lote.' +
    (recetas.length ? ` En el período: ${recetas.map(([n, p]) => `${escHtml(n)} ${escHtml(String(p).replace('.', ','))}%`).join(', ')}.` : '') +
    (dg.kg_sin_receta ? ` ${fmt(dg.kg_sin_receta)} kg quedaron afuera porque su mezcla se cargó antes del período y no se sabe con qué receta.` : '') +
    (dg.kg_negativos ? ` Se descontaron ${fmt(Math.abs(dg.kg_negativos))} kg de correcciones y devoluciones.` : '');
}

// Las tres pantallas de conversión muestran lo último calculado mientras se calcula de nuevo (05/12/2026).
function avisoDeLectura(d) {
  if (!d.vencido) return '';
  return ` Calculado el ${valorTarea(d.leido)}` +
    (d.recalculando ? '; se está calculando de nuevo.' : '; el último intento de actualizarlo falló.');
}

// Mientras se calcula de nuevo llega una y otra vez la misma lectura vieja: no se redibuja todo cada vez.
function lecturaRepetida(antes, ahora) {
  return !!(antes && ahora.vencido && antes.leido === ahora.leido && antes.recalculando === ahora.recalculando);
}

// Las cifras del mixer para ponerlas al lado de las de LactIA. Se piden aparte (sin trabar el análisis) y una sola vez:
// `cvMixer` vuelve a null al cambiar de tambo, al guardar la configuración o, si no habían llegado, con «Aplicar».
async function cargarCifrasDelMixer() {
  if (cvMixer) return;
  const pedido = cvMixer = {};
  pintarComparacionMixer();                             // saca lo anterior (puede ser de otro tambo) mientras llega
  try {
    Object.assign(pedido, await pedirJSON('/api/alimentacion/tablero?tambo=' + encodeURIComponent(tamboActual)));
  } catch (e) { pedido.error = e.message; }
  if (cvMixer === pedido) pintarComparacionMixer();     // si no, mientras llegaba se cambió de tambo: era de otro
}

async function cargarConversion() {
  const info = document.getElementById('cv-info');
  clearTimeout(cvReintento);
  const este = ++cvPedido, tambo = tamboActual, vigente = () => este === cvPedido && tambo === tamboActual;
  if (!cvDatos) { limpiarConversion(); info.textContent = 'Leyendo la conversión…'; }      // nada de otro tambo ni de otro período
  cargarCifrasDelMixer();
  try {
    const nuevo = await pedirJSON('/api/alimentacion/conversion?tambo=' +
      encodeURIComponent(tambo) + '&dias=' + document.getElementById('cv-dias').value);
    if (!vigente()) return;
    const repetida = lecturaRepetida(cvDatos, nuevo);
    cvDatos = nuevo;
    if (!repetida) pintarConversion();
    if (nuevo.recalculando) cvReintento = setTimeout(cargarConversion, 15000);
  } catch (e) {
    if (!vigente()) return;
    // El 202 ("todavía calculando") viene como excepción, no como respuesta.
    if (e.calentando) { info.textContent = e.message; cvReintento = setTimeout(cargarConversion, 4000); return; }
    cvDatos = null;
    limpiarConversion();
    pintarComparacionMixer();
    info.textContent = 'No se pudo calcular la conversión: ' + e.message;
  }
}

document.getElementById('cv-aplicar').addEventListener('click', () => {
  cvDatos = null;
  if (cvMixer && (cvMixer.error || cvMixer.kpis === null)) cvMixer = null;
  cargarConversion();
});

// ---------------------------------------------------------------------------
// Litros libres. Usa el MISMO endpoint y el mismo caché que la eficiencia de
// conversión —el backend calcula las dos cosas del mismo cruce— así que abrir
// esta pestaña no dispara ninguna consulta nueva. Con la base local corriendo
// en SQL Express con poca RAM, duplicar el cruce sería el problema, no el
// beneficio.
// ---------------------------------------------------------------------------
let llDatos = null, llReintento = null;
let chartLlGrupos = null, chartLlLitro = null, llPedido = 0;

function limpiarLitrosLibres() {
  if (chartLlGrupos) { chartLlGrupos.destroy(); chartLlGrupos = null; }
  if (chartLlLitro) { chartLlLitro.destroy(); chartLlLitro = null; }
  ['ll-kpis', 'll-avisos', 'll-tabla-grupos', 'll-tabla-vacas', 'll-diagnostico'].forEach(id => { document.getElementById(id).innerHTML = ''; });
  document.getElementById('ll-tabla-vacas')._tabla = null;      // los filtros escritos eran para otras vacas
  document.getElementById('ll-cuerpo').hidden = true;
}

// Lo que hay que saber antes de creer el número: precios que faltan o que son estimados, y vacas que no entraron.
function llAvisos(ec, dg) {
  const pr = dg.precios || {}, faltan = dg.ingredientes_sin_precio || [], lineas = [];
  [pr.error, pr.aviso_mixer, pr.aviso_estimado].filter(Boolean).forEach(x => lineas.push(cvAviso(escHtml(x))));
  if (ec.hay_costo && ec.vacas_sin_costo && ec.vacas_sin_costo / ec.vacas_analizadas >= 0.01) {
    lineas.push(cvAviso(`No incluye ${fmt(ec.vacas_sin_costo)} de ${fmt(ec.vacas_analizadas)} vacas: su comida no se pudo valorizar.`));
  }
  // Una receta con precios incompletos no reporta costo: mejor sin número que con uno que parece la ración entera y es una parte.
  const flojas = Object.entries(dg.cobertura_precios || {}).filter(([, p]) => p < 95);
  if (flojas.length) {
    lineas.push(`<b>Recetas sin costo:</b> ${flojas.map(([n, p]) => `${escHtml(n)} (${escHtml(String(p).replace('.', ','))}% de sus kg con precio)`).join(', ')}.`);
  }
  if (faltan.length) {
    lineas.push(`<b>Ingredientes sin precio:</b> ${faltan.slice(0, 8).map(x => `${escHtml(x.ingrediente)} (${fmt(x.kg)} kg)`).join(', ')}` +
      (faltan.length > 8 ? ` y ${faltan.length - 8} más.` : '.') + ` Cargalos en ${pr.usa_mixer ? 'MixerOne o en ' : ''}la planilla.`);
  }
  return lineas.map(x => `<p class="rend-info">${x}</p>`).join('');
}

function llOrigen(dg) {
  const pr = dg.precios || {};
  if (!pr.insumos && !pr.error && !pr.aviso_mixer) return '';
  const planilla = `la planilla del tambo${pr.archivo ? ` (${escHtml(pr.archivo)})` : ''}`;
  return '<b>En este período.</b> ' + (pr.usa_mixer
    ? `MixerOne puso el precio de ${(dg.ingredientes_del_mixer || []).length} de los ingredientes usados y ${planilla} completa los que faltan.`
    : `Los precios salen de ${planilla}, con ${fmt(pr.insumos || 0)} insumos.`) +
    (pr.precio_litro ? ` La leche se toma a ${pesos(pr.precio_litro)} el litro${pr.tipo_cambio ? `, con el dólar a ${pesos(pr.tipo_cambio)}` : ''}.` : '') +
    ' El costo de cada receta es la suma de sus ingredientes por sus kg frescos, como se carga el mixer, y de ahí pasa a los kg descargados a cada lote.';
}

function pintarLitrosLibres() {
  const d = llDatos, ec = d.economia || {}, dg = d.diagnostico || {}, precio = ec.precio_litro;
  document.getElementById('ll-cuerpo').hidden = false;          // antes de dibujar: oculto, el gráfico queda de 0 × 0
  document.getElementById('ll-info').textContent =
    `Del ${valorTarea(d.desde)} al ${valorTarea(d.hasta)}. Termina en el último día ` +
    `${(d.dias_sin_total || []).includes(d.hasta) ? 'cargado' : 'completo'} de DelPro.` + textoDiasSinTotal(d.dias_sin_total) + avisoDeLectura(d);
  document.getElementById('ll-kpis').innerHTML = ec.hay_costo ? entCifras([
    ['Litros libres', litros(ec.litros_libres), ec.litros_libres == null ? 'Falta el precio de la leche.'
      : `Por vaca y día. Queda el ${fmtDec(ec.pct_litros_libres, 1)}% de ${litros(ec.kg_leche_vaca_dia)}.`],
    ['Se van en el alimento', litros(ec.litros_para_pagar), precio ? `Por vaca y día, con la leche a ${pesos(precio)}.` : 'Falta el precio de la leche.'],
    ['Costo de la ración', pesos(ec.costo_vaca_dia), 'Por vaca y día.'],
    ['Alimento por litro', pesos(ec.costo_por_litro), 'Por litro producido.'],
    ['Vacas en la cuenta', fmt(ec.vacas), `En ${ec.grupos_con_costo} de ${ec.grupos_confiables} grupos analizados.`]])
    : entCifras([['Litros libres', 'Sin datos', ec.falta || 'Falta la planilla de precios. La ruta se define en Configuración.']]);
  document.getElementById('ll-avisos').innerHTML = llAvisos(ec, dg);

  // Solo los confiables: a un grupo con descargas sin registrar le sale barata la comida y dibujaría el mejor margen del tambo.
  const g = (d.grupos || []).filter(x => x.confiable && x.litros_libres != null)
    .sort((a, b) => (b.pct_litros_libres || 0) - (a.pct_litros_libres || 0));
  document.getElementById('ll-graficos').hidden = !g.length;
  if (g.length) {
    const o1 = baseOpts(true), etiquetas = g.map(x => x.grupo);
    o1.scales.x.stacked = o1.scales.y.stacked = true;
    o1.plugins.tooltip = { callbacks: { label: it => ` ${it.dataset.label}: ${litros(it.parsed.y)}` } };
    chartLlGrupos = dibujar('chart-ll-grupos', chartLlGrupos, { type: 'bar', options: o1, data: { labels: etiquetas, datasets: [
      { label: 'Se van en el alimento', data: g.map(x => x.litros_para_pagar), backgroundColor: SERIES[1], maxBarThickness: 56 },
      { label: 'Litros libres', data: g.map(x => x.litros_libres), backgroundColor: SERIES[0], maxBarThickness: 56 }] } });
    const o2 = baseOpts(true);
    o2.scales.y.beginAtZero = true;
    o2.scales.y.ticks = { callback: v => pesos(v) };
    o2.plugins.tooltip = { callbacks: { label: it => ` ${it.dataset.label}: ${pesos(it.parsed.y)}` } };
    chartLlLitro = dibujar('chart-ll-litro', chartLlLitro, { type: 'bar', options: o2, data: { labels: etiquetas, datasets: [
      { label: 'Alimento por litro', data: g.map(x => x.costo_por_litro), backgroundColor: SERIES[1], maxBarThickness: 56 },
      // Sin la línea, el costo por litro no tiene escala: no se sabe si es mucho o poco.
      ...(precio ? [{ label: 'Precio de la leche', type: 'line', data: g.map(() => precio), borderColor: css('--text-secondary'),
        backgroundColor: css('--text-secondary'), borderWidth: 2, pointRadius: 0, fill: false }] : [])] } });
  }

  // Los no confiables van al final y sin resaltar: ordenados por litros libres encabezarían la tabla por estar mal cargados.
  const todos = [...(d.grupos || [])].sort((a, b) => b.confiable - a.confiable || (b.litros_libres ?? -1e9) - (a.litros_libres ?? -1e9));
  document.getElementById('ll-tabla-grupos').innerHTML = !todos.length ? '<p class="rend-info">Ningún grupo de ordeñe tiene a la vez descargas y leche en el período.</p>' : mxTabla(
    ['Grupo', 'Vacas', 'Leche por vaca', 'Come por vaca', 'Alimento por vaca y día', 'Alimento por litro', 'Litros para pagarlo', 'Litros libres', 'Días'],
    todos.map(x => [`${escHtml(x.grupo)}<small>${x.confiable ? `Lote ${escHtml(x.lote)}` : cvAviso('No confiable', 'mal')}</small>`,
      fmt(Math.round(x.vacas_promedio)), litros(x.kg_leche_vaca_dia), x.kg_ms_vaca_dia == null ? '—' : `${fmtDec(x.kg_ms_vaca_dia, 1)} kg`,
      pesos(x.costo_vaca_dia), pesos(x.costo_por_litro), litros(x.litros_para_pagar),
      x.litros_libres == null ? '—' : `${x.confiable ? `<b>${litros(x.litros_libres)}</b>` : litros(x.litros_libres)}<small>${fmtDec(x.pct_litros_libres, 1)}%</small>`,
      // El costo se divide por los días valorizados, que pueden ser menos que los que tienen materia seca.
      fmt(x.dias) + (x.dias_con_costo != null && x.dias_con_costo < x.dias ? `<small>${fmt(x.dias_con_costo)} con costo</small>` : '')]));

  const vacas = (d.vacas || []).filter(v => v.litros_libres != null);
  document.getElementById('ll-vacas').hidden = !vacas.length;
  document.getElementById('ll-tabla-vacas')._tabla ||= { orden: 'litros_libres', asc: false, filtros: {} };
  if (vacas.length) tablaInteractiva('ll-tabla-vacas', [
    { clave: 'rp', titulo: 'Vaca', tipo: 'num' },
    { clave: 'grupo', titulo: 'Grupo', tipo: 'texto' },
    { clave: 'lactancia', titulo: 'Lactancia', tipo: 'num' },
    { clave: 'dim', titulo: 'Días en leche', tipo: 'num' },
    { clave: 'kg_leche_dia', titulo: 'Leche, litros por día', tipo: 'num', fmt: v => fmtDec(v, 1) },
    { clave: 'costo_vaca_dia', titulo: 'Alimento por día (reparto)', tipo: 'num', fmt: pesos },
    { clave: 'litros_libres', titulo: 'Litros libres', tipo: 'num', fmt: v => `<b>${fmtDec(v, 1)}</b>` },
    { clave: 'pct_litros_libres', titulo: 'Libres, %', tipo: 'num', fmt: v => fmtDec(v, 1) },
  ], vacas, { orden: 'litros_libres' });
  document.getElementById('ll-diagnostico').innerHTML = llOrigen(dg);
}

async function cargarLitrosLibres() {
  const info = document.getElementById('ll-info');
  clearTimeout(llReintento);
  const este = ++llPedido, tambo = tamboActual, vigente = () => este === llPedido && tambo === tamboActual;
  if (!llDatos) { limpiarLitrosLibres(); info.textContent = 'Leyendo los costos…'; }      // nada de otro tambo ni de otro período
  try {
    const nuevo = await pedirJSON('/api/alimentacion/conversion?tambo=' +
      encodeURIComponent(tambo) + '&dias=' + document.getElementById('ll-dias').value);
    if (!vigente()) return;
    const repetida = lecturaRepetida(llDatos, nuevo);
    llDatos = nuevo;
    if (!repetida) pintarLitrosLibres();
    if (nuevo.recalculando) llReintento = setTimeout(cargarLitrosLibres, 15000);
  } catch (e) {
    if (!vigente()) return;
    if (e.calentando) { info.textContent = e.message; llReintento = setTimeout(cargarLitrosLibres, 4000); return; }
    llDatos = null;
    limpiarLitrosLibres();
    info.textContent = 'No se pudieron calcular los litros libres: ' + e.message;
  }
}

document.getElementById('ll-aplicar').addEventListener('click', () => {
  llDatos = null;
  cargarLitrosLibres();
});

// ---------------------------------------------------------------------------
// Conversión histórica. Ver `conversion_historica.py`: dos indicadores con
// frecuencias distintas a propósito (litros/MS semanal, sólidos/MS mensual).
// ---------------------------------------------------------------------------
let chDatos = null, chReintento = null, chTipo = 'line', chPedido = 0;
// `dibujar()` recibe el Chart ANTERIOR para destruirlo: si se le pasa un
// string, al repintar revienta con `.destroy is not a function`.
let chartChSem = null, chartChPartes = null, chartChCob = null, chartChMes = null, chartChMesLce = null, chartChLotes = null,
    chartChLactVacas = null, chartChLactLitros = null, chartChLibres = null;

// Decimales con coma, que es como se escriben los números acá. `fmt()` recorta
// a un decimal y una conversión de 1,656 quedaría en 1,7 — se pierde justo lo
// que se quiere comparar entre semanas.
function fmtDec(v, dec) {
  return v == null ? '—' : Number(v).toFixed(dec == null ? 3 : dec).replace('.', ',');
}

async function cargarConversionHistorica() {
  const info = document.getElementById('ch-info');
  clearTimeout(chReintento);
  const este = ++chPedido, tambo = tamboActual, vigente = () => este === chPedido && tambo === tamboActual;
  const desde = document.getElementById('ch-desde').value;
  if (!chDatos) { limpiarConversionHistorica(); info.textContent = 'Leyendo la historia…'; }      // nada de otro tambo ni de otro período
  try {
    const nuevo = await pedirJSON('/api/alimentacion/conversion-historica?tambo=' +
      encodeURIComponent(tambo) + (desde ? '&desde=' + desde : ''));
    if (!vigente()) return;
    const repetida = lecturaRepetida(chDatos, nuevo);
    chDatos = nuevo;
    if (!repetida) pintarConversionHistorica();
    if (nuevo.recalculando) chReintento = setTimeout(cargarConversionHistorica, 15000);
  } catch (e) {
    if (!vigente()) return;
    if (e.calentando) { info.textContent = e.message; chReintento = setTimeout(cargarConversionHistorica, 4000); return; }
    chDatos = null;
    limpiarConversionHistorica();
    info.textContent = 'No se pudo armar la historia: ' + e.message;
  }
}

function limpiarConversionHistorica() {
  [chartChSem, chartChPartes, chartChCob, chartChMes, chartChMesLce, chartChLotes, chartChLactVacas, chartChLactLitros, chartChLibres].forEach(g => g?.destroy());
  chartChSem = chartChPartes = chartChCob = chartChMes = chartChMesLce = chartChLotes = chartChLactVacas = chartChLactLitros = chartChLibres = null;
  ['ch-diagnostico', 'ch-kpis', 'ch-composicion', 'ch-libres-aviso', 'ch-tabla-semanas', 'ch-tabla-meses', 'ch-lact-diagnostico', 'ch-excluidos']
    .forEach(id => { document.getElementById(id).innerHTML = ''; });
  document.getElementById('ch-cuerpo').hidden = true;
}

const graficoCH = (canvasId, ref, labels, datasets, options) =>
  graficoTipado(canvasId, ref, labels, datasets, options, chTipo);

// '2026-S47' es la clave de la semana en el servidor; en la pantalla va su lunes ('lun 16/11/2026').
function chLunes(clave) {
  const [anio, sem] = clave.split('-S').map(Number), d = new Date(anio, 0, 4);      // el 4 de enero siempre cae en la semana 1
  d.setDate(d.getDate() - (d.getDay() + 6) % 7 + (sem - 1) * 7);
  return valorTarea(isoLocal(d));
}
const chMes = m => `${['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'][+m.slice(5, 7) - 1]} ${m.slice(0, 4)}`;
const chSigno = v => (Math.round(v * 10) > 0 ? '+' : '') + fmtDec(Math.round(v * 10) / 10 || 0, 1);
const CH_COLORES = [0, 6, 7, 1, 2, 4, 3];      // de SERIES
const chLinea = (label, data, i, mas) => ({ label, data, borderColor: SERIES[CH_COLORES[i % CH_COLORES.length]],
  backgroundColor: SERIES[CH_COLORES[i % CH_COLORES.length]], tension: 0, spanGaps: false, maxBarThickness: 26, ...mas });
function chOpciones(leyenda, dec, detalle) {
  const o = baseOpts(leyenda);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.y.beginAtZero = chTipo === 'bar';      // una barra con el eje cortado exagera la diferencia
  o.scales.y.ticks = { callback: v => fmtDec(v, dec) };
  o.plugins.tooltip = { callbacks: { label: it => ` ${it.dataset.label}: ${fmtDec(it.parsed.y, dec)}`,
    ...(detalle ? { afterBody: it => detalle(it[0].dataIndex) } : {}) } };
  return o;
}

function pintarConversionHistorica() {
  const d = chDatos;
  if (!d) return;
  const sem = d.semanas || [], meses = d.meses || [], recortadas = d.semanas_recortadas || [];
  document.getElementById('ch-cuerpo').hidden = false;          // antes de dibujar: oculto, el gráfico queda de 0 × 0
  document.getElementById('ch-info').textContent =
    `${sem.length} semanas con datos, ${sem.filter(s => !s.parcial).length} completas, del ${valorTarea(d.desde)} al ${valorTarea(d.hasta)}. ` +
    `Antes del ${valorTarea(d.inicio_alimentacion)} no hay descargas registradas.` +
    (recortadas.length ? ` Quedaron afuera, por tener muy pocos días de datos, las semanas del ${recortadas.map(chLunes).join(', ')}.` : '') +
    textoDiasSinTotal(d.dias_sin_total) + avisoDeLectura(d);

  // Va antes que ningún número: si la serie mide el registro de descargas y no el rodeo, leer «mejoró» es el error a evitar.
  const dg = d.diagnostico || {};
  document.getElementById('ch-diagnostico').innerHTML = `<p class="rend-info">${(dg.semanas || 0) < 4
    ? `${cvAviso('Todavía no se puede leer como tendencia.')} Hacen falta al menos cuatro semanas completas y hay ${fmt(dg.semanas || 0)}.`
    : !dg.confiable
      ? `${cvAviso('No la leas como mejora o empeora del rodeo.', 'mal')} En ${fmt(dg.semanas)} semanas completas, la conversión se mueve con los kg de materia seca
        cargados (correlación ${fmtDec(dg.corr_ms, 2)}) y no con la leche (${fmtDec(dg.corr_leche, 2)}): cuando sube, en general es que se registró menos comida.
        Se corrige registrando todas las descargas de todos los lotes. Mientras tanto, mirá el nivel general y la comparación entre lotes.`
      : `${cvAviso('Se puede leer como tendencia.', 'bien')} La conversión sigue a la leche (correlación ${fmtDec(dg.corr_leche, 2)}) más que a la materia seca
        cargada (${fmtDec(dg.corr_ms, 2)}).`}</p>`;

  const comp = sem.filter(s => !s.parcial), t = d.tendencia || {}, ult = comp[comp.length - 1];
  const mesesSol = meses.filter(m => m.conversion_solidos != null), solUlt = mesesSol[mesesSol.length - 1];
  const origenMes = m => m.fuente === 'control' ? `Control del ${valorTarea(m.control)}`
    : m.fuente === 'usina' ? 'La Serenísima' : m.fuente === 'manual' ? 'Cargado a mano' : 'Sin grasa ni proteína';
  const sinComposicion = meses.length - mesesSol.length, compo = d.composicion || {};
  document.getElementById('ch-kpis').innerHTML = entCifras([
    ['Última semana completa', ult ? `${fmtDec(ult.conversion, 2)} l` : '—', ult ? `Por kg de materia seca. Semana del ${valorTarea(ult.desde)}.` : 'Sin semanas completas.'],
    ['Últimas 4 semanas', t.ultimas4 == null ? '—' : `${fmtDec(t.ultimas4, 2)} l`,
      t.previas4 == null ? 'Faltan semanas para comparar.' : `En las 4 anteriores, ${fmtDec(t.previas4, 2)} l.`],
    ['Sólidos por kg de materia seca', solUlt ? fmtDec(solUlt.conversion_solidos, 3) : '—', solUlt ? `${chMes(solUlt.mes)}. ${origenMes(solUlt)}.` : 'Sin grasa ni proteína.'],
    ['Corregida por energía', solUlt && solUlt.conversion_lce != null ? `${fmtDec(solUlt.conversion_lce, 2)} kg` : '—',
      !solUlt ? 'Sin grasa ni proteína.' : solUlt.lactosa == null ? 'Sin lactosa medida.' : `Con lactosa de ${fmtDec(solUlt.lactosa, 2)}%.`]]);
  document.getElementById('ch-composicion').innerHTML = !sinComposicion ? ''
    : `${cvAviso(`${sinComposicion === 1 ? 'Un mes' : `${fmt(sinComposicion)} meses`} sin grasa ni proteína.`)} No hay control lechero, ni dato de La Serenísima, ni valores cargados a mano
      en Configuración, Alimentación. La tabla muestra solo la leche.` + (compo.sin_usina ? ` ${escHtml(compo.sin_usina)}` : '');

  // --- Semana a semana ---
  const et = sem.map(s => etiquetaDia(s.desde));
  const detalle = i => [`Del ${valorTarea(sem[i].desde)} al ${valorTarea(sem[i].hasta)}`, `${fmt(sem[i].vacas_prom)} vacas, ${fmtDec(sem[i].cobertura, 0)}% del rodeo`,
    ...(sem[i].parcial ? ['Semana parcial'] : [])];
  chartChSem = graficoCH('chart-ch-sem', chartChSem, et, [chLinea('Litros por kg', sem.map(s => s.conversion), 0,
    // Las parciales se marcan, no se esconden: sacarlas dejaría un hueco sin explicación.
    { pointRadius: sem.map(s => s.parcial ? 6 : 3), pointStyle: sem.map(s => s.parcial ? 'triangle' : 'circle') })], chOpciones(false, 2, detalle));
  chartChPartes = graficoCH('chart-ch-partes', chartChPartes, et, [
    chLinea('Leche, litros', sem.map(s => s.litros_vaca), 0), chLinea('Materia seca, kg', sem.map(s => s.ms_vaca), 1)], chOpciones(true, 1, detalle));
  const lotes = Object.keys(d.lotes || {}).sort();
  chartChLotes = graficoCH('chart-ch-lotes', chartChLotes, et, lotes.map((l, i) => {
    const porSem = Object.fromEntries((d.lotes[l] || []).map(x => [x.semana, x.conversion]));
    return chLinea(l, sem.map(s => porSem[s.semana] ?? null), i);
  }), chOpciones(true, 2));
  const oc = baseOpts(false);
  oc.scales.y.max = 100;
  oc.scales.y.ticks = { callback: v => `${v}%` };
  oc.plugins.tooltip = { callbacks: { label: it => ` ${fmtDec(it.parsed.y, 0)}% del rodeo` } };
  chartChCob = dibujar('chart-ch-cob', chartChCob, { type: 'bar', options: oc, data: { labels: et,
    datasets: [{ data: sem.map(s => s.cobertura), backgroundColor: sem.map(s => s.parcial ? css('--warning') : SERIES[0]), maxBarThickness: 26 }] } });

  document.getElementById('ch-tabla-semanas').innerHTML = !sem.length ? '<p class="rend-info">Ninguna semana con datos.</p>' : mxTabla(
    ['Semana del', 'Vacas', 'Leche por vaca', 'Come por vaca', 'Leche por kg de MS', 'Alimento por vaca y día', 'Litros libres', 'Rodeo incluido', 'Días'],
    [...sem].reverse().map(s => [`${valorTarea(s.desde)}${s.parcial ? `<small>${cvAviso('Parcial')}</small>` : ''}`,
      fmt(s.vacas_prom), litros(s.litros_vaca), s.ms_vaca == null ? '—' : `${fmtDec(s.ms_vaca, 1)} kg`, `<b>${fmtDec(s.conversion, 2)}</b>`, pesos(s.costo_vaca_dia),
      // Con la cobertura al lado: una semana valorizada a medias da un margen que parece bueno y no se compara con las completas.
      s.litros_libres == null ? '—' : `${litros(s.litros_libres)}<small>${s.parcial_costo ? `con costo de ${fmtDec(s.cobertura_costo, 0)}% de las vacas` : `${fmtDec(s.pct_litros_libres, 0)}%`}</small>`,
      `${fmtDec(s.cobertura, 0)}%`, fmt(s.dias)]));

  // --- Litros libres: solo con precios. Las semanas valorizadas a medias no van al gráfico: dibujarían una mejora que no pasó. ---
  const todasLibres = sem.filter(s => s.litros_libres != null), conLibres = todasLibres.filter(s => !s.parcial_costo);
  const parciales = todasLibres.filter(s => s.parcial_costo), pr = d.precios || {};
  document.getElementById('ch-libres-cont').hidden = !todasLibres.length;
  document.getElementById('ch-libres-aviso').innerHTML = [
    ...[pr.aviso_mixer, pr.aviso_estimado].filter(Boolean).map(x => cvAviso(escHtml(x))),
    ...(parciales.length ? [`${cvAviso(`${parciales.length === 1 ? 'Una semana queda' : `${fmt(parciales.length)} semanas quedan`} fuera del gráfico.`)} Solo se pudo valorizar una parte del rodeo:
      ${parciales.map(s => `${valorTarea(s.desde)} (${fmtDec(s.cobertura_costo, 0)}% de las vacas)`).join(', ')}. Se arregla cargando los precios que faltan, listados en «Litros libres».`] : []),
  ].map(x => `<p class="rend-info">${x}</p>`).join('');
  const ol = baseOpts(true);
  ol.interaction = { mode: 'index', intersect: false };
  ol.scales.x.stacked = ol.scales.y.stacked = true;
  ol.plugins.tooltip = { callbacks: { label: it => ` ${it.dataset.label}: ${litros(it.parsed.y)}`,
    afterBody: it => `Queda libre el ${fmtDec(conLibres[it[0].dataIndex].pct_litros_libres, 0)}%` } };
  if (chartChLibres) { chartChLibres.destroy(); chartChLibres = null; }
  if (conLibres.length) chartChLibres = dibujar('chart-ch-libres', null, { type: 'bar', options: ol, data: { labels: conLibres.map(s => etiquetaDia(s.desde)), datasets: [
    { label: 'Se van en el alimento', data: conLibres.map(s => s.litros_vaca == null ? null : +(s.litros_vaca - s.litros_libres).toFixed(1)), backgroundColor: SERIES[1], maxBarThickness: 26 },
    { label: 'Litros libres', data: conLibres.map(s => s.litros_libres), backgroundColor: SERIES[0], maxBarThickness: 26 }] } });

  // --- Mes a mes ---
  document.getElementById('ch-meses-graficos').hidden = !mesesSol.length;
  if (mesesSol.length) {
    const em = mesesSol.map(m => chMes(m.mes)), de = i => { const m = mesesSol[i]; return [origenMes(m),
      `Grasa ${fmtDec(m.grasa, 2)}%, proteína ${fmtDec(m.proteina, 2)}%${m.lactosa == null ? ', sin lactosa medida' : `, lactosa ${fmtDec(m.lactosa, 2)}%`}`]; };
    chartChMes = graficoCH('chart-ch-mes', chartChMes, em, [chLinea('Kg de sólidos', mesesSol.map(m => m.conversion_solidos), 0)], chOpciones(false, 3, de));
    chartChMesLce = graficoCH('chart-ch-mes-lce', chartChMesLce, em, [chLinea('Kg de leche corregida', mesesSol.map(m => m.conversion_lce), 0)], chOpciones(false, 2, de));
  }
  document.getElementById('ch-tabla-meses').innerHTML = !meses.length ? '<p class="rend-info">Ningún mes con datos.</p>' : mxTabla(
    ['Mes', 'Grasa', 'Proteína', 'Lactosa', 'Materia seca', 'Leche por kg de MS', 'Sólidos por kg de MS', 'Corregida por kg de MS'],
    [...meses].reverse().map(m => [`${chMes(m.mes)}<small>${origenMes(m)}${m.vacas_control ? `, ${fmt(m.vacas_control)} vacas` : ''}</small>`,
      ...[m.grasa, m.proteina, m.lactosa].map(v => v == null ? '—' : `${fmtDec(v, 2)}%`), `${fmt(m.kg_ms)} kg<small>${fmtDec(m.cobertura, 0)}% del rodeo</small>`,
      fmtDec(m.conversion_leche, 2), `<b>${fmtDec(m.conversion_solidos, 3)}</b>`, fmtDec(m.conversion_lce, 2)]));

  pintarLactanciaHistorica(d.por_lactancia || {});

  // --- Lo que quedó afuera, con el motivo: son problemas de carga del tambo, y sin verlos parece que se cubre todo el rodeo ---
  const lista = x => x.map(v => escHtml(v)).join(', '), partes = [];
  (d.descartes || []).forEach(x => partes.push(`<b>${escHtml(x.lote)}</b>, ${x.semanas === 1 ? 'una semana' : `${fmt(x.semanas)} semanas`}: ` +
    `${escHtml(String(x.motivo).replace(/(\d)\.(\d)/g, '$1,$2').replace(/ de (\d+)-(\d+)$/, ' de lo posible ($1 a $2)'))}. Se arregla en el sistema de alimentación.`));
  if ((d.sin_mapear || []).length) partes.push(`<b>Grupos sin lote asignado:</b> ${lista(d.sin_mapear)}. Se asignan en «Conciliación de grupos».`);
  if ((d.fuera_ordene || []).length) partes.push(`<b>Grupos que no se ordeñan:</b> ${lista(d.fuera_ordene)}. Comen, pero su comida no va a leche.`);
  document.getElementById('ch-excluidos').innerHTML = !partes.length ? ''
    : `<section class="rend-g mx-g"><h3>Lo que quedó afuera</h3>${partes.map(x => `<p class="rend-info">${x}</p>`).join('')}</section>`;
}

const NOMBRE_LACT = { 'L1': 'Primera', 'L2': 'Segunda', 'L3+': 'Tercera o más' };

function pintarLactanciaHistorica(pl) {
  const sem = pl.semanas || [], buckets = ['L1', 'L2', 'L3+'], et = sem.map(s => etiquetaDia(s.desde));
  const o = baseOpts(true);
  o.interaction = { mode: 'index', intersect: false };
  o.scales.x.stacked = o.scales.y.stacked = true;
  o.plugins.tooltip = { callbacks: { label: it => ` ${it.dataset.label}: ${fmt(it.parsed.y)} vacas`, afterBody: it => `Primera cría: ${fmtDec(sem[it[0].dataIndex].pct_l1, 0)}%` } };
  chartChLactVacas = dibujar('chart-ch-lact-vacas', chartChLactVacas, { type: 'bar', options: o, data: { labels: et,
    datasets: buckets.map((b, i) => chLinea(NOMBRE_LACT[b], sem.map(s => s.dias ? Math.round(s.buckets[b].vacas / s.dias) : null), i)) } });
  chartChLactLitros = graficoCH('chart-ch-lact-litros', chartChLactLitros, et,
    buckets.map((b, i) => chLinea(NOMBRE_LACT[b], sem.map(s => s.buckets[b].litros_vaca), i)), chOpciones(true, 1));

  // ¿El promedio cambió porque cada vaca rinde distinto o porque cambió la mezcla de lactancias?
  const descs = pl.descomposiciones || [], TITULOS = { 'todo el rango medido': 'Desde el comienzo', 'desde el pico': 'Desde el mejor momento del rodeo' };
  document.getElementById('ch-lact-diagnostico').innerHTML = !descs.length
    ? '<p class="rend-info">Hacen falta al menos ocho semanas completas para separar cuánto cambió por la mezcla y cuánto por lo que rinde cada lactancia.</p>'
    : `<div class="rend-grilla mx-g">${descs.map(ds => {
      const mezcla = ds.efecto_mezcla, manda = Math.abs(mezcla) >= Math.abs(ds.efecto_productividad);
      const lectura = Math.abs(ds.delta_total) < 0.1 ? 'El promedio casi no cambió.'
        : mezcla >= 0 ? 'La mezcla no le restó al promedio.'
        : ds.delta_total > 0 ? 'Entraron más vacas que dan menos, pero el promedio subió porque cada lactancia produjo más.'
        : manda ? 'La baja se explica sobre todo por la mezcla: hoy hay más vacas de las lactancias que dan menos.'
        : 'La baja es sobre todo porque cada lactancia produce menos.';
      const tramo = x => `las semanas del ${chLunes(x[0])} al ${chLunes(x[x.length - 1])}`;
      return `<section class="rend-g"><h3>${escHtml(TITULOS[ds.etiqueta] || ds.etiqueta)}</h3>
        <p class="rend-que">Compara ${tramo(ds.semanas_a)} con ${tramo(ds.semanas_b)}.</p>
        <p class="rend-info"><b>De ${litros(ds.litros_vaca_a)} a ${litros(ds.litros_vaca_b)} por vaca (${chSigno(ds.delta_total)}).</b>
          Por la mezcla, ${chSigno(mezcla)}. Por lo que rinde cada lactancia, ${chSigno(ds.efecto_productividad)}. ${lectura}</p>
        <div class="rend-tabla">${mxTabla(['Lactancia', 'Del rodeo, antes', 'Después', 'Leche, antes', 'Después'], buckets.map(b => { const x = ds.detalle[b];
          return [NOMBRE_LACT[b], `${fmtDec(x.share_a, 0)}%`, `${fmtDec(x.share_b, 0)}%`, litros(x.litros_vaca_a), litros(x.litros_vaca_b)]; }))}</div></section>`;
    }).join('')}</div>`;
}

document.getElementById('ch-aplicar').addEventListener('click', () => {
  chDatos = null;
  cargarConversionHistorica();
});
conectarSelectorTipo('ch-tipo', t => { chTipo = t; pintarConversionHistorica(); });

