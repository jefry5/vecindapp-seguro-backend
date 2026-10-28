"""Esquema persistido de VecindApp Seguro (ME-ContratosAPI, edición 1.3).

Bloques:
- Acceso: instituciones, regiones, cuentas, preferencias, sesiones,
  invitaciones, desafíos de correo web, recuperación e idempotencia.
- Contexto: negocios, equipos locales, productores del modelo y cámaras.
- Incidencias: eventos, evidencias, decisiones, correcciones, actividad y
  registro de cambios para sincronización.
- Avisos: destinatarios, intención durable de aviso, entregas y suscripciones.

Reglas que hace cumplir la propia base, no solo el código:
- Estados y catálogos cerrados (CHECK con los valores de ``vecindapp.enums``).
- La cámara pertenece al mismo negocio que su equipo, y el evento al mismo
  negocio que su cámara (claves foráneas compuestas).
- Una sola decisión vigente por evento: la primera válida gana.
- Evidencia ``available`` solo con URL HTTPS y MIME confirmados.
- Las credenciales (sesión, invitación, desafío, recuperación) se guardan
  como hash; el valor en claro solo lo ve el cliente una vez.
- La historia no se borra en cascada: un negocio o una cámara con eventos no
  se pueden eliminar.

La tabla ``eventos`` (``supabase_tabla_eventos.sql``) no está aquí: es la
salida del servicio del modelo, que no se modifica. El backend la lee e
importa cada fila a ``events`` (``services/model_import.py``); ver la
correspondencia en ``Event``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship

from vecindapp.enums import (
    AccountStatus,
    ActivityKind,
    ChallengeStatus,
    ChangeKind,
    DecisionOutcome,
    DeliveryChannel,
    DeliveryStatus,
    DeviceStatus,
    EquipmentType,
    EvidenceStatus,
    MonitoringStatus,
    NoticeKind,
    OutboxStatus,
    ProducerStatus,
    ReviewStatus,
    Role,
    Severity,
    SubscriptionStatus,
    TransmissionStatus,
)
from vecindapp.integrations.db.base import Base

ID = String(64)
# Hash SHA-256 en hexadecimal de un secreto de alta entropía (token o código).
SECRET_HASH = String(64)

_AUTHORITY = Role.AUTHORITY.value
_BUSINESS = Role.BUSINESS.value


def _utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """Identificador opaco de texto; el contrato excluye contadores visibles."""
    return f"{prefix}-{uuid.uuid4().hex}"


def as_utc(value: datetime) -> datetime:
    """Instante en UTC. Un valor sin zona se interpreta como UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """Instante siempre en UTC y con zona, en cualquier motor.

    PostgreSQL guarda ``timestamptz``; SQLite no conserva la zona y devolvería
    fechas ingenuas que no se pueden comparar con ``datetime.now(UTC)``.
    """

    impl = DateTime
    cache_ok = True

    def __init__(self) -> None:
        super().__init__(timezone=True)

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else as_utc(value)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else as_utc(value)


def _one_of(column: str, values: type[StrEnum]) -> CheckConstraint:
    allowed = ", ".join(f"'{member.value}'" for member in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_valid")


def _created_at() -> Mapped[datetime]:
    return mapped_column(UtcDateTime(), default=_utcnow)


def _updated_at() -> Mapped[datetime]:
    return mapped_column(UtcDateTime(), default=_utcnow, onupdate=_utcnow)


# =============================================================================
# Acceso
# =============================================================================

account_regions = Table(
    "account_regions",
    Base.metadata,
    Column("account_id", ID, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True),
    Column("region_id", ID, ForeignKey("regions.id", ondelete="RESTRICT"), primary_key=True),
)

invitation_regions = Table(
    "invitation_regions",
    Base.metadata,
    Column("invitation_id", ID, ForeignKey("invitations.id", ondelete="CASCADE"), primary_key=True),
    Column("region_id", ID, ForeignKey("regions.id", ondelete="RESTRICT"), primary_key=True),
)


class Institution(Base):
    """Institución de autoridad. Se crea con fixtures locales: no hay panel admin."""

    __tablename__ = "institutions"

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("inst"))
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = _created_at()


