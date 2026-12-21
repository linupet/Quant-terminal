"""Kontroll av framåtblickande (lookahead) för strategier (ADR-0004).

En strategi får bara använda data till och med stängningen dag *t* när den beslutar
vikten för dag *t*. Kontrollen prövar det på två sätt vid ett antal av strategins egna beslutsdagar:

1. **Avklippt:** all data efter brytdagen tas bort.
2. **Omslumpad:** all data efter brytdagen skalas om kraftigt per ticker och får slumpbrus.

I båda fallen måste vikterna fram till och med brytdagen bli identiska med vikterna
från hela datan. Avklippningen fångar direkt användning av morgondagens värden.
Omslumpningen fångar även indirekt läckage, till exempel normalisering med
medelvärden över hela perioden.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.strategy import Strategy, validate_weights


@dataclass(frozen=True)
class LookaheadViolation:
    """Första dagen där vikterna skiljer sig efter att framtida data ändrats."""

    cut_day: str
    method: str
    first_day: str
    ticker: str
    expected: float
    actual: float


@dataclass
class LookaheadReport:
    """Resultatet av kontrollen."""

    strategy: str
    cut_days: list[str] = field(default_factory=list)
    violations: list[LookaheadViolation] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Sant om ingen brytdag gav avvikande vikter."""
        return not self.violations

    def format(self) -> str:
        """Sammanfattning i textform."""
        if self.ok:
            return (
                f"{self.strategy}: inget framåtblickande "
                f"({len(self.cut_days)} brytdagar, avklippt och omslumpad)"
            )
        lines = [f"{self.strategy}: FRAMÅTBLICKANDE upptäckt"]
        lines.extend(
            f"  brytdag {v.cut_day} ({v.method}): {v.ticker} {v.first_day} "
            f"väntat {v.expected:.6f}, fick {v.actual:.6f}"
            for v in self.violations
        )
        return "\n".join(lines)


def _first_difference(
    expected: pd.DataFrame, actual: pd.DataFrame, cut: pd.Timestamp, atol: float
) -> tuple[pd.Timestamp, str, float, float] | None:
    days = expected.index[expected.index <= cut].union(actual.index[actual.index <= cut])
    a = expected.reindex(days).fillna(0.0)
    b = actual.reindex(index=days, columns=a.columns).fillna(0.0)
    diff = (a - b).abs() > atol
    if not diff.to_numpy().any():
        return None
    day = diff.any(axis=1).idxmax()
    ticker = str(diff.loc[day].idxmax())
    return pd.Timestamp(day), ticker, float(a.loc[day, ticker]), float(b.loc[day, ticker])


def _cut_days(full: pd.DataFrame, days: pd.DatetimeIndex, cuts: int) -> list[pd.Timestamp]:
    """Brytdagar bland strategins egna beslutsdagar, jämnt fördelade över hela perioden.

    Framåtblickande syns bara i vikten *på* en beslutsdag, så brytdagarna måste vara
    beslutsdagar. Utan beslutsdagar används handelsdagar jämnt fördelade.
    """
    decisions = full.index[full.index < days[-1]]
    pool = decisions if len(decisions) else days[1:-1]
    if len(pool) == 0:
        return []
    positions = np.linspace(0, len(pool) - 1, num=min(cuts, len(pool)), dtype=int)
    return [pd.Timestamp(pool[p]) for p in sorted(set(positions.tolist()))]


def _perturb_future(data: MarketData, cut: pd.Timestamp, rng: np.random.Generator) -> MarketData:
    """Ändrar all data efter brytdagen kraftigt: skala per ticker (0,1-10x) och brus per dag."""
    future = data.days > cut
    scale = np.exp(rng.uniform(np.log(0.1), np.log(10.0), size=len(data.tickers)))

    def perturb(_: str, frame: pd.DataFrame) -> pd.DataFrame:
        out = frame.copy()
        noise = rng.uniform(0.5, 1.5, size=(int(future.sum()), frame.shape[1]))
        out.loc[future] = frame.loc[future].to_numpy() * scale * noise
        return out

    return data.map_frames(perturb)


def check_no_lookahead(
    strategy: Strategy,
    data: MarketData,
    params: Mapping[str, object] | None = None,
    *,
    cuts: int = 8,
    seed: int = 0,
    atol: float = 1e-12,
) -> LookaheadReport:
    """Kör kontrollen vid upp till `cuts` av strategins beslutsdagar."""
    resolved = strategy.resolve_params(params)
    full = validate_weights(strategy.target_weights(data, resolved), data)
    report = LookaheadReport(strategy=strategy.name)
    if len(data.days) < 3:  # noqa: PLR2004
        return report
    rng = np.random.default_rng(seed)

    for cut in _cut_days(full, data.days, cuts):
        report.cut_days.append(cut.date().isoformat())
        variants = (
            ("avklippt", data.truncate(cut)),
            ("omslumpad", _perturb_future(data, cut, rng)),
        )
        for method, variant in variants:
            w = validate_weights(strategy.target_weights(variant, resolved), variant)
            found = _first_difference(full, w, cut, atol)
            if found is not None:
                day, ticker, expected, actual = found
                report.violations.append(
                    LookaheadViolation(
                        cut.date().isoformat(),
                        method,
                        day.date().isoformat(),
                        ticker,
                        expected,
                        actual,
                    )
                )
    return report
