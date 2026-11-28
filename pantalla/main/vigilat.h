// La luz de Vigilat (los avisos del tambo) en la pantalla: un boton arriba a la derecha, sobre cualquier solapa. Verde si
// esta todo bien y rojo si hay avisos esperando que alguien confirme; al tocarlo se ven y se confirman. Que se muestra lo
// decide el servidor (/api/iot/pantalla/vigilat, iot_pantalla.vigilat). Todas las funciones se llaman con la pantalla
// bloqueada (bsp_display_lock).
#pragma once

#include "cJSON.h"
#include "lvgl.h"

typedef void (*vigilat_pedir_confirmar_t)(int id);

// Crea el boton (en lv_layer_top). Arranca en gris hasta que llegue la primera respuesta.
void vigilat_iniciar(vigilat_pedir_confirmar_t pedir_confirmar);

// Lo que contesto el servidor: {"estado", "texto", "total", "avisos": [{"id", "titulo", "cuando", "texto"}]}.
void vigilat_actualizar(const cJSON *raiz);

// No se pudo preguntar (sin conexion, servidor sin actualizar): el boton queda gris con ese texto. No se puede saber si
// hay una alarma, asi que no se muestra verde ni la lista vieja.
void vigilat_sin_datos(const char *texto);

// Como salio un «Confirmo»: status HTTP (200 bien, 409 ya estaba confirmado, 0 sin conexion).
void vigilat_resultado(int id, int status);

// Cierra la lista (al volver sola a Sensores por inactividad).
void vigilat_cerrar(void);
