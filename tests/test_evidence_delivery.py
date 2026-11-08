"""Entrega H.264 de evidencias (EVT-EVIDENCE con ``codec``).

Sin red ni base de datos: la ruta se prueba con la sesión y el actor sustituidos
y con ``visible_event`` simulado; las URLs se construyen sin llamar a Cloudinary.
"""

import logging
import socket
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cloudinary  # type: ignore[import-untyped]
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from vecindapp.api.deps import get_actor, get_db
from vecindapp.core.config import Settings
from vecindapp.enums import Role
from vecindapp.integrations.cloudinary_delivery import DeliveryRefusedError, h264_url
from vecindapp.services import events as events_service
from vecindapp.services.errors import not_found
from vecindapp.services.scope import Actor

CLOUD = "demo-cuenta"
BASE = f"https://res.cloudinary.com/{CLOUD}/video/upload"
REF = "vecindapp/evidencias/evt_20261022_103015"
ORIGINAL = f"{BASE}/v1730000000/{REF}.mp4"
H264 = f"{BASE}/vc_h264/v1730000000/{REF}.mp4"


@pytest.fixture(autouse=True)
def _sin_red(monkeypatch: pytest.MonkeyPatch) -> None:
    # Solo se permite la máquina local: el bucle de asyncio en Windows conecta un
    # par de sockets a 127.0.0.1. Cualquier salida hacia Cloudinary falla.
    local = {"127.0.0.1", "::1", "localhost"}
    connect = socket.socket.connect
    getaddrinfo = socket.getaddrinfo

    def _connect(sock: socket.socket, address: Any) -> None:
        if address[0] not in local:
            raise AssertionError(f"ninguna prueba de entrega debe usar la red: {address}")
        connect(sock, address)

    def _getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in local:
            raise AssertionError(f"ninguna prueba de entrega debe resolver nombres: {host}")
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", _connect)
    monkeypatch.setattr(socket, "getaddrinfo", _getaddrinfo)


# -----------------------------------------------------------------------------
# Construcción de la URL
# -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("resource_url", "evidence_ref", "expected"),
    [
        (f"{BASE}/v1/clip_001.mp4", "clip_001", f"{BASE}/vc_h264/v1/clip_001.mp4"),
        (ORIGINAL, REF, H264),
        (
            f"{BASE}/v2/vecindapp/evidencias/evt.2026.10.22.mp4",
            "vecindapp/evidencias/evt.2026.10.22",
            f"{BASE}/vc_h264/v2/vecindapp/evidencias/evt.2026.10.22.mp4",
        ),
        (
            f"{BASE}/v3/pruebas/clip%20con%20espacio%20%C3%B1and%C3%BA.mp4",
            "pruebas/clip con espacio ñandú",
            f"{BASE}/vc_h264/v3/pruebas/clip%20con%20espacio%20%C3%B1and%C3%BA.mp4",
        ),
        (f"{BASE}/v4/pruebas/clip.webm", "pruebas/clip", f"{BASE}/vc_h264/v4/pruebas/clip.mp4"),
        (
            f"https://RES.CLOUDINARY.COM/{CLOUD}/video/upload/v5/clip.mp4",
            "clip",
            f"{BASE}/vc_h264/v5/clip.mp4",
        ),
    ],
)
def test_builds_h264_url_for_the_same_resource(
    resource_url: str, evidence_ref: str, expected: str
) -> None:
    assert h264_url(resource_url, evidence_ref, CLOUD) == expected


