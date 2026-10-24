"""Piezas comunes de los esquemas públicos (ME-ContratosAPI, edición 1.3)."""

import re
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

T = TypeVar("T")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_email(value: str) -> str:
    email = value.strip().lower()
    if not _EMAIL_RE.match(email):
        raise ValueError("correo no válido")
    return email


Email = Annotated[str, Field(max_length=320), AfterValidator(_normalize_email)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
# Sin recortar: los espacios forman parte de la contraseña. La longitud mínima
# la aplica el servicio según la política configurada.
Password = Annotated[str, Field(min_length=1, max_length=256)]
Version = Annotated[int, Field(ge=1)]


class InputModel(BaseModel):
    """Entrada de un cliente: rechaza campos desconocidos.

    El cliente no puede colar ``role``, ``scope`` ni un propietario ajeno.
    """

    model_config = ConfigDict(extra="forbid")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None


class Point(BaseModel):
    """Coordenadas decimales en grados; no son seguimiento GPS."""

    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
