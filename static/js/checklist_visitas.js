// Cola de visitas a lugares con etiqueta. Va aparte de la del check-list: otra dirección y otra forma de carga.
// La usan /checklist/p/<código> y /checklist/, que mandan lo que haya quedado sin enviar.
window.colaVisitas = (() => {
  const CLAVE = 'checklist_visitas_v1';
  const leer = () => { try { return JSON.parse(localStorage.getItem(CLAVE) || '[]'); } catch (e) { return []; } };
  const escribir = cola => localStorage.setItem(CLAVE, JSON.stringify(cola));
  // De a una y releyendo: así no se pisa una visita que se encole mientras se está mandando otra.
  const quitar = id => escribir(leer().filter(c => c.datos.offline_id !== id));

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
      throw e;
    }
    return j;
  }

  // false si no hay lugar en el celular para guardarla.
  function encolar(carga) {
    try { escribir([...leer(), carga]); return true; } catch (e) { return false; }
  }

  let enCurso = null;
  function vaciar() {
    enCurso = enCurso || (async () => {
      const errores = [];
      let enviadas = 0, sinSesion = false;
      for (const carga of leer()) {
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

  return { enviar, encolar, vaciar, pendientes: () => leer().length };
})();
