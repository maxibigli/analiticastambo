// Ver red_logica.h. Reglas:
//   * La red guardada se reintenta siempre, cada vez más espaciado (hasta cada 30 s): si el router se reinicia, la pantalla vuelve sola.
//   * Una red nueva se guarda recién cuando da dirección. Si falla, se vuelve a la anterior.
//   * Antes de cambiar de red se corta la actual y se espera su aviso, para no confundir una dirección vieja con la de la nueva.
//   * Mientras se buscan redes no se intenta conectar (el WiFi no puede las dos cosas a la vez).
//   * Si el vigía avisa que LactIA no contesta estando conectada (el WiFi a veces queda trabado sin avisar), se corta y se
//     vuelve a conectar (ver vigia_logica.h).
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "red_logica.h"

#define INTENTOS_BUSCAR 5
#define REINTENTO_BUSCAR_MS 1000
#define REANUDAR_TRAS_BUSCAR_MS 500

static const uint32_t ESPERAS_MS[] = {1000, 2000, 5000, 10000, 20000, 30000};
#define NUM_ESPERAS (sizeof(ESPERAS_MS) / sizeof(ESPERAS_MS[0]))

// --- Funciones sueltas --------------------------------------------------------

const char *red_validar(const char *ssid, const char *clave)
{
    size_t ls = strlen(ssid), lc = strlen(clave);
    if (ls == 0) {
        return "Escribí el nombre de la red o elegila en «Buscar redes».";
    }
    if (ls > RED_SSID_MAX) {
        return "El nombre de la red es demasiado largo.";
    }
    if (lc > 0 && lc < 8) {
        return "La clave tiene que tener al menos 8 caracteres (dejala vacía si la red es abierta).";
    }
    if (lc == RED_CLAVE_MAX) {
        // 64 caracteres solo vale como clave ya calculada: todo hexadecimal.
        if (strspn(clave, "0123456789abcdefABCDEF") != lc) {
            return "La clave es demasiado larga.";
        }
    } else if (lc > RED_CLAVE_MAX - 1) {
        return "La clave es demasiado larga.";
    }
    return NULL;
}

static int por_senal(const void *a, const void *b)
{
    const red_hallada_t *x = a, *y = b;
    return (int)y->rssi - (int)x->rssi;
}

int red_ordenar_halladas(red_hallada_t *v, int n)
{
    int quedan = 0;
    for (int i = 0; i < n; i++) {
        if (v[i].ssid[0] == '\0') {
            continue;
        }
        int j = 0;
        while (j < quedan && strcmp(v[j].ssid, v[i].ssid) != 0) {
            j++;
        }
        if (j == quedan) {
            v[quedan++] = v[i];
        } else if (v[i].rssi > v[j].rssi) {
            v[j] = v[i];
        }
    }
    if (quedan > 1) {
        qsort(v, (size_t)quedan, sizeof(v[0]), por_senal);
    }
    return quedan;
}

const char *red_texto_senal(int rssi)
{
    if (rssi >= -60) {
        return "señal buena";
    }
    return rssi >= -72 ? "señal media" : "señal débil";
}

void red_texto_motivo(int motivo, const char *ssid, char *destino, size_t n)
{
    switch (motivo) {
    case RED_MOTIVO_SIN_RED:
    case RED_MOTIVO_UMBRAL_SENAL:
        snprintf(destino, n, "No se encontró la red «%s». Revisá el nombre y que esté al alcance.", ssid);
        break;
    case RED_MOTIVO_SEGURIDAD:
    case RED_MOTIVO_UMBRAL_SEGURIDAD:
        snprintf(destino, n, "La red «%s» usa una seguridad que la pantalla no acepta (hace falta WPA2 o WPA3).", ssid);
        break;
    case RED_MOTIVO_AUTH_VENCIDA:
    case RED_MOTIVO_MIC:
    case RED_MOTIVO_SALUDO_4_VIAS:
    case RED_MOTIVO_AUTH_FALLO:
    case RED_MOTIVO_SALUDO_VENCIDO:
        snprintf(destino, n, "La clave de «%s» no es correcta, o la red no respondió.", ssid);
        break;
    case RED_MOTIVO_ASOCIACION:
    case RED_MOTIVO_CONEXION:
        snprintf(destino, n, "La red «%s» no aceptó la conexión. Probá de nuevo y revisá la clave.", ssid);
        break;
    default:
        snprintf(destino, n, "No se pudo conectar a «%s» (motivo %d).", ssid, motivo);
        break;
    }
}

