import time
from datetime import date

import numpy as np
import pandas as pd
import pytest

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import BacktestError, Costs, EngineConfig, run_backtest

NO_COSTS = EngineConfig(costs=Costs(0.0, 0.0))


def market(prices: dict[str, list[float]]) -> MarketData:
    """Marknadsdata från stängningskurser. NaN betyder att tickern inte handlades."""
    n = len(next(iter(prices.values())))
    index = pd.bdate_range("2026-01-05", periods=n)
    rows = []
    for ticker, closes in prices.items():
        for d, c in zip(index, closes, strict=True):
            if np.isnan(c):
                continue
            rows.append(
                {
                    "ticker": ticker,
                    "day": d.date(),
                    "adj_open": c,
                    "adj_high": c,
                    "adj_low": c,
                    "adj_close": c,
                    "adj_volume": 1.0,
                }
            )
    return MarketData.from_frame(
        pd.DataFrame(rows), snapshot="test", universe="test", members=list(prices)
    )


def target(data: MarketData, rows: dict[int, dict[str, float]]) -> pd.DataFrame:
    """Målvikter per dagindex."""
    return (
        pd.DataFrame({data.days[i]: pd.Series(w) for i, w in rows.items()})
        .T.reindex(columns=data.tickers)
        .fillna(0.0)
    )


# --- Grundfall ---


def test_hela_portfoljen_i_en_tillgang_ger_tillgangens_avkastning() -> None:
    closes = [100.0, 101.0, 99.0, 105.0, 110.0, 108.0]
    data = market({"A": closes})
    result = run_backtest(data, target(data, {0: {"A": 1.0}}), NO_COSTS)
    # Beslut dag 0, handel till stängning dag 1, avkastning från dag 2.
    assert result.equity.index[0] == data.days[1]
    expected = [c / closes[1] for c in closes[1:]]
    assert result.equity.tolist() == pytest.approx(expected, rel=1e-12)
    assert result.total_return == pytest.approx(108.0 / 101.0 - 1)


def test_fordrojning_tva_dagar() -> None:
    data = market({"A": [100.0, 110.0, 121.0, 133.1]})
    result = run_backtest(
        data, target(data, {0: {"A": 1.0}}), EngineConfig(delay_days=2, costs=Costs(0, 0))
    )
    assert result.equity.index[0] == data.days[2]
    assert result.returns.tolist() == pytest.approx([0.0, 0.1])


def test_fordrojning_noll_ar_inte_tillaten() -> None:
    with pytest.raises(BacktestError, match="minst 1"):
        EngineConfig(delay_days=0)


def test_drift_och_ombalansering() -> None:
    # A fördubblas dag 2, B oförändrad. 50/50 köps dag 1, ombalansering beslutas dag 2.
    data = market({"A": [10.0, 10.0, 20.0, 20.0, 20.0], "B": [5.0, 5.0, 5.0, 5.0, 5.0]})
    t = target(data, {0: {"A": 0.5, "B": 0.5}, 2: {"A": 0.5, "B": 0.5}})
    result = run_backtest(data, t, NO_COSTS)
    w = result.weights
    # Efter dag 2: 1,0 i A och 0,5 i B av 1,5, alltså 2/3 och 1/3 (drift).
    assert w.loc[data.days[2]].tolist() == pytest.approx([2 / 3, 1 / 3])
    # Handel dag 3 tillbaka till 50/50: omsättning |0,5-2/3| + |0,5-1/3| = 1/3.
    assert result.turnover.loc[data.days[3]] == pytest.approx(1 / 3)
    assert w.loc[data.days[3]].tolist() == pytest.approx([0.5, 0.5])
    assert result.returns.loc[data.days[2]] == pytest.approx(0.5)


def test_kostnader_pa_handlad_andel() -> None:
    data = market({"A": [100.0, 100.0, 100.0, 100.0]})
    t = target(data, {0: {"A": 1.0}, 1: {"A": 0.25}})
    result = run_backtest(data, t, EngineConfig(costs=Costs(commission_bps=1, slippage_bps=5)))
    # Köp 100 % dag 1 och sälj 75 % dag 2. Kostnad 6 bp per handlad enhet.
    assert result.turnover.tolist() == pytest.approx([1.0, 0.75, 0.0])
    assert result.costs.tolist() == pytest.approx([0.0006, 0.75 * 0.0006, 0.0])
    assert result.returns.tolist() == pytest.approx([-0.0006, -0.00045, 0.0])
    assert result.total_return == pytest.approx((1 - 0.0006) * (1 - 0.00045) - 1)


