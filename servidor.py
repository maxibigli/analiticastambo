# -*- coding: utf-8 -*-
"""Punto de entrada para PRODUCCIÓN.

Flask incluye un servidor de desarrollo que NO debe usarse en producción
(monohilo y sin robustez). Este script sirve la misma aplicación con
**waitress**, un servidor WSGI estable y pensado para Windows.

Uso:
    python servidor.py

Variables de entorno opcionales:
    DELPRO_HOST   127.0.0.1 = solo esta PC (por defecto)
                  0.0.0.0   = accesible desde otras PCs del tambo
    DELPRO_PORT   puerto (5310 por defecto)
"""
import msvcrt
import os
import sys

HOST = os.environ.get("DELPRO_HOST", "127.0.0.1")
PORT = int(os.environ.get("DELPRO_PORT", "5310"))

_LOCK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".servidor.lock")
_lock_fd = None  # se mantiene abierto mientras el proceso vive -- si se cierra, se libera el lock


def _tomar_lock_de_instancia_unica() -> bool:
    """True si conseguimos el lock (somos la única instancia). False si ya hay otra corriendo.

    En SERVER-DELPRO se vieron dos procesos servidor.py arrancados casi al
    mismo instante (Programador de tareas de Windows, causa puntual nunca
    confirmada del todo) -- cada uno con su propio ciclo de alertas de
    WhatsApp/Telegram/Email en segundo plano, mandando el doble de mensajes
    del resumen y de las alertas. En vez de perseguir la causa exacta del
    lado de Windows, la app se protege sola: si otra instancia ya tiene el
    lock, esta se cierra en vez de arrancar una segunda.

    Probado con un bind de socket primero y DESCARTADO: en Windows, sin
    SO_EXCLUSIVEADDRUSE, un segundo proceso puede bindear (e incluso robarle
    el puerto) a otro que ya está en LISTEN, aunque ninguno use SO_REUSEADDR
    -- no sirve para detectar el conflicto de forma confiable. Un archivo de
    lock sí es exclusivo en Windows mientras el descriptor siga abierto: si
    otro proceso ya lo tiene abierto, msvcrt.locking tira OSError al toque."""
    global _lock_fd
    try:
        fd = os.open(_LOCK_PATH, os.O_CREAT | os.O_RDWR)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except OSError:
        return False
    _lock_fd = fd
    return True


if __name__ == "__main__":
    # Chequeo ANTES de importar `app`: ese import es pesado (carga Flask entero)
    # y tarda unos segundos, y una instancia duplicada no tiene que llegar a
    # arrancar sus hilos de fondo (dos ciclos de alertas = cada aviso dos veces).
    if not _tomar_lock_de_instancia_unica():
        print(f"Ya hay otra instancia de Analitica DelPro corriendo (lock tomado en {_LOCK_PATH}). "
              "No se arranca una segunda -- cerrando esta.")
        sys.exit(1)

    from waitress import serve

    import versiones

    from app import app, iniciar_alertas_programadas, iniciar_cache_en_disco, iniciar_avisos_iot, iniciar_copia_alertas, iniciar_envios_informes, iniciar_identificacion_ia, iniciar_precalentado, iniciar_registro_de_errores, iniciar_reporte_repro, iniciar_vigilante

    # Los hilos de fondo se arrancan ACA y no al importar `app`: las pruebas, precalentar.py y los diagnósticos también la
    # importan, y no tienen que ir a la base por su cuenta ni mandar avisos.
    # Primero el archivo de errores (logs_panel/errores.log): lo que falle desde acá queda anotado.
    iniciar_registro_de_errores()
    # La versión que arranca queda anotada (la muestra el panel de despliegue). Si no se puede anotar, se arranca igual.
    try:
        versiones.registrar_arranque()
    except Exception as e:  # noqa: BLE001
        print(f"No se pudo anotar la versión en {versiones.REGISTRO}: {e}")
    # Antes del precalentado: lo que ya estaba calculado se ve al instante mientras se vuelve a leer.
    iniciar_cache_en_disco()
    iniciar_precalentado()
    # El ciclo de las 8:00/20:00 (alertas y resumen).
    iniciar_alertas_programadas()
    # El vigilante: solo esta instancia, la que tomó el candado, puede tener uno.
    iniciar_vigilante()
    # Idem la copia diaria de las alertas del mixer (ver alertas_guardadas.py).
    iniciar_copia_alertas()
    # Idem el aviso de sensores IoT que se quedan sin datos (ver iot_avisos.py).
    iniciar_avisos_iot()
    # Idem el envío programado de informes (ver informes_envios.py): lee informes.db cada minuto y recién cuando un horario vence calcula el informe.
    iniciar_envios_informes()
    iniciar_reporte_repro()
    # Idem el número de vaca de lo que mide la cámara de la Jetson, cruzando la hora con la puerta de selección de DelPro (ver ia_identificacion.py).
    iniciar_identificacion_ia()

    print(f"LactIA version {versiones.VERSIONES[0][0]} ({versiones.COMMIT})")
    print(f"Analitica DelPro escuchando en http://{HOST}:{PORT}  (Ctrl+C para salir)")
    # Muchos de estos hilos solo ESPERAN a la base: con 8, una docena de pedidos lentos dejaba sin contestar hasta el logo.
    # A SQL Server le llega lo mismo que antes, una consulta a la vez por servidor (db.py).
    serve(app, host=HOST, port=PORT, threads=24)
