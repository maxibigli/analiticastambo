# Alta de un tambo desde la web, con la carpeta de sus backups

**Para qué.** Dar de alta un tambo (base propia, usuario de solo lectura, actualización automática) sin ayuda de nadie.
Hasta ahora la web solo anotaba la conexión y el resto estaba en «Nuevo tambo…» del panel, sin que la web lo dijera.

**Enfoques.** (1) La web pide y el panel de despliegue ejecuta: elegido. Se usa desde cualquier lado y el restore queda en un
solo lugar; pide que el panel esté abierto. (2) Solo en el panel: hay que entrar al servidor. (3) Todo en LactIA: a veces hay
que pararla para restaurar y se cortaría a sí misma.

**Cómo.**
- El panel publica en `logs_panel/` (fuera de git) que está vivo y qué carpetas de backups no tienen tambo: las hermanas de las
  que ya se usan. La web solo puede elegir una de ESA lista: no manda rutas.
- El pedido no lleva contraseña: se usa la de `delpro_lectura` que LactIA ya tiene. Solo superadministrador. Se toma una sola
  vez y vence a los 10 minutos.
- Un tambo nuevo no para LactIA. Si la base ya existe en el servidor, se pregunta antes de reemplazarla. Con varios rebaños se pregunta cuál.
- Un tambo que se agregó en la web y no tiene carpeta se completa en vez de rechazarse, con confirmación.
- El alta a mano queda como «Conectar a una base que ya existe», y no acepta la misma base y el mismo rebaño de otro tambo.

**Fuera.** Llevar el backup de la PC del tambo a Drive; elegir desde la web una carpeta raíz nueva (la primera se elige en el panel).
