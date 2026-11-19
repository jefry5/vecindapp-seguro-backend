"""Módulo 3 — Incidencias y evidencia (EVT-INGEST, EVT-LIST, EVT-GET, EVT-EVIDENCE).

Detección, revisión humana, entrega y lectura son estados distintos. Una
detección entra como ``pending`` y no prueba un delito.

Al ingerir un evento se materializan, en la misma transacción, sus
destinatarios iniciales (``notices``), que no se recalculan después:
- ``own``: el titular del negocio de origen.
- ``authority``: las autoridades activas de la región del negocio.
- ``nearby``: piloto. Solo ``possible_robbery``/``possible_multiple_robbery``
  de severidad ``high``, a negocios con ubicación confirmada dentro del radio
  (inclusivo, en línea recta). Se excluye al origen.

EVT-LIFECYCLE no está implementado: no hay plazo de vigencia acordado, así que
los eventos no exponen ``lifecycle`` (su ausencia significa «no disponible»).
"""

import logging
import math
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.enums import (
    AccountStatus,
    ActivityKind,
    ChangeKind,
    DecisionOutcome,
    EventType,
    EvidenceStatus,
    NoticeKind,
    ProducerStatus,
    ReviewStatus,
    Role,
    Severity,
)
from vecindapp.integrations.cloudinary_delivery import DeliveryRefusedError, h264_url
from vecindapp.integrations.db.models import (
    Account,
    Business,
    Camera,
    Decision,
    Event,
    EventActivity,
    EventChange,
    Evidence,
    Notice,
    Producer,
    account_regions,
)
from vecindapp.schemas.context import CameraSummary
from vecindapp.schemas.events import (
    ActivityEntry,
    BusinessContext,
    BusinessRef,
    DecisionOut,
    EventDetail,
    EventFilters,
    EventOut,
    EventPage,
    EventPageSummary,
    EventSummary,
    EvidenceAccess,
    EvidenceCodec,
    EvidenceMeta,
    IngestResult,
    NormalizedDetection,
)
from vecindapp.services import push
from vecindapp.services.common import like_pattern
from vecindapp.services.context import business_point
from vecindapp.services.errors import (
    ConflictError,
    ForbiddenError,
    UnavailableError,
    ValidationFailedError,
    not_found,
)
from vecindapp.services.pagination import decode_cursor, encode_cursor, resolve_limit
from vecindapp.services.scope import Actor, visible_business_ids, visible_event

logger = logging.getLogger(__name__)

_EARTH_RADIUS_M = 6_371_000.0
_METERS_PER_DEGREE = 111_320.0
_NEARBY_TYPES = frozenset(
    {EventType.POSSIBLE_ROBBERY.value, EventType.POSSIBLE_MULTIPLE_ROBBERY.value}
)
_SEVERITY_RANK = {Severity.HIGH.value: 0, Severity.MEDIUM.value: 1, Severity.LOW.value: 2}
# Orden de la cola: prioridad, luego lo más reciente, luego id (determinista).
_rank = case(_SEVERITY_RANK, value=Event.severity, else_=len(_SEVERITY_RANK))


@dataclass(frozen=True)
class DetectionDiagnostics:
    """Datos internos del modelo. Se guardan para depurar; nunca llegan a clientes."""

    source_offset_ms: int | None = None
    people_count: int | None = None
    signals: list[str] | None = None
    weapon_confidence: float | None = None


@dataclass(frozen=True)
class EvidenceInput:
    """Resultado de la subida del clip (MOD-EVIDENCE), ya hecha por el productor."""

    status: EvidenceStatus
    resource_url: str | None = None
    media_type: str | None = None
    duration_ms: int | None = None
    failure_code: str | None = None


# -----------------------------------------------------------------------------
# Proyecciones
# -----------------------------------------------------------------------------


def camera_summary(camera: Camera) -> CameraSummary:
    return CameraSummary(id=camera.id, name=camera.name, zone=camera.zone)


def business_ref(business: Business) -> BusinessRef:
    return BusinessRef(id=business.id, name=business.name)


def decision_out(decision: Decision) -> DecisionOut:
    return DecisionOut(
        id=decision.id,
        outcome=DecisionOutcome(decision.outcome),
        actor_id=decision.actor_id,
        actor_name=decision.actor_name,
        reason=decision.reason,
        decided_at=decision.decided_at,
        observation=decision.observation,
    )


def current_decision(session: Session, event_id: str) -> Decision | None:
    return session.scalar(
        select(Decision).where(Decision.event_id == event_id, Decision.superseded_at.is_(None))
    )


