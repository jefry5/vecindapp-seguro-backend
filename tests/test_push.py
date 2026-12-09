"""Pruebas de suscripción push y del despachador del outbox (NTF-SUBSCRIBE / NTF-DELIVER)."""

from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from vecindapp.core.config import Environment, Settings
from vecindapp.enums import Role
from vecindapp.integrations.db.base import Base
from vecindapp.integrations.db.models import (
    Account,
    Business,
    Camera,
    Delivery,
    Device,
    Event,
    Notice,
    NotificationIntent,
    Preferences,
    Producer,
    PushSubscription,
)
from vecindapp.integrations.expo_push import PushMessage, PushTicket
from vecindapp.schemas.notices import PushRegistration, SubscriptionIn
from vecindapp.services import push
from vecindapp.services.errors import ForbiddenError, ValidationFailedError
from vecindapp.services.scope import Actor

NOW = datetime.now(UTC)
TOKEN = "ExponentPushToken[prueba-123]"


class FakeSender:
    def __init__(self, tickets: list[PushTicket] | None = None, fail: bool = False) -> None:
        self.sent: list[PushMessage] = []
        self._tickets = tickets
        self._fail = fail

    def send(self, messages: list[PushMessage]) -> list[PushTicket]:
        if self._fail:
            raise httpx.ConnectError("sin red")
        self.sent += messages
        return self._tickets or [PushTicket(ok=True) for _ in messages]


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, environment=Environment.TEST)


def _account(account_id: str, *, hide_details: bool = False) -> Account:
    account = Account(
        id=account_id,
        name="Dueño",
        email=f"{account_id}@example.test",
        password_hash="h",
        role=Role.BUSINESS.value,
        status="active",
        terms_accepted_at=NOW,
    )
    account.preferences = Preferences(hide_details=hide_details, sound=True, vibration=True)
    return account


def _actor(account_id: str) -> Actor:
    return Actor(
        account_id=account_id,
        name="Dueño",
        role=Role.BUSINESS,
        session_id="ses-1",
        institution_id=None,
        region_ids=frozenset(),
    )


def _event_with_notice(db: Session, owner: Account) -> Event:
    business = Business(id="biz-1", owner_account_id=owner.id, name="B", category="C", version=1)
    device = Device(id="dev-1", business_id=business.id, name="D")
    camera = Camera(
        id="cam-1",
        business_id=business.id,
        device_id=device.id,
        name="C",
        equipment_type="ip",
        zone="Z",
    )
    event = Event(
        id="evt-1",
        business_id=business.id,
        camera_id=camera.id,
        producer_id="prd-1",
        producer_event_id="p-1",
        occurred_at=NOW,
        type="possible_robbery",
        severity="high",
        review_status="pending",
        version=1,
    )
    db.add_all([owner, Producer(id="prd-1", name="Modelo"), business, device, camera, event])
    db.add(Notice(event_id=event.id, recipient_id=owner.id, kind="own", revision=1))
    push.enqueue_intent(db, event.id, 1)
    db.commit()
    return event


def _subscribe(db: Session, account_id: str, installation_id: str = "ins-1") -> None:
    data = SubscriptionIn(channel="mobile_push", registration=PushRegistration(token=TOKEN))
    push.subscribe(db, _actor(account_id), installation_id, data)
    db.commit()


def test_subscribe_moves_installation_to_current_account(db: Session) -> None:
    db.add_all([_account("acc-1"), _account("acc-2")])
    db.commit()
    _subscribe(db, "acc-1")
    _subscribe(db, "acc-2")
    subscription = db.get(PushSubscription, "ins-1")
    assert subscription is not None and subscription.account_id == "acc-2"


def test_subscribe_rejects_unknown_token_format(db: Session) -> None:
    db.add(_account("acc-1"))
    db.commit()
    data = SubscriptionIn(channel="mobile_push", registration=PushRegistration(token="fcm-token"))
    with pytest.raises(ValidationFailedError):
        push.subscribe(db, _actor("acc-1"), "ins-1", data)


