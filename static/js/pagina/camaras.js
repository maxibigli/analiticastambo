// ---------------------------------------------------------------------------
// Cámaras: click en la línea de tiempo de una sesión -> elegís una cámara
// configurada (⚙ Configuración → 🎥 Cámaras) -> se abre su grabación en la
// fecha/hora de ese punto. Lee `/api/rutina/camaras`, un endpoint APARTE del
// admin-only `/api/configuracion` (ver auth.PAGINAS_POR_ROL: "operario" ve
// "rutina" pero no "configuracion") — el operario que mira la rutina tiene
// que poder abrir la cámara igual, sin necesitar el rol admin.
let rutinaCamaras = [];
// Ventana alrededor del click (segundos antes/después) para pedirle al NVR --
// editable por tambo en Configuración, en «Cámaras» (configuracion_tambo.
// CAMARA_SEG_ANTES_DEFECTO/CAMARA_SEG_DESPUES_DEFECTO son solo el valor de
// fábrica; estos dos son los que de verdad se usan, ver construirLinkCamara).
let camaraSegAntes = 10, camaraSegDespues = 300;

async function cargarRutinaCamaras() {
  try {
    const d = await pedirJSON('/api/rutina/camaras?tambo=' + encodeURIComponent(tamboActual));
    rutinaCamaras = d.camaras || [];
    camaraSegAntes = d.camara_seg_antes ?? camaraSegAntes;
    camaraSegDespues = d.camara_seg_despues ?? camaraSegDespues;
  } catch (e) { rutinaCamaras = []; }
}

// Misma escala que arma renderRutinaChart (margenIzq/anchoPx/pxPerMin
// calculados IGUAL, ver ahí) pero en el sentido inverso: de un click en
// pantalla a la hora que representa ese punto del eje. Se recalcula en cada
// click en vez de guardarse en un cierre: así nunca queda desalineada con
// un cambio de zoom entre que se dibujó el gráfico y que se hizo click.
function rutinaEscalaTiempo(s) {
  const inicio = new Date(s.inicio).getTime(), fin = new Date(s.fin).getTime();
  const dur = Math.max(fin - inicio, 1000);
  const durMin = dur / 60000;
  const pxPerMin = (durMin > 240 ? 9 : 14) * rutinaZoom;
  const margenIzq = 30;
  const anchoPx = Math.max(700, margenIzq + 24 + durMin * pxPerMin);
  return {
    tDeX: (offsetX) => {
      const frac = Math.max(0, Math.min(1, (offsetX - margenIzq) / (anchoPx - margenIzq - 14)));
      return new Date(inicio + frac * dur).toISOString();
    },
  };
}

function construirLinkCamara(plantilla, iso) {
  const centro = new Date(iso).getTime();
  // Formato AAAA_MM_DD_HH_MM_SS que exige Dahua para starttime/endtime (con
  // guiones bajos, no ":"/"-" -- esos rompen la query string de un RTSP).
  const fmtDahua = (ms) => {
    const d = new Date(ms);
    const pad = n => String(n).padStart(2, '0');
    return `${d.getFullYear()}_${pad(d.getMonth() + 1)}_${pad(d.getDate())}_` +
           `${pad(d.getHours())}_${pad(d.getMinutes())}_${pad(d.getSeconds())}`;
  };
  const reemplazos = {
    '{INICIO}': fmtDahua(centro - camaraSegAntes * 1000),
    '{FIN}': fmtDahua(centro + camaraSegDespues * 1000),
  };
  let out = plantilla;
  for (const [clave, valor] of Object.entries(reemplazos)) out = out.split(clave).join(valor);
  return out;
}

function ocultarPopoverCamaras() {
  document.getElementById('cam-popover').hidden = true;
}

