# -*- coding: utf-8 -*-
"""El chat de la IA: qué pasa cuando la respuesta se corta, se niega o se acaban las vueltas. Sin red ni llamadas pagas."""
import datetime
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agente  # noqa: E402
import ai  # noqa: E402
import vigilante_aviso  # noqa: E402
import whatsapp  # noqa: E402


class Bloque(SimpleNamespace):
    def model_dump(self, **_):
        return dict(self.__dict__)


def texto(t, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[Bloque(type="text", text=t)] if t else [])


def uso(nombre="tablero_diagnostico", args=None, stop="tool_use", id_="t1"):
    return SimpleNamespace(stop_reason=stop, content=[Bloque(type="tool_use", id=id_, name=nombre, input=args or {})])


class TestResponder(unittest.TestCase):
    def preguntar(self, respuestas, datos=None, **opciones):
        self.pedidos, self.llamadas = [], []
        cola = iter(respuestas)

        def crear(**p):
            self.pedidos.append(json.loads(json.dumps(p, default=str)))
            return next(cola)

        def herramienta(nombre, args, tambo, client):
            self.llamadas.append(nombre)
            return datos if datos is not None else {"litros": 1234.5}

        with mock.patch.object(agente, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=crear))), \
             mock.patch.object(agente, "_cliente_interno", lambda t: None), \
             mock.patch.object(agente, "_ejecutar_herramienta", herramienta):
            return agente.responder("¿cómo anda?", "ponderosa", **opciones)

    def test_en_la_ultima_vuelta_contesta_con_lo_que_ya_leyo(self):
        r = self.preguntar([uso(args={"n": i}) for i in range(agente.MAX_TURNOS - 1)] + [texto("Con lo leído: 1.234,5.")])
        self.assertEqual(r["respuesta"], "Con lo leído: 1.234,5.")
        self.assertEqual(self.pedidos[-1]["tool_choice"], {"type": "none"})
        self.assertTrue(all("tool_choice" not in p for p in self.pedidos[:-1]))

    def test_una_herramienta_cortada_por_largo_no_se_ejecuta(self):
        r = self.preguntar([uso(stop="max_tokens"), texto("listo")])
        self.assertEqual(self.llamadas, [])
        resultado = self.pedidos[1]["messages"][-1]["content"][0]
        self.assertTrue(resultado["is_error"])
        self.assertEqual(r["respuesta"], "listo")

    def test_nunca_contesta_en_blanco(self):
        for stop in ("refusal", "end_turn", "max_tokens"):
            with self.subTest(stop=stop):
                self.assertTrue(self.preguntar([texto("", stop)])["respuesta"].strip())

    def test_graficar_lo_de_la_pregunta_anterior_no_sale_como_sin_origen(self):
        historial = [{"role": "user", "content": "¿litros?"},
                     {"role": "assistant", "content": [{"type": "tool_use", "id": "a", "name": "resumen_rapido", "input": {}}]},
                     {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": '{"kg": [24860, 24550]}'}]},
                     {"role": "assistant", "content": [{"type": "text", "text": "24.860"}]}]
        g = {"tipo": "bar", "titulo": "Kg", "etiquetas": ["a", "b"], "series": [{"nombre": "kg", "valores": [24860, 24550]}]}
        r = self.preguntar([uso("graficar", g), texto("[[g1]]")], historial=historial)
        self.assertEqual(r["graficos"][0]["valores_sin_origen"], [])
        g["series"][0]["valores"] = [24860, 9999]
        r = self.preguntar([uso("graficar", g), texto("[[g1]]")], historial=historial)
        self.assertEqual(r["graficos"][0]["valores_sin_origen"], [9999])

    def test_la_marca_de_cache_va_en_el_pedido_y_no_en_el_historial(self):
        r = self.preguntar([uso(), texto("listo")])
        self.assertIn("cache_control", self.pedidos[0]["system"][0])
        self.assertIn("cache_control", self.pedidos[1]["messages"][-1]["content"][-1])
        self.assertNotIn("cache_control", json.dumps(r["mensajes"], default=str))

    def test_hoy_va_con_el_dia_de_la_semana(self):
        dias = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
        self.assertIn(dias[datetime.date.today().weekday()], agente._mensaje_sistema("ponderosa"))


class TestRecorte(unittest.TestCase):
    def test_un_resultado_enorme_siempre_termina_entrando(self):
        fila = {"x": "y" * 50}
        for nombre, data in (("lista adentro", {"a": {"b": [fila] * 5000}}), ("dos listas", {"a": [fila] * 3000, "b": [fila] * 3000}),
                             ("una fila enorme", {"a": [{"b": [fila] * 5000}]}), ("texto", {"a": "z" * 90000})):
            with self.subTest(nombre):
                r = agente._recortar("x", data)
                self.assertLessEqual(len(json.dumps(r, ensure_ascii=False)), agente._LIMITE_TOOL_RESULT)
                self.assertIn("aviso", json.dumps(r))


class TestMotivos(unittest.TestCase):
    def test_el_motivo_no_lleva_el_texto_de_la_excepcion(self):
        class E(Exception):
            status_code = None
        for estado in (400, 401, 404, 429, 529, None):
            e = E("secreto interno")
            e.status_code = estado
            m = agente.motivo_de_falla(e)
            self.assertNotIn("secreto", m)
            self.assertTrue(m.endswith("."))


class TestAvisoCortado(unittest.TestCase):
    def test_un_aviso_cortado_no_se_manda(self):
        h = [{"tipo": vigilante_aviso.PRODUCCION[0] if isinstance(vigilante_aviso.PRODUCCION, (list, tuple)) else sorted(vigilante_aviso.PRODUCCION)[0],
              "datos": {}, "causas": []}]
        ahora = datetime.datetime(2026, 12, 26, 14, 0)
        with mock.patch.object(vigilante_aviso, "_lineas", lambda x: ["PLANTILLA"]), \
             mock.patch.object(agente, "api_disponible", lambda: True):
            for stop, espera in (("max_tokens", "PLANTILLA"), ("refusal", "PLANTILLA"), ("end_turn", "Bajó la leche")):
                c = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: texto("Bajó la leche", stop)))
                self.assertIn(espera, vigilante_aviso.redactar(h, ahora, cliente=c))


