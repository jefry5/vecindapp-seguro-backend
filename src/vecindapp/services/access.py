"""Módulo 1 — Acceso y cuenta.

Implementa AUTH-REGISTER-BUSINESS, AUTH-INVITE, AUTH-REGISTER-AUTHORITY,
AUTH-LOGIN, AUTH-LOGOUT, AUTH-ME y AUTH-PREFS, más la validación de sesión
que usarán todas las rutas.

Fuera de alcance por depender de un proveedor de correo: el registro web con
código (AUTH-REGISTER-AUTHORITY-WEB, AUTH-VERIFY, AUTH-RESEND) y la
recuperación de contraseña (AUTH-RECOVER, AUTH-RESET).

Reglas:
- Las altas móviles crean cuentas ``active`` sin verificar el correo:
  ``email_verified_at`` queda null y no se exige para iniciar sesión.
- El rol y el ámbito los fija el servidor; la autoridad los recibe de la
  invitación, que se revalida y se consume en la misma transacción.
"""

import base64
import hashlib
import hmac
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings
from vecindapp.core.security import hash_password, hash_secret, new_token, verify_password
from vecindapp.enums import AccountStatus, Role
from vecindapp.integrations.db.models import (
    Account,
    AuthSession,
    Business,
    Invitation,
    Preferences,
)
from vecindapp.schemas.access import (
    AccountOut,
    InvitationValidateIn,
    InvitationValidation,
    LoginIn,
    LoginResult,
    MeOut,
    PreferencesData,
    PreferencesResult,
    RegisterAuthorityIn,
    RegisterBusinessIn,
    RegistrationResult,
    Scope,
)
from vecindapp.services import idempotency
from vecindapp.services.common import rowcount, utcnow
from vecindapp.services.errors import (
    ConflictError,
    FieldIssue,
    ForbiddenError,
    UnauthenticatedError,
    UnavailableError,
    ValidationFailedError,
)
from vecindapp.services.idempotency import IdempotencyScope
from vecindapp.services.scope import Actor

NextAction = Literal["configure_business", "home"]


# -----------------------------------------------------------------------------
# Piezas comunes
# -----------------------------------------------------------------------------


@lru_cache
def _dummy_hash() -> str:
    # Igualar el coste de un correo inexistente al de uno real evita que el
    # tiempo de respuesta revele qué correos tienen cuenta.
    return hash_password("vecindapp-cuenta-inexistente")


def _unauthenticated() -> UnauthenticatedError:
    return UnauthenticatedError("UNAUTHENTICATED", "Inicia sesión para continuar.")


def _default_preferences() -> Preferences:
    # Valores iniciales: discreto por privacidad, con sonido y vibración para
    # que la alerta se note. El titular los cambia con AUTH-PREFS.
    return Preferences(hide_details=True, sound=True, vibration=True)


def _check_password_policy(password: str, settings: Settings) -> None:
    if len(password) < settings.password_min_length:
        raise ValidationFailedError(
            "VALIDATION",
            f"La contraseña debe tener al menos {settings.password_min_length} caracteres.",
            [FieldIssue("password", "TOO_SHORT")],
        )


def _email_exists() -> ConflictError:
    return ConflictError("EMAIL_EXISTS", "Ya existe una cuenta con ese correo.")


def _ensure_email_free(session: Session, email: str) -> None:
    if session.scalar(select(Account.id).where(Account.email == email)) is not None:
        raise _email_exists()


def _add_account(session: Session, account: Account) -> None:
    session.add(account)
    try:
        session.flush()
    except IntegrityError as exc:
        # Dos altas simultáneas con el mismo correo: gana la primera.
        raise _email_exists() from exc


def issue_session(session: Session, settings: Settings, account_id: str, remember: bool) -> str:
    """Crea una sesión y devuelve el token en claro. Solo su hash queda guardado."""
    token = new_token()
    ttl = (
        timedelta(days=settings.session_remember_days)
        if remember
        else timedelta(hours=settings.session_ttl_hours)
    )
    session.add(
        AuthSession(
            account_id=account_id,
            token_hash=hash_secret(token),
            remember=remember,
            expires_at=utcnow() + ttl,
        )
    )
    session.flush()
    return token


