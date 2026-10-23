"""
Deteccion de armas con FILTROS DE CONTEXTO.

EL PROBLEMA MEDIDO
------------------
Sobre 19 minutos de operacion normal (1149 ventanas, 13 videos):

    detecciones de arma ............ 51,3 % de las ventanas
    trazas CONFIRMADAS ............. 27,1 % de las ventanas
    confianza sobre normal ......... p50 0,506 · p90 0,709 · max 0,809
    confianza sobre incidentes ..... 0,45 - 0,79

Las dos distribuciones se solapan por completo: **la confianza no separa un
arma real de un falso positivo**. Subir el umbral no sirve.

LA SOLUCION: FILTRAR POR CONTEXTO, NO POR CONFIANZA
---------------------------------------------------
Al medir DONDE caen los falsos positivos aparecio el patron:

    01_Normal .... 101 detecciones en 18 celdas · top-3 concentra 70 %
    02_Normal ....  42 detecciones en 12 celdas · top-3 concentra 71 %
    03_Normal ....  19 detecciones en  5 celdas · top-3 concentra 89 %

Una sola celda produjo 45 de 101 detecciones. No es ruido aleatorio: son
objetos estaticos --productos en un estante, carteles, electrodomesticos-- que
el modelo confunde con un arma, siempre en el mismo punto.

Ademas: solo el 43 % cae dentro de la caja de una persona, y el tamano mediano
del "arma" detectada es el 26 % del area de la persona, fisicamente absurdo.

Efecto conjunto medido sobre 162 falsos positivos:

    B  fondo estatico ........................ elimina 78 %
    B + C  (dentro de persona, area <= 0,15) . elimina 94 %
    B + C + A  (muneca <= 0,35) .............. elimina 99 %

Y los supervivientes quedan en confianza <= 0,41, por debajo del umbral de
confirmacion de traza (0,45). Falsos positivos efectivos: cero.

NIVEL DE RIESGO DE CADA FILTRO
------------------------------
  B  fondo estatico ....... descarte duro. Bajo riesgo: un arma real no
                            permanece inmovil en el mismo punto durante minutos.
  C  persona + tamano ..... descarte duro con umbral holgado.
  A  proximidad a la mano . NO descarta: penaliza la confianza. La muneca falla
                            el 10 % de las veces y un brazo extendido apuntando
                            puede alejar el arma; descartar ahi seria temerario.

REVISION DE OCTUBRE DE 2026: QUE ESTRATEGIA Y QUE FILTRO TEMPORAL
-----------------------------------------------------------------
Una sola pasada instrumentada sobre los 25 videos etiquetados (12 con arma,
13 de operacion normal; 3215 cuadros a 2 fps) registro cada deteccion cruda
con su contexto, y el barrido se hizo despues OFFLINE. AUC a nivel de video
(12x13 = 156 pares; 0,50 = moneda al aire):

    cuadro completo @416 + filtros ..... 0,724   IC 95 % [0,506 · 0,904]
    multiescala (416 U 640) ............ 0,673
    cuadro completo @640 + filtros ..... 0,567
    recortes de persona @640 (traza) ... 0,625
    recortes de persona @640 (suelta) .. 0,455   <- por debajo del azar

1. EL CUADRO COMPLETO A 416 GANA, y ademas es el mas barato: 45 ms frente a
   188 ms de los recortes. 4,2x menos coste. Lo contraintuitivo es que 416
   bate a 640 (dAUC +0,157; P(mejor) 94 %): el modelo se entreno con armas
   que ocupaban buena parte del encuadre, y agrandar la entrada las aleja de
   esa escala en vez de acercarlas.

2. LOS FILTROS DE CONTEXTO SE QUEDAN. Suben el AUC de 0,673 a 0,724: el de
   tamano aporta +0,04 y la penalizacion por mano otros +0,03.

3. FUERA LA TRAZA ESPACIAL. Enlazar detecciones por cercania premia al falso
   positivo ESTATICO --el mobiliario no se mueve, acumula observaciones en la
   misma celda-- y castiga al arma real, que se desplaza y rompe el enlace.
   Comparadas al MISMO recall sobre los mismos videos:

       recall   traza espacial   conteo temporal
       11/12      inalcanzable         7/13 NEG
        8/12      inalcanzable         3/13 NEG
        6/12          3/13 NEG         2/13 NEG
        3/12          1/13 NEG         0/13 NEG

   La traza espacial no pasa de 6/12 ni forzandola. La sustituye un conteo
   temporal SIN posicion: >= N detecciones sobre el umbral en una ventana de
   W segundos, en cualquier parte del cuadro.

SUBIR EL UMBRAL NO SIRVE; SUBIR LA PERSISTENCIA SI
--------------------------------------------------
Partiendo de 3 detecciones en 4 s, subir SOLO el umbral inferior:

    umbral   POSIBLE ATRACO   falsas alarmas
     0,25         8/12             3/13
     0,30         6/12             3/13      -2 positivos, 0 falsas menos
     0,35         6/12             3/13      -2 positivos, 0 falsas menos
     0,40         3/12             2/13      -5 positivos, 1 falsa menos
     0,50         1/12             2/13      -7 positivos, 1 falsa menos

La razon esta en el reparto: el negativo mas alto puntua 0,64 y DIEZ de los
doce positivos quedan por debajo de el. Cualquier umbral que elimine ese
falso positivo elimina antes diez verdaderos.

La persistencia si separa. Al MISMO recall de 6/12:
    umbral 0,35 · 3 detecciones .... 3/13 falsas alarmas
    umbral 0,25 · 5 detecciones .... 2/13 falsas alarmas

Por eso el nivel alto se decide por CUANTAS VECES se ve el arma, no por lo
seguro que este el modelo en un cuadro suelto.

DONDE CALIBRAR: EN EL PIPELINE, NO OFFLINE
------------------------------------------
El barrido offline corre el detector en TODOS los cuadros; el pipeline solo
lo corre en S1+ (dos personas o mas). Un conteo calibrado offline NO
transfiere: predecia 6/12 en el nivel alto y el pipeline dio 3/12. Los
valores definitivos se calibraron sobre los `*_detecciones.csv` que escribe
el propio pipeline, que ya llevan dentro el gating de estados:

    regla del nivel alto             POS      NEG
    pico >= 0,65 ..............      1/12     0/13
    4 detecciones en 4 s ......      6/12     2/13
    5 detecciones en 4 s ......      4/12     1/13
    6 detecciones en 4 s ......      3/12     1/13
    7 detecciones en 4 s ......      3/12     0/13   <- elegida
    8 detecciones en 4 s ......      2/12     0/13

PUNTO DE OPERACION RESULTANTE (umbral 0,25 · ventana 4 s)
---------------------------------------------------------
    POSIBLE ATRACO ............ 7/12 positivos · 2/13 negativos   (3 det)
    ATRACO ALTAMENTE PROBABLE . 3/12 positivos · 0/13 negativos   (7 det
                                o pico >= 0,65)

Frente al 3/11 y 3/11 de la configuracion anterior: el recall sube del 27 %
al 58 % y las falsas alarmas bajan del 27 % al 15 %, a 4,2x menos coste.
A 2 fps, 7 detecciones en 4 s son 7 cajas en 8 oportunidades: el arma tiene
que estar ahi de forma practicamente continua.

LIMITE QUE NO DESAPARECE
------------------------
AUC 0,724 con intervalo de confianza que roza 0,50. El detector sigue sin
discriminar de forma fiable un arma de un objeto de tienda: dos videos de
operacion normal (04_Normal 0,63 · 11_Normal 0,64) puntuan por encima de 8 de
los 12 positivos. Esto es lo mejor que se puede extraer de ESTE modelo; la
unica via real es reentrenar con los 12 positivos y 13 negativos del dominio.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import dataclass

from ultralytics import YOLO

MUNECA_I, MUNECA_D = 9, 10


@dataclass
class DetArma:
    t: float
    conf: float                  # confianza efectiva, ya penalizada
    conf_cruda: float
    xyxy: tuple[float, float, float, float]
    origen: str                  # "recorte" | "latido"
    con_contexto: bool = False   # se pudo verificar contra personas


@dataclass
class SenalArma:
    """Lo que se dibuja cuando la senal esta confirmada: la ultima caja vista,
    con el pico y el numero de observaciones de la ventana temporal."""
    xyxy: tuple[float, float, float, float]
    pico: float
    n: int


class MapaFondo:
    """
    Marca como fondo las celdas del cuadro que producen detecciones de forma
    repetida Y DISPERSA EN EL TIEMPO. La dispersion importa: una rafaga de 10
    detecciones en 5 segundos es un evento; 10 repartidas en dos minutos son
    mobiliario.
    """

    def __init__(self, rejilla: int, min_det: int, ventana_seg: float, span_min_seg: float):
        self.rejilla = int(rejilla)
        self.min_det = int(min_det)
        self.ventana = float(ventana_seg)
        self.span_min = float(span_min_seg)
        self.hist: deque[tuple[float, tuple[int, int]]] = deque(maxlen=4000)

    def celda(self, cx: float, cy: float, ancho: int, alto: int) -> tuple[int, int]:
        return (min(self.rejilla - 1, int(cx / max(ancho, 1) * self.rejilla)),
                min(self.rejilla - 1, int(cy / max(alto, 1) * self.rejilla)))

    def registrar(self, celda, t: float) -> None:
        self.hist.append((t, celda))

    def es_fondo(self, celda, t: float) -> bool:
        t0 = t - self.ventana
        tiempos = [ts for ts, c in self.hist if c == celda and ts >= t0]
        if len(tiempos) < self.min_det:
            return False
        return (max(tiempos) - min(tiempos)) >= self.span_min


class DetectorArmas:
    def __init__(self, cfg):
        self.modelo = YOLO(str(cfg.ruta(cfg.armas.modelo)))
        self.conf = float(cfg.armas.conf)
        self.conf_dibujo = float(cfg.armas.get("conf_dibujo", 0.35))
        self.lat = cfg.armas.latido
        self.act = cfg.armas.activo
        # ESTRATEGIA DE INFERENCIA en S1+: "completo" (un pase sobre el cuadro
        # entero) o "recorte" (un pase por persona). Medido sobre los 25 videos
        # etiquetados: ver la cabecera de este modulo.
        self.modo = str(cfg.armas.get("modo", "completo")).strip().lower()

        f = cfg.armas.get("filtros", {})
        self.f_persona = bool(f.get("dentro_de_persona", True))
        # <= 0 desactiva el filtro de tamano
        self.f_area_max = float(f.get("area_max_rel", 0.0))
        fo = f.get("fondo", {})
        self.f_fondo = bool(fo.get("activo", True))
        self.mapa = MapaFondo(fo.get("rejilla", 16), fo.get("min_detecciones", 4),
                              fo.get("ventana_seg", 120.0), fo.get("span_min_seg", 25.0))
        ma = f.get("mano", {})
        self.f_mano = bool(ma.get("activo", True))
        self.mano_dist = float(ma.get("dist_max", 0.35))
        self.mano_pen = float(ma.get("penalizacion", 0.55))
        self.sin_ctx_pen = float(f.get("penalizacion_sin_contexto", 0.75))

        # CONTEO TEMPORAL sin componente espacial. Sustituye a la traza: ver
        # el punto 3 de la cabecera de este modulo.
        so = cfg.armas.get("sostenido", {})
        self.s_activo = bool(so.get("activo", True))
        self.s_umbral = float(so.get("umbral", 0.25))
        self.s_min_det = int(so.get("min_detecciones", 3))
        self.s_ventana = float(so.get("ventana_seg", 4.0))
        # Nivel alto: mas persistencia sobre el MISMO umbral. Es la via
        # principal; el pico queda como atajo para el avistamiento muy nitido.
        al = cfg.armas.get("alto", {})
        self.a_min_det = int(al.get("min_detecciones", 7))
        self.a_ventana = float(al.get("ventana_seg", self.s_ventana))
        self.pico_alto = float(cfg.armas.get("pico_alto", 0.65))

        self.ancho_cuadro = 1280.0
        self._turno = 0                        # reparto por turnos de los recortes
        self.log_senales: list[dict] = []      # cada deteccion, para recalibrar
        self.historial: deque[DetArma] = deque(maxlen=1200)
        self.ultimas: list[DetArma] = []
        self.descartes = defaultdict(int)      # diagnostico: por que se descarto

    # ------------------------------------------------------------- publico --
    def analizar(self, cuadro, tracks, t: float) -> list[DetArma]:
        """S1+: un pase del detector, segun `armas.modo`, mas filtrado por
        contexto. Las personas se siguen usando para filtrar aunque la
        inferencia sea sobre el cuadro completo."""
        if self.modo == "completo":
            return self._analizar_completo(cuadro, tracks, t)
        return self._analizar_recortes(cuadro, tracks, t)

    def _analizar_completo(self, cuadro, tracks, t: float) -> list[DetArma]:
        """
        UN SOLO pase sobre el cuadro entero.

        Mas barato que los recortes (un pase en vez de `max_crops`) y no
        depende de que el seguidor tenga una caja: un arma sobre el mostrador,
        o sostenida por alguien a quien el detector de personas no vio, sigue
        siendo visible.
        """
        self.ancho_cuadro = float(cuadro.shape[1])
        r = self.modelo.predict(cuadro, imgsz=self.act.imgsz,
                                conf=self.conf, verbose=False)[0]
        crudas = []
        if r.boxes is not None:
            crudas = [DetArma(t, float(c), float(c), tuple(b), "completo")
                      for b, c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist())]
        return self._registrar(self._filtrar(crudas, cuadro, tracks, t), t)

    def _analizar_recortes(self, cuadro, tracks, t: float) -> list[DetArma]:
        """
        Un pase por persona, repartido POR TURNOS. Con max_crops=2 y 3
        personas cada una se revisa cada 1,5 s en vez de dejar permanentemente
        sin revisar a la mas pequena.
        """
        if not tracks:
            return self._registrar([], t)

        orden = sorted(tracks, key=lambda k: -(k.ancho * k.alto))
        n = min(int(self.act.max_crops), len(orden))
        sel = [orden[(self._turno + i) % len(orden)] for i in range(n)]
        self._turno = (self._turno + n) % max(1, len(orden))

        margen = float(self.act.margen_crop)
        cajas = []
        for tk in sel:
            x1, y1, x2, y2 = tk.xyxy
            mx, my = (x2 - x1) * margen, (y2 - y1) * margen
            cajas.append((x1 - mx, y1 - my, x2 + mx, y2 + my))
        crudas = self._inferir(cuadro, cajas, self.act.imgsz, "recorte", t)
        return self._registrar(self._filtrar(crudas, cuadro, tracks, t), t)

    def latido(self, cuadro, t: float) -> list[DetArma]:
        """S0: una pasada sobre el cuadro completo. Sin personas que consultar,
        solo se puede aplicar el filtro de fondo y una penalizacion."""
        r = self.modelo.predict(cuadro, imgsz=self.lat.imgsz, conf=self.conf, verbose=False)[0]
        crudas = []
        if r.boxes is not None:
            crudas = [DetArma(t, float(c), float(c), tuple(b), "latido")
                      for b, c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist())]
        return self._registrar(self._filtrar(crudas, cuadro, [], t), t)

    def sostenida(self, t: float) -> tuple[bool, float, int]:
        """
        (confirmada, pico de la ventana, numero de detecciones sobre umbral).

        La confirmacion exige PERSISTENCIA EN EL TIEMPO, no en el espacio:
        >= `min_detecciones` por encima de `umbral` dentro de los ultimos
        `ventana_seg`, caigan donde caigan en el cuadro.
        """
        sobre = self._sobre_umbral(t)
        pico = max((d.conf for d in sobre), default=0.0)
        if not self.s_activo:
            return bool(sobre), pico, len(sobre)
        return len(sobre) >= self.s_min_det, pico, len(sobre)

    def nivel_alto(self, t: float) -> bool:
        """
        Habilita ATRACO ALTAMENTE PROBABLE. Dos vias, y basta una:

          - PERSISTENCIA: >= `alto.min_detecciones` en `alto.ventana_seg`.
            Es la via principal: 3/12 positivos con 0/13 falsas alarmas,
            frente a 1/12 del criterio por pico solo.
          - PICO: un avistamiento muy nitido (>= `pico_alto`). Sobre este
            material no suma ningun positivo --los que superan 0,65 ya entran
            por persistencia-- pero cubre el atraco breve y no cuesta nada.
        """
        confirmada, pico, _ = self.sostenida(t)
        if not confirmada:
            return False
        if len(self._sobre_umbral(t, self.a_ventana)) >= self.a_min_det:
            return True
        return pico >= self.pico_alto

    def hay_indicio(self, t: float, ventana: float = 3.0) -> bool:
        return any(d.t >= t - ventana for d in self.historial)

    def cajas_confirmadas(self, t: float) -> list[SenalArma]:
        """Para el dibujado: la ultima caja de la senal, si esta confirmada."""
        confirmada, pico, n = self.sostenida(t)
        if not confirmada:
            return []
        ultima = max(self._sobre_umbral(t), key=lambda d: d.t)
        return [SenalArma(ultima.xyxy, pico, n)]

    def para_dibujar(self) -> list[DetArma]:
        return [d for d in self.ultimas if d.conf >= self.conf_dibujo]

    def resumen_descartes(self) -> str:
        if not self.descartes:
            return "sin descartes"
        return " · ".join(f"{k}: {v}" for k, v in sorted(self.descartes.items(),
                                                         key=lambda kv: -kv[1]))

    # ------------------------------------------------------------- interno --
    def _inferir(self, cuadro, cajas, imgsz, origen, t) -> list[DetArma]:
        alto, ancho = cuadro.shape[:2]
        self.ancho_cuadro = float(ancho)
        recortes, origenes = [], []
        for x1, y1, x2, y2 in cajas:
            a, b = max(0, int(x1)), max(0, int(y1))
            c, d = min(ancho, int(x2)), min(alto, int(y2))
            if c - a < 24 or d - b < 24:
                continue
            recortes.append(cuadro[b:d, a:c])
            origenes.append((a, b))
        if not recortes:
            return []
        dets = []
        for r, (ox, oy) in zip(
            self.modelo.predict(recortes, imgsz=imgsz, conf=self.conf, verbose=False), origenes
        ):
            if r.boxes is None:
                continue
            for caja, cf in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist()):
                x1, y1, x2, y2 = caja
                dets.append(DetArma(t, float(cf), float(cf),
                                    (x1 + ox, y1 + oy, x2 + ox, y2 + oy), origen))
        return dets

    def _filtrar(self, crudas: list[DetArma], cuadro, tracks, t: float) -> list[DetArma]:
        alto, ancho = cuadro.shape[:2]
        supervivientes = []
        for d in crudas:
            x1, y1, x2, y2 = d.xyxy
            cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            area = max(1.0, (x2 - x1) * (y2 - y1))

            # --- B: fondo estatico. Se registra SIEMPRE, antes de filtrar, para
            #        que la celda pueda acumular evidencia de ser mobiliario.
            celda = self.mapa.celda(cx, cy, ancho, alto)
            self.mapa.registrar(celda, t)
            if self.f_fondo and self.mapa.es_fondo(celda, t):
                self.descartes["fondo estatico"] += 1
                continue

            # --- C: dentro de una persona y de tamano plausible
            persona, area_rel = None, None
            for tk in tracks:
                px1, py1, px2, py2 = tk.xyxy
                if px1 <= cx <= px2 and py1 <= cy <= py2:
                    rel = area / max(1.0, (px2 - px1) * (py2 - py1))
                    if area_rel is None or rel < area_rel:
                        persona, area_rel = tk, rel

            if tracks and self.f_persona and persona is None:
                self.descartes["fuera de persona"] += 1
                continue
            if (self.f_area_max > 0 and area_rel is not None
                    and area_rel > self.f_area_max):
                self.descartes["tamano implausible"] += 1
                continue

            # --- A: proximidad a la mano -> PENALIZA, no descarta
            d.con_contexto = persona is not None
            if not d.con_contexto:
                d.conf = d.conf_cruda * self.sin_ctx_pen
            elif self.f_mano:
                dist = self._dist_muneca(cx, cy, persona)
                if dist is not None and dist > self.mano_dist:
                    d.conf = d.conf_cruda * self.mano_pen
                    self.descartes["lejos de la mano (penalizado)"] += 1

            supervivientes.append(d)
        return supervivientes

    def _dist_muneca(self, cx, cy, tk) -> float | None:
        k = getattr(tk, "kpts", None)
        if k is None:
            return None
        alto = max(tk.alto, 1.0)
        mejor = None
        for j in (MUNECA_I, MUNECA_D):
            if j >= len(k) or float(k[j][2]) < 0.4:
                continue
            d = math.dist((cx, cy), (float(k[j][0]), float(k[j][1]))) / alto
            mejor = d if mejor is None else min(mejor, d)
        return mejor

    def _sobre_umbral(self, t: float, ventana: float | None = None) -> list[DetArma]:
        """Detecciones de la ventana temporal que superan el umbral efectivo."""
        t0 = t - (self.s_ventana if ventana is None else ventana)
        return [d for d in self.historial if d.t >= t0 and d.conf >= self.s_umbral]

    def cerrar(self) -> None:
        """Nada que vaciar: el registro se escribe deteccion a deteccion."""

    def _registrar(self, dets: list[DetArma], t: float) -> list[DetArma]:
        self.historial.extend(dets)
        for d in dets:
            self.log_senales.append({
                "t": round(d.t, 2), "conf": round(d.conf, 4),
                "conf_cruda": round(d.conf_cruda, 4), "origen": d.origen,
                "con_contexto": int(d.con_contexto),
                "x1": round(d.xyxy[0], 1), "y1": round(d.xyxy[1], 1),
                "x2": round(d.xyxy[2], 1), "y2": round(d.xyxy[3], 1),
            })
        self.ultimas = dets
        return dets
