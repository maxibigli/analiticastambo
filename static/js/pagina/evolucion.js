// ---------------------------------------------------------------------------
// Evolución de la rutina de ordeño a lo largo del año: una muestra semanal de
// cada uno de los 6 parámetros + el score general. Se completa de a poco en
// segundo plano (52 días pesados no se pueden calcular todos de una vez).
// ---------------------------------------------------------------------------
let chartEvolucion = null, evolucionTimer = null;
const EVOLUCION_SERIES = [
  { clave: 'score', label: 'Calidad de Rutina', ancho: 3 },
  { clave: 'prep_90s', label: 'Colocación a tiempo' },
  { clave: 'lerdas', label: 'Sin vacas lerdas' },
  { clave: 'entre_grupos', label: 'Sin tiempos muertos entre grupos' },
  { clave: 'manejo_corral', label: 'Manejo de corral' },
  { clave: 'mezcla_rodeos', label: 'Sin mezcla de rodeos' },
  { clave: 'ocupacion', label: 'Ocupación / tiempo vacío' },
  { clave: 'identificacion', label: 'Vacas identificadas' },
];

const EVOLUCION_PX_POR_PUNTO = 26;   // ancho por punto para poder desplazarse y ver el detalle

async function cargarEvolucion() {
  clearTimeout(evolucionTimer);
  const info = document.getElementById('evolucion-info');
  const desde = document.getElementById('evolucion-desde').value;
  const hasta = document.getElementById('evolucion-hasta').value;
  try {
    let url = '/api/rutina/evolucion?tambo=' + encodeURIComponent(tamboActual) + paramsRutinaConfig();
    if (desde) url += '&desde=' + encodeURIComponent(desde);
    if (hasta) url += '&hasta=' + encodeURIComponent(hasta);
    const d = await pedirJSON(url);
    if (d.desde && !document.getElementById('evolucion-desde').value) document.getElementById('evolucion-desde').value = d.desde;
    if (d.hasta && !document.getElementById('evolucion-hasta').value) document.getElementById('evolucion-hasta').value = d.hasta;

    const labels = d.puntos.map(p => new Date(p.fecha + 'T00:00:00')
      .toLocaleDateString('es-AR', { day: '2-digit', month: 'short', year: '2-digit' }));
    // Una serie que viene entera en null es un componente que ESTA sala no
    // puntúa (la rotativa no registra curva de flujo; una convencional sin
    // objetivo cargado no puntúa entrada→leche). Se saca en vez de dibujar una
    // leyenda vacía. Antes esto era un `if` contra "convencional" y la clave
    // "ocupacion", y quedó mal cuando esa sala pasó a medir el tiempo vacío
    // entre mangadas: escondía una serie que sí tenía datos.
    const series = EVOLUCION_SERIES.filter(s =>
      d.puntos.some(p => p[s.clave] != null));
    const datasets = series.map((s, k) => ({
      label: s.label, data: d.puntos.map(p => p[s.clave]),
      borderColor: SERIES[k % 8], backgroundColor: SERIES[k % 8],
      borderWidth: s.ancho || 1.6, pointRadius: d.total_puntos > 90 ? 0 : 3, tension: .25,
    }));
    const ancho = Math.max(700, d.total_puntos * EVOLUCION_PX_POR_PUNTO);
    document.getElementById('evolucion-chart-wrap').style.width = ancho + 'px';
    chartEvolucion = dibujar('chart-evolucion', chartEvolucion, {
      type: 'line', data: { labels, datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: true, labels: { boxWidth: 12, boxHeight: 12 } } },
        scales: {
          x: { grid: { display: false }, border: { color: css('--baseline') } },
          y: { min: 0, max: 100, grid: { color: css('--grid') }, border: { display: false } },
        },
      },
    });
    const rango = d.intervalo_dias === 1 ? 'día por día' : `cada ${d.intervalo_dias} días`;
    const avisoIncompletos = d.dias_incompletos && d.dias_incompletos.length
      ? ` ⚠ ${d.dias_incompletos.length} día(s) con muchísimo movimiento pueden estar incompletos (${d.dias_incompletos.slice(0, 5).join(', ')}${d.dias_incompletos.length > 5 ? '…' : ''}).`
      : '';
    info.textContent = (d.listas < d.total_puntos
      ? `Procesando historial: ${d.listas}/${d.total_puntos} fechas listas (${rango})… (esto tarda porque el SQL de esta PC es lento)`
      : `${d.puntos.length} de ${d.total_puntos} fechas con datos (${rango}).`) + avisoIncompletos
      + (d.aviso_rodeos ? ' ⚠ ' + d.aviso_rodeos : '');
    pintarRendimiento(d.sesiones || []);
    pintarRendimientoLinea(d.puntos || []);
    if (d.calculando) evolucionTimer = setTimeout(cargarEvolucion, 5000);
  } catch (e) {
    info.textContent = e.message || 'Error al cargar la evolución.';
    if (e.calentando) evolucionTimer = setTimeout(cargarEvolucion, 4000);
  }
}
document.getElementById('evolucion-aplicar').addEventListener('click', cargarEvolucion);

let chartRendimiento = null;

