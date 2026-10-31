"""Vocabulario de estados del dominio (ME-ContratosAPI, edición 1.3).

Lo comparten la persistencia, los servicios y los esquemas de la API. Los
valores son los del contrato público: cambiarlos rompe a los clientes y exige
migración. Añadir uno nuevo también requiere acuerdo, porque los clientes
pueden tratar los catálogos de forma exhaustiva.
"""

from enum import StrEnum


class Role(StrEnum):
    BUSINESS = "negocio"
    AUTHORITY = "autoridad"


class AccountStatus(StrEnum):
    ACTIVE = "active"
    PENDING_EMAIL_VERIFICATION = "pending_email_verification"
    DISABLED = "disabled"


class ChallengeStatus(StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"
    EXPIRED = "expired"
    # Reemplazado por un reenvío (AUTH-RESEND); ya no se puede consumir.
    SUPERSEDED = "superseded"


class DeviceStatus(StrEnum):
    ONLINE = "online"
    OFFLINE = "offline"
    UNKNOWN = "unknown"


class EquipmentType(StrEnum):
    IP = "ip"
    DVR = "dvr"
    NVR = "nvr"


class MonitoringStatus(StrEnum):
    PENDING = "pending"
    MONITORED = "monitored"
    OFFLINE = "offline"
    UNKNOWN = "unknown"


class TransmissionStatus(StrEnum):
    """Envío de video de la app transmisora. Pausar no borra la cámara."""

    ACTIVE = "active"
    PAUSED = "paused"


class ProducerStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class EventType(StrEnum):
    """Tipos normalizados conocidos. La columna es abierta: no prueban delito."""

    POSSIBLE_ROBBERY = "possible_robbery"
    POSSIBLE_MULTIPLE_ROBBERY = "possible_multiple_robbery"


class Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class DecisionOutcome(StrEnum):
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class EvidenceStatus(StrEnum):
    PROCESSING = "processing"
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class ActivityKind(StrEnum):
    DETECTION_RECEIVED = "detection_received"
    DECISION_RECORDED = "decision_recorded"
    CORRECTION_RECORDED = "correction_recorded"


class ChangeKind(StrEnum):
    """Tipo de cambio publicado en el registro de sincronización (LIVE-SYNC)."""

    EVENT_CREATED = "event_created"
    REVIEW_UPDATED = "review_updated"
    EVIDENCE_UPDATED = "evidence_updated"


class NoticeKind(StrEnum):
    OWN = "own"
    AUTHORITY = "authority"
    NEARBY = "nearby"


class DeliveryChannel(StrEnum):
    MOBILE_PUSH = "mobile_push"
    WEB_PUSH = "web_push"


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DELIVERED = "delivered"
    FAILED = "failed"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class SubscriptionStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
