"""Módulo 5 — Avisos en la app (NTF-LIST, NTF-GET, NTF-ACK) y LIVE-SYNC.

Fuera de alcance por depender de un proveedor de push: NTF-SUBSCRIBE,
NTF-UNSUBSCRIBE, NTF-DELIVER, NTF-RETRY y NTF-STATUS.

- Cada receptor ve solo sus avisos; el ámbito sale de la sesión.
- El negocio consulta ``own`` y ``nearby``; la autoridad, ``authority``.
- Un aviso cercano no incluye clip, negocio de origen ni ubicación exacta.
- «Entendido» registra la primera lectura de este receptor. No verifica el
  evento, no cambia su revisión ni la lectura de otros.
"""

from datetime import datetime
from typing import Literal

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.enums import ChangeKind, NoticeKind, ReviewStatus, Role, Severity
from vecindapp.integrations.db.models import Business, Event, EventChange, Notice
from vecindapp.schemas.notices import (
    AckResult,
    ChangeOut,
    NearbyNotice,
    NoticeDetail,
    NoticePage,
    OwnAuthorityNotice,
    SyncResult,
)
from vecindapp.services.common import utcnow
from vecindapp.services.errors import ForbiddenError, not_found
from vecindapp.services.events import business_ref
from vecindapp.services.pagination import decode_cursor, encode_cursor, resolve_limit
from vecindapp.services.scope import Actor, visible_business_ids

_KINDS_BY_ROLE = {
    Role.BUSINESS: frozenset({NoticeKind.OWN, NoticeKind.NEARBY}),
    Role.AUTHORITY: frozenset({NoticeKind.AUTHORITY}),
}


def _check_kind(actor: Actor, kind: NoticeKind) -> None:
    if kind not in _KINDS_BY_ROLE[actor.role]:
        raise ForbiddenError("FORBIDDEN", "Ese tipo de aviso no corresponde a tu rol.")


def _activity_status(event: Event, now: datetime) -> Literal["active", "expired"]:
    # Sin plazo acordado no hay `expires_at`, así que el evento no vence.
    if event.expires_at is not None and event.expires_at <= now:
        return "expired"
    return "active"


def _nearby(notice: Notice, event: Event, now: datetime) -> NearbyNotice:
    assert notice.distance_m is not None  # garantizado por el CHECK de la tabla
    return NearbyNotice(
        event_id=event.id,
        revision=notice.revision,
        review_status=ReviewStatus(event.review_status),
        activity_status=_activity_status(event, now),
        severity=Severity(event.severity),
        distance_m=notice.distance_m,
        occurred_at=event.occurred_at,
        updated_at=notice.updated_at,
        acknowledged_at=notice.acknowledged_at,
        type=event.type,
    )


def _own_or_authority(notice: Notice, event: Event, business: Business) -> OwnAuthorityNotice:
    return OwnAuthorityNotice(
        event_id=event.id,
        kind="own" if notice.kind == NoticeKind.OWN.value else "authority",
        revision=notice.revision,
        type=event.type,
        severity=Severity(event.severity),
        review_status=ReviewStatus(event.review_status),
        occurred_at=event.occurred_at,
        updated_at=notice.updated_at,
        business=business_ref(business),
        acknowledged_at=notice.acknowledged_at,
    )


def _project(
    notice: Notice, event: Event, business: Business, now: datetime
) -> NearbyNotice | OwnAuthorityNotice:
    if notice.kind == NoticeKind.NEARBY.value:
        return _nearby(notice, event, now)
    return _own_or_authority(notice, event, business)


