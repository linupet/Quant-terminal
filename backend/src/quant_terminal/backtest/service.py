"""Gemensamt för kommandoraden och API:t: registret, specifikationer och utskrift."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import date
from typing import Any

import pandas as pd

from quant_terminal.backtest import nautilus_engine
from quant_terminal.backtest.engine import Costs, EngineConfig
from quant_terminal.backtest.engine_check import EngineComparison, compare
from quant_terminal.backtest.metrics import benchmark_returns
from quant_terminal.backtest.registry import RegistryError, RunRegistry, load_data, spec_from_run
from quant_terminal.backtest.report import Report, build_report
from quant_terminal.backtest.runner import (
    ENGINES,
    VECTORIZED,
    RunSpec,
    code_hash,
    config_from_dict,
    engine_hash,
    execute,
)
from quant_terminal.backtest.stats import SharpeSignificance, sharpe_significance
from quant_terminal.backtest.strategy import Strategy, StrategyError, get_strategy
from quant_terminal.backtest.validation import ValidationPolicy
from quant_terminal.backtest.walkforward import WalkForwardConfig, run_walkforward
from quant_terminal.data.lake import DataLake, LakeError
from quant_terminal.db.models import Run, WalkForward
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


def run_significance(
    registry: RunRegistry, run: Run, returns: pd.Series | None = None
) -> SharpeSignificance | None:
    """PSR och deflated Sharpe för en klar körning, med alla prövade varianter av strategin.

    Talet blir strängare med tiden: ju fler varianter som prövas, desto högre är
    tröskeln som körningens Sharpe jämförs med.
    """
    if run.status != "done":
        return None
    if returns is None:
        returns = registry.artifacts(run.id)["returns"]["returns"]
    return sharpe_significance(
        returns,
        trials=registry.variants_tested(run.strategy),
        trial_sharpes=registry.trial_sharpes(run.strategy),
    )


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
    report = build_report(artifacts, cost_rate=rate, close=close, benchmark=bench)
    significance = run_significance(registry, run, artifacts["returns"]["returns"])
    return replace(report, significance=significance)


def walkforward_spec(wf: WalkForward) -> RunSpec:
    """Specifikationen som en sparad walk-forward gjordes med (utan parametrar)."""
    return RunSpec(
        strategy=wf.strategy,
        universe=wf.universe,
        snapshot=wf.snapshot,
        start=wf.start,
        end=wf.end,
        config=config_from_dict(wf.engine_config),
        benchmark=wf.benchmark,
    )


def reproduce_walkforward(registry: RunRegistry, wf_id: str, lake: DataLake) -> tuple[bool, str]:
    """Kör om en walk-forward med samma data och inställningar och jämför kurvan."""
    wf = registry.get_walkforward(wf_id)
    spec = walkforward_spec(wf)
    data = load_data(spec, lake)
    result = run_walkforward(
        wf.strategy,
        wf.grid,
        data,
        WalkForwardConfig(
            train_months=wf.train_months,
            test_months=wf.test_months,
            anchored=wf.anchored,
            select_by=wf.select_by,
        ),
        config=spec.config,
        benchmark=spec.benchmark,
        start=spec.start,
        end=spec.end,
    )
    original = registry.walkforward_returns(wf_id)
    same_choice = [w.params for w in result.windows] == [w["params"] for w in wf.windows]
    same_curve = original.equals(result.returns)
    strategy_changed = code_hash(get_strategy(wf.strategy)) != wf.code_hash
    notes = []
    if strategy_changed:
        notes.append("strategins kod har ändrats sedan analysen gjordes")
    if engine_hash() != wf.engine_hash:
        notes.append("motorns kod har ändrats sedan analysen gjordes")
    suffix = f" ({'; '.join(notes)})" if notes else ""
    if same_choice and same_curve:
        return True, f"Identisk: samma val i alla fönster och samma kurva{suffix}."
    what = "valen av variant skiljer sig" if not same_choice else "kurvan skiljer sig"
    return False, f"Skiljer sig: {what}{suffix}."


def check_engines(
    registry: RunRegistry,
    run: Run,
    lake: DataLake,
    policy: ValidationPolicy,
    *,
    capital: float | None = None,
) -> EngineComparison:
    """Kör en sparad körning i den andra motorn, jämför och sparar jämförelsen (#74).

    En vektoriserad körning jämförs med NautilusTrader och tvärtom. Samma data,
    parametrar och inställningar används, även för gamla körningar.
    """
    if run.status != "done":
        msg = f"körningen {run.id} är inte klar ({run.status})"
        raise RegistryError(msg)
    base = registry.artifacts(run.id)["returns"]
    spec = spec_from_run(run)
    if run.engine == nautilus_engine.ENGINE_NAME:
        other_spec = replace(spec, engine=VECTORIZED, capital=None)
        used_capital = run.capital
    else:
        used_capital = capital or nautilus_engine.DEFAULT_CAPITAL
        other_spec = replace(spec, engine=nautilus_engine.ENGINE_NAME, capital=used_capital)
    data = load_data(spec, lake)
    _, result, _ = execute(other_spec, data)
    other = pd.DataFrame(
        {"returns": result.returns, "costs": result.costs, "turnover": result.turnover}
    )
    own_warnings = set(data.warnings)
    comparison = compare(
        run.id,
        (run.engine, base),
        (other_spec.engine, other),
        policy.engine_check,
        capital=used_capital,
        nautilus_version=nautilus_engine.version(),
        warnings=[w for w in result.warnings if w not in own_warnings],
    )
    registry.save_engine_check(run.id, comparison.to_dict())
    return comparison


def validation_policy(settings: Settings) -> ValidationPolicy:
    """Valideringens inställningar: testperioden och gränserna för motorjämförelsen."""
    return ValidationPolicy.load(settings.validation_file)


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
    engine: str = VECTORIZED,
    capital: float | None = None,
) -> RunSpec:
    """Specifikation med motorinställningar. Ogiltiga värden ger begripliga fel."""
    if start and end and start > end:
        msg = "start måste vara före eller lika med end"
        raise StrategyError(msg)
    if engine not in ENGINES:
        msg = f"okänd motor {engine!r} (välj {', '.join(ENGINES)})"
        raise StrategyError(msg)
    if capital is not None and engine != nautilus_engine.ENGINE_NAME:
        msg = "startkapital gäller bara NautilusTrader (--engine nautilus)"
        raise StrategyError(msg)
    if engine == nautilus_engine.ENGINE_NAME:
        capital = capital or nautilus_engine.DEFAULT_CAPITAL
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
        engine=engine,
        capital=capital,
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


def format_significance(sig: SharpeSignificance | None) -> list[str]:
    """PSR och deflated Sharpe som rader för terminalen."""
    if sig is None:
        return ["Säkerhet:   för kort serie för att bedöma Sharpe (minst 30 dagar)"]
    years = "-" if sig.min_track_record_years is None else f"{sig.min_track_record_years:.1f} år"
    lines = [
        "Säkerhet i Sharpe:",
        f"  P(Sharpe > 0) (PSR)       {sig.psr * 100:.1f} %",
        f"  Prövade varianter         {sig.trials}",
        f"  Högsta Sharpe av tur      {sig.expected_max_sharpe:.2f}",
        f"  Deflated Sharpe (DSR)     {sig.dsr * 100:.1f} %",
        f"  Minsta mätperiod          {years}",
        f"  Skevhet, kurtosis         {sig.skewness:.2f}, {sig.kurtosis:.2f}",
        f"  {sig.verdict}",
    ]
    lines.extend(f"  Obs: {note}" for note in sig.notes)
    return lines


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
