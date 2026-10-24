"""Módulo 5 — Avisos (NTF-LIST/GET/ACK) y sincronización (LIVE-SYNC)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from vecindapp.enums import ChangeKind, NoticeKind, ReviewStatus, Severity
from vecindapp.schemas.common import InputModel
from vecindapp.schemas.events import BusinessRef


class NearbyNotice(BaseModel):
    """Aviso a un negocio cercano: sin clip, sin negocio de origen ni ubicación exacta."""

    event_id: str
    revision: int
    review_status: ReviewStatus
    activity_status: Literal["active", "expired"]
    severity: Severity
    distance_m: float
    occurred_at: datetime
    updated_at: datetime
    acknowledged_at: datetime | None
    type: str


class OwnAuthorityNotice(BaseModel):
    """Aviso al negocio de origen o a una autoridad; permite abrir EVT-GET."""

    event_id: str
    kind: Literal["own", "authority"]
    revision: int
    type: str
    severity: Severity
    review_status: ReviewStatus
    occurred_at: datetime
    updated_at: datetime
    business: BusinessRef
    acknowledged_at: datetime | None


class NoticePage(BaseModel):
    items: list[NearbyNotice] | list[OwnAuthorityNotice]
    next_cursor: str | None
    kind: NoticeKind


class NoticeDetail(BaseModel):
    kind: NoticeKind
    notice: NearbyNotice | OwnAuthorityNotice


class AckResult(BaseModel):
    event_id: str
    acknowledged_at: datetime


class ChangeOut(BaseModel):
    event_id: str
    version: int
    kind: ChangeKind


class SyncResult(BaseModel):
    changes: list[ChangeOut]
    next_cursor: str
    resync_required: bool


class PushRegistration(InputModel):
    """Registro opaco del proveedor (token de Expo Push): secreto, nunca se devuelve."""

    token: str = Field(min_length=1, max_length=255)


class SubscriptionIn(InputModel):
    channel: Literal["mobile_push", "web_push"]
    registration: PushRegistration


class SubscriptionResult(BaseModel):
    installation_id: str
    status: Literal["active"]
