from fastapi.testclient import TestClient

from quant_terminal import __version__
from quant_terminal.api.app import create_app
from quant_terminal.settings import Settings


def test_health_returnerar_ok_och_version(settings: Settings) -> None:
    client = TestClient(create_app(settings))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}
