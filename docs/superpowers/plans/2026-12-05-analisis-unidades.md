# Análisis por unidad de ordeño — plan (05/12/2026)

Diseño: `docs/superpowers/specs/2026-12-05-analisis-unidades-design.md` (aprobado con «si dale»).

Cada tarea: primero las pruebas (vistas fallar), después el código. Sin commits ni push hasta que se pidan.
Estado: las 7 tareas hechas el sábado 05/12/2026 y subidas a git el domingo 06/12/2026; sin probar en SERVER-DELPRO. El
avance, en el registro de `.superpowers/sdd/2026-12-05-analisis-unidades/progress.md`.

1. **Cálculo: unidades, limpieza y comparación** — `unidades.py` (`COLUMNAS`, `unidad_de`, `agregar`).
   Pruebas (`tests/test_unidades.py`): puestos 1 y 31 caen en la unidad 1; sin compartir no se juntan; sala mal configurada
   se avisa y no calcula; duraciones, leche y conductividad inválidas se descartan; lo esperado sale de la misma vaca en
   otras unidades; el comodín usa lo de la sala.
2. **Cálculo: puntaje** — `unidades.analizar`. Pruebas: una vaca que patea no hunde unidades; la unidad rota queda última;
   tolerancia, piso, sentido (sube, baja, ambos); nunca menos de 0; mínimo de ordeños; peso 0; medida sin datos; el
   episodio solo en sus días; falla de un solo lado contra los dos.
3. **Configuración** — `unidades_config.py` + `.gitignore`. Pruebas (`tests/test_unidades_config.py`): de fábrica, guardar,
   vacío vuelve a fábrica, inválidos, archivo dañado no se pisa, copia `.anterior`.
4. **Consultas** — `sql_unidades(desde, hasta)` en las dos salas, mismas columnas. Probar contra las copias locales (filas y
   segundos).
5. **API y permisos** — `app.py` (GET análisis con caché y 202; GET/POST config) y «unidades» solo admin en `auth.py`.
   Pruebas (`tests/test_unidades_api.py`) y `tests/test_usuarios.py`.
6. **Pantalla** — `templates/_unidades.html` y la pestaña en `index.html`. `node --check`; verificar en el navegador con las
   copias locales (rotativa y espina, celular).
7. **Cierre** — sección en `CLAUDE.md`, todas las pruebas, un revisor, informe.
