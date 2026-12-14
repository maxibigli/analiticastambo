# -*- coding: utf-8 -*-
"""Cuánto acierta el cruce de `ia_identificacion` cuando se sabe la respuesta.

Toma las lecturas REALES de la puerta de selección de la base de un tambo (solo lectura), arma con ellas pasadas de cámara de mentira —con una
diferencia de hora, un tiempo de viaje, un ruido, vacas que la cámara no ve y falsos positivos que se eligen acá— y le pasa al cruce solo las
horas. Como se sabe cuál era la lectura de cada pasada, se mide:

  * **precisión**: de las pasadas a las que el cruce les puso número, cuántas eran de esa vaca (lo que importa: un número equivocado ensucia la
    lista de renguera de otra vaca);
  * **cobertura**: de las pasadas verdaderas, a cuántas les puso número;
  * si encontró la diferencia de hora y con qué error, y qué hora de DelPro eligió.

No imprime números de vacas (solo cuentas). No escribe nada en ninguna base: las lecturas se leen y las pasadas se arman en memoria.

    python evaluar_identificacion.py --tambo ponderosa_local --desde 2026-11-19 --dias 1 --desfase 37.4 --ruido 1.2 --cobertura 0.7 --falsas 0.05

Con `--barrido` repite con varios ruidos y coberturas y muestra una tabla.
"""
import argparse
import datetime
import random
import sys
import time

import ia_identificacion as ident


def fabricar_pasadas(lecturas, desfase, viaje, ruido, cobertura, falsas, referencia, semilla):
    """Pasadas de cámara de mentira: `(hora, oid verdadero | None)` ordenadas. La hora de la cámara = hora de la lectura + viaje + desfase + ruido,
    redondeada al segundo (como las manda el equipo). `falsas`: falsos positivos como parte de las verdaderas."""
    azar = random.Random(semilla)
    pasadas = []
    for x in lecturas:
        if azar.random() > cobertura:
            continue
        base = getattr(x, referencia)
        pasadas.append((round(base + viaje + desfase + azar.gauss(0, ruido)), x.oid))
    cantidad = int(len(pasadas) * falsas)
    horas = [p[0] for p in pasadas]
    for _ in range(cantidad):
        pasadas.append((round(azar.uniform(min(horas), max(horas))), None))
    pasadas.sort(key=lambda p: (p[0], p[1] is None))
    return pasadas


def evaluar(lecturas, desfase=37.4, viaje=4.0, ruido=1.2, cobertura=0.7, falsas=0.05, referencia="corte", semilla=7, puertas=None,
            a_mano=False, fijas=None):
    """Corre el cruce sobre las pasadas fabricadas y devuelve las cuentas. `puertas`: a qué puertas mira la cámara (None = todas);
    `fijas`: las lecturas que se le dan al cruce (por defecto, las mismas de las que salieron las pasadas)."""
    propias = [x for x in lecturas if puertas is None or x.puerta in puertas]
    pasadas = fabricar_pasadas(propias, desfase, viaje, ruido, cobertura, falsas, referencia, semilla)
    horas = [p[0] for p in pasadas]
    verdad = [p[1] for p in pasadas]
    lecturas = sorted(propias if fijas is None else fijas, key=lambda x: x.corte)
    cortes = [x.corte for x in lecturas]
    import bisect
    margen = 690
    puestas = bien = mal = falsas_puestas = verdaderas = falsas_totales = 0
    ordenos = []
    for inicio, fin in ident.ordenos(horas):
        franja = horas[inicio:fin]
        a, b = bisect.bisect_left(cortes, franja[0] - margen), bisect.bisect_right(cortes, franja[-1] + margen)
        t0 = time.time()
        cruce = ident.cruzar(franja, lecturas[a:b], desfase if a_mano else None)
        seg = time.time() - t0
        for v, (estado, lectura, prob) in zip(verdad[inicio:fin], cruce.resultados):
            verdaderas += v is not None
            falsas_totales += v is None
            if estado != "identificada":
                continue
            puestas += 1
            if v is None:
                falsas_puestas += 1
            elif lectura.oid == v:
                bien += 1
            else:
                mal += 1
        ordenos.append({"pasadas": len(franja), "motivo": cruce.motivo, "error_desfase": None if cruce.desfase_s is None else cruce.desfase_s - (desfase + viaje),
                        "sigma": cruce.sigma_s, "referencia": cruce.referencia, "z": cruce.z, "encajan": cruce.encajan, "segundos": seg})
    return {"pasadas": len(pasadas), "verdaderas": verdaderas, "falsas": falsas_totales, "puestas": puestas, "bien": bien, "mal": mal,
            "falsas_puestas": falsas_puestas, "precision": bien / puestas if puestas else None,
            "cobertura": bien / verdaderas if verdaderas else None, "ordenos": ordenos}


