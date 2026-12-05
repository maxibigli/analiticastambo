# Devolución semanal de la rutina de ordeño — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** pestaña «Devolución semanal» en «Rutina de ordeño»: vacas/h por turno y día, puntaje contra la semana anterior, bretes (espina) o vueltas (rotativa), fases contra objetivos propios, operarios de fosa por sector y vista de un brete vaca por vaca.

**Architecture:** un módulo puro de cálculo (`devolucion.py`), uno de configuración por tambo (`devolucion_config.py`, archivo fuera de git), una consulta `sql_devolucion` por tipo de sala, rutas nuevas en `app.py` con la caché asíncrona de siempre (202 «calculando»), y dos plantillas incluidas en `index.html`. No toca el score diario de `rutina.py`.

**Tech Stack:** Python 3 + Flask, SQL Server (solo lectura), `unittest`, HTML/CSS/JS sin librerías nuevas (barras y líneas dibujadas con HTML y SVG; sin Chart.js).

**Spec:** `docs/superpowers/specs/2026-12-05-devolucion-semanal-design.md` (aprobado el sábado 05/12/2026: «sí, dale, construilo así»).

**Correr tests** (uno por módulo): `C:/Python314/python.exe -X utf8 -m unittest tests.test_devolucion -v`. `app` se importa con `with mock.patch.object(threading.Thread, "start", lambda self: None): import app` (si no, el arranque toca la base de producción).

## Global Constraints

- DDM solo lectura; consultas con `MAXDOP`/`MAX_GRANT_PERCENT`; caché y 202 «calculando».
- Los nombres de personas quedan solo en `devolucion_config.json` (en `.gitignore`, con copia `.anterior`); nunca en pruebas, documentos, git ni en las herramientas del agente de IA.
- Solo administrador (permiso de pestaña `devolucion` y `@auth.requiere_rol("admin")`).
- Un objetivo vacío no pinta semáforo ni puntúa. Objetivos de arranque solo para `lamartina_local`: vacas/h verde ≥ 198, rojo < 190; brete verde ≤ 1080 s, rojo > 1320 s; completo 1020, salida 180, último retiro 780, ingreso 120, 1ª pezonera 210, colocación 120, ordeñe 570; ≤ 18 min ≥ 60 %, > 22 min < 5 %; día 06:00; 3 sectores. Cualquier otro tambo: sin objetivos, día 00:00, sin sectores.
- ▲ = mejoró, ▼ = empeoró, = si el cambio es menor a 2 vacas/h, 1 punto o 5 s.
- Fechas siempre con día de la semana; nunca «ayer»/«ese día». Tema del ecosistema en pantalla; impresión en claro, A4 apaisada.
- Un turno con imprevisto no entra en ningún promedio y se ve marcado.
- Sin commit ni push sin que el usuario lo pida. `app.py` y dos pruebas tienen cambios sin commitear de otra sesión: no tocar sus líneas. Nunca borrar archivos.

## Review Focus

1. Turno mal asignado: arranca antes de medianoche (La Ponderosa, 23:58), dos turnos pegados, o un turno partido por un corte — cada uno cae en su día y número (T1).
2. Un operario cargado con lo que no es suyo: puesto del lado 2 mal mapeado a su sector, reemplazo no aplicado, o configuración de puestos por lado que no coincide con los datos (aviso) (T3).
3. `devolucion_config.json` dañado se pisa, o un nombre sale para un operario, para «solo check-list» o por el túnel sin ser admin (T4, T6).
4. Semana sin datos, turno sin retiros, columnas en NULL, vacas sin identificar: la pantalla dice «sin datos», nunca 500 (T2, T3, T6).
5. Un imprevisto o un turno incompleto mueve un promedio sin avisar; un valor se pinta contra un objetivo vacío (T3).

---

### Task 1: Turnos (`devolucion.py`)

**Files:** Create `devolucion.py`, `tests/test_devolucion.py`.

