// Lo que comparten las pantallas: la paleta y las fuentes.
#pragma once

#include "lvgl.h"

// Misma identidad que el dashboard web (lactia-tokens.css, tema oscuro).
#define COLOR_FONDO   lv_color_hex(0x0b1016)
#define COLOR_PANEL   lv_color_hex(0x131c26)
#define COLOR_BORDE   lv_color_hex(0x24323f)
#define COLOR_TEXTO   lv_color_hex(0xe8eef5)
#define COLOR_SUAVE   lv_color_hex(0x8fa3b8)
#define COLOR_ACENTO  lv_color_hex(0x0072CE)   /* azul DeLaval */
#define COLOR_OK      lv_color_hex(0x00875A)
#define COLOR_WARN    lv_color_hex(0xF2A900)
#define COLOR_MAL     lv_color_hex(0xE5484D)
#define COLOR_GRIS    lv_color_hex(0x4a5a6b)

// Montserrat con acentos y eñes: la fuente de LVGL de ese tamaño (letras sin acento y simbolos) y, para lo que
// no trae, el TTF embebido. Antes de fuentes_iniciar() apuntan a la de LVGL.
extern const lv_font_t *fuente_14;
extern const lv_font_t *fuente_16;
extern const lv_font_t *fuente_20;
extern const lv_font_t *fuente_24;
extern const lv_font_t *fuente_26;

void fuentes_iniciar(void);   // llamar con la pantalla bloqueada, antes de crear widgets
