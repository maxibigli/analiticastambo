# -*- coding: utf-8 -*-
"""La sala convencional dibujada (`static/js/sala_dibujo.js`): la espina con sus dos lados y la fosa, y las listas de lo que
hay que atender. Lo usan la web y la tablet de la sala.

Pedido del martes 08/12/2026: «los mismos tipos de datos que mostramos en la rotativa […] vacas que no se identificaron y
unidades que pueden estar teniendo problemas, vacas que no se pueden ordeñar, vacas lerdas, todas identificadas».

El JavaScript REAL se ejecuta con Node junto al de la rotativa, del que reusa las alarmas, los avisos y la tarjeta.

    C:/Python314/python.exe -X utf8 -m unittest tests.test_sala_dibujo -v
"""
import json
import os
import re
import shutil
import subprocess
import unittest

from tests.test_rotativa_tablets_js import MUNDO

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or next((n for n in (r"C:\Program Files\nodejs\node.exe", "/usr/bin/node") if os.path.exists(n)), None)

# Lo que pone cada página y usan las partes compartidas.
FORMATO = (
    "const fmt = n => typeof n === 'number' ? n.toLocaleString('es-AR', {maximumFractionDigits: 1}) : (n ?? '');\n"
    "const escHtml = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')"
    ".replace(/\"/g, '&quot;').replace(/'/g, '&#39;');")

# Las columnas de /api/sala (las de `sala_convencional.sql_sala_vivo`, más las incidencias y el nombre del rodeo).
COLUMNAS = ["lado", "puesto", "bloque", "rp", "grupo", "dias", "produccion_kg", "reproductivo", "diagnostico",
            "tratamiento_det", "droga_dosis", "fin_tratamiento", "retiro_leche", "no_faenar", "scc", "conductividad",
            "ultimo_parto", "ult_tratamiento", "ult_tratamiento_fecha", "esperada_kg", "a_baja", "a_cond", "a_sangre",
            "a_retirada", "posicion", "permiso", "tratamiento", "descartar", "apartar", "real_kg", "aviso_accion",
            "aviso_diag", "aviso_trat", "aviso_fin_retiro", "sin_id", "dur_seg", "terminado", "desliz", "patadas",
            "bloqueos", "recoloc", "ordenos_dia", "ordenos_con_desliz", "ordenos_con_bloqueo", "unidad_de_chips",
            "grupo_nombre"]


def vaca(puesto, rp, lado=None, **otros):
    kg = otros.pop("kg", 14.0)
    f = {c: None for c in COLUMNAS}
    f.update(lado=lado or (1 if puesto <= 4 else 2), puesto=puesto, posicion=puesto, bloque=1, rp=rp, grupo=7, dias=120,
             produccion_kg=kg, real_kg=kg, esperada_kg=15.0, reproductivo="Preñada", scc=90, conductividad=80,
             a_baja=0, a_cond=0, a_sangre=0, a_retirada=0, permiso="OK", tratamiento="No", descartar=0, apartar="",
             sin_id=0, dur_seg=280, terminado=1, desliz=0, patadas=0, bloqueos=0, recoloc=0, ordenos_dia=3,
             ordenos_con_desliz=0, ordenos_con_bloqueo=0, grupo_nombre="Rodeo 3")
    f.update(otros)
    return f


def grilla(vacas, lados=2, por_lado=4, **otros):
    d = {"modo": "vivo", "momento": "2026-12-03 22:40:00", "en_vivo": True, "ordenando": True, "hace": "recién",
         "vacas": len(vacas), "columns": COLUMNAS, "rows": [[v[c] for c in COLUMNAS] for v in vacas],
         "config": {"lados": lados, "puestos_por_lado": por_lado, "ventana_vivo_min": 20}, "truncated": False}
    d.update(otros)
    return d


def perdida_bloqueos(puntos, obs, obs_texto, lugar):
    """Una pérdida de puntos de una unidad, como la manda /api/sala/panel."""
    return {"medida": "bloqueos", "nombre": "Bloqueos", "puntos": puntos, "obs": obs, "esp": 3.0, "obs_texto": obs_texto,
            "esp_texto": "3 %", "lugar": lugar}


