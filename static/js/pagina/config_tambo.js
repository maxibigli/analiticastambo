// ---------------------------------------------------------------------------
// "⚙ Configuración": conexión, hardware y proveedores del tambo activo.
// Consolida en una sola pantalla lo que antes estaba repartido (tambos.py,
// sala_convencional.json, proveedores/__init__.py) — ver configuracion_tambo.py.
// ---------------------------------------------------------------------------
function _llenarSelect(id, opciones, valorActual) {
  const sel = document.getElementById(id);
  sel.innerHTML = opciones.map(o =>
    `<option value="${o.id}"${o.id === valorActual ? ' selected' : ''}>${o.label}</option>`).join('');
}

// --- Precio de la leche (OCLA) y dólar (DolarHoy): "Buscar" trae el valor y lo muestra; NO lo guarda -------------
// El texto de origen ("OCLA SEP/2026") se guarda junto al valor para poder decir después de dónde salió; si la
// persona vuelve a escribir el número a mano, el origen se borra (ya no es verdad).
let cotizOrigen = { leche: '', dolar: '' };
function cotizInfo(cual, html, nivel) {
  const e = document.getElementById(cual === 'leche' ? 'cfg-leche-info' : 'cfg-dolar-info');
  e.innerHTML = html || '';
  e.style.color = nivel === 'error' ? 'var(--critical)' : nivel === 'aviso' ? 'var(--warning)' : '';
}
const cotizNum = v => Number(v).toLocaleString('es-AR', { useGrouping: false, maximumFractionDigits: 2 });
async function cotizBuscar(cual) {
  const esLeche = cual === 'leche';
  const boton = document.getElementById(esLeche ? 'cfg-buscar-leche' : 'cfg-buscar-dolar');
  const campo = document.getElementById(esLeche ? 'cfg-precio-leche' : 'cfg-tipo-cambio');
  const url = esLeche ? '/api/cotizaciones/leche'
    : '/api/cotizaciones/dolar?tipo=' + encodeURIComponent(document.getElementById('cfg-dolar-tipo').value);
  boton.disabled = true;
  cotizInfo(cual, esLeche ? 'Buscando en OCLA…' : 'Buscando en DolarHoy…');
  try {
    const r = await pedirJSON(url);
    campo.value = cotizNum(r.valor);
    cotizOrigen[cual] = r.origen || '';
    const fuente = esLeche
      ? `${escHtml(r.fuente)}, período ${escHtml(r.etiqueta)}`
      : `${escHtml(r.fuente)}, ${escHtml(r.tipo_rotulo)}${r.actualizado ? ', actualizado ' + escHtml(r.actualizado) : ''}`;
    cotizInfo(cual, `<b>${cotizNum(r.valor)}</b>, ${fuente}. <b>Falta guardar.</b>` +
      (r.aviso ? `<br><span style="color:var(--warning)">${escHtml(r.aviso)}</span>` : ''));
  } catch (e) {
    cotizInfo(cual, escHtml(e.message), 'error');
  } finally {
    boton.disabled = false;
  }
}
document.getElementById('cfg-buscar-leche').addEventListener('click', () => cotizBuscar('leche'));
document.getElementById('cfg-buscar-dolar').addEventListener('click', () => cotizBuscar('dolar'));
document.getElementById('cfg-precio-leche').addEventListener('input', () => { cotizOrigen.leche = ''; cotizInfo('leche', ''); });
document.getElementById('cfg-tipo-cambio').addEventListener('input', () => { cotizOrigen.dolar = ''; cotizInfo('dolar', ''); });

