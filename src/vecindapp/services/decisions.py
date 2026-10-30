"""Módulo 4 — Decisiones de autoridad (REV-DECIDE, REV-CORRECT).

- Solo una autoridad con el evento en su ámbito decide. El negocio no
  confirma, descarta ni corrige, aunque el cliente le muestre el botón.
- La primera decisión válida gana: comparación atómica de versión y estado,
  respaldada por el índice único de decisión vigente.
- La idempotencia se comprueba antes que la versión.
- Revisión, historial, registro de cambios y revisión de los avisos se
  guardan juntos. Guardar no equivale a notificar: ``delivery_status`` es
  siempre ``pending`` (no hay proveedor de push).

Política de corrección hasta que ME-68 acuerde otra: solo se puede devolver a
``pending`` un caso confirmado o descartado, como muestra el prototipo.
"""

from datetime import datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.enums import ActivityKind, ChangeKind, DecisionOutcome, ReviewStatus, Role
from vecindapp.integrations.db.models import (
    Correction,
    Decision,
    Event,
    EventActivity,
    EventChange,
    Notice,
)
from vecindapp.schemas.events import CorrectIn, CorrectResult, DecideIn, DecideResult
from vecindapp.services import idempotency, push
from vecindapp.services.common import rowcount, utcnow
from vecindapp.services.errors import (
    ConflictError,
    FieldIssue,
    ValidationFailedError,
    version_conflict,
)
from vecindapp.services.events import current_decision, decision_out
from vecindapp.services.scope import Actor, require_role, visible_event

_CORRECTABLE = frozenset({ReviewStatus.CONFIRMED.value, ReviewStatus.DISMISSED.value})


def _already_decided() -> ConflictError:
    return ConflictError(
        "EVENT_ALREADY_DECIDED", "El caso ya fue decidido. Consulta su estado vigente."
    )


def _validate_decision(settings: Settings, data: DecideIn) -> None:
    if data.outcome is DecisionOutcome.DISMISSED:
        if data.reason is None:
            raise ValidationFailedError(
                "REASON_REQUIRED",
                "Indica el motivo del descarte.",
                [FieldIssue("reason", "REQUIRED")],
            )
        if data.reason not in settings.dismissal_reasons:
            raise ValidationFailedError(
                "VALIDATION", "Motivo de descarte no válido.", [FieldIssue("reason", "UNKNOWN")]
            )
        return
    extra = [field for field in ("reason", "observation") if getattr(data, field) is not None]
    if extra:
        raise ValidationFailedError(
            "VALIDATION",
            "El motivo y la observación solo aplican al descarte.",
            [FieldIssue(field, "NOT_ALLOWED") for field in extra],
        )


def _record_change(
    session: Session,
    event_id: str,
    version: int,
    now: datetime,
    activity: EventActivity,
) -> None:
    """Historial, cambio para sincronizar y nueva revisión de los mismos destinatarios."""
    session.add(activity)
    session.add(
        EventChange(event_id=event_id, event_version=version, kind=ChangeKind.REVIEW_UPDATED.value)
    )
    session.execute(
        update(Notice).where(Notice.event_id == event_id).values(revision=version, updated_at=now)
    )
    push.enqueue_intent(session, event_id, version)


def decide(
    session: Session,
    settings: Settings,
    actor: Actor,
    event_id: str,
    data: DecideIn,
    idempotency_key: str | None,
) -> DecideResult:
    """REV-DECIDE: confirmar o descartar un caso pendiente."""
    require_role(actor, Role.AUTHORITY)
    event = visible_event(session, actor, event_id)
    scope = idempotency.require_scope(
        idempotency_key,
        actor_ref=actor.account_id,
        operation="decide",
        resource_ref=event.id,
        payload=data.model_dump(),
    )

    def action() -> DecideResult:
        _validate_decision(settings, data)
        if event.review_status != ReviewStatus.PENDING.value:
            raise _already_decided()
        now = utcnow()
        new_version = data.expected_version + 1
        changed = rowcount(
            session.execute(
                update(Event)
                .where(
                    Event.id == event.id,
                    Event.version == data.expected_version,
                    Event.review_status == ReviewStatus.PENDING.value,
                )
                .values(review_status=data.outcome.value, version=new_version, updated_at=now)
            )
        )
        if changed != 1:
            session.refresh(event)
            if event.review_status != ReviewStatus.PENDING.value:
                raise _already_decided()
            raise version_conflict()

        dismissed = data.outcome is DecisionOutcome.DISMISSED
        decision = Decision(
            event_id=event.id,
            event_version=new_version,
            outcome=data.outcome.value,
            actor_id=actor.account_id,
            actor_name=actor.name,
            reason=data.reason if dismissed else None,
            observation=data.observation if dismissed else None,
            decided_at=now,
        )
        session.add(decision)
        _record_change(
            session,
            event.id,
            new_version,
            now,
            EventActivity(
                event_id=event.id,
                kind=ActivityKind.DECISION_RECORDED.value,
                occurred_at=now,
                actor_id=actor.account_id,
                actor_name=actor.name,
                observation=decision.observation,
            ),
        )
        session.flush()
        return DecideResult(
            event_id=event.id,
            review_status=ReviewStatus(data.outcome.value),
            version=new_version,
            decision=decision_out(decision),
        )

    return idempotency.run(session, settings, scope, DecideResult, action)


def correct(
    session: Session,
    settings: Settings,
    actor: Actor,
    event_id: str,
    data: CorrectIn,
    idempotency_key: str | None,
) -> CorrectResult:
    """REV-CORRECT: devuelve a pendiente un caso decidido, sin borrar la decisión."""
    require_role(actor, Role.AUTHORITY)
    event = visible_event(session, actor, event_id)
    scope = idempotency.require_scope(
        idempotency_key,
        actor_ref=actor.account_id,
        operation="correct",
        resource_ref=event.id,
        payload=data.model_dump(),
    )

    def action() -> CorrectResult:
        previous_status = event.review_status
        if data.target_status is not ReviewStatus.PENDING or previous_status not in _CORRECTABLE:
            raise ValidationFailedError(
                "TRANSITION_NOT_ALLOWED",
                "Solo se puede devolver a pendiente un caso confirmado o descartado.",
                [FieldIssue("target_status", "NOT_ALLOWED")],
            )
        now = utcnow()
        new_version = data.expected_version + 1
        changed = rowcount(
            session.execute(
                update(Event)
                .where(
                    Event.id == event.id,
                    Event.version == data.expected_version,
                    Event.review_status == previous_status,
                )
                .values(
                    review_status=ReviewStatus.PENDING.value, version=new_version, updated_at=now
                )
            )
        )
        if changed != 1:
            raise version_conflict()

        replaced = current_decision(session, event.id)
        if replaced is not None:
            replaced.superseded_at = now
        session.add(
            Correction(
                event_id=event.id,
                event_version=new_version,
                corrected_decision_id=replaced.id if replaced is not None else None,
                actor_id=actor.account_id,
                actor_name=actor.name,
                from_status=previous_status,
                to_status=ReviewStatus.PENDING.value,
                reason=data.reason,
                created_at=now,
            )
        )
        _record_change(
            session,
            event.id,
            new_version,
            now,
            EventActivity(
                event_id=event.id,
                kind=ActivityKind.CORRECTION_RECORDED.value,
                occurred_at=now,
                actor_id=actor.account_id,
                actor_name=actor.name,
                observation=data.reason,
            ),
        )
        session.flush()
        return CorrectResult(
            event_id=event.id, review_status=ReviewStatus.PENDING, version=new_version
        )

    return idempotency.run(session, settings, scope, CorrectResult, action)