def list_notices(
    session: Session,
    settings: Settings,
    actor: Actor,
    kind: NoticeKind,
    cursor: str | None = None,
    limit: int | None = None,
    unread: bool | None = None,
) -> NoticePage:
    """NTF-LIST: avisos propios del receptor, del más reciente al más antiguo."""
    _check_kind(actor, kind)
    size = resolve_limit(limit, settings)
    query = (
        select(Notice, Event, Business)
        .join(Event, Event.id == Notice.event_id)
        .join(Business, Business.id == Event.business_id)
        .where(Notice.recipient_id == actor.account_id, Notice.kind == kind.value)
    )
    if unread is True:
        query = query.where(Notice.acknowledged_at.is_(None))
    elif unread is False:
        query = query.where(Notice.acknowledged_at.is_not(None))
    if cursor is not None:
        created, notice_id = decode_cursor(cursor, str, str)
        created_at = datetime.fromisoformat(created)
        query = query.where(
            or_(
                Notice.created_at < created_at,
                (Notice.created_at == created_at) & (Notice.id < notice_id),
            )
        )
    rows = session.execute(
        query.order_by(Notice.created_at.desc(), Notice.id.desc()).limit(size + 1)
    ).all()
    page, has_more = rows[:size], len(rows) > size
    next_cursor = (
        encode_cursor(page[-1][0].created_at.isoformat(), page[-1][0].id) if has_more else None
    )

    now = utcnow()
    items: list[NearbyNotice] | list[OwnAuthorityNotice]
    if kind is NoticeKind.NEARBY:
        items = [_nearby(notice, event, now) for notice, event, _ in page]
    else:
        items = [_own_or_authority(notice, event, business) for notice, event, business in page]
    return NoticePage(items=items, next_cursor=next_cursor, kind=kind)


def _own_notice(session: Session, actor: Actor, event_id: str) -> Notice:
    notice = session.scalar(
        select(Notice).where(Notice.event_id == event_id, Notice.recipient_id == actor.account_id)
    )
    if notice is None:
        raise not_found()
    return notice


def get_notice(session: Session, actor: Actor, event_id: str) -> NoticeDetail:
    """NTF-GET: la proyección que corresponde al receptor."""
    notice = _own_notice(session, actor, event_id)
    event = session.get_one(Event, notice.event_id)
    return NoticeDetail(
        kind=NoticeKind(notice.kind),
        notice=_project(notice, event, event.business, utcnow()),
    )


def acknowledge(session: Session, actor: Actor, event_id: str) -> AckResult:
    """NTF-ACK: idempotente; conserva la primera hora aunque lleguen llamadas simultáneas."""
    notice = _own_notice(session, actor, event_id)
    session.execute(
        update(Notice)
        .where(Notice.id == notice.id, Notice.acknowledged_at.is_(None))
        .values(acknowledged_at=utcnow())
    )
    session.refresh(notice)
    assert notice.acknowledged_at is not None
    return AckResult(event_id=notice.event_id, acknowledged_at=notice.acknowledged_at)


def sync_changes(
    session: Session, settings: Settings, actor: Actor, cursor: str | None = None
) -> SyncResult:
    """LIVE-SYNC: qué eventos del ámbito cambiaron desde el cursor.

    Solo identidad, versión y tipo de cambio; el detalle se reconsulta con
    EVT-GET. El registro no se purga, así que el cursor no caduca.
    """
    after = 0 if cursor is None else int(decode_cursor(cursor, int)[0])
    changes = list(
        session.scalars(
            select(EventChange)
            .join(Event, Event.id == EventChange.event_id)
            .where(
                EventChange.seq > after,
                # También los eventos de los que la cuenta recibió un aviso (p. ej. cercanos):
                # el aviso ya expone su event_id; así la app refresca sus avisos.
                or_(
                    Event.business_id.in_(visible_business_ids(actor)),
                    EventChange.event_id.in_(
                        select(Notice.event_id).where(Notice.recipient_id == actor.account_id)
                    ),
                ),
            )
            .order_by(EventChange.seq)
            .limit(settings.page_size_max)
        )
    )
    last = changes[-1].seq if changes else after
    return SyncResult(
        changes=[
            ChangeOut(event_id=c.event_id, version=c.event_version, kind=ChangeKind(c.kind))
            for c in changes
        ],
        next_cursor=encode_cursor(last),
        resync_required=False,
    )
