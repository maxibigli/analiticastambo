#include "tarjetas.h"

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "ui_comun.h"

static const char *TAG = "tarjetas";

#define MAX_SENSORES   61          // 60 del catalogo de LactIA + el ITH
#define MAX_SALIDAS    32
#define ANCHO_NORMAL   232         // 4 por fila en una grilla de 984 con 16 de separacion
#define ANCHO_GRANDE   480         // 2 por fila
#define ANCHO_SALIDA   316         // 3 por fila

typedef struct {
    char clave[48];
    char titulo[96];
    char unidad[24];
    bool historial;
    lv_obj_t *card, *lbl_titulo, *lbl_valor, *lbl_chip, *lbl_detalle;
    lv_obj_t *aguja;                      // NULL si la tarjeta no tiene dial
    lv_point_precise_t puntos_aguja[2];   // lv_line guarda el puntero: tienen que vivir con la tarjeta
    int radio, cx, cy;
    int alto_base, ancho_texto;           // el alto crece si el titulo o el detalle necesitan dos lineas
} sensor_ui_t;

typedef struct {
    char clave[16];
    char motivo[160];                     // por que esta en uso ("" = libre)
    lv_obj_t *card, *lbl_titulo, *lbl_estado;
    lv_timer_t *timer;                    // mientras corre, la tarjeta muestra la confirmacion o el resultado
    bool armado;
} salida_ui_t;

static lv_obj_t *grilla_sen, *grilla_sal;
static sensor_ui_t *sensores_ui;
static salida_ui_t *salidas_ui;
static int n_sensores = -1, n_salidas = -1;     // -1 = todavia no llego ninguna respuesta
static uint32_t firma_sensores, firma_salidas;
static tarjetas_abrir_historial_t al_abrir_historial;
static tarjetas_pedir_pulso_t al_pedir_pulso;

// --- utilidades ---------------------------------------------------------------
static const char *texto_de(const cJSON *objeto, const char *campo)
{
    const cJSON *item = cJSON_GetObjectItem(objeto, campo);
    return cJSON_IsString(item) ? item->valuestring : "";
}

static void copiar(char *destino, size_t tamano, const char *origen)
{
    snprintf(destino, tamano, "%s", origen);
}

// FNV-1a: para saber si cambio la forma de las tarjetas (y hay que rehacerlas) o solo sus datos.
static uint32_t sumar_firma(uint32_t h, const char *s)
{
    for (; *s; s++) {
        h = (h ^ (uint8_t)*s) * 16777619u;
    }
    return (h ^ 0x1f) * 16777619u;
}

static bool color_de_zona(const char *zona, lv_color_t *color)
{
    if (strcmp(zona, "verde") == 0) {
        *color = COLOR_OK;
    } else if (strcmp(zona, "amarillo") == 0) {
        *color = COLOR_WARN;
    } else if (strcmp(zona, "rojo") == 0) {
        *color = COLOR_MAL;
    } else {
        return false;
    }
    return true;
}

