// --- Agente de IA (chat en "Consultas e IA") ----------------------------
// `agenteMensajes` es el historial que ida y vuelta manda/recibe
// /api/agente/preguntar (ver agente.py: cada respuesta devuelve "mensajes",
// que hay que reenviar tal cual en la próxima pregunta para que el agente
// tenga contexto de la conversación). Vive solo en memoria: se pierde al
// recargar la página, a propósito — no hay backend para guardar chats.
let agenteMensajes = [];
let agentePreguntando = false;

// Todo lo de esta página es de UN tambo. Al cambiarlo se vacía y `consultasTurno` avanza: una respuesta que se pidió antes
// (las de la IA tardan minutos) no se pinta ni deja sus mensajes en la conversación del tambo nuevo.
let consultasTurno = 0;
function olvidarConsultas() {
  consultasTurno++;
  agenteMensajes = [];
  agentePreguntando = false;
  const log = document.getElementById('agente-log');
  log.querySelectorAll('canvas').forEach(cv => Chart.getChart(cv)?.destroy());
  log.innerHTML = '';
  document.getElementById('agente-enviar').disabled = !ia_disp;
  document.getElementById('btn-consulta').disabled = false;
  document.getElementById('resultado').hidden = true;
  ultimoResultado = null;
  estado('');
  olvidarDiagnostico();
}

