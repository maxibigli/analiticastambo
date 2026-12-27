"""Monitoreo IoT con el diseño nuevo (27/12/2026). Corre el JavaScript real con Node.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_iot_diseno -v
"""
import json
import os
import re
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def leer(*ruta):
    with open(os.path.join(RAIZ, *ruta), encoding="utf-8") as f:
        return f.read()


class TestDiseno(unittest.TestCase):
    def setUp(self):
        self.js = leer("static", "js", "pagina", "iot.js").split("function condPorDia")[0]
        pagina = leer("templates", "index.html")
        self.html = pagina[pagina.index('id="page-iot"'):pagina.index("</dialog>", pagina.index('id="page-iot"'))]

    def test_sin_emojis_ni_separadores(self):
        for texto in (self.html, self.js):
            self.assertIsNone(re.search("[📡🥛🧼💨⏻🔌]| · ", texto))

    def test_estan_todas_las_partes_que_llena_el_programa(self):
        for id_ in re.findall(r"getElementById\('(iot-[\w-]+)'\)", self.js):
            self.assertIn(f'id="{id_}"', self.html)

    def test_si_deja_de_responder_lo_viejo_no_pasa_por_actual(self):
        error = self.js[self.js.index("Lo que quedó en pantalla ya no es de ahora"):]
        self.assertIn("getElementById('iot-estado-cuerpo').innerHTML = ''", error)
        self.assertIn("classList.add('viejo')", error)

    def test_el_historial_de_un_contacto_mantiene_el_estado_hasta_el_cambio(self):
        # Con 'after' el gráfico salía al revés: ALARMA casi todo el día cuando el resumen decía 2 horas.
        self.assertIn("stepped: 'before'", self.js)

    @unittest.skipUnless(shutil.which("node"), "sin Node")
    def test_aviso_sin_instalar_y_unidades(self):
        partes = []
        for nombre in ("avisoIot", "sinInstalarIot"):
            i = self.js.index(f"function {nombre}(")
            partes.append(self.js[i:self.js.index("\n}\n", i) + 3])
        partes.append(re.search(r"const conUnidadIot = .*", self.js).group(0))
        sensores = [
            {"label": "Leche", "tipo": "analogico", "zona": "rojo", "valor": 9, "fecha_hora": "x"},
            {"label": "Frío", "tipo": "digital", "zona": "rojo", "estado": "ALARMA", "entrada": "di_3", "fecha_hora": "x"},
            {"label": "Tablero", "tipo": "analogico", "zona": "amarillo", "valor": 36, "fecha_hora": "x"},
            {"label": "Corral", "tipo": "analogico", "zona": None, "valor": None, "sin_datos": True, "fecha_hora": "x"},
            {"label": "Mudo con límites", "tipo": "analogico", "valor": None, "sin_datos": True, "fecha_hora": None},
            {"label": "Caldera", "tipo": "analogico", "valor": None, "fecha_hora": None},
            {"label": "Portón", "tipo": "digital", "entrada": None, "fecha_hora": None},
            {"label": "Barrido", "tipo": "digital", "entrada": "di_2", "fecha_hora": None},
        ]
        codigo = "const fmt = v => String(v).replace('.', ',');\n" + "\n".join(partes) + f"""
const s = {json.dumps(sensores)};
console.log(JSON.stringify([avisoIot(s), s.filter(sinInstalarIot).map(x => x.label), avisoIot([]),
  conUnidadIot(8.1, '°C'), conUnidadIot(67, '%'), conUnidadIot(46.2, 'kPa'), conUnidadIot(70, '')]));"""
        salida = subprocess.run(["node", "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(salida.returncode, 0, salida.stderr)
        aviso, faltan, nada, *unidades = json.loads(salida.stdout)
        self.assertEqual(aviso, "Fuera de rango: Leche, Frío (ALARMA). Pide atención: Tablero. Sin datos: Corral, Mudo con límites.")
        self.assertEqual(faltan, ["Caldera", "Portón"])
        self.assertEqual(nada, "")
        self.assertEqual(unidades, ["8,1°C", "67%", "46,2 kPa", "70"])


if __name__ == "__main__":
    unittest.main()
