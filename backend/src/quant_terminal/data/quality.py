"""Kvalitetskontroller av en ögonblicksbild i datasjön.

Varje kontroll ger fynd med nivån röd eller gul:
- **röd** (`FEL`): data som skulle ge felaktiga backtester. Versionen godkänns inte.
- **gul** (`VARNING`): kan vara verkligt men ska granskas. Versionen godkänns ändå.

Kända och verkliga händelser kan kvitteras i config/quality.toml, med en motivering.
Rapporten sparas per version i data/state/quality/<snapshot>.json.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import date
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Self

import exchange_calendars as xc
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from quant_terminal.config_paths import find_config_dir
from quant_terminal.data.lake import DataLake
from quant_terminal.data.yahoo import ControlReport, DeviationKind

SPLIT_RATIOS = (2.0, 3.0, 4.0, 5.0, 8.0, 10.0, 20.0)
MAX_EXAMPLES = 5


class Severity(StrEnum):
    """Hur allvarligt ett fynd är."""

    ERROR = "röd"
    WARNING = "gul"


class Check(StrEnum):
    """Vilken kontroll som gav fyndet."""

    MISSING_DAYS = "saknade handelsdagar"
    STALE = "slutar före övriga"
    EXTREME_RETURN = "extrem dagsavkastning"
    BAD_PRICE = "ogiltigt pris"
    OHLC = "inkonsekvent OHLC"
    MISSING_SPLIT = "möjlig split saknas"
    CONTROL_DEVIATION = "avvikelse mot kontrollkälla"
    MISSING_TICKER = "ticker saknas helt"


class Status(StrEnum):
    """Samlat utfall för en version."""

    GREEN = "grön"
    YELLOW = "gul"
    RED = "röd"


@dataclass(frozen=True)
class Finding:
    """Ett fynd. `days` innehåller några exempel om fyndet gäller många dagar."""

    check: Check
    severity: Severity
    ticker: str
    message: str
    days: tuple[str, ...] = ()
    count: int = 1


class Acknowledged(BaseModel):
    """En kvitterad händelse i config/quality.toml."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ticker: str
    day: date
    check: Check
    reason: str = Field(min_length=10)


