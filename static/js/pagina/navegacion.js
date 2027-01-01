// ---------------------------------------------------------------------------
// Navegación entre páginas (sidebar): cada sección carga sus datos recién la
// primera vez que se visita — esta base SQL es lenta, no tiene sentido pedir
// las 6 secciones de una si el usuario solo quiere ver una.
// ---------------------------------------------------------------------------
// Varias secciones dejaron de ser páginas del menú y pasaron a ser PESTAÑAS
// dentro de otra: 'rendimiento'/'flujos'/'evolucion' en 'rutina', y
// 'proyeccion' en 'repro'. Siguen existiendo como PERMISOS en
// auth.PAGINAS_POR_ROL, que es lo que decide si cada pestaña se dibuja.
const PAGINAS = ['dashboard', 'consultas', 'informes', 'comparar', 'tablero', 'ordeno', 'sala_cms', 'rutina', 'chequeo', 'produccion', 'repro', 'alimentacion', 'entregas', 'rentabilidad', 'salud', 'ficha', 'iot', 'tareas', 'checklist', 'sensehub', 'configuracion']
  .filter(p => PAGINAS_VISIBLES.includes(p));

// Id viejo -> dónde vive ahora. `irAPagina` lo traduce para que un favorito,
// un link pegado en un chat o un salto del Tablero sigan funcionando: sin
// esto caerían al dashboard por el fallback de "página desconocida". El
// Tablero tiene SIETE indicadores que saltan a 'rendimiento'.
const PAGINAS_MUDADAS = {
  rendimiento: { pagina: 'rutina', tab: 'rendimiento' },
  flujos:      { pagina: 'rutina', tab: 'flujos' },
  evolucion:   { pagina: 'rutina', tab: 'evolucion' },
  proyeccion:  { pagina: 'repro',  tab: 'proyeccion' },
};
const paginasCargadas = new Set();
let paginaActual = null;

// Arranque a pedido de las secciones pesadas. En vez de largarse a calcular
// apenas se entra —y encolarse detrás de lo que ya esté corriendo— muestran un
// botón. Las de uso diario (dashboard, ordeño, tareas) siguen automáticas:
// ponerles un botón haría incómodo el uso cotidiano.
function activarAPedido(contId, fn, titulo, detalle) {
  const cont = document.getElementById(contId);
  if (!cont) { fn(); return; }
  cont.innerHTML = `<div class="activar-caja">
      <button class="secundario" type="button">▶ Calcular ${titulo}</button>
      <span class="aviso">${detalle || ''}</span>
    </div>`;
  cont.querySelector('button').addEventListener('click', () => {
    cont.innerHTML = '';
    fn();
  });
}

const DEMORA = 'Consulta pesada: puede tardar un rato la primera vez, después queda en memoria.';

