# Equipo de visión ↔ LactIA (formato versión 1)

Cómo se hablan el **equipo de visión** de un tambo (una Jetson con las cámaras, con su propio proyecto) y **LactIA**.
El motor (cámaras, detección, puntaje de cada pasada, modelo) vive en el equipo; LactIA decide qué análisis están
encendidos, recibe lo que el equipo mide, lo cruza con DelPro y lo muestra. **El video y las fotos no viajan**: solo
mediciones chicas.

Lo que se enciende se maneja en LactIA, en ⚙ Configuración › 🧠 IA (uno por tambo). El código está en
`ia_analiticas.py` (qué está encendido y la clave), `ia_eventos.py` (el formato y lo que se guarda) y las rutas
`/api/ia/…` de `app.py`. Las pruebas, en `tests/test_ia_*.py`.

## Análisis, en el orden en que se van a ir sumando

| Clave | Análisis | Estado |
|---|---|---|
| `renguera` | Renguera: puntaje de 1 a 5 de cada pasada por la manga de salida | disponible |
| `celo` | Detección de celo | próximamente |
| `mastitis` | Detección de mastitis | próximamente |
| `score_corporal` | Score corporal: puntaje de 1 a 5 de la condición corporal. **Etapa 1 (hoy):** solo la foto de cada pasada, sin puntaje (ver `valor`) | disponible |
| `peso` | Pesaje | próximamente |

Un análisis que no está encendido en ese tambo se rechaza: el equipo tiene que preguntar antes (ver más abajo).

## Conexión

* Dirección: la de la PC de LactIA del tambo (desde la red del tambo, su IP; no hace falta salir a internet). `<tambo>` es el
  identificador del tambo en LactIA (el que se ve en la dirección que muestra la pantalla 🧠 IA).
* Clave: la genera un administrador en ⚙ Configuración › 🧠 IA › «Generar la clave del equipo». **Se ve una sola vez** y
  va en la cabecera `X-Token` de cada pedido. Una clave por tambo; si se genera otra, la anterior deja de servir. No se pone
  en el código ni en git: va en el archivo de configuración del equipo (por ejemplo un `.env` fuera del repositorio).
* Después de varios pedidos con una clave incorrecta desde la misma IP, LactIA contesta 429 unos minutos.

## 1. Preguntar qué análisis hacer

`GET /api/ia/ingreso/<tambo>/config`, cada 60 segundos. Cuenta también como latido: la pantalla de LactIA muestra al equipo
«Conectado» si llegó algo en los últimos 5 minutos.

```json
{"version": 1, "ahora": "2026-12-13T07:12:03",
 "analiticas": {"renguera": {"habilitada": true}, "celo": {"habilitada": false}, "mastitis": {"habilitada": false},
                "score_corporal": {"habilitada": false}, "peso": {"habilitada": false}}}
```

* `ahora` es la hora local de LactIA: sirve para ver si el reloj del equipo está bien puesto.
* Si LactIA no puede leer su configuración contesta **503** (no «todo apagado»): el equipo se queda con lo último que supo.

## 2. Mandar lo medido

`POST /api/ia/ingreso/<tambo>`, con un cuerpo JSON de hasta 256 KB y hasta 200 eventos por pedido:

```json
{"version": 1, "equipo": "jetson-1", "modelo": "renguera-0.3",
 "eventos": [
   {"id": "2026-12-13-0712-0031", "analitica": "renguera", "momento": "2026-12-13T07:12:03", "animal": 1234,
    "valor": 3.2, "confianza": 0.86, "camara": "manga", "clip": "2026-12-13/071203.mp4", "datos": {}}
 ]}
```

