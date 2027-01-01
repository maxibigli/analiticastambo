# Chequeo de máquina: cruzar el CRM (VPR) con LactIA

Estado: **hecha la carga, el guardado, el histórico y la búsqueda del ordeño en DelPro** (versión 2.27), y **el cruce con Unidades, con la rutina y con cada vaca** (2.28). Este repositorio es público: acá
no van RP, resultados ni nombres de un tambo.

**Cambio del 31/12/2026, pedido por el usuario:** el archivo del VPR se carga en LactIA, que lo procesa y lo guarda. No depende del CRM: las
secciones 3 (conexión) y 7 (orden de las etapas) quedan como historia. Las cuentas se pasaron a Python (`vpr.py`) y dan lo mismo que
las del CRM con un archivo real. Falta: «¿Sirvió?» con la fecha del trabajo y las unidades tocadas, el informe para imprimir y lo que
no trae el archivo del VPR (estático, pulsadores, medidores, lavado, preguntas de rutina).

## 1. Qué se busca

Una sección nueva de LactIA, «Chequeo de máquina», que junte los chequeos que el técnico hace con el VPR y carga en el CRM con lo que
DelPro registra en cada ordeño. Tiene que guardar el histórico, cruzarlo con Unidades y con Rutina, traer la ficha de cada vaca medida y
armar un informe. La usan el técnico y el administrador del tambo.

La idea de fondo: el VPR mide muy bien pocas vacas un día; DelPro mide con menos detalle todos los ordeños. El chequeo dice qué buscar
y DelPro dice si pasa siempre, dónde y a quién.

## 2. Qué hay hoy

**CRM** (rama `chequeo-ordeno`, tabla `milk_checks`). El navegador lee el `.xml` del VPR y el servidor guarda un documento comprimido:
  * por vaca: RP, hora, curva del colector y de la línea (2 lecturas por segundo), marcas, y calculados `vac`, `end`, `lat`, `wait`
    (curva bimodal), `over` (sobreordeño), `drops`, `dur`;
  * las 23 preguntas de rutina y mantenimiento, el chequeo estático, los pulsadores, la prueba con agua, los medidores y el lavado;
  * opinión y trabajos recomendados con prioridad. `rev` sube en cada cambio.

**LactIA**: puntaje por unidad y día (`unidades.py`), rutina por ordeño, devolución semanal y ficha del animal.

**Lo que falta para unirlos:**
  * El documento no dice **en qué unidad** se midió cada vaca, y el lector del VPR tampoco la encuentra en el archivo. Sale de DelPro, buscando el ordeño de ese RP a esa hora.
  * El CRM solo autoriza con la sesión de una persona. Hace falta una clave de máquina.
  * El VPR marca la hora con «Z» y no se sabe si es UTC o la hora local mal rotulada. Se resuelve con el propio cruce (sección 4).
  * La cantidad de vacas y de ordeños por día del archivo del VPR es lo que se cargó en el equipo: no se usa. Manda DelPro.

## 3. Cómo se conectan

1. **LactIA le pide al CRM**, nunca al revés: `GET /api/lactia/chequeos?desde=…` (lista con `id`, `rev`, fecha) y `GET /api/lactia/chequeos/<id>`.
   Solo lectura, con una clave por tambo atada a un cliente del CRM; en el CRM queda solo su hash. Un chequeo sin cliente asignado no sale.
2. **Copia propia** en `chequeos.db` (fuera de git): una fila por chequeo y `rev`, sin pisar las anteriores. Si el CRM no contesta, se ve lo guardado.
3. **Las cuentas de la curva se hacen en un solo lugar**, `calc.js` del CRM. LactIA muestra esos números y no los recalcula: si no, los dos sistemas darían distinto.
4. **VPR directo en LactIA** (última etapa): el mismo `read.js` y `calc.js` copiados sin tocar, con una prueba que falle si difieren de la versión del CRM.
5. **Vuelta al CRM** (etapa 4): rodeo, lactancia, DEL, kilos, flujo, RCS, conductividad y mastitis de cada vaca medida. Esos campos ya existen en el CRM y hoy se completan a mano o con Excel.

