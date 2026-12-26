import math

import numpy as np
import pandas as pd
import pytest

from quant_terminal.backtest.metrics import (
    TRADING_DAYS,
    drawdown,
    metrics_from_returns,
    rolling_sharpe,
)

SQRT = math.sqrt(TRADING_DAYS)


def series(values: list[float], name: str = "r") -> pd.Series:
    return pd.Series(values, index=pd.bdate_range("2026-01-05", periods=len(values)), name=name)


# Fyra dagar som räknas för hand:
#   r = 10 %, -5 %, 2 %, -1 %
#   kapital 1,1 -> 1,045 -> 1,0659 -> 1,055241
#   medel 0,015; stickprovsvarians 0,0121 / 3; std 0,0635085
#   nedsidesavvikelse sqrt((0,05² + 0,01²) / 4) = 0,0254951
R = series([0.10, -0.05, 0.02, -0.01])
STD = math.sqrt(0.0121 / 3)
DOWNSIDE = math.sqrt((0.05**2 + 0.01**2) / 4)


def test_avkastning_och_cagr() -> None:
    m = metrics_from_returns(R)
    assert m.days == 4
    assert m.total_return == pytest.approx(0.055241)
    assert m.cagr == pytest.approx(1.055241 ** (252 / 4) - 1)
    assert m.start == "2026-01-05"
    assert m.end == "2026-01-08"


def test_volatilitet_sharpe_och_sortino() -> None:
    m = metrics_from_returns(R)
    assert m.volatility == pytest.approx(STD * SQRT)
    assert m.sharpe == pytest.approx(0.015 / STD * SQRT)
    assert m.sharpe == pytest.approx(3.7494, abs=1e-4)
    assert m.sortino == pytest.approx(0.015 / DOWNSIDE * SQRT)


def test_drawdown_langd_och_calmar() -> None:
    m = metrics_from_returns(R)
    # Topp 1,1 efter dag 1, sedan under toppen resten av perioden.
    assert drawdown(R).tolist() == pytest.approx([0.0, -0.05, 1.0659 / 1.1 - 1, 1.055241 / 1.1 - 1])
    assert m.max_drawdown == pytest.approx(-0.05)
    assert m.max_drawdown_days == 3
    assert m.calmar == pytest.approx(m.cagr / 0.05)  # type: ignore[operator]


def test_drawdown_raknas_fran_startkapitalet() -> None:
    # Förlust första dagen är en drawdown mot startnivån 1,0. Återhämtning dag 3.
    dd = drawdown(series([-0.1, 0.0, 1 / 9, 0.05]))
    assert dd.tolist() == pytest.approx([-0.1, -0.1, 0.0, 0.0])
    assert metrics_from_returns(series([-0.1, 0.0, 1 / 9, 0.05])).max_drawdown_days == 2


def test_andel_vinstdagar_raknar_bara_dagar_med_avkastning() -> None:
    m = metrics_from_returns(series([0.0, 0.01, -0.01, 0.02, 0.0]))
    assert m.win_rate == pytest.approx(2 / 3)


def test_omsattning_och_kostnader_per_ar() -> None:
    turnover = series([1.0, 0.0, 0.5, 0.0])
    costs = turnover * 0.0006
    m = metrics_from_returns(R, turnover=turnover, costs=costs)
    assert m.turnover_per_year == pytest.approx(1.5 * 252 / 4)
    assert m.costs_per_year == pytest.approx(1.5 * 0.0006 * 252 / 4)


def test_mot_referens() -> None:
    # Portföljen är exakt två gånger referensen: beta 2, alfa 0.
    bench = series([0.05, -0.025, 0.01, -0.005], name="SMH")
    m = metrics_from_returns(R, benchmark=bench)
    assert m.benchmark == "SMH"
    assert m.beta == pytest.approx(2.0)
    assert m.alpha == pytest.approx(0.0, abs=1e-12)
    # Aktiv avkastning = referensen själv, så TE = referensens volatilitet.
    assert m.tracking_error == pytest.approx(STD / 2 * SQRT)
    assert m.information_ratio == pytest.approx(0.0075 / (STD / 2) * SQRT)


