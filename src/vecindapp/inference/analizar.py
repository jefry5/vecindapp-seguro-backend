"""
Agente de deteccion - analisis de video.

Uso:
    python analizar.py                              # todos los videos de videos/entrada/
    python analizar.py --video videos/entrada/x.mp4
    python analizar.py --video x.mp4 --inicio 10 --fin 40
    python analizar.py --sin-video                  # sin video anotado (mas rapido)
    python analizar.py --solo-notifica              # ignora ACTIVIDAD SOSPECHOSA

Salidas por cada video:
    videos/salida/<nombre>_anotado.mp4    cuadros con cajas, postura y estado
    videos/salida/<nombre>_ventanas.csv   una fila por evaluacion de fusion
    eventos/<...>.json                    evento
    eventos/<...>.mp4                     clip de evidencia (solo si notifica)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import time
from pathlib import Path

import cv2

# .../src/vecindapp/inference/analizar.py -> raiz del repositorio
RAIZ = Path(__file__).resolve().parents[3]

from vecindapp.inference import config as cfg_mod
from vecindapp.integrations import publicar as pub
from vecindapp.inference import hud
from vecindapp.inference.det_armas import DetectorArmas
from vecindapp.inference.det_personas import DetectorPersonas
from vecindapp.inference.evidencia import Evidencia
from vecindapp.inference.fuente_video import FuenteVideo
from vecindapp.inference.fusion import Cerebro
from vecindapp.inference.perfil import Perfil
from vecindapp.inference.pose import ESQUELETO, AnalizadorPose

EXTENSIONES = (".mp4", ".avi", ".mov", ".mkv", ".m4v", ".wmv", ".mpg", ".mpeg")

VERDE = (80, 220, 80)
ROJO = (60, 60, 255)
NARANJA = (0, 170, 255)
HUESO = (170, 210, 170)
MAGENTA = (220, 60, 255)
AMARILLO = (0, 230, 230)
BLANCO = (255, 255, 255)
GRIS = (190, 190, 190)

# S2 ya no ejecuta nada adicional respecto a S1: existia para encender el
# clasificador de violencia, que fue retirado. Se conserva como indicador de
# "hay alguna senal activa", util en el CSV y en el panel.
ESTADO_ES = {"S0": "VIGILANDO", "S1": "ACTIVIDAD", "S2": "SENAL ACTIVA"}
COLOR_ESTADO = {"S0": GRIS, "S1": NARANJA, "S2": ROJO}
BANDA = 78

COLUMNAS = [
    "t", "estado", "people_count", "atacantes",
    "arma_confirmada", "arma_conf", "arma_obs", "arma_indicio", "arma_alta",
    "pose_apuntar", "pose_en_suelo", "pose_n",
    "clasificacion", "evento",
]


def _reloj(t: float) -> str:
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


# ============================================================== dibujado ====
def dibujar(lienzo, panel, fuente, estado, tracks, armas_det, senales, ctx):
    alto, ancho = lienzo.shape[:2]
    textos = []

    def etiqueta(x1, y1):
        return max(2, x1 + 2), max(BANDA + 3, y1 - 17)

    # --- esqueletos y gesto de apuntar --------------------------------------
    def punto(xy):
        x, y, _, _ = fuente.a_buffer((xy[0], xy[1], xy[0], xy[1]))
        return (x, y)

    por_canon = {p.canon: p for p in ctx["posturas"]}
    for tk in tracks:
        x1, y1, x2, y2 = fuente.a_buffer(tk.xyxy)
        cv2.rectangle(lienzo, (x1, y1), (x2, y2), VERDE, 2)
        textos.append((f"Persona {tk.canon}", etiqueta(x1, y1), VERDE, 13, False))

        if tk.kpts is None:
            continue
        pts = [punto((k[0], k[1])) if float(k[2]) >= 0.5 else None for k in tk.kpts]
        for a, b in ESQUELETO:
            if a < len(pts) and b < len(pts) and pts[a] and pts[b]:
                cv2.line(lienzo, pts[a], pts[b], HUESO, 1, cv2.LINE_AA)

        p = por_canon.get(tk.canon)
        if p is None:
            continue
        if p.brazo is not None:
            s, w = punto(p.brazo[0]), punto(p.brazo[1])
            apunta = bool(p.apunta_a)
            cv2.line(lienzo, s, w, MAGENTA if apunta else HUESO, 3, cv2.LINE_AA)
            if apunta:
                dx, dy = w[0] - s[0], w[1] - s[1]
                n = math.hypot(dx, dy) or 1.0
                fin = (int(w[0] + dx / n * 85), int(w[1] + dy / n * 85))
                cv2.arrowedLine(lienzo, w, fin, MAGENTA, 2, cv2.LINE_AA, tipLength=0.3)
                textos.append(("APUNTANDO", (max(2, w[0] - 30), max(BANDA + 3, w[1] - 22)),
                               MAGENTA, 13, True))
        if p.en_suelo:
            textos.append(("EN EL SUELO", (max(2, x1 + 2), max(BANDA + 3, y1 + 2)),
                           AMARILLO, 12, True))

    # --- armas ---------------------------------------------------------------
    for z in senales:
        x1, y1, x2, y2 = fuente.a_buffer(z.xyxy)
        cv2.rectangle(lienzo, (x1 - 3, y1 - 3), (x2 + 3, y2 + 3), ROJO, 3)
        textos.append((f"ARMA CONFIRMADA {z.pico:.0%}  ({z.n} vistas)",
                       etiqueta(x1, y1), ROJO, 13, True))
    for d in armas_det:
        x1, y1, x2, y2 = fuente.a_buffer(d.xyxy)
        cv2.rectangle(lienzo, (x1, y1), (x2, y2), ROJO, 1)
        textos.append((f"arma {d.conf:.0%}", (max(2, x1 + 2), max(BANDA + 3, y2 + 2)),
                       ROJO, 11, False))

    # --- panel superior ------------------------------------------------------
    hud.banda(lienzo, 0, BANDA, 0.72)
    cv2.line(lienzo, (0, BANDA), (ancho, BANDA), COLOR_ESTADO[estado], 2)

    textos.append((_reloj(ctx["t"]), (10, 4), BLANCO, 18, True))
    textos.append((ESTADO_ES[estado], (105, 4), COLOR_ESTADO[estado], 18, True))

    crudo = len(tracks)
    txt_p = f"Personas: {ctx['pc']}" + (f"  ({crudo} en cuadro)" if crudo != ctx["pc"] else "")
    textos.append((txt_p, (10, 30), BLANCO, 15, False))
    textos.append((f"Atacantes: {ctx['atacantes']}", (230, 30), BLANCO, 15, False))

    if ctx["arma_conf_ok"]:
        txt_a, col_a = f"Arma: CONFIRMADA {ctx['arma_conf']:.0%}", ROJO
    elif ctx["arma_indicio"]:
        txt_a, col_a = f"Arma: indicio {ctx['arma_conf']:.0%}", BLANCO
    else:
        txt_a, col_a = "Arma: sin detectar", GRIS
    textos.append((txt_a, (10, 55), col_a, 14, ctx["arma_conf_ok"]))

    activas = []
    if ctx["pose"].get("apuntar"):
        activas.append("APUNTANDO")
    if ctx["pose"].get("en_suelo"):
        activas.append("en el suelo")
    txt_s = "Postura: " + (", ".join(activas) if activas else "normal")
    textos.append((txt_s, (260, 55), MAGENTA if activas else GRIS, 14, bool(activas)))

    # --- banda inferior ------------------------------------------------------
    if ctx["evento"]:
        nombre, conf, grave = ctx["evento"]
        fondo = (0, 0, 130) if grave == "high" else (0, 70, 110)
        hud.banda(lienzo, alto - 38, alto, 0.80, fondo)
        textos.append((f"{nombre}   ({conf:.0%})", (12, alto - 32), BLANCO, 18, True))
    else:
        hud.banda(lienzo, alto - 30, alto, 0.70, (20, 60, 20))
        textos.append((ctx["clasificacion"], (12, alto - 26), (140, 230, 140), 15, True))
        textos.append(("Verde: persona   Rojo: arma   Magenta: apuntar",
                       (210, alto - 24), GRIS, 11, False))

    panel.escribir(lienzo, textos)


# ================================================================ fuentes ===
def es_url(origen) -> bool:
    return str(origen).lower().startswith(("http://", "https://", "rtsp://"))


def nombre_fuente(origen) -> str:
    """Nombre base para los archivos de salida.

    Con una URL no vale `Path(...).stem`: en Windows deforma el esquema y la
    cadena de consulta (`?_a=...`) se colaria en el nombre del archivo. Se toma
    el ultimo segmento de la ruta, sin consulta ni extension.
    """
    bruto = str(origen)
    if es_url(bruto):
        bruto = bruto.split("?", 1)[0].split("#", 1)[0].rstrip("/").rsplit("/", 1)[-1]
        bruto = bruto.rsplit(".", 1)[0]
    else:
        bruto = Path(bruto).stem
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", bruto)[:60] or "video"


def resolver(origen, cfg):
    """`--video 2` -> la URL 2 de videos_cloudinary.json. Lo demas, tal cual."""
    txt = str(origen)
    if not txt.isdigit():
        return txt
    mapa = cfg.ruta("videos_cloudinary.json")
    if not mapa.exists():
        raise RuntimeError(f"No existe {mapa}; no se puede resolver --video {txt}")
    catalogo = json.loads(mapa.read_text(encoding="utf-8"))
    if txt not in catalogo:
        raise RuntimeError(f"El video {txt} no esta en {mapa.name}. "
                           f"Disponibles: {', '.join(sorted(catalogo))}")
    return catalogo[txt]["url"]


# =============================================================== analisis ===
def analizar(ruta, cfg, args):
    nombre = nombre_fuente(ruta)
    dir_vid = cfg.ruta(cfg.salida.dir_videos)
    dir_evt = cfg.ruta(cfg.salida.dir_eventos)
    # `videos/salida` solo se crea si algo va a escribirse ahi. Con el video
    # anotado y los CSV desactivados --que es el caso del backend-- no tiene
    # sentido dejar una carpeta vacia en el contenedor.
    escribe_en_salida = cfg.salida.guardar_csv or (
        cfg.salida.guardar_video_anotado and not args.sin_video)
    if escribe_en_salida:
        dir_vid.mkdir(parents=True, exist_ok=True)
    # `eventos` es area de paso: el clip se escribe ahi, se sube y se borra.
    dir_evt.mkdir(parents=True, exist_ok=True)
    for viejo in dir_evt.glob(f"{nombre}__*"):
        try:
            viejo.unlink()
        except OSError:
            pass

    fuente = FuenteVideo(ruta, fps_base=cfg.fuente.fps_base,
                         ancho_buffer=cfg.fuente.ancho_buffer,
                         buffer_segundos=cfg.fuente.buffer_segundos,
                         inicio=args.inicio, fin=args.fin)

    print(f"\n>> {nombre}  ({fuente.ancho}x{fuente.alto} @ {fuente.fps_nativo:.1f} fps"
          f"{f', {fuente.duracion:.1f} s' if fuente.duracion else ''})")

    personas = DetectorPersonas(cfg)
    armas = DetectorArmas(cfg)
    postura = AnalizadorPose(cfg)
    cerebro = Cerebro(cfg)
    # Publicacion EN LINEA: en cuanto `Evidencia` escribe un clip se sube a
    # Cloudinary y se inserta el evento en Supabase. No se espera al final del
    # video; si el proceso muere a mitad, lo anterior ya quedo guardado.
    por_id: dict[str, object] = {}
    video_id = args.video if (args.video and str(args.video).isdigit()) else None

    def al_escribir(pendiente):
        pub.publicar(por_id.get(pendiente.event_id), pendiente.destino, video_id)

    evidencia = Evidencia(cfg, fuente, dir_evt, al_escribir=al_escribir)
    panel = hud.Panel()
    perfil = Perfil(activo=not args.sin_perfil)

    escritor = None
    filas, eventos = [], []
    ocupacion = {"S0": 0.0, "S1": 0.0, "S2": 0.0}

    per_vig = 1.0 / cfg.personas.vigilia.fps
    per_act = 1.0 / cfg.personas.activo.fps
    per_lat = cfg.armas.latido.periodo_seg
    per_arm = 1.0 / cfg.armas.activo.fps
    per_fus = cfg.fusion.evaluar_cada_seg

    prox_per = prox_arm = prox_fus = -1.0
    conteo_vigilia = 0
    ultimo_evento = None
    t_ult = None
    t0_reloj = time.perf_counter()
    prox_aviso = 0.0

    for m in fuente:
        t = m.t
        if t_ult is not None:
            ocupacion[cerebro.estado] += t - t_ult
        t_ult = t
        perfil.estado = cerebro.estado

        # ---------------------------------------------------------- personas
        if cerebro.estado == "S0":
            if t >= prox_per:
                prox_per = t + per_vig
                with perfil.medir("personas.contar"):
                    conteo_vigilia = personas.contar(m.completo)
                antes = cerebro.estado
                cerebro.observar_vigilia(t, conteo_vigilia)
                if cerebro.estado == "S1" and antes == "S0":
                    personas.reiniciar_tracker()
                    postura.reiniciar()
                    prox_per = t
        else:
            if t >= prox_per:
                prox_per = t + per_act
                with perfil.medir("personas.pose+track"):
                    tracks = personas.seguir(m.completo, t)
                with perfil.medir("postura"):
                    postura.actualizar(tracks, t)
                cerebro.observar_actividad(t, personas.people_count(t))

        # ------------------------------------------------------------- armas
        if cerebro.estado == "S0":
            if cfg.armas.latido.activo and t >= prox_arm:
                prox_arm = t + per_lat
                with perfil.medir("armas.latido S0"):
                    armas.latido(m.completo, t)
        elif t >= prox_arm:
            prox_arm = t + per_arm
            with perfil.medir("armas.cuadro"):
                armas.analizar(m.completo, personas.tracks_actuales, t)

        # ------------------------------------------- senales -> S1 <-> S2 ---
        if cerebro.estado != "S0":
            cerebro.observar_senales(t, armas.hay_indicio(t), postura.senales(t))

        # ------------------------------------------------------------ fusion
        pc = conteo_vigilia if cerebro.estado == "S0" else personas.people_count(t)
        confirmada, conf_arma, n_obs = armas.sostenida(t)
        alta = armas.nivel_alto(t)
        indicio = armas.hay_indicio(t)

        if t >= prox_fus:
            prox_fus = t + per_fus
            ev = cerebro.evaluar(t, pc, confirmada, conf_arma, indicio,
                                 personas.caja_grupo(), arma_alta=alta)
            if ev is not None:
                ev.origen = nombre
                por_id[ev.event_id] = ev
                ev.evidence_url = str(evidencia.solicitar(ev))
                ev.guardar(dir_evt)
                eventos.append(ev)
                ultimo_evento = (ev.nombre, ev.confidence, ev.severity)
                print(f"   [{_reloj(t)}] {ev.nombre:<28} {ev.confidence:>4.0%}"
                      f"   personas {ev.people_count}   atacantes {ev.atacantes}"
                      f"   [{ev.event_type}]")

            sp = postura.senales(t)
            filas.append({
                "t": round(t, 2), "estado": cerebro.estado,
                "people_count": pc, "atacantes": max(0, pc - cerebro.atendientes),
                "arma_confirmada": int(confirmada), "arma_conf": round(conf_arma, 4),
                "arma_obs": n_obs, "arma_indicio": int(indicio),
                "arma_alta": int(alta),
                "pose_apuntar": int(sp["apuntar"]),
                "pose_en_suelo": int(sp["en_suelo"]), "pose_n": sp["n_activas"],
                "clasificacion": cerebro.clasificacion,
                "evento": ev.event_type if ev is not None else "",
            })

        # ---------------------------------------------------------- anotacion
        if cfg.salida.guardar_video_anotado and not args.sin_video:
            t_dib = time.perf_counter()
            if escritor is None:
                escritor = cv2.VideoWriter(
                    str(dir_vid / f"{nombre}_anotado.mp4"),
                    cv2.VideoWriter_fourcc(*"mp4v"),
                    cfg.fuente.fps_base, (fuente.ancho_b, fuente.alto_b))
            lienzo = m.pequeno.copy()
            visibles = personas.tracks_actuales if cerebro.estado != "S0" else []
            dibujar(lienzo, panel, fuente, cerebro.estado, visibles,
                    armas.para_dibujar(),
                    armas.cajas_confirmadas(t) if cerebro.estado != "S0" else [], {
                        "t": t, "pc": pc, "atacantes": max(0, pc - cerebro.atendientes),
                        "arma_conf": conf_arma, "arma_conf_ok": confirmada,
                        "arma_indicio": indicio,
                        "posturas": postura.posturas if cerebro.estado != "S0" else [],
                        "pose": postura.senales(t) if cerebro.estado != "S0" else {},
                        "evento": ultimo_evento,
                        "clasificacion": cerebro.nombre_clasificacion(),
                    })
            escritor.write(lienzo)
            perfil.sumar("dibujado+video", time.perf_counter() - t_dib)

        evidencia.procesar(t)

        if t >= prox_aviso:
            prox_aviso = t + 15.0
            print(f"   ... {t:6.1f}s  {ESTADO_ES[cerebro.estado]}  personas={pc}", flush=True)

    # --------------------------------------------------------------- cierre --
    if t_ult is not None:
        confirmada, conf_arma, _ = armas.sostenida(t_ult)
        pc_f = conteo_vigilia if cerebro.estado == "S0" else personas.people_count(t_ult)
        ev = cerebro.evaluar(t_ult, pc_f, confirmada, conf_arma,
                             armas.hay_indicio(t_ult), personas.caja_grupo(),
                             arma_alta=armas.nivel_alto(t_ult))
        if ev is not None:
            ev.origen = nombre
            por_id[ev.event_id] = ev
            ev.evidence_url = str(evidencia.solicitar(ev))
            ev.guardar(dir_evt)
            eventos.append(ev)
            print(f"   [{_reloj(t_ult)}] {ev.nombre:<28} {ev.confidence:>4.0%}"
                  f"   personas {ev.people_count}   atacantes {ev.atacantes}"
                  f"   [{ev.event_type}]  (cierre)")

    armas.cerrar()
    evidencia.cerrar()
    if escritor is not None:
        escritor.release()

    ruta_csv = dir_vid / f"{nombre}_ventanas.csv"
    if cfg.salida.guardar_csv and filas:
        with open(ruta_csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLUMNAS)
            w.writeheader()
            w.writerows(filas)

    # Este CSV no comprobaba `guardar_csv` y se escribia siempre.
    if cfg.salida.guardar_csv and armas.log_senales:
        with open(dir_vid / f"{nombre}_detecciones.csv", "w", newline="",
                  encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(armas.log_senales[0].keys()))
            w.writeheader()
            w.writerows(armas.log_senales)

    reloj = time.perf_counter() - t0_reloj
    dur = t_ult or 0.0
    total = sum(ocupacion.values()) or 1.0

    n_norm = sum(1 for f in filas if f["clasificacion"] == "normal_activity")
    notif = len(eventos)
    print(f"\n   --- {nombre} ---")
    print(f"   video {dur:.1f} s  procesado en {reloj:.1f} s  ({dur / reloj:.2f}x tiempo real)")
    print("   ocupacion: " + "  ".join(f"{k} {v / total * 100:4.1f}%"
                                       for k, v in ocupacion.items()))
    if filas:
        n = len(filas)
        print(f"   diagnostico sobre {n} ventanas:")
        print(f"      arma      : {sum(1 for f in filas if f['arma_indicio']):3d} con indicio, "
              f"{sum(1 for f in filas if f['arma_confirmada']):3d} confirmada, "
              f"conf max {max((f['arma_conf'] for f in filas), default=0):.0%}")
        print(f"      postura   : {sum(1 for f in filas if f['pose_apuntar']):3d} apuntar, "
              f"{sum(1 for f in filas if f['pose_en_suelo']):3d} en el suelo, "
              f"{sum(1 for f in filas if f['pose_n'] >= 2):3d} con >=2 senales")
        print(f"      descartes : {armas.resumen_descartes()}")
    if filas:
        pct = n_norm / len(filas) * 100
        print(f"   clasificacion: {pct:5.1f}% ACTIVIDAD NORMAL  ·  "
              f"{100 - pct:4.1f}% con alerta")
    print(f"   eventos emitidos: {len(eventos)}")
    perfil.resumen(ocupacion, reloj, dur)
    return eventos


def main():
    ap = argparse.ArgumentParser(description="Agente de deteccion VecindApp Seguro")
    ap.add_argument("--video", help="ruta local, URL (http/https/rtsp), o el numero "
                                    "de un video de videos_cloudinary.json. "
                                    "Por defecto: todos los de videos/entrada/")
    ap.add_argument("--config", default=str(RAIZ / "config_modelo.yaml"))
    ap.add_argument("--inicio", type=float, default=0.0)
    ap.add_argument("--fin", type=float, default=None)
    ap.add_argument("--sin-video", action="store_true", help="no generar el video anotado")
    ap.add_argument("--sin-perfil", action="store_true", help="no medir tiempo por componente")
    args = ap.parse_args()

    cfg = cfg_mod.cargar(args.config)
    if args.video:
        videos = [resolver(args.video, cfg)]
    else:
        entrada = cfg.ruta("videos/entrada")
        videos = sorted(p for p in entrada.iterdir()
                        if p.is_file() and p.suffix.lower() in EXTENSIONES)
    if not videos:
        print(f"No hay videos. Deja tus archivos en {cfg.ruta('videos/entrada')}")
        return

    print(f"Videos a analizar: {len(videos)}")
    total, fallidos, notif = 0, 0, 0
    for v in videos:
        if not es_url(v) and not Path(v).exists():
            print(f"  no existe: {v}")
            fallidos += 1
            continue
        try:
            evs = analizar(v, cfg, args)
            total += len(evs)
            notif += sum(1 for e in evs if e.event_type == "robbery_highly_likely")
        except Exception as exc:
            fallidos += 1
            print(f"   ERROR en {nombre_fuente(v)}: {exc}")

    print(f"\n=== {total} evento(s) en {len(videos) - fallidos} video(s) — "
          f"{notif} de gravedad alta ===")
    if fallidos:
        print(f"    {fallidos} video(s) no se pudieron procesar")
    print(f"Eventos y clips en: {cfg.ruta(cfg.salida.dir_eventos)}")


if __name__ == "__main__":
    main()
