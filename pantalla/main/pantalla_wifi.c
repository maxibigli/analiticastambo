// Pantalla de 1024x600: los campos y «Conectar» quedan en la mitad de arriba; el teclado, cuando aparece, ocupa la de abajo.
#include <stdint.h>
#include <string.h>
#include "pantalla_wifi.h"
#include "ui_comun.h"

#define X_CAMPO    120
#define ANCHO_CAMPO 610
#define X_BOTON    746
#define ANCHO_BOTON 246

static lv_obj_t *scr;
static lv_obj_t *lbl_actual;
static lv_obj_t *ta_nombre;
static lv_obj_t *ta_clave;
static lv_obj_t *btn_buscar;
static lv_obj_t *lbl_ver;
static lv_obj_t *btn_conectar;
static lv_obj_t *lbl_aviso;
static lv_obj_t *teclado;
static lv_obj_t *panel_lista;     // las redes encontradas, tapa el formulario
static lv_obj_t *lbl_lista;
static lv_obj_t *lista;
static lv_obj_t *btn_otra_vez;
static void (*al_volver)(void);
static bool esperando;                          // se pidió una red y falta el resultado
static char red_vigente[RED_SSID_MAX + 1];      // la que usa la pantalla (no la que se está probando)
static red_hallada_t encontradas[RED_MAX_HALLADAS];
static int n_encontradas;

static void conectar(void);

static void aviso(const char *texto, lv_color_t color)
{
    lv_label_set_text(lbl_aviso, texto);
    lv_obj_set_style_text_color(lbl_aviso, color, LV_PART_MAIN);
}

// Muestra el teclado escribiendo en `campo`; con NULL lo esconde.
static void editar(lv_obj_t *campo)
{
    lv_obj_remove_state(ta_nombre, LV_STATE_FOCUSED);
    lv_obj_remove_state(ta_clave, LV_STATE_FOCUSED);
    if (!campo) {
        lv_obj_add_flag(teclado, LV_OBJ_FLAG_HIDDEN);
        return;
    }
    lv_obj_add_state(campo, LV_STATE_FOCUSED);
    lv_keyboard_set_textarea(teclado, campo);
    lv_obj_remove_flag(teclado, LV_OBJ_FLAG_HIDDEN);
}

static void mostrar_clave(bool si)
{
    lv_textarea_set_password_mode(ta_clave, !si);
    lv_label_set_text(lbl_ver, si ? LV_SYMBOL_EYE_CLOSE "  Ocultar" : LV_SYMBOL_EYE_OPEN "  Ver clave");
}

static void habilitar(bool si)
{
    esperando = !si;
    if (si) {
        lv_obj_remove_state(btn_conectar, LV_STATE_DISABLED);
        lv_obj_remove_state(btn_buscar, LV_STATE_DISABLED);
    } else {
        lv_obj_add_state(btn_conectar, LV_STATE_DISABLED);
        lv_obj_add_state(btn_buscar, LV_STATE_DISABLED);
    }
}

static void buscar(void)
{
    editar(NULL);
    n_encontradas = 0;
    lv_obj_clean(lista);
    lv_label_set_text(lbl_lista, "Buscando redes...");
    lv_obj_add_state(btn_otra_vez, LV_STATE_DISABLED);
    lv_obj_remove_flag(panel_lista, LV_OBJ_FLAG_HIDDEN);
    red_pedir_busqueda();
}

static void conectar(void)
{
    if (esperando) {
        return;
    }
    const char *nombre = lv_textarea_get_text(ta_nombre);
    const char *clave = lv_textarea_get_text(ta_clave);
    const char *error = red_validar(nombre, clave);
    if (error) {
        aviso(error, COLOR_WARN);
        return;
    }
    editar(NULL);
    mostrar_clave(false);
    habilitar(false);
    lv_label_set_text_fmt(lbl_aviso, "Conectando a «%s»... Puede tardar medio minuto.", nombre);
    lv_obj_set_style_text_color(lbl_aviso, COLOR_TEXTO, LV_PART_MAIN);
    red_pedir_red(nombre, clave);
}

// --- Toques -------------------------------------------------------------------

static void cb_campo(lv_event_t *e)
{
    editar((lv_obj_t *)lv_event_get_user_data(e));
}

static void cb_fondo(lv_event_t *e)
{
    (void)e;
    editar(NULL);
}

static void cb_teclado(lv_event_t *e)
{
    if (lv_event_get_code(e) == LV_EVENT_CANCEL) {
        editar(NULL);
    } else if (lv_keyboard_get_textarea(teclado) == ta_nombre) {
        editar(ta_clave);      // «OK» en el nombre: sigue la clave
    } else {
        conectar();
    }
}