**Interfaces — Produces:**
- `CORTE_TURNO_S = 5400`, `CORTE_BRETE_S = 600`
- `COLUMNAS = ("hora", "hora_id", "hora_pezonera", "hora_leche", "hora_fin", "puesto", "lado", "tanda", "vuelta", "sesion_maquina", "numero", "comodin", "recolocaciones", "deslizamientos", "patadas", "forzada")`
- `preparar(columns: list, rows: list) -> list[dict]`: cada visita `{entrada, hora_id, pezonera, leche, fin, puesto, lado, tanda, vuelta, sesion_maquina, numero, comodin, recoloc, desliz, patada, forzada, roto}`. `entrada = hora_id or hora`; `fin` None si no es posterior a `leche`; `roto = pezonera < entrada`.
- `turnos(visitas: list, sala: str, dia_arranca: str) -> list[dict]` ordenados por inicio: `{id: "AAAA-MM-DD|N", fecha: date, numero: int, inicio: datetime, visitas: list}`
- `horas_habituales(turnos: list) -> dict[int, int]` (minutos desde medianoche, promedio circular por número)
- `semana_defecto(ultima: date) -> date` (lunes)

**Reglas** (spec «Turno» y «Día de tambo», más lo medido al planear):
- Espina: corte por hueco > `CORTE_TURNO_S` sobre `entrada`. Un bloque con más de 1,5 × la mediana de tamaño y dos o más números de ordeño con ≥ 30 % de la mediana cada uno se separa por número.
- Rotativa: bloques por `sesion_maquina`; las visitas sin ella van al bloque a menos de 90 min.
- Número del turno = el `numero` más repetido (0 si no hay).
- Día: `inicio.date()`, menos 1 si `inicio.time() < dia_arranca`; con `dia_arranca` 00:00, un turno que arranca desde las 22:00 cuyo número arranca habitualmente a ≤ 60 min de medianoche cuenta para el día siguiente.
- Dos bloques con el mismo (día, número): se unen si entre uno y otro hay ≤ 3 h; si no, el más alejado de su hora habitual toma el número libre más cercano (0 si no queda).

- [ ] **Step 1: Pruebas que fallan** — `test_preparar_fin_invalido_y_pezonera_antes_de_la_entrada`, `test_madrugada_cuenta_para_el_dia_anterior` (02:00 del martes → lunes con 06:00), `test_turnos_pegados_se_separan_por_numero`, `test_pocas_vacas_con_otro_numero_no_parten_el_turno`, `test_corte_largo_dentro_del_turno_se_une`, `test_rotativa_turno_de_las_23_58_es_del_dia_siguiente`, `test_semana_defecto` (jue 03/12 → lun 23/11; dom 29/11 → lun 16/11; lun 30/11 → lun 23/11).
- [ ] **Step 2:** correr: fallan con `ModuleNotFoundError: devolucion`.
- [ ] **Step 3:** implementar.
- [ ] **Step 4:** correr: pasan.

### Task 2: Bretes y vueltas (`devolucion.py`)

**Interfaces — Consumes:** visitas y turnos de T1. **Produces:**
- `bretes(visitas: list, por_lado: int) -> list[dict]`: `{n, hora: datetime, lado, vacas: int, ingreso_s, primera_s, colocacion_s, ordene_s, salida_s, retiro_s, completo_s, registro_completo: bool, visitas, siguiente: datetime|None}`
- `vueltas(visitas: list) -> list[dict]`: `{n, hora, ordenos, duracion_s: float|None}`
- `minimo_completo(por_lado) = (8*por_lado+9)//10`, `minimo_medible(por_lado) = (2*por_lado+2)//3`

**Vacas sueltas** (hallado al construir, medido en La Martina del 23/11 al 01/12): un grupo (lado, tanda) de `max(1, por_lado // 10)` vacas o menos no es un brete. Sus vacas se suman al brete del mismo lado que había empezado a entrar antes de que se les pusiera la pezonera (si ninguno, al primero de ese lado): cuentan como vacas, marcadas `suelta`, y no fijan entrada, pezoneras, retiro ni registro completo. Sin esto, 3 bretes llenos daban una duración de menos de 8 minutos; los promedios cotejados casi no cambian.