def test_unsubscribe_is_idempotent_and_owner_only(db: Session) -> None:
    db.add_all([_account("acc-1"), _account("acc-2")])
    db.commit()
    push.unsubscribe(db, _actor("acc-1"), "ins-inexistente")
    _subscribe(db, "acc-1")
    with pytest.raises(ForbiddenError):
        push.unsubscribe(db, _actor("acc-2"), "ins-1")
    push.unsubscribe(db, _actor("acc-1"), "ins-1")
    subscription = db.get(PushSubscription, "ins-1")
    assert subscription is not None and subscription.status == "inactive"


def test_dispatch_sends_once_and_records_accepted_delivery(db: Session, settings: Settings) -> None:
    owner = _account("acc-1")
    _event_with_notice(db, owner)
    _subscribe(db, owner.id)
    sender = FakeSender()

    assert push.dispatch_pending(db, settings, sender) == 1
    db.commit()
    assert push.dispatch_pending(db, settings, sender) == 0

    assert len(sender.sent) == 1
    assert sender.sent[0].data == {"event_id": "evt-1", "kind": "own", "status": "pending"}
    delivery = db.scalar(select(Delivery))
    assert delivery is not None and delivery.status == "accepted"


def test_dispatch_hides_details_when_preferred(db: Session, settings: Settings) -> None:
    owner = _account("acc-1", hide_details=True)
    _event_with_notice(db, owner)
    _subscribe(db, owner.id)
    sender = FakeSender()
    push.dispatch_pending(db, settings, sender)
    assert sender.sent[0].body.startswith("Atención requerida")


def test_dispatch_retries_later_when_provider_is_down(db: Session, settings: Settings) -> None:
    owner = _account("acc-1")
    _event_with_notice(db, owner)
    _subscribe(db, owner.id)
    push.dispatch_pending(db, settings, FakeSender(fail=True))
    intent = db.scalar(select(NotificationIntent))
    assert intent is not None and intent.status == "pending" and intent.attempts == 1
    assert db.scalar(select(Delivery)) is None


def test_dispatch_deactivates_unregistered_device(db: Session, settings: Settings) -> None:
    owner = _account("acc-1")
    _event_with_notice(db, owner)
    _subscribe(db, owner.id)
    gone = FakeSender(tickets=[PushTicket(ok=False, error="DeviceNotRegistered")])
    push.dispatch_pending(db, settings, gone)
    db.commit()
    subscription = db.get(PushSubscription, "ins-1")
    assert subscription is not None and subscription.status == "inactive"
    delivery = db.scalar(select(Delivery))
    assert delivery is not None and delivery.status == "failed"


def test_subscribe_deactivates_same_token_on_other_installation(db: Session) -> None:
    db.add_all([_account("acc-1"), _account("acc-2")])
    db.commit()
    _subscribe(db, "acc-1", "ins-viejo")
    _subscribe(db, "acc-2", "ins-nuevo")
    old = db.get(PushSubscription, "ins-viejo")
    assert old is not None and old.status == "inactive"


@pytest.mark.parametrize(
    ("kind", "status", "title", "body_start"),
    [
        ("own", "confirmed", "Atraco confirmado en tu negocio", "La autoridad confirmó"),
        ("nearby", "confirmed", "Atraco confirmado cerca de tu negocio", "La autoridad confirmó"),
        ("own", "dismissed", "Alerta descartada", "La autoridad descartó"),
        ("nearby", "dismissed", "Alerta descartada", "La autoridad descartó"),
        ("own", "pending", "Alerta de nuevo en revisión", "Posible atraco en tu negocio"),
        ("nearby", "pending", "Alerta de nuevo en revisión", "Posible atraco cerca de tu negocio"),
    ],
)
def test_update_says_what_the_authority_decided(
    db: Session, settings: Settings, kind: str, status: str, title: str, body_start: str
) -> None:
    owner = _account("acc-1")
    event = _event_with_notice(db, owner)
    _subscribe(db, owner.id)
    push.dispatch_pending(db, settings, FakeSender())
    notice = db.scalar(select(Notice))
    assert notice is not None
    notice.kind, notice.revision = kind, 2
    notice.distance_m = 164.0 if kind == "nearby" else None
    event.review_status, event.version = status, 2
    push.enqueue_intent(db, event.id, 2)
    db.commit()

    sender = FakeSender()
    push.dispatch_pending(db, settings, sender)

    assert sender.sent[0].title == title
    assert sender.sent[0].body.startswith(body_start)
