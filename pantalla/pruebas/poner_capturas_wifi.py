"""Versión de PRUEBA para la pantalla de WiFi: recorre sola buscar redes, una clave mala, una red que no existe, la red buena
(la del firmware, sin mostrar la clave), una caída y un reinicio, y manda capturas al servidor de prueba.

Modifica main.c y pantalla_wifi.c: copiarlos antes y restaurarlos después de compilar. La segunda vuelta (tras el reinicio) borra la red
guardada durante la prueba. Revisar la IP de la PC en PC.

    python poner_capturas_wifi.py
"""
import io

PROYECTO = r"C:\Users\MAXI\CLAUDE\esp32-pantalla-lactia"
PC = "http://192.168.1.219:8099"


def parchear(archivo, cambios, agregar=""):
    ruta = PROYECTO + "\\main\\" + archivo
    t = io.open(ruta, encoding="utf-8", newline="").read()
    crlf = "\r\n" in t
    t = t.replace("\r\n", "\n")
    for viejo, nuevo in cambios:
        assert t.count(viejo) == 1, (archivo, viejo[:80], t.count(viejo))
        t = t.replace(viejo, nuevo)
    t += agregar
    io.open(ruta, "w", encoding="utf-8", newline="").write(t.replace("\n", "\r\n") if crlf else t)
    print("ok", archivo, "marcas PRUEBA:", t.count("PRUEBA"))


parchear("pantalla_wifi.c", [], agregar='''
// PRUEBA-TEMPORAL: toques simulados. La clave real sale del firmware y queda oculta.
void pantalla_wifi_prueba(int paso)
{
    switch (paso) {
    case 1: lv_obj_send_event(btn_buscar, LV_EVENT_CLICKED, NULL); break;
    case 2:
        for (int i = 0; i < n_encontradas; i++) {
            if (strcmp(encontradas[i].ssid, CONFIG_ESP_WIFI_SSID) == 0) {
                lv_obj_send_event(lv_obj_get_child(lista, i), LV_EVENT_CLICKED, NULL);
                break;
            }
        }
        break;
    case 3: lv_textarea_set_text(ta_clave, "clave-mala-de-prueba");
            lv_obj_send_event(lv_obj_get_parent(lbl_ver), LV_EVENT_CLICKED, NULL); break;
    case 4: lv_obj_send_event(lv_obj_get_parent(lbl_ver), LV_EVENT_CLICKED, NULL); break;
    case 5: lv_obj_send_event(btn_conectar, LV_EVENT_CLICKED, NULL); break;
    case 6: lv_textarea_set_text(ta_nombre, "red-que-no-existe"); lv_textarea_set_text(ta_clave, "12345678");
            lv_obj_send_event(btn_conectar, LV_EVENT_CLICKED, NULL); break;
    case 7: lv_textarea_set_text(ta_nombre, "x"); lv_textarea_set_text(ta_clave, "123");
            lv_obj_send_event(btn_conectar, LV_EVENT_CLICKED, NULL); break;
    case 8: lv_textarea_set_password_mode(ta_clave, true); lv_textarea_set_text(ta_nombre, CONFIG_ESP_WIFI_SSID);
            lv_textarea_set_text(ta_clave, CONFIG_ESP_WIFI_PASSWORD);
            lv_obj_send_event(btn_conectar, LV_EVENT_CLICKED, NULL); break;
    case 9: lv_obj_send_event(ta_nombre, LV_EVENT_CLICKED, NULL); break;
    default: break;
    }
}
''')

