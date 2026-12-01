// Lo que habla con LactIA, con la memoria de la placa y con la pantalla. Las decisiones están en actualizar_logica.c.
//
// Cómo se protege la placa:
//  * Solo se instala un programa firmado con la clave del proyecto (lo comprueba esp_ota_end).
//  * El programa recién instalado queda «en prueba» y se confirma recién cuando lleva 3 minutos encendido, terminó de
//    arrancar, la pantalla responde y LactIA le contesta. Si en 10 minutos no se confirmó, o si se reinicia antes, vuelve
//    el programa de antes. Ese plazo lo cuida una tarea aparte («guardia») creada al principio de app_main, para que
//    valga aunque el resto se cuelgue. La misma tarea reinicia si una instalación no termina en 10 minutos.
//  * Antes de instalar se anota cuál se está probando; si el arranque lo marca como fallido, esa publicación no se intenta
//    más (hay que volver a publicarla en LactIA). Un corte de luz durante la descarga no la descarta.
#include "actualizar.h"
#include "actualizar_logica.h"
#include "ui_comun.h"
#include "vigia.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "bsp/esp-bsp.h"
#include "cJSON.h"
#include "esp_app_desc.h"
#include "esp_http_client.h"
#include "esp_https_ota.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"

static const char *TAG = "actualizar";

#define ESPACIO_NVS "lactia"
#define NVS_INTENTO_ID "ota_id"        // el programa que se está instalando
#define NVS_INTENTO_PUB "ota_pub"      // su publicación
#define NVS_RECHAZADA "ota_rech"       // publicación que no se vuelve a intentar
#define URL_MAX 512
#define RESPUESTA_MAX 512
#define SIN_AVANCE_US (60 * 1000000LL)     // una descarga que no avanza en un minuto se corta

static const char *base;
static char id_actual[ACT_ID_LARGO];
static char rechazada[ACT_PUB_LARGO];
static volatile bool en_prueba;                    // la leen la tarea de consultas y la guardia
static volatile bool arranque_completo;
static volatile uint32_t instalando_desde_ms;      // 0: no se está instalando (una sola variable: la lee otro núcleo)
static bool hubo_fallo;
static int64_t momento_fallo_us;

static uint32_t encendida_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

static lv_obj_t *lbl_programa;     // en Configuración; NULL hasta que se arma
static lv_obj_t *capa, *barra;     // el cartel mientras instala
static TaskHandle_t tarea_consultas;           // para despertarla con el botón
static volatile bool pedido_a_mano;            // tocaron «Buscar actualización»

// --- Memoria de la placa -------------------------------------------------------

static void leer(const char *clave, char *valor, size_t largo)
{
    nvs_handle_t h;
    valor[0] = '\0';
    if (nvs_open(ESPACIO_NVS, NVS_READONLY, &h) == ESP_OK) {
        size_t n = largo;
        if (nvs_get_str(h, clave, valor, &n) != ESP_OK) {
            valor[0] = '\0';
        }
        nvs_close(h);
    }
}

// Con un valor vacío, borra la clave.
static bool guardar(const char *clave, const char *valor)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(ESPACIO_NVS, NVS_READWRITE, &h);
    if (err == ESP_OK) {
        err = valor[0] ? nvs_set_str(h, clave, valor) : nvs_erase_key(h, clave);
        if (err == ESP_ERR_NVS_NOT_FOUND) {
            err = ESP_OK;
        }
        if (err == ESP_OK) {
            err = nvs_commit(h);
        }
        nvs_close(h);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "No se pudo guardar %s: %s", clave, esp_err_to_name(err));
    }
    return err == ESP_OK;
}

static void olvidar_intento(void)
{
    guardar(NVS_INTENTO_ID, "");
    guardar(NVS_INTENTO_PUB, "");
}

static void rechazar(const char *publicacion)
{
    snprintf(rechazada, sizeof(rechazada), "%s", publicacion);
    guardar(NVS_RECHAZADA, rechazada);
}

// --- Pantalla ------------------------------------------------------------------

// Con la pantalla bloqueada (o desde un aviso de LVGL).
static void escribir(const char *estado)
{
    const esp_app_desc_t *d = esp_app_get_description();
    char fecha[48];
    act_fecha(d->date, d->time, fecha, sizeof(fecha));
    lv_label_set_text_fmt(lbl_programa, "Programa del %s (%.8s)\n%s", fecha, id_actual, estado);
}

