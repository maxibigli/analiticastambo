// Fuentes con acentos. Las Montserrat que trae LVGL no tienen á, é, ñ..., y los nombres de los sensores vienen de la web
// escritos como corresponde: lo que falta se dibuja desde el TTF embebido (fuentes/Montserrat-Medium.ttf).
#include "ui_comun.h"
#include "esp_log.h"

extern const uint8_t ttf_inicio[] asm("_binary_Montserrat_Medium_ttf_start");
extern const uint8_t ttf_fin[]    asm("_binary_Montserrat_Medium_ttf_end");

const lv_font_t *fuente_14 = &lv_font_montserrat_14;
const lv_font_t *fuente_16 = &lv_font_montserrat_16;
const lv_font_t *fuente_20 = &lv_font_montserrat_20;
const lv_font_t *fuente_24 = &lv_font_montserrat_24;
const lv_font_t *fuente_26 = &lv_font_montserrat_26;

static void con_acentos(lv_font_t *destino, const lv_font_t *base, int tamano, const lv_font_t **puntero)
{
    lv_font_t *ttf = lv_tiny_ttf_create_data(ttf_inicio, (size_t)(ttf_fin - ttf_inicio), tamano);
    if (!ttf) {
        ESP_LOGW("fuentes", "No se pudo crear la fuente de %d px: los acentos no se van a ver", tamano);
        return;
    }
    *destino = *base;
    destino->fallback = ttf;
    *puntero = destino;
}

void fuentes_iniciar(void)
{
    static lv_font_t f14, f16, f20, f24, f26;
    con_acentos(&f14, &lv_font_montserrat_14, 14, &fuente_14);
    con_acentos(&f16, &lv_font_montserrat_16, 16, &fuente_16);
    con_acentos(&f20, &lv_font_montserrat_20, 20, &fuente_20);
    con_acentos(&f24, &lv_font_montserrat_24, 24, &fuente_24);
    con_acentos(&f26, &lv_font_montserrat_26, 26, &fuente_26);
}