// Cuánto dice un motivo sobre lo que salió mal: si un intento acusó la clave, un motivo vago en el siguiente no lo tapa.
static int peso_motivo(int motivo)
{
    switch (motivo) {
    case RED_MOTIVO_SEGURIDAD:
    case RED_MOTIVO_UMBRAL_SEGURIDAD:
        return 3;
    case RED_MOTIVO_AUTH_VENCIDA:
    case RED_MOTIVO_MIC:
    case RED_MOTIVO_SALUDO_4_VIAS:
    case RED_MOTIVO_AUTH_FALLO:
    case RED_MOTIVO_SALUDO_VENCIDO:
        return 2;
    case RED_MOTIVO_SIN_RED:
    case RED_MOTIVO_UMBRAL_SENAL:
        return 1;
    default:
        return 0;
    }
}

// --- La máquina ---------------------------------------------------------------

static bool llego(uint32_t ahora, uint32_t momento)
{
    return (int32_t)(ahora - momento) >= 0;     // aguanta que el reloj dé la vuelta
}

static void poner_limite(red_maquina_t *m, uint32_t ahora, uint32_t en_ms)
{
    m->hay_limite = true;
    m->limite = ahora + en_ms;
}

static void cambio(red_maquina_t *m)
{
    m->mando->cambio(m->ctx);
}

static const red_credencial_t *objetivo(const red_maquina_t *m)
{
    return m->probando ? &m->prueba : &m->actual;
}

// ¿El aviso habla de la red `c`? Sin nombre se da por bueno.
static bool es_de(const red_evento_t *ev, const red_credencial_t *c)
{
    return ev->ssid[0] == '\0' || strcmp(ev->ssid, c->ssid) == 0;
}

static void esperar_para_reintentar(red_maquina_t *m, uint32_t ahora)
{
    if (m->fallos < 1000) {
        m->fallos++;
    }
    size_t i = (size_t)(m->fallos - 1);
    m->fase = RED_ESPERANDO;
    m->asociada = false;
    if (m->buscando) {
        m->hay_limite = false;   // se reanuda al terminar la búsqueda
    } else {
        poner_limite(m, ahora, ESPERAS_MS[i < NUM_ESPERAS ? i : NUM_ESPERAS - 1]);
    }
}

static void intentar_guardada(red_maquina_t *m, uint32_t ahora)
{
    m->asociada = false;
    if (!m->mando->configurar(m->ctx, &m->actual)) {
        esperar_para_reintentar(m, ahora);
    } else {
        m->mando->conectar(m->ctx);
        m->fase = RED_CONECTANDO;
        poner_limite(m, ahora, RED_PLAZO_INTENTO_MS);
    }
    cambio(m);
}

// Corta lo que haya; al llegar el aviso (o al vencer el plazo) se sigue con aplicar_siguiente.
static void soltar(red_maquina_t *m, uint32_t ahora)
{
    m->mando->desconectar(m->ctx);
    m->fase = RED_SOLTANDO;
    m->asociada = false;
    poner_limite(m, ahora, RED_PLAZO_SOLTAR_MS);
}

static void prueba_fallida(red_maquina_t *m, uint32_t ahora, const char *motivo)
{
    char texto[RED_TEXTO_MAX];
    snprintf(texto, sizeof(texto), "%s La pantalla sigue con «%s».", motivo, m->actual.ssid);
    m->probando = false;
    m->fallos = 0;
    m->mando->resultado(m->ctx, false, texto);
    soltar(m, ahora);
    cambio(m);
}

static void aplicar_siguiente(red_maquina_t *m, uint32_t ahora)
{
    if (!m->probando) {
        intentar_guardada(m, ahora);
        return;
    }
    if (!m->mando->configurar(m->ctx, &m->prueba)) {
        prueba_fallida(m, ahora, "No se pudo aplicar la configuración de esa red.");
        return;
    }
    m->mando->conectar(m->ctx);
    m->fase = RED_PROBANDO;
    m->intentos = 0;
    m->ultimo_motivo = 0;
    poner_limite(m, ahora, RED_PLAZO_PRUEBA_MS);
    cambio(m);
}

static void terminar_busqueda(red_maquina_t *m, uint32_t ahora, bool ok)
{
    m->buscando = false;
    m->busqueda_sin_arrancar = false;
    if (m->fase == RED_ESPERANDO) {
        poner_limite(m, ahora, REANUDAR_TRAS_BUSCAR_MS);
    }
    m->mando->busqueda(m->ctx, ok);
}

static void arrancar_busqueda(red_maquina_t *m, uint32_t ahora)
{
    if (m->mando->buscar(m->ctx)) {
        m->busqueda_sin_arrancar = false;
    } else if (++m->intentos_busqueda >= INTENTOS_BUSCAR) {
        terminar_busqueda(m, ahora, false);
    } else {
        m->busqueda_sin_arrancar = true;
        m->arranque_busqueda = ahora + REINTENTO_BUSCAR_MS;
    }
}