// Recorte MÍNIMO de markdown a HTML, no una librería entera: el agente
// contesta con negritas/títulos/listas (se lo pide el prompt de agente.py) y
// mostrarlo crudo ("**score 83**") se lee peor que no tener markdown. Escapa
// TODO primero — inyectar HTML desde una respuesta del modelo no es un riesgo
// real hoy (el usuario ya está autenticado como admin y agente.py no deja que
// el modelo devuelva nada más que texto), pero es gratis blindarlo igual.
function mdSimple(texto) {
  const esc = (texto || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const lineas = esc.split('\n');
  let html = '', enLista = false;
  const cerrarLista = () => { if (enLista) { html += '</ul>'; enLista = false; } };
  // Tablas markdown: | a | b | con una fila de separación |---|---|. Las celdas
  // numéricas van alineadas a la derecha, como en el resto de las tablas de la app.
  const esFilaTabla = l => /^\s*\|.*\|\s*$/.test(l);
  const esSeparador = l => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
  const celdas = l => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
  const esNumero = c => /^[~≈+\-−]?\s*\d[\d.,]*\s*(%|[\p{L}/$.]{0,10})?$/u.test(c);
  for (let i = 0; i < lineas.length; i++) {
    const linea = lineas[i];
    if (esFilaTabla(linea) && i + 1 < lineas.length && esSeparador(lineas[i + 1])) {
      cerrarLista();
      const cab = celdas(linea);
      let j = i + 2; const filas = [];
      while (j < lineas.length && esFilaTabla(lineas[j])) { filas.push(celdas(lineas[j])); j++; }
      html += '<div class="agente-tabla"><table><thead><tr>' + cab.map(c => `<th>${c}</th>`).join('') +
        '</tr></thead><tbody>' + filas.map(f => '<tr>' + cab.map((c, k) =>
          `<td${!esColumnaDeVaca(c) && esNumero(f[k] || '') ? ' class="num"' : ''}>${(esColumnaDeVaca(c) && enlaceRP(f[k])) || (f[k] ?? '')}</td>`).join('') + '</tr>').join('') +
        '</tbody></table></div>';
      i = j - 1;
      continue;
    }
    const m = linea.match(/^#{1,4}\s+(.*)/);
    const li = linea.match(/^[-*]\s+(.*)/);
    const marcador = linea.trim().match(/^\[\[(g\d+)\]\]$/);
    if (marcador) { cerrarLista(); html += `<div class="agente-grafico-ph" data-g="${marcador[1]}"></div>`; }
    else if (m) { cerrarLista(); html += `<h3>${m[1]}</h3>`; }
    else if (li) { if (!enLista) { html += '<ul>'; enLista = true; } html += `<li>${li[1]}</li>`; }
    else if (linea.trim()) { cerrarLista(); html += `<p>${linea}</p>`; }
    else cerrarLista();
  }
  cerrarLista();
  // Un marcador suelto dentro de una frase no tiene dónde dibujarse: se saca.
  return html.replace(/\[\[g\d+\]\]/g, '').replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
}

// Gráficos que arma el agente con la herramienta `graficar` (ver agente.py). Cada
// uno trae tipo, etiquetas y series ya validadas; acá solo se dibujan. `claro`
// es para imprimir: el tema oscuro de la app dibuja los textos en gris claro y
// sobre papel blanco no se verían.
function agenteConfigGrafico(g, claro) {
  const labels = g.etiquetas;
  const paleta = claro ? PALETAS_SERIES.light : SERIES;   // al imprimir van los colores del tema claro
  const color = k => paleta[k % 8];
  const tinta = claro ? '#222' : null;
  if (g.tipo === 'pie') {
    return { type: 'doughnut',
      data: { labels, datasets: [{ data: g.series[0].valores, backgroundColor: paleta.slice(0, labels.length),
        borderColor: claro ? '#fff' : css('--surface-1'), borderWidth: 2 }] },
      options: { responsive: true, maintainAspectRatio: false, cutout: '58%', animation: claro ? false : undefined,
        color: tinta || undefined,
        plugins: { legend: { position: 'right', labels: { boxWidth: 12, boxHeight: 12, color: tinta || undefined } },
          tooltip: { callbacks: { label: c => `${c.label}: ${c.parsed.toLocaleString('es-AR')}${g.unidad ? ' ' + g.unidad : ''}` } } } } };
  }
  const o = baseOpts(g.series.length > 1);
  if (g.unidad) o.scales.y.title = { display: true, text: g.unidad, color: tinta || undefined };
  o.scales.y.beginAtZero = g.tipo === 'bar';
  o.plugins.tooltip = { callbacks: { label: c => c.parsed.y == null ? null
    : `${c.dataset.label}: ${c.parsed.y.toLocaleString('es-AR')}${g.unidad ? ' ' + g.unidad : ''}` } };
  if (claro) {
    o.animation = false;
    o.color = tinta;
    o.scales.x.ticks = { color: '#333' }; o.scales.y.ticks = { color: '#333' };
    o.scales.x.border = { color: '#999' }; o.scales.y.grid = { color: '#ddd' };
    o.plugins.legend.labels.color = tinta;
  }
  const datasets = g.series.map((s, k) => g.tipo === 'line'
    ? { label: s.nombre, data: s.valores, borderColor: color(k), backgroundColor: color(k), borderWidth: 2,
        pointRadius: labels.length > 40 ? 0 : 3, spanGaps: true }
    : { label: s.nombre, data: s.valores, backgroundColor: color(k), maxBarThickness: 36, borderRadius: 4 });
  return { type: g.tipo === 'line' ? 'line' : 'bar', data: { labels, datasets }, options: o };
}

// Arma el contenedor de un gráfico (título, lienzo, aviso si hay valores sin origen).
function agenteCrearGrafico(g) {
  const box = document.createElement('div');
  box.className = 'agente-grafico';
  box.dataset.gid = g.id;
  const tit = document.createElement('div');
  tit.className = 'agente-grafico-tit'; tit.textContent = g.titulo || '';
  const caja = document.createElement('div');
  caja.className = 'chart-box';
  const cv = document.createElement('canvas');
  caja.appendChild(cv);
  box.append(tit, caja);
  if (g.valores_sin_origen && g.valores_sin_origen.length) {
    const av = document.createElement('div');
    av.className = 'aviso sin-origen';
    av.textContent = agenteAvisoSinOrigen(g);
    box.appendChild(av);
  }
  new Chart(cv, agenteConfigGrafico(g, false));
  return box;
}

// Pone cada gráfico donde el texto lo pidió ([[g1]] en una línea sola) y los que
// quedaron sin lugar, al final de la respuesta.
function agenteColocarGraficos(div, graficos) {
  const por = Object.fromEntries((graficos || []).map(g => [g.id, g]));
  const usados = new Set();
  div.querySelectorAll('.agente-grafico-ph').forEach(ph => {
    const g = por[ph.dataset.g];
    if (g && !usados.has(g.id)) { usados.add(g.id); ph.replaceWith(agenteCrearGrafico(g)); }
    else ph.remove();
  });
  for (const g of (graficos || [])) if (!usados.has(g.id)) div.appendChild(agenteCrearGrafico(g));
}

// Un gráfico como imagen, en los colores del tema claro: para el papel, el correo o compartir.
function agenteImagen(g) {
  const cv = document.createElement('canvas');
  cv.width = 900; cv.height = 420;
  const tmp = document.createElement('div');
  tmp.style.cssText = 'position:fixed;left:-9999px;top:0;width:900px;height:420px';
  tmp.appendChild(cv); document.body.appendChild(tmp);
  const cfg = agenteConfigGrafico(g, true);
  cfg.options.responsive = false; cfg.options.maintainAspectRatio = false;
  // Fondo blanco: un PNG transparente no se lee en un correo o un chat con tema oscuro.
  cfg.plugins = [{ id: 'fondo', beforeDraw: c => { c.ctx.save(); c.ctx.fillStyle = '#fff'; c.ctx.fillRect(0, 0, c.width, c.height); c.ctx.restore(); } }];
  const ch = new Chart(cv, cfg), url = ch.toBase64Image('image/png', 1);
  ch.destroy(); tmp.remove();
  return url;
}

const agenteNombreTambo = () => document.getElementById('sel-tambo')?.selectedOptions?.[0]?.textContent.trim() || '';
const agenteAvisoSinOrigen = g => 'Estos valores no figuran tal cual en los datos consultados (puede ser un cálculo del ' +
  'asistente): ' + g.valores_sin_origen.map(v => v.toLocaleString('es-AR')).join(', ') + '.';

// La respuesta como texto para WhatsApp (*negrita*) o para un correo sin formato. Una tabla no entra en un chat: cada fila
// pasa a ser un renglón. Pasado `tope` se corta en un renglón entero y se dice (un enlace muy largo no abre).
function agenteTexto(r, { negrita = '*', tope = 3000 } = {}) {
  const titulos = Object.fromEntries((r.graficos || []).map(g => [g.id, g.titulo || '']));
  const fuerte = t => t ? negrita + t.replace(/\*\*/g, '') + negrita : '';
  const lineas = (r.texto || '').split('\n'), salida = [];
  const esFila = l => /^\s*\|.*\|\s*$/.test(l || '');
  const celdas = l => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.replace(/\*\*/g, '').trim());
  for (let i = 0; i < lineas.length; i++) {
    const l = lineas[i], m = l.match(/^#{1,4}\s+(.*)/), g = l.trim().match(/^\[\[(g\d+)\]\]$/);
    if (esFila(l) && /^[\s|:-]*--[\s|:-]*$/.test(lineas[i + 1] || '')) {
      const cab = celdas(l);
      for (i += 2; esFila(lineas[i]); i++) {
        const f = celdas(lineas[i]);
        salida.push(`- ${fuerte(f[0])}: ` + cab.slice(1).map((c, k) => `${c} ${f[k + 1] || 'sin dato'}`).join('; '));
      }
      i--;
    } else if (g) { if (titulos[g[1]]) salida.push(`(Gráfico «${titulos[g[1]]}»: se ve en LactIA)`); }
    else if (m) salida.push(fuerte(m[1]));
    else salida.push(l.replace(/\[\[g\d+\]\]/g, '').replace(/\*\*(.+?)\*\*/g, (_, t) => fuerte(t)));
  }
  const cabeza = [fuerte(['LactIA', agenteNombreTambo()].filter(Boolean).join(', ')), r.pregunta].filter(Boolean).join('\n');
  const todo = (cabeza + '\n\n' + salida.join('\n')).replace(/\n{3,}/g, '\n\n').trim();
  if (todo.length <= tope) return todo;
  const corte = todo.lastIndexOf('\n', tope);
  return todo.slice(0, corte > tope / 2 ? corte : tope).trim() + '\n\n(Sigue en LactIA: la respuesta es más larga.)';
}

function agenteArchivos(r) {
  return (r.graficos || []).map((g, i) => {
    const bytes = Uint8Array.from(atob(agenteImagen(g).split(',')[1]), c => c.charCodeAt(0));
    return new File([bytes], `lactia-grafico-${i + 1}.png`, { type: 'image/png' });
  });
}

// El celular (y algunos Windows) puede pasarle archivos a WhatsApp o al correo. Se pregunta con un archivo de mentira.
function agentePuedeCompartirArchivos() {
  try { return !!navigator.canShare?.({ files: [new File(['x'], 'x.png', { type: 'image/png' })] }); } catch (e) { return false; }
}

// Los botones de cada respuesta. Nada sale solo: WhatsApp se abre con el texto escrito y la persona elige a quién mandarlo.
function agenteAcciones(div, r) {
  const caja = document.createElement('div');
  caja.className = 'agente-acciones';
  const boton = (texto, hacer) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'secundario'; b.textContent = texto;
    b.addEventListener('click', hacer);
    caja.appendChild(b);
    return b;
  };
  boton('Imprimir o guardar PDF', () => agenteImprimir(div));
  boton('WhatsApp', () => window.open('https://wa.me/?text=' + encodeURIComponent(agenteTexto(r)), '_blank', 'noopener'));
  const correo = boton('Correo', () => {
    form.hidden = !form.hidden;
    correo.setAttribute('aria-expanded', String(!form.hidden));
    if (!form.hidden) { para.focus(); form.scrollIntoView({ block: 'nearest' }); }
  });
  correo.setAttribute('aria-expanded', 'false');
  if (r.graficos.length && agentePuedeCompartirArchivos()) {
    boton('Compartir con gráficos', async () => {
      try { await navigator.share({ files: agenteArchivos(r), text: agenteTexto(r) }); }
      catch (e) { if (e.name !== 'AbortError') alert('No se pudo compartir desde este equipo. Probá con WhatsApp o Correo.'); }
    });
  }
  const form = document.createElement('form');
  form.className = 'agente-correo'; form.hidden = true;
  const para = document.createElement('input');
  para.type = 'email'; para.required = true; para.placeholder = 'nombre@dominio.com'; para.autocomplete = 'email';
  para.setAttribute('aria-label', 'Dirección de correo');
  const mandar = document.createElement('button');
  mandar.type = 'submit'; mandar.textContent = 'Enviar';
  const nota = document.createElement('span');
  nota.setAttribute('role', 'status');
  const propio = document.createElement('a');
  propio.textContent = 'Abrirlo en mi correo (sin gráficos)'; propio.hidden = true;
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    if (mandar.disabled) return;
    mandar.disabled = true; propio.hidden = true; nota.textContent = 'Enviando…';
    try {
      const j = await pedirJSON('/api/agente/correo?tambo=' + encodeURIComponent(tamboActual), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ para: para.value.trim(), pregunta: r.pregunta, respuesta: r.texto,
          graficos: r.graficos.map(g => ({ id: g.id, titulo: g.titulo || '', png: agenteImagen(g).split(',')[1],
            aviso: g.valores_sin_origen?.length ? agenteAvisoSinOrigen(g) : '' })) }),
      });
      nota.textContent = 'Enviado a ' + j.para + '.';
    } catch (e) {
      nota.textContent = e.message;
      propio.href = 'mailto:' + encodeURIComponent(para.value.trim()) + '?subject=' + encodeURIComponent('LactIA: ' + r.pregunta.slice(0, 90)) +
        '&body=' + encodeURIComponent(agenteTexto(r, { negrita: '', tope: 1200 }).replace(/\n/g, '\r\n'));
      propio.hidden = false;
    } finally { mandar.disabled = false; }
  });
  for (const e of [para, mandar, nota, propio]) form.appendChild(e);
  div.appendChild(caja); div.appendChild(form);
}