static void cb_ver(lv_event_t *e)
{
    (void)e;
    mostrar_clave(lv_textarea_get_password_mode(ta_clave));
}

static void cb_buscar(lv_event_t *e)
{
    (void)e;
    buscar();
}

static void cb_conectar(lv_event_t *e)
{
    (void)e;
    conectar();
}

static void cb_cerrar_lista(lv_event_t *e)
{
    (void)e;
    lv_obj_add_flag(panel_lista, LV_OBJ_FLAG_HIDDEN);
}

static void cb_elegir(lv_event_t *e)
{
    int i = (int)(uintptr_t)lv_event_get_user_data(e);
    if (i >= n_encontradas) {
        return;
    }
    lv_textarea_set_text(ta_nombre, encontradas[i].ssid);
    lv_textarea_set_text(ta_clave, "");
    mostrar_clave(false);
    lv_obj_add_flag(panel_lista, LV_OBJ_FLAG_HIDDEN);
    if (encontradas[i].abierta) {
        aviso("Red abierta, sin clave: tocá «Conectar».", COLOR_TEXTO);
        editar(NULL);
    } else {
        aviso("", COLOR_TEXTO);
        editar(ta_clave);
    }
}

static void cb_volver(lv_event_t *e)
{
    (void)e;
    al_volver();
}

// Al irse de la pantalla (con «Config» o sola por inactividad) no queda la clave escrita.
static void cb_al_salir(lv_event_t *e)
{
    (void)e;
    editar(NULL);
    mostrar_clave(false);
    lv_obj_add_flag(panel_lista, LV_OBJ_FLAG_HIDDEN);
    if (!esperando) {
        lv_textarea_set_text(ta_clave, "");
    }
}

// --- Armado -------------------------------------------------------------------

static lv_obj_t *crear_texto(lv_obj_t *padre, const char *texto, const lv_font_t *fuente, lv_color_t color, int x, int y)
{
    lv_obj_t *l = lv_label_create(padre);
    lv_label_set_text(l, texto);
    lv_obj_set_style_text_font(l, fuente, LV_PART_MAIN);
    lv_obj_set_style_text_color(l, color, LV_PART_MAIN);
    lv_obj_align(l, LV_ALIGN_TOP_LEFT, x, y);
    return l;
}