| Campo | Obligatorio | Qué es |
|---|---|---|
| `version` | sí | Siempre `1`. Otra versión se rechaza con 400. |
| `equipo`, `modelo` | no | Texto de hasta 40 letras: qué equipo manda y con qué versión del modelo. Se muestran en la pantalla. |
| `eventos` | no | Lista. Vacía = solo un latido. |
| `id` | sí | Lo pone el equipo, único por evento (hasta 64 letras, números, `_` `.` `:` `-`). Si el mismo evento llega dos veces, la segunda se cuenta como duplicada y no se guarda: por eso un reintento después de un corte es seguro. |
| `analitica` | sí | Una de las claves de arriba, encendida en ese tambo. |
| `momento` | sí | Hora local del tambo, `AAAA-MM-DDTHH:MM:SS`. Con zona horaria se pasa a la hora local de LactIA. No puede estar más de 10 minutos en el futuro ni tener más de 90 días. |
| `animal` | no | Número de la vaca en DelPro (entero mayor que 0). Sin él, o con `0`, la pasada queda **sin identificar**. |
| `valor` | sí (salvo en el score corporal) | La medida. Renguera: de 1 (camina bien) a 5 (renguea mucho), con decimales. Score corporal: de 1 a 5, o **sin `valor`** si es solo la foto de la pasada, todavía sin puntaje (LactIA la guarda y le pone el número de la vaca; sirve para armar el material con que se entrena el modelo). |
| `confianza` | no | De 0 a 1. LactIA solo cuenta las pasadas con la confianza mínima que tenga cargada el tambo (de fábrica, 60 %); las demás se guardan pero no se cuentan. |
| `camara`, `clip` | no | De dónde salió y cómo se llama el recorte **en el equipo** (hasta 40 y 200 letras). Es solo el nombre: el video no viaja. |
| `datos` | no | Un objeto con lo que el equipo quiera guardar de más (hasta 2 KB). |

Respuesta (200):

```json
{"ok": true, "recibidos": 1, "duplicados": 0, "rechazados": []}
```

Un evento inválido **no tira a los demás**: queda en `rechazados` con su posición, su `id` y el motivo
(`[{"indice": 3, "id": "…", "motivo": "«valor» de renguera va de 1 a 5."}]`). Los rechazados no se reenvían: se arreglan en el
equipo. LactIA guarda el último problema y lo muestra en la pantalla 🧠 IA.

## Errores y reintentos

| Código | Qué pasó | Qué hacer |
|---|---|---|
| 200 | Entró (mirar `rechazados`). | — |
| 400 | El pedido está mal formado (no es un objeto JSON, versión que no se entiende, más de 200 eventos). No se guardó nada. | Arreglar el equipo; no reintentar igual. |
| 403 | Clave incorrecta, tambo que no existe o dado de baja. | Dejar de insistir y avisar. |
| 413 | Pedido de más de 256 KB. | Mandar menos eventos por vez. |
| 429 | Demasiados intentos con una clave incorrecta. | Esperar unos minutos. |
| 503 o sin respuesta | La base de LactIA está ocupada o no hay red. | Reintentar con espera creciente **reenviando los mismos `id`**. |

## Qué NO mandar

Videos, fotos, caras de personas, ni claves o direcciones de las cámaras. Los números de vaca y los nombres de recorte quedan
en el archivo `ia_eventos.db` de la PC de LactIA, que no va al repositorio.

## Qué hace LactIA con lo que llega

Renguera: en 🧠 IA se ven las pasadas de los últimos días y las **vacas para revisar**: las que tienen al menos N pasadas
marcadas (puntaje desde X) dentro de los últimos D días, contando solo las de confianza suficiente. N, X, D y la confianza
mínima son parámetros del tambo (de fábrica 2 pasadas, puntaje 3, 7 días y 60 %). Más adelante van a aparecer también en la
ficha de la vaca y en las tareas.

## Control desde LactIA: ver la Jetson y configurarla desde la pantalla

