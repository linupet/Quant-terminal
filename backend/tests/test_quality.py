import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.data.quality import (
    Check,
    QualityConfig,
    Severity,
    Status,
    evaluate_and_approve,
    nyse_sessions,
    run_checks,
)
from quant_terminal.data.yahoo import ControlReport, Deviation, DeviationKind

REPO = Path(__file__).resolve().parents[2]
START = date(2026, 11, 2)  # måndag


def weekdays(start: date, end: date) -> list[date]:
    """Förenklad kalender för testerna: alla vardagar."""
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def series(
    closes: list[float], *, ticker: str = "TEST", start: date = START, **cols: list[float]
) -> list[dict[str, object]]:
    days = weekdays(start, start + timedelta(days=len(closes) * 2))[: len(closes)]
    rows = []
    for i, (d, c) in enumerate(zip(days, closes, strict=True)):
        row: dict[str, object] = {
            "ticker": ticker,
            "day": d,
            "open": c,
            "high": c * 1.01,
            "low": c * 0.99,
            "close": c,
            "volume": 1000.0,
            "div_cash": 0.0,
            "split_factor": 1.0,
            "adj_close": c,
        }
        for k, v in cols.items():
            row[k] = v[i]
        rows.append(row)
    return rows


def frame(*parts: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame([r for p in parts for r in p])


CONFIG = QualityConfig(gap_check_from=date(2000, 1, 1))


def check(df: pd.DataFrame, **kwargs: object):  # type: ignore[no-untyped-def]
    return run_checks("snap", df, config=kwargs.pop("config", CONFIG), sessions=weekdays, **kwargs)  # type: ignore[arg-type]


def checks_of(report) -> set[tuple[Check, Severity, str]]:  # type: ignore[no-untyped-def]
    return {(f.check, f.severity, f.ticker) for f in report.findings}


# --- Ren data ---


def test_ren_data_ar_gron() -> None:
    report = check(frame(series([100, 101, 102, 101, 103])))
    assert report.findings == []
    assert report.status is Status.GREEN
    assert (report.rows, report.tickers) == (5, 1)


# --- Varje kontroll med syntetiskt fel ---


def test_saknade_handelsdagar() -> None:
    rows = series([100, 101, 102, 103, 104])
    del rows[2]
    report = check(frame(rows))
    (f,) = report.findings
    assert (f.check, f.severity, f.count) == (Check.MISSING_DAYS, Severity.WARNING, 1)
    assert f.days == ("2026-11-04",)
    assert report.status is Status.YELLOW


def test_luckor_fore_gap_check_from_ignoreras() -> None:
    rows = series([100, 101, 102, 103, 104])
    del rows[1]
    config = QualityConfig(gap_check_from=date(2026, 11, 5))
    assert check(frame(rows), config=config).findings == []


def test_extrem_dagsavkastning() -> None:
    report = check(frame(series([100, 101, 160, 158, 159])))
    assert checks_of(report) == {(Check.EXTREME_RETURN, Severity.WARNING, "TEST")}
    assert report.findings[0].days == ("2026-11-04",)


def test_negativt_eller_noll_pris_ar_rott() -> None:
    rows = series([100, 101, 102])
    rows[1]["close"] = 0.0
    rows[1]["adj_close"] = 0.0
    report = check(frame(rows))
    assert (Check.BAD_PRICE, Severity.ERROR, "TEST") in checks_of(report)
    assert report.status is Status.RED


def test_split_som_saknas_i_faktorerna_ar_rod() -> None:
    # Råpriset faller 4:1 men splitfaktorn är 1: justeringen skulle bli fel.
    report = check(frame(series([400, 404, 101, 102])))
    assert (Check.MISSING_SPLIT, Severity.ERROR, "TEST") in checks_of(report)
    assert report.status is Status.RED
    finding = next(f for f in report.findings if f.check is Check.MISSING_SPLIT)
    assert finding.days == ("2026-11-04",)


def test_omvand_split_upptacks_ocksa() -> None:
    assert (Check.MISSING_SPLIT, Severity.ERROR, "TEST") in checks_of(
        check(frame(series([10, 10.2, 102, 101])))
    )


def test_split_med_faktor_i_datan_ar_ok() -> None:
    rows = series([400, 404, 101, 102], split_factor=[1, 1, 4, 1], adj_close=[100, 101, 101, 102])
    assert check(frame(rows)).findings == []


def test_inkonsekvent_ohlc() -> None:
    rows = series([100, 101, 102])
    rows[1]["high"] = 90.0
    assert checks_of(check(frame(rows))) == {(Check.OHLC, Severity.WARNING, "TEST")}


def test_ticker_som_slutar_fore_ovriga() -> None:
    report = check(frame(series([100, 101, 102, 103]), series([50, 51], ticker="GAMMAL")))
    assert checks_of(report) == {(Check.STALE, Severity.WARNING, "GAMMAL")}


def test_ticker_i_universumet_utan_data() -> None:
    report = check(frame(series([100, 101])), universe_tickers=["TEST", "SAKNAS"])
    assert checks_of(report) == {(Check.MISSING_TICKER, Severity.WARNING, "SAKNAS")}


def test_avvikelse_mot_kontrollkallan() -> None:
    control = ControlReport(
        deviations=[
            Deviation("TEST", date(2026, 11, 3), DeviationKind.DIFFERENT, 101.0, 105.0),
            Deviation("TEST", date(2026, 11, 4), DeviationKind.MISSING_IN_YAHOO, 102.0),
        ]
    )
    report = check(frame(series([100, 101, 102])), control=control)
    (f,) = report.findings
    assert (f.check, f.severity, f.days) == (
        Check.CONTROL_DEVIATION,
        Severity.WARNING,
        ("2026-11-03",),
    )


def test_manga_saknade_dagar_sammanfattas() -> None:
    rows = series([100.0 + i for i in range(30)])
    rows = [r for i, r in enumerate(rows) if i in (0, 29)]
    (f,) = check(frame(rows)).findings
    assert f.count == 28
    assert len(f.days) == 5


# --- Kvitteringar ---


def test_kvitterad_handelse_flaggas_inte() -> None:
    config = QualityConfig(
        gap_check_from=date(2000, 1, 1),
        acknowledged=(
            {
                "ticker": "TEST",
                "day": date(2026, 11, 4),
                "check": "möjlig split saknas",
                "reason": "Verkligt kursras, kontrollerat mot pressmeddelande.",
            },
        ),  # type: ignore[arg-type]
    )
    assert check(frame(series([400, 404, 101, 102])), config=config).status is not Status.RED


def test_kvittering_kraver_motivering() -> None:
    with pytest.raises(ValueError, match="reason"):
        QualityConfig.model_validate(
            {
                "acknowledged": [
                    {
                        "ticker": "X",
                        "day": "2026-01-01",
                        "check": "möjlig split saknas",
                        "reason": "",
                    }
                ]
            }
        )


def test_repots_kvalitetskonfiguration_laddas() -> None:
    config = QualityConfig.load(REPO / "config" / "quality.toml")
    assert config.max_daily_return == 0.40
    assert config.gap_check_from == date(2000, 1, 1)


def test_ogiltig_konfiguration(tmp_path: Path) -> None:
    path = tmp_path / "quality.toml"
    path.write_text("okant = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="ogiltig kvalitetskonfiguration"):
        QualityConfig.load(path)


# --- NYSE-kalendern ---


def test_nyse_kalendern_hoppar_over_helgdagar() -> None:
    sessions = nyse_sessions(date(2026, 11, 23), date(2026, 11, 30))
    assert date(2026, 11, 26) not in sessions  # Thanksgiving
    assert sessions == [date(2026, 11, d) for d in (23, 24, 25, 27, 30)]


def test_thanksgiving_ger_ingen_falsk_lucka() -> None:
    days = [date(2026, 11, d) for d in (23, 24, 25, 27, 30)]
    rows = series([100, 101, 102, 103, 104])
    for r, d in zip(rows, days, strict=True):
        r["day"] = d
    assert run_checks("snap", frame(rows), config=CONFIG).findings == []


# --- Rapport ---


def test_rapporten_som_text_och_json() -> None:
    report = check(frame(series([400, 404, 101, 102]), series([100, 101, 102, 103], ticker="B")))
    text = report.format()
    assert text.startswith("Kvalitet för snap: RÖD")
    assert "röd  TEST   möjlig split saknas" in text
    data = json.loads(report.to_json())
    assert data["status"] == "röd"
    assert data["findings"][0]["check"] == "möjlig split saknas"


def test_tom_data() -> None:
    assert check(frame()).status is Status.GREEN


# --- Godkännande ---


def bars(closes: list[float]) -> list[DailyBar]:
    days = weekdays(START, START + timedelta(days=30))
    return [
        DailyBar(d, c, c * 1.01, c * 0.99, c, 1000.0) for d, c in zip(days, closes, strict=False)
    ]


def test_gron_version_godkanns_och_rapporten_sparas(tmp_path: Path) -> None:
    lake = DataLake(tmp_path / "lake")
    info = lake.write_snapshot({"TEST": bars([100, 101, 102])})
    report = evaluate_and_approve(
        lake, info.id, tmp_path / "rapporter", config=CONFIG, sessions=weekdays
    )
    assert report.status is Status.GREEN
    assert lake.current() == info.id
    saved = json.loads((tmp_path / "rapporter" / f"{info.id}.json").read_text(encoding="utf-8"))
    assert saved["status"] == "grön"


def test_gul_version_godkanns(tmp_path: Path) -> None:
    lake = DataLake(tmp_path / "lake")
    info = lake.write_snapshot({"TEST": bars([100, 101, 160])})
    report = evaluate_and_approve(lake, info.id, tmp_path, config=CONFIG, sessions=weekdays)
    assert report.status is Status.YELLOW
    assert lake.current() == info.id


def test_rod_version_blir_inte_godkand(tmp_path: Path) -> None:
    lake = DataLake(tmp_path / "lake")
    good = lake.write_snapshot({"TEST": bars([400, 404])})
    evaluate_and_approve(lake, good.id, tmp_path, config=CONFIG, sessions=weekdays)
    assert lake.current() == good.id

    bad = lake.write_snapshot({"TEST": bars([400, 404, 101])})  # split utan faktor
    report = evaluate_and_approve(lake, bad.id, tmp_path, config=CONFIG, sessions=weekdays)
    assert report.status is Status.RED
    assert lake.current() == good.id  # föregående godkända gäller fortfarande
    assert (tmp_path / f"{bad.id}.json").is_file()  # rapporten sparas ändå


def test_nyse_kalenderns_granser() -> None:
    assert nyse_sessions(date(2026, 12, 25), date(2026, 12, 25)) == []  # juldagen
    assert nyse_sessions(date(1950, 1, 1), date(1962, 1, 3))[0] == date(1962, 1, 2)
    assert nyse_sessions(date(2026, 12, 2), date(2026, 12, 1)) == []


# --- Kommandoraden ---


def test_cli_quality(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from quant_terminal.cli import main  # noqa: PLC0415

    monkeypatch.setenv("POSTGRES_USER", "qt")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pw")  # pragma: allowlist secret
    monkeypatch.setenv("POSTGRES_DB", "qt")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.chdir(REPO / "backend")

    assert main(["data", "quality"]) == 1
    assert "ingen godkänd version" in capsys.readouterr().out

    lake = DataLake(tmp_path / "lake")
    info = lake.write_snapshot({"NVDA": bars([400, 404, 101])})
    assert main(["data", "quality", "--snapshot", info.id]) == 0
    out = capsys.readouterr().out
    assert f"Kvalitet för {info.id}: RÖD" in out
    assert "möjlig split saknas" in out
    assert "ticker saknas helt" in out  # övriga 36 i universumet
    assert lake.current() is None  # kommandot godkänner aldrig
