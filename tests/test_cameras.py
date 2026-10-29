"""Pruebas del alta de cámara desde la app transmisora y de la pausa (CTX-CAMERA-TRANSMISSION)."""

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from vecindapp.core.config import Environment, Settings
from vecindapp.enums import DeviceStatus, EquipmentType, MonitoringStatus, Role, TransmissionStatus
from vecindapp.integrations.db.base import Base
from vecindapp.integrations.db.models import Account, Business, Device
from vecindapp.schemas.context import CameraConnection, CameraCreateIn, CameraTransmissionIn
from vecindapp.services import context
from vecindapp.services.errors import NotFoundError
from vecindapp.services.scope import Actor

OWNER = Actor(
    account_id="owner",
    name="Titular",
    role=Role.BUSINESS,
    session_id="ses-owner",
    institution_id=None,
    region_ids=frozenset(),
)


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    session.add_all(
        [
            Account(
                id="owner",
                name="Titular",
                email="owner@example.test",
                password_hash="h",
                role=Role.BUSINESS.value,
                status="active",
                terms_accepted_at=datetime.now(UTC),
            ),
            Business(id="biz-1", owner_account_id="owner", name="Bodega", category="C", version=1),
        ]
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, environment=Environment.TEST)


def _draft() -> CameraCreateIn:
    return CameraCreateIn(
        name="Entrada principal",
        equipment_type=EquipmentType.IP,
        zone="Entrada",
        connection=CameraConnection(host="192.168.1.50", port=554, path="/stream1"),
    )


def test_register_without_device_uses_the_app_device(db: Session, settings: Settings) -> None:
    first = context.register_camera(db, settings, OWNER, "biz-1", _draft()).camera
    second = context.register_camera(db, settings, OWNER, "biz-1", _draft()).camera

    assert first.device_id == second.device_id
    assert db.query(Device).count() == 1
    assert first.connection == CameraConnection(host="192.168.1.50", port=554, path="/stream1")
    assert first.transmission_status is TransmissionStatus.ACTIVE


def test_pause_and_resume_transmission(db: Session, settings: Settings) -> None:
    camera = context.register_camera(db, settings, OWNER, "biz-1", _draft()).camera
    paused = CameraTransmissionIn(transmission_status=TransmissionStatus.PAUSED)

    result = context.set_camera_transmission(db, settings, OWNER, "biz-1", camera.id, paused)
    assert result.camera.transmission_status is TransmissionStatus.PAUSED

    active = CameraTransmissionIn(transmission_status=TransmissionStatus.ACTIVE)
    result = context.set_camera_transmission(db, settings, OWNER, "biz-1", camera.id, active)
    assert result.camera.transmission_status is TransmissionStatus.ACTIVE


def test_unknown_camera_is_not_found(db: Session, settings: Settings) -> None:
    paused = CameraTransmissionIn(transmission_status=TransmissionStatus.PAUSED)
    with pytest.raises(NotFoundError):
        context.set_camera_transmission(db, settings, OWNER, "biz-1", "cam-x", paused)


def test_without_simulation_the_app_camera_waits_for_video(db: Session, settings: Settings) -> None:
    camera = context.register_camera(db, settings, OWNER, "biz-1", _draft()).camera
    assert camera.monitoring_status is MonitoringStatus.UNKNOWN


def test_simulated_transmission_counts_as_monitored_until_paused(db: Session) -> None:
    settings = Settings(
        _env_file=None, environment=Environment.TEST, simulate_app_transmission=True
    )
    camera = context.register_camera(db, settings, OWNER, "biz-1", _draft()).camera
    assert camera.monitoring_status is MonitoringStatus.MONITORED
    device = db.get(Device, camera.device_id)
    assert device is not None and device.status == DeviceStatus.ONLINE.value

    paused = CameraTransmissionIn(transmission_status=TransmissionStatus.PAUSED)
    result = context.set_camera_transmission(db, settings, OWNER, "biz-1", camera.id, paused)
    assert result.camera.monitoring_status is MonitoringStatus.UNKNOWN

    active = CameraTransmissionIn(transmission_status=TransmissionStatus.ACTIVE)
    result = context.set_camera_transmission(db, settings, OWNER, "biz-1", camera.id, active)
    assert result.camera.monitoring_status is MonitoringStatus.MONITORED
