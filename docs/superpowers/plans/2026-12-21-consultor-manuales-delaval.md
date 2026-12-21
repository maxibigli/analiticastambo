# Consultor de manuales — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Una app web chica donde se suben manuales PDF por empresa y equipo, y desde el celular se elige el equipo, se pregunta y se recibe una respuesta citando páginas, con la imagen de esas páginas debajo.

**Architecture:** Flask + SQLite (FTS5) en un contenedor Docker. Al subir un PDF se guarda, página por página, el texto (o una transcripción de Claude si casi no tiene) y una imagen WebP. Cada pregunta: Claude chico arma palabras de búsqueda → FTS5 elige 6 páginas del equipo → Claude responde solo con esas páginas, en streaming.

**Tech Stack:** Python 3.12, Flask, pypdfium2, Pillow, anthropic SDK, SQLite FTS5, pytest, Docker.

**Spec:** `docs/superpowers/specs/2026-12-21-consultor-manuales-delaval-design.md` (en el repo de LactIA hasta que exista el del consultor).

**Repositorio:** uno nuevo, `consultor-manuales` (todas las rutas de abajo son relativas a su raíz). Este plan y el diseño se copian a su `docs/`.

## Global Constraints

- Nunca un secreto en el código: `ANTHROPIC_API_KEY`, `CONSULTOR_ADMIN_CLAVE` por variable de entorno. Modelos por `CONSULTOR_MODELO_BUSQUEDA` (por defecto `claude-haiku-5-5`) y `CONSULTOR_MODELO_RESPUESTA` (por defecto `claude-sonnet-5-5`).
- Todos los datos en `DATOS_DIR` (por defecto `/datos`): `consultor.db`, `pdf/`, `paginas/`, `entrada/` (PDF copiados a mano para cargar).
- El PDF original nunca se sirve por HTTP. Solo imágenes de página.
- La respuesta usa solo las páginas enviadas; si no está, lo dice. Nunca contesta sobre otro equipo.
- Textos de la interfaz en castellano rioplatense; fechas con día de la semana.
- **Empresa** (pedido del usuario el 21/12/2026: «una carpeta por empresa»): cada manual tiene empresa (por defecto «DeLaval») y el desplegable agrupa por empresa.
- 6 páginas por respuesta (`PAGINAS_POR_RESPUESTA = 6`); página «con poco texto» = menos de 200 caracteres (`MIN_TEXTO = 200`); imagen 1400 px de ancho, miniatura 400 px; tope 10 preguntas por minuto por IP.

## Review Focus

1. Pregunta con caracteres que FTS5 interpreta (comillas, `-`, `AND`, `*`, `E300-12`, paréntesis) → nunca un error 500: se buscan como palabras. (Task 3)
2. Equipo sin páginas buscables todavía (manual cargándose o falló) → «Todavía no hay manuales listos para este equipo», sin llamar a Claude. (Task 5)
3. La búsqueda no encuentra ninguna página → «No lo encontré en los manuales de <equipo>», sin llamar a Claude para responder. (Task 5)
4. Claude no contesta, tarda más de 60 s o falta la clave → mensaje claro en pantalla y en el stream, nunca un 500 ni una respuesta a medias presentada como completa. (Tasks 4 y 5)
5. Manual de cientos de páginas → la carga procesa página por página sin tener todas las imágenes en memoria y, si se corta, al reiniciar sigue desde la última página guardada. (Task 2)

---

### Task 1: Base de datos y esqueleto

**Files:**
- Create: `consultor/__init__.py`, `consultor/config.py`, `consultor/db.py`, `requirements.txt`, `pytest.ini`, `.gitignore`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces:
  - `config.datos_dir() -> Path` (lee `DATOS_DIR`, crea subcarpetas).
  - `db.conectar() -> sqlite3.Connection` (WAL, `row_factory=Row`, crea el esquema).
  - Esquema: `manual(id, nombre, empresa, idioma, archivo, paginas_total, paginas_listas, estado TEXT CHECK in ('cargando','listo','error'), error, creado)`, `manual_equipo(manual_id, equipo, UNIQUE)`, `pagina(manual_id, numero, texto, origen TEXT CHECK in ('pdf','ia'), PRIMARY KEY(manual_id, numero))`, tabla virtual `pagina_fts(texto, manual_id UNINDEXED, numero UNINDEXED, tokenize='unicode61 remove_diacritics 2')`, `consulta(id, fecha, equipo, pregunta, terminos, paginas, respuesta, error)`.
  - `db.crear_manual(con, nombre, empresa, idioma, equipos: list[str], archivo) -> int`, `db.guardar_pagina(con, manual_id, numero, texto, origen)` (también en FTS), `db.equipos(con) -> list[dict(empresa, equipo, listo: bool)]`, `db.borrar_manual(con, manual_id)` (filas, FTS y carpeta de imágenes).

