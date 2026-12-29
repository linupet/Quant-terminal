"""Körregistret. Körs mot Postgres när QT_TEST_DATABASE_URL är satt (CI), annars SQLite."""

import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

from quant_terminal.backtest import runner
from quant_terminal.backtest.engine import BacktestError, Costs, EngineConfig
from quant_terminal.backtest.registry import RegistryError, RunRegistry, load_data, spec_from_run
from quant_terminal.backtest.runner import RunSpec, params_hash
from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.db.models import Base
from quant_terminal.db.session import (
    alembic_config,
    current_revision,
    head_revision,
    make_engine,
    sqlalchemy_url,
    upgrade,
)

PG_URL = os.environ.get("QT_TEST_DATABASE_URL")

UNIVERSE = """
name = "testuniv"
description = "Test"
currency = "USD"
calendar = "XNYS"

[[sources]]
etf = "SMH"
provider = "test"
url = "https://example.com"
as_of = 2026-01-01
"""
MEMBERS = ["AAA", "BBB", "CCC", "DDD"]


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    """Tom databas, migrerad till senaste versionen."""
    url = PG_URL or f"sqlite:///{tmp_path / 'register.sqlite'}"
    if PG_URL:
        command.downgrade(alembic_config(url), "base")  # rensa efter tidigare test
    upgrade(url)
    return url


@pytest.fixture
def engine(db_url: str) -> Iterator[Engine]:
    e = make_engine(db_url)
    yield e
    e.dispose()


@pytest.fixture
def universe_dir(tmp_path: Path) -> Path:
    d = tmp_path / "universes"
    d.mkdir()
    text = UNIVERSE
    for t in MEMBERS:
        text += f'\n[[members]]\nticker = "{t}"\nname = "{t}"\nin_etfs = ["SMH"]\n'
    text += '\n[[benchmarks]]\nticker = "SMH"\nname = "SMH"\nrole = "bransch"\n'
    (d / "testuniv.toml").write_text(text, encoding="utf-8")
    return d


@pytest.fixture
def lake(tmp_path: Path) -> DataLake:
    rng = np.random.default_rng(7)
    days = pd.bdate_range("2024-01-02", periods=320)
    bars = {}
    for t in [*MEMBERS, "SMH"]:
        closes = 50 * np.cumprod(1 + rng.normal(0.0005, 0.02, len(days)))
        bars[t] = [
            DailyBar(d.date(), c, c * 1.01, c * 0.99, c, 1e6)
            for d, c in zip(days, closes, strict=True)
        ]
    lake = DataLake(tmp_path / "lake")
    info = lake.write_snapshot(bars)
    lake.approve(info.id)
    return lake


@pytest.fixture
def registry(engine: Engine, tmp_path: Path) -> RunRegistry:
    return RunRegistry(engine, tmp_path / "runs", git_commit="abc123")


SPEC = RunSpec(
    strategy="momentum",
    params={"lookback": 60, "skip": 5, "top_n": 2},
    universe="testuniv",
)


def test_postgres_anvands_nar_det_kravs() -> None:
    if os.environ.get("QT_REQUIRE_POSTGRES") == "1":
        assert PG_URL, "CI ska köra registertesterna mot Postgres"
        assert PG_URL.startswith("postgresql")


# --- Migreringar ---


def test_migreringar_upp_och_ner(db_url: str, engine: Engine) -> None:
    assert current_revision(engine) == head_revision()
    assert {"runs", "strategy_trials"} <= set(inspect(engine).get_table_names())
    command.downgrade(alembic_config(db_url), "base")
    assert "runs" not in inspect(engine).get_table_names()
    upgrade(db_url)
    assert current_revision(engine) == head_revision()


def test_migreringarna_stammer_med_modellerna(engine: Engine) -> None:
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_drivrutin_valjs_for_postgres() -> None:
    assert sqlalchemy_url("postgresql://u:p@h:5432/d") == "postgresql+psycopg://u:p@h:5432/d"
    assert sqlalchemy_url("sqlite:///x") == "sqlite:///x"


def test_procent_i_losenord_tal_alembic() -> None:
    url = "postgresql://u:p%40ss@h/d"  # pragma: allowlist secret
    expected = "postgresql+psycopg://u:p%40ss@h/d"  # pragma: allowlist secret
    assert alembic_config(url).get_main_option("sqlalchemy.url") == expected


# --- Körning och registrering ---


