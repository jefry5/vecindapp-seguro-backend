"""Módulos 3 y 4 — Incidencias, evidencia y decisiones de autoridad.

EVT-INGEST no es HTTP: lo alimenta la importación de la tabla del modelo.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from vecindapp.api.deps import CurrentActor, DbSession, IdempotencyKey, SettingsDep
from vecindapp.schemas.events import (
    CorrectIn,
    CorrectResult,
    DecideIn,
    DecideResult,
    EventDetail,
    EventFilters,
    EventPage,
    EvidenceAccess,
)
from vecindapp.services import decisions, events

router = APIRouter(prefix="/events", tags=["incidencias"])


@router.get(
    "",
    summary="EVT-LIST — Cola e historial dentro del ámbito",
    # `summary` solo aparece si se pidió con include_summary.
    response_model_exclude_unset=True,
)
def list_events(
    filters: Annotated[EventFilters, Query()],
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
) -> EventPage:
    return events.list_events(db, settings, actor, filters)


@router.get("/{event_id}", summary="EVT-GET — Detalle y actividad del evento")
def get_event(event_id: str, actor: CurrentActor, db: DbSession) -> EventDetail:
    return events.get_event(db, actor, event_id)


@router.get(
    "/{event_id}/evidence/{evidence_id}/access",
    summary="EVT-EVIDENCE — URL autorizada para reproducir la evidencia",
)
def get_evidence_access(
    event_id: str, evidence_id: str, actor: CurrentActor, db: DbSession
) -> EvidenceAccess:
    return events.get_evidence_access(db, actor, event_id, evidence_id)


@router.post(
    "/{event_id}/decisions",
    summary="REV-DECIDE — Confirmar o descartar (Idempotency-Key obligatoria)",
)
def decide(
    event_id: str,
    body: DecideIn,
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    idempotency_key: IdempotencyKey = None,
) -> DecideResult:
    result = decisions.decide(db, settings, actor, event_id, body, idempotency_key)
    db.commit()
    return result


@router.post(
    "/{event_id}/corrections",
    summary="REV-CORRECT — Devolver a pendiente (Idempotency-Key obligatoria)",
)
def correct(
    event_id: str,
    body: CorrectIn,
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    idempotency_key: IdempotencyKey = None,
) -> CorrectResult:
    result = decisions.correct(db, settings, actor, event_id, body, idempotency_key)
    db.commit()
    return result
