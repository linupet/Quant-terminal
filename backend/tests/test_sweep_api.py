"""Svep från terminalen (#60): jobb, förlopp över WebSocket, resultat och källkod."""

import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.api.app import create_app
from quant_terminal.api.sweep_routes import SweepJob
from quant_terminal.backtest.registry import load_data
from quant_terminal.backtest.runner import RunSpec, code_hash
from quant_terminal.backtest.strategy import get_strategy
from quant_terminal.backtest.sweep import run_sweep
from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.db.session import upgrade
from quant_terminal.settings import Settings, get_settings

REPO = Path(__file__).resolve().parents[2]
BASE = "http://localhost"
ORIGIN = {"origin": "http://localhost"}


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.chdir(REPO / "backend")
    data_dir = tmp_path / "data"
    rng = np.random.default_rng(5)
    days = pd.bdate_range("2023-01-03", periods=300)
    bars = {}
    for t in ["NVDA", "AMD", "AVGO", "TXN", "SMH"]:
        closes = 100 * np.cumprod(1 + rng.normal(0.0005, 0.02, len(days)))
        bars[t] = [DailyBar(d.date(), c, c, c, c, 1e6) for d, c in zip(days, closes, strict=True)]
    lake = DataLake(data_dir / "lake")
    lake.approve(lake.write_snapshot(bars).id)
    url = f"sqlite:///{tmp_path / 'register.sqlite'}"
    upgrade(url)
    for key, value in {
        "POSTGRES_USER": "t",
        "POSTGRES_PASSWORD": "t",  # pragma: allowlist secret
        "POSTGRES_DB": "t",
        "DATA_DIR": str(data_dir),
        "QT_DATABASE_URL": url,
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    app = create_app(Settings())
    with TestClient(app, base_url=BASE) as c:
        yield c
    registry = getattr(app.state, "registry", None)
    if registry is not None:
        registry.engine.dispose()
    get_settings.cache_clear()


SWEEP = {
    "strategy": "momentum",
    "grid": {"lookback": [40, 60], "top_n": [1, 2, 3]},
    "params": {"skip": 5},
    "workers": 1,
}


def wait_done(client: TestClient, job_id: str) -> dict[str, object]:
    for _ in range(200):
        job = client.get(f"/api/sweeps/jobs/{job_id}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    pytest.fail("svepet blev inte klart")


def test_svep_ger_samma_tabell_som_kommandoraden(client: TestClient) -> None:
    r = client.post("/api/sweeps", json=SWEEP, headers=ORIGIN)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["total"] == 6
    assert job["status"] == "running"
    job = wait_done(client, job["id"])
    assert job["status"] == "done", job
    assert job["done"] == 6
    detail = client.get(f"/api/sweeps/{job['sweep_id']}").json()
    assert detail["variants"] == 6
    assert len(detail["rows"]) == 6
    assert detail["variants_tested_total"] == 6
    # Samma svep direkt, som qt bt sweep gör det.
    spec = RunSpec("momentum", {"skip": 5}, universe="us_semiconductors")
    data = load_data(spec, DataLake(Path(get_settings().lake_dir)))
    direct = run_sweep(
        "momentum",
        {"lookback": [40, 60], "top_n": [1, 2, 3], "skip": [5]},
        data,
        workers=1,
    ).table
    api_sharpe = [row["metrics"]["sharpe"] for row in detail["rows"]]
    assert api_sharpe == pytest.approx(direct["sharpe"].tolist(), rel=1e-12)
    assert [row["params"] for row in detail["rows"]] == direct["params"].tolist()
    assert client.get("/api/sweeps").json()[0]["id"] == job["sweep_id"]


def test_forlopp_over_websocket(client: TestClient) -> None:
    job = client.post("/api/sweeps", json=SWEEP, headers=ORIGIN).json()
    messages = []
    with client.websocket_connect(
        f"ws://localhost/api/ws/sweeps/{job['id']}", headers=ORIGIN
    ) as ws:
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] in ("done", "error"):
                break
    progress = [m for m in messages if m["type"] == "progress"]
    assert progress
    assert progress[-1]["done"] == 6
    assert [m["done"] for m in progress] == sorted(m["done"] for m in progress)
    assert messages[-1]["type"] == "done"
    assert messages[-1]["sweep_id"]


def test_websocket_for_okant_jobb(client: TestClient) -> None:
    with client.websocket_connect(f"ws://localhost/api/ws/sweeps/{'0' * 32}", headers=ORIGIN) as ws:
        assert ws.receive_json() == {
            "type": "error",
            "message": f"svepjobbet {'0' * 32} finns inte",
        }


@pytest.mark.parametrize(
    ("change", "status", "message"),
    [
        ({"grid": {"topn": [1]}}, 422, "okända parametrar topn"),
        (
            {"params": {"top_n": 3}, "grid": {"top_n": [1, 2]}},
            422,
            "både som fast parameter och i rutnätet",
        ),
        ({"grid": {"top_n": [0, 1]}}, 422, "mindre än minsta tillåtna"),
        ({"grid": {"top_n": []}}, 422, "inga värden"),
        ({"grid": {}}, 422, "at least 1"),
        ({"strategy": "finnsinte"}, 422, "okänd strategi"),
        ({"start": "2024-01-01", "end": "2023-01-01"}, 422, "start måste vara före"),
        (
            {
                "grid": {
                    "lookback": list(range(30, 1000)),
                    "top_n": list(range(1, 51)),
                    "skip": list(range(0, 3)),
                }
            },
            422,
            "fler än gränsen",
        ),
    ],
)
def test_felaktiga_svep(
    client: TestClient, change: dict[str, object], status: int, message: str
) -> None:
    body = {**SWEEP, **change}
    if "params" not in change:
        body["params"] = {} if "skip" in str(change.get("grid", "")) else SWEEP["params"]
    r = client.post("/api/sweeps", json=body, headers=ORIGIN)
    assert r.status_code == status, r.text
    assert message in r.text


def test_bara_ett_svep_at_gangen(client: TestClient) -> None:
    client.app.state.sweep_jobs.jobs["x" * 32] = SweepJob(
        id="x" * 32, strategy="momentum", total=10
    )  # type: ignore[attr-defined]
    r = client.post("/api/sweeps", json=SWEEP, headers=ORIGIN)
    assert r.status_code == 409
    assert "körs redan" in r.json()["detail"]


def test_okant_jobb_och_svep(client: TestClient) -> None:
    assert client.get(f"/api/sweeps/jobs/{'0' * 32}").status_code == 404
    assert client.get("/api/sweeps/jobs/inte-ett-id").status_code == 422
    assert client.get("/api/sweeps/20200101T000000Z-abcdef").status_code == 404


def test_websocket_fran_annan_sida_nekas(client: TestClient) -> None:
    from starlette.testclient import WebSocketDenialResponse  # noqa: PLC0415
    from starlette.websockets import WebSocketDisconnect  # noqa: PLC0415

    with (
        pytest.raises((WebSocketDisconnect, WebSocketDenialResponse)),
        client.websocket_connect(
            f"ws://localhost/api/ws/sweeps/{'0' * 32}", headers={"origin": "https://evil.example"}
        ),
    ):
        pass


def test_strategins_kallkod(client: TestClient) -> None:
    body = client.get("/api/backtests/strategies/momentum/source").json()
    assert "class SectorMomentum" in body["source"]
    assert body["module"] == "quant_terminal.backtest.strategies.momentum"
    assert body["path"].endswith("backtest/strategies/momentum.py")
    assert body["code_hash"] == code_hash(get_strategy("momentum"))
    assert client.get("/api/backtests/strategies/finnsinte/source").status_code == 404
    assert client.get("/api/backtests/strategies/..%2Fx/source").status_code in (404, 422)
