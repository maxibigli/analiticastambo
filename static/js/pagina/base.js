// Paletas de gráficas alineadas a la identidad DeLaval: azul de marca a la cabeza,
// seguido de tonos afines (navy, celeste) y acentos para distinguir series. Cuál
// va lo dice el tema de la app (el botón de arriba, data-theme), no el del
// sistema operativo.
const PALETAS_SERIES = {
  light: ['#1c5cb8','#5a8fd6','#0f2f5c','#eda100','#1baf7a','#d03b3b','#4a3aa8','#e87ba4'],
  dark:  ['#4f97e8','#8fbdec','#39c2d7','#c98500','#3fae82','#e66767','#9085e9','#d55181'],
};
const temaDeLaApp = () => document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
// La paleta puesta. Es siempre el mismo arreglo: al cambiar de tema se le cambia el contenido.
const SERIES = [...PALETAS_SERIES[temaDeLaApp()]];
// El color de una serie para pintar HTML (leyendas, bordes de tabla): al ser variable CSS sigue al tema sin redibujar.
const varSerie = i => `var(--serie-${i % SERIES.length})`;
const publicarSeries = () => SERIES.forEach((color, i) => document.documentElement.style.setProperty(`--serie-${i}`, color));
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
publicarSeries();
Chart.defaults.color = css('--muted');
Chart.defaults.borderColor = css('--grid');
Chart.defaults.font.family = css('--lac-font-body') || 'system-ui, -apple-system, "Segoe UI", sans-serif';

// Chart.js guarda los colores adentro de cada gráfico al crearlo, y update() no los cambia. Al tocar el botón de tema se
// reemplaza en cada gráfico cada color del tema anterior por el que le toca en el nuevo: los de la paleta y estas variables.
// Se los reconoce por su valor, así que ninguno puede ser igual a otro color de un gráfico (por eso el violeta claro de la
// paleta es #4a3aa8 y no #4a3aa7, que es --violeta y no cambia con el tema).
const VARS_DE_GRAFICO = ['--surface-1', '--text-primary', '--text-secondary', '--muted', '--grid', '--baseline', '--accent'];
const coloresDelTema = () => [...PALETAS_SERIES[temaDeLaApp()], ...VARS_DE_GRAFICO.map(css)];
let coloresPuestos = coloresDelTema();

