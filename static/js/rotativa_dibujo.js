/* El dibujo de la rotativa y la tarjeta de cada puesto. Lo comparten la web (templates/index.html) y la tablet de la
   rotativa (templates/rotativa_tablet.html), para que digan lo mismo de la misma manera: cambiando acá, cambia en los dos.
   Usa lo que pone cada página: `fmt`, `escHtml` y `ordenoData` (la última respuesta de /api/ordeno). */

// Orientación del dibujo de la rotativa (para que coincida con la real):
// ROT_INICIO_DEG = ángulo donde se dibuja el puesto 1 (0°=derecha, 90°=abajo,
// 180°=izquierda, -90°/270°=arriba). ROT_SENTIDO = +1 horario, -1 antihorario.
const ROT_INICIO_DEG = 63;   // el puesto 1 queda donde antes estaba el 35
const ROT_SENTIDO = 1;       // sentido horario

function filaConAlerta(fila, idx) {
  return fila[idx.permiso] === 'NO ordeñar' || fila[idx.tratamiento] === 'Sí' || fila[idx.apartar] === 'Apartar';
}

// Producción baja: real vs esperada. Devuelve {baja, pct, kg, txt} o null.
function bajaProduccion(f, idx) {
  const real = f[idx.real_kg], esp = f[idx.esperada_kg];
  if (real == null || !esp || esp <= 0) {
    return f[idx.a_baja] ? { baja: true, txt: 'Baja producción' } : null;
  }
  const pct = Math.round(100 * real / esp), dif = real - esp;
  // Con el ordeño EN CURSO (vivo o simulación) la vaca todavía no terminó:
  // comparar contra la producción esperada final marcaría "baja" a casi todas.
  // Ahí solo vale la alarma oficial (a_baja); el % queda como dato informativo.
  // La sala convencional dice por cada fila si ese ordeño terminó (`terminado` 1 o 0) y eso manda; en la rotativa
  // `terminado` no está (o trae la hora) y vale el modo de la pantalla.
  const marca = f[idx.terminado];
  const enCurso = typeof marca === 'number' ? marca === 0
    : !!(ordenoData && (ordenoData.simulacion || (ordenoData.modo === 'vivo' && ordenoData.ordenando)));
  const baja = f[idx.a_baja] === 1 || (!enCurso && pct < 80);
  return { baja, pct, kg: dif, txt: `${fmt(real)}kg (${dif >= 0 ? '+' : ''}${fmt(dif)}kg) ${pct}%` };
}

// Alarmas activas de la vaca actual (para el color, el ícono y el panel).
function alarmasDe(f, idx) {
  if (!f) return [];
  const a = [];
  if (f[idx.a_cond]) a.push('Alarma de conductividad');
  else if (f[idx.conductividad] > 115) a.push('Conductividad alta');
  const bp = bajaProduccion(f, idx);
  if (bp && bp.baja) a.push('Baja producción' + (bp.txt && bp.pct != null ? ' ' + bp.txt : ''));
  if (f[idx.a_sangre]) a.push('Sangre en leche');
  if (f[idx.a_retirada]) a.push('Retirada prematura');
  if (f[idx.permiso] === 'NO ordeñar') a.push('Sin permiso de ordeño');
  return a;
}

