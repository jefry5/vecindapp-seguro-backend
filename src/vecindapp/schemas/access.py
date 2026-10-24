"""Módulo 1 — Acceso y cuenta (AUTH-*)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vecindapp.enums import AccountStatus, Role
from vecindapp.schemas.common import Email, InputModel, Name, Password, Phone


class Scope(BaseModel):
    business_ids: list[str]
    institution_id: str | None
    region_ids: list[str]


class AccountOut(BaseModel):
    id: str
    name: str
    email: str
    role: Role
    scope: Scope
    email_verified_at: datetime | None
    status: AccountStatus
    phone: str | None
    scope_label: str | None


class PreferencesData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hide_details: bool
    sound: bool
    vibration: bool


class RegisterBusinessIn(InputModel):
    name: Name
    email: Email
    phone: Phone
    password: Password
    accepted_terms: bool


class RegisterAuthorityIn(InputModel):
    invitation_token: str = Field(min_length=1, max_length=512)
    name: Name
    email: Email
    phone: Phone
    password: Password
    # Opcional en móvil. Se valida pero no se guarda: no hay finalidad acordada.
    dni: str | None = Field(default=None, pattern=r"^\d{8}$")


class RegistrationResult(BaseModel):
    account: AccountOut
    # Token opaco de sesión; el transporte (cabecera o cookie) lo decide la API.
    session: str
    next_action: Literal["configure_business", "home"]


class InvitationValidateIn(InputModel):
    invitation_code: str = Field(min_length=1, max_length=100)


class InvitationValidation(BaseModel):
    invitation_token: str
    status: Literal["valid"] = "valid"


class LoginIn(InputModel):
    email: Email
    password: Password
    remember: bool = False


class LoginResult(BaseModel):
    account: AccountOut
    session: str


class MeOut(BaseModel):
    account: AccountOut
    preferences: PreferencesData


class PreferencesResult(BaseModel):
    preferences: PreferencesData
