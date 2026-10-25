"""REV-PRESENCE: qué autoridades tienen abierta la revisión de un evento.

La pantalla de revisión envía una señal periódica mientras está abierta y la
retira al salir. Es informativa: no reserva el evento ni impide decidir; la
primera decisión válida sigue ganando en REV-DECIDE.
"""

from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.enums import Role
from vecindapp.integrations.db.models import ReviewPresence
from vecindapp.schemas.events import PresenceOut, Reviewer
from vecindapp.services.common import utcnow
from vecindapp.services.scope import Actor, require_role, visible_event


def heartbeat(session: Session, settings: Settings, actor: Actor, event_id: str) -> PresenceOut:
    """Renueva la presencia de quien consulta y devuelve a las demás autoridades activas."""
    require_role(actor, Role.AUTHORITY)
    event = visible_event(session, actor, event_id)
    now = utcnow()
    presence = session.get(ReviewPresence, (event.id, actor.account_id))
    if presence is None:
        presence = ReviewPresence(
            event_id=event.id, account_id=actor.account_id, actor_name=actor.name, started_at=now
        )
        session.add(presence)
    presence.last_seen_at = now
    session.flush()

    cutoff = now - timedelta(seconds=settings.review_presence_ttl_seconds)
    others = session.scalars(
        select(ReviewPresence)
        .where(
            ReviewPresence.event_id == event.id,
            ReviewPresence.account_id != actor.account_id,
            ReviewPresence.last_seen_at >= cutoff,
        )
        .order_by(ReviewPresence.started_at)
    )
    return PresenceOut(
        reviewers=[Reviewer(name=other.actor_name, since=other.started_at) for other in others]
    )


def leave(session: Session, actor: Actor, event_id: str) -> None:
    """Retira la presencia propia. Idempotente."""
    require_role(actor, Role.AUTHORITY)
    event = visible_event(session, actor, event_id)
    session.execute(
        delete(ReviewPresence).where(
            ReviewPresence.event_id == event.id, ReviewPresence.account_id == actor.account_id
        )
    )