def _evidence_meta(evidence: Evidence | None) -> EvidenceMeta | None:
    if evidence is None:
        return None
    return EvidenceMeta(
        id=evidence.id,
        status=EvidenceStatus(evidence.status),
        media_type=evidence.media_type,
        duration_ms=evidence.duration_ms,
    )


def _event_out(event: Event, decision: Decision | None) -> EventOut:
    business = event.business
    return EventOut(
        id=event.id,
        business_id=event.business_id,
        camera=camera_summary(event.camera),
        occurred_at=event.occurred_at,
        type=event.type,
        severity=Severity(event.severity),
        review_status=ReviewStatus(event.review_status),
        version=event.version,
        evidence=_evidence_meta(event.evidence),
        # Null mientras está pendiente, aunque exista una decisión reemplazada.
        decision=decision_out(decision) if decision is not None else None,
        received_at=event.received_at,
        business=BusinessContext(
            id=business.id,
            name=business.name,
            point=business_point(business),
            address_label=business.address_label,
        ),
    )


# -----------------------------------------------------------------------------
# EVT-INGEST
# -----------------------------------------------------------------------------


def _same_detection(event: Event, detection: NormalizedDetection) -> bool:
    return (
        event.camera_id == detection.camera_id
        and event.occurred_at == detection.occurred_at
        and event.type == detection.type
        and event.severity == detection.severity.value
        and event.evidence_ref == detection.evidence_ref
        and event.model_version == detection.model_version
    )


def _check_evidence(evidence: EvidenceInput) -> None:
    if evidence.status is not EvidenceStatus.AVAILABLE:
        return
    url = evidence.resource_url or ""
    if not url.startswith("https://") or not evidence.media_type:
        raise ValidationFailedError(
            "INVALID_DETECTION", "Una evidencia disponible necesita URL HTTPS y tipo de archivo."
        )


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


def _nearby_recipients(session: Session, settings: Settings, origin: Business) -> dict[str, float]:
    """Titular -> distancia aproximada en metros al negocio suyo más cercano."""
    if origin.latitude is None or origin.longitude is None:
        return {}
    lat, lon = origin.latitude, origin.longitude
    radius = float(settings.nearby_alert_radius_m)
    # Caja que contiene el círculo, para no calcular distancias a toda la tabla.
    dlat = radius / _METERS_PER_DEGREE
    dlon = radius / (_METERS_PER_DEGREE * max(math.cos(math.radians(lat)), 1e-6))
    rows = session.execute(
        select(Business.owner_account_id, Business.latitude, Business.longitude)
        .join(Account, Account.id == Business.owner_account_id)
        .where(
            Business.id != origin.id,
            Business.owner_account_id != origin.owner_account_id,
            Business.location_verified_at.is_not(None),
            Business.latitude.between(lat - dlat, lat + dlat),
            Business.longitude.between(lon - dlon, lon + dlon),
            Account.status == AccountStatus.ACTIVE.value,
        )
    )
    recipients: dict[str, float] = {}
    for owner_id, other_lat, other_lon in rows:
        if other_lat is None or other_lon is None:
            continue
        distance = haversine_m(lat, lon, other_lat, other_lon)
        if distance <= radius and distance < recipients.get(owner_id, math.inf):
            recipients[owner_id] = float(round(distance))
    return recipients


def _materialize_notices(
    session: Session, settings: Settings, event: Event, business: Business
) -> None:
    notices = [
        Notice(
            event_id=event.id,
            recipient_id=business.owner_account_id,
            kind=NoticeKind.OWN.value,
            revision=event.version,
        )
    ]
    if business.region_id is not None:
        authority_ids = session.scalars(
            select(Account.id)
            .join(account_regions, account_regions.c.account_id == Account.id)
            .where(
                account_regions.c.region_id == business.region_id,
                Account.role == Role.AUTHORITY.value,
                Account.status == AccountStatus.ACTIVE.value,
            )
        )
        notices += [
            Notice(
                event_id=event.id,
                recipient_id=account_id,
                kind=NoticeKind.AUTHORITY.value,
                revision=event.version,
            )
            for account_id in authority_ids
        ]
    if event.severity == Severity.HIGH.value and event.type in _NEARBY_TYPES:
        notices += [
            Notice(
                event_id=event.id,
                recipient_id=account_id,
                kind=NoticeKind.NEARBY.value,
                revision=event.version,
                distance_m=distance,
            )
            for account_id, distance in _nearby_recipients(session, settings, business).items()
        ]
    session.add_all(notices)
    push.enqueue_intent(session, event.id, event.version)


