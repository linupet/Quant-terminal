"""Marknadsdata för backtester: breda tabeller (dagar gånger tickers) ur en bestämd version.

Alla tabeller har samma index (handelsdagar som finns i datan) och samma kolumner
(tickers). Ett pris saknas (NaN) de dagar en ticker inte handlades, till exempel före
börsnoteringen. Priserna är justerade för splittar och utdelningar (ADR-0003, ADR-0004).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date

import pandas as pd

from quant_terminal.data.lake import DataLake
from quant_terminal.universe import Universe

FIELDS = ("open", "high", "low", "close", "volume")


@dataclass(frozen=True)
class MarketData:
    """Justerade dagspriser för ett universum ur en version av datasjön."""

    snapshot: str
    universe: str
    members: tuple[str, ...]
    benchmarks: tuple[str, ...]
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    warnings: tuple[str, ...] = field(default=())

    @property
    def days(self) -> pd.DatetimeIndex:
        """Handelsdagarna i datan."""
        index: pd.DatetimeIndex = self.close.index
        return index

    @property
    def tickers(self) -> tuple[str, ...]:
        """Alla kolumner: bolag och referenser."""
        return tuple(self.close.columns)

    def returns(self) -> pd.DataFrame:
        """Daglig totalavkastning (justerad stängning mot föregående dag)."""
        prev = self.close.shift(1)
        return self.close / prev - 1

    def truncate(self, last_day: pd.Timestamp | date) -> MarketData:
        """Samma data, men bara till och med `last_day`."""
        cut = pd.Timestamp(last_day)
        return replace(self, **{f: getattr(self, f).loc[:cut] for f in FIELDS})

    def map_frames(self, fn: Callable[[str, pd.DataFrame], pd.DataFrame]) -> MarketData:
        """Ny MarketData där varje tabell har gått genom `fn(namn, tabell)`."""
        return replace(self, **{f: fn(f, getattr(self, f)) for f in FIELDS})

    @classmethod
    def from_frame(
        cls,
        df: pd.DataFrame,
        *,
        snapshot: str,
        universe: str,
        members: Iterable[str],
        benchmarks: Iterable[str] = (),
        warnings: Iterable[str] = (),
    ) -> MarketData:
        """Bygger från en lång tabell (ticker, day, adj_open ... adj_volume)."""
        members, benchmarks = tuple(members), tuple(benchmarks)
        columns = [t for t in (*members, *benchmarks) if t in set(df["ticker"])]
        frames: dict[str, pd.DataFrame] = {}
        for f in FIELDS:
            wide = df.pivot(index="day", columns="ticker", values=f"adj_{f}")
            wide.index = pd.DatetimeIndex(pd.to_datetime(wide.index), name="day")
            wide = wide.sort_index().reindex(columns=columns)
            wide.columns.name = None
            frames[f] = wide.astype("float64")
        return cls(
            snapshot=snapshot,
            universe=universe,
            members=tuple(t for t in members if t in columns),
            benchmarks=tuple(t for t in benchmarks if t in columns),
            warnings=tuple(warnings),
            **frames,
        )

    @classmethod
    def from_lake(
        cls,
        lake: DataLake,
        universe: Universe,
        *,
        snapshot: str | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> MarketData:
        """Läser universumets tickers ur en version (standard: senaste godkända)."""
        snapshot_id = snapshot or lake.current()
        if snapshot_id is None:
            msg = "datasjön har ingen godkänd version. Kör: qt data sync"
            raise ValueError(msg)
        df = lake.prices(universe.all_tickers, start, end, adjusted=True, snapshot=snapshot_id)
        missing = sorted(set(universe.all_tickers) - set(df["ticker"]))
        warnings = [
            "Överlevnadsbias: universumet bygger på dagens beståndsdelar (ADR-0002, ADR-0004)."
        ]
        if missing:
            warnings.append(f"Saknar data för: {', '.join(missing)}")
        return cls.from_frame(
            df,
            snapshot=snapshot_id,
            universe=universe.name,
            members=universe.tickers,
            benchmarks=[b.ticker for b in universe.benchmarks],
            warnings=warnings,
        )
