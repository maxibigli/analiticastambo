'use strict';
/* Pruebas de la pantalla de informes (templates/informes.html) que EJECUTAN su JavaScript, con el DOM mínimo de mini_dom.js y una API simulada
 * (pantalla_informes.js): una respuesta que llega tarde, un doble clic, el segundo toque de «Enviar ahora», el foco del teclado.
 * Se corre con Node y lo lanza tests/test_informes_pagina.py (clase TestPantallaEjecutada); imprime una línea «RESULTADOS {json}».
 *
 *     node tests/js/informes_pantalla.test.js
 *
 * Los nombres de informes, carpetas y textos son inventados: ninguno es de un tambo ni de DelPro.
 */
const assert = require('assert');
const {cargar, diferido, error: respuestaError} = require('./pantalla_informes.js');

const casos = [];
const caso = (nombre, fn) => casos.push([nombre, fn]);
/* Lo que crea la página vive en otro «realm» de JavaScript (su Array no es el de esta prueba): para compararlo con deepStrictEqual se pasa por JSON. */
const plano = x => JSON.parse(JSON.stringify(x));

const ENVIO_UNO = {dias: [0, 1], horas: ['08:00'], canales: ['correo'], formato: 'excel', activo: true, proximo_texto: 'lun 30/11/2026 08:00'};
const ENVIO_DOS = {dias: [2, 3], horas: ['09:30'], canales: ['telegram'], formato: 'texto', activo: true, proximo_texto: 'mié 25/11/2026 09:30'};
const CUERPO_PROG = (P, envio) => ({envio: envio || null, canales: P.CANALES, ultima_pasada_texto: 'mar 24/11/2026 11:59', ultima_pasada_hace_s: 60});

/* Un informe ya guardado, abierto en una pestaña. */
const docGuardado = (P, sid, nombre, extra) => P.t.nuevoDoc({sid, nombre, def: Object.assign(P.t.defVacia(), extra || {}), guardado: true});
/* La programación que el servidor tiene guardada para ese informe. */
const conEnvio = (P, sid, envio) => P.api.cuando('GET', new RegExp('^/api/informes/' + sid + '/envio$'), () => CUERPO_PROG(P, envio));
async function abrirProg(P, d) { P.t.activar(d.id); P.click('#btn-prog'); await P.flush(); }
const PUTS = P => P.api.de('PUT', /\/envio$/);
const PROBAR = P => P.api.de('POST', /\/envio\/probar$/);

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* «Es uno de»: cómo se separa la lista (regresion #1, #3 y pantalla #1)                                                                    */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
caso('lista: un campo calculado separa con la regla de los números', async () => {
  const P = await cargar();
  const calc = {id: 'calc_1', etiqueta: 'Kg por día', formula: '[SevenDayAverage] / [CurrentDIM]', decimales: 2, unidad: ''};
  const d = P.t.nuevoDoc({nombre: 'Con calculado', def: Object.assign(P.t.defVacia(), {calculados: [calc], columnas: [{campo: 'Number'}, {campo: 'calc_1'}], condiciones: [{campo: 'calc_1', op: 'en', valor: '3; 4'}]})});
  P.t.activar(d.id);
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), [{campo: 'calc_1', op: 'en', valor: ['3', '4']}]);
  d.def.condiciones[0].valor = '0,5; 1';                                                      // la coma es la decimal: «0,5» es UN número
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones[0].valor), ['0,5', '1']);
  P.click('#btn-run'); await P.flush();                                                      // y eso es lo que viaja a «Actualizar»
  assert.deepStrictEqual(P.api.de('POST', /\/ejecutar$/).pop().cuerpo.condiciones[0].valor, ['0,5', '1']);
});

caso('lista: al salir de «es uno de» en un campo calculado queda el primer valor entero', async () => {
  const P = await cargar();
  const calc = {id: 'calc_1', etiqueta: 'Kg por día', formula: '[SevenDayAverage] / [CurrentDIM]', decimales: 2, unidad: ''};
  const d = P.t.nuevoDoc({nombre: 'Con calculado', def: Object.assign(P.t.defVacia(), {calculados: [calc], columnas: [{campo: 'Number'}, {campo: 'calc_1'}], condiciones: [{campo: 'calc_1', op: 'en', valor: '0,5; 1'}]})});
  P.t.activar(d.id);
  P.cambiar('#filters [data-chg="co"][data-i="0"]', '=');
  assert.strictEqual(d.def.condiciones[0].op, '=');
  assert.strictEqual(d.def.condiciones[0].valor, '0,5');                                     // no «0»
});

caso('lista: en un campo entero la coma también separa; con decimales sigue siendo la coma decimal', async () => {
  const P = await cargar();
  const def = cond => Object.assign(P.t.defVacia(), {condiciones: [cond]});
  const lista = (campo, valor) => plano(P.t.limpiaDef(def({campo, op: 'en', valor})).condiciones[0].valor);
  assert.deepStrictEqual(lista('CurrentLactationNumber', '1,2,3'), ['1', '2', '3']);          // Nº Lactación: entero
  assert.deepStrictEqual(lista('AnimalGroupNumber', '1, 2 ; 3'), ['1', '2', '3']);
  assert.deepStrictEqual(lista('CurrentDIM', '100,200'), ['100', '200']);
  assert.deepStrictEqual(lista('SevenDayAverage', '38,5; 40'), ['38,5', '40']);               // un promedio tiene decimales
  assert.deepStrictEqual(lista('SevenDayAverage', '38,5, 40'), ['38,5', '40']);
  assert.deepStrictEqual(lista('SevenDayAverage', '38,5'), ['38,5']);                         // «38,5» sigue siendo UN número
  assert.deepStrictEqual(lista('Number', 'A1,A2'), ['A1', 'A2']);                              // un texto se separa con comas
});

caso('lista: al salir de «es uno de» en un campo entero queda el primer valor', async () => {
  const P = await cargar();
  const d = P.t.nuevoDoc({nombre: 'Lactancias', def: Object.assign(P.t.defVacia(), {condiciones: [{campo: 'CurrentLactationNumber', op: 'en', valor: '1,2,3'}]})});
  P.t.activar(d.id);
  P.cambiar('#filters [data-chg="co"][data-i="0"]', '=');
  assert.strictEqual(d.def.condiciones[0].valor, '1');
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Campos calculados nuevos (tanda 6): reglas «si… entonces…» y promedio de leche entre fechas                                               */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const REGLA = "Iif([SevenDayAverage] >= 40, 'alta', 'baja')";
const CALC_REGLAS = {id: 'calc_1', etiqueta: 'Grupo por leche', tipo: 'reglas', formula: REGLA};
const CALC_PROMEDIO = {id: 'calc_2', etiqueta: 'Leche prom. del 15/09/2026', tipo: 'promedio_leche', desde: '2026-09-15', hasta: '2026-09-15'};
const conCalculados = (P, calculados, extra) => {
  const d = P.t.nuevoDoc({nombre: 'Con calculados', def: Object.assign(P.t.defVacia(), {calculados: calculados.map(c => Object.assign({}, c)),
    columnas: [{campo: 'Number'}].concat(calculados.map(c => ({campo: c.id})))}, extra || {})});
  P.t.activar(d.id);
  return d;
};
const abierto = P => P.$('#calc').open;
const oculto = (P, s) => P.$(s).hidden;

caso('calculados: unas reglas se tratan como un texto, se agrupan y viajan enteras al servidor', async () => {
  const P = await cargar();
  const d = conCalculados(P, [CALC_REGLAS], {condiciones: [{campo: 'calc_1', op: 'en', valor: 'alta, baja'}], agrupar_por: ['calc_1']});
  P.t.normalizar(d);
  assert.deepStrictEqual(plano(d.def.agrupar_por), ['calc_1']);                                  // se puede agrupar por ellas
  assert.ok(P.$$('#groupbar option').some(o => o.getAttribute('value') === 'calc_1'));
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).calculados), [CALC_REGLAS]);                 // sin decimales ni unidad inventados
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), [{campo: 'calc_1', op: 'en', valor: ['alta', 'baja']}]);
  assert.ok(P.$$('#filters [data-chg="co"][data-i="0"] option').some(o => o.getAttribute('value') === 'contiene'));
  P.click('#btn-run'); await P.flush();
  assert.deepStrictEqual(P.api.de('POST', /\/ejecutar$/).pop().cuerpo.calculados, [CALC_REGLAS]);
});

caso('calculados: un promedio conserva sus fechas y es un número en kg', async () => {
  const P = await cargar();
  const d = conCalculados(P, [CALC_PROMEDIO]);
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).calculados), [CALC_PROMEDIO]);
  const f = P.t.calcCampo(CALC_PROMEDIO);
  assert.deepStrictEqual([f.tipo, f.unidad, f.decimales, f.agrupable, f.verificado], ['num', 'kg', 1, false, false]);
  assert.deepStrictEqual(plano(P.t.limpiaDef(conCalculados(P, [Object.assign({decimales: 2}, CALC_PROMEDIO)]).def).calculados[0].decimales), 2);
});

caso('calculados: editar unas reglas las valida como reglas y muestra los resultados posibles', async () => {
  const P = await cargar();
  const d = conCalculados(P, [CALC_REGLAS]);
  P.api.cuando('POST', /\/api\/informes\/formula$/, c => c.cuerpo.formula.indexOf('Nada') >= 0 ? P.error(400, {error: 'El campo «Nada» todavía no existe acá.'})
    : {ok: true, campos: [{id: 'SevenDayAverage', etiqueta: 'Promedio producción diaria de leche 7 d.'}], verificado: true, resultados: ['alta', 'baja']});
  P.click('#ftree [data-act="editcalc"][data-id="calc_1"]');
  assert.ok(abierto(P));
  assert.ok(P.texto('#calc-t').indexOf('Reglas') >= 0);
  assert.deepStrictEqual([oculto(P, '#c-cuenta'), oculto(P, '#c-reglas'), oculto(P, '#c-fechas')], [true, false, true]);
  assert.strictEqual(P.$('#c-texto').value, REGLA);
  P.avanzar(500); await P.flush();
  assert.deepStrictEqual(plano(P.api.de('POST', /\/formula$/).pop().cuerpo), {tipo: 'reglas', formula: REGLA});
  assert.ok(P.texto('#c-estado').indexOf('alta, baja') >= 0, P.texto('#c-estado'));
  P.$('#c-texto').value = REGLA.replace('Nada', '').replace('SevenDayAverage', 'Nada');
  P.$('#c-texto').dispatchEvent(new (require('./mini_dom.js').Evento)('input', P.$('#c-texto')));
  P.avanzar(500); await P.flush();
  assert.ok(P.texto('#c-estado').indexOf('«Nada»') >= 0);
  assert.strictEqual(P.$('#c-guardar').disabled, true);
  const nueva = REGLA.replace('40', '45');
  P.$('#c-texto').value = nueva;
  P.$('#c-texto').dispatchEvent(new (require('./mini_dom.js').Evento)('input', P.$('#c-texto')));
  P.avanzar(500); await P.flush();
  P.click('#c-guardar');
  assert.deepStrictEqual(plano(d.def.calculados), [{id: 'calc_1', etiqueta: 'Grupo por leche', tipo: 'reglas', formula: nueva}]);
});

caso('calculados: crear un promedio de leche entre fechas le pone nombre y agrega la columna', async () => {
  const P = await cargar();
  const d = P.t.nuevoDoc({nombre: 'Nuevo', def: P.t.defVacia()});
  P.t.activar(d.id);
  P.click('#ftree [data-act="nuevopromedio"]');
  assert.deepStrictEqual([oculto(P, '#c-cuenta'), oculto(P, '#c-reglas'), oculto(P, '#c-fechas')], [true, true, false]);
  assert.strictEqual(P.$('#c-guardar').disabled, true);
  P.cambiar('#c-desde', '2026-09-16'); P.cambiar('#c-hasta', '2026-09-15');
  assert.ok(P.texto('#c-estado').indexOf('posterior') >= 0);
  assert.strictEqual(P.$('#c-guardar').disabled, true);
  P.cambiar('#c-desde', '2026-09-15');
  assert.strictEqual(P.$('#c-nombre').value, 'Leche prom. del 15/09/2026');
  P.cambiar('#c-hasta', '2026-09-20');
  assert.strictEqual(P.$('#c-nombre').value, 'Leche prom. 15/09/2026 a 20/09/2026');           // el nombre automático sigue a las fechas
  P.click('#c-guardar');
  assert.deepStrictEqual(plano(d.def.calculados), [{id: 'calc_1', etiqueta: 'Leche prom. 15/09/2026 a 20/09/2026', tipo: 'promedio_leche', desde: '2026-09-15', hasta: '2026-09-20'}]);
  assert.deepStrictEqual(plano(d.def.columnas).pop(), {campo: 'calc_1'});
  assert.strictEqual(P.api.de('POST', /\/formula$/).length, 0);                                    // no hay fórmula que validar
});

