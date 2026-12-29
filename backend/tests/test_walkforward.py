"""Walk-forward-analys (#72)."""

import time
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from quant_terminal.api.sweep_routes import SweepJobs
from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import Costs, EngineConfig
from quant_terminal.backtest.metrics import metrics_from_returns
from quant_terminal.backtest.strategy import Param, Strategy, StrategyError
from quant_terminal.backtest.walkforward import (
    WalkForwardConfig,
    WalkForwardError,
    make_windows,
    run_walkforward,
)
from quant_terminal.cli import main
from quant_terminal.settings import get_settings

ORIGIN = {"origin": "http://localhost"}
NO_COSTS = EngineConfig(costs=Costs(0.0, 0.0))


def market(
    seed: int = 4, n: int = 1300, future: dict[pd.Timestamp, int] | None = None
) -> MarketData:
    """Två tillgångar med olika drift. `future` byter slumpen efter ett datum."""
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2019-01-01", periods=n)
    returns = {"A": rng.normal(0.0006, 0.015, n), "B": rng.normal(0.0002, 0.015, n)}
    if future:
        for cut, other_seed in future.items():
            mask = days > cut
            alt = np.random.default_rng(other_seed)
            for t, values in returns.items():
                values[mask] = alt.normal(-0.002 if t == "A" else 0.003, 0.03, mask.sum())
    rows = []
    for t, r in returns.items():
        closes = 100 * np.cumprod(1 + r)
        for d, c in zip(days, closes, strict=True):
            rows.append(
                {"ticker": t, "day": d.date(), "adj_open": c, "adj_high": c, "adj_low": c,
                 "adj_close": c, "adj_volume": 1.0}
            )  # fmt: skip
    return MarketData.from_frame(pd.DataFrame(rows), snapshot="t", universe="t", members=["A", "B"])


class Holder(Strategy):
    """Håller en tillgång. Med `peek` tittar den medvetet 20 dagar framåt (fusk)."""

    name = "test_holder"
    description = "test"
    params: ClassVar[tuple[Param, ...]] = (
        Param("asset", str, "A", "tillgång", choices=("A", "B")),
        Param("peek", bool, False, "titta framåt"),
        Param("broken", bool, False, "ger fel"),
    )

    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        if params["broken"]:
            msg = "trasig variant"
            raise StrategyError(msg)
        days = data.days[::21]
        if params["peek"]:
            # Fusk: välj den tillgång som går bäst de kommande 20 dagarna.
            ahead = data.close.shift(-20) / data.close - 1
            best = ahead.loc[days].idxmax(axis=1).fillna(params["asset"])
            rows = {d: {best[d]: 1.0} for d in days}
        else:
            rows = {d: {params["asset"]: 1.0} for d in days}
        return pd.DataFrame(rows).T.reindex(columns=list(data.tickers)).fillna(0.0)


HOLDER = Holder()
GRID = {"asset": ["A", "B"]}
SETTINGS = WalkForwardConfig(train_months=12, test_months=6)


def wf(
    data: MarketData, grid: Mapping[str, list[Any]] = GRID, settings: WalkForwardConfig = SETTINGS
) -> Any:
    return run_walkforward(
        "test_holder", grid, data, settings, config=NO_COSTS, benchmark=None, workers=1,
        strategy=HOLDER,
    )  # fmt: skip


# --- Fönstren ---


def test_rullande_och_vaxande_fonster() -> None:
    days = pd.bdate_range("2020-01-01", "2023-12-29")
    rolling = make_windows(days, WalkForwardConfig(train_months=24, test_months=12))
    assert [(w.train_start, w.train_end, w.test_start, w.test_end) for w in rolling] == [
        (date(2020, 1, 1), date(2021, 12, 31), date(2022, 1, 1), date(2022, 12, 31)),
        (date(2021, 1, 1), date(2022, 12, 31), date(2023, 1, 1), date(2023, 12, 29)),
    ]
    anchored = make_windows(days, WalkForwardConfig(24, 12, anchored=True))
    assert [w.train_start for w in anchored] == [date(2020, 1, 1)] * 2
    assert anchored[1].train_end == date(2022, 12, 31)


