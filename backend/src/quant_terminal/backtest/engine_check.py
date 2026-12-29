"""Jämförelse mellan motorerna (#74).

En sparad körning körs om i den andra motorn (NautilusTrader för en vektoriserad
körning, och tvärtom) med samma data, parametrar och inställningar. Skillnaderna i
total avkastning, CAGR, korrelation mellan dagsavkastningarna, största skillnad i
kapitalkurvan och kostnader jämförs mot gränserna i `config/validation.toml`.

Små skillnader är väntade, eftersom NautilusTrader handlar hela aktier och avrundar
avgifter till cent. En stor skillnad betyder att något antagande i den vektoriserade
motorn inte håller för just den här strategin, eller att något är fel.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant_terminal.backtest.metrics import TRADING_DAYS
from quant_terminal.backtest.validation import EngineThresholds

CAUSES = (
    "Hela aktier: med litet startkapital eller dyra aktier kan vikterna inte träffas "
    "exakt. Pröva ett större --capital.",
    "Kassa vid köp: köpen storleksbestäms efter dagens avgifter, så lite mindre "
    "investeras än i den vektoriserade motorn, som räknar med bråkdelar.",
    "Många små affärer: avgifter avrundade till cent väger tyngre när affärerna är små.",
    "Blankning: på marginalkontot kan ränta och marginalkrav skilja sig från en ren negativ vikt.",
    "Om skillnaden är stor trots stort kapital: kontrollera strategin och data, till "
    "exempel ett pris som saknas eller en vikt som inte kan handlas.",
)


@dataclass(frozen=True)
class EngineSide:
    """Utfallet i en motor."""

    engine: str
    total_return: float
    cagr: float | None
    sharpe: float | None
    costs: float  # summerade kostnader som andel av portföljen
    turnover: float  # summerad omsättning


@dataclass(frozen=True)
class EngineComparison:
    """Jämförelsen och om den håller sig inom gränserna."""

    run_id: str
    base: EngineSide
    other: EngineSide
    days: int
    correlation: float | None
    max_equity_difference: float  # största relativa skillnad i kapitalkurvan
    cagr_difference: float | None  # other minus base
    cost_difference: float | None  # relativ, other mot base
    capital: float | None
    nautilus_version: str | None
    ok: bool
    problems: list[str] = field(default_factory=list)
    causes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _side(engine: str, returns: pd.Series, costs: pd.Series, turnover: pd.Series) -> EngineSide:
    r = returns.astype(float).to_numpy()
    total = float(np.prod(1.0 + r) - 1.0)
    years = len(r) / TRADING_DAYS
    cagr = None
    if years > 0 and total > -1.0:
        cagr = float((1.0 + total) ** (1.0 / years) - 1.0)
    std = float(np.std(r, ddof=1)) if len(r) > 1 else 0.0
    sharpe = float(np.mean(r)) / std * math.sqrt(TRADING_DAYS) if std > 0 else None
    return EngineSide(
        engine=engine,
        total_return=total,
        cagr=cagr,
        sharpe=sharpe,
        costs=float(costs.sum()),
        turnover=float(turnover.sum()),
    )


def compare(
    run_id: str,
    base: tuple[str, pd.DataFrame],
    other: tuple[str, pd.DataFrame],
    thresholds: EngineThresholds,
    *,
    capital: float | None = None,
    nautilus_version: str | None = None,
    warnings: tuple[str, ...] | list[str] = (),
) -> EngineComparison:
    """Jämför två motorers serier (kolumnerna returns, costs och turnover per dag)."""
    base_name, a = base
    other_name, b = other
    cols = ["returns", "costs", "turnover"]
    joined = a[cols].add_suffix("_a").join(b[cols].add_suffix("_b"), how="outer")
    problems: list[str] = []
    if joined.isna().any().any():
        problems.append("motorerna har inte samma handelsdagar")
        joined = joined.fillna(0.0)
    ra, rb = joined["returns_a"], joined["returns_b"]
    side_a = _side(base_name, ra, joined["costs_a"], joined["turnover_a"])
    side_b = _side(other_name, rb, joined["costs_b"], joined["turnover_b"])
    corr = None
    if ra.std() > 0 and rb.std() > 0:
        corr = float(np.corrcoef(ra, rb)[0, 1])
    eq_a = (1.0 + ra).cumprod()
    eq_b = (1.0 + rb).cumprod()
    max_diff = float(np.max(np.abs(eq_b / eq_a - 1.0))) if len(eq_a) else 0.0
    cagr_diff = None
    if side_a.cagr is not None and side_b.cagr is not None:
        cagr_diff = side_b.cagr - side_a.cagr
    cost_diff = None
    if side_a.costs > 0:
        cost_diff = side_b.costs / side_a.costs - 1.0
    elif side_b.costs > 0:
        cost_diff = math.inf

    t = thresholds
    if cagr_diff is not None and abs(cagr_diff) > t.max_cagr_difference:
        problems.append(
            f"CAGR skiljer {cagr_diff * 100:+.2f} procentenheter per år "
            f"(gräns {t.max_cagr_difference * 100:.2f})"
        )
    if corr is None or corr < t.min_correlation:
        shown = "saknas" if corr is None else f"{corr:.4f}"
        problems.append(
            f"korrelationen mellan dagsavkastningarna är {shown} (gräns {t.min_correlation})"
        )
    if max_diff > t.max_equity_difference:
        problems.append(
            f"kapitalkurvorna skiljer som mest {max_diff * 100:.2f} % "
            f"(gräns {t.max_equity_difference * 100:.2f} %)"
        )
    if cost_diff is not None and abs(cost_diff) > t.max_cost_difference:
        shown = "∞" if math.isinf(cost_diff) else f"{cost_diff * 100:+.0f} %"
        problems.append(f"kostnaderna skiljer {shown} (gräns {t.max_cost_difference * 100:.0f} %)")
    ok = not problems
    return EngineComparison(
        run_id=run_id,
        base=side_a,
        other=side_b,
        days=len(joined),
        correlation=corr,
        max_equity_difference=max_diff,
        cagr_difference=cagr_diff,
        cost_difference=None if cost_diff is None or math.isinf(cost_diff) else cost_diff,
        capital=capital,
        nautilus_version=nautilus_version,
        ok=ok,
        problems=problems,
        causes=[] if ok else list(CAUSES),
        warnings=list(warnings),
    )


def comparison_warning(check: EngineComparison) -> str | None:
    """En rad för körningens varningar, eller None om allt är inom gränserna."""
    if check.ok:
        return None
    return f"motorerna skiljer sig ({check.base.engine} mot {check.other.engine}): " + "; ".join(
        check.problems
    )