caso('calculados: al editar un promedio, un nombre propio no se pisa al cambiar las fechas', async () => {
  const P = await cargar();
  const d = conCalculados(P, [Object.assign({}, CALC_PROMEDIO, {etiqueta: 'La prueba de setiembre', decimales: 2})]);
  P.click('#ftree [data-act="editcalc"][data-id="calc_2"]');
  assert.deepStrictEqual([P.$('#c-desde').value, P.$('#c-hasta').value, P.$('#c-nombre').value], ['2026-09-15', '2026-09-15', 'La prueba de setiembre']);
  P.cambiar('#c-desde', '2026-09-01');
  assert.strictEqual(P.$('#c-nombre').value, 'La prueba de setiembre');
  P.click('#c-guardar');
  assert.deepStrictEqual(plano(d.def.calculados), [{id: 'calc_2', etiqueta: 'La prueba de setiembre', tipo: 'promedio_leche', desde: '2026-09-01', hasta: '2026-09-15', decimales: 2}]);
});

caso('calculados: la cuenta de siempre sigue igual', async () => {
  const P = await cargar();
  const d = P.t.nuevoDoc({nombre: 'Cuenta', def: P.t.defVacia()});
  P.t.activar(d.id);
  P.api.cuando('POST', /\/api\/informes\/formula$/, () => ({ok: true, campos: [{id: 'SevenDayAverage', etiqueta: 'Promedio 7 d.'}], verificado: true}));
  P.click('#ftree [data-act="nuevocalc"]');
  assert.deepStrictEqual([oculto(P, '#c-cuenta'), oculto(P, '#c-reglas'), oculto(P, '#c-fechas')], [false, true, true]);
  P.cambiar('#c-nombre', 'Doble');
  P.$('#c-formula').value = '[SevenDayAverage] * 2';
  P.$('#c-formula').dispatchEvent(new (require('./mini_dom.js').Evento)('input', P.$('#c-formula')));
  P.avanzar(500); await P.flush();
  assert.deepStrictEqual(plano(P.api.de('POST', /\/formula$/).pop().cuerpo), {formula: '[SevenDayAverage] * 2'});
  P.click('#c-guardar');
  assert.deepStrictEqual(plano(d.def.calculados), [{id: 'calc_1', etiqueta: 'Doble', formula: '[SevenDayAverage] * 2', decimales: 2, unidad: ''}]);
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Programar el envío                                                                                                                       */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
caso('programar: una respuesta tardía de «Guardar» no pinta ni escribe el cuadro de otro informe', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno'), d2 = docGuardado(P, 2, 'Informe dos');
  conEnvio(P, 1, ENVIO_UNO); conEnvio(P, 2, ENVIO_DOS);
  const tarde = P.diferido();
  P.api.cuando('PUT', /^\/api\/informes\/1\/envio$/, () => tarde.promesa);
  await abrirProg(P, d1);
  P.click('#prog-guardar'); await P.flush();                                                 // el PUT del informe 1 queda esperando
  P.click('#prog-cerrar');
  await abrirProg(P, d2);
  assert.strictEqual(P.t.PG.sid, 2);
  tarde.resolver(CUERPO_PROG(P, ENVIO_UNO)); await P.flush();                                 // ...y contesta cuando el cuadro ya es del informe 2
  assert.deepStrictEqual(plano(P.t.PG.dias), [2, 3]);
  assert.ok(P.texto('#prog-estado').includes('mié 25/11/2026 09:30'), P.texto('#prog-estado'));
  assert.strictEqual(P.texto('#prog-msj'), '');                                              // el «Guardado» de otro informe no se muestra acá
  P.avanzar(1000);
  P.click('#prog-guardar'); await P.flush();                                                 // un «Guardar» posterior escribe lo del informe 2
  const ultimo = PUTS(P).pop();
  assert.strictEqual(ultimo.ruta, '/api/informes/2/envio');
  assert.deepStrictEqual([ultimo.cuerpo.dias, ultimo.cuerpo.horas, ultimo.cuerpo.canales, ultimo.cuerpo.formato], [[2, 3], ['09:30'], ['telegram'], 'texto']);
});

caso('programar: un error tardío del guardado de otro informe no se muestra', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno'), d2 = docGuardado(P, 2, 'Informe dos');
  conEnvio(P, 1, ENVIO_UNO); conEnvio(P, 2, ENVIO_DOS);
  const tarde = P.diferido();
  P.api.cuando('PUT', /^\/api\/informes\/1\/envio$/, () => tarde.promesa);
  await abrirProg(P, d1);
  P.click('#prog-guardar'); await P.flush();
  P.click('#prog-cerrar');
  await abrirProg(P, d2);
  tarde.resolver(P.error(400, {error: 'Elegí al menos un canal.'})); await P.flush();
  assert.strictEqual(P.texto('#prog-msj'), '');
});

caso('programar: el registro que llega tarde no se mezcla con el de otro informe', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno'), d2 = docGuardado(P, 2, 'Informe dos');
  const reg1 = P.diferido();
  P.api.cuando('GET', /^\/api\/informes\/1\/envio\/registro$/, () => reg1.promesa);
  P.api.cuando('GET', /^\/api\/informes\/2\/envio\/registro$/, () => ({registro: [{slot_texto: 'dom 22/11/2026 08:00', canal: 'telegram', estado: 'enviado', detalle: ''}], ultima_pasada_texto: 'x', ultima_pasada_hace_s: 60}));
  await abrirProg(P, d1);                                                                    // el registro del informe 1 queda esperando
  P.click('#prog-cerrar');
  await abrirProg(P, d2);
  assert.ok(P.texto('#prog-reg-cuerpo').includes('dom 22/11/2026 08:00'));
  reg1.resolver({registro: [{slot_texto: 'lun 23/11/2026 08:00', canal: 'correo', estado: 'enviado', detalle: ''}], ultima_pasada_texto: 'x', ultima_pasada_hace_s: 60}); await P.flush();
  assert.ok(!P.texto('#prog-reg-cuerpo').includes('lun 23/11/2026'), P.texto('#prog-reg-cuerpo'));
  assert.ok(P.texto('#prog-reg-cuerpo').includes('dom 22/11/2026 08:00'));
});

caso('programar: al abrir el cuadro de otro informe se vacían el registro y el mensaje', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno'), d2 = docGuardado(P, 2, 'Informe dos');
  conEnvio(P, 1, ENVIO_UNO);
  P.api.cuando('GET', /^\/api\/informes\/1\/envio\/registro$/, () => ({registro: [{slot_texto: 'lun 23/11/2026 08:00', canal: 'correo', estado: 'enviado', detalle: ''}], ultima_pasada_texto: 'x', ultima_pasada_hace_s: 60}));
  await abrirProg(P, d1);
  P.click('#prog-guardar'); await P.flush();
  assert.ok(P.texto('#prog-reg-cuerpo').includes('lun 23/11/2026'));
  assert.ok(P.texto('#prog-msj').includes('Guardado'));
  P.click('#prog-cerrar');
  const reg2 = P.diferido();
  P.api.cuando('GET', /^\/api\/informes\/2\/envio\/registro$/, () => reg2.promesa);
  await abrirProg(P, d2);                                                                    // el registro del informe 2 todavía no llegó
  assert.strictEqual(P.texto('#prog-reg-cuerpo'), '');
  assert.strictEqual(P.texto('#prog-msj'), '');
});

caso('programar: «Enviar ahora» manda el formato del formulario y el primer toque dice qué va a salir', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno');
  conEnvio(P, 1, Object.assign({}, ENVIO_UNO, {canales: ['correo', 'telegram']}));
  P.api.cuando('POST', /\/envio\/probar$/, c => ({asunto: 'a', texto: 'TEXTO DEL CORREO', textos: {correo: 'TEXTO DEL CORREO', telegram: 'TEXTO DE TELEGRAM', whatsapp: 'TEXTO DE WHATSAPP'},
    animales: 3, bytes: 0, enviado: c.cuerpo.enviar ? {correo: 'ok', telegram: 'ok'} : {}}));
  await abrirProg(P, d1);
  P.cambiar('input[name="prog-fmt"][value="texto"]', true);                                   // en el formulario eligió «solo el resumen», sin guardarlo todavía
  P.click('#prog-enviar');                                                                   // primer toque: solo avisa
  assert.strictEqual(PROBAR(P).length, 0);
  const aviso = P.texto('#prog-msj');
  assert.ok(/solo el resumen en texto/.test(aviso) && /Correo/.test(aviso) && /Telegram/.test(aviso), aviso);
  P.avanzar(800);
  P.click('#prog-enviar'); await P.flush();                                                  // segundo toque: manda de verdad
  assert.deepStrictEqual(PROBAR(P).pop().cuerpo, {enviar: true, canales: ['correo', 'telegram'], formato: 'texto'});
});

caso('programar: «Ver cómo queda» también manda el formato y no dice que usa lo guardado', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno');
  conEnvio(P, 1, ENVIO_UNO);
  P.api.cuando('POST', /\/envio\/probar$/, () => ({asunto: 'a', texto: 'TEXTO DEL CORREO', textos: {correo: 'TEXTO DEL CORREO', telegram: 'T', whatsapp: 'W'}, animales: 3, bytes: 0}));
  await abrirProg(P, d1);
  P.cambiar('input[name="prog-fmt"][value="texto"]', true);
  P.click('#prog-ver'); await P.flush();
  assert.strictEqual(PROBAR(P).pop().cuerpo.formato, 'texto');
  assert.ok(!/usa lo que está guardado/.test(P.texto('#prog-msj')), P.texto('#prog-msj'));
});

caso('programar: se muestra el texto de cada canal tildado, rotulado, y sin «textos» el del correo', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno');
  conEnvio(P, 1, Object.assign({}, ENVIO_UNO, {canales: ['correo', 'telegram']}));
  const textos = {correo: 'TEXTO DEL CORREO', telegram: 'TEXTO DE TELEGRAM', whatsapp: 'TEXTO DE WHATSAPP'};
  P.api.cuando('POST', /\/envio\/probar$/, c => ({asunto: 'a', texto: textos.correo, textos, animales: 3, bytes: 0, enviado: c.cuerpo.enviar ? {correo: 'ok', telegram: 'ok'} : {}}));
  await abrirProg(P, d1);
  P.click('#prog-ver'); await P.flush();                                                     // «Ver cómo queda»
  let pre = P.texto('#prog-prev');
  assert.ok(pre.includes('TEXTO DEL CORREO') && pre.includes('TEXTO DE TELEGRAM'), pre);
  assert.ok(!pre.includes('TEXTO DE WHATSAPP'), pre);                                          // WhatsApp no está tildado
  assert.ok(pre.indexOf('Correo') < pre.indexOf('TEXTO DEL CORREO') && pre.indexOf('Telegram') < pre.indexOf('TEXTO DE TELEGRAM'), pre);   // cada texto lleva el nombre de su canal
  P.click('#prog-enviar'); P.avanzar(800); P.click('#prog-enviar'); await P.flush();           // el resultado de «Enviar ahora»
  pre = P.texto('#prog-prev');
  assert.ok(pre.includes('TEXTO DE TELEGRAM') && !pre.includes('TEXTO DE WHATSAPP'), pre);
  P.avanzar(1000);
  P.api.cuando('POST', /\/envio\/probar$/, () => ({asunto: 'a', texto: 'SOLO EL DEL CORREO', animales: 3, bytes: 0}));       // un servidor sin «textos»
  P.click('#prog-ver'); await P.flush();
  assert.ok(P.texto('#prog-prev').includes('SOLO EL DEL CORREO'), P.texto('#prog-prev'));
});

caso('programar: un doble clic en «Pausar envío» no se deshace solo, aunque el servidor conteste enseguida', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno');
  conEnvio(P, 1, ENVIO_UNO);
  await abrirProg(P, d1);
  P.click('#prog-pausa'); await P.flush();                                                   // el servidor contesta antes del segundo clic
  assert.strictEqual(P.texto('#prog-pausa'), 'Reanudar envío');
  P.avanzar(150);
  P.click('#prog-pausa'); await P.flush();                                                   // el segundo clic del doble clic
  assert.strictEqual(PUTS(P).length, 1);
  assert.strictEqual(PUTS(P)[0].cuerpo.activo, false);
  assert.strictEqual(P.t.PG.datos.envio.activo, false);
  P.avanzar(800);                                                                            // pasado un instante, tocar otra vez es OTRA decisión: reanuda
  P.click('#prog-pausa'); await P.flush();
  assert.strictEqual(PUTS(P).length, 2);
  assert.strictEqual(PUTS(P)[1].cuerpo.activo, true);
});

