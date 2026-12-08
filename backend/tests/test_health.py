from fastapi.testclient import TestClient

from app.main import app


def test_health_returns_200_ok() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_documents_its_response_schema() -> None:
    spec = TestClient(app).get("/openapi.json").json()
    ok = spec["paths"]["/health"]["get"]["responses"]["200"]
    assert ok["content"]["application/json"]["schema"]["$ref"].endswith("/HealthResponse")
