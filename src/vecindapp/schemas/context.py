"""Módulo 2 — Negocio, equipos y cámaras (CTX-*)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from vecindapp.enums import DeviceStatus, EquipmentType, MonitoringStatus, TransmissionStatus
from vecindapp.schemas.common import InputModel, Name, Point, ShortText, Version


class BusinessOut(BaseModel):
    id: str
    name: str
    category: str
    ruc: str | None
    point: Point | None
    location_verified_at: datetime | None
    version: int
    address_label: str | None


class BusinessResult(BaseModel):
    business: BusinessOut


class BusinessCreateIn(InputModel):
    name: Name
    category: ShortText
    ruc: str | None = Field(default=None, min_length=1, max_length=20)


class BusinessUpdateIn(InputModel):
    """Actualización parcial: un campo ausente se conserva; ``ruc: null`` lo limpia.

    ``name`` y ``category`` no admiten null: el servicio lo rechaza.
    """

    name: Name | None = None
    category: ShortText | None = None
    ruc: str | None = Field(default=None, min_length=1, max_length=20)
    expected_version: Version


class LocationIn(InputModel):
    point: Point
    confirmed: Literal[True]
    expected_version: Version


class LocationResult(BaseModel):
    business_id: str
    point: Point
    location_verified_at: datetime
    version: int


class DeviceOut(BaseModel):
    id: str
    business_id: str
    name: str
    status: DeviceStatus
    last_status_at: datetime | None


class DeviceList(BaseModel):
    items: list[DeviceOut]


class CameraSummary(BaseModel):
    id: str
    name: str
    zone: str


class DeviceDetail(BaseModel):
    device: DeviceOut
    cameras: list[CameraSummary]


class CameraConnection(InputModel):
    """Dirección de red de la cámara. La contraseña nunca llega al servidor."""

    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    path: str | None = Field(default=None, min_length=1, max_length=255)
    username: str | None = Field(default=None, min_length=1, max_length=100)


class CameraOut(BaseModel):
    id: str
    business_id: str
    device_id: str
    name: str
    equipment_type: EquipmentType
    channel: str | None
    zone: str
    monitoring_status: MonitoringStatus
    last_activity_at: datetime | None
    connection: CameraConnection | None
    transmission_status: TransmissionStatus


class CameraResult(BaseModel):
    camera: CameraOut


class CameraCreateIn(InputModel):
    # Sin equipo: transmite la app del negocio (S05 · Transmitir desde este dispositivo).
    device_id: str | None = Field(default=None, min_length=1, max_length=64)
    name: Name
    equipment_type: EquipmentType
    channel: str | None = Field(default=None, min_length=1, max_length=50)
    zone: ShortText
    connection: CameraConnection | None = None


class CameraTransmissionIn(InputModel):
    transmission_status: TransmissionStatus


class BusinessSummaryOut(BaseModel):
    configuration_status: Literal["needs_camera", "configured"]
    camera_count: int
    monitored_camera_count: int | None
    monitoring_status: MonitoringStatus
