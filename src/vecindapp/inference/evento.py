"""
Evento emitido por el agente.

TAXONOMIA
---------
Toda ventana de decision recibe una CLASIFICACION; solo dos de las tres
generan evento y notificacion:

    ACTIVIDAD NORMAL ......... no hay indicios. No emite evento: seria absurdo
                               generar uno por segundo. Se reporta en el panel,
                               en el CSV y en el resumen del video.
    POSIBLE ATRACO ........... arma confirmada y validada por contexto.
    ATRACO ALTAMENTE PROBABLE  arma confirmada MAS otra senal independiente.

Se retiro el nivel "ACTIVIDAD SOSPECHOSA": generaba ruido en el registro sin
aportar una decision al usuario. Lo que antes caia ahi ahora es ACTIVIDAD
NORMAL, y queda igualmente trazado en el CSV a traves de las columnas de senal.

El numero de sospechosos es un campo (`multiple_suspects`), no un tipo: la
cantidad de personas es un atributo del evento, no una clase distinta.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

NORMAL = "normal_activity"

# tipo -> (nombre visible, gravedad, notifica, prioridad para la escalada)
TIPOS = {
    "possible_robbery":      ("POSIBLE ATRACO",            "medium", True, 1),
    "robbery_highly_likely": ("ATRACO ALTAMENTE PROBABLE", "high",   True, 2),
}

NOMBRE = {k: v[0] for k, v in TIPOS.items()}
NOMBRE[NORMAL] = "ACTIVIDAD NORMAL"
GRAVEDAD = {k: v[1] for k, v in TIPOS.items()}
GRAVEDAD[NORMAL] = "none"
NOTIFICA = {k: v[2] for k, v in TIPOS.items()}
NOTIFICA[NORMAL] = False
PRIORIDAD = {k: v[3] for k, v in TIPOS.items()}
PRIORIDAD[NORMAL] = 0

# para el nombre de archivo
SLUG = {
    "possible_robbery": "posible-atraco",
    "robbery_highly_likely": "atraco-altamente-probable",
}


@dataclass
class Evento:
    event_type: str
    confidence: float
    detected_at: str
    t_video: float
    people_count: int
    atacantes: int
    detections: list[dict] = field(default_factory=list)
    zone: str | None = None
    business_id: str = "business-001"
    camera_id: str = "cam-01"
    origen: str = "video"
    event_id: str = ""
    evidence_url: str | None = None
    review_status: str = "pending_review"

    def __post_init__(self):
        if not self.event_id:
            marca = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            self.event_id = f"evt-{self.camera_id}-{marca}-{uuid.uuid4().hex[:3]}"

    # --------------------------------------------------------- propiedades --
    @property
    def severity(self) -> str:
        return GRAVEDAD.get(self.event_type, "low")

    @property
    def nombre(self) -> str:
        return NOMBRE.get(self.event_type, self.event_type)

    @property
    def notifica(self) -> bool:
        return NOTIFICA.get(self.event_type, False)

    @property
    def multiple_suspects(self) -> bool:
        return self.atacantes >= 2

    @property
    def url_evidencia(self) -> str | None:
        """Ruta del clip RELATIVA al directorio de trabajo.

        Se guardaba absoluta, lo que incrustaba el nombre de usuario y el arbol
        de carpetas de la maquina en cada evento. Eso viaja a cualquier sitio
        donde se publique el JSON, y ademas la ruta no sirve en otra maquina.
        """
        if self.evidence_url is None:
            return None
        ruta = Path(self.evidence_url)
        try:
            return ruta.relative_to(Path.cwd()).as_posix()
        except ValueError:
            return f"{ruta.parent.name}/{ruta.name}" if ruta.parent.name else ruta.name

    @property
    def base(self) -> str:
        """Nombre de archivo legible y DETERMINISTA: reanalizar un video
        reemplaza sus eventos en vez de acumular duplicados."""
        minutos, segundos = divmod(int(self.t_video), 60)
        tipo = SLUG.get(self.event_type, self.event_type)
        return (f"{self.origen}__{minutos:02d}m{segundos:02d}s__{tipo}"
                f"__c{round(self.confidence * 100):02d}")

    @staticmethod
    def ahora_iso() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # ------------------------------------------------------------ salidas --
    def a_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "business_id": self.business_id,
            "camera_id": self.camera_id,
            "event_type": self.event_type,
            "event_label": self.nombre,
            "severity": self.severity,
            "notify": self.notifica,
            "confidence": round(self.confidence, 4),
            "detected_at": self.detected_at,
            "zone": self.zone,
            "people_count": self.people_count,
            "multiple_suspects": self.multiple_suspects,
            "detections": self.detections,
            "evidence_url": self.url_evidencia,
            "review_status": self.review_status,
            "_t_video_seg": round(self.t_video, 2),
            "_atacantes": self.atacantes,
            # De que video/camara salio. El nombre del fichero no sirve para
            # recuperarlo: el slug convierte los espacios en guiones bajos.
            "_origen": self.origen,
        }

    def guardar(self, carpeta: Path) -> Path:
        carpeta.mkdir(parents=True, exist_ok=True)
        destino = carpeta / f"{self.base}.json"
        destino.write_text(json.dumps(self.a_dict(), indent=2, ensure_ascii=False),
                           encoding="utf-8")
        return destino
