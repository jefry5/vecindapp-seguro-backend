"""Pruebas unitarias de persistencia, modelos ORM y reglas de datos."""

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from vecindapp.integrations.db.base import Base
from vecindapp.integrations.db.models import (
    Account,
    Business,
    Camera,
    Decision,
    Device,
    Event,
    Evidence,
    Institution,
    Preferences,
    Producer,
)

NOW = datetime.now(UTC)


@pytest.fixture
def db_session() -> Iterator[Session]:
    """Sesión aislada en memoria usando SQLite para pruebas rápidas y reproducibles."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _owner(account_id: str, email: str) -> Account:
    return Account(
        id=account_id,
        name="Dueño",
        email=email,
        password_hash="h",
        role="negocio",
        status="active",
        terms_accepted_at=NOW,
    )


def test_create_account_and_relations(db_session: Session) -> None:
    """Verifica creación de cuenta con preferencias e institución."""
    institution = Institution(id="inst-pnp-01", name="Comisaría Central")
    account = Account(
        id="usr-test-1",
        name="Comisario Perez",
        email="perez@policia.gob.pe",
        password_hash="fake_bcrypt_hash",
        role="autoridad",
        status="active",
        institution_id=institution.id,
        scope_label="Comisaría Central",
    )
    account.preferences = Preferences(hide_details=True, sound=False, vibration=False)

    db_session.add_all([institution, account])
    db_session.commit()

    saved = db_session.scalar(select(Account).where(Account.email == "perez@policia.gob.pe"))
    assert saved is not None
    assert saved.role == "autoridad"
    assert saved.preferences is not None
    assert saved.preferences.hide_details is True
    assert saved.institution_id == "inst-pnp-01"


def test_business_and_devices_hierarchy(db_session: Session) -> None:
    """Verifica jerarquía Negocio -> Equipos -> Cámaras."""
    owner = _owner("usr-owner-1", "bodega@test.pe")
    biz = Business(
        id="biz-test-1",
        owner_account_id=owner.id,
        name="Bodega San José",
        category="Bodega",
        latitude=-12.055,
        longitude=-77.102,
        location_verified_at=NOW,
        version=1,
    )
    dev = Device(id="dev-test-1", business_id=biz.id, name="NVR Principal", status="online")
    cam = Camera(
        id="cam-test-1",
        business_id=biz.id,
        device_id=dev.id,
        name="Cámara Entrada",
        equipment_type="ip",
        zone="Entrada",
    )

    db_session.add_all([owner, biz, dev, cam])
    db_session.commit()

    saved_biz = db_session.scalar(select(Business).where(Business.id == "biz-test-1"))
    assert saved_biz is not None
    assert len(saved_biz.devices) == 1
    assert len(saved_biz.devices[0].cameras) == 1
    assert saved_biz.devices[0].cameras[0].name == "Cámara Entrada"


def _event(event_id: str, producer_event_id: str, biz: Business, cam: Camera) -> Event:
    return Event(
        id=event_id,
        business_id=biz.id,
        camera_id=cam.id,
        producer_id="prd-1",
        producer_event_id=producer_event_id,
        occurred_at=NOW,
        type="possible_robbery",
        severity="high",
        review_status="pending",
        version=1,
    )


def test_event_idempotency_constraint(db_session: Session) -> None:
    """Regla: dos ingestas con mismo productor e id de productor no deben duplicarse."""
    owner = _owner("usr-o", "o@t.pe")
    biz = Business(id="biz-1", owner_account_id=owner.id, name="B", category="C", version=1)
    dev = Device(id="dev-1", business_id=biz.id, name="D")
    cam = Camera(
        id="cam-1", business_id=biz.id, device_id=dev.id, name="C", equipment_type="ip", zone="Z"
    )
    producer = Producer(id="prd-1", name="Modelo")
    db_session.add_all([owner, biz, dev, cam, producer])
    db_session.commit()

    db_session.add(_event("evt-1", "prod-evt-100", biz, cam))
    db_session.commit()

    # Intentar insertar duplicado con el mismo producer_event_id del mismo productor
    db_session.add(_event("evt-2", "prod-evt-100", biz, cam))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_decision_and_evidence_lifecycle(db_session: Session) -> None:
    """Regla: una sola decisión vigente por evento; el descarte guarda motivo."""
    owner = _owner("usr-o2", "o2@t.pe")
    institution = Institution(id="inst-1", name="Institución")
    authority = Account(
        id="usr-auth",
        name="Oficial",
        email="auth@t.pe",
        password_hash="h",
        role="autoridad",
        status="active",
        institution_id=institution.id,
    )
    biz = Business(id="biz-2", owner_account_id=owner.id, name="B2", category="C", version=1)
    dev = Device(id="dev-2", business_id=biz.id, name="D2")
    cam = Camera(
        id="cam-2", business_id=biz.id, device_id=dev.id, name="C2", equipment_type="ip", zone="Z"
    )
    producer = Producer(id="prd-1", name="Modelo")
    db_session.add_all([owner, institution, authority, biz, dev, cam, producer])
    db_session.commit()

    evt = _event("evt-dec-1", "prod-101", biz, cam)
    evi = Evidence(
        id="evi-1",
        event_id=evt.id,
        resource_url="https://media.cloudinary.com/clips/test.mp4",
        status="available",
        media_type="video/mp4",
        duration_ms=15000,
    )
    dec = Decision(
        id="dec-1",
        event_id=evt.id,
        event_version=2,
        outcome="dismissed",
        actor_id=authority.id,
        actor_name=authority.name,
        reason="incorrect_detection",
        observation="Falsa alarma, objeto cotidiano",
        decided_at=NOW,
    )
    db_session.add_all([evt, evi, dec])
    db_session.commit()

    saved_evt = db_session.scalar(select(Event).where(Event.id == evt.id))
    assert saved_evt is not None
    assert saved_evt.evidence is not None
    assert saved_evt.evidence.resource_url is not None
    assert saved_evt.evidence.resource_url.startswith("https://")
    saved_dec = db_session.get(Decision, "dec-1")
    assert saved_dec is not None
    assert saved_dec.outcome == "dismissed"
    assert saved_dec.reason == "incorrect_detection"

    # Una segunda decisión vigente para el mismo evento debe fallar por unicidad
    dec2 = Decision(
        id="dec-2",
        event_id=evt.id,
        event_version=3,
        outcome="confirmed",
        actor_id=authority.id,
        actor_name=authority.name,
        decided_at=NOW,
    )
    db_session.add(dec2)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
