"""Momentum inom branschen."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import pandas as pd

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.strategies.common import first_trading_day_of_month
from quant_terminal.backtest.strategy import Param, Strategy, StrategyError, register


@register
class SectorMomentum(Strategy):
    """De `top_n` bolag som stigit mest, lika vikt, ombalansering varje månad.

    Avkastningen mäts från `lookback` till `skip` handelsdagar före beslutsdagen.
    Den senaste månaden hoppas alltså över, eftersom kortsiktig avkastning ofta vänder.
    Bara bolag i universumet väljs, aldrig referenserna (SMH, SPY med flera), och ett
    bolag behöver pris på beslutsdagen och för hela mätperioden.
    """

    name = "momentum"
    description = (
        "De N bolag med högst avkastning (med uppehåll senaste månaden), lika vikt, månadsvis"
    )
    params: ClassVar[tuple[Param, ...]] = (
        Param("lookback", int, 252, "Mätperiodens start, handelsdagar bakåt", 22, 1000),
        Param("skip", int, 21, "Uppehåll närmast beslutsdagen, handelsdagar", 0, 250),
        Param("top_n", int, 5, "Antal bolag att hålla", 1, 50),
    )

    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        lookback, skip, top_n = params["lookback"], params["skip"], params["top_n"]
        if skip >= lookback:
            msg = "skip måste vara mindre än lookback"
            raise StrategyError(msg)
        close = data.close[list(data.members)]
        score = close.shift(skip) / close.shift(lookback) - 1.0
        score = score.where(close.notna())  # pris krävs på beslutsdagen
        rows: dict[pd.Timestamp, pd.Series] = {}
        for day in first_trading_day_of_month(data.days):
            best = score.loc[day].dropna().sort_values(ascending=False, kind="stable")
            chosen = best.index[:top_n]
            if len(chosen):
                rows[day] = pd.Series(1.0 / len(chosen), index=chosen)
        if not rows:
            return pd.DataFrame(columns=list(data.tickers), dtype=float)
        return pd.DataFrame(rows).T.reindex(columns=list(data.tickers)).fillna(0.0)