**Reglas:** spec «Brete (espina)» y su tabla de fases, tal cual. Entrada del brete = menor `hora_id` (si nadie tiene, menor `entrada`). Primera/última pezonera sin las «rotas». Retiro posterior a la entrada del siguiente brete del lado: no cuenta. `registro_completo` = todas con id, ninguna comodín ni rota, todas con `fin`, `vacas ≥ minimo_completo` y con salida. Vuelta: duración = arranque de la siguiente − su arranque (`rutina._duraciones_de_vuelta`); la última queda en None.

- [ ] **Step 1: Pruebas que fallan** — `test_fases_de_un_brete` (4 vacas: entran 0/10/20/30 s, pezonera 100/110/120/130, retiro 600…630, siguiente del lado a los 900 → ingreso 30, primera 100, colocación 30, ordeñe 530, retiro 630, salida 270, completo 900), `test_retiro_posterior_al_brete_siguiente_no_cuenta`, `test_ultimo_brete_de_cada_lado_sin_salida`, `test_mas_de_diez_minutos_entre_entradas_son_dos_bretes`, `test_sin_identificar_no_fija_la_entrada_ni_da_registro_completo`, `test_minimos_por_puestos` (30 → 24 y 20; 16 → 13 y 11), `test_vueltas`.
- [ ] **Step 2–4:** fallan, implementar, pasan.

### Task 3: La semana (`devolucion.py`)

**Interfaces — Consumes:** T1, T2 y el dict de configuración de T4 (claves `dia_arranca`, `sectores`, `turnos`, `reemplazos`, `imprevistos`, `objetivos`). **Produces:**
- `sectores(por_lado: int, cantidad: int) -> list[tuple[int, int]]`
- `analizar_semana(visitas: list, visitas_anterior: list, lunes: date, sala: str, cfg: dict, por_lado: int) -> dict` (JSON puro) con: `sala, semana{desde,hasta}, anterior{desde,hasta}, datos_hasta, dia_arranca, turnos[{numero, etiqueta, nombre, dias[7]{fecha,id,ordenos,vacas_h,inicio,fin,imprevisto,auto,nota,color}, semana{clave:{valor,color,flecha}}, anterior{clave:valor}, bretes_completos, bretes_total, mejor_dia}], total{vacas_h, vacas_h_anterior}, metricas[{clave,texto,unidad,mejor,objetivo}], objetivos{}, detalle{id:{bretes[]|vueltas[]}}, operarios[{numero,sector,puestos,persona,etiqueta,reemplazo,fechas,bretes,arranca_s,coloca_s,termina_s,pct_ultimo,pct_recoloc,pct_desliz,pct_patadas}], sectores[[a,b]], avisos[str]`
- `detalle_turno(turno: dict, por_lado: int, cantidad_sectores: int) -> list[dict]`: bretes con `vacas[{puesto, sector, entra_s, pezonera_s, retiro_s, sin_id}]`
- Claves de métricas: espina `vacas_h, ingreso_s, primera_s, colocacion_s, ordene_s, salida_s, retiro_s, completo_s, pct_rapidos, pct_lentos`; rotativa `vacas_h, vueltas, vuelta_s, id_pezonera_s, ordene_s, pct_forzadas, pct_sin_id` (`vueltas` es la cantidad por turno, sin objetivo). Claves de `objetivos`: `vacas_h_verde, vacas_h_rojo, brete_verde_s, brete_rojo_s, ingreso_s, primera_s, colocacion_s, ordene_s, salida_s, retiro_s, completo_s, pct_rapidos, pct_lentos, vuelta_s, id_pezonera_s, pct_forzadas, pct_sin_id`.

**Reglas:** spec «Vacas/h», «Turno con imprevisto», «Brete», «Rotativa», «Operarios de fosa», «Configuración» (▲ = ▼). Ordeños: espina, todas las filas; rotativa, las que tienen `leche`. Tiempo: 1ª pezonera (rotativa: 1ª leche) → último retiro. Promedio de semana = media simple de turnos sin imprevisto; total = media de las medias. Fases = media de bretes con registro completo de turnos sin imprevisto; porcentajes sobre bretes con duración y `vacas ≥ minimo_medible`, con los límites `brete_verde_s`/`brete_rojo_s` (1080/1320 si faltan, sin color). Sector del puesto = `((puesto-1) % por_lado)+1`. Operarios: medianas sobre bretes completos donde el sector tiene al menos la mitad de sus puestos; persona = reemplazo `"fecha|numero|sector"` o el nombre del turno; sin nombre, «Sector N (puestos a–b)». Aviso si un lado usa más puestos que `por_lado`, si la consulta vino cortada o si no hay datos en la semana.

