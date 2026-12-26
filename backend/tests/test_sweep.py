import os
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from alembic import command
from sqlalchemy import Engine

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import EngineConfig
from quant_terminal.backtest.registry import RegistryError, RunRegistry
from quant_terminal.backtest.runner import RunSpec, execute
from quant_terminal.backtest.strategies import SectorMomentum
from quant_terminal.backtest.strategy import StrategyError
from quant_terminal.backtest.sweep import (
    MAX_VARIANTS,
    STRONG_WARN_VARIANTS,
    WARN_VARIANTS,
    SweepError,
    expand_grid,
    overfitting_warning,
    parse_grid,
    run_sweep,
)
from quant_terminal.db.session import alembic_config, make_engine, upgrade


def market(n_days: int = 400, n: int = 6, seed: int = 0) -> MarketData:
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2010-01-04", periods=n_days)
    names = [f"T{i:02d}" for i in range(n)]
    prices = 100 * np.cumprod(1 + rng.normal(0.0004, 0.02, (n_days, n + 1)), axis=0)
    rows = [
        {
            "ticker": t,
            "day": d.date(),
            "adj_open": p,
            "adj_high": p,
            "adj_low": p,
            "adj_close": p,
            "adj_volume": 1.0,
        }
        for j, t in enumerate([*names, "SMH"])
        for d, p in zip(days, prices[:, j], strict=True)
    ]
    return MarketData.from_frame(
        pd.DataFrame(rows), snapshot="syntetisk", universe="test", members=names, benchmarks=["SMH"]
    )


# --- Rutnät ---


def test_tolka_rutnat() -> None:
    grid = parse_grid(["top_n=3,5", "lookback=60:120:30", "skip=0"], SectorMomentum())
    assert grid == {"top_n": [3, 5], "lookback": [60, 90, 120], "skip": [0]}


def test_tolka_flyttalsintervall() -> None:
    from quant_terminal.backtest.strategies import RelativeStrength  # noqa: PLC0415

    grid = parse_grid(["band=0:0.03:0.01"], RelativeStrength())
    assert grid["band"] == pytest.approx([0.0, 0.01, 0.02, 0.03])


@pytest.mark.parametrize(
    ("items", "match"),
    [
        (["top_n"], "namn=värden"),
        (["top_n="], "namn=värden"),
        (["okand=1"], "okänd parameter"),
        (["top_n=1", "top_n=2"], "två gånger"),
        (["lookback=1:2"], "start:stopp:steg"),
        (["lookback=60:30:10"], "positivt steg"),
        (["lookback=a:b:c"], "inte är ett tal"),
    ],
)
def test_ogiltigt_rutnat(items: list[str], match: str) -> None:
    with pytest.raises(SweepError, match=match):
        parse_grid(items, SectorMomentum())


def test_ogiltigt_varde_i_rutnat() -> None:
    with pytest.raises(StrategyError, match="mindre än minsta"):
        parse_grid(["top_n=0,1"], SectorMomentum())


def test_expandera_i_fast_ordning() -> None:
    variants = expand_grid({"top_n": [5, 3, 5], "lookback": [60, 90]})
    assert variants == [
        {"lookback": 60, "top_n": 5},
        {"lookback": 60, "top_n": 3},
        {"lookback": 90, "top_n": 5},
        {"lookback": 90, "top_n": 3},
    ]
    assert expand_grid({}) == [{}]


def test_for_manga_varianter_och_tomma_varden() -> None:
    with pytest.raises(SweepError, match="fler än gränsen"):
        expand_grid({"a": list(range(MAX_VARIANTS)), "b": [1, 2]})
    with pytest.raises(SweepError, match="inga värden"):
        expand_grid({"a": []})


# --- Körning ---

GRID = {"lookback": [40, 60, 80], "skip": [0, 5], "top_n": [1, 3]}


def test_svep_ger_en_rad_per_variant() -> None:
    result = run_sweep("momentum", GRID, market(), workers=1)
    t = result.table
    assert len(t) == 12
    assert t["variant"].tolist() == list(range(12))
    assert t[["p_lookback", "p_skip", "p_top_n"]].iloc[0].tolist() == [40, 0, 1]
    assert result.failed == 0
    assert t["sharpe"].notna().all()
    assert result.workers == 1


def test_svepets_nyckeltal_stammer_med_en_enskild_korning() -> None:
    data = market()
    result = run_sweep("momentum", GRID, data, workers=1)
    row = result.table.iloc[7]
    _, _, metrics = execute(RunSpec("momentum", row["params"]), data)
    assert row["sharpe"] == pytest.approx(metrics.sharpe, rel=1e-12)
    assert row["beta"] == pytest.approx(metrics.beta, rel=1e-12)
    assert row["max_drawdown"] == pytest.approx(metrics.max_drawdown, rel=1e-12)


def test_misslyckade_varianter_stoppar_inte_svepet() -> None:
    result = run_sweep("momentum", {"lookback": [30, 60], "skip": [30]}, market(), workers=1)
    assert result.failed == 1
    assert "skip måste vara mindre" in result.table.loc[0, "error"]
    assert result.table.loc[1, "error"] is None
    assert result.best("sharpe", 1)["variant"].iloc[0] == 1  # misslyckade sorteras sist


def test_blankande_strategi_far_allow_short() -> None:
    grid = {"a": ["T00"], "b": ["T01"], "window": [20, 40], "entry_z": [1.0]}
    result = run_sweep("parhandel", grid, market(), workers=1)
    assert result.config.allow_short
    assert result.failed == 0


