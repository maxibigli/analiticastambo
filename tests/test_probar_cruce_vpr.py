"""La prueba de cruce del VPR con DelPro: el lector del archivo, la diferencia de reloj y el informe. Con datos inventados."""
import datetime as dt
import os
import struct
import sys
import tempfile
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
import probar_cruce_vpr as p

T0 = dt.datetime(2026, 1, 14, 12, 0)
H3 = dt.timedelta(hours=3)


def medicion_hex(rp, antes, puesta, despues=5, marcas=()):
    n = (antes + puesta + despues) * 10
    vacio = [40.0 if antes * 10 <= i < (antes + puesta) * 10 else 0.0 for i in range(n)]
    canal = b"".join(struct.pack(">ff", i * 100.0, v) for i, v in enumerate(vacio))
    cola = b"".join(struct.pack(">I", len(x)) + x + b"\0" + b"\0" * 12 for x in marcas)
    return (b"\0" * 18 + struct.pack(">III", n, n, len(marcas)) + b"\0" * 4 + canal * 2 + cola + rp.encode() + b"\0").hex()


def xml(mediciones, tambo="el ejemplo"):
    pasos = "".join(f'<teststep><testtype>longvacuum</testtype><measrec savedatetime="{c:%Y-%m-%dT%H:%M:%S}Z"><measdata>{h}</measdata>'
                    "</measrec></teststep>" for c, h in mediciones)
    return (f'<cfgsession><farmrec><farmprop name="farm"><value>{tambo}</value></farmprop></farmrec>'
            f"<cfgrec><teststep>{pasos}</teststep></cfgrec></cfgsession>")


def med(n, rp, minuto, dura=300, cortada=False):
    pone = T0 + dt.timedelta(minutes=minuto)
    return {"n": n, "rp": rp, "pone": pone, "saca": pone + dt.timedelta(seconds=dura), "cortada": cortada, "error": ""}


def ordeno(rp, inicio, dura=300, puesto=31):
    return {"rp": rp, "inicio": inicio, "fin": inicio + dt.timedelta(seconds=dura) if dura else None, "puesto": puesto, "kg": 12.5, "pico": 4.0,
            "f15": 1, "f30": 1, "f60": 2, "f120": 3, "retiro": 0.4, "deslizamientos": 0, "patadas": 0, "recolocaciones": 0}


class Lector(unittest.TestCase):
    def leer(self, texto):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "a.xml")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(texto)
            return p.leer_vpr(ruta)

    def test_la_hora_guardada_es_el_final_del_registro(self):
        v = self.leer(xml([(T0, medicion_hex("101", 20, 60, 5, (b"new-start|white",)))]))
        m = v["mediciones"][0]
        self.assertEqual((v["tambo"], m["rp"], m["cortada"]), ("el ejemplo", "101", False))
        self.assertEqual(m["pone"], T0 - dt.timedelta(seconds=65))
        self.assertEqual(m["saca"], T0 - dt.timedelta(seconds=5))

    def test_cortada_sin_colocar_y_rota(self):
        v = self.leer(xml([(T0, medicion_hex("101", 0, 60)), (T0, medicion_hex("", 20, 2)), (T0, "00ff")]))["mediciones"]
        self.assertTrue(v[0]["cortada"])
        self.assertIn("no llegó a colocarse", v[1]["error"])
        self.assertIn("vacía", v[2]["error"])

    def test_otro_xml_se_rechaza(self):
        with self.assertRaises(ValueError):
            self.leer("<otra/>")


