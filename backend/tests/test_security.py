"""Skyddet för det lokala API:t (#54): Host, Origin och JSON, för HTTP och WebSocket."""

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocket, WebSocketDisconnect

from quant_terminal.api.app import create_app
from quant_terminal.api.security import LocalOnlyMiddleware, _hostname
from quant_terminal.settings import Settings


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings), base_url="http://localhost:8080")


JSON = {"content-type": "application/json"}
STRATEGIES = "/api/backtests/strategies"


@pytest.mark.parametrize(
    ("host", "name"),
    [
        ("localhost:8080", "localhost"),
        ("LOCALHOST", "localhost"),
        ("127.0.0.1:8000", "127.0.0.1"),
        ("[::1]:8080", "::1"),
        ("::1", "::1"),
        ("backend:8000", "backend"),
        ("evil.example:8080", "evil.example"),
    ],
)
def test_vardnamn_utan_port(host: str, name: str) -> None:
    assert _hostname(host) == name


@pytest.mark.parametrize("host", ["localhost:8080", "127.0.0.1:8080", "[::1]:8080", "backend:8000"])
def test_kanda_vardar_godkanns(client: TestClient, host: str) -> None:
    assert client.get("/health", headers={"host": host}).status_code == 200


@pytest.mark.parametrize(
    "host", ["evil.example", "evil.example:8080", "localhost.evil.example", ""]
)
def test_okand_host_nekas_dns_rebinding(client: TestClient, host: str) -> None:
    r = client.get(STRATEGIES, headers={"host": host})
    assert r.status_code == 403
    assert "otillåten Host" in r.json()["detail"]


def test_lasning_kraver_inte_origin(client: TestClient) -> None:
    # GET från en annan sida kan inte läsa svaret (ingen CORS), så det tillåts.
    r = client.get(STRATEGIES, headers={"origin": "https://evil.example"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers


def test_post_fran_terminalen_godkanns(client: TestClient) -> None:
    r = client.post(
        "/api/backtests",
        headers={**JSON, "origin": "http://localhost:8080", "sec-fetch-site": "same-origin"},
        json={"strategy": "finnsinte"},
    )
    assert r.status_code == 422  # når API:t, som svarar om strategin


def test_post_utan_origin_godkanns_for_kommandoraden(client: TestClient) -> None:
    r = client.post("/api/backtests", headers=JSON, json={"strategy": "finnsinte"})
    assert r.status_code == 422


@pytest.mark.parametrize(
    ("headers", "message"),
    [
        ({"origin": "https://evil.example"}, "inte tillåtna"),
        ({"origin": "http://localhost:3000"}, "inte tillåtna"),  # annan lokal sida
        ({"origin": "null"}, "Origin: null"),
        ({"origin": "file://"}, "inte tillåtna"),
        ({"sec-fetch-site": "cross-site"}, "annan webbplats"),
    ],
)
def test_post_fran_annan_sida_nekas(
    client: TestClient, headers: dict[str, str], message: str
) -> None:
    r = client.post("/api/backtests", headers={**JSON, **headers}, json={"strategy": "momentum"})
    assert r.status_code == 403
    assert message in r.json()["detail"]


@pytest.mark.parametrize(
    "ctype",
    ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x", ""],
)
def test_post_utan_json_nekas(client: TestClient, ctype: str) -> None:
    headers = {"content-type": ctype} if ctype else {}
    r = client.post("/api/backtests", headers=headers, content=b'{"strategy": "momentum"}')
    assert r.status_code == 415
    assert "JSON" in r.json()["detail"]


def test_json_med_teckenkodning_godkanns(client: TestClient) -> None:
    r = client.post(
        "/api/backtests",
        headers={"content-type": "application/json; charset=utf-8"},
        content=b'{"strategy": "finnsinte"}',
    )
    assert r.status_code == 422


def test_egna_vardnamn_fran_installningarna(settings: Settings) -> None:
    custom = settings.model_copy(update={"allowed_hosts": ["terminal.lan"]})
    c = TestClient(create_app(custom), base_url="http://terminal.lan")
    assert c.get("/health").status_code == 200
    assert c.get("/health", headers={"host": "localhost"}).status_code == 403


# --- WebSocket: omfattas inte av CORS och måste kontrolleras av servern ---


async def echo(ws: WebSocket) -> None:
    await ws.accept()
    await ws.send_text("hej")
    await ws.close()


WS_URL = "ws://localhost:8080/ws"


@pytest.fixture
def ws_client() -> TestClient:
    app = Starlette(routes=[WebSocketRoute("/ws", echo)])
    return TestClient(LocalOnlyMiddleware(app, ["localhost"]), base_url="http://localhost:8080")


def test_websocket_fran_terminalen(ws_client: TestClient) -> None:
    # Testklienten använder inte base_url för WebSocket, så adressen anges hela.
    with ws_client.websocket_connect(WS_URL, headers={"origin": "http://localhost:8080"}) as ws:
        assert ws.receive_text() == "hej"


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://evil.example"},
        {"origin": "null"},
        {"origin": "http://localhost:8080", "host": "evil.example"},
    ],
)
def test_websocket_fran_annan_sida_nekas(ws_client: TestClient, headers: dict[str, str]) -> None:
    with (
        pytest.raises((WebSocketDisconnect, WebSocketDenialResponse)) as exc,
        ws_client.websocket_connect(WS_URL, headers=headers),
    ):
        pass
    if isinstance(exc.value, WebSocketDisconnect):
        assert exc.value.code == 1008
