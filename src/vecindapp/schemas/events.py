"""Módulos 3 y 4 — Incidencias, evidencia y decisiones (EVT-*, REV-*)."""

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from vecindapp.enums import (
    ActivityKind,
    DecisionOutcome,
    EvidenceStatus,
    ReviewStatus,
    Severity,
)
from vecindapp.schemas.common import InputModel, Point, Version
from vecindapp.schemas.context import CameraSummary


class NormalizedDetection(BaseModel):
    """Detección normalizada que recibe EVT-INGEST (puerto interno, no HTTP)."""

    producer_event_id: str = Field(min_length=1, max_length=200)
    camera_id: str = Field(min_length=1, max_length=64)
    occurred_at: AwareDatetime
    type: str = Field(min_length=1, max_length=64)
    severity: Severity
    evidence_ref: str | None = Field(default=None, max_length=255)
    model_version: str | None = Field(default=None, max_length=100)


class IngestResult(BaseModel):
    event_id: str
    version: int
    duplicate: bool


class EvidenceMeta(BaseModel):
    id: str
    status: EvidenceStatus
    media_type: str | None
    duration_ms: int | None


class DecisionOut(BaseModel):
    id: str
    outcome: DecisionOutcome
    actor_id: str
    actor_name: str
    reason: str | None
    decided_at: datetime
    observation: str | None


class BusinessRef(BaseModel):
    id: str
    name: str


class BusinessContext(BaseModel):
    id: str
    name: str
    point: Point | None
    address_label: str | None


class EventOut(BaseModel):
    id: str
    business_id: str
    camera: CameraSummary
    occurred_at: datetime
    type: str
    severity: Severity
    review_status: ReviewStatus
    version: int
    evidence: EvidenceMeta | None
    decision: DecisionOut | None
    received_at: datetime
    business: BusinessContext


class ActivityEntry(BaseModel):
    kind: ActivityKind
    occurred_at: datetime
    actor_name: str | None
    observation: str | None
    # Solo en `decision_recorded`: qué se decidió, para la trazabilidad.
    outcome: DecisionOutcome | None = None
    reason: str | None = None


class EventDetail(BaseModel):
    event: EventOut
    activity: list[ActivityEntry]


class EventSummary(BaseModel):
    id: str
    type: str
    severity: Severity
    review_status: ReviewStatus
    occurred_at: datetime
    version: int
    camera: CameraSummary
    business: BusinessRef


class EventPageSummary(BaseModel):
    pending_count: int
    scope: Literal["same_filters"] = "same_filters"


class EventPage(BaseModel):
    items: list[EventSummary]
    next_cursor: str | None
    summary: EventPageSummary | None = None


class EventFilters(InputModel):
    """Filtros de EVT-LIST. Nunca amplían el ámbito del actor.

    ``from`` es inclusivo y ``to`` exclusivo, sobre ``occurred_at``.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    cursor: str | None = None
    limit: int | None = None
    review_status: ReviewStatus | None = None
    severity: Severity | None = None
    camera_id: str | None = Field(default=None, max_length=64)
    q: str | None = Field(default=None, min_length=1, max_length=100)
    occurred_from: AwareDatetime | None = Field(default=None, alias="from")
    occurred_to: AwareDatetime | None = Field(default=None, alias="to")
    include_summary: bool = False


EvidenceCodec = Literal["original", "h264"]


class EvidenceAccess(BaseModel):
    evidence_id: str
    media_url: str
    # Null: el proveedor actual entrega una URL que no caduca.
    expires_at: datetime | None
    media_type: str
    duration_ms: int | None
    # Cómo se entrega `media_url`: "h264" es la URL transformada de Cloudinary,
    # no la garantía de que la transformación ya exista; "original", la guardada.
    delivery: EvidenceCodec = "original"


class DecideIn(InputModel):
    outcome: DecisionOutcome
    reason: str | None = Field(default=None, min_length=1, max_length=64)
    expected_version: Version
    observation: str | None = Field(default=None, min_length=1, max_length=1000)


class DecideResult(BaseModel):
    event_id: str
    review_status: ReviewStatus
    version: int
    decision: DecisionOut
    # Guardar la decisión no equivale a haberla notificado.
    delivery_status: Literal["pending"] = "pending"


class CorrectIn(InputModel):
    target_status: ReviewStatus
    reason: str = Field(min_length=1, max_length=1000)
    expected_version: Version


class CorrectResult(BaseModel):
    event_id: str
    review_status: ReviewStatus
    version: int


class Reviewer(BaseModel):
    name: str
    since: datetime


class PresenceOut(BaseModel):
    """Otras autoridades revisando el evento ahora (sin incluir a quien consulta)."""

    reviewers: list[Reviewer]
