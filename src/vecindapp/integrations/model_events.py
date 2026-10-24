"""Lectura de la tabla que escribe el servicio del modelo (``eventos``).

Es la salida real del modelo (MOD-EMIT): el backend solo la lee. La define
``supabase_tabla_eventos.sql`` y la escribe ``integrations/publicar.py``; aquí
no se crea, no se altera y no se marca nada. Lo ya importado se reconoce por
``events.producer_event_id``.

Vive en un ``MetaData`` propio para que Alembic no la gestione.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

from sqlalchemy import (
    ARRAY,
    JSON,
    Column,
    DateTime,
    Integer,
    MetaData,
    Numeric,
    Row,
    String,
    Table,
    Text,
    Uuid,
    and_,
    cast,
    exists,
    inspect,
    select,
)
from sqlalchemy.orm import Session

from vecindapp.integrations.db.models import Event, as_utc

_model_metadata = MetaData()


@lru_cache
def model_events_table(name: str) -> Table:
    return Table(
        name,
        _model_metadata,
        Column("id", Uuid(as_uuid=False), primary_key=True),
        Column("video_id", Integer),
        Column("tipo", Text, nullable=False),
        Column("detectado_en", DateTime(timezone=True), nullable=False),
        Column("segundo_video", Numeric(8, 2, asdecimal=False), nullable=False),
        Column("personas", Integer),
        Column("senales", ARRAY(Text).with_variant(JSON(), "sqlite")),
        Column("confianza", Numeric(5, 4, asdecimal=False)),
        Column("clip_public_id", Text),
        Column("clip_url", Text),
        Column("creado_en", DateTime(timezone=True), nullable=False),
    )


@dataclass(frozen=True)
class ModelEventRow:
    """Una fila de ``eventos`` tal como la guardó el modelo."""

    id: str
    tipo: str
    detected_at: datetime
    video_second: float
    people: int | None
    signals: list[str]
    confidence: float | None
    clip_public_id: str | None
    clip_url: str | None


def table_exists(session: Session, name: str) -> bool:
    return inspect(session.connection()).has_table(name)


def _to_row(row: Row[tuple[object, ...]]) -> ModelEventRow:
    data = row._mapping
    return ModelEventRow(
        id=str(data["id"]),
        tipo=str(data["tipo"]),
        detected_at=as_utc(data["detectado_en"]),
        video_second=float(data["segundo_video"]),
        people=data["personas"],
        signals=list(data["senales"] or []),
        confidence=data["confianza"],
        clip_public_id=data["clip_public_id"],
        clip_url=data["clip_url"],
    )


def fetch_pending(
    session: Session, *, table_name: str, producer_id: str, limit: int
) -> list[ModelEventRow]:
    """Filas que todavía no tienen evento importado, de la más antigua a la más nueva."""
    table = model_events_table(table_name)
    already_imported = exists().where(
        and_(
            Event.producer_id == producer_id,
            Event.producer_event_id == cast(table.c.id, String),
        )
    )
    query = (
        select(table).where(~already_imported).order_by(table.c.creado_en, table.c.id).limit(limit)
    )
    return [_to_row(row) for row in session.execute(query)]
