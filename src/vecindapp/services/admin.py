"""Comandos locales de administración.

El contrato pide fixtures y comandos locales para ámbitos, invitaciones y
equipos, en lugar de un panel administrativo::

    uv run python -m vecindapp.services.admin create-institution "Comisaría Centro"
    uv run python -m vecindapp.services.admin create-region "Lima Centro"
    uv run python -m vecindapp.services.admin assign-region <business_id> <region_id>
    uv run python -m vecindapp.services.admin create-device <business_id> "NVR principal"
    uv run python -m vecindapp.services.admin assign-producer <camera_id> <producer_id>
    uv run python -m vecindapp.services.admin create-invitation <institution_id> \\
        --region <region_id> --uses 5 --days 30

Un negocio sin región no es visible para ninguna autoridad; uno sin equipo no
puede registrar cámaras; una cámara sin productor no recibe detecciones.
"""

import argparse
import secrets
from collections.abc import Callable
from datetime import timedelta
from typing import TypeVar

from sqlalchemy.orm import Session

from vecindapp.core.config import get_settings
from vecindapp.core.security import hash_secret
from vecindapp.enums import DeviceStatus
from vecindapp.integrations.db.models import (
    Business,
    Camera,
    Device,
    Institution,
    Invitation,
    Producer,
    Region,
)
from vecindapp.integrations.db.session import session_scope
from vecindapp.services.common import utcnow

T = TypeVar("T")


class CommandError(Exception):
    pass


def _require(session: Session, model: type[T], object_id: str) -> T:
    found = session.get(model, object_id)
    if found is None:
        raise CommandError(f"No existe {model.__name__} con id {object_id}.")
    return found


def create_institution(session: Session, args: argparse.Namespace) -> str:
    institution = Institution(name=args.name)
    session.add(institution)
    session.flush()
    return f"Institución creada: {institution.id}"


def create_region(session: Session, args: argparse.Namespace) -> str:
    region = Region(name=args.name)
    session.add(region)
    session.flush()
    return f"Región creada: {region.id}"


def assign_region(session: Session, args: argparse.Namespace) -> str:
    business = _require(session, Business, args.business_id)
    _require(session, Region, args.region_id)
    business.region_id = args.region_id
    return f"Negocio {business.id} asignado a la región {args.region_id}."


def create_device(session: Session, args: argparse.Namespace) -> str:
    _require(session, Business, args.business_id)
    device = Device(business_id=args.business_id, name=args.name, status=DeviceStatus.UNKNOWN.value)
    session.add(device)
    session.flush()
    return f"Equipo creado: {device.id}"


def assign_producer(session: Session, args: argparse.Namespace) -> str:
    camera = _require(session, Camera, args.camera_id)
    _require(session, Producer, args.producer_id)
    camera.producer_id = args.producer_id
    return f"Cámara {camera.id} asignada al productor {args.producer_id}."


def create_invitation(session: Session, args: argparse.Namespace) -> str:
    institution = _require(session, Institution, args.institution_id)
    regions = [_require(session, Region, region_id) for region_id in args.region]
    code = f"VCN-{secrets.token_hex(6).upper()}"
    invitation = Invitation(
        code_hash=hash_secret(code),
        institution_id=institution.id,
        scope_label=args.scope_label or institution.name,
        allowed_email=args.allowed_email.lower() if args.allowed_email else None,
        allowed_email_domain=args.allowed_domain.lower() if args.allowed_domain else None,
        usage_limit=args.uses,
        expires_at=utcnow() + timedelta(days=args.days),
    )
    invitation.regions = regions
    session.add(invitation)
    session.flush()
    # El código solo se muestra ahora: en la base queda su hash.
    return f"Invitación {invitation.id} creada. Código (no se vuelve a mostrar): {code}"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Administración local de VecindApp Seguro.")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(
        name: str, handler: Callable[[Session, argparse.Namespace], str]
    ) -> argparse.ArgumentParser:
        sub = commands.add_parser(name)
        sub.set_defaults(handler=handler)
        return sub

    add("create-institution", create_institution).add_argument("name")
    add("create-region", create_region).add_argument("name")
    sub = add("assign-region", assign_region)
    sub.add_argument("business_id")
    sub.add_argument("region_id")
    sub = add("create-device", create_device)
    sub.add_argument("business_id")
    sub.add_argument("name")
    sub = add("assign-producer", assign_producer)
    sub.add_argument("camera_id")
    sub.add_argument("producer_id")
    sub = add("create-invitation", create_invitation)
    sub.add_argument("institution_id")
    sub.add_argument("--region", action="append", required=True, help="Repetible.")
    sub.add_argument("--uses", type=int, default=1)
    sub.add_argument("--days", type=int, default=30)
    sub.add_argument("--scope-label")
    email = sub.add_mutually_exclusive_group()
    email.add_argument("--allowed-email")
    email.add_argument("--allowed-domain")
    return parser


def main() -> None:
    args = _parser().parse_args()
    try:
        with session_scope(get_settings()) as session:
            message = args.handler(session, args)
    except CommandError as exc:
        raise SystemExit(str(exc)) from exc
    print(message)


if __name__ == "__main__":
    main()
