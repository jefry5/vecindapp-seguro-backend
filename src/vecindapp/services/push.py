"""Notificaciones push: suscripción por instalación y despacho del outbox.

NTF-SUBSCRIBE / NTF-UNSUBSCRIBE guardan el token del proveedor por
instalación. NTF-DELIVER es interno: cada detección o decisión deja una
``NotificationIntent`` en la misma transacción y este despachador la envía
después del commit, una ``Delivery`` por receptor y revisión.

Reglas:
- El mensaje es discreto: sin clip, ubicación exacta ni datos del negocio de
  origen. Con «ocultar detalles» solo dice «Atención requerida».
- Excepción: al confirmar, las demás autoridades reciben el negocio y la
  dirección para acudir (Figma 522:7367); el vecino nunca los recibe.
- ``accepted`` (Expo lo aceptó) no es entrega ni lectura.
- Reintentar una intención no duplica entregas ya registradas.
"""

import logging
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.enums import (
    DecisionOutcome,
    DeliveryChannel,
    DeliveryStatus,
    NoticeKind,
    OutboxStatus,
    ReviewStatus,
    SubscriptionStatus,
)
from vecindapp.integrations.db.models import (
    Account,
    Business,
    Decision,
    Delivery,
    Event,
    Notice,
    NotificationIntent,
    PushSubscription,
)
from vecindapp.integrations.db.session import session_scope
from vecindapp.integrations.expo_push import ExpoPushSender, PushMessage, PushSender, PushTicket
from vecindapp.schemas.notices import SubscriptionIn, SubscriptionResult
from vecindapp.services.common import utcnow
from vecindapp.services.errors import ForbiddenError, ValidationFailedError
from vecindapp.services.scope import Actor

logger = logging.getLogger(__name__)

_TOKEN_PREFIXES = ("ExponentPushToken[", "ExpoPushToken[")
_RETRY_DELAY = timedelta(seconds=30)

_TYPE_LABELS = {
    "possible_robbery": "Posible atraco",
    "possible_multiple_robbery": "Posible atraco múltiple",
}

_DISCREET = ("VecindApp Seguro", "Atención requerida. Abre la app para ver los detalles.")
_CONFIRMED_DISCREET = ("Incidencia confirmada", "Abre VecindApp para ver el evento y la ubicación.")
_CONFIRMED_LABELS = {
    "possible_robbery": "Atraco confirmado",
    "possible_multiple_robbery": "Atraco múltiple confirmado",
}


# -----------------------------------------------------------------------------
# NTF-SUBSCRIBE / NTF-UNSUBSCRIBE
# -----------------------------------------------------------------------------


