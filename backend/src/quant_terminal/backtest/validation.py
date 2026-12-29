"""Den avskilda testperioden (#71).

Testperioden är slutet av datan, från `[holdout] start` i `config/validation.toml`.
Strategier utvecklas och väljs på data före den. Backtester, svep och walk-forward
slutar därför dagen före testperioden, om man inte uttryckligen ber om den. Varje
titt på testperioden registreras, och efter mer än en titt för samma strategi är
perioden inte längre oberoende.

Gränsen gäller inte gamla körningar. De sparades med sitt eget slutdatum och körs om
precis som de gjordes.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields, replace
from datetime import date, timedelta
from pathlib import Path

from quant_terminal.backtest.engine import BacktestError
from quant_terminal.backtest.runner import RunSpec
from quant_terminal.config_paths import ConfigNotFoundError, find_config_dir


class HoldoutError(BacktestError):
    """En körning som skulle nå testperioden utan att man har bett om det."""


@dataclass(frozen=True)
class EngineThresholds:
    """Gränser för jämförelsen mellan motorerna (#74)."""

    max_cagr_difference: float = 0.005
    min_correlation: float = 0.995
    max_equity_difference: float = 0.02
    max_cost_difference: float = 0.25


@dataclass(frozen=True)
class ValidationPolicy:
    """Inställningarna i config/validation.toml."""

    holdout_start: date | None = None
    engine_check: EngineThresholds = field(default_factory=EngineThresholds)

    @classmethod
    def load(cls, path: Path | None = None) -> ValidationPolicy:
        """Läser inställningarna. Utan fil finns ingen testperiod."""
        if path is None:
            try:
                path = find_config_dir(subdir="validation.toml")
            except ConfigNotFoundError:
                return cls()
        with path.open("rb") as f:
            raw = tomllib.load(f)
        start = raw.get("holdout", {}).get("start")
        if start is not None and not isinstance(start, date):
            msg = f"{path}: [holdout] start måste vara ett datum (ÅÅÅÅ-MM-DD), inte {start!r}"
            raise ValueError(msg)
        section = raw.get("engine_check", {})
        known = {f.name for f in fields(EngineThresholds)}
        unknown = sorted(set(section) - known)
        if unknown:
            msg = f"{path}: okända inställningar i [engine_check]: {', '.join(unknown)}"
            raise ValueError(msg)
        try:
            thresholds = EngineThresholds(**{k: float(v) for k, v in section.items()})
        except (TypeError, ValueError):
            msg = f"{path}: [engine_check] måste vara tal"
            raise ValueError(msg) from None
        return cls(holdout_start=start, engine_check=thresholds)

    @property
    def last_development_day(self) -> date | None:
        """Sista dagen som strategier får utvecklas mot."""
        return None if self.holdout_start is None else self.holdout_start - timedelta(days=1)


def apply_holdout(spec: RunSpec, policy: ValidationPolicy, *, use_holdout: bool = False) -> RunSpec:
    """Specifikationen med testperioden avskild, eller med den uttryckligen inräknad.

    Utan `use_holdout` slutar körningen dagen före testperioden. Ett start- eller
    slutdatum inne i testperioden är då ett fel, så att det inte tyst klipps bort.
    """
    if policy.holdout_start is None:
        return replace(spec, holdout=False)
    if use_holdout:
        return replace(spec, holdout=True)
    boundary = policy.holdout_start
    hint = (
        f"testperioden börjar {boundary}. Använd --holdout (eller holdout i API:t) för att "
        "titta på den. Tittar registreras."
    )
    if spec.start is not None and spec.start >= boundary:
        msg = f"start {spec.start} ligger i testperioden: {hint}"
        raise HoldoutError(msg)
    if spec.end is not None and spec.end >= boundary:
        msg = f"slutet {spec.end} ligger i testperioden: {hint}"
        raise HoldoutError(msg)
    return replace(spec, end=spec.end or policy.last_development_day, holdout=False)


def repeated_look_warning(strategy: str, looks: int, boundary: date | None) -> str | None:
    """Varning när testperioden har använts mer än en gång för strategin."""
    if looks <= 1:
        return None
    since = f" (från {boundary})" if boundary else ""
    return (
        f"testperioden{since} har nu använts {looks} gånger för {strategy}. Resultatet är "
        "inte längre ett oberoende test: om strategin har ändrats efter en tidigare titt kan "
        "den vara anpassad till testperioden."
    )
