"""Utilidades pequeñas que comparten los servicios."""

from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, Result


def utcnow() -> datetime:
    return datetime.now(UTC)


def rowcount(result: Result[Any]) -> int:
    """Filas afectadas por un UPDATE/DELETE (comparación atómica de versión)."""
    return cast(CursorResult[Any], result).rowcount


def like_pattern(text: str) -> str:
    """Patrón LIKE literal: los comodines del usuario no amplían la búsqueda."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