Todo lo de arriba es el equipo hablándole a LactIA. Esto es al revés: **LactIA le habla a la Jetson**, dentro de la red del tambo, para
ver cómo está, cargarle las cámaras y decirle qué cámara mira cada análisis. Se maneja en ⚙ Configuración › 🧠 IA › **🎥 Jetson y
cámaras** (código: `ia_equipo.py` y las rutas `/api/ia/equipo…` de `app.py`; solo administradores): se escribe la dirección de la
Jetson (por ejemplo `192.168.1.50`) y el puerto (de fábrica 8780), y desde ahí se prueba la conexión, se cargan las cámaras, se prueba
cada una y se ve un cuadro, se elige qué cámara mira cada análisis y cómo se le pone el número a cada vaca, y se aplica.

* **Qué se guarda en LactIA** (`ia_config.json`, fuera de git): la dirección y el puerto de la Jetson, las cámaras (nombre, rol,
  protocolo, dirección, usuario, cuadros por segundo, si están activas) y lo que mira cada análisis. **La contraseña de una cámara no
  se guarda en LactIA**: se escribe en la pantalla, se manda una vez a la Jetson y se borra de la pantalla.
* **Lo que atiende la Jetson**, bajo `/api/v1` (HTTP, puerto 8780 de fábrica):

| Ruta | Qué hace |
|---|---|
| `GET /api/v1/estado` | Cómo está: motor, sistema (temperatura, memoria, disco, modo de energía), cola de envío, último contacto con LactIA, problemas, cámaras (y si anduvo la última prueba), análisis y versión de la configuración aplicada. |
| `GET /api/v1/config` | Lo que tiene aplicado (cámaras y análisis; nunca contraseñas). |
| `PUT /api/v1/config` | Aplica `{"version": N, "camaras": [...], "procesos": {...}}`. La Jetson lo vuelve a validar: no se fía de lo que llega, aunque venga firmado. |
| `POST /api/v1/camaras/<id>/probar` | Se conecta a la cámara, saca un cuadro y dice si anduvo, en cuánto tiempo y de qué tamaño, o por qué no. |
| `GET /api/v1/camaras/<id>/foto` | Ese cuadro, en JPEG (hasta 3 MB). No se guarda en ningún lado. |
| `PUT /api/v1/camaras/<id>/clave` | Guarda la contraseña de esa cámara: `{"clave": "…"}`. |

Cada cámara es `{"id", "nombre", "rol", "protocolo", "host", "puerto", "ruta", "usuario", "activa", "fps"}` (rol: `manga`, `entrada`,
`apartadora` u `otra`; protocolo: `rtsp` o `http`; hasta 8 cámaras) y cada análisis es
`"renguera": {"camara": "manga1", "identificacion": "delpro", "puertas": [], "desfase_s": null}` (ver «Ponerle el número de la vaca»).

**Cómo sabe la Jetson que un pedido es de LactIA: va firmado.** No hay otra clave que cargar: la llave es el **SHA-256 (en hexadecimal)
de la clave del tambo**, que LactIA ya guarda (solo ese hash, nunca la clave) y que la Jetson calcula de la suya. Cada pedido lleva
tres cabeceras:

* `X-Lactia-Momento`: segundos desde 1970 al armarlo.
* `X-Lactia-Nonce`: un número de un solo uso (16 a 64 letras hexadecimales).
* `X-Lactia-Firma`: HMAC-SHA256 con esa llave de las cinco líneas `momento`, `nonce`, `MÉTODO`, la ruta **con** su `?…` y el SHA-256 del
  cuerpo (vacío si no hay), separadas por saltos de línea.

La Jetson acepta el pedido si la firma coincide, si el reloj de LactIA está a menos de 5 minutos del suyo y si ese nonce no se vio
antes (un pedido grabado en la red no se puede repetir). Con el hash solo **no** se pueden mandar eventos a LactIA: ahí se compara el
hash de lo que llega con el guardado, y el hash de un hash no coincide.