@pytest.mark.parametrize(
    ("resource_url", "evidence_ref", "cloud_name"),
    [
        pytest.param(ORIGINAL, REF, None, id="sin-cuenta-configurada"),
        pytest.param(ORIGINAL, REF, "Otra Cuenta!", id="cuenta-configurada-no-valida"),
        pytest.param(ORIGINAL, REF, "vecindapp-prod", id="otra-cuenta"),
        pytest.param(ORIGINAL, None, CLOUD, id="sin-evidence-ref"),
        pytest.param(ORIGINAL, "", CLOUD, id="evidence-ref-vacio"),
        pytest.param(ORIGINAL, "vecindapp/evidencias/otro", CLOUD, id="public-id-inconsistente"),
        pytest.param(f"{BASE}/{REF}.mp4", REF, CLOUD, id="sin-version"),
        pytest.param(ORIGINAL.replace("https", "http", 1), REF, CLOUD, id="http"),
        pytest.param(f"https://example.com/{CLOUD}/video/upload/v1/c.mp4", "c", CLOUD, id="ajeno"),
        pytest.param(
            f"https://res.cloudinary.com.evil.example/{CLOUD}/video/upload/v1/c.mp4",
            "c",
            CLOUD,
            id="subdominio-enganoso",
        ),
        pytest.param(
            f"https://evil.example/res.cloudinary.com/{CLOUD}/video/upload/v1/c.mp4",
            "c",
            CLOUD,
            id="cloudinary-en-la-ruta",
        ),
        pytest.param(
            f"https://res.cloudinary.com@evil.example/{CLOUD}/video/upload/v1/c.mp4",
            "c",
            CLOUD,
            id="usuario-arroba",
        ),
        pytest.param(
            f"https://res.cloudinary.com:8443/{CLOUD}/video/upload/v1/c.mp4",
            "c",
            CLOUD,
            id="puerto",
        ),
        pytest.param(f"{BASE}/v1/c.mp4?x=1", "c", CLOUD, id="query"),
        pytest.param(f"{BASE}/v1/c.mp4#f", "c", CLOUD, id="fragmento"),
        pytest.param(
            f"https://res.cloudinary.com/{CLOUD}/image/upload/v1/c.mp4", "c", CLOUD, id="imagen"
        ),
        pytest.param(
            f"https://res.cloudinary.com/{CLOUD}/video/authenticated/v1/c.mp4",
            "c",
            CLOUD,
            id="authenticated",
        ),
        pytest.param(
            f"https://res.cloudinary.com/{CLOUD}/video/private/v1/c.mp4", "c", CLOUD, id="private"
        ),
        pytest.param(f"{BASE}/q_auto/v1/c.mp4", "c", CLOUD, id="transformacion-previa"),
        pytest.param(f"{BASE}/v1/a/../b.mp4", "a/../b", CLOUD, id="punto-punto"),
        pytest.param(
            f"{BASE}/v1/vecindapp%2F..%2Fotra%2Fclip.mp4",
            "vecindapp/../otra/clip",
            CLOUD,
            id="barra-codificada",
        ),
        pytest.param(f"{BASE}/v1/c.avi", "c", CLOUD, id="extension-no-admitida"),
        pytest.param(f"{BASE}/v1/c", "c", CLOUD, id="sin-extension"),
        pytest.param("", "c", CLOUD, id="url-vacia"),
        pytest.param("no es una url", "c", CLOUD, id="url-no-valida"),
    ],
)
def test_refuses_references_it_cannot_trust(
    resource_url: str, evidence_ref: str | None, cloud_name: str | None
) -> None:
    with pytest.raises(DeliveryRefusedError):
        h264_url(resource_url, evidence_ref, cloud_name)


def test_global_sdk_config_does_not_change_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # CLOUDINARY_URL ficticia: otra cuenta, otro dominio y firma activada como texto.
    monkeypatch.setenv(
        "CLOUDINARY_URL",
        "cloudinary://000:ficticio@otra-cuenta"
        "?secure_distribution=cdn.evil.example&private_cdn=true&sign_url=false",
    )
    cloudinary.reset_config()
    try:
        assert h264_url(ORIGINAL, REF, CLOUD) == H264
    finally:
        monkeypatch.delenv("CLOUDINARY_URL")
        cloudinary.reset_config()


