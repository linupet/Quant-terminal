"""NautilusTrader som andra motor (#73). Hoppas över om paketet saknas."""

from datetime import date

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.backtest import nautilus_engine
from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import BacktestError, Costs, EngineConfig, run_backtest
from quant_terminal.backtest.service import build_spec
from quant_terminal.backtest.strategy import StrategyError
from quant_terminal.cli import main

needs_nautilus = pytest.mark.skipif(
    not nautilus_engine.available(), reason="NautilusTrader är inte installerat"
)
NO_COSTS = EngineConfig(costs=Costs(0.0, 0.0))
MOMENTUM = {"strategy": "momentum", "params": {"lookback": 60, "skip": 5, "top_n": 2}}


def market(n: int = 400, seed: int = 1, prices: dict[str, list[float]] | None = None) -> MarketData:
    rng = np.random.default_rng(seed)
    if prices:
        n = len(next(iter(prices.values())))
    days = pd.bdate_range("2021-01-04", periods=n)
    closes = prices or {
        t: list(30 * np.cumprod(1 + rng.normal(0.0005, 0.02, n))) for t in ("A", "B", "C", "D")
    }
    rows = [
        {"ticker": t, "day": d.date(), "adj_open": c, "adj_high": c, "adj_low": c,
         "adj_close": c, "adj_volume": 1.0}
        for t, values in closes.items()
        for d, c in zip(days, values, strict=True)
        if np.isfinite(c)
    ]  # fmt: skip
    return MarketData.from_frame(
        pd.DataFrame(rows), snapshot="t", universe="t", members=list(closes)
    )


def rotation(data: MarketData, short: bool = False) -> pd.DataFrame:
    """Byter par var 21:a dag. Med `short` blankas det andra benet."""
    rows = {}
    pairs = [("A", "B"), ("C", "D"), ("A", "C"), ("B", "D")]
    for k, i in enumerate(range(0, len(data.days) - 5, 21)):
        a, b = pairs[k % 4]
        rows[data.days[i]] = {a: 0.5, b: -0.5 if short else 0.5}
    return pd.DataFrame(rows).T.reindex(columns=data.tickers).fillna(0.0)


@needs_nautilus
@pytest.mark.parametrize("config", [NO_COSTS, EngineConfig()], ids=["utan_kostnad", "med_kostnad"])
def test_samma_kurva_i_bada_motorerna(config: EngineConfig) -> None:
    data = market()
    target = rotation(data)
    vec = run_backtest(data, target, config)
    naut = nautilus_engine.run_nautilus(data, target, config)
    assert naut.returns.index.equals(vec.returns.index)
    assert np.corrcoef(vec.returns, naut.returns)[0, 1] > 0.99999
    assert float(np.abs(vec.equity - naut.equity).max()) < 1e-3
    assert naut.costs.sum() == pytest.approx(vec.costs.sum(), rel=0.01, abs=1e-12)
    assert naut.turnover.sum() == pytest.approx(vec.turnover.sum(), rel=0.01)
    assert len(naut.trades) == len(vec.trades)
    assert list(naut.trades.columns) == list(vec.trades.columns)


@needs_nautilus
def test_hela_aktier_och_kassan() -> None:
    data = market(prices={"A": [1000.0, 1000.0, 1010.0, 1020.0], "B": [10.0, 10.0, 10.1, 10.2]})
    target = pd.DataFrame({"A": [0.5], "B": [0.5]}, index=data.days[:1])
    result = nautilus_engine.run_nautilus(data, target, NO_COSTS, capital=10_500.0)
    # Hälften (5 250 USD) räcker till 5 hela aktier i A, och knappt 525 i B.
    first = result.weights.iloc[0]
    shares_a = first["A"] * 10_500 / 1000
    shares_b = first["B"] * 10_500 / 10
    assert shares_a == pytest.approx(5)
    assert shares_b == pytest.approx(round(shares_b))
    assert 520 <= round(shares_b) <= 525
    assert any("mindre investerat" in w for w in result.warnings)