// Informe para imprimir o guardar como PDF: una ventana con el contenido en tema
// claro y los gráficos redibujados como imagen (los lienzos de la pantalla usan
// los colores del tema oscuro y no se leerían sobre papel).
function agenteImprimir(burbuja) {
  const clon = burbuja.cloneNode(true);
  clon.querySelectorAll('.agente-acciones, .agente-correo').forEach(e => e.remove());
  const porId = Object.fromEntries((burbuja._graficos || []).map(g => [g.id, g]));
  clon.querySelectorAll('.agente-grafico').forEach(caja => {
    const g = porId[caja.dataset.gid];
    const original = burbuja.querySelector(`.agente-grafico[data-gid="${caja.dataset.gid}"]`);
    let img = null;
    if (g) {
      img = document.createElement('img');
      img.src = agenteImagen(g); img.style.maxWidth = '100%';
    }
    const nuevo = document.createElement('div');
    nuevo.className = 'g';
    const tit = original && original.querySelector('.agente-grafico-tit');
    if (tit) { const t = document.createElement('div'); t.className = 'gt'; t.textContent = tit.textContent; nuevo.appendChild(t); }
    if (img) nuevo.appendChild(img);
    const av = original && original.querySelector('.sin-origen');
    if (av) { const a = document.createElement('div'); a.className = 'av'; a.textContent = av.textContent; nuevo.appendChild(a); }
    caja.replaceWith(nuevo);
  });
  const w = window.open('', '_blank');
  if (!w) { alert('El navegador bloqueó la ventana del informe. Permitila para este sitio e intentá de nuevo.'); return; }
  const hoy = valorTarea(hoyISO());
  // El título es también el nombre que propone el navegador para el PDF.
  const titulo = ['LactIA', agenteNombreTambo()].filter(Boolean).join(', '), pregunta = burbuja._pregunta || '';
  w.document.write(`<!doctype html><html lang="es"><head><meta charset="utf-8"><title>${escHtml(titulo)} ${hoyISO()}</title><style>
    body { font: 13px/1.5 Arial, Helvetica, sans-serif; color: #111; max-width: 800px; margin: 24px auto; padding: 0 16px; }
    .cab { border-bottom: 2px solid #0072CE; padding-bottom: 6px; margin-bottom: 14px; display: flex; justify-content: space-between; }
    .cab b { color: #0072CE; font-size: 18px; } .cab span { color: #555; }
    h3 { font-size: 15px; color: #0072CE; margin: 18px 0 6px; padding-bottom: 3px; border-bottom: 1px solid #ccc; break-after: avoid; }
    p { margin: 0 0 8px; } ul { margin: 4px 0 8px; padding-left: 20px; }
    table { border-collapse: collapse; width: 100%; margin: 6px 0 12px; font-size: 12px; break-inside: avoid; }
    th, td { border: 1px solid #ccc; padding: 4px 8px; text-align: left; } th { background: #eaf3fb; }
    td.num { text-align: right; white-space: nowrap; }
    .g { margin: 8px 0 14px; break-inside: avoid; } .gt { font-weight: 600; margin-bottom: 4px; }
    .preg { font-size: 15px; font-weight: 600; margin-bottom: 12px; }
    .av { color: #9a5b00; font-size: 11px; }
    @media print { body { margin: 0; max-width: none; } }
  </style></head><body><div class="cab"><b>${escHtml(titulo)}</b><span>${hoy}</span></div>${pregunta ? `<p class="preg">${escHtml(pregunta)}</p>` : ''}${clon.innerHTML}</body></html>`);
  w.document.close(); w.focus();
  setTimeout(() => w.print(), 400);
}

