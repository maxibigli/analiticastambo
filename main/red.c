#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "freertos/event_groups.h"
#include "esp_event.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "nvs.h"
#include "red.h"

static const char *TAG = "red";

#define NVS_ESPACIO "lactia"      // el mismo que la dirección del servidor
#define NVS_RED     "red"         // una red_credencial_t entera: nombre y clave se guardan juntos
#define HALLADAS_CRUDAS 60        // antes de sacar repetidas
#define BIT_CONECTADA BIT0

// red_logica.h usa sus propios números para no depender de ESP-IDF: acá se comprueba que sean los mismos.
_Static_assert(RED_MOTIVO_AUTH_VENCIDA == WIFI_REASON_AUTH_EXPIRE, "motivo");
_Static_assert(RED_MOTIVO_SALIDA_PROPIA == WIFI_REASON_ASSOC_LEAVE, "motivo");
_Static_assert(RED_MOTIVO_MIC == WIFI_REASON_MIC_FAILURE, "motivo");
_Static_assert(RED_MOTIVO_SALUDO_4_VIAS == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT, "motivo");
_Static_assert(RED_MOTIVO_SIN_RED == WIFI_REASON_NO_AP_FOUND, "motivo");
_Static_assert(RED_MOTIVO_AUTH_FALLO == WIFI_REASON_AUTH_FAIL, "motivo");
_Static_assert(RED_MOTIVO_ASOCIACION == WIFI_REASON_ASSOC_FAIL, "motivo");
_Static_assert(RED_MOTIVO_CONEXION == WIFI_REASON_CONNECTION_FAIL, "motivo");
_Static_assert(RED_MOTIVO_SALUDO_VENCIDO == WIFI_REASON_HANDSHAKE_TIMEOUT, "motivo");
_Static_assert(RED_MOTIVO_SEGURIDAD == WIFI_REASON_NO_AP_FOUND_W_COMPATIBLE_SECURITY, "motivo");
_Static_assert(RED_MOTIVO_UMBRAL_SEGURIDAD == WIFI_REASON_NO_AP_FOUND_IN_AUTHMODE_THRESHOLD, "motivo");
_Static_assert(RED_MOTIVO_UMBRAL_SENAL == WIFI_REASON_NO_AP_FOUND_IN_RSSI_THRESHOLD, "motivo");

// Lo que entra a la cola de la tarea: avisos del WiFi y pedidos de la pantalla.
typedef struct {
    red_evento_t ev;
    char ip[16];
    bool busqueda_con_error;
} aviso_t;

static QueueHandle_t s_cola;
static EventGroupHandle_t s_grupo;
static red_avisos_t s_avisos;
static red_maquina_t s_maquina;          // solo la toca la tarea
static char s_ip[16];                    // idem
static bool s_busqueda_con_error;        // idem
static char s_asociada[RED_SSID_MAX + 1];   // solo la toca la tarea de eventos
static volatile bool s_conectada;

static uint32_t ahora_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

// --- Lo que pide la lógica ------------------------------------------------------

static bool m_configurar(void *ctx, const red_credencial_t *c)
{
    (void)ctx;
    wifi_config_t w = {0};
    // El nombre y la clave pueden ocupar el campo entero, sin cero final.
    memcpy(w.sta.ssid, c->ssid, strnlen(c->ssid, sizeof(w.sta.ssid)));
    memcpy(w.sta.password, c->clave, strnlen(c->clave, sizeof(w.sta.password)));
    w.sta.threshold.authmode = c->clave[0] ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
    w.sta.sae_pwe_h2e = WPA3_SAE_PWE_BOTH;
    esp_err_t err = esp_wifi_set_config(WIFI_IF_STA, &w);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "no se pudo configurar «%s»: %s", c->ssid, esp_err_to_name(err));
    }
    return err == ESP_OK;
}

static void m_conectar(void *ctx)
{
    (void)ctx;
    const char *ssid = "";
    red_logica_vista(&s_maquina, &ssid);
    ESP_LOGI(TAG, "Conectando a %s...", ssid);
    esp_err_t err = esp_wifi_connect();
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "esp_wifi_connect: %s", esp_err_to_name(err));
    }
}

static void m_desconectar(void *ctx)
{
    (void)ctx;
    esp_err_t err = esp_wifi_disconnect();
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "esp_wifi_disconnect: %s", esp_err_to_name(err));
    }
}

static bool m_buscar(void *ctx)
{
    (void)ctx;
    wifi_scan_config_t cfg = {0};
    s_busqueda_con_error = false;
    esp_err_t err = esp_wifi_scan_start(&cfg, false);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "no se pudo empezar a buscar redes: %s", esp_err_to_name(err));
    }
    return err == ESP_OK;
}

