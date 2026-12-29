"""Resultatrapport för en sparad körning (#69).

Rapporten räknas ur körningens resultatfiler och marknadsdatan för samma version av
datasjön. Ingenting körs om. Innehållet:

- avkastning per månad och per år, för strategin och referensen
- rullande Sharpe, volatilitet och beta (6 och 12 månader)
- de djupaste drawdown-perioderna
- bidrag per ticker till bruttoavkastningen
- positioner (sammanhängande innehav), ombalanseringar och affärer

Bidragen länkas med Cariños metod. Ett dagligt bidrag är vikten vid föregående
stängning gånger tickerns avkastning, och summan över tickers är dagens
bruttoavkastning. Dagarna sätts samman med faktorerna k_t / K, där
k_t = ln(1 + r_t) / r_t och K = ln(1 + R) / R. Då blir summan av bidragen exakt den
sammansatta bruttoavkastningen R, i stället för ungefär.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from quant_terminal.backtest.engine import EPS
from quant_terminal.backtest.metrics import SQRT_YEAR, drawdown
from quant_terminal.backtest.stats import SharpeSignificance

ROLLING_WINDOWS = {"6m": 126, "12m": 252}
TOP_DRAWDOWNS = 5
_TINY = 1e-14
_RESIDUAL_TOLERANCE = 1e-9  # största tillåtna avvikelse per dag mellan bidrag och brutto


@dataclass(frozen=True)
class PeriodReturn:
    """Avkastning för en månad eller ett år. `month` är None för hela år."""

    year: int
    month: int | None
    strategy: float
    benchmark: float | None
    days: int


@dataclass(frozen=True)
class DrawdownPeriod:
    """En period under tidigare topp: från toppen via botten till återhämtningen."""

    peak: str
    trough: str
    recovery: str | None  # None: inte återhämtad vid periodens slut
    depth: float
    days_to_trough: int
    days_to_recovery: int | None
    days: int  # handelsdagar från toppen till återhämtningen (eller till slutet)


@dataclass(frozen=True)
class Contribution:
    """Bidrag från en ticker till bruttoavkastningen över hela perioden."""

    ticker: str
    contribution: float
    average_weight: float  # snittvikt de dagar tickern hölls
    days_held: int


@dataclass(frozen=True)
class Position:
    """Ett sammanhängande innehav i en ticker."""

    ticker: str
    side: str  # "lång" eller "kort"
    entry: str
    exit: str | None  # None: öppen vid periodens slut
    days: int
    average_weight: float
    price_return: float | None  # tickerns egen avkastning under innehavet
    contribution: float  # bidrag till portföljens bruttoavkastning


@dataclass(frozen=True)
class Rebalance:
    """En dag med handel."""

    day: str
    trades: int
    turnover: float
    cost: float


@dataclass(frozen=True)
class Trade:
    """En ändrad vikt i en ticker."""

    day: str
    ticker: str
    from_weight: float
    to_weight: float
    traded: float
    cost: float
    price: float | None


@dataclass(frozen=True)
class RollingPoint:
    """Rullande mått en dag. None där fönstret inte är fullt."""

    day: str
    sharpe_6m: float | None
    sharpe_12m: float | None
    volatility_6m: float | None
    volatility_12m: float | None
    beta_6m: float | None
    beta_12m: float | None


@dataclass(frozen=True)
class Report:
    """Hela rapporten. `to_dict` ger en form som går att skicka som JSON."""

    start: str | None
    end: str | None
    benchmark: str | None
    gross_return: float
    net_return: float
    cost_drag: float  # bruttoavkastning minus nettoavkastning
    monthly: list[PeriodReturn]
    yearly: list[PeriodReturn]
    rolling: list[RollingPoint]
    drawdowns: list[DrawdownPeriod]
    contributions: list[Contribution]
    positions: list[Position]
    rebalances: list[Rebalance]
    trades: list[Trade]
    notes: list[str] = field(default_factory=list)
    # Hur säker Sharpe är, med hänsyn till prövade varianter (#70). None för korta serier.
    significance: SharpeSignificance | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _day(ts: pd.Timestamp) -> str:
    return str(ts.date())


def _opt(x: float) -> float | None:
    return float(x) if math.isfinite(x) else None


def _compound(r: pd.Series) -> float:
    return float(np.prod(1.0 + r.to_numpy(dtype=np.float64)) - 1.0)


def period_returns(
    returns: pd.Series, benchmark: pd.Series | None = None
) -> tuple[list[PeriodReturn], list[PeriodReturn]]:
    """Sammansatt avkastning per kalendermånad och per år."""
    index = pd.DatetimeIndex(returns.index)
    bench = None if benchmark is None else benchmark.reindex(index)
    monthly: list[PeriodReturn] = []
    yearly: list[PeriodReturn] = []
    for (year, month), r in returns.groupby([index.year, index.month]):
        b = None
        if bench is not None:
            part = bench.loc[r.index]
            b = None if part.isna().all() else _compound(part.fillna(0.0))
        monthly.append(PeriodReturn(int(year), int(month), _compound(r), b, len(r)))
    for year, r in returns.groupby(index.year):
        b = None
        if bench is not None:
            part = bench.loc[r.index]
            b = None if part.isna().all() else _compound(part.fillna(0.0))
        yearly.append(PeriodReturn(int(year), None, _compound(r), b, len(r)))
    return monthly, yearly


def rolling_metrics(returns: pd.Series, benchmark: pd.Series | None = None) -> list[RollingPoint]:
    """Rullande Sharpe, volatilitet och beta i årstakt, för 6 och 12 månader."""
    r = returns.astype(float)
    cols: dict[str, pd.Series] = {}
    for label, window in ROLLING_WINDOWS.items():
        mean = r.rolling(window).mean()
        std = r.rolling(window).std(ddof=1)
        cols[f"sharpe_{label}"] = mean / std.where(std > _TINY) * SQRT_YEAR
        cols[f"volatility_{label}"] = std * SQRT_YEAR
        if benchmark is None:
            cols[f"beta_{label}"] = pd.Series(np.nan, index=r.index)
        else:
            b = benchmark.reindex(r.index).astype(float)
            cov = r.rolling(window).cov(b)
            var = b.rolling(window).var()
            cols[f"beta_{label}"] = cov / var.where(var > _TINY)
    frame = pd.DataFrame(cols, index=r.index)
    out: list[RollingPoint] = []
    for day, row in frame.iterrows():
        values = {k: _opt(float(v)) for k, v in row.items()}
        out.append(RollingPoint(day=_day(day), **values))
    return out


def drawdown_periods(returns: pd.Series, top: int = TOP_DRAWDOWNS) -> list[DrawdownPeriod]:
    """De djupaste perioderna under tidigare topp, djupast först."""
    dd = drawdown(returns)
    days = pd.DatetimeIndex(dd.index)
    under = dd.to_numpy() < -_TINY
    periods: list[DrawdownPeriod] = []
    i, n = 0, len(dd)
    while i < n:
        if not under[i]:
            i += 1
            continue
        j = i
        while j < n and under[j]:
            j += 1
        # Toppen är dagen före första dagen under, eller startnivån (1,0) före första dagen.
        peak_pos = i - 1 if i > 0 else 0
        segment = dd.iloc[i:j]
        trough_pos = i + int(np.argmin(segment.to_numpy()))
        recovered = j < n
        periods.append(
            DrawdownPeriod(
                peak=_day(days[peak_pos]),
                trough=_day(days[trough_pos]),
                recovery=_day(days[j]) if recovered else None,
                depth=float(segment.min()),
                days_to_trough=trough_pos - peak_pos,
                days_to_recovery=j - trough_pos if recovered else None,
                days=(j if recovered else n - 1) - peak_pos,
            )
        )
        i = j
    periods.sort(key=lambda p: p.depth)
    return periods[:top]


def daily_contributions(weights: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Bidrag per dag och ticker: vikt vid föregående stängning gånger dagens avkastning."""
    prices = close.reindex(index=weights.index, columns=weights.columns).astype(float)
    asset = prices / prices.shift(1) - 1.0
    held = weights.shift(1).fillna(0.0)
    # Där vikten är 0 spelar ett saknat pris ingen roll.
    contrib = (held * asset.fillna(0.0)).where(held.abs() > EPS, 0.0)
    return contrib.astype(float)