def panel(**otros):
    """Como contesta /api/sala/panel."""
    p = {
        "turno": {"inicio": "2026-12-03T18:13:00", "fin": "2026-12-03T22:55:00", "texto": "jue 03/12 a las 18:13",
                  "dia": "2026-12-03", "ordenos": 947, "vacas": 947, "kg": 12345.5, "pct_esperado": 97,
                  "duracion_min": 286, "vacas_por_hora": 198},
        "anterior": {"texto": "mié 02/12 a las 17:59", "vacas": 956, "kg": 12800.0, "duracion_min": 281,
                     "vacas_por_hora": 204, "a_esta_altura": 940},
        "rodeos": [{"grupo": 7, "nombre": "Rodeo 3", "hechas": 200, "anterior": 250},
                   {"grupo": 8, "nombre": "Rodeo 5", "hechas": 120, "anterior": 118}],
        "sin_identificar": {"cantidad": 2, "pct": 0.2, "lados": {"1": 2},
                            "lista": [{"hora": "22:31", "lado": 1, "puesto": 3, "kg": 11.2},
                                      {"hora": "19:02", "lado": 1, "puesto": 2, "kg": None}]},
        "lerdas": {"motivo": None, "mediana_seg": 284, "umbral_seg": 426, "cantidad": 2, "lista": [
            {"rp": 111, "lado": 1, "puesto": 1, "seg": 550, "veces": 1.9, "kg": 14.0, "hora": "22:30", "rodeo": "Rodeo 3"},
            {"rp": 999, "lado": 2, "puesto": 6, "seg": 610, "veces": 2.1, "kg": 20.1, "hora": "18:40", "rodeo": None}]},
        "restricciones": {
            "no_ordenar": [{"rp": 222, "rodeo": "Rodeo 3", "motivo": "Mastitis | Antibiótico", "hasta": "sáb 05/12",
                            "paso": None}],
            "descartar": [{"rp": 111, "rodeo": "Rodeo 3", "motivo": None, "hasta": "vie 04/12",
                           "paso": {"lado": 1, "puesto": 1, "hora": "22:30"}}],
            "tratar": [{"rp": 111, "rodeo": "Rodeo 3", "motivo": "Cojera", "paso": {"lado": 1, "puesto": 1, "hora": "22:30"}}],
            "liberar": [{"rp": 333, "rodeo": "Rodeo 5", "motivo": None, "paso": None}]},
        "momento": "2026-12-03 22:40:00", "hace": "recién", "en_vivo": True, "ordenando": True,
        "rutina": {"score": 82, "detalle": [{"clave": "identificacion", "label": "Vacas identificadas", "valor": 98.0,
                                             "info": "98 %"}],
                   "hallazgos": ["El lado 2 tardó 6 min en cambiar de mangada a las 20:14."]},
        "unidades": {"lista": [{"unidad": 3, "puestos": [5, 6], "marcar": [6], "puntaje": 72,
                                "motivos": ["Bloqueos −28 · 71 % (se esperaba 3 %) · solo el puesto 6"],
                                "perdidas": [perdida_bloqueos(28, 71.0, "71 %", "solo el puesto 6")]}],
                     "otras": 1, "problema": None, "texto": "mar 02/12 y mié 03/12"},
        "unidades_calculando": False, "restricciones_calculando": False, "problema_config": None, "avisos": [],
    }
    p.update(otros)
    return p


def leer(*partes) -> str:
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


