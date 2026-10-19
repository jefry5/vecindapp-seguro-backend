"""Configuración leída de variables de entorno (prefijo ``VECINDAPP_``).

Las variables están documentadas en ``.env.example``. No añadas valores
secretos por defecto: si una integración necesita credenciales, el campo debe
ser obligatorio o ``SecretStr`` y estar vacío en ``.env.example``.
"""

from enum import StrEnum
from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VECINDAPP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Environment = Environment.DEVELOPMENT
    log_level: str = "INFO"
    # Orígenes explícitos separados por comas. No se admite "*".
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Regla del piloto: radio de alertas cercanas desde el establecimiento.
    # Todavía no lo consume ningún módulo.
    nearby_alert_radius_m: int = Field(default=500, gt=0)

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("cors_allowed_origins")
    @classmethod
    def _reject_wildcard(cls, value: list[str]) -> list[str]:
        if "*" in value:
            raise ValueError("CORS requiere orígenes explícitos; '*' no está permitido")
        return value

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        level = value.upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"nivel de log no válido: {value}")
        return level

    @property
    def docs_enabled(self) -> bool:
        """OpenAPI y Swagger UI solo se publican en desarrollo."""
        return self.environment is Environment.DEVELOPMENT


@lru_cache
def get_settings() -> Settings:
    return Settings()