class Region(Base):
    """Ámbito institucional aprobado; no son coordenadas GPS.

    Une autoridades y negocios: una autoridad ve los eventos de los negocios
    cuya región está entre las suyas (``account_regions``).
    """

    __tablename__ = "regions"

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("reg"))
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = _created_at()


class Account(Base):
    """Cuenta de negocio o de autoridad (Account / Scope del contrato).

    ``Scope`` no se guarda aparte: ``business_ids`` sale de ``businesses``
    (titular), ``institution_id`` de esta fila y ``region_ids`` de
    ``account_regions``. El rol y el ámbito los asigna el servidor.

    ``status`` (habilitación), ``email_verified_at`` (verificación real, solo
    en el registro web) y la membresía institucional son dimensiones
    distintas: una cuenta móvil activa tiene ``email_verified_at`` null.
    """

    __tablename__ = "accounts"
    __table_args__ = (
        _one_of("role", Role),
        _one_of("status", AccountStatus),
        CheckConstraint("email = lower(email)", name="email_normalized"),
        CheckConstraint(
            f"(role = '{_AUTHORITY}' AND institution_id IS NOT NULL)"
            f" OR (role = '{_BUSINESS}' AND institution_id IS NULL)",
            name="institution_matches_role",
        ),
        CheckConstraint(
            f"role = '{_AUTHORITY}' OR scope_label IS NULL", name="scope_label_authority_only"
        ),
        CheckConstraint(
            f"role <> '{_BUSINESS}' OR terms_accepted_at IS NOT NULL",
            name="business_accepted_terms",
        ),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("usr"))
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), unique=True)
    phone: Mapped[str | None] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(40))
    email_verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    institution_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("institutions.id", ondelete="RESTRICT"), index=True
    )
    # Etiqueta institucional visible; nunca un código de invitación utilizable.
    scope_label: Mapped[str | None] = mapped_column(String(200))
    # Invitación consumida en el alta de autoridad (trazabilidad e idempotencia).
    invitation_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("invitations.id", ondelete="SET NULL"), index=True
    )
    # Consentimiento del alta de negocio. El texto/versión aún se acuerda.
    terms_accepted_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    terms_version: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()

    preferences: Mapped[Preferences | None] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    regions: Mapped[list[Region]] = relationship(secondary=account_regions)


class Preferences(Base):
    """Preferencias del titular (AUTH-PREFS), separadas del permiso del SO.

    Sin valores por defecto: el contrato no los fija, los decide el alta.
    """

    __tablename__ = "preferences"

    account_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True
    )
    hide_details: Mapped[bool] = mapped_column(Boolean)
    sound: Mapped[bool] = mapped_column(Boolean)
    vibration: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = _updated_at()

    account: Mapped[Account] = relationship(back_populates="preferences")


class AuthSession(Base):
    """Sesión opaca (AUTH-LOGIN / AUTH-LOGOUT). Solo se guarda el hash del token.

    Sirve igual para móvil (cabecera) y web (cookie HttpOnly): el transporte
    no cambia la fila. Revocar es poner ``revoked_at``; nunca se reactiva.
    """

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("ses"))
    account_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(SECRET_HASH, unique=True)
    remember: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class Invitation(Base):
    """Invitación institucional (AUTH-INVITE, AUTH-REGISTER-AUTHORITY[-WEB]).

    Solo se guarda el hash del código. ``invitation_token`` no se persiste: es
    una prueba firmada por el servidor que se revalida contra esta fila al
    consumirla. ``used_count <= usage_limit`` lo garantiza la base, así que un
    consumo concurrente no puede superar el límite.
    """

    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint("usage_limit > 0", name="usage_limit_positive"),
        CheckConstraint("used_count >= 0 AND used_count <= usage_limit", name="used_within_limit"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("inv"))
    code_hash: Mapped[str] = mapped_column(SECRET_HASH, unique=True)
    institution_id: Mapped[str] = mapped_column(
        ID, ForeignKey("institutions.id", ondelete="RESTRICT"), index=True
    )
    scope_label: Mapped[str | None] = mapped_column(String(200))
    # Política de correo: si ambos son null, cualquier correo es elegible.
    allowed_email: Mapped[str | None] = mapped_column(String(320))
    allowed_email_domain: Mapped[str | None] = mapped_column(String(255))
    usage_limit: Mapped[int] = mapped_column(Integer)
    used_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = _created_at()

    regions: Mapped[list[Region]] = relationship(secondary=invitation_regions)


