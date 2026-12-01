// Pruebas de main/red_logica.c en la PC, con un WiFi de mentira que anota lo que se le pide.
// Correr (PowerShell):  .\pruebas\probar_red.ps1
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "../main/red_logica.h"

static int total = 0, fallas = 0;
static char bitacora[4096];
static char texto_resultado[RED_TEXTO_MAX];
static bool falla_configurar, falla_buscar, falla_guardar;

#define OK(cond) do { total++; if (!(cond)) { fallas++; \
    printf("FALLA %s:%d: %s\n   bitacora: %s\n   texto: %s\n", __func__, __LINE__, #cond, bitacora, texto_resultado); } } while (0)

static void anotar(const char *formato, ...)
{
    va_list a;
    size_t n = strlen(bitacora);
    va_start(a, formato);
    vsnprintf(bitacora + n, sizeof(bitacora) - n, formato, a);
    va_end(a);
}

static bool f_configurar(void *c, const red_credencial_t *r) { (void)c; anotar("configurar(%s,%s);", r->ssid, r->clave); return !falla_configurar; }
static void f_conectar(void *c) { (void)c; anotar("conectar;"); }
static void f_desconectar(void *c) { (void)c; anotar("desconectar;"); }
static bool f_buscar(void *c) { (void)c; anotar("buscar;"); return !falla_buscar; }
static bool f_guardar(void *c, const red_credencial_t *r) { (void)c; anotar("guardar(%s,%s);", r->ssid, r->clave); return !falla_guardar; }
static void f_cambio(void *c) { (void)c; }
static void f_resultado(void *c, bool ok, const char *t) { (void)c; anotar("resultado(%d);", ok); snprintf(texto_resultado, sizeof(texto_resultado), "%s", t); }
static void f_busqueda(void *c, bool ok) { (void)c; anotar("busqueda(%d);", ok); }

static const red_mando_t MANDO = {f_configurar, f_conectar, f_desconectar, f_buscar, f_guardar, f_cambio, f_resultado, f_busqueda};

static red_maquina_t m;
static uint32_t ahora;

static bool hay(const char *s) { return strstr(bitacora, s) != NULL; }
static bool fue(const char *s) { return strcmp(bitacora, s) == 0; }
static void limpiar(void) { bitacora[0] = 0; }

static red_credencial_t red(const char *ssid, const char *clave)
{
    red_credencial_t c = {0};
    snprintf(c.ssid, sizeof(c.ssid), "%s", ssid);
    snprintf(c.clave, sizeof(c.clave), "%s", clave);
    return c;
}

static void ev(red_ev_t tipo, const char *ssid, int motivo)
{
    red_evento_t e = {0};
    e.tipo = tipo;
    e.motivo = motivo;
    snprintf(e.ssid, sizeof(e.ssid), "%s", ssid);
    red_logica_evento(&m, &e, ahora);
}

static void pedir(const char *ssid, const char *clave)
{
    red_evento_t e = {0};
    e.tipo = RED_EV_PEDIR_RED;
    e.nueva = red(ssid, clave);
    red_logica_evento(&m, &e, ahora);
}

static void pasan(uint32_t ms) { ahora += ms; ev(RED_EV_RELOJ, "", 0); }

static uint32_t proximo(void)
{
    uint32_t f = 0;
    return red_logica_proximo(&m, ahora, &f) ? f : 0xFFFFFFFFu;
}

static red_vista_t vista(const char *esperada)
{
    const char *s = "";
    red_vista_t v = red_logica_vista(&m, &s);
    OK(strcmp(s, esperada) == 0);
    return v;
}

static void empezar_en(uint32_t t)
{
    limpiar();
    texto_resultado[0] = 0;
    falla_configurar = falla_buscar = falla_guardar = false;
    ahora = t;
    red_credencial_t g = red("Casa", "clave1234");
    red_logica_iniciar(&m, &MANDO, NULL, &g);
}

static void empezar(void) { empezar_en(1000); }

static void conectada(void)
{
    empezar();
    ev(RED_EV_ARRANQUE, "", 0);
    ev(RED_EV_ASOCIADA, "Casa", 0);
    ev(RED_EV_CON_IP, "Casa", 0);
    limpiar();
}

// Pide una red nueva estando conectada y deja la prueba en marcha.
static void probando(const char *ssid, const char *clave)
{
    conectada();
    pedir(ssid, clave);
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALIDA_PROPIA);
    limpiar();
}