Defensas de cada lado: LactIA solo le habla a la dirección cargada y solo si es de la red del tambo (10/8, 172.16/12, 192.168/16 o la
misma PC); no sigue redirecciones, no usa proxies y lee una cantidad acotada de lo que conteste. La Jetson solo atiende a direcciones
de esas mismas redes, bloquea cinco minutos a la que mande diez firmas malas y contesta 503 mientras no tenga la clave del tambo.
Los errores que muestra la pantalla son frases para una persona y nunca llevan una contraseña.

**Límite conocido: va en HTTP, sin cifrar.** La firma da autenticidad e integridad y evita repeticiones, pero no secreto: quien escuche
en la red del tambo ve el estado, los cuadros de prueba y, una vez, la contraseña de una cámara. No abrir ese puerto hacia afuera de la
red del tambo.

## Ponerle el número de la vaca a lo que mide la cámara

La cámara ve pasar una vaca pero **no sabe cuál es**. En ⚙ Configuración › 🧠 IA › 🎥 Jetson y cámaras, «Cómo se le pone el número a la
vaca» elige, por análisis, una de dos:

| Clave | Qué hace | Estado |
|---|---|---|
| `delpro` | LactIA cruza la hora de cada pasada con las lecturas de la puerta de selección que DelPro ya guardó. | hecho (esta sección) |
| `ninguna` | Las pasadas quedan sin número (cuentan aparte, no entran en la lista de vacas). | hecho |
| `lector` | Un lector propio en la Jetson, en el pasillo de salida. | **no está hecho** |

Si el equipo manda el número de la vaca en un evento (`animal`), **ese número nunca se toca**.

### Con DelPro: cruzando las horas (`ia_identificacion.py`)

La puerta de selección (DeLaval DSG, con su lector) identifica cada vaca que pasa, y DelPro guarda esa pasada con la vaca y la hora
(tablas `CMSSortResultEvent` y `CMSSortGateDevice`). Cruzando esa lista con la de la cámara por la hora se le puede poner el número a
cada pasada. **Solo lee la base de DelPro, como el resto de LactIA: no se conecta a ningún equipo de DeLaval ni lo escucha.**

Cómo se cruza (el orden importa):

1. **Un ordeño a la vez**: las pasadas se agrupan en ordeños (más de 20 minutos sin pasadas = otro ordeño), porque el reloj de la cámara
   y el de DelPro pueden derivar un poco entre un ordeño y otro, y dentro de uno no.
2. **La diferencia de hora** entre la cámara y la puerta: si el tambo la cargó (⚙ Configuración › 🧠 IA, «Diferencia de hora»), se usa
   esa; si no, LactIA la calcula sola midiendo la diferencia entre cada pasada y cada lectura cercana y buscando la que más se repite, y
   **exige que destaque sobre el ruido**. Hacen falta al menos **60 pasadas en el ordeño** para calcularla sola, y **30** con la diferencia
   cargada a mano; con menos, el ordeño se saltea y la pantalla dice por qué.
3. **Cuál de las dos horas de DelPro**: la puerta guarda cuándo el lector identificó a la vaca y cuándo la puerta la cortó. Se prueban
   las dos y se queda la que encaja más fino.
4. **A quién se le pone cada número**: una pasada solo recibe el número de una lectura si esa lectura la explica con **90 % de
   probabilidad o más**, y una lectura le sirve a una sola pasada. Si dos vacas pasaron casi juntas y no hay cómo distinguirlas, la
   pasada queda **sin número**: es preferible una pasada sin identificar a una atribuida a la vaca equivocada, porque un número
   equivocado ensucia la lista de renguera de otra vaca.

Lo que **no** se supone: que la cámara vea a todas las vacas ni que no tenga falsos positivos. Lo que sí: que lo que tarda una vaca de la
cámara a la puerta es parecido de una vez a otra. Si no lo es (desvío de más de 2,5 s), no se identifica nada y la respuesta lo dice.