// --- MixerOne de este tambo: usuario, contraseña y cuál de los establecimientos de la cuenta es ----------------------
let alimentacionPorDefecto = '';      // el sistema de este tambo si no se elige ninguno (lo dice el servidor)
let mixeroneUsuarioGuardado = '';
let mixeronePreciosEnUso = '';        // lo que rige hoy: se manda solo si se cambia, para no fijar lo que nadie eligió
function mostrarMixerOne() {
  const sistema = document.getElementById('cfg-sistema-alimentacion').value || alimentacionPorDefecto;
  document.getElementById('cfg-mixerone').hidden = sistema !== 'mixerone';
}
function pintarMixerOne(cfg) {
  alimentacionPorDefecto = cfg.sistema_alimentacion_por_defecto || '';
  mixeroneUsuarioGuardado = cfg.mixerone_usuario || '';
  document.getElementById('cfg-mixerone-usuario').value = mixeroneUsuarioGuardado;
  document.getElementById('cfg-mixerone-contrasena').value = '';
  document.getElementById('cfg-mixerone-contrasena').placeholder = cfg.mixerone_contrasena_configurada ? '(sin cambios)' : '';
  document.getElementById('cfg-mixerone-cliente').value = cfg.mixerone_cliente || '';
  mixeronePreciosEnUso = cfg.precios_mixerone_en_uso || 'no';
  document.getElementById('cfg-mixerone-precios').value = mixeronePreciosEnUso;
  document.getElementById('config-mixerone-lista').innerHTML = '';
  const nota = [];
  if (cfg.mixerone_cuenta === 'tambo') {
    nota.push(cfg.mixerone_usuario && cfg.mixerone_contrasena_configurada
      ? 'Este tambo usa la cuenta cargada acá: dejá la contraseña vacía para conservarla.'
      : '<b>La cuenta de este tambo está incompleta</b>: cargá usuario y contraseña y guardá.');
  } else if (cfg.mixerone_cuenta === 'entorno') {
    nota.push('Hoy usa la cuenta del servidor (<code>MIXERONE_USUARIO</code>). Lo que cargues acá manda sobre esa.');
  } else {
    nota.push('<b>Falta la cuenta de MixerOne</b>: cargá usuario y contraseña y guardá.');
  }
  if (!cfg.mixerone_cliente) {
    nota.push(cfg.mixerone_cliente_variable
      ? `Tambo en uso: <b>${escHtml(cfg.mixerone_cliente_variable)}</b> (variable <code>MIXERONE_CLIENTE_${escHtml(tamboActual.toUpperCase())}</code> del servidor).`
      : '<b>Falta elegir el tambo de MixerOne</b>: sin eso no se piden datos del mixer.');
  }
  nota.push('La contraseña queda guardada en este servidor (fuera de git) y no se vuelve a mostrar. '
    + 'Para volver a la cuenta del servidor, borrá el usuario y guardá.');
  document.getElementById('config-mixerone-nota').innerHTML = nota.join(' ');
  mostrarMixerOne();
}

// --- El caudalímetro de este tambo (Milky / CICLA): usuario y contraseña -----------------------------------------------
function mostrarMilky() {
  const origen = document.getElementById('cfg-caudalimetro').value;
  document.getElementById('cfg-milky').hidden = origen !== 'cicla';
  document.getElementById('cfg-planilla-tambo').hidden = origen !== 'planilla';
  document.getElementById('cfg-probar-caudalimetro-cont').hidden = !['cicla', 'delpro'].includes(origen);
}
function pintarMilky(cfg) {
  document.getElementById('cfg-milky-usuario').value = cfg.milky_usuario || '';
  document.getElementById('cfg-milky-contrasena').value = '';
  document.getElementById('cfg-milky-contrasena').placeholder = cfg.milky_contrasena_configurada ? '(sin cambios)' : '';
  const nota = [];
  if (cfg.milky_cuenta === 'tambo') {
    nota.push(cfg.milky_usuario && cfg.milky_contrasena_configurada
      ? 'Este tambo usa la cuenta cargada acá: dejá la contraseña vacía para conservarla.'
      : '<b>La cuenta de este tambo está incompleta</b>: cargá usuario y contraseña y guardá.');
  } else if (cfg.milky_cuenta === 'entorno') {
    nota.push('Hoy usa la cuenta del servidor (<code>MILKY_USUARIO</code>). Lo que cargues acá manda sobre esa.');
  } else {
    nota.push('<b>Falta la cuenta del caudalímetro</b>: cargá usuario y contraseña y guardá.');
  }
  nota.push('Es la cuenta de Milky (Controllac). La contraseña queda guardada en este servidor (fuera de git) y no se vuelve '
    + 'a mostrar. Para volver a la cuenta del servidor, borrá el usuario y guardá.');
  document.getElementById('config-milky-nota').innerHTML = nota.join(' ');
  mostrarMilky();
}

