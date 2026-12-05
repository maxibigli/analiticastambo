# Devolución semanal de la rutina de ordeño — diseño (05/12/2026)

**Estado: aprobado el sábado 05/12/2026 («sí, dale, construilo así») y construido ese día. Falta probarlo en SERVER-DELPRO.**

Al construirlo se decidió, además de lo que dice abajo: los colores, las flechas y los conteos salen del número redondeado que se ve; los
tiempos de la configuración se escriben solo como m:ss; en «Bretes del turno» se agregó la comparación fase por fase de los dos turnos
elegidos («¿Dónde se va el tiempo?»); en la rotativa, «identificación → pezonera» mejora cuando se acerca al objetivo y la duración del
ordeño es solo informativa.

Después, al revisar el código y probarlo con varios meses de las dos copias locales (julio a diciembre de 2026), se ajustaron las reglas de «Cómo se mide»:
cómo se arman y numeran los turnos, la identificación vieja y las pausas dentro de un turno. La pantalla además se vuelve a pedir sola
mientras lo que muestra está vencido, y no pisa el editor de un turno que se esté escribiendo.

## Para qué

Que el tambo arme solo, cada semana, la devolución al equipo de ordeño que hoy hace una consultora a mano: cuánto rindió cada turno,
dónde se fue el tiempo en cada brete y, en espina de pescado, cómo le fue a cada operario de fosa. Contra objetivos propios, en
pantalla y en papel. Modelo: el informe semanal de La Martina del 23 al 29/11/2026.

## Qué se quiere

1. Vacas/h por turno y día, con semáforo, total de la semana y de la anterior, sin contar los turnos con un imprevisto.
2. La duración de cada brete de un turno, los lentos marcados, y comparar dos turnos.
3. Las fases contra la rutina: ingreso, hasta la 1ª pezonera, colocación, ordeñe, salida y brete completo.
4. En espina, por sector de fosa (con el nombre del operario, o «Sector 2 (puestos 11–20)» si no se cargó).
5. Ver un brete vaca por vaca: entra, pezonera, retiro.
6. Puntaje por turno contra la semana anterior (▲ = ▼) y mejor día.
7. En rotativa, lo mismo con vueltas en vez de bretes, por turno.

## Qué no entra en esta primera versión

- Consejos redactados por IA: las frases de conclusión son fijas, salidas de los números.
- Envío por WhatsApp o correo, y consultas del agente sobre operarios.
- Medir personas en rotativa (los datos no dicen quién coloca) o deducir cuántos operarios hay.
- Copiar al segundo los números de la consultora: no se conocen todas sus reglas (ver «Cotejo»).

## Qué lo haría fracasar aunque funcione

- Cargarle a un operario algo que es del orden de entrada de las vacas o del equipo de sus puestos.
- Pintar verde o rojo contra un objetivo que nadie fijó.
- Que un turno con datos incompletos mueva el promedio sin avisar.
- Un número que no coincide con el informe que el tambo ya usa, sin que la pantalla diga cómo se mide.

## Restricciones

- Solo lectura sobre DDM, con las mismas precauciones de memoria que el resto (SQL Express): caché y «calculando…».
- DelPro no guarda quién ordeñó: se carga en LactIA.
- **Los nombres de personas quedan solo en un archivo de la instalación, fuera de git**; nunca en pruebas, documentos ni en lo que ve
  la IA.
- Fechas siempre con día de la semana. Tema único del ecosistema; la impresión, en claro.
- Dos salas: espina (2 lados × 30) y rotativa (80 puestos).

## Enfoques considerados

| | Cómo | A favor | En contra |
|---|---|---|---|
| **A (mi elección)** | Módulo de cálculo propio y puro, una consulta por tipo de sala, un endpoint y una pestaña en su propio template | Aislado, se prueba con datos inventados, no toca el score diario | Hay una segunda forma de partir turnos, al lado de la de `rutina.py` |
| B | Extender `rutina.analizar_dia` y sumar por semana | Una sola lógica de sesiones | `rutina.py` es grande y delicado (La Ponderosa no se puede mover un punto) y mezcla dos propósitos |
| C | Precalcular resúmenes en SQLite con una tarea de fondo | Pantalla instantánea | Otra base que mantener y recalcular; dos semanas son ~40.000 filas, que la caché normal aguanta |

## La pantalla

Pestaña nueva **«Devolución semanal»** en «Rutina de ordeño», con selector de semana (lunes a domingo; por defecto la última completa)
y botón «Imprimir».

