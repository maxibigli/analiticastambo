"""Las unidades con fallas en la rotativa: las mismas tarjetas que en la convencional, las marcas en la rueda, la pestaña de
la tablet y la parte de la web.

Pedido del 08/12/2026: «ahora deberiamos poner lo mismo en la sala rotativa con respecto a falla de unidades y formato mas
grafico». En la rotativa la unidad es el puesto de la rueda.

El JavaScript REAL se ejecuta con Node sobre un DOM, un servidor y unos temporizadores de mentira.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_rotativa_unidades_dibujo -v
"""
import json
import os
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET

from tests import test_rotativa_dibujo as rueda
from tests.test_rotativa_tablets_js import MUNDO, NODE, respuesta, vaca

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Lo que ponen las páginas y usa el código compartido.
FORMATO = r"""
const fmt = n => typeof n === 'number' ? n.toLocaleString('es-AR', { maximumFractionDigits: 1 }) : (n ?? '');
const escHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
"""


def leer(*partes) -> str:
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


def guion(nombre: str) -> str:
    return leer("static", "js", nombre)


def perdida(medida="bloqueos", nombre="Bloqueos", puntos=28, obs=71.0, esp=3.0, obs_texto="71 %", esp_texto="3 %",
            lugar=None):
    return {"medida": medida, "nombre": nombre, "puntos": puntos, "obs": obs, "esp": esp, "obs_texto": obs_texto,
            "esp_texto": esp_texto, "lugar": lugar}


def sobre_el_limite(medida="deslizamientos", nombre="Deslizamientos", obs=25.0, limite=15, puntos=0, esp=3.0):
    """El renglón de algo que pasa su límite de falla crítica: como los otros, con el límite."""
    return dict(perdida(medida, nombre, puntos, obs, esp, f"{obs:g} %", f"{esp:g} %"), limite=limite,
                limite_texto=f"{limite:g} %")


def unidad(numero, puntaje=72, puestos=None, perdidas=None, motivos=None, critica=False):
    """Como las arma el servidor: en la rotativa la unidad ES el puesto, y lo que se marca es ese mismo."""
    return {"unidad": numero, "puestos": puestos or [numero], "marcar": puestos or [numero], "puntaje": puntaje,
            "critica": critica, "motivos": motivos or ["Bloqueos −28 · 71 % (se esperaba 3 %)"],
            "perdidas": perdidas if perdidas is not None else [perdida()]}


def critica(numero, puntaje=100, **cambios):
    """Una con falla crítica: 25 % de deslizamientos contra un límite de 15 %."""
    cambios.setdefault("perdidas", [sobre_el_limite()])
    cambios.setdefault("motivos", ["Deslizamientos 25 % (límite 15 %)"])
    return unidad(numero, puntaje, critica=True, **cambios)


CRITERIOS = "Críticas: deslizamientos en más del 15 % de los ordeños o bloqueos en más del 6 %."


def unidades(*lista, problema=None, texto="sáb 05/12 y dom 06/12", criterios=CRITERIOS):
    return {"lista": list(lista), "problema": problema, "texto": texto, "criterios": criterios}


def panel(u="por defecto", calculando=False, avisos=(), config=None):
    """Como contesta /api/rotativa/unidades."""
    if u == "por defecto":
        u = unidades(unidad(5), unidad(40, puntaje=81))
    return {"unidades": u, "unidades_calculando": calculando, "avisos": list(avisos), "problema_config": config}