// Colores de la rueda: azul DeLaval para lo que anda bien y los de DelPro para lo que hay que mirar. En la web la sala va
// siempre oscura (data-sala="oscura" en <html>); las tablets siguen el tema de la aplicación (data-theme), no el del
// sistema operativo. Cada plaza es [fondo, texto].
// La leyenda de arriba de la rotativa sale de estos mismos colores (pintarLeyendaRotativa): cambiando uno acá,
// cambia en los dos lados.
const PALETAS_RUEDA = {
  claro: {
    plaza: { ok: ['#0072ce', '#fff'], listo: ['#4fc3e8', '#17181a'], alarma: ['#c62828', '#fff'],
      retirada: ['#ef6c00', '#17181a'], atencion: ['#f6bf26', '#17181a'], vacia: ['#cddeea', '#4b6475'] },
    barra: '#0072ce', via: '#d6ecfa', baja: '#c62828', viaBaja: '#f7d4d3', raya: '#17181a', foco: '#003c5c', titulo: '#005596'
  },
  oscuro: {
    plaza: { ok: ['#0072ce', '#fff'], listo: ['#4fc3e8', '#17181a'], alarma: ['#d93a3f', '#fff'],
      retirada: ['#ef6c00', '#17181a'], atencion: ['#ffcb2e', '#17181a'], vacia: ['#0b3a55', '#a5c6da'] },
    barra: '#2e96e0', via: '#0b3a55', baja: '#ff7a78', viaBaja: '#3f1219', raya: '#fff', foco: '#a9dcf2', titulo: '#4fc3e8'
  }
};
function paletaRueda() {
  const raiz = document.documentElement;
  return raiz.getAttribute('data-theme') === 'light' && raiz.getAttribute('data-sala') !== 'oscura'
    ? PALETAS_RUEDA.claro : PALETAS_RUEDA.oscuro;
}
const LEYENDA_PLAZA = [['ok', 'ordeñando'], ['listo', 'terminó'], ['alarma', 'alarma o sin permiso'], ['retirada', 'retirada prematura'],
  ['atencion', 'tratamiento o apartar'], ['vacia', 'vacío']];
// Color de la plaza estilo DeLaval (prioridad: alarma > equipo > atención > OK > vacía).
// Usa la MISMA lógica que el panel (alarmasDe) para que sean consistentes.
function colorPlaza(f, idx) {
  const plaza = paletaRueda().plaza;
  const de = clave => ({ fill: plaza[clave][0], txt: plaza[clave][1] });
  if (!f) return de('vacia');
  const al = alarmasDe(f, idx);
  const soloRetirada = al.length === 1 && al[0] === 'Retirada prematura';
  if (al.length && !soloRetirada) return de('alarma');
  if (f[idx.a_retirada]) return de('retirada');                                    // equipo
  if (f[idx.tratamiento] === 'Sí' || f[idx.apartar] === 'Apartar') return de('atencion');
  return de(f[idx.real_kg] != null ? 'listo' : 'ok');                              // con los kg guardados, terminó
}
function pintarLeyendaRotativa() {
  const plaza = paletaRueda().plaza;
  // El puesto vacío es casi del color del fondo: lleva un borde para que el punto se vea.
  document.getElementById('rot-leyenda').innerHTML = LEYENDA_PLAZA.map(([clave, texto]) =>
    `<span class="leyenda-punto" style="background:${plaza[clave][0]}` +
    `${clave === 'vacia' ? ';box-shadow:0 0 0 1px var(--muted)' : ''}"></span>${texto}`).join(' · ') +
    ' · 🔧 unidad a mirar · el puesto se llena hasta lo esperado';
}

// Aviso de tratamiento como lo muestra D+ Advisor: Tratar / Revisar / Liberar.
// Tratar = tratamiento vigente · Revisar = en retiro de leche · Liberar = retiro vencido hace <24 h.
const AVISO_COLOR = { Tratar: '#e53935', Revisar: '#f6bf26', Liberar: '#29b6f6' };
function avisoDe(f, idx) {
  if (!f || idx.aviso_accion === undefined || !f[idx.aviso_accion]) return null;
  const accion = f[idx.aviso_accion];
  const diag = f[idx.aviso_diag] || '', trat = f[idx.aviso_trat] || '';
  return { accion, clase: accion.toLowerCase(), diag, trat,
           fin: f[idx.aviso_fin_retiro] || null };
}

