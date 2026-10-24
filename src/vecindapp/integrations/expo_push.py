"""Adaptador del servicio de notificaciones de Expo (Expo Push API).

El servicio reenvía a FCM (Android) o APNs (iOS) con las credenciales del
proyecto en Expo, así que el backend no guarda credenciales de Firebase.
«Aceptado» por Expo no significa entregado al dispositivo ni leído.
"""

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
# Límite del servicio por solicitud.
MAX_MESSAGES_PER_REQUEST = 100
TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True)
class PushMessage:
    token: str
    title: str
    body: str
    data: dict[str, str]


@dataclass(frozen=True)
class PushTicket:
    """Resultado por mensaje: ``ok`` o un código de error estable del proveedor."""

    ok: bool
    error: str | None = None

    @property
    def device_gone(self) -> bool:
        return self.error == "DeviceNotRegistered"


class PushSender(Protocol):
    def send(self, messages: list[PushMessage]) -> list[PushTicket]: ...


class ExpoPushSender:
    def __init__(self, access_token: str | None = None) -> None:
        self._headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if access_token:
            self._headers["Authorization"] = f"Bearer {access_token}"

    def send(self, messages: list[PushMessage]) -> list[PushTicket]:
        tickets: list[PushTicket] = []
        for start in range(0, len(messages), MAX_MESSAGES_PER_REQUEST):
            tickets += self._send_chunk(messages[start : start + MAX_MESSAGES_PER_REQUEST])
        return tickets

    def _send_chunk(self, messages: list[PushMessage]) -> list[PushTicket]:
        payload = [
            {
                "to": message.token,
                "title": message.title,
                "body": message.body,
                "data": message.data,
                "sound": "default",
                "priority": "high",
                "channelId": "alerts",
            }
            for message in messages
        ]
        response = httpx.post(
            EXPO_PUSH_URL, json=payload, headers=self._headers, timeout=TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return [_ticket(item) for item in response.json().get("data", [])]


def _ticket(item: dict[str, Any]) -> PushTicket:
    if item.get("status") == "ok":
        return PushTicket(ok=True)
    details = item.get("details") or {}
    error = details.get("error") if isinstance(details, dict) else None
    return PushTicket(ok=False, error=str(error or "PROVIDER_ERROR")[:64])