static void test_validar(void)
{
    OK(red_validar("Casa", "clave1234") == NULL);
    OK(red_validar("Abierta", "") == NULL);
    OK(red_validar("", "clave1234") != NULL);
    OK(red_validar("123456789012345678901234567890123", "clave1234") != NULL);   // 33 bytes
    OK(red_validar("12345678901234567890123456789012", "clave1234") == NULL);    // 32 bytes
    OK(red_validar("Casa", "1234567") != NULL);
    OK(red_validar("Casa", "12345678") == NULL);
    char larga[70];
    memset(larga, 'a', 63);
    larga[63] = 0;
    OK(red_validar("Casa", larga) == NULL);
    memset(larga, 'a', 64);
    larga[64] = 0;
    OK(red_validar("Casa", larga) == NULL);        // 64 cifras hexadecimales: una clave ya calculada
    larga[10] = 'z';
    OK(red_validar("Casa", larga) != NULL);
    memset(larga, 'a', 65);
    larga[65] = 0;
    OK(red_validar("Casa", larga) != NULL);
}

static red_hallada_t hallada(const char *ssid, int rssi, bool abierta)
{
    red_hallada_t h = {0};
    snprintf(h.ssid, sizeof(h.ssid), "%s", ssid);
    h.rssi = (int8_t)rssi;
    h.abierta = abierta;
    return h;
}

static void test_ordenar(void)
{
    red_hallada_t v[6] = {hallada("B", -70, false), hallada("", -30, false), hallada("A", -80, false),
                          hallada("B", -50, true), hallada("C", -60, true), hallada("A", -90, true)};
    int n = red_ordenar_halladas(v, 6);
    OK(n == 3);
    OK(strcmp(v[0].ssid, "B") == 0 && v[0].rssi == -50 && v[0].abierta);
    OK(strcmp(v[1].ssid, "C") == 0);
    OK(strcmp(v[2].ssid, "A") == 0 && v[2].rssi == -80 && !v[2].abierta);
    OK(red_ordenar_halladas(v, 0) == 0);
    OK(strcmp(red_texto_senal(-55), "señal buena") == 0);
    OK(strcmp(red_texto_senal(-65), "señal media") == 0);
    OK(strcmp(red_texto_senal(-80), "señal débil") == 0);
}

static void test_motivos(void)
{
    char t[RED_TEXTO_MAX];
    red_texto_motivo(RED_MOTIVO_SALUDO_4_VIAS, "Casa", t, sizeof(t));
    OK(strstr(t, "clave") && strstr(t, "«Casa»"));
    red_texto_motivo(RED_MOTIVO_AUTH_FALLO, "Casa", t, sizeof(t));
    OK(strstr(t, "clave"));
    red_texto_motivo(RED_MOTIVO_SIN_RED, "Casa", t, sizeof(t));
    OK(strstr(t, "No se encontró") && !strstr(t, "clave"));
    red_texto_motivo(RED_MOTIVO_SEGURIDAD, "Casa", t, sizeof(t));
    OK(strstr(t, "seguridad"));
    red_texto_motivo(99, "Casa", t, sizeof(t));
    OK(strstr(t, "99"));
}

static void test_arranque_conecta_con_la_guardada(void)
{
    empezar();
    OK(fue(""));
    ev(RED_EV_ARRANQUE, "", 0);
    OK(fue("configurar(Casa,clave1234);conectar;"));
    OK(vista("Casa") == RED_VISTA_SIN_CONEXION);
    ev(RED_EV_CON_IP, "Casa", 0);
    OK(vista("Casa") == RED_VISTA_CONECTADA);
    OK(proximo() == 0xFFFFFFFFu);       // conectada y sin nada pendiente: no hay que despertarse
}