// --- El dibujo de la rueda ---------------------------------------------------
// Cada puesto es una cuña con el RP a lo largo del radio. DelPro guarda los kg recién cuando la vaca termina: hasta ahí la
// cuña va entera; después se llena desde adentro según los kg contra lo esperado (llena = llegó), con los kg afuera. En
// el centro, las últimas vacas que terminaron (ahí la barra llena es el 125 % y la raya, lo esperado).
const RUEDA = { tam: 880, ri: 250, ro: 396, tope: 1.25 };
// Lo escrito sobre una cuña a medio llenar cae sobre dos colores: va blanco con borde oscuro.
const LETRA_CON_BORDE = 'stroke="#00131f" stroke-width="3.5" stroke-linejoin="round" paint-order="stroke"';

function puntoRueda(a, r) {
  return [+(RUEDA.tam / 2 + r * Math.cos(a)).toFixed(2), +(RUEDA.tam / 2 + r * Math.sin(a)).toFixed(2)];
}

function cuniaRueda(a1, a2, r1, r2) {
  const p = (a, r) => puntoRueda(a, r).join(' ');
  return `M ${p(a1, r2)} A ${r2} ${r2} 0 0 1 ${p(a2, r2)} L ${p(a2, r1)} A ${r1} ${r1} 0 0 0 ${p(a1, r1)} Z`;
}

// Texto escrito a lo largo del radio. En la mitad izquierda se da vuelta para que nunca quede cabeza abajo.
// `haciaAfuera` lo hace empezar en ese radio; si no, queda centrado ahí.
function textoRadial(a, r, texto, atributos, haciaAfuera) {
  const [x, y] = puntoRueda(a, r), izquierda = Math.cos(a) < -1e-6;
  const giro = (a * 180 / Math.PI + (izquierda ? 180 : 0)).toFixed(2);
  const ancla = !haciaAfuera ? 'middle' : (izquierda ? 'end' : 'start');
  return `<text x="${x}" y="${y}" transform="rotate(${giro} ${x} ${y})" text-anchor="${ancla}" dominant-baseline="central" ${atributos} style="pointer-events:none">${texto}</text>`;
}

// Qué parte del puesto se llena (0 a 1), o null si va entero: todavía no hay kg, o no hay con qué compararlos.
function llenadoPuesto(f, idx) {
  const kg = f && f[idx.real_kg], esp = f && f[idx.esperada_kg];
  return kg == null || !(esp > 0) ? null : Math.max(0, Math.min(kg / esp, 1));
}

// Los kg de un puesto, por afuera: solo cuando DelPro ya guardó el ordeño de esa vaca.
function kgRueda(p, a, f, idx, pal) {
  const kg = f[idx.real_kg];
  if (kg == null) return '';
  const bp = bajaProduccion(f, idx), baja = !!(bp && bp.baja);
  const dibujo = textoRadial(a, RUEDA.ro + 6, fmt(kg),
    `font-size="14" font-weight="750" fill="${baja ? pal.baja : 'var(--text-primary)'}"`, true);
  return `<g class="medidor" data-puesto="${p}" style="pointer-events:none">${dibujo}</g>`;
}

// Lo que dice el puesto al pasarle el mouse por encima.
function tituloPlaza(p, f, idx) {
  if (!f) return `Puesto ${p} · vacío`;
  const renglones = [`Puesto ${p} · ${f[idx.rp] === 0 ? 'sin ID' : 'RP ' + f[idx.rp]}`];
  const kg = f[idx.real_kg], bp = bajaProduccion(f, idx);
  if (kg != null) {
    const comparado = bp && bp.pct != null ? ` de ${fmt(f[idx.esperada_kg])} esperados (${bp.pct} %)` : '';
    renglones.push(`${fmt(kg)} kg${comparado}`);
  }
  renglones.push(...alarmasDe(f, idx));
  if (f[idx.tratamiento] === 'Sí') renglones.push('En tratamiento');
  if (f[idx.apartar] === 'Apartar') renglones.push('Apartar');
  return renglones.map(escHtml).join('\n');
}

