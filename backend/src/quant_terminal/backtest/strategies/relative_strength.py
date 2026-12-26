"""Relativ styrka: branschen eller kassa beroende på trend."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import numpy as np
import pandas as pd

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.strategies.common import emit_on_change
from quant_terminal.backtest.strategy import Param, Strategy, StrategyError, register


@register
class RelativeStrength(Strategy):
    """Håll branschen (`asset`, standard SMH) när trenden är positiv, annars kassa.

    - `mode = relativ`: trenden är kvoten `asset` / `market` (standard SMH / SPY) mot
      sitt glidande medelvärde. Branschen hålls när den går bättre än marknaden.
    - `mode = absolut`: trenden är `asset`s eget pris mot sitt glidande medelvärde.

    Signalen räknas varje dag, men en ny målvikt skickas bara när den ändras. Ett
    band (`band`) runt medelvärdet minskar fram-och-tillbaka-handel nära korsningen.
    """

    name = "relativ_styrka"
    description = (
        "Branschen (SMH) när den är i positiv trend, relativt marknaden eller absolut, annars kassa"
    )
    params: ClassVar[tuple[Param, ...]] = (
        Param("asset", str, "SMH", "Det som hålls i positiv trend"),
        Param("market", str, "SPY", "Jämförelse i läget relativ"),
        Param("mode", str, "relativ", "relativ eller absolut", choices=("relativ", "absolut")),
        Param("sma_days", int, 200, "Längd på glidande medelvärde, handelsdagar", 5, 1000),
        Param("band", float, 0.0, "Band runt medelvärdet som andel, till exempel 0,02", 0.0, 0.5),
    )

    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        asset, market = params["asset"], params["market"]
        needed = [asset] if params["mode"] == "absolut" else [asset, market]
        missing = [t for t in needed if t not in data.close.columns]
        if missing:
            msg = f"{self.name}: {', '.join(missing)} finns inte i datan"
            raise StrategyError(msg)
        line = data.close[asset]
        if params["mode"] == "relativ":
            line = line / data.close[market]
        sma = line.rolling(params["sma_days"], min_periods=params["sma_days"]).mean()
        upper, lower = sma * (1 + params["band"]), sma * (1 - params["band"])

        state = np.full(len(line), np.nan)
        current = np.nan
        for i, (x, up, lo) in enumerate(
            zip(line.to_numpy(), upper.to_numpy(), lower.to_numpy(), strict=True)
        ):
            if np.isnan(x) or np.isnan(up):
                continue  # signalen är inte definierad än; behåll tidigare läge
            if x > up:
                current = 1.0
            elif x < lo or np.isnan(current):
                current = 0.0
            state[i] = current
        signal = pd.Series(state, index=data.days).dropna()
        targets = pd.DataFrame(0.0, index=signal.index, columns=list(data.tickers))
        targets[asset] = signal
        return emit_on_change(targets)
