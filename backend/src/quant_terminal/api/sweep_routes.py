"""Parametersvep från terminalen: jobb i bakgrunden med förlopp över WebSocket.

Ett svep startas med `POST /api/sweeps` och körs i en egen tråd (som i sin tur
använder alla kärnor). Förloppet strömmas över `/api/ws/sweeps/{jobb}`. När svepet
är klart sparas det i körregistret precis som `qt bt sweep`, och resultattabellen
hämtas med `GET /api/sweeps/{svep}`. Bara ett svep körs åt gången.

WebSocket kräver samma ursprung som terminalen (api/security.py, #54).
"""

from __future__ import annotations

import asyncio
import math
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from quant_terminal.api.backtest_routes import (
    STRATEGY_PATTERN,
    TICKER_PATTERN,
    ParamScalar,
    _registry,
)
from quant_terminal.api.data_routes import SNAPSHOT_PATTERN, UNIVERSE_PATTERN
from quant_terminal.backtest.registry import RegistryError, RunRegistry, load_data
from quant_terminal.backtest.runner import RunSpec
from quant_terminal.backtest.service import build_spec, open_lake, validation_policy
from quant_terminal.backtest.strategy import StrategyError, get_strategy
from quant_terminal.backtest.sweep import METRIC_COLUMNS, SweepError, expand_grid, run_sweep
from quant_terminal.backtest.validation import HoldoutError, apply_holdout
from quant_terminal.settings import Settings

router = APIRouter(prefix="/api", tags=["svep"])

JOB_PATTERN = r"^[0-9a-f]{32}$"
KEEP_JOBS = 20
POLL_SECONDS = 0.2


# --- Modeller ---


class SweepRequest(BaseModel):
    """Ett svep: rutnät av parametrar plus fasta parametrar och motorinställningar."""

    strategy: str = Field(pattern=STRATEGY_PATTERN, examples=["momentum"])
    grid: dict[str, list[ParamScalar]] = Field(
        min_length=1, examples=[{"lookback": [126, 189, 252], "top_n": [3, 5, 8]}]
    )
    params: dict[str, ParamScalar] = Field(default_factory=dict)
    universe: str = Field(default="us_semiconductors", pattern=UNIVERSE_PATTERN)
    snapshot: str | None = Field(default=None, pattern=SNAPSHOT_PATTERN)
    start: date | None = None
    end: date | None = None
    delay_days: int = Field(default=1, ge=1, le=20)
    commission_bps: float = Field(default=1.0, ge=0, le=1000)
    slippage_bps: float = Field(default=5.0, ge=0, le=1000)
    max_gross: float = Field(default=1.0, gt=0, le=10)
    allow_short: bool = False
    benchmark: str | None = Field(default="SMH", pattern=TICKER_PATTERN)
    workers: int | None = Field(default=None, ge=1, le=64)


class SweepJobOut(BaseModel):
    """Ett svep som körs eller har körts."""

    id: str
    strategy: str
    status: str  # running, done, failed
    done: int
    total: int
    started_at: str
    finished_at: str | None
    sweep_id: str | None
    error: str | None


class SweepSummaryOut(BaseModel):
    """Ett sparat svep."""

    id: str
    created_at: str
    strategy: str
    snapshot: str
    variants: int
    failed: int
    seconds: float
    workers: int
    variants_tested_total: int
    best: dict[str, Any] | None
    warnings: list[str]


class SweepRowOut(BaseModel):
    """En variant i resultattabellen. Odefinierade nyckeltal är null."""

    variant: int
    params: dict[str, ParamScalar]
    metrics: dict[str, float | None]
    error: str | None


class SweepDetailOut(SweepSummaryOut):
    """Ett sparat svep med hela resultattabellen."""

    grid: dict[str, Any]
    engine_config: dict[str, Any]
    start: str | None
    end: str | None
    rows: list[SweepRowOut]


# --- Jobb ---


@dataclass
class SweepJob:
    id: str
    strategy: str
    total: int
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    done: int = 0
    status: str = "running"
    finished_at: datetime | None = None
    sweep_id: str | None = None  # resultatets id: ett svep eller en walk-forward
    error: str | None = None
    kind: str = "sweep"  # "sweep" eller "walkforward" (#72)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def progress(self, done: int, total: int) -> None:
        with self.lock:
            self.done, self.total = done, total

    def snapshot(self) -> SweepJobOut:
        with self.lock:
            return SweepJobOut(
                id=self.id,
                strategy=self.strategy,
                status=self.status,
                done=self.done,
                total=self.total,
                started_at=self.started_at.isoformat(),
                finished_at=self.finished_at.isoformat() if self.finished_at else None,
                sweep_id=self.sweep_id,
                error=self.error,
            )


