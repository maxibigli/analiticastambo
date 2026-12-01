// Actualización del programa por WiFi: pregunta a LactIA si hay uno nuevo, lo baja y lo instala (solo si está firmado
// con la clave del proyecto) y, si el nuevo no anda, vuelve al de antes. Ver actualizar.c y actualizar_logica.h.
#pragma once

#include <stdbool.h>

#include "lvgl.h"

// Lo PRIMERO en app_main, apenas lista la memoria (NVS): mira si el programa que corre está en prueba o si una
// instalación falló, y arranca la guardia (vuelve atrás o reinicia aunque lo demás se cuelgue).
void actualizar_vigilar_arranque(void);

// Con la red ya inicializada. `base_url` es el buffer con la dirección de LactIA: se lee en cada vuelta, así vale la que
// se cambie desde Configuración.
void actualizar_iniciar(const char *base_url);

// Al final de app_main: el programa llegó a arrancar entero (hace falta para confirmar uno recién instalado).
void actualizar_arranque_completo(void);

// Al armar la pantalla de Configuración (con la pantalla bloqueada): el renglón del programa y el botón «Buscar
// actualización», a `y` del borde de arriba.
void actualizar_en_config(lv_obj_t *pantalla, int y);

// Para el vigía de la conexión (vigia.c).
bool actualizar_instalando(void);
bool actualizar_en_prueba(void);
