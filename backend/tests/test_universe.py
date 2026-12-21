from pathlib import Path

import pytest

from quant_terminal.cli import main
from quant_terminal.universe import (
    UniverseError,
    find_universe_dir,
    list_universes,
    load_universe,
)

REPO_UNIVERSES = Path(__file__).resolve().parents[2] / "config" / "universes"

VALID = """
name = "test"
description = "Testuniversum"
currency = "USD"
calendar = "XNYS"

[[sources]]
etf = "SMH"
provider = "VanEck"
url = "https://example.com/smh"
as_of = 2026-01-02

[[members]]
ticker = "NVDA"
name = "NVIDIA"
in_etfs = ["SMH"]

[[members]]
ticker = "BRK.B"
name = "Berkshire klass B"
in_etfs = ["SMH"]

[[benchmarks]]
ticker = "SPY"
name = "S&P 500"
role = "marknad"
"""


def write(directory: Path, name: str, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.toml"
    path.write_text(text, encoding="utf-8")
    return path


# --- Repots riktiga universum ---


def test_halvledaruniversumet_laddas_och_valideras() -> None:
    u = load_universe("us_semiconductors", REPO_UNIVERSES)
    assert len(u.members) == 33
    assert [b.ticker for b in u.benchmarks] == ["SMH", "SOXX", "SPY", "QQQ"]
    assert len(set(u.all_tickers)) == len(u.all_tickers) == 37
    assert {"NVDA", "TSM", "ASML", "SNPS", "NVMI"} <= set(u.tickers)
    assert {s.etf for s in u.sources} == {"SMH", "SOXX"}


def test_alla_universum_i_repot_ar_giltiga() -> None:
    names = list_universes(REPO_UNIVERSES)
    assert names
    for name in names:
        load_universe(name, REPO_UNIVERSES)


def test_hittar_katalogen_uppat_fran_en_underkatalog(tmp_path: Path) -> None:
    (tmp_path / "config" / "universes").mkdir(parents=True)
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert find_universe_dir(deep) == (tmp_path / "config" / "universes").resolve()


def test_saknad_katalog_ger_tydligt_fel(tmp_path: Path) -> None:
    with pytest.raises(UniverseError, match="hittar ingen katalog"):
        find_universe_dir(tmp_path)


# --- Giltig fil ---


def test_giltig_fil(tmp_path: Path) -> None:
    write(tmp_path, "test", VALID)
    u = load_universe("test", tmp_path)
    assert u.tickers == ("NVDA", "BRK.B")
    assert u.all_tickers == ("NVDA", "BRK.B", "SPY")


# --- Ogiltiga filer: tydliga fel ---


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (('ticker = "NVDA"', 'ticker = "nvda"'), "members[1].ticker: ogiltig ticker 'nvda'"),
        (('ticker = "BRK.B"', 'ticker = "NVDA"'), "förekommer mer än en gång: NVDA"),
        (('ticker = "SPY"', 'ticker = "NVDA"'), "förekommer mer än en gång: NVDA"),
        (('in_etfs = ["SMH"]', 'in_etfs = ["SOXX"]'), "källor som saknas i [[sources]]: SOXX"),
        (('in_etfs = ["SMH"]', "in_etfs = []"), "members[1].in_etfs"),
        (('role = "marknad"', 'role = "index"'), "benchmarks[1].role"),
        (("as_of = 2026-01-02", "as_of = 2999-01-01"), "i framtiden"),
        (('currency = "USD"', 'currency = "SEK"'), "currency"),
        (('url = "https://example.com/smh"', 'url = "http://example.com"'), "sources[1].url"),
        (('calendar = "XNYS"', 'calendar = "XNYS"\nokant_falt = 1'), "okant_falt"),
    ],
)
def test_ogiltiga_falt_ger_tydliga_fel(
    tmp_path: Path, change: tuple[str, str], expected: str
) -> None:
    old, new = change
    assert old in VALID
    write(tmp_path, "test", VALID.replace(old, new, 1))
    with pytest.raises(UniverseError) as exc:
        load_universe("test", tmp_path)
    message = str(exc.value)
    assert "test.toml" in message
    assert expected in message


def test_utan_bolag(tmp_path: Path) -> None:
    text = VALID.split("[[members]]", maxsplit=1)[0]
    write(tmp_path, "test", text)
    with pytest.raises(UniverseError, match="members"):
        load_universe("test", tmp_path)


def test_namnet_maste_matcha_filnamnet(tmp_path: Path) -> None:
    write(tmp_path, "annat", VALID)
    with pytest.raises(UniverseError, match="samma som filnamnet"):
        load_universe("annat", tmp_path)


def test_trasig_toml(tmp_path: Path) -> None:
    write(tmp_path, "test", 'name = "test"\n[[members]\n')
    with pytest.raises(UniverseError, match="ogiltig TOML"):
        load_universe("test", tmp_path)


def test_okant_universum_listar_tillgangliga(tmp_path: Path) -> None:
    write(tmp_path, "test", VALID)
    with pytest.raises(UniverseError, match="Tillgängliga: test"):
        load_universe("finns_inte", tmp_path)


# --- Kommandoraden ---


def test_cli_list_och_show(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(REPO_UNIVERSES.parent.parent / "backend")
    assert main(["universe", "list"]) == 0
    assert "us_semiconductors" in capsys.readouterr().out

    assert main(["universe", "show", "us_semiconductors"]) == 0
    out = capsys.readouterr().out
    assert "33 bolag" in out
    assert "4 referenser" in out
    assert "NVDA" in out


def test_cli_fel_ger_felkod_och_meddelande(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(REPO_UNIVERSES.parent.parent)
    assert main(["universe", "show", "finns_inte"]) == 1
    assert "finns inte" in capsys.readouterr().err
