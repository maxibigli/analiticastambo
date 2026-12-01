idf_component_register(
    SRCS main.c tarjetas.c vigilat.c fuentes.c red.c red_logica.c pantalla_wifi.c actualizar.c actualizar_logica.c vigia.c
         vigia_logica.c
    INCLUDE_DIRS .
    EMBED_FILES "fuentes/Montserrat-Medium.ttf"
    REQUIRES esp32_p4_wifi6_touch_lcd_7b lvgl__lvgl esp_wifi esp_event esp_netif esp_timer esp_http_client json nvs_flash
             app_update esp_https_ota esp_app_format)
