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
let cvDatos = null, chartCv = null, chartCvLce = null, cvReintento = null;
let cvMixer = null;             // las cifras de la pantalla de inicio del mixer (null = hay que pedirlas)

// $ con separador de miles y sin decimales: los pesos por vaca/día andan en los
// miles y los centavos son ruido a esa escala.
const pesos = v => v == null ? '—'
  : '$' + Number(v).toLocaleString('es-AR', {maximumFractionDigits: 0});
const litros = v => v == null ? '—' : Number(v).toFixed(1) + ' l';

// De dónde sale la plata, y qué le falta. Va junto al diagnóstico de materia
// seca porque es el mismo tipo de información: cómo se construyó el número.
function pintarDiagnosticoPrecios(dg) {
  const pr = dg.precios || {};
  if (!pr.insumos && !pr.error && !pr.aviso_mixer) return '';
  const cob = Object.entries(dg.cobertura_precios || {});
  const flojas = cob.filter(([, p]) => p < 95);
  const faltan = dg.ingredientes_sin_precio || [];
  const planilla = `la planilla del tambo (<b>${escHtml(pr.archivo || '—')}</b>)`;
  let h = `<br><br><b>De dónde sale el costo.</b> ` + (pr.usa_mixer
    ? `El precio de cada ingrediente sale de <b>MixerOne</b> (en dólares por tonelada: ${(dg.ingredientes_del_mixer || []).length}
       de los que se usaron) y ${planilla} completa los que faltan`
    : `Los precios salen de ${planilla}: ${pr.insumos || 0} insumos`);
  if (pr.precio_litro) {
    h += `${pr.usa_mixer ? '. La leche se toma a' : ', leche a'} <b>${pesos(pr.precio_litro)}</b> el litro`;
    if (pr.tipo_cambio) h += ` (tipo de cambio $${fmt(pr.tipo_cambio)})`;
  }
  h += `. El costo de cada receta es la suma de sus ingredientes por sus kg, y de ahí se imputa a
    los kg descargados a cada lote. Se calcula sobre <b>kg frescos</b>, que es como se carga el
    mixer y como se factura, no sobre materia seca.`;
  if (pr.error) h += `<br><b style="color:var(--critical)">⚠ ${escHtml(pr.error)}</b>`;
  if (pr.aviso_mixer) h += `<br><b style="color:var(--critical)">⚠ ${escHtml(pr.aviso_mixer)}</b>`;
  if (pr.aviso_estimado) {
    h += `<br><b style="color:var(--critical)">⚠ ${escHtml(pr.aviso_estimado)}</b>`;
  }
  // Una receta con precios incompletos NO reporta costo: mejor sin número que
  // con uno que parece la ración entera y es una parte.
  if (flojas.length) {
    h += `<br>Recetas con precios incompletos, que por eso quedan sin costo: ` +
      flojas.map(([n, p]) => `${escHtml(n)} <b>${p}%</b> de sus kg con precio`).join(' · ') + '.';
  }
  if (faltan.length) {
    h += `<br>Ingredientes sin precio (cargalos en ${pr.usa_mixer ? 'MixerOne o en ' : ''}la planilla), del que más pesa al que menos: ` +
      faltan.slice(0, 8).map(x => `${escHtml(x.ingrediente)} (${fmt(x.kg)} kg)`).join(' · ') +
      (faltan.length > 8 ? ` y ${faltan.length - 8} más.` : '.');
  }
  h += `<br><b>Los litros libres solo descuentan el alimento</b>: no hay mano de obra, sanidad ni
    estructura. Y el costo por vaca es un reparto del corral en partes iguales, no una medición
    individual — sirve para comparar grupos, no vacas de un mismo grupo.`;
  return h;
}

// De dónde salieron la grasa, la proteína y la lactosa (ver composicion_leche.py).
const CV_ORIGEN = { control: 'control', usina: 'La Serenísima', manual: 'a mano' };
const CV_ORIGEN_LARGO = { control: 'el control lechero', usina: 'La Serenísima', manual: 'lo cargado a mano' };
const cvValores = v => `grasa ${fmtDec(v.grasa, 2)} % · proteína ${fmtDec(v.proteina, 2)} %` +
  (v.lactosa ? ` · lactosa ${fmtDec(v.lactosa, 2)} %` : '');

