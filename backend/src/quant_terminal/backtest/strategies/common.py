"""Hjälpfunktioner för strategier. Allt här bygger bara på dagar som redan har varit."""

from __future__ import annotations

import pandas as pd


def first_trading_day_of_month(days: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Första handelsdagen i varje månad.

    Avgörs av att månaden skiljer sig från *föregående* handelsdag, så beslutet kräver
    ingen kunskap om morgondagen. Första dagen i datan räknas inte, eftersom det inte
    går att veta om den är månadens första.
    """
    if len(days) < 2:  # noqa: PLR2004
        return days[:0]
    new_month = (days.month[1:] != days.month[:-1]) | (days.year[1:] != days.year[:-1])
    return days[1:][new_month]


def emit_on_change(targets: pd.DataFrame) -> pd.DataFrame:
    """Behåll bara dagar där målvikterna ändras, så att vikterna får driva däremellan."""
    if targets.empty:
        return targets
    changed = targets.ne(targets.shift()).any(axis=1)
    changed.iloc[0] = True
    return targets[changed]
