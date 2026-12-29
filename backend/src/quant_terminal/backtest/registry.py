"""Körregistret: körningar i databasen och resultatfiler under `data/runs/<id>/`."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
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
from quant_terminal.backtest.sweep import SweepResult, overfitting_warning
from quant_terminal.backtest.validation import repeated_look_warning
from quant_terminal.backtest.walkforward import WalkForwardResult
from quant_terminal.data.lake import DataLake
from quant_terminal.db.models import HoldoutLook, Run, StrategyTrial, Sweep, WalkForward
from quant_terminal.universe import load_universe

STATUS_RUNNING, STATUS_DONE, STATUS_FAILED = "running", "done", "failed"


class RegistryError(LookupError):
    """En körning finns inte, eller saknar sina resultatfiler."""


def _num(value: object) -> float | None:
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def load_data(spec: RunSpec, lake: DataLake, universe_dir: Path | None = None) -> MarketData:
    """Marknadsdata för en specifikation."""
    universe = load_universe(spec.universe, universe_dir)
    # Med uppvärmning läses all historik fram till `end`, så att signalerna kan använda
    # data före `start`. Äldre körningar (warmup=False) läses som de gjordes.
    first = None if spec.warmup else spec.start
    return MarketData.from_lake(lake, universe, snapshot=spec.snapshot, start=first, end=spec.end)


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
        warmup=run.warmup,
        holdout=run.holdout,
        engine=run.engine,
        capital=run.capital,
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

    def run(
        self,
        spec: RunSpec,
        data: MarketData,
        *,
        sweep_id: str | None = None,
        holdout_start: date | None = None,
    ) -> RunOutcome:
        """Kör, sparar resultatfiler och registrerar körningen. Fel registreras som failed.

        En körning på testperioden (`spec.holdout`) registreras som en titt, med
        testperiodens start `holdout_start`, och får en varning efter mer än en titt.
        """
        strategy = get_strategy(spec.strategy)
        run_id = new_run_id()
        resolved = spec.resolved(strategy, data.snapshot)
        warnings = list(data.warnings)
        if spec.holdout:
            looks = len(self.holdout_looks(spec.strategy)) + 1
            warning = repeated_look_warning(spec.strategy, looks, holdout_start)
            if warning:
                warnings.append(warning)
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
            warmup=spec.warmup,
            holdout=spec.holdout,
            engine=resolved.engine,
            capital=resolved.capital,
            git_commit=detect_git_commit(self.git_commit),
            code_hash=code_hash(strategy),
            engine_hash=engine_hash(resolved.engine),
            warnings=warnings,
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
        if spec.holdout:
            self._record_look(
                HoldoutLook(
                    created_at=datetime.now(UTC),
                    strategy=spec.strategy,
                    params=resolved.params,
                    params_hash=params_hash(spec.strategy, resolved.params),
                    code_hash=code_hash(strategy),
                    holdout_start=holdout_start,
                    run_id=run_id,
                    snapshot=data.snapshot,
                )
            )
        return RunOutcome(run_id, resolved, result, metrics, directory, digest, tuple(warnings))

    def save_engine_check(self, run_id: str, check: dict[str, object]) -> None:
        """Sparar den senaste jämförelsen mellan motorerna med körningen (#74)."""
        with Session(self.engine) as session, session.begin():
            run = session.get_one(Run, run_id)
            run.engine_check = check

    # --- Testperioden (#71) ---

    def _record_look(self, look: HoldoutLook) -> None:
        with Session(self.engine) as session, session.begin():
            session.add(look)

    def holdout_looks(self, strategy: str | None = None) -> list[HoldoutLook]:
        """Tittar på testperioden, äldst först, för en strategi eller alla."""
        stmt = select(HoldoutLook).order_by(HoldoutLook.created_at, HoldoutLook.id)
        if strategy:
            stmt = stmt.where(HoldoutLook.strategy == strategy)
        with Session(self.engine, expire_on_commit=False) as session:
            return list(session.scalars(stmt))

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

    # --- Walk-forward (#72) ---

    def walkforward_dir(self, wf_id: str) -> Path:
        return self.runs_dir / "walkforwards" / wf_id

    def record_walkforward(
        self,
        result: WalkForwardResult,
        *,
        universe: str,
        start: date | None = None,
        end: date | None = None,
    ) -> WalkForward:
        """Sparar kurvan utanför urvalet och registrerar analysen och alla varianter."""
        wf_id = new_run_id()
        directory = self.walkforward_dir(wf_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "returns.parquet"
        pq.write_table(
            pa.Table.from_pandas(result.returns, preserve_index=True), path, compression="zstd"
        )
        self.record_trials(result.strategy, result.variants, source=wf_id)
        total = self.variants_tested(result.strategy)
        warning = overfitting_warning(result.strategy, total)
        if warning:
            result.warnings.append(warning)
        summary = result.summary()
        record = WalkForward(
            id=wf_id,
            created_at=datetime.now(UTC),
            strategy=result.strategy,
            grid=result.grid,
            universe=universe,
            snapshot=result.snapshot,
            start=start,
            end=end,
            engine_config=config_to_dict(result.config),
            benchmark=result.benchmark,
            train_months=result.settings.train_months,
            test_months=result.settings.test_months,
            anchored=result.settings.anchored,
            select_by=result.settings.select_by,
            windows=summary["windows"],
            metrics=summary["metrics"],
            train_sharpe_mean=result.train_sharpe_mean,
            efficiency=result.efficiency,
            distinct_params=result.distinct_params,
            seconds=result.seconds,
            workers=result.workers,
            git_commit=detect_git_commit(self.git_commit),
            code_hash=code_hash(get_strategy(result.strategy)),
            engine_hash=engine_hash(),
            variants_tested_total=total,
            warnings=list(result.warnings),
            results_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            session.add(record)
        return record

    def get_walkforward(self, wf_id: str) -> WalkForward:
        with Session(self.engine, expire_on_commit=False) as session:
            wf = session.get(WalkForward, wf_id)
        if wf is None:
            msg = f"walk-forward {wf_id} finns inte"
            raise RegistryError(msg)
        return wf

    def list_walkforwards(
        self, *, strategy: str | None = None, limit: int = 50
    ) -> list[WalkForward]:
        stmt = (
            select(WalkForward)
            .order_by(WalkForward.created_at.desc(), WalkForward.id.desc())
            .limit(limit)
        )
        if strategy:
            stmt = stmt.where(WalkForward.strategy == strategy)
        with Session(self.engine, expire_on_commit=False) as session:
            return list(session.scalars(stmt))

    def walkforward_returns(self, wf_id: str) -> pd.DataFrame:
        """Kurvan utanför urvalet: returns, gross_returns, turnover, costs och window per dag."""
        path = self.walkforward_dir(wf_id) / "returns.parquet"
        if not path.is_file():
            msg = f"walk-forward {wf_id} saknar resultatfil"
            raise RegistryError(msg)
        return pd.read_parquet(path)

    def trial_sharpes(self, strategy: str) -> list[float]:
        """Sharpe (årstakt) för varje prövad variant, ur körningar och svep.

        En variant som har körts flera gånger räknas en gång, med det senaste värdet.
        Används för spridningen mellan varianterna i deflated Sharpe.
        """
        by_hash: dict[str, float] = {}
        with Session(self.engine) as session:
            sweeps = list(
                session.scalars(
                    select(Sweep.id).where(Sweep.strategy == strategy).order_by(Sweep.created_at)
                )
            )
            runs = list(
                session.execute(
                    select(Run.params_hash, Run.metrics)
                    .where(Run.strategy == strategy, Run.status == STATUS_DONE)
                    .order_by(Run.created_at)
                )
            )
        for sweep_id in sweeps:
            try:
                table = self.sweep_results(sweep_id)
            except RegistryError:
                continue  # resultatfilen har tagits bort
            for params, sharpe in zip(table["params"], table["sharpe"], strict=True):
                value = _num(sharpe)
                if value is not None:
                    by_hash[params_hash(strategy, params)] = value
        for digest, metrics in runs:
            value = _num((metrics or {}).get("sharpe"))
            if value is not None:
                by_hash[digest] = value
        return list(by_hash.values())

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

    # --- Svep ---

    def sweep_dir(self, sweep_id: str) -> Path:
        return self.runs_dir / "sweeps" / sweep_id

    def record_sweep(
        self,
        result: SweepResult,
        *,
        universe: str,
        start: date | None = None,
        end: date | None = None,
        warmup: bool = True,
    ) -> Sweep:
        """Sparar resultattabellen och registrerar svepet och alla dess varianter."""
        sweep_id = new_run_id()
        directory = self.sweep_dir(sweep_id)
        directory.mkdir(parents=True, exist_ok=True)
        table = result.table.copy()
        table["params"] = [json.dumps(p, sort_keys=True) for p in table["params"]]
        path = directory / "results.parquet"
        table.to_parquet(path, index=False, compression="zstd")
        self.record_trials(result.strategy, result.variants, source=sweep_id)
        total = self.variants_tested(result.strategy)
        warning = overfitting_warning(result.strategy, total)
        if warning:
            result.warnings.append(warning)
        best_row = result.best("sharpe", 1)
        best = None
        if len(best_row) and best_row["sharpe"].notna().iloc[0]:
            row = best_row.iloc[0]
            best = {
                "variant": int(row["variant"]),
                "params": row["params"],
                "sharpe": float(row["sharpe"]),
                "cagr": _num(row["cagr"]),
                "max_drawdown": _num(row["max_drawdown"]),
            }
        strategy = get_strategy(result.strategy)
        record = Sweep(
            id=sweep_id,
            created_at=datetime.now(UTC),
            strategy=result.strategy,
            grid=result.grid,
            universe=universe,
            snapshot=result.snapshot,
            start=start,
            end=end,
            warmup=warmup,
            engine_config=config_to_dict(result.config),
            benchmark=result.benchmark,
            variants=len(table),
            failed=result.failed,
            seconds=result.seconds,
            workers=result.workers,
            git_commit=detect_git_commit(self.git_commit),
            code_hash=code_hash(strategy),
            engine_hash=engine_hash(),
            variants_tested_total=total,
            best=best,
            warnings=list(result.warnings),
            results_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            session.add(record)
        return record

    def get_sweep(self, sweep_id: str) -> Sweep:
        with Session(self.engine, expire_on_commit=False) as session:
            sweep = session.get(Sweep, sweep_id)
        if sweep is None:
            msg = f"svepet {sweep_id} finns inte"
            raise RegistryError(msg)
        return sweep

    def list_sweeps(self, *, strategy: str | None = None, limit: int = 50) -> list[Sweep]:
        stmt = select(Sweep).order_by(Sweep.created_at.desc(), Sweep.id.desc()).limit(limit)
        if strategy:
            stmt = stmt.where(Sweep.strategy == strategy)
        with Session(self.engine, expire_on_commit=False) as session:
            return list(session.scalars(stmt))

    def sweep_results(self, sweep_id: str) -> pd.DataFrame:
        """Resultattabellen för ett svep, med parametrarna som ordböcker."""
        path = self.sweep_dir(sweep_id) / "results.parquet"
        if not path.is_file():
            msg = f"svepet {sweep_id} saknar resultatfil"
            raise RegistryError(msg)
        table = pd.read_parquet(path)
        table["params"] = [json.loads(p) for p in table["params"]]
        return table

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
            engine_changed=engine_hash(run.engine) != run.engine_hash,
            differing_files=differing,
        )