static lv_obj_t *etiqueta(lv_obj_t *padre, const lv_font_t *fuente, lv_color_t color)
{
    lv_obj_t *lbl = lv_label_create(padre);
    lv_obj_set_width(lbl, LV_PCT(100));
    lv_label_set_long_mode(lbl, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_height(lbl, lv_font_get_line_height(fuente));   // una sola linea, con puntos si no entra
    lv_obj_set_style_text_font(lbl, fuente, LV_PART_MAIN);
    lv_obj_set_style_text_color(lbl, color, LV_PART_MAIN);
    lv_label_set_text(lbl, "");
    return lbl;
}

// Un texto que no entra en una linea usa dos (con puntos si aun asi no entra). Devuelve cuanto alto de mas ocupa.
static int ajustar_lineas(lv_obj_t *lbl, const lv_font_t *fuente, int ancho, const char *texto)
{
    const int linea = lv_font_get_line_height(fuente);
    lv_point_t tam;
    lv_text_get_size(&tam, texto, fuente, 0, 0, ancho, LV_TEXT_FLAG_NONE);
    const int lineas = tam.y > linea ? 2 : 1;
    lv_obj_set_height(lbl, lineas * linea);
    return (lineas - 1) * linea;
}

static lv_obj_t *tarjeta_base(lv_obj_t *padre, int ancho, int alto)
{
    lv_obj_t *card = lv_obj_create(padre);
    lv_obj_set_size(card, ancho, alto);
    lv_obj_set_style_bg_color(card, COLOR_PANEL, LV_PART_MAIN);
    lv_obj_set_style_border_color(card, COLOR_BORDE, LV_PART_MAIN);
    lv_obj_set_style_border_width(card, 1, LV_PART_MAIN);
    lv_obj_set_style_radius(card, 14, LV_PART_MAIN);
    lv_obj_set_style_pad_all(card, 12, LV_PART_MAIN);
    lv_obj_set_style_pad_row(card, 2, LV_PART_MAIN);
    lv_obj_set_flex_flow(card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_flex_align(card, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_START);   // el dial, centrado
    lv_obj_clear_flag(card, LV_OBJ_FLAG_SCROLLABLE);
    return card;
}

static void mensaje_en_grilla(lv_obj_t *grilla, const char *texto)
{
    lv_obj_t *lbl = lv_label_create(grilla);
    lv_obj_set_width(lbl, LV_PCT(100));
    lv_label_set_long_mode(lbl, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_style_text_align(lbl, LV_TEXT_ALIGN_CENTER, LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl, fuente_20, LV_PART_MAIN);
    lv_obj_set_style_text_color(lbl, COLOR_SUAVE, LV_PART_MAIN);
    lv_label_set_text(lbl, texto);
}

// --- dial ---------------------------------------------------------------------
static lv_obj_t *crear_dial(lv_obj_t *card, const cJSON *dial, sensor_ui_t *s, int radio)
{
    const int ancho = 2 * radio + 8;
    s->radio = radio;
    s->cx = ancho / 2;
    s->cy = radio + 2;

    lv_obj_t *caja = lv_obj_create(card);
    lv_obj_remove_style_all(caja);
    lv_obj_set_size(caja, ancho, radio + 22);
    lv_obj_clear_flag(caja, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_clear_flag(caja, LV_OBJ_FLAG_CLICKABLE);        // el toque es de la tarjeta (abre el historial)

    const cJSON *tramo;
    cJSON_ArrayForEach(tramo, cJSON_GetObjectItem(dial, "tramos")) {
        const cJSON *desde = cJSON_GetArrayItem(tramo, 0), *hasta = cJSON_GetArrayItem(tramo, 1);
        const cJSON *zona = cJSON_GetArrayItem(tramo, 2);
        if (!cJSON_IsNumber(desde) || !cJSON_IsNumber(hasta) || hasta->valuedouble - desde->valuedouble < 0.006) {
            continue;                                      // un tramo de menos de un grado no se dibuja
        }
        lv_color_t color = COLOR_BORDE;
        color_de_zona(cJSON_IsString(zona) ? zona->valuestring : "", &color);

        lv_obj_t *arco = lv_arc_create(caja);
        lv_obj_remove_style(arco, NULL, LV_PART_KNOB);
        lv_obj_clear_flag(arco, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_set_size(arco, 2 * radio, 2 * radio);
        lv_obj_set_pos(arco, s->cx - radio, s->cy - radio);
        lv_obj_set_style_pad_all(arco, 0, LV_PART_MAIN);
        lv_obj_set_style_arc_opa(arco, LV_OPA_TRANSP, LV_PART_INDICATOR);
        lv_obj_set_style_arc_width(arco, 12, LV_PART_MAIN);
        lv_obj_set_style_arc_color(arco, color, LV_PART_MAIN);
        lv_obj_set_style_arc_rounded(arco, false, LV_PART_MAIN);
        // Media vuelta de arriba: 180 grados (izquierda) a 360 (derecha).
        lv_arc_set_bg_angles(arco, 180 + (int)lround(180 * desde->valuedouble), 180 + (int)lround(180 * hasta->valuedouble));
    }

    lv_obj_t *min = lv_label_create(caja);
    lv_label_set_text(min, texto_de(dial, "min_texto"));
    lv_obj_set_style_text_font(min, fuente_14, LV_PART_MAIN);
    lv_obj_set_style_text_color(min, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_align(min, LV_ALIGN_BOTTOM_LEFT, 0, 0);

    lv_obj_t *max = lv_label_create(caja);
    lv_label_set_text(max, texto_de(dial, "max_texto"));
    lv_obj_set_style_text_font(max, fuente_14, LV_PART_MAIN);
    lv_obj_set_style_text_color(max, COLOR_SUAVE, LV_PART_MAIN);
    lv_obj_align(max, LV_ALIGN_BOTTOM_RIGHT, 0, 0);

    s->aguja = lv_line_create(caja);
    lv_obj_set_pos(s->aguja, 0, 0);
    lv_obj_set_style_line_width(s->aguja, 4, LV_PART_MAIN);
    lv_obj_set_style_line_rounded(s->aguja, true, LV_PART_MAIN);
    lv_obj_set_style_line_color(s->aguja, COLOR_TEXTO, LV_PART_MAIN);
    lv_obj_add_flag(s->aguja, LV_OBJ_FLAG_HIDDEN);
    return caja;
}

static void mover_aguja(sensor_ui_t *s, const cJSON *dial)
{
    const cJSON *fraccion = cJSON_GetObjectItem(dial, "aguja");
    if (!s->aguja) {
        return;
    }
    if (!cJSON_IsNumber(fraccion)) {
        lv_obj_add_flag(s->aguja, LV_OBJ_FLAG_HIDDEN);
        return;
    }
    const float angulo = 3.14159265f * (1.0f - (float)fraccion->valuedouble);
    const float largo = (float)(s->radio - 16);
    s->puntos_aguja[0].x = s->cx;
    s->puntos_aguja[0].y = s->cy;
    s->puntos_aguja[1].x = (lv_value_precise_t)lroundf(s->cx + largo * cosf(angulo));
    s->puntos_aguja[1].y = (lv_value_precise_t)lroundf(s->cy - largo * sinf(angulo));
    lv_line_set_points(s->aguja, s->puntos_aguja, 2);
    lv_obj_clear_flag(s->aguja, LV_OBJ_FLAG_HIDDEN);
}

// --- sensores -----------------------------------------------------------------
static void cb_sensor_click(lv_event_t *e)
{
    const sensor_ui_t *s = (const sensor_ui_t *)lv_event_get_user_data(e);
    if (s->historial && al_abrir_historial) {
        al_abrir_historial(s->clave, s->titulo, s->unidad);
    }
}

static void crear_sensor(sensor_ui_t *s, const cJSON *item)
{
    const char *tamano = texto_de(item, "tamano");
    const bool grande = strcmp(tamano, "grande") == 0, chico = strcmp(tamano, "chico") == 0;
    const cJSON *dial = cJSON_GetObjectItem(item, "dial");
    const bool con_dial = cJSON_IsObject(dial) && !chico;      // como la web: la tarjeta chica no muestra dial

    memset(s, 0, sizeof(*s));
    copiar(s->clave, sizeof(s->clave), texto_de(item, "clave"));
    s->historial = cJSON_IsTrue(cJSON_GetObjectItem(item, "historial"));

    s->alto_base = con_dial ? (grande ? 244 : 208) : (chico ? 108 : 132);
    s->card = tarjeta_base(grilla_sen, grande ? ANCHO_GRANDE : ANCHO_NORMAL, s->alto_base);
    s->ancho_texto = (grande ? ANCHO_GRANDE : ANCHO_NORMAL) - 26;   // menos el relleno y el borde
    if (s->historial) {
        lv_obj_add_event_cb(s->card, cb_sensor_click, LV_EVENT_CLICKED, s);
    }
    s->lbl_titulo = etiqueta(s->card, fuente_16, COLOR_SUAVE);
    if (con_dial) {
        crear_dial(s->card, dial, s, grande ? 100 : 66);
    }
    s->lbl_valor = etiqueta(s->card, chico ? fuente_20 : fuente_26, COLOR_TEXTO);
    s->lbl_chip = etiqueta(s->card, fuente_14, COLOR_SUAVE);
    s->lbl_detalle = etiqueta(s->card, fuente_14, COLOR_SUAVE);
    if (con_dial) {
        lv_obj_set_style_text_align(s->lbl_valor, LV_TEXT_ALIGN_CENTER, LV_PART_MAIN);
    }
}

static void pintar_sensor(sensor_ui_t *s, const cJSON *item)
{
    const char *chip = texto_de(item, "chip");
    const bool sin_datos = cJSON_IsTrue(cJSON_GetObjectItem(item, "sin_datos"));
    lv_color_t color;
    const bool con_color = color_de_zona(texto_de(item, "zona"), &color);

    copiar(s->titulo, sizeof(s->titulo), texto_de(item, "label"));
    copiar(s->unidad, sizeof(s->unidad), texto_de(item, "unidad"));
    lv_label_set_text(s->lbl_titulo, s->titulo);
    lv_label_set_text(s->lbl_valor, texto_de(item, "valor"));
    lv_obj_set_style_text_color(s->lbl_valor, con_color ? color : COLOR_TEXTO, LV_PART_MAIN);
    lv_label_set_text(s->lbl_chip, chip);
    lv_obj_set_style_text_color(s->lbl_chip, sin_datos ? COLOR_WARN : (con_color ? color : COLOR_SUAVE), LV_PART_MAIN);
    if (chip[0]) {
        lv_obj_clear_flag(s->lbl_chip, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s->lbl_chip, LV_OBJ_FLAG_HIDDEN);
    }
    lv_label_set_text(s->lbl_detalle, texto_de(item, "detalle"));
    lv_obj_set_height(s->card, s->alto_base + ajustar_lineas(s->lbl_titulo, fuente_16, s->ancho_texto, s->titulo)
                      + ajustar_lineas(s->lbl_detalle, fuente_14, s->ancho_texto, texto_de(item, "detalle")));
    lv_obj_set_style_border_color(s->card, sin_datos ? COLOR_WARN : (con_color ? color : COLOR_BORDE), LV_PART_MAIN);
    mover_aguja(s, cJSON_GetObjectItem(item, "dial"));
}

static uint32_t firma_de_sensores(const cJSON *lista, int n)
{
    uint32_t h = 2166136261u;
    for (int i = 0; i < n; i++) {
        const cJSON *item = cJSON_GetArrayItem(lista, i);
        h = sumar_firma(h, texto_de(item, "clave"));
        h = sumar_firma(h, texto_de(item, "tamano"));
        h = sumar_firma(h, cJSON_IsTrue(cJSON_GetObjectItem(item, "historial")) ? "h" : "");
        const cJSON *dial = cJSON_GetObjectItem(item, "dial");
        if (cJSON_IsObject(dial)) {
            h = sumar_firma(h, texto_de(dial, "min_texto"));
            h = sumar_firma(h, texto_de(dial, "max_texto"));
            char *tramos = cJSON_PrintUnformatted(cJSON_GetObjectItem(dial, "tramos"));
            if (tramos) {
                h = sumar_firma(h, tramos);
                cJSON_free(tramos);
            }
        }
    }
    return h;
}

void tarjetas_actualizar_sensores(const cJSON *lista)
{
    if (!cJSON_IsArray(lista)) {
        return;
    }
    int n = cJSON_GetArraySize(lista);
    if (n > MAX_SENSORES) {
        n = MAX_SENSORES;
    }
    const uint32_t firma = firma_de_sensores(lista, n);
    const bool rehacer = n != n_sensores || firma != firma_sensores;
    if (rehacer) {
        lv_obj_clean(grilla_sen);
        for (int i = 0; i < n; i++) {
            crear_sensor(&sensores_ui[i], cJSON_GetArrayItem(lista, i));
        }
        if (n == 0) {
            mensaje_en_grilla(grilla_sen, "No hay sensores en LactIA.");
        }
        n_sensores = n;
        firma_sensores = firma;
    }
    for (int i = 0; i < n; i++) {
        pintar_sensor(&sensores_ui[i], cJSON_GetArrayItem(lista, i));
    }
    if (rehacer) {
        ESP_LOGI(TAG, "%d sensores dibujados; RAM interna libre %u (mayor bloque %u)", n,
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
    }
}

// --- salidas ------------------------------------------------------------------
// Esperando el segundo toque la tarjeta es naranja: el nombre pasa a oscuro para que se lea.
static void fondo_de_salida(salida_ui_t *s, bool esperando_confirmacion)
{
    lv_obj_set_style_bg_color(s->card, esperando_confirmacion ? COLOR_WARN : COLOR_PANEL, LV_PART_MAIN);
    lv_obj_set_style_text_color(s->lbl_titulo, esperando_confirmacion ? COLOR_FONDO : COLOR_SUAVE, LV_PART_MAIN);
}

static void en_reposo(salida_ui_t *s)
{
    const bool ocupada = s->motivo[0] != '\0';
    s->armado = false;
    fondo_de_salida(s, false);
    lv_obj_set_style_border_color(s->card, ocupada ? COLOR_WARN : COLOR_BORDE, LV_PART_MAIN);
    lv_label_set_text(s->lbl_estado, ocupada ? s->motivo : "Tocar para activar");
    lv_obj_set_style_text_color(s->lbl_estado, ocupada ? COLOR_WARN : COLOR_TEXTO, LV_PART_MAIN);
}

static void soltar_timer(salida_ui_t *s)
{
    if (s->timer) {
        lv_timer_delete(s->timer);
        s->timer = NULL;
    }
}

static void cb_volver_a_reposo(lv_timer_t *t)
{
    salida_ui_t *s = (salida_ui_t *)lv_timer_get_user_data(t);
    s->timer = NULL;                     // LVGL lo borra solo: tiene una sola repeticion
    en_reposo(s);
}

static void mostrar_un_rato(salida_ui_t *s, const char *texto, uint32_t ms)
{
    soltar_timer(s);
    lv_label_set_text(s->lbl_estado, texto);
    lv_obj_set_style_text_color(s->lbl_estado, COLOR_TEXTO, LV_PART_MAIN);
    s->timer = lv_timer_create(cb_volver_a_reposo, ms, s);
    lv_timer_set_repeat_count(s->timer, 1);
}

static void cb_salida_click(lv_event_t *e)
{
    salida_ui_t *s = (salida_ui_t *)lv_event_get_user_data(e);
    if (s->motivo[0]) {
        return;                          // en uso por el lavado o la voz: un pulso la apagaria
    }
    if (!s->armado) {
        // Primer toque: pide confirmacion antes de activar algo real.
        mostrar_un_rato(s, "Tocá de nuevo para confirmar", 3000);
        s->armado = true;
        fondo_de_salida(s, true);
        lv_obj_set_style_text_color(s->lbl_estado, COLOR_FONDO, LV_PART_MAIN);
    } else {
        // Segundo toque, confirmado: se manda el pulso de verdad.
        s->armado = false;
        fondo_de_salida(s, false);
        mostrar_un_rato(s, "Enviando...", 10000);   // si no hay respuesta, vuelve sola
        if (al_pedir_pulso) {
            al_pedir_pulso(s->clave);
        }
    }
}

static void crear_salida(salida_ui_t *s, const cJSON *item)
{
    memset(s, 0, sizeof(*s));
    copiar(s->clave, sizeof(s->clave), texto_de(item, "clave"));
    s->card = tarjeta_base(grilla_sal, ANCHO_SALIDA, 120);
    lv_obj_add_event_cb(s->card, cb_salida_click, LV_EVENT_CLICKED, s);
    s->lbl_titulo = etiqueta(s->card, fuente_20, COLOR_SUAVE);
    s->lbl_estado = lv_label_create(s->card);
    lv_obj_set_width(s->lbl_estado, LV_PCT(100));
    lv_label_set_long_mode(s->lbl_estado, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_style_text_font(s->lbl_estado, fuente_14, LV_PART_MAIN);
}

void tarjetas_actualizar_salidas(const cJSON *lista)
{
    if (!cJSON_IsArray(lista)) {
        return;
    }
    int n = cJSON_GetArraySize(lista);
    if (n > MAX_SALIDAS) {
        n = MAX_SALIDAS;
    }
    uint32_t firma = 2166136261u;
    for (int i = 0; i < n; i++) {
        firma = sumar_firma(firma, texto_de(cJSON_GetArrayItem(lista, i), "clave"));
    }
    const bool rehacer = n != n_salidas || firma != firma_salidas;
    if (rehacer) {
        for (int i = 0; i < n_salidas; i++) {
            soltar_timer(&salidas_ui[i]);           // apuntan a tarjetas que se van a borrar
        }
        lv_obj_clean(grilla_sal);
        for (int i = 0; i < n; i++) {
            crear_salida(&salidas_ui[i], cJSON_GetArrayItem(lista, i));
        }
        if (n == 0) {
            mensaje_en_grilla(grilla_sal, "No hay salidas configuradas.\n"
                              "Poneles nombre en LactIA: Configuración, Entradas/Salidas.");
        }
        n_salidas = n;
        firma_salidas = firma;
    }
    for (int i = 0; i < n; i++) {
        const cJSON *item = cJSON_GetArrayItem(lista, i);
        salida_ui_t *s = &salidas_ui[i];
        const char *motivo = texto_de(item, "ocupada");     // null en el servidor = libre
        const bool cambio = strcmp(s->motivo, motivo) != 0;
        copiar(s->motivo, sizeof(s->motivo), motivo);
        lv_label_set_text(s->lbl_titulo, texto_de(item, "label"));
        ajustar_lineas(s->lbl_titulo, fuente_20, ANCHO_SALIDA - 26, texto_de(item, "label"));
        // No se pisa una confirmacion o un resultado que se esta mostrando, salvo que haya pasado a estar en uso.
        if (rehacer || !s->timer || (cambio && motivo[0])) {
            soltar_timer(s);
            en_reposo(s);
        }
    }
}

void tarjetas_resultado_pulso(const char *canal, int status)
{
    for (int i = 0; i < n_salidas; i++) {
        if (strcmp(salidas_ui[i].clave, canal) == 0) {
            const char *texto = status == 202 ? "Enviado" : status == 409 ? "En uso: no se mandó"
                                : "Error de conexión";
            salidas_ui[i].armado = false;
            fondo_de_salida(&salidas_ui[i], false);
            mostrar_un_rato(&salidas_ui[i], texto, 2500);
            return;
        }
    }
}

void tarjetas_iniciar(lv_obj_t *grilla_sensores, lv_obj_t *grilla_salidas,
                      tarjetas_abrir_historial_t abrir_historial, tarjetas_pedir_pulso_t pedir_pulso)
{
    grilla_sen = grilla_sensores;
    grilla_sal = grilla_salidas;
    al_abrir_historial = abrir_historial;
    al_pedir_pulso = pedir_pulso;
    sensores_ui = heap_caps_calloc(MAX_SENSORES, sizeof(sensor_ui_t), MALLOC_CAP_SPIRAM);
    salidas_ui = heap_caps_calloc(MAX_SALIDAS, sizeof(salida_ui_t), MALLOC_CAP_SPIRAM);
    assert(sensores_ui && salidas_ui);
    mensaje_en_grilla(grilla_sen, "Esperando datos de LactIA...");
    mensaje_en_grilla(grilla_sal, "Esperando datos de LactIA...");
}
