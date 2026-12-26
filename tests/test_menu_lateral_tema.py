"""El menú lateral de `templates/index.html`: un árbol claro, con íconos propios, que sigue el tema de la app (07/12/2026).

SECCIÓN (rótulo chico) > PÁGINA (ícono de línea + nombre) > PESTAÑA (lista con una guía vertical). Desde el 26/12/2026 (diseño
nuevo aprobado por el tambo) es azul marino en los dos temas, con la página abierta en el azul DeLaval. Estas pruebas cuidan:
  * que todo se lea en los dos temas (contraste WCAG CALCULADO, no a ojo): 4,5:1 el texto y los rótulos, 3:1 los íconos y la marca
    de «dónde estoy», y que el logo no se pierda sobre el fondo oscuro;
  * que ninguna regla del menú escriba un color a mano (todo sale de las variables `--side-*`: un color escrito a mano se ve bien en
    un tema y mal en el otro), que cada variable usada esté definida y que no vuelvan las líneas sueltas;
  * que cada página del menú tenga su ícono en el juego de `templates/_menu_iconos.html` (y ningún emoji), que el juego esté bien
    hecho (24×24, sin colores propios, sin símbolos sobrantes) y que la página se dibuje con él;
  * lo que hace el árbol accesible: foco visible, `aria-current` / `aria-expanded`, movimiento reducido y filas altas para el dedo.

La parte visual (cómo queda al lado de las tarjetas, en celular, al pasar el mouse) se mira en el navegador; esto evita que un
cambio futuro deje el menú blanco sobre la pantalla oscura, con letras que no se leen o con una página sin ícono.

    C:\\Python314\\python.exe -X utf8 -m unittest tests.test_menu_lateral_tema -v
"""
import pagina_web
import os
import re
import tempfile
import threading
import unicodedata
import unittest
from unittest import mock

with mock.patch.object(threading.Thread, "start", lambda self: None):
    import app

import auth

RAIZ = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")
SELECTOR_DEL_MENU = re.compile(r"\.sidebar(?!-fondo)|\.nav-(?:item|grupo|sub|chev|ico)")
OSCURO_DEL_MENU = ':root[data-theme="dark"] .sidebar {'
BOTON_DEL_MENU = re.compile(r'<button class="nav-item" data-pagina="(\w+)">(.*?)</button>')
ICONO_DE_LA_PAGINA = '<svg class="nav-ico" aria-hidden="true"><use href="#i-%s"/></svg><span>'
FORMAS = ("path", "rect", "circle", "line", "polyline", "polygon", "ellipse")


def leer(*ruta: str) -> str:
    with open(os.path.join(RAIZ, *ruta), encoding="utf-8") as f:
        return f.read()


def fuente_index() -> str:
    return pagina_web.fuente()


def juego_de_iconos() -> str:
    """`_menu_iconos.html` sin su comentario de Jinja (que cita nombres de ejemplo)."""
    return re.sub(r"\{#.*?#\}", "", leer("templates", "_menu_iconos.html"), flags=re.S)


def simbolos() -> dict:
    """{id: contenido} de cada <symbol> del juego de íconos."""
    return {i: c for i, c in re.findall(r'<symbol id="(i-[\w-]+)"[^>]*>(.*?)</symbol>', juego_de_iconos(), flags=re.S)}


def botones_del_menu() -> list:
    """[(página, contenido del botón)] tal como están escritos en la plantilla."""
    return BOTON_DEL_MENU.findall(fuente_index())


