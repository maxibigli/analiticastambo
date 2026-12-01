// Pruebas de main/actualizar_logica.c en la PC.
// Correr (PowerShell):  .\pruebas\probar_actualizar.ps1
#include <stdio.h>
#include <string.h>
#include "../main/actualizar_logica.h"

static int total = 0, fallas = 0;

#define OK(cond) do { total++; if (!(cond)) { fallas++; printf("FALLA %s:%d: %s\n", __func__, __LINE__, #cond); } } while (0)

#define A "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
#define B "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
#define C "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
#define PUB "20261128150000"
#define MAXIMO (6u * 1024u * 1024u)

static act_oferta_t oferta(const char *id, const char *publicacion, uint32_t tamano)
{
    act_oferta_t o = {.publicado = true, .tamano = tamano};
    snprintf(o.id, sizeof(o.id), "%s", id);
    snprintf(o.publicacion, sizeof(o.publicacion), "%s", publicacion);
    return o;
}

// Corre el programa A, nada rechazado, nadie tocó la pantalla hace un minuto.
static act_situacion_t tranquila(void)
{
    act_situacion_t s = {.id_actual = A, .rechazada = "", .ms_sin_toques = ACT_QUIETA_MS};
    return s;
}

static act_decision_t decidir(act_oferta_t o, act_situacion_t s) { return act_decidir(&o, &s, MAXIMO); }

static void sin_nada_nuevo(void)
{
    act_oferta_t o = oferta(B, PUB, 100);
    o.publicado = false;
    OK(decidir(o, tranquila()) == ACT_NADA);
    OK(decidir(oferta(A, PUB, 100), tranquila()) == ACT_NADA);          // ya la tiene
    OK(decidir(oferta("abc", PUB, 100), tranquila()) == ACT_NADA);      // huella corta
    OK(decidir(oferta("", PUB, 100), tranquila()) == ACT_NADA);
    OK(decidir(oferta(B, "", 100), tranquila()) == ACT_NADA);           // sin número de publicación
    OK(decidir(oferta(B, "12a", 100), tranquila()) == ACT_NADA);
}

static void un_programa_nuevo_se_instala(void)
{
    OK(decidir(oferta(B, PUB, 100), tranquila()) == ACT_INSTALAR);
    OK(decidir(oferta(B, PUB, MAXIMO), tranquila()) == ACT_INSTALAR);
}

static void lo_que_no_se_intenta(void)
{
    act_situacion_t s = tranquila();
    s.rechazada = PUB;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_RECHAZADA);
    OK(decidir(oferta(B, "20261128160000", 100), s) == ACT_INSTALAR);   // volver a publicar es pedir otro intento
    s.ms_sin_toques = 0;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_RECHAZADA);               // aunque la estén usando
    OK(decidir(oferta(B, PUB, 0), tranquila()) == ACT_RECHAZADA);
    OK(decidir(oferta(B, PUB, MAXIMO + 1), tranquila()) == ACT_RECHAZADA);
}

static void cuando_espera(void)
{
    act_situacion_t s = tranquila();
    s.ms_sin_toques = ACT_QUIETA_MS - 1;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_ESPERAR);                 // alguien la está usando

    s = tranquila();
    s.en_prueba = true;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_ESPERAR);                 // primero se confirma la que corre

    s = tranquila();
    s.hubo_fallo = true;
    s.ms_desde_fallo = ACT_ESPERA_FALLO_MS - 1;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_ESPERAR);
    s.ms_desde_fallo = ACT_ESPERA_FALLO_MS;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_INSTALAR);
}

static void pidiendolo_con_el_boton(void)
{
    act_situacion_t s = tranquila();
    s.pedido_a_mano = true;
    s.ms_sin_toques = 0;                                                // acaban de tocar «Buscar actualización»
    OK(decidir(oferta(B, PUB, 100), s) == ACT_INSTALAR);
    s.hubo_fallo = true;
    s.ms_desde_fallo = 0;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_INSTALAR);                // ni espera tras una descarga cortada
    s.en_prueba = true;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_ESPERAR);                 // en prueba, ni pidiéndolo

    s = tranquila();
    s.pedido_a_mano = true;
    s.rechazada = PUB;
    OK(decidir(oferta(B, PUB, 100), s) == ACT_RECHAZADA);               // lo que ya falló no se reintenta con el botón
    OK(decidir(oferta(A, PUB, 100), s) == ACT_NADA);
}

static void al_arrancar(void)
{
    OK(act_al_arrancar("", A, "") == ACT_ARRANQUE_NORMAL);
    OK(act_al_arrancar(NULL, A, "") == ACT_ARRANQUE_NORMAL);
    OK(act_al_arrancar(A, A, "") == ACT_ARRANQUE_RECIEN_INSTALADA);
    OK(act_al_arrancar(B, A, B) == ACT_ARRANQUE_VOLVIO_ATRAS);          // el arranque lo marcó como fallido
    // un corte de luz a mitad de la descarga no es un programa malo: se vuelve a intentar
    OK(act_al_arrancar(B, A, "") == ACT_ARRANQUE_INTERRUMPIDA);
    OK(act_al_arrancar(B, A, NULL) == ACT_ARRANQUE_INTERRUMPIDA);
    OK(act_al_arrancar(B, A, C) == ACT_ARRANQUE_INTERRUMPIDA);          // el fallido es otro, más viejo
}

