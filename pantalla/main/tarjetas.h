// Las tarjetas de sensores y de salidas. Las arma el servidor de LactIA (iot_pantalla.py), las mismas de la pagina
// "Monitoreo IoT": aca solo se dibujan. Todas las funciones se llaman con la pantalla bloqueada (bsp_display_lock).
#pragma once

#include "cJSON.h"
#include "lvgl.h"

typedef void (*tarjetas_abrir_historial_t)(const char *clave, const char *titulo, const char *unidad);
typedef void (*tarjetas_pedir_pulso_t)(const char *canal);

// Prepara las dos grillas (quedan con un mensaje de espera hasta que llegue la primera respuesta).
void tarjetas_iniciar(lv_obj_t *grilla_sensores, lv_obj_t *grilla_salidas,
                      tarjetas_abrir_historial_t abrir_historial, tarjetas_pedir_pulso_t pedir_pulso);

// Redibuja solo si cambio que tarjetas hay; si no, actualiza textos, colores y agujas en su lugar.
void tarjetas_actualizar_sensores(const cJSON *sensores);
void tarjetas_actualizar_salidas(const cJSON *salidas);

// Lo que contesto el servidor a un pulso (202 aceptado, 409 salida en uso, 0 sin conexion).
void tarjetas_resultado_pulso(const char *canal, int status);