def account_out(session: Session, account: Account) -> AccountOut:
    business_ids = list(
        session.scalars(
            select(Business.id)
            .where(Business.owner_account_id == account.id)
            .order_by(Business.created_at, Business.id)
        )
    )
    return AccountOut(
        id=account.id,
        name=account.name,
        email=account.email,
        role=Role(account.role),
        scope=Scope(
            business_ids=business_ids,
            institution_id=account.institution_id,
            region_ids=sorted(region.id for region in account.regions),
        ),
        email_verified_at=account.email_verified_at,
        status=AccountStatus(account.status),
        phone=account.phone,
        scope_label=account.scope_label,
    )


def _replay_registration(
    session: Session,
    settings: Settings,
    scope: IdempotencyScope | None,
    password: str,
    next_action: NextAction,
) -> RegistrationResult | None:
    """Reintento de un alta ya hecha: misma cuenta y una sesión nueva.

    El token de sesión no se guarda con la clave; se emite otro, y solo si la
    contraseña coincide con la de la cuenta creada.
    """
    if scope is None:
        return None
    previous = idempotency.lookup(session, scope)
    if previous is None:
        return None
    account = session.get(Account, previous["account_id"])
    if account is None or not verify_password(password, account.password_hash):
        raise ConflictError(
            "IDEMPOTENCY_CONFLICT", "La clave de idempotencia ya se usó con otra solicitud."
        )
    token = issue_session(session, settings, account.id, remember=False)
    return RegistrationResult(
        account=account_out(session, account), session=token, next_action=next_action
    )


# -----------------------------------------------------------------------------
# AUTH-REGISTER-BUSINESS
# -----------------------------------------------------------------------------


def register_business(
    session: Session,
    settings: Settings,
    data: RegisterBusinessIn,
    idempotency_key: str | None = None,
) -> RegistrationResult:
    """Alta móvil de negocio: cuenta activa y sesión, sin establecimiento todavía."""
    if not data.accepted_terms:
        raise ValidationFailedError(
            "TERMS_REQUIRED",
            "Debes aceptar los términos para registrarte.",
            [FieldIssue("accepted_terms", "REQUIRED")],
        )
    _check_password_policy(data.password, settings)
    scope = idempotency.scope_for(
        idempotency_key,
        actor_ref=idempotency.PUBLIC_ACTOR,
        operation="register_business",
        resource_ref=data.email,
        payload=data.model_dump(exclude={"password"}),
    )
    replayed = _replay_registration(session, settings, scope, data.password, "configure_business")
    if replayed is not None:
        return replayed

    _ensure_email_free(session, data.email)
    account = Account(
        name=data.name,
        email=data.email,
        phone=data.phone,
        password_hash=hash_password(data.password),
        role=Role.BUSINESS.value,
        status=AccountStatus.ACTIVE.value,
        email_verified_at=None,
        terms_accepted_at=utcnow(),
    )
    account.preferences = _default_preferences()
    _add_account(session, account)
    token = issue_session(session, settings, account.id, remember=False)
    if scope is not None:
        idempotency.remember(session, settings, scope, {"account_id": account.id}, status=201)
    return RegistrationResult(
        account=account_out(session, account), session=token, next_action="configure_business"
    )


# -----------------------------------------------------------------------------
# AUTH-INVITE y AUTH-REGISTER-AUTHORITY
# -----------------------------------------------------------------------------


def _secret_key(settings: Settings) -> bytes:
    secret = settings.secret_key.get_secret_value() if settings.secret_key else ""
    if not secret:
        raise UnavailableError(
            "SERVICE_UNAVAILABLE", "El registro de autoridades no está configurado."
        )
    return secret.encode("utf-8")


