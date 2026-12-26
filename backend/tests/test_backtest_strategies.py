import numpy as np
import pandas as pd
import pytest

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import EngineConfig, run_backtest
from quant_terminal.backtest.lookahead import check_no_lookahead
from quant_terminal.backtest.strategies import PairsTrading, RelativeStrength, SectorMomentum
from quant_terminal.backtest.strategies.common import emit_on_change, first_trading_day_of_month
from quant_terminal.backtest.strategy import StrategyError, get_strategy, list_strategies

DAYS = pd.bdate_range("2020-01-01", periods=400)


def market(closes: dict[str, np.ndarray], members: list[str], benchmarks: list[str]) -> MarketData:
    rows = []
    for ticker, values in closes.items():
        for d, c in zip(DAYS[: len(values)], values, strict=True):
            if np.isnan(c):
                continue
            rows.append(
                {
                    "ticker": ticker,
                    "day": d.date(),
                    "adj_open": c,
                    "adj_high": c,
                    "adj_low": c,
                    "adj_close": c,
                    "adj_volume": 1.0,
                }
            )
    return MarketData.from_frame(
        pd.DataFrame(rows),
        snapshot="syntetisk",
        universe="test",
        members=members,
        benchmarks=benchmarks,
    )


def random_market(seed: int = 0, n: int = 400) -> MarketData:
    """Slumpvandringar för sex bolag och två referenser. NYA noteras dag 150."""
    rng = np.random.default_rng(seed)
    names = ["A", "B", "C", "D", "E", "NYA", "SMH", "SPY"]
    closes = {t: 100 * np.cumprod(1 + rng.normal(0.0004, 0.02, n)) for t in names}
    # Gör A och B samintegrerade så att parhandeln får signaler.
    closes["B"] = closes["A"] * np.exp(np.cumsum(rng.normal(0, 0.01, n)) * 0.3)
    closes["NYA"][:150] = np.nan
    return market(closes, ["A", "B", "C", "D", "E", "NYA"], ["SMH", "SPY"])


# --- Gemensamt ---


def test_forsta_handelsdagen_i_manaden() -> None:
    days = pd.DatetimeIndex(["2026-01-29", "2026-01-30", "2026-02-02", "2026-02-03", "2026-03-02"])
    assert first_trading_day_of_month(days).tolist() == [
        pd.Timestamp("2026-02-02"),
        pd.Timestamp("2026-03-02"),
    ]
    assert len(first_trading_day_of_month(days[:1])) == 0


def test_skicka_bara_andringar() -> None:
    t = pd.DataFrame({"A": [1.0, 1.0, 0.0, 0.0, 1.0]}, index=DAYS[:5])
    assert emit_on_change(t).index.tolist() == [DAYS[0], DAYS[2], DAYS[4]]


def test_registret_har_referensstrategierna() -> None:
    names = [s.name for s in list_strategies()]
    assert {"momentum", "relativ_styrka", "parhandel"} <= set(names)
    assert isinstance(get_strategy("parhandel"), PairsTrading)
    assert get_strategy("parhandel").allow_short
    assert not get_strategy("momentum").allow_short


# --- Momentum ---


def momentum_market() -> MarketData:
    """Konstant tillväxt per bolag: E snabbast, sedan D, C, B, A. Referensen SMH växer mest."""
    growth = {"A": 0.0001, "B": 0.0002, "C": 0.0003, "D": 0.0004, "E": 0.0005, "SMH": 0.002}
    closes = {t: 100 * (1 + g) ** np.arange(len(DAYS)) for t, g in growth.items()}
    return market(closes, ["A", "B", "C", "D", "E"], ["SMH"])


def test_momentum_valjer_de_snabbaste_bolagen_och_aldrig_referensen() -> None:
    data = momentum_market()
    w = SectorMomentum().weights(data, {"lookback": 60, "skip": 5, "top_n": 2})
    assert (w["SMH"] == 0).all()
    assert (w[["D", "E"]] == 0.5).all().all()
    assert (w[["A", "B", "C"]] == 0).all().all()
    # Första beslut: första månadsskiftet efter att 60 dagars historik finns.
    first_month_days = first_trading_day_of_month(data.days)
    assert w.index[0] == first_month_days[first_month_days >= data.days[60]][0]
    assert list(w.index) == [d for d in first_month_days if d >= w.index[0]]