static lv_obj_t *crear_boton(lv_obj_t *padre, const char *texto, int x, int y, int ancho, lv_color_t fondo, lv_event_cb_t cb)
{
    lv_obj_t *b = lv_button_create(padre);
    lv_obj_set_size(b, ancho, 52);
    lv_obj_align(b, LV_ALIGN_TOP_LEFT, x, y);
    lv_obj_set_style_bg_color(b, fondo, LV_PART_MAIN);
    lv_obj_set_style_radius(b, 10, LV_PART_MAIN);
    lv_obj_set_style_bg_opa(b, LV_OPA_40, LV_PART_MAIN | LV_STATE_DISABLED);
    lv_obj_add_event_cb(b, cb, LV_EVENT_CLICKED, NULL);
    lv_obj_t *l = lv_label_create(b);
    lv_label_set_text(l, texto);
    lv_obj_set_style_text_color(l, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(l, fuente_16, LV_PART_MAIN);
    lv_obj_center(l);
    return b;
}

static lv_obj_t *crear_campo(int y, int largo, const char *ejemplo)
{
    lv_obj_t *ta = lv_textarea_create(scr);
    lv_textarea_set_one_line(ta, true);
    lv_obj_set_width(ta, ANCHO_CAMPO);
    lv_obj_align(ta, LV_ALIGN_TOP_LEFT, X_CAMPO, y);
    lv_obj_set_style_text_font(ta, fuente_20, LV_PART_MAIN);
    lv_obj_set_style_pad_ver(ta, 13, LV_PART_MAIN);
    lv_textarea_set_max_length(ta, largo);
    lv_textarea_set_placeholder_text(ta, ejemplo);
    lv_obj_add_event_cb(ta, cb_campo, LV_EVENT_CLICKED, ta);
    return ta;
}

static void construir_lista(void)
{
    panel_lista = lv_obj_create(scr);
    lv_obj_set_size(panel_lista, 1024, 536);
    lv_obj_align(panel_lista, LV_ALIGN_TOP_LEFT, 0, 64);
    lv_obj_set_style_bg_color(panel_lista, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_set_style_border_width(panel_lista, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(panel_lista, 0, LV_PART_MAIN);
    lv_obj_set_style_pad_all(panel_lista, 0, LV_PART_MAIN);
    lv_obj_remove_flag(panel_lista, LV_OBJ_FLAG_SCROLLABLE);

    lbl_lista = crear_texto(panel_lista, "", fuente_20, COLOR_TEXTO, 32, 24);
    lv_obj_set_width(lbl_lista, 500);
    lv_label_set_long_mode(lbl_lista, LV_LABEL_LONG_MODE_WRAP);
    btn_otra_vez = crear_boton(panel_lista, LV_SYMBOL_REFRESH "  Buscar de nuevo", 556, 12, 240, COLOR_ACENTO, cb_buscar);
    crear_boton(panel_lista, "Cerrar", 812, 12, 180, COLOR_GRIS, cb_cerrar_lista);

    lista = lv_list_create(panel_lista);
    lv_obj_set_size(lista, 960, 444);
    lv_obj_align(lista, LV_ALIGN_TOP_LEFT, 32, 78);
    lv_obj_set_style_bg_color(lista, COLOR_PANEL, LV_PART_MAIN);
    lv_obj_set_style_border_color(lista, COLOR_BORDE, LV_PART_MAIN);
    lv_obj_set_style_radius(lista, 14, LV_PART_MAIN);
    lv_obj_add_flag(panel_lista, LV_OBJ_FLAG_HIDDEN);
}

lv_obj_t *pantalla_wifi_construir(void (*volver)(void))
{
    al_volver = volver;
    scr = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(scr, COLOR_FONDO, LV_PART_MAIN);
    lv_obj_remove_flag(scr, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_event_cb(scr, cb_fondo, LV_EVENT_CLICKED, NULL);
    lv_obj_add_event_cb(scr, cb_al_salir, LV_EVENT_SCREEN_UNLOAD_START, NULL);

    lv_obj_t *barra = lv_obj_create(scr);
    lv_obj_set_size(barra, LV_PCT(100), 64);
    lv_obj_set_style_bg_color(barra, COLOR_ACENTO, LV_PART_MAIN);
    lv_obj_set_style_border_width(barra, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(barra, 0, LV_PART_MAIN);
    lv_obj_align(barra, LV_ALIGN_TOP_MID, 0, 0);
    lv_obj_remove_flag(barra, LV_OBJ_FLAG_SCROLLABLE);

    lv_obj_t *btn_volver = lv_button_create(barra);
    lv_obj_set_size(btn_volver, 140, 48);
    lv_obj_align(btn_volver, LV_ALIGN_LEFT_MID, 16, 0);
    lv_obj_set_style_bg_color(btn_volver, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(btn_volver, LV_OPA_20, LV_PART_MAIN);
    lv_obj_set_style_radius(btn_volver, 8, LV_PART_MAIN);
    lv_obj_set_ext_click_area(btn_volver, 24);
    lv_obj_add_event_cb(btn_volver, cb_volver, LV_EVENT_CLICKED, NULL);
    lv_obj_t *lbl_volver = lv_label_create(btn_volver);
    lv_label_set_text(lbl_volver, "< Config");
    lv_obj_set_style_text_color(lbl_volver, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(lbl_volver, fuente_16, LV_PART_MAIN);
    lv_obj_center(lbl_volver);

    lv_obj_t *titulo = lv_label_create(barra);
    lv_label_set_text(titulo, "WiFi");
    lv_obj_set_style_text_color(titulo, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(titulo, fuente_24, LV_PART_MAIN);
    lv_obj_center(titulo);

    lbl_actual = crear_texto(scr, "Conectando...", fuente_16, COLOR_SUAVE, 32, 76);

    crear_texto(scr, "Red", fuente_20, COLOR_TEXTO, 32, 116);
    ta_nombre = crear_campo(102, RED_SSID_MAX, "Nombre de la red (SSID)");
    btn_buscar = crear_boton(scr, LV_SYMBOL_WIFI "  Buscar redes", X_BOTON, 102, ANCHO_BOTON, COLOR_ACENTO, cb_buscar);

    crear_texto(scr, "Clave", fuente_20, COLOR_TEXTO, 32, 176);
    ta_clave = crear_campo(162, RED_CLAVE_MAX, "Dejala vacía si la red es abierta");
    lv_textarea_set_password_mode(ta_clave, true);
    lv_obj_t *btn_ver = crear_boton(scr, "", X_BOTON, 162, ANCHO_BOTON, COLOR_GRIS, cb_ver);
    lv_obj_remove_flag(btn_ver, LV_OBJ_FLAG_CLICK_FOCUSABLE);   // para seguir escribiendo en la clave
    lbl_ver = lv_obj_get_child(btn_ver, 0);

    btn_conectar = crear_boton(scr, "Conectar", X_CAMPO, 224, 260, COLOR_ACENTO, cb_conectar);
    lbl_aviso = crear_texto(scr, "", fuente_16, COLOR_TEXTO, 396, 230);
    lv_obj_set_width(lbl_aviso, 596);
    lv_label_set_long_mode(lbl_aviso, LV_LABEL_LONG_MODE_WRAP);

    lv_obj_t *ayuda = crear_texto(scr,
        "La red nueva se guarda solo si la pantalla logra conectarse. Si no, sigue con la anterior.\n"
        "Si cambiás de red, revisá en Config que la dirección del servidor LactIA siga siendo la correcta.",
        fuente_16, COLOR_SUAVE, 32, 320);
    lv_obj_set_width(ayuda, 960);
    lv_label_set_long_mode(ayuda, LV_LABEL_LONG_MODE_WRAP);

    construir_lista();

    // El teclado va al final para quedar arriba de todo.
    teclado = lv_keyboard_create(scr);
    lv_obj_add_event_cb(teclado, cb_teclado, LV_EVENT_READY, NULL);
    lv_obj_add_event_cb(teclado, cb_teclado, LV_EVENT_CANCEL, NULL);
    lv_obj_add_flag(teclado, LV_OBJ_FLAG_HIDDEN);
    mostrar_clave(false);
    return scr;
}

void pantalla_wifi_abrir(void)
{
    if (!esperando) {
        lv_textarea_set_text(ta_nombre, red_vigente);
        lv_textarea_set_text(ta_clave, "");
        aviso("", COLOR_TEXTO);
    }
    lv_screen_load(scr);
}

// --- Avisos del WiFi ----------------------------------------------------------

void pantalla_wifi_estado(red_vista_t vista, const char *ssid, const char *ip)
{
    if (vista != RED_VISTA_PROBANDO) {
        strlcpy(red_vigente, ssid, sizeof(red_vigente));
    }
    if (vista == RED_VISTA_CONECTADA) {
        lv_label_set_text_fmt(lbl_actual, "Red actual: «%s», conectada (IP %s)", ssid, ip);
    } else if (vista == RED_VISTA_PROBANDO) {
        lv_label_set_text_fmt(lbl_actual, "Probando la red «%s»...", ssid);
    } else {
        lv_label_set_text_fmt(lbl_actual, "Sin conexión. Reintentando con «%s»...", ssid);
    }
}

void pantalla_wifi_resultado(bool ok, const char *texto)
{
    habilitar(true);
    aviso(texto, ok ? COLOR_OK : COLOR_WARN);
    if (ok) {
        lv_textarea_set_text(ta_clave, "");
    }
}

void pantalla_wifi_halladas(const red_hallada_t *redes, int n, bool ok)
{
    lv_obj_remove_state(btn_otra_vez, LV_STATE_DISABLED);
    lv_obj_clean(lista);
    n_encontradas = 0;
    if (!ok) {
        lv_label_set_text(lbl_lista, "No se pudo buscar. Probá de nuevo.");
        return;
    }
    lv_label_set_text(lbl_lista, n ? "Tocá tu red:" : "No se encontraron redes. Probá de nuevo.");
    for (int i = 0; i < n && i < RED_MAX_HALLADAS; i++) {
        encontradas[i] = redes[i];
        n_encontradas = i + 1;
        lv_obj_t *fila = lv_list_add_button(lista, LV_SYMBOL_WIFI, encontradas[i].ssid);
        lv_obj_set_style_bg_color(fila, COLOR_PANEL, LV_PART_MAIN);
        lv_obj_set_style_border_color(fila, COLOR_BORDE, LV_PART_MAIN);
        lv_obj_set_style_text_color(fila, COLOR_TEXTO, LV_PART_MAIN);
        lv_obj_set_style_text_font(fila, fuente_20, LV_PART_MAIN);
        lv_obj_set_style_pad_ver(fila, 18, LV_PART_MAIN);
        lv_obj_add_event_cb(fila, cb_elegir, LV_EVENT_CLICKED, (void *)(uintptr_t)i);
        lv_obj_t *detalle = lv_label_create(fila);
        lv_label_set_text_fmt(detalle, "%s%s", red_texto_senal(redes[i].rssi), redes[i].abierta ? ", abierta" : "");
        lv_obj_set_style_text_color(detalle, COLOR_SUAVE, LV_PART_MAIN);
        lv_obj_set_style_text_font(detalle, fuente_16, LV_PART_MAIN);
    }
}
