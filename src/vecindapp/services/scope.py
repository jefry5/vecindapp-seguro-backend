"""Actor autenticado y ámbito que puede ver.

Toda autorización se decide aquí, en el servidor, a partir de la sesión: nunca
de un ``role`` o ``business_id`` enviado por el cliente.

- Negocio: ve los negocios de los que es titular y sus eventos.
- Autoridad: ve los negocios cuya región está entre las suyas, y sus eventos.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from vecindapp.enums import Role
from vecindapp.integrations.db.models import Business, Event
from vecindapp.services.errors import ForbiddenError, not_found


@dataclass(frozen=True)
class Actor:
    account_id: str
    name: str
    role: Role
    session_id: str
    institution_id: str | None
    region_ids: frozenset[str]


def require_role(actor: Actor, role: Role) -> None:
    if actor.role is not role:
        raise ForbiddenError("FORBIDDEN", "Tu rol no permite esta operación.")


def visible_business_ids(actor: Actor) -> Select[Any]:
    if actor.role is Role.BUSINESS:
        return select(Business.id).where(Business.owner_account_id == actor.account_id)
    return select(Business.id).where(Business.region_id.in_(actor.region_ids))


def can_see_business(actor: Actor, business: Business) -> bool:
    if actor.role is Role.BUSINESS:
        return business.owner_account_id == actor.account_id
    return business.region_id is not None and business.region_id in actor.region_ids


def owned_business(
    session: Session, actor: Actor, business_id: str, *, code: str = "NOT_FOUND"
) -> Business:
    """Negocio del que el actor es titular. Solo el rol negocio administra negocios."""
    require_role(actor, Role.BUSINESS)
    business = session.get(Business, business_id)
    if business is None or business.owner_account_id != actor.account_id:
        raise not_found(code)
    return business


def visible_event(session: Session, actor: Actor, event_id: str) -> Event:
    """Evento del negocio de origen o del ámbito de la autoridad; nunca de un vecino."""
    event = session.get(Event, event_id)
    if event is None or not can_see_business(actor, event.business):
        raise not_found()
    return event
