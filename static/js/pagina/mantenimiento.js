// --- Mantenimiento preventivo del equipo de ordeño ---------------------------
function mantenimientoItemsHTML(columns, rows) {
  const idx = Object.fromEntries((columns || []).map((c, i) => [c, i]));
  return `<div class="mant-lista">` + rows.map(f => {
    const limite = f[idx.limite], acumulado = f[idx.acumulado];
    const pct = (limite > 0) ? Math.min(100 * acumulado / limite, 999) : null;
    const alarma = f[idx.alarma] === 1;
    const critico = alarma || (pct != null && pct >= 100);
    const ambar = !critico && pct != null && pct >= 85;
    const clNivel = critico ? 'critico' : (ambar ? 'ambar' : '');
    const dato = pct != null
      ? `${fmt(acumulado)} / ${fmt(limite)} ${f[idx.unidad] || ''} (${pct.toFixed(0)}%)`
      : `${fmt(acumulado)} ${f[idx.unidad] || ''}`;
    return `<div class="mant-item${critico ? ' critico' : ''}">
      <div class="mant-cab">
        <span class="nombre">${critico ? '⚠ ' : ''}${f[idx.nombre]}${f[idx.tipo] ? ` <span class="aviso">(${f[idx.tipo]})</span>` : ''}</span>
        <span class="dato ${clNivel}">${dato}</span>
      </div>
      ${pct != null ? `<div class="mant-barra"><div class="${clNivel}" style="width:${Math.min(pct, 100)}%"></div></div>` : ''}
      ${f[idx.desde] ? `<div class="aviso" style="margin-top:4px">Desde: ${f[idx.desde]}</div>` : ''}
    </div>`;
  }).join('') + `</div>`;
}

function pintarMantenimiento(data) {
  const cont = document.getElementById('mantenimiento-cuerpo');
  if (!cont) return;
  const filas = data.rows || [];
  cont.innerHTML = filas.length ? mantenimientoItemsHTML(data.columns, filas)
    : `<div class="mant-vacio">Sin contadores de mantenimiento cargados en DelPro.</div>`;
}

async function cargarMantenimiento() {
  const cont = document.getElementById('mantenimiento-cuerpo');
  try {
    const d = await pedirJSON('/api/mantenimiento?tambo=' + encodeURIComponent(tamboActual));
    pintarMantenimiento(d);
  } catch (e) {
    if (cont) cont.innerHTML = `<div class="mant-vacio">Error: ${e.message}</div>`;
  }
}
document.getElementById('mantenimiento-refrescar').addEventListener('click', cargarMantenimiento);

