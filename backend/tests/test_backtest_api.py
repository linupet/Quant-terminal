"""Backtest-API och `qt bt`. Körningar från kommandoraden syns i API:t och tvärtom."""

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.api.app import create_app
from quant_terminal.cli import main
from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.db.session import upgrade
from quant_terminal.settings import Settings, get_settings

BASE = "http://localhost"  # API:t godkänner bara kända värdnamn (#54)

REPO = Path(__file__).resolve().parents[2]
TICKERS = ["NVDA", "AMD", "AVGO", "TXN", "SMH", "SPY"]


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, str]]:
    """Datasjö med syntetiska priser, en migrerad SQLite-databas och miljövariabler."""
    monkeypatch.chdir(REPO / "backend")  # så att config/universes hittas
    data_dir = tmp_path / "data"
    rng = np.random.default_rng(11)
    days = pd.bdate_range("2023-01-03", periods=330)
    bars = {}
    for t in TICKERS:
        closes = 100 * np.cumprod(1 + rng.normal(0.0005, 0.02, len(days)))
        bars[t] = [DailyBar(d.date(), c, c, c, c, 1e6) for d, c in zip(days, closes, strict=True)]
    lake = DataLake(data_dir / "lake")
    lake.approve(lake.write_snapshot(bars).id)
    url = f"sqlite:///{tmp_path / 'register.sqlite'}"
    upgrade(url)
    values = {
        "POSTGRES_USER": "t",
        "POSTGRES_PASSWORD": "t",  # pragma: allowlist secret
        "POSTGRES_DB": "t",
        "DATA_DIR": str(data_dir),
        "QT_DATABASE_URL": url,
        "DISPLAY_TZ": "Europe/Stockholm",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    yield values
    get_settings.cache_clear()


@pytest.fixture
def client(env: dict[str, str]) -> Iterator[TestClient]:
    app = create_app(Settings())
    with TestClient(app, base_url=BASE) as c:
        yield c
    registry = getattr(app.state, "registry", None)
    if registry is not None:
        registry.engine.dispose()


MOMENTUM = {"strategy": "momentum", "params": {"lookback": 60, "skip": 5, "top_n": 2}}


# --- API ---


def test_strategier(client: TestClient) -> None:
    body = client.get("/api/backtests/strategies").json()
    names = {s["name"] for s in body}
    assert {"momentum", "relativ_styrka", "parhandel"} <= names
    momentum = next(s for s in body if s["name"] == "momentum")
    top_n = next(p for p in momentum["params"] if p["name"] == "top_n")
    assert top_n == {
        "name": "top_n",
        "type": "int",
        "default": 5,
        "description": "Antal bolag att hålla",
        "minimum": 1.0,
        "maximum": 50.0,
        "choices": [],
    }


def test_kor_och_las_via_api(client: TestClient) -> None:
    r = client.post("/api/backtests", json=MOMENTUM)
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "done"
    assert run["params"] == {"lookback": 60, "skip": 5, "top_n": 2}
    assert run["engine_config"]["commission_bps"] == 1.0
    assert run["metrics"]["benchmark"] == "SMH"
    assert len(run["equity"]) == run["metrics"]["days"]
    assert run["equity"][0]["drawdown"] <= 0
    assert run["equity"][-1]["equity"] == pytest.approx(1 + run["metrics"]["total_return"])
    assert len(run["holdings"]) == 2
    assert sum(h["weight"] for h in run["holdings"]) == pytest.approx(1.0, abs=0.2)
    assert run["trades"] > 0
    assert any("Saknar data för" in w for w in run["warnings"])  # universumet är bara delvis laddat

    listed = client.get("/api/backtests").json()
    assert [x["id"] for x in listed] == [run["id"]]
    assert listed[0]["sharpe"] == run["metrics"]["sharpe"]
    again = client.get(f"/api/backtests/{run['id']}").json()
    assert again["equity"] == run["equity"]


def test_blankande_strategi_via_api(client: TestClient) -> None:
    body = {
        "strategy": "parhandel",
        "params": {"a": "NVDA", "b": "AMD", "window": 30, "entry_z": 1.0},
    }
    r = client.post("/api/backtests", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["engine_config"]["allow_short"] is True


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ({"strategy": "momentum", "params": {"topn": 5}}, 422, "okända parametrar topn"),
        ({"strategy": "finnsinte"}, 422, "okänd strategi"),
        ({"strategy": "momentum", "params": {"top_n": 0}}, 422, "mindre än minsta"),
        ({"strategy": "momentum", "params": {"top_n": "fem"}}, 422, "inte ett giltigt int"),
        (
            {"strategy": "momentum", "start": "2024-01-01", "end": "2023-01-01"},
            422,
            "start måste vara före",
        ),
        ({"strategy": "momentum", "delay_days": 0}, 422, "greater than or equal to 1"),
        ({"strategy": "momentum", "snapshot": "../x"}, 422, "pattern"),
        (
            {"strategy": "momentum", "snapshot": "20200101T000000Z-abcdef"},
            404,
            "20200101T000000Z-abcdef",
        ),
        ({"strategy": "momentum", "universe": "finnsinte"}, 404, "finnsinte"),
        (
            {"strategy": "momentum", "params": {"lookback": 30, "skip": 30}},
            422,
            "skip måste vara mindre",
        ),
    ],
)
def test_felaktiga_korningar_ger_begripliga_fel(
    client: TestClient, body: dict[str, object], status: int, message: str
) -> None:
    r = client.post("/api/backtests", json=body)
    assert r.status_code == status, r.text
    assert message in r.text