class Compartido(unittest.TestCase):
    """Lo que comparten las dos salas: static/js/unidades_dibujo.js."""

    def correr(self, expresion, p=None):
        codigo = "\n".join([FORMATO, guion("unidades_dibujo.js"), f"const p = {json.dumps(p)};",
                            f"console.log(JSON.stringify({expresion}));"])
        r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LasTarjetas(Compartido):
    def test_las_mismas_tarjetas_que_en_la_convencional_con_la_unidad_adelante(self):
        html = self.correr("htmlUnidadesRotativa(p)", p=panel())
        self.assertEqual(re.findall(r'<span class="sc-uni-num">(\d+)</span>', html), ["5", "40"])
        self.assertIn('<i style="width: 92.6%"></i><em style="left: 3.9%"></em>', html)   # lo medido y la raya de lo esperado
        for texto in ("sáb 05/12 y dom 06/12", CRITERIOS, "La raya marca lo esperado.",
                      "La unidad es el puesto de la rueda", "71 %", "se esperaba 3 %", "−28 puntos",
                      '<h4 class="sc-grupo">A mirar <b>2</b></h4>'):
            self.assertIn(texto, html, texto)
        self.assertNotIn("Críticas <b>", html)

    def test_las_criticas_van_primero_en_rojo_y_la_raya_es_el_limite(self):
        html = self.correr("htmlUnidadesRotativa(p)", p=panel(u=unidades(unidad(5), critica(7))))
        self.assertEqual(re.findall(r'<span class="sc-uni-num">(\d+)</span>', html), ["7", "5"])
        self.assertLess(html.index('<h4 class="sc-grupo">Críticas <b>1</b></h4>'),
                        html.index('<h4 class="sc-grupo">A mirar <b>1</b></h4>'))
        self.assertIn('<div class="sc-uni critica">', html)
        self.assertIn('<b class="sc-uni-chip">Crítica</b>', html)
        # La barra es lo medido (25 de 27, el largo común) y la raya, el límite (15 de 27) y no lo esperado.
        self.assertIn('<div class="sc-uni-fila critica">', html)
        self.assertIn('<i style="width: 92.6%"></i><em style="left: 55.6%"></em>', html)
        for texto in ("límite 15 % · se esperaba 3 %", "La raya marca lo esperado (en lo crítico, el límite)"):
            self.assertIn(texto, html, texto)
        self.assertNotIn("−0 puntos", html)                       # por eso no perdió puntos: no se dice «−0»

    def test_una_critica_sin_puntaje_se_ve_igual_con_una_raya_en_lugar_de_los_puntos(self):
        html = self.correr("htmlUnidadesRotativa(p)", p=panel(u=unidades(critica(7, puntaje=None))))
        self.assertIn('<div class="sc-uni-puntaje"><b>—</b>', html)

    def test_sin_puestos_aparte_ni_hablar_de_colores_porque_la_unidad_es_el_puesto(self):
        html = self.correr("htmlUnidadesRotativa(p)", p=panel())
        self.assertNotIn("sc-uni-donde", html)
        self.assertNotIn("en color", html)
        # Sin nada que aclarar el medio queda vacío, y el puntaje sigue a la derecha.
        self.assertIn('</span></div><div></div><div class="sc-uni-puntaje">', html)

    def test_calculandose_con_problema_sin_nada_o_sin_datos(self):
        self.assertIn("Calculando", self.correr("htmlUnidadesRotativa(p)", p=panel(u=None, calculando=True)))
        self.assertIn("Calculando", self.correr("htmlUnidadesRotativa(p)"))            # todavía no contestó el servidor
        problema = panel(u=unidades(problema="La mayoría de las unidades perdieron puntos."))
        self.assertIn("La mayoría de las unidades", self.correr("htmlUnidadesRotativa(p)", p=problema))
        self.assertIn("Ninguna unidad con fallas", self.correr("htmlUnidadesRotativa(p)", p=panel(u=unidades())))
        self.assertIn("No hay datos de las unidades", self.correr("htmlUnidadesRotativa(p)", p=panel(u=None)))

    def test_los_avisos_del_servidor_van_arriba_y_sin_repetir_que_no_hay_datos(self):
        html = self.correr("htmlUnidadesRotativa(p)", p=panel(u=None, avisos=["Unidades: no se pudo leer la <base>"]))
        self.assertIn("no se pudo leer la &lt;base&gt;", html)
        self.assertNotIn("No hay datos de las unidades", html)
        con = self.correr("htmlUnidadesRotativa(p)", p=panel(avisos=["Faltó un día"]))
        self.assertLess(con.index("Faltó un día"), con.index("sc-uni-num"))

    def test_si_la_cuenta_no_puede_marcar_ninguna_por_la_configuracion_lo_dice(self):
        html = self.correr("htmlUnidadesRotativa(p)", p=panel(config="El factor está en 0: nada puntúa."))
        self.assertIn("nada puntúa", html)

    def test_se_ven_todas_por_muchas_que_sean(self):
        html = self.correr("htmlUnidadesRotativa(p)", p=panel(u=unidades(*[unidad(n) for n in range(1, 81)])))
        self.assertEqual(len(re.findall(r'class="sc-uni-num"', html)), 80)
        self.assertNotIn(" más</p>", html)

    def test_cuantas_hay_son_todas_las_de_la_lista_y_sin_numero_si_no_se_sabe(self):
        self.assertEqual(self.correr("cuantasUnidades(p)", p=panel(u=unidades(unidad(1), critica(2)))), 2)
        # Un servidor sin reiniciar todavía corta la lista y dice cuántas quedaron afuera: no se pierden de la cuenta.
        vieja = panel(u=dict(unidades(unidad(1), unidad(2)), otras=3))
        self.assertEqual(self.correr("cuantasUnidades(p)", p=vieja), 5)
        self.assertIn("y 3 más", self.correr("htmlUnidadesRotativa(p)", p=vieja))
        self.assertEqual(self.correr("cuantasUnidades(p)", p=panel(u=unidades())), 0)
        self.assertIsNone(self.correr("cuantasUnidades(p)"))
        self.assertIsNone(self.correr("cuantasUnidades(p)", p=panel(u=unidades(problema="x"))))
        self.assertIsNone(self.correr("cuantasUnidades(p)", p=panel(u=None, calculando=True)))

    def test_los_puestos_a_mirar_son_los_de_las_unidades_de_la_lista(self):
        r = self.correr("Object.keys(puestosAMirar(p)).map(Number)", p=panel())
        self.assertEqual(sorted(r), [5, 40])
        self.assertEqual(self.correr("Object.keys(puestosAMirar(p))", p=panel(u=None, calculando=True)), [])
        self.assertEqual(self.correr("Object.keys(puestosAMirar(p))"), [])

    def test_el_renglon_de_la_unidad_dice_cual_es_y_por_que(self):
        p = panel(u=unidades(unidad(5, motivos=["Bloqueos −28", "<b>x</b>"])))
        self.assertEqual(self.correr("lineaUnidad(p.unidades.lista[0])", p=p),
                         "🔧 Unidad 5 a mirar: Bloqueos −28 · &lt;b&gt;x&lt;/b&gt;")
        self.assertEqual(self.correr("lineaUnidad(p.unidades.lista[0])", p=panel(u=unidades(critica(7)))),
                         "🔧 Unidad 7 con falla crítica: Deslizamientos 25 % (límite 15 %)")

    def test_lo_que_viene_del_servidor_va_escapado(self):
        u = unidad(5, perdidas=[perdida(nombre="<s>n", obs_texto="<s>o", esp_texto="<s>e", lugar="<s>l"),
                                dict(sobre_el_limite(), limite_texto="<s>m")])
        html = self.correr("htmlUnidadesRotativa(p)", p=panel(u=unidades(u, texto="<s>t", criterios="<s>c")))
        for crudo in ("<s>n", "<s>o", "<s>e", "<s>l", "<s>t", "<s>m", "<s>c"):
            self.assertNotIn(crudo, html, crudo)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaRuedaMarcaLasUnidades(unittest.TestCase):
    def dibujo(self, vacas, p):
        filas = [[v[c] for c in rueda.COLUMNAS] for v in vacas]
        codigo = "\n".join([
            "const raiz = { 'data-theme': 'dark' };",
            "const document = { documentElement: { getAttribute: n => raiz[n] ?? null }, getElementById: () => ({}) };",
            FORMATO,
            f"let ordenoData = {json.dumps({'columns': rueda.COLUMNAS, 'rows': filas, 'terminadas': []})};",
            guion("rotativa_dibujo.js"), guion("unidades_dibujo.js"),
            "const idx = Object.fromEntries(ordenoData.columns.map((c, i) => [c, i]));",
            "const porPuesto = Object.fromEntries(ordenoData.rows.map(r => [r[idx.posicion], r]));",
            f"const p = {json.dumps(p)};",
            "console.log(JSON.stringify(dibujoRueda(porPuesto, idx, null, puestosAMirar(p))));",
        ])
        r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return ET.fromstring(json.loads(r.stdout))

    def marcas(self, raiz):
        return {int(g.get("data-unidad")): g for g in rueda.clase(raiz, "g", "unidad-mirar")}

    def plazas(self, raiz):
        return {int(p.get("data-puesto")): p for p in rueda.clase(raiz, "path", "plaza")}

    def test_la_marca_va_en_el_puesto_de_la_unidad_tenga_o_no_una_vaca(self):
        marcas = self.marcas(self.dibujo([rueda.vaca(5, 3456)], panel()))
        self.assertEqual(sorted(marcas), [5, 40])

    def test_la_marca_dice_cual_es_y_por_que_y_va_por_dentro_de_los_puestos(self):
        marcas = self.marcas(self.dibujo([], panel()))
        titulo = marcas[5].find("title")
        self.assertIn("Unidad 5 a mirar: Bloqueos", rueda.texto(titulo))
        circulo = marcas[5].find("circle")
        radio = ((float(circulo.get("cx")) - rueda.CENTRO) ** 2 + (float(circulo.get("cy")) - rueda.CENTRO) ** 2) ** 0.5
        self.assertLess(radio, 250)                          # por dentro del aro de las vacas
        self.assertGreater(radio, 215)                       # sin pisar la lista del centro
        self.assertIn("🔧", rueda.texto(marcas[5]))

    def test_la_de_una_critica_va_en_rojo_y_las_otras_en_amarillo(self):
        marcas = self.marcas(self.dibujo([], panel(u=unidades(critica(7), unidad(5)))))
        self.assertEqual(marcas[7].find("circle").get("fill"), "var(--critical)")
        self.assertEqual(marcas[5].find("circle").get("fill"), "var(--warning)")
        self.assertIn("Unidad 7 con falla crítica", rueda.texto(marcas[7].find("title")))

    def test_el_titulo_del_puesto_tambien_lo_dice(self):
        plazas = self.plazas(self.dibujo([rueda.vaca(5, 3456)], panel()))
        self.assertIn("Unidad 5 a mirar", rueda.texto(plazas[5].find("title")))
        self.assertIn("Unidad 40 a mirar", rueda.texto(plazas[40].find("title")))
        self.assertNotIn("Unidad", rueda.texto(plazas[6].find("title")))

    def test_sin_unidades_a_mirar_la_rueda_queda_como_siempre(self):
        raiz = self.dibujo([rueda.vaca(5, 3456)], None)
        self.assertEqual(self.marcas(raiz), {})
        self.assertNotIn("Unidad", rueda.texto(self.plazas(raiz)[5].find("title")))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaLeyenda(unittest.TestCase):
    def test_la_leyenda_dice_que_significa_la_llave(self):
        codigo = "\n".join([
            "const raiz = { 'data-theme': 'dark' }; const el = {};",
            "const document = { documentElement: { getAttribute: n => raiz[n] ?? null }, getElementById: () => el };",
            FORMATO, "let ordenoData = null;", guion("rotativa_dibujo.js"), "pintarLeyendaRotativa();",
            "console.log(JSON.stringify(el.innerHTML));"])
        r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("🔧 unidad a mirar", json.loads(r.stdout))