// `pregunta`: con ella, la respuesta lleva los botones para imprimirla y mandarla.
function agenteAgregarMensaje(rol, texto, extraClase, graficos, pregunta) {
  const log = document.getElementById('agente-log');
  const div = document.createElement('div');
  div.className = `agente-msg ${rol}${extraClase ? ' ' + extraClase : ''}`;
  div.innerHTML = rol === 'usuario'
    ? (texto || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    : mdSimple(texto);
  if (rol !== 'usuario') {
    div._graficos = graficos || [];
    agenteColocarGraficos(div, graficos);
    if (pregunta) {
      div._pregunta = pregunta;
      agenteAcciones(div, { pregunta, texto, graficos: graficos || [] });
    }
  }
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
}

async function agentePreguntar() {
  if (agentePreguntando) return;
  const input = document.getElementById('agente-input');
  const pregunta = input.value.trim();
  if (!pregunta) return;
  input.value = '';
  agentePreguntando = true;
  document.getElementById('agente-enviar').disabled = true;

  const turno = consultasTurno;
  const formato = document.getElementById('agente-formato').value;
  agenteAgregarMensaje('usuario', pregunta);
  const pensando = agenteAgregarMensaje('bot', formato === 'informe'
    ? 'Armando el informe… consulta varias fuentes y puede tardar unos minutos.'
    : 'Pensando… puede tardar hasta un par de minutos.', 'pensando');

  try {
    const r = await pedirJSON('/api/agente/preguntar?tambo=' + encodeURIComponent(tamboActual), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pregunta, mensajes: agenteMensajes, formato }),
    });
    if (turno !== consultasTurno) return;
    pensando.remove();
    // Es un informe si el usuario lo pidió o si la respuesta se armó con secciones.
    const esInforme = formato === 'informe' || ((r.respuesta || '').match(/^#{1,4}\s/gm) || []).length >= 3;
    agenteAgregarMensaje('bot', r.respuesta || 'No hubo respuesta. Probá de nuevo.', esInforme ? 'informe' : '',
                         r.graficos || [], r.respuesta ? pregunta : '');
    agenteMensajes = r.mensajes || agenteMensajes;
  } catch (e) {
    if (turno !== consultasTurno) return;
    pensando.remove();
    agenteAgregarMensaje('bot', 'No se pudo responder: ' + e.message.replace(/^No se pudo responder: /, ''), 'error');
  } finally {
    if (turno !== consultasTurno) return;      // lo que se está esperando ahora es otra cosa
    agentePreguntando = false;
    document.getElementById('agente-enviar').disabled = false;
    input.focus();
  }
}

