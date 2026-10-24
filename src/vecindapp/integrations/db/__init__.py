"""Módulo de persistencia y base de datos con SQLAlchemy."""

from vecindapp.integrations.db.base import Base
from vecindapp.integrations.db.session import (
    check_database_connection,
    create_db_engine,
    get_db,
    get_engine,
    get_session_factory,
    session_scope,
)

__all__ = [
    "Base",
    "check_database_connection",
    "create_db_engine",
    "get_db",
    "get_engine",
    "get_session_factory",
    "session_scope",
]
