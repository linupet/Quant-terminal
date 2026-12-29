"""Probabilistisk och deflated Sharpe (#70)."""

import math
from statistics import NormalDist

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.backtest.stats import (
    expected_max_sharpe,
    min_track_record,
    moments,
    probabilistic_sharpe,
    sharpe_significance,
)
from quant_terminal.cli import main

MOMENTUM = {"strategy": "momentum", "params": {"lookback": 60, "skip": 5, "top_n": 2}}


def test_rakneexemplet_i_artikeln() -> None:
    """Bailey och López de Prado (2014), avsnitt 5: DSR = 0,9004.

    Sharpe 2,5 i årstakt, 1250 dagar, skevhet -3, kurtosis 10, 100 varianter med
    variansen 0,5 i årstakt. Artikeln räknar med 250 dagar per år.
    """
    sharpe = 2.5 / math.sqrt(250)
    threshold = expected_max_sharpe(100, 0.5 / 250)
    assert threshold * math.sqrt(250) == pytest.approx(1.7894, abs=1e-4)
    dsr = probabilistic_sharpe(sharpe, threshold, 1250, -3.0, 10.0)
    assert dsr == pytest.approx(0.9004, abs=1e-4)


def test_psr_for_normalfordelning() -> None:
    # Utan skevhet och med kurtosis 3 är osäkerheten sqrt(1 + SR²/2).
    sr, n = 0.05, 1000
    expected = NormalDist().cdf(sr * math.sqrt(n - 1) / math.sqrt(1 + sr**2 / 2))
    assert probabilistic_sharpe(sr, 0.0, n, 0.0, 3.0) == pytest.approx(expected)


def test_minsta_matperiod_ger_95_procent() -> None:
    sr, skew, kurt = 0.06, -0.5, 6.0
    days = min_track_record(sr, 0.0, skew, kurt)
    assert days is not None
    assert probabilistic_sharpe(sr, 0.0, round(days), skew, kurt) == pytest.approx(0.95, abs=2e-3)
    assert min_track_record(-0.01, 0.0, skew, kurt) is None


def test_negativ_skevhet_och_tjocka_svansar_ger_lagre_psr() -> None:
    base = probabilistic_sharpe(0.05, 0.0, 500, 0.0, 3.0)
    assert probabilistic_sharpe(0.05, 0.0, 500, -2.0, 3.0) < base
    assert probabilistic_sharpe(0.05, 0.0, 500, 0.0, 12.0) < base


def test_fler_varianter_ger_lagre_dsr() -> None:
    rng = np.random.default_rng(5)
    r = pd.Series(rng.normal(0.0008, 0.015, 1500))
    spread = [0.2, 0.6, 1.0, 1.4]
    values = [sharpe_significance(r, trials=n, trial_sharpes=spread) for n in (1, 10, 100, 1000)]
    assert all(v is not None for v in values)
    dsr = [v.dsr for v in values if v is not None]
    assert dsr == sorted(dsr, reverse=True)
    assert dsr[0] > dsr[-1]
    first = values[0]
    assert first is not None
    assert first.dsr == pytest.approx(first.psr)  # en variant: samma som PSR mot 0
    assert any("bara en variant" in n for n in first.notes)


def test_moment() -> None:
    rng = np.random.default_rng(1)
    r = rng.normal(0.001, 0.01, 200_000)
    m = moments(r)
    assert m is not None
    assert m.sharpe == pytest.approx(0.1, abs=0.005)
    assert m.skewness == pytest.approx(0.0, abs=0.02)
    assert m.kurtosis == pytest.approx(3.0, abs=0.05)


def test_for_kort_eller_platt_serie() -> None:
    assert sharpe_significance(pd.Series([0.01] * 10), trials=1) is None
    assert sharpe_significance(pd.Series([0.0] * 100), trials=1) is None


def test_utan_spridning_anvands_egen_osakerhet() -> None:
    rng = np.random.default_rng(2)
    sig = sharpe_significance(rng.normal(0.001, 0.01, 500), trials=20, trial_sharpes=[1.0])
    assert sig is not None
    assert sig.trial_sharpe_std is None
    assert any("för få varianter" in n for n in sig.notes)
    assert sig.expected_max_sharpe > 0
    assert sig.dsr < sig.psr


def test_omdome_i_ord() -> None:
    rng = np.random.default_rng(3)
    weak = sharpe_significance(rng.normal(0.0, 0.02, 100), trials=1)
    assert weak is not None
    assert weak.verdict.startswith("Inte säkert")
    strong = sharpe_significance(rng.normal(0.002, 0.01, 3000), trials=5, trial_sharpes=[0.1, 0.3])
    assert strong is not None
    assert strong.verdict.startswith("Håller")
    middle = sharpe_significance(
        rng.normal(0.0009, 0.01, 1500), trials=500, trial_sharpes=[0.0, 2.0]
    )
    assert middle is not None
    assert middle.verdict.startswith("Säkert över noll")


# --- Registret, API och kommandorad ---


def test_varianterna_raknas_in(client: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    run_id = client.post("/api/backtests", json=MOMENTUM).json()["id"]
    first = client.get(f"/api/backtests/{run_id}").json()["significance"]
    assert first["trials"] == 1
    assert 0 <= first["psr"] <= 1
    # Ett svep med fler varianter gör samma körning mindre övertygande.
    capsys.readouterr()
    assert main(["bt", "sweep", "momentum", "--grid", "lookback=40,60,80", "--grid",
                 "top_n=1,2,3", "--param", "skip=5", "--workers", "1"]) == 0  # fmt: skip
    later = client.get(f"/api/backtests/{run_id}").json()["significance"]
    assert later["trials"] == 9  # lookback 60, top_n 2 fanns redan
    assert later["trial_sharpe_std"] is not None
    assert later["dsr"] <= first["dsr"]
    report = client.get(f"/api/backtests/{run_id}/report").json()
    assert report["significance"]["trials"] == 9
    capsys.readouterr()
    assert main(["bt", "show", run_id]) == 0
    out = capsys.readouterr().out
    assert "Deflated Sharpe (DSR)" in out
    assert "Prövade varianter         9" in out
