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

let evolucionDatos = null;
let evolucionSel = null;      // componentes tildados; null = todavía no se eligió: los dos de promedio más bajo
const EVOLUCION_INICIO = 'Elegí un período y tocá «Aplicar», o un mes y «Ver mes completo».';

const diaEvolucion = iso => opDia(iso).replace('-', '/');

function pintarEvolucion() {
  const puntos = evolucionDatos.puntos;
  // Una serie toda en null es un componente que ESTA sala no puntúa: se saca, en vez de dibujar una leyenda vacía.
  const series = EVOLUCION_SERIES.map((s, k) => {
    const v = puntos.map(p => p[s.clave]).filter(x => x != null);
    return { ...s, k, prom: v.length ? v.reduce((a, b) => a + b, 0) / v.length : null };
  }).filter(s => s.prom != null);
  const componentes = series.filter(s => s.clave !== 'score');
  const vistos = evolucionSel || new Set(componentes.slice().sort((a, b) => a.prom - b.prom).slice(0, 2).map(s => s.clave));
  document.getElementById('evolucion-chips').innerHTML = componentes.map(s => `
    <label>
      <input type="checkbox" data-evo="${s.clave}"${vistos.has(s.clave) ? ' checked' : ''}>
      <i style="background:${varSerie(s.k)}"></i>${s.label} <b>${Math.round(s.prom)}%</b>
    </label>`).join('');
  const o = baseOpts(false);
  o.interaction = { mode: 'index', intersect: false };
  Object.assign(o.scales.y, { min: 0, max: 100 });
  o.plugins.tooltip = { callbacks: { label: it => ` ${it.dataset.label}: ${Math.round(it.parsed.y)}%` } };
  chartEvolucion = dibujar('chart-evolucion', chartEvolucion, {
    type: 'line',
    data: { labels: conFechas(puntos.map(p => p.fecha), puntos.map(p => diaEvolucion(p.fecha))),
            datasets: series.filter(s => s.clave === 'score' || vistos.has(s.clave)).map(s =>
              linea(s.clave === 'score' ? 'Nota de la rutina' : s.label, puntos.map(p => p[s.clave]), SERIES[s.k],
                    s.ancho ? { borderWidth: s.ancho } : {})) },
    options: o,
  });
}
document.getElementById('evolucion-chips')?.addEventListener('change', ev => {
  if (!ev.target.dataset.evo || !evolucionDatos) return;
  evolucionSel = new Set([...document.querySelectorAll('#evolucion-chips input:checked')].map(i => i.dataset.evo));
  pintarEvolucion();
});