def test_korning_registreras(registry: RunRegistry, lake: DataLake, universe_dir: Path) -> None:
    data = load_data(SPEC, lake, universe_dir)
    outcome = registry.run(SPEC, data)
    run = registry.get(outcome.run_id)
    assert run.status == "done"
    assert run.finished_at is not None
    assert run.created_at.tzinfo is not None
    assert run.strategy == "momentum"
    assert run.params == {"lookback": 60, "skip": 5, "top_n": 2}
    assert run.snapshot == lake.current()
    assert run.engine_config == {
        "delay_days": 1,
        "commission_bps": 1.0,
        "slippage_bps": 5.0,
        "max_gross": 1.0,
        "allow_short": False,
    }
    assert run.git_commit == "abc123"
    assert len(run.code_hash) == 64
    assert len(run.engine_hash) == 64
    assert run.metrics is not None
    assert run.metrics["benchmark"] == "SMH"
    assert run.metrics["days"] == len(outcome.result.returns)
    assert any("Överlevnadsbias" in w for w in run.warnings)
    files = sorted(p.name for p in registry.artifacts_dir(outcome.run_id).iterdir())
    assert files == ["returns.parquet", "trades.parquet", "weights.parquet"]
    art = registry.artifacts(outcome.run_id)
    saved_equity = art["returns"]["equity"]
    assert saved_equity.tolist() == outcome.result.equity.tolist()
    assert list(saved_equity.index.date) == list(outcome.result.equity.index.date)
    assert list(art["weights"].columns) == [*MEMBERS, "SMH"]


