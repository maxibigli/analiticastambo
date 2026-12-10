// Pruebas de lo que no toca la pantalla en static/js/comparar.js. Las corre tests/test_comparar.py.
//
//     node tests/js/comparar.test.js
'use strict';
const assert = require('assert');
const C = require('../../static/js/comparar.js');

let n = 0;
function prueba(nombre, fn) {
  try { fn(); n++; } catch (e) { console.error('FALLÓ: ' + nombre + '\n' + (e && e.stack || e)); process.exitCode = 1; }
}

const indicador = (extra) => Object.assign({
  unidad: 'kg/vaca/día', decimales: 1, mejor: 'alto', agrupar: 'dia', comunes: 2, de_a: 'días',
  periodos: [{ clave: '2026-11-18', etiqueta: 'mié 18/11' }, { clave: '2026-11-19', etiqueta: 'jue 19/11' }],
  series: [
    { tambo: 'a', nombre: 'Uno', valores: [40, 38], resumen: 39, n: 2 },
    { tambo: 'b', nombre: 'Dos', valores: [30, null], resumen: 30, n: 1 },
  ],
}, extra);

prueba('formato: coma decimal, punto de miles y una raya cuando no hay dato', () => {
  assert.strictEqual(C.formato(71031.24, 0), '71.031');
  assert.strictEqual(C.formato(1750, 0), '1.750');
  assert.strictEqual(C.formato(38, 1), '38,0');
  assert.strictEqual(C.formato(null, 1), '—');
  assert.strictEqual(C.formato(undefined, 1), '—');
  assert.strictEqual(C.formato(NaN, 1), '—');
});

prueba('diferencia: con signo, en la unidad y en porcentaje', () => {
  assert.strictEqual(C.diferencia(30, 40, 'kg', 1), '−10,0 (−25 %)');
  assert.strictEqual(C.diferencia(44, 40, 'kg', 0), '+4 (+10 %)');
  assert.strictEqual(C.diferencia(40.01, 40, 'kg', 1), 'igual');
  assert.strictEqual(C.diferencia(5, 0, 'kg', 0), '+5');
  assert.strictEqual(C.diferencia(null, 40, 'kg', 1), '');
  assert.strictEqual(C.diferencia(40, null, 'kg', 1), '');
});

prueba('diferencia: entre porcentajes va en puntos, sin porcentaje del porcentaje', () => {
  assert.strictEqual(C.diferencia(95, 98.2, '%', 1), '−3,2 puntos');
});

prueba('mejores: según lo que convenga, y nunca donde no se marca', () => {
  assert.deepStrictEqual(C.mejores(indicador()), ['a']);
  assert.deepStrictEqual(C.mejores(indicador({ mejor: 'bajo' })), ['b']);
  assert.deepStrictEqual(C.mejores(indicador({ mejor: null })), []);
});

prueba('mejores: un empate de todos, o un solo tambo, no destaca a nadie', () => {
  const iguales = [{ tambo: 'a', resumen: 30.01 }, { tambo: 'b', resumen: 29.98 }];
  assert.deepStrictEqual(C.mejores(indicador({ series: iguales })), []);
  assert.deepStrictEqual(C.mejores(indicador({ series: [iguales[0], { tambo: 'b', resumen: null }] })), []);
});

prueba('colores: cada tambo el suyo, se marquen los que se marquen', () => {
  const todos = ['p', 'q', 'r', 's'];
  assert.deepStrictEqual(C.colores(todos, ['p', 'q', 'r']), { p: 0, q: 1, r: 2 });
  assert.deepStrictEqual(C.colores(todos, ['r']), { r: 2 });
  assert.deepStrictEqual(C.colores(todos, ['q', 's']), { q: 1, s: 3 });
});

prueba('colores: con más de ocho tambos en la lista no se repite ninguno entre los elegidos', () => {
  const todos = Array.from({ length: 12 }, (_, i) => 't' + i);
  const res = C.colores(todos, ['t0', 't8', 't9', 't2']);
  assert.strictEqual(new Set(Object.values(res)).size, 4);
  assert.strictEqual(res.t0, 0);
  assert.strictEqual(res.t2, 2);
});

prueba('filas: la diferencia es contra el primero y el total va aparte', () => {
  const f = C.filas(indicador());
  assert.strictEqual(f.periodos.length, 2);
  assert.strictEqual(f.periodos[0].celdas[0].dif, null);
  assert.strictEqual(f.periodos[0].celdas[1].dif, '−10,0 (−25 %)');
  assert.strictEqual(f.periodos[1].celdas[1].valor, null);
  assert.strictEqual(f.periodos[1].celdas[1].dif, '');
  assert.strictEqual(f.total[1].dif, '−9,0 (−23 %)');
});

