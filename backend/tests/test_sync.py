import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2 as httpx
import pytest
from pydantic import SecretStr

import quant_terminal.cli as cli_module
from quant_terminal.cli import main
from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.data.quality import QualityConfig
from quant_terminal.data.sync import (
    bars_by_ticker,
    find_resumable,
    read_status,
    run_sync,
    schedule_loop,
    should_run,
)
from quant_terminal.data.tiingo import TiingoAdapter
from quant_terminal.data.yahoo import YahooControl, YahooRow
from quant_terminal.net import BudgetGuard, SafeHttpClient, Sources, load_sources
from quant_terminal.universe import Universe

REPO = Path(__file__).resolve().parents[2]
STOCKHOLM = ZoneInfo("Europe/Stockholm")
CONFIG = QualityConfig(gap_check_from=date(2000, 1, 1))


def weekdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def row(d: date, close: float, split: float = 1.0) -> dict[str, object]:
    return {
        "date": f"{d.isoformat()}T00:00:00.000Z",
        "open": close,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "volume": 1000,
        "adjClose": close,
        "divCash": 0.0,
        "splitFactor": split,
    }


class FakeTiingo:
    """Tiingo med en prisserie per ticker. Svarar bara med dagar från och med startDate."""

    def __init__(self) -> None:
        days = weekdays(date(2026, 11, 2), date(2026, 11, 13))
        self.rows: dict[str, list[dict[str, object]]] = {
            sym: [row(d, base + i) for i, d in enumerate(days)]
            for sym, base in (("aaa", 100.0), ("bbb", 50.0), ("ccc", 400.0))
        }
        self.requests: list[httpx.Request] = []
        self.status: dict[str, int] = {}

    def add_day(self, d: date, closes: dict[str, float]) -> None:
        for sym, c in closes.items():
            self.rows[sym].append(row(d, c))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        sym = request.url.path.split("/")[3]
        if sym in self.status:
            return httpx.Response(self.status[sym], json={"detail": "fel"})
        start = request.url.params["startDate"]
        body = [r for r in self.rows.get(sym, []) if str(r["date"])[:10] >= start]
        return httpx.Response(200, json=body)

    def starts(self) -> dict[str, str]:
        return {r.url.path.split("/")[3]: r.url.params["startDate"] for r in self.requests}


UNIVERSE = Universe.model_validate(
    {
        "name": "test",
        "description": "Test",
        "currency": "USD",
        "calendar": "XNYS",
        "sources": [{"etf": "SMH", "provider": "x", "url": "https://x", "as_of": "2026-01-01"}],
        "members": [
            {"ticker": "AAA", "name": "A", "in_etfs": ["SMH"]},
            {"ticker": "BBB", "name": "B", "in_etfs": ["SMH"]},
        ],
        "benchmarks": [{"ticker": "CCC", "name": "C", "role": "marknad"}],
    }
)


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.sources: Sources = load_sources(REPO / "config" / "sources.toml")
        self.budget = BudgetGuard(tmp / "state" / "budget.sqlite")
        self.lake = DataLake(tmp / "lake")
        self.fake = FakeTiingo()
        self.yahoo_closes: dict[str, dict[date, float]] | None = None
        self.yahoo_fail = False

    def yahoo_history(self, ticker: str, start: date, end: date) -> list[YahooRow]:
        if self.yahoo_fail:
            raise RuntimeError("Too Many Requests")
        source = self.yahoo_closes or {
            t.upper(): {date.fromisoformat(str(r["date"])[:10]): float(r["close"]) for r in rows}  # type: ignore[arg-type]
            for t, rows in self.fake.rows.items()
        }
        return [
            YahooRow(day=d, close=c, dividends=0.0, splits=1.0)
            for d, c in source[ticker].items()
            if start <= d <= end
        ]

    def sync(self, **kwargs: object):  # type: ignore[no-untyped-def]
        client = SafeHttpClient(
            self.sources,
            self.budget,
            transport=httpx.MockTransport(self.fake),
            sleep=lambda _: None,
        )
        yahoo = YahooControl(
            self.sources, self.budget, history_fn=self.yahoo_history, sleep=lambda _: None
        )
        return run_sync(
            universe=UNIVERSE,
            lake=self.lake,
            tiingo=TiingoAdapter(client, SecretStr("nyckel")),
            sources=self.sources,
            budget=self.budget,
            report_dir=self.tmp / "state" / "quality",
            status_path=self.tmp / "state" / "sync_status.json",
            quality_config=CONFIG,
            yahoo=yahoo,
            sessions=weekdays,
            **kwargs,  # type: ignore[arg-type]
        )


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


