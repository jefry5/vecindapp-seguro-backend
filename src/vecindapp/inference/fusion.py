"""
Maquina de estados y reglas de decision.

QUE CAMBIO Y POR QUE (rediseno de octubre de 2026)
--------------------------------------------------
Medicion sobre 19 minutos de operacion normal (1149 ventanas, 13 videos):

    31 falsos positivos  =  uno cada 37 segundos

Atribucion de esos 31:
    arma involucrada ...... 16     violencia involucrada ... 16
    solo arma ............. 10     solo violencia ........... 9
    cinematica ............  3     sin senal identificable .. 3

Decisiones derivadas de ese dato:

  1. FUERA el clasificador de violencia (MC3-18). Sobre material normal
     disparaba en el 25 % de las ventanas evaluadas, y ni subiendo el umbral a
     0,99 bajaba del 8 %. No existe umbral que lo salve.

  2. FUERA la capa cinematica. En 1149 ventanas se activo 7 veces y las 3 que
     llegaron a evento fueron falsos positivos. Cero aportacion, coste de
     mantenimiento no nulo.

  3. El arma deja de validarse por CONFIANZA (las distribuciones de arma real y
     de falso positivo se solapan por completo) y pasa a validarse por
     CONTEXTO mas PERSISTENCIA TEMPORAL, en det_armas.py.

  4. (revision de octubre) El nivel superior ya no depende solo de que haya
     otra senal: tambien escala si el pico de confianza del arma es alto. La
     postura es escasa --`apuntar` aparece en el 0,6 % de las ventanas
     positivas-- asi que exigirla como unica via al nivel alto lo dejaba casi
     siempre vacio. Medido: pico >= 0,65 da 2/12 positivos con 0/13 falsas
     alarmas, de modo que el nivel superior es el fiable y el inferior el
     sensible.

Quedan dos familias de senal: ARMA (validada por contexto) y POSTURA (la capa
mas limpia del sistema: se activo con >=2 senales en 1 de 1149 ventanas).
"""

from __future__ import annotations

from collections import deque

from .evento import NORMAL, NOMBRE, PRIORIDAD, Evento

# Las senales de postura son booleanas y no tienen probabilidad propia. Estos
# valores nominales rellenan `confidence`; deben calibrarse cuando se disponga
# de video positivo etiquetado.
CONF_APUNTAR = 0.80
CONF_SUMISION = 0.70


def _punto_en_poligono(punto, poligono) -> bool:
    x, y = punto
    dentro = False
    n = len(poligono)
    for i in range(n):
        x1, y1 = poligono[i]
        x2, y2 = poligono[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-9) + x1):
            dentro = not dentro
    return dentro


def _parsear_zonas(crudo: dict) -> dict[str, list[tuple[float, float]]]:
    zonas = {}
    for nombre, texto in (crudo or {}).items():
        pts = []
        for par in str(texto).split():
            x, y = par.split(",")
            pts.append((float(x), float(y)))
        if len(pts) >= 3:
            zonas[nombre] = pts
    return zonas


