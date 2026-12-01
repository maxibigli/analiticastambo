/* Pantalla LactIA para ESP32-P4-WIFI6-Touch-LCD-7B.
 *
 * Se conecta al WiFi del tambo (via el ESP32-C6 de la placa, camino ya
 * probado en el ejemplo 05_wifistation de Waveshare) y muestra 4 solapas:
 *
 *   Sensores    -- estado de la rotativa + las tarjetas de "Monitoreo IoT"
 *                  de la web (analogicos y digitales), con historico tocando
 *                  las de valores medidos (7/15/30/180 dias).
 *   Actuadores  -- las salidas configuradas (con nombre o usadas en el
 *                  lavado), tipo pulsador, con confirmacion.
 *   Lavado Automatico y Configuracion -- esta ultima cambia la direccion del
 *                  servidor y la red WiFi (pantalla_wifi.c).
 *
 * Arriba a la derecha, sobre cualquier solapa, va la luz de Vigilat (vigilat.c): verde, o roja si hay avisos del
 * tambo esperando que alguien confirme; al tocarla se confirman.
 *
 * Que tarjetas hay, sus textos y sus colores los decide el servidor
 * (/api/iot/pantalla/tarjetas, ver iot_pantalla.py): aca solo se dibujan
 * (tarjetas.c). Ademas /historico, /lavado y /actuador. Todos publicos (un
 * microcontrolador no puede iniciar sesion), pero los que activan algo se
 * bloquean en el servidor si el pedido llega por el tunel de Cloudflare.
 *
 * Base de pantalla/touch tomada del ejemplo 08_lvgl_display_panel de
 * Waveshare (bsp_display_*). La conexion WiFi esta en red.c (con las
 * decisiones en red_logica.c).
 */
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_system.h"
#include "esp_log.h"
#include "esp_http_client.h"
#include "nvs_flash.h"
#include "nvs.h"
#include "cJSON.h"
#include "lvgl.h"
#include "bsp/esp-bsp.h"
#include "bsp/display.h"
#include "esp_codec_dev.h"
#include "esp_heap_caps.h"
#include "esp_wn_iface.h"
#include "esp_wn_models.h"
#include "esp_afe_sr_models.h"
#include "model_path.h"
#include "tarjetas.h"
#include "vigilat.h"
#include "ui_comun.h"
#include "red.h"
#include "pantalla_wifi.h"
#include "actualizar.h"
#include "vigia.h"

static const char *TAG = "pantalla_lactia";

// --- Memoria de LVGL y de cJSON: PSRAM ---------------------------------------
// Las tarjetas se arman segun lo que mande el servidor (hasta 61 sensores y 32
// salidas), y la RAM interna la necesita la palabra de activacion (ver "El bug
// caro" en CLAUDE.md). La paleta y las fuentes estan en ui_comun.h.
static void *en_psram(size_t n)
{
    return heap_caps_malloc_prefer(n, 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT, MALLOC_CAP_DEFAULT);
}

#if CONFIG_LV_USE_CUSTOM_MALLOC
void lv_mem_init(void) {}
void lv_mem_deinit(void) {}
lv_mem_pool_t lv_mem_add_pool(void *mem, size_t bytes) { (void)mem; (void)bytes; return NULL; }
void lv_mem_remove_pool(lv_mem_pool_t pool) { (void)pool; }
void *lv_malloc_core(size_t size) { return en_psram(size); }
void *lv_realloc_core(void *p, size_t new_size)
{
    return heap_caps_realloc_prefer(p, new_size, 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT, MALLOC_CAP_DEFAULT);
}
void lv_free_core(void *p) { heap_caps_free(p); }
void lv_mem_monitor_core(lv_mem_monitor_t *mon_p) { (void)mon_p; }
lv_result_t lv_mem_test_core(void) { return LV_RESULT_OK; }
#endif

// --- Rangos de historico --------------------------------------------------
typedef struct {
    const char *codigo;    // va en la URL (?rango=...)
    const char *etiqueta;  // texto del boton
} rango_def_t;

static const rango_def_t RANGOS_HIST[] = {
    {"7d", "7 dias"},
    {"15d", "15 dias"},
    {"30d", "30 dias"},
    {"180d", "180 dias"},
};
#define NUM_RANGOS (sizeof(RANGOS_HIST) / sizeof(RANGOS_HIST[0]))

// --- Solapas inferiores ------------------------------------------------------
typedef enum { TAB_SENSORES, TAB_ACTUADORES, TAB_LAVADO, TAB_CONFIG, NUM_TABS } tab_id_t;

typedef struct {
    const char *icono;
    const char *etiqueta;
} tab_def_t;

static const tab_def_t TABS_DEF[NUM_TABS] = {
    {LV_SYMBOL_HOME,     "Sensores"},
    {LV_SYMBOL_POWER,    "Actuadores"},
    {LV_SYMBOL_LOOP,     "Lavado Auto"},
    {LV_SYMBOL_SETTINGS, "Config"},
};

static lv_obj_t *SCREENS[NUM_TABS];

// Si no se toca la pantalla por este tiempo estando en cualquier solapa u
// opcion, se vuelve sola a Sensores (la de inicio) -- pedido explicito del
// usuario, para que la pantalla no quede "perdida" en Actuadores o en un
// historico si nadie la usa. Se mide con el reloj de LVGL (lv_tick_get),
// no con un contador de segundos propio, para no depender de en que tarea
// se actualiza.
#define INACTIVIDAD_LIMITE_MS 60000
static uint32_t ultimo_toque_ms = 0;

// URL base de LactIA (esquema+host+puerto, ej "http://192.168.1.213:5310").
// Arranca del valor de Kconfig pero se puede cambiar desde la pantalla
// (solapa Configuracion) y queda guardada en NVS -- la IP de la PC de
// desarrollo la asigna DHCP y puede cambiar entre sesiones, y antes de esto
// habia que reflashear el firmware entero para corregirla.
//
// Se escribe SOLO desde la tarea de LVGL (al guardar en Configuracion) y se
// lee desde las tareas de polling/historico/actuador -- son lecturas de un
// buffer de texto chico y de baja frecuencia (como mucho una vez cada
// CONFIG_LACTIA_POLL_INTERVALO_MS), asi que no hace falta un mutex: en el
// peor caso una sola lectura ve una URL a medio escribir, falla esa
// conexion puntual y el siguiente ciclo ya la ve completa.
#define BASE_URL_MAX_LEN 80
static char base_url[BASE_URL_MAX_LEN];
#define NVS_NAMESPACE "lactia"
#define NVS_KEY_BASE_URL "base_url"

static void cargar_base_url(void)
{
    nvs_handle_t h;
    bool cargado = false;
    if (nvs_open(NVS_NAMESPACE, NVS_READONLY, &h) == ESP_OK) {
        size_t len = sizeof(base_url);
        cargado = (nvs_get_str(h, NVS_KEY_BASE_URL, base_url, &len) == ESP_OK);
        nvs_close(h);
    }
    if (!cargado) {
        strncpy(base_url, CONFIG_LACTIA_BASE_URL, sizeof(base_url) - 1);
        base_url[sizeof(base_url) - 1] = '\0';
    }
}

static bool guardar_base_url(const char *nueva)
{
    if (strncmp(nueva, "http://", 7) != 0 && strncmp(nueva, "https://", 8) != 0) {
        return false;   // sin esquema no arma una URL valida para esp_http_client
    }
    nvs_handle_t h;
    if (nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h) != ESP_OK) {
        return false;
    }
    esp_err_t err = nvs_set_str(h, NVS_KEY_BASE_URL, nueva);
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    if (err != ESP_OK) {
        return false;
    }
    strncpy(base_url, nueva, sizeof(base_url) - 1);
    base_url[sizeof(base_url) - 1] = '\0';
    return true;
}

// --- Objetos UI: pantalla principal (grilla de sensores) -------------------
static lv_obj_t *scr_principal;
static lv_obj_t *grilla_sensores;
static lv_obj_t *badge_estado;
static lv_obj_t *lbl_estado_badge;
static lv_obj_t *lbl_desde;
static lv_obj_t *lbl_conexion;

// --- Objetos UI: pantalla de historico --------------------------------------
static lv_obj_t *scr_historico;
static lv_obj_t *lbl_hist_titulo;
static lv_obj_t *lbl_hist_resumen;
static lv_obj_t *lbl_hist_fechas;
static lv_obj_t *lbl_hist_estado;
static lv_obj_t *chart_hist;
static lv_chart_series_t *serie_hist;

typedef struct {
    lv_obj_t *btn;
    lv_obj_t *label;
} boton_rango_t;
static boton_rango_t btn_rango[NUM_RANGOS];

static char sensor_actual[48];          // el sensor del historico abierto
static char sensor_actual_unidad[24];
static size_t rango_actual_idx = 0;

// --- Objetos UI: pantalla de actuadores -------------------------------------
static lv_obj_t *scr_actuadores;
static lv_obj_t *grilla_salidas;

// --- Objetos UI: pantalla de lavado automatico ------------------------------
static lv_obj_t *scr_lavado;
static lv_obj_t *lbl_lavado_estado;   // estado del PROGRAMA (etapas), no del historial de abajo
static lv_obj_t *btn_lavado_accion;
static lv_obj_t *lbl_lavado_accion;
static lv_obj_t *barra_lavado_progreso;   // solo visible mientras hay un ciclo en curso
static lv_obj_t *lbl_lavado_progreso_pct;
static lv_obj_t *lista_lavado;
static bool lavado_programa_activo = false;
static bool lavado_armado = false;    // confirmacion pendiente antes de INICIAR (no hace falta para CANCELAR)
static lv_timer_t *timer_lavado_armado = NULL;

typedef enum { LAVADO_CMD_INICIAR, LAVADO_CMD_CANCELAR } lavado_cmd_t;
static QueueHandle_t cola_lavado_control;

// --- Objetos UI: pantalla de configuracion -----------------------------------
static lv_obj_t *scr_config;
static lv_obj_t *ta_config_url;
static lv_obj_t *lbl_config_actual;
static lv_obj_t *lbl_config_estado;
static lv_obj_t *lbl_config_red;       // la red WiFi en uso
static lv_obj_t *kb_config;

// --- Pedido de historico, resuelto en una tarea aparte ----------------------
typedef struct {
    char sensor[48];
    char rango[8];
} pedido_historico_t;
static QueueHandle_t cola_historico;

// --- Pedido de pulso de actuador, resuelto en una tarea aparte --------------
typedef struct {
    char canal[16];
} pedido_actuador_t;
static QueueHandle_t cola_actuador;

// --- Luz de Vigilat: pregunta periodica y «Confirmo» -------------------------
#define VIGILAT_INTERVALO_MS 8000
#define VIGILAT_RESP_MAX     (16 * 1024)  // el servidor tiene una prueba que cuida que entre (va en PSRAM)
static QueueHandle_t cola_vigilat;        // ids de aviso a confirmar

static void cb_rango_click(lv_event_t *e);
static void cb_volver_click(lv_event_t *e);
static void cb_tab_click(lv_event_t *e);
static void cb_config_ta_focus(lv_event_t *e);
static void cb_config_ta_defocus(lv_event_t *e);
static void cb_config_guardar_click(lv_event_t *e);
static void cb_lavado_accion_click(lv_event_t *e);
static void cb_lavado_revertir_armado(lv_timer_t *t);
static void actualizar_resaltado_rango(void);
static void solicitar_historico(size_t rango_idx);
static void solicitar_pulso_actuador(const char *canal);
static void construir_barra_tabs(lv_obj_t *parent, tab_id_t activa);
static void construir_pantalla_principal(void);
static void construir_pantalla_historico(void);
static void construir_pantalla_actuadores(void);
static void construir_pantalla_lavado(void);
static void construir_pantalla_config(void);

// --- Pedido a /api/iot/pantalla/tarjetas ------------------------------------
// Con el catalogo lleno la respuesta ronda las decenas de KB: el buffer va en
// PSRAM (el servidor tiene una prueba que cuida que entre).
#define TARJETAS_RESP_MAX (64 * 1024)
static char *tarjetas_buf;
static int tarjetas_len = 0;
static bool tarjetas_no_entra = false;

static esp_err_t http_event_handler(esp_http_client_event_t *evt)
{
    if (evt->event_id == HTTP_EVENT_ON_DATA) {
        if (tarjetas_len + evt->data_len < TARJETAS_RESP_MAX) {
            memcpy(tarjetas_buf + tarjetas_len, evt->data, evt->data_len);
            tarjetas_len += evt->data_len;
        } else {
            tarjetas_no_entra = true;
        }
    }
    return ESP_OK;
}