static void pedir_busqueda(red_maquina_t *m, uint32_t ahora)
{
    if (m->probando) {
        m->mando->busqueda(m->ctx, false);
        return;
    }
    if (m->buscando) {
        return;
    }
    m->buscando = true;
    m->intentos_busqueda = 0;
    m->busqueda_sin_arrancar = false;
    m->limite_busqueda = ahora + RED_PLAZO_BUSQUEDA_MS;
    if (m->fase == RED_CONECTANDO || m->fase == RED_SOLTANDO) {
        // Hay un intento en curso: se corta y se busca un momento después.
        if (m->fase == RED_CONECTANDO) {
            m->mando->desconectar(m->ctx);
        }
        m->fase = RED_ESPERANDO;
        m->hay_limite = false;
        m->busqueda_sin_arrancar = true;
        m->arranque_busqueda = ahora + RED_ESPERA_BUSCAR_MS;
        cambio(m);
        return;
    }
    if (m->fase == RED_ESPERANDO) {
        m->hay_limite = false;
    }
    arrancar_busqueda(m, ahora);
}

static void pedir_red(red_maquina_t *m, const red_credencial_t *nueva, uint32_t ahora)
{
    if (m->probando) {
        m->mando->resultado(m->ctx, false, "Esperá a que termine la prueba en curso.");
        return;
    }
    if (m->buscando) {
        m->mando->resultado(m->ctx, false, "Esperá a que termine la búsqueda de redes.");
        return;
    }
    const char *error = red_validar(nueva->ssid, nueva->clave);
    if (error) {
        m->mando->resultado(m->ctx, false, error);
        return;
    }
    m->prueba = *nueva;
    m->probando = true;
    soltar(m, ahora);
    cambio(m);
}

static void con_ip(red_maquina_t *m, const red_evento_t *ev)
{
    if (m->fase == RED_SOLTANDO) {
        return;
    }
    if (m->fase == RED_PROBANDO) {
        if (!es_de(ev, &m->prueba)) {
            return;
        }
        bool guardada = m->mando->guardar(m->ctx, &m->prueba);
        m->actual = m->prueba;
        m->probando = false;
        m->fase = RED_CONECTADA;
        m->fallos = 0;
        m->hay_limite = false;
        char texto[RED_TEXTO_MAX];
        snprintf(texto, sizeof(texto),
                 guardada ? "La pantalla quedó conectada a «%s» y la guardó."
                          : "Conectada a «%s», pero no se pudo guardar: al reiniciar vuelve la red anterior.",
                 m->actual.ssid);
        m->mando->resultado(m->ctx, true, texto);
        cambio(m);
        return;
    }
    if (!es_de(ev, &m->actual)) {
        return;
    }
    m->fase = RED_CONECTADA;
    m->fallos = 0;
    m->hay_limite = false;
    cambio(m);
}

static void caida(red_maquina_t *m, const red_evento_t *ev, uint32_t ahora)
{
    if (m->fase == RED_SOLTANDO) {      // lo que se estaba soltando terminó de cortarse
        aplicar_siguiente(m, ahora);
        return;
    }
    if (m->fase == RED_ESPERANDO || !es_de(ev, objetivo(m))) {
        return;
    }
    switch (m->fase) {
    case RED_CONECTADA:
        m->fallos = 0;
        m->fase = RED_ESPERANDO;
        m->asociada = false;
        if (m->buscando) {
            m->hay_limite = false;
        } else {
            poner_limite(m, ahora, ESPERAS_MS[0]);
        }
        cambio(m);
        break;
    case RED_CONECTANDO:
        if (ev->motivo != RED_MOTIVO_SALIDA_PROPIA) {
            esperar_para_reintentar(m, ahora);
            cambio(m);
        }
        break;
    case RED_PROBANDO:
        if (ev->motivo == RED_MOTIVO_SALIDA_PROPIA) {
            break;
        }
        if (peso_motivo(ev->motivo) >= peso_motivo(m->ultimo_motivo)) {
            m->ultimo_motivo = ev->motivo;
        }
        m->asociada = false;
        if (++m->intentos < RED_INTENTOS_PRUEBA) {
            m->mando->conectar(m->ctx);
        } else {
            char motivo[RED_TEXTO_MAX];
            red_texto_motivo(m->ultimo_motivo, m->prueba.ssid, motivo, sizeof(motivo));
            prueba_fallida(m, ahora, motivo);
        }
        break;
    default:
        break;
    }
}