def test_basta_varianter() -> None:
    result = run_sweep("momentum", GRID, market(), workers=1)
    best = result.best("sharpe", 3)
    assert best["sharpe"].is_monotonic_decreasing
    low_dd = result.best("volatility", 1)
    assert low_dd["volatility"].iloc[0] == result.table["volatility"].min()
    with pytest.raises(SweepError, match="okänt nyckeltal"):
        result.best("finnsinte")


def test_samma_svep_ger_samma_resultat() -> None:
    data = market()
    first = run_sweep("momentum", GRID, data, workers=1).table
    again = run_sweep("momentum", GRID, data, workers=1).table
    pd.testing.assert_frame_equal(first, again)


def test_parallellt_ger_samma_resultat_som_seriellt() -> None:
    data = market()
    serial = run_sweep("momentum", GRID, data, workers=1)
    parallel = run_sweep("momentum", GRID, data, workers=2)
    assert parallel.workers == 2
    pd.testing.assert_frame_equal(serial.table, parallel.table)


def test_varningar_for_overanpassning() -> None:
    assert overfitting_warning("momentum", WARN_VARIANTS - 1) is None
    assert "Risk för överanpassning" in (overfitting_warning("momentum", WARN_VARIANTS) or "")
    assert "deflated Sharpe" in (overfitting_warning("momentum", STRONG_WARN_VARIANTS) or "")


# --- Registrering ---


@pytest.fixture
def registry(tmp_path: Path) -> Iterator[RunRegistry]:
    url = os.environ.get("QT_TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'r.sqlite'}"
    if url.startswith("postgresql"):
        command.downgrade(alembic_config(url), "base")  # rensa efter tidigare test
    upgrade(url)
    engine: Engine = make_engine(url)
    yield RunRegistry(engine, tmp_path / "runs")
    engine.dispose()


def test_svep_registreras(registry: RunRegistry) -> None:
    result = run_sweep("momentum", GRID, market(), workers=1)
    sweep = registry.record_sweep(result, universe="test")
    assert sweep.variants == 12
    assert sweep.failed == 0
    assert sweep.variants_tested_total == 12
    assert registry.variants_tested("momentum") == 12
    assert sweep.best is not None
    assert sweep.best["sharpe"] == pytest.approx(result.table["sharpe"].max())
    saved = registry.sweep_results(sweep.id)
    assert saved["params"].tolist() == result.table["params"].tolist()
    pd.testing.assert_series_equal(saved["sharpe"], result.table["sharpe"])
    assert registry.get_sweep(sweep.id).strategy == "momentum"
    assert [s.id for s in registry.list_sweeps()] == [sweep.id]
    assert len(sweep.results_sha256) == 64
    # 12 varianter är färre än varningsgränsen.
    assert not any("överanpassning" in w for w in sweep.warnings)


def test_svep_varnar_nar_manga_varianter_provats(registry: RunRegistry) -> None:
    data = market()
    registry.record_sweep(run_sweep("momentum", GRID, data, workers=1), universe="test")
    bigger = {**GRID, "top_n": [1, 2, 3]}
    sweep = registry.record_sweep(run_sweep("momentum", bigger, data, workers=1), universe="test")
    assert sweep.variants_tested_total == 18  # 12 + 6 nya
    bigger = {**GRID, "top_n": [1, 2, 3, 4]}
    sweep = registry.record_sweep(run_sweep("momentum", bigger, data, workers=1), universe="test")
    assert sweep.variants_tested_total == 24
    assert any("Risk för överanpassning" in w for w in sweep.warnings)


def test_okant_svep(registry: RunRegistry) -> None:
    with pytest.raises(RegistryError, match="finns inte"):
        registry.get_sweep("x")
    with pytest.raises(RegistryError, match="saknar resultatfil"):
        registry.sweep_results("x")


# --- Prestanda ---


@pytest.mark.skipif(not os.environ.get("QT_PERF"), reason="mäts med QT_PERF=1 (tar en stund)")
def test_tusen_varianter_pa_hela_universumet() -> None:
    data = market(n_days=6500, n=36, seed=1)
    grid = {
        "lookback": list(range(60, 310, 10)),  # 25
        "skip": [0, 5, 10, 21],  # 4
        "top_n": [2, 3, 5, 8, 10, 12, 15, 20, 25, 30],  # 10
    }
    started = time.perf_counter()
    result = run_sweep("momentum", grid, data)
    elapsed = time.perf_counter() - started
    print(f"\n1000 varianter: {elapsed:.1f} s med {result.workers} processer")
    assert len(result.table) == 1000
    assert result.failed == 0
    assert elapsed < float(os.environ.get("QT_PERF_LIMIT", "60"))


def test_konfiguration_bevaras() -> None:
    config = replace(EngineConfig(), delay_days=2)
    result = run_sweep("momentum", {"top_n": [1]}, market(), config=config, workers=1)
    assert result.config.delay_days == 2


def test_svep_med_start_stammer_med_enskild_korning() -> None:
    data = market()
    start = data.days[200].date()
    result = run_sweep("momentum", GRID, data, workers=1, start=start)
    row = result.table.iloc[5]
    _, run_result, metrics = execute(RunSpec("momentum", row["params"], start=start), data)
    assert run_result.equity.index[0] == data.days[200]
    assert row["days"] == metrics.days
    assert row["sharpe"] == pytest.approx(metrics.sharpe, rel=1e-12)
    assert row["beta"] == pytest.approx(metrics.beta, rel=1e-12)


def test_svep_med_start_parallellt() -> None:
    data = market()
    start = data.days[200].date()
    serial = run_sweep("momentum", GRID, data, workers=1, start=start)
    parallel = run_sweep("momentum", GRID, data, workers=2, start=start)
    pd.testing.assert_frame_equal(serial.table, parallel.table)
