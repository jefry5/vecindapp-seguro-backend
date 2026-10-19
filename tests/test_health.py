from fastapi.testclient import TestClient


def test_health_reports_process_is_up(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_does_not_claim_unverified_dependencies(client: TestClient) -> None:
    body = client.get("/health").json()

    assert set(body) == {"status"}