- [ ] **Step 1: Tests** `test_crear_y_listar_equipos` (manual con equipos «Rotativa E300» y «Lavado C200» de empresa «DeLaval» → `equipos()` devuelve los dos, `listo=False` hasta `estado='listo'`), `test_guardar_pagina_entra_en_fts` (`SELECT ... FROM pagina_fts WHERE pagina_fts MATCH 'vacio'` encuentra una página con texto «Vacío»), `test_borrar_manual_limpia_todo`, `test_un_manual_varios_equipos`.
- [ ] **Step 2:** `pytest tests/test_db.py` → FAIL.
- [ ] **Step 3:** Implementar `config.py` y `db.py`. `requirements.txt`: flask, pypdfium2, pillow, anthropic, gunicorn, pytest.
- [ ] **Step 4:** `pytest tests/test_db.py` → PASS.
- [ ] **Step 5:** Commit «Base de datos del consultor».

### Task 2: Carga de un PDF (texto, imágenes, páginas sin texto)

**Files:**
- Create: `consultor/ingesta.py`
- Test: `tests/test_ingesta.py`, `tests/conftest.py` (fixture que arma un PDF de 5 páginas con Pillow: 3 con texto, 1 solo imagen, 1 con 50 caracteres)

**Interfaces:**
- Consumes: `db.*` de Task 1.
- Produces: `ingesta.procesar(manual_id: int, describir: Callable[[bytes, str], str]) -> None` — abre `pdf/<id>.pdf` con pypdfium2, por cada página desde `paginas_listas+1`: texto con `get_textpage().get_text_range()`; imagen 1400 px y miniatura 400 px a `paginas/<id>/<n>.webp` y `<n>_m.webp`; si el texto tiene menos de `MIN_TEXTO` caracteres, `texto = describir(png_bytes, idioma)` con `origen='ia'` (si `describir` falla, se guarda el texto del PDF y sigue); actualiza `paginas_listas` en cada página; al final `estado='listo'`, ante una excepción general `estado='error'` con el motivo. `ingesta.en_segundo_plano(manual_id, describir)` lo corre en un hilo; `ingesta.reanudar_pendientes(describir)` relanza los manuales en `cargando` al arrancar.
- `ingesta.cargar_de_entrada() -> list[int]`: cada PDF de `entrada/<Empresa>/<archivo>.pdf` que no esté cargado se mueve a `pdf/` y se crea como manual con esa empresa y el nombre del archivo como nombre y equipo (editables después).

- [ ] **Step 1: Tests** `test_procesa_todas_las_paginas` (5 páginas, 5 webp + 5 miniaturas, estado `listo`), `test_pagina_sin_texto_usa_describir` (el `describir` falso se llama 2 veces y esas páginas quedan `origen='ia'`), `test_describir_falla_no_frena`, `test_reanuda_desde_la_ultima` (con `paginas_listas=3` solo procesa 4 y 5), `test_pdf_roto_queda_en_error`, `test_cargar_de_entrada_usa_la_carpeta_como_empresa`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementar (renderizar y cerrar cada página antes de la siguiente). **Step 4:** PASS. **Step 5:** Commit «Carga de manuales PDF».

### Task 3: Búsqueda

**Files:**
- Create: `consultor/busqueda.py`
- Test: `tests/test_busqueda.py`

**Interfaces:**
- Produces: `busqueda.consulta_fts(terminos: list[str]) -> str` (cada término entre comillas dobles escapadas, unidos con `OR`; vacío → `""`), `busqueda.buscar(con, equipo: str, terminos: list[str], n=6) -> list[dict(manual_id, manual, numero, texto, origen)]` — solo manuales `listo` de ese equipo, orden `bm25`; si una página elegida tiene menos de `MIN_TEXTO` caracteres suma la siguiente; sin repetidas; a lo sumo `n` + 2.

