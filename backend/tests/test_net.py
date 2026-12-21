import logging
import re
import threading
from collections.abc import Callable
from pathlib import Path

import httpx2 as httpx
import pytest

from quant_terminal.net import (
    BudgetExceededError,
    BudgetGuard,
    HostNotAllowedError,
    RetriesExhaustedError,
    SafeHttpClient,
    Sources,
    load_sources,
    redact_url,
)
from quant_terminal.net.client import AllowlistTransport
from quant_terminal.net.sources import SourceConfig, SourcesConfigError

REPO = Path(__file__).resolve().parents[2]
SECRET = "hemlig-nyckel-123"  # noqa: S105  # pragma: allowlist secret

SOURCES_TOML = """
budget_fraction = 0.8

[sources.test]
description = "Testkälla"
hosts = ["api.example.com"]
per_hour = 10
per_day = 15
min_interval_seconds = 0.0

[sources.annan]
description = "Annan källa"
hosts = ["other.example.com"]
per_hour = 100
per_day = 100
min_interval_seconds = 2.0
"""


class FakeClock:
    """Styrbar klocka: både väggklocka (budget) och monoton klocka (strypning)."""

    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


Handler = Callable[[httpx.Request], httpx.Response]


class Recorder:
    """Låtsastransport som registrerar varje förfrågan och svarar enligt en lista."""

    def __init__(self, responses: list[httpx.Response | Exception] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self._responses = responses or []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._responses:
            item = self._responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return httpx.Response(200, json={"ok": True})


@pytest.fixture
def sources(tmp_path: Path) -> Sources:
    path = tmp_path / "sources.toml"
    path.write_text(SOURCES_TOML, encoding="utf-8")
    return load_sources(path)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def budget(tmp_path: Path, clock: FakeClock) -> BudgetGuard:
    return BudgetGuard(tmp_path / "state" / "budget.sqlite", clock=clock)


def make_client(
    sources: Sources, budget: BudgetGuard, clock: FakeClock, recorder: Recorder
) -> SafeHttpClient:
    return SafeHttpClient(
        sources,
        budget,
        transport=httpx.MockTransport(recorder),
        sleep=clock.sleep,
        monotonic=clock,
    )


# --- Allowlist ---


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.com/data",
        "http://api.example.com/data",
        "https://other.example.com/data",
        "https://api.example.com.evil.com/data",
        "ftp://api.example.com/data",
    ],
)
def test_otillaten_vard_nekas_innan_anrop_och_budget(
    sources: Sources, budget: BudgetGuard, clock: FakeClock, url: str
) -> None:
    recorder = Recorder()
    with (
        make_client(sources, budget, clock, recorder) as client,
        pytest.raises(HostNotAllowedError),
    ):
        client.get("test", url)
    assert recorder.requests == []
    assert budget.usage(sources.get("test")).hour_used == 0


def test_okand_kalla_ar_ett_fel(sources: Sources, budget: BudgetGuard, clock: FakeClock) -> None:
    with (
        make_client(sources, budget, clock, Recorder()) as client,
        pytest.raises(KeyError, match="okänd datakälla 'finns_inte'"),
    ):
        client.get("finns_inte", "https://api.example.com/")


def test_omdirigering_foljs_inte(sources: Sources, budget: BudgetGuard, clock: FakeClock) -> None:
    recorder = Recorder(
        [httpx.Response(302, headers={"Location": "https://evil.example.com/stjal"})]
    )
    with make_client(sources, budget, clock, recorder) as client:
        response = client.get("test", "https://api.example.com/data")
    assert response.status_code == 302
    assert [r.url.host for r in recorder.requests] == ["api.example.com"]


def test_transportsparren_stoppar_okand_vard_direkt() -> None:
    recorder = Recorder()
    transport = AllowlistTransport(frozenset({"api.example.com"}), httpx.MockTransport(recorder))
    with httpx.Client(transport=transport) as raw, pytest.raises(HostNotAllowedError):
        raw.get("https://evil.example.com/")
    with httpx.Client(transport=transport) as raw, pytest.raises(HostNotAllowedError):
        raw.get("http://api.example.com/")
    assert recorder.requests == []


# --- Budgetvakt ---