async function cargarEvolucion() {
  clearTimeout(evolucionTimer);
  const info = document.getElementById('evolucion-info');
  const desde = document.getElementById('evolucion-desde').value;
  const hasta = document.getElementById('evolucion-hasta').value;
  const tambo = tamboActual;
  try {
    let url = '/api/rutina/evolucion?tambo=' + encodeURIComponent(tambo) + paramsRutinaConfig();
    if (desde) url += '&desde=' + encodeURIComponent(desde);
    if (hasta) url += '&hasta=' + encodeURIComponent(hasta);
    const d = await pedirJSON(url);
    if (tambo !== tamboActual) return;      // se cambió de tambo mientras se leía: esto es del anterior
    if (d.desde && !document.getElementById('evolucion-desde').value) document.getElementById('evolucion-desde').value = d.desde;
    if (d.hasta && !document.getElementById('evolucion-hasta').value) document.getElementById('evolucion-hasta').value = d.hasta;

    const rango = d.intervalo_dias === 1 ? 'día por día' : `cada ${d.intervalo_dias} días`;
    const avisoIncompletos = d.dias_incompletos && d.dias_incompletos.length
      ? ` ⚠ ${d.dias_incompletos.length === 1 ? 'Un día' : d.dias_incompletos.length + ' días'} con muchísimo movimiento: puede faltar una parte (${d.dias_incompletos.slice(0, 5).map(diaEvolucion).join(', ')}${d.dias_incompletos.length > 5 ? '…' : ''}).`
      : '';
    info.textContent = (d.listas < d.total_puntos
      ? `Calculando: ${d.listas} de ${d.total_puntos} fechas listas (${rango}). Se completa solo.`
      : `${d.puntos.length} de ${d.total_puntos} fechas con datos (${rango}).`) + avisoIncompletos
      + (d.aviso_rodeos ? ' ⚠ ' + d.aviso_rodeos : '');
    evolucionDatos = d;
    document.getElementById('evolucion-cuerpo').hidden = !d.puntos.length;      // se destapa antes de dibujar
    if (d.puntos.length) {
      pintarEvolucion();
      pintarRendimiento(d.sesiones || []);
      pintarRendimientoLinea(d.puntos);
    }
    if (d.calculando) evolucionTimer = setTimeout(cargarEvolucion, 5000);
  } catch (e) {
    if (tambo !== tamboActual) return;
    info.textContent = e.message || 'Error al cargar la evolución.';
    if (e.calentando) evolucionTimer = setTimeout(cargarEvolucion, 4000);
    else document.getElementById('evolucion-cuerpo').hidden = true;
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
      label: 'Ordeño', data: validas.map(s => ({ x: s.score, y: s.vacas_por_hora })),
      backgroundColor: css('--accent'), pointRadius: 5,
    }] },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (ctx) => {
          const s = validas[ctx.dataIndex];
          return `${diaEvolucion(s.fecha)} ${s.inicio.slice(11, 16)}: nota ${textoScore(s.score)}, ${s.vacas_por_hora} vacas por hora (${s.vacas} vacas)`;
        } } },
      },
      scales: {
        x: { title: { display: true, text: 'Nota de la rutina (%)' }, min: 0, max: 100,
             grid: { color: css('--grid') }, border: { color: css('--baseline') } },
        y: { title: { display: true, text: 'Vacas por hora' }, grid: { color: css('--grid') }, border: { display: false } },
      },
    },
  });
  if (!validas.length) { info.textContent = 'Sin ordeños con datos suficientes en este período.'; return; }
  // Correlación simple para dar una pista rápida de la relación (no reemplaza mirar el gráfico).
  const xs = validas.map(s => s.score), ys = validas.map(s => s.vacas_por_hora);
  const n = xs.length, mx = xs.reduce((a, b) => a + b, 0) / n, my = ys.reduce((a, b) => a + b, 0) / n;
  const cov = xs.reduce((a, x, i) => a + (x - mx) * (ys[i] - my), 0);
  const sx = Math.sqrt(xs.reduce((a, x) => a + (x - mx) ** 2, 0)), sy = Math.sqrt(ys.reduce((a, y) => a + (y - my) ** 2, 0));
  const r = (sx && sy) ? cov / (sx * sy) : null;
  const fuerza = Math.abs(r) < .3 ? 'casi no hay relación' : `${Math.abs(r) < .6 ? 'hay cierta relación' : 'hay una relación clara'}: a mejor nota, ${r > 0 ? 'más' : 'menos'} vacas por hora`;
  info.textContent = n < 10 || r == null ? `${n} ${n === 1 ? 'ordeño' : 'ordeños'}: son pocos para sacar una conclusión.`
    : `En estos ${n} ordeños ${fuerza} (r = ${r.toFixed(2).replace('.', ',')}).`;
}

let chartRendimientoLinea = null, chartEvolucionForzadas = null;

function pintarRendimientoLinea(puntos) {
  const dias = puntos.slice().sort((a, b) => a.fecha.localeCompare(b.fecha));
  const validas = dias.filter(p => p.vacas_por_hora != null);
  const o = optsDobleEje('Nota de la rutina (%)', 'Vacas por hora');
  Object.assign(o.scales.y, { min: 0, max: 100 });
  chartRendimientoLinea = dibujar('chart-rendimiento-linea', chartRendimientoLinea, {
    type: 'line',
    data: { labels: conFechas(validas.map(p => p.fecha), validas.map(p => diaEvolucion(p.fecha))), datasets: [
      linea('Nota de la rutina (%)', validas.map(p => p.score), SERIES[0]),
      linea('Vacas por hora', validas.map(p => p.vacas_por_hora), SERIES[3], { yAxisID: 'y1' }),
    ] },
    options: o,
  });
  const conForzadas = dias.filter(p => p.retiradas_forzadas != null);
  document.getElementById('evolucion-forzadas').hidden = !conForzadas.length;      // no todas las salas las registran
  if (conForzadas.length) chartEvolucionForzadas = dibujar('chart-evolucion-forzadas', chartEvolucionForzadas, {
    type: 'bar',
    data: { labels: conFechas(conForzadas.map(p => p.fecha), conForzadas.map(p => diaEvolucion(p.fecha))), datasets: [
      { label: 'Retiradas forzadas', data: conForzadas.map(p => p.retiradas_forzadas), backgroundColor: SERIES[0], maxBarThickness: 26, borderRadius: 3 }] },
    options: baseOpts(false),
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

document.getElementById('evolucion-info').textContent = EVOLUCION_INICIO;

