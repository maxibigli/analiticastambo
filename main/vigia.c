#include "vigia.h"
#include "vigia_logica.h"
#include "actualizar.h"
#include "red.h"

#include <inttypes.h>

#include "bsp/esp-bsp.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lvgl.h"

static const char *TAG = "vigia";

#define CADA_MS 10000

static volatile uint32_t respuesta_ms;     // 0: LactIA todavía no contestó (una sola variable: la escriben varias tareas)

static uint32_t ahora_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

void vigia_respondio(void)
{
    uint32_t ahora = ahora_ms();
    respuesta_ms = ahora ? ahora : 1;
}

// Cuánto hace que nadie toca la pantalla. Si está tan trabada que no se la puede mirar, cuenta como que nadie la usa.
static uint32_t ms_sin_toques(void)
{
    if (!bsp_display_lock(2000)) {
        return UINT32_MAX;
    }
    uint32_t t = lv_display_get_inactive_time(NULL);
    bsp_display_unlock();
    return t;
}

static void reiniciar(void)
{
    // Al reiniciar se intentaría apagar el WiFi, que puede ser justo lo que está trabado; al arrancar, el chip de WiFi se
    // resetea igual por su pata de reset.
    esp_unregister_shutdown_handler((shutdown_handler_t)esp_wifi_stop);
    vTaskDelay(pdMS_TO_TICKS(500));       // que salga el aviso por el registro
    esp_restart();
}

static void tarea_vigia(void *arg)
{
    (void)arg;
    bool reconecto = false;
    uint32_t ultima_reconexion = 0;
    while (1) {
        vTaskDelay(pdMS_TO_TICKS(CADA_MS));
        uint32_t respuesta = respuesta_ms;
        uint32_t sin_toques = ms_sin_toques();
        vigia_situacion_t s = {
            .respondio = respuesta != 0,
            .ultima_respuesta_ms = respuesta,
            .reconecto = reconecto,
            .ultima_reconexion_ms = ultima_reconexion,
            .ms_sin_toques = sin_toques,
            .instalando = actualizar_instalando(),
            .en_prueba = actualizar_en_prueba(),
        };
        s.ahora_ms = ahora_ms();          // después de leer lo anterior: las restas nunca dan negativas
        uint32_t sin_respuesta_s = (s.ahora_ms - respuesta) / 1000;
        switch (vigia_decidir(&s)) {
        case VIGIA_RECONECTAR:
            ESP_LOGW(TAG, "LactIA no contesta hace %" PRIu32 " s: se vuelve a conectar el WiFi", sin_respuesta_s);
            red_pedir_recuperar();
            reconecto = true;
            ultima_reconexion = s.ahora_ms;
            break;
        case VIGIA_REINICIAR:
            ESP_LOGE(TAG, "LactIA no contesta hace %" PRIu32 " s: se reinicia la pantalla", sin_respuesta_s);
            reiniciar();
            break;
        case VIGIA_NADA:
            break;
        }
    }
}

void vigia_iniciar(void)
{
    if (xTaskCreate(tarea_vigia, "vigia", 4096, NULL, 4, NULL) != pdPASS) {
        ESP_LOGE(TAG, "No se pudo crear la tarea del vigía");
    }
}
