# Rutina de ordeño › «Análisis detallado» — diseño (28/12/2026, aprobado)

**Para qué.** Ver los 18 valores del «Gráfico de rendimiento del ordeño» de DelPro vuelta por vuelta, para encontrar en qué momento
del ordeño aparece algo raro y de dónde viene. **No califica**: sin nota, sin semáforo, sin «bien/mal».

**Se ve.** Un ordeño (día y número, con flechas). Tres gráficos alineados por vuelta —tiempos, flujo, eventos y alarmas—, cada curva
se prende y se apaga. Una línea gris con el promedio del mismo ordeño en los 7 días anteriores, que se puede apagar. Al tocar una
vuelta: hora, rodeo, vacas y qué vaca y puesto tuvo cada evento. Abajo, la tabla completa.

**Reglas.**
- Rotativa: por vuelta (la que graba la máquina). Convencional: por mangada (cada vez que se llena un lado).
- Lo que la sala no registra es «sin dato», nunca 0.
- El ordeño comparado de cada día es el que empezó a la hora más parecida (hasta 3 h de diferencia), no el del mismo número: así un
  día con un ordeño de menos no se compara con otro turno. Un punto habitual necesita 3 días.
- Solo administradores. Se calcula con un botón. El ordeño elegido se muestra primero; la comparación llega después.
- La línea gris es de UNA curva por gráfico (se elige); lo habitual de las demás está en la tabla y al pasar el mouse.

**Approaches.** (1) Solo el ordeño, igual a DelPro: simple, sin referencia. (2) **Con comparación: elegido por el tambo.**

**Sin comprobar contra DelPro** (no hay base en el entorno donde se hizo): las cuentas de «Carga de lote» y «Tiempo total de
inactividad», que «Anular» sea el bloqueo anulado, y si los eventos son la suma o los ordeños que lo tuvieron. Se cotejan con la
solapa «Detalle». La pantalla lo dice.

**Fuera.** Notas, umbrales, avisos, exportar.
