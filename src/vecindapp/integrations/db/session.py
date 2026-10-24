"""Conexión y gestión de sesiones con SQLAlchemy.

Permite trabajar con PostgreSQL (driver psycopg) o SQLite (para tests o desarrollo local).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from vecindapp.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


def _configure_sqlite(engine: Engine, *, foreign_keys: bool) -> None:
    """Ajustes para que SQLite se comporte como PostgreSQL en desarrollo.

    - pysqlite abre y cierra transacciones por su cuenta y rompe los SAVEPOINT
      (los usa la importación del modelo). Se le quita ese control y
      SQLAlchemy emite el BEGIN (receta documentada por SQLAlchemy).
    - SQLite no comprueba claves foráneas salvo que se pida en cada conexión;
      sin ellas, las claves compuestas cámara/equipo/negocio no protegerían.
    """

    def on_connect(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.isolation_level = None
        if foreign_keys:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    def on_begin(connection: Any) -> None:
        connection.exec_driver_sql("BEGIN")

    event.listen(engine, "connect", on_connect)
    event.listen(engine, "begin", on_begin)


def create_db_engine(url: str, *, sqlite_foreign_keys: bool = True) -> Engine:
    """Crea el engine de SQLAlchemy configurado según el tipo de base de datos.

    ``sqlite_foreign_keys=False`` solo para migraciones: el modo batch recrea
    tablas y, con claves foráneas activas, arrastraría en cascada las filas hijas.
    """
    if url.startswith("sqlite"):
        # SQLite en memoria o archivo local
        connect_args = {"check_same_thread": False}
        if ":memory:" in url:
            engine = create_engine(url, connect_args=connect_args, poolclass=StaticPool)
        else:
            engine = create_engine(url, connect_args=connect_args)
        _configure_sqlite(engine, foreign_keys=sqlite_foreign_keys)
        return engine

    # PostgreSQL con psycopg3 u otros motores
    return create_engine(
        url,
        echo=False,
        pool_pre_ping=True,
    )


@lru_cache
def get_engine_for_settings(database_url_str: str | None) -> Engine | None:
    if not database_url_str:
        return None
    return create_db_engine(database_url_str)


def get_engine(settings: Settings | None = None) -> Engine:
    st = settings or get_settings()
    url = st.database_url.get_secret_value() if st.database_url else None
    if not url:
        raise RuntimeError(
            "No se ha configurado VECINDAPP_DATABASE_URL en el entorno o archivo .env"
        )
    engine = get_engine_for_settings(url)
    if engine is None:
        raise RuntimeError("No se pudo inicializar el engine de base de datos.")
    return engine


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    engine = get_engine(settings)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


@contextmanager
def session_scope(settings: Settings | None = None) -> Iterator[Session]:
    """Unidad de trabajo fuera de FastAPI: confirma al salir o revierte si falla.

    Los servicios no confirman: la frontera de la transacción es de quien los
    llama (la ruta HTTP o un comando).
    """
    factory = get_session_factory(settings)
    with factory() as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise


def get_db() -> Iterator[Session]:
    """Dependencia inyectable para FastAPI."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


def check_database_connection(
    settings: Settings | None = None, timeout_s: float = 2.0
) -> tuple[bool, str | None]:
    """Comprueba de forma real la conexión con la base de datos (SELECT 1).

    Devuelve (True, None) si responde, o (False, mensaje_error) si falla.
    """
    st = settings or get_settings()
    if not st.database_url:
        return False, "VECINDAPP_DATABASE_URL no configurada"
    try:
        engine = get_engine(st)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:
        logger.warning("Fallo al comprobar la base de datos: %s", exc)
        return False, str(exc)
