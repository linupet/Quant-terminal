import json
from datetime import date, timedelta
from pathlib import Path

import httpx2 as httpx
import pandas as pd
import pytest

import quant_terminal.cli as cli_module
from quant_terminal.cli import main
from quant_terminal.data import yahoo
from quant_terminal.data.models import DailyBar
from quant_terminal.data.yahoo import (
    INFO,
    DeviationKind,
    YahooControl,
    YahooRow,
    compare_closes,
    rows_from_dataframe,
    split_adjusted_closes,
    yahoo_symbol,
    yfinance_history,
)
from quant_terminal.net import BudgetGuard, Sources, load_sources

REPO = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "tiingo" / "syntetisk_split_utdelning.json"


def tiingo_bars() -> list[DailyBar]:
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


def yahoo_rows(closes: dict[date, float]) -> list[YahooRow]:
    return [YahooRow(day=d, close=c, dividends=0.0, splits=1.0) for d, c in closes.items()]


# Yahoos splitjusterade Close för den syntetiska tickern (4:1 2026-11-05).
YAHOO_TEST = {
    date(2026, 11, 2): 100.5,
    date(2026, 11, 3): 101.0,
    date(2026, 11, 4): 102.0,
    date(2026, 11, 5): 103.0,
    date(2026, 11, 6): 104.5,
}


@pytest.fixture
def sources() -> Sources:
    return load_sources(REPO / "config" / "sources.toml")


@pytest.fixture
def budget(tmp_path: Path) -> BudgetGuard:
    return BudgetGuard(tmp_path / "budget.sqlite")


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.now += s


# --- Kontrakt ---


def test_adaptern_deklarerar_kalla_och_villkor() -> None:
    assert INFO.source == "yahoo"
    assert "gratis" in INFO.cost
    assert "personligt bruk" in INFO.terms


# --- Splitjustering och jämförelse ---


def test_split_justerade_tiingo_kurser_matchar_yahoos_bas() -> None:
    adjusted = split_adjusted_closes(tiingo_bars())
    assert adjusted == YAHOO_TEST  # 402/4 = 100,5 osv.


def test_samma_kurser_ger_inga_avvikelser() -> None:
    assert compare_closes("TEST", tiingo_bars(), yahoo_rows(YAHOO_TEST)) == []


def test_ojusterad_jamforelse_hade_gett_falska_avvikelser() -> None:
    """Bevis för att splitjusteringen behövs: råpris 402 mot Yahoos 100,5."""
    raw = [DailyBar(b.day, b.open, b.high, b.low, b.close, b.volume) for b in tiingo_bars()]
    assert len(compare_closes("TEST", raw, yahoo_rows(YAHOO_TEST))) == 3


def test_avvikelse_over_toleransen_rapporteras_med_bada_varden() -> None:
    closes = dict(YAHOO_TEST)
    closes[date(2026, 11, 4)] = 104.0  # +1,96 %
    closes[date(2026, 11, 6)] = 104.6  # +0,10 %, inom 0,5 %
    (dev,) = compare_closes("TEST", tiingo_bars(), yahoo_rows(closes))
    assert (dev.ticker, dev.day, dev.kind) == ("TEST", date(2026, 11, 4), DeviationKind.DIFFERENT)
    assert (dev.tiingo, dev.yahoo) == (102.0, 104.0)
    assert dev.diff_pct == pytest.approx(1.9608, abs=1e-3)


def test_tolerans_ar_konfigurerbar() -> None:
    closes = dict(YAHOO_TEST)
    closes[date(2026, 11, 6)] = 104.6
    assert compare_closes("TEST", tiingo_bars(), yahoo_rows(closes), tolerance=0.0001)


def test_saknade_dagar_rapporteras_at_bada_hall() -> None:
    closes = dict(YAHOO_TEST)
    del closes[date(2026, 11, 3)]
    bars = [b for b in tiingo_bars() if b.day != date(2026, 11, 4)]
    kinds = {(d.day, d.kind) for d in compare_closes("TEST", bars, yahoo_rows(closes))}
    assert kinds == {
        (date(2026, 11, 3), DeviationKind.MISSING_IN_YAHOO),
        (date(2026, 11, 4), DeviationKind.MISSING_IN_TIINGO),
    }


def test_yahoos_pagaende_dag_efter_tiingos_sista_dag_ignoreras() -> None:
    closes = dict(YAHOO_TEST)
    closes[date(2026, 11, 9)] = 200.0  # dagens ofärdiga rad hos Yahoo
    assert compare_closes("TEST", tiingo_bars(), yahoo_rows(closes)) == []


