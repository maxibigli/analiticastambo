// Pruebas de main/vigia_logica.c en la PC.
// Correr (PowerShell):  .\pruebas\probar_vigia.ps1
#include <stdio.h>
#include "../main/vigia_logica.h"

static int total = 0, fallas = 0;

#define OK(cond) do { total++; if (!(cond)) { fallas++; printf("FALLA %s:%d: %s\n", __func__, __LINE__, #cond); } } while (0)

#define MIN (60u * 1000u)
#define ULTIMA (100u * MIN)      // cuándo contestó LactIA por última vez

static vigia_accion_t decidir(vigia_situacion_t s) { return vigia_decidir(&s); }

// Venía andando, hace `sin` milisegundos que LactIA no contesta y nadie toca la pantalla.
static vigia_situacion_t andaba(uint32_t sin)
{
    vigia_situacion_t s = {.ahora_ms = ULTIMA + sin, .respondio = true, .ultima_respuesta_ms = ULTIMA,
                           .ms_sin_toques = VIGIA_QUIETA_MS};
    return s;
}

static void contestando_no_hace_nada(void)
{
    OK(decidir(andaba(0)) == VIGIA_NADA);
    OK(decidir(andaba(VIGIA_RECONECTAR_MS - 1)) == VIGIA_NADA);
}

static void sin_respuesta_vuelve_a_conectar_cada_tanto(void)
{
    OK(decidir(andaba(VIGIA_RECONECTAR_MS)) == VIGIA_RECONECTAR);

    vigia_situacion_t s = andaba(VIGIA_RECONECTAR_MS + 10000);
    s.reconecto = true;
    s.ultima_reconexion_ms = ULTIMA + VIGIA_RECONECTAR_MS;
    OK(decidir(s) == VIGIA_NADA);                       // recién lo probó: le da tiempo

    s = andaba(2 * VIGIA_RECONECTAR_MS);
    s.reconecto = true;
    s.ultima_reconexion_ms = ULTIMA + VIGIA_RECONECTAR_MS;
    OK(decidir(s) == VIGIA_RECONECTAR);
}

static void si_sigue_sin_respuesta_reinicia(void)
{
    vigia_situacion_t s = andaba(VIGIA_REINICIAR_MS - 1);
    s.reconecto = true;
    s.ultima_reconexion_ms = s.ahora_ms - 1000;
    OK(decidir(s) == VIGIA_NADA);
    s = andaba(VIGIA_REINICIAR_MS);
    s.reconecto = true;
    s.ultima_reconexion_ms = s.ahora_ms - 1000;         // aunque haya vuelto a conectar recién
    OK(decidir(s) == VIGIA_REINICIAR);
}

// Si desde que arrancó nunca contestó (servidor apagado o dirección mal puesta), reiniciar sería un cuento de nunca acabar.
static void si_nunca_contesto_no_reinicia(void)
{
    vigia_situacion_t s = {.ahora_ms = VIGIA_RECONECTAR_MS - 1, .ms_sin_toques = VIGIA_QUIETA_MS};
    OK(decidir(s) == VIGIA_NADA);
    s.ahora_ms = VIGIA_RECONECTAR_MS;
    OK(decidir(s) == VIGIA_RECONECTAR);
    s.ahora_ms = 24u * 60u * MIN;
    s.reconecto = true;
    s.ultima_reconexion_ms = s.ahora_ms - VIGIA_RECONECTAR_MS;
    OK(decidir(s) == VIGIA_RECONECTAR);
}

// Un reinicio con el programa en prueba lo haría volver atrás: de eso se encarga la guardia.
static void en_prueba_no_reinicia(void)
{
    vigia_situacion_t s = andaba(VIGIA_REINICIAR_MS);
    s.en_prueba = true;
    OK(decidir(s) == VIGIA_RECONECTAR);
}

static void instalando_no_toca_nada(void)
{
    vigia_situacion_t s = andaba(VIGIA_REINICIAR_MS);
    s.instalando = true;
    OK(decidir(s) == VIGIA_NADA);
}

static void con_alguien_usandola_no_toca_nada(void)
{
    vigia_situacion_t s = andaba(VIGIA_REINICIAR_MS);
    s.ms_sin_toques = VIGIA_QUIETA_MS - 1;
    OK(decidir(s) == VIGIA_NADA);
    s.ms_sin_toques = VIGIA_QUIETA_MS;
    OK(decidir(s) == VIGIA_REINICIAR);
}

static void el_reloj_que_da_la_vuelta(void)
{
    vigia_situacion_t s = {.respondio = true, .ultima_respuesta_ms = 0xFFFFFFFFu - 1000,
                           .ahora_ms = VIGIA_REINICIAR_MS - 1001, .ms_sin_toques = VIGIA_QUIETA_MS};
    OK(decidir(s) == VIGIA_REINICIAR);                  // pasaron justo VIGIA_REINICIAR_MS
    s.ahora_ms -= 1;
    OK(decidir(s) == VIGIA_RECONECTAR);
}

static void los_plazos_tienen_sentido(void)
{
    OK(VIGIA_RECONECTAR_MS >= 3 * MIN);                 // varias consultas perdidas, no una sola
    OK(VIGIA_REINICIAR_MS > 2 * VIGIA_RECONECTAR_MS);   // primero prueba reconectar más de una vez
}

int main(void)
{
    contestando_no_hace_nada();
    sin_respuesta_vuelve_a_conectar_cada_tanto();
    si_sigue_sin_respuesta_reinicia();
    si_nunca_contesto_no_reinicia();
    en_prueba_no_reinicia();
    instalando_no_toca_nada();
    con_alguien_usandola_no_toca_nada();
    el_reloj_que_da_la_vuelta();
    los_plazos_tienen_sentido();
    printf("%d comprobaciones, %d fallas\n", total, fallas);
    return fallas ? 1 : 0;
}
