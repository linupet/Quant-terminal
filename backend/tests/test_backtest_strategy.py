import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import pandas as pd
import pytest

from quant_terminal.backtest import strategy as strategy_module
from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.lookahead import check_no_lookahead
from quant_terminal.backtest.strategy import (
    Param,
    Strategy,
    StrategyError,
    get_strategy,
    list_strategies,
    register,
    validate_weights,
)
from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.universe import Universe

TICKERS = ("AAA", "BBB", "CCC", "NYA")


def synthetic(days: int = 300, seed: int = 1) -> MarketData:
    """Slumpvandring för fyra tickers. NYA börsnoteras dag 100."""
    rng = np.random.default_rng(seed)
    index = pd.bdate_range("2020-01-01", periods=days)
    rows = []
    for t in TICKERS:
        price = 100 * np.cumprod(1 + rng.normal(0.0005, 0.02, days))
        for i, d in enumerate(index):
            if t == "NYA" and i < 100:
                continue
            p = float(price[i])
            rows.append(
                {
                    "ticker": t,
                    "day": d.date(),
                    "adj_open": p,
                    "adj_high": p * 1.01,
                    "adj_low": p * 0.99,
                    "adj_close": p,
                    "adj_volume": 1000.0,
                }
            )
    return MarketData.from_frame(
        pd.DataFrame(rows), snapshot="syntetisk", universe="test", members=TICKERS
    )


class Momentum(Strategy):
    """Korrekt: bästa avkastningen senaste `lookback` dagarna, ombalansering var 21:a dag."""

    name = "test_momentum"
    description = "Test"
    params: ClassVar[tuple[Param, ...]] = (
        Param("lookback", int, 20, "dagar", minimum=2, maximum=250),
        Param("top_n", int, 1, "antal", minimum=1),
    )

    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        score = data.close / data.close.shift(params["lookback"]) - 1
        rebalance = data.days[params["lookback"] :: 21]
        rows = {}
        for day in rebalance:
            best = score.loc[day].dropna().nlargest(params["top_n"]).index
            rows[day] = (
                pd.Series(1.0 / len(best), index=best) if len(best) else pd.Series(dtype=float)
            )
        return pd.DataFrame(rows).T.reindex(columns=data.tickers)


class PeeksTomorrow(Momentum):
    """Fel: väljer efter morgondagens avkastning."""

    name = "test_morgondagen"

    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        tomorrow = data.close.shift(-1) / data.close - 1
        rows = {
            d: (tomorrow.loc[d] == tomorrow.loc[d].max()).astype(float) for d in data.days[::21]
        }
        return pd.DataFrame(rows).T


class FullSampleNormalization(Momentum):
    """Fel: jämför mot medelpriset över hela perioden, som beror på framtiden."""

    name = "test_helperiod"

    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        score = data.close / data.close.mean()
        rows = {d: (score.loc[d] == score.loc[d].max()).astype(float) for d in data.days[30::21]}
        return pd.DataFrame(rows).T


class BackfillsMissing(Momentum):
    """Fel (lömskt): fyller saknade priser bakåt, med värden från framtiden."""

    name = "test_bfill"

    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        filled = data.close.bfill()
        score = filled / filled.shift(10) - 1
        rows = {d: (score.loc[d] == score.loc[d].max()).astype(float) for d in data.days[20::7]}
        return pd.DataFrame(rows).T


# --- Kontrollen av framåtblickande ---


def test_korrekt_strategi_klarar_kontrollen() -> None:
    report = check_no_lookahead(Momentum(), synthetic())
    assert report.ok, report.format()
    assert len(report.cut_days) == 8
    assert "inget framåtblickande" in report.format()


@pytest.mark.parametrize("bad", [PeeksTomorrow, FullSampleNormalization])
def test_felaktig_strategi_fangas(bad: type[Strategy]) -> None:
    report = check_no_lookahead(bad(), synthetic())
    assert not report.ok
    assert "FRAMÅTBLICKANDE" in report.format()
    assert {v.method for v in report.violations} >= {"omslumpad"}


def test_lomsk_bakatfyllning_fangas() -> None:
    # NYA saknar pris de första 100 dagarna. bfill fyller dem med framtida priser,
    # så brytdagar före dag 100 behövs för att se läckaget.
    data = synthetic()
    report = check_no_lookahead(BackfillsMissing(), data.truncate(data.days[150]))
    assert not report.ok


def test_morgondagen_fangas_redan_av_avklippning() -> None:
    report = check_no_lookahead(PeeksTomorrow(), synthetic())
    assert any(v.method == "avklippt" for v in report.violations)


def test_kort_data_ger_tom_rapport() -> None:
    assert check_no_lookahead(Momentum(), synthetic(days=2)).cut_days == []


def test_brytdagar_ar_strategins_beslutsdagar() -> None:
    data = synthetic()
    report = check_no_lookahead(Momentum(), data)
    decisions = {d.date().isoformat() for d in Momentum().weights(data).index}
    assert set(report.cut_days) <= decisions


# --- Parametrar ---


def test_standardvarden_och_overskrivning() -> None:
    assert Momentum.resolve_params() == {"lookback": 20, "top_n": 1}
    assert Momentum.resolve_params({"lookback": "60"}) == {"lookback": 60, "top_n": 1}


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"lookback": 1}, "mindre än minsta"),
        ({"lookback": 999}, "större än högsta"),
        ({"lookback": "abc"}, "inte ett giltigt int"),
        ({"lookback": 2.5}, "inte ett giltigt int"),
        ({"okand": 1}, "okända parametrar okand"),
    ],
)
def test_ogiltiga_parametrar(overrides: dict[str, object], match: str) -> None:
    with pytest.raises(StrategyError, match=match):
        Momentum.resolve_params(overrides)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("ja", True), ("true", True), ("1", True), (False, False), ("nej", False), ("0", False)],
)
def test_bool_parametrar(raw: object, expected: bool) -> None:
    assert Param("x", bool, False, "").coerce(raw) is expected