// Ventanita de video: /api/rutina/camara_stream reemite el RTSP como MJPEG y
// esta <img> lo consume directo, sin VLC ni pestaña nueva (ver el endpoint
// en app.py). Cortar el <img src> al cerrar es lo que hace que el navegador
// cierre la conexión HTTP -- eso dispara el `finally` del lado del servidor
// que mata el proceso de ffmpeg, así no queda ninguno corriendo de más.
//
// Estado del modal (mientras está abierto): quién es la cámara y qué instante
// está mirando -- moverVideoCamara() lo corre y reconecta desde ahí. No hay
// forma de "adelantar" un stream en vivo como si fuera un archivo con seek:
// lo único que se puede hacer es pedirle al NVR una ventana ID_INICIO/FIN
// distinta y arrancar un ffmpeg nuevo apuntando ahí. Tampoco hay velocidad
// 2x/4x real: el RTSP de reproducción de Dahua (verificado, no hay parámetro
// documentado de velocidad para "cam/playback") entrega a ritmo real: 1
// segundo de metraje tarda 1 segundo en llegar. Por eso "avance rápido" acá
// es saltar en bloques más grandes, no ver el video más rápido.
let camModalPlantilla = null;
let camModalNombre = null;
let camModalCentroMs = null;
// Para poder saltar/pausar relativo a lo que se está viendo AHORA (no al
// punto del click original): se asume que el NVR reproduce a velocidad real,
// así que la posición actual = dónde arrancó esta conexión + lo que pasó de
// reloj desde que arrancó. Es una ESTIMACIÓN (no hay forma de leer la
// posición real del frame sin OCR sobre el sello de hora que graba la
// cámara), pero alcanza para que "pausar" y "saltar" no salten al lugar
// equivocado después de haber estado un rato mirando.
let camModalPosInicioMs = null;    // instante del video en el que arrancó la conexión actual
let camModalDesdeWallMs = null;    // Date.now() de cuando arrancó esa conexión
let camModalPausado = false;
let camModalPosCongeladaMs = null; // posición estimada al momento de pausar

function mostrarVideoCamara(nombre, plantillaUrl, iso) {
  camModalPlantilla = plantillaUrl;
  camModalNombre = nombre;
  camModalCentroMs = new Date(iso).getTime();
  camModalPausado = false;
  document.getElementById('cam-modal-titulo').textContent = `📹 ${nombre}`;
  document.getElementById('cam-modal-fondo').hidden = false;
  _conectarStreamCamara();
}

// Posición estimada (epoch ms) del instante que se está mirando AHORA MISMO.
function _posicionEstimadaCamaraMs() {
  if (camModalPausado) return camModalPosCongeladaMs;
  if (camModalDesdeWallMs == null) return camModalCentroMs;
  return camModalPosInicioMs + (Date.now() - camModalDesdeWallMs);
}

// Retrocede/adelanta `segundos` (negativo = atrás) DESDE LA POSICIÓN ACTUAL
// (no desde el centro de la última ventana pedida) y reconecta -- reusa el
// mismo ancho antes/después de la config del tambo.
function moverVideoCamara(segundos) {
  if (camModalCentroMs == null) return;
  const posActual = _posicionEstimadaCamaraMs();
  _salirDePausaCamara();
  camModalCentroMs = posActual + segundos * 1000 + camaraSegAntes * 1000;
  _conectarStreamCamara();
}

function _salirDePausaCamara() {
  if (!camModalPausado) return;
  document.getElementById('cam-modal-canvas').hidden = true;
  document.getElementById('cam-modal-img').hidden = false;
  camModalPausado = false;
  const boton = document.getElementById('cam-modal-playpausa');
  boton.textContent = '⏸';
  boton.title = 'Pausar';
}

// Pausa: congela el último frame en un <canvas> (un <img> no tiene forma de
// "detenerse" a mitad de un multipart/x-mixed-replace) y corta el <img src>
// -- eso mata el ffmpeg de este pedido en el servidor, así no queda
// transcodificando de más mientras el operario mira la imagen quieta.
// Reanudar vuelve a pedir la ventana desde donde quedó congelado.
function alternarPausaCamara() {
  const img = document.getElementById('cam-modal-img');
  const canvas = document.getElementById('cam-modal-canvas');
  const boton = document.getElementById('cam-modal-playpausa');
  if (camModalPausado) {
    camModalCentroMs = camModalPosCongeladaMs + camaraSegAntes * 1000;
    canvas.hidden = true;
    img.hidden = false;
    camModalPausado = false;
    boton.textContent = '⏸';
    boton.title = 'Pausar';
    _conectarStreamCamara();
    return;
  }
  if (!img.naturalWidth) return;   // todavía no llegó ni un frame -- nada que congelar
  canvas.width = img.naturalWidth;
  canvas.height = img.naturalHeight;
  canvas.getContext('2d').drawImage(img, 0, 0);
  camModalPosCongeladaMs = _posicionEstimadaCamaraMs();
  img.hidden = true;
  canvas.hidden = false;
  img.removeAttribute('src');
  camModalPausado = true;
  boton.textContent = '▶';
  boton.title = 'Reanudar';
}