def _linea(r):
    p = "  -  " if r["precision"] is None else f"{100 * r['precision']:5.1f}"
    c = "  -  " if r["cobertura"] is None else f"{100 * r['cobertura']:5.1f}"
    fallidos = sum(1 for o in r["ordenos"] if o["motivo"])
    errores = [abs(o["error_desfase"]) for o in r["ordenos"] if o["error_desfase"] is not None and not o["motivo"]]
    return (f"pasadas {r['pasadas']:5d} (falsas {r['falsas']:4d})  con número {r['puestas']:5d}  precisión {p} %  cobertura {c} %  "
            f"mal {r['mal']:3d}  falsas con número {r['falsas_puestas']:3d}  ordeños sin cruzar {fallidos}/{len(r['ordenos'])}  "
            f"error de hora máx {max(errores) if errores else float('nan'):.2f} s")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tambo", default="ponderosa_local")
    ap.add_argument("--desde", default="2026-11-19", help="primer día (AAAA-MM-DD)")
    ap.add_argument("--dias", type=int, default=1)
    ap.add_argument("--desfase", type=float, default=37.4, help="cuánto se adelanta el reloj de la cámara (s)")
    ap.add_argument("--viaje", type=float, default=4.0, help="cuánto tarda la vaca de la cámara a la puerta (s)")
    ap.add_argument("--ruido", type=float, default=1.2, help="desvío de ese tiempo, de vaca a vaca (s)")
    ap.add_argument("--cobertura", type=float, default=0.7, help="qué parte de las vacas ve la cámara")
    ap.add_argument("--falsas", type=float, default=0.05, help="falsos positivos como parte de las pasadas")
    ap.add_argument("--referencia", choices=ident.REFERENCIAS, default="corte", help="con cuál de las dos horas de DelPro se arman las pasadas")
    ap.add_argument("--puertas", type=int, nargs="*", help="las puertas que ve la cámara (por defecto todas)")
    ap.add_argument("--a-mano", action="store_true", help="darle al cruce la diferencia de hora (en vez de que la calcule)")
    ap.add_argument("--semilla", type=int, default=7)
    ap.add_argument("--barrido", action="store_true", help="repetir con varios ruidos y coberturas")
    a = ap.parse_args(argv)
    desde = datetime.datetime.fromisoformat(a.desde)
    hasta = desde + datetime.timedelta(days=a.dias)
    margen = datetime.timedelta(seconds=700)
    # Solo las horas: el cruce no necesita saber qué vaca era cada lectura (acá todas valen igual), y así no se toca la tabla grande de
    # eventos de DelPro.
    lecturas = [x._replace(animal=1, propio=True) for x in ident.leer_tiempos_de_puerta(a.tambo, desde - margen, hasta + margen, a.puertas or ())]
    print(f"{len(lecturas)} lecturas de la puerta entre {desde:%d/%m/%Y} y {hasta:%d/%m/%Y} ({a.tambo})")
    casos = [(a.ruido, a.cobertura, a.falsas)]
    if a.barrido:
        casos = [(r, c, f) for r in (0.5, 1.0, 1.5, 2.0, 3.0) for c in (1.0, 0.7, 0.4) for f in (0.0, 0.1)]
    for ruido, cobertura, falsas in casos:
        r = evaluar(lecturas, a.desfase, a.viaje, ruido, cobertura, falsas, a.referencia, a.semilla, set(a.puertas) if a.puertas else None, a.a_mano)
        print(f"ruido {ruido:3.1f} s  cobertura {cobertura:3.1f}  falsas {falsas:3.2f} | " + _linea(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