static bool m_guardar(void *ctx, const red_credencial_t *c)
{
    (void)ctx;
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_ESPACIO, NVS_READWRITE, &h);
    if (err == ESP_OK) {
        err = nvs_set_blob(h, NVS_RED, c, sizeof(*c));
        if (err == ESP_OK) {
            err = nvs_commit(h);
        }
        nvs_close(h);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "no se pudo guardar la red «%s»: %s", c->ssid, esp_err_to_name(err));
    } else {
        ESP_LOGI(TAG, "red «%s» guardada en la pantalla", c->ssid);
    }
    return err == ESP_OK;
}

static void m_cambio(void *ctx)
{
    (void)ctx;
    const char *ssid = "";
    red_vista_t vista = red_logica_vista(&s_maquina, &ssid);
    s_conectada = vista == RED_VISTA_CONECTADA;
    if (s_conectada) {
        xEventGroupSetBits(s_grupo, BIT_CONECTADA);
    } else {
        xEventGroupClearBits(s_grupo, BIT_CONECTADA);
    }
    s_avisos.estado(vista, ssid, s_conectada ? s_ip : "");
}

static void m_resultado(void *ctx, bool ok, const char *texto)
{
    (void)ctx;
    ESP_LOGI(TAG, "prueba de red: %s -- %s", ok ? "bien" : "mal", texto);
    s_avisos.resultado(ok, texto);
}

static void m_busqueda(void *ctx, bool ok)
{
    (void)ctx;
    uint16_t n = HALLADAS_CRUDAS;
    wifi_ap_record_t *crudas = NULL;
    red_hallada_t *redes = NULL;
    if (ok && !s_busqueda_con_error) {
        crudas = heap_caps_calloc(n, sizeof(*crudas), MALLOC_CAP_SPIRAM);
        redes = heap_caps_calloc(n, sizeof(*redes), MALLOC_CAP_SPIRAM);
    }
    if (crudas && redes && esp_wifi_scan_get_ap_records(&n, crudas) == ESP_OK) {
        for (int i = 0; i < n; i++) {
            strlcpy(redes[i].ssid, (const char *)crudas[i].ssid, sizeof(redes[i].ssid));
            redes[i].rssi = crudas[i].rssi;
            redes[i].abierta = crudas[i].authmode == WIFI_AUTH_OPEN;
        }
        int quedan = red_ordenar_halladas(redes, n);
        if (quedan > RED_MAX_HALLADAS) {
            quedan = RED_MAX_HALLADAS;
        }
        ESP_LOGI(TAG, "búsqueda: %d redes", quedan);
        s_avisos.halladas(redes, quedan, true);
    } else {
        ESP_LOGW(TAG, "la búsqueda de redes falló");
        esp_wifi_clear_ap_list();
        s_avisos.halladas(NULL, 0, false);
    }
    free(crudas);
    free(redes);
}

static const red_mando_t MANDO = {
    .configurar = m_configurar,
    .conectar = m_conectar,
    .desconectar = m_desconectar,
    .buscar = m_buscar,
    .guardar = m_guardar,
    .cambio = m_cambio,
    .resultado = m_resultado,
    .busqueda = m_busqueda,
};

// --- Avisos del WiFi ------------------------------------------------------------

static void copiar_ssid(char *destino, const uint8_t *ssid, uint8_t largo)
{
    size_t n = largo > RED_SSID_MAX ? RED_SSID_MAX : largo;
    memcpy(destino, ssid, n);
    destino[n] = '\0';
}

static void al_evento(void *arg, esp_event_base_t base, int32_t id, void *datos)
{
    (void)arg;
    aviso_t a = {0};
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        a.ev.tipo = RED_EV_ARRANQUE;
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_CONNECTED) {
        const wifi_event_sta_connected_t *d = datos;
        copiar_ssid(s_asociada, d->ssid, d->ssid_len);
        a.ev.tipo = RED_EV_ASOCIADA;
        memcpy(a.ev.ssid, s_asociada, sizeof(a.ev.ssid));
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        const wifi_event_sta_disconnected_t *d = datos;
        a.ev.tipo = RED_EV_CAIDA;
        a.ev.motivo = d->reason;
        copiar_ssid(a.ev.ssid, d->ssid, d->ssid_len);
        ESP_LOGI(TAG, "desconectada de «%s» (motivo %d)", a.ev.ssid, a.ev.motivo);
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_SCAN_DONE) {
        const wifi_event_sta_scan_done_t *d = datos;
        a.ev.tipo = RED_EV_BUSQUEDA_LISTA;
        a.busqueda_con_error = d && d->status != 0;
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *d = datos;
        a.ev.tipo = RED_EV_CON_IP;
        memcpy(a.ev.ssid, s_asociada, sizeof(a.ev.ssid));
        snprintf(a.ip, sizeof(a.ip), IPSTR, IP2STR(&d->ip_info.ip));
        ESP_LOGI(TAG, "IP asignada: %s", a.ip);
    } else {
        return;
    }
    if (xQueueSend(s_cola, &a, pdMS_TO_TICKS(200)) != pdTRUE) {
        ESP_LOGW(TAG, "se perdió un aviso del WiFi");
    }
}