static void test_reintenta_cada_vez_mas_espaciado_y_no_se_rinde(void)
{
    static const uint32_t ESPERAS[] = {1000, 2000, 5000, 10000, 20000, 30000, 30000, 30000};
    empezar();
    ev(RED_EV_ARRANQUE, "", 0);
    for (int i = 0; i < 8; i++) {
        ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SIN_RED);
        OK(proximo() == ESPERAS[i]);
        limpiar();
        pasan(ESPERAS[i] - 1);
        OK(fue(""));
        pasan(1);
        OK(fue("configurar(Casa,clave1234);conectar;"));
    }
}

static void test_intento_sin_respuesta_se_corta(void)
{
    empezar();
    ev(RED_EV_ARRANQUE, "", 0);
    limpiar();
    OK(proximo() == RED_PLAZO_INTENTO_MS);
    pasan(RED_PLAZO_INTENTO_MS);
    OK(fue("desconectar;"));
    OK(proximo() == 1000);
    limpiar();
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALIDA_PROPIA);   // la que provocó ese corte: no cuenta
    OK(proximo() == 1000);
}

static void test_si_se_cae_vuelve_a_conectar(void)
{
    conectada();
    ev(RED_EV_CAIDA, "Casa", 200);
    OK(vista("Casa") == RED_VISTA_SIN_CONEXION);
    OK(proximo() == 1000);
    pasan(1000);
    OK(fue("configurar(Casa,clave1234);conectar;"));
    ev(RED_EV_CON_IP, "Casa", 0);
    OK(vista("Casa") == RED_VISTA_CONECTADA);
}

static void test_red_nueva_que_anda_se_guarda(void)
{
    conectada();
    pedir("Tambo", "otra-clave");
    OK(fue("desconectar;"));
    OK(vista("Tambo") == RED_VISTA_PROBANDO);
    limpiar();
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALIDA_PROPIA);
    OK(fue("configurar(Tambo,otra-clave);conectar;"));
    ev(RED_EV_ASOCIADA, "Tambo", 0);
    limpiar();
    ev(RED_EV_CON_IP, "Tambo", 0);
    OK(fue("guardar(Tambo,otra-clave);resultado(1);"));
    OK(strstr(texto_resultado, "«Tambo»"));
    OK(vista("Tambo") == RED_VISTA_CONECTADA);
    limpiar();
    ev(RED_EV_CAIDA, "Tambo", 200);     // desde ahora la guardada es la nueva
    pasan(1000);
    OK(fue("configurar(Tambo,otra-clave);conectar;"));
}

static void test_clave_mala_vuelve_a_la_anterior(void)
{
    probando("Tambo", "clave-mala");
    ev(RED_EV_CAIDA, "Tambo", RED_MOTIVO_SALUDO_4_VIAS);
    OK(fue("conectar;"));
    ev(RED_EV_CAIDA, "Tambo", RED_MOTIVO_SALUDO_4_VIAS);
    OK(fue("conectar;conectar;"));
    OK(vista("Tambo") == RED_VISTA_PROBANDO);
    limpiar();
    ev(RED_EV_CAIDA, "Tambo", RED_MOTIVO_SALUDO_4_VIAS);   // tercer intento: se acabó
    OK(fue("resultado(0);desconectar;"));
    OK(strstr(texto_resultado, "clave") && strstr(texto_resultado, "«Casa»"));
    OK(vista("Casa") == RED_VISTA_SIN_CONEXION);
    limpiar();
    pasan(RED_PLAZO_SOLTAR_MS);
    OK(fue("configurar(Casa,clave1234);conectar;"));
    ev(RED_EV_CON_IP, "Casa", 0);
    OK(vista("Casa") == RED_VISTA_CONECTADA);
    OK(!hay("guardar"));
}

