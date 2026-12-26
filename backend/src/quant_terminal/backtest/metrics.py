"""Nyckeltal för backtester.

Konventioner:
- 252 handelsdagar per år.
- Riskfri ränta 0 %, i linje med att kassa ger 0 % i motorn (ADR-0004).
- Kapitalkurvan startar på 1,0 före första dagen; drawdown räknas från den nivån.
- Ett nyckeltal som inte går att räkna (för kort serie, ingen variation) blir `None`
  och förklaras i `notes`, i stället för NaN eller ett krascherande fel.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import BacktestResult

TRADING_DAYS = 252
SQRT_YEAR = math.sqrt(TRADING_DAYS)
MIN_DAYS = 2  # minsta antal dagar för spridningsmått
_TINY = 1e-14


@dataclass(frozen=True)
class Metrics:
    """Sammanfattande nyckeltal för en körning."""

    days: int
    start: str | None
    end: str | None
    total_return: float
    cagr: float | None
    volatility: float | None
    sharpe: float | None
    sortino: float | None
    max_drawdown: float
    max_drawdown_days: int
    calmar: float | None
    turnover_per_year: float | None
    costs_per_year: float | None
    win_rate: float | None
    benchmark: str | None = None
    beta: float | None = None
    alpha: float | None = None
    tracking_error: float | None = None
    information_ratio: float | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        """Som ordbok, med notes som lista (för JSON)."""
        d = asdict(self)
        d["notes"] = list(self.notes)
        return d


def _finite(x: float) -> float | None:
    return float(x) if math.isfinite(x) else None


def drawdown(returns: pd.Series) -> pd.Series:
    """Drawdown-serie: avstånd från högsta kapitalnivån hittills (0 eller negativt)."""
    equity = (1.0 + returns).cumprod()
    peak = equity.cummax().clip(lower=1.0)
    return (equity / peak - 1.0).rename("drawdown")


def _longest_underwater(dd: pd.Series) -> int:
    """Längsta antal dagar i följd under tidigare topp."""
    longest = current = 0
    for under in dd.to_numpy() < -_TINY:
        current = current + 1 if under else 0
        longest = max(longest, current)
    return longest


def rolling_sharpe(returns: pd.Series, window: int = 126) -> pd.Series:
    """Rullande årsvis Sharpe. NaN där fönstret inte är fullt eller saknar variation."""
    mean = returns.rolling(window).mean()
    std = returns.rolling(window).std(ddof=1)
    return (mean / std.where(std > _TINY) * math.sqrt(TRADING_DAYS)).rename("rullande_sharpe")


def benchmark_returns(data: MarketData, ticker: str, index: pd.DatetimeIndex) -> pd.Series:
    """Referensens dagliga avkastning på körningens dagar (justerade priser).

    Referensen köps till samma stängning som portföljens första handel, så första
    dagen i `index` får avkastningen 0, precis som portföljen.
    """
    if ticker not in data.close.columns:
        msg = f"referensen {ticker} finns inte i datan"
        raise ValueError(msg)
    return align_benchmark(data.close[ticker].pct_change().rename(ticker), index)


def align_benchmark(full: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """Referensens avkastning på körningens dagar, med 0 första dagen."""
    aligned = full.reindex(index)
    if len(aligned):
        aligned.iloc[0] = 0.0
    return aligned


def compute_metrics(result: BacktestResult, benchmark: pd.Series | None = None) -> Metrics:
    """Räkna nyckeltal för en körning, eventuellt mot en referensserie med avkastning."""
    return metrics_from_returns(
        result.returns,
        turnover=result.turnover,
        costs=result.costs,
        benchmark=benchmark,
    )


def _risk(values: np.ndarray, notes: list[str]) -> dict[str, float | None]:
    """Volatilitet, Sharpe och Sortino (årstakt, riskfri ränta 0)."""
    out: dict[str, float | None] = {"volatility": None, "sharpe": None, "sortino": None}
    if len(values) < MIN_DAYS:
        notes.append(f"för kort serie för volatilitet och Sharpe (minst {MIN_DAYS} dagar)")
        return out
    std = float(np.std(values, ddof=1))
    mean = float(np.mean(values))
    if std <= _TINY:
        out["volatility"] = 0.0
        notes.append("ingen variation i avkastningen: Sharpe är odefinierad")
    else:
        out["volatility"] = std * SQRT_YEAR
        out["sharpe"] = mean / std * SQRT_YEAR
    downside = math.sqrt(float(np.mean(np.minimum(values, 0.0) ** 2)))
    if downside <= _TINY:
        notes.append("inga förlustdagar: Sortino är odefinierad")
    else:
        out["sortino"] = mean / downside * SQRT_YEAR
    return out


def _versus(r: pd.Series, benchmark: pd.Series, notes: list[str]) -> dict[str, float | None]:
    """Beta, alfa (årstakt), tracking error och information ratio mot en referens."""
    name = str(benchmark.name)
    out: dict[str, float | None] = {
        "beta": None, "alpha": None, "tracking_error": None, "information_ratio": None,
    }  # fmt: skip
    joined = pd.DataFrame({"p": r, "b": benchmark.astype(float).reindex(r.index)}).dropna()
    if len(joined) < MIN_DAYS:
        notes.append(f"för få gemensamma dagar med {name} för beta och alfa")
        return out
    p, b = joined["p"].to_numpy(), joined["b"].to_numpy()
    var_b = float(np.var(b, ddof=1))
    if var_b <= _TINY:
        notes.append(f"{name} saknar variation: beta är odefinierad")
    else:
        beta = float(np.cov(p, b, ddof=1)[0, 1]) / var_b
        out["beta"] = beta
        out["alpha"] = (float(p.mean()) - beta * float(b.mean())) * TRADING_DAYS
    active = p - b
    te_daily = float(np.std(active, ddof=1))
    if te_daily <= _TINY:
        out["tracking_error"] = 0.0
        notes.append(f"samma variation som {name}: information ratio är odefinierad")
    else:
        out["tracking_error"] = te_daily * SQRT_YEAR
        out["information_ratio"] = float(active.mean()) * TRADING_DAYS / (te_daily * SQRT_YEAR)
    return out


def _cagr(equity_end: float, years: float, notes: list[str]) -> float | None:
    if equity_end <= 0:
        notes.append("kapitalet gick till noll eller under")
        return -1.0
    return _finite(equity_end ** (1.0 / years) - 1.0)


def metrics_from_returns(
    returns: pd.Series,
    *,
    turnover: pd.Series | None = None,
    costs: pd.Series | None = None,
    benchmark: pd.Series | None = None,
) -> Metrics:
    """Nyckeltal från en serie med dagliga nettoavkastningar."""
    r = returns.astype(float).dropna()
    n = len(r)
    bench_name = None if benchmark is None else str(benchmark.name)
    if n == 0:
        return Metrics(
            days=0, start=None, end=None, total_return=0.0, cagr=None, volatility=None,
            sharpe=None, sortino=None, max_drawdown=0.0, max_drawdown_days=0, calmar=None,
            turnover_per_year=None, costs_per_year=None, win_rate=None,
            benchmark=bench_name, notes=("serien är tom",),
        )  # fmt: skip

    notes: list[str] = []
    values = r.to_numpy()
    equity_end = float(np.prod(1.0 + values))
    years = n / TRADING_DAYS
    cagr = _cagr(equity_end, years, notes)
    if n < TRADING_DAYS:
        notes.append(f"kortare än ett år ({n} dagar): årstakten är en uppräkning")
    risk = _risk(values, notes)

    dd = drawdown(r)
    max_dd = float(dd.min())
    calmar = None
    if max_dd < -_TINY and cagr is not None:
        calmar = cagr / abs(max_dd)
    elif cagr is not None:
        notes.append("ingen drawdown: Calmar är odefinierad")

    active_days = values != 0.0
    win_rate = float((values[active_days] > 0).mean()) if active_days.any() else None
    if win_rate is None:
        notes.append("inga dagar med avkastning: andel vinstdagar är odefinierad")

    def per_year(s: pd.Series | None) -> float | None:
        return None if s is None else float(s.reindex(r.index).fillna(0.0).sum()) / years

    versus = _versus(r, benchmark, notes) if benchmark is not None else {}
    dated = isinstance(r.index, pd.DatetimeIndex)
    return Metrics(
        days=n,
        start=str(r.index[0].date()) if dated else None,
        end=str(r.index[-1].date()) if dated else None,
        total_return=equity_end - 1.0,
        cagr=cagr,
        volatility=risk["volatility"],
        sharpe=risk["sharpe"],
        sortino=risk["sortino"],
        max_drawdown=max_dd,
        max_drawdown_days=_longest_underwater(dd),
        calmar=calmar,
        turnover_per_year=per_year(turnover),
        costs_per_year=per_year(costs),
        win_rate=win_rate,
        benchmark=bench_name,
        beta=versus.get("beta"),
        alpha=versus.get("alpha"),
        tracking_error=versus.get("tracking_error"),
        information_ratio=versus.get("information_ratio"),
        notes=tuple(notes),
    )
