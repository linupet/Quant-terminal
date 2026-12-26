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
from datetime import date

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
    target: pd.DataFrame, days: pd.DatetimeIndex, delay: int, start_pos: int = 0
) -> dict[int, np.ndarray]:
    """Index för handelsdagen -> målvikter.

    Beslut som handlas för sent (efter datans slut) hoppas över. Med en startdag
    (`start_pos` > 0) handlas inget före den. Det senaste beslutet som skulle ha
    handlats före start handlas i stället på startdagen, om inget nyare beslut handlas
    just den dagen. Beslutet bygger fortfarande bara på data till och med beslutsdagen.
    """
    plan: dict[int, np.ndarray] = {}
    positions = days.get_indexer(target.index)
    if (positions < 0).any():
        msg = "målvikter för dagar som saknas i datan"
        raise BacktestError(msg)
    values = target.to_numpy(dtype=np.float64)
    carried: np.ndarray | None = None
    for row, pos in enumerate(positions):
        execute = int(pos) + delay
        if execute < start_pos:
            carried = values[row]  # positionerna är sorterade, så det sista vinner
        elif execute < len(days):
            plan[execute] = values[row]
    if carried is not None and start_pos < len(days) and start_pos not in plan:
        plan[start_pos] = carried
    return plan


def run_backtest(
    data: MarketData,
    target: pd.DataFrame,
    config: EngineConfig | None = None,
    *,
    start: date | None = None,
) -> BacktestResult:
    """Kör målvikter mot marknadsdata. `target` ska vara validerad (alla tickers, NaN som 0).

    Med `start` handlas inget före första handelsdagen från och med `start`, men
    strategin har kunnat använda all tidigare data för sina beslut (uppvärmning).
    """
    config = config or EngineConfig()
    tickers = list(data.tickers)
    target = target.reindex(columns=tickers).fillna(0.0)
    days = data.days
    close = data.close.to_numpy(dtype=np.float64)
    start_pos = 0
    if start is not None:
        start_pos = int(days.searchsorted(pd.Timestamp(start)))
        if start_pos >= len(days):
            msg = f"start {start} ligger efter sista dagen i datan ({days[-1].date()})"
            raise BacktestError(msg)
    plan = _execution_plan(target, days, config.delay_days, start_pos)
    if not plan:
        msg = "inga målvikter kan handlas inom datans period"
        raise BacktestError(msg)
    exec_days = sorted(plan)
    first = exec_days[0]
    n_days, n = len(days) - first, len(tickers)
    gross = np.zeros(n_days)
    turnover = np.zeros(n_days)
    cost = np.zeros(n_days)
    held = np.zeros((n_days, n))
    trade_parts: list[tuple[int, np.ndarray, np.ndarray, np.ndarray]] = []
    rate = config.costs.rate
    w = np.zeros(n)  # innehav före handel på handelsdagen

    # En period i taget: handel till stängningen dag e, sedan drift till och med nästa
    # handelsdag. Inom perioden är innehavet i ticker j värt tau_j * P_j(t) / P_j(e) och
    # kassan oförändrad, så hela perioden räknas på en gång.
    for k, e in enumerate(exec_days):
        tau = plan[e]
        _check_target(tau, close[e], tickers, days[e], config)
        i = e - first
        delta = tau - w
        traded = float(np.abs(delta).sum())
        turnover[i] = traded
        cost[i] = traded * rate
        changed = np.flatnonzero(np.abs(delta) > EPS)
        if len(changed):
            trade_parts.append((e, changed, w[changed], tau[changed]))
        held[i] = tau
        last = exec_days[k + 1] if k + 1 < len(exec_days) else len(days) - 1
        w = tau
        if last > e:
            w = _drift(
                tau, close, e, last, gross=gross, held=held, start=first, tickers=tickers, days=days
            )

    net = gross - cost
    index = days[first:]
    returns = pd.Series(net, index=index, name="avkastning")
    return BacktestResult(
        returns=returns,
        gross_returns=pd.Series(gross, index=index, name="brutto"),
        equity=(1.0 + returns).cumprod().rename("kapital"),
        weights=pd.DataFrame(held, index=index, columns=tickers),
        turnover=pd.Series(turnover, index=index, name="omsättning"),
        costs=pd.Series(cost, index=index, name="kostnad"),
        trades=_trades_frame(trade_parts, days, tickers),
        config=config,
        snapshot=data.snapshot,
        warnings=data.warnings,
    )


def _trades_frame(
    parts: list[tuple[int, np.ndarray, np.ndarray, np.ndarray]],
    days: pd.DatetimeIndex,
    tickers: list[str],
) -> pd.DataFrame:
    """Affärslistan: day, ticker, from_weight, to_weight, traded."""
    columns = ["day", "ticker", "from_weight", "to_weight", "traded"]
    if not parts:
        return pd.DataFrame({c: pd.Series(dtype=float) for c in columns})
    day_idx = np.concatenate([np.full(len(c), e) for e, c, _, _ in parts])
    cols = np.concatenate([c for _, c, _, _ in parts])
    before = np.concatenate([f for _, _, f, _ in parts])
    after = np.concatenate([t for _, _, _, t in parts])
    return pd.DataFrame(
        {
            "day": days[day_idx],
            "ticker": np.asarray(tickers, dtype=object)[cols],
            "from_weight": before,
            "to_weight": after,
            "traded": np.abs(after - before),
        }
    )


def _drift(
    tau: np.ndarray,
    close: np.ndarray,
    e: int,
    last: int,
    *,
    gross: np.ndarray,
    held: np.ndarray,
    start: int,
    tickers: list[str],
    days: pd.DatetimeIndex,
) -> np.ndarray:
    """Driver innehavet `tau` från stängning dag e till och med dag `last`.

    Fyller i bruttoavkastning och innehav för dagarna e+1..last och returnerar
    innehavet på dag `last` före eventuell handel.
    """
    invested = np.flatnonzero(np.abs(tau) > EPS)
    span = slice(e + 1 - start, last + 1 - start)
    if len(invested) == 0:
        held[span] = 0.0
        return np.zeros_like(tau)
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = close[e + 1 : last + 1, invested] / close[e, invested]
    missing = np.isnan(rel)
    if missing.any():
        row, col = np.argwhere(missing)[0]
        msg = f"innehav i {tickers[invested[col]]} saknar pris {days[e + 1 + row].date()}"
        raise BacktestError(msg)
    cash = 1.0 - float(tau.sum())
    positions = rel * tau[invested]  # värde per innehav, i andelar av värdet dag e
    value = cash + positions.sum(axis=1)
    if (value <= EPS).any():
        row = int(np.flatnonzero(value <= EPS)[0])
        msg = f"portföljens värde gick till noll eller under {days[e + 1 + row].date()}"
        raise BacktestError(msg)
    previous = np.concatenate(([1.0], value[:-1]))
    gross[span] = value / previous - 1.0
    block = np.zeros((len(value), len(tau)))
    block[:, invested] = positions / value[:, None]
    held[span] = block
    end_weights: np.ndarray = block[-1].copy()
    return end_weights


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