static void test_un_motivo_vago_no_tapa_la_clave(void)
{
    probando("Tambo", "clave-mala");
    ev(RED_EV_CAIDA, "Tambo", RED_MOTIVO_SALUDO_4_VIAS);
    ev(RED_EV_CAIDA, "Tambo", RED_MOTIVO_CONEXION);
    ev(RED_EV_CAIDA, "Tambo", RED_MOTIVO_CONEXION);
    OK(hay("resultado(0);"));
    OK(strstr(texto_resultado, "clave de «Tambo» no es correcta"));
    char t[RED_TEXTO_MAX];
    red_texto_motivo(RED_MOTIVO_CONEXION, "Casa", t, sizeof(t));
    OK(strstr(t, "no aceptó") && strstr(t, "clave"));
    red_texto_motivo(RED_MOTIVO_ASOCIACION, "Casa", t, sizeof(t));
    OK(strstr(t, "no aceptó"));
}

static void test_red_que_no_contesta(void)
{
    probando("Tambo", "otra-clave");
    pasan(RED_PLAZO_PRUEBA_MS - 1);
    OK(fue(""));
    pasan(1);
    OK(fue("resultado(0);desconectar;"));
    OK(strstr(texto_resultado, "no respondió") && strstr(texto_resultado, "«Casa»"));
    OK(!hay("guardar"));
}

static void test_sin_direccion_lo_dice(void)
{
    probando("Tambo", "otra-clave");
    ev(RED_EV_ASOCIADA, "Tambo", 0);
    pasan(RED_PLAZO_PRUEBA_MS);
    OK(hay("resultado(0);"));
    OK(strstr(texto_resultado, "dirección"));
}

static void test_direccion_vieja_no_da_por_buena_la_nueva(void)
{
    // Estando conectando a la guardada, se pide otra y la guardada alcanza a conectar antes de cortarse.
    empezar();
    ev(RED_EV_ARRANQUE, "", 0);
    pedir("Tambo", "otra-clave");
    limpiar();
    ev(RED_EV_CON_IP, "Casa", 0);
    OK(fue(""));
    ev(RED_EV_CON_IP, "", 0);           // ni siquiera sin nombre, mientras se suelta la anterior
    OK(fue(""));
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALIDA_PROPIA);
    OK(fue("configurar(Tambo,otra-clave);conectar;"));      // la prueba sigue su camino
    limpiar();
    ev(RED_EV_CON_IP, "Casa", 0);       // ya probando: una dirección de otra red tampoco
    OK(fue(""));
    OK(vista("Tambo") == RED_VISTA_PROBANDO);
}

static void test_cambiar_solo_la_clave_de_la_misma_red(void)
{
    probando("Casa", "clave-nueva-1");
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALIDA_PROPIA);    // un aviso atrasado del corte: no cuenta como intento
    OK(fue(""));
    ev(RED_EV_CON_IP, "Casa", 0);
    OK(fue("guardar(Casa,clave-nueva-1);resultado(1);"));
}

static void test_aviso_atrasado_de_la_red_anterior_no_cuenta(void)
{
    probando("Tambo", "otra-clave");
    for (int i = 0; i < 5; i++) {
        ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALUDO_4_VIAS);
    }
    OK(fue(""));
    OK(vista("Tambo") == RED_VISTA_PROBANDO);
}

static void test_pedidos_mientras_se_prueba(void)
{
    probando("Tambo", "otra-clave");
    pedir("Vecino", "clave-vecino");
    OK(fue("resultado(0);"));
    limpiar();
    ev(RED_EV_PEDIR_BUSCAR, "", 0);
    OK(fue("busqueda(0);"));
    OK(vista("Tambo") == RED_VISTA_PROBANDO);
}

static void test_pedido_invalido_no_corta_nada(void)
{
    conectada();
    pedir("Tambo", "123");
    OK(fue("resultado(0);"));
    OK(strstr(texto_resultado, "8"));
    OK(vista("Casa") == RED_VISTA_CONECTADA);
}

