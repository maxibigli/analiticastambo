// Actualización por WiFi: las decisiones, sin nada de ESP-IDF, para probarlas en la PC
// (pruebas/probar_actualizar.ps1). Lo que habla con LactIA, con la memoria y con la pantalla está en actualizar.c.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ACT_ID_LARGO 65     // la huella de un programa (SHA-256 en hexadecimal) y el '\0'
#define ACT_PUB_LARGO 24    // el número de publicación que manda LactIA (solo cifras)

#define ACT_CADA_MS (60u * 1000u)                    // cada cuánto se le pregunta a LactIA
#define ACT_QUIETA_MS (60u * 1000u)                  // sin toques antes de instalar (la pantalla se reinicia)
#define ACT_ESPERA_FALLO_MS (10u * 60u * 1000u)      // antes de reintentar una descarga cortada
#define ACT_PLAZO_PRUEBA_MS (10u * 60u * 1000u)      // para que un programa nuevo se confirme; si no, vuelve el anterior
#define ACT_CONFIRMAR_TRAS_MS (3u * 60u * 1000u)     // un programa nuevo se confirma recién tras andar bien este rato
#define ACT_TOPE_INSTALAR_MS (10u * 60u * 1000u)     // una instalación que no termina se corta reiniciando

// Lo que contesta LactIA.
typedef struct {
    bool publicado;
    char id[ACT_ID_LARGO];
    char publicacion[ACT_PUB_LARGO];
    uint32_t tamano;
} act_oferta_t;

// Cómo está la pantalla en este momento.
typedef struct {
    const char *id_actual;
    const char *rechazada;      // publicación que ya no se intenta ("" si ninguna)
    bool en_prueba;             // el programa que corre todavía no se confirmó
    uint32_t ms_sin_toques;
    bool hubo_fallo;            // se cortó una descarga
    uint32_t ms_desde_fallo;
    bool pedido_a_mano;         // lo pidieron con «Buscar actualización»: no espera a que dejen de tocar la pantalla
} act_situacion_t;

typedef enum {
    ACT_NADA,         // no hay nada nuevo
    ACT_RECHAZADA,    // lo publicado no se puede instalar (ya falló o no entra)
    ACT_ESPERAR,      // hay un programa nuevo, todavía no es momento
    ACT_INSTALAR,
} act_decision_t;

act_decision_t act_decidir(const act_oferta_t *o, const act_situacion_t *s, uint32_t tamano_maximo);

typedef enum {
    ACT_ARRANQUE_NORMAL,
    ACT_ARRANQUE_RECIEN_INSTALADA,   // arrancó el programa que se acaba de instalar
    ACT_ARRANQUE_VOLVIO_ATRAS,       // el que se instaló no anduvo: el arranque volvió al de antes
    ACT_ARRANQUE_INTERRUMPIDA,       // no llegó a instalarse (corte de luz o reinicio durante la descarga)
} act_arranque_t;

// `id_invalido`: el programa que el arranque marcó como fallido ("" si ninguno).
act_arranque_t act_al_arrancar(const char *id_intentado, const char *id_actual, const char *id_invalido);

// Si un programa recién instalado ya se puede dar por bueno.
bool act_puede_confirmar(bool lactia_contesto, bool arranque_completo, bool pantalla_responde, uint32_t ms_encendida);

typedef enum { ACT_GUARDIA_NADA, ACT_GUARDIA_VOLVER_ATRAS, ACT_GUARDIA_REINICIAR } act_guardia_t;

// Lo que mira una tarea aparte, para que valga aunque el resto del programa esté colgado.
act_guardia_t act_guardia(bool en_prueba, uint32_t ms_encendida, bool instalando, uint32_t ms_instalando);

bool act_id_valido(const char *id);
bool act_publicacion_valida(const char *publicacion);
void act_hex(const uint8_t *bytes, size_t n, char *salida, size_t largo);
// La fecha y hora de compilación («Nov 28 2026», «14:02:19») como «sábado 28/11/2026 14:02».
void act_fecha(const char *fecha, const char *hora, char *salida, size_t largo);

// Las direcciones que se le piden a LactIA. Devuelven false si no entran en `url`.
bool act_url_consulta(char *url, size_t largo, const char *base, const char *id, const char *version,
                      const char *compilado, const char *rechazada, bool en_prueba);
bool act_url_descarga(char *url, size_t largo, const char *base, const char *publicacion);