def test_standardkostnader_ar_pa() -> None:
    assert EngineConfig().costs.rate == pytest.approx(0.0006)


def test_kassa_ger_noll() -> None:
    data = market({"A": [100.0, 100.0, 120.0]})
    result = run_backtest(data, target(data, {0: {"A": 0.5}}), NO_COSTS)
    assert result.returns.iloc[-1] == pytest.approx(0.10)  # halva portföljen i A som steg 20 %


def test_blankning_nar_den_ar_tillaten() -> None:
    data = market({"A": [100.0, 100.0, 90.0]})
    config = EngineConfig(allow_short=True, costs=Costs(0, 0))
    result = run_backtest(data, target(data, {0: {"A": -1.0}}), config)
    assert result.returns.iloc[-1] == pytest.approx(0.10)


def test_affarslista() -> None:
    data = market({"A": [1.0, 1.0, 1.0, 1.0], "B": [1.0, 1.0, 1.0, 1.0]})
    t = target(data, {0: {"A": 1.0}, 1: {"B": 1.0}})
    trades = run_backtest(data, t, NO_COSTS).trades
    assert trades[["ticker", "from_weight", "to_weight", "traded"]].values.tolist() == [
        ["A", 0.0, 1.0, 1.0],
        ["A", 1.0, 0.0, 1.0],
        ["B", 0.0, 1.0, 1.0],
    ]


def test_beslut_for_sent_att_handlas_hoppas_over() -> None:
    data = market({"A": [1.0, 1.0, 1.0]})
    result = run_backtest(data, target(data, {0: {"A": 1.0}, 2: {"A": 0.0}}), NO_COSTS)
    assert result.weights["A"].iloc[-1] == 1.0  # beslutet sista dagen kan inte verkställas


def test_inga_handlingsbara_beslut() -> None:
    data = market({"A": [1.0, 1.0]})
    with pytest.raises(BacktestError, match="inga målvikter kan handlas"):
        run_backtest(data, target(data, {1: {"A": 1.0}}), NO_COSTS)


# --- Strikta fel ---


def test_vikt_i_ticker_utan_pris_ar_fel() -> None:
    data = market({"A": [1.0, 1.0, 1.0], "NY": [np.nan, np.nan, 1.0]})
    with pytest.raises(BacktestError, match="vikt i NY som saknar pris"):
        run_backtest(data, target(data, {0: {"NY": 1.0}}), NO_COSTS)


def test_innehav_som_slutar_handlas_ar_fel() -> None:
    data = market({"A": [1.0, 1.0, 1.0, 1.0], "SLUT": [1.0, 1.0, 1.0, np.nan]})
    with pytest.raises(BacktestError, match="innehav i SLUT saknar pris"):
        run_backtest(data, target(data, {0: {"SLUT": 1.0}}), NO_COSTS)


def test_for_hog_exponering_ar_fel() -> None:
    data = market({"A": [1.0, 1.0, 1.0], "B": [1.0, 1.0, 1.0]})
    with pytest.raises(BacktestError, match="överstiger max_gross"):
        run_backtest(data, target(data, {0: {"A": 0.7, "B": 0.7}}), NO_COSTS)


def test_blankning_utan_tillstand_ar_fel() -> None:
    data = market({"A": [1.0, 1.0, 1.0]})
    with pytest.raises(BacktestError, match="blankning är inte tillåten"):
        run_backtest(data, target(data, {0: {"A": -0.5}}), NO_COSTS)


@pytest.mark.parametrize(
    ("kwargs", "match"), [({"max_gross": 0}, "max_gross"), ({"delay_days": -1}, "minst 1")]
)
def test_ogiltig_konfiguration(kwargs: dict[str, float], match: str) -> None:
    with pytest.raises(BacktestError, match=match):
        EngineConfig(**kwargs)  # type: ignore[arg-type]


def test_negativa_kostnader_ar_fel() -> None:
    with pytest.raises(BacktestError, match="negativa"):
        Costs(commission_bps=-1)


