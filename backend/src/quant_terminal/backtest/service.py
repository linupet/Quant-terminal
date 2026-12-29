"""Gemensamt för kommandoraden och API:t: registret, specifikationer och utskrift."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

import pandas as pd

from quant_terminal.backtest.engine import Costs, EngineConfig
from quant_terminal.backtest.metrics import benchmark_returns
from quant_terminal.backtest.registry import RegistryError, RunRegistry, load_data, spec_from_run
from quant_terminal.backtest.report import Report, build_report
from quant_terminal.backtest.runner import RunSpec, config_from_dict
from quant_terminal.backtest.strategy import Strategy, StrategyError
from quant_terminal.data.lake import DataLake, LakeError
from quant_terminal.db.models import Run
from quant_terminal.db.session import current_revision, head_revision, make_engine
from quant_terminal.settings import Settings
from quant_terminal.universe import UniverseError


def open_registry(settings: Settings) -> RunRegistry:
    """Registret mot databasen i inställningarna. Kräver att migreringarna har körts."""
    engine = make_engine(settings.database_url)
    current = current_revision(engine)
    if current != head_revision():
        engine.dispose()
        msg = (
            f"databasen är inte uppdaterad (migrering {current or 'ingen'}, koden kräver "
            f"{head_revision()}). Kör: qt db upgrade"
        )
        raise RegistryError(msg)
    return RunRegistry(engine, settings.runs_dir, git_commit=settings.git_commit)


def run_report(registry: RunRegistry, run: Run, lake: DataLake | None) -> Report:
    """Rapporten för en klar körning, ur dess resultatfiler och samma version av datasjön.

    Om versionen inte går att läsa (borttagen, eller ingen datasjö) blir rapporten
    utan bidrag och referens, med en förklaring i `notes`.
    """
    if run.status != "done":
        msg = f"körningen {run.id} är inte klar ({run.status})"
        raise RegistryError(msg)
    artifacts = registry.artifacts(run.id)
    index = pd.DatetimeIndex(artifacts["returns"].index)
    close = bench = None
    if lake is not None:
        try:
            data = load_data(spec_from_run(run), lake)
        except (LakeError, OSError, ValueError, UniverseError):
            data = None
        if data is not None:
            close = data.close
            if run.benchmark and run.benchmark in data.close.columns:
                bench = benchmark_returns(data, run.benchmark, index)
    rate = config_from_dict(run.engine_config).costs.rate
    return build_report(artifacts, cost_rate=rate, close=close, benchmark=bench)


def open_lake(settings: Settings) -> DataLake:
    lake = DataLake(settings.lake_dir)
    if lake.current() is None:
        msg = "datasjön har ingen godkänd version än. Kör: qt data sync"
        raise RegistryError(msg)
    return lake


def parse_params(items: Iterable[str]) -> dict[str, str]:
    """`--param namn=värde` till en ordbok. Värdena tolkas av strategin."""
    params: dict[str, str] = {}
    for item in items:
        name, sep, value = item.partition("=")
        if not sep or not name.strip():
            msg = f"skriv parametrar som namn=värde, till exempel top_n=5 (fick {item!r})"
            raise StrategyError(msg)
        if name.strip() in params:
            msg = f"parametern {name.strip()} anges två gånger"
            raise StrategyError(msg)
        params[name.strip()] = value.strip()
    return params


def build_spec(
    strategy: str,
    params: Mapping[str, object],
    *,
    universe: str = "us_semiconductors",
    snapshot: str | None = None,
    start: date | None = None,
    end: date | None = None,
    delay_days: int = 1,
    commission_bps: float = 1.0,
    slippage_bps: float = 5.0,
    max_gross: float = 1.0,
    allow_short: bool = False,
    benchmark: str | None = "SMH",
) -> RunSpec:
    """Specifikation med motorinställningar. Ogiltiga värden ger begripliga fel."""
    if start and end and start > end:
        msg = "start måste vara före eller lika med end"
        raise StrategyError(msg)
    config = EngineConfig(
        delay_days=delay_days,
        costs=Costs(commission_bps, slippage_bps),
        max_gross=max_gross,
        allow_short=allow_short,
    )
    return RunSpec(
        strategy=strategy,
        params=dict(params),  # type: ignore[arg-type]
        universe=universe,
        snapshot=snapshot,
        start=start,
        end=end,
        config=config,
        benchmark=benchmark,
    )


def strategy_info(strategy: type[Strategy]) -> dict[str, Any]:
    """Beskrivning av en strategi och dess parametrar."""
    return {
        "name": strategy.name,
        "description": strategy.description,
        "allow_short": strategy.allow_short,
        "params": [
            {
                "name": p.name,
                "type": p.type.__name__,
                "default": p.default,
                "description": p.description,
                "minimum": p.minimum,
                "maximum": p.maximum,
                "choices": list(p.choices),
            }
            for p in strategy.params
        ],
    }


# --- Utskrift ---

_PERCENT = {"total_return", "cagr", "volatility", "max_drawdown", "win_rate", "alpha",
            "tracking_error", "costs_per_year"}  # fmt: skip
LABELS = {
    "total_return": "Total avkastning",
    "cagr": "Årlig avkastning (CAGR)",
    "volatility": "Volatilitet",
    "sharpe": "Sharpe",
    "sortino": "Sortino",
    "max_drawdown": "Max drawdown",
    "max_drawdown_days": "Längsta tid under topp (dagar)",
    "calmar": "Calmar",
    "turnover_per_year": "Omsättning per år",
    "costs_per_year": "Kostnader per år",
    "win_rate": "Andel vinstdagar",
    "beta": "Beta",
    "alpha": "Alfa (per år)",
    "tracking_error": "Tracking error",
    "information_ratio": "Information ratio",
}


def format_value(key: str, value: object) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "-"
    if isinstance(value, bool) or not isinstance(value, int | float):
        return str(value)
    if key in _PERCENT:
        return f"{value * 100:.2f} %"
    if key == "turnover_per_year":
        return f"{value:.2f} ggr"
    if isinstance(value, int):
        return str(value)
    return f"{value:.2f}"


def format_metrics(metrics: Mapping[str, Any]) -> list[str]:
    """Nyckeltalen som rader för terminalen."""
    lines = [
        f"Period: {metrics.get('start')} till {metrics.get('end')} ({metrics.get('days')} dagar)"
    ]
    width = max(len(v) for v in LABELS.values())
    for key, label in LABELS.items():
        if key in ("beta", "alpha", "tracking_error", "information_ratio") and not metrics.get(
            "benchmark"
        ):
            continue
        if key == "beta":
            lines.append(f"Mot {metrics['benchmark']}:")
        lines.append(f"  {label:<{width}}  {format_value(key, metrics.get(key))}")
    lines.extend(f"  Obs: {note}" for note in metrics.get("notes", []))
    return lines