static void vencio_la_conexion(red_maquina_t *m, uint32_t ahora)
{
    m->hay_limite = false;
    switch (m->fase) {
    case RED_ESPERANDO:
        intentar_guardada(m, ahora);
        break;
    case RED_CONECTANDO:
        m->mando->desconectar(m->ctx);
        esperar_para_reintentar(m, ahora);
        cambio(m);
        break;
    case RED_SOLTANDO:
        aplicar_siguiente(m, ahora);
        break;
    case RED_PROBANDO: {
        char motivo[RED_TEXTO_MAX];
        if (m->asociada) {
            snprintf(motivo, sizeof(motivo), "La red «%s» no le dio una dirección a la pantalla.", m->prueba.ssid);
        } else if (m->ultimo_motivo) {
            red_texto_motivo(m->ultimo_motivo, m->prueba.ssid, motivo, sizeof(motivo));
        } else {
            snprintf(motivo, sizeof(motivo), "La red «%s» no respondió a tiempo.", m->prueba.ssid);
        }
        prueba_fallida(m, ahora, motivo);
        break;
    }
    default:
        break;
    }
}

static void reloj(red_maquina_t *m, uint32_t ahora)
{
    if (m->buscando) {
        if (llego(ahora, m->limite_busqueda)) {
            terminar_busqueda(m, ahora, false);
        } else if (m->busqueda_sin_arrancar && llego(ahora, m->arranque_busqueda)) {
            arrancar_busqueda(m, ahora);
        }
    }
    if (m->hay_limite && llego(ahora, m->limite)) {
        vencio_la_conexion(m, ahora);
    }
}

void red_logica_iniciar(red_maquina_t *m, const red_mando_t *mando, void *ctx, const red_credencial_t *guardada)
{
    memset(m, 0, sizeof(*m));
    m->mando = mando;
    m->ctx = ctx;
    m->actual = *guardada;
    m->fase = RED_ESPERANDO;   // hasta que el WiFi avise que arrancó
}

void red_logica_evento(red_maquina_t *m, const red_evento_t *ev, uint32_t ahora)
{
    switch (ev->tipo) {
    case RED_EV_ARRANQUE:
        if (m->fase == RED_ESPERANDO && !m->buscando) {
            intentar_guardada(m, ahora);
        }
        break;
    case RED_EV_ASOCIADA:
        if ((m->fase == RED_PROBANDO || m->fase == RED_CONECTANDO) && es_de(ev, objetivo(m))) {
            m->asociada = true;
        }
        break;
    case RED_EV_CON_IP:
        con_ip(m, ev);
        break;
    case RED_EV_CAIDA:
        caida(m, ev, ahora);
        break;
    case RED_EV_RELOJ:
        reloj(m, ahora);
        break;
    case RED_EV_PEDIR_RED:
        pedir_red(m, &ev->nueva, ahora);
        break;
    case RED_EV_PEDIR_BUSCAR:
        pedir_busqueda(m, ahora);
        break;
    case RED_EV_BUSQUEDA_LISTA:
        if (m->buscando && !m->busqueda_sin_arrancar) {
            terminar_busqueda(m, ahora, true);
        }
        break;
    case RED_EV_RECUPERAR:
        // Si no está conectada ya está reintentando sola; probando o buscando, no se interrumpe.
        if (m->fase == RED_CONECTADA && !m->probando && !m->buscando) {
            m->fallos = 0;
            soltar(m, ahora);
            cambio(m);
        }
        break;
    }
}

static void tomar_el_menor(uint32_t ahora, uint32_t momento, bool *hay, uint32_t *faltan)
{
    uint32_t f = llego(ahora, momento) ? 0 : momento - ahora;
    if (!*hay || f < *faltan) {
        *hay = true;
        *faltan = f;
    }
}

bool red_logica_proximo(const red_maquina_t *m, uint32_t ahora, uint32_t *faltan_ms)
{
    bool hay = false;
    if (m->hay_limite) {
        tomar_el_menor(ahora, m->limite, &hay, faltan_ms);
    }
    if (m->buscando) {
        tomar_el_menor(ahora, m->limite_busqueda, &hay, faltan_ms);
        if (m->busqueda_sin_arrancar) {
            tomar_el_menor(ahora, m->arranque_busqueda, &hay, faltan_ms);
        }
    }
    return hay;
}

red_vista_t red_logica_vista(const red_maquina_t *m, const char **ssid)
{
    if (ssid) {
        *ssid = objetivo(m)->ssid;
    }
    if (m->probando) {
        return RED_VISTA_PROBANDO;
    }
    return m->fase == RED_CONECTADA ? RED_VISTA_CONECTADA : RED_VISTA_SIN_CONEXION;
}