function cvTextoComposicion(d) {
  const comp = d.composicion || {}, r = d.resumen || {}, porVaca = r.vacas_por_fuente || {};
  const usadas = ['control', 'usina', 'manual'].filter(f => (r.fuentes_usadas || []).includes(f) || porVaca[f]);
  if (!usadas.length) {
    if (!r.grupos_confiables) return '';
    return `<span class="chip rojo">Sin grasa ni proteína</span> No hay control lechero, ni dato de La Serenísima,
      ni valores cargados a mano para el período: igual salen la materia seca, la leche, el costo y los kg de leche
      por kg de MS. Para ver los sólidos, cargalos en <b>⚙ Configuración › Alimentación</b> o cargá el control
      lechero en DelPro.` + (comp.sin_usina ? `<br>${escHtml(comp.sin_usina)}` : '');
  }
  const partes = [];
  if (usadas.includes('control')) partes.push('<b>control lechero</b>, medido en cada vaca');
  // Con control lechero de por medio, la usina o lo cargado a mano completan solo a las vacas que no lo tienen.
  const paraQuienes = `el mismo para ${usadas.includes('control') ? 'las vacas sin control' : 'todas las vacas'}`;
  if (usadas.includes('usina') && comp.usina) {
    const u = comp.usina;
    partes.push(`<b>La Serenísima</b>: ${cvValores(u)}, ${paraQuienes} (promedio de ${fmt(u.entregas)} ` +
      `entregas del ${opDia(u.desde)} al ${opDia(u.hasta)}` +
      (u.fuera_del_periodo ? '; no hay entregas con análisis dentro del período' : '') + ')');
  }
  if (usadas.includes('manual') && comp.manual) {
    partes.push(`<b>cargado a mano</b>: ${cvValores(comp.manual)}, ${paraQuienes}`);
  }
  let texto = 'Grasa, proteína y lactosa — ' + partes.join(' · ') + '.';
  if (comp.fuente && !usadas.includes(comp.fuente)) {
    texto = `<span class="chip ambar">Sin dato de ${CV_ORIGEN_LARGO[comp.fuente]}</span> ${texto}` +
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
  if (falla) {
    return `<div class="aviso" style="margin-top:8px">
      <span class="chip ambar">Sin las cifras ${m.proveedor ? 'de ' + quien : 'del mixer'}</span> ${escHtml(falla)}</div>`;
  }
  const k = m.kpis;
  if (!k) return '';
  const r = (d && d.resumen) || {};
  const dec = v => fmtDec(v, 2), entero = v => v == null ? '—' : fmt(Math.round(v));
  const fichas = [
    ['Vacas en ordeñe', entero(k.vacas), entero(r.vacas_ordene_dia)],
    ['Producción individual (kg/vaca/día)', dec(k.leche_vaca), dec(r.kg_leche_vaca_dia)],
    ['Consumo MS (kg/vaca/día)', dec(k.ms_vaca), dec(r.kg_ms_vaca_dia)],
    ['Conversión (kg leche/kg MS)', dec(k.conversion), dec(r.conversion_leche_tambo)],
  ].map(([rotulo, suya, nuestra]) => `<div class="tile"><div class="label">${rotulo}</div>` +
    `<div class="value">${suya}</div><div class="contra">LactIA: ${nuestra}</div></div>`).join('');
  const fechas = d && d.desde ? `, del ${opDia(d.desde)} al ${opDia(d.hasta)}` : '';
  return `<h3 class="g-titulo" style="margin-top:12px">Como lo muestra ${quien}, y la cuenta de LactIA</h3>
    <section class="kpis">${fichas}</section>
    <div class="aviso" style="margin-top:6px">La cifra grande es la de ${quien}, tal cual: no cambia con el período de
      arriba, y sus vacas y su consumo por vaca salen de las cabezas cargadas a mano en sus corrales. La de LactIA sale
      de la leche de DelPro y de las descargas del mixer${fechas}, solo en los grupos de ordeñe con materia seca
      confiable.</div>`;
}

function pintarComparacionMixer() {
  document.getElementById('cv-mixer').innerHTML = cvComparacionMixer(cvMixer, cvDatos);
}

// Los días que no se contaron porque DelPro no tiene completo su total de leche (`dias`: «AAAA-MM-DD», en orden). Se
// nombran si son pocos; si son muchos, cuántos y el último.
function textoDiasSinTotal(dias) {
  const n = (dias || []).length;
  if (!n) return '';
  const cuales = n > 5 ? `${n} días, el último ${opDia(dias[n - 1])}`
    : n === 1 ? opDia(dias[0]) : `${dias.slice(0, -1).map(opDia).join(', ')} y ${opDia(dias[n - 1])}`;
  return ` No se ${n === 1 ? 'contó' : 'contaron'} ${cuales}: DelPro no tiene completo el total de leche de ` +
    `${n === 1 ? 'ese día' : 'esos días'}, así que no entran ni su leche ni su comida.`;
}

function pintarConversion() {
  const d = cvDatos, r = d.resumen || {}, cob = d.cobertura || {};
  const conv = r.conversion_tambo;
  // Hay grupos para analizar pero ninguna grasa ni proteína de ningún lado: la leche por kg de MS toma su lugar.
  const sinSolidos = !!r.grupos_confiables && !r.grupos_con_solidos;
  // El número solo no dice nada: se lo ubica contra las referencias de la
  // industria para vacas de alta producción.
  const juicio = conv == null ? ''
    : conv >= r.referencia_buena ? 'por encima de lo bueno'
    : conv >= r.referencia_baja ? 'en la banda habitual'
    : 'por debajo de la banda habitual';

  // La misma conversión con la leche corregida por energía (grasa + proteína + lactosa). Sin colores de
  // referencia: no hay una banda confirmada para esta unidad.
  const lce = r.conversion_lce_tambo, pctLac = r.pct_lactosa_medida, pctMano = r.pct_lactosa_manual;
  const porVaca = r.vacas_por_fuente || {}, conSolidosV = r.vacas_con_solidos || 0;
  const origenVacas = ['control', 'usina', 'manual'].filter(f => porVaca[f]).map(f => `${fmt(porVaca[f])} ${CV_ORIGEN[f]}`);
  if (r.vacas > conSolidosV) origenVacas.push(`${fmt(r.vacas - conSolidosV)} sin dato`);
  const porQueNo = sinSolidos ? 'sin grasa ni proteína' : 'sin grupos confiables';
  document.getElementById('cv-kpis').innerHTML = [
    ['Conversión del tambo', fmtDec(conv, 3), conv == null ? porQueNo : `kg sólidos / kg MS · ${juicio}`],
    ['Leche por kg de materia seca', fmtDec(r.conversion_leche_tambo, 2), 'kg de leche / kg MS'],
    ['Eficiencia corregida por energía', fmtDec(lce, 2),
      lce == null ? porQueNo : `kg LCE / kg MS · ${fmt(r.kg_lce_total)} kg de leche corregida`],
    ['Materia seca', fmt(r.kg_ms_total) + ' kg', 'entregada en el período'],
    ['Sólidos producidos', sinSolidos ? '—' : fmt(r.kg_solidos_total) + ' kg', 'grasa + proteína'],
    ['Rodeo en ordeñe analizado', (cob.pct == null ? '—' : cob.pct + ' %'),
      `${fmt(cob.cabezas_analizadas)} de ${fmt(cob.cabezas_ordene)} vacas`],
    ['Vacas con sólidos', fmt(conSolidosV),
      porVaca.control && porVaca.control === r.vacas ? 'todas con control lechero' : origenVacas.join(' · ')],
  ].map(([l, v, sub]) => `<div class="tile"><div class="label">${l}</div>` +
    `<div class="value">${v}</div><div class="label">${sub}</div></div>`).join('');

  document.getElementById('cv-composicion').innerHTML = cvTextoComposicion(d);
  pintarComparacionMixer();

  // De dónde salió la lactosa de la leche corregida por energía: si no se midió, el número usa la ecuación
  // sin lactosa y no hay que leerlo como si la incluyera.
  document.getElementById('cv-energia').innerHTML = lce == null ? ''
    : pctLac >= 100 ? `Lactosa medida en <b>toda</b> la leche del cálculo.`
    : pctLac > 0
      ? `<span class="chip ambar">Lactosa medida en el ${fmtDec(pctLac, 0)} % de la leche</span> El resto
        ${pctMano ? 'la tiene cargada a mano o ' : ''}usa la ecuación sin lactosa (supone 4,61 %).`
    : pctMano > 0
      ? `<span class="chip ambar">Lactosa cargada a mano</span> No está medida: es la de ⚙ Configuración` +
        (pctMano >= 100 ? '.' : ` en el ${fmtDec(pctMano, 0)} % de la leche; el resto usa la ecuación sin lactosa (supone 4,61 %).`)
      : `<span class="chip rojo">Sin lactosa medida</span> Lo usado en el período no la trae: la corrección por
        energía usa la ecuación sin lactosa (supone 4,61 %), o sea que da otro peso a la grasa y la proteína pero
        <b>no mide la lactosa del rodeo</b>. Para que entre, hay que cargarla en el control lechero de DelPro` +
        (porVaca.manual ? ' o en ⚙ Configuración › Alimentación («Lactosa a mano»).' : '.');

  // La economía (litros libres, costo, aviso de precios estimados) vive en su propia
  // pestaña, «Litros libres» (pintarLitrosLibres). Acá NO se toca: esos elementos ya no
  // existen en esta pestaña y escribirles cortaba la función entera antes de dibujar el
  // gráfico y las tablas de abajo ("Cannot set properties of null (setting 'innerHTML')").

  const g = d.grupos || [];
  // Al gráfico van SOLO los confiables. Un grupo con descargas incompletas
  // dibuja la barra más alta justamente por estar mal, y una barra alta se lee
  // como "el mejor" antes de que nadie llegue a leer la aclaración.
  const gc = g.filter(x => x.confiable);
  const haySolidos = gc.some(x => x.conversion != null);
  document.getElementById('cv-titulo-grupo').textContent = haySolidos || !gc.length
    ? 'Por grupo — el indicador confiable' : 'Por grupo — kg de leche por kg de materia seca';
  const o = baseOpts(true);
  o.scales.y.title = { display: true, text: haySolidos ? 'kg sólidos / kg MS' : 'kg leche / kg MS' };
  chartCv = dibujar('chart-cv', chartCv, {
    type: 'bar',
    data: {
      labels: gc.map(x => x.grupo),
      datasets: [haySolidos
        ? { label: 'Conversión', data: gc.map(x => x.conversion),
            backgroundColor: gc.map(x => x.conversion >= r.referencia_buena ? '#4f9a94'
              : x.conversion >= r.referencia_baja ? '#d9a066' : '#b3382c') }
        : { label: 'Leche por kg de materia seca', data: gc.map(x => x.conversion_leche), backgroundColor: '#38bdf8' },
      ],
    },
    options: o,
  });

  // Lo mismo con la leche corregida por energía. Otra unidad (kg LCE / kg MS), por eso otro gráfico, y de un
  // solo color: no hay límites de referencia confirmados para pintar buena o mala. Sin composición no se muestra.
  document.getElementById('cv-lce-cont').hidden = !gc.some(x => x.conversion_lce != null);
  const oL = baseOpts(true);
  oL.scales.y.title = { display: true, text: 'kg LCE / kg MS' };
  oL.plugins.tooltip = { callbacks: { afterBody: (it) => {
    const x = gc[it[0].dataIndex];
    return x ? `${fmtDec(x.kg_lce_vaca_dia, 2)} kg LCE por vaca y día · ` +
      `${fmtDec(x.energia_mcal_kg, 3)} Mcal/kg de leche · lactosa medida en el ${fmtDec(x.pct_lactosa_medida, 0)} % de la leche`
      : '';
  } } };
  chartCvLce = dibujar('chart-cv-lce', chartCvLce, {
    type: 'bar',
    data: {
      labels: gc.map(x => x.grupo),
      datasets: [
        { label: 'Eficiencia corregida por energía', data: gc.map(x => x.conversion_lce),
          backgroundColor: '#38bdf8' },
      ],
    },
    options: oL,
  });

  // Qué vacas de ordeñe NO se están analizando y por qué. Va arriba de todo y en
  // rojo: la tabla de abajo solo muestra lo que sí se pudo calcular, así que sin
  // esto el rodeo que falta queda invisible.
  const fuera = cob.fuera || [];
  document.getElementById('cv-avisos').innerHTML = fuera.length
    ? `<div class="aviso" style="padding:6px 0"><span class="chip rojo">Sin analizar</span>
        <b>${fmt(fuera.reduce((s, x) => s + x.cabezas, 0))} vacas en ordeñe</b> quedan afuera del
        indicador. El motivo de cada grupo:</div>` +
      fuera.map(x => `<div class="aviso" style="padding:4px 0 4px 18px">
        <b>${escHtml(x.grupo)}</b> (${fmt(x.cabezas)} cabezas): ${escHtml(x.motivo)}</div>`).join('')
    : '';

  tablaInteractiva('cv-tabla-grupos', [
    { clave: 'grupo', titulo: 'Grupo', tipo: 'texto',
      fmt: (v, f) => f.confiable ? v : `${v} <span class="chip rojo">no confiable</span>` },
    { clave: 'lote', titulo: 'Lote', tipo: 'texto' },
    { clave: 'vacas_promedio', titulo: 'Vacas', tipo: 'num' },
    { clave: 'kg_ms_vaca_dia', titulo: 'kg MS/vaca/día', tipo: 'num' },
    { clave: 'kg_leche_vaca_dia', titulo: 'kg leche/vaca/día', tipo: 'num' },
    { clave: 'conversion_leche', titulo: 'Leche / MS', tipo: 'num', fmt: v => v == null ? '—' : fmtDec(v, 2) },
    { clave: 'fuente_solidos', titulo: 'Origen', tipo: 'texto', fmt: v => CV_ORIGEN[v] || '—' },
    { clave: 'pct_solidos', titulo: '% sólidos', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 2) + ' %' },
    { clave: 'kg_solidos_vaca_dia', titulo: 'kg sólidos/vaca/día', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 2) },
    { clave: 'conversion', titulo: 'Conversión', tipo: 'num',
      fmt: v => v == null ? '—' : `<b>${fmtDec(v, 3)}</b>` },
    { clave: 'energia_mcal_kg', titulo: 'Energía Mcal/kg leche', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 3) },
    { clave: 'kg_lce_vaca_dia', titulo: 'kg LCE/vaca/día', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 2) },
    { clave: 'conversion_lce', titulo: 'LCE / MS', tipo: 'num',
      fmt: v => v == null ? '—' : `<b>${fmtDec(v, 3)}</b>` },
    { clave: 'pct_lactosa_medida', titulo: '% leche con lactosa medida', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 0) + ' %' },
    { clave: 'dias', titulo: 'Días con dato', tipo: 'num' },
  ], g, { orden: haySolidos ? 'conversion' : 'conversion_leche' });

  tablaInteractiva('cv-tabla-vacas', [
    { clave: 'rp', titulo: 'RP', tipo: 'num' },
    { clave: 'grupo', titulo: 'Grupo', tipo: 'texto' },
    { clave: 'lactancia', titulo: 'Lact.', tipo: 'num' },
    { clave: 'dim', titulo: 'DEL', tipo: 'num' },
    { clave: 'kg_leche_dia', titulo: 'kg leche/día', tipo: 'num' },
    { clave: 'fuente_solidos', titulo: 'Origen', tipo: 'texto', fmt: v => CV_ORIGEN[v] || '—' },
    { clave: 'grasa', titulo: '% grasa', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 2) },
    { clave: 'proteina', titulo: '% proteína', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 2) },
    { clave: 'lactosa', titulo: '% lactosa', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 2) },
    { clave: 'kg_solidos_dia', titulo: 'kg sólidos/día', tipo: 'num',
      fmt: v => v == null ? '—' : `<b>${fmtDec(v, 2)}</b>` },
    { clave: 'kg_lce_dia', titulo: 'kg LCE/día', tipo: 'num',
      fmt: v => v == null ? '—' : `<b>${fmtDec(v, 2)}</b>` },
    { clave: 'kg_ms_dia', titulo: 'kg MS/día (reparto)', tipo: 'num',
      fmt: v => v == null ? '—' : `<span class="aviso">${fmt(v)}</span>` },
    { clave: 'conversion_leche', titulo: 'Leche / MS', tipo: 'num', fmt: v => v == null ? '—' : fmtDec(v, 2) },
    { clave: 'conversion', titulo: 'Conversión', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 3) },
    { clave: 'conversion_lce', titulo: 'LCE / MS', tipo: 'num',
      fmt: v => v == null ? '—' : fmtDec(v, 3) },
  ], d.vacas || [], { orden: haySolidos ? 'kg_solidos_dia' : 'kg_leche_dia' });

  const dg = d.diagnostico || {};
  const recetas = Object.entries(dg.recetas || {});
  document.getElementById('cv-diagnostico').innerHTML =
    `<b>De dónde sale la materia seca.</b> El mixer no la entrega calculada: se saca del %MS de ` +
    `cada receta (kg de ingrediente × su %MS) aplicado a los kg descargados a cada lote. ` +
    `%MS por receta del período: ` +
    recetas.map(([n, p]) => `${n} <b>${p}%</b>`).join(' · ') + '.' +
    (dg.kg_sin_receta ? `<br>${fmt(dg.kg_sin_receta)} kg descargados quedaron afuera porque su ` +
      `mezcla se cargó antes del inicio del período y no se sabe con qué receta.` : '') +
    (dg.kg_negativos ? ` ${fmt(Math.abs(dg.kg_negativos))} kg de correcciones y devoluciones ` +
      `se descontaron.` : '') +
    pintarDiagnosticoPrecios(dg);

  document.getElementById('cv-info').innerHTML =
    `Período: <b>${d.desde}</b> a <b>${d.hasta}</b> (${d.dias} días). Termina en el último día ` +
    `${(d.dias_sin_total || []).includes(d.hasta) ? 'cargado' : 'completo de datos diarios'} de DelPro, ` +
    `no en hoy. ${d.grupos.length} grupo(s) de ordeñe con ` +
    `descargas y leche en el período.` + textoDiasSinTotal(d.dias_sin_total) + avisoDeLectura(d);
}

