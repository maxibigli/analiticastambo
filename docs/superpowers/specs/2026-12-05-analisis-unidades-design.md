# Análisis por unidad de ordeño — diseño (05/12/2026)

**Estado: aprobado el sábado 05/12/2026 («si dale»), construido, revisado y verificado con las copias locales ese día; subido a git el domingo 06/12/2026. Sin probar en SERVER-DELPRO.**
Este documento ya describe lo construido: el cálculo de lo esperado cambió durante la construcción (ver «Lo esperado») y la
revisión sumó los ordeños casi sin leche, el control de los lados, el mínimo de sucesos y los avisos (ver «Lo que cambió con la
revisión»).

## Para qué

Saber qué unidades revisar y por qué: cada unidad con sus incidentes registrados, sus flujos y un puntaje que junta todo.
En la rotativa cada puesto es una unidad. En la espina de pescado una unidad atiende dos puestos (el 1 y el 31 comparten
unidad; el 2 y el 32, y así).

## Qué se quiere

1. Ranking de unidades con puntaje 0 a 100 y en qué perdió puntos cada una.
2. Un mapa unidades × días, para ver desde cuándo falla.
3. El detalle de una unidad contra la sala: incidentes, flujos, leche, conductividad, alarmas.
4. En espina, el lado 1 contra el lado 2 de cada unidad: si falla en los dos, es la unidad; si falla en uno, es ese puesto.
5. Pesos y tolerancias que el tambo pueda cambiar.

## Qué no entra

- Diagnóstico de la causa (pezonera, pulsador, medidor…): indica qué revisar, nada más.
- Avisos por WhatsApp o correo, impresión, consultas del agente.
- Cambiar las «Alarmas críticas de unidades» del Ordeño en vivo ni las «fallas en las unidades» de Vigilat.

## Qué lo haría fracasar aunque funcione

- Culpar a una unidad por las vacas que le tocaron (una vaca que patea).
- Un número de incidentes que no coincida con el de DelPro.
- Inventar umbrales «de fábrica» sobre lo que es normal.
- Que una unidad con pocos ordeños aparezca como la peor por azar.

## Restricciones

- Solo lectura sobre DDM, con las precauciones de memoria de SQL Express: caché y «calculando…».
- Solo administrador.
- Fechas siempre con día de la semana. Sin colores de semáforo: no hay umbrales confirmados.
- Se lee en el celular.

## Enfoques considerados

| | Cómo | A favor | En contra |
|---|---|---|---|
| A | Umbrales fijos por incidente (por ejemplo, bloqueos > 6 %) | Se entiende sin explicación | Hay que inventar los umbrales; en La Martina el deslizamiento típico ya es 23 % y todo quedaría en rojo |
| **B (elegido)** | Cada unidad contra la unidad típica de la sala, comparando a cada vaca consigo misma, con tolerancia | No inventa umbrales; una vaca difícil no hunde a una unidad | Si falla toda la sala, ninguna sobresale (por eso se muestran los valores de la sala) |
| C | Puntaje estadístico (desvíos z) | Riguroso | Nadie puede explicarle a un técnico por qué una unidad sacó 62 |

## Cómo se mide

### Unidad

- Rotativa: unidad = puesto (`MilkingDeviceVisit.Place`).
- Espina compartida: unidad = ((puesto − 1) módulo puestos por lado) + 1, con los puestos por lado cargados en ⚙ Configuración.
  Si los puestos que aparecen en los ordeños no entran en esa sala (hay más, o no hay nadie en el segundo lado), o si el lado
  que DelPro anota en cada ordeño (`SideNo`) no cae entero en una tanda de esa cantidad de puestos, no se calcula nada y se
  dice qué corregir («DelPro registra el lado 1 en los puestos 1 a 30 y el lado 2 en los puestos 31 a 60»). La compartición se
  puede apagar en los ajustes del puntaje.
- Se listan todas las unidades de la sala (rotativa: las 80), también las que no tuvieron ningún ordeño en esos días, sin
  puntaje y con un aviso.

Medido en La Martina antes de construir: para los 30 puestos k, el puesto del lado 2 que menos se superpone en el tiempo
es exactamente k + 30.

### Datos que se descartan

- Duración fuera de 30 a 1800 s (la convencional registra fines de relleno).
- Leche contra lo previsto: solo si la previsión está entre 3 y 60 kg y la proporción entre 0,2 y 2,5; nunca para el comodín.
  Lo que casi no sacó (nada anotado o 0 kg, o menos del 20 % de lo previsto) no entra en esa cuenta: se cuenta aparte como
  **«ordeños casi sin leche»**, así una unidad que no saca leche no queda como si no tuviera nada raro.
