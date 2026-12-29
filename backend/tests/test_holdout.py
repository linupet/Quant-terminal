"""Den avskilda testperioden (#71)."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.backtest.runner import RunSpec
from quant_terminal.backtest.validation import (
    HoldoutError,
    ValidationPolicy,
    apply_holdout,
    repeated_look_warning,
)
from quant_terminal.cli import main
from quant_terminal.settings import get_settings

BOUNDARY = date(2024, 1, 1)  # testdatan går från 2023-01-03 till april 2024
MOMENTUM = {"strategy": "momentum", "params": {"lookback": 60, "skip": 5, "top_n": 2}}
POLICY = ValidationPolicy(holdout_start=BOUNDARY)


def write_policy(path: Path, start: date | None) -> Path:
    path.write_text("" if start is None else f"[holdout]\nstart = {start.isoformat()}\n")
    return path


@pytest.fixture
def policy_file(
    env: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """Testperiod från 2024-01-01. Sätts före klienten, som läser inställningarna."""
    path = write_policy(tmp_path / "validation.toml", BOUNDARY)
    monkeypatch.setenv("VALIDATION_FILE", str(path))
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


# --- Regler ---


def test_utan_testperiod_andras_ingenting() -> None:
    spec = RunSpec("momentum")
    assert apply_holdout(spec, ValidationPolicy()) == spec


def test_slutet_blir_dagen_fore() -> None:
    spec = apply_holdout(RunSpec("momentum", start=date(2020, 1, 1)), POLICY)
    assert spec.end == date(2023, 12, 31)
    assert spec.holdout is False
    kept = apply_holdout(RunSpec("momentum", end=date(2023, 6, 30)), POLICY)
    assert kept.end == date(2023, 6, 30)


@pytest.mark.parametrize(
    ("start", "end"), [(None, date(2024, 1, 1)), (date(2024, 2, 1), None), (None, date(2025, 1, 1))]
)
def test_datum_i_testperioden_ar_fel(start: date | None, end: date | None) -> None:
    with pytest.raises(HoldoutError, match="ligger i testperioden"):
        apply_holdout(RunSpec("momentum", start=start, end=end), POLICY)


def test_med_testperioden() -> None:
    spec = apply_holdout(RunSpec("momentum"), POLICY, use_holdout=True)
    assert spec.holdout is True
    assert spec.end is None


def test_installningar_fran_fil(tmp_path: Path) -> None:
    assert ValidationPolicy.load(write_policy(tmp_path / "a.toml", BOUNDARY)) == POLICY
    assert ValidationPolicy.load(write_policy(tmp_path / "b.toml", None)).holdout_start is None
    bad = tmp_path / "c.toml"
    bad.write_text('[holdout]\nstart = "snart"\n')
    with pytest.raises(ValueError, match="måste vara ett datum"):
        ValidationPolicy.load(bad)


def test_repots_installningar() -> None:
    policy = ValidationPolicy.load(Path(__file__).parents[2] / "config" / "validation.toml")
    assert policy.holdout_start == date(2025, 1, 1)
    assert policy.last_development_day == date(2024, 12, 31)


def test_varning_efter_mer_an_en_titt() -> None:
    assert repeated_look_warning("momentum", 1, BOUNDARY) is None
    warning = repeated_look_warning("momentum", 3, BOUNDARY)
    assert warning is not None
    assert "3 gånger" in warning


# --- Genom API och kommandorad ---


def last_day(client: TestClient, run_id: str) -> date:
    equity = client.get(f"/api/backtests/{run_id}").json()["equity"]
    return date.fromisoformat(equity[-1]["day"])


def test_korning_nar_aldrig_testperioden(policy_file: Path, client: TestClient) -> None:
    run = client.post("/api/backtests", json=MOMENTUM).json()
    assert run["end"] == "2023-12-31"
    assert run["holdout"] is False
    assert last_day(client, run["id"]) < BOUNDARY
    benchmark = client.get(f"/api/backtests/{run['id']}").json()["benchmark_equity"]
    assert date.fromisoformat(benchmark[-1]["day"]) < BOUNDARY
    report = client.get(f"/api/backtests/{run['id']}/report").json()
    assert report["end"] < BOUNDARY.isoformat()
    assert client.get("/api/backtests/holdout").json()["looks"] == []


def test_slut_i_testperioden_ger_fel(policy_file: Path, client: TestClient) -> None:
    r = client.post("/api/backtests", json={**MOMENTUM, "end": "2024-02-01"})
    assert r.status_code == 422
    assert "testperioden" in r.json()["detail"]


def test_tittar_registreras_och_varnas(policy_file: Path, client: TestClient) -> None:
    first = client.post("/api/backtests", json={**MOMENTUM, "holdout": True}).json()
    assert first["holdout"] is True
    assert last_day(client, first["id"]) > BOUNDARY
    assert not [w for w in first["warnings"] if "testperioden" in w]
    second = client.post(
        "/api/backtests", json={**MOMENTUM, "params": {"top_n": 3}, "holdout": True}
    ).json()
    assert any("2 gånger" in w for w in second["warnings"])
    body = client.get("/api/backtests/holdout").json()
    assert body["start"] == "2024-01-01"
    assert body["last_development_day"] == "2023-12-31"
    assert body["looks_by_strategy"] == {"momentum": 2}
    assert [look["run_id"] for look in body["looks"]] == [first["id"], second["id"]]
    assert body["looks"][1]["params"]["top_n"] == 3
    assert len(body["warnings"]) == 1
    other = client.get("/api/backtests/holdout?strategy=relativ_styrka").json()
    assert other["looks"] == []


def test_svep_slutar_fore_testperioden(
    policy_file: Path, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["bt", "sweep", "momentum", "--grid", "top_n=1,2", "--param", "lookback=40",
            "--param", "skip=5", "--workers", "1"]  # fmt: skip
    assert main(args) == 0
    sweep_id = client.get("/api/sweeps").json()[0]["id"]
    assert client.get(f"/api/sweeps/{sweep_id}").json()["end"] == "2023-12-31"
    capsys.readouterr()
    assert main([*args, "--end", "2024-03-01"]) != 0
    assert "ligger i testperioden" in capsys.readouterr().err
    r = client.post(
        "/api/sweeps",
        json={"strategy": "momentum", "grid": {"top_n": [1, 2]}, "end": "2024-02-01"},
    )
    assert r.status_code == 422
    assert "testperioden" in r.json()["detail"]
    capsys.readouterr()


def test_cli_med_och_utan_testperioden(
    policy_file: Path, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    base = ["bt", "run", "momentum", "--param", "lookback=60", "--param", "skip=5"]
    assert main(base) == 0
    assert "Testperioden från 2024-01-01 ingår inte" in capsys.readouterr().out
    assert main([*base, "--holdout"]) == 0
    assert main([*base, "--param", "top_n=3", "--holdout"]) == 0
    out = capsys.readouterr().out
    assert "Tittan har registrerats" in out
    assert "har nu använts 2 gånger" in out
    assert main(["bt", "holdout"]) == 0
    out = capsys.readouterr().out
    assert "Testperioden börjar 2024-01-01" in out
    assert "momentum har tittat på testperioden 2 gånger" in out
    assert main(["bt", "holdout", "parhandel"]) == 0
    assert "Inga tittar för parhandel" in capsys.readouterr().out
    run_id = client.get("/api/backtests").json()[0]["id"]
    assert main(["bt", "show", run_id]) == 0
    assert "(med testperioden)" in capsys.readouterr().out


def test_gamla_korningar_kors_om_som_de_gjordes(
    env: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = write_policy(tmp_path / "validation.toml", None)  # före testperioden fanns
    monkeypatch.setenv("VALIDATION_FILE", str(path))
    get_settings.cache_clear()
    assert main(["bt", "run", "momentum", "--param", "lookback=60", "--param", "skip=5"]) == 0
    run_id = capsys.readouterr().out.split()[1].rstrip(":")
    write_policy(path, BOUNDARY)  # testperioden införs i efterhand
    get_settings.cache_clear()
    assert main(["bt", "reproduce", run_id]) == 0
    assert "identisk" in capsys.readouterr().out.lower()
    assert main(["bt", "show", run_id]) == 0
    out = capsys.readouterr().out
    assert "början till slutet" in out
    assert pd.Timestamp("2024-03-01") < pd.Timestamp.max  # datan efter gränsen fanns kvar
