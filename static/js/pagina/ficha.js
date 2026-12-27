// --- Ficha Animal: búsqueda individual por RP ------------------------------
let chartFichaProd = null, chartFichaBcs = null, chartFichaTest = null;   // el de los test es una lista de gráficos

// La edad hoy, o el día en que salió del tambo.
function edadTexto(nacimientoISO, hastaISO) {
  if (!nacimientoISO) return '—';
  const nac = new Date(nacimientoISO + 'T00:00:00'), hasta = hastaISO ? new Date(hastaISO + 'T00:00:00') : new Date();
  let meses = (hasta.getFullYear() - nac.getFullYear()) * 12 + (hasta.getMonth() - nac.getMonth());
  if (hasta.getDate() < nac.getDate()) meses--;
  const a = Math.floor(meses / 12), m = meses % 12;
  return [a ? `${a} año${a === 1 ? '' : 's'}` : '', m || !a ? `${m} mes${m === 1 ? '' : 'es'}` : ''].filter(Boolean).join(' y ');
}

// Los textos ya redactados que manda el servidor, escapados y con las fechas y los números como se leen acá.
const fichaTexto = s => escHtml(String(s ?? '')
  .replace(/\d{4}-\d{2}-\d{2}/g, f => valorTarea(f))
  .replace(/(\d)\.(\d)/g, '$1,$2')
  .replace(/(\S+) (\p{L}+)\(s\)/gu, (_, n, que) => `${n} ${que}${n === '1' ? '' : 's'}`)
  .replace(/`AnimalDaily`/g, 'DelPro').replace(/ (?:—|·) /g, ', ').replace(/^-> /, 'Nuevo: ').replace(/ -> /g, ' a '));

function pintarFichaInfo(info) {
  document.getElementById('ficha-titulo').textContent = `Vaca ${info.rp}`;
  // Un número lo puede haber tenido más de un animal: se dice cuál es el de esta ficha (ficha_animal.el_animal).
  const notas = [];
  if (info.salida) notas.push(`Este animal salió del tambo el ${valorTarea(info.salida)}.`);
  if (info.con_este_numero > 1) notas.push(`El número ${info.rp} lo tuvieron ${info.con_este_numero} animales: ` +
    `se muestra ${info.salida ? 'el último que salió' : 'el que sigue en el tambo'}.`);
  const nota = document.getElementById('ficha-nota');
  nota.textContent = notas.join(' ');
  nota.hidden = !notas.length;
  const kg = v => v == null ? '—' : `${fmtDec(v, 1)} kg`, dia = v => v ? valorTarea(v) : '—';
  const grupos = [
    ['Quién es', [
      ['Rodeo', info.grupo ? `${info.grupo}${info.grupo_num == null ? '' : ` (grupo ${info.grupo_num})`}` : '—'],
      [info.salida ? 'Edad al salir' : 'Edad', edadTexto(info.nacimiento, info.salida)],
      ['Nacimiento', dia(info.nacimiento)],
      ['Lactancia', info.lactancia ?? '—'],
    ]],
    ['Leche', [
      ['Días en leche', info.del ?? '—'],
      // La producción de un día se rotula con su fecha.
      [`Producción del ${info.fecha_ayer ? valorTarea(info.fecha_ayer) : 'último día'}`, kg(info.produccion_ayer)],
      ['Promedio por ordeño, 7 días', kg(info.produccion_media_7d)],
      ['Últimas células somáticas', info.ultimo_rcs == null ? '—' : `${fmt(Math.round(info.ultimo_rcs * 1000))}, el ${dia(info.fecha_rcs)}`],
    ]],
    ['Reproducción', [
      ['Estado', info.reproductivo && info.reproductivo !== '-' ? info.reproductivo : '—'],
      ['Último parto', dia(info.ultimo_parto)],
      ['Último celo', dia(info.ultimo_celo)],
      ['Última inseminación', dia(info.ultima_inseminacion)],
      ['Próximo control de gestación', dia(info.control_gestacion_esperado)],
    ]],
  ];
  document.getElementById('ficha-info-grid').innerHTML = grupos.map(([titulo, filas]) =>
    `<section class="rend-g"><h3>${escHtml(titulo)}</h3><dl class="fic-datos">${filas.map(([l, v]) =>
      `<div><dt>${escHtml(l)}</dt><dd>${escHtml(v)}</dd></div>`).join('')}</dl></section>`).join('');
}

// --- Panel de herencia de la ficha ------------------------------------------
// Un bloque por ancestro, con su aporte de genes, la CLASE de dato (genético
// del catálogo vs. fenotípico de la base) y el detalle de salud y producción.
const PROD_LABEL = {
  pta_leche: 'Leche (PTA)', pta_grasa: 'Grasa (PTA)', pta_proteina: 'Proteína (PTA)',
  tpi: 'TPI', merito_neto: 'Mérito neto, US$',
  lactancias: 'Lactancias', kg_dia_prom: 'Kg por día, promedio', kg_dia_max: 'Mejor día, kg',
};

// Fecha y hora corta, en el formato de acá: "30/07 14:35".
function fechaHora(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return String(iso || '');
  const p = n => String(n).padStart(2, '0');
  return `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