def carino_factors(daily: pd.Series) -> pd.Series:
    """Faktorer som gör att summan av viktade dagsbidrag blir den sammansatta avkastningen."""
    r = daily.astype(float).to_numpy()
    total = float(np.prod(1.0 + r) - 1.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.where(np.abs(r) > _TINY, np.log1p(r) / r, 1.0)
    big_k = math.log1p(total) / total if abs(total) > _TINY else 1.0
    return pd.Series(k / big_k, index=daily.index)


def contributions(
    weights: pd.DataFrame, daily: pd.DataFrame, factors: pd.Series
) -> list[Contribution]:
    """Länkade bidrag per ticker, störst (till beloppet) först. Bara tickers som hölls."""
    linked = daily.mul(factors, axis=0).sum()
    held = weights.abs() > EPS
    out: list[Contribution] = []
    for ticker in weights.columns:
        mask = held[ticker]
        days_held = int(mask.sum())
        if days_held == 0:
            continue
        out.append(
            Contribution(
                ticker=str(ticker),
                contribution=float(linked[ticker]),
                average_weight=float(weights.loc[mask, ticker].mean()),
                days_held=days_held,
            )
        )
    out.sort(key=lambda c: -abs(c.contribution))
    return out


def positions(
    weights: pd.DataFrame,
    close: pd.DataFrame | None,
    daily: pd.DataFrame | None,
    factors: pd.Series | None,
) -> list[Position]:
    """Sammanhängande innehav per ticker, i tidsordning.

    Ett innehav börjar på handelsdagen då vikten blir skild från 0 och slutar på
    handelsdagen då den blir 0 (eller byter tecken). Avkastningen från innehavet
    räknas för dagarna efter köpet till och med försäljningen.
    """
    days = pd.DatetimeIndex(weights.index)
    values = weights.to_numpy(dtype=np.float64)
    sign = np.where(values > EPS, 1, np.where(values < -EPS, -1, 0))
    linked = None if daily is None or factors is None else daily.mul(factors, axis=0)
    out: list[Position] = []
    for j, ticker in enumerate(weights.columns):
        s = sign[:, j]
        i = 0
        while i < len(s):
            if s[i] == 0:
                i += 1
                continue
            side = s[i]
            k = i
            while k < len(s) and s[k] == side:
                k += 1
            closed = k < len(s)
            last = k if closed else len(s) - 1  # försäljningsdagen eller sista dagen
            price_return = None
            if close is not None and ticker in close.columns:
                p0, p1 = close[ticker].get(days[i]), close[ticker].get(days[last])
                if p0 is not None and p1 is not None and p0 > 0 and np.isfinite(p1):
                    price_return = float(p1 / p0 - 1.0)
            contribution = 0.0
            if linked is not None:
                contribution = float(linked[ticker].iloc[i + 1 : last + 1].sum())
            out.append(
                Position(
                    ticker=str(ticker),
                    side="lång" if side > 0 else "kort",
                    entry=_day(days[i]),
                    exit=_day(days[k]) if closed else None,
                    days=last - i,
                    average_weight=float(values[i:k, j].mean()),
                    price_return=price_return,
                    contribution=contribution,
                )
            )
            i = k
    out.sort(key=lambda p: (p.entry, p.ticker))
    return out


def trade_list(
    trades: pd.DataFrame, cost_rate: float, close: pd.DataFrame | None
) -> tuple[list[Trade], list[Rebalance]]:
    """Affärerna med kostnad och pris, och en sammanfattning per handelsdag."""
    items: list[Trade] = []
    for row in trades.itertuples(index=False):
        day = pd.Timestamp(row.day)
        price = None
        if close is not None and row.ticker in close.columns:
            value = close[row.ticker].get(day)
            price = _opt(float(value)) if value is not None else None
        items.append(
            Trade(
                day=_day(day),
                ticker=str(row.ticker),
                from_weight=float(row.from_weight),
                to_weight=float(row.to_weight),
                traded=float(row.traded),
                cost=float(row.traded) * cost_rate,
                price=price,
            )
        )
    rebalances: list[Rebalance] = []
    if len(trades):
        grouped = trades.groupby(pd.to_datetime(trades["day"]))["traded"]
        for day, traded in grouped:
            total = float(traded.sum())
            rebalances.append(
                Rebalance(day=_day(day), trades=len(traded), turnover=total, cost=total * cost_rate)
            )
    return items, rebalances


def build_report(
    artifacts: dict[str, pd.DataFrame],
    *,
    cost_rate: float,
    close: pd.DataFrame | None = None,
    benchmark: pd.Series | None = None,
) -> Report:
    """Rapporten för en körning.

    `artifacts` är körningens resultatfiler (returns, weights, trades). `close` är
    justerade stängningskurser ur samma version av datasjön, och `benchmark` är
    referensens dagliga avkastning på körningens dagar. Saknas de blir bidrag,
    positionernas avkastning och referensens kolumner tomma, med en förklaring.
    """
    notes: list[str] = []
    returns_frame = artifacts["returns"]
    net = returns_frame["returns"].astype(float)
    gross = returns_frame["gross_returns"].astype(float)
    weights = artifacts["weights"].astype(float)
    if benchmark is None:
        notes.append("ingen referens: referensens kolumner och beta saknas")
    monthly, yearly = period_returns(net, benchmark)

    daily = factors = None
    contrib: list[Contribution] = []
    if close is None:
        notes.append("marknadsdatan för körningens version saknas: bidrag per ticker saknas")
    else:
        daily = daily_contributions(weights, close)
        factors = carino_factors(gross)
        contrib = contributions(weights, daily, factors)
        residual = float(np.max(np.abs(daily.sum(axis=1).to_numpy() - gross.to_numpy())))
        if residual > _RESIDUAL_TOLERANCE:
            notes.append(
                f"bidragen avviker från bruttoavkastningen med upp till {residual:.2e} per dag"
            )

    trades, rebalances = trade_list(artifacts["trades"], cost_rate, close)
    gross_total = _compound(gross)
    net_total = _compound(net)
    days = pd.DatetimeIndex(net.index)
    return Report(
        start=_day(days[0]) if len(days) else None,
        end=_day(days[-1]) if len(days) else None,
        benchmark=None if benchmark is None else str(benchmark.name),
        gross_return=gross_total,
        net_return=net_total,
        cost_drag=gross_total - net_total,
        monthly=monthly,
        yearly=yearly,
        rolling=rolling_metrics(net, benchmark),
        drawdowns=drawdown_periods(net),
        contributions=contrib,
        positions=positions(weights, close, daily, factors),
        rebalances=rebalances,
        trades=trades,
        notes=notes,
    )
