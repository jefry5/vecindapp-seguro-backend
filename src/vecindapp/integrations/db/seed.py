"""Datos de ejemplo para desarrollo local.

El contrato pide fixtures locales para ámbitos e invitaciones en lugar de un
panel de administración. Se ejecuta después de migrar::

    uv run alembic upgrade head
    uv run python -m vecindapp.integrations.db.seed

Crea:
- Una institución y una región de prueba.
- El productor del modelo local.
- El negocio y la cámara que usa ``config_modelo.yaml`` (``business-001`` /
  ``cam-01``), para que las detecciones del worker tengan dónde enlazarse.
- Un negocio vecino a unos 180 m, dentro del radio de 500 m, para probar los
  avisos cercanos.
- Una cuenta de autoridad y una invitación para registrar más.

Es idempotente: si los datos ya existen, no toca nada. Las contraseñas y el
código de invitación se generan al azar y se muestran una sola vez; en la base
solo quedan sus hashes. Todo es ficticio (dominio ``example.test``).
"""

from __future__ import annotations

import argparse
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from vecindapp.core.security import hash_password, hash_secret
from vecindapp.enums import AccountStatus, DeviceStatus, EquipmentType, ProducerStatus, Role
from vecindapp.integrations.db.models import (
    Account,
    Business,
    Camera,
    Device,
    Institution,
    Invitation,
    Preferences,
    Producer,
    Region,
)
from vecindapp.integrations.db.session import get_session_factory

INSTITUTION_ID = "inst-demo"
REGION_ID = "reg-demo"
PRODUCER_ID = "prd-modelo-local"
# Deben coincidir con `identidad` en config_modelo.yaml.
BUSINESS_ID = "business-001"
DEVICE_ID = "dev-01"
CAMERA_ID = "cam-01"
NEIGHBOR_BUSINESS_ID = "biz-vecino-demo"

SCOPE_LABEL = "Institución de prueba"
# Coordenadas ficticias de los ejemplos del contrato; el vecino está ~180 m al norte.
ORIGIN_POINT = (-12.0551303, -77.1026218)
NEIGHBOR_POINT = (-12.0535130, -77.1026218)
INVITATION_USES = 5
INVITATION_DAYS = 30


@dataclass(frozen=True)
class Credential:
    label: str
    email: str
    password: str


def _account(
    *,
    account_id: str,
    name: str,
    email: str,
    role: Role,
    password: str,
    now: datetime,
) -> Account:
    is_authority = role is Role.AUTHORITY
    account = Account(
        id=account_id,
        name=name,
        email=email,
        phone=None,
        password_hash=hash_password(password),
        role=role.value,
        status=AccountStatus.ACTIVE.value,
        email_verified_at=None,
        institution_id=INSTITUTION_ID if is_authority else None,
        scope_label=SCOPE_LABEL if is_authority else None,
        terms_accepted_at=None if is_authority else now,
    )
    account.preferences = Preferences(hide_details=True, sound=True, vibration=True)
    return account


def _business(
    *, business_id: str, owner: Account, name: str, point: tuple[float, float], now: datetime
) -> Business:
    latitude, longitude = point
    return Business(
        id=business_id,
        owner_account_id=owner.id,
        region_id=REGION_ID,
        name=name,
        category="Bodega",
        ruc=None,
        latitude=latitude,
        longitude=longitude,
        location_verified_at=now,
        address_label=None,
        version=1,
    )


def seed(session: Session, password: str | None = None) -> tuple[list[Credential], str] | None:
    """Carga los datos y devuelve las credenciales en claro, o None si ya existían."""
    if session.get(Institution, INSTITUTION_ID) is not None:
        return None

    now = datetime.now(UTC)
    region = Region(id=REGION_ID, name="Región de prueba")
    session.add_all(
        [
            Institution(id=INSTITUTION_ID, name=SCOPE_LABEL),
            region,
            Producer(
                id=PRODUCER_ID,
                name="Modelo de detección local",
                status=ProducerStatus.ACTIVE.value,
            ),
        ]
    )
    # Se inserta por etapas: varias claves foráneas no tienen relationship() y
    # el ORM no garantizaría el orden; PostgreSQL sí las comprueba.
    session.flush()

    credentials = [
        Credential("negocio", "negocio@example.test", password or secrets.token_urlsafe(12)),
        Credential("vecino", "vecino@example.test", password or secrets.token_urlsafe(12)),
        Credential("autoridad", "autoridad@example.test", password or secrets.token_urlsafe(12)),
    ]
    owner, neighbor, authority = (
        _account(
            account_id=f"usr-{cred.label}-demo",
            name=f"{cred.label.capitalize()} Demo",
            email=cred.email,
            role=Role.AUTHORITY if cred.label == "autoridad" else Role.BUSINESS,
            password=cred.password,
            now=now,
        )
        for cred in credentials
    )
    authority.regions = [region]
    session.add_all([owner, neighbor, authority])
    session.flush()

    session.add_all(
        [
            _business(
                business_id=BUSINESS_ID,
                owner=owner,
                name="Tienda Demo",
                point=ORIGIN_POINT,
                now=now,
            ),
            _business(
                business_id=NEIGHBOR_BUSINESS_ID,
                owner=neighbor,
                name="Bodega Vecina Demo",
                point=NEIGHBOR_POINT,
                now=now,
            ),
            Device(
                id=DEVICE_ID,
                business_id=BUSINESS_ID,
                name="Equipo local Demo",
                status=DeviceStatus.UNKNOWN.value,
            ),
            Camera(
                id=CAMERA_ID,
                business_id=BUSINESS_ID,
                device_id=DEVICE_ID,
                producer_id=PRODUCER_ID,
                name="Entrada",
                equipment_type=EquipmentType.IP.value,
                channel=None,
                zone="Entrada",
            ),
        ]
    )

    invitation_code = f"VCN-{secrets.token_hex(6).upper()}"
    invitation = Invitation(
        code_hash=hash_secret(invitation_code),
        institution_id=INSTITUTION_ID,
        scope_label=SCOPE_LABEL,
        usage_limit=INVITATION_USES,
        expires_at=now + timedelta(days=INVITATION_DAYS),
    )
    invitation.regions = [region]
    session.add(invitation)

    session.commit()
    return credentials, invitation_code


def main() -> None:
    parser = argparse.ArgumentParser(description="Carga datos de ejemplo locales.")
    parser.add_argument(
        "--password",
        help="Contraseña común para las cuentas demo. Sin ella se generan al azar.",
    )
    args = parser.parse_args()

    with get_session_factory()() as session:
        result = seed(session, args.password)

    if result is None:
        print("Los datos de ejemplo ya existen; no se modificó nada.")
        return
    credentials, invitation_code = result
    print("Datos de ejemplo cargados. Guarda estas credenciales: no se vuelven a mostrar.")
    for cred in credentials:
        print(f"  {cred.label:<10} {cred.email:<24} {cred.password}")
    print(
        f"  invitación {invitation_code} ({INSTITUTION_ID} / {REGION_ID}, "
        f"{INVITATION_USES} usos, {INVITATION_DAYS} días)"
    )


if __name__ == "__main__":
    main()
