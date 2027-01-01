"""Salud del rodeo › «Mapa de problemas» (16/12/2026): las vacas con problemas de todas las pestañas, cruzadas.

La cuenta es `problemas.analizar` (sobre las filas de `caidas.sql`) y la pantalla, el JavaScript real de
`templates/_problemas.html` con Node.
"""
import json
import os
import re
import subprocess
import threading
import unittest
from unittest import mock

import problemas
import salud
from tests.test_caidas import ANCLA, COLUMNAS, GRUPOS, NODE, RAIZ, vaca

# Curva de una raza (la 3): objetivo 3,00 entre 2,50 y 3,50 a cualquier DEL.
CURVA = [{"raza": 3, "raza_nombre": "Holstein", "del": d, "objetivo": 3.0, "minimo": 2.5, "maximo": 3.5} for d in (0, 300)]


def sana(rp, **otros):
    otros.setdefault("reproductivo", "Preñada")
    return vaca(rp, **otros)


def analizar(filas, curvas=CURVA, rengas=None):
    return problemas.analizar(COLUMNAS, filas, curvas, rengas)


def de(resultado, rp):
    return next((v for v in resultado["vacas"] if v["rp"] == rp), None)


class LaCuenta(unittest.TestCase):
    def test_una_vaca_sin_nada_no_aparece(self):
        r = analizar([sana(1)])
        self.assertEqual((r["vacas"], r["resumen"]), ([], {"evaluadas": 1, "con_problema": 0, "con_varios": 0}))

    def test_cada_problema_con_su_dato(self):
        filas = [sana(1, ahora=30.0), sana(2, ordenos_ahora=2), sana(3, cond=130), sana(4, scc=850, scc_ant=100),
                 sana(5, bcs=2.0), vaca(6, reproductivo="Vacía", **{"del": 200}), sana(7)]
        r = analizar(filas, rengas={7})
        esperado = {1: ["caida"], 2: ["ordenos"], 3: ["conductividad"], 4: ["rcs"], 5: ["bcs_bajo"], 6: ["vacia"], 7: ["renga"]}
        self.assertEqual({v["rp"]: v["problemas"] for v in r["vacas"]}, esperado)
        self.assertEqual(de(r, 1)["detalle"]["caida"], "cayó 25 % (40 → 30 kg)")
        self.assertEqual(de(r, 3)["detalle"]["conductividad"], "conductividad 130")
        self.assertEqual(de(r, 4)["detalle"]["rcs"], "850 mil células")
        self.assertEqual(de(r, 5)["detalle"]["bcs_bajo"], "score 2 (mínimo 2,5, objetivo 3)")
        self.assertEqual(de(r, 6)["detalle"]["vacia"], "vacía con 200 días en leche")

    def test_el_score_de_la_camara_va_con_dos_decimales(self):
        self.assertEqual(de(analizar([sana(1, bcs=2.1533)]), 1)["detalle"]["bcs_bajo"], "score 2,15 (mínimo 2,5, objetivo 3)")

    def test_celulas_altas_dos_controles_seguidos_se_dice(self):
        r = analizar([sana(1, scc=900, scc_ant=500)])
        self.assertEqual(de(r, 1)["detalle"]["rcs"], "900 mil células, y 500 en el control anterior")

    def test_los_limites_no_cuentan(self):
        filas = [sana(1, ahora=34.5, cond=115, scc=300, bcs=3.5), vaca(2, **{"del": 150})]
        self.assertEqual(analizar(filas)["vacas"], [])

    def test_el_score_bajo_y_el_alto_van_por_separado_con_la_tolerancia_del_tambo(self):
        filas = [sana(1, bcs=2.0), sana(2, bcs=4.0), sana(3, bcs=2.7), sana(4, bcs=3.3)]
        self.assertEqual({v["rp"]: v["problemas"] for v in analizar(filas)["vacas"]}, {1: ["bcs_bajo"], 2: ["bcs_alto"]})
        r = problemas.analizar(COLUMNAS, filas, CURVA, None, 0.2)
        self.assertEqual({v["rp"]: v["problemas"] for v in r["vacas"]},
                         {1: ["bcs_bajo"], 2: ["bcs_alto"], 3: ["bcs_bajo"], 4: ["bcs_alto"]})
        self.assertEqual(de(r, 4)["detalle"]["bcs_alto"], "score 3,3 (máximo 3,2, objetivo 3)")

    def test_primero_las_que_juntan_mas_problemas(self):
        filas = [sana(1, cond=130), sana(2, cond=130, scc=800), sana(3, ahora=20.0, cond=130, scc=800), sana(4, ahora=20.0)]
        r = analizar(filas)
        self.assertEqual([v["rp"] for v in r["vacas"]], [3, 2, 4, 1])
        self.assertEqual(r["resumen"], {"evaluadas": 4, "con_problema": 4, "con_varios": 2})

    def test_lo_que_no_se_puede_mirar_se_dice(self):
        r = analizar([sana(1, scc=None, bcs=None)])
        estado = {p["clave"]: p["disponible"] for p in r["problemas"]}
        self.assertEqual(estado, {"caida": True, "ordenos": True, "conductividad": True, "rcs": False, "bcs_bajo": False, "bcs_alto": False,
                                  "renga": False, "vacia": True})
        sin_cond = sana(1)
        for i in range(16):
            sin_cond[COLUMNAS.index(f"c{i}")] = None
        self.assertFalse({p["clave"]: p["disponible"] for p in analizar([sin_cond])["problemas"]}["conductividad"])

    def test_sin_dias_para_comparar_igual_mira_el_resto(self):
        fila = sana(1, scc=900)
        for i in range(2, 16):
            fila[COLUMNAS.index(f"k{i}")] = None
        r = analizar([fila])
        estado = {p["clave"]: p["disponible"] for p in r["problemas"]}
        self.assertEqual((estado["caida"], estado["ordenos"], estado["rcs"]), (False, False, True))
        self.assertEqual(de(r, 1)["problemas"], ["rcs"])

    def test_sin_datos_no_inventa(self):
        self.assertIn("sin_datos", analizar([]))

    def test_cuenta_cada_problema(self):
        r = analizar([sana(1, cond=130), sana(2, cond=130, scc=800)])
        n = {p["clave"]: p["n"] for p in r["problemas"]}
        self.assertEqual((n["conductividad"], n["rcs"], n["caida"]), (2, 1, 0))

    def test_senala_los_que_se_juntan_mas_de_lo_esperable(self):
        filas = [sana(i, cond=130, scc=800) for i in range(10)]
        filas += [sana(i, cond=130) for i in range(10, 15)] + [sana(i, scc=800) for i in range(15, 20)]
        filas += [sana(i) for i in range(20, 100)]
        junta = analizar(filas)["juntos"][0]
        self.assertEqual((junta["problemas"], junta["n"], junta["esperadas"], junta["veces"]),
                         (["conductividad", "rcs"], 10, 2, 4.4))

    def test_si_se_juntan_por_casualidad_no_dice_nada(self):
        filas = [sana(i, cond=130 if i % 2 else 100, scc=800 if i % 4 < 2 else 100) for i in range(100)]
        self.assertEqual(analizar(filas)["juntos"], [])


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaPantalla(unittest.TestCase):
    VISTA = "puntos"

    def pintar(self, datos, pasos=""):
        with open(os.path.join(RAIZ, "templates", "_problemas.html"), encoding="utf-8") as f:
            html = f.read()
        script = html[html.index("<script>") + 8:html.index("</script>")]
        codigo = """
            const els = {};
            const el = id => els[id] || (els[id] = { innerHTML: '', textContent: '', onclick: null });
            const document = { getElementById: el };
            const escHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
            const enlaceRP = rp => `<a class="rp" data-ficha="${rp}">${rp}</a>`;
            const abiertas = [], guardado = { 'lactia-mapa-problemas': __VISTA__ };
            const localStorage = { getItem: k => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v; } };
            const abrirFichaCorta = rp => abiertas.push(rp);
            const tocar = datos => el('mapa-cuerpo').onclick({ target: { closest: () => ({ dataset: datos }) } });
        """.replace("__VISTA__", json.dumps(self.VISTA)) + script + f"""
            (async () => {{ mapaProblemas.pintar({json.dumps(datos)});
            {pasos}
            process.stdout.write(JSON.stringify({{ html: el('mapa-cuerpo').innerHTML, abiertas, guardado }})); }})();
        """
        r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    FILAS = ([sana(i, cond=130, scc=800) for i in range(1, 11)] + [sana(i, cond=130) for i in range(11, 16)]
             + [sana(i, scc=800) for i in range(16, 21)] + [sana(i) for i in range(21, 101)])

    def puntos(self, p, apagados=None):
        halladas = re.findall(r'<circle class="(mp-vaca[^"]*)" data-mp="ficha" data-v="(\d+)" cx="([\d.]+)" cy="([\d.]+)"', p["html"])
        return [(int(rp), float(x), float(y)) for clase, rp, x, y in halladas
                if apagados is None or ("apagada" in clase) == apagados]

    def listadas(self, p):
        return [int(x) for x in re.findall(r'data-ficha="(\d+)">', p["html"])]

    def test_un_punto_por_vaca_con_problema_y_sin_encimarse(self):
        puntos = self.puntos(self.pintar(analizar(self.FILAS)))
        self.assertEqual(sorted(rp for rp, _, _ in puntos), list(range(1, 21)))
        for i, (_, x, y) in enumerate(puntos):
            self.assertTrue(0 < x < 760 and 0 < y < 760, (x, y))
            for _, x2, y2 in puntos[i + 1:]:
                self.assertGreater(((x - x2) ** 2 + (y - y2) ** 2) ** .5, 4)

    def test_las_que_comparten_problemas_quedan_juntas(self):
        puntos = {rp: (x, y) for rp, x, y in self.puntos(self.pintar(analizar(self.FILAS)))}
        lejos = lambda a, b: ((puntos[a][0] - puntos[b][0]) ** 2 + (puntos[a][1] - puntos[b][1]) ** 2) ** .5
        self.assertLess(lejos(1, 2), lejos(1, 11))

    def test_tocar_dos_problemas_los_cruza(self):
        datos = analizar(self.FILAS)
        p = self.pintar(datos, "tocar({ mp: 'problema', v: 'conductividad' });")
        self.assertEqual(len(self.puntos(p, apagados=False)), 15)
        p = self.pintar(datos, "tocar({ mp: 'problema', v: 'conductividad' }); tocar({ mp: 'problema', v: 'rcs' });")
        self.assertEqual(sorted(rp for rp, _, _ in self.puntos(p, apagados=False)), list(range(1, 11)))
        self.assertEqual(sorted(self.listadas(p)), list(range(1, 11)))
        p = self.pintar(datos, "tocar({ mp: 'problema', v: 'rcs' }); tocar({ mp: 'problema', v: 'rcs' });")
        self.assertEqual(len(self.puntos(p, apagados=False)), 20)

    def test_tocar_un_punto_abre_la_ficha(self):
        p = self.pintar(analizar(self.FILAS), "tocar({ mp: 'ficha', v: '7' });")
        self.assertEqual(p["abiertas"], [7])

    def test_se_pueden_dejar_solo_las_que_juntan_dos_o_mas(self):
        p = self.pintar(analizar(self.FILAS), "tocar({ mp: 'varios' });")
        self.assertEqual(len(self.listadas(p)), 10)

    def test_dice_que_se_junta_y_lo_que_no_pudo_mirar(self):
        p = self.pintar(analizar(self.FILAS, curvas=[]))
        self.assertIn("4,4 veces", p["html"])
        self.assertIn("Sin datos para mirar", p["html"])
        self.assertIn("Renguera", p["html"])

    def test_lo_de_la_base_entra_escapado(self):
        p = self.pintar(analizar([sana(1, cond=130, rodeo='<img src=x onerror=1>')]))
        self.assertNotIn("<img", p["html"])

    def test_no_se_arma_solo(self):
        p = self.pintar(analizar(self.FILAS), "mapaProblemas.olvidar(); mapaProblemas.preparar();")
        self.assertIn("Armar el mapa", p["html"])

    def test_si_cambia_la_tolerancia_se_rehace_solo_si_estaba_armado_y_conserva_el_filtro(self):
        otro = json.dumps(analizar(self.FILAS[:4]))
        pasos = f"""globalThis.tamboActual = 'a'; const pedidas = []; globalThis.pedirJSON = async u => {{ pedidas.push(u); return {otro}; }};
            mapaProblemas.olvidar(); mapaProblemas.preparar(); mapaProblemas.actualizar(); const antes = pedidas.length;
            await mapaProblemas.cargar(); tocar({{ mp: 'problema', v: 'rcs' }}); mapaProblemas.actualizar();
            await new Promise(r => setTimeout(r, 5)); abiertas.push(antes, pedidas.length);"""
        p = self.pintar(analizar(self.FILAS), pasos)
        self.assertEqual(p["abiertas"], [0, 2])
        self.assertRegex(p["html"], r'data-v="rcs"\s+aria-pressed="true"')

    def test_sin_datos_lo_dice(self):
        self.assertIn("No hay", self.pintar(analizar([]))["html"])


