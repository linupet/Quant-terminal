"""Walk-forward-analys (#72).

Perioden delas i fönster. I varje fönster väljs den bästa varianten ur ett rutnät
på träningsperioden, och den körs sedan på testperioden direkt efter, som valet
inte har sett. Testperiodernas avkastning sätts ihop till en kurva utanför urvalet.

- **Rullande** fönster: träningsperioden har fast längd och flyttas fram.
- **Växande** fönster (`anchored`): träningsperioden börjar alltid vid start.

Valet görs på data som är avklippt vid träningsperiodens sista dag, så ingenting
efter den kan påverka det, inte ens via en strategi som av misstag tittar framåt.
Testperioden körs på data avklippt vid testperiodens sista dag, med uppvärmning från
början. Varje testperiod börjar utan innehav, så kurvan innehåller köpet i början av
varje fönster.

Effektiviteten är Sharpe för den sammansatta kurvan delat med snittet av de valda
varianternas Sharpe i träningen. Nära 1 betyder att resultatet håller utanför
urvalet, och nära 0 eller negativt att valet mest fångade tur.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import BacktestError, EngineConfig, run_backtest
from quant_terminal.backtest.metrics import (
    Metrics,
    align_benchmark,
    compute_metrics,
    metrics_from_returns,
)
from quant_terminal.backtest.strategy import ParamValue, Strategy, StrategyError, get_strategy
from quant_terminal.backtest.sweep import _bench_series, expand_grid, run_sweep

# Mått att välja på. Alla är "högre är bättre" (max_drawdown är negativ).
SELECT_BY = ("sharpe", "sortino", "cagr", "calmar", "total_return", "max_drawdown")
MIN_TEST_DAYS = 20  # en sista testperiod som är kortare än så tas inte med


class WalkForwardError(ValueError):
    """Fel i inställningarna eller ett fönster utan giltig variant."""


@dataclass(frozen=True)
class WalkForwardConfig:
    """Fönstrens längd och hur varianten väljs."""

    train_months: int = 36
    test_months: int = 12
    anchored: bool = False
    select_by: str = "sharpe"

    def __post_init__(self) -> None:
        if self.train_months < 1 or self.test_months < 1:
            msg = "träningens och testets längd måste vara minst en månad"
            raise WalkForwardError(msg)
        if self.select_by not in SELECT_BY:
            msg = f"select_by måste vara ett av {', '.join(SELECT_BY)}, inte {self.select_by!r}"
            raise WalkForwardError(msg)


@dataclass(frozen=True)
class Window:
    """Ett fönster: träningsperiod och testperioden direkt efter (datum, inklusive)."""

    index: int
    train_start: date
    train_end: date
    test_start: date
    test_end: date


@dataclass
class WindowResult:
    """Vald variant och utfall för ett fönster."""

    window: Window
    params: dict[str, ParamValue]
    variants: int
    failed: int
    train: dict[str, float | None]  # den valda variantens nyckeltal i träningen
    test: dict[str, Any]  # nyckeltal på testperioden
    test_days: int

    def to_dict(self) -> dict[str, Any]:
        w = self.window
        return {
            "index": w.index,
            "train_start": str(w.train_start),
            "train_end": str(w.train_end),
            "test_start": str(w.test_start),
            "test_end": str(w.test_end),
            "params": self.params,
            "variants": self.variants,
            "failed": self.failed,
            "train": self.train,
            "test": self.test,
            "test_days": self.test_days,
        }


@dataclass
class WalkForwardResult:
    """Alla fönster och den sammansatta kurvan utanför urvalet."""

    strategy: str
    grid: dict[str, list[ParamValue]]
    settings: WalkForwardConfig
    windows: list[WindowResult]
    returns: pd.DataFrame  # day (index), returns, gross_returns, turnover, costs, window
    metrics: Metrics
    train_sharpe_mean: float | None
    efficiency: float | None
    distinct_params: int
    snapshot: str
    config: EngineConfig
    benchmark: str | None
    seconds: float
    workers: int
    warnings: list[str] = field(default_factory=list)

    @property
    def variants(self) -> list[dict[str, ParamValue]]:
        """Alla varianter i rutnätet (samma i varje fönster)."""
        strategy = get_strategy(self.strategy)
        return [strategy.resolve_params(v) for v in expand_grid(self.grid)]

    def summary(self) -> dict[str, Any]:
        return {
            "settings": asdict(self.settings),
            "windows": [w.to_dict() for w in self.windows],
            "metrics": self.metrics.to_dict(),
            "train_sharpe_mean": self.train_sharpe_mean,
            "efficiency": self.efficiency,
            "distinct_params": self.distinct_params,
        }


def _offset(day: date, months: int) -> date:
    ts: pd.Timestamp = pd.Timestamp(day) + pd.DateOffset(months=months)
    return date(ts.year, ts.month, ts.day)


def make_windows(
    days: pd.DatetimeIndex,
    settings: WalkForwardConfig,
    *,
    start: date | None = None,
    end: date | None = None,
) -> list[Window]:
    """Fönstren för perioden. Den första träningsperioden börjar vid `start`."""
    if len(days) == 0:
        msg = "datan är tom"
        raise WalkForwardError(msg)
    first = max(days[0].date(), start) if start else days[0].date()
    last = min(days[-1].date(), end) if end else days[-1].date()
    windows: list[Window] = []
    test_start = _offset(first, settings.train_months)
    while test_start <= last:
        next_start = _offset(test_start, settings.test_months)
        test_end = min(next_start - timedelta(days=1), last)
        test_days = int(
            ((days >= pd.Timestamp(test_start)) & (days <= pd.Timestamp(test_end))).sum()
        )
        if test_days >= MIN_TEST_DAYS or not windows:
            train_start = (
                first if settings.anchored else _offset(test_start, -settings.train_months)
            )
            windows.append(
                Window(
                    index=len(windows),
                    train_start=train_start,
                    train_end=test_start - timedelta(days=1),
                    test_start=test_start,
                    test_end=test_end,
                )
            )
        test_start = next_start
    if not windows:
        msg = (
            f"perioden {first} till {last} är för kort för {settings.train_months} månaders "
            f"träning och {settings.test_months} månaders test"
        )
        raise WalkForwardError(msg)
    return windows


def _pick(table: pd.DataFrame, by: str, window: Window) -> pd.Series:
    """Bästa varianten i träningen. Lika värden: den första i rutnätets ordning."""
    valid = table[table["error"].isna() & table[by].notna()]
    if valid.empty:
        errors = table["error"].dropna()
        why = f" Första felet: {errors.iloc[0]}" if len(errors) else ""
        msg = (
            f"ingen variant gav ett giltigt {by} i träningen {window.train_start} till "
            f"{window.train_end} (fönster {window.index + 1}).{why}"
        )
        raise WalkForwardError(msg)
    best = valid.sort_values([by, "variant"], ascending=[False, True], kind="stable")
    return best.iloc[0]


def _run_window(
    window: Window,
    strategy: Strategy,
    grid: Mapping[str, Sequence[ParamValue]],
    data: MarketData,
    *,
    strategy_name: str,
    settings: WalkForwardConfig,
    config: EngineConfig,
    benchmark: str | None,
    bench_full: pd.Series | None,
    workers: int | None,
    progress: Callable[[int, int], None],
) -> tuple[WindowResult, pd.DataFrame, int]:
    """Väljer variant på träningsperioden och kör den på testperioden."""
    train_data = data.truncate(window.train_end)
    sweep = run_sweep(
        strategy_name,
        grid,
        train_data,
        config=config,
        benchmark=benchmark,
        workers=workers,
        strategy=strategy,
        start=window.train_start,
        progress=progress,
    )
    best = _pick(sweep.table, settings.select_by, window)
    params: dict[str, ParamValue] = dict(best["params"])

    test_data = data.truncate(window.test_end)
    try:
        weights = strategy.weights(test_data, params)
        result = run_backtest(test_data, weights, config, start=window.test_start)
    except (StrategyError, BacktestError) as exc:
        msg = f"testperioden i fönster {window.index + 1} gick inte att köra: {exc}"
        raise WalkForwardError(msg) from exc
    bench = None if bench_full is None else align_benchmark(bench_full, result.returns.index)
    window_result = WindowResult(
        window=window,
        params=params,
        variants=len(sweep.table),
        failed=sweep.failed,
        train={
            k: (None if pd.isna(best[k]) else float(best[k]))
            for k in ("sharpe", "cagr", "max_drawdown", "total_return")
        },
        test=compute_metrics(result, bench).to_dict(),
        test_days=len(result.returns),
    )
    part = pd.DataFrame(
        {
            "returns": result.returns,
            "gross_returns": result.gross_returns,
            "turnover": result.turnover,
            "costs": result.costs,
            "window": window.index,
        }
    )
    return window_result, part, sweep.workers


def run_walkforward(
    strategy_name: str,
    grid: Mapping[str, Sequence[ParamValue]],
    data: MarketData,
    settings: WalkForwardConfig,
    *,
    config: EngineConfig | None = None,
    benchmark: str | None = "SMH",
    start: date | None = None,
    end: date | None = None,
    workers: int | None = None,
    strategy: Strategy | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> WalkForwardResult:
    """Kör walk-forward. `progress(klara, totalt)` räknar varianter plus testkörningar."""
    strategy = strategy or get_strategy(strategy_name)
    config = config or EngineConfig()
    if strategy.allow_short and not config.allow_short:
        config = EngineConfig(
            delay_days=config.delay_days,
            costs=config.costs,
            max_gross=config.max_gross,
            allow_short=True,
        )
    n_variants = len(expand_grid(grid))
    windows = make_windows(data.days, settings, start=start, end=end)
    total = len(windows) * (n_variants + 1)
    done = 0
    started = time.perf_counter()
    bench_full = _bench_series(data, benchmark)
    results: list[WindowResult] = []
    parts: list[pd.DataFrame] = []
    used_workers = 1
    for window in windows:
        offset = done

        def report(k: int, _n: int, offset: int = offset) -> None:
            if progress:
                progress(offset + k, total)

        window_result, part, sweep_workers = _run_window(
            window,
            strategy,
            grid,
            data,
            strategy_name=strategy_name,
            settings=settings,
            config=config,
            benchmark=benchmark,
            bench_full=bench_full,
            workers=workers,
            progress=report,
        )
        used_workers = max(used_workers, sweep_workers)
        done += n_variants + 1
        if progress:
            progress(done, total)
        results.append(window_result)
        parts.append(part)
    returns = pd.concat(parts).rename_axis("day")
    if returns.index.has_duplicates:  # testperioderna överlappar aldrig
        msg = "testperioderna överlappar"
        raise WalkForwardError(msg)
    bench = (
        None if bench_full is None else align_benchmark(bench_full, pd.DatetimeIndex(returns.index))
    )
    metrics = metrics_from_returns(
        returns["returns"], turnover=returns["turnover"], costs=returns["costs"], benchmark=bench
    )
    train_sharpes = [w.train["sharpe"] for w in results if w.train["sharpe"] is not None]
    train_mean = float(np.mean(train_sharpes)) if train_sharpes else None
    efficiency = None
    if train_mean is not None and train_mean > 0 and metrics.sharpe is not None:
        efficiency = metrics.sharpe / train_mean
    warnings = list(data.warnings)
    distinct = len({tuple(sorted(w.params.items())) for w in results})
    if efficiency is not None and efficiency < 0.5:  # noqa: PLR2004
        warnings.append(
            f"effektiviteten är {efficiency:.2f}: utanför urvalet blev Sharpe mindre än hälften "
            "av träningens. Valet av variant har troligen fångat mycket tur."
        )
    if len(results) > 2 and distinct == len(results):  # noqa: PLR2004
        warnings.append(
            "en ny variant valdes i varje fönster: parametrarna är inte stabila över tid"
        )
    return WalkForwardResult(
        strategy=strategy_name,
        grid={k: list(v) for k, v in grid.items()},
        settings=settings,
        windows=results,
        returns=returns,
        metrics=metrics,
        train_sharpe_mean=train_mean,
        efficiency=efficiency,
        distinct_params=distinct,
        snapshot=data.snapshot,
        config=config,
        benchmark=benchmark,
        seconds=time.perf_counter() - started,
        workers=used_workers,
        warnings=warnings,
    )
