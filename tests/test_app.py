from collections.abc import Callable

from fastapi.testclient import TestClient

from vecindapp.core.config import Environment, Settings
from vecindapp.main import create_app


def test_openapi_is_published_in_development(make_settings: Callable[..., Settings]) -> None:
    app = create_app(make_settings(environment=Environment.DEVELOPMENT))

    with TestClient(app) as client:
        assert client.get("/openapi.json").status_code == 200
        assert client.get("/docs").status_code == 200


def test_openapi_is_hidden_outside_development(make_settings: Callable[..., Settings]) -> None:
    app = create_app(make_settings(environment=Environment.PRODUCTION))

    with TestClient(app) as client:
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/docs").status_code == 404


def test_cors_allows_only_configured_origins(make_settings: Callable[..., Settings]) -> None:
    app = create_app(make_settings(cors_allowed_origins=["http://localhost:5173"]))

    with TestClient(app) as client:
        allowed = client.get("/health", headers={"Origin": "http://localhost:5173"})
        other = client.get("/health", headers={"Origin": "https://evil.example"})

    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in other.headers


def test_unhandled_error_returns_generic_500(make_settings: Callable[..., Settings]) -> None:
    app = create_app(make_settings())

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("detalle interno que no debe salir")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal Server Error"}
    assert "detalle interno" not in response.text
