"""NautilusTrader som andra motor (#73).

Samma strategiklasser och samma målvikter körs i NautilusTrader (LGPL-3.0), en
händelsestyrd motor med hela aktier, en kassa som inte får bli negativ och avgifter
på varje affär. Skillnaden mot den vektoriserade motorn visar hur mycket dess
förenklingar (bråkdelar av aktier, kostnader som andel) påverkar resultatet.

Tidsreglerna är desamma (ADR-0004): beslut vid stängning dag *t* handlas till
stängningskursen dag *t* + `delay_days`. Varje dag blir en stapel per ticker med
justerade priser. När dagens sista stapel har kommit lägger strategin marknadsorder,
som fylls till stängningskursen. Försäljningar läggs före köp, så att kassan räcker.

Storlekar: målvikt gånger det portföljvärde som finns kvar efter dagens avgifter,
avrundat mot noll till hela aktier. Avgifterna för dagens alla affärer, även
försäljningarna, räknas in, så att kassan aldrig blir negativ. Courtage och
slippage läggs som avgift på handlat belopp (taker fee). Blankande strategier körs
på ett marginalkonto.

Resultatet räknas ur fyllnaderna: antal aktier, pris och avgift per affär, och
värderas med samma stängningskurser som den vektoriserade motorn. Det blir ett
`BacktestResult` med samma form, så nyckeltal, rapport och register fungerar som
vanligt.

Paketet är ett valfritt beroende (`uv sync --extra nautilus`). Det finns i
Docker-avbilden och i CI på Linux.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import inspect
import warnings
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import (
    EPS,
    BacktestError,
    BacktestResult,
    EngineConfig,
    _check_target,
    _execution_plan,
)

ENGINE_NAME = "nautilus"
DEFAULT_CAPITAL = 1_000_000.0
PRICE_PRECISION = 6  # justerade priser kan vara små (en bråkdel av en dollar)
BAR_VOLUME = 10_000_000_000  # volymen används inte för fyllnaden, men får inte begränsa den
CLOSE_HOUR = 21  # staplarnas tid: stängning i New York, uttryckt i UTC
SAFETY = 1e-6  # liten marginal för att avgifterna avrundas till cent
SHORTFALL_WARNING = 0.005  # varna om mer än en halv procentenhet inte blev investerad


class NautilusUnavailableError(BacktestError):
    """NautilusTrader är inte installerat i den här miljön."""


def available() -> bool:
    """Sant om NautilusTrader kan importeras."""
    return importlib.util.find_spec("nautilus_trader") is not None


def version() -> str | None:
    """Installerad version, ur paketets metadata (utan att importera det)."""
    try:
        return importlib.metadata.version("nautilus_trader")
    except importlib.metadata.PackageNotFoundError:
        return None


def engine_hash() -> str:
    """Hash av adapterns kod och Nautilus-versionen, för körregistret."""
    h = hashlib.sha256()
    h.update(inspect.getsource(inspect.getmodule(engine_hash)).encode())  # type: ignore[arg-type]
    h.update((version() or "saknas").encode())
    return h.hexdigest()


@dataclass(frozen=True)
class Fill:
    """En fyllnad: dagindex, ticker, antal med tecken, pris och avgift."""

    day: int
    ticker: str
    quantity: float
    price: float
    commission: float


def _require() -> None:
    if not available():
        msg = (
            "NautilusTrader är inte installerat. I Docker finns det redan; lokalt: "
            "cd backend && uv sync --extra nautilus"
        )
        raise NautilusUnavailableError(msg)


def _timestamp_ns(day: pd.Timestamp) -> int:
    return int((day.normalize() + pd.Timedelta(hours=CLOSE_HOUR)).value)


def _add_market(
    engine: Any, venue: Any, close: pd.DataFrame, active: list[str], *, first: int, fee: Decimal
) -> tuple[dict[str, Any], dict[str, str], dict[int, int], dict[int, int]]:
    """Lägger till en aktie och dagsstaplar per ticker.

    Returnerar instrumenten, ticker per instrument-id, antal staplar per tidpunkt
    (så att strategin vet när dagens sista har kommit) och dagindex per tidpunkt.
    """
    from nautilus_trader.model.currencies import USD  # noqa: PLC0415
    from nautilus_trader.model.data import Bar, BarType  # noqa: PLC0415
    from nautilus_trader.model.identifiers import InstrumentId, Symbol  # noqa: PLC0415
    from nautilus_trader.model.instruments import Equity  # noqa: PLC0415
    from nautilus_trader.model.objects import Price, Quantity  # noqa: PLC0415

    days = pd.DatetimeIndex(close.index)
    columns = {t: i for i, t in enumerate(close.columns)}
    prices = close.to_numpy(dtype=np.float64)
    instruments: dict[str, Any] = {}
    by_id: dict[str, str] = {}
    expected: dict[int, int] = {}
    ts_to_day: dict[int, int] = {}
    for ticker in active:
        instrument = Equity(
            InstrumentId(Symbol(ticker), venue),
            Symbol(ticker),
            USD,
            PRICE_PRECISION,
            Price(10.0**-PRICE_PRECISION, PRICE_PRECISION),
            Quantity.from_int(1),
            0,
            0,
            maker_fee=fee,
            taker_fee=fee,
        )
        engine.add_instrument(instrument)
        instruments[ticker] = instrument
        by_id[str(instrument.id)] = ticker
        bar_type = BarType.from_str(f"{instrument.id}-1-DAY-LAST-EXTERNAL")
        column = prices[:, columns[ticker]]
        bars = []
        for k in range(first, len(days)):
            value = column[k]
            if not np.isfinite(value) or value <= 0:
                continue
            ts = _timestamp_ns(days[k])
            p = Price(float(value), PRICE_PRECISION)
            bars.append(Bar(bar_type, p, p, p, p, Quantity.from_int(BAR_VOLUME), ts, ts))
            expected[ts] = expected.get(ts, 0) + 1
            ts_to_day[ts] = k
        if bars:
            engine.add_data(bars)
    return instruments, by_id, expected, ts_to_day


def _simulate(
    close: pd.DataFrame,
    plan: dict[int, np.ndarray],
    active: list[str],
    *,
    capital: float,
    rate: float,
    allow_short: bool,
    max_gross: float,
) -> tuple[list[Fill], list[str]]:
    """Kör NautilusTrader och returnerar fyllnaderna och eventuella nekade order."""
    from nautilus_trader.backtest.engine import (  # noqa: PLC0415
        BacktestEngine,
        BacktestEngineConfig,
    )
    from nautilus_trader.config import LoggingConfig, StrategyConfig  # noqa: PLC0415
    from nautilus_trader.model.currencies import USD  # noqa: PLC0415
    from nautilus_trader.model.data import BarType  # noqa: PLC0415
    from nautilus_trader.model.enums import (  # noqa: PLC0415
        AccountType,
        OmsType,
        OrderSide,
        TimeInForce,
    )
    from nautilus_trader.model.identifiers import (  # noqa: PLC0415
        TraderId,
        Venue,
    )
    from nautilus_trader.model.objects import Money, Quantity  # noqa: PLC0415
    from nautilus_trader.trading.strategy import Strategy as NautilusStrategy  # noqa: PLC0415

    days = pd.DatetimeIndex(close.index)
    venue = Venue("SIM")
    fee = Decimal(str(rate))
    columns = {t: i for i, t in enumerate(close.columns)}
    prices = close.to_numpy(dtype=np.float64)

    engine = BacktestEngine(
        BacktestEngineConfig(
            trader_id=TraderId("QT-001"), logging=LoggingConfig(bypass_logging=True)
        )
    )
    account = AccountType.MARGIN if allow_short else AccountType.CASH
    engine.add_venue(
        venue,
        OmsType.NETTING,
        account,
        [Money(capital, USD)],
        base_currency=USD,
        default_leverage=Decimal(str(max(1.0, max_gross))) if allow_short else None,
    )
    instruments, by_id, expected, ts_to_day = _add_market(
        engine, venue, close, active, first=min(plan), fee=fee
    )
    first = min(plan)
    targets = {_timestamp_ns(days[k]): w for k, w in plan.items()}
    active_index = [columns[t] for t in active]

    class Rebalancer(NautilusStrategy):  # type: ignore[misc]
        """Lägger order mot målvikterna när dagens sista stapel har kommit."""

        def __init__(self) -> None:
            super().__init__(StrategyConfig(strategy_id="QT-REBALANCE-001"))
            self.seen: dict[int, int] = {}
            self.cash = capital
            self.shares = dict.fromkeys(active, 0.0)
            self.fills: list[Fill] = []
            self.problems: list[str] = []
            self.last_ts = 0

        def on_start(self) -> None:
            for instrument in instruments.values():
                self.subscribe_bars(BarType.from_str(f"{instrument.id}-1-DAY-LAST-EXTERNAL"))

        def on_bar(self, bar: Any) -> None:
            ts = int(bar.ts_event)
            self.last_ts = ts
            self.seen[ts] = self.seen.get(ts, 0) + 1
            if self.seen[ts] == expected[ts] and ts in targets:
                self.rebalance(ts_to_day[ts], targets[ts])

        def targets(self, k: int, weights: np.ndarray, budget: float) -> dict[str, float]:
            row = prices[k]
            out: dict[str, float] = {}
            for t, j in zip(active, active_index, strict=True):
                w = float(weights[j])
                out[t] = 0.0 if abs(w) <= EPS else float(np.trunc(w * budget / row[j]))
            return out

        def rebalance(self, k: int, weights: np.ndarray) -> None:
            row = prices[k]
            value = self.cash
            for t, j in zip(active, active_index, strict=True):
                if self.shares[t]:
                    value += self.shares[t] * row[j]
            # Avgifterna för alla dagens affärer dras från det som investeras. Två varv
            # räcker, eftersom avgifterna bara ändras lite när storlekarna krymper.
            budget = value * (1.0 - SAFETY)
            for _ in range(2):
                wanted = self.targets(k, weights, budget)
                traded = sum(
                    abs(wanted[t] - self.shares[t]) * row[j]
                    for t, j in zip(active, active_index, strict=True)
                )
                budget = (value - traded * rate) * (1.0 - SAFETY)
            wanted = self.targets(k, weights, budget)
            orders: list[tuple[float, str]] = []
            for t in active:
                delta = wanted[t] - self.shares[t]
                if delta != 0:
                    orders.append((delta, t))
            # Sälj först, så att kassan räcker till köpen.
            for delta, t in sorted(orders):
                side = OrderSide.BUY if delta > 0 else OrderSide.SELL
                order = self.order_factory.market(
                    instruments[t].id,
                    side,
                    Quantity.from_int(int(abs(delta))),
                    time_in_force=TimeInForce.DAY,
                )
                self.submit_order(order)

        def on_order_filled(self, event: Any) -> None:
            ticker = by_id[str(event.instrument_id)]
            qty = float(event.last_qty)
            if event.order_side == OrderSide.SELL:
                qty = -qty
            px = float(event.last_px)
            commission = float(event.commission.as_double())
            self.cash -= qty * px + commission
            self.shares[ticker] += qty
            self.fills.append(Fill(ts_to_day[int(event.ts_event)], ticker, qty, px, commission))

        def on_order_denied(self, event: Any) -> None:
            self.problems.append(f"order nekad: {event.reason}")

        def on_order_rejected(self, event: Any) -> None:
            self.problems.append(f"order avvisad: {event.reason}")

    strategy = Rebalancer()
    engine.add_strategy(strategy)
    try:
        with warnings.catch_warnings():
            # Nautilus anropar pandas Timestamp.utcnow, som pandas 3 varnar för.
            warnings.filterwarnings("ignore", message=r"Timestamp\.utcnow is deprecated")
            engine.run()
    finally:
        engine.dispose()
    if expected and strategy.last_ts != max(expected):
        # Nautilus avbryter till exempel om kassan blir negativ, utan att kasta ett fel.
        stopped = pd.Timestamp(strategy.last_ts).date() if strategy.last_ts else days[first].date()
        msg = (
            f"NautilusTrader avbröt körningen {stopped} (till exempel för att kassan blev "
            "negativ). Resultatet hade blivit ofullständigt."
        )
        raise BacktestError(msg)
    return strategy.fills, strategy.problems


def run_nautilus(
    data: MarketData,
    target: pd.DataFrame,
    config: EngineConfig | None = None,
    *,
    start: date | None = None,
    capital: float = DEFAULT_CAPITAL,
) -> BacktestResult:
    """Kör målvikter i NautilusTrader. Samma in- och utdata som `run_backtest`."""
    _require()
    config = config or EngineConfig()
    if capital <= 0:
        msg = "startkapitalet måste vara större än 0"
        raise BacktestError(msg)
    tickers = list(data.tickers)
    target = target.reindex(columns=tickers).fillna(0.0)
    days = data.days
    close = data.close
    prices = close.to_numpy(dtype=np.float64)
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
    for e, tau in plan.items():
        _check_target(tau, prices[e], tickers, days[e], config)
    weights_used = np.vstack(list(plan.values()))
    active = [t for j, t in enumerate(tickers) if (np.abs(weights_used[:, j]) > EPS).any()]
    first = min(plan)
    fills, problems = _simulate(
        close,
        plan,
        active,
        capital=capital,
        rate=config.costs.rate,
        allow_short=config.allow_short,
        max_gross=config.max_gross,
    )
    return _result(data, fills, problems, plan=plan, first=first, capital=capital, config=config)


def _shortfall(plan: dict[int, np.ndarray], weights: np.ndarray, *, first: int) -> float:
    """Hur mycket mindre som investerades än målvikterna, i snitt efter varje ombalansering."""
    gaps = [float(np.abs(tau).sum() - np.abs(weights[e - first]).sum()) for e, tau in plan.items()]
    return float(np.mean(gaps)) if gaps else 0.0


def _result(
    data: MarketData,
    fills: list[Fill],
    problems: list[str],
    *,
    plan: dict[int, np.ndarray],
    first: int,
    capital: float,
    config: EngineConfig,
) -> BacktestResult:
    """Kapitalkurva, vikter och affärer ur fyllnaderna, värderade med stängningskurserna."""
    tickers = list(data.tickers)
    days = data.days
    index = days[first:]
    n, m = len(index), len(tickers)
    col = {t: j for j, t in enumerate(tickers)}
    prices = data.close.to_numpy(dtype=np.float64)[first:]
    flows = np.zeros((n, m))  # ändring i antal aktier per dag
    cash_flow = np.zeros(n)
    commission = np.zeros(n)
    traded_value = np.zeros(n)
    for f in fills:
        i = f.day - first
        flows[i, col[f.ticker]] += f.quantity
        cash_flow[i] -= f.quantity * f.price + f.commission
        commission[i] += f.commission
        traded_value[i] += abs(f.quantity * f.price)
    shares = np.cumsum(flows, axis=0)
    before = shares - flows  # innehav före dagens handel
    safe = np.where(np.isfinite(prices), prices, 0.0)
    held = np.abs(shares) > 0
    missing = held & ~np.isfinite(prices)
    if missing.any():
        row, column = np.argwhere(missing)[0]
        msg = f"innehav i {tickers[column]} saknar pris {index[row].date()}"
        raise BacktestError(msg)
    cash = capital + np.cumsum(cash_flow)
    positions = shares * safe
    value = cash + positions.sum(axis=1)
    if (value <= EPS).any():
        row = int(np.flatnonzero(value <= EPS)[0])
        msg = f"portföljens värde gick till noll eller under {index[row].date()}"
        raise BacktestError(msg)
    previous = np.concatenate(([capital], value[:-1]))
    net = value / previous - 1.0
    cost_frac = commission / previous
    pre_trade_value = (cash - cash_flow) + (before * safe).sum(axis=1)
    turnover = traded_value / previous
    weights = positions / value[:, None]
    trades = _trades(
        fills,
        first=first,
        index=index,
        tickers=tickers,
        before=before,
        after=shares,
        prices=safe,
        pre_value=pre_trade_value,
        value=value,
    )
    warnings = list(data.warnings)
    warnings.extend(sorted(set(problems)))
    shortfall = _shortfall(plan, weights, first=first)
    if shortfall > SHORTFALL_WARNING:
        warnings.append(
            f"efter varje ombalansering var i snitt {shortfall * 100:.2f} procentenheter mindre "
            "investerat än målvikterna, på grund av hela aktier och marginalen för avgifter"
        )
    returns = pd.Series(net, index=index, name="avkastning")
    return BacktestResult(
        returns=returns,
        gross_returns=pd.Series(net + cost_frac, index=index, name="brutto"),
        equity=(1.0 + returns).cumprod().rename("kapital"),
        weights=pd.DataFrame(weights, index=index, columns=tickers),
        turnover=pd.Series(turnover, index=index, name="omsättning"),
        costs=pd.Series(cost_frac, index=index, name="kostnad"),
        trades=trades,
        config=config,
        snapshot=data.snapshot,
        warnings=tuple(warnings),
    )


def _trades(
    fills: list[Fill],
    *,
    first: int,
    index: pd.DatetimeIndex,
    tickers: list[str],
    before: np.ndarray,
    after: np.ndarray,
    prices: np.ndarray,
    pre_value: np.ndarray,
    value: np.ndarray,
) -> pd.DataFrame:
    """Affärslistan i samma form som den vektoriserade motorns."""
    columns = ["day", "ticker", "from_weight", "to_weight", "traded"]
    seen: dict[tuple[int, str], None] = {}
    for f in fills:
        seen[(f.day - first, f.ticker)] = None
    if not seen:
        return pd.DataFrame({c: pd.Series(dtype=float) for c in columns})
    col = {t: j for j, t in enumerate(tickers)}
    rows = []
    for i, ticker in sorted(seen, key=lambda key: (key[0], col[key[1]])):
        j = col[ticker]
        from_w = before[i, j] * prices[i, j] / pre_value[i]
        to_w = after[i, j] * prices[i, j] / value[i]
        rows.append(
            {
                "day": index[i],
                "ticker": ticker,
                "from_weight": from_w,
                "to_weight": to_w,
                "traded": abs((after[i, j] - before[i, j]) * prices[i, j]) / pre_value[i],
            }
        )
    return pd.DataFrame(rows, columns=columns)