- Flujos fuera de (0, 15] kg/min; conductividad 0 (en la rotativa, además, la marcada como no válida).

### Lo esperado: cada vaca en una unidad típica

Se aprobó «el promedio de esa vaca en las otras unidades», pero no alcanza: una unidad muy rota le ensucia ese promedio y
hace quedar mal a las sanas. Para cada medida se alterna cuánto hace cada vaca (descontando lo que sus unidades tienen de
distinto) y cuánto tiene de distinto cada unidad (descontando lo que hacen sus vacas), midiendo contra la del medio, hasta
que se estabiliza (en los datos reales 3 o 4 vueltas, tope 8). Una vaca con menos de 5 ordeños en la ventana, y el comodín,
usan lo típico de la sala. La diferencia de una unidad es el promedio de (lo que pasó − lo esperado).

La ventana de comparación es de 14 días como mínimo hasta el último día del período (o el período entero si es más largo);
lo observado es solo el período elegido.

**«Se esperaba» se muestra al nivel que tuvo la sala en el período**: lo esperado de cada vaca sale de toda la ventana, y si
la sala entera subió o bajó (en La Martina, de noviembre a diciembre de 2026, los bloqueos de la unidad del medio pasaron de
7 % a menos de 2 %) se le suma lo que se apartó la unidad del medio en esos días. Es el número contra el que compara el
puntaje; sin eso, la pantalla decía «se esperaba 3 %» donde se comparaba contra 2 %.

### Factores y puntos máximos

| Factor | Máximo | Va mal si | Piso de tolerancia |
|---|---|---|---|
| Bloqueos (% de ordeños con al menos uno) | 20 | sube | 3 puntos |
| Deslizamientos (ídem) | 20 | sube | 3 puntos |
| Leche distinta de la prevista (% de lo previsto) y ordeños casi sin leche (% de ordeños); cuenta el peor de los dos | 20 | sube o baja; casi sin leche, si sube | 3 puntos / 2 puntos |
| Flujo medio y pico (kg/min; cuenta el peor de los dos) | 20 | baja | 0,15 y 0,3 kg/min |
| Error de medidor (solo rotativa) | 15 | sube | 1 punto |
| Patadas | 10 | sube | 1 punto |
| Recolocaciones | 10 | sube | 1 punto |
| Retiro o modo manual | 10 | sube | 1 punto |
| Flujo bajo al arrancar (rotativa: segundos; espina: % del ordeño con flujo bajo) | 10 | sube | 1 s / 2 puntos |
| Conductividad corrida | 10 | sube o baja | 2 |
| Retirada forzada | 5 | sube | 1 punto |

En la espina DelPro no registra «segundos de flujo bajo al arrancar» sino el porcentaje del ordeño con flujo bajo
(`LowMilkFlowPercentage`): no es la misma medida, y la pantalla la rotula con lo que es.

Se muestran sin puntuar: alarmas de sangre, conductividad y baja producción, bloqueo anulado (`BlockOverride`), duración,
flujo al retirar, los cuatro tramos de flujo y kg por ordeño.

### Puntaje

- Centro = mediana de las diferencias de las unidades con puntaje. Tolerancia = el mayor entre el piso y
  2 × 1,4826 × la desviación mediana absoluta: lo que varían normalmente las unidades entre sí no resta.
- Exceso = cuánto se pasa del centro en el sentido en que va mal. La penalidad es 0 hasta la tolerancia y completa a las
  3 tolerancias, en línea recta entre las dos.
- Puntos que pierde un factor = peso × penalidad, en número entero (al menos 1 si pasó la tolerancia).
- **Puntaje = 100 − puntos perdidos, nunca menos de 0.** Así la resta se puede hacer a mano con lo que se ve.
- Menos de 50 ordeños en el período: sin puntaje. Una medida con menos de 20 datos en una unidad no la puntúa.
- Un suceso (bloqueo, deslizamiento, patada, recolocación, retirada forzada, manual, error de medidor, casi sin leche) resta
  recién si pasó en **3 ordeños o más** del período (en el mapa, del día; en la espina, por puesto): con menos, dos de
  casualidad ya se pasan (antes, 2 sucesos en 50 ordeños restaban 55 puntos).

### Mapa por día