// El historico puede traer hasta ~150 puntos: buffer aparte y mas grande,
// para no interferir con el polling de /api/iot/pantalla (corren en tareas
// distintas, en paralelo).
#define HTTP_HIST_RESP_MAX 16384
static char http_hist_buf[HTTP_HIST_RESP_MAX];
static int http_hist_len = 0;

static esp_err_t http_hist_event_handler(esp_http_client_event_t *evt)
{
    if (evt->event_id == HTTP_EVENT_ON_DATA) {
        if (http_hist_len + evt->data_len < HTTP_HIST_RESP_MAX) {
            memcpy(http_hist_buf + http_hist_len, evt->data, evt->data_len);
            http_hist_len += evt->data_len;
        }
    }
    return ESP_OK;
}

// El pulso de actuador no necesita leer el cuerpo de la respuesta, solo el
// status code -- este handler descarta los datos.
static esp_err_t http_actuador_event_handler(esp_http_client_event_t *evt)
{
    (void)evt;
    return ESP_OK;
}

static void set_color_estado(const char *estado)
{
    /* "ORDEÑO" no se compara por igualdad exacta a proposito: la Ñ tiene dos
     * formas de Unicode (precompuesta vs. compuesta con tilde combinada) que
     * se VEN identicas pero son bytes distintos -- si el literal de este
     * archivo y el string que manda el servidor no quedaron guardados con la
     * misma forma, strcmp() nunca da igual aunque el texto se vea igual.
     * "ORDE" es un prefijo ASCII sin ambiguedad (ningun otro estado empieza
     * asi), asi que evita el problema por completo. */
    lv_color_t color;
    if (strncmp(estado, "ORDE", 4) == 0) {
        color = COLOR_ACENTO;
    } else if (strcmp(estado, "LAVANDO") == 0) {
        color = COLOR_OK;
    } else if (strcmp(estado, "BARRIDO") == 0) {
        color = COLOR_WARN;
    } else {
        color = COLOR_GRIS;   /* APAGADO / desconocido */
    }
    lv_obj_set_style_bg_color(badge_estado, color, LV_PART_MAIN);
}

static void actualizar_pantalla(cJSON *raiz)
{
    cJSON *estado = cJSON_GetObjectItem(raiz, "estado");
    cJSON *desde = cJSON_GetObjectItem(raiz, "desde");

    const char *estado_txt = cJSON_IsString(estado) ? estado->valuestring : "SIN DATO";

    bsp_display_lock(-1);

    lv_label_set_text(lbl_estado_badge, estado_txt);
    set_color_estado(estado_txt);

    if (cJSON_IsString(desde) && desde->valuestring[0]) {
        lv_label_set_text_fmt(lbl_desde, "desde %s", desde->valuestring);
    } else {
        lv_label_set_text(lbl_desde, "");
    }

    tarjetas_actualizar_sensores(cJSON_GetObjectItem(raiz, "sensores"));
    tarjetas_actualizar_salidas(cJSON_GetObjectItem(raiz, "salidas"));

    lv_label_set_text(lbl_conexion, "LactIA conectado");
    bsp_display_unlock();
}

static void aviso_conexion(const char *texto)
{
    bsp_display_lock(-1);
    lv_label_set_text(lbl_conexion, texto);
    bsp_display_unlock();
}

static void tarea_polling(void *arg)
{
    while (1) {
        char url[192];
        snprintf(url, sizeof(url), "%s/api/iot/pantalla/tarjetas?tambo=%s", base_url, CONFIG_LACTIA_TAMBO);
        esp_http_client_config_t config = {
            .url = url,
            .event_handler = http_event_handler,
            .timeout_ms = 10000,
        };

        tarjetas_len = 0;
        tarjetas_no_entra = false;
        esp_http_client_handle_t client = esp_http_client_init(&config);
        esp_err_t err = esp_http_client_perform(client);
        if (err == ESP_OK) {
            vigia_respondio();                  // LactIA contesta: no hace falta recuperar la conexión
            int status = esp_http_client_get_status_code(client);
            if (status == 200) {
                cJSON *raiz = tarjetas_no_entra ? NULL : cJSON_ParseWithLength(tarjetas_buf, tarjetas_len);
                if (raiz) {
                    ESP_LOGD(TAG, "tarjetas: %d bytes", tarjetas_len);
                    actualizar_pantalla(raiz);
                    cJSON_Delete(raiz);
                } else {
                    ESP_LOGW(TAG, "No se pudo leer la respuesta de LactIA (%d bytes%s)", tarjetas_len,
                             tarjetas_no_entra ? ", no entra" : "");
                    aviso_conexion("No se pudo leer la respuesta de LactIA");
                }
            } else {
                ESP_LOGW(TAG, "LactIA respondio con status %d", status);
                aviso_conexion(status == 404 || status == 401 || status == 302
                               ? "Falta actualizar LactIA en el servidor"
                               : "LactIA respondió con un error");
            }
        } else {
            ESP_LOGW(TAG, "No se pudo conectar a LactIA: %s", esp_err_to_name(err));
            aviso_conexion(red_conectada() ? "Sin conexion con LactIA" : "Sin WiFi (se configura en Config)");
        }
        esp_http_client_cleanup(client);
        vTaskDelay(pdMS_TO_TICKS(CONFIG_LACTIA_POLL_INTERVALO_MS));
    }
}

// --- Pantalla de historico: pedido + render ---------------------------------

// Como mucho esta cantidad de puntos entran al grafico -- el servidor ya
// los agrupa en baldes para no mandar mas que esto (ver
// iot_monitoreo.historico, max_puntos=150 por defecto), este tope es solo
// una defensa extra contra una respuesta inesperadamente grande.
#define HIST_MAX_PUNTOS 200

