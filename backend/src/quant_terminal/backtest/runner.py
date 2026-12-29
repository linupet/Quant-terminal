"""Kör en backtest från en specifikation och spara den i körregistret.

En körning bestäms helt av sin specifikation: strategi, parametrar, universum,
ögonblicksbild, period, motorinställningar och referens. Registret sparar dessutom
git-commit och hash av strategins och motorns kod, så att det syns om koden har ändrats
sedan körningen gjordes. `reproduce` kör om en körning och jämför resultatet byte för byte.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from quant_terminal.backtest import data as data_module
from quant_terminal.backtest import engine as engine_module
from quant_terminal.backtest import metrics as metrics_module
from quant_terminal.backtest import nautilus_engine
from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.engine import (
    BacktestError,
    BacktestResult,
    Costs,
    EngineConfig,
    run_backtest,
)
from quant_terminal.backtest.metrics import Metrics, benchmark_returns, compute_metrics
from quant_terminal.backtest.strategy import ParamValue, Strategy, get_strategy

ARTIFACTS = ("returns.parquet", "weights.parquet", "trades.parquet")
VECTORIZED = "vectorized"
ENGINES = (VECTORIZED, nautilus_engine.ENGINE_NAME)


@dataclass(frozen=True)
class RunSpec:
    """Allt som bestämmer en körning."""

    strategy: str
    params: dict[str, ParamValue] = field(default_factory=dict)
    universe: str = "us_semiconductors"
    snapshot: str | None = None  # None: senaste godkända
    start: date | None = None
    end: date | None = None
    config: EngineConfig = field(default_factory=EngineConfig)
    benchmark: str | None = "SMH"
    # Uppvärmning: signalerna får använda data före `start`, handeln börjar vid `start`.
    # False bara för körningar gjorda före #51, där datan klipptes vid `start`.
    warmup: bool = True
    # Körningen får använda den avskilda testperioden (#71). Registreras som en titt.
    holdout: bool = False
    # Motorn: "vectorized" (standard) eller "nautilus" (#73), med startkapital i USD.
    engine: str = VECTORIZED
    capital: float | None = None

    def resolved(self, strategy: Strategy, snapshot: str) -> RunSpec:
        """Med parametrarna lösta (standardvärden ifyllda) och en bestämd ögonblicksbild."""
        params = strategy.resolve_params(self.params)
        config = self.config
        if strategy.allow_short and not config.allow_short:
            config = EngineConfig(
                delay_days=config.delay_days,
                costs=config.costs,
                max_gross=config.max_gross,
                allow_short=True,
            )
        return RunSpec(
            strategy=self.strategy,
            params=params,
            universe=self.universe,
            snapshot=snapshot,
            start=self.start,
            end=self.end,
            config=config,
            benchmark=self.benchmark,
            warmup=self.warmup,
            holdout=self.holdout,
            engine=self.engine,
            capital=self.capital,
        )

    @property
    def trading_start(self) -> date | None:
        """Startdagen som motorn ska få (None när datan redan är klippt vid start)."""
        return self.start if self.warmup else None


@dataclass
class RunOutcome:
    """Resultatet av en körning."""

    run_id: str
    spec: RunSpec
    result: BacktestResult
    metrics: Metrics
    artifacts_dir: Path | None
    artifacts_sha256: str | None
    warnings: tuple[str, ...] = ()


# --- Identitet och spårbarhet ---


def new_run_id(now: datetime | None = None) -> str:
    """Sorterbart id, samma form som ögonblicksbilder: 20261226T193500Z-3f9a1c."""
    now = now or datetime.now(UTC)
    return f"{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"


def params_hash(strategy: str, params: dict[str, ParamValue]) -> str:
    """Stabil hash av strategi och lösta parametrar."""
    canonical = json.dumps({"strategy": strategy, "params": params}, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _source_hash(*modules: object) -> str:
    h = hashlib.sha256()
    for module in modules:
        h.update(inspect.getsource(module).encode())  # type: ignore[arg-type]
    return h.hexdigest()


def code_hash(strategy: Strategy) -> str:
    """Hash av källkoden i modulen där strategin är definierad."""
    return _source_hash(sys.modules[type(strategy).__module__])


def engine_hash(engine: str = VECTORIZED) -> str:
    """Hash av marknadsdata, motor och nyckeltal. För NautilusTrader även adaptern och versionen."""
    if engine == VECTORIZED:
        return _source_hash(data_module, engine_module, metrics_module)
    if engine == nautilus_engine.ENGINE_NAME:
        h = hashlib.sha256(_source_hash(data_module, metrics_module).encode())
        h.update(nautilus_engine.engine_hash().encode())
        return h.hexdigest()
    msg = f"okänd motor {engine!r} (välj {', '.join(ENGINES)})"
    raise BacktestError(msg)


def detect_git_commit(configured: str | None = None) -> str | None:
    """Git-commit från inställningen (Docker) eller från git lokalt."""
    if configured:
        return configured
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def config_to_dict(config: EngineConfig) -> dict[str, Any]:
    return {
        "delay_days": config.delay_days,
        "commission_bps": config.costs.commission_bps,
        "slippage_bps": config.costs.slippage_bps,
        "max_gross": config.max_gross,
        "allow_short": config.allow_short,
    }


def config_from_dict(d: dict[str, Any]) -> EngineConfig:
    return EngineConfig(
        delay_days=int(d["delay_days"]),
        costs=Costs(float(d["commission_bps"]), float(d["slippage_bps"])),
        max_gross=float(d["max_gross"]),
        allow_short=bool(d["allow_short"]),
    )


# --- Körning ---


def execute(spec: RunSpec, data: MarketData) -> tuple[RunSpec, BacktestResult, Metrics]:
    """Kör strategin på given marknadsdata. Sparar ingenting."""
    strategy = get_strategy(spec.strategy)
    resolved = spec.resolved(strategy, data.snapshot)
    weights = strategy.weights(data, resolved.params)
    if resolved.engine == nautilus_engine.ENGINE_NAME:
        result = nautilus_engine.run_nautilus(
            data,
            weights,
            resolved.config,
            start=resolved.trading_start,
            capital=resolved.capital or nautilus_engine.DEFAULT_CAPITAL,
        )
    elif resolved.engine == VECTORIZED:
        result = run_backtest(data, weights, resolved.config, start=resolved.trading_start)
    else:
        msg = f"okänd motor {resolved.engine!r} (välj {', '.join(ENGINES)})"
        raise BacktestError(msg)
    bench = None
    if resolved.benchmark and resolved.benchmark in data.close.columns:
        bench = benchmark_returns(data, resolved.benchmark, result.returns.index)
    return resolved, result, compute_metrics(result, bench)


def write_artifacts(result: BacktestResult, directory: Path) -> str:
    """Skriver kapitalkurva, vikter och affärer som Parquet. Returnerar en samlad SHA-256."""
    directory.mkdir(parents=True, exist_ok=True)
    frames = {
        "returns.parquet": pd.DataFrame(
            {
                "returns": result.returns,
                "gross_returns": result.gross_returns,
                "equity": result.equity,
                "turnover": result.turnover,
                "costs": result.costs,
            }
        ).rename_axis("day"),
        "weights.parquet": result.weights.rename_axis("day"),
        "trades.parquet": result.trades,
    }
    for name, frame in frames.items():
        table = pa.Table.from_pandas(frame, preserve_index=name != "trades.parquet")
        pq.write_table(table, directory / name, compression="zstd")
    return artifacts_sha256(directory)


def artifacts_sha256(directory: Path) -> str:
    """Samlad hash av resultatfilerna, i fast ordning."""
    h = hashlib.sha256()
    for name in ARTIFACTS:
        h.update(name.encode())
        h.update((directory / name).read_bytes())
    return h.hexdigest()


def read_artifacts(directory: Path) -> dict[str, pd.DataFrame]:
    """Läser resultatfilerna för en körning."""
    return {name.removesuffix(".parquet"): pd.read_parquet(directory / name) for name in ARTIFACTS}


@dataclass(frozen=True)
class ReproduceReport:
    """Jämförelse mellan en sparad körning och en omkörning."""

    run_id: str
    identical: bool
    original_sha256: str | None
    new_sha256: str
    code_changed: bool
    engine_changed: bool
    differing_files: tuple[str, ...]

    def format(self) -> str:
        if self.identical:
            text = f"{self.run_id}: omkörningen är identisk byte för byte ({self.new_sha256[:12]})"
        else:
            files = ", ".join(self.differing_files) or "okänt"
            text = f"{self.run_id}: omkörningen SKILJER SIG ({files})"
        notes = []
        if self.code_changed:
            notes.append("strategins kod har ändrats sedan körningen")
        if self.engine_changed:
            notes.append("motorns kod har ändrats sedan körningen")
        return text + "".join(f"\n  Obs: {n}" for n in notes)


def compare_artifacts(original: Path, new: Path) -> tuple[str, ...]:
    """Filer som skiljer sig mellan två resultatmappar."""
    return tuple(
        name
        for name in ARTIFACTS
        if not (original / name).exists()
        or (original / name).read_bytes() != (new / name).read_bytes()
    )


def reproduce_into(spec: RunSpec, data: MarketData) -> tuple[Path, str]:
    """Kör om i en tillfällig mapp. Anroparen ansvarar för att ta bort mappen."""
    _, result, _ = execute(spec, data)
    tmp = Path(tempfile.mkdtemp(prefix="qt-reproduce-"))
    return tmp, write_artifacts(result, tmp)
