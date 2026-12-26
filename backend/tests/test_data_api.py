import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from quant_terminal.api.app import create_app
from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.data.sync import SyncResult, write_status
from quant_terminal.settings import Settings

BASE = "http://localhost"  # API:t godkänner bara kända värdnamn (#54)

REPO = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "tiingo" / "syntetisk_split_utdelning.json"


def fixture_bars() -> list[DailyBar]:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [
        DailyBar(
            day=date.fromisoformat(r["date"][:10]),
            open=r["open"],
            high=r["high"],
            low=r["low"],
            close=r["close"],
            volume=r["volume"],
            div_cash=r["divCash"],
            split_factor=r["splitFactor"],
        )
        for r in rows
    ]


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.chdir(REPO / "backend")  # så att config/ hittas
    return Settings(
        postgres_user="t",
        postgres_password="t",  # noqa: S106  # pragma: allowlist secret
        postgres_db="t",
        data_dir=tmp_path,
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings), base_url=BASE)


@pytest.fixture
def snapshot(settings: Settings) -> str:
    lake = DataLake(settings.lake_dir)
    info = lake.write_snapshot({"TEST": fixture_bars(), "NVDA": fixture_bars()[:2]})
    lake.approve(info.id)
    settings.quality_report_dir.mkdir(parents=True)
    (settings.quality_report_dir / f"{info.id}.json").write_text(
        json.dumps(
            {
                "snapshot": info.id,
                "status": "gul",
                "rows": 7,
                "tickers": 2,
                "findings": [
                    {
                        "check": "slutar före övriga",
                        "severity": "gul",
                        "ticker": "NVDA",
                        "message": "sista dag 2026-11-03",
                        "days": ["2026-11-03"],
                        "count": 1,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return info.id


# --- Status ---


def test_status_fore_forsta_synken(client: TestClient) -> None:
    body = client.get("/api/data/status").json()
    assert body["sync"] is None
    assert body["current"] is None
    assert {b["source"] for b in body["budget"]} == {"tiingo", "yahoo", "sec", "fred"}
    tiingo = next(b for b in body["budget"] if b["source"] == "tiingo")
    assert (tiingo["hour_used"], tiingo["hour_budget"]) == (0, 40)


def test_status_efter_synk(client: TestClient, settings: Settings, snapshot: str) -> None:
    write_status(
        settings.sync_status_path,
        SyncResult(
            started_at="2026-12-22T02:00:00+00:00",
            finished_at="2026-12-22T02:01:00+00:00",
            universe="us_semiconductors",
            snapshot=snapshot,
            approved=True,
            quality="gul",
            message="ny version godkänd",
        ),
    )
    body = client.get("/api/data/status").json()
    assert body["sync"]["message"] == "ny version godkänd"
    assert body["current"]["id"] == snapshot
    assert body["current"]["quality"] == "gul"
    assert body["current"]["tickers"] == ["NVDA", "TEST"]


# --- Universum ---


def test_universum(client: TestClient) -> None:
    body = client.get("/api/data/universe/us_semiconductors").json()
    assert len(body["members"]) == 33
    assert [b["ticker"] for b in body["benchmarks"]] == ["SMH", "SOXX", "SPY", "QQQ"]


@pytest.mark.parametrize(("name", "code"), [("finns_inte", 404), ("..%2Fsecrets", 404), ("A", 422)])
def test_okant_eller_ogiltigt_universum(client: TestClient, name: str, code: int) -> None:
    assert client.get(f"/api/data/universe/{name}").status_code == code


# --- Versioner och kvalitet ---


def test_snapshots(client: TestClient, snapshot: str) -> None:
    (only,) = client.get("/api/data/snapshots").json()
    assert (only["id"], only["current"], only["rows"], only["quality"]) == (
        snapshot,
        True,
        7,
        "gul",
    )


def test_kvalitetsrapport(client: TestClient, snapshot: str) -> None:
    body = client.get(f"/api/data/quality/{snapshot}").json()
    assert body["status"] == "gul"
    assert body["findings"][0]["ticker"] == "NVDA"


@pytest.mark.parametrize(
    ("snap", "code"),
    [
        ("20990101T000000Z-ffffff", 404),
        ("..%2F..%2Fetc%2Fpasswd", 404),  # avkodas till ../.. och matchar ingen väg
        ("20261221T000000Z-ZZZZZZ", 422),
    ],
)
def test_kvalitet_validerar_snapshot_id(client: TestClient, snap: str, code: int) -> None:
    response = client.get(f"/api/data/quality/{snap}")
    assert response.status_code == code
    assert "root:" not in response.text


# --- Priser ---


def test_justerade_priser(client: TestClient, snapshot: str) -> None:
    body = client.get("/api/data/prices", params={"tickers": "TEST"}).json()
    assert body["snapshot"] == snapshot
    assert body["adjusted"] is True
    series = body["series"]["TEST"]
    assert series["day"] == ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]
    assert series["close"] == pytest.approx([100.375, 101.0, 102.0, 103.0, 104.5])
    assert series["volume"][0] == 4_000_000  # splitjusterad


def test_rapriser(client: TestClient, snapshot: str) -> None:
    body = client.get("/api/data/prices", params={"tickers": "TEST", "adjusted": "false"}).json()
    assert body["series"]["TEST"]["close"][0] == 402.0


def test_flera_tickers_period_och_saknade(client: TestClient, snapshot: str) -> None:
    body = client.get(
        "/api/data/prices",
        params={"tickers": "nvda, TEST,XYZW", "start": "2026-11-03", "end": "2026-11-05"},
    ).json()
    assert list(body["series"]) == ["NVDA", "TEST"]  # i efterfrågad ordning
    assert body["series"]["NVDA"]["day"] == ["2026-11-03"]
    assert body["series"]["TEST"]["day"] == ["2026-11-03", "2026-11-04", "2026-11-05"]
    assert body["missing"] == ["XYZW"]


def test_angiven_snapshot(client: TestClient, settings: Settings, snapshot: str) -> None:
    lake = DataLake(settings.lake_dir)
    newer = lake.write_snapshot({"TEST": [DailyBar(date(2026, 11, 9), 1, 1, 1, 1, 1, 0, 2.0)]})
    lake.approve(newer.id)
    old = client.get("/api/data/prices", params={"tickers": "TEST", "snapshot": snapshot}).json()
    new = client.get("/api/data/prices", params={"tickers": "TEST"}).json()
    assert old["series"]["TEST"]["close"][0] == pytest.approx(100.375)
    assert new["series"]["TEST"]["close"][0] == pytest.approx(100.375 / 2)


@pytest.mark.parametrize(
    ("params", "code", "text"),
    [
        ({"tickers": ""}, 422, "minst en ticker"),
        ({"tickers": "NVDA;DROP"}, 422, "ogiltiga tickers"),
        ({"tickers": ",".join(f"T{i}" for i in range(51))}, 422, "högst 50"),
        ({"tickers": "TEST", "start": "2026-12-01", "end": "2026-11-01"}, 422, "start måste"),
        ({"tickers": "TEST", "snapshot": "../x"}, 422, ""),
        ({"tickers": "TEST", "snapshot": "20990101T000000Z-ffffff"}, 404, "finns inte"),
    ],
)
def test_ogiltiga_prisanrop(
    client: TestClient, snapshot: str, params: dict[str, str], code: int, text: str
) -> None:
    response = client.get("/api/data/prices", params=params)
    assert response.status_code == code
    assert text in response.text


def test_priser_utan_godkand_version(client: TestClient) -> None:
    response = client.get("/api/data/prices", params={"tickers": "NVDA"})
    assert response.status_code == 404
    assert "ingen godkänd version" in response.text


# --- OpenAPI ---


def test_openapi_innehaller_alla_endpoints(client: TestClient) -> None:
    schema = client.get("/api/openapi.json").json()
    assert client.get("/api/docs").status_code == 200
    assert set(schema["paths"]) >= {
        "/api/data/status",
        "/api/data/universe/{name}",
        "/api/data/snapshots",
        "/api/data/quality/{snapshot}",
        "/api/data/prices",
    }
    assert "PricesOut" in schema["components"]["schemas"]


def test_cli_skriver_openapi(tmp_path: Path) -> None:
    from quant_terminal.cli import main  # noqa: PLC0415

    out = tmp_path / "openapi.json"
    assert main(["api", "openapi", "--output", str(out)]) == 0
    assert "/api/data/prices" in json.loads(out.read_text(encoding="utf-8"))["paths"]