static void mostrar_estado_historico(const char *texto)
{
    lv_label_set_text(lbl_hist_estado, texto);
    lv_obj_clear_flag(lbl_hist_estado, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(chart_hist, LV_OBJ_FLAG_HIDDEN);
}

static void renderizar_historico(const char *sensor_clave, cJSON *raiz)
{
    // Si el usuario ya toco otra tarjeta mientras esta respuesta viajaba, no
    // pisar lo que se esta mostrando ahora con un dato viejo.
    if (strcmp(sensor_clave, sensor_actual) != 0) {
        return;
    }

    cJSON *puntos = cJSON_GetObjectItem(raiz, "puntos");
    int count = cJSON_IsArray(puntos) ? cJSON_GetArraySize(puntos) : 0;
    if (count > HIST_MAX_PUNTOS) {
        count = HIST_MAX_PUNTOS;
    }

    bsp_display_lock(-1);

    if (count == 0) {
        mostrar_estado_historico("Sin datos en este periodo\n(sensor sin instalar todavia,\no sin lecturas en el rango elegido)");
        lv_label_set_text(lbl_hist_resumen, "");
        lv_label_set_text(lbl_hist_fechas, "");
        bsp_display_unlock();
        return;
    }

    const char *unidad = sensor_actual_unidad;
    double suma = 0, minimo = 0, maximo = 0;
    char primera_fecha[24] = "";
    char ultima_fecha[24] = "";

    lv_chart_set_point_count(chart_hist, count);
    for (int i = 0; i < count; i++) {
        cJSON *item = cJSON_GetArrayItem(puntos, i);
        cJSON *jval = cJSON_GetObjectItem(item, "valor");
        cJSON *jfecha = cJSON_GetObjectItem(item, "fecha_hora");
        double v = cJSON_IsNumber(jval) ? jval->valuedouble : 0;

        if (i == 0) {
            minimo = maximo = v;
        } else {
            if (v < minimo) minimo = v;
            if (v > maximo) maximo = v;
        }
        suma += v;

        int32_t escalado = (int32_t)(v * 10 + (v >= 0 ? 0.5 : -0.5));
        lv_chart_set_series_value_by_id(chart_hist, serie_hist, i, escalado);

        if (i == 0 && cJSON_IsString(jfecha)) {
            strncpy(primera_fecha, jfecha->valuestring, sizeof(primera_fecha) - 1);
        }
        if (i == count - 1 && cJSON_IsString(jfecha)) {
            strncpy(ultima_fecha, jfecha->valuestring, sizeof(ultima_fecha) - 1);
        }
    }

    int32_t min_esc = (int32_t)(minimo * 10 + (minimo >= 0 ? 0.5 : -0.5));
    int32_t max_esc = (int32_t)(maximo * 10 + (maximo >= 0 ? 0.5 : -0.5));
    int32_t pad = (max_esc - min_esc) / 10;
    if (pad < 5) pad = 5;
    lv_chart_set_axis_range(chart_hist, LV_CHART_AXIS_PRIMARY_Y, min_esc - pad, max_esc + pad);
    lv_chart_refresh(chart_hist);

    lv_label_set_text_fmt(lbl_hist_resumen, "Min %.1f%s   Prom %.1f%s   Max %.1f%s",
                          minimo, unidad, suma / count, unidad, maximo, unidad);
    lv_label_set_text_fmt(lbl_hist_fechas, "%s  ->  %s", primera_fecha, ultima_fecha);
    lv_obj_add_flag(lbl_hist_estado, LV_OBJ_FLAG_HIDDEN);
    lv_obj_clear_flag(chart_hist, LV_OBJ_FLAG_HIDDEN);

    bsp_display_unlock();
}

static void tarea_historico(void *arg)
{
    pedido_historico_t pedido;
    char url[256];

    while (1) {
        if (xQueueReceive(cola_historico, &pedido, portMAX_DELAY) != pdTRUE) {
            continue;
        }

        snprintf(url, sizeof(url), "%s/api/iot/pantalla/historico?sensor=%s&rango=%s",
                 base_url, pedido.sensor, pedido.rango);

        http_hist_len = 0;
        esp_http_client_config_t config = {
            .url = url,
            .event_handler = http_hist_event_handler,
            .timeout_ms = 12000,
        };
        esp_http_client_handle_t client = esp_http_client_init(&config);
        esp_err_t err = esp_http_client_perform(client);

        if (err == ESP_OK && esp_http_client_get_status_code(client) == 200) {
            cJSON *raiz = cJSON_ParseWithLength(http_hist_buf, http_hist_len);
            if (raiz) {
                renderizar_historico(pedido.sensor, raiz);
                cJSON_Delete(raiz);
            } else {
                ESP_LOGW(TAG, "No se pudo parsear el historico de %s", pedido.sensor);
                if (strcmp(pedido.sensor, sensor_actual) == 0) {
                    bsp_display_lock(-1);
                    mostrar_estado_historico("Error al leer la respuesta de LactIA");
                    bsp_display_unlock();
                }
            }
        } else {
            ESP_LOGW(TAG, "No se pudo pedir el historico de %s: %s", pedido.sensor, esp_err_to_name(err));
            if (strcmp(pedido.sensor, sensor_actual) == 0) {
                bsp_display_lock(-1);
                mostrar_estado_historico("Sin conexion con LactIA");
                bsp_display_unlock();
            }
        }
        esp_http_client_cleanup(client);
    }
}

static void solicitar_historico(size_t rango_idx)
{
    pedido_historico_t pedido;
    strncpy(pedido.sensor, sensor_actual, sizeof(pedido.sensor) - 1);
    pedido.sensor[sizeof(pedido.sensor) - 1] = '\0';
    strncpy(pedido.rango, RANGOS_HIST[rango_idx].codigo, sizeof(pedido.rango) - 1);
    pedido.rango[sizeof(pedido.rango) - 1] = '\0';

    mostrar_estado_historico("Cargando...");
    lv_label_set_text(lbl_hist_resumen, "");
    lv_label_set_text(lbl_hist_fechas, "");

    xQueueSend(cola_historico, &pedido, 0);
}

static void actualizar_resaltado_rango(void)
{
    for (size_t i = 0; i < NUM_RANGOS; i++) {
        bool activo = (i == rango_actual_idx);
        lv_obj_set_style_bg_color(btn_rango[i].btn, activo ? COLOR_ACENTO : COLOR_PANEL, LV_PART_MAIN);
        lv_obj_set_style_text_color(btn_rango[i].label, activo ? lv_color_white() : COLOR_SUAVE, LV_PART_MAIN);
    }
}

// Lo llama tarjetas.c al tocar un sensor con historial.
static void abrir_historial(const char *clave, const char *titulo, const char *unidad)
{
    snprintf(sensor_actual, sizeof(sensor_actual), "%s", clave);
    snprintf(sensor_actual_unidad, sizeof(sensor_actual_unidad), "%s", unidad);
    rango_actual_idx = 0;

    lv_label_set_text(lbl_hist_titulo, titulo);
    actualizar_resaltado_rango();
    lv_scr_load(scr_historico);
    solicitar_historico(rango_actual_idx);
}

static void cb_rango_click(lv_event_t *e)
{
    size_t idx = (size_t)(uintptr_t) lv_event_get_user_data(e);
    rango_actual_idx = idx;
    actualizar_resaltado_rango();
    solicitar_historico(idx);
}

static void cb_volver_click(lv_event_t *e)
{
    (void)e;
    lv_scr_load(scr_principal);
}

static void cb_tab_click(lv_event_t *e)
{
    tab_id_t idx = (tab_id_t)(uintptr_t) lv_event_get_user_data(e);
    lv_scr_load(SCREENS[idx]);
}

// --- Pestaña Lavado Automatico: historial de ciclos -------------------------

// Hasta 20 ciclos (ver iot_monitoreo.ciclos_lavado, limite=20 por defecto),
// cada uno ~90 bytes de JSON: buffer aparte, otra tarea mas en paralelo con
// las de arriba.
#define HTTP_LAVADO_RESP_MAX 8192
static char http_lavado_buf[HTTP_LAVADO_RESP_MAX];
static int http_lavado_len = 0;

static esp_err_t http_lavado_event_handler(esp_http_client_event_t *evt)
{
    if (evt->event_id == HTTP_EVENT_ON_DATA) {
        if (http_lavado_len + evt->data_len < HTTP_LAVADO_RESP_MAX) {
            memcpy(http_lavado_buf + http_lavado_len, evt->data, evt->data_len);
            http_lavado_len += evt->data_len;
        }
    }
    return ESP_OK;
}

// "2026-08-29T06:15:00" -> "06:15" (los primeros 5 caracteres a partir de la
// posicion 11). Si el string es mas corto que eso (dato raro), deja "--:--".
static void hora_de_iso(const char *iso, char *destino)
{
    strcpy(destino, "--:--");
    if (iso && strlen(iso) >= 16) {
        memcpy(destino, iso + 11, 5);
        destino[5] = '\0';
    }
}

// Refleja el estado del PROGRAMA de lavado (nuestras etapas) en el label y
// el boton de arriba -- si el usuario tiene el boton "armado" esperando
// confirmacion para INICIAR, no se lo pisa (el timer de esa confirmacion
// ya lo revierte solo si no lo toca a tiempo).
static void actualizar_estado_programa(cJSON *raiz)
{
    cJSON *programa = cJSON_GetObjectItem(raiz, "programa");
    bool activo = cJSON_IsTrue(cJSON_GetObjectItem(programa, "activo"));
    lavado_programa_activo = activo;

    if (activo) {
        cJSON *je = cJSON_GetObjectItem(programa, "etapa_actual");
        cJSON *jt = cJSON_GetObjectItem(programa, "etapas_total");
        cJSON *jp = cJSON_GetObjectItem(programa, "progreso_pct");
        int etapa = cJSON_IsNumber(je) ? je->valueint : 0;
        int total = cJSON_IsNumber(jt) ? jt->valueint : 0;
        int pct = cJSON_IsNumber(jp) ? (int)(jp->valuedouble + 0.5) : 0;
        lv_label_set_text_fmt(lbl_lavado_estado, "Etapa %d de %d en curso", etapa + 1, total);
        lv_obj_set_style_bg_color(btn_lavado_accion, COLOR_WARN, LV_PART_MAIN);
        lv_label_set_text(lbl_lavado_accion, "CANCELAR");
        lv_bar_set_value(barra_lavado_progreso, pct, LV_ANIM_ON);
        lv_label_set_text_fmt(lbl_lavado_progreso_pct, "%d %%", pct);
        lv_obj_clear_flag(barra_lavado_progreso, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(lbl_lavado_progreso_pct, LV_OBJ_FLAG_HIDDEN);
    } else if (!lavado_armado) {
        cJSON *jc = cJSON_GetObjectItem(programa, "etapas_configuradas");
        bool configurado = cJSON_IsNumber(jc) && jc->valueint > 0;
        lv_label_set_text(lbl_lavado_estado,
                          configurado ? "Lavado automatico inactivo" : "Sin etapas configuradas (ver web)");
        lv_obj_set_style_bg_color(btn_lavado_accion, COLOR_ACENTO, LV_PART_MAIN);
        lv_label_set_text(lbl_lavado_accion, "INICIAR LAVADO");
        lv_obj_add_flag(barra_lavado_progreso, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(lbl_lavado_progreso_pct, LV_OBJ_FLAG_HIDDEN);
    }
}

static void actualizar_lavado(cJSON *raiz)
{
    cJSON *ciclos = cJSON_GetObjectItem(raiz, "ciclos");
    int n = cJSON_IsArray(ciclos) ? cJSON_GetArraySize(ciclos) : 0;

    bsp_display_lock(-1);
    actualizar_estado_programa(raiz);
    lv_obj_clean(lista_lavado);

    if (n == 0) {
        lv_obj_t *fila = lv_list_add_text(lista_lavado, "Todavia no hay ciclos de lavado/barrido registrados");
        lv_obj_set_style_text_color(fila, COLOR_SUAVE, LV_PART_MAIN);
        bsp_display_unlock();
        return;
    }

    for (int i = 0; i < n; i++) {
        cJSON *c = cJSON_GetArrayItem(ciclos, i);
        cJSON *tipo = cJSON_GetObjectItem(c, "tipo");
        cJSON *inicio = cJSON_GetObjectItem(c, "inicio");
        cJSON *fin = cJSON_GetObjectItem(c, "fin");
        cJSON *dur = cJSON_GetObjectItem(c, "duracion_s");

        const char *nombre = "?";
        if (cJSON_IsString(tipo)) {
            nombre = (strcmp(tipo->valuestring, "lavado_rotativa") == 0) ? "LAVADO" : "BARRIDO";
        }
        char hora_ini[6], hora_fin[6];
        hora_de_iso(cJSON_IsString(inicio) ? inicio->valuestring : NULL, hora_ini);
        bool activo = !cJSON_IsString(fin);
        if (!activo) {
            hora_de_iso(fin->valuestring, hora_fin);
        }
        int segundos = cJSON_IsNumber(dur) ? dur->valueint : 0;

        char texto[96];
        if (activo) {
            snprintf(texto, sizeof(texto), "%s   %s -> en curso   (%d min)", nombre, hora_ini, segundos / 60);
        } else if (segundos < 60) {
            snprintf(texto, sizeof(texto), "%s   %s -> %s   (%ds)", nombre, hora_ini, hora_fin, segundos);
        } else {
            snprintf(texto, sizeof(texto), "%s   %s -> %s   (%d min)", nombre, hora_ini, hora_fin, segundos / 60);
        }

        lv_obj_t *fila = lv_list_add_text(lista_lavado, texto);
        lv_obj_set_style_text_color(fila, COLOR_TEXTO, LV_PART_MAIN);
        lv_obj_set_style_text_font(fila, fuente_16, LV_PART_MAIN);
    }

    bsp_display_unlock();
}

static void tarea_polling_lavado(void *arg)
{
    while (1) {
        char url[192];
        snprintf(url, sizeof(url), "%s/api/iot/pantalla/lavado", base_url);
        esp_http_client_config_t config = {
            .url = url,
            .event_handler = http_lavado_event_handler,
            .timeout_ms = 8000,
        };

        http_lavado_len = 0;
        esp_http_client_handle_t client = esp_http_client_init(&config);
        esp_err_t err = esp_http_client_perform(client);
        if (err == ESP_OK && esp_http_client_get_status_code(client) == 200) {
            cJSON *raiz = cJSON_ParseWithLength(http_lavado_buf, http_lavado_len);
            if (raiz) {
                actualizar_lavado(raiz);
                cJSON_Delete(raiz);
            } else {
                ESP_LOGW(TAG, "No se pudo parsear /api/iot/pantalla/lavado");
            }
        } else {
            ESP_LOGW(TAG, "No se pudo pedir /api/iot/pantalla/lavado: %s", esp_err_to_name(err));
        }
        esp_http_client_cleanup(client);
        vTaskDelay(pdMS_TO_TICKS(CONFIG_LACTIA_POLL_INTERVALO_MS));
    }
}

// Iniciar/cancelar el programa de lavado -- misma idea que tarea_actuador
// (una tarea aparte, no bloquea la UI mientras espera la respuesta HTTP).
static void tarea_lavado_control(void *arg)
{
    lavado_cmd_t cmd;
    while (1) {
        if (xQueueReceive(cola_lavado_control, &cmd, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        char url[192];
        snprintf(url, sizeof(url), "%s/api/iot/pantalla/lavado/%s", base_url,
                cmd == LAVADO_CMD_INICIAR ? "iniciar" : "cancelar");
        esp_http_client_config_t config = {
            .url = url,
            .method = HTTP_METHOD_POST,
            .event_handler = http_actuador_event_handler,   // no hace falta leer el cuerpo
            .timeout_ms = 8000,
        };
        esp_http_client_handle_t client = esp_http_client_init(&config);
        esp_err_t err = esp_http_client_perform(client);
        if (err != ESP_OK) {
            ESP_LOGW(TAG, "lavado %s: %s", cmd == LAVADO_CMD_INICIAR ? "iniciar" : "cancelar",
                    esp_err_to_name(err));
        }
        esp_http_client_cleanup(client);
    }
}

static void cb_lavado_revertir_armado(lv_timer_t *t)
{
    (void)t;
    lavado_armado = false;
    timer_lavado_armado = NULL;
    lv_obj_set_style_bg_color(btn_lavado_accion, COLOR_ACENTO, LV_PART_MAIN);
    lv_label_set_text(lbl_lavado_accion, "INICIAR LAVADO");
}

static void cb_lavado_accion_click(lv_event_t *e)
{
    (void)e;
    if (timer_lavado_armado) {
        lv_timer_del(timer_lavado_armado);
        timer_lavado_armado = NULL;
    }

    if (lavado_programa_activo) {
        // Cancelar no necesita confirmacion: frenar bombas reales es la
        // direccion segura, no hace falta ponerle una traba en el medio.
        lavado_cmd_t cmd = LAVADO_CMD_CANCELAR;
        xQueueSend(cola_lavado_control, &cmd, 0);
        lv_label_set_text(lbl_lavado_accion, "Cancelando...");
        return;
    }

    if (!lavado_armado) {
        lavado_armado = true;
        lv_obj_set_style_bg_color(btn_lavado_accion, COLOR_WARN, LV_PART_MAIN);
        lv_label_set_text(lbl_lavado_accion, "Toca de nuevo\npara confirmar");
        timer_lavado_armado = lv_timer_create(cb_lavado_revertir_armado, 3000, NULL);
        lv_timer_set_repeat_count(timer_lavado_armado, 1);
    } else {
        lavado_armado = false;
        lv_label_set_text(lbl_lavado_accion, "Iniciando...");
        lavado_cmd_t cmd = LAVADO_CMD_INICIAR;
        xQueueSend(cola_lavado_control, &cmd, 0);
    }
}

static void tarea_actuador(void *arg)
{
    pedido_actuador_t pedido;
    char url[192];
    char body[48];

    while (1) {
        if (xQueueReceive(cola_actuador, &pedido, portMAX_DELAY) != pdTRUE) {
            continue;
        }

        snprintf(url, sizeof(url), "%s/api/iot/pantalla/actuador", base_url);
        snprintf(body, sizeof(body), "{\"canal\":\"%s\"}", pedido.canal);

        esp_http_client_config_t config = {
            .url = url,
            .method = HTTP_METHOD_POST,
            .event_handler = http_actuador_event_handler,
            .timeout_ms = 8000,
        };
        esp_http_client_handle_t client = esp_http_client_init(&config);
        esp_http_client_set_header(client, "Content-Type", "application/json");
        esp_http_client_set_post_field(client, body, strlen(body));
        esp_err_t err = esp_http_client_perform(client);
        int status = err == ESP_OK ? esp_http_client_get_status_code(client) : 0;
        if (status != 202) {
            ESP_LOGW(TAG, "Pulso de %s no confirmado: %s, status %d", pedido.canal, esp_err_to_name(err), status);
        }
        esp_http_client_cleanup(client);

        bsp_display_lock(-1);
        tarjetas_resultado_pulso(pedido.canal, status);
        bsp_display_unlock();
    }
}

// Lo llama tarjetas.c al confirmar el segundo toque.
static void solicitar_pulso_actuador(const char *canal)
{
    pedido_actuador_t pedido;
    strncpy(pedido.canal, canal, sizeof(pedido.canal) - 1);
    pedido.canal[sizeof(pedido.canal) - 1] = '\0';
    xQueueSend(cola_actuador, &pedido, 0);
}

// El cuerpo de /api/iot/pantalla/vigilat: lo junta la tarea de Vigilat (un solo pedido a la vez).
typedef struct {
    char *datos;
    int largo;
    bool no_entra;
} respuesta_t;

static esp_err_t http_vigilat_event_handler(esp_http_client_event_t *evt)
{
    respuesta_t *r = (respuesta_t *)evt->user_data;
    if (evt->event_id == HTTP_EVENT_ON_DATA && r && r->datos) {
        if (r->largo + evt->data_len < VIGILAT_RESP_MAX) {
            memcpy(r->datos + r->largo, evt->data, evt->data_len);
            r->largo += evt->data_len;
        } else {
            r->no_entra = true;
        }
    }
    return ESP_OK;
}

// Lo llama vigilat.c al tocar «Confirmo que lo vi».
static void solicitar_confirmacion(int id)
{
    if (xQueueSend(cola_vigilat, &id, 0) != pdTRUE) {
        vigilat_resultado(id, 0);
    }
}

static void confirmar_aviso(int id)
{
    char url[192];
    char body[32];
    snprintf(url, sizeof(url), "%s/api/iot/pantalla/vigilat/confirmar", base_url);
    snprintf(body, sizeof(body), "{\"id\":%d}", id);
    esp_http_client_config_t config = {
        .url = url,
        .method = HTTP_METHOD_POST,
        .event_handler = http_actuador_event_handler,   // solo importa el status
        .timeout_ms = 8000,
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    esp_http_client_set_header(client, "Content-Type", "application/json");
    esp_http_client_set_post_field(client, body, strlen(body));
    esp_err_t err = esp_http_client_perform(client);
    int status = err == ESP_OK ? esp_http_client_get_status_code(client) : 0;
    if (status != 200) {
        ESP_LOGW(TAG, "Aviso %d no confirmado: %s, status %d", id, esp_err_to_name(err), status);
    }
    esp_http_client_cleanup(client);

    bsp_display_lock(-1);
    vigilat_resultado(id, status);
    bsp_display_unlock();
}

static void consultar_vigilat(respuesta_t *r)
{
    char url[192];
    snprintf(url, sizeof(url), "%s/api/iot/pantalla/vigilat?tambo=%s", base_url, CONFIG_LACTIA_TAMBO);
    r->largo = 0;
    r->no_entra = false;
    esp_http_client_config_t config = {
        .url = url,
        .event_handler = http_vigilat_event_handler,
        .user_data = r,
        .timeout_ms = 10000,
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    esp_err_t err = esp_http_client_perform(client);
    int status = err == ESP_OK ? esp_http_client_get_status_code(client) : 0;
    esp_http_client_cleanup(client);

    cJSON *raiz = (status == 200 && !r->no_entra) ? cJSON_ParseWithLength(r->datos, r->largo) : NULL;
    bsp_display_lock(-1);
    if (raiz) {
        vigilat_actualizar(raiz);
    } else if (status == 404 || status == 401 || status == 302) {
        vigilat_sin_datos("Falta actualizar LactIA en el servidor");
    } else {
        vigilat_sin_datos(status ? "LactIA respondió con un error" : "Sin conexión con LactIA");
    }
    bsp_display_unlock();
    cJSON_Delete(raiz);
}

static void tarea_vigilat(void *arg)
{
    respuesta_t r = {.datos = en_psram(VIGILAT_RESP_MAX)};
    int id;
    while (1) {
        consultar_vigilat(&r);
        // espera el proximo turno, o un «Confirmo» (que se manda enseguida y se vuelve a preguntar)
        if (xQueueReceive(cola_vigilat, &id, pdMS_TO_TICKS(VIGILAT_INTERVALO_MS)) == pdTRUE) {
            confirmar_aviso(id);
        }
    }
}

static void construir_barra_tabs(lv_obj_t *parent, tab_id_t activa)
{
    lv_obj_t *barra = lv_obj_create(parent);
    lv_obj_set_size(barra, LV_PCT(100), 64);
    lv_obj_align(barra, LV_ALIGN_BOTTOM_MID, 0, 0);
    lv_obj_set_style_bg_color(barra, COLOR_PANEL, LV_PART_MAIN);
    lv_obj_set_style_border_color(barra, COLOR_BORDE, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra, 1, LV_PART_MAIN);
    lv_obj_set_style_border_side(barra, LV_BORDER_SIDE_TOP, LV_PART_MAIN);
    lv_obj_set_style_radius(barra, 0, LV_PART_MAIN);
    lv_obj_set_style_pad_all(barra, 8, LV_PART_MAIN);
    lv_obj_set_flex_flow(barra, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(barra, LV_FLEX_ALIGN_SPACE_EVENLY, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_clear_flag(barra, LV_OBJ_FLAG_SCROLLABLE);

    for (size_t i = 0; i < NUM_TABS; i++) {
        lv_obj_t *btn = lv_button_create(barra);
        lv_obj_set_size(btn, 230, 48);
        lv_obj_set_style_radius(btn, 10, LV_PART_MAIN);
        lv_obj_set_style_bg_color(btn, (i == (size_t)activa) ? COLOR_ACENTO : COLOR_PANEL, LV_PART_MAIN);
        lv_obj_set_ext_click_area(btn, 12);
        lv_obj_add_event_cb(btn, cb_tab_click, LV_EVENT_CLICKED, (void *)(uintptr_t)i);

        lv_obj_t *lbl = lv_label_create(btn);
        lv_label_set_text_fmt(lbl, "%s  %s", TABS_DEF[i].icono, TABS_DEF[i].etiqueta);
        lv_obj_set_style_text_color(lbl, (i == (size_t)activa) ? lv_color_white() : COLOR_SUAVE, LV_PART_MAIN);
        lv_obj_set_style_text_font(lbl, fuente_16, LV_PART_MAIN);
        lv_obj_center(lbl);
    }
}

static lv_obj_t *crear_grilla(lv_obj_t *pantalla, int y, int alto)
{
    lv_obj_t *grilla = lv_obj_create(pantalla);
    lv_obj_set_size(grilla, 1000, alto);             // las tarjetas ocupan 980: a la derecha va la barra de
    lv_obj_align(grilla, LV_ALIGN_TOP_LEFT, 20, y);  // desplazamiento, sin pisarlas
    lv_obj_set_style_bg_opa(grilla, LV_OPA_TRANSP, LV_PART_MAIN);
    lv_obj_set_style_border_width(grilla, 0, LV_PART_MAIN);
    lv_obj_set_style_pad_all(grilla, 0, LV_PART_MAIN);
    lv_obj_set_flex_flow(grilla, LV_FLEX_FLOW_ROW_WRAP);
    lv_obj_set_style_pad_column(grilla, 16, LV_PART_MAIN);
    lv_obj_set_style_pad_row(grilla, 16, LV_PART_MAIN);
    lv_obj_set_scroll_dir(grilla, LV_DIR_VER);
    return grilla;
}

static void construir_pantalla_principal(void)
{
    scr_principal = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(scr_principal, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_clear_flag(scr_principal, LV_OBJ_FLAG_SCROLLABLE);

    // Barra superior, azul DeLaval -- mismo criterio que el header del mail/
    // dashboard web.
    lv_obj_t *barra = lv_obj_create(scr_principal);
    lv_obj_set_size(barra, LV_PCT(100), 64);
    lv_obj_set_style_bg_color(barra, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(barra, 0, LV_PART_MAIN);
    lv_obj_align(barra, LV_ALIGN_TOP_MID, 0, 0);
    lv_obj_clear_flag(barra, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *titulo = lv_label_create(barra);
    lv_label_set_text(titulo, "LactIA - Gateway IoT");
    lv_obj_set_style_text_color(titulo, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(titulo, fuente_26, LV_PART_MAIN);
    lv_obj_center(titulo);

    // Pastilla de estado (ORDEÑO/LAVANDO/BARRIDO/APAGADO), coloreada segun
    // el estado -- ver set_color_estado().
    badge_estado = lv_obj_create(scr_principal);
    lv_obj_set_size(badge_estado, 280, 56);
    lv_obj_set_style_bg_color(badge_estado, COLOR_GRIS, LV_PART_MAIN);
    lv_obj_set_style_border_width(badge_estado, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(badge_estado, 28, LV_PART_MAIN);
    lv_obj_align(badge_estado, LV_ALIGN_TOP_MID, 0, 78);
    lv_obj_clear_flag(badge_estado, LV_OBJ_FLAG_SCROLLABLE);

    lbl_estado_badge = lv_label_create(badge_estado);
    lv_label_set_text(lbl_estado_badge, "Conectando...");
    lv_obj_set_style_text_color(lbl_estado_badge, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_estado_badge, fuente_24, LV_PART_MAIN);
    lv_obj_center(lbl_estado_badge);

    lbl_desde = lv_label_create(scr_principal);
    lv_label_set_text(lbl_desde, "");
    lv_obj_set_style_text_color(lbl_desde, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_desde, fuente_14, LV_PART_MAIN);
    lv_obj_align(lbl_desde, LV_ALIGN_TOP_MID, 0, 142);

    lbl_conexion = lv_label_create(scr_principal);
    lv_label_set_text(lbl_conexion, "Conectando...");
    lv_obj_set_style_text_color(lbl_conexion, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_conexion, fuente_14, LV_PART_MAIN);
    lv_obj_align(lbl_conexion, LV_ALIGN_TOP_MID, 0, 163);

    // Grilla de tarjetas de sensores: las llena tarjetas.c con lo que mande
    // LactIA. Si no entran en la pantalla, se desliza hacia arriba.
    grilla_sensores = crear_grilla(scr_principal, 190, 332);

    construir_barra_tabs(scr_principal, TAB_SENSORES);
}

static void construir_pantalla_historico(void)
{
    scr_historico = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(scr_historico, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_clear_flag(scr_historico, LV_OBJ_FLAG_SCROLLABLE);

    // Barra superior con boton de volver + titulo del sensor elegido. Esta
    // es una pantalla de "detalle" de Sensores, no una solapa propia: no
    // lleva la barra de tabs, vuelve directo con "< Sensores".
    lv_obj_t *barra = lv_obj_create(scr_historico);
    lv_obj_set_size(barra, LV_PCT(100), 64);
    lv_obj_set_style_bg_color(barra, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(barra, 0, LV_PART_MAIN);
    lv_obj_align(barra, LV_ALIGN_TOP_MID, 0, 0);
    lv_obj_clear_flag(barra, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *btn_volver = lv_button_create(barra);
    lv_obj_set_size(btn_volver, 140, 48);
    lv_obj_align(btn_volver, LV_ALIGN_LEFT_MID, 16, 0);
    lv_obj_set_style_bg_color(btn_volver, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(btn_volver, LV_OPA_20, LV_PART_MAIN);
    lv_obj_set_style_radius(btn_volver, 8, LV_PART_MAIN);
    lv_obj_set_ext_click_area(btn_volver, 24);   // el boton es chico y esta pegado al borde: mas margen de toque
    lv_obj_add_event_cb(btn_volver, cb_volver_click, LV_EVENT_CLICKED, NULL);
    lv_obj_t *lbl_volver = lv_label_create(btn_volver);
    lv_label_set_text(lbl_volver, "< Sensores");
    lv_obj_set_style_text_color(lbl_volver, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_volver, fuente_16, LV_PART_MAIN);
    lv_obj_center(lbl_volver);

    lbl_hist_titulo = lv_label_create(barra);
    lv_label_set_text(lbl_hist_titulo, "");
    lv_obj_set_style_text_color(lbl_hist_titulo, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_hist_titulo, fuente_24, LV_PART_MAIN);
    lv_obj_center(lbl_hist_titulo);

    // Botones de rango (7/15/30/180 dias). Mas altos que el minimo visual y
    // con area de toque extendida: son chicos y estan pegados al borde
    // superior, donde un toque impreciso los pierde facil.
    lv_obj_t *fila_rango = lv_obj_create(scr_historico);
    lv_obj_set_size(fila_rango, 720, 72);
    lv_obj_align(fila_rango, LV_ALIGN_TOP_MID, 0, 76);
    lv_obj_set_style_bg_opa(fila_rango, LV_OPA_TRANSP, LV_PART_MAIN);
    lv_obj_set_style_border_width(fila_rango, 0, LV_PART_MAIN);
    lv_obj_set_style_pad_all(fila_rango, 0, LV_PART_MAIN);
    lv_obj_set_flex_flow(fila_rango, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(fila_rango, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(fila_rango, 16, LV_PART_MAIN);
    lv_obj_clear_flag(fila_rango, LV_OBJ_FLAG_SCROLLABLE);

    for (size_t i = 0; i < NUM_RANGOS; i++) {
        lv_obj_t *btn = lv_button_create(fila_rango);
        lv_obj_set_size(btn, 160, 64);
        lv_obj_set_style_radius(btn, 10, LV_PART_MAIN);
        lv_obj_set_style_bg_color(btn, COLOR_PANEL, LV_PART_MAIN);
        lv_obj_set_ext_click_area(btn, 20);
        lv_obj_add_event_cb(btn, cb_rango_click, LV_EVENT_CLICKED, (void *)(uintptr_t)i);
        lv_obj_t *lbl = lv_label_create(btn);
        lv_label_set_text(lbl, RANGOS_HIST[i].etiqueta);
        lv_obj_set_style_text_color(lbl, COLOR_SUAVE, LV_PART_MAIN);
        lv_obj_set_style_text_font(lbl, fuente_16, LV_PART_MAIN);
        lv_obj_center(lbl);
        btn_rango[i].btn = btn;
        btn_rango[i].label = lbl;
    }

    lbl_hist_resumen = lv_label_create(scr_historico);
    lv_label_set_text(lbl_hist_resumen, "");
    lv_obj_set_style_text_color(lbl_hist_resumen, COLOR_TEXTO, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_hist_resumen, fuente_20, LV_PART_MAIN);
    lv_obj_align(lbl_hist_resumen, LV_ALIGN_TOP_MID, 0, 156);

    chart_hist = lv_chart_create(scr_historico);
    lv_obj_set_size(chart_hist, 944, 300);
    lv_obj_align(chart_hist, LV_ALIGN_TOP_MID, 0, 188);
    lv_obj_set_style_bg_color(chart_hist, COLOR_PANEL, LV_PART_MAIN);
    lv_obj_set_style_border_color(chart_hist, COLOR_BORDE, LV_PART_MAIN);
    lv_obj_set_style_border_width(chart_hist, 1, LV_PART_MAIN);
    lv_obj_set_style_radius(chart_hist, 14, LV_PART_MAIN);
    lv_chart_set_type(chart_hist, LV_CHART_TYPE_LINE);
    lv_chart_set_div_line_count(chart_hist, 4, 6);
    lv_obj_set_style_size(chart_hist, 0, 0, LV_PART_INDICATOR);   // sin puntos, solo la linea
    lv_obj_set_style_line_width(chart_hist, 3, LV_PART_ITEMS);
    lv_obj_set_style_line_color(chart_hist, COLOR_BORDE, LV_PART_MAIN);   // lineas divisorias, tenues
    serie_hist = lv_chart_add_series(chart_hist, COLOR_ACENTO, LV_CHART_AXIS_PRIMARY_Y);

    lbl_hist_fechas = lv_label_create(scr_historico);
    lv_label_set_text(lbl_hist_fechas, "");
    lv_obj_set_style_text_color(lbl_hist_fechas, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_hist_fechas, fuente_14, LV_PART_MAIN);
    lv_obj_align(lbl_hist_fechas, LV_ALIGN_TOP_MID, 0, 496);

    // Mensaje superpuesto al grafico: "Cargando...", "Sin datos...", error.
    lbl_hist_estado = lv_label_create(scr_historico);
    lv_label_set_text(lbl_hist_estado, "");
    lv_obj_set_style_text_color(lbl_hist_estado, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_hist_estado, fuente_20, LV_PART_MAIN);
    lv_obj_set_style_text_align(lbl_hist_estado, LV_TEXT_ALIGN_CENTER, LV_PART_MAIN);
    lv_obj_align_to(lbl_hist_estado, chart_hist, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(lbl_hist_estado, LV_OBJ_FLAG_HIDDEN);
}

static void construir_pantalla_actuadores(void)
{
    scr_actuadores = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(scr_actuadores, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_clear_flag(scr_actuadores, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *barra = lv_obj_create(scr_actuadores);
    lv_obj_set_size(barra, LV_PCT(100), 64);
    lv_obj_set_style_bg_color(barra, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(barra, 0, LV_PART_MAIN);
    lv_obj_align(barra, LV_ALIGN_TOP_MID, 0, 0);
    lv_obj_clear_flag(barra, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *titulo = lv_label_create(barra);
    lv_label_set_text(titulo, "Actuadores - Salidas");
    lv_obj_set_style_text_color(titulo, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(titulo, fuente_24, LV_PART_MAIN);
    lv_obj_center(titulo);

    // Salidas tipo pulsador (hay que tocar dos veces para confirmar): las
    // llena tarjetas.c.
    grilla_salidas = crear_grilla(scr_actuadores, 76, 448);

    construir_barra_tabs(scr_actuadores, TAB_ACTUADORES);
}

static void construir_pantalla_lavado(void)
{
    scr_lavado = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(scr_lavado, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_clear_flag(scr_lavado, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *barra = lv_obj_create(scr_lavado);
    lv_obj_set_size(barra, LV_PCT(100), 64);
    lv_obj_set_style_bg_color(barra, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(barra, 0, LV_PART_MAIN);
    lv_obj_align(barra, LV_ALIGN_TOP_MID, 0, 0);
    lv_obj_clear_flag(barra, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *titulo = lv_label_create(barra);
    lv_label_set_text(titulo, "Lavado Automatico");
    lv_obj_set_style_text_color(titulo, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(titulo, fuente_24, LV_PART_MAIN);
    lv_obj_center(titulo);

    lbl_lavado_estado = lv_label_create(scr_lavado);
    lv_label_set_text(lbl_lavado_estado, "Cargando...");
    lv_obj_set_style_text_color(lbl_lavado_estado, COLOR_TEXTO, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_lavado_estado, fuente_24, LV_PART_MAIN);
    lv_obj_align(lbl_lavado_estado, LV_ALIGN_TOP_MID, 0, 76);

    btn_lavado_accion = lv_button_create(scr_lavado);
    lv_obj_set_size(btn_lavado_accion, 320, 60);
    lv_obj_align(btn_lavado_accion, LV_ALIGN_TOP_MID, 0, 116);
    lv_obj_set_style_bg_color(btn_lavado_accion, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_radius(btn_lavado_accion, 10, LV_PART_MAIN);
    lv_obj_add_event_cb(btn_lavado_accion, cb_lavado_accion_click, LV_EVENT_CLICKED, NULL);
    lbl_lavado_accion = lv_label_create(btn_lavado_accion);
    lv_label_set_text(lbl_lavado_accion, "INICIAR LAVADO");
    lv_obj_set_style_text_color(lbl_lavado_accion, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_lavado_accion, fuente_20, LV_PART_MAIN);
    lv_obj_set_style_text_align(lbl_lavado_accion, LV_TEXT_ALIGN_CENTER, LV_PART_MAIN);
    lv_obj_center(lbl_lavado_accion);

    barra_lavado_progreso = lv_bar_create(scr_lavado);
    lv_obj_set_size(barra_lavado_progreso, 900, 26);
    lv_obj_align(barra_lavado_progreso, LV_ALIGN_TOP_MID, 0, 190);
    lv_bar_set_range(barra_lavado_progreso, 0, 100);
    lv_obj_set_style_radius(barra_lavado_progreso, 13, LV_PART_MAIN);
    lv_obj_set_style_bg_color(barra_lavado_progreso, COLOR_PANEL, LV_PART_MAIN);
    lv_obj_set_style_border_color(barra_lavado_progreso, COLOR_BORDE, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra_lavado_progreso, 1, LV_PART_MAIN);
    lv_obj_set_style_bg_color(barra_lavado_progreso, COLOR_ACENTO, LV_PART_INDICATOR);
    lv_obj_set_style_radius(barra_lavado_progreso, 13, LV_PART_INDICATOR);
    lv_obj_add_flag(barra_lavado_progreso, LV_OBJ_FLAG_HIDDEN);   // solo se ve con un ciclo en curso

    lbl_lavado_progreso_pct = lv_label_create(scr_lavado);
    lv_label_set_text(lbl_lavado_progreso_pct, "0 %");
    lv_obj_set_style_text_color(lbl_lavado_progreso_pct, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_lavado_progreso_pct, fuente_14, LV_PART_MAIN);
    lv_obj_align_to(lbl_lavado_progreso_pct, barra_lavado_progreso, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(lbl_lavado_progreso_pct, LV_OBJ_FLAG_HIDDEN);

    lv_obj_t *lbl_sub = lv_label_create(scr_lavado);
    lv_label_set_text(lbl_sub, "Historial de ciclos de la rotativa (mas reciente primero)");
    lv_obj_set_style_text_color(lbl_sub, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_sub, fuente_14, LV_PART_MAIN);
    lv_obj_align(lbl_sub, LV_ALIGN_TOP_MID, 0, 234);

    lista_lavado = lv_list_create(scr_lavado);
    lv_obj_set_size(lista_lavado, 900, 258);
    lv_obj_align(lista_lavado, LV_ALIGN_TOP_MID, 0, 262);
    lv_obj_set_style_bg_color(lista_lavado, COLOR_PANEL, LV_PART_MAIN);
    lv_obj_set_style_border_color(lista_lavado, COLOR_BORDE, LV_PART_MAIN);
    lv_obj_set_style_radius(lista_lavado, 14, LV_PART_MAIN);

    construir_barra_tabs(scr_lavado, TAB_LAVADO);
}

static void cb_config_ta_focus(lv_event_t *e)
{
    (void)e;
    lv_obj_clear_flag(kb_config, LV_OBJ_FLAG_HIDDEN);
}

static void cb_config_ta_defocus(lv_event_t *e)
{
    (void)e;
    lv_obj_add_flag(kb_config, LV_OBJ_FLAG_HIDDEN);
}

static void cb_config_guardar_click(lv_event_t *e)
{
    (void)e;
    const char *texto = lv_textarea_get_text(ta_config_url);
    if (guardar_base_url(texto)) {
        lv_label_set_text(lbl_config_estado, "Guardado. Se aplica solo, en el proximo pedido (unos segundos).");
        lv_obj_set_style_text_color(lbl_config_estado, COLOR_OK, LV_PART_MAIN);
        lv_label_set_text_fmt(lbl_config_actual, "Actual: %s", base_url);
    } else {
        lv_label_set_text(lbl_config_estado, "URL invalida -- tiene que empezar con http:// o https://");
        lv_obj_set_style_text_color(lbl_config_estado, COLOR_WARN, LV_PART_MAIN);
    }
    lv_obj_add_flag(kb_config, LV_OBJ_FLAG_HIDDEN);
}

static void cb_config_wifi_click(lv_event_t *e)
{
    (void)e;
    lv_obj_add_flag(kb_config, LV_OBJ_FLAG_HIDDEN);
    pantalla_wifi_abrir();
}

static void volver_a_config(void)
{
    lv_scr_load(scr_config);
}

// --- Avisos del WiFi: llegan desde su tarea, por eso toman el candado ---------

static void al_estado_red(red_vista_t vista, const char *ssid, const char *ip)
{
    bsp_display_lock(-1);
    pantalla_wifi_estado(vista, ssid, ip);
    if (vista == RED_VISTA_CONECTADA) {
        lv_label_set_text_fmt(lbl_config_red, "Red: «%s», conectada (IP %s)", ssid, ip);
    } else if (vista == RED_VISTA_PROBANDO) {
        lv_label_set_text_fmt(lbl_config_red, "Probando la red «%s»...", ssid);
    } else {
        lv_label_set_text_fmt(lbl_config_red, "Sin conexión. Reintentando con «%s»...", ssid);
    }
    lv_obj_set_style_text_color(lbl_config_red, vista == RED_VISTA_SIN_CONEXION ? COLOR_WARN : COLOR_SUAVE,
                                LV_PART_MAIN);
    bsp_display_unlock();
}

static void al_hallar_redes(const red_hallada_t *redes, int n, bool ok)
{
    bsp_display_lock(-1);
    pantalla_wifi_halladas(redes, n, ok);
    bsp_display_unlock();
}

static void al_resultado_red(bool ok, const char *texto)
{
    bsp_display_lock(-1);
    pantalla_wifi_resultado(ok, texto);
    bsp_display_unlock();
}

static const red_avisos_t AVISOS_RED = {
    .estado = al_estado_red,
    .halladas = al_hallar_redes,
    .resultado = al_resultado_red,
};

static void construir_pantalla_config(void)
{
    scr_config = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(scr_config, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_clear_flag(scr_config, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *barra = lv_obj_create(scr_config);
    lv_obj_set_size(barra, LV_PCT(100), 64);
    lv_obj_set_style_bg_color(barra, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(barra, 0, LV_PART_MAIN);
    lv_obj_align(barra, LV_ALIGN_TOP_MID, 0, 0);
    lv_obj_clear_flag(barra, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *titulo = lv_label_create(barra);
    lv_label_set_text(titulo, "Configuracion");
    lv_obj_set_style_text_color(titulo, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(titulo, fuente_24, LV_PART_MAIN);
    lv_obj_center(titulo);

    lv_obj_t *lbl_seccion = lv_label_create(scr_config);
    lv_label_set_text(lbl_seccion, "Servidor LactIA");
    lv_obj_set_style_text_color(lbl_seccion, COLOR_TEXTO, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_seccion, fuente_20, LV_PART_MAIN);
    lv_obj_align(lbl_seccion, LV_ALIGN_TOP_LEFT, 32, 84);

    lbl_config_actual = lv_label_create(scr_config);
    lv_label_set_text_fmt(lbl_config_actual, "Actual: %s", base_url);
    lv_obj_set_style_text_color(lbl_config_actual, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_config_actual, fuente_16, LV_PART_MAIN);
    lv_obj_align(lbl_config_actual, LV_ALIGN_TOP_LEFT, 32, 118);

    // Direccion nueva + boton de guardar, uno al lado del otro.
    ta_config_url = lv_textarea_create(scr_config);
    lv_obj_set_size(ta_config_url, 620, 56);
    lv_obj_align(ta_config_url, LV_ALIGN_TOP_LEFT, 32, 152);
    lv_textarea_set_one_line(ta_config_url, true);
    lv_textarea_set_max_length(ta_config_url, BASE_URL_MAX_LEN - 1);
    lv_textarea_set_text(ta_config_url, base_url);
    lv_textarea_set_placeholder_text(ta_config_url, "http://192.168.1.x:5310");
    lv_obj_add_event_cb(ta_config_url, cb_config_ta_focus, LV_EVENT_FOCUSED, NULL);
    lv_obj_add_event_cb(ta_config_url, cb_config_ta_defocus, LV_EVENT_DEFOCUSED, NULL);

    lv_obj_t *btn_guardar = lv_button_create(scr_config);
    lv_obj_set_size(btn_guardar, 150, 56);
    lv_obj_align(btn_guardar, LV_ALIGN_TOP_LEFT, 668, 152);
    lv_obj_set_style_bg_color(btn_guardar, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_radius(btn_guardar, 10, LV_PART_MAIN);
    lv_obj_add_event_cb(btn_guardar, cb_config_guardar_click, LV_EVENT_CLICKED, NULL);
    lv_obj_t *lbl_guardar = lv_label_create(btn_guardar);
    lv_label_set_text(lbl_guardar, "Guardar");
    lv_obj_set_style_text_color(lbl_guardar, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_guardar, fuente_16, LV_PART_MAIN);
    lv_obj_center(lbl_guardar);

    lbl_config_estado = lv_label_create(scr_config);
    lv_label_set_text(lbl_config_estado, "");
    lv_obj_set_style_text_font(lbl_config_estado, fuente_14, LV_PART_MAIN);
    lv_obj_set_width(lbl_config_estado, 760);
    lv_label_set_long_mode(lbl_config_estado, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_align(lbl_config_estado, LV_ALIGN_TOP_LEFT, 32, 216);

    // La red WiFi: la actual y el boton que abre su pantalla.
    lv_obj_t *lbl_seccion_red = lv_label_create(scr_config);
    lv_label_set_text(lbl_seccion_red, "WiFi");
    lv_obj_set_style_text_color(lbl_seccion_red, COLOR_TEXTO, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_seccion_red, fuente_20, LV_PART_MAIN);
    lv_obj_align(lbl_seccion_red, LV_ALIGN_TOP_LEFT, 32, 276);

    lbl_config_red = lv_label_create(scr_config);
    lv_label_set_text(lbl_config_red, "Conectando...");
    lv_obj_set_style_text_color(lbl_config_red, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_config_red, fuente_16, LV_PART_MAIN);
    lv_obj_align(lbl_config_red, LV_ALIGN_TOP_LEFT, 32, 310);

    lv_obj_t *btn_red = lv_button_create(scr_config);
    lv_obj_set_size(btn_red, 260, 56);
    lv_obj_align(btn_red, LV_ALIGN_TOP_LEFT, 32, 344);
    lv_obj_set_style_bg_color(btn_red, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_radius(btn_red, 10, LV_PART_MAIN);
    lv_obj_add_event_cb(btn_red, cb_config_wifi_click, LV_EVENT_CLICKED, NULL);
    lv_obj_t *lbl_btn_red = lv_label_create(btn_red);
    lv_label_set_text(lbl_btn_red, LV_SYMBOL_WIFI "  Configurar WiFi");
    lv_obj_set_style_text_color(lbl_btn_red, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_btn_red, fuente_16, LV_PART_MAIN);
    lv_obj_center(lbl_btn_red);

    actualizar_en_config(scr_config, 424);   // qué programa tiene y si hay uno nuevo

    construir_barra_tabs(scr_config, TAB_CONFIG);

    // El teclado se crea AL FINAL (queda arriba en el orden de dibujo) y
    // tapa la barra de tabs mientras esta visible -- se muestra solo
    // mientras se edita la direccion, ver cb_config_ta_focus/defocus.
    kb_config = lv_keyboard_create(scr_config);
    lv_keyboard_set_textarea(kb_config, ta_config_url);
    lv_obj_add_flag(kb_config, LV_OBJ_FLAG_HIDDEN);
}

// --- Volver sola a Sensores por inactividad ---------------------------------

static void cb_registrar_toque(lv_event_t *e)
{
    (void)e;
    ultimo_toque_ms = lv_tick_get();
}

static void cb_verificar_inactividad(lv_timer_t *t)
{
    (void)t;
    if (lv_tick_elaps(ultimo_toque_ms) >= INACTIVIDAD_LIMITE_MS) {
        vigilat_cerrar();   // la lista de avisos tampoco queda abierta sola (la luz sigue a la vista)
    }
    if (lv_scr_act() == scr_principal) {
        return;   // ya esta en la pantalla de inicio, nada que hacer
    }
    if (lv_tick_elaps(ultimo_toque_ms) >= INACTIVIDAD_LIMITE_MS) {
        ESP_LOGI(TAG, "sin actividad por %d ms, volviendo a Sensores", (int)INACTIVIDAD_LIMITE_MS);
        lv_scr_load(scr_principal);
    }
}

// --- Prueba de audio (TEMPORAL, se saca cuando este validado el hardware) ---
// Antes de construir el reconocimiento de voz encima, hay que confirmar que
// el microfono (ES7210) y el parlante (ES8311) de ESTA placa fisica andan --
// el BSP los soporta por software, pero nunca se usaron en este proyecto.
// Graba 3 segundos y los reproduce: si se escucha lo que uno dijo, el
// hardware sirve y se puede seguir.
#define PRUEBA_AUDIO_SAMPLE_RATE 16000
#define PRUEBA_AUDIO_SEGUNDOS    3
#define PRUEBA_AUDIO_RONDAS      6      // ~36s en total: da tiempo a leer el aviso y hablar
// 30 dB, NO el maximo de 37.5: medido en esta placa, a 37.5 la voz satura el
// pico en 32767 (recorte), y el audio recortado le juega en contra al
// reconocimiento. A 30 el ruido de fondo queda en pico ~220 / promedio ~18,
// asi que la voz entra con margen de sobra.
#define PRUEBA_AUDIO_GANANCIA_DB 30.0f

__attribute__((unused))   // se deja a proposito: sirve para volver a diagnosticar el hardware de audio
static void prueba_audio_loopback(void)
{
    esp_codec_dev_handle_t mic = bsp_audio_codec_microphone_init();
    esp_codec_dev_handle_t spk = bsp_audio_codec_speaker_init();
    if (!mic || !spk) {
        ESP_LOGE(TAG, "prueba_audio: no se pudo inicializar mic(%p)/parlante(%p)", mic, spk);
        return;
    }

    esp_codec_dev_sample_info_t fs = {
        .bits_per_sample = 16,
        .channel = 1,
        .channel_mask = 0,
        .sample_rate = PRUEBA_AUDIO_SAMPLE_RATE,
    };

    const size_t muestras = PRUEBA_AUDIO_SAMPLE_RATE * PRUEBA_AUDIO_SEGUNDOS;
    const size_t bytes = muestras * sizeof(int16_t);
    int16_t *buffer = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM);   // 96KB: va a PSRAM, no a la RAM interna
    if (!buffer) {
        ESP_LOGE(TAG, "prueba_audio: sin memoria para %u bytes", (unsigned)bytes);
        return;
    }

    // En bucle a proposito: la prueba de una sola pasada corria antes de que
    // el operador llegara a hablar, y un pico bajo no distingue "el mic no
    // sirve" de "nadie dijo nada". Repitiendo, se compara el nivel de una
    // ronda en silencio contra una hablando -- ESA diferencia es la prueba.
    for (int ronda = 1; ronda <= PRUEBA_AUDIO_RONDAS; ronda++) {
        int err = esp_codec_dev_open(mic, &fs);
        if (err != ESP_CODEC_DEV_OK) {
            ESP_LOGE(TAG, "prueba_audio: abrir mic -> %d", err);
            break;
        }
        esp_codec_dev_set_in_gain(mic, PRUEBA_AUDIO_GANANCIA_DB);
        ESP_LOGW(TAG, "prueba_audio: [%d/%d] GRABANDO %ds -- HABLA AHORA",
                 ronda, PRUEBA_AUDIO_RONDAS, PRUEBA_AUDIO_SEGUNDOS);
        esp_codec_dev_read(mic, buffer, bytes);

        // Nivel de la senal: distingue "grabo algo" de "grabo silencio/nada".
        int32_t pico = 0;
        int64_t suma = 0;
        for (size_t i = 0; i < muestras; i++) {
            int32_t v = buffer[i] < 0 ? -buffer[i] : buffer[i];
            if (v > pico) pico = v;
            suma += v;
        }
        long promedio = (long)(suma / (int64_t)muestras);
        ESP_LOGW(TAG, "prueba_audio: [%d/%d] pico=%ld  promedio=%ld  %s",
                 ronda, PRUEBA_AUDIO_RONDAS, (long)pico, promedio,
                 pico > 3000 ? "<-- VOZ CLARA" : (pico > 500 ? "<-- algo se escucho" : "(silencio)"));
        esp_codec_dev_close(mic);

        err = esp_codec_dev_open(spk, &fs);
        if (err == ESP_CODEC_DEV_OK) {
            esp_codec_dev_set_out_vol(spk, 80);
            ESP_LOGW(TAG, "prueba_audio: [%d/%d] reproduciendo lo grabado...", ronda, PRUEBA_AUDIO_RONDAS);
            esp_codec_dev_write(spk, buffer, bytes);
            esp_codec_dev_close(spk);
        }
    }

    heap_caps_free(buffer);
    ESP_LOGW(TAG, "prueba_audio: terminada");
}

// --- Palabra de activacion "Jarvis" (WakeNet9, local, sin red) --------------
// Corre 100% en la placa: el modelo vive en la particion "model" (ver
// partitions.csv) y no sale ningun audio a la red hasta que se detecta la
// palabra. Dos tareas, como en el ejemplo oficial de Espressif: una alimenta
// el AFE con lo que entra por el microfono, la otra le pide el resultado.
#define VOZ_SAMPLE_RATE 16000
// 36 dB: con 30 la voz a distancia normal daba pico 2400-4700 sobre 32767
// (7-14% de la escala), bastante bajo. 37.5 saturaba pero solo hablandole
// pegado al microfono; 36 sube el nivel util sin llegar al recorte a la
// distancia con la que se usa de verdad.
#define VOZ_GANANCIA_DB 36.0f
// 0.45, y NO menos. La API documenta el rango 0.4 a 0.9999, pero medido en
// esta placa el borde tambien se rompe: 0.45 detecta y 0.40 NO, ni siquiera
// con la voz llegando fuerte. Ver la tabla en tarea_detectar_jarvis().
#define UMBRAL_WAKENET  0.45f

static const esp_afe_sr_iface_t *afe_handle = NULL;
static esp_afe_sr_data_t *afe_data = NULL;
static esp_codec_dev_handle_t mic_dev = NULL;
static esp_codec_dev_handle_t spk_dev = NULL;
// true mientras se graba/manda/reproduce un comando: hay UN solo canal de
// audio, asi que la tarea que alimenta el AFE tiene que soltar el microfono.
static volatile bool voz_ocupada = false;
static TaskHandle_t tarea_comando = NULL;

static void tarea_alimentar_afe(void *arg)
{
    int chunk = afe_handle->get_feed_chunksize(afe_data);
    int canales = afe_handle->get_feed_channel_num(afe_data);
    size_t bytes = (size_t)chunk * canales * sizeof(int16_t);
    int16_t *buff = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM);
    assert(buff);
    ESP_LOGI(TAG, "jarvis: alimentando AFE (chunk=%d, canales=%d)", chunk, canales);
    int64_t vueltas = 0, fallos = 0;
    int32_t pico_periodo = 0;
    while (1) {
        // Mientras se atiende un comando, el microfono lo usa la otra tarea
        // (y despues lo cierra para reproducir por el parlante): hay UN solo
        // canal de audio, asi que aca hay que soltarlo.
        if (voz_ocupada) { vTaskDelay(pdMS_TO_TICKS(20)); continue; }
        int r = esp_codec_dev_read(mic_dev, buff, bytes);
        if (r == ESP_CODEC_DEV_OK) {
            // Se probo amplificar aca por software (x4/x8/x16) para levantar
            // la voz lejana: NO sirvio (0 detecciones incluso con picos de
            // 7296). El problema no era la amplitud sino el umbral -- ver la
            // tabla en tarea_detectar_jarvis. Se dejo el audio crudo.
            afe_handle->feed(afe_data, buff);
            for (int i = 0; i < chunk * canales; i++) {
                int32_t v = buff[i] < 0 ? -buff[i] : buff[i];
                if (v > pico_periodo) pico_periodo = v;
            }
        } else {
            fallos++;
            vTaskDelay(pdMS_TO_TICKS(10));
        }
        // Diagnostico cada ~5s: sin esto, "no detecta" no distingue entre
        // "no llega audio al AFE" y "llega pero no reconoce la palabra".
        if (++vueltas % 150 == 0) {
            ESP_LOGI(TAG, "jarvis: feed vueltas=%lld fallos=%lld pico=%ld",
                     (long long)vueltas, (long long)fallos, (long)pico_periodo);
            pico_periodo = 0;
        }
    }
}

// --- Tras detectar "Jarvis": grabar, mandar, reproducir --------------------
// El microfono es UNO SOLO y lo esta usando la tarea que alimenta el AFE,
// asi que no se puede grabar el comando en paralelo: se pausa el feed
// (voz_ocupada), se graba, se manda, se reproduce la respuesta y recien ahi
// se vuelve a escuchar. Mientras dura eso la placa NO oye "Jarvis" -- es la
// limitacion de un solo canal de audio, ya asumida en el diseño.
#define VOZ_GRABACION_S   4
#define VOZ_GANANCIA_COMANDO 8   // ver la nota en tarea_atender_comando
#define VOZ_RESP_MAX      300000   // la confirmacion hablada ronda los 100KB
#define VOZ_CABECERA_WAV  44

static lv_obj_t *lbl_voz_aviso = NULL;   // vive en lv_layer_top: se ve sobre cualquier solapa

// El cartel se crea una vez y se muestra/oculta. Va en la capa de arriba de
// LVGL para no tener que reparentarlo cada vez que se cambia de pantalla.
static void crear_aviso_voz(void)
{
    lbl_voz_aviso = lv_label_create(lv_layer_top());
    lv_label_set_text(lbl_voz_aviso, "");
    lv_obj_set_style_bg_color(lbl_voz_aviso, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_bg_opa(lbl_voz_aviso, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_text_color(lbl_voz_aviso, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_voz_aviso, fuente_24, LV_PART_MAIN);
    lv_obj_set_style_pad_all(lbl_voz_aviso, 14, LV_PART_MAIN);
    lv_obj_set_style_radius(lbl_voz_aviso, 12, LV_PART_MAIN);
    lv_obj_align(lbl_voz_aviso, LV_ALIGN_TOP_MID, 0, 8);
    lv_obj_add_flag(lbl_voz_aviso, LV_OBJ_FLAG_HIDDEN);
}

static void mostrar_escuchando(bool si)
{
    if (!lbl_voz_aviso) return;
    bsp_display_lock(-1);
    if (si) {
        lv_label_set_text(lbl_voz_aviso, LV_SYMBOL_AUDIO "  Escuchando...");
        lv_obj_set_style_bg_color(lbl_voz_aviso, COLOR_ACENTO, LV_PART_MAIN);
        lv_obj_clear_flag(lbl_voz_aviso, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(lbl_voz_aviso, LV_OBJ_FLAG_HIDDEN);
    }
    bsp_display_unlock();
}

static void cb_ocultar_aviso_voz(lv_timer_t *t)
{
    if (lbl_voz_aviso) lv_obj_add_flag(lbl_voz_aviso, LV_OBJ_FLAG_HIDDEN);
    lv_timer_del(t);
}

// Aviso de error: se muestra unos segundos y se va solo. Existe porque si
// falla la comunicacion no hay audio para reproducir, y sin esto el
// operario se queda sin ninguna señal de que algo salio mal.
static void mostrar_aviso_voz(const char *texto)
{
    if (!lbl_voz_aviso) return;
    bsp_display_lock(-1);
    lv_label_set_text(lbl_voz_aviso, texto);
    lv_obj_set_style_bg_color(lbl_voz_aviso, COLOR_WARN, LV_PART_MAIN);
    lv_obj_clear_flag(lbl_voz_aviso, LV_OBJ_FLAG_HIDDEN);
    lv_timer_t *t = lv_timer_create(cb_ocultar_aviso_voz, 4000, NULL);
    lv_timer_set_repeat_count(t, 1);
    bsp_display_unlock();
}

static void escribir_cabecera_wav(uint8_t *b, uint32_t datos)
{
    const uint32_t tasa = VOZ_SAMPLE_RATE;
    memcpy(b, "RIFF", 4);
    uint32_t tam = 36 + datos;                memcpy(b + 4, &tam, 4);
    memcpy(b + 8, "WAVEfmt ", 8);
    uint32_t fmt = 16;                        memcpy(b + 16, &fmt, 4);
    uint16_t pcm = 1, canales = 1;            memcpy(b + 20, &pcm, 2); memcpy(b + 22, &canales, 2);
    memcpy(b + 24, &tasa, 4);
    uint32_t bps = tasa * 2;                  memcpy(b + 28, &bps, 4);
    uint16_t align = 2, bits = 16;            memcpy(b + 32, &align, 2); memcpy(b + 34, &bits, 2);
    memcpy(b + 36, "data", 4);                memcpy(b + 40, &datos, 4);
}

static void reproducir(const uint8_t *wav, int largo)
{
    if (largo <= VOZ_CABECERA_WAV) return;
    esp_codec_dev_sample_info_t fs = {
        .bits_per_sample = 16, .channel = 1, .channel_mask = 0, .sample_rate = VOZ_SAMPLE_RATE,
    };
    if (esp_codec_dev_open(spk_dev, &fs) != ESP_CODEC_DEV_OK) {
        ESP_LOGE(TAG, "jarvis: no se pudo abrir el parlante");
        return;
    }
    esp_codec_dev_set_out_vol(spk_dev, 85);
    // Se saltea la cabecera: el servidor manda 16 kHz mono, igual que grabamos.
    esp_codec_dev_write(spk_dev, (void *)(wav + VOZ_CABECERA_WAV), largo - VOZ_CABECERA_WAV);
    esp_codec_dev_close(spk_dev);
}

static void tarea_atender_comando(void *arg)
{
    const uint32_t muestras = VOZ_SAMPLE_RATE * VOZ_GRABACION_S;
    const uint32_t datos = muestras * sizeof(int16_t);
    uint8_t *wav = heap_caps_malloc(VOZ_CABECERA_WAV + datos, MALLOC_CAP_SPIRAM);
    uint8_t *resp = heap_caps_malloc(VOZ_RESP_MAX, MALLOC_CAP_SPIRAM);
    if (!wav || !resp) {
        ESP_LOGE(TAG, "jarvis: sin memoria para el buffer de voz");
        vTaskDelete(NULL);
        return;
    }
    escribir_cabecera_wav(wav, datos);

    while (1) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        voz_ocupada = true;
        vTaskDelay(pdMS_TO_TICKS(30));   // que el feed llegue a soltar el microfono

        mostrar_escuchando(true);
        ESP_LOGW(TAG, "jarvis: grabando comando (%ds)...", VOZ_GRABACION_S);
        int r = esp_codec_dev_read(mic_dev, wav + VOZ_CABECERA_WAV, datos);
        mostrar_escuchando(false);
        if (r != ESP_CODEC_DEV_OK) {
            ESP_LOGE(TAG, "jarvis: fallo la grabacion (%d)", r);
            voz_ocupada = false;
            continue;
        }

        // Amplificar el comando ANTES de mandarlo. A la distancia real de
        // uso el microfono entrega picos de 200-600, y con eso el servidor
        // transcribia CADENA VACIA (medido: 5 pedidos seguidos con texto
        // ''). Las dos veces que funciono fue hablandole cerca.
        //
        // Esto es un camino DISTINTO al que no sirvio para la palabra
        // clave: aca el audio va crudo al transcriptor, sin pasar por el
        // detector. Se satura a proposito en vez de dejar desbordar el
        // int16: un desborde suena a chasquido y es peor que un recorte.
        int16_t *m = (int16_t *)(wav + VOZ_CABECERA_WAV);
        int32_t pico = 0;
        for (uint32_t i = 0; i < muestras; i++) {
            int32_t v = (int32_t)m[i] * VOZ_GANANCIA_COMANDO;
            if (v > 32767) v = 32767; else if (v < -32768) v = -32768;
            m[i] = (int16_t)v;
            int32_t a = v < 0 ? -v : v;
            if (a > pico) pico = a;
        }
        ESP_LOGI(TAG, "jarvis: comando amplificado x%d, pico %ld",
                 VOZ_GANANCIA_COMANDO, (long)pico);
        esp_codec_dev_close(mic_dev);

        char url[192];
        snprintf(url, sizeof(url), "%s/api/iot/pantalla/voz", base_url);
        esp_http_client_config_t cfg = {
            .url = url, .method = HTTP_METHOD_POST,
            .timeout_ms = 20000,   // transcribir + sintetizar puede tardar varios segundos
        };
        esp_http_client_handle_t cli = esp_http_client_init(&cfg);
        esp_http_client_set_header(cli, "Content-Type", "audio/wav");
        int leido = 0, estado = 0;
        esp_err_t err = esp_http_client_open(cli, VOZ_CABECERA_WAV + datos);
        if (err == ESP_OK) {
            int escrito = esp_http_client_write(cli, (const char *)wav, VOZ_CABECERA_WAV + datos);
            if (escrito == (int)(VOZ_CABECERA_WAV + datos) && esp_http_client_fetch_headers(cli) >= 0) {
                estado = esp_http_client_get_status_code(cli);
                if (estado == 200) {
                    int n;
                    while (leido < VOZ_RESP_MAX &&
                           (n = esp_http_client_read(cli, (char *)resp + leido, VOZ_RESP_MAX - leido)) > 0) {
                        leido += n;
                    }
                }
            }
        }
        esp_http_client_cleanup(cli);

        if (estado == 200 && leido > VOZ_CABECERA_WAV) {
            ESP_LOGI(TAG, "jarvis: respuesta de %d bytes, reproduciendo", leido);
            reproducir(resp, leido);
        } else {
            // Sin audio que reproducir no hay forma de avisarle al operario
            // desde la placa: queda en el log y en el cartel de la pantalla.
            ESP_LOGW(TAG, "jarvis: sin respuesta util (estado=%d, bytes=%d, err=%s)",
                     estado, leido, esp_err_to_name(err));
            mostrar_aviso_voz("No pude comunicarme con el servidor");
        }

        // Volver a escuchar: reabrir el microfono con la misma ganancia.
        esp_codec_dev_sample_info_t fs = {
            .bits_per_sample = 16, .channel = 1, .channel_mask = 0, .sample_rate = VOZ_SAMPLE_RATE,
        };
        if (esp_codec_dev_open(mic_dev, &fs) == ESP_CODEC_DEV_OK) {
            esp_codec_dev_set_in_gain(mic_dev, VOZ_GANANCIA_DB);
        } else {
            ESP_LOGE(TAG, "jarvis: no se pudo reabrir el microfono");
        }
        voz_ocupada = false;
        ESP_LOGW(TAG, "jarvis: escuchando de nuevo");
    }
}

static void tarea_detectar_jarvis(void *arg)
{
    // El umbral se fija ACA, con el AFE ya corriendo, y NO en
    // iniciar_wake_word(). Se probo al reves y no tenia efecto: la placa
    // dejaba de detectar aunque el log dijera que lo habia puesto en 0.45,
    // con los mismos niveles de voz con los que si detectaba durante la
    // calibracion (donde el valor se aplicaba desde una tarea ya activa).
    // Es tambien el orden que usa el ejemplo oficial de Espressif.
    //
    // NO BAJAR DE 0.45. Medido en esta placa, todo con la misma voz:
    //
    //     umbral 0.45                        -> 9 detecciones, luego 3/3, 2/2
    //     umbral 0.40                        -> 0
    //     umbral 0.40 + AGC del AFE          -> 0
    //     umbral 0.40 + ganancia x4/x8/x16   -> 0  (con picos de hasta 7296)
    //     umbral 0.35 (fuera de rango)       -> 0
    //
    // La API documenta el rango 0.4 a 0.9999, pero el BORDE tambien se
    // rompe: 0.40 no detecta ni con la señal fuerte. Y no avisa --
    // `set_wakenet_threshold` devuelve 1 (exito) en todos los casos.
    //
    // Ojo con la trampa de interpretacion: durante el barrido inicial
    // parecia que lo determinante era el NIVEL de la voz (detectaba con
    // picos de ~10000 y no con ~5000). Era una correlacion espuria: esas
    // corridas eran tambien las que tenian umbral valido. Amplificar por
    // software hasta picos de 7296 con umbral 0.40 dio CERO -- la amplitud
    // no era la causa.
    //
    // Con 0.45 se midieron ademas CERO disparos en silencio real (pico
    // 111-353). Si en el tambo (motores, agua) se dispara sola, subirlo
    // hacia 0.5-0.6; para mejorar el enganche, NO bajarlo: acercarse al
    // microfono o revisar la pronunciacion ("yarvis", el modelo es ingles).
    int r = afe_handle->set_wakenet_threshold(afe_data, 1, UMBRAL_WAKENET);
    ESP_LOGW(TAG, "jarvis: umbral -> %.2f (set_wakenet_threshold devolvio %d)",
             UMBRAL_WAKENET, r);
    ESP_LOGW(TAG, "jarvis: escuchando la palabra de activacion...");
    while (1) {
        afe_fetch_result_t *res = afe_handle->fetch(afe_data);
        if (!res || res->ret_value == ESP_FAIL) {
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        // El VAD dice si el AFE esta viendo VOZ. Si nunca pasa a 1, el
        // problema es el audio que entra, no el reconocedor.
        static int vad_anterior = -1;
        if (res->vad_state != vad_anterior) {
            vad_anterior = res->vad_state;
            ESP_LOGI(TAG, "jarvis: VAD -> %s", res->vad_state ? "VOZ" : "silencio");
        }
        if (res->wakeup_state == WAKENET_DETECTED) {
            ESP_LOGW(TAG, "jarvis: >>> DETECTADO <<<");
            // Se avisa y se sigue: grabar/mandar/reproducir lleva varios
            // segundos y NO puede pasar en esta tarea, que es la que tiene
            // que seguir consumiendo lo que produce el AFE.
            if (tarea_comando) xTaskNotifyGive(tarea_comando);
        }
    }
}

static void iniciar_wake_word(void)
{
    mic_dev = bsp_audio_codec_microphone_init();
    spk_dev = bsp_audio_codec_speaker_init();
    if (!mic_dev || !spk_dev) {
        ESP_LOGE(TAG, "jarvis: sin mic(%p)/parlante(%p), no se puede escuchar", mic_dev, spk_dev);
        return;
    }
    esp_codec_dev_sample_info_t fs = {
        .bits_per_sample = 16,
        .channel = 1,
        .channel_mask = 0,
        .sample_rate = VOZ_SAMPLE_RATE,
    };
    if (esp_codec_dev_open(mic_dev, &fs) != ESP_CODEC_DEV_OK) {
        ESP_LOGE(TAG, "jarvis: no se pudo abrir el microfono");
        return;
    }
    esp_codec_dev_set_in_gain(mic_dev, VOZ_GANANCIA_DB);

    srmodel_list_t *models = esp_srmodel_init("model");
    if (!models || models->num <= 0) {
        ESP_LOGE(TAG, "jarvis: no hay modelos en la particion 'model' -- "
                      "corriste 'idf.py flash' completo (no solo app-flash)?");
        return;
    }
    for (int i = 0; i < models->num; i++) {
        ESP_LOGI(TAG, "jarvis: modelo en flash: %s", models->model_name[i]);
    }

    ESP_LOGI(TAG, "jarvis: RAM interna libre antes del AFE: %u bytes (mayor bloque %u)",
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));

    // "M" = un solo canal de microfono, sin canal de referencia para
    // cancelacion de eco: la pantalla no reproduce nada mientras escucha.
    afe_config_t *cfg = afe_config_init("M", models, AFE_TYPE_SR, AFE_MODE_LOW_COST);

    // Los buffers del AFE van a PSRAM, NO a la RAM interna. Con el default
    // (mas interna) la placa se colgaba con "Load access fault" adentro de
    // la red neuronal de WakeNet: la pantalla + LVGL + WiFi ya se comen casi
    // toda la RAM interna, asi que las reservas del AFE terminaban cayendo
    // en LP-SRAM (0x5010xxxx), donde los kernels SIMD del P4 no pueden
    // leer. Esta placa tiene 32MB de PSRAM, no hay motivo para pelear por
    // la interna.
    cfg->memory_alloc_mode = AFE_MEMORY_ALLOC_MORE_PSRAM;

    // AGC del AFE: se probo y NO sirve para este problema. Queda apagado.
    // El pipeline resultante era
    //   [input] -> VAD -> WakeNet -> AGC(WakeNet) -> [output]
    // o sea que el AGC va DESPUES de WakeNet: amplifica el audio que se
    // entrega a la salida (para el reconocedor de comandos), no el que
    // usa el detector de la palabra. Con AGC activado: 0 detecciones.

    if (cfg->wakenet_model_name) {
        ESP_LOGW(TAG, "jarvis: usando wake word '%s'", cfg->wakenet_model_name);
    }
    afe_handle = esp_afe_handle_from_config(cfg);
    afe_data = afe_handle->create_from_config(cfg);
    afe_config_free(cfg);
    if (!afe_data) {
        ESP_LOGE(TAG, "jarvis: no se pudo crear el AFE");
        return;
    }
    ESP_LOGI(TAG, "jarvis: RAM interna libre despues del AFE: %u bytes (mayor bloque %u)",
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));

    // La de atender el comando arranca PRIMERO: si la de detectar avisara
    // antes de que exista, el primer "Jarvis" se perderia.
    xTaskCreate(&tarea_atender_comando, "jarvis_comando", 8192, NULL, 5, &tarea_comando);
    xTaskCreatePinnedToCore(&tarea_alimentar_afe, "jarvis_feed", 8192, NULL, 5, NULL, 0);
    xTaskCreatePinnedToCore(&tarea_detectar_jarvis, "jarvis_detect", 8192, NULL, 5, NULL, 1);
}

void app_main(void)
{
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK(ret);
    actualizar_vigilar_arranque();   // antes que nada: si el programa recién instalado falla, que pueda volver atrás
    cargar_base_url();
    ESP_LOGI(TAG, "Servidor LactIA: %s", base_url);   // por USB se ve a que direccion apunta

    cJSON_Hooks ganchos_json = {.malloc_fn = en_psram, .free_fn = free};
    cJSON_InitHooks(&ganchos_json);
    tarjetas_buf = en_psram(TARJETAS_RESP_MAX);
    ESP_ERROR_CHECK(tarjetas_buf != NULL ? ESP_OK : ESP_ERR_NO_MEM);

    // --- Pantalla ------------------------------------------------------
    bsp_display_cfg_t cfg = {
        .lv_adapter_cfg = ESP_LV_ADAPTER_DEFAULT_CONFIG(),
        .rotation = ESP_LV_ADAPTER_ROTATE_0,
        .tear_avoid_mode = ESP_LV_ADAPTER_TEAR_AVOID_MODE_TRIPLE_PARTIAL,
        // Sin esto el touch queda invertido en los dos ejes (un toque abajo
        // a la derecha se reporta arriba a la izquierda) -- lo tenia el
        // ejemplo original de Waveshare (08_lvgl_display_panel) y se me
        // habia quedado afuera al armar esta pantalla desde cero.
        .touch_flags = {
            .swap_xy = 0,
            .mirror_x = 1,
            .mirror_y = 1,
        },
    };
    // 8 KB (lo de fabrica) dejaba 2 KB libres con las letras con acentos
    // (TinyTTF las dibuja en esta tarea): medido en la placa el 26/11/2026.
    cfg.lv_adapter_cfg.task_stack_size = 12 * 1024;
    lv_display_t *display = bsp_display_start_with_config(&cfg);
    ESP_ERROR_CHECK(display != NULL ? ESP_OK : ESP_FAIL);
    bsp_display_backlight_on();

    bsp_display_lock(-1);
    fuentes_iniciar();   // antes de crear cualquier widget
    construir_pantalla_principal();
    construir_pantalla_historico();
    construir_pantalla_actuadores();
    construir_pantalla_lavado();
    construir_pantalla_config();
    pantalla_wifi_construir(volver_a_config);
    tarjetas_iniciar(grilla_sensores, grilla_salidas, abrir_historial, solicitar_pulso_actuador);
    SCREENS[TAB_SENSORES] = scr_principal;
    SCREENS[TAB_ACTUADORES] = scr_actuadores;
    SCREENS[TAB_LAVADO] = scr_lavado;
    SCREENS[TAB_CONFIG] = scr_config;
    lv_scr_load(scr_principal);

    // Cualquier toque en la pantalla (sea cual sea la solapa/objeto que lo
    // reciba) cuenta como actividad -- se engancha directo al dispositivo de
    // entrada, no a cada boton por separado, para no tener que acordarse de
    // agregarlo cada vez que se cree un widget nuevo.
    ultimo_toque_ms = lv_tick_get();
    lv_indev_add_event_cb(bsp_display_get_input_dev(), cb_registrar_toque, LV_EVENT_PRESSED, NULL);
    lv_timer_create(cb_verificar_inactividad, 5000, NULL);
    vigilat_iniciar(solicitar_confirmacion);   // la luz de Vigilat, sobre cualquier solapa
    crear_aviso_voz();   // cartel de "Escuchando..." sobre cualquier solapa (se crea despues: queda encima)

    bsp_display_unlock();

    // --- WiFi + polling periodico + pedidos bajo demanda ------------------
    cola_historico = xQueueCreate(3, sizeof(pedido_historico_t));
    cola_actuador = xQueueCreate(3, sizeof(pedido_actuador_t));
    cola_lavado_control = xQueueCreate(3, sizeof(lavado_cmd_t));
    cola_vigilat = xQueueCreate(1, sizeof(int));
    red_iniciar(&AVISOS_RED);
    // Actualización por WiFi: aquí, con la red ya inicializada (busca programas nuevos y confirma el recién instalado).
    actualizar_iniciar(base_url);
    vigia_iniciar();   // si LactIA deja de contestar, vuelve a conectar el WiFi y, si ni así, reinicia
    // Como antes, se le da a la conexion la oportunidad de entrar antes de
    // seguir; si no entra, la pantalla arranca igual y red.c sigue probando.
    red_esperar_conexion(20000);
    xTaskCreate(tarea_polling, "pantalla_polling", 8192, NULL, 5, NULL);
    xTaskCreate(tarea_historico, "pantalla_historico", 8192, NULL, 5, NULL);
    xTaskCreate(tarea_actuador, "pantalla_actuador", 8192, NULL, 5, NULL);
    xTaskCreate(tarea_polling_lavado, "pantalla_polling_lavado", 8192, NULL, 5, NULL);
    xTaskCreate(tarea_lavado_control, "pantalla_lavado_control", 8192, NULL, 5, NULL);
    xTaskCreate(tarea_vigilat, "pantalla_vigilat", 8192, NULL, 5, NULL);

    // Hardware de audio ya validado con prueba_audio_loopback() (queda
    // definida arriba por si hay que volver a diagnosticar): el ES7210
    // entrega voz clara (pico 369 en silencio contra 32767 hablando).
    vTaskDelay(pdMS_TO_TICKS(2000));   // que termine de armarse la pantalla
    iniciar_wake_word();
    actualizar_arranque_completo();
}