- [ ] **Step 1: Tests** `test_solo_el_equipo_elegido` (misma palabra en manuales de dos equipos → solo vuelve el pedido), `test_caracteres_raros_no_rompen` (parametrizado con `'"vacío"'`, `'E300-12'`, `'AND'`, `'(retiro'`, `'*'`, `''` → no levanta), `test_mejor_pagina_primero`, `test_pagina_corta_suma_la_siguiente`, `test_manual_cargando_no_entra`.
- [ ] **Step 2–5:** FAIL, implementar, PASS, commit «Búsqueda por palabras».

### Task 4: Claude (búsqueda, respuesta, descripción de páginas)

**Files:**
- Create: `consultor/ia.py`, `consultor/prompts.py`
- Test: `tests/test_ia.py` (cliente de Anthropic falso inyectado)

**Interfaces:**
- Produces:
  - `ia.terminos(pregunta, equipo, idioma, anterior: dict|None, cliente=None) -> list[str]` — modelo de búsqueda, pide JSON `{"terminos": [...]}` (hasta 15: palabras de la pregunta, sinónimos, en castellano y en el idioma del manual, códigos tal cual). Si la respuesta no es JSON válido o Claude falla, devuelve las palabras de la pregunta de 3 letras o más.
  - `ia.responder(pregunta, equipo, paginas: list[dict], imagenes: list[bytes], anterior, cliente=None) -> Iterator[str]` — modelo de respuesta en streaming, `timeout=60`, con el texto y la imagen de cada página rotulada «Manual X, pág. N». Levanta `ia.IAError(mensaje)` ante falta de clave, tiempo o error de la API.
  - `ia.describir(png: bytes, idioma) -> str` — transcribe el texto de la página y describe el esquema (para Task 2).
  - `prompts.RESPUESTA` exige: usar solo las páginas dadas; pasos cortos numerados; cada paso con «(Manual X, pág. N)»; si no está, decir «No lo encontré en los manuales de <equipo>» y qué páginas se revisaron; nunca dar valores que no figuren; contestar en castellano.

- [ ] **Step 1: Tests** `test_terminos_json_valido`, `test_terminos_si_falla_usa_palabras`, `test_responder_manda_paginas_e_imagenes_rotuladas` (el cliente falso recibe 6 bloques de imagen y los rótulos), `test_responder_incluye_anterior`, `test_sin_clave_levanta_iaerror`, `test_prompt_prohibe_inventar` (el prompt contiene «solo» y «No lo encontré»).
- [ ] **Step 2–5:** FAIL, implementar, PASS, commit «Llamadas a Claude».

### Task 5: Rutas web