def test_momentum_hoppar_over_senaste_manaden() -> None:
    # A har legat still men rusar de sista 10 dagarna före beslutet; B växer jämnt.
    n = len(DAYS)
    a = np.full(n, 100.0)
    b = 100 * 1.001 ** np.arange(n)
    decision = int(np.flatnonzero(first_trading_day_of_month(DAYS)[5] == DAYS)[0])
    a[decision - 9 :] = 200.0
    data = market({"A": a, "B": b}, ["A", "B"], [])
    with_skip = SectorMomentum().weights(data, {"lookback": 60, "skip": 21, "top_n": 1})
    without = SectorMomentum().weights(data, {"lookback": 60, "skip": 0, "top_n": 1})
    day = DAYS[decision]
    assert with_skip.loc[day, "B"] == 1.0
    assert without.loc[day, "A"] == 1.0


def test_momentum_kraver_hela_matperioden() -> None:
    data = random_market()
    w = SectorMomentum().weights(data, {"lookback": 60, "skip": 5, "top_n": 6})
    # NYA noteras dag 150 och kan väljas först när 60 dagars historik finns.
    first_nya = w.index[w["NYA"] > 0][0]
    assert data.days.get_loc(first_nya) >= 150 + 60


def test_momentum_ogiltiga_parametrar() -> None:
    with pytest.raises(StrategyError, match="skip måste vara mindre"):
        SectorMomentum().weights(random_market(), {"lookback": 30, "skip": 30})


# --- Relativ styrka ---


def test_relativ_styrka_haller_branschen_i_upptrend_och_kassa_i_nedtrend() -> None:
    n = len(DAYS)
    spy = np.full(n, 100.0)
    # SMH går bättre än SPY i 200 dagar och sämre därefter.
    smh = np.concatenate(
        [100 * 1.002 ** np.arange(200), 100 * 1.002**199 * 0.997 ** np.arange(1, n - 199)]
    )
    data = market({"SMH": smh, "SPY": spy, "A": spy}, ["A"], ["SMH", "SPY"])
    w = RelativeStrength().weights(data, {"sma_days": 20})
    assert w.loc[DAYS[19], "SMH"] == 1.0  # första dagen medelvärdet finns: över
    assert len(w) == 2  # en växling in och en ut
    switch = w.index[1]
    assert w.loc[switch, "SMH"] == 0.0
    ratio = pd.Series(smh / spy, index=DAYS)
    sma = ratio.rolling(20).mean()
    expected = ratio.index[(ratio < sma) & (ratio.index > DAYS[200])][0]
    assert switch == expected


def test_relativ_styrka_absolut_och_band() -> None:
    n = len(DAYS)
    rng = np.random.default_rng(3)
    smh = 100 + np.cumsum(rng.normal(0, 1, n))
    data = market({"SMH": smh, "A": smh}, ["A"], ["SMH"])
    tight = RelativeStrength().weights(data, {"mode": "absolut", "sma_days": 20})
    wide = RelativeStrength().weights(data, {"mode": "absolut", "sma_days": 20, "band": 0.05})
    assert len(wide) < len(tight)  # bandet minskar antalet växlingar
    assert set(tight["SMH"].unique()) <= {0.0, 1.0}


def test_relativ_styrka_saknad_ticker() -> None:
    data = market({"A": np.ones(50)}, ["A"], [])
    with pytest.raises(StrategyError, match="SMH, SPY finns inte"):
        RelativeStrength().weights(data)


# --- Parhandel ---


def test_parhandel_laglogik() -> None:
    z = np.array([np.nan, 0.0, 2.5, 1.0, 0.3, -2.2, -5.0, -3.0, np.nan, 0.1])
    pos = PairsTrading.positions(z, entry=2.0, exit_=0.5, stop=4.0)
    assert np.isnan(pos[0])
    # 2,5: blanka spreaden (-1); kvar till |z| < 0,5; -2,2: köp (+1); -5: stopp;
    # -3: nytt inträde; NaN: läget behålls; 0,1: utträde.
    assert pos[1:].tolist() == [0.0, -1.0, -1.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0]


