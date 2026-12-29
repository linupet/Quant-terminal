"""Jämförelse mellan motorerna (#74)."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.backtest import nautilus_engine
from quant_terminal.backtest.engine import BacktestResult, run_backtest
from quant_terminal.backtest.engine_check import compare, comparison_warning
from quant_terminal.backtest.validation import EngineThresholds, ValidationPolicy
from quant_terminal.cli import main

THRESHOLDS = EngineThresholds()
MOMENTUM = {"strategy": "momentum", "params": {"lookback": 60, "skip": 5, "top_n": 2}}


def series(seed: int = 1, n: int = 500) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2022-01-03", periods=n)
    return pd.DataFrame(
        {
            "returns": rng.normal(0.0006, 0.015, n),
            "costs": np.where(np.arange(n) % 21 == 0, 0.0006, 0.0),
            "turnover": np.where(np.arange(n) % 21 == 0, 1.0, 0.0),
        },
        index=days,
    )


def test_samma_serie_ar_inom_granserna() -> None:
    a = series()
    b = a.copy()
    b["returns"] += 1e-6  # avrundning till cent
    check = compare("x", ("vectorized", a), ("nautilus", b), THRESHOLDS)
    assert check.ok
    assert check.correlation == pytest.approx(1.0)
    assert check.problems == []
    assert check.causes == []
    assert comparison_warning(check) is None
    assert check.base.total_return == pytest.approx(np.prod(1 + a["returns"]) - 1)


def test_felaktig_motor_ger_varning() -> None:
    a = series()
    b = a.copy()
    b["returns"] = a["returns"].shift(1).fillna(0.0)  # en dag för sent: fel
    b["costs"] = a["costs"] * 2
    check = compare("x", ("vectorized", a), ("nautilus", b), THRESHOLDS)
    assert not check.ok
    text = " ".join(check.problems)
    assert "korrelationen" in text
    assert "kostnaderna skiljer +100 %" in text
    assert check.causes
    warning = comparison_warning(check)
    assert warning is not None
    assert warning.startswith("motorerna skiljer sig (vectorized mot nautilus)")


def test_olika_dagar_ar_ett_problem() -> None:
    a = series()
    check = compare("x", ("vectorized", a), ("nautilus", a.iloc[10:]), THRESHOLDS)
    assert "motorerna har inte samma handelsdagar" in check.problems


def test_granser_fran_fil(tmp_path: Path) -> None:
    path = tmp_path / "v.toml"
    path.write_text("[engine_check]\nmin_correlation = 0.9\nmax_cagr_difference = 0.01\n")
    policy = ValidationPolicy.load(path)
    assert policy.engine_check.min_correlation == 0.9
    assert policy.engine_check.max_cost_difference == THRESHOLDS.max_cost_difference
    path.write_text("[engine_check]\nmin_korrelation = 0.9\n")
    with pytest.raises(ValueError, match="okända inställningar"):
        ValidationPolicy.load(path)
    repo = ValidationPolicy.load(Path(__file__).parents[2] / "config" / "validation.toml")
    assert repo.engine_check == THRESHOLDS


# --- Genom kommandorad och API, med en motor som är fel med flit ---


def broken_nautilus(*args: Any, **kwargs: Any) -> BacktestResult:
    """Den vektoriserade motorn, men med avkastningen en dag för sent och dubbla kostnader."""
    kwargs.pop("capital", None)
    result = run_backtest(*args, **kwargs)
    returns = result.returns.shift(1).fillna(0.0)
    return replace(result, returns=returns, costs=result.costs * 2)


def last_run(client: TestClient) -> str:
    return str(client.get("/api/backtests").json()[0]["id"])


def test_avsiktligt_fel_motor_via_cli_och_api(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(nautilus_engine, "run_nautilus", broken_nautilus)
    monkeypatch.setattr(nautilus_engine, "available", lambda: True)
    run_id = client.post("/api/backtests", json=MOMENTUM).json()["id"]
    capsys.readouterr()
    assert main(["bt", "check-engines", run_id]) == 1
    out = capsys.readouterr().out
    assert "Varning: motorerna skiljer sig" in out
    assert "Vanliga orsaker" in out
    detail = client.get(f"/api/backtests/{run_id}").json()
    assert detail["engine_check"]["ok"] is False
    assert detail["engine_check"]["other"]["engine"] == "nautilus"
    r = client.post(f"/api/backtests/{run_id}/engine-check", json={"capital": 500_000})
    assert r.status_code == 200, r.text
    assert r.json()["capital"] == 500_000
    assert r.json()["ok"] is False
    assert main(["bt", "show", run_id]) == 0
    assert "Motorjämförelse: skiljer sig" in capsys.readouterr().out


def test_utan_nautilus_ger_api_503(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nautilus_engine, "available", lambda: False)
    run_id = client.post("/api/backtests", json=MOMENTUM).json()["id"]
    r = client.post(f"/api/backtests/{run_id}/engine-check", json={})
    assert r.status_code == 503
    assert client.get(f"/api/backtests/{run_id}").json()["engine_check"] is None


def test_okand_korning(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nautilus_engine, "available", lambda: True)
    r = client.post("/api/backtests/20260101T000000Z-000000/engine-check", json={})
    assert r.status_code == 404


@pytest.mark.skipif(not nautilus_engine.available(), reason="NautilusTrader är inte installerat")
def test_riktig_jamforelse_aven_for_gamla_korningar(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    run_id = client.post("/api/backtests", json=MOMENTUM).json()["id"]
    capsys.readouterr()
    assert main(["bt", "check-engines", run_id]) == 0
    out = capsys.readouterr().out
    assert "Inom gränserna" in out
    check = client.get(f"/api/backtests/{run_id}").json()["engine_check"]
    assert check["ok"] is True
    assert check["correlation"] > 0.999
    # En körning i NautilusTrader jämförs med den vektoriserade.
    naut_id = client.post("/api/backtests", json={**MOMENTUM, "engine": "nautilus"}).json()["id"]
    body = client.post(f"/api/backtests/{naut_id}/engine-check", json={}).json()
    assert body["base"]["engine"] == "nautilus"
    assert body["other"]["engine"] == "vectorized"
    assert body["ok"] is True