// Devuelve `v` con los colores cambiados, también los que van dentro de otro texto ('#rrggbb66', color-mix()). Los objetos se
// corrigen en el lugar; `data` (los valores del gráfico) no se mira.
function recolorear(v, cambios) {
  if (typeof v === 'string') return v.replace(/#[0-9a-fA-F]{6}/g, c => cambios.get(c) ?? c);
  if (Array.isArray(v)) {
    const nuevo = v.map(x => recolorear(x, cambios));
    return nuevo.some((x, i) => x !== v[i]) ? nuevo : v;
  }
  const proto = v && typeof v === 'object' ? Object.getPrototypeOf(v) : undefined;
  if (proto === Object.prototype || proto === null) {
    Object.keys(v).filter(clave => clave !== 'data').forEach(clave => {
      const nuevo = recolorear(v[clave], cambios);
      if (nuevo !== v[clave]) v[clave] = nuevo;
    });
  }
  return v;
}

function repintarGraficos() {
  const antes = coloresPuestos;
  coloresPuestos = coloresDelTema();
  const cambios = new Map(antes.map((color, i) => [color, coloresPuestos[i]]));
  SERIES.splice(0, SERIES.length, ...PALETAS_SERIES[temaDeLaApp()]);
  publicarSeries();
  Chart.defaults.color = css('--muted');
  Chart.defaults.borderColor = css('--grid');
  Object.values(Chart.instances).forEach(grafico => {
    try {
      recolorear(grafico.config.data.datasets, cambios);
      recolorear(grafico.config.options, cambios);
      // 'resize' redibuja sin animación y actualiza el estilo que comparten los puntos; con 'none' quedaban del color anterior.
      grafico.update('resize');
    } catch (e) {}
  });
}

// Plugin de Chart.js: número grande en el centro de una dona, con la
// primera categoría como titular (la "34% preñadas" de Estado reproductivo).
// Se registra una sola vez y se activa por gráfico con `plugins.centro`.
Chart.register({
  id: 'centro',
  afterDraw(chart) {
    const opts = chart.config.options.plugins?.centro;
    if (!opts) return;
    const { ctx, chartArea: { left, right, top, bottom } } = chart;
    const cx = (left + right) / 2, cy = (top + bottom) / 2;
    ctx.save();
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillStyle = css('--text-primary');
    ctx.font = `800 26px ${css('--lac-font-display') || 'system-ui, sans-serif'}`;
    ctx.fillText(opts.valor, cx, cy - (opts.etiqueta ? 11 : 0));
    if (opts.etiqueta) {
      ctx.fillStyle = css('--muted');
      ctx.font = `500 12px ${css('--lac-font-body') || 'system-ui, sans-serif'}`;
      ctx.fillText(opts.etiqueta, cx, cy + 12);
    }
    ctx.restore();
  }
});

let chartRes, ultimoResultado = null;
let tamboActual = '';

function fmt(n) {
  return typeof n === 'number' ? n.toLocaleString('es-AR', {maximumFractionDigits: 1}) : (n ?? '');
}

// Escape de HTML, global. Hace falta en cualquier lugar donde se arma innerHTML
// con texto que viene del backend: nombres de archivo, de ingrediente, mensajes
// de error. Estaba definido suelto dentro de tres funciones distintas y usarlo
// desde una cuarta tiraba "esc is not defined" — que rompe la página entera, no
// solo el pedazo que lo llamó.
function escHtml(s) {
  // Las comillas también: casi todo se usa dentro de atributos (value="…"), y un nombre con « " » lo cortaba o abría un atributo.
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function baseOpts(mostrarLeyenda) {
  return {
    responsive: true, maintainAspectRatio: false,
    plugins: { legend: { display: mostrarLeyenda, labels: { boxWidth: 12, boxHeight: 12 } } },
    scales: {
      x: { grid: { display: false }, border: { color: css('--baseline') } },
      y: { beginAtZero: true, grid: { color: css('--grid') }, border: { display: false } }
    }
  };
}

function dibujar(canvasId, chartRef, cfg) {
  if (chartRef) chartRef.destroy();
  return new Chart(document.getElementById(canvasId), cfg);
}

// El tipo elegido en cada selector Líneas/Barras/Puntos, recordado en este navegador: {selector o gráfico: 'line' | 'bar' | 'point'}.
const TIPOS_GRAFICO = { line: 'Líneas', bar: 'Barras', point: 'Puntos' };
function tiposGuardados() {
  try { return JSON.parse(localStorage.getItem('lactia_tipos_grafico')) || {}; } catch (e) { return {}; }
}
function tipoGuardado(id) {
  const t = tiposGuardados()[id];
  return Object.hasOwn(TIPOS_GRAFICO, t) ? t : 'line';
}
function guardarTipo(id, tipo) {
  try { localStorage.setItem('lactia_tipos_grafico', JSON.stringify({ ...tiposGuardados(), [id]: tipo })); } catch (e) { /* modo privado, etc. */ }
}

function construirGrafica(data, spec) {
  const idxX = data.columns.indexOf(spec.eje_x);
  let series = (spec.series || []).filter(c => data.columns.includes(c));
  if (!series.length) {
    series = data.columns.filter((c, i) => i !== idxX && data.rows.every(r => typeof r[i] === 'number' || r[i] === null));
  }
  const labels = data.rows.map(r => idxX >= 0 ? r[idxX] : '');
  if (spec.tipo === 'pie') {
    const i = data.columns.indexOf(series[0]);
    const valores = data.rows.map(r => r[i]);
    const total = valores.reduce((a, b) => a + (b || 0), 0);
    // Titular al centro: la primera categoría (p.ej. "Preñadas"), como
    // porcentaje del total — la misma lectura rápida que ya da la leyenda,
    // pero sin tener que sumar de a una.
    const pct = total ? Math.round(100 * (valores[0] || 0) / total) : null;
    return {
      type: 'doughnut',
      data: { labels, datasets: [{ data: valores,
        backgroundColor: SERIES.slice(0, data.rows.length), borderColor: css('--surface-1'), borderWidth: 2 }] },
      options: { responsive: true, maintainAspectRatio: false, cutout: '68%',
        plugins: {
          legend: { position: 'right', labels: { boxWidth: 12, boxHeight: 12 } },
          centro: pct == null ? null : { valor: pct + '%', etiqueta: String(labels[0] ?? '').toLowerCase() },
        } }
    };
  }
  const soloUnaSerie = spec.tipo === 'line' && series.length === 1;
  const datasets = series.map((col, k) => {
    const i = data.columns.indexOf(col);
    const vals = data.rows.map(r => r[i]);
    if (spec.tipo !== 'line') {
      return { label: col, data: vals, backgroundColor: SERIES[k % 8],
               maxBarThickness: 28, borderRadius: 4, borderSkipped: 'bottom' };
    }
    const color = SERIES[k % 8];
    const base = { label: col, data: vals, borderColor: color, backgroundColor: color,
      borderWidth: 2, pointRadius: labels.length > 60 ? 0 : 2.5 };
    if (!soloUnaSerie) return base;
    // Curva única (el caso "KPI en el tiempo", ej. Producción de leche): se
    // sombrea el área bajo la curva y se destaca el último punto — es el
    // dato de HOY, el que importa más que el resto de la serie.
    const ultimo = vals.length - 1;
    return {
      ...base,
      fill: true,
      backgroundColor: `color-mix(in srgb, ${color} 14%, transparent)`,
      pointRadius: vals.map((_, idx) => idx === ultimo ? 5 : (labels.length > 60 ? 0 : 2.5)),
      pointBackgroundColor: vals.map((_, idx) => idx === ultimo ? css('--surface-1') : color),
      pointBorderColor: color,
      pointBorderWidth: vals.map((_, idx) => idx === ultimo ? 2.5 : 0),
      pointHoverRadius: 6,
    };
  });
  return { type: spec.tipo === 'line' ? 'line' : 'bar',
           data: { labels, datasets }, options: baseOpts(series.length > 1) };
}

// Lo que trae una consulta, para leer: `kg_promedio_dia` pasa a «Kg promedio dia», «2026-11» a «nov 2026» y un día va con su día de la semana.
function consultaColumna(c) { const s = String(c ?? '').replace(/_/g, ' ').trim(); return s.charAt(0).toUpperCase() + s.slice(1); }
function consultaValor(v) {
  const m = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(typeof v === 'string' ? v : '');
  if (m) return ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'][m[2] - 1] + ' ' + m[1];
  return v == null || v === '' ? 'sin dato' : valorTarea(v);
}

function pintarTabla(data) {
  const t = document.getElementById('res-tabla');
  const texto = data.columns.map((c, i) => i > 0 && !data.rows.some(r => typeof r[i] === 'number') ? ' class="texto"' : '');
  t.innerHTML = '<thead><tr>' + data.columns.map((c, i) => `<th${texto[i]}>${escHtml(consultaColumna(c))}</th>`).join('') + '</tr></thead>' +
    '<tbody>' + data.rows.map(r =>
      '<tr>' + r.map((v, i) => `<td${texto[i]}>${(esColumnaDeVaca(data.columns[i]) && enlaceRP(v)) || escHtml(consultaValor(v))}</td>`).join('') + '</tr>'
    ).join('') + '</tbody>';
}

function mostrarResultado(res) {
  ultimoResultado = res;
  document.getElementById('resultado').hidden = false;
  document.getElementById('res-titulo').textContent = res.titulo || '';
  document.getElementById('res-supuestos').textContent = [
    !res.rows.length ? 'La consulta no trajo ningún dato.' : '',
    res.truncated ? `Hay más datos de los que entran: se ven las primeras ${fmt(res.rows.length)} filas.` : '',
    res.supuestos ? 'Supuestos: ' + res.supuestos : ''].filter(Boolean).join(' ');
  const an = document.getElementById('res-analisis');
  an.hidden = !res.analisis; an.textContent = res.analisis || '';
  document.getElementById('res-sql').textContent = res.sql || '';
  const spec = res.grafica || { tipo: 'table' };
  const box = document.getElementById('res-chart-box');
  if (spec.tipo === 'table' || spec.tipo === 'stat' || !res.rows.length) {
    box.style.display = 'none';
  } else {
    box.style.display = '';
    const cfg = construirGrafica(res, spec);
    cfg.data.labels = cfg.data.labels.map(x => typeof x === 'string' ? consultaValor(x).replace(/^(\S+ \d\d\/\d\d)\/\d{4}$/, '$1') : x);
    cfg.data.datasets.forEach(d => { if (d.label) d.label = consultaColumna(d.label); });
    chartRes = dibujar('chart-res', chartRes, cfg);
  }
  pintarTabla(res);
  document.getElementById('resultado').scrollIntoView({ behavior: 'smooth' });
}

function estado(msg, esError) {
  const e = document.getElementById('estado');
  e.textContent = msg || ''; e.className = esError ? 'error' : '';
}

// --- Indicador de procesos en curso ------------------------------------------
// El servidor atiende las consultas a SQL Server DE A UNA (ver el semáforo de
// db.py), así que varias cargas pesadas se encolan. Sin nada a la vista la app
// parece colgada cuando en realidad está trabajando.
//
// Se instrumenta `pedirJSON`, que es el único punto por donde pasan todas las
// llamadas: así cada carga aparece sola en el indicador sin tocar ninguna de
// las funciones que cargan datos.
const PROCESOS = new Map();
let procesoSeq = 0;

// Nombre legible a partir de la URL, para no tener que etiquetar cada llamada.
const NOMBRE_PROCESO = [
  [/\/api\/agente\//, 'Agente IA'],
  [/\/api\/flujos\//, 'Análisis de flujos'],
  [/\/api\/proyeccion\//, 'Proyección de rebaños'],
  [/\/api\/reporte-repro/, 'Reporte reproductivo y de salud'],
  [/\/api\/reproduccion\/resultados/, 'Indicadores reproductivos'],
  [/\/api\/reproduccion\/preneces/, 'Indicadores de preñez'],
  [/\/api\/reproduccion\/performance/, 'Performance productiva'],
  [/\/api\/reproduccion\/partos_secados/, 'Partos y secados'],
  [/\/api\/reproduccion\/tasa_prenez/, 'Tasa de preñez'],
  [/\/api\/reproduccion\/gestacion/, 'Análisis de gestación'],
  [/\/api\/reproduccion\/inseminacion/, 'Eficacia de inseminación'],
  [/\/api\/reproduccion\/parametros/, 'Parámetros'],
  [/\/api\/rutina\/devolucion/, 'Devolución semanal'],
  [/\/api\/(rutina|rotativa)\/unidades/, 'Unidades de ordeño'],
  [/\/api\/rutina\/detallado/, 'Análisis detallado del ordeño'],
  [/\/api\/rutina\/rendimiento/, 'Rendimiento de sala'],
  [/\/api\/rutina/, 'Rutina de ordeño'],
  [/\/api\/ordeno|\/api\/incidentes/, 'Ordeño'],
  [/\/api\/salud|\/api\/podal/, 'Salud del rodeo'],
  [/\/api\/cicla/, 'CICLA (caudalímetro)'],
  [/\/api\/entregas/, 'Comparación con el comprador'],
  [/\/api\/laser/, 'La usina'],
  [/\/api\/chequeos/, 'Chequeo de máquina'],
  [/\/api\/despachos/, 'Despachos de leche'],
  [/\/api\/dashboard|\/api\/resumen/, 'Inicio'],
  [/\/api\/tareas/, 'Tareas'],
  [/\/api\/iot/, 'Monitoreo IoT'],
  [/\/api\/pantalla/, 'Pantalla táctil'],
];

function nombreProceso(url) {
  for (const [re, nombre] of NOMBRE_PROCESO) if (re.test(url)) return nombre;
  return 'Consulta';
}

function pintarProcesos() {
  const caja = document.getElementById('procesos-caja');
  if (!caja) return;
  const lista = [...PROCESOS.values()];
  caja.hidden = !lista.length;
  if (!lista.length) return;
  const ahora = Date.now();
  caja.innerHTML =
    `<div class="proc-titulo">Calculando… <span class="proc-n">${lista.length}</span></div>` +
    lista.map(p => {
      const seg = Math.round((ahora - p.inicio) / 1000);
      return `<div class="proc-item"><span class="proc-punto"></span>${p.nombre}` +
             `<span class="proc-seg">${seg}s</span></div>`;
    }).join('') +
    (lista.length > 1
      ? '<div class="proc-nota">Se procesan de a una para no sobrecargar la base.</div>' : '');
}
setInterval(pintarProcesos, 1000);   // refresca los segundos transcurridos

async function pedirJSON(url, opts) {
  const id = ++procesoSeq;
  PROCESOS.set(id, { nombre: nombreProceso(url), inicio: Date.now() });
  pintarProcesos();
  try {
    const r = await fetch(url, opts);
    // Sin JSON no hay motivo: el código es la única pista de qué pasó (500 el programa, 524 Cloudflare dejó de esperar…).
    const j = await r.json().catch(() => ({ error: `Respuesta inválida del servidor (código ${r.status})` }));
    if (r.status === 202) { const e = new Error(j.mensaje || 'calentando'); e.calentando = true; e.info = j; throw e; }
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  } finally {
    PROCESOS.delete(id);
    pintarProcesos();
  }
}

// Refresco periódico que espera a que la vuelta anterior termine antes de
// programar la próxima. Un setInterval a ciegas dispara una segunda llamada
// superpuesta si la consulta anterior quedó atascada detrás de otras en el
// semáforo de la base (ver db.py) y tardó más que el intervalo — eso es
// justo lo que se ve en el indicador de "Calculando…" cuando la base está
// lenta: varias vueltas de la MISMA sección amontonadas, empeorando la cola
// en vez de esperar a que se libere.
// `setId`: dónde guardar el timer vigente en cada vuelta, para que
// clearInterval(esaVariable) en cualquier otro lugar del código siga
// cortando el refresco como antes (clearInterval/clearTimeout son
// intercambiables en el navegador). `inmediato`: si hay que disparar la
// primera vuelta ya mismo (antes tenían esto ordeno/sala: no, iot/podal: sí).
function refrescoSinSolape(fn, ms, setId, inmediato) {
  const vuelta = () => {
    Promise.resolve(fn()).catch(() => {}).finally(() => setId(setTimeout(vuelta, ms)));
  };
  if (inmediato) fn();
  setId(setTimeout(vuelta, ms));
}