Cada día es un período de un día: su propio centro y tolerancia, y las unidades con menos de 15 ordeños ese día quedan en
blanco.

### Lado 1 y lado 2 (espina)

Para cada factor que le restó puntos a la unidad, se repite la cuenta con cada puesto contra la misma tolerancia: si se pasan
los dos para el mismo lado, es la unidad; si se pasa uno solo, es ese puesto; si se apartan los dos, uno para arriba y el otro
para abajo, se dice así y hay que mirar cada puesto por separado.

## Pantalla

Pestaña **«🔧 Unidades»** en «Rutina de ordeño». Por defecto los últimos 7 días completos; se pueden elegir fechas, hasta 28 días.

1. Ranking: unidad (y sus puestos), puntaje, ordeños, y en qué perdió puntos («90 % (se esperaba 2 %)»).
2. Al tocar una unidad, su detalle: cada medida con lo que pasó, lo que se esperaba, la unidad del medio de la sala y los
   puntos; en espina, además, por puesto (las dos columnas van al final: en el celular se desliza de costado). Si de una
   medida la unidad tiene muchos menos ordeños con dato que las demás, lo dice.
3. Mapa unidades × días, del puntaje o de un factor; un solo color, más intenso cuanto peor.
4. Valores de la sala (para ver si el problema es de toda la sala) y «Cómo se calcula».
5. «⚙ Ajustar puntaje», plegado: pesos, tolerancias, mínimo de ordeños y (espina) si las unidades son compartidas.
   Vacío = valor de fábrica. En los que van sin decimales, «10.000» es diez mil.
6. Si no se pudo actualizar desde la base, se sigue mostrando lo anterior con la fecha, el día de la semana y la hora en que
   se leyó. Sin nada leído, el motivo y «Reintentar». Después de dos fallas seguidas espera 10 minutos; mientras el servidor
   calcula, la pantalla pregunta hasta 24 veces y después dice que sigue en segundo plano.

### Tiempos de ordeño (agregado el miércoles 09/12/2026, a pedido del tambo)

«Qué mostrar» (el gráfico de las unidades que se siguen y el mapa) suma un grupo **«Tiempos (no restan puntos)»**:

- **Duración promedio del ordeño** (min:s), por unidad y día. Mismo mínimo que el resto del mapa: 15 ordeños, 10 con dato.
- **Tiempo total de ordeño** (h:min), por unidad y día: la suma de las duraciones (en espina, los dos puestos). A los
  ordeños sin duración se les cuenta el promedio de los demás de la unidad en el día, y queda en blanco si son más de 1 de
  cada 10: sumando solo lo que hay, una unidad con fines sin registrar parecería usarse menos. Sin mínimo de ordeños.
  Un día de la sala con menos del 80 % de los ordeños de un día normal (la mediana de los días leídos a no más de 7) no
  tiene total para ninguna unidad y se avisa con la fecha: un backup sacado durante el día se vería como poco uso. En un
  día entero, la unidad que no ordeñó (pero sí otro día del período) vale 0:00, si la mayoría de las otras tiene total.

No restan puntos porque no hay un valor confirmado de cuánto es mucho o poco. En el mapa, un color distinto al de los puntos
marca cuánto se aparta cada unidad de la del medio de ese día: nada hasta 5 %, entero desde 15 %.

## Configuración

`unidades_config.json`, por tambo, fuera de git (es de cada instalación), con copia `.anterior`; un archivo dañado no se pisa.

## Piezas

`unidades.py` (cálculo puro), `unidades_config.py`, `sql_unidades` en `salas/rotativa.py` y `salas/convencional.py`,
`GET /api/rutina/unidades` y `GET`/`POST /api/rutina/unidades/config` (admin), `templates/_unidades.html`.

## Cómo se sabe que está bien

- Los conteos de incidentes coinciden con los de la base.
- Con las copias locales tiene que marcar lo que ya se vio:
  - La Martina (06/11 a 03/12/2026): las unidades 18 y 21 a 30 con muchos bloqueos; la 2 con deslizamientos y flujo pico
    bajo; la 22 y la 23 con menos leche que la prevista.
  - La Ponderosa (23/10 a 19/11/2026): del domingo 01/11 al miércoles 04/11, los puestos 14, 24 y 58 con bloqueos y
    errores de medidor; el 22 con la conductividad corrida.
- En el celular se lee.

### Resultado (sábado 05/12/2026, código final, después de la revisión)