# --- Prestanda ---


def test_hela_universumet_tar_under_en_sekund() -> None:
    rng = np.random.default_rng(0)
    n_days, n = 6500, 37
    prices = 100 * np.cumprod(1 + rng.normal(0.0004, 0.02, (n_days, n)), axis=0)
    data = market({f"T{i:02d}": list(prices[:, i]) for i in range(n)})
    rebalance = {
        i: {f"T{j:02d}": 1 / 5 for j in rng.choice(n, 5, replace=False)}
        for i in range(0, n_days - 1, 21)
    }
    t = target(data, rebalance)
    started = time.perf_counter()
    result = run_backtest(data, t)
    elapsed = time.perf_counter() - started
    assert len(result.returns) == n_days - 1
    # Kravet är under 1 s. Marginal i testet för långsammare CI-maskiner.
    assert elapsed < 3.0, f"{elapsed:.2f} s"


# --- Facit: en enkel dag-för-dag-motor ---


def reference_backtest(
    data: MarketData, target: pd.DataFrame, config: EngineConfig
) -> dict[str, np.ndarray]:
    """Rättfram implementation av ADR-0004, dag för dag. Används bara som facit."""
    close = data.close.to_numpy()
    days = list(data.days)
    plan = {days.index(d) + config.delay_days: row.to_numpy() for d, row in target.iterrows()}
    plan = {k: v for k, v in plan.items() if k < len(days)}
    start = min(plan)
    w = np.zeros(close.shape[1])
    out: dict[str, list[float] | list[np.ndarray]] = {"net": [], "turnover": [], "held": []}
    for t in range(start, len(days)):
        g = 0.0
        if t > start:
            r = np.where(np.abs(w) > 0, close[t] / close[t - 1] - 1, 0.0)
            g = float(w @ r)
            w = w * (1 + r) / (1 + g)
        traded = 0.0
        if t in plan:
            traded = float(np.abs(plan[t] - w).sum())
            w = plan[t].copy()
        out["net"].append(g - traded * config.costs.rate)  # type: ignore[arg-type]
        out["turnover"].append(traded)  # type: ignore[arg-type]
        out["held"].append(w.copy())  # type: ignore[arg-type]
    return {k: np.array(v) for k, v in out.items()}


@pytest.mark.parametrize("seed", range(12))
def test_motorn_stammer_med_facit(seed: int) -> None:
    rng = np.random.default_rng(seed)
    n_days, n = 160, 5
    prices = 50 * np.cumprod(1 + rng.normal(0.0003, 0.02, (n_days, n)), axis=0)
    data = market({f"T{j}": list(prices[:, j]) for j in range(n)})
    short = seed % 2 == 1
    rows = {}
    for i in sorted(rng.choice(n_days - 2, size=int(rng.integers(1, 15)), replace=False)):
        raw = rng.uniform(-1 if short else 0, 1, n) * (rng.random(n) < 0.6)
        gross = np.abs(raw).sum()
        if gross > 0:
            raw = raw / gross * rng.uniform(0.3, 1.0)
        rows[int(i)] = {f"T{j}": float(raw[j]) for j in range(n)}
    t = target(data, rows)
    config = EngineConfig(delay_days=int(rng.integers(1, 3)), allow_short=short)
    if all(int(i) + config.delay_days >= n_days for i in rows):
        pytest.skip("inga handlingsbara beslut")
    result = run_backtest(data, t, config)
    ref = reference_backtest(data, t, config)
    assert result.returns.to_numpy() == pytest.approx(ref["net"], abs=1e-12)
    assert result.turnover.to_numpy() == pytest.approx(ref["turnover"], abs=1e-12)
    np.testing.assert_allclose(result.weights.to_numpy(), ref["held"], atol=1e-12)


def test_utslagen_portfolj_ar_fel() -> None:
    data = market({"A": [100.0, 100.0, 250.0, 300.0]})
    config = EngineConfig(allow_short=True, costs=Costs(0, 0))
    with pytest.raises(BacktestError, match="värde gick till noll"):
        run_backtest(data, target(data, {0: {"A": -1.0}}), config)


# --- Startdag med uppvärmning (#51) ---