caso('programar: mientras se guarda, «Guardar» y «Pausar» quedan quietos y dicen «Guardando…»', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno');
  conEnvio(P, 1, ENVIO_UNO);
  await abrirProg(P, d1);
  const dif = P.diferido();
  P.api.cuando('PUT', /\/envio$/, () => dif.promesa);
  P.click('#prog-pausa'); await P.flush();
  assert.ok(P.$('#prog-pausa').disabled && P.$('#prog-guardar').disabled);
  assert.strictEqual(P.texto('#prog-pausa'), 'Guardando…');
  assert.strictEqual(P.texto('#prog-guardar'), 'Guardando…');
  P.click('#prog-guardar'); P.click('#prog-pausa'); await P.flush();                         // más toques mientras tanto
  assert.strictEqual(PUTS(P).length, 1);
  P.t.guardarProg(true, 'Guardado.'); await P.flush();                                       // ni siquiera llamando a la función
  assert.strictEqual(PUTS(P).length, 1);
  dif.resolver(CUERPO_PROG(P, Object.assign({}, ENVIO_UNO, {activo: false}))); await P.flush();
  P.avanzar(800);
  assert.strictEqual(P.texto('#prog-pausa'), 'Reanudar envío');
  assert.ok(!P.$('#prog-pausa').disabled && !P.$('#prog-guardar').disabled);
});

caso('programar: la vista previa dice «Armando…» y no «Mandando…»; el envío sí dice «Mandando…»', async () => {
  const P = await cargar();
  const d1 = docGuardado(P, 1, 'Informe uno');
  conEnvio(P, 1, ENVIO_UNO);
  await abrirProg(P, d1);
  const dif = P.diferido();
  P.api.cuando('POST', /\/envio\/probar$/, () => dif.promesa);
  P.click('#prog-ver'); await P.flush();
  assert.strictEqual(P.texto('#prog-ver'), 'Armando…');
  assert.ok(P.$('#prog-ver').disabled);
  assert.strictEqual(P.texto('#prog-enviar'), 'Enviar ahora');                                // no se está mandando nada
  assert.ok(P.$('#prog-enviar').disabled);
  dif.resolver({asunto: 'a', texto: 'T', animales: 1, bytes: 0}); await P.flush();
  assert.strictEqual(P.texto('#prog-ver'), 'Ver cómo queda');
  assert.ok(!P.$('#prog-enviar').disabled && !P.$('#prog-ver').disabled);
  const dif2 = P.diferido();
  P.api.cuando('POST', /\/envio\/probar$/, () => dif2.promesa);
  P.click('#prog-enviar'); P.avanzar(800); P.click('#prog-enviar'); await P.flush();
  assert.strictEqual(P.texto('#prog-enviar'), 'Mandando…');
  assert.strictEqual(P.texto('#prog-ver'), 'Ver cómo queda');
  assert.ok(P.$('#prog-ver').disabled);
});

caso('programar: el aviso de fechas fijas mira lo guardado y no lo que está en pantalla sin guardar', async () => {
  const P = await cargar();
  const conFecha = {condiciones: [{campo: 'LastCalvingDate', op: '>=', valor: '2026-10-01'}]};
  const d1 = docGuardado(P, 1, 'Con fecha guardada', conFecha);
  d1.def.condiciones = [];                                                                   // la quitó en pantalla, sin guardar: lo que se manda sigue teniéndola
  await abrirProg(P, d1);
  assert.ok(P.texto('#prog-nota').includes('no se corren solas'), P.texto('#prog-nota'));
  P.click('#prog-cerrar');
  const d2 = docGuardado(P, 2, 'Sin fecha guardada');
  d2.def.condiciones = [{campo: 'LastCalvingDate', op: '>=', valor: '2026-10-01'}];          // la agregó en pantalla, sin guardar: lo que se manda no la tiene
  await abrirProg(P, d2);
  assert.ok(!P.texto('#prog-nota').includes('no se corren solas'), P.texto('#prog-nota'));
});

