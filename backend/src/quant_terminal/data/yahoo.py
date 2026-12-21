"""yfinance (Yahoo) som kontrollkälla för Tiingos priser.

Yahoo har inget officiellt API, så källan används aldrig som huvudkälla, bara för att
fånga fel i Tiingos data (oftast felaktiga splitjusteringar). Fel hos Yahoo stoppar
aldrig synken. De rapporteras bara.

Två saker skiljer sig från Tiingo-adaptern:
- **yfinance gör sina egna HTTP-anrop** och kan inte gå genom `SafeHttpClient`.
  Budgeten reserveras därför här före varje anrop, med källan "yahoo" i
  config/sources.toml, och strypningen (minst 1 s mellan anrop) sköts här. Vilka
  värdar som anropas styrs av yfinance (Yahoos egna domäner).
- **Yahoos `Close` är splitjusterad men inte utdelningsjusterad.** Tiingos `close` är
  råpriset. Jämförelsen räknar därför om Tiingos råpriser till splitjusterad bas.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from typing import Any, TypedDict

import yfinance as yf

from quant_terminal.data.models import AdapterInfo, DailyBar
from quant_terminal.net import BudgetExceededError, BudgetGuard, Sources

log = logging.getLogger("quant_terminal.data.yahoo")

INFO = AdapterInfo(
    name="yfinance",
    source="yahoo",
    cost="gratis (inget konto)",
    terms="Yahoos villkor gäller personligt bruk. Inget officiellt API, se KOSTNAD.md",
    limits="Odokumenterade. Egen gräns 200/timme och 1 000/dygn, minst 1 s mellan anrop.",
)

DEFAULT_TOLERANCE = 0.005  # 0,5 % relativ skillnad i stängningskurs
DEFAULT_WINDOW_DAYS = 45  # kalenderdagar, cirka 30 handelsdagar


class YahooRow(TypedDict):
    """En dag från Yahoo. `close` är splitjusterad."""

    day: date
    close: float
    dividends: float
    splits: float


HistoryFn = Callable[[str, date, date], list[YahooRow]]


def yahoo_symbol(ticker: str) -> str:
    """Yahoo skriver aktieklasser med bindestreck: BRK.B blir BRK-B."""
    return ticker.replace(".", "-")


def rows_from_dataframe(df: Any) -> list[YahooRow]:
    """Gör om yfinance-tabellen till typade rader. Rader utan stängningskurs hoppas över."""
    rows: list[YahooRow] = []
    for ts, rec in df.iterrows():
        close = float(rec["Close"])
        if math.isnan(close):
            continue
        splits = float(rec.get("Stock Splits", 0.0) or 0.0)
        rows.append(
            YahooRow(
                day=ts.date(),
                close=close,
                dividends=float(rec.get("Dividends", 0.0) or 0.0),
                splits=splits if splits > 0 else 1.0,
            )
        )
    return rows


def yfinance_history(ticker: str, start: date, end: date) -> list[YahooRow]:
    """Hämtar dagsdata via yfinance. `end` räknas inklusive."""
    df = yf.Ticker(yahoo_symbol(ticker)).history(
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),  # yfinance räknar end exklusivt
        interval="1d",
        auto_adjust=False,
        actions=True,
        raise_errors=True,
    )
    return rows_from_dataframe(df)


def split_adjusted_closes(bars: Sequence[DailyBar]) -> dict[date, float]:
    """Tiingos råpriser på samma bas som Yahoos `Close`.

    En split på dag D påverkar alla dagar *före* D, så vi går bakåt i tiden och
    multiplicerar ihop splitfaktorerna efter hand.
    """
    factor = 1.0
    out: dict[date, float] = {}
    for bar in sorted(bars, key=lambda b: b.day, reverse=True):
        out[bar.day] = bar.close / factor
        factor *= bar.split_factor
    return out


class DeviationKind(StrEnum):
    """Typ av avvikelse mellan källorna."""

    DIFFERENT = "avvikelse"
    MISSING_IN_YAHOO = "saknas hos yahoo"
    MISSING_IN_TIINGO = "saknas hos tiingo"


@dataclass(frozen=True)
class Deviation:
    """En dag där källorna inte stämmer överens."""

    ticker: str
    day: date
    kind: DeviationKind
    tiingo: float | None = None
    yahoo: float | None = None

    @property
    def diff_pct(self) -> float | None:
        """Relativ skillnad i procent, räknat mot Tiingo."""
        if self.tiingo is None or self.yahoo is None or self.tiingo == 0:
            return None
        return (self.yahoo - self.tiingo) / self.tiingo * 100


def comparison_period(
    tiingo_days: Iterable[date], yahoo_days: Iterable[date]
) -> tuple[date, date] | None:
    """Perioden som båda källorna täcker: från den senare första dagen till den tidigare sista.

    Dagar utanför perioden har aldrig efterfrågats från båda, så de jämförs inte (#27).
    """
    t, y = list(tiingo_days), list(yahoo_days)
    if not t or not y:
        return None
    first, last = max(min(t), min(y)), min(max(t), max(y))
    return (first, last) if first <= last else None


def compare_closes(
    ticker: str,
    tiingo_bars: Sequence[DailyBar],
    yahoo_rows: Sequence[YahooRow],
    tolerance: float = DEFAULT_TOLERANCE,
) -> list[Deviation]:
    """Jämför stängningskurser dag för dag i perioden som båda källorna täcker.

    `tiingo_bars` ska sträcka sig till senast tillgängliga dag, så att alla splittar
    efter de jämförda dagarna finns med. Yahoo-dagar efter Tiingos sista dag ingår
    aldrig, eftersom Yahoo kan visa en pågående handelsdag som inte är klar än.
    """
    tiingo = split_adjusted_closes(tiingo_bars)
    yahoo = {r["day"]: r["close"] for r in yahoo_rows}
    period = comparison_period(tiingo, yahoo)
    if period is None:
        return []
    first, last = period

    deviations: list[Deviation] = []
    for day in sorted(d for d in set(tiingo) | set(yahoo) if first <= d <= last):
        t, y = tiingo.get(day), yahoo.get(day)
        if y is None:
            deviations.append(Deviation(ticker, day, DeviationKind.MISSING_IN_YAHOO, tiingo=t))
        elif t is None:
            deviations.append(Deviation(ticker, day, DeviationKind.MISSING_IN_TIINGO, yahoo=y))
        elif t == 0 or abs(y - t) / t > tolerance:
            deviations.append(Deviation(ticker, day, DeviationKind.DIFFERENT, tiingo=t, yahoo=y))
    return deviations


@dataclass
class ControlReport:
    """Resultatet av en kontroll mot Yahoo."""

    tolerance: float = DEFAULT_TOLERANCE
    checked: list[str] = field(default_factory=list)
    compared_days: int = 0
    unavailable: dict[str, str] = field(default_factory=dict)
    deviations: list[Deviation] = field(default_factory=list)
    stopped_reason: str = ""

    def format(self) -> str:
        """Rapport i textform: en rad per avvikelse."""
        lines = [
            f"Kontroll mot Yahoo: {len(self.checked)} tickers och "
            f"{self.compared_days} dagar jämförda, "
            f"{len(self.deviations)} avvikelser (tolerans {self.tolerance:.1%}), "
            f"{len(self.unavailable)} ej tillgängliga hos Yahoo."
        ]
        for d in self.deviations:
            t = f"{d.tiingo:.4f}" if d.tiingo is not None else "-"
            y = f"{d.yahoo:.4f}" if d.yahoo is not None else "-"
            diff = f"{d.diff_pct:+.2f} %" if d.diff_pct is not None else ""
            lines.append(
                f"  {d.ticker:<6} {d.day}  {d.kind:<17} tiingo {t:>12}  yahoo {y:>12}  {diff}"
            )
        lines.extend(f"  {t:<6} ej tillgänglig: {msg}" for t, msg in self.unavailable.items())
        if self.stopped_reason:
            lines.append(f"  Avbruten: {self.stopped_reason}")
        return "\n".join(lines)


class YahooControl:
    """Hämtar kontrollkurser från Yahoo och jämför mot Tiingo. Kastar aldrig fel från Yahoo."""

    info = INFO

    def __init__(
        self,
        sources: Sources,
        budget: BudgetGuard,
        *,
        history_fn: HistoryFn = yfinance_history,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._source = sources.get(INFO.source)
        self._budget = budget
        self._history = history_fn
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_call: float | None = None

    def fetch(self, ticker: str, start: date, end: date) -> tuple[list[YahooRow], str]:
        """Hämtar rader för en ticker. Returnerar (rader, felmeddelande).

        Ger bara `BudgetExceededError`. Alla andra fel från Yahoo blir ett meddelande.
        """
        self._budget.reserve(self._source)
        if self._last_call is not None:
            wait = self._source.min_interval_seconds - (self._monotonic() - self._last_call)
            if wait > 0:
                self._sleep(wait)
        self._last_call = self._monotonic()
        try:
            rows = self._history(ticker, start, end)
        except Exception as exc:
            message = f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("yahoo %s: %s", ticker, message)
            return [], message
        return rows, "" if rows else "ingen data från Yahoo"

    def check_many(
        self,
        tiingo_by_ticker: Mapping[str, Sequence[DailyBar]],
        *,
        window_days: int = DEFAULT_WINDOW_DAYS,
        tolerance: float = DEFAULT_TOLERANCE,
    ) -> ControlReport:
        """Jämför de senaste `window_days` kalenderdagarna för varje ticker."""
        report = ControlReport(tolerance=tolerance)
        total = len(tiingo_by_ticker)
        for i, (ticker, bars) in enumerate(tiingo_by_ticker.items(), start=1):
            if not bars:
                continue
            end = max(b.day for b in bars)
            try:
                rows, problem = self.fetch(ticker, end - timedelta(days=window_days), end)
            except BudgetExceededError as exc:
                report.stopped_reason = str(exc)
                break
            if problem:
                report.unavailable[ticker] = problem
                log.info("yahoo  %-6s ej tillgänglig [%d/%d]", ticker, i, total)
                continue
            report.checked.append(ticker)
            found = compare_closes(ticker, bars, rows, tolerance)
            report.deviations.extend(found)
            log.info("yahoo  %-6s %d avvikelser [%d/%d]", ticker, len(found), i, total)
            period = comparison_period((b.day for b in bars), (r["day"] for r in rows))
            if period is not None:
                days = {b.day for b in bars} | {r["day"] for r in rows}
                report.compared_days += sum(1 for d in days if period[0] <= d <= period[1])
        return report