function pintarRendimiento(sesiones) {
  const info = document.getElementById('rendimiento-info');
  const validas = sesiones.filter(s => s.vacas_por_hora != null);
  chartRendimiento = dibujar('chart-rendimiento', chartRendimiento, {
    type: 'scatter',
    data: { datasets: [{
      label: 'Sesión', data: validas.map(s => ({ x: s.score, y: s.vacas_por_hora })),
      backgroundColor: css('--accent'), pointRadius: 5,
    }] },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (ctx) => {
          const s = validas[ctx.dataIndex];
          return `${s.fecha} ${s.inicio.slice(11, 16)} · score ${textoScore(s.score)} · ${s.vacas_por_hora} vacas/h (${s.vacas} vacas)`;
        } } },
      },
      scales: {
        x: { title: { display: true, text: 'Calidad de Rutina (%)' }, min: 0, max: 100,
             grid: { color: css('--grid') }, border: { color: css('--baseline') } },
        y: { title: { display: true, text: 'Vacas/hora' }, grid: { color: css('--grid') }, border: { display: false } },
      },
    },
  });
  if (!validas.length) { info.textContent = 'Sin sesiones con datos suficientes en este rango.'; return; }
  // Correlación simple para dar una pista rápida de la relación (no reemplaza mirar el gráfico).
  const xs = validas.map(s => s.score), ys = validas.map(s => s.vacas_por_hora);
  const n = xs.length, mx = xs.reduce((a, b) => a + b, 0) / n, my = ys.reduce((a, b) => a + b, 0) / n;
  const cov = xs.reduce((a, x, i) => a + (x - mx) * (ys[i] - my), 0);
  const sx = Math.sqrt(xs.reduce((a, x) => a + (x - mx) ** 2, 0)), sy = Math.sqrt(ys.reduce((a, y) => a + (y - my) ** 2, 0));
  const r = (sx && sy) ? cov / (sx * sy) : null;
  info.textContent = `${n} sesión(es) con datos.` + (r != null ? ` Correlación score↔vacas/hora: r=${r.toFixed(2)}.` : '');
}

let chartRendimientoLinea = null;

function pintarRendimientoLinea(puntos) {
  const validas = puntos.filter(p => p.vacas_por_hora != null)
    .slice().sort((a, b) => a.fecha.localeCompare(b.fecha));
  const etiquetas = validas.map(p => p.fecha);
  const ancho = Math.max(700, validas.length * EVOLUCION_PX_POR_PUNTO);
  document.getElementById('rendimiento-linea-wrap').style.width = ancho + 'px';
  chartRendimientoLinea = dibujar('chart-rendimiento-linea', chartRendimientoLinea, {
    type: 'line',
    data: {
      labels: etiquetas,
      datasets: [
        { label: 'Calidad de Rutina (%)', data: validas.map(s => s.score), yAxisID: 'y',
          borderColor: css('--accent'), backgroundColor: css('--accent'), pointRadius: 3, tension: .25 },
        { label: 'Vacas/hora', data: validas.map(s => s.vacas_por_hora), yAxisID: 'y2',
          borderColor: css('--warning'), backgroundColor: css('--warning'), pointRadius: 3, tension: .25 },
        { label: 'Retiradas forzadas', data: validas.map(s => s.retiradas_forzadas), yAxisID: 'y3',
          borderColor: css('--critical'), backgroundColor: css('--critical'), pointRadius: 3, tension: .25 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: true, labels: { boxWidth: 12, boxHeight: 12 } } },
      scales: {
        x: { grid: { display: false }, border: { color: css('--baseline') } },
        y: { position: 'left', min: 0, max: 100, title: { display: true, text: 'Calidad de Rutina (%)' },
             grid: { color: css('--grid') }, border: { display: false } },
        y2: { position: 'right', min: 0, max: 500, title: { display: true, text: 'Vacas/hora' },
              grid: { display: false }, border: { display: false } },
        y3: { position: 'right', min: 0, title: { display: true, text: 'Retiradas forzadas' },
              grid: { display: false }, border: { display: false } },
      },
    },
  });
}

// Selector rápido de mes completo: llena Desde/Hasta con el 1º y el último día
// del mes elegido. Un mes (~30 días) ya cae dentro del tope de puntos de
// /api/rutina/evolucion, así que el resultado es SIEMPRE día por día.
(function inicializarSelectorMes() {
  const selMes = document.getElementById('evolucion-mes');
  const selAnio = document.getElementById('evolucion-anio');
  const MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio',
                 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];
  const hoy = new Date();
  selMes.innerHTML = MESES.map((m, i) =>
    `<option value="${i + 1}"${i === hoy.getMonth() ? ' selected' : ''}>${m}</option>`).join('');
  const anioActual = hoy.getFullYear();
  const anios = [];
  for (let a = anioActual; a >= anioActual - 4; a--) anios.push(a);
  selAnio.innerHTML = anios.map(a => `<option value="${a}"${a === anioActual ? ' selected' : ''}>${a}</option>`).join('');
})();

function ultimoDiaMes(anio, mes) {
  return isoLocal(new Date(anio, mes, 0));  // día 0 del mes siguiente = último día de este
}

document.getElementById('evolucion-ver-mes').addEventListener('click', () => {
  const anio = Number(document.getElementById('evolucion-anio').value);
  const mes = Number(document.getElementById('evolucion-mes').value);
  document.getElementById('evolucion-desde').value = `${anio}-${String(mes).padStart(2, '0')}-01`;
  document.getElementById('evolucion-hasta').value = ultimoDiaMes(anio, mes);
  cargarEvolucion();
});

document.getElementById('evolucion-info').textContent =
  'Elegí un rango de fechas o un mes y presioná "Aplicar" / "Ver mes completo" para calcularlo.';