@needs_nautilus
def test_blankning_pa_marginalkonto() -> None:
    data = market()
    config = EngineConfig(allow_short=True)
    target = rotation(data, short=True)
    vec = run_backtest(data, target, config)
    naut = nautilus_engine.run_nautilus(data, target, config)
    assert (naut.weights < 0).any().any()
    assert np.corrcoef(vec.returns, naut.returns)[0, 1] > 0.9999


@needs_nautilus
def test_fordrojning_och_start_som_i_den_vektoriserade() -> None:
    data = market()
    target = rotation(data)
    config = EngineConfig(delay_days=3)
    start = date(2021, 3, 1)
    vec = run_backtest(data, target, config, start=start)
    naut = nautilus_engine.run_nautilus(data, target, config, start=start)
    assert naut.returns.index[0] == vec.returns.index[0]
    assert naut.trades["day"].iloc[0] == vec.trades["day"].iloc[0]


@needs_nautilus
def test_innehav_utan_pris_ar_fel() -> None:
    data = market(prices={"A": [10.0, 10.0, np.nan, 11.0], "B": [5.0, 5.0, 5.0, 5.0]})
    target = pd.DataFrame({"A": [1.0]}, index=data.days[:1])
    with pytest.raises(BacktestError, match="saknar pris"):
        run_backtest(data, target, NO_COSTS)
    with pytest.raises(BacktestError, match="saknar pris"):
        nautilus_engine.run_nautilus(data, target, NO_COSTS)


def test_utan_nautilus_ges_ett_begripligt_fel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nautilus_engine, "available", lambda: False)
    data = market()
    with pytest.raises(nautilus_engine.NautilusUnavailableError, match="uv sync --extra"):
        nautilus_engine.run_nautilus(data, rotation(data))


def test_startkapital_bara_for_nautilus() -> None:
    with pytest.raises(StrategyError, match="bara NautilusTrader"):
        build_spec("momentum", {}, capital=10_000)
    with pytest.raises(StrategyError, match="okänd motor"):
        build_spec("momentum", {}, engine="snabb")
    assert build_spec("momentum", {}, engine="nautilus").capital == 1_000_000


# --- Register, kommandorad och API ---


@needs_nautilus
def test_korning_i_nautilus_sparas_och_aterskapas(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    base = ["bt", "run", "momentum", "--param", "lookback=60", "--param", "skip=5"]
    assert main([*base, "--engine", "nautilus", "--capital", "250000"]) == 0
    out = capsys.readouterr().out
    assert "i NautilusTrader, hela aktier, startkapital 250 000 USD" in out
    run = client.get("/api/backtests").json()[0]
    detail = client.get(f"/api/backtests/{run['id']}").json()
    assert detail["engine"] == "nautilus"
    assert detail["capital"] == 250_000
    assert main(["bt", "reproduce", run["id"]]) == 0
    assert "identisk" in capsys.readouterr().out.lower()
    assert main(["bt", "show", run["id"]]) == 0
    assert "Motor:      NautilusTrader" in capsys.readouterr().out


@needs_nautilus
def test_nautilus_via_api(client: TestClient) -> None:
    vec = client.post("/api/backtests", json=MOMENTUM).json()
    naut = client.post("/api/backtests", json={**MOMENTUM, "engine": "nautilus"}).json()
    assert vec["engine"] == "vectorized"
    assert vec["capital"] is None
    assert naut["engine"] == "nautilus"
    assert naut["capital"] == 1_000_000
    assert naut["total_return"] == pytest.approx(vec["total_return"], abs=0.01)
    assert naut["engine_hash"] != vec["engine_hash"]


def test_fel_motor_i_api(client: TestClient) -> None:
    r = client.post("/api/backtests", json={**MOMENTUM, "engine": "snabb"})
    assert r.status_code == 422
    r = client.post("/api/backtests", json={**MOMENTUM, "capital": 5000})
    assert r.status_code == 422
    assert "bara NautilusTrader" in r.json()["detail"]
