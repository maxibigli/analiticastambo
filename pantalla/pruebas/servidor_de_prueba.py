"""Servidor de PRUEBA para la pantalla ESP32: datos inventados, armados con el código real de `iot_pantalla`.

Todos los archivos y la base son temporales (en la carpeta temporal del sistema; las capturas quedan en `capturas/`, junto a este script): no lee ni escribe nada del proyecto LactIA, no habla con
ningún gateway y los pedidos de activar relés no hacen nada. Cambia de escenario con cada pedido de tarjetas para ejercitar en la
placa: dibujar, actualizar en el lugar, rehacer las grillas, el catálogo lleno y volver.

    python servidor_de_prueba.py <carpeta de delpro-analitica> <puerto>
"""
import datetime
import json
import os
import sqlite3
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROYECTO, PUERTO = sys.argv[1], int(sys.argv[2])
sys.path.insert(0, PROYECTO)
CARPETA = tempfile.mkdtemp(prefix="pantalla_prueba_")
os.chdir(CARPETA)

import iot_analogicas, iot_canales, iot_lavado, iot_monitoreo, iot_origenes, iot_pantalla, iot_sensores, iot_vumetros  # noqa: E402
import lavado_programa, voz_comandos  # noqa: E402

ruta = lambda n: os.path.join(CARPETA, n)
iot_sensores._RUTA = ruta("sensores.json")
iot_vumetros._RUTA = ruta("vumetros.json")
iot_canales._RUTA = ruta("nombres.json")
iot_analogicas._RUTA = ruta("analogicas.json")
iot_origenes._RUTA = ruta("origenes.json")
lavado_programa._RUTA_CONFIG = ruta("lavado.json")
lavado_programa.RUTA_DB = ruta("gateway.db")
voz_comandos.RUTA_DB = ruta("gateway.db")
iot_monitoreo.RUTA_DB = ruta("lecturas.db")
iot_monitoreo._conectar_db = lambda: iot_lavado._conectar_db(ruta("gateway.db"))
iot_lavado._conectar_db(ruta("gateway.db")).close()
ocupadas = {"do_5"}
voz_comandos.estado = lambda: {}
voz_comandos.apagados_pendientes = lambda: {}
voz_comandos._en_uso_por_lavado = lambda c: c in ocupadas


def analogico(clave, label, unidad="°C", minimo=0, maximo=40, tamano="mediano"):
    return {"clave": clave, "label": label, "tipo": "analogico", "unidad": unidad, "min": minimo, "max": maximo, "tamano": tamano}


def digital(clave, label, entrada=None, tamano="mediano", **mas):
    return dict({"clave": clave, "label": label, "tipo": "digital", "entrada": entrada, "tamano": tamano}, **mas)


BASE = [
    digital("lavado_rotativa", "Lavado de la rotativa", "lavado_rotativa", rol="estado", estado_nombre="LAVANDO",
            texto_activo="Lavando", texto_inactivo="Parado"),
    digital("falla_bomba", "Falla de la bomba de leche", "di_3", rol="alarma"),
    analogico("temp_leche", "Temp. leche", tamano="grande"),
    analogico("temp_lavado", "Temp. lavado", "°C", 0, 90),
    analogico("temp_ambiente", "Temp. ambiente", "°C", -10, 45),
    analogico("hum_ambiente", "Humedad ambiente", "%", 0, 100, tamano="chico"),
    analogico("temp_sala_maquinas", "Temp. sala máquinas", "°C", -10, 50),
    analogico("vacio_general", "Vacío (a definir sectores)", "kPa", 0, 60),
    analogico("presion", "Presión de línea de enfriamiento", "bar", 0, 8),
    digital("porton", "Portón de salida", "di_4", color_activo="amarillo", color_inactivo="verde",
            texto_activo="Abierto", texto_inactivo="Cerrado"),
    digital("sin_entrada", "Sensor sin entrada", None, tamano="chico"),
]
LIMITES = {
    "temp_leche": {"estilo": "analogico", "amarillo_alto": 5, "rojo_alto": 8},
    "temp_lavado": {"estilo": "analogico", "rojo_bajo": 60, "amarillo_bajo": 75},
    "temp_ambiente": {"estilo": "digital", "amarillo_alto": 28, "rojo_alto": 35},
    "presion": {"estilo": "analogico", "rojo_bajo": 1, "amarillo_bajo": 2, "amarillo_alto": 5, "rojo_alto": 6},
    "vacio_general": {"estilo": "analogico", "rojo_bajo": 35, "rojo_alto": 50},
}


def escribir(sensores, limites):
    with open(iot_sensores._RUTA, "w", encoding="utf-8") as f:
        json.dump({"version": iot_sensores.VERSION, "sensores": sensores}, f, ensure_ascii=False)
    claves = {s["clave"] for s in sensores if s["tipo"] == "analogico"} | {"ith"}
    iot_vumetros.guardar({c: v for c, v in limites.items() if c in claves}, claves)


def leer(valores):
    ahora = datetime.datetime.now()
    con = sqlite3.connect(iot_monitoreo.RUTA_DB)
    con.execute("CREATE TABLE IF NOT EXISTS lecturas_sensor (id INTEGER PRIMARY KEY AUTOINCREMENT, sensor TEXT NOT NULL, fecha_hora TEXT NOT NULL, valor REAL NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS digitales_estado (canal TEXT PRIMARY KEY, fecha_hora TEXT NOT NULL, estado INTEGER NOT NULL)")
    con.execute("DELETE FROM lecturas_sensor")
    for clave, (valor, hace_min) in valores.items():
        con.execute("INSERT INTO lecturas_sensor (sensor, fecha_hora, valor) VALUES (?, ?, ?)",
                    (clave, (ahora - datetime.timedelta(minutes=hace_min)).isoformat(timespec="seconds"), valor))
    for canal, estado in (("lavado_rotativa", 0), ("di_3", 1), ("di_4", 0)):
        con.execute("INSERT OR REPLACE INTO digitales_estado VALUES (?, ?, ?)", (canal, ahora.isoformat(timespec="seconds"), estado))
    con.commit()
    con.close()


