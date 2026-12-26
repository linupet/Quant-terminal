"""Parhandel på spreaden mellan två bolag."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import numpy as np
import pandas as pd

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.strategies.common import emit_on_change
from quant_terminal.backtest.strategy import Param, Strategy, StrategyError, register


@register
class PairsTrading(Strategy):
    """Marknadsneutral parhandel på z-värdet för spreaden `log(a) - log(b)`.

    z-värdet räknas mot medelvärde och standardavvikelse över de senaste `window`
    dagarna (till och med beslutsdagen). När z går över `entry_z` blankas det dyra
    benet och det billiga köps, med vikten `leg_weight` per ben. Positionen stängs när
    |z| går under `exit_z`, och stoppas om |z| går över `stop_z` (0 stänger av stoppet).
    Hedgekvoten är 1:1 i kronor; kvoten skattas inte.
    """

    name = "parhandel"
    description = "Z-värde för spreaden mellan två bolag, med inträde, utträde och stopp"
    allow_short = True
    params: ClassVar[tuple[Param, ...]] = (
        Param("a", str, "AMAT", "Första bolaget"),
        Param("b", str, "LRCX", "Andra bolaget"),
        Param("window", int, 60, "Fönster för z-värdet, handelsdagar", 10, 500),
        Param("entry_z", float, 2.0, "Inträde när |z| överstiger", 0.1, 10.0),
        Param("exit_z", float, 0.5, "Utträde när |z| understiger", 0.0, 10.0),
        Param("stop_z", float, 4.0, "Stopp när |z| överstiger (0 = av)", 0.0, 20.0),
        Param("leg_weight", float, 0.5, "Vikt per ben", 0.01, 0.5),
    )

    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        a, b = params["a"], params["b"]
        if a == b:
            msg = f"{self.name}: a och b måste vara olika bolag"
            raise StrategyError(msg)
        missing = [t for t in (a, b) if t not in data.close.columns]
        if missing:
            msg = f"{self.name}: {', '.join(missing)} finns inte i datan"
            raise StrategyError(msg)
        if params["exit_z"] >= params["entry_z"]:
            msg = f"{self.name}: exit_z måste vara mindre än entry_z"
            raise StrategyError(msg)
        z = self.zscore(data, a, b, params["window"])
        position = self.positions(
            z.to_numpy(), params["entry_z"], params["exit_z"], params["stop_z"]
        )
        pos = pd.Series(position, index=data.days).dropna()
        w = params["leg_weight"]
        targets = pd.DataFrame(0.0, index=pos.index, columns=list(data.tickers))
        # position +1: spreaden är låg, köp a och blanka b. -1: tvärtom.
        targets[a] = pos * w
        targets[b] = -pos * w
        return emit_on_change(targets)

    @staticmethod
    def zscore(data: MarketData, a: str, b: str, window: int) -> pd.Series:
        """z-värdet för log-spreaden, rullande och bakåtblickande."""
        spread = np.log(data.close[a]) - np.log(data.close[b])
        mean = spread.rolling(window, min_periods=window).mean()
        std = spread.rolling(window, min_periods=window).std(ddof=1)
        return ((spread - mean) / std.where(std > 0)).rename("z")

    @staticmethod
    def positions(z: np.ndarray, entry: float, exit_: float, stop: float) -> np.ndarray:
        """Läge per dag: +1, -1 eller 0. NaN innan z är definierat."""
        out = np.full(len(z), np.nan)
        current = 0.0
        started = False
        for i, value in enumerate(z):
            if np.isnan(value):
                if started:
                    out[i] = current  # behåll läget över dagar utan z
                continue
            started = True
            if current != 0.0 and (abs(value) < exit_ or (stop > 0 and abs(value) > stop)):
                current = 0.0
            elif current == 0.0 and abs(value) > entry and not (stop > 0 and abs(value) > stop):
                current = -1.0 if value > 0 else 1.0
            out[i] = current
        return out
