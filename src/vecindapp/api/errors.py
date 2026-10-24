"""Manejo de errores y correlación de solicitudes.

Las rutas públicas (``/api/v1``) responden con el ``Error`` del contrato::

    {"code": "VERSION_CONFLICT", "message": "...", "request_id": "req-...",
     "details": [{"field": "expected_version", "code": "STALE"}]}

El resto (``/health`` y el disparador del modelo) conserva el formato por
defecto de FastAPI. Nunca salen trazas, valores enviados por el cliente,
tokens ni rutas internas: los detalles de validación solo nombran el campo y
el tipo de fallo.
"""

import logging
import re
import uuid
from collections.abc import Awaitable, Callable, Sequence

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from vecindapp.services.errors import (
    ConflictError,
    FieldIssue,
    ForbiddenError,
    NotFoundError,
    ServiceError,
    UnauthenticatedError,
    UnavailableError,
    ValidationFailedError,
)

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"
REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")

_STATUS_BY_CATEGORY: tuple[tuple[type[ServiceError], int], ...] = (
    (ValidationFailedError, 422),
    (UnauthenticatedError, 401),
    (ForbiddenError, 403),
    (NotFoundError, 404),
    (ConflictError, 409),
    (UnavailableError, 503),
)
# Partes de la ubicación que FastAPI antepone y que no son nombres de campo.
_LOCATION_PREFIXES = frozenset({"body", "query", "path", "header", "cookie"})


class ErrorDetail(BaseModel):
    field: str
    code: str


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str
    details: list[ErrorDetail] | None = None


def request_id_of(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    return request_id if isinstance(request_id, str) else f"req-{uuid.uuid4().hex}"


async def assign_request_id(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Correlación técnica: reutiliza ``X-Request-ID`` si es seguro, si no genera uno."""
    incoming = request.headers.get(REQUEST_ID_HEADER, "")
    request_id = incoming if _VALID_REQUEST_ID.fullmatch(incoming) else f"req-{uuid.uuid4().hex}"
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers[REQUEST_ID_HEADER] = request_id
    return response


def _is_public_api(request: Request) -> bool:
    return request.url.path.startswith(API_PREFIX + "/")


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Sequence[FieldIssue] = (),
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorBody(code=code, message=message, request_id=request_id_of(request))
    if details:
        body.details = [ErrorDetail(field=d.field, code=d.code) for d in details]
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(exclude_unset=True),
        headers=headers,
    )


async def _service_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ServiceError)
    status_code = next(
        (status for category, status in _STATUS_BY_CATEGORY if isinstance(exc, category)), 500
    )
    headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
    return error_response(request, status_code, exc.code, exc.message, exc.details, headers)


def _field_name(location: Sequence[str | int]) -> str:
    parts = [str(part) for part in location if part not in _LOCATION_PREFIXES]
    return ".".join(parts) or "body"


async def _validation_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    if not _is_public_api(request):
        return await request_validation_exception_handler(request, exc)
    errors = exc.errors()
    # JSON mal formado es un error de sintaxis (400), no de validación (422).
    if any(error.get("type") == "json_invalid" for error in errors):
        return error_response(request, 400, "BAD_REQUEST", "El cuerpo no es JSON válido.")
    details = [
        FieldIssue(_field_name(error.get("loc", ())), str(error.get("type", "invalid")).upper())
        for error in errors
    ]
    return error_response(request, 422, "VALIDATION", "Revisa los datos enviados.", details)


async def _unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    # Se registra método y ruta, sin query string, cabeceras ni cuerpo.
    logger.exception("Error no controlado en %s %s", request.method, request.url.path)
    if _is_public_api(request):
        return error_response(
            request, 500, "INTERNAL_ERROR", "Ocurrió un error inesperado. Intenta de nuevo."
        )
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ServiceError, _service_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unhandled_exception)