def test_standardparametrar_sparas_losta(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    spec = replace(SPEC, params={"lookback": 60, "skip": 5})
    run = registry.get(registry.run(spec, load_data(spec, lake, universe_dir)).run_id)
    assert run.params["top_n"] == 5  # standardvärdet sparas, så körningen går att återskapa


def test_misslyckad_korning_registreras(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    spec = replace(SPEC, config=EngineConfig(max_gross=0.3))  # två bolag à 50 % är för mycket
    data = load_data(spec, lake, universe_dir)
    with pytest.raises(BacktestError):
        registry.run(spec, data)
    [run] = registry.list_runs()
    assert run.status == "failed"
    assert run.error is not None
    assert "max_gross" in run.error
    assert not registry.artifacts_dir(run.id).exists()
    with pytest.raises(RegistryError, match="status failed"):
        registry.reproduce(run.id, data)


def test_lista_och_filtrera(registry: RunRegistry, lake: DataLake, universe_dir: Path) -> None:
    data = load_data(SPEC, lake, universe_dir)
    first = registry.run(SPEC, data).run_id
    second = registry.run(
        replace(SPEC, strategy="relativ_styrka", params={"mode": "absolut", "sma_days": 20}), data
    ).run_id
    assert [r.id for r in registry.list_runs()] == [second, first]
    assert [r.id for r in registry.list_runs(strategy="momentum")] == [first]
    assert len(registry.list_runs(limit=1)) == 1


def test_okand_korning(registry: RunRegistry) -> None:
    with pytest.raises(RegistryError, match="finns inte"):
        registry.get("finnsinte")
    with pytest.raises(RegistryError, match="saknar resultatfiler"):
        registry.artifacts("finnsinte")


# --- Varianter ---


def test_varianter_raknas_en_gang(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    data = load_data(SPEC, lake, universe_dir)
    registry.run(SPEC, data)
    registry.run(SPEC, data)  # samma variant igen
    assert registry.variants_tested("momentum") == 1
    registry.run(replace(SPEC, params={**SPEC.params, "top_n": 3}), data)
    assert registry.variants_tested("momentum") == 2
    new = registry.record_trials(
        "momentum",
        [{"lookback": 60, "skip": 5, "top_n": 3}, {"lookback": 90, "skip": 5, "top_n": 3}],
        source="svep-1",
    )
    assert new == 1
    assert registry.variants_tested("momentum") == 3
    assert registry.variants_tested("parhandel") == 0


def test_parametrarnas_hash_ar_stabil() -> None:
    a = params_hash("momentum", {"top_n": 2, "lookback": 60})
    assert a == params_hash("momentum", {"lookback": 60, "top_n": 2})
    assert a != params_hash("momentum", {"lookback": 61, "top_n": 2})
    assert a != params_hash("parhandel", {"lookback": 60, "top_n": 2})


# --- Återskapning byte för byte ---


def test_korning_aterskapas_byte_for_byte(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    spec = replace(SPEC, start=date(2024, 3, 1), config=EngineConfig(costs=Costs(2.0, 7.5)))
    outcome = registry.run(spec, load_data(spec, lake, universe_dir))
    # Ladda om datan från registrets uppgifter, som en senare session skulle göra.
    saved = spec_from_run(registry.get(outcome.run_id))
    assert saved.start == date(2024, 3, 1)
    assert saved.config.costs == Costs(2.0, 7.5)
    report = registry.reproduce(outcome.run_id, load_data(saved, lake, universe_dir))
    assert report.identical, report.format()
    assert report.new_sha256 == outcome.artifacts_sha256
    assert not report.code_changed
    assert not report.engine_changed
    assert "identisk byte för byte" in report.format()


def test_andrad_resultatfil_upptacks(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    data = load_data(SPEC, lake, universe_dir)
    outcome = registry.run(SPEC, data)
    path = registry.artifacts_dir(outcome.run_id) / "weights.parquet"
    path.write_bytes(path.read_bytes() + b"x")
    report = registry.reproduce(outcome.run_id, data)
    assert not report.identical
    assert report.differing_files == ("weights.parquet",)
    assert "SKILJER SIG" in report.format()


def test_andrad_kod_flaggas(
    registry: RunRegistry, lake: DataLake, universe_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = load_data(SPEC, lake, universe_dir)
    outcome = registry.run(SPEC, data)
    monkeypatch.setattr(
        "quant_terminal.backtest.registry.engine_hash", lambda _engine="vectorized": "annan"
    )
    report = registry.reproduce(outcome.run_id, data)
    assert report.engine_changed
    assert "motorns kod har ändrats" in report.format()


def test_fel_ogonblicksbild_vid_aterskapning(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    data = load_data(SPEC, lake, universe_dir)
    outcome = registry.run(SPEC, data)
    other = replace(data, snapshot="annan")
    with pytest.raises(RegistryError, match="fel ögonblicksbild"):
        registry.reproduce(outcome.run_id, other)


def test_blankande_strategi_far_allow_short(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    spec = RunSpec(
        strategy="parhandel",
        params={"a": "AAA", "b": "BBB", "window": 20, "entry_z": 1.0},
        universe="testuniv",
    )
    run = registry.get(registry.run(spec, load_data(spec, lake, universe_dir)).run_id)
    assert run.engine_config["allow_short"] is True


def test_git_commit_lokalt(monkeypatch: pytest.MonkeyPatch) -> None:
    assert runner.detect_git_commit("fast") == "fast"
    commit = runner.detect_git_commit(None)
    assert commit is None or len(commit) == 40


# --- Uppvärmning (#51) ---


def test_ny_korning_far_uppvarmning(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    spec = replace(SPEC, start=date(2024, 6, 3))
    data = load_data(spec, lake, universe_dir)
    assert data.days[0] == pd.Timestamp("2024-01-02")  # all historik läses
    outcome = registry.run(spec, data)
    run = registry.get(outcome.run_id)
    assert run.warmup is True
    assert outcome.result.equity.index[0] == pd.Timestamp("2024-06-03")
    report = registry.reproduce(outcome.run_id, load_data(spec_from_run(run), lake, universe_dir))
    assert report.identical, report.format()


def test_aldre_korning_utan_uppvarmning_aterskapas_som_den_gjordes(
    registry: RunRegistry, lake: DataLake, universe_dir: Path
) -> None:
    spec = replace(SPEC, start=date(2024, 6, 3), warmup=False)
    data = load_data(spec, lake, universe_dir)
    assert data.days[0] == pd.Timestamp("2024-06-03")  # klippt vid start, som före #51
    outcome = registry.run(spec, data)
    run = registry.get(outcome.run_id)
    assert run.warmup is False
    assert outcome.result.equity.index[0] > pd.Timestamp("2024-08-01")  # väntar på historik
    saved = spec_from_run(run)
    assert saved.warmup is False
    report = registry.reproduce(outcome.run_id, load_data(saved, lake, universe_dir))
    assert report.identical, report.format()


def test_migrering_0003_markerar_befintliga_rader(tmp_path: Path) -> None:
    url = PG_URL or f"sqlite:///{tmp_path / 'm.sqlite'}"
    cfg = alembic_config(url)
    if PG_URL:
        command.downgrade(cfg, "base")
    command.upgrade(cfg, "0002")
    engine = make_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into runs (id, created_at, status, strategy, params, params_hash, "
                    "universe, snapshot, engine_config, code_hash, engine_hash, warnings) values "
                    "('gammal', '2026-12-26 00:00:00+00:00', 'done', 'momentum', '{}', 'h', "
                    "'u', 's', '{}', 'c', 'e', '[]')"
                )
            )
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            warmup = conn.execute(text("select warmup from runs where id = 'gammal'")).scalar()
        assert warmup in (False, 0)  # SQLite lagrar booleska värden som 0 och 1
        command.downgrade(cfg, "0002")
        assert "warmup" not in {c["name"] for c in inspect(engine).get_columns("runs")}
        command.upgrade(cfg, "head")
    finally:
        engine.dispose()
