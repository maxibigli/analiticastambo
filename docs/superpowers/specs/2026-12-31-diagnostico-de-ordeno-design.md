# Diagnóstico de ordeño: el VPR cruzado con DelPro, e informe para el tambo

Aprobado por el usuario el 31/12/2026 (enfoque A, informe para el tambo; además, causas posibles investigadas en fuentes de DeLaval y técnicas).

## Para qué
Que el chequeo termine en trabajos concretos y que en el próximo se vea si sirvieron. El VPR explica el mecanismo en pocas vacas; DelPro dice si se repite, dónde y desde cuándo.

## Enfoques mirados
- **A. Reglas con evidencia (elegido).** Cada conclusión sale de una cuenta fija y se abre hasta sus números.
- B. Análisis por IA: redacta mejor, puede concluir de más, se paga en cada uso.
- C. Un puntaje único: fácil de leer, esconde la causa y exige inventar pesos.

## Qué hace (`chequeo_diagnostico.py`, puro)
1. **Dónde está cada problema.** Separa cuánto aporta la unidad, el turno y la vaca, descontando a los otros dos, y después mira si las unidades malas se juntan en un sector. Si nada se aparta, es general.
2. **Si DelPro lo ve.** En los mismos ordeños que midió el VPR: se confirma, en parte, no se ve, o no alcanza. Del vacío DelPro no dice nada, y se aclara.
3. **Si las vacas medidas representan al rodeo**: leche, flujo pico y duración contra las demás.
4. **Desde cuándo falla cada unidad**: el día en que cambió la medida que más puntos le resta.
5. **Unidad o medidor**: por la combinación de leche, flujo, duración e incidentes.
6. **Qué hacer primero**: por seguridad de la evidencia y después por ordeños afectados.
7. **Si sirvió**: fecha del trabajo y unidades tocadas; se compara el cambio contra las que no se tocaron.

Las causas (`chequeo_causas.py`) son una lista fija con su fuente. Se ordenan por lo que indica el punto 1: si es un turno, primero la rutina; si es una unidad, primero sus piezas; si es general, primero la regulación.

## Reglas
- «Conviene revisar», nunca «la causa es». Los cortes son propios de esta pantalla y se explican; no son límites técnicos salvo que lleven fuente.
- Sin nombres de operarios. Fechas con día de la semana. Solo lectura en DelPro.
- Un límite de otra organización se cita, no reemplaza a los del chequeo del CRM.

## Informe
A4 vertical, siempre en tema claro: 1) resumen y trabajos; 2) diagnóstico; 3) unidades; 4) vacas con sus curvas; 5) comparación con el chequeo anterior y fuentes.

## Plan
1. Motor y pruebas con fallas plantadas: una unidad, un turno, un sector, vacas, general, medidor, cambio en un día, y una sala sana que no tiene que dar nada.
2. Causas con fuente; prueba de que toda causa tiene fuente y qué revisar.
3. Guardado del trabajo hecho y comparación.
4. Pantalla e impresión; verlo en el navegador, en celular y en PDF.
5. Suite completa, notas y versión.
