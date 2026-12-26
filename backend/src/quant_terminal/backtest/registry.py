"""Körregistret: körningar i databasen och resultatfiler under `data/runs/<id>/`."""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from quant_terminal.backtest.data import MarketData
from quant_terminal.backtest.runner import (
    ReproduceReport,
    RunOutcome,
    RunSpec,
    code_hash,
    compare_artifacts,
    config_from_dict,
    config_to_dict,
    detect_git_commit,
    engine_hash,
    execute,
    new_run_id,
    params_hash,
    read_artifacts,
    reproduce_into,
    write_artifacts,
)
from quant_terminal.backtest.strategy import ParamValue, get_strategy
from quant_terminal.data.lake import DataLake
from quant_terminal.db.models import Run, StrategyTrial
from quant_terminal.universe import load_universe

STATUS_RUNNING, STATUS_DONE, STATUS_FAILED = "running", "done", "failed"


class RegistryError(LookupError):
    """En körning finns inte, eller saknar sina resultatfiler."""


def load_data(spec: RunSpec, lake: DataLake, universe_dir: Path | None = None) -> MarketData:
    """Marknadsdata för en specifikation."""
    universe = load_universe(spec.universe, universe_dir)
    return MarketData.from_lake(
        lake, universe, snapshot=spec.snapshot, start=spec.start, end=spec.end
    )


def spec_from_run(run: Run) -> RunSpec:
    """Specifikationen som en sparad körning gjordes med."""
    return RunSpec(
        strategy=run.strategy,
        params=dict(run.params),
        universe=run.universe,
        snapshot=run.snapshot,
        start=run.start,
        end=run.end,
        config=config_from_dict(run.engine_config),
        benchmark=run.benchmark,
    )


@dataclass
class RunRegistry:
    """Sparar och läser körningar."""

    engine: Engine
    runs_dir: Path
    git_commit: str | None = None

    def artifacts_dir(self, run_id: str) -> Path:
        return self.runs_dir / run_id

    # --- Körning ---

    def run(self, spec: RunSpec, data: MarketData, *, sweep_id: str | None = None) -> RunOutcome:
        """Kör, sparar resultatfiler och registrerar körningen. Fel registreras som failed."""
        strategy = get_strategy(spec.strategy)
        run_id = new_run_id()
        resolved = spec.resolved(strategy, data.snapshot)
        record = Run(
            id=run_id,
            created_at=datetime.now(UTC),
            status=STATUS_RUNNING,
            strategy=spec.strategy,
            params=resolved.params,
            params_hash=params_hash(spec.strategy, resolved.params),
            universe=spec.universe,
            snapshot=data.snapshot,
            start=spec.start,
            end=spec.end,
            engine_config=config_to_dict(resolved.config),
            benchmark=spec.benchmark,
            git_commit=detect_git_commit(self.git_commit),
            code_hash=code_hash(strategy),
            engine_hash=engine_hash(),
            warnings=list(data.warnings),
            sweep_id=sweep_id,
        )
        with Session(self.engine) as session, session.begin():
            session.add(record)
        directory = self.artifacts_dir(run_id)
        try:
            resolved, result, metrics = execute(resolved, data)
            digest = write_artifacts(result, directory)
        except Exception as exc:
            shutil.rmtree(directory, ignore_errors=True)
            self._finish(run_id, status=STATUS_FAILED, error=f"{type(exc).__name__}: {exc}")
            raise
        self._finish(run_id, status=STATUS_DONE, metrics=metrics.to_dict(), digest=digest)
        self.record_trials(spec.strategy, [resolved.params], source=run_id)
        return RunOutcome(run_id, resolved, result, metrics, directory, digest)

    def _finish(
        self,
        run_id: str,
        *,
        status: str,
        error: str | None = None,
        metrics: dict[str, object] | None = None,
        digest: str | None = None,
    ) -> None:
        with Session(self.engine) as session, session.begin():
            run = session.get_one(Run, run_id)
            run.status = status
            run.finished_at = datetime.now(UTC)
            run.error = error
            run.metrics = metrics
            run.artifacts_sha256 = digest

    # --- Varianter (för deflated Sharpe i Fas 4) ---

    def record_trials(
        self, strategy: str, variants: Iterable[dict[str, ParamValue]], *, source: str
    ) -> int:
        """Registrerar testade varianter. Returnerar antalet nya."""
        by_hash = {params_hash(strategy, p): p for p in variants}
        if not by_hash:
            return 0
        now = datetime.now(UTC)
        with Session(self.engine) as session, session.begin():
            existing = set(
                session.scalars(
                    select(StrategyTrial.params_hash).where(StrategyTrial.strategy == strategy)
                )
            )
            new = [
                StrategyTrial(
                    strategy=strategy, params_hash=h, params=p, first_seen=now, source=source
                )
                for h, p in by_hash.items()
                if h not in existing
            ]
            session.add_all(new)
        return len(new)

    def variants_tested(self, strategy: str) -> int:
        """Antal olika parameteruppsättningar som har testats för strategin."""
        with Session(self.engine) as session:
            stmt = select(func.count()).where(StrategyTrial.strategy == strategy)
            return int(session.scalar(stmt) or 0)

    # --- Läsning ---

    def get(self, run_id: str) -> Run:
        with Session(self.engine, expire_on_commit=False) as session:
            run = session.get(Run, run_id)
        if run is None:
            msg = f"körningen {run_id} finns inte"
            raise RegistryError(msg)
        return run

    def list_runs(
        self, *, strategy: str | None = None, limit: int = 50, include_sweeps: bool = False
    ) -> list[Run]:
        stmt = select(Run).order_by(Run.created_at.desc(), Run.id.desc()).limit(limit)
        if strategy:
            stmt = stmt.where(Run.strategy == strategy)
        if not include_sweeps:
            stmt = stmt.where(Run.sweep_id.is_(None))
        with Session(self.engine, expire_on_commit=False) as session:
            return list(session.scalars(stmt))

    def artifacts(self, run_id: str) -> dict[str, pd.DataFrame]:
        """Resultatfilerna som DataFrames (returns, weights, trades)."""
        directory = self.artifacts_dir(run_id)
        if not directory.is_dir():
            msg = f"körningen {run_id} saknar resultatfiler"
            raise RegistryError(msg)
        return read_artifacts(directory)

    # --- Återskapning ---

    def reproduce(self, run_id: str, data: MarketData) -> ReproduceReport:
        """Kör om en körning och jämför med de sparade filerna byte för byte."""
        run = self.get(run_id)
        if run.status != STATUS_DONE:
            msg = f"körningen {run_id} har status {run.status} och kan inte jämföras"
            raise RegistryError(msg)
        if data.snapshot != run.snapshot:
            msg = (
                f"fel ögonblicksbild: körningen gjordes på {run.snapshot}, datan är {data.snapshot}"
            )
            raise RegistryError(msg)
        tmp, digest = reproduce_into(spec_from_run(run), data)
        try:
            differing = compare_artifacts(self.artifacts_dir(run_id), tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        strategy = get_strategy(run.strategy)
        return ReproduceReport(
            run_id=run_id,
            identical=not differing and digest == run.artifacts_sha256,
            original_sha256=run.artifacts_sha256,
            new_sha256=digest,
            code_changed=code_hash(strategy) != run.code_hash,
            engine_changed=engine_hash() != run.engine_hash,
            differing_files=differing,
        )
