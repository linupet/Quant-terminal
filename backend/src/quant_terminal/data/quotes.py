"""Nyckeltal för bevakningslistan: senaste kurs, avkastning och 52-veckorsintervall.

Allt räknas på justerade priser (splittar och utdelningar), så att avkastningen är
totalavkastning. Perioder räknas i handelsdagar bakåt från tickerns senaste dag:
1 månad = 21, 3 månader = 63 och 1 år = 252 handelsdagar. Hittills i år räknas från
sista stängningen föregående kalenderår.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

PERIODS = {"ret_1m": 21, "ret_3m": 63, "ret_1y": 252}
YEAR_DAYS = 252
# Hur långt bakåt som behöver läsas: ett år handelsdagar plus marginal för helger.
LOOKBACK_CALENDAR_DAYS = 400


@dataclass(frozen=True)
class Quote:
    """En rad i bevakningslistan."""

    ticker: str
    last_day: date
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
    stale: bool  # senaste dagen är äldre än datans senaste dag


def _ratio(a: float, b: float) -> float | None:
    if not (math.isfinite(a) and math.isfinite(b)) or b <= 0:
        return None
    return a / b - 1.0


def quote_for(g: pd.DataFrame, latest: date) -> Quote | None:
    """Nyckeltal för en ticker ur dess justerade dagspriser (sorterade efter dag)."""
    g = g.dropna(subset=["adj_close"])
    if g.empty:
        return None
    close = g["adj_close"].to_numpy(dtype=np.float64)
    days = list(g["day"])
    last = float(close[-1])
    last_day: date = days[-1]

    def back(n: int) -> float | None:
        return _ratio(last, float(close[-1 - n])) if len(close) > n else None

    prev_year = [i for i, d in enumerate(days) if d.year < last_day.year]
    ytd = _ratio(last, float(close[prev_year[-1]])) if prev_year else None

    window = g.iloc[-YEAR_DAYS:]
    high = float(np.nanmax(window["adj_high"].to_numpy(dtype=np.float64)))
    low = float(np.nanmin(window["adj_low"].to_numpy(dtype=np.float64)))
    vol = window["adj_volume"].iloc[-20:].to_numpy(dtype=np.float64)
    volume_20d = float(np.nanmean(vol)) if np.isfinite(vol).any() else None

    return Quote(
        ticker=str(g["ticker"].iloc[0]),
        last_day=last_day,
        last=last,
        change_1d=back(1),
        ret_1m=back(PERIODS["ret_1m"]),
        ret_3m=back(PERIODS["ret_3m"]),
        ret_1y=back(PERIODS["ret_1y"]),
        ret_ytd=ytd,
        high_52w=high if math.isfinite(high) else None,
        low_52w=low if math.isfinite(low) else None,
        from_high_52w=_ratio(last, high) if math.isfinite(high) else None,
        volume_20d=volume_20d,
        stale=last_day < latest,
    )


def compute_quotes(df: pd.DataFrame) -> list[Quote]:
    """Nyckeltal per ticker ur ett utdrag med justerade priser (kolumner adj_*)."""
    if df.empty:
        return []
    latest: date = max(df["day"])
    out = []
    for _, g in df.sort_values(["ticker", "day"]).groupby("ticker", sort=False):
        q = quote_for(g, latest)
        if q is not None:
            out.append(q)
    return out