# --- Hela flödet ---


def test_forsta_synken_hamtar_allt_och_godkanns(env: Env) -> None:
    result = env.sync()
    assert result.approved
    assert result.quality == "grön"
    assert (result.tickers_ok, result.new_rows) == (3, 30)
    assert env.lake.current() == result.snapshot
    assert set(env.fake.starts().values()) == {"1900-01-01"}
    assert "3 tickers och 30 dagar jämförda, 0 avvikelser" in result.control_summary
    status = read_status(env.tmp / "state" / "sync_status.json")
    assert status is not None
    assert status["approved"] is True
    assert status["current"] == result.snapshot
    assert (env.tmp / "state" / "quality" / f"{result.snapshot}.json").is_file()


def test_andra_synken_ar_inkrementell_och_gor_inget_utan_nya_dagar(env: Env) -> None:
    first = env.sync()
    env.fake.requests.clear()
    second = env.sync()
    assert env.fake.starts() == {"aaa": "2026-11-14", "bbb": "2026-11-14", "ccc": "2026-11-14"}
    assert second.snapshot is None
    assert second.message == "inga nya dagar, gällande version oförändrad"
    assert env.lake.current() == first.snapshot
    assert len(env.lake.snapshots()) == 1


def test_ny_dag_ger_ny_godkand_version(env: Env) -> None:
    first = env.sync()
    env.fake.add_day(date(2026, 11, 16), {"aaa": 111.0, "bbb": 61.0, "ccc": 411.0})
    second = env.sync()
    assert second.approved
    assert second.new_rows == 3
    assert env.lake.info(second.snapshot or "").parent == first.snapshot
    assert env.lake.latest_day_by_ticker()["AAA"] == date(2026, 11, 16)


def test_rod_kvalitet_godkanns_inte(env: Env) -> None:
    first = env.sync()
    # 4:1-fall i råpris utan splitfaktor: troligen en split som saknas.
    env.fake.add_day(date(2026, 11, 16), {"aaa": 27.5, "bbb": 61.0, "ccc": 411.0})
    result = env.sync()
    assert not result.approved
    assert result.quality == "röd"
    assert not result.ok
    assert env.lake.current() == first.snapshot
    assert "möjlig split saknas" in result.quality_summary


def test_ticker_som_inte_finns_stoppar_inte_synken(env: Env) -> None:
    env.fake.status["bbb"] = 404
    result = env.sync()
    assert result.approved  # gult: ticker saknas helt
    assert result.quality == "gul"
    assert set(result.failures) == {"BBB"}
    assert "hittades inte" in result.failures["BBB"]


def test_budgeten_tar_slut_och_nasta_synk_fortsatter(env: Env) -> None:
    tiingo = env.sources.get("tiingo")
    for _ in range(tiingo.hour_budget - 2):
        env.budget.reserve(tiingo)
    first = env.sync()
    assert "budgeten för tiingo är slut" in first.stopped_reason
    assert first.tickers_ok == 2
    assert first.approved  # gult: en ticker saknas än

    env.budget = BudgetGuard(env.tmp / "state" / "ny-budget.sqlite")  # en timme senare
    env.fake.requests.clear()
    env.sync()
    assert env.fake.starts()["ccc"] == "1900-01-01"  # hela historiken för den som saknades
    assert set(env.lake.latest_day_by_ticker()) == {"AAA", "BBB", "CCC"}


def test_fel_hos_yahoo_stoppar_inte_synken(env: Env) -> None:
    env.yahoo_fail = True
    result = env.sync()
    assert result.approved
    assert "3 ej tillgängliga hos Yahoo" in result.control_summary


def test_avvikelse_mot_yahoo_ger_gul(env: Env) -> None:
    closes = {
        t.upper(): {date.fromisoformat(str(r["date"])[:10]): float(r["close"]) for r in rows}  # type: ignore[arg-type]
        for t, rows in env.fake.rows.items()
    }
    closes["AAA"][date(2026, 11, 10)] = 200.0
    env.yahoo_closes = closes
    result = env.sync()
    assert result.quality == "gul"
    assert "avvikelse mot kontrollkälla" in result.quality_summary


def test_full_synk_hamtar_hela_historiken_igen(env: Env) -> None:
    env.sync()
    env.fake.requests.clear()
    result = env.sync(full=True)
    assert set(env.fake.starts().values()) == {"1900-01-01"}
    assert result.mode == "full"
    assert result.snapshot is not None


