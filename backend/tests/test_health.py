from fastapi.testclient import TestClient

from quant_terminal import __version__
from quant_terminal.api.app import create_app


def test_health_returnerar_ok_och_version() -> None:
    client = TestClient(create_app())
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}