- La Martina, 28 días (06/11 a 03/12/2026, 80.642 ordeños): 17 de las 30 unidades pierden puntos.
  - Bloqueos: la 18 y de la 21 a la 30 (la 28 muestra 21 % contra 5 % y pierde 3).
  - Ordeños casi sin leche: la 21 (7,9 % contra 1,8 %, −20) y la 25 (5,0 % contra 1,9 %, −5). La 21 queda última con 60.
  - La 2: deslizamientos (42 % contra 23 %) y, apenas, flujo medio.
  - La 11: conductividad −7, **pero con dato en solo 34 de sus 2.721 ordeños** (la pantalla lo dice).
- **La leche de menos de la 22 y la 23 se ve en el detalle pero en 28 días no resta** (93-94 % de lo previsto contra 100 %):
  en esa sala las unidades difieren entre sí hasta ±7 puntos y la tolerancia queda en 7,8. No se ajustó el margen para
  forzarlo.
- San José (7 días al 04/10/2026): pierden puntos 5 de 16 unidades (la 6 y la 16 quedan en 78).
- La Ponderosa, 28 días (23/10 a 19/11/2026, 143.307 ordeños): 23 de las 80 pierden puntos; las peores son la 24 (71), la
  78 (78), la 14 y la 39 (80). La conductividad resta en una sola, la 22 (1 punto). Casi sin leche no resta en ninguna (la
  más alta, 1,0 % contra 0,3 % de la sala).
  - Del domingo 01/11 al miércoles 04/11: las tres peores son la 24 (43), la 14 (44) y la 58 (45), con bloqueos en 46 a
    62 % de los ordeños contra 1 % esperado, error de medidor en 16 a 24 % y la leche 9 a 14 puntos por encima de lo
    esperado; después la 39 (56), la 51 (65) y la 29 (69). La conductividad de la 22 se ve (103,3 contra 99,5) pero queda
    dentro de la tolerancia y en esos 4 días no resta.
  - Del viernes 13/11 al jueves 19/11: 29 de las 80 pierden puntos; las peores, la 34 (61), la 78 (62), la 21 (65) y la 50
    (66).
- Control de los lados: cargando 2×29, 2×31 o más en La Martina (o 2×18 en San José) no calcula y dice qué corregir.
- Tiempos con las copias locales, 28 días: consulta 2 a 4 s y armado 2 a 6 s según lo ocupada que esté la PC; el puntaje,
  menos de 0,2 s.
- En el navegador: espina y rotativa, ajustes (guardar y volver a fábrica), fechas (límite de 28 días), aviso cuando la
  base no contesta y vuelta a la normalidad, tema claro y celular. Sin probar en SERVER-DELPRO.

## Lo que cambió con la revisión (05/12/2026)

Un revisor independiente encontró siete casos y se sumó uno; los ocho están corregidos, cada uno con su prueba vista fallar:

1. Con los puestos por lado mal cargados (2×29 en vez de 2×30) juntaba puestos que no comparten unidad sin avisar: ahora se
   controla contra el lado que anota DelPro.
2. Una unidad que no sacaba leche quedaba con 100 y las unidades sin ordeños no aparecían: se agregó «casi sin leche» y se
   listan todas. Con el peso de fábrica (20), una unidad que no saca nada queda en 80: se puede subir en los ajustes.
3. Decía «mirar la unidad» cuando los dos puestos se apartaban en sentidos contrarios: ahora lo dice.
4. Si la actualización fallaba, lo viejo quedaba sin aviso y «actualizando…» para siempre: aviso con fecha, espera y reintento.
5. El mapa daba error si ninguna unidad con puntaje tenía conductividad.
6. «10.000» se guardaba como 10.
7. Una fecha del año 1 daba un error del servidor.
8. Dos sucesos de casualidad con 50 ordeños restaban 55 puntos: ahora restan desde 3.

## Decisiones tomadas al diseñar (a confirmar si no convencen)

- Los pisos de tolerancia, el factor 2 y la penalidad completa a 3 tolerancias son elección propia; los pesos son los
  propuestos y aprobados.
- Los ajustes van plegados en la misma pestaña, no en ⚙ Configuración.
- En los carteles de cada pérdida se muestra «se esperaba», que es contra lo que se compara; la unidad del medio de la sala
  se ve en el detalle.
- Si muchas unidades fallan a la vez, la tolerancia se agranda (en La Martina, bloqueos de 28 días: 12 puntos) y las que
  fallan menos restan poco. Los ajustes cambian el piso de la tolerancia, no el factor 2.
