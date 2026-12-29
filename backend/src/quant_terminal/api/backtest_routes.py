"""Backtest-API: strategier, körningar och deras resultat.

Körningar sparas i samma register som `qt bt run`, så en körning från
kommandoraden syns här och tvärtom. Registret öppnas först vid första anropet,
så att `/health` och data-API:t fungerar även om databasen inte nås.
"""

from __future__ import annotations

import inspect
import math
import sys
import threading
from datetime import date, datetime
from pathlib import Path as Path_
from typing import Annotated, Any, Literal

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

import quant_terminal
from quant_terminal.api.data_routes import SNAPSHOT_PATTERN, UNIVERSE_PATTERN
from quant_terminal.backtest import nautilus_engine
from quant_terminal.backtest.engine import EPS, BacktestError
from quant_terminal.backtest.engine_check import EngineComparison, EngineSide
from quant_terminal.backtest.metrics import drawdown
from quant_terminal.backtest.registry import RegistryError, RunRegistry, load_data
from quant_terminal.backtest.report import Report
from quant_terminal.backtest.runner import code_hash
from quant_terminal.backtest.service import (
    build_spec,
    check_engines,
    open_lake,
    open_registry,
    run_report,
    run_significance,
    strategy_info,
    validation_policy,
)
from quant_terminal.backtest.stats import SharpeSignificance
from quant_terminal.backtest.strategy import StrategyError, get_strategy, list_strategies
from quant_terminal.backtest.validation import apply_holdout, repeated_look_warning
from quant_terminal.data.lake import DataLake, LakeError
from quant_terminal.db.models import Run
from quant_terminal.settings import Settings
from quant_terminal.universe import UniverseError

router = APIRouter(prefix="/api/backtests", tags=["backtests"])

RUN_ID_PATTERN = SNAPSHOT_PATTERN  # samma form: 20261226T193500Z-3f9a1c
STRATEGY_PATTERN = r"^[a-z][a-z0-9_]{1,63}$"
TICKER_PATTERN = r"^[A-Z][A-Z0-9]{0,5}([.-][A-Z0-9]{1,2})?$"

ParamScalar = int | float | bool | str


# --- Modeller ---


class ParamOut(BaseModel):
    """En parameter för en strategi."""

    name: str
    type: str
    default: ParamScalar
    description: str
    minimum: float | None
    maximum: float | None
    choices: list[str]


class StrategyOut(BaseModel):
    """En strategi som kan köras."""

    name: str
    description: str
    allow_short: bool
    params: list[ParamOut]


class RunRequest(BaseModel):
    """En backtest att köra. Allt utom strategin har standardvärden enligt ADR-0004."""

    strategy: str = Field(pattern=STRATEGY_PATTERN, examples=["momentum"])
    params: dict[str, ParamScalar] = Field(default_factory=dict, examples=[{"top_n": 5}])
    universe: str = Field(default="us_semiconductors", pattern=UNIVERSE_PATTERN)
    snapshot: str | None = Field(default=None, pattern=SNAPSHOT_PATTERN)
    start: date | None = Field(
        default=None, description="Första handelsdag. Äldre data används för signalerna."
    )
    end: date | None = None
    delay_days: int = Field(default=1, ge=1, le=20)
    commission_bps: float = Field(default=1.0, ge=0, le=1000)
    slippage_bps: float = Field(default=5.0, ge=0, le=1000)
    max_gross: float = Field(default=1.0, gt=0, le=10)
    allow_short: bool = False
    benchmark: str | None = Field(default="SMH", pattern=TICKER_PATTERN)
    holdout: bool = Field(
        default=False,
        description="Ta med den avskilda testperioden. Registreras som en titt.",
    )
    engine: Literal["vectorized", "nautilus"] = Field(
        default="vectorized", description="Motor: den vektoriserade eller NautilusTrader"
    )
    capital: float | None = Field(
        default=None, gt=0, le=1e12, description="Startkapital i USD för NautilusTrader"
    )


class EngineConfigOut(BaseModel):
    """Motorinställningar för en körning."""

    delay_days: int
    commission_bps: float
    slippage_bps: float
    max_gross: float
    allow_short: bool


class MetricsOut(BaseModel):
    """Nyckeltal. Odefinierade värden är null och förklaras i notes."""

    days: int
    start: str | None
    end: str | None
    total_return: float
    cagr: float | None
    volatility: float | None
    sharpe: float | None
    sortino: float | None
    max_drawdown: float
    max_drawdown_days: int
    calmar: float | None
    turnover_per_year: float | None
    costs_per_year: float | None
    win_rate: float | None
    benchmark: str | None
    beta: float | None
    alpha: float | None
    tracking_error: float | None
    information_ratio: float | None
    notes: list[str]


