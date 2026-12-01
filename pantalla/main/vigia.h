// El vigía de la conexión: si LactIA deja de contestar, vuelve a conectar el WiFi y, si ni así, reinicia la pantalla. Pasó el
// domingo 29/11/2026: el WiFi figuraba conectado, ningún pedido llegaba y la pantalla quedó así hasta que la reiniciaron.
// Las decisiones están en vigia_logica.c.
#pragma once

void vigia_respondio(void);   // desde cualquier tarea, cada vez que LactIA contesta (con el código que sea)
void vigia_iniciar(void);     // una vez, con la pantalla armada y el WiFi inicializado