def sin_comentarios(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def estilo_index() -> str:
    f = fuente_index()
    return sin_comentarios(f[f.index("<style>") + 7:f.index("</style>")])


def cuerpo(css: str, abre: str) -> str:
    """El contenido de la regla que empieza en `abre` (hasta su `}`)."""
    i = css.index(abre) + len(abre)
    return css[i:css.index("}", i)]


def variables(texto: str) -> dict:
    return {n: v.strip() for n, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", texto)}


def reglas(css: str) -> list:
    """(selector, cuerpo) de cada regla sin reglas adentro; las de un @media salen sueltas."""
    return [(s.strip(), c) for s, c in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def reglas_del_menu() -> list:
    return [(s, c) for s, c in reglas(estilo_index()) if SELECTOR_DEL_MENU.search(s)]


def tokens(tema: str) -> dict:
    """Las variables de `lactia-tokens.css` que valen en ese tema (el oscuro redefine encima del claro)."""
    css = sin_comentarios(leer("static", "css", "lactia-tokens.css"))
    claro = variables(cuerpo(css, ":root {"))
    if tema == "claro":
        return claro
    return {**claro, **variables(cuerpo(css, ':root[data-theme="dark"] {'))}


def valor(v: str, mapa: dict, visto: tuple = ()) -> str:
    """Resuelve `var(--x)` hasta llegar a un valor concreto."""
    m = re.fullmatch(r"var\((--[\w-]+)\)", v.strip())
    if not m:
        return v.strip()
    n = m.group(1)
    assert n not in visto, "variable circular: " + n
    return valor(mapa[n], mapa, visto + (n,))


def menu(tema: str) -> dict:
    """Las variables `--side-*` del menú en ese tema, ya resueltas a colores."""
    css = estilo_index()
    base = variables(cuerpo(css, ".sidebar {"))
    if tema == "oscuro":
        base = {**base, **variables(cuerpo(css, OSCURO_DEL_MENU))}
    mapa = {**tokens(tema), **base}
    return {n: valor(v, mapa) for n, v in base.items()}


def canales(hexa: str) -> list:
    h = hexa.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def luminancia(hexa: str) -> float:
    r, g, b = (c / 255 for c in canales(hexa))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contraste(a: str, b: str) -> float:
    mayor, menor = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (mayor + 0.05) / (menor + 0.05)


def aclarar(hexa: str, factor: float) -> str:
    """Lo que hace `filter: brightness(factor)`: multiplica cada canal sRGB."""
    return "#" + "".join("%02x" % min(255, round(c * factor)) for c in canales(hexa))


class TestMenuSigueElTema(unittest.TestCase):
    def test_el_menu_es_azul_marino_en_los_dos_temas(self):
        """Diseño aprobado el 26/12/2026. En oscuro baja un tono, para despegarse del fondo de la página."""
        for tema in ("claro", "oscuro"):
            fondo = menu(tema)["--side-bg"]
            r, g, b = canales(fondo)
            self.assertLess(luminancia(fondo), 0.05, "%s: %s" % (tema, fondo))
            self.assertTrue(b > r and b > g, "%s: %s no es azul" % (tema, fondo))
        self.assertLess(luminancia(menu("oscuro")["--side-bg"]), luminancia(menu("claro")["--side-bg"]))

    def test_la_pagina_abierta_va_en_el_azul_de_la_marca(self):
        for tema in ("claro", "oscuro"):
            self.assertEqual(menu(tema)["--side-activo"].lower(), "#0072ce")

    def test_el_texto_se_lee_en_los_dos_temas(self):
        for tema in ("claro", "oscuro"):
            m = menu(tema)
            # La página abierta y la que tiene el mouse se escriben con el tono fuerte.
            for texto, fondos in (("--side-fg", ("--side-bg", "--side-hover")),
                                  ("--side-fg-fuerte", ("--side-bg", "--side-hover", "--side-activo"))):
                for fondo in fondos:
                    with self.subTest(tema=tema, texto=texto, fondo=fondo):
                        c = contraste(m[texto], m[fondo])
                        self.assertGreaterEqual(c, 4.5, "%s sobre %s da %.2f:1 en %s" % (m[texto], m[fondo], c, tema))

    def test_los_rotulos_de_seccion_se_leen(self):
        """El rótulo chico (y el de la sección donde se está, en color de acento) es texto: 4,5:1 sobre el fondo del menú."""
        for tema in ("claro", "oscuro"):
            m = menu(tema)
            for rotulo in ("--side-tenue", "--side-acento"):
                with self.subTest(tema=tema, rotulo=rotulo):
                    c = contraste(m[rotulo], m["--side-bg"])
                    self.assertGreaterEqual(c, 4.5, "%s sobre el fondo da %.2f:1 en %s" % (m[rotulo], c, tema))

    def test_los_iconos_y_la_marca_de_donde_estoy_se_ven(self):
        """Un gráfico necesita 3:1: el ícono en reposo, el ícono acentuado (al pasar el mouse y en la página activa) y la marca."""
        for tema in ("claro", "oscuro"):
            m = menu(tema)
            casos = [("--side-icono", "--side-bg"), ("--side-icono", "--side-hover"), ("--side-acento", "--side-bg"),
                     ("--side-acento", "--side-hover"), ("--side-acento", "--side-activo")]
            for ico, fondo in casos:
                with self.subTest(tema=tema, icono=ico, fondo=fondo):
                    c = contraste(m[ico], m[fondo])
                    self.assertGreaterEqual(c, 3.0, "%s sobre %s da %.2f:1 en %s" % (m[ico], m[fondo], c, tema))

    def test_el_resaltado_se_distingue_del_fondo_y_de_la_pagina_activa(self):
        """Si el resaltado de la página activa es igual al fondo (o al del mouse), el menú no dice dónde se está."""
        for tema in ("claro", "oscuro"):
            m = menu(tema)
            with self.subTest(tema=tema):
                self.assertNotEqual(m["--side-hover"].lower(), m["--side-bg"].lower(), "el mouse no se nota en " + tema)
                self.assertNotEqual(m["--side-activo"].lower(), m["--side-bg"].lower(), "la página activa no se nota en " + tema)
                self.assertNotEqual(m["--side-activo"].lower(), m["--side-hover"].lower(), "activa y mouse son iguales en " + tema)

    def test_el_logo_se_ve_sobre_el_marino(self):
        """El trazo del logo es azul oscuro: sin aclararlo se pierde (3:1 es lo que se pide a un gráfico)."""
        trazo = re.search(r'stroke="(#[0-9a-fA-F]{6})"', leer("static", "img", "logo.svg")).group(1)
        for tema in ("claro", "oscuro"):
            m = menu(tema)
            f = re.fullmatch(r"brightness\(([\d.]+)\)", m["--side-logo"])
            self.assertIsNotNone(f, m["--side-logo"])
            self.assertGreaterEqual(contraste(aclarar(trazo, float(f.group(1))), m["--side-bg"]), 3.0)

    def test_la_caravana_se_lee(self):
        for tema in ("claro", "oscuro"):
            t = tokens(tema)
            self.assertGreaterEqual(contraste(t["--lac-caravana-fg"], t["--lac-caravana"]), 7)

    def test_los_textos_de_la_pagina_se_leen_en_los_dos_temas(self):
        for tema in ("claro", "oscuro"):
            t = tokens(tema)
            for texto in ("--lac-fg", "--lac-fg-muted", "--lac-fg-subtle"):
                for fondo in ("--lac-bg", "--lac-surface"):
                    with self.subTest(tema=tema, texto=texto, fondo=fondo):
                        self.assertGreaterEqual(contraste(valor(t[texto], t), valor(t[fondo], t)), 4.5)


class TestSinColoresAMano(unittest.TestCase):
    def test_las_reglas_del_menu_no_escriben_colores_a_mano(self):
        """Fuera de las variables `--side-*`, ninguna regla del menú puede llevar un color (`#0a56a8`): en el otro tema se vería mal."""
        revisadas = 0
        for selector, texto in reglas_del_menu():
            revisadas += 1
            resto = re.sub(r"--[\w-]+\s*:[^;]+;?", "", texto)
            with self.subTest(selector=selector):
                self.assertEqual(HEX.findall(resto), [], "color escrito a mano en " + selector)
        self.assertGreater(revisadas, 20, "no se encontraron las reglas del menú")

    def test_cada_variable_del_menu_que_se_usa_esta_definida(self):
        css = estilo_index()
        usadas = set(re.findall(r"var\((--side-[\w-]+)\)", css))
        definidas = set(menu("claro"))
        self.assertEqual(usadas - definidas, set(), "variables del menú usadas y sin definir")

    def test_el_oscuro_no_define_variables_que_el_claro_no_tenga(self):
        oscuras = set(variables(cuerpo(estilo_index(), OSCURO_DEL_MENU)))
        self.assertEqual(oscuras - set(menu("claro")), set(), "variables que solo existen en el tema oscuro")

    def test_el_menu_no_dibuja_lineas_sueltas(self):
        """Sin rayas entre página y página ni sobre cada sección: el aire alcanza. Solo queda la guía vertical de las pestañas."""
        css = estilo_index()
        self.assertNotRegex(css, r"\.nav-item::after", "volvió la raya de abajo de cada página")
        self.assertNotRegex(css, r"\.nav-subitem\s*\+\s*\.nav-subitem", "volvió la raya entre pestañas")
        for selector, texto in reglas_del_menu():
            with self.subTest(selector=selector):
                self.assertNotRegex(texto, r"border-(top|bottom)\s*:", "raya horizontal en " + selector)
        guia = [t for s, t in reglas_del_menu() if s == ".nav-sub"]
        self.assertTrue(guia and "border-left" in guia[0], "falta la guía vertical de las pestañas (.nav-sub)")

    def test_el_menu_no_se_pisa_con_el_boton_global(self):
        """El `button` global pinta fondo de acento y letra blanca: las tres clases de botón del menú lo anulan."""
        css = estilo_index()
        for clase in (".nav-item", ".nav-grupo-tit", ".nav-subitem"):
            regla = [t for s, t in reglas(css) if s == clase]
            self.assertTrue(regla, "no está la regla " + clase)
            with self.subTest(clase=clase):
                self.assertRegex(regla[0], r"background:\s*transparent", clase + " no anula el fondo del botón global")
                self.assertRegex(regla[0], r"border:\s*none", clase + " no anula el borde del botón global")
                self.assertRegex(regla[0], r"color:\s*var\(--side-", clase + " no anula la letra blanca del botón global")


class TestBarraDeAbajo(unittest.TestCase):
    """En el celular, lo de todos los días va abajo y «Más» abre el menú entero."""

    def test_cada_acceso_lleva_su_permiso_y_solo_se_ve_en_el_celular(self):
        f = fuente_index()
        barra = f[f.index('id="barra-abajo"'):]
        barra = barra[:barra.index("</div>")]
        for pagina in ("dashboard", "tareas", "ordeno"):
            self.assertRegex(barra, r"\{%% if '%s' in paginas_visibles %%\}<button type=\"button\" data-ir=\"%s\">" % (pagina, pagina))
        self.assertIn("data-mas", barra)
        css = estilo_index()
        self.assertIn(".barra-abajo { display: none; }", css)
        self.assertLess(css.index(".barra-abajo { display: none; }"), css.index("@media (max-width: 760px) {\n    .hamburguesa, #ia-estado { display: none; }"))
        impresion = css[css.index("@media print"):]
        self.assertIn(".barra-abajo", impresion[:impresion.index("}")])


class TestIconosDelMenu(unittest.TestCase):
    def test_hay_botones_en_el_menu(self):
        self.assertGreaterEqual(len(botones_del_menu()), 18)

    def test_cada_pagina_del_menu_tiene_su_icono_en_el_juego(self):
        definidos = simbolos()
        for pagina, contenido in botones_del_menu():
            with self.subTest(pagina=pagina):
                self.assertTrue(contenido.startswith(ICONO_DE_LA_PAGINA % pagina),
                                "el botón de %s no empieza con su ícono (#i-%s): %r" % (pagina, pagina, contenido[:90]))
                self.assertIn("i-" + pagina, definidos, "falta el <symbol id=\"i-%s\"> en _menu_iconos.html" % pagina)

    def test_los_botones_del_menu_no_llevan_emoji(self):
        for pagina, contenido in botones_del_menu():
            raros = [c for c in contenido if unicodedata.category(c) in ("So", "Sk", "Cs")]
            with self.subTest(pagina=pagina):
                self.assertEqual(raros, [], "el botón de %s lleva un emoji o símbolo: %r" % (pagina, raros))

    def test_el_juego_de_iconos_no_trae_simbolos_sobrantes(self):
        """Todo símbolo se usa: o es el de una página del menú o es la flecha de plegar (`i-chev`, la dibuja el script)."""
        usados = {"i-" + p for p, _ in botones_del_menu()} | {"i-chev"}
        self.assertEqual(set(simbolos()) - usados, set(), "símbolos que ninguna página usa")
        self.assertIn("i-chev", simbolos())

    def test_cada_icono_esta_bien_hecho(self):
        crudo = juego_de_iconos()
        ids = re.findall(r'<symbol id="(i-[\w-]+)"', crudo)
        self.assertEqual(len(ids), len(set(ids)), "hay íconos con el mismo id")
        for i, forma in simbolos().items():
            with self.subTest(icono=i):
                self.assertRegex(forma, r"<(%s)\b" % "|".join(FORMAS), "el ícono " + i + " no dibuja nada")
        for abre in re.findall(r"<symbol\b[^>]*>", crudo):
            with self.subTest(simbolo=abre):
                self.assertIn('viewBox="0 0 24 24"', abre, "todos los íconos van en una grilla de 24×24")

    def test_los_iconos_no_traen_colores_propios(self):
        """Toman el color del texto (`currentColor`) para seguir el tema: ni `#hex`, ni `fill`/`stroke` con otro valor."""
        crudo = juego_de_iconos()
        self.assertEqual(HEX.findall(crudo), [], "un ícono lleva un color escrito")
        self.assertEqual(re.findall(r"\b(?:rgb|hsl)a?\(", crudo), [])
        for atributo, v in re.findall(r'\b(fill|stroke)="([^"]*)"', crudo):
            self.assertIn(v, ("none", "currentColor"), "%s=\"%s\" no sigue el color del texto" % (atributo, v))

    def test_la_regla_de_los_iconos_los_dibuja_de_linea_con_el_color_del_texto(self):
        regla = [t for s, t in reglas(estilo_index()) if s == ".nav-ico"]
        self.assertTrue(regla, "no está la regla .nav-ico")
        for propiedad in (r"fill:\s*none", r"stroke:\s*currentColor", r"stroke-linecap:\s*round", r"stroke-linejoin:\s*round"):
            self.assertRegex(regla[0], propiedad)

    def test_el_juego_esta_incluido_antes_del_menu(self):
        f = fuente_index()
        incluido = f.find("{% include '_menu_iconos.html' %}")
        self.assertGreater(incluido, 0, "index.html no incluye _menu_iconos.html")
        self.assertLess(incluido, f.index('<nav class="sidebar"'))

    def test_la_flecha_de_plegar_sale_del_juego_de_iconos(self):
        f = fuente_index()
        self.assertIn("#i-chev", f)
        self.assertNotIn('class="nav-chev" aria-hidden="true">▾', f, "volvió la flecha de texto «▾»")


class TestArbolAccesible(unittest.TestCase):
    @staticmethod
    def script_del_arbol() -> str:
        f = fuente_index()
        return f[f.index("(function armarMenuArbol()"):f.index("window.addEventListener('hashchange'")]

    def test_el_script_marca_donde_se_esta_y_si_esta_abierto(self):
        js = self.script_del_arbol()
        for marca in ("aria-current", "aria-expanded", "'con-activa'"):
            with self.subTest(marca=marca):
                self.assertIn(marca, js)

    def test_el_menu_se_corre_solo_para_dejar_a_la_vista_donde_se_esta(self):
        """En una pantalla baja el árbol es más alto que la ventana: la página o pestaña activa no puede quedar escondida."""
        js = self.script_del_arbol()
        self.assertIn("function verLaActiva()", js)
        self.assertIn("sidebar.scrollTop", js, "verLaActiva tiene que mover el scroll del propio menú")
        # `ultimaMarca` es un `let`: tiene que estar declarado antes de la primera vez que `sincronizar()` corre, o falla
        # con un ReferenceError justo al abrir la página (zona muerta temporal), y nadie ve el menú.
        declarada = js.index("let ultimaMarca")
        self.assertLess(declarada, js.index("sincronizar();"), "`ultimaMarca` se declara después de la primera llamada a sincronizar()")
        self.assertLess(declarada, js.index("new MutationObserver(sincronizar)"))
        # Solo se corre cuando cambia la página o la pestaña, no en cada mutación (sería pelearse con el scroll del usuario).
        self.assertIn("marca !== ultimaMarca", js)

    def test_el_menu_es_una_navegacion_con_nombre(self):
        self.assertIn('<nav class="sidebar" id="sidebar" aria-label="Menú principal">', fuente_index())

    def test_el_foco_con_teclado_se_ve_en_las_tres_clases_de_boton(self):
        css = estilo_index()
        for clase in (".nav-item", ".nav-grupo-tit", ".nav-subitem"):
            with self.subTest(clase=clase):
                self.assertIn(clase + ":focus-visible", css)
        enfocadas = [t for s, t in reglas(css) if ".nav-item:focus-visible" in s]
        self.assertTrue(enfocadas and re.search(r"outline:\s*2px solid var\(--side-acento\)", enfocadas[0]))

    @staticmethod
    def bloques(condicion: str) -> list:
        """El contenido de CADA `@media (condicion) { ... }` de la hoja (hay otros bloques iguales, de otras pantallas)."""
        return re.findall(r"@media \(" + re.escape(condicion) + r"\)\s*\{(.*?)\n  \}", estilo_index(), flags=re.S)

    def test_las_filas_son_altas_con_el_dedo(self):
        propios = [b for b in self.bloques("pointer: coarse") if ".nav-item" in b]
        self.assertTrue(propios, "falta el @media (pointer: coarse) del menú")
        minimo = re.search(r"\.nav-item\s*\{[^}]*min-height:\s*(\d+)px", propios[0])
        self.assertIsNotNone(minimo)
        self.assertGreaterEqual(int(minimo.group(1)), 44, "tocar con el dedo pide filas de 44px o más")

    def test_el_movimiento_reducido_apaga_las_transiciones(self):
        propios = [b for b in self.bloques("prefers-reduced-motion: reduce") if ".nav-item" in b]
        self.assertTrue(propios, "falta el @media (prefers-reduced-motion: reduce) del menú")
        for clase in (".nav-item", ".nav-chev", ".nav-subitem"):
            self.assertIn(clase, propios[0])
        self.assertIn("transition: none", propios[0])

    def test_el_menu_del_celular_no_se_sale_de_la_pantalla(self):
        propios = [b for b in self.bloques("max-width: 880px") if ".sidebar {" in b]
        self.assertTrue(propios, "falta el @media (max-width: 880px) del menú deslizable")
        self.assertRegex(propios[0], r"width:\s*min\(\d+px,\s*\d+vw\)")


class TestPaginaDibujada(unittest.TestCase):
    """La página real, dibujada por Flask: el `{% include %}` anda y cada rol ve íconos que existen."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)

        def sin_base(*a, **k):
            raise AssertionError("el menú no debería consultar la base")

        for parche in (mock.patch.object(auth, "_RUTA_USUARIOS", os.path.join(carpeta.name, "usuarios.json")),
                       mock.patch.object(app, "_warmup", lambda *a, **k: None),
                       mock.patch.object(app.db, "run_query", sin_base),
                       mock.patch.dict(app._cache, clear=True)):
            parche.start()
            self.addCleanup(parche.stop)
        auth._intentos_fallidos.clear()
        auth.crear_o_actualizar("jefe", "clave-del-jefe", "admin")
        auth.crear_o_actualizar("tambero", "clave-del-tambero", "operario")

    def pagina(self, usuario: str) -> str:
        c = app.app.test_client()
        c.post("/login", data={"usuario": usuario, "password": "clave-del-" + usuario})
        r = c.get("/")
        self.assertEqual(r.status_code, 200)
        return r.get_data(as_text=True)

    def test_cada_rol_ve_su_menu_con_iconos_que_existen(self):
        cantidades = {}
        for usuario in ("jefe", "tambero"):
            html = self.pagina(usuario)
            definidos = set(re.findall(r'<symbol id="(i-[\w-]+)"', html))
            self.assertIn("i-chev", definidos)
            nav = html[html.index('<nav class="sidebar"'):html.index("</nav>")]
            botones = re.findall(r'<button class="nav-item"', nav)
            usados = re.findall(r'<svg class="nav-ico" aria-hidden="true"><use href="#(i-[\w-]+)"/></svg>', nav)
            with self.subTest(usuario=usuario):
                self.assertTrue(botones, "el menú de %s quedó vacío" % usuario)
                self.assertEqual(len(usados), len(botones), "hay páginas del menú sin ícono")
                self.assertEqual(set(usados) - definidos, set(), "íconos usados y sin definir")
                self.assertNotIn("▾", nav)
            cantidades[usuario] = len(botones)
        self.assertGreater(cantidades["jefe"], cantidades["tambero"], "el administrador ve más páginas que el operario")


if __name__ == "__main__":
    unittest.main()