// El centro: las últimas vacas que terminaron, con sus kg en grande. Sin ninguna todavía, el título de siempre.
function centroRueda(desde, hasta, pal) {
  const c = RUEDA.tam / 2;
  const lista = (ordenoData.terminadas || []).slice(0, 5);
  const centrado = (nombre, y, tam, peso, color, texto) =>
    `<text class="${nombre}" x="${c}" y="${y}" text-anchor="middle" font-size="${tam}" font-weight="${peso}" fill="${color}">${texto}</text>`;
  if (!lista.length) {
    return centrado('titulo', c - 8, 18, 650, 'var(--text-primary)', 'Rotativa') +
      centrado('nota', c + 16, 14, 400, 'var(--muted)',
        desde > hasta ? '80 puestos' : `80 puestos · foco ${desde}–${hasta}`);
  }
  let dibujo = centrado('titulo', c - 116, 17, 700, pal.titulo,
      ordenoData.ordenando ? 'Recién terminadas' : 'Últimas en terminar') +
    centrado('nota', c - 98, 12, 400, 'var(--muted)', 'kg ordeñados · la raya es lo esperado');
  const izq = c - 165, der = c + 165, xBarra = izq + 92, anchoBarra = 130;
  lista.forEach((t, i) => {
    const y = c - 86 + i * 44;
    const idx = Object.fromEntries(Object.keys(t).map(k => [k, k]));      // vienen con nombre, no por columna
    const esp = t.esperada_kg, bp = bajaProduccion(t, idx), baja = !!(bp && bp.baja);
    let barra = '';
    if (esp > 0) {
      const ancho = anchoBarra * Math.max(0, Math.min(t.real_kg / esp, RUEDA.tope)) / RUEDA.tope;
      const xRaya = xBarra + anchoBarra / RUEDA.tope;
      barra = `<rect class="via" x="${xBarra}" y="${y + 15}" width="${anchoBarra}" height="14" rx="4" fill="${baja ? pal.viaBaja : pal.via}"/>` +
        `<rect class="valor" x="${xBarra}" y="${y + 15}" width="${ancho.toFixed(1)}" height="14" rx="4" fill="${baja ? pal.baja : pal.barra}"/>` +
        `<line class="raya" x1="${xRaya}" y1="${y + 11}" x2="${xRaya}" y2="${y + 33}" stroke="${pal.raya}" stroke-width="2"/>`;
    }
    const detalle = bp && bp.pct != null ? `${baja ? '⚠ ' : ''}de ${fmt(esp)} · ${bp.pct} %` : (baja ? '⚠ Baja producción' : '');
    dibujo += `<g class="fila"><line x1="${izq}" y1="${y}" x2="${der}" y2="${y}" stroke="var(--grid)"/>` +
      `<text class="rp-fila" x="${izq}" y="${y + 25}" font-size="24" font-weight="750" fill="var(--text-primary)">${t.rp === 0 ? 'sin ID' : t.rp}</text>` +
      `<text class="puesto" x="${izq}" y="${y + 39}" font-size="11.5" fill="var(--muted)">puesto ${t.posicion}</text>` + barra +
      `<text class="kg" x="${der}" y="${y + 23}" text-anchor="end" fill="var(--text-primary)"><tspan font-size="21" font-weight="750">${fmt(t.real_kg)}</tspan><tspan font-size="12" fill="var(--muted)"> kg</tspan></text>` +
      `<text class="detalle" x="${der}" y="${y + 38}" text-anchor="end" font-size="12" font-weight="${baja ? 700 : 400}" fill="${baja ? pal.baja : 'var(--muted)'}">${detalle}</text></g>`;
  });
  return dibujo;
}

// La llave de una unidad que está fallando, por dentro de su puesto (la unidad de la rotativa es el puesto); en rojo, la
// que tiene una falla crítica.
function marcaUnidad(a, unidad) {
  const [x, y] = puntoRueda(a, RUEDA.ri - 20);
  return `<g class="unidad-mirar" data-unidad="${unidad.unidad}"><title>${lineaUnidad(unidad)}</title>` +
    `<circle cx="${x}" cy="${y}" r="8.5" fill="var(${unidad.critica ? '--critical' : '--warning'})"/>` +
    `<text x="${x}" y="${y}" text-anchor="middle" dominant-baseline="central" font-size="10">🔧</text></g>`;
}