def test_referens_med_alfa() -> None:
    # p = b + 0,001 varje dag: beta 1, alfa 0,001 * 252, ingen aktiv variation.
    bench = series([0.01, -0.02, 0.03, 0.0], name="SMH")
    m = metrics_from_returns(bench + 0.001, benchmark=bench)
    assert m.beta == pytest.approx(1.0)
    assert m.alpha == pytest.approx(0.252)
    assert m.tracking_error == pytest.approx(0.0, abs=1e-12)
    assert m.information_ratio is None
    assert any("information ratio" in n for n in m.notes)


def test_rullande_sharpe() -> None:
    r = series([0.01, -0.01, 0.02, 0.0, 0.01])
    rs = rolling_sharpe(r, window=3)
    assert rs.iloc[:2].isna().all()
    window = np.array([0.01, -0.01, 0.02])
    assert rs.iloc[2] == pytest.approx(window.mean() / window.std(ddof=1) * SQRT)


# --- Kantfall: begripliga resultat, aldrig NaN eller krasch ---


def _no_nan(m: object) -> None:
    for key, value in vars(m).items():
        if isinstance(value, float):
            assert math.isfinite(value), key


def test_konstant_serie() -> None:
    m = metrics_from_returns(series([0.001] * 300))
    _no_nan(m)
    assert m.volatility == 0.0
    assert m.sharpe is None
    assert m.sortino is None
    assert m.calmar is None
    assert m.max_drawdown == 0.0
    assert m.win_rate == 1.0
    assert any("ingen variation" in n for n in m.notes)


def test_bara_nollor() -> None:
    m = metrics_from_returns(series([0.0] * 10))
    _no_nan(m)
    assert m.total_return == 0.0
    assert m.win_rate is None
    assert any("andel vinstdagar" in n for n in m.notes)


def test_for_kort_serie() -> None:
    m = metrics_from_returns(series([0.02]))
    _no_nan(m)
    assert m.volatility is None
    assert m.sharpe is None
    assert any("minst 2 dagar" in n for n in m.notes)
    assert any("kortare än ett år" in n for n in m.notes)


def test_tom_serie() -> None:
    m = metrics_from_returns(series([]))
    assert m.days == 0
    assert m.cagr is None
    assert m.notes == ("serien är tom",)


def test_enbart_forluster() -> None:
    m = metrics_from_returns(series([-0.01, -0.02, -0.01, -0.03]))
    _no_nan(m)
    assert m.total_return < 0
    assert m.cagr is not None
    assert m.cagr < 0
    assert m.win_rate == 0.0
    assert m.sharpe is not None
    assert m.sharpe < 0
    assert m.sortino is not None
    assert m.sortino < 0
    assert m.max_drawdown_days == 4
    assert m.calmar is not None
    assert m.calmar < 0


def test_kapitalet_gar_till_noll() -> None:
    m = metrics_from_returns(series([0.1, -1.0, 0.0]))
    _no_nan(m)
    assert m.cagr == -1.0
    assert m.max_drawdown == pytest.approx(-1.0)
    assert any("noll" in n for n in m.notes)


def test_referens_utan_variation_och_utan_gemensamma_dagar() -> None:
    m = metrics_from_returns(R, benchmark=series([0.0, 0.0, 0.0, 0.0], name="B"))
    assert m.beta is None
    assert any("saknar variation" in n for n in m.notes)
    other = pd.Series([0.01], index=pd.DatetimeIndex(["2020-01-01"]), name="C")
    m2 = metrics_from_returns(R, benchmark=other)
    assert m2.beta is None
    assert any("gemensamma dagar" in n for n in m2.notes)


def test_till_ordbok() -> None:
    d = metrics_from_returns(R).to_dict()
    assert d["days"] == 4
    assert isinstance(d["notes"], list)


def test_referensen_koper_till_samma_stangning_som_portfoljen() -> None:
    from quant_terminal.backtest.metrics import align_benchmark  # noqa: PLC0415

    full = series([0.01, 0.02, -0.01, 0.03], name="SMH")
    aligned = align_benchmark(full, full.index[1:])
    assert aligned.tolist() == [0.0, -0.01, 0.03]
