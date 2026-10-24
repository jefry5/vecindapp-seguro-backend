"""Dependencias comunes de las rutas ``/api/v1``.

La identidad sale siempre de ``Authorization: Bearer <token>``, validado en
el servidor; nunca de un rol o ámbito enviado por el cliente.

Cada ruta que modifica datos confirma la transacción ella misma, antes de
responder: así un fallo al confirmar nunca llega al cliente como éxito. Al
terminar la solicitud la sesión se cierra y descarta lo no confirmado.
"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.integrations.db.session import get_session_factory
from vecindapp.services import access
from vecindapp.services.errors import UnavailableError
from vecindapp.services.scope import Actor

_bearer = HTTPBearer(
    auto_error=False,
    description="Token opaco de sesión devuelto por el registro o AUTH-LOGIN.",
)


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def get_db(settings: SettingsDep) -> Iterator[Session]:
    if settings.database_url is None or not settings.database_url.get_secret_value():
        raise UnavailableError("SERVICE_UNAVAILABLE", "La base de datos no está configurada.")
    session = get_session_factory(settings)()
    try:
        yield session
    finally:
        session.close()


DbSession = Annotated[Session, Depends(get_db)]


def get_actor(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Actor:
    return access.authenticate(db, credentials.credentials if credentials else None)


CurrentActor = Annotated[Actor, Depends(get_actor)]

# Clave de idempotencia de los comandos (alcance actor + operación + recurso).
IdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", max_length=255, description="Clave única por intento lógico."),
]