class RunSummaryOut(BaseModel):
    """En körning i listan."""

    id: str
    created_at: str
    status: str
    strategy: str
    params: dict[str, ParamScalar]
    universe: str
    snapshot: str
    sharpe: float | None
    cagr: float | None
    total_return: float | None
    max_drawdown: float | None
    error: str | None


class EquityPointOut(BaseModel):
    """En dag på kapitalkurvan."""

    day: str
    equity: float
    drawdown: float


class BenchmarkPointOut(BaseModel):
    """Referensens kapitalkurva en dag, köpt till samma stängning som portföljen."""

    day: str
    equity: float


class HoldingOut(BaseModel):
    """Ett innehav vid periodens slut."""

    ticker: str
    weight: float


class RunDetailOut(RunSummaryOut):
    """En körning med inställningar, nyckeltal, kapitalkurva och slutinnehav."""

    finished_at: str | None
    start: str | None
    end: str | None
    warmup: bool = Field(description="Signalerna fick använda data före start")
    holdout: bool = Field(description="Körningen använde den avskilda testperioden")
    engine: str = Field(description="vectorized eller nautilus")
    capital: float | None = Field(description="Startkapital i USD (bara NautilusTrader)")
    benchmark: str | None
    engine_config: EngineConfigOut
    git_commit: str | None
    code_hash: str
    engine_hash: str
    metrics: MetricsOut | None
    warnings: list[str]
    equity: list[EquityPointOut]
    benchmark_equity: list[BenchmarkPointOut] = Field(
        description="Referensen (t.ex. SMH) på samma dagar, startar på 1,0. Tom om den saknas."
    )
    holdings: list[HoldingOut]
    trades: int
    significance: SharpeSignificance | None = Field(
        default=None,
        description="PSR, deflated Sharpe och minsta mätperiod, med alla prövade varianter",
    )
    engine_check: EngineComparison | None = Field(
        default=None, description="Senaste jämförelsen med den andra motorn, om den har gjorts"
    )


# --- Hjälpfunktioner ---

_LOCK = threading.Lock()


def _registry(request: Request) -> RunRegistry:
    with _LOCK:
        registry: RunRegistry | None = getattr(request.app.state, "registry", None)
        if registry is None:
            settings: Settings = request.app.state.settings
            try:
                registry = open_registry(settings)
            except RegistryError as exc:
                raise HTTPException(503, str(exc)) from exc
            except Exception as exc:
                if type(exc).__module__.startswith("sqlalchemy"):
                    raise HTTPException(503, "databasen kan inte nås") from exc
                raise
            request.app.state.registry = registry
        return registry


def _iso(ts: datetime | None) -> str | None:
    return ts.isoformat() if ts else None


def _finite(x: object) -> float | None:
    if x is None:
        return None
    f = float(x)  # type: ignore[arg-type]
    return f if math.isfinite(f) else None


def _summary(run: Run) -> dict[str, Any]:
    m = run.metrics or {}
    return {
        "id": run.id,
        "created_at": run.created_at.isoformat(),
        "status": run.status,
        "strategy": run.strategy,
        "params": run.params,
        "universe": run.universe,
        "snapshot": run.snapshot,
        "sharpe": _finite(m.get("sharpe")),
        "cagr": _finite(m.get("cagr")),
        "total_return": _finite(m.get("total_return")),
        "max_drawdown": _finite(m.get("max_drawdown")),
        "error": run.error,
    }


def benchmark_equity(
    settings: Settings, benchmark: str | None, snapshot: str, days: pd.DatetimeIndex
) -> list[BenchmarkPointOut]:
    """Referensens kapitalkurva ur samma version av datasjön som körningen."""
    if not benchmark or len(days) == 0:
        return []
    try:
        df = DataLake(settings.lake_dir).prices(
            [benchmark], days[0].date(), days[-1].date(), adjusted=True, snapshot=snapshot
        )
    except (LakeError, OSError, ValueError):
        return []  # versionen finns inte längre, eller referensen saknas
    if df.empty:
        return []
    close = df.set_index(pd.to_datetime(df["day"]))["adj_close"].astype(float)
    aligned = close.reindex(days).ffill()
    first = aligned.iloc[0]
    if not np.isfinite(first) or first <= 0:
        return []
    curve = aligned / first
    return [
        BenchmarkPointOut(day=str(d.date()), equity=float(v))
        for d, v in curve.items()
        if np.isfinite(v)
    ]