class LosAnillos(LaPantalla):
    """La otra vista (01/01/2027): cuántos problemas junta cada vaca, del borde al centro, con las listas al costado."""
    VISTA = None          # la de fábrica
    FILAS = ([sana(1, ahora=20.0, cond=130, scc=800, bcs=2.0), sana(2, ahora=20.0, cond=130, scc=800)]
             + [sana(i, cond=130, scc=800) for i in range(3, 9)] + [sana(i, cond=130) for i in range(9, 21)]
             + [sana(i) for i in range(21, 60)])

    def puntos(self, p, apagados=None):
        halladas = re.findall(r'<circle class="(mp-an [^"]*)" data-mp="vaca" data-v="(\d+)" cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"', p["html"])
        return [(int(rp), int(re.search(r"n(\d)", c)[1]), float(x), float(y), float(r)) for c, rp, x, y, r in halladas
                if apagados is None or ("apagada" in c) == apagados]

    def test_un_punto_por_vaca_con_problema_y_sin_encimarse(self):
        puntos = self.puntos(self.pintar(analizar(self.FILAS)))
        self.assertEqual(sorted(x[0] for x in puntos), list(range(2, 21)))      # la 1 va en el centro, con su caravana
        for i, (_, _, x, y, r) in enumerate(puntos):
            for _, _, x2, y2, r2 in puntos[i + 1:]:
                self.assertGreater(((x - x2) ** 2 + (y - y2) ** 2) ** .5, r + r2)

    def test_las_que_comparten_problemas_quedan_juntas(self):
        """Acá lo que manda es cuántos juntan: más problemas, más cerca del centro."""
        p = self.pintar(analizar(self.FILAS))
        lejos = {}
        for rp, n, x, y, _ in self.puntos(p):
            lejos.setdefault(n, []).append(((x - 450) ** 2 + (y - 370) ** 2) ** .5)
        self.assertEqual({n: len(v) for n, v in lejos.items()}, {3: 1, 2: 6, 1: 12})
        self.assertLess(max(lejos[3]), min(lejos[2]))
        self.assertLess(max(lejos[2]), min(lejos[1]))
        self.assertRegex(p["html"], r'class="mp-caravana n4" data-mp="vaca" data-v="1"')

    def test_tocar_dos_problemas_los_cruza(self):
        p = self.pintar(analizar(self.FILAS), "tocar({ mp: 'problema', v: 'conductividad' }); tocar({ mp: 'problema', v: 'rcs' });")
        self.assertEqual(sorted(self.listadas(p)), list(range(1, 9)))
        self.assertEqual(sorted(x[0] for x in self.puntos(p, apagados=False)), list(range(2, 9)))

    def test_cada_coincidencia_dice_las_que_deja_en_la_lista(self):
        datos = analizar(self.FILAS)
        html = self.pintar(datos)["html"]
        dichas = {k: int(n) for k, n in re.findall(r'data-mp="coincide" data-v="([^"]+)".*?<b>(\d+) vaca', html, re.S)}
        self.assertEqual(dichas, {"conductividad+rcs": 8, "caida+conductividad+rcs": 2, "caida+conductividad+rcs+bcs_bajo": 1})
        for combo, n in dichas.items():
            self.assertEqual(len(self.listadas(self.pintar(datos, f"tocar({{ mp: 'coincide', v: '{combo}' }});"))), n)

    def test_el_nivel_filtra_y_las_coincidencias_se_achican_con_el(self):
        p = self.pintar(analizar(self.FILAS), "tocar({ mp: 'nivel', v: '3' });")
        self.assertEqual(self.listadas(p), [2])
        self.assertEqual(re.findall(r'data-mp="coincide" data-v="([^"]+)"', p["html"]), ["caida+conductividad+rcs"])
        p = self.pintar(analizar(self.FILAS), "tocar({ mp: 'nivel', v: '3' }); tocar({ mp: 'limpiar' });")
        self.assertEqual(len(self.listadas(p)), 20)

    def test_tocar_una_vaca_muestra_lo_que_tiene_con_una_linea_a_cada_problema(self):
        p = self.pintar(analizar(self.FILAS), "tocar({ mp: 'vaca', v: '2' });")
        self.assertEqual(p["html"].count('class="mp-une"'), 3)
        self.assertIn("Vaca 2 · Alto, 3 problemas", p["html"])
        self.assertIn("Conductividad alta: conductividad 130", p["html"])
        fuera = self.pintar(analizar(self.FILAS), "tocar({ mp: 'vaca', v: '2' }); tocar({ mp: 'nivel', v: '1' });")
        self.assertNotIn("Vaca 2 ·", fuera["html"])

    def test_las_que_no_entran_se_cuentan_y_se_listan(self):
        datos = analizar([sana(i, cond=130) for i in range(1, 701)] + [sana(i, scc=800) for i in range(701, 801)])
        p = self.pintar(datos)
        mas = sum(int(x.replace(".", "")) for x in re.findall(r">\+([\d.]+)</text>", p["html"]))
        self.assertGreater(mas, 0)
        self.assertEqual(len(self.puntos(p)) + mas, 800)
        p = self.pintar(datos, "tocar({ mp: 'burbuja', v: 'conductividad', n: '1' });")
        self.assertIn("Las vacas (700)", p["html"])
        p = self.pintar(datos, "tocar({ mp: 'problema', v: 'rcs' });")
        self.assertIn('class="mp-mas n1 apagada"', p["html"])

    def test_se_cambia_a_puntos_y_queda_guardado(self):
        p = self.pintar(analizar(self.FILAS), "tocar({ mp: 'modo', v: 'puntos' });")
        self.assertIn('class="mp-mapa"', p["html"])
        self.assertNotIn('class="mp-anillos"', p["html"])
        self.assertEqual(p["guardado"]["lactia-mapa-problemas"], "puntos")

    def test_se_pueden_dejar_solo_las_que_juntan_dos_o_mas(self):
        self.assertEqual(len(self.listadas(self.pintar(analizar(self.FILAS), "tocar({ mp: 'varios' });"))), 8)

    def test_dice_que_se_junta_y_lo_que_no_pudo_mirar(self):
        html = self.pintar(analizar(self.FILAS, curvas=[]))["html"]
        self.assertIn("veces lo que daría la casualidad", html)
        self.assertIn("Sin datos para mirar", html)