// La rueda entera, como SVG. `foco` = [desde, hasta]: los puestos que se detallan al costado (las tablets no tienen).
// `aMirar` = {puesto: unidad}: las unidades que están fallando (puestosAMirar, de unidades_dibujo.js).
function dibujoRueda(porPuesto, idx, foco, aMirar) {
  const N = 80, [desde, hasta] = foco || [1, 0];
  const pal = paletaRueda();
  const step = 2 * Math.PI / N, halfW = step * 0.45;
  const ang = p => (ROT_INICIO_DEG * Math.PI / 180) + ROT_SENTIDO * (p - 1) * step;
  let svg = '';
  for (let p = 1; p <= N; p++) {
    const a = ang(p), a1 = a - halfW, a2 = a + halfW;
    const fila = porPuesto[p], c = colorPlaza(fila, idx), unidad = aMirar && aMirar[p];
    const parte = llenadoPuesto(fila, idx), aMedias = parte != null && parte < 1;
    const letra = aMedias ? `fill="#fff" ${LETRA_CON_BORDE}` : `fill="${c.txt}"`;
    const titulo = tituloPlaza(p, fila, idx) + (unidad ? '\n' + lineaUnidad(unidad) : '');
    // Cuña (sector anular). Solo las que tienen vaca abren el histórico (data-p).
    svg += `<path class="plaza" data-puesto="${p}" ${fila ? `data-p="${p}"` : ''} d="${cuniaRueda(a1, a2, RUEDA.ri, RUEDA.ro)}" fill="${parte == null ? c.fill : pal.plaza.vacia[0]}"><title>${titulo}</title></path>`;
    if (parte > 0) {
      svg += `<path class="llenado" data-puesto="${p}" d="${cuniaRueda(a1, a2, RUEDA.ri, RUEDA.ri + parte * (RUEDA.ro - RUEDA.ri))}" fill="${c.fill}" style="pointer-events:none"/>`;
    }
    // Foco: una banda por dentro de los puestos que se detallan al costado.
    if (p >= desde && p <= hasta) {
      svg += `<path class="foco" data-puesto="${p}" d="${cuniaRueda(a1, a2, RUEDA.ri - 7, RUEDA.ri - 3)}" fill="${pal.foco}"/>`;
    }
    // Número del puesto (chico, en el borde interno).
    const [nx, ny] = puntoRueda(a, RUEDA.ri + 10);
    svg += `<text x="${nx}" y="${ny + 3.5}" text-anchor="middle" font-size="11" font-weight="600" ${letra} style="pointer-events:none">${p}</text>`;
    // La unidad que falla se marca tenga o no una vaca ahora.
    if (unidad) svg += marcaUnidad(a, unidad);
    if (!fila) continue;
    // RP de la vaca, grande y a lo largo del puesto.
    svg += textoRadial(a, 342, fila[idx.rp] === 0 ? '?' : fila[idx.rp],
      `class="rp-plaza" font-size="20" font-weight="750" ${letra}`);
    // Marca Tratar / Revisar / Liberar (D+ Advisor): círculo con inicial, junto al borde interno.
    const av = avisoDe(fila, idx);
    if (av) {
      const [mx, my] = puntoRueda(a, RUEDA.ri + 28);
      svg += `<circle data-p="${p}" cx="${mx}" cy="${my}" r="8.5" fill="${AVISO_COLOR[av.accion] || '#888'}" stroke="#fff" stroke-width="1.5"><title>${av.accion}${av.diag ? ' | ' + escHtml(av.diag) : ''}${av.trat ? ' | ' + escHtml(av.trat) : ''}</title></circle>` +
        `<text x="${mx}" y="${my + 4}" text-anchor="middle" font-size="11" font-weight="800" fill="#111" style="pointer-events:none">${av.accion[0]}</text>`;
    }
    svg += kgRueda(p, a, fila, idx, pal);
  }
  svg += centroRueda(desde, hasta, pal);
  return `<svg viewBox="0 0 ${RUEDA.tam} ${RUEDA.tam}" style="font-variant-numeric: tabular-nums">${svg}</svg>`;
}

