# Pantalla LactIA (ESP32-P4-WIFI6-Touch-LCD-7B)

Firmware ESP-IDF para la pantalla táctil de 7" que muestra el gateway IoT de
LactIA (ver `C:\Users\MAXI\CLAUDE\delpro-analitica\`, endpoints
`/api/iot/pantalla*`). Placa: Waveshare ESP32-P4-WIFI6-Touch-LCD-7B, chip
revisión v1.3 (`CONFIG_ESP32P4_SELECTS_REV_LESS_V3=y` en `sdkconfig.defaults`
-- ver esa nota ahí, no tocar).

## Git (dentro de LactIA desde el 28/11/2026)

Se sube **dentro del repositorio de LactIA** (`maxibigli/analiticastambo`), carpeta `pantalla/`, con su historial. No hay un repositorio aparte para la pantalla. Commit y push cuando el usuario lo pida.

  * **Se trabaja en la carpeta suelta `C:\Users\MAXI\CLAUDE\esp32-pantalla-lactia`** (un git local, sin remoto): ahí están la clave de firma, el `sdkconfig` y lo compilado, que no van a git. No editar `pantalla/` desde LactIA.
  * **Para subir**: commitear en esa carpeta y, en la de LactIA, `git subtree pull --prefix=pantalla C:/Users/MAXI/CLAUDE/esp32-pantalla-lactia master` y `git push`.
  * **La clave del WiFi nunca se sube.** `.gitignore` deja afuera `sdkconfig*` (salvo `sdkconfig.defaults`), las carpetas `build*`, los
    `.bin`, `claves/`, `porlasdudas/` y `pruebas/capturas/`. Los firmwares compilados también la llevan adentro.
  * **Todo ajuste de compilación que haga falta va en `sdkconfig.defaults`**, no solo en `sdkconfig`. El 26/11/2026 la configuración
    generada desde cero con lo subido salió igual a la que se usa, salvo la red y la clave.
  * En una PC nueva: clonar LactIA, copiar la clave de firma a `pantalla/claves/`, `idf.py build` dentro de `pantalla/` (baja las
    dependencias de `dependencies.lock`) y grabar; la red se carga desde la pantalla (Config → «Configurar WiFi») y la dirección del
    servidor, en Config (la de fábrica es vieja).

## Actualización por WiFi (28/11/2026) — grabada y probada de punta a punta

**Para sacar una versión nueva, una vez grabada la primera por cable:**

1. Compilar (comandos más abajo): `build/pantalla_lactia.bin` sale **firmado** con `claves/firma_pantalla.pem`.
2. En LactIA, ⚙ Configuración › 📲 Pantalla táctil: elegir ese archivo y «Publicar e instalar».
3. La placa lo instala sola cuando nadie la toca por un minuto (muestra «Actualizando la pantalla») y se reinicia. Con
   **Config → «Buscar actualización»** (29/11/2026) consulta al momento y, si hay una, la instala sin esperar ese minuto; lo
   que ya falló no se reintenta y con un programa en prueba no instala nada.

  * **La primera vez va por cable** porque cambió la tabla de particiones: `idf.py -p COM3 flash` completo (no `app-flash`). No borra `nvs`: el WiFi y la dirección de LactIA guardados en la placa se conservan.
  * **La clave de firma no está en git** (`claves/`, en `.gitignore`). **Guardar una copia**: sin ella no se puede armar un programa que la placa acepte y hay que volver a grabar por cable con otra. Quien la tenga puede firmar programas. En otra PC: copiarla antes de compilar.
  * Es firma de aplicación **sin secure boot de hardware** (RSA-3072, no se quema nada en el chip): protege de lo que llega por la red; por cable se puede grabar cualquier cosa. La placa confía en la clave del programa que está corriendo.
  * **Vuelta atrás**: el programa recién instalado queda «en prueba» y se confirma solo si, a los 3 minutos o más de encendido, terminó de arrancar, la pantalla responde y LactIA contestó. Si a los 10 minutos no se confirmó, o si se reinicia o se desenchufa antes, vuelve el anterior y esa publicación no se reintenta (hay que volver a publicarla). El plazo lo cuida una tarea aparte («guardia», creada al principio de `app_main`), que también reinicia si una instalación no termina en 10 minutos. Un corte de luz **durante la descarga** no descarta nada: se vuelve a intentar.
  * Particiones: `nvs` 0x9000, `phy_init` 0xf000, `otadata` 0x10000, `ota_0` 0x20000, `ota_1` 0x620000, `model` 0xC20000 de **3M** (antes 8M en 0x610000). **Los firmwares guardados en `porlasdudas` son de la tabla anterior**: grabados completos (con su `partition-table.bin`) vuelven a ella y **sin** actualización por WiFi.
  * **TRAMPA (la encontró la revisión antes de grabar): ninguna partición puede pasar de los 16 MB** (0x1000000). Con `model` de 8M terminaba en 0x1420000 y ESP-SR, que mapea la partición entera (`esp_partition_mmap` con direcciones de 24 bits), habría dejado la placa reiniciándose sin fin al grabarla. `probar_actualizar.ps1` lo comprueba ahora.
  * Código: `main/actualizar_logica.c` (las decisiones, sin ESP-IDF: `.\pruebas\probar_actualizar.ps1`) y `main/actualizar.c`. La descarga es `http` dentro de la red del tambo (`CONFIG_ESP_HTTPS_OTA_ALLOW_HTTP`); LactIA la bloquea desde internet.
  * Antes de esto: `porlasdudas/antes-de-ota-20261128/` (los archivos con la luz de Vigilat, el `sdkconfig` y ese firmware compilado, sin actualización por WiFi).
  * **Probado en la placa (sábado 28/11/2026)**: grabada por cable a las 18:45. Justo después, al reiniciarla por USB, se cortó dos veces a los ~3,4 s y desapareció el puerto; al desenchufarla quedó bien y no se repitió en 6 reinicios por USB ni en el de la actualización (causa sin determinar). De punta a punta, con la PC de desarrollo de servidor: instaló sola tras un minuto sin toques (4 MB en 28 s), se reinició sin colgarse, conservó la dirección del servidor, volvió a escuchar a Jarvis (modelo en su lugar nuevo) y se confirmó sola a los ~3 minutos.
  * **Falta**: probar en la placa una versión que no ande (vuelta atrás), publicar con alguien tocando la pantalla, desenchufar durante una descarga y cortar el WiFi justo después de instalar.

## El vigía de la conexión (29/11/2026)

**Por qué:** el domingo 29/11 la pantalla dejó de preguntar a las 14:34. A las 17:20 seguía encendida (desde las 00:04), cada
pedido a LactIA terminaba en `select() timeout`, no contestaba pings y no había avisado ningún corte de WiFi, así que no
reconectaba; el servidor respondía bien desde la PC. Causa sin determinar.

* **Qué hace** (`main/vigia_logica.c`, `.\pruebas\probar_vigia.ps1`; actúa `main/vigia.c`): con 3 minutos sin respuesta de
  LactIA corta y vuelve a conectar el WiFi (y de nuevo cada 3 minutos, `RED_EV_RECUPERAR`); a los 10 minutos reinicia.
* Cuenta como respuesta cualquier código HTTP, de las tarjetas o de la consulta de programa nuevo.
* No hace nada si alguien tocó la pantalla en el último minuto o si está instalando; con un programa en prueba no reinicia
  (volvería atrás: de eso se encarga la guardia).
* **Solo reinicia si desde que arrancó LactIA había contestado**: con el servidor apagado o la dirección mal puesta no queda en
  un reinicio sin fin. Antes de reiniciar saca el apagado del WiFi (`esp_wifi_stop`), que puede ser lo trabado; el chip de WiFi
  se resetea igual al arrancar.

## Luz de Vigilat (28/11/2026) — grabada en la placa y vista en verde

Un botón arriba a la derecha, en `lv_layer_top()` (se ve en cualquier solapa): verde «Vigilat OK», rojo «ALARMA (n)», gris
apagado / detenido / sin datos. Al tocarlo se abre la lista de avisos con un «Confirmo que lo vi» por aviso (hasta 5).
Código en `main/vigilat.c`; en `main.c`, una tarea (`pantalla_vigilat`) pregunta cada 8 s a `/api/iot/pantalla/vigilat` y
manda los «Confirmo» a `/api/iot/pantalla/vigilat/confirmar`. Qué se muestra lo decide el servidor
(`delpro-analitica/iot_pantalla.py::vigilat`; allá hay una prueba que cuida que la respuesta entre en los 16 KB y cada texto
en su buffer). Sin conexión o con el servidor sin actualizar queda gris: nunca verde sin saber. **Grabada el sábado
28/11/2026** con `porlasdudas/antes-de-ota-20261128/firmware-vigilat` (sin actualización por WiFi): arrancó sin errores y
el usuario la vio en verde. Falta: ver un aviso real en rojo y confirmarlo desde la pantalla (el recorrido de `pruebas/`
todavía no la incluye).

## WiFi configurable desde la pantalla (26/11/2026)

**Config → «Configurar WiFi»** (`main/pantalla_wifi.c`): buscar redes o escribir el nombre, poner la clave («Ver clave») y «Conectar».
La red elegida se guarda en la placa (NVS `lactia`/`red`, nombre y clave juntos); mientras no se elija ninguna vale la de `sdkconfig`.
La pantalla solo ve redes de **2,4 GHz** (el WiFi es el ESP32-C6) y, con clave, pide WPA2 o más.

  * **Las decisiones están en `main/red_logica.c`**, sin nada de ESP-IDF, y se prueban en la PC: `.\pruebas\probar_red.ps1`
    (compilador de Microsoft; 146 comprobaciones). `main/red.c` es lo que habla con el WiFi. Cambiar una regla = cambiar su prueba.
  * Reglas: la red guardada se reintenta **siempre** (1, 2, 5, 10, 20 y cada 30 s; antes se rendía a los 5 intentos y quedaba sin
    red hasta reiniciar); una red nueva **se guarda solo si da dirección** y si falla (3 intentos o 25 s) vuelve a la anterior;
    antes de cambiar corta la actual y espera el aviso (una dirección vieja no da por buena la nueva); mientras busca redes no
    intenta conectar. La clave no se escribe en el log, y el WiFi no guarda otra copia (`WIFI_STORAGE_RAM`).
  * **Probado en la placa**: buscar, clave mala, red inexistente, red buena, caída y reinicio con la red guardada; además, durante la
    prueba alguien la usó con el dedo y conectó otra red sin problemas. RAM interna libre después de WakeNet ~212 KB (antes ~223).
  * Recorrido de prueba: `pruebas/poner_capturas_wifi.py` (copiar `main.c` y `pantalla_wifi.c` antes y restaurarlos después de
    compilar; mismo modo que el de las tarjetas, más abajo). **Su segunda vuelta borra la red guardada desde la pantalla**, y si
    alguien toca la pantalla mientras corre, le cambia las capturas.
  * 26/11/2026: al arrancar, el primer intento de conexión falla (motivo 203) y entra al segundo; el firmware anterior hacía lo
    mismo ese día (dos veces), así que es del router y no de este cambio.
  * La copia de antes está en `porlasdudas/*.antes-de-wifi-20261126`. Se quitó `ESP_MAXIMUM_RETRY` de Kconfig.

## Tarjetas tomadas de LactIA (26/11/2026)

La pantalla ya no tiene tarjetas fijas. Pide `/api/iot/pantalla/tarjetas` y dibuja lo que llega: **qué tarjetas hay, sus textos, colores y
dial los decide el servidor** (`delpro-analitica/iot_pantalla.py`; ver su `CLAUDE.md`). Código: `main/tarjetas.c` (sensores y salidas),
`main/fuentes.c` + `main/fuentes/Montserrat-Medium.ttf` (acentos y eñes: las fuentes de LVGL no los traen y se completan con TinyTTF),
`main/ui_comun.h` (paleta y fuentes). `main.c` conserva historial, lavado, configuración y voz (el WiFi pasó a `red.c`).

  * Las grillas se rehacen solo si cambia QUÉ tarjetas hay (o la escala de un dial); si no, se actualizan en su lugar. Se deslizan si no entran.
    Un nombre o un «último dato» largo usa dos líneas y la tarjeta crece.
  * **Medido en la placa (26/11/2026)** con datos inventados, de 8 a 60 sensores y 32 salidas: sin cuelgues; la tarea de LVGL usa ~6 KB
    de pila (con los 8 KB de fábrica quedaban 2: ahora son 12), la de datos deja 4 KB de 8; RAM interna libre después de WakeNet
    ~220 KB (antes ~153). Los errores (sin conexión, servidor sin actualizar, respuesta rota, salida en uso) se muestran y se recuperan solos.
  * **Cómo ver la pantalla sin estar enfrente** (`pruebas/`): `servidor_de_prueba.py <delpro-analitica> 8099` sirve datos inventados armados
    con el código real y guarda las capturas; `poner_capturas.py` agrega a `main.c` un recorrido que saca capturas (`lv_snapshot`) y las
    manda (**copiar `main.c` antes y restaurarlo después**; revisar la IP de la PC en el script). Esa versión se compila aparte, con una copia
    de `sdkconfig` que tenga `CONFIG_LV_USE_SNAPSHOT=y`: `idf.py -B build_prueba -D SDKCONFIG=<copia> -p COM3 flash`.
  * Grabado el jueves 26/11/2026, una vez actualizado SERVER-DELPRO: con los datos reales dibujó 10 sensores y el log de arranque
    (90 s) no tuvo errores. **En la placa quedó después el de WiFi** (`porlasdudas/firmware-wifi-20261126`), que incluye esto.
  * Firmware guardado para volver atrás: `porlasdudas/firmware-anterior-20260830` (tarjetas fijas), `porlasdudas/firmware-tarjetas-20261126`
    y `porlasdudas/firmware-wifi-20261126`. Los `.bin` están sueltos en la carpeta (sin las subcarpetas que nombra `flash_args`); desde esa
    carpeta, con el Python de ESP-IDF (son de la tabla de particiones anterior a la actualización por WiFi, por eso `model` en 0x610000):
    `python -m esptool --chip esp32p4 -p COM3 -b 460800 write_flash --flash_mode dio --flash_size 32MB --flash_freq 80m 0x2000 bootloader.bin
    0x8000 partition-table.bin 0x10000 pantalla_lactia.bin 0x610000 srmodels.bin` (no toca la configuración guardada en la placa).
  * **LVGL y cJSON usan PSRAM** (`CONFIG_LV_USE_CUSTOM_MALLOC`, funciones en `main.c`): con tarjetas a demanda, dejarlos en la RAM
    interna podía dejar sin lugar a WakeNet (ver «El bug caro»). Al rehacer las tarjetas se loguea la RAM interna libre.
  * La copia de antes de este cambio está en `porlasdudas/*.antes-de-tarjetas-20261126` (de cuando el proyecto no tenía git).
  * Compilar y grabar (PowerShell):

        $env:IDF_TOOLS_PATH = 'C:\Users\MAXI\.espressif'
        $env:IDF_PYTHON_ENV_PATH = 'C:\Users\MAXI\.espressif\python_env\idf5.5_py3.14_env'
        $env:Path = "$env:IDF_PYTHON_ENV_PATH\Scripts;$env:Path"
        . C:\Espressif\frameworks\esp-idf-v5.5.5\export.ps1
        idf.py build
        idf.py -p COM3 flash

## Audio y palabra de activación "Jarvis" (30/08/2026) — EN CURSO

Estado al cortar: **la placa detecta audio y corre WakeNet sin colgarse,
pero todavía NO se confirmó que reconozca "Jarvis"** (quedó pendiente de
probar con voz; ver "Qué falta" al final de esta sección).

**El hardware de audio de esta placa FUNCIONA, y está medido.** El BSP de
Waveshare trae `bsp_audio_codec_microphone_init()` (ES7210, entrada) y
`bsp_audio_codec_speaker_init()` (ES8311, salida), que nunca se habían
usado en este proyecto. Se validó con una prueba de loopback (grabar 3s y
reproducir), repetida en 6 rondas para poder comparar silencio contra voz
— una sola pasada no distingue "el micrófono no sirve" de "nadie habló":

    ronda 1 (en silencio)   pico    369   promedio  34
    rondas 2-6 (hablando)   pico  32767   promedio ~370

El promedio salta 10x: el micrófono capta voz real, no ruido eléctrico.
`prueba_audio_loopback()` quedó en `main.c` marcada
`__attribute__((unused))` justamente para poder repetir esto si algún día
el audio parece fallar.

**Ganancia en 30 dB, NO en el máximo de 37.5.** A 37.5 el pico se clava en
32767 (recorte), y el audio recortado le juega en contra al
reconocimiento. A 30 el piso de ruido queda en pico ~220 / promedio ~18,
así que la voz entra con margen de sobra.

### La partición por defecto no alcanza: 1,5MB para 32MB de flash

Con solo agregar el códec de audio, el binario ya quedaba al **99%** de la
partición (`0x27f0` bytes libres). El esquema
`partitions_singleapp_large.csv` da 1,5MB a la app y desperdicia el resto
— esta placa tiene **32MB**. Se pasó a un `partitions.csv` propio: 6MB
para la app (quedó 76% libre) más una partición **`model` de 8MB**, que es
donde ESP-SR guarda los modelos de wake word (`esp_srmodel_init("model")`
los busca ahí por nombre; NO van dentro del binario). El modelo de Jarvis
pesa 291KB y se flashea en `0x610000`.

Ojo: después de cambiar la tabla de particiones hay que correr `idf.py
flash` COMPLETO, no `app-flash` — si no, la partición `model` queda vacía
y el log dice "no hay modelos en la particion 'model'".

### El bug caro: WakeNet se colgaba por falta de RAM INTERNA (no de PSRAM)

Síntoma: la placa arrancaba, cargaba el modelo, armaba el pipeline del AFE
(`[input] -> |VAD(WebRTC)| -> |WakeNet(wn9_jarvis_tts)| -> [output]`),
imprimía "escuchando..." y **se colgaba de inmediato**:

    Guru Meditation Error: Core 1 panic'ed (Load access fault)
    MCAUSE 0x5   MTVAL 0x50109400

**No se adivinó la causa: se decodificó.** `riscv32-esp-elf-addr2line`
sobre `MEPC` dio el punto exacto — adentro de la red neuronal de WakeNet:

    dl_esp32p4_sr_pointwise_conv1d_qacc_i16o16k8b16_loop_t  (SIMD del P4)
    <- dl_nn_pointwise_conv1d
    <- dl_layer_liglu_i16

La dirección que fallaba (`0x50109400`) y los registros vecinos caían
todos en `0x5010xxxx`, que en el ESP32-P4 es **LP-SRAM** — la memoria
chica de bajo consumo. Los kernels SIMD del P4 no pueden leer de ahí. Los
buffers terminaban en LP-SRAM porque **la RAM interna estaba agotada**, y
el heap cayó a lo único que quedaba.

**La causa de fondo: `CONFIG_CACHE_L2_CACHE_256KB`.** El P4 reparte 768KB
de RAM interna entre caché L2 y SRAM utilizable. La config de Waveshare
pedía 256KB de caché (el default de ESP-IDF es 128KB), y entre eso más
LVGL más WiFi quedaban **47KB libres, con el bloque más grande en 31KB** —
WakeNet no entraba. Bajando la caché a 128KB (manteniendo la línea de
128B que Waveshare eligió para la pantalla):

    antes:   47.335 bytes libres, mayor bloque  31.744
    después: 179.323 bytes libres, mayor bloque 102.400

y la placa dejó de colgarse. También se puso
`cfg->memory_alloc_mode = AFE_MEMORY_ALLOC_MORE_PSRAM` para que los
buffers grandes del AFE vayan a PSRAM (hay 32MB) en vez de pelear por la
interna — ayuda, pero por sí solo NO alcanzaba: el arreglo que destrabó
todo fue el de la caché.

**Moraleja para la próxima**: en el P4, "se cuelga con Load access fault
en una dirección `0x5010xxxx`" se lee como *falta RAM interna*, no como un
bug de la librería. Y antes de tocar nada, decodificar `MEPC` con
`addr2line` contra `build/pantalla_lactia.elf` — costó minutos y evitó
horas de probar cosas al azar.

### Cómo diagnosticar el audio sin adivinar

`tarea_alimentar_afe` loguea cada ~5s `feed vueltas=N fallos=N pico=N`, y
`tarea_detectar_jarvis` loguea los cambios del VAD (`VAD -> VOZ` /
`silencio`). Con esos dos se separan tres cosas que desde afuera se ven
igual: (a) no llega audio al AFE, (b) llega pero el AFE no ve voz, (c) ve
voz pero no reconoce la palabra. Sin eso, "no detecta Jarvis" es un
callejón sin salida.

Para capturar el log serie sin `idf.py monitor` (que es interactivo), hay
un script en el scratchpad de la sesión que abre COM4, resetea la placa
por DTR/RTS y guarda N segundos a un archivo. **Abrir el puerto solo NO
resetea esta placa** — se comprobó capturando y viendo timestamps de 41s,
o sea que seguía corriendo lo de antes; hay que hacer el toggle explícito.

### Calibración de "Jarvis": los valores NO están elegidos a ojo (30/08/2026)

Con los valores iniciales (ganancia 30 dB, umbral por defecto) **no
detectaba nunca**, aunque el micrófono y el VAD funcionaran bien. Se
calibró en dos etapas midiendo, no probando al azar.

**Etapa 1 — barrido de umbrales.** El AFE no expone el puntaje que le da el
modelo a cada intento, solo si superó el umbral: no hay forma de leer "por
cuánto no llegó". Así que se barrieron 0.70 → 0.10 en ventanas de 12 s
mientras la persona hablaba continuo. Resultado:

    umbral 0.70   pico de voz   267-677     0 detecciones
    umbral 0.50   pico de voz  9811-10866   2 detecciones
    umbral 0.40   pico de voz  5431         0 detecciones
    umbral 0.10   pico de voz ~5000         4 detecciones

Lo que manda es **con cuánto nivel llega la voz**, no el umbral: con la voz
fuerte detectaba hasta con el criterio más estricto. Por eso la ganancia
subió de 30 a 36 dB (con 30, la voz a distancia normal daba pico 2400-4700,
7-14% de la escala; nunca alcanzaba).

**Etapa 2 — turnos marcados de hablar/callarse, umbral fijo en 0.45.**
Detectar es la mitad; la otra mitad es NO dispararse sola, y para medir eso
hace falta saber cuándo había alguien hablando. Resultado: **9 detecciones,
todas con nivel de voz real (pico 2400-3965), y CERO disparos en los tramos
de silencio real (pico 111-353)**.

Valores que quedaron: `VOZ_GANANCIA_DB 36.0f` y `UMBRAL_WAKENET 0.45f`.

**Honestidad sobre qué arregló qué**: se cambiaron ganancia Y umbral juntos,
así que no está aislado cuál de los dos pesó más. La combinación está
validada; si en el tambo real (motores, agua corriendo) se dispara sola,
subir el umbral; si cuesta que enganche, bajarlo o subir la ganancia.

**Ojo con la pronunciación**: el modelo es `wn9_jarvis_tts`, entrenado con
la pronunciación inglesa ("yárvis"). Vale saberlo si alguien se queja de
que "no me entiende".

### Qué falta (retomar acá)

1. ~~Confirmar que detecta "Jarvis" con voz real.~~ **HECHO Y CALIBRADO
   (30/08/2026)** -- ver "Calibración" abajo. Lo que ya estaba probado
   antes (captura de 50s con nadie hablando, solo ruido ambiente):

       feed vueltas=1200 fallos=0 pico=70..644
       VAD -> VOZ / VAD -> silencio   (alternando)

   O sea: el micrófono entrega audio sin UN solo fallo de lectura en 1200
   ciclos, y el AFE procesa y distingue actividad del silencio. La cadena
   mic → feed → AFE → VAD está probada funcionando; los picos de 70-644
   son ruido ambiente (contra 32767 con voz, medido en la prueba de
   loopback). **Lo único sin verificar es el reconocimiento de la palabra
   en sí.** Si al probar el VAD marca `VOZ` pero nunca detecta, ajustar el
   umbral con `afe_handle->set_wakenet_threshold(afe_data, 1, valor)`
   (más bajo = más sensible).
2. ~~Tasks 8 y 9~~ **FUNCIONANDO DE PUNTA A PUNTA (30/08/2026).** Al
   detectar "Jarvis" se pausa el feed del AFE, se graban 4s por el mismo
   micrófono, se hace POST a `/api/iot/pantalla/voz`, se reproduce la
   respuesta por el parlante y se vuelve a escuchar. El cartel
   "Escuchando..." vive en `lv_layer_top()` para verse sobre cualquier
   solapa. Probado con voz real: 2 detecciones → 2 transcripciones →
   2 respuestas correctas habladas, sin nada perdido en el camino.

   **TRAMPA CONFIRMADA: `set_wakenet_threshold` NO tiene efecto si se lo
   llama en `iniciar_wake_word()`, apenas creado el AFE.** Hay que llamarlo
   DENTRO de `tarea_detectar_jarvis`, con el AFE ya corriendo (que es donde
   lo hace el ejemplo oficial de Espressif). Evidencia: con la llamada en
   el init, 0 detecciones en dos corridas con picos de voz de 3384 y 2750;
   moviéndola a la tarea, 3/3 y después 2/2 con picos equivalentes. El
   valor de retorno es 1 en los dos casos, así que **no sirve para darse
   cuenta** -- no hay señal de error, simplemente no surte efecto.

   **Lo que quedó imperfecto**: la palabra "Jarvis" no engancha siempre
   (~2 de 4-5 intentos en la última prueba). El comando en cambio anda
   100%: incluso una transcripción sucia como `'como alabado'` se
   interpretó bien, gracias a la comparación tolerante de
   `voz_comandos._menciona_lavado`. Para mejorar la tasa: bajar
   `UMBRAL_WAKENET` de 0.45 (a 0.45 se midieron CERO falsos positivos, así
   que hay margen) y/o subir la ganancia -- pero **volver a medir los
   falsos positivos** con turnos de silencio antes de dejarlo.

   Ojo también: el servidor tiene que estar corriendo **con
   `DELPRO_HOST=0.0.0.0`** (con el default `127.0.0.1` la pantalla no lo
   alcanza), y la primera consulta después de arrancar puede tardar
   ~40s por el arranque en frío de SQL Express -- no confundir eso con un
   problema de red. El endpoint loguea qué transcribió
   (`voz: N bytes -> transcripto ... -> ...`): es lo primero que hay que
   mirar cuando contesta "No entendí".
3. El backend ya está terminado y mergeado en `delpro-analitica`
   (commit `d717f45`) — el endpoint existe y funciona; hasta que exista
   esta mitad, nadie le pega.

## Touch invertido en los dos ejes: faltaba `touch_flags` (28-29/08/2026)

Se agregaron las solapas (Sensores/Actuadores/Lavado Automático/
Configuración) y la pantalla de histórico con botones de rango — y NINGÚN
botón de la fila superior de histórico (`< Sensores`, 7/15/30/180 días)
respondía al toque, mientras las tarjetas de sensores sí. Costó una sesión
entera de diagnóstico porque el síntoma parecía errático (un par de toques
sí funcionaban, la mayoría no) y todo lo demás — hit-test, entrega del
evento CLICKED, `lv_scr_load`, el refresco de pantalla — estaba probado y
andaba bien por log.

**La causa real: `app_main()` arma su propio `bsp_display_cfg_t cfg` a
mano y se olvidó de copiar `.touch_flags` del ejemplo original de Waveshare
(`08_lvgl_display_panel`).** Sin ese campo, queda en cero (`swap_xy=0,
mirror_x=0, mirror_y=0`) — pero ESTE panel necesita `mirror_x=1,
mirror_y=1` para que la lectura cruda del GT911 coincida con los píxeles
que dibuja la pantalla. El síntoma resultante es una inversión de 180° en
los dos ejes: un toque abajo a la derecha se reporta arriba a la izquierda.

**Por qué las tarjetas de sensores "andaban" y los botones no**: la grilla
de 12 tarjetas cubre casi toda la pantalla en un patrón repetido — un toque
con las coordenadas invertidas casi siempre cae IGUAL sobre alguna tarjeta
(hay una en cada posición). Los botones de histórico son chicos y están
solos en una franja angosta arriba: con las coordenadas invertidas, un
toque ahí cae en la mitad inferior de la pantalla, lejos de cualquier
botón. Por eso "toco una tarjeta y anda, toco un botón y no" parecía un bug
de esa pantalla en particular, cuando en realidad afectaba a TODA la
pantalla por igual.

**Cómo se encontró, en caso de que vuelva a pasar algo parecido**: nada de
lectura de logs por separado alcanzó hasta que se agregó una "retícula" de
diagnóstico — un punto magenta que salta a la posición exacta que reporta
`lv_indev_get_point()` en cada toque (reparentado a `lv_scr_act()` en cada
evento, para que se vea en cualquier pantalla). Verlo con los propios ojos
("toco abajo a la derecha, el punto aparece arriba a la izquierda") fue lo
que confirmó la inversión de 180° al toque, mucho más rápido que comparar
coordenadas por el log serie. Si vuelve a haber un problema de touch que
"parece errático", esa retícula (borrada de este archivo, pero es un
`lv_obj_t` circular sin `LV_OBJ_FLAG_CLICKABLE`, reparentado en el handler
de `LV_EVENT_PRESSED` del input device) es la forma más rápida de
diagnosticarlo.

**La configuración correcta**, en `app_main()`:
```c
bsp_display_cfg_t cfg = {
    .lv_adapter_cfg = ESP_LV_ADAPTER_DEFAULT_CONFIG(),
    .rotation = ESP_LV_ADAPTER_ROTATE_0,
    .tear_avoid_mode = ESP_LV_ADAPTER_TEAR_AVOID_MODE_TRIPLE_PARTIAL,
    .touch_flags = {
        .swap_xy = 0,
        .mirror_x = 1,
        .mirror_y = 1,
    },
};
```
Si en algún momento se cambia `.rotation`, no asumir que los mismos
`touch_flags` siguen valiendo — la relación entre rotación de pantalla y
espejado de touch es propia de cómo está armado FÍSICAMENTE este panel
(cable flex del GT911, orientación del LCD), no una fórmula general.

## Botones chicos pegados al borde: mas margen de toque

Los botones de rango y "< Sensores" quedaron con `lv_obj_set_ext_click_area`
(20-24px extra) y algo más grandes que el mínimo visual (64px de alto en vez
de 50) — no por el bug de arriba (que era 100% del área, no un problema de
precisión), sino porque en el camino se notó que estaban bastante pegados al
borde superior de la pantalla, donde cualquier imprecisión de toque real
los pierde fácil. Vale mantener este criterio (botones ≥60px de alto o con
área de toque extendida) para cualquier control nuevo cerca de un borde.

## IP del servidor: puede cambiar (DHCP)

`CONFIG_LACTIA_BASE_URL` en `sdkconfig` apunta a la IP LAN de la PC de
desarrollo (`C:\Users\MAXI\CLAUDE\delpro-analitica\`). Esa IP la asigna el
router por DHCP y **puede cambiar** entre sesiones (pasó de `.194` a `.213`
en esta sesión sin que nadie tocara nada) — si el ESP32 no logra conectar
(`ESP_ERR_HTTP_CONNECT` / "Connection reset by peer" en el log), lo primero
a chequear es `Get-NetIPAddress` en la PC, no asumir que el firmware está
mal.

## IP del servidor editable desde la pantalla (⚙ Configuración)

Dado que la IP de la PC de desarrollo cambió sola por DHCP durante esta
sesión (ver arriba) y eso obligaba a reflashear el firmware entero para
corregirla, se agregó un campo editable en la solapa Configuración
(dirección + teclado en pantalla + botón Guardar).

**Arquitectura**: `base_url` (buffer global, `BASE_URL_MAX_LEN=80`)
reemplaza el uso directo de la macro `CONFIG_LACTIA_BASE_URL` en las 4
tareas de red. Al arrancar, `cargar_base_url()` lee de NVS
(namespace `"lactia"`, clave `"base_url"`); si no hay nada guardado
todavía, cae al valor de Kconfig. `guardar_base_url()` valida que empiece
con `http://`/`https://`, escribe a NVS y actualiza el buffer en el mismo
paso.

**Sin mutex, a propósito**: `base_url` se escribe SOLO desde la tarea de
LVGL (al tocar "Guardar") y se lee desde las tareas de polling/historico/
actuador, que arman su URL con `snprintf` UNA VEZ POR CICLO (no la
cachean al arrancar la tarea, como sí hacían antes de este cambio -- ver
`tarea_polling`/`tarea_polling_io`, que ahora arman el `esp_http_client_config_t`
DENTRO del `while(1)`, no antes). Es una lectura de un buffer de texto
chico y de baja frecuencia; en el peor caso una sola lectura ve una URL a
medio escribir, esa conexión puntual falla sola y el ciclo siguiente ya ve
el valor completo. No vale la pena la complejidad de un mutex para esto.

**`tambo` (CONFIG_LACTIA_TAMBO) sigue siendo de Kconfig, no editable desde
la pantalla** -- no se pidió, y cambiar de tambo desde un dispositivo físico
instalado en un tambo específico no tiene mucho sentido de uso real.

## Cómo correr el servidor de LactIA para que la pantalla lo alcance

`python app.py` (a secas) escucha SOLO en `127.0.0.1` — hardcodeado en su
`if __name__ == "__main__"`, la pantalla NUNCA lo va a poder alcanzar así.
Para desarrollo con la pantalla en la red, correr `servidor.py` con
`DELPRO_HOST=0.0.0.0` (es lo que hace `iniciar.bat`), no `app.py` directo.