class LaRuta(unittest.TestCase):
    def setUp(self):
        import app
        sala = mock.MagicMock()
        sala.sql_grupos.return_value = GRUPOS
        self.lecturas = []

        def correr(sql, tambo=None, **k):
            if sql == salud.SQL_ANCLA:
                return {"columns": ["d"], "rows": [[ANCLA.isoformat()]], "truncated": False}
            self.lecturas.append(sql)
            return {"columns": COLUMNAS, "rows": [sana(1, scc=900), sana(2)], "truncated": False}

        for objeto, nombre, valor in (
                (app.db, "run_query", correr), (app.salas, "de", lambda tambo: sala),
                (app, "_tiene_bcs_de", lambda tambo: False), (app, "_warmup", lambda *a, **k: None),
                (app, "_refreshing", set()), (app, "_errores_tabla", {}), (app, "_fallos", {}),
                (app.podal, "calcular_alertas", lambda tambo, **k: [{"rp": 2}]),
                (app.podal, "historial", lambda tambo, **k: [{"rp": 2}]),
                (threading.Thread, "start", lambda hilo: hilo.run())):
            parche = mock.patch.object(objeto, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        cache = mock.patch.dict(app._cache, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        self.cliente = app.app.test_client()
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"], sesion["rol"] = "prueba", "admin"

    def test_usa_la_misma_lectura_que_las_caidas_y_suma_la_renguera(self):
        url = "/api/salud/problemas?tambo=lamartina_local"
        self.assertEqual(self.cliente.get(url).status_code, 202)
        d = self.cliente.get(url).get_json()
        self.assertEqual({v["rp"]: v["problemas"] for v in d["vacas"]}, {1: ["rcs"], 2: ["renga"]})
        self.cliente.get("/api/salud/caidas?tambo=lamartina_local")
        self.assertEqual(len(self.lecturas), 1)


if __name__ == "__main__":
    unittest.main()
