"""Módulo 5 — Avisos en la app y sincronización.

Fuera de alcance por depender de un proveedor de push: NTF-SUBSCRIBE,
NTF-UNSUBSCRIBE, NTF-RETRY y NTF-STATUS.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from vecindapp.api.deps import CurrentActor, DbSession, SettingsDep
from vecindapp.enums import NoticeKind
from vecindapp.schemas.notices import AckResult, NoticeDetail, NoticePage, SyncResult
from vecindapp.services import notices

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