- [ ] **Step 1: Pruebas que fallan** — `test_vacas_h_y_promedio_sin_imprevisto`, `test_imprevisto_automatico_bajo_90_por_ciento` (y no entra en el promedio), `test_marca_a_mano_pisa_la_automatica` (en los dos sentidos), `test_sin_objetivo_no_hay_color`, `test_colores_y_flechas` (cambio de 1,9 vacas/h → «=», 2 → «▲»; 5 s más lento → «▼»), `test_mejor_dia_no_es_un_imprevisto`, `test_sectores_reparto` (30/3, 16/3 → 6,5,5), `test_operarios_por_sector_y_reemplazo`, `test_lado_2_usa_sus_puestos`, `test_semana_vacia_y_avisos`, `test_aviso_si_los_puestos_no_entran`, `test_rotativa`.
- [ ] **Step 2–4:** fallan, implementar, pasan.

### Task 4: Configuración (`devolucion_config.py`)

**Files:** Create `devolucion_config.py`, `tests/test_devolucion_config.py`; Modify `.gitignore`.

**Interfaces — Produces:** `RUTA`, `ConfigError(ValueError)`, `defectos(tambo) -> dict`, `leer(tambo, ruta=None) -> tuple[dict, str|None]`, `guardar(tambo, cambios: dict, ruta=None) -> dict` (claves `dia_arranca, sectores, turnos, reemplazos, objetivos`), `marcar_imprevisto(tambo, turno_id: str, imprevisto: bool|None, nota: str = "", ruta=None) -> dict`. `turnos = {"1": {"nombre": "", "sectores": ["", ...]}}`, `imprevistos = {"AAAA-MM-DD|N": {"imprevisto": bool, "nota": str}}`.

Patrón de `vigilat_config.guardar`: validar, copia `.anterior`, escribir `.tmp`, `os.replace`. Un archivo que existe y no se puede leer no se pisa nunca: `guardar` y `marcar_imprevisto` lanzan `ConfigError`. Límites: nombre ≤ 40, nota ≤ 200, sectores 0–10, objetivos número ≥ 0 o None, `vacas_h_rojo ≤ vacas_h_verde`, `brete_verde_s ≤ brete_rojo_s`.

- [ ] **Step 1: Pruebas que fallan** — `test_sin_archivo_solo_la_martina_trae_objetivos`, `test_guardar_y_leer_por_tambo_deja_anterior`, `test_archivo_danado_no_se_pisa`, `test_valores_invalidos`, `test_marcar_y_sacar_imprevisto`, `test_objetivo_vacio_queda_vacio`, `test_archivo_fuera_de_git` (los tres nombres en `.gitignore`).
- [ ] **Step 2–4:** fallan, implementar, pasan.

### Task 5: Consultas por sala

**Files:** Modify `salas/convencional.py`, `salas/rotativa.py`, `salas/__init__.py` (interfaz); Test `tests/test_devolucion_api.py`.

**Interfaces — Produces:** `salas.de(tambo).sql_devolucion(desde: str, hasta: str) -> str`: columnas = `devolucion.COLUMNAS`; fechas validadas con `rutina.validar_fecha`; margen `desde − 12 h` a `hasta + 1 día + 18 h`. Espina: `SessionMilkYield` + `SessionMilkYieldEx` + `BasicAnimal` (pezonera = leche = `BeginTime`; `numero = SessionNo`). Rotativa: los JOIN de `rutina.sql_rendimiento` (pezonera = `CMSDeviceVisit.VerifiedTime`, leche = `SessionMilkYield.BeginTime`).

- [ ] **Step 1:** prueba `test_consultas_son_de_solo_lectura_y_traen_las_columnas` (las dos pasan `db.validate_sql` y nombran todas las columnas; fecha mala → `ValueError`). Falla.
- [ ] **Step 2:** implementar; pasa.
- [ ] **Step 3:** correr cada consulta contra las copias locales (La Martina, semana del 23/11; La Ponderosa, semana del 09/11) con un script del scratchpad; anotar filas y segundos en el ledger.

