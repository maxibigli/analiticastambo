// El WiFi de la placa: conecta con la red guardada (la elegida en la pantalla o, si no hay, la del firmware), reintenta solo, busca
// redes y prueba una nueva. Las decisiones están en red_logica.c; esto habla con el WiFi de verdad. La clave no se escribe en el log.
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "red_logica.h"

#define RED_MAX_HALLADAS 40

// Avisos para la pantalla. Llegan desde la tarea del WiFi: el que dibuja tiene que tomar el candado de la pantalla.
typedef struct {
    void (*estado)(red_vista_t vista, const char *ssid, const char *ip);
    void (*halladas)(const red_hallada_t *redes, int n, bool ok);
    void (*resultado)(bool ok, const char *texto);
} red_avisos_t;

void red_iniciar(const red_avisos_t *avisos);   // una sola vez, con la pantalla ya armada
bool red_esperar_conexion(uint32_t ms);         // para el arranque: true si quedó conectada
bool red_conectada(void);
void red_pedir_red(const char *ssid, const char *clave);   // validar antes con red_validar
void red_pedir_busqueda(void);
void red_pedir_recuperar(void);                  // LactIA no contesta: cortar y volver a conectar