def ingest_detection(
    session: Session,
    settings: Settings,
    producer_id: str,
    detection: NormalizedDetection,
    *,
    diagnostics: DetectionDiagnostics | None = None,
    evidence: EvidenceInput | None = None,
) -> IngestResult:
    """Registra una detección. Mismo productor e id: mismo evento, sin duplicar.

    La identidad del productor la aporta quien llama (configuración del
    worker), nunca el cuerpo de la detección.
    """
    producer = session.get(Producer, producer_id)
    if producer is None or producer.status != ProducerStatus.ACTIVE.value:
        raise ForbiddenError("FORBIDDEN_PRODUCER", "Productor no autorizado.")
    camera = session.get(Camera, detection.camera_id)
    if camera is None or camera.producer_id != producer_id:
        raise ForbiddenError("FORBIDDEN_PRODUCER", "La cámara no está asignada a este productor.")

    existing = session.scalar(
        select(Event).where(
            Event.producer_id == producer_id,
            Event.producer_event_id == detection.producer_event_id,
        )
    )
    if existing is not None:
        if _same_detection(existing, detection):
            return IngestResult(event_id=existing.id, version=existing.version, duplicate=True)
        raise ConflictError(
            "DUPLICATE_CONFLICT", "El mismo identificador del productor llegó con otro contenido."
        )
    if evidence is not None:
        _check_evidence(evidence)

    diag = diagnostics or DetectionDiagnostics()
    event = Event(
        business_id=camera.business_id,
        camera_id=camera.id,
        producer_id=producer_id,
        producer_event_id=detection.producer_event_id,
        occurred_at=detection.occurred_at,
        type=detection.type,
        severity=detection.severity.value,
        review_status=ReviewStatus.PENDING.value,
        version=1,
        evidence_ref=detection.evidence_ref,
        model_version=detection.model_version,
        source_offset_ms=diag.source_offset_ms,
        people_count=diag.people_count,
        signals=diag.signals,
        weapon_confidence=diag.weapon_confidence,
    )
    session.add(event)
    session.flush()

    if evidence is not None:
        session.add(
            Evidence(
                event_id=event.id,
                status=evidence.status.value,
                resource_url=evidence.resource_url,
                media_type=evidence.media_type,
                duration_ms=evidence.duration_ms,
                failure_code=evidence.failure_code,
            )
        )
    session.add(
        EventActivity(
            event_id=event.id,
            kind=ActivityKind.DETECTION_RECEIVED.value,
            occurred_at=event.received_at,
        )
    )
    session.add(
        EventChange(
            event_id=event.id, event_version=event.version, kind=ChangeKind.EVENT_CREATED.value
        )
    )
    _materialize_notices(session, settings, event, camera.business)
    session.flush()
    return IngestResult(event_id=event.id, version=event.version, duplicate=False)


# -----------------------------------------------------------------------------
# EVT-LIST
# -----------------------------------------------------------------------------