document.getElementById('agente-enviar').addEventListener('click', agentePreguntar);
document.getElementById('agente-input').addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); agentePreguntar(); }
});

// Un ejemplo se escribe en el campo y no se manda solo: cada pregunta a la IA se paga.
document.getElementById('agente-ejemplos').addEventListener('click', ev => {
  const b = ev.target.closest('button');
  if (!b) return;
  document.getElementById('agente-formato').value = b.dataset.formato;
  const campo = document.getElementById('agente-input');
  campo.value = b.textContent;
  campo.focus();
});

if (!ia_disp) {
  document.getElementById('agente-input').disabled = true;
  document.getElementById('agente-enviar').disabled = true;
  document.getElementById('agente-ejemplos').hidden = true;
  document.getElementById('agente-aviso').hidden = false;
  document.getElementById('agente-aviso').textContent =
    'La IA no está activada en esta instalación: falta la clave de la API de Claude en el servidor.';
}

// Micrófono: dictado por voz con el reconocimiento del propio navegador
// (Chrome/Edge de escritorio y Android; no hay soporte en Firefox ni Safari
// de iPhone, por eso el botón arranca oculto y solo se muestra si el
// navegador lo soporta — mejor no ofrecer un botón que no va a andar). Sin
// servidor de por medio: el audio nunca sale del teléfono, lo transcribe el
// navegador y acá solo llega texto.
const AgenteReconocedor = window.SpeechRecognition || window.webkitSpeechRecognition;
if (AgenteReconocedor) {
  const micBtn = document.getElementById('agente-mic');
  micBtn.hidden = false;
  const reco = new AgenteReconocedor();
  reco.lang = 'es-AR';
  reco.interimResults = false;
  reco.maxAlternatives = 1;
  let escuchando = false;

  reco.onresult = (ev) => {
    const texto = ev.results[0][0].transcript;
    document.getElementById('agente-input').value = texto;
    agentePreguntar();
  };
  reco.onerror = () => { escuchando = false; micBtn.classList.remove('escuchando'); };
  reco.onend = () => { escuchando = false; micBtn.classList.remove('escuchando'); };

  micBtn.addEventListener('click', () => {
    if (escuchando) { reco.stop(); return; }
    if (agentePreguntando) return;   // no escuchar mientras espera una respuesta
    escuchando = true;
    micBtn.classList.add('escuchando');
    try { reco.start(); } catch (e) { escuchando = false; micBtn.classList.remove('escuchando'); }
  });
}

