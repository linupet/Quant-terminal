"""Strategi-API: parametrar, målvikter och ett register över strategier (ADR-0004).

En strategi är en klass med namn, beskrivning, parametrar och metoden
`target_weights(data, params)`. Den returnerar en tabell med en rad per dag då
strategin vill ombalansera och en kolumn per ticker. Vikten för dag *t* får bara bygga
på data till och med stängningen dag *t*, och det kontrolleras av
`quant_terminal.backtest.lookahead`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

import pandas as pd

from quant_terminal.backtest.data import MarketData

ParamValue = int | float | bool | str


class StrategyError(ValueError):
    """Fel i en strategi, dess parametrar eller dess vikter."""


@dataclass(frozen=True)
class Param:
    """En parameter med typ, standardvärde och gränser."""

    name: str
    type: type[int] | type[float] | type[bool] | type[str]
    default: ParamValue
    description: str
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()

    def coerce(self, raw: object) -> ParamValue:
        """Tolkar och validerar ett värde, även som text från kommandoraden."""
        try:
            value = self._convert(raw)
        except (TypeError, ValueError):
            msg = f"{self.name}: {raw!r} är inte ett giltigt {self.type.__name__}"
            raise StrategyError(msg) from None
        if isinstance(value, int | float) and not isinstance(value, bool):
            if self.minimum is not None and value < self.minimum:
                msg = f"{self.name}: {value} är mindre än minsta tillåtna {self.minimum}"
                raise StrategyError(msg)
            if self.maximum is not None and value > self.maximum:
                msg = f"{self.name}: {value} är större än högsta tillåtna {self.maximum}"
                raise StrategyError(msg)
        if self.choices and value not in self.choices:
            msg = f"{self.name}: {value!r} måste vara ett av {', '.join(self.choices)}"
            raise StrategyError(msg)
        return value

    def _convert(self, raw: object) -> ParamValue:
        if self.type is bool:
            if isinstance(raw, bool):
                return raw
            text = str(raw).strip().lower()
            if text in ("1", "true", "ja", "yes"):
                return True
            if text in ("0", "false", "nej", "no"):
                return False
            raise ValueError(raw)
        if self.type is int:
            if isinstance(raw, float) and not raw.is_integer():
                raise ValueError(raw)
            return int(str(raw)) if isinstance(raw, str) else int(raw)  # type: ignore[call-overload]
        if self.type is float:
            return float(raw)  # type: ignore[arg-type]
        return str(raw)


class Strategy(ABC):
    """Basklass för strategier."""

    name: ClassVar[str]
    description: ClassVar[str]
    params: ClassVar[tuple[Param, ...]] = ()
    # Sant om strategin kan ge negativa vikter; motorn körs då med allow_short.
    allow_short: ClassVar[bool] = False

    @classmethod
    def resolve_params(cls, overrides: Mapping[str, object] | None = None) -> dict[str, ParamValue]:
        """Standardvärden plus överskrivningar, validerade. Okända parametrar är fel."""
        overrides = dict(overrides or {})
        known = {p.name: p for p in cls.params}
        unknown = sorted(set(overrides) - set(known))
        if unknown:
            names = ", ".join(known) or "inga"
            msg = f"{cls.name}: okända parametrar {', '.join(unknown)} (tillgängliga: {names})"
            raise StrategyError(msg)
        return {
            name: p.coerce(overrides[name]) if name in overrides else p.default
            for name, p in known.items()
        }

    @abstractmethod
    def target_weights(self, data: MarketData, params: Mapping[str, Any]) -> pd.DataFrame:
        """Målvikter per ombalanseringsdag (rader) och ticker (kolumner).

        Rader saknas för dagar utan ombalansering. NaN i en rad betyder vikt 0.
        """

    def weights(
        self, data: MarketData, overrides: Mapping[str, object] | None = None
    ) -> pd.DataFrame:
        """Validerade målvikter med parametrarna lösta."""
        params = self.resolve_params(overrides)
        w = self.target_weights(data, params)
        return validate_weights(w, data, strategy=self.name)


def validate_weights(w: pd.DataFrame, data: MarketData, *, strategy: str = "") -> pd.DataFrame:
    """Kontrollerar formen på en vikttabell och normaliserar den (NaN blir 0)."""
    label = f"{strategy}: " if strategy else ""
    if not isinstance(w, pd.DataFrame):
        msg = f"{label}target_weights måste returnera en DataFrame"
        raise StrategyError(msg)
    unknown_days = w.index.difference(data.days)
    if len(unknown_days):
        msg = f"{label}vikter för dagar som inte finns i datan: {list(unknown_days[:3])}"
        raise StrategyError(msg)
    unknown_cols = sorted(set(w.columns) - set(data.tickers))
    if unknown_cols:
        msg = f"{label}vikter för okända tickers: {', '.join(map(str, unknown_cols))}"
        raise StrategyError(msg)
    if not w.index.is_monotonic_increasing or w.index.has_duplicates:
        msg = f"{label}vikternas dagar måste vara sorterade och unika"
        raise StrategyError(msg)
    return w.reindex(columns=list(data.tickers)).fillna(0.0).astype("float64")


_REGISTRY: dict[str, type[Strategy]] = {}


def register(cls: type[Strategy]) -> type[Strategy]:
    """Klassdekoratör som gör strategin valbar med namn."""
    if not getattr(cls, "name", ""):
        msg = f"{cls.__name__} saknar name"
        raise StrategyError(msg)
    if cls.name in _REGISTRY and _REGISTRY[cls.name] is not cls:
        msg = f"strateginamnet {cls.name!r} är redan registrerat"
        raise StrategyError(msg)
    _REGISTRY[cls.name] = cls
    return cls


def _load_builtin() -> None:
    """Registrerar de inbyggda strategierna (import med sidoeffekt)."""
    import quant_terminal.backtest.strategies  # noqa: F401, PLC0415


def get_strategy(name: str) -> Strategy:
    """Skapar en registrerad strategi."""
    _load_builtin()
    try:
        return _REGISTRY[name]()
    except KeyError:
        available = ", ".join(sorted(_REGISTRY)) or "inga"
        msg = f"okänd strategi {name!r} (tillgängliga: {available})"
        raise StrategyError(msg) from None


def list_strategies() -> list[type[Strategy]]:
    """Alla registrerade strategier, sorterade efter namn."""
    _load_builtin()
    return [_REGISTRY[n] for n in sorted(_REGISTRY)]