class EmailChallenge(Base):
    """Código por correo, exclusivo del registro web de autoridad (AUTH-VERIFY/RESEND).

    El registro móvil nunca crea desafíos. Un reenvío marca el anterior como
    ``superseded`` y crea otro; consumirlo activa la cuenta pendiente.
    """

    __tablename__ = "email_challenges"
    __table_args__ = (
        _one_of("status", ChallengeStatus),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("ch"))
    account_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    code_hash: Mapped[str] = mapped_column(SECRET_HASH)
    status: Mapped[str] = mapped_column(String(20), default=ChallengeStatus.PENDING.value)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    consumed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = _created_at()


class PasswordResetToken(Base):
    """Token de un solo uso para recuperar la contraseña (AUTH-RECOVER/RESET)."""

    __tablename__ = "password_reset_tokens"

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("rst"))
    account_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(SECRET_HASH, unique=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    used_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = _created_at()


class IdempotencyKey(Base):
    """Resultado de un comando con ``Idempotency-Key`` (actor + operación + recurso).

    Misma clave y misma huella (``request_hash``) devuelven el resultado
    guardado; misma clave con otra huella es conflicto. ``actor_ref`` y
    ``resource_ref`` nunca son null para que la unicidad se comporte igual en
    PostgreSQL y SQLite (dos NULL no colisionan): las operaciones públicas sin
    sesión usan un valor fijo del servicio.

    ``response_body`` no guarda secretos: una sesión emitida no se repite
    desde aquí. ``expires_at`` obliga a fijar una retención; no hay caché
    infinita.
    """

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("actor_ref", "operation", "resource_ref", "key"),)

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("idk"))
    actor_ref: Mapped[str] = mapped_column(String(64))
    operation: Mapped[str] = mapped_column(String(64))
    resource_ref: Mapped[str] = mapped_column(String(64))
    key: Mapped[str] = mapped_column(String(255))
    request_hash: Mapped[str] = mapped_column(SECRET_HASH)
    # Null mientras el comando está en curso.
    response_status: Mapped[int | None] = mapped_column(Integer)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)


# =============================================================================
# Contexto: negocio, equipos y cámaras
# =============================================================================


