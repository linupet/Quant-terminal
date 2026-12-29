"""Tabeller för körregistret. Ändringar kräver en ny Alembic-migrering."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}

Json = JSON().with_variant(JSONB(), "postgresql")


class UtcDateTime(TypeDecorator[datetime]):
    """Tidsstämpel som alltid lagras och läses som UTC (även i SQLite)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            msg = "tidsstämplar måste ha tidszon"
            raise ValueError(msg)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class Run(Base):
    """En backtestkörning med allt som behövs för att återskapa den exakt."""

    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    status: Mapped[str] = mapped_column(String(16), index=True)  # running, done, failed
    error: Mapped[str | None] = mapped_column(Text)

    strategy: Mapped[str] = mapped_column(String(64), index=True)
    params: Mapped[dict[str, Any]] = mapped_column(Json)
    params_hash: Mapped[str] = mapped_column(String(64))
    universe: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[str] = mapped_column(String(64))
    start: Mapped[date | None] = mapped_column(Date)
    end: Mapped[date | None] = mapped_column(Date)
    engine_config: Mapped[dict[str, Any]] = mapped_column(Json)
    benchmark: Mapped[str | None] = mapped_column(String(16))
    # Signalerna fick data före start (#51). False för äldre körningar.
    warmup: Mapped[bool] = mapped_column(Boolean, server_default=false())
    # Körningen använde den avskilda testperioden (#71). False för äldre körningar.
    holdout: Mapped[bool] = mapped_column(Boolean, server_default=false())
    # Motorn (#73): "vectorized" eller "nautilus", med startkapital för den senare.
    engine: Mapped[str] = mapped_column(String(16), server_default="vectorized")
    capital: Mapped[float | None] = mapped_column(Float)
    # Senaste jämförelsen med den andra motorn (#74), eller None.
    engine_check: Mapped[dict[str, Any] | None] = mapped_column(Json)

    git_commit: Mapped[str | None] = mapped_column(String(64))
    code_hash: Mapped[str] = mapped_column(String(64))
    engine_hash: Mapped[str] = mapped_column(String(64))

    metrics: Mapped[dict[str, Any] | None] = mapped_column(Json)
    warnings: Mapped[list[str]] = mapped_column(Json, default=list)
    artifacts_sha256: Mapped[str | None] = mapped_column(String(64))
    sweep_id: Mapped[str | None] = mapped_column(String(64), index=True)


class StrategyTrial(Base):
    """En variant (strategi + parametrar) som har testats, för deflated Sharpe i Fas 4."""

    __tablename__ = "strategy_trials"
    __table_args__ = (
        UniqueConstraint("strategy", "params_hash", name="uq_strategy_trials_variant"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy: Mapped[str] = mapped_column(String(64), index=True)
    params_hash: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]] = mapped_column(Json)
    first_seen: Mapped[datetime] = mapped_column(UtcDateTime())
    source: Mapped[str] = mapped_column(String(64))  # körnings- eller svep-id


class HoldoutLook(Base):
    """En titt på den avskilda testperioden (#71): vilken strategi, variant och kod."""

    __tablename__ = "holdout_looks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    strategy: Mapped[str] = mapped_column(String(64), index=True)
    params: Mapped[dict[str, Any]] = mapped_column(Json)
    params_hash: Mapped[str] = mapped_column(String(64))
    code_hash: Mapped[str] = mapped_column(String(64))
    holdout_start: Mapped[date | None] = mapped_column(Date)
    run_id: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[str] = mapped_column(String(64))


class Sweep(Base):
    """Ett parametersvep. Resultattabellen ligger i `data/runs/sweeps/<id>/results.parquet`."""

    __tablename__ = "sweeps"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    strategy: Mapped[str] = mapped_column(String(64), index=True)
    grid: Mapped[dict[str, Any]] = mapped_column(Json)
    universe: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[str] = mapped_column(String(64))
    start: Mapped[date | None] = mapped_column(Date)
    end: Mapped[date | None] = mapped_column(Date)
    warmup: Mapped[bool] = mapped_column(Boolean, server_default=false())
    engine_config: Mapped[dict[str, Any]] = mapped_column(Json)
    benchmark: Mapped[str | None] = mapped_column(String(16))
    variants: Mapped[int] = mapped_column(Integer)
    failed: Mapped[int] = mapped_column(Integer)
    seconds: Mapped[float] = mapped_column(Float)
    workers: Mapped[int] = mapped_column(Integer)
    git_commit: Mapped[str | None] = mapped_column(String(64))
    code_hash: Mapped[str] = mapped_column(String(64))
    engine_hash: Mapped[str] = mapped_column(String(64))
    variants_tested_total: Mapped[int] = mapped_column(Integer)
    best: Mapped[dict[str, Any] | None] = mapped_column(Json)
    warnings: Mapped[list[str]] = mapped_column(Json, default=list)
    results_sha256: Mapped[str] = mapped_column(String(64))


class WalkForward(Base):
    """En walk-forward-analys (#72). Kurvan ligger i `data/runs/walkforwards/<id>/`."""

    __tablename__ = "walkforwards"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    strategy: Mapped[str] = mapped_column(String(64), index=True)
    grid: Mapped[dict[str, Any]] = mapped_column(Json)
    universe: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[str] = mapped_column(String(64))
    start: Mapped[date | None] = mapped_column(Date)
    end: Mapped[date | None] = mapped_column(Date)
    engine_config: Mapped[dict[str, Any]] = mapped_column(Json)
    benchmark: Mapped[str | None] = mapped_column(String(16))
    train_months: Mapped[int] = mapped_column(Integer)
    test_months: Mapped[int] = mapped_column(Integer)
    anchored: Mapped[bool] = mapped_column(Boolean)
    select_by: Mapped[str] = mapped_column(String(32))
    windows: Mapped[list[dict[str, Any]]] = mapped_column(Json)
    metrics: Mapped[dict[str, Any]] = mapped_column(Json)
    train_sharpe_mean: Mapped[float | None] = mapped_column(Float)
    efficiency: Mapped[float | None] = mapped_column(Float)
    distinct_params: Mapped[int] = mapped_column(Integer)
    seconds: Mapped[float] = mapped_column(Float)
    workers: Mapped[int] = mapped_column(Integer)
    git_commit: Mapped[str | None] = mapped_column(String(64))
    code_hash: Mapped[str] = mapped_column(String(64))
    engine_hash: Mapped[str] = mapped_column(String(64))
    variants_tested_total: Mapped[int] = mapped_column(Integer)
    warnings: Mapped[list[str]] = mapped_column(Json, default=list)
    results_sha256: Mapped[str] = mapped_column(String(64))
