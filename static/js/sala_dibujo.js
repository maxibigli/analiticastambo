/* La sala convencional (espina de pescado) dibujada, cómo va el ordeño y las listas de lo que hay que atender. La
   comparten la web (templates/index.html) y la tablet de la sala (templates/sala_tablet.html): lo que se cambie acá
   cambia en las dos. Va después de static/js/rotativa_dibujo.js, del que usa las alarmas, los avisos, los colores y la
   tarjeta del puesto. Usa lo que pone cada página: `fmt` y `escHtml`. El estilo está en static/css/sala.css.

   `d` es la respuesta de /api/sala (una fila por puesto) y `panel` la de /api/sala/panel (o null si todavía no llegó). */

function indiceDe(d) {
  return Object.fromEntries(d.columns.map((c, i) => [c, i]));
}

// Los segundos de un ordeño como «9:10».
function minSeg(seg) {
  if (seg == null) return '—';
  const s = Math.max(0, Math.round(seg));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

// Las alarmas de la fila, como en la rotativa. Al ordeño sin identificar no se le calcula «baja»: no se sabe qué vaca es,
// así que no tiene esperado.
function alarmasDeLaSala(f, idx) {
  const alarmas = alarmasDe(f, idx);
  return f && !f[idx.rp] ? alarmas.filter(a => !a.startsWith('Baja producción')) : alarmas;
}

// El estado de un puesto, con la misma prioridad que la rueda: alarma, equipo, atención, sin novedad.
function estadoPuesto(f, idx) {
  if (!f) return 'vacia';
  const alarmas = alarmasDeLaSala(f, idx).filter(a => a !== 'Retirada prematura');
  if (alarmas.length) return 'alarma';
  if (!f[idx.rp]) return 'sinid';
  if (f[idx.a_retirada]) return 'retirada';
  if (f[idx.tratamiento] === 'Sí' || f[idx.apartar] === 'Apartar') return 'atencion';
  return 'ok';
}

// Lerda: terminó (hay hora de retiro de verdad) y tardó más que el umbral de este ordeño.
function esLerda(f, idx, panel) {
  const umbral = panel && panel.lerdas && panel.lerdas.umbral_seg;
  return !!(umbral && f[idx.rp] && f[idx.terminado] === 1 && f[idx.dur_seg] > umbral);
}

function unidadDelPuesto(p, panel) {
  const lista = (panel && panel.unidades && panel.unidades.lista) || [];
  return lista.find(u => (u.marcar || []).includes(p)) || null;
}

function insigniasPuesto(p, f, idx, panel) {
  const marcas = [];
  const marca = (clase, texto, titulo, estilo) => marcas.push(
    `<span class="insignia ${clase}"${estilo ? ` style="${estilo}"` : ''} title="${titulo}">${texto}</span>`);
  if (f) {
    if (f[idx.permiso] === 'NO ordeñar') marca('noordenar', 'NO', 'No ordeñar');
    if (f[idx.descartar]) marca('aparte', 'AP', 'Leche aparte');
    const av = avisoDe(f, idx);
    if (av) {
      marca(`aviso ${av.clase}`, av.accion[0], escHtml([av.accion, av.diag, av.trat].filter(x => x).join(' | ')),
        `background:${AVISO_COLOR[av.accion] || '#888'}`);
    }
    if (esLerda(f, idx, panel)) marca('lerda', '🐢', `Lerda: ${minSeg(f[idx.dur_seg])}`);
  }
  // La unidad que falla se marca en su puesto, tenga o no una vaca ahora.
  const u = unidadDelPuesto(p, panel);
  if (u) marca('unidad', '🔧', escHtml(`Unidad ${u.unidad}: ${(u.motivos || []).join(' · ')}`));
  return marcas.join('');
}

// Un puesto. Con vaca es un botón (abre su ficha). Adentro van solo `span`. La vaca sin identificar titila, tenga el color
// que tenga. Un número de más de 4 cifras achica la letra (`--digitos`, ver sala.css): si no, se sale del puesto.
function puestoSala(p, f, idx, panel) {
  const estado = estadoPuesto(f, idx);
  const [fondo, letra] = estado === 'sinid' ? ['var(--sinid)', '#17181a'] : paletaRueda().plaza[estado];
  const rp = f ? (f[idx.rp] ? String(f[idx.rp]) : '?') : '';
  const cifras = rp.length > 4 ? `; --digitos: ${rp.length}` : '';
  const titila = f && !f[idx.rp] ? ' titila' : '';
  const kg = f && f[idx.produccion_kg] != null ? fmt(f[idx.produccion_kg]) : '';
  const etiqueta = f ? 'button' : 'div';
  return `<${etiqueta}${f ? ' type="button"' : ''} class="puesto-sala ${estado}${titila}" data-puesto="${p}"` +
    `${f ? ` data-p="${p}"` : ''} style="--fondo: ${fondo}; --letra: ${letra}${cifras}" title="${tituloPlaza(p, f, idx)}">` +
    `<span class="ps-marcas">${insigniasPuesto(p, f, idx, panel)}</span><span class="ps-rp">${escHtml(rp)}</span>` +
    `<span class="ps-kg">${kg}</span><span class="ps-num">${p}</span></${etiqueta}>`;
}

// En el «último ordeño» completo llegan todas las vacas, varias por puesto: de cada puesto queda la de la tanda más nueva.
function filasDeLosPuestos(d) {
  const idx = indiceDe(d), porPuesto = {};
  (d.rows || []).forEach(f => {
    const clave = `${f[idx.lado]}-${f[idx.puesto]}`;
    if (!porPuesto[clave] || (f[idx.bloque] || 0) >= (porPuesto[clave][idx.bloque] || 0)) porPuesto[clave] = f;
  });
  return porPuesto;
}

// `d` con una sola vaca por puesto, la que se ve: es la que se dibuja, la de las alarmas y la que abre la ficha.
function salaVisible(d) {
  return d && { ...d, rows: Object.values(filasDeLosPuestos(d)) };
}

// La sala: un lado, la fosa y el otro. El equipo numera los puestos corridos (lado 1 = 1…N, lado 2 = N+1…2N). Con muchos
// puestos por lado, en una pantalla angosta cada lado se parte en dos filas (`--medio`).
function dibujoSala(d, panel) {
  const idx = indiceDe(d), config = d.config || {};
  const lados = config.lados || 2, porLado = config.puestos_por_lado || 16;
  const porPuesto = filasDeLosPuestos(d);
  const partes = [];
  for (let lado = 1; lado <= lados; lado++) {
    let puestos = '', ocupados = 0;
    for (let i = 1; i <= porLado; i++) {
      const p = (lado - 1) * porLado + i, f = porPuesto[`${lado}-${p}`];
      if (f) ocupados++;
      delete porPuesto[`${lado}-${p}`];
      puestos += puestoSala(p, f, idx, panel);
    }
    if (lado === 2) partes.push('<div class="fosa" aria-hidden="true">fosa</div>');
    partes.push(`<div class="lado lado-${lado}"><div class="lado-nombre">Lado ${lado} · ${ocupados} de ${porLado}</div>` +
      `<div class="puestos-lado">${puestos}</div></div>`);
  }
  // Lo que no entra en la forma configurada no se pierde en silencio.
  const afuera = Object.values(porPuesto);
  if (afuera.length) {
    partes.push(`<div class="espina-aviso">${afuera.length === 1 ? '1 vaca en un puesto que no entra'
      : `${afuera.length} vacas en puestos que no entran`} en la forma de la sala configurada: ` +
      afuera.map(f => escHtml(`${f[idx.rp] ? 'RP ' + f[idx.rp] : 'sin ID'} (lado ${f[idx.lado]}, puesto ${f[idx.puesto]})`))
        .join(', ') + '.</div>');
  }
  const medio = porLado <= 20 ? porLado : Math.ceil(porLado / 2);
  return `<div class="espina" style="--n: ${porLado}; --medio: ${medio}">${partes.join('')}</div>`;
}

const LEYENDA_SALA = [['ok', 'sin novedad'], ['alarma', 'alarma o sin permiso'], ['retirada', 'retirada prematura'],
  ['atencion', 'tratamiento'], ['sinid', 'sin identificar'], ['vacia', 'vacío']];
const MARCAS_SALA = [['noordenar', 'NO', 'no ordeñar'], ['aparte', 'AP', 'leche aparte'],
  ['aviso tratar', 'T', 'tratar (R revisar, L liberar)'], ['lerda', '🐢', 'lerda'], ['unidad', '🔧', 'unidad a mirar']];

function leyendaSala() {
  const plaza = paletaRueda().plaza;
  const color = clave => clave === 'sinid' ? 'var(--sinid)' : plaza[clave][0];
  return LEYENDA_SALA.map(([clave, texto]) =>
    `<span class="sc-ley"><i class="${clave}" style="background:${color(clave)}"></i>${texto}</span>`).join('') +
    MARCAS_SALA.map(([clase, sigla, texto]) => `<span class="sc-ley"><span class="insignia ${clase}"` +
      `${clase === 'aviso tratar' ? ` style="background:${AVISO_COLOR.Tratar}"` : ''}>${sigla}</span>${texto}</span>`).join('');
}

// --- Cómo va el ordeño --------------------------------------------------------
const SIN_ORDENOS = 'No hay ordeños en las últimas 48 horas.';
const LEYENDO_ORDENO = 'Leyendo el ordeño…';
const sinTurno = panel => !!panel && !panel.turno;

function cifrasTurno(panel) {
  if (!panel) return sinNada(LEYENDO_ORDENO);
  const t = panel.turno;
  if (!t) return sinNada(SIN_ORDENOS);
  const a = panel.anterior, r = panel.rutina, s = panel.sin_identificar || {};
  const cifra = (etiqueta, valor, nota, clase) => `<div class="sc-cifra${clase ? ' ' + clase : ''}">` +
    `<div class="sc-etq">${etiqueta}</div><div class="sc-num">${valor}</div><div class="sc-nota">${nota || ''}</div></div>`;
  const lleva = t.duracion_min != null
    ? ` · ${panel.ordenando ? 'lleva' : 'duró'} ${Math.floor(t.duracion_min / 60)} h ${t.duracion_min % 60} min` : '';
  const comparado = !a ? ''
    // Terminado el ordeño, lo que vale es el total del anterior.
    : panel.ordenando && a.a_esta_altura != null ? `a esta altura el ${escHtml(a.texto)}: <b>${fmt(a.a_esta_altura)}</b>`
      : `el ${escHtml(a.texto)}: <b>${fmt(a.vacas)}</b>`;
  return `<div class="sc-turno">Ordeño del <b>${escHtml(t.texto)}</b>${lleva}</div><div class="sc-cifras">` +
    cifra('Vacas', fmt(t.vacas), comparado) +
    cifra('Leche', `${fmt(t.kg)}<small> kg</small>`, t.pct_esperado != null ? `${t.pct_esperado} % de lo esperado` : '') +
    cifra('Vacas por hora', t.vacas_por_hora != null ? fmt(t.vacas_por_hora) : '—',
      t.vacas_por_hora == null ? 'desde los 20 minutos de ordeño'
        : a && a.vacas_por_hora != null ? `el ${escHtml(a.texto)}: ${fmt(a.vacas_por_hora)}` : '') +
    cifra('Rutina', r && r.score != null ? fmt(r.score) : '—', r && r.score != null ? 'puntaje de este ordeño' : 'sin puntaje todavía') +
    cifra('Sin identificar', s.cantidad != null ? fmt(s.cantidad) : '—',
      s.cantidad && s.pct != null ? `${fmt(s.pct)} % de los ordeños` : '', s.cantidad ? 'sinid' : '') +
    '</div>';
}

// Cuántas vacas de cada rodeo ya pasaron, contra las que pasaron en el ordeño comparable.
function rodeosTurno(panel) {
  const lista = (panel && panel.rodeos) || [];
  if (!lista.length) return '';
  const a = panel.anterior;
  // A la vista y no en un globo: en la tablet no hay mouse.
  const explica = `<div class="sc-explica sc-rodeos-que">Vacas por rodeo que ya pasaron${
    a ? `, de las que pasaron en el ordeño del ${escHtml(a.texto)}` : ''}</div>`;
  return explica + '<div class="sc-rodeos">' + lista.map(r => {
    const pct = r.anterior > 0 ? Math.min(100, Math.round(100 * r.hechas / r.anterior)) : null;
    return `<div class="sc-rodeo"><span class="sc-rodeo-nombre">${escHtml(r.nombre)}</span>` +
      `<span class="sc-barra">${pct != null ? `<i style="width: ${pct}%"></i>` : ''}</span>` +
      `<span class="sc-rodeo-cuenta">${r.anterior > 0 ? `${fmt(r.hechas)} de ${fmt(r.anterior)}` : fmt(r.hechas)}</span></div>`;
  }).join('') + '</div>';
}

// --- Las listas de lo que hay que atender --------------------------------------
const PESTANIAS_SALA = [['alarmas', 'Alarmas'], ['lerdas', 'Lerdas'], ['sinid', 'Sin ID'],
  ['manejo', 'No ordeñar y tratar'], ['unidades', 'Unidades']];
const URGENCIA_ALARMAS = ['Sin permiso de ordeño', 'Sangre en leche', 'Alarma de conductividad', 'Conductividad alta',
  'Baja producción', 'Retirada prematura'];

// Las vacas de la sala con alguna alarma, las más urgentes primero.
function conAlarma(d) {
  const idx = indiceDe(d);
  const urgencia = a => URGENCIA_ALARMAS.findIndex(o => a.startsWith(o));
  return salaVisible(d).rows.map(f => ({ f, alarmas: alarmasDeLaSala(f, idx) }))
    .filter(x => x.alarmas.length)
    .map(x => ({ ...x, urgencia: Math.min(...x.alarmas.map(urgencia)) }))
    .sort((a, b) => a.urgencia - b.urgencia || a.f[idx.puesto] - b.f[idx.puesto]);
}

// El puesto donde está ahora esa vaca, o null.
function puestoDe(d, rp) {
  if (!d || !rp) return null;
  const idx = indiceDe(d);
  const f = salaVisible(d).rows.find(r => r[idx.rp] === rp);
  return f ? f[idx.posicion] : null;
}

// Un renglón. Tocándolo se abre la ficha: la del puesto (`puesto`) si la vaca sigue ahí, la de su historial (`rp`) si no.
function renglonSala({ puesto, rp, titulo, detalle, clase }) {
  const abre = puesto != null ? ` data-p="${puesto}"` : rp ? ` data-rp="${rp}"` : '';
  const etiqueta = abre ? 'button' : 'div';
  return `<${etiqueta}${abre ? ' type="button"' : ''} class="sc-item${clase ? ' ' + clase : ''}"${abre}>` +
    `<span class="sc-item-tit">${titulo}</span>${detalle ? `<span class="sc-item-det">${detalle}</span>` : ''}</${etiqueta}>`;
}

const sinNada = texto => `<div class="sc-vacio">${texto}</div>`;
const hayMas = (total, mostradas) => total > mostradas ? `<p class="sc-explica">y ${total - mostradas} más</p>` : '';

// Una unidad a mirar: ella adelante, con los puestos que atiende (en color donde se ve la falla) y su puntaje; abajo, lo que
// restó, en renglones como los de la rutina: la barra es lo que midió y la raya, lo esperado. `tope` es el largo de la barra
// de cada medida, el mismo en todas las tarjetas, así se pueden comparar.
function tarjetaUnidad(u, tope) {
  const puestos = (u.puestos || []).map(p =>
    `<span class="sc-uni-puesto${(u.marcar || []).includes(p) ? ' falla' : ''}">${p}</span>`).join('');
  const largo = (v, medida) => `${Math.round(1000 * Math.max(0, v || 0) / tope[medida]) / 10}%`;
  const filas = (u.perdidas || []).map(x => `<div class="sc-uni-fila"><span class="sc-uni-que">${escHtml(x.nombre)}</span>` +
    `<span class="sc-uni-barra"><i style="width: ${largo(x.obs, x.medida)}"></i><em style="left: ${largo(x.esp, x.medida)}">` +
    `</em></span><b>${escHtml(x.obs_texto)}</b><span class="sc-uni-det">se esperaba ${escHtml(x.esp_texto)} · ` +
    `−${fmt(x.puntos)} puntos${x.lugar ? ' · ' + escHtml(x.lugar) : ''}</span></div>`).join('');
  // Sin el detalle (el servidor todavía no se reinició), lo escrito.
  const cuerpo = filas || `<div class="sc-item-det">${(u.motivos || []).map(escHtml).join('<br>')}</div>`;
  return `<div class="sc-uni"><div class="sc-uni-cab">` +
    `<div class="sc-uni-quien"><span class="sc-etq">Unidad</span><span class="sc-uni-num">${u.unidad}</span></div>` +
    `<div class="sc-uni-donde"><span>${(u.puestos || []).length > 1 ? 'puestos' : 'puesto'}</span>${puestos}</div>` +
    `<div class="sc-uni-puntaje"><b>${fmt(u.puntaje)}</b><span>puntos</span></div></div>${cuerpo}</div>`;
}

const LISTAS_SALA = {
  alarmas(d) {
    if (!d) return sinNada('Leyendo la sala…');
    const idx = indiceDe(d), lista = conAlarma(d);
    if (!lista.length) return sinNada('Ninguna vaca de la sala con alarma. ✔');
    return lista.map(({ f, alarmas }) => renglonSala({
      puesto: f[idx.posicion], clase: 'alarma',
      titulo: `Puesto ${f[idx.puesto]} · ${f[idx.rp] ? 'RP ' + f[idx.rp] : 'sin ID'}`,
      detalle: alarmas.map(escHtml).join(' · '),
    })).join('');
  },

  lerdas(d, panel) {
    const l = panel && panel.lerdas;
    if (!l) return sinNada('Leyendo el ordeño…');
    if (l.motivo) return sinNada(escHtml(l.motivo));
    const explica = `<p class="sc-explica">Lo típico de este ordeño es ${minSeg(l.mediana_seg)}; van las que tardaron ` +
      `más de ${minSeg(l.umbral_seg)}.</p>`;
    if (!l.lista.length) return explica + sinNada('Ninguna vaca tardó más que eso. ✔');
    return explica + l.lista.map(v => renglonSala({
      puesto: puestoDe(d, v.rp), rp: v.rp,
      titulo: `RP ${v.rp} · ${minSeg(v.seg)}`,
      detalle: [`${fmt(v.veces)} veces lo típico`, `lado ${v.lado}, puesto ${v.puesto} a las ${escHtml(v.hora)}`,
        v.kg != null ? `${fmt(v.kg)} kg` : null, v.rodeo ? escHtml(v.rodeo) : null].filter(x => x).join(' · '),
    })).join('') + hayMas(l.cantidad, l.lista.length);
  },

  sinid(d, panel) {
    const s = panel && panel.sin_identificar;
    if (!s) return sinNada('Leyendo el ordeño…');
    if (!s.cantidad) return sinNada('Todas las vacas de este ordeño quedaron identificadas. ✔');
    const porLado = Object.entries(s.lados || {}).map(([lado, n]) => `lado ${escHtml(lado)}: ${n}`).join(' · ');
    return `<p class="sc-explica">${s.cantidad} sin identificar (${fmt(s.pct)} % de los ordeños)` +
      `${porLado ? ' · ' + porLado : ''}</p>` +
      s.lista.map(v => renglonSala({
        clase: 'sinid', titulo: `${escHtml(v.hora)} · Lado ${v.lado}, puesto ${v.puesto}`,
        detalle: v.kg != null ? `${fmt(v.kg)} kg` : '—',
      })).join('') + hayMas(s.cantidad, s.lista.length);
  },

  manejo(d, panel) {
    const r = panel && panel.restricciones;
    if (!r) {
      return sinNada(panel && !panel.restricciones_calculando ? 'No se pudieron leer las marcas de DelPro.'
        : 'Leyendo las marcas de DelPro…');
    }
    const grupos = [['no_ordenar', 'No ordeñar'], ['descartar', 'Leche aparte'], ['tratar', 'Tratar'], ['liberar', 'Liberar']];
    const html = grupos.map(([clave, nombre]) => {
      const lista = r[clave] || [];
      if (!lista.length) return '';
      return `<h4 class="sc-grupo ${clave}">${nombre} <b>${lista.length}</b></h4>` + lista.map(v => renglonSala({
        puesto: puestoDe(d, v.rp), rp: v.rp, clase: clave + (v.paso ? ' paso' : ''),
        titulo: `RP ${v.rp}${v.rodeo ? ' · ' + escHtml(v.rodeo) : ''}`,
        detalle: [v.motivo ? escHtml(v.motivo) : null, v.hasta ? `hasta el ${escHtml(v.hasta)}` : null,
          v.paso ? `<b>Pasó ${escHtml(v.paso.hora)} · puesto ${v.paso.puesto}</b>` : 'Todavía no pasó']
          .filter(x => x).join(' · '),
      })).join('');
    }).join('');
    return html || sinNada('No hay vacas marcadas para no ordeñar, dejar la leche aparte ni tratar.');
  },

  unidades(d, panel) {
    const u = panel && panel.unidades;
    if (!u) {
      return sinNada(!panel || panel.unidades_calculando ? 'Calculando el puntaje de las unidades…'
        : 'No hay datos de las unidades.');
    }
    const config = panel.problema_config ? `<p class="sc-explica">${escHtml(panel.problema_config)}</p>` : '';
    if (u.problema) return config + sinNada(escHtml(u.problema));
    const explica = `<p class="sc-explica">Con los ordeños del ${escHtml(u.texto)}. Las peores primero. La raya marca lo ` +
      `esperado; en color, el puesto donde se ve la falla.</p>`;
    if (!u.lista.length) return config + explica + sinNada('Ninguna unidad para mirar. ✔');
    const tope = {};
    u.lista.forEach(x => (x.perdidas || []).forEach(p => {
      tope[p.medida] = Math.max(tope[p.medida] || 0, 1.08 * Math.max(p.obs || 0, p.esp || 0)) || 1;
    }));
    return config + explica + u.lista.map(x => tarjetaUnidad(x, tope)).join('') +
      (u.otras ? `<p class="sc-explica">y ${u.otras} más</p>` : '');
  },
};

// Las alarmas son de lo que está en la sala; las demás listas salen del turno.
function listaSala(pestania, d, panel) {
  return pestania !== 'alarmas' && sinTurno(panel) ? sinNada(SIN_ORDENOS) : LISTAS_SALA[pestania](d, panel);
}

// Cuántas hay en cada pestaña; null = todavía no se sabe (no es cero).
function contarPestanias(d, panel) {
  const r = panel && panel.restricciones, u = panel && panel.unidades;
  return {
    alarmas: d ? conAlarma(d).length : null,
    lerdas: panel && panel.lerdas && panel.lerdas.cantidad != null ? panel.lerdas.cantidad : null,
    sinid: panel && panel.sin_identificar ? panel.sin_identificar.cantidad : null,
    manejo: r ? new Set(['no_ordenar', 'descartar', 'tratar'].flatMap(k => (r[k] || []).map(v => v.rp))).size : null,
    unidades: u && !u.problema ? u.lista.length + (u.otras || 0) : null,
  };
}

function pestaniasSala(activa, cuenta) {
  return '<div class="sc-tabs">' + PESTANIAS_SALA.map(([clave, nombre]) =>
    `<button type="button" class="sc-tab${clave === activa ? ' activa' : ''}" data-tab="${clave}">${nombre}` +
    `${cuenta[clave] != null ? ` <b${cuenta[clave] ? ' class="hay"' : ''}>${cuenta[clave]}</b>` : ''}</button>`).join('') +
    '</div>';
}

// --- La rutina y la vaca de ahora ----------------------------------------------
function rutinaSala(panel) {
  if (sinTurno(panel)) return sinNada(SIN_ORDENOS);
  const r = panel && panel.rutina;
  if (!r) return sinNada('Todavía no hay puntaje de la rutina para este ordeño.');
  const componentes = (r.detalle || []).map(c => `<div class="sc-comp" title="${escHtml(c.info || '')}">` +
    `<span>${escHtml(c.label)}</span><span class="sc-barra">` +
    `${c.valor != null ? `<i style="width: ${Math.max(0, Math.min(100, c.valor))}%"></i>` : ''}</span>` +
    `<b>${c.valor != null ? fmt(c.valor) : '—'}</b></div>`).join('');
  const hallazgos = (r.hallazgos || []).map(h => `<li>${escHtml(h)}</li>`).join('');
  return `<div class="sc-rutina"><div class="sc-puntaje"><b>${r.score != null ? fmt(r.score) : '—'}</b>` +
    `<span>puntaje de la rutina</span></div><div class="sc-componentes">${componentes}</div></div>` +
    (hallazgos ? `<ul class="sc-hallazgos">${hallazgos}</ul>` : '');
}

// --- La pantalla en vivo --------------------------------------------------------
// La web y la tablet tienen estos mismos lugares. Se reescribe solo lo que cambió: si no, cada refresco devolvería la lista
// al principio mientras se la está leyendo.
function ponerHtml(id, html) {
  const el = document.getElementById(id);
  if (el._html === html) return;
  el._html = html;
  el.innerHTML = html;
}

// `d`: /api/sala · `panel`: /api/sala/panel · `errorPanel` y `errorSala`: por qué falló la última lectura de cada uno (lo
// que ya había llegado queda a la vista; sin nada que mostrar, se dice el motivo).
function pintarSalaEnVivo({ d, panel, pestania, errorPanel, errorSala }) {
  const motivo = errorPanel ? escHtml(errorPanel) : '';
  const sinPanel = !panel && !!motivo, sinSala = !d && !!errorSala;
  ponerHtml('sala-cifras', sinPanel ? sinNada(motivo) : cifrasTurno(panel));
  ponerHtml('sala-rodeos', rodeosTurno(panel));
  ponerHtml('sala-grafica', d ? dibujoSala(d, panel) : sinNada(sinSala ? escHtml(errorSala) : 'Leyendo la sala…'));
  ponerHtml('sala-leyenda', leyendaSala());
  ponerHtml('sala-pestanias', pestaniasSala(pestania, contarPestanias(d, panel)));
  ponerHtml('sala-lista', pestania === 'alarmas' ? (sinSala ? sinNada('No se pudo leer la sala.') : listaSala(pestania, d, panel))
    : sinPanel ? sinNada('No se pudo leer el ordeño.') : listaSala(pestania, d, panel));
  ponerHtml('sala-rutina', panel ? rutinaSala(panel) : sinPanel ? '' : sinNada(LEYENDO_ORDENO));
  const avisos = [...((panel && panel.avisos) || []).map(escHtml), ...(panel && motivo ? [motivo] : [])];
  ponerHtml('sala-avisos', avisos.map(a => `<div class="sc-aviso">${a}</div>`).join(''));
}

// Lo de este ordeño, para la cabecera de la ficha: la misma tarjeta que en la rotativa más lo propio de la sala.
function ahoraSala(p, f, idx, panel) {
  const extras = [];
  const linea = (texto, clase) => extras.push(`<div class="pmeta${clase ? ' ' + clase : ''}">${texto}</div>`);
  const alarmas = alarmasDeLaSala(f, idx);
  if (alarmas.length) linea('⚠ ' + alarmas.map(escHtml).join(' · '), 'sc-critico');
  if (f[idx.descartar]) linea('<b>Leche aparte</b>', 'sc-critico');
  if (esLerda(f, idx, panel)) {
    linea(`🐢 Lerda ${minSeg(f[idx.dur_seg])} (lo típico es ${minSeg(panel.lerdas.mediana_seg)})`, 'sc-critico');
  } else if (f[idx.terminado] === 1 && f[idx.dur_seg] != null) {
    linea(`Duró ${minSeg(f[idx.dur_seg])}`);
  }
  const u = unidadDelPuesto(p, panel);
  if (u) linea(`🔧 Unidad ${u.unidad} a mirar: ${(u.motivos || []).map(escHtml).join(' · ')}`);
  if (f[idx.rp]) return tarjetaPuesto(p, f, idx, false, extras.join(''));
  // Sin identificar no hay vaca: solo lo que midió el equipo.
  const kg = f[idx.produccion_kg] != null ? `${fmt(f[idx.produccion_kg])} kg` : '—';
  const cond = f[idx.conductividad] != null ? ` · conductividad ${fmt(f[idx.conductividad])}` : '';
  return `<div class="puesto-card"><div class="pnum">${p}</div><div><div class="prp">Sin identificar</div>` +
    `<div class="pmeta">${kg}${cond}</div>${extras.join('')}</div></div>`;
}