def test_okand_och_ogiltig_korning(client: TestClient) -> None:
    assert client.get("/api/backtests/20200101T000000Z-abcdef").status_code == 404
    assert client.get("/api/backtests/..%2Fetc").status_code in (404, 422)
    assert client.get("/api/backtests/inte-ett-id").status_code == 422


def test_omigrerad_databas_ger_503(env: dict[str, str], tmp_path: Path) -> None:
    settings = Settings(qt_database_url=f"sqlite:///{tmp_path / 'tom.sqlite'}")  # type: ignore[arg-type]
    with TestClient(create_app(settings), base_url=BASE) as c:
        r = c.get("/api/backtests")
    assert r.status_code == 503
    assert "qt db upgrade" in r.json()["detail"]
    assert env["QT_DATABASE_URL"]


def test_tom_datasjo_ger_409(env: dict[str, str], tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "tom")
    with TestClient(create_app(settings), base_url=BASE) as c:
        r = c.post("/api/backtests", json=MOMENTUM)
    assert r.status_code == 409
    assert "qt data sync" in r.json()["detail"]


# --- Kommandoraden, och att CLI och API ser samma körningar ---


def test_korning_fran_cli_syns_i_api(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "bt",
            "run",
            "momentum",
            "--param",
            "lookback=60",
            "--param",
            "skip=5",
            "--param",
            "top_n=2",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Körning " in out
    assert "Sharpe" in out
    assert "Mot SMH:" in out
    run_id = out.split("Körning ", 1)[1].split(":", 1)[0]
    api_run = client.get(f"/api/backtests/{run_id}").json()
    assert api_run["params"] == {"lookback": 60, "skip": 5, "top_n": 2}


def test_korning_fran_api_syns_i_cli(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    run_id = client.post("/api/backtests", json=MOMENTUM).json()["id"]
    assert main(["bt", "list"]) == 0
    assert run_id in capsys.readouterr().out
    assert main(["bt", "show", run_id]) == 0
    out = capsys.readouterr().out
    assert "Strategi:   momentum" in out
    assert "courtage 1 bp, slippage 5 bp" in out
    assert "Affärer:" in out
    assert main(["bt", "reproduce", run_id]) == 0
    assert "identisk byte för byte" in capsys.readouterr().out


def test_cli_fel_parametrar(env: dict[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bt", "run", "momentum", "--param", "topn=5"]) == 1
    assert "okända parametrar topn" in capsys.readouterr().err
    assert main(["bt", "run", "momentum", "--param", "top_n"]) == 1
    assert "namn=värde" in capsys.readouterr().err
    assert main(["bt", "run", "finnsinte"]) == 1
    assert "okänd strategi" in capsys.readouterr().err


def test_cli_svep(env: dict[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["bt", "sweep", "momentum", "--grid", "lookback=40:80:20", "--grid", "top_n=1,2",
         "--param", "skip=5", "--workers", "1", "--top", "3"]
    )  # fmt: skip
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Svep: 6 varianter av momentum" in out
    assert "Klart på" in out
    assert "lookback" in out
    assert (
        len([line for line in out.splitlines() if line.strip().startswith(("40", "60", "80"))]) == 3
    )


def test_cli_svep_fel(env: dict[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bt", "sweep", "momentum"]) == 1
    assert "--grid" in capsys.readouterr().err
    assert main(["bt", "sweep", "momentum", "--grid", "top_n=1,2", "--param", "top_n=3"]) == 1
    assert "både som --param och --grid" in capsys.readouterr().err


def test_cli_strategier_och_lookahead(
    env: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["bt", "strategies"]) == 0
    out = capsys.readouterr().out
    assert "momentum:" in out
    assert "parhandel (blankar)" in out
    assert (
        main(
            [
                "bt",
                "lookahead",
                "momentum",
                "--param",
                "lookback=60",
                "--param",
                "skip=5",
                "--cuts",
                "4",
            ]
        )
        == 0
    )
    assert "inget framåtblickande" in capsys.readouterr().out


def test_cli_tomt_register(env: dict[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bt", "list"]) == 0
    assert "Inga körningar än" in capsys.readouterr().out


# --- Uppvärmning (#51) ---


def test_start_via_api_borjar_handla_pa_startdagen(client: TestClient) -> None:
    body = {**MOMENTUM, "start": "2023-11-04"}  # en lördag
    run = client.post("/api/backtests", json=body).json()
    assert run["warmup"] is True
    assert run["start"] == "2023-11-04"
    assert run["equity"][0]["day"] == "2023-11-06"
    assert run["metrics"]["start"] == "2023-11-06"


def test_start_via_cli(env: dict[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["bt", "run", "momentum", "--param", "lookback=60", "--start", "2023-11-06"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Signalerna har data från 2023-01-03, handeln börjar 2023-11-06." in out
    assert "Period: 2023-11-06 till" in out
    run_id = out.split("Körning ", 1)[1].split(":", 1)[0]
    assert main(["bt", "show", run_id]) == 0
    assert "data före start användes för signalerna" in capsys.readouterr().out


def test_referensens_kapitalkurva_i_detaljen(client: TestClient, env: dict[str, str]) -> None:
    run = client.post("/api/backtests", json=MOMENTUM).json()
    bench = run["benchmark_equity"]
    assert [p["day"] for p in bench] == [p["day"] for p in run["equity"]]
    assert bench[0]["equity"] == 1.0  # köpt till samma stängning som portföljen
    lake = DataLake(Path(env["DATA_DIR"]) / "lake")
    smh = lake.prices(["SMH"], adjusted=True).set_index("day")["adj_close"]
    first, last = (pd.Timestamp(bench[i]["day"]).date() for i in (0, -1))
    assert bench[-1]["equity"] == pytest.approx(smh[last] / smh[first])


def test_utan_referens_blir_kurvan_tom(client: TestClient) -> None:
    run = client.post("/api/backtests", json={**MOMENTUM, "benchmark": None}).json()
    assert run["benchmark_equity"] == []
    assert run["metrics"]["benchmark"] is None
