"""Vektoriserad backtestmotor enligt ADR-0004.

- Målvikter beslutade vid stängning dag *t* handlas till stängningskursen dag
  *t* + `delay_days` (minst 1) och ger avkastning från dagen därpå.
- Mellan ombalanseringar driver vikterna med kurserna.
- Courtage och slippage dras på handlad andel av portföljen den dag handeln sker.
- Den del som inte är investerad ger 0 % (kassa).
- Strikt: vikt i en ticker utan pris, innehav i en ticker som slutar handlas, för hög
  exponering och otillåten blankning är fel som stoppar körningen.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from quant_terminal.backtest.data import MarketData

EPS = 1e-12
_BPS = 10_000.0


class BacktestError(ValueError):
    """Fel i en körning, till exempel vikt i en ticker utan pris."""


@dataclass(frozen=True)
class Costs:
    """Transaktionskostnader i baspunkter på handlad andel av portföljen."""

    commission_bps: float = 1.0
    slippage_bps: float = 5.0

    def __post_init__(self) -> None:
        if self.commission_bps < 0 or self.slippage_bps < 0:
            msg = "kostnader får inte vara negativa"
            raise BacktestError(msg)

    @property
    def rate(self) -> float:
        """Total kostnad per handlad enhet."""
        return (self.commission_bps + self.slippage_bps) / _BPS


@dataclass(frozen=True)
class EngineConfig:
    """Inställningar för en körning."""

    delay_days: int = 1
    costs: Costs = field(default_factory=Costs)
    max_gross: float = 1.0
    allow_short: bool = False

    def __post_init__(self) -> None:
        if self.delay_days < 1:
            msg = (
                "delay_days måste vara minst 1: handel på signalens egen stängning är inte tillåten"
            )
            raise BacktestError(msg)
        if self.max_gross <= 0:
            msg = "max_gross måste vara större än 0"
            raise BacktestError(msg)


@dataclass
class BacktestResult:
    """Utfallet av en körning. Serierna börjar på första handelsdagen."""

    returns: pd.Series  # nettoavkastning per dag, efter kostnader
    gross_returns: pd.Series  # avkastning före kostnader
    equity: pd.Series  # kapitalkurva, startar på 1,0 före första dagen
    weights: pd.DataFrame  # innehav vid dagens slut, efter eventuell handel
    turnover: pd.Series  # handlad andel av portföljen per dag
    costs: pd.Series  # kostnad per dag, som andel av portföljen
    trades: pd.DataFrame  # day, ticker, from_weight, to_weight, traded
    config: EngineConfig
    snapshot: str
    warnings: tuple[str, ...] = ()

    @property
    def total_return(self) -> float:
        """Total avkastning över hela perioden."""
        return float(self.equity.iloc[-1] - 1.0) if len(self.equity) else 0.0


def _execution_plan(
    target: pd.DataFrame, days: pd.DatetimeIndex, delay: int
) -> dict[int, np.ndarray]:
    """Index för handelsdagen -> målvikter. Beslut för sent för att hinna handlas hoppas över."""
    plan: dict[int, np.ndarray] = {}
    positions = days.get_indexer(target.index)
    if (positions < 0).any():
        msg = "målvikter för dagar som saknas i datan"
        raise BacktestError(msg)
    values = target.to_numpy(dtype=np.float64)
    for row, pos in enumerate(positions):
        execute = int(pos) + delay
        if execute < len(days):
            plan[execute] = values[row]
    return plan


def run_backtest(
    data: MarketData, target: pd.DataFrame, config: EngineConfig | None = None
) -> BacktestResult:
    """Kör målvikter mot marknadsdata. `target` ska vara validerad (alla tickers, NaN som 0)."""
    config = config or EngineConfig()
    tickers = list(data.tickers)
    target = target.reindex(columns=tickers).fillna(0.0)
    days = data.days
    close = data.close.to_numpy(dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        rets = np.full_like(close, np.nan)
        rets[1:] = close[1:] / close[:-1] - 1.0

    plan = _execution_plan(target, days, config.delay_days)
    if not plan:
        msg = "inga målvikter kan handlas inom datans period"
        raise BacktestError(msg)
    start = min(plan)
    n_days, n = len(days) - start, len(tickers)
    net = np.zeros(n_days)
    gross = np.zeros(n_days)
    turnover = np.zeros(n_days)
    cost = np.zeros(n_days)
    held = np.zeros((n_days, n))
    trades: list[tuple[pd.Timestamp, str, float, float]] = []
    w = np.zeros(n)
    rate = config.costs.rate

    for i, t in enumerate(range(start, len(days))):
        # 1. Gårdagens innehav får dagens avkastning och driver.
        if i > 0 and np.any(np.abs(w) > EPS):
            r = rets[t]
            invested = np.abs(w) > EPS
            if np.isnan(r[invested]).any():
                bad = [tickers[j] for j in np.flatnonzero(invested & np.isnan(r))]
                msg = f"innehav i {', '.join(bad)} saknar pris {days[t].date()}"
                raise BacktestError(msg)
            r = np.where(invested, r, 0.0)
            g = float(np.dot(w, r))
            gross[i] = g
            w = w * (1.0 + r) / (1.0 + g) if 1.0 + g > EPS else np.zeros(n)

        # 2. Handel till dagens stängning om ett beslut ska verkställas.
        if t in plan:
            tau = plan[t]
            _check_target(tau, close[t], tickers, days[t], config)
            delta = tau - w
            traded = float(np.abs(delta).sum())
            turnover[i] = traded
            cost[i] = traded * rate
            for j in np.flatnonzero(np.abs(delta) > EPS):
                trades.append((days[t], tickers[j], float(w[j]), float(tau[j])))
            w = tau.copy()

        net[i] = gross[i] - cost[i]
        held[i] = w

    index = days[start:]
    returns = pd.Series(net, index=index, name="avkastning")
    return BacktestResult(
        returns=returns,
        gross_returns=pd.Series(gross, index=index, name="brutto"),
        equity=(1.0 + returns).cumprod().rename("kapital"),
        weights=pd.DataFrame(held, index=index, columns=tickers),
        turnover=pd.Series(turnover, index=index, name="omsättning"),
        costs=pd.Series(cost, index=index, name="kostnad"),
        trades=pd.DataFrame(
            [(d, tk, f, to, abs(to - f)) for d, tk, f, to in trades],
            columns=["day", "ticker", "from_weight", "to_weight", "traded"],
        ),
        config=config,
        snapshot=data.snapshot,
        warnings=data.warnings,
    )


def _check_target(
    tau: np.ndarray, prices: np.ndarray, tickers: list[str], day: pd.Timestamp, config: EngineConfig
) -> None:
    active = np.abs(tau) > EPS
    no_price = active & np.isnan(prices)
    if no_price.any():
        bad = ", ".join(tickers[j] for j in np.flatnonzero(no_price))
        msg = f"vikt i {bad} som saknar pris {day.date()} (handelsdag för beslutet)"
        raise BacktestError(msg)
    if not config.allow_short and (tau < -EPS).any():
        bad = ", ".join(tickers[j] for j in np.flatnonzero(tau < -EPS))
        msg = f"negativ vikt i {bad} {day.date()}, men blankning är inte tillåten (allow_short)"
        raise BacktestError(msg)
    gross = float(np.abs(tau).sum())
    if gross > config.max_gross + 1e-9:
        msg = f"exponering {gross:.4f} överstiger max_gross {config.max_gross} {day.date()}"
        raise BacktestError(msg)
