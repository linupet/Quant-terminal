"""Konfiguration av datakällor: tillåtna värdar och gränser (`config/sources.toml`)."""

from __future__ import annotations

import math
import tomllib
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from quant_terminal.config_paths import find_config_dir


class SourceConfig(BaseModel):
    """En datakälla och dess gränser."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    description: str = Field(min_length=1)
    hosts: tuple[str, ...] = Field(min_length=1)
    per_hour: int = Field(gt=0)
    per_day: int = Field(gt=0)
    min_interval_seconds: float = Field(ge=0)
    budget_fraction: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.per_hour > self.per_day:
            msg = f"{self.name}: per_hour ({self.per_hour}) får inte överstiga per_day"
            raise ValueError(msg)
        for host in self.hosts:
            if host != host.lower() or "/" in host or ":" in host:
                msg = f"{self.name}: ogiltig värd {host!r} (bara värdnamn med gemener)"
                raise ValueError(msg)
        return self

    @property
    def hour_budget(self) -> int:
        """Hur många anrop per timme vi tillåter oss (andel av gratisgränsen)."""
        return math.floor(self.per_hour * self.budget_fraction)

    @property
    def day_budget(self) -> int:
        """Hur många anrop per dygn vi tillåter oss (andel av gratisgränsen)."""
        return math.floor(self.per_day * self.budget_fraction)


class Sources(BaseModel):
    """Alla konfigurerade källor."""

    model_config = ConfigDict(frozen=True)

    by_name: dict[str, SourceConfig]

    def get(self, name: str) -> SourceConfig:
        """Hämtar en källa. Okänd källa är ett fel, inte en tyst standard."""
        try:
            return self.by_name[name]
        except KeyError:
            known = ", ".join(sorted(self.by_name))
            msg = f"okänd datakälla {name!r}. Konfigurerade: {known}"
            raise KeyError(msg) from None

    @property
    def all_hosts(self) -> frozenset[str]:
        """Alla tillåtna värdar, oavsett källa."""
        return frozenset(h for s in self.by_name.values() for h in s.hosts)


class SourcesConfigError(Exception):
    """`config/sources.toml` är ogiltig."""


def load_sources(path: Path | None = None) -> Sources:
    """Läser och validerar källkonfigurationen."""
    path = path or find_config_dir(subdir="sources.toml")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        fraction = data.get("budget_fraction", 0.8)
        by_name = {
            name: SourceConfig(name=name, budget_fraction=fraction, **raw)
            for name, raw in data.get("sources", {}).items()
        }
    except (tomllib.TOMLDecodeError, ValidationError, TypeError) as exc:
        msg = f"{path}: ogiltig källkonfiguration: {exc}"
        raise SourcesConfigError(msg) from exc
    if not by_name:
        msg = f"{path}: inga källor definierade"
        raise SourcesConfigError(msg)
    seen: dict[str, str] = {}
    for source in by_name.values():
        for host in source.hosts:
            if host in seen:
                msg = f"{path}: värden {host} finns i både {seen[host]} och {source.name}"
                raise SourcesConfigError(msg)
            seen[host] = source.name
    return Sources(by_name=by_name)
