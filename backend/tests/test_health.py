from fastapi.testclient import TestClient

from quant_terminal import __version__
from quant_terminal.api.app import create_app
from quant_terminal.settings import Settings

BASE = "http://localhost"  # API:t godkänner bara kända värdnamn (#54)


def test_health_returnerar_ok_och_version(settings: Settings) -> None:
    client = TestClient(create_app(settings), base_url=BASE)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}