parchear("main.c", [
    ('#include "pantalla_wifi.h"\n', '#include "pantalla_wifi.h"\n#include "esp_wifi.h"   // PRUEBA-TEMPORAL\n'),
    ('static bool guardar_base_url(const char *nueva)', '''// PRUEBA-TEMPORAL
static void url_de_prueba(void)
{
    snprintf(base_url, sizeof(base_url), "%s", "''' + PC + '''");
}

static bool guardar_base_url(const char *nueva)'''),
    ('void app_main(void)', '''// PRUEBA-TEMPORAL: recorre la pantalla de WiFi y manda capturas.
void pantalla_wifi_prueba(int paso);
typedef struct {
    lv_draw_buf_t *imagen;
    char nombre[24];
} captura_t;
static QueueHandle_t cola_capturas;
static bool segunda_vuelta;

static void capturar(const char *nombre)
{
    lv_obj_t *pantalla = lv_screen_active();
    lv_obj_update_layout(pantalla);
    captura_t c = {.imagen = lv_snapshot_take(pantalla, LV_COLOR_FORMAT_RGB565)};
    snprintf(c.nombre, sizeof(c.nombre), "%s", nombre);
    ESP_LOGW(TAG, "PRUEBA captura %s %s", nombre, c.imagen ? "tomada" : "FALLO");
    if (c.imagen && xQueueSend(cola_capturas, &c, 0) != pdTRUE) {
        lv_draw_buf_destroy(c.imagen);
    }
}

static void tarea_capturas(void *arg)
{
    captura_t c;
    while (1) {
        if (xQueueReceive(cola_capturas, &c, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        char url[192];
        snprintf(url, sizeof(url), "%s/captura?n=%s&w=%u&h=%u&s=%u", base_url, c.nombre, (unsigned)c.imagen->header.w,
                 (unsigned)c.imagen->header.h, (unsigned)c.imagen->header.stride);
        esp_err_t err = ESP_FAIL;
        for (int intento = 0; intento < 60 && err != ESP_OK; intento++) {   // sin red un rato: reintenta
            esp_http_client_config_t config = {.url = url, .method = HTTP_METHOD_POST,
                                               .event_handler = http_actuador_event_handler, .timeout_ms = 20000};
            esp_http_client_handle_t cliente = esp_http_client_init(&config);
            esp_http_client_set_post_field(cliente, (const char *)c.imagen->data,
                                           c.imagen->header.stride * c.imagen->header.h);
            err = esp_http_client_perform(cliente);
            esp_http_client_cleanup(cliente);
            if (err != ESP_OK) {
                vTaskDelay(pdMS_TO_TICKS(2000));
            }
        }
        ESP_LOGW(TAG, "PRUEBA captura %s enviada: %s", c.nombre, esp_err_to_name(err));
        bsp_display_lock(-1);
        lv_draw_buf_destroy(c.imagen);
        bsp_display_unlock();
    }
}

static void marca_de_prueba(bool poner)
{
    nvs_handle_t h;
    if (nvs_open("lactia", NVS_READWRITE, &h) == ESP_OK) {
        if (poner) {
            nvs_set_u8(h, "prueba2", 1);
        } else {
            nvs_erase_key(h, "prueba2");
            nvs_erase_key(h, "red");
        }
        nvs_commit(h);
        nvs_close(h);
    }
}

static void cb_prueba(lv_timer_t *timer)
{
    (void)timer;
    static uint32_t t0 = 0;
    static int hecho = -1;
    if (t0 == 0) {
        t0 = lv_tick_get();
    }
    ultimo_toque_ms = lv_tick_get();
    const int s = (int)((lv_tick_get() - t0) / 1000);
    if (s == hecho) {
        return;
    }
    hecho = s;
    if (segunda_vuelta) {
        if (s == 20) { lv_scr_load(SCREENS[TAB_CONFIG]); capturar("w15_reinicio"); }
        if (s == 23) { marca_de_prueba(false); ESP_LOGW(TAG, "PRUEBA fin: borrada la red guardada en la prueba"); }
        return;
    }
    switch (s) {
    case 12: lv_scr_load(SCREENS[TAB_CONFIG]); capturar("w00_config"); break;
    case 14: pantalla_wifi_abrir(); break;
    case 15: capturar("w01_wifi"); break;
    case 16: pantalla_wifi_prueba(1); capturar("w02_buscando"); break;
    case 24: capturar("w03_redes"); break;
    case 25: pantalla_wifi_prueba(2); break;
    case 26: capturar("w04_elegida"); break;
    case 27: pantalla_wifi_prueba(3); break;
    case 28: capturar("w05_clave_visible"); break;
    case 29: pantalla_wifi_prueba(4); break;
    case 30: pantalla_wifi_prueba(5); break;
    case 31: capturar("w06_probando"); break;
    case 65: capturar("w07_clave_mala"); break;
    case 67: pantalla_wifi_prueba(6); break;
    case 100: capturar("w08_no_existe"); break;
    case 102: pantalla_wifi_prueba(7); break;
    case 103: capturar("w09_corta"); break;
    case 105: pantalla_wifi_prueba(8); break;
    case 135: capturar("w10_ok"); break;
    case 137: pantalla_wifi_prueba(9); break;
    case 138: capturar("w11_teclado"); break;
    case 140: lv_scr_load(SCREENS[TAB_CONFIG]); break;
    case 142: ESP_LOGW(TAG, "PRUEBA corto la conexion"); esp_wifi_disconnect(); break;
    case 143: capturar("w12_caida"); break;
    case 150: capturar("w13_reconectada"); break;
    case 151: pantalla_wifi_abrir(); break;
    case 152: capturar("w14_al_volver"); break;
    case 160: marca_de_prueba(true); ESP_LOGW(TAG, "PRUEBA reinicio"); esp_restart(); break;
    default: break;
    }
}

void app_main(void)'''),
    ('    cargar_base_url();\n', '''    cargar_base_url();
    url_de_prueba();   // PRUEBA-TEMPORAL
    {                  // PRUEBA-TEMPORAL
        nvs_handle_t h;
        uint8_t v = 0;
        if (nvs_open("lactia", NVS_READONLY, &h) == ESP_OK) {
            nvs_get_u8(h, "prueba2", &v);
            nvs_close(h);
        }
        segunda_vuelta = v == 1;
        ESP_LOGW(TAG, "PRUEBA vuelta %d", segunda_vuelta ? 2 : 1);
    }
'''),
    ('    tarjetas_iniciar(grilla_sensores, grilla_salidas, abrir_historial, solicitar_pulso_actuador);\n',
     '''    tarjetas_iniciar(grilla_sensores, grilla_salidas, abrir_historial, solicitar_pulso_actuador);
    cola_capturas = xQueueCreate(24, sizeof(captura_t));                      // PRUEBA-TEMPORAL
    xTaskCreate(tarea_capturas, "capturas", 8192, NULL, 4, NULL);             // PRUEBA-TEMPORAL
    lv_timer_create(cb_prueba, 250, NULL);                                    // PRUEBA-TEMPORAL
'''),
])
