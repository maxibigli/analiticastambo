// La pantalla «WiFi», a la que se llega desde Config: buscar redes (o escribir el nombre), poner la clave y conectar.
#pragma once

#include "lvgl.h"
#include "red.h"

lv_obj_t *pantalla_wifi_construir(void (*volver)(void));   // arma la pantalla (con el candado tomado)
void pantalla_wifi_abrir(void);                            // desde un botón de LVGL

// Avisos del WiFi: llamarlas con el candado de la pantalla tomado.
void pantalla_wifi_estado(red_vista_t vista, const char *ssid, const char *ip);
void pantalla_wifi_halladas(const red_hallada_t *redes, int n, bool ok);
void pantalla_wifi_resultado(bool ok, const char *texto);
