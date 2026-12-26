// --- Ficha Animal: búsqueda individual por RP ------------------------------
let chartFichaProd = null, chartFichaBcs = null, chartFichaTest = null;

function edadTexto(nacimientoISO) {
  if (!nacimientoISO) return '—';
  const nac = new Date(nacimientoISO + 'T00:00:00');
  const hoy = new Date();
  let meses = (hoy.getFullYear() - nac.getFullYear()) * 12 + (hoy.getMonth() - nac.getMonth());
  if (hoy.getDate() < nac.getDate()) meses--;
  return `${Math.floor(meses / 12)} a, ${meses % 12} m`;
}

function pintarFichaInfo(info) {
  document.getElementById('ficha-titulo').textContent = `Vaca ${info.rp}`;
  // Un número lo puede haber tenido más de un animal: se dice cuál es el de esta ficha (ficha_animal.el_animal).
  const notas = [];
  if (info.salida) notas.push(`Este animal salió del tambo el ${new Date(info.salida + 'T00:00:00')
    .toLocaleDateString('es-AR', { weekday: 'short', day: '2-digit', month: '2-digit', year: 'numeric' })}.`);
  if (info.con_este_numero > 1) notas.push(`El número ${info.rp} lo tuvieron ${info.con_este_numero} animales: ` +
    `se muestra ${info.salida ? 'el último que salió' : 'el que sigue en el tambo'}.`);
  const nota = document.getElementById('ficha-nota');
  nota.textContent = notas.join(' ');
  nota.hidden = !notas.length;
  // La producción de un día se rotula con su fecha. Sin `fecha_ayer` (el programa todavía sin reiniciar), la del reloj de acá.
  const diaProduccion = info.fecha_ayer ? new Date(info.fecha_ayer + 'T00:00:00') : new Date(Date.now() - 864e5);
  const dosCifras = n => String(n).padStart(2, '0');
  const filas = [
    ['Grupo', info.grupo ? `${info.grupo_num} · ${info.grupo}` : '—'],
    ['Edad', edadTexto(info.nacimiento)],
    ['Lactancia', fmt(info.lactancia)],
    ['DEL (días en ordeño)', info.del == null ? '—' : fmt(info.del)],
    ['Estado reproductivo', info.reproductivo || '—'],
    ['Último parto', info.ultimo_parto || '—'],
    ['Control de gestación esperado', info.control_gestacion_esperado || '—'],
    ['Producción media (7 días)', info.produccion_media_7d == null ? '—' : fmt(info.produccion_media_7d) + ' kg'],
    [`Producción del ${diaProduccion.toLocaleDateString('es-AR', { weekday: 'short' })} ${dosCifras(diaProduccion.getDate())}/${dosCifras(diaProduccion.getMonth() + 1)}`,
     info.produccion_ayer == null ? '—' : fmt(info.produccion_ayer) + ' kg'],
    ['Último RCS', info.ultimo_rcs == null ? '—' : `${fmt(Math.round(info.ultimo_rcs * 1000))} (${info.fecha_rcs})`],
    ['Último celo', info.ultimo_celo || '—'],
    ['Última inseminación', info.ultima_inseminacion || '—'],
  ];
  document.getElementById('ficha-info-grid').innerHTML = filas.map(([l, v]) =>
    `<div class="tile"><div class="label">${l}</div><div class="value" style="font-size:17px">${v}</div></div>`).join('');
}

// --- Panel de herencia de la ficha ------------------------------------------
// Un bloque por ancestro, con su aporte de genes, la CLASE de dato (genético
// del catálogo vs. fenotípico de la base) y el detalle de salud y producción.
const PROD_LABEL = {
  pta_leche: 'Leche (PTA)', pta_grasa: 'Grasa (PTA)', pta_proteina: 'Proteína (PTA)',
  tpi: 'TPI', merito_neto: 'Mérito Neto US$',
  lactancias: 'Lactancias', kg_dia_prom: 'kg/día promedio', kg_dia_max: 'mejor día (kg)',
};

// Fecha y hora corta, en el formato de acá: "30/07 14:35".
function fechaHora(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return String(iso || '');
  const p = n => String(n).padStart(2, '0');
  return `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