def _detail(registry: RunRegistry, run: Run, settings: Settings) -> RunDetailOut:
    equity: list[EquityPointOut] = []
    benchmark: list[BenchmarkPointOut] = []
    holdings: list[HoldingOut] = []
    trades = 0
    significance = None
    if run.status == "done":
        art = registry.artifacts(run.id)
        significance = run_significance(registry, run, art["returns"]["returns"])
        returns = art["returns"]
        dd = drawdown(returns["returns"])
        equity = [
            EquityPointOut(day=str(d.date()), equity=float(e), drawdown=float(x))
            for d, e, x in zip(returns.index, returns["equity"], dd, strict=True)
        ]
        benchmark = benchmark_equity(
            settings, run.benchmark, run.snapshot, pd.DatetimeIndex(returns.index)
        )
        last = art["weights"].iloc[-1] if len(art["weights"]) else None
        if last is not None:
            held = last[np.abs(last) > EPS].sort_values(ascending=False)
            holdings = [HoldingOut(ticker=str(t), weight=float(w)) for t, w in held.items()]
        trades = len(art["trades"])
    return RunDetailOut(
        **_summary(run),
        finished_at=_iso(run.finished_at),
        start=str(run.start) if run.start else None,
        end=str(run.end) if run.end else None,
        warmup=run.warmup,
        holdout=run.holdout,
        engine=run.engine,
        capital=run.capital,
        benchmark=run.benchmark,
        engine_config=EngineConfigOut(**run.engine_config),
        git_commit=run.git_commit,
        code_hash=run.code_hash,
        engine_hash=run.engine_hash,
        metrics=MetricsOut(**run.metrics) if run.metrics else None,
        warnings=list(run.warnings),
        equity=equity,
        benchmark_equity=benchmark,
        holdings=holdings,
        trades=trades,
        significance=significance,
        engine_check=EngineComparison(**_comparison_fields(run.engine_check))
        if run.engine_check
        else None,
    )


def _comparison_fields(raw: dict[str, Any]) -> dict[str, Any]:
    """Sparad jämförelse (JSON) till fälten i EngineComparison."""
    return {
        **raw,
        "base": EngineSide(**raw["base"]),
        "other": EngineSide(**raw["other"]),
    }


# --- Endpoints ---


@router.get("/strategies")
def strategies() -> list[StrategyOut]:
    """Alla strategier med parametrar, standardvärden och gränser."""
    return [StrategyOut(**strategy_info(cls)) for cls in list_strategies()]


class StrategySourceOut(BaseModel):
    """Källkoden för en strategi, så att man ser exakt vad som körs."""

    name: str
    module: str
    path: str
    code_hash: str
    source: str


@router.get("/strategies/{name}/source")
def strategy_source(name: Annotated[str, Path(pattern=STRATEGY_PATTERN)]) -> StrategySourceOut:
    """Källkoden för strategins modul (skrivskyddad). Samma kod som hashas i registret."""
    try:
        strategy = get_strategy(name)
    except StrategyError as exc:
        raise HTTPException(404, str(exc)) from exc
    module = sys.modules[type(strategy).__module__]
    file = Path_(inspect.getfile(module))
    package = Path_(quant_terminal.__file__).parent
    return StrategySourceOut(
        name=name,
        module=module.__name__,
        path=str(file.relative_to(package.parent))
        if file.is_relative_to(package.parent)
        else file.name,
        code_hash=code_hash(strategy),
        source=inspect.getsource(module),
    )


class HoldoutLookOut(BaseModel):
    """En titt på testperioden."""

    created_at: str
    strategy: str
    params: dict[str, ParamScalar]
    code_hash: str
    run_id: str
    snapshot: str


class HoldoutOut(BaseModel):
    """Den avskilda testperioden och tittarna på den."""

    start: date | None = Field(description="Testperiodens första dag. Null om ingen är satt.")
    last_development_day: date | None
    looks: list[HoldoutLookOut]
    looks_by_strategy: dict[str, int]
    warnings: list[str]


@router.get("/holdout")
def holdout(
    request: Request,
    strategy: Annotated[str | None, Query(pattern=STRATEGY_PATTERN)] = None,
) -> HoldoutOut:
    """Testperioden och alla tittar på den, äldst först. Varning efter mer än en titt."""
    policy = validation_policy(request.app.state.settings)
    looks = _registry(request).holdout_looks(strategy)
    counts: dict[str, int] = {}
    for look in looks:
        counts[look.strategy] = counts.get(look.strategy, 0) + 1
    warnings = [
        w
        for name, n in sorted(counts.items())
        if (w := repeated_look_warning(name, n, policy.holdout_start))
    ]
    return HoldoutOut(
        start=policy.holdout_start,
        last_development_day=policy.last_development_day,
        looks=[
            HoldoutLookOut(
                created_at=look.created_at.isoformat(),
                strategy=look.strategy,
                params=look.params,
                code_hash=look.code_hash,
                run_id=look.run_id,
                snapshot=look.snapshot,
            )
            for look in looks
        ],
        looks_by_strategy=counts,
        warnings=warnings,
    )