def _signature(settings: Settings, payload: str) -> str:
    digest = hmac.new(_secret_key(settings), payload.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _invalid_invitation() -> ValidationFailedError:
    return ValidationFailedError("INVALID_INVITATION", "La invitación no es válida.")


def _expired_invitation() -> ValidationFailedError:
    return ValidationFailedError("EXPIRED_INVITATION", "La invitación venció.")


def _sign_invitation(settings: Settings, invitation_id: str, expires_at: datetime) -> str:
    payload = f"{invitation_id}.{int(expires_at.timestamp())}"
    return f"{payload}.{_signature(settings, payload)}"


def _read_invitation_token(settings: Settings, token: str) -> str:
    """Id de la invitación si la prueba es auténtica y no ha caducado."""
    try:
        invitation_id, expires, signature = token.rsplit(".", 2)
        expires_ts = int(expires)
    except ValueError as exc:
        raise _invalid_invitation() from exc
    expected = _signature(settings, f"{invitation_id}.{expires}")
    if not hmac.compare_digest(signature, expected):
        raise _invalid_invitation()
    if expires_ts <= utcnow().timestamp():
        raise _expired_invitation()
    return invitation_id


def _check_usable(invitation: Invitation | None, now: datetime, *, on_exhausted: str) -> Invitation:
    if invitation is None or invitation.revoked_at is not None:
        raise _invalid_invitation()
    if invitation.expires_at <= now:
        raise _expired_invitation()
    if invitation.used_count >= invitation.usage_limit:
        if on_exhausted == "INVITATION_EXHAUSTED":
            raise ConflictError(
                "INVITATION_EXHAUSTED", "La invitación ya no tiene usos disponibles."
            )
        raise _invalid_invitation()
    return invitation


def _check_email_allowed(invitation: Invitation, email: str) -> None:
    allowed = invitation.allowed_email
    domain = invitation.allowed_email_domain
    if (allowed and email != allowed.lower()) or (
        domain and not email.endswith("@" + domain.lower())
    ):
        raise ValidationFailedError(
            "EMAIL_NOT_ALLOWED",
            "Ese correo no está permitido por la invitación.",
            [FieldIssue("email", "NOT_ALLOWED")],
        )


def validate_invitation(
    session: Session, settings: Settings, data: InvitationValidateIn
) -> InvitationValidation:
    """Valida el código sin consumir usos ni crear membresía; emite una prueba firmada."""
    _secret_key(settings)
    code = data.invitation_code.strip().upper()
    invitation = session.scalar(select(Invitation).where(Invitation.code_hash == hash_secret(code)))
    now = utcnow()
    invitation = _check_usable(invitation, now, on_exhausted="INVALID_INVITATION")
    expires_at = min(
        now + timedelta(minutes=settings.invitation_token_ttl_minutes), invitation.expires_at
    )
    return InvitationValidation(
        invitation_token=_sign_invitation(settings, invitation.id, expires_at)
    )


def register_authority(
    session: Session,
    settings: Settings,
    data: RegisterAuthorityIn,
    idempotency_key: str | None = None,
) -> RegistrationResult:
    """Alta móvil de autoridad: cuenta activa con el ámbito de la invitación, y sesión."""
    _check_password_policy(data.password, settings)
    invitation_id = _read_invitation_token(settings, data.invitation_token)
    scope = idempotency.scope_for(
        idempotency_key,
        actor_ref=idempotency.PUBLIC_ACTOR,
        operation="register_authority",
        resource_ref=data.email,
        payload=data.model_dump(exclude={"password", "dni"}),
    )
    replayed = _replay_registration(session, settings, scope, data.password, "home")
    if replayed is not None:
        return replayed

    now = utcnow()
    invitation = _check_usable(
        session.get(Invitation, invitation_id), now, on_exhausted="INVITATION_EXHAUSTED"
    )
    _check_email_allowed(invitation, data.email)
    _ensure_email_free(session, data.email)

    # Consumo atómico: dos altas a la vez no pueden superar usage_limit.
    consumed = rowcount(
        session.execute(
            update(Invitation)
            .where(
                Invitation.id == invitation.id,
                Invitation.used_count < Invitation.usage_limit,
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > now,
            )
            .values(used_count=Invitation.used_count + 1)
        )
    )
    if consumed != 1:
        raise ConflictError("INVITATION_EXHAUSTED", "La invitación ya no tiene usos disponibles.")

    account = Account(
        name=data.name,
        email=data.email,
        phone=data.phone,
        password_hash=hash_password(data.password),
        role=Role.AUTHORITY.value,
        status=AccountStatus.ACTIVE.value,
        email_verified_at=None,
        institution_id=invitation.institution_id,
        scope_label=invitation.scope_label,
        invitation_id=invitation.id,
    )
    account.regions = list(invitation.regions)
    account.preferences = _default_preferences()
    _add_account(session, account)
    token = issue_session(session, settings, account.id, remember=False)
    if scope is not None:
        idempotency.remember(session, settings, scope, {"account_id": account.id}, status=201)
    return RegistrationResult(
        account=account_out(session, account), session=token, next_action="home"
    )


# -----------------------------------------------------------------------------
# AUTH-LOGIN, sesión y AUTH-LOGOUT
# -----------------------------------------------------------------------------


def login(session: Session, settings: Settings, data: LoginIn) -> LoginResult:
    """Error uniforme de credenciales; no se exige ``email_verified_at``."""
    invalid = UnauthenticatedError("INVALID_CREDENTIALS", "Correo o contraseña incorrectos.")
    account = session.scalar(select(Account).where(Account.email == data.email))
    if account is None:
        verify_password(data.password, _dummy_hash())
        raise invalid
    if not verify_password(data.password, account.password_hash):
        raise invalid
    if account.status != AccountStatus.ACTIVE.value:
        raise ForbiddenError("ACCOUNT_NOT_ACTIVE", "La cuenta no está habilitada.")
    token = issue_session(session, settings, account.id, data.remember)
    return LoginResult(account=account_out(session, account), session=token)


def authenticate(session: Session, token: str | None) -> Actor:
    """Actor de una sesión vigente. Cualquier fallo es el mismo 401."""
    if not token:
        raise _unauthenticated()
    auth = session.scalar(select(AuthSession).where(AuthSession.token_hash == hash_secret(token)))
    if auth is None or auth.revoked_at is not None or auth.expires_at <= utcnow():
        raise _unauthenticated()
    account = session.get(Account, auth.account_id)
    if account is None or account.status != AccountStatus.ACTIVE.value:
        raise _unauthenticated()
    return Actor(
        account_id=account.id,
        name=account.name,
        role=Role(account.role),
        session_id=auth.id,
        institution_id=account.institution_id,
        region_ids=frozenset(region.id for region in account.regions),
    )


def logout(session: Session, actor: Actor) -> None:
    """Revoca la sesión actual. Idempotente; una sesión revocada no se reactiva."""
    session.execute(
        update(AuthSession)
        .where(AuthSession.id == actor.session_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


# -----------------------------------------------------------------------------
# AUTH-ME y AUTH-PREFS
# -----------------------------------------------------------------------------


def _own_account(session: Session, actor: Actor) -> Account:
    account = session.get(Account, actor.account_id)
    if account is None:
        raise _unauthenticated()
    if account.preferences is None:
        account.preferences = _default_preferences()
        session.flush()
    return account


def _preferences_data(account: Account) -> PreferencesData:
    prefs = account.preferences
    assert prefs is not None  # _own_account la garantiza
    return PreferencesData(
        hide_details=prefs.hide_details, sound=prefs.sound, vibration=prefs.vibration
    )


def get_me(session: Session, actor: Actor) -> MeOut:
    account = _own_account(session, actor)
    return MeOut(account=account_out(session, account), preferences=_preferences_data(account))


def update_preferences(session: Session, actor: Actor, data: PreferencesData) -> PreferencesResult:
    """Reemplaza las preferencias del titular. Los permisos del dispositivo no se tocan."""
    account = _own_account(session, actor)
    prefs = account.preferences
    assert prefs is not None
    prefs.hide_details = data.hide_details
    prefs.sound = data.sound
    prefs.vibration = data.vibration
    session.flush()
    return PreferencesResult(preferences=_preferences_data(account))
