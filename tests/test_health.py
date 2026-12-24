from fastapi.testclient import TestClient

from app import main


def test_health_returns_ok_without_auth_headers():
    # No `with` block: the lifespan (Postgres, model, MCP) is not started.
    resp = TestClient(main.app).get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
