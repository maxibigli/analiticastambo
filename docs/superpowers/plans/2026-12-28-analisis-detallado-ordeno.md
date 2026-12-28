# Análisis detallado del ordeño: plan

**Spec:** `docs/superpowers/specs/2026-12-28-analisis-detallado-ordeno-design.md`

**Global Constraints:** solo lectura; marcas `DIA_TAMBO`/`DESDE_CORTE`; `OPTION (MAXDOP 1…)`; nada del tambo anterior a la vista;
todo texto del servidor pasa por `escHtml`; colores que no usan rojo ni verde de estado.

**Review Focus:** ordeño que cruza la medianoche · vaca sin identificar · mangadas sin hora de fin · día comparado sin ese ordeño ·
cambiar de tambo con una respuesta en camino.

- [x] 1. `salas/*.sql_detallado(desde, hasta, col_manual)` y `detallado.analizar_dia(...)`, `detallado.comparar(...)` (puro). `tests/test_detallado.py`.
- [x] 2. `GET /api/rutina/detallado?fecha=&comparar=` (admin, 202 mientras lee). `tests/test_detallado_api.py`.
- [x] 3. Permiso `detallado`, pestaña, `templates/_detallado.html`, `olvidarRutina`. `tests/test_detallado_js.py` y vista en el navegador.
- [x] 4. `versiones.py`, CLAUDE.md, suite completa.
