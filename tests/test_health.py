from starlette.testclient import TestClient

from harness.app import create_app


def test_health_reports_ok_and_version():
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}