def subscribe(
    session: Session, actor: Actor, installation_id: str, data: SubscriptionIn
) -> SubscriptionResult:
    """Alta o reemplazo idempotente. La instalación pasa a la cuenta actual."""
    token = data.registration.token
    if data.channel != DeliveryChannel.MOBILE_PUSH.value or not token.startswith(_TOKEN_PREFIXES):
        raise ValidationFailedError("INVALID_SUBSCRIPTION", "El registro push no es válido.")
    # Reinstalar la app crea otra instalación con el mismo token: la anterior se desactiva para
    # que el teléfono no reciba avisos de la cuenta que la usaba.
    for other in session.scalars(
        select(PushSubscription).where(
            PushSubscription.installation_id != installation_id,
            PushSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ):
        if other.registration.get("token") == token:
            other.status = SubscriptionStatus.INACTIVE.value
    subscription = session.get(PushSubscription, installation_id)
    if subscription is None:
        subscription = PushSubscription(installation_id=installation_id)
        session.add(subscription)
    subscription.account_id = actor.account_id
    subscription.channel = data.channel
    subscription.registration = {"token": token}
    subscription.status = SubscriptionStatus.ACTIVE.value
    session.flush()
    return SubscriptionResult(installation_id=installation_id, status="active")


def unsubscribe(session: Session, actor: Actor, installation_id: str) -> None:
    """Baja idempotente. Otra cuenta no puede desactivar una instalación ajena."""
    subscription = session.get(PushSubscription, installation_id)
    if subscription is None:
        return
    if subscription.account_id != actor.account_id:
        raise ForbiddenError("FORBIDDEN", "La suscripción no pertenece a esta cuenta.")
    subscription.status = SubscriptionStatus.INACTIVE.value


# -----------------------------------------------------------------------------
# Outbox
# -----------------------------------------------------------------------------


def enqueue_intent(session: Session, event_id: str, revision: int) -> None:
    """Se llama en la transacción de la detección o la decisión."""
    session.add(NotificationIntent(event_id=event_id, revision=revision))


def _update_content(event: Event, notice: Notice, label: str) -> tuple[str, str]:
    """Dice al negocio y a los vecinos qué decidió la autoridad."""
    nearby = notice.kind == NoticeKind.NEARBY.value
    place = "cerca de tu negocio" if nearby else "en tu negocio"
    if event.review_status == ReviewStatus.CONFIRMED.value:
        title = _CONFIRMED_LABELS.get(event.type, "Incidencia confirmada")
        advice = (
            "Mantente alerta y evita acercarte." if nearby else "Abre la app para ver el estado."
        )
        return (f"{title} {place}", f"La autoridad confirmó la alerta. {advice}")
    if event.review_status == ReviewStatus.DISMISSED.value:
        return ("Alerta descartada", f"La autoridad descartó la alerta {place}.")
    # Corrección: la decisión anterior quedó sin efecto.
    return ("Alerta de nuevo en revisión", f"{label} {place}: la autoridad lo revisará otra vez.")


def _content(
    event: Event, notice: Notice, hide_details: bool, business: Business | None
) -> tuple[str, str]:
    if notice.kind == NoticeKind.AUTHORITY.value and notice.revision > 1:
        # Solo llega a la autoridad cuando otra confirmó (ver _recipients).
        if hide_details or business is None:
            return _CONFIRMED_DISCREET
        place = (
            f"{business.name} · {business.address_label}"
            if business.address_label
            else business.name
        )
        title = _CONFIRMED_LABELS.get(event.type, "Incidencia confirmada")
        return (title, f"{place}. Acude al lugar.")
    if hide_details:
        return _DISCREET
    label = _TYPE_LABELS.get(event.type, "Posible incidente")
    if notice.revision > 1:
        return _update_content(event, notice, label)
    if notice.kind == NoticeKind.AUTHORITY.value:
        return ("Nueva incidencia por revisar", f"{label} pendiente de revisión.")
    if notice.kind == NoticeKind.NEARBY.value:
        return (f"{label} cerca de tu negocio", "Mantente atento. Su verificación está pendiente.")
    return (f"{label} en tu negocio", "Revisa la alerta y el clip en la app.")


def _recipients(session: Session, event: Event, intent: NotificationIntent) -> list[Notice]:
    query = select(Notice).where(
        Notice.event_id == intent.event_id, Notice.revision >= intent.revision
    )
    if intent.revision > 1:
        # Una confirmación avisa también a las demás autoridades para acudir; otras
        # actualizaciones solo al negocio y a los vecinos (la autoridad ya ve la decisión).
        decision = session.scalar(
            select(Decision).where(
                Decision.event_id == event.id,
                Decision.event_version == intent.revision,
                Decision.superseded_at.is_(None),
            )
        )
        if decision is not None and decision.outcome == DecisionOutcome.CONFIRMED.value:
            query = query.where(Notice.recipient_id != decision.actor_id)
        else:
            query = query.where(Notice.kind != NoticeKind.AUTHORITY.value)
    return list(session.scalars(query))


def _already_delivered(session: Session, intent: NotificationIntent, recipient_id: str) -> bool:
    return (
        session.scalar(
            select(Delivery.id).where(
                Delivery.event_id == intent.event_id,
                Delivery.recipient_id == recipient_id,
                Delivery.revision == intent.revision,
                Delivery.channel == DeliveryChannel.MOBILE_PUSH.value,
            )
        )
        is not None
    )


def _process(
    session: Session, settings: Settings, intent: NotificationIntent, sender: PushSender
) -> None:
    event = session.get(Event, intent.event_id)
    if event is None:
        intent.status = OutboxStatus.DONE.value
        return

    batch: list[tuple[str, PushSubscription, PushMessage]] = []
    business = session.get(Business, event.business_id)
    for notice in _recipients(session, event, intent):
        if _already_delivered(session, intent, notice.recipient_id):
            continue
        account = session.get(Account, notice.recipient_id)
        hide_details = bool(account and account.preferences and account.preferences.hide_details)
        title, body = _content(event, notice, hide_details, business)
        subscriptions = session.scalars(
            select(PushSubscription).where(
                PushSubscription.account_id == notice.recipient_id,
                PushSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        )
        for subscription in subscriptions:
            data = {"event_id": event.id, "kind": notice.kind, "status": event.review_status}
            message = PushMessage(subscription.registration["token"], title, body, data)
            batch.append((notice.recipient_id, subscription, message))

    if batch:
        try:
            tickets = sender.send([message for _, _, message in batch])
        except httpx.HTTPError:
            _retry_later(settings, intent, "PROVIDER_UNAVAILABLE")
            return
        _record(session, intent, batch, tickets)

    intent.status = OutboxStatus.DONE.value
    intent.processed_at = utcnow()


def _record(
    session: Session,
    intent: NotificationIntent,
    batch: list[tuple[str, PushSubscription, PushMessage]],
    tickets: list[PushTicket],
) -> None:
    accepted: dict[str, bool] = {}
    errors: dict[str, str] = {}
    for (recipient_id, subscription, _), ticket in zip(batch, tickets, strict=False):
        accepted[recipient_id] = accepted.get(recipient_id, False) or ticket.ok
        if ticket.error:
            errors[recipient_id] = ticket.error
        if ticket.device_gone:
            subscription.status = SubscriptionStatus.INACTIVE.value
    for recipient_id in {recipient for recipient, _, _ in batch}:
        ok = accepted.get(recipient_id, False)
        session.add(
            Delivery(
                event_id=intent.event_id,
                recipient_id=recipient_id,
                revision=intent.revision,
                channel=DeliveryChannel.MOBILE_PUSH.value,
                status=(DeliveryStatus.ACCEPTED if ok else DeliveryStatus.FAILED).value,
                attempts=1,
                last_error=None if ok else errors.get(recipient_id, "PROVIDER_ERROR"),
            )
        )


def _retry_later(settings: Settings, intent: NotificationIntent, error: str) -> None:
    intent.attempts += 1
    intent.last_error = error
    if intent.attempts >= settings.push_max_attempts:
        intent.status = OutboxStatus.FAILED.value
        return
    intent.available_at = utcnow() + _RETRY_DELAY * intent.attempts


def dispatch_pending(session: Session, settings: Settings, sender: PushSender) -> int:
    """Procesa un lote de intenciones vencidas. Devuelve cuántas se trataron."""
    intents = list(
        session.scalars(
            select(NotificationIntent)
            .where(
                NotificationIntent.status == OutboxStatus.PENDING.value,
                NotificationIntent.available_at <= utcnow(),
            )
            .order_by(NotificationIntent.created_at)
            .limit(settings.push_dispatch_batch_size)
        )
    )
    for intent in intents:
        _process(session, settings, intent, sender)
    return len(intents)


def run_dispatch_once(settings: Settings) -> int:
    """Una pasada en su propia transacción; la usa el bucle en segundo plano de la API."""
    token = settings.expo_push_access_token
    sender = ExpoPushSender(token.get_secret_value() if token else None)
    with session_scope(settings) as session:
        processed = dispatch_pending(session, settings, sender)
    if processed:
        logger.info("Notificaciones: %d intenciones despachadas.", processed)
    return processed