class SweepJobs:
    """Svep och walk-forward som körs eller har körts i processen. Ett tungt jobb åt gången."""

    def __init__(self) -> None:
        self.jobs: dict[str, SweepJob] = {}
        self.lock = threading.Lock()

    def get(self, job_id: str, kind: str = "sweep") -> SweepJob | None:
        with self.lock:
            job = self.jobs.get(job_id)
            return job if job is not None and job.kind == kind else None

    def start(self, strategy: str, total: int, kind: str = "sweep") -> SweepJob:
        with self.lock:
            running = [j for j in self.jobs.values() if j.status == "running"]
            if running:
                what = "ett svep" if running[0].kind == "sweep" else "en walk-forward"
                msg = f"{what} körs redan. Vänta tills det är klart."
                raise HTTPException(409, msg)
            job = SweepJob(id=uuid.uuid4().hex, strategy=strategy, total=total, kind=kind)
            self.jobs[job.id] = job
            for old in list(self.jobs)[:-KEEP_JOBS]:
                del self.jobs[old]
            return job


def _jobs(request: Request) -> SweepJobs:
    jobs: SweepJobs | None = getattr(request.app.state, "sweep_jobs", None)
    if jobs is None:
        jobs = request.app.state.sweep_jobs = SweepJobs()
    return jobs


def _run_job(
    job: SweepJob,
    body: SweepRequest,
    grid: dict[str, list[Any]],
    settings: Settings,
    registry: RunRegistry,
) -> None:
    """Kör svepet i bakgrundstråden och sparar det i registret."""
    try:
        spec = _sweep_spec(body, settings)
        data = load_data(spec, open_lake(settings))
        result = run_sweep(
            body.strategy,
            grid,
            data,
            config=spec.config,
            benchmark=spec.benchmark,
            workers=body.workers,
            start=spec.trading_start,
            progress=job.progress,
        )
        sweep = registry.record_sweep(
            result, universe=spec.universe, start=spec.start, end=spec.end
        )
        with job.lock:
            job.sweep_id = sweep.id
            job.status = "done"
    except Exception as exc:  # felet visas i terminalen i stället för att försvinna
        with job.lock:
            job.status = "failed"
            known = type(exc).__module__.startswith("quant_terminal")
            job.error = str(exc) if known else f"{type(exc).__name__}: {exc}"
    finally:
        with job.lock:
            job.finished_at = datetime.now(UTC)


def _sweep_spec(body: SweepRequest, settings: Settings) -> RunSpec:
    """Specifikationen för svepet, som alltid slutar före testperioden."""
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
    )
    return apply_holdout(spec, validation_policy(settings))


def _validated_grid(body: SweepRequest) -> dict[str, list[Any]]:
    """Rutnätet med värden kontrollerade mot strategins parametrar, och fasta parametrar inlagda."""
    strategy = get_strategy(body.strategy)
    known = {p.name: p for p in strategy.params}
    unknown = sorted((set(body.grid) | set(body.params)) - set(known))
    if unknown:
        names = ", ".join(known)
        msg = f"{strategy.name}: okända parametrar {', '.join(unknown)} (tillgängliga: {names})"
        raise StrategyError(msg)
    overlap = sorted(set(body.grid) & set(body.params))
    if overlap:
        msg = f"{', '.join(overlap)} anges både som fast parameter och i rutnätet"
        raise SweepError(msg)
    grid: dict[str, list[Any]] = {}
    for name, values in body.grid.items():
        if not values:
            msg = f"parametern {name} har inga värden"
            raise SweepError(msg)
        grid[name] = [known[name].coerce(v) for v in values]
    for name, value in body.params.items():
        grid[name] = [known[name].coerce(value)]
    expand_grid(grid)  # kontrollerar antalet varianter
    return grid


# --- Endpoints ---