def test_kort_sista_testperiod_tas_inte_med() -> None:
    days = pd.bdate_range("2020-01-01", "2022-01-14")  # tio dagar in i sista testperioden
    windows = make_windows(days, WalkForwardConfig(train_months=12, test_months=12))
    assert len(windows) == 1
    assert windows[0].test_end == date(2021, 12, 31)


def test_for_kort_period_ger_fel() -> None:
    with pytest.raises(WalkForwardError, match="för kort"):
        make_windows(pd.bdate_range("2020-01-01", periods=200), SETTINGS.__class__(36, 12))
    with pytest.raises(WalkForwardError, match="minst en månad"):
        WalkForwardConfig(train_months=0)
    with pytest.raises(WalkForwardError, match="select_by"):
        WalkForwardConfig(select_by="turnover_per_year")


# --- Ingen läcka från framtiden ---


def test_testperioden_paverkar_inte_valet() -> None:
    base = market()
    result = wf(base, {"asset": ["A", "B"], "peek": [False, True]})
    for window in result.windows:
        cut = pd.Timestamp(window.window.train_end)
        # Allt efter träningsperioden byts mot en helt annan framtid.
        other = wf(market(future={cut: 99}), {"asset": ["A", "B"], "peek": [False, True]})
        assert other.windows[window.window.index].params == window.params
        assert other.windows[window.window.index].train == window.train


def test_kurvan_bestar_bara_av_testdagar() -> None:
    result = wf(market())
    returns = result.returns
    assert returns.index.is_monotonic_increasing
    assert not returns.index.has_duplicates
    for w in result.windows:
        days = returns.index[returns["window"] == w.window.index]
        assert days.min() >= pd.Timestamp(w.window.test_start)
        assert days.max() <= pd.Timestamp(w.window.test_end)
        assert days.min() > pd.Timestamp(w.window.train_end)
        assert w.test_days == len(days)
    assert len(result.windows) == 8  # 12 + 8 * 6 månader av ungefär fem år


def test_nyckeltal_och_effektivitet() -> None:
    result = wf(market())
    expected = metrics_from_returns(result.returns["returns"])
    assert result.metrics.sharpe == pytest.approx(expected.sharpe)
    assert result.metrics.total_return == pytest.approx(expected.total_return)
    train = [w.train["sharpe"] for w in result.windows]
    assert result.train_sharpe_mean == pytest.approx(np.mean(train))
    if result.efficiency is not None:
        assert result.efficiency == pytest.approx(result.metrics.sharpe / np.mean(train))
    # Varje val är den variant som hade högst Sharpe i träningen.
    assert all(w.params["asset"] in ("A", "B") for w in result.windows)


def test_samma_korning_ger_samma_resultat() -> None:
    first, second = wf(market()), wf(market())
    assert first.returns.equals(second.returns)
    assert [w.params for w in first.windows] == [w.params for w in second.windows]


def test_fonster_utan_giltig_variant() -> None:
    with pytest.raises(WalkForwardError, match="ingen variant gav"):
        wf(market(), {"broken": [True]})


def test_ett_svep_och_en_walk_forward_samtidigt() -> None:
    jobs = SweepJobs()
    jobs.start("momentum", 6)
    with pytest.raises(HTTPException) as exc:
        jobs.start("momentum", 10, kind="walkforward")
    assert exc.value.status_code == 409
    assert "ett svep körs redan" in str(exc.value.detail)


# --- Kommandorad och API ---

CLI = ["bt", "wf", "run", "momentum", "--grid", "lookback=30,50", "--param", "skip=5",
       "--param", "top_n=2", "--train-months", "6", "--test-months", "3",
       "--workers", "1"]  # fmt: skip