**Cuánto acierta** (`evaluar_identificacion.py`, que toma las lecturas reales de un día de ordeño de la base de un tambo, arma pasadas de
cámara de mentira con una diferencia de hora y un ruido conocidos, y mide contra la respuesta verdadera): con 1,2 s de ruido, de las
pasadas a las que se les puso número **el 97,5 % eran de esa vaca**, y se identificó cerca de la mitad (**48,8 %**): el resto queda
sin número a propósito. Con más ruido la cobertura baja, no la precisión. Son pasadas simuladas: con una cámara real hay que volver a medir.

**Hasta dónde llega: lo que DelPro ya guardó.** Si la base de LactIA es una copia restaurada de DelPro, las pasadas más nuevas que esa
copia quedan esperando (sin número, no se pierden) y se identifican cuando la base se actualiza. Con la base en vivo, es casi
inmediato. **No es identificación en el momento**: para eso hace falta un lector propio o la lectura en vivo de la puerta (ver abajo).

**Cómo se pide:**

* En la pantalla, dentro de cada análisis, el bloque «Ponerle el número de vaca con DelPro» muestra cuántas pasadas hay y cuántas tienen
  número (del equipo, de DelPro o ninguno), qué salió la última vez (cifras por ordeño y por qué alguno no se pudo cruzar) y tiene dos
  botones: **Probar sin guardar** (hace todo menos guardar y muestra cómo saldría) e **Identificar ahora**. Se puede elegir cuántos días
  mirar (de 1 a 14) y «Rehacer», que vuelve a calcular también los números que ya había puesto DelPro (sirve si se cambió la diferencia
  de hora o las puertas). Identifica con lo **guardado**, no con lo que se está tipeando: con cambios sin guardar los botones esperan.
* Por ruta: `POST /api/ia/identificacion?tambo=<tambo>` (solo administradores, con sesión; **no es una ruta del equipo y no se
  autentica con la clave del tambo**) con un cuerpo JSON opcional
  `{"analitica": "renguera", "dias": 7, "rehacer": false, "simular": false}`. Contesta `{"resumen": {...}, "identificacion": {...}}`:
  pasadas revisadas, identificadas, dudosas, sin lectura de la puerta, con lectura sin número de vaca, en ordeños que no se pudieron
  cruzar, pendientes, y una fila por ordeño (diferencia de hora, desvío, qué parte encajó o el motivo por el que no se pudo). Errores:
  400 (algo mal pedido), 409 (ya hay una identificación del mismo análisis corriendo), 502 (la base de DelPro no contestó) y 503 (la base
  de eventos está ocupada).
* **Sola**: con el análisis encendido, un hilo de LactIA lo repite cada 30 minutos con las pasadas de los últimos 2 días, y solo trabaja
  si hay algo nuevo (pasadas sin número o lecturas nuevas de DelPro). Nunca corren dos a la vez para el mismo tambo y análisis.

Cada número puesto así queda marcado en `ia_eventos.db` (de dónde salió, la lectura de DelPro, la probabilidad y la diferencia de hora
que se usó), así que se puede deshacer.

### La identificación en el momento: queda como mejora

Con DelPro es siempre «después de pasar», y **es el camino que el tambo eligió** (lun 14/12/2026). Si algún día hace falta poner el número
de la vaca **mientras pasa** (por ejemplo para marcarla en una pantalla en la puerta) hay dos caminos, y los dos son un trabajo aparte:

1. **Un lector RFID propio en la Jetson**, en el pasillo de salida (`lector` en la tabla de arriba). Es independiente de DeLaval; lo que
   hay que resolver es el hardware, la antena y cómo se junta con la cámara.
2. **Leer en vivo lo que lee la puerta de DeLaval** (la DSG5 clasifica hasta en cinco direcciones con los lectores de DeLaval en el
   paso). DeLaval no publica cómo se conecta un tercero a ese lector ni a la puerta, así que **hace falta preguntarle a DeLaval y
   conseguir su permiso** antes de conectarse a cualquier equipo de ordeño o de selección. Hasta entonces no se toca nada.
