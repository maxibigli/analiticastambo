// Cuando LactIA deja de contestar: volver a conectar el WiFi y, si ni así, reiniciar. Sin nada de ESP-IDF, para probarlo
// en la PC (pruebas/probar_vigia.ps1). El que mira y actúa es vigia.c.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define VIGIA_RECONECTAR_MS (3u * 60u * 1000u)    // sin respuesta: se vuelve a conectar el WiFi (y de nuevo cada tanto)
#define VIGIA_REINICIAR_MS (10u * 60u * 1000u)    // sigue sin respuesta, y antes andaba: se reinicia
#define VIGIA_QUIETA_MS (60u * 1000u)             // con alguien usando la pantalla no se toca nada

typedef struct {
    uint32_t ahora_ms;               // desde que arrancó
    bool respondio;                  // LactIA contestó alguna vez desde que arrancó
    uint32_t ultima_respuesta_ms;
    bool reconecto;                  // ya se probó volver a conectar
    uint32_t ultima_reconexion_ms;
    uint32_t ms_sin_toques;
    bool instalando;                 // bajando un programa nuevo (de eso se encarga la guardia de actualizar.c)
    bool en_prueba;                  // el programa que corre todavía no se confirmó: reiniciar lo haría volver atrás
} vigia_situacion_t;

typedef enum { VIGIA_NADA, VIGIA_RECONECTAR, VIGIA_REINICIAR } vigia_accion_t;

vigia_accion_t vigia_decidir(const vigia_situacion_t *s);