function diasHasta(s) {
  if (!s) return null;
  const d = new Date(s + 'T00:00:00'), hoy = new Date(); hoy.setHours(0, 0, 0, 0);
  return Math.round((d - hoy) / 86400000);
}
function diasTxt(s) {
  const n = diasHasta(s);
  if (n == null) return '';
  if (n === 0) return 'hoy'; if (n === 1) return 'mañana';
  return n > 0 ? `en ${n} días` : `vencido hace ${-n} d`;
}

function lineaProduccion(f, idx) {
  const bp = bajaProduccion(f, idx);
  if (!bp || bp.pct == null) return bp && bp.baja ? `<div class="pmeta" style="color:var(--critical);font-weight:600">⚠ Baja producción</div>` : '';
  const cl = bp.baja ? 'style="color:var(--critical);font-weight:600"' : '';
  return `<div class="pmeta" ${cl}>${bp.baja ? '⚠ ' : ''}Producción: ${bp.txt}</div>`;
}

function saludUbre(f, idx) {
  const scc = f[idx.scc], cond = f[idx.conductividad];
  if (scc == null && cond == null) return '';
  const partes = [];
  if (scc != null) {
    const cl = scc > 400 ? 'style="color:var(--critical);font-weight:600"'
      : scc > 200 ? 'style="color:var(--warning);font-weight:600"' : '';
    partes.push(`<span ${cl}>Cél. som. ${fmt(scc)}</span>`);
  }
  if (cond != null) {
    const cl = cond > 115 ? 'style="color:var(--warning);font-weight:600"' : '';
    partes.push(`<span ${cl}>Cond. ${fmt(cond)}</span>`);
  }
  return `<div class="pmeta">🩺 ${partes.join(' · ')}</div>`;
}

function lineaUltTrat(f, idx) {
  // Último tratamiento (histórico). Se oculta si hay uno activo (ya lo muestra el recuadro).
  if (f[idx.tratamiento] === 'Sí') return '';
  const nombre = f[idx.ult_tratamiento];
  if (!nombre || nombre === 'N/A') return '';
  const fecha = f[idx.ult_tratamiento_fecha] ? ` (${escHtml(f[idx.ult_tratamiento_fecha])})` : '';
  return `<div class="pmeta">Últ. tratamiento: <b>${escHtml(nombre)}</b>${fecha}</div>`;
}

function bloqueTratamiento(f, idx) {
  const nombre = f[idx.tratamiento_det], diag = f[idx.diagnostico], drogas = f[idx.droga_dosis];
  const retiro = f[idx.retiro_leche], faena = f[idx.no_faenar], fin = f[idx.fin_tratamiento];
  const hayTrat = nombre || drogas || retiro || diag || f[idx.tratamiento] === 'Sí';
  if (!hayTrat) return '';
  const l1 = [];
  if (diag) l1.push(escHtml(diag));
  if (fin) l1.push(`fin tratamiento <b>${escHtml(fin)}</b> (${diasTxt(fin)})`);
  const l2 = [];
  if (retiro) l2.push(`Retiro leche: <b>${escHtml(retiro)}</b> (${diasTxt(retiro)})`);
  if (faena) l2.push(`No faenar: <b>${escHtml(faena)}</b>`);
  return `<div class="trat-box">
    <div class="trat-titulo">💊 A tratar${nombre ? ': ' + escHtml(nombre) : ''}</div>
    ${drogas ? `<div class="trat-det trat-drogas"><b>${escHtml(drogas)}</b></div>` : ''}
    ${l1.length ? `<div class="trat-det">${l1.join(' · ')}</div>` : ''}
    ${l2.length ? `<div class="trat-det">${l2.join(' · ')}</div>` : ''}
  </div>`;
}