def test_tiingo_dagar_utanfor_yahoos_period_jamfors_inte() -> None:
    closes = {d: c for d, c in YAHOO_TEST.items() if d >= date(2026, 11, 4)}
    assert compare_closes("TEST", tiingo_bars(), yahoo_rows(closes)) == []


def test_tom_data_ger_inga_avvikelser() -> None:
    assert compare_closes("TEST", [], yahoo_rows(YAHOO_TEST)) == []
    assert compare_closes("TEST", tiingo_bars(), []) == []


# --- yfinance-gränssnittet ---


def test_rows_from_dataframe() -> None:
    idx = pd.DatetimeIndex(["2026-11-04", "2026-11-05", "2026-11-06"], tz="America/New_York")
    df = pd.DataFrame(
        {
            "Close": [102.0, float("nan"), 104.5],
            "Dividends": [0.0, 0.0, 0.25],
            "Stock Splits": [0.0, 4.0, 0.0],
        },
        index=idx,
    )
    rows = rows_from_dataframe(df)
    assert [r["day"] for r in rows] == [date(2026, 11, 4), date(2026, 11, 6)]
    assert rows[0]["splits"] == 1.0  # 0 betyder ingen split hos Yahoo
    assert rows[1]["dividends"] == 0.25


def test_yfinance_history_anropas_med_ratt_parametrar(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, object] = {}

    class FakeTicker:
        def __init__(self, symbol: str) -> None:
            calls["symbol"] = symbol

        def history(self, **kwargs: object) -> pd.DataFrame:
            calls.update(kwargs)
            return pd.DataFrame(
                {"Close": [1.0]}, index=pd.DatetimeIndex(["2026-11-02"], tz="America/New_York")
            )

    monkeypatch.setattr(yahoo.yf, "Ticker", FakeTicker)
    rows = yfinance_history("BRK.B", date(2026, 11, 1), date(2026, 11, 6))
    assert calls["symbol"] == "BRK-B"
    assert (calls["start"], calls["end"]) == ("2026-11-01", "2026-11-07")  # end exklusivt
    assert calls["auto_adjust"] is False
    assert calls["actions"] is True
    assert rows == [YahooRow(day=date(2026, 11, 2), close=1.0, dividends=0.0, splits=1.0)]


def test_yahoo_symbol() -> None:
    assert yahoo_symbol("BRK.B") == "BRK-B"


# --- Kontrollen: fel hos Yahoo stoppar aldrig ---


def test_fel_hos_yahoo_rapporteras_men_stoppar_inte(sources: Sources, budget: BudgetGuard) -> None:
    def history(ticker: str, start: date, end: date) -> list[YahooRow]:
        if ticker == "TRASIG":
            raise RuntimeError("YFRateLimitError: Too Many Requests")
        if ticker == "TOM":
            return []
        return yahoo_rows(YAHOO_TEST)

    clock = Clock()
    control = YahooControl(sources, budget, history_fn=history, sleep=clock.sleep, monotonic=clock)
    bars = tiingo_bars()
    report = control.check_many({"TRASIG": bars, "TOM": bars, "TEST": bars, "UTAN": []})
    assert report.checked == ["TEST"]
    assert set(report.unavailable) == {"TRASIG", "TOM"}
    assert "Too Many Requests" in report.unavailable["TRASIG"]
    assert report.deviations == []


def test_strypning_minst_en_sekund_mellan_anrop(sources: Sources, budget: BudgetGuard) -> None:
    clock = Clock()
    control = YahooControl(
        sources,
        budget,
        history_fn=lambda *_: yahoo_rows(YAHOO_TEST),
        sleep=clock.sleep,
        monotonic=clock,
    )
    control.check_many({"A": tiingo_bars(), "B": tiingo_bars(), "C": tiingo_bars()})
    assert clock.sleeps == [1.0, 1.0]
    assert budget.usage(sources.get("yahoo")).hour_used == 3


def test_budgeten_stoppar_kontrollen_utan_att_kasta(sources: Sources, budget: BudgetGuard) -> None:
    yahoo_source = sources.get("yahoo")
    for _ in range(yahoo_source.hour_budget - 1):
        budget.reserve(yahoo_source)
    control = YahooControl(
        sources, budget, history_fn=lambda *_: yahoo_rows(YAHOO_TEST), sleep=lambda _: None
    )
    report = control.check_many({"A": tiingo_bars(), "B": tiingo_bars()})
    assert report.checked == ["A"]
    assert "budgeten för yahoo är slut" in report.stopped_reason


