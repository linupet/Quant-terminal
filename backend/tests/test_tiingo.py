import json
from datetime import date
from pathlib import Path

import httpx2 as httpx
import pytest
from pydantic import SecretStr

import quant_terminal.cli as cli_module
from quant_terminal.cli import main
from quant_terminal.data.models import FetchStatus
from quant_terminal.data.tiingo import (
    INFO,
    MissingApiKeyError,
    TiingoAdapter,
    tiingo_symbol,
)
from quant_terminal.net import BudgetGuard, SafeHttpClient, load_sources
from quant_terminal.universe import load_universe

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "tiingo"
KEY = SecretStr("testnyckel-abc")  # pragma: allowlist secret


def fixture(name: str) -> object:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeTiingo:
    """Svarar som Tiingo per ticker och registrerar alla förfrågningar."""

    def __init__(self, by_symbol: dict[str, tuple[int, object]] | None = None) -> None:
        self.by_symbol = by_symbol or {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        symbol = request.url.path.split("/")[3]
        status, body = self.by_symbol.get(symbol, (200, fixture("syntetisk_split_utdelning.json")))
        return httpx.Response(status, json=body)


@pytest.fixture
def budget(tmp_path: Path) -> BudgetGuard:
    return BudgetGuard(tmp_path / "budget.sqlite")


def adapter(fake: FakeTiingo, budget: BudgetGuard) -> TiingoAdapter:
    client = SafeHttpClient(
        load_sources(REPO / "config" / "sources.toml"),
        budget,
        transport=httpx.MockTransport(fake),
        sleep=lambda _: None,
    )
    return TiingoAdapter(client, KEY)


# --- Kontraktet ---


def test_adaptern_deklarerar_kostnad_villkor_och_grans() -> None:
    assert INFO.source == "tiingo"
    assert "gratis" in INFO.cost
    assert "icke-kommersiellt" in INFO.terms
    assert "40" in INFO.limits


def test_saknad_nyckel_ger_tydligt_fel(budget: BudgetGuard) -> None:
    client = SafeHttpClient(load_sources(REPO / "config" / "sources.toml"), budget)
    for key in (None, SecretStr(""), SecretStr("  ")):
        with pytest.raises(MissingApiKeyError, match=r"tiingo\.com"):
            TiingoAdapter(client, key)


# --- Hämtning och tolkning ---


def test_hamtar_rapriser_och_handelser(budget: BudgetGuard) -> None:
    fake = FakeTiingo()
    result = adapter(fake, budget).fetch_daily(
        "TEST", start=date(2026, 11, 1), end=date(2026, 11, 6)
    )
    assert result.status is FetchStatus.OK
    assert [b.day for b in result.bars] == [date(2026, 11, d) for d in (2, 3, 4, 5, 6)]
    split = result.bars[3]
    assert (split.close, split.split_factor) == (103.0, 4.0)
    assert result.bars[1].div_cash == 0.5
    assert result.bars[0].close == 402.0  # råpris, inte justerat
    assert result.bars[0].vendor_adj_close == 100.375


def test_forfragan_har_ratt_url_parametrar_och_header(budget: BudgetGuard) -> None:
    fake = FakeTiingo()
    adapter(fake, budget).fetch_daily("BRK.B", start=date(2026, 11, 1), end=date(2026, 11, 6))
    (req,) = fake.requests
    assert req.url.host == "api.tiingo.com"
    assert req.url.path == "/tiingo/daily/brk-b/prices"
    assert dict(req.url.params) == {
        "format": "json",
        "resampleFreq": "daily",
        "startDate": "2026-11-01",
        "endDate": "2026-11-06",
    }
    assert req.headers["Authorization"] == "Token testnyckel-abc"
    assert "token" not in str(req.url).lower()  # nyckeln aldrig i URL:en


def test_utan_start_hamtas_hela_historiken(budget: BudgetGuard) -> None:
    fake = FakeTiingo()
    adapter(fake, budget).fetch_daily("TEST")
    assert fake.requests[0].url.params["startDate"] == "1900-01-01"
    assert "endDate" not in fake.requests[0].url.params


def test_inkrementell_hamtning_anvander_start_per_ticker(budget: BudgetGuard) -> None:
    fake = FakeTiingo()
    adapter(fake, budget).fetch_many(["AAA", "BBB"], start_by_ticker={"AAA": date(2026, 12, 1)})
    starts = {r.url.path.split("/")[3]: r.url.params["startDate"] for r in fake.requests}
    assert starts == {"aaa": "2026-12-01", "bbb": "1900-01-01"}


def test_tom_period(budget: BudgetGuard) -> None:
    fake = FakeTiingo({"test": (200, [])})
    result = adapter(fake, budget).fetch_daily("TEST", start=date(2026, 12, 20))
    assert result.status is FetchStatus.EMPTY
    assert result.ok


def test_start_efter_slut_gor_inget_anrop(budget: BudgetGuard) -> None:
    fake = FakeTiingo()
    result = adapter(fake, budget).fetch_daily(
        "TEST", start=date(2026, 12, 2), end=date(2026, 12, 1)
    )
    assert result.status is FetchStatus.EMPTY
    assert fake.requests == []


@pytest.mark.parametrize(
    ("response", "status"),
    [
        ((404, fixture("hittades_inte.json")), FetchStatus.NOT_FOUND),
        ((200, fixture("hittades_inte.json")), FetchStatus.NOT_FOUND),
        ((400, {"detail": "bad"}), FetchStatus.NOT_FOUND),
        ((200, fixture("trasig_rad.json")), FetchStatus.INVALID),
        ((200, "inte en lista"), FetchStatus.INVALID),
    ],
)
def test_felaktiga_svar_kraschar_inte(
    budget: BudgetGuard, response: tuple[int, object], status: FetchStatus
) -> None:
    fake = FakeTiingo({"finnsej": response})
    result = adapter(fake, budget).fetch_daily("FINNSEJ")
    assert result.status is status
    assert not result.ok
    assert result.message


def test_dubbla_datum_ar_ogiltigt(budget: BudgetGuard) -> None:
    rows = fixture("syntetisk_split_utdelning.json")
    assert isinstance(rows, list)
    fake = FakeTiingo({"test": (200, [*rows, rows[0]])})
    assert adapter(fake, budget).fetch_daily("TEST").status is FetchStatus.INVALID


def test_svar_som_inte_ar_json(budget: BudgetGuard) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>underhåll</html>")

    client = SafeHttpClient(
        load_sources(REPO / "config" / "sources.toml"),
        budget,
        transport=httpx.MockTransport(handler),
    )
    assert TiingoAdapter(client, KEY).fetch_daily("TEST").status is FetchStatus.INVALID


# --- Flera tickers ---


def test_avnoterad_ticker_stoppar_inte_resten(budget: BudgetGuard) -> None:
    fake = FakeTiingo({"finnsej": (404, fixture("hittades_inte.json"))})
    summary = adapter(fake, budget).fetch_many(["AAA", "FINNSEJ", "BBB"])
    assert [r.status for r in summary.results] == [
        FetchStatus.OK,
        FetchStatus.NOT_FOUND,
        FetchStatus.OK,
    ]
    assert [r.ticker for r in summary.failed] == ["FINNSEJ"]
    assert summary.total_bars == 10


def test_fel_nyckel_stoppar_direkt(budget: BudgetGuard) -> None:
    fake = FakeTiingo({"aaa": (401, {"detail": "Invalid token"})})
    with pytest.raises(PermissionError, match="TIINGO_API_KEY"):
        adapter(fake, budget).fetch_many(["AAA", "BBB", "CCC"])
    assert len(fake.requests) == 1  # bränner inte budget på resten


def test_serverfel_for_en_ticker_stoppar_inte_resten(budget: BudgetGuard) -> None:
    fake = FakeTiingo({"aaa": (503, {})})
    summary = adapter(fake, budget).fetch_many(["AAA", "BBB"])
    assert summary.results[0].status is FetchStatus.INVALID
    assert "misslyckades efter 4 försök" in summary.results[0].message
    assert summary.results[1].status is FetchStatus.OK


def test_hela_universumet_ryms_inom_en_timmes_budget(budget: BudgetGuard) -> None:
    universe = load_universe("us_semiconductors", REPO / "config" / "universes")
    fake = FakeTiingo()
    summary = adapter(fake, budget).fetch_many(universe.all_tickers)
    assert summary.stopped_reason == ""
    assert len(fake.requests) == len(universe.all_tickers) == 37
    usage = budget.usage(load_sources(REPO / "config" / "sources.toml").get("tiingo"))
    assert usage.hour_used == 37 <= usage.hour_budget == 40


def test_budgeten_tar_slut_och_resten_lamnas(budget: BudgetGuard) -> None:
    fake = FakeTiingo()
    tickers = [f"T{i:02d}" for i in range(45)]
    summary = adapter(fake, budget).fetch_many(tickers)
    assert len(summary.results) == 40
    assert "budgeten för tiingo är slut" in summary.stopped_reason
    assert len(fake.requests) == 40


def test_tiingo_symbol() -> None:
    assert tiingo_symbol("BRK.B") == "brk-b"
    assert tiingo_symbol("NVDA") == "nvda"


# --- Kommandoraden ---


def test_cli_check_tiingo_utan_konfiguration_ger_begripligt_fel(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["data", "check-tiingo"]) == 1
    err = capsys.readouterr().err
    assert "konfigurationen i .env" in err
    assert "postgres_password" in err


def test_cli_check_tiingo_utan_nyckel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("POSTGRES_USER", "qt")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pw")  # pragma: allowlist secret
    monkeypatch.setenv("POSTGRES_DB", "qt")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.chdir(REPO / "backend")
    assert main(["data", "check-tiingo"]) == 1
    assert "TIINGO_API_KEY saknas" in capsys.readouterr().err


@pytest.fixture
def cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("POSTGRES_USER", "qt")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pw")  # pragma: allowlist secret
    monkeypatch.setenv("POSTGRES_DB", "qt")
    monkeypatch.setenv("TIINGO_API_KEY", "testnyckel-abc")  # pragma: allowlist secret
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.chdir(REPO / "backend")
    fake = FakeTiingo()
    real = cli_module.SafeHttpClient

    def with_fake_transport(*args: object, **kwargs: object) -> SafeHttpClient:
        return real(*args, transport=httpx.MockTransport(fake), **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(cli_module, "SafeHttpClient", with_fake_transport)
    return tmp_path


def test_cli_check_tiingo_lyckas(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["data", "check-tiingo", "--ticker", "TEST"]) == 0
    out = capsys.readouterr().out
    assert "Tiingo TEST: ok" in out
    assert "2026-11-06" in out
    assert "Budget: 1/40 senaste timmen, 1/800 senaste dygnet" in out
    assert "testnyckel" not in out


def test_cli_check_tiingo_nar_budgeten_ar_slut(
    cli_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sources = load_sources(REPO / "config" / "sources.toml")
    guard = BudgetGuard(cli_env / "state" / "budget.sqlite")
    for _ in range(40):
        guard.reserve(sources.get("tiingo"))
    assert main(["data", "check-tiingo"]) == 1
    assert "budgeten för tiingo är slut" in capsys.readouterr().err
