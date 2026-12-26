"""Data-API: status, universum, versioner, kvalitet och priser ur datasjön.

Alla värden som hamnar i en filsökväg (snapshot-id, universumnamn) valideras mot
strikta mönster, så att de aldrig kan peka utanför datasjön eller config/.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import date, timedelta
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel

from quant_terminal.config_paths import ConfigNotFoundError
from quant_terminal.data.lake import DataLake, LakeError, SnapshotInfo
from quant_terminal.data.quotes import LOOKBACK_CALENDAR_DAYS, compute_quotes
from quant_terminal.data.sync import read_status
from quant_terminal.net import BudgetGuard, load_sources
from quant_terminal.settings import Settings
from quant_terminal.universe import Universe, UniverseError, load_universe

router = APIRouter(prefix="/api/data", tags=["data"])

SNAPSHOT_PATTERN = r"^\d{8}T\d{6}Z-[0-9a-f]{6}$"
UNIVERSE_PATTERN = r"^[a-z][a-z0-9_]{1,63}$"
TICKER_RE = re.compile(r"^[A-Z][A-Z0-9]{0,5}([.-][A-Z0-9]{1,2})?$")
MAX_TICKERS = 50

SnapshotId = Annotated[str, Path(pattern=SNAPSHOT_PATTERN, description="Id för en ögonblicksbild")]


# --- Svarsmodeller (de blir OpenAPI-schemat och TypeScript-typerna i frontend) ---


class BudgetOut(BaseModel):
    """Förbrukning för en datakälla."""

    source: str
    hour_used: int
    hour_budget: int
    day_used: int
    day_budget: int


class SnapshotOut(BaseModel):
    """En version i datasjön."""

    id: str
    created_at: str
    rows: int
    tickers: list[str]
    first_day: str | None
    last_day: str | None
    current: bool
    quality: str | None


class SyncStatusOut(BaseModel):
    """Senaste synken."""

    started_at: str
    finished_at: str
    mode: str
    universe: str
    message: str
    quality: str
    new_rows: int
    approved: bool
    snapshot: str | None
    resumed: str | None = None
    failures: dict[str, str]
    stopped_reason: str


class StatusOut(BaseModel):
    """Översikt för terminalens statusrad."""

    sync: SyncStatusOut | None
    current: SnapshotOut | None
    budget: list[BudgetOut]


class FindingOut(BaseModel):
    """Ett kvalitetsfynd."""

    check: str
    severity: str
    ticker: str
    message: str
    days: list[str]
    count: int


class QualityOut(BaseModel):
    """Kvalitetsrapport för en version."""

    snapshot: str
    status: str
    rows: int
    tickers: int
    findings: list[FindingOut]


class PriceSeries(BaseModel):
    """Dagspriser för en ticker, kolumnvis (effektivt för grafer)."""

    day: list[date]
    open: list[float | None]
    high: list[float | None]
    low: list[float | None]
    close: list[float | None]
    volume: list[float | None]


class PricesOut(BaseModel):
    """Priser för flera tickers ur en version."""

    snapshot: str
    adjusted: bool
    series: dict[str, PriceSeries]
    missing: list[str]


# --- Hjälpfunktioner ---


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _quality_status(settings: Settings, snapshot_id: str) -> str | None:
    path = settings.quality_report_dir / f"{snapshot_id}.json"
    if not path.is_file():
        return None
    status: str = json.loads(path.read_text(encoding="utf-8")).get("status")
    return status


def _snapshot_out(settings: Settings, info: SnapshotInfo, current: str | None) -> SnapshotOut:
    return SnapshotOut(
        id=info.id,
        created_at=info.created_at,
        rows=info.rows,
        tickers=list(info.tickers),
        first_day=info.first_day,
        last_day=info.last_day,
        current=info.id == current,
        quality=_quality_status(settings, info.id),
    )


def _parse_tickers(raw: str) -> list[str]:
    tickers = list(dict.fromkeys(t.strip().upper() for t in raw.split(",") if t.strip()))
    if not tickers:
        raise HTTPException(422, "ange minst en ticker, t.ex. tickers=NVDA,AMD")
    if len(tickers) > MAX_TICKERS:
        raise HTTPException(422, f"högst {MAX_TICKERS} tickers per anrop")
    invalid = [t for t in tickers if not TICKER_RE.fullmatch(t)]
    if invalid:
        raise HTTPException(422, f"ogiltiga tickers: {', '.join(invalid)}")
    return tickers


# --- Endpoints ---


@router.get("/status")
def status(request: Request) -> StatusOut:
    """Senaste synk, gällande version och budgetförbrukning."""
    settings = _settings(request)
    lake = DataLake(settings.lake_dir)
    current = lake.current()
    raw = read_status(settings.sync_status_path)
    sources = load_sources()
    budget = BudgetGuard(settings.budget_db_path)
    return StatusOut(
        sync=SyncStatusOut.model_validate(raw) if raw else None,
        current=_snapshot_out(settings, lake.info(current), current) if current else None,
        budget=[
            BudgetOut(**budget.usage(sources.get(name)).__dict__)
            for name in sorted(sources.by_name)
        ],
    )


@router.get("/universe/{name}")
def universe(name: Annotated[str, Path(pattern=UNIVERSE_PATTERN)]) -> Universe:
    """Ett universum: bolag, referenser och källor."""
    try:
        return load_universe(name)
    except (UniverseError, ConfigNotFoundError) as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/snapshots")
def snapshots(request: Request) -> list[SnapshotOut]:
    """Alla versioner, nyast först."""
    settings = _settings(request)
    lake = DataLake(settings.lake_dir)
    current = lake.current()
    return [_snapshot_out(settings, s, current) for s in reversed(lake.snapshots())]


@router.get("/quality/{snapshot}")
def quality(request: Request, snapshot: SnapshotId) -> QualityOut:
    """Sparad kvalitetsrapport för en version."""
    path = _settings(request).quality_report_dir / f"{snapshot}.json"
    if not path.is_file():
        raise HTTPException(404, f"ingen kvalitetsrapport för {snapshot}")
    return QualityOut.model_validate_json(path.read_text(encoding="utf-8"))


class QuoteOut(BaseModel):
    """En rad i bevakningslistan. Avkastningar som andelar (0,1 = 10 %), null om historik saknas."""

    ticker: str
    name: str
    group: str  # bolag, bransch eller marknad
    last_day: str
    last: float
    change_1d: float | None
    ret_1m: float | None
    ret_3m: float | None
    ret_1y: float | None
    ret_ytd: float | None
    high_52w: float | None
    low_52w: float | None
    from_high_52w: float | None
    volume_20d: float | None
    stale: bool


class QuotesOut(BaseModel):
    """Bevakningslistan för ett universum, ur en version av datasjön."""

    snapshot: str
    universe: str
    as_of: str | None
    quotes: list[QuoteOut]
    missing: list[str]


@router.get("/quotes")
def quotes(
    request: Request,
    universe: Annotated[str, Query(pattern=UNIVERSE_PATTERN)] = "us_semiconductors",
    snapshot: Annotated[str | None, Query(pattern=SNAPSHOT_PATTERN)] = None,
) -> QuotesOut:
    """Senaste kurs, avkastning (1D, 1M, 3M, 1Y, i år) och 52-veckorsintervall per ticker.

    Justerade priser. Perioder i handelsdagar: 1M = 21, 3M = 63, 1Y = 252.
    """
    try:
        u = load_universe(universe)
    except (UniverseError, ConfigNotFoundError) as exc:
        raise HTTPException(404, str(exc)) from exc
    lake = DataLake(_settings(request).lake_dir)
    snapshot_id = snapshot or lake.current()
    if snapshot_id is None:
        raise HTTPException(404, "datasjön har ingen godkänd version än. Kör: qt data sync")
    try:
        latest = lake.latest_day_by_ticker(snapshot_id)
        start = max(latest.values()) - timedelta(days=LOOKBACK_CALENDAR_DAYS) if latest else None
        df = lake.prices(u.all_tickers, start, None, adjusted=True, snapshot=snapshot_id)
    except LakeError as exc:
        raise HTTPException(404, str(exc)) from exc
    groups = {m.ticker: ("bolag", m.name) for m in u.members}
    groups |= {b.ticker: (b.role, b.name) for b in u.benchmarks}
    by_ticker = {q.ticker: q for q in compute_quotes(df)}
    rows = [
        QuoteOut(
            name=groups[t][1],
            group=groups[t][0],
            **{k: v for k, v in asdict(by_ticker[t]).items() if k != "last_day"},
            last_day=str(by_ticker[t].last_day),
        )
        for t in u.all_tickers
        if t in by_ticker
    ]
    as_of = max((r.last_day for r in rows), default=None)
    return QuotesOut(
        snapshot=snapshot_id,
        universe=universe,
        as_of=as_of,
        quotes=rows,
        missing=[t for t in u.all_tickers if t not in by_ticker],
    )


@router.get("/prices")
def prices(
    request: Request,
    *,
    tickers: Annotated[str, Query(description="Kommaseparerade tickers, t.ex. NVDA,AMD")],
    start: date | None = None,
    end: date | None = None,
    adjusted: bool = True,
    snapshot: Annotated[str | None, Query(pattern=SNAPSHOT_PATTERN)] = None,
) -> PricesOut:
    """Dagspriser ur senaste godkända version (eller angiven `snapshot`).

    Med `adjusted=true` (standard) är priserna justerade för splittar och utdelningar
    och volymen för splittar, relativt versionens sista dag.
    """
    wanted = _parse_tickers(tickers)
    if start and end and start > end:
        raise HTTPException(422, "start måste vara före eller lika med end")
    lake = DataLake(_settings(request).lake_dir)
    snapshot_id = snapshot or lake.current()
    if snapshot_id is None:
        raise HTTPException(404, "datasjön har ingen godkänd version än. Kör: qt data sync")
    try:
        df = lake.prices(wanted, start, end, adjusted=adjusted, snapshot=snapshot_id)
    except LakeError as exc:
        raise HTTPException(404, str(exc)) from exc

    prefix = "adj_" if adjusted else ""
    series: dict[str, PriceSeries] = {}
    for ticker, g in df.groupby("ticker", sort=False):
        cols: dict[str, Any] = {"day": list(g["day"])}
        for col in ("open", "high", "low", "close", "volume"):
            values = g[f"{prefix}{col}"].to_numpy(dtype=np.float64)
            # Icke-ändliga värden (t.ex. vid pris 0) blir null, eftersom JSON inte tillåter NaN.
            cols[col] = [round(float(v), 6) if np.isfinite(v) else None for v in values]
        series[str(ticker)] = PriceSeries(**cols)
    return PricesOut(
        snapshot=snapshot_id,
        adjusted=adjusted,
        series={t: series[t] for t in wanted if t in series},
        missing=[t for t in wanted if t not in series],
    )
