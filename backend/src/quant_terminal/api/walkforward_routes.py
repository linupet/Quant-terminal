"""Walk-forward från terminalen (#72): jobb i bakgrunden med förlopp över WebSocket.

Samma kö som svepen används, så bara ett tungt jobb körs åt gången. När analysen är
klar sparas den i registret precis som `qt bt wf run`. Den slutar alltid före den
avskilda testperioden (#71).
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Annotated, Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Path, Query, Request, WebSocket
from pydantic import BaseModel, Field

from quant_terminal.api.backtest_routes import (
    STRATEGY_PATTERN,
    BenchmarkPointOut,
    MetricsOut,
    ParamScalar,
    _registry,
    benchmark_equity,
)
from quant_terminal.api.data_routes import SNAPSHOT_PATTERN
from quant_terminal.api.sweep_routes import (
    JOB_PATTERN,
    SweepJob,
    SweepRequest,
    _jobs,
    _sweep_spec,
    _validated_grid,
    stream_job,
)
from quant_terminal.backtest.metrics import drawdown
from quant_terminal.backtest.registry import RegistryError, RunRegistry, load_data
from quant_terminal.backtest.service import open_lake
from quant_terminal.backtest.strategy import StrategyError
from quant_terminal.backtest.sweep import SweepError, expand_grid
from quant_terminal.backtest.validation import HoldoutError
from quant_terminal.backtest.walkforward import (
    SELECT_BY,
    WalkForwardConfig,
    WalkForwardError,
    make_windows,
    run_walkforward,
)
from quant_terminal.db.models import WalkForward
from quant_terminal.settings import Settings

router = APIRouter(prefix="/api", tags=["walk-forward"])


class WalkForwardRequest(SweepRequest):
    """Ett rutnät som i svepen, plus fönstren."""

    train_months: int = Field(default=36, ge=1, le=240)
    test_months: int = Field(default=12, ge=1, le=120)
    anchored: bool = Field(default=False, description="Växande träning från start")
    select_by: str = Field(default="sharpe", description=f"Ett av {', '.join(SELECT_BY)}")


class WalkForwardJobOut(BaseModel):
    """En walk-forward som körs eller har körts."""

    id: str
    strategy: str
    status: str  # running, done, failed
    done: int
    total: int
    started_at: str
    finished_at: str | None
    walkforward_id: str | None
    error: str | None


class WindowOut(BaseModel):
    """Ett fönster: träning, test, vald variant och utfall."""

    index: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    params: dict[str, ParamScalar]
    variants: int
    failed: int
    train_sharpe: float | None
    train_cagr: float | None
    test_sharpe: float | None
    test_total_return: float | None
    test_max_drawdown: float | None
    test_days: int


class WalkForwardSummaryOut(BaseModel):
    """En walk-forward i listan."""

    id: str
    created_at: str
    strategy: str
    snapshot: str
    windows: int
    train_months: int
    test_months: int
    anchored: bool
    select_by: str
    sharpe: float | None
    cagr: float | None
    efficiency: float | None
    distinct_params: int
    warnings: list[str]


class WalkForwardPointOut(BaseModel):
    """En dag på kurvan utanför urvalet."""

    day: str
    equity: float
    drawdown: float
    window: int


class WalkForwardDetailOut(WalkForwardSummaryOut):
    """En walk-forward med fönster, nyckeltal och kurva."""

    grid: dict[str, list[ParamScalar]]
    universe: str
    start: str | None
    end: str | None
    benchmark: str | None
    train_sharpe_mean: float | None
    metrics: MetricsOut
    window_results: list[WindowOut]
    equity: list[WalkForwardPointOut]
    benchmark_equity: list[BenchmarkPointOut]
    seconds: float
    workers: int
    variants_tested_total: int
    code_hash: str
    engine_hash: str
    git_commit: str | None


def _job_out(job: SweepJob) -> WalkForwardJobOut:
    state = job.snapshot()
    body = state.model_dump()
    body["walkforward_id"] = body.pop("sweep_id")
    return WalkForwardJobOut(**body)


def _settings(body: WalkForwardRequest) -> WalkForwardConfig:
    return WalkForwardConfig(
        train_months=body.train_months,
        test_months=body.test_months,
        anchored=body.anchored,
        select_by=body.select_by,
    )


def _run_job(
    job: SweepJob,
    body: WalkForwardRequest,
    grid: dict[str, list[Any]],
    settings: Settings,
    registry: RunRegistry,
) -> None:
    """Kör analysen i bakgrundstråden och sparar den i registret."""
    try:
        spec = _sweep_spec(body, settings)
        data = load_data(spec, open_lake(settings))
        result = run_walkforward(
            body.strategy,
            grid,
            data,
            _settings(body),
            config=spec.config,
            benchmark=spec.benchmark,
            start=spec.start,
            end=spec.end,
            workers=body.workers,
            progress=job.progress,
        )
        record = registry.record_walkforward(
            result, universe=spec.universe, start=spec.start, end=spec.end
        )
        with job.lock:
            job.sweep_id = record.id
            job.status = "done"
    except Exception as exc:  # felet visas i terminalen i stället för att försvinna
        with job.lock:
            job.status = "failed"
            known = type(exc).__module__.startswith("quant_terminal")
            job.error = str(exc) if known else f"{type(exc).__name__}: {exc}"
    finally:
        with job.lock:
            job.finished_at = datetime.now(UTC)


@router.post("/walkforwards", status_code=202)
def start_walkforward(request: Request, body: WalkForwardRequest) -> WalkForwardJobOut:
    """Startar en walk-forward i bakgrunden. Förloppet följs över WebSocket eller med GET."""
    settings: Settings = request.app.state.settings
    try:
        grid = _validated_grid(body)
        wf_settings = _settings(body)
        spec = _sweep_spec(body, settings)
    except (StrategyError, SweepError, WalkForwardError, HoldoutError) as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        lake = open_lake(settings)
    except RegistryError as exc:
        raise HTTPException(409, str(exc)) from exc
    # Fönstren kontrolleras före start, så att en för kort period ger 422 direkt.
    try:
        days = load_data(spec, lake).days
        windows = make_windows(days, wf_settings, start=spec.start, end=spec.end)
    except WalkForwardError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(404, str(exc)) from exc
    registry = _registry(request)
    total = len(windows) * (len(expand_grid(grid)) + 1)
    job = _jobs(request).start(body.strategy, total, kind="walkforward")
    threading.Thread(
        target=_run_job,
        args=(job, body, grid, settings, registry),
        name=f"wf-{job.id[:8]}",
        daemon=True,
    ).start()
    return _job_out(job)


@router.get("/walkforwards/jobs/{job_id}")
def walkforward_job(
    request: Request, job_id: Annotated[str, Path(pattern=JOB_PATTERN)]
) -> WalkForwardJobOut:
    """Ett walk-forward-jobbs status och förlopp."""
    job = _jobs(request).get(job_id, "walkforward")
    if job is None:
        raise HTTPException(404, f"walk-forward-jobbet {job_id} finns inte")
    return _job_out(job)


@router.websocket("/ws/walkforwards/{job_id}")
async def walkforward_progress(websocket: WebSocket, job_id: str) -> None:
    """Strömmar förloppet: progress, sedan {type: done, walkforward_id} eller error."""
    await stream_job(websocket, job_id, kind="walkforward", result_key="walkforward_id")


def _summary(wf: WalkForward) -> dict[str, Any]:
    m = wf.metrics or {}
    return {
        "id": wf.id,
        "created_at": wf.created_at.isoformat(),
        "strategy": wf.strategy,
        "snapshot": wf.snapshot,
        "windows": len(wf.windows),
        "train_months": wf.train_months,
        "test_months": wf.test_months,
        "anchored": wf.anchored,
        "select_by": wf.select_by,
        "sharpe": m.get("sharpe"),
        "cagr": m.get("cagr"),
        "efficiency": wf.efficiency,
        "distinct_params": wf.distinct_params,
        "warnings": list(wf.warnings),
    }


@router.get("/walkforwards")
def walkforwards(
    request: Request,
    strategy: Annotated[str | None, Query(pattern=STRATEGY_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[WalkForwardSummaryOut]:
    """Sparade walk-forward-analyser, nyast först."""
    found = _registry(request).list_walkforwards(strategy=strategy, limit=limit)
    return [WalkForwardSummaryOut(**_summary(wf)) for wf in found]


@router.get("/walkforwards/{wf_id}")
def walkforward_detail(
    request: Request, wf_id: Annotated[str, Path(pattern=SNAPSHOT_PATTERN)]
) -> WalkForwardDetailOut:
    """En walk-forward med alla fönster, nyckeltal utanför urvalet och kurvan."""
    registry = _registry(request)
    try:
        wf = registry.get_walkforward(wf_id)
        returns = registry.walkforward_returns(wf_id)
    except RegistryError as exc:
        raise HTTPException(404, str(exc)) from exc
    days = pd.DatetimeIndex(returns.index)
    equity = (1.0 + returns["returns"]).cumprod()
    dd = drawdown(returns["returns"])
    points = [
        WalkForwardPointOut(day=str(d.date()), equity=float(e), drawdown=float(x), window=int(w))
        for d, e, x, w in zip(days, equity, dd, returns["window"], strict=True)
        if np.isfinite(e)
    ]
    windows = [
        WindowOut(
            index=w["index"],
            train_start=w["train_start"],
            train_end=w["train_end"],
            test_start=w["test_start"],
            test_end=w["test_end"],
            params=w["params"],
            variants=w["variants"],
            failed=w["failed"],
            train_sharpe=w["train"]["sharpe"],
            train_cagr=w["train"]["cagr"],
            test_sharpe=w["test"].get("sharpe"),
            test_total_return=w["test"].get("total_return"),
            test_max_drawdown=w["test"].get("max_drawdown"),
            test_days=w["test_days"],
        )
        for w in wf.windows
    ]
    return WalkForwardDetailOut(
        **_summary(wf),
        grid=wf.grid,
        universe=wf.universe,
        start=str(wf.start) if wf.start else None,
        end=str(wf.end) if wf.end else None,
        benchmark=wf.benchmark,
        train_sharpe_mean=wf.train_sharpe_mean,
        metrics=MetricsOut(**wf.metrics),
        window_results=windows,
        equity=points,
        benchmark_equity=benchmark_equity(
            request.app.state.settings, wf.benchmark, wf.snapshot, days
        ),
        seconds=wf.seconds,
        workers=wf.workers,
        variants_tested_total=wf.variants_tested_total,
        code_hash=wf.code_hash,
        engine_hash=wf.engine_hash,
        git_commit=wf.git_commit,
    )
