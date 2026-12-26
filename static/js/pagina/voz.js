// --- Comandos de voz desde la web (mantener apretado para hablar) ----------
// Manda el MISMO WAV que la pantalla ESP32 a /api/iot/pantalla/voz y
// reproduce la confirmación hablada que vuelve. Qué se puede pedir depende
// de desde dónde se entra: desde la red del tambo, todo; desde internet,
// solo consultas y cancelar (lo decide el servidor, no esto -- ver
// voz_comandos.TIPOS_SEGUROS_REMOTO).
(function () {
  const btn = document.getElementById('btn-voz');
  const estado = document.getElementById('voz-estado');
  if (!btn) return;

  // El navegador SOLO da micrófono en contexto seguro (https o localhost).
  // Por la red del tambo se entra por http://IP:5310, así que ahí el botón
  // no puede funcionar: en vez de fallar al apretarlo, no se muestra y se
  // explica por qué.
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    estado.textContent = window.isSecureContext
      ? '🎤 sin micrófono disponible'
      : '🎤 requiere https (o abrir desde la PC del tambo)';
    estado.title = 'Los navegadores solo permiten usar el micrófono en sitios seguros.';
    return;
  }
  btn.hidden = false;

  const TASA_DESTINO = 16000;   // lo que espera el modelo de voz del servidor
  const MAX_SEGUNDOS = 10;      // corta solo: evita subir un audio enorme sin querer
  let ctx = null, stream = null, fuente = null, procesador = null;
  let trozos = [], grabando = false, tasaOrigen = 48000, cortePorTiempo = null;

  function decir(txt, color) {
    estado.textContent = txt;
    estado.style.color = color || '';
  }

  // Baja la tasa promediando bloques. Es más que suficiente para voz y hace
  // el archivo 3x más chico -- la PC del tambo anda justa de memoria.
  function remuestrear(muestras, origen, destino) {
    if (origen === destino) return muestras;
    const razon = origen / destino;
    const salida = new Float32Array(Math.floor(muestras.length / razon));
    for (let i = 0; i < salida.length; i++) {
      const desde = Math.floor(i * razon), hasta = Math.floor((i + 1) * razon);
      let suma = 0, n = 0;
      for (let j = desde; j < hasta && j < muestras.length; j++) { suma += muestras[j]; n++; }
      salida[i] = n ? suma / n : 0;
    }
    return salida;
  }

  // WAV PCM 16 bit mono armado acá. A propósito no se usa MediaRecorder:
  // devuelve webm/opus, y decodificar eso del lado del servidor pediría
  // ffmpeg -- justo el componente que Windows nos bloquea en esta PC.
  function armarWav(muestras) {
    const buf = new ArrayBuffer(44 + muestras.length * 2);
    const v = new DataView(buf);
    const txt = (pos, s) => { for (let i = 0; i < s.length; i++) v.setUint8(pos + i, s.charCodeAt(i)); };
    txt(0, 'RIFF'); v.setUint32(4, 36 + muestras.length * 2, true); txt(8, 'WAVEfmt ');
    v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, TASA_DESTINO, true); v.setUint32(28, TASA_DESTINO * 2, true);
    v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    txt(36, 'data'); v.setUint32(40, muestras.length * 2, true);
    for (let i = 0; i < muestras.length; i++) {
      const s = Math.max(-1, Math.min(1, muestras[i]));
      v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
    }
    return new Blob([buf], { type: 'audio/wav' });
  }

  async function arrancar() {
    if (grabando) return;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      decir('🎤 permiso denegado', 'var(--lac-danger)');
      return;
    }
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    tasaOrigen = ctx.sampleRate;
    fuente = ctx.createMediaStreamSource(stream);
    procesador = ctx.createScriptProcessor(4096, 1, 1);
    trozos = [];
    procesador.onaudioprocess = (ev) => {
      if (grabando) trozos.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
    };
    fuente.connect(procesador);
    procesador.connect(ctx.destination);
    grabando = true;
    btn.textContent = '🔴 Escuchando...';
    decir('hablá y soltá el botón', 'var(--lac-warn)');
    cortePorTiempo = setTimeout(frenar, MAX_SEGUNDOS * 1000);
  }

  async function frenar() {
    if (!grabando) return;
    grabando = false;
    clearTimeout(cortePorTiempo);
    btn.textContent = '🎤 Hablar';
    try { procesador.disconnect(); fuente.disconnect(); } catch (e) {}
    if (stream) stream.getTracks().forEach(t => t.stop());
    if (ctx) ctx.close();

    const total = trozos.reduce((n, t) => n + t.length, 0);
    if (total < tasaOrigen * 0.3) { decir('muy corto, probá de nuevo'); return; }
    const junto = new Float32Array(total);
    let pos = 0;
    for (const t of trozos) { junto.set(t, pos); pos += t.length; }
    const wav = armarWav(remuestrear(junto, tasaOrigen, TASA_DESTINO));

    decir('procesando...', 'var(--lac-warn)');
    btn.disabled = true;
    try {
      const r = await fetch('/api/iot/pantalla/voz', {
        method: 'POST', body: wav, headers: { 'Content-Type': 'audio/wav' },
      });
      if (r.status === 401) { decir('iniciá sesión de nuevo', 'var(--lac-danger)'); return; }
      if (!r.ok) {
        // 503 = el comando SÍ se ejecutó pero falló la síntesis de voz. El
        // servidor manda el texto igual: mostrarlo importa, si no el usuario
        // cree que no pasó nada mientras algo quedó pedido.
        let msg = 'error del servidor';
        try { const j = await r.json(); if (j.confirmacion) msg = j.confirmacion; } catch (e) {}
        decir(msg, 'var(--lac-danger)');
        return;
      }
      const audio = new Audio(URL.createObjectURL(await r.blob()));
      audio.play().catch(() => {});
      decir('listo', 'var(--lac-ok)');
      setTimeout(() => decir(''), 4000);
    } catch (e) {
      decir('no se pudo conectar', 'var(--lac-danger)');
    } finally {
      btn.disabled = false;
    }
  }

  // pointerdown/up cubre mouse y touch con un solo par de eventos.
  btn.addEventListener('pointerdown', (e) => { e.preventDefault(); arrancar(); });
  btn.addEventListener('pointerup', frenar);
  btn.addEventListener('pointercancel', frenar);
  btn.addEventListener('pointerleave', () => { if (grabando) frenar(); });
})();