# El mundo de la tablet (las unidades contestan de su propia cola, `colaUnidades`), con el reloj a mano y los toques que van
# directo a un elemento.
MUNDO_UNIDADES = MUNDO + r"""
let reloj = 1765200000000;
Date.now = () => reloj;
const tocarEn = async (id, objetivo) => { els[id].oyentes.click({ target: objetivo }); await asentar(); };
"""


def contesta(cuerpo, status=200):
    return {"status": status, "cuerpo": cuerpo}


class Tablet(unittest.TestCase):
    ESTADO = ("const de = id => document.getElementById(id);\n"
              "console.log(JSON.stringify({ rueda: html('rueda'), lista: html('lista'), unidades: html('unidades'),"
              " nVacas: texto('n-vacas'), nUnidades: texto('n-unidades'), claseN: de('n-unidades').className,"
              " nOculto: de('n-unidades').hidden, vistaVacas: !de('vista-vacas').hidden,"
              " vistaUnidades: !de('vista-unidades').hidden, tabVacas: de('tab-vacas').className,"
              " tabUnidades: de('tab-unidades').className, pedidos, pedidosUnidades, espera: pendientes(),"
              " resumen: texto('resumen'), subio: de('tab-unidades').subio ?? null }));")

    def correr(self, respuestas, de_unidades, despues="", tambo="ponderosa", simulacion=False):
        config = {"pantalla": "revision", "tambo": tambo, "simulacion": simulacion, "puestos": 80, "salir": True}
        codigo = [MUNDO_UNIDADES, "for (const id of ['vista-unidades', 'n-unidades']) {"
                  " els[id] = elemento(id); els[id].hidden = true; }",
                  f"colaRespuestas.push(...{json.dumps(respuestas)});",
                  f"colaUnidades.push(...{json.dumps(de_unidades)});",
                  f"window.CONFIG_TABLET = {json.dumps(config)};"]
        codigo += [guion(n) for n in ("rotativa_dibujo.js", "unidades_dibujo.js", "historial_vaca.js", "rotativa_tablet.js")]
        codigo.append("(async () => {\nawait asentar();\n" + despues + "\n" + self.ESTADO + "\n})();")
        r = subprocess.run([NODE, "-"], input="\n".join(codigo), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaTabletDeLaRotativa(Tablet):
    VACAS = [vaca(5, 3456, tratamiento="Sí", tratamiento_det="Mastitis"), vaca(7, 3458)]

    def test_pide_las_unidades_del_tambo_las_marca_en_la_rueda_y_las_cuenta_en_la_pestania(self):
        r = self.correr([respuesta(self.VACAS)], [contesta(panel())], tambo="lamartina_local")
        self.assertEqual(r["pedidosUnidades"], ["/api/rotativa/unidades?tambo=lamartina_local"])
        self.assertIn('data-unidad="5"', r["rueda"])
        self.assertIn('data-unidad="40"', r["rueda"])
        self.assertEqual((r["nUnidades"], r["claseN"], r["nOculto"]), ("2", "hay", False))
        self.assertEqual(r["nVacas"], "1")
        self.assertIn('<span class="sc-uni-num">40</span>', r["unidades"])
        # La tarjeta de la vaca que está en una unidad que falla lo dice.
        self.assertIn("🔧 Unidad 5 a mirar", r["lista"])
        # Arranca en las vacas para revisar.
        self.assertEqual((r["vistaVacas"], r["vistaUnidades"]), (True, False))

    def test_tocando_la_pestania_se_ven_las_unidades_y_volviendo_las_vacas(self):
        r = self.correr([respuesta(self.VACAS)], [contesta(panel())], despues="await tocarEn('tab-unidades', {});")
        self.assertEqual((r["vistaVacas"], r["vistaUnidades"]), (False, True))
        self.assertIn("activa", r["tabUnidades"])
        self.assertNotIn("activa", r["tabVacas"])
        r = self.correr([respuesta(self.VACAS)], [contesta(panel())],
                        despues="await tocarEn('tab-unidades', {}); await tocarEn('tab-vacas', {});")
        self.assertEqual((r["vistaVacas"], r["vistaUnidades"]), (True, False))
        self.assertIn("activa", r["tabVacas"])

    def test_tocar_la_llave_en_la_rueda_abre_las_unidades_y_no_una_ficha(self):
        r = self.correr([respuesta(self.VACAS)], [contesta(panel())], despues=
                        "await tocarEn('rueda', { closest: sel => sel === '[data-unidad]' ? { dataset: { unidad: '5' } }"
                        " : null });")
        self.assertEqual((r["vistaVacas"], r["vistaUnidades"]), (False, True))
        self.assertEqual(len(r["pedidos"]), 1)

    def test_con_la_pantalla_angosta_la_lista_de_unidades_sube_hasta_arriba(self):
        # Con la tablet parada la lista va debajo de la rueda: si no sube, al tocar la llave no se ve que haya pasado nada.
        # Al costado (pantalla ancha) ya está a la vista y la página no se mueve.
        for ancho, donde in ((768, "start"), (1280, "nearest")):
            with self.subTest(ancho=ancho):
                r = self.correr([respuesta(self.VACAS)], [contesta(panel())], despues=
                                f"window.innerWidth = {ancho};"
                                "els['tab-unidades'].scrollIntoView = function (o) { this.subio = o.block; };"
                                "await tocarEn('rueda', { closest: sel => sel === '[data-unidad]'"
                                " ? { dataset: { unidad: '5' } } : null });")
                self.assertEqual(r["subio"], donde)

    def test_tocar_otra_parte_de_la_rueda_no_cambia_de_pestania(self):
        r = self.correr([respuesta(self.VACAS)], [contesta(panel())],
                        despues="await tocarEn('rueda', { closest: () => null });")
        self.assertEqual((r["vistaVacas"], r["vistaUnidades"]), (True, False))

    def test_mientras_el_servidor_calcula_vuelve_a_preguntar_a_los_cinco_segundos(self):
        r = self.correr([respuesta(self.VACAS)], [contesta(panel(u=None, calculando=True))])
        self.assertIn("Calculando", r["unidades"])
        self.assertEqual(sorted(r["espera"]), [5000, 8000])
        self.assertTrue(r["nOculto"])

    def test_cuando_termina_de_calcular_aparecen(self):
        r = self.correr([respuesta(self.VACAS)], [contesta(panel(u=None, calculando=True)), contesta(panel())], despues=
                        "const i = temporizadores.findIndex(t => t && t.ms === 5000);\n"
                        "const t = temporizadores[i]; temporizadores[i] = null; t.fn(); await asentar();")
        self.assertEqual(len(r["pedidosUnidades"]), 2)
        self.assertIn('data-unidad="5"', r["rueda"])
        self.assertEqual(r["espera"], [8000])

    def test_no_las_vuelve_a_pedir_en_cada_refresco_de_la_rueda(self):
        r = self.correr([respuesta(self.VACAS), respuesta(self.VACAS), respuesta(self.VACAS)],
                        [contesta(panel()), contesta(panel(u=unidades()))],
                        despues="reloj += 8000; await disparar(); const antes = pedidosUnidades.length;\n"
                                "reloj += 60000; await disparar();")
        self.assertEqual(len(r["pedidos"]), 3)
        self.assertEqual(len(r["pedidosUnidades"]), 2)                 # una al abrir y otra al pasar el minuto
        self.assertNotIn("data-unidad", r["rueda"])                    # y lo nuevo se ve

    def test_si_un_pedido_falla_quedan_las_que_ya_estaban(self):
        r = self.correr([respuesta(self.VACAS), respuesta(self.VACAS)], [contesta(panel())],
                        despues="reloj += 60000; await disparar();")
        self.assertEqual(len(r["pedidosUnidades"]), 2)
        self.assertIn('data-unidad="5"', r["rueda"])
        self.assertIn('<span class="sc-uni-num">5</span>', r["unidades"])

    def test_si_nunca_contestaron_dice_el_motivo_y_la_rueda_anda_igual(self):
        r = self.correr([respuesta(self.VACAS)], [])
        self.assertIn("Sin conexión", r["unidades"])
        self.assertIn("<svg", r["rueda"])
        self.assertIn("1 vaca para revisar", r["resumen"])
        self.assertEqual(r["espera"], [8000])

    def test_con_la_pantalla_apagada_no_las_pide(self):
        r = self.correr([respuesta(self.VACAS), respuesta(self.VACAS)], [contesta(panel()), contesta(panel())],
                        despues="document.visibilityState = 'hidden'; reloj += 60000; await disparar();")
        self.assertEqual(len(r["pedidosUnidades"]), 1)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaWebDeLaRotativa(unittest.TestCase):
    """La parte de la web: pedir las unidades, mostrarlas (todas en una sección) y marcarlas en la rueda."""

    VACAS = [rueda.vaca(5, 3456), rueda.vaca(7, 3458)]

    def correr(self, pasos, de_unidades=(), vacas=None, incidencias=None):
        html = leer("templates", "index.html")
        bloque = re.search(r"^// --- Unidades con fallas \(rotativa\).*?^// --- Fin de las unidades con fallas \(rotativa\)\n",
                           html, re.M | re.S)
        self.assertIsNotNone(bloque, "falta el bloque de las unidades de la rotativa en la web")
        columnas = rueda.COLUMNAS + ["desliz", "recoloc", "bloqueos", "patadas"]
        filas = [[v[c] for c in rueda.COLUMNAS] + list((incidencias or {}).get(v["posicion"], (0, 0, 0, 0)))
                 for v in (self.VACAS if vacas is None else vacas)]
        datos = {"columns": columnas, "rows": filas, "terminadas": [], "modo": "vivo", "ordenando": True,
                 "momento": "2026-12-06 07:15:00"}
        codigo = "\n".join([
            "const els = {};",
            "const elemento = () => ({ innerHTML: '', hidden: false, querySelectorAll: () => [], addEventListener() {} });",
            "const document = { documentElement: { getAttribute: () => 'dark' },",
            "  getElementById: id => els[id] || (els[id] = elemento()) };",
            "const html = id => (els[id] || { innerHTML: '' }).innerHTML;",
            "let reloj = 1765200000000; Date.now = () => reloj;",
            "let tamboActual = 'ponderosa';",
            "const pedidos = [], cola = [];",
            "async function pedirJSON(url) { pedidos.push(url); const r = cola.shift();",
            "  if (!r) throw new Error('Sin conexión con el servidor.');",
            "  return r.retener ? new Promise(listo => lentas.push(() => listo(r.cuerpo))) : r.cuerpo; }",
            "const lentas = [];",
            "const soltar = async () => { lentas.splice(0).forEach(f => f()); await asentar(); };",
            "const asentar = async () => { for (let i = 0; i < 20; i++) await null; };",
            "let renderizadas = 0; function renderRotativa() { renderizadas++; }",
            "function esGrafica() { return true; }",
            f"cola.push(...{json.dumps(list(de_unidades))});",
            FORMATO,
            f"let ordenoData = {json.dumps(datos)};",
            guion("rotativa_dibujo.js"), guion("unidades_dibujo.js"), bloque.group(0),
            rueda.funcion(html, "function incidenciasTotal("), rueda.funcion(html, "function pintarResumenIncidencias("),
            rueda.funcion(html, "function renderRotativaDetalle("),
            "(async () => {\n" + pasos + "\n})();"])
        r = subprocess.run([NODE, "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    ESTADO = ("console.log(JSON.stringify({ unidades: html('rot-unidades'), resumen: html('rotativa-resumen'),"
              " pedidos, renderizadas, marcados: Object.keys(puestosAMirar(rotUnidades)).map(Number) }));")

    def test_pide_las_unidades_del_tambo_las_muestra_y_vuelve_a_dibujar_la_rueda(self):
        r = self.correr("await cargarUnidadesRotativa();\n" + self.ESTADO, de_unidades=[{"cuerpo": panel()}])
        self.assertEqual(r["pedidos"], ["/api/rotativa/unidades?tambo=ponderosa"])
        self.assertIn('<span class="sc-uni-num">40</span>', r["unidades"])
        self.assertEqual(sorted(r["marcados"]), [5, 40])
        self.assertEqual(r["renderizadas"], 1)

    def test_no_las_vuelve_a_pedir_antes_de_un_minuto_ni_antes_de_cinco_segundos_si_estan_calculandose(self):
        listas = [{"cuerpo": panel()}, {"cuerpo": panel()}]
        r = self.correr("await cargarUnidadesRotativa(); reloj += 59000; await cargarUnidadesRotativa();\n" + self.ESTADO,
                        de_unidades=listas)
        self.assertEqual(len(r["pedidos"]), 1)
        r = self.correr("await cargarUnidadesRotativa(); reloj += 61000; await cargarUnidadesRotativa();\n" + self.ESTADO,
                        de_unidades=listas)
        self.assertEqual(len(r["pedidos"]), 2)
        calculando = [{"cuerpo": panel(u=None, calculando=True)}, {"cuerpo": panel()}]
        r = self.correr("await cargarUnidadesRotativa(); reloj += 4000; await cargarUnidadesRotativa();\n" + self.ESTADO,
                        de_unidades=calculando)
        self.assertEqual(len(r["pedidos"]), 1)
        self.assertIn("Calculando", r["unidades"])
        r = self.correr("await cargarUnidadesRotativa(); reloj += 6000; await cargarUnidadesRotativa();\n" + self.ESTADO,
                        de_unidades=calculando)
        self.assertEqual(len(r["pedidos"]), 2)
        self.assertIn('<span class="sc-uni-num">5</span>', r["unidades"])

    def test_al_cambiar_de_tambo_no_se_ven_las_del_anterior_ni_llegan_tarde(self):
        r = self.correr(
            "await cargarUnidadesRotativa();\n"
            "tamboActual = 'lamartina_local';\n"
            "const pidiendo = cargarUnidadesRotativa(); const mientras = html('rot-unidades');\n"
            "await pidiendo;\n"
            "console.log(JSON.stringify({ mientras, pedidos, marcados: Object.keys(puestosAMirar(rotUnidades)) }));",
            de_unidades=[{"cuerpo": panel()}, {"cuerpo": panel(u=unidades())}])
        self.assertNotIn("sc-uni-num", r["mientras"])
        self.assertEqual(r["pedidos"][1], "/api/rotativa/unidades?tambo=lamartina_local")
        self.assertEqual(r["marcados"], [])
        # La respuesta del tambo anterior que llega después no pisa nada.
        r = self.correr(
            "const vieja = cargarUnidadesRotativa(); tamboActual = 'lamartina_local';\n"
            "await cargarUnidadesRotativa(); await soltar(); await vieja;\n" + self.ESTADO,
            de_unidades=[{"cuerpo": panel(), "retener": True}, {"cuerpo": panel(u=unidades())}])
        self.assertEqual(r["marcados"], [])
        self.assertIn("Ninguna unidad con fallas", r["unidades"])

    def test_si_falla_dice_el_motivo_y_si_ya_tenia_las_deja(self):
        r = self.correr("await cargarUnidadesRotativa();\n" + self.ESTADO)
        self.assertIn("Sin conexión", r["unidades"])
        r = self.correr("await cargarUnidadesRotativa(); reloj += 61000; await cargarUnidadesRotativa();\n" + self.ESTADO,
                        de_unidades=[{"cuerpo": panel()}])
        self.assertIn('<span class="sc-uni-num">5</span>', r["unidades"])
        self.assertEqual(sorted(r["marcados"]), [5, 40])

    def test_las_tarjetas_de_los_puestos_dicen_si_su_unidad_falla(self):
        r = self.correr(
            "await cargarUnidadesRotativa();\n"
            "const idx = Object.fromEntries(ordenoData.columns.map((c, i) => [c, i]));\n"
            "const porPuesto = Object.fromEntries(ordenoData.rows.map(r => [r[idx.posicion], r]));\n"
            "renderRotativaDetalle(porPuesto, idx, 5, 7);\n"
            "console.log(JSON.stringify({ detalle: html('rotativa-detalle') }));",
            de_unidades=[{"cuerpo": panel(u=unidades(unidad(5), unidad(6)))}])
        tarjetas = r["detalle"].split('<div class="puesto-card')[1:]
        self.assertEqual(len(tarjetas), 3)
        self.assertIn("🔧 Unidad 5 a mirar", tarjetas[0])
        self.assertIn("🔧 Unidad 6 a mirar", tarjetas[1])                 # sin vaca, pero la unidad se avisa igual
        self.assertNotIn("🔧", tarjetas[2])

    def test_las_criticas_se_ven_en_la_misma_seccion_con_sus_fechas_y_sin_decir_hoy(self):
        r = self.correr("await cargarUnidadesRotativa();\n" + self.ESTADO,
                        de_unidades=[{"cuerpo": panel(u=unidades(critica(7), unidad(5)))}])
        self.assertEqual(re.findall(r'<span class="sc-uni-num">(\d+)</span>', r["unidades"]), ["7", "5"])
        self.assertIn('Críticas <b>1</b>', r["unidades"])
        self.assertIn("sáb 05/12 y dom 06/12", r["unidades"])
        self.assertNotIn("hoy", r["unidades"])
        self.assertEqual(sorted(r["marcados"]), [5, 7])

    def test_la_linea_de_las_incidencias_da_los_totales_sin_armar_otra_lista_de_puestos(self):
        # Antes decía además «revisar: puestos …» con otro criterio: lo que falla se mira en un solo lugar.
        r = self.correr(
            "const idx = Object.fromEntries(ordenoData.columns.map((c, i) => [c, i]));\n"
            "const porPuesto = Object.fromEntries(ordenoData.rows.map(r => [r[idx.posicion], r]));\n"
            "pintarResumenIncidencias(porPuesto, idx, 80);\n" + self.ESTADO,
            incidencias={5: (40, 2, 3, 1), 7: (1, 0, 0, 0)})
        self.assertIn("41 deslizamientos · 2 recolocaciones · 3 bloqueos · 1 patadas", r["resumen"])
        self.assertNotIn("revisar", r["resumen"].lower())


class LaPaginaDeLaWeb(unittest.TestCase):
    def test_tiene_la_parte_de_unidades_y_la_pide_al_cargar_el_ordeno(self):
        html = leer("templates", "index.html")
        self.assertIn('id="rot-unidades-card"', html)
        self.assertIn('<div id="rot-unidades" class="sc-lista">', html)
        # Una sola sección: las alarmas críticas y las unidades a mirar ya no son dos tarjetas.
        self.assertNotIn("alarmas-unidades", html)
        self.assertNotIn("Alarmas críticas de unidades", html)
        self.assertNotIn("UMBRAL_DESLIZ_PCT", html)
        self.assertIn("Unidades con fallas", html[html.index('id="rot-unidades-card"'):html.index('id="incidentes-dia-card"')])
        self.assertIn('id="rot-ir-criterios"', html)
        self.assertIn("cargarUnidadesRotativa()", rueda.funcion(html, "async function cargarOrdeno("))
        self.assertIn("puestosAMirar(rotUnidades)", rueda.funcion(html, "function renderRotativa("))
        self.assertIn("lineaUnidad(", rueda.funcion(html, "function renderRotativaDetalle("))
        self.assertNotIn("de los ordeños del día, por puesto", html)


if __name__ == "__main__":
    unittest.main()