// --- La Serenísima de este tambo: usuario, contraseña y su número allá ------------------------------------------------
function mostrarLaser() {
  const usina = document.getElementById('cfg-usina-lactea').value;
  document.getElementById('cfg-laser').hidden = usina !== 'la_serenisima';
  document.getElementById('cfg-planilla-usina').hidden = usina !== 'planilla';
}
function pintarLaser(cfg) {
  document.getElementById('cfg-laser-usuario').value = cfg.laser_usuario || '';
  document.getElementById('cfg-laser-contrasena').value = '';
  document.getElementById('cfg-laser-contrasena').placeholder = cfg.laser_contrasena_configurada ? '(sin cambios)' : '';
  const numero = document.getElementById('cfg-laser-tambo');
  numero.value = cfg.laser_tambo || '';
  numero.placeholder = cfg.laser_tambo_conocido || '(sin cargar)';
  const nota = [];
  if (cfg.laser_cuenta === 'tambo') {
    nota.push(cfg.laser_usuario && cfg.laser_contrasena_configurada
      ? 'Este tambo usa la cuenta cargada acá: dejá la contraseña vacía para conservarla.'
      : '<b>La cuenta de este tambo está incompleta</b>: cargá usuario y contraseña y guardá.');
  } else if (cfg.laser_cuenta === 'entorno') {
    nota.push('Hoy usa la cuenta del servidor (<code>LASER_USUARIO</code>). Lo que cargues acá manda sobre esa.');
  } else {
    nota.push('<b>Falta la cuenta de La Serenísima</b>: cargá usuario y contraseña y guardá.');
  }
  if (!cfg.laser_tambo) {
    nota.push(cfg.laser_tambo_conocido
      ? `Se usa el tambo <b>${escHtml(cfg.laser_tambo_conocido)}</b>.`
      : '<b>Falta el número de tambo</b>: sin eso no se piden datos.');
  }
  nota.push('Después de guardar, mirá en la página «Entrega de Leche» que las entregas sean las de este tambo. La contraseña queda '
    + 'guardada en este servidor (fuera de git) y no se vuelve a mostrar. Para volver a la cuenta del servidor, borrá el '
    + 'usuario y guardá.');
  document.getElementById('config-laser-nota').innerHTML = nota.join(' ');
  mostrarLaser();
}

// Un tambo agregado no tiene nada declarado en el código a donde caer: los textos de la conexión lo dicen.
function pintarAyudaConexion(d) {
  document.querySelectorAll('#config-general-card [data-fabrica]').forEach(e => { e.hidden = !!d.agregado; });
  document.querySelectorAll('#config-general-card [data-agregado]').forEach(e => { e.hidden = !d.agregado; });
  document.getElementById('cfg-base').placeholder = d.agregado ? 'DDM' : '(la de siempre)';
  document.getElementById('cfg-nombre').placeholder = tambosInfo[tamboActual]?.nombre || '';   // vacío = queda este
  if (d.agregado && !d.config.contrasena_configurada) {
    document.getElementById('config-contrasena-nota').textContent = 'Sin contraseña guardada.';
  }
}

