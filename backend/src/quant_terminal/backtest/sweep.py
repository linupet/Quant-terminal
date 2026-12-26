"""Parametersvep: kör en strategi över ett rutnät av parametrar, parallellt.

Svepet sparar inga resultatfiler per variant, bara en tabell med nyckeltal. Varje
variant registreras i körregistret (`strategy_trials`), eftersom antalet prövade
varianter avgör hur mycket den bästa Sharpe-kvoten kan lita på (deflated Sharpe, Fas 4).

Samma svep ger alltid samma tabell: varianterna har en fast ordning, beräkningarna
saknar slump och resultatet sorteras efter variantens nummer oavsett vilken process
som räknade den.
"""

from __future__ import annotations

import itertools
import multiprocessing
import os
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import EngineConfig, run_backtest
from quant_terminal.backtest.metrics import align_benchmark, compute_metrics
from quant_terminal.backtest.strategy import ParamValue, Strategy, StrategyError, get_strategy

MAX_VARIANTS = 100_000
METRIC_COLUMNS = (
    "sharpe",
    "cagr",
    "total_return",
    "volatility",
    "sortino",
    "max_drawdown",
    "max_drawdown_days",
    "calmar",
    "turnover_per_year",
    "costs_per_year",
    "win_rate",
    "beta",
    "alpha",
    "information_ratio",
)
# Antal prövade varianter för en strategi då svepet varnar för överanpassning.
WARN_VARIANTS = 20
STRONG_WARN_VARIANTS = 200


class SweepError(ValueError):
    """Fel i ett svep, till exempel ett ogiltigt rutnät."""


# --- Rutnät ---


def _parse_values(text: str) -> list[str]:
    """`1,2,3` eller intervallet `start:stopp:steg` (stoppet ingår om steget når dit)."""
    if ":" in text:
        parts = text.split(":")
        if len(parts) != 3:  # noqa: PLR2004
            msg = f"intervall ska skrivas start:stopp:steg, inte {text!r}"
            raise SweepError(msg)
        try:
            start, stop, step = (float(p) for p in parts)
        except ValueError:
            msg = f"intervallet {text!r} innehåller något som inte är ett tal"
            raise SweepError(msg) from None
        if step <= 0 or stop < start:
            msg = f"intervallet {text!r} måste ha positivt steg och stopp >= start"
            raise SweepError(msg)
        count = int(np.floor((stop - start) / step + 1e-9)) + 1
        values = [start + i * step for i in range(count)]
        integral = all(float(p).is_integer() for p in (start, step))
        return [str(int(v)) if integral else repr(round(v, 12)) for v in values]
    return [v.strip() for v in text.split(",") if v.strip()]


def parse_grid(items: Iterable[str], strategy: Strategy) -> dict[str, list[ParamValue]]:
    """Tolkar `namn=värden` från kommandoraden till ett validerat rutnät."""
    known = {p.name: p for p in strategy.params}
    grid: dict[str, list[ParamValue]] = {}
    for item in items:
        name, sep, values = item.partition("=")
        name = name.strip()
        if not sep or not values.strip():
            msg = f"skriv parametrar som namn=värden, till exempel top_n=3,5,8 (fick {item!r})"
            raise SweepError(msg)
        if name not in known:
            msg = f"{strategy.name}: okänd parameter {name} (tillgängliga: {', '.join(known)})"
            raise SweepError(msg)
        if name in grid:
            msg = f"parametern {name} anges två gånger"
            raise SweepError(msg)
        grid[name] = [known[name].coerce(v) for v in _parse_values(values)]
    return grid


def expand_grid(grid: Mapping[str, Sequence[ParamValue]]) -> list[dict[str, ParamValue]]:
    """Alla kombinationer, i fast ordning (parametrarna sorterade efter namn)."""
    names = sorted(grid)
    for name in names:
        if not grid[name]:
            msg = f"parametern {name} har inga värden"
            raise SweepError(msg)
    total = int(np.prod([len(set(grid[n])) for n in names])) if names else 1
    if total > MAX_VARIANTS:
        msg = f"{total} varianter är fler än gränsen {MAX_VARIANTS}"
        raise SweepError(msg)
    unique = [list(dict.fromkeys(grid[n])) for n in names]
    return [dict(zip(names, combo, strict=True)) for combo in itertools.product(*unique)]


# --- Körning ---


@dataclass
class SweepResult:
    """Resultattabell med en rad per variant och nyckeltal som kolumner."""

    strategy: str
    grid: dict[str, list[ParamValue]]
    table: pd.DataFrame
    snapshot: str
    config: EngineConfig
    benchmark: str | None
    seconds: float
    workers: int
    warnings: list[str] = field(default_factory=list)

    @property
    def variants(self) -> list[dict[str, ParamValue]]:
        return list(self.table["params"])

    @property
    def failed(self) -> int:
        return int(self.table["error"].notna().sum())

    def best(self, by: str = "sharpe", n: int = 10) -> pd.DataFrame:
        """De bästa varianterna efter ett nyckeltal (misslyckade och odefinierade sist)."""
        if by not in self.table.columns:
            msg = f"okänt nyckeltal {by}"
            raise SweepError(msg)
        ascending = by in ("max_drawdown_days", "volatility", "turnover_per_year", "costs_per_year")
        return self.table.sort_values(
            [by, "variant"], ascending=[ascending, True], na_position="last", kind="stable"
        ).head(n)


_WORKER: dict[str, Any] = {}


