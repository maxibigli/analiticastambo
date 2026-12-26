// --- Collares SenseHub x DelPro --------------------------------------------
// El endpoint resuelve la conciliación de identidad y el cruce de salud por
// separado, así que esta pantalla puede mostrar lo primero aunque el
// controlador no conteste o el índice de salud todavía se esté calculando.
async function cargarSenseHub() {
  const info = document.getElementById('sh-info');
  info.textContent = 'Consultando el controlador…';
  ['sh-resumen', 'sh-kpis', 'sh-tabla'].forEach(id => document.getElementById(id).innerHTML = '');
  try {
    const d = await pedirJSON('/api/sensehub/cruce?tambo=' + encodeURIComponent(tamboActual));
    pintarSenseHub(d);
  } catch (e) {
    info.innerHTML = `<div class="aviso err">${escHtml(e.message)}</div>`;
  }
}
document.getElementById('sh-aplicar').addEventListener('click', cargarSenseHub);

function pintarSenseHub(d) {
  const info = document.getElementById('sh-info');
  info.innerHTML = `Controlador <b>${escHtml(d.ip || '—')}</b> · `
    + `${fmt(d.animales_delpro)} animales en DelPro`
    + (d.animales_sensehub != null ? ` · ${fmt(d.animales_sensehub)} con collar` : '');

  // Sin padrón de collares no hay nada que conciliar: se dice qué falta y se
  // corta, en vez de mostrar tablas vacías que parecen un resultado.
  if (d.error_sensehub) {
    document.getElementById('sh-resumen').innerHTML =
      `<div class="aviso err"><b>No se pudo leer el controlador.</b> ${escHtml(d.error_sensehub)}
       <br>${escHtml(d.ayuda || '')}
       <br>Variables de entorno esperadas: <code>${escHtml(d.usuario_env)}</code> y
       <code>${escHtml(d.password_env)}</code>.</div>`;
    return;
  }

  const c = d.conciliacion || {};
  document.getElementById('sh-resumen').innerHTML = (d.resumen || []).map(l => {
    const clase = l.nivel === 'problema' ? 'err' : (l.nivel === 'ok' ? 'ok' : 'pend');
    const color = { err: 'var(--critical, #d03b3b)', ok: 'var(--ok, #1baf7a)', pend: '#c98500' }[clase];
    return `<div class="aviso" style="border-left:4px solid ${color};padding-left:10px;margin-bottom:6px">
      ${escHtml(l.texto)}</div>`;
  }).join('');

  const m = (d.cruce || {}).matriz;
  const tiles = [
    ['Emparejadas por RP', fmt(d.emparejadas)],
    ['Cobertura de los collares', c.cobertura_sensehub != null ? c.cobertura_sensehub + '%' : '—'],
    ['Solo con collar', fmt((c.solo_sensehub || []).length)],
    ['Solo en DelPro', fmt((c.solo_delpro || []).length)],
  ];
  if (m) tiles.push(
    ['Marca el collar', fmt(m.marcadas_sensehub)],
    ['Marca LactIA', fmt(m.marcadas_lactia)],
    ['Coinciden', `${fmt(m.ambos)}${m.solapamiento_pct != null ? ' (' + m.solapamiento_pct + '%)' : ''}`],
    ['Aporta solo el collar', fmt(m.solo_sensehub)]);
  document.getElementById('sh-kpis').innerHTML = tiles.map(([l, v]) =>
    `<div class="tile"><div class="label">${l}</div><div class="value">${v}</div></div>`).join('');

  if (d.salud_calculando) {
    document.getElementById('sh-tabla').innerHTML =
      '<div class="aviso">El índice de salud de LactIA se está calculando. '
      + 'Volvé a actualizar en un rato para ver el cruce.</div>';
    return;
  }
  const filas = d.filas || [];
  document.getElementById('sh-tabla').innerHTML = filas.length ? `
    <table><thead><tr>
      <th>RP</th><th>Rodeo (collar)</th><th>Rodeo (DelPro)</th>
      <th>Collar</th><th>Índice SH</th><th>LactIA</th><th>Score</th><th>Por qué</th>
    </tr></thead><tbody>${filas.map(f => `<tr>
      <td>${enlaceRP(f.rp) ?? escHtml(f.rp)}</td>
      <td>${escHtml(f.grupo_sensehub || '')}</td>
      <td>${escHtml(f.grupo_delpro || '')}</td>
      <td style="text-align:center">${f.sensehub_marca ? '⚠' : ''}</td>
      <td style="text-align:right">${f.sensehub_indice != null ? fmt(f.sensehub_indice) : ''}</td>
      <td style="text-align:center">${f.lactia_marca ? '⚠' : (f.lactia_evaluada ? '' : '·')}</td>
      <td style="text-align:right">${f.lactia_score != null ? fmt(f.lactia_score) : ''}</td>
      <td>${escHtml([...(f.sensehub_motivos || []), ...(f.lactia_motivos || [])].join(' · '))}</td>
    </tr>`).join('')}</tbody></table>
    <div class="aviso" style="margin-top:6px">Un punto en la columna LactIA significa que esa
      vaca no tiene ficha: no es que no la marcó, es que no la evaluó.</div>`
    : '<div class="aviso">Ningún sistema marcó vacas en este momento.</div>';
}

