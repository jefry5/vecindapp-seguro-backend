from logging.config import fileConfig
from typing import Any

from alembic import context

import vecindapp.integrations.db.models  # noqa: F401 (registra todos los modelos)
from vecindapp.core.config import get_settings
from vecindapp.integrations.db.base import Base
from vecindapp.integrations.db.session import create_db_engine

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_url() -> str:
    settings = get_settings()
    if settings.database_url and settings.database_url.get_secret_value():
        return settings.database_url.get_secret_value()
    url = config.get_main_option("sqlalchemy.url")
    if not url or url.startswith("driver://"):
        return "sqlite:///./vecindapp.db"
    return url


def include_object(
    obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    """Solo compara lo que declara el ORM.

    En Supabase conviven tablas que Alembic no gestiona (``eventos``, que
    escribe el servicio del modelo, y cualquier otra creada a mano). Sin este
    filtro, ``alembic revision --autogenerate`` propondría borrarlas.
    """
    return not (type_ == "table" and reflected and compare_to is None)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    url = get_url()
    is_sqlite = url.startswith("sqlite")
    # Sin claves foráneas en SQLite: el modo batch recrea tablas y, con ellas
    # activas, borrar la tabla original arrastraría en cascada las filas hijas.
    connectable = create_db_engine(url, sqlite_foreign_keys=False)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=is_sqlite,
            include_object=include_object,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