def test_tom_sjo_och_ingen_data_ar_rott(env: Env) -> None:
    for sym in ("aaa", "bbb", "ccc"):
        env.fake.status[sym] = 404
    result = env.sync()
    assert result.quality == "röd"
    assert env.lake.current() is None
    assert "datasjön är fortfarande tom" in result.message


def test_statusfilen_skrivs_aven_vid_krasch(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    def crash(*_: object, **__: object) -> None:
        raise OSError("disken är full")

    monkeypatch.setattr(env.lake, "write_snapshot", crash)
    with pytest.raises(OSError, match="disken är full"):
        env.sync()
    status = read_status(env.tmp / "state" / "sync_status.json")
    assert status is not None
    assert status["finished_at"]
    assert status["current"] is None


def test_format(env: Env) -> None:
    text = env.sync().format()
    assert "Synk (inkrementell) av test: ny version godkänd" in text
    assert "Hämtade: 3/3 tickers, 30 nya rader" in text
    assert "Kvalitet för" in text


# --- Schemaläggning ---


def at(local: str) -> datetime:
    return datetime.fromisoformat(local).replace(tzinfo=STOCKHOLM).astimezone(UTC)


@pytest.mark.parametrize(
    ("now", "last", "expected"),
    [
        ("2026-12-22 03:05", "2026-12-21 03:01", True),  # dags för dagens synk
        ("2026-12-22 03:05", "2026-12-22 03:01", False),  # redan körd idag
        ("2026-12-22 02:59", "2026-12-21 03:01", False),  # inte dags än
        ("2026-12-22 02:59", "2026-12-20 03:01", True),  # gårdagens missades (datorn sov)
        ("2026-12-22 14:00", "2026-12-21 22:00", True),  # vaknade efter 03:00
    ],
)
def test_should_run(now: str, last: str, expected: bool) -> None:
    assert should_run(at(now), at(last), time(3, 0), STOCKHOLM) is expected


def test_schemalaggaren_kor_aldrig_forsta_synken_sjalv() -> None:
    runs: list[int] = []
    schedule_loop(
        lambda: runs.append(1),
        lambda: None,
        at=time(3, 0),
        tz=STOCKHOLM,
        sleep=lambda _: None,
        max_checks=3,
    )
    assert runs == []


def test_schemalaggaren_kor_en_gang_och_tal_fel() -> None:
    last: list[datetime] = [at("2026-12-21 03:01")]
    runs: list[int] = []

    def run() -> None:
        runs.append(1)
        last[0] = at("2026-12-22 03:06")
        raise RuntimeError("nätet är nere")

    schedule_loop(
        run,
        lambda: last[0],
        at=time(3, 0),
        tz=STOCKHOLM,
        sleep=lambda _: None,
        now=lambda: at("2026-12-22 03:05"),
        max_checks=3,
    )
    assert runs == [1]  # felet avbröt inte loopen, och inget nytt försök samma dygn


# --- Kommandoraden ---


@pytest.fixture
def cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Env:
    e = Env(tmp_path)
    for k, v in {
        "POSTGRES_USER": "qt",
        "POSTGRES_PASSWORD": "pw",  # pragma: allowlist secret
        "POSTGRES_DB": "qt",
        "TIINGO_API_KEY": "nyckel",  # pragma: allowlist secret
        "DATA_DIR": str(tmp_path),
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(REPO / "backend")
    real_client, real_yahoo = cli_module.SafeHttpClient, cli_module.YahooControl
    monkeypatch.setattr(
        cli_module,
        "SafeHttpClient",
        lambda *a, **k: real_client(
            *a, transport=httpx.MockTransport(e.fake), sleep=lambda _: None, **k
        ),  # type: ignore[arg-type]
    )
    monkeypatch.setattr(
        cli_module,
        "YahooControl",
        lambda *a, **k: real_yahoo(*a, history_fn=e.yahoo_history, sleep=lambda _: None, **k),  # type: ignore[arg-type]
    )
    monkeypatch.setattr(cli_module, "load_universe", lambda _: UNIVERSE)
    monkeypatch.setattr(
        cli_module.QualityConfig, "load", classmethod(lambda cls, path=None: CONFIG)
    )
    return e


def test_cli_status_fore_forsta_synken(cli_env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["data", "status"]) == 0
    out = capsys.readouterr().out
    assert "Ingen synk har körts än" in out
    assert "Gällande version: ingen" in out
    assert "Budget tiingo: 0/40" in out


def test_cli_sync_status_och_verify(cli_env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["data", "sync"]) == 0
    out = capsys.readouterr().out
    assert "ny version godkänd" in out

    assert main(["data", "status"]) == 0
    out = capsys.readouterr().out
    assert "Resultat: ny version godkänd" in out
    assert "30 rader, 3 tickers" in out
    assert "Budget tiingo: 3/40" in out
    assert "Budget yahoo: 3/160" in out

    assert main(["data", "verify"]) == 0
    assert "1 av 1 versioner är oförändrade" in capsys.readouterr().out


def test_cli_verify_upptacker_andrad_fil(cli_env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    main(["data", "sync", "--no-control"])
    snap = cli_env.lake.current()
    path = cli_env.lake.dir / f"snapshot={snap}" / "prices.parquet"
    path.write_bytes(path.read_bytes() + b"x")
    capsys.readouterr()
    assert main(["data", "verify"]) == 1
    assert "FEL" in capsys.readouterr().out


def test_cli_verify_tom_sjo(cli_env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["data", "verify"]) == 0
    assert "Datasjön är tom" in capsys.readouterr().out


def test_cli_schedule_vantar_pa_forsta_synken(
    cli_env: Env, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli_module.time_module, "sleep", lambda _: None)
    assert main(["data", "schedule", "--max-checks", "2"]) == 0
    assert "efter kl. 03:00 (Europe/Stockholm)" in capsys.readouterr().out
    assert cli_env.lake.current() is None


def test_status_json_ar_lasbar_for_terminalen(env: Env) -> None:
    env.sync()
    data = json.loads((env.tmp / "state" / "sync_status.json").read_text(encoding="utf-8"))
    assert {"started_at", "finished_at", "snapshot", "approved", "quality", "failures"} <= set(data)


# --- Bugg #32: avbruten synk ska kunna återupptas utan omhämtning ---


def interrupt_yahoo_after(env: Env, calls: int) -> None:
    """Låter Yahoo-kontrollen avbrytas (Ctrl-C) efter ett antal anrop."""
    original = env.yahoo_history
    count = {"n": 0}

    def history(ticker: str, start: date, end: date) -> list[YahooRow]:
        count["n"] += 1
        if count["n"] > calls:
            raise KeyboardInterrupt
        return original(ticker, start, end)

    env.yahoo_history = history  # type: ignore[method-assign]


def test_avbrott_under_kontrollen_lamnar_okontrollerad_version(env: Env) -> None:
    interrupt_yahoo_after(env, 1)
    with pytest.raises(KeyboardInterrupt):
        env.sync()
    assert env.lake.current() is None
    (pending,) = env.lake.snapshots()
    assert pending.rows == 30
    status = read_status(env.tmp / "state" / "sync_status.json")
    assert status is not None
    assert "avbruten" in str(status["message"])


def test_nasta_synk_aterupptar_utan_att_hamta_om(env: Env) -> None:
    interrupt_yahoo_after(env, 1)
    with pytest.raises(KeyboardInterrupt):
        env.sync()
    pending = env.lake.snapshots()[0].id
    env.yahoo_history = Env.yahoo_history.__get__(env)  # type: ignore[method-assign]
    env.fake.requests.clear()

    result = env.sync()
    assert result.resumed == pending
    assert env.lake.current() == pending
    assert "1900-01-01" not in env.fake.starts().values()  # ingen omhämtning av historiken
    assert set(env.fake.starts().values()) == {"2026-11-14"}


def test_aterupptar_aldre_version_som_innehaller_allt(env: Env) -> None:
    """Fallet från Macen: komplett okontrollerad version, sedan en godkänd med färre tickers."""
    interrupt_yahoo_after(env, 1)
    with pytest.raises(KeyboardInterrupt):
        env.sync()
    complete = env.lake.snapshots()[0].id

    # Andra körningen (budgeten slut efter en ticker): ny version från tom bas, godkänd.
    only_aaa = bars_by_ticker(env.lake.prices(["AAA"], adjusted=False, snapshot=complete))
    smaller = env.lake.write_snapshot(only_aaa)
    env.lake.approve(smaller.id)
    report_dir = env.tmp / "state" / "quality"
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / f"{smaller.id}.json").write_text("{}", encoding="utf-8")

    env.yahoo_history = Env.yahoo_history.__get__(env)  # type: ignore[method-assign]
    env.fake.requests.clear()
    result = env.sync()
    assert result.resumed == complete
    assert env.lake.current() == complete
    assert set(env.lake.latest_day_by_ticker()) == {"AAA", "BBB", "CCC"}
    assert "1900-01-01" not in env.fake.starts().values()


def _bars(closes: dict[str, list[float]]) -> dict[str, list[DailyBar]]:
    days = weekdays(date(2026, 11, 2), date(2026, 11, 30))
    return {
        t: [DailyBar(d, c, c, c, c, 1000.0) for d, c in zip(days, cs, strict=False)]
        for t, cs in closes.items()
    }


def test_find_resumable_ersatter_aldrig_med_mindre_data(tmp_path: Path) -> None:
    lake = DataLake(tmp_path / "lake")
    reports = tmp_path / "reports"
    reports.mkdir()

    lacks_ticker = lake.write_snapshot(_bars({"AAA": [1, 2, 3]}))  # okontrollerad, bara AAA
    current = lake.write_snapshot(_bars({"AAA": [1, 2, 3], "BBB": [4, 5, 6]}))
    lake.approve(current.id)
    (reports / f"{current.id}.json").write_text("{}", encoding="utf-8")
    assert lacks_ticker.created_at < current.created_at
    assert find_resumable(lake, reports) is None  # saknar BBB

    (reports / f"{lacks_ticker.id}.json").write_text("{}", encoding="utf-8")
    newer = lake.write_snapshot(_bars({"AAA": [1, 2, 3, 4]}))  # nyare: bygger på current
    resumable = find_resumable(lake, reports)
    assert resumable is not None
    assert resumable.id == newer.id


def test_find_resumable_hoppar_over_kontrollerade_och_aldre_dagar(tmp_path: Path) -> None:
    lake = DataLake(tmp_path / "lake")
    reports = tmp_path / "reports"
    reports.mkdir()
    older_days = lake.write_snapshot(_bars({"AAA": [1, 2], "BBB": [1, 2]}))  # till 3 nov
    current = lake.write_snapshot(_bars({"AAA": [1, 2, 3], "BBB": [1, 2, 3]}), base=older_days.id)
    lake.approve(current.id)
    (reports / f"{current.id}.json").write_text("{}", encoding="utf-8")
    assert find_resumable(lake, reports) is None  # äldre sista dag ska inte ersätta

    red = lake.write_snapshot(_bars({"AAA": [9]}))
    (reports / f"{red.id}.json").write_text("{}", encoding="utf-8")  # redan kontrollerad (röd)
    (reports / f"{older_days.id}.json").write_text("{}", encoding="utf-8")
    assert find_resumable(lake, reports) is None


# --- Kommandoraden: lägesrader, avbrott och evaluate (#32) ---


def test_cli_sync_visar_lagesrader(cli_env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["data", "sync"]) == 0
    out = capsys.readouterr().out
    assert "tiingo AAA    ok (10 dagar) [1/3]" in out
    assert "yahoo  CCC    0 avvikelser [3/3]" in out
    assert "Kvalitetskontroller för" in out


def test_cli_ctrl_c_ger_tydligt_besked(cli_env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    interrupt_yahoo_after(cli_env, 1)
    assert main(["data", "sync"]) == 130
    err = capsys.readouterr().err
    assert "Det som redan hämtats finns kvar" in err
    assert len(cli_env.lake.snapshots()) == 1


def test_cli_evaluate_godkanner_utan_tiingo(
    cli_env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    interrupt_yahoo_after(cli_env, 1)
    main(["data", "sync"])
    pending = cli_env.lake.snapshots()[0].id
    cli_env.yahoo_history = Env.yahoo_history.__get__(cli_env)  # type: ignore[method-assign]
    cli_env.fake.requests.clear()
    capsys.readouterr()

    assert main(["data", "evaluate", "--snapshot", pending]) == 0
    out = capsys.readouterr().out
    assert f"{pending} är GODKÄND (CURRENT)" in out
    assert cli_env.fake.requests == []  # inga Tiingo-anrop
    assert cli_env.lake.current() == pending


def test_cli_evaluate_vagrar_ersatta_med_mindre_data(
    cli_env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    small = cli_env.lake.write_snapshot(_bars({"AAA": [100.0, 101.0, 102.0]}))
    main(["data", "sync"])  # återupptar small och godkänner sedan en version med alla tre
    capsys.readouterr()
    assert main(["data", "evaluate", "--snapshot", small.id]) == 1
    assert "Vägrar" in capsys.readouterr().err
    # Med --force godkänns den (gult: BBB och CCC saknas helt).
    assert main(["data", "evaluate", "--snapshot", small.id, "--force", "--no-control"]) == 0
    assert cli_env.lake.current() == small.id