@router.get("")
def runs(
    request: Request,
    strategy: Annotated[str | None, Query(pattern=STRATEGY_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[RunSummaryOut]:
    """Sparade körningar, nyast först (svepens varianter ingår inte)."""
    registry = _registry(request)
    return [
        RunSummaryOut(**_summary(r)) for r in registry.list_runs(strategy=strategy, limit=limit)
    ]


@router.get("/{run_id}")
def run_detail(
    request: Request, run_id: Annotated[str, Path(pattern=RUN_ID_PATTERN)]
) -> RunDetailOut:
    """En körning med nyckeltal, kapitalkurva, drawdown och slutinnehav."""
    registry = _registry(request)
    try:
        return _detail(registry, registry.get(run_id), request.app.state.settings)
    except RegistryError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/{run_id}/report")
def run_report_route(
    request: Request, run_id: Annotated[str, Path(pattern=RUN_ID_PATTERN)]
) -> Report:
    """Resultatrapport: månader, år, rullande mått, drawdowns, bidrag, positioner och affärer.

    Räknas ur körningens resultatfiler och samma version av datasjön. Ingenting körs om.
    """
    registry = _registry(request)
    try:
        run = registry.get(run_id)
    except RegistryError as exc:
        raise HTTPException(404, str(exc)) from exc
    settings: Settings = request.app.state.settings
    lake = DataLake(settings.lake_dir) if settings.lake_dir.is_dir() else None
    try:
        return run_report(registry, run, lake)
    except RegistryError as exc:
        raise HTTPException(409, str(exc)) from exc


class EngineCheckRequest(BaseModel):
    """Inställningar för jämförelsen mellan motorerna."""

    capital: float | None = Field(
        default=None, gt=0, le=1e12, description="Startkapital i USD för NautilusTrader"
    )


@router.post("/{run_id}/engine-check")
def engine_check(
    request: Request,
    run_id: Annotated[str, Path(pattern=RUN_ID_PATTERN)],
    body: EngineCheckRequest | None = None,
) -> EngineComparison:
    """Kör körningen i den andra motorn och jämför. Sparas med körningen.

    Tar några sekunder. 503 om NautilusTrader saknas i miljön.
    """
    settings: Settings = request.app.state.settings
    if not nautilus_engine.available():
        raise HTTPException(503, "NautilusTrader är inte installerat i den här miljön")
    registry = _registry(request)
    try:
        run = registry.get(run_id)
    except RegistryError as exc:
        raise HTTPException(404, str(exc)) from exc
    try:
        lake = open_lake(settings)
        return check_engines(
            registry,
            run,
            lake,
            validation_policy(settings),
            capital=body.capital if body else None,
        )
    except RegistryError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (LakeError, ValueError, UniverseError) as exc:
        raise HTTPException(409, f"datan för körningen kan inte läsas: {exc}") from exc


@router.post("", status_code=201)
def create_run(request: Request, body: RunRequest) -> RunDetailOut:
    """Kör en backtest och sparar den. Svarar när körningen är klar (oftast under en sekund)."""
    settings: Settings = request.app.state.settings
    try:
        spec = build_spec(
            body.strategy,
            body.params,
            universe=body.universe,
            snapshot=body.snapshot,
            start=body.start,
            end=body.end,
            delay_days=body.delay_days,
            commission_bps=body.commission_bps,
            slippage_bps=body.slippage_bps,
            max_gross=body.max_gross,
            allow_short=body.allow_short,
            benchmark=body.benchmark,
            engine=body.engine,
            capital=body.capital,
        )
        get_strategy(spec.strategy).resolve_params(spec.params)
        policy = validation_policy(settings)
        spec = apply_holdout(spec, policy, use_holdout=body.holdout)
    except (StrategyError, BacktestError) as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        lake = open_lake(settings)
    except RegistryError as exc:
        raise HTTPException(409, str(exc)) from exc
    registry = _registry(request)
    try:
        data = load_data(spec, lake)
    except UniverseError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (LakeError, ValueError) as exc:  # till exempel okänd version i datasjön
        raise HTTPException(404, str(exc)) from exc
    try:
        outcome = registry.run(spec, data, holdout_start=policy.holdout_start)
    except (StrategyError, BacktestError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return _detail(registry, registry.get(outcome.run_id), settings)