```
VACAS POR HORA          lun23 mar24 mié25 jue26 vie27 sáb28 dom29 │ Semana  Anterior
  10 hs · <nombre>       195   201   204   197   193   210  (165) │  200      201
  18 hs · <nombre>       199   193   200   182  (139)  202   200  │  196      195
  Madrugada · <nombre>   190   192   199   193   201   210  (141) │  198      194
  ( ) turno con imprevisto: no entra en el promedio

PUNTAJE POR TURNO        objetivo    10 hs      18 hs     Madrugada     mejor día de cada turno
BRETES DEL TURNO         [jue 26/11 18 hs ▾]  comparar con [sáb 28/11 18 hs ▾]   (una barra por brete)
FASES CONTRA LA RUTINA   ingreso · 1ª pezonera · colocación · ordeñe · salida · brete completo
OPERARIOS DE FOSA        arranca · coloca sus puestos · termina · % último · recolocó · deslizó · patadas
VER UN BRETE             [brete 7 ▾]   una línea por vaca:  ◆ entra  ■ pezonera  ▲ retiro, color por sector
```

## Cómo se mide

**Turno.** Ordeños separados por más de 90 minutos. En espina, un tramo de más de 9 horas son dos ordeños y se parte por su pausa más
larga (de 45 minutos o más), y dos turnos que quedan pegados (pasó en la madrugada del lunes 30/11, con un corte de luz) se separan por
el número de ordeño de DelPro. En rotativa, la sesión de la máquina (`ParlorSession`). Un ordeño cortado en dos pedazos (a menos de 3
horas y que juntos no pasan de 1,3 turnos normales ni de 9 horas) se vuelve a juntar, salvo que el segundo esté empezando a menos de 1
hora de la hora habitual de otro turno. Un tramo sin nada de leche no cuenta.

**El número del turno no es el de DelPro** (es un contador que con el tiempo se corre): sale de la hora a la que arrancó contra las
horas habituales de las dos semanas juntas, y el nombre es esa hora («10 hs») más el que se le cargue.

**Día de tambo.** Los turnos que arrancan antes de la hora configurada cuentan para el día anterior. La Martina: 06:00 (así la
madrugada del martes es del lunes, como en el informe).

**Vacas/h** = ordeños del turno ÷ tiempo desde la 1ª pezonera hasta el último retiro. Si el turno quedó en dos pedazos, la pausa del
medio no se cuenta (y la pantalla la muestra). El de la semana es el **promedio simple** de los turnos sin imprevisto (así coincide con
el informe; ponderado por ordeños, la semana anterior da distinto).

**Turno con imprevisto.** Se marca solo si tiene menos del 90 % de los ordeños habituales de ese turno (mediana de las dos semanas),
y se puede marcar o desmarcar a mano con una nota («corte de luz»). No entra en promedios.

**Brete (espina).** Vacas del mismo lado y número de tanda; si entre dos entradas pasan más de 10 minutos son dos bretes. Se agrupa
por esa clave dentro del turno, no por registros seguidos: en el tiempo los dos lados se intercalan. La entrada de cada vaca es su
hora de identificación; las no identificadas no cuentan para los tiempos de entrada. Una identificación anotada más de 1 hora antes de
ordeñarse no es la de ese ordeño: esa hora no se toma y la vaca entra cuando le ponen la pezonera.

| Fase | Desde → hasta |
|---|---|
| Ingreso | 1ª entrada → última entrada |
| Hasta la 1ª pezonera | 1ª entrada → 1ª pezonera |
| Colocación | 1ª pezonera → última pezonera |
| Ordeñe | 1ª pezonera → último retiro |
| Salida | último retiro → 1ª entrada del brete siguiente del mismo lado |
| Brete completo | 1ª entrada → 1ª entrada del siguiente del mismo lado |

Un retiro registrado **después** de que ya entró el brete siguiente del mismo lado no cuenta como «último retiro» (medido en las dos
semanas: 10 a 12 % de los bretes completos tienen alguno, mediana ~2 minutos después; esos bretes siguen en los promedios, y sacarlos
movería la salida unos 6 segundos y «hasta el último retiro» de 1 a 11).
El último brete de cada lado no tiene salida ni duración completa (va en gris). Los promedios de fases usan los bretes con registro
completo: al menos 8 de cada 10 puestos del lado ocupados, todas las vacas identificadas, con retiro y sin pezoneras registradas antes
de la entrada, y con salida medible; la pantalla dice cuántos fueron. Los porcentajes de bretes rápidos y lentos (hasta 18 min, más
de 22) se cuentan sobre todos los que tienen duración medible y al menos 2 de cada 3 puestos ocupados.

**Rotativa.** Por turno: vacas/h, cantidad de vueltas, duración de cada vuelta (arranque a arranque de la siguiente), identificación →
pezonera, duración del ordeño, retiradas forzadas y sin identificar. Una barra por vuelta.

## Operarios de fosa (espina)

- En ⚙ Configuración se elige **cuántos sectores** tiene la fosa. Los puestos de cada lado se reparten en partes iguales (La Martina,
  3 sectores: 1–10, 11–20, 21–30); si no divide justo, los primeros llevan uno más.
