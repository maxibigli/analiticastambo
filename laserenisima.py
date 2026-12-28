# -*- coding: utf-8 -*-
"""Integración con La Serenísima / Mastellone (pmpl-laserenisima.com.ar):
datos físicos OFICIALES del comprador por entrega — litros, grasa, proteínas,
UFC y temperatura.

Cada tambo tiene lo suyo (usuario, contraseña y número de tambo), cargado en
⚙ Configuración › Usina láctea; sin usuario ni contraseña propios, se usan
las variables LASER_USUARIO / LASER_PASSWORD del servidor (nunca en el código).
Ver `conexion`. El número nunca se adivina: es el que define de quién es la leche.

Estructura verificada a mano (2026-07-23, con el tambo 1565, La Ponderosa):
  - Login: POST a pages/publico/login2.aspx con
    WebUsersLogin2$cmbLoggingType=Propietario,
    WebUsersLogin2$login$UserName / WebUsersLogin2$login$Password.
  - Datos: GET directo (sin postback previo) a los iframes de la página
    "Datos Físicos":
      Pages/DatosFisicos/DatosFisicosCuerpoLeft.aspx?idTambo=1565&periodo=actual
        -> tabla[1] (52 filas limpias): Fecha, Fecha Entrega, Estado Sanitario, Litros
           (tabla[0] tiene una fila "blob" de scroll-sync con todo concatenado: NO usar)
      Pages/DatosFisicos/DatosFisicosCuerpoContent.aspx?idTambo=1565&periodo=actual
        -> tabla[0] (52 filas + 1 fila TOTAL al final, excluirla): Grasa, Proteínas,
           S.Útiles, Criosc., Células, U.F.C., Temp., Inhibidor, Aflatox M1, Urea,
           Ring Test, Lactosa, S.Tot, Termo.
  - Verificado: suma de Litros de las 52 filas = 1.200.317, coincide con el total
    mostrado en la página.
"""
import os
import threading

import requests
from bs4 import BeautifulSoup

import comunes

BASE = "https://www.pmpl-laserenisima.com.ar"
LOGIN_URL = BASE + "/pages/publico/login2.aspx"
# Los tambos de `tambos.py` cuyo número ya se conoce (La Ponderosa, en vivo y en la copia local): andan sin cargar nada.
TAMBOS_CONOCIDOS = {"ponderosa": "1565", "ponderosa_local": "1565"}
_DONDE = "Configuración › Usina láctea"

_lock = threading.Lock()


class LaserError(Exception):
    pass


def elegida(tambo: str, cfg: dict) -> bool:
    """Si este tambo entrega a La Serenísima. Uno conocido la tiene mientras nadie elija otra cosa: lo que haya quedado
    escrito sin haberlo elegido (`usina_elegida` en falso) no la apaga."""
    return cfg.get("usina_lactea") == "la_serenisima" or (tambo in TAMBOS_CONOCIDOS and not cfg.get("usina_elegida"))


def cuenta_del_entorno() -> tuple:
    """(usuario, contraseña) de las variables del servidor, o (None, None) si falta alguna."""
    usuario, password = os.environ.get("LASER_USUARIO"), os.environ.get("LASER_PASSWORD")
    return (usuario, password) if usuario and password else (None, None)


def conexion(tambo: str, cfg: dict) -> tuple:
    """Con qué se consulta La Serenísima de ESTE tambo, según su configuración (`configuracion_tambo.config_de`):
    ({"tambo": número, "usuario", "password"}, None) o (None, por qué no se puede).

    La cuenta propia del tambo manda; incompleta NO se completa con la del servidor, que puede ser de otro."""
    if not elegida(tambo, cfg):
        return None, f"La Serenísima no está conectada para este tambo ({_DONDE})."
    numero = cfg.get("laser_tambo") or TAMBOS_CONOCIDOS.get(tambo)
    if not numero:
        return None, f"Falta el número de tambo de La Serenísima ({_DONDE})."
    usuario, password = cfg.get("laser_usuario"), cfg.get("laser_contrasena")
    if usuario or password:
        if not (usuario and password):
            falta = "la contraseña" if usuario else "el usuario"
            return None, f"La cuenta de La Serenísima de este tambo está incompleta: falta {falta} ({_DONDE})."
    else:
        usuario, password = cuenta_del_entorno()
        if not usuario:
            return None, (f"Falta la cuenta de La Serenísima: cargá usuario y contraseña en {_DONDE} "
                          "(o las variables LASER_USUARIO / LASER_PASSWORD en el servidor).")
    return {"tambo": str(numero), "usuario": usuario, "password": password}, None


def _campos_ocultos(form) -> dict:
    d = {}
    for inp in form.find_all("input"):
        nombre = inp.get("name")
        if nombre:
            d[nombre] = inp.get("value") or ""
    for sel in form.find_all("select"):
        nombre = sel.get("name")
        if not nombre:
            continue
        op = sel.find("option", selected=True) or sel.find("option")
        d[nombre] = op.get("value") if op else ""
    return d


