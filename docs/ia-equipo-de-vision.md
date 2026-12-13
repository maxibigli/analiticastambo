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
| `score_corporal` | Score corporal | próximamente |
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
| `valor` | sí | La medida. Renguera: de 1 (camina bien) a 5 (renguea mucho), con decimales. |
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
