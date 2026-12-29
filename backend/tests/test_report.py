"""Resultatrapporten (#69): månader, drawdowns, bidrag, positioner och affärer."""

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import BacktestResult, Costs, EngineConfig, run_backtest
from quant_terminal.backtest.metrics import benchmark_returns
from quant_terminal.backtest.report import (
    build_report,
    carino_factors,
    daily_contributions,
    drawdown_periods,
    period_returns,
)
from quant_terminal.cli import main

RATE = Costs(1.0, 5.0).rate
MOMENTUM = {"strategy": "momentum", "params": {"lookback": 60, "skip": 5, "top_n": 2}}


def market(n: int = 600, seed: int = 3) -> MarketData:
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2023-01-02", periods=n)
    rows = []
    for t, drift in {"A": 0.001, "B": -0.0002, "C": 0.0005, "SMH": 0.0004}.items():
        closes = 50 * np.cumprod(1 + rng.normal(drift, 0.02, n))
        for d, c in zip(days, closes, strict=True):
            rows.append(
                {"ticker": t, "day": d.date(), "adj_open": c, "adj_high": c, "adj_low": c,
                 "adj_close": c, "adj_volume": 1.0}
            )  # fmt: skip
    return MarketData.from_frame(
        pd.DataFrame(rows),
        snapshot="test",
        universe="test",
        members=["A", "B", "C"],
        benchmarks=["SMH"],
    )


def run(data: MarketData) -> BacktestResult:
    """Ombalansering var 20:e dag mellan olika innehav, med kostnader."""
    rows = {}
    for k, i in enumerate(range(0, len(data.days) - 5, 20)):
        rows[data.days[i]] = (
            {"A": 0.5, "B": 0.5} if k % 3 == 0 else {"A": 0.3, "C": 0.6} if k % 3 == 1 else {}
        )
    target = pd.DataFrame(rows).T.reindex(columns=data.tickers).fillna(0.0)
    return run_backtest(data, target, EngineConfig(costs=Costs(1.0, 5.0)))


def artifacts(result: BacktestResult) -> dict[str, pd.DataFrame]:
    returns = pd.DataFrame(
        {"returns": result.returns, "gross_returns": result.gross_returns,
         "equity": result.equity, "turnover": result.turnover, "costs": result.costs}
    )  # fmt: skip
    return {"returns": returns, "weights": result.weights, "trades": result.trades}


@pytest.fixture
def data() -> MarketData:
    return market()


@pytest.fixture
def result(data: MarketData) -> BacktestResult:
    return run(data)


def test_manaderna_lankade_ger_total_avkastning(data: MarketData, result: BacktestResult) -> None:
    bench = benchmark_returns(data, "SMH", result.returns.index)
    report = build_report(artifacts(result), cost_rate=RATE, close=data.close, benchmark=bench)
    months = np.prod([1 + p.strategy for p in report.monthly]) - 1
    years = np.prod([1 + p.strategy for p in report.yearly]) - 1
    assert months == pytest.approx(result.total_return, abs=1e-12)
    assert years == pytest.approx(result.total_return, abs=1e-12)
    assert report.net_return == pytest.approx(result.total_return, abs=1e-12)
    assert sum(p.days for p in report.monthly) == len(result.returns)
    # Referensen för hela perioden är SMH:s avkastning från körningens första stängning.
    smh = data.close["SMH"]
    expected = smh.iloc[-1] / smh.loc[result.returns.index[0]] - 1
    assert np.prod([1 + p.benchmark for p in report.yearly]) - 1 == pytest.approx(expected)


def test_bidragen_summerar_till_bruttoavkastningen(
    data: MarketData, result: BacktestResult
) -> None:
    daily = daily_contributions(result.weights, data.close)
    # Varje dag: bidragen summerar till dagens bruttoavkastning.
    assert np.abs(daily.sum(axis=1) - result.gross_returns).max() < 1e-12
    report = build_report(artifacts(result), cost_rate=RATE, close=data.close)
    gross_total = float(np.prod(1 + result.gross_returns) - 1)
    # Länkade bidrag summerar exakt till den sammansatta bruttoavkastningen.
    assert sum(c.contribution for c in report.contributions) == pytest.approx(gross_total, 1e-12)
    assert report.gross_return == pytest.approx(gross_total)
    assert report.cost_drag == pytest.approx(gross_total - result.total_return)
    assert {c.ticker for c in report.contributions} == {"A", "B", "C"}  # SMH hölls aldrig
    # Positionernas bidrag summerar också till bruttoavkastningen.
    assert sum(p.contribution for p in report.positions) == pytest.approx(gross_total, 1e-12)
    assert not [n for n in report.notes if "avviker" in n]


def test_carino_utan_avkastning() -> None:
    factors = carino_factors(pd.Series([0.0, 0.0, 0.0]))
    assert factors.tolist() == [1.0, 1.0, 1.0]


def test_drawdownperioder() -> None:
    days = pd.bdate_range("2026-01-05", periods=9)
    r = pd.Series([0.1, -0.1, -0.1, 0.25, 0.0, -0.05, 0.02, 0.0, 0.0], index=days)
    # Kapital: 1,1  0,99  0,891  1,11375  1,11375  1,058  1,079  1,079  1,079
    periods = drawdown_periods(r)
    assert len(periods) == 2
    first, second = periods
    assert first.depth == pytest.approx(0.891 / 1.1 - 1)
    assert (first.peak, first.trough, first.recovery) == (
        str(days[0].date()),
        str(days[2].date()),
        str(days[3].date()),
    )
    assert (first.days_to_trough, first.days_to_recovery, first.days) == (2, 1, 3)
    assert second.recovery is None  # inte tillbaka på toppen vid slutet
    assert second.peak == str(days[4].date())
    assert second.days == 4