## 4. La llave del cruce: RP + hora

  * Por cada medición con RP se buscan los ordeños de esa vaca en DelPro ese día. Se prueba la diferencia de hora que mejor explica **todas** las mediciones juntas
    (0 o 3 horas, más el corrimiento del reloj). Con menos de 4 coincidencias no se cruza nada.
  * Se confirma además con la duración, que está en los dos lados.
  * Una medición sin RP se **propone** por hora y duración, y la confirma una persona. Nunca se asigna sola.
  * Si la base del tambo es un backup que no llega a ese día, queda «esperando la base» y se cruza sola cuando se actualiza.
  * Un ordeño encontrado da unidad, puesto, lado, flujo por tramo, flujo al retirar, kilos, incidentes y operario de fosa si está cargado.

## 5. Los cruces

| El chequeo dice | LactIA mira | Para decidir |
|---|---|---|
| Curva bimodal | flujo 0-15, 15-30, 30-60 y 60-120 s de todos los ordeños | rutina (un turno o un sector) o general |
| Sobreordeño | flujo al retirar y % con flujo bajo | regulación del retirador |
| Caídas, patadas, recolocaciones | los mismos sucesos por unidad y por vaca | pezonera o manguera, o la vaca |
| Vacío a flujo máximo bajo | flujo pico y kilos de ese ordeño | manguera chica o algo que frena |
| Estímulo | la sala convencional no lo registra | completa lo que falta en Rutina |
| Error del medidor por unidad | kilos contra lo previsto de esa unidad | ordeña mal o lee mal |
| Pulsador fuera de norma | puntaje de esa unidad, antes y después | a cuál hacerle el service primero |
| Reserva, fugas, regulador | tendencia entre chequeos | desgaste del equipo |

**Por vaca medida**: DEL, lactancia, rodeo, kilos, RCS, conductividad, mastitis y tratamientos; si su problema se repite en sus otros ordeños y si
también le pasa en otras unidades.

**¿Sirvió?**: 14 días antes contra 14 después de la fecha del trabajo, comparado con las unidades que no se tocaron. El día del trabajo no cuenta.

## 6. La pantalla

Página propia en el grupo Ordeño, solo administradores, con pestañas: Resumen, Histórico, Unidades, Rutina, Vacas medidas, Equipo y lavado, Informe.
En «Unidades» y «Rutina» aparece una marca en la fecha de cada chequeo, con enlace. El informe se imprime con el formato de la devolución semanal.

## 7. Etapas

| | Qué queda andando | Cómo se sabe que está bien |
|---|---|---|
| 0 | Prueba de cruce, solo lectura, con un chequeo real | al menos 8 de cada 10 mediciones con RP encontradas, y una sola diferencia de hora las explica |
| 1 | Conexión e histórico | los números coinciden con el informe del CRM |
| 2 | Cruces, vacas medidas e informe | cada número se puede abrir hasta sus ordeños |
| 3 | «¿Sirvió?» y marcas en Unidades y Rutina | con dos o más chequeos del mismo tambo |
| 4 | Ida y vuelta: lista de qué medir, datos de las vacas y trabajos en el CRM | el técnico deja de cargar esos datos a mano |
| 5 | VPR directo en LactIA | mismo resultado que el CRM con el mismo archivo |

Si la etapa 0 no da, se agrega el campo «unidad» en el CRM para que la anote el técnico, y recién ahí se sigue.

## 8. Riesgos

  * **Once vacas no califican 30 unidades.** Una medición por unidad muestra un caso. El puntaje de la unidad sigue saliendo de todos sus ordeños y el chequeo no lo cambia.
  * Un cruce muestra que dos cosas pasan juntas, no cuál causa cuál. Los textos dicen «conviene revisar».
  * Los límites del CRM (30 s, 60 a 120 s, 42 kPa) son referencias de trabajo; LactIA los muestra con ese rótulo.
  * Datos de prueba cargados en un chequeo real ensucian el histórico: hace falta poder marcar un chequeo, o una parte, como prueba.
  * La etapa 4 escribe en el CRM: lleva una clave aparte de la de lectura.

## 9. Por decidir

  * Si el tambo ve la sección o solo el equipo técnico.
  * Nombre: «Chequeo de máquina» (propuesto) o el mismo del CRM.
