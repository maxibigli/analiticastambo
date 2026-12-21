# Consultor de manuales DeLaval — diseño

Fecha: lun 21/12/2026. Estado: borrador para aprobar.

## Para qué es

Una app chica, aparte de LactIA, para que los técnicos e instaladores consulten desde el celular los manuales oficiales de
DeLaval cuando están en un tambo: eligen el equipo en un desplegable, escriben el problema y reciben los pasos a seguir,
citando la página del manual, con la imagen de esas páginas debajo. Palabras del usuario: «una pequeña aplicación donde lo
único que tenga que seleccionar la persona es la pregunta y sobre qué equipamiento en un combo desplegable», «para que lo
tengan todos en sus celulares».

**Éxito**: un técnico frente a una rotativa E300 con una alarma escribe lo que ve y en menos de un minuto tiene qué revisar
y en qué página del manual está, con el esquema a la vista.

## Objetivos

- Subir manuales PDF (de muchas páginas), cada uno asignado a un equipo.
- Desplegable de equipos (sale de los manuales cargados) + cuadro de pregunta + respuesta debajo.
- Respuesta en texto con la cita de cada dato («Manual E300, pág. 142») y las imágenes de esas páginas debajo (se tocan para
  ampliar).
- Pensada para el celular e instalable como app (manifest + service worker, como el check-list de LactIA).
- Corre en Docker en el servidor del usuario (tiene IP pública y servidores encendidos), con Cloudflare adelante.
- Primer equipo: rotativa DeLaval E300, con el manual más actualizado que tiene el usuario (lo adjunta él).

## No objetivos (por ahora)

- **Voz** («hablar con el sistema como con Duet»): va después, encima del consultor por texto. El diseño deja la puerta
  abierta (la consulta es una ruta HTTP que recibe texto y devuelve texto + páginas: un agente de voz con LiveKit Agents o
  Pipecat la puede llamar).
- Usuarios y contraseñas para consultar: decisión del usuario, «por ahora lo dejamos abierto con el link, después
  implementamos la seguridad».
- Búsqueda por significado (embeddings): se suma si la búsqueda por palabras se queda corta.
- Foto del equipo en la pregunta, historial por usuario, integración con LactIA o con la página oficial.

## Anti-objetivos (lo que lo haría fracasar aunque ande)

- **Que invente.** Si los manuales cargados no dicen la respuesta, tiene que decirlo («no lo encontré en el manual de E300»)
  en vez de dar valores, códigos de alarma o procedimientos de memoria. Un valor de vacío o un ajuste inventado en un equipo
  real es peor que no contestar.
- Que conteste sobre otro equipo distinto del elegido.
- Que los PDF completos se puedan descargar (son material de DeLaval con derechos de autor). Se muestran páginas sueltas
  como imagen, nunca el PDF. **Protección simple (decisión mía, el usuario dijo «como sea mejor»)**: cada página tiene una
  dirección fija y cacheable; con el enlace abierto se podrían bajar una por una. Se cierra cuando se agreguen usuarios.
- Que sea lenta o pesada en el celular con mala señal en el tambo.

## Restricciones

- Mismo stack que el resto del usuario: Python 3 + Flask, SQLite, Docker. Una sola imagen, un volumen para los datos.
- Claude por la API de Anthropic (`ANTHROPIC_API_KEY` en variable de entorno, nunca en el código).
- Los manuales pueden tener cientos de páginas.
- El idioma del manual todavía no se conoce (llega con el PDF). Las preguntas son en castellano.

## Enfoques considerados

- **A) Búsqueda por palabras + las 5 o 6 mejores páginas a Claude — ELEGIDO por el usuario.** Barato y rápido por pregunta,
  un solo proveedor externo. Riesgo: el técnico usa otra palabra que el manual; se compensa con un paso previo donde Claude
  arma la búsqueda con sinónimos (y en el idioma del manual).
- B) Búsqueda por significado (embeddings): encuentra páginas sin coincidir palabras, pero suma otro proveedor (Anthropic no
  ofrece embeddings) y otra pieza. Queda para después, sobre A.
- C) Mandar el manual entero en cada pregunta: simple, pero un manual de cientos de páginas puede pasar el máximo por
  consulta y cada pregunta sería cara y lenta. Descartado.

## Cómo funciona

### Cargar un manual (administrador)

Página `/admin`, protegida por una clave de administrador en variable de entorno (`CONSULTOR_ADMIN_CLAVE`). **Decisión mía**:
la consulta queda abierta por pedido del usuario, pero subir o borrar manuales abierto a cualquiera con el enlace no.

- Se sube el PDF y se eligen o escriben los equipos a los que aplica («Rotativa E300»; **decisión mía**: un manual puede
  aplicar a varios equipos, por ejemplo uno de lavado o de vacío común a varias salas), con un nombre y el idioma.