class Business(Base):
    """Establecimiento (CTX-*). Se crea sin ubicación; CTX-LOCATION la confirma.

    El punto y su fecha de confirmación van juntos: o están los tres campos o
    ninguno. ``version`` sirve para la concurrencia optimista.
    """

    __tablename__ = "businesses"
    __table_args__ = (
        CheckConstraint("latitude BETWEEN -90 AND 90", name="latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="longitude_range"),
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL AND location_verified_at IS NULL)"
            " OR (latitude IS NOT NULL AND longitude IS NOT NULL"
            " AND location_verified_at IS NOT NULL)",
            name="point_confirmed_together",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("biz"))
    owner_account_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="RESTRICT"), index=True
    )
    # Asignada por fixtures; null deja el negocio fuera de todo ámbito de autoridad.
    region_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("regions.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100))
    ruc: Mapped[str | None] = mapped_column(String(20))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    location_verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    address_label: Mapped[str | None] = mapped_column(String(255))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()

    owner: Mapped[Account] = relationship()
    region: Mapped[Region | None] = relationship()
    devices: Mapped[list[Device]] = relationship(
        back_populates="business", cascade="all, delete-orphan"
    )


class Device(Base):
    """Equipo local del negocio. Sin protocolo de aprovisionamiento: fixtures.

    ``status`` es ``unknown`` mientras no haya una señal real.
    """

    __tablename__ = "devices"
    __table_args__ = (
        _one_of("status", DeviceStatus),
        # Destino de la clave compuesta de cameras: misma cámara, mismo negocio.
        UniqueConstraint("id", "business_id"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("dev"))
    business_id: Mapped[str] = mapped_column(
        ID, ForeignKey("businesses.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=DeviceStatus.UNKNOWN.value)
    last_status_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = _created_at()

    business: Mapped[Business] = relationship(back_populates="devices")
    cameras: Mapped[list[Camera]] = relationship(
        back_populates="device", cascade="all, delete-orphan"
    )


class Producer(Base):
    """Identidad técnica de quien emite detecciones (el proceso del modelo).

    EVT-INGEST rechaza productores deshabilitados y cámaras que no tienen
    asignadas (``cameras.producer_id``). Al ser un módulo Python interno no
    hay credencial HTTP: la identidad la fija la configuración del worker.
    """

    __tablename__ = "producers"
    __table_args__ = (_one_of("status", ProducerStatus),)

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("prd"))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=ProducerStatus.ACTIVE.value)
    created_at: Mapped[datetime] = _created_at()


class Camera(Base):
    """Metadatos de cámara (CTX-CAMERAS). Guardarla no prueba conexión real.

    Guarda la dirección de red de la cámara para la app transmisora, pero
    nunca su contraseña: esa queda en el dispositivo. La clave compuesta con
    ``devices`` impide asociar un equipo de otro negocio.
    """

    __tablename__ = "cameras"
    __table_args__ = (
        _one_of("equipment_type", EquipmentType),
        _one_of("monitoring_status", MonitoringStatus),
        _one_of("transmission_status", TransmissionStatus),
        ForeignKeyConstraint(
            ["device_id", "business_id"],
            ["devices.id", "devices.business_id"],
            ondelete="CASCADE",
        ),
        # Destino de la clave compuesta de events.
        UniqueConstraint("id", "business_id"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("cam"))
    business_id: Mapped[str] = mapped_column(
        ID, ForeignKey("businesses.id", ondelete="CASCADE"), index=True
    )
    device_id: Mapped[str] = mapped_column(ID, index=True)
    producer_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("producers.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    equipment_type: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str | None] = mapped_column(String(50))
    zone: Mapped[str] = mapped_column(String(100))
    monitoring_status: Mapped[str] = mapped_column(
        String(20), default=MonitoringStatus.UNKNOWN.value
    )
    last_activity_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    stream_host: Mapped[str | None] = mapped_column(String(255))
    stream_port: Mapped[int | None] = mapped_column(Integer)
    stream_path: Mapped[str | None] = mapped_column(String(255))
    stream_username: Mapped[str | None] = mapped_column(String(100))
    transmission_status: Mapped[str] = mapped_column(
        String(10), default=TransmissionStatus.ACTIVE.value
    )
    created_at: Mapped[datetime] = _created_at()

    device: Mapped[Device] = relationship(back_populates="cameras")
    business: Mapped[Business] = relationship(viewonly=True)
    producer: Mapped[Producer | None] = relationship()


# =============================================================================
# Incidencias: eventos, evidencia, decisiones y vigencia
# =============================================================================


class Event(Base):
    """Detección recibida (EVT-INGEST), importada de la tabla ``eventos`` del modelo.

    Correspondencia con ``eventos`` (``supabase_tabla_eventos.sql``):

        id            -> producer_event_id  detectado_en -> occurred_at
        tipo + personas -> type + severity  clip_url     -> evidences.resource_url
        clip_public_id -> evidence_ref      segundo_video -> source_offset_ms
        personas      -> people_count       senales      -> signals
        confianza     -> weapon_confidence

    ``received_at`` es el momento en que el backend la importa, no ``creado_en``.

    ``people_count``, ``signals`` y ``weapon_confidence`` son diagnóstico interno
    del modelo y no forman parte de ningún DTO público. ``weapon_confidence`` no
    es una probabilidad de robo.

    Detección (este registro), revisión (``review_status``), vigencia
    (``expires_at``), entrega y lectura (``notices``/``deliveries``) son
    dimensiones separadas. La vigencia se deriva de ``expires_at``; null
    significa sin plazo ratificado, no «activo».
    """

    __tablename__ = "events"
    __table_args__ = (
        _one_of("severity", Severity),
        _one_of("review_status", ReviewStatus),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("people_count >= 0", name="people_count_non_negative"),
        CheckConstraint("weapon_confidence BETWEEN 0 AND 1", name="weapon_confidence_range"),
        CheckConstraint("source_offset_ms >= 0", name="source_offset_non_negative"),
        ForeignKeyConstraint(
            ["camera_id", "business_id"],
            ["cameras.id", "cameras.business_id"],
            ondelete="RESTRICT",
        ),
        # Idempotencia de la ingesta: mismo productor y mismo id no duplican.
        UniqueConstraint("producer_id", "producer_event_id"),
        Index("ix_events_business_occurred", "business_id", "occurred_at"),
        Index("ix_events_camera_occurred", "camera_id", "occurred_at"),
        Index("ix_events_review_occurred", "review_status", "occurred_at"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("evt"))
    business_id: Mapped[str] = mapped_column(ID, ForeignKey("businesses.id", ondelete="RESTRICT"))
    camera_id: Mapped[str] = mapped_column(ID)
    producer_id: Mapped[str] = mapped_column(
        ID, ForeignKey("producers.id", ondelete="RESTRICT"), index=True
    )
    producer_event_id: Mapped[str] = mapped_column(String(200))
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime())
    received_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    # Tipo normalizado abierto (ver EventType); no confirma delito.
    type: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(10))
    review_status: Mapped[str] = mapped_column(String(20), default=ReviewStatus.PENDING.value)
    version: Mapped[int] = mapped_column(Integer, default=1)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    evidence_ref: Mapped[str | None] = mapped_column(String(255))
    model_version: Mapped[str | None] = mapped_column(String(100))
    # Diagnóstico interno del modelo (antes columnas de ``eventos``).
    source_offset_ms: Mapped[int | None] = mapped_column(Integer)
    people_count: Mapped[int | None] = mapped_column(Integer)
    signals: Mapped[list[str] | None] = mapped_column(JSON)
    weapon_confidence: Mapped[float | None] = mapped_column(Float)

    camera: Mapped[Camera] = relationship()
    business: Mapped[Business] = relationship(viewonly=True)
    producer: Mapped[Producer] = relationship()
    evidence: Mapped[Evidence | None] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class Evidence(Base):
    """Clip o imagen del evento en almacenamiento externo (MOD-EVIDENCE / EVT-EVIDENCE).

    Solo se guarda ``resource_url``: la URL HTTPS estable y canónica, nunca el
    binario, una ruta local ni una URL firmada caducable. ``available`` exige
    URL y MIME; si la subida o el registro fallan, el estado honesto es
    ``processing`` o ``unavailable`` con ``failure_code`` seguro. Una evidencia
    por evento, como expone el DTO ``Event``.
    """

    __tablename__ = "evidences"
    __table_args__ = (
        _one_of("status", EvidenceStatus),
        CheckConstraint(
            f"status <> '{EvidenceStatus.AVAILABLE.value}'"
            " OR (resource_url IS NOT NULL AND media_type IS NOT NULL)",
            name="available_has_resource",
        ),
        CheckConstraint("substr(resource_url, 1, 8) = 'https://'", name="resource_url_https"),
        CheckConstraint(
            "substr(media_type, 1, 6) IN ('video/', 'image/')", name="media_type_image_or_video"
        ),
        # Duración medida; null si es imagen o desconocida, nunca cero ficticio.
        CheckConstraint("duration_ms > 0", name="duration_positive"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("evi"))
    event_id: Mapped[str] = mapped_column(
        ID, ForeignKey("events.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(20), default=EvidenceStatus.PROCESSING.value)
    resource_url: Mapped[str | None] = mapped_column(String(2048))
    media_type: Mapped[str | None] = mapped_column(String(100))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    failure_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()

    event: Mapped[Event] = relationship(back_populates="evidence")


class Decision(Base):
    """Decisión humana de una autoridad (REV-DECIDE).

    La primera decisión válida gana: el índice único parcial admite una sola
    decisión vigente (``superseded_at`` null) por evento. Una corrección la
    marca como reemplazada sin borrarla. ``event_version`` es la versión del
    evento que produjo esta decisión.
    """

    __tablename__ = "decisions"
    __table_args__ = (
        _one_of("outcome", DecisionOutcome),
        CheckConstraint(
            f"outcome <> '{DecisionOutcome.DISMISSED.value}' OR reason IS NOT NULL",
            name="dismissal_has_reason",
        ),
        CheckConstraint("event_version >= 1", name="event_version_positive"),
        UniqueConstraint("event_id", "event_version"),
        Index(
            "uq_decisions_current_event",
            "event_id",
            unique=True,
            postgresql_where=text("superseded_at IS NULL"),
            sqlite_where=text("superseded_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("dec"))
    event_id: Mapped[str] = mapped_column(ID, ForeignKey("events.id", ondelete="CASCADE"))
    event_version: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="RESTRICT"), index=True
    )
    # Atribución en el momento de decidir; no cambia si luego cambia el nombre.
    actor_name: Mapped[str] = mapped_column(String(200))
    # Código de catálogo (pendiente de ME-68); obligatorio al descartar.
    reason: Mapped[str | None] = mapped_column(String(64))
    observation: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = _created_at()
    superseded_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class Correction(Base):
    """Corrección de una decisión (REV-CORRECT).

    Transiciones y permisos se acuerdan en ME-68; aquí solo se registra lo que
    el servicio aceptó. No borra nada: añade un movimiento y sube la versión.
    """

    __tablename__ = "corrections"
    __table_args__ = (
        _one_of("from_status", ReviewStatus),
        _one_of("to_status", ReviewStatus),
        CheckConstraint("from_status <> to_status", name="changes_status"),
        CheckConstraint("event_version >= 1", name="event_version_positive"),
        UniqueConstraint("event_id", "event_version"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("cor"))
    event_id: Mapped[str] = mapped_column(ID, ForeignKey("events.id", ondelete="CASCADE"))
    event_version: Mapped[int] = mapped_column(Integer)
    corrected_decision_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("decisions.id", ondelete="RESTRICT"), index=True
    )
    actor_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="RESTRICT"), index=True
    )
    actor_name: Mapped[str] = mapped_column(String(200))
    from_status: Mapped[str] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class EventActivity(Base):
    """Actividad respaldada por datos del evento (ActivityEntry de EVT-GET).

    Abrir el clip no se registra aquí: no es auditoría de reproducción.
    """

    __tablename__ = "event_activities"
    __table_args__ = (
        _one_of("kind", ActivityKind),
        Index("ix_event_activities_event_occurred", "event_id", "occurred_at"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("act"))
    event_id: Mapped[str] = mapped_column(ID, ForeignKey("events.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(30))
    occurred_at: Mapped[datetime] = _created_at()
    actor_id: Mapped[str | None] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="RESTRICT"), index=True
    )
    actor_name: Mapped[str | None] = mapped_column(String(200))
    observation: Mapped[str | None] = mapped_column(Text)


class EventChange(Base):
    """Registro ordenado de cambios para LIVE-SYNC.

    Se escribe en la misma transacción que el cambio; ``seq`` es el cursor.
    Solo dice qué evento cambió y a qué versión: el detalle se reconsulta con
    las operaciones autorizadas.
    """

    __tablename__ = "event_changes"
    __table_args__ = (_one_of("kind", ChangeKind),)

    seq: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    event_id: Mapped[str] = mapped_column(
        ID, ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    event_version: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[datetime] = _created_at()


# =============================================================================
# Avisos y notificaciones
# =============================================================================


class Notice(Base):
    """Aviso materializado por destinatario (NTF-LIST / NTF-GET / NTF-ACK).

    Los destinatarios iniciales se fijan al recibir el evento y no se
    recalculan: cambiar la ubicación de un negocio no reasigna eventos
    antiguos. ``acknowledged_at`` es el «Entendido» de este receptor: no
    verifica el evento ni toca la revisión. Los avisos cercanos guardan solo
    una distancia aproximada; nunca clip ni ubicación exacta.
    """

    __tablename__ = "notices"
    __table_args__ = (
        _one_of("kind", NoticeKind),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint(
            f"(kind = '{NoticeKind.NEARBY.value}' AND distance_m IS NOT NULL"
            " AND distance_m >= 0)"
            f" OR (kind <> '{NoticeKind.NEARBY.value}' AND distance_m IS NULL)",
            name="distance_only_nearby",
        ),
        # El acuse es idempotente por evento + usuario.
        UniqueConstraint("event_id", "recipient_id"),
        Index("ix_notices_recipient_kind_created", "recipient_id", "kind", "created_at"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("ntc"))
    event_id: Mapped[str] = mapped_column(ID, ForeignKey("events.id", ondelete="CASCADE"))
    recipient_id: Mapped[str] = mapped_column(ID, ForeignKey("accounts.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    # Última revisión visible para este receptor.
    revision: Mapped[int] = mapped_column(Integer, default=1)
    distance_m: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()
    acknowledged_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class NotificationIntent(Base):
    """Intención durable de aviso (patrón outbox).

    Se inserta en la misma transacción que la detección o la decisión. El
    despacho ocurre después del commit y puede reintentarse sin volver a
    decidir. Una intención por evento y revisión.
    """

    __tablename__ = "notification_intents"
    __table_args__ = (
        _one_of("status", OutboxStatus),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        UniqueConstraint("event_id", "revision"),
        Index("ix_notification_intents_status_available", "status", "available_at"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("nti"))
    event_id: Mapped[str] = mapped_column(ID, ForeignKey("events.id", ondelete="CASCADE"))
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default=OutboxStatus.PENDING.value)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = _created_at()
    last_error: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created_at()
    processed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class Delivery(Base):
    """Intento de entrega por receptor, revisión y canal (NTF-DELIVER / NTF-STATUS).

    ``accepted`` (el proveedor lo aceptó) no es ``delivered`` (recibo
    comprobado) ni lectura: la lectura vive en ``notices.acknowledged_at``.
    """

    __tablename__ = "deliveries"
    __table_args__ = (
        _one_of("channel", DeliveryChannel),
        _one_of("status", DeliveryStatus),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        UniqueConstraint("event_id", "recipient_id", "revision", "channel"),
    )

    id: Mapped[str] = mapped_column(ID, primary_key=True, default=lambda: new_id("dlv"))
    event_id: Mapped[str] = mapped_column(ID, ForeignKey("events.id", ondelete="CASCADE"))
    recipient_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default=DeliveryStatus.PENDING.value)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # Código estable, sin secretos ni respuesta cruda del proveedor.
    last_error: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class PushSubscription(Base):
    """Registro push de una instalación (NTF-SUBSCRIBE / NTF-UNSUBSCRIBE).

    ``registration`` es el objeto opaco del proveedor: secreto, nunca se
    devuelve ni se registra en logs. Una instalación pertenece a una sola
    cuenta: suscribirla con otra cuenta reemplaza la asociación.
    """

    __tablename__ = "push_subscriptions"
    __table_args__ = (
        _one_of("channel", DeliveryChannel),
        _one_of("status", SubscriptionStatus),
    )

    installation_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    account_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(20))
    registration: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default=SubscriptionStatus.ACTIVE.value)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _updated_at()


class ReviewPresence(Base):
    """Autoridad que tiene abierta la revisión de un evento (REV-PRESENCE).

    Es efímera: cada pantalla abierta renueva ``last_seen_at`` y se considera
    ausente al pasar ``review_presence_ttl_seconds`` sin señal. No decide ni
    bloquea: solo avisa a otras autoridades para no duplicar el trabajo.
    """

    __tablename__ = "review_presences"

    event_id: Mapped[str] = mapped_column(
        ID, ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    account_id: Mapped[str] = mapped_column(
        ID, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True
    )
    actor_name: Mapped[str] = mapped_column(String(200))
    started_at: Mapped[datetime] = _created_at()
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)
