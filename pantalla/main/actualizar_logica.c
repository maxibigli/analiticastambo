#include "actualizar_logica.h"

#include <stdio.h>
#include <string.h>

bool act_id_valido(const char *id)
{
    if (!id || strlen(id) != ACT_ID_LARGO - 1) {
        return false;
    }
    return strspn(id, "0123456789abcdef") == ACT_ID_LARGO - 1;
}

bool act_publicacion_valida(const char *publicacion)
{
    if (!publicacion) {
        return false;
    }
    size_t n = strlen(publicacion);
    return n > 0 && n < ACT_PUB_LARGO && strspn(publicacion, "0123456789") == n;
}

act_decision_t act_decidir(const act_oferta_t *o, const act_situacion_t *s, uint32_t tamano_maximo)
{
    if (!o->publicado || !act_id_valido(o->id) || !act_publicacion_valida(o->publicacion)
        || strcmp(o->id, s->id_actual) == 0) {
        return ACT_NADA;
    }
    if (strcmp(o->publicacion, s->rechazada) == 0 || o->tamano == 0 || o->tamano > tamano_maximo) {
        return ACT_RECHAZADA;
    }
    if (s->en_prueba) {
        return ACT_ESPERAR;
    }
    if (!s->pedido_a_mano
        && ((s->hubo_fallo && s->ms_desde_fallo < ACT_ESPERA_FALLO_MS) || s->ms_sin_toques < ACT_QUIETA_MS)) {
        return ACT_ESPERAR;
    }
    return ACT_INSTALAR;
}

act_arranque_t act_al_arrancar(const char *id_intentado, const char *id_actual, const char *id_invalido)
{
    if (!id_intentado || !id_intentado[0]) {
        return ACT_ARRANQUE_NORMAL;
    }
    if (strcmp(id_intentado, id_actual) == 0) {
        return ACT_ARRANQUE_RECIEN_INSTALADA;
    }
    return id_invalido && strcmp(id_intentado, id_invalido) == 0 ? ACT_ARRANQUE_VOLVIO_ATRAS : ACT_ARRANQUE_INTERRUMPIDA;
}

bool act_puede_confirmar(bool lactia_contesto, bool arranque_completo, bool pantalla_responde, uint32_t ms_encendida)
{
    return lactia_contesto && arranque_completo && pantalla_responde && ms_encendida >= ACT_CONFIRMAR_TRAS_MS;
}

act_guardia_t act_guardia(bool en_prueba, uint32_t ms_encendida, bool instalando, uint32_t ms_instalando)
{
    if (en_prueba && ms_encendida >= ACT_PLAZO_PRUEBA_MS) {
        return ACT_GUARDIA_VOLVER_ATRAS;
    }
    return instalando && ms_instalando >= ACT_TOPE_INSTALAR_MS ? ACT_GUARDIA_REINICIAR : ACT_GUARDIA_NADA;
}

void act_hex(const uint8_t *bytes, size_t n, char *salida, size_t largo)
{
    static const char CIFRAS[] = "0123456789abcdef";
    if (largo < 2 * n + 1) {
        return;
    }
    for (size_t i = 0; i < n; i++) {
        salida[2 * i] = CIFRAS[bytes[i] >> 4];
        salida[2 * i + 1] = CIFRAS[bytes[i] & 0x0f];
    }
    salida[2 * n] = '\0';
}

void act_fecha(const char *fecha, const char *hora, char *salida, size_t largo)
{
    static const char MESES[] = "JanFebMarAprMayJunJulAugSepOctNovDec";
    static const char *const DIAS[] = {"domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"};
    static const int CORRIMIENTO[] = {0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4};   // día de la semana (método de Sakamoto)
    char mes[4] = "";
    int d = 0, a = 0, h = 0, m = 0;
    const char *p = NULL;
    if (sscanf(fecha, "%3s %d %d", mes, &d, &a) == 3 && strlen(mes) == 3 && (p = strstr(MESES, mes)) != NULL
        && (p - MESES) % 3 == 0 && d >= 1 && d <= 31 && a >= 2000 && sscanf(hora, "%d:%d", &h, &m) == 2) {
        int n = (int)(p - MESES) / 3 + 1;
        int y = n < 3 ? a - 1 : a;
        int semana = (y + y / 4 - y / 100 + y / 400 + CORRIMIENTO[n - 1] + d) % 7;
        snprintf(salida, largo, "%s %02d/%02d/%d %02d:%02d", DIAS[semana], d, n, a, h, m);
        return;
    }
    snprintf(salida, largo, "%s %s", fecha, hora);
}

// Agrega `texto` escapado para ir en una dirección. Devuelve false si no entra.
static bool agregar_escapado(char *url, size_t largo, const char *texto)
{
    static const char CIFRAS[] = "0123456789ABCDEF";
    size_t n = strlen(url);
    for (const unsigned char *p = (const unsigned char *)texto; *p; p++) {
        bool suelto = (*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') || (*p >= '0' && *p <= '9')
                      || *p == '-' || *p == '.' || *p == '_' || *p == '~';
        if (n + (suelto ? 1 : 3) >= largo) {
            return false;
        }
        if (suelto) {
            url[n++] = (char)*p;
        } else {
            url[n++] = '%';
            url[n++] = CIFRAS[*p >> 4];
            url[n++] = CIFRAS[*p & 0x0f];
        }
        url[n] = '\0';
    }
    return true;
}

static bool agregar(char *url, size_t largo, const char *texto)
{
    size_t n = strlen(url);
    return (size_t)snprintf(url + n, largo - n, "%s", texto) < largo - n;
}

// La dirección de LactIA sin barras al final, seguida de la ruta.
static bool empezar(char *url, size_t largo, const char *base, const char *ruta)
{
    size_t n = strlen(base);
    while (n > 0 && base[n - 1] == '/') {
        n--;
    }
    return (size_t)snprintf(url, largo, "%.*s%s", (int)n, base, ruta) < largo;
}

bool act_url_consulta(char *url, size_t largo, const char *base, const char *id, const char *version,
                      const char *compilado, const char *rechazada, bool en_prueba)
{
    return empezar(url, largo, base, "/api/iot/pantalla/firmware?id=") && agregar_escapado(url, largo, id)
           && agregar(url, largo, "&version=") && agregar_escapado(url, largo, version)
           && agregar(url, largo, "&compilado=") && agregar_escapado(url, largo, compilado)
           && agregar(url, largo, "&rechazada=") && agregar_escapado(url, largo, rechazada)
           && agregar(url, largo, en_prueba ? "&en_prueba=1" : "&en_prueba=0");
}

bool act_url_descarga(char *url, size_t largo, const char *base, const char *publicacion)
{
    return empezar(url, largo, base, "/api/iot/pantalla/firmware/archivo?publicacion=")
           && agregar_escapado(url, largo, publicacion);
}