class QualityConfig(BaseModel):
    """Trösklar och kvitteringar."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_daily_return: float = Field(default=0.40, gt=0)
    split_ratio_tolerance: float = Field(default=0.03, gt=0, lt=0.2)
    gap_check_from: date = date(2000, 1, 1)
    control_tolerance: float = Field(default=0.005, gt=0)
    acknowledged: tuple[Acknowledged, ...] = ()

    @classmethod
    def load(cls, path: Path | None = None) -> Self:
        """Läser config/quality.toml."""
        path = path or find_config_dir(subdir="quality.toml")
        try:
            return cls.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
        except (tomllib.TOMLDecodeError, ValidationError) as exc:
            msg = f"{path}: ogiltig kvalitetskonfiguration: {exc}"
            raise ValueError(msg) from exc

    def is_acknowledged(self, ticker: str, day: date, check: Check) -> bool:
        """Sant om händelsen är kvitterad."""
        return any(
            a.ticker == ticker and a.day == day and a.check == check for a in self.acknowledged
        )


@dataclass
class QualityReport:
    """Alla fynd för en version och det samlade utfallet."""

    snapshot: str
    findings: list[Finding] = field(default_factory=list)
    tickers: int = 0
    rows: int = 0

    @property
    def status(self) -> Status:
        """Röd om något fynd är rött, gul om något är gult, annars grön."""
        severities = {f.severity for f in self.findings}
        if Severity.ERROR in severities:
            return Status.RED
        if Severity.WARNING in severities:
            return Status.YELLOW
        return Status.GREEN

    def format(self) -> str:
        """Rapport i textform, röda fynd först."""
        lines = [
            f"Kvalitet för {self.snapshot}: {self.status.upper()} "
            f"({self.rows} rader, {self.tickers} tickers, "
            f"{sum(f.severity is Severity.ERROR for f in self.findings)} röda, "
            f"{sum(f.severity is Severity.WARNING for f in self.findings)} gula)"
        ]
        order = {Severity.ERROR: 0, Severity.WARNING: 1}
        for f in sorted(self.findings, key=lambda f: (order[f.severity], f.ticker, f.check)):
            examples = (
                f" [{', '.join(f.days)}{' …' if f.count > len(f.days) else ''}]" if f.days else ""
            )
            lines.append(f"  {f.severity:<4} {f.ticker:<6} {f.check}: {f.message}{examples}")
        return "\n".join(lines)

    def to_json(self) -> str:
        """Rapporten som JSON, för lagring och för terminalen."""
        return json.dumps(
            {
                "snapshot": self.snapshot,
                "status": self.status,
                "rows": self.rows,
                "tickers": self.tickers,
                "findings": [asdict(f) for f in self.findings],
            },
            indent=2,
            ensure_ascii=False,
        )


SessionsFn = Callable[[date, date], list[date]]


@lru_cache(maxsize=1)
def _nyse_calendar() -> xc.ExchangeCalendar:
    return xc.get_calendar("XNYS", start="1962-01-02")


def nyse_sessions(start: date, end: date) -> list[date]:
    """NYSE:s handelsdagar mellan två datum (inklusive). Kalendern täcker 1962 och framåt."""
    calendar = _nyse_calendar()
    first, last = calendar.first_session.date(), calendar.last_session.date()
    start, end = max(start, first), min(end, last)
    if start > end:
        return []
    return [ts.date() for ts in calendar.sessions_in_range(start.isoformat(), end.isoformat())]


def _examples(days: Iterable[date]) -> tuple[str, ...]:
    return tuple(d.isoformat() for d in sorted(days)[:MAX_EXAMPLES])


class _Checker:
    def __init__(self, config: QualityConfig, report: QualityReport) -> None:
        self.config = config
        self.report = report

    def add(
        self, check: Check, severity: Severity, ticker: str, message: str, days: Iterable[date] = ()
    ) -> None:
        days = list(days)
        remaining = [d for d in days if not self.config.is_acknowledged(ticker, d, check)]
        if days and not remaining:
            return  # allt kvitterat
        self.report.findings.append(
            Finding(check, severity, ticker, message, _examples(remaining), max(1, len(remaining)))
        )


def run_checks(
    snapshot_id: str,
    prices: pd.DataFrame,
    *,
    universe_tickers: Iterable[str] = (),
    control: ControlReport | None = None,
    config: QualityConfig | None = None,
    sessions: SessionsFn = nyse_sessions,
) -> QualityReport:
    """Kör alla kontroller på justerade priser ur en ögonblicksbild."""
    config = config or QualityConfig()
    if prices.empty:
        return QualityReport(snapshot_id)
    report = QualityReport(snapshot_id, tickers=prices["ticker"].nunique(), rows=len(prices))
    checker = _Checker(config, report)

    last_overall = max(prices["day"])
    all_sessions = sessions(min(config.gap_check_from, prices["day"].min()), last_overall)

    for ticker, group in prices.groupby("ticker", sort=True):
        _check_ticker(checker, str(ticker), group.sort_values("day"), all_sessions, last_overall)

    present = set(prices["ticker"])
    for ticker in sorted(set(universe_tickers) - present):
        checker.add(
            Check.MISSING_TICKER, Severity.WARNING, ticker, "finns i universumet men har ingen data"
        )

    if control is not None:
        _check_control(checker, control)
    return report


def _check_ticker(
    checker: _Checker, ticker: str, g: pd.DataFrame, all_sessions: list[date], last_overall: date
) -> None:
    config = checker.config
    days: list[date] = list(g["day"])
    close = g["close"].to_numpy(dtype=np.float64)

    # Ogiltiga priser (noll eller negativa) förstör all vidare beräkning.
    bad = [d for d, o, c in zip(days, g["open"], g["close"], strict=True) if c <= 0 or o <= 0]
    if bad:
        checker.add(Check.BAD_PRICE, Severity.ERROR, ticker, f"{len(bad)} dagar med pris ≤ 0", bad)

    # OHLC-konsistens: low ≤ open, close ≤ high (liten marginal för avrundning).
    eps = 1e-6
    lo, hi = g["low"].to_numpy(), g["high"].to_numpy()
    op = g["open"].to_numpy()
    inconsistent = (
        (lo > np.minimum(op, close) + eps) | (hi < np.maximum(op, close) - eps) | (lo > hi + eps)
    )
    if inconsistent.any():
        hit = [d for d, flag in zip(days, inconsistent, strict=True) if flag]
        checker.add(
            Check.OHLC,
            Severity.WARNING,
            ticker,
            f"{len(hit)} dagar där low/high inte omsluter open/close",
            hit,
        )

    # Möjlig split som saknas: råpriset hoppar med en vanlig splitkvot utan splitfaktor.
    if len(close) > 1:
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = close[:-1] / close[1:]
        split = g["split_factor"].to_numpy(dtype=np.float64)[1:]
        tol = config.split_ratio_tolerance
        suspect = []
        for i, r in enumerate(ratio):
            if split[i] != 1.0 or not np.isfinite(r) or r <= 0 or close[i + 1] <= 0:
                continue
            for k in SPLIT_RATIOS:
                if abs(r - k) / k <= tol or abs(1 / r - k) / k <= tol:
                    suspect.append(days[i + 1])
                    break
        if suspect:
            checker.add(
                Check.MISSING_SPLIT,
                Severity.ERROR,
                ticker,
                "råpriset ändras med en splitkvot utan splitfaktor i datan",
                suspect,
            )

    # Extrem dagsavkastning på justerade priser (splittar och utdelningar borträknade).
    if "adj_close" in g and len(g) > 1:
        adj = g["adj_close"].to_numpy(dtype=np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            ret = adj[1:] / adj[:-1] - 1
        extreme = [
            days[i + 1]
            for i, r in enumerate(ret)
            if np.isfinite(r) and abs(r) > config.max_daily_return
        ]
        if extreme:
            checker.add(
                Check.EXTREME_RETURN,
                Severity.WARNING,
                ticker,
                f"dagsavkastning över {config.max_daily_return:.0%}",
                extreme,
            )

    # Saknade handelsdagar mellan tickerns första och sista dag.
    first, last = days[0], days[-1]
    expected = [s for s in all_sessions if max(first, config.gap_check_from) <= s <= last]
    missing = sorted(set(expected) - set(days))
    if missing:
        checker.add(
            Check.MISSING_DAYS,
            Severity.WARNING,
            ticker,
            f"{len(missing)} handelsdagar saknas",
            missing,
        )

    # Tickern slutar före övriga, t.ex. avnoterad eller inte uppdaterad.
    if last < last_overall:
        checker.add(
            Check.STALE,
            Severity.WARNING,
            ticker,
            f"sista dag {last}, övriga till {last_overall}",
            [last],
        )


def _check_control(checker: _Checker, control: ControlReport) -> None:
    by_ticker: dict[str, list[date]] = {}
    for d in control.deviations:
        if d.kind is DeviationKind.DIFFERENT:
            by_ticker.setdefault(d.ticker, []).append(d.day)
    for ticker, days in sorted(by_ticker.items()):
        checker.add(
            Check.CONTROL_DEVIATION,
            Severity.WARNING,
            ticker,
            f"{len(days)} dagar skiljer mer än {control.tolerance:.1%} från Yahoo",
            days,
        )


def evaluate_and_approve(
    lake: DataLake,
    snapshot_id: str,
    report_dir: Path,
    *,
    universe_tickers: Iterable[str] = (),
    control: ControlReport | None = None,
    config: QualityConfig | None = None,
    sessions: SessionsFn = nyse_sessions,
) -> QualityReport:
    """Kontrollerar en version, sparar rapporten och godkänner den om den inte är röd."""
    prices = lake.prices(snapshot=snapshot_id, adjusted=True)
    report = run_checks(
        snapshot_id,
        prices,
        universe_tickers=universe_tickers,
        control=control,
        config=config,
        sessions=sessions,
    )
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / f"{snapshot_id}.json").write_text(report.to_json(), encoding="utf-8")
    if report.status is not Status.RED:
        lake.approve(snapshot_id)
    return report
