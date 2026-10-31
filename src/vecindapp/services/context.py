"""Módulo 2 — Negocio, equipos y cámaras (CTX-*).

Solo el titular administra su negocio. La autoridad puede consultar los datos
de un negocio de su región (CTX-GET), pero no modificarlos ni ver su equipo.

Los equipos locales no se registran desde los clientes: no hay protocolo de
aprovisionamiento acordado, así que se crean con comandos locales
(``services/admin.py``). Guardar una cámara no prueba que esté conectada.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.enums import (
    DeviceStatus,
    EquipmentType,
    MonitoringStatus,
    Role,
    TransmissionStatus,
)
from vecindapp.integrations.db.models import Business, Camera, Device
from vecindapp.schemas.common import Page, Point
from vecindapp.schemas.context import (
    BusinessCreateIn,
    BusinessOut,
    BusinessResult,
    BusinessSummaryOut,
    BusinessUpdateIn,
    CameraConnection,
    CameraCreateIn,
    CameraOut,
    CameraResult,
    CameraSummary,
    CameraTransmissionIn,
    DeviceDetail,
    DeviceList,
    DeviceOut,
    LocationIn,
    LocationResult,
)
from vecindapp.services import idempotency
from vecindapp.services.common import rowcount, utcnow
from vecindapp.services.errors import FieldIssue, ValidationFailedError, not_found, version_conflict
from vecindapp.services.pagination import decode_cursor, encode_cursor, resolve_limit
from vecindapp.services.scope import Actor, can_see_business, owned_business, require_role


def business_point(business: Business) -> Point | None:
    if business.latitude is None or business.longitude is None:
        return None
    return Point(latitude=business.latitude, longitude=business.longitude)


def _business_out(business: Business) -> BusinessOut:
    return BusinessOut(
        id=business.id,
        name=business.name,
        category=business.category,
        ruc=business.ruc,
        point=business_point(business),
        location_verified_at=business.location_verified_at,
        version=business.version,
        address_label=business.address_label,
    )


def _device_out(device: Device) -> DeviceOut:
    return DeviceOut(
        id=device.id,
        business_id=device.business_id,
        name=device.name,
        status=DeviceStatus(device.status),
        last_status_at=device.last_status_at,
    )


def _camera_out(camera: Camera) -> CameraOut:
    return CameraOut(
        id=camera.id,
        business_id=camera.business_id,
        device_id=camera.device_id,
        name=camera.name,
        equipment_type=EquipmentType(camera.equipment_type),
        channel=camera.channel,
        zone=camera.zone,
        monitoring_status=MonitoringStatus(camera.monitoring_status),
        last_activity_at=camera.last_activity_at,
        connection=(
            CameraConnection(
                host=camera.stream_host,
                port=camera.stream_port,
                path=camera.stream_path,
                username=camera.stream_username,
            )
            if camera.stream_host is not None and camera.stream_port is not None
            else None
        ),
        transmission_status=TransmissionStatus(camera.transmission_status),
    )


def _bump_version(
    session: Session, business: Business, expected_version: int, values: dict[str, Any]
) -> None:
    """Aplica cambios solo si nadie modificó el negocio desde ``expected_version``."""
    changed = rowcount(
        session.execute(
            update(Business)
            .where(Business.id == business.id, Business.version == expected_version)
            .values(**values, version=expected_version + 1, updated_at=utcnow())
        )
    )
    if changed != 1:
        raise version_conflict()
    session.refresh(business)


# -----------------------------------------------------------------------------
# Negocio
# -----------------------------------------------------------------------------


def get_business(session: Session, actor: Actor, business_id: str) -> BusinessResult:
    """CTX-GET: el titular, o una autoridad de la región del negocio."""
    business = session.get(Business, business_id)
    if business is None or not can_see_business(actor, business):
        raise not_found()
    return BusinessResult(business=_business_out(business))


def create_business(
    session: Session,
    settings: Settings,
    actor: Actor,
    data: BusinessCreateIn,
    idempotency_key: str | None = None,
) -> BusinessResult:
    """CTX-CREATE: alta sin ubicación; la región la asigna un comando local."""
    require_role(actor, Role.BUSINESS)
    scope = idempotency.scope_for(
        idempotency_key,
        actor_ref=actor.account_id,
        operation="create_business",
        resource_ref=idempotency.NO_RESOURCE,
        payload=data.model_dump(),
    )

    def action() -> BusinessResult:
        business = Business(
            owner_account_id=actor.account_id,
            region_id=None,
            name=data.name,
            category=data.category,
            ruc=data.ruc,
            version=1,
        )
        session.add(business)
        session.flush()
        return BusinessResult(business=_business_out(business))

    return idempotency.run(session, settings, scope, BusinessResult, action, status=201)


def update_business(
    session: Session,
    settings: Settings,
    actor: Actor,
    business_id: str,
    data: BusinessUpdateIn,
    idempotency_key: str | None = None,
) -> BusinessResult:
    """CTX-UPDATE: ausente conserva; ``ruc: null`` limpia; no toca la ubicación."""
    business = owned_business(session, actor, business_id)
    changes: dict[str, Any] = {
        field: getattr(data, field)
        for field in ("name", "category", "ruc")
        if field in data.model_fields_set
    }
    if not changes:
        raise ValidationFailedError("VALIDATION", "Indica al menos un dato a cambiar.")
    not_nullable = [
        field for field in ("name", "category") if field in changes and changes[field] is None
    ]
    if not_nullable:
        raise ValidationFailedError(
            "VALIDATION",
            "Ese dato no se puede dejar vacío.",
            [FieldIssue(field, "NOT_NULLABLE") for field in not_nullable],
        )
    scope = idempotency.scope_for(
        idempotency_key,
        actor_ref=actor.account_id,
        operation="update_business",
        resource_ref=business_id,
        payload=data.model_dump(exclude_unset=True),
    )

    def action() -> BusinessResult:
        _bump_version(session, business, data.expected_version, changes)
        return BusinessResult(business=_business_out(business))

    return idempotency.run(session, settings, scope, BusinessResult, action)


def set_location(
    session: Session,
    settings: Settings,
    actor: Actor,
    business_id: str,
    data: LocationIn,
    idempotency_key: str | None = None,
) -> LocationResult:
    """CTX-LOCATION: confirma el punto. No recalcula destinatarios de eventos antiguos."""
    business = owned_business(session, actor, business_id)
    scope = idempotency.scope_for(
        idempotency_key,
        actor_ref=actor.account_id,
        operation="set_location",
        resource_ref=business_id,
        payload=data.model_dump(),
    )

    def action() -> LocationResult:
        now = utcnow()
        _bump_version(
            session,
            business,
            data.expected_version,
            {
                "latitude": data.point.latitude,
                "longitude": data.point.longitude,
                "location_verified_at": now,
            },
        )
        return LocationResult(
            business_id=business.id,
            point=data.point,
            location_verified_at=now,
            version=business.version,
        )

    return idempotency.run(session, settings, scope, LocationResult, action)


def get_summary(session: Session, actor: Actor, business_id: str) -> BusinessSummaryOut:
    """CTX-HOME: conteos reales; sin señal de monitoreo, ``unknown`` y conteo null."""
    owned_business(session, actor, business_id, code="BUSINESS_NOT_FOUND")
    statuses = list(
        session.scalars(select(Camera.monitoring_status).where(Camera.business_id == business_id))
    )
    unknown = MonitoringStatus.UNKNOWN.value
    has_signal = any(status != unknown for status in statuses)
    monitored = (
        sum(status == MonitoringStatus.MONITORED.value for status in statuses)
        if has_signal
        else None
    )
    # Sin regla acordada para estados mixtos: solo se afirma un estado común.
    distinct = set(statuses)
    overall = MonitoringStatus(distinct.pop()) if len(distinct) == 1 else MonitoringStatus.UNKNOWN
    return BusinessSummaryOut(
        configuration_status="configured" if statuses else "needs_camera",
        camera_count=len(statuses),
        monitored_camera_count=monitored,
        monitoring_status=overall,
    )


# -----------------------------------------------------------------------------
# Equipos y cámaras
# -----------------------------------------------------------------------------


def list_devices(session: Session, actor: Actor, business_id: str) -> DeviceList:
    owned_business(session, actor, business_id)
    devices = session.scalars(
        select(Device)
        .where(Device.business_id == business_id)
        .order_by(Device.created_at, Device.id)
    )
    return DeviceList(items=[_device_out(device) for device in devices])


def get_device(session: Session, actor: Actor, business_id: str, device_id: str) -> DeviceDetail:
    owned_business(session, actor, business_id)
    device = session.scalar(
        select(Device).where(Device.id == device_id, Device.business_id == business_id)
    )
    if device is None:
        raise not_found("DEVICE_NOT_FOUND")
    cameras = sorted(device.cameras, key=lambda camera: (camera.created_at, camera.id))
    return DeviceDetail(
        device=_device_out(device),
        cameras=[CameraSummary(id=c.id, name=c.name, zone=c.zone) for c in cameras],
    )


def list_cameras(
    session: Session,
    settings: Settings,
    actor: Actor,
    business_id: str,
    cursor: str | None = None,
    limit: int | None = None,
) -> Page[CameraOut]:
    owned_business(session, actor, business_id)
    size = resolve_limit(limit, settings)
    query = select(Camera).where(Camera.business_id == business_id)
    if cursor is not None:
        created, camera_id = decode_cursor(cursor, str, str)
        created_at = datetime.fromisoformat(created)
        query = query.where(
            or_(
                Camera.created_at > created_at,
                (Camera.created_at == created_at) & (Camera.id > camera_id),
            )
        )
    rows = list(session.scalars(query.order_by(Camera.created_at, Camera.id).limit(size + 1)))
    page, has_more = rows[:size], len(rows) > size
    next_cursor = encode_cursor(page[-1].created_at.isoformat(), page[-1].id) if has_more else None
    return Page[CameraOut](items=[_camera_out(c) for c in page], next_cursor=next_cursor)


def get_camera(session: Session, actor: Actor, business_id: str, camera_id: str) -> CameraResult:
    owned_business(session, actor, business_id)
    camera = session.scalar(
        select(Camera).where(Camera.id == camera_id, Camera.business_id == business_id)
    )
    if camera is None:
        raise not_found("CAMERA_NOT_FOUND")
    return CameraResult(camera=_camera_out(camera))


# Equipo que representa a la app transmisora del negocio (S05).
APP_DEVICE_NAME = "Este dispositivo (app)"


def _app_device(session: Session, business_id: str) -> Device:
    device = session.scalar(
        select(Device).where(Device.business_id == business_id, Device.name == APP_DEVICE_NAME)
    )
    if device is None:
        device = Device(business_id=business_id, name=APP_DEVICE_NAME)
        session.add(device)
        session.flush()
    return device


def _simulate_app_transmission(settings: Settings, camera: Camera, device: Device) -> None:
    """Pruebas sin transmisor real: la cámara de la app cuenta como conectada mientras no esté
    pausada. Con ``simulate_app_transmission`` en False no cambia nada."""
    if not settings.simulate_app_transmission or device.name != APP_DEVICE_NAME:
        return
    device.status = DeviceStatus.ONLINE.value
    camera.monitoring_status = (
        MonitoringStatus.MONITORED.value
        if camera.transmission_status == TransmissionStatus.ACTIVE.value
        else MonitoringStatus.UNKNOWN.value
    )


def set_camera_transmission(
    session: Session,
    settings: Settings,
    actor: Actor,
    business_id: str,
    camera_id: str,
    data: CameraTransmissionIn,
) -> CameraResult:
    """CTX-CAMERA-TRANSMISSION: el titular pausa o reanuda el envío. Repetirlo no cambia nada."""
    owned_business(session, actor, business_id)
    camera = session.scalar(
        select(Camera).where(Camera.id == camera_id, Camera.business_id == business_id)
    )
    if camera is None:
        raise not_found("CAMERA_NOT_FOUND")
    camera.transmission_status = data.transmission_status.value
    device = session.get(Device, camera.device_id)
    if device is not None:
        _simulate_app_transmission(settings, camera, device)
    session.flush()
    return CameraResult(camera=_camera_out(camera))


def register_camera(
    session: Session,
    settings: Settings,
    actor: Actor,
    business_id: str,
    data: CameraCreateIn,
    idempotency_key: str | None = None,
) -> CameraResult:
    """CTX-REGISTER-CAMERA: el equipo debe ser del mismo negocio. Sin contraseñas.

    Sin ``device_id`` transmite la app del negocio: se usa (o crea) su equipo.
    """
    owned_business(session, actor, business_id)
    device: Device | None
    if data.device_id is None:
        device = _app_device(session, business_id)
    else:
        device = session.scalar(
            select(Device).where(Device.id == data.device_id, Device.business_id == business_id)
        )
    if device is None:
        raise ValidationFailedError(
            "INVALID_DEVICE",
            "El equipo no pertenece a este negocio.",
            [FieldIssue("device_id", "INVALID")],
        )
    scope = idempotency.scope_for(
        idempotency_key,
        actor_ref=actor.account_id,
        operation="register_camera",
        resource_ref=business_id,
        payload=data.model_dump(),
    )

    connection = data.connection

    def action() -> CameraResult:
        camera = Camera(
            business_id=business_id,
            device_id=device.id,
            name=data.name,
            equipment_type=data.equipment_type.value,
            channel=data.channel,
            zone=data.zone,
            monitoring_status=MonitoringStatus.UNKNOWN.value,
            stream_host=connection.host if connection else None,
            stream_port=connection.port if connection else None,
            stream_path=connection.path if connection else None,
            stream_username=connection.username if connection else None,
            transmission_status=TransmissionStatus.ACTIVE.value,
        )
        session.add(camera)
        _simulate_app_transmission(settings, camera, device)
        session.flush()
        return CameraResult(camera=_camera_out(camera))

    return idempotency.run(session, settings, scope, CameraResult, action, status=201)