def test_bool_ogiltig() -> None:
    with pytest.raises(StrategyError):
        Param("x", bool, False, "").coerce("kanske")


def test_float_och_val() -> None:
    assert Param("x", float, 0.0, "", minimum=0).coerce("0.25") == 0.25
    assert Param("x", str, "a", "", choices=("a", "b")).coerce("b") == "b"
    with pytest.raises(StrategyError, match="måste vara ett av a, b"):
        Param("x", str, "a", "", choices=("a", "b")).coerce("c")


# --- Validering av vikter ---


def test_weights_normaliserar() -> None:
    data = synthetic()
    w = Momentum().weights(data)
    assert list(w.columns) == list(TICKERS)
    assert not w.isna().to_numpy().any()
    assert np.allclose(w.sum(axis=1), 1.0)


@pytest.mark.parametrize(
    ("make", "match"),
    [
        (
            lambda d: pd.DataFrame({"AAA": [1.0]}, index=[pd.Timestamp("1999-01-01")]),
            "dagar som inte finns",
        ),
        (lambda d: pd.DataFrame({"ZZZ": [1.0]}, index=[d.days[5]]), "okända tickers: ZZZ"),
        (
            lambda d: pd.DataFrame({"AAA": [1.0, 1.0]}, index=[d.days[5], d.days[1]]),
            "sorterade och unika",
        ),
        (lambda d: [1.0], "måste returnera en DataFrame"),
    ],
)
def test_ogiltiga_vikter(make: Any, match: str) -> None:
    data = synthetic()
    with pytest.raises(StrategyError, match=match):
        validate_weights(make(data), data)


# --- Register ---


def test_register_hamta_och_lista(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(strategy_module, "_REGISTRY", {})
    register(Momentum)
    assert isinstance(get_strategy("test_momentum"), Momentum)
    assert list_strategies() == [Momentum]
    with pytest.raises(StrategyError, match=r"okänd strategi 'nej'.*test_momentum"):
        get_strategy("nej")
    with pytest.raises(StrategyError, match="redan registrerat"):
        register(type("Annan", (Momentum,), {"name": "test_momentum"}))  # type: ignore[arg-type]
    with pytest.raises(StrategyError, match="saknar name"):
        register(type("Utan", (Momentum,), {"name": ""}))  # type: ignore[arg-type]


# --- MarketData ---


FIXTURE = Path(__file__).parent / "fixtures" / "tiingo" / "syntetisk_split_utdelning.json"


def test_marketdata_ur_datasjon(tmp_path: Path) -> None:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
    bars = [
        DailyBar(
            date.fromisoformat(r["date"][:10]),
            r["open"],
            r["high"],
            r["low"],
            r["close"],
            r["volume"],
            r["divCash"],
            r["splitFactor"],
        )
        for r in rows
    ]
    lake = DataLake(tmp_path / "lake")
    info = lake.write_snapshot({"TEST": bars, "REF": bars[2:]})
    lake.approve(info.id)
    universe = Universe.model_validate(
        {
            "name": "test",
            "description": "t",
            "currency": "USD",
            "calendar": "XNYS",
            "sources": [{"etf": "SMH", "provider": "x", "url": "https://x", "as_of": "2026-01-01"}],
            "members": [
                {"ticker": "TEST", "name": "T", "in_etfs": ["SMH"]},
                {"ticker": "SAKNAS", "name": "S", "in_etfs": ["SMH"]},
            ],
            "benchmarks": [{"ticker": "REF", "name": "R", "role": "bransch"}],
        }
    )
    data = MarketData.from_lake(lake, universe)
    assert data.snapshot == info.id
    assert data.tickers == ("TEST", "REF")
    assert (data.members, data.benchmarks) == (("TEST",), ("REF",))
    assert data.close["TEST"].tolist() == pytest.approx([100.375, 101.0, 102.0, 103.0, 104.5])
    assert data.close["REF"].isna().sum() == 2  # REF börjar senare
    assert data.volume["TEST"].iloc[0] == 4_000_000
    assert any("Överlevnadsbias" in w for w in data.warnings)
    assert any("SAKNAS" in w for w in data.warnings)

    same = MarketData.from_lake(lake, universe, snapshot=info.id)
    pd.testing.assert_frame_equal(data.close, same.close)

    returns = data.returns()
    assert np.isnan(returns["TEST"].iloc[0])
    assert returns["TEST"].iloc[1] == pytest.approx(101.0 / 100.375 - 1)
    assert len(data.truncate(date(2026, 11, 4)).days) == 3


def test_marketdata_utan_godkand_version(tmp_path: Path) -> None:
    universe = Universe.model_validate(
        {
            "name": "test",
            "description": "t",
            "currency": "USD",
            "calendar": "XNYS",
            "sources": [{"etf": "SMH", "provider": "x", "url": "https://x", "as_of": "2026-01-01"}],
            "members": [{"ticker": "TEST", "name": "T", "in_etfs": ["SMH"]}],
        }
    )
    with pytest.raises(ValueError, match="ingen godkänd version"):
        MarketData.from_lake(DataLake(tmp_path / "lake"), universe)
