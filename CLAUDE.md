# LactIA (antes "Analítica DelPro")

Web app en Flask que analiza la base DDM (SQL Server) de DelPro/DeLaval de un
tambo (La Ponderosa, Argentina): ordeño en vivo, rutina, evolución, salud del
rodeo, tareas pendientes y consultas por IA.

## Dos instalaciones, mismo repo

- **PC de desarrollo**: `C:\Users\MAXI\CLAUDE\delpro-analitica\`.
- **SERVER-DELPRO**: producción real, expuesta en `www.analiticastambo.com`
  vía Cloudflare Tunnel. Se actualiza con `git pull` (o doble clic en
  `actualizar.bat`, que además para y vuelve a levantar el proceso).

**`actualizar.bat` en SERVER-DELPRO debe correrse como Administrador** — si
no, no logra matar el proceso Python viejo (falla silenciosa), y queda
corriendo código anterior aunque los archivos ya se hayan actualizado. Los
síntomas típicos de esto: el diseño/HTML se ve actualizado (Flask relee las
plantillas en cada request) pero faltan funciones nuevas del backend.

**"Reinicié y sigue igual" en SERVER-DELPRO: NO asumir que el reinicio
funcionó, verificarlo.** Pasó repetidas veces esta sesión (código nuevo,
variables de entorno de Twilio) que cerrar la ventana y volver a abrir
`iniciar.bat` no mata el proceso anterior — queda un `servidor.py` viejo
sirviendo el puerto 5310 en paralelo o en su lugar, con el código/las
variables de ANTES. Antes de seguir investigando "por qué no cambió nada",
chequear:

    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
      Where-Object { $_.CommandLine -like '*servidor.py*' } |
      Select-Object ProcessId, CreationDate, CommandLine

Si `CreationDate` es de ANTES del cambio que se esperaba ver, o si aparece
más de un PID, ese es el problema — no un bug en el código. Se soluciona con
`Stop-Process -Id <PID> -Force` explícito sobre CADA proceso encontrado
(cerrar la ventana sola no siempre alcanza) y recién ahí levantar uno nuevo.

Archivos que NO están en git (estado propio de cada instalación, no se
comparten): `usuarios.json`, `secret_key.txt`, `alertas_canales.json`.
Cambios en `.py` requieren reiniciar el proceso; cambios en `templates/*.html`
se aplican solos (`TEMPLATES_AUTO_RELOAD=True`).

**Importar `app` no arranca nada en segundo plano (10/12/2026).** El precalentado del tambo por defecto, el ciclo de las
8:00/20:00 y los demás procesos de fondo los arranca `servidor.py`, después del candado de instancia única
(`app.iniciar_*`); `python app.py` tampoco los arranca. Así las pruebas, `precalentar.py` y los diagnósticos no van a la
base por su cuenta ni mandan avisos. Un proceso de fondo nuevo se suma igual: `tests/test_hilos_de_fondo.py` falla si algo
arranca al importar.

## Credenciales

Nunca hardcodear contraseñas/tokens en el código. Todo sale de variables de
entorno (`DELPRO_PWD_<TAMBO>`, `MILKY_PASSWORD`, `TELEGRAM_BOT_TOKEN`, etc. —
ver `tambos.py` e `INSTALL.md`). Si aparece un secreto en texto plano en
algún archivo, es un error: sacarlo y pedirle al usuario que lo setee él
mismo con `setx`.

## Vigilante: avisa solo cuando un ordeño sale claramente peor que lo normal (15/11/2026)

Diseño aprobado: `docs/superpowers/specs/2026-11-14-vigilante-design.md`. Plan: `docs/superpowers/plans/2026-11-14-vigilante.md`.
**Viene APAGADO** y solo mira el tambo por defecto (`tambos.DEFAULT_TAMBO`, La Ponderosa). Se enciende, se calibra y se
prueba en ⚙ Configuración › 👁 Vigilante. **Solo lee** DelPro y MixerOne: no escribe nada en ninguno de los dos.

**Qué hace.** Un hilo (`vigilante.iniciar_hilo`, que arranca `servidor.py` con `app.iniciar_vigilante()` DESPUÉS de tomar el candado de
instancia única, no al importar `app`: `precalentar.py`, los diagnósticos y las pruebas también importan `app`, y cada uno tendría
su propio vigilante mandando por los canales reales) hace una pasada cada 15 minutos. Cada ordeño terminado (45 min sin filas nuevas) se compara contra el MISMO número de ordeño de los
7 días anteriores completos, nunca el día a medio hacer contra días enteros. Cuatro condiciones:

  * **Baja del ordeño**: 2 desvíos o más por debajo de la base (`diagnostico_baja._z`, no hay una segunda versión) Y 4 % o más
    por debajo de su media. Las dos a la vez: con una sola, una base muy pareja avisaría por 1 % y una muy dispareja nunca
    avisaría. Con menos de 3 ordeños de base no opina.
  * **Vacas que faltaron**: vacas habituales de ese ordeño (estuvieron en al menos la mitad de los de la base) que no pasaron
    y pesan 1 % o más de los kg de la base. Solo se consulta por vaca si el ordeño ya salió 1 % por debajo de la media (la
    lectura por vaca son ~37.000 filas y 9 s en SQL Express: no es una consulta de cada 15 minutos para todo ordeño).
  * **Primera comida del mixer atrasada** 60 min o más (`alimentacion_dia.ultima_comida`), una vez por día.
  * **Sin datos**: nada entra hace 4 h dentro de la ventana en que se suele ordeñar.

Si algo se dispara, **recién ahí** busca la causa (`vigilante.buscar_causas`: vacas y rodeos que faltaron, bocas casi sin
leche, ITH, comida del mixer; cada una en su propio try/except, la que no se puede medir se omite) y la IA **redacta** sobre
esos hechos (`vigilante_aviso.redactar`). La IA no decide si avisar ni agrega nada: cada número y cada hora de lo que escribe
tiene que figurar en los datos medidos (`agente._esta_entre`); si alguno no figura, o la IA falla, tarda, devuelve vacío o no
hay `ANTHROPIC_API_KEY`, sale el texto determinístico. **Un aviso nunca depende de que la IA responda.**

**Reglas de envío**, todas con test:
  * **UN mensaje por pasada**, aunque haya varios hallazgos (pedido del 24/08/2026: nada de 20 mensajes sueltos).
  * **Dedup** por `fecha_en_que_empezó|ordeño|condición`, en SQLite (`vigilante.db`, fuera de git): sobrevive a un reinicio y a
    la medianoche (un ordeño de 23:30 a 01:20 cuenta para el día que empezó). Un aviso se registra **después** de que el envío
    salió: si el canal falla, la pasada siguiente reintenta.
  * **Tope de 3 mensajes por día**. Los que sobran no se pierden: quedan como una línea en el próximo mensaje de las 08:00/20:00
    («el vigilante retuvo N aviso(s)», `app._lineas_vigilante_retenidos`; el ciclo real los consume, «Probar ciclo» los muestra
    sin gastarlos). «Sin datos» y «volvieron los datos» no cuentan para el tope.
  * **Horario silencioso 22:00–05:00**: no se manda ni se registra nada; lo pendiente sale a las 05:00 (se evalúan los ordeños de
    hoy y de ayer terminados hace 12 h o menos). **OJO**: en La Ponderosa el primer ordeño del día va de ~00:10 a ~04:40, o sea
    DENTRO del silencio: su aviso sale a las 05:00. Si el tambo prefiere enterarse antes, se cambia el silencio en la pestaña.
  * **Un ordeño con menos del 90 % de las vacas habituales espera 2 h antes de avisarse**: puede ser un corte de la conexión con
    DelPro a mitad de ordeño (leído de inmediato sería una «baja» falsa de 70 %), o un problema real (faltó media tropa). Si llegan
    las filas que faltaban se reevalúa completo; si no, a las 2 h se avisa. Costo: un problema real de ese tipo avisa 2 h más tarde.
  * En horario silencioso la pasada no hace nada (ni causas, ni IA): son consultas pesadas y llamadas pagas para un mensaje que no
    se puede mandar. Lo que pase se evalúa en la primera pasada después de las 05:00.
  * **«Probar»** (`/api/vigilante/probar`) corre una pasada real con `registrar=False`: no anota avisos, no cuenta para el tope,
    no vacía los retenidos y funciona con el vigilante apagado. Con «Probar y mandar» además lo manda por los canales.

**«Sin datos» mide por ordeño, no de punta a punta del día.** Una sola ventana desde el primer inicio hasta el último fin
marcaría «sin datos» en el hueco normal entre dos ordeños (3 a 4 h en La Ponderosa, más en otros tambos). Cada número de
ordeño tiene su ventana (desde la hora en que suele empezar, `sin_datos_horas` + 1 h) y el silencio se cuenta dentro de ella.
«Volvieron los datos» exige filas de menos de 4 h, no alcanza con salir de la ventana. Además, un ordeño habitual (hecho al menos
4 de los últimos 7 días) que no tiene ni una fila 4 h después de su hora de apertura se avisa aunque su ventana ya haya cerrado
(`reglas.sin_datos_desde_apertura`): así un corte de la noche se avisa al levantarse el silencio y no a la mañana siguiente.
Un corte a MITAD de un ordeño se ve como ordeño incompleto (arriba) y, si no llegan más filas, como «sin datos» recién en el
próximo ordeño (límite conocido).

**Lo que NO está medido todavía (ledger del plan, Tareas 1 y 7):**
  * **¿Cuánto tarda DelPro en cargar un ordeño en `SessionMilkYield`?** El diseño supone casi tiempo real. Se mide con
    `python medir_retraso_ordenos.py` en SERVER-DELPRO (24 h, incluida la madrugada) y después `--analizar`. Si el retraso es de
    hasta 60 min el diseño sigue igual; entre 60 min y unas horas hay que poner `vigilante.CON_AVISO_DEMORA = True` (los avisos
    dicen «con los datos al momento»); si son horas o los ordeños llegan partidos, el diseño no sirve tal cual: hablar con el
    usuario antes de encenderlo.
  * **Los umbrales** (z 2, 4 %, 1 %, 60 min, 4 h, 3 avisos por día) son los propuestos por el diseño. Se calibran con
    `python reproducir_vigilante.py ponderosa --dias 60` en SERVER-DELPRO (la copia local de DDM cortaba el 30/07; **desde el 24/11/2026 llega al 20/11/2026**, así que el sábado 07/11 ya está en la copia local y la calibración se puede correr acá): objetivo
    ≤ 1 aviso por semana en condiciones normales Y que el sábado 07/11/2026 sí dispare. Si chocan, cede el límite semanal, no la
    detección: se informa cuántos avisos por semana resultan y decide el usuario.
  * **Primera medición, en la copia local (La Ponderosa, 10/07 al 29/07/2026, 20 días, solo lectura con
    `reproducir_vigilante.py`)**: con los umbrales propuestos el vigilante habría mandado **16 avisos, 5,6 por semana**, muy por
    encima del objetivo de 1. **13 de los 16 son «vacas que faltaron»**: las vacas habituales ausentes pesan normalmente entre
    1,4 y 3,6 % de los kg de la base (ruido de todos los ordeños), y solo dos pasan el 5 %: el ordeño 3 del 19/07 (6,6 %, que
    además bajó 11,8 %: pero ver abajo, es un corrimiento de horario) y el ordeño 1 del 27/07 (65,7 %: es el día al que le falta un ordeño entero, ya documentado más abajo).
    Con el umbral de ausentes en 3 a 5 % quedan 2 o 3 avisos en 20 días (≈1 por semana) y los dos reales siguen. Cambiar cómo
    se define «vaca habitual» (la mitad de los ordeños de la base, 70 %, 85 % o 100 %) casi no mueve el resultado: el ruido es de
    umbral. La baja del ordeño con z 2,5 y 4 % da 1,4 por semana. **No se cambió ninguna constante**: la copia local corta el
    30/07, no se puede comprobar que el 07/11 dispare, y la regla del diseño es que la detección manda sobre la frecuencia.
    Para la corrida de SERVER-DELPRO: probar `PCT_VACAS_AUSENTES` en 3 a 5 % y z en 2,5, y mirar si el 07/11 sigue saltando.
  * **Falsos avisos por corrimiento de horario entre ordeños** (hallado en la revisión final, misma copia local). El 13/07 el
    ordeño 2 dio −12,2 % (z −9,7): arrancó 06:00 en vez de ~07:40, y el ordeño 3 dio 24.582 kg contra ~22.000; el total del día fue
    normal (63.712 kg). El 19/07 el ordeño 3 dio −11,8 %: el 2 tuvo 1.558 vacas (lo habitual ~1.450) y el 3 tuvo 1.474 (habitual
    ~1.570); total del día normal (63.377 kg). `SessionNo` parece cortarse por reloj (inicios a las 06:00:00, 14:00:48 y 00:00:01).
    La regla de baja por ordeño no lo distingue de una baja real. **Hay que resolverlo en la calibración**, por ejemplo con la
    comparación acumulada del día que el diseño ya prevé, o mirando si el ordeño vecino compensa. Hasta entonces el 19/07 NO se
    cuenta como baja real. Sin esto, la frecuencia de avisos falsos no baja de ~1 por semana aunque se suban los umbrales.
  * **La prueba real de punta a punta por un canal** (Twilio/Telegram/Email): las alertas anteriores solo se probaron con mocks.
    Se hace con «Probar y mandar» en SERVER-DELPRO después del deploy.

**Fuera de la primera versión, a propósito**: RCS, UPS (el monitoreo por SNMP es otro trabajo) y las incidencias de la rotativa
(ya van en el mensaje de las 08:00/20:00).

**Despliegue** (SERVER-DELPRO): `git pull`, `actualizar.bat` **como Administrador**, verificar con el `Get-CimInstance` de arriba
que hay UN solo `servidor.py` y es nuevo. No hay variables de entorno nuevas ni dependencias nuevas. `vigilante.db`,
`vigilante_config.json` y `retraso_ordenos.csv` son estado propio de cada instalación (están en `.gitignore`).

**Ojo con la consulta pesada**: `db.py` serializa las consultas por servidor con un `Semaphore(1)`, así que la lectura por vaca
de una causa se encola detrás de lo que esté corriendo (warmups, pantallas). Una pasada que se dispara puede tardar uno o dos
minutos; es una vez por ordeño malo, no por pasada.

## Vigilat: el Vigilante pasa a ser reglas configurables con contactos (28/11/2026, fase 1)

Reemplaza a la pantalla y al hilo del Vigilante (la sección de arriba queda como historia; **sus cuentas se siguen usando**:
`vigilante.py`, `vigilante_reglas.py`, `vigilante_aviso.py`). Las rutas `/api/vigilante/*` ya no existen. Se configura en
⚙ Configuración › 👁 Vigilat (`templates/_vigilat.html`, incluida en index.html). Sigue siendo SOLO LECTURA sobre DelPro y
MixerOne y solo mira `tambos.DEFAULT_TAMBO`.

  * **Piezas**: `vigilat_config.py` (reglas, personas, rangos; `vigilat_config.json`, **datos personales, en `.gitignore`**,
    con copia `.anterior`), `vigilat_tipos.py` (qué mira cada regla), `vigilat_motor.py` (cuándo corre, envíos, silencio,
    máximo, escalamiento, confirmación, probar), `vigilat_acciones.py` (canales por persona, alarma, audio),
    `vigilat_estado.py` (tablas `vt_*` dentro de `vigilante.db`).
  * **Seis tipos de regla**: sin datos, fallas en las unidades (por puesto, 24 h, mínimo y veces la mediana), ordeño peor,
    vacas que faltaron, vacas con baja producción (contra sus 7 días previos), comida atrasada. Cada una corre cada N
    minutos, a horas fijas o al terminar cada ordeño, según el tipo.
  * **El orden de la lista es la prioridad. Solo la regla 1 avisa en el horario de silencio** (y no tiene máximo diario).
  * **El primer rango de la lista es el del dueño.** Con «requiere confirmación»: destinatarios → segunda persona →
    tercera → dueño, esperando N minutos en cada paso desde el primer intento de envío; si no se le pudo mandar a nadie
    del nivel, se pasa ya. Se confirma con el enlace `/vigilat/c/<llave>` (**público; abrirlo NO confirma**, porque
    WhatsApp y los antivirus abren los enlaces: confirma el botón), respondiendo «OK 12» por WhatsApp, o desde la
    Bitácora o el historial.
  * **Máximo por persona por día**: no frena la regla 1, los avisos que piden confirmación ni las escaladas; lo retenido
    sale en el mensaje de las 08:00/20:00.
  * **Todo aviso queda en la Bitácora** como tipo `aviso` (no cuenta como incidente abierto ni como «ya reportado»), con
    cada envío, falla, alarma y confirmación anotados en el mismo registro; historial y planilla CSV en la pantalla.
  * **Envíos**: por persona se usan sus canales tildados (no dependen del tilde global de Alertas); «Canales generales»
    sí. Un envío del que no se sabe si salió NO se reintenta. WhatsApp con el sandbox o fuera de la ventana de 24 h falla.
  * **Alarma** = un pulso en una salida del M300 (lo ejecuta `iot_lavado.py`; si no lo toma en 15 s se cancela; el largo
    es el pulso configurado de esa salida, hasta 10 s). **Audio** = voz de Windows en la PC que corre LactIA.
  * **Al actualizar** (sin `vigilat_config.json`): toma el encendido, silencio, máximo y horas del Vigilante anterior; las
    cuatro condiciones de antes avisan por los canales generales; fallas y baja producción vienen EN PAUSA.
  * **La luz** (`vigilat_motor.situacion`): `alarma` = hay avisos con confirmación pedida y sin confirmar (últimos 7
    días; manda sobre lo demás), `apagado`, `detenido` (encendido sin ninguna vuelta hace 15 min: no se muestra verde)
    u `ok`. Va en la barra de arriba de la web (`templates/_vigilat_luz.html`, admin y operario) y en la pantalla táctil
    (`/api/iot/pantalla/vigilat` y `/confirmar`: **solo desde la red del tambo**, 403 por el túnel, porque los textos
    pueden nombrar vacas; el código de la pantalla está en `pantalla/`, `main/vigilat.c`). Confirmar desde la
    pantalla queda como «Pantalla del tambo»: no se sabe quién tocó. **Las reglas sin «requiere confirmación» no
    prenden la luz.**
  * **Probar confirmación** (por persona, con la lista guardada): manda ya un aviso `tipo="prueba"` con enlace y «OK n»,
    aunque Vigilat esté apagado o sea de noche; no escala ni se reintenta, y a los 30 minutos deja de contar.
  * **Sin probar todavía**: envíos reales a personas, la alarma en el relé, el audio en la sala, y las reglas de ordeño en
    SERVER-DELPRO (en la PC de desarrollo la consulta por vaca se corta por memoria). Medido en la copia local: fallas
    0,9 s y baja producción 0,7 s; con 15 % de caída salieron 69 vacas el 18/11/2026 (sobre todo enfermería y baja).

## Configuración › VPN: llegar a equipos de otra red (28/12/2026)

`vpn.py` + `templates/_vpn.html` + `rutas/vpn.py` (`/api/vpn*`, administradores que ven toda la instalación). WireGuard en Windows: este servidor escucha en UDP 13232 y el
MikroTik de cada local lo llama. Es del SERVIDOR, no de un tambo.

  * **Por qué cada local tiene IP propia (10.201.0.10+N)**: las dos redes pueden usar las mismas direcciones (el servidor y la
    grabadora de un local tienen la misma IP, cada uno en su red). El MikroTik traduce (dst-nat) la dirección de la VPN al equipo real; en Cámaras va la de la VPN.
  * **Secretos**: la clave privada vive solo en `C:\ProgramData\LactiaVPN\wg-lactia.conf` (SYSTEM y Administradores). La API no la
    devuelve y no se usa `wg show dump`, que la imprime. `vpn_config.json` (fuera de git) tiene solo claves públicas.
  * **Exige** WireGuard para Windows instalado y LactIA corriendo como Administrador para prender, apagar o cambiar claves. El túnel es
    un servicio de Windows: sigue andando aunque LactIA se reinicie.
  * El archivo del MikroTik (RouterOS 7) se puede volver a importar cuando cambian los equipos: conserva la clave y no toca otras VPN
    que ya tenga. Solo TCP, y los locales no pueden iniciar conexiones hacia el servidor.
  * **Límite**: el local tiene que poder llegar a la dirección del servidor. Si ninguno de los dos tiene IP pública hace falta un punto
    de encuentro (un VPS), que esta pantalla no maneja.
  * **Sin probar todavía**: el túnel real en SERVER-DELPRO y el archivo en el MikroTik. Las pruebas usan un Windows de mentira.

## Panel de despliegue: actualizar la base de datos desde una carpeta (15/11/2026)

Diseño: `docs/superpowers/specs/2026-11-15-panel-base-de-datos-design.md`. Plan: `docs/superpowers/plans/2026-11-15-panel-base-de-datos.md`.
`iniciar_panel.bat` (en SERVER-DELPRO, como Administrador) tiene una pestaña **«Base de datos»**: una fila por tambo cuya base
está en la instancia SQL de ESTA PC (`panel_despliegue.tambos_del_servidor`; `ponderosa` y `ponderosa_local` apuntan a la misma
DDM y salen como una sola fila). **Cada tambo tiene su propia carpeta de backups**, elegida con «Examinar…» y recordada en
`panel_despliegue.json` (clave `carpetas_bases`, `{id de tambo: ruta}`). La carpeta tiene SOLO backups de ese tambo (`.zip`/`.7z`
o partes `DelPro.N.bak`); se toma el más nuevo y completo (un archivo tocado hace menos de 2 min se considera «todavía bajando»).

  * **«Actualizar base»** pide confirmación y: si LactIA estaba corriendo la PARA, restaura (`restaurar_backup.restaurar_tambo`,
    base paralela `_NUEVA`, `delpro_lectura` devuelto ANTES del intercambio, verifica que traiga animales) y la vuelve a INICIAR
    **siempre**, incluso si el restore falló (la base actual queda intacta). Si LactIA ya estaba parada no la arranca; si no hay
    backup nuevo (carpeta vacía, todavía bajando, o ya restaurado) **no la toca ni la para**.
  * **«Dar acceso a delpro_lectura»** corre solo el script del usuario de solo lectura sobre la base ACTUAL (para un restore
    hecho a mano con SSMS). Es idempotente y no para LactIA.
  * **«Solo ver (no cambia nada)»**: muestra qué backup usaría y no cambia ni para nada. **La primera corrida real en
    SERVER-DELPRO se hace con esto tildado**, y recién después sin tildar.
  * **Queda solo la base operativa (pedido del 16/12/2026: «esto es una réplica»).** Después de un restore verificado y ya
    puesto, `restaurar_backup.borrar_anteriores` BORRA las `<base>_ANT_AAAAMMDD_HHMM` de esa base, incluida la recién
    reemplazada (solo ese nombre exacto). Vale para el botón, «Actualizar sola» y `restaurar_backup.bat`. Si el restore
    falla no se borra nada. «Borrar anteriores…» saca las que ya se habían juntado, preguntando con la lista. Para volver
    atrás hay que restaurar un backup de la carpeta.
  * El log se ve en las dos pestañas (Servidor y Base de datos). `restaurar_backup.bat` sigue andando igual para
    `C:\backupsdelpro\<tambo>\` (subcarpeta por tambo, `restauraciones.json` en la raíz): el panel usa `carpeta_propia=True`
    y guarda `restauraciones.json` dentro de la carpeta de cada tambo.
  * Sin contraseñas: SQL Server se abre con `sqlcmd -E` (autenticación de Windows).
  * **No probado contra el SQL Server real**: las pruebas usan un `ejecutar` y un LactIA de mentira. Esa prueba la hace el usuario.
    (Hecha el 15/11/2026 en SERVER-DELPRO: anduvo. El primer intento falló con «Acceso denegado» porque SQL Server no puede leer el
    Google Drive virtual `G:\`: ahora el .bak se arma en la carpeta de datos de la instancia, `restaurar_backup._carpeta_de_trabajo`.
    Hace falta ~2× el tamaño del backup libre en ese disco.)

### «Actualizar sola»: al llegar un backup nuevo se restaura sin tocar nada (07/12/2026)

Pedido del tambo: «hacé automático que al llegar la copia la actualice». Se tomó como restaurar la base con la copia que llega a
la carpeta, NO como actualizar el código del programa. Cada tambo tiene la casilla **«Actualizar sola cuando llegue un backup
nuevo»** (viene apagada; `panel_despliegue.json`, `bases_automaticas`): hace lo mismo que «Actualizar base», sin preguntar.

  * **Cuándo** (`panel_despliegue.VigiaDeBases`): mira la carpeta cada minuto (solo `stat`, `restaurar_backup.huella_carpeta`: si
    nada cambió no abre ningún .zip). Un backup que `restauraciones.json` no tiene como restaurado entra cuando lleva **4 min sin
    cambiar** (**15 min** si son partes `.bak` sueltas, que llegan de a una).
  * **Una copia que falló NO se reintenta sola** (pararía LactIA una y otra vez). Una copia nueva o reemplazada sí; «Actualizar
    base» la prueba a mano, y reabrir el panel la vuelve a intentar una vez (la lista de fallidas está en memoria).
  * **El freno: si la base que está puesta tiene ordeños posteriores a la copia, no restaura** (`restaurar_backup.ultimo_ordeno`:
    el mayor `SessionMilkYield.BeginTime`, sin contar lo fechado en el futuro). Es la red para cuando la base está recibiendo datos
    en vivo y la casilla quedó puesta: no para LactIA, lo dice en la fila y en el log, y esa copia no se reintenta (la siguiente
    sí). Si no puede comprobarlo, tampoco restaura y vuelve a probar cada 30 min. **«Actualizar base» a mano no tiene freno.**
    **No reemplaza a la casilla**: una copia sacada DESPUÉS del último ordeño de la base lo pasa; para trabajar en vivo, destildar.
  * **Antes de parar LactIA mide el lugar** en el disco de datos de SQL Server (`medir_espacio`, `espacio_necesario`, 15 % de
    margen). Si no entra, o no puede medir, no toca nada y vuelve a probar cada 30 min. Las anteriores se borran después de cada restore bueno (ver arriba).
  * **Una restauración a la vez**, aunque haya dos ventanas del panel (`logs_panel/restaurando.lock`). `restaurar_backup.bat` no
    mira ese candado y usa la misma carpeta de trabajo: **no correrlo** para un tambo con «Actualizar sola».
  * Todo queda en pantalla y en **`logs_panel/base_automatica.log`**. **No avisa por WhatsApp ni Telegram**: si falla de noche se
    ve en la fila del tambo o en el log, y si LactIA no vuelve a arrancar queda parada.
  * Se pausa mientras «Solo ver» está tildado. **Cambiar la carpeta la apaga** (otra carpeta puede tener una copia más vieja que
    figuraría como nueva).
  * **Solo anda con el panel abierto como Administrador**: no arranca con Windows ni corre sin ventana.
  * **Encenderla SOLO en SERVER-DELPRO**: la carpeta de Drive es compartida y su `restauraciones.json` es del servidor. En otra PC
    con la misma carpeta se restauraría la copia local de esa PC y el servidor daría el backup por restaurado.
  * Un restore a mano con SSMS no anota `restauraciones.json`: si lo que se puso no tiene ordeños posteriores a la copia de la
    carpeta, la automática la va a poner encima.
  * **Restaurar, solo probado con SQL Server y LactIA de mentira** (`tests/test_panel_base_automatica.py` y una pasada de punta a
    punta con carpeta y `.zip` de verdad). La consulta del freno sí se corrió contra las copias locales: el último ordeño queda
    antes de la hora del backup del que salió (La Ponderosa, 10 minutos antes), o sea que las dos son hora local. En el servidor:
    bajar el código, **cerrar y abrir el panel**, correr «Actualizar base» con «Solo ver» y recién después tildar la casilla.

### «Nuevo tambo…»: el alta desde la carpeta de sus backups (16/12/2026)

La convención, igual para todos: una carpeta por tambo con SOLO sus backups, base `DDM_<NOMBRE>`, SQL de este servidor y
usuario `delpro_lectura`. El botón (pestaña «Base de datos», reglas en `alta_tambo.py`, orden en
`panel_despliegue.nuevo_tambo`) propone el nombre por la carpeta y la sala por el manifiesto (`AddOnAlpro` =
convencional; `Parlor` lo dicen todos, también la rotativa), **restaura primero y recién después da de alta** (lo mismo que
el formulario web «Agregar un tambo»), lee el rebaño de la base restaurada (con más de uno no adivina: pide el número), usa
la contraseña que LactIA ya tiene si se deja vacía, y enciende «Actualizar sola» si se tilda. Falta darle el tambo a los
usuarios. Respeta «Solo ver». Probado con SQL Server de mentira; **la primera corrida real es en SERVER-DELPRO**.

### El alta desde la web: ⚙ Configuración › Tambos (30/12/2026)

Pedido del tambo: dar de alta un tambo sin ayuda. Diseño: `docs/superpowers/specs/2026-12-30-alta-de-tambo-desde-la-web-design.md`.
**La web pide y el panel de despliegue lo hace** (`alta_web.py`, tres archivos en `logs_panel/`): si el panel no está abierto, la
pantalla lo dice.

  * El panel publica las carpetas sin tambo que están **al lado de las que ya se usan**; la web solo elige de esa lista (no manda
    rutas). La primera carpeta de una instalación se elige en el panel. El pedido no lleva la contraseña y vence a los 10 minutos.
  * Un tambo nuevo **no para LactIA** (la base todavía no existe). Pregunta cuál es el rebaño si hay varios, y antes de reemplazar una base que ya exista.
  * Un tambo agregado en la web sin carpeta se **completa** (también desde «Nuevo tambo…»): cambia conexión, sala y rebaño, conserva lo
    demás y reinicia LactIA, que tenía leída la base anterior.
  * `tambos.exigir_base_propia`: no se acepta la misma base con el mismo rebaño de otro tambo (alta, rebaños y configuración).
  * El alta a mano queda en «Conectar a una base que ya existe».
  * Pruebas: `tests/test_alta_web.py`. Visto en el navegador con SQL Server de mentira. **Falta** en SERVER-DELPRO: `actualizar.bat` como
    Administrador, **cerrar y abrir el panel**, y un alta real.

## Análisis Reproductivo › «Eficacia de Inseminación» (16/12/2026)

Pedido del tambo: comparar el desempeño de los **inseminadores**, los **toros** y las **empresas de semen**, clasificando por tipo de
vaca y días en leche. `inseminacion.py` (consulta y cuentas, sin tocar la base al analizar) + `templates/_inseminacion.html` +
`GET /api/reproduccion/inseminacion` y `/detalle` (admin). Pestaña nueva de Análisis Reproductivo (el menú lateral la toma sola de
`#repro-tabs`). No se calcula sola: botón «Calcular», consulta en segundo plano (202 y reintento).

  * **No compara tasas crudas.** Cada servicio recibe una probabilidad esperada según el tipo de vaca (clase de lactancia, banda de
    días en leche, número de servicio, estación) con la tasa del propio tambo; la suma es lo que ese inseminador/toro debía lograr
    (**observadas / esperadas**). «Concepción ajustada» = la del tambo + (observadas − esperadas) / servicios. Ajuste **cruzado**: un
    toro se juzga descontando al inseminador que lo usó, y al revés (factor encogido hacia 1, `_K_ENCOGER`).
  * **Solo se marca «mejor» o «peor» con z ≥ 1,96 y 30 servicios con resultado** (`MIN_RESUELTOS`); si no, «pocos servicios» o
    «dentro de lo esperado». Gráfico de embudo (funnel plot) para inseminador, toro, empresa y tipo de semen; clic en una fila =
    cómo le va según tipo de vaca, días en leche, servicio y estación contra el tambo (`detalle`).
  * **Resultado de un servicio** (28/12/2026, las clases de DelPro, del historial): preñó = chequeo positivo; no preñó = chequeo negativo, o sin chequeo y con otro servicio posterior en la misma lactancia; pendiente = menos de 60 días sin
    resultado; el viejo sin resultado es «sin diagnóstico» y NO entra a la tasa (se muestra aparte). La monta natural (`IsAddedByBullGroupChangeEvent = 1`) queda afuera.
  * **Comparada con DelPro el 28/12/2026** (La Ponderosa, 1,4 s un año). **Empresa y semen sexado (visto el 17/12/2026 en La Ponderosa, solo lectura)**: la empresa es `Semen.BrandName` (entero que va a `TextLookupItem.ItemValue`: «La Ponderosa» 186 pajuelas, «Select Sires» 5, «CIALE» 3; ojo, casi todo el semen figura a nombre del propio tambo, así que la comparación por empresa casi no discrimina) y `Sexed` (bit, 10 de 195). El inseminador está cargado en el 100 % de las 42.686 inseminaciones (51 usuarios distintos). Siguen buscándose
    por nombre en `INFORMATION_SCHEMA.COLUMNS` (`columnas_opcionales`); si no hay, esa pestaña no aparece y se avisa. El inseminador
    es `HistoryAnimalReproductionInfo.Breeder`, el nombre en texto. Medido solo con datos inventados (los que rinden peor/mejor salen bien marcados).
  * Pruebas: `tests/test_inseminacion.py` (24). Vista con datos inventados. **Falta** `actualizar.bat` en SERVER-DELPRO y probarla con
    la base real (primero ver cuánto tarda la consulta y si el inseminador y la empresa vienen cargados).

## Análisis Reproductivo › «Reporte semanal» (17/12/2026)

Pedido del tambo (jue 17/12/2026): un reporte semanal de inseminaciones, tratamientos y enfermedades, y que llegue por celular o correo. `reporte_repro.py`
(consultas, cuentas y textos, sin tocar nada) + `reporte_repro_envio.py` (el envío programado) + `templates/_reporte_repro.html` (pestaña nueva de Análisis
Reproductivo) + `GET /api/reporte-repro`, `GET/POST /api/reporte-repro/config` y `POST /api/reporte-repro/enviar` (admin).

  * **Qué cuenta**, los últimos N días COMPLETOS (nunca hoy, que está a medio cargar; 7 = semanal, 1 = diario, hasta 31) contra el período anterior de igual
    duración: inseminaciones (por toro e inseminador, primer servicio), celos, diagnósticos de gestación (positivas/vacías), partos, abortos, secados;
    en salud, diagnósticos/tratamientos por enfermedad, vacas con más de un caso y leche que sigue en retiro hoy (`DumpMilkEndDate`). Son cuentas de lo
    cargado: no hay umbrales ni alertas propias. Una parte que no se puede leer se nombra en `avisos` y queda en None, no en cero.
  * **Envío**: por los canales de alerta tildados (WhatsApp, Telegram, correo; el correo lleva HTML y su propio asunto, `correo.enviar_html(asunto=)`), a
    los destinatarios de siempre. **Viene APAGADO.** Días, hora y período se eligen en la pestaña; `reporte_repro_config.json` (fuera de git) guarda eso y el
    registro del último envío. El horario se RECLAMA antes de mandar (nunca dos veces), no sale tarde (más de 180 min), reintenta hasta 3 veces solo si ningún
    canal lo mandó y nunca guarda el texto de una excepción. «Mandar ahora» arma y manda de verdad y no reclama nada. Tambo del envío programado = el principal
    (`tambos.principal()`), como Vigilat; el hilo lo arranca `servidor.py` (`iniciar_reporte_repro`), nunca al importar `app`.
  * Comparado con DelPro el 27/12/2026 en La Ponderosa (dos semanas); ver «Dashboard y Reporte semanal: contados como DelPro».
  * Pruebas: `tests/test_reporte_repro.py`, `test_reporte_repro_envio.py` y `test_reporte_repro_api.py`.
  * **Falta**: `actualizar.bat` en SERVER-DELPRO, probar la consulta con La Ponderosa y un envío real por cada canal.

## Tareas pendientes › «Renguera para revisar» y «Celos sin inseminar» (17/12/2026)

Pedido del tambo (jue 17/12/2026): «vacas a revisar» sobre la pantalla Tareas que ya existía, y **sin cargar nada dos veces**: LactIA solo lee DelPro,
así que una tarea se cierra cuando DelPro muestra la acción, no con un botón «Hecho» propio. Primer paso del plan «de la alerta a la acción».

  * **Celos sin inseminar** (`tareas.TAREAS["celo_sin_inseminar"]`, una tarjeta más del caché de siempre): vacas activas, sin preñez, con un celo
    cargado en DelPro (`EventHeat`) en los últimos 3 días (`CELO_DIAS`) y **sin una inseminación posterior a ese celo**. Se sale sola al cargarse
    la inseminación. Solo sirve donde el tambo carga los celos en DelPro (collares de actividad, o a mano); si no hay `EventHeat`, queda en 0.
  * **Renguera para revisar** (`app._renguera_a_revisar`, no está en `TAREAS`): las vacas que `ia_eventos.renguera` marca (los parámetros de ⚙ 🧠 IA)
    menos las que DelPro ya muestra atendidas. Atendida = un diagnóstico o tratamiento de pata (`tareas.SQL_PODAL_RECIENTE`, las mismas
    enfermedades que `merito.ENFERMEDADES["podal"]`: renga, dermatitis digital, desvasado correctivo) **con fecha igual o posterior a su última
    pasada MARCADA** (`ultima_marcada`, campo nuevo de `ia_eventos.renguera`). Si la cámara la vuelve a marcar después del tratamiento, vuelve a la
    lista. Las atendidas se ven plegadas debajo con el diagnóstico y la fecha. Esa consulta de DelPro va por el caché de siempre
    (`tareas.ID_PODAL` = `tarea_podal`, precalentada con el resto) y solo se pide si hay vacas por revisar.
  * **Sin tarjeta si el análisis de renguera está apagado** (un 0 se leería como «todo bien»); encendido y sin pasadas dice «todavía no llegaron
    pasadas», y si DelPro todavía no contestó la lista sale completa y la descripción lo avisa.
  * **Límites**: el tratamiento se busca por NOMBRE del diagnóstico (lista de `merito`): un diagnóstico de pata con otro nombre no cierra la
    tarea. En SERVER-DELPRO la base es un backup restaurado: una vaca atendida hoy sigue en la lista hasta que entre el backup siguiente. Las
    otras tareas (preñez, inseminar, secar) ya se cerraban así. La tarjeta de renguera sale primero.
  * **Cada tambo ve solo sus vacas (27/12/2026).** Las consultas de `tareas.py` son plantillas: `tareas.consulta(plantilla, tambo)` les pone el
    rebaño del tambo y, en «Vacas para inseminar», su espera voluntaria (`parametros.valor`; antes 50 días fijos y todos los rebaños de la
    base). **Todo lo que corra algo de `_SQL` pasa por `app._sql_de`.** Tratamientos, retiro de leche y patas conservan a la vaca que quedó
    sin rodeo (`filtro_del_animal`). Copia de La Ponderosa al 20/11/2026, antes → después: para inseminar 706 → 168, para secar 121 → 40,
    chequeos 576 → 542; celos, tratamientos y retiro, igual. Prueba: `tests/test_tareas_por_tambo.py`.
  * **«Chequeos de preñez pendientes» = la lista «Diagnóstico de gestación por hacer» de DelPro (28/12/2026).** Fecha de chequeo alcanzada
    (con el aviso previo del tambo) y hasta 310 días desde la última inseminación, el tope fijo del filtro `PregCheckDue`. DelPro **no** saca
    a las marcadas para descarte de esta lista (sí de «para inseminar»): salen con «Sí» en su columna.
  * Pruebas: `tests/test_tareas_renguera.py`. Visto en el navegador con datos inventados. **Falta** `actualizar.bat` en SERVER-DELPRO y verlo con la
    base real (las dos consultas nuevas solo pasaron el validador de solo lectura).
  * **«Vacas para secar» = las que faltan secar (27/12/2026).** Antes listaba `IsDryingOff = 1`, que son las que YA están secas. Ahora:
    preñadas, sin secar, con secado esperado en 15 días o ya pasado (la fecha de «Partos y Secados»: inseminación efectiva + gestación −
    período seco del tambo). **El secado no tiene tabla en DelPro**: es un `AbstractAnimalEvent` de tipo `%.EventDryOff`; el «Reporte
    semanal» pedía una tabla `EventDryOff` que no existe y se quedaba sin toda la parte reproductiva.

### «Mastitis para revisar» y más datos en «Vacas para secar» (28/12/2026)

  * **Mastitis** (`tareas.sql_mastitis`, `armar_mastitis`; tarjeta en `rutas/dashboard._mastitis_a_revisar`, caché `tareas.ID_MASTITIS`): conductividad
    > 115 en algún ordeño **y** menos del 90 % de la leche esperada, en los 3 días completos hasta el ancla de Salud. **Van las dos juntas porque se
    midió**: en La Ponderosa (30 fechas, ago-nov 2026) tuvo mastitis en 7 días el 11 a 15 % de las marcadas, contra 1,6 % del rodeo y 4 a 5 % con
    la conductividad sola. Cubre solo ~3 % de los casos: la tarjeta dice que no reemplaza el despunte. En otros tambos no está medido.
  * Se cierra con cualquier mastitis cargada (también «Alta Mastitis») de los 10 días anteriores, o con tratamiento o retiro vigente. Un tambo que no
    las carga en DelPro no las cierra así, y la tarjeta lo avisa.
  * **Los nombres de la mastitis están en un solo lugar: `comunes.MASTITIS_LIKE`** (mérito, Herencia y Tareas). La Martina la carga como «MAST»; La
    Ponderosa, además de las de cuarto, como «Mastitis Tóx. Aguda», «Clinical mastitis» y «Septic mastitis». Un nombre nuevo se suma ahí.
    **«MET» (metritis, `comunes.METRITIS_LIKE`) y «RENCA» (renguera, `merito.ENFERMEDADES["podal"]`) son de La Martina**, confirmado por el
    tambo el 28/12/2026; «RENCA» también cierra «Renguera para revisar». Se cuenta cada carga, no cada caso: 71 de las 338 «MET» están a
    14 días o menos de otra de la misma vaca. Prueba: `tests/test_nombres_mastitis.py`.
    Sin conductividad o sin leche esperada va `sin_datos`, no un 0.
  * No está en `TAREAS`: necesita los rodeos de ordeñe y el ancla (`_sql_salud`), así que no se precalienta; se calcula al abrir (menos de 1 s).
  * **Para secar** suma leche por día (7 últimos días cerrados), último ordeño, RCS del último control y mastitis cargadas, todo de esta lactancia. Un
    último ordeño vacío o viejo suele ser una vaca seca sin el secado cargado (5 en La Martina).
  * Las dos consultas corrieron en las copias locales. Pruebas: `tests/test_tareas_mastitis.py`. **Falta** verlo en SERVER-DELPRO.

### Pestaña «Precios»: llevar la planilla de precios al servidor (15/11/2026)

`Precios_alimentos.xlsx` está en `.gitignore` (es de cada instalación), así que `git pull` NUNCA la actualiza. Pasó: la del servidor
tenía 20 insumos con los nombres de Haasten, el mixer (MixerOne) manda otros («Silo Maiz 1 24-25», «Harina de Soja»…), la cobertura
de precios daba 0 a 21 % por receta (el mínimo es `alimentacion.COBERTURA_MIN`, 95 %) y los litros libres decían «Sin datos
todavía». Con la planilla de la PC de desarrollo (36 insumos) la cobertura da 100 % en las 8 recetas.

La pestaña elige la planilla nueva («Examinar…», se recuerda en `origen_precios` de `panel_despliegue.json`), muestra qué se agrega,
qué cambia de precio y —con «OJO»— qué insumos de la actual NO tiene la nueva (por si se eligió una más vieja), y con «Actualizar
planilla»: guarda la anterior en `precios_anteriores/` (nunca se borra), copia de forma atómica, **vuelve a leer lo copiado** y si no
se lee bien deja la anterior, y **reinicia LactIA si estaba corriendo**: el análisis de costos vive en memoria 30 min
(`CONVERSION_CACHE_TTL_S`), así que sin reinicio la pantalla seguiría diciendo «Sin datos» un rato. «Solo ver» no cambia nada.
Destino = `configuracion_tambo.ruta_precios(DEFAULT_TAMBO)` o `Precios_alimentos.xlsx` junto a la app. Si el nombre de un insumo del
mixer cambia (cada cosecha: «25-26» pasa a «26-27») hay que sumar la fila nueva en la planilla, o la cobertura vuelve a caer.
Desde el 07/12/2026, donde se usan los precios de MixerOne, alcanza con que el insumo tenga precio allá (ver «Precios de los insumos
desde MixerOne»).

## Alimentación › «Tablero del mixer» (18/11/2026)

Replica el tablero principal de MixerOne: 4 tarjetas (vacas en ordeñe, producción individual, consumo MS, conversión), el gráfico
«Listado de viajes» (teórica / carga real / descarga real por día, con el triángulo ⚠ de alertas de cada día) y el puntaje de
operarios. **Todo viene del proveedor de alimentación, nada de la base DelPro**: `proveedores/mixerone.py::tablero()` →
`GET /api/alimentacion/tablero` (admin, caché 10 min, `?refrescar=1`). La interfaz es **opcional** y neutral
(`proveedores/__init__.py`): un proveedor sin `tablero()` (Haasten) contesta `disponible: false` con el motivo, no un error; otro
sistema puede darlo mañana devolviendo la misma forma.

**De dónde sale cada cosa** (verificado contra la cuenta real el 18/11/2026; coincide con el portal al número):
  * Tarjetas: `POST dashboard/getCountersDashboard` (`milkingCows`, `generalAverage`, `msRealHead`, `conversion`). **Las calcula
    MixerOne y se muestran rotuladas como suyas, no se recalculan.** La **conversión de MixerOne es kg de LECHE por kg de MS**
    (41,15 ÷ 22,82 = 1,80); la de LactIA («Eficiencia de conversión») es de SÓLIDOS por kg de MS (~0,14): misma idea, otra unidad.
  * La leche (41,15) coincide con DelPro (41,24 kg/vaca promedio del 03 al 16/11). Las vacas y la MS **salen de las cabezas que el
    tambo carga A MANO en cada corral** del mixer («Edición simple de Corrales»), no de DelPro. **El 1.864 no se pudo reproducir**
    (los corrales de ordeñe suman 1.743 el último día y 1.729 de promedio): es de MixerOne, se informa tal cual.
  * Gráfico: `POST dashboard/getTripsDashboard`, suma por día de `total_kg_theoretical_load`, `Carga.Real` y `Descarga.Real` de
    cada viaje (fecha = los primeros 10 caracteres de `created`, que es hora local aunque diga «Z»). Ventana: la que da MixerOne
    (~15 días hasta hoy, el último día incompleto).
  * Alertas: **`GET notifications/alerts/daily-counts`** (`[{date, count}]`). Autorizada por el tambo el 18/11/2026. Es la única
    ruta GET (`RUTAS_GET_DE_LECTURA`, lista cerrada como la de POST). Si la cuenta no tiene permiso, el gráfico sale sin triángulos
    y la pantalla lo avisa. Probando con los viajes NO se pueden reconstruir (se probaron conteos por puntaje y por desvío).
  * Puntaje: `POST dashboard/getOperatorsScoreDashboard`.
Cada bloque se pide aparte: uno que falla va a `avisos` y los demás salen. **Solo lectura**: se sumaron a `RUTAS_DE_LECTURA` las
cuatro rutas `dashboard/*` (el portal las llama solo al abrir su pantalla de inicio).

## Alimentación › «Operarios del mixer» y las alertas de MixerOne (18/11/2026)

Sector propio (pestaña 👷 de Alimentación, `GET /api/alimentacion/operarios`, admin, caché 10 min) que junta **la calificación
de los operarios (la calcula MixerOne) con los eventos que detecta MixerOne**. La tarjeta «Retraso de la primera comida» del
Tablero de Diagnóstico ahora lleva ACÁ (antes al diagnóstico de baja, que sigue nombrado en su ayuda), y el bloque de puntaje del
«Tablero del mixer» tiene un enlace. Neutral como el tablero: lo calcula `operarios.py` (puro, sin saber de MixerOne) y el
proveedor lo ofrece con `operarios()` (opcional, ver `proveedores/__init__.py`); `proveedores/mixerone.py` traduce.

**Las alertas** son `GET notifications` (`is_alert=true`, `start_date`/`end_date`, paginado de a 100; autorizado por el tambo el
18/11/2026, en `RUTAS_GET_DE_LECTURA`). **Solo se LEE el listado: marcarlas como leídas es un PATCH a otra ruta
(`notifications/<id>/read`, `read-all`) y NUNCA se llama.** El día de cada alerta es `occurred_at` en **hora argentina (UTC−3)**:
así los 418 del 03 al 18/11 coinciden día por día con los triángulos del portal. Tipos (códigos de MixerOne): N07 horario de
comida distinto del habitual, N06 tiempo de carga menor al límite (30 s), N04 descarga a más de 100 m del corral (GPS), N02 alguien
modificó los kg de un corral, N12 variación de la oferta de MS contra el promedio de 7 días, N13 rodeo sin descarga, N05/N09 stock,
N11 viaje con puntaje bajo.

**LA REGLA QUE IMPORTA: cada alerta es del operario de la ACCIÓN que la provocó, no del «operario principal» del viaje.** Un viaje
lo cargan y lo descargan personas distintas. Atribuyendo por viaje, a Iván Sánchez (que solo carga: 0 descargas) le salían 26
alertas de «descarga fuera del corral». Por eso el proveedor dice qué acción disparó cada tipo (`_ACCION_DE_ALERTA`: N06 → quien
cargó ese insumo; N04/N07/N11 → quien descargó en ese rodeo; N02 → el operario viene en el mensaje) y `operarios.atribuir` busca
quién la hizo en ese viaje. **Stock, variación del consumo de un rodeo y rodeo sin alimentar NO se atribuyen** (son de la gestión
del tambo): 75 de 430 alertas. Un empate entre dos operarios tampoco se atribuye. Resultado medido en La Ponderosa (03 al
18/11/2026): Daniel Monteros hace casi todas las descargas (343 de 389) y carga 507 veces, y concentra las alertas de horario
(138), fuera del corral (55) y kg modificados (42): 267 alertas, 31 cada 100 acciones, contra 7 de José Monteros (que carga: 58
de carga rápida). Es un indicio para conversar, no una sanción: al que descarga y corrige kg le toca lo más expuesto.

**El puntaje NO se recalcula**: promediar los `score` de los movimientos NO da el del portal (da 7,13 para Daniel contra 8,99), así que
se usa `dashboard/getOperatorsScoreDashboard` tal cual, y la ventana de todo es la del tablero del portal (los viajes de
`dashboard/getTripsDashboard`, ~15 días). **Primera comida de cada día** (`alimentacion_dia.primeras_con_operario`): hora de la
primera descarga a ordeñe, quién (`usuario`), lo habitual y el atraso con el MISMO criterio de la tarjeta del Tablero. En ese
período Daniel Monteros hizo todas las primeras comidas, incluidas las tardías (sáb 14/11 09:00, mié 11/11 08:55).

Cada bloque se pide aparte y uno que falla va a `avisos`. El enlace de cada alerta lleva a los viajes de ese día en MixerOne
(`https://mixerone.net/app/main/trips?d=DD/MM/AAAA`).

### Copia diaria de las alertas de MixerOne (18/11/2026)

`alertas_guardadas.py` copia solas las alertas a una base local (`alertas_mixerone.db`, **en `.gitignore`**, estado propio de cada
instalación). **Por qué**: no se sabe si MixerOne guarda el historial para siempre, y las alertas **empezaron el 04/11/2026** (se
comprobó pidiendo desde mayo: la primera es del 04/11). Con 15 días no alcanza para saber si anticipan caídas de leche: hacen
falta 6 a 8 semanas, y si MixerOne las depurara, lo no copiado se pierde.

Un hilo (`iniciar_copia_alertas`, que arranca `servidor.py` DESPUÉS del candado de instancia única, no al importar `app`: igual que el
vigilante) sincroniza **un minuto después de arrancar y cada 6 horas**, para cada tambo cuyo proveedor ofrece `alertas()` y está
conectado. La primera vez de cada tambo trae todo el historial (180 días atrás) y después repasa los últimos 3 días: una alerta puede
llegar tarde o cambiar (la marcan leída en el portal). **Se guarda el JSON crudo completo** más los campos neutrales; una alerta que
MixerOne deja de devolver NO se borra (`visto_primero`/`visto_ultimo` dicen cuándo se la vio). Idempotente (probado contra la cuenta
real: 444 alertas, la 2ª pasada repasó 132 y no duplicó ninguna; los conteos por día coinciden con el portal).

**Si el tambo no está configurado con un sistema que dé alertas, la copia NO hace nada, y lo dice**: el motivo queda registrado y
se ve en una línea de 👷 Operarios del mixer («no se está copiando — …»; `GET /api/alimentacion/alertas-copia`). En la PC de
desarrollo `ponderosa` está con Haasten, por eso ahí no copia; en SERVER-DELPRO tiene que estar `sistema_alimentacion` = MixerOne.
`alertas_guardadas.diarias(tambo)` da `[{fecha, codigo, n}]`: es la base para cruzar con la leche por rodeo cuando haya historia.

## Alimentación › entrega de comida contra producción, por rodeo (19/11/2026)

En el «Tablero del mixer»: por rodeo y por día, la entrega de comida (del proveedor) al lado de la leche por vaca de ese rodeo
(DelPro). `GET /api/alimentacion/entrega-vs-produccion` (admin, caché 10 min, no se guarda si falló la base). El cálculo de la
entrega es de `entrega.py` (puro, neutral: `por_rodeo`, `con_leche`); el proveedor lo ofrece con `entregas_por_rodeo()`
(opcional). El cruce rodeo del mixer ↔ grupo de DelPro es el de **Conciliación de grupos** (`conciliacion.lote_de_grupo` +
`alinear_lotes` para los nombres): sin mapeo la entrega sale igual, sin leche, y la pantalla manda a Conciliación. El último día de
DelPro (a medio cargar) no lleva leche (`ultimo_dia_completo`).

**«Eficiencia de la entrega» son DOS cosas, y se miden aparte** (decisión del usuario: ambas):
  * **Cumplimiento**: kg entregados ÷ teóricos del día. En La Ponderosa es casi 100 % siempre (94 a 105 % en 4 de 6 rodeos; Rodeo 2
    llegó a 75 % un día y R9 Enfermería oscila 80 a 120 % con 47 vacas): el mixer entrega lo que le piden, SOLO no dice nada.
  * **Puntualidad**: la primera comida de cada rodeo contra lo habitual DE ESE RODEO (mediana de sus propios días, mínimo 3 días).
    Cada rodeo tiene su hora: Rodeo 1 y 2 a las ~07:05, Rodeo 3 y 5 a las ~09:30, Rodeo 4 a las ~16:45, R9 a las ~14:45. La tarjeta
    «Retraso de la primera comida» del Tablero mide la de los rodeos de ordeñe en conjunto (la más temprana del día).
  * **Con 14 días NO se ve ninguna relación con la leche** (03 al 16/11/2026): r = −0,05 el mismo día y 0,02 al siguiente sobre 81
    rodeo-días; por rodeo suelto salen r de −0,4 a +0,75 pero con 14 puntos y de signo cambiante. La pantalla lo dice. Sirve para
    mirar qué pasó cada día; el análisis formal necesita 6 a 8 semanas (ver la copia de alertas).

**Gráfica**: la leche es una LÍNEA (no barras) a propósito: el eje no arranca en cero (47 contra 50 kg) y unas barras con el eje
cortado exagerarían la diferencia. Puntos ámbar = primera comida con 60 min o más de atraso (el corte del Tablero), y además **barras de atraso en una franja propia
abajo** (eje `y2`, ejes apilados con `stack`/`stackWeight`; `y3` es su espejo mudo a la derecha, sin él el cumplimiento ocuparía toda
la altura y pisaría las barras; el que adelantó cuenta 0, el tooltip y la tabla muestran el número real; solo se rotulan 0 y 60 min); cumplimiento
punteado en el eje derecho (80 a 120 %); ⚠ = alertas del mixer de ESE rodeo ESE día. Cada alerta cuenta en el día DEL QUE HABLA
(`dia`: «rodeo sin alimentar» se detecta al día siguiente pero es del día que faltó; la variación de consumo trae su `date`), y el
rodeo de «kg modificados» sale de `before`/`after` (no viene arriba).

## MixerOne: un corte de conexión se reintenta (07/12/2026)

«Eficiencia de conversión» de SERVER-DELPRO mostró `No se pudo consultar MixerOne (trips/GetByFilterPaginated): ('Connection aborted.',
ConnectionResetError(10054…))`. Una lectura de 28 días son unos 16 pedidos seguidos (25 viajes por página; la «Conversión histórica»,
más de cien) y, sin reintentos, UN corte en cualquiera de ellos tiraba toda la lectura; con dos fallos seguidos la pantalla esperaba
10 minutos (`ESPERA_TRAS_FALLO_S`) para probar de nuevo. Desde la PC de desarrollo la misma lectura anduvo limpia (391 viajes en
12,7 s, sin un solo corte) y una conexión que quedó quieta hasta 240 s siguió sirviendo sin reabrirse (no es un «keep-alive vencido» al
estilo de un servidor que cierra las conexiones ociosas): el corte es intermitente o de la red del servidor, no del código ni de MixerOne.

`proveedores/mixerone._con_reintentos` repite un pedido cuya conexión se corta (`requests.ConnectionError`, `ChunkedEncodingError`) hasta
`INTENTOS` (3) veces, **con una conexión nueva cada vez** (`_descartar_conexiones` tira la sesión HTTP) y esperando 1 y 3 s entre
intentos. **No** repite un `ReadTimeout` (el servidor recibió el pedido y está lento: triplicaría la espera de una pantalla) ni las
respuestas con error (401, 5xx). Es seguro porque vive DENTRO de `_post` y `_get`, después del filtro de la lista cerrada de rutas de
lectura: una ruta que no está en ella no sale a la red ni una vez, haya o no cortes. Si igual falla, el error dice «después de 3
intentos» y conserva el motivo original: si en SERVER-DELPRO aparece ese texto, el corte ya no es suelto sino sistemático (revisar la
red, el antivirus o un bloqueo de MixerOne al servidor). El tope para CONECTAR es de 10 s (`TIMEOUT_CONEXION_S`) y el de la respuesta
de 45 s. Pruebas: `tests/test_mixerone.py::TestReintentos`.

## MixerOne: usuario, contraseña y establecimiento de cada tambo, en ⚙ Configuración (07/12/2026)

Pedido del tambo (lun 07/12/2026): «los datos de mixerone son de cada tambo… deben ser parametrizados ahí», para sumar a La
Martina y a San José cada uno por separado. En **⚙ Configuración › Alimentación**, con «Mixerone» como sistema (San José ya
lo es por defecto; los demás hay que elegirlo), cada tambo tiene **usuario**, **contraseña** y **tambo en MixerOne** (el número
del establecimiento, p. ej. 623). **«Ver establecimientos»** entra a la cuenta GUARDADA y lista los suyos
(`GET /api/configuracion/mixerone/establecimientos`, admin): si se cambió el usuario o la contraseña, primero «Guardar
configuración».

  * **Lo que no se cargó cae a las variables del servidor** (`MIXERONE_USUARIO` / `MIXERONE_PASSWORD` /
    `MIXERONE_CLIENTE_<TAMBO>`): La Ponderosa sigue igual sin tocar nada. El usuario y la contraseña son un PAR: si el tambo
    cargó alguno de los dos, el otro NO se completa con la variable (sería el usuario de una cuenta con la contraseña de otra).
    El establecimiento sigue siendo obligatorio y nunca se adivina.
  * **La sesión y la conexión van por cuenta** (`proveedores/mixerone.py`, `_llave`): con un solo token para todo el proceso,
    un tambo con cuenta propia habría consultado con el de otro.
  * **La contraseña queda en `configuracion_tambos.json`** (fuera de git, como las de la base y del NVR; decisión del tambo
    del 28/07/2026) y **no vuelve al navegador** (`app._config_para_el_navegador` solo dice si hay una). En blanco se conserva;
    **borrar el usuario** borra también la contraseña (es volver a la cuenta del servidor).
  * Guardar un cambio de sistema, cuenta o establecimiento tira lo calculado de ese tambo (caché, tablas que faltan y fallos:
    se vuelve a probar ya, sin esperar los 10 minutos).
  * **Límite:** la copia diaria de alertas (`alertas_mixerone.db`) no borra nada: si un tambo estuvo apuntando a un
    establecimiento equivocado, las alertas copiadas de ese quedan guardadas a su nombre.
  * Pruebas: `tests/test_mixerone.py::TestCuentaPorTambo` y `tests/test_config_mixerone.py`. Visto en una vista aislada con
    cuentas inventadas; **falta cargar las cuentas reales en SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como
    Administrador).

## Precios de los insumos desde MixerOne, y el aviso en «Costo por litro» y «Litros libres» (07/12/2026)

Pedido del tambo («¿podemos tomar los valores de precios de materias desde el sistema de mixer?»). **Lo que se descubrió al
mirar**: el Silo Cebada no tenía precio, la ración ALTA quedaba en 94 % de cobertura (el mínimo es 95) y sin costo, y las dos
tarjetas de plata del Tablero salían SOLO del Rodeo 4, el de baja, **sin decirlo**.

**Los precios** (`proveedores/mixerone.precios`, opcional en la interfaz `proveedores`; lee `foods/getbyfilter`, que ya estaba
en la lista de rutas de lectura: no se agregó ninguna):
  * La API da `price` **sin unidad**. Solo se usa donde el tambo confirmó que son **USD por tonelada de materia fresca**
    (`UNIDAD_DE_PRECIO_CONFIRMADA`: La Ponderosa, 10/11/2026). Los demás siguen con la planilla hasta elegirlo en
    ⚙ Configuración › Alimentación › «Precios de MixerOne» (`precios_mixerone`: `usd_tn`, `no`, o vacío = lo confirmado; la
    pantalla manda el campo solo si se cambió). Una cuenta que cargue pesos por kilo daría costos disparatados sin aviso.
  * **El de MixerOne manda y la planilla completa los que falten.** Excepción: una fila en «$/kg manual» (pesos puestos a
    propósito) gana siempre. Un 0 o un vacío en MixerOne es «sin precio».
  * Se pasan a pesos con el mismo dólar que la planilla; sin dólar no se usan, y se dice. Si MixerOne no contesta se sigue con
    la planilla, y se dice.
  * Entran por `app._precios_para_costear` (Eficiencia de conversión, Conversión histórica, Litros libres, rentabilidad de la
    Ficha Animal y el Tablero). **Un lugar nuevo que valorice comida tiene que usar esa función**; `_precios_del_tambo` (solo
    planilla y ⚙ Configuración) queda para el precio de la leche.

**El aviso de las dos tarjetas** (`alimentacion.avisos_de_plata`, sale también en el resumen por WhatsApp/Telegram/correo):
«No incluye N de M vacas: falta el precio de «X»» (desde el 1 %), «Con precios estimados: …», MixerOne que no contestó o dólar
que falta y, solo en Litros libres, «El precio de la leche es estimado».

**Medido el 07/12/2026 con la cuenta real** (solo lectura, 28 días al 06/12) y la planilla de la PC de desarrollo: 18 alimentos
con precio en MixerOne, 12 de ellos usados. **ALTA sigue en 94 % y sin costo**: el Silo Cebada no tiene precio en MixerOne ni en
la planilla; y siguen estimados (porque MixerOne no los tiene) Silo Pastura 4 25-26 (15 % de los kg), Grano Maiz Seco, Heno
pastura y Heno paja cebada Bolsa 1. Se arregla cargándolos en cualquiera de los dos lados, no en el código.

Pruebas: `tests/test_precios_del_mixer.py` (39). Pantallas vistas con la copia local y mixer y precios inventados. **Falta
actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador).

## Alimentación › eficiencia corregida por la energía de la leche: grasa, proteína y lactosa (06/12/2026)

Pedido del tambo (dom 06/12/2026, sobre la tarjeta «Índice de conversión de alimento» del Tablero): una conversión que cuente la
energía de la leche —grasa, proteína **y lactosa**— y no solo los sólidos. Es **un segundo índice al lado del de sólidos, que no se
tocó**: kg de **leche corregida por energía (LCE, «ECM» en inglés)** por kg de materia seca. Otra unidad (≈1,6 a 1,8 con la MS real,
contra ≈0,14 de sólidos): **no van en el mismo eje ni se comparan entre sí**.

**La cuenta** (`alimentacion.energia_leche_kj_kg` y `factor_lce`): `LCE = leche × (38,3·g + 24,2·p + 16,54·l + 20,7) / 3140`, con
grasa, proteína y lactosa en **g/kg** (3,8 % = 38). Es la ecuación de Sjaunja et al. (1990), tomada de las tablas de alimentación de
Luke (Finlandia); 3.140 kJ/kg = 0,7505 Mcal/kg (÷ 4.184). **No se usaron los coeficientes en Mcal del NRC 2001**: no se pudieron
verificar contra la fuente (la consulta del PDF falló) y un coeficiente de memoria no se pone. La fuente no dice con qué
composición de leche se define el 3.140: la LCE es relativa a esa referencia (`lce_referencia_kj_kg` en el resumen).

**La lactosa NO está medida en todos los tambos** (`MilkTest.Lactose`, 0 = no se midió; copias del 20/11/2026):
  * **La Ponderosa: 0 de ~14.500 controles** desde 11/2025 (0 de 1.836 vacas del último período). Hoy da SIEMPRE la ecuación sin lactosa.
  * **San José: ≈93 % de las vacas**, casi todas entre 4,8 y 5,3 % (mediana 5,01 %). Puede venir como monohidrato (sin verificar): si
    es así, el coeficiente de 16,54 kJ/g es de lactosa anhidra y la energía queda ≈ 1,3 % de más.
  * **La Martina**: sin controles en `MilkTest`.
Por eso se decide **por vaca**: con lactosa medida va la ecuación completa; sin ella, la **ecuación sin lactosa publicada**
(`38,3·g + 24,2·p + 783,2`; 783,2 = 16,54 × 46,1 + 20,7, o sea que supone 4,61 % de lactosa). **Nunca se inventa una lactosa por
vaca.** `pct_lactosa_medida` dice qué % de la leche es de vacas con lactosa medida; la pantalla lo avisa (chip rojo «Sin lactosa
medida» si es 0 %, ámbar si es parcial) y la tarjeta del Tablero lo dice en el detalle. Con 0 % la corrección **da otro peso a la
grasa y la proteína, pero no mide la lactosa del rodeo**; para que entre hay que cargarla en el control lechero de DelPro.

**Dónde se ve:**
  * **Tablero de Diagnóstico › «Eficiencia de alimento corregida por energía»** (`tablero.py`, clave `conversion_lce`, grupo Alimentación;
    sale del mismo cálculo de `/api/alimentacion/conversion`: `app._TARJETAS_ALIMENTACION`). **Viene SIN límites** (`verde`/`rojo` en
    `None`): no hay meta del tambo ni un número de referencia verificado para esta unidad, y un semáforo con límites inventados se
    lee como un diagnóstico (misma regla que los umbrales de retirada). Se ve el número sin color (`nivel: "sin_dato"`,
    `posicion: None`) hasta que el tambo carga los suyos en ⚙ Configuración › 🚦 Tablero. **`tablero.guardar` acepta límites vacíos
    SOLO en los indicadores cuyo valor de fábrica es `None`** y exige los dos o ninguno («cargá los dos límites (verde y rojo) o
    ninguno»); el formulario manda `null` si el campo está vacío (antes `Number('')` guardaba 0).
    **Desde el 08/12/2026 es el ÚNICO índice de conversión del Tablero** (pedido del tambo: «¿por qué me muestra índices? dejemos
    uno solo»): se sacaron las tarjetas de sólidos (`conversion`) y de leche por kg de MS (`conversion_leche`), que se siguen
    viendo en Alimentación › Eficiencia de conversión. Lo que el tambo tenía guardado de esas dos (límites, «incluir en el
    resumen») queda en el archivo sin efecto. Sin composición de la leche, la tarjeta dice dónde cargarla y da el valor en leche.
  * **Alimentación › Eficiencia de conversión**: tarjeta «Eficiencia corregida por energía», el aviso de cobertura de lactosa, un segundo
    gráfico por grupo (kg LCE/kg MS) y, en las tablas de grupos y de vacas, las columnas de lactosa, energía (Mcal/kg), kg LCE/día y
    LCE/MS. Los números de esa función pasaron a `fmtDec` (coma decimal; antes se mezclaba `0.131` con `1,77`).
  * **Alimentación › Conversión histórica**: por control lechero, el gráfico «leche corregida por energía por kg de MS» con la lactosa del
    control en el eje derecho (se corta donde no se midió: `spanGaps: false`), la tarjeta «Energía (LCE) por kg de MS» y las columnas
    `lactosa`/`kg_lce`/`conversion_lce`. `conversion_historica.sql_solidos_por_control` trae la lactosa (sin exigirla en el WHERE); un
    caché viejo sin esa columna sigue andando y usa la ecuación sin lactosa.
  * **Agente de IA** (`agente.py`, herramienta `alimentacion_conversion`): la descripción cuenta las dos medidas y que no se comparan.

**Es una medida de GRUPO, igual que la de sólidos** (la MS de cada vaca es la del corral, ver «Después: costo de alimentación…»): solo
cuentan los grupos de ordeñe con MS «confiable» (`MS_MIN_PLAUSIBLE` 10 a `MS_MAX_PLAUSIBLE` 35 kg).

**Medido con MS de MENTIRA** (23 kg por vaca y día: las copias locales no tienen proveedor de alimentación), así que sirve para la
forma de los números y no para su valor: La Ponderosa → sólidos/MS 0,131 y LCE/MS 1,77 (sin lactosa, factor LCE/leche ≈ 0,996);
San José → 0,115 y 1,57 (lactosa medida en el 93 % de la leche, factor ≈ 0,921). Con la MS real (MixerOne informa 1,80 kg de
leche por kg de MS) se espera entre 1,6 y 1,8. **Falta verlo en SERVER-DELPRO con la MS real.**

Pruebas: `tests/test_conversion_energia.py` (33: la ecuación, el grupo, la consulta de sólidos con lactosa, la historia y la tarjeta sin
límites) y `tests/test_datos_vencidos.py` (la tarjeta nueva se calcula con las otras de Alimentación y entra en las de media hora).
Deploy: cambian `.py` (reiniciar con `actualizar.bat` como Administrador, ver arriba) e `index.html`.

## Alimentación › grasa, proteína y lactosa: del control, de la usina o a mano, y nunca vacío (07/12/2026)

Pedido del tambo: sin control lechero tomar lo de la usina láctea o un valor cargado a mano, elegible en ⚙ Configuración, «pero que
nunca por faltar ese dato deje sin análisis del mixer». **Lo que pasaba:** un grupo sin ninguna vaca con control desaparecía entero
(con su materia seca, su costo y sus litros libres) y la pantalla decía que no tenía descargas (La Martina no tiene controles).

**Se elige en ⚙ Configuración › Alimentación** (`solidos_fuente`) y, si a la elegida le falta el dato, se usan las otras
(`composicion_leche.py`, puro): `control` → usina → mano; `usina` → control → mano; `manual` → control → usina. Se decide por vaca,
por grupo y por mes, y la composición (grasa, proteína y lactosa) sale ENTERA de una sola fuente.
  * **Control lechero**: medido en cada vaca. **Usina y a mano son el mismo valor para todas**: ahí los sólidos de cada vaca varían
    solo por sus litros.
  * **Usina = La Serenísima, la del tambo** (ver «La Serenísima de cada tambo», al final): a ningún tambo se le atribuye la leche
    de otro. Promedio de las entregas del período pesado por litros (si el período no tiene
    ninguna usa las que haya y lo dice); en la historia, mes por mes sin pasar un mes a otro. La página muestra solo el mes en curso y
    el anterior. Trae lactosa (columna 11), que cuenta como medida: **como La Ponderosa no carga lactosa en el control, con «usina» la
    corrección por energía pasa a tenerla**.
  * **A mano**: porcentajes (grasa 1,5 a 8; proteína 2 a 6; lactosa 3 a 6, opcional). Grasa y proteína van juntas y «Cargados a
    mano» exige las dos. La lactosa cargada a mano no cuenta como medida (`pct_lactosa_manual`).
  * **Sin ninguna** salen igual la materia seca, la leche, los kg de leche por kg de MS (`conversion_leche`), el costo y los litros
    libres; solo quedan en «—» los sólidos y la energía, y la pantalla y la tarjeta del Tablero dicen dónde cargarlos.
  * Se aplica **al leer** (las entregas se guardan con el cálculo; la fuente y lo cargado a mano no): un cambio se ve sin recalcular.

**Pantalla.** «Eficiencia de conversión» dice de dónde salió (texto y columna «Origen»), la historia agrega un punto por mes sin
control (con 4 días o más con datos) y la tarjeta del Tablero lo dice en el detalle. **Alimentación vuelve a pedir la pestaña que está
a la vista** al guardar la configuración, al volver desde el menú y al cambiar de tambo (antes quedaban los números de antes, o los
del otro tambo). Límite: si el pedido del tambo nuevo falla (p. ej. sin lotes mapeados), el error sale arriba y las tablas del tambo
anterior quedan debajo.

Pruebas: `tests/test_composicion_leche.py` (48, con el JavaScript real de la plantilla). Visto en una vista aislada con datos
inventados. **Falta actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador) y verlo con datos reales. Por lo
que sabe el usuario (07/12/2026), La Martina y San José no entregan a La Serenísima.

## Usuarios y niveles de acceso: ⚙ Configuración › 👥 Usuarios (04/12/2026)

Tres niveles: **Solo check-list** (rol `checklist`), **Operario** y **Administrador**. El panel es solo para admin
(`/api/usuarios`, `/api/usuarios/cambiar`, solo cuerpos JSON). El del check-list entra por `/checklist/` y ve un ingreso
propio («Check-list del tambo»). `usuarios.json` es de cada instalación: los del tambo se crean en SERVER-DELPRO.
`gestionar_usuarios.py` sigue andando para la consola.

  * **«Solo check-list» abre únicamente lo que está en `app._PANTALLAS_SOLO_CHECKLIST`** (nombres de funciones de ruta). Todo
    lo demás se niega solo (403 en `/api/*`, el resto vuelve a `/checklist/`): **una ruta nueva que tenga que usar ese nivel
    hay que sumarla ahí**. La Bitácora NO está incluida. `tests/test_usuarios.py` recorre todas las rutas y falla si cambia
    lo que ese nivel puede abrir. La ruta pública de voz de la pantalla táctil lo rechaza por el túnel.
  * **Dar de baja o cambiar la contraseña corta la sesión en el pedido siguiente** (campos `activo` y `sello`;
    `auth.revisar_sesion` en cada pedido, que además relee el nivel). Solo se revisan las sesiones permanentes, que son las
    que crea `/login`: los clientes internos (agente de IA, modo televisor, pruebas) NO deben poner `session.permanent`.
    Las sesiones abiertas antes de este cambio siguen valiendo mientras no se toque a ese usuario.
  * Desde la web no se borra a nadie (se da de baja y se puede reactivar), nadie se baja a sí mismo, siempre queda un
    administrador activo, la contraseña va de 8 a 128 y un `usuarios.json` dañado no se pisa.
  * **Celular compartido (04/12/2026): lo que quedó sin enviar es de quien lo llenó** (antes se anotaba a nombre de quien
    tuviera la sesión abierta cuando salía). Las tres colas sin señal (check-list, visitas a lugares y Bitácora) guardan
    `datos.autor`; el celular no manda lo de otra persona y avisa «Fulano tiene sin enviar en este celular…», y las tres rutas
    que reciben contestan **409** con `de_otro` si `autor` no es el de la sesión (una pantalla que quedó abierta). `autor`
    solo sirve para negar: el nombre que se anota es siempre el de la sesión. Lo guardado antes del cambio no lo trae y sale
    como siempre. **Una cola nueva tiene que hacer lo mismo** (`tests/test_cola_sin_senal.py`, `tests/test_usuarios.py`).
  * Límites: lo pendiente de un usuario dado de baja queda en el celular, ocupando lugar, hasta reactivarlo y entrar con él en
    ese mismo celular (no hay botón para descartarlo). Sin señal el celular muestra la última pantalla que vio, con ese nombre
    arriba: lo que se cargue ahí queda a ese nombre.
  * **Celular sin lugar (04/12/2026):** si la carga no entra en `localStorage`, `encolar` devuelve false en las tres pantallas:
    se avisa, lo cargado queda en pantalla y el botón sigue habilitado (antes el check-list y la Bitácora no decían nada y el
    botón quedaba trabado). Si lo que falla es la sesión (vencida o de otra persona), el aviso manda a entrar **en otra
    pestaña** y volver a tocar acá. Mientras haya algo sin guardar, los enlaces para entrar abren otra pestaña y salir de la
    pantalla pide confirmación (`sinLugar` + `beforeunload`). Límites: hay navegadores que abren esos enlaces en la misma
    pestaña (el integrado de la app de escritorio lo hace) y ahí solo queda la confirmación, que en iPhone no suele aparecer;
    no se sabe si la app instalada comparte la sesión con la otra pestaña; cada toque lleva un `offline_id` nuevo, así que si
    el servidor había guardado y se perdió la respuesta, queda dos veces.
  * Sin probar en un celular real.

## Tambos desde la pantalla y qué tambos ve cada usuario (10/12/2026)

Pedido del tambo: agregar, modificar y eliminar tambos desde ⚙ Configuración y dar acceso a cada uno a determinados usuarios.
Decisiones del usuario ese día: «eliminar» es dar de baja y se puede reactivar; hay un nivel **Superadministrador** (todos los
tambos) y el **Administrador** hace todo, pero solo en los suyos; los usuarios que ya existían siguen viendo todos. Los permisos
por sector quedan para más adelante. El combo de tambos es **uno solo, el de arriba**: se había repetido en Configuración y se
sacó el mismo día, porque quedaba de más. Después, el mismo día, se pidió además **borrar** tambos, para preparar las nuevas
instalaciones.

  * **⚙ Configuración › 🐄 Tambos**: lista, alta (solo superadministrador: nombre, rebaños, sala y conexión), rebaños de los
    agregados, baja y reactivación. Los de fábrica siguen declarados en `tambos.py`; los agregados y las bajas quedan en
    `tambos_registro.json` (fuera de git, de cada instalación). Un tambo agregado se conecta con lo cargado en su configuración
    (autenticación de Windows si no tiene usuario) y nace con `delpro` como sistema de alimentación, sin la cuenta de otro.
    Baja, principal y borrado están además al pie de ⚙ Configuración › ⚙ Configuración, para el tambo elegido arriba
    (`pintarBajaDelTambo`, las mismas rutas): cuando la baja o el borrado no se pueden, el botón queda a la vista,
    deshabilitado, y dice por qué.
  * **Borrar** (solo superadministrador, `/api/tambos/borrar`, `tambos_borrado.py`): saca el tambo de la instalación para
    siempre; hay que escribir su nombre. No es la baja: no se reactiva. Vale para los de fábrica y los agregados; el principal
    no se borra (antes se elige otro), así que siempre queda uno. DelPro no se toca. **Antes de sacar nada copia** su
    configuración, los usuarios que lo tenían y sus números de WhatsApp en `tambos_borrados.json` (fuera de git, de cada
    instalación). **Esa copia incluye las contraseñas guardadas del tambo**: si la instalación se le entrega a otro, se saca
    el archivo de la máquina. Lo que el tambo había cargado (bitácora, check-list, informes, fotos) queda en el disco bajo su
    id, que **no se vuelve a usar** (el nombre sí). Un usuario que solo tenía ese tambo queda sin ninguno, no pasa a ver todos.
  * **Un tambo borrado no cae en el principal** (`tambos.resolver` levanta; `tambos.borrado`): un pedido que lo nombre
    contesta 403 (una pantalla que quedó abierta no lee ni guarda en otro), sus envíos programados no salen y sus números de
    WhatsApp se sacan.
  * **Principal** (`tambos.principal()`; `tambos.DEFAULT_TAMBO` da siempre el actual): es La Ponderosa salvo que el
    superadministrador elija otro (activo y con la conexión cargada; `/api/tambos/principal`). Con él van las alertas, Vigilat,
    el Monitoreo IoT, la pantalla táctil y a dónde cae quien no nombra tambo. **No se mudan** el caudalímetro Milky ni el SQL
    libre por WhatsApp (siguen siendo de `PRINCIPAL_DE_FABRICA`) ni las cámaras de podal (`config_podal.PODAL_TAMBOS`).
  * **Elegir el tambo al ingresar**: el ingreso principal de la web tiene un campo «Tambo» junto al usuario y la contraseña,
    con el último elegido puesto (pedido del 10/12/2026; la primera versión lo preguntaba en un paso aparte). **El servidor no
    manda ningún nombre antes de la clave**: el campo lo arma el navegador con la lista que la aplicación dejó guardada en ESE
    equipo (`cargarTambos` → `lactia_mis_tambos`; el último, `delpro_ultimo_tambo`). La primera vez en un equipo no está, y
    quien tiene más de un tambo lo elige después de la clave (`/login/tambo`, `app.elegir_tambo`, no es una ruta pública). Lo
    elegido vale solo si es de ese usuario y está activo, y queda puesto en el selector de arriba (`data-ingreso`, vale una
    vez). En un equipo compartido la lista es la del último que entró. El ingreso del check-list y el de las tablets no tienen
    el campo. El check-list y la Bitácora del celular no tienen selector: abren el tambo por defecto de la sesión, salvo que
    la dirección traiga `?tambo=`.
  * **Baja**: no se borra nada. Un tambo dado de baja contesta 403 a todos, sus envíos programados no salen y la IA por WhatsApp
    lo ignora. El principal no se puede dar de baja, ni el único que le queda a un administrador.
  * **Usuarios**: en 👥 Usuarios cada uno tiene «Tambos» (todos o una lista). Un administrador con lista no puede dar ni darse
    tambos que no tiene, crear superadministradores ni cambiar a quien ve un tambo que él no; siempre queda un superadministrador
    activo. El superadministrador se guarda en `usuarios.json` como `admin` sin lista (la versión anterior lee el archivo igual)
    y un `admin` sin lista se lee como superadministrador.
  * **Dónde se hace cumplir** (en el servidor, no en el combo): `app._tambo_del_request` (sin `tambo` cae al de por defecto de la
    sesión, nunca a uno ajeno), `app._requerir_login` (corta cualquier pedido que nombre un tambo ajeno o borrado),
    `app._exigir_tambo_del_objeto` (fotos, lugares, bitácora y diagnósticos que se piden por número), y los clientes internos del
    agente de IA y del modo televisor, limitados a ese tambo. `tests/test_tambos_permisos.py` recorre las rutas con usuarios
    limitados.
  * **Lo que es de la instalación y no de un tambo** (`app._DE_LA_INSTALACION`: IoT, UPS, lavado, pantalla táctil, Vigilat,
    alertas, resumen del Tablero) lo usa quien tiene el tambo principal. El modo televisor es solo del superadministrador: su
    clave abre cualquier tambo.
  * **De dónde salen los datos** (IP, puerto, usuario, contraseña, base, caudalímetro, usina, La Serenísima, sistema de
    alimentación, MixerOne, SenseHub y planillas de toros y precios) lo cambia solo un superadministrador. También las metas
    de reproducción, que son una sola lista para todos los tambos.
  * **SQL libre de la IA**: a un usuario con lista de tambos (y a los números de WhatsApp de tambos que no son La Ponderosa)
    se le ofrece solo si la base de ese tambo no tiene rebaños de otros, porque lee la base entera.
  * **Límites**: las rutas públicas de la pantalla táctil siguen aceptando `?tambo=` sin sesión (estado de la sala y sensores,
    sin animales ni plata); el video de las cámaras no está separado por tambo; las planillas de precios y toros y los canales
    de alertas son de la instalación (un tambo sin planilla propia usa la de La Ponderosa).
  * `tests/test_tambos_borrado.py` cubre borrado y principal.
  * Probado con las copias locales en una vista aislada (el Dashboard de un tambo agregado que apunta a `DDM_LAMARTINA` es
    idéntico al de La Martina). **Falta actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador); al actualizar, los
    administradores de hoy quedan como superadministradores y el resto sigue viendo todos.

## Configuración › 🧠 IA: análisis con cámaras, encendidos por tambo (13/12/2026)

Pedido del tambo (sáb 12/12/2026, de noche): un sector de IA en ⚙ Configuración, con los análisis a habilitar, **en este orden: renguera,
detección de celo, detección de mastitis, score corporal y pesaje**. Se empezó por renguera. **Decisión de diseño («las dos
cosas, en dos piezas»):** el **motor de visión** (cámaras, detección, modelo, puntaje de cada pasada) vive en un equipo aparte del
tambo —una Jetson— y **en su propio proyecto, privado**; LactIA es el **panel de control** (qué análisis están encendidos en cada
tambo) y el **lugar donde se guardan los resultados** para cruzarlos con DelPro. **El video, las fotos, las direcciones y
contraseñas de las cámaras y los pesos del modelo NO van en este repositorio, que es público.** Sin el equipo conectado la función
queda inerte: nada de lo demás de LactIA depende de ella.

  * **Piezas**: `ia_analiticas.py` (qué análisis hay, cuáles están encendidos y con qué parámetros, y la clave del equipo; archivo
    `ia_config.json` con copia `ia_config.anterior.json`, escritura atómica), `ia_eventos.py` (el formato de lo que manda el equipo
    y la base `ia_eventos.db`, SQLite), las rutas `/api/ia/…` de `app.py` y `templates/_ia_config.html` (la pantalla, incluida
    desde `index.html` solo para administradores). **`ia_config.json` y `ia_eventos.db` son estado de cada instalación
    (en `.gitignore`).**
  * **El contrato con el equipo está en `docs/ia-equipo-de-vision.md`** (versión 1; es lo que se le pasa a quien programa la
    Jetson): `GET /api/ia/ingreso/<tambo>/config` cada 60 s (qué análisis hacer; cuenta como latido) y
    `POST /api/ia/ingreso/<tambo>` con los eventos (hasta 200 por pedido y 256 KB; `id` único por evento: mandar dos veces el
    mismo no duplica). **Se autoriza SOLO con la clave del tambo** (cabecera `X-Token`; `_requerir_login` deja pasar el prefijo
    `/api/ia/ingreso/` y la ruta decide). **Una clave por tambo; en el archivo queda solo su hash SHA-256**, la clave en claro se
    muestra **una sola vez** al generarla y generar otra deja sin efecto la anterior. Contesta **403 igual** para clave mala, sin
    clave, tambo desconocido, dado de baja o borrado (no se revela cuál), **429** tras varias claves malas desde la misma
    IP para ese tambo, 413 si es muy grande, 400 si el cuerpo no sirve y **503** si LactIA no puede leer su configuración (el equipo
    conserva lo último que supo: nunca «todo apagado» por un archivo dañado).
  * **Cada evento se valida solo**: uno inválido se rechaza y el resto entra; el último problema queda en la pantalla. `momento` no puede
    ser más de 10 min en el futuro ni de más de 90 días atrás; un análisis apagado o que todavía no está disponible se rechaza; una lista
    vacía es un latido. **Hoy solo está disponible la renguera**: celo, mastitis, score corporal y pesaje salen «Próximamente» y no se
    pueden encender (`ConfigError`: «todavía no está disponible»). Sumar uno = su entrada en `ia_analiticas.ANALITICAS`/`PARAMETROS`, su
    validador en `ia_eventos.VALIDADORES` y su cuenta; la pantalla se arma sola desde el catálogo (**el orden lo da la lista
    `catalogo`, no las claves de un objeto: `jsonify` las ordena alfabéticamente**).
  * **Renguera** (supuestos sin confirmar con quien arme el modelo): puntaje de **1 a 5** por pasada por la manga de salida, y una
    vaca queda «para revisar» si tiene **al menos N pasadas marcadas** (puntaje ≥ umbral y confianza ≥ mínima) **en los últimos D días**.
    Parámetros por tambo (de fábrica): puntaje desde el que se marca 3, pasadas mínimas 2, días 7, confianza mínima 60 %. Una sola pasada
    puede ser un mal paso: por eso se pide que se repita. **Las pasadas sin vaca identificada y las de confianza baja se guardan pero se
    cuentan aparte** (no entran a la lista de vacas) y la pantalla dice cuántas son. El número de vaca abre su ficha (`enlaceRP`).
  * **La pantalla** (⚙ Configuración › 🧠 IA, solo administradores, para el tambo que está elegido arriba): estado del equipo
    («Conectado» si habló en los últimos 5 min, último mensaje, equipo y modelo, último problema), las dos direcciones, generar la clave,
    una casilla por análisis con sus parámetros, **Guardar** y la lista de vacas para revisar (se refresca sola cada 30 s). Mientras se
    guarda, lo que se edite no se pierde: queda «sucio» y avisa que hay que guardar otra vez; un error de guardado deja lo escrito.
  * **Todo lo que llega del servidor entra escapado a un `innerHTML`** (`escHtml`): las pruebas lo comprueban dos veces
    (`tests/test_ia_js.py`): un revisor estático recorre cada `${…}` de la plantilla y exige `escHtml(...)` o una excepción justificada
    en `SIN_ESCAPAR`, y otra prueba mete un texto con una etiqueta y un manejador de eventos en cada campo que lee del servidor y revisa,
    con un parser HTML, que no aparezca ninguna etiqueta ni atributo nuevo. **Un `${…}` nuevo en la plantilla tiene que pasar por
    `escHtml` o sumarse a esa lista con su motivo.**
  * **Pruebas**: `tests/test_ia_analiticas.py`, `tests/test_ia_eventos.py`, `tests/test_ia_api.py` y `tests/test_ia_js.py` (esta
    corre el JavaScript real de la plantilla con **Node** sobre un DOM de mentira: sin `node` en el PATH se saltea). Se sumó
    `/api/ia/ingreso/` a las listas de rutas públicas de `test_tambos_permisos.py`, `test_rotativa_tablets.py` y `test_usuarios.py`.
    Además se vio en una vista aislada con las respuestas reales de las rutas, en tema oscuro, claro y ancho de celular.
  * **No está hecho**: el motor de visión en sí; que las vacas para revisar aparezcan en la ficha de la vaca, en Tareas o en las
    alertas; los agregados en la central y en la comparación entre tambos; una política de retención (la tabla de eventos crece sin
    límite); los otros cuatro análisis. **Sin probar con el equipo real.**
  * **Despliegue**: cambian `.py` (`actualizar.bat` como Administrador en SERVER-DELPRO). No hay variables de entorno ni dependencias
    nuevas. Después, en la pantalla, generar la clave del tambo y cargarla en el equipo (en un archivo de configuración suyo, fuera de git).

### 🎥 Jetson y cámaras (LactIA como panel de control del equipo) y el número de la vaca con DelPro (14/12/2026)

Pedido del tambo (dom 13/12/2026): poner la dirección de la Jetson en ⚙ Configuración y desde ahí configurarla a distancia (la Jetson, las
cámaras y los procesos a controlar, el primero la renguera), y resolver cómo saber de qué vaca es cada pasada contra DelPro. El protocolo y
el algoritmo están en `docs/ia-equipo-de-vision.md` (secciones «Control desde LactIA» y «Ponerle el número de la vaca»).

  * **La tarjeta «🎥 Jetson y cámaras»** (`templates/_ia_equipo.html`, incluida junto a `_ia_config.html`, solo administradores): dirección y
    puerto de la Jetson, «Probar conexión» (estado de la Jetson, reloj, cola, versión aplicada y si hay algo guardado sin aplicar), las
    cámaras (rol, protocolo, dirección, usuario, cuadros por segundo; probar, ver un cuadro, contraseña), y por análisis qué cámara mira,
    cómo se le pone el número a la vaca, las puertas de selección y la diferencia de hora. **Guardar** y **Aplicar** son dos pasos (lo
    guardado en LactIA no llega a la Jetson hasta aplicar, y «Aplicar» guarda primero si hay cambios; la pantalla dice cuándo hay algo pendiente). Piezas: `ia_equipo.py` (qué se
    guarda de la Jetson en `ia_config.json`, validaciones, firma, cliente HTTP y `limpiar_estado`) y las rutas `/api/ia/equipo…` de `app.py`.
  * **La contraseña de una cámara NO se guarda en LactIA**: se escribe en la pantalla, va una vez a la Jetson (`PUT …/clave`) y se borra del
    campo. **La firma de cada pedido a la Jetson** es HMAC-SHA256 con el hash de la clave del tambo (no hay otra clave); el vector de prueba
    es literal en `tests/test_ia_equipo.py` y en el motor: cambiar cómo se firma exige tocar los dos lados. **LactIA solo le habla a
    direcciones de la red del tambo** (10/8, 172.16/12, 192.168/16, 127/8), no sigue redirecciones ni usa proxies, y todo lo que cuenta la
    Jetson se vuelve a armar campo por campo (`limpiar_estado`) antes de mostrarse. Va en HTTP sin cifrar (integridad sí, secreto no).
  * **El número de la vaca** (`ia_identificacion.py`, ver su docstring): la cámara no sabe qué vaca es; DelPro guardó cada pasada por la
    puerta de selección (`CMSSortResultEvent`, solo La Ponderosa tiene esos datos) con su vaca y su hora, y el cruce de las dos listas por la
    hora le pone el número a cada pasada. **Solo lee la base de DelPro (SELECT por `db.run_query`, filtrando por rebaño): no se conecta a
    ningún equipo de DeLaval.** Un ordeño por vez (más de 20 min sin pasadas = otro); la diferencia de hora cámara−puerta se carga a mano
    o se calcula sola buscando el pico de coincidencias (**exige 60 pasadas por ordeño sola, 30 a mano, y que el pico destaque sobre el
    ruido**: con pocas, lo falso se parece a lo cierto); solo se pone el número si una lectura explica la pasada con **90 % de probabilidad
    o más**, y una lectura sirve a una sola pasada; si no está segura **no pone ninguno** (mejor sin identificar que a la vaca
    equivocada). **Nunca pisa un número que mandó el equipo.** Medido con lecturas reales y pasadas simuladas (`evaluar_identificacion.py`,
    no escribe nada): con 1,2 s de ruido, la gran mayoría de lo identificado es de la vaca correcta y cerca de la mitad de las pasadas
    queda con número; con una cámara real hay que volver a medir.
  * **Es «después de pasar», no en el momento**: la base de SERVER-DELPRO es un backup restaurado, no una base en vivo; las pasadas más
    nuevas que la copia esperan sin número y se identifican cuando la base se actualiza. **El tambo eligió este camino (lun 14/12/2026).**
    Para identificar en el momento hay dos caminos que no están hechos ni planeados: un lector RFID propio en la Jetson, o leer en vivo la
    puerta DSG5 de DeLaval, que **necesita permiso de DeLaval** (no hay documentación pública de cómo conectar a un tercero; no
    conectarse a ningún controlador sin preguntarles).
  * **Cómo se pide**: `POST /api/ia/identificacion` (admin; cuerpo `{analitica, dias (1 a 14, por defecto 7), rehacer, simular}`; 400/409/
    502/503) desde el bloque «Ponerle el número de vaca con DelPro» de cada análisis (botones «Probar sin guardar» e «Identificar
    ahora»; con cambios sin guardar esperan, porque se identifica con lo guardado), y **sola**: `app.iniciar_identificacion_ia()`
    (arranca `servidor.py`, nunca al importar `app`) repite cada 30 minutos con los últimos 2 días y solo trabaja si hay pasadas sin
    número o lecturas nuevas de DelPro; una identificación por vez por tambo y análisis (`EnMarchaError` → 409). Lo puesto queda marcado
    en `ia_eventos.db` (`animal_por='delpro'`, lectura, probabilidad y diferencia de hora) y se puede deshacer con «Rehacer».
  * **Pruebas**: `tests/test_ia_equipo.py`, `test_ia_equipo_api.py`, `test_ia_equipo_js.py` (el JavaScript real de la tarjeta con Node, contra las
    respuestas reales de las rutas y una Jetson de mentira; incluye una pasada de punta a punta con un servidor de LactIA de verdad),
    `test_ia_identificacion.py`, `test_ia_identificacion_api.py` y `test_ia_eventos.py`. **Un `${…}` nuevo de la tarjeta tiene que pasar por
    `escHtml` o sumarse a `SIN_ESCAPAR` de `tests/test_ia_equipo_js.py` con su motivo.** Los dos lados (LactIA y el motor) se prueban
    entre sí: el motor, que es otro proyecto y es privado, trae pruebas que importan `ia_equipo.py` y `ia_eventos.py` de este repositorio.
  * **Sin probar con la Jetson y las cámaras reales desde esta pantalla** (sí contra una Jetson de mentira y contra el motor real en
    esta PC). **No está hecho**: el lector propio, la lectura en vivo de la puerta, aplicar la identificación a los otros análisis, y mostrar
    «vacas para revisar» en la ficha de la vaca.
  * **Despliegue**: cambian `.py` e `index.html` (`actualizar.bat` como Administrador en SERVER-DELPRO). Después: en 🧠 IA generar la clave
    del tambo y pegarla en el `.env` de la Jetson (`LACTIA_CLAVE`); cargar la dirección de la Jetson, las cámaras (la contraseña de cada
    una la escribe el tambo en la pantalla) y a qué cámara mira la renguera. **Las direcciones de la Jetson y del servidor no se escriben en
    ningún archivo del repositorio** (son del tambo, no del código).

### Pesaje con balanza (15/12/2026, etapa 3)

El análisis `peso` ahora está disponible: la Jetson lee el indicador de una balanza en la puerta (por red; la marca todavía no está elegida), manda UN evento por vaca con
`valor` en kg (`ia_eventos._valor_peso`, 20 a 1500) y LactIA le pone el número con DelPro como a los demás. **Los pesos de la balanza con vaca identificada se suman solos
a los pesajes de la calibración por cámara** (`ia_peso.pesajes_de_balanza`; lo cargado a mano de la misma vaca y día manda; dos pesadas del mismo día se promedian). En 🎥 Jetson
el análisis `peso` no pide cámara (la dirección de la balanza va en el `.env` de la Jetson). Sin probar con balanza real.

### Decidir con el peso (15/12/2026, etapa 4)

`ia_decision.py`, tarjeta `_peso_decision.html`, ruta `GET /api/ia/peso/decision` (admin; `dias` 14 a 180, `perdida` y `lote` de 0,5 a 30 %). Compara el primer y el último pesaje REAL de cada vaca
(a mano + balanza, `ia_peso.pesajes_todos`; con 14 días o más entre los dos) y marca las que bajan, y por lote (el de hoy en DelPro) dice «baja / sube / estable» (con 5 vacas o más).
**Los umbrales (3 % por vaca, 2 % por lote) son un punto de partida, no una regla nutricional**: se ajustan en la tarjeta y se confirman con el nutricionista. Es una señal para mirar; LactIA no cambia ninguna ración.
No usa los kilos estimados por cámara. Sin probar con datos reales.

### Score corporal y peso por cámara (15/12/2026, etapas 1 y 2)

La Ponderosa, puerta DSG5, cámara IP común. **Etapa 1** (`ia_bcs.py`, tarjeta `_bcs_capturas.html`): la Jetson saca una foto por pasada (sin puntaje,
`valor` 0 = «sin puntaje») y LactIA la cruza con el puntaje de la cámara BCS de DelPro (`BcsDailyData`) para armar la planilla de entrenamiento; las fotos no viajan.
**Etapa 2** (`ia_peso.py`, tarjeta `_peso_camara.html`, rutas `/api/ia/peso/resumen` y `/api/ia/peso/pesajes`, admin): la Jetson anota en cada pasada el área de la
silueta (`datos.silueta_area`, fracción de la imagen). Dos modos que elige el tambo: **solo tendencia** (índice relativo por día y por lote, 100 = primer día; sin kilos) o
**calibrado** con pesajes reales que se cargan en la pantalla (`ia_pesajes.db`, en `.gitignore`; recta kg = a + b·área, válida con 30 pesajes que coincidan con fotos,
b > 0 y R² ≥ 0,5; si no alcanza, sigue la tendencia y lo dice). **Nunca es «el peso de la vaca»**: es el promedio de un día o de un lote (error por vaca 5 a 10 %).
El lote es el de hoy en DelPro (`AbstractGroup`). Los pesajes de DelPro (`AnimalWeightData`) están vacíos en La Ponderosa y `EventWeight` tiene 447 eventos cargados a mano,
por eso la referencia la carga el tambo. Un pesaje no se borra (el mismo día de la misma vaca lo corrige). Probado con datos inventados; sin cámara real.

## Dashboard personalizable: cada tambo elige qué ve (15/12/2026)

Pedido del tambo: el Dashboard con el formato nuevo, gráficos más modernos y que cada cliente elija qué datos de producción y
reproducción ve y con qué dibujo. «⚙ Personalizar» (en el Dashboard, que es solo para administradores) deja agregar, quitar y
ordenar, y elegir el dibujo, el ancho y (en algunos) el período; hay tres puntos de partida (de fábrica, Producción, Reproducción).

  * **Piezas**: `dashboard_config.py` (catálogo y lo elegido por tambo, en `dashboard_config.json`, fuera de git),
    `GET/POST /api/dashboard/config` y `templates/_dashboard.html` (incluida desde `index.html`; `window.dashboard`).
  * **No calcula nada nuevo**: cada tarjeta lee el endpoint de la pantalla de origen y se pide solo lo que está a la vista. Los
    indicadores del Tablero entran como tarjetas `tab:<clave>` sin tocar este código.
  * **Sumar una tarjeta** = su entrada en `CATALOGO` y su lector en `NUMEROS` o `GRAFICOS` de la plantilla (el dibujo es genérico);
    `tests/test_dashboard_js.py` falla si falta uno de los dos.
  * Preñez, concepción, servicio y abortos dejan afuera los dos últimos meses (todavía sin chequeos).
  * Sin nada guardado se ve lo de fábrica (lo mismo que mostraba antes). Guardar algo igual a lo de fábrica no deja copia.
  * **La parte de arriba también (28/12/2026).** La pantalla son cuatro bloques (`BLOQUES`): leche del último día, «Para resolver», leche
    por rodeo e indicadores. Se eligen cuáles, el orden, el ancho y, en «Para resolver», qué listas y cuántas vacas. Se guardan las listas
    OCULTAS, así una lista nueva aparece sola: sumarla a `LISTAS_DE_TAREAS` si no está en `tareas.TAREAS`. Los indicadores se mueven
    pero no se quitan como bloque. Un bloque de media pantalla sin compañero ocupa todo el ancho.
  * Una lista con `sin_datos` (renguera sin pasadas de las cámaras) no se muestra como falla de lectura.
  * **Visto solo con datos inventados**; falta con los de un tambo real y `actualizar.bat` en SERVER-DELPRO (cambian `.py`).

## Dashboard y Reporte semanal: contados como DelPro, solo el rebaño del tambo (27/12/2026)

Salió de comparar La Ponderosa contra el tablero de DelPro.

  * **Los kg salen de los ordeños** (`resumen.ORDENOS`: `SessionMilkYield` por su enlace a `AnimalDaily`), no de
    `AnimalDaily.TotalYield`, que viene recortado en algunas vacas (de 200 a 1.500 kg por día en La Ponderosa; en La Martina, nada).
    `kg_total` incluye lo sin identificar; el promedio es (total − sin identificar) / todas las vacas con leche.
  * **Las consultas del Dashboard son plantillas**: `resumen.consulta(plantilla, tambo)` pone el rebaño (de hoy, del día o del evento).
    Los otros rebaños de la base de La Ponderosa no se cuentan: serán tambos aparte cuando tengan su DelPro.
  * **Un evento es del rebaño donde estaba la vaca ese día** (`rebano.filtro_del_evento`). Lo usan el Reporte semanal y altas y bajas.
  * **Los machos no son novillas** (`resumen.ES_NOVILLA`): nunca tienen lactancia y contaban como tales. Van aparte (`machos`) y siguen en el total.
  * Sin cambiar: «Comparar tambos» y «Análisis de Producción» siguen con las vacas de total cerrado, así que sus kg dan
    menos que los del Dashboard.

## Ficha de la vaca: días en leche hasta hoy e inseminación de esta lactancia (28/12/2026)

Salió de comparar diez fichas contra DelPro. `ficha_animal.sql_dias_en_leche` cuenta desde el último parto hasta hoy; la seca y la que
salió del tambo quedan en su último registro diario. La usan la ficha y la ventana de la sala (`historial_animal.sql_quien_es`, donde
la seca va sin DEL). La última inseminación es solo la posterior al último parto; la novilla conserva la suya. **El último celo no se
cambió**: sigue mostrando el de la lactancia anterior. Prueba: `tests/test_ficha_lactancia_actual.py`.

## Tablero de Diagnóstico con el estilo del Dashboard (15/12/2026)

Pedido del tambo: misma gráfica y letras que el Dashboard, en azules del sistema. **El verde, el ámbar y el rojo quedan solo para
el estado** (etiqueta y barra): no teñir la tarjeta entera ni el número. Entre tres ejemplos el tambo eligió el **marco azul degradado con barra de avance** (se llena hacia el rojo). Solo cambió
`templates/index.html` (CSS `.tb-*` y la página `page-tablero`); los datos y los límites no cambian. Visto con datos inventados.

## Salud del rodeo › «Producción de leche» en gráficos (15/12/2026)

Pedido del tambo: la tabla por rodeo pasó a gráficos, con el listado debajo. Está en `templates/_prod_rodeo.html` (define
`window.pintarSaludProduccion`): una tarjeta por rodeo (tocarla deja solo ese en el gráfico), evolución por día con «Todo el
tambo» (ponderado por ordeños), semana contra semana y se elige leche o conductividad, 7/14/30 días y líneas o barras. **La
conductividad que sube va en rojo** (es señal de mastitis), al revés que la leche. `salud.resumen_por_rodeo` suma `serie` (los
mismos días que la tabla: sin los que están a medio cargar). Visto con datos inventados. Cambia `salud.py`: en SERVER-DELPRO
hace falta `actualizar.bat` como Administrador.

## Salud del rodeo › «Caídas de producción» (16/12/2026)

Pedido del tambo: en la pestaña de producción no interesa la producción general sino QUÉ VACAS CAYERON y qué tienen en
común. `caidas.py` (consulta y cuenta) + `templates/_caidas.html` + `GET /api/salud/caidas` (`dias` 1/3/7, `umbral` 5-60).
Cada vaca contra sí misma (últimos días completos contra los 7 anteriores), cruces por rodeo, DEL, lactancia, estado,
ordeños perdidos, conductividad, RCS, condición corporal, raza y padre. Los gráficos generales quedaron plegados abajo.

  * **SIN VERIFICAR contra SQL Server como consulta entera**, y por eso NO se calcula sola: botón «Calcular caídas». En la
    PC de desarrollo (sin memoria libre) sus partes `ordenos`, `ficha` y `tests` corrieron en menos de 1 s.
  * **PENDIENTE: diagnóstico y celo/inseminación.** Cruzar `DiagnosisTreatmentEvent` adentro de la consulta no terminó en
    9 minutos en SQL Express; hay que traer los eventos en una consulta aparte (filtrando primero por fecha).
  * No leer `AnimalDaily` para muchos días acá: 16 días tardaron 171 s. Los kg salen de sumar `SessionMilkYield`.

## Salud del rodeo › Resumen › «Mapa de problemas» (16/12/2026)

Pedido del tambo: la torta «Composición del rodeo» no servía; en su lugar, algo que cruce los problemas de TODAS las
pestañas. `problemas.py` (cuenta, sin leer la base) + `templates/_problemas.html` (SVG propio) +
`GET /api/salud/problemas`. Usa las MISMAS filas que «Caídas de producción» (`caidas.sql`), las curvas de score y las
dos fuentes de renguera. Cada vaca es un punto entre sus problemas (caída, ordeños perdidos, conductividad, RCS, score
fuera de curva, renguera, vacía con más de 150 DEL; el score bajo y el alto son dos problemas); «lo que se junta» compara cada par o trío con lo que daría la
casualidad. **El corte de 150 DEL es propio, no sale de DelPro.** Un problema sin datos se nombra, no se cuenta en cero.

  * **Dos vistas** (botón «Anillos / Puntos», se recuerda en el navegador): «Anillos» (01/01/2027, pedida por el tambo
    con una imagen, la de fábrica) y «Puntos», la primera, que se dejó. En «Anillos» el nivel es CUÁNTOS problemas junta
    la vaca (1, 2, 3, 4 o más), no qué tan graves son. La imagen traía 5-6 en el centro, pero en las copias locales de La
    Martina y La Ponderosa ninguna pasa de 4: el centro quedaba vacío. Cada vaca va una vez, en el sector de su problema
    menos común; las que no entran se cuentan en una burbuja «+N».
  * A la derecha, «Coincidencias» (combinaciones que existen, dentro de lo filtrado) y la lista. El número de cada
    coincidencia son las vacas que tienen AL MENOS esos problemas: el mismo que queda en la lista al tocarla.
  * No se arma solo (botón «Armar el mapa»). La consulta corrió el 01/01/2027 contra las dos copias locales (unos 3 s
    cada una); en SERVER-DELPRO, sin probar. Diagnóstico y celo no entran.

## Dónde quedamos (05/08/2026)

**Restaurar DDM en SERVER-DELPRO DEJA A LA APP SIN LEER LA BASE.** El backup
viene de la PC de DelPro del tambo (`DESKTOP-0QE9PNB`) y trae adentro SUS
usuarios de base: al pisar DDM, el usuario `delpro_lectura` que vivía dentro se
va con ella. El login sigue existiendo a nivel servidor —conecta a `master` sin
problema— pero DDM lo rechaza con el 4060, *"Cannot open database DDM requested
by the login"*. **Pasa en cada restore.** Se arregla en SERVER-DELPRO, con
SSMS por autenticación de Windows o `sqlcmd -E`, como Administrador:

    USE DDM;
    IF EXISTS (SELECT 1 FROM sys.database_principals WHERE name = 'delpro_lectura')
        ALTER USER delpro_lectura WITH LOGIN = delpro_lectura;   -- quedó huérfano
    ELSE
        CREATE USER delpro_lectura FOR LOGIN delpro_lectura;     -- se fue con el restore
    ALTER ROLE db_datareader ADD MEMBER delpro_lectura;

**Retiradas forzadas por rodeo y sesión: tabla nueva al final de Rendimiento
Sala, y calca a DelPro.** Ahí se descubrió que **el reporte de DelPro agrupa
por `BasicAnimal.[Group]`, el rodeo de HOY**, no por el rodeo del día. Detalle
y números abajo, en "Los DOS criterios de rodeo".

**Base local: sigue al 31/07.** El backup del 05/08 está extraído, concatenado
y verificado (`RESTORE VERIFYONLY` OK) en
`...\Documents\delaval\la ponderosa\05-08-26\DelPro_full.bak`, pero NO se
restauró: la producción ya se actualizó desde DelPro. Extraer siempre a una
carpeta propia por fecha, para no pisar los `.bak` partidos del backup
anterior.

## SenseHub / Allflex: dónde está el dato (06/08/2026)

Investigación previa a cruzar salud y celo del tambo de **Bernardo Etchevers
(Trenque Lauquen)** — OTRO tambo, otros animales, no La Ponderosa. Lo que hay
en `C:\Users\MAXI\Documents\delaval\bernardo\SenseHub Tools` es la aplicación
cliente, **no una base**: un Chromium empaquetado (CefSharp) más un servicio de
integración. Al 06/08 el backup del tambo todavía no estaba en esa carpeta.

**EL DATO VIVE EN EL CONTROLADOR**, un equipo en la red del tambo, no en la PC.
Es un servidor Java (**WildFly 10 / Undertow**, visto en las cabeceras HTTP) que
sirve la app web Angular (`/app/`), la API REST (`/rest/api/...`) y tiene su
base adentro, **sin exponer**. En la PC no queda nada: el caché del navegador no
tiene Local Storage ni IndexedDB y las cookies están vacías.

**NO HAY BASE A LA QUE CONECTARSE** como con DDM. Allflex no publica el motor ni
abre un puerto. La interfaz soportada es la API REST, y eso es "la base" para
nosotros. Tres niveles:

1. **Export de terceros, YA ANDANDO** (usuario `ThirdParty`, contraseña de
   fábrica — vale saberlo, cualquiera en esa red lo lee):

       GET /rest/api/thirdparty/export?exportDataType=healthIndex
       GET /rest/api/thirdparty/export?exportDataType=systemHeats

   El servicio los baja cada ~2 h y los escribe en `C:/DIRSA/SCR`
   (`healthindex.txt`, `heatdetect.txt`). Campos medidos:
   healthIndex → `cowNumber`, `healthIndex`; systemHeats → `cowNumber`,
   `peakHeatIndex`, `currentHeatIndex`, `breedingWindowStartDateTime` (epoch),
   `breedingWindowValue`.

   **LIMITACIÓN QUE DEFINE TODO: ese export trae SOLO LA LISTA DE ALERTA, no el
   rodeo.** Máximo 13-14 vacas por respuesta contra 686 collares. Sirve para
   "quién está marcado hoy", no para la serie de todo el rodeo.

2. **La API completa del web client** (requiere login, `/rest/api/v4/auth/login`).
   Las rutas salieron del caché del navegador:

       /rest/api/v3/server/sync?lastUpdateTime=<epoch>   <- sync incremental
       /rest/api/animals/{animalId}/details | /events | /graphs/{n}
       /rest/api/alerts/system | /alerts/farm | /dashboardkpis | /system/kpis
       /rest/api/v2/reports/{id} | /v5/reports | /v3/groups/{id} | /farm/reproduction

   `server/sync` es el mejor punto de integración: devuelve los cambios desde un
   timestamp, sin machacar el controlador.

**DOS CLAVES DE IDENTIDAD, no una.** `animalName` es el RP ("4116") y
`animalId` es el id interno de SenseHub (1320). El export de terceros usa
`cowNumber`, que **es el `animalName`**; los endpoints por animal piden el
`animalId`. Hay que mantener el mapa entre los dos.

**LAS BANDERAS DE SALUD NO ESTÁN EN EL EXPORT.** Son `isActivityAlert` e
`isRuminationAlert`, y viven en `/animals/{id}/details` (nivel 2). El esquema
por animal, tal cual cacheado:

    {"animalId":1320,"animalName":"4116","groupName":"Rodeo 1","groupId":5,
     "status":"Inseminated","isActivityAlert":true,"isRuminationAlert":false,...}
    {"lactationStatus":"Inseminated","dim":106,"lactationNumber":3,
     "breedingNumber":1,"pregnancyCheckResult":null,"breedingDate":1749697200}

Los grupos se llaman igual que en DelPro ("Rodeo 1", "Rodeo 3"), lo que ayuda a
conciliar — falta confirmarlo contra la base de ese tambo.

**Reconstruido de los logs** (rotan cada 100 MB; quedan ~3 semanas útiles), del
14/07 al 05/08/2026: 132 vacas distintas alertadas por salud, 218 por celo, 40
en las dos listas; índice de salud de las alertadas entre 28 y 86, mediana 80;
la 6695 con 15 días distintos de alerta.

**OJO CON LA IP: cambió.** El caché de julio 2025 muestra el controlador en
`192.168.0.19` y la configuración de hoy dice `192.168.0.11`.

## Check-list de control: la mini app del celular (05/08/2026)

Las dos planillas de papel del tambo (Control Diario, 11 puntos; Control
Semanal, 9) pasaron al teléfono. `checklist.py` + `templates/checklist.html`,
ruta `/checklist/`, instalable como PWA.

**Es la MISMA app Flask, no un servicio aparte.** Se ve como una app propia
—ícono, pantalla completa, el operario no ve la analítica— pero separarla de
verdad duplicaría login, usuarios, deploy, túnel y backup, y los datos tienen
que volver acá igual para cruzarlos con el ordeñe. El rol `operario` ya
existía en `auth.py`; la página de estadísticas es solo para `admin`.

**Se guarda en SQLite propio (`checklist.db`), NUNCA en DDM.** Además de que
DDM es de solo lectura, es la base de DeLaval: lo que se escriba ahí se pierde
en el próximo restore. Las fotos van al disco (`checklist_fotos/AAAA/MM/`), no
como blobs: hacen crecer la base y vuelven impracticable el backup.

**La plantilla se versiona y NO se edita en el lugar.** Al agregar o sacar una
tarea se crea una versión nueva; las corridas viejas siguen apuntando a lo que
se preguntó ese día. Si no, un "95% de cumplimiento" del mes pasado pasaría a
calcularse sobre preguntas que entonces no existían.

**Tres frecuencias, no dos.** Los 11 puntos diarios completos en cada ordeñe
son 33 checks por día: eso termina en tildar OK sin mirar. Quedaron 6 por
ordeñe, 5 diarios y 9 semanales, como punto de partida. **Se edita desde
⚙ Configuración → Check-list de control**, sin tocar código: ahí se agregan,
sacan, reordenan tareas y se les cambia la frecuencia, y cada guardado crea una
versión nueva.

**Cumplimiento y adherencia van SIEMPRE juntos.** El primero dice, de lo que se
cargó, cuánto dio OK; el segundo, cuántas de las cargas esperadas se hicieron.
Un 100% sobre el 40% de las sesiones no vale nada, y es el error clásico de
estos tableros: el número queda hermoso porque casi no se carga.

**El tiempo de resolución se mide POR DÍA, no por ordeñe.** Como el check se
llena en cada ordeñe, lo normal es que algo dé NO a la mañana y OK al mediodía:
cerrando la falla en el primer OK, TODO daba "resuelto en 0 días" y la medida
no servía (se probó, daba eso). Un día está mal si tuvo al menos un NO, los
días malos seguidos son UN problema, y se cierra el primer día posterior con
carga sin ningún NO. Un día sin cargar no corta la racha: no saber no es lo
mismo que estar bien. Contra: algo arreglado entre ordeñes figura como 1 día.

**Trampa de Flask que costó encontrar:** `_tambo_del_request()` hacía
`request.json` en TODO POST, y con un body multipart eso devuelve **415** sin
llegar al endpoint. Ahora mira el body solo si `request.is_json`. Se sigue
usando `.json` y no `get_json(silent=True)` a propósito: un JSON mal formado
tiene que fallar fuerte, no caer callado al tambo por defecto.

El service worker tiene scope `/checklist/`, **no la raíz**: con scope `/`
también interceptaría la app principal y un caché viejo ahí se ve exactamente
como "el deploy no subió". La plantilla no se cachea nunca.

**El enlace al manifest lleva `crossorigin="use-credentials"` (04/12/2026).** El
manifest pide sesión y el navegador, sin ese atributo, lo pide sin ella: recibía
la pantalla de ingreso y NO se podía instalar como app (comprobado con Chrome,
también en la Bitácora). Una pantalla instalable nueva tiene que hacer lo mismo
(`tests/test_app_instalable.py`). Falta probar la instalación en un celular real.

## Antes (01/08/2026)

**Rendimiento Sala tenía un error de fondo, ya corregido**: la consulta que
alimenta toda esa pantalla descartaba en silencio ~5% de los ordeños del día, y
además leía cuatro campos "parecidos" en vez de los correctos. Ahora la tabla
replica el reporte de DelPro con 162 de 162 campos exactos sobre tres días.
El detalle está abajo en "Rendimiento de ordeño: qué campo es cada cosa", y
conviene leerlo antes de tocar `rutina.py`: los errores no daban excepción, solo
números malos que parecían plausibles.

**Base local actualizada al 31/07/2026** (antes llegaba al 21/07). El backup
partido de DelPro viene en tres archivos que hay que concatenar (`copy /b`)
antes de restaurar; el `RESTORE` se corre conectado a `master`, no a `DDM`.

## Antes (27/07/2026)

**Alimentación quedó implementada**: conciliación de grupos y eficiencia de
conversión, más el gráfico de ITH reconectado. Detalle abajo en sus secciones.
Lo que sigue es el costo por vaca (IOFC), y está **bloqueado por dos precios
que no están en ningún sistema conectado**: los 70 ingredientes de Haasten
tienen `price: 0` y La Serenísima solo publica datos físicos, sin importes.
Los carga el tambo, no el código. Mientras tanto la conversión física ya
ordena el rodeo y el IOFC se va a apoyar en lo que calcula `alimentacion.py`.

**Dos cosas para arreglar en Haasten, no en el código.** El lote "Rodeo 4" no
recibe una descarga desde julio (120 cabezas) y "Enfermeria" las registra
incompletas (7,5 kg de MS por vaca, imposible). Por eso la conversión cubre el
89% del rodeo en ordeñe y no el 100%. La pantalla lo dice con nombre y motivo.

**CUIDADO CON DOS SESIONES A LA VEZ.** El 26/07 dos sesiones editaron `app.py`
e `index.html` en paralelo y se pisaron: una commiteó por error el trabajo de
ITH de la otra, la otra revirtió los dos archivos a un estado viejo —borrando
su propio endpoint y el trabajo ajeno— y dejó `clima.py` como código muerto.
Costó tres commits de arreglo. Si se trabaja en paralelo, que sea sobre
archivos distintos, y **nunca `git add` de un archivo entero**: mirar el diff
antes de commitear.

## Cómo quedó (26/07/2026)

**NUNCA hardcodear parámetros reproductivos.** Salen de DelPro
(`ReproductionSetting`) vía `parametros.valor(clave, tambo)`. Este tambo tiene
gestación 280, secado **50** (el defecto de DelPro es 60, y usarlo corría diez
días la fecha de secado de cada vaca), espera voluntaria **53** y ciclo 21.
Las constantes de módulo quedan solo como respaldo si falla la consulta.

**Hallazgo sin resolver, del lado del tambo:** las gestaciones reales promedian
**276,8 días** (1.532 partos) contra los 280 configurados. Son 3,2 días de
corrimiento en todas las fechas de parto y secado proyectadas. Se corrige
cambiando el parámetro en DelPro, no en el código. La pestaña "Análisis de
Gestación" lo muestra como advertencia.

## HASTA DÓNDE LLEGAN LOS DATOS (leer antes de cualquier análisis histórico)

**La producción arranca en DICIEMBRE 2025.** `AnimalDaily` con leche: 0 en
ago/sep/oct-2025, 1 en nov, 29.944 en dic. O sea que hay ~8 meses de datos de
leche, no más. Todo lo que cruce producción —conversión, IOFC, potencial por
animal, curvas de lactancia— no puede mirar más atrás de diciembre 2025.

**Marzo y abril tienen CERO inseminaciones y CERO celos, los dos años**
(2025 y 2026), mientras los chequeos y los partos siguen normales.
CONFIRMADO POR EL TAMBO: en ese período no se insemina. Es una parada de
servicio deliberada, no un hueco de carga.

Consecuencia para cualquier análisis de estacionalidad: el rodeo tiene un
patrón de servicio ESTACIONAL. La caída de servicios del verano es en parte
un plan, no una falla. Los meses de parada hay que excluirlos o marcarlos, y
no se puede comparar "servicios de verano contra servicios de invierno" como
si ambos fueran períodos de servicio pleno.

**Los eventos reproductivos de 2024 y principios de 2025 son de volumen
bajo** (~100-350 inseminaciones/mes contra 300-1.000 después de mayo-2025).
Puede ser rodeo más chico o carga parcial. NO comparar performance entre
2024-25 y 2025-26 sin resolver esto primero.

## Lo que sigue: ITH histórico cruzado con reproducción

Hipótesis del tambo, y los datos la respaldan: los baches de preñez del verano
son estrés calórico, no manejo. Falta cruzarlo y mostrarlo.

**La fuente ya está probada y funciona.** Open-Meteo, gratis, sin credenciales,
histórico horario desde 1940:

    https://archive-api.open-meteo.com/v1/archive
      ?latitude=-36.001618&longitude=-62.778799
      &start_date=...&end_date=...
      &hourly=temperature_2m,relative_humidity_2m
      &timezone=America%2FArgentina%2FBuenos_Aires

Devuelve las coordenadas exactas del tambo (elevación 92 m). El ITH se calcula
con la fórmula que ya está en `iot_monitoreo.calcular_ith()`. Lo que manda para
estrés es el **ITH MÁXIMO diario**, no el promedio.

Medido en enero 2026: **26 de 31 días con ITH máx ≥ 72** (estrés moderado), y
el 11 y 12 llegó a 80,4 y 81,7 (severo). En el mismo mes, la pestaña Tasa de
Preñez da 8% de preñadas y 27% de concepción, contra 27% y 47% en agosto.

**YA SE ANALIZÓ. La hipótesis simple NO se sostiene, y hay dos trampas en el
dato que hay que resolver antes de graficar nada.**

TRAMPA 1 — los últimos meses están censurados. Un servicio se chequea ~35 días
después, así que los servicios recientes todavía no tienen resultado. Medido:
jun-2026 da 11,4% de concepción y jul-2026 da 0,0%. NO ES REAL. El gráfico
tiene que EXCLUIR o marcar como incompletos los últimos ~2 meses; si no,
muestra un derrumbe inventado.

TRAMPA 2 — los dos veranos dan distinto con el mismo ITH:

    verano 2024-25 (dic/ene/feb):  51,1%  39,2%  43,1%   (436 servicios)
    verano 2025-26 (dic/ene/feb):  20,9%  30,4%  39,9%   (851 servicios)

Promediarlos hace que se cancelen: por eso un primer análisis por tramos de
ITH dio PLANO (36,3% sin estrés contra 36,7% con estrés severo, y el estrés
leve arriba de todo, que es absurdo — mide la estación, no el calor).

OJO: el verano 2024-25 tiene la MITAD de servicios, así que esa diferencia
puede ser carga incompleta y no performance (ver la sección de hasta dónde
llegan los datos). Y como la producción arranca en dic-2025, en la práctica
hay UN SOLO verano medible: con uno solo no se puede separar el calor de
cualquier otra cosa que haya pasado ese año.

LO QUE SÍ MUESTRA EL DATO, y es lo que le sirve al tambo: en verano se
DERRUMBAN LOS SERVICIOS, no la concepción.

    may-2026  ITH 61,0   429 servicios   48,5%
    dic-2025  ITH 76,4    67 servicios   20,9%

67 servicios contra 429. La tasa de preñez es servicios × concepción, así que
eso solo explica el 8% de preñadas de enero. Es una decisión de manejo.

**EL GRÁFICO QUE HAY QUE ARMAR** (por mes, no por ciclo): barras de servicios,
línea de % concepción, línea de ITH en eje derecho, los últimos 2 meses en
gris con la aclaración de que faltan chequeos, y las bandas de ITH marcadas.
Que se lea de un vistazo que el bache de verano es de servicios.

Se probaron cuatro ventanas de desfasaje (-40 a +7, -21 a 0, 0 a +7, -60 a
-21) y ninguna da señal limpia. NO insistir por ahí sin controlar por año.

Umbrales: >68 leve, >72 moderado, >80 severo. Usar el ITH MÁXIMO diario.

**Los parámetros de MilkMetric también tienen que ser editables** (hoy están
hardcodeados en la constante `MILKMETRIC` del template). No están en DDM, así
que van al mismo `parametros_reproductivos.json` por tambo, con el mecanismo
que ya existe. Ahí viven la latitud y longitud que alimentan lo de arriba.

## Después: costo de alimentación y potencial por animal

El objetivo es saber cuánto rinde cada vaca: ingreso por sólidos menos costo
de alimento (IOFC), eficiencia de conversión (kg de sólidos por kg de materia
seca) y potencial sin explotar (su pico contra el de su grupo y lactancia).

**EFICIENCIA DE CONVERSIÓN: HECHA** (`alimentacion.py`, pestaña "Eficiencia de
conversión"). Medido sobre las cuatro semanas al 21/07/2026:

    Rodeo 2   23,3 kg MS → 3,81 kg sólidos → 0,163
    Rodeo 3   22,3 kg MS → 3,14 kg sólidos → 0,141
    Rodeo 1   23,8 kg MS → 3,24 kg sólidos → 0,136  (frescas, DIM 23)
    Rodeo 5   25,0 kg MS → 2,87 kg sólidos → 0,114  ← come más y convierte peor
    tambo                                    0,140

**Es una medida de GRUPO, no de vaca**, y hay que repetirlo cada vez: sin
comederos individuales a todas las vacas del corral se les imputa la MISMA
materia seca, así que ordenar por conversión DENTRO de un grupo es ordenar por
kg de sólidos con otro nombre. Los sólidos sí son individuales y medidos (del
control lechero mensual: 1.506 vacas controladas en julio, 93% del rodeo).

**La materia seca hay que calcularla**, Haasten no la da: `kgHeads` del lote es
el objetivo configurado (24,3 constante), no lo entregado. Cada operación del
mixer tiene UNA receta (314 de 314) y las cargas traen el %MS por ingrediente,
así que `%MS de la receta × kg descargados` da la MS real. Las cargas y
descargas de una operación cierran dentro del 4% en los casos normales.

**El denominador sale de `AnimalDaily` por día, no de un conteo fijo.** En el
grupo de frescas pasaron 868 vacas distintas en 28 días teniendo ~400 a la vez:
con un conteo estático la MS por vaca da la mitad y parece que pasan hambre.

**Guarda de plausibilidad (`MS_MIN_PLAUSIBLE`, 10 kg).** El lote "Enfermeria"
(grupo Rodeo 9) tiene 3.142 kg registrados en cuatro semanas para 35 vacas —
7,5 kg de MS por vaca — y con eso la conversión daba **0,349**, el doble del
mejor rodeo y por encima de lo que permite la biología. Encabezaba el ranking
justamente por estar mal. Los grupos fuera de banda se muestran con el motivo
pero no entran al total ni al gráfico ni a la conversión por vaca.

**Dos hallazgos para el tambo, no del código:** las descargas de "Enfermeria"
no se están registrando completas, y **"Rodeo 4 - Baja" (120 cabezas) no tiene
NINGUNA descarga registrada** en el período pese a tener lote asignado.

**CONCILIACIÓN DE GRUPOS: HECHA** (pestaña "🌾 Alimentación"). Módulos:
`conciliacion.py` (dominio y mapeo guardado), `proveedores/haasten.py`.

**El diagnóstico anterior estaba MAL, y conviene saber por qué.** Decía que
Haasten tenía 4 lotes con 1.219 cabezas, que no tenía Rodeo 5 ni Rodeo 9, y
que faltaban ~400 vacas de un lado. Nada de eso era cierto: se había mirado
una pantalla filtrada. Contra la API, el mixer tiene **72 lotes (24 activos,
4.069 cabezas)**, incluido Rodeo 5. Los rodeos de ordeñe concilian bien:

    Haasten            DelPro              dif
    Rodeo 1  392       Rodeo 1        410   -18   ok
    Rodeo 2  347       Rodeo 2        325   +22   revisar
    Rodeo 3  358       Rodeo 3        354    +4   ok
    Rodeo 4  122       Rodeo 4-Baja   120    +2   ok
    Rodeo 5  359       Rodeo 5        347   +12   ok
    Enfermeria 39      Rodeo 9         65   -26   ← el "faltante"

La coincidencia 347 = 347 era casualidad: Haasten tiene Rodeo 2 con 347 Y
Rodeo 5 con 359, son lotes distintos. Los números NO están corridos.

**`associatedMilkerIndex` es el mapeo declarado por el propio tambo dentro de
Haasten**, y apunta al `AbstractGroup.Number` de DelPro. Está cargado en 8
lotes y es el criterio más fuerte de la pantalla — es lo que emparejó el lote
"Enfermeria" con el grupo "Rodeo 9", que por nombre no se encontraba nunca.
Cuando aparezca un proveedor que no lo tenga, se cae a coincidencia de nombre.

**NO se sugiere por cantidad de cabezas.** Se probó y es puro ruido: con 25
grupos y tolerancia ±10, "Chiquitas 2 LAP" (73) daba cuatro candidatos. Una
sugerencia así es una moneda al aire disfrazada de respuesta. Las cabezas se
muestran en el selector para comparar a ojo, pero elige el tambo.

Lo que queda por mapear a mano son los lotes de recría y vaquillonas
(Chiquitas 1-5, Servicio 1-2, Preñadas 1-5): 14 lotes sin grupo. Y hay
diferencias grandes para revisar del lado del tambo, no del código: Recria 1
(505 en Haasten contra 779 en DelPro), Preparto Vacas (94 contra 51).

**La base DDM está atrasada, y desparejo.** Al 26/07: ordeños al 22/07,
eventos al 25/07, bajas al 20/07. Y dos cosas medidas al armar la
conciliación: **`AnimalDaily` está completo solo hasta el 21/07** (el 22 trae
420 filas contra ~1.600 normales, y del 23 al 25 quedan restos de 20 a 40), y
**`AnimalDaily` solo cubre vacas en ordeñe** — para secas, recría y crianza no
hay ninguna fila. Por eso las cabezas por grupo salen de la membresía actual
(`BasicAnimal.[Group]`), no de `AnimalDaily`. El último cambio de grupo
registrado también es del 21/07: las cabezas de DelPro son de hace cinco días
y la pantalla lo dice. Haasten tiene datos de hoy. Al cruzar hay que comparar
SIEMPRE el mismo período, nunca "lo último de cada uno".

**Arquitectura** — el proveedor de alimentación es intercambiable (mañana
MixerOne, o DelPro si el tambo no tiene mixer):

    proveedores/__init__.py  la interfaz y qué proveedor usa cada tambo
    proveedores/haasten.py   implementación actual (haasten.io)
    conciliacion.py          el mapeo lote ↔ grupo (hecho)
    alimentacion.py          FALTA: consumo, MS, costo, conversión

El proveedor expone siempre `ingredientes()`, `lotes()`, `consumos(desde, hasta)`.

**Haasten es una API REST con JSON**, no un sitio para scrapear (credenciales
en `HASTEN_USUARIO` / `HASTEN_PASSWORD` — con UNA "a", aunque el sitio tenga
dos). `POST /api/login` con `{username, password}` devuelve `{token, user}`; el
token va en la cabecera `authorization` tal cual, sin "Bearer". **El login ya
trae todo lo de los lotes**: `user.devices[].lots`, `.sipnStock` (ingredientes)
y `.sipnConfiguration.lotCategories`. `GET /api/deviceData/get/unloads/{serie}`
y `.../loads/{serie}` con `minDate`/`maxDate` traen descargas por lote y cargas
por ingrediente. **`GET /api/device/all` se cuelga: no usarlo.** De los cinco
equipos de la cuenta, el único mixer es el SIP-N 202616012; los GAC son de
combustible y el DELPROSIPN no manda datos desde junio.

**Un lote que no recibe comida no es un lote.** De los 72 que declara el mixer,
48 son de relleno ("Corral 23" a "Corral 70", `kgHeads = 0`) y otros 14 tienen
ración configurada pero **no vieron un kg en cuatro meses** (Secas, Chiquitas
1-5, Servicio 1-2, Preñadas 1-5). **Quedan 10 lotes reales**: los cinco rodeos
de ordeñe, enfermería, secas, recría y los dos de preparto — que es lo que
tiene un tambo de verdad. Pedirle un grupo a los otros generaba catorce alertas
de algo que no es un problema, y catorce alertas falsas tapan las verdaderas.
El criterio es el dato, no una lista: se miran las descargas de los últimos 30
días (`CONCILIACION_DIAS_USO`). Los que no se usan van a una sección plegada,
no se ocultan. Un lote MAPEADO que dejó de recibir sigue a la vista: es
justamente el caso que hay que ver (le pasó a "Rodeo 4").

**Los 70 ingredientes siguen con `price: 0`** — el tambo no los cargó (se hace
desde "Editar ingrediente" en Haasten). El proveedor los traduce a `None`, no a
0: un cero se propaga como costo real y miente. Sin precios no hay costo, pero
la eficiencia de conversión SÍ se puede calcular: es una relación física.

**En DelPro no hay nada de alimentación**: de 7.025 lactancias, 0 tienen
consumo o costo cargado. Todo tiene que venir del proveedor externo.

**El costo por animal es un REPARTO, no una medición.** El TMR se entrega al
corral. Sin comederos individuales solo se puede repartir el costo del grupo,
ponderado por consumo estimado. Tiene que decirlo la pantalla, para que nadie
descarte una vaca creyendo que es un dato medido.

## San José (nuevo backup): dos bugs de "solo funciona con datos completos" (20/08/2026)

Al restaurar el backup nuevo de San José (convencional, sin cámara BCS) se
encontraron dos pantallas que se rompían enteras por faltar UNA tabla/forma
de columna — mismo patrón de fondo, dos causas distintas:

**Tablero de Diagnóstico → ORDEÑO daba "Error al leer Rendimiento Sala:
'ordenos'" en las 7 tarjetas de esa fila.** `/api/rutina/rendimiento` ya
tenía este bug arreglado (dispatch de `armar_identificacion` por sala, no
`rutina.armar_identificacion` fijo — las columnas de convencional son
`visitas`/`sin_duenio`, no `ordenos`/`desconocidos`), pero el Tablero de
Diagnóstico duplica esa lógica para su propio caché (lee las mismas consultas
crudas y las vuelve a analizar) y esa copia se quedó con la llamada vieja.
Arreglado en `app.py` (línea con `id_an = salas.de(tambo).armar_identificacion(...)`,
antes `rutina.armar_identificacion(...)` a secas). Como el error tumbaba TODO
el bloque `try`, hasta tarjetas sin relación con identificación (vacas por
puesto, litros/hora) quedaban en error — no eran 7 bugs, era 1.

**"Atención vacas EXPERIMENTAL" daba "esta sala no tiene los datos
necesarios".** `salud.sql_atencion_v2` pedía `BcsDailyData` (cámara BCS, add-on
de hardware — NO depende del tipo de sala, ver nota de `sql_bcs_vacas`) sin
condición, así que faltar esa UNA tabla tiraba `TablaNoDisponibleError` para
el índice ENTERO, aunque caída de leche y conductividad —lo que San José sí
tiene— estuvieran perfectas. Mismo critero que ya existía para las alarmas
propias de la rotativa (`con_alarmas_rotativa`): ahora `con_bcs` arma la
consulta con `CAST(NULL AS float)` en vez de la tabla cuando no está, y
`app.py::_tiene_bcs_de` decide eso chequeando `OBJECT_ID('BcsDailyData')` una
sola vez por proceso (se cachea para siempre, el esquema no cambia en
caliente). El motor de evidencia (`calcular_atencion_v2`) YA manejaba BCS
nulo por vaca sin cambios — con la tabla entera ausente, cada vaca simplemente
no aporta evidencia de ese sistema.

Verificado sin regresión: La Ponderosa (con BCS y con alarmas de rotativa)
sigue devolviendo la consulta completa igual que antes.

## BCS: curva objetivo por DEL en vez de un umbral parejo (17/08/2026)

`salud.BCS_BAJO`/`BCS_ALTO` (2,5 a 4,25 fijos, cualquier DEL) quedan
reemplazados por una curva objetivo por días desde el parto —lo que el propio
código ya avisaba como limitación conocida: *"no tenemos la curva objetivo
interna de DelPro"*. El usuario aportó una curva de referencia (imagen con
tres líneas: banda superior/objetivo/inferior contra DEL) y CONFIRMÓ los
valores leídos antes de tocar el código — no se inventó ni se leyó la imagen
a ojo sin chequear, por la misma razón que rige los umbrales de retirada: un
número equivocado acá no es un dato incompleto, es marcar como enferma a una
vaca sana o al revés.

**LA CURVA SALE DE DELPRO (08/12/2026, pedido del tambo: «leela de DelPro»).** Cada
raza apunta a un modelo (`BcsBreedModelMapping`) y el modelo trae, para algunos DEL
(`BcsLactationStageData.DSLC`), el objetivo, el mínimo y el máximo (`BcsBreedGoals`),
en la escala de score que el tambo tiene elegida (`salud.SQL_BCS_CURVAS`). Entre puntos
se interpola; antes del primero y después del último queda constante. **Cada vaca se
compara contra la curva de SU raza** (`salud.evaluar_bcs`); una raza sin curva usa la de
la más común de la lista, que es la que dibuja el gráfico. **Los límites pueden no ser
parejos** (el «modelo 3» de DelPro tiene más margen de un lado): por eso la pantalla
pinta mínimo y máximo, y solo escribe «± 0,25» si de verdad es el mismo margen en todo
DEL. Un cambio en DelPro se ve solo (misma caché de 10 minutos que el resto).

La de La Ponderosa (modelo 1, la de las Holstein; las 1.873 vacas en ordeñe de la copia
del vie 20/11/2026 son Holstein):

    DEL     objetivo
    ≤0      3,50   (preparto/seca)
    30      3,00
    100     2,75   (mínimo fisiológico, pico de producción)
    200     3,00
    300     3,25
    ≥350    3,50   (de vuelta al objetivo de seca)

**Esa misma queda en el código solo de respaldo** (`salud._OBJETIVO_BCS_PUNTOS`, margen
`salud.TOLERANCIA_BCS`), para una base sin esas tablas o sin curva cargada; la pantalla
lo dice. Mientras la curva se está leyendo la ruta contesta 202: no se compara contra la
de respaldo «mientras tanto». La Martina y San José no tienen estas tablas ni cámara.
Es la que el usuario había confirmado el 17/08/2026 mirando su gráfico (con 3,30 a los
300 días hasta el 08/12/2026, cuando eligió 3,25, el valor de DelPro). Medido en la copia
local: con la curva leída salen las mismas 776 de 1.873 fuera de rango que con la fija.

**El DEL de esta pantalla sale del último registro diario de cada vaca, tenga o no
leche válida** (`salud.sql_bcs_vacas`, sin `IsYieldValid = 1`, 08/12/2026). Pidiendo
leche válida, 9 recién paridas quedaban sin DEL (y sin comparar) y la 16471, parida
el mié 18/11/2026, figuraba con 458 DEL de la lactancia anterior. En la copia del
vie 20/11/2026, con ese arreglo y el de los 300 días: 776 de 1.873 fuera de rango
(antes 786). Pruebas: `tests/test_salud_bcs.py`.

`/api/salud/bcs_vacas` anota cada vaca con su `objetivo`/`banda_inf`/`banda_sup`/
`fuera_de_rango` (None si no tiene DEL — sin eso no hay con qué comparar) y devuelve
además la curva completa (49 puntos, cada 10 DEL), `fuente` (`delpro` o `lactia`),
la raza y el margen si es parejo (`tolerancia`).

**Consecuencia medida, no un bug**: con la banda vieja (1,75 puntos de ancho)
casi ninguna vaca caía fuera; con la nueva (±0,25, mucho más angosta) La
Ponderosa da **761 de 1.668 vacas fuera de rango (46%)**. Es lo esperable de
pasar a un criterio mucho más estricto — vale saberlo antes de mirarlo en
producción para no leerlo como que "de golpe la mitad del rodeo se enfermó".

Los controles manuales "Score mínimo/máximo" de la pantalla se sacaron (ya no
tienen sentido: el rango ahora es por vaca, no un número que se pueda escribir
una vez para todo el rodeo). El filtro por estado reproductivo se mantiene
igual que antes.

**Tolerancia propia de cada tambo, y por debajo / por arriba (01/01/2027, pedido del tambo).** Cambiar «Tolerancia ±» en
Condición corporal la GUARDA para ese tambo (`configuracion_tambo`, `bcs_tolerancia`, 0,05 a 1;
`POST /api/salud/bcs_tolerancia`, null = volver a DelPro); antes era solo para mirar. El objetivo sigue siendo el de la
curva de DelPro: se reemplazan los límites por objetivo ± eso. `salud.evaluar_bcs` es el único lugar que decide, y marca
`desvio` («abajo», «arriba» o None); de ahí leen la pestaña (dos listas), la tarjeta del Resumen y el Mapa de problemas, que
tiene dos problemas: `bcs_bajo` y `bcs_alto`. Se aplica al contestar: no vuelve a leer la base. No la usan «Caídas de
producción» (sus cortes de score, 2,75 y 3,25, son fijos) ni los índices de Atención (miran los puntos perdidos).

## Rediseño visual: modo oscuro fijo + pulido de tarjetas/tipografía (23/08/2026)

El usuario pidió "fuentes más modernas, fondos claros, letras azules y tonos
DeLaval" y armamos una muestra (Artifact) para probar la dirección. Al ir a
aplicarla encontramos que la PALETA **ya estaba hecha**:
`static/css/lactia-tokens.css` tiene una escala clara Y una oscura completas
(azul DeLaval real, `--lac-blue-500: #0072CE`), con `index.html` ya cableado
a esos tokens (`--accent: var(--lac-accent)`, etc.) — nunca se veía distinto
porque la app sigue `prefers-color-scheme` del sistema operativo. Lo que
NO estaba aplicado a la pantalla real era el PULIDO de `lactia-components.css`
(`.lac-card`, `.lac-metric`, tipografía con `--lac-font-display`): esa hoja
existe con un sistema de componentes más prolijo, pero `index.html` tiene su
propio CSS ad-hoc en paralelo (`.card`, `.tile`) que solo toma los *colores*
de los tokens, no la sombra/espaciado/tipografía de `.lac-*`.

**Primero se probó forzar modo claro** (`<html data-theme="light">`,
aprovechando el guard `:not([data-theme="light"])` que ya tiene
`lactia-tokens.css` en su `@media (prefers-color-scheme: dark)` — pensado
exactamente para esto). Verificado funcionando: con el navegador forzado a
`dark`, la app se quedaba en claro igual.

**El usuario vio la muestra en oscuro (así la renderizó su navegador) y
prefirió ESE look — pidió oscuro fijo, no claro.** Se revirtió a
`data-theme="dark"` (mismo mecanismo, en el otro sentido) y en cambio se
llevó el PULIDO de la muestra a las clases reales de `index.html`:
  - `.tile .label` / `.card h2`: mayúsculas con tracking, `--lac-font-display`.
  - `.tile .value`: `--lac-font-display`, `font-variant-numeric: tabular-nums`.
  - `.tile`/`.card`: `box-shadow` de elevación, radio de `--lac-radius-card`.
  - `body`: `font-family` pasa a `var(--lac-font-body)` en vez de un stack
    hardcodeado — mismo resultado visual hoy (no hay webfonts cargadas, ver
    abajo), pero ahora sale de un solo lugar.
  - `.card h2` se mantuvo en `var(--accent)` (azul) a propósito — el pedido
    original decía explícitamente "letras azules", no se debe perder en
    futuros ajustes de esta sección.

**Deliberado: NO se agregó `<link>` a Google Fonts para Archivo/Inter.**
`lactia-tokens.css` ya lo explica en su comentario: en un tambo con internet
intermitente, depender de una red para tipografía es un riesgo que no vale
la pena — los `--lac-font-*` ya declaran system-ui/Helvetica Neue/Arial como
fallback, que es lo que efectivamente se usa hoy. Si en algún momento se
quiere Archivo/Inter de verdad, la forma correcta es empaquetar los archivos
de fuente localmente (WOFF2 en `static/`), no un `<link>` a Google Fonts.

Si en algún momento se quiere un TOGGLE (que cada usuario elija en vez de
quedar fijo), la base ya está: solo faltaría un botón que cambie
`data-theme` entre `"light"`/`"dark"` y lo guarde en localStorage.

## Resumen del Tablero por WhatsApp/Telegram/Email (23/08/2026)

Pedido del usuario: además de las alertas puntuales que ya existían (temp.
caudalímetro, U.F.C., score de rutina, incidencias — cada una avisa UNA VEZ
por condición nueva), quería un resumen PERIÓDICO con indicadores elegibles
del Tablero de Diagnóstico.

**Diseño**: se reusa el registro de `tablero.py` (`INDICADORES`/`config_de`/
`guardar`) en vez de crear un sistema de configuración aparte — cada
indicador ya tenía `activo` (se ve en el tablero); se le sumó
`incluir_resumen` (va en el resumen), con el MISMO patrón de guardado/merge.
Ninguno viene tildado por defecto: el tambo elige qué mandar.

`tablero.texto_resumen(armado, nombre_tambo)` arma el mensaje a partir del
`armar()` que YA se calculaba para /api/tablero (no consulta nada por su
cuenta). Agrupa por `grupo` (Economía/Alimentación/Ordeño/Reproducción/
Sanidad/Instalación), con el mismo emoji de semáforo que el color CSS
(`bien`→🟢, `atencion`→🟠, `mal`→🔴, sin dato→⚪), y aclara "(dato viejo)"
cuando corresponde. Devuelve `None` si no hay nada tildado, para que el
llamador no mande un mensaje vacío.

`app.py::_revisar_resumen_tablero` se sumó a la MISMA lista de chequeos que
ya corre a las 8:00/20:00 (`_revisar_alertas_whatsapp`) — mismo horario, sin
agregar un segundo scheduler. A diferencia de `_avisar_si_nuevo` (una vez por
condición hasta que se resuelve), el resumen se manda SIEMPRE que el horario
toca y hay algo tildado, tenga o no algo fuera de rango — es un resumen, no
una alerta de umbral.

Botón "Probar resumen ahora" en ⚙ Configuración › Tablero
(`/api/tablero/config/probar_resumen`): guarda lo tildado en la tabla antes
de mandar (si no, probaría la config vieja) y lo manda ya mismo, mismo
criterio que "Probar envío" de Alertas.

**Lo vencido (05/12/2026).** Antes el Tablero solo calculaba lo que faltaba:
lo ya calculado quedaba fijo. Ahora `_valores_tablero` marca cada número que
pasó su plazo (`vencido` y `leido`; la tarjeta dice «⏳ última lectura») y
`_poner_al_dia` lo recalcula aparte, de a uno. La ventana de Rendimiento
Sala avanza cuando entran datos nuevos (`_ultimo_dia_datos`). Lo que falla
dos veces seguidas espera 10 minutos (`ESPERA_TRAS_FALLO_S`) antes de que
una pantalla lo vuelva a probar: el modo televisor pide el Tablero cada
30 s. El resumen de las horas fijas calcula ANTES de mandar lo que les falta
o se les venció a las tarjetas tildadas, aunque venga fallando; «Probar» no
espera y dice «dato viejo».

## Rutina de ordeño: "Vacas identificadas" siempre 100%, y curva de score (20/08/2026)

Reportado por el usuario con capturas reales: en "Rutina de ordeño" (sala
convencional, La Martina) el componente "Vacas identificadas" daba SIEMPRE
100% — con peso (0%) en el detalle, señal de que el usuario ya lo había
apagado a mano en algún momento por desconfiar del número. Mientras tanto,
otras pantallas con el MISMO criterio (`BasicAnimal.Number = 0`) daban un
número real y variable (96,91% con 150 sin identificar el 14/08).

**Investigación, no se tocó nada hasta entender la causa.** Se armó un script
de diagnóstico de solo lectura (`diagnostico_identificacion.py`, ya borrado)
para comparar `sql_rutina` contra `sql_identificacion` fila por fila. Contra
la copia local (`lamartina_local`, 11/08) el resultado fue: `sql_rutina` SÍ
trae los comodines correctamente (368 de 3141 filas, dentro del margen de
±6h que usa para cortar sesiones) — el JOIN/WHERE no tiene el bug. La causa
de fondo en la base de PRODUCCIÓN nunca se identificó (no se pudo correr el
diagnóstico ahí antes de resolver el síntoma por otra vía) — queda pendiente
si en algún momento vuelve a fallar.

**Solución adoptada: la sesión ya no calcula su propio % de identificación.**
En vez de seguir dependiendo del conteo por sesión de `sql_rutina` (el que
venía fallando en producción por una causa no confirmada), "Rutina de
ordeño"/"Evolución" ahora usan el % REAL DEL DÍA COMPLETO que da
`sql_identificacion` — la misma fuente que ya se sabía confiable — y lo
aplican a las tres sesiones del día por igual. `app.py::_identificacion_pct_de`
cachea esto por rango de fechas (mismo patrón `allow_stale` + refresco async
que el resto de la app: no bloquea la pantalla, la primera carga puede seguir
mostrando el número por sesión hasta que el caché de identificación
calienta).

**Actualización (20/08/2026): el mismo bug estaba en la rotativa, en OTRA
consulta.** En un principio esto se dejó limitado a sala convencional (la
rotativa "no reportó el problema"), pero el usuario lo encontró también en
La Ponderosa: `rutina.sql_rutina` (rotativa) TODAVÍA filtra
`m.IDTime IS NOT NULL` — el mismo filtro que ya se había sacado de
`sql_rendimiento` por descartar en silencio los ordeños sin identificar (ver
el docstring de esa función). Nunca se tocó en `sql_rutina` porque el
síntoma pasó desapercibido hasta que se lo comparó a propósito contra
"Identificación de ordeños" (97,65% real contra el 100% fijo de "Rutina de
ordeño", mismo día). `_identificacion_pct_de`/`_refresh_identificacion_async`
ahora aplican a las DOS salas — `salas/rotativa.py` pasa `identificacion_pct`
en vez de ignorarlo. Verificado en `ponderosa_local` (30/07): 100% → 97,7%
real → score 97.

El texto de "info" de la tarjeta ahora aclara las dos cosas: el % del día
completo (el que decide el score) y el % de esa sesión puntual (para saber
qué franja horaria mirar si hay que revisar antenas/collares).

**Curva de score, pedida explícitamente por el usuario**: el score YA NO es
1 a 1 con el % real. Interpolación lineal entre estos puntos
(`rutina._CREDITO_IDENTIFICACION_PUNTOS`):

    % identificado    score
    100               100
    90                85
    80                30
    0                 0

Entre 100-90% baja suave (una falla aislada no es grave); por debajo del 90%
se desploma a propósito — cruzar ese piso tiene que gritarlo el número, no
acompañar la caída despacio. Mismo estilo que `_credito_prep` (colocación
≤90s), no es un criterio nuevo en el código.

## Salud del rodeo: número viejo pegado en pantalla, y tope configurable (17/08/2026)

Reportado como "el análisis da igual en cada tambo" — investigado a fondo antes
de tocar nada, porque hay una diferencia enorme entre "está mal calculado" y
"la pantalla no se actualizó". Fue lo segundo, más un hallazgo real de datos:

**"Atención (clásico)" y "Atención (experimental)" mostrando 15 en los dos
tambos NO es sospechoso por sí solo.** `TOP_ATENCION = 15` es un TECHO de
pantalla — las dos listas siempre muestran como máximo 15, sea cual sea el
tambo, mientras haya 15 candidatas o más. Verificado con datos reales: son 15
vacas DISTINTAS en cada tambo (RP 752, 474, 824... en La Martina, ningún
número en común con La Ponderosa).

**RCS > 300.000 y Casos nuevos RCS SÍ daban un dato real, y era 0 en La
Martina — no "el mismo que Ponderosa".** `MilkTest` tiene CERO filas en
`DDM_LAMARTINA`: no hay ningún control lechero cargado para ese tambo en la
base restaurada. No es un bug de código, es que falta cargar esa planilla en
DelPro para este tambo.

**"Fuera de score (BCS)" y el índice experimental correctamente dicen "no
disponible"** en vez de inventar un número: `BcsDailyData` no existe en el
esquema de La Martina (no tiene cámara BCS instalada). El mecanismo de
`TablaNoDisponibleError` → `_errores_tabla` → `{"no_disponible": true}` ya
existe y funciona bien acá (se armó para otro caso, `sql_bcs_vacas`, y el
índice experimental lo reusa igual sin cambios).

**LO QUE SÍ ERA UN BUG DE VERDAD**: `cargarSalud()` no limpiaba las tarjetas
grandes (RCS, BCS, Atención) al cambiar de tambo — se quedaban con el último
número pintado hasta que la consulta nueva terminaba. Con una base lenta
(SQL Express, ver más abajo) eso puede tardar minutos, y en el medio la
pantalla se lee como "da lo mismo en los dos tambos" cuando en realidad son
los números viejos del tambo anterior, todavía sin refrescar. Se arregló
limpiando el grid de tarjetas y cada sección al entrar a la pantalla, cambiar
de tambo o tocar "Actualizar" — pero NO en el reintento automático de cada 8s,
para no hacer parpadear las secciones que ya cargaron bien mientras una sola
sección lenta todavía no terminó.

**Tope de "Atención" configurable por tambo** (⚙ Configuración → Salud del
rodeo → "Vacas a mostrar en Atención", 5-300, vacío = 15). `calcular_atencion`/
`calcular_atencion_v2` ya aceptaban un parámetro `top` desde que se escribieron
— no hizo falta tocar el cálculo ni el caché, que sigue guardando TODAS las
filas evaluadas: el recorte a "las peores N" pasa después de leer el caché, así
que cambiar el tope no dispara ningún recálculo de la base.

## Salud del rodeo: pestaña "Análisis de RCS" (06/10/2026)

"Salud del rodeo" tiene una pestaña por sección (`#salud-tabs`, mismo patrón
que `#rutina-tabs`; el mapa pestaña → tarjetas es `SALUD_TABS` en index.html):
Resumen (composición del rodeo), Atención vacas, Atención (experimental),
**Células somáticas (RCS)**, Condición corporal, Conductividad, Producción de
leche y Problemas podales.

**El Resumen son tarjetas, una por sección, con SU porcentaje, y cada una abre
la pestaña de esa sección** (`pintarSaludResumen`). Qué mide cada porcentaje:
atención (clásico y experimental) = vacas que entran en la lista / vacas
evaluadas; células somáticas = vacas con RCS > 300.000 en su último control;
condición corporal = vacas fuera de su rango para su DEL; conductividad =
ordeños con conductividad relativa > 115 del último día COMPLETO (se descarta un
último día a medio cargar, con el mismo criterio del 60% que usa la estadística
de producción); producción = variación del kg por ordeño del tambo contra el
día anterior (ponderada por ordeños de cada rodeo). **Problemas podales va con
la cantidad y no con un porcentaje**: la cámara solo lista las vacas con alerta
y no informa cuántas evaluó, así que cualquier % sería inventado.

**Sin colores de semáforo en esas tarjetas, a propósito**: ninguno de esos
porcentajes tiene un umbral confirmado por el tambo, y pintar verde/rojo un
número sin umbral es inventarlo (misma regla que los umbrales de retirada).
La barra solo muestra la proporción.

Para el porcentaje de atención, `/api/salud/atencion` y `/atencion_v2` ahora
devuelven además `evaluadas` y `con_alerta`: la lista que se muestra está
recortada al tope de pantalla (15 por defecto, ⚙ Configuración), y ese tope es
un techo, no una medida: el viejo indicador "15 vacas a revisar" era siempre 15.
OJO al leer el experimental en la copia local de desarrollo: dio 77%
(1.282 de 1.656) contra 11% del clásico; con los datos de esa copia (cortan el
30/07) no se pudo confirmar si es un artefacto de la foto o el comportamiento
real del índice. Mirarlo en producción antes de interpretarlo. (08/12/2026: con
la copia del 20/11 pasó lo mismo y la causa era el último día a medio cargar,
ver al final «Salud del rodeo: la fecha de referencia».)

Tres cosas que salen de tener las tarjetas en pestañas ocultas: (1) **un
gráfico que se dibuja con su tarjeta oculta queda de 0x0** (medido), así que
al cambiar de pestaña se le pide `resize()` a todos; (2) **las cámaras de
Problemas podales refrescan cada 4 s solo mientras se mira SU pestaña**, no
mientras se mira cualquier cosa de Salud; (3) los datos de todas las secciones
se siguen cargando juntos (los indicadores de arriba los necesitan), solo cambia
qué se ve.

La pestaña de **Células somáticas** junta el último control por rodeo, las
vacas con RCS > 300.000 y el **Análisis de RCS**: el RCS de los controles
lecheros en el tiempo, por rodeo, con rango de fechas elegible y comparación
contra otro período (el anterior de igual duración, otro rango, o ninguno).

**EL RODEO ES EL DEL DÍA DEL CONTROL, no el de hoy.** Medido en La Ponderosa:
los 10.840 controles tienen su `AnimalDaily` enlazado, y **solo el 20% de las
vacas sigue hoy en el rodeo donde estaba cuando se controló**. Agrupar por
`BasicAnimal.[Group]` —lo correcto para "último control", que mira el estado de
hoy— movería el 80% de las muestras a un rodeo equivocado y haría pasar un
cambio de rodeo por un cambio de RCS. El rodeo del día sale de
`MilkTest → AnimalHistoricalData.AnimalDaily → AnimalDaily.AnimalGroup`
(`salud.sql_rcs_historico`). Es el mismo criterio de "rodeo del día" ya
documentado para la rutina de ordeño.

**El backend manda agregados, no promedios**: un renglón por (control, rodeo)
con cantidad de vacas y SUMA de RCS. El frontend promedia cualquier rango
sumando (promedio de un período = suma/cantidad, no promedio de promedios), así
que cambiar fechas o comparar no vuelve a la base. Una sola consulta cacheada
(36 meses, ~45 renglones).

**FORCE ORDER no es decorativo.** La primera versión (joins directos) tardó
159 s en SQL Express: el optimizador cruzaba la subconsulta de rodeos —que
cuenta animales— contra los 10.840 controles. Agregando primero en una CTE
(0,3 s por sí sola) y forzando el orden, baja a 0,6 s en frío liviano; bajo
carga del propio warmup de la app midió 47 s. Sigue siendo el patrón de
caché asíncrono (202 y reintento), como el resto de Salud.

Dos cosas de lectura, deliberadas: en el gráfico **no se dibuja el promedio de
un rodeo en un control con menos de 10 vacas** (con 1-2 vacas "el promedio" es
esa vaca: Rodeo 5 dio 495.000 y 5.000 en controles seguidos y estiraba el eje;
la tabla sí las suma y lo avisa en la leyenda), y en la tabla un período con
menos de 30 muestras lleva ⚠. Los datos de RCS arrancan en noviembre de 2025
(un control por mes), así que el "período anterior" por defecto cae en parte
vacío si se mira hacia atrás de eso.

### Análisis de RCS: lactancia, DEL y dinámica entre controles (06/10/2026)

**Agrupar por lactancia o por días en leche, y la matriz rodeo × lactancia.**
Es el cruce que más cambia la lectura: el RCS sube con la edad de la vaca y con
los DEL, y los rodeos de este tambo se arman justamente por eso. Medido en la
copia local (7.000 muestras, 6 controles): **0-30 DEL da 229.887 y 18,9% de
vacas altas, contra 97.496 y 6,7% en 201-305 DEL**; Rodeo 1 en 1ª lactancia da
210.498 contra 112.341 en 2ª. Un rodeo que "se ve peor" muchas veces solo tiene
más vacas frescas o de fin de lactancia. `sql_rcs_historico` ahora devuelve un
renglón por (control, rodeo del día, lactancia 1/2/3+, tramo de DEL); los
tramos son 0-30, 31-100, 101-200, 201-305 y más de 305 (`salud.BANDAS_DEL`).
Todo sigue siendo sumable: cambiar la agrupación no vuelve a la base.

**Dinámica entre controles consecutivos (`salud.sql_rcs_dinamica`).** Cada vaca
contra SU control anterior, con el mismo 300.000: sana→alta es infección nueva,
alta→sana curación, alta→alta crónica. Dos situaciones que NO se mezclan:
`intra` (misma lactancia, ~31 días entre controles) y `seco` (la lactancia
subió: pasó por el seco y parió, ~86 días). Medido en la copia local:

    intra   infecciones nuevas 7,0% por control (527 de 7.540 sanas)
            curación 70% (544 de 777 altas)  ·  crónicas 233
    seco    curación durante el seco 80% (44 de 55 altas)
            infecciones nuevas al parir 13,5% (63 de 468 sanas)

Los pares `intra` con más de 60 días entre sí se descartan
(`MAX_GAP_INTRA_DIAS`): se salteó un control y un mes sin medir se leería como
curación. El rodeo es el del control ACTUAL. Las tasas de un período salen de
SUMAR los pares de sus controles, no de promediar tasas.

Reglas de lectura, deliberadas: una tasa lleva ⚠ si su base (el denominador)
tiene menos de 30 vacas; **no se muestra "cambio" si alguno de los dos lados
tiene menos de 30** (con 2 vacas, 0% contra 13% no es un cambio, es ruido); y
solo se colorea un cambio de al menos 1 punto Y 10% relativo, porque estas tasas
son más ruidosas que un promedio. En el gráfico no se dibujan puntos con menos
de 10 vacas en la base. Para infecciones nuevas y crónicas "mejor" es bajar;
para curación, subir.

### Análisis de RCS: cruce con producción de leche (06/10/2026)

Sección "RCS y producción de leche" en la misma pestaña: cuánta leche cuesta el
RCS alto. **La producción es `MilkTest.Yield`** (kg/día del día del control):
está en el 99,7% de los controles, contra el 67% de `AnimalDaily.TotalYield`
válido, y promedia 40,5 kg. No hay precio: el valor de la leche y la
bonificación por calidad (La Serenísima) no están en ningún sistema conectado,
los carga el tambo.

Dos miradas, y conviene leer las dos (no tienen por qué dar lo mismo):
- **Entre vacas** (`rcspAnalizar`): cada vaca contra el promedio de vacas SANAS
  de su mismo rodeo, lactancia y tramo de DEL. Medido en la copia local:
  producción −2,4 kg/día en 101-200.000, −3,4 en 301-500.000 y −4,7 en más de
  1.000.000; las vacas con RCS > 300.000 (10,2%) producen ~3,8 kg/día menos
  (−9,9%), unos 454 kg/día en el tambo. Es una asociación: una vaca que ya venía
  produciendo menos por otra razón también tiende a tener más RCS.
- **Dentro de la misma vaca** (`rcspEfectoDentro`, usa `dkg`/`n_dkg` de
  `sql_rcs_dinamica`): cuánto cambia su producción entre controles consecutivos
  cuando pasa de sana a alta, contra las que siguen sanas, **estandarizado por
  tramo de DEL**. Una infección nueva cuesta ~2,8 kg/día (368 casos). Sin
  estandarizar por DEL se subestima: las infecciones nuevas se juntan en las
  frescas, que todavía están subiendo su producción. Es la mejor estimación de
  lo que cuesta una infección; la de arriba, de cuánta leche falta hoy.

**La referencia tiene que ser del MISMO RODEO** (medido): la primera versión
comparaba contra las vacas sanas de todo el tambo y "Rodeo 4 - Baja" salía
perdiendo 15 kg por vaca alta, porque es un rodeo que se arma por baja
producción y el RCS no tenía nada que ver. Con la referencia por (rodeo,
lactancia, DEL) da 2 kg. Si en una celda hay menos de 10 vacas sanas
(`RCSP_MIN_REF`) se cae al promedio del tambo para esa lactancia y DEL. El
usuario elige si "sana" es RCS ≤ 100.000 o ≤ 200.000 (por defecto 200.000, el
más conservador: con 100.000 la pérdida estimada sube de 454 a 525 kg/día). La
pérdida por rodeo se divide por los controles del PERÍODO, no por los que tuvo
ese rodeo, para que la suma de los rodeos dé la del tambo (verificado: 454 y 454).

OJO al agregar SQL con `{{` o `{%` dentro de un template literal de JS en
`index.html`: Jinja lo lee como sintaxis propia y la página entera devuelve
500 (`${{a: 1}[k]}` rompió el render). Poner un espacio o usar un ternario.

## Caudalímetro de la rotativa: de scraping de CICLA a la API de Milky (07/11/2026)

`cicla.py` leía el caudalímetro (equipo `CER_001`, cliente 21) scrapeando el sitio viejo
`cicla.sisclac.com`. **Ese sitio dejó de servir el informe**: el login pasa pero la página de
cargas no se puede leer ("¿sesión vencida?"). Controllac compartió la API de Milky
(`https://milky.controllac.com.ar`, documento "APIs compartidas v1.1": login POST con token de 8 h,
consultas GET con `Authorization: Bearer`, paginadas) y `obtener_cargas` ahora la usa, con el
**mismo formato de salida**, así que `app.py` solo cambió de dónde saca las credenciales
(`cicla.credenciales()`). El código del sitio viejo quedó como `obtener_cargas_sitio_viejo`, sin usar.

**Credenciales: `MILKY_USUARIO` / `MILKY_PASSWORD`, en CADA instalación** (PC de desarrollo y
SERVER-DELPRO) con `setx`. **Se leen del REGISTRO de Windows cuando el proceso no las tiene**
(`cicla._variable`: entorno del proceso, después `HKCU\Environment`, después `HKLM`), en cada
consulta, así que no hace falta reiniciar. Esto salió de un problema real: `setx` guarda en el
registro pero no cambia los procesos ya creados ni los que lanza una ventana/tarea anterior al
`setx`, y el servidor de SERVER-DELPRO arrancó sin verlas aunque estaban bien guardadas (la tarjeta
decía "faltan las variables"); hubo que matarlo y relanzarlo copiándolas a mano. **Solo cubre las
MILKY_\***: `LASER_*`, `TWILIO_*`, `HASTEN_*`, `ANTHROPIC_API_KEY` y el resto siguen leyéndose del
entorno del proceso y siguen necesitando reinicio. Si el servidor corre con OTRO usuario de Windows
que el del `setx`, el registro de ese usuario no las tiene: usar `setx /M`. NO se reusan `CICLA_USUARIO/CICLA_PASSWORD`: la
primera prueba mandó esas a Milky por error de configuración y dio 401; son del sitio viejo y no
corresponde enviárselas a otro servidor. Se recorren TODAS las páginas (ya no existe el aviso de
"incompleto" del sitio viejo), se deduplica por `Id` (una carga nueva a mitad de la paginación
corre las páginas) y se descartan las anuladas.

**Qué campo es cada cosa, medido sobre 126 cargas reales (17/10 al 07/11/2026):**
  * `lts_cicla` = `LitrosTotal`; `LitrosFact` es IGUAL en las 126 (dicen lo mismo).
  * `nro_cliente` = `Tambo`, con los mismos códigos de siempre: 5003 y 4613 a La Serenísima
    (~23.500 L por carga), 23 a la guachera (~660 L). `DESTINOS` no cambió.
  * `temperatura` = `TempPromedio`. El **pH ya no existe** (la API no lo trae).
  * Una carga cuenta en el día en que EMPEZÓ (`FechaIni`, que es lo que filtra la API). Dura de
    minutos a ~4,5 h (mediana 2 h 13 min).

**`lts_declarados` = `LitrosEstimados` es un SUPUESTO SIN VERIFICAR.** Lo eligió el usuario
cuando no se pudo comparar una misma carga con el sitio viejo. Son números redondos (25.000 /
26.000 / 27.000, o 500 en la guachera): lo que se estima al cargar. Medido, contra eso las
cargas de camión dan mediana −7% y **47 de 65 salen con "alerta de diferencia" (umbral 3%)**; las
de guachera dan +30% y 64 de 65. Si "declarados" era otra cosa, la tarjeta "Entregas de leche
(CICLA)" muestra alertas que no significan nada. **No afecta la comparación contra La Serenísima**
(`/api/entregas/comparar` usa solo `lts_cicla`).

**La alerta de temperatura de las 8:00/20:00 cuenta SOLO las cargas de venta** (`es_venta`). De 50
cargas sobre 5 °C, 49 eran de guachera (mediana 6,6 °C, la leche de los terneros) y solo 1 de las
65 que se venden: contándolas todas, el aviso sonaba todos los días por leche que no llega al
comprador. **La tarjeta "Entregas de leche (CICLA)" sigue contando TODAS** en sus "Alertas de
temperatura (>4°C)" y en el listado de cargas fuera de rango (muestra el registro completo del
caudalímetro); allí la guachera sigue apareciendo.

**"Caudalímetro vs. Comprador" tiene sus propias fechas y un botón "Recalcular"** (07/11/2026).
Estaba fija en "los últimos 7 días": al cambiar el período en la tarjeta de CICLA la comparación
quedaba en el anterior y no había forma de recalcularla. Ahora arranca con el rango de CICLA (o la
última semana), "Aplicar" en CICLA le pasa el período y, si ya se había calculado, la recalcula sola;
si todavía no, sigue esperando su "Calcular" a pedido. El servidor ya aceptaba `desde`/`hasta`.

## Agente de IA: gráficos, tablas e informes (07/11/2026)

El chat "💬 Preguntale a LactIA" (`agente.py`) ahora puede dibujar y armar informes.
Hay un selector **Automático / Gráfico / Informe / Tabla** al lado del cuadro de texto
(`formato` en el body de `/api/agente/preguntar`). **Antes del cambio, las únicas consultas
con gráfico eran las de "Preguntar con IA" (SQL libre), que está BLOQUEADA en bases de
producción** (`tambos.es_produccion`); el agente, que sí corre en producción, contestaba solo
texto. Por WhatsApp no cambia nada: ahí no se ofrece `graficar` ni se aplica el formato.

**`graficar` es una herramienta de PRESENTACIÓN: no consulta nada.** El modelo la usa con
datos que YA le devolvieron las otras herramientas, así que no abre ninguna vía nueva a la
base (las tres capas de solo-lectura de la sección de abajo siguen igual). El servidor la
valida (tipo `line`/`bar`/`pie`, hasta 60 puntos y 6 series, un valor por etiqueta) y dos
reglas que salen de corridas reales con el modelo, no de suponer:
  * **Cada valor se busca entre los números que de verdad devolvieron las herramientas de
    ESA pregunta** (`_esta_entre`, tolerancia de redondeo). Si alguno no está, el gráfico sale
    con un aviso naranja "no figuran tal cual en los datos consultados". No prueba que el
    valor esté mal —un promedio calculado por el modelo también queda marcado—, pero obliga a
    decirlo. Un gráfico marcado que el texto ya no menciona (el modelo lo corrigió con otra
    llamada) se descarta (`_graficos_finales`).
  * **Series con escalas muy distintas (más de 20 veces) en un mismo eje se rechazan.** El
    modelo puso "RCS promedio (cél/ml)" de 92.312 a 157.743 junto a "% de vacas altas" de 6,9 a
    12,3: la segunda quedaba como una línea pegada al cero. Es una instrucción de un gráfico por
    unidad Y además un control en el servidor, porque la instrucción sola no alcanzó.

**El modelo escribió marcadores `[[g1]]` sin llamar nunca a `graficar`** (medido, formato
Informe). Los gráficos se ubican en el texto con esos marcadores en una línea sola. Ahora, si el
usuario eligió Gráfico o Informe y no hay ninguno, se le reclama UNA vez que los arme
(`exigio_graficos`) y los marcadores huérfanos se eliminan del texto. Con "Automático" no se
exige nada: una pregunta de un dato suelto no necesita gráfico.

**Informe = documento para leer e imprimir**, con secciones fijas en el prompt (Resumen, Cómo
evolucionó, Dónde está el problema, Impacto económico, Qué conviene mirar, Datos y límites).
Usa más tokens (`MAX_TOKENS_INFORME` 16.000 contra 8.000) y avisa si la respuesta se cortó por
largo. El botón **🖨 Imprimir / guardar PDF** abre una ventana en tema CLARO con los gráficos
redibujados como imagen: los lienzos de la pantalla usan los colores del tema oscuro y sobre
papel blanco los textos no se verían (verificado mirando el render). Las tablas son markdown
(`mdSimple` las dibuja, con las celdas numéricas a la derecha).

### Herramienta `salud_rcs_informe` y el impacto económico del RCS

La pestaña "Análisis de RCS" calcula todo en el NAVEGADOR (`rcspAnalizar` y compañía); el
agente no tiene navegador, así que `salud_rcs_informe.py` es un **porte a Python** del mismo
cálculo, servido en `/api/salud/rcs_informe` a partir de los mismos agregados que ya mandan
`/rcs_historico` y `/rcs_dinamica` (se extrajeron `_rcs_historico_filas` y `_rcs_dinamica_filas`
en `app.py` para que pantalla e informe lean exactamente lo mismo). **Verificado contra el
JavaScript original con datos reales de La Ponderosa: 66 cifras comparadas (por rodeo, por
tramo de RCS, efecto de una infección nueva, dinámica intra y seco), todas idénticas.** Si se
toca el cálculo de RCS en `index.html`, hay que tocarlo también acá y volver a comparar.

**La plata es lo único que no sale de la base, y tiene tres reglas:**
  * **Precio de la leche = el de la planilla de precios** (`precios_alimentos`, efectivo por
    litro). Sin precio NO hay pesos: el informe lo dice y da la pérdida en kg. Nunca un precio
    por defecto.
  * **La planilla que genera la app trae el precio de la leche marcado "← ESTIMADO"** (USD 0,35 ×
    tipo de cambio 1.500 = $525/litro) y su encabezado dice que los precios son estimaciones del
    sistema, no del tambo. Hasta ahora ninguna pantalla lo distinguía. `precios_alimentos.leer`
    ahora devuelve `leche_estimada` (hay una nota con "estimad" en la fila de la leche), y el
    informe lo pone primero (`AVISO_PRECIO_ESTIMADO`) con la orden de destacarlo junto a cada
    cifra en pesos. **Mientras esa nota siga en la planilla, los $ del informe son de ejemplo.**
    Se arregla cargando el precio real y borrando la nota «ESTIMADO», igual que el "SI" de los
    insumos. (La ruta de la planilla es la misma para todos los tambos salvo que se configure otra
    en `ruta_precios`: un tambo sin planilla propia usa el precio de La Ponderosa.)
  * **La pérdida se extrapola SOLO a los días que cubren los controles** (`dias_cubiertos`: cada
    control vale por el intervalo hasta el siguiente), no a todo el período pedido. Primera
    versión extrapolaba a los 191 días pedidos con un último control de hace cuatro meses:
    $73,9 millones contra $31,7 millones correctos. Si el último control es de hace más de 45
    días, el informe lo avisa. Es la leche que NO se produjo: no incluye bonificaciones ni
    castigos de calidad del comprador (no están en ningún sistema conectado) ni tratamientos ni
    descarte, y toma 1 kg = 1 litro, como Rentabilidad.

Los controles lecheros son MENSUALES: un período de menos de 2 meses trae un solo punto.

## Revisión de la IA interna (27/12/2026)

Probado con un cliente de mentira (`tests/test_agente.py`); **falta una pregunta real**, que se paga.

  * **El modelo razona antes de contestar aunque no se le pida, y eso cuenta en `max_tokens`**: con los topes de antes una respuesta podía salir
    cortada o vacía. Topes nuevos en `agente.py`, `informes_lenguaje.py` y `vigilante_aviso.py`. Los avisos van con esfuerzo `low` (tienen 20 s para
    contestar) y el armado de informes y el chat con `medium` (`agente.ESFUERZO`).
  * **Modelos (27/12/2026): Sonnet 5.6** en chat, avisos e informes (`agente.MODEL`) y **Haiku 5.5** en la traducción a SQL (`ai.MODEL`). Sonnet 5.6
    rechaza una charla que le devuelve su razonamiento si cambió algo anterior: entre preguntas se saca (`_sin_razonamiento`) y dentro de una
    pregunta **solo se agrega al final**: no tocar instrucciones, herramientas ni mensajes ya mandados. No acepta `tool_choice` forzado ni `temperature`.
  * **Un aviso cortado por largo no se manda**: sale el texto fijo.
  * **La última vuelta va sin herramientas** (`tool_choice: none`): contesta con lo leído en vez de perderlo todo.
  * Una herramienta pedida a medias (respuesta cortada) no se ejecuta. Una respuesta vacía o rechazada se explica y no queda en la charla.
  * **Caché de la API** en las instrucciones y en el último mensaje (`_con_marca_de_cache`, sobre una copia: el historial va sin marcas).
  * `_recorte_generico` acorta listas a cualquier profundidad hasta que entra. Un gráfico con datos de la pregunta anterior ya no sale como «sin origen».
  * Los errores se cuentan en castellano (`agente.motivo_de_falla`), nunca con el texto de la excepción. Por WhatsApp una respuesta larga sale en varios
    mensajes (`whatsapp.partes`; Twilio rechaza más de 1.600 caracteres).

## Genética: los toros inventados no se usan (27/12/2026)

Pedido del tambo. `Padres_del_rodeo_SIMULADO.xlsx` ya no se busca y una fila con «Simulado» en SI se saltea en cualquier planilla
(`genetica.py`): sin dato real, el padre queda «sin dato» y el riesgo heredado sale solo de la madre. De paso, `Padres_del_rodeo.xlsx` no
se leía (su columna es «Padre (FatherId)», no «Nombre»): ahora sí, y un padre sin completar no tapa al mismo toro de `Toros.xlsx`.
**Falta que el tambo cargue los valores reales** (están vacíos). Pruebas: `tests/test_genetica_sin_inventos.py`.

## Número de versión al pie del menú (27/12/2026)

`versiones.py` tiene el registro (`VERSIONES`); el menú muestra la última y, al tocarla, qué trajo cada una (`templates/_version.html`).
**Cada commit que se sube agrega su entrada ARRIBA** (número siguiente, fecha y 1 a 4 renglones escritos para el tambo, sin nada
privado). También compara el commit con el que arrancó LactIA contra el de la carpeta: si difieren dice «Falta reiniciar», que es el
caso de `actualizar.bat` sin Administrador. Pruebas: `tests/test_versiones.py`.

**Registro de actualizaciones (28/12/2026, pedido del tambo).** `servidor.py` anota en `versiones_instaladas.json` (fuera de git) cada
vez que arranca con otra versión u otro commit (`versiones.registrar_arranque`): vale para el panel, `actualizar.bat` o a mano. La
primera vez recupera las anteriores del historial de git de esa carpeta. Se ve en el panel de despliegue, pestaña «Versiones», y el log
de la actualización dice de qué versión a cuál se pasó. **`actualizar.bat`: no tocar nada ANTES del `git reset`** (Windows sigue
leyendo el archivo nuevo desde la misma posición). Pruebas: `tests/test_versiones_instaladas.py`.

## Mandar una respuesta del chat: PDF, WhatsApp y correo (27/12/2026)

Cada respuesta de «Preguntale a LactIA» lleva sus botones (`agenteAcciones` en `agente_ia.js`). **Nada sale solo ni usa Twilio.**

  * **Imprimir o guardar PDF**: antes solo en los informes. La hoja lleva el tambo, la fecha y la pregunta.
  * **WhatsApp**: abre `wa.me` con el texto escrito y la persona elige el contacto. Sin gráficos (un enlace no lleva archivos): los nombra. Las tablas
    pasan a renglones y se corta en 3.000 caracteres, diciéndolo.
  * **Compartir con gráficos**: solo donde el navegador puede pasar archivos (`navigator.canShare`, casi siempre el celular y con HTTPS).
  * **Correo**: `POST /api/agente/correo` (admin), a UNA dirección que se escribe, con tablas y gráficos adentro. Sale de la cuenta `SMTP_*` del servidor;
    sin ella avisa y ofrece abrirlo en el correo propio, sin gráficos. `respuesta_correo.py` arma el HTML en el servidor y escapa todo: **nunca
    aceptar HTML del navegador**.
  * Pruebas: `tests/test_respuesta_correo.py`. **Falta** un correo real y «Compartir» en un celular real.

## Agente de IA: preguntas del tambo en lenguaje natural (14/08/2026)

`agente.py` + `POST /api/agente/preguntar` (gateado admin). Responde
encadenando herramientas hasta `MAX_TURNOS` veces, no escribiendo SQL suelto
contra DDM como hacía `/api/preguntar`.

**LA DECISIÓN QUE IMPORTA: las herramientas son los mismos endpoints `/api/...`
que ya usa cada pantalla**, llamadas en proceso con el `test_client` de Flask
(sesión admin sintética, solo para poder llegar a rutas con
`@auth.requiere_rol` — no filtra hacia afuera: `/api/agente/preguntar` tiene el
mismo gate). Motivo medido, no supuesto: la lista de trampas de este mismo
documento —filtrar por rebaño, `MilkTest` por `AnimalHistoricalData`, los
tramos de flujo de Alpro ×100, `SCC` en miles— es EXACTAMENTE lo que un modelo
escribiendo SQL desde cero pisaría, con un número que sale mal y no avisa.
Reusar los endpoints ya verificados evita duplicar esa lógica una segunda vez
y GARANTIZA que el agente diga lo mismo que la pantalla.

El SQL libre (`ai.py`, ya existía para `/api/preguntar`) queda de ÚLTIMO
RECURSO, con dos candados: el mismo bloqueo de `tambos.es_produccion()` que ya
tenía `/api/preguntar` (nunca corre SQL de IA contra una base de producción en
vivo), y la respuesta tiene que avisar que ese número no pasó por ninguna
pantalla verificada — está en el `system` prompt y en el propio resultado de
la herramienta (`"AVISO": "..."`).

**SOLO LECTURA en tres capas independientes**, ninguna depende de que el
agente "se porte bien": el mapa de herramientas solo tiene rutas GET (ninguna
ruta que escribe existe ahí, no es una regla que se pueda saltear); el SQL
libre pasa por `db.validate_sql` igual que cualquier otra consulta; y la
conexión a DDM es del usuario `delpro_lectura` con `ApplicationIntent=ReadOnly`
— aunque las dos capas de arriba fallaran, SQL Server rechaza la escritura.

**Bug encontrado construyendo esto, no relacionado con el agente en sí**: al
implementar `sql_identificacion` para la convencional (ver más abajo, tarea
del 13/08) nunca se probó `/api/rutina/rendimiento` con esos datos reales.
`api_rutina_rendimiento` llamaba a `rutina.armar_identificacion` fijo, que
espera las columnas de la ROTATIVA (`ordenos`/`desconocidos`); la consulta de
la convencional trae otras (`visitas`/`sin_duenio`/`sin_lectura`/`desconocido`)
y tiraba `KeyError: 'ordenos'` — la pantalla de Rendimiento Sala de La Martina
estaba rota en producción sin que nadie lo hubiera notado. Se agregó
`armar_identificacion` propio a cada sala (rotativa delega a `rutina.py`,
convencional arma su propio shape con el mismo contrato de salida más el
detalle de las dos causas separadas) y `api_rutina_rendimiento` ahora
despacha por `salas.de(tambo)` en vez de llamar fijo. Lo encontró el
`test_client` del agente ejercitando el endpoint de verdad — un valor
concreto de construir herramientas contra la app real y no contra mocks.

**Los payloads de dos herramientas hay que podarlos, y por el mismo motivo.**
`rutina_dia` (`/api/rutina`) y `rendimiento_sala` (`/api/rutina/rendimiento`)
traen campos que son para el GRÁFICO de la pantalla: `visitas` (un renglón
por ordeño, 300 a 2.400 según la sesión) y `grupos`/`retiradas_grupo_actual`
(un renglón por CADA bloque contiguo de rodeo — en la convencional un rodeo
puede entrar en 100-200 bloques por vacas sueltas, medido en CLAUDE.md más
abajo). Sin podarlos, una sola sesión de La Martina mide 20.000+ caracteres,
más que el resto de la respuesta junta. `_recortar()` en `agente.py` los saca
y deja el agregado entero (`detalle`, `hallazgos`, las métricas de
throughput) — es lo mismo que necesitaría un humano leyendo la pantalla para
explicar el día, sin la lista renglón por renglón.

**SQL Express, primer toque de un tambo en un proceso nuevo, dispara una
avalancha de warmup en serie** (`_tambo_del_request` → `_warmup`, ya
documentado en el propio `app.py`): dashboard, salud, reproducción,
rendimiento, alimentación, todo en UNA cola porque `db.py` serializa las
consultas por servidor con un `Semaphore(1)`. Medido probando el agente con
procesos Python nuevos (cada uno arranca con el caché de `app.py` vacío):
una herramienta fría puede tardar 90s, y si se piden VARIAS herramientas
distintas en ráfaga para un tambo recién tocado, se encolan entre sí y algunas
superan los 160s de reintento. **Esto es un costo de una sola vez por proceso,
no por pregunta** — la app real queda corriendo y sirve rápido después del
primer warmup; el costo alto aparece solo al testear con procesos nuevos
repetidos, o si el servidor se acaba de reiniciar. `CALENTANDO_REINTENTOS`
(20) × `CALENTANDO_ESPERA_S` (8s) = 160s por herramienta es generoso a
propósito: el agente no es una pantalla en vivo, una respuesta que tarda un
par de minutos por Telegram es aceptable.

**Pendiente, y es una decisión, no un descuido**: conectar esto a Telegram
requiere un webhook de ENTRADA, y `telegram_bot.py` hoy solo envía (no hay
ruta pública que reciba mensajes). Abrir una ruta pública nueva en el túnel
de SERVER-DELPRO tiene implicancias de seguridad (quién puede escribirle al
bot, cómo se mapea un chat de Telegram a un tambo) que conviene decidir con
el tambo antes de exponerlo, no resolverlas en el camino. Mientras tanto el
agente se prueba por `POST /api/agente/preguntar` (mismo gate admin que el
resto de la gestión).

## El score de rutina de una sala convencional (13/08/2026)

La espina de pescado tenía 4 de 7 componentes en "sin datos" y no llegaba a
calificar. Ahora son OCHO componentes, siete vivos, y **no son los de la
rotativa con otro reparto: son otras preguntas**, porque la sala es otra.

**LA VACA SE IDENTIFICA AL ENTRAR, NO EN EL PUESTO.** De ahí sale casi todo lo
demás. El tramo `IdTimestamp → BeginTime` NO es el tiempo de colocación de la
pezonera: incluye la caminata, la espera a que se llene la mangada y recién al
final la preparación. Medido del 05 al 11/08 sobre 12.926 ordeños con ID:

    p05 152s   p25 227s   p50 281s   p75 341s   p95 497s
    negativos 135 (1,0%)   más de 30 min 49 (0,4%)

O sea que **el dato es medible y está limpio** — el diagnóstico anterior ("es
ruido") salía de mirar solo el mínimo (−434s) de una muestra chica. Lo que no
sirve es el objetivo: contra los 90s de DelPro daban 109 de 12.926 en hora
(0,8%). Ese 0% no acusa a la rutina, acusa a la regla. **El objetivo lo carga el
tambo en ⚙ Configuración (`umbral_prep_s`) y vacío = no se puntúa**: elegirlo
nosotros —la mediana, por ejemplo— sería calificar a la sala contra sí misma y
cualquier tambo daría 50. Misma regla que los umbrales de retirada.

**EL 17% DE LOS ORDEÑOS NO TENÍAN DUEÑO Y NO SE VEÍAN.** El comodín es UN animal
con `BasicAnimal.Number = 0` (igual que en la rotativa) y se lleva 2.728 de
15.665 en una semana. Estaba oculto por partida DOBLE: `sql_rutina` filtraba
`IdTimestamp IS NOT NULL` (y 2.677 de esos ordeños no tienen sello), y el filtro
por rodeo lo tiraba de nuevo porque **una vaca sin identificar no tiene rodeo**.
Con las dos cosas arregladas el componente da 81% la mañana del 11/08 contra 97%
y 96% las otras dos sesiones de ESE MISMO DÍA — no es un problema constante de
antena, es algo que pasa en una sesión puntual. En La Ponderosa el mismo
componente da 100% (2 de 1.618), por eso allá pesa 0.

Contra conocida: si se filtra a UN rodeo, esos ordeños entran igual (no se sabe
de qué rodeo eran), así que el % sin identificar de esa vista es el de la sala
entera. Está en el código, `rutina.analizar_dia(incluir_sin_grupo=...)`.

**LOS RODEOS SÍ ENTRAN EN BLOQUE; LAS TANDAS NO.** `_huecos_tandas` cortaba por
(`SideNo`, `BatchNo`) y quedó inservible porque esa numeración se fragmenta
(112 de 143 cambios son reapariciones). Pero cortando por RODEO el dato cierra:
el 11/08, en 796 ordeños hay corridas de hasta 122 vacas de un mismo rodeo, y
las sueltas del medio son el ~11% que ya mide `mezcla_rodeos`. El cambio de
rodeo en esa sala cuesta **3, 3, 4, 6 y 85 segundos**: no hay tiempo muerto
entre rodeos, y eso ahora se puede afirmar en vez de dejarlo en "sin datos".

**UN HUECO ENTRE VACAS SOLO ES UNA DEMORA SI HABÍA DÓNDE PONER UNA VACA.** Es la
regla que hace que "manejo de corral" mida algo en esta sala, y las dos
condiciones son físicas, no umbrales elegidos: cuenta solo si durante todo el
hueco el lado tuvo un puesto libre **y** al menos una vaca puesta.

    lado LLENO    no hay dónde enganchar, nadie está demorando nada
    lado VACÍO    la mangada se está dando vuelta -> lo mide el otro componente

Sin eso el componente daba **0 en las tres sesiones**. Los 20 huecos
intra-rodeo de más de 60s del 11/08 tenían el lado lleno (15 a 29 de 30
puestos) o vaciándose (0 a 4): **ninguno era manejo de corral**, y sumaban
13.911s de pérdida inventada. Con la regla quedan 4.162s y el componente pasa a
**35 · 64 · 91**, que sí distingue una sesión de otra.

Ojo con el camino que NO funcionó, para no repetirlo: subir el piso
(`UMBRAL_HUECO_MIN_S`) de 20s a 180s movía el componente de 20 a 47 y del score
apenas 2 puntos. El problema nunca fue cuán largo era el hueco, sino QUÉ ERA.
La capacidad del lado se toma del pico observado en esa sesión, no de la
configuración: el 11/08 dio 33 y 31 a la mañana contra 30 y 30 en las otras dos,
por solapes de un segundo entre el fin de una vaca y el enganche de la siguiente.

**HAY UN TERCER TIPO DE HUECO QUE NO ES NI UNO NI OTRO: el cambio de mangada.**
Los huecos dentro de un mismo rodeo son BIMODALES — mediana 5s (vaca tras vaca)
con una cola de 78 huecos de 240 a 983s (la mangada que se vació). Con los dos
en la misma bolsa la mediana es la chica, la cola entera queda marcada como
anormal y daba **13.911s "perdidos" en una sesión de 5,4 h**: casi cuatro horas
de pérdida inventadas por la estructura de la sala. Los huecos en que el lado
quedó vacío se sacan de ahí y tienen su propio componente.

**LOS DOS LADOS ALTERNAN, y está medido minuto a minuto** (11/08): el lado 1
sube a 30 vacas, baja a 0 y se queda en 0 mientras el lado 2 sube a 30. Son 60
puestos (`MPCNo` 1-30 y 31-60) de los que **la mitad está vacía por diseño todo
el tiempo**. Por eso no se puede puntuar como una rotativa ni contra los 60
puestos: cada lado pasa ~35% de su turno sin una sola vaca y eso es normal. Lo
que se puntúa es el cambio de mangada que se ESTIRA, contra la mediana de la
propia sesión. Da 100 en un día normal, y para eso está: cae cuando un lado se
traba.

Resultado, 11/08/2026 con el objetivo del tambo en 300s — **La Martina 79 · 79 ·
82** (antes: sin calificar) y
**La Ponderosa 84 · 82 · 78, sin moverse un punto**, que es el invariante que
hay que revisar después de tocar `rutina.py`.

El editor de pesos del frontend no tiene la lista de componentes escrita: la
manda el servidor según la sala del tambo (`COMPONENTES_CALIFICACION`, ver
«Calificación de ordeño: es de cada tambo», al final). La lista fija mandaba los
pesos de la rotativa a la convencional.

## Flujos en sala convencional: lo que NO se puede medir (13/08/2026)

La pantalla de Flujos ya anda en La Martina (Alpro). Se portaron las cinco
consultas menos una cosa, y la excepción es el punto importante:

**LA MARTINA NO PUBLICA SU UMBRAL DE RETIRADA, así que no hay retirada
prematura ni tardía.** No existe `CMSMpcSetting`, y no hay NINGUNA columna
`TakeoffLimit`/`LowFlowLimit` en todo el esquema (buscado en `sys.columns`).
El flujo al que se soltó cada pezonera SÍ está (`TakeOffFlow`, 31.266 filas,
0 a 4,7 kg/min), pero sin el límite configurado no hay contra qué compararlo.
`salas.convencional.PUBLICA_UMBRAL_RETIRADA = False` deja esas dos métricas en
NULL, `app.py` anula además los tres valores del payload y el frontend saca las
tarjetas y las series en vez de dibujarlas en cero. **El respaldo de 0,80 →
banda 0,60-1,00 es de La Ponderosa: mostrarlo acá sería inventar el umbral de
otra máquina.** Es la regla de "no inventar umbrales" aplicada al caso que esa
regla no contemplaba, que la base no lo tenga.

**`ForcedRetract` da 0 en las 32.051 filas de toda la base** (28/07 al 11/08).
En la MISMA tabla `ManualMode` (12,7%) y `ManualDetach` (1,6%) sí varían, así
que el campo se escribe: o el equipo no usa el concepto, o no lo registra. Con
15 días de un solo tambo no se puede distinguir. **OJO CON LEER ese 0% como un
logro** —en La Ponderosa la retirada forzada es 9,99%— hasta tener más historia.

**"Tiempo entre ordeños" NO es comparable entre tambos, y la etiqueta promete
más de lo que mide.** La consulta suma solo los huecos *dentro del mismo día
calendario* (`CAST(inicio_anterior AS date) = CAST(inicio AS date)`). Una vaca
con sus tres ordeños del lado de acá de medianoche aporta dos huecos (~16 h);
si el primero le cayó antes de las 00:00, aporta uno (~8 h). Por eso dos tambos
de 3 ordeños/día dan La Ponderosa 15h29 y La Martina 12h07: no es que una pase
más tiempo afuera, es dónde le cae el corte del día. Sirve para seguir a UN
tambo en el tiempo, no para comparar dos.

Dos equivalencias que NO se forzaron al portar: `IsoDuration` no existe y se
calcula `EndTime - BeginTime` (que es lo que esa columna guarda en la rotativa,
ya verificado); y `LowFlowDurationInSec` (segundos) contra
`LowMilkFlowPercentage` (porcentaje) **no son la misma medida**, así que el
tiempo de colocación va NULL en vez de convertir una en otra suponiendo cuál es
la duración. El frontend ahora borra del gráfico toda serie que venga entera en
NULL: si no, la leyenda anuncia una medida que la sala no registra.

## Trampas del esquema DDM (ya corregidas, no reintroducir)

- `CMSGroupMilkSetting.EnableMilking = 1` es la única forma correcta de saber
  qué `[Group]` son grupos de ordeñe reales — no inferir por estado
  reproductivo (incluye grupos de OTROS tambos que comparten la base).
- Nombres de grupo reales: `AbstractGroup.Name`/`Number` (join por OID
  compartido con `AnimalGroup`). El OID en `BasicAnimal.[Group]` NO es el
  número que muestra DelPro.
- `MilkTest` se une a través de `AnimalHistoricalData` (`h.OID = MilkTest.OID`
  → `h.BasicAnimal`, `h.DateAndTime`), NUNCA vía `MilkingTestAnimal` (colisión
  de OIDs, 0% de coincidencia real, `SampleDateTime` NULL en toda la base).
- `MilkTest.SCC` está en MILES de células/ml (multiplicar ×1000 para mostrar).
- `RelativeConductivity`: solo el MÁXIMO de la ventana discrimina enfermedad;
  el promedio está invertido. Filtrar `> 0` (0 = sin lectura, no un valor real).
- `ForcedRetract` (y otros flags de `CMSMilkYield`) son `bit` — `SUM()` sobre
  ellos requiere `CAST(... AS int)` primero (SQL Server no suma bits directo).
- Sesiones de ordeño: el tope de fusión de bloques usa
  `CMSGroupMilkSetting.NumberOfMilkings` (real para este tambo: 3/día), nunca
  un número fijo asumido.
- Flujos de ordeño: la curva viene resumida en `CMSMilkYield` en cuatro tramos
  promediados (`Flow0To15`/`Flow15To30`/`Flow30To60`/`Flow60To120`), NO segundo
  a segundo. Por eso la bimodalidad calculada acá da bastante más baja que la
  de DelPro (la tendencia sí coincide). `LowFlowDurationInSec` es el "tiempo de
  colocación" e `IsoDuration` la duración del ordeño, ambos en segundos
  (`IsoDuration` = `SessionMilkYield.EndTime` − `.BeginTime`, verificado).
- **`CMSMilkYield.MilkConfirmTime` NO es el fin del ordeño**, es cuándo se
  confirma el registro: cae unos 6 minutos después. Ver la sección
  "Rendimiento de ordeño: qué campo es cada cosa".
- Umbrales de retirada: NO inventarlos ni hacerlos editables. Salen de
  `CMSMpcSetting.TakeoffLimit` (0,80 en este tambo) y la banda del informe es
  ±25% de ese valor → 0,60 y 1,00, que son las tres tarjetas de DelPro.
- **La base la comparten TRES tambos** (`Herd` tiene 3 filas):
  rebaño 1 = La Ponderosa (grupos `... LP` + Rodeo 1..9), 6 = Don Germán
  (`... DG`), 7 = SB. Toda consulta de rodeo DEBE filtrar con
  `rebano.filtro()` / `rebano.filtro_por_animal()`, que deducen el rebaño del
  tambo de dónde están los grupos de ordeñe (nunca hardcodear el 1). Sin
  filtrar hay 3.253 vacas lactantes; La Ponderosa sola tiene 1.621.
  Las consultas que filtran por `CMSGroupMilkSetting.EnableMilking = 1` ya
  quedan acotadas al tambo de rebote, porque solo el rebaño 1 tiene grupos de
  ordeñe — pero no hay que confiarse en eso.
- Los informes de DelPro que sirvieron de referencia estaban en "Todos los
  rebaños": por eso sus números son ~2x los de La Ponderosa sola.
- **El historial de lactancias se une por `HistoryAnimal.ReferenceId`, NUNCA por el OID del animal** (corregido el 25/11/2026).
  `HistoryAnimalLactationInfo.Animal` apunta a `HistoryAnimal.OID`; el animal es `HistoryAnimal.ReferenceId` (sin repetidos). Los dos números son distintos en
  2.344 de los 11.548 históricos de La Ponderosa y en 2.911 de 2.925 de San José (copias del 20/11/2026): `JOIN BasicAnimal b ON b.OID = h.Animal` mira OTRO animal.
  La forma correcta, que es la de DelPro (`dbo.GetTotalYieldInLactation`): `JOIN HistoryAnimal ha ON ha.OID = h.Animal`, y el animal es `ha.ReferenceId` (en los
  informes, el bloque `historia`). Estaba mal en el **Tablero «Días abiertos promedio»** (`app._tablero_dias_abiertos`) y en el **«% de preñez por días en leche»**
  del Análisis reproductivo (`reproduccion.sql_prenez_por_del`): los días abiertos eran los de la lactancia correcta, pero el rebaño se miraba en otro animal.
  Antes → después: La Ponderosa **casi igual** (días abiertos 136,5 → 136,5; preñez por DEL, 0,3 puntos a lo sumo: los históricos con OID distinto son animales recientes y solo
  38 de sus lactancias tienen días abiertos); San José **cambia** (días abiertos 124,1 → 137,0, de 596 a 858 lactancias; la preñez de 2025 de 1ª lactancia pasó de 12 a 133
  lactancias). Prueba: `tests/test_historia_lactancia.py` (corre el SQL real contra una base SQLite con el caso que rompía).
- **Los animales que ya se fueron TAMBIÉN cuentan para el rebaño** (25/11/2026). Al darse de baja un animal pierde el `[Group]`, y `rebano.filtro_por_animal` (el grupo de HOY) lo dejaba afuera: el «% de preñez por días
  en leche» y los «Días abiertos» contaban casi solo a las vacas que SIGUEN en el tambo, y las que se van son, en buena parte, las que no quedaron preñadas (preñez a 300 días de las lactancias de 2025 en La Ponderosa:
  87 % las que siguen contra 41 % las que se fueron, de los tres tambos de la base). Ahora esas dos cuentas usan **`rebano.filtro_del_animal`**: el rebaño del grupo de hoy y, si ya no tiene grupo, el del grupo de su ÚLTIMO registro diario
  (`AnimalDaily`, índice por animal y fecha). Medido en las copias del 20/11/2026: el último registro diario de un animal que sigue en un grupo da su mismo rebaño en 8.001 de 8.001 (La Ponderosa) y 1.011 de 1.011
  (San José) y coincide con el último cambio de grupo (`EventGroupChange`) en 2.944 de 2.944; cubre el 95 % de los que se fueron (el resto son salidas sin ningún registro diario, y los 454 históricos cuyo animal se borró
  de `BasicAnimal` no se pueden ubicar). **NO usar `HistoryAnimal.LastGroup`** (acierta 41,7 % en La Ponderosa) **ni «algún registro en el rebaño»** (1.840 animales se mudaron de rebaño). Costo: 0,3 a 1,4 s, 1 a 2 MB.
  Preñez por DEL de 2025, antes → después (1ª lactancia y 2ª y más, a ≤100/130/150/200/300 días): La Ponderosa 40,9/58,0/63,1/72,5/87,4 → 38,3/52,7/57,0/65,7/76,9 y 35,2/48,4/56,9/69,1/88,8 → 25,3/36,8/43,0/52,4/63,5; San José
  55,6/67,7/73,7/86,5/91,0 → 50,6/62,8/68,6/79,5/84,0 y 47,4/63,4/68,0/80,0/90,3 → 32,4/44,2/49,2/58,6/66,0. **«Días abiertos» además deja de contar las filas con `LactationNumber = 0`** (las novillas antes de parir: 207 en La Ponderosa,
  de 353 a 399 días, y 116 en San José, de ~380 de promedio: sumaban 10 días al promedio de La Ponderosa y 24 al de San José): La Ponderosa 136,5 → 129,8 días (4.060 lactancias) y San José 137,0 → 115,3 (1.731).
  «Días abiertos» promedia además TODO el historial, con las lactancias de 2026 «censuradas» (solo cuentan las que ya quedaron preñadas: 87 días de promedio contra ~141 de 2023 a 2025): el número mezcla dos sesgos y conviene acotarlo a un período ya cerrado.
- **Desde el 26/11/2026 las demás cuentas sobre el PASADO también cuentan a los que se fueron** (pedido del tambo: «deberíamos contarlos aunque hayan sido dados de baja»). Todas usan `rebano.filtro_del_animal`: Resultados (inventario histórico,
  tasa de servicio y de preñez, abortos), Tasa de preñez, Indicadores de preñez, Análisis de gestación, Bajas de terneros y la tarjeta «Bajas tempranas de terneros», Calor y servicios, Proyección (partos reales, lactantes medidos y kg/vaca),
  Performance (curva, pico, distribución y concentración; en el corte por rodeo van como «Dadas de baja»), Conversión histórica (sólidos por control) y Diagnóstico de baja (eventos y retiro; un cambio de rodeo «a ningún rodeo» es la salida, no una mudanza).
  Cuentan hasta su fecha de salida (`ExitDate`; en las dos copias solo un animal de sistema sin datos, el 999999, no la tiene).
  **DelPro hace lo mismo**: el informe de Tasa de preñez de referencia (ciclo del 10/06/2025, todos los rebaños) da 1.112 aptas; contándolas salen 1.119 y sin ellas 742.
  **El filtro es un CONJUNTO (`columna IN (...)`), no una condición por fila**: la forma anterior hacía repetir la búsqueda por cada evento o registro (unos 191 millones de veces en «Bajas de terneros», que no terminaba; «kg por vaca» ordenaba las 697 mil filas de
  `AnimalDaily`). Comprobado el 26/11/2026: la forma nueva devuelve exactamente las mismas filas que la anterior en 23 consultas contra la copia de La Ponderosa.
- **Las nacidas muertas cuentan en el rebaño de la MADRE** (`rebano.filtro_del_ternero`, 26/11/2026): DelPro las carga con número -1 y motivo «Death», y como nunca entran a un rodeo antes no contaba NINGUNA. La vieja nota de que La Ponderosa no cargaba
  muertes («Death» no tenía casos acá) era FALSA. La tarjeta «Bajas tempranas de terneros» sube mucho (La Ponderosa, nacidos del 22/02 al 21/08/2026: 8,0 %, 92 nacidas muertas); sus límites (verde 5 %, rojo 12 %) quedaron como estaban y se ajustan en ⚙ Configuración.
- **Sin tocar, a propósito**: las listas del estado de HOY (preñadas, no inseminar, partos y secados, conciliación); las salidas de Proyección y las bajas del Diagnóstico (ya usaban `filtro_historico`); mérito, rentabilidad y sólidos por vaca (muchos
  números de RP se repiten entre los que se fueron); los flujos (agrupan por el rodeo de hoy como DelPro).
  Antes → después en La Ponderosa (copia del 20/11/2026): Bajas de terneros (nacidos del 22/02 al 21/08/2026) 24 de 1.239 partos (1,9 %) → 116 de 1.452 (8,0 %, 92 nacidas muertas); Tasa de preñez de vacas (18 ciclos desde el 26/11/2025) aptas 6.916 → 8.037,
  % preñadas 15,8 → 14,1 y % concepción 38,2 → 36,7 (novillas casi igual); Calor y servicios (24 meses) servicios 4.720 → 6.240 y concepción 40,3 → 38,0 %; Gestación 1.712 → 1.948 partos (277,2 → 276,9 días); Indicadores de preñez 2.078 → 2.147 concepciones;
  Resultados, vacas del año 2025: 687 → 1.230 (en ordeño 640 → 1.133); Proyección, diciembre de 2025: lactantes medidas 756 → 1.045 y kg/vaca/día 35,2 → 34,1.
- **% de aborto de la Tasa de preñez, corregido el 26/11/2026**: contaba abortos de cualquier animal de la base (otros tambos incluidos); ahora solo los de las preñeces logradas por las aptas, como las preñadas. Ciclo de referencia (10/06/2025,
  todos los rebaños): 77 abortos → 31 (el informe de DelPro, 33). La Ponderosa, 18 ciclos desde el 26/11/2025: vacas 10,1 → 6,6 %, novillas 21,2 → 4,6 %. Se quitó el aviso «no cierra» de la pantalla. Prueba: `tests/test_tasa_prenez_novillas.py`.
- **Vacas con leche y células de las secas (28/12/2026)**. «Análisis de Producción» cuenta como DelPro a la vaca con un ordeño aunque su `AnimalDaily.TotalYield` haya quedado en 0 (`produccion._CON_ORDENO`); los kg por vaca no cambian.
  Las secas con RCS alto van en una tarjeta propia (`/api/salud/rcs_secas`, `salud.sql_rcs_secas`): no entran en los promedios por rodeo, ni en el Tablero, ni en el Resumen. Prueba: `tests/test_rcs_secas.py`.
- **Tasa de preñez de VACAS e inseminadores: idénticos a DelPro (28/12/2026)**. Salen del HISTORIAL de DelPro (`HistoryAnimalReproductionInfo`), no de los eventos: los cargados tarde o borrados solo quedan consistentes ahí. Reglas en
  los encabezados de `tasa_prenez.py` e `inseminacion.py`, deducidas contra las listas de animales de La Ponderosa: 16 períodos de 22 días y 6.566 servicios de un año, sin diferencias. DelPro no cuenta entre las aptas a la vaca que nunca se
  inseminó en la lactancia, y eso mejora el porcentaje: LactIA la muestra al lado (`sin_servicio`). Los animales borrados de `BasicAnimal` cuentan en el rebaño del tambo (`rebano.filtro_del_historial`). Las novillas de la tasa, hasta ese día, salían
  de los eventos, sin comparar. Los números anteriores a esta fecha de estas notas usan reglas viejas. Pruebas: `tests/test_tasa_prenez_vacas.py`, `tests/test_inseminacion.py`.
- **Novillas de la tasa, del historial (28/12/2026)**: servicios, preñeces y abortos salen de la «lactancia 0» (empieza el día que nació), y es apta también la que se inseminó antes de la edad
  del parámetro (uno de cada cuatro servicios en La Ponderosa). DelPro no tiene tasa de preñez de novillas: se comparó con su lista de servicios de novillas del informe de inseminadores,
  16 períodos: inseminadas 2.650 de 2.655 y preñadas 1.012 de 1.017 (antes 2.149 y 889). Las 5 que faltan tienen dos servicios seguidos con la misma preñez. Reemplaza a lo que dicen abajo
  las notas del 26 y 27/11/2026 sobre eventos. Prueba: `tests/test_tasa_prenez_novillas.py` (absorbió a la de abortos).
- **Tasa de preñez de NOVILLAS, corregida el 27/11/2026**: pedía lactancia 0 HOY, así que toda novilla que después parió (las que se preñaron) desaparecía de los ciclos viejos. Ahora es novilla en un ciclo la que al terminarlo no
  tenía ningún parto cargado ni había empezado su lactancia 1 (`HistoryAnimalLactationInfo`, unida por `HistoryAnimal.ReferenceId`). A la que hoy figura en lactancia 0 se le cree: 4 animales de La Ponderosa tienen una lactancia 1 vieja en el
  historial y nunca dieron leche. Quedan afuera las paridas sin esa fecha (llegaron paridas). La Ponderosa, 18 ciclos desde el 26/11/2025: aptas 12.468 → 13.034, preñadas 543 → 763, % preñadas 4,4 → 5,9, % concepción 37,9 → 46,1
  (vacas sin cambio; vacas y novillas, concepción 37,1 → 40,0). Cambian los ciclos de 11/2025 a 02/2026. **Esos ciclos dan concepción altísima (73 a 100 % en novillas) porque el dato está incompleto**: de 365 inseminaciones de novillas de
  12/2025 a 02/2026, 322 se cargaron en mayo de 2026 (281 el 14/05) y el 81 % dio preñez (en otros meses, cerca del 50 %): faltarían las que fallaron. No hay informe de DelPro de novillas para comparar. Prueba:
  `tests/test_tasa_prenez_novillas.py`.
- Proyección de rebaños: la ecuación es
  `lactantes[m] = lactantes[m-1] + partos - secados - salidas` y la producción
  `lactantes × kg/vaca/día del año pasado × días del mes` (ambas verificadas
  exactas). Los partos previstos NO se pueden replicar: DelPro simula preñeces
  futuras. Detalle completo en `proyeccion.py`.

## Rendimiento de ordeño: qué campo es cada cosa (01/08/2026)

Se replicó el reporte **"Rendimiento de ordeño"** de DelPro (el de una fila por
sesión, con rotaciones/horarios/producción/identificación). Quedó verificado
campo por campo contra el reporte real de tres días: **162 campos, 162
coinciden**. El script queda en el scratchpad (`verificar_delpro.py`) con los
tres días cargados: conviene volver a correrlo después de tocar `rutina.py`.

Los cuatro errores que hubo que corregir para llegar ahí — todos por leer un
campo "parecido" en vez del correcto. Ninguno daba error, solo números malos:

- **NO filtrar `IDTime IS NOT NULL` en `sql_rendimiento`.** Ese filtro
  descartaba en silencio las visitas cuya identificación falló del todo (no
  llegan a tener hora de ID, pero son ordeños REALES con leche). Eran 71 de
  1.508 en una sesión: faltaban ordeños, visitas, kg, y sobre todo los
  "desconocidos" daban 2 contra los 69 reales — la app parecía identificar
  mucho mejor de lo que identifica. Como esa consulta alimenta TODA la pantalla
  Rendimiento Sala, todos los gráficos venían subcontando ~5%. Para ubicarlas
  en el tiempo se usa `CreationTime` de respaldo (cae a 7,5s de `IDTime` en
  promedio) y viajan marcadas con `sin_id`, para no medir con ellas nada que
  arranque en la identificación.
- **Duración del ordeño = `SessionMilkYield.BeginTime` → `.EndTime`**, NO
  `CMSDeviceVisit.VerifiedTime` → `CMSMilkYield.MilkConfirmTime`.
  `MilkConfirmTime` es cuándo se CONFIRMA el registro, no cuándo terminó el
  ordeño: cae unos 6 minutos después. Con los campos viejos daba 11:19 contra
  los 05:17 del reporte, el doble. (`BeginTime`→`EndTime` coincide con
  `CMSMilkYield.IsoDuration`, que promedia los mismos 317s.)
- **Inicio y fin de sesión** son el primer `BeginTime` y el último `EndTime`,
  no la primera identificación ni la última confirmación. Daba ~10 minutos de
  más, y la duración se usa para todos los promedios por hora: ese error los
  corría a todos.
- **Rotaciones: NO estimarlas.** `CMSDeviceVisit.BatchOrRotation` es el número
  de vuelta que graba la propia máquina; contar sus valores distintos da el
  número exacto. La estimación vieja (duración ÷ mediana del tramo ID→retiro)
  daba 28 contra 22: ese tramo es más corto que la vuelta completa de la
  plataforma. `CMSDeviceVisit.ParlorSession` identifica la sesión sin
  heurísticas, por si alguna vez conviene usarlo en vez del corte por hueco.

`VerifiedTime` SÍ es el campo correcto en `sql_rutina` (score de calidad): ahí
se mide cuándo se COLOCÓ la pezonera, no cuándo empezó a bajar la leche. Son
dos preguntas distintas sobre los mismos datos, y por eso esa consulta sigue
exigiendo `IDTime` (sin identificación no hay tramo que puntuar).

**Las dos formas de quedar "sin dueño"**, que el reporte separa en columnas y
acá dan exacto: *vacas no identificadas* = nunca se leyó nada (sin hora de ID);
*transponders desconocidos* = SÍ se leyó un collar, pero no es de ninguna vaca
del rodeo (hay hora de ID y el animal igual resuelve al comodín). Y las *vacas
identificadas* del reporte NO son vacas distintas: son visitas con dueño
(1.508 − 67 − 2 = 1.439). Las vacas distintas son otra cuenta, y es la que
usan vacas/puesto y vacas/persona.

**DelPro TRUNCA los tiempos, no los redondea** (04:39:55 para una sesión de
16.795,66s). Redondear daba 1 segundo de más en 3 de las 9 sesiones probadas.
Y en su fila de totales **promedia** algunas columnas en vez de sumarlas: los
4.213 kg/h son el promedio de 4.686, 3.998 y 3.954, no los kg del día sobre
las horas del día.

**LAS SESIONES SALEN DE `CMSDeviceVisit.ParlorSession`**, no de cortar por
hueco. El criterio viejo (cortar donde hay un hueco > `GAP_SESION_MIN` y
después volver a unir con `_fusionar_hasta` hasta el tope de ordeños/día) se
equivocaba en los dos sentidos: partía una sesión con una pausa larga adentro,
y al reunirlas podía pegar dos rondas REALES en una (medido el 13/07/2026: una
"sesión" de 11,5 h con 46 rotaciones, que eran dos ordeños distintos). Con
`ParlorSession` las sesiones coinciden exacto con el reporte. El corte por
hueco queda solo de respaldo, para la sala convencional y para `sql_rutina`,
que no traen ese campo.

## Ordeños/hora POR RODEO: se mide con el rodeo del DÍA, no el de hoy

> Vale para medir la RUTINA de un día. Para REPLICAR un reporte de DelPro el
> criterio es el otro — ver "Los DOS criterios de rodeo" acá abajo.

Cada rodeo tiene su velocidad y sí se puede medir, pero hay que agrupar por
`CMSDeviceVisit.VisitedInGroup` — **el rodeo con el que la vaca pasó ese día**.
Agrupando por `BasicAnimal.[Group]` (el rodeo que tiene HOY) todo se rompe: una
vaca que cambió de rodeo desde entonces queda mal asignada en un ordeño viejo,
y las 22 rotaciones del 06/07/2026 salían "con vacas de varios rodeos", como si
la sala los mezclara. Con el campo correcto son bloques limpios —Rodeo 4 → 1 →
2 → 3 → 5 → 9— y solo se comparten las vueltas de transición (5 de 22).

Ese error mandó a dos callejones sin salida, ambos ya descartados:

- **Ventana entrada→salida del rodeo**: daba ~250 min de una sesión de 279 (o
  sea casi toda), porque las "rezagadas" mal asignadas la estiraban → 32
  ordeños/hora, absurdo.
- **Descontar los huecos "anormales"** (`_duracion_activa_grupo`): 422 a 462
  ordeños/hora, por ENCIMA del máximo físico de la sala.

**Cómo se calcula ahora** (`_grupos_sesion`):

1. Cada vuelta se asigna al turno que la ocupa, por mayoría de
   `VisitedInGroup`. Hace falta porque ese campo viene NULL en ~19% de las
   visitas identificadas; resolviendo la vuelta entera, esas visitas caen en el
   turno que de verdad estaba pasando y **no se pierde ningún ordeño**
   (verificado: los 1.460 de esa sesión quedan asignados).
2. El tiempo del turno es la SUMA de lo que duraron sus vueltas, y la duración
   de una vuelta va de su arranque **al arranque de la siguiente**. No de su
   arranque a su propio fin: ese tramo incluye el ordeño de la última vaca, que
   sigue mientras la vuelta siguiente ya empezó, y contarlo dos veces inflaba
   los tiempos un 50% (los rodeos de una sesión de 279 min sumaban 415). Medido
   así, las vueltas suman la sesión.
3. Tampoco sirve medir de la primera vaca del rodeo a la última: alcanza con
   que una vuelta suelta del final le toque por mayoría para estirar la ventana
   a toda la sesión (pasó el 13/07/2026: bloques de 347 min en una sesión de
   347).

Resultado: los rodeos se reparten alrededor del valor de la sala y la
comparación sirve. En julio de 2026, Rodeo 3 promedia 371 ordeños/hora y el de
enfermería 164.

## Los DOS criterios de rodeo, y cuándo va cada uno (05/08/2026)

Lo de arriba sigue valiendo para MEDIR la rutina de un día. Pero al comparar la
tabla nueva de retiradas forzadas contra el reporte real del tambo apareció el
otro lado del asunto:

**EL REPORTE DE DELPRO AGRUPA POR `BasicAnimal.[Group]`, EL RODEO DE HOY.**
Medido del 28/07 al 04/08/2026, rodeos 2 y 3, sesión por sesión (64 celdas):

    criterio                        celdas exactas
    VisitedInGroup (rodeo del día)   ningún día cierra, cada celda a ±1-4
    BasicAnimal.[Group] (hoy)        37/64, y 4 de los 8 días IDÉNTICOS

Los cuatro días que dan clavados son los recientes (31/07, 02/08, 03/08,
04/08); los totales del día coinciden en 11 de 16 (rodeo × día). Por eso ahora
conviven las dos cuentas y **no hay que "unificarlas"**:

- `_grupos_sesion` → agrupa por `_rodeo` (VisitedInGroup, resuelto por vuelta).
  Alimenta ordeños/hora, tiempo en sala, horas/día. Deja FIJO lo que pasó.
- `_retiradas_grupo_actual` → agrupa por el rodeo de hoy. Alimenta SOLO la
  tabla de retiradas forzadas, que existe para compararse contra DelPro.

**La contra del criterio de DelPro, medida: reescribe el pasado.** Si mañana se
mueven vacas de rodeo, el número de una fecha vieja cambia solo. Se ve en los
dos días que no cierran:

- **28/07**: Rodeo 3 da 41 contra los 79 de DelPro. Ese día el **12,9% de las
  visitas tienen un rodeo de hoy distinto del que pasaron** (contra 5,0% de un
  día normal como el 31/07): hubo un movimiento grande de vacas justo ahí, y
  con eso ni DelPro corriendo el reporte hoy daría lo que dio al exportarse.
- **29/07 y 01/08**: el día cierra exacto y lo que se corre son ±2 vacas entre
  la 1ª y la 2ª sesión. Es el CORTE entre sesiones: acá manda `ParlorSession`,
  el número que graba la máquina, y DelPro corta un par de vacas distinto. Sin
  su algoritmo no se puede afinar más; no vale la pena seguir tirando de ahí.

## Problemas de datos en DDM (no son bugs del código)

- `EventPregCheck.DaysFromInsemination` viene en 0 en TODA la base: el parto
  esperado no se puede sacar del chequeo de preñez, sale de la inseminación
  efectiva más la gestación. Es lo que deja vacía la Tasa de Concepción (en el
  informe de DelPro también sale vacía).
- **Antes de dar por roto un dato, FILTRAR POR REBAÑO.** Sin filtrar parecía
  que 796 de 1.715 preñeces estaban mal cargadas (46%) y que las
  inseminaciones de 2026 iban a la mitad del ritmo. Filtrando a La Ponderosa
  son 19 de 920 (2%), con 176 días de preñez promedio, y las inseminaciones
  van 4.298 en 2025 contra 2.205 en 7 meses de 2026. Los datos del tambo están
  sanos; el desastre era de los otros dos tambos de la base.
- Faltan algunos eventos de parto: contar lactantes desde los partos da menos
  que el estado reproductivo. Por eso el histórico se reconstruye despejando
  el balance y se grafica al lado el conteo medido.
- **Hay días a los que les faltan ordeños enteros, y se detectan por el número
  de sesión de la máquina** (`CMSDeviceVisit.ParlorSession`, que es correlativo
  y global). El 27/07/2026 va de la sesión **925 a la 927: la 926 no existe**, y
  ese día quedaron 674 visitas contra las ~4.800 de un día normal (una sola
  sesión, de 00:22 a 02:11). No es un problema del cálculo ni del restore — la
  propia planilla del tambo, hecha desde DelPro, saltea el 27-jul. Antes de
  investigar un día que "da raro", mirar si sus `ParlorSession` son
  correlativas con las del día anterior.

## WhatsApp: se probó migrar de Twilio a la Cloud API de Meta, y se volvió atrás (23-24/08/2026)

Se había reemplazado `whatsapp.py` (Twilio, de pago) por la API oficial de
Meta (WhatsApp Cloud API, nivel gratuito) — mismo canal "whatsapp" en
`_CANALES_MOD`, misma interfaz (`configurado()`/`enviar()`/`WhatsappError`).
El plan era mandar por PLANTILLA (no texto libre) porque Cloud API solo deja
texto libre dentro de las 24hs de que el destinatario escribe primero, y
estas alertas se disparan solas — sin plantilla fallarían casi siempre.

**Se volvió a Twilio.** El bloqueo fue ANTES de llegar a probar nada del
código: en la consola de Meta for Developers (WhatsApp → Paso 1. Probar), el
botón **"Solicitar número de prueba"** no hacía nada — sin error, sin
spinner, sin número asignado, incluso esperando el minuto que la propia
página dice que tarda y refrescando después. Se investigó bastante: la
consola tira errores de CSP por conexiones bloqueadas a dominios ajenos a
Facebook (`*.a.run.app`, `*.on.aws`, típico de una extensión del navegador
inyectando scripts) — pero el mismo problema persistió en una ventana de
incógnito sin extensiones, así que NO era eso. La causa real nunca se
identificó (¿la cuenta empresarial "Lactia" recién creada necesita algún
paso de verificación antes de poder pedir un número de prueba? ¿un problema
puntual del lado de Meta? no se llegó a confirmar). Se decidió no seguir
perdiendo tiempo ahí y volver a Twilio, que ya se sabe que funciona.

**Si se retoma en el futuro**: el código de la integración con Cloud API
(plantilla, `whatsapp._texto_para_plantilla()`, endpoint de Graph API) está
en el commit `a47c4ab` — se puede recuperar de ahí en vez de rehacerlo. Vale
la pena probar el camino de **"Paso 2. Configuración de producción"**
directamente (cargar un número propio, sin pasar por el número de prueba
gratuito), que es un flujo distinto en la consola y podría no toparse con el
mismo bloqueo. `whatsapp.py`, `app.py` y INSTALL.md ya están revertidos a
Twilio (commit siguiente a este).

## Resumen del Tablero en HTML por correo (23/08/2026)

El resumen periódico (`tablero.texto_resumen`) usa `*negrita*` y emoji de
semáforo (🟢🟠🔴⚪) — funciona bien en WhatsApp/Telegram (ahí sí se
interpreta el asterisco como negrita) pero en un mail de texto plano se veía
mal: el asterisco queda literal, y los círculos de color son un emoji más
nuevo que no todos los clientes de correo renderizan con color (se ven
huecos/grises aunque el dato no sea "sin dato").

**Dos arreglos separados:**
- `correo._texto_plano()` le saca los asteriscos y cambia los círculos por
  `[OK]`/`[ATENCION]`/`[MAL]`/`[SIN DATO]` — se aplica a CUALQUIER mensaje
  que se manda por correo (texto plano), no solo al resumen.
- `tablero.html_resumen(armado, nombre_tambo)` arma una versión HTML del
  MISMO resumen (mismo `armado`, no dispara consultas nuevas) con badges de
  color reales (`<span>` con `background-color`, no emoji) — el color se ve
  siempre, sin depender de la fuente del cliente. `correo.enviar_html(texto,
  html)` manda un mail `multipart/alternative` con las dos versiones; el
  cliente que no puede mostrar HTML cae al texto plano de respaldo.
  `app.py::_enviar_resumen_a_canales_activos` es la única función que llama
  a `enviar_html` — a WhatsApp/Telegram les sigue llegando el texto de
  siempre. Esto es SOLO para el resumen periódico, no para las alertas
  puntuales (temp./UFC/score/incidencias).

**Deliberado: el HTML es de fondo CLARO, no oscuro como el dashboard.** Un
mail HTML oscuro corre el riesgo de que el cliente le aplique su propio modo
oscuro encima y quede con mal contraste — el fondo claro es la opción segura
entre clientes de correo. Sigue usando el azul de marca (`#0072CE`) y los
mismos colores de semáforo que el dashboard (`--lac-ok`/`--lac-warn`/
`--lac-danger` de `lactia-tokens.css`) para mantener la identidad.

## Correo: se verifica el certificado del servidor (24/11/2026)

`correo._mandar` llamaba a `starttls()` SIN contexto, y en Python eso **no verifica nada** (`smtplib` usa `ssl._create_stdlib_context`, que no valida cadena ni nombre): la contraseña de la cuenta y cada mensaje, con el Excel de un informe programado, viajaban sin comprobar con quién se hablaba.
Se vio con un servidor SMTP de prueba con un certificado de nadie: **recibía la contraseña y el mensaje**. Decisión del tambo: arreglarlo. Ahora `correo._contexto_tls()` arma `ssl.create_default_context()` (cadena válida + certificado del servidor al que se llamó, TLS 1.2 o más) y suma el paquete de `certifi` (que ya trae `requests`) al almacén de Windows:
un servidor que casi no navega puede no haber bajado una raíz, y no por eso tiene que dejar de mandar correo. Con Gmail no cambia nada: se verificó el certificado real de `smtp.gmail.com` (TLS 1.3, «Google Trust Services») desde esta PC con Python 3.14 y 3.12, solo conectando y cortando (sin usuario, sin contraseña, sin mensaje).

* **Un certificado rechazado** es `CorreoError` con un texto claro («El certificado del servidor de correo (host) no es de confianza: <motivo de OpenSSL>. El mensaje no salió…»), `no_salio=True` y **`reintentable=False`** (volver a probar da lo mismo hasta que se arregle). Falla ANTES de mandar la contraseña. «Probar envío» le muestra ese texto al administrador.
* **Salidas, de la mejor a la peor** (`INSTALL.md`, «Email»): instalar el certificado propio o del proxy en Windows; indicarlo con la variable estándar `SSL_CERT_FILE` (un `.pem`); y como último recurso `SMTP_VERIFICAR_CERTIFICADO=0` (solo un «no» explícito: `0`, `no`, `false`, `falso`, `off`; una errata deja la verificación puesta), que imprime un AVISO una vez por arranque. La variable está en el catálogo del panel de despliegue (`panel_despliegue.CATALOGO`, grupo «Correo»): la prueba de ese catálogo falló en la primera corrida completa por no tenerla.
* La app de Growatt (`growatt-alertas/notificadores.py`) ya usaba `ssl.create_default_context()`: no hacía falta tocarla. Hay copias viejas de `correo.py` en `delpro-analitica - copia (N)/` (respaldos del usuario): no se tocan.
* Pruebas: `tests/test_correo_tls.py` (12): el contexto y los errores con un SMTP de mentira, y un **handshake TLS real** contra un servidor SMTP mínimo en 127.0.0.1 con un certificado generado en el momento con `openssl` (se saltan si no hay `openssl`; se busca en el PATH y en la carpeta de Git para Windows): sin firmar se rechaza y no llega ni la contraseña, con el certificado en `SSL_CERT_FILE` el mensaje sale,
  el certificado tiene que ser del nombre al que se llamó (127.0.0.1 contra un certificado de «localhost» se rechaza), y apagada a propósito manda igual.
* **Qué puede pasar al actualizar en SERVER-DELPRO**: si el servidor tiene INSPECCIÓN de TLS (un firewall que cambia los certificados), el correo empieza a fallar con ese mensaje hasta instalar el certificado del firewall (o, en el peor caso, apagar la verificación). Los demás canales (Telegram, WhatsApp) no cambian.

## Instancia única de servidor.py (23/08/2026)

En SERVER-DELPRO se detectó un pico de ~85 mensajes de Twilio en un rato
corto, sin que nadie lo disparara a mano. Se investigó a fondo del lado de
Windows (estado stale del Programador de tareas, tareas duplicadas —
revisando tanto `Execute` como `Arguments`—, carpeta de Startup, reinicio
por falla, trigger repetitivo, contenido de `iniciar.bat` byte a byte contra
el repo) y en ningún punto se encontró una causa concluyente: se vieron dos
procesos `servidor.py` vivos al mismo tiempo, arrancados casi en el mismo
segundo. Se decidió no seguir persiguiendo la causa exacta de Windows y
proteger la app a nivel de aplicación: si ya hay una instancia corriendo,
la nueva se cierra sola en vez de arrancar un segundo ciclo de alertas.

**Primer intento (DESCARTADO): bindear un socket propio sin `SO_REUSEADDR`
como prueba de "puerto ocupado".** Funciona en Linux pero NO es confiable en
Windows: se probó en vivo con dos instancias sobre un puerto descartable y la
"segunda" instancia no solo no detectó el conflicto — **le robó el puerto a
la primera** (quedó escuchando ella, la primera dejó de responder). Es un
comportamiento de Windows conocido: sin `SO_EXCLUSIVEADDRUSE` en el socket
que ya está en `LISTEN`, otro proceso puede bindear (y hasta reemplazar) ese
mismo puerto aunque ninguno de los dos use `SO_REUSEADDR`. Un probe de socket
normal, que es la técnica típica en Linux/mac, no sirve acá.

**Solución final: lock de archivo con `msvcrt.locking`** (`servidor.py`,
`_tomar_lock_de_instancia_unica`) — abre (o crea) `.servidor.lock` en la
carpeta del proyecto y le pide un lock exclusivo no bloqueante
(`LK_NBLCK`). Si otro proceso ya lo tiene abierto, tira `OSError` al toque.
El descriptor se guarda en una variable global y NUNCA se cierra a propósito
mientras el proceso vive — Windows libera el lock solo cuando el proceso
termina (incluso si se lo mata con `Stop-Process -Force`), así que no hace
falta borrar el archivo a mano entre reinicios. `.servidor.lock` está en
`.gitignore` (es puro estado de runtime, no contenido).

**Orden del chequeo, también importante**: el lock se toma ANTES de
`from waitress import serve` / `from app import app`, no después. Ese import
es pesado (Flask entero) y arranca hilos de fondo al cargarse — entre ellos
el ciclo de alertas de las 8:00/20:00 (`_bucle_alertas_whatsapp`). Si el
chequeo fuera después del import, una instancia duplicada quedaría viva ese
rato largo con su propio hilo de alertas ya corriendo antes de detectar el
conflicto y cerrarse — exactamente el problema que esto tiene que evitar,
solo que retrasado en vez de prevenido.

Verificado en la práctica (puerto descartable, no el 5310): segunda
instancia se cierra en ~140ms con el mensaje correcto, sin tocar el puerto
de la primera; al matar la primera el lock se libera y una tercera instancia
arranca normal.

La causa de fondo del lado de Windows (por qué se lanzaban dos procesos casi
al mismo tiempo) sigue sin identificarse — esto es una mitigación a nivel de
aplicación, no un diagnóstico. Si vuelve a pasar, revisar si el lock evitó
el doble envío (buscar en el log si hubo un intento rechazado).

## Parámetros Reproductivos y Calibración de Objetivos: movidos a Configuración (24/08/2026)

Pedido del usuario: esas dos pestañas, dentro de "🧬 Análisis Reproductivo",
eran configuración del tambo (parámetros que se pisan una vez y quedan; metas
que se cargan una vez y quedan), no un análisis que se mire seguido — no
tenían por qué competir por lugar con las siete pestañas de análisis de
verdad (Resultados, Indicadores de Preñez, Performance, etc.).

Se movieron sin tocar el backend ni las funciones que las llenan
(`cargarParametros`/`cargarMetas`, `pm-*`/`repro-metas-*` por id): solo
cambiaron de padre en el HTML, de `#page-repro` a `#page-configuracion`, y
pasaron a ser dos pestañas más de `#config-tabs` (⚙ Configuración / 🚦
Tablero / 📋 Check-list / 🧬 Parámetros Reproductivos / 🎯 Calibración de
Objetivos) en vez de paneles de `#repro-tabs`. Como las otras tres tarjetas
de Configuración, cargan sus datos de una sola vez al entrar a la página
(`cargarConfiguracion()`), no al tocar la pestaña — mismo patrón ya usado
ahí, distinto del de Análisis Reproductivo (que carga cada pestaña recién al
seleccionarla, por ser consultas pesadas).

**Análisis Reproductivo ahora arranca en "Resultados"** (antes arrancaba en
Parámetros porque era la única consulta liviana —20 filas— y abría la
página al instante; las demás son pesadas y quedan detrás del botón "▶
Calcular..." de `activarAPedido`). Resultados usa el mismo mecanismo de
carga diferida que ya tenían las otras pestañas pesadas, así que la página
sigue abriendo al instante — ya no por tener una pestaña liviana adelante,
sino porque ninguna pestaña que queda carga sola al entrar.

## Horario de alertas configurable: días de la semana + hasta 5 avisos por día (24/08/2026)

Antes `ALERTA_HORARIOS = (8, 20)` era una constante fija en `app.py`: revisaba
(y mandaba resumen del Tablero) todos los días a las 8:00 y 20:00, sin
excepción. El usuario pidió poder elegir qué días de la semana y hasta 5
horarios por día. Se agregó a `config_alertas.py` (el mismo archivo
`alertas_canales.json`, gitignored, que ya guardaba qué canal está tildado)
una clave `"horario"`: `{"dias": [0..6], "horas": ["08:00", "20:00", ...]}`
— `dias` con `0=lunes` igual que `datetime.weekday()`, `horas` como strings
`HH:MM` (no solo la hora: se probó en el navegador y truncar a la hora
redondeaba silenciosamente "06:30" a "06:00", un bug real que se corrigió
antes de darlo por terminado). Sin guardar nada, o con algo inválido,
`config_alertas.horario()` cae al comportamiento de siempre (todos los días,
8:00 y 20:00).

**Se aplica a las DOS cosas que ya compartían el mismo ciclo de fondo**
(alertas de umbral — temp./UFC/score/incidencias — y el resumen periódico
del Tablero): es el mismo horario para ambas, a propósito, para no armar un
segundo scheduler — mismo criterio que ya se había usado al sumar el resumen
del Tablero al ciclo existente en vez de uno aparte.

**La tarjeta "🔔 Alertas" entera se movió del Dashboard a ⚙ Configuración ›
🚦 Tablero de Diagnóstico** (24/08/2026, pedido explícito del usuario después
de ver el control por primera vez): canales (WhatsApp/Telegram/Email),
"Probar envío" y el horario, todo junto, como una segunda tarjeta debajo de
los límites del Tablero — no una pestaña nueva, las dos tarjetas comparten
la pestaña "tablero" de `#config-tabs`. El Dashboard ya no muestra el estado
de alertas. Se carga igual que las demás tarjetas de Configuración, de una
sola vez en `cargarConfiguracion()` (antes se cargaba al entrar al
Dashboard). El texto de arriba de la tarjeta ("Revisa todos los días a
las...") sigue siendo dinámico, armado con lo guardado.

**El ciclo de fondo se despierta solo cuando cambia el horario**
(`_horario_alertas_cambiado`, un `threading.Event`), en vez de esperar a que
se cumpla el horario VIEJO para recién ahí notar el cambio y calcular el
nuevo. Sin esto, guardar un horario nuevo a las 9:00 con el horario viejo
durmiendo hasta las 20:00 no habría tenido efecto hasta el día siguiente —
el mismo tipo de "guardé y no pasó nada" que ya avisan las notas de
`servidor.py`/Programador de tareas más arriba, evitado acá desde el
diseño en vez de parcheado después.

`_proximo_horario_alertas()` ahora mira hasta 8 días adelante (antes solo
hoy/mañana): con un solo día de la semana habilitado, el próximo horario
válido puede caer casi una semana después.

## Novedades del check-list de control en el resumen de WhatsApp/Telegram/Email (24/08/2026)

Pedido del usuario: poder mandar por el resumen periódico qué fallas y
novedades hubo en el check-list de control (⚙ Configuración › 📋 Check-list
de control tenía cumplimiento/adherencia/ranking en pantalla, pero nada
salía por los canales de alerta).

**No se inventó un criterio nuevo de "qué es una falla"**: `checklist.novedades()`
reusa `checklist._fallas()` (el mismo motor que ya usa el panel en pantalla,
con la regla ya documentada ahí — se mide por DÍA no por sesión, una racha de
días malos SEGUIDOS es UN problema, se cierra con el primer día posterior CON
CARGA sin ningún NO). Separa el resultado en dos listas:

  - **`abiertas`**: fallas sin resolver TODAVÍA. Mira 90 días para atrás (no
    la ventana corta del resumen) para no recortar mal una falla vieja que
    sigue abierta — si se cortara a pocos días, una falla de hace 40 días se
    mostraría como si tuviera 5.
  - **`resueltas`**: se resolvieron en los últimos 2 días (`dias_resueltas`).
    Una falla resuelta hace un mes ya no es noticia — sin este filtro, CADA
    resumen volvería a listar TODO lo que alguna vez se arregló.

`checklist.texto_novedades(datos, nombre_tambo)` / `html_novedades(...)`
son el mismo patrón de par texto+HTML que `tablero.texto_resumen`/
`html_resumen` (badges de color reales en el HTML, texto con emoji para
WhatsApp/Telegram, `None` si no hay nada que contar).

**Un solo tilde, no uno por tarea.** A diferencia del Tablero (donde cada
indicador tiene su propio "📲 Resumen"), acá no tendría sentido: no son
indicadores independientes, es UN informe de fallas. El tilde vive en
`config_alertas.py` (`checklist_resumen_activo()`/`set_checklist_resumen()`,
mismo archivo `alertas_canales.json` que ya guarda canales y horario) y el
control está en ⚙ Configuración › 📋 Check-list de control, con su propio
"Probar novedades ahora" (`/api/checklist/config/probar_resumen`, mismo
criterio que el de Tablero).

`app.py::_revisar_novedades_checklist` se sumó a la MISMA lista de chequeos
del ciclo de alertas (junto con `_revisar_resumen_tablero`) — mismo horario
configurable, sin un tercer scheduler. `checklist.novedades()` lee de
`checklist.db` (SQLite propio), no de DDM, así que no hay caché pesada que
cuidar acá como sí la hay para rutina/incidencias.

Probado con datos sintéticos (sin tocar `checklist.db` ni mandar nada real):
una falla abierta hace 6 días aparece con su comentario; una resuelta hace 2
días aparece con "2 días abierta"; una resuelta hace 4 días queda afuera
(más vieja que la ventana de 2 días); el caso sin nada que contar da `None`
en vez de mandar un mensaje vacío.

## "Preguntale a IA" por WhatsApp (24/08/2026)

Pedido del usuario: además de mandar alertas, poder PREGUNTARLE algo a la IA
de LactIA por WhatsApp — "solo yo por ahora", pero con una lista de números
autorizados armable desde la interfaz para el día que sean más.

**Reusa el agente, no el SQL-a-ciegas.** `/api/preguntar` (SQL generado por
IA) está bloqueado a propósito para tambos de producción (`tambos.es_produccion`).
`/api/agente/preguntar` (`agente.py`, que encadena las mismas herramientas
que ya usa cada pantalla) SÍ corre en producción — es el que se reusa acá
(`agente.responder(pregunta, tambo)`), así que preguntar por WhatsApp
funciona también en La Ponderosa en vivo.

**Cada número autorizado queda atado a UN tambo fijo** (`whatsapp_ia.py`,
JSON gitignored como `alertas_canales.json`/`tablero_umbrales.json`): quien
pregunta no tiene que aclarar de qué tambo habla, y no hay forma de que la
pregunta se cuele para el tambo equivocado. Se eligió esto en vez de "elegís
el tambo en el mensaje" por simplicidad — ver conversación si se quiere
cambiar. Pantalla de alta: ⚙ Configuración › 🤖 IA por WhatsApp (mismo
patrón de tabla editable que 📋 Check-list, pero sin versionado — es una
lista simple que se guarda entera).

**El webhook (`app.py::webhook_whatsapp`, POST `/webhook/whatsapp`) es
público a propósito** (agregado a `_RUTAS_PUBLICAS`, si no el
`before_request` de login lo redirige a `/login` y Twilio nunca recibe una
respuesta útil) — Twilio no tiene sesión. Su seguridad son dos cosas: (1) la
firma `X-Twilio-Signature` (valida con el paquete oficial
`twilio.request_validator.RequestValidator` — la propia documentación de
Twilio dice explícitamente "no implementes tu propia validación de firma", y
con razón: un HMAC mal armado a mano puede fallar en silencio y abrir un
agujero) y (2) que el número de origen esté en la lista de autorizados.

**La firma se valida contra la URL pública fija
(`https://www.analiticastambo.com/webhook/whatsapp`, override por
`LACTIA_URL_PUBLICA`), NO contra `request.url`.** La app corre detrás de
Cloudflare Tunnel sin `ProxyFix` ni manejo de `X-Forwarded-*`, así que
`request.url` ve la URL interna que arma waitress, no la que Twilio
realmente llamó — usarla habría hecho fallar la validación siempre.

**La respuesta le llega a quien preguntó, no al número fijo de alertas.**
`whatsapp.enviar()` ganó un segundo parámetro opcional `destino` (si no se
pasa, sigue usando `WHATSAPP_TELEFONO` como hasta ahora, para no romper las
alertas existentes). El webhook responde en un hilo de fondo
(`threading.Thread`, no en el propio request) porque el agente puede tardar
varios segundos —Twilio no necesita esperar la respuesta real, solo un 204
rápido confirmando que se recibió el mensaje.

**Nueva dependencia: `twilio>=9.0`** (solo por `RequestValidator` — el envío
sigue siendo `requests` directo, sin el SDK, como todo el resto del código).
Hace falta `pip install -r requirements.txt` en cada instalación después de
este cambio, si no el proceso no arranca (`ModuleNotFoundError`).

**Probado end-to-end con mocks** (Flask `test_client`, `agente.responder`/
`whatsapp.enviar`/`agente.api_disponible` reemplazados, sin gastar tokens de
IA reales ni mandar WhatsApp real): firma inválida → 403; firma válida con
número no autorizado → 204 sin llamar al agente; firma válida con número
autorizado → 204, agente llamado con el tambo y la pregunta correctos, y la
respuesta se manda al número que preguntó (no al fijo de alertas). Falta
probar en producción con un mensaje real, una vez cargado el webhook en la
consola de Twilio (ver INSTALL.md).

## Alertas: un solo mensaje por ciclo, no uno por condición (24/08/2026)

Pedido del usuario tras ver ~20 mensajes de WhatsApp/mails en un solo ciclo
de las 8:00: cada carga de CICLA fuera de rango, cada puesto de la rotativa
con incidencias, etc. mandaba su PROPIO mensaje (vía `_avisar_si_nuevo`,
dedup por condición individual — "puesto 21 con incidencias" era una clave
distinta de "puesto 30 con incidencias"). Un día con varios problemas a la
vez eran decenas de avisos sueltos.

**Se sacó `_avisar_si_nuevo` y las cuatro funciones que lo llamaban**
(`_revisar_cicla_whatsapp`/`_revisar_laser_whatsapp`/`_revisar_rutina_whatsapp`/
`_revisar_incidencias_whatsapp`, junto con `_alertas_avisadas`/`_alertas_lock`,
que quedaron sin uso) **y se reemplazaron por `_lineas_alertas_puntuales`**:
UNA línea de texto por tipo (no por condición individual), con la cuenta y
el rango de hoy — "🌡️ CICLA: 3 carga(s) hoy con temperatura sobre el umbral
(7,5 – 17,2°C, umbral 5,0°C)" en vez de tres mensajes, uno por carga.

**Esto cambia la semántica de fondo, a propósito**: antes era "avisame la
PRIMERA vez que aparece cada problema, no de nuevo hasta que se resuelva".
Ahora es un snapshot del día completo en CADA ciclo (8:00/20:00), mismo
criterio que ya tenía el resumen del Tablero y las novedades del Check-list
— si un problema sigue activo, vuelve a aparecer en el próximo ciclo (no se
"pierde" entre el resumen y la alerta puntual), pero no hay forma de saber
del mensaje solo si es nuevo o viene de antes. Fue lo que pidió el usuario
explícitamente (ver conversación) al priorizar UN mensaje por sobre "avisame
solo lo nuevo".

**`_revisar_alertas_whatsapp` arma UN mensaje combinado**, en el orden
pedido: Tablero de Diagnóstico → alertas puntuales (CICLA/La Serenísima/
rutina/incidencias) → Check-list. Si una sección no tiene nada que contar,
se omite (no dice "sin novedades" para cada una) — si NINGUNA tiene nada,
no se manda nada. Un solo `_enviar_resumen_a_canales_activos(texto, html)`
al final, no un envío por sección. El HTML del mail concatena los bloques
de `tablero.html_resumen`/`_html_alertas_puntuales` (tarjeta nueva, mismo
estilo visual: badges de color, fondo claro)/`checklist.html_novedades` —
cada uno ya es un `<div>` autocontenido, así que apilarlos no rompe nada.

Probado con mocks (sin tocar CICLA/La Serenísima/DDM reales): agrega
correctamente varias cargas en una sola línea con el rango de temperatura;
un solo valor no muestra un rango redundante ("55" en vez de "55 – 55");
las tres secciones aparecen en el orden correcto en un solo envío; si no hay
nada que avisar, no se manda nada; si el check-list está desactivado, esa
sección se omite sin afectar al resto.

## Bitácora de incidentes y reparaciones (24/08/2026)

Pedido del usuario, surgido de la propia conversación sobre las alertas de
incidencias: un lugar donde CUALQUIER empleado pueda registrar un incidente
o una reparación, a cualquier hora, fácil desde el celular — a diferencia
del Check-list de control, que tiene agenda fija (por ordeñe/diario/
semanal). `bitacora.py` + `templates/bitacora.html`, mismo patrón que
`/checklist/`: página propia (no vive dentro de `index.html`), mismo login
que el resto de la app pero sin el menú de admin, instalable como PWA
(`/bitacora/manifest.webmanifest` + `/bitacora/sw.js`, scope propio para no
pisar el caché de la app principal ni el del check-list), cola offline en
`localStorage` para cuando no hay señal en la sala, fotos redimensionadas en
el celular antes de subir. Base propia `bitacora.db` + `bitacora_fotos/`,
gitignored, mismo criterio que `checklist.db`.

**A propósito NO tiene la agenda ni el versionado del Check-list**: es una
lista simple (tipo, sector/equipo, puesto opcional, descripción, foto) que
cualquiera agrega en cualquier momento, con un estado abierto/resuelto
explícito (un botón "Marcar resuelto"), no derivado de "la próxima vez que
esa tarea dé OK" como las fallas del check-list.

**Se cruza con la alerta de incidencias de la rotativa** (pedido explícito
del usuario, no una idea mía sin confirmar):
`bitacora.abiertos_por_puesto(tambo)` da `{puesto: fecha del reporte más
viejo abierto}`, y `app.py::_lineas_alertas_puntuales` lo usa para agregar
"ya reportado el DD/MM" al lado del puesto en la línea de incidencias — así
la alerta no repite "puesto 21 roto" como si fuera nuevo cada vez que se
dispara, si ya hay alguien atendiéndolo. Solo cruza por `puesto` (entero);
un registro sin puesto (Usher, Piatinero, etc.) no tiene con qué cruzarse y
no aparece en `abiertos_por_puesto`.

**Sin rol de admin para usarla** (`/bitacora/` y sus `/api/bitacora/*` NO
llevan `@auth.requiere_rol("admin")`, mismo criterio que `/checklist/` y
`/api/checklist/plantilla`/`corrida`): cualquier usuario logueado, admin u
operario, puede cargar y resolver — es justamente pensada para que el
empleado no necesite una cuenta especial. (Desde el 04/12/2026 los usuarios
«Solo check-list» no entran a la Bitácora.)

Probado: validaciones (tipo/sector/descripción/puesto inválidos, todas
rechazadas con `ValueError`/400), dedup por `offline_id` (mismo criterio que
`checklist.guardar_corrida`), foto subida y servida byte a byte igual a la
original, abrir → aparece en `/api/bitacora/abiertos` → resolver → ya no
aparece, doble resolución rechazada, y el cruce con la alerta de
incidencias (puesto con reporte abierto muestra "ya reportado el ...",
puesto sin reporte no) — todo con rutas HTTP reales via el test client de
Flask, no solo las funciones sueltas. Probado también a mano en el
navegador: cargar un registro, verlo aparecer en "Abiertos", resolverlo.

## /api/iot/pantalla: endpoint público para una pantalla ESP32 (25/08/2026)

El usuario quiere mostrar el estado del gateway IoT (lavado/barrido de la
rotativa + sensores de temperatura/humedad) en una pantalla táctil externa
(Waveshare ESP32-P4-WIFI6-Touch-LCD-7B) — un microcontrolador que hace un
`GET` periódico por WiFi, no un navegador con sesión.

**Público a propósito** (sumado a `_RUTAS_PUBLICAS`, mismo criterio que
`/webhook/whatsapp`): un ESP32 no puede iniciar sesión como un usuario. Se
expone lo MÍNIMO — el mismo estado que ya muestra el panel de Monitoreo IoT
(`iot_monitoreo.estado_sistema`/`lecturas_actuales`), sin agregar ninguna
consulta nueva — reempaquetado en un JSON chico y plano (`{estado, desde,
sensores: {clave: {valor, unidad, label}}}`), pensado para parsearse fácil
con la poca memoria de un microcontrolador (`ArduinoJson` o el `cJSON` de
ESP-IDF). Nada de lo que devuelve es sensible (ni animales, ni plata): es
exactamente el mismo dato que ya se ve en el dashboard sin login.

Si el ESP32 termina viviendo en la red del tambo, conviene que apunte a la
IP local de la PC en vez de salir a internet y volver por Cloudflare — más
simple y no depende de que ande la conexión a internet del tambo para ver
un dato que está ahí mismo, en la red local.

## Actuadores/Entradas del gateway M300 en la pantalla ESP32 (28-29/08/2026)

Pedido del usuario: mostrar en la pantalla táctil (ver
`C:\Users\MAXI\CLAUDE\esp32-pantalla-lactia\`) un panel de las 8 entradas
(sensores on/off) y 8 salidas (actuadores) que tiene disponibles el gateway
PUSR M300, con botones para activar las salidas manualmente.

**Las salidas son PULSADORES, no llaves.** Tocar una activa la salida un
ratito (`iot_lavado.DURACION_PULSO_S = 0.5`) y se suelta sola — mismo
concepto que un botón de arranque de un tablero real, más seguro que dejar
una salida prendida indefinidamente desde una pantalla que no ve el equipo.
La pantalla pide CONFIRMACIÓN (tocar dos veces) antes de mandar el pulso,
justamente por controlar equipos físicos reales.

> **Esto vale para el BOTÓN de la pantalla, y desde los comandos de voz ya
> no vale para la salida en sí**: un "prender bomba de agua" dicho en voz
> alta la deja SOSTENIDA hasta que alguien pida apagarla. Ver "Comandos de
> voz Jarvis" al final de este archivo.

**`iot_lavado.py` es el ÚNICO dueño de la conexión Modbus al M300** — antes
solo sondeaba 2 entradas (lavado/barrido), ahora sondea las 8
(`CANALES` en ese archivo) y además revisa una tabla `comandos_actuador`
en cada ciclo para ejecutar pulsos pedidos desde la pantalla. `app.py` NO
abre su propia conexión Modbus: solo ENCOLA el pedido en esa tabla
(`iot_monitoreo.solicitar_pulso`) — abrir una segunda conexión TCP en
paralelo se arriesgaba a pisarse con el polling continuo.

**El endpoint que activa un actuador (`POST /api/iot/pantalla/actuador`) se
bloquea si el pedido llega por el túnel de Cloudflare** (chequea el header
`CF-Connecting-IP` que agrega cloudflared) — a diferencia de
`/api/iot/pantalla`/`/historico`/`/io` (de solo lectura, públicos sin
restricción), activar un equipo real desde fuera de la red del tambo es un
riesgo que no vale la pena. Decisión explícita del usuario entre tres
opciones (token propio / solo LAN / las dos) — eligió solo LAN.

**Nombres personalizados de cada canal, desde la web** (⚙ Configuración ›
🔌 Entradas/Salidas, 29/08/2026): `iot_canales.py` guarda
`{clave: nombre}` en `iot_canales_nombres.json` (gitignored, mismo
criterio que `alertas_canales.json`) — deliberadamente SIN import de
`iot_monitoreo`/`iot_lavado` (que sí lo importan a él) para no armar un
ciclo; la lista de claves válidas está declarada ahí mismo. Dejar el campo
vacío en la tabla de la web vuelve al nombre genérico ("Entrada 3",
"Actuador 1"), no hace falta borrar una fila. `iot_monitoreo.panel_io()`
aplica estos nombres por encima de `ENTRADAS_PANEL`/`SALIDAS_PANEL` — tanto
la pantalla ESP32 (que lee `/api/iot/pantalla/io`) como cualquier pantalla
web futura ven el nombre que cargó el tambo, sin tocar código.

> **Actualización (22/11/2026): hasta 32 entradas analógicas, 32 digitales y 32 salidas, las tres con nombre propio y numeradas del 1 al 32.**
> `iot_canales.py` es ahora LA lista de canales (`ENTRADAS_DIGITALES`, `ENTRADAS_ANALOGICAS`, `SALIDAS`) y de ahí la toman `iot_lavado`
> (`CANALES`, `ACTUADORES`), `iot_sensores.ENTRADAS`, `iot_analogicas.CANALES`, `lavado_programa.RELES_VALIDOS` y `voz_comandos.ACTUADORES_VALIDOS`.
> Las claves de siempre no cambian (la entrada digital 1 sigue siendo `lavado_rotativa`, la 2 `barrido_rotativa`, después `di_3`..`di_32`; `ai_1`..`ai_32`;
> `do_1`..`do_32`): están en el historial y en los sensores guardados. La dirección Modbus es el número menos uno (solo comprobado con DI01/DI02 y DO11 =
> bobina 0). **32 es el tope que se puede nombrar y asignar, no lo que el hardware tiene**: el M300 solo expone los puntos que se cargan en su tabla de mapeo
> y consultar uno que no existe da «Illegal Data Address». Por eso `iot_lavado.canales_a_leer()` consulta únicamente lavado, barrido, las entradas con un
> sensor asignado y las que tienen nombre (antes leía siempre las 8; ahora una DI3..DI8 sin sensor ni nombre ya no se consulta), y
> `iot_lavado.actuadores_en_uso()` — las 8 salidas de siempre, las nombradas, las de una etapa del lavado y las sostenidas o con apagado pendiente por voz —
> es lo único que se apaga al arrancar y se recorre en cada ciclo de voz (si no, el apagado de seguridad de arranque daría «no se pudo confirmar» por 24 salidas que
> no existen). Un nombre repetido solo se rechaza dentro del mismo grupo (una entrada y una salida sí pueden llamarse igual). Una entrada se ve con su nombre
> propio, o el de su sensor, o «Entrada N». **La pantalla ESP32 sigue recibiendo solo las primeras 8 entradas y 8 salidas** (`panel_io(maximo=8)` en
> `/api/iot/pantalla/io`): su firmware tiene 16 tarjetas fijas y un buffer de respuesta, y más datos lo romperían. Pruebas: `tests/test_iot_canales.py`.

**Pendiente, y es una decisión del tambo, no del código**: qué actuador
físico va en cada una de las 8 salidas todavía no está definido — hoy son
genéricas y no hay ningún cable conectado a la mayoría. Activar un pulso en
una salida sin nada conectado no hace nada (ni bueno ni malo); antes de
cablear algo de verdad ahí, confirmar qué dirección Modbus (0 a 7, ver
`iot_lavado.ACTUADORES`) corresponde a qué salida física del M300.

**Direcciones Modbus de DI3-DI8/DO1-DO8: asumidas por convención, NO
verificadas contra el M300 real.** El código asume numeración secuencial
(DI*n* física = dirección *n-1*, mismo criterio ya confirmado para DI1/DI2
-- lavado/barrido, ver el comentario de `CANALES` en `iot_lavado.py`). Es
la convención más común en estos gateways, pero nunca se probó para el
resto de los canales porque no hay nada cableado todavía. Antes de confiar
en una entrada/salida nueva (DI3 en adelante, cualquier DO), conviene
confirmarla contra la config web del M300 (si el tambo tiene acceso) o
probarla en el lugar con un jumper/botón y mirar qué tarjeta prende en la
pantalla -- no asumir que el número de la tarjeta es el terminal físico
sin haberlo visto andar una vez.

## Mapa Modbus por canal del equipo principal (23/11/2026)

Etapa 1 de 4 de `docs/superpowers/specs/2026-11-23-iot-origenes-design.md` (plan: `docs/superpowers/plans/2026-11-23-iot-origenes-etapa-1.md`).
Antes, la función Modbus, la dirección y el unit ID de las entradas digitales y las salidas del M300 estaban escritos en
`iot_lavado.py` (`read_discrete_inputs(n-1)`, `write_coil(n-1, device_id=1)`) y solo las analógicas se editaban. Ahora cada entrada
digital y cada salida se edita en ⚙ Configuración › 🔌 Entradas/Salidas › «Dónde está cada canal en el equipo (mapa Modbus)»
(`GET/POST /api/iot/mapa`, admin).

**`iot_mapa.py`** (solo importa `iot_canales`): guarda en `iot_mapa.json` (en `.gitignore`, escritura atómica) **únicamente lo que el
tambo cambió**; lo demás es el valor de siempre (entrada n = `discrete_input` en la dirección n-1, salida n = `coil` en la n-1,
unit ID 1, pulso 0,5 s). **Sin archivo, el gateway hace las mismas llamadas Modbus de antes**: lo fija
`tests/test_iot_lavado_mapa.py::TestSinMapa`. `iot_lavado.procesar_entradas` y las salidas lo vuelven a leer en cada ciclo, así que un
cambio se toma **sin reiniciar** (la IP y el puerto siguen pidiendo reinicio). Un archivo roto cae a los valores de fábrica.
`CANALES` y `ACTUADORES` de `iot_lavado` quedan como la forma de fábrica.

  * Funciones de una entrada: `discrete_input`, `coil`, `input_register`, `holding_register`. Las de registro cuentan como activas
    con un valor distinto de 0 (un registro). Un error o una respuesta sin datos NO es «apagado»: el canal conserva su estado.
  * Las salidas solo escriben bobinas (`write_coil`). `modo` pulso/sostenida, `write_register`, `tipo_dato` y `factor`/`offset`
    quedan para las etapas siguientes.
  * Notación Modicon: `discrete_input` 10001–19999, `input_register` 30001–39999 y `holding_register` 40001–49999 se convierten
    (`10001` se guarda como `0`). Los `coil` y las salidas no se convierten (1 a 9999 son direcciones válidas).
  * Dos canales no pueden usar el mismo punto: entradas por (unit ID, función, dirección), salidas por (unit ID, dirección). El
    mensaje nombra los dos. Validación al guardar: dirección 0–65535, unit ID 1–247.
  * **`PULSO_MAX_S = 10` es un tope técnico, no un umbral del tambo**: el pulso se hace con `time.sleep` dentro del ciclo de 3 s del
    gateway y lo frena (lavado automático y voz incluidos) mientras dura.
  * «Contacto NC» de la entrada se suma al del sensor (`entradas_invertidas`): si los dos están tildados se anulan.

**Cambiar el mapa con una salida prendida (revisión final).** Las salidas sostenidas (lavado automático, voz) se prenden y se apagan
en ciclos distintos: `iot_lavado._escribir_reles` recuerda en `_encendidas` dónde se prendió cada una y el apagado va TAMBIÉN a esa
bobina si el mapa cambió. **Límite conocido**: esa memoria vive solo en el proceso; si `iot_lavado.py` se reinicia con una salida
sostenida y el mapa cambió, el apagado de arranque usa el mapa nuevo. Conviene no editar el mapa mientras hay un lavado o una salida
sostenida por voz. Un archivo `iot_mapa.json` tomado un instante (en Windows, mientras Flask lo reemplaza) se reintenta y, si sigue
tomado, se usa lo último que se leyó bien; uno que deja dos canales en el mismo punto cae a fábrica (con aviso en el log).
Menores diferidos de esa revisión: el POST acepta un cuerpo sin las dos claves (`{}` borra el mapa), no hay pulso mínimo, y un
número inválido en un campo de la pantalla se guarda como «fábrica» sin avisar.

**NO se probó contra el M300 real.** Las pruebas usan un cliente Modbus de mentira. Hacerlo con un jumper en una entrada
(mirando que cambie la tarjeta) y con un pulso en una salida sin nada conectado, antes de cargar un mapa distinto al de fábrica. La
pantalla se verificó en el navegador (guardar, rechazo por dirección repetida, volver a fábrica). Etapas siguientes: más de un
equipo Modbus, origen HTTP de solo lectura (ESP32 / ChirpStack) y comandar un ESP32.

**Botón «Probar» de cada salida (24/11/2026).** En la tabla «Salidas» del mapa hay un botón por fila que manda UN pulso a esa salida
(`POST /api/iot/mapa/probar`, admin). Es lo que se usa al cablear, para ver que la bobina y el unit ID cargados mueven el relé que
corresponde. Reglas, todas con test (`tests/test_iot_probar_salida.py`):
  * **Usa el mapa YA GUARDADO** (es lo que lee `iot_lavado.py`): una fila con cambios sin guardar tiene el botón apagado, con el motivo en el
    texto flotante. Pide confirmación con bobina, unit ID y largo del pulso.
  * **Solo desde la red del tambo**, igual que el botón de la pantalla ESP32: lo que llega por el túnel (`CF-Connecting-IP`) se rechaza con 403.
    Por `www.analiticastambo.com` no anda; hay que entrar por `http://192.168.1.200:5310`.
  * **No pulsa una salida que está en uso**: un pulso es «prender, esperar, apagar», y el apagado final cortaría una etapa del lavado
    automático o una salida sostenida por voz (o con un apagado de voz pendiente). Contesta 409 con el motivo. **El botón de la pantalla
    ESP32 (`/api/iot/pantalla/actuador`) no tiene esta guarda**: sigue como antes.
  * Solo ENCOLA (lo ejecuta `iot_lavado.py`, ciclo de ~3 s). La pantalla espera hasta 20 s mirando `GET /api/iot/mapa/probar/<id>` y muestra
    «ok» o el error del equipo. Si el gateway no lo toma, `DELETE` del mismo pedido lo retira (queda `resultado = 'cancelado'`): un pedido de
    prueba no se dispara minutos después, cuando el gateway vuelva.
  * Probado en el navegador con un servidor aislado y el gateway simulado; **no contra el M300 real**.

## Vueltas por hora (rotativa) y mangadas por hora (convencional) (25/11/2026)

Pedido del tambo: medir cuántas veces por hora se renueva la sala. Dos tarjetas del Tablero de Diagnóstico (grupo Ordeño) —`vueltas_hora`
y `mangadas_hora`— y, en Rendimiento Sala, una tarjeta («Vueltas/Mangadas por hora (promedio)») y el gráfico `#rend-vueltas` (línea del
ritmo por sesión sobre las barras de cuántas fueron). Cada indicador declara `sala` en `tablero.INDICADORES` y **cada tambo ve solo la
suya** (`tablero.aplica`; `armar(..., sala=)` y `catalogo(sala)`; sin decir la sala se ven todas). Ambas llevan al gráfico con `ancla`.

  * **Cuenta**: `rotaciones_por_hora` de cada sesión (`rutina._resumen_sesion_rendimiento`) = `n_rotaciones` ÷ las MISMAS horas que ordeños/hora
    (primera vaca colocada a última retirada). El promedio entre sesiones es simple, igual que ordeños/hora y litros/hora, y lo comparten
    la tarjeta del tablero y la de la pantalla (`rutina.promedio_rotaciones_por_hora`).
  * **Rotativa: exacto.** `n_rotaciones` es `CMSDeviceVisit.BatchOrRotation` (ya era así). Medido en la copia local de La Ponderosa, 22 al
    29/07/2026: 21 a 25 vueltas por ordeño, **4,4 a 5,5 vueltas/h**, ~68 vacas por vuelta.
  * **Convencional: se cambió cómo se cuenta una mangada.** Antes `salas.convencional._rotaciones_tandas` contaba los (`SideNo`, `BatchNo`) distintos y
    ese bloque se fragmenta: el 11/08/2026 daba 35, 30 y 27 en tres ordeños parecidos. Ahora **una mangada es cada vez que un lado se llena**: se unen
    los tramos con al menos una vaca puesta y se corta cuando el lado queda vacío `rutina.UMBRAL_HUECO_MIN_S` (20 s) o más (el mismo criterio de
    `_vacios_por_lado`). Da 30, 30 y 27 (26 a 30 vacas por mangada, los 30 puestos de un lado) = **~5,5 mangadas/h**. Sin horas de colocación y fin
    cae a contar tandas, como antes. **Esto también cambia la columna «Rotaciones» de Rendimiento Sala en la convencional.**
  * **Umbrales de partida, no metas del tambo**: vueltas verde 5 / rojo 4; mangadas verde 6 / rojo 4,5 (ajustables en ⚙ Configuración como los demás).
    La rotativa promedia ~4,9, o sea que arranca en verde justo en el límite.
  * **Sin verificar**: la convencional se midió en UNA fecha de La Martina (11/08/2026, la copia local no llega más lejos); mirar otros días y
    San José en SERVER-DELPRO antes de dar la cifra por buena. Las pantallas se probaron en el navegador con respuestas simuladas con esos valores
    (la copia local de La Martina rechaza al usuario `delpro_lectura` y la de La Ponderosa tarda más que el timeout en frío).
    Pruebas: `tests/test_vueltas_mangadas.py`.
  * Cambio aparte, mismo commit: la tarjeta «Recuento de UFC» pasó del grupo Sanidad a **Calidad** (las de RCS siguen en Sanidad).

**Para correr toda la suite**: `python -m unittest discover -s tests -t .` NO funciona (`tests` no es un paquete). Con `-s tests` suelto,
la corrida combinada termina con un error de `tkinter` («main thread is not in main loop») en las pruebas del panel de despliegue
antes de imprimir el resumen; corriendo cada módulo por separado (`python -m unittest tests.test_xxx`) los 44 pasan.

## Orígenes HTTP de datos: un ESP32 o ChirpStack que MANDA lecturas (23/11/2026)

Etapa 3 de 4 de `docs/superpowers/specs/2026-11-23-iot-origenes-design.md` (plan: `docs/superpowers/plans/2026-11-23-iot-origenes-etapa-3.md`).
Protocolo y ejemplos para quien programa el equipo: `docs/iot-ingreso-http.md`. En ⚙ Configuración › 🔌 Entradas/Salidas, la tarjeta
«Otros equipos que mandan datos por HTTP» (entre el mapa Modbus y «Sensores del tambo»).

**Cómo encaja sin tocar el panel.** `iot_ingreso.recibir` escribe en las MISMAS tablas de `iot_sensores.db` que `iot_lavado` (`digitales_estado`,
`eventos_di`, `lecturas_sensor`), así que el panel, el historial, los colores y los avisos no saben de dónde viene una lectura. Un canal
digital de un origen es una entrada más (`<id>.<canal>`, por ejemplo `esp32.puerta`) que se asigna a un sensor digital como cualquier otra; un canal
analógico alimenta directamente un sensor del catálogo (no pasa por las 32 entradas del M300). El equipo principal es el origen `principal`
y no se guarda: sin `iot_origenes.json` TODO se comporta como antes (lo fijan las suites IoT existentes).

  * **`iot_origenes.py`** (estado en `iot_origenes.json`, fuera de git): orígenes, canales y token. NO importa `iot_sensores`/`iot_monitoreo` (ellos lo
    importan a él): lo que necesita del catálogo se lo pasan por parámetro (`guardar_origen(..., sensores_analogicos, sensores_ocupados, entradas_en_uso)`).
    El `id` sale del nombre al crear y no cambia nunca. Topes técnicos: 20 orígenes, 32 canales, clave de canal `[A-Za-z0-9_-]{1,40}`.
    **Solo entradas**: un canal `salida` se rechaza («todavía no manejan salidas»; eso es la etapa 4).
  * **Token**: `secrets.token_urlsafe(32)`, se muestra UNA vez al crear o regenerar; en disco solo su SHA-256; `hmac.compare_digest`. Token malo, sin token y
    origen inexistente contestan el MISMO `403` (y `token_valido` compara igual contra un hash de relleno), y 5 fallos seguidos desde una IP la bloquean 10
    minutos (`auth`, con una clave propia `iot:<ip>`: no toca el login). Cabecera `X-Token`; **`?token=` solo en orígenes `chirpstack`** (queda en la URL).
  * **`POST /api/iot/ingreso/<id>`** es público (el prefijo lleva la barra final: `/api/iot/ingresoX` no queda abierto) y se defiende solo con el token. Tope de
    65.536 bytes (413), acepta JSON sin `Content-Type`, 400 (nunca 500) con un cuerpo que no es un objeto o con `lecturas` que no es un objeto, y el error
    queda en el estado del origen (se ve en la tarjeta). `?event=` es el evento de ChirpStack.
  * **Reglas de `recibir`** (`tests/test_iot_ingreso.py`): analógico = `crudo × factor + offset`; NaN, infinito, texto, booleano en un analógico, texto en un
    digital y canales no declarados cuentan como `ignorados`, no son un error. Hora ISO 8601: con zona se pasa a hora local, **inválida o EN EL FUTURO se
    reemplaza por la del servidor** (un reloj roto no clava el último estado en el futuro), en el pasado se respeta. Una lectura digital más vieja que el estado
    guardado se ignora. Dos lecturas analógicas a menos de 30 s (en cualquier orden) guardan una. Un lock de módulo evita `eventos_di` duplicados.
  * **La ventana de «Sin datos» es por origen** (`ventana_lectura_min`, **obligatoria y sin valor por defecto**: la sabe el tambo, un número nuestro marcaría
    mudo a un nodo lento o taparía uno caído). El equipo principal conserva sus 30 minutos. `lecturas_actuales` pide `iot_origenes.ventanas()` una vez por
    llamada. El ITH conserva la ventana de siempre.
  * **Un sensor atado a un origen no desaparece en silencio**: `iot_sensores.cargar()` conserva una entrada con forma de origen (`x.y`) aunque el origen ya
    no exista (queda «Sin datos», y el editor la muestra como «⚠ … (ya no existe)»); `guardar()` sí es estricto. No se puede sacar un canal digital ni eliminar un
    origen que un sensor usa, ni borrar del catálogo un sensor analógico que un canal alimenta, ni asignarlo además a una entrada del M300.
  * **ChirpStack NO está confirmado.** La documentación oficial de su HTTP integration no muestra cómo mandar una cabecera propia ni lista el campo `object` (el
    payload ya decodificado) del evento `up`; solo `data` en base64. Por eso se acepta `?token=` y un `up` sin `object` da un error legible («falta el códec en
    ChirpStack»). **Probar con un ChirpStack real antes de usarlo**; el formato `generico` (ESP32) es el confirmado por las pruebas. Con `?token=`, un registro
    intermedio (Cloudflare, un proxy) ve el token: conviene que ChirpStack hable con LactIA por la red local.
  * **No hay máximo de antigüedad para la hora**, salvo una: **anterior a la creación del origen** se reemplaza por la del servidor (un ESP32 sin NTP manda 1970 y
    quedaría «sin datos» con la tarjeta diciendo que recibe bien). Un reloj roto que cae entre la creación y hoy deja lecturas con fecha vieja (el «último valor» no
    se rompe, se ordena por fecha).
  * **Bloqueo por IP**: la clave es una tupla `("iot", ip, balde)` (el login usa texto: no puede llenarla); el balde es `crc32(id pedido) % 64`, exista o no el origen. **No** se clavea por «origen
    existente»: así probar ids distinguiría los que existen (uno inexistente bloquearía distinto), y con ids inventados la tabla crecería sin límite. Un ChirpStack que atiende varios
    orígenes casi nunca comparte balde (1 de 64). Las cabeceras
    `CF-Connecting-IP`/`X-Forwarded-For` solo se creen si la conexión viene de `127.0.0.1` (el túnel de Cloudflare corre en la PC); un equipo de la LAN se identifica por su
    IP real. **El login (`auth.ip_cliente`) sigue creyéndolas siempre**: un equipo de la LAN puede bloquear a otro de LOGIN poniendo esa cabecera. Es de antes de esta etapa.
  * **ChirpStack: una Application = un origen.** LactIA ignora `deviceInfo`: dos nodos que mandan las mismas claves en la misma Application se pisan (el sensor muestra el último
    uplink). Hay que usar una Application por nodo o claves distintas. Un `up` de `fPort` 0 (solo comandos MAC) se ignora sin error; join/status no cuentan como recepción.
  * **El ITH** está mudo si cualquiera de sus dos datos (`temp_ambiente`, `hum_ambiente`) lo está, cada uno con la ventana de su origen (`_dato_limitante`).
  * **Estado propio**: al eliminar un equipo se borra su estado derivado (`iot_ingreso.olvidar`: último valor, contadores, latido) pero NO `eventos_di` ni `lecturas_sensor`
    (el historial de sus sensores). Un `iot_origenes.json` ilegible se aparta como `iot_origenes.json.roto-<fecha>` antes de crear otro (nunca se pisa).
  * **Límites conocidos (revisión final, no resueltos)**: la ruta contesta `503` si el gateway tiene la base tomada más de 5 s; `GET /api/iot/origenes` abre una conexión
    SQLite por canal (con 20 orígenes × 32 canales serían cientos: no es el caso real); dos administradores guardando a la vez pueden asignar el mismo sensor a una entrada
    del M300 y a un canal de origen (tres archivos, tres locks); con `iot_origenes.json` perdido no se puede guardar «Sensores del tambo» hasta reasignar cada sensor huérfano
    (es visible, no silencioso).

**NO se probó con un ESP32 ni un ChirpStack reales.** Las pruebas son con el `test_client` de Flask y datos de mentira; la pantalla se verificó en el navegador.
Un ESP32 dentro de la red del tambo tiene que apuntar a la IP de la PC del servidor, no al nombre público.
**Pruebas** (una por módulo): `python -m unittest tests.test_iot_origenes tests.test_iot_ingreso` (cada una en su comando), `tests.test_iot_origenes_integracion`,
`tests.test_iot_origenes_api`, más las IoT de siempre (`test_iot_sensores`, `test_iot_digitales`, `test_iot_analogicas`, `test_iot_estados`, `test_iot_avisos`,
`test_iot_alarmas_tablero`, `test_iot_vumetros`, `test_iot_mapa`, `test_iot_lavado_mapa`, `test_iot_canales`) y `test_ups_api`.
**Reiniciar `iot_lavado.py` no hace falta para RECIBIR datos** (el ingreso lo hace el servidor web) pero sí para que el gateway tome un catálogo de sensores nuevo; no hacerlo en pleno lavado.

## Más de un equipo Modbus: otros PLC o gateways, solo lectura (23/11/2026)

Etapa 2 de 4 de `docs/superpowers/specs/2026-11-23-iot-origenes-design.md` (plan: `docs/superpowers/plans/2026-11-23-iot-origenes-etapa-2.md`). El tambo declara en
⚙ Configuración › 🔌 Entradas/Salidas (la misma tarjeta de los equipos HTTP) otros equipos Modbus TCP que **LactIA consulta**: IP, puerto (502), unit ID (1) y, por canal, función
(`discrete_input`, `coil`, `input_register`, `holding_register`), dirección (también en notación Modicon: 10001, 30001, 40001), unit ID propio, tipo de dato (analógicos: `uint16`,
`int16`, `float32_ab_cd`), factor/offset, contacto NC y sensor. Es un segundo `tipo` (`modbus_tcp`) dentro de `iot_origenes.json`; sin ninguno guardado el gateway hace las mismas
llamadas de siempre al M300 (lo fija `tests.test_iot_lavado_mapa`). **Solo entradas**: un canal `salida` se rechaza; el lavado automático, la voz y la pantalla ESP32 siguen siendo del principal.

  * **`iot_lavado.ConexionesModbus`**: un cliente por equipo, en `main` DESPUÉS del ciclo del principal. Relee la lista en cada ciclo (equipo nuevo, canal que se saca, host o puerto
    cambiado: se toman sin reiniciar y el cliente viejo se cierra). Lee todo lo que el equipo declara. Escribe en las mismas tablas que el principal (`digitales_estado`, `eventos_di`,
    `lecturas_sensor`) con la clave `<id>.<canal>`, así que panel, historial, avisos y la ventana de «Sin datos» por origen no cambian.
  * **Un equipo caído o lento no frena al principal** (el ciclo de equipos corre en el mismo hilo, antes del `sleep` de 3 s: lavado, voz y pulsos esperan). Topes técnicos:
    `TIMEOUT_ORIGEN_S` = 2 (con `retries=0`), `PRESUPUESTO_ORIGEN_S` = 4 por equipo y por ciclo (lo que no se llegó a leer espera al siguiente), `REINTENTO_ORIGEN_CAIDO_S` = 30.
    Un canal que no contestó a tiempo se deja en paz el doble (60 s), así cada reintento del equipo prueba canales distintos y un unit ID muerto detrás de un gateway no se paga
    en cada ciclo. **Medido** (revisión final): contra un socket que ACEPTA y nunca contesta, 5 canales, el ciclo se bloqueaba 20 s (4 s por canal: `retries=1` × 2 s, y el cliente
    reconecta solo); con los topes, 4 s una vez cada 30 s y 0 s el resto. Contra una IP sin respuesta, ~2 s cada 30 s. Un canal que contesta error («Illegal Data Address») no es un
    timeout: se saltea sin tumbar a los demás ni tomarse por 0/apagado. Si NINGÚN canal contesta el equipo queda «caído» y su error dice por qué: «rechaza todas las lecturas: revisá
    direcciones, funciones y unit ID» (está vivo, lo que no coincide es el mapa) o «no respondió a ninguna lectura» (red). Error y fecha van a `origenes_estado` solo cuando el texto cambia
    (y se cortan a 300); un host o puerto cambiado borra el error viejo. Un equipo que falta en la lista se cierra a la segunda ausencia seguida (`cargar()` puede devolver [] un instante).
    Con 32 canales muertos y un equipo «vivo» el costo sigue acotado por el presupuesto (4 s por ciclo, mientras se van poniendo en espera), no por la cantidad de canales.
  * **Un equipo, un origen**: dos con el mismo host y puerto (o uno con los del principal, `iot_conexion`) se rechazan; para varios unit ID de un gateway se usa el unit ID de cada canal.
    Dos canales del mismo equipo en el mismo punto (unit ID efectivo + función + dirección) también. Host `[A-Za-z0-9._-]{1,253}` (sin `http://` ni puerto: IPv6 literal no).
  * `iot_lavado._conectar_db` ahora crea `origenes_estado`/`origenes_ultimo` y tiene `anotar_ultimo` (antes en `iot_ingreso`, que los usa de ahí). Un equipo Modbus nunca recibe ingreso HTTP:
    su id contesta el mismo 403 que uno inexistente y no tiene token.
  * **Defecto propio hallado al extender la etapa 3**: el bloqueo por IP del ingreso HTTP se clavea ahora por balde del id (ver arriba), no por origen existente (distinguía existentes de inexistentes).
  * **Límites**: único orden de bytes del decimal de 32 bits, `AB CD` (el del M300); otros órdenes o enteros de 32 bits necesitan un tipo de dato más. Los canales analógicos no tienen la
    calibración 4-20 mA del principal: si el equipo da 4-20 mA en un registro, el factor y el offset los calcula el tambo. La ventana es obligatoria (sin defecto) y el equipo se atiende en serie
    con el principal. Un `pymodbus` imprime en consola «Connection to … failed: timed out / Repeating…» al reintentar un equipo caído: es normal. **No hay botón «Cargar mapa PUSR M300»**: el
    mapa del principal sigue en su tabla de la etapa 1.
  * **Menores de la revisión, sin resolver**: borrar un equipo justo mientras `iot_lavado` lo está leyendo puede dejar filas huérfanas en `origenes_estado`/`digitales_estado` (ventana de
    milisegundos); un nombre y su IP no se reconocen como el mismo equipo (no se resuelven nombres al guardar; sí `localhost`/127.0.0.1, mayúsculas, punto final y ceros de más);
    `anotar_ultimo` hace un `commit` por equipo cada 3 s (igual que `analogicas_crudo` del principal); un canal que falla siempre con los demás bien solo se ve como «—» en «Último valor»;
    **si se vuelve al código de la etapa 3 después de guardar equipos Modbus, esos equipos se saltean al leer y el próximo guardado reescribe `iot_origenes.json` SIN ellos** (copiar el archivo antes);
    el ejemplo en gris del unit ID de cada canal no sigue al unit ID del equipo mientras se edita.
  * **Verificado contra un servidor Modbus de verdad** (`pymodbus`, valores que cambian, equipo apagado y de vuelta, punto inexistente), y la pantalla en el navegador; **NO contra un equipo físico**.
  * **Pruebas**: `tests.test_iot_origenes_modbus`, `tests.test_iot_modbus_poller`, `tests.test_iot_origenes_modbus_api` (cada una en su comando) más las de la etapa 3 y las IoT de siempre.

## Comandar un ESP32: órdenes para las salidas de un origen HTTP (23/11/2026)

Etapa 4 de 4 de `docs/superpowers/specs/2026-11-23-iot-origenes-design.md` (plan: `docs/superpowers/plans/2026-11-23-iot-origenes-etapa-4.md`). Un equipo HTTP de formato
`generico` con «Puede recibir órdenes» tiene **salidas** (relés) que el administrador activa desde la tarjeta de ⚙ Configuración › 🔌 Entradas/Salidas. El equipo NO recibe conexiones:
CONSULTA sus órdenes (`GET /api/iot/ingreso/<id>/ordenes`), las ejecuta y CONFIRMA (`POST …/ordenes/<n>/ok`). Protocolo y firmware mínimo: `docs/iot-ingreso-http.md`.

  * **`iot_ordenes.py` y la tabla `ordenes_origen`, APARTE de `comandos_actuador`.** La spec decía sumarle columnas a la del M300; no se hizo porque `iot_lavado.ejecutar_comandos_pendientes`
    marca «error: canal desconocido» todo lo que no es suyo: con las órdenes de un ESP32 ahí, un `iot_lavado.py` viejo (la web se actualiza con `git pull`, el proceso del gateway solo al
    reiniciarlo) se las comería a todas. Lo fija un test. El camino del M300 no se tocó.
  * **Ciclo de vida** (siempre termina): `pendiente` → `entregada` → `ejecutada` | `error`; `vencida` (nadie la levantó antes de `vence`); `sin_confirmar` (se entregó y no hubo confirmación en
    `vencimiento_orden_s`). **Se entrega UNA sola vez y nunca vencida**; una entrega cuya respuesta se perdió NO se reenvía (el error seguro es no disparar dos veces). Una confirmación tardía de una
    `sin_confirmar` dice lo que realmente pasó. Una orden de otro origen contesta igual que una inexistente (404). Todo bajo un lock; dos consultas a la vez no entregan la misma.
  * **`vencimiento_orden_s` es obligatorio al tildar «puede comandar», sin defecto** (cada cuánto consulta el ESP32 lo sabe el tambo). A lo sumo UNA orden viva por salida (409 al segundo clic).
    ChirpStack NO se comanda (sus downlinks esperan al próximo uplink). Apagar la casilla, sacar una salida o cambiarle el modo cancela lo vivo; eliminar el equipo cancela y borra su historial.
  * **Modos**: `pulso` (duración en segundos, `0 < s ≤ PULSO_MAX_ORIGEN_S` = **60, tope técnico**: un error de tipeo no puede dejar una bomba una hora) y `sostenida` (prender/apagar con órdenes separadas,
    **sin tope de tiempo encendida**, como las sostenidas por voz). **LactIA no ve el estado real de un relé sostenido**: la pantalla dice «última orden: prender, ejecutada el …», nunca «prendido».
    El firmware tiene que apagar sus salidas al arrancar.
  * **Quién puede**: encolar es solo del administrador con sesión (`POST /api/iot/origenes/<id>/ordenes`); ni el token del equipo puede crear una orden. La autenticación del ingreso (bloqueo por IP y
    balde, token, el mismo 403) es el helper `_autenticar_ingreso`, compartido con el envío de lecturas. Esa ruta contesta **200 y no 202**: `pedirJSON` toma un 202 como «el servidor está calentando».
  * **La pantalla ESP32 no cambia**: sigue mostrando las 8 salidas del M300 (su firmware tiene 16 tarjetas fijas); las salidas de un ESP32 se comandan desde la web. El lavado automático y la voz siguen siendo del principal.
  * **No hace falta reiniciar `iot_lavado.py`**: las órdenes viven en la web. **Hay que reiniciar el servidor web** (cambios en `.py`).
  * **Verificado** con un «ESP32» simulado (un script que consulta cada 2 s, ejecuta y confirma) contra el servidor de desarrollo, en el navegador: pendiente → enviada → ejecutada, equipo sin red (vencida), equipo que
    ejecuta y no avisa (sin confirmar), confirmación con error y doble clic rechazado. **NO se probó con un ESP32 ni un relé reales.**
  * **Revisión final (aplicada)**: (1) **`entregar` y `crear` comparan con lo guardado AHORA, dentro del lock** (`_coincide`: misma salida, mismo modo, misma duración de pulso): una orden para una salida que se sacó o
    cambió entre que se creó y la consulta pasa a `vencida` y NO sale, aunque la cancelación de la app no haya corrido o haya fallado (carrera entre dos administradores, base ocupada). (2) Una salida **sostenida** acepta
    una orden DISTINTA a la viva y la reemplaza (`apagar` sobre un `prender` sin confirmar): un relé que pudo quedar prendido no se puede quedar sin poder apagarse; repetir la misma acción sigue siendo 409. (3) El
    administrador puede **cancelar una orden** (`DELETE /api/iot/origenes/<id>/ordenes/<n>`; una `entregada` ya salió: queda `sin_confirmar`). (4) Un número de orden fuera de lo que SQLite guarda es 404, no 500.
    (5) Las rutas del administrador contestan **503** con la base ocupada (y si falla lo posterior al guardado, el mensaje dice que el equipo SÍ se guardó). (6) **Bajar** el vencimiento acorta las órdenes que ya esperaban
    (`reajustar_vencimiento`; subirlo no alarga nada). (7) Eliminar un equipo **aparta** su historial de órdenes (`<id>~eliminado-<fecha>`), no lo borra: queda el registro de qué relé se activó y quién lo pidió.
    (8) La pantalla vigila las órdenes vivas también al abrirse y no redibuja mientras se escribe en la tarjeta.
  * **Límites conocidos (menores sin resolver)**: el reloj es el del servidor (hora local naíve, texto ISO): si alguien lo ATRASA, una orden vieja vuelve a estar vigente (Argentina no tiene horario de verano; el reloj del ESP32
    nunca se usa); un `error` de solo espacios en la confirmación se toma como éxito; el lock es por proceso (depende del candado de instancia única de `servidor.py`); la tabla de órdenes de la pantalla muestra «vencida (nadie la
    levantó a tiempo)» también para una cancelada, con el detalle «la canceló …».
  * **Pruebas**: `tests.test_iot_origenes_comando`, `tests.test_iot_ordenes`, `tests.test_iot_ordenes_api` (cada una en su comando) más las de las etapas anteriores.

## Lavado Automático: secuenciador de etapas real (29/08/2026)

Aclaración importante del usuario sobre lo que "Lavado Automático" tenía
que hacer: NO es un visor del historial de lavado/barrido de la rotativa
(esos DI son señales de un sistema EXTERNO, propio del tablero de la
rotativa) -- es que LA APP misma controle un ciclo de lavado propio,
prendiendo relés de salida del M300 (bombas de agua/espuma/desinfectante)
en hasta 3 etapas configurables, cada una con sus propios relés y duración.

**Sin duración por defecto, a propósito** (mismo criterio que los umbrales
de retirada / preparación en `rutina.py`, ver más arriba): cuánto tiene que
durar cada etapa depende de lo que tarda la vuelta de ESTA rotativa en ESTE
tambo. `lavado_programa.py` rechaza guardar una etapa con relés elegidos
pero sin duración, y el botón de iniciar en la pantalla no hace nada si no
hay ninguna etapa configurada.

**El secuenciador vive en `iot_lavado.py`, no en Flask.** Mismo motivo que
`ejecutar_comandos_pendientes` (pulsos manuales de Actuadores): es el único
proceso dueño de la conexión Modbus al M300. `procesar_ciclo_lavado()`
corre en el MISMO ciclo de sondeo de 3s (no en un hilo aparte): lee una fila
de estado (`ciclo_lavado_estado`, con `comando` puesto por Flask e
`activo`/`etapa_actual`/`etapa_inicio` que actualiza este mismo proceso), y
avanza de etapa cuando el tiempo transcurrido supera la duración configurada.
Como corre en el ciclo de 3s, las etapas avanzan con esa precisión -- de
sobra para un ciclo que dura minutos, y evita tener que coordinar dos
procesos escribiendo Modbus al mismo tiempo.

**Cancelar NO pide confirmación en la pantalla; iniciar sí** (tocar dos
veces, mismo patrón que los pulsos de Actuadores). Frenar bombas reales es
la dirección segura -- ponerle una traba justo ahí sería quitar velocidad
de reacción exactamente cuando más importa.

**Si la configuración cambia mientras el ciclo está corriendo** (se guarda
una etapa 4 menos, por ejemplo) y la etapa activa queda fuera de rango,
`procesar_ciclo_lavado` simplemente deja de avanzar (no cae ni inventa una
etapa) hasta que alguien cancela -- caso raro, pero mejor quedarse quieto
que apagar/prender algo que ya no está definido.

## El M300 necesita mapeo EXPLÍCITO por punto para exponer algo por Modbus TCP (29/08/2026)

Se armó todo el código de Actuadores (pulsos manuales) y Lavado Automático
asumiendo que las 8 salidas del M300 respondían a direcciones Modbus 0-7 de
coils, igual que las 2 entradas ya usadas (DI01/DI02, direcciones 0/1) --
**la escritura fallaba con `ExceptionResponse(..., exception_code=2)`
("Illegal Data Address") en TODAS las salidas.** No era un problema de
cableado ni del código: el M300 (plataforma "USR IoT", edge computing) NO
expone nada por Modbus TCP salvo que se lo agregues a mano a una tabla de
mapeo. Se descubrió revisando la interfaz web del gateway (`http://192.168.1.1/`,
sección **Edge Computing → IO Module → Protocol → Modbus TCP → Node mapping
table`**) -- esa tabla tenía **UNA sola fila** (`DI01 → 10001, Only Read`),
nada más. Por eso DI01 (lavado) funcionaba desde siempre y absolutamente
nada más (ni DI02, ni ninguna salida) estaba realmente accesible desde
afuera, aunque la propia web del M300 sí las leyera/controlara internamente.

**Notación de direcciones de esa tabla** (convención Modicon clásica, la
misma que ya se documentó para DI01/DI02):

    0X   Coils            (bit, lectura/escritura)   -- para las 8 salidas
    1X   Discrete Inputs  (bit, solo lectura)         -- para las entradas
    3X   Input Registers  (16 bit, solo lectura)      -- analógicas
    4X   Holding Registers(16 bit, lectura/escritura)

Al agregar un punto nuevo (botón "Add" → elegir tipo 0X/1X/... y dirección
inicial → "Add points" → elegir slave **"Local_IO"**, NO "Slave_Status" ni
"EM60" -- esos dos son perfiles de ejemplo/no relacionados) el M300 asigna
direcciones SECUENCIALES automáticamente a partir de la inicial elegida.

**Mapeo actual, ya cargado en el M300** (coincide EXACTO con las direcciones
que ya usaba el código -- no hizo falta tocar `iot_lavado.ACTUADORES` ni
`CANALES` para nada de esto):

    Punto (M300)   Tipo   Dirección Modbus   Usado como (código)
    DI01           1X     10001              lavado_rotativa (dirección 0)
    DI02           1X     10002              barrido_rotativa (dirección 1)
    DO11           0X     00001              do_1 (dirección 0)
    DO12           0X     00002              do_2 (dirección 1)
    DO13..DO18     0X     00003..00008       do_3..do_8 (direcciones 2-7)

**Hardware real: 2 módulos de expansión, USR-IO0080 (8 DO) y USR-IO0440 (4
DO + 4 AI)**, conectados al bus propio del M300 (no por un puerto RS485
genérico) -- por eso aparecen bajo el slave "Local_IO" y no como un
"Modbus_RTU" externo. Con la base (DI01/DI02, DO01/DO02) más las dos
expansiones, el M300 tiene en total: **2 DI, 14 DO (2+8+4), 6 AI (2+4)** --
bastante más de lo que el diseño de "8 actuadores" necesita. Se usó
`DO11`-`DO18` (el módulo dedicado de 8 relés) para los 8 actuadores; `DO01`,
`DO02` y `DO21`-`DO24` quedan sin mapear/sin usar por ahora. **NO hay
ningún módulo de expansión de DI** -- las 8 "entradas" que ya existen en el
código/pantalla (`di_3` a `di_8`) NO tienen nada físico atrás y
probablemente nunca lo tengan salvo que se agregue esa expansión.

**Verificado en vivo, de punta a punta**: escribir `True` en el coil 0 (vía
un script Python aislado con pymodbus, sin pasar por `iot_lavado.py`) hizo
que el switch de `DO11` se moviera en la propia web del M300 Y que el relé
físico prendiera de verdad (confirmado por el usuario mirando el módulo).
Un pulso de 1 segundo no se llegó a percibir a simple vista (probablemente
sí funcionó, solo que muy rápido para notarlo) -- con 5 segundos quedó
clarísimo. **No hace falta alargar `iot_lavado.DURACION_PULSO_S` (0.5s) por
esto**: un relé mecánico conmuta en milisegundos, 500ms alcanza de sobra
para la función real (activar un pulsador), el problema era solo de
percepción humana en la prueba de diagnóstico, no del pulso en producción.

**Bug real encontrado al probar esto, ya arreglado: la conexión Modbus no se
recuperaba sola tras un corte.** Justo el cambio de mapeo de arriba reinició
el servicio Modbus TCP del M300, y `iot_lavado.py` (conexión persistente,
un solo `ModbusTcpClient` para todo el proceso) se quedó con un socket
muerto: `client.connected` seguía en `True` del lado de Python aunque el
M300 ya había cerrado la conexión del otro lado, así que CADA pulso de
actuador fallaba con `[WinError 10054] Se ha forzado la interrupción de una
conexión existente por el host remoto` -- y las lecturas de DI habrían
tenido el mismo problema silencioso (nunca se notó porque nadie reinició el
M300 antes). Se agregó `client.close()` en el `except` de `_leer_estado`,
`_escribir_reles` y `ejecutar_comandos_pendientes`: fuerza que el PRÓXIMO
intento abra una conexión nueva en vez de seguir reusando un socket que ya
no sirve para siempre. Antes de este arreglo, cualquier corte de red o
reinicio del M300 dejaba lectura/escritura muertas hasta reiniciar
`iot_lavado.py` a mano.

## Barra de progreso del lavado (29/08/2026)

`lavado_programa.estado()` calcula `progreso_pct` (0-100, % del ciclo
COMPLETO ya transcurrido, sumando las duraciones de las etapas ya hechas
más lo corrido de la etapa actual) y lo devuelve dentro de
`/api/iot/pantalla/lavado` → `programa.progreso_pct`. El cálculo se hace
ACÁ, en el servidor, y no se manda ningún timestamp para que la pantalla lo
reste sola -- así no importa si el reloj del ESP32 está desincronizado del
de esta PC. En la pantalla (`main.c`), la barra (`barra_lavado_progreso`,
un `lv_bar`) y su label de porcentaje están ocultos por defecto y solo se
muestran mientras `programa.activo` es `true`; se actualizan en
`actualizar_estado_programa()` cada vez que llega una respuesta del
polling (mismo intervalo que el resto de la pantalla de Lavado
Automático).

**Si en el futuro hace falta agregar otro punto** (por ejemplo activar
`DO01`/`DO02` o una entrada nueva si se agrega expansión de DI): repetir el
mismo camino -- Data Point (para que el M300 lo reconozca como canal) ya
debería estar hecho si aparece en "IO Module → Status"; lo que hay que
agregar es la fila en **Protocol → Modbus TCP → Node mapping table**, y
recién ahí un cliente externo (nuestro `iot_lavado.py`) lo puede leer/escribir.

**`iot_conexion.py`: IP/puerto del M300 ahora configurables** (⚙
Configuración › 🔌 Entradas/Salidas, arriba de la tabla de nombres) --
antes `HOST`/`PORT` eran constantes fijas en `iot_lavado.py`. Se lee UNA
SOLA VEZ al arrancar ese proceso (no en caliente, a diferencia de la URL
del servidor en el ESP32): un gateway de este tipo normalmente tiene IP
fija en la red del tambo, así que no hace falta la complejidad de recargar
en caliente -- cambiar el valor requiere reiniciar `iot_lavado.py`.

## Solapa 🔌 Entradas/Salidas: mismo patrón que 🤖 IA por WhatsApp

Tabla editable de 16 filas FIJAS (no se agregan/sacan, a diferencia del
Check-list o de IA por WhatsApp) — se edita `{clave: nombre}` directo en vez
de un array de objetos. Mismo mecanismo de "Guardar deshabilitado hasta que
cambia algo" (`JSON.stringify(actual) !== original`) y mismo endpoint
admin-gateado (`@auth.requiere_rol("admin")`) que el resto de
Configuración. `cargarCanalesGateway()` se agregó a la lista de loaders de
`cargarConfiguracion()`, junto a `cargarWhatsappIa()` y el resto.

## La pantalla ESP32 se actualiza por WiFi (28/11/2026)

Pedido del usuario: «se podria grabar por web el esp32?» → «si, hacelo». ⚙ Configuración › 📲 Pantalla táctil (`templates/_pantalla.html`, `pantalla_firmware.py`, `tests/test_pantalla_firmware.py`). El lado de la placa está en `pantalla/CLAUDE.md` (se trabaja en la carpeta `esp32-pantalla-lactia` y se trae con `git subtree pull`; está explicado ahí).

  * **Publicar es instalar**: el administrador sube `build/pantalla_lactia.bin`. Al subirlo se mira que sea para ESP32-P4, del proyecto `pantalla_lactia`, con el sector de firma entero (CRC y huella del contenido) y que entre en 6 MB. Queda en `pantalla_firmware/` (fuera de git; **no se borra ninguno**). La «publicación» es la fecha y hora: volver a publicar el mismo archivo le pide otro intento a una pantalla que no pudo.
  * La placa pregunta cada minuto `GET /api/iot/pantalla/firmware` (de paso cuenta qué programa tiene) y baja `/api/iot/pantalla/firmware/archivo?publicacion=`. Las dos van sin sesión y **solo desde la red del tambo** (403 por Cloudflare): el programa lleva adentro la clave del WiFi. Administrar es de `admin` (también desde internet).
  * **La seguridad la pone la placa**: solo instala lo firmado con la clave del proyecto de la pantalla. El servidor NO comprueba la firma (no tiene la clave pública); por eso ni con la cuenta de un administrador se le puede meter otro programa.
  * La solapa dice en qué anda (esperando que nadie la toque, probando, instalado, no pudo) y avisa si la pantalla no pregunta hace más de 3 minutos.
  * De paso: las solapas de Configuración ahora pasan a otro renglón en vez de salirse de la pantalla.
  * **Probado de punta a punta el sábado 28/11/2026** con la PC de desarrollo de servidor: la placa (grabada antes por cable) instaló sola lo publicado, se reinició, confirmó la versión y LactIA la marcó «instalada».
  * **Pendiente**: actualizar SERVER-DELPRO (hasta entonces la pregunta de la pantalla recibe 401 y sigue con su programa) y probar en la placa la vuelta atrás y los cortes (detalle en el `CLAUDE.md` de la pantalla).

## La pantalla ESP32 muestra las mismas tarjetas que «Monitoreo IoT» (26/11/2026)

Pedido del usuario: la pantalla decía «sin instalar» en 12 tarjetas fijas que no eran las del tambo. Ahora **qué se ve lo decide el servidor**: `GET /api/iot/pantalla/tarjetas?tambo=` (público, solo lectura) devuelve `{estado, desde, sensores, salidas}` armado por `iot_pantalla.py`, y el firmware (`esp32-pantalla-lactia/main/tarjetas.c`) solo dibuja.

  * **Sensores** (decisión del usuario: «los mismos que la web»): todo el catálogo en su orden, analógicos y digitales, y el ITH, **también los «sin instalar»**. Para sacar uno de la pantalla se saca de la lista en ⚙ Configuración › 🔌 Entradas/Salidas. Cada tarjeta viaja con `valor`, `zona`, `chip`, `detalle` y `dial` (tramos y aguja en fracciones 0-1) ya calculados, **con las mismas reglas y textos que `index.html`**
    (`iotTarjetaHTML`, `iotTarjetaDigitalHTML`, `dialIotSVG`): **si se cambia una tarjeta en la web, cambiar `iot_pantalla.py`**. Tocar una analógica abre su historial (el de siempre, `/historico`); las digitales no tienen historial en la pantalla.
  * **Salidas** (decisión del usuario: «con nombre o en el lavado»): las que tienen nombre y las que usa una etapa del lavado; además cualquiera prendida o con apagado pendiente por voz (un relé encendido no puede quedar escondido). Las entradas ya no están en la solapa Actuadores: las digitales se ven como sensores.
  * **Una salida que el lavado o la voz tienen prendida ya no se puede pulsar desde la pantalla**: `/api/iot/pantalla/actuador` usa `iot_monitoreo.probar_salida` y contesta 409 (como «Probar» de la web). Antes encolaba el pulso y el apagado del final la cortaba. La tarjeta muestra el motivo.
  * Las rutas viejas (`/api/iot/pantalla`, `/io`) siguen igual: una placa con el firmware anterior no se entera. **El firmware nuevo necesita el servidor actualizado** (si no, dice «Falta actualizar LactIA en el servidor»).
  * La respuesta tiene que entrar en 64 KB (buffer del firmware en PSRAM); `tests/test_iot_pantalla_tarjetas.py` lo cuida con el catálogo lleno.

## Comandos de voz "Jarvis" desde la pantalla ESP32 (29/08/2026)

Pedido del tambo: manejar el Lavado Automático y los actuadores con las
manos ocupadas o mojadas, diciendo "Jarvis" en vez de tocar la pantalla.
Diseño completo en
`docs/superpowers/specs/2026-08-29-comandos-voz-jarvis-design.md`.

**El pipeline, y por qué está partido donde está**: el ESP32 escucha la
wake word "Jarvis" LOCALMENTE (WakeNet9 de ESP-SR, modelo "Jarvis" gratuito
e incluido, corre sin red), graba ~4s y los manda a
`POST /api/iot/pantalla/voz` (LAN-only, mismo guard de `CF-Connecting-IP`
que `/actuador` y `/lavado/iniciar`). El comando en sí NO se reconoce en el
micro: **MultiNet, el reconocedor de comandos de Espressif, solo soporta
inglés y chino**. Del lado de la PC: `voz_stt.transcribir` (Vosk, local) →
`voz_comandos.interpretar` (vocabulario cerrado) → se ENCOLA el pedido en
SQLite → `voz_sintesis.sintetizar_wav` arma la confirmación hablada y el
WAV vuelve como body de la respuesta, para que la pantalla lo reproduzca.
Igual que Actuadores y Lavado Automático, **Flask nunca escribe Modbus**:
el único dueño de esa conexión sigue siendo `iot_lavado.py`.

**Vosk y no Whisper, y el motivo importa para producción**: `faster-whisper`
era la primera opción y **no se puede ni importar en esta PC** — Windows
Smart App Control bloquea el binario nativo de PyAV, del que depende, y SAC
no tiene excepción por archivo (solo se desactiva por completo, y eso es
irreversible sin reinstalar Windows). Vosk no tiene esa dependencia. Como
la PC de producción es OTRA máquina, **hay que confirmar `import vosk` ahí
antes de dar la función por terminada** (ver Despliegue, abajo). Por eso
mismo `import vosk` vive DENTRO de `voz_stt._cargar_modelo()` y no arriba
del archivo: `app.py` importa `voz_stt` al arrancar, así que un vosk
ausente o bloqueado tiraría el `ImportError` al importar `app` y dejaría a
**LactIA entera** sin levantar (`servidor.py` importa `app`) por una
función opcional. Adentro de la función, el mismo error viaja como
excepción de `transcribir()`, que el endpoint ya maneja bien ("No entendí,
repetí", sin tocar ningún relé). Verificado con vosk bloqueado a propósito:
`app` importa sus 114 rutas igual.

**EL VERBO DECIDE LA INTENCIÓN. Comparar la frase entera era peligroso.**
La primera versión de `voz_comandos.interpretar` usaba
`difflib.get_close_matches` contra frases fijas completas. Como "lavado" es
la palabra dominante y está en las dos familias de frases, el verbo —lo
único que distingue arrancar de parar— quedaba diluido entre los caracteres
compartidos. Medido con las constantes que tenía ese código:

    'parar el lavado'   -> lavado_iniciar  ('iniciar el lavado', 0,750)
    'parar lavado'      -> lavado_iniciar  ('arrancar lavado',   0,815)
    'para el lavado'    -> lavado_iniciar  ('iniciar el lavado', 0,774)
    'pare el lavado'    -> lavado_iniciar  ('iniciar el lavado', 0,774)
    'frenar el lavado'  -> lavado_iniciar  ('iniciar el lavado', 0,788)
    'cortar el lavado'  -> lavado_iniciar  ('iniciar el lavado', 0,788)
    'apagar el lavado'  -> lavado_iniciar  ('iniciar el lavado', 0,727)

O sea: **pedir que PARE arrancaba las bombas y contestaba "Lavado
iniciado"**. Y no es un caso de laboratorio — Vosk transcribe "parar el
lavado" como "para el lavado", una de esas filas. Ahora se parsea el primer
token contra listas explícitas de verbos (`VERBOS_INICIAR`,
`VERBOS_CANCELAR`, `VERBOS_PRENDER`, `VERBOS_APAGAR`, comparación EXACTA
sobre el texto normalizado sin tildes) y la comparación difusa se usa SOLO
para el resto de la frase, que es donde de verdad hace falta tolerar
errores del transcriptor. Las reglas, todas sesgadas al lado seguro:

- Verbo de arrancar **+ el lavado nombrado explícitamente**: cualquier otra
  cosa ("iniciar" solo, "arrancar eso") es "No entendí, repetí". Prender
  bombas es la dirección peligrosa.
- Verbo de parar solo, o seguido de palabras del lavado, o de algo que no
  se reconoce → cancelar. Frenar nunca se traba (mismo criterio que ya
  regía el botón de cancelar de la pantalla).
- `apagar` es el único AMBIGUO ("apagar el lavado" es cancelar el ciclo,
  "apagar bomba de agua" es ese relé): se resuelve por lo que sigue, y sin
  evidencia positiva de una de las dos cosas no hace nada.
- Lo del lavado se chequea SIEMPRE ANTES que los nombres de actuador. Hace
  falta de verdad: hoy `do_1` se llama **"Bomba de Lavado"**, y sin ese
  orden "parar el lavado" apagaría ese relé en vez de cancelar el ciclo.

**Los tres umbrales salen de una medición, no de un número lindo**
(batería en el scratchpad, `medir_umbrales_voz.py` + `test_voz_comandos.py`,
que los re-chequea en cada corrida):

    UMBRAL_CONFIANZA  0,72   nombre de actuador: lo que TIENE que reconocerse
                             da >= 0,960 (con errores de STT incluidos), lo
                             que NO tiene que reconocerse da <= 0,400
    MARGEN_AMBIGUEDAD 0,15   ventaja mínima sobre el segundo actuador: los
                             comandos que deben resolver sacan >= 0,214, los
                             genuinamente ambiguos <= 0,096
    UMBRAL_LAVADO     0,70   por PALABRA contra "lavado": variantes plausibles
                             >= 0,727, palabras de comandos de actuador <= 0,625

`UMBRAL_CONFIANZA` conserva el 0,72 que ya estaba, pero ahora cae en el
medio de una banda vacía medida en vez de ser un número asumido.

**Nombres parecidos: se rechaza en vez de elegir.** Con "Bomba de Agua
Fría" y "Bomba de Agua Caliente" configuradas, "prender bomba de agua"
daba 0,839 contra 0,743 y elegía "fría" **en silencio**. Ahora, si el
segundo candidato queda dentro del margen, la respuesta es "No entendí,
repetí". Excepción necesaria: **el nombre dicho EXACTO gana sin mirar el
margen** — "salida 5" a "salida 8" (nombres reales de hoy) se parecen 0,875
entre sí, y sin esa salida el margen dejaría inservible justamente al
comando bien dicho. Además `iot_canales.guardar` **rechaza nombres
repetidos** (comparando sin tildes ni mayúsculas): con dos salidas llamadas
igual no hay forma de saber cuál se pidió.

**Una salida del M300 ya NO es solo un pulso momentáneo.** Los comandos de
voz la dejan SOSTENIDA (tabla `voz_actuadores_estado`) hasta que alguien
pida apagarla — el botón de la pantalla sigue siendo el pulso de 0,5s de
siempre, son dos cosas distintas sobre el mismo relé. Por eso
`iot_monitoreo.panel_io()` ahora informa `sostenido_desde` por salida
además de `ultima_activacion`: un relé que puede quedar prendido para
siempre necesita un indicador en algún lado. **El tope máximo de tiempo
encendida NO se inventó**: es una pregunta para el tambo, misma regla que
las duraciones de etapa y los umbrales de retirada.

**Un apagado por voz SIEMPRE escribe, aunque no haya transición.**
`procesar_comandos_voz` es de flanco (solo escribe cuando cambia su propio
estado, para que el régimen normal no machaque Modbus cada 3s). Eso hacía
que un "apagar X" sobre un relé que la capa de voz no había prendido —lo
prendió la web del propio M300, o quedó de un apagado de arranque que
falló— no escribiera NADA mientras la pantalla ya decía que lo había
apagado. Ahora `solicitar_apagado` anota el pedido en
`voz_apagados_pendientes` y el ejecutor lo escribe una vez y lo consume
(si la escritura no se confirma, no lo consume: reintenta la vuelta
siguiente).

**Confirmaciones en PRESENTE, no en pasado.** "Arrancando el lavado",
"Prendiendo X" — el endpoint solo ENCOLA; quien mueve el relé es
`iot_lavado.py` en su ciclo de 3s. Con ese proceso parado, un "Lavado
iniciado" sería mentira lisa y llana en cada comando.

**Un comando de voz nunca pisa la etapa ACTUAL de un lavado en curso, y el
chequeo tiene que estar en el EJECUTOR.** El de Flask
(`voz_comandos.solicitar_*`) mira el estado de un instante anterior: un
"apagar bomba" aceptado durante la etapa 1 llegaba al ejecutor justo cuando
la etapa 2 acababa de prender ese mismo relé, y lo apagaba — la etapa
seguía corriendo con la bomba muerta informando avance normal.
`procesar_ciclo_lavado` ahora DEVUELVE los relés que tiene tomados y
`procesar_comandos_voz` los descarta (y lo registra en el log) en vez de
volver a consultar la base con datos de otro momento.

**Reiniciar `iot_lavado.py` en medio de un lavado CORTA el ciclo.** Es
deliberado y es un cambio respecto de antes de esta rama: el apagado de
seguridad del arranque de-energiza las 8 salidas, incluidas las de la etapa
en curso, y el motor solo escribe en los CAMBIOS de etapa — dejar el ciclo
"activo" haría que el resto de esa etapa corriera con las bombas apagadas
informando avance normal. `limpiar_ciclo_lavado_al_arrancar` lo da por
terminado, lo grita en el log y hay que volver a arrancarlo a mano.
También descarta un `comando` que hubiera quedado encolado mientras el
proceso estaba caído: un "iniciar" pedido vaya a saber cuándo, sin nadie al
lado del equipo, no puede arrancar bombas porque el proceso volvió.

**`_escribir_reles` MIRA LA RESPUESTA del M300, no solo si hubo excepción.**
Es el mismo error que ya está documentado más arriba en este archivo:
`ExceptionResponse(exception_code=2, "Illegal Data Address")` —lo que
devolvían TODAS las salidas antes de cargar la tabla de mapeo de nodos—
**deja el socket sano**. Con `client.connected` como única señal de éxito,
el apagado de seguridad del arranque devolvía "listo" en la primera vuelta
con los ocho relés sin tocar; y como `client.close()` en el `except` hace
que los relés siguientes reconecten, ese chequeo además solo reflejaba el
resultado del ÚLTIMO relé (podía fallar `do_1` y dar éxito igual). Ahora
`_escribir_reles` devuelve el SET de claves que no se pudieron confirmar,
el apagado de arranque reintenta SOLO esas, y si algo queda sin confirmar
lo avisa con una banda de exclamaciones en el log. Mismo criterio en los
pulsos manuales (`ejecutar_comandos_pendientes`): un pulso rechazado por el
M300 ya no queda guardado como `"ok"`, y si lo que falla es el apagado del
FINAL del pulso —el relé puede haber quedado energizado— es alarma.

**Si falla la síntesis de voz, el aviso va al log del servidor.**
`voz_sintesis.sintetizar_wav` corre PowerShell con `check=True`: si falla,
falla DESPUÉS de haber encolado el comando. Antes eso moría en un 500 con
un stack trace de `subprocess` y ninguna pista de lo peligroso del caso (un
relé pedido y el operario sin escuchar nada, creyendo que no pasó nada).
Ahora se loguea diciendo exactamente eso y se contesta 503.

**Probado con clientes Modbus FALSOS y con el `test_client` de Flask** (los
scripts quedan en el scratchpad: `test_voz_comandos.py`,
`test_iot_lavado_voz.py`, `test_voz_endpoint_fix2.py`,
`test_voz_stt_sin_vosk.py`, `medir_umbrales_voz.py`). Nunca se arrancó
`iot_lavado.py` ni se le habló al M300 real. La prueba del endpoint
sintetiza el audio en el momento y lo transcribe con Vosk de verdad: no hay
mocks en el camino audio → texto → intención → fila encolada.

### Despliegue de esta función (hacer en este orden)

1. `pip install -r requirements.txt` en la máquina de producción (`vosk`
   es dependencia nueva; sin eso, la voz no anda — pero el resto de LactIA
   sí, ver arriba).
2. **Confirmar `import vosk` ahí**, en una consola, antes de nada: es OTRA
   máquina que la de desarrollo y este es el punto que puede fallar por
   política de Windows (Smart App Control).
3. **Precalentar el modelo desde una consola** (`python -c "import voz_stt;
   voz_stt._cargar_modelo()"`, parado en la carpeta del proyecto): la
   primera vez se BAJAN ~38 MB, y si eso pasa dentro del primer comando de
   voz, pasa dentro del hilo del pedido HTTP y sin timeout.
4. Reiniciar `iot_lavado.py` (los cambios de este archivo no aplican solos)
   **arrancándolo desde la carpeta del proyecto**: la ruta de
   `iot_sensores.db` es relativa.
5. Después de ese primer reinicio, **confirmar FÍSICAMENTE que las ocho
   salidas quedaron des-energizadas** en vez de confiar en el log. Es
   exactamente el motivo por el que el apagado de arranque tuvo que
   aprender a detectar su propia falla.

## Rediseño del score de rutina: pesos nuevos + "Evaluación de Incidentes" separada (24-30/08/2026)

El tambo mandó su propia planilla de criterios (Rotativa y Convencional, cada
una con "Evaluación de Manejo" y una "Evaluación de Incidentes" nueva) para
reemplazar los pesos que había hasta ahora. Antes de tocar código se
verificaron dos cosas que la planilla daba por sentadas, y las dos importan:

**"Retiradas Forzadas" es EXCLUSIVA de la rotativa, no un dato sospechoso de
la convencional.** El tambo lo explicó: pasa cuando la plataforma llega a la
zona de sellado y la vaca sigue ordeñándose (velocidad de la rotativa muy
alta, u ordeño lento/mala rutina de esa vaca) — mecánicamente imposible en
una sala de tandas, que no tiene una plataforma que la lleve a un punto fijo
a horario. Esto resuelve algo que ya estaba anotado sin explicación más
arriba en este archivo: `ForcedRetract` daba 0 en las 32.051 filas de La
Martina porque el fenómeno no aplica ahí, no por un problema de datos.

**Los otros cuatro incidentes (Recolocaciones/Deslizamientos/Bloqueos/
Patadas) SÍ existen para la convencional**, con datos reales — se dudaba
porque `salas/convencional.py` solo leía `ForcedRetract` de
`SessionMilkYieldEx` (la sala nunca los había necesitado hasta ahora).
Medido en La Martina (14 días): 6,6%/34,2%/17,3%/4,8% de los ordeños con
recolocación/deslizamiento/bloqueo/patada respectivamente — variado y real,
no ceros. Se agregaron a `salas/convencional.sql_rutina` (columnas
`ex.NoOfReattaches/Slips/Blocks/KickOffs`) y a `rutina.sql_rutina` (ya
existían en `CMSMilkYield` para la rotativa, ver la sección de incidencias
más arriba en este archivo — solo faltaba leerlos en ESTA consulta puntual,
la de "Rutina de ordeño", no la de "Rendimiento Sala").

**"Evaluación de Incidentes" es un score 0-100 APARTE del de manejo**
(`rutina.componente_incidentes`, en el mismo diccionario de salida de
`_analizar_sesion` que ya tenía `detalle`/`score`/`hallazgos`, bajo la clave
`"incidentes"`): mide lo que registra la MÁQUINA en cada ordeño, no la
logística de traer los animales al corral — puede ser falla de rutina, pero
también de mantenimiento o del equipo en sí, y hay que poder mirarlo aparte
para saber cuál de las tres es. Cada tipo se puntúa
`100 × (1 - ocurrencias/vacas)`, lineal a propósito (a diferencia de
"identificación", que sí tiene curva no lineal confirmada — acá todavía no
hay motivo medido para inventar una). Pesos confirmados por el tambo:

    Rotativa: Recolocaciones 20 · Deslizamientos 20 · Bloqueos 10 ·
              Retiradas forzadas 45 · Patadas 5      (rutina.PESOS_INCIDENTES)
    Convencional: Recolocaciones 30 · Deslizamientos 40 · Bloqueos 20 ·
              Patadas 10, SIN retiradas forzadas     (salas.convencional.PESOS_INCIDENTES)

En el frontend (`pintarRutinaSesion`) se agregó como una segunda tarjeta
dentro del mismo panel de la sesión, debajo de Hallazgos — mismas barras de
componente que "Evaluación de Manejo", separada por un borde.

**Pesos de "Evaluación de Manejo" reemplazados** (antes: `rutina.PESOS` /
`salas.convencional.PESOS`), confirmados por el tambo:

    Rotativa: Colocación 30 · Identificación 30 · Lerdas 5 · Entre grupos 10 ·
              Mezcladas 5 · Ocupación 10 (+ Paradas de la rotativa 10, ver abajo)
    Convencional: Colocación 30 · Identificación 30 · Lerdas 5 ·
              Entre grupos 15 · Entre mangadas 15 · Mezcladas 5

Dos componentes que YA EXISTÍAN quedan en peso 0 en el rediseño, no
eliminados del código: "manejo_corral" en la rotativa (el tambo lo fusionó
conceptualmente en "Entre grupos" — tiene sentido, `_huecos_rotativa` ya
usaba un solo umbral de sesión para las dos cosas, a diferencia de la
convencional donde sí están bien separadas) y "ocupación"/"flujo" en la
convencional. Como el editor de pesos muestra todos los componentes de la sala
(también los que valen 0), un tambo que quiera reactivarlos puede hacerlo desde
⚙ Configuración › Calificación de ordeño, sin tocar código.

**"Paradas de la rotativa" (10% del diseño del tambo): RESUELTO, con un
proxy, no con el dato literal (30/08/2026).** Se investigó a fondo si DDM
tiene un conteo real de la plataforma parándose: existe una tabla
`Chi_TempRotaryStops24` (motor "Chi" = analítica propia de DeLaval dentro de
DelPro) con `parlor/HH/Animals/Spintime/PercGaps/Stops/StopsLt5/Stops5to10/
StopsGt10` por hora, pero tiene SOLO 18 filas de un único día (15-16/07/2026)
y nunca se actualizó — el nombre "Temp" no es casualidad: por el patrón (otro
grupo de tablas `Chi*` con `create_date` del 30/07, mismo comportamiento)
parece ser una tabla de trabajo que algún reporte de DelPro genera al vuelo
cuando se lo abre, no un historial acumulado. Se buscó también por columnas
`%Stop%`/`%Downtime%`/`%Halt%`/`%Idle%` en todo el esquema y por
`CMSRotaryController` (solo config de red del controlador) — nada.

**La salida fue mirar el reporte nativo "Rendimiento de ordeño" de DelPro**
(el mismo que ya se replica 162/162 campos en `rutina.sql_rendimiento`, ver
más abajo): tiene una columna **"Controles manuales"**, que resultó ser
`CMSMilkYield.ManualMode` — YA usada en el código
(`ordeno.sql_incidentes_diarios`, con el comentario *"el operario enganchó
la pezonera a mano en vez de que lo haga la rotativa sola"*). No es un
conteo de la plataforma parándose (una vaca puede necesitar enganche manual
mientras el resto de la plataforma sigue girando sola), pero es la
intervención manual más cercana que DDM sí registra, y el tambo la aceptó
como proxy.

`rutina.sql_rutina` ahora trae `CASE WHEN y.ManualMode = 1 THEN 1 ELSE 0
END AS control_manual` (solo la rotativa la pide: la convencional no tiene
brazo automático que reemplazar a mano). `_analizar_sesion` calcula el
componente `paradas_rotativa` con el mismo criterio lineal que "Evaluación
de Incidentes" (`100 × (1 − controles_manuales/vacas)`), y `rutina.PESOS` ya
tiene `"paradas_rotativa": 10` — con esto los pesos de Manejo de la rotativa
vuelven a sumar 100 exacto.

**Bug encontrado y arreglado en el camino: `normalizar_pesos` colaba claves
rotativa-only a la convencional.** La función siempre completaba los
huecos de un `pesos` parcial contra `rutina.PESOS` (el universo de la
rotativa) sin importar para qué sala se estaba llamando — inofensivo
mientras las dos salas tuvieran EXACTAMENTE las mismas 8 claves, pero con
"paradas_rotativa" como novena clave solo de rotativa, la convencional
terminaba heredando peso 10 para un componente que en esa sala vale
siempre 100 (nunca pide `control_manual`), inflando el score sin que nadie
lo hubiera pedido. Se agregó un parámetro `defecto` a `normalizar_pesos`
(el universo de claves válidas y sus valores por defecto) y
`salas.convencional.analizar_dia`/`resumen_dia` ahora pasan
`pesos_defecto=PESOS` (el de ESA sala) explícitamente en vez de dejar que
`rutina.py` asuma el suyo. Vale la pena recordar esto si algún día se
agrega una clave nueva que no sea universal a las tres salas.

**Orden de los componentes en pantalla, y por qué algunos no se muestran.**
`_analizar_sesion` arma `detalle` en el orden pedido por el tambo:
`prep_90s, identificacion, lerdas, manejo_corral, entre_grupos,
mezcla_rodeos, ocupacion, paradas_rotativa, flujo` — ese orden, filtrado por
peso > 0 en el frontend (`pintarRutinaSesion`), da EXACTO la lista y el
orden de las dos planillas del tambo (rotativa sin manejo_corral/flujo,
convencional sin ocupacion/flujo/paradas_rotativa, con manejo_corral ANTES
que entre_grupos — por eso ese orden y no el alfabético). El editor de
pesos (⚙ Configurar análisis) sigue leyendo la lista COMPLETA sin filtrar,
así que un tambo puede reactivar cualquiera de estos sin tocar código.

## Un puntaje por debajo de 100 nunca se muestra como 100 (06/10/2026)

Reportado con San José (sala convencional): identificación, manejo de corral,
entre grupos y mezcla de rodeos en 100%, y el tambo sabe que hay vacas sin
identificar. Investigado contra la copia local de `SanJose` antes de tocar nada:

**La identificación de San José es de verdad ~99,7-99,8%, no 100.** El comodín
(`BasicAnimal.Number = 0`) tiene 153 ordeños en 30 días sobre 38.026 (0,4%; de 0
a 7 por día sobre ~1.280). Se descartó que haya otra forma de guardar los sin
identificar: `SessionMilkYield.BasicAnimal` nunca es NULL ni huérfano,
`SessionMilkYieldEx.ManualID` es 0 en las 217.201 filas (la carga manual no se
usa, o no queda registrada), los 79 animales con `Number = -1` son registros de
"Nacida muerta" sin un solo ordeño, y `UnknownTransponderId` apunta a una vaca
ficticia que no está en `BasicAnimal`. O sea que ~3 ordeños por día SÍ quedan a
nombre del comodín, y se perdían de vista por el redondeo: la curva de
identificación (100→100, 90→85) los lleva a 99,6 y `round()` mostraba "100%".

**`rutina._redondear`**: igual que `round()` salvo que un valor menor que 100
nunca da 100 (99,6 → 99). Se usa en los componentes del detalle, los
incidentes y los puntajes de sesión y del día. Un 100 exacto sigue siendo 100.
Verificado en tres tambos (La Ponderosa, La Martina, San José): de 321 valores
cambiaron 22, todos de 100 a 99 en componentes que no estaban exactamente en
100, y ningún puntaje de sesión se movió (La Ponderosa queda igual).

**LO QUE NO SE ARREGLÓ ESE DÍA, y se resolvió el 07/10 (ver la sección de abajo):
"entre grupos" era casi imposible de bajar de 100 en San José.** El componente solo penaliza el
exceso de los huecos que superan 3 veces la mediana de la PROPIA sesión, y en
San José el cambio de rodeo tarda una mediana de 8 a 10 minutos (492-579 s,
medido en 3 sesiones): hay que pasar de 30 minutos para que reste algo. Es
calificar a la sala contra sí misma, lo mismo que se evitó con el objetivo de
entrada→leche. "Vacas lerdas" tiene la misma forma (1,5× la mediana de la
sesión: da 91-99 aunque toda la sesión sea lenta). La salida es la misma que
`umbral_prep_s`: que el tambo cargue en ⚙ Configuración cuánto es un tiempo
aceptable entre rodeos (y entre mangadas), sin inventar un número en el código.

Cuando se mira una base local de una sala convencional: ni `delpro_lectura` ni
la copia de San José estaban disponibles (4060 y `RECOVERY_PENDING`); se analizó
con una conexión propia de solo lectura con autenticación de Windows, sin tocar
la configuración del tambo.

## La base de datos de cada tambo se elige en ⚙ Configuración (03/11/2026)

Antes la base (`DDM`, `DDM_LAMARTINA`, `SanJose`...) solo se podía fijar en
`tambos.py`. Ahora la sección "Conexión a la base" tiene un campo **Base de
datos** (`base_datos` en `configuracion_tambo.py`) que pisa la de `tambos.py`
(`tambos._config_manual`); vacío = la declarada ahí. El tambo SIGUE teniendo que
existir en `tambos.py` (id, rebaños): esto cambia a qué base apunta, no crea
tambos nuevos.

**"Ver bases"** (`GET /api/configuracion/bases`, `db.listar_bases`) conecta a
`master` con la conexión GUARDADA y lista las bases con `HAS_DBACCESS = 1`: las
que ESE usuario puede abrir. Es a propósito un filtro de acceso y no una lista
de todo el servidor: un `delpro_lectura` huérfano en una base recién restaurada
(el error 4060 de siempre) simplemente NO aparece, y eso sirve de diagnóstico
(en esta PC ofrece `SanJose` y no `DDM_LAMARTINA`). Si se cambió IP, usuario o
contraseña hay que guardar antes de pedir la lista.

Tres decisiones, todas medidas:
- **El nombre se valida** (`[A-Za-z0-9_.-]`, hasta 128): va dentro de la cadena de
  conexión (`DATABASE=...;`) y un `;` o `=` agregaría atributos de conexión.
  Probado con `DDM;Encrypt=no`, `a b`, `x=y` y 200 caracteres: todos rechazados (400).
- **Al guardar con una base distinta se descarta lo calculado de ESE tambo**
  (`_olvidar_datos_de`: caché, "esta base no tiene tal tabla" y `_tiene_bcs`). El
  caché dura 30-60 min y, sin esto, seguiría mostrando la base anterior. Solo
  toca las claves del tambo editado (verificado con un segundo tambo).
- **`listar_bases` NO pasa por el semáforo de consultas pesadas** (`_slot_for`):
  es metadatos instantáneo y, haciéndolo esperar turno, la pantalla de
  Configuración se colgaba detrás del calentamiento del tablero. Aun así, con
  SQL Express saturado tardó de 30 a 40 s en loguear (medido en esta PC), así que
  la pantalla avisa que puede demorar.

## Tiempos muertos de la sala convencional: SALA PARADA (07/10/2026)

El tambo mostró el gráfico de una sesión de San José con minutos sin ordeñar al
inicio y entre rodeos, y "Sin tiempos muertos entre grupos" en 100%. Se rehízo
la medición de `entre_grupos` y `manejo_corral` en `salas/convencional.py`
(`_huecos_por_rodeo`); la rotativa NO cambia (verificado: 0 de 6 sesiones de
La Ponderosa con diferencias).

**Definición, acordada con el tambo: tiempo muerto = ningún animal ordeñándose,
en los dos lados a la vez**, entre el primer y el último ordeño de la sesión.
La vaca ordeña de su arranque de leche a su retiro (`hora_coloc` → `hora_fin`).
Se probó primero "de la identificación al retiro" y NO sirve: la sala casi
nunca queda vacía así (2-4 minutos), porque la vaca se identifica al entrar y
espera.

**Por qué la medición anterior daba 100.** Medía el tramo entre la
identificación de la última vaca de un rodeo y la de la primera del siguiente
—que incluye el ordeño en curso de la otra mangada—, y solo penalizaba lo que
pasara 3 veces la MEDIANA DE LA PROPIA SESIÓN. En San José esa mediana es de 8 a
10 minutos: hacían falta ~30 de espera para perder un punto. Calificar a la sala
contra sí misma, otra vez.

**Medido en San José, 42 sesiones de 14 días** (sala parada, en minutos):

    entre rodeos (64 huecos)      mediana 2,4   p75 3,4   máx 11,9
    dentro de un rodeo (90)       mediana 1,0   p75 1,7   máx 15,2
    % de la sesión parada         mediana 3,2%  p75 5,2%  máx 11,1%
    arranque hasta 8 vacas a la vez   mediana 1,0   máx 1,8

**Cómo puntúa ahora.** Tolerancias ABSOLUTAS por tambo (⚙ Configuración › Sala,
`tol_cambio_rodeo_s` / `tol_mangada_s` / `tol_arranque_s`; por defecto
**180 / 120 / 180 s**, los p75 de arriba). Lo que pasa de la tolerancia de cada
hueco es EXCESO; el puntaje es `100 × (1 − exceso_total / 15 min)`, o sea que
llega a 0 con 15 minutos de exceso acumulado en la sesión. El arranque lento
(minutos hasta tener 8 vacas ordeñándose juntas) suma al exceso de "entre
grupos": el peso no cambió (15% y 15%). Con un solo rodeo y arranque normal,
"entre grupos" es "sin dato" (se excluye), no 100. El texto de cada hallazgo
dice hora, duración y entre qué rodeos ("Sala parada 15,2 min, 04:21–04:37, al
cambiar de rodeo (8 → 10)"); el rodeo se nombra por BLOQUE y no por la última
vaca que terminó, porque esa puede ser una suelta ("10 → 10" confundía).

**Resultado en San José (42 sesiones):** "entre grupos" baja de 100 en 14
(mínimo 18) y "manejo de corral" en 17 (mínimo 14); los puntajes de sesión
van de 67 a 84, mediana 79,5. Ninguno en 100. Un 100 sigue siendo posible y
significa que no hubo exceso.

**Los hallazgos de ocupación ya no se listan si el componente pesa 0**
(`rutina._analizar_sesion`): la convencional lo sacó de Manejo y esos "el lado 2
quedó 22,8 min sin ninguna vaca" —medidos contra la mediana de la propia sesión—
repetían y contradecían a los de sala parada.

**OJO con La Martina**: los defaults son de San José. Con ellos "manejo de
corral" da mediana 59 y varias sesiones en 0 (el 09/08 01:58 da 18 de score):
sus mangadas y rodeos son otros. Cada tambo tiene que cargar SUS tres números;
es la misma regla que el objetivo de entrada→leche. Y cambió el score de La
Martina respecto de los valores que figuran más arriba en este archivo.

## Días INCOMPLETOS fuera de los promedios por día (31/08/2026)

Reportado por el tambo: "Horas/día en ordeño" daba un número imposible. Tuvo
DOS causas distintas, arregladas una después de la otra:

**1. La cuenta estaba mal (daba 24,4 h/día).** Sumaba `(arreo + permanencia/2)`
de CADA rodeo. `permanencia_min` es entrada de la PRIMERA vaca del grupo →
salida de la ÚLTIMA: con rezagadas esa ventana se estira y SE PISA con la del
grupo siguiente, así que sumar los 7 rodeos cuenta el mismo tiempo de sala
varias veces (44 h de permanencias sumadas en un día de 24). Y el arreo pasa
FUERA de la sala, en paralelo con el ordeñe de otro grupo. Ahora suma la
duración de las SESIONES del día, que es lo que la tarjeta dice medir y queda
acotado por construcción.

**OJO con las dos tarjetas, que miden cosas distintas y no tienen por qué
coincidir**: "promedio por rodeo" mide cuánto está fuera del corral UNA vaca
(ahí arreo y permanencia/2 SÍ corresponden); "total de la sala" mide cuánto
trabajó la SALA. La columna "Total del día (todos los rodeos)" de la tabla de
detalle es la PRIMERA cuenta, no la segunda — el texto de esa tabla lo aclara
porque ya se había prestado a confusión.

**2. Un día a medias tiraba el promedio abajo.** La copia de DDM corta a mitad
de un día y ese día entraba al promedio con el mismo peso que uno entero.
Medido en producción sobre el rango 01-31/08:

    dias    horas/dia   vacas/dia
    25 (con el parcial)     13,4        1620
    24 (sin el parcial)     13,9        1666

El 25/08 tenía UNA sesión de 68 min contra los 13,1-14,0 h de un día normal.
Es el MISMO error que ya estaba documentado para la tasa de concepción (los
últimos meses censurados inventaban un derrumbe).

**LA REGLA: un día entra sólo si tiene al menos `ordenos_dia` sesiones**
(`app._dias_completos`, y la misma lógica en `index.html` para la tarjeta
gemela — que las dos pantallas den el mismo número es regla del tablero).

`ordenos_dia` lo carga el tambo en ⚙ Configuración → Sala de ordeño. **NO se
deduce de `CMSGroupMilkSetting.NumberOfMilkings`**: hay tambos de 2 y de 3
ordeños y quien sabe la rutina es el tambo — misma regla que ya rige para los
umbrales de retirada, `umbral_prep_s` y las duraciones de etapa del lavado.
Vacío = no se descarta ningún día (comportamiento de antes).

Dos guardas, las dos deliberadas:
  - **Si NINGÚN día llega al mínimo se devuelven TODOS.** Eso significa que el
    número configurado no coincide con lo que trae la base, y dejar la tarjeta
    en blanco esconde el problema en vez de mostrarlo.
  - **El descarte NUNCA es silencioso**: el detalle de la tarjeta dice sobre
    cuántos días promedió y cuántos dejó afuera. Un promedio sobre 24 días no
    puede leerse como si fuera sobre 25.

**Un día de 4 sesiones NO se descarta** (el filtro es "al menos", no "igual
a"). Aparecen porque DelPro, cuando el tambo arrancaba antes, asignaba mal las
sesiones y pasaba ordeños a la sesión anterior; el tambo ya lo corrigió. El
14/08 es uno de esos: 4 sesiones, pero el día cierra en 13,7 h normales.

Los promedios por SESIÓN (ordeños/hora, litros/hora) **no** se filtran: son
tasas, no sumas, y el día parcial no las distorsiona igual.

## "Respuesta inválida del servidor" en SERVER-DELPRO: cómo se diagnostica (31/08/2026)

El tambo reportó ese texto en las dos tarjetas de Rendimiento Sala. **Se
resolvió reiniciando el proceso, y NUNCA se llegó a capturar el traceback**:
sabemos cuándo se arregló, no exactamente por qué fallaba. Lo que sigue es
para que la próxima vez se agarre *mientras* está fallando.

**QUÉ SIGNIFICA ESE TEXTO, exactamente.** Sale de `pedirJSON` (index.html)
cuando la respuesta **no es ok Y el body no es JSON** — o sea la página HTML
de error de Flask (un 500), o una página de error de Cloudflare. No es "no
hay datos" ni "la consulta tardó": esos casos tienen sus propios mensajes.

**Lo que se descartó con medición, para no volver a recorrerlo:**

- Túnel y producción: responden bien (401 JSON en la API, 302 a /login).
- Base de producción: conecta, `delpro_lectura` entra. **NO** era el
  problema del restore que deja el usuario huérfano (error 4060).
- Dependencias: todas importan, y en las MISMAS versiones que desarrollo
  (numpy 2.5.1, cv2 5.0.0, pymodbus 3.14.0, flask 3.1.3). ODBC Driver 18
  presente.
- Los dos endpoints, apuntando a la base de PRODUCCIÓN desde la PC de
  desarrollo, devuelven 200 con JSON válido. O sea: ni el código ni los
  datos producían el error.

**PRODUCCIÓN CORRE PYTHON 3.14, y desde el 10/12/2026 los `.bat` lo piden por
su ruta.** El intérprete medido (3.14.6) es
`C:\Users\DelPro\AppData\Local\Python\pythoncore-3.14-64\python.exe`, instalado
por el **Python Manager de la Microsoft Store**. Antes `iniciar.bat` arrancaba
con `python` a secas, que abre la última versión instalada: **una versión más
nueva habría cambiado la de producción sin que nadie tocara nada**, con
dependencias de binarios nativos de por medio (`pyodbc`,
`opencv-python-headless`, `numpy`, `vosk`). Ahora todos los `.bat` que corren
Python lo buscan con `buscar_python.bat` (Python Manager, instalador clásico,
`C:\Python314`, `py -3.14`); si no hay ningún 3.14 usan `python` y lo dicen en
la ventana, para no dejar el servidor caído. El panel lanza LactIA con el mismo
intérprete con que se abrió (salvo que se haya cargado otro en sus ajustes).
Un `.bat` nuevo hace lo mismo (`tests/test_arranque.py`).

**Al editar un `.bat` que ya está en el servidor:** `git reset --hard` lo
reemplaza mientras puede estar corriendo, y `cmd` sigue leyendo el archivo nuevo
**desde la misma posición**. En `actualizar.bat`, lo que está antes de la línea
del `git reset` tiene que quedar igual byte por byte. En los demás, la ventana
vieja retoma cuando muere su Python: desde esa posición no puede haber nada que
arranque otro servidor.

**LOS DOS `servidor.py` DEL ADMINISTRADOR DE TAREAS NO SON DOS INSTANCIAS.**
Se ven así:

    7508    "python"  servidor.py
            -> C:\Program Files\WindowsApps\PythonSoftwareFoundation.PythonManager...\python.exe
    12496   ...\pythoncore-3.14-64\python.exe  servidor.py   <- ESTE tiene el puerto

El primero es el **shim** de WindowsApps que resuelve `python`; el segundo, el
intérprete real que lanza. Mismo segundo de creación, y **sólo el segundo
escucha el 5310**. El lock de instancia única está funcionando: no hay que
matar los dos. Se distinguen con `Get-Process python* | Select-Object Id, Path`
y `Get-NetTCPConnection -LocalPort 5310 -State Listen`.

**HAY DOS COPIAS DEL PROYECTO EN ESA MÁQUINA, y una es basura vieja:**

    C:\delpro-analitica                              <- LA QUE CORRE (git pull acá)
    C:\Users\DelPro\Desktop\delpro-analitica-deploy  <- restos del 25/07, NO corre

**Para saber cuál corre, mirar `.servidor.lock`**: el proceso vivo lo mantiene
abierto en SU carpeta, y en la del Desktop directamente no existe. El nombre
`-deploy` engaña: no es la instalación productiva. (Costó un rato de esta
investigación creer lo contrario.)

**Trampa del diagnóstico: el caché es POR PROCESO.** Un script que pega a los
endpoints en un proceso nuevo arranca con el caché vacío, recibe 202
"calentando" y **nunca pasa de ahí** si sale y vuelve a entrar — el hilo que
llena el caché es daemon y muere con el proceso. Hay que ESPERARLO adentro
del mismo proceso, o pegarle al servidor que ya está corriendo.

**`_refresh_rendimiento_async` se traga la excepción** (`except Exception:
pass`, no cachea el error). Consecuencia que conviene tener presente al
diagnosticar: si la consulta de fondo falla, el endpoint devuelve **202 para
siempre** y la pantalla dice "Calculando…", nunca un error. Así que un 500 en
esa pantalla NO viene de esa consulta: viene del código que corre en el hilo
del request (`analizar_rendimiento`, `_nombres_grupos`, `_grupos_ordene`,
`armar_identificacion`).

**`diagnostico_rendimiento.py`** (raíz del repo) hace todo esto de una: imprime
versión/intérprete/carpeta, versiones de las dependencias nativas, drivers
ODBC, la conexión a la base, y los dos endpoints — primero contra **el
servidor que está corriendo** (entrando con una cookie de sesión firmada con
la propia secret key) y después en su propio proceso con
`PROPAGATE_EXCEPTIONS`, para que salga el traceback completo en vez del HTML
de error. Es de sólo lectura: no escribe en la base, no manda alertas, no
toca configuración. Se corre parado en la carpeta del proyecto y con el
intérprete que tiene el puerto.

## "Rutina de ordeño" juntaba ordeños: DOS causas, no una (31/08/2026)

Reportado por el tambo: la pantalla mostraba sesiones de 12 h con 3.150 vacas
—el doble de un ordeñe real— y con eso el score y todos los tiempos salían
calculados sobre una mezcla de dos ordeños.

**Medido en producción antes de tocar nada** (21/08/2026, 7.155 visitas):

    ANTES    23:56-12:22   12,4 h   3150 vacas   score 84   <- dos ordeños
             15:23-19:44    4,3 h   1639 vacas   score 92
             23:59-04:34    4,6 h   1642 vacas   score 94

    DESPUES  23:56-04:28    4,5 h   1636 vacas   score 94
             07:22-12:22    5,0 h   1514 vacas   score 92
             15:23-19:44    4,3 h   1639 vacas   score 92

**CAUSA 1 — `analizar_dia` tenía una COPIA INLINE del corte por hueco.**
Nunca llamaba a `_separar_sesiones`, así que jamás llegaba a preguntar por
`CMSDeviceVisit.ParlorSession` y se quedó con el criterio que el resto del
código ya había abandonado. Ahora llama a la función compartida, y
`sql_rutina` trae `ParlorSession` (el JOIN a `CMSDeviceVisit` ya estaba: no
costó nada). **Ojo con esto al leer el código: había TRES lugares distintos
armando visitas desde filas, y sólo dos leían `sesion_parlor`.**

**CAUSA 2, y es la que de verdad producía el pegoteo — el filtro por día.**
`analizar_dia` conservaba todo bloque que SE SUPERPUSIERA con el día. Como la
consulta trae ±6h de margen, una sesión que arranca 23:59 (y pertenece al día
siguiente) entraba TAMBIÉN en el día que se estaba mirando: quedaban 4 bloques
donde el tambo hace 3 ordeños, y `_fusionar_hasta(4, 3)` pegaba los dos más
cercanos. Arreglar sólo la causa 1 NO cambiaba nada —verificado, los números
salían idénticos— porque la fusión volvía a unirlos igual.

Ahora cada bloque se asigna a **UN SOLO día** con `_dia_de_bloque` (la fecha de
su visita del medio), que es el criterio que `analizar_rendimiento` ya usaba.
Las dos pantallas cuentan las mismas sesiones, que es regla del proyecto.

**Verificado**: cinco días seguidos de La Ponderosa dan 3 sesiones de 4,3-5,5 h
y ~4.800 vacas por día; el 27/07 (el día con la `ParlorSession` faltante que
ya está documentado más arriba) sigue mostrando UNA sesión de 652 vacas sin
inventar las que faltan. Y con filas sintéticas, para las dos salas: la sesión
que arranca 23:50 se cuenta en el día siguiente, no se duplica entre días
consecutivos y no se pierde ninguna. La convencional —que no tiene
`ParlorSession` y sigue cortando por hueco— da lo mismo.

## Modo televisor: transmitir por Chromecast, 5 sectores fijos (31/08-01/09/2026)

`/tv` (ver más arriba, 25/08/2026) ganó soporte de Chromecast: un botón
"Transmitir a Chromecast" en ⚙ Configuración › Modo televisor, y después el
pedido del tambo de poder transmitir 5 "canales" — un sector fijo de la
pantalla (Ordeño en vivo, Producción del día, Producción por grupo, Calidad
de rutina, Alertas y pendientes) sin rotar, cada uno a una pantalla distinta.

**UNA SOLA aplicación registrada en la consola de Google Cast
(`pantalla_tv.CAST_APP_ID = "CFA16559"`), no cinco.** No es una cuestión de
costo (el registro es una vez por CUENTA, no por app) sino de mantenimiento:
el receiver que registra la consola apunta a una URL FIJA, y esa URL sólo
puede llevar el token vigente en el momento de registrarla. Como el token se
puede rotar desde la misma pantalla de Configuración (y rotarlo dice
explícitamente "la pantalla vieja deja de funcionar"), CADA app registrada
con ese token quedaría muda la próxima vez que alguien lo rote — y con 5
apps, arreglarlo es registrar 5 URLs de nuevo a mano en la consola de Google,
no una.

**Los 5 sectores se transmiten con la MISMA app ya conectada**, mandándole un
mensaje por un namespace de Cast (`urn:x-cast:com.analiticastambo.tv`) al
receiver que ya está corriendo — no relanzando la sesión con otra URL (que
además el SDK de Cast no deja hacer para un Custom Web Receiver: la URL que
carga es la registrada, fija, el sender no se la puede pisar). El botón
"Transmitir <sector>" de la Configuración conecta (o reusa la conexión si la
pestaña ya está transmitiendo) y manda `{vista: <clave-o-null>}`; el receiver
(`tv.html`) escucha ese namespace y pinea el sector con
`window.__pantallaTv.fijarVista(clave)`, sin recargar la página. `null` (el
botón "🔁 Rotación completa") vuelve al comportamiento de siempre.

**`?vista=<clave>` en la URL es la MISMA función, por otra puerta.** Sirve
para abrir un sector fijo en cualquier navegador, con o sin Chromecast —
`/tv` la valida server-side contra `pantalla_tv.VISTAS` (una clave inventada
o vacía se ignora, no rompe la página) y la pasa al template como
`vista_fija`; el canje de token (`?token=...`) la preserva a través del
redirect a la URL limpia.

**Una pestaña del navegador sostiene UNA transmisión.** `requestSession()`
de Cast, si esa pestaña ya tiene una sesión activa, no vuelve a preguntar el
dispositivo — resuelve con la sesión que ya hay. Eso es justo lo que se
quiere para cambiar de sector una pantalla ya transmitiendo (un click, sin
recastear), pero significa que para tener VARIAS transmisiones a la vez (una
pantalla con el ordeño en vivo, otra con las alertas) hay que abrir
Configuración en una pestaña por Chromecast — está explicado así en la
propia tarjeta, no es una limitación oculta.

Probado (sin llamar a Google): el canje de token conserva `?vista=` a través
del redirect; una clave inventada cae a `null` sin romper la página;
`/api/tv/config` sigue trayendo las 5 claves reales de `pantalla_tv.VISTAS`
en orden, no las tildadas para la rotación. Del lado del receiver, extraído
el propio `tv.html`: pinear oculta la barra de progreso y el reloj sigue
andando pero la vista no avanza (500 vueltas del tic sin cambiar), un
mensaje con una clave inventada cae a rotación en vez de romper, y
"Rotación completa" libera el pin. Del lado del sender, extraído el propio
`index.html` con un `cast.framework` mockeado: se arman los 6 botones en
orden (Rotación + los 5 sectores), el mensaje manda la clave exacta (o
`null`, no `""`, para "Rotación"), dos clicks en la misma pestaña reusan la
sesión en vez de reconectar, y cancelar el selector de dispositivos no
muestra un error feo. Se verificó además que el namespace del sender y el
del receiver son el mismo string LITERAL, comparando los dos archivos —
un typo ahí manda el mensaje pero el receiver nunca lo escucha, sin ningún
error visible en ningún lado.

**Registrar cada Chromecast por número de serie ANTES de probar en un
dispositivo real, o publicar la app para no tener que hacerlo** (aclarado
el 01/09/2026, contra la documentación oficial de Google — no se asumió de
memoria: https://developers.google.com/cast/docs/registration).

Mientras la app (`CFA16559`) siga SIN PUBLICAR, sólo puede transmitir a los
Chromecast que se hayan registrado uno por uno como dispositivo de prueba en
`cast.google.com/publish` (serie del equipo, esperar ~15 min, reiniciarlo).
No hay un tope documentado de cuántos se pueden registrar así — la duda de
"Google permite 5" que arrancó este feature no aparece en la documentación
oficial; probablemente se confundió con algún límite viejo o con otro
producto de Cast.

**PUBLICAR la app saca ese requisito por completo**: una vez publicada,
funciona en cualquier Chromecast sin registrar nada. El trámite es liviano
(nombre, descripción, ícono, la URL del sender) y no aparece review de
diseño ni demora de aprobación en la documentación.

**OJO al publicar: NO tildar la opción de listado** ("choose whether to
list your application on Google properties such as chromecast.com/apps").
Publicar y listar son cosas DISTINTAS — publicar solo saca el requisito de
registrar dispositivos; listar además pone la app en un directorio público
donde cualquiera podría encontrarla y transmitirla a su propio televisor.
Como la URL del receiver ya tiene el token pegado (ver más arriba), alguien
así vería los datos reales del tambo hasta que se rotara el token. Publicar
SIN listar deja el `CFA16559` tan privado como está hoy — vive sólo en
`/api/tv/config`, gateado por rol admin — sin la vuelta de registrar cada
equipo. La seguridad real no depende de esto de todos modos: sigue siendo
el token, que no cambia ni con publicar ni con listar.

**El botón "Transmitir" quedaba SIEMPRE oculto en producción: al script del
SDK de Cast le faltaba `?loadCastFramework=1` (04/09/2026).** Reportado por
el tambo con la app ya publicada, HTTPS, Chrome — las tres condiciones que
hacían sospechar de otra causa. Diagnosticado EN VIVO, no adivinado:
`window.cast` en la consola del navegador del tambo dio `undefined`.
Confirmado contra la guía oficial de Google
(developers.google.com/cast/docs/web_sender/integrate): el script se tiene
que cargar con `?loadCastFramework=1` para que exponga `cast.framework.*`
— sin ese parámetro `window.cast` puede quedar directamente sin definir.
Todo este código (`CastContext`, `CastReceiverContext`) ya estaba escrito
contra esa API desde el primer commit del botón; el parámetro faltaba
desde entonces, no es un requisito de una versión nueva del SDK.

Si "Transmitir" vuelve a desaparecer, el primer chequeo es ESTE, en la
consola del navegador de quien lo reporta:

    window.cast   // tiene que devolver un objeto, no "undefined"

Si da `undefined`, revisar que `templates/index.html` siga cargando
`cast_sender.js?loadCastFramework=1` (con el parámetro) antes de sospechar
de HTTPS, del navegador o de la publicación de la app en Google Cast — esas
tres ya se descartaron una vez para este mismo síntoma.

**Y con `window.cast` ya cargado, "Transmitir" se quedaba colgado en
"Buscando Chromecasts…" para siempre, sin error en la Console — Chrome
tenía en caché que la app estaba SIN publicar.** Mismo día, después de
arreglar lo de arriba. Descartado uno por uno, con evidencia, antes de
llegar a esto: el Chromecast SÍ aparecía en el "Transmitir…" nativo de
Chrome (3 dispositivos, red y mDNS bien); el Firewall de Windows permite
mDNS incluso en perfil "Público" (`Get-NetFirewallRule -DisplayName
"mDNS*"` mostró el de entrada habilitado para Public); ni Flask ni
Cloudflare mandan `Content-Security-Policy` ni `Permissions-Policy` (se
verificó con `curl -I` contra el sitio real, no de memoria). La app ya
estaba publicada del lado de Google — el problema era que ESTA sesión de
Chrome había consultado el estado del `CFA16559` ANTES de publicarla, y se
quedó con esa respuesta vieja. **Se resolvió solo con una ventana de
incógnito** (arranca sin ese caché). Si vuelve a pasar tras publicar o
cambiar algo en la consola de Google Cast, probar incógnito ANTES de
sospechar de la app o de la red — ese descarte largo ya se hizo una vez.

## Rutina de ordeño: pestaña "Rodeos por día" (03/11/2026)

Replica la planilla por grupo de DelPro (flujos 0-15/15-30/30-60/60-120, retirada, pico,
% flujo bajo, duración, kg/vaca) pero DÍA POR DÍA y comparable. Las DOS salas desde el 04/11/2026: `sql_flujos_rodeos_dia` en `salas/convencional.py` y, para
la rotativa, `flujos.sql_rodeos_dia` (salas que no la definan contestan `no_disponible`). Comparte permiso con "Flujos de ordeño" (`'flujos'`, solo admin).

- **El rodeo es el del DÍA** (`AnimalDaily.AnimalGroup`), no el actual. `MilkingGroup` viene
  NULL en todas las filas de La Martina. Ver "Los DOS criterios de rodeo".
- **Ventana desde el último día con datos de la base**, no desde hoy (`sql_ultimo_dia_ordeno`).
- **El rango literal de `ad.[Date]` es obligatorio** en el JOIN a AnimalDaily: sin él el plan
  deja de usar el índice por fecha (7 días: 0,1 s con rango, 38 s sin él). `FORCE ORDER` solo
  no alcanza.
- `SessionMilkYield.AnimalDaily` (FK directa) NO coincide con fecha+vaca en 1/3 de los
  ordeños: se usa el JOIN por fecha+animal, que cubre el 100%.
- Un endpoint, una consulta; el frontend arma el total del tambo (pondera por ordeños; suma
  ordeños/vacas/kg), el gráfico y la planilla con día A vs día B (flechas neutras, sin
  juzgar bueno/malo). Día con <60% de la mediana de ordeños = "parcial".
- Los errores del refresco en segundo plano se guardan en `_rodeos_dia_error` (60 s) y salen
  como 502, para no dejar la pantalla en "calentando" para siempre.
- **Tiempos medidos** (La Martina, backup 02/11, caché tibia): 7 días 0,8 s, 30 días 1,6 s, 90 días 5,5 s. En frío la
  primera lectura va a disco y tarda 35-45 s (SQL Express con poca RAM).
- Un rodeo con un solo ordeño ese día (p. ej. "Pre-Parto": 1 vaca, 0 kg) da promedios sin sentido (100% flujo bajo).
- **Rotativa (04/11/2026)**: el rodeo del día sale de `AnimalDaily.AnimalGroup` por el enlace directo de la
  bajada (`SessionMilkYield.AnimalDaily`). Medido en La Ponderosa (7 días, 28.568 ordeños): el enlace cae en la
  fecha del ordeño en el 99,95% y su rodeo coincide con `CMSDeviceVisit.VisitedInGroup` en el 96,7% de las
  visitas que lo tienen (viene NULL en el 17%); `BasicAnimal.[Group]` (hoy) coincide solo en el 88%. Mide
  SEGUNDOS de flujo bajo (`coloc_seg`, columna "Colocación") y no el porcentaje: cada sala trae una de las dos y
  la pestaña ofrece solo las medidas que traen datos (`rodArmar` -> `metricas`). Tiempos en `DDM` local:
  14 días 2,8 s, 45 días 4,6 s.
- **Solo los rodeos de ordeñe de este tambo**: el endpoint descarta las filas cuyo `numero` no esté en
  `sala.sql_grupos()` (en la rotativa entraban "Animals SB" y "VO Don German", y Secas/PreParto con un puñado
  de ordeños; en La Martina "Pre-Parto"). Si esa lista viene vacía no se filtra.

## Análisis de Producción: página propia, tres pestañas (03/11/2026)

Menú lateral "📈 Análisis de Producción" (`produccion` en `auth.PAGINAS_POR_ROL`, solo admin). Pestañas:
**Producción por rodeo**, **Producción por días en leche** y **Flujo por días en leche**. Un período A
(últimos N días completos) contra un B (los N anteriores), N = 7/14/30 elegible; la ventana de datos es de
30 a 120 días y termina en el ÚLTIMO día con datos de la base, no en hoy.

- `produccion.py`: las consultas de producción salen de `AnimalDaily` (una fila por vaca y día) y son las
  mismas en rotativa y convencional. El flujo por DEL es de cada sala (`sql_flujos_del_dia` en
  `salas/convencional.py` y `salas/rotativa.py` -> `flujos.sql_por_deo_dia`). Endpoints:
  `/api/produccion/analisis` (rodeo + DEL, una vez) y `/api/produccion/flujos_del` (aparte: recorre los
  ordeños uno por uno). Helper común de caché con error visible: `_servir_analisis` en `app.py`
  (lo usa también `/api/rutina/rodeos_dia`).
- **Los tramos de DEL son los de "Flujos de ordeño"** (`flujos.DEO_BUCKETS`: 0-30, 31-60, 61-90, 91-120,
  121-150, 151-200, 201-300, 300+) para poder leer una pantalla al lado de la otra.
- **Filtrar por los rodeos de ordeñe de ESTE tambo** (`salas.grupos_subquery(tambo)`, pasado como `grupos_sub`
  a `sql_por_rodeo_dia`/`sql_por_del_dia`): la base DDM la comparten varios tambos y sin ese JOIN aparecían
  "VO Don German", "Animals SB", "Vaq Parir Junio" (en `DDM` local 226 filas de rodeo -> 175 con el filtro). Probado
  de punta a punta en el navegador con La Ponderosa (rotativa): las tres pestañas andan; el flujo muestra
  "Colocación" (segundos) en vez de "% bajo", que es lo que mide esa sala.
- **`BasicAnimal.Number > 0`** siempre: la vaca comodín acumula los kg de todas las ordeñadas sin ID
  (un día "una vaca" tenía 13.409 kg y llevó la banda 0-30 a 153 kg promedio).
- **`IsYieldValid` es la marca de "total del día completo" y los kg por vaca se calculan SOLO con días
  válidos.** Esto corrige lo que figuraba más arriba ("IsYieldValid no sirve"): medido en La Martina
  (15-20/10, días completos) la misma vaca da 41,9 kg en Rodeo 1 con día válido y 27,3 kg sin él; la marca
  se reparte parejo (80-93% por rodeo, 84-93% por tramo de DEL), así que no sesga. Sin esto, cada ordeño
  que falta en la base baja el promedio sin que haya bajado la leche. Las consultas devuelven `vacas` (con
  leche), `vacas_v` y `kg_v` (válidas). La producción total es una ESTIMACIÓN (`vacas` por el kg/vaca de las
  válidas) y la pantalla lo dice.
- **La base de La Martina tiene días con ordeños faltantes** (backup 02/11): 2.148 ordeños el 21/10 y 2.157
  el 23/10 contra ~2.900; 643 el 24/10, 927 el 25/10, 1.612 el 26/10. Un día se marca incompleto si sus vacas
  VÁLIDAS son menos del 60% de la mediana (el último día casi siempre: la marca se cierra de noche, 11/01 tenía
  29 de ~900). Esos días no entran en A ni B. El conteo de vacas con leche NO sirve para detectarlos (el
  21/10 tenía 1.011 vacas y 26 kg/vaca).
- Mínimos: no se dibuja un rodeo/tramo con menos de 5 vacas válidas en un día, ni se muestra el promedio de
  un período con menos de 30 vacas-día u ordeños (una vaca sola "es" el promedio del rodeo).
- **`EndTime` de `SessionMilkYield` trae un relleno en algunos días** (resuelto el 03/11/2026, ver
  "`EndTime` de relleno" abajo): 26/10 526 ordeños, 27/10 1.172 (46% del día), 28/10 777, 29/10 53, 30/10 62,
  01/11 63 (y antes: 21/10 484, 23/10 494, 24/10 877). La duración da de -10.000 a -40.000 s.

- Tiempos medidos (La Martina nov, caché tibia): producción 0,1-0,2 s, flujo por DEL 0,8 s (30 días) y 2,4 s
  (90). La Ponderosa (`DDM` local, fría): 0,3 s / 2,7 s / 1,7 s a 30 días.
- Las bases locales de prueba: `DDM_LAMARTINA` (hasta 28/08) y `DDM_LAMARTINA_NOV` (backup del 02/11, hasta
  01/11), restauradas con `restaurar_lamartina.bat .\DELPRO <nombre>`.

### `EndTime` de relleno en la convencional (03/11/2026)

El relleno es SIEMPRE el mismo instante: **las 21:00:00 locales (= 00:00 UTC)**, no "un fin anterior" en general.
Para los ordeños que arrancan pasadas las 21:00 cae ANTES del comienzo (duración negativa); para los 40 que
arrancaron entre las 20:50 y las 20:59 cae DESPUÉS por 23-204 s (una duración falsa que parece un ordeño corto;
0,2% de ~22.400 filas del 24/10 al 01/11). No hay ninguna duración > 30 min del 24/10 al 01/11: el relleno nunca
da un ordeño largo.

**Qué distorsionaba** (La Martina nov, medido con el código anterior):

- **Duración de sesión**: `fin = max(hora_fin or hora_id)` toma el relleno, que es "verdadero". Sesiones de la
  tarde daban 191 min contra 367 reales (27/10 17:49) y las de la mañana 689 contra 366 (26/10 09:31). Eso arrastra
  los kg/h de Rendimiento Sala (599 contra 1.137 el 26/10).
- **Tiempo de ordeño** (`dur_prom_ordeño`, mediana de "lerdas"): -24.287 s de promedio el 27/10; mediana -26.725 s,
  que dejaba "sin lerdas" en 0% (toda la sesión "lerda") el 27/10 01:29.
- **Barras de rodeo del gráfico**: 135 de 174 con `fin < inicio` el 27/10 01:29.
- **Sala parada** (`entre_grupos`, `manejo_corral`) y **ocupación**: `_tramos_sala_parada` ya descartaba `fin <=
  inicio`, pero una vaca sin fin no ocupa la sala, así que con 15% de fines válidos la sala "estaba vacía" casi
  toda la sesión: **1.651 min de exceso en una sesión de 381 min** (27/10 01:29), 850 el 28/10 01:30.
- Score: con solo la capa 1 (abajo) las sesiones de madrugada subían 5 puntos (lerdas pasaba de 0 a 100 sobre una
  muestra sesgada) y el resto casi no se movía; con las tres capas ver el párrafo siguiente a la lista.

**Regla aplicada (tres capas, solo convencional):**

1. `salas/convencional.py` `_FIN_VALIDO`: `hora_fin` de `sql_rutina` y `sql_rendimiento` sale NULL si `EndTime <=
   BeginTime` (misma regla que `_DUR_SEG`). No se inventa una duración ni se reemplaza por otra hora: aguas arriba
   el código ya sabe qué hacer con un fin NULL (`hora_fin or hora_id`, `if hora_fin`).
2. `FIN_VALIDO_MIN = 0.9`: si menos del 90% de las visitas de la sesión tiene fin válido, `entre_grupos`,
   `manejo_corral` y `ocupacion` quedan SIN DATO (`_huecos_por_rodeo`, `_vacio_entre_mangadas`), con un `info` que
   dice el porcentaje. Medido: sesiones afectadas 15-56%, sanas 100%, rozadas 97-99%.
3. Lo mismo para "vacas lerdas", que vive en `rutina._analizar_sesion`: parámetro `fin_valido_min` (por defecto
   `None` = se puntúa siempre, que es la rotativa), que `convencional._opciones_score` pasa en `FIN_VALIDO_MIN`.
   Con 15% de fines la mediana era de 480 s (sesión sana: ~330) porque sobreviven pocas vacas que no son muestra.

Un componente sin dato sale del score y su peso se reparte (mecanismo de siempre), así que esas sesiones puntúan
sobre colocación + identificación + mezcla (65 de 100 puntos): 27/10 01:29 pasa de 31 a 47, 26/10 17:25 de 29 a 40,
28/10 01:30 de 29 a 45. Suben porque lo que se quitó era basura que puntuaba 0, no porque la sala haya mejorado.

**Invariante verificado** (antes y después sobre las mismas entradas, JSON completo de sesiones + hallazgos + fines
+ Rendimiento Sala): La Ponderosa 06/07 y 30/07 (73·73·69 y 78·78·79), San José 03-05/10 (80·92·95, 89·89·92,
90·84·93) y La Martina 20/10 y 25/10 idénticos. San José tiene 1 sola fila con `EndTime <= BeginTime` en 40 días
(27/09). OJO: la base local de La Ponderosa llega solo al 31/07; el 84·82·78 del 11/08 hay que verificarlo contra
producción. La consulta de la rotativa (`rutina.sql_rendimiento`, `s.EndTime`) NO se tocó: 0 filas con fin <=
comienzo en DDM desde julio.

**Lo que NO se resolvió:** los 40 ordeños con fin 21:00:00 DESPUÉS del comienzo (arriba) siguen contando como
cortos; atraparlos pide fijar las 21:00, atadas a la zona horaria del tambo. Y el 31/10 (día "sano") también cambia
por el margen de ±6 h: 3 y 33 filas con relleno caían en sus sesiones (la de la tarde pasa de 660 a 373 min).
Si el equipo vuelve a rellenar `EndTime`, el síntoma visible es "No se puede medir la sala parada: solo el N% ..."
en el detalle de la sesión.

## La Serenísima "no devuelve datos": el período actual arranca vacío cada mes (04/11/2026)

La tarjeta "Calidad de leche (La Serenísima)" de Entrega de Leche salía en cero (0 entregas, gráficos
vacíos). **No era un fallo de conexión**: con las credenciales de esta PC el login anda y la lectura también.
El 04/11 el período `actual` es noviembre y la página del comprador dice literalmente "TOTAL 0": La Serenísima
publica las entregas con DÍAS de demora (el 23/07 había 52 filas, o sea hasta el ~17/07: ~6 días), así que
los primeros días de cada mes no hay nada. El período `anterior` es el mes completo previo (1/10 al 31/10:
93 entregas, 2.198.584 litros). Los otros valores de `periodo` que se probaron (`mes`, `ultimo`, `2026-11`)
devuelven 0 filas: solo existen `actual` y `anterior`.

Qué se hizo (`laserenisima.py`, `app.py`, tarjeta en `index.html`):
- `laserenisima.obtener_periodos` trae los dos períodos con UN solo login; `app._laser_traer` los guarda en
  el caché `<tambo>:laser:<número>` como `actual`, `anterior` y `entregas` (combinada, en orden cronológico).
- `/api/laser/entregas` sin parámetro devuelve el actual y, si está vacío, el anterior con un `aviso`;
  `?periodo=actual|anterior` respeta lo pedido. La tarjeta tiene un selector "Período anterior / actual" y
  muestra el rango de fechas y el aviso.
- El cruce CICLA contra La Serenísima (`/api/entregas/comparar`) y el UFC del Tablero leen la lista combinada:
  sin eso quedaban ciegos los primeros días de cada mes.
- **La alerta de UFC (`_lineas_alertas_puntuales`) NO cambió**: cuenta las entregas del período EN CURSO sobre
  el umbral; sumarle el mes anterior habría cambiado lo que significa el mensaje.

## Menú lateral en árbol (06/11/2026; rehecho el 07/12/2026: íconos de línea y sigue el tema oscuro/claro)

El menú pasó de 17 entradas sueltas a un árbol: secciones plegables (Ordeño, Leche, Rodeo, Instalación,
Gestión; Dashboard, Tablero y Consultas quedan arriba sin título) y, debajo de cada página que tiene pestañas,
un submenú con esas pestañas. Tocar un submenú va a la página y a esa pestaña. Fondo blanco y texto azul por
pedido del tambo (tema claro); **desde el 07/12/2026 sigue el tema de la app, ver «Rehecho el 07/12/2026»
abajo**. Se hizo primero una simulación y el tambo eligió la variante "agrupada" (la otra era una lista
plana con submenús). La agrupación es criterio nuestro, no existía antes.

**Se arma en el navegador, no en la plantilla** (`armarMenuArbol` en `index.html`): reordena los botones
`.nav-item` que la plantilla ya trae filtrados con `paginas_visibles` y lee cada submenú de la barra de pestañas
REAL de la página (`rutina-tabs`, `prod-tabs`, `repro-tabs`, `alim-tabs`, `salud-tabs`, `config-tabs`). Por eso:
- Un usuario sin permiso para una página o pestaña no la ve en el árbol (el operario no ve nada de más).
- Agregar una pestaña a una de esas barras la suma sola al árbol. **Una página nueva con pestañas hay que
  agregarla a `GRUPOS` y a `BARRAS`** (si no queda al final del menú, sin submenú; no desaparece).
- Tocar un submenú hace `irAPagina(pagina)` y `click()` sobre el botón original de la barra: se reusa el
  handler de cada pestaña en vez de duplicar qué mostrar. El árbol se mantiene al día con un
  `MutationObserver` sobre `aria-pressed` de las barras y envolviendo `irAPagina`, así que los saltos que ya
  existían (Tablero, tarjetas del Resumen de Salud) también marcan la pestaña en el árbol.
- "Entrega de Leche" no tiene pestañas sino cuatro secciones, en este orden: Cargas de leche, Calidad según el
  comprador, Caudalímetro contra comprador y De la sala al camión (el balance de leche): su submenú (`ANCLAS`) hace scroll a cada una.
- Un solo submenú abierto a la vez (el de la página activa); tocar la página activa lo pliega/despliega. El
  grupo de la página activa nunca queda plegado. El plegado de grupos se recuerda en `localStorage`
  (`lactia_menu_grupos`).
- El menú ahora es `position: sticky` (alto de la ventana, con scroll propio): con los submenús abiertos el árbol
  es más alto que la pantalla. En celular sigue siendo el panel fijo que se abre con ☰.

**Rehecho el 07/12/2026** («más moderno y más entendible», y que siga el tema oscuro o claro; con el menú blanco al
lado de los gráficos oscuros se veía un bloque pegado). Mismo árbol y mismos ganchos (`GRUPOS`, `BARRAS`, `ANCLAS`,
`.nav-item`, `.nav-subitem`, `data-pagina`); cambió la cara:
- **Tres niveles**: SECCIÓN (rótulo chico en mayúsculas, plegable, con la flecha a la derecha) > PÁGINA (ícono de línea +
  nombre) > PESTAÑA (lista con una guía vertical, solo bajo la página abierta). Sin rayas entre página y página.
  «Dónde estoy» se marca en los tres: el rótulo de la sección en color de acento (`.con-activa`), la página en una
  píldora con su ícono en acento y la pestaña con una marca sobre la guía. `aria-current` y `aria-expanded` lo dicen
  también al lector de pantalla, y el menú se corre solo (`verLaActiva`) para que la página y la pestaña activas queden
  a la vista en una pantalla baja (tablet de costado).
- **SIGUE EL TEMA**: claro = blanco con texto azul (lo pedido el 06/11); oscuro = la superficie y el borde de las
  tarjetas con el azul aclarado. Todo color sale de las variables `--side-*` de `.sidebar` y de
  `:root[data-theme="dark"] .sidebar`: **una regla del menú con un color escrito a mano se ve bien en un tema y mal en el
  otro**, y `tests/test_menu_lateral_tema.py` la rechaza. Esa prueba CALCULA los contrastes (WCAG: 4,5:1 texto y rótulos,
  3:1 íconos y marca de «dónde estoy»); el logo se aclara con `brightness()` en oscuro.
- **Íconos propios, no emojis**: `templates/_menu_iconos.html` (SVG: un `<symbol id="i-<pagina>">` por página sobre una
  grilla de 24, trazo `currentColor`, más `i-chev`, la flecha de plegar que dibuja el script). Cada botón de página lleva
  `<svg class="nav-ico"><use href="#i-<pagina>"/></svg>`. **Una página nueva en el menú necesita su símbolo**: la prueba
  falla si falta, si sobra uno o si un ícono trae un color propio. Los emojis cambiaban de aspecto según el sistema y no
  tomaban el color del tema. `index.html` y `_menu_iconos.html` van juntos: sin el segundo la página da error 500.
- Los títulos de sección dejaron de ser grandes y en negrita (pedido del 06/11) para ser rótulos chicos en mayúsculas, y
  las páginas de adentro tienen el mismo tamaño que las de arriba: decisión nuestra, **sin confirmar con el tambo**.
- El menú mide 268 px (antes 252): con 252 «Ordeño en Vivo Sala CMS» y «Análisis de Producción» se partían en dos líneas.
  En celular es un panel de hasta 300 px (86 % de la pantalla); con el dedo (`pointer: coarse`) las filas miden 44 px.
- Visto en el navegador con la página real y sin base (claro, oscuro, mouse encima, plegado, foco con teclado, celular);
  **falta verlo en un celular y una tablet de verdad** y con los datos reales de SERVER-DELPRO.

## Balance de leche: sala → tanque → camión (07/11/2026)

Página "Entrega de Leche" → tarjeta "Balance de leche". Pone la MISMA leche en los tres sistemas de medición, por
día: **sala** (DelPro, `AnimalDaily.TotalYield`, en KILOS), **tanque** (Milky, litros por carga, venta + guachera) y
**camión** (La Serenísima, litros por día). Dos tramos: *sala → tanque* y *tanque → camión*. Diseño:
`docs/superpowers/specs/2026-11-07-balance-leche-design.md`; plan: `docs/superpowers/plans/2026-11-07-balance-leche.md`.
Toda la lógica es `balance_leche.py` (pura, sin base ni red); `app.py` trae los datos (`_balance_leche`) y
`index.html` la dibuja (`cargarBalance`). Pruebas: `tests/` (`C:\Python314\python.exe -m unittest discover -s tests`).

**Los kg de DelPro incluyen las lecturas NO válidas (08/11/2026).** `AnimalDaily.IsYieldValid <> 1` marca un total
del día incompleto en DelPro (faltan ordeños de esa vaca), pero esa leche sí fue al tanque. Medido con
`medir_kg_invalidos.py` en SERVER-DELPRO (17 días, 17/10 al 02/11/2026): 33.287 kg, 1.406 filas (~83 por día), 2,83 %
de lo válido. Sumarlos baja el cociente Milky/DelPro de 1,0506 a 1,0217 y lo vuelve más parejo (rango diario 0,023
contra 0,049). El 02/11 (3.535 kg inválidos, el día con más) daba +3,2 % de "desvío" con el criterio anterior y da
+0,8 % con este: era leche medida de menos, no de más en el tanque. `sql_kg_diarios` suma todas las filas con leche;
las `vacas` (con las que se decide el día cerrado) siguen siendo solo las identificadas con lectura válida.

**El factor 1,02 L por kg es una CALIBRACIÓN, no una conversión física.** Medido con `medir_factor_litros.py` en
SERVER-DELPRO (17 días, 17/10 al 02/11/2026): con todos los kg, Milky da 1,0217 L por cada kg de DelPro (antes, solo
con lecturas válidas: 1,0506); la correlación es con el MISMO día (0,87; con ±1 día, 0,3). Por densidad (~1,03 kg/L)
darían ~0,971: DelPro queda ~7,6 % por debajo de lo que Milky y el comprador coinciden en medir. Las lecturas
inválidas explican solo el 34 % de ese faltante; el resto (~5 %) NO tiene causa conocida (¿medidores de sala que leen
bajo? ¿leche que no pasa por ningún medidor?).
Es editable en pantalla (solo admin, se guarda por tambo en `configuracion_tambos.json`, campo `factor_kg_litros`,
rango 0,5 a 2,0). Hay que volver a medirlo cuando haya más datos (`medir_factor_litros.py`).

Reglas de cálculo (todas medidas, ver el spec):
- **Día de DelPro cerrado** = vacas con leche ≥ 90 % de la mediana del período. DelPro consolida con VARIOS días de
  atraso (el 07/11 el último día completo era el 02/11; el 03/11 tenía 95 kg y 0 vacas). El piso de 50 vacas de
  `resumen.VACAS_MIN_DIA` no sirve acá (el tambo ordeña ~1.600). Los días sin cerrar se muestran atenuados y no
  tienen desvío.
- **Umbral ±3 %** (`cicla.UMBRAL_DIF_PCT`, el de la tarjeta del comprador). Desvío normal de la sala: 1,1 % por día.
- **Fecha corrida:** las cargas de Milky caen a las 00:00–00:02, 07:20 y 15:20 (~23.000 L cada una) y el comprador
  asigna la de medianoche a otro día. El 25 y 26/10 dieron +52 % y −27 % en el tramo del camión y se compensan
  (≈ −0,7 % de los dos días juntos): no es leche perdida. Regla: dos días seguidos, signo opuesto, la suma **en
  litros** dentro de ±3 % del volumen de los dos días, y **los dos días fuera del umbral**. Sin esa última condición
  el 01/11 (−1,2 %, ruido normal) junto al 02/11 (+3,2 %, desvío real) se tomaba por corrida y tapaba el desvío.
  Los días corridos se muestran en violeta y no alertan.
- **Fechas del comprador sin ceros** (`1/11/2026`): `balance_leche._iso_de_ar` rellena. Se descubrió probando en el
  navegador: los tests con fechas con ceros no lo veían.
- **Sin comprador** (La Serenísima sin conectar para ese tambo, o si falla): el balance sale sin el tramo del camión. **Sin `MILKY_*`**: error
  claro (400) que nombra las variables.

**Alerta** (línea del aviso de alertas puntuales, `_lineas_alerta_balance`): desvío fuera de ±3 % en algún tramo.
- Un día se evalúa recién cuando existe un día **posterior** con dato en ese tramo (normalmente el siguiente: así se
  distingue fecha corrida de pérdida); la alerta llega con un día de atraso. Si el día siguiente no existe pero hay uno
  más adelante (DelPro sin ordeños ese día, o sin cerrar), el hueco es permanente y el día se evalúa igual: esperar
  habría descartado en silencio una alerta real.
- Una sola vez por día y tramo: `balance_leche_avisos.json` (fuera de git) guarda el último día evaluado por tambo. No
  se usa la antigüedad del dato porque DelPro consolida tarde. Sin registro previo solo se evalúa el último día
  evaluable (no inunda con avisos viejos).
- `registrar=True` SOLO en el ciclo real (`_revisar_alertas_whatsapp`); el botón "Probar" arma el mismo mensaje sin
  "gastar" el aviso. Si el envío falla después de registrar, ese aviso se pierde (aceptado: es raro).
- Una fuente caída es una línea "⚠️ Balance de leche: no se pudo revisar" y no corta las demás alertas. Sin `MILKY_*`
  no avisa nada (igual que la alerta de temperatura).

**Alcance por tambo:** Milky (`MILKY_*`) es de UNA instalación. El balance y su alerta solo usan el tanque para el
tambo por defecto o uno que declare `caudalimetro: cicla` en ⚙ Configuración; La Serenísima es la que tenga conectada
cada tambo (ver «La Serenísima de cada tambo», al final). Sin esto, elegir otro tambo en el selector cruzaba SU DelPro
con los litros de La Ponderosa y mostraba desvíos de decenas de % como si fueran pérdidas.

**Caché de Milky y del comprador:** `_cache_o_traer` vuelve a traer el dato cuando venció (y devuelve el viejo si falla).
Antes se usaba `allow_stale=True` a secas y el dato quedaba congelado para siempre: con la alerta leyendo de ahí, el
tramo tanque → camión dejaba de alertar sin avisar (lo encontró el revisor final).

`/api/entregas/comparar` se refactorizó para compartir `_cargas_cicla` y `_entregas_laser` con el balance (misma
caché); su respuesta no cambió (hay un test con la respuesta capturada antes del refactor).

**Tambos sin caudalímetro: el camión desde los despachos de DelPro, tramo `sala_camion` (08/11/2026).**
Sin Milky no hay tanque: el balance compara la sala DIRECTO con el camión. `_balance_leche` ya no exige Milky;
`balance_leche.calcular(..., uso_interno=, con_tanque=)` agrega el tramo `sala_camion` SOLO cuando `con_tanque` es
falso (con Milky el camión se compara contra la venta del tanque como siempre, y La Ponderosa no cambió). Fuente
del camión (`_camion_balance`, y la respuesta trae `camion_fuente`): **1)** La Serenísima si el tambo la tiene
conectada; si falla NO se cambia a otra fuente en silencio (el mismo gráfico no puede significar cosas distintas según
el día); **2)** si no, los despachos cargados en DelPro (`despachos_delpro.py`, menú Leche > Despachos de leche). Lo
que sale de la sala pero NO va en el camión es la leche de **uso interno** (`MilkForInternalUsage`), y se SUMA al
camión antes de comparar: sin eso cada día daría ~−5 % (en San José el uso interno era ~5 % de lo producido). Un
tambo sin Milky y sin ninguna fuente de camión recibe un 400 que lo explica; si los despachos no se pueden leer, un
tambo con Milky sigue funcionando (`avisos`) y uno sin Milky recibe un 502. La alerta (`_lineas_alerta_balance`)
también corre para un tambo sin Milky, con el tramo "sala → camión"; un 400 ("nada que comparar") no es una falla y no avisa.

**Lo que NO se puede afirmar todavía.** Los litros de DelPro son los tipeados del remito, no una medición, y el factor
1,02 se midió con Milky en La Ponderosa: en un tambo sin tanque **no hay con qué calibrarlo**, y la pantalla lo dice.
Ningún tambo al que tengamos acceso carga despachos hoy (San José los dejó en 10/2024, La Ponderosa local los tiene
vacíos), así que el modo se probó solo con datos SIMULADOS: `tests/simulacion_despachos.py` genera despachos con la
forma de San José (2 por día, "Tarde"/"Noche", uso interno de ~5 % en pasos de 20 L) a partir de los kg reales de
sala, con una pérdida y una carga corrida a pedido. `factor_real` de la simulación es un supuesto: con el mismo
factor que usa el balance, un día normal da ≈ 0 %. Se vio en el navegador con los kg reales de `ponderosa_local`
(julio 2026): la pérdida del 15/07 sale en rojo, el 20 y 21/07 como fecha corrida y el 27/07 (parcial) sin cerrar.

**Diferencia tanque → camión en plata + "otros destinos" (guachera) (08/11/2026).** Dos columnas más en la tabla
(y dos tiles de resumen) de la tarjeta, solo con tanque (`tanque_disponible`); la de plata además pide comprador.
- **Diferencia en $** = `lts_venta − lts_comprador` del día × precio de la leche. El pedido fue explícito: es una
  **ESTIMACIÓN que supone que esa diferencia se pudiera recuperar**, no plata perdida confirmada (puede ser calibración
  del caudalímetro, una carga que cambió de día, merma). La pantalla lo dice en la cabecera de la columna, en la
  leyenda bajo los tiles y en la explicación de la tarjeta. Signo: **+** = el tanque vendió más de lo que reconoció el
  comprador; **−** = el comprador reconoció más.
- **El total del período es la suma NETA** de los días con par tanque+comprador (`totales.lts_dif_camion/valor_dif_camion`):
  las fechas corridas se compensan solas (25/26-oct: +24.890 y −25.851 L son −961 L, no 50.000). Por eso las celdas de
  un día en `corrida_tanque_camion` van en violeta con un `title` que dice que no es plata a recuperar.
- **Precio**: `app._precio_leche_balance` toma el precio de `app._precios_del_tambo` (ver "Precio de la leche en
  ⚙ Configuración" abajo): el que cargó el tambo y, si no hay, el de la planilla de precios (`precio_litro`). Nunca lanza ni inventa un precio (regla de este archivo: sin precio no hay pesos): sin planilla, sin
  la fila de leche o con precio 0 sale `precio_leche.valor = None` + `error`, los litros se muestran igual y la pantalla
  pide cargar el precio. Si la planilla marca el precio como ESTIMADO (`leche_estimada`) se avisa en rojo junto a la plata.
  La respuesta trae `precio_leche {valor, estimado, via, usd_litro, tipo_cambio, error}`.
- **A otros destinos (guachera)** = `lts_milky − lts_venta` por día (`lts_otros_destinos`; lo que salió del tanque y no
  se vendió al comprador: guachera y cualquier carga que Milky no marca como venta) y `pct_otros_destinos` = % de
  lo que salió del tanque. No depende del comprador ni del precio. Es lo mismo que el "total − venta" que ya mostraba el
  tile del tanque ("venta + guachera"), ahora abierto por día.
- `calcular(..., precio_litro=)` es opcional: sin él nada de lo anterior cambia. Tests: `TestPlataYOtrosDestinos` y los
  `test_*precio*` de `tests/test_balance_leche_api.py` (la `Base` simula una planilla SIN precio, así que las pruebas no
  leen la planilla real de la PC). Visto en el navegador con datos de ejemplo (con precio estimado, y sin precio).

**Precio de la leche en ⚙ Configuración (08/11/2026).** Campo `precio_leche` ($ por litro, por tambo; ⚙ Configuración >
Entrega de leche). **Si está cargado MANDA sobre el de la planilla de precios** (que suele venir marcado ESTIMADO: USD 0,35 ×
cambio) y deja de ser "estimado" (`leche_via = "configuracion"`); vacío = se usa la planilla, como antes. Se valida > 0
(`configuracion_tambo.guardar`). Vale en TODO lo que valúa leche porque ahora hay un solo lugar que lee la planilla,
`app._precios_del_tambo` (antes eran seis lecturas directas): Balance de leche, Alimentación, Rentabilidad e informe de RCS.
Hay una prueba que falla si alguien vuelve a leer `precios_alimentos.leer(` directo. Con el precio configurado y la planilla
ilegible igual hay precio; sin precio configurado y planilla ilegible se lanza lo mismo que antes. Al guardar un precio
distinto se borra el caché del tambo (`_olvidar_datos_de`): alimentación y rentabilidad cachean 6 horas el costo con el precio
adentro y seguirían mostrando el viejo. A futuro el precio podría salir de una API; hoy lo carga el tambo.

**¿Por qué cambió la producción? (09/11/2026).** Tarjeta en Consultas e IA: se elige UN día y el RANGO contra el que se
compara (por defecto los 7 días anteriores; hasta 31 días, mínimo 3 distintos del analizado). La lógica es
`diagnostico_baja.py` (la usa también el script de consola `diagnosticar_baja_produccion.py`, que acepta el rango como 3.º y
4.º argumento). Es solo lectura y devuelve un INFORME DE TEXTO: 1) faltaron vacas o rindió menos cada una (descomposición en
kg), 2) vacas ausentes y las que más cayeron, 3) por grupo, 4) por ordeño (hora, duración, vacas, caudal), 5) bocas,
6) partos/cambios de grupo/bajas/tratamientos/retiros de leche, 7) ITH. Son pistas, no un veredicto; la ración (mixer, carro)
no está en DelPro y se cruza a mano. Tarda (minutos en el SQL Express local; en prod no se midió): `/api/diagnostico_baja`
(POST) lanza un hilo y devuelve el `id`; la pantalla consulta `/api/diagnostico_baja/<id>` cada 2 s. El mismo pedido en curso
no se duplica. Lecciones que costaron un error cada una: (a) `db.run_query` CORTA en 5.000 filas sin avisar y los totales
salían falsos: acá `corre` pide hasta 100.000 y aborta si `truncated`; (b) el rebaño se filtra por el grupo DEL DÍA
(`AnimalDaily.AnimalGroup`), no por `BasicAnimal.[Group]` (el actual): tras cambios de grupo el actual deja afuera casi todo el
rodeo; (c) una sección que falla dice "sin dato", nunca ceros, y si falla la lectura de producción el trabajo termina en
error, no "listo" con un informe vacío; (d) los días incompletos (< 90 % de las vacas habituales) se sacan de la base.

**Veredicto gráfico (09/11/2026).** Encima del informe de texto, la tarjeta muestra un titular con semáforo, tres gráficos
(de dónde sale la diferencia, por grupo, por ordeño) y las causas con su evidencia. `diagnostico_baja.analizar` devuelve
`informe` + `datos` (lo medido) + `veredicto`; el veredicto es `veredicto_baja.veredicto(datos)`, una función PURA (se prueba
sin base) con reglas y umbrales a la vista al principio del módulo. Niveles de cada causa: probable / posible / descartada /
sin_dato (una sección que falló NO se descarta). Nivel global: `normal` (la diferencia está dentro de 1 desvío de lo que el
tambo varía solo, o no fue baja), `claro`, `posible` o `sin_causa` (baja real que nada de lo medido explica: se manda a revisar
ración/agua/manejo, que DelPro no mide). Causas: vacas ausentes, rinde por vaca (desvíos del kg/vaca de la base), grupo,
ordeño (reparto y corrimiento de horario), bocas, calor (ITH), manejo del día anterior, mezcla por cambios de grupo, lecturas
no válidas y leche de descarte. **Casos reales que dieron forma a las reglas** (La Ponderosa, 07/11/2026): (a) la "baja
considerable" del dashboard (-1,8 %) era contra el 06/11, el día más alto del período; contra la semana era -1,0 % (0,7
desvíos): el veredicto lo dice en vez de inventar un culpable; (b) el informe sumaba lecturas no válidas y sin identificar
(70.653 kg) y el dashboard no (69.225 kg): ahora las cifras salen con la definición del dashboard y esas lecturas se muestran
aparte; (c) ese día hubo 127 tratamientos contra 31,7 de lo normal (desvasado correctivo): el análisis cruza por vaca si las
tratadas el día anterior rindieron menos que el resto (`datos["tratadas_ayer"]`), que es lo que separa "hubo trabajo sanitario"
de "y eso bajó la leche"; (d) un grupo que cambió más de 10 % de tamaño no se marca por kg/vaca (es mezcla, no rinde).
**Correcciones tras el 2.º informe real del 07/11** (base de 10 días: total +0,4 %, kg/vaca -3,2 % a 4,3 desvíos, 62 vacas más):
(e) nivel global `atencion`: total normal pero cada vaca rindió claramente menos (lo compensaron más vacas); decir solo «dentro
de lo normal» ocultaba lo que el dashboard marcaba en rojo; (f) el texto decía «pesa más: FALTARON VACAS» con 62 vacas MÁS:
la etiqueta mira el SIGNO de cada efecto, no su tamaño; (g) las vacas de la base que hoy no figuran se separan en SIN REGISTRO (no
se ordeñaron) y con lectura NO válida (se ordeñaron, DelPro no cerró el total: esa leche fue al tanque); mezclarlas inflaba
«faltaron 63 vacas»; (h) el cruce de tratadas es `probable` solo si explica la mitad de la baja del rinde por vaca o resta 1 % de
la leche (el 07/11: -98 kg de -2.297 = 4 %: descartada, aunque hubo 127 tratamientos); (i) «cada vaca rindió menos» pasa a
`posible` si las vacas presentes en los dos períodos no bajaron (mediana > -0,5 kg): el promedio bajó por la MEZCLA de vacas que
entraron, no por rinde. Conclusión de ese día: baja de rinde PAREJA en todo el rodeo (66 % de las vacas por debajo de su propio
promedio, mediana -1,1 kg, también las no tratadas), sin calor (día más fresco), sin equipo y sin un grupo único: lo que queda por
revisar es lo que DelPro no mide (ración del 06 y 07, agua, clima: lluvia/viento) y el ordeño de la tarde (caudal -5 %).

**Dólar en ⚙ Configuración y botones "Buscar" (09/11/2026).** El precio de la leche se movió a ⚙ Configuración > "Precios de
alimentos y de la leche", junto con el dólar (`tipo_cambio`, $ por US$). **El dólar configurado manda sobre el de la planilla
en TODO lo que la planilla convierte de dólares**: insumos en USD/tonelada y leche en USD/litro
(`precios_alimentos.aplicar_tipo_cambio`); lo cargado en pesos a mano no se toca y un precio de la leche en pesos configurado
sigue mandando sobre todo. Orden en `app._precios_del_tambo`: planilla -> dólar -> precio de la leche. Cambiar cualquiera de
los dos borra el caché del tambo. `precios_alimentos.resumen(ruta, datos=)` recibe esos mismos datos: la línea «leche $x · TC $y»
de Configuración leía la planilla cruda y contradecía lo que regía (segundo punto de lectura que la prueba de "un solo lugar" no
veía porque pasa por `resumen`). Cada valor guarda su **origen** (`precio_leche_origen`, `tipo_cambio_origen`: "OCLA SEP/2026",
"DolarHoy · Dólar oficial (venta) · 09/11/26 01:07 AM"); escribir el número a mano lo borra, y el Balance lo muestra.

`cotizaciones_externas.py` + `GET /api/cotizaciones/leche` y `/api/cotizaciones/dolar?tipo=` (oficial|mayorista|mep|blue):
solo LEEN, a pedido (nunca solas), **no guardan nada** (el valor queda en el campo y se guarda con "Guardar configuración"),
URLs fijas (sin SSRF), caché de 1 h, un error no se cachea. **Ninguna de las dos fuentes tiene API: se lee su HTML**, que
puede cambiar sin aviso, por eso cada una tiene respaldo y se rechazan valores absurdos. Dólar: DolarHoy (tarjeta con
`class="val"` o fila de la tabla "Cotizaciones"; Cloudflare lo deja pasar con un User-Agent identificado) y, si falla,
**DolarApi** (`dolarapi.com/v1/dolares/{oficial|blue|bolsa|mayorista}`; pide citarla como fuente; el MEP es "bolsa"). Leche:
**precio nacional al productor SIGLeA** del encabezado de la portada de OCLA ("SIGLeA (SEP/2026): $543,01 /litro"); respaldo, el
Excel `BaseDeDatosOCLA.xlsx` hoja "Series Mensuales", **que OCLA actualiza muy atrasado** (el 09/11/2026 llegaba a junio: el
código avisa los meses de atraso desde 3). Es un PROMEDIO NACIONAL: referencia, no lo que paga la usina del tambo. El precio
al productor de los gráficos de OCLA son imágenes (no sirven para leer). Pedir de OCLA a un tambo que cobra otro valor y no
avisarlo sería inventar un precio: por eso la pantalla muestra el período y que falta guardar.

## Panel de despliegue: variables de entorno + actualizar/iniciar/parar (08/11/2026)

`panel_despliegue.py` (lanzador `iniciar_panel.bat`, uso en INSTALL.md §11). Pedido del tambo:
dejar de cargar variables con `setx` una por una y de andar con `actualizar.bat`/`iniciar.bat`
al desplegar. **App de escritorio (tkinter) que se corre EN SERVER-DELPRO, proceso aparte de
LactIA y sin puerto**: tiene que poder parar y levantar LactIA sin llevarse puesta, y maneja
secretos y procesos de producción, así que una página alcanzable por el túnel de Cloudflare
sería una puerta que no hace falta abrir. El núcleo (`Entorno`, `Despliegue`) no importa tkinter
y es lo que prueban los tests; la pantalla (`Panel`) es una capa fina encima.

**La regla que ordena el archivo: no confiar en que "el comando anduvo".** Cada acción verifica
el estado real después —proceso, puerto, HTTP, el valor leído de vuelta del registro— porque el
historial de este proyecto es de fallas silenciosas (`actualizar.bat` sin Administrador deja
corriendo el código viejo; un `taskkill` sin permiso "termina" igual). Por eso `Parar` re-lista
los procesos y `Entorno`/`Registro.escribir` lee de vuelta lo que escribió.

**Variables: escribe al registro de Windows directo, no con `setx`** (`setx` trunca a 1024
caracteres y se confunde con las comillas). Cuatro cosas que importan, y que están probadas:
  * **Gana Usuario sobre Equipo.** Guardar en Equipo con un valor viejo en Usuario deja viendo el
    valor viejo, que es exactamente el "reinicié y sigue igual". El panel muestra los dos alcances
    (fila naranja si difieren) y ofrece quitar el del otro lado al guardar.
  * **Al iniciar un proceso se le pasan las variables FRESCAS del registro** (`Entorno.para_hijo`),
    no las que hereda el panel de cuando se abrió. Es lo que `setx` solo no logra: no llega a los
    procesos ya creados (mismo problema que ya resolvió `cicla._variable` para MILKY_*).
  * **`para_hijo` pisa solo las variables GESTIONADAS** (catálogo + las que el tambo agregó), no
    todo el registro: el `Path` de Usuario se SUMA al del Equipo en Windows, y copiarlo tal cual
    lo reemplazaría y rompería la búsqueda de `git` y `python`. Los `%VAR%` de un valor expandible
    se resuelven contra el entorno que se le arma al hijo, no contra el del panel.
  * **Tipo del valor**: `REG_SZ` salvo que ya fuera `REG_EXPAND_SZ` y el valor siga usando `%`;
    con `REG_EXPAND_SZ` un `%` suelto dentro de una contraseña se "expandiría" y la cambiaría.
    Un valor con salto de línea se RECHAZA en vez de recortarlo: no se cambia una contraseña sin avisar.

**`CATALOGO` no se puede desactualizar en silencio**: hay una prueba que recorre todos los `.py`
y falla si el código lee una variable (`os.environ`, `os.getenv`, `_variable(...)`, `VAR_* = "..."`)
que no está en el catálogo. **Si agregás una variable nueva a la app, agregala también ahí** (las
que se arman con f-string por tambo —`DELPRO_PWD_<TAMBO>`, `SENSEHUB_*`, `PODAL_CAM_*`— son
familias por prefijo). Los secretos van marcados y salen ocultos; nunca se escriben al log ni a
`panel_despliegue.json` (ese archivo guarda solo rutas y opciones; el token del túnel de
Cloudflare va como variable `TUNNEL_TOKEN`, no en los argumentos).

**Procesos: se buscan por NOMBRE DE SCRIPT en la línea de comandos** (`servidor.py`,
`iot_lavado.py`), exigiendo el nombre entero —`servidor.py` no calza con `dummy_servidor.py`—, y
se cierran con `taskkill /T /F` verificando después. Cierra TODOS los que calzan: el acceso
directo de la Store y el intérprete real aparecen como dos `servidor.py` (ver "Respuesta inválida
del servidor"). Lo que lanza el panel sale con `DETACHED_PROCESS`, con la salida a
`logs_panel\*.log`, y con `PYTHONIOENCODING=utf-8` (con la salida a un archivo Python usa cp1252 y
un emoji en un `print` tumbaría el servidor). **Actualizar** hace lo mismo que `actualizar.bat`
pero avisa antes si hay cambios locales que el `reset --hard` descartaría, corta `git` por tiempo
(sin prompt interactivo) y solo reinicia lo que estaba corriendo —el poller IoT no se arranca
solo si estaba parado—. Cloudflare tiene dos modos (proceso / servicio de Windows, `auto` mira si
existe el servicio), porque el servicio llegó a reiniciarse en bucle y el workaround fue correr
`cloudflared` a mano; no se sabía cuál usa hoy el servidor.

**Cómo se probó (29 pruebas, `tests/test_panel_despliegue.py`) y por qué así:** en esta PC la
otra sesión tiene su servidor en el 5310, así que NADA toca lo real: las variables van a claves
temporales de `HKCU\Software`; los procesos son un servidor de mentira en un puerto libre (que
además lee un puerto de una variable propia, no `DELPRO_PORT`: un `HTTPServer` con reuso de
dirección puede ROBARLE el puerto a otro proceso en Windows); y `actualizar` corre contra un
repositorio git temporal con su "origen", **nunca contra el real —un `reset --hard` acá borraría
trabajo ajeno—**. Lo que NO se pudo verificar desde acá, y es lo primero a mirar en el servidor:
la reapertura como Administrador (UAC), el modo y la ruta de `cloudflared`, y qué intérprete de
Python usa (por defecto el del propio panel). Por eso el primer uso es solo mirar el estado.

**Limitación operativa que conviene tener presente:** los procesos que lanza el panel mueren si
se CIERRA SESIÓN en el RDP (desconectar no los mata). Para que arranquen con la PC sigue haciendo
falta el Programador de tareas; el panel no lo reemplaza (podría ofrecer crearlas: queda pendiente).

## Origen de las cargas de leche: caudalímetro o despachos de DelPro (08/11/2026)

Pedido del tambo (viendo el menú Leche > Despachos de leche de DelPro): poder tomar las cargas de la
pantalla "Entrega de Leche" **de DelPro en vez del caudalímetro**, elegible desde ⚙ Configuración
como ya se elige el caudalímetro. **Primera versión, para ver cómo queda: solo la pantalla "Entregas
de Leche" (`/api/cicla/cargas`).** El Balance de leche, la comparación contra La Serenísima y el
aviso de temperatura de las 8:00/20:00 SIGUEN leyendo el caudalímetro; moverlos es una decisión
aparte (ver "no son lo mismo" abajo).

`despachos_delpro.py` es la rutina aparte: lee `MilkShipmentBase` (un despacho: remito, tanque,
camión, usina, litros, temperatura y la calidad que informa la usina: grasa, proteína, RCS, CBT...) y
`MilkForInternalUsage` (leche para uso interno, aparte), y devuelve las cargas con **las mismas
claves que `cicla._carga_desde_api`** (hay una prueba que lo exige), así `cicla.resumen()` y la
pantalla andan sin cambios. Elección: `configuracion_tambo` → "Origen de las cargas" (`caudalimetro ==
"delpro"`; vive en el mismo campo porque es la misma pregunta), y la propia pantalla tiene un selector
de origen (`?origen=`) para alternar sin tocar la configuración; se recuerda por tambo. Sin configurar
es el caudalímetro, como siempre.

**NO SON LO MISMO, y por eso no se cambió nada más sin avisar:**
  * Los litros de DelPro son los que se **cargaron** en el despacho (lo del remito), **no una
    medición**: no hay un segundo número para comparar, así que no hay "diferencia" ni alerta de
    diferencia (`lts_declarados` queda en None). Con el caudalímetro sí hay medido contra declarado.
  * Todo despacho de DelPro es una venta a una usina (`es_venta` siempre True); la leche que se queda
    en el tambo está en uso interno. El caudalímetro, en cambio, mezcla venta y guachera y las separa
    por el código de cliente.
  * Por eso mover el Balance de leche a DelPro NO es cambiar de fuente: el balance usa los litros
    medidos del tanque para detectar pérdidas, y un número cargado a mano no detecta nada.

**Sin verificar, y la pantalla lo dice:** (1) que `AmountOfMilk` esté en litros y no en kg; (2) qué
significa cada `InternalMilkUsage` (un entero sin tabla de nombres a la vista: se muestra "Uso N"); (3)
la unidad de `Scc`/`BacterialCount`. **La copia local de DDM tiene `MilkShipmentBase`,
`MilkForInternalUsage` y `MilkPrice` en 0 filas**, así que ningún dato real se vio: las consultas se
validaron contra el esquema real (corren sin error), los números de las pruebas y de las capturas son
de ejemplo. Los campos de calidad en 0 se tratan como "sin dato" (la usina no los informó), no como una
medición de 0. Si en SERVER-DELPRO el rango sale vacío, la pantalla lo dice ("DelPro no tiene despachos
cargados entre X e Y") en vez de mostrar ceros: es la forma más rápida de saber si el tambo carga
los despachos en DelPro.

**Lo que SÍ se vio en datos reales: San José (copia local `san_jose`), `medir_despachos_delpro.py`.** Cargó
230 despachos del 01/07 al 23/10/2024 (2 por día, "Tarde" y "Noche", a una usina, 4 a 9.100 L cada uno, la
mayoría de 6.000 a 8.000 y muchos casi redondos: es lo que se tipea del remito), con temperatura (~4 °C) y
los campos de calidad en 0 (la usina no los informa en DelPro); y 116 usos internos de 720 a 800 L por día
(el equivalente de la guachera). **Después del 23/10/2024 no hay ni un despacho**: dejaron de cargarlos. Y la
producción de sala de ese tambo en DelPro recién arranca en mayo de 2025 (antes tiene ~8 vacas por día), así
que despachos y sala **no se solapan ni un día** y no se pudo medir el cociente litros/kg. La Ponderosa
(copia local al 31/07/2026) los tiene vacíos; La Martina no se pudo consultar desde esta PC. Falta correr el
script en SERVER-DELPRO para ver si algún tambo los carga hoy.

`MilkPrice` (`MilkDate`, `PricePerVolumeUnit`) es el precio de la leche por fecha, también en DelPro y
también vacío acá: de tener datos podría reemplazar el precio ESTIMADO de la planilla de precios (ver
"impacto económico del RCS"). Queda anotado, sin hacer.

## Panel de despliegue: Cloudflare como proceso suelto con el servicio detenido (08/11/2026)

Primera prueba en SERVER-DELPRO: el panel mostró "Corriendo · PID … · servicio de Windows: Stopped": el
servicio de Windows EXISTE pero está detenido y el túnel corre como un proceso suelto (el que se
arrancó a mano cuando el servicio se reiniciaba en bucle). La primera versión decidía el modo por
"existe un servicio" y habría detenido un servicio ya parado, dicho OK y dejado el túnel andando.
Ahora `modo_cloudflared()` en `auto` manda lo que está PASANDO (servicio solo si está `Running`), y
`parar_cloudflared()` detiene el servicio si anda y después cierra cualquier proceso que quede,
verificando que no quede ninguno. Probado con servicio/procesos simulados (`TestCloudflared`).

## Entorno de desarrollo (esta PC)

`python` y `py` son 3.14 (`C:\Python314\`), la misma versión que en producción.
SQL Server Express local con poca RAM — consultas pesadas necesitan
`OPTION (MAXDOP 1, MAX_GRANT_PERCENT ...)` para no colgarse en
`RESOURCE_SEMAPHORE`. Detalle completo en la memoria de Claude de este usuario
(`delpro-entorno.md`, `delpro-deploy-produccion.md`) — son point-in-time,
verificar contra el código actual antes de asumir vigentes.

## UPS por SNMP (09/11/2026) — EN CURSO

Pedido: monitorear la UPS del tambo en la parte IoT. Respuesta del tambo: **tarjeta de red (SNMP/web), trifásica**; quiere
estado en la pestaña IoT, **históricos de tensión por fase y corriente (amperes)**, avisos por WhatsApp/Telegram (corte, batería
baja, vuelta de la red) e historial de cortes. Marca/modelo/IP/community: todavía no se conocen.

Hecho (solo lectura, no toca la UPS ni la base): `snmp_min.py` cliente SNMP v1/v2c propio (sin librerías: ninguna instalada;
GET/GETNEXT/walk, sin SET ni v3; probado contra los bytes del estándar, un agente falso por UDP y un agente público real),
`ups_snmp.py` interpreta la **UPS-MIB RFC 1628** (OIDs, columnas y unidades verificados contra el texto del RFC: tensión en V,
corriente en décimas de A, frecuencia en décimas de Hz; los -1 son «no mide», no un valor) y `medir_ups.py <IP>`, que deja un
`medicion_ups_<ip>_<fecha>.txt` (ignorado por git) con lo interpretado, los valores CRUDOS y la MIB propia del fabricante. La
community es una credencial: variable `UPS_SNMP_COMMUNITY`, nunca en el informe ni en los errores.

**No se adivinan OIDs ni escalas**: muchas tarjetas solo traen su MIB propia (APC 318, Eaton 534...) o se desvían del estándar.
Siguiente paso: correr `python medir_ups.py <IP>` en una PC de la red de la UPS y comparar los crudos con la pantalla web de la
tarjeta. Recién ahí: poller (proceso aparte como `iot_lavado.py`, SQLite `iot_sensores.db`), API, tarjeta con gráficos por fase y
alertas por los canales que ya existen (WhatsApp/Telegram/correo).

### UPS: el agente del tambo EMPUJA las lecturas (sin puertos abiertos) — 09/11/2026

La tarjeta de la UPS está en la red del tambo, sin IP pública. Decisión: la conexión va siempre **de adentro hacia afuera**.
`ups_agente.py` corre en una PC del tambo (solo biblioteca estándar + `snmp_min.py` + `ups_snmp.py`: se copian esos tres
archivos y `iniciar_ups_agente.bat`), lee la tarjeta cada 30 s y manda por HTTPS a `POST /api/ups/ingesta`. No recibe nada.

* **Cola local** (`ups_cola.db`, SQLite): sin internet las lecturas se acumulan y salen EN ORDEN al volver; sobrevive a
  reiniciar el agente/PC; tope 20.000 (descarta las MÁS viejas). Manda de a 100 y corta en el primer lote que falla.
* **Tarjeta muda ≠ agente muerto**: si la tarjeta no responde (o no expone RFC 1628) se manda una lectura `{ts, error}` — así
  LactIA distingue «la UPS no contesta» de «no llega nada» (`estado()['sin_datos']`: sin lecturas hace > 180 s = agente
  apagado, sin internet o corte de luz).
* **Seguridad**: token `UPS_INGESTA_TOKEN` (≥ 20 caracteres; si es más corto la recepción queda APAGADA con 503), comparación
  con `hmac.compare_digest`, `Authorization: Bearer`, 5 intentos malos = 429 con contador PROPIO (`ups:<ip>`, no bloquea el
  login de las personas). Cuerpo máx. 1 MB, lote máx. 200 lecturas. El agente exige `https://` salvo localhost/IP privada/
  nombre de PC sin puntos. El token y la community nunca van en mensajes de error ni en `repr`. La ruta `/api/ups/ingesta` está
  en `_RUTAS_PUBLICAS` (sin sesión) pero NO abierta: sin token válido responde 401.
* **Servidor** (`ups_registro.py`, `ups.db` fuera del repo): horas en UTC y se EXIGE zona horaria (sin zona, del futuro > 10 min
  o ilegible = rechazada, no tira el lote). Idempotente (clave tambo+hora: el reintento no duplica). Guarda la lectura
  compactada (sin identidad/config). Reconstruye **cortes** (la salida pasa a batería → abre; vuelve a red → cierra; guarda carga
  mínima y segundos) solo con lecturas EN ORDEN. Poda lecturas > 90 días (los cortes se conservan).
* **Tambo de la ingesta**: se valida con `tambos.existe` (NO `resolver`: caer silenciosamente al tambo por defecto es el bug que
  documenta `_tambo_del_request`).
* Consultas (rol admin): `GET /api/ups/estado`, `/api/ups/historico?horas=` (≤ 90 días, ~300 puntos), `/api/ups/cortes`.
* **Falta** (a propósito, hasta ver datos reales y validar las escalas contra la pantalla web de la tarjeta): tarjeta con
  gráficos por fase en la pestaña IoT y avisos por WhatsApp/Telegram (corte, batería baja, vuelta de la red, «sin datos»).
* Pruebas: `tests/test_ups_registro.py`, `test_ups_agente.py` (incluye cadena real tarjeta SNMP falsa → agente → HTTP →
  servidor falso), `test_ups_api.py`.

Puesta en marcha en el tambo: (1) en LactIA, variable `UPS_INGESTA_TOKEN` (panel de despliegue, iniciar_panel.bat) y reiniciar; (2) en la PC
del tambo, `setx UPS_INGESTA_TOKEN` (el mismo) y `setx UPS_SNMP_COMMUNITY`; (3) `python ups_agente.py <IP> --sin-enviar --una-vez`
para ver la lectura sin mandar nada; (4) completar IP/tambo/dirección en `iniciar_ups_agente.bat` y correrlo.

## MixerOne: proveedor de alimentación conectado (09/11/2026)

`proveedores/mixerone.py` reemplaza al cascarón «todavía no conectado». La app web de MixerOne
(`https://mixerone.net/app/auth/login`) es una SPA Angular sobre una API REST con JSON en `https://mixerone.net/api/`; no hay
documentación, las rutas se leyeron del JS público y se verificaron con la cuenta real. Detalle de rutas y campos en el
encabezado del módulo. Resumen: `POST auth/loginuser` (HTTP **201**, no 200) → `access_token` + `associated_clients`;
cabeceras `Authorization: Bearer` y **`clientid`**; viajes en `POST trips/GetByFilterPaginated` con `{startDate, endDate, page}`
(`AAAA-MM-DD`, 25 por página).

**Verificado contra el Excel «viajes» del 07/11/2026**: mismos 5 viajes de receta ALTA a rodeos 1 y 2 (09:52, 11:08, 11:48,
16:09, 17:28), RODEO 1 = 28.850 kg y RODEO 2 = 17.125 kg. La API trae además los demás corrales (rodeos 3 y 5, enfermería,
preparto, recría) y el **%MS de cada carga** (`food_ms`), que el Excel no tenía.

**Variables de entorno** (panel de despliegue, grupo «MixerOne (mixer)»): `MIXERONE_USUARIO`, `MIXERONE_PASSWORD` y
**`MIXERONE_CLIENTE_<TAMBO>`** (`MIXERONE_CLIENTE_PONDEROSA` = 623). **Desde el 07/12/2026 son el respaldo de lo que cada
tambo carga en ⚙ Configuración** (ver «usuario, contraseña y establecimiento de cada tambo»). **El establecimiento es
obligatorio y nunca se adivina**: la cuenta del servidor tiene cuatro (623 La Ponderosa, 629 Recría LP, 607 Don German,
613 San Benito) y San José también usa MixerOne; sin ese dato San José vería el mixer de La Ponderosa y cruzaría sus grupos
contra otro tambo. Por eso `proveedores.de(tambo)` devuelve `mixerone.para(tambo)`, un proveedor ligado al tambo, y no el
módulo suelto. Un tambo sin el suyo informa el motivo (con los establecimientos de la cuenta) en vez de dar datos ajenos. Las credenciales se leen del
registro de Windows si el proceso no las tiene (como Milky); **el panel las guarda a nivel de MÁQUINA**, `setx` común a nivel
de usuario: las dos se ven.

**Lo que MixerOne no da, y por eso va vacío en vez de inventado:** el mapeo corral ↔ grupo de DelPro (`indice_ordene`; se cae a
coincidencia de nombre, que anda: «RODEO 1» ↔ «Rodeo 1»), los kg de MS por cabeza del corral, y la UNIDAD del precio. La
API trae `price` por alimento (18 de 59 cargados: cáscara de soja 225, expeller 465...) sin decir si es por kg ni en qué
moneda, así que `ingredientes()[i]["precio"]` es `None` y el valor crudo va en `precio_mixerone`. **Desde el 07/12/2026 se usan
como USD por tonelada donde el tambo lo confirmó** (ver «Precios de los insumos desde MixerOne»).

**`operacion` = `trip_uuid`**: une las cargas de una tanda con sus descargas, que es lo que `alimentacion.ms_por_lote_dia` usa
para saber la receta de cada descarga. La fecha de cada movimiento es el día del viaje con la hora del movimiento (la API no
trae fecha en el detalle); una descarga con hora más de 6 h anterior al arranque del viaje pasó la medianoche y suma un día.
La hora que informa la API es la LOCAL del tambo aunque el `created` lleve «Z».

**SOLO LECTURA EN MIXERONE — REGLA EXPLÍCITA DEL TAMBO (09/11/2026): está prohibido escribir o modificar nada ahí.** El acceso
que se pidió es de solo lectura. La API usa POST hasta para consultar, así que el método no sirve de freno: `_post` solo
acepta las rutas de `RUTAS_DE_LECTURA` (login, viajes, corrales, alimentos, equipos) y rechaza cualquier otra antes de salir
a la red. La API tiene rutas de escritura (`trips/delete-record`, `trips/insert-record`, `trips/UpdateFoodPriceTrip`,
`corral/update`, `foods/update`...): NO se llaman nunca, ni «para probar». Sumar una consulta nueva exige agregar su ruta a esa
lista a propósito, verificando que solo lee.

Pruebas: `tests/test_mixerone.py` (34, sin red, con respuestas armadas igual que las reales; incluye el cruce con
`alimentacion.ms_por_lote_dia` y `conciliacion.kg_por_lote` sin mocks de por medio). Suite completa: 386 OK.

## Diagnóstico de baja: la comida del mixer como causa (09/11/2026)

El veredicto ahora mira **a qué hora llegó la primera comida del día a los rodeos de ordeñe** (`alimentacion_dia.py`, sección 8
del informe, causa `alimentacion` en `veredicto_baja._alimentacion`). Sale de los viajes de MixerOne, así que solo existe si el
tambo tiene un proveedor conectado; si no, la causa figura «Sin dato» con el motivo (nunca se descarta lo que no se midió).

**Qué se mide y por qué eso (medido sobre 70 días de La Ponderosa, 1/9 al 9/11/2026):** la primera comida es casi siempre entre
06:55 y 07:15 (mediana 07:04); hay días tardíos sueltos (07/10 08:33, 15/10 08:29, 24/10 09:14, 29/10 08:47, 09/11 09:08) y
**el 07/11 fue el más tardío de todos: 09:52, 2 h 48 después de lo normal, a 11 desvíos**. Los kg totales no explican nada (el
07/11 se descargaron 85.305 kg, por encima de la mediana de 79.740) y el hueco máximo entre comidas tampoco distingue (el 07/11
fue el más CORTO del mes): lo único que separa un día de otro es la hora de la primera.

**Cómo se decide:** se compara contra la MEDIANA de los 30 días anteriores (`HISTORIA_MIXER_DIAS`; más que la base de producción
a propósito: 7 días son pocos para una mediana de horarios) con un desvío robusto (MAD, piso de 15 min): los días tardíos son los
valores raros y con promedio y desvío común se taparían a sí mismos. Señal = **al menos 60 min tarde (`ALIM_RETRASO_MIN`) y a 2 o más
desvíos**, el día analizado o ayer. Los kg del día solo cuentan si bajan 15 % o más **y** a 2 desvíos (los kg varían ±15 % entre
días normales: un umbral fijo de 10 % daba falsas alarmas). Validado contra 40 días reales: marca los 6 días tardíos y ningún día
normal.

**NUNCA pasa de «posible», a propósito:** el mixer da la hora y los kg, no cuánta leche costó, y con un día solo no se puede
afirmar causa. Lo que hace es nombrar los OTROS días con comida tardía para que se mire si en esos días también bajó el rinde por
vaca: esa es la prueba que falta (en el 07/11 mismo, los otros 5 días tardíos de octubre y noviembre se pueden correr en el
diagnóstico y comparar). Si el mixer no registró nada ese día lo dice (puede ser que el equipo no haya transmitido) y queda
«sin dato», no «descartada».

**Qué rodeos cuentan:** los de la etapa «Ordeñe» que informa el proveedor (`etapa`, nuevo en `proveedores/mixerone.py`, junto con
`ciclo` = la hora prevista de la comida). Si el proveedor no la informa (Haasten) cuentan todas las descargas. Una descarga de
madrugada (antes de las 04:00) se cuenta en el día anterior: un viaje que arranca a las 23:50 no es el desayuno de ese día.

Pruebas: `tests/test_alimentacion_dia.py` (16), `tests/test_veredicto_baja.py` (+13), `tests/test_diagnostico_baja.py` (+8, con el
mixer reemplazado en todo el módulo: ninguna prueba sale a la red). Suite completa: 459 OK.

### El veredicto separa cómo se ve la baja de por qué pasó, y ordena las causas por peso (09/11/2026)

Pedido del usuario al ver el veredicto del 07/11: el «PROBABLE» de arriba era «Cada vaca rindió menos», que es una
**consecuencia, no una causa**, y la comida tardía (lo que más pesaba) aparecía cuarta. Ahora `veredicto_baja.veredicto` devuelve
dos capas: `sintomas` (**cómo se ve**: el rinde por vaca, el grupo, el ordeño; dicen DÓNDE está la baja) y `causas` (**por qué pasó**:
vacas que faltaron, bocas, calor, tratamientos, comida, cambios de grupo, lecturas, descarte). Un síntoma ya no puede ser el
titular («Causa más probable: cada vaca rindió menos» deja de existir): si solo hay síntomas el nivel es `sin_causa` y el contexto
dice «Cómo se ve: ...». La pantalla muestra «Cómo se ve la baja» (rótulo «Se nota», color de acento, no el de alarma) y debajo
«Posibles causas, de más a menos peso» con el puesto (1.º, 2.º...) y «Por qué este lugar».

**Cómo se ordenan las causas (`_ordenar`), reglas explícitas y no un puntaje inventado:**
1. **El nivel de evidencia manda**: una causa probable va antes que cualquier posible.
2. **A igual nivel, la que encaja con el patrón de la baja** (`_patron`): si es PAREJA (al menos 60 % de las vacas rindió menos y bajaron
   al menos 2/3 de los grupos de 20 o más vacas) pesan más las causas que afectan a todo el rodeo a la vez (**comida y calor**,
   `_ALCANCE_RODEO`); si está CONCENTRADA, las locales (las que faltaron, una boca, las tratadas, los cambios de grupo, lecturas,
   descarte). Sin patrón (el rinde por vaca no bajó o falta el dato) no se reordena por esto.
3. **Después el impacto en kg** (más negativo primero), y el orden fijo de `_CAUSAS` si empatan.
Las probables y posibles llevan `puesto` y `peso` (el texto de por qué); las descartadas y sin dato, no. El caso real del 07/11 (66 %
de las vacas rindió menos, 4 de 5 grupos bajaron): la comida tardía queda 1.º y los cambios de grupo 2.º.

**Es un criterio de juicio, no una medición**: el orden dentro de un mismo nivel sale del encaje con el patrón, no de cuánta leche
explica cada causa (eso solo se estima para vacas, tratamientos y lecturas). Si se ve que en algún caso real el orden no es el
que el tambo espera, ajustar `_ALCANCE_RODEO` o `PATRON_PAREJO_*` (constantes al principio de `veredicto_baja.py`), no la lógica.

### Línea de tiempo y barras verticales por rodeo y ordeño (09/11/2026)

Pedido del usuario: ver la producción día por día, por rodeo y por ordeño, y otro gráfico de barras verticales con los distintos
rodeos y ordeños. Dos tarjetas de ancho completo debajo de los tres gráficos de diferencias (`#diag-linea-card`,
`#diag-barras-card`):

- **Línea de tiempo** (`diagLinea`): una línea por rodeo, por ordeño o el total (selector «Total / Por rodeo / Por ordeño») en **kg
  o kg por vaca** (selector compartido con las barras). Resalta el día analizado (punto grande, banda roja) y sombrea los días de la
  base (`diagFondo`); en «Total» dibuja además el promedio de la base en línea punteada. Las etiquetas llevan el día de la semana
  (el 07/11 fue sábado). Un día sin datos queda como hueco, **no como cero** (una caída a cero se leería como que no se ordeñó).
- **Barras verticales** (`diagBarrasV`): por rodeo y por ordeño, el promedio de la base (barra clara) contra el día analizado (barra
  azul; **roja si bajó 3 % o más, verde si subió 3 % o más**). Solo rodeos de 20 vacas o más, como los otros gráficos.

**Datos nuevos: `datos["serie"]`** (`diagnostico_baja._serie_por_dia`): `dias` (de la primera fecha de la base al día analizado),
`dia`, `base` (los días de la base realmente usados, sin los incompletos), y `total`/`grupos`/`sesiones`, cada una con `kg` y `vacas`
alineadas con `dias`; `grupos` y `sesiones` son LISTAS (un objeto JSON no garantiza el orden y el color de cada rodeo tiene que ser siempre el mismo): `grupos` = `[{nombre, numero, kg, vacas}]` ordenada por el número de rodeo de DelPro, `sesiones` = `[{sesion, kg, vacas}]`. Los rodeos de menos de 20 vacas en promedio no entran (`MIN_VACAS_SERIE`). **El total es el de las vacas
identificadas con lectura válida (igual que el dashboard); los ordeños son todos los ordeños registrados (`sql_sesiones`), así que sus
kg pueden sumar más que el total.** Sin ordeños (la consulta falló) `sesiones` queda `{}` y el resto sigue.

Las líneas no usan el azul marino de la paleta (`diagColor`): sobre fondo oscuro no se ve. Pruebas: `TestSerieParaLaLineaDeTiempo`
(9, en `tests/test_diagnostico_baja.py`). Los gráficos se revisaron en el navegador con una página armada con el CSS, el HTML y el JS
reales de `index.html` y el análisis real (`dg.analizar` con datos sintéticos); no hay prueba automática del JavaScript.

### Todo el análisis habla de RODEOS, con el nombre que les da DelPro (09/11/2026)

El diagnóstico decía «Grupo 21», «grupo 25»: el OID interno de `AnimalDaily.AnimalGroup`, que **no es el número que ve el tambo** (el
tablero muestra «Rodeo 1», «Rodeo 4 - Baja», «Rodeo 9»). Ahora `diagnostico_baja._nombres_de_rodeos` lee el nombre y el número de
`AbstractGroup` (`sql_rodeos`, con los OID que aparecen en los datos, validados como enteros porque van pegados al SQL) y el rodeo
pasa a ser su NOMBRE desde que se leen las filas: el informe, los datos (`datos["grupos"][i]["grupo"]` es el nombre; se agregó
`numero` para ordenar), el veredicto y los gráficos dicen «Rodeo 3», no «el grupo 21». Los textos del veredicto ya no llevan la
palabra «grupo»: «Rodeo 5 rindió mucho menos por vaca», «La caída se concentra en Rodeo 3», «Mucho movimiento entre rodeos»,
«cambios de rodeo» (la clave interna del evento sigue siendo `cambio de grupo`).

**Si no se pueden leer los nombres** (la consulta falla o no devuelve nada) el rodeo figura como **«Rodeo (id N)»** y el informe lo
avisa: no se inventa un nombre ni se muestra el OID como si fuera el número de rodeo. Dos OID con el mismo nombre se sumarían como
uno (no pasa dentro de un mismo tambo: la consulta ya está filtrada por rebaño). El resto de las pantallas de LactIA sigue diciendo
«Grupo» donde corresponde a DelPro (ficha de la vaca, tablas); esto solo cambió en el diagnóstico de baja.

### Las fechas son concretas: nunca «ayer» ni «ese día» (09/11/2026)

Un informe se lee días después de analizado, y «ayer» se entendía como el día anterior a HOY (08/11) cuando el análisis hablaba del
anterior al analizado (06/11). Ahora el veredicto y el informe de texto llevan **la fecha con el día de la semana**: «El sábado 07/11»,
«El viernes 06/11», «La comida del sábado 07/11 llegó tarde», «Las vacas tratadas el viernes 06/11 rindieron menos», «Contra el viernes
06/11 la baja parece mayor». Ayudantes: `veredicto_baja.fecha_larga` («sábado 07/11») y `fecha_corta` («sáb 24/10», para las listas de
días tardíos: así se ve si caen en fin de semana); `veredicto_baja._dias(datos)` devuelve (día analizado, día anterior) ya escritos.
Las columnas de la tabla de eventos se encabezan con `07/11` y `06/11` en vez de «día» y «ayer». Las claves internas de los datos
(`ayer`, `tratadas_ayer`, `ayer_kg`) no cambian: son nombres de código, no texto. **Regla para todo texto nuevo del diagnóstico:** si
nombra un día, que sea por su fecha; hay pruebas que fallan si aparecen «ayer», «ese día», «esa mañana» o «el día anterior»
(`TestFechasConcretas`, `TestFechasConcretasEnElInforme`). Suite completa: 479 OK.

### Impresión del diagnóstico: gráficos al ancho de la hoja y solo el informe (09/11/2026)

El PDF que sacó el tambo (Ctrl+P desde una pantalla ancha) tenía **los gráficos desbordados y cortados por la derecha** y además imprimía
toda la pantalla («Preguntale a LactIA», «Consultas y reportes»). Causa: Chart.js dibuja cada gráfico al ancho de la PANTALLA y fija ese
tamaño en el lienzo; la hoja es más angosta, así que el lienzo se sale de su tarjeta. Se reprodujo imprimiendo la página real con Edge
(`msedge --headless=new --window-size=1500,1000 --print-to-pdf`; con la ventana chica NO se ve, porque los lienzos nacen más angostos que
la hoja) y se arregló con dos cosas, ambas necesarias:
- **CSS de impresión**: `.diag-chart { height: auto }` y `.diag-chart canvas { width: 100%; height: auto }` achican el lienzo al ancho de su
  tarjeta conservando la proporción (red de seguridad).
- **`beforeprint`**: cada gráfico visible se redibuja a un tamaño de hoja (`c.resize(w, h)`: 680x300 los de ancho completo, 320x210 los chicos)
  para que los textos no salgan diminutos, y `afterprint` los devuelve al tamaño de pantalla (`c.resize()`).
- **Solo el informe**: si lo que se ve en Consultas es el diagnóstico (y no la respuesta de una consulta, `#resultado`), `beforeprint` pone
  `body.imprime-diag` y el CSS oculta las demás tarjetas de la página. El encabezado con el tambo se deja a propósito: sin él el informe no
  dice de qué tambo es.

**Lo que NO se tocó:** el tema. En tema oscuro el papel sale oscuro (o con letras claras sobre blanco si no se imprimen los fondos); el tambo
imprime en tema claro y ahí sale bien. Si algún día hace falta, la salida es forzar `data-theme=light` en `beforeprint` y redibujar con
`Chart.defaults.animation = false` (un gráfico animándose se imprime a medio dibujar). Pruebas: `TestImpresionDelDiagnostico` (4; cuidan las
reglas del código, no el resultado en papel: eso se mira imprimiendo).

## Alimentación con MixerOne: qué lo alimenta y qué no (10/11/2026)

**Las cuatro pestañas de Alimentación (Conciliación, Eficiencia de conversión, Litros libres, Conversión histórica) y las tres tarjetas
del Tablero que salen de ellas (costo por litro, litros libres, conversión) NO se reescribieron para MixerOne: ya pedían el mixer por la
interfaz común de `proveedores/`.** MixerOne cumple ese contrato, así que alcanza con elegirlo. Medido contra La Ponderosa (623, solo lectura,
4 semanas hasta el 09/11): 684 descargas y 3.244 cargas, 0 kg sin receta, %MS por receta coherente (ALTA 49,9, BAJA 51,5, preparto vacas 40,9,
recría 90,1) y 23,0 a 25,8 kg de MS por cabeza y día en los rodeos de ordeñe (Haasten daba 22 a 25).

**Por qué hoy aparecen vacías: `configuracion_tambos.json` de La Ponderosa dice `sistema_alimentacion: "haasten"`** y Haasten no recibe datos
desde el 20/08/2026. Ese archivo es propio de cada instalación (está en `.gitignore`): se cambia en SERVER-DELPRO desde ⚙ Configuración, no con
un `git pull`. **El mapeo lote ↔ grupo (`conciliacion_grupos.json`, también por instalación) está guardado con los nombres de Haasten** («Rodeo 1»,
«Enfermeria»): hay que rehacerlo con los de MixerOne. `conciliacion.sugerir` empareja por nombre normalizado y por número, así que «RODEO 1» a
«RODEO 5» salen sugeridos; «R9 ENFERMERIA», «SECAS», «VACA/VAQ PREPARTO» y «RECRIA LP» se eligen a mano (MixerOne no declara `indice_ordene`).
Referencia de ids de grupo de DelPro usados con Haasten: Rodeo 1→2, 2→3, 3→4, 4→5, 5→21, Enfermería→25, Secas→13, Preparto Vacas→19,
Preparto Vaquillonas→34, Recría→31 (confirmarlos en la pantalla antes de guardar). RODEO 4 de MixerOne declara 227 cabezas contra ~120 en
«Rodeo 4 - Baja» de DelPro: la conciliación lo va a marcar «revisar», y su MS por cabeza sale baja (9,3) calculada con las cabezas del corral.

**Tarjeta nueva del Tablero: «Retraso de la primera comida»** (`tablero.INDICADORES["retraso_comida"]`, grupo Alimentación). Valor = minutos
que se atrasó la primera comida del ÚLTIMO día con comida contra la mediana de los 30 días anteriores (`alimentacion_dia.ultima_comida`); si se
adelantó vale 0. Verde ≤ 30 min, rojo ≥ 60 (`veredicto_baja.ALIM_RETRASO_MIN`, el mismo corte del diagnóstico de baja; salen de lo medido, se ajustan
por tambo). Lleva al diagnóstico de baja (`ancla: diag-card`). **Solo existe con un proveedor que informe la etapa (MixerOne)**: con Haasten, sin
etapa, la tarjeta dice por qué no hay número en vez de contar las descargas de recría como si fueran de ordeñe. No toca la base: sale del mixer por
HTTP, se cachea 10 min (`TABLERO_COMIDA_TTL_S`) y se refresca en un hilo (`_refrescar_comida_async`); con la lectura vieja se sigue mostrando el
último valor mientras se actualiza. Con datos reales (lunes 09/11/2026): primera comida 09:08 contra 07:04 habitual = 124 min, rojo.

**LO QUE SE MIDIÓ Y NO SE USÓ, para no volver a intentarlo (70 días de La Ponderosa):**
  * **La hora prevista del ciclo (`feedCycle`) NO sirve como vara de puntualidad.** Es una etiqueta gruesa (06:30 o 07:30, 09:30, 10:00...): el retraso
    de la primera descarga contra ella da entre −36 y +39 minutos TODOS los días, normales o tardíos, y el de todas las descargas del día tiene
    mediana de 128 minutos. Por eso la tarjeta compara contra la propia historia del tambo y no contra el ciclo. (`ciclo` se sigue guardando.)
  * **El desvío de la ración (kg reales contra teóricos) es plano:** por día, de −4,2 % a +2,0 % con mediana +0,4 %; por descarga hay valores sueltos
    de −100 % y +130 % (un corral sin comida o doble), que son ruido para un semáforo. No se armó tarjeta. Si un rodeo puntual preocupa, está
    `kg_theoretical` / `kg_percentage_difference` en cada descarga de la API (el proveedor todavía no los pasa).
  * **El puntaje del operario (`score`, `score_result`) es BIEN casi siempre** (9,0 a 10): casi no varía, tampoco da tarjeta.

### Al pasar un tambo de proveedor, las pantallas quedaban vacías por el nombre de los lotes (10/11/2026)

Las tres pantallas de costo (Eficiencia de conversión, Litros libres, Conversión histórica) cruzan lo que descargó el mixer con los grupos de DelPro por **nombre
EXACTO de lote**. La conciliación guardada de La Ponderosa tenía los nombres de Haasten («Rodeo 2») y MixerOne escribe «RODEO 2»: Rodeo 2, 3, 5 y 9 (1.105 vacas)
quedaban «sin descargas» aunque MixerOne tenía 29 días de comida de cada uno, y Conversión histórica daba 0 semanas. `conciliacion.alinear_lotes` lleva el nombre
guardado al que escribe el proveedor (sin mayúsculas, tildes ni espacios de más; si dos lotes del proveedor dan igual NO adivina) y lo usan `alimentacion.analizar`,
`conversion_historica.armar` y `conciliacion.analizar`. No migra el archivo guardado: se aplica al leerlo. Enfermería sigue pidiendo mapeo a mano (`Rodeo 9` ↔ `R9 ENFERMERIA`).

**El costo tampoco se calcula si la planilla de precios tiene los nombres del proveedor anterior.** Se busca cada ingrediente por nombre normalizado y una receta solo
se valoriza si la planilla cubre el 95 % de sus kg. Medido (28 días): la planilla tenía `silo de maiz`, `harina soja`, `gr maiz humedo`…; MixerOne manda `Silo Maiz 1 24-25`,
`Harina de Soja`, `Maiz Grano Humedo bunker 2 25-26`… y la cobertura daba 0 % a 19 %, así que ninguna receta tenía costo. El cartel decía «No hay planilla de precios
cargada»; ahora (`alimentacion._falta_planilla`) distingue «no hay planilla» de «hay planilla pero no figuran los ingredientes del mixer», y nombra los que más pesan.
Se arregla cargando esos ingredientes en la planilla con el nombre del mixer; no se emparejan por parecido (un precio mal asignado es peor que ninguno).

**Precios de MixerOne: el campo `price` de cada alimento es USD por tonelada** (confirmado por el tambo el 10/11/2026; la API no lo dice). La planilla de La Ponderosa ya tiene una sección con los
ingredientes con el nombre de MixerOne y esos precios, sin la marca «Estimado». Los que MixerOne no tiene cargados (silo de pastura, heno de pastura, heno de paja de cebada, grano de maíz seco) siguen
con la estimación de Haasten y marcados. El aviso rojo de «precios ESTIMADOS» ahora cuenta solo los ingredientes que el mixer usa en el período (`precios_alimentos.resumen(estimados_en_uso=...)`,
que sale de `costo_por_lote_dia`), no todas las filas con la marca: la planilla conserva las filas del proveedor anterior y las contaba como si se usaran.

## Entradas analógicas (4-20 mA) del M300 asignadas a los vúmetros del panel IoT (22/11/2026)

⚙ Configuración › 🔌 Entradas/Salidas tiene un segundo bloque, **«Entradas analógicas → vúmetros»**: cada entrada analógica se asigna a UN sensor de los del panel
(`iot_monitoreo.SENSORES_PLANEADOS`) con su escala, y el vúmetro de ese sensor se enciende solo. Módulos: `iot_analogicas.py` (configuración y conversión, sin importar
a `iot_monitoreo`/`iot_lavado`, igual que `iot_canales.py`; archivo `iot_analogicas.json`, estado propio de cada instalación, **no está en git**),
`iot_lavado.procesar_analogicas` (lee y guarda), `iot_monitoreo.panel_analogicas` + `GET/POST /api/iot/analogicas` (pantalla). Pruebas: `tests/test_iot_analogicas.py`.

**Hardware (verificado en la web del M300, 22/11/2026): 6 entradas analógicas de corriente**: AI01 y AI02 de la base y AI21 a AI24 del módulo USR-IO0440; en la app son
`ai_1` a `ai_6` en ese orden. **La web del M300 informa la corriente en MICROAMPERIOS** (AI21 con el simulador en ~6,4 mA marcaba `6404uA`): si el registro Modbus
trae lo mismo, 4 mA = 4000 y 20 mA = 20000 (el botón «Escala en µA» carga eso). **No se supuso**: la escala son dos números crudos (`raw_4`, `raw_20`) que se toman en vivo
con un simulador (botón «tomar»), más el rango del transmisor (`min`/`max`, en blanco toma el del sensor).

**Formato del registro (corregido el 22/11/2026, mismo día): los puntos AI del M300 son «32 Bit Float (AB CD)»** (se ve en Data Point › lista de puntos del slave
«Local_IO»: AI01, AI02, AI21 a AI24), o sea un decimal IEEE-754 en **DOS registros 3X consecutivos, el alto primero**. La primera versión leía UN registro de 16 bits
y habría dado números sin sentido. Ahora `iot_lavado._decimal_32_bits` lee 2 registros y decodifica `>f`; un NaN, un infinito o una respuesta corta se descartan.
Consecuencia: **las direcciones de las entradas tienen que estar al menos 2 de distancia** (0, 2, 4…), y `guardar` rechaza las que se pisan. **La dirección que se carga es la 0-based (30001 → 0, 30003 → 2…), no el número que muestra el M300**: en producción se cargaron 30001, 30003… y daba «sin lectura» (el equipo contesta «Illegal Data Address»). Desde el 22/11/2026 `guardar` acepta también la forma del M300 (30001 a 39999) y la guarda como la de protocolo; la pantalla avisa «30001 → 0». En qué unidad llega el
número (µA o mA) se ve en la columna «En vivo» con el simulador: no se supone.

**Que se vean en la web del M300 NO las expone por Modbus.** Igual que DI01 y las salidas, hay que sumarlas a mano en Edge Computing › IO Module › Protocol › Modbus
TCP › Node mapping table, como **registros de entrada 3X**, slave «Local_IO». Si el M300 no las mapea, `read_input_registers` da «Illegal Data Address» y la pantalla
muestra «sin lectura». La dirección que quede asignada se carga en la columna «Dirección Modbus (3X)». (Al 22/11/2026 todavía no estaban mapeadas por Modbus: los
registros 3X y 4X daban «Illegal Data Address».)

**Reglas deliberadas:**
  * **Un lazo cortado no se guarda.** Menos de 3,5 mA (o más de 21) es un cable suelto o un transmisor apagado, no una medición (`iot_analogicas.MA_MIN_VALIDO`):
    guardarlo como valor mostraría, por ejemplo, leche a 0 °C. La pantalla lo marca «⚠ sin señal».
  * **Sin calibrar no se inventa un valor**: sin `raw_4`/`raw_20` o sin rango, `convertir` devuelve `None` y no se escribe nada en `lecturas_sensor`.
  * **Cada sensor en una sola entrada, cada dirección en una sola entrada**, y el ITH no se asigna (se calcula con temperatura y humedad ambiente).
  * **Se lee cada ciclo (3 s) para poder calibrar en vivo, pero a `lecturas_sensor` se guarda una cada 30 s** (`INTERVALO_GUARDADO_ANALOGICAS_S`): a 3 s serían
    ~29.000 filas por día y por entrada.
  * **La configuración se vuelve a leer en cada ciclo**: guardar en la pantalla no exige reiniciar `iot_lavado.py`. El guardado es atómico (archivo temporal y reemplazo).
  * La tabla `lecturas_sensor` ahora también la crea `iot_lavado._conectar_db` (antes solo la app): es este proceso el que escribe, y tiene que existir desde ahí.

## Vúmetros del panel IoT: digital o dial, zonas de color y historial al hacer clic (22/11/2026)

En **📡 Monitoreo IoT**, cada tarjeta de sensor se muestra como **número (digital)** o con un **dial semicircular (analógico)**, a elección POR SENSOR, con zonas de color
verde / amarillo / rojo, y **al hacer clic abre su historial** (día, semana, mes y año). Se configura en ⚙ Configuración › 🔌 Entradas/Salidas, bloque «Vúmetros del panel IoT».
Módulos: `iot_vumetros.py` (configuración y `zona()`, archivo `iot_vumetros.json`, **fuera de git**), `iot_monitoreo.lecturas_actuales` (suma `estilo`, `limites`, `zona` y la
escala propia), `iot_monitoreo.historial`, `GET/POST /api/iot/vumetros` y `GET /api/iot/historial` (admin). Pruebas: `tests/test_iot_vumetros.py`.

**Las zonas son 4 límites, todos opcionales**: rojo si baja de X, amarillo si baja de Y, amarillo si sube de Z, rojo si sube de W; el verde es lo que queda en el medio. Sirve para
«la leche no debe pasar de 4 °C» (solo los de arriba) y para «el vacío entre 48 y 52 kPa» (los cuatro). **Justo en un límite todavía es la zona de adentro** (con «amarillo si sube de 4»,
4,0 es verde y 4,1 amarillo). Los límites tienen que ir de menor a mayor (se rechaza si no). La misma regla está duplicada en JS (`zonaIot`, `tramosIot` en `index.html`): si se
cambia una, cambiar la otra.

**NO hay valores por defecto, a propósito** (misma regla que los umbrales de retirada y de preparación de la rutina): sin ningún límite cargado la tarjeta no tiene color. Un límite
inventado marcaría en rojo algo que está bien. Los carga el tambo. «Dial desde / hasta» es la escala del dial; en blanco usa la de siempre (`SENSORES_PLANEADOS`, y 50 a 90 para el ITH).

**El dial es SVG sin librerías, a propósito**: el código ya tenía la nota de que se probaron un dial y una barra de LEDs y la app «se sentía pesada». Las tarjetas son `<button>` (se llega con el
teclado) y el panel solo se redibuja si cambió algo, porque refresca cada 5 s y redibujar le saca el foco a quien navega con teclado.

**Historial: se guarda TODO el detalle** (decisión del tambo, 22/11/2026): lecturas cada 30 s son ~1 millón de filas por sensor y por año (~80 MB). Por eso el agrupado lo hace SQLite
(`GROUP BY` sobre el tiempo en segundos, índice `sensor, fecha_hora`) y nunca se trae una fila de más: día = 144 puntos de 10 min, semana = 168 de 1 h, mes = 120 de 6 h, año = 365 de 1 día
(`RANGOS_HISTORIAL`). El resumen (mínimo, promedio, máximo, lecturas) sale de TODAS las lecturas, no de promediar promedios. El ITH no es un sensor: se calcula por tramo con el promedio de
temperatura y humedad ambiente de ESE tramo, sin mínimo ni máximo propios. Si el disco se vuelve un problema, la salida es resumir lo de más de 30 días (no está hecho). El gráfico dibuja las zonas
de color de fondo con un plugin de Chart.js (`iotZonas`) y extiende el eje para que se vean los límites aunque los datos no lleguen.
`/api/iot/pantalla/historico` (público, de la pantalla ESP32, rangos 7d/15d/30d/180d) NO cambió: el historial nuevo es otro endpoint y pide sesión de administrador.

**Ojo con las lecturas ficticias de la PC de desarrollo**: `iot_sensores.db` tiene 26.411 lecturas inventadas (09/02 al 28/08/2026, `scripts/generar_lecturas_ficticias.py`). Sirven para ver los gráficos,
pero mezclan datos falsos con los reales: **hay que borrarlas (`DELETE FROM lecturas_sensor;`) antes de usar sensores reales de verdad**, y nunca correr ese script en SERVER-DELPRO.

### Tablero de Diagnóstico › «Alarmas de monitoreo IoT»: cuántos sensores hay en rojo, amarillo y verde (22/11/2026)

La tarjeta de Instalación del Tablero (antes un esqueleto que buscaba `sensores` donde nunca existieron y siempre decía «No hay gateway IoT conectado») ahora cuenta los sensores
del Monitoreo IoT según las zonas de sus vúmetros: `iot_monitoreo.conteo_alarmas` → `app._iot_alarmas_tablero` → tarjeta. Pruebas: `tests/test_iot_alarmas_tablero.py`.
Muestra **«N activas»** (rojo + amarillo + sin datos), **cuatro contadores** (rojo / amarillo / verde / sin datos, aunque alguno sea 0) y el detalle de CUÁLES sensores están mudos, en rojo o en amarillo.

**El color de la tarjeta lo decide el sensor más grave**, no los límites verde/rojo de la fila (`color_propio` en `tablero.INDICADORES`): rojo si hay alguno en rojo, naranja si hay amarillos, verde si no.
En ⚙ Configuración › Tablero esa fila tiene los campos verde/rojo deshabilitados («color de los vúmetros»). El resumen de las 8:00/20:00 agrega el desglose («1 en rojo · 2 en amarillo · 2 en verde · 1 sin datos»).

**Sensor mudo = «Sin datos» y alarma, no la última medición** (22/11/2026, pedido del usuario: «sensores sin envío de datos deberían arrojar una alerta, no quedarse con la ultima medicion»).
`iot_monitoreo.lecturas_actuales` marca `sin_datos` en un sensor INSTALADO (leyó alguna vez, o el tambo le cargó límites) cuya última lectura tiene más de 30 minutos
(`VENTANA_LECTURA_RECIENTE_MIN`; las analógicas se guardan cada 30 s; **decisión mía, no del tambo**) y entonces `valor` pasa a None: la última medición queda solo en `ultimo_valor` /
`sin_datos_hace_min` para informar. Uno que nunca leyó y no tiene límites sigue «sin instalar» (no es una falla). El ITH está mudo si lo está la temperatura o la humedad ambiente.
Lo ven todos los que leen `lecturas_actuales`: la tarjeta del panel IoT («Sin datos» en naranja, con «último dato: dom 22/11 16:19 (50 kPa)», sin aguja ni color de zona),
la pantalla ESP32 (`/api/iot/pantalla` trae `valor: null` y `sin_datos: true`) y el Tablero.

**Qué cuenta y qué no** (`conteo_alarmas`):
  * Un sensor **mudo cuenta siempre, tenga límites o no** (que dejó de hablar no depende de con qué se lo compare): suma a «N activas» (rojo + amarillo + sin datos), es el 4.º contador y deja la tarjeta
    en naranja como mínimo (el rojo gana). Un mudo **nunca es verde**.
  * Los demás sensores solo cuentan por color con **límites cargados** (sin límites no hay con qué comparar).
  * **No se rellena con la última lectura vieja** (`sin_ultima_lectura`): es del gateway local y una cuenta vieja mostrada como actual sería peor que decir que no hay dato.
  * Sale de la base SQLite del gateway, no de DDM: ya no depende de que el servidor de DelPro responda (antes se salteaba con «caída»).

### Aviso por WhatsApp cuando un sensor IoT se calla (22/11/2026)

`iot_avisos.py` (hilo `avisos-iot`, cada 5 min; lo arranca `servidor.py` con `app.iniciar_avisos_iot()` DESPUÉS del candado de instancia única, igual que el vigilante). Manda por los
canales de alerta tildados en ⚙ Configuración › Tablero (WhatsApp, Telegram, correo: `_enviar_a_canales_activos`) **UN mensaje** con los sensores que pasaron a `sin_datos` («• Temp. leche: sin datos desde el
dom 22/11 17:25 (último valor 7,5°C)»; «nunca mandó datos» si tiene límites y jamás leyó) y, cuando vuelven, «✅ Volvieron a mandar datos: …». **Una vez por sensor al callarse y una al volver**, no en cada pasada.
El estado (a quién ya se avisó) está en `iot_avisos.json` (fuera de git): un reinicio no repite el aviso de uno que sigue mudo. Si el envío falla no se anota nada y la pasada siguiente reintenta.
**Sin horario silencioso, a propósito** (un sensor de la leche que se calla a las 3 es justo lo que se quiere saber; si se corta todo, sale un solo mensaje). El ITH no avisa aparte (sale de temperatura y humedad ambiente).
Costos conocidos: un sensor que oscila mudo/vivo cada rato manda un aviso por cambio (no hay antirrebote); la primera vez que corre, los que ya estén mudos avisan una vez. Pruebas: `tests/test_iot_avisos.py`.

### Catálogo de sensores dinámico: analógicos, alarmas e indicadores digitales (22/11/2026)

Pedido del usuario: «esto deberia ser configurable en cantidad de sensores segun el proyecto» y que haya sensores digitales para una alarma, un
fin de carrera o algo que se asigne a un estado (como la lavadora). **Paso 1 de 2** (el paso 2, los estados de equipo, está al final de esta sección).

**Se separaron la entrada física y el sensor.** Las ENTRADAS las fija el hardware (6 analógicas y 8 digitales del M300; **solo 2 digitales existen de
verdad: DI01 y DI02**, las otras 6 no tienen nada atrás hasta que se agregue un módulo de expansión de entradas o sensores LoRa). Los SENSORES son una lista que arma el tambo
en ⚙ Configuración › 🔌 Entradas/Salidas › «Sensores del tambo» (`iot_sensores.py`, archivo `iot_sensores.json`, fuera de git; `/api/iot/sensores`). Sin archivo, la lista son los 11
analógicos de siempre (mismas claves: no se pierde historial ni calibración ni límites). Antes estaban escritos en `iot_monitoreo.SENSORES_PLANEADOS`, que ya no existe.

  * **Analógico**: nombre, unidad, escala del dial. Se conecta a una entrada analógica en el asignador de siempre (`iot_analogicas`); el desplegable ofrece los de la lista.
  * **Digital**: atado a una entrada digital (`entrada`, una por sensor). `rol` **alarma** (activo = problema; rojo «ALARMA» / verde «Normal», colores fijos, `avisar` por defecto) o
    **indicador** (fin de carrera, portón…: texto y color —verde/amarillo/rojo/neutro— por estado; neutro = sin color, no cuenta). **El estado en rojo es la alarma** (`iot_sensores.estado_de_alarma`).
    `invertido` = contacto normalmente cerrado: lo aplica `iot_lavado.py` al leer (`entradas_invertidas`, se relee en cada ciclo; se suma al `invertido` propio de la entrada).
  * La `clave` es interna y no cambia nunca (el nombre sí). No se puede pasar un sensor de analógico a digital, ni sacar uno asignado a una entrada analógica. Lo ya medido nunca se borra.
  * El ITH sigue siendo calculado (reservado, no está en la lista) y no rompe si se saca la temperatura o la humedad ambiente.

**El estado de un digital sale de un LATIDO** (`digitales_estado`, lo escribe `iot_lavado.latir`: en cada cambio y cada 30 s), no de `eventos_di` (que solo guarda cambios: un contacto quieto una semana
no se distinguiría de un gateway apagado). **Reglas de «sin datos» (30 min) iguales a las de los analógicos**: un digital con color o con entrada que no latió es mudo y alarma; sin entrada o neutro que nunca latió es
«sin instalar». Una entrada que no existe físicamente (di_3 a di_8 hoy) da error de lectura, no latido: un sensor atado a ella aparece «Sin datos».

**Avisos** (`iot_avisos.py`): además de los sensores mudos, una alarma digital con `avisar` manda un mensaje cuando ENTRA en rojo y otro cuando vuelve. Se leen los CAMBIOS de `eventos_di`
(`ultimo_evento` en `iot_avisos.json`): una alarma que entró y salió entre dos pasadas igual se avisa; la primera vez no repite el historial, solo lo que ya está en alarma; hasta 10 líneas por mensaje.
**Pantalla ESP32**: `/api/iot/pantalla` deja `sensores` solo con los analógicos (el firmware espera números) y agrega `digitales` (`label`, `estado`, `zona`, `sin_datos`).
**Panel IoT**: la tarjeta digital muestra el texto del estado en su color; no tiene dial ni historial (las tarjetas analógicas siguen abriendo el historial). El Tablero cuenta los digitales por color igual que a los demás.
**Paso 2 (22/11/2026): los estados de equipo reemplazan el estado fijo de la rotativa.** Un tercer `rol` de sensor digital, `estado` («Estado de un
equipo»), con un `estado_nombre` que es lo que dice el cartel de arriba del panel mientras ese equipo está activo. `iot_monitoreo.estado_sistema`
ya no tiene LAVANDO/BARRIDO escritos: recorre `iot_sensores.estados()` y **manda el primero activo de la lista, o sea la prioridad es el orden** (▲▼ en
el editor); si ninguno está activo, ORDEÑO (visitas recientes en DelPro) y si no APAGADO, que **no se tocan ni se pueden usar de nombre**.
`lavado_rotativa` y `barrido_rotativa` vienen **precargados** (`PREDEFINIDOS`, DI01/DI02): un archivo de antes de los estados los recibe al leerlo
(salvo que su entrada o su nombre ya los use otro sensor); el primer guardado le pone `version: 2` y de ahí en más lo que el tambo saque no vuelve.
Un estado no tiene color ni aviso (no es una alarma) y dos estados no pueden llamarse igual. **Un estado cuyo sensor dejó de mandar datos (más de
30 min) NO cuenta como activo**: antes un gateway caído dejaba «LAVANDO» pegado para siempre, ahora cae a ORDEÑO/APAGADO y el sensor sale «Sin datos»
(y avisa). Sin latido todavía (recién actualizado, `iot_lavado.py` sin reiniciar) se usa el último cambio de `eventos_di`, como antes. `desde` es la hora
del último encendido en `eventos_di`, no la del latido. El endpoint devuelve además `equipo` (True si viene de un sensor) y `estados`. La pantalla
ESP32 lee `estado` como texto: **un nombre que el firmware no conozca (por ejemplo «LAVADORA») hay que verlo en la pantalla**, no se probó con el
hardware. **Historial de un sensor digital (22/11/2026).** La tarjeta digital con entrada asignada es un botón (sin entrada sigue siendo fija) y abre la misma
ventana de historial que las analógicas (día / semana / mes / año). `/api/iot/historial` acepta un digital y devuelve `iot_monitoreo.historial_digital`:
`tramos` (períodos con estado fijo), `cambios` (los últimos 40, con el texto del tambo y el más nuevo primero) y `resumen` (tiempo activo y %,
activaciones, última activación). Sale de `eventos_di` (solo los CAMBIOS): **se supone que entre dos cambios el estado se mantiene**, así que un
gateway apagado en el medio no se ve; el tramo anterior al primer cambio que se conozca no se cuenta (no se sabe cómo estaba) y dos cambios seguidos
al mismo estado (el gateway al reiniciar anota otra vez el estado en que está) se funden en uno. Se dibuja como línea escalonada. Las fechas llevan día
de la semana. Pruebas: `TestHistorialDigital` en `tests/test_iot_estados.py`.

**Orden y tamaño de las tarjetas (22/11/2026).** El orden de la lista de sensores ES el orden de las tarjetas del panel; se cambia arrastrando
del asa ⠿ de cada fila o con ▲▼ (un lugar). Cada sensor tiene `tamano`: `chico` (solo la cifra, sin dial), `mediano` (como siempre) o `grande`
(2 columnas × 2 filas, dial y cifra grandes). El panel es una grilla con `grid-auto-flow: dense`, así que las tarjetas chicas rellenan los huecos
al lado de una grande y el orden visual puede adelantar una tarjeta cuando eso evita un hueco. El ITH (calculado, no está en la lista) va siempre
al final y mediano. Un sensor sin `tamano` es mediano. El arrastre usa el asa (no la fila entera) para no pelearse con los campos de texto; no
funciona con el dedo en un celular (ahí están ▲▼). Pruebas: `tests/test_iot_estados.py`; además `test_iot_sensores.py`, `test_iot_digitales.py`, `test_iot_avisos.py`.

## Informes personalizables: «📑 Informes» (23/11/2026)

Diseñador de informes como el de DelPro, en la web: el usuario elige campos de un árbol, filtra, ordena, agrupa, resume, agrega campos calculados y
**guarda cada informe con nombre**. Diseño y estado por fase: `docs/superpowers/specs/2026-11-23-reportes-design.md`. Pantalla propia `/informes/`
(`templates/informes.html`, solo administrador; el menú principal la muestra en un marco con `?embebido=1`, primer grupo, después de «Consultas e IA»).
**Fases 0 a 4 hechas y en master (la 4: importar los informes de DelPro, armarlos por lenguaje natural, envío programado; 24/11/2026). Pasó por DOS revisiones independientes: ver «Fase 4» y «Revisión final de la
Fase 4» más abajo y en el documento de diseño. Falta probarla en SERVER-DELPRO (base real, modelo real, un canal de verdad) y aceptar la Fase 0.**

**Piezas.** `informes_catalogo.py` (la lista CERRADA de campos y los «bloques» de datos), `informes_motor.py` (compila una definición y la ejecuta),
`informes_formula.py` (traductor de las fórmulas de campos calculados), `informes_guardados.py` (SQLite propio `informes.db`, fuera de git, por tambo:
nunca en DDM), `informes_excel.py` (exportación), `informes_serie.py` y `static/js/informes_grafico.js` (el gráfico). API, todas de administrador:
`GET /api/informes/campos`, `POST /api/informes/ejecutar`, `/exportar`, `/formula`, `/serie`, y `GET/POST /api/informes`, `GET/PUT /api/informes/<id>`.
**Archivar y eliminar** (24/11/2026, ver «Archivar, restaurar y eliminar» más abajo): «Archivar» saca el informe de la lista y se puede deshacer; «Eliminar para siempre» solo existe desde los archivados.

**LA REGLA: la definición es JSON y los valores NUNCA son SQL.** Campo y operador se buscan en listas cerradas; un valor se valida y se escribe como literal
(`db.run_query` no tiene parámetros y `validate_sql` prohíbe hasta palabras como `insert` dentro de un texto). Una definición pasa por `compilar` antes de
guardarse: lo guardado siempre se puede volver a correr. Sin esto, un informe guardado sería una vía para meter SQL.

**Definición:** `columnas` [{campo, resumen?}], `calculados` [{id `calc_N`, etiqueta ≤40, formula, decimales 0-6, unidad}] (hasta 10), `agrupar_por` (hasta 2 campos
`agrupable`), `detalle` (false = solo resumen), `condiciones`, `orden`, `incluir_descartados`, `limite` (2.000 por defecto, 5.000 máximo). El id de un campo es el
`Name` que DelPro usa en `DDMReportItem` (`CurrentDIM`, `SevenDayAverage`…): así se podrán importar sus informes. `@HOY` = el «hoy» de los datos (la pantalla lo
llama «Calcular al»; vacío = hoy): la copia local llegaba al 30/07/2026 y **desde el 24/11/2026 llega al 20/11/2026** (el último día está a medio cargar; la base anterior quedó como `DDM_ANT_20261124_1644`).

**Cada campo se verificó contra lo que DelPro GUARDA** y lleva `verificado`; los que no, llevan ⚠: estado de la reproducción (desde el 27/11/2026 sale del código de DelPro: ver más abajo)
y pico de la última lactación. **Todavía falta comparar contra una exportación de DelPro del MISMO momento** (aceptación de la Fase 0).

**Resúmenes y grupos (Fase 2) salen de SQL sobre TODOS los animales del informe**, no de las filas que se ven: con la lista cortada en el tope, los totales siguen
siendo los de todos. Una consulta con `GROUP BY ROLLUP` da cada grupo, cada subtotal y el total; otra, el detalle (`TOP limite+1`, para saber si se cortó). El promedio
es el de los animales con dato (`AVG` sobre `CAST ... AS float`: el `AVG` de enteros trunca en SQL Server), nunca un promedio de promedios.
**Orden de los grupos:** natural («Rodeo 2» antes que «Rodeo 10», «sin dato» al final), lo arma el motor; el detalle viene en el orden de SQL. Por eso **las filas se reparten
por la clave de su grupo comparada como la compara SQL Server: sin distinguir mayúsculas ni espacios al final** (`informes_excel._norm`, `nk()` en la pantalla). Una fila cuyo
grupo no figura va a «Sin grupo identificado»: no se pierde.

**Campos calculados.** `[Campo]`, números y + − × ÷ ( ); se traducen a SQL con un analizador propio (ni `eval` ni texto libre en la consulta): todo se convierte a
`float`, la división es `/ NULLIF(den, 0)` (un cero da vacío, no un error), solo se pueden usar campos del catálogo (no otros calculados) y no sirven para agrupar.
Heredan «sin verificar» de los campos que usan. La pantalla valida la fórmula mientras se escribe (`POST /api/informes/formula`, no toca la base).

**Excel** (`informes_excel.py`): tres formas (lista con fila de totales; agrupada, con los grupos plegables con el «−» de Excel; solo resumen), apaisada y con el encabezado en
cada página. **Ningún valor se escribe como fórmula**: un texto que empiece con `= + - @` se guarda como TEXTO, y eso incluye el nombre que el usuario le puso a un campo
calculado. Cada cifra de resumen dice cuál es («Prom. 27,5») y sigue siendo un número. **El Excel de la PC de desarrollo está sin licencia** (modo reducido: no imprime ni exporta
y rechaza llamadas COM): no sirve para verificar, hay que leer el `.xlsx` con openpyxl.

**El gráfico (Fase 3)** es una pestaña hija del informe («Graficar»): la producción de leche POR DÍA de los animales del informe en un rango de fechas
(30, 90, 180, 365 días, «todo» = hasta dos años, o desde-hasta a mano). Parte de `AnimalDaily` y **el servidor entrega solo números diarios**: por día y por serie, las
vacas con lectura válida, los kg de esas vacas y los kg de TODA la leche medida (`informes_serie.py`, `POST /api/informes/serie`, nunca el SQL). **La medida (kg por vaca,
total, vacas), el resumen (promedio, suma, mínimo, máximo), el intervalo (día, semana, mes) y la forma (línea, área, barras) se resuelven en la pantalla**
(`static/js/informes_grafico.js`, módulo puro con pruebas en Node: `tests/js/informes_grafico.test.js`, lanzadas por `tests/test_informes_grafico_js.py`): cambiarlos
no vuelve a la base. Solo la serie (rodeo, lactancia, todo junto), el período, la población y el «Calcular al» piden datos nuevos, y avisan en vez de recalcular solos.
La configuración (`grafico`) se guarda CON el informe, validada (`informes_serie.validar`), y no cuenta como parte de la tabla.
  * **Qué animales.** Con condiciones en el informe y «solo los animales del informe», la consulta se restringe a los que HOY las cumplen (`informes_motor.poblacion_sql`: la
    misma población que filtra la lista; `_donde` y `_unir` se compartieron a propósito). Sin condiciones NO se restringe: son todas las vacas del tambo con su historia,
    también las que se vendieron después, para que el total de cada día sea el que tuvo el tambo. El rebaño sale del grupo DE ESE DÍA (`ag.Herd`).
  * **El rodeo es el de ese día** (`AnimalDaily.AnimalGroup`), no el de hoy. La lactancia: 1ª, 2ª y «3ª o más». Más de 8 series: las 7 de más leche y «Otros».
  * **Dos formas de contar la leche, a propósito.** Los kg «por vaca» y las vacas usan solo lecturas válidas (`IsYieldValid = 1`); el total incluye también las no válidas, que son
    ordeños reales con el total del día incompleto (3 a 4 % de los kg en La Ponderosa, 2.000 a 3.000 kg por día), como DelPro (`balance_leche.py`). En esta base `AnimalDaily` no tiene leche de vacas sin identificar.
  * **Días a medio cargar.** DelPro consolida con atraso y el último día suele estar a medias. Se juzga por las vacas con CUALQUIER lectura contra el 60 % de la mediana (`PISO_DIA`); si
    se juzgara por las válidas se ocultaría el 25/05/2026, que tiene la leche medida (10.112 kg contra ~12.000) pero casi la mitad de las vacas con el total del día no válido. En la copia local solo
    marca el **27/07/2026** (8.596 kg contra ~61.000: el día al que le faltan ordeños enteros, ya documentado). Esos días no se grafican (hueco y franja amarilla) ni cuentan en el promedio de su semana.

**Fase 4 (24/11/2026).** Tres funciones nuevas; las tres entran por la misma puerta: una DEFINICIÓN que pasa por `informes_guardados.validar_definicion` (o sea `compilar`).
  * **Operador «es uno de»** (`en`, hasta `LISTA_MAX` = 20 valores, cada uno validado como un valor suelto) y `CONDICIONES_MAX` = 10. En la pantalla se escribe separado por comas (por `;` si el campo es numérico con decimales) y viaja como lista.
  * **4a — Traer los informes de DelPro** (`informes_delpro.py`, «Traer de DelPro…»; `GET /api/informes/delpro` y `/<oid>`, admin). **Solo LEE** las tablas de informes de DDM con cuatro SELECT fijos (`CONSULTAS`, guardados 10 min;
    el tipo de cada fila sale de `XPObjectType.TypeName`, no del OID). El `Name` de cada `DDMReportItem` es el id del catálogo; el `CustomFilter` llama a cada columna `C<OID de la columna>`; los resúmenes son los
    `SummaryItemType` de DevExpress (0 suma, 1 mín., 2 máx., 3 conteo, 4 promedio, 5/6 ninguno; comprobado contra la base real). Los filtros están en el lenguaje de criterios de DevExpress (NO es SQL): un lector propio (sin `eval`) traduce solo una
    conjunción de comparaciones simples, «es uno de», «entre» y rangos de fechas sobre campos del catálogo; **lo demás se DICE, con el motivo**, y el informe queda «parcial». Gravedades de las diferencias:
    `contenido` (cambia QUÉ animales aparecen: un filtro sin traer, el alcance por rebaño), `columnas` (falta algo del diseño), `presentacion`, `info`. Cada condición traducida se valida otra vez con `compilar` y
    `db.validate_sql`. **Un informe «completo» no es «idéntico»**: los campos sin verificar y las diferencias de presentación igual se avisan. Se abre como un informe NUEVO, sin guardar, con el aviso arriba.
    **Cobertura real ANTES de la tanda 1 (volcado de la copia local; la tanda 1 está más abajo): de los 65 informes del tambo que lista el cuadro, 1 sale «completo», 56 «parcial» y 8 no se pueden traer; solo 4 de los 58 informes de animales caben enteros en las columnas del catálogo de 10 campos**.
    Faltan sobre todo (en cuántos INFORMES): `InMilk` 19, `ToBeCulled` 15, `NumberOfInseminations` 11, `DaysToCalving` 9, `ExpectedCalvingDate` 8 (`YieldYesterdayForAllMilkingInSession` son 6 y `CMSTakeOffFlowYesterday` 3: los «16» y «9» de antes eran apariciones de la columna).
    Ampliar el catálogo (cada campo verificado contra DelPro) es lo que más valor suma. Los nombres de las carpetas de DelPro llevan nombres de personas: no van a pruebas ni documentos.
    **Revisión independiente de la 4a (la noche del 24/11/2026: cuatro miradas más un verificador adversarial por hallazgo; casi todo se reprodujo) y lo que cambió por ella** (`tests/test_informes_delpro_revision.py`):
      * **70 de los 133 filtros de servidor reales vienen SIN corchetes** (`ReproductionInfo.LactationNumber > 0 AND ReproductionInfo.IsDryingOff = False`): el lector los entiende, y **un término ilegible ya no se lleva puestos
        a los demás** (se parte por los «y» de primer nivel; con un «o» afuera no se parte, porque cambiaría el sentido). El aviso de un filtro dice cuántas condiciones no se trajeron y cada una, con su motivo, va en `detalle`.
      * **El filtro de la GRILLA (`CustomFilter`) DelPro lo evalúa EN MEMORIA, y ahí un animal sin dato pasa un «menor que» o un «distinto de»**; SQL lo deja afuera. Esos términos solo se traen si el mismo campo pide «con dato»
        (DelPro escribe `[C] < 18 And [C] Is Not Null`); si no, se avisan: traerlos mostraría MENOS animales (un filtro sin traer, en cambio, muestra más). El de servidor es SQL: ahí no hay diferencia. El filtro propio de
        cada columna (`FilterString`) en los datos reales siempre repite términos del `CustomFilter`; se usa solo si el informe no tiene filtro de la grilla.
      * **Nada de lo que viene de DelPro tumba la lista**: un filtro con `1e999`, un entero de 400 cifras, 1.000 sumas o dígitos no ASCII era una excepción que daba un 500 en TODA la lista (el informe sano también). Ahora
        `condiciones_de` no levanta, `listar` aísla cada informe (una falla inesperada lo deja «no se puede traer» con un texto fijo) y los endpoints contestan 502 sin detalles. El motor rechaza números enormes, `inf` y
        `nan` (`CIFRAS_MAX` = 40, solo cifras ASCII). Cada condición traducida pasa también por `db.validate_sql` (un texto con «Backup» o «Delete» lo rechaza hasta dentro de un literal, y el informe «completo» no correría).
      * **Rebaño**: un informe de DelPro con `Herd` de otro rebaño de la base no se trae (`rebano.por_defecto(tambo)`); «todos los rebaños» (`Herd = 0`, 26 de los 58 informes del tambo) es solo un dato («info»): el tambo
        quiere ver únicamente sus animales y no vuelve «parcial» a la mitad de la lista. Los informes ocultos (`IsHidden`) no se listan; las reglas de color se avisan (8 de 66 las tienen).
      * **Resúmenes**: una columna repetida en DelPro (dos resúmenes del mismo campo) se une en una con el resumen que sí se puede traer; si el total y los grupos llevaban resúmenes distintos, o uno solo de los dos, se avisa;
        un resumen que se pierde deja el informe «parcial» (falta un total que se veía). El orden de los grupos descendente también se avisa.
      * **Dos arreglos del motor que salieron de acá** (código de las Fases 0 a 3): el **orden por «Número del animal» es numérico** (`Campo.orden_expr`: sin eso «10» salía antes que «2» en 45 de los 58 informes, por orden
        explícito o por ser la primera columna) y **«incluir descartados» es una UNIÓN** (animales de hoy O historial), no un reemplazo: `filtro_historico` solo ve a quien alguna vez ordeñó y marcar la opción mostraba MENOS animales (el 27/11/2026 la unión pasó a `filtro_del_animal`: ver más abajo).
      * En la pantalla: cada aviso lleva su detalle; «Completo» con avisos es «Casi igual»; el error de «Traer» sale dentro del cuadro (un toast queda debajo del fondo del cuadro modal); el foco no se pierde al cambiar el
        operador ni al traer; en un campo numérico la lista se separa con «;» o con coma y espacio (la coma sola es la coma decimal: «38,5»); guardar un informe traído con condiciones sin traer avisa; el cuadro entra en un celular.
  * **4b — «Describí el informe»** (`informes_lenguaje.py`, `POST /api/informes/describir`, admin). Una llamada a Claude (el cliente de `agente._client()`) con un esquema JSON cerrado y el catálogo en el prompt (sin SQL ni
    datos del tambo: el modelo ve el catálogo, los valores posibles de un campo cerrado y la frase; el ejemplo del prompt es un rodeo inventado) + UNA repetición con el motivo si la definición no pasó la validación; tope de 20 pedidos por hora; sin clave de API → 503, IA caída → 502 sin detalles, y el diseñador manual sigue andando. **El
    modelo no decide nada de seguridad**: claves de más se rechazan (no se descartan en silencio) y lo que se le muestra al usuario («Se lee así») lo arma el servidor desde lo ya validado. Avisa (no rechaza) campos sin
    verificar, un número que no figura en la frase (y, al revés, un número de la frase que no llegó al informe: una condición que la IA se olvidó), un informe sin condiciones, un límite contra totales y que **las fechas son fijas**
    (el motor no tiene «hoy menos 30 días»: un informe «últimos 30 días» programado repite siempre el mismo período). **No se probó con el modelo real**: los tests usan un cliente de mentira (la primera prueba real, en SERVER-DELPRO).
    Revisión independiente (24/11/2026, `tests/test_informes_lenguaje_revision.py`): el **límite de filas** que arma la IA viaja con el informe (antes la pantalla lo perdía: «las 10 vacas…» listaba 2.000); el aviso de números lee ordinales,
    números en palabras y coma o punto decimal, y no avisa el `> 0` de «en ordeño»; «ayer» se escribe con su fecha y una línea con «ese día» se reemplaza por una neutra (nunca desaparece sin rastro, o el chip diría «listo» sobre un pedido a medio armar);
    `valor` y `valores` a la vez, un resumen o un operador raro y un valor que no es del campo cerrado `CurrentReproductionStatus` (`Campo.valores`: Abierta, Inseminada, Preñada, Seca) se le devuelven a la IA para que corrija, en vez de dar un 502;
    el SDK no reintenta solo (`max_retries=0`: con sus 2 reintentos un pedido colgado esperaba 3 × 45 s) y conectar tiene un tiempo corto (`CONEXION_S`).
  * **4c — Programar el envío** (`informes_envios.py`, «Programar envío» en un informe GUARDADO; `/api/informes/<id>/envio`, `/registro`, `/probar` y `/api/informes/envios`, admin). Correo / Telegram / WhatsApp en días y
    horas elegidos (hasta 5 por día), resumen en texto y, por correo y Telegram, el Excel adjunto (`correo.enviar_con_adjunto`, `telegram_bot.enviar_documento`); WhatsApp (Twilio) solo texto, 1.600 letras de tope.
    **Nunca se manda dos veces lo mismo**: cada (programación, horario, canal) se reclama en `informes.db` (`UNIQUE`) ANTES de mandar; lo que quedó a medias pasa a «sin confirmar» y no se reenvía solo; lo vencido hace
    más de una hora no sale tarde ni nada sale por un horario anterior a la programación. Ningún error guarda ni muestra el texto de una excepción. **No hay «borrar»: se pausa.** «Enviar ahora» manda de verdad (segundo toque,
    solo si `enviar` es `true`) y no anota nada. El hilo `envios-informes` lo arranca `servidor.py` DESPUÉS del candado de instancia única, nunca al importar `app`. Usa la fecha del día del envío (como la pantalla con «Calcular al» vacío).
    Los destinatarios son los de siempre (uno fijo por canal): no se agrega ninguno.
    Revisión independiente (24/11/2026, `tests/test_informes_envios_revision.py`, `test_envio_adjuntos.py`): **un fallo DESPUÉS de que el canal aceptó el mensaje se reintentaba y lo duplicaba** (3 mensajes por un horario, reproducido con los módulos reales:
    la consulta de estado de Twilio sin `try`, un `ReadTimeout` tras subir el archivo a Telegram, un corte de SMTP al cerrar). Ahora cada error de `whatsapp`, `telegram_bot` y `correo` lleva `no_salio` y `reintentable` (`envio_red.py`): **solo lo que se SABE que no
    salió (no se pudo ni conectar) se reintenta** (hasta 3 veces, 10 min); un rechazo (credenciales, 4xx) no se reintenta; **lo incierto (un tiempo de lectura, una conexión cortada, un 5xx) queda «sin confirmar»** y hay que mirar si llegó antes de reenviar.
    Un error al cerrar la conexión SMTP después de aceptado el mensaje no es un fallo. Además: cada canal recibe SU texto (`texto_sin_adjunto` para WhatsApp y para el correo en formato texto, que ahora sale con el asunto del informe y no con el de una
    alerta; `texto_telegram` entra en el pie de 1.024 letras: lo fijo —total, aviso de campos sin verificar, «va adjunto»— va siempre y lo que se recorta es la lista de grupos o filas); la pasada vuelve a mirar la programación antes de reclamar (pausar o
    cambiar mientras trabaja en otra la frena) y usa el reloj de cada decisión; una tabla que falta no se recalcula 3 veces; «Enviar ahora» sin canales es 400; `activo` tiene que ser verdadero o falso (y guardar sin decirlo no reactiva una pausa);
    la pantalla muestra la última revisión del hilo y avisa si hace más de 5 minutos que no revisa.

**Revisión final de la Fase 4 (24/11/2026, DESPUÉS del commit `2caa4b5`).** Siete miradas y un verificador adversarial por hallazgo: 59 hallazgos, **53 confirmados y 6 refutados**; los 53 se arreglaron con una prueba que primero falló. El detalle por área está en el
documento de diseño («Revisión final de la Fase 4»). Lo que hay que saber al tocar este código:
  * **Una condición de fecha se compara POR DÍA** (`CAST(campo AS date)` en `informes_motor._donde`): `LastCalvingDate` es `MAX(DateAndTime)` y con hora, `=`/`<=`/`>` contra un `date` comparaban contra las 00:00. `ejecutar()` devuelve `limite_pedido`
    (el corte lo eligió el informe) y `describir_condiciones(defn, con_dia=True, con_limite=True)` es lo que usan el Excel de los envíos y `/exportar` (las fechas y el «Generado» llevan el día de la semana).
  * **Envíos**: antes de CADA `enviar` se relee `activo`/`modificado` (pausar o guardar mientras se calcula frena lo que falta); un horario que venció con el servidor apagado deja una fila «omitido» (no sale, pero deja rastro); «Se reintenta.» se cierra cuando ya no ocurre;
    `probar()` acepta `formato` y devuelve `textos {correo, telegram, whatsapp}` (`informes_envios.texto_para` es lo que usa también el envío real); un fallo de WhatsApp (`motivo`: `ventana_24h`, `sandbox`, `no_entregado`, sacado del código de Twilio) se anota con una
    frase fija; `CanalNoDisponible` (`envio_red.py`) es «fallido», no «sin confirmar»; un Excel que no se arma es permanente (`ExcelError`); `_n` redondea mitad hacia arriba como la pantalla; los horarios se validan con `fullmatch` y `[0-9]` (también en `config_alertas`); un id de
    informe fuera del rango de SQLite es 404 (`informes_guardados.id_valido`); el «latido» del hilo se escribe durante la pasada. **`backup_config.bat` copia `informes.db` (+ `-wal`, `-shm`)**: sin eso los informes y las programaciones no tenían respaldo.
  * **La nota de origen.** Un informe traído de DelPro con diferencias que cambian QUÉ animales aparecen guarda esa lista en `informes.origen` (columna nueva, se agrega sola; NO es parte de la definición): `informes_guardados.normalizar_origen` (solo texto, acotado, nunca da error), `crear(..., origen=)`,
    `actualizar(..., origen=SIN_CAMBIO|None|nota)`, `listar` trae `con_aviso`. Se ve al reabrir (franja «Ver el aviso»), en la lista, en «Programar envío» y como **una línea fija en cada mensaje programado** (`informes_envios.AVISO_ORIGEN`). Se quita con «Ya lo revisé» (`PUT {origen: null}`);
    corregir el informe no la borra sola. «Incluir descartados» del informe de DelPro es una diferencia `contenido`, pero no es un filtro (desde el 27/11/2026 puede diferir en cualquier sentido: no se comparó cuáles entran): la etiqueta «filtro sin traer: puede mostrar más animales» es solo para `tipo == "filtro"`.
  * **«Describí el informe»**: avisos nuevos (fechas que no salen de lo escrito, operador que contradice las palabras, número con palabras olvidado, valor cerrado mencionado y ausente) y menos falsos avisos; un pedido que falla ANTES de que la API acepte el trabajo (sin red, 429, 5xx) **devuelve su turno** del cupo
    de 20 por hora; `max_retries` sigue en 0 a propósito. **Sigue sin probarse con el modelo real.**
  * **La pantalla era SOLO OSCURA**: desde el 24/11/2026 tiene tema claro y se puede imprimir (ver «Tema claro e impresión» más abajo). Sus pruebas ejecutan el JavaScript real en Node con un DOM mínimo
    (`tests/js/mini_dom.js`, `pantalla_informes.js`, `informes_pantalla.test.js`; `INFORMES_HTML=<otra plantilla>` sirve para comprobar que una prueba detecta su error).
  * **Refutados**: [ia #2] («o» entre campos), [seguridad #1] (nombre de informes de otro rebaño en la lista), [importador #4/#6] y [completitud #7] (`Group`/`Selection`/`DateFilter` y fechas con hora: nadie midió su significado), [completitud #9].

**Tanda 1 de campos de DelPro (24/11/2026): el catálogo pasó de 10 a 25 campos.** Pedido del usuario al ver, en SERVER-DELPRO, que la mayoría de los 181 informes de DelPro salía «con diferencias» por campos que faltan (primera
prueba real: las 4 consultas del importador anduvieron contra el SQL real). `tests/test_informes_tanda1.py`. Cada campo lleva el `Name` que DelPro usa en `DDMReportItem`; **la fórmula de cada campo SÍ está en `DDMReportItem.Expression`** (lenguaje de criterios de DevExpress, no SQL; `Criteria` está vacío y las funciones SQL de DelPro
no son de estos campos). **La tanda 1 se hizo sin leerla** («a ojo» contra las tablas y lo que DelPro guarda) y la tanda 3b encontró y corrigió diferencias (ver abajo): **ante un campo nuevo, leer primero su `Expression`**:
  * **Los «sí/no»** (`InMilk` «En ordeño», `ToBeCulled` «Para descarte», `IsPregnant` «Preñada», `IsDryingOff` «En secado») son **texto con la lista cerrada «No», «Sí»** (`informes_catalogo.SI_NO`): así se agrupan, se cuentan y salen en el Excel y en el mensaje sin tocar
    nada más. Una vaca sin fila de reproducción es «No», como en DelPro. En la pantalla una lista cerrada se elige de un **desplegable** (`/api/informes/campos` publica `valores`). El importador entiende `= True`, `= False`, `<> True` y `<> False` (casi todos los filtros reales de DelPro usan
    `ReproductionInfo.IsPregnant = True`, `ToBeCulled = False`…) y las rutas `ReproductionInfo.<campo>` son alias de estos campos (`ALIAS_DE_RUTAS`); un sí/no comparado con un número o un texto NO se trae.
  * **`InMilk`** = lactancia en curso y no seca (`r.LactationNumber > 0 AND r.IsDryingOff = 0`, como el filtro de DelPro). Medido el 29/07/2026 en la copia local: de 1.679 «en ordeño», 1.636 dieron leche; de los 3.479 que no, ninguna. Sin comparar con un informe de DelPro (⚠).
  * **Fechas y días de la reproducción.** `LastInseminationDate` («Fecha de la última inseminación») y `LastAbortionDate` salen del **índice de últimos eventos de DelPro** (`AnimalLatestHistoryIndex`, una fila por animal): ojo, **el de inseminación se reinicia con cada parto** (queda vacío en 165 de
    165 vacas cuya última inseminación es anterior al parto), así que «sin fecha» = no se inseminó desde el parto. `NumberOfInseminations` es el `InsemCount` del resumen de lactancia de DelPro (`HistoryAnimalLactationInfo`): coincide con contar los eventos en 433 de 433 vacas y donde está vacío son 0.
    `ExpectedCalvingDate` = inseminación efectiva + los **días de gestación del tambo en DelPro** (`ReproductionSetting`, código 10) de una vaca preñada y con la inseminación posterior a su último parto; `ExpectedDryOffDate` resta los de secado (código 7); `DaysToCalving`, `DaysToDryOff`,
    `DaysSinceLastInsemination` y `AgeInMonths` son cuentas nuestras sobre eso (⚠: sin comparar con un informe de DelPro). `BirthDate`, `ExitDate` son columnas.
  * **Los bloques nuevos** (`indice`, `ult_insem`, `ult_aborto`, `insem_efectiva`, `ajustes`, `insem_lact`) no multiplican filas (medido: 0 repetidos en 10.530 índices y 23.949 resúmenes; `ajustes` es un agregado sin grupo). Con la base local: 1.679 en ordeño, 820 preñadas
    (817 con una inseminación efectiva de este ciclo y 3 de hace más de 320 días: datos mal cargados), 384 preñadas en ordeño con 2,3 inseminaciones de promedio.
  * **«Describí el informe»**: el aviso de «valor cerrado olvidado» no salta si el informe ya usa un campo que dice lo mismo con otro nombre (`Preñada = Sí`).
  * **Resultado**: de los 59 informes de animales del tambo, los que tienen **todas sus columnas** en el catálogo pasaron de 4 a 9 (solo columnas: la ganancia grande está en los filtros). Las pruebas viejas que usaban `InMilk`/`ToBeCulled`/`IsPregnant` como «campo que falta» ahora usan
    `DaysDry`/`LatestSCC`/`IsExited`.
  * **NO entró, a propósito: la leche «de ayer» y «de hoy»** (`YieldYesterday`, `YieldToday`, `MilkingYesterday`): su nombre es relativo y un informe que se guarda o se manda se lee días después (regla de las fechas concretas). Hace falta un rótulo que lleve la fecha concreta.
  * **Tanda 2 (24/11/2026, `tests/test_informes_tanda2.py`): el catálogo pasó de 25 a 33 campos**, elegidos por lo que cuestan. Entraron los punteros del índice de DelPro (`EffectiveInseminationDate`, `LastPregnancyCheckDate`, `LastCullDecisionDate` ⚠), `DaysPregnant` ⚠,
    `LatestSCC` («Último recuento de células somáticas», en miles/ml, ⚠: el último control lechero del animal, buscado por animal con `OUTER APPLY TOP 1`) y los promedios de 14, 21 y 30 días (`CMSFourteenDayAverage`…, ⚠, igual que el de 7 días con otra ventana).
    Con la base local: 1.679 en ordeño con 39,9 kg de promedio (los promedios de 7, 14 y 30 días dan 39,9, 40,0 y 40,0), 140 vacas en ordeño con recuento > 400 mil.
  * **COSTO de los campos en la base** (medido con `STATISTICS IO` sobre el SQL real que genera el motor, `scratchpad/costo_campos.py`): un campo del catálogo **no cuesta nada si el informe no lo usa** (cada uno une su bloque solo cuando se lo pide). Por informe de 2.000 filas: el núcleo 315 lecturas; los bloques por
    clave (reproducción, índice de últimos eventos, resumen de lactancia, inseminación efectiva) 400 a 7.000 lecturas y menos de 100 ms de CPU; el promedio de 7 días 3.800 lecturas (220 ms). **LO ÚNICO PESADO era la «Fecha del último parto»**: agrupaba todos los eventos de parto de la base y en el SQL local se quedaba esperando memoria
    (`RESOURCE_SEMAPHORE`) por minutos. **Ahora sale del índice de DelPro** (`AnimalLatestHistoryIndex.Calving`, que coincide con ese máximo en 1.772 de 1.772 animales): de lo más caro a un join por clave. **Regla para los campos nuevos: nunca agrupar una tabla de eventos entera; el «último» de algo se busca por animal
    (puntero del índice o `OUTER APPLY TOP 1`) y un promedio de ventana se agrupa solo sobre `AnimalDaily` acotado por fecha.**
  * **Tanda 3, pendiente (y por qué):** el último «corte» de la puerta de separación (`LastCutIdTime` 8 informes, `CMSDaysSinceLastSort` 4, `LastCutDateTimeSortingConfirmed` 3: último `CMSSortResultEvent`) y el último diagnóstico (`DiagnosisFromDiagnosisTreatmentEvent` 9: último `DiagnosisTreatmentEvent`) **recorren 80 y 340 páginas de
    eventos por animal** (47.000 y 200.000 lecturas por 600 animales): hace falta un índice nuevo, un tope de fecha o una copia diaria en `informes.db`. **No se arranca a ciegas: primero el cliente elige sus informes** (abajo) y el cuadro dice qué le falta a SU selección. Sin definir: `CMSTransponderID` 6 e `IsBred` 4 (no se sabe qué son: hace falta
    una exportación de DelPro con esos campos), `MilkingYesterday` 6 (número de ordeños: necesita las sesiones).
    Para la cifra real de lo que falta hay que abrir en SERVER-DELPRO el desplegable «Campos de DelPro que todavía no están en LactIA» (incluye los campos de los filtros, que el volcado no tiene).
  * **Leche «de ayer» y «de hoy»** (`YieldYesterday`, `YieldToday`: «Producción de leche de ayer/de hoy», kg, ⚠, 35 campos en total). **Decisión del usuario (24/11/2026): se llaman así, como en DelPro**; «ayer» es el día anterior a «Calcular al» y «hoy» ese día, y quien mira una copia de la base («si trabaja en una copia») lo
    entiende. **Es una EXCEPCIÓN a la regla de las fechas concretas, pedida por el dueño, solo para estos rótulos del diseñador.** `AnimalDaily` tiene una fila por animal y día, así que se unen directo. Medido con la base local (30/07/2026): las 1.636 vacas con leche el 29/07 salen con leche «de ayer».
  * **Tanda 3a (24/11/2026, `tests/test_informes_tanda3a.py`): el catálogo pasó de 35 a 50 campos** (pedido del usuario: «traería todos los campos de una vez, total la consulta se realiza al pedir el listado»; **una consulta solo une los bloques de los campos que el informe usa, el catálogo en reposo no
    cuesta nada**). Son los que se pueden definir BARATO con lo que DelPro guarda, todos ⚠ (sin comparar contra un informe de DelPro): **control lechero por parámetro** (`LatestSCC`, `LatestSCCTestDate`, `LatestFat`/`Date`, `LatestProtein`, `LatestMilkTestYield`/`Date`), **edad y sexo** (`AgeInDays`, `Sex`), **cambio de rodeo**
    (`DaysSinceLastGroupChange`, `PreviousGroupNumber`), **parto anterior** (`PrevCalvingDate`) y **condición corporal de la cámara** (`LastBcsValue`, `LastBcsDryOffValue`, `LastBcsCalvingValue`, `LastBcsValue190DaysPregnant`).
    * **Cada parámetro del control lechero es «el último control QUE LO TRAE», con su propia fecha** (`OUTER APPLY TOP 1 … AND m.<col> IS NOT NULL`): un control puede traer solo el rendimiento (en la copia local el último control de 26 de 600 vacas no tiene recuento ni grasa) y DelPro guarda una fecha por parámetro. **`LatestSCC` cambió a esta
      regla** (antes tomaba el último control sin mirar si traía recuento). Grasa y proteína van en %, el rendimiento en kg; `FatProt` viene vacío en toda la base: no se agregó `LatestFatProt`.
    * **Cambio de rodeo**: puntero `GroupChange` del índice de DelPro → `EventGroupChange` (`OldGroup`/`NewGroup`) → `AbstractGroup`. Verificado en 300 de 300 vacas: el rodeo AL QUE FUE en su último cambio es el rodeo actual, y el rodeo del que venía nunca es el actual.
    * **`PrevCalvingDate` = inicio de la lactancia anterior** (`HistoryAnimalLactationInfo`, lactancia − 1): coincide con el penúltimo parto cargado en 382 de 388 vacas.
    * **`Sex`**: texto cerrado «Hembra»/«Macho» (agrupable). `BasicAnimal.Sex` 2 = hembra (9.934 animales; **los 5.911 con lactancia son todos 2**) y 1 = macho (492, ninguno con lactancia). Es lectura de los datos, no comparada con DelPro.
    * **La cámara (`BcsDailyData`) solo existe en algunos tambos** (La Ponderosa sí; La Martina y San José no): `Campo.tabla = "BcsDailyData"` marca esos 4 campos y **`/api/informes/campos` no los ofrece si el tambo no tiene la tabla** (`app._tiene_bcs_de`, el mismo chequeo cacheado de «Atención experimental»). Un informe que ya los usa en un tambo
      sin cámara **no llega a la base**: `/api/informes/ejecutar` contesta 400 «Este tambo no tiene la cámara de condición corporal, y el informe usa: …». **Límite conocido**: un envío programado o la IA de «Describí el informe» no pasan por esa guarda (la IA ve los 50 campos y un envío fallaría con el error general de lectura).
      Los valores de «al secado / al parto / a los 190 días» son los que DelPro marca (una fila marcada por animal e indicador: 105, 151 y 150 en la copia local). **`GetLastBCSValue` de DelPro usa la condición corporal MANUAL (`EventBCS`, 60 días), que es otra cosa**: no se confunden con estos. Las tendencias (`BcsTrend…`) no entraron: no se conocen sus códigos.
    * **Costo medido en la copia local** (300 vacas, caliente): 0,0 a 0,4 s por campo; **la primera vez que se toca el cambio de rodeo en un SQL con la memoria apretada tardó 47 s (caché frío) y después 0,1 s**. Con la base del 20/11/2026 y un informe de 1.913 vacas: control lechero (4 campos) 0,3 s, cámara (4 campos) 1,6 s,
      los 10 juntos 2,2 s. Ninguno agrupa una tabla de eventos entera (`test_ninguno_agrupa_una_tabla_de_eventos_entera`); **la única excepción son los tres valores marcados de la cámara, que agrupan solo las filas marcadas**.
    * **LECCIÓN DE COSTO (cámara): un `OUTER APPLY` por animal sobre `BcsDailyData` NO es barato aunque el índice exista.** Con los tres `TOP 1 … WHERE marca = 1` SQL Server leía 669.000 páginas por 600 vacas (recorre las ~140 filas de la vaca con una búsqueda por fila), y con agregados
      condicionales armaba un índice temporal de toda la tabla (991.000 lecturas) que con poca memoria se derramaba a disco: **23 a 66 s por 1.913 vacas**. Con una tabla derivada que recorre la tabla UNA vez y agrupa solo las ~480 filas marcadas (de 335.000) son 2.264 lecturas y 0,3 s. El `TOP 1` por fecha del último
      valor sí es barato (busca en el índice `Animal, DateAndTime` y para). **Medir siempre con el SQL que arma el motor y el tope de memoria de `db.py`, no con una versión a mano.**
    * **Saber si hay cámara es una consulta a la base** (`app._tiene_bcs_de`, `OBJECT_ID('BcsDailyData')`): se guarda por tambo (y se borra cuando cambian los datos de la base, `app.py` ~línea 1746) **pero una falla de la base ya NO se guarda** (antes quedaba «sin cámara» hasta reiniciar y escondía los campos). `/api/informes/ejecutar`
      solo hace esa consulta si el informe usa un campo de la cámara (`_campos_ausentes_que_usa`); `/api/informes/campos` la hace una vez por tambo.
    * **LECCIÓN DE PRUEBAS (intermitente, costó una vuelta): un endpoint que llama a `_tambo_del_request()` SIN fijar el tambo arranca el calentamiento de fondo (`_warmup`: dashboard, salud, rendimiento… en hilos)**, y esos hilos consultan `db.run_query` mientras OTRO test lo tiene simulado: `test_informes_api.TestExportarAgrupado`
      veía 25 consultas en vez de 2, a veces sí y a veces no. `/api/informes/campos` pasó a llamar a `_tambo_del_request()` (por la cámara), así que **toda prueba que lo pida tiene que parchear `app._tambo_del_request` y `app._tiene_bcs_de`** (`TestCampos` y `TestCamposAvisaSiHayIA` ya lo hacen). Comparado contra un checkout limpio del commit anterior: 6 de 6 verdes, así que lo introducía este cambio.
    * **Un informe admite hasta 40 columnas (`COLUMNAS_MAX`) y el catálogo ya tiene 50 campos**: las pruebas que arman «todos los campos» lo hacen en tandas de 40. Si algún día hace falta un informe con más columnas, se sube el tope sabiendo que cada campo suma su bloque.
    * Las pruebas viejas del importador que usaban `Sex` como «campo que falta» pasaron a `AgeAtFirstCalving` («Edad al primer parto», no definido).
    * **Tanda 3b: ver el punto siguiente.**
  * **Tanda 3b (24/11/2026, `tests/test_informes_tanda3b.py`): el catálogo pasó de 50 a 78 campos.** Pedido: «seguí con la tanda 3b». **Dos hallazgos cambiaron el plan:**
    1. **`DDMReportItem.Expression` trae la fórmula de DelPro de cada campo** (ver arriba). Resolvió lo «de significado desconocido»: `IsBred` = inseminada y no preñada; `CMSTransponderID`/`TransponderIDNumeric` = el número de `BasicAnimal.TransponderID` (con `TRY_CAST`, porque
       `dbo.StringToNumeric` es una función de usuario que `db_datareader` no puede ejecutar), `HDXTransponderID` = el de los `TransponderType = 1`; `AgeAtFirstCalving` = meses hasta el inicio de la lactancia 1 (498 de 498 vacas coinciden el mismo día con el primer parto/aborto de los eventos);
       `LatestPregCheckResult` = resultado del último diagnóstico de gestación con la regla del aborto (0 negativo: ninguna de las 824 está preñada; 1 positivo: 2.396 de 3.624 preñadas hoy; 2 dudoso, 3 casos; los filtros de DelPro lo escriben `In ('Uncertain', 'Negative')`).
    2. **La copia diaria en `informes.db` NO hace falta.** Los «pesados» (puerta de separación, diagnósticos) costaban 80 y 340 páginas POR ANIMAL con un `OUTER APPLY` por animal; leyendo la tabla de eventos UNA vez (tabla derivada: un agregado por animal y los detalles del último evento por clave) son
       3.400 páginas y 0,3 s para un informe de 2.000 vacas (con memoria; ver la lección de abajo).
    * **Campos nuevos**: salud (`DateOfLatestDiagnosisTreatmentEvent`, `DaysSinceLatestTreatmentFromTreatmentEvent`, `DiagnosisFromDiagnosisTreatmentEvent`, `DiagnosisLocationFromDiagnosisTreatmentEvent`, `LatestDiagnosisCategory`, `TreatmentFromDiagnosisTreatmentEvent`, `TreatmentStartDate`,
      `TreatmentEndDate`, `TreatmentDrugsAndDosage`, `TreatmentDaysRemaining`, la última vacunación y el último protocolo de IA a tiempo fijo, `LatestDiagnosisTreatmentEventDate`), puerta de separación (`LastCutDateTimeSortingConfirmed`, `CMSDaysSinceLastSort`, `LastCutIdTime`), `MilkingYesterday`, y los de identificación y
      reproducción de arriba. Nuevo atributo **`Campo.equivale`**: ((lo que DelPro escribe en un filtro, valor de la lista de acá)): `Sex` se escribe `'2'`/`'1'` y `LatestPregCheckResult` en inglés; el importador lo traduce (`informes_delpro._de_la_lista`). `ReproductionInfo.IsBred` es un alias de ruta.
      Los nombres de diagnóstico, categoría y ubicación son códigos de `TextLookupItem` (292 = «Neumonia»). **Vacunación e IA a tiempo fijo (`TreatmentType` 1 y 2) no tienen ningún evento en La Ponderosa: se definen igual que el diagnóstico pero NO se probaron con datos.**
      `MilkingYesterday` cuenta las sesiones (`SessionMilkYield`) del registro diario de AYER del animal (`SessionMilkYield.AnimalDaily`): el día lo define DelPro, no un corte de horas nuestro (promedio 2,87 por vaca, coherente con 3 ordeños).
    * **Sin traer, a propósito**: `GroupNumber` (en DelPro es de otros niveles: sesión, rodeo), `YieldYesterdayForAllMilkingInSession` y `CMSTakeOffFlowYesterday` (llevan un parámetro `@SessionNumber`/`@MilkingNumber`; **«que el informe no guarda» era falso: lo guarda `AbstractSetting`, y la tanda 4 los trajo**) y los de
      alarmas predictivas (`LatestChi…`). Las pruebas del importador usan ahora `GroupNumber` y `YieldYesterdayForAllMilkingInSession` como «campo que falta».
    * **CORRECCIONES DE TANDAS ANTERIORES con la fórmula de DelPro a la vista** (cada una con su prueba en `TestFormulasDeDelPro`): `ExpectedCalvingDate`/`DaysToCalving` pedían un animal sin fecha de salida y nosotros no; **`ExpectedDryOffDate`/`DaysToDryOff` solo valen para una vaca que ya parió y no se secó**
      (antes salían también en las secas y en las vaquillonas preñadas: 40 secas y todas las vaquillonas); `LastPregnancyCheckDate` queda vacía si hay un aborto posterior (pasó de «verificado» a ⚠); `AgeInMonths` es `AgeInDays / 30,5` con un decimal (antes meses de calendario) y `AgeInDays` deja de contar cuando el animal salió;
      grasa, proteína y condición corporal se muestran con un decimal (`{0:#0.0}` de DelPro). **Confirmado igual**: `ConceptionDate` de la inseminación efectiva = fecha del evento en las 1.590 preñadas (no cambia nada); mi guarda «inseminación posterior al último parto» no descarta a ninguna; el puntero de descarte coincide con el
      último evento en 399 de 400. **Diferencias que quedan (conocidas)**: `PrevCalvingDate` es el inicio de la lactancia anterior (DelPro: el penúltimo parto cargado; 382 de 388 coinciden); `AgeInDays` corta en cualquier salida (DelPro, solo descarte o muerte); `YieldToday` es el registro diario (DelPro suma los ordeños del día en curso).
    * **LECCIÓN DE MEMORIA (la más cara de la tanda): el SQL de la PC de desarrollo tiene 7 MB de espacio de trabajo en total** (`sys.dm_exec_query_resource_semaphores`: 7 MB; `Target Server Memory` 324 MB porque Windows lo aprieta, con 625 MB libres de 7,9 GB). Una consulta cuyo plan pide más de ~1,75 MB de mínimo
      (25 % del espacio) **espera en `RESOURCE_SEMAPHORE` hasta 139 s** y recién entonces corre, con la CPU casi en cero. **`MAX_GRANT_PERCENT = 15` de `db.py` no protege acá**: es el 15 % del máximo POSIBLE (244 MB), no del espacio de hoy. Cómo se vio: `SET SHOWPLAN_XML ON` (en su propio lote) →
      `SerialRequiredMemory`/`SerialDesiredMemory`, y con la consulta corriendo `sys.dm_exec_query_memory_grants` (`requested_memory_kb` contra `available_memory_kb`). **Reglas para escribir un bloque que pida poco**: nada de funciones de ventana (`ROW_NUMBER`, `MAX() OVER`: ordenan); **ningún agregado de TEXTO** (un `MAX` de una cadena
      compuesta pidió tanta memoria que se colgaba, y el mismo con fechas o números corría en 1 s); un agregado por animal; las búsquedas en `AbstractAnimalEvent` con `INNER LOOP JOIN` (sin unión por hash grande); para elegir «el último evento» un `MAX` de un número (`segundos desde 2000 × 2^31 + OID`) y los detalles por clave. Un `OUTER APPLY` por animal es PEOR (arma un
      índice temporal: 31 y más de 60 s). **Con todo eso, la consulta COMPLETA (núcleo + `AnimalReproductionInfo` + grupo + el bloque + orden) igual pide ~3 MB en esta PC y no corre mientras el SQL esté así**: los campos de separación y de diagnóstico, y varios juntos con el índice de eventos, tardan minutos en esta PC por el estado del equipo (no es un
      error). Validados igual: cada bloque suelto, restringido a un rango de animales (600 animales de diagnóstico: 0 diferencias de 600 contra los eventos crudos calculados en Python; separación: 0 de 371, y `MAX(CutIdTime)` = la identificación del último evento en 371 de 371) y una forma equivalente anterior de cada bloque (con `ROW_NUMBER` y unión por hash) medida con memoria el 24/11/2026 en el informe completo de 2.000 vacas (0,2 a 0,3 s). **La forma final, más liviana en memoria, NO se pudo medir completa en esta PC.** Para probarla acá hay que
      liberar memoria (Chrome, Grafana) o probar en SERVER-DELPRO.
    * **Sigue pendiente**: probar los campos pesados con un SQL que tenga memoria, los de vacunación/IA a tiempo fijo con datos, y comparar los ⚠ con una exportación de DelPro. Los campos del otro origen (MixerOne) esperan, por decisión del usuario.
  * **Tanda 4 (25/11/2026, `tests/test_informes_tanda4.py`): el catálogo pasó de 78 a 165 campos.** Pedido: el usuario pegó la captura de «Campos que faltan para los 61 elegidos» de «Traer de DelPro…» (los 30 primeros de 129 distintos; 3 informes del tambo completos, 58 parciales, 10 de otros niveles) con
    «estos campos faltan». Se leyó la fórmula de cada uno (`DDMReportItem.Expression`) ANTES de definirlo. **Tres hallazgos:**
    1. **DelPro SÍ guarda el parámetro de cada columna** (la nota de la tanda 3b decía que «el informe no guarda el parámetro»: era falsa). `AbstractSetting` tiene una fila de tipo `…ReportItemParameter` por columna (517 en la copia local): `ReportItemInstance` = la columna (`DDMReportColumn.OID`), `PropertyName`
       (`MilkingNumber`, `SessionNumber`, `DIM`, `DayOffset`, `ObjectType`, `Month`...) y `StoredValue` («2»). Un informe con tres columnas «Flujo de retiro de ayer» tiene los ordeños 1, 2 y 3; el nombre de la columna (`Flujo máximo ayer en S1`) es del usuario y no sirve para saberlo.
    2. **`MilkingNumber` y `SessionNo` son cosas distintas**: el primero es el ordeño nº N de ESA vaca ese día (1.º, 2.º, hasta 4; la vaca comodín `Number = 0` junta cientos); el segundo, la sesión de la sala (1 a 3). Una vaca que faltó a la sesión 2 tiene su 2.º ordeño en la sesión 3 (268 de las 1.846 del 19/11/2026).
       DelPro tiene un grupo de campos para cada uno (`…MilkingNumber` y `…ForAllMilkingInSession`). «Ayer» y «hoy» son el día del registro diario del animal (`AnimalDaily.Date`), igual que «Producción de leche de ayer» (el `BeginTime` cae en ese día en el 100 % de las sesiones medidas).
    3. **Varias propiedades que DelPro usa en sus fórmulas no son columnas de la base: las calcula el programa** (`DateOnly` de un ordeño, `PossiblyInWrongGroup` de una visita, `PregCheckBeforeAttention` de la finca). El `IDTime` sí está, en `MilkingDeviceVisit` (la visita del ordeño: `CMSMilkYield.MilkingDeviceVisit`); los días de aviso de «control de gestación por hacer» y «secado por hacer» son
       los ajustes 13 y 14 de `ReproductionSetting` (se asume por el nombre y el orden de `parametros.PARAMETROS`: «Aviso previo a control de gestación» y «Atención antes del secado»), con su casilla `Active`.
    * **Cómo quedó el importador** (`informes_delpro.py`): una **quinta lectura APARTE** (`CONSULTA_PARAMETROS`, un `SELECT` fijo a `AbstractSetting`) que, si falla, deja el importador como antes (los campos con parámetro quedan «sin traer»); `armar_datos(..., parametros)` la guarda en `datos["parametros"]` (`{columna: {nombre: valor}}`);
       `_columnas_con_su_campo` cambia el `item` de cada columna con parámetros por el id de la **variante** del catálogo cuyo `(item, parámetros)` coincide, y desde ahí el resto de la traducción (columnas repetidas, agrupar, ordenar, el filtro de la lista que nombra a la columna `[C123]`) no cambia. Un valor que el catálogo no tiene
       (el ordeño 7) o una columna sin parámetro guardado queda en «faltan» con el nombre de DelPro, como antes. **Nuevo en `Campo`: `item` (el `Name` de DelPro) y `parametros` (`(("MilkingNumber", "2"),)`)**; el id de una variante es `<item>_<valor>` (`CMSTakeOffFlowYesterday_2`).
    * **Los 87 campos nuevos** (todos ⚠, ver sus notas): **sin parámetro (13)** `IsExited`, `PossiblyInWrongGroup`, `MilkedGroupNumber`, `CMSDaysSinceLastMilking`, `LastIdTime`, `LastSessionStartTime`, `LastDryOffDate`, `PregCheckDue`, `DryOffDue`, `CMSMilkYieldTotalYesterday`, `CMSMilkingsTodayCount`, `SevenDayAvgDuration`, `AvgMilkingsPerDayLast7Days`;
       **con un valor fijo (4)** `AccumulatedTotalYieldInDIMInCurrentLactation_305`, `TotalYieldInSelectedDIMInCurrentLactation_305`, `AvgDailyYieldOnDayOffset7Days_30`, `LatestEventDate_99` (el 99 es el tipo «inseminación» de esa base: en el SQL se busca por el NOMBRE del tipo); **cámara de condición corporal (12)** `BcsValueYesterday`, `DaysSinceLastBcsValue`, las dos tendencias, las tres marcas
       nuevas y `BcsValueDslc{Seven,Thirty,Fifty,Ninety,TwoHundred}Days`; **puerta de separación (10)** `LastCutArea/AreaName/Gate/GateName/Reason/AutoSortRule…SortingConfirmed`, `CMSHoursSinceLastSort`, `CMSMinutesSinceLastSort`, `CMSSortOnce`, `CMSSortCowForever`; **por número de ordeño (42)** las 7 medidas (flujo máximo, flujo de retiro, flujo promedio,
       duración, leche, retirada forzada, hora de identificación) × ayer/hoy × ordeños 1 a 3; **por sesión (6)** la leche de las sesiones 1 a 3 de ayer y de hoy. **No se definieron `CMSSort_Iso` y `CMSSortTodayOrLater`** (de la lista del cliente): dependen de `IsActive` de una regla de separación manual, que DelPro calcula en su programa y no guarda en la base. **Resultado con la base real**: de los 61 informes del tambo que se pueden traer, **13 salen completos (antes 3)** y 48 parciales; los campos de DelPro distintos que faltan bajan de 129 a **75** (los dos primeros son esos dos; los demás, de un informe cada uno: familias de flujo por tramo, alimentación, datos de la finca...).
    * **Bloques nuevos** (`informes_catalogo.py`): `ord_ayer`/`ord_hoy` (los ordeños de UN día agregados por animal con las 7 medidas × 3 ordeños, las 3 sesiones, el total y la cuenta: **una sola lectura de `SessionMilkYield` por día**, ~5.000 filas y no las 826.000), `ord_7d` y `dias_7d` (7 días; DOS agregados simples, no uno en dos niveles), `ult_visita` (el puntero `LatestHistoryIndex.SessionMilk` →
       `CMSMilkYield` → `CMSDeviceVisit`: rodeo en que pasó y si era el suyo), `ult_idtime`, `sesion_actual` (la función `dbo.GetLastOngoingSessionStartTime` no mira al animal: es una sola fecha para todos), `ult_secado`, `insem_todas`, `leche_hasta_305` (el historial `HistoryAnimalDailyData`, como `dbo.GetTotalYieldInDIMInLactation`, que es una función escalar —una consulta por vaca— y con solo 25 vacas superó el tiempo de espera en esta PC),
       `leche_dia_305`, `prom7_hace_30`, `bcs_ayer`, `bcs_dslc{7,30,50,90,200}`, `corte_conf` (el último corte confirmado: mismo método que los diagnósticos, y `SortedLane` apunta a `CMSSortGateAreaMapping`, que lleva al área), `sep_una_vez`, `sep_siempre` (la primera regla, por OID, de la función `dbo.IsForeverCowsToBeSortedToday`); y se AMPLIARON `ajustes` (los ajustes 13 y 14), `bcs_ultimo` (fecha y tendencias del mismo `TOP 1`),
       `bcs_marcados` (tres marcas más) y `separacion` (el último corte, confirmado o no).
    * **Decisiones y límites**: las horas de identificación van como **texto `hh:mm:ss`** (DelPro las muestra como `{0:T}`) porque la pantalla muestra de un campo de tipo fecha solo el día (el Excel conserva la hora); la duración va en **segundos** (DelPro `mm:ss`); `CMSHoursSinceLastSort` usa el **reloj de la PC** (`GETDATE()`) como el `Now()` de DelPro, así que en una copia vieja de la base sale vacío;
       `PossiblyInWrongGroup` es «el rodeo de la vaca al pasar es otro del que se ordeñaba» (`CurrentGroup <> VisitedInGroup`: 2 % de los últimos ordeños), **una lectura de los datos, no la fórmula** (DelPro no guarda el resultado). Los campos de la puerta de separación (los de la 3b y estos) NO se ocultan en un tambo sin esa tabla (solo la cámara de condición corporal se oculta, `Campo.tabla`): dan el error genérico de la base.
    * **Verificación contra la copia local del 20/11/2026** (con memoria): los 87 corren en 0,0 a 1,1 s (el único lento era `LatestEventDate_99`, 13 s, que buscaba cada evento por clave: ahora recorre el índice `iGCRecordObjectTypeBasicAnimalDateAndTime` de `AbstractAnimalEvent` que cubre justo eso); con `hoy` = 19/11 y 20/11, el «hoy» de un día es el «ayer» del siguiente en las siete medidas; la suma de los ordeños 1 a 3 da el total de las sesiones salvo en 4 vacas
       de 4 ordeños (1.913 vacas) y la suma de las 3 sesiones lo da en las 1.913; el total de las sesiones difiere de `YieldYesterday` (registro diario) en 45 vacas (2,4 %); contra consultas crudas independientes sobre la MISMA población: `PregCheckDue` 143 = 143, `DryOffDue` con `hoy` 10/01/2027 199 = 199, `PossiblyInWrongGroup`, `MilkedGroupNumber` y `CMSDaysSinceLastMilking` 0 diferencias en 1.913, `LastIdTime` 0, corte confirmado 0 de 626.
    * **LECCIÓN DE MEMORIA (corrige y completa la de la 3b)**: el espacio de trabajo del SQL de la PC de desarrollo NO es fijo: con la PC libre `sys.dm_exec_query_resource_semaphores` dice ~1 GB y todo corre en décimas de segundo; con la PC apretada (Windows comprime memoria, `process_physical_memory_low = True`) baja a **8 MB**, el máximo por consulta es el 25 % (2 MB) y **ni siquiera la consulta base de un informe de un solo campo (2,5 MB)
       corre**: espera sin tope en `RESOURCE_SEMAPHORE`. Lo que costó: un bloque de «ordeños por día» en dos niveles de `GROUP BY` pidió 3,5 MB y trabó la corrida (se partió en dos agregados simples). **Antes de culpar al bloque, mirar `ver_memoria_sql`: `target_memory_kb` y `available_memory_kb` de la fila 0.** `plan_memoria.py` (`SET SHOWPLAN_XML ON` + `SerialRequiredMemory`) dice cuánto pide cada campo.
    * **Pendiente**: comparar los ⚠ con una exportación de DelPro; el valor de `ObjectType` (99) es de la base de La Ponderosa y en otro tambo puede ser otro número (la columna quedaría «sin traer»); ampliar a 4 ordeños si algún tambo tiene 4 sesiones por día; los 75 campos que quedan (hechos en la tanda 5, ver abajo).
  * **Tanda 5 (25/11/2026, `tests/test_informes_tanda5.py`): el catálogo pasó de 165 a 258 campos.** Pedido: «seguí con los 75 campos que faltan». De los 75 nombres de DelPro, **65 quedaron definidos** (93 campos del catálogo: los que llevan parámetro son uno por valor; 4 nombres son alias de campos que ya estaban) y **10 NO se definen a propósito**. **Resultado con la base real: de los 61 informes del tambo, 22 salen completos (antes 13)**,
    39 parciales; los campos de DelPro distintos que faltan bajan de 75 a **10** (los de abajo). Las fórmulas salen de `DDMReportItem.Expression` y de las FUNCIONES que DelPro tiene en la base (`dbo.GetMilkSlopeLastSevenDays`, `dbo.CowsToBeSortedToday`, `dbo.GetYieldInLastVisit`, `dbo.GetAnimalSelectionsNames`, `dbo.GetTotalYieldInLactation`): **el usuario de solo lectura SÍ las puede ejecutar**,
    así que varios campos se compararon contra la propia función de DelPro (ver abajo). **Hallazgos:**
    1. **Un mismo nombre existe en varias clases de DelPro** (`Name` de la finca y de otras clases, `DIM` de la reproducción y de un control lechero, `LactationNumber`, `GroupNumber`): el importador ahora lee la **clase del ítem** (`it.ReportClass AS ClaseItem` en la lectura de columnas, traducida con `datos["clases"]`) y `ALIAS_DE_ITEMS` dice qué `(nombre, clase)` ES otro campo del catálogo con otro nombre:
       `DIM` y `LactationNumber` de la reproducción = `CurrentDIM` y `CurrentLactationNumber`, `GroupNumber` del rodeo = `AnimalGroupNumber`, `Name` de la finca = `FarmName`. Sin la clase no se adivina. También `ReproductionInfo.DIM` y `ReproductionInfo.DSLC` pasan a `ALIAS_DE_RUTAS` (para los filtros) y las propiedades nuevas de la reproducción
       (`DaysSinceLastHeat`, `PregnancyCheckNumber`, `LastHeatDate`...) se agregaron a la lista de los que tienen el mismo nombre y el mismo dato.
    2. **`CurrentDIM` no seguía la fórmula de DelPro** (`ReproductionInfo.DIM`): contaba SIEMPRE hasta hoy. DelPro cuenta hasta el secado en una vaca seca y hasta la salida en un animal que salió (y da 0 sin lactancia: **acá queda vacío a propósito**, porque los informes guardados acotan a las vacas con «Días en ordeño ≥ 0» y con 0 entrarían las terneras y la recría). Corregido: **60 de 60 vacas secas coinciden con `HistoryAnimalLactationInfo.DriedDay`** (lo que DelPro guarda); los animales que salieron siguen la fórmula
       y no se pudieron comparar con un dato suyo. Queda `verificado=True` (las vacas en ordeño no cambiaron: 1664 de 1665 contra `AnimalDaily.DIM`). `ExitType` 6, 7 y 8 son las tres salidas de la base (6 = descarte: todas con motivo «DESC. X…», 1.014 con decisión de descarte).
    3. **ERROR de la tanda 3b/4 encontrado y corregido: tres bloques unían `HistoryAnimalLactationInfo` con el OID del animal.** Esa tabla cuelga del `HistoryAnimal`, y su OID **no es el del animal en 2.344 de los 11.548 históricos** (71 de las 3.708 vacas con lactancia): `insem_lact` (`NumberOfInseminations`), `lact_ant` (`PrevCalvingDate`) y `lact_1` (`AgeAtFirstCalving`)
       leían la lactancia de OTRO animal (en esas 71 vacas el inicio de la lactancia en curso coincidía en 0 de 71; ahora 71 de 71). Nuevo bloque `historia` (`HistoryAnimal.ReferenceId` = el animal, sin repetidos) y esos tres pasan por él, como la función `dbo.GetTotalYieldInLactation` de DelPro. **El mismo error estaba FUERA de los informes y se corrigió el 25/11/2026 (nota en «Trampas del esquema DDM»):**
       `app.py::_tablero_dias_abiertos` y `reproduccion.sql_prenez_por_del` (`JOIN BasicAnimal b ON b.OID = h.Animal`): ahora pasan por `HistoryAnimal`.
    4. Otros datos de la base: `LowYield` de DelPro = la columna `LowYieldAlarm`; el `DateAndTime` de un ordeño es su `BeginTime` (el historial no lo trae); `EventInsemination.Breeder` es el `Oid` de `User` y de ahí al `PermissionPolicyUser.UserName` (el `DDMUserName`); **el índice de último celo se REINICIA con cada parto**, como el de la inseminación; cada animal tiene SIEMPRE **dos reglas** de separación manual
       (la 1.ª y la 2.ª por número: `dbo.CowsToBeSortedToday`) y **todas las de la copia del 20/11/2026 están vencidas** (se probaron con un «hoy» anterior); `dbo.GetAnimalSelectionsNames` corta **cada nombre a 30 letras** (usa `NVARCHAR` sin largo): acá van completos; `MilkTest.FatProt` no está cargado en ningún control de La Ponderosa (0 de 17.829).
    * **Los 93 campos nuevos** (todos ⚠): **finca y rebaño (6)** `HerdIdentifier`, `HerdLocation`, `HerdOwnerID`, `FarmLocation`, `FarmIdentifier` (se asume `AnimalFarm.GUID`: no es columna), `FarmName`; **reproducción (10)** `CurrentDSLC`, `DaysSinceLastAbortion`, `DaysSinceLastPregnCheck`, `LastHeatDate`, `DaysSinceLastHeat`, `LastInseminationNumber`,
       `LastInseminationSemen`, `InseminatedByUser`, `PregnancyCheckNumber`, `LatestFatProt`; **por lactancia (12)** `DaysDry`, `DaysOpenInLactation` y `DaysPregnantInLactation` de la lactancia 1 a 4 (parámetro `LactationNumber`); **salud (6)** `BodyScore` (la condición corporal CARGADA A MANO, no la cámara), `LatestHealthEventDate` (5 tipos de evento),
       `DumpMilkDaysRemaining`, `IsHealthCheckEventInCurrentLactation`, `LatestHealthCheckEventResult`, `AnimalSelectionsNumberItem`; **ordeño (21)** `CMSAvgMilkFlowYesterday`, `CMSNumberOfMilkingsYesterday`, la retirada forzada de ayer y de hoy y el bloqueo anulado de ayer en algún ordeño, `MilkingDaysLast7Days`, `MilkingDaysInLactationPeriod`, `MilkingsLast24Hrs`, `MilkingsPrev24Hrs`, `MilkYieldLast24Hrs`,
       `LastMilkTime`, `CMSLowYieldLastMilking`, `IdTimeLastMilking`, `YieldInLastVisit`, `MilkSlopeLastSevenDays` (+ `Percentage`), `AnimalPeakYield`, `TotalYieldInLactationPeriod`, `TotalLifetimeYield`, `CMSDoNotMilk`, `CMSDontMilkForever`; **por número de ordeño (30)** el flujo de 0 a 15, 15 a 30, 30 a 60 y 60 a 120 s (ayer y hoy × ordeños 1 a 3 = 24), el flujo bajo de ayer (3) y el puesto de hoy (3);
       **separación manual (8)** `CMSSort_Iso`, `CMSSortTodayOrLater`, `CMSSortCowDays`, `SortToday` y, por regla 1 y 2, `IsForeverForSort` y `StartTimeForSort`. Los que usan **el reloj de la PC** (`GETDATE()`, el `Now()` de DelPro): descarte de leche, ordeños y leche de las últimas 24 horas, leche baja del último ordeño, identificación y kilos de la última visita, «no ordeñar»: en una copia vieja de la base salen vacíos.
    * **NO se definen (10 nombres de DelPro, y por qué):** `AvgDailyYieldDates` (las fechas, desde = hasta = 15/09/2026, están FIJAS dentro de la columna); `YieldFirst2MinTodayMilking` y `YieldFirst2MinPercentageTodayMilking` (DelPro los calcula de la curva de flujo y no los guarda: ni `YieldFirst2Minutes` ni `FlowExist` existen en la base); `InseminationDueAbortedOrNotPregnant` (depende de `InseminationDue` →
       `ExpectedInseminationDate`, con ajustes de la finca y propiedades calculadas, y de dos banderas que no se guardan); `AllConcentrateFeedsConsYesterday` y `…Perc` (la base no tiene comederos individuales: las tablas están vacías, no hay con qué comprobar qué alimento cuenta como «concentrado»); **las cuatro columnas que el CLIENTE armó él mismo en DelPro** (`Reloteo`, `BCS Racion`, `BCS Secado`, `BCS DEO Vc`: `IsUserDefined`,
       categoría «SOP Filter», reglas «si… entonces…» con sus umbrales y etiquetas): no son campos de DelPro; para traerlas haría falta un lenguaje de fórmulas con condiciones en LactIA (el de la Fase 2 solo hace cuentas).
    * **Supuestos (todos ⚠, dichos en la nota de cada campo):** una regla de separación está «vigente» si tiene alguna fecha y su fin es nulo o posterior a hoy (`IsActive` no es columna; es lo que hace `dbo.CowsToBeSortedToday`); `HerdOwnerID` = `Herd.OwnerID` (DelPro lo llama `OwnerIDValue`); `HealthCheckResult` 0 = «Healthy» (los 1.849 chequeos valen 0) y otro código se muestra «Código N»;
       `CurrentDSLC` se detiene solo con un descarte (`ExitType = 6`); `DaysSinceLastHeat` no distingue la salida temporal (no hay ninguna en la base); la fecha y hora de `LastMilkTime` e `IdTimeLastMilking` van como texto porque un campo de fecha muestra solo el día; si dos condiciones corporales caen en el mismo segundo DelPro promedia y acá se toma una.
    * **Verificado contra la copia local del 20/11/2026** (cada campo contra una consulta cruda INDEPENDIENTE, o contra la función de DelPro, sobre 20 a 60 animales elegidos para ejercitar cada rama): `CurrentDIM` 14/14 en ordeño, 14/14 secas, 14/14 que salieron y 8/8 sin lactancia; `NumberOfInseminations` y `PrevCalvingDate` 40/40 en las vacas con otro OID de historial; días abiertos y de preñez por lactancia **21/21 y 26/26 contra `OpenDays` y `PregnantDays`
       que DelPro guarda**; días en seca 40/40; `PregnancyCheckNumber` 40/40; `LastInseminationNumber`, el semen y el usuario 37/37; la condición corporal a mano 40/40; el último evento de salud 40/40; las listas de animales 80/80 contra `dbo.GetAnimalSelectionsNames` (salvo los 30 caracteres); descarte de leche 30/30; la finca 6 × 20/20; los 15 flujos por tramo y flujo bajo 40/40, el puesto 20/20; el promedio, la cantidad, la retirada forzada y el bloqueo de ayer 40/40;
       la pendiente (+ porcentaje) 40/40 contra la regresión hecha en Python; `TotalYieldInLactationPeriod` 40/40 contra `dbo.GetTotalYieldInLactation`; `YieldInLastVisit` 40/40 contra `dbo.GetYieldInLastVisit`; las ventanas de 24 horas, el último ordeño, la leche baja y «no ordeñar» 40/40 con el reloj en 19/11 20:00; y la separación, con un «hoy» donde sí hay reglas vigentes (01/06 y 18/11/2026):
       **`IsForeverForSort` y `StartTimeForSort` de las reglas 1 y 2 coinciden 19/19 y 24/24 con las funciones `dbo.IsForeverCowsToBeSortedToday` y `dbo.StartTimeCowsToBeSortedToday`**, y los otros cuatro 19/19 y 24/24. **No se pudo probar con datos**: `LatestFatProt` (sin datos), `DumpMilkDaysRemaining` y los de «últimas 24 horas» con el reloj real (se probaron con un reloj fijo), `IdTimeLastMilking` con hoy real.
    * **LECCIÓN DE MEMORIA (de nuevo):** la PC de desarrollo volvió a tener **8 MB** de espacio de trabajo para consultas (`target_memory_kb` 8.040, `committed_target_kb` ~338 MB de un máximo de 3,9 GB: Windows lo apretó) y **ninguna consulta completa corre** (la base de un informe pide 2,5 MB y el máximo por consulta es 2 MB). Lo que sí sirvió para verificar: **restringir el informe a 20 animales con `Number` «es uno de»** (el optimizador usa búsquedas por clave y la consulta pide poco: 0,1 s),
       el plan de cada campo con `SET SHOWPLAN_XML ON` (los 97 compilan) y las funciones de DelPro. **Dos bloques tardaban de más y se aliviaron:** «leche baja en el último ordeño» recorría los 826.000 ordeños (120 s): ahora mira el último ordeño que apunta el índice (`lc.LowYieldAlarm` del bloque `ult_visita`), y los días con leche de la lactancia usan un lazo por fila (`INNER LOOP JOIN`).
       **Los campos completos sobre toda la población NO se midieron en esta PC**: falta probarlos con memoria o en SERVER-DELPRO. Una consulta con `FOR XML … .value()` falla en `sqlcmd` sin `-I` (`QUOTED_IDENTIFIER`): `AnimalSelectionsNumberItem` anda desde la aplicación (`pyodbc` lo trae activado), no desde `sqlcmd` a secas.
    * **Efectos y cosas que quedan:** el prompt de «Describí el informe» crece de ~4.700 a ~7.100 tokens (258 líneas de campos); **su regla 2 está desactualizada** (dice «no existe un campo en ordeño» y `InMilk` existe desde la tanda 1): pendiente de corregir; el cliente de DelPro sigue sin exportar «Prod. x lactancia» para aceptar la Fase 0; los 10 campos de arriba son lo único que quedaba de la lista (ver la tanda 6).
  * **Tanda 6 (28/11/2026, `tests/test_informes_tanda6.py` y `tests/test_informes_reglas.py`): de esos 10 quedan 3.** Pedido: «podremos buscar esos campos» → «hacelo». La tanda 5 los dio por perdidos sin ver que DelPro tiene en la base fórmulas que sirven.
    1. **Leche en los primeros 2 minutos**, kg y % del ordeño, de hoy y de ayer, ordeños 1 a 3: **12 campos, el catálogo queda en 270**. La fórmula está en `DDMReportItem` (ítem 310 `YieldFirstTwoMinutes`: flujo 0-15 s × 0,25 + 15-30 × 0,25 + 30-60 × 0,5 + 60-120; ítem 285 el %, solo con leche) y el procedimiento `ChiHtmlKPI` hace la misma cuenta. DelPro no pide leche para los kg (sí para el %) y toma el mayor si hay dos ordeños con el mismo número.
    2. **Campo calculado «reglas»** (`informes_reglas.py`) para las columnas que el tambo armó en DelPro (`Iif` de varias ramas): el texto se lee con el analizador de los filtros y sale un `CASE` con campos del catálogo y literales seguros (nada del texto se copia tal cual; sin «@», porque el motor reemplaza `@HOY`). El resultado es texto (un número se escribe como texto, verdadero/falso «Sí»/«No»), agrupable; acepta y/o/no, comparaciones, «es uno de», «entre», «con dato» y un sí/no solo. Los vacíos se tratan como en SQL (sin el dato no cumple ni «≤» ni «no ≤»: cae en el resultado final); **única diferencia con DelPro, resuelta en `EN_REGLAS`**: dentro de una regla, `CurrentDIM` sin lactancia vale 0.
    3. **Campo calculado «promedio_leche»**: el promedio de `AnimalDaily.TotalYield` entre dos fechas, solo días con leche y sin pedir `IsYieldValid` (como `AvgDailyYieldDates`); cada campo tiene su bloque; hasta 3 años.
    * **El importador** arma los dos solos: la consulta de columnas pide `FormulaPropia` (solo de ítems `IsUserDefined`) y las fechas salen de los parámetros `FromDate`/`ToDate` (ticks de .NET). Grupos, orden, resúmenes y filtros sobre esas columnas se traen; una repetida es un solo campo; tope 10; si una regla no se puede, queda en «faltan» con el motivo. **Las reglas se COPIAN al traer: si cambian en DelPro hay que volver a traer el informe** («Traer los elegidos» no pisa uno guardado con el mismo nombre).
    * **Pantalla:** cada tipo se edita en su cuadro (reglas: el texto, validado por el servidor, con sus resultados posibles; promedio: dos fechas y nombre automático; botón «ƒ Leche promedio entre fechas»). `/api/informes/formula` acepta `tipo`.
    * **Quedan sin traer:** `InseminationDueAbortedOrNotPregnant` (las marcas `ForInseminationDueAborted`/`NotPregnant` no son columnas: habría que deducirlas de abortos y diagnósticos y comparar con una exportación) y `AllConcentrateFeedsConsYesterday`/`…Perc` (ninguna de las tres bases tiene consumos de alimento).
    * **Resultado y verificación (copia local del 20/11/2026):** de los 61 informes del tambo que se pueden traer salen **33 completos (antes 31)**. Primeros 2 minutos **240 de 240** contra una consulta cruda (20 animales, 17 y 18/11); las 4 reglas **80 de 80 + 6 de 6** (vacas cerca del secado) contra un evaluador aparte con los valores de cada campo; promedio del 01 al 15/11 **20 de 20**; SQL Server compila las consultas de los 5 informes (hasta ~57.000 caracteres). **Sin probar:** esos informes sobre toda la población (el SQL de la PC de desarrollo tenía ~7,5 MB para consultas: de esos 5, uno solo devolvió datos, acotado a 6 animales; otro corrió con su propia condición sin ningún animal en el resultado, y tres no corrieron ni acotados) ni contra un informe exportado de DelPro (todo lo nuevo lleva ⚠ salvo las reglas que solo miren campos comparados).
    * De paso: `tests/js/pantalla_informes.js` normaliza CRLF al leer la plantilla (con `core.autocrlf=true` un `pull` la deja con CRLF y `test_informes_pagina` y `test_informes_tema_impresion` fallaban).
  * **Tanda 7 (30/11/2026, `tests/test_informes_tanda7.py`): los informes de FÁBRICA de DeLaval.** Pedido: «pongamos foco en los campos que falta de delaval». Punto de partida (copia del 20/11/2026): 95 informes de animales de fábrica, **1 completo**, 173 nombres de campo sin definir. Se sumaron los que tienen datos: **catálogo 270 → 462**.
    * **Son otro campo con otro nombre** (`ALIAS_DE_ITEMS`/`ALIAS_DE_RUTAS`): `BreedingState` y `DSLC` de la reproducción, `GroupName` del rodeo, `CMSNumberOfMilkingsToday` y `RelativeConductivity{Today,Yesterday}Milking{1-4}`.
    * **Ficha (12):** `Name`, `Breed`, `Type`, `OfficialRegNo`, `AgeInYears`, `AgeInYearsAndMonths`, `IsCulled`, `ToBeCulledInternal`, `ManualRationControl`, `IsInseminated`, `ExpectedPregnancyCheckDate`, `CMSIsMilkingGroup`. **`Type`: los nombres se deducen de los datos** (203 vaca, 202 vaquillona, 201 ternera, 200 hembra nacida muerta, 101 ternero, 100 macho nacido muerto); **102, 104 y 401 se muestran «Código N»: falta que el tambo los confirme**.
    * **Ordeño (104):** el 4.º ordeño (bloques `ord_ayer4`/`ord_hoy4`), alarmas, conductividad y producción relativa de los ordeños 1 a 4 (`alarmas_ayer`/`alarmas_hoy`, aparte para no agrandar los de siempre), promedios de 7 días por número de ordeño, medidas de todo el día y las que miran el reloj (último ordeño, 48 h, `dbo.GetRelativeYieldLastMilkings` rehecha en SQL).
    * **Historia (76):** leche y promedio por mes de dos años (48; **se asume que `YearOffset` cuenta años para atrás**), pico y días al pico de las lactancias 1 a 5, descartes, condición corporal anterior y a mano, toro y facilidad de parto, días abiertos... **`MeatWaitDaysRemaining` asume que `MeatWaitEndDate` es la columna `NotSlaughterEndDate`.**
    * **Importador:** `Campo.clases` (una columna de otra clase no es ese campo: el `Name` de un medicamento no es el nombre del animal); `Campo.valores_comunes` («vaca» en un pedido a la IA no es una condición olvidada de `Type`); «Número ≥ 1 / > 0 / <> 0» no se traduce porque acá se cumple siempre; **un «distinto de» sobre una lista cerrada ahora es «es uno de los demás»** (antes no se traía; en el filtro de la lista sigue sin traerse si dejaría afuera a los sin dato); `Group.CMSIsMilkingGroup`.
    * **Resultado:** de fábrica **18 completos (antes 1)** y **40 con todas sus columnas** (1.069 de 1.331 columnas); del tambo, sin cambios (33 completos).
    * **Verificado contra la copia local** (cuentas aparte sobre los registros crudos, 20 animales): ficha 300/300, ordeño 2.320/2.320, historia 1.572/1.572; los 192 campos nuevos compilan en la base; de los 40 informes de fábrica sin campos faltantes **corrieron 39 acotados a 20 animales** (`CMSDurationAndFlows` pide 5,5 MB y no entra en la memoria de esta PC). **Sin probar:** sobre todo el rodeo, ni contra un informe exportado de DelPro (todos ⚠).
    * **Faltan:** `AnimalNote`; la reproducción con los plazos del tambo (16 nombres), las indicaciones de ordeño y apartado (20); actividad (25), comederos (21) y salud CHI y varios (8), casi todos sin datos en las copias locales. **La traba más grande que queda en los de fábrica son las condiciones con «o» (30 informes).**
    * La prueba de pares de agrupación del catálogo ahora prueba cada par con una columna: cruzarlos además con todas las tandas de columnas llevaba la suite a más de 10 minutos.
  * **Condiciones con «o» (30/11/2026, `tests/test_informes_o.py`).** Pedido: «seguí con las condiciones con «o»».
    * **Definición:** una condición puede ser un grupo `{"o": [alternativa, ...]}`: se cumple si se cumple alguna alternativa, y cada alternativa es una lista de condiciones que se cumplen todas. No hay grupos adentro de grupos. Topes: `CONDICIONES_MAX` 10 (un grupo cuenta una), `ALTERNATIVAS_MAX` 12 y `HOJAS_MAX` 60 comparaciones en total. El motor arma `((a AND b) OR (c))` y vale igual para la lista, los resúmenes, el gráfico y los envíos. **Todo lo que mire qué campos usa un informe tiene que pasar por `informes_motor.hojas_de_condiciones`.**
    * **Importador:** un término con «o» de un filtro de DelPro se reparte en esa forma (los «y»/«o» anidados se distribuyen, con tope de 64) y **entra entero o no entra** (media «o» mostraría menos animales). Una alternativa que se cumple siempre saca el grupo; una sola alternativa queda como condiciones sueltas; las reglas de «sin dato» del filtro de la lista se miran por alternativa.
    * **Pantalla:** «+ Grupo «o»», alternativas separadas por «o» y sus condiciones por «y» («+ y», «+ o (otra alternativa)»); el papel, el gráfico y el Excel dicen «Alguna de estas: … — o — …». El selector de campo de una condición quedó con ancho fijo (antes el bloque se estiraba hasta la etiqueta más larga del catálogo). «Describí el informe» (IA) sigue armando solo «y».
    * **Resultado (copia del 20/11/2026):** de fábrica **28 completos (antes 18)** y del tambo **36 (antes 33)**.
    * **Verificado:** los 13 informes completos con «o» devuelven **los mismos animales** que su filtro de DelPro evaluado aparte en Python (el de servidor como SQL y el de la lista como DevExpress en memoria), con muestras de 80 y 400 animales: 0 diferencias. Sin probar sobre todo el rodeo.
    * **Falta:** las fechas relativas («no», «sin dato» y las rutas `PregCheckDue` se hicieron después, ver abajo).
    * De paso: en `test_informes_api` la base de mentira atiende solo al hilo de la prueba (el calentamiento que arranca al importar `app` la hacía fallar de vez en cuando).
  * **Filtros «por hacer», «sin dato», «con dato» y «no» (30/11/2026, `tests/test_informes_filtros.py`).** Pedido: «dale con los campos esos y seguí avanzando».
    * **Motor:** tres operadores más. `sin_dato` y `con_dato` no llevan valor (`(expr) IS [NOT] NULL`); `no_en` («no es ninguno de») lleva una lista, como `en` (números y textos) y, como todo operador de SQL, deja afuera a los vacíos. Se arman a mano en la pantalla (un sí/no no ofrece «sin dato»: nunca queda vacío); «Describí el informe» (IA) sigue con los de antes.
    * **Importador:** «no (…)» se reescribe con la lógica de siempre (`_normalizar`: De Morgan, «no entre» = menor o mayor, «no es uno de» = `no_en` o, en una lista cerrada, «es uno de los demás»); «distinto de» un texto libre ahora es `no_en`; un sí/no suelto («[InMilk]», «Not [InMilk]») se entiende.
    * **`ReproductionInfo.PregCheckDue`, `DryOffDue`, `LastCalvingDate` y `LastDryOffDate` se traducen.** La idea de que la fecha del último parto de la reproducción era otro dato era vieja: `AnimalReproductionInfo` no tiene esa columna y su fórmula (`DDMReportItem`) es la del índice de últimos eventos, igual que el campo de acá. Una ruta que no se comparó sigue sin traducirse y lo dice sin afirmar que sea distinta.
    * **Un «sin dato» solo se traduce donde el vacío de acá es el de DelPro** (`informes_delpro.VACIOS_COMO_DELPRO`, comparado fórmula por fórmula; el secado esperado además contra los datos: 1.608 animales con fecha en las dos cuentas y 9.342 en ninguna, 0 diferencias). Un «con dato» que no sobra, igual. En los demás campos queda dicho. **Agregar un campo a esa lista pide comparar su fórmula**: los «Días en ordeño» vacíos de acá valen 0 en DelPro (`VALOR_DE_DELPRO_SI_VACIO`).
    * **El filtro de la lista (en memoria) y los vacíos:** un «menor que», un «distinto de» o un «no es uno de» también lo cumple un animal sin dato. En un campo comprobado ahora se copia con un grupo `{"o": [[sin_dato], [condición]]}`; en «Días en ordeño», según si el 0 de DelPro cumple o no. Adentro de un «o» sigue sin traerse.
    * **«Producción de leche de ayer»** quedó como DelPro (`TotalYield > 0`): un día sin leche se ve vacío, no 0.
    * **Sin hacer, a propósito:** el resultado del chequeo «Healthy» sigue sin traducirse (que sea el código 0 es una suposición, tanda 5); las fechas relativas (`IsOutlookInterval…`, `DDMToday()`) siguen como las dejó el usuario.
    * **Resultado y verificación** (copia del 20/11/2026; incluye los campos de abajo): completos **47 de los 61 del tambo** (antes 36) y **36 de los 95 de fábrica** (antes 28). Los 19 que pasan a completos devuelven **los mismos animales** que su filtro de DelPro evaluado aparte en Python (muestras de 80 y 400 animales y, donde daban cero, los que LactIA devuelve sobre todo el rodeo): 0 diferencias. En 6 de ellos la copia local no tiene ningún animal que cumpla: ahí solo se vio que no sale ninguno de más. La pantalla se miró en el navegador con datos de ejemplo.
  * **La reproducción con los plazos del tambo (30/11/2026, `tests/test_informes_repro_plazos.py`).** 9 campos (catálogo 462 → 471): días para el control de gestación, parto por atender, en ventana de celo, control de retorno al celo por hacer, fecha, días y «por empezar» de la ración preparto, abierta pasada la espera voluntaria y fresca en la espera. Son las fórmulas de `DDMReportItem` y los plazos de `ReproductionSetting` (bloque `ajustes`: códigos 0, 2, 8, 9, 11, 12, 15 y 16, el mapa de `parametros.py`; con su casilla de activo donde DelPro la mira). Un animal sin rodeo no cumple ninguno (en DelPro la finca queda vacía).
    * La ración preparto (ajuste 8) está **inactiva** en La Ponderosa: sus tres campos salen vacíos, como en DelPro.
    * **Verificado:** los 9, animal por animal, contra una cuenta aparte en Python escrita desde las fórmulas de DelPro (6.163 animales, con «Calcular al» el 20/11/2026 y el 11/10/2026): 0 diferencias. Falta compararlos con lo que muestra DelPro (⚠).
    * **Faltan** los que usan cuentas que DelPro no guarda como fórmula (`CalculatedExpectedHeatDate…`: celo esperado, inseminación por hacer, celo por controlar) y `CullingDue` (no se sabe qué ajuste es su plazo).
  * **La suma de un sí/no (30/11/2026).** Pedido: «seguí con los resúmenes múltiples», propuesto como la traba de 3 informes del tambo. **Ese diagnóstico estaba mal:** no los frenaba llevar dos resúmenes en una columna sino que DelPro les pone **suma a columnas sí/no** (allá son verdadero o falso).
    * `informes_motor.resumenes_de(campo)`: un sí/no (texto con la lista «No», «Sí»; también unas reglas que solo dan eso) admite `sum` —cuántos dicen «Sí»— además de `count`. La columna del resultado lleva `si_no` y se llama «Cantidad de «Sí»» en la pantalla, el Excel («Sí 12»), el mensaje programado y «Se lee así» (`informes_motor.nombre_resumen`).
      El prompt de la IA no cambió. La pantalla reconoce las reglas sí/no por su fórmula (`reglasSiNo`, la misma cuenta que `_de_reglas`; si no, borraba la suma de un informe traído).
    * **Varios resúmenes por columna sigue sin hacerse:** en los informes de animales del volcado hay un solo caso (1227: el Nº de lactancia con promedio en el total y suma en los grupos) y a ese lo frenan además otras cosas.
    * **De paso, un error que ya estaba:** «Alarma de leche baja en el último ordeño» no se podía contar ni agrupar (el campo llevaba un `EXISTS`: errores 130 y 144 de SQL Server). Ahora compara con la última alarma del animal, calculada en un bloque (`alarma_baja`). **Un campo no puede llevar una subconsulta en su expresión** (hay una prueba).
    * **Resultado y verificación** (copia del 20/11/2026): completos **50 de los 61 del tambo** (antes 47; 154, 210 y 1239; ningún otro informe cambia; de fábrica, 36 igual). En esos 3, cada cantidad de «Sí» es igual a agrupar por el campo y contar, y a contar la lista donde no se corta (10 columnas, 0 diferencias); la alarma da lo mismo que la forma anterior animal por animal en 4 momentos
      (poniendo esa hora en lugar de `GETDATE()`; 1.873 animales, 782 «Sí»); SQL Server acepta las 1.877 combinaciones de campo y resumen y los 87 grupos. **Sin comprobar:** qué número muestra DelPro en esa suma (se supone que cuenta los «Sí»).
  * **Los ajustes de ordeño de cada vaca y hasta 60 columnas (30/11/2026, `tests/test_informes_ajustes_ordeno.py`).** Pedido: «dale, seguí con los informes que faltan».
    * 13 campos (catálogo 471 → 484): inicio, fin e intervalo mínimo de «no ordeñar», «desechar la leche» y «tratar» (ahora, inicio y fin) y los 4 códigos de recordatorio. Fórmulas de `DDMReportItem`; datos de `AnimalTreat` y de `CMSAnimalMilkConfig` (se une por `AbstractAnimalConfig`, **no** por el OID de `AnimalTreat`: coinciden algunos números de casualidad).
      Las fechas se ven si no terminaron antes del comienzo del día de ordeñe de «Calcular al» (`MilkingDayStartTime`, que se toma como `FarmSetting.DayshiftHour` de la finca: **supuesto**, en La Ponderosa vale 0). Los filtros `CMSMilkConfig.CMSDoNotMilk` y `.CMSDumpMilk` se traducen.
    * `COLUMNAS_MAX` 40 → 60 (el informe más ancho de la base, el 158 del tambo, tiene 49). **El 158 es lento:** en la PC de desarrollo la lista tarda 86 a 101 s con sus 48 columnas (60 a 70 s con 40); el límite de consulta es de 180 s. Sin medir en el servidor.
    * **Resultado y verificación** (copia del 20/11/2026): completos **51 de los 61 del tambo** y **39 de los 95 de fábrica** (78, 124, 125 y 158; ningún otro informe cambia). Los campos, contra una cuenta aparte en Python sobre las filas crudas: 6.163 animales en dos momentos, 0 diferencias; los filtros de 124 y 125 devuelven los mismos animales. Falta compararlos con lo que muestra DelPro (⚠).
    * **Lo que queda necesita una decisión o datos que no hay:** del tambo, 5 solo por «incluir descartados», 147 («Healthy» = código 0, sin confirmar), 190 y 1236 (fechas relativas, que el usuario dejó), 200 y 1227. De fábrica, casi todo es actividad y comederos sin datos en la copia, cuentas que DelPro no guarda como fórmula y los límites de conductividad (89 a 92), que no están en la base.
  * **Fechas relativas, «incluir descartados» dado por bueno y «Healthy» (30/11/2026, `tests/test_informes_fechas_relativas.py`).** Pedido: «dalos por completos, hacé las fechas relativas, healthy seria sano».
    * **Fechas relativas:** el valor de una condición de fecha puede ser `dia+N` (el día de «Calcular al» más N días) o `semana+N` (el lunes de su semana más N semanas; la semana va de lunes a domingo), con N de hasta 3 cifras. Se calculan en cada corrida (`informes_motor.es_relativa`), así un informe guardado o programado no envejece: en un envío, «Calcular al» es el día del envío.
      Los textos (hoja impresa y Excel) dicen la fecha concreta y su relación, p. ej. «mar 01/12/2026 (1 día después de «Calcular al»)», nunca «hoy» ni «ayer»; `textoRelativa` (pantalla) y `relacion_con_calcular_al` (servidor) tienen que coincidir (hay una prueba). En la pantalla, una condición de fecha elige «Fecha» o «Según «Calcular al»». «Describí el informe» (IA) no cambió.
    * **Importador:** `IsOutlookIntervalToday`, `…Tomorrow` y `…LastWeek` (la semana calendario anterior, lunes a domingo, como DevExpress con la configuración regional es-AR: **supuesto** sobre la PC de DelPro) y `DDMToday()` como valor. Otras funciones siguen sin traerse.
    * **«Incluir descartados» ya no deja «parcial» un informe** (decisión del usuario; sigue sin compararse con DelPro): es un dato («info») y no queda en la nota de origen. **«Healthy» = «Sana»** (código 0, confirmado por el usuario): `LatestHealthCheckEventResult.equivale`.
    * **Un informe lento que se arregló:** los nombres del último diagnóstico (tratamiento, diagnóstico, categoría, ubicación) se unen por clave (`LEFT LOOP JOIN` en `_bloque_salud`). Sin eso, pedir el tratamiento dejaba el informe 190 (5 vacas) sin terminar en 180 s en la PC de desarrollo (ahora 3 s), y vacunas y sincronización sobre todo el rodeo, sin terminar en 60 s (ahora 2 s). **Todos los campos de diagnóstico juntos sobre todo el rodeo siguen sin entrar en la memoria de esta PC** (sin medir en el servidor).
    * **Resultado** (copia del 20/11/2026): completos **59 de los 61 del tambo** (antes 51) y **40 de los 95 de fábrica** (antes 39: suma el 110). Quedan del tambo 200 (una cuenta que DelPro no guarda) y 1227 (concentrados sin datos y un resumen).
    * **Verificado:** 190, 1236, 110 y 147 devuelven los mismos animales que su filtro de DelPro evaluado aparte en Python (las fechas relativas y «Healthy» calculados ahí) en 4 a 6 «Calcular al»: 0 diferencias. La pantalla se miró en el navegador con datos de ejemplo (también en ancho de celular).
    * **No corren en la PC de desarrollo** (pasan los 180 s; SQL tiene 7 MB de memoria de trabajo): 147, 1236, 179, 1243 y la lista de 188 y 213. No es por esta tanda: la consulta es idéntica a la anterior (en el 147 cambian solo las pistas del diagnóstico, y la anterior tampoco termina en 120 s). **Probarlos en SERVER-DELPRO**; si ahí tampoco, falta ajustar sus consultas.
  * **La pantalla sin la lista de campos (01/12/2026).** Mientras `/api/informes/campos` no contestaba (o si fallaba), tocar «+ Condición» o abrir un informe con condiciones rompía la pantalla, y traer un informe de DelPro o quitar una columna le borraba los resúmenes y los grupos. Ahora, sin la lista (`hayCatalogo()`), la franja de filtros muestra en lugar de las condiciones y sus botones que se está cargando, o el motivo de la falla y «recargá la página (F5)»; el informe se calcula igual con sus condiciones y `normalizar` no toca nada.
  * **Tema claro e impresión de la pantalla de informes (24/11/2026, `tests/test_informes_tema_impresion.py` y `tests/js/informes_tema_impresion.test.js`).** Pedido del usuario: «imprimir el reporte y el tema claro».
    * **Tema: se elige en UN SOLO LUGAR, el botón ☀️/🌙 del encabezado de la app** (26/11/2026, pedido del usuario: «el tema claro o oscuro debe ser en un solo lugar, los reportes deben tomarlo del ecosistema»). Informes tuvo botón y clave propios (`lactia.informes.tema`) y quedaban dos temas que no se
      enteraban uno del otro: **ya no hay botón ni se escribe nada**. Lee `localStorage` `lactia-tema` (la clave de `index.html`), la aplica antes de pintar con el `<script>` del `<head>` y escucha el evento `storage`, así que cambia al instante en el marco del menú y en otra pestaña. Sin nada guardado o sin
      almacenamiento, oscuro como la app. Un cambio que llega a mitad de una impresión se aplica al terminar. **Una pantalla nueva con tema tiene que hacer lo mismo, no sumar otro botón** (login sigue al sistema operativo; check-list, bitácora y TV tienen colores fijos y no leen la clave). **Todo color de una regla sale de una variable** definida en dos bloques, `:root` (oscuro) y `:root[data-theme="light"]`;
      los grises, bordes y textos claros vienen de los tokens de `lactia-tokens.css` (sin `data-theme="dark"` valen los claros). Una prueba cuida que no quede un `#RRGGBB` ni un `rgba()` suelto fuera de esos bloques, que el claro redefina todo color propio del oscuro y que ninguna variable usada quede sin definir.
      **Al agregar CSS a esta pantalla: usar variables, nunca un color.**
    * **Imprimir.** Botón «Imprimir» en el informe y en su gráfico, o Ctrl+P. `@media print`: hoja A4 apaisada con «Página x de N», sin controles (pestañas, condiciones, árbol de campos, botones, diálogos), tabla entera (sin el scroll de la pantalla), **el título de la tabla en cada página y los totales una sola vez al final**,
      filas sin cortarse, el gráfico a todo el ancho y sin animar. **Siempre en tema claro**: `beforeprint` pasa a claro y arma el encabezado, `afterprint` devuelve el tema de la app, **sin tocar lo guardado** (un `afterprint` repetido no cambia nada). Edge dispara `beforeprint`/`afterprint` también al imprimir a PDF.
      El encabezado de la hoja (`#phead`, oculto en pantalla) lleva el nombre, el tambo (por su nombre: `nombre_tambo` llega de `tambos.nombre_de`), cuándo se calculó (`d.calculado`, la hora del navegador al leer los datos), el «Calcular al» si hay, las condiciones con el nombre del campo, la agrupación, el orden, «incluye descartados», y los avisos que
      importan en papel: resultado desactualizado, traído de DelPro con diferencias que cambian los animales, campos sin comparar con DelPro (⚠). Todo pasa por `esc()`. Se imprime lo que se VE: un grupo plegado sale plegado. Sin resultado calculado el botón avisa («Primero tocá «Actualizar»») y no abre la impresión.
    * **Medido imprimiendo a PDF con Edge sin ventana** (`msedge --headless=new` + protocolo de depuración, `Page.printToPDF`, 90 animales de ejemplo, informe plano de 4 páginas e informe agrupado con totales): apaisada, numeración, claro desde una pantalla oscura, total al final. **Hallazgo: un `<button>` dentro del encabezado que se repite en cada página sale SIN texto desde la página 2**
      (solo la franja gris): el título de cada columna es un botón (ordenar) y se resolvió con `.sortb{display:contents}` en la impresión. Un `position:sticky` o un `display:inline` no lo arreglaban. Para mirar una hoja sin imprimir: inyectar las reglas de `@media print` como reglas normales, disparar `beforeprint` y poner `html{background:#fff}` (el papel «transparente» es blanco,
      pero en el panel de vista previa se ve su fondo).
    * Los ocho botones de la barra del informe (se sumó «Imprimir») pasan a una segunda fila en 1280 px con el relleno de siempre: `.head .acts .btn{padding:0 11px}` los deja en una. El gráfico y los cuadros (Programar, campo calculado, traer de DelPro) se revisaron en claro.
    * **No se probó imprimir en papel ni en otro navegador** (Firefox/Safari): los márgenes con número de página usan `@page { @bottom-right }` (Chrome/Edge 131 o más; en otros se ignora y la hoja sale igual sin número).
  * **Archivar, restaurar y eliminar informes** (pedido del usuario al ver que traer varios informes de DelPro llena la lista; antes no había «eliminar», por la regla de no borrar). En la lista, cada informe tiene «Archivar»: **sale de la lista, se puede deshacer y PAUSA su envío programado**; «Ver archivados (N)»
    muestra los archivados con «Restaurar» (el envío sigue en pausa: reactivarlo lo decide quien lo programó) y «Eliminar para siempre». **Eliminar solo funciona con un informe ya archivado y pide un segundo toque sobre el MISMO informe (la confirmación vence a los 6 s)**; borra el informe, su programación de envío y el registro
    de lo mandado (`informes_envios.borrar_de_informe`); el número del informe no se reutiliza (`AUTOINCREMENT`), así que un registro nunca se confunde con el de otro. Un archivado no se edita, no se programa y no manda nada (`informes_guardados.archivar/restaurar/eliminar`, columna nueva `archivado` que se agrega sola; `armar_de_la_base` y `probar` lo
    rechazan aunque su programación siguiera activa). El nombre de un archivado sigue ocupado y el aviso lo dice («Ya hay un informe archivado llamado…»); para «traer de DelPro» cuenta como «ya estaba». Un informe abierto con cambios sin guardar no se archiva (se explica); uno abierto y limpio se cierra. API (admin): `POST /api/informes/<id>/archivar`, `/restaurar`,
    `DELETE /api/informes/<id>` (409 si no está archivado) y `GET /api/informes?archivados=1`. Pruebas: `tests/test_informes_archivar.py` y `informes_pantalla.test.js`. **Falta (si hace falta): archivar varios a la vez desde la lista.**
  * **Elegir varios informes de DelPro y traerlos juntos** (pedido del usuario: los informes los usa el cliente, no quien arma LactIA). En «Traer de DelPro…» cada informe que se puede traer tiene un casillero, hay «Elegir todos los que se pueden traer» (respeta el buscador), «Quitar la elección» y «Traer los N elegidos». **La lista de «campos que
    faltan» se recalcula solo para los elegidos** (cada informe de `GET /api/informes/delpro` trae su `faltan`): eso dice qué campos sumar primero para lo que el cliente de verdad usa. `POST /api/informes/delpro/traer {"oids": [...]}` (admin, hasta `TRAER_MAX` = 200) traduce y **guarda** cada informe en `informes.db` con su nota de origen
    (`informes_delpro.traer_varios` + `origen_de`); **no ejecuta nada contra la base**; uno con el mismo nombre ya guardado cuenta como «ya estaba» y no se pisa (traer dos veces no duplica); un error no frena a los demás ni muestra su texto; el que falló queda elegido para reintentar. Pruebas: `tests/test_informes_delpro_seleccion.py` y `informes_pantalla.test.js`.
  * **Un filtro de servidor que mira el reloj se ignora ENTERO, con aviso** (25/11/2026, decisión del usuario). El de la base es «Separación de Vacas Mezcladas»: `PossiblyInWrongGroup = True And Farm.HourOfDay > 0 And Farm.DayOfWeek = 2 And Farm.HourOfDay < 6 And AnimalGroupNumber < 6 And IsExited = False And Sex = 2`
    (`HourOfDay` = `GetHour(Now())`, `DayOfWeek` = `GetDayOfWeek(DDMToday())`). Es el de la separación programada, pero está puesto en 19 informes de la copia local, 10 de ellos informes de animales del tambo (Producción, Velocidad de ordeño, REPRO...) y varios predefinidos de DeLaval (los de condición corporal). **Sacar solo las condiciones del reloj y dejar las otras es peor**:
    «Producción» pasaba a mostrar 6 vacas en vez de 1.459. Regla (`_terminos_si_mira_el_reloj`): si algún término unido por «y» del filtro de SERVIDOR solo mira el reloj del tambo, no se aplica ninguna de sus condiciones y se avisa con todas en el detalle. La diferencia es «contenido» con `aceptada` (queda en la nota del informe y en sus mensajes programados, pero no lo deja «parcial»). Un reloj dentro de un «o» con un dato del animal, o en el filtro de la lista, no cambia; y **un informe que se llama como su filtro** (el de la separación misma, predefinido) lo conserva, porque ahí esas condiciones son su contenido.
    **No se comprobó en DelPro si ese filtro se aplica en esos informes.** Con la copia local: los 61 informes de animales del tambo quedan 28 completos (antes 22) y 33 parciales; los 6 que cambian son Animales x Rodeo, Monitoreo de Vacas Duras, Posible Vacas Duras, Producción, Tiempod de ordeñe y Vacas posiblemente perdieron chip. Los que no tienen filtro de la lista (4 de esos 6) traen todos los animales del tambo.
    **Un informe ya traído antes NO se actualiza solo** (conserva las condiciones de las vacas mezcladas, y volver a traerlo dice «ya estaba»): hay que archivarlo, eliminarlo y traerlo de nuevo. Pruebas: `tests/test_informes_delpro_reloj.py`.
  * **«Estado de la reproducción» como DelPro** (27/11/2026, `tests/test_informes_estado_repro.py`). El campo es `ReproductionInfo.BreedingState` (la fórmula de `DDMReportItem.Expression`), no una cuenta sobre los bits: «Abierta» juntaba todo lo que no tenía ningún
    bit (terneras, vaquillonas y frescas). Códigos, con la copia del 20/11/2026 (vivas, todos los rebaños): 1 Ternera (179, de 2 a 58 días; el período de ternero del tambo es 60), 2 Vaquillona (2.095, 61 días o más), 3 Fresca (315, parto hace 53 días o menos: la espera
    voluntaria), 4 Inseminada, 5 Abierta (las vacas, 54 días o más desde el parto), 6 Preñada, 7 Seca y 8 Dada de baja (todas salidas). Coinciden además con `AbstractAnimalEvent.EventBreedingState` desde el 01/06/2026: el parto deja 3 (1.235 de 1.240), el diagnóstico
    negativo 5 (153 de 153) y el positivo 6 o 7. DelPro escribe en sus filtros 'Heifer', 'Fresh', 'Bred', 'Open', 'Pregnant', 'Dry', la enumeración `##Enum#...ReproductionStatus,Open#` y el código '1'; **los nombres de los códigos 1 y 8 («Ternera», «Dada de baja») no se vieron
    escritos: falta confirmarlos con el tambo**. El importador traduce esas formas (`Campo.equivale` y el alias `ReproductionInfo.BreedingState`; el «distinto de» de un texto sigue sin traerse). Copia local: los 61 informes de animales del tambo quedan **31 completos**
    (antes 28) y 30 parciales: pasan a completos «Celo demorado post parto» (3.103 animales sin ese filtro → 100), «Celo post servicio» (4 → 1) y «Vq a Parir en 2026» (1.907 → 921); «Celo demorado en vacas sin IATF» sigue parcial por una condición con «o» (1.485 → 51).
    Rebaño 1: «Abierta» 2.808 → 223 y aparecen 179 terneras, 2.095 vaquillonas y 311 frescas; inseminadas (1.056), preñadas (1.550) y secas (40) no cambian. Las dadas de baja solo se ven con «Incluir animales descartados». **Un informe ya traído antes no se actualiza solo**
    (como arriba: archivar, eliminar y traer de nuevo), y uno guardado a mano que filtraba «Abierta» ahora muestra solo las abiertas.
  * **«Incluir animales descartados» sin otros rebaños** (27/11/2026, `tests/test_informes_descartados.py`). La opción suma SOLO a los animales del tambo que se fueron: `informes_motor._donde` usa `rebano.filtro_del_animal` (el rodeo de hoy o, sin rodeo, el del último registro
    diario), como las demás cuentas sobre el pasado. Antes unía «rodeo de hoy» con `filtro_historico` («alguna vez tuvo un registro en el rebaño») y sumaba animales VIVOS que hoy están en otros rebaños. Copia del 20/11/2026, La Ponderosa: **9.826 → 7.984** animales (dejan de entrar
    1.838 vivos de otros rebaños y 4 que se fueron desde otro; no entra nadie nuevo); San José no cambia (2.520). Vale para la lista, los resúmenes, el gráfico (`poblacion_sql`: con «Nº Lactación ≥ 1», 4.869 → 3.074) y los envíos. En los 7 informes de DelPro del tambo con la
    opción: ANIMALES, SEPARACION, BCS, REPRO y «Vacas a SECAR x gestación» 9.826 → 7.984, Flujos 4.748 → 3.034 y CTRL LECH igual (1.478: su filtro de rodeos ya los dejaba afuera). El aviso del importador decía «acá solo se suman los que alguna vez ordeñaron», que era falso
    (entran 653 que nunca parieron, y todos los que se fueron con número tienen algún registro diario); ahora dice que no se comparó con DelPro que sean los mismos y sigue siendo `contenido`: **4 informes quedan parciales SOLO por eso** (ANIMALES, SEPARACION, Flujos y CTRL LECH).
    Un informe ya traído conserva en su nota el aviso viejo (se actualiza archivándolo, eliminándolo y trayéndolo de nuevo); su resultado cambia solo. Costo con memoria: igual o menor (el resumen 1,6 → 0,2 s); el plan del resumen pide 3,5 MB (antes 2,5).
  * **Cómo se verificó con la base local** (para repetirlo): SQL Express con poca RAM deja las consultas grandes en `RESOURCE_SEMAPHORE`; las que buscan por animal con `OUTER APPLY` y `OPTION (LOOP JOIN, MAXDOP 1)` sobre una muestra tardan 1 a 6 s (las agregadas sobre todas las tablas de eventos no
    terminaron en 10 minutos). Los guiones están en el scratchpad de la sesión; el servicio `MSSQL$DELPRO` hay que iniciarlo con PowerShell como Administrador.

**Cosas que costaron encontrar:**
  * **El número de animal NO es único entre rebaños** de la misma base: todo informe filtra por rebaño (`rebano.filtro`).
  * El motor trae TODOS los animales del rebaño (5.645 en la copia local: crianza, piquetes, recría…); el informe de lactancia de DelPro trae solo vacas en ordeño (1.779 con lactancia).
    Hoy se acota con una condición (por ejemplo `Días en ordeño ≥ 0`); falta un filtro «en ordeño».
  * **SQL Express sin memoria**: una consulta puede quedarse en `RESOURCE_SEMAPHORE` (espera memoria de trabajo) por minutos, y la pantalla dice «Calculando…» sin límite. No es un error del informe.
    Además, **DelPro deja las bases con `AUTO_CLOSE`**: al cerrarse la última conexión SQL cierra la base y el siguiente login tiene que reabrirla, lo que con poca RAM supera los 10 s de `db.py`
    («login timeout» aunque el servicio esté andando). Para trabajar con la copia local ayuda dejar UNA conexión ociosa abierta (un `SELECT 1` cada tanto) y soltarla al terminar.
    En la PC de desarrollo `DDM` volvió a quedar en `RECOVERY_PENDING`: se arregla con `ALTER DATABASE [DDM] SET ONLINE` conectando a `master` (el login tiene a `DDM` de base predeterminada y no entra sin `-d master`).
  * Abrir la pantalla principal (`/`) dispara varias consultas pesadas que comparten UNA cola hacia SQL: para probar `/informes/` con la base real no hay que pasar por ahí.
  * La plantilla es un solo `<script>`: nada de `{{` ni `{%` en el JavaScript (la rompe con un 500). `tests/test_informes_pagina.py` lo vigila y además comprueba que cada botón y selector tenga su manejador.
  * **`PRAGMA journal_mode=WAL` NO espera**: sobre un `informes.db` NUEVO, dos pedidos a la vez (la pantalla pide la lista de informes y la de envíos juntas) daban «database is locked» (19 de 30 corridas con 8 hilos). `informes_guardados.activar_wal`
    lo reintenta unos instantes (el modo queda guardado en el archivo); lo usan `informes_guardados._con` y `informes_envios._con`. Los otros SQLite propios (`checklist.db`, `bitacora.db`, `ups_registro`) tienen el mismo patrón, sin tocar.

**Pruebas:** `tests/test_informes_*.py` (motor; catálogo, que comprueba que cada combinación de campo, resumen y agrupación pase `db.validate_sql`; fórmula, con un fuzz de 7.500 casos;
guardados; API; Excel; serie; página; importador, IA y envíos con sus módulos `_revision` y `_final`; `test_informes_bordes.py`; `test_informes_origen.py`; y el JavaScript con Node —el gráfico y la pantalla—: se salta si esta PC no lo tiene).
**Se corre cada módulo por separado** (`python -m unittest tests.<modulo>`; `discover` no anda porque `tests` no es un paquete). Verificación contra la base real y números: ver «Fase 2» y «Fase 3» en el
documento de diseño. **Lo que NO se verificó:** que el gráfico coincida con uno de DelPro del mismo período; solo que SQL coincide con un recálculo independiente sobre las filas crudas.

## Rutina de ordeño › «📅 Devolución semanal» (05/12/2026)

Diseño: `docs/superpowers/specs/2026-12-05-devolucion-semanal-design.md`. Plan: `docs/superpowers/plans/2026-12-05-devolucion-semanal.md`.
La devolución semanal al equipo de ordeño, que hasta ahora armaba a mano una consultora: una semana (lunes a domingo; por defecto la última completa) contra la anterior, en pantalla e
impresa. **Solo administrador** (muestra desempeño por persona). Solo lectura sobre DDM. Sirve para espina y rotativa.

  * **Piezas**: `devolucion.py` (cálculo puro), `devolucion_config.py` (`devolucion_config.json`, por tambo, **en `.gitignore`**: hora en que arranca el día, nombre de cada turno, sectores de
    fosa, quién está en cada uno con reemplazos de un día, objetivos e imprevistos; deja `.anterior` y un archivo dañado no se pisa), `sql_devolucion` de cada sala, rutas
    `/api/rutina/devolucion` (más `/turno`, `/config` e `/imprevisto`), `templates/_devolucion.html` y `_devolucion_config.html` (⚙ Configuración › 📅 Devolución semanal).
  * **Cómo mide**: turno = ordeños separados por más de 90 minutos (rotativa: la sesión de la máquina); lo anterior a la hora de arranque cuenta para el día anterior. Vacas/h = ordeños ÷
    (1ª pezonera → último retiro); la semana es el promedio simple de los turnos sin imprevisto. Brete (espina) = vacas del mismo lado y tanda, partido si entre dos entradas pasan más de 10 minutos; hasta
    una de cada 10 puestos con otra tanda son vacas sueltas del brete de al lado. Las fases salen de los bretes con registro completo. **Los colores, las flechas y los conteos se deciden sobre el número
    que se ve** (redondeado), así no contradicen a lo que se lee.
  * **El número del turno NO es el de DelPro** (`SessionNo` es un contador que con el tiempo se corre: la misma hora cambiaba de número de una semana a otra): sale de la hora a la que arrancó contra
    las horas habituales de las dos semanas (`devolucion.franjas`). Además, un tramo de más de 9 horas se parte por su pausa más larga; un ordeño cortado en dos se vuelve a juntar (salvo que el segundo
    pedazo arranque a la hora de otro turno) y la pausa del medio no cuenta en vacas/h; y una identificación anotada más de 1 hora antes de ordeñarse no se toma (en La Martina, unas 400 en cuatro meses).
  * **La pantalla se vuelve a pedir sola mientras el servidor avise `actualizando`** (lo guardado está vencido): repinta solo si algo cambió y nunca encima del editor de un turno. Al volver a
    «Rutina» vuelve a preguntar.
  * **Turno con imprevisto**: se marca automáticamente si tiene menos del 90 % de los ordeños habituales de ese turno, y también se puede marcar o desmarcar a mano con una nota. No entra en los promedios.
  * **Operarios de fosa**: DelPro no guarda quién ordeñó; se cargan en la configuración por turno y sector. El reparto es el mismo en todos los turnos (confirmado por el usuario el 05/12/2026): los puestos de un lado
    en partes iguales y cada operario atiende los mismos de los dos lados (con 30 por lado y 3 operarios: 1–10 y 31–40, 11–20 y 41–50, 21–30 y 51–60). Sin nombre sale «Sector N (puestos a–b y c–d)». Al leerlo: las
    vacas entran en orden de puesto (el último sector termina último aunque coloque igual de rápido). **Los nombres de personas quedan solo en ese archivo**: nunca en git, pruebas ni documentos.
  * **Un retiro registrado después de que ya entró el brete siguiente** no cuenta como último retiro y en el gráfico vaca por vaca sale sin ▲. En La Martina pasa en 10 a 12 % de los bretes completos
    (mediana ~2 minutos después). Esos bretes siguen contando: sacarlos movería la salida ~6 s y «hasta el último retiro» 1 a 11 s.
  * **Las vacas sin identificar pesan en la devolución (06/12/2026, pedido del usuario: son algo que el operario debe controlar y evitar, y puede corregirlo a mano).** «Sin identificar» = `BasicAnimal.Number` 0 o
    nulo (`comodin`), lo mismo que cuenta DelPro, de dos clases: **nunca se leyó el collar** (no hay hora de identificación: `sin_lectura`, **sin hora de entrada, y no se inventa una**; en el gráfico va sin ◆ y se ordena por su
    pezonera) y el collar leído que no es de ninguna vaca. Una vaca con su número aunque no tenga hora de lectura cuenta como identificada (antes figuraba como sin identificar: 399 contra los 369 de DelPro en la
    semana del 16/11/2026). Se mide: % de ordeños de la semana (`pct_sin_id`, con flecha contra la anterior; **sin objetivo de arranque, así que no se pinta color** hasta que se cargue en ⚙ Configuración › 📅 Devolución semanal),
    por día (`sin_id`), por turno (`bretes_con_sin_id`), por brete (`sin_identificar`, con las sueltas) y **por operario, sobre todos sus bretes y no solo los completos**: una sola saca a su brete de los tiempos, y si se contara
    solo entre los completos, el operario que más las tiene sería al que menos se le verían (columnas «Sin identificar» y «Bretes X de Y»; una fila de operario existe aunque no tenga ningún brete completo).
  * **«Un brete, vaca por vaca»** (`detalle_turno`): las sin identificar van en el magenta del gráfico de ordeño (`--sinid`), los puestos sin ningún ordeño anotado quedan como hueco (`huecos`: el puesto 30 del brete 33 del
    16/11 no tiene visita y antes no se notaba) y un brete que queda afuera de los promedios dice por qué (`motivos`: pocas vacas, sin identificar, sin hora de retiro, pezonera antes de entrar, último brete de su lado…).
    **Las filas van por número de puesto, el más bajo abajo y el más alto arriba (pedido del tambo, jue 10/12/2026), y no en el orden en que entraron** (en 10 de los 362 bretes de La Martina de la semana del 30/11 no coinciden los dos órdenes); los puestos sin
    ordeño van en su lugar y no al final. Pruebas: `tests/test_devolucion_js.py`.
  * **Medido en La Martina (copia local, 21 turnos de cada semana): las sin identificar se juntan en el ÚLTIMO PUESTO de cada lado.** Semana del 09/11/2026: 835 de 19.718 ordeños (4,2 %), 88 % en los puestos 21 a 30 (y 51 a 60);
    el puesto 30 (y el 60) tiene sin identificar al 47 % de sus vacas, el 29 al 28 %, el 28 al 16 %, y del 1 al 20 ronda el 0,6 a 0,9 %. Semana del 16/11: 293 de 20.705 (1,4 %), 80 % en el último sector y 21 % de las vacas
    del puesto 30, contra 4 % o menos en los demás. Casi todas son «nunca se leyó el collar» (1.046 de 1.069 y 339 de 369, contando los días vecinos que trae la consulta). **Causa sin determinar** (¿el lector de las últimas vacas
    que entran?, ¿se cierra la entrada antes de leer?), y es un reparto por lugar: el operario del último sector queda con el número más alto sin que sea necesariamente por él. Conviene mirar el equipo antes de reclamar.
    El bajón entre las dos semanas (4,2 a 1,4 %) no se explica con los datos.
  * **No coincide con el informe de la consultora en las fases** (en vacas/h sí: 19 de 21 turnos a 2 o menos): ver «Cotejo» en el diseño. Falta saber cómo mide ella.
  * Objetivos de arranque solo para La Martina (los del informe); en otro tambo se cargan en la pantalla y sin ellos no se pinta nada.
  * Lectura de una semana en las copias locales: La Martina ~24.000 filas en 1,1 s; La Ponderosa ~43.000 en 2,0 s. **Sin probar en SERVER-DELPRO.**
  * Pruebas: `tests/test_devolucion.py`, `tests/test_devolucion_config.py`, `tests/test_devolucion_api.py`.

## Rutina de ordeño › «🔧 Unidades»: puntaje por unidad de ordeño (05/12/2026)

Diseño: `docs/superpowers/specs/2026-12-05-analisis-unidades-design.md`. Plan: `docs/superpowers/plans/2026-12-05-analisis-unidades.md`.
Cada unidad con sus incidentes, flujos, leche y conductividad: un puntaje de 100 para abajo con lo que restó, el detalle contra la sala, un mapa unidad × día y, en la espina, cada puesto.
**Solo administrador**, solo lectura sobre DDM. Por defecto los últimos 7 días; hasta 28.

  * **Piezas**: `unidades.py` (cálculo puro), `unidades_config.py` (`unidades_config.json`, por tambo, **en `.gitignore`**; deja `.anterior` y un archivo dañado no se pisa), `sql_unidades` de cada sala (un renglón por
    ordeño, columnas `unidades.COLUMNAS`), `/api/rutina/unidades` y `/api/rutina/unidades/config`, `templates/_unidades.html`.
  * **Unidad**: rotativa = puesto (`MilkingDeviceVisit.Place`); espina = ((`MPCNo` − 1) mód. puestos por lado) + 1 (la 1 atiende el puesto 1 y el 31). Si los ordeños no entran en la sala cargada en
    ⚙ Configuración, **o el lado que anota DelPro (`SideNo`) no cae entero en una tanda de esos puestos** (2×29 en una sala de 2×30 juntaría puestos que no comparten unidad), no calcula y dice qué corregir.
    Medido en La Martina: el puesto del lado 2 que menos se superpone en el tiempo con el k es el k + 30. Se listan todas las unidades (rotativa: las 80), también las que no tuvieron ordeños, con un aviso.
  * **Lo esperado NO es «la misma vaca en las otras unidades»** (una unidad rota le ensucia el promedio a sus vacas y hace quedar mal a las sanas): `unidades._esperador` alterna vacas y unidades contra la unidad
    del medio. **«Se esperaba» se muestra al nivel del período** (lo esperado de la ventana + lo que se apartó la unidad del medio), que es contra lo que se puntúa: si no, cuando la sala entera mejora o empeora
    el número que se lee no es el que resta.
  * **Puntaje**: 100 − puntos perdidos. Cada factor empieza a restar pasada la tolerancia (la mayor entre el piso y 2 × 1,4826 × la desviación mediana entre unidades) y llega a su peso a 3 tolerancias. Con menos
    de 50 ordeños no hay puntaje. Pesos y pisos se cambian en ⚙ Configuración › 🔧 Ordeño en vivo (la pestaña lleva ahí con un botón). No es un semáforo: un solo color que se intensifica.
  * **El factor de leche tiene dos medidas y cuenta la peor**: % de lo previsto y **ordeños casi sin leche** (nada, o menos del 20 % de lo previsto; sin esto una unidad que no saca leche sacaba 100). Con el peso de
    fábrica, una unidad que no saca nada queda en 80. **Un suceso (bloqueo, patada, casi sin leche…) resta recién desde 3 ordeños** (`MIN_SUCESOS`): dos de casualidad con 50 ordeños restaban 55 puntos.
  * Si no se puede actualizar desde la base, se muestra lo último leído con su fecha y hora; tras dos fallas seguidas espera 10 minutos (`ESPERA_TRAS_FALLO_S`, como el Tablero). «Reintentar» aparece solo
    cuando no había nada para mostrar: no espera.
  * **Si las unidades difieren mucho entre sí, la tolerancia se agranda** y algunas fallas se ven pero no restan: en La Martina (06/11 a 03/12/2026) la leche de las unidades 22 y 23 (93-94 % de lo previsto contra
    100 %) queda dentro de la tolerancia de 7,8 puntos. Bajar el piso en los ajustes no cambia eso (manda la variación).
  * En la espina DelPro no registra «segundos de flujo bajo al arrancar» sino el **% del ordeño con flujo bajo**, y no avisa error del medidor.
  * Se guarda 15 minutos el armado por día, unidad y puesto (ventana de al menos 14 días hasta el «hasta») y el puntaje se calcula en cada pedido: cambiar un peso, o el «desde» dentro de esas dos semanas, no vuelve a
    la base. Copias locales, 28 días: La Martina ~80.000 filas y La Ponderosa ~143.000; consulta 2 a 4 s y armado 2 a 6 s según lo ocupada que esté la PC. **Sin probar en SERVER-DELPRO** (confirmar ahí que La Martina está cargada con 30 puestos por lado).
  * Pruebas: `tests/test_unidades.py`, `tests/test_unidades_sql.py`, `tests/test_unidades_config.py`, `tests/test_unidades_api.py` y `tests/test_unidades_js.py` (corre el JavaScript de la pantalla con Node).

### Unidades: «Evolución de las unidades que seguís», el mapa «Día por día» y el desglose por unidad (06/12/2026)

Pedido del tambo (dom 06/12/2026, con una captura del «Día por día»): el mapa arriba de todo, después cada unidad desglosada y poder ver esos gráficos en líneas o en barras para analizar en el tiempo qué incide más; y seguir
las unidades 5, 13, 24, 29 y 30, que se cambiaron el vie 04/12/2026, para ver cómo evolucionan. **Solo cambió `templates/_unidades.html` (y sus pruebas): el servidor ya mandaba `mapa` con el puntaje, cada medida y lo que
resta cada factor por día.** **Orden de la pestaña (cambiado el lun 07/12/2026 a pedido del tambo: «1.º evolución de las unidades que seguís, 2.º día por día, lo demás dejalo así»; el 06/12 iba el mapa primero):** fechas, «Evolución de las unidades que seguís», «Día por día» (el mapa), la unidad elegida, «Ranking» y «Cómo se calcula». Solo cambió el orden de las secciones en `templates/_unidades.html` (`pintar`) y su prueba.

**Segundo pedido del mismo día (dom 06/12/2026, con una captura de la pantalla en producción): «que la selección de unidades a comparar sea un selector que se pueda tildar hasta 10 y también la media del tambo en general, así
comprobamos el desempeño en general».** También solo plantilla y pruebas: ni el servidor ni la ruta cambiaron (la media sale de `mapa`, que ya trae todas las unidades).

  * **«Evolución de las unidades que seguís»** (`pintarSeguimiento`): **un selector de casillas** (`selectorUnidades`, una por cada unidad de la sala) en vez de escribir los números (se sacó `leerUnidades`). Se tildan **hasta 10
    unidades** (`MAX_SIGO`; con diez tildadas las demás casillas quedan desactivadas hasta destildar una) y, aparte, **el «Promedio de las unidades»** (casilla `uni-media`, tildada de fábrica; no cuenta entre las diez). Sin haber elegido nada se
    siguen las 3 de peor puntaje del período (y figuran tildadas en el selector); «Quitar todas» deja solo el promedio y «Las 3 de peor puntaje» vuelve a lo de siempre. «Qué mostrar» es el mismo del mapa (los dos se mueven
    juntos): el puntaje o una medida, y con una medida se dibuja además la «Unidad del medio» (la mediana), punteada. **Líneas** (se cortan donde un día no tiene ordeños suficientes) o **barras** (juntas por día). Tocar un día muestra lo que
    dio cada unidad ese día, el promedio y, con una medida, la unidad del medio.
  * **El «Promedio de las unidades»** (`mediaTambo`) es el promedio **sin ponderar de TODAS las unidades de la sala** cada día (no solo las que se siguen), del puntaje o de la medida elegida; las unidades con pocos ordeños ese día no
    entran, y si no entra ninguna ese día no hay dato. Se dibuja siempre como una línea del color del texto con cuadraditos, **encima de todo y también con barras**; entra en la leyenda, en lo que dice el día tocado y en la tabla
    «Antes y después» (la unidad del medio queda solo de referencia, y las advertencias de pocos días miran las unidades y el promedio). **No es la media «de DelPro»**: no pesa por ordeños ni por vacas.
  * **Los nombres (jue 10/12/2026).** Antes eran «Media del tambo» y «Mediana de la sala», y el usuario preguntó cuál era la diferencia: «tambo» y «sala» daban a entender conjuntos distintos y salen de las mismas unidades; cambia la cuenta
    (promedio o valor del medio). En el código siguen siendo `media`/`mediaTambo` y `sala`/`medianaSala`. La columna que decía «La sala», en el detalle de una unidad y en la tabla de «Cómo se calcula», también se llama «Unidad del medio» (es la del período, `tipica`).
  * **Colores del selector**: cada unidad que se sigue **conserva su color** mientras se la sigue (`color`, un lugar del 0 al 9, guardado): al tildar o destildar otras no cambia, la nueva toma el primer lugar libre y la leyenda y las
    barras siguen el orden de los colores. Hay siete colores que se distinguen entre sí y del naranja del mapa (`--uni-s1..s7`): **de la 8.ª a la 10.ª unidad se repiten con trama** (línea punteada y punto hueco; en barras, rayado con
    un `<pattern>`; en el selector, la muestra rayada; en el mapa y en las fichas, el borde punteado) y la pantalla lo avisa. La media no usa ninguno. En el celular (puntero táctil) las casillas son más grandes.
  * **«Cambiadas el»** = el día en que se tocó algo. Marca ese día con una franja en los gráficos y con una columna con borde en el mapa, y arma la tabla «Antes y después»: promedio de los días anteriores y de los posteriores
    (con cuántos días son) y la diferencia, **sin colores** (no hay un umbral que diga qué es mejor). **El día del cambio no cuenta ni en el «antes» ni en el «después»** (pasó una parte con lo viejo y otra con lo nuevo), cada día
    pesa lo mismo y los que tienen pocos ordeños (menos de `MIN_ORDENOS_DIA`, 15) no entran. Con menos de 3 días de un lado avisa que todavía no se puede afirmar nada; sin días posteriores dice que todavía no los hay; si el día
    no está en el período mostrado, avisa que hay que ampliar las fechas.
  * **Desglose por unidad**: la tarjeta de la unidad elegida suma «Puntos que restó cada factor, día por día» (líneas, o barras apiladas), con el mismo selector y el mismo día tocado que el de arriba. Cada factor tiene su
    color; los que pasan de siete se juntan en «Otros». Son los puntos del puntaje (el peor dato de cada factor): las barras de un día suman lo que le faltó a 100 (`test_lo_que_resta_cada_factor_cada_dia_suma_lo_que_falta_para_100`).
    «Las que seguís» deja pasar de una unidad a otra sin volver al mapa. **Los siete colores se repiten con otro sentido** (unidades en el mapa, la evolución y esas fichas; factores en el desglose, que está en la misma
    tarjeta que las fichas): cada gráfico lleva su leyenda, y si molesta se puede cambiar la paleta de uno de los dos.
  * **Lo que se sigue se guarda en el navegador, no en el servidor** (`localStorage`, clave `lactia.unidades.<tambo>`: `{sigo, color, media, cambio, solo, vista}`; `sigo` en `null` = no se eligió nada, una lista vacía = se quitaron todas y queda la media): otra PC u otro navegador arranca de cero, y un valor roto o viejo se descarta. Lo guardado antes del selector (`{sigo, cambio, solo, vista}`, con hasta 7 unidades) se sigue leyendo: las unidades figuran tildadas, con colores nuevos, y la media aparece.
  * **Fecha escrita con el teclado**: Chrome avisa un «cambio» apenas el primer dígito del año deja la fecha entera (`0002-12-04`); se ignora todo año fuera de 2000–2100 (`fechaDeVerdad`), al escribir y al leer lo guardado
    (sin eso se guardaba basura, se repintaba la tarjeta y se perdían los dígitos que faltaban). **Límite conocido**: borrar un trozo de la fecha con Backspace deja el campo vacío, que es lo mismo que «Quitar» (la tarjeta se
    repinta y la fecha hay que escribirla entera); teclear encima del trozo anda bien. No se agregó código para eso.
  * **Probado con datos inventados, no con la base**: `tests/test_unidades_js.py` (47 pruebas) corre el JavaScript real de la pantalla con Node sobre un DOM falso (orden de las tarjetas, selector de casillas, tope de 10, colores que se conservan y trama, media del tambo, líneas y barras, franja y antes/después
    con pocos días, mediana de la sala, «Otros», fecha a medio escribir, año imposible guardado, nada de `NaN`/`undefined`). En el navegador se vio con un servidor de prueba con datos inventados que pasa por la ruta y el
    cálculo reales (la base local no respondía): barras y líneas, tema oscuro y claro, medida con mediana, ancho de celular de 375 px (el gráfico y las tablas se deslizan dentro de su caja y la página no se ensancha).
    **Falta verlo con datos reales** (las unidades 29 y 30 y lo posterior al viernes solo existen en SERVER-DELPRO) y en un celular de verdad. Para actualizar el servidor alcanza con `git pull`: cambia solo una plantilla.

### Unidades: duración promedio y tiempo total de ordeño (09/12/2026)

Pedido del tambo (mié 09/12/2026, con una captura del selector «Qué mostrar»): «necesito analizar también acá tiempo total de ordeño de las unidades» y «necesito el promedio de duración de los ordeños». Son dos opciones más
del selector, en el grupo **«Tiempos (no restan puntos)»**, y valen para el gráfico de arriba y para el «Día por día» (`unidades._tiempos`; la celda del promedio es `[valor, 0, ordeños con duración]` y la del total `[valor, 0, ordeños, sin duración]`).

  * **Duración promedio del ordeño** (min:s): lo que duró en promedio un ordeño en la unidad ese día. En blanco con menos de 15 ordeños o menos de 10 con duración.
  * **Tiempo total de ordeño** (h:min): la suma de lo que duraron todos sus ordeños del día (en la espina, los dos puestos juntos). Depende de cuántas vacas pasaron y de cuánto tardó cada una. **A los ordeños sin duración
    se les cuenta el promedio de los demás de esa unidad en el día** (el globo de la celda dice cuántos) y **queda en blanco si son más de 1 de cada 10** (`COBERTURA_TOTAL`). Sumando solo lo que hay, el mapa mentía: en la copia
    de La Martina (06/11 a 03/12/2026), 49 de las 244 celdas pintadas lo estaban solo por los fines que faltan (relleno de la convencional); en La Ponderosa casi nunca falta. No pide un mínimo de ordeños: un día de poco uso
    es lo que se busca ver.
  * **Un día incompleto de la sala no tiene total.** Con menos del 80 % de los ordeños de un día normal (`DIA_ENTERO` y `_dias_enteros`; el 80 % es el de `salud.py`) —un backup
    sacado durante el día— no se calcula para ninguna unidad y un aviso dice qué días (con su nombre y fecha). **Un día normal es la mediana de los días leídos a no más de 7** (`DIAS_CERCANOS`): contra toda la
    ventana, cuando el rodeo cambió de golpe (La Martina, de unos 2.450 a 3.070 por día) salían como incompletos días enteros. Límite: un backup sacado tarde, con más del 80 % de los ordeños, se cuenta entero. Sin esto, un día a medio cargar se veía como poco uso de todas y arrastraba la media, la
    mediana y el «antes y después» (en una simulación, de 8:15 a 2:45 sin ningún color ni aviso). Un día sin ningún ordeño queda en blanco en todas las medidas, como siempre.
  * **En un día entero, la unidad que no ordeñó vale 0:00** (si ordeñó algún otro día del período; la que no ordeñó en todo el período queda en blanco, con el aviso de siempre). En blanco, el «antes y
    después» de una unidad que estuvo parada daba sin cambio. Salvo que ese día a la mayoría le falte la duración: el 0 sería casi el único número y la media del tambo daría 0:00.
  * La nota de «Antes y después» y la leyenda cambian con la medida: en el total también entran los días de pocos ordeños de una unidad, los incompletos de la sala no. El eje del gráfico de los dos
    tiempos abarca al menos 4 etiquetas distintas (con casi ninguna diferencia se repetía «1:40, 1:40…»).
  * **Ninguno resta puntos** (no hay un número confirmado de cuánto es mucho). El color es otro (`--uni-tiempo`, azul; el naranja sigue siendo «restó puntos»): marca cuánto se aparta cada unidad de la del medio de ese día,
    nada hasta 5 % y entero desde 15 %.
  * El detalle de una unidad muestra la duración promedio (es por ordeño) y no el total del día (`medidas.tiempo_total.por_dia`).
  * De paso: `escala` (las marcas de los gráficos) se colgaba y tiraba la pestaña si todos los valores eran iguales salvo por el redondeo (la media de once 1,667 da 1,6670000000000003).
  * Visto en el navegador con la copia local de La Martina (vie 27/11 a jue 03/12/2026): duración promedio de la semana 4:48 a 5:24 según la unidad, total por día 7:36 a 8:48. **Falta `actualizar.bat` como
    Administrador en SERVER-DELPRO** (cambia `unidades.py`).

### Unidades: los dos puestos de cada unidad también fuera de la pestaña (09/12/2026)

Pedido del tambo (mié 09/12/2026): «las unidades 1 y 31, 2 y 32 y así sucesivamente deben ir juntando sus valores en el tipo de sala espina de pescado, como hicimos en análisis de unidades». La pestaña, las marcas 🔧 y
«Sala en vivo» › Unidades ya lo hacían; quedaban contando por puesto:

  * **Tareas › «Unidades de ordeño a revisar»** (`app._unidades_a_revisar`): lista la unidad con sus puestos. En la espina pedía la consulta de la rotativa (`ordeno_inc`), que ahí no existe, y quedaba en «calculando…»;
    ahora usa `sala_inc`.
  * **Los contadores de la ficha de un puesto** (web y tablet): son los de la unidad y lo dicen («unidad 22: desliz ×14…»).
  * **La línea de incidencias de las alertas** (`app._incidencias_para_el_aviso`).
  * **Las bocas del diagnóstico de baja** (`diagnostico_baja._juntar_unidades`): por `MPCNo` y `SideNo` en vez de `MilkingDevice`.

  * Se juntan solo si la unidad es compartida (⚙ Configuración › Ordeño en vivo) y la sala tiene dos lados o más (`unidades.incidencias_por_unidad`). Si los puestos no entran en la sala cargada no se junta: Tareas y
    el aviso dicen qué corregir, la ficha muestra lo del puesto y el diagnóstico sigue por boca.
  * `sql_sala_incidencias` revisa la forma de la sala con la última semana (`DIAS_FORMA`) y cuenta lo demás en las últimas 24 horas con datos: después de un corte, las 24 horas pueden traer un solo lado.
  * Las alertas automáticas se arman solo para el tambo por defecto (la rotativa): la línea de la espina sale con «Probar» y ese tambo elegido.
  * Pruebas: `tests/test_unidades_espina.py`. Visto con las copias locales de La Martina y San José. **Falta `actualizar.bat` como Administrador en SERVER-DELPRO**.

## Calificación de ordeño: es de cada tambo (07/12/2026)

Pedido del usuario, con captura del panel «Configurar análisis» de Rutina: los parámetros de la calificación tienen que ser de
cada tambo, no generales, y desde ahí un botón que lleve a Configuración. Antes los pesos y el objetivo de colocación se
guardaban en el **navegador** (`localStorage`, clave `delpro_rutina_config_v1`): valían para todos los tambos que se miraran con
él, cada persona veía una nota distinta, y el Tablero y el aviso de las horas fijas usaban otra (los pesos de fábrica).

* **Dónde se carga**: ⚙ Configuración › «⏱️ Calificación de ordeño» (solo administradores): objetivo hasta la leche, sala parada
  tolerada (solo convencional) y peso de cada componente, con la suma a la vista. Se guarda en la configuración del tambo
  (`pesos_rutina`, `umbral_prep_s`, `tol_*`). `GET/POST /api/rutina/calificacion`; las reglas están en `calificacion.py`.
* **Los componentes, sus rótulos y los valores de fábrica los declara cada sala** (`COMPONENTES_CALIFICACION`, `PESOS`,
  `UMBRAL_PREP_S`, `TOLERANCIAS` en `salas/`): no hay una segunda lista. Una sala nueva tiene que declararlos.
* **Rutina, Evolución, el Tablero y el aviso usan lo guardado**; lo que mande el navegador en `pesos`/`umbral_prep_s` se ignora
  (queda en los navegadores de antes). Lo que estaba en el navegador **no se migró**: se carga una vez por tambo.
* **En Rutina › «Configurar análisis» quedan solo los grupos** (por navegador y por tambo, `delpro_rutina_grupos_<tambo>`) y el
  botón «Cambiar la calificación de este tambo» (a quien no es administrador se le dice que lo carga uno).
* Pesos: enteros de 0 a 100 que sumen 50 o más (`PESO_MINIMO_SCORE`); los de fábrica se guardan como `null`, así un cambio de
  fábrica llega a los tambos que no tocaron nada. Pesos guardados con claves de otra sala no se usan.
* Cada sesión trae `objetivo_prep_s` (con qué se puntuó; `null` = sin objetivo): cuando el tambo no lo cargó, el gráfico de
  Rutina no marca en rojo ni pone ✓/⚠ y no se listan hallazgos de colocación (antes salían contra los 90 s de fábrica).
* **Ya no se puede probar un valor sin guardarlo**, y guardar cambia también las notas de los días anteriores (se calculan al
  mirarlas).
* Probado con datos inventados (servidor de muestra con las rutas reales, sin base), no con una base del tambo. Pruebas:
  `tests/test_calificacion_ordeno.py`.
* Quedó sin tocar: los pesos de «Evaluación de Incidentes» siguen fijos en el código; el Tablero puntúa sin el filtro de grupos
  que puede usar la pantalla.

## La Serenísima de cada tambo (07/12/2026)

Pedido del tambo: que quién entrega a La Serenísima, con qué cuenta y con qué número se maneje desde ⚙ Configuración y no
fijo en el código (hasta ese día era el 1565 para todos). **De paso se corrigió:** el UFC del Tablero y las tarjetas «Comprador»
y «Caudalímetro vs. Comprador» mostraban lo de La Ponderosa con CUALQUIER tambo elegido, y elegir «La Serenísima» en otro tambo
metía en su balance los litros de La Ponderosa.

**Dónde:** ⚙ Configuración › Usina láctea (hasta el 28/12/2026, «Entrega de leche»): «Usina láctea» = La Serenísima muestra usuario, contraseña y número de tambo.
Lo resuelve `laserenisima.conexion(tambo, cfg)` (única puerta; devuelve la conexión o el motivo, que la pantalla muestra):
  * **El número nunca se adivina.** Solo La Ponderosa tiene el suyo en el código (`laserenisima.TAMBOS_CONOCIDOS`, 1565), así
    que sigue andando sin cargar nada. Para apagarla ahí hay que elegir «Sin datos» y guardar.
  * `usina_elegida`: «Sin datos» podía estar escrito en la configuración de La Ponderosa sin que nadie lo eligiera (guardar
    cualquier otra cosa escribe todos los campos). Solo cuenta como elección desde que se guarda la usina.
  * Usuario y contraseña son un par; sin ninguno, `LASER_USUARIO`/`LASER_PASSWORD` del servidor. Uno solo NO se completa con
    esas. La contraseña se guarda en `configuracion_tambos.json` (fuera de git) y no vuelve al navegador, como las otras.
  * El caché es `<tambo>:laser:<número>`: guardar un cambio lo tira (`_olvidar_datos_de`).
  * `/api/laser/entregas` y `/api/entregas/comparar` reciben `tambo`; la comparación además exige el caudalímetro de ESE tambo
    (`_tambo_con_milky`). Las dos tarjetas se borran al cambiar de tambo y ante un error (los gráficos quedaban dibujados).

**No comprobado:** qué devuelve el portal si el número no es de la cuenta (podría contestar con la leche de otro tambo). Al
cargar un tambo, mirar que las entregas sean las suyas. Pruebas: `tests/test_laserenisima_por_tambo.py` (sin red). **Falta
actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador).

## Caudalímetro y Usina láctea: dos sectores, cada uno con su cuenta y su «Probar» (28/12/2026)

Pedido del tambo: en ⚙ Configuración estaban juntos en «Entrega de leche» y el caudalímetro no tenía dónde cargar su cuenta.
  * **Cuenta de Milky por tambo** (`milky_usuario`, `milky_contrasena`): `app._conexion_milky(tambo)` es la única puerta (exige
    `_tambo_con_milky` y llama a `cicla.conexion`). Mismas reglas que La Serenísima: la propia manda, a medias no se completa,
    sin ninguna van `MILKY_*` del servidor. La cambia solo el superadministrador y la contraseña no vuelve al navegador.
  * El caché es `<tambo>:cicla:<desde>:<hasta>` y el token se guarda por cuenta: antes eran comunes a todos los tambos.
    `/api/cicla/cargas` de un tambo sin caudalímetro contesta 400 (antes mostraba las cargas de La Ponderosa).
  * **«Probar»** (`POST /api/configuracion/probar/caudalimetro|usina`): usa lo ESCRITO sin guardarlo; contraseña en blanco = la
    guardada. Solo lee. Contesta 200 con `ok` falso y el motivo cuando no anda. Con origen DelPro prueba los despachos.
  * **Límite:** los códigos de destino de las cargas (`cicla.DESTINOS`) son los de La Ponderosa: con la cuenta de otro tambo
    hay que sumar los suyos, o sus cargas no cuentan como venta.
  * **Sin probar:** con cuentas reales. Pruebas: `tests/test_caudalimetro_y_usina.py` (sin red).

## Eficiencia de conversión: las cifras de MixerOne al lado de las de LactIA (07/12/2026)

Pedido del tambo, con la pantalla de inicio de MixerOne de La Martina: «deberíamos acercarnos y dar lo más cerca posible o
sacar estos datos sino de acá». Arriba de **Alimentación › Eficiencia de conversión** van las cuatro cifras de MixerOne
(vacas en ordeñe, producción individual, consumo de MS y conversión) y, debajo de cada una, la misma cuenta de LactIA.

  * **La grande es la del mixer, tal cual** (la misma de «Tablero del mixer», `/api/alimentacion/tablero`, caché 10 min). **No
    cambia con el período** y sus vacas y su MS por vaca salen de las cabezas cargadas a mano en sus corrales.
  * **La de LactIA** sale de `resumen` del análisis (`vacas_ordene_dia`, `kg_leche_vaca_dia`, `kg_ms_vaca_dia`,
    `conversion_leche_tambo`): las vacas que dieron leche en DelPro (todas desde el 08/12/2026, ver más abajo) y MS de las
    descargas, del período elegido, **solo en los grupos de ordeñe con MS confiable**. La conversión comparable es la de
    **leche** por kg de MS, no la de sólidos.
  * **No tienen por qué coincidir.** Si difieren mucho: mirar las cabezas de los corrales en el mixer, descargas sin registrar
    y grupos que quedaron afuera (tarjeta «Rodeo en ordeñe analizado»). El 1,97 de La Martina de ese día tampoco es 36,88 ÷
    18,88 (1,95): no se sabe cómo lo calcula MixerOne.
  * Un sistema sin tablero (Haasten, DelPro) no muestra nada; si falla, sale el motivo y «Aplicar» lo vuelve a pedir. Se pide
    aparte del análisis (no lo traba) y lo que llega después de cambiar de tambo se descarta.

**No se pudo comprobar con La Martina:** la cuenta de MixerOne de la PC de desarrollo no la ve (solo los de Cereigido). Hay que
cargar su cuenta en ⚙ Configuración › Alimentación en SERVER-DELPRO. Pruebas: `tests/test_conversion_contra_mixer.py` (14).
Visto en una vista aislada con números inventados. **Falta actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como
Administrador).

## Sala convencional en vivo y su tablet (08/12/2026)

Pedido del tambo, con una captura de «Ordeño en Vivo — Sala CMS»: lo mismo que en la rotativa pero para la espina (ficha al tocar
una vaca, avance del ordeño y de la rutina, sin identificar, unidades con problemas, las que no se ordenan, lerdas), una tablet
para la sala, y que el menú muestre «Sala en vivo» en un tambo convencional y la rotativa en uno rotativo (nunca las dos).

**Piezas**: `sala_panel.py` (cálculo puro), `sala_convencional.sql_sala_turno` / `sql_sala_marcas`, `GET /api/sala/panel`,
`static/js/sala_dibujo.js` y `static/css/sala.css` (**los comparten la web y la tablet**), `templates/sala_tablet.html` y
`static/js/sala_tablet.js`. La ficha de la vaca salió de la rotativa a `static/js/historial_vaca.js` y
`templates/_historial_vaca.html`, que usan las dos salas.

**La tablet** es `/sala/revision?tambo=…` (botón «📱 Vista tablet» al lado del tambo), con el mismo nivel de usuario que la de la
rotativa, «Tablet: revisión»: abre solo su pantalla. La dirección de la otra sala redirige a la que corresponde. Si lo que
contesta el servidor tiene más de 3 minutos (`SALA_VIEJA_S`, campos `vencido`/`leido`) la pantalla dice de cuándo es.

**Cómo se mide** (el turno es el de «Rutina»; el anterior, el que empezó a la misma hora ±4 h un día antes):
  * **Lerda**: tardó más de 1,5 veces la mediana del turno (`rutina.UMBRAL_LERDA`). Hacen falta 10 ordeños terminados y que el
    90 % tenga hora de retiro real (`_FIN_REAL`): `EndTime` a veces es un relleno (comienzo + 480 s grabado antes de esa hora).
  * **Unidades con fallas**: ver «Unidades con fallas: una sola lista y los criterios de cada tambo», más abajo. Se marcan en su
    puesto todas las de la lista. En La Martina, con la copia local y los criterios de fábrica de entonces, perdían puntos 20 de 30.
  * **No ordeñar / leche aparte / tratar / liberar**: las marcas de DelPro, solo de los rodeos de ordeñe o de las que pasaron por
    la sala. En las copias locales no había ninguna.
  * **Rodeos**: las que ya pasaron contra las que pasaron en el turno anterior (por eso puede dar más: «185 de 178»).
  * **Vacas por hora**: recién desde los 20 minutos. El puntaje de la rutina es el de «Rutina» para esa sesión.

**En pantalla (web y tablet):**
  * **La vaca sin identificar titila**, aunque además tenga una alarma. Con las animaciones apagadas en el equipo queda quieta
    (misma regla que en la rotativa) y se distingue por el color y el «?».
  * **Número de cinco cifras o más**: en ese puesto la letra se achica para entrar (antes se salía); con cuatro no cambia nada.
    La rueda de la rotativa ya los aguantaba.
  * **«Para atender» › «Unidades»**: una tarjeta por unidad (número grande, puntaje y sus puestos, en color el de la falla) y una
    barra por cada cosa que le restó, con una raya en lo esperado. La misma medida usa la misma escala en todas las tarjetas: si
    no, no se comparan. `sala_panel.unidades_a_mirar` manda `perdidas` además de `motivos`.

**Falta** (probado con las copias locales de La Martina y San José, mostrando un ordeño viejo como en curso):
  * **«En vivo» solo es en vivo donde LactIA lee la base que DelPro está escribiendo.** La Martina en SERVER-DELPRO es un backup
    restaurado: ahí se ve el último ordeño de la copia.
  * Actualizar SERVER-DELPRO (cambian `.py`: `actualizar.bat` como Administrador), crear allá los usuarios de tablet, medir las
    consultas en vivo, confirmar la forma de cada sala (puestos por lado) y probar en una tablet de verdad.

Pruebas: `tests/test_sala_panel.py`, `test_sala_panel_api.py`, `test_sala_convencional_sql.py`, `test_sala_dibujo.py`,
`test_sala_ficha.py`, `test_sala_web.py` y `test_sala_tablet.py` (las de pantalla corren el JavaScript real con Node).

## Conversión, costo por litro y litros libres: entran todas las vacas que dieron leche (08/12/2026)

Pedido del tambo, La Martina contra MixerOne («tengo esas diferencias de mixer one, quisiera que de igual»). **La causa**: la
leche por grupo se sumaba solo con las vacas con el total del día completo (`AnimalDaily.IsYieldValid = 1`), pero la comida
del corral se contaba entera. En la copia local de La Martina quedaba afuera el 10,6 % de la leche (3 % en La Ponderosa): costo
por litro de más, litros libres y conversión de menos.

  * `alimentacion.sql_produccion_grupo_dia` trae TODAS las vacas con leche (`vacas`, `kg_leche`) y aparte las completas
    (`vacas_completas`, `kg_completas`). Un uso nuevo que sea promedio por vaca va con las completas.
  * **Días sin el total completo en DelPro** (`alimentacion.dias_sin_total`): si menos de la mitad de las vacas del TAMBO tiene
    el día completo, ese día no entra, ni su leche ni su comida ni su costo. En La Martina esos días suman 19.000 a 27.000 kg
    contra 31.000 a 39.000 de uno normal. Puede ser que falten ordeños (jue 12/11/2026: 2.191 en vez de unos 2.900) **o que el
    backup se haya sacado antes de que DelPro cerrara el total** (jue 03/12: los 2.882 ordeños estaban, el total diario no): por
    eso la pantalla no dice que falten ordeños. En La Ponderosa y San José no hubo ninguno en lo medido. Si NINGÚN día pasa, no
    se descarta nada. Los nombran «Eficiencia de conversión», «Litros libres» y «Conversión histórica» (que además saca las
    semanas que quedan con muy pocos días).
  * **Siguen con días completos** (son promedios por vaca): entrega contra producción por rodeo, la tabla de vacas y sus sólidos,
    y las lactancias de la historia.
  * Tenía además una tarjeta del Tablero «Leche por kg de materia seca» (la misma cuenta que la «Conversión» de MixerOne):
    **se sacó ese mismo día** (el tambo quiere un solo índice en el Tablero, el corregido por energía).
  * **Medido en la copia local de La Martina (06/11 al 03/12/2026), antes → después**: 856 → 982 vacas por día y 39,4 → 37,4 kg
    de leche por vaca. La pantalla de MixerOne que mandó el tambo decía 979 y 36,88 (otras fechas).
  * **No garantiza que dé igual que MixerOne**: sus vacas y su MS salen de las cabezas cargadas a mano en sus corrales.

Pruebas: `tests/test_conversion_todas_las_vacas.py`. Visto en una vista aislada con la copia local de La Martina y mixer y
precios inventados. **Falta actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador).

## Rotativa: las unidades que están fallando, igual que en la sala convencional (08/12/2026)

Pedido del tambo: «lo mismo en la sala rotativa con respecto a falla de unidades y formato más gráfico». En la rotativa la unidad
es el puesto de la rueda.

  * **El puntaje es el de la pestaña «Unidades»** con los últimos días (dos de fábrica), hasta el de la última visita:
    `GET /api/rotativa/unidades` (admin, operario y la tablet; en una convencional contesta 409). Va aparte de `/api/ordeno` y se
    pide una vez por minuto (cada pocos segundos mientras se calcula). Mientras no llega dice «Calculando…», no cero.
  * **Web, «Ordeño en vivo»**: la llave 🔧 en la rueda y en las tarjetas de los puestos (aunque estén vacíos) y la tarjeta
    «Unidades con fallas», con las mismas tarjetas que la sala convencional. **Tablet**: pestañas «Para revisar» y «Unidades»;
    tocar una llave de la rueda abre la lista (con la tablet parada, además la sube hasta arriba).
  * El dibujo de las unidades es uno solo para las dos salas: `static/js/unidades_dibujo.js`.
  * **La rotativa lee las unidades de a un día** (`salas.rotativa.UNIDADES_DE_A_UN_DIA`, `app._traer_unidades`): las dos semanas en
    una consulta tardaron 131 s en la copia local y, como las consultas van de a una por servidor, mientras tanto no entraba
    ninguna otra, tampoco el ordeño en vivo. De a un día cada una tarda alrededor de 1 s. También vale para la pestaña
    «Unidades» de la web.

Pruebas: `tests/test_rotativa_unidades.py` y `tests/test_rotativa_unidades_dibujo.py`. Visto en una vista aislada con la copia
local de La Ponderosa y con datos inventados (web, tablet y celular, claro y oscuro). **Falta actualizar SERVER-DELPRO** (cambian
`.py`: `actualizar.bat` como Administrador), medir allá la lectura y verlo en una tablet de verdad.

## Unidades con fallas: una sola lista y los criterios de cada tambo (08/12/2026)

Pedido del tambo, con una captura de la tarjeta que terminaba en «y 16 más»: que se vean todas, que «Alarmas críticas de
unidades» y «Unidades a mirar» estén juntas, y que los criterios se carguen en una sección «Ordeño en vivo» de ⚙ Configuración.

  * **Una sola lista** (`sala_panel.unidades_a_mirar`; la usan la web y las tablets de las dos salas): primero las **críticas**
    (algo pasó en más ordeños que su límite, lo que más se pasa primero) y después las que tienen menos puntos que el corte,
    peores primero. Sin tope.
  * **Criterios por tambo** en ⚙ Configuración › «🔧 Ordeño en vivo» (`unidades_config.json`, `/api/rutina/unidades/config`):
    de cuántos días son los ordeños (2 a 14; fábrica 2); el límite de falla crítica de cada suceso (`unidades.SUCESOS`, % de
    los ordeños; de fábrica solo deslizamientos 15 y bloqueos 6; 0 = no se mira); el puntaje de corte (100 = toda la que pierda
    algo; 0 = solo las críticas); y, plegados, los pesos, tolerancias y mínimo de ordeños del puntaje. **Ese editor salió de
    la pestaña «Unidades»**, así hay uno solo. Vacío = lo de fábrica. Para ser crítica además hacen falta 20 ordeños y 3 casos.
  * **Cambió qué se mide:** las críticas usan los mismos días que el puntaje (antes, las últimas 24 horas) y miran todas las
    unidades (antes, solo los puestos con una vaca en la lectura actual). «Incidencias del día» quedó solo con los totales.
  * **«Tareas pendientes»** usa los límites cargados de deslizamientos y bloqueos, pero sigue midiendo las últimas 24 horas.
    El aviso de las horas fijas y Vigilat conservan sus propios criterios.

Pruebas: `tests/test_ordeno_vivo_config.py` (el JavaScript real de la sección, con Node), `test_unidades_config.py`,
`test_unidades_api.py`, `test_sala_panel.py`, `test_rotativa_unidades.py`, `test_rotativa_unidades_dibujo.py` y
`test_rotativa_datos.py`. Visto con datos inventados (web, tablets y celular), no con una base del tambo. **Falta actualizar
SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador).

## Dashboard: qué días cuentan como completos (08/12/2026)

Con la copia local de La Martina el Dashboard daba como último día completo el jue 03/12/2026, con 553 kg y 51 vacas de 986:
le alcanzaba con 50 vacas con el total del día cerrado.

  * **`resumen.SQL_DIAS_COMPLETOS` es la lista única**: al menos `VACAS_MIN_DIA` (50) vacas con el total cerrado Y al menos la
    mitad de las que dieron leche (`alimentacion.FRACCION_VACAS_COMPLETAS`). Si ningún día llega a la mitad, valen los que pasan
    el mínimo. Mira los últimos 60 días. La usan las tarjetas, los gráficos de producción del Dashboard y «producción 30 días».
    De la fecha de las tarjetas sale también el día por defecto de «Rutina» y «Evolución».
  * **Las tarjetas son dos consultas a propósito** (`resumen.SQL_ULTIMO_DIA_COMPLETO` y después `app.sql_kpis(fecha)`). Juntas
    piden 8 MB de memoria y en la PC de desarrollo, con menos de 500 MB libres, una corrida esperó 176 s a que SQL Express se
    los diera. Separadas piden 2 y 0,5 MB (la de antes pedía 4,5).
  * **La lista cuenta FILAS, no vacas distintas** (`AnimalDaily` tiene una por vaca y día: sin repetidas en las tres copias
    desde junio de 2026): contar distintos pide mucha más memoria. Los cuatro gráficos piden ahora de 3,5 a 4,5 MB (antes 1,5
    a 4): al sumarles una condición, mirar `SET SHOWPLAN_XML` antes de darlo por bueno.
  * **Medido en las copias**: en La Martina queda como último día el mié 02/12 (909 vacas, 33.584 kg) y de las curvas de
    promedio sale además el jue 12/11. La Ponderosa y San José: tarjetas iguales; en La Ponderosa solo sale del promedio
    general el vie 20/11, a medio cargar.
  * **No cambió** `conciliacion.ultimo_dia_completo` (Tablero, alimentación, devolución). «Salud del rodeo» tenía su propia
    versión del problema (sección siguiente).

Pruebas: `tests/test_dashboard_dias_completos.py`. Visto en una vista aislada con la copia local de La Martina. **Falta
actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador).

## Salud del rodeo: la fecha de referencia es el último día con los ordeños completos (08/12/2026)

`salud._ANCLA` (el «hoy» de conductividad, producción, los dos índices de atención y las vacas con RCS alto) era el último día
con ALGUNA vaca con el total cerrado. En la copia de La Ponderosa anclaba en el vie 20/11/2026, que tenía la primera hora de
ordeño: **el experimental marcaba 1.384 de 1.872 vacas** (a las que todavía no habían pasado les «faltaban» ordeños) y el
clásico perdía casi un día de sus tres (151 con alerta contra 197).

  * **Ahora es el último día con al menos el 80 % de los ordeños de un día normal** (la mediana de las últimas 14 jornadas;
    `ANCLA_DIAS`, `ANCLA_DE_LO_NORMAL`). Se cuenta por ordeños y no por totales cerrados: en La Martina el jue 03/12/2026
    estaban los ordeños enteros y casi ningún total.
  * **La fecha se busca aparte** (`salud.SQL_ANCLA`) y las cinco consultas la reciben fija (`ancla=`): `app._sql_salud` la pide
    en el hilo que refresca, una vez cada 10 minutos. Calculada adentro de cada una les subía la memoria mínima. **Una consulta
    nueva de Salud anclada tiene que hacer lo mismo.**
  * **La condición corporal del experimental cuenta 10 días hacia atrás desde esa fecha, no desde hoy**: con la base atrasada no
    quedaba ninguna lectura y la señal desaparecía sin avisar (La Ponderosa: 0 vacas con dato, ahora 1.711; el experimental
    pasa de 419 a 506 con alerta).
  * **Medido en las copias**: La Ponderosa queda en el jue 19/11/2026 (clásico 197 de 1.872, experimental 506 de 1.873), La
    Martina en el jue 03/12 y San José en el lun 05/10.
  * **La tabla de producción por rodeo dice fechas** («jue 19/11», «Promedio vie 13/11 a jue 19/11») en vez de «Últimas 24 h»,
    «Ayer» y «Semana pasada/previa». La tarjeta «Producción de leche» del Resumen compara las dos últimas fechas, las nombra y
    usa solo los rodeos que tienen las dos (antes un rodeo sin ordeños recientes metía sus días viejos en el «último día»).
  * **Sin tocar, decide el tambo**: en San José el umbral de conductividad (115) cae en el medio del rodeo: lo superan 181 de
    433 vacas, que son casi todas las que marca el clásico ahí (199).

Pruebas: `tests/test_salud_ultimo_dia.py` y `tests/test_salud_produccion_fechas.py` (con el JavaScript real, con Node).
**Falta actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador).

## «Comparar tambos»: los mismos indicadores de varios tambos, lado a lado (10/12/2026)

Pedido del tambo: una sección en el menú principal para comparar parámetros entre tambos y, además, armar consultas propias
que queden como KPI. **Está hecha la primera etapa (indicadores fijos)**; la segunda (KPI armados por el usuario con el
armador de «📑 Informes») no. Solo administradores.

  * **Piezas**: `comparar.py` (catálogo, cuentas, períodos, fila de cálculo y `comparar.db` —fuera de git— con lo leído por
    tambo y día y las comparaciones guardadas), `templates/comparar.html` + `static/js/comparar.js` (la pantalla, en un marco
    dentro del menú) y las rutas `/api/comparar/*` de `app.py`.
  * **Cada número sale de la misma cuenta que su pantalla**: producción como «Producción del día» del Dashboard (vacas
    identificadas y con total válido: **la leche sin identificar no entra**); vacas/h, kg/h, horas e identificación como
    Rendimiento Sala; unidades como «Unidades con fallas»; RCS del control lechero, por mes. Un indicador nuevo sigue la misma
    regla, y **si cambia cómo se calcula un dato guardado hay que subir `comparar.VERSION`** (o el `cambio` de esa sola fuente
    en `comparar.FUENTES`, y se vuelve a leer solo esa).
  * **Qué comparar** (pedido del tambo del 10/12/2026: sumar deslizamientos y bloqueos, y «todos los valores que se usan para
    comparar en las unidades de ordeño»): un menú «Elegir qué comparar» por grupos —Producción, Sala de ordeño, Incidentes en
    el ordeño, Leche y flujo por ordeño, Sanidad y alarmas, Unidades de ordeño— con buscador, «todos» y «ninguno» por grupo y
    una ficha por cada elegido. Un indicador nuevo es una línea en `comparar.INDICADORES` y aparece solo en el menú.
  * **Lo de cada ordeño** (fuente `ordenos`): los valores por ordeño de «Unidades» con todos los ordeños de la sala juntos
    (`unidades.totales`), leídos día por día con la misma consulta. Un sí/no es el % de ordeños en que pasó. **Una medida nueva
    en «Unidades» tiene que sumarse a `comparar.INDICADORES`**: `tests/test_comparar.py` falla si falta.
  * **Lo que un tambo no registra se dice y no se dibuja**: error de medidor y flujo bajo al arrancar (segundos) son de la
    rotativa, y el tiempo con flujo bajo (%) de la espina («No lo registra su sala»). Un sí/no en 0 en todo el período mientras
    en otro tambo pasa se avisa («Puede que su equipo no lo registre») y no compite por «mejor» (en las copias, la retirada
    forzada de las dos espinas). **No llevan «mejor»** los números que no dicen cuál tambo está mejor: leche por ordeño, flujos
    por tramo y al retirar, duración, bloqueo anulado, conductividad, alarmas, puntaje medio y tiempo por unidad.
  * **Unidades con fallas usa los criterios de fábrica en todos los tambos** (no los de ⚙ Configuración de cada uno). Medido en
    las copias (06/09 a 05/10): La Ponderosa 46 %, La Martina 99 %, San José 57 %. Con 99 % esos criterios no distinguen nada en
    La Martina: calibrarlos antes de leer ese número. Lo explica sobre todo el límite fijo de deslizamientos (15 %): del lun
    28/09 al dom 04/10 La Martina deslizó en 24 % de sus ordeños, contra 11 % las otras dos.
  * **No se calcula en el pedido**: lo que falta lo lee aparte una sola fila de trabajo, primero lo rápido y al final lo de cada
    ordeño y las unidades (van día por día: minutos la primera vez). La ruta contesta 202 hasta que hay algo y después muestra
    lo listo y dice qué falta. Los últimos días se vuelven a leer cuando la base avanza; «Volver a leer» tira lo guardado del
    período.
  * **Período**: «últimos N días» se cuenta desde el último día completo del tambo más atrasado, y de entrada entran solo los
    días que tienen todos. Una semana o un mes incompleto dice cuántos días tiene, y sus totales van tenues o punteados.
  * **Una sesión sin ningún ordeño no promedia** en vacas/h ni kg/h (La Ponderosa tiene una el 04/10 a las 23:55 que bajaba el
    día de ~348 a 232 vacas/h). El Tablero de Diagnóstico, por el código, todavía la promedia.
  * Cada usuario compara solo los tambos que ve, y no ve las comparaciones guardadas que incluyen uno ajeno.
  * Pruebas: `tests/test_comparar.py`, `tests/js/comparar.test.js` y `tests/test_unidades.py` (`TotalesDeLaSala`). Probado
    solo con las copias locales. **Falta actualizar SERVER-DELPRO** (cambian `.py`: `actualizar.bat` como Administrador).

## Cálculos de fondo que fallan: se dice en la pantalla y queda en el registro (26/12/2026)

Antes, si la consulta de una pantalla fallaba, el error se descartaba: quedaba «calculando» para siempre y el navegador la
repetía cada pocos segundos contra una base que ya estaba mal.

  * **Un cálculo de fondo nuevo** arranca solo si `not _ocupada(clave)`, termina con `_anotar_resultado(clave, True)` o
    `(clave, False, exc)`, y la ruta contesta `_esperando(clave, mensaje)` cuando no hay dato (202, o 503 con el motivo si viene
    fallando). `tests/test_fallos_de_fondo.py` falla si uno vuelve a descartar el error.
  * **Tras dos fallos seguidos se espera**: si falló la base, 1, 2, 4, 8 y 10 minutos; si es otra cosa (mixer, usina), 10 minutos
    de una. Con un dato anterior se sigue mostrando ese, salvo en la sala convencional en vivo, que muestra el error.
  * **El motivo va en palabras** (`_motivo_de`: no contesta, tardó demasiado, sin memoria…), nunca el texto de la excepción.
  * **`logs_panel/errores.log`** (fuera de git, hasta 4 MB; lo abre `servidor.py`): tipo, código de SQL y línea, sin el texto del
    error; lo mismo una vez por hora. Toda respuesta 5xx deja su ruta sin parámetros. **Un `except` que siga de largo tiene que
    llamar a `_registrar(qué, exc)`.**
  * Probado con una base de mentira que falla; falta verlo en SERVER-DELPRO (`actualizar.bat` como Administrador).

## Velocidad de carga: comprimido, sin repetir consultas y con lo calculado en el disco (26/12/2026)

  * **`compresion.py`** (`app._comprimir_respuesta`): todo lo que es texto va con gzip (la página pasó de 1.650 a 444 KB) y la
    página que no cambió contesta 304. Un archivo de /static pedido con `?v=` se guarda un año en el navegador: **enlazarlo
    siempre con `?v={{ v }}`**, o se revalida en cada carga.
  * **Consultas iguales a la vez se hacen una sola vez** (`db._en_curso`): cada pedido recibe su copia de las filas. Las distintas
    siguen de a una por servidor.
  * **24 hilos en waitress** (`servidor.py`; eran 8): casi todos solo esperan a la base. A SQL Server no le llega más trabajo.
  * **Lo calculado sobrevive a un reinicio** (`cache_disco.py`, `cache_consultas.db`, fuera de git): se guarda cada minuto y vuelve
    con su hora, así que lo vencido se muestra y se recalcula aparte, como siempre. No se guarda el ordeño en vivo, la
    alimentación, el Tablero ni lo que viene de afuera (`app._NO_AL_DISCO`): reiniciar sigue sirviendo para verlos nuevos.
    No sirve si cambió la consulta, el código o la base, ni pasado un día. **Restaurar una base lo vacía**
    (`restaurar_backup.restaurar_tambo`); si se restaura a mano con SSMS, borrar `cache_consultas.db` con LactIA parada.
  * **Chart.js 4.4.9 se sirve desde `static/js/chart.umd.min.js`** (MIT; el original publicado, sin tocar): antes la página esperaba
    a internet para mostrarse. No volver a enlazarlo desde un CDN.
  * Pruebas: `tests/test_velocidad.py`. **Sin medir con SQL Server real**; falta `actualizar.bat` en SERVER-DELPRO.

## El guion de la página principal, por tema (26/12/2026)

  * `templates/index.html` tiene solo el HTML y lo que depende de quién entró (`ia_disp`, `VE_INSTALACION`, `ES_SUPERADMIN`,
    `PAGINAS_VISIBLES`). El guion está en **`static/js/pagina/<tema>.js`** y los estilos en `static/css/pagina.css`. **Ahí no se
    procesa Jinja**: un dato del servidor se declara en `index.html`, antes del enlace.
  * El navegador recibe un solo archivo, `/static/js/pagina.js`, con las partes pegadas en el orden de `pagina_web.PARTES`: las
    partes comparten nombres y una función puede usarse antes de donde está escrita. **Una parte nueva se agrega a esa lista.**
  * Se movió tal cual: lo unido es idéntico, letra por letra, a lo que estaba en `index.html`. Donde estas notas dicen que una
    función está «en `index.html`», buscarla en `static/js/pagina/`.
  * Las pruebas que buscan funciones o estilos leen `pagina_web.fuente()` (o `pagina_web.unir(...)` con la página ya armada), no
    el archivo suelto: si no, un `assertNotIn` pasa sin mirar nada.
  * Las secciones de `templates/_*.html` siguen con su guion adentro.

## El servidor, por tema (26/12/2026)

  * `app.py` (3.700 líneas; eran 12.600) tiene lo compartido: ingreso y permisos, caché, cálculos de fondo, tambo del pedido y lo
    que usan varios temas. Las direcciones están en **`rutas/<tema>.py`**, y `app.py` las importa al final.
  * En `rutas/` lo de `app` se usa como **`nucleo.<nombre>`** (`import app as nucleo`), nunca con `from app import …`: así se ve
    siempre el valor de ahora. Los cálculos siguen en los módulos de la raíz (`salud.py` calcula, `rutas/salud.py` contesta).
  * Lo que usa un solo tema va en su archivo; lo que usan dos o más, en `app.py`. En las pruebas, lo mudado es `rutas.<tema>.<nombre>`.
  * Se movió con un programa, sin cambiar lo que hace: mismas funciones, mismas direcciones y mismos permisos. Donde estas notas
    dicen que una función está «en `app.py`», buscarla en `rutas/`.
  * **Un cálculo nuevo en segundo plano usa `app._de_fondo(clave, calcular)`** (`nucleo._de_fondo` en `rutas/`): no copiar el
    bloque de hilo y candados. Unidades, Devolución, Flujos, la ficha y `_refresh_async` siguen con el suyo porque hacen algo distinto.
  * Leer y escribir configuraciones, números de pantalla, percentiles y fotos: `comunes.py`.

## Diseño nuevo: menú e Inicio (26/12/2026)

Muestra aprobada por el tambo; se pasa a la app de a una pantalla (van el menú, el Inicio, Tareas, Sala en vivo, el Tablero de Diagnóstico y la primera pestaña de Rutina de ordeño). Sin consultas ni cálculos nuevos.

  * **Colores** en `lactia-tokens.css` (valen para toda la app): fondo celeste grisáceo, tinta marino; el oscuro es azul, no gris.
  * **El número de la vaca va siempre sobre su caravana amarilla** (`.rp-link`, lo que devuelven `enlaceRP` y `botonRP`): no escribir un RP suelto.
  * **Menú** marino en los dos temas. En el celular (hasta 760 px), barra de abajo `#barra-abajo` (Inicio, Tareas, Sala en vivo, Más); el ☰ queda para la tablet.
  * **Inicio** (`_dashboard.html`, clases `pd-`): último día completo, «Para resolver», leche por rodeo e indicadores; cada tambo elige los bloques y su orden (ver «Dashboard personalizable»). La página se sigue llamando `dashboard` por dentro.
  * **Tareas** (`salud_rcs.js`): a la izquierda qué hay para hacer, por urgencia (`ORDEN_TAREAS`, el mismo orden de «Para resolver»), con lo que está en cero aparte; a la derecha la lista abierta, con fechas con día y columnas con nombre (`TITULO_COLUMNA`).
  * **Sala en vivo** (rotativa y convencional): el panel va siempre oscuro (`.sala-oscura`, que redefine adentro los nombres de color; `data-sala="oscura"` en `<html>` para los dibujos). Las tablets comparten el dibujo y siguen su tema.
    Cada puesto **se llena según los kg contra lo esperado** cuando DelPro guarda el ordeño (la vaca terminó); hasta ahí va entero, porque la base no tiene la leche en curso. En la rotativa no están la leche total, las vacas por hora ni la hora de fin de la muestra: piden una consulta nueva.
  * **Tablero de Diagnóstico** (`tablero.js`): por urgencia —«Para mirar ahora» (rojo y después ámbar), «En rango» y «Sin límites o sin dato»— y no por área; adentro de cada tramo sigue el orden de siempre. Se mantiene el marco azul con barra que eligió el tambo.
  * **Rutina › Análisis de Rutina** (`rutina.js`): un renglón por ordeño; del elegido, primero «Qué conviene mirar», después las dos notas (manejo e incidentes) y al final el gráfico vaca por vaca. **Rutina › Rendimiento Sala** (`rendimiento.js`): cifras en tres grupos y los gráficos reunidos por pregunta, con el «Cómo se calcula» plegado; `#rend-cuerpo` se destapa ANTES de dibujar. **Rutina › Flujos de ordeño** (`flujos.js`): las mismas clases `.rend-*`; `#flu-cuerpo`. **Rutina › Rodeos por día** (`flujos.js`): ídem, `#rod-cuerpo`. **Rutina › Evolución** (`evolucion.js`): ídem, `#panel-evolucion` y `#evolucion-cuerpo`. Al cambiar de tambo, `olvidarRutina()` oculta las pestañas pesadas: una nueva se suma ahí. **Rutina › Devolución semanal** (`_devolucion.html`): ídem, con sus propios SVG e impresión. Rutina › Unidades (`_unidades.html`): ídem; las casillas para elegir unidades van plegadas y los colores `--uni-sN` empiezan en azul, violeta y ámbar.
  * **Salud del rodeo › Resumen** (`iot.js`, `_problemas.html`): una tarjeta por sección con datos y, en un renglón, lo que el tambo no tiene. **Atención vacas** es una tabla y **Atención (experimental)**, una tarjeta por vaca con el desglose plegado («De dónde sale»); las barras van en azul (evidencia, no estado). **Células somáticas** muestra «Infecciones nuevas» y «Leche que cuesta» solo si hay controles en el período; cada bloque se muestra ANTES de dibujar su gráfico (`rcsMostrar`). **Condición corporal** esconde `bcs-cuerpo` hasta tener datos; las fotos y el peso por cámara se borran y se vuelven a pedir al cambiar de tambo (`condicionEnVivo`, `mostrado`), también lo escrito en «Cargar pesajes». **Conductividad** muestra por rodeo el % de ordeños altos (o el promedio) solo de días completos (`condPorDia`, la misma cuenta de la tarjeta del Resumen) y compara el último contra los 7 anteriores. **Producción de leche**: al cambiar los días o el umbral de las caídas se borra lo anterior hasta que llega la cuenta nueva. **Problemas podales**: primero las vacas para revisar; lo que se relee cada 10 s no se vuelve a pintar si no cambió, y al cambiar de tambo se borra todo, la foto incluida. Lo que llega de un tambo que ya no está elegido no se pinta (`seccionSalud`).
  * **Análisis Reproductivo** (`reproduccion.js`): encabezado y pestañas **Resultados**, **Indicadores de Preñez**, **Performance**, **Partos y Secados**, **Bajas de Terneros**, **Tasa de Preñez**, **Análisis de Gestación**, **Eficacia de Inseminación**, **Reporte semanal** y **Proyección de Rebaños** (`#repro-panel-proyeccion`, con su propio permiso). En la proyección los meses que dependen de preñeces sin confirmar van en línea cortada y no entran en las cifras (`proyCompletoHasta`). En el reporte, «Mandar este mensaje ahora» manda el tambo y el período que se ven y pregunta antes; el programado es del tambo principal. Arriba las metas cumplidas de cada período y lo que está más lejos de la meta; lo que no se puede medir se nombra y no se dibuja. En Preñez las vaquillonas no tienen días en ordeñe (se miran por mes) y los últimos dos meses se avisan como incompletos; al cambiar un filtro se borra lo anterior y la respuesta vieja se descarta (`prenPedido`, `perfPedido`, `psPedido`, `bjPedido`, `tpPedido`, `ithPedido`, `gsPedido`, `proyPedido`). En Performance el índice contra el rodeo entero va en palabras («25% más») y sin semáforo; por lactancia y por días en ordeñe una vaca puede contar en varias partes, y ahí no se muestra el total de vacas. En Partos y Secados la que pasó su fecha de secado y no dio leche en 7 días va aparte (probablemente ya seca), las preñeces vencidas van plegadas para corregir en DelPro, y las vacas en ordeñe solo se proyectan con «Todas» y con el aviso de desde qué mes faltan secados y partos. En Bajas de Terneros los nacidos muertos van aparte de las otras salidas (que pueden ser ventas), y se cuentan cada 100 partos. En Tasa de Preñez las cifras de preñadas y concepción dejan afuera los períodos que terminaron hace menos de 45 días (sin chequear; el total del servidor los incluye) y el clima es siempre el de un solo punto (`clima.LAT_DEFECTO`), también en los otros tambos: la pantalla lo dice. En Gestación el plazo es el vigente (DelPro o lo pisado en LactIA), los meses con menos de 10 partos no se dibujan y la distribución va día por día. Al cambiar de tambo `olvidarRepro()` vacía las diez pestañas y sus listas de rebaños, y `mismoTambo()` descarta lo que llega tarde: **una pestaña nueva se suma a esa lista**.
  * **Análisis de Producción** (`produccion.js`): los últimos N días completos contra los N anteriores, dicho con fechas y sin flechas ni colores (una baja puede ser solo que cambiaron las vacas). Al cambiar de tambo o de período se borra todo (`olvidarProduccion`).
  * **Entrega de Leche** (`entregas.js`, `balance.js` y la comparación en `repro_gestacion_y_performance.js`): cuatro secciones, cada una con sus fechas. La temperatura dice primero cuántas cargas A LA VENTA pasaron los 4 °C y nombra aparte las de otros destinos. Las bacterias muestran la última entrega que las informó, con su fecha; sin dato no se dice que están normales. Cada sección tiene su contador de pedidos: al cambiar de tambo se borra y lo que llega tarde se descarta. Cada gráfico elige líneas, barras o puntos (`data-tipo-graf` + `dibujarElegible`); lo elegido queda en el navegador (`lactia_tipos_grafico`), igual que en los otros selectores (`conectarSelectorTipo`).
  * **Análisis de Rentabilidad** (`_rentabilidad.html`, `_recria.html`, `tests/test_rentabilidad_pantalla.py`): lo que se guarda va al tambo y al mes con
    que se abrió el formulario (`abierto`), nunca a lo que digan los selectores; al cambiar de tambo se vacía y no se puede guardar hasta que lea.
  * **Alimentación, en curso**: el encabezado, «Tablero del mixer» y «Operarios del mixer» (`static/js/pagina/mixer.js`, `tests/test_mixer_pantalla.py`,
    `tests/test_entrega_pantalla.py`): nada del tambo anterior queda a la vista ni llega tarde. También «Eficiencia de conversión» y «Litros libres» (`tests/test_conversion_pantalla.py`) y «Conversión histórica» (`tests/test_conversion_historica_pantalla.py`; las semanas se nombran por su lunes, `chLunes`). «Conciliación de grupos» (`tests/test_conciliacion_pantalla.py`, pedido del tambo: «está muy enredado») es ahora un renglón por rodeo con un solo combo, su lote del mixer; lo propuesto no se aplica solo y al cambiar de tambo se vacía (antes «Guardar» podía escribir lo de un tambo en otro). `tablaInteractiva` ahora escapa
    el texto de las columnas sin `fmt`; una columna con `fmt` tiene que escapar lo suyo.
  * **Ficha Animal** (`ficha.js`, `ficha_merito_y_rentabilidad.js`, `tests/test_ficha_pantalla.py`): cada medida de «Test de leche» en su gráfico (`chartFichaTest` y
    `chartFichaRent` son listas). Los textos del servidor pasan por `fichaTexto` (escapa, fechas con día, coma decimal). `produccion_media_7d` es el promedio POR ORDEÑO, no por día, y así se rotula.
  * **Consultas e IA** (`agente_ia.js`, `por_que_cambio.js`, resultado en `base.js`, `tests/test_consultas_pantalla.py`): al cambiar de tambo `olvidarConsultas()`
    vacía la conversación, la consulta y el análisis; toda respuesta compara `consultasTurno` antes de pintar. Los textos de `veredicto_baja.py` pasan por
    `diagTexto` (escapa y saca símbolos; NO toca los miles «1.864»). `#diag-card` tiene que seguir siendo hijo directo de `#page-consultas` (impresión).
  * **Informes** (`templates/informes.html`, `tests/test_informes_diseno.py`): página propia en un marco; el título se ve en la lista y se esconde con un informe abierto
    (`con-informe` en `<html>`). Los grises salen de los tokens. Lo que no se comparó con DelPro lleva `*` y una nota debajo. Las series del gráfico no usan verde, ámbar ni rojo.
    Los textos que arma el servidor (Excel y envíos, `informes_*.py`) no cambiaron.
  * **Comparar tambos** (`templates/comparar.html`, `static/js/comparar.js`, `tests/test_comparar.py`): los ocho colores de los tambos no usan verde, ámbar ni rojo
    (antes un tambo salía en rojo y se leía como «mal»). En el celular «Comparar» baja a los resultados.
  * **Check-list** (`#page-checklist`, `static/js/pagina/checklist.js`, `tests/test_checklist_diseno.py`): primero lo que sigue sin resolver, lo resuelto plegado y las
    cargas que faltan juntas por día. Las pantallas del celular (check-list, lugar, Bitácora) llevan la paleta oscura de LactIA escrita adentro, a propósito: tienen
    que abrir sin señal y el service worker no guarda `/static/`.
  * **Monitoreo IoT** (`#page-iot`, `static/js/pagina/iot.js`, `tests/test_iot_diseno.py`): el estado de la sala, una línea con lo que hay que mirar y las
    tarjetas; los sensores sin instalar van plegados. Si deja de responder, las tarjetas quedan grises. Para una vista previa con sensores inventados hay que cambiar
    también `iot_lavado._conectar_db.__defaults__`: con solo `RUTA_DB` se escribe en la base de verdad.
  * **Configuración** (`.cfg-*` en `pagina.css`, `config_*.js`, `tests/test_configuracion_diseno.py`), **modo televisor** (`tv.html`, con JavaScript viejo a
    propósito), **confirmación de Vigilat** y la barra de arriba: hechos la noche del dom 27/12/2026. En el celular la tabla de límites del Tablero son tarjetas.
    En los textos de la app se dice «Configuración», sin el ⚙.
  * La portada va en **kg**, no en litros: es lo que mide DelPro. La curva de leche por hora y el resumen de los tres ordeños de la muestra no están: piden una consulta nueva.

## A qué hora empieza el día de cada tambo (27/12/2026)

DelPro no corta el día de ordeñe a la medianoche: usa `FarmSetting.DayshiftHour` y con eso arma `AnimalDaily.Date`. `dia_tambo.py` la lee sola
(La Ponderosa 0, La Martina 9) y se puede pisar en Configuración › «Sala de ordeño» (`hora_cambio_dia`, vacía = la de DelPro).

  * **Una consulta que agrupe o recorte ordeños por día NO usa `CAST(BeginTime AS date)` ni `'{desde}'`**: usa las marcas `DIA_TAMBO(x)` y
    `DESDE_CORTE('{desde}')`, que `db.run_query` traduce para el tambo. Con la hora en 0 queda el SQL de siempre. Una prueba que ejecute ese SQL por
    su cuenta lo pasa antes por `dia_tambo.traducir(sql, 0)`.
  * En Python, los ordeños se asignan al día con `rutina._dia_de_bloque(bloque, corte)`; `dia_tambo.hora(tambo)` no va a la base.
  * `AnimalDaily.Date` ya es el día de DelPro: no se corre. Una hora puesta a mano distinta de la de DelPro no mueve lo que sale de ahí.
  * La «Devolución semanal» conserva su `dia_arranca`.
  * Medido en las copias locales: La Martina, 24/11 al 02/12/2026, 7 de 9 días con los mismos ordeños y kg que DelPro. En los otros dos hay 13
    ordeños (139 kg) corridos: la sesión de la madrugada del lun 30/11 terminó 09:07 y DelPro la deja entera en el día en que empezó. La
    Ponderosa, 14 al 19/11/2026: los 6 días iguales.

## Rutina de ordeño › «Análisis detallado» (28/12/2026)

Pedido del tambo: los 18 valores del «Gráfico de rendimiento del ordeño» de DelPro, **sin calificar** (ni nota ni colores de bien y mal). `detallado.py`
(cuentas, puro), `sql_detallado` de cada sala, `GET /api/rutina/detallado` (admin) y `templates/_detallado.html`. Diseño:
`docs/superpowers/specs/2026-12-28-analisis-detallado-ordeno-design.md`.

  * Por vuelta (`BatchOrRotation`) en la rotativa; por mangada (cada vez que se llena un lado) en la convencional. Lo que la sala no registra es None, nunca 0.
  * **Lo habitual** es el promedio de la misma vuelta en el ordeño que empezó a la hora más parecida de cada uno de los 7 días anteriores (hasta 3 h de
    diferencia; mínimo 3 días), no el del mismo número. Se lee aparte, de a un día: el ordeño elegido se ve sin esperarlo.
  * **SIN COMPROBAR contra DelPro ni contra SQL Server real**: las cuentas de «Carga» e «Inactividad» son una definición propia; que «Anular» sea
    `BlockOverride`; que los eventos se sumen; y en qué tabla está `ManualID` (se busca antes de nombrarla; si no está, «sin dato»). Se cotejan con la solapa
    «Detalle» del mismo ordeño. La pantalla lo dice en «Cómo se calcula cada valor»: al comprobarlo, sacar ese aviso.
  * Pruebas: `tests/test_detallado.py`. Visto en el navegador con datos inventados.

## Despachos de leche por Excel o a mano (28/12/2026)

Pedido del tambo, para San José: sin caudalímetro ni portal de la usina conectados, cargar lo que mide el tambo y lo que informa la usina. Diseño:
`docs/superpowers/specs/2026-12-28-despachos-por-planilla-design.md`. `despachos_planilla.py`, `rutas/despachos.py`, `static/js/pagina/despachos.js`.

  * Se elige en ⚙ Configuración: caudalímetro = `planilla` y/o usina = `planilla`. Se carga en Entrega de Leche › «Despachos de leche» (solo se ve con alguna de las dos).
  * `entregas_leche.db` (fuera de git). Una fila no se borra: se anula. Cuándo dos filas son la misma: encabezado del módulo.
  * **De dónde salen las mediciones**: `app._planilla_del_tambo` y `_planilla_de_la_usina`. Un uso nuevo de las cargas o de la usina mira eso antes de
    `_conexion_milky` y `_conexion_laser`.
  * Los títulos del Excel que se reconocen están en `MODELOS` y `_OTROS_TITULOS`. Las células y las bacterias van en miles por ml; **sin verificar** que el
    Excel de DelPro las traiga así.
  * La leche que no se despacha (guachera) no está en la planilla: aparece como diferencia de la sala al tanque.
  * **Falta**: «Excel propio de la usina» (hace falta un archivo real con filas), el caudalímetro Haasten (nunca se conectó) y probarlo con datos reales. Leer
    `.xls` necesita `xlrd` (lo instala `actualizar.bat`).

## Chequeo de máquina: el archivo del VPR se carga acá (31/12/2026)

Pedido del usuario: cargar el chequeo del VPR en LactIA, procesarlo, guardarlo y ver el histórico. Página propia en Ordeño (`chequeo`, solo
administradores). Diseño: `docs/superpowers/specs/2026-12-31-chequeo-de-maquina-design.md`.

  * **Piezas**: `vpr.py` (lee el .xml y hace las cuentas, puro), `chequeo_maquina.py` (`chequeos.db`, fuera de git), `rutas/chequeo.py`,
    `templates/_chequeo.html`. La pantalla no calcula ningún número.
  * **Las cuentas son las mismas que las del chequeo del CRM** (`public/chequeo/read.js` y `calc.js`): comparadas con un archivo real, 13
    mediciones sin diferencias. Un cambio se hace en los dos lados y sube `vpr.VERSION`: lo guardado se recalcula desde el .xml original.
  * Una sesión del VPR es un solo chequeo: repetir el archivo no duplica y uno con más mediciones lo completa. Se anula o (2.40, pedido del tambo) se elimina.
  * **Cargar y eliminar piden escribir el nombre del tambo** (`mismo_tambo`), y las bajadas del chequeo tienen que ser las de la sala (`mismas_bajadas`,
    `_bajadas` en `rutas/chequeo.py`): valen las unidades y, si dos puestos comparten una, también los puestos. Lo comprueba el servidor. Sin la sala cargada no se comprueban (el respaldo es de otro tambo).
  * **El VPR no dice en qué unidad midió.** Sale de DelPro por RP y hora (`probar_cruce_vpr.cruzar`), solo en salas convencionales. La
    diferencia de reloj se deduce; con menos de 4 vacas que coincidan no asigna nada. Cambiar un RP tira el cruce y lo busca de nuevo.
  * **Sin probar contra DelPro real**: la búsqueda de ordeños solo corrió con ordeños simulados.
  * **El cruce con todos los ordeños** (`chequeo_cruce.py`, 2.28): 14 días de antes y de después, sin el día del chequeo, por turno (la
    separación de la Devolución semanal) y por sector; el puntaje es el de `unidades.analizar`. Se guarda en `chequeo.analisis` y se
    rehace al abrir mientras falten días de «después». No califica: DelPro mide flujo y el VPR, vacío. La negrita es un corte de
    pantalla (un cuarto más que el promedio), no un límite técnico.
  * **Diagnóstico** (2.29; `chequeo_diagnostico.py`, puro, y `chequeo_causas.py`, causas y textos). Separa cuánto aportan la unidad, el turno
    y la vaca, cada uno descontando a los otros dos, y ordena qué revisar. Medidor o unidad: lo decide el ordeño SIGUIENTE de cada vaca (si da
    de más, quedó leche). Es deducción propia, sin fuente, igual que qué causa va primero según el lugar.
  * **Toda causa lleva una fuente que se haya leído** (o «criterio propio»). DeLaval no publica cómo interpretar el VPR y no se leyó ningún
    número del INTA: no atribuírselos. Investigación completa: `docs/causas-de-fallas-en-el-ordeno.md`.
  * «Qué se hizo y si sirvió» (`chequeo.trabajo`): contra las unidades sin tocar. El informe A4 se arma al imprimir (`informe()` en la plantilla).
  * **Marcas en otros gráficos** (2.30; `static/js/pagina/marcas_chequeo.js`, `/api/chequeos/dias`): un gráfico de Chart.js por día muestra los
    días de chequeo y de trabajo si sus etiquetas se arman con `conFechas(fechas, etiquetas)`. Uno nuevo que vaya por día tiene que usarlo.
  * **Chequeo estático** (2.31; `estatico.py`, `templates/_estatico.html`, tabla `estatico` de `chequeos.db`): se carga a mano, el archivo del VPR
    trae esos pasos vacíos. Pruebas y límites son los del CRM (`calc.js`, `STATIC`), con la norma que cita; la ISO 5707 no se leyó. Las reglas
    viven solo en el servidor (`/estaticos/calcular` contesta mientras se escribe). Para un chequeo del VPR vale el más cercano, de 90 días antes a
    30 después, y `chequeo_causas._con_estatico` lo suma al diagnóstico.
  * Los vúmetros usan `ESCALAS` en la plantilla: sus bandas tienen que ser las de `vpr._ESTADO` (hay una prueba).
  * **Agua, medidores y lavado** (2.32): van en el mismo registro del estático (`estatico._con_agua`, reglas de `water` del CRM). La tolerancia del
    medidor la carga el tambo (la del fabricante); sin ella el error no se juzga. Un medidor o una unidad que falla se suma a su trabajo.
  * **En pantalla, gráficos y el texto plegado** (pedido del tambo): cada plegado lleva `data-k` para seguir abierto cuando se redibuja. En las
    barras, tinta es el VPR y azul DelPro.
  * **Las 23 preguntas de rutina** (2.33; `rutina_chequeo.py`, columna `chequeo.rutina`): el cuadro «a qué afecta» es el «Impacto en» del PDF
    del VPR. Cinco se comparan con lo medido (`medido`); qué «no» explica cada problema (`EXPLICA`) es criterio propio.
  * **El informe junta lo de los tres PDF** (VPR, planilla DDA del técnico y CRM): datos del tambo, tabla con promedio y desvío, rutina, impacto,
    recomendaciones y firma. Flujo medio = leche ÷ minutos puesta, como en la DDA. Ojo: `m.a.pico` es un segundo; `m.delpro.pico`, kg/min.
  * **Todo gráfico de la pantalla va también en el informe** (2.34, pedido del tambo), con las mismas funciones; los plegados salen abiertos.
  * **Informe para el cliente** (2.35, `informeCorto`): sin palabras técnicas ni fuentes. Un problema nuevo necesita su frase en `PLANO` (hay una prueba).
  * **El estático desde un Excel** (2.39, `estatico_planilla.py`): cada dato se reconoce por su nombre, que sale de `estatico.PRUEBAS` y `LAVADO`. Cambiar un nombre deja sin leer las planillas ya bajadas.
  * **«Qué dice DelPro de esta vaca»** (2.38, `graficosVaca`): sale de `analisis.vacas[n].serie` y `.flujos` (`chequeo_cruce`). Un chequeo cruzado antes no los tiene: al abrirlo se cruza de nuevo solo (`falta`).
  * **Solapa «Evolución»** (2.36; `_chequeo_evolucion.html`, `chequeo_maquina.evolucion`, `/api/chequeos/evolucion`): los chequeos sin anular, con el promedio y
    cada vaca. «Cambio claro» = la diferencia pasa dos errores estándar, con 5 vacas o más en los dos: es un corte propio, no una norma.
    Desde la 2.37 también los estáticos (`estatico.evolucion`), con sus casillas aparte: las fechas no coinciden. Cada control es una sola medición: se dice si pasó el límite, no «cambio claro».
  * **Vúmetros del estático** (2.44): `bandas` sale de `estatico._RANGOS`, que tiene que decir lo mismo que `PRUEBAS` (hay una prueba). Lo que no tiene límite no lleva vúmetro.
  * **Los dos informes, también en el estático** (2.47): `informeEstatico` y `cortoEstatico`. Un control nuevo con límite se suma a `TEMAS_E` (hay una prueba). El completo lleva todo lo medido, sin recortar.
  * **Cuatro solapas** (2.42, pedido del tambo): dinámico, su evolución, estático y su evolución. Las dos evoluciones comparten plantilla (`parte`).
  * **Las 23 preguntas desde un Excel** (`rutina_planilla.py`, `/api/chequeos/<id>/preguntas`): se reconocen por su texto; Excel convierte «1.10» en 1,1. Reemplaza lo contestado.
  * Pruebas: `tests/test_estatico.py`, `tests/test_chequeo_diagnostico.py` (fallas plantadas y una sala sana), `tests/test_chequeo_maquina.py`, `tests/test_chequeo_cruce.py` y `tests/test_probar_cruce_vpr.py`.