def test_drawdown_fran_forsta_dagen() -> None:
    days = pd.bdate_range("2026-01-05", periods=3)
    periods = drawdown_periods(pd.Series([-0.1, 0.2, 0.0], index=days))
    assert periods[0].peak == str(days[0].date())
    assert periods[0].depth == pytest.approx(-0.1)


def test_positioner_och_affarer(data: MarketData, result: BacktestResult) -> None:
    report = build_report(artifacts(result), cost_rate=RATE, close=data.close)
    a = [p for p in report.positions if p.ticker == "A"]
    assert a, "A hölls"
    first = a[0]
    assert first.side == "lång"
    assert first.entry == str(result.returns.index[0].date())
    assert first.exit is not None
    entry, exit_ = pd.Timestamp(first.entry), pd.Timestamp(first.exit)
    assert first.price_return == pytest.approx(
        data.close.loc[exit_, "A"] / data.close.loc[entry, "A"] - 1
    )
    assert len(report.trades) == len(result.trades)
    assert sum(t.cost for t in report.trades) == pytest.approx(float(result.costs.sum()))
    assert sum(r.turnover for r in report.rebalances) == pytest.approx(float(result.turnover.sum()))
    assert all(t.price is not None for t in report.trades)


def test_period_utan_referens() -> None:
    days = pd.bdate_range("2026-01-29", periods=3)  # två dagar i januari, en i februari
    monthly, yearly = period_returns(pd.Series([0.01, 0.02, -0.01], index=days))
    assert [(p.month, p.days) for p in monthly] == [(1, 2), (2, 1)]
    assert monthly[0].strategy == pytest.approx(1.01 * 1.02 - 1)
    assert monthly[0].benchmark is None
    assert yearly[0].month is None


def test_rapport_utan_marknadsdata(result: BacktestResult) -> None:
    report = build_report(artifacts(result), cost_rate=RATE)
    assert report.contributions == []
    assert any("marknadsdatan" in n for n in report.notes)
    assert any("ingen referens" in n for n in report.notes)
    assert report.positions  # positionerna kommer ur vikterna
    assert all(p.price_return is None for p in report.positions)
    rolling = report.rolling
    assert rolling[0].sharpe_6m is None  # fönstret är inte fullt
    assert rolling[-1].sharpe_6m is not None
    assert rolling[-1].beta_6m is None
    json.dumps(report.to_dict())  # går att skicka som JSON


def test_rullande_beta_mot_sig_sjalv(data: MarketData, result: BacktestResult) -> None:
    report = build_report(
        artifacts(result), cost_rate=RATE, close=data.close, benchmark=result.returns.rename("X")
    )
    beta = report.rolling[-1].beta_12m
    assert beta is not None
    assert beta == pytest.approx(1.0)
    vol = report.rolling[-1].volatility_12m
    assert vol is not None
    assert vol == pytest.approx(result.returns.iloc[-252:].std() * math.sqrt(252))


# --- API och kommandorad ---


def test_rapport_via_api(client: TestClient) -> None:
    run_id = client.post("/api/backtests", json=MOMENTUM).json()["id"]
    before = len(client.get("/api/backtests").json())
    r = client.get(f"/api/backtests/{run_id}/report")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["benchmark"] == "SMH"
    assert body["monthly"]
    assert body["yearly"]
    assert body["rolling"]
    assert body["contributions"]
    total = np.prod([1 + p["strategy"] for p in body["yearly"]]) - 1
    detail = client.get(f"/api/backtests/{run_id}").json()
    assert total == pytest.approx(detail["total_return"])
    assert len(client.get("/api/backtests").json()) == before  # ingenting kördes om


def test_rapport_for_okand_korning(client: TestClient) -> None:
    r = client.get("/api/backtests/20260101T000000Z-000000/report")
    assert r.status_code == 404
    assert client.get("/api/backtests/inte-ett-id/report").status_code == 422


def test_rapport_nar_versionen_ar_borta(
    client: TestClient,
    env: dict[str, str],
) -> None:
    run_id = client.post("/api/backtests", json=MOMENTUM).json()["id"]
    lake = Path(env["DATA_DIR"]) / "lake"
    for path in sorted(lake.rglob("*"), reverse=True):  # datasjön försvinner
        path.unlink() if path.is_file() else path.rmdir()
    body = client.get(f"/api/backtests/{run_id}/report").json()
    assert body["contributions"] == []
    assert body["monthly"]
    assert any("marknadsdatan" in n for n in body["notes"])


def test_rapport_i_cli(
    client: TestClient,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_id = client.post("/api/backtests", json=MOMENTUM).json()["id"]
    capsys.readouterr()
    assert main(["bt", "report", run_id]) == 0
    out = capsys.readouterr().out
    assert "Avkastning per månad" in out
    assert "Djupaste drawdowns" in out
    assert "Störst bidrag" in out
    assert main(["bt", "report", run_id, "--json"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["yearly"]