@router.post("/sweeps", status_code=202)
def start_sweep(request: Request, body: SweepRequest) -> SweepJobOut:
    """Startar ett svep i bakgrunden. Förloppet följs över WebSocket eller med GET."""
    settings: Settings = request.app.state.settings
    try:
        grid = _validated_grid(body)
    except (StrategyError, SweepError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if body.start and body.end and body.start > body.end:
        raise HTTPException(422, "start måste vara före eller lika med end")
    try:
        _sweep_spec(body, settings)  # svep får aldrig nå testperioden (#71)
    except HoldoutError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        open_lake(settings)
    except RegistryError as exc:
        raise HTTPException(409, str(exc)) from exc
    registry = _registry(request)
    total = math.prod(len(set(v)) for v in grid.values())
    job = _jobs(request).start(body.strategy, total)
    threading.Thread(
        target=_run_job,
        args=(job, body, grid, settings, registry),
        name=f"svep-{job.id[:8]}",
        daemon=True,
    ).start()
    return job.snapshot()


@router.get("/sweeps/jobs/{job_id}")
def sweep_job(request: Request, job_id: Annotated[str, Path(pattern=JOB_PATTERN)]) -> SweepJobOut:
    """Ett svepjobbs status och förlopp."""
    job = _jobs(request).get(job_id)
    if job is None:
        raise HTTPException(404, f"svepjobbet {job_id} finns inte")
    return job.snapshot()


@router.websocket("/ws/sweeps/{job_id}")
async def sweep_progress(websocket: WebSocket, job_id: str) -> None:
    """Strömmar förloppet: {type: progress, done, total}, sedan {type: done} eller {type: error}."""
    await stream_job(websocket, job_id, kind="sweep", result_key="sweep_id")


async def stream_job(websocket: WebSocket, job_id: str, *, kind: str, result_key: str) -> None:
    """Strömmar ett jobbs förlopp. Används av både svep och walk-forward."""
    jobs: SweepJobs | None = getattr(websocket.app.state, "sweep_jobs", None)
    job = jobs.get(job_id, kind) if jobs else None
    await websocket.accept()
    if job is None:
        what = "svepjobbet" if kind == "sweep" else "walk-forward-jobbet"
        await websocket.send_json({"type": "error", "message": f"{what} {job_id} finns inte"})
        await websocket.close()
        return
    last: tuple[int, int, str] | None = None
    try:
        while True:
            state = job.snapshot()
            key = (state.done, state.total, state.status)
            if key != last:
                last = key
                await websocket.send_json({"type": "progress", **_progress(state, result_key)})
            if state.status == "done":
                await websocket.send_json({"type": "done", result_key: state.sweep_id})
                break
            if state.status == "failed":
                await websocket.send_json({"type": "error", "message": state.error})
                break
            await asyncio.sleep(POLL_SECONDS)
        await websocket.close()
    except WebSocketDisconnect:
        return  # terminalen stängde panelen; svepet fortsätter


def _progress(state: SweepJobOut, result_key: str) -> dict[str, Any]:
    body = state.model_dump()
    if result_key != "sweep_id":
        body[result_key] = body.pop("sweep_id")
    return body


def _summary(s: Any) -> dict[str, Any]:
    return {
        "id": s.id,
        "created_at": s.created_at.isoformat(),
        "strategy": s.strategy,
        "snapshot": s.snapshot,
        "variants": s.variants,
        "failed": s.failed,
        "seconds": s.seconds,
        "workers": s.workers,
        "variants_tested_total": s.variants_tested_total,
        "best": s.best,
        "warnings": list(s.warnings),
    }


@router.get("/sweeps")
def sweeps(request: Request, limit: int = 50) -> list[SweepSummaryOut]:
    """Sparade svep, nyast först."""
    registry = _registry(request)
    found = registry.list_sweeps(limit=max(1, min(limit, 500)))
    return [SweepSummaryOut(**_summary(s)) for s in found]


def _finite(x: Any) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


@router.get("/sweeps/{sweep_id}")
def sweep_detail(
    request: Request, sweep_id: Annotated[str, Path(pattern=SNAPSHOT_PATTERN)]
) -> SweepDetailOut:
    """Ett sparat svep med hela resultattabellen."""
    registry = _registry(request)
    try:
        s = registry.get_sweep(sweep_id)
        table = registry.sweep_results(sweep_id)
    except RegistryError as exc:
        raise HTTPException(404, str(exc)) from exc
    rows = [
        SweepRowOut(
            variant=int(r["variant"]),
            params=r["params"],
            metrics={k: _finite(r.get(k)) for k in (*METRIC_COLUMNS, "days")},
            error=r["error"] if isinstance(r["error"], str) else None,
        )
        for r in table.to_dict("records")
    ]
    return SweepDetailOut(
        **_summary(s),
        grid=s.grid,
        engine_config=s.engine_config,
        start=str(s.start) if s.start else None,
        end=str(s.end) if s.end else None,
        rows=rows,
    )
