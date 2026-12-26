"""Inbyggda referensstrategier. Importen registrerar dem."""

from quant_terminal.backtest.strategies.momentum import SectorMomentum
from quant_terminal.backtest.strategies.pairs import PairsTrading
from quant_terminal.backtest.strategies.relative_strength import RelativeStrength

__all__ = ["PairsTrading", "RelativeStrength", "SectorMomentum"]