static void confirmar_un_programa_nuevo(void)
{
    OK(act_puede_confirmar(true, true, true, ACT_CONFIRMAR_TRAS_MS));
    OK(!act_puede_confirmar(true, true, true, ACT_CONFIRMAR_TRAS_MS - 1));   // tiene que andar un rato
    OK(!act_puede_confirmar(false, true, true, ACT_CONFIRMAR_TRAS_MS));      // sin LactIA no
    OK(!act_puede_confirmar(true, false, true, ACT_CONFIRMAR_TRAS_MS));      // si no terminó de arrancar, no
    OK(!act_puede_confirmar(true, true, false, ACT_CONFIRMAR_TRAS_MS));      // si la pantalla está colgada, no
    OK(ACT_CONFIRMAR_TRAS_MS < ACT_PLAZO_PRUEBA_MS);
}

static void la_guardia(void)
{
    OK(act_guardia(false, 4000000000u, false, 0) == ACT_GUARDIA_NADA);
    OK(act_guardia(true, ACT_PLAZO_PRUEBA_MS - 1, false, 0) == ACT_GUARDIA_NADA);
    OK(act_guardia(true, ACT_PLAZO_PRUEBA_MS, false, 0) == ACT_GUARDIA_VOLVER_ATRAS);
    OK(act_guardia(false, 0, true, ACT_TOPE_INSTALAR_MS - 1) == ACT_GUARDIA_NADA);
    OK(act_guardia(false, 0, true, ACT_TOPE_INSTALAR_MS) == ACT_GUARDIA_REINICIAR);   // una instalación que no termina
    OK(act_guardia(true, ACT_PLAZO_PRUEBA_MS, true, ACT_TOPE_INSTALAR_MS) == ACT_GUARDIA_VOLVER_ATRAS);
}

static void huellas(void)
{
    uint8_t b[32];
    char s[ACT_ID_LARGO];
    memset(b, 0xaa, sizeof(b));
    act_hex(b, sizeof(b), s, sizeof(s));
    OK(strcmp(s, A) == 0);
    OK(act_id_valido(s));
    b[0] = 0x05;
    act_hex(b, 2, s, sizeof(s));
    OK(strcmp(s, "05aa") == 0);
    act_hex(b, 32, s, 5);                       // no entra: se corta sin pasarse
    OK(strcmp(s, "05aa") == 0);
    OK(!act_id_valido("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"));
    OK(!act_id_valido("gaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"));
    OK(!act_id_valido(A "a"));
    OK(!act_id_valido(NULL));
    OK(act_publicacion_valida(PUB));
    OK(!act_publicacion_valida("123456789012345678901234"));   // 24 cifras no entran
    OK(!act_publicacion_valida(NULL));
}

static void direcciones(void)
{
    char url[512];
    OK(act_url_consulta(url, sizeof(url), "http://192.168.1.10:5310/", A, "4de472b-dirty", "Nov 28 2026 14:02:19", "", false));
    OK(strcmp(url, "http://192.168.1.10:5310/api/iot/pantalla/firmware?id=" A
                   "&version=4de472b-dirty&compilado=Nov%2028%202026%2014%3A02%3A19&rechazada=&en_prueba=0") == 0);
    OK(act_url_consulta(url, sizeof(url), "http://x", A, "v&1 ñ", "", PUB, true));
    OK(strstr(url, "&version=v%261%20%C3%B1&compilado=&rechazada=" PUB "&en_prueba=1") != NULL);
    OK(!act_url_consulta(url, 60, "http://x", A, "v", "c", "", false));
    OK(act_url_descarga(url, sizeof(url), "http://x//", PUB));
    OK(strcmp(url, "http://x/api/iot/pantalla/firmware/archivo?publicacion=" PUB) == 0);
    OK(!act_url_descarga(url, 20, "http://x", PUB));
}

static void fechas(void)
{
    char s[48];
    act_fecha("Nov 28 2026", "14:02:19", s, sizeof(s));
    OK(strcmp(s, "sábado 28/11/2026 14:02") == 0);
    act_fecha("Nov  5 2026", "09:00:00", s, sizeof(s));       // el compilador pone dos espacios antes de un día de una cifra
    OK(strcmp(s, "jueves 05/11/2026 09:00") == 0);
    act_fecha("Jan  1 2027", "00:00:00", s, sizeof(s));
    OK(strcmp(s, "viernes 01/01/2027 00:00") == 0);
    act_fecha("Mar  1 2028", "23:59:59", s, sizeof(s));       // año bisiesto
    OK(strcmp(s, "miércoles 01/03/2028 23:59") == 0);
    act_fecha("hoy", "", s, sizeof(s));                       // si no se entiende, como vino
    OK(strcmp(s, "hoy ") == 0);
}

int main(void)
{
    sin_nada_nuevo();
    un_programa_nuevo_se_instala();
    lo_que_no_se_intenta();
    cuando_espera();
    pidiendolo_con_el_boton();
    al_arrancar();
    confirmar_un_programa_nuevo();
    la_guardia();
    huellas();
    direcciones();
    fechas();
    printf("%d comprobaciones, %d fallas\n", total, fallas);
    return fallas ? 1 : 0;
}
