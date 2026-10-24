"""Paginación por cursor opaco con orden estable (keyset)."""

import base64
import json
from typing import Any

from vecindapp.core.config import Settings
from vecindapp.services.errors import FieldIssue, ValidationFailedError


def resolve_limit(limit: int | None, settings: Settings) -> int:
    if limit is None:
        return settings.page_size_default
    if not 1 <= limit <= settings.page_size_max:
        raise ValidationFailedError(
            "INVALID_FILTER",
            f"limit debe estar entre 1 y {settings.page_size_max}.",
            [FieldIssue("limit", "OUT_OF_RANGE")],
        )
    return limit


def encode_cursor(*values: str | int) -> str:
    raw = json.dumps(list(values), separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _invalid_cursor() -> ValidationFailedError:
    return ValidationFailedError(
        "INVALID_FILTER", "El cursor no es válido.", [FieldIssue("cursor", "INVALID")]
    )


def decode_cursor(cursor: str, *types: type) -> list[Any]:
    """Valores del cursor, comprobando cantidad y tipo de cada uno."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded))
    except ValueError as exc:
        raise _invalid_cursor() from exc
    if not isinstance(values, list) or len(values) != len(types):
        raise _invalid_cursor()
    if not all(isinstance(value, kind) for value, kind in zip(values, types, strict=True)):
        raise _invalid_cursor()
    return values
