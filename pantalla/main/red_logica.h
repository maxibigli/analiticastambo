// Las decisiones del WiFi: cuándo conectar, cuándo reintentar, qué hacer al probar una red nueva y al buscar redes.
//
// No toca el hardware (ni incluye nada de ESP-IDF): lo que hay que hacer lo pide por `red_mando_t`. Así se prueba en la PC
// (pruebas/test_red_logica.c). El que habla con el WiFi de verdad es red.c.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define RED_SSID_MAX   32    // bytes, sin el cero final
#define RED_CLAVE_MAX  64
#define RED_TEXTO_MAX  256

typedef struct {
    char ssid[RED_SSID_MAX + 1];
    char clave[RED_CLAVE_MAX + 1];   // vacía: red abierta
} red_credencial_t;

typedef struct {
    char ssid[RED_SSID_MAX + 1];
    int8_t rssi;
    bool abierta;
} red_hallada_t;

// Motivos de desconexión que importan acá: los mismos números de `wifi_err_reason_t` (red.c lo comprueba al compilar).
#define RED_MOTIVO_AUTH_VENCIDA       2
#define RED_MOTIVO_SALIDA_PROPIA      8     // la desconexión la pedimos nosotros
#define RED_MOTIVO_MIC                14
#define RED_MOTIVO_SALUDO_4_VIAS      15
#define RED_MOTIVO_SIN_RED            201
#define RED_MOTIVO_AUTH_FALLO         202
#define RED_MOTIVO_ASOCIACION         203
#define RED_MOTIVO_SALUDO_VENCIDO     204
#define RED_MOTIVO_CONEXION           205
#define RED_MOTIVO_SEGURIDAD          210
#define RED_MOTIVO_UMBRAL_SEGURIDAD   211
#define RED_MOTIVO_UMBRAL_SENAL       212

// Plazos, en milisegundos.
#define RED_PLAZO_INTENTO_MS    15000   // un intento con la red guardada
#define RED_PLAZO_PRUEBA_MS     25000   // en total, para probar una red nueva
#define RED_PLAZO_SOLTAR_MS     2000    // lo que se espera a que se corte la conexión anterior
#define RED_PLAZO_BUSQUEDA_MS   20000
#define RED_ESPERA_BUSCAR_MS    500     // tras cortar un intento, antes de buscar
#define RED_INTENTOS_PRUEBA     3

// NULL si el nombre y la clave sirven; si no, el motivo para mostrar en pantalla.
const char *red_validar(const char *ssid, const char *clave);
// Saca las redes sin nombre y las repetidas (queda la de más señal) y las ordena de mayor a menor señal. Devuelve cuántas quedan.
int red_ordenar_halladas(red_hallada_t *v, int n);
const char *red_texto_senal(int rssi);
void red_texto_motivo(int motivo, const char *ssid, char *destino, size_t n);

typedef enum { RED_CONECTANDO, RED_CONECTADA, RED_ESPERANDO, RED_SOLTANDO, RED_PROBANDO } red_fase_t;

// Lo que se muestra en pantalla.
typedef enum { RED_VISTA_SIN_CONEXION, RED_VISTA_PROBANDO, RED_VISTA_CONECTADA } red_vista_t;

typedef struct {
    bool (*configurar)(void *ctx, const red_credencial_t *c);
    void (*conectar)(void *ctx);
    void (*desconectar)(void *ctx);
    bool (*buscar)(void *ctx);                                  // arranca la búsqueda; false si no se pudo
    bool (*guardar)(void *ctx, const red_credencial_t *c);
    void (*cambio)(void *ctx);                                  // cambió lo que se muestra
    void (*resultado)(void *ctx, bool ok, const char *texto);   // de probar una red nueva (o de un pedido rechazado)
    void (*busqueda)(void *ctx, bool ok);                       // terminó la búsqueda: leer las redes si ok
} red_mando_t;

typedef enum {
    RED_EV_ARRANQUE,         // el WiFi ya arrancó
    RED_EV_ASOCIADA,         // asociada a la red `ssid` (todavía sin dirección)
    RED_EV_CON_IP,           // con dirección en la red `ssid`
    RED_EV_CAIDA,            // desconectada de `ssid` por `motivo`
    RED_EV_RELOJ,            // pasó el tiempo que pidió red_logica_proximo
    RED_EV_PEDIR_RED,        // desde la pantalla: probar `nueva`
    RED_EV_PEDIR_BUSCAR,     // desde la pantalla: buscar redes
    RED_EV_BUSQUEDA_LISTA,   // el WiFi terminó de buscar
    RED_EV_RECUPERAR,        // LactIA no contesta: cortar y volver a conectar (solo estando conectada)
} red_ev_t;

typedef struct {
    red_ev_t tipo;
    char ssid[RED_SSID_MAX + 1];
    int motivo;
    red_credencial_t nueva;
} red_evento_t;

typedef struct {
    const red_mando_t *mando;
    void *ctx;
    red_fase_t fase;
    red_credencial_t actual;     // la guardada: a la que se vuelve
    red_credencial_t prueba;     // la que se está probando
    bool probando;               // hay una red nueva en prueba (soltando la anterior o ya conectando)
    bool asociada;               // en este intento llegó a asociarse
    int fallos;                  // intentos seguidos fallidos con la guardada (para espaciar los reintentos)
    int intentos;                // intentos fallidos de la prueba
    int ultimo_motivo;
    bool hay_limite;
    uint32_t limite;
    bool buscando;
    bool busqueda_sin_arrancar;
    int intentos_busqueda;
    uint32_t limite_busqueda;
    uint32_t arranque_busqueda;
} red_maquina_t;

void red_logica_iniciar(red_maquina_t *m, const red_mando_t *mando, void *ctx, const red_credencial_t *guardada);
void red_logica_evento(red_maquina_t *m, const red_evento_t *ev, uint32_t ahora);
// Cuánto falta para que haya algo que hacer por tiempo; false si no hay nada que esperar.
bool red_logica_proximo(const red_maquina_t *m, uint32_t ahora, uint32_t *faltan_ms);
red_vista_t red_logica_vista(const red_maquina_t *m, const char **ssid);