def test_fonstret_raknas_fran_tiingos_sista_dag(sources: Sources, budget: BudgetGuard) -> None:
    seen: list[tuple[date, date]] = []

    def history(ticker: str, start: date, end: date) -> list[YahooRow]:
        seen.append((start, end))
        return yahoo_rows(YAHOO_TEST)

    YahooControl(sources, budget, history_fn=history, sleep=lambda _: None).check_many(
        {"TEST": tiingo_bars()}, window_days=10
    )
    assert seen == [(date(2026, 11, 6) - timedelta(days=10), date(2026, 11, 6))]


def test_rapporten_visar_ticker_datum_varden_och_skillnad(
    sources: Sources, budget: BudgetGuard
) -> None:
    closes = dict(YAHOO_TEST)
    closes[date(2026, 11, 4)] = 104.0
    del closes[date(2026, 11, 3)]
    control = YahooControl(
        sources, budget, history_fn=lambda *_: yahoo_rows(closes), sleep=lambda _: None
    )
    text = control.check_many({"TEST": tiingo_bars()}).format()
    assert "1 tickers och 5 dagar jämförda, 2 avvikelser (tolerans 0.5%)" in text
    assert "TEST   2026-11-04  avvikelse" in text
    assert "102.0000" in text
    assert "104.0000" in text
    assert "+1.96 %" in text
    assert "2026-11-03  saknas hos yahoo" in text


# --- Kommandoraden ---


@pytest.fixture
def cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[date, float]:
    """Kör `qt data compare` mot låtsas-Tiingo och låtsas-Yahoo. Returnerar Yahoos kurser."""
    monkeypatch.setenv("POSTGRES_USER", "qt")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pw")  # pragma: allowlist secret
    monkeypatch.setenv("POSTGRES_DB", "qt")
    monkeypatch.setenv("TIINGO_API_KEY", "testnyckel")  # pragma: allowlist secret
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.chdir(REPO / "backend")
    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    real_client = cli_module.SafeHttpClient
    monkeypatch.setattr(
        cli_module,
        "SafeHttpClient",
        lambda *a, **k: real_client(  # type: ignore[arg-type]
            *a, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body)), **k
        ),
    )
    closes = dict(YAHOO_TEST)
    real_control = cli_module.YahooControl
    monkeypatch.setattr(
        cli_module,
        "YahooControl",
        lambda *a, **k: real_control(  # type: ignore[arg-type]
            *a, history_fn=lambda *_: yahoo_rows(closes), sleep=lambda _: None, **k
        ),
    )
    return closes


def test_cli_compare_utan_avvikelser(
    cli_env: dict[date, float], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["data", "compare", "--ticker", "TEST"]) == 0
    out = capsys.readouterr().out
    assert "1 tickers och 5 dagar jämförda, 0 avvikelser" in out
    assert "alla 5 dagar stämmer mellan Tiingo och Yahoo" in out


def test_cli_compare_med_avvikelse(
    cli_env: dict[date, float], capsys: pytest.CaptureFixture[str]
) -> None:
    cli_env[date(2026, 11, 4)] = 110.0
    assert main(["data", "compare", "--ticker", "TEST", "--tolerance", "1"]) == 0
    out = capsys.readouterr().out
    assert "1 avvikelser (tolerans 1.0%)" in out
    assert "2026-11-04  avvikelse" in out
    assert "stämmer" not in out


# --- Bugg #27: jämförelsen ska bara gälla perioden båda källorna täcker ---


def test_dagar_fore_tiingos_forsta_dag_ar_inte_saknade() -> None:
    """Återskapar #27: Tiingo hämtat från 4 nov, Yahoo från 2 nov."""
    bars = [b for b in tiingo_bars() if b.day >= date(2026, 11, 4)]
    assert compare_closes("TEST", bars, yahoo_rows(YAHOO_TEST)) == []


def test_luckor_inne_i_gemensamma_perioden_rapporteras_fortfarande() -> None:
    # 2 nov (före perioden) och 4 nov (inne i perioden) saknas. Spliten 5 nov behålls.
    bars = [b for b in tiingo_bars() if b.day not in (date(2026, 11, 2), date(2026, 11, 4))]
    devs = compare_closes("TEST", bars, yahoo_rows(YAHOO_TEST))
    assert [(d.day, d.kind) for d in devs] == [(date(2026, 11, 4), DeviationKind.MISSING_IN_TIINGO)]


def test_rapporten_visar_antal_jamforda_dagar(sources: Sources, budget: BudgetGuard) -> None:
    bars = [b for b in tiingo_bars() if b.day >= date(2026, 11, 4)]
    control = YahooControl(
        sources, budget, history_fn=lambda *_: yahoo_rows(YAHOO_TEST), sleep=lambda _: None
    )
    report = control.check_many({"TEST": bars})
    assert report.compared_days == 3
    assert "3 dagar jämförda" in report.format()