def _init_worker(
    data: MarketData, config: EngineConfig, benchmark: str | None, start: date | None
) -> None:
    _WORKER["data"] = data
    _WORKER["config"] = config
    _WORKER["bench"] = benchmark
    _WORKER["start"] = start


def _evaluate(
    strategy: Strategy,
    params: dict[str, ParamValue],
    data: MarketData,
    config: EngineConfig,
    bench_returns: pd.Series | None,
    *,
    start: date | None = None,
) -> dict[str, Any]:
    try:
        weights = strategy.weights(data, params)
        result = run_backtest(data, weights, config, start=start)
        bench = None
        if bench_returns is not None:
            bench = align_benchmark(bench_returns, result.returns.index)
        metrics = compute_metrics(result, bench)
    except (StrategyError, ValueError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    d = metrics.to_dict()
    return {**{k: d[k] for k in METRIC_COLUMNS}, "days": d["days"], "error": None}


def _bench_series(data: MarketData, benchmark: str | None) -> pd.Series | None:
    if benchmark and benchmark in data.close.columns:
        return data.close[benchmark].pct_change().rename(benchmark)
    return None


def _evaluate_in_worker(job: tuple[int, str, dict[str, ParamValue]]) -> tuple[int, dict[str, Any]]:
    index, name, params = job
    data: MarketData = _WORKER["data"]
    if "bench_returns" not in _WORKER:
        _WORKER["bench_returns"] = _bench_series(data, _WORKER["bench"])
    return index, _evaluate(
        get_strategy(name),
        params,
        data,
        _WORKER["config"],
        _WORKER["bench_returns"],
        start=_WORKER["start"],
    )


def default_workers() -> int:
    """Alla kärnor som processen får använda (tar hänsyn till affinitet på Linux)."""
    return os.process_cpu_count() or 1


def run_sweep(
    strategy_name: str,
    grid: Mapping[str, Sequence[ParamValue]],
    data: MarketData,
    *,
    config: EngineConfig | None = None,
    benchmark: str | None = "SMH",
    workers: int | None = None,
    strategy: Strategy | None = None,
    start: date | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> SweepResult:
    """Kör alla varianter. `workers=1` kör i den egna processen (krävs för strategier
    som inte är registrerade, till exempel i tester). `progress(klara, totalt)` anropas
    efter varje färdig variant."""
    strategy = strategy or get_strategy(strategy_name)
    variants = [strategy.resolve_params(v) for v in expand_grid(grid)]
    config = config or EngineConfig()
    if strategy.allow_short and not config.allow_short:
        config = EngineConfig(
            delay_days=config.delay_days,
            costs=config.costs,
            max_gross=config.max_gross,
            allow_short=True,
        )
    workers = max(1, min(workers or default_workers(), len(variants)))
    started = time.perf_counter()
    results: list[dict[str, Any]] = [{}] * len(variants)
    if workers == 1:
        bench = _bench_series(data, benchmark)
        for i, params in enumerate(variants):
            results[i] = _evaluate(strategy, params, data, config, bench, start=start)
            if progress:
                progress(i + 1, len(variants))
    else:
        # spawn i stället för fork: fork i en process med trådar (DuckDB, Arrow) kan låsa sig.
        ctx = multiprocessing.get_context("spawn")
        jobs = [(i, strategy_name, p) for i, p in enumerate(variants)]
        chunk = max(1, len(jobs) // (workers * 8))
        with ProcessPoolExecutor(
            max_workers=workers,
            mp_context=ctx,
            initializer=_init_worker,
            initargs=(data, config, benchmark, start),
        ) as pool:
            for done, (i, row) in enumerate(
                pool.map(_evaluate_in_worker, jobs, chunksize=chunk), 1
            ):
                results[i] = row
                if progress:
                    progress(done, len(variants))
    seconds = time.perf_counter() - started

    table = pd.DataFrame(results)
    for column in (*METRIC_COLUMNS, "days"):
        if column not in table.columns:
            table[column] = np.nan
    errors = table["error"] if "error" in table.columns else pd.Series([None] * len(table))
    table["error"] = pd.Series([e if isinstance(e, str) else None for e in errors], dtype=object)
    params_frame = pd.DataFrame(variants)
    table = pd.concat(
        [
            pd.DataFrame({"variant": range(len(variants)), "params": variants}),
            params_frame.add_prefix("p_"),
            table[[*METRIC_COLUMNS, "days", "error"]],
        ],
        axis=1,
    )
    return SweepResult(
        strategy=strategy_name,
        grid={k: list(v) for k, v in grid.items()},
        table=table,
        snapshot=data.snapshot,
        config=config,
        benchmark=benchmark,
        seconds=seconds,
        workers=workers,
        warnings=list(data.warnings),
    )


def overfitting_warning(strategy: str, tested: int) -> str | None:
    """Varning när många varianter har prövats för strategin."""
    if tested >= STRONG_WARN_VARIANTS:
        return (
            f"{tested} varianter av {strategy} har prövats. Den bästa Sharpe-kvoten är med stor "
            "sannolikhet överskattad av ren tur. Pröva den på en period som inte ingick i "
            "svepet, och vänta på deflated Sharpe (Fas 4) innan du litar på den."
        )
    if tested >= WARN_VARIANTS:
        return (
            f"{tested} varianter av {strategy} har prövats. Risk för överanpassning: "
            "den bästa varianten ser bättre ut än den är."
        )
    return None
