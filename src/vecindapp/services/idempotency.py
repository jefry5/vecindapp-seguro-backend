"""Comandos con ``Idempotency-Key``.

Alcance: actor + operación + recurso + clave. Misma clave y misma huella de
solicitud devuelven el resultado guardado sin repetir el efecto; misma clave
con otra huella es ``IDEMPOTENCY_CONFLICT``. Se comprueba antes que la versión,
como pide el contrato, y se guarda en la misma transacción que el efecto: si
el comando falla, no queda clave registrada.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.core.security import hash_secret
from vecindapp.integrations.db.models import IdempotencyKey
from vecindapp.services.common import utcnow
from vecindapp.services.errors import ConflictError, FieldIssue, ValidationFailedError

M = TypeVar("M", bound=BaseModel)

# Actor de las operaciones públicas sin sesión (registro).
PUBLIC_ACTOR = "public"
# Recurso de las operaciones que no apuntan a uno existente (altas).
NO_RESOURCE = "-"
_MAX_KEY_LENGTH = 255


@dataclass(frozen=True)
class IdempotencyScope:
    key: str
    actor_ref: str
    operation: str
    resource_ref: str
    request_hash: str


def scope_for(
    key: str | None,
    *,
    actor_ref: str,
    operation: str,
    resource_ref: str,
    payload: Mapping[str, Any],
) -> IdempotencyScope | None:
    """Alcance de la clave, o None si el cliente no envió ninguna."""
    if key is None:
        return None
    key = key.strip()
    if not key or len(key) > _MAX_KEY_LENGTH:
        raise ValidationFailedError(
            "VALIDATION",
            "La clave de idempotencia no es válida.",
            [FieldIssue("Idempotency-Key", "INVALID")],
        )
    request_hash = hash_secret(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    )
    return IdempotencyScope(key, actor_ref, operation, resource_ref, request_hash)


def require_scope(
    key: str | None,
    *,
    actor_ref: str,
    operation: str,
    resource_ref: str,
    payload: Mapping[str, Any],
) -> IdempotencyScope:
    scope = scope_for(
        key, actor_ref=actor_ref, operation=operation, resource_ref=resource_ref, payload=payload
    )
    if scope is None:
        raise ValidationFailedError(
            "VALIDATION",
            "Esta operación requiere una clave de idempotencia.",
            [FieldIssue("Idempotency-Key", "REQUIRED")],
        )
    return scope


def lookup(session: Session, scope: IdempotencyScope) -> dict[str, Any] | None:
    """Cuerpo guardado para esta clave, o None si es la primera vez."""
    row = session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.actor_ref == scope.actor_ref,
            IdempotencyKey.operation == scope.operation,
            IdempotencyKey.resource_ref == scope.resource_ref,
            IdempotencyKey.key == scope.key,
        )
    )
    if row is None:
        return None
    if row.expires_at <= utcnow():
        session.delete(row)
        session.flush()
        return None
    if row.request_hash != scope.request_hash:
        raise ConflictError(
            "IDEMPOTENCY_CONFLICT", "La clave de idempotencia ya se usó con otra solicitud."
        )
    if row.response_body is None:
        raise ConflictError("IDEMPOTENCY_CONFLICT", "La solicitud con esta clave sigue en curso.")
    return row.response_body


def remember(
    session: Session,
    settings: Settings,
    scope: IdempotencyScope,
    body: dict[str, Any],
    status: int,
) -> None:
    """Guarda el resultado. Nunca debe contener secretos (p. ej. tokens de sesión)."""
    session.add(
        IdempotencyKey(
            actor_ref=scope.actor_ref,
            operation=scope.operation,
            resource_ref=scope.resource_ref,
            key=scope.key,
            request_hash=scope.request_hash,
            response_status=status,
            response_body=body,
            expires_at=utcnow() + timedelta(hours=settings.idempotency_ttl_hours),
        )
    )
    try:
        session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "IDEMPOTENCY_CONFLICT", "Otra solicitud con la misma clave se procesó a la vez."
        ) from exc


def run(
    session: Session,
    settings: Settings,
    scope: IdempotencyScope | None,
    result_type: type[M],
    action: Callable[[], M],
    *,
    status: int = 200,
) -> M:
    """Ejecuta ``action`` una sola vez por clave; los reintentos reciben el mismo resultado."""
    if scope is None:
        return action()
    previous = lookup(session, scope)
    if previous is not None:
        return result_type.model_validate(previous)
    result = action()
    remember(session, settings, scope, result.model_dump(mode="json"), status)
    return result