static void test_pedir_red_estando_sin_conexion(void)
{
    empezar();
    ev(RED_EV_ARRANQUE, "", 0);
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SIN_RED);
    limpiar();
    pedir("Tambo", "otra-clave");
    OK(fue("desconectar;"));
    pasan(RED_PLAZO_SOLTAR_MS);          // no había nada que cortar: no llega aviso
    OK(fue("desconectar;configurar(Tambo,otra-clave);conectar;"));
}

static void test_si_no_se_puede_configurar_vuelve(void)
{
    conectada();
    pedir("Tambo", "otra-clave");
    falla_configurar = true;
    limpiar();
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALIDA_PROPIA);
    OK(hay("resultado(0);"));
    OK(!hay("guardar"));
    falla_configurar = false;
    limpiar();
    pasan(RED_PLAZO_SOLTAR_MS);
    OK(fue("configurar(Casa,clave1234);conectar;"));
}

static void test_si_no_se_puede_guardar_avisa(void)
{
    probando("Tambo", "otra-clave");
    falla_guardar = true;
    ev(RED_EV_CON_IP, "Tambo", 0);
    OK(hay("resultado(1);"));
    OK(strstr(texto_resultado, "no se pudo guardar"));
}

static void test_buscar_conectada(void)
{
    conectada();
    ev(RED_EV_PEDIR_BUSCAR, "", 0);
    OK(fue("buscar;"));
    ev(RED_EV_BUSQUEDA_LISTA, "", 0);
    OK(fue("buscar;busqueda(1);"));
    OK(vista("Casa") == RED_VISTA_CONECTADA);
    limpiar();
    ev(RED_EV_BUSQUEDA_LISTA, "", 0);    // un aviso que sobra
    OK(fue(""));
}

static void test_buscar_mientras_conecta(void)
{
    empezar();
    ev(RED_EV_ARRANQUE, "", 0);
    limpiar();
    ev(RED_EV_PEDIR_BUSCAR, "", 0);
    OK(fue("desconectar;"));
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALIDA_PROPIA);
    pasan(RED_ESPERA_BUSCAR_MS);
    OK(fue("desconectar;buscar;"));
    limpiar();
    pasan(10000);                        // mientras busca no reintenta
    OK(fue(""));
    ev(RED_EV_BUSQUEDA_LISTA, "", 0);
    OK(fue("busqueda(1);"));
    limpiar();
    pasan(500);
    OK(fue("configurar(Casa,clave1234);conectar;"));
}

static void test_busqueda_que_no_arranca(void)
{
    conectada();
    falla_buscar = true;
    ev(RED_EV_PEDIR_BUSCAR, "", 0);
    for (int i = 0; i < 20 && !hay("busqueda"); i++) {
        pasan(1000);
    }
    OK(hay("busqueda(0);"));
    OK(vista("Casa") == RED_VISTA_CONECTADA);
    OK(proximo() == 0xFFFFFFFFu);
    falla_buscar = false;
    limpiar();
    ev(RED_EV_PEDIR_BUSCAR, "", 0);      // se puede volver a pedir
    OK(fue("buscar;"));
}

static void test_busqueda_que_no_termina(void)
{
    conectada();
    ev(RED_EV_PEDIR_BUSCAR, "", 0);
    pasan(RED_PLAZO_BUSQUEDA_MS);
    OK(fue("buscar;busqueda(0);"));
}

static void test_caida_durante_la_busqueda(void)
{
    conectada();
    ev(RED_EV_PEDIR_BUSCAR, "", 0);
    ev(RED_EV_CAIDA, "Casa", 200);
    limpiar();
    pasan(5000);
    OK(fue(""));
    ev(RED_EV_BUSQUEDA_LISTA, "", 0);
    pasan(500);
    OK(hay("busqueda(1);configurar(Casa,clave1234);conectar;"));
}

static void test_pedir_red_durante_la_busqueda(void)
{
    conectada();
    ev(RED_EV_PEDIR_BUSCAR, "", 0);
    limpiar();
    pedir("Tambo", "otra-clave");
    OK(fue("resultado(0);"));
    OK(vista("Casa") == RED_VISTA_CONECTADA);
}