class Dibujo(unittest.TestCase):
    """Corre `expresion` con los datos cargados como `d` y `p`, y devuelve lo que imprime."""

    def correr(self, expresion, d=None, p=None, modo_ordeno=None):
        codigo = [
            "const raiz = { 'data-theme': 'dark' };",
            "const document = { documentElement: { getAttribute: n => raiz[n] ?? null }, getElementById: () => ({}) };",
            FORMATO,
            f"let ordenoData = {json.dumps(modo_ordeno)};",
            leer("static", "js", "rotativa_dibujo.js"),
            leer("static", "js", "unidades_dibujo.js"),
            leer("static", "js", "sala_dibujo.js"),
            f"const d = {json.dumps(d if d is not None else grilla([]))};",
            f"const p = {json.dumps(p)};",
            f"console.log(JSON.stringify({expresion}));",
        ]
        r = subprocess.run([NODE, "-"], input="\n".join(codigo), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def puestos(self, html):
        """{número de puesto: su botón o caja entera}."""
        return {int(m.group(2)): m.group(0) for m in
                re.finditer(r'<(button|div)[^>]*data-puesto="(\d+)"[^>]*>.*?</\1>', html, re.S)}


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaEspina(Dibujo):
    def test_dos_lados_con_la_fosa_en_el_medio_y_cada_puesto_en_su_lugar(self):
        html = self.correr("dibujoSala(d, null)", d=grilla([vaca(1, 111), vaca(6, 222)]))
        lado1, fosa, lado2 = html.index('class="lado lado-1"'), html.index('class="fosa"'), html.index('class="lado lado-2"')
        self.assertTrue(lado1 < fosa < lado2)
        self.assertEqual(sorted(self.puestos(html)), [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertIn(">111<", self.puestos(html)[1])
        self.assertIn(">222<", self.puestos(html)[6])
        self.assertIn("--n: 4", html)

    def test_con_muchos_puestos_por_lado_puede_partirse_en_dos_filas(self):
        html = self.correr("dibujoSala(d, null)", d=grilla([], por_lado=30))
        self.assertIn("--n: 30", html)
        self.assertIn("--medio: 15", html)
        self.assertEqual(len(self.puestos(html)), 60)

    def test_solo_los_puestos_con_vaca_se_pueden_tocar(self):
        html = self.correr("dibujoSala(d, null)", d=grilla([vaca(2, 111), vaca(7, 0, sin_id=1)]))
        self.assertEqual(sorted(int(x) for x in re.findall(r'data-p="(\d+)"', html)), [2, 7])

    def test_la_vaca_sin_identificar_se_ve_como_tal(self):
        puesto = self.puestos(self.correr("dibujoSala(d, null)", d=grilla([vaca(3, 0, sin_id=1)])))[3]
        self.assertIn('class="puesto-sala sinid titila"', puesto)
        self.assertIn(">?<", puesto)
        self.assertIn("var(--sinid)", puesto)

    def test_la_sin_identificar_titila_aunque_ademas_tenga_una_alarma(self):
        # Pedido del 08/12/2026: «estaria bueno que la vaca sin identificar titile».
        vacas = [vaca(1, 111), vaca(2, 0, sin_id=1, a_sangre=1), vaca(3, 0, sin_id=1)]
        puestos = self.puestos(self.correr("dibujoSala(d, null)", d=grilla(vacas)))
        self.assertEqual([n for n, s in sorted(puestos.items()) if "titila" in s], [2, 3])      # ni las otras ni los vacíos
        css = leer("static", "css", "sala.css")
        self.assertRegex(css, r"\.puesto-sala\.titila\s*\{[^}]*animation:")
        # Con las animaciones apagadas en el equipo queda quieta (la regla de toda la app), también en la tablet.
        self.assertRegex(css, r"prefers-reduced-motion[^{]*\{\s*[^{}]*\.titila\s*\{\s*animation:\s*none")

    def test_un_numero_de_cinco_cifras_achica_la_letra_para_entrar_en_el_puesto(self):
        # Medido el 08/12/2026: con 5 cifras el número quedaba 14 a 22 % más ancho que el puesto.
        puestos = self.puestos(self.correr("dibujoSala(d, null)", d=grilla([vaca(1, 12345), vaca(2, 1234), vaca(3, 123456)])))
        self.assertIn(">12345<", puestos[1])
        self.assertIn("--digitos: 5", puestos[1])
        self.assertIn("--digitos: 6", puestos[3])
        self.assertNotIn("--digitos", puestos[2])                      # hasta 4 cifras la letra no cambia
        self.assertRegex(leer("static", "css", "sala.css"), r"\.ps-rp\s*\{[^}]*font-size:[^;}]*var\(--digitos, 4\)")

    def test_el_color_de_cada_puesto_sigue_la_prioridad_de_la_rotativa(self):
        vacas = [vaca(1, 101),                                             # sin novedad
                 vaca(2, 102, permiso="NO ordeñar"),                       # no se puede ordeñar
                 vaca(3, 103, a_retirada=1),                               # solo el equipo
                 vaca(4, 104, tratamiento="Sí"),
                 vaca(5, 105, kg=5.0),                                     # terminó dando mucho menos de lo esperado
                 vaca(6, 106, kg=5.0, terminado=0),                        # sin hora de retiro: no se sabe si es baja
                 vaca(7, 0, sin_id=1, a_sangre=1),                         # la sangre manda aunque no tenga número
                 vaca(8, 0, sin_id=1, kg=1.0, esperada_kg=30.0)]           # al comodín no se le calcula «baja»
        html = self.correr("dibujoSala(d, null)", d=grilla(vacas))
        clases = {n: re.search(r'class="puesto-sala (\w+)', s).group(1) for n, s in self.puestos(html).items()}
        self.assertEqual(clases, {1: "ok", 2: "alarma", 3: "retirada", 4: "atencion", 5: "alarma", 6: "ok", 7: "alarma",
                                  8: "sinid"})

    def test_el_puesto_se_llena_segun_los_kg_contra_lo_esperado(self):
        p = self.puestos(self.correr("dibujoSala(d, p)", d=grilla([
            vaca(1, 11, kg=7.5), vaca(2, 12, kg=15.0), vaca(3, 13, kg=None), vaca(4, 0, kg=5.0)])))
        self.assertIn("--lleno: 50%", p[1])
        self.assertIn("a-medias", p[1])
        for n in (2, 3, 4):                       # llegó, todavía sin kg, y sin identificar (no hay esperado)
            with self.subTest(puesto=n):
                self.assertNotIn("--lleno", p[n])

    def test_las_marcas_de_cada_puesto(self):
        vacas = [vaca(1, 111, permiso="NO ordeñar", descartar=1, aviso_accion="Tratar", dur_seg=500),
                 vaca(2, 112, dur_seg=500, terminado=0),                   # sin retiro real no es lerda
                 vaca(3, 113, dur_seg=300)]
        html = self.correr("dibujoSala(d, p)", d=grilla(vacas), p=panel())
        puestos = self.puestos(html)
        for marca in ("noordenar", "aparte", "aviso tratar", "lerda"):
            self.assertIn(f'class="insignia {marca}"', puestos[1], marca)
        self.assertNotIn("lerda", puestos[2])
        self.assertNotIn("lerda", puestos[3])
        # La unidad que falla se marca en su puesto, aunque ahora no tenga vaca.
        self.assertIn('class="insignia unidad"', puestos[6])
        self.assertNotIn('class="insignia unidad"', puestos[5])

    def test_sin_el_panel_la_sala_se_dibuja_igual(self):
        html = self.correr("dibujoSala(d, null)", d=grilla([vaca(1, 111, dur_seg=900)]))
        self.assertNotIn("lerda", html)
        self.assertIn(">111<", html)

    def test_una_vaca_en_un_puesto_que_no_entra_en_la_forma_configurada_no_se_pierde(self):
        html = self.correr("dibujoSala(d, null)", d=grilla([vaca(11, 111, lado=2)]))
        self.assertIn("1 vaca en un puesto que no entra", html)
        self.assertIn("RP 111", html)

    def test_la_leyenda_nombra_los_colores_y_las_marcas(self):
        html = self.correr("leyendaSala()")
        for texto in ("sin identificar", "alarma", "tratamiento", "no ordeñar", "leche aparte", "lerda", "unidad a mirar"):
            self.assertIn(texto, html.lower(), texto)

    def test_la_rotativa_no_cambia_su_criterio_de_baja(self):
        # Una fila de la rotativa no dice si terminó: en vivo y ordeñando, 5 de 20 kg no es «baja»; en la sesión, sí.
        fila = "bajaProduccion([5, 20, 0], { real_kg: 0, esperada_kg: 1, a_baja: 2 }).baja"
        self.assertFalse(self.correr(fila, modo_ordeno={"modo": "vivo", "ordenando": True}))
        self.assertTrue(self.correr(fila, modo_ordeno={"modo": "sesion"}))
        # Las «recién terminadas» traen la hora en `terminado` (no 0 o 1): sigue valiendo el modo de la pantalla.
        terminada = ("bajaProduccion({ real_kg: 5, esperada_kg: 20, a_baja: 0, terminado: '2026-12-05 10:00:00' },"
                     " { real_kg: 'real_kg', esperada_kg: 'esperada_kg', a_baja: 'a_baja', terminado: 'terminado' }).baja")
        self.assertFalse(self.correr(terminada, modo_ordeno={"modo": "vivo", "ordenando": True}))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class ComoVaElTurno(Dibujo):
    def test_las_cifras_del_turno_contra_el_comparable(self):
        html = self.correr("cifrasTurno(p)", p=panel())
        for texto in ("947", "12.345,5", "97 %", "198", "82", "mié 02/12 a las 17:59", "940"):
            self.assertIn(texto, html, texto)
        self.assertNotRegex(html.lower(), r"\bayer\b|\bhoy\b")

    def test_con_el_ordeno_terminado_compara_contra_el_total_del_anterior(self):
        html = self.correr("cifrasTurno(p)", p=panel(ordenando=False, en_vivo=False))
        self.assertNotIn("a esta altura", html)
        self.assertIn("el mié 02/12 a las 17:59: <b>956</b>", html)

    def test_sin_turno_anterior_ni_puntaje_no_inventa(self):
        html = self.correr("cifrasTurno(p)", p=panel(anterior=None, rutina=None))
        self.assertNotIn("a esta altura", html)
        self.assertIn("—", html)

    def test_cada_rodeo_con_lo_que_lleva_y_lo_del_turno_anterior(self):
        html = self.correr("rodeosTurno(p)", p=panel())
        self.assertIn("Rodeo 3", html)
        self.assertIn("200 de 250", html)
        self.assertIn("120 de 118", html)
        self.assertIn("width: 80%", html)
        self.assertIn("width: 100%", html)          # pasó a las del turno anterior: la barra no se sale

    def test_a_la_vista_dice_contra_que_se_compara_cada_rodeo(self):
        # En una tablet no hay mouse: un «185 de 178» sin explicación a la vista no se entiende.
        a_la_vista = lambda marcado: re.sub(r"<[^>]*>", " ", marcado)
        self.assertIn("Vacas por rodeo que ya pasaron, de las que pasaron en el ordeño del mié 02/12 a las 17:59",
                      a_la_vista(self.correr("rodeosTurno(p)", p=panel())))
        sin = a_la_vista(self.correr("rodeosTurno(p)", p=panel(anterior=None)))
        self.assertIn("Vacas por rodeo que ya pasaron", sin)
        self.assertNotIn("de las que pasaron", sin)

    def test_sin_ordenos_lo_dice(self):
        self.assertIn("No hay ordeños", self.correr("cifrasTurno(p)", p={"turno": None, "avisos": []}))


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LasListas(Dibujo):
    GRILLA = grilla([vaca(1, 111, permiso="NO ordeñar", aviso_accion="Tratar"), vaca(2, 112),
                     vaca(3, 0, sin_id=1), vaca(5, 113, a_sangre=1)])

    def lista(self, tab, p=None, d=None):
        return self.correr(f"listaSala('{tab}', d, p)", d=d or self.GRILLA, p=p or panel())

    def test_las_alarmas_de_las_vacas_que_estan_en_la_sala_las_urgentes_primero(self):
        html = self.lista("alarmas")
        self.assertEqual([int(x) for x in re.findall(r'data-p="(\d+)"', html)], [1, 5])
        self.assertIn("Sin permiso de ordeño", html)
        self.assertIn("Sangre en leche", html)

    def test_las_lerdas_con_cuanto_tardaron(self):
        html = self.lista("lerdas")
        for texto in ("9:10", "1,9", "RP 111", "10:10", "RP 999", "4:44", "7:06"):
            self.assertIn(texto, html, texto)
        # La 111 sigue en el puesto 1: se abre con lo de ahora. La 999 ya se fue: solo su historial.
        self.assertRegex(html, r'data-p="1"')
        self.assertRegex(html, r'data-rp="999"')

    def test_si_no_se_puede_saber_cuales_son_lerdas_dice_por_que(self):
        p = panel(lerdas={"motivo": "Todavía hay pocos ordeños terminados.", "mediana_seg": None, "umbral_seg": None,
                          "cantidad": None, "lista": []})
        self.assertIn("Todavía hay pocos ordeños terminados.", self.lista("lerdas", p=p))

    def test_las_sin_identificar_con_hora_lado_y_puesto(self):
        html = self.lista("sinid")
        for texto in ("22:31", "Lado 1", "puesto 3", "11,2 kg", "19:02"):
            self.assertIn(texto, html, texto)

    def test_las_que_no_se_ordenan_las_de_leche_aparte_y_las_de_tratar(self):
        html = self.lista("manejo")
        for texto in ("No ordeñar", "Leche aparte", "Tratar", "Liberar", "RP 222", "sáb 05/12", "Mastitis | Antibiótico",
                      "Todavía no pasó", "Pasó 22:30 · puesto 1"):
            self.assertIn(texto, html, texto)

    def test_sin_las_marcas_leidas_dice_que_las_esta_leyendo(self):
        p = panel()
        del p["restricciones"]
        p["restricciones_calculando"] = True
        self.assertIn("Leyendo", self.lista("manejo", p=p))

    def test_cada_unidad_es_una_tarjeta_con_la_unidad_adelante_y_lo_medido_en_barras(self):
        # Pedido del 08/12/2026: «mas grafica, foco en la unidad y los valores en forma lineal como la rutina».
        html = self.lista("unidades")
        self.assertIn('<span class="sc-uni-num">3</span>', html)
        self.assertIn('<span class="sc-uni-puesto">5</span>', html)
        self.assertIn('<span class="sc-uni-puesto falla">6</span>', html)          # el puesto donde se ve la falla
        self.assertRegex(html, r'class="sc-uni-puntaje"><b>72</b>')
        self.assertIn('<i style="width: 92.6%"></i><em style="left: 3.9%"></em>', html)   # lo medido y la raya de lo esperado
        for texto in ("Unidad", "Bloqueos", "71 %", "se esperaba 3 %", "−28 puntos", "solo el puesto 6", "La raya",
                      "mar 02/12 y mié 03/12", "1 más"):
            self.assertIn(texto, html, texto)

    def test_la_misma_medida_usa_la_misma_escala_en_todas_las_tarjetas(self):
        p = panel()
        p["unidades"]["lista"].append({"unidad": 4, "puestos": [4, 8], "marcar": [4, 8], "puntaje": 80, "motivos": ["x"],
                                       "perdidas": [perdida_bloqueos(20, 35.5, "36 %", "en los dos puestos")]})
        anchos = re.findall(r'<i style="width: ([\d.]+)%"></i>', self.lista("unidades", p=p))
        self.assertEqual(anchos, ["92.6", "46.3"])

    def test_sin_el_detalle_para_las_barras_muestra_el_motivo_escrito(self):
        # Un `git pull` sin reiniciar deja la pantalla nueva con el servidor de antes, que manda solo `motivos`.
        p = panel()
        del p["unidades"]["lista"][0]["perdidas"]
        html = self.lista("unidades", p=p)
        self.assertIn('<span class="sc-uni-num">3</span>', html)
        self.assertIn("Bloqueos −28", html)

    def test_unidades_calculandose_o_con_problema(self):
        self.assertIn("Calculando", self.lista("unidades", p=panel(unidades=None, unidades_calculando=True)))
        sin_dato = panel(unidades={"lista": [], "otras": 0, "problema": "La mayoría de las unidades perdieron puntos.",
                                   "texto": "mar 02/12 y mié 03/12"})
        self.assertIn("La mayoría de las unidades", self.lista("unidades", p=sin_dato))

    def test_cuantas_hay_en_cada_pestania(self):
        r = self.correr("contarPestanias(d, p)", d=self.GRILLA, p=panel())
        self.assertEqual(r, {"alarmas": 2, "lerdas": 2, "sinid": 2, "manejo": 2, "unidades": 2})
        r = self.correr("contarPestanias(d, null)", d=self.GRILLA)
        self.assertEqual(r["lerdas"], None)

    def test_las_pestanias_con_su_cantidad_y_sin_numero_lo_que_todavia_no_se_leyo(self):
        html = self.correr("pestaniasSala('lerdas', contarPestanias(d, p))", d=self.GRILLA, p=panel())
        self.assertRegex(html, r'class="sc-tab activa" data-tab="lerdas"')
        for texto in ("Alarmas", "Lerdas", "Sin ID", "No ordeñar y tratar", "Unidades"):
            self.assertIn(texto, html)
        sin = self.correr("pestaniasSala('alarmas', contarPestanias(d, null))", d=self.GRILLA)
        self.assertRegex(sin, r'data-tab="lerdas">Lerdas</button>')

    def test_en_el_ultimo_ordeno_completo_cuenta_la_ultima_vaca_de_cada_puesto(self):
        # Sin «En vivo» llegan todas las vacas del ordeño: varias por puesto. La sala, la lista de alarmas y la ficha
        # tienen que hablar de la misma, la última.
        d = grilla([vaca(1, 111, bloque=1, a_sangre=1), vaca(1, 333, bloque=3), vaca(2, 222, bloque=3, a_sangre=1)],
                   modo="sesion")
        r = self.correr("[salaVisible(d).rows.map(f => f[indiceDe(d).rp]).sort(), conAlarma(d).map(x => x.f[indiceDe(d).rp]),"
                        " puestoDe(d, 111), puestoDe(d, 333)]", d=d)
        self.assertEqual(r, [[222, 333], [222], None, 1])

    def test_sin_ordenos_cada_lista_lo_dice_y_no_que_esta_leyendo(self):
        p = {"turno": None, "avisos": []}
        for tab in ("lerdas", "sinid", "manejo", "unidades"):
            html = self.lista(tab, p=p)
            self.assertIn("No hay ordeños", html, tab)
            self.assertNotIn("Leyendo", html, tab)
        self.assertIn("No hay ordeños", self.correr("rutinaSala(p)", p=p))

    def test_lo_que_viene_de_delpro_va_escapado(self):
        p = panel()
        p["restricciones"]["no_ordenar"][0].update(rodeo="<s>r</s>", motivo='<img src=x onerror="a()">')
        p["unidades"]["lista"][0]["motivos"] = ["<b>x</b>"]
        p["unidades"]["lista"][0]["perdidas"][0].update(nombre="<s>n", obs_texto="<s>o", esp_texto="<s>e", lugar="<s>l")
        d = grilla([vaca(1, 111, tratamiento="Sí", tratamiento_det="<i>y</i>", grupo_nombre="<u>z</u>")])
        html = self.lista("manejo", p=p, d=d) + self.lista("unidades", p=p, d=d) + self.correr(
            "dibujoSala(d, p) + ahoraSala(1, d.rows[0], indiceDe(d), p)", d=d, p=p)
        for crudo in ("<s>r", "<img", "<b>x", "<i>y", "<u>z", "<s>n", "<s>o", "<s>e", "<s>l"):
            self.assertNotIn(crudo, html, crudo)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaRutinaYLaVacaDeAhora(Dibujo):
    def test_el_puntaje_de_la_rutina_con_los_hallazgos(self):
        html = self.correr("rutinaSala(p)", p=panel())
        self.assertIn("82", html)
        self.assertIn("cambiar de mangada", html)
        self.assertIn("Vacas identificadas", html)

    def test_la_ficha_de_la_vaca_dice_lo_de_este_ordeno(self):
        d = grilla([vaca(1, 111, dur_seg=550, descartar=1, tratamiento="Sí", tratamiento_det="Mastitis")])
        html = self.correr("ahoraSala(1, d.rows[0], indiceDe(d), p)", d=d, p=panel())
        for texto in ("RP 111", "Rodeo 3", "14 kg", "Mastitis", "Leche aparte", "Lerda", "9:10"):
            self.assertIn(texto, html, texto)
        self.assertNotIn("Grupo 7", html)          # el rodeo se nombra como en DelPro

    def test_la_ficha_de_una_vaca_en_un_puesto_con_unidad_a_mirar_lo_avisa(self):
        d = grilla([vaca(6, 111, lado=2)])
        html = self.correr("ahoraSala(6, d.rows[0], indiceDe(d), p)", d=d, p=panel())
        self.assertIn("Unidad 3", html)
        self.assertIn("Bloqueos", html)

    def test_los_contadores_sumados_dicen_de_que_unidad_son(self):
        d = grilla([vaca(5, 111, lado=2, desliz=3, bloqueos=1, unidad_de_chips=1)])
        html = self.correr("ahoraSala(5, d.rows[0], indiceDe(d), {})", d=d)
        self.assertRegex(html, r"unidad 1:</span> <span class=\"chip ambar\">desliz ×3")

    def test_con_cualquiera_de_los_contadores_se_nombra_la_unidad(self):
        for contador in ("patadas", "bloqueos", "recoloc"):
            with self.subTest(contador=contador):
                d = grilla([vaca(5, 111, lado=2, unidad_de_chips=1, **{contador: 2})])
                self.assertIn("unidad 1:", self.correr("ahoraSala(5, d.rows[0], indiceDe(d), {})", d=d))

    def test_sin_contadores_o_sin_unidad_compartida_no_se_nombra_ninguna(self):
        for vacas in ([vaca(1, 111, unidad_de_chips=1)], [vaca(1, 111, desliz=3)]):
            html = self.correr("ahoraSala(1, d.rows[0], indiceDe(d), {})", d=grilla(vacas))
            self.assertNotIn("unidad", html.lower())

    def test_la_sin_identificar_muestra_lo_que_midio_el_equipo(self):
        d = grilla([vaca(3, 0, sin_id=1, kg=11.2, conductividad=120)])
        html = self.correr("ahoraSala(3, d.rows[0], indiceDe(d), p)", d=d, p=panel())
        self.assertIn("Sin identificar", html)
        self.assertIn("11,2 kg", html)
        self.assertIn("120", html)
        self.assertNotIn("Grupo", html)


@unittest.skipUnless(NODE, "hace falta node para correr el JavaScript de la pantalla")
class LaPantallaEnVivo(unittest.TestCase):
    """`pintarSalaEnVivo` pone cada parte en su lugar. La usan la web y la tablet, con los mismos ids."""

    PARTES = ("sala-cifras", "sala-rodeos", "sala-grafica", "sala-leyenda", "sala-pestanias", "sala-lista", "sala-rutina",
              "sala-avisos")

    def correr(self, pasos, d=None, p=None):
        codigo = [MUNDO, FORMATO, "let ordenoData = null;", leer("static", "js", "rotativa_dibujo.js"),
                  leer("static", "js", "unidades_dibujo.js"), leer("static", "js", "sala_dibujo.js"),
                  f"const d = {json.dumps(d)};", f"const p = {json.dumps(p)};",
                  f"const todo = () => Object.fromEntries({json.dumps(list(self.PARTES))}.map(id => [id, html(id)]));", pasos]
        r = subprocess.run([NODE, "-"], input="\n".join(codigo), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def pintar(self, d, p, pestania="alarmas", error=None, error_sala=None):
        return self.correr(f"pintarSalaEnVivo({{ d, panel: p, pestania: {json.dumps(pestania)}, errorPanel: {json.dumps(error)},"
                           f" errorSala: {json.dumps(error_sala)} }});console.log(JSON.stringify(todo()));", d=d, p=p)

    def test_cada_parte_queda_en_su_lugar(self):
        r = self.pintar(grilla([vaca(1, 111)]), panel(), pestania="lerdas")
        self.assertIn("947", r["sala-cifras"])
        self.assertIn("Rodeo 3", r["sala-rodeos"])
        self.assertIn('data-puesto="1"', r["sala-grafica"])
        self.assertIn(">111<", r["sala-grafica"])
        self.assertIn("sin identificar", r["sala-leyenda"])
        self.assertIn('class="sc-tab activa" data-tab="lerdas"', r["sala-pestanias"])
        self.assertIn("RP 999", r["sala-lista"])
        self.assertIn("cambiar de mangada", r["sala-rutina"])
        self.assertEqual(r["sala-avisos"], "")

    def test_solo_reescribe_lo_que_cambio(self):
        # Cada 8 segundos llega lo mismo: si se reescribiera, la lista volvería arriba mientras se la está leyendo.
        r = self.correr(
            "pintarSalaEnVivo({ d, panel: p, pestania: 'lerdas' });\n"
            "els['sala-lista'].innerHTML = 'MARCA';\n"
            "pintarSalaEnVivo({ d, panel: p, pestania: 'lerdas' });\n"
            "const igual = html('sala-lista');\n"
            "pintarSalaEnVivo({ d, panel: p, pestania: 'sinid' });\n"
            "console.log(JSON.stringify({ igual, otra: html('sala-lista') }));", d=grilla([vaca(1, 111)]), p=panel())
        self.assertEqual(r["igual"], "MARCA")
        self.assertIn("22:31", r["otra"])

    def test_mientras_llegan_los_datos_dice_que_esta_leyendo(self):
        r = self.pintar(None, None)
        for parte in ("sala-cifras", "sala-grafica", "sala-lista"):
            self.assertIn("Leyendo", r[parte], parte)
        for parte in ("sala-rodeos", "sala-avisos"):
            self.assertEqual(r[parte], "", parte)

    def test_si_el_panel_fallo_dice_por_que(self):
        r = self.pintar(grilla([vaca(1, 111)]), None, error="No se pudo leer la base de datos: <x>")
        self.assertIn("No se pudo leer la base de datos: &lt;x&gt;", r["sala-cifras"])
        self.assertNotIn("Leyendo el ordeño", r["sala-cifras"])
        self.assertIn(">111<", r["sala-grafica"])
        # Con lo último bueno a la vista, el motivo va con los avisos.
        r = self.pintar(grilla([vaca(1, 111)]), panel(), error="No se pudo leer la base de datos: <x>")
        self.assertIn("947", r["sala-cifras"])
        self.assertIn("No se pudo leer la base de datos: &lt;x&gt;", r["sala-avisos"])

    def test_si_la_sala_no_se_pudo_leer_no_queda_leyendo_para_siempre(self):
        r = self.pintar(None, panel(), error_sala="La contraseña de la base está <mal>")
        self.assertIn("La contraseña de la base está &lt;mal&gt;", r["sala-grafica"])
        self.assertNotIn("Leyendo", r["sala-lista"])
        self.assertIn("947", r["sala-cifras"])

    def test_los_avisos_del_panel_se_ven(self):
        r = self.pintar(grilla([]), panel(avisos=["Las marcas se leyeron el <ayer>"]))
        self.assertIn("Las marcas se leyeron el &lt;ayer&gt;", r["sala-avisos"])


if __name__ == "__main__":
    unittest.main()