def escenario(n):
    """Pedido 1-2: la base. 3: otros valores (actualizar sin rehacer). 4: otra lista (rehacer). 5-6: catálogo lleno. 7+: la base."""
    sensores, limites = list(BASE), dict(LIMITES)
    valores = {"temp_leche": (4.2, 0), "temp_lavado": (68.5, 0), "temp_ambiente": (31.4, 0), "hum_ambiente": (55, 0),
               "vacio_general": (42, 180), "presion": (3.4, 0)}
    nombres = {"do_3": "Bomba de agua", "do_5": "Válvula de desinfectante", "do_12": "Ventiladores"}
    ocupadas.clear()
    ocupadas.add("do_5")
    if n == 3:
        valores.update({"temp_leche": (9.1, 0), "temp_lavado": (82, 0), "presion": (6.4, 0)})
        ocupadas.add("do_3")
    elif n == 4:
        sensores = [analogico("nuevo", "Sensor recién agregado", "°C", tamano="grande")] + sensores[:6]
        nombres = {"do_1": "Agitador"}
    elif n in (5, 6):
        sensores = [analogico("s%02d" % i, "Sensor de nombre bien largo número %02d" % i, tamano=("chico", "mediano", "grande")[i % 3])
                    for i in range(59)]
        limites = {s["clave"]: {"estilo": "analogico", "rojo_bajo": 1, "amarillo_bajo": 5, "amarillo_alto": 30, "rojo_alto": 35} for s in sensores}
        valores = {s["clave"]: (n * 3 + i % 20, 0) for i, s in enumerate(sensores)}
        nombres = {"do_%d" % i: "Salida con un nombre largo %02d" % i for i in range(1, 33)}
    escribir(sensores, limites)
    leer(valores)
    iot_canales.guardar(nombres)
    lavado_programa.guardar_etapas([{"reles": ["do_1", "do_2"], "duracion_s": 60}])


PEDIDOS = [0]


class Pedido(BaseHTTPRequestHandler):
    def log_message(self, formato, *args):
        pass

    def responder(self, cuerpo, estado=200):
        datos = json.dumps(cuerpo).encode("utf-8")
        self.send_response(estado)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)
        print(time.strftime("%H:%M:%S"), self.command, self.path.split("?")[0], estado, len(datos), "bytes", flush=True)

    def do_GET(self):
        if self.path == "/reiniciar":
            PEDIDOS[0] = 0
            self.responder({"ok": True})
            return
        if self.path.startswith("/api/iot/pantalla/tarjetas"):
            PEDIDOS[0] += 1
            if PEDIDOS[0] in (9, 10):
                self.responder({"error": "prueba"}, 500 if PEDIDOS[0] == 9 else 404)
                return
            if PEDIDOS[0] == 11:
                datos = b"{esto no es json"
                self.send_response(200)
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)
                print(time.strftime("%H:%M:%S"), "respuesta rota", flush=True)
                return
            escenario(PEDIDOS[0])
            ocupadas_ahora = sorted(ocupadas)
            self.responder({"estado": "ORDEÑO", "desde": "2026-11-26 00:10", **iot_pantalla.tarjetas()})
            print("   escenario", PEDIDOS[0], "ocupadas", ocupadas_ahora, flush=True)
        elif self.path.startswith("/api/iot/pantalla/lavado"):
            self.responder({"ciclos": [], "programa": {"activo": False, "etapas_configuradas": 1}})
        elif self.path.startswith("/api/iot/pantalla/historico"):
            puntos = [{"fecha_hora": "2026-11-%02dT%02d:00:00" % (20 + i // 24, i % 24), "valor": 3 + (i % 17) / 3}
                      for i in range(120)]
            print("   historico pedido:", self.path.split("?", 1)[1], flush=True)
            self.responder({"sensor": "x", "rango": "7d", "puntos": puntos})
        else:
            self.responder({"error": "no existe en la prueba"}, 404)

    def guardar_captura(self, cuerpo):
        """La pantalla manda sus capturas (RGB565 crudo): se guardan como PNG en `capturas/`, junto a este script."""
        from urllib.parse import parse_qs, urlparse
        from PIL import Image
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        carpeta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "capturas")
        os.makedirs(carpeta, exist_ok=True)
        w, h, paso = int(q["w"]), int(q["h"]), int(q["s"])
        Image.frombytes("RGB", (w, h), bytes(cuerpo[: paso * h]), "raw", "BGR;16", paso, 1).save(os.path.join(carpeta, q["n"] + ".png"))
        print("   captura guardada:", q["n"], w, "x", h, len(cuerpo), "bytes", flush=True)

    def do_POST(self):
        largo = int(self.headers.get("Content-Length") or 0)
        cuerpo = self.rfile.read(largo)
        if self.path.startswith("/captura"):
            self.guardar_captura(cuerpo)
            self.responder({"ok": True})
            return
        print("   POST", self.path, cuerpo.decode("utf-8", "replace"), flush=True)
        self.responder({"ok": True}, 409 if b"do_2" in cuerpo else 202)


if __name__ == "__main__":
    print("carpeta temporal:", CARPETA, flush=True)
    ThreadingHTTPServer(("0.0.0.0", PUERTO), Pedido).serve_forever()