**Files:**
- Create: `consultor/app.py`, `consultor/limite.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - `GET /api/equipos` → `[{empresa, equipo, listo}]`.
  - `POST /api/preguntar` `{equipo, pregunta (1–1000 chars), anterior?: {pregunta, respuesta}}` → `text/event-stream` con eventos `paginas` (`[{manual, numero, url, miniatura}]`), `texto` (trozos), `fin` y `error` (`{mensaje}`). Equipo sin páginas listas → evento `error` «Todavía no hay manuales listos para este equipo». Sin páginas encontradas → `texto` «No lo encontré…» y `fin`, sin llamar a `responder`. Registra en `consulta`.
  - `GET /pagina/<int:manual_id>/<int:n>.webp` y `_m.webp` → imagen, `Cache-Control: public, max-age=31536000, immutable`; 404 si no existe.
  - `limite.permitir(ip) -> bool` (10 por minuto, ventana deslizante en memoria); 429 si se pasa. IP = `CF-Connecting-IP` solo si la conexión viene de 127.0.0.1 o de la red del túnel; si no, `remote_addr`.
  - Admin: `GET/POST /admin/entrar` (clave contra `CONSULTOR_ADMIN_CLAVE` con `hmac.compare_digest`; sin la variable, admin deshabilitado con 503), `GET /admin`, `POST /admin/manuales` (multipart: pdf, nombre, empresa, idioma, equipos separados por coma), `POST /admin/manuales/<id>` (editar nombre/empresa/equipos), `POST /admin/manuales/<id>/borrar`, `POST /admin/cargar-entrada`, `GET /admin/manuales.json` (estado y avance).
  - `create_app(cliente_ia=None)`; al crear, `ingesta.reanudar_pendientes`.

- [ ] **Step 1: Tests** `test_equipos`, `test_preguntar_stream_ok` (cliente IA falso; eventos en orden paginas→texto→fin), `test_equipo_sin_manual_listo`, `test_sin_resultados_no_llama_a_claude`, `test_iaerror_va_como_evento_error`, `test_pregunta_vacia_o_larga_400`, `test_limite_429`, `test_pagina_cacheable_y_404`, `test_pdf_nunca_se_sirve` (ninguna ruta devuelve `application/pdf`), `test_admin_sin_clave_rechaza`, `test_admin_sube_y_procesa` (con el PDF de la fixture).
- [ ] **Step 2–5:** FAIL, implementar, PASS, commit «Rutas web».

### Task 6: Pantallas

**Files:**
- Create: `consultor/templates/index.html`, `consultor/templates/admin.html`, `consultor/templates/entrar.html`, `consultor/static/app.js`, `consultor/static/estilo.css`, `consultor/static/manifest.webmanifest`, `consultor/static/sw.js`, `consultor/static/icono-192.png`, `icono-512.png`
- Test: `tests/test_pantallas.py` (Playwright: Chromium ya instalado)

**Interfaces:**
- Consumes: rutas de Task 5.
- Pantalla principal (ver el boceto del diseño): desplegable agrupado por empresa (`<optgroup>`; los no listos deshabilitados con «(cargando)»), recuerda el último equipo en `localStorage`; cuadro de pregunta; «Preguntar» (deshabilitado mientras responde); respuesta con markdown simple (listas numeradas, negrita) escapando HTML; tira de miniaturas de las páginas citadas, que al tocarlas abre la imagen grande a pantalla completa; «Nueva consulta» borra la anterior; la conversación anterior queda arriba. Tema claro, letra base 18 px, botones de 48 px de alto.
- Admin: lista de manuales con empresa, equipos, avance («página 230 de 410»), páginas por IA, editar, borrar con confirmación, subir, «Cargar desde la carpeta de entrada». Se refresca cada 5 s mientras haya uno cargando.
- Service worker con scope `/`: cachea solo `static/` y las imágenes de página; nunca `/api/`.

- [ ] **Step 1: Tests** (servidor de prueba con IA falsa) `test_flujo_preguntar` (elige equipo, pregunta, aparece texto y 2 miniaturas, tocar una abre la grande), `test_texto_con_html_se_escapa` (`<img onerror>` en la respuesta no crea un elemento), `test_error_se_muestra`, `test_celular_375px_sin_scroll_horizontal`.
- [ ] **Step 2–5:** FAIL, implementar, PASS, commit «Pantallas».

### Task 7: Docker y puesta en marcha

**Files:**
- Create: `Dockerfile` (python:3.12-slim, usuario no root, `gunicorn -w 2 --threads 8 --timeout 120 consultor.app:create_app()`), `docker-compose.yml` (puerto 8080, volumen `./datos:/datos`, variables), `README.md` (cómo levantar, cargar el manual copiándolo a `datos/entrada/DeLaval/`, Cloudflare delante, que subir por la web pasa el límite de 100 MB de Cloudflare y se hace por la red local).
- Test: `tests/test_docker.sh`

- [ ] **Step 1:** `docker compose build` y `docker compose up -d`; `curl -s localhost:8080/api/equipos` → `[]`.
- [ ] **Step 2:** Copiar el PDF de prueba a `datos/entrada/DeLaval/`, `POST /admin/cargar-entrada` con la clave, esperar `listo`.
- [ ] **Step 3:** Commit «Docker y README».

### Task 8: Prueba con el manual real de la E300 (en el servidor del usuario)

- [ ] El usuario copia «MEMO interno – Rotativa E300 de DeLaval.pdf» (108 MB, en su Drive: Consultor de manuales › DeLaval) a `datos/entrada/DeLaval/` y lo carga desde admin.
- [ ] Anotar: páginas, cuántas fueron por IA, cuánto tardó la carga, costo aproximado.
- [ ] 10 preguntas reales de campo; anotar en cuántas la página citada era la correcta. Si la búsqueda falla seguido, evaluar el enfoque B (diseño).
