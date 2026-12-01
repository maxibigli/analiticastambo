#include "vigia_logica.h"

vigia_accion_t vigia_decidir(const vigia_situacion_t *s)
{
    if (s->instalando || s->ms_sin_toques < VIGIA_QUIETA_MS) {
        return VIGIA_NADA;
    }
    // Las restas aguantan que el reloj dé la vuelta.
    uint32_t sin_respuesta = s->ahora_ms - (s->respondio ? s->ultima_respuesta_ms : 0);
    if (sin_respuesta < VIGIA_RECONECTAR_MS) {
        return VIGIA_NADA;
    }
    // Se reinicia solo si desde que arrancó había contestado: con el servidor apagado o la dirección mal puesta, reiniciar
    // no arregla nada y sería un reinicio sin fin.
    if (s->respondio && !s->en_prueba && sin_respuesta >= VIGIA_REINICIAR_MS) {
        return VIGIA_REINICIAR;
    }
    if (!s->reconecto || s->ahora_ms - s->ultima_reconexion_ms >= VIGIA_RECONECTAR_MS) {
        return VIGIA_RECONECTAR;
    }
    return VIGIA_NADA;
}
