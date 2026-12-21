import fcntl
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant_terminal.cli import main
from quant_terminal.data import lake as lake_module
from quant_terminal.data.adjust import cumulative_adjustment, event_factors, split_adjustment
from quant_terminal.data.lake import DataLake, LakeError, new_snapshot_id
from quant_terminal.data.models import DailyBar

FIXTURE = Path(__file__).parent / "fixtures" / "tiingo" / "syntetisk_split_utdelning.json"

# Handräknat facit för den syntetiska tickern (4:1-split 5 nov, utdelning 0,50 per 3 nov):
#   2 nov: 402 * (1 - 0,5/402) / 4 = 100,375
#   3-4 nov: råpris / 4,  5-6 nov: oförändrat
EXPECTED_ADJ_CLOSE = [100.375, 101.0, 102.0, 103.0, 104.5]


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
            vendor_adj_close=r["adjClose"],
        )
        for r in rows
    ]


def bar(day: date, close: float, *, div: float = 0.0, split: float = 1.0) -> DailyBar:
    return DailyBar(day, close, close, close, close, 1000.0, div, split)


@pytest.fixture
def lake(tmp_path: Path) -> DataLake:
    return DataLake(tmp_path / "lake")


@pytest.fixture
def approved(lake: DataLake) -> str:
    info = lake.write_snapshot({"TEST": fixture_bars()})
    lake.approve(info.id)
    return info.id


# --- Justering ---


def test_justerade_priser_stammer_mot_handrakning_och_kallans_facit(
    lake: DataLake, approved: str
) -> None:
    df = lake.prices(["TEST"])
    assert df["adj_close"].tolist() == pytest.approx(EXPECTED_ADJ_CLOSE)
    assert df["adj_close"].tolist() == pytest.approx(df["vendor_adj_close"].tolist())
    assert df["close"].tolist() == [402.0, 404.0, 408.0, 103.0, 104.5]  # råpriser orörda


def test_ojusterat_ger_bara_rapriser(lake: DataLake, approved: str) -> None:
    df = lake.prices(["TEST"], adjusted=False)
    assert "adj_close" not in df.columns
    assert df["close"].iloc[0] == 402.0


def test_alla_prisfalt_och_volym_justeras(lake: DataLake, approved: str) -> None:
    first = lake.prices(["TEST"]).iloc[0]
    factor = 100.375 / 402.0
    assert first["adj_open"] == pytest.approx(400.0 * factor)
    assert first["adj_high"] == pytest.approx(404.0 * factor)
    assert first["adj_low"] == pytest.approx(398.0 * factor)
    assert first["adj_volume"] == pytest.approx(1_000_000 * 4)  # bara splitjusterad


def test_handelser_efter_slutdatum_paverkar_justeringen(lake: DataLake, approved: str) -> None:
    df = lake.prices(["TEST"], end=date(2026, 11, 4))
    assert df["day"].tolist() == [date(2026, 11, d) for d in (2, 3, 4)]
    assert df["adj_close"].tolist() == pytest.approx(EXPECTED_ADJ_CLOSE[:3])


def test_split_och_utdelning_samma_dag() -> None:
    close = np.array([100.0, 52.0])
    div = np.array([0.0, 1.0])  # 1,0 per ny aktie
    split = np.array([1.0, 2.0])
    factors = event_factors(close, div, split)
    # Föregående stängning i nya aktier: 100/2 = 50, alltså 2 % utdelning.
    assert factors.tolist() == pytest.approx([1.0, 0.5 * (1 - 1.0 / 50.0)])
    assert cumulative_adjustment(factors).tolist() == pytest.approx([0.49, 1.0])


def test_justeringsfunktioner_utan_handelser() -> None:
    ones = np.ones(4)
    assert (
        cumulative_adjustment(event_factors(np.array([1.0, 2, 3, 4]), np.zeros(4), ones)).tolist()
        == [1.0] * 4
    )
    assert split_adjustment(np.array([1.0, 3.0, 1.0, 2.0])).tolist() == [6.0, 2.0, 2.0, 1.0]