static void tarea_red(void *arg)
{
    (void)arg;
    aviso_t a;
    while (1) {
        uint32_t faltan = 0;
        TickType_t espera = portMAX_DELAY;
        if (red_logica_proximo(&s_maquina, ahora_ms(), &faltan)) {
            espera = pdMS_TO_TICKS(faltan) + 1;
        }
        if (xQueueReceive(s_cola, &a, espera) == pdTRUE) {
            if (a.ev.tipo == RED_EV_CON_IP) {
                strlcpy(s_ip, a.ip, sizeof(s_ip));
            } else if (a.ev.tipo == RED_EV_BUSQUEDA_LISTA) {
                s_busqueda_con_error = a.busqueda_con_error;
            }
            red_logica_evento(&s_maquina, &a.ev, ahora_ms());
        }
        static const red_evento_t RELOJ = {.tipo = RED_EV_RELOJ};
        red_logica_evento(&s_maquina, &RELOJ, ahora_ms());
    }
}

// La red elegida en la pantalla o, si nunca se eligió ninguna, la del firmware (sdkconfig).
static bool cargar_guardada(red_credencial_t *c)
{
    nvs_handle_t h;
    if (nvs_open(NVS_ESPACIO, NVS_READONLY, &h) == ESP_OK) {
        size_t n = sizeof(*c);
        esp_err_t err = nvs_get_blob(h, NVS_RED, c, &n);
        nvs_close(h);
        if (err == ESP_OK && n == sizeof(*c)) {
            c->ssid[RED_SSID_MAX] = '\0';
            c->clave[RED_CLAVE_MAX] = '\0';
            if (red_validar(c->ssid, c->clave) == NULL) {
                return true;
            }
        }
    }
    memset(c, 0, sizeof(*c));
    strlcpy(c->ssid, CONFIG_ESP_WIFI_SSID, sizeof(c->ssid));
    strlcpy(c->clave, CONFIG_ESP_WIFI_PASSWORD, sizeof(c->clave));
    return false;
}

void red_iniciar(const red_avisos_t *avisos)
{
    s_avisos = *avisos;
    s_grupo = xEventGroupCreate();
    s_cola = xQueueCreate(16, sizeof(aviso_t));
    ESP_ERROR_CHECK(s_grupo && s_cola ? ESP_OK : ESP_ERR_NO_MEM);

    red_credencial_t guardada;
    bool de_pantalla = cargar_guardada(&guardada);
    ESP_LOGI(TAG, "red «%s» (%s)", guardada.ssid, de_pantalla ? "guardada en la pantalla" : "la del firmware");
    red_logica_iniciar(&s_maquina, &MANDO, NULL, &guardada);

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    // La clave se guarda solo en nuestro registro, no además en la copia propia del WiFi.
    esp_err_t err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "esp_wifi_set_storage: %s", esp_err_to_name(err));
    }
    ESP_ERROR_CHECK(esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, &al_evento, NULL, NULL));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP, &al_evento, NULL, NULL));
    ESP_ERROR_CHECK(xTaskCreate(tarea_red, "red", 8192, NULL, 5, NULL) == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());
}

bool red_esperar_conexion(uint32_t ms)
{
    return xEventGroupWaitBits(s_grupo, BIT_CONECTADA, pdFALSE, pdFALSE, pdMS_TO_TICKS(ms)) & BIT_CONECTADA;
}

bool red_conectada(void)
{
    return s_conectada;
}

static void pedir(const aviso_t *a)
{
    if (s_cola && xQueueSend(s_cola, a, 0) != pdTRUE) {
        ESP_LOGW(TAG, "pedido de la pantalla descartado");
    }
}

void red_pedir_red(const char *ssid, const char *clave)
{
    aviso_t a = {.ev = {.tipo = RED_EV_PEDIR_RED}};
    strlcpy(a.ev.nueva.ssid, ssid, sizeof(a.ev.nueva.ssid));
    strlcpy(a.ev.nueva.clave, clave, sizeof(a.ev.nueva.clave));
    pedir(&a);
}

void red_pedir_busqueda(void)
{
    aviso_t a = {.ev = {.tipo = RED_EV_PEDIR_BUSCAR}};
    pedir(&a);
}

void red_pedir_recuperar(void)
{
    aviso_t a = {.ev = {.tipo = RED_EV_RECUPERAR}};
    pedir(&a);
}