def test_start_pa_helgdag_borjar_forsta_handelsdagen_efter() -> None:
    data = market({"A": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0]})
    # Dagarna är 5-9 januari och 12-13 januari 2026. Lördag 10 januari är ingen handelsdag.
    result = run_backtest(data, target(data, {0: {"A": 1.0}}), NO_COSTS, start=date(2026, 1, 10))
    assert result.equity.index[0] == pd.Timestamp("2026-01-12")
    assert result.turnover.iloc[0] == 1.0  # köpet sker på startdagen
    assert result.returns.iloc[1] == pytest.approx(106.0 / 105.0 - 1)


def test_senaste_beslutet_fore_start_handlas_pa_startdagen() -> None:
    data = market({"A": [1.0] * 8, "B": [1.0] * 8})
    t = target(data, {0: {"A": 1.0}, 2: {"B": 1.0}, 5: {"A": 0.5, "B": 0.5}})
    result = run_backtest(data, t, NO_COSTS, start=data.days[4].date())
    assert result.weights.index[0] == data.days[4]
    assert result.weights.iloc[0].tolist() == [0.0, 1.0]  # beslutet från dag 2, inte dag 0
    assert result.weights.loc[data.days[6]].tolist() == [0.5, 0.5]  # beslutet dag 5 handlas dag 6
    assert result.trades["day"].min() == data.days[4]


def test_beslut_som_handlas_exakt_pa_startdagen_vinner() -> None:
    data = market({"A": [1.0] * 6, "B": [1.0] * 6})
    t = target(data, {0: {"A": 1.0}, 2: {"B": 1.0}})
    result = run_backtest(data, t, NO_COSTS, start=data.days[3].date())
    assert result.weights.iloc[0].tolist() == [0.0, 1.0]


def test_start_fore_all_data_ar_som_utan_start() -> None:
    data = market({"A": [100.0, 101.0, 99.0, 103.0]})
    t = target(data, {0: {"A": 1.0}})
    with_start = run_backtest(data, t, start=date(2000, 1, 1))
    without = run_backtest(data, t)
    pd.testing.assert_series_equal(with_start.returns, without.returns)


def test_start_efter_all_data_ar_fel() -> None:
    data = market({"A": [1.0, 1.0, 1.0]})
    with pytest.raises(BacktestError, match="efter sista dagen"):
        run_backtest(data, target(data, {0: {"A": 1.0}}), start=date(2030, 1, 1))


def test_inga_beslut_alls_med_start() -> None:
    data = market({"A": [1.0] * 5})
    empty = target(data, {}).iloc[0:0]
    with pytest.raises(BacktestError, match="inga målvikter"):
        run_backtest(data, empty, start=data.days[2].date())


@pytest.mark.parametrize("seed", range(10))
def test_start_ar_samma_som_att_flytta_senaste_beslutet(seed: int) -> None:
    """Med start ska resultatet bli exakt som den vanliga motorn, när det senaste beslutet
    före start flyttas till dagen som handlas på startdagen."""
    rng = np.random.default_rng(100 + seed)
    n_days, n, delay = 120, 4, int(rng.integers(1, 3))
    prices = 50 * np.cumprod(1 + rng.normal(0.0003, 0.02, (n_days, n)), axis=0)
    data = market({f"T{j}": list(prices[:, j]) for j in range(n)})
    rows = {}
    for i in sorted(rng.choice(n_days - delay, size=12, replace=False)):
        w = rng.uniform(0, 1, n) * (rng.random(n) < 0.7)
        rows[int(i)] = {f"T{j}": float(x) for j, x in enumerate(w / max(w.sum(), 1e-9) * 0.9)}
    s = int(rng.integers(30, 90))
    config = EngineConfig(delay_days=delay)
    result = run_backtest(data, target(data, rows), config, start=data.days[s].date())

    before = [i for i in rows if i + delay < s]
    moved = {i: w for i, w in rows.items() if i + delay >= s}
    if before and s not in [i + delay for i in moved]:
        moved[s - delay] = rows[max(before)]
    expected = run_backtest(data, target(data, dict(sorted(moved.items()))), config)
    pd.testing.assert_series_equal(result.returns, expected.returns)
    pd.testing.assert_frame_equal(result.weights, expected.weights)
