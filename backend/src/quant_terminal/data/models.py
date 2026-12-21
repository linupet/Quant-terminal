"""Gemensamma datatyper för alla prisadaptrar (adapterkontraktet)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum


@dataclass(frozen=True)
class AdapterInfo:
    """Det varje adapter måste deklarera: källa, kostnad, villkor och gränser.

    `source` är namnet i config/sources.toml, vars gränser budgetvakten tillämpar.
    """

    name: str
    source: str
    cost: str
    terms: str
    limits: str


@dataclass(frozen=True)
class DailyBar:
    """En handelsdag med råpriser och händelser.

    Priserna är *ojusterade*, alltså de som faktiskt gällde den dagen. Utdelning och
    split lagras separat och justeringen görs vid läsning (ADR-0003).
    `vendor_adj_close` är källans egen justerade stängningskurs, som bara sparas för
    att kontrollera vår egen justering.
    """

    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    div_cash: float = 0.0
    split_factor: float = 1.0
    vendor_adj_close: float | None = None


class FetchStatus(StrEnum):
    """Utfallet för en ticker."""

    OK = "ok"
    EMPTY = "tom"  # tickern finns men har ingen data i perioden
    NOT_FOUND = "hittades inte"
    INVALID = "ogiltigt svar"


@dataclass(frozen=True)
class FetchResult:
    """Resultatet av en hämtning för en ticker."""

    ticker: str
    status: FetchStatus
    bars: tuple[DailyBar, ...] = ()
    message: str = ""

    @property
    def ok(self) -> bool:
        """Sant om hämtningen lyckades, även om perioden var tom."""
        return self.status in (FetchStatus.OK, FetchStatus.EMPTY)


@dataclass
class FetchSummary:
    """Sammanställning för en hämtning av flera tickers."""

    results: list[FetchResult] = field(default_factory=list)
    stopped_reason: str = ""

    @property
    def failed(self) -> list[FetchResult]:
        """Tickers som inte kunde hämtas."""
        return [r for r in self.results if not r.ok]

    @property
    def total_bars(self) -> int:
        """Antal hämtade handelsdagar totalt."""
        return sum(len(r.bars) for r in self.results)