### Task 6: Rutas y permiso

**Files:** Modify `app.py`, `auth.py`; Test `tests/test_devolucion_api.py`.

**Interfaces — Produces:**
- `GET /api/rutina/devolucion?tambo=&semana=AAAA-MM-DD` → 202 `{calentando}` o la salida de `analizar_semana` + `problema_config`; `semana` se lleva a su lunes; sin `semana`, `semana_defecto(_ultimo_dia_datos(tambo))`.
- `GET /api/rutina/devolucion/turno?tambo=&semana=&turno=` → `{turno, bretes}` (solo espina; 404 si no existe).
- `GET|POST /api/rutina/devolucion/config?tambo=` → `{config, problema, sala, por_lado}`; POST solo JSON; `ConfigError` → 400 (archivo dañado → 409).
- `POST /api/rutina/devolucion/imprevisto` `{tambo, turno, imprevisto, nota}`; solo JSON.
- Caché por (tambo, lunes), TTL 900 s, refresco si venció, a lo sumo 4 semanas guardadas por tambo.
- `auth.PAGINAS_POR_ROL["admin"]` suma `"devolucion"`.

- [ ] **Step 1: Pruebas que fallan** — `test_frio_202_y_pide_las_dos_semanas`, `test_con_datos_200`, `test_operario_y_checklist_no_entran` (403 en las cuatro rutas), `test_post_sin_json_se_rechaza`, `test_config_danada_avisa_y_no_se_pisa`, `test_semana_mala_400`, `test_guarda_a_lo_sumo_cuatro_semanas`, `test_el_agente_no_tiene_estas_rutas`.
- [ ] **Step 2–4:** fallan, implementar, pasan; correr `tests.test_usuarios`.

### Task 7: Pantalla

**Files:** Create `templates/_devolucion.html`, `templates/_devolucion_config.html`; Modify `templates/index.html` (botón y `{% include %}` dentro de `#page-rutina`, `RUTINA_TABS`, `prepararTabRutina`, pestaña de ⚙ Configuración y su línea en `cargarConfiguracion`); Test `tests/test_devolucion_api.py`.

Cada plantilla trae su CSS y su script en una función propia (como `_vigilat.html`), usa `pedirJSON`, `escHtml` y `tamboActual`, y publica `window.cargarDevolucion` / `window.cargarDevolucionConfig`. Pantalla: selector de semana y «Imprimir»; vacas/h (clic en una celda marca o desmarca imprevisto con nota); puntaje; bretes o vueltas de un turno comparado con otro; fases contra objetivos; operarios con las dos advertencias de la spec; ver un brete (◆ entra ■ pezonera ▲ retiro). Al pie, «Cómo se mide»: las reglas de la spec en pocas líneas (la spec pide que ningún número quede sin decir cómo se calculó). Impresión: `beforeprint` pasa a claro y `afterprint` lo devuelve, A4 apaisada, solo la devolución.

- [ ] **Step 1: Prueba que falla** — `test_pestana_solo_para_admin` (el HTML del admin tiene `data-tab="devolucion"`, `panel-devolucion` y `config-devolucion-card`; el del operario, no).
- [ ] **Step 2–4:** falla, implementar, pasa.
- [ ] **Step 5:** en el navegador integrado con `lamartina_local` y `ponderosa_local`: carga, selects, marcar imprevisto, configuración, celular (375 px) y vista de impresión; consola sin errores.

### Task 8: Cotejo, documentación y revisión

- [ ] Comparar `analizar_semana` con los datos de `lamartina_local` contra el cotejo de la spec: semana del 23/11 por turno 200 · 196 · 198 (con vie 27 18 hs y dom 29 10 hs y madrugada marcados) y semana anterior 201 · 195 · 194.
- [ ] Sumar a `CLAUDE.md` una sección corta (qué es, dónde está, cómo mide, qué no cierra con el informe), sin nombres.
- [ ] Correr todos los módulos de `tests/`.
- [ ] Un revisor nuevo sobre el diff (sin las líneas de la otra sesión); arreglar lo que encuentre.