static void pintar(const char *estado)
{
    if (!lbl_programa) {
        return;
    }
    bsp_display_lock(-1);
    escribir(estado);
    bsp_display_unlock();
}

static void cb_buscar_click(lv_event_t *e)
{
    (void)e;
    if (!tarea_consultas) {
        return;                        // todavía está arrancando
    }
    escribir("Buscando...");
    pedido_a_mano = true;
    xTaskNotifyGive(tarea_consultas);
}

void actualizar_en_config(lv_obj_t *pantalla, int y)
{
    lbl_programa = lv_label_create(pantalla);
    lv_label_set_text(lbl_programa, "Programa de la pantalla");
    lv_obj_set_style_text_color(lbl_programa, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_programa, fuente_16, LV_PART_MAIN);
    lv_obj_set_width(lbl_programa, 612);
    lv_label_set_long_mode(lbl_programa, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_align(lbl_programa, LV_ALIGN_TOP_LEFT, 32, y);

    lv_obj_t *boton = lv_button_create(pantalla);
    lv_obj_set_size(boton, 260, 56);
    lv_obj_align(boton, LV_ALIGN_TOP_LEFT, 668, y);
    lv_obj_set_style_bg_color(boton, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_radius(boton, 10, LV_PART_MAIN);
    lv_obj_add_event_cb(boton, cb_buscar_click, LV_EVENT_CLICKED, NULL);
    lv_obj_t *texto = lv_label_create(boton);
    lv_label_set_text(texto, LV_SYMBOL_REFRESH "  Buscar actualización");
    lv_obj_set_style_text_color(texto, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(texto, fuente_16, LV_PART_MAIN);
    lv_obj_center(texto);
}

// El cartel que tapa todo mientras se instala (así nadie toca nada). Con la pantalla bloqueada.
static void mostrar_cartel(void)
{
    capa = lv_obj_create(lv_layer_top());
    lv_obj_set_size(capa, LV_PCT(100), LV_PCT(100));
    lv_obj_set_style_bg_color(capa, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_set_style_bg_opa(capa, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_border_width(capa, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(capa, 0, LV_PART_MAIN);
    lv_obj_clear_flag(capa, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *texto = lv_label_create(capa);
    lv_label_set_text(texto, "Actualizando la pantalla\nNo la desenchufes: se reinicia sola.");
    lv_obj_set_style_text_color(texto, COLOR_TEXTO, LV_PART_MAIN);
    lv_obj_set_style_text_font(texto, fuente_26, LV_PART_MAIN);
    lv_obj_set_style_text_align(texto, LV_TEXT_ALIGN_CENTER, LV_PART_MAIN);
    lv_obj_align(texto, LV_ALIGN_CENTER, 0, -50);

    barra = lv_bar_create(capa);
    lv_obj_set_size(barra, 600, 24);
    lv_obj_align(barra, LV_ALIGN_CENTER, 0, 40);
    lv_bar_set_range(barra, 0, 100);
}

static void sacar_cartel(void)
{
    bsp_display_lock(-1);
    if (capa) {
        lv_obj_delete(capa);
        capa = barra = NULL;
    }
    bsp_display_unlock();
}

// --- LactIA --------------------------------------------------------------------

static bool leer_oferta(const char *texto, act_oferta_t *o)
{
    memset(o, 0, sizeof(*o));
    cJSON *raiz = cJSON_Parse(texto);
    const cJSON *publicado = cJSON_GetObjectItemCaseSensitive(raiz, "publicado");
    bool ok = cJSON_IsBool(publicado);
    if (ok && cJSON_IsTrue(publicado)) {
        const cJSON *id = cJSON_GetObjectItemCaseSensitive(raiz, "id");
        const cJSON *pub = cJSON_GetObjectItemCaseSensitive(raiz, "publicacion");
        const cJSON *tam = cJSON_GetObjectItemCaseSensitive(raiz, "tamano");
        o->publicado = true;
        if (cJSON_IsString(id)) {
            snprintf(o->id, sizeof(o->id), "%s", id->valuestring);
        }
        if (cJSON_IsString(pub)) {
            snprintf(o->publicacion, sizeof(o->publicacion), "%s", pub->valuestring);
        }
        if (cJSON_IsNumber(tam) && tam->valuedouble > 0 && tam->valuedouble < 4e9) {
            o->tamano = (uint32_t)tam->valuedouble;
        }
    }
    cJSON_Delete(raiz);
    return ok;
}

// Cuenta qué programa tiene y pregunta si hay otro. true = LactIA contestó bien.
static bool consultar(act_oferta_t *o)
{
    static char url[URL_MAX];
    static char respuesta[RESPUESTA_MAX];
    const esp_app_desc_t *d = esp_app_get_description();
    char compilado[40];
    snprintf(compilado, sizeof(compilado), "%s %s", d->date, d->time);
    if (!act_url_consulta(url, sizeof(url), base, id_actual, d->version, compilado, rechazada, en_prueba)) {
        return false;
    }
    esp_http_client_config_t config = {.url = url, .timeout_ms = 8000};
    esp_http_client_handle_t cliente = esp_http_client_init(&config);
    if (!cliente) {
        return false;
    }
    bool ok = false;
    if (esp_http_client_open(cliente, 0) == ESP_OK) {
        esp_http_client_fetch_headers(cliente);
        if (esp_http_client_get_status_code(cliente) >= 100) {
            vigia_respondio();                          // contestó, aunque sea con un error
        }
        int n = esp_http_client_read_response(cliente, respuesta, sizeof(respuesta) - 1);
        if (n >= 0 && esp_http_client_get_status_code(cliente) == 200) {
            respuesta[n] = '\0';
            ok = leer_oferta(respuesta, o);
        }
    }
    esp_http_client_cleanup(cliente);
    return ok;
}

// --- Instalar ------------------------------------------------------------------

// Lo que empezó a bajar tiene que ser el programa que se ofreció.
static esp_err_t revisar_descripcion(esp_https_ota_handle_t h, const act_oferta_t *o)
{
    esp_app_desc_t nuevo;
    esp_err_t err = esp_https_ota_get_img_desc(h, &nuevo);
    if (err != ESP_OK) {
        return err;
    }
    char id[ACT_ID_LARGO];
    act_hex(nuevo.app_elf_sha256, sizeof(nuevo.app_elf_sha256), id, sizeof(id));
    return strcmp(id, o->id) == 0 ? ESP_OK : ESP_ERR_OTA_VALIDATE_FAILED;
}

static esp_err_t bajar(esp_https_ota_handle_t h, uint32_t tamano)
{
    esp_err_t err;
    int pintado = -1, leido = -1;
    int64_t ultimo_avance = esp_timer_get_time();
    do {
        err = esp_https_ota_perform(h);
        int ahora = esp_https_ota_get_image_len_read(h);
        if (ahora != leido) {
            leido = ahora;
            ultimo_avance = esp_timer_get_time();
        } else if (esp_timer_get_time() - ultimo_avance > SIN_AVANCE_US) {
            return ESP_ERR_TIMEOUT;
        }
        int porciento = (int)((int64_t)ahora * 100 / tamano);
        if (porciento != pintado && barra) {
            pintado = porciento;
            bsp_display_lock(-1);
            lv_bar_set_value(barra, porciento > 100 ? 100 : porciento, LV_ANIM_OFF);
            bsp_display_unlock();
        }
    } while (err == ESP_ERR_HTTPS_OTA_IN_PROGRESS);
    if (err == ESP_OK && !esp_https_ota_is_complete_data_received(h)) {
        err = ESP_FAIL;
    }
    return err;
}

static void instalar(const act_oferta_t *o)
{
    static char url[URL_MAX];
    if (!act_url_descarga(url, sizeof(url), base, o->publicacion)) {
        return;
    }
    // Se anota ANTES: si el programa nuevo no arranca, el de antes sabe cuál no volver a probar. Sin poder anotarlo no
    // se instala (se volvería a intentar sin fin).
    if (!guardar(NVS_INTENTO_ID, o->id) || !guardar(NVS_INTENTO_PUB, o->publicacion)) {
        return;
    }
    ESP_LOGI(TAG, "Instalando la publicación %s (%" PRIu32 " bytes)", o->publicacion, o->tamano);
    instalando_desde_ms = encendida_ms();          // desde acá, si no termina, la guardia reinicia
    bsp_display_lock(-1);
    mostrar_cartel();
    bsp_display_unlock();

    esp_http_client_config_t http = {.url = url, .timeout_ms = 15000, .keep_alive_enable = true, .buffer_size = 4096};
    esp_https_ota_config_t config = {.http_config = &http};
    esp_https_ota_handle_t h = NULL;
    esp_err_t err = esp_https_ota_begin(&config, &h);
    if (err == ESP_OK) {
        err = revisar_descripcion(h, o);
    }
    if (err == ESP_OK) {
        err = bajar(h, o->tamano);
    }
    if (err == ESP_OK) {
        err = esp_https_ota_finish(h);     // comprueba la firma y deja el programa nuevo para el próximo arranque
        h = NULL;
    }
    if (err == ESP_OK) {
        ESP_LOGI(TAG, "Instalado: reiniciando");
        vTaskDelay(pdMS_TO_TICKS(1500));
        esp_restart();
    }
    if (h) {
        esp_https_ota_abort(h);
    }
    ESP_LOGE(TAG, "No se pudo instalar: %s", esp_err_to_name(err));
    instalando_desde_ms = 0;
    olvidar_intento();
    sacar_cartel();
    // Firma o chip que no corresponden: no tiene arreglo reintentando. Lo demás (la red) se reintenta en un rato.
    if (err == ESP_ERR_OTA_VALIDATE_FAILED || err == ESP_ERR_INVALID_VERSION) {
        rechazar(o->publicacion);
        pintar("No se pudo instalar la última versión publicada: ver LactIA.");
    } else {
        hubo_fallo = true;
        momento_fallo_us = esp_timer_get_time();
        pintar("Se cortó la descarga: se reintenta en 10 minutos.");
    }
}

// --- La tarea ------------------------------------------------------------------

static void confirmar(void)
{
    esp_err_t err = esp_ota_mark_app_valid_cancel_rollback();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "No se pudo confirmar el programa nuevo: %s", esp_err_to_name(err));
        return;
    }
    en_prueba = false;
    olvidar_intento();
    ESP_LOGI(TAG, "Programa nuevo confirmado");
}

// Devuelve true si lo publicado está esperando el momento (conviene volver a mirar pronto).
static bool atender(const act_oferta_t *o, bool a_mano)
{
    if (en_prueba) {
        pintar("Programa nuevo: comprobando unos minutos que todo ande bien.");
        return true;
    }
    uint32_t quieta = 0;
    if (lbl_programa) {       // sin la pantalla armada se da por «en uso»
        bsp_display_lock(-1);
        quieta = lv_display_get_inactive_time(NULL);
        bsp_display_unlock();
    }
    act_situacion_t s = {
        .id_actual = id_actual,
        .rechazada = rechazada,
        .en_prueba = en_prueba,
        .ms_sin_toques = quieta,
        .hubo_fallo = hubo_fallo,
        .ms_desde_fallo = hubo_fallo ? (uint32_t)((esp_timer_get_time() - momento_fallo_us) / 1000) : 0,
        .pedido_a_mano = a_mano,
    };
    const esp_partition_t *destino = esp_ota_get_next_update_partition(NULL);
    switch (act_decidir(o, &s, destino ? destino->size : 0)) {
    case ACT_NADA:
        pintar(a_mano ? "Revisado recién: no hay una versión nueva." : "Está al día.");
        return false;
    case ACT_RECHAZADA:
        pintar("No se pudo instalar la última versión publicada: ver LactIA.");
        return false;
    case ACT_ESPERAR:
        pintar("Hay una versión nueva: se instala cuando nadie toque la pantalla por un minuto.");
        return true;
    case ACT_INSTALAR:
        instalar(o);
        return false;
    }
    return false;
}

static void tarea_actualizar(void *arg)
{
    vTaskDelay(pdMS_TO_TICKS(15000));   // que se arme la pantalla y entre el WiFi
    while (1) {
        bool a_mano = pedido_a_mano;
        if (a_mano) {
            pedido_a_mano = false;
        }
        act_oferta_t oferta;
        bool contesto = consultar(&oferta);
        bool pronto = en_prueba;
        if (contesto) {
            if (en_prueba) {
                bool responde = bsp_display_lock(5000);     // la tarea de la pantalla no está colgada
                if (responde) {
                    bsp_display_unlock();
                }
                if (act_puede_confirmar(contesto, arranque_completo, responde, encendida_ms())) {
                    confirmar();
                }
            }
            pronto = atender(&oferta, a_mano) || en_prueba;
        } else {
            pintar(a_mano ? "No pude comunicarme con LactIA: revisá el WiFi y la dirección del servidor."
                          : "Sin respuesta de LactIA sobre versiones nuevas.");
        }
        // El botón «Buscar actualización» la despierta antes.
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(pronto ? 15000 : ACT_CADA_MS));
    }
}

bool actualizar_instalando(void)
{
    return instalando_desde_ms != 0;
}

bool actualizar_en_prueba(void)
{
    return en_prueba;
}

// No toca la pantalla ni la red: tiene que poder actuar aunque lo demás esté colgado.
static void tarea_guardia(void *arg)
{
    while (1) {
        vTaskDelay(pdMS_TO_TICKS(5000));
        uint32_t desde = instalando_desde_ms;      // primero esto y después la hora: la resta nunca da negativa
        uint32_t ahora = encendida_ms();
        switch (act_guardia(en_prueba, ahora, desde != 0, desde ? ahora - desde : 0)) {
        case ACT_GUARDIA_VOLVER_ATRAS: {
            ESP_LOGE(TAG, "El programa nuevo no se confirmó a tiempo: se vuelve al anterior");
            esp_err_t err = esp_ota_mark_app_invalid_rollback_and_reboot();
            ESP_LOGE(TAG, "No se pudo volver atrás: %s", esp_err_to_name(err));   // solo llega si falló
            en_prueba = false;
            break;
        }
        case ACT_GUARDIA_REINICIAR:
            ESP_LOGE(TAG, "La instalación no termina: se reinicia");
            esp_restart();
            break;
        case ACT_GUARDIA_NADA:
            break;
        }
    }
}

void actualizar_vigilar_arranque(void)
{
    const esp_app_desc_t *d = esp_app_get_description();
    act_hex(d->app_elf_sha256, sizeof(d->app_elf_sha256), id_actual, sizeof(id_actual));

    char intento_id[ACT_ID_LARGO], intento_pub[ACT_PUB_LARGO];
    leer(NVS_INTENTO_ID, intento_id, sizeof(intento_id));
    leer(NVS_INTENTO_PUB, intento_pub, sizeof(intento_pub));
    leer(NVS_RECHAZADA, rechazada, sizeof(rechazada));

    esp_ota_img_states_t estado = ESP_OTA_IMG_UNDEFINED;
    esp_ota_get_state_partition(esp_ota_get_running_partition(), &estado);
    en_prueba = estado == ESP_OTA_IMG_PENDING_VERIFY;

    // El programa que el arranque marcó como fallido (solo hace falta mirarlo si había una instalación anotada).
    char id_invalido[ACT_ID_LARGO] = "";
    if (intento_id[0]) {
        const esp_partition_t *fallida = esp_ota_get_last_invalid_partition();
        esp_app_desc_t desc_fallida;
        if (fallida && esp_ota_get_partition_description(fallida, &desc_fallida) == ESP_OK) {
            act_hex(desc_fallida.app_elf_sha256, sizeof(desc_fallida.app_elf_sha256), id_invalido, sizeof(id_invalido));
        }
    }

    switch (act_al_arrancar(intento_id, id_actual, id_invalido)) {
    case ACT_ARRANQUE_VOLVIO_ATRAS:
        ESP_LOGW(TAG, "La publicación %s no anduvo: sigue el programa de antes", intento_pub);
        rechazar(intento_pub);
        olvidar_intento();
        break;
    case ACT_ARRANQUE_INTERRUMPIDA:
        ESP_LOGW(TAG, "La instalación de la publicación %s quedó a medias: se vuelve a intentar", intento_pub);
        olvidar_intento();
        break;
    case ACT_ARRANQUE_RECIEN_INSTALADA:
        if (!en_prueba) {
            olvidar_intento();
        }
        break;
    case ACT_ARRANQUE_NORMAL:
        break;
    }
    ESP_LOGI(TAG, "Programa %.8s%s", id_actual, en_prueba ? " (en prueba)" : "");
    xTaskCreate(tarea_guardia, "actualizar_guardia", 8192, NULL, 6, NULL);
}

void actualizar_iniciar(const char *base_url)
{
    base = base_url;
    xTaskCreate(tarea_actualizar, "actualizar", 8192, NULL, 4, &tarea_consultas);
}

void actualizar_arranque_completo(void)
{
    arranque_completo = true;
}
