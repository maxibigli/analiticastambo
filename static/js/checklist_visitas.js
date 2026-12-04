// Cola de visitas a lugares con etiqueta. Va aparte de la del check-list: otra dirección y otra forma de carga.
// La usan /checklist/p/<código> y /checklist/, que mandan lo que haya quedado sin enviar.
window.colaVisitas = (() => {
  const CLAVE = 'checklist_visitas_v1';
  const leer = () => { try { return JSON.parse(localStorage.getItem(CLAVE) || '[]'); } catch (e) { return []; } };
  const escribir = cola => localStorage.setItem(CLAVE, JSON.stringify(cola));
  // De a una y releyendo: así no se pisa una visita que se encole mientras se está mandando otra.
  const quitar = id => escribir(leer().filter(c => c.datos.offline_id !== id));
  // En un celular compartido cada visita espera a quien la hizo, porque lo que se manda queda a nombre de la sesión
  // abierta. `usuario` es el de la pantalla. Las guardadas antes de anotar el autor salen como siempre.
  const rechazadas = new Set();   // el servidor dijo que la sesión abierta es de otra persona (pantalla que quedó abierta)
  const esDeOtro = (c, usuario) => !!c.datos.autor && (c.datos.autor !== usuario || rechazadas.has(c.datos.offline_id));

  async function enviar(carga) {
    const fd = new FormData();
    fd.append('datos', JSON.stringify(carga.datos));
    for (let i = 0; i < carga.fotos.length; i++) {
      fd.append('foto_' + i, await (await fetch(carga.fotos[i])).blob(), 'foto.jpg');
    }
    const r = await fetch('/api/checklist/visita', { method: 'POST', body: fd });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.id) {
      const e = new Error(j.error || ('Error ' + r.status));
      // Mal armada o demasiado grande: reintentar no la arregla. Con la sesión vencida (401), el servidor caído o
      // sin señal se guarda y se reintenta.
      e.definitivo = r.status === 400 || r.status === 413;
      e.sinSesion = r.status === 401;
      e.deOtro = r.status === 409 && !!j.de_otro;     // la sesión abierta ya es de otra persona
      if (e.deOtro) rechazadas.add(carga.datos.offline_id);
      throw e;
    }
    return j;
  }

  // false si no hay lugar en el celular para guardarla.
  function encolar(carga) {
    try { escribir([...leer(), carga]); return true; } catch (e) { return false; }
  }

  let enCurso = null;
  function vaciar(usuario) {
    enCurso = enCurso || (async () => {
      const errores = [];
      let enviadas = 0, sinSesion = false;
      for (const carga of leer()) {
        if (esDeOtro(carga, usuario)) continue;
        try {
          await enviar(carga);
          enviadas++;
          quitar(carga.datos.offline_id);
        } catch (e) {
          if (e.definitivo) { errores.push(e.message); quitar(carga.datos.offline_id); }
          if (e.sinSesion) sinSesion = true;
        }
      }
      return { enviadas, errores, sinSesion, quedan: leer().length };
    })().finally(() => { enCurso = null; });
    return enCurso;
  }

  // Cuántas puede mandar quien tiene la sesión, y cuántas quedan esperando a cada una de las demás personas.
  const pendientes = usuario => leer().filter(c => !esDeOtro(c, usuario)).length;
  const ajenas = usuario => leer().filter(c => esDeOtro(c, usuario))
    .reduce((m, c) => m.set(c.datos.autor, (m.get(c.datos.autor) || 0) + 1), new Map());

  return { enviar, encolar, vaciar, pendientes, ajenas };
})();