def test_cloud_name_setting_is_validated(make_settings: Callable[..., Settings]) -> None:
    assert make_settings(cloudinary_cloud_name=CLOUD).cloudinary_cloud_name == CLOUD
    assert make_settings().cloudinary_cloud_name is None
    with pytest.raises(ValidationError):
        make_settings(cloudinary_cloud_name="Otra Cuenta!")


# CLOUDINARY_URL ficticia: la clave nunca es real.
FAKE_CLOUDINARY_URL = f"cloudinary://000:clave-ficticia@{CLOUD}"


@pytest.mark.parametrize(
    ("explicit", "cloudinary_url", "expected"),
    [
        pytest.param(CLOUD, None, CLOUD, id="explicita"),
        pytest.param(None, FAKE_CLOUDINARY_URL, CLOUD, id="desde-cloudinary-url"),
        pytest.param("otra-cuenta", FAKE_CLOUDINARY_URL, "otra-cuenta", id="explicita-manda"),
        pytest.param(None, None, None, id="sin-configuracion"),
        pytest.param(None, "", None, id="cloudinary-url-vacia"),
        pytest.param(None, "cloudinary://000:x@<cloud_name>", None, id="plantilla-sin-rellenar"),
        pytest.param(None, f"https://000:x@{CLOUD}", None, id="otro-esquema"),
        pytest.param(None, f"cloudinary://{CLOUD}", None, id="sin-arroba"),
        pytest.param(None, "cloudinary://000:x@Demo Cuenta", None, id="cuenta-no-valida"),
        pytest.param(None, "cloudinary://000:x@", None, id="cuenta-vacia"),
    ],
)
def test_evidence_cloud_name_resolution(
    make_settings: Callable[..., Settings],
    explicit: str | None,
    cloudinary_url: str | None,
    expected: str | None,
) -> None:
    extra = {} if cloudinary_url is None else {"CLOUDINARY_URL": cloudinary_url}
    assert make_settings(cloudinary_cloud_name=explicit, **extra).evidence_cloud_name == expected


def test_cloudinary_url_is_read_without_prefix_from_env_and_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CLOUDINARY_URL", FAKE_CLOUDINARY_URL)
    assert Settings(_env_file=None).evidence_cloud_name == CLOUD
    monkeypatch.delenv("CLOUDINARY_URL")

    env_file = tmp_path / ".env"
    env_file.write_text(f"CLOUDINARY_URL={FAKE_CLOUDINARY_URL}\n", encoding="utf-8")
    assert Settings(_env_file=env_file).evidence_cloud_name == CLOUD