prueba('pie: dice sobre qué días está hecha la cuenta', () => {
  assert.strictEqual(C.pie(indicador(), true), '2 días que tienen todos · por día');
  assert.strictEqual(C.pie(indicador({ comunes: 1, agrupar: 'semana' }), true), '1 día que tienen todos · por semana');
  assert.strictEqual(C.pie(indicador({ comunes: 0 }), true), 'no hay días que tengan todos · por día');
  assert.strictEqual(C.pie(indicador({ comunes: null }), false), 'cada tambo con sus propios días · por día');
  assert.strictEqual(C.pie(indicador({ comunes: null, series: [{ n: 28 }] }), true), '28 días con datos · por día');
});

prueba('pie: los controles lecheros se cuentan por mes', () => {
  assert.strictEqual(C.pie(indicador({ comunes: 2, de_a: 'controles', agrupar: 'mes' }), true), '2 meses que tienen todos · por mes');
  assert.strictEqual(C.pie(indicador({ comunes: null, de_a: 'controles', agrupar: 'mes', series: [{ n: 1 }] }), true),
    '1 control con datos · por mes');
});

prueba('avance: lo leído sobre lo pedido, sin pasar de 99 mientras se espera', () => {
  assert.strictEqual(C.avance(150, 180), 16);
  assert.strictEqual(C.avance(0, 180), 99);
  assert.strictEqual(C.avance(300, 180), 0);
  assert.strictEqual(C.avance(5, undefined), 0);
});

prueba('formato: los tiempos van como en «Unidades» (min:s y h:min)', () => {
  assert.strictEqual(C.formato(268.5, 0, 'mss'), '4:29');
  assert.strictEqual(C.formato(65, 0, 'mss'), '1:05');
  assert.strictEqual(C.formato(7.5, 2, 'hmm'), '7:30');
  assert.strictEqual(C.formato(null, 0, 'mss'), '—');
  assert.strictEqual(C.diferencia(300, 270, 'min:s', 0, 'mss'), '+0:30 (+11 %)');
  assert.strictEqual(C.diferencia(270.2, 270, 'min:s', 0, 'mss'), 'igual');
  assert.strictEqual(C.diferencia(6, 6.5, 'h:min', 2, 'hmm'), '−0:30 (−8 %)');
});

prueba('mejores: un cero que puede ser un equipo que no registra no gana', () => {
  const series = [{ tambo: 'a', resumen: 5 }, { tambo: 'b', resumen: 0, en_cero: true }, { tambo: 'c', resumen: 11 }];
  assert.deepStrictEqual(C.mejores(indicador({ mejor: 'bajo', series })), ['a']);
  assert.deepStrictEqual(C.mejores(indicador({ mejor: 'bajo', series: series.slice(0, 2) })), []);
});

prueba('grupos: en el orden en que vienen', () => {
  const g = C.grupos([{ clave: 'a', grupo: 'Uno' }, { clave: 'b', grupo: 'Uno' }, { clave: 'c', grupo: 'Dos' }]);
  assert.deepStrictEqual(g.map(x => [x.nombre, x.indicadores.map(i => i.clave)]), [['Uno', ['a', 'b']], ['Dos', ['c']]]);
});

prueba('coincide: buscar sin mayúsculas ni acentos', () => {
  assert.ok(C.coincide('Duración promedio del ordeño', 'duracion'));
  assert.ok(C.coincide('Ordeños con deslizamientos', '  DESLI '));
  assert.ok(C.coincide('Leche total', ''));
  assert.ok(!C.coincide('Leche total', 'flujo'));
});

prueba('etiquetaCorta: la semana entra en el eje', () => {
  assert.strictEqual(C.etiquetaCorta({ etiqueta: 'semana del lun 09/11' }, 'semana'), 'sem. lun 09/11');
  assert.strictEqual(C.etiquetaCorta({ etiqueta: 'mié 18/11' }, 'dia'), 'mié 18/11');
});

prueba('un período incompleto lo dice en el eje y en la tabla', () => {
  assert.deepStrictEqual(C.etiquetaCorta({ etiqueta: 'semana del lun 09/11', dias: '1 día' }, 'semana'), ['sem. lun 09/11', '1 día']);
  const ind = indicador();
  ind.periodos[1].dias = '5 días';
  assert.deepStrictEqual(C.filas(ind).periodos.map(f => f.etiqueta), ['mié 18/11', 'jue 19/11 (5 días)']);
});

console.log(process.exitCode ? 'Con fallas.' : n + ' pruebas OK');
