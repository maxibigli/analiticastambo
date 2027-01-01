// Los días de «Chequeo de máquina» (y del trabajo que se hizo después), marcados en los gráficos que van por día.
// Un gráfico de Chart.js los muestra si sus etiquetas se arman con `conFechas`; Unidades dibuja los suyos con `marcasChequeo`.
let marcasChequeoLeidas = { tambo: null, lista: [] };

// Las marcas del tambo elegido: [{ dia: 'AAAA-MM-DD', que: 'Chequeo' | 'Trabajo' }]. La primera vez devuelve vacío y las pide; al llegar avisa
// con el evento «marcas-chequeo». Quien no ve la página del chequeo no las pide.
function marcasChequeo() {
  if (marcasChequeoLeidas.tambo !== tamboActual && tamboActual && PAGINAS_VISIBLES.includes('chequeo')) {
    const tambo = tamboActual, leidas = marcasChequeoLeidas = { tambo, lista: [] };
    pedirJSON('/api/chequeos/dias?tambo=' + encodeURIComponent(tambo)).then(r => {
      if (leidas !== marcasChequeoLeidas) return;          // se cambió de tambo o se volvió a pedir
      leidas.lista = r.marcas;
      if (!r.marcas.length) return;
      Object.values(Chart.instances).forEach(c => { if (c.data.labels?.fechas) c.draw(); });
      document.dispatchEvent(new Event('marcas-chequeo'));
    }).catch(() => {});                                    // sin las marcas, el gráfico sirve igual
  }
  return marcasChequeoLeidas.tambo === tamboActual ? marcasChequeoLeidas.lista : [];
}
const olvidarMarcasChequeo = () => { marcasChequeoLeidas = { tambo: null, lista: [] }; };

// Las etiquetas de un gráfico por día, con la fecha de cada una.
function conFechas(fechas, etiquetas) { return Object.assign(etiquetas, { fechas }); }

// Dónde cae `dia` entre las fechas del gráfico: 2 es justo la tercera, 1,5 a mitad de camino (un gráfico puede traer un punto por semana).
// null: no está en el período.
function lugarDelDia(fechas, dia) {
  const exacto = fechas.indexOf(dia);
  if (exacto >= 0) return exacto;
  for (let i = 1; i < fechas.length; i++) {
    const [a, b] = [fechas[i - 1], fechas[i]];
    if ((a < dia && dia < b) || (b < dia && dia < a)) return i - 1 + (Date.parse(dia) - Date.parse(a)) / (Date.parse(b) - Date.parse(a));
  }
  return null;
}

Chart.register({
  id: 'marcasChequeo',
  afterDraw(chart) {
    const fechas = chart.data.labels?.fechas, x = chart.scales.x;
    if (!fechas?.length || !x) return;
    const { ctx, chartArea: { top, bottom, left, right } } = chart;
    let libre = -Infinity;
    const porDia = new Map();                               // el chequeo y el trabajo del mismo día van en un solo rótulo
    for (const m of marcasChequeo()) porDia.set(m.dia, porDia.has(m.dia) ? `${porDia.get(m.dia)} y ${m.que.toLowerCase()}` : m.que);
    for (const [dia, que] of [...porDia].sort((a, b) => a[0] < b[0] ? -1 : 1)) {
      const k = lugarDelDia(fechas, dia);
      if (k == null) continue;
      const i = Math.floor(k), desde = x.getPixelForValue(i), px = k > i ? desde + (x.getPixelForValue(i + 1) - desde) * (k - i) : desde;
      ctx.save();
      ctx.strokeStyle = ctx.fillStyle = css('--text-primary');
      ctx.globalAlpha = .75;
      ctx.setLineDash(que !== 'Trabajo' ? [5, 4] : [2, 3]);
      ctx.beginPath(); ctx.moveTo(px, top); ctx.lineTo(px, bottom); ctx.stroke();
      ctx.font = `600 11px ${css('--lac-font-body') || 'system-ui, sans-serif'}`;
      const ancho = ctx.measureText(que).width, izq = px + ancho + 8 > right ? px - ancho - 5 : px + 5;
      if (izq > libre && izq >= left) { ctx.textBaseline = 'top'; ctx.fillText(que, izq, top + 2); libre = izq + ancho + 6; }
      ctx.restore();
    }
  },
});