// LactIA no contesta aunque el WiFi dice estar conectado: se corta y se vuelve a conectar con la guardada.
static void test_recuperar_corta_y_vuelve_a_conectar(void)
{
    conectada();
    ev(RED_EV_RECUPERAR, "", 0);
    OK(fue("desconectar;"));
    OK(vista("Casa") == RED_VISTA_SIN_CONEXION);
    limpiar();
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SALIDA_PROPIA);
    OK(fue("configurar(Casa,clave1234);conectar;"));
    ev(RED_EV_CON_IP, "Casa", 0);
    OK(vista("Casa") == RED_VISTA_CONECTADA);
}

static void test_recuperar_aunque_no_llegue_el_aviso_del_corte(void)
{
    conectada();
    ev(RED_EV_RECUPERAR, "", 0);
    limpiar();
    pasan(RED_PLAZO_SOLTAR_MS - 1);
    OK(fue(""));
    pasan(1);
    OK(fue("configurar(Casa,clave1234);conectar;"));
}

static void test_recuperar_solo_estando_conectada_y_sin_nada_en_curso(void)
{
    empezar();
    ev(RED_EV_ARRANQUE, "", 0);             // conectando
    limpiar();
    ev(RED_EV_RECUPERAR, "", 0);
    OK(fue(""));

    conectada();
    ev(RED_EV_CAIDA, "Casa", 200);          // ya está reintentando sola
    limpiar();
    ev(RED_EV_RECUPERAR, "", 0);
    OK(fue(""));

    probando("Tambo", "otra-clave");
    ev(RED_EV_RECUPERAR, "", 0);
    OK(fue(""));
    OK(vista("Tambo") == RED_VISTA_PROBANDO);

    conectada();
    ev(RED_EV_PEDIR_BUSCAR, "", 0);
    limpiar();
    ev(RED_EV_RECUPERAR, "", 0);
    OK(fue(""));
    OK(vista("Casa") == RED_VISTA_CONECTADA);
}

static void test_reloj_que_da_la_vuelta(void)
{
    empezar_en(0xFFFFFFFFu - 500);
    ev(RED_EV_ARRANQUE, "", 0);
    ev(RED_EV_CAIDA, "Casa", RED_MOTIVO_SIN_RED);
    limpiar();
    OK(proximo() == 1000);
    pasan(999);
    OK(fue(""));
    pasan(1);
    OK(fue("configurar(Casa,clave1234);conectar;"));
}

int main(void)
{
    test_validar();
    test_ordenar();
    test_motivos();
    test_arranque_conecta_con_la_guardada();
    test_reintenta_cada_vez_mas_espaciado_y_no_se_rinde();
    test_intento_sin_respuesta_se_corta();
    test_si_se_cae_vuelve_a_conectar();
    test_red_nueva_que_anda_se_guarda();
    test_clave_mala_vuelve_a_la_anterior();
    test_un_motivo_vago_no_tapa_la_clave();
    test_red_que_no_contesta();
    test_sin_direccion_lo_dice();
    test_direccion_vieja_no_da_por_buena_la_nueva();
    test_cambiar_solo_la_clave_de_la_misma_red();
    test_aviso_atrasado_de_la_red_anterior_no_cuenta();
    test_pedidos_mientras_se_prueba();
    test_pedido_invalido_no_corta_nada();
    test_pedir_red_estando_sin_conexion();
    test_si_no_se_puede_configurar_vuelve();
    test_si_no_se_puede_guardar_avisa();
    test_buscar_conectada();
    test_buscar_mientras_conecta();
    test_busqueda_que_no_arranca();
    test_busqueda_que_no_termina();
    test_caida_durante_la_busqueda();
    test_pedir_red_durante_la_busqueda();
    test_recuperar_corta_y_vuelve_a_conectar();
    test_recuperar_aunque_no_llegue_el_aviso_del_corte();
    test_recuperar_solo_estando_conectada_y_sin_nada_en_curso();
    test_reloj_que_da_la_vuelta();
    printf("%d comprobaciones, %d fallas\n", total, fallas);
    return fallas ? 1 : 0;
}