// "Jog" de salto rápido: NO es una barra de progreso real (no hay una
// "duración total" -- esto es un repaso abierto, no un archivo), es una
// ruedita que se suelta y vuelve al centro, como el shuttle de un editor.
function _jogCamaraMovido(valor) {
  const seg = parseInt(valor, 10);
  document.getElementById('cam-modal-jog-label').textContent =
    `salto: ${seg > 0 ? '+' : ''}${seg} s`;
}
function _jogCamaraSoltado(valor) {
  const seg = parseInt(valor, 10);
  const jog = document.getElementById('cam-modal-jog');
  jog.value = 0;
  _jogCamaraMovido(0);
  if (seg !== 0) moverVideoCamara(seg);
}

function _conectarStreamCamara() {
  const link = construirLinkCamara(camModalPlantilla, new Date(camModalCentroMs).toISOString());
  const img = document.getElementById('cam-modal-img');
  const estado = document.getElementById('cam-modal-estado');
  const streamUrl = '/api/rutina/camara_stream?url=' + encodeURIComponent(link);
  camModalPosInicioMs = camModalCentroMs - camaraSegAntes * 1000;
  camModalDesdeWallMs = Date.now();
  document.getElementById('cam-modal-hora').textContent =
    new Date(camModalCentroMs).toLocaleString('es-AR', { day: '2-digit', month: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit' });
  estado.textContent = 'Conectando…';
  estado.hidden = false;
  img.removeAttribute('src');   // corta cualquier stream anterior antes de arrancar uno nuevo
  img.hidden = true;            // hasta el primer cuadro: si no, se ve el ícono de imagen rota sobre el aviso
  img.onerror = () => {
    // Un <img> no deja leer el cuerpo de la respuesta que falló -- por eso
    // se repite el pedido con fetch, SOLO para leer el error real (si el
    // servidor devolvió JSON con detalle, ver api_rutina_camara_stream) en
    // vez de tener que adivinar entre tres motivos posibles.
    estado.textContent = 'No se pudo conectar. Buscando el motivo exacto…';
    fetch(streamUrl).then(async r => {
      let detalle = null;
      try { detalle = (await r.json()).error; } catch (e) { /* no era JSON: el stream sí abrió y se cortó después */ }
      estado.textContent = detalle
        ? `No se pudo conectar: ${detalle}`
        : 'No se pudo conectar (el servidor no dio más detalle). Probá «Copiar» '
          + '(copiar link) del menú de cámaras y pegalo en VLC para comparar.';
    }).catch(() => {
      estado.textContent = 'No se pudo conectar, y tampoco se pudo pedir el motivo. '
        + 'Probá «Copiar» del menú de cámaras y pegalo en VLC para comparar.';
    });
    estado.hidden = false;
  };
  img.onload = () => { if (!camModalPausado) img.hidden = false; estado.hidden = true; };
  img.src = streamUrl;
}

function cerrarVideoCamara() {
  document.getElementById('cam-modal-fondo').hidden = true;
  document.getElementById('cam-modal-img').removeAttribute('src');
  document.getElementById('cam-modal-img').hidden = false;
  document.getElementById('cam-modal-canvas').hidden = true;
  const boton = document.getElementById('cam-modal-playpausa');
  boton.textContent = '⏸';
  boton.title = 'Pausar';
  const jog = document.getElementById('cam-modal-jog');
  jog.value = 0;
  _jogCamaraMovido(0);
  camModalPlantilla = null;
  camModalNombre = null;
  camModalCentroMs = null;
  camModalPosInicioMs = null;
  camModalDesdeWallMs = null;
  camModalPausado = false;
  camModalPosCongeladaMs = null;
}

// La ventanita viene dentro de «Rutina de ordeño», que se oculta al cambiar de página: colgada del body se ve
// también desde el «Probar» de Configuración, «Cámaras».
document.body.appendChild(document.getElementById('cam-modal-fondo'));
document.getElementById('cam-modal-cerrar').addEventListener('click', cerrarVideoCamara);
document.getElementById('cam-modal-fondo').addEventListener('click', (e) => {
  if (e.target.id === 'cam-modal-fondo') cerrarVideoCamara();   // click en el fondo, no en la ventanita
});

function mostrarPopoverCamaras(clientX, clientY, iso) {
  const pop = document.getElementById('cam-popover');
  // Con opciones explícitas: toLocaleString('es-AR') sin ellas arma el reloj
  // en 12 horas pero SIN el "a. m./p. m." en este runtime, y una medianoche
  // ("00:00:35") se leía como si fuera mediodía ("12:00:35", sin aclarar cuál).
  const horaTxt = new Date(iso).toLocaleString('es-AR', {
    day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true,
  });
  pop.innerHTML = rutinaCamaras.length
    ? `<div class="cam-pop-titulo">${horaTxt}</div>` + rutinaCamaras.map((c, i) => c.url
        // Dos botones: el nombre abre la ventanita de video DENTRO de la app
        // (/api/rutina/camara_stream, ver mostrarVideoCamara); "📋" copia el
        // link para pegarlo a mano en VLC -- queda como respaldo por si
        // ffmpeg no está instalado o falla la conexión al NVR.
        ? `<div class="cam-pop-fila">
             <button type="button" class="cam-pop-item" data-i="${i}">📹 ${escHtml(c.nombre || 'Cámara ' + (i + 1))}</button>
             <button type="button" class="cam-pop-copiar" data-i="${i}" title="Copiar link (para pegar en VLC)">Copiar</button>
           </div>`
        // Sin url: faltan los datos del NVR o el canal de ESTA cámara (ver
        // configuracion_tambo.plantilla_camara) -- se muestra igual, apagada,
        // para que no parezca que la cámara desapareció de la lista.
        : `<div class="aviso" style="padding:7px 8px;opacity:.6">📹 ${escHtml(c.nombre || 'Cámara ' + (i + 1))} — sin configurar</div>`
      ).join('') + `<div class="cam-pop-ayuda">¿No carga el video? Copiá el enlace con «Copiar» y
        pegalo en VLC (Reproducir → Abrir volcado de red) para probar directo contra el NVR.</div>`
    : `<div class="cam-pop-titulo">${horaTxt}</div>
       <div class="aviso">Sin cámaras configuradas: se cargan en Configuración, en «Cámaras».</div>`;
  pop.querySelectorAll('.cam-pop-item').forEach(b => b.addEventListener('click', () => {
    const cam = rutinaCamaras[Number(b.dataset.i)];
    if (cam && cam.url) mostrarVideoCamara(cam.nombre || 'Cámara', cam.url, iso);
    ocultarPopoverCamaras();
  }));
  pop.querySelectorAll('.cam-pop-copiar').forEach(b => b.addEventListener('click', (e) => {
    e.stopPropagation();
    const cam = rutinaCamaras[Number(b.dataset.i)];
    if (!cam || !cam.url) return;
    const link = construirLinkCamara(cam.url, iso);
    // Mismo respaldo que ya usa "Copiar" en Modo televisor: el portapapeles
    // moderno solo funciona en contexto seguro, y el tambo entra por HTTP.
    navigator.clipboard?.writeText(link).catch(() => {
      const ta = document.createElement('textarea');
      ta.value = link; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      document.execCommand('copy'); ta.remove();
    });
    b.textContent = '✓';
    setTimeout(() => { b.textContent = 'Copiar'; }, 1200);
  }));
  pop.hidden = false;
  // El ancho/alto reales solo se conocen una vez visible (arriba); recién
  // ahí se puede evitar que el popover se dibuje afuera de la pantalla.
  const w = pop.offsetWidth, h = pop.offsetHeight;
  pop.style.left = Math.max(8, Math.min(clientX + 10, window.innerWidth - w - 10)) + 'px';
  pop.style.top = Math.max(8, Math.min(clientY + 10, window.innerHeight - h - 10)) + 'px';
}

document.addEventListener('click', (e) => {
  const pop = document.getElementById('cam-popover');
  if (pop.contains(e.target)) return;   // los botones del popover se manejan solos, arriba
  if (!rutinaData || !rutinaData.sesiones.length) { pop.hidden = true; return; }
  const s = rutinaData.sesiones[rutinaSesionIdx];
  // Fila del listado "Sin identificar" del panel (ver pintarRutinaSesion):
  // se resuelve ACÁ, no con un listener propio -- un listener aparte en el
  // botón abría el popover y este mismo handler, al recibir el mismo click
  // por burbujeo un instante después, lo cerraba de nuevo por no reconocer
  // el botón como marcador válido (bug real, reportado 09/09/2026).
  const filaSinId = e.target.closest && e.target.closest('.rutina-sinid-fila');
  if (filaSinId) {
    mostrarPopoverCamaras(e.clientX, e.clientY, filaSinId.dataset.hora);
    return;
  }
  const marca = e.target.closest && e.target.closest('.rt-pt');
  if (marca) {
    let iso;
    if (marca.dataset.tipo === 'sinlectura') {
      // "sinlectura" (ver renderRutinaChart) no tiene índice en s.visitas --
      // la hora viaja directo en el propio marcador.
      iso = marca.dataset.hora;
    } else {
      const v = s.visitas[Number(marca.dataset.i)];
      iso = { id: v.hora_id, coloc: v.hora_coloc, retiro: v.hora_fin }[marca.dataset.tipo] || v.hora_id;
    }
    mostrarPopoverCamaras(e.clientX, e.clientY, iso);
    return;
  }
  const svg = e.target.closest && e.target.closest('#rutina-chart-svg');
  if (svg) {
    const rect = svg.getBoundingClientRect();
    // El SVG no tiene escalado CSS (width/height = mismas unidades que el
    // viewBox, ver renderRutinaChart): un pixel de pantalla es una unidad
    // del gráfico, así que basta restar la posición del propio elemento.
    const iso = rutinaEscalaTiempo(s).tDeX(e.clientX - rect.left);
    mostrarPopoverCamaras(e.clientX, e.clientY, iso);
    return;
  }
  pop.hidden = true;
});

function renderRutinaChart(s) {
  const cont = document.getElementById('rutina-chart');
  const inicio = new Date(s.inicio).getTime(), fin = new Date(s.fin).getTime();
  const dur = Math.max(fin - inicio, 1000);
  const durMin = dur / 60000;
  const pxPerMin = (durMin > 240 ? 9 : 14) * rutinaZoom;
  const margenIzq = 30, margenSup = 8, margenInf = 24;
  const anchoPx = Math.max(700, margenIzq + 24 + durMin * pxPerMin);
  const puestos = rutinaPuestos();
  const alto = margenSup + margenInf + puestos * 10;
  const x = t => margenIzq + ((t - inicio) / dur) * (anchoPx - margenIzq - 14);
  const y = p => margenSup + (puestos - p) * ((alto - margenSup - margenInf) / puestos);

  let grid = '';
  const pasoMs = (durMin > 240 ? 10 : 5) * 60 * 1000;
  const t0 = Math.ceil(inicio / pasoMs) * pasoMs;
  for (let t = t0; t <= fin; t += pasoMs) {
    const xx = x(t);
    grid += `<line x1="${xx.toFixed(1)}" y1="${margenSup}" x2="${xx.toFixed(1)}" y2="${(alto - margenInf).toFixed(1)}" stroke="var(--grid)" stroke-width="1"/>`;
    grid += `<text x="${xx.toFixed(1)}" y="${(alto - margenInf + 13).toFixed(1)}" font-size="9" fill="var(--muted)" text-anchor="middle">${new Date(t).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })}</text>`;
  }
  let ejey = '';
  const pasoEje = puestos > 40 ? 8 : 4;
  for (let p = 0; p <= puestos; p += pasoEje) {
    ejey += `<text x="${margenIzq - 5}" y="${(y(p) + 3).toFixed(1)}" font-size="9" fill="var(--muted)" text-anchor="end">${p}</text>`;
  }

  let filas = '';
  s.visitas.forEach((v, i) => {
    if (!v.puesto) return;
    // Sin dueño (comodín, RP=0 -- lo que DelPro cuenta como "sin identificar")
    // se pinta magenta en vez del color del rodeo (color exclusivo para esto,
    // no lo usa ningún rodeo ni ningún otro estado -- pedido del tambo,
    // 08/09/2026, porque violeta se perdía entre tanto rojo de "lejos del
    // objetivo"), para que se pueda distinguir a simple vista en el gráfico y
    // en la tira resumen de la sesión (ver rutinaTiraSVG), no solo al pasar
    // el mouse por el tooltip.
    const color = v.sin_duenio ? 'var(--sinid)' : v.color;
    // Titila (ver @keyframes rt-parpadeo) solo la sin identificar: con tanto
    // marcador rojo de "lejos del objetivo" en un gráfico denso, un violeta
    // quieto se pierde a simple vista -- el movimiento es lo que lo separa
    // del resto, no el color solo.
    const parpadeo = v.sin_duenio ? ' rt-parpadeo' : '';
    const xi = x(new Date(v.hora_id).getTime());
    const xf = v.hora_fin ? x(new Date(v.hora_fin).getTime()) : xi;
    const yy = y(v.puesto).toFixed(1);
    filas += `<line x1="${xi.toFixed(1)}" y1="${yy}" x2="${xf.toFixed(1)}" y2="${yy}" stroke="var(--violeta)" stroke-width="2.6" opacity=".65"/>`;
    filas += `<path class="rt-pt${parpadeo}" data-i="${i}" data-tipo="id" d="M ${xi.toFixed(1)},${(yy - 4).toFixed(1)} L ${(xi + 4).toFixed(1)},${yy} L ${xi.toFixed(1)},${(+yy + 4).toFixed(1)} L ${(xi - 4).toFixed(1)},${yy} Z" fill="${color}" style="cursor:pointer"/>`;
    if (v.hora_coloc) {
      const xc = x(new Date(v.hora_coloc).getTime());
      filas += `<rect class="rt-pt${parpadeo}" data-i="${i}" data-tipo="coloc" x="${(xc - 3.2).toFixed(1)}" y="${(+yy - 3.2).toFixed(1)}" width="6.4" height="6.4" fill="${color}"${v.cumple_90 || s.objetivo_prep_s == null ? '' : ' stroke="var(--critical)" stroke-width="1.6"'} style="cursor:pointer"/>`;
    }
    if (v.hora_fin) {
      filas += `<path class="rt-pt${parpadeo}" data-i="${i}" data-tipo="retiro" d="M ${(xf - 4.2).toFixed(1)},${(+yy + 3.4).toFixed(1)} L ${(xf + 4.2).toFixed(1)},${(+yy + 3.4).toFixed(1)} L ${xf.toFixed(1)},${(+yy - 4.4).toFixed(1)} Z" fill="${color}"${v.lerda ? ' stroke="var(--critical)" stroke-width="1.6"' : ''} style="cursor:pointer"/>`;
    }
  });
  // Ordeños sin NINGUNA lectura de collar (`s.sin_lectura`, ver
  // rutina.sql_sin_id): no tienen diamante de identificación (no hay hora de
  // ID), pero SÍ pueden tener colocación y/o retiro -- mismas formas que una
  // visita normal (cuadrado/triángulo) y la misma línea de "tiempo total"
  // entre las dos, todo en magenta en vez del color del rodeo. `data-hora`
  // directo en los atributos (no `data-i`): no hay índice de `s.visitas` al
  // que apuntar.
  (s.sin_lectura || []).forEach((r, j) => {
    if (!r.puesto) return;
    const yr = y(r.puesto).toFixed(1);
    const datos = `data-j="${j}" data-tipo="sinlectura" data-hora="${r.hora}"
      data-hora-coloc="${r.hora_coloc || ''}" data-hora-fin="${r.hora_fin || ''}" data-puesto="${r.puesto}"`;
    const xc = r.hora_coloc ? x(new Date(r.hora_coloc).getTime()) : null;
    const xf2 = r.hora_fin ? x(new Date(r.hora_fin).getTime()) : null;
    if (xc != null && xf2 != null) {
      filas += `<line x1="${xc.toFixed(1)}" y1="${yr}" x2="${xf2.toFixed(1)}" y2="${yr}" stroke="var(--violeta)" stroke-width="2.6" opacity=".65"/>`;
    } else if (xc != null || xf2 != null) {
      // Falta uno de los dos puntos reales -- una línea corta APROXIMADA
      // (punteada, para no confundirla con una medida real) usando la
      // duración típica de ESTA sesión (mediana de ordeños reales, ver
      // rutina._analizar_sesion) como estimación del extremo que falta.
      // Pedido del tambo (09/09/2026): mejor una referencia visual aunque
      // sea aproximada, que un punto suelto sin contexto de duración.
      const duracionTipicaMs = (s.mediana_ordeño_seg || 317) * 1000;
      const xEstimado = xc != null
        ? x(new Date(r.hora_coloc).getTime() + duracionTipicaMs)
        : x(new Date(r.hora_fin).getTime() - duracionTipicaMs);
      const [xa, xb] = xc != null ? [xc, xEstimado] : [xEstimado, xf2];
      filas += `<line x1="${xa.toFixed(1)}" y1="${yr}" x2="${xb.toFixed(1)}" y2="${yr}" stroke="var(--violeta)" stroke-width="2" opacity=".45" stroke-dasharray="2,2"/>`;
    }
    if (xc != null) {
      filas += `<rect class="rt-pt rt-parpadeo" ${datos} x="${(xc - 3.2).toFixed(1)}" y="${(+yr - 3.2).toFixed(1)}" width="6.4" height="6.4" fill="var(--sinid)" style="cursor:pointer"/>`;
    }
    if (xf2 != null) {
      filas += `<path class="rt-pt rt-parpadeo" ${datos} d="M ${(xf2 - 4.2).toFixed(1)},${(+yr + 3.4).toFixed(1)} L ${(xf2 + 4.2).toFixed(1)},${(+yr + 3.4).toFixed(1)} L ${xf2.toFixed(1)},${(+yr - 4.4).toFixed(1)} Z" fill="var(--sinid)" style="cursor:pointer"/>`;
    }
    if (xc == null && xf2 == null) {
      // Ni colocación ni retiro (raro, pero posible): último recurso, un
      // punto en la única hora que sí hay (CreationTime, vía r.hora).
      const xr = x(new Date(r.hora).getTime());
      filas += `<circle class="rt-pt rt-parpadeo" ${datos} cx="${xr.toFixed(1)}" cy="${yr}" r="4" fill="var(--sinid)" style="cursor:pointer"/>`;
    }
  });

  const leyendaGrupos = s.grupos.filter((g, i) => s.grupos.findIndex(g2 => g2.grupo === g.grupo) === i)
    .map(g => `<span><span class="pt" style="background:${g.color}"></span>${escHtml(g.nombre || 'Grupo ' + (g.grupo ?? '—'))}</span>`).join('');
  const haySinId = sinIdentificarDe(s).length > 0;

  cont.innerHTML = `
    <svg id="rutina-chart-svg" viewBox="0 0 ${anchoPx.toFixed(0)} ${alto.toFixed(0)}" width="${anchoPx.toFixed(0)}" height="${alto.toFixed(0)}" style="cursor:crosshair">
      ${grid}${ejey}${filas}
    </svg>
    <div class="rutina-leyenda">
      ${leyendaGrupos}
      ${haySinId ? '<span><span class="pt" style="background:var(--sinid)"></span>Sin identificar</span>' : ''}
      <span><span class="pt" style="background:var(--violeta);opacity:.6"></span>Tiempo total</span>
      <span>◆ Identificación</span><span>■ Colocación${s.objetivo_prep_s == null ? ' (sin objetivo cargado)' : ' (rojo = lejos del objetivo, antes o después)'}</span><span>▲ Retiro (rojo = lerda)</span>
    </div>`;
}

document.addEventListener('mousemove', (e) => {
  const tip = document.getElementById('rutina-tooltip');
  const el = e.target.closest && e.target.closest('.rt-pt');
  if (!el || !rutinaData) { tip.style.display = 'none'; return; }
  const s = rutinaData.sesiones[rutinaSesionIdx];
  const hora = iso => iso ? new Date(iso).toLocaleTimeString('es-AR') : '—';
  if (el.dataset.tipo === 'sinlectura') {
    // Sin índice de s.visitas: no hay tramo identificación→colocación que
    // PUNTUAR (no hay hora de ID desde la cual medirlo), pero la colocación
    // en sí puede existir igual -- es un sensor distinto de la máquina, no
    // depende de que el collar se haya leído (corregido 09/09/2026, DelPro
    // la muestra así: sin número de vaca, pero con ordeño).
    tip.innerHTML = `<b>Puesto ${el.dataset.puesto}</b> · <span style="color:var(--sinid);font-weight:700">SIN IDENTIFICAR</span> (no se leyó el collar)<br>
      Coloc. ${el.dataset.horaColoc ? hora(el.dataset.horaColoc) : '— (tampoco se registró)'}
      · Fin ${el.dataset.horaFin ? hora(el.dataset.horaFin) : '—'}<br>
      Sin hora de identificación no hay tramo que puntuar, aunque el ordeño sí ocurrió.`;
    tip.style.display = 'block';
    tip.style.left = (e.clientX + 14) + 'px';
    tip.style.top = (e.clientY + 14) + 'px';
    return;
  }
  const v = s.visitas[Number(el.dataset.i)];
  // El objetivo con el que el servidor puntuó esta sesión; null = el tambo no lo cargó y la colocación no se juzga.
  const objetivo = s.objetivo_prep_s;
  const prep = v.prep_seg == null ? '—'
    : `${v.prep_seg}s` + (objetivo == null ? '' : ` ${v.cumple_90 ? '✓' : `⚠ objetivo ~${objetivo}s`}`);
  // Puntaje 0-100 de ESTA colocación puntual (misma curva de crédito gradual
  // que arma el score de la sesión, ver rutina._credito_prep) — no es solo
  // cumple/no cumple: pasarse por poco todavía puntúa alto.
  const prepScoreTxt = v.prep_score == null || objetivo == null ? '' :
    ` · Puntaje colocación: <span style="color:${colorScore(v.prep_score)};font-weight:700">${v.prep_score}/100</span>`;
  const nomGrupo = (s.grupos.find(g => g.grupo === v.grupo) || {}).nombre
                   || 'Grupo ' + (v.grupo ?? '—');
  // Una vaca sin dueño no es "RP ?": es un ordeño real cuya leche no se le
  // acredita a nadie. Se dice con todas las letras, y se aclara si además la
  // hora de identificación es un respaldo — ahí el tramo hasta la leche no se
  // puede medir, y antes se mostraba como "0s ✓", o sea como una colocación
  // perfecta.
  const quien = v.sin_duenio
    ? `<span style="color:var(--critical)">SIN IDENTIFICAR</span>` + (v.sin_id ? ' (no se leyó el collar)' : ' (collar desconocido)')
    : `RP ${v.rp}`;
  tip.innerHTML = `<b>Puesto ${v.puesto}</b> · ${quien} · ${nomGrupo}<br>
    ID ${v.sin_id ? '—' : hora(v.hora_id)} · Coloc. ${hora(v.hora_coloc)} · Fin ${hora(v.hora_fin)}<br>
    Prep: ${v.sin_id ? 'no se puede medir sin la hora de identificación' : prep + prepScoreTxt}${v.lerda ? ' · <span style="color:var(--critical)">lerda</span>' : ''}`;
  tip.style.display = 'block';
  tip.style.left = (e.clientX + 14) + 'px';
  tip.style.top = (e.clientY + 14) + 'px';
});

document.getElementById('rutina-fecha').addEventListener('change', () => {
  rutinaSesionIdx = 0;
  cargarRutina(document.getElementById('rutina-fecha').value);
});
function moverDiaRutina(delta) {
  const inp = document.getElementById('rutina-fecha');
  const base = inp.value ? new Date(inp.value + 'T00:00:00') : new Date();
  base.setDate(base.getDate() + delta);
  rutinaSesionIdx = 0;
  cargarRutina(isoLocal(base));
}
document.getElementById('rutina-dia-ant').addEventListener('click', () => moverDiaRutina(-1));
document.getElementById('rutina-dia-sig').addEventListener('click', () => moverDiaRutina(1));