def test_parhandel_vikter_pa_kant_spread() -> None:
    # B följer A exakt, utom en tillfällig topp i A som ger en känd signal.
    n = 120
    a = 100 * 1.001 ** np.arange(n) * (1 + 0.002 * np.sin(np.arange(n)))
    b = 100 * 1.001 ** np.arange(n)
    a[80:83] *= 1.10  # A blir tillfälligt dyr
    data = market({"A": a, "B": b}, ["A", "B"], [])
    params = {"a": "A", "b": "B", "window": 30, "entry_z": 2.0, "exit_z": 0.5, "stop_z": 0}
    w = PairsTrading().weights(data, params)
    entry = w.index[w["A"] < 0][0]
    assert entry == DAYS[80]
    assert w.loc[entry, "A"] == -0.5
    assert w.loc[entry, "B"] == 0.5
    exit_day = w.index[(w.index > entry) & (w["A"] == 0)][0]
    assert exit_day == DAYS[83]  # toppen är borta, z faller under 0,5
    assert (w.sum(axis=1).abs() < 1e-12).all()  # marknadsneutral


@pytest.mark.parametrize(
    ("params", "match"),
    [
        ({"a": "A", "b": "A"}, "olika bolag"),
        ({"a": "A", "b": "X"}, "X finns inte"),
        ({"a": "A", "b": "B", "entry_z": 1.0, "exit_z": 1.0}, "exit_z"),
    ],
)
def test_parhandel_ogiltiga_parametrar(params: dict[str, object], match: str) -> None:
    with pytest.raises(StrategyError, match=match):
        PairsTrading().weights(random_market(), params)


# --- Alla strategier: inget framåtblickande och körbara i motorn ---

CASES = [
    ("momentum", {"lookback": 60, "skip": 5, "top_n": 3}),
    ("relativ_styrka", {"sma_days": 50}),
    ("relativ_styrka", {"mode": "absolut", "sma_days": 30, "band": 0.01}),
    ("parhandel", {"a": "A", "b": "B", "window": 30, "entry_z": 1.5}),
]


@pytest.mark.parametrize(("name", "params"), CASES)
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_inget_framatblickande(name: str, params: dict[str, object], seed: int) -> None:
    report = check_no_lookahead(get_strategy(name), random_market(seed), params, seed=seed)
    assert report.ok, report.format()


@pytest.mark.parametrize(("name", "params"), CASES)
def test_kors_i_motorn(name: str, params: dict[str, object]) -> None:
    strategy = get_strategy(name)
    data = random_market()
    w = strategy.weights(data, params)
    assert len(w) > 0
    result = run_backtest(data, w, EngineConfig(allow_short=strategy.allow_short))
    assert np.isfinite(result.returns).all()
    assert result.turnover.sum() > 0


# --- Uppvärmning: handeln börjar vid start, signalerna har äldre data (#51) ---


def test_momentum_handlar_fran_startdagen_med_uppvarmning() -> None:
    data = random_market(seed=4)
    start = data.days[250]  # mitt i en månad, långt efter att 60 dagars historik finns
    w = SectorMomentum().weights(data, {"lookback": 60, "skip": 5, "top_n": 2})
    result = run_backtest(data, w, start=start.date())
    assert result.equity.index[0] == start
    assert result.turnover.iloc[0] == pytest.approx(
        1.0
    )  # köper direkt, väntar inte på månadsskiftet


def test_relativ_styrka_ligger_inte_i_kassa_efter_start() -> None:
    n = len(DAYS)
    spy = np.full(n, 100.0)
    smh = 100 * 1.002 ** np.arange(n)  # i positiv trend hela tiden: en enda signal
    data = market({"SMH": smh, "SPY": spy, "A": spy}, ["A"], ["SMH", "SPY"])
    w = RelativeStrength().weights(data, {"sma_days": 20})
    assert len(w) == 1
    result = run_backtest(data, w, start=DAYS[300].date())
    assert (result.weights["SMH"] == 1.0).all()


def test_resultat_fore_en_dag_beror_inte_pa_senare_data() -> None:
    data = random_market(seed=5)
    cut = data.days[320]
    params = {"lookback": 60, "skip": 5, "top_n": 2}
    full = run_backtest(data, SectorMomentum().weights(data, params), start=data.days[200].date())
    short_data = data.truncate(cut)
    short = run_backtest(
        short_data, SectorMomentum().weights(short_data, params), start=data.days[200].date()
    )
    pd.testing.assert_series_equal(full.returns.loc[:cut], short.returns, check_freq=False)