class Cerebro:
    def __init__(self, cfg):
        self.cfg = cfg
        f = cfg.fusion
        self.ventana = float(f.ventana_decision_seg)
        self.cada = float(f.evaluar_cada_seg)
        self.atendientes = int(f.atendientes_fijos)
        self.cooldown = float(f.cooldown_seg)
        # SIEMPRE ACTIVO: sin gate de ">= 2 personas". Medido: con el gate,
        # 3 de 12 positivos pasaban el 100 % del video en S0 --donde el arma
        # solo se mira cada 5 s y sin contexto de personas-- porque el
        # detector solo veia UNA persona (el que atiende no se detecta tras
        # el mostrador). El gate existia para proteger al clasificador de
        # violencia, que ya no esta.
        self.siempre = bool(f.get("siempre_activo", False))
        # Cuantas personas hacen falta para salir de S0. El valor 2 asumia
        # "el que atiende mas el atacante", pero el que atiende no siempre se
        # detecta (mostrador, angulo): con 2, tres positivos pasaban el 100 %
        # del video sin ser examinados. Un atraco siempre tiene al menos UNA
        # persona en cuadro, asi que 1 es el umbral defendible.
        self.min_personas = int(f.get("min_personas_activar", 2))
        self.histeresis = float(cfg.personas.histeresis_salida_seg)
        self.zonas = _parsear_zonas(cfg.get("zonas"))

        vig = cfg.personas.vigilia
        self.hist_vigilia: deque[bool] = deque(maxlen=int(vig.muestras_ventana))
        self.confirmacion = int(vig.muestras_confirmacion)

        self.estado = "S1" if self.siempre else "S0"
        self.t_ultimo_multi = float("-inf")
        self.t_ultima_senal = float("-inf")
        self.transiciones: list[tuple[float, str, str]] = []

        # historiales que alimentan las reglas
        self.hist_pose: deque[tuple[float, bool, bool]] = deque(maxlen=600)  # (t, apuntar, sumision)
        self.hist_pc: deque[tuple[float, int]] = deque(maxlen=600)

        self.ultimo_evento: tuple[str, float] | None = None
        self.clasificacion = NORMAL            # estado reportado de cada ventana

    # ------------------------------------------------------------ estados --
    def _ir_a(self, nuevo: str, t: float) -> None:
        if nuevo != self.estado:
            self.transiciones.append((t, self.estado, nuevo))
            self.estado = nuevo

    def observar_vigilia(self, t: float, conteo_crudo: int) -> None:
        """S0: conteo simple de cajas. 2 de 3 muestras con >=2 personas -> S1."""
        if self.siempre:
            self._ir_a("S1", t)
            return
        self.hist_vigilia.append(conteo_crudo >= self.min_personas)
        if sum(self.hist_vigilia) >= self.confirmacion:
            self.hist_vigilia.clear()
            self.t_ultimo_multi = t
            self._ir_a("S1", t)

    def observar_actividad(self, t: float, people_count: int) -> None:
        if people_count >= self.min_personas:
            self.t_ultimo_multi = t
        elif not self.siempre and t - self.t_ultimo_multi > self.histeresis:
            self._ir_a("S0", t)

    def observar_senales(self, t: float, arma_indicio: bool, pose: dict) -> None:
        apuntar = bool(pose.get("apuntar"))
        # `manos_arriba` fue retirada: en un atraco real la victima se queda
        # paralizada, no levanta las manos. Solo producia falsos positivos.
        sumision = bool(pose.get("en_suelo"))
        self.hist_pose.append((t, apuntar, sumision))

        if arma_indicio or apuntar or sumision:
            self.t_ultima_senal = t
            if self.estado == "S1":
                self._ir_a("S2", t)
        elif self.estado == "S2" and t - self.t_ultima_senal > self.histeresis:
            self._ir_a("S1", t)

    # ------------------------------------------------------------- reglas --
    def evaluar(self, t: float, people_count: int, arma_confirmada: bool,
                arma_conf: float, arma_indicio: bool, caja_grupo=None,
                arma_alta: bool = False) -> Evento | None:
        t0 = t - self.ventana

        # El conteo que manda es el MAXIMO de la ventana: durante un forcejeo las
        # personas se ocluyen y el conteo cae justo en el momento del evento.
        self.hist_pc.append((t, int(people_count)))
        people_count = max(pc for ts, pc in self.hist_pc if ts >= t0)
        atacantes = max(0, people_count - self.atendientes)

        apuntar = any(a for ts, a, _ in self.hist_pose if ts >= t0)
        sumision = any(s for ts, _, s in self.hist_pose if ts >= t0)
        apoyo = apuntar or sumision

        # ----------------------------- escalera de decision -----------------
        if arma_confirmada and (arma_alta or apoyo):
            tipo = "robbery_highly_likely"
        elif arma_confirmada:
            tipo = "possible_robbery"
        elif apuntar and sumision:
            # sin arma visible, pero uno apunta y otro esta en el suelo:
            # visualmente eso es un atraco aunque el arma no se detecte
            tipo = "possible_robbery"
        else:
            # Todo lo demas es ACTIVIDAD NORMAL. No se emite evento --seria
            # absurdo generar uno por segundo-- pero la clasificacion se
            # reporta en el panel, el CSV y el resumen del video.
            self.clasificacion = NORMAL
            return None

        self.clasificacion = tipo
        if not self._pasa_cooldown(tipo, t):
            return None

        # ------------------------------------ confianza y detalle -----------
        conf_pose = max(CONF_APUNTAR if apuntar else 0.0,
                        CONF_SUMISION if sumision else 0.0)
        if tipo == "robbery_highly_likely":
            # El `max` importa: el nivel alto se alcanza tambien por PERSISTENCIA
            # (7 detecciones en 4 s) sin ninguna senal de postura. En ese caso
            # conf_pose vale 0 y la mezcla 0,6/0,4 reportaba 0,6*arma, o sea
            # MENOS confianza en el nivel alto que en el bajo por el mismo
            # fotograma. Medido en la corrida del corpus: 04_ConArma tenia pico
            # de arma 68 % y reportaba 41 %; 09_ConArma, 39 % -> 23 %. El nivel
            # alto nunca debe reportar menos que la evidencia que lo sostiene.
            confianza = max(arma_conf, 0.6 * arma_conf + 0.4 * conf_pose)
        else:
            confianza = arma_conf if arma_confirmada else conf_pose

        detecciones = []
        if arma_confirmada:
            detecciones.append({"type": "weapon", "confidence": round(arma_conf, 4)})
        if apuntar:
            detecciones.append({"type": "aiming_posture", "confidence": CONF_APUNTAR})
        if sumision:
            detecciones.append({"type": "submission_posture", "confidence": CONF_SUMISION})

        self.ultimo_evento = (tipo, t)
        return Evento(
            event_type=tipo,
            confidence=min(1.0, confianza),
            detected_at=Evento.ahora_iso(),
            t_video=t,
            people_count=people_count,
            atacantes=atacantes,
            detections=detecciones,
            zone=self._zona(caja_grupo),
            business_id=self.cfg.identidad.business_id,
            camera_id=self.cfg.identidad.camera_id,
        )

    def _pasa_cooldown(self, tipo: str, t: float) -> bool:
        if self.ultimo_evento is None:
            return True
        tipo_ant, t_ant = self.ultimo_evento
        if t - t_ant > self.cooldown:
            return True
        # dentro del enfriamiento solo pasa una escalada de gravedad
        return PRIORIDAD.get(tipo, 0) > PRIORIDAD.get(tipo_ant, 0)

    def _zona(self, caja_grupo) -> str | None:
        if not self.zonas or caja_grupo is None:
            return None
        x1, y1, x2, y2 = caja_grupo
        centro = ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
        for nombre, poli in self.zonas.items():
            if _punto_en_poligono(centro, poli):
                return nombre
        return None

    def nombre_clasificacion(self) -> str:
        return NOMBRE.get(self.clasificacion, self.clasificacion)
