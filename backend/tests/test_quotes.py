"""Bevakningslistans nyckeltal (#58): handräknade värden och API:t."""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.api.app import create_app
from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.data.quotes import compute_quotes
from quant_terminal.settings import Settings

REPO = Path(__file__).resolve().parents[2]


def frame(ticker: str, closes: list[float], start: str = "2025-01-02") -> pd.DataFrame:
    days = [d.date() for d in pd.bdate_range(start, periods=len(closes))]
    return pd.DataFrame(
        {
            "ticker": ticker,
            "day": days,
            "adj_open": closes,
            "adj_high": [c * 1.01 for c in closes],
            "adj_low": [c * 0.99 for c in closes],
            "adj_close": closes,
            "adj_volume": [1000.0 + i for i in range(len(closes))],
        }
    )


def test_avkastning_over_handelsdagar() -> None:
    closes = [100.0 + i for i in range(300)]  # stiger en krona om dagen
    [q] = compute_quotes(frame("AAA", closes))
    last = closes[-1]
    assert q.last == last
    assert q.change_1d == pytest.approx(last / closes[-2] - 1)
    assert q.ret_1m == pytest.approx(last / closes[-22] - 1)
    assert q.ret_3m == pytest.approx(last / closes[-64] - 1)
    assert q.ret_1y == pytest.approx(last / closes[-253] - 1)
    assert q.volume_20d == pytest.approx(sum(1000.0 + i for i in range(280, 300)) / 20)
    assert q.stale is False


def test_52_veckor_och_avstand_fran_toppen() -> None:
    closes = [100.0] * 50 + [200.0] + [150.0] * 260  # toppen ligger mer än ett år bak
    [q] = compute_quotes(frame("AAA", closes))
    assert q.high_52w == pytest.approx(150.0 * 1.01)  # bara senaste 252 dagarna
    assert q.low_52w == pytest.approx(150.0 * 0.99)
    assert q.from_high_52w == pytest.approx(150.0 / (150.0 * 1.01) - 1)


def test_hittills_i_ar_fran_sista_stangningen_forra_aret() -> None:
    df = frame("AAA", [100.0, 110.0, 120.0, 132.0], start="2025-12-30")  # 30, 31 dec, 1, 2 jan
    [q] = compute_quotes(df)
    assert q.last_day == date(2026, 1, 2)
    assert q.ret_ytd == pytest.approx(132.0 / 110.0 - 1)


def test_kort_historik_ger_null_inte_fel() -> None:
    [q] = compute_quotes(frame("NY", [10.0, 11.0]))
    assert q.change_1d == pytest.approx(0.1)
    assert q.ret_1m is None
    assert q.ret_1y is None
    assert q.ret_ytd is None


def test_gammal_ticker_markeras() -> None:
    df = pd.concat([frame("AAA", [1.0] * 10), frame("OLD", [1.0] * 5)])
    quotes = {q.ticker: q for q in compute_quotes(df)}
    assert quotes["AAA"].stale is False
    assert quotes["OLD"].stale is True


def test_tomt_utdrag() -> None:
    assert compute_quotes(frame("AAA", [])) == []


# --- API ---


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.chdir(REPO / "backend")  # så att config/universes hittas
    settings = Settings(
        postgres_user="t",
        postgres_password="t",  # noqa: S106  # pragma: allowlist secret
        postgres_db="t",
        data_dir=tmp_path,
    )
    return TestClient(create_app(settings), base_url="http://localhost")


def write_lake(tmp_path: Path, closes: dict[str, list[float]]) -> None:
    lake = DataLake(tmp_path / "lake")
    days = pd.bdate_range("2026-01-02", periods=max(len(c) for c in closes.values()))
    bars = {
        t: [DailyBar(d.date(), c, c, c, c, 100.0) for d, c in zip(days, cs, strict=False)]
        for t, cs in closes.items()
    }
    lake.approve(lake.write_snapshot(bars).id)


def test_quotes_via_api(client: TestClient, tmp_path: Path) -> None:
    write_lake(tmp_path, {"NVDA": [100.0 + i for i in range(30)], "SMH": [50.0] * 30})
    body = client.get("/api/data/quotes").json()
    assert body["universe"] == "us_semiconductors"
    assert body["as_of"] == str(pd.bdate_range("2026-01-02", periods=30)[-1].date())
    quotes = {q["ticker"]: q for q in body["quotes"]}
    assert set(quotes) == {"NVDA", "SMH"}
    assert quotes["NVDA"]["group"] == "bolag"
    assert quotes["NVDA"]["name"].startswith("NVIDIA")
    assert quotes["SMH"]["group"] == "bransch"
    assert quotes["NVDA"]["ret_1m"] == pytest.approx(129.0 / 108.0 - 1)
    assert quotes["SMH"]["change_1d"] == 0.0
    assert "AMD" in body["missing"]
    # Bolagen kommer i universumets ordning, före referenserna.
    assert [q["ticker"] for q in body["quotes"]] == ["NVDA", "SMH"]


def test_quotes_tom_datasjo_och_okant_universum(client: TestClient) -> None:
    r = client.get("/api/data/quotes")
    assert r.status_code == 404
    assert "qt data sync" in r.json()["detail"]
    assert client.get("/api/data/quotes?universe=finnsinte").status_code == 404
    assert client.get("/api/data/quotes?universe=../x").status_code == 422