- **Tamaño**: Cloudflare corta los pedidos de más de ~100 MB. **Decisión mía**: `/admin` se usa desde la red local del
  servidor (sin pasar por Cloudflare), y además se puede copiar un PDF a una carpeta del volumen y cargarlo desde ahí.
- Al subir, en segundo plano: por cada página se guarda el texto y una imagen (PNG/WebP, ~1.400 px de ancho para leer
  esquemas, y una miniatura). El PDF original queda en el volumen, fuera de lo que se sirve.
- El texto de cada página se indexa con SQLite FTS5 (búsqueda por palabras, con `unicode61 remove_diacritics`).
- La pantalla muestra el avance («página 230 de 410»).
- **Páginas sin texto o con muy poco** (escaneadas, o esquemas): **decisión mía**, al cargar se le pasa la imagen de esa página
  a Claude para que transcriba el texto y describa el esquema, y eso se indexa. Es un costo de una sola vez por manual y evita
  que un manual escaneado deje la búsqueda vacía. La pantalla dice cuántas páginas fueron por este camino.
- Se puede borrar o reemplazar un manual.

### Preguntar (cualquiera con el enlace)

1. El técnico elige el equipo y escribe la pregunta.
2. **Armar la búsqueda**: una llamada corta a Claude convierte la pregunta en palabras de búsqueda, con sinónimos y en el
   idioma del manual («no retira» → «retiro, takeoff, ACR, desconexión»; los códigos de alarma tal cual).
3. **Buscar**: FTS5 sobre las páginas de los manuales de ese equipo, puntaje BM25; se toman las 6 mejores (y, si una página
   tiene poco texto, también la siguiente, porque los esquemas suelen continuar).
4. **Responder**: llamada a Claude con la pregunta, el texto y la imagen de esas páginas, y la instrucción de contestar solo
   con lo que dicen esas páginas, en pasos cortos, citando la página de cada paso, y decir claramente si no está.
   **Repreguntas (decisión mía)**: se manda también la pregunta y la respuesta anteriores de ese celular (solo la última),
   para que «¿y si sigue igual?» tenga sentido; el botón «Nueva consulta» lo borra.
5. **Mostrar**: la respuesta aparece debajo (se va escribiendo a medida que llega) y debajo las páginas citadas como
   imágenes, cada una con su número; tocarla la amplía.

La respuesta se guarda en un registro (pregunta, equipo, páginas usadas, respuesta, fecha) para ver después qué se pregunta y
dónde falla la búsqueda.

### Modelos

**Decisión mía, configurable por variable de entorno**: el paso 2 con un modelo chico y rápido (Haiku 5.5) y el paso 4 con
Sonnet 5.5, que lee bien imágenes y cuesta bastante menos que Opus por pregunta. Se cambia sin tocar código si la calidad no
alcanza.

### Pantalla

```
┌──────────────────────────────┐
│ Consultor DeLaval            │
│ Equipo: [Rotativa E300    ▼] │
│ ┌──────────────────────────┐ │
│ │ ¿Qué pasa?               │ │
│ └──────────────────────────┘ │
│              [ Preguntar ]   │
│──────────────────────────────│
│ 1. Revisar … (pág. 142)      │
│ 2. Verificar … (pág. 143)    │
│ ▢ pág.142   ▢ pág.143        │
└──────────────────────────────┘
```

Tema claro, letra grande, botones grandes para usar con guantes o manos mojadas. La pregunta anterior queda arriba al hacer
otra (historial solo en ese celular).

## Despliegue

- Repositorio propio (no dentro de LactIA). `Dockerfile` + `docker-compose.yml`; datos (SQLite, PDFs, imágenes) en un volumen.
- Detrás de Cloudflare (túnel o proxy, como el usuario ya publica otros servicios). Las imágenes de página se sirven con
  caché larga (no cambian).
- Variables: `ANTHROPIC_API_KEY`, `CONSULTOR_ADMIN_CLAVE`, y opcionales los modelos.

## Lo que decide quien construye

- Librería para leer el PDF y sacar las imágenes (preferir una con licencia permisiva, por ejemplo pypdfium2; PyMuPDF es AGPL).
- Detalles de la cola de carga en segundo plano, tamaño exacto de imágenes, formato.
- Prompts exactos, siempre que cumplan el anti-objetivo de no inventar y citen páginas.
- Tope de preguntas por minuto por IP para que el enlace abierto no se convierta en una factura (decisión mía: sí poner uno).

## Pendiente

- El PDF del manual de la E300 (lo adjunta el usuario): define idioma, si tiene texto o es escaneado, y la cantidad de páginas.
