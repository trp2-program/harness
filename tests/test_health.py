from starlette.testclient import TestClient

from harness.app import create_app
from harness.settings import Settings


def test_health_reports_ok_and_version(tmp_path):
    client = TestClient(create_app(Settings(registration_secret="x", state_dir=tmp_path, workdir=tmp_path)))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}