// Las tres pantallas de conversión muestran lo último calculado mientras se calcula de nuevo (05/12/2026).
function avisoDeLectura(d) {
  if (!d.vencido) return '';
  return ` ⏳ Calculado el ${fechaCortaIot(d.leido)}` +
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
  const dias = document.getElementById('cv-dias').value;
  cargarCifrasDelMixer();
  try {
    const nuevo = await pedirJSON('/api/alimentacion/conversion?tambo=' +
      encodeURIComponent(tamboActual) + '&dias=' + dias);
    const repetida = lecturaRepetida(cvDatos, nuevo);
    cvDatos = nuevo;
    if (!repetida) pintarConversion();
    if (nuevo.recalculando) cvReintento = setTimeout(cargarConversion, 15000);
  } catch (e) {
    // El 202 ("todavía calculando") viene como excepción, no como respuesta.
    if (e.calentando) { info.textContent = e.message; cvReintento = setTimeout(cargarConversion, 4000); return; }
    info.textContent = 'Error: ' + e.message;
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
let chartLlGrupos = null, chartLlLitro = null;

function pintarLitrosLibres() {
  const d = llDatos, ec = d.economia || {}, dg = d.diagnostico || {};
  const pr = dg.precios || {};

  document.getElementById('ll-aviso-precios').innerHTML = [
    pr.aviso_mixer ? `<b style="color:var(--critical)">⚠ ${escHtml(pr.aviso_mixer)}</b>` : '',
    pr.aviso_estimado
      ? `<span class="chip rojo">Estimado</span> <b style="color:var(--critical)">${escHtml(pr.aviso_estimado)}</b>`
      : '',
  ].filter(Boolean).join('<br>');

  const kpis = document.getElementById('ll-kpis');
  if (ec.hay_costo) {
    kpis.innerHTML = [
      ['Litros libres', litros(ec.litros_libres),
        `de ${litros(ec.kg_leche_vaca_dia)} · queda el ${ec.pct_litros_libres}%`],
      ['Se van en el alimento', litros(ec.litros_para_pagar),
        `a ${pesos(ec.precio_litro)} el litro`],
      ['Costo de la ración', pesos(ec.costo_vaca_dia),
        `por vaca y por día · ${pesos(ec.costo_por_litro)} por litro`],
      ['Sobre cuántas vacas', fmt(ec.vacas),
        `${ec.grupos_con_costo} de ${ec.grupos_confiables} grupo(s) valorizados`],
    ].map(([l, v, sub]) => `<div class="tile"><div class="label">${l}</div>` +
      `<div class="value">${v}</div><div class="label">${sub}</div></div>`).join('');
  } else {
    // Un solo cartel que dice QUÉ falta y dónde se arregla, en vez de cuatro
    // tarjetas con guiones que no explican nada.
    kpis.innerHTML = `<div class="tile" style="grid-column:1/-1;border-top-color:var(--muted)">
      <div class="label">Litros libres</div>
      <div class="value" style="font-size:15px">Sin datos todavía</div>
      <div class="label">${escHtml(ec.falta || 'Falta la planilla de precios.')}
        La ruta se define en ⚙ Configuración.</div></div>`;
  }

  // Solo los confiables: un grupo con descargas sin registrar tiene costo bajo
  // por estar mal cargado y dibujaría la barra de mejor margen del tambo.
  const g = (d.grupos || []).filter(x => x.confiable && x.litros_libres != null)
    .sort((a, b) => (b.pct_litros_libres || 0) - (a.pct_litros_libres || 0));

  const o1 = baseOpts(true);
  o1.scales.x.stacked = true;
  o1.scales.y.stacked = true;
  o1.scales.y.title = { display: true, text: 'litros / vaca / día' };
  chartLlGrupos = dibujar('chart-ll-grupos', chartLlGrupos, {
    type: 'bar',
    data: {
      labels: g.map(x => x.grupo),
      datasets: [
        { label: 'Litros libres', data: g.map(x => x.litros_libres),
          backgroundColor: '#4f9a94' },
        { label: 'Se van en el alimento', data: g.map(x => x.litros_para_pagar),
          backgroundColor: '#b3382c' },
      ],
    },
    options: o1,
  });

  const o2 = baseOpts(true);
  o2.scales.y.title = { display: true, text: '$ por litro' };
  const precio = ec.precio_litro;
  chartLlLitro = dibujar('chart-ll-litro', chartLlLitro, {
    type: 'bar',
    data: {
      labels: g.map(x => x.grupo),
      datasets: [
        { label: 'Costo del alimento por litro', data: g.map(x => x.costo_por_litro),
          backgroundColor: '#d9a066' },
        // La referencia va como línea sobre las barras: sin ella el costo por
        // litro es un número sin escala — no se sabe si $200 es mucho o poco.
        ...(precio ? [{
          label: 'Precio de la leche', type: 'line', data: g.map(() => precio),
          borderColor: '#4f9a94', borderWidth: 2, borderDash: [5, 4],
          pointRadius: 0, fill: false,
        }] : []),
      ],
    },
    options: o2,
  });

  tablaInteractiva('ll-tabla-grupos', [
    { clave: 'grupo', titulo: 'Grupo', tipo: 'texto',
      fmt: (v, f) => f.confiable ? v : `${v} <span class="chip rojo">no confiable</span>` },
    { clave: 'lote', titulo: 'Lote', tipo: 'texto' },
    { clave: 'vacas_promedio', titulo: 'Vacas', tipo: 'num' },
    { clave: 'kg_leche_vaca_dia', titulo: 'Litros/vaca/día', tipo: 'num' },
    { clave: 'kg_ms_vaca_dia', titulo: 'kg MS/vaca/día', tipo: 'num' },
    { clave: 'costo_vaca_dia', titulo: '$ alimento/vaca/día', tipo: 'num', fmt: pesos },
    { clave: 'costo_por_litro', titulo: '$ alimento/litro', tipo: 'num', fmt: pesos },
    { clave: 'litros_para_pagar', titulo: 'Litros para pagarlo', tipo: 'num', fmt: litros },
    // El chip va PEGADO al número, no solo en la columna Grupo. Un grupo con
    // descargas sin registrar sale con el mejor porcentaje de litros libres del
    // tambo —menos comida anotada es menos costo— y ordenando por esta columna
    // encabeza la tabla, lejos de la advertencia. Le pasa a Rodeo 9 (Enfermería),
    // que da 84,5% justamente por estar mal cargado.
    { clave: 'litros_libres', titulo: 'LITROS LIBRES', tipo: 'num',
      fmt: (v, f) => v == null ? '—'
        : (f.confiable ? `<b>${v.toFixed(1)}</b>` : `${v.toFixed(1)}`)
          + (f.pct_litros_libres != null
              ? ` <span class="aviso">(${f.pct_litros_libres}%)</span>` : '')
          + (f.confiable ? '' : ' <span class="chip rojo">no confiable</span>') },
    { clave: 'dias', titulo: 'Días con dato', tipo: 'num',
      // Los días valorizados pueden ser menos que los días con materia seca (una
      // receta sin costo se saltea), y el costo se divide por esos, no por todos.
      // Sin verlo, un grupo con la mitad de los días parece igual al resto.
      fmt: (v, f) => (f.dias_con_costo != null && f.dias_con_costo < v)
        ? `${v} <span class="aviso">(${f.dias_con_costo} con costo)</span>` : v },
  ], d.grupos || [], { orden: 'litros_libres' });

  tablaInteractiva('ll-tabla-vacas', [
    { clave: 'rp', titulo: 'RP', tipo: 'num' },
    { clave: 'grupo', titulo: 'Grupo', tipo: 'texto' },
    { clave: 'lactancia', titulo: 'Lact.', tipo: 'num' },
    { clave: 'dim', titulo: 'DEL', tipo: 'num' },
    { clave: 'kg_leche_dia', titulo: 'Litros/día', tipo: 'num' },
    { clave: 'costo_vaca_dia', titulo: '$ alimento/día (reparto)', tipo: 'num',
      fmt: v => v == null ? '—' : `<span class="aviso">${pesos(v)}</span>` },
    { clave: 'litros_libres', titulo: 'LITROS LIBRES', tipo: 'num',
      fmt: (v, f) => v == null ? '—'
        : `<b>${v.toFixed(1)}</b>` + (f.pct_litros_libres != null
            ? ` <span class="aviso">(${f.pct_litros_libres}%)</span>` : '') },
  ], (d.vacas || []).filter(v => v.litros_libres != null), { orden: 'litros_libres' });

  document.getElementById('ll-diagnostico').innerHTML = pintarDiagnosticoPrecios(dg);
  document.getElementById('ll-info').innerHTML =
    `Período: <b>${d.desde}</b> a <b>${d.hasta}</b> (${d.dias} días). Termina en el último día ` +
    `${(d.dias_sin_total || []).includes(d.hasta) ? 'cargado' : 'completo de datos diarios'} de DelPro, ` +
    `no en hoy.` + textoDiasSinTotal(d.dias_sin_total) + avisoDeLectura(d);
}

async function cargarLitrosLibres() {
  const info = document.getElementById('ll-info');
  clearTimeout(llReintento);
  const dias = document.getElementById('ll-dias').value;
  try {
    const nuevo = await pedirJSON('/api/alimentacion/conversion?tambo=' +
      encodeURIComponent(tamboActual) + '&dias=' + dias);
    const repetida = lecturaRepetida(llDatos, nuevo);
    llDatos = nuevo;
    if (!repetida) pintarLitrosLibres();
    if (nuevo.recalculando) llReintento = setTimeout(cargarLitrosLibres, 15000);
  } catch (e) {
    if (e.calentando) { info.textContent = e.message; llReintento = setTimeout(cargarLitrosLibres, 4000); return; }
    info.textContent = 'Error: ' + e.message;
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
let chDatos = null, chReintento = null, chTipo = 'line';
// `dibujar()` recibe el Chart ANTERIOR para destruirlo: si se le pasa un
// string, al repintar revienta con `.destroy is not a function`.
let chartChSem = null, chartChCob = null, chartChMes = null, chartChMesLce = null, chartChLotes = null,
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
  const desde = document.getElementById('ch-desde').value;
  try {
    const nuevo = await pedirJSON('/api/alimentacion/conversion-historica?tambo=' +
      encodeURIComponent(tamboActual) + (desde ? '&desde=' + desde : ''));
    const repetida = lecturaRepetida(chDatos, nuevo);
    chDatos = nuevo;
    if (!repetida) pintarConversionHistorica();
    if (nuevo.recalculando) chReintento = setTimeout(cargarConversionHistorica, 15000);
  } catch (e) {
    if (e.calentando) { info.textContent = e.message; chReintento = setTimeout(cargarConversionHistorica, 4000); return; }
    info.textContent = 'Error: ' + e.message;
  }
}

const graficoCH = (canvasId, ref, labels, datasets, options) =>
  graficoTipado(canvasId, ref, labels, datasets, options, chTipo);

function pintarConversionHistorica() {
  const d = chDatos;
  if (!d) return;
  const sem = d.semanas || [], meses = d.meses || [];
  const recortadas = d.semanas_recortadas || [];
  document.getElementById('ch-info').textContent =
    `${sem.length} semanas entre ${d.desde} y ${d.hasta}. ` +
    `La comida se cruza con la leche del mismo lote y día; la historia arranca en ` +
    `${d.inicio_alimentacion} porque antes no hay descargas registradas.` +
    (recortadas.length ? ` Quedaron afuera ${recortadas.join(', ')}: con muy pocos días de datos ` +
      `para representar la semana.` : '') + textoDiasSinTotal(d.dias_sin_total) + avisoDeLectura(d);

  // El diagnóstico va ARRIBA de todo y antes que ningún número: si la serie
  // está midiendo el registro de descargas en vez del rodeo, leer la tendencia
  // como "mejoró" es exactamente el error que hay que evitar.
  const dg = d.diagnostico || {};
  const cajaDg = document.getElementById('ch-diagnostico');
  if (dg.motivo && !dg.confiable) {
    cajaDg.innerHTML = `<div class="alerta-caja">
      <b>⚠ Esta serie todavía no mide el rodeo, mide cómo se cargaron las descargas.</b>
      <div style="margin-top:6px">Sobre ${dg.semanas} semanas completas, la conversión se mueve
      junto con los <b>kg de materia seca cargados</b> (r = ${fmtDec(dg.corr_ms)}) y casi nada con
      los <b>litros producidos</b> (r = ${fmtDec(dg.corr_leche)}). Cuando el gráfico sube, en
      general no es que las vacas rindieran más: es que se registró menos comida.</div>
      <div style="margin-top:6px">Se arregla del lado del mixer, no acá: hay que registrar todas
      las descargas de todos los lotes, todos los días. Mientras tanto, mirá el nivel general y la
      comparación entre lotes, no el sube-y-baja semana a semana.</div>
    </div>`;
  } else if (dg.semanas < 4) {
    cajaDg.innerHTML = `<div class="aviso">Con ${dg.semanas} semana(s) completa(s) todavía no se
      puede decir si la serie es confiable. Hacen falta al menos cuatro.</div>`;
  } else {
    cajaDg.innerHTML = `<div class="aviso">La conversión sigue a la leche producida
      (r = ${fmtDec(dg.corr_leche)}) más que a la materia seca cargada
      (r = ${fmtDec(dg.corr_ms)}): la variación semanal es del rodeo, se puede leer como tendencia.</div>`;
  }

  const comp = sem.filter(s => !s.parcial);
  const t = d.tendencia || {};
  const ult = comp.length ? comp[comp.length - 1] : null;
  // Cada punto mensual dice de dónde salió su grasa y su proteína (o que no las tiene).
  const mesesSol = meses.filter(m => m.conversion_solidos != null);
  const solUlt = mesesSol.length ? mesesSol[mesesSol.length - 1] : null;
  const origenMes = m => m.fuente === 'control' ? `control del ${m.control}`
    : m.fuente ? `${CV_ORIGEN[m.fuente]}, ${m.mes}` : `${m.mes}: sin grasa ni proteína`;
  const controlesN = meses.filter(m => m.fuente === 'control').length;
  const sinComposicion = meses.length - mesesSol.length, compo = d.composicion || {};
  document.getElementById('ch-composicion').innerHTML = !sinComposicion ? ''
    : `<span class="chip ambar">${fmt(sinComposicion)} punto(s) sin grasa ni proteína</span> Sin control lechero, ni dato
      de La Serenísima de ese mes, ni valores cargados a mano (⚙ Configuración › Alimentación): muestran solo la leche
      por kg de materia seca, en la tabla de abajo.` + (compo.sin_usina ? ` ${escHtml(compo.sin_usina)}` : '');
  document.getElementById('ch-kpis').innerHTML = [
    ['Última semana completa', ult ? fmtDec(ult.conversion) : '—',
      ult ? `${ult.semana} · litros por kg de MS` : 'sin semanas completas'],
    ['Promedio últimas 4', t.ultimas4 == null ? '—' : fmtDec(t.ultimas4),
      t.previas4 == null ? 'faltan semanas para comparar'
        : `contra ${fmtDec(t.previas4)} en las 4 anteriores` +
          (dg.confiable ? '' : ' — ver la advertencia de arriba')],
    ['Sólidos por kg de MS', solUlt ? fmtDec(solUlt.conversion_solidos, 4) : '—',
      solUlt ? origenMes(solUlt) : 'sin grasa ni proteína en el rango'],
    ['Energía (LCE) por kg de MS', solUlt && solUlt.conversion_lce != null ? fmtDec(solUlt.conversion_lce, 2) : '—',
      solUlt ? `${origenMes(solUlt)} · ` +
        (solUlt.lactosa == null ? 'sin lactosa medida' : `lactosa ${fmtDec(solUlt.lactosa, 2)} %`)
        : 'sin grasa ni proteína en el rango'],
    ['Semanas completas', String(comp.length),
      `de ${sem.length} con datos · ${controlesN} controles lecheros`],
  ].map(([l, v, sub]) => `<div class="tile"><div class="label">${l}</div>` +
    `<div class="value">${v}</div><div class="label">${sub}</div></div>`).join('');

  // --- Semanal: las tres series juntas, que es como se lee -----------------
  // La conversión sola no dice nada: hay que poder ver si la movió la leche o
  // la materia seca. Por eso van en el mismo gráfico, con la conversión en su
  // propio eje.
  const et = sem.map(s => s.semana);
  const gris = sem.map(s => s.parcial);
  chartChSem = graficoCH('chart-ch-sem', chartChSem, et, [
    { label: 'Litros por vaca', data: sem.map(s => s.litros_vaca),
      borderColor: '#38bdf8', backgroundColor: '#38bdf8', tension: .25, yAxisID: 'y' },
    { label: 'kg de MS por vaca', data: sem.map(s => s.ms_vaca),
      borderColor: '#f59e0b', backgroundColor: '#f59e0b', tension: .25, yAxisID: 'y' },
    { label: 'Conversión (L / kg MS)', data: sem.map(s => s.conversion),
      borderColor: '#22c55e', backgroundColor: '#22c55e', tension: .25, yAxisID: 'y1',
      borderWidth: 3,
      // Las semanas parciales se marcan en el punto, no se esconden: sacarlas
      // dejaría un hueco sin explicación.
      pointRadius: sem.map((s, i) => gris[i] ? 6 : 3),
      pointStyle: sem.map((s, i) => gris[i] ? 'triangle' : 'circle') },
  ], {
    responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
    scales: {
      y: { title: { display: true, text: 'por vaca y día' } },
      y1: { position: 'right', grid: { drawOnChartArea: false },
            title: { display: true, text: 'litros / kg MS' } },
    },
    plugins: { tooltip: { callbacks: { afterBody: (it) => {
      const s = sem[it[0].dataIndex];
      return `${s.desde} a ${s.hasta} · ${s.vacas_prom} vacas · ${s.dias} día(s) con datos\n` +
             `cobertura ${fmtDec(s.cobertura, 1)}%` + (s.parcial ? ' · SEMANA PARCIAL' : '');
    } } } },
  });

  // --- Cobertura -----------------------------------------------------------
  chartChCob = dibujar('chart-ch-cob', chartChCob, {
    type: 'bar',
    data: { labels: et, datasets: [{
      label: '% del rodeo en ordeñe incluido', data: sem.map(s => s.cobertura),
      backgroundColor: sem.map(s => s.parcial ? '#f87171' : '#4ade80'),
      borderWidth: 0, borderRadius: 3, maxBarThickness: 26,
    }] },
    options: { responsive: true, maintainAspectRatio: false,
      scales: { y: { suggestedMax: 100, title: { display: true, text: '%' } } },
      plugins: { legend: { display: false } } },
  });

  // --- Mensual -------------------------------------------------------------
  chartChMes = graficoCH('chart-ch-mes', chartChMes, meses.map(m => m.mes), [
    { label: 'kg sólidos / kg MS', data: meses.map(m => m.conversion_solidos),
      borderColor: '#a78bfa', backgroundColor: '#a78bfa', tension: .25, yAxisID: 'y' },
    { label: 'Grasa %', data: meses.map(m => m.grasa),
      borderColor: '#fbbf24', backgroundColor: '#fbbf24', tension: .25, yAxisID: 'y1' },
    { label: 'Proteína %', data: meses.map(m => m.proteina),
      borderColor: '#60a5fa', backgroundColor: '#60a5fa', tension: .25, yAxisID: 'y1' },
  ], {
    responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
    scales: {
      y: { title: { display: true, text: 'kg sólidos / kg MS' } },
      y1: { position: 'right', grid: { drawOnChartArea: false },
            title: { display: true, text: '% de grasa y proteína' } },
    },
    plugins: { tooltip: { callbacks: { afterBody: (it) => {
      const m = meses[it[0].dataIndex];
      return origenMes(m) + (m.vacas_control ? ` · ${fmt(m.vacas_control)} vacas` : '') +
             (m.kg_solidos == null ? '' : `\n${fmt(m.kg_solidos)} kg de sólidos sobre ${fmt(m.kg_ms)} kg de MS`);
    } } } },
  });

  // Corregida por energía: otra unidad, otro gráfico. La lactosa va en el eje de la derecha y la línea se
  // corta en los controles que no la trajeron (spanGaps apagado): ahí la ecuación usó la lactosa supuesta.
  chartChMesLce = graficoCH('chart-ch-mes-lce', chartChMesLce, meses.map(m => m.mes), [
    { label: 'kg LCE / kg MS', data: meses.map(m => m.conversion_lce),
      borderColor: '#38bdf8', backgroundColor: '#38bdf8', tension: .25, yAxisID: 'y' },
    { label: 'Lactosa %', data: meses.map(m => m.lactosa),
      borderColor: '#f472b6', backgroundColor: '#f472b6', tension: .25, yAxisID: 'y1', spanGaps: false },
  ], {
    responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
    scales: {
      y: { title: { display: true, text: 'kg LCE / kg MS' } },
      y1: { position: 'right', grid: { drawOnChartArea: false },
            title: { display: true, text: '% lactosa' } },
    },
    plugins: { tooltip: { callbacks: { afterBody: (it) => {
      const m = meses[it[0].dataIndex];
      return origenMes(m) + (m.vacas_control ? ` · ${fmt(m.vacas_control)} vacas` : '') +
             (m.kg_lce == null ? '' : `\n${fmt(m.kg_lce)} kg de leche corregida (${fmtDec(m.energia_mcal_kg, 3)} Mcal/kg) sobre ${fmt(m.kg_ms)} kg de MS` +
               (m.lactosa == null ? '\nsin lactosa medida: ecuación sin lactosa (4,61 %)' : ''));
    } } } },
  });

  tablaInteractiva('ch-tabla-meses', [
    { clave: 'mes', titulo: 'Mes' },
    { clave: 'fuente', titulo: 'Origen', fmt: v => CV_ORIGEN[v] || v },
    { clave: 'control', titulo: 'Fecha del control' },
    { clave: 'vacas_control', titulo: 'Vacas controladas', tipo: 'num' },
    { clave: 'grasa', titulo: 'Grasa %', fmt: v => fmtDec(v, 2) },
    { clave: 'proteina', titulo: 'Proteína %', fmt: v => fmtDec(v, 2) },
    { clave: 'lactosa', titulo: 'Lactosa %', fmt: v => fmtDec(v, 2) },
    { clave: 'kg_solidos', titulo: 'kg de sólidos', tipo: 'num' },
    { clave: 'kg_lce', titulo: 'kg de LCE', tipo: 'num' },
    { clave: 'kg_ms', titulo: 'kg de MS', tipo: 'num' },
    { clave: 'conversion_solidos', titulo: 'Sólidos / MS', fmt: v => fmtDec(v, 4) },
    { clave: 'conversion_lce', titulo: 'LCE / MS', fmt: v => fmtDec(v, 3) },
    { clave: 'conversion_leche', titulo: 'Litros / MS', fmt: v => fmtDec(v) },
    { clave: 'cobertura', titulo: 'Cobertura %', fmt: v => fmtDec(v, 1) },
  ], meses, { orden: 'mes' });

  // --- Por lote ------------------------------------------------------------
  const COLORES = ['#38bdf8', '#22c55e', '#f59e0b', '#a78bfa', '#f472b6', '#fbbf24', '#2dd4bf'];
  const lotes = Object.keys(d.lotes || {}).sort();
  chartChLotes = graficoCH('chart-ch-lotes', chartChLotes, et,
    lotes.map((l, i) => {
      const porSem = Object.fromEntries((d.lotes[l] || []).map(x => [x.semana, x.conversion]));
      return { label: l, data: et.map(s => porSem[s] ?? null),
               borderColor: COLORES[i % COLORES.length],
               backgroundColor: COLORES[i % COLORES.length], tension: .25, spanGaps: false };
    }), {
      responsive: true, maintainAspectRatio: false,
      scales: { y: { title: { display: true, text: 'litros / kg MS' } } },
    });

  // --- Por lactancia: composición del rodeo y su efecto en el promedio ----
  pintarLactanciaHistorica(d.por_lactancia || { semanas: [], descomposiciones: [] });

  // --- Evolución de los litros libres --------------------------------------
  // Solo si hay precios cargados. Sin ellos la sección entera queda oculta en
  // vez de mostrar un gráfico vacío que parece un error del sistema.
  // Las semanas valorizadas A MEDIAS no entran al gráfico. Marcarlas no
  // alcanza —es el mismo argumento que ya usa este módulo con las semanas
  // recortadas: el salto se ve igual—. Y acá el salto es grande y engañoso:
  // medido el 30/07/2026, una semana en la que faltaban los rodeos 2, 3 y 4
  // daba 4.646 $/vaca contra 9.000 en las completas, o sea 34 litros libres
  // contra 24, dibujando una mejora del margen que nunca pasó.
  const todasLibres = sem.filter(s => s.litros_libres != null);
  const conLibres = todasLibres.filter(s => !s.parcial_costo);
  const parciales = todasLibres.filter(s => s.parcial_costo);
  document.getElementById('ch-libres-cont').hidden = !conLibres.length;
  if (conLibres.length) {
    const prHist = d.precios || {};
    const avisos = [];
    if (prHist.aviso_mixer) avisos.push(`<b style="color:var(--critical)">⚠ ${escHtml(prHist.aviso_mixer)}</b>`);
    if (prHist.aviso_estimado) {
      avisos.push(`<span class="chip rojo">Estimado</span> <b style="color:var(--critical)">${escHtml(prHist.aviso_estimado)}</b>`);
    }
    if (parciales.length) {
      avisos.push(`<span class="chip rojo">Fuera del gráfico</span> ` +
        `<b>${parciales.length} semana(s)</b> quedaron afuera porque solo se pudo valorizar una ` +
        `parte del rodeo: ` + parciales.map(s =>
          `${escHtml(s.semana)} <span class="aviso">(${fmtDec(s.cobertura_costo, 0)}% de las vacas)</span>`
        ).join(' · ') + `. Con media ración sin precio el costo sale bajo y el margen parece ` +
        `mejor de lo que fue. Están en la tabla de abajo con su cobertura. Se arregla cargando ` +
        `los precios que faltan (ver el detalle al pie).`);
    }
    document.getElementById('ch-libres-aviso').innerHTML =
      avisos.map(a => `<div class="aviso" style="padding:3px 0">${a}</div>`).join('');
    const ol = baseOpts(true);
    ol.scales.x.stacked = true;
    ol.scales.y.stacked = true;
    ol.scales.y.title = { display: true, text: 'litros / vaca / día' };
    chartChLibres = dibujar('chart-ch-libres', chartChLibres, {
      type: 'bar',
      data: {
        labels: conLibres.map(s => s.semana),
        datasets: [
          { label: 'Litros libres', data: conLibres.map(s => s.litros_libres),
            backgroundColor: '#4f9a94', borderWidth: 0, maxBarThickness: 26 },
          { label: 'Se van en el alimento',
            data: conLibres.map(s => s.litros_vaca != null && s.litros_libres != null
              ? +(s.litros_vaca - s.litros_libres).toFixed(1) : null),
            backgroundColor: '#b3382c', borderWidth: 0, maxBarThickness: 26 },
          { label: '% que queda libre', type: 'line', yAxisID: 'y1',
            data: conLibres.map(s => s.pct_litros_libres),
            borderColor: '#d9a066', borderWidth: 2, pointRadius: 2, tension: .3, fill: false },
        ],
      },
      options: { ...ol, scales: { ...ol.scales,
        y1: { position: 'right', beginAtZero: true, suggestedMax: 100,
              grid: { drawOnChartArea: false },
              title: { display: true, text: '% libre' } } } },
    });
  }

  tablaInteractiva('ch-tabla-semanas', [
    { clave: 'semana', titulo: 'Semana' },
    { clave: 'desde', titulo: 'Desde' },
    { clave: 'hasta', titulo: 'Hasta' },
    { clave: 'vacas_prom', titulo: 'Vacas', tipo: 'num' },
    { clave: 'litros_vaca', titulo: 'Litros/vaca', fmt: v => fmtDec(v, 1) },
    { clave: 'ms_vaca', titulo: 'kg MS/vaca', fmt: v => fmtDec(v, 1) },
    { clave: 'conversion', titulo: 'Conversión', fmt: v => fmtDec(v) },
    { clave: 'costo_vaca_dia', titulo: '$ alimento/vaca/día', tipo: 'num', fmt: pesos },
    { clave: 'litros_libres', titulo: 'Litros libres', tipo: 'num',
      // Con la cobertura pegada al número: una semana valorizada al 50% da un
      // margen que parece bueno y no se puede comparar con las completas.
      fmt: (v, f) => v == null ? '—'
        : (f.parcial_costo ? fmtDec(v, 1) : `<b>${fmtDec(v, 1)}</b>`)
          + (f.pct_litros_libres != null
              ? ` <span class="aviso">(${fmtDec(f.pct_litros_libres, 1)}%)</span>` : '')
          + (f.parcial_costo
              ? ` <span class="chip rojo">solo ${fmtDec(f.cobertura_costo, 0)}% del rodeo</span>` : '') },
    { clave: 'cobertura_costo', titulo: 'Cobertura costo %', fmt: v => fmtDec(v, 1) },
    { clave: 'cobertura', titulo: 'Cobertura %', fmt: v => fmtDec(v, 1) },
    { clave: 'dias', titulo: 'Días con datos', tipo: 'num' },
    { clave: 'parcial', titulo: 'Parcial', tipo: 'bool' },
  ], sem, { orden: 'semana' });

  // --- Lo que quedó afuera, con el motivo ----------------------------------
  // Son problemas de carga del tambo, no del código. Si no se muestran, la
  // pantalla parece decir que cubre todo el rodeo cuando no lo hace.
  const partes = [];
  if ((d.descartes || []).length) {
    partes.push('<h3 class="g-titulo">Lotes que quedaron fuera de alguna semana</h3>' +
      '<span class="aviso">Se excluyen para que no distorsionen el número: un lote al que le ' +
      'faltan descargas baja la materia seca y la conversión sale inflada. Esto se arregla en el ' +
      'sistema de alimentación.</span><ul style="margin-top:8px">' +
      d.descartes.map(x => `<li><b>${x.lote}</b> — ${x.semanas} semana(s): ${x.motivo}</li>`).join('') +
      '</ul>');
  }
  if ((d.fuera_ordene || []).length) {
    partes.push('<h3 class="g-titulo" style="margin-top:16px">Grupos que no ordeñan</h3>' +
      '<span class="aviso">Comen pero no producen leche, así que no pueden entrar en una ' +
      'conversión. Aparecían con leche porque tienen alguna vaca recién parida sin mover todavía, ' +
      'y su ración —la de todo el lote, secas incluidas— se repartía entre ese puñado: daba 236 kg ' +
      'de materia seca por vaca.</span><div style="margin-top:6px">' +
      d.fuera_ordene.map(x => `<span class="chip">${x}</span>`).join(' ') + '</div>');
  }
  if ((d.sin_mapear || []).length) {
    partes.push('<h3 class="g-titulo" style="margin-top:16px">Grupos sin lote asignado</h3>' +
      '<span class="aviso">Producen leche pero no se sabe qué lote los alimenta, así que no entran ' +
      'en el cálculo. Se asignan en la pestaña «Conciliación de grupos».</span>' +
      '<div style="margin-top:6px">' +
      d.sin_mapear.map(x => `<span class="chip">${x}</span>`).join(' ') + '</div>');
  }
  document.getElementById('ch-excluidos').innerHTML = partes.join('');
}

const COLORES_LACT = { 'L1': '#f472b6', 'L2': '#38bdf8', 'L3+': '#22c55e' };
const NOMBRE_LACT = { 'L1': 'L1 · primera cría', 'L2': 'L2 · segunda lactancia', 'L3+': 'L3+ · tercera o más' };

function pintarLactanciaHistorica(pl) {
  const sem = pl.semanas || [];
  const buckets = ['L1', 'L2', 'L3+'];
  const et = sem.map(s => s.semana);

  // --- Vacas por lactancia, apiladas, con el % de L1 como línea ------------
  chartChLactVacas = dibujar('chart-ch-lact-vacas', chartChLactVacas, {
    type: 'bar',
    data: {
      labels: et,
      datasets: [
        ...buckets.map(b => ({
          type: 'bar', label: NOMBRE_LACT[b], stack: 'vacas',
          data: sem.map(s => s.buckets[b].vacas),
          backgroundColor: COLORES_LACT[b], borderWidth: 0, maxBarThickness: 26,
        })),
        { type: 'line', label: '% de primera cría (L1)', data: sem.map(s => s.pct_l1),
          borderColor: '#f59e0b', backgroundColor: '#f59e0b', borderWidth: 3,
          yAxisID: 'y1', tension: .25, pointRadius: 2 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
      scales: {
        x: { stacked: true },
        y: { stacked: true, title: { display: true, text: 'vacas-día' } },
        y1: { position: 'right', grid: { drawOnChartArea: false }, suggestedMax: 100,
              title: { display: true, text: '% de L1' } },
      },
    },
  });

  // --- Litros por vaca, una línea por lactancia -----------------------------
  chartChLactLitros = graficoCH('chart-ch-lact-litros', chartChLactLitros, et,
    buckets.map(b => ({
      label: NOMBRE_LACT[b], data: sem.map(s => s.buckets[b].litros_vaca),
      borderColor: COLORES_LACT[b], backgroundColor: COLORES_LACT[b], tension: .25, spanGaps: true,
    })), {
      responsive: true, maintainAspectRatio: false,
      scales: { y: { title: { display: true, text: 'litros / vaca / día' } } },
    });

  // --- Diagnóstico: mezcla vs. productividad real ---------------------------
  const cont = document.getElementById('ch-lact-diagnostico');
  const descs = pl.descomposiciones || [];
  if (!descs.length) {
    cont.innerHTML = '<div class="aviso">Todavía no hay suficientes semanas completas para '
      + 'descomponer el cambio en mezcla y productividad (hacen falta al menos 8).</div>';
    return;
  }
  const TITULOS = { 'todo el rango medido': 'En todo el rango medido',
                    'desde el pico': 'Desde el mejor momento del rodeo hasta ahora' };
  cont.innerHTML = descs.map(ds => {
    const rango = `${ds.semanas_a[0]} a ${ds.semanas_a[ds.semanas_a.length-1]} → ` +
                  `${ds.semanas_b[0]} a ${ds.semanas_b[ds.semanas_b.length-1]}`;
    const mezclaDomina = Math.abs(ds.efecto_mezcla) >= Math.abs(ds.efecto_productividad);
    let veredicto;
    if (ds.delta_total <= 0 && ds.efecto_mezcla < 0 && mezclaDomina) {
      veredicto = `<b>La caída está explicada, sobre todo, por la incorporación de vacas de ` +
        `primera cría.</b> Dentro de cada lactancia la producción se mantuvo estable o mejoró ` +
        `(efecto productividad ${fmtDec(ds.efecto_productividad, 2)}); lo que bajó el promedio ` +
        `del tambo fue que hoy hay más L1 y menos L2/L3+ en el rodeo.`;
    } else if (ds.delta_total > 0 && ds.efecto_mezcla < 0) {
      veredicto = `A pesar de que la mezcla le restó ${fmtDec(Math.abs(ds.efecto_mezcla), 2)} ` +
        `L/vaca (más vacas de primera cría), el promedio del tambo subió porque cada lactancia, ` +
        `por separado, produjo más.`;
    } else if (ds.efecto_mezcla >= 0) {
      veredicto = `El cambio de mezcla no le restó al promedio — no explica ninguna caída en ` +
        `este tramo.`;
    } else {
      veredicto = `La mezcla aportó ${fmtDec(ds.efecto_mezcla, 2)} L/vaca, pero el cambio ` +
        `principal es la productividad dentro de cada lactancia.`;
    }
    const filas = buckets.map(b => {
      const x = ds.detalle[b];
      return `<tr><td>${NOMBRE_LACT[b]}</td>
        <td>${fmtDec(x.share_a, 1)}% → ${fmtDec(x.share_b, 1)}%</td>
        <td>${fmtDec(x.litros_vaca_a, 1)} → ${fmtDec(x.litros_vaca_b, 1)} L/vaca</td></tr>`;
    }).join('');
    return `<div class="alerta-caja" style="margin-top:10px">
      <b>${TITULOS[ds.etiqueta] || ds.etiqueta}</b> (${rango})
      <div style="margin-top:6px">Litros por vaca del tambo: ${fmtDec(ds.litros_vaca_a, 1)} →
        ${fmtDec(ds.litros_vaca_b, 1)} (${ds.delta_total >= 0 ? '+' : ''}${fmtDec(ds.delta_total, 2)}).
        Efecto mezcla ${ds.efecto_mezcla >= 0 ? '+' : ''}${fmtDec(ds.efecto_mezcla, 2)} ·
        efecto productividad ${ds.efecto_productividad >= 0 ? '+' : ''}${fmtDec(ds.efecto_productividad, 2)}.</div>
      <div style="margin-top:6px">${veredicto}</div>
      <table style="margin-top:8px;width:100%;font-size:12.5px;border-collapse:collapse">
        <thead><tr><th style="text-align:left">Lactancia</th><th style="text-align:left">Participación</th>
          <th style="text-align:left">Litros/vaca</th></tr></thead>
        <tbody>${filas}</tbody>
      </table>
    </div>`;
  }).join('');
}

document.getElementById('ch-aplicar').addEventListener('click', () => {
  chDatos = null;
  cargarConversionHistorica();
});
conectarSelectorTipo('ch-tipo', t => { chTipo = t; pintarConversionHistorica(); });

