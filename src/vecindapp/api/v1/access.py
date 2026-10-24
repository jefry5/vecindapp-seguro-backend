"""Módulo 1 — Acceso y cuenta.

Fuera de alcance por depender de un proveedor de correo: registro web con
código (AUTH-REGISTER-AUTHORITY-WEB, AUTH-VERIFY, AUTH-RESEND) y recuperación
de contraseña (AUTH-RECOVER, AUTH-RESET).
"""

from fastapi import APIRouter, Response

from vecindapp.api.deps import CurrentActor, DbSession, IdempotencyKey, SettingsDep
from vecindapp.schemas.access import (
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
)
from vecindapp.services import access

router = APIRouter(tags=["acceso"])


@router.post(
    "/accounts/business",
    status_code=201,
    summary="AUTH-REGISTER-BUSINESS — Registro móvil de negocio",
)
def register_business(
    body: RegisterBusinessIn,
    db: DbSession,
    settings: SettingsDep,
    idempotency_key: IdempotencyKey = None,
) -> RegistrationResult:
    result = access.register_business(db, settings, body, idempotency_key)
    db.commit()
    return result


@router.post(
    "/invitations/validate",
    summary="AUTH-INVITE — Validar invitación institucional",
)
def validate_invitation(
    body: InvitationValidateIn, db: DbSession, settings: SettingsDep
) -> InvitationValidation:
    return access.validate_invitation(db, settings, body)


@router.post(
    "/accounts/authority",
    status_code=201,
    summary="AUTH-REGISTER-AUTHORITY — Registro móvil de autoridad",
)
def register_authority(
    body: RegisterAuthorityIn,
    db: DbSession,
    settings: SettingsDep,
    idempotency_key: IdempotencyKey = None,
) -> RegistrationResult:
    result = access.register_authority(db, settings, body, idempotency_key)
    db.commit()
    return result


@router.post("/access/sessions", summary="AUTH-LOGIN — Iniciar sesión")
def login(body: LoginIn, db: DbSession, settings: SettingsDep) -> LoginResult:
    result = access.login(db, settings, body)
    db.commit()
    return result


@router.delete(
    "/access/sessions/current",
    status_code=204,
    response_class=Response,
    summary="AUTH-LOGOUT — Cerrar la sesión actual",
)
def logout(actor: CurrentActor, db: DbSession) -> Response:
    access.logout(db, actor)
    db.commit()
    return Response(status_code=204)


@router.get("/me", summary="AUTH-ME — Cuenta y preferencias del titular")
def get_me(actor: CurrentActor, db: DbSession) -> MeOut:
    result = access.get_me(db, actor)
    db.commit()
    return result


@router.put("/me/preferences", summary="AUTH-PREFS — Reemplazar preferencias")
def update_preferences(
    body: PreferencesData, actor: CurrentActor, db: DbSession
) -> PreferencesResult:
    result = access.update_preferences(db, actor, body)
    db.commit()
    return result
