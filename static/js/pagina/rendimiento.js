// --- Rendimiento de Ordeño por día: réplica del reporte de DelPro, una fila
// por rodeo, con selector de un solo día (mismo patrón que Rutina de ordeño).
let rendDiaDatos = null, rendDiaReintento = null;

function fmtMinSeg(seg) {
  const m = Math.floor(seg / 60), s = Math.round(seg % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

function pintarRendimientoDia() {
  const d = rendDiaDatos;
  document.getElementById('rend-dia-tabla').innerHTML = (d.grupos || []).length ? `
    <table>
      <thead><tr>
        <th>Grupo</th><th>Ordeños</th><th>Prod. prom (lt/VO)</th><th>Veloc. (V/h)</th>
        <th>Tiempo ordeñe</th><th>Tiempo estímulo (sg)</th><th>Retiradas forzadas</th><th>%</th>
      </tr></thead>
      <tbody>
        ${d.grupos.map(g => `<tr>
          <td>${escHtml(g.grupo)}</td>
          <td style="text-align:right">${fmt(g.ordenos)}</td>
          <td style="text-align:right">${g.produccion_prom != null ? fmt(g.produccion_prom) : '—'}</td>
          <td style="text-align:right">${g.velocidad != null ? fmt(g.velocidad) : '—'}</td>
          <td style="text-align:right">${g.ordeño_prom_seg != null ? fmtMinSeg(g.ordeño_prom_seg) : '—'}</td>
          <td style="text-align:right">${g.prep_prom_seg != null ? fmt(g.prep_prom_seg) : '—'}</td>
          <td style="text-align:right">${fmt(g.retiradas_forzadas)}</td>
          <td style="text-align:right">${g.pct_retiradas != null ? fmt(g.pct_retiradas) + '%' : '—'}</td>
        </tr>`).join('')}
        <tr><td>otros</td><td style="text-align:right">${fmt(d.otros)}</td><td colspan="6"></td></tr>
        <tr><td>Identificadas</td><td style="text-align:right">${fmt(d.identificadas)}</td><td colspan="6"></td></tr>
        <tr><td>Visitas TTL</td><td style="text-align:right">${fmt(d.ordenos_total)}</td>
          <td style="text-align:right">${d.pct_identificacion != null ? fmt(d.pct_identificacion) + '%' : '—'}</td>
          <td colspan="5"></td></tr>
        <tr><td>Ocupación</td>
          <td style="text-align:right">${d.ocupacion != null ? fmt(d.ocupacion) + '%' : '—'}</td>
          <td colspan="6"></td></tr>
      </tbody>
    </table>` : '';
}

function fmtHMS(seg) {
  const h = Math.floor(seg / 3600), m = Math.floor((seg % 3600) / 60), s = Math.round(seg % 60);
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}
function horaCorta(iso) {
  return new Date(iso).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' });
}

// Fila "Total", con el mismo criterio POR COLUMNA que la fila Σ del reporte de
// DelPro (verificado contra el 06/07/2026):
//   * Suma: rotaciones, ordeños, visitas, desconocidos, kg e identificación.
//     No deduplica vacas que pasaron en más de una sesión -- DelPro tampoco
//     (1.439 + 1.275 + 1.471 da justo su 4.185).
//   * PROMEDIO entre sesiones, no total sobre duración total: duración de
//     ordeño, kg/hora, kg/ordeño, ordeños/hora y visitas/hora. Su 4.213 kg/h
//     es el promedio de 4.686, 3.998 y 3.954, no los 61.105 kg divididos por
//     las horas del día.
//   * Máximo: la duración de sesión (muestra 05:34:59, la sesión más larga).
function filaTotalSesiones(sesiones) {
  const suma = campo => sesiones.reduce((a, s) => a + (s[campo] || 0), 0);
  const prom = campo => {
    const v = sesiones.map(s => s[campo]).filter(x => x != null);
    return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
  };
  const r1 = n => n == null ? '—' : fmt(Math.round(10 * n) / 10);
  const durMax = Math.max(...sesiones.map(s => s.duracion_seg || 0));
  const promDurOrd = prom('dur_prom_ordeño_seg');
  return `<tr style="font-weight:600">
    <td>Total</td>
    <td style="text-align:right">${fmt(suma('n_rotaciones'))}</td>
    <td></td><td></td>
    <td style="text-align:right">${durMax ? fmtHMS(durMax) : '—'}</td>
    <td style="text-align:right">${fmt(suma('n_ordenios'))}</td>
    <td style="text-align:right">${fmt(suma('n_visitas'))}</td>
    <td style="text-align:right">${fmt(suma('n_desconocidos'))}</td>
    <td style="text-align:right">${r1(suma('kg_desconocidos'))}</td>
    <td style="text-align:right">${r1(suma('kg_total'))}</td>
    <td style="text-align:right">${promDurOrd != null ? fmtMinSeg(promDurOrd) : '—'}</td>
    <td style="text-align:right">${r1(prom('kg_por_hora'))}</td>
    <td style="text-align:right">${r1(prom('kg_por_ordeño'))}</td>
    <td style="text-align:right">${r1(prom('ordenios_por_hora'))}</td>
    <td style="text-align:right">${r1(prom('visitas_por_hora'))}</td>
    <td style="text-align:right">${fmt(suma('n_identificadas'))}</td>
    <td style="text-align:right">${fmt(suma('n_no_identificadas'))}</td>
    <td style="text-align:right">${fmt(suma('n_transponders_desconocidos'))}</td>
    <td style="text-align:right">${fmt(suma('n_visitas') - suma('n_ordenios'))}</td>
  </tr>`;
}

function pintarRendimientoSesiones() {
  const sesiones = (rendDiaDatos && rendDiaDatos.sesiones) || [];
  document.getElementById('rend-sesiones-tabla').innerHTML = sesiones.length ? `
    <table>
      <thead><tr>
        <th>Sesión</th><th>Rotaciones</th><th>Hora inicio</th><th>Hora fin</th><th>Duración sesión</th>
        <th>Ordeños</th><th>Visitas</th><th>Ordeños desc.</th><th>Prod. desc. (kg)</th><th>Producción (kg)</th>
        <th>Prom. duración ordeño</th><th>Prom. prod/hora</th><th>Prom. prod/ordeño</th>
        <th>Ordeños/hora</th><th>Visitas/hora</th><th>Vacas identificadas</th>
        <th>Vacas no identificadas</th><th>Transponders desconocidos</th>
        <th>Visitas sin ordeños</th>
      </tr></thead>
      <tbody>
        ${sesiones.map(s => `<tr>
          <td>${s.sesion}</td>
          <td style="text-align:right">${s.n_rotaciones != null ? fmt(s.n_rotaciones) : '—'}</td>
          <td>${horaCorta(s.inicio)}</td>
          <td>${horaCorta(s.fin)}</td>
          <td style="text-align:right">${s.duracion_seg != null ? fmtHMS(s.duracion_seg) : '—'}</td>
          <td style="text-align:right">${fmt(s.n_ordenios)}</td>
          <td style="text-align:right">${fmt(s.n_visitas)}</td>
          <td style="text-align:right">${fmt(s.n_desconocidos)}</td>
          <td style="text-align:right">${fmt(s.kg_desconocidos)}</td>
          <td style="text-align:right">${fmt(s.kg_total)}</td>
          <td style="text-align:right">${s.dur_prom_ordeño_seg != null ? fmtMinSeg(s.dur_prom_ordeño_seg) : '—'}</td>
          <td style="text-align:right">${s.kg_por_hora != null ? fmt(s.kg_por_hora) : '—'}</td>
          <td style="text-align:right">${s.kg_por_ordeño != null ? fmt(s.kg_por_ordeño) : '—'}</td>
          <td style="text-align:right">${s.ordenios_por_hora != null ? fmt(s.ordenios_por_hora) : '—'}</td>
          <td style="text-align:right">${s.visitas_por_hora != null ? fmt(s.visitas_por_hora) : '—'}</td>
          <td style="text-align:right">${fmt(s.n_identificadas)}</td>
          <td style="text-align:right">${fmt(s.n_no_identificadas)}</td>
          <td style="text-align:right">${fmt(s.n_transponders_desconocidos)}</td>
          <td style="text-align:right">${fmt(s.n_visitas - s.n_ordenios)}</td>
        </tr>`).join('')}
        ${filaTotalSesiones(sesiones)}
      </tbody>
    </table>` : '<div class="aviso">Sin sesiones ese día.</div>';
}

async function cargarRendimientoDia(fecha) {
  clearTimeout(rendDiaReintento);
  const info = document.getElementById('rend-dia-info');
  info.textContent = 'Calculando…';
  const tambo = tamboActual;
  try {
    let url = `/api/rutina/resumen_dia?tambo=${encodeURIComponent(tamboActual)}`;
    if (fecha) url += `&fecha=${encodeURIComponent(fecha)}`;
    const d = await pedirJSON(url);
    if (tambo !== tamboActual) return;      // se cambió de tambo mientras se leía: esto es del anterior
    rendDiaDatos = d;
    const inp = document.getElementById('rend-dia-fecha');
    if (inp.value !== d.fecha) inp.value = d.fecha;
    pintarRendimientoDia();
    pintarRendimientoSesiones();
    const dia = opDia(d.fecha).replace('-', '/');
    info.textContent = d.grupos.length ? `${fmt(d.ordenos_total)} ordeños el ${dia}.` : `Sin ordeños registrados el ${dia}.`;
    document.getElementById('rend-dia-cuerpo').hidden = !d.grupos.length;
  } catch (e) {
    if (tambo !== tamboActual) return;
    if (e.calentando) { info.textContent = e.message; rendDiaReintento = setTimeout(() => cargarRendimientoDia(fecha), 4000); return; }
    info.textContent = 'Error: ' + e.message;
    document.getElementById('rend-dia-cuerpo').hidden = true;
    document.getElementById('rend-dia-tabla').innerHTML = '';
    document.getElementById('rend-sesiones-tabla').innerHTML = '';
  }
}
document.getElementById('rend-dia-fecha').addEventListener('change', () =>
  cargarRendimientoDia(document.getElementById('rend-dia-fecha').value));
function moverDiaRendimiento(delta) {
  const inp = document.getElementById('rend-dia-fecha');
  const base = inp.value ? new Date(inp.value + 'T00:00:00') : new Date();
  base.setDate(base.getDate() + delta);
  cargarRendimientoDia(isoLocal(base));
}
document.getElementById('rend-dia-ant').addEventListener('click', () => moverDiaRendimiento(-1));
document.getElementById('rend-dia-sig').addEventListener('click', () => moverDiaRendimiento(1));

// --- Rendimiento Sala: throughput de la rotativa por sesión, rango elegible -
let chartRendProd = null, chartRendThroughput = null, chartRendVueltas = null, chartRendIdent = null,
    chartRendVacasPuesto = null, chartRendVacasPersona = null, chartRendPermanencia = null,
    chartRendPermanenciaGrupo = null, chartRendVacasHoraGrupo = null,
    chartRendOrdeniosHoraEvolucion = null, chartRendRetiradasEvolucion = null,
    chartRendVacasHoraSala = null, chartRendRetiradasGrupoSesion = null,
    chartRendRfRutina = null, rendReintento = null;

// Cruce de las retiradas forzadas del día contra los dos indicadores que miden
// la rutina de esa jornada (score y colocación a tiempo). Sirve para separar "es
// del rodeo" de "es del día": si el pico de retiradas cae junto con un bajón de
// colocación, el problema es de rutina.
//
// Los puntajes NO se recalculan acá: salen de /api/rutina/evolucion, la misma
// cuenta y la misma calificación del tambo que la pantalla Rutina de ordeño, y
// reusa su caché por fecha. Duplicarlos daría dos números distintos para lo
// mismo, que es peor que no tenerlos.
//
// Va aparte de cargarRendimiento y sin await a propósito: ese endpoint es
// pesado (una consulta por día, se completa de a poco) y además pide rol admin.
// Si falla o no hay permiso, el bloque queda oculto y el resto de la pantalla
// no se entera.
async function cargarRetiradasVsRutina(desde, hasta, retiradasDeFecha) {
  const bloque = document.getElementById('rend-rf-rutina-bloque');
  try {
    let url = '/api/rutina/evolucion?tambo=' + encodeURIComponent(tamboActual) + paramsRutinaConfig();
    if (desde) url += '&desde=' + encodeURIComponent(desde);
    if (hasta) url += '&hasta=' + encodeURIComponent(hasta);
    const d = await pedirJSON(url);
    const puntos = (d.puntos || []).filter(p => p.score != null);
    if (!puntos.length) { bloque.hidden = true; return; }

    bloque.hidden = false;   // antes de dibujar: oculto, el gráfico queda de 0x0
    const o = optsDobleEje('retiradas forzadas del día', 'puntaje (0-100, más alto mejor)');
    o.scales.y1.min = 0;
    o.scales.y1.max = 100;
    chartRendRfRutina = dibujar('chart-rend-rf-rutina', chartRendRfRutina, {
      type: 'bar',
      data: { labels: conFechas(puntos.map(p => p.fecha), puntos.map(p => etiquetaDia(p.fecha))), datasets: [
        { type: 'bar', label: 'Retiradas forzadas (tambo)',
          data: puntos.map(p => retiradasDeFecha(p.fecha)),
          backgroundColor: SERIES[1], maxBarThickness: 34, borderRadius: 3, order: 2 },
        linea('Score de rutina', puntos.map(p => p.score), SERIES[4],
              { yAxisID: 'y1', type: 'line', order: 1 }),
        linea('Colocación a tiempo', puntos.map(p => p.prep_90s), SERIES[3],
              { yAxisID: 'y1', type: 'line', order: 0 }),
      ] },
      options: o,
    });
    // El endpoint devuelve los días que ya tiene en caché y va calculando el
    // resto en segundo plano: decirlo evita leer un bajón donde solo falta un
    // día. `listas` y `total_puntos` los informa él mismo.
    document.getElementById('rend-rf-rutina-nota').textContent = d.calculando
      ? `Calculando: ${d.listas} de ${d.total_puntos} días listos. Volvé a consultar en un rato para verlo completo.`
      : `${puntos.length} ${puntos.length === 1 ? 'día' : 'días'} con rutina calculada.`;
  } catch (e) {
    bloque.hidden = true;   // sin permiso, o la rutina de esos días no está
  } finally {
    // Este bloque aparece al final y estira a su vecino: los gráficos toman el alto que les quedó.
    document.querySelectorAll('#rend-cuerpo canvas').forEach(c => { const g = Chart.getChart(c); if (g) g.resize(); });
  }
}

// Un día en que la tanda siguiente arrancó antes del horario de DelPro: esa sesión figura larga y con pocos kg por hora.
function avisoCorteHTML(sesiones) {
  const horas = seg => `${Math.floor(seg / 3600)} h ${String(Math.round(seg % 3600 / 60)).padStart(2, '0')} min`;
  return sesiones.filter(s => s.aviso_corte).map(s => {
    const a = s.aviso_corte;
    return `<p><b>${escHtml(valorTarea(s.fecha))}, sesión ${escHtml(s.sesion)}:</b> suma ${fmt(a.ordenos)} ${a.ordenos === 1 ? 'ordeño' : 'ordeños'} de otra tanda, `
      + `desde las ${escHtml(a.desde.slice(11, 16))}, porque DelPro separa las sesiones por horario. Por eso figura con ${horas(s.duracion_seg)} y `
      + `${fmt(s.kg_por_hora)} kg por hora. La tanda principal duró ${horas(a.duracion_seg)} y rindió ${fmt(a.kg_por_hora)} kg por hora.</p>`;
  }).join('');
}

function etiquetaSesion(s) {
  const [, m, d] = s.fecha.split('-');
  return `${d}/${m} S${s.sesion}`;
}

async function cargarRendimiento() {
  clearTimeout(rendReintento);
  // Se destapa antes de dibujar: un gráfico dibujado dentro de algo oculto queda de 0x0, y el Tablero salta a uno de ellos.
  const cuerpo = document.getElementById('rend-cuerpo');
  cuerpo.hidden = false;
  const info = document.getElementById('rend-info');
  let desde = document.getElementById('rend-desde').value;
  let hasta = document.getElementById('rend-hasta').value;
  if (!hasta) hasta = hoyISO();
  if (!desde) desde = menosDias(hasta, 6);
  document.getElementById('rend-desde').value = desde;
  document.getElementById('rend-hasta').value = hasta;
  info.textContent = 'Calculando…';
  const tambo = tamboActual;
  try {
    const d = await pedirJSON(`/api/rutina/rendimiento?desde=${desde}&hasta=${hasta}&tambo=${encodeURIComponent(tamboActual)}`);
    if (tambo !== tamboActual) return;      // se cambió de tambo mientras se leía: esto es del anterior
    const sesiones = d.sesiones || [];
    if (!sesiones.length) {
      info.textContent = 'Sin ordeños registrados en este rango.';
      cuerpo.hidden = true;
      document.getElementById('rend-kpis').innerHTML = '';
      return;
    }
    const corte = avisoCorteHTML(sesiones), avisoCorte = document.getElementById('rend-corte');
    avisoCorte.innerHTML = corte;
    avisoCorte.hidden = !corte;
    const labels = sesiones.map(etiquetaSesion);
    const kgTotal = sesiones.reduce((a, s) => a + (s.kg_total || 0), 0);
    const ordTotal = sesiones.reduce((a, s) => a + (s.n_ordenios || 0), 0);
    // (los desconocidos NO salen de `sesiones`: ver el bloque de identificación
    // más abajo — esa consulta filtra las visitas sin identificar)
    const rotaciones = sesiones.filter(s => s.n_rotaciones != null).map(s => s.n_rotaciones);
    const rotProm = rotaciones.length ? Math.round(rotaciones.reduce((a, b) => a + b, 0) / rotaciones.length) : null;
    // «Rotación» es la vuelta de la plataforma en la rotativa y la mangada en la
    // sala convencional (cada sala la cuenta a su manera, ver
    // rutina._resumen_sesion_rendimiento). Se rotula según el tipo de sala.
    const esConv = (tambosInfo[tamboActual] || {}).sala === 'convencional';
    const nomRot = esConv ? 'Mangadas' : 'Vueltas', nomRotMin = nomRot.toLowerCase();
    const rotHora = sesiones.filter(s => s.rotaciones_por_hora != null).map(s => s.rotaciones_por_hora);
    // Promedio simple entre sesiones y 1 decimal: la misma cuenta que la tarjeta
    // del tablero (rutina.promedio_rotaciones_por_hora).
    const rotHoraProm = rotHora.length ? Math.round(10 * rotHora.reduce((a, b) => a + b, 0) / rotHora.length) / 10 : null;
    const ordHora = sesiones.filter(s => s.ordenios_por_hora != null).map(s => s.ordenios_por_hora);
    const ordHoraProm = ordHora.length ? Math.round(10 * ordHora.reduce((a, b) => a + b, 0) / ordHora.length) / 10 : null;
    const kgHora = sesiones.filter(s => s.kg_por_hora != null).map(s => s.kg_por_hora);
    const kgHoraProm = kgHora.length ? Math.round(10 * kgHora.reduce((a, b) => a + b, 0) / kgHora.length) / 10 : null;

    // Vacas por puesto / por persona: dotación del tambo (vacas DISTINTAS de
    // cada día contra la capacidad física / el personal). `vacas_dia` viene
    // del backend ya deduplicado por vaca y por día (una vaca ordeñada en
    // varias sesiones del mismo día cuenta una sola vez) — ver
    // rutina.analizar_rendimiento. Puestos/personas son constantes del
    // tambo (no cambian día a día), así que la EVOLUCIÓN de estos dos
    // indicadores es, en los hechos, la evolución de "vacas_dia" escalada.
    const infoTambo = tambosInfo[tamboActual] || {};
    const puestos = infoTambo.puestos, personas = infoTambo.personas;

    // DÍAS INCOMPLETOS FUERA de todo lo que se promedia POR DÍA. La copia de
    // la base corta a mitad de un día y ese día a medias entraba al promedio
    // con el mismo peso que uno entero: el 25/08/2026 tenía UNA sesión de 68
    // min contra las 13,1-14,0 h de un día normal. Es el mismo error que ya
    // está documentado para la tasa de concepción (los últimos meses
    // censurados inventaban un derrumbe).
    // `ordenos_dia` lo carga el tambo en ⚙ Configuración (hay tambos de 2 y de
    // 3 ordeños); vacío = no se descarta nada, como antes. Misma regla que el
    // backend (`_dias_completos` en app.py) — que las dos pantallas den el
    // mismo número es regla del tablero.
    const ordenosDia = infoTambo.ordenos_dia || 0;
    let sesionesFull = sesiones, diasParciales = 0;
    if (ordenosDia) {
      const nPorDia = {};
      sesiones.forEach(s => { nPorDia[s.fecha] = (nPorDia[s.fecha] || 0) + 1; });
      const completos = new Set(Object.keys(nPorDia).filter(f => nPorDia[f] >= ordenosDia));
      // Si NINGÚN día llega al mínimo, el número configurado no coincide con
      // lo que trae la base: se muestran todos igual, porque dejar la pantalla
      // en blanco esconde el problema en vez de mostrarlo.
      if (completos.size) {
        sesionesFull = sesiones.filter(s => completos.has(s.fecha));
        diasParciales = Object.keys(nPorDia).length - completos.size;
      }
    }
    const vacasPorDia = {};
    sesionesFull.forEach(s => { if (s.vacas_dia != null) vacasPorDia[s.fecha] = s.vacas_dia; });
    const fechasVacas = Object.keys(vacasPorDia).sort();
    const vacasDiaProm = fechasVacas.length
      ? Math.round(fechasVacas.reduce((a, f) => a + vacasPorDia[f], 0) / fechasVacas.length) : null;
    const vacasPorPuestoProm = (vacasDiaProm && puestos) ? Math.round(10 * vacasDiaProm / puestos) / 10 : null;
    const vacasPorPersonaProm = (vacasDiaProm && personas) ? Math.round(vacasDiaProm / personas) : null;

    // Horas por día que le lleva el ORDEÑO a una vaca de cada rodeo (el
    // tiempo que está fuera del corral: arreo + espera + ordeño). Por sesión,
    // la ventana medida (g.permanencia_min: primera vaca del grupo que entra
    // -> última que sale) se divide por DOS: el rodeo llega completo al corral
    // de espera y entra de a una, así que la primera vaca casi no espera y la
    // última espera toda la ventana — repartido linealmente, el PROMEDIO por
    // vaca es la mitad. El arreo, en cambio, lo viven todas por igual (van
    // juntas del corral al corral de espera), así que se suma entero y una vez
    // por sesión. Después las sesiones del día se SUMAN (son ordeños distintos
    // el mismo día).
    // `arreo_min` sale de ⚙ Configuración (no está en DDM: es tiempo en que la
    // vaca ya salió del corral pero todavía no hay registro en la base).
    function promediar(lista) { return lista.length ? lista.reduce((a, b) => a + b, 0) / lista.length : null; }
    const arreoMin = infoTambo.arreo_min || 0;
    const permPorDiaGrupo = {};    // {fecha: {grupo: horas de ordeño ESE día}}
    const vacasPorDiaGrupo = {};   // {fecha: {grupo: [n_vacas de cada sesión ese día]}}
    // Detalle del cálculo, para la tabla que lo abre paso a paso más abajo:
    // una fila por día y rodeo con las permanencias de cada sesión.
    const detallePerm = {};        // {"fecha|grupo": {fecha, grupo, permanencias[], vacas[]}}
    sesionesFull.forEach(s => (s.grupos || []).forEach(g => {
      const dia = permPorDiaGrupo[s.fecha] = permPorDiaGrupo[s.fecha] || {};
      dia[g.grupo] = (dia[g.grupo] || 0) + (arreoMin + g.permanencia_min / 2) / 60;
      const diaV = vacasPorDiaGrupo[s.fecha] = vacasPorDiaGrupo[s.fecha] || {};
      (diaV[g.grupo] = diaV[g.grupo] || []).push(g.n_vacas);
      const k = s.fecha + '|' + g.grupo;
      const det = detallePerm[k] = detallePerm[k] ||
        { fecha: s.fecha, grupo: g.grupo, permanencias: [], vacas: [] };
      det.permanencias.push(g.permanencia_min);
      det.vacas.push(g.n_vacas);
    }));
    const fechasPerm = Object.keys(permPorDiaGrupo).sort();
    const gruposPerm = [...new Set(fechasPerm.flatMap(f => Object.keys(permPorDiaGrupo[f])))];
    // Vacas por rodeo: la composición del grupo no cambia entre las sesiones
    // de un mismo día (es el mismo rodeo pasando varias veces), así que se
    // promedia entre sesiones para ese día y después entre los días del
    // período — a diferencia de las horas, acá NO tiene sentido sumar.
    const vacasPromPorGrupo = {};   // {grupo: cantidad de vacas promedio}
    gruposPerm.forEach(g => {
      const porDia = fechasPerm.map(f => promediar((vacasPorDiaGrupo[f] || {})[g] || [])).filter(v => v != null);
      vacasPromPorGrupo[g] = promediar(porDia);
    });
    // Por rodeo (para la tarjeta y el gráfico de barras): promedio de esas
    // horas diarias a lo largo del período — el resumen de "cuánto por día",
    // no un total acumulado de todo el rango.
    const permPromPorGrupo = {};   // {grupo: horas/día promedio}
    gruposPerm.forEach(g => {
      permPromPorGrupo[g] = promediar(fechasPerm.map(f => permPorDiaGrupo[f][g]).filter(v => v != null));
    });
    const permPromedioGeneral = promediar(Object.values(permPromPorGrupo).filter(v => v != null));
    // TOTAL de la sala: cuántas horas por día estuvo FUNCIONANDO la sala =
    // la suma de las SESIONES del día, y nada más. NO se suman las
    // permanencias por rodeo (la ventana entrada->salida de un grupo se
    // estira con las rezagadas y se pisa con la del grupo siguiente: sumar
    // los rodeos daba más de 24 h en un día) ni el arreo (pasa FUERA de la
    // sala, en paralelo con el ordeñe de otro grupo). El promedio de arriba
    // SÍ los usa: mide cuánto está fuera del corral UNA vaca, otra pregunta.
    // Mismo cálculo que el tablero (ver horas_ordeno_total en app.py) --
    // que las dos pantallas den el mismo número es regla del tablero.
    // Sólo días COMPLETOS (`sesionesFull`, ver arriba).
    const durPorDia = {};
    sesionesFull.forEach(s => {
      durPorDia[s.fecha] = (durPorDia[s.fecha] || 0) + (s.duracion_min || 0) / 60;
    });
    const permSumaPorDia = Object.keys(durPorDia).sort().map(f => durPorDia[f]);
    const permSumaGeneral = promediar(permSumaPorDia);

    // % de identificación: viene de su propia consulta (d.identificacion), NO
    // de las sesiones — la consulta de sesiones descarta las visitas sin
    // identificar para poder separar los ordeños, así que ahí "desconocidos"
    // siempre daba 0. null = esta sala no lo calcula (ver salas/convencional).
    const ident = d.identificacion || null;
    const identOrd = ident ? ident.reduce((a, x) => a + x.ordenos, 0) : 0;
    const identDesc = ident ? ident.reduce((a, x) => a + x.desconocidos, 0) : 0;
    const identKg = ident ? ident.reduce((a, x) => a + x.kg_desconocidos, 0) : 0;
    // Ponderado por ordeños del día, no promedio de porcentajes: un día con
    // media sesión cargada no puede pesar igual que uno completo.
    const pctIdent = identOrd ? 100 * (identOrd - identDesc) / identOrd : null;

    const r1 = v => fmt(Math.round(10 * v) / 10);
    document.getElementById('rend-kpis').innerHTML = [
      ['Ritmo', [
        ['vacas ordeñadas por hora', ordHoraProm],
        ['litros por hora', kgHoraProm],
        [`${nomRotMin} por hora`, rotHoraProm],
        [`${nomRotMin} por sesión`, rotProm]]],
      ['Producción e identificación', [
        ['ordeños', ordTotal],
        ['kg de leche', kgTotal ? Math.round(kgTotal) : null],
        ['identificadas', pctIdent != null ? fmt(Math.round(100 * pctIdent) / 100) + '%' : 'sin dato'],
        ['ordeños sin identificar' + (ident ? ` (${fmt(Math.round(identKg))} kg)` : ''), ident ? identDesc : null]]],
      // Dos preguntas distintas: cuánto está fuera del corral UNA vaca, y cuánto estuvo funcionando la SALA (la suma de
      // las sesiones del día, no de los rodeos: sumar rodeos daba más de 24 h).
      ['Tiempo y dotación, por día', [
        ['en el ordeño, cada vaca', permPromedioGeneral != null ? r1(permPromedioGeneral) + ' h' : null],
        ['funcionando la sala', permSumaGeneral != null ? r1(permSumaGeneral) + ' h' : null],
        ['vacas por puesto', vacasPorPuestoProm],
        ['vacas por persona', vacasPorPersonaProm]]],
    ].map(([t, cifras]) => `<section><h3>${t}</h3><div>${cifras.map(([l, v]) =>
      `<p><b>${v == null ? '—' : fmt(v)}</b><span>${l}</span></p>`).join('')}</div></section>`).join('');
    const faltan = [];
    if (!personas) faltan.push('la cantidad de personas (para "vacas por persona")');
    if (!infoTambo.arreo_min) faltan.push('el arreo por sesión (hoy las horas/día en ordeño se calculan sin él, o sea de menos)');
    if (!ordenosDia) faltan.push('los ordeños por día (sin eso, un día incompleto entra al promedio y lo tira abajo)');
    // El descarte de días NUNCA es silencioso: si se dejaron días afuera hay
    // que decirlo, si no un promedio sobre 6 días se lee como si fuera sobre 7.
    const notas = [];
    if (faltan.length)
      notas.push('Falta configurar ' + faltan.join(' y ') + ' en Configuración, en «General».');
    if (diasParciales)
      notas.push(`Se dejaron afuera ${diasParciales} día(s) con menos de ${ordenosDia} `
                 + `sesiones (incompletos): los promedios por día son sobre `
                 + `${Object.keys(durPorDia).length} día(s) completo(s).`);
    document.getElementById('rend-dotacion-nota').textContent = notas.join(' ');

    chartRendProd = dibujar('chart-rend-produccion', chartRendProd, {
      type: 'bar',
      data: { labels, datasets: [{ label: 'Kg', data: sesiones.map(s => s.kg_total),
        backgroundColor: SERIES[0], maxBarThickness: 28, borderRadius: 4 }] },
      options: baseOpts(false),
    });
    const optsThroughput = optsDobleEje('ordeños/hora', 'litros/hora');
    optsThroughput.plugins.legend.display = true;
    chartRendThroughput = dibujar('chart-rend-throughput', chartRendThroughput, {
      type: 'line',
      data: { labels, datasets: [
        linea('Ordeños/hora', sesiones.map(s => s.ordenios_por_hora), SERIES[1]),
        linea('Litros/hora', sesiones.map(s => s.kg_por_hora), SERIES[3], { yAxisID: 'y1' }),
      ] },
      options: optsThroughput,
    });

    // Vueltas (rotativa) o mangadas (convencional) por hora, por sesión: ¿la sala
    // renueva lo que tiene adentro más rápido o más lento que otros días? Las
    // barras son la cantidad absoluta (cuántas en la sesión) y la línea el ritmo.
    document.getElementById('rend-vueltas-titulo').textContent = `${nomRot} por hora`;
    document.getElementById('rend-vueltas-explica').textContent = esConv
      ? 'Cuántas mangadas ordeña la sala por hora de funcionamiento, sesión por sesión.'
      : 'Cuántas vueltas completas da la plataforma por hora de funcionamiento, sesión por sesión.';
    document.getElementById('rend-vueltas-detalle').textContent = esConv
      ? 'Una mangada es cada vez que un lado se llena de vacas (se suman los dos lados): '
        + 'se mira cuándo hay al menos una vaca puesta y se corta cuando el lado se vació por más de unos segundos. '
        + 'No se usa el número de bloque de la máquina, que se fragmenta y daba cifras distintas para ordeños parecidos.'
      : 'El número de vuelta lo graba la propia máquina en cada ordeño: se cuentan las vueltas distintas '
        + 'de la sesión y se dividen por sus horas (de la primera vaca colocada a la última retirada).';
    const oVueltas = optsDobleEje(`${nomRotMin}/hora`, `${nomRotMin} en la sesión`);
    oVueltas.plugins.legend.display = true;
    chartRendVueltas = dibujar('chart-rend-vueltas', chartRendVueltas, {
      type: 'bar',
      data: { labels, datasets: [
        // Las barras (cuántas) van atenuadas y detrás: lo que se mira es el ritmo.
        { type: 'bar', label: `${nomRot} en la sesión`, yAxisID: 'y1', order: 1,
          data: sesiones.map(s => s.n_rotaciones),
          backgroundColor: SERIES[1] + '66', maxBarThickness: 26, borderRadius: 3 },
        linea(`${nomRot}/hora`, sesiones.map(s => s.rotaciones_por_hora), SERIES[4],
              { type: 'line', order: 0, borderWidth: 3, pointRadius: 4 }),
      ] },
      options: oVueltas,
    });

    // % de identificación en el tiempo: la línea es la tasa (eje izquierdo) y
    // las barras la cantidad absoluta de ordeños sin identificar (eje derecho)
    // — la tasa sola esconde si el problema son 3 ordeños o 300.
    document.getElementById('rend-ident-nota').textContent = ident ? ''
      : 'El % de identificación todavía no está disponible para este tipo de sala (ver salas/convencional.py).';
    const oIdent = optsDobleEje('% identificados', 'ordeños sin identificar');
    oIdent.plugins.legend.display = true;
    oIdent.scales.y.suggestedMin = 90;   // la tasa se mueve en un rango angosto
    oIdent.scales.y.suggestedMax = 100;
    chartRendIdent = dibujar('chart-rend-identificacion', chartRendIdent, {
      type: 'bar',
      data: { labels: conFechas((ident || []).map(x => x.fecha), (ident || []).map(x => etiquetaDia(x.fecha))), datasets: [
        { type: 'bar', label: 'Ordeños sin identificar', yAxisID: 'y1',
          data: (ident || []).map(x => x.desconocidos),
          backgroundColor: SERIES[5], maxBarThickness: 26, borderRadius: 3 },
        linea('% identificados', (ident || []).map(x => x.pct_identificacion), SERIES[2], { type: 'line' }),
      ] },
      options: oIdent,
    });

    const labelsVacas = conFechas(fechasVacas, fechasVacas.map(etiquetaDia));
    const oVacasPuesto = baseOpts(false);
    oVacasPuesto.scales.y.title = { display: true, text: 'vacas/puesto' };
    chartRendVacasPuesto = dibujar('chart-rend-vacas-puesto', chartRendVacasPuesto, {
      type: 'line',
      data: { labels: labelsVacas, datasets: [
        linea('Vacas por puesto', fechasVacas.map(f => puestos ? Math.round(10 * vacasPorDia[f] / puestos) / 10 : null), SERIES[4]),
      ] },
      options: oVacasPuesto,
    });
    const oVacasPersona = baseOpts(false);
    oVacasPersona.scales.y.title = { display: true, text: 'vacas/persona' };
    chartRendVacasPersona = dibujar('chart-rend-vacas-persona', chartRendVacasPersona, {
      type: 'line',
      data: { labels: labelsVacas, datasets: [
        linea('Vacas por persona', fechasVacas.map(f => personas ? Math.round(vacasPorDia[f] / personas) : null), SERIES[6]),
      ] },
      options: oVacasPersona,
    });

    // Horas/día en ordeño, separado por rodeo — gráfico aparte, un valor
    // por grupo (promedio de las horas diarias a lo largo del período). Usa
    // permPromPorGrupo, ya calculado arriba (misma cuenta que la tarjeta).
    const gruposOrdenados = [...gruposPerm].sort((a, b) => (permPromPorGrupo[b] ?? 0) - (permPromPorGrupo[a] ?? 0));
    const oPermGrupo = optsDobleEje('horas/día', 'vacas');
    oPermGrupo.plugins.legend.display = true;
    chartRendPermanenciaGrupo = dibujar('chart-rend-permanencia-grupo', chartRendPermanenciaGrupo, {
      type: 'bar',
      data: { labels: gruposOrdenados, datasets: [
        {
          type: 'bar', label: 'Horas/día en ordeño',
          data: gruposOrdenados.map(g => permPromPorGrupo[g] != null ? Math.round(10 * permPromPorGrupo[g]) / 10 : null),
          backgroundColor: gruposOrdenados.map((_, i) => SERIES[i % SERIES.length]),
          maxBarThickness: 40, borderRadius: 4,
        },
        linea('Vacas', gruposOrdenados.map(g => vacasPromPorGrupo[g] != null ? Math.round(vacasPromPorGrupo[g]) : null),
              SERIES[7], { yAxisID: 'y1', type: 'line' }),
      ] },
      options: oPermGrupo,
    });

    // Ordeños/hora por rodeo (velocidad de paso por la rotativa) y retiradas
    // forzadas por rodeo. `ordenios_por_hora` viene calculado del backend (ver
    // _grupos_sesion en rutina.py): los rodeos pasan en bloques, cada vuelta
    // se asigna al rodeo que la ocupa según el rodeo con el que la vaca PASÓ
    // ese día, y el tiempo del turno es la suma de sus vueltas. Se promedia
    // simple entre sesiones; las retiradas se SUMAN (es una cantidad, no una
    // tasa).
    // Se SUMAN ordeños y minutos y recién ahí se divide -- no se promedian las
    // tasas de cada sesión. Es lo mismo que hace la tabla del día del final, y
    // así los dos muestran el mismo número para la misma fecha (promediar
    // tasas le da el mismo peso a una sesión corta que a una completa).
    const ordPorGrupo = {};             // {grupo: ordeños del período}
    const minPorGrupo = {};             // {grupo: minutos de sus vueltas}
    const retiradasPorGrupo = {};       // {grupo: total retiradas forzadas del período}
    sesiones.forEach(s => (s.grupos || []).forEach(g => {
      ordPorGrupo[g.grupo] = (ordPorGrupo[g.grupo] || 0) + (g.n_ordenios || 0);
      minPorGrupo[g.grupo] = (minPorGrupo[g.grupo] || 0) + (g.bloque_min || 0);
      retiradasPorGrupo[g.grupo] = (retiradasPorGrupo[g.grupo] || 0) + (g.retiradas_forzadas || 0);
    }));
    const ordHoraPromPorGrupo = {};     // {grupo: ordeños/hora del período}
    Object.keys(ordPorGrupo).forEach(g => {
      ordHoraPromPorGrupo[g] = minPorGrupo[g] ? ordPorGrupo[g] / (minPorGrupo[g] / 60) : null;
    });
    const gruposOH = [...new Set([...Object.keys(ordHoraPromPorGrupo), ...Object.keys(retiradasPorGrupo)])]
      .sort((a, b) => (ordHoraPromPorGrupo[b] ?? 0) - (ordHoraPromPorGrupo[a] ?? 0));

    const oVacasHoraGrupo = optsDobleEje('ordeños/hora', 'retiradas forzadas');
    oVacasHoraGrupo.plugins.legend.display = true;
    chartRendVacasHoraGrupo = dibujar('chart-rend-vacas-hora-grupo', chartRendVacasHoraGrupo, {
      type: 'bar',
      data: { labels: gruposOH, datasets: [
        {
          type: 'bar', label: 'Ordeños/hora (promedio)',
          data: gruposOH.map(g => ordHoraPromPorGrupo[g] != null ? Math.round(10 * ordHoraPromPorGrupo[g]) / 10 : null),
          backgroundColor: gruposOH.map((_, i) => SERIES[i % SERIES.length]),
          maxBarThickness: 40, borderRadius: 4,
        },
        linea('Retiradas forzadas', gruposOH.map(g => retiradasPorGrupo[g] ?? 0), SERIES[7],
              { yAxisID: 'y1', type: 'line' }),
      ] },
      options: oVacasHoraGrupo,
    });

    // Ordeños/hora y retiradas forzadas, en el tiempo: un punto por día y
    // por grupo, reusando fechasPerm/gruposPerm (mismos días y mismos rodeos
    // que "Horas/día en ordeño — evolución"). Todo se SUMA entre las sesiones
    // del mismo día (ordeños, minutos de vueltas y retiradas) y la tasa se
    // saca al final, igual que en el gráfico de barras de arriba y que en la
    // tabla del día del final: así los tres muestran el mismo número para la
    // misma fecha.
    const ordeniosPorDiaGrupo = {};       // {fecha: {grupo: total ordeños de ese día}}
    const minutosPorDiaGrupo = {};        // {fecha: {grupo: minutos de sus vueltas}}
    const retiradasPorDiaGrupo = {};      // {fecha: {grupo: total retiradas de ese día}}
    sesiones.forEach(s => (s.grupos || []).forEach(g => {
      const diaOrd = ordeniosPorDiaGrupo[s.fecha] = ordeniosPorDiaGrupo[s.fecha] || {};
      diaOrd[g.grupo] = (diaOrd[g.grupo] || 0) + (g.n_ordenios || 0);
      const diaMin = minutosPorDiaGrupo[s.fecha] = minutosPorDiaGrupo[s.fecha] || {};
      diaMin[g.grupo] = (diaMin[g.grupo] || 0) + (g.bloque_min || 0);
      const diaRF = retiradasPorDiaGrupo[s.fecha] = retiradasPorDiaGrupo[s.fecha] || {};
      diaRF[g.grupo] = (diaRF[g.grupo] || 0) + (g.retiradas_forzadas || 0);
    }));

    // Valor de un rodeo en un día, SIN redondear -- se reusa para dibujar la
    // línea del rodeo y para promediar entre rodeos (si se promediara sobre
    // el número ya redondeado, el promedio arrastraría un redondeo doble).
    const ordeniosHoraDia = (f, g) => {
      const min = (minutosPorDiaGrupo[f] || {})[g];
      return min ? (ordeniosPorDiaGrupo[f] || {})[g] / (min / 60) : null;
    };
    const colorProm = css('--text-primary');
    const promedioOHPara = (gruposActivos) => fechasPerm.map(f => {
      const v = promediar(gruposActivos.map(g => ordeniosHoraDia(f, g)).filter(v => v != null));
      return v != null ? Math.round(10 * v) / 10 : null;
    });

    const datasetsOH = gruposPerm.map((g, i) => linea(g, fechasPerm.map(f => {
      const v = ordeniosHoraDia(f, g);
      return v != null ? Math.round(10 * v) / 10 : null;
    }), SERIES[i % SERIES.length]));
    // Promedio simple entre los rodeos VISIBLES (no ponderado por tamaño de
    // rodeo) -- línea propia, más gruesa y de color neutro para que se lea
    // como el agregado y no como un rodeo más. Se recalcula en el onClick de
    // la leyenda de más abajo cada vez que se prende/apaga un rodeo, para que
    // siempre refleje el promedio de lo que está tildado en ese momento.
    const datasetPromedioOH = linea('Promedio', promedioOHPara(gruposPerm), colorProm,
      { borderWidth: 3, pointRadius: 3, borderDash: [6, 3] });

    const oOrdeniosHoraEvol = baseOpts(true);
    oOrdeniosHoraEvol.scales.y.title = { display: true, text: 'ordeños/hora' };
    oOrdeniosHoraEvol.plugins.legend.onClick = (e, legendItem, legend) => {
      const ci = legend.chart;
      const idx = legendItem.datasetIndex;
      ci.isDatasetVisible(idx) ? ci.hide(idx) : ci.show(idx);
      // Los datasets de rodeo son los primeros gruposPerm.length, en el mismo
      // orden -- ver datasetsOH más arriba.
      const gruposActivos = gruposPerm.filter((g, i) => ci.isDatasetVisible(i));
      datasetPromedioOH.data = promedioOHPara(gruposActivos);
      ci.update();
    };
    chartRendOrdeniosHoraEvolucion = dibujar('chart-rend-ordenios-hora-evolucion', chartRendOrdeniosHoraEvolucion, {
      type: 'line',
      data: { labels: conFechas(fechasPerm, fechasPerm.map(etiquetaDia)), datasets: [...datasetsOH, datasetPromedioOH] },
      options: oOrdeniosHoraEvol,
    });

    // % de un rodeo en un día, SIN redondear -- se reusa para la línea del
    // rodeo y para el promedio entre rodeos.
    const pctRetiradasDia = (f, g) => {
      const ord = (ordeniosPorDiaGrupo[f] || {})[g];
      const ret = (retiradasPorDiaGrupo[f] || {})[g];
      return ord ? 100 * ret / ord : null;
    };
    const promedioPctPara = (gruposActivos) => fechasPerm.map(f => {
      const v = promediar(gruposActivos.map(g => pctRetiradasDia(f, g)).filter(v => v != null));
      return v != null ? Math.round(10 * v) / 10 : null;
    });

    // SOLO el porcentaje. La cantidad absoluta iba antes en una línea punteada
    // sobre un segundo eje, y con seis rodeos eran doce líneas encimadas: no
    // se leía nada. El total por rodeo ya está en el gráfico de barras de más
    // arriba, que es donde se compara cantidad.
    const datasetsPct = gruposPerm.map((g, i) => linea(g, fechasPerm.map(f => {
      const v = pctRetiradasDia(f, g);
      return v != null ? Math.round(10 * v) / 10 : null;
    }), SERIES[i % SERIES.length]));
    const datasetPromedioPct = linea('Promedio', promedioPctPara(gruposPerm), colorProm,
      { borderWidth: 3, pointRadius: 3, borderDash: [6, 3] });

    const oRetiradasEvol = baseOpts(true);
    oRetiradasEvol.scales.y.title = { display: true, text: '% de los ordeños' };
    oRetiradasEvol.plugins.legend.onClick = (e, legendItem, legend) => {
      const ci = legend.chart;
      const idx = legendItem.datasetIndex;
      ci.isDatasetVisible(idx) ? ci.hide(idx) : ci.show(idx);
      const gruposActivos = gruposPerm.filter((g, i) => ci.isDatasetVisible(i));
      datasetPromedioPct.data = promedioPctPara(gruposActivos);
      ci.update();
    };
    chartRendRetiradasEvolucion = dibujar('chart-rend-retiradas-evolucion', chartRendRetiradasEvolucion, {
      type: 'line',
      data: { labels: conFechas(fechasPerm, fechasPerm.map(etiquetaDia)),
              datasets: [...datasetsPct, datasetPromedioPct] },
      options: oRetiradasEvol,
    });

    // Vacas/hora de la SALA, una línea por turno de ordeñe. Es el dato
    // verificado exacto contra el reporte de DelPro (313, 303 y 265 en el
    // 06/07/2026), y acá SÍ es una velocidad real: la de la plataforma, que
    // es de quien es. Separado por turno para poder comparar la ronda de la
    // madrugada contra la del mediodía y la de la tarde -- por rodeo no se
    // puede, todos comparten las mismas vueltas (ver el gráfico de vacas por
    // vuelta más arriba).
    const turnos = [...new Set(sesiones.map(s => s.sesion))].sort((a, b) => a - b);
    const fechasSes = [...new Set(sesiones.map(s => s.fecha))].sort();
    const ordHoraTurno = {};   // {turno: {fecha: ordeños/hora}}
    sesiones.forEach(s => {
      (ordHoraTurno[s.sesion] = ordHoraTurno[s.sesion] || {})[s.fecha] = s.ordenios_por_hora;
    });
    const oVacasHoraSala = baseOpts(true);
    oVacasHoraSala.scales.y.title = { display: true, text: 'vacas/hora' };
    chartRendVacasHoraSala = dibujar('chart-rend-vacas-hora-sala', chartRendVacasHoraSala, {
      type: 'line',
      data: { labels: conFechas(fechasSes, fechasSes.map(etiquetaDia)), datasets: [
        ...turnos.map((t, i) => linea(`${t}º ordeñe`,
          fechasSes.map(f => (ordHoraTurno[t] || {})[f] ?? null), SERIES[i % SERIES.length])),
        linea('Promedio del día', fechasSes.map(f => {
          const v = promediar(turnos.map(t => (ordHoraTurno[t] || {})[f]).filter(x => x != null));
          return v != null ? Math.round(10 * v) / 10 : null;
        }), colorProm, { borderWidth: 3, pointRadius: 3, borderDash: [6, 3] }),
      ] },
      options: oVacasHoraSala,
    });

    // Retiradas forzadas en crudo: una fila por día, una columna por rodeo y
    // sesión. Es un CONTEO, así que se suma (a diferencia de los ordeños/hora
    // de más arriba, que son una tasa y hay que rearmarla).
    //
    // ACÁ SE USA EL CRITERIO DE DELPRO, no el de los gráficos de arriba:
    // `retiradas_grupo_actual` reparte por el rodeo en el que la vaca está HOY
    // (ver _retiradas_grupo_actual en rutina.py), que es como lo hace su
    // reporte; los gráficos usan el rodeo con el que pasó ESE día. Esta tabla
    // existe para compararse contra DelPro, así que tiene que dar igual que
    // DelPro -- verificado celda por celda del 28/07 al 04/08/2026.
    const rfPorDia = {};   // {fecha: {grupo: {sesion: retiradas}}}
    sesiones.forEach(s => Object.entries(s.retiradas_grupo_actual || {}).forEach(([grupo, n]) => {
      const dia = rfPorDia[s.fecha] = rfPorDia[s.fecha] || {};
      const gr = dia[grupo] = dia[grupo] || {};
      gr[s.sesion] = (gr[s.sesion] || 0) + n;
    }));
    // Las columnas salen de esta tabla, no de `gruposPerm`: los dos criterios
    // pueden no traer exactamente los mismos rodeos. Se respeta el orden de
    // los gráficos para los que están en ambos, y los que solo aparecen acá
    // van al final.
    const gruposRF = [...new Set(Object.values(rfPorDia).flatMap(d => Object.keys(d)))]
      .sort((a, b) => {
        const ia = gruposPerm.indexOf(a), ib = gruposPerm.indexOf(b);
        if (ia !== ib) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
        return a.localeCompare(b);
      });
    // null (no 0) cuando el rodeo no pasó: son cosas distintas y la tabla las
    // muestra distinto — un cero real dice que pasó y no hubo retiradas.
    const rfSumar = lista => {
      const v = lista.filter(x => x != null);
      return v.length ? v.reduce((a, b) => a + b, 0) : null;
    };
    const rfCelda = (f, g, t) => ((rfPorDia[f] || {})[g] || {})[t];
    const rfTotalGrupo = (f, g) => rfSumar(turnos.map(t => rfCelda(f, g, t)));
    const rfFechas = [...fechasSes].sort().reverse();   // el día más nuevo arriba
    // Cada rodeo arranca con una línea de su color, el MISMO que usa en los
    // gráficos de arriba: con seis rodeos por tres sesiones la tabla es ancha y
    // sin eso no se ve dónde termina uno y empieza el otro.
    const rfBorde = i => `border-left:2px solid ${varSerie(i)}`;
    const rfNum = v => v == null ? '—' : fmt(v);
    const rfFila = (etq, celda, totalGrupo, totalFila, negrita) => {
      const peso = negrita ? ';font-weight:600' : '';
      return `<tr>
        <td${negrita ? ' style="font-weight:600"' : ''}>${etq}</td>
        ${gruposRF.map((g, i) =>
          turnos.map((t, j) =>
            `<td style="text-align:right${j === 0 ? ';' + rfBorde(i) : ''}${peso}">${rfNum(celda(g, t))}</td>`
          ).join('') +
          `<td style="text-align:right;font-weight:600">${rfNum(totalGrupo(g))}</td>`
        ).join('')}
        <td style="text-align:right;font-weight:600">${rfNum(totalFila())}</td>
      </tr>`;
    };
    document.getElementById('rend-retiradas-tabla').innerHTML = gruposRF.length ? `
      <table>
        <thead>
          <tr>
            <th rowspan="2">Día</th>
            ${gruposRF.map((g, i) =>
              `<th colspan="${turnos.length + 1}" style="text-align:center;${rfBorde(i)}">${escHtml(g)}</th>`
            ).join('')}
            <th rowspan="2" style="text-align:right">Total del día</th>
          </tr>
          <tr>
            ${gruposRF.map((g, i) =>
              turnos.map((t, j) =>
                `<th style="text-align:right${j === 0 ? ';' + rfBorde(i) : ''}">${t}º</th>`
              ).join('') + '<th style="text-align:right">TOTAL</th>'
            ).join('')}
          </tr>
        </thead>
        <tbody>
          ${rfFechas.map(f => rfFila(etiquetaDia(f),
            (g, t) => rfCelda(f, g, t),
            g => rfTotalGrupo(f, g),
            () => rfSumar(gruposRF.map(g => rfTotalGrupo(f, g))))).join('')}
          ${rfFila('Total del período',
            (g, t) => rfSumar(rfFechas.map(f => rfCelda(f, g, t))),
            g => rfSumar(rfFechas.map(f => rfTotalGrupo(f, g))),
            () => rfSumar(rfFechas.flatMap(f => gruposRF.map(g => rfTotalGrupo(f, g)))), true)}
        </tbody>
      </table>` : '';

    // La misma tabla, en el TIEMPO: un punto por día y una línea por rodeo.
    // Se probó apilada por rodeo (una barra por rodeo con sus tres sesiones) y
    // no sirve: contesta "quién retira más", no "cuándo empeoró", que es lo
    // que se necesita para engancharlo con un cambio de rutina o de gente.
    //
    // Por qué un SELECTOR de sesión y no las 18 series juntas: seis rodeos por
    // tres ordeñes es ilegible, y además el 1º y el 3º no se parecen (el 1º
    // retira ~40% más), así que sumados se tapan entre ellos. Con el selector
    // se compara la misma sesión entre rodeos, que es la comparación que cierra.
    const rfFechasAsc = [...rfFechas].sort();   // acá sí cronológico, es una evolución
    const sel = document.getElementById('rend-rf-sesion');
    // Las opciones se arman una sola vez por carga, conservando lo elegido: el
    // rango puede cambiar la cantidad de sesiones del día.
    const seleccionPrevia = sel.value;
    sel.innerHTML = ['<option value="">Todas (suma del día)</option>']
      .concat(turnos.map(t => `<option value="${t}">${t}º ordeñe</option>`)).join('');
    sel.value = turnos.map(String).includes(seleccionPrevia) ? seleccionPrevia : '';

    const rfValor = (f, g) => {
      const t = sel.value;
      return t ? rfCelda(f, g, +t) : rfTotalGrupo(f, g);
    };
    // Promedio de los rodeos TILDADOS, día por día (no un promedio del período
    // aplanado): así la línea sigue la evolución y se recalcula al apagar un
    // rodeo en la leyenda, igual que en los gráficos de más arriba.
    const rfPromedioPara = (gruposActivos) => rfFechasAsc.map(f => {
      const v = gruposActivos.map(g => rfValor(f, g)).filter(x => x != null);
      return v.length ? Math.round(10 * v.reduce((a, b) => a + b, 0) / v.length) / 10 : null;
    });

    function pintarRFEvolucion() {
      const datasets = gruposRF.map((g, i) =>
        linea(g, rfFechasAsc.map(f => rfValor(f, g) ?? null), SERIES[i % SERIES.length]));
      const prom = linea('Promedio', rfPromedioPara(gruposRF), colorProm,
        { borderWidth: 3, pointRadius: 3, borderDash: [6, 3] });
      const oRF = baseOpts(true);
      oRF.scales.y.title = { display: true, text: 'retiradas forzadas' };
      oRF.plugins.legend.onClick = (e, legendItem, legend) => {
        const ci = legend.chart;
        const idx = legendItem.datasetIndex;
        ci.isDatasetVisible(idx) ? ci.hide(idx) : ci.show(idx);
        // Los datasets de rodeo son los primeros gruposRF.length, en orden.
        prom.data = rfPromedioPara(gruposRF.filter((g, i) => ci.isDatasetVisible(i)));
        ci.update();
      };
      chartRendRetiradasGrupoSesion = dibujar('chart-rend-retiradas-grupo-sesion',
        chartRendRetiradasGrupoSesion, {
          type: 'line',
          data: { labels: conFechas(rfFechasAsc, rfFechasAsc.map(etiquetaDia)), datasets: [...datasets, prom] },
          options: oRF,
        });
      document.getElementById('rend-rf-nota').textContent = sel.value
        ? `Solo el ${sel.value}º ordeñe de cada día.`
        : 'Suma de las sesiones del día — para separar por ordeñe, elegí una arriba.';
    }
    // `onchange` y no addEventListener: cargarRendimiento corre en cada
    // consulta y con addEventListener se irían apilando handlers repetidos.
    sel.onchange = pintarRFEvolucion;
    pintarRFEvolucion();

    // Cruce contra la rutina de esos mismos días. Sin await: tarda y puede no
    // estar disponible, y el resto de la pantalla no tiene por qué esperarlo.
    cargarRetiradasVsRutina(desde, hasta,
      f => rfSumar(gruposRF.map(g => rfTotalGrupo(f, g))));

    // Horas/día en ordeño, en el tiempo: un punto por día y por grupo —
    // ya es la suma de las sesiones de ese día (permPorDiaGrupo, armado
    // arriba), no hace falta promediar de nuevo acá.
    const oPerm = baseOpts(true);
    oPerm.scales.y.title = { display: true, text: 'horas' };
    chartRendPermanencia = dibujar('chart-rend-permanencia', chartRendPermanencia, {
      type: 'line',
      data: { labels: conFechas(fechasPerm, fechasPerm.map(etiquetaDia)), datasets: gruposPerm.map((g, i) =>
        linea(g, fechasPerm.map(f => {
          const v = permPorDiaGrupo[f][g];
          return v != null ? Math.round(10 * v) / 10 : null;
        }), SERIES[i % SERIES.length])) },
      options: oPerm,
    });

    // La misma cuenta del gráfico, abierta paso a paso. Se arma desde
    // `detallePerm`, que se llenó junto con `permPorDiaGrupo`: es literalmente
    // el mismo dato, así que la tabla no puede discrepar del gráfico.
    document.getElementById('rend-perm-arreo-nota').textContent = arreoMin
      ? ` El arreo configurado es de ${arreoMin} min por sesión.`
      : ' ⚠ No hay arreo configurado (se carga en Configuración, en «General»): las horas salen de menos.';
    const filasPerm = Object.values(detallePerm).map(d => {
      const perm = d.permanencias.reduce((a, b) => a + b, 0);
      const arreo = arreoMin * d.permanencias.length;
      const totalDia = Object.values(permPorDiaGrupo[d.fecha] || {}).reduce((a, b) => a + b, 0);
      return {
        fecha: d.fecha,
        grupo: d.grupo,
        sesiones: d.permanencias.length,
        vacas: Math.round(promediar(d.vacas) || 0),
        ventanas: d.permanencias.map(p => Math.round(p)).join(' + '),
        espera: Math.round(perm / 2),
        arreo,
        horas: Math.round(10 * ((perm / 2 + arreo) / 60)) / 10,
        // Se repite en todas las filas del mismo día a propósito: así el total
        // se ve al lado de cada rodeo sin tener que sumar a mano ni romper el
        // filtro/orden de la tabla con una fila especial.
        total_dia: Math.round(10 * totalDia) / 10,
      };
    }).sort((a, b) => (b.fecha.localeCompare(a.fecha)) || a.grupo.localeCompare(b.grupo));
    tablaInteractiva('rend-perm-tabla', [
      { clave: 'fecha', titulo: 'Día' },
      { clave: 'grupo', titulo: 'Rodeo' },
      { clave: 'sesiones', titulo: 'Sesiones', tipo: 'num' },
      { clave: 'vacas', titulo: 'Vacas', tipo: 'num' },
      { clave: 'ventanas', titulo: 'Ventana en sala por sesión (min)' },
      { clave: 'espera', titulo: 'Espera de la vaca (mitad, min)', tipo: 'num' },
      { clave: 'arreo', titulo: 'Arreo del día (min)', tipo: 'num' },
      { clave: 'horas', titulo: 'Horas/día del rodeo', tipo: 'num' },
      { clave: 'total_dia', titulo: 'Total del día (todos los rodeos)', tipo: 'num' },
    ], filasPerm, { orden: 'fecha' });

    const dia = f => opDia(f).replace('-', '/');
    info.textContent = `${sesiones.length} ${sesiones.length === 1 ? 'ordeño' : 'ordeños'} entre el ${dia(desde)} y el ${dia(hasta)}.` +
      (d.truncated ? ' ⚠ Datos truncados por volumen, probá un rango más corto.' : '');
  } catch (e) {
    if (tambo !== tamboActual) return;
    if (e.calentando) { info.textContent = e.message; rendReintento = setTimeout(cargarRendimiento, 4000); return; }
    info.textContent = 'Error: ' + e.message;
    cuerpo.hidden = true;
  }
}
document.getElementById('rend-aplicar').addEventListener('click', cargarRendimiento);