def test_kommandoraden(client: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(CLI) == 0
    out = capsys.readouterr().out
    assert "Utanför urvalet" in out
    assert "Effektivitet" in out
    wf_id = client.get("/api/walkforwards").json()[0]["id"]
    assert main(["bt", "wf", "list"]) == 0
    assert wf_id in capsys.readouterr().out
    assert main(["bt", "wf", "show", wf_id]) == 0
    assert "lookback=" in capsys.readouterr().out
    assert main(["bt", "wf", "reproduce", wf_id]) == 0
    assert "Identisk" in capsys.readouterr().out
    # Varianterna räknas i registret, som för svep.
    body = client.post(
        "/api/backtests", json={"strategy": "momentum", "params": {"skip": 5, "top_n": 2}}
    ).json()
    assert body["significance"]["trials"] == 3  # två från walk-forward och standardvarianten


def wait_done(client: TestClient, job_id: str) -> dict[str, Any]:
    for _ in range(400):
        job = client.get(f"/api/walkforwards/jobs/{job_id}").json()
        if job["status"] != "running":
            return dict(job)
        time.sleep(0.05)
    pytest.fail("walk-forward blev inte klar")


BODY = {"strategy": "momentum", "grid": {"lookback": [30, 50]}, "params": {"skip": 5, "top_n": 2},
        "train_months": 6, "test_months": 3, "workers": 1}  # fmt: skip


def test_via_api(client: TestClient) -> None:
    r = client.post("/api/walkforwards", json=BODY, headers=ORIGIN)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["total"] == job["total"] // 3 * 3  # (2 varianter + 1 test) per fönster
    job = wait_done(client, job["id"])
    assert job["status"] == "done", job
    assert job["done"] == job["total"]
    detail = client.get(f"/api/walkforwards/{job['walkforward_id']}").json()
    assert detail["windows"] == len(detail["window_results"]) >= 2
    windows = detail["window_results"]
    assert all(w["test_start"] > w["train_end"] for w in windows)
    assert {p["window"] for p in detail["equity"]} == {w["index"] for w in windows}
    equity = detail["equity"]
    total = equity[-1]["equity"] - 1
    assert total == pytest.approx(detail["metrics"]["total_return"])
    assert detail["benchmark_equity"]
    summary = client.get("/api/walkforwards?strategy=momentum").json()[0]
    assert summary["id"] == detail["id"]


def test_forlopp_over_websocket(client: TestClient) -> None:
    job = client.post("/api/walkforwards", json=BODY, headers=ORIGIN).json()
    messages = []
    with client.websocket_connect(
        f"ws://localhost/api/ws/walkforwards/{job['id']}", headers=ORIGIN
    ) as ws:
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] in ("done", "error"):
                break
    assert messages[-1]["type"] == "done", messages[-1]
    assert messages[-1]["walkforward_id"]
    progress = [m for m in messages if m["type"] == "progress"]
    assert progress[-1]["done"] == job["total"]
    assert "walkforward_id" in progress[-1]
    # Ett svepjobbs id fungerar inte som walk-forward och tvärtom.
    with client.websocket_connect(
        f"ws://localhost/api/ws/sweeps/{job['id']}", headers=ORIGIN
    ) as ws:
        assert ws.receive_json()["type"] == "error"


def test_fel_i_api(client: TestClient) -> None:
    short = client.post("/api/walkforwards", json={**BODY, "train_months": 60}, headers=ORIGIN)
    assert short.status_code == 422
    assert "för kort" in short.json()["detail"]
    bad = client.post("/api/walkforwards", json={**BODY, "select_by": "volym"}, headers=ORIGIN)
    assert bad.status_code == 422
    assert client.get(f"/api/walkforwards/jobs/{'0' * 32}").status_code == 404
    assert client.get("/api/walkforwards/20260101T000000Z-000000").status_code == 404


def test_slutar_fore_testperioden(
    env: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    path = tmp_path / "validation.toml"
    path.write_text("[holdout]\nstart = 2024-01-01\n")
    monkeypatch.setenv("VALIDATION_FILE", str(path))
    get_settings.cache_clear()
    assert main(CLI) == 0
    wf_id = client.get("/api/walkforwards").json()[0]["id"]
    detail = client.get(f"/api/walkforwards/{wf_id}").json()
    assert detail["end"] == "2023-12-31"
    assert detail["equity"][-1]["day"] < "2024-01-01"