def test_tickers_justeras_var_for_sig(lake: DataLake) -> None:
    other = [bar(date(2026, 11, 2), 50.0), bar(date(2026, 11, 3), 51.0)]
    info = lake.write_snapshot({"TEST": fixture_bars(), "ANNAN": other})
    lake.approve(info.id)
    df = lake.prices(["ANNAN"])
    assert df["adj_close"].tolist() == [50.0, 51.0]


# --- Ögonblicksbilder och reproducerbarhet ---


def test_ny_sjo_ar_tom(lake: DataLake) -> None:
    assert lake.current() is None
    assert lake.snapshots() == []
    assert lake.latest_day_by_ticker() == {}
    with pytest.raises(LakeError, match="ingen godkänd ögonblicksbild"):
        lake.prices()


def test_skrivning_godkanns_inte_automatiskt(lake: DataLake) -> None:
    info = lake.write_snapshot({"TEST": fixture_bars()})
    assert lake.current() is None
    assert (info.rows, info.tickers, info.parent) == (5, ("TEST",), None)
    assert (info.first_day, info.last_day) == ("2026-11-02", "2026-11-06")
    lake.approve(info.id)
    assert lake.current() == info.id


def test_samma_snapshot_ger_alltid_samma_data(lake: DataLake, approved: str) -> None:
    before = lake.prices(snapshot=approved)
    new = lake.write_snapshot({"TEST": [bar(date(2026, 11, 9), 106.0, split=2.0)]})
    lake.approve(new.id)

    after = lake.prices(snapshot=approved)
    pd.testing.assert_frame_equal(before, after)
    lake.verify(approved)  # filen är byte för byte oförändrad

    latest = lake.prices()
    assert latest["day"].iloc[-1] == date(2026, 11, 9)
    assert latest["adj_close"].iloc[0] == pytest.approx(100.375 / 2)  # ny split slår igenom


def test_inkrementell_skrivning_bygger_pa_foregaende(lake: DataLake, approved: str) -> None:
    info = lake.write_snapshot(
        {"TEST": [bar(date(2026, 11, 9), 105.0)], "NY": [bar(date(2026, 11, 9), 10.0)]}
    )
    assert info.parent == approved
    assert info.rows == 7
    assert info.tickers == ("NY", "TEST")


def test_omhamtning_ersatter_samma_dag(lake: DataLake, approved: str) -> None:
    info = lake.write_snapshot({"TEST": [bar(date(2026, 11, 6), 999.0)]})
    lake.approve(info.id)
    df = lake.prices(["TEST"], adjusted=False)
    assert len(df) == 5
    assert df["close"].iloc[-1] == 999.0