def test_budgetvakten_stoppar_vid_80_procent(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    source = sources.get("test")
    assert source.hour_budget == 8  # 80 % av 10
    recorder = Recorder()
    with make_client(sources, budget, clock, recorder) as client:
        for _ in range(8):
            assert client.get("test", "https://api.example.com/").status_code == 200
        with pytest.raises(BudgetExceededError, match=r"8/8 senaste timmen"):
            client.get("test", "https://api.example.com/")
    assert len(recorder.requests) == 8


def test_rakningen_overlever_omstart(
    tmp_path: Path, sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    source = sources.get("test")
    for _ in range(8):
        budget.reserve(source)
    restarted = BudgetGuard(tmp_path / "state" / "budget.sqlite", clock=clock)
    with pytest.raises(BudgetExceededError):
        restarted.reserve(source)
    assert restarted.usage(source).hour_used == 8


def test_rullande_fonster_for_timme_och_dygn(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    source = sources.get("test")  # timbudget 8, dygnsbudget 12
    for _ in range(8):
        budget.reserve(source)
    clock.now += 3601  # timfönstret har passerat, dygnet inte
    for _ in range(4):
        budget.reserve(source)
    usage = budget.usage(source)
    assert (usage.hour_used, usage.day_used, usage.remaining) == (4, 12, 0)
    with pytest.raises(BudgetExceededError, match="12/12 senaste dygnet"):
        budget.reserve(source)
    clock.now += 86400  # hela dygnet har passerat
    budget.reserve(source)
    assert budget.usage(source).day_used == 1


def test_kallor_raknas_var_for_sig(sources: Sources, budget: BudgetGuard) -> None:
    for _ in range(8):
        budget.reserve(sources.get("test"))
    budget.reserve(sources.get("annan"))
    assert budget.usage(sources.get("annan")).hour_used == 1


# --- Omförsök ---


def test_429_med_retry_after_forsoks_om(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    recorder = Recorder([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200)])
    with make_client(sources, budget, clock, recorder) as client:
        assert client.get("test", "https://api.example.com/").status_code == 200
    assert len(recorder.requests) == 2
    assert clock.sleeps == [7.0]
    assert budget.usage(sources.get("test")).hour_used == 2  # omförsök räknas


def test_5xx_ger_exponentiell_backoff_och_till_slut_fel(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    recorder = Recorder([httpx.Response(503)] * 4)
    with (
        make_client(sources, budget, clock, recorder) as client,
        pytest.raises(RetriesExhaustedError, match=r"efter 4 försök \(senast HTTP 503\)"),
    ):
        client.get("test", "https://api.example.com/")
    assert len(recorder.requests) == 4
    assert clock.sleeps == [1.0, 2.0, 4.0]


def test_natverksfel_forsoks_om(sources: Sources, budget: BudgetGuard, clock: FakeClock) -> None:
    recorder = Recorder([httpx.ConnectError("nere"), httpx.Response(200)])
    with make_client(sources, budget, clock, recorder) as client:
        assert client.get("test", "https://api.example.com/").status_code == 200
    assert len(recorder.requests) == 2


def test_omforsok_stoppas_av_budgeten(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    source = sources.get("test")
    for _ in range(6):
        budget.reserve(source)  # 2 kvar av 8
    recorder = Recorder([httpx.Response(500)] * 4)
    with (
        make_client(sources, budget, clock, recorder) as client,
        pytest.raises(BudgetExceededError),
    ):
        client.get("test", "https://api.example.com/")
    assert len(recorder.requests) == 2


def test_4xx_returneras_utan_omforsok(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    recorder = Recorder([httpx.Response(404)])
    with make_client(sources, budget, clock, recorder) as client:
        assert client.get("test", "https://api.example.com/x").status_code == 404
    assert len(recorder.requests) == 1


def test_lang_retry_after_begransas(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    recorder = Recorder([httpx.Response(429, headers={"Retry-After": "3600"}), httpx.Response(200)])
    with make_client(sources, budget, clock, recorder) as client:
        client.get("test", "https://api.example.com/")
    assert clock.sleeps == [60.0]


# --- Strypning ---


def test_minsta_intervall_mellan_anrop(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    recorder = Recorder()
    with make_client(sources, budget, clock, recorder) as client:
        client.get("annan", "https://other.example.com/")
        clock.now += 0.5
        client.get("annan", "https://other.example.com/")
    assert clock.sleeps == [pytest.approx(1.5)]


# --- Hemligheter syns aldrig ---


def test_redact_url() -> None:
    url = f"https://api.example.com/x?ticker=NVDA&token={SECRET}&api_key={SECRET}&apikey=abc"
    redacted = redact_url(url)
    assert SECRET not in redacted
    assert "abc" not in redacted
    assert "ticker=NVDA" in redacted
    assert redacted.count("***") == 3


def test_nyckeln_syns_aldrig_i_loggar_eller_fel(
    sources: Sources, budget: BudgetGuard, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="quant_terminal.net")
    recorder = Recorder(
        [httpx.Response(200), httpx.ConnectError("nere")] + [httpx.Response(500)] * 4
    )
    url = "https://api.example.com/prices"
    with make_client(sources, budget, clock, recorder) as client:
        client.get(
            "test", url, params={"token": SECRET}, headers={"Authorization": f"Token {SECRET}"}
        )
        with pytest.raises(RetriesExhaustedError) as exc:
            client.get("test", f"{url}?token={SECRET}")
    assert recorder.requests[0].headers["Authorization"] == f"Token {SECRET}"  # skickades
    assert caplog.records, "inga loggar skrevs"
    assert SECRET not in caplog.text
    assert SECRET not in str(exc.value)
    assert re.search(r"test GET https://api\.example\.com/prices\?token=\*\*\* -> 200", caplog.text)


# --- Konfiguration ---


def test_repots_kallor_stammer_med_kostnad_md() -> None:
    sources = load_sources(REPO / "config" / "sources.toml")
    kostnad = (REPO / "KOSTNAD.md").read_text(encoding="utf-8")
    section = kostnad.split("## Godkända adresser för utgående trafik")[1].split("\n## ")[0]
    documented = set(re.findall(r"`([a-z0-9.-]+\.[a-z]+)`", section))
    assert sources.all_hosts == documented


def test_repots_tiingo_budget() -> None:
    tiingo = load_sources(REPO / "config" / "sources.toml").get("tiingo")
    assert (tiingo.hour_budget, tiingo.day_budget) == (40, 800)


@pytest.mark.parametrize(
    ("toml", "match"),
    [
        ("budget_fraction = 0.8\n", "inga källor"),
        (SOURCES_TOML.replace("per_hour = 10\n", "per_hour = 0\n", 1), "per_hour"),
        (SOURCES_TOML.replace("per_day = 15", "per_day = 5"), "får inte överstiga per_day"),
        (SOURCES_TOML.replace('["other.example.com"]', '["api.example.com"]'), "finns i både"),
        (
            SOURCES_TOML.replace('["api.example.com"]', '["https://api.example.com"]'),
            "ogiltig värd",
        ),
        (SOURCES_TOML.replace("budget_fraction = 0.8", "budget_fraction = 1.5"), "budget_fraction"),
        (SOURCES_TOML + "\nokant = [", "ogiltig källkonfiguration"),
    ],
)
def test_ogiltig_kallkonfiguration(tmp_path: Path, toml: str, match: str) -> None:
    path = tmp_path / "sources.toml"
    path.write_text(toml, encoding="utf-8")
    with pytest.raises(SourcesConfigError, match=match):
        load_sources(path)


def test_sourceconfig_budget_avrundas_nedat() -> None:
    s = SourceConfig(
        name="x",
        description="x",
        hosts=("a.example.com",),
        per_hour=7,
        per_day=7,
        min_interval_seconds=0,
        budget_fraction=0.8,
    )
    assert s.hour_budget == 5  # 5,6 avrundat nedåt


# --- Kantfall ---


def test_retry_after_som_datum_ger_vanlig_backoff(
    sources: Sources, budget: BudgetGuard, clock: FakeClock
) -> None:
    recorder = Recorder(
        [
            httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}),
            httpx.Response(200),
        ]
    )
    with make_client(sources, budget, clock, recorder) as client:
        client.get("test", "https://api.example.com/")
    assert clock.sleeps == [1.0]


def test_ovantat_fel_vid_registrering_aterstalls(
    sources: Sources, budget: BudgetGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = sources.get("test")
    budget.reserve(source)

    def boom(*_: object) -> tuple[int, int]:
        raise RuntimeError("diskfel")

    monkeypatch.setattr(BudgetGuard, "_counts", staticmethod(boom))
    with pytest.raises(RuntimeError):
        budget.reserve(source)
    monkeypatch.undo()
    assert budget.usage(source).hour_used == 1  # inget halvt registrerat anrop
    budget.reserve(source)  # databasen är inte låst


def test_samtidiga_anrop_gar_inte_over_budgeten(tmp_path: Path, sources: Sources) -> None:
    source = sources.get("test")  # timbudget 8
    path = tmp_path / "delad.sqlite"
    BudgetGuard(path)
    ok: list[int] = []
    denied: list[int] = []
    barrier = threading.Barrier(20)

    def worker(i: int) -> None:
        guard = BudgetGuard(path)  # egen anslutning, som en egen process
        barrier.wait()
        try:
            guard.reserve(source)
            ok.append(i)
        except BudgetExceededError:
            denied.append(i)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert (len(ok), len(denied)) == (8, 12)
    assert BudgetGuard(path).usage(source).hour_used == 8