- Nombre por turno y sector, opcional, con **cambio para un día puntual** (un reemplazo). Sin nombre: «Sector N (puestos a–b)».
- Por turno y sector, sobre los bretes completos de la semana (mediana): **arranca** (1ª entrada del brete → su 1ª pezonera),
  **coloca sus puestos** (su 1ª → su última pezonera), **termina** (1ª entrada → su última pezonera), **% de bretes en que termina
  último**, y % de sus ordeños con recolocación, deslizamiento y patada.
- La pantalla avisa dos cosas, porque sin eso se juzga mal: las vacas entran en orden de puesto (el último sector recibe las suyas más
  tarde; para comparar velocidad se mira «coloca sus puestos»), y las recolocaciones o patadas pueden ser del equipo de esos puestos.
- Medido del 23 al 29/11 sobre bretes completos: el tramo 21–30 termina último en 48 a 56 % de los bretes, pero coloca sus diez en un
  tiempo parecido a los otros (1:44 a 1:50, contra 1:39 a 1:54).

## Configuración y datos guardados

Tarjeta «Devolución semanal» en ⚙ Configuración: hora en que arranca el día, nombre de cada turno, cantidad de sectores, nombres y
objetivos. Todo en `devolucion_config.json`, por tambo, **en `.gitignore`**, con copia `.anterior`; ahí van también las marcas de
imprevisto. Un objetivo vacío no pinta semáforo ni puntúa. La Martina arranca con los del informe:

| Objetivo | Valor |
|---|---|
| Vacas/h | verde 198 o más · rojo menos de 190 |
| Brete completo, por barra | verde hasta 18 min · rojo más de 22 |
| Brete completo / salida / último retiro | 17:00 / 3:00 / 13:00 |
| Ingreso / hasta la 1ª pezonera / colocación / ordeñe | 2:00 / 3:30 / 2:00 / 9:30 |
| Bretes de hasta 18 min / de más de 22 min | 60 % o más / menos de 5 % |

En el puntaje, ▲ es «mejoró» contra la semana anterior y = es un cambio menor a 2 vacas/h, 1 punto o 5 segundos.

## Quién la ve

Solo administrador: muestra desempeño por persona. «Solo check-list» ya queda afuera por defecto.

## Cotejo con el informe (05/12/2026)

Copia local con el backup del viernes 04/12, solo lectura.

- **Vacas/h**, semana del 23 al 29/11: 19 de 21 turnos a 2 o menos del informe (13 exactos). Por turno sin imprevistos: 200 · 196 · 198
  contra 200 · 197 · 198. Semana anterior: 201 · 195 · 194, igual. Los dos turnos que se alejan: el sábado 28 a las 18 (202 contra
  207; probablemente por una vaca rezagada que estira el final, sin confirmar) y el viernes 27 a las 18 (139 contra 147; a ese turno le
  faltan registros).
- **Brete completo**, sábado 28 a las 18: 25 de 31 bretes coinciden con las barras del informe (0,3 min o menos de diferencia, leyendo
  los valores del gráfico). Con la regla de la identificación vieja ese turno suma un brete de 4 vacas; los promedios no cambian.
- **Fases**, semana por turno (10 hs / 18 hs / madrugada):

| Fase | Informe | LactIA con estas reglas |
|---|---|---|
| Hasta la 1ª pezonera | 3:16 / 3:17 / 3:24 | 4:07 / 4:04 / 4:07 |
| Colocación | 2:53 / 2:44 / 2:45 | 3:09 / 3:51 / 2:51 |
| Ordeñe | 10:09 / 10:23 / 10:01 | 9:58 / 10:15 / 9:40 |
| Salida | 4:33 / 4:29 / 5:54 | 3:22 / 3:15 / 3:57 |
| Bretes de hasta 18 min | 56 / 52 / 36 % | 68 / 67 / 61 % |

**Estas diferencias quedan sin explicar.** La 1ª pezonera nos da unos 45 a 50 segundos más, la colocación de las 18 hs un minuto más,
la salida 1 a 2 minutos menos y salen menos bretes lentos. Probé varias reglas de limpieza, medianas y medias recortadas: ninguna
reproduce las cinco filas a la vez. Para igualarlas haría falta saber cómo mide la consultora.

## Queda a criterio de quien lo construya

- Nombres de archivos y funciones; la forma de la respuesta del endpoint; el diseño fino de tablas y gráficos.
- La consulta de cada sala (columnas comunes), cuidando memoria; el patrón de caché asíncrona del resto de la app.
- La paginación de la impresión (A4 apaisada).
- Pruebas: el cálculo con datos inventados (sin nombres), permisos del endpoint y que `devolucion_config.json` dañado no se pise.
