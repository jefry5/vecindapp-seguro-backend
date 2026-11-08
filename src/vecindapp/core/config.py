"""Configuración leída de variables de entorno (prefijo ``VECINDAPP_``).

Las variables están documentadas en ``.env.example``. No añadas valores
secretos por defecto: si una integración necesita credenciales, el campo debe
ser obligatorio o ``SecretStr`` y estar vacío en ``.env.example``.
"""

import re
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# .../src/vecindapp/core/config.py -> raíz del repositorio. Ruta absoluta: con una
# relativa, arrancar desde una subcarpeta dejaba sin CORS ni base de datos.
_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# Nombre de una cuenta de Cloudinary, tal como aparece en sus URLs públicas.
CLOUD_NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}$"


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VECINDAPP_",
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Environment = Environment.DEVELOPMENT
    log_level: str = "INFO"
    # Orígenes explícitos separados por comas. No se admite "*".
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Regla del piloto: radio de alertas cercanas desde el establecimiento,
    # inclusivo y en línea recta.
    nearby_alert_radius_m: int = Field(default=500, gt=0)
    # URL de conexión a la base de datos (PostgreSQL / Supabase o SQLite para pruebas)
    database_url: SecretStr | None = Field(default=None)

    # --- Acceso ---------------------------------------------------------------
    # Firma las pruebas de invitación (AUTH-INVITE). Sin ella no se pueden
    # registrar autoridades. Genera una con: python -c "import secrets;
    # print(secrets.token_urlsafe(48))"
    secret_key: SecretStr | None = Field(default=None)
    session_ttl_hours: int = Field(default=12, gt=0)
    session_remember_days: int = Field(default=30, gt=0)
    invitation_token_ttl_minutes: int = Field(default=30, gt=0)
    idempotency_ttl_hours: int = Field(default=24, gt=0)
    password_min_length: int = Field(default=8, ge=8)

    # --- Consultas ------------------------------------------------------------
    page_size_default: int = Field(default=20, gt=0)
    page_size_max: int = Field(default=100, gt=0)

    # --- Decisiones -----------------------------------------------------------
    # Catálogo provisional de motivos de descarte, hasta que el equipo acuerde
    # el definitivo. Separados por comas.
    dismissal_reasons: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["incorrect_detection", "no_risk_observed", "duplicate", "other"]
    )

    # --- Integración con el modelo (tabla que escribe su servicio) ------------
    model_events_table: str = "eventos"
    # Productor y cámara a los que se atribuyen sus filas: `eventos` no guarda
    # cámara. Deben existir (los crea el seed) y coincidir con `identidad` en
    # config_modelo.yaml.
    model_producer_id: str = "prd-modelo-local"
    model_camera_id: str = "cam-01"
    # Igual que `fusion.atendientes_fijos` en config_modelo.yaml: el modelo
    # calcula atacantes = personas - atendientes, y `eventos` no los guarda.
    model_fixed_attendants: int = Field(default=1, ge=0)
    model_import_batch_size: int = Field(default=100, gt=0)
    # Cada cuántos segundos la API importa en segundo plano lo nuevo de la
    # tabla del modelo. 0 lo desactiva (p. ej. si se usa el comando aparte).
    model_import_interval_seconds: float = Field(default=0, ge=0)

    # --- Notificaciones push (NTF-DELIVER) -------------------------------------
    # Cada cuántos segundos se despachan las intenciones pendientes. 0 lo desactiva.
    push_dispatch_interval_seconds: float = Field(default=0, ge=0)
    push_dispatch_batch_size: int = Field(default=50, gt=0)
    push_max_attempts: int = Field(default=5, gt=0)
    # Sin señal durante este tiempo, la autoridad deja de figurar revisando el evento.
    review_presence_ttl_seconds: int = Field(default=45, gt=0)
    # Solo pruebas: mientras no exista el transmisor real, da por conectadas las cámaras que
    # transmite la app (monitoreadas y equipo en línea). Debe quedar en False fuera de pruebas.
    simulate_app_transmission: bool = False
    # Opcional: el servicio de Expo acepta envíos sin token; con él, solo los de este proyecto.
    expo_push_access_token: SecretStr | None = Field(default=None)

    # --- Evidencias (EVT-EVIDENCE) --------------------------------------------
    # Cuenta de Cloudinary cuyos clips se pueden entregar en H.264 (`codec=h264`).
    # No es secreta: aparece en las URLs públicas. Vacía, se usa la de CLOUDINARY_URL.
    cloudinary_cloud_name: str | None = Field(default=None, pattern=CLOUD_NAME_PATTERN)
    # La misma CLOUDINARY_URL (sin prefijo) con la que el modelo sube los clips, así
    # que identifica la cuenta de sus `resource_url`. De ella solo se lee la cuenta:
    # la clave nunca se usa ni se registra.
    cloudinary_url: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("CLOUDINARY_URL")
    )

    @field_validator("cors_allowed_origins", "dismissal_reasons", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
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

    @property
    def evidence_cloud_name(self) -> str | None:
        """Cuenta cuyos clips se entregan en H.264: la explícita o la de CLOUDINARY_URL.

        Nunca se deduce de la URL del clip: así una fila manipulada no elige la
        cuenta. Si CLOUDINARY_URL no tiene la forma ``cloudinary://…@cuenta``, no
        hay cuenta y el clip se entrega original.
        """
        if self.cloudinary_cloud_name:
            return self.cloudinary_cloud_name
        if self.cloudinary_url is None:
            return None
        parts = urlsplit(self.cloudinary_url.get_secret_value().strip())
        if parts.scheme != "cloudinary" or "@" not in parts.netloc:
            return None
        account = parts.netloc.rpartition("@")[2]
        return account if re.fullmatch(CLOUD_NAME_PATTERN, account) else None


@lru_cache
def get_settings() -> Settings:
    return Settings()
