#include "vigilat.h"

#include <stdio.h>
#include <string.h>
#include "ui_comun.h"

#define MAX_AVISOS   5            // los que manda el servidor
#define ANCHO_LUZ    220
#define ALTO_LUZ     48

typedef struct {
    int id;
    char titulo[128];     // el servidor manda hasta 60, 40 y 220 letras; con acentos cada una puede ocupar 2 bytes
    char cuando[84];
    char texto[448];
} aviso_t;

static lv_obj_t *luz, *lbl_luz;
static lv_obj_t *panel;                    // la lista, sobre toda la pantalla (NULL = cerrada)
static lv_obj_t *lbl_panel_estado;
static aviso_t avisos[MAX_AVISOS];
static int n_avisos = 0, total = 0;
static bool hay_alarma = false;
static char estado_texto[64] = "Vigilat...";
static int confirmando = 0;                // id del aviso que se esta confirmando (0 = ninguno)
static uint32_t firma_panel = 0;           // para rehacer la lista solo si cambio
static vigilat_pedir_confirmar_t al_confirmar;

static void abrir_panel(const char *mensaje);

static const char *texto_de(const cJSON *objeto, const char *campo)
{
    const cJSON *item = cJSON_GetObjectItem(objeto, campo);
    return cJSON_IsString(item) ? item->valuestring : "";
}

// FNV-1a: para saber si cambiaron los avisos que muestra la lista.
static uint32_t firma_de_avisos(void)
{
    uint32_t h = 2166136261u ^ (uint32_t)total;
    for (int i = 0; i < n_avisos; i++) {
        h = (h ^ (uint32_t)avisos[i].id) * 16777619u;
    }
    return h;
}

static void pintar_luz(lv_color_t color, const char *texto)
{
    lv_obj_set_style_bg_color(luz, color, LV_PART_MAIN);
    lv_label_set_text(lbl_luz, texto);
}

static lv_obj_t *crear_texto(lv_obj_t *padre, const char *texto, const lv_font_t *fuente, lv_color_t color)
{
    lv_obj_t *l = lv_label_create(padre);
    lv_label_set_text(l, texto);
    lv_obj_set_style_text_font(l, fuente, LV_PART_MAIN);
    lv_obj_set_style_text_color(l, color, LV_PART_MAIN);
    return l;
}

void vigilat_cerrar(void)
{
    if (panel) {
        lv_obj_delete_async(panel);       // se puede llamar desde un boton del propio panel
        panel = NULL;
        lbl_panel_estado = NULL;
    }
}

static void cb_cerrar(lv_event_t *e)
{
    (void)e;
    vigilat_cerrar();
}

static void cb_confirmar(lv_event_t *e)
{
    const int id = (int)(intptr_t)lv_event_get_user_data(e);
    if (confirmando || !al_confirmar) {
        return;
    }
    confirmando = id;
    lv_obj_t *boton = lv_event_get_target_obj(e);
    lv_obj_add_state(boton, LV_STATE_DISABLED);
    lv_label_set_text(lv_obj_get_child(boton, 0), "Confirmando...");
    al_confirmar(id);
}