// La tarjeta de un puesto. `conHistorial`: en la web, tocarla abre el histórico de la vaca; en las tablets no. `extra`: lo
// que la pantalla quiera agregar al pie (las tablets, las alarmas: la web las muestra en el panel de al lado). Un puesto
// vacío con algo que avisar no se atenúa.
function tarjetaPuesto(p, f, idx, conHistorial, extra) {
  if (!f) {
    return `<div class="puesto-card vacio${extra ? ' avisa' : ''}"><div class="pnum">${p}</div>` +
      `<div><div class="prp">— vacío —</div>${extra || ''}</div></div>`;
  }
  const chips = [];
  if (f[idx.permiso] === 'NO ordeñar') chips.push('<span class="chip rojo">sin permiso</span>');
  if (f[idx.tratamiento] === 'Sí') chips.push('<span class="chip ambar">tratamiento</span>');
  if (f[idx.apartar] === 'Apartar') chips.push('<span class="chip violeta">apartar</span>');
  // En la espina dos puestos comparten la unidad y los contadores de abajo son los de la unidad, sumados: se dice cuál.
  if (f[idx.unidad_de_chips] != null &&
      [idx.desliz, idx.patadas, idx.bloqueos, idx.recoloc].some(i => f[i] > 0)) {
    chips.push(`<span class="chips-de">unidad ${f[idx.unidad_de_chips]}:</span>`);
  }
  if (f[idx.desliz] > 0) chips.push(`<span class="chip ambar">desliz ×${f[idx.desliz]}</span>`);
  if (f[idx.patadas] > 0) chips.push(`<span class="chip rojo">patadas ×${f[idx.patadas]}</span>`);
  if (f[idx.bloqueos] > 0) chips.push(`<span class="chip ambar">bloqueos ×${f[idx.bloqueos]}</span>`);
  if (f[idx.recoloc] > 0) chips.push(`<span class="chip violeta">recoloc ×${f[idx.recoloc]}</span>`);
  const kg = f[idx.produccion_kg] != null ? fmt(f[idx.produccion_kg]) + ' kg' : '—';
  // El número de la vaca es su nombre, no una cantidad: va sin punto de miles, como en la rueda y en las listas.
  const rp = f[idx.rp] === 0 ? 'sin ID' : (f[idx.rp] ?? '');
  const parto = f[idx.ultimo_parto] ? ` · últ. parto ${escHtml(f[idx.ultimo_parto])}` : '';
  return `<div class="puesto-card${filaConAlerta(f, idx) ? ' alerta' : ''}" data-p="${p}"${conHistorial ? ' title="Clic: histórico de la vaca"' : ''}>
    <div class="pnum">${p}</div>
    <div>
      <div class="prp">RP ${rp} ${chips.join(' ')}</div>
      ${(() => { const av = avisoDe(f, idx); if (!av) return '';
        const det = [av.diag, av.trat].filter(x => x).map(escHtml).join(' | ');
        const fin = av.fin ? ` · retiro hasta ${escHtml(av.fin)} (${diasTxt(av.fin)})` : '';
        return `<div class="aviso-trat ${av.clase}"><b>${av.accion}</b>${det ? ' | ' + det : ''}${fin}</div>`; })()}
      <div class="pmeta">${f[idx.grupo_nombre] ? escHtml(f[idx.grupo_nombre]) : `Grupo ${escHtml(fmt(f[idx.grupo]))}`} · ${fmt(f[idx.dias])} días · ${kg} · ${escHtml(f[idx.reproductivo])}${parto}</div>
      ${lineaProduccion(f, idx)}
      ${saludUbre(f, idx)}
      ${lineaUltTrat(f, idx)}
      ${bloqueTratamiento(f, idx)}${extra || ''}
    </div>
  </div>`;
}