async function cargarConfiguracion() {
  const estado = document.getElementById('config-estado');
  estado.textContent = 'Cargando…';
  pintarBajaDelTambo();
  try {
    const d = await pedirJSON('/api/configuracion?tambo=' + encodeURIComponent(tamboActual));
    const cfg = d.config, cat = d.catalogos;
    document.getElementById('cfg-nombre').value = cfg.nombre || '';
    document.getElementById('cfg-ip').value = cfg.ip || '';
    document.getElementById('cfg-puerto').value = cfg.puerto || '';
    document.getElementById('cfg-usuario').value = cfg.usuario || '';
    document.getElementById('cfg-base').value = cfg.base_datos || '';
    document.getElementById('cfg-bases-lista').innerHTML = '';
    document.getElementById('cfg-contrasena').value = '';
    document.getElementById('config-contrasena-nota').textContent = cfg.contrasena_configurada
      ? 'Ya hay una contraseña guardada: dejá el campo vacío para conservarla.'
      : 'Sin contraseña guardada (se usa la del servidor, si hay).';
    pintarAyudaConexion(d);
    document.getElementById('cfg-tiene-bcs').checked = !!cfg.tiene_bcs;
    document.getElementById('cfg-tiene-podal').checked = !!cfg.tiene_podal;
    _llenarSelect('cfg-sistema-actividad', cat.sistema_actividad, cfg.sistema_actividad);
    _llenarSelect('cfg-caudalimetro', cat.caudalimetro, cfg.caudalimetro);
    _llenarSelect('cfg-usina-lactea', cat.usina_lactea, cfg.usina_lactea);
    pintarMilky(cfg);
    pintarLaser(cfg);
    // Estos dos aceptan "sin override" (cfg.sistema_alimentacion/sala === null,
    // cae al defecto de código) — se agrega una opción explícita para eso, en
    // vez de tildar el primero de la lista y sugerir un valor que no se guardó.
    const SIN_OVERRIDE = { id: '', label: 'El de siempre' };
    _llenarSelect('cfg-sistema-alimentacion', [SIN_OVERRIDE, ...cat.sistema_alimentacion],
                  cfg.sistema_alimentacion || '');
    pintarMixerOne(cfg);
    _llenarSelect('cfg-solidos-fuente', cat.solidos_fuente, cfg.solidos_fuente || 'control');
    for (const campo of ['grasa', 'proteina', 'lactosa']) {
      const v = cfg['solidos_' + campo];
      document.getElementById('cfg-solidos-' + campo).value = v == null ? '' : String(v).replace('.', ',');
    }
    _llenarSelect('cfg-sala', [SIN_OVERRIDE, ...cat.sala], cfg.sala || '');
    document.getElementById('cfg-precio-leche').value = cfg.precio_leche == null ? '' : String(cfg.precio_leche).replace('.', ',');
    document.getElementById('cfg-tipo-cambio').value = cfg.tipo_cambio == null ? '' : String(cfg.tipo_cambio).replace('.', ',');
    cotizOrigen = { leche: cfg.precio_leche_origen || '', dolar: cfg.tipo_cambio_origen || '' };
    cotizInfo('leche', cotizOrigen.leche ? 'Traído de: ' + cotizOrigen.leche : '');
    cotizInfo('dolar', cotizOrigen.dolar ? 'Traído de: ' + cotizOrigen.dolar : '');
    document.getElementById('cfg-personas').value = cfg.personas || '';
    document.getElementById('cfg-arreo').value = cfg.arreo_min ?? '';
    document.getElementById('cfg-ordenos-dia').value = cfg.ordenos_dia ?? '';
    const horaDelpro = cfg.hora_cambio_dia_delpro;
    document.getElementById('cfg-hora-cambio-dia').value = cfg.hora_cambio_dia ?? '';
    document.getElementById('cfg-hora-cambio-dia').placeholder = horaDelpro ?? '';
    document.getElementById('cfg-hora-delpro').textContent = horaDelpro == null
      ? 'Todavía no hay una hora leída de DelPro: vacía, el día empieza a las 0 h.' : `En DelPro el día empieza a las ${Number(horaDelpro)} h.`;
    document.getElementById('cfg-top-atencion').value = cfg.top_atencion ?? '';
    document.getElementById('cfg-ruta-toros').value = cfg.ruta_toros || '';
    document.getElementById('cfg-ruta-precios').value = cfg.ruta_precios || '';
    pintarEstadoArchivos(d);
    // Lo que decide de dónde salen los datos (base, cuentas, planillas) lo cambia solo el superadministrador.
    const bloqueados = d.campos_bloqueados || [];
    document.querySelectorAll('#config-general-card [data-origen]').forEach(e => { e.disabled = bloqueados.includes(e.dataset.origen); });
    document.getElementById('config-bloqueo-nota').hidden = !bloqueados.length;
    for (const sector of ['caudalimetro', 'usina']) {
      document.getElementById('cfg-probar-' + sector).disabled = bloqueados.length > 0;
      document.getElementById('cfg-prueba-' + sector).textContent = '';
    }

    await _actualizarPuestosConfig(cfg.sala_efectiva === 'convencional');
    cargarCalificacion();
    cargarOrdenoVivo();
    cargarConfigTablero();
    cargarConfigChecklist();
    cargarLugares();
    cargarTambosAdmin();
    cargarUsuarios();
    cargarParametros();
    cargarMetas();
    cargarWhatsappIa();
    window.cargarDevolucionConfig?.();
    window.cargarIaConfig?.();
    window.cargarIaEquipo?.();
    cargarConfigCamaras();
    if (VE_INSTALACION) {      // lo de la instalación: el servidor no se lo contesta a quien no ve todos los tambos
      cargarConfigChecklistResumen();
      cargarCanalesAlertas();
      cargarHorarioAlertas();
      cargarVigilat();
      cargarPantallaTactil();
      cargarVpn();
      cargarConexionIot();
      cargarCanalesGateway();
      cargarMapaModbus();
      cargarOrigenes();
      cargarSensoresConfig();
      cargarAnalogicas(true);
      cargarVumetrosConfig();
      cargarLavadoAuto();
    }
    if (ES_SUPERADMIN) cargarConfigTv();
    estado.textContent = '';
  } catch (e) {
    estado.textContent = 'Error: ' + e.message;
  }
}

