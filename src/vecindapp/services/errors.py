"""Errores de negocio tipados.

Los servicios no conocen HTTP: lanzan una de estas categorías con el código
estable del contrato (``EMAIL_EXISTS``, ``VERSION_CONFLICT``...) y un mensaje
seguro para el usuario. La API traduce la categoría a su estado HTTP.

Política de ocultación: un recurso fuera del ámbito del actor responde
``NotFoundError``, igual que uno inexistente, para no revelar que existe. ``ForbiddenError``
queda para cuando el rol no puede hacer la operación en absoluto.
"""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldIssue:
    field: str
    code: str


class ServiceError(Exception):
    def __init__(self, code: str, message: str, details: Sequence[FieldIssue] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = tuple(details)


class ValidationFailedError(ServiceError):
    """Datos válidos en forma pero no aceptables por las reglas (422)."""


class UnauthenticatedError(ServiceError):
    """Sin sesión válida o credenciales incorrectas (401)."""


class ForbiddenError(ServiceError):
    """El rol del actor no permite la operación (403)."""


class NotFoundError(ServiceError):
    """No existe o no está en el ámbito del actor (404)."""


class ConflictError(ServiceError):
    """Choque de versión, de idempotencia o de estado (409)."""


class UnavailableError(ServiceError):
    """Falta configuración o un recurso no está disponible (503)."""


def not_found(code: str = "NOT_FOUND") -> NotFoundError:
    return NotFoundError(code, "El recurso no existe o no está disponible.")


def version_conflict() -> ConflictError:
    return ConflictError(
        "VERSION_CONFLICT",
        "El recurso fue actualizado. Consulta su estado vigente.",
        [FieldIssue("expected_version", "STALE")],
    )
