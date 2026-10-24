"""Módulo 5 — Avisos en la app y sincronización.

NTF-SUBSCRIBE y NTF-UNSUBSCRIBE registran la instalación para push (Expo);
el envío (NTF-DELIVER) es interno, en ``services.push``. Fuera de alcance:
NTF-RETRY y NTF-STATUS.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from vecindapp.api.deps import CurrentActor, DbSession, SettingsDep
from vecindapp.enums import NoticeKind
from vecindapp.schemas.notices import (
    AckResult,
    NoticeDetail,
    NoticePage,
    SubscriptionIn,
    SubscriptionResult,
    SyncResult,
)
from vecindapp.services import notices, push

router = APIRouter(tags=["avisos"])


@router.get("/me/notices", summary="NTF-LIST — Avisos del receptor por tipo")
def list_notices(
    kind: Annotated[NoticeKind, Query()],
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int | None, Query()] = None,
    unread: Annotated[bool | None, Query()] = None,
) -> NoticePage:
    return notices.list_notices(db, settings, actor, kind, cursor, limit, unread)


@router.get("/me/notices/{event_id}", summary="NTF-GET — Aviso del receptor")
def get_notice(event_id: str, actor: CurrentActor, db: DbSession) -> NoticeDetail:
    return notices.get_notice(db, actor, event_id)


@router.put(
    "/me/notices/{event_id}/acknowledgment",
    summary="NTF-ACK — «Entendido»: registra la lectura, no verifica el evento",
)
def acknowledge(event_id: str, actor: CurrentActor, db: DbSession) -> AckResult:
    result = notices.acknowledge(db, actor, event_id)
    db.commit()
    return result


@router.get(
    "/sync/changes",
    summary="LIVE-SYNC — Cambios del ámbito desde el cursor (consulta periódica)",
)
def sync_changes(
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    cursor: Annotated[str | None, Query()] = None,
) -> SyncResult:
    return notices.sync_changes(db, settings, actor, cursor)


InstallationId = Annotated[str, Path(min_length=1, max_length=128)]


@router.put(
    "/me/subscriptions/{installation_id}",
    summary="NTF-SUBSCRIBE — Registrar la instalación para notificaciones push",
)
def subscribe(
    installation_id: InstallationId, body: SubscriptionIn, actor: CurrentActor, db: DbSession
) -> SubscriptionResult:
    result = push.subscribe(db, actor, installation_id, body)
    db.commit()
    return result


@router.delete(
    "/me/subscriptions/{installation_id}",
    status_code=204,
    response_class=Response,
    summary="NTF-UNSUBSCRIBE — Dejar de enviar push a la instalación",
)
def unsubscribe(installation_id: InstallationId, actor: CurrentActor, db: DbSession) -> Response:
    push.unsubscribe(db, actor, installation_id)
    db.commit()
    return Response(status_code=204)
