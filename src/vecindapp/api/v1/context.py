"""Módulo 2 — Negocio, equipos y cámaras."""

from typing import Annotated

from fastapi import APIRouter, Query

from vecindapp.api.deps import CurrentActor, DbSession, IdempotencyKey, SettingsDep
from vecindapp.schemas.common import Page
from vecindapp.schemas.context import (
    BusinessCreateIn,
    BusinessResult,
    BusinessSummaryOut,
    BusinessUpdateIn,
    CameraCreateIn,
    CameraOut,
    CameraResult,
    CameraTransmissionIn,
    DeviceDetail,
    DeviceList,
    LocationIn,
    LocationResult,
)
from vecindapp.services import context

router = APIRouter(prefix="/businesses", tags=["negocio"])


@router.post("", status_code=201, summary="CTX-CREATE — Registrar negocio")
def create_business(
    body: BusinessCreateIn,
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    idempotency_key: IdempotencyKey = None,
) -> BusinessResult:
    result = context.create_business(db, settings, actor, body, idempotency_key)
    db.commit()
    return result


@router.get("/{business_id}", summary="CTX-GET — Datos del negocio")
def get_business(business_id: str, actor: CurrentActor, db: DbSession) -> BusinessResult:
    return context.get_business(db, actor, business_id)


@router.patch("/{business_id}", summary="CTX-UPDATE — Editar datos del negocio")
def update_business(
    business_id: str,
    body: BusinessUpdateIn,
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    idempotency_key: IdempotencyKey = None,
) -> BusinessResult:
    result = context.update_business(db, settings, actor, business_id, body, idempotency_key)
    db.commit()
    return result


@router.put("/{business_id}/location", summary="CTX-LOCATION — Confirmar ubicación")
def set_location(
    business_id: str,
    body: LocationIn,
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    idempotency_key: IdempotencyKey = None,
) -> LocationResult:
    result = context.set_location(db, settings, actor, business_id, body, idempotency_key)
    db.commit()
    return result


@router.get("/{business_id}/summary", summary="CTX-HOME — Resumen del negocio")
def get_summary(business_id: str, actor: CurrentActor, db: DbSession) -> BusinessSummaryOut:
    return context.get_summary(db, actor, business_id)


@router.get("/{business_id}/devices", summary="CTX-DEVICES — Equipos del negocio")
def list_devices(business_id: str, actor: CurrentActor, db: DbSession) -> DeviceList:
    return context.list_devices(db, actor, business_id)


@router.get("/{business_id}/devices/{device_id}", summary="CTX-DEVICE-GET — Equipo y cámaras")
def get_device(
    business_id: str, device_id: str, actor: CurrentActor, db: DbSession
) -> DeviceDetail:
    return context.get_device(db, actor, business_id, device_id)


@router.get("/{business_id}/cameras", summary="CTX-CAMERAS — Cámaras del negocio")
def list_cameras(
    business_id: str,
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int | None, Query()] = None,
) -> Page[CameraOut]:
    return context.list_cameras(db, settings, actor, business_id, cursor, limit)


@router.post(
    "/{business_id}/cameras", status_code=201, summary="CTX-REGISTER-CAMERA — Registrar cámara"
)
def register_camera(
    business_id: str,
    body: CameraCreateIn,
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
    idempotency_key: IdempotencyKey = None,
) -> CameraResult:
    result = context.register_camera(db, settings, actor, business_id, body, idempotency_key)
    db.commit()
    return result


@router.get("/{business_id}/cameras/{camera_id}", summary="CTX-CAMERA-GET — Detalle de cámara")
def get_camera(
    business_id: str, camera_id: str, actor: CurrentActor, db: DbSession
) -> CameraResult:
    return context.get_camera(db, actor, business_id, camera_id)


@router.patch(
    "/{business_id}/cameras/{camera_id}/transmission",
    summary="CTX-CAMERA-TRANSMISSION — Pausar o reanudar la transmisión",
)
def set_camera_transmission(
    business_id: str,
    camera_id: str,
    body: CameraTransmissionIn,
    actor: CurrentActor,
    db: DbSession,
    settings: SettingsDep,
) -> CameraResult:
    result = context.set_camera_transmission(db, settings, actor, business_id, camera_id, body)
    db.commit()
    return result