def _filter_conditions(actor: Actor, filters: EventFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [Event.business_id.in_(visible_business_ids(actor))]
    if filters.review_status is not None:
        conditions.append(Event.review_status == filters.review_status.value)
    if filters.severity is not None:
        conditions.append(Event.severity == filters.severity.value)
    if filters.camera_id is not None:
        conditions.append(Event.camera_id == filters.camera_id)
    if filters.occurred_from is not None:
        conditions.append(Event.occurred_at >= filters.occurred_from)
    if filters.occurred_to is not None:
        conditions.append(Event.occurred_at < filters.occurred_to)
    if filters.q is not None:
        text = filters.q.strip()
        conditions.append(
            or_(Event.id == text, Business.name.ilike(like_pattern(text), escape="\\"))
        )
    return conditions


def list_events(
    session: Session, settings: Settings, actor: Actor, filters: EventFilters
) -> EventPage:
    """Cola e historial dentro del ámbito. Los filtros nunca amplían lo visible."""
    limit = resolve_limit(filters.limit, settings)
    conditions = _filter_conditions(actor, filters)
    query = (
        select(Event, Camera, Business)
        .join(Camera, Camera.id == Event.camera_id)
        .join(Business, Business.id == Event.business_id)
        .where(*conditions)
    )
    if filters.cursor is not None:
        rank, occurred, event_id = decode_cursor(filters.cursor, int, str, str)
        occurred_at = datetime.fromisoformat(occurred)
        query = query.where(
            or_(
                _rank > rank,
                and_(_rank == rank, Event.occurred_at < occurred_at),
                and_(_rank == rank, Event.occurred_at == occurred_at, Event.id > event_id),
            )
        )
    rows = session.execute(
        query.order_by(_rank, Event.occurred_at.desc(), Event.id).limit(limit + 1)
    ).all()
    page, has_more = rows[:limit], len(rows) > limit

    items = [
        EventSummary(
            id=event.id,
            type=event.type,
            severity=Severity(event.severity),
            review_status=ReviewStatus(event.review_status),
            occurred_at=event.occurred_at,
            version=event.version,
            camera=camera_summary(camera),
            business=business_ref(business),
        )
        for event, camera, business in page
    ]
    next_cursor = None
    if has_more:
        last = page[-1][0]
        next_cursor = encode_cursor(
            _SEVERITY_RANK.get(last.severity, len(_SEVERITY_RANK)),
            last.occurred_at.isoformat(),
            last.id,
        )

    page_out = EventPage(items=items, next_cursor=next_cursor)
    if filters.include_summary:
        # Se asigna solo si se pidió: así queda ausente, no null, en la respuesta.
        pending = session.scalar(
            select(func.count(Event.id))
            .join(Business, Business.id == Event.business_id)
            .where(*conditions, Event.review_status == ReviewStatus.PENDING.value)
        )
        # `scope` explícito: la ruta excluye lo no asignado, también en anidados.
        page_out.summary = EventPageSummary(pending_count=pending or 0, scope="same_filters")
    return page_out


# -----------------------------------------------------------------------------
# EVT-GET y EVT-EVIDENCE
# -----------------------------------------------------------------------------


def get_event(session: Session, actor: Actor, event_id: str) -> EventDetail:
    """Detalle para el negocio de origen o la autoridad del ámbito; nunca para vecinos."""
    event = visible_event(session, actor, event_id)
    activities = session.scalars(
        select(EventActivity)
        .where(EventActivity.event_id == event.id)
        .order_by(EventActivity.occurred_at, EventActivity.id)
    )
    # La actividad y su decisión se escriben con la misma hora: así se recupera qué se decidió.
    decided = {
        decision.decided_at: decision
        for decision in session.scalars(select(Decision).where(Decision.event_id == event.id))
    }
    entries = []
    for activity in activities:
        decision = (
            decided.get(activity.occurred_at)
            if activity.kind == ActivityKind.DECISION_RECORDED.value
            else None
        )
        entries.append(
            ActivityEntry(
                kind=ActivityKind(activity.kind),
                occurred_at=activity.occurred_at,
                actor_name=activity.actor_name,
                observation=activity.observation,
                outcome=DecisionOutcome(decision.outcome) if decision else None,
                reason=decision.reason if decision else None,
            )
        )
    return EventDetail(
        event=_event_out(event, current_decision(session, event.id)), activity=entries
    )


def get_evidence_access(
    session: Session,
    settings: Settings,
    actor: Actor,
    event_id: str,
    evidence_id: str,
    codec: EvidenceCodec = "original",
) -> EvidenceAccess:
    """URL de reproducción tras autorizar. No marca lectura ni toca la revisión.

    El servicio del modelo sube los clips a Cloudinary con entrega pública, así
    que la URL no caduca (``expires_at`` null). Hacerlos privados exigiría
    cambiar ese servicio, que queda fuera de alcance.

    Con ``codec="h264"`` se entrega la URL de Cloudinary transcodificada si el
    clip es de la cuenta configurada; si no, la original con
    ``delivery="original"``, nunca presentada como H.264.
    """
    event = visible_event(session, actor, event_id)
    evidence = event.evidence
    if evidence is None or evidence.id != evidence_id:
        raise not_found("EVIDENCE_NOT_FOUND")
    if evidence.status == EvidenceStatus.PROCESSING.value:
        raise ConflictError("EVIDENCE_PROCESSING", "La evidencia aún se está procesando.")
    if (
        evidence.status != EvidenceStatus.AVAILABLE.value
        or evidence.resource_url is None
        or evidence.media_type is None
    ):
        raise UnavailableError("EVIDENCE_UNAVAILABLE", "La evidencia no está disponible.")
    if codec == "h264":
        try:
            media_url = h264_url(
                evidence.resource_url, event.evidence_ref, settings.evidence_cloud_name
            )
        except DeliveryRefusedError as exc:
            logger.warning("Evidencia %s sin entrega H.264: %s", evidence.id, exc)
        else:
            return EvidenceAccess(
                evidence_id=evidence.id,
                media_url=media_url,
                expires_at=None,
                media_type="video/mp4",
                duration_ms=evidence.duration_ms,
                delivery="h264",
            )
    return EvidenceAccess(
        evidence_id=evidence.id,
        media_url=evidence.resource_url,
        expires_at=None,
        media_type=evidence.media_type,
        duration_ms=evidence.duration_ms,
        delivery="original",
    )