def test_cloudinary_secret_is_never_exposed(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(CLOUDINARY_URL=FAKE_CLOUDINARY_URL)

    assert "clave-ficticia" not in repr(settings)
    assert "clave-ficticia" not in str(settings.model_dump())
    assert "clave-ficticia" not in settings.model_dump_json()


# -----------------------------------------------------------------------------
# Ruta GET /api/v1/events/{id}/evidence/{evidence_id}/access
# -----------------------------------------------------------------------------

ACTOR = Actor(
    account_id="usr-autoridad",
    name="Autoridad de prueba",
    role=Role.AUTHORITY,
    session_id="ses-prueba",
    institution_id="inst-prueba",
    region_ids=frozenset({"reg-prueba"}),
)
PATH = "/api/v1/events/evt-1/evidence/evi-1/access"


def _event(**evidence: Any) -> SimpleNamespace:
    values = {
        "id": "evi-1",
        "status": "available",
        "resource_url": ORIGINAL,
        "media_type": "video/mp4",
        "duration_ms": None,
    }
    values.update(evidence.pop("evidence", {}))
    return SimpleNamespace(evidence=SimpleNamespace(**values), evidence_ref=REF, **evidence)


@pytest.fixture
def delivery_app(make_settings: Callable[..., Settings]) -> Callable[..., FastAPI]:
    def _make(
        cloud_name: str | None = CLOUD,
        authenticated: bool = True,
        cloudinary_url: str | None = None,
    ) -> FastAPI:
        from vecindapp.main import create_app

        extra = {} if cloudinary_url is None else {"CLOUDINARY_URL": cloudinary_url}
        app = create_app(make_settings(cloudinary_cloud_name=cloud_name, **extra))

        def _no_db() -> Iterator[None]:
            yield None

        app.dependency_overrides[get_db] = _no_db
        if authenticated:
            app.dependency_overrides[get_actor] = lambda: ACTOR
        return app

    return _make


@pytest.fixture
def visible(monkeypatch: pytest.MonkeyPatch) -> Callable[[SimpleNamespace], list[str]]:
    def _set(event: SimpleNamespace) -> list[str]:
        calls: list[str] = []

        def _visible(_session: object, actor: Actor, event_id: str) -> SimpleNamespace:
            assert actor is ACTOR
            calls.append(event_id)
            if event_id != "evt-1":
                raise not_found()
            return event

        monkeypatch.setattr(events_service, "visible_event", _visible)
        return calls

    return _set


def test_without_codec_keeps_the_original_contract(
    delivery_app: Callable[..., FastAPI], visible: Callable[[SimpleNamespace], list[str]]
) -> None:
    calls = visible(_event())
    with TestClient(delivery_app()) as client:
        response = client.get(PATH)

    assert response.status_code == 200
    assert response.json() == {
        "evidence_id": "evi-1",
        "media_url": ORIGINAL,
        "expires_at": None,
        "media_type": "video/mp4",
        "duration_ms": None,
        "delivery": "original",
    }
    assert calls == ["evt-1"]


def test_codec_original_is_the_same_as_no_codec(
    delivery_app: Callable[..., FastAPI], visible: Callable[[SimpleNamespace], list[str]]
) -> None:
    visible(_event())
    with TestClient(delivery_app()) as client:
        assert client.get(PATH, params={"codec": "original"}).json() == client.get(PATH).json()


def test_codec_h264_returns_the_transformed_url(
    delivery_app: Callable[..., FastAPI], visible: Callable[[SimpleNamespace], list[str]]
) -> None:
    visible(_event(evidence={"resource_url": f"{BASE}/v7/{REF}.webm", "media_type": "video/webm"}))
    with TestClient(delivery_app()) as client:
        body = client.get(PATH, params={"codec": "h264"}).json()

    assert body["media_url"] == f"{BASE}/vc_h264/v7/{REF}.mp4"
    assert body["media_type"] == "video/mp4"
    assert body["delivery"] == "h264"
    assert body["evidence_id"] == "evi-1"


@pytest.mark.parametrize(
    ("cloud_name", "evidence"),
    [
        pytest.param(None, {}, id="sin-cuenta-configurada"),
        pytest.param("otra-cuenta", {}, id="otra-cuenta"),
        pytest.param(CLOUD, {"resource_url": "https://example.com/c.mp4"}, id="url-externa"),
    ],
)
def test_codec_h264_falls_back_to_original_and_says_so(
    delivery_app: Callable[..., FastAPI],
    visible: Callable[[SimpleNamespace], list[str]],
    cloud_name: str | None,
    evidence: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    event = _event(evidence=evidence)
    visible(event)
    app = delivery_app(cloud_name=cloud_name)
    # create_app reconfigura el logging con force=True y quita el manejador de caplog.
    logging.getLogger().addHandler(caplog.handler)
    try:
        with TestClient(app) as client:
            body = client.get(PATH, params={"codec": "h264"}).json()
    finally:
        logging.getLogger().removeHandler(caplog.handler)

    assert body["media_url"] == event.evidence.resource_url
    assert body["delivery"] == "original"
    assert "sin entrega H.264" in caplog.text


@pytest.mark.parametrize(
    ("cloud_name", "cloudinary_url", "delivery"),
    [
        pytest.param(None, FAKE_CLOUDINARY_URL, "h264", id="cuenta-de-cloudinary-url"),
        pytest.param(
            None, "cloudinary://000:x@otra-cuenta", "original", id="cloudinary-url-de-otra"
        ),
        pytest.param("otra-cuenta", FAKE_CLOUDINARY_URL, "original", id="explicita-de-otra-manda"),
        pytest.param(None, "cloudinary://000:x@<cloud_name>", "original", id="plantilla"),
    ],
)
def test_codec_h264_uses_the_account_of_cloudinary_url(
    delivery_app: Callable[..., FastAPI],
    visible: Callable[[SimpleNamespace], list[str]],
    cloud_name: str | None,
    cloudinary_url: str,
    delivery: str,
) -> None:
    visible(_event())
    app = delivery_app(cloud_name=cloud_name, cloudinary_url=cloudinary_url)
    with TestClient(app) as client:
        body = client.get(PATH, params={"codec": "h264"}).json()

    assert body["delivery"] == delivery
    assert body["media_url"] == (H264 if delivery == "h264" else ORIGINAL)
    assert "x@" not in str(body) and "clave-ficticia" not in str(body)


def test_codec_h264_without_evidence_ref_is_not_presented_as_h264(
    delivery_app: Callable[..., FastAPI], visible: Callable[[SimpleNamespace], list[str]]
) -> None:
    event = _event()
    event.evidence_ref = None
    visible(event)
    with TestClient(delivery_app()) as client:
        body = client.get(PATH, params={"codec": "h264"}).json()

    assert (body["media_url"], body["delivery"]) == (ORIGINAL, "original")


def test_invalid_codec_is_rejected(
    delivery_app: Callable[..., FastAPI], visible: Callable[[SimpleNamespace], list[str]]
) -> None:
    calls = visible(_event())
    with TestClient(delivery_app()) as client:
        response = client.get(PATH, params={"codec": "vp9"})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION"
    assert calls == []


@pytest.mark.parametrize(
    ("event_id", "evidence", "status", "code"),
    [
        pytest.param("evt-otro", {}, 404, "NOT_FOUND", id="evento-no-visible"),
        pytest.param("evt-1", {"id": "evi-otra"}, 404, "EVIDENCE_NOT_FOUND", id="otra-evidencia"),
        pytest.param("evt-1", {"status": "processing"}, 409, "EVIDENCE_PROCESSING", id="proceso"),
        pytest.param("evt-1", {"status": "unavailable"}, 503, "EVIDENCE_UNAVAILABLE", id="no-hay"),
    ],
)
def test_existing_errors_are_unchanged_with_h264(
    delivery_app: Callable[..., FastAPI],
    visible: Callable[[SimpleNamespace], list[str]],
    event_id: str,
    evidence: dict[str, str],
    status: int,
    code: str,
) -> None:
    visible(_event(evidence=evidence))
    with TestClient(delivery_app()) as client:
        response = client.get(
            f"/api/v1/events/{event_id}/evidence/evi-1/access", params={"codec": "h264"}
        )

    assert response.status_code == status
    assert response.json()["code"] == code


def test_authentication_is_still_required(
    delivery_app: Callable[..., FastAPI], visible: Callable[[SimpleNamespace], list[str]]
) -> None:
    calls = visible(_event())
    with TestClient(delivery_app(authenticated=False)) as client:
        response = client.get(PATH, params={"codec": "h264"})

    assert response.status_code == 401
    assert calls == []


def test_openapi_documents_the_optional_codec(delivery_app: Callable[..., FastAPI]) -> None:
    schema = delivery_app().openapi()
    operation = schema["paths"]["/api/v1/events/{event_id}/evidence/{evidence_id}/access"]["get"]
    codec = next(p for p in operation["parameters"] if p["name"] == "codec")

    assert codec["in"] == "query"
    assert codec["required"] is False
    assert codec["schema"]["enum"] == ["original", "h264"]
    assert codec["schema"]["default"] == "original"
    delivery = schema["components"]["schemas"]["EvidenceAccess"]["properties"]["delivery"]
    assert delivery["enum"] == ["original", "h264"]
