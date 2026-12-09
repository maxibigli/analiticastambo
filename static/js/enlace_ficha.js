/* El número de la vaca (RP) en un listado abre su ficha. Lo carga templates/index.html; el modo de uso:
   - En los listados: enlaceRP(valor). Es un enlace de verdad a «#ficha/<número>» (la página Ficha Animal de esa vaca), así que
     «Atrás» del navegador vuelve al listado. Quien no tiene esa página ve la ventana con su historial (ver index.html).
   - En las pantallas en vivo (rotativa y sala): botonRP(valor, puesto), que abre la ventana de la vaca sin dejar el ordeño
     (la escucha hvEnlazar, de historial_vaca.js).
   Las dos devuelven null si el valor no es el número de una vaca: quien llama muestra lo que mostraba. */

// Entero mayor que cero (0 = sin identificar, -1 = nacida muerta); si no, null. Los listados genéricos lo traen como texto.
function numeroDeVaca(valor) {
  const t = String(valor ?? '').trim();
  return /^\d+$/.test(t) && Number(t) > 0 ? Number(t) : null;
}

// En los listados genéricos (tareas, consultas, respuestas de la IA) la vaca viene en una columna con uno de estos nombres.
function esColumnaDeVaca(nombre) {
  return ['rp', 'vaca'].includes(String(nombre ?? '').trim().toLowerCase());
}

const tituloRP = rp => `Ver la ficha de la vaca ${rp}`;

function enlaceRP(valor) {
  const rp = numeroDeVaca(valor);
  return rp == null ? null : `<a class="rp-link" href="#ficha/${rp}" data-ficha="${rp}" title="${tituloRP(rp)}">${rp}</a>`;
}

// `puesto`: dónde está ahora, para que la ventana muestre también lo de este ordeño; sin él, solo su historial.
function botonRP(valor, puesto) {
  const rp = numeroDeVaca(valor);
  if (rp == null) return null;
  const abre = puesto != null ? `data-p="${Number(puesto)}"` : `data-rp="${rp}"`;
  return `<button type="button" class="rp-link" ${abre} title="${tituloRP(rp)}">${rp}</button>`;
}
