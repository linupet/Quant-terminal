"""Synk: hämta, kontrollera, skriv ögonblicksbild och godkänn om datan är bra.

Flödet för en synk:
1. Avgör startdatum per ticker: dagen efter senast godkända dag, eller hela historiken.
2. Hämtar från Tiingo. Fel för enskilda tickers stoppar inte de övriga. Tar budgeten slut
   hämtas resten vid nästa synk.
3. Skriver en ny ögonblicksbild om något nytt har kommit in.
4. Kontrollerar mot Yahoo (kan stängas av). Fel hos Yahoo stoppar aldrig något.
5. Kör kvalitetskontrollerna och godkänner bara om utfallet inte är rött.
6. Sparar en statusfil i JSON som `qt data status` och terminalen läser.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from quant_terminal.data.lake import DataLake, SnapshotInfo
from quant_terminal.data.models import DailyBar
from quant_terminal.data.quality import (
    QualityConfig,
    QualityReport,
    SessionsFn,
    Status,
    evaluate_and_approve,
    nyse_sessions,
)
from quant_terminal.data.tiingo import TiingoAdapter
from quant_terminal.data.yahoo import YahooControl
from quant_terminal.net import BudgetGuard, Sources
from quant_terminal.universe import Universe

log = logging.getLogger("quant_terminal.data.sync")

CONTROL_WINDOW_DAYS = 45


@dataclass
class SyncResult:
    """Utfallet av en synk. Sparas som statusfil."""

    started_at: str
    finished_at: str = ""
    universe: str = ""
    mode: str = "inkrementell"
    snapshot: str | None = None
    resumed: str | None = None
    approved: bool = False
    current: str | None = None
    quality: str = ""
    quality_summary: str = ""
    tickers_requested: int = 0
    tickers_ok: int = 0
    new_rows: int = 0
    failures: dict[str, str] = field(default_factory=dict)
    stopped_reason: str = ""
    control_summary: str = ""
    message: str = ""

    @property
    def ok(self) -> bool:
        """Sant om synken inte gav en röd (ej godkänd) version."""
        return self.quality != Status.RED.value

    def format(self) -> str:
        """Sammanfattning för kommandoraden."""
        lines = [
            f"Synk ({self.mode}) av {self.universe}: {self.message}",
            f"  Hämtade: {self.tickers_ok}/{self.tickers_requested} tickers, "
            f"{self.new_rows} nya rader",
        ]
        if self.resumed:
            lines.append(f"  Återupptog okontrollerad version: {self.resumed}")
        if self.snapshot:
            state = "godkänd" if self.approved else "INTE godkänd"
            lines.append(f"  Ny version: {self.snapshot} ({state}, kvalitet {self.quality})")
        lines.append(f"  Gällande version (CURRENT): {self.current or 'ingen'}")
        if self.control_summary:
            lines.append(f"  {self.control_summary}")
        lines.extend(f"  Ej hämtad: {t}: {m}" for t, m in sorted(self.failures.items()))
        if self.stopped_reason:
            lines.append(f"  Avbruten: {self.stopped_reason}")
        if self.quality_summary:
            lines.append(self.quality_summary)
        return "\n".join(lines)


def bars_by_ticker(df: pd.DataFrame) -> dict[str, list[DailyBar]]:
    """Gör om rader ur datasjön till adapterns format, per ticker."""
    out: dict[str, list[DailyBar]] = {}
    for ticker, g in df.sort_values(["ticker", "day"]).groupby("ticker", sort=True):
        out[str(ticker)] = [
            DailyBar(
                day=r.day,
                open=r.open,
                high=r.high,
                low=r.low,
                close=r.close,
                volume=r.volume,
                div_cash=r.div_cash,
                split_factor=r.split_factor,
            )
            for r in g.itertuples(index=False)
        ]
    return out


def write_status(path: Path, result: SyncResult) -> None:
    """Skriver statusfilen atomiskt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    tmp.write_text(json.dumps(asdict(result), indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_status(path: Path) -> dict[str, object] | None:
    """Läser statusfilen, eller None om ingen synk har körts."""
    if not path.is_file():
        return None
    data: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return data


def run_sync(
    *,
    universe: Universe,
    lake: DataLake,
    tiingo: TiingoAdapter,
    sources: Sources,
    budget: BudgetGuard,
    report_dir: Path,
    status_path: Path,
    quality_config: QualityConfig | None = None,
    yahoo: YahooControl | None = None,
    full: bool = False,
    sessions: SessionsFn = nyse_sessions,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> SyncResult:
    """Kör en hel synk och sparar statusfilen. Se modulens beskrivning för flödet."""
    result = SyncResult(
        started_at=now().isoformat(timespec="seconds"),
        universe=universe.name,
        mode="full" if full else "inkrementell",
        tickers_requested=len(universe.all_tickers),
    )
    try:
        _sync(
            result,
            universe=universe,
            lake=lake,
            tiingo=tiingo,
            report_dir=report_dir,
            quality_config=quality_config,
            yahoo=yahoo,
            full=full,
            sessions=sessions,
        )
    except BaseException as exc:
        result.message = (
            "avbruten av användaren" if isinstance(exc, KeyboardInterrupt) else f"avbruten: {exc!r}"
        )
        raise
    finally:
        result.current = lake.current()
        result.finished_at = now().isoformat(timespec="seconds")
        write_status(status_path, result)
        usage = budget.usage(sources.get("tiingo"))
        log.info(
            "Synk klar: %s (Tiingo-budget %d/%d)",
            result.message,
            usage.hour_used,
            usage.hour_budget,
        )
    return result


def find_resumable(lake: DataLake, report_dir: Path) -> SnapshotInfo | None:
    """En okontrollerad version som kan återupptas efter ett avbrott, eller None.

    Okontrollerad betyder att ingen kvalitetsrapport finns (röda versioner har en rapport
    och återupptas aldrig). Versionen får bara ersätta CURRENT om den är nyare, eller
    innehåller alla tickers i CURRENT och minst lika sena dagar (#32).
    """
    current_id = lake.current()
    current = lake.info(current_id) if current_id else None
    for snap in reversed(lake.snapshots()):
        if snap.id == current_id or (report_dir / f"{snap.id}.json").exists():
            continue
        if current is None or datetime.fromisoformat(snap.created_at) > datetime.fromisoformat(
            current.created_at
        ):
            return snap
        if set(snap.tickers) >= set(current.tickers) and (snap.last_day or "") >= (
            current.last_day or ""
        ):
            return snap
    return None


def evaluate_snapshot(
    lake: DataLake,
    snapshot: SnapshotInfo,
    *,
    universe: Universe,
    report_dir: Path,
    quality_config: QualityConfig | None,
    yahoo: YahooControl | None,
    sessions: SessionsFn = nyse_sessions,
) -> tuple[QualityReport, str]:
    """Kontrollerar en version mot Yahoo och kvalitetsreglerna, och godkänner om den inte är röd.

    Kräver inga anrop mot Tiingo. Returnerar (kvalitetsrapport, sammanfattning av Yahoo-kontrollen).
    """
    control = None
    control_summary = ""
    if yahoo is not None:
        log.info(
            "Kontroll mot Yahoo för %d tickers (minst 1 s mellan anrop)...", len(snapshot.tickers)
        )
        recent = lake.prices(
            start=date.fromisoformat(snapshot.last_day or "1900-01-01")
            - timedelta(days=CONTROL_WINDOW_DAYS + 10),
            adjusted=False,
            snapshot=snapshot.id,
        )
        control = yahoo.check_many(bars_by_ticker(recent), window_days=CONTROL_WINDOW_DAYS)
        control_summary = control.format().splitlines()[0]
    log.info("Kvalitetskontroller för %s...", snapshot.id)
    report = evaluate_and_approve(
        lake,
        snapshot.id,
        report_dir,
        universe_tickers=universe.all_tickers,
        control=control,
        config=quality_config,
        sessions=sessions,
    )
    return report, control_summary


def _apply_report(result: SyncResult, report: QualityReport, control_summary: str) -> None:
    result.quality = report.status.value
    result.quality_summary = report.format()
    result.control_summary = control_summary
    result.approved = report.status is not Status.RED


def _sync(
    result: SyncResult,
    *,
    universe: Universe,
    lake: DataLake,
    tiingo: TiingoAdapter,
    report_dir: Path,
    quality_config: QualityConfig | None,
    yahoo: YahooControl | None,
    full: bool,
    sessions: SessionsFn,
) -> None:
    # 1. Återuppta en avbruten synk: kontrollera det som redan är hämtat i stället för att
    #    hämta om det (#32).
    pending = None if full else find_resumable(lake, report_dir)
    if pending is not None:
        log.info(
            "Återupptar okontrollerad version %s (%d rader, %d tickers) utan nya Tiingo-anrop.",
            pending.id,
            pending.rows,
            len(pending.tickers),
        )
        result.resumed = pending.id
        report, summary = evaluate_snapshot(
            lake,
            pending,
            universe=universe,
            report_dir=report_dir,
            quality_config=quality_config,
            yahoo=yahoo,
            sessions=sessions,
        )
        _apply_report(result, report, summary)

    # 2. Hämta nya dagar från Tiingo.
    latest: Mapping[str, date] = {} if full else lake.latest_day_by_ticker()
    start_by_ticker = {t: d + timedelta(days=1) for t, d in latest.items()}
    log.info("Hämtar från Tiingo: %d tickers (%s).", len(universe.all_tickers), result.mode)
    summary_fetch = tiingo.fetch_many(universe.all_tickers, start_by_ticker)
    result.stopped_reason = summary_fetch.stopped_reason
    result.failures = {r.ticker: f"{r.status}: {r.message}" for r in summary_fetch.failed}
    result.tickers_ok = sum(1 for r in summary_fetch.results if r.ok)
    new_bars = {r.ticker: list(r.bars) for r in summary_fetch.results if r.bars}
    result.new_rows = sum(len(b) for b in new_bars.values())

    if not new_bars:
        if pending is not None:
            result.message = (
                "återupptagen version godkänd, inga nya dagar"
                if result.approved
                else "återupptagen version INTE godkänd (röda kvalitetsfynd)"
            )
        elif lake.current() is not None:
            result.message = "inga nya dagar, gällande version oförändrad"
        else:
            result.message = "ingen data hämtades, datasjön är fortfarande tom"
            result.quality = Status.RED.value
        return

    # 3. Ny version, kontroll och godkännande.
    info = lake.write_snapshot(new_bars, note=f"synk {result.mode}: {result.new_rows} nya rader")
    result.snapshot = info.id
    log.info("Skrev version %s (%d rader). Kontrollerar...", info.id, info.rows)
    report, summary = evaluate_snapshot(
        lake,
        info,
        universe=universe,
        report_dir=report_dir,
        quality_config=quality_config,
        yahoo=yahoo,
        sessions=sessions,
    )
    _apply_report(result, report, summary)
    result.message = (
        "ny version godkänd" if result.approved else "ny version INTE godkänd (röda kvalitetsfynd)"
    )


# --- Schemaläggning ---


def should_run(now: datetime, last_run: datetime, at: time, tz: ZoneInfo) -> bool:
    """Ska en schemalagd synk köras nu?

    Kör när den lokala klockan har passerat `at` och ingen synk har startats sedan dess.
    Har datorn sovit över tiden körs synken så snart den vaknar. Ett misslyckat försök
    görs inte om förrän nästa dygn, så att ett fel inte bränner budget i en loop.
    """
    local_now = now.astimezone(tz)
    scheduled_today = datetime.combine(local_now.date(), at, tzinfo=tz)
    due = scheduled_today if local_now >= scheduled_today else scheduled_today - timedelta(days=1)
    return last_run.astimezone(tz) < due


def schedule_loop(
    run: Callable[[], object],
    last_run: Callable[[], datetime | None],
    *,
    at: time,
    tz: ZoneInfo,
    sleep: Callable[[float], None],
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    check_every: float = 300.0,
    max_checks: int | None = None,
) -> None:
    """Kontrollerar var `check_every` sekund om en synk ska köras.

    Den allra första synken körs aldrig automatiskt. Den ska startas manuellt med
    `qt data sync`, så att man ser vad som händer och hur mycket budget som används.
    """
    checks = 0
    waiting_logged = False
    while max_checks is None or checks < max_checks:
        checks += 1
        previous = last_run()
        if previous is None:
            if not waiting_logged:
                log.info("Väntar på första manuella synken (qt data sync).")
                waiting_logged = True
        elif should_run(now(), previous, at, tz):
            log.info("Schemalagd synk startar.")
            try:
                run()
            except Exception:
                log.exception("Schemalagd synk misslyckades. Nytt försök nästa dygn.")
        sleep(check_every)