class TestSqlDeLaIA(unittest.TestCase):
    def test_una_respuesta_cortada_o_vacia_se_explica(self):
        for r in (texto('{"sql": "SEL', "max_tokens"), texto("", "refusal")):
            with mock.patch.object(ai, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=lambda **k: r))):
                with self.assertRaisesRegex(ValueError, "IA"):
                    ai.pregunta_a_sql("x")


class TestPartesDeWhatsApp(unittest.TestCase):
    def test_parte_sin_perder_nada_y_sin_pasar_el_limite(self):
        t = "\n\n".join(f"Párrafo {i} " + "palabra " * 40 for i in range(12)) + "\n" + "x" * 4000
        p = whatsapp.partes(t)
        self.assertTrue(all(0 < len(x) <= whatsapp.LARGO_MAX for x in p))
        self.assertEqual("".join("".join(p).split()), "".join(t.split()))
        self.assertEqual(whatsapp.partes("corto"), ["corto"])


class CambioDeModelo(TestResponder):
    """Sonnet 5.6 rechaza (400) una charla que le devuelve su razonamiento si algo anterior cambió: las instrucciones (al elegir otro
    formato), las herramientas o un mensaje. Y su esfuerzo de fábrica es otro."""
    PIENSA = Bloque(type="thinking", thinking="", signature="firma")

    def con_razonamiento(self, r):
        r.content.insert(0, self.PIENSA)
        return r

    def test_modelos_y_esfuerzo_explicitos(self):
        self.assertEqual((agente.MODEL, ai.MODEL), ("claude-sonnet-5-6", "claude-haiku-5-5"))
        self.preguntar([texto("ok")])
        self.assertEqual(self.pedidos[0]["output_config"], {"effort": "medium"})
        self.assertNotIn("thinking", self.pedidos[0])

    def test_el_razonamiento_de_la_pregunta_anterior_no_se_reenvia(self):
        r = self.preguntar([self.con_razonamiento(uso()), self.con_razonamiento(texto("hola"))])
        self.preguntar([texto("chau")], historial=r["mensajes"], formato="tabla")
        enviado = self.pedidos[0]["messages"]
        self.assertNotIn('"thinking"', json.dumps(enviado))
        self.assertEqual([m["role"] for m in enviado], ["user", "assistant", "user", "assistant", "user"])
        self.assertTrue(all(m["content"] for m in enviado))

    def test_dentro_de_una_pregunta_solo_se_agrega_al_final(self):
        self.preguntar([self.con_razonamiento(uso()), self.con_razonamiento(texto("sin gráfico")), texto("listo")], formato="informe")

        def limpio(p):
            return [{"role": m["role"], "content": [{k: v for k, v in b.items() if k != "cache_control"} for b in m["content"]]
                     if isinstance(m["content"], list) else m["content"]} for m in p["messages"]]
        for antes, despues in zip(self.pedidos, self.pedidos[1:]):
            self.assertEqual(limpio(despues)[:len(antes["messages"])], limpio(antes))
            self.assertEqual((antes["system"], antes["tools"]), (despues["system"], despues["tools"]))
        self.assertIn('"thinking"', json.dumps(self.pedidos[1]["messages"]))

    def test_un_json_que_no_cumplio_el_formato_no_se_usa(self):
        with self.assertRaises(ai.RespuestaIncompleta):
            ai._texto_completo(texto('{"sql": "SELECT 1"}', "schema_enforcement_failed"))
        import informes_lenguaje
        with self.assertRaises(informes_lenguaje.IAFallo):
            informes_lenguaje._texto_de(texto("{}", "schema_enforcement_failed"))


if __name__ == "__main__":
    unittest.main()
