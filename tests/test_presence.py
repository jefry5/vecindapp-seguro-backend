"""Pruebas de presencia de revisores (REV-PRESENCE) y de la trazabilidad de decisiones."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from vecindapp.core.config import Environment, Settings
from vecindapp.enums import DecisionOutcome, ReviewStatus, Role
from vecindapp.integrations.db.base import Base
from vecindapp.integrations.db.models import (
    Account,
    Business,
    Camera,
    Device,
    Event,
    Institution,
    Notice,
    NotificationIntent,
    Producer,
    ReviewPresence,
)
from vecindapp.integrations.expo_push import PushMessage, PushTicket
from vecindapp.schemas.events import CorrectIn, DecideIn
from vecindapp.schemas.notices import PushRegistration, SubscriptionIn
from vecindapp.services import decisions, events, notices, presence, push
from vecindapp.services.errors import ForbiddenError, NotFoundError
from vecindapp.services.scope import Actor

NOW = datetime.now(UTC)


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


def _account(account_id: str, role: Role) -> Account:
    return Account(
        id=account_id,
        name=f"Nombre {account_id}",
        email=f"{account_id}@example.test",
        password_hash="h",
        role=role.value,
        status="active",
        terms_accepted_at=NOW,
        institution_id="inst-1" if role is Role.AUTHORITY else None,
    )


def _actor(
    account_id: str, role: Role = Role.AUTHORITY, regions: frozenset[str] = frozenset({"reg-1"})
) -> Actor:
    return Actor(
        account_id=account_id,
        name=f"Nombre {account_id}",
        role=role,
        session_id=f"ses-{account_id}",
        institution_id=None,
        region_ids=regions if role is Role.AUTHORITY else frozenset(),
    )


@pytest.fixture
def event(db: Session) -> Event:
    owner = _account("owner", Role.BUSINESS)
    business = Business(
        id="biz-1",
        owner_account_id=owner.id,
        name="Bodega Sol",
        category="C",
        version=1,
        region_id="reg-1",
        address_label="Av. Sol 123",
    )
    device = Device(id="dev-1", business_id=business.id, name="D")
    camera = Camera(
        id="cam-1",
        business_id=business.id,
        device_id=device.id,
        name="C",
        equipment_type="ip",
        zone="Z",
    )
    created = Event(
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
    db.add_all(
        [
            Institution(id="inst-1", name="Comisaría"),
            owner,
            _account("aut-1", Role.AUTHORITY),
            _account("aut-2", Role.AUTHORITY),
            Producer(id="prd-1", name="Modelo"),
            business,
            device,
            camera,
            created,
        ]
    )
    db.commit()
    return created


def test_heartbeat_lists_other_active_reviewers_only(
    db: Session, settings: Settings, event: Event
) -> None:
    assert presence.heartbeat(db, settings, _actor("aut-1"), event.id).reviewers == []
    result = presence.heartbeat(db, settings, _actor("aut-2"), event.id)
    assert [reviewer.name for reviewer in result.reviewers] == ["Nombre aut-1"]


def test_stale_reviewer_is_not_listed(db: Session, settings: Settings, event: Event) -> None:
    presence.heartbeat(db, settings, _actor("aut-1"), event.id)
    stale = db.get(ReviewPresence, (event.id, "aut-1"))
    assert stale is not None
    stale.last_seen_at = NOW - timedelta(seconds=settings.review_presence_ttl_seconds + 5)
    db.commit()
    assert presence.heartbeat(db, settings, _actor("aut-2"), event.id).reviewers == []


def test_leave_is_idempotent(db: Session, settings: Settings, event: Event) -> None:
    presence.heartbeat(db, settings, _actor("aut-1"), event.id)
    presence.leave(db, _actor("aut-1"), event.id)
    presence.leave(db, _actor("aut-1"), event.id)
    assert presence.heartbeat(db, settings, _actor("aut-2"), event.id).reviewers == []


def test_presence_is_for_authorities_in_scope(
    db: Session, settings: Settings, event: Event
) -> None:
    with pytest.raises(ForbiddenError):
        presence.heartbeat(db, settings, _actor("owner", Role.BUSINESS), event.id)
    with pytest.raises(NotFoundError):
        presence.heartbeat(db, settings, _actor("aut-1", regions=frozenset({"reg-2"})), event.id)


def test_activity_shows_each_decision_outcome(
    db: Session, settings: Settings, event: Event
) -> None:
    actor = _actor("aut-1")
    decisions.decide(
        db,
        settings,
        actor,
        event.id,
        DecideIn(outcome=DecisionOutcome.CONFIRMED, expected_version=1),
        "k-1",
    )
    decisions.correct(
        db,
        settings,
        actor,
        event.id,
        CorrectIn(target_status=ReviewStatus.PENDING, reason="Error", expected_version=2),
        "k-2",
    )
    decisions.decide(
        db,
        settings,
        actor,
        event.id,
        DecideIn(outcome=DecisionOutcome.DISMISSED, reason="duplicate", expected_version=3),
        "k-3",
    )
    db.commit()
    activity = events.get_event(db, actor, event.id).activity
    decided = [(entry.outcome, entry.reason) for entry in activity if entry.outcome]
    assert decided == [(DecisionOutcome.CONFIRMED, None), (DecisionOutcome.DISMISSED, "duplicate")]


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[PushMessage] = []

    def send(self, messages: list[PushMessage]) -> list[PushTicket]:
        self.sent += messages
        return [PushTicket(ok=True) for _ in messages]


def test_confirmation_notifies_the_other_authorities(
    db: Session, settings: Settings, event: Event
) -> None:
    for account_id in ("aut-1", "aut-2"):
        db.add(Notice(event_id=event.id, recipient_id=account_id, kind="authority", revision=1))
        registration = PushRegistration(token=f"ExponentPushToken[{account_id}]")
        push.subscribe(
            db,
            _actor(account_id),
            f"ins-{account_id}",
            SubscriptionIn(channel="mobile_push", registration=registration),
        )
    db.commit()
    decisions.decide(
        db,
        settings,
        _actor("aut-1"),
        event.id,
        DecideIn(outcome=DecisionOutcome.CONFIRMED, expected_version=1),
        "k-1",
    )
    db.query(NotificationIntent).filter(NotificationIntent.revision == 1).delete()
    db.commit()

    sender = RecordingSender()
    push.dispatch_pending(db, settings, sender)

    assert [message.token for message in sender.sent] == ["ExponentPushToken[aut-2]"]
    assert sender.sent[0].title == "Atraco confirmado"
    assert sender.sent[0].body == "Bodega Sol · Av. Sol 123. Acude al lugar."
    assert sender.sent[0].data["status"] == "confirmed"


def test_sync_includes_events_with_a_notice_for_the_account(
    db: Session, settings: Settings, event: Event
) -> None:
    db.add(_account("vecino", Role.BUSINESS))
    db.add(
        Notice(
            event_id=event.id, recipient_id="vecino", kind="nearby", revision=1, distance_m=180.0
        )
    )
    db.commit()
    decisions.decide(
        db,
        settings,
        _actor("aut-1"),
        event.id,
        DecideIn(outcome=DecisionOutcome.CONFIRMED, expected_version=1),
        "k-1",
    )
    db.commit()
    changes = notices.sync_changes(db, settings, _actor("vecino", Role.BUSINESS)).changes
    assert [change.event_id for change in changes] == [event.id]
