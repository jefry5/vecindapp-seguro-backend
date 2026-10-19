from collections.abc import Callable

import pytest
from pydantic import ValidationError

from vecindapp.core.config import Settings


def test_cors_origins_are_read_as_comma_separated_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "VECINDAPP_CORS_ALLOWED_ORIGINS", "http://localhost:5173, http://localhost:8081"
    )

    settings = Settings(_env_file=None)

    assert settings.cors_allowed_origins == ["http://localhost:5173", "http://localhost:8081"]


def test_cors_wildcard_is_rejected(make_settings: Callable[..., Settings]) -> None:
    with pytest.raises(ValidationError):
        make_settings(cors_allowed_origins=["*"])


def test_nearby_alert_radius_defaults_to_500_m(make_settings: Callable[..., Settings]) -> None:
    assert make_settings().nearby_alert_radius_m == 500


def test_nearby_alert_radius_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VECINDAPP_NEARBY_ALERT_RADIUS_M", "750")

    assert Settings(_env_file=None).nearby_alert_radius_m == 750


def test_nearby_alert_radius_must_be_positive(make_settings: Callable[..., Settings]) -> None:
    with pytest.raises(ValidationError):
        make_settings(nearby_alert_radius_m=0)
