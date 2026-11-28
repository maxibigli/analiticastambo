"""Segunda versión de PRUEBA de main.c: apunta al servidor de datos inventados, recorre las pantallas sola y manda capturas
(lv_snapshot) al servidor de prueba. Antes de correrlo, copiar main.c a otro lado; después, restaurar esa copia."""
import io

P = r"C:\Users\MAXI\CLAUDE\esp32-pantalla-lactia\main\main.c"
t = io.open(P, encoding="utf-8", newline="").read().replace("\r\n", "\n")


def cambiar(viejo, nuevo):
    global t
    assert t.count(viejo) == 1, (viejo[:80], t.count(viejo))
    t = t.replace(viejo, nuevo)


cambiar('''static bool guardar_base_url(const char *nueva)''', '''// PRUEBA-TEMPORAL
static void url_de_prueba(void)
{
    snprintf(base_url, sizeof(base_url), "%s", "http://192.168.1.219:8099");
}

static bool guardar_base_url(const char *nueva)''')

cambiar('''void app_main(void)''', '''// PRUEBA-TEMPORAL: recorre las pantallas y manda capturas.
typedef struct {
    lv_draw_buf_t *imagen;
    char nombre[24];
} captura_t;
static QueueHandle_t cola_capturas;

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
        esp_http_client_config_t config = {.url = url, .method = HTTP_METHOD_POST,
                                           .event_handler = http_actuador_event_handler, .timeout_ms = 20000};
        esp_http_client_handle_t cliente = esp_http_client_init(&config);
        esp_http_client_set_post_field(cliente, (const char *)c.imagen->data,
                                       c.imagen->header.stride * c.imagen->header.h);
        esp_err_t err = esp_http_client_perform(cliente);
        ESP_LOGW(TAG, "PRUEBA captura %s enviada: %s", c.nombre, esp_err_to_name(err));
        esp_http_client_cleanup(cliente);
        bsp_display_lock(-1);
        lv_draw_buf_destroy(c.imagen);
        bsp_display_unlock();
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
    ultimo_toque_ms = lv_tick_get();   // que no vuelva sola a Sensores en medio de la prueba
    const int s = (int)((lv_tick_get() - t0) / 1000);
    if (s == hecho) {
        return;
    }
    hecho = s;
    switch (s) {
    case 8: capturar("00_esperando"); break;
    case 22: capturar("01_sensores"); break;
    case 23: lv_obj_send_event(lv_obj_get_child(grilla_sensores, 2), LV_EVENT_CLICKED, NULL); break;
    case 26: lv_obj_send_event(btn_rango[2].btn, LV_EVENT_CLICKED, NULL); break;
    case 29: capturar("02_historial"); break;
    case 31: lv_scr_load(SCREENS[TAB_ACTUADORES]); break;
    case 32: lv_obj_send_event(lv_obj_get_child(grilla_salidas, 0), LV_EVENT_CLICKED, NULL); capturar("03_armado"); break;
    case 36: capturar("04_salidas"); break;
    case 38: lv_scr_load(SCREENS[TAB_CONFIG]); capturar("05_config"); break;
    case 40: lv_scr_load(SCREENS[TAB_LAVADO]); capturar("06_lavado"); break;
    case 50: lv_scr_load(scr_principal); capturar("07_cambiados"); break;
    case 52: lv_obj_scroll_to_y(grilla_sensores, LV_COORD_MAX, LV_ANIM_OFF); break;
    case 53: capturar("08_abajo"); break;
    case 54: lv_obj_scroll_to_y(grilla_sensores, 0, LV_ANIM_OFF); break;
    case 66: capturar("09_ocho"); break;
    case 80: capturar("10_lleno"); break;
    case 82: lv_obj_scroll_to_y(grilla_sensores, 1200, LV_ANIM_OFF); break;
    case 83: capturar("11_lleno_medio"); break;
    case 85: lv_scr_load(SCREENS[TAB_ACTUADORES]); break;
    case 86: capturar("12_salidas_llenas"); break;
    case 88: lv_scr_load(scr_principal); lv_obj_scroll_to_y(grilla_sensores, 0, LV_ANIM_OFF); break;
    case 138: capturar("13_error"); break;
    case 153: capturar("14_falta_actualizar"); break;
    default: break;
    }
}

void app_main(void)''')

cambiar('''    cargar_base_url();
''', '''    cargar_base_url();
    url_de_prueba();   // PRUEBA-TEMPORAL
''')
cambiar('''    tarjetas_iniciar(grilla_sensores, grilla_salidas, abrir_historial, solicitar_pulso_actuador);
''', '''    tarjetas_iniciar(grilla_sensores, grilla_salidas, abrir_historial, solicitar_pulso_actuador);
    cola_capturas = xQueueCreate(6, sizeof(captura_t));                      // PRUEBA-TEMPORAL
    xTaskCreate(tarea_capturas, "capturas", 8192, NULL, 4, NULL);             // PRUEBA-TEMPORAL
    lv_timer_create(cb_prueba, 250, NULL);                                    // PRUEBA-TEMPORAL
''')

io.open(P, "w", encoding="utf-8", newline="").write(t.replace("\n", "\r\n"))
print("ok, marcas PRUEBA:", t.count("PRUEBA"))
