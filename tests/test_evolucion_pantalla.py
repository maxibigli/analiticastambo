"""«Evolución» de la rutina: el dibujo de la nota y sus componentes, con el JavaScript real en Node.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_evolucion_pantalla -v
"""
import json
import re
import shutil
import subprocess
import unittest

import pagina_web

PAGINA = pagina_web.fuente()
NODE = shutil.which("node")


def _entre(desde, hasta):
    ini = PAGINA.index(desde)
    return PAGINA[ini:PAGINA.index(hasta, ini)]


class Pantalla(unittest.TestCase):
    def test_cada_grafico_tiene_su_lugar_y_al_reves(self):
        codigo = _entre("const EVOLUCION_SERIES", "(function inicializarSelectorMes()")
        self.assertEqual(set(re.findall(r"dibujar\('([^']+)'", codigo)),
                         set(re.findall(r'<canvas id="([^"]+)"', _entre('<div id="panel-evolucion"', "{% endif %}"))))

    def test_se_destapa_antes_de_dibujar(self):
        cargar = _entre("async function cargarEvolucion() {", "\n}\n")
        self.assertLess(cargar.index("'evolucion-cuerpo').hidden = !"), cargar.index("pintarEvolucion();"))

    @unittest.skipUnless(NODE, "no hay node")
    def test_de_entrada_la_nota_y_los_dos_mas_bajos_y_despues_lo_que_se_tilde(self):
        codigo = """
            const els = {}, document = { getElementById: id => (els[id] ||= { addEventListener() {} }) };
            let chartEvolucion = null, series;
            const SERIES = [0, 1, 2, 3, 4, 5, 6, 7], varSerie = i => i, opDia = iso => 'lun 21-12';
            const baseOpts = () => ({ plugins: {}, scales: { x: {}, y: {} } }), linea = label => ({ label });
            const dibujar = (id, ref, cfg) => { series = cfg.data.datasets.map(d => d.label); };
        """ + _entre("const EVOLUCION_SERIES", "async function cargarEvolucion()") + """
            evolucionDatos = { puntos: [
              { fecha: '2026-12-21', score: 80, prep_90s: 90, lerdas: 40, entre_grupos: 60, ocupacion: null, identificacion: 99 }] };
            pintarEvolucion(); const antes = series;
            evolucionSel = new Set(['identificacion']); pintarEvolucion();
            console.log(JSON.stringify([antes, series, els['evolucion-chips'].innerHTML]));
        """
        r = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        antes, despues, chips = json.loads(r.stdout)
        self.assertEqual(antes, ["Nota de la rutina", "Sin vacas lerdas", "Sin tiempos muertos entre grupos"])
        self.assertEqual(despues, ["Nota de la rutina", "Vacas identificadas"])
        self.assertNotIn("Ocupación", chips)      # esta sala no lo puntúa


if __name__ == "__main__":
    unittest.main()