_num = comunes.numero_argentino


def _iniciar_sesion(usuario: str, password: str) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    r1 = s.get(LOGIN_URL, timeout=20)
    soup1 = BeautifulSoup(r1.text, "html.parser")
    form1 = soup1.find("form")
    if form1 is None:
        raise LaserError("No se pudo leer la página de login de La Serenísima.")
    datos = _campos_ocultos(form1)
    datos["WebUsersLogin2$cmbLoggingType"] = "Propietario"
    datos["WebUsersLogin2$login$UserName"] = usuario
    datos["WebUsersLogin2$login$Password"] = password
    datos["WebUsersLogin2$login$LoginButton"] = "ENTRAR"
    url_post = requests.compat.urljoin(r1.url, form1.get("action") or "")
    r2 = s.post(url_post, data=datos, timeout=20)
    if "login$Password" in r2.text:
        raise LaserError(f"La Serenísima rechazó el usuario o la contraseña: revisalos en {_DONDE} "
                         "(o en LASER_USUARIO / LASER_PASSWORD del servidor).")
    return s


def _leer_periodo(s: requests.Session, numero: str, periodo: str) -> list[dict]:
    """Las entregas del tambo `numero` en UN período (`actual` o `anterior`) con una sesión ya iniciada.

    `actual` es el mes en curso y `anterior` el mes completo anterior (medido el
    04/11/2026: `anterior` va del 1/10 al 31/10 con 93 entregas). OJO: el período actual
    arranca VACÍO cada mes y se llena con días de demora — el 04/11 la página dice
    literalmente "TOTAL 0" —; una lista vacía acá NO es un error de conexión."""
    base_df = BASE + "/Pages/DatosFisicos/"
    r_left = s.get(f"{base_df}DatosFisicosCuerpoLeft.aspx?idTambo={numero}&periodo={periodo}", timeout=20)
    r_content = s.get(f"{base_df}DatosFisicosCuerpoContent.aspx?idTambo={numero}&periodo={periodo}", timeout=20)

    tablas_izq = BeautifulSoup(r_left.text, "html.parser").find_all("table")
    if len(tablas_izq) < 2:
        raise LaserError(f"No se pudo leer la tabla de entregas del tambo {numero} (¿es el número de esta cuenta? "
                         "¿la sesión venció?).")
    filas_izq = tablas_izq[1].find_all("tr")  # tabla[0] es un blob de scroll-sync, no usar

    tablas_der = BeautifulSoup(r_content.text, "html.parser").find_all("table")
    filas_der = tablas_der[0].find_all("tr")[:-1] if tablas_der else []  # última fila = TOTAL

    entregas = []
    for i, tr in enumerate(filas_izq):
        tds = [td.get_text(strip=True) for td in tr.find_all("td")]
        if len(tds) < 4:
            continue
        tdc = ([td.get_text(strip=True) for td in filas_der[i].find_all("td")]
               if i < len(filas_der) else [])

        def col(idx):
            return _num(tdc[idx]) if idx < len(tdc) else None

        entregas.append({
            "fecha": tds[0], "fecha_entrega": tds[1], "estado_sanitario": tds[2],
            "litros": _num(tds[3]),
            "grasa": col(0), "proteinas": col(1), "s_utiles": col(2), "criosc": col(3),
            "celulas": col(4), "ufc": col(5), "temperatura": col(6), "lactosa": col(11),
        })
    return entregas


def obtener_entregas(usuario: str, password: str, numero: str, periodo: str = "actual") -> list[dict]:
    """Trae y combina las dos tablas (litros + físico-químico) del tambo `numero`."""
    with _lock:
        s = _iniciar_sesion(usuario, password)
        return _leer_periodo(s, numero, periodo)


def obtener_periodos(usuario: str, password: str, numero: str, periodos=("anterior", "actual")) -> dict:
    """Varios períodos con UN solo login: `{periodo: [entregas]}`."""
    with _lock:
        s = _iniciar_sesion(usuario, password)
        return {p: _leer_periodo(s, numero, p) for p in periodos}


def probar(cx: dict) -> str:
    """Entra a La Serenísima con esta conexión (`conexion`) y cuenta qué entregas ve. Lanza LaserError si no se pudo."""
    try:
        p = obtener_periodos(cx["usuario"], cx["password"], cx["tambo"], ("anterior", "actual"))
    except requests.RequestException as exc:
        raise LaserError(f"No se pudo conectar con el sitio de La Serenísima ({type(exc).__name__}).") from exc
    entregas = p["anterior"] + p["actual"]
    if not entregas:
        return (f"Conectó con La Serenísima, pero el tambo {cx['tambo']} no tiene entregas este mes ni el anterior. "
                "Revisá el número de tambo.")
    return (f"Conectó con La Serenísima: {len(entregas)} entregas del tambo {cx['tambo']}, "
            f"del {entregas[0]['fecha']} al {entregas[-1]['fecha']}.")