def test_misslyckad_skrivning_lamnar_foregaende_orord(
    lake: DataLake, approved: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    before_files = sorted(p.name for p in lake.dir.iterdir())

    def crash(*_: object, **__: object) -> None:
        raise OSError("disken är full")

    monkeypatch.setattr(lake_module.pq, "write_table", crash)
    with pytest.raises(OSError, match="disken är full"):
        lake.write_snapshot({"TEST": [bar(date(2026, 11, 9), 105.0)]})
    monkeypatch.undo()

    assert lake.current() == approved
    assert [s.id for s in lake.snapshots()] == [approved]
    assert sorted(p.name for p in lake.dir.iterdir()) == before_files  # inga .tmp-rester
    lake.verify(approved)


def test_ogiltig_data_skrivs_aldrig(lake: DataLake, approved: str) -> None:
    dup = [bar(date(2026, 11, 9), 1.0), bar(date(2026, 11, 9), 2.0)]
    with pytest.raises(LakeError, match="flera gånger"):
        lake.write_snapshot({"TEST": dup})
    with pytest.raises(LakeError, match="ogiltiga värden"):
        lake.write_snapshot({"TEST": [bar(date(2026, 11, 9), -1.0)]})
    assert [s.id for s in lake.snapshots()] == [approved]


def test_andrad_fil_upptacks(lake: DataLake) -> None:
    info = lake.write_snapshot({"TEST": fixture_bars()})
    path = lake.dir / f"snapshot={info.id}" / "prices.parquet"
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(LakeError, match="kontrollsumma"):
        lake.approve(info.id)
    assert lake.current() is None


def test_tva_samtidiga_skrivningar_nekas(lake: DataLake) -> None:
    with (lake.dir / ".lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(LakeError, match="en annan process skriver redan"):
            lake.write_snapshot({"TEST": fixture_bars()})


def test_okand_snapshot(lake: DataLake, approved: str) -> None:
    with pytest.raises(LakeError, match="finns inte"):
        lake.prices(snapshot="20990101T000000Z-ffffff")
    with pytest.raises(LakeError, match="finns inte"):
        lake.approve("finns-inte")


# --- Läsning ---


def test_filter_pa_ticker_och_start(lake: DataLake) -> None:
    info = lake.write_snapshot({"TEST": fixture_bars(), "ANNAN": [bar(date(2026, 11, 2), 5.0)]})
    lake.approve(info.id)
    df = lake.prices(["TEST"], start=date(2026, 11, 5))
    assert set(df["ticker"]) == {"TEST"}
    assert df["day"].tolist() == [date(2026, 11, 5), date(2026, 11, 6)]


def test_senaste_dag_per_ticker(lake: DataLake) -> None:
    info = lake.write_snapshot({"TEST": fixture_bars(), "ANNAN": [bar(date(2026, 11, 3), 5.0)]})
    lake.approve(info.id)
    assert lake.latest_day_by_ticker() == {"TEST": date(2026, 11, 6), "ANNAN": date(2026, 11, 3)}


def test_snapshot_id_ar_sorterbart() -> None:
    a = new_snapshot_id(pd.Timestamp("2026-12-21T10:00:00Z").to_pydatetime())
    b = new_snapshot_id(pd.Timestamp("2026-12-21T10:00:01Z").to_pydatetime())
    assert a < b
    assert a.startswith("20261221T100000Z-")


def test_skrivning_utan_nya_rader_ger_identisk_data(lake: DataLake, approved: str) -> None:
    info = lake.write_snapshot({})
    assert (info.parent, info.rows) == (approved, 5)
    pd.testing.assert_frame_equal(lake.prices(snapshot=approved), lake.prices(snapshot=info.id))


def test_katalog_utan_manifest_ignoreras(lake: DataLake, approved: str) -> None:
    (lake.dir / "snapshot=20260101T000000Z-halv").mkdir()
    assert [s.id for s in lake.snapshots()] == [approved]


# --- Kommandoraden ---


@pytest.fixture
def cli_lake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> DataLake:
    monkeypatch.setenv("POSTGRES_USER", "qt")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pw")  # pragma: allowlist secret
    monkeypatch.setenv("POSTGRES_DB", "qt")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return DataLake(tmp_path / "lake")


def test_cli_snapshots_tom(cli_lake: DataLake, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["data", "snapshots"]) == 0
    assert "Datasjön är tom" in capsys.readouterr().out


def test_cli_snapshots_markerar_godkand(
    cli_lake: DataLake, capsys: pytest.CaptureFixture[str]
) -> None:
    first = cli_lake.write_snapshot({"TEST": fixture_bars()}, note="första")
    cli_lake.approve(first.id)
    second = cli_lake.write_snapshot({"TEST": [bar(date(2026, 11, 9), 105.0)]})
    assert main(["data", "snapshots"]) == 0
    out = capsys.readouterr().out
    assert f"* {first.id}" in out
    assert f"  {second.id}" in out
    assert "5 rader" in out
    assert "första" in out


def test_lasning_ger_exakt_schemats_kolumner(lake: DataLake, approved: str) -> None:
    """Katalognamnet snapshot=<id> får inte bli en extra kolumn (Hive-partitionering)."""
    raw = lake.prices(adjusted=False)
    assert list(raw.columns) == [f.name for f in lake_module.SCHEMA]


def test_versioner_ordnas_efter_skapandetid_aven_inom_samma_sekund(lake: DataLake) -> None:
    ids = [lake.write_snapshot({"TEST": [bar(date(2026, 11, d), 1.0)]}).id for d in (2, 3, 4, 5)]
    assert [s.id for s in lake.snapshots()] == ids