async function cargarPredefinidas() {
  try {
    const lista = await pedirJSON('/api/predefinidas');
    document.getElementById('sel-consulta').innerHTML =
      lista.map(c => `<option value="${escHtml(c.id)}">${escHtml(c.titulo)}</option>`).join('');
  } catch (e) { estado('No se pudo leer la lista de consultas: ' + e.message, true); }
}

// Las dos consultas comparten el resultado: mientras corre una no se puede pedir la otra, y si se cambia de tambo no se pinta.
async function consultaPedir(ruta, cuerpo, aviso) {
  const turno = consultasTurno, botones = ['btn-consulta', 'btn-preguntar'].map(id => document.getElementById(id));
  const estaban = botones.map(b => b.disabled);
  botones.forEach(b => { b.disabled = true; });
  estado(aviso);
  try {
    const res = await pedirJSON(ruta,
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...cuerpo, tambo: tamboActual }) });
    if (turno !== consultasTurno) return;
    mostrarResultado(res);
    estado('');
  } catch (e) { if (turno === consultasTurno) estado(e.message, true); }
  finally { if (turno === consultasTurno) botones.forEach((b, i) => { b.disabled = estaban[i]; }); }
}

document.getElementById('btn-consulta').addEventListener('click', () =>
  consultaPedir('/api/consulta', { id: document.getElementById('sel-consulta').value }, 'Consultando…'));

document.getElementById('btn-preguntar').addEventListener('click', () => {
  const pregunta = document.getElementById('txt-pregunta').value.trim();
  if (!pregunta) return estado('Escribí una pregunta.', true);
  return consultaPedir('/api/preguntar', { pregunta }, 'La IA está escribiendo la consulta y ejecutándola. Puede tardar un momento.');
});

function exportarCSV(columns, rows, filename) {
  const esc = v => { const s = String(v ?? ''); return /[";\n]/.test(s) ? '"' + s.replaceAll('"', '""') + '"' : s; };
  const csv = [columns.join(';')].concat(rows.map(r => r.map(esc).join(';'))).join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }));
  a.download = filename; a.click(); URL.revokeObjectURL(a.href);
}

document.getElementById('btn-csv').addEventListener('click', () => {
  if (ultimoResultado) exportarCSV(ultimoResultado.columns, ultimoResultado.rows, 'reporte_delpro.csv');
});