class Cruce(unittest.TestCase):
    def setUp(self):
        self.ms = [med(i + 1, str(101 + i), i * 9 + i * i) for i in range(6)]
        # Cada vaca con su ordeño de ese momento (reloj 3 h atrás y 40 s corrido) y otro ocho horas antes.
        self.os = [ordeno(int(m["rp"]), m["pone"] - H3 + dt.timedelta(seconds=40 + m["n"] * 3), puesto=30 + m["n"]) for m in self.ms]
        self.os += [ordeno(int(m["rp"]), m["pone"] - dt.timedelta(hours=5, minutes=17 * m["n"])) for m in self.ms]

    def test_encuentra_el_reloj_y_el_puesto(self):
        r = p.cruzar(self.ms, self.os)
        self.assertAlmostEqual(r["reloj"]["segundos"], -3 * 3600 + 50, delta=12)
        self.assertEqual((r["halladas"], r["con_rp"], r["sirve"]), (6, 6, True))
        self.assertEqual([f["ordeno"]["puesto"] for f in r["filas"]], [31, 32, 33, 34, 35, 36])
        self.assertTrue(all(f["dur_igual"] for f in r["filas"]))

    def test_con_pocas_vacas_no_afirma(self):
        r = p.cruzar(self.ms[:3], self.os)
        self.assertFalse(r["seguro"] or r["sirve"])
        self.assertIn("NO ALCANZA", p.informe({"mediciones": self.ms[:3]}, r))

    def test_dos_diferencias_igual_de_buenas_no_afirma(self):
        doble = self.os[:6] + [dict(o, inicio=o["inicio"] + H3, fin=o["fin"] + H3) for o in self.os[:6]]
        self.assertFalse(p.cruzar(self.ms, doble)["seguro"])

    def test_sin_rp_se_propone_y_no_se_asigna(self):
        self.ms.append(med(7, "", 200, 400))
        self.os.append(ordeno(555, self.ms[-1]["pone"] - H3 + dt.timedelta(seconds=50), 400))
        self.os.append(ordeno(556, self.ms[-1]["pone"] - H3 + dt.timedelta(seconds=50), 200))
        f = p.cruzar(self.ms, self.os)["filas"][6]
        self.assertIsNone(f["ordeno"])
        self.assertEqual([o["rp"] for o in f["posibles"]], [555])

    def test_la_cortada_se_compara_por_el_retiro(self):
        m = med(7, "777", 200, 300, cortada=True)
        real = ordeno(777, m["pone"] - H3 - dt.timedelta(seconds=250), 600)       # la unidad llevaba 5 minutos puesta
        r = p.cruzar(self.ms + [m], self.os + [real])
        self.assertIs(r["filas"][6]["ordeno"], real)
        self.assertIsNone(r["filas"][6]["dur_igual"])

    def test_menos_de_ocho_de_diez_no_sirve(self):
        r = p.cruzar(self.ms + [med(7, "900", 90), med(8, "901", 95)], self.os)
        self.assertEqual((r["halladas"], r["con_rp"], r["sirve"]), (6, 8, False))
        self.assertIn("ningún ordeño de ese RP", r["filas"][7]["nota"])

    def test_la_base_vieja_se_dice(self):
        texto = p.informe({"mediciones": self.ms}, p.cruzar(self.ms, []), ultimo=T0 - dt.timedelta(days=3))
        self.assertIn("LA BASE NO LLEGA", texto)

    def test_el_informe_dice_el_resultado(self):
        texto = p.informe({"mediciones": self.ms}, p.cruzar(self.ms, self.os))
        self.assertIn("2 h 59 min más que DelPro", texto)
        self.assertIn("ENCONTRADAS: 6 de 6", texto)


class Tambo(unittest.TestCase):
    TODOS = [("a", "San Juan"), ("b", "El Ejemplo (local)"), ("c", "El Ejemplar")]

    def test_por_nombre_o_pedido(self):
        self.assertEqual(p.elegir_tambo("el ejemplo", "", self.TODOS), "b")
        self.assertEqual(p.elegir_tambo("", "san juan", self.TODOS), "a")
        self.assertIsNone(p.elegir_tambo("el ejemp", "", self.TODOS))     # dos posibles: se pregunta
        self.assertIsNone(p.elegir_tambo("el ejemplo", "otro", self.TODOS))


if __name__ == "__main__":
    unittest.main()