caso('programar: en un informe sin guardar el botón sigue activo y al tocarlo explica por qué no', async () => {
  const P = await cargar();
  const nuevo = P.t.nuevoDoc({});
  P.t.activar(nuevo.id);
  const b = P.$('#btn-prog');
  assert.ok(!b.disabled, 'un botón deshabilitado no explica nada');
  assert.strictEqual(b.getAttribute('aria-disabled'), 'true');
  P.click('#btn-prog'); await P.flush();
  assert.strictEqual(P.texto('#toast'), 'Guardá el informe para poder programar su envío.');
  assert.ok(!P.$('#toast').hidden);
  assert.ok(!P.$('#prog').open, 'el cuadro no se abre para un informe sin guardar');
  P.t.activar(docGuardado(P, 1, 'Informe uno').id);
  assert.notStrictEqual(P.$('#btn-prog').getAttribute('aria-disabled'), 'true');
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Traer de DelPro                                                                                                                          */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const fila = (oid, estado, n, extra) => Object.assign({oid, nombre: 'Informe de ejemplo ' + oid, carpeta: 'Carpeta de ejemplo', nivel: 'Animal', estado, n_diferencias: n,
  columnas: {traidas: 2, total: 2}, filtro_sin_traer: false}, extra || {});
const LISTA_DELPRO = {disponible: true, cuenta: {completo: 3, parcial: 1, no_disponible: 1}, faltantes: [], informes: [
  fila(1, 'completo', 0), fila(2, 'completo', 3), fila(3, 'completo', 1), fila(4, 'parcial', 5), fila(5, 'no_disponible', 0, {motivo: 'No se puede traer.', columnas: {traidas: 0, total: 0}})]};
const INFORME_DELPRO = {nombre: 'Informe de ejemplo A', carpeta: 'Carpeta de ejemplo', descripcion: '', estado: 'completo', definicion: {columnas: [{campo: 'Number'}], condiciones: []},
  diferencias: [{gravedad: 'info', texto: 'Para tener en cuenta.', detalle: []}]};

caso('traer: el resumen cuenta con la misma regla que las filas (completo con avisos es «casi igual»)', async () => {
  const P = await cargar();
  P.api.cuando('GET', /^\/api\/informes\/delpro$/, () => LISTA_DELPRO);
  P.click('#btn-delpro'); await P.flush();
  assert.strictEqual(P.texto('#dp-resumen'), '5 informes de tu tambo en DelPro: 1 completo, 2 casi iguales (con algún aviso), 1 con diferencias, 1 no se puede traer todavía.');
  P.api.cuando('GET', /^\/api\/informes\/delpro$/, () => ({disponible: true, cuenta: {completo: 0, parcial: 0, no_disponible: 0}, faltantes: [], informes: [fila(1, 'completo', 2), fila(2, 'completo', 1)]}));
  P.click('#dp-refrescar'); await P.flush();
  assert.strictEqual(P.texto('#dp-resumen'), '2 informes de tu tambo en DelPro: 0 completos, 2 casi iguales (con algún aviso), 0 con diferencias, 0 no se pueden traer todavía.');
});

caso('traer: si el cuadro ya no está abierto cuando llega el informe, queda en una pestaña de fondo', async () => {
  const P = await cargar();
  P.api.cuando('GET', /^\/api\/informes\/delpro$/, () => LISTA_DELPRO);
  const dif = P.diferido();
  P.api.cuando('GET', /^\/api\/informes\/delpro\/1$/, () => dif.promesa);
  P.click('#btn-delpro'); await P.flush();
  P.click('[data-act="dptraer"][data-oid="1"]'); await P.flush();                           // el informe se está trayendo...
  P.click('#dp-cerrar');                                                                     // ...y el dueño cierra el cuadro y se pone a mirar otro informe
  const d1 = docGuardado(P, 1, 'Informe uno');
  P.t.activar(d1.id);
  dif.resolver(INFORME_DELPRO); await P.flush();
  assert.strictEqual(P.t.activeId, d1.id, 'la pantalla le saltó al informe traído');
  assert.strictEqual(P.t.docs.length, 2);
  const traido = P.t.docs[1];
  assert.strictEqual(traido.nombre, 'Informe de ejemplo A');
  assert.ok(traido.importado && traido.sid === null);                                         // sigue siendo un informe nuevo, sin guardar
  assert.ok(!P.$('#toast').hidden && /Informe de ejemplo A/.test(P.texto('#toast')) && /pestaña nueva/.test(P.texto('#toast')) && /sin guardar/.test(P.texto('#toast')), P.texto('#toast'));
  assert.ok(!P.doc.activeElement.closest('#importado'), 'el foco no debería irse a un aviso que no está a la vista');
});

caso('traer: con el cuadro abierto el informe se abre y el foco queda en su aviso', async () => {
  const P = await cargar();
  P.api.cuando('GET', /^\/api\/informes\/delpro$/, () => LISTA_DELPRO);
  P.api.cuando('GET', /^\/api\/informes\/delpro\/1$/, () => INFORME_DELPRO);
  P.click('#btn-delpro'); await P.flush();
  P.click('[data-act="dptraer"][data-oid="1"]'); await P.flush();
  assert.strictEqual(P.t.docs.length, 1);
  assert.strictEqual(P.t.activeId, P.t.docs[0].id);
  assert.ok(!P.$('#delpro').open);
  assert.ok(P.doc.activeElement.closest('.imp'), 'el foco tiene que quedar en el aviso: ' + P.foco());
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Grupos «o» (30/11/2026): «se cumple alguna de estas alternativas», cada una con condiciones que se cumplen todas                          */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const GRUPO = () => ({o: [[{campo: 'CurrentDIM', op: '<=', valor: '30'}], [{campo: 'InMilk', op: 'es', valor: 'Sí'}, {campo: 'CurrentLactationNumber', op: '>=', valor: '3'}]]});
const conGrupo = (P, extra) => {
  const d = P.t.nuevoDoc({nombre: 'Con grupo', def: Object.assign(P.t.defVacia(), {condiciones: [GRUPO()]}, extra || {})});
  P.t.activar(d.id);
  return d;
};
const HOJA = (i, a, j) => '[data-i="' + i + '"][data-a="' + a + '"][data-j="' + j + '"]';

caso('o: se muestran las alternativas, con «o» entre ellas y «y» adentro de cada una', async () => {
  const P = await cargar();
  conGrupo(P);
  assert.strictEqual(P.$$('#filters .grupo-o .alt').length, 2);
  assert.strictEqual(P.$$('#filters .grupo-o .cond').length, 3);
  assert.deepStrictEqual(P.$$('#filters .grupo-o .nexo').map(e => e.textContent).filter(Boolean), ['o', 'y']);
  assert.ok(P.$('#filters select' + '[data-chg="ck"]' + HOJA(0, 1, 1)));
});

caso('o: editar una condición de adentro cambia esa y viaja el grupo entero al servidor', async () => {
  const P = await cargar();
  const d = conGrupo(P);
  P.cambiar('#filters [data-chg="cv"]' + HOJA(0, 1, 1), '4');
  assert.strictEqual(d.def.condiciones[0].o[1][1].valor, '4');
  P.cambiar('#filters [data-chg="ck"]' + HOJA(0, 0, 0), 'SevenDayAverage');
  assert.strictEqual(d.def.condiciones[0].o[0][0].campo, 'SevenDayAverage');
  assert.strictEqual(P.foco(), 'select[data-chg="ck"]' + HOJA(0, 0, 0));
  d.def.condiciones[0].o[0][0].valor = '';                                                  // una alternativa sin completar no viaja (si viajara vacía, se cumpliría siempre)
  P.click('#btn-run'); await P.flush();
  assert.deepStrictEqual(P.api.de('POST', /\/ejecutar$/).pop().cuerpo.condiciones, [{o: [[{campo: 'InMilk', op: 'es', valor: 'Sí'}, {campo: 'CurrentLactationNumber', op: '>=', valor: '4'}]]}]);
});

caso('o: un grupo sin nada completo no viaja', async () => {
  const P = await cargar();
  const d = conGrupo(P);
  d.def.condiciones = [{o: [[{campo: 'CurrentDIM', op: '>=', valor: ''}], [{campo: 'CurrentDIM', op: '<', valor: ''}]]}, {campo: 'CurrentDIM', op: '>=', valor: '1'}];
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), [{campo: 'CurrentDIM', op: '>=', valor: '1'}]);
});

caso('o: «+ Grupo «o»» agrega un grupo de dos alternativas y deja el foco en la primera', async () => {
  const P = await cargar();
  const d = P.t.nuevoDoc({nombre: 'Sin condiciones'});
  P.t.activar(d.id);
  P.click('[data-act="agregargrupo"]');
  assert.deepStrictEqual(plano(d.def.condiciones[0].o.map(a => a.length)), [1, 1]);
  assert.strictEqual(P.foco(), 'select[data-chg="ck"]' + HOJA(0, 0, 0));
});

caso('o: sumar una «y» a una alternativa y sumar otra alternativa', async () => {
  const P = await cargar();
  const d = conGrupo(P);
  P.click('[data-act="agregary"][data-i="0"][data-a="0"]');
  assert.deepStrictEqual(plano(d.def.condiciones[0].o.map(a => a.length)), [2, 2]);
  assert.strictEqual(P.foco(), 'select[data-chg="ck"]' + HOJA(0, 0, 1));
  P.click('[data-act="agregaralt"][data-i="0"]');
  assert.deepStrictEqual(plano(d.def.condiciones[0].o.map(a => a.length)), [2, 2, 1]);
  assert.strictEqual(P.foco(), 'select[data-chg="ck"]' + HOJA(0, 2, 0));
});

caso('o: quitar la última condición de una alternativa saca la alternativa, y la última alternativa saca el grupo', async () => {
  const P = await cargar();
  const d = conGrupo(P);
  P.click('[data-act="quitarcond"]' + HOJA(0, 0, 0));
  assert.deepStrictEqual(plano(d.def.condiciones[0].o.map(a => a.map(c => c.campo))), [['InMilk', 'CurrentLactationNumber']]);
  P.click('[data-act="quitarcond"]' + HOJA(0, 0, 1));
  P.click('[data-act="quitarcond"]' + HOJA(0, 0, 0));
  assert.deepStrictEqual(plano(d.def.condiciones), []);
  const d2 = conGrupo(P);
  P.click('[data-act="quitargrupo"][data-i="0"]');
  assert.deepStrictEqual(plano(d2.def.condiciones), []);
});

caso('o: con el máximo de alternativas no se puede sumar otra', async () => {
  const P = await cargar();
  assert.strictEqual(P.t.ALT_MAX, 12);
  const d = conGrupo(P, {condiciones: [{o: Array.from({length: 12}, () => [{campo: 'CurrentDIM', op: '>=', valor: '1'}])}]});
  assert.ok(P.$('[data-act="agregaralt"][data-i="0"]').disabled);
});

caso('o: en palabras, para el papel y el gráfico', async () => {
  const P = await cargar();
  const d = conGrupo(P);
  assert.strictEqual(P.t.textoCondicion(d, d.def.condiciones[0]), 'Alguna de estas: Días en ordeño ≤ 30 — o — En ordeño es Sí y Nº Lactación ≥ 3');
  P.t.prepararImpresion();
  assert.ok(P.texto('#phead').indexOf('Alguna de estas: Días en ordeño') >= 0);
});

caso('o: borrar un campo calculado lo saca también de adentro de los grupos', async () => {
  const P = await cargar();
  const calc = {id: 'calc_1', etiqueta: 'Kg por día', formula: '[SevenDayAverage] / [CurrentDIM]', decimales: 2, unidad: ''};
  const d = conGrupo(P, {calculados: [calc], columnas: [{campo: 'Number'}, {campo: 'calc_1'}],
    condiciones: [{o: [[{campo: 'calc_1', op: '>', valor: '1'}], [{campo: 'CurrentDIM', op: '>', valor: '2'}]]}]});
  P.t.abrirCalc('calc_1');
  P.t.borrarCalc();
  assert.deepStrictEqual(plano(d.def.condiciones), [{o: [[{campo: 'CurrentDIM', op: '>', valor: '2'}]]}]);
});

caso('o: editar un informe abierto desde una definición no cambia la original', async () => {
  const P = await cargar();
  const original = {columnas: [{campo: 'Number'}], condiciones: [GRUPO()]};
  const d = P.t.abrirComoNuevo('Copia', original, {titulo: 'Traído de DelPro', grupos: []});
  d.def.condiciones[0].o[0][0].valor = '99';
  d.def.condiciones[0].o[1].push({campo: 'CurrentDIM', op: '>', valor: '1'});
  assert.strictEqual(original.condiciones[0].o[0][0].valor, '30');
  assert.strictEqual(original.condiciones[0].o[1].length, 2);
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* El foco del teclado (pantalla #8)                                                                                                        */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
caso('foco: al cambiar el campo de una condición el foco sigue en el mismo selector', async () => {
  const P = await cargar();
  const d = P.t.nuevoDoc({nombre: 'Con condición', def: Object.assign(P.t.defVacia(), {condiciones: [{campo: 'CurrentDIM', op: '>=', valor: '100'}]})});
  P.t.activar(d.id);
  P.cambiar('#filters [data-chg="ck"][data-i="0"]', 'SevenDayAverage');
  assert.strictEqual(d.def.condiciones[0].campo, 'SevenDayAverage');
  assert.strictEqual(P.foco(), 'select[data-chg="ck"][data-i="0"]');
});

caso('foco: «+ Condición» pasa el foco al campo de la fila nueva', async () => {
  const P = await cargar();
  const d = P.t.nuevoDoc({nombre: 'Con condición', def: Object.assign(P.t.defVacia(), {condiciones: [{campo: 'CurrentDIM', op: '>=', valor: '100'}]})});
  P.t.activar(d.id);
  P.click('[data-act="agregarcond"]');
  assert.strictEqual(d.def.condiciones.length, 2);
  assert.strictEqual(P.foco(), 'select[data-chg="ck"][data-i="1"]');
});

caso('foco: cerrar el aviso del informe traído deja el foco en «Ver el aviso» o, si no queda franja, en el nombre', async () => {
  const P = await cargar();
  const aviso = grupos => ({cerrado: false, titulo: 'Traído de DelPro', sub: '«Informe de ejemplo A»', chip: ['Casi igual', 'ok'], grupos});
  const sinContenido = P.t.nuevoDoc({nombre: 'Traído uno', importado: aviso([{clase: 'info', titulo: 'Para tener en cuenta', items: ['Algo menor.']}])});
  P.t.activar(sinContenido.id);
  P.click('[data-act="cerrarimp"]');
  assert.strictEqual(P.foco(), 'input#rname');                                                // no queda franja: el foco va al nombre del informe
  const conContenido = P.t.nuevoDoc({nombre: 'Traído dos', importado: aviso([{clase: 'contenido', titulo: 'Cambia qué animales aparecen', items: ['Falta un filtro.']}])});
  P.t.activar(conContenido.id);
  P.click('[data-act="cerrarimp"]');
  assert.strictEqual(P.foco(), 'button[data-act="abririmp"]');                                // queda la franja: el foco va a «Ver el aviso»
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Elegir varios informes de DelPro y traerlos juntos                                                                                       */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const infoDp = (oid, nombre, extra) => Object.assign({oid, nombre, carpeta: 'Mis informes', nivel: 'Animal', del_tambo: true, estado: 'parcial', motivo: '', columnas: {traidas: 1, total: 2},
  descripcion: '', filtro_sin_traer: false, n_diferencias: 1, faltan: []}, extra || {});
const DELPRO = {disponible: true, cuenta: {completo: 1, parcial: 2, no_disponible: 1},
  informes: [infoDp(10, 'Animales por rodeo', {estado: 'completo', n_diferencias: 0, columnas: {traidas: 3, total: 3}}),
             infoDp(11, 'Con un filtro', {faltan: ['DaysDry', 'IsExited'], filtro_sin_traer: true, n_diferencias: 2}),
             infoDp(12, 'Otro filtro', {faltan: ['IsExited', 'Sex']}),
             infoDp(13, 'De otro nivel', {estado: 'no_disponible', motivo: 'Es un informe de ordeño por sesión.', columnas: {traidas: 0, total: 0}, n_diferencias: 0})],
  faltantes: [{campo: 'IsExited', informes: 2, nombre: 'Ya salió del tambo'}, {campo: 'DaysDry', informes: 1, nombre: 'Días en seca'}, {campo: 'Sex', informes: 1, nombre: 'Sexo'}]};
async function abrirDp(P) { P.api.cuando('GET', /^\/api\/informes\/delpro$/, () => DELPRO); await P.t.abrirDelpro(); await P.flush(); }
const casilleros = P => P.$$('#dp-lista [data-chg="dpsel"]');
const elegidos = P => [...P.t.DP.sel].sort((a, b) => a - b);

caso('elegir: cada informe que se puede traer tiene su casillero y el que no, no', async () => {
  const P = await cargar(); await abrirDp(P);
  assert.strictEqual(casilleros(P).length, 3);
  assert.ok(!P.$('#dp-lista [data-chg="dpsel"][data-oid="13"]'), 'el que no se puede traer no se elige');
  assert.ok(P.$('#dp-lista [data-chg="dpsel"][data-oid="10"]'));
});

caso('elegir: tocar un casillero lo suma y volver a tocarlo lo saca, y el contador lo dice', async () => {
  const P = await cargar(); await abrirDp(P);
  assert.ok(P.$('#dp-sel-traer').disabled, 'sin elegir nada no se puede traer');
  P.cambiar('#dp-lista [data-chg="dpsel"][data-oid="11"]', true);
  assert.deepStrictEqual(elegidos(P), [11]);
  assert.ok(/1 elegido/.test(P.texto('#dp-sel-cuenta')), P.texto('#dp-sel-cuenta'));
  assert.ok(!P.$('#dp-sel-traer').disabled);
  P.cambiar('#dp-lista [data-chg="dpsel"][data-oid="11"]', false);
  assert.deepStrictEqual(elegidos(P), []);
  assert.ok(P.$('#dp-sel-traer').disabled);
});

caso('elegir: «Elegir todos los que se pueden traer» marca esos y respeta el buscador; «Quitar» los saca', async () => {
  const P = await cargar(); await abrirDp(P);
  P.click('[data-act="dpseltodos"]');
  assert.deepStrictEqual(elegidos(P), [10, 11, 12]);                                          // el 13 no se puede traer
  assert.ok(/3 elegidos/.test(P.texto('#dp-sel-cuenta')), P.texto('#dp-sel-cuenta'));
  P.click('[data-act="dpselnada"]');
  assert.deepStrictEqual(elegidos(P), []);
  P.cambiar('#dp-q', 'filtro');
  P.$('#dp-q').dispatchEvent(new (require('./mini_dom.js').Evento)('input', P.$('#dp-q')));
  P.click('[data-act="dpseltodos"]');
  assert.deepStrictEqual(elegidos(P), [11, 12], 'solo los que muestra la búsqueda');
});

caso('elegir: lo que falta se calcula para los elegidos (y sin elegir, para todos)', async () => {
  const P = await cargar(); await abrirDp(P);
  assert.ok(/Ya salió del tambo/.test(P.texto('#dp-falta-cuerpo')) && /Sexo/.test(P.texto('#dp-falta-cuerpo')));            // sin elegir: el ranking de todos
  P.cambiar('#dp-lista [data-chg="dpsel"][data-oid="11"]', true);
  const t = P.texto('#dp-falta-cuerpo');
  assert.ok(/Días en seca/.test(t) && /Ya salió del tambo/.test(t), t);
  assert.ok(!/Sexo/.test(t), 'el 11 no usa «Sexo»: ' + t);
  assert.ok(/elegidos?/.test(P.texto('#dp-falta summary')), P.texto('#dp-falta summary'));
  P.cambiar('#dp-lista [data-chg="dpsel"][data-oid="12"]', true);
  const dos = P.$$('#dp-falta-cuerpo span').filter(s => /Ya salió del tambo/.test(s.textContent))[0];
  assert.ok(/2/.test(dos.textContent), 'lo piden los dos elegidos: ' + dos.textContent);
});

caso('elegir: si a los elegidos no les falta nada lo dice', async () => {
  const P = await cargar(); await abrirDp(P);
  P.cambiar('#dp-lista [data-chg="dpsel"][data-oid="10"]', true);
  assert.ok(/no les falta ningún campo/i.test(P.texto('#dp-falta-cuerpo')), P.texto('#dp-falta-cuerpo'));
});

caso('traer los elegidos: manda los números, cuenta lo que pasó, refresca la lista y saca de la elección lo resuelto', async () => {
  const P = await cargar(); await abrirDp(P);
  P.api.cuando('POST', /^\/api\/informes\/delpro\/traer$/, () => ({resultado: [{oid: 10, nombre: 'Animales por rodeo', estado: 'traido', id: 5}, {oid: 11, nombre: 'Con un filtro', estado: 'ya_estaba'},
    {oid: 12, nombre: 'Otro filtro', estado: 'error', motivo: 'No se pudo guardar este informe.'}], traidos: 1, ya_estaban: 1, no_se_pudieron: 1}));
  const antes = P.api.de('GET', /^\/api\/informes$/).length;
  P.click('[data-act="dpseltodos"]');
  P.click('#dp-sel-traer'); await P.flush();
  assert.deepStrictEqual(plano(P.api.de('POST', /\/delpro\/traer$/)[0].cuerpo), {oids: [10, 11, 12]});
  const m = P.texto('#dp-sel-msj');
  assert.ok(/1 traído/.test(m) && /1 ya estaba/.test(m) && /1 no se pudo/.test(m), m);
  assert.ok(P.api.de('GET', /^\/api\/informes$/).length > antes, 'la lista de informes se vuelve a leer');
  assert.deepStrictEqual(elegidos(P), [12], 'queda elegido el que falló, para reintentarlo');
});

caso('traer los elegidos: un doble clic manda un solo pedido', async () => {
  const P = await cargar(); await abrirDp(P);
  const d = P.diferido();
  P.api.cuando('POST', /^\/api\/informes\/delpro\/traer$/, () => d.promesa);
  P.click('[data-act="dpseltodos"]');
  P.click('#dp-sel-traer'); P.click('#dp-sel-traer'); await P.flush();
  assert.strictEqual(P.api.de('POST', /\/delpro\/traer$/).length, 1);
  d.resolver({resultado: [], traidos: 0, ya_estaban: 0, no_se_pudieron: 0}); await P.flush();
});

caso('traer los elegidos: si falla el servidor lo dice dentro del cuadro y no pierde la elección', async () => {
  const P = await cargar(); await abrirDp(P);
  P.api.cuando('POST', /^\/api\/informes\/delpro\/traer$/, () => P.error(502, {error: 'No se pudieron traer los informes de DelPro ahora.'}));
  P.click('[data-act="dpseltodos"]');
  P.click('#dp-sel-traer'); await P.flush();
  assert.ok(/No se pudieron traer/.test(P.texto('#dp-err')), P.texto('#dp-err'));
  assert.deepStrictEqual(elegidos(P), [10, 11, 12]);
  assert.ok(!P.$('#dp-sel-traer').disabled, 'se puede volver a intentar');
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Un campo de lista cerrada («sí/no», el estado de la reproducción): se elige de una lista en vez de escribirlo (tanda 1)                   */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const opcionesDe = (P, sel) => P.$$(sel + ' option').map(o => o.textContent);
const conCondicion = (P, cond) => { const d = P.t.nuevoDoc({nombre: 'Con lista', def: Object.assign(P.t.defVacia(), {condiciones: [cond]})}); P.t.activar(d.id); return d; };

caso('lista cerrada: «es» sobre un sí/no se elige de un desplegable con «No» y «Sí»', async () => {
  const P = await cargar();
  conCondicion(P, {campo: 'InMilk', op: 'es', valor: 'Sí'});
  const sel = '#filters select[data-chg="cv"][data-i="0"]';
  assert.ok(P.$(sel), 'tiene que ser un desplegable, no un campo de texto');
  assert.deepStrictEqual(opcionesDe(P, sel), ['No', 'Sí']);
  assert.strictEqual(P.$(sel).value, 'Sí');
});

caso('lista cerrada: elegir otro valor lo guarda en la condición', async () => {
  const P = await cargar();
  const d = conCondicion(P, {campo: 'InMilk', op: 'es', valor: 'Sí'});
  P.cambiar('#filters select[data-chg="cv"][data-i="0"]', 'No');
  assert.strictEqual(d.def.condiciones[0].valor, 'No');
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), [{campo: 'InMilk', op: 'es', valor: 'No'}]);
});

caso('lista cerrada: al elegir un sí/no como campo la condición arranca en «es Sí» (y no queda vacía, que se ignoraría)', async () => {
  const P = await cargar();
  const d = conCondicion(P, {campo: 'CurrentDIM', op: '>=', valor: '100'});
  P.cambiar('#filters [data-chg="ck"][data-i="0"]', 'InMilk');
  assert.strictEqual(d.def.condiciones[0].op, 'es');
  assert.strictEqual(d.def.condiciones[0].valor, 'Sí');
  assert.strictEqual(P.$('#filters select[data-chg="cv"][data-i="0"]').value, 'Sí');
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), [{campo: 'InMilk', op: 'es', valor: 'Sí'}]);          // lo que se ve es lo que viaja
});

caso('lista cerrada: el estado de la reproducción arranca en su primer valor', async () => {
  const P = await cargar();
  const d = conCondicion(P, {campo: 'CurrentDIM', op: '>=', valor: '100'});
  P.cambiar('#filters [data-chg="ck"][data-i="0"]', 'CurrentReproductionStatus');
  assert.deepStrictEqual([d.def.condiciones[0].op, d.def.condiciones[0].valor], ['es', 'Ternera']);
  assert.deepStrictEqual(opcionesDe(P, '#filters select[data-chg="cv"][data-i="0"]'), ['Ternera', 'Vaquillona', 'Fresca', 'Inseminada', 'Abierta', 'Preñada', 'Seca', 'Dada de baja']);
});

caso('estado de la reproducción: cada animal lleva el color de su estado, y «Dada de baja» sin espacios en la clase', async () => {
  const P = await cargar();
  const col = {id: 'CurrentReproductionStatus', alias: 'c0', etiqueta: 'Estado de la reproducción', tipo: 'txt', unidad: '', decimales: 0, resumen: 'none', verificado: false, calculado: false};
  P.api.cuando('POST', /^\/api\/informes\/ejecutar$/, () => Object.assign({}, P.RESULTADO_VACIO, {columnas: [col], filas: [['Dada de baja'], ['Fresca'], [null]], claves_filas: null}));
  const d = P.t.nuevoDoc({nombre: 'Estados', def: Object.assign(P.t.defVacia(), {columnas: [{campo: 'CurrentReproductionStatus'}]})});
  P.t.activar(d.id);
  P.click('#btn-run'); await P.flush();
  assert.deepStrictEqual(Array.from(P.$$('span.st'), e => e.attrs.class), ['st st-Dada-de-baja', 'st st-Fresca']);
});

caso('lista cerrada: una condición vieja con un valor que no está en la lista se corrige al mostrarla', async () => {
  const P = await cargar();
  const d = conCondicion(P, {campo: 'InMilk', op: 'es', valor: ''});
  assert.strictEqual(d.def.condiciones[0].valor, 'Sí');
  assert.strictEqual(P.$('#filters select[data-chg="cv"][data-i="0"]').value, 'Sí');
});

caso('lista cerrada: «contiene» y «es uno de» siguen siendo texto libre; volver a «es» vuelve al desplegable', async () => {
  const P = await cargar();
  const d = conCondicion(P, {campo: 'CurrentReproductionStatus', op: 'es', valor: 'Seca'});
  P.cambiar('#filters [data-chg="co"][data-i="0"]', 'contiene');
  assert.ok(!P.$('#filters select[data-chg="cv"]'), 'contiene se escribe');
  assert.ok(P.$('#filters input[data-chg="cv"]'));
  P.cambiar('#filters [data-chg="co"][data-i="0"]', 'es');
  assert.ok(P.$('#filters select[data-chg="cv"][data-i="0"]'));
  assert.ok(['Ternera', 'Vaquillona', 'Fresca', 'Inseminada', 'Abierta', 'Preñada', 'Seca', 'Dada de baja'].indexOf(d.def.condiciones[0].valor) >= 0, d.def.condiciones[0].valor);
});

caso('lista cerrada: un campo de texto común sigue siendo un campo de texto', async () => {
  const P = await cargar();
  conCondicion(P, {campo: 'Number', op: 'es', valor: '1234'});
  assert.ok(P.$('#filters input[data-chg="cv"][data-i="0"]'));
  assert.ok(!P.$('#filters select[data-chg="cv"]'));
});

const resumenDe = i => '#chips select[data-chg="rs"][data-i="' + i + '"]';

caso('resumen de un sí/no: se ofrece «Cantidad de «Sí»» además del conteo, y elegirlo viaja como suma sin borrarse', async () => {
  const P = await cargar();
  const d = P.t.nuevoDoc({nombre: 'Resúmenes', def: Object.assign(P.t.defVacia(), {columnas: [{campo: 'Number'}, {campo: 'InMilk'}, {campo: 'CurrentDIM'}]})});
  P.t.activar(d.id);
  assert.deepStrictEqual(opcionesDe(P, resumenDe(0)), ['Sin resumen', 'Conteo']);                                  // un texto cualquiera
  assert.deepStrictEqual(opcionesDe(P, resumenDe(1)), ['Sin resumen', 'Cantidad de «Sí»', 'Conteo']);
  assert.deepStrictEqual(opcionesDe(P, resumenDe(2)), ['Sin resumen', 'Suma', 'Promedio', 'Mínimo', 'Máximo', 'Conteo']);
  P.cambiar(resumenDe(1), 'sum');
  assert.strictEqual(d.def.columnas[1].resumen, 'sum');
  assert.strictEqual(P.$(resumenDe(1)).value, 'sum');
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).columnas[1]), {campo: 'InMilk', resumen: 'sum'});
  P.cambiar(resumenDe(2), 'avg');                                                                                  // otro cambio no se lo lleva puesto
  assert.strictEqual(d.def.columnas[1].resumen, 'sum');
});

caso('resumen de un sí/no: unas reglas que dan «Sí» o «No» conservan su suma; las que dan otros textos solo se cuentan', async () => {
  const P = await cargar();
  const siNo = {id: 'calc_1', etiqueta: 'Para revisar', tipo: 'reglas', formula: "Iif([CurrentDIM] > 5, 'Sí', 'No')"};
  const otra = {id: 'calc_2', etiqueta: 'Categoría', tipo: 'reglas', formula: "Iif([CurrentDIM] > 5, 'Alta', 'Baja')"};
  const d = P.t.nuevoDoc({nombre: 'Reglas', def: Object.assign(P.t.defVacia(), {calculados: [siNo, otra], columnas: [{campo: 'Number'}, {campo: 'calc_1', resumen: 'sum'}, {campo: 'calc_2'}]})});
  P.t.activar(d.id);
  assert.deepStrictEqual(opcionesDe(P, resumenDe(1)), ['Sin resumen', 'Cantidad de «Sí»', 'Conteo']);
  assert.deepStrictEqual(opcionesDe(P, resumenDe(2)), ['Sin resumen', 'Conteo']);
  P.cambiar(resumenDe(2), 'count');                                                                                // un cambio normaliza la definición
  assert.strictEqual(d.def.columnas[1].resumen, 'sum');
  assert.strictEqual(P.$(resumenDe(1)).value, 'sum');
});

caso('resumen de un sí/no: la cifra dice «Sí», y en «solo el resumen» el encabezado dice «Cantidad de «Sí»»', async () => {
  const P = await cargar();
  const numero = {id: 'Number', alias: 'c0', etiqueta: 'Número del animal', tipo: 'txt', unidad: '', decimales: 0, resumen: 'count', verificado: true, calculado: false};
  const enOrdeno = {id: 'InMilk', alias: 'c1', etiqueta: 'En ordeño', tipo: 'txt', unidad: '', decimales: 0, resumen: 'sum', si_no: true, verificado: false, calculado: false};
  let conLista = true;
  P.api.cuando('POST', /^\/api\/informes\/ejecutar$/, () => Object.assign({}, P.RESULTADO_VACIO, {columnas: [numero, enOrdeno], filas: conLista ? [['1', 'Sí']] : [], claves_filas: null,
    detalle: conLista, totales: {n: 1214, resumenes: {c0: 1214, c1: 1012}}}));
  const d = P.t.nuevoDoc({nombre: 'En ordeño', def: Object.assign(P.t.defVacia(), {columnas: [{campo: 'Number', resumen: 'count'}, {campo: 'InMilk', resumen: 'sum'}]})});
  P.t.activar(d.id);
  P.click('#btn-run'); await P.flush();
  assert.deepStrictEqual(Array.from(P.$$('tfoot td'), td => td.textContent).slice(1), ['Conteo1.214', 'Sí1.012']);
  conLista = false;
  P.click('#btn-run'); await P.flush();
  const encabezados = Array.from(P.$$('thead th'), th => th.textContent);
  assert.ok(encabezados.some(t => t.indexOf('En ordeño · Cantidad de «Sí»') === 0), encabezados.join(' | '));
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Fechas relativas a «Calcular al»: «dia+N» y «semana+N» (tests/test_informes_fechas_relativas.py)                                          */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const conFecha = (P, valor, op) => { const d = P.t.nuevoDoc({nombre: 'Relativas', hoy: '2026-11-30', def: Object.assign(P.t.defVacia(), {condiciones: [{campo: 'LastCalvingDate', op: op || '=', valor}]})}); P.t.activar(d.id); return d; };
const enCondicion = que => '#filters [data-chg="' + que + '"][data-i="0"]';

caso('fecha relativa: se elige «según «Calcular al»», con los días o semanas y la fecha concreta que resulta', async () => {
  const P = await cargar();
  conFecha(P, 'dia+1');
  assert.deepStrictEqual(opcionesDe(P, enCondicion('cm')), ['Fecha', 'Según «Calcular al»']);
  assert.strictEqual(P.$(enCondicion('cm')).value, 'rel');
  assert.strictEqual(P.$(enCondicion('crn')).value, '1');
  assert.strictEqual(P.$(enCondicion('cru')).value, 'dia');
  assert.ok(P.texto('#filters').indexOf('= mar 01/12/2026') >= 0, P.texto('#filters'));
  assert.ok(!P.$(enCondicion('cv')), 'sin el casillero de fecha');
});

caso('fecha relativa: cambiar los días o las semanas cambia la condición y lo que viaja al servidor', async () => {
  const P = await cargar();
  const d = conFecha(P, 'dia+0', '>=');
  P.cambiar(enCondicion('crn'), '-3');
  assert.strictEqual(d.def.condiciones[0].valor, 'dia-3');
  assert.ok(P.texto('#filters').indexOf('= vie 27/11/2026') >= 0, P.texto('#filters'));
  P.cambiar(enCondicion('cru'), 'semana');
  assert.strictEqual(d.def.condiciones[0].valor, 'semana-3');
  P.cambiar(enCondicion('crn'), '-1');
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), [{campo: 'LastCalvingDate', op: '>=', valor: 'semana-1'}]);
  assert.ok(P.texto('#filters').indexOf('= lun 23/11/2026') >= 0, P.texto('#filters'));
  P.cambiar(enCondicion('crn'), '');                                                           // vacío o ilegible vuelve a 0
  assert.strictEqual(d.def.condiciones[0].valor, 'semana+0');
});

caso('fecha relativa: pasar a una fecha fija deja la que resultaba, y volver arranca en el día de «Calcular al»', async () => {
  const P = await cargar();
  const d = conFecha(P, 'dia-2');
  P.cambiar(enCondicion('cm'), 'fecha');
  assert.strictEqual(d.def.condiciones[0].valor, '2026-11-28');
  assert.strictEqual(P.$(enCondicion('cv')).value, '2026-11-28');
  P.cambiar(enCondicion('cm'), 'rel');
  assert.strictEqual(d.def.condiciones[0].valor, 'dia+0');
});

caso('fecha relativa: al cambiar «Calcular al» se ve la fecha nueva', async () => {
  const P = await cargar();
  conFecha(P, 'dia+1');
  P.cambiar('#hoy', '2026-12-31');
  assert.ok(P.texto('#filters').indexOf('= vie 01/01/2027') >= 0, P.texto('#filters'));
});

caso('fecha relativa: en la hoja impresa se escribe como en el Excel', async () => {
  const P = await cargar();
  const d = conFecha(P, 'semana-1', '>=');
  assert.strictEqual(P.t.textoCondicion(d, d.def.condiciones[0]), 'Fecha del último parto ≥ lun 23/11/2026 (el lunes de la semana de «Calcular al», 1 semana antes)');
});

caso('fecha fija: sigue siendo un casillero de fecha', async () => {
  const P = await cargar();
  conFecha(P, '2026-11-01');
  assert.strictEqual(P.$(enCondicion('cm')).value, 'fecha');
  assert.strictEqual(P.$(enCondicion('cv')).value, '2026-11-01');
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* El aviso de un informe traído de DelPro sobrevive al guardado (completitud #1)                                                           */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const AVISOS_DELPRO = ['No se trajo la condición «Días en ordeño > 30»: el informe puede mostrar más animales.', 'En DelPro incluía también a los animales descartados.'];
const traidoDeDelpro = (P, extra) => P.t.abrirComoNuevo('Informe de ejemplo traído', {columnas: [{campo: 'Number'}], condiciones: []},
  Object.assign({titulo: 'Traído de DelPro', sub: '«Informe de ejemplo» · Carpeta', cerrado: false, chip: ['Parcial', 'warn'],
    grupos: [{clase: 'contenido', titulo: 'Cambia qué animales aparecen', items: AVISOS_DELPRO.map(texto => ({texto, detalle: ['un detalle']}))},
             {clase: 'info', titulo: 'Para tener en cuenta', items: [{texto: 'Algo menor.', detalle: []}]}],
    alGuardar: 'Ojo: no trae todo lo que tenía en DelPro, así que puede mostrar animales de más o de menos.'}, extra || {}));

caso('origen: al guardar un informe traído con diferencias viaja la nota con las diferencias que cambian los animales (y nada más)', async () => {
  const P = await cargar();
  const d = traidoDeDelpro(P);
  P.api.cuando('POST', /^\/api\/informes$/, () => ({id: 7, nombre: 'Informe de ejemplo traído'}));
  await P.t.guardar(d, false);
  const cuerpo = P.api.de('POST', /^\/api\/informes$/).pop().cuerpo;
  assert.deepStrictEqual(plano(cuerpo.origen), {titulo: 'Traído de DelPro', sub: '«Informe de ejemplo» · Carpeta', avisos: AVISOS_DELPRO});
  assert.ok(!('origen' in cuerpo.definicion), 'la nota no es parte de la definición');
});

caso('origen: guardar de nuevo un informe ya guardado manda la misma nota; «Guardar como…» también', async () => {
  const P = await cargar();
  const d = traidoDeDelpro(P);
  P.api.cuando('POST', /^\/api\/informes$/, () => ({id: 7, nombre: 'Informe de ejemplo traído'}));
  P.api.cuando('PUT', /^\/api\/informes\/7$/, () => ({id: 7, nombre: 'Informe de ejemplo traído'}));
  await P.t.guardar(d, false);
  await P.t.guardar(d, false);
  assert.deepStrictEqual(plano(P.api.de('PUT', /^\/api\/informes\/7$/).pop().cuerpo.origen.avisos), AVISOS_DELPRO);
  await P.t.guardar(d, true);
  assert.deepStrictEqual(plano(P.api.de('POST', /^\/api\/informes$/).pop().cuerpo.origen.avisos), AVISOS_DELPRO);
});

caso('origen: sin diferencias que cambien los animales no se manda ninguna nota (informe a mano, completo o con diferencias de presentación)', async () => {
  const P = await cargar();
  P.api.cuando('POST', /^\/api\/informes$/, () => ({id: 9, nombre: 'Uno'}));
  const aMano = P.t.nuevoDoc({nombre: 'A mano', def: Object.assign(P.t.defVacia(), {columnas: [{campo: 'Number'}]})});
  await P.t.guardar(aMano, false);
  const completo = traidoDeDelpro(P, {grupos: [], chip: ['Completo', 'ok']});
  await P.t.guardar(completo, false);
  const solo_info = traidoDeDelpro(P, {grupos: [{clase: 'info', titulo: 'Para tener en cuenta', items: [{texto: 'Algo menor.', detalle: []}]}]});
  await P.t.guardar(solo_info, false);
  for (const llamada of P.api.de('POST', /^\/api\/informes$/)) assert.ok(!('origen' in llamada.cuerpo), JSON.stringify(llamada.cuerpo));
});

caso('origen: el aviso de «Guardado» ya no dice «más animales» (los descartados muestran menos)', async () => {
  const P = await cargar();
  const d = traidoDeDelpro(P, {alGuardar: undefined});
  assert.strictEqual(P.t.avisoAlGuardar(d), '');                                              // sin texto no hay aviso
  const fuente = require('fs').readFileSync(require('path').join(__dirname, '..', '..', 'templates', 'informes.html'), 'utf8');
  assert.ok(/AL_GUARDAR_DELPRO = 'Ojo: no trae todo lo que tenía en DelPro, así que puede mostrar animales de más o de menos/.test(fuente));
  assert.ok(!/AL_GUARDAR_DELPRO = [^\n]*puede mostrar más animales\./.test(fuente));          // (la etiqueta «filtro sin traer: puede mostrar más animales» de la lista SÍ es cierta: solo sale con un filtro)
});

caso('origen: al reabrir el informe guardado vuelve el aviso, minimizado, con «Ver el aviso» y el botón de quitarlo', async () => {
  const P = await cargar();
  const nota = {titulo: 'Traído de DelPro', sub: '«Informe de ejemplo»', avisos: AVISOS_DELPRO};
  P.api.cuando('GET', /^\/api\/informes\/7$/, () => ({id: 7, nombre: 'Informe de ejemplo traído', favorito: false, definicion: {columnas: [{campo: 'Number'}]}, origen: nota}));
  await P.t.abrirInforme(7); await P.flush();
  const d = P.t.docAct();
  assert.strictEqual(d.sid, 7);
  assert.ok(d.importado && d.importado.cerrado, 'el aviso vuelve minimizado');
  assert.ok(/Ver el aviso/.test(P.texto('#importado')), P.texto('#importado'));
  assert.ok(/Traído de DelPro/.test(P.texto('#importado')));
  P.click('[data-act="abririmp"]');
  for (const a of AVISOS_DELPRO) assert.ok(P.texto('#importado').indexOf(a) >= 0, a);
  assert.ok(P.$('#importado [data-act="quitarimp"]'), 'se puede dar por revisado');
  assert.ok(!P.t.sucio(d), 'abrirlo no lo deja «sin guardar»');
});

caso('origen: un informe guardado sin nota se abre sin aviso', async () => {
  const P = await cargar();
  P.api.cuando('GET', /^\/api\/informes\/8$/, () => ({id: 8, nombre: 'A mano', favorito: false, definicion: {columnas: [{campo: 'Number'}]}, origen: null}));
  await P.t.abrirInforme(8); await P.flush();
  assert.ok(!P.t.docAct().importado);
  assert.strictEqual(P.texto('#importado'), '');
});

caso('origen: «Quitar este aviso» lo borra del servidor (origen null) y de la pantalla', async () => {
  const P = await cargar();
  const nota = {titulo: 'Traído de DelPro', sub: '', avisos: AVISOS_DELPRO};
  P.api.cuando('GET', /^\/api\/informes\/7$/, () => ({id: 7, nombre: 'Informe de ejemplo traído', favorito: false, definicion: {columnas: [{campo: 'Number'}]}, origen: nota}));
  P.api.cuando('PUT', /^\/api\/informes\/7$/, () => ({id: 7, nombre: 'Informe de ejemplo traído', origen: null}));
  await P.t.abrirInforme(7); await P.flush();
  P.click('[data-act="abririmp"]');
  P.click('[data-act="quitarimp"]'); await P.flush();
  const put = P.api.de('PUT', /^\/api\/informes\/7$/).pop();
  assert.deepStrictEqual(plano(put.cuerpo), {origen: null});                                  // solo la nota: no toca el nombre ni la definición
  assert.ok(!P.t.docAct().importado);
  assert.strictEqual(P.texto('#importado'), '');
});

caso('origen: si no se pudo quitar, el aviso queda y se dice por qué', async () => {
  const P = await cargar();
  P.api.cuando('GET', /^\/api\/informes\/7$/, () => ({id: 7, nombre: 'Uno', favorito: false, definicion: {columnas: [{campo: 'Number'}]}, origen: {titulo: 'Traído de DelPro', sub: '', avisos: AVISOS_DELPRO}}));
  P.api.cuando('PUT', /^\/api\/informes\/7$/, () => P.error(500, {error: 'No se pudo guardar.'}));
  await P.t.abrirInforme(7); await P.flush();
  P.click('[data-act="abririmp"]');
  P.click('[data-act="quitarimp"]'); await P.flush();
  assert.ok(P.t.docAct().importado, 'el aviso sigue');
});

caso('origen: la lista marca los informes traídos con diferencias', async () => {
  const P = await cargar();
  P.api.cuando('GET', /^\/api\/informes$/, () => ({informes: [
    {id: 1, nombre: 'Con aviso', favorito: false, n_columnas: 2, modificado: '2026-11-20T10:00:00', con_aviso: true},
    {id: 2, nombre: 'Sin aviso', favorito: false, n_columnas: 2, modificado: '2026-11-21T10:00:00', con_aviso: false}]}));
  await P.t.refrescarLista();
  P.t.renderList();
  const filas = P.$$('#ltable tbody tr');
  assert.strictEqual(filas.length, 2);
  assert.ok(/traído de DelPro/.test(filas[0].textContent), filas[0].textContent);
  assert.ok(!/traído de DelPro/.test(filas[1].textContent), filas[1].textContent);
});

caso('origen: «Programar envío» avisa que el mensaje va a decir que viene de DelPro con diferencias; sin nota no dice nada', async () => {
  const P = await cargar();
  const nota = {titulo: 'Traído de DelPro', sub: '', avisos: AVISOS_DELPRO};
  P.api.cuando('GET', /^\/api\/informes\/7$/, () => ({id: 7, nombre: 'Informe de ejemplo traído', favorito: false, definicion: {columnas: [{campo: 'Number'}]}, origen: nota}));
  P.api.cuando('GET', /^\/api\/informes\/8$/, () => ({id: 8, nombre: 'A mano', favorito: false, definicion: {columnas: [{campo: 'Number'}]}, origen: null}));
  await P.t.abrirInforme(7); await P.flush();
  P.click('#btn-prog'); await P.flush();
  assert.ok(/se trajo de DelPro con diferencias/.test(P.texto('#prog-nota')), P.texto('#prog-nota'));
  P.click('#prog-cerrar');
  await P.t.abrirInforme(8); await P.flush();
  P.click('#btn-prog'); await P.flush();
  assert.ok(!/DelPro/.test(P.texto('#prog-nota')), P.texto('#prog-nota'));
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Archivar, restaurar y eliminar informes                                                                                                  */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const filaInf = (id, nombre, extra) => Object.assign({id, nombre, favorito: false, n_columnas: 2, modificado: '2026-11-20T10:00:00', con_aviso: false}, extra || {});
/* Un servidor de mentira con dos listas (activos y archivados) que se mueven con archivar, restaurar y eliminar. */
async function conArchivos(P, activos, archivados, envios) {
  const E = {activos: activos.slice(), arch: archivados.slice(), pausados: [], envios: envios || {}};
  P.api.cuando('GET', /^\/api\/informes$/, c => ({informes: c.consulta.indexOf('archivados=1') >= 0 ? E.arch : E.activos}));
  P.api.cuando('GET', /^\/api\/informes\/envios$/, () => ({envios: E.envios}));
  P.api.cuando('POST', /^\/api\/informes\/\d+\/archivar$/, c => {
    const id = +c.ruta.split('/')[3], i = E.activos.find(x => x.id === id);
    E.activos = E.activos.filter(x => x.id !== id); E.arch.push(Object.assign({}, i, {archivado: '2026-11-24T12:00:00Z'}));
    const tenia = !!(E.envios[id] && E.envios[id].activo);
    if (tenia) { E.envios[id].activo = false; E.pausados.push(id); }
    return {informe: i, envio_pausado: tenia};
  });
  P.api.cuando('POST', /^\/api\/informes\/\d+\/restaurar$/, c => {
    const id = +c.ruta.split('/')[3], i = E.arch.find(x => x.id === id);
    E.arch = E.arch.filter(x => x.id !== id); E.activos.push(Object.assign({}, i, {archivado: null}));
    return {informe: i};
  });
  P.api.cuando('DELETE', /^\/api\/informes\/\d+$/, c => { const id = +c.ruta.split('/')[3]; E.arch = E.arch.filter(x => x.id !== id); return {ok: true}; });
  await P.t.refrescarLista(); await P.t.refrescarEnvios(); P.t.renderList();
  return E;
}
const botones = (P, accion) => P.$$('#ltable [data-act="' + accion + '"]').filter(b => b.tag === 'button');

caso('archivar: cada informe de la lista tiene su botón «Archivar»; al tocarlo sale de la lista y lo avisa', async () => {
  const P = await cargar();
  await conArchivos(P, [filaInf(1, 'Uno'), filaInf(2, 'Dos')], []);
  assert.strictEqual(botones(P, 'archivar').length, 2);
  P.click('#ltable [data-act="archivar"][data-id="1"]'); await P.flush();
  assert.ok(P.api.de('POST', /\/informes\/1\/archivar$/).length === 1);
  assert.ok(!/Uno/.test(P.texto('#ltable')), 'ya no está en la lista');
  assert.ok(/Dos/.test(P.texto('#ltable')));
  assert.ok(/Archivado: «Uno»/.test(P.texto('#toast')), P.texto('#toast'));
});

caso('archivar: tocar «Archivar» no abre el informe', async () => {
  const P = await cargar();
  await conArchivos(P, [filaInf(1, 'Uno')], []);
  P.click('#ltable [data-act="archivar"][data-id="1"]'); await P.flush();
  assert.strictEqual(P.api.de('GET', /^\/api\/informes\/1$/).length, 0);
});

caso('archivar: si tenía el envío programado, el aviso dice que quedó en pausa', async () => {
  const P = await cargar();
  const E = await conArchivos(P, [filaInf(1, 'Uno'), filaInf(2, 'Dos')], [], {1: {activo: true, proximo_texto: 'lun 30/11/2026 08:00'}});
  P.click('#ltable [data-act="archivar"][data-id="1"]'); await P.flush();
  assert.ok(/envío programado quedó en pausa/.test(P.texto('#toast')), P.texto('#toast'));
  assert.deepStrictEqual(E.pausados, [1]);
  P.click('#ltable [data-act="archivar"][data-id="2"]'); await P.flush();
  assert.ok(!/en pausa/.test(P.texto('#toast')), 'el que no tenía envío no lo dice: ' + P.texto('#toast'));
});

caso('archivar: un informe abierto con cambios sin guardar no se archiva y se explica', async () => {
  const P = await cargar();
  await conArchivos(P, [filaInf(1, 'Uno')], []);
  const d = P.t.nuevoDoc({sid: 1, nombre: 'Uno', def: P.t.defVacia(), guardado: true});
  d.def.condiciones.push({campo: 'CurrentDIM', op: '>=', valor: '100'});               // un cambio sin guardar
  assert.ok(P.t.sucio(d));
  P.t.activar('list');
  P.click('#ltable [data-act="archivar"][data-id="1"]'); await P.flush();
  assert.strictEqual(P.api.de('POST', /\/archivar$/).length, 0, 'no se mandó nada');
  assert.ok(/cambios sin guardar/.test(P.texto('#toast')), P.texto('#toast'));
  assert.ok(P.t.docs.some(x => x.sid === 1), 'la pestaña sigue abierta');
});

caso('archivar: un informe abierto y sin cambios se cierra al archivarlo', async () => {
  const P = await cargar();
  await conArchivos(P, [filaInf(1, 'Uno')], []);
  P.t.nuevoDoc({sid: 1, nombre: 'Uno', def: P.t.defVacia(), guardado: true});
  P.t.activar('list');
  P.click('#ltable [data-act="archivar"][data-id="1"]'); await P.flush();
  assert.ok(!P.t.docs.some(x => x.sid === 1), 'la pestaña se cerró');
  assert.strictEqual(P.t.activeId, 'list');
});

caso('archivar: si falla el servidor lo dice y el informe queda en la lista', async () => {
  const P = await cargar();
  await conArchivos(P, [filaInf(1, 'Uno')], []);
  P.api.cuando('POST', /\/archivar$/, () => P.error(404, {error: 'Ese informe no existe.'}));
  P.click('#ltable [data-act="archivar"][data-id="1"]'); await P.flush();
  assert.ok(/Ese informe no existe/.test(P.texto('#toast')), P.texto('#toast'));
  assert.ok(/Uno/.test(P.texto('#ltable')));
});

caso('archivados: «Ver archivados (N)» muestra solo los archivados, con Restaurar y Eliminar; «Volver» regresa', async () => {
  const P = await cargar();
  await conArchivos(P, [filaInf(1, 'Uno')], [filaInf(7, 'Viejo', {archivado: '2026-11-20T09:00:00Z'}), filaInf(8, 'Otro viejo', {archivado: '2026-11-21T09:00:00Z'})]);
  assert.ok(/Ver archivados \(2\)/.test(P.texto('#btn-verarch')), P.texto('#btn-verarch'));
  P.click('#btn-verarch');
  assert.ok(/Viejo/.test(P.texto('#ltable')) && /Otro viejo/.test(P.texto('#ltable')));
  assert.ok(!/\bUno\b/.test(P.texto('#ltable')), 'los activos no se mezclan');
  assert.strictEqual(botones(P, 'restaurar').length, 2);
  assert.strictEqual(botones(P, 'eliminar').length, 2);
  assert.strictEqual(botones(P, 'archivar').length, 0);
  assert.ok(/Volver a los informes/.test(P.texto('#btn-verarch')));
  P.click('#btn-verarch');
  assert.ok(/Uno/.test(P.texto('#ltable')) && !/Viejo/.test(P.texto('#ltable')));
});

caso('archivados: sin archivados el botón no se ofrece, y el buscador también filtra los archivados', async () => {
  const P = await cargar();
  await conArchivos(P, [filaInf(1, 'Uno')], []);
  assert.ok(P.$('#btn-verarch').hidden, 'sin archivados no hay nada que ver');
  const Q = await cargar();
  await conArchivos(Q, [], [filaInf(7, 'Viejo uno', {archivado: '2026-11-20T09:00:00Z'}), filaInf(8, 'Otro', {archivado: '2026-11-21T09:00:00Z'})]);
  Q.click('#btn-verarch');
  Q.cambiar('#lq', 'viejo'); Q.$('#lq').dispatchEvent(new (require('./mini_dom.js').Evento)('input', Q.$('#lq')));
  assert.ok(/Viejo uno/.test(Q.texto('#ltable')) && !/Otro/.test(Q.texto('#ltable')));
});

caso('restaurar: vuelve a la lista y, si tenía envío, avisa que sigue en pausa', async () => {
  const P = await cargar();
  await conArchivos(P, [filaInf(1, 'Uno')], [filaInf(7, 'Viejo', {archivado: '2026-11-20T09:00:00Z'})], {7: {activo: false}});
  P.click('#btn-verarch');
  P.click('#ltable [data-act="restaurar"][data-id="7"]'); await P.flush();
  assert.strictEqual(P.api.de('POST', /\/informes\/7\/restaurar$/).length, 1);
  assert.ok(/Restaurado: «Viejo»/.test(P.texto('#toast')) && /sigue en pausa/.test(P.texto('#toast')), P.texto('#toast'));
  assert.ok(P.$('#btn-verarch').hidden, 'ya no quedan archivados: se vuelve a la lista de informes');
  assert.ok(/Viejo/.test(P.texto('#ltable')) && /Uno/.test(P.texto('#ltable')), P.texto('#ltable'));
});

caso('restaurar: uno sin envío no habla de pausa', async () => {
  const P = await cargar();
  await conArchivos(P, [], [filaInf(7, 'Viejo', {archivado: '2026-11-20T09:00:00Z'})]);
  P.click('#btn-verarch');
  P.click('#ltable [data-act="restaurar"][data-id="7"]'); await P.flush();
  assert.ok(/Restaurado: «Viejo»/.test(P.texto('#toast')) && !/pausa/.test(P.texto('#toast')), P.texto('#toast'));
});

caso('eliminar: el primer toque pide confirmar y no manda nada; el segundo elimina', async () => {
  const P = await cargar();
  await conArchivos(P, [], [filaInf(7, 'Viejo', {archivado: '2026-11-20T09:00:00Z'}), filaInf(8, 'Otro', {archivado: '2026-11-20T09:00:00Z'})]);
  P.click('#btn-verarch');
  P.click('#ltable [data-act="eliminar"][data-id="7"]'); await P.flush();
  assert.strictEqual(P.api.de('DELETE', /\/informes\/7$/).length, 0, 'todavía no se mandó');
  assert.ok(/otra vez/i.test(P.texto('#ltable [data-act="eliminar"][data-id="7"]')), P.texto('#ltable [data-act="eliminar"][data-id="7"]'));
  assert.ok(!/otra vez/i.test(P.texto('#ltable [data-act="eliminar"][data-id="8"]')), 'solo el tocado pide confirmar');
  P.click('#ltable [data-act="eliminar"][data-id="7"]'); await P.flush();
  assert.strictEqual(P.api.de('DELETE', /\/informes\/7$/).length, 1);
  assert.ok(!/Viejo/.test(P.texto('#ltable')) && /Otro/.test(P.texto('#ltable')));
  assert.ok(/Eliminado: «Viejo»/.test(P.texto('#toast')), P.texto('#toast'));
});

caso('eliminar: tocar otro informe en el medio vuelve a pedir confirmación, y pasado un rato también', async () => {
  const P = await cargar();
  await conArchivos(P, [], [filaInf(7, 'Viejo', {archivado: '2026-11-20T09:00:00Z'}), filaInf(8, 'Otro', {archivado: '2026-11-20T09:00:00Z'})]);
  P.click('#btn-verarch');
  P.click('#ltable [data-act="eliminar"][data-id="7"]');
  P.click('#ltable [data-act="eliminar"][data-id="8"]'); await P.flush();
  assert.strictEqual(P.api.de('DELETE', /\/informes\/\d+$/).length, 0, 'el segundo toque fue sobre OTRO informe: pide confirmar de nuevo');
  P.avanzar(8000);
  assert.ok(!/otra vez/i.test(P.texto('#ltable')), 'la confirmación vence sola');
  P.click('#ltable [data-act="eliminar"][data-id="8"]'); await P.flush();
  assert.strictEqual(P.api.de('DELETE', /\/informes\/\d+$/).length, 0, 'vencida: otra vez pide confirmar');
});

caso('eliminar: si el servidor dice que no, lo muestra y el informe sigue archivado', async () => {
  const P = await cargar();
  await conArchivos(P, [], [filaInf(7, 'Viejo', {archivado: '2026-11-20T09:00:00Z'})]);
  P.api.cuando('DELETE', /\/informes\/7$/, () => P.error(409, {error: 'Archivalo primero: solo se elimina un informe archivado.'}));
  P.click('#btn-verarch');
  P.click('#ltable [data-act="eliminar"][data-id="7"]'); await P.flush();
  P.click('#ltable [data-act="eliminar"][data-id="7"]'); await P.flush();
  assert.ok(/Archivalo primero/.test(P.texto('#toast')), P.texto('#toast'));
  assert.ok(/Viejo/.test(P.texto('#ltable')));
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* «Sin dato», «con dato» y «no es ninguno de» (30/11/2026)                                                                                */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const conDeFiltro = (P, cond) => { const d = P.t.nuevoDoc({nombre: 'Vacíos', def: Object.assign(P.t.defVacia(), {condiciones: [cond]})}); P.t.activar(d.id); return d; };
const opciones = (P, sel) => P.$$(sel + ' option').map(o => o.attrs.value);

caso('sin dato: no pide valor, no muestra el campo del valor y viaja solo el campo y el operador', async () => {
  const P = await cargar();
  const d = conDeFiltro(P, {campo: 'CurrentDIM', op: '>=', valor: '100'});
  P.cambiar('#filters [data-chg="co"][data-i="0"]', 'sin_dato');
  assert.ok(!P.$('#filters [data-chg="cv"]'), 'no hay dónde escribir un valor');
  assert.strictEqual(P.foco(), 'select[data-chg="co"][data-i="0"]');
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), [{campo: 'CurrentDIM', op: 'sin_dato'}]);
  P.click('#btn-run'); await P.flush();
  assert.deepStrictEqual(P.api.de('POST', /\/ejecutar$/).pop().cuerpo.condiciones, [{campo: 'CurrentDIM', op: 'sin_dato'}]);
});

caso('con dato: volver a un operador con valor muestra el campo vacío y no viaja hasta completarlo', async () => {
  const P = await cargar();
  const d = conDeFiltro(P, {campo: 'LastCalvingDate', op: 'con_dato'});
  assert.ok(!P.$('#filters [data-chg="cv"]'));
  P.cambiar('#filters [data-chg="co"][data-i="0"]', '<=');
  assert.ok(P.$('#filters input[data-chg="cv"][data-i="0"]'));
  assert.strictEqual(d.def.condiciones[0].valor, '');
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), []);
});

caso('no es ninguno de: es una lista, como «es uno de», y al pasar de una a otra se conserva', async () => {
  const P = await cargar();
  const d = conDeFiltro(P, {campo: 'AnimalGroupNumber', op: 'en', valor: '3, 4'});
  P.cambiar('#filters [data-chg="co"][data-i="0"]', 'no_en');
  assert.strictEqual(P.$('#filters input[data-chg="cv"][data-i="0"]').value, '3, 4');
  assert.deepStrictEqual(plano(P.t.limpiaDef(d.def).condiciones), [{campo: 'AnimalGroupNumber', op: 'no_en', valor: ['3', '4']}]);
  P.cambiar('#filters [data-chg="co"][data-i="0"]', '=');
  assert.strictEqual(d.def.condiciones[0].valor, '3', 'queda el primero de la lista');
});

caso('sí/no: no ofrece «sin dato» (nunca queda vacío); los demás campos sí', async () => {
  const P = await cargar();
  conDeFiltro(P, {campo: 'InMilk', op: 'es', valor: 'Sí'});
  const deSiNo = opciones(P, '#filters [data-chg="co"]');
  assert.ok(deSiNo.indexOf('sin_dato') < 0 && deSiNo.indexOf('con_dato') < 0 && deSiNo.indexOf('no_en') >= 0, deSiNo.join());
  P.cambiar('#filters [data-chg="ck"][data-i="0"]', 'CurrentReproductionStatus');
  assert.ok(opciones(P, '#filters [data-chg="co"]').indexOf('sin_dato') >= 0);
  P.cambiar('#filters [data-chg="ck"][data-i="0"]', 'LastCalvingDate');
  const deFecha = opciones(P, '#filters [data-chg="co"]');
  assert.ok(deFecha.indexOf('sin_dato') >= 0 && deFecha.indexOf('no_en') < 0, deFecha.join());
});

caso('sí/no: una condición guardada de «sin dato» se sigue viendo como está', async () => {
  const P = await cargar();
  conDeFiltro(P, {campo: 'InMilk', op: 'sin_dato'});
  assert.strictEqual(P.$('#filters [data-chg="co"][data-i="0"]').value, 'sin_dato');
});

caso('vacíos y «no es ninguno de» en palabras, para el papel y el gráfico', async () => {
  const P = await cargar();
  const d = conDeFiltro(P, {campo: 'LastCalvingDate', op: 'sin_dato'});
  assert.strictEqual(P.t.textoCondicion(d, d.def.condiciones[0]), 'Fecha del último parto sin dato');
  assert.strictEqual(P.t.textoCondicion(d, {campo: 'CurrentDIM', op: 'con_dato'}), 'Días en ordeño con dato');
  assert.strictEqual(P.t.textoCondicion(d, {campo: 'AnimalGroupNumber', op: 'no_en', valor: [14, 15]}), 'Número del grupo no es ninguno de 14, 15');
  P.t.prepararImpresion();
  assert.ok(P.texto('#phead').indexOf('Fecha del último parto sin dato') >= 0);
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
/* Sin la lista de campos: todavía no llegó, o no se pudo leer (tocar «+ Condición» rompía la pantalla)                                      */
/* ---------------------------------------------------------------------------------------------------------------------------------------- */
const RUTA_CAMPOS = /^\/api\/informes\/campos$/;
/* La pantalla arranca y la lista de campos queda en camino hasta que la prueba llama a `llegan()`. */
async function sinCampos(manejadores) {
  const campos = diferido();
  const P = await cargar({manejadores: [['GET', RUTA_CAMPOS, () => campos.promesa]].concat(manejadores || [])});
  return {P, llegan: async () => { campos.resolver(P.CAMPOS_DE_EJEMPLO); await P.flush(); }};
}
const botonesDeCondicion = P => ['agregarcond', 'agregargrupo'].filter(a => P.$('#filters [data-act="' + a + '"]'));
const CON_CONDICIONES = {id: 1, nombre: 'Informe de ejemplo uno', definicion: {columnas: [{campo: 'Number'}], condiciones: [{campo: 'CurrentDIM', op: '>=', valor: 10},
  {o: [[{campo: 'InMilk', op: 'es', valor: 'Sí'}], [{campo: 'AnimalGroupNumber', op: 'en', valor: [14, 15]}]]}]}};
const GUARDADO_UNO = ['GET', /^\/api\/informes\/1$/, () => CON_CONDICIONES];

caso('sin campos todavía: un informe nuevo no ofrece condiciones y dice por qué; al llegar la lista aparecen', async () => {
  const {P, llegan} = await sinCampos();
  P.click('#btn-nuevo');
  assert.deepStrictEqual(botonesDeCondicion(P), []);
  assert.ok(P.texto('#filters').indexOf('Cargando la lista de campos') >= 0, P.texto('#filters'));
  assert.ok(P.texto('#filters').indexOf('se aplican igual') < 0, 'no tiene condiciones');
  assert.ok(P.$('#lim') && P.$('#desc') && P.$('#hoy'), 'el resto de la franja sigue');
  await llegan();
  assert.ok(P.texto('#filters').indexOf('Cargando') < 0, P.texto('#filters'));
  P.click('#filters [data-act="agregarcond"]');
  assert.ok(P.$('#filters [data-chg="ck"][data-i="0"]'));
  assert.strictEqual(P.t.docAct().def.condiciones.length, 1);
});

caso('sin campos todavía: abrir un informe con condiciones no rompe nada, se calcula con ellas y se ven al llegar la lista', async () => {
  const {P, llegan} = await sinCampos([GUARDADO_UNO]);
  await P.t.abrirInforme(1); await P.flush();
  assert.ok(P.$('#toast').hidden, P.texto('#toast'));
  assert.deepStrictEqual(P.api.de('POST', /\/ejecutar$/).map(l => l.cuerpo.condiciones), [CON_CONDICIONES.definicion.condiciones]);
  assert.ok(P.texto('#filters').indexOf('se aplican igual') >= 0, P.texto('#filters'));
  await llegan();
  assert.ok(P.$('#filters [data-chg="ck"][data-i="0"]') && P.$('#filters .grupo-o'), P.texto('#filters'));
  assert.ok(!P.t.sucio(P.t.docAct()), 'el informe quedó como estaba guardado');
});

caso('la lista de campos falló: se ve el motivo, no se ofrecen condiciones y un informe guardado se calcula igual', async () => {
  const P = await cargar({manejadores: [['GET', RUTA_CAMPOS, () => respuestaError(502, {error: 'La base no responde'})], GUARDADO_UNO]});
  P.click('#btn-nuevo');
  assert.deepStrictEqual(botonesDeCondicion(P), []);
  const texto = P.texto('#filters');
  ['No se pudo cargar la lista de campos: La base no responde.', 'recargá la página (F5)'].forEach(t => assert.ok(texto.indexOf(t) >= 0, texto));
  await P.t.abrirInforme(1); await P.flush();
  assert.ok(P.texto('#filters').indexOf('se aplican igual') >= 0, P.texto('#filters'));
  assert.deepStrictEqual(P.api.de('POST', /\/ejecutar$/).map(l => l.cuerpo.condiciones), [CON_CONDICIONES.definicion.condiciones]);
});

caso('sin la lista de campos no se pierden los resúmenes ni los grupos de un informe', async () => {
  const {P} = await sinCampos();
  P.t.abrirComoNuevo('Traído', {columnas: [{campo: 'Number', resumen: 'count'}, {campo: 'SevenDayAverage', resumen: 'avg'}], agrupar_por: ['AnimalGroupNumber'], detalle: false}, {titulo: 'Traído de DelPro'});
  const d = P.t.docAct();
  P.click('#chips [data-act="quitarcol"][data-i="0"]');
  assert.deepStrictEqual(plano(d.def.columnas), [{campo: 'SevenDayAverage', resumen: 'avg'}]);
  assert.deepStrictEqual(plano(d.def.agrupar_por), ['AnimalGroupNumber']);
  assert.strictEqual(d.def.detalle, false);
});

/* ---------------------------------------------------------------------------------------------------------------------------------------- */
(async () => {
  const resultados = [];
  for (const [nombre, fn] of casos) {
    try { await fn(); resultados.push({nombre, ok: true}); }
    catch (e) { resultados.push({nombre, ok: false, error: String((e && e.stack) || e).split('\n').slice(0, 6).join('\n')}); }
  }
  console.log('RESULTADOS ' + JSON.stringify(resultados));
  process.exitCode = resultados.every(r => r.ok) ? 0 : 1;
})();