static void abrir_panel(const char *mensaje)
{
    vigilat_cerrar();
    panel = lv_obj_create(lv_layer_top());
    lv_obj_set_size(panel, 1024, 600);
    lv_obj_set_pos(panel, 0, 0);
    lv_obj_set_style_bg_color(panel, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_set_style_bg_opa(panel, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_border_width(panel, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(panel, 0, LV_PART_MAIN);
    lv_obj_set_style_pad_all(panel, 0, LV_PART_MAIN);
    lv_obj_remove_flag(panel, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *barra = lv_obj_create(panel);
    lv_obj_set_size(barra, 1024, 64);
    lv_obj_set_pos(barra, 0, 0);
    lv_obj_set_style_bg_color(barra, hay_alarma ? COLOR_MAL : COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(barra, 0, LV_PART_MAIN);
    lv_obj_remove_flag(barra, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *titulo = crear_texto(barra, hay_alarma ? "Avisos sin confirmar" : "Vigilat", fuente_24, lv_color_white());
    lv_obj_center(titulo);

    lv_obj_t *cerrar = lv_button_create(barra);
    lv_obj_set_size(cerrar, 160, 48);
    lv_obj_align(cerrar, LV_ALIGN_RIGHT_MID, 0, 0);
    lv_obj_set_style_bg_color(cerrar, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(cerrar, LV_OPA_20, LV_PART_MAIN);
    lv_obj_set_style_radius(cerrar, 8, LV_PART_MAIN);
    lv_obj_set_ext_click_area(cerrar, 24);        // boton chico y pegado al borde: mas margen de toque
    lv_obj_add_event_cb(cerrar, cb_cerrar, LV_EVENT_CLICKED, NULL);
    lv_obj_center(crear_texto(cerrar, "Cerrar", fuente_20, lv_color_white()));

    lbl_panel_estado = crear_texto(panel, mensaje ? mensaje : "", fuente_20, COLOR_WARN);
    lv_obj_set_pos(lbl_panel_estado, 24, 74);

    lv_obj_t *lista = lv_obj_create(panel);
    lv_obj_set_size(lista, 1000, 492);
    lv_obj_set_pos(lista, 12, 104);
    lv_obj_set_style_bg_opa(lista, LV_OPA_TRANSP, LV_PART_MAIN);
    lv_obj_set_style_border_width(lista, 0, LV_PART_MAIN);
    lv_obj_set_style_pad_all(lista, 4, LV_PART_MAIN);
    lv_obj_set_style_pad_row(lista, 12, LV_PART_MAIN);
    lv_obj_set_flex_flow(lista, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_scroll_dir(lista, LV_DIR_VER);

    if (!hay_alarma) {
        lv_obj_t *l = crear_texto(lista, "", fuente_24, COLOR_TEXTO);
        lv_label_set_text_fmt(l, "%s\nNo hay nada para confirmar.", estado_texto);
    }
    for (int i = 0; hay_alarma && i < n_avisos; i++) {
        lv_obj_t *card = lv_obj_create(lista);
        lv_obj_set_width(card, 960);
        lv_obj_set_height(card, LV_SIZE_CONTENT);
        lv_obj_set_style_min_height(card, 108, LV_PART_MAIN);
        lv_obj_set_style_bg_color(card, COLOR_PANEL, LV_PART_MAIN);
        lv_obj_set_style_border_color(card, COLOR_MAL, LV_PART_MAIN);
        lv_obj_set_style_border_width(card, 2, LV_PART_MAIN);
        lv_obj_set_style_radius(card, 14, LV_PART_MAIN);
        lv_obj_set_style_pad_all(card, 14, LV_PART_MAIN);
        lv_obj_remove_flag(card, LV_OBJ_FLAG_SCROLLABLE);

        lv_obj_t *columna = lv_obj_create(card);
        lv_obj_set_width(columna, 650);
        lv_obj_set_height(columna, LV_SIZE_CONTENT);
        lv_obj_set_style_bg_opa(columna, LV_OPA_TRANSP, LV_PART_MAIN);
        lv_obj_set_style_border_width(columna, 0, LV_PART_MAIN);
        lv_obj_set_style_pad_all(columna, 0, LV_PART_MAIN);
        lv_obj_set_style_pad_row(columna, 4, LV_PART_MAIN);
        lv_obj_set_flex_flow(columna, LV_FLEX_FLOW_COLUMN);
        lv_obj_remove_flag(columna, LV_OBJ_FLAG_SCROLLABLE);

        lv_obj_t *l = crear_texto(columna, "", fuente_20, COLOR_TEXTO);
        lv_label_set_text_fmt(l, "#%d  %s", avisos[i].id, avisos[i].titulo);
        lv_obj_set_width(l, 650);
        lv_label_set_long_mode(l, LV_LABEL_LONG_MODE_WRAP);
        crear_texto(columna, avisos[i].cuando, fuente_14, COLOR_SUAVE);
        l = crear_texto(columna, avisos[i].texto, fuente_16, COLOR_TEXTO);
        lv_obj_set_width(l, 650);
        lv_label_set_long_mode(l, LV_LABEL_LONG_MODE_WRAP);

        lv_obj_t *boton = lv_button_create(card);
        lv_obj_set_size(boton, 250, 76);
        lv_obj_align(boton, LV_ALIGN_RIGHT_MID, 0, 0);
        lv_obj_set_style_bg_color(boton, COLOR_ACENTO, LV_PART_MAIN);
        lv_obj_set_style_radius(boton, 12, LV_PART_MAIN);
        lv_obj_add_event_cb(boton, cb_confirmar, LV_EVENT_CLICKED, (void *)(intptr_t)avisos[i].id);
        lv_obj_center(crear_texto(boton, "Confirmo que lo vi", fuente_20, lv_color_white()));
    }
    if (hay_alarma && total > n_avisos) {
        lv_obj_t *l = crear_texto(lista, "", fuente_16, COLOR_SUAVE);
        lv_label_set_text_fmt(l, "Hay %d aviso(s) mas: aparecen al confirmar estos, o se ven en la web.", total - n_avisos);
    }
    firma_panel = firma_de_avisos();
}

static void cb_luz(lv_event_t *e)
{
    (void)e;
    confirmando = 0;
    abrir_panel(NULL);
}

void vigilat_iniciar(vigilat_pedir_confirmar_t pedir_confirmar)
{
    al_confirmar = pedir_confirmar;
    luz = lv_button_create(lv_layer_top());
    lv_obj_set_size(luz, ANCHO_LUZ, ALTO_LUZ);
    lv_obj_align(luz, LV_ALIGN_TOP_RIGHT, -10, 8);      // en el extremo derecho de la barra de arriba, libre en todas
    lv_obj_set_style_radius(luz, ALTO_LUZ / 2, LV_PART_MAIN);
    lv_obj_set_style_border_color(luz, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_border_width(luz, 2, LV_PART_MAIN);
    lv_obj_set_ext_click_area(luz, 8);                  // poco: abajo estan los botones del historico
    lv_obj_add_event_cb(luz, cb_luz, LV_EVENT_CLICKED, NULL);
    lbl_luz = crear_texto(luz, "", fuente_16, lv_color_white());
    lv_obj_center(lbl_luz);
    pintar_luz(COLOR_GRIS, estado_texto);
}

void vigilat_actualizar(const cJSON *raiz)
{
    const char *estado = texto_de(raiz, "estado");
    const cJSON *lista = cJSON_GetObjectItem(raiz, "avisos");
    const cJSON *jtotal = cJSON_GetObjectItem(raiz, "total");
    const bool antes = hay_alarma;
    snprintf(estado_texto, sizeof(estado_texto), "%s", texto_de(raiz, "texto"));

    n_avisos = 0;
    const cJSON *item;
    cJSON_ArrayForEach(item, lista) {
        const cJSON *id = cJSON_GetObjectItem(item, "id");
        if (n_avisos >= MAX_AVISOS || !cJSON_IsNumber(id)) {
            continue;
        }
        aviso_t *a = &avisos[n_avisos++];
        a->id = id->valueint;
        snprintf(a->titulo, sizeof(a->titulo), "%s", texto_de(item, "titulo"));
        snprintf(a->cuando, sizeof(a->cuando), "%s", texto_de(item, "cuando"));
        snprintf(a->texto, sizeof(a->texto), "%s", texto_de(item, "texto"));
    }
    total = cJSON_IsNumber(jtotal) ? jtotal->valueint : n_avisos;
    hay_alarma = strcmp(estado, "alarma") == 0 && n_avisos > 0;

    if (hay_alarma) {
        char texto[48];
        snprintf(texto, sizeof(texto), LV_SYMBOL_WARNING "  ALARMA (%d)", total);
        pintar_luz(COLOR_MAL, texto);
    } else if (strcmp(estado, "ok") == 0) {
        pintar_luz(COLOR_OK, LV_SYMBOL_OK "  Vigilat OK");
    } else {
        pintar_luz(COLOR_GRIS, strcmp(estado, "apagado") == 0 ? "Vigilat apagado" : "Vigilat detenido");
    }
    // La lista abierta se rehace solo si cambio lo que muestra: rehacerla cada vez la volveria arriba mientras se lee.
    if (panel && !confirmando && (antes != hay_alarma || (hay_alarma && firma_de_avisos() != firma_panel))) {
        abrir_panel(NULL);
    }
}

void vigilat_sin_datos(const char *texto)
{
    hay_alarma = false;
    n_avisos = total = 0;
    snprintf(estado_texto, sizeof(estado_texto), "%s", texto);
    pintar_luz(COLOR_GRIS, "Vigilat sin datos");
    if (panel && !confirmando && firma_panel != firma_de_avisos()) {
        abrir_panel(NULL);
    }
}

void vigilat_resultado(int id, int status)
{
    if (confirmando != id) {
        return;                        // la lista se cerro o se pidio otra cosa mientras tanto
    }
    confirmando = 0;
    if (!panel) {
        return;
    }
    if (status == 200) {
        // se saca de la lista ya; el proximo pedido al servidor confirma el estado
        for (int i = 0; i < n_avisos; i++) {
            if (avisos[i].id == id) {
                memmove(&avisos[i], &avisos[i + 1], (size_t)(n_avisos - i - 1) * sizeof(avisos[0]));
                n_avisos--;
                total--;
                break;
            }
        }
        hay_alarma = n_avisos > 0;
        if (!hay_alarma) {
            vigilat_cerrar();
            pintar_luz(COLOR_GRIS, "Confirmado");
            return;
        }
        abrir_panel("Confirmado.");
    } else {
        abrir_panel(status == 409 ? "Ese aviso ya estaba confirmado."
                    : status == 0 ? "No se pudo confirmar: sin conexion con LactIA."
                                  : "No se pudo confirmar: LactIA respondió con un error.");
    }
}
