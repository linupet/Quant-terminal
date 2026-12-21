"""Universum: vilka instrument plattformen hämtar data för och testar strategier på.

Varje universum är en TOML-fil i `config/universes/<namn>.toml`. Ett nytt universum
kräver bara en ny fil. Filen valideras strikt: okända fält, dubbletter, ogiltiga
tickers och hänvisningar till okända källor ger tydliga fel.
"""

from __future__ import annotations

import re
import tomllib
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

UNIVERSE_SUBDIR = Path("config") / "universes"

_TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}([.-][A-Z0-9]{1,2})?$")
_NAME = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def _check_ticker(value: str) -> str:
    if not _TICKER.fullmatch(value):
        msg = f"ogiltig ticker {value!r}: versaler och siffror, t.ex. NVDA eller BRK.B"
        raise ValueError(msg)
    return value


Ticker = Annotated[str, AfterValidator(_check_ticker)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class Source(_Strict):
    """Varifrån medlemslistan kommer."""

    etf: Ticker
    provider: str = Field(min_length=1)
    url: str = Field(pattern=r"^https://")
    as_of: date

    @model_validator(mode="after")
    def _not_in_future(self) -> Self:
        if self.as_of > datetime.now(UTC).date():
            msg = f"källan {self.etf} har as_of {self.as_of} i framtiden"
            raise ValueError(msg)
        return self


class Member(_Strict):
    """Ett bolag i universumet."""

    ticker: Ticker
    name: str = Field(min_length=1)
    in_etfs: tuple[Ticker, ...] = Field(min_length=1)


class Benchmark(_Strict):
    """En referens att jämföra mot."""

    ticker: Ticker
    name: str = Field(min_length=1)
    role: Literal["bransch", "marknad"]


class Universe(_Strict):
    """Ett validerat universum."""

    name: str = Field(pattern=_NAME.pattern)
    description: str = Field(min_length=1)
    currency: Literal["USD"]
    calendar: Literal["XNYS"]
    sources: tuple[Source, ...] = Field(min_length=1)
    members: tuple[Member, ...] = Field(min_length=1)
    benchmarks: tuple[Benchmark, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        seen: set[str] = set()
        duplicates: list[str] = []
        for t in [m.ticker for m in self.members] + [b.ticker for b in self.benchmarks]:
            if t in seen:
                duplicates.append(t)
            seen.add(t)
        if duplicates:
            msg = f"tickers förekommer mer än en gång: {', '.join(sorted(set(duplicates)))}"
            raise ValueError(msg)

        source_etfs = {s.etf for s in self.sources}
        unknown = sorted({e for m in self.members for e in m.in_etfs} - source_etfs)
        if unknown:
            msg = f"in_etfs hänvisar till källor som saknas i [[sources]]: {', '.join(unknown)}"
            raise ValueError(msg)
        return self

    @property
    def tickers(self) -> tuple[str, ...]:
        """Bolagens tickers, i filens ordning."""
        return tuple(m.ticker for m in self.members)

    @property
    def all_tickers(self) -> tuple[str, ...]:
        """Bolag och referenser, alltså allt som ska hämtas data för."""
        return self.tickers + tuple(b.ticker for b in self.benchmarks)


class UniverseError(Exception):
    """Ett universum kunde inte hittas eller läsas in."""


def find_universe_dir(start: Path | None = None) -> Path:
    """Letar uppåt från `start` (standard: arbetskatalogen) efter `config/universes`."""
    here = (start or Path.cwd()).resolve()
    for directory in (here, *here.parents):
        candidate = directory / UNIVERSE_SUBDIR
        if candidate.is_dir():
            return candidate
    msg = f"hittar ingen katalog {UNIVERSE_SUBDIR} från {here} eller uppåt"
    raise UniverseError(msg)


def list_universes(directory: Path | None = None) -> list[str]:
    """Namnen på alla universum i katalogen."""
    directory = directory or find_universe_dir()
    return sorted(p.stem for p in directory.glob("*.toml"))


def _format_errors(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors():
        # Positioner visas från 1 (members[7]) i stället för pydantics 0-baserade members.6.
        loc = ""
        for part in err["loc"]:
            loc += f"[{part + 1}]" if isinstance(part, int) else f".{part}"
        loc = loc.lstrip(".") or "(filen)"
        message = err["msg"].removeprefix("Value error, ")
        lines.append(f"  - {loc}: {message}")
    return "\n".join(lines)


def load_universe(name: str, directory: Path | None = None) -> Universe:
    """Läser in och validerar ett universum. Ger `UniverseError` med begripliga fel."""
    directory = directory or find_universe_dir()
    path = directory / f"{name}.toml"
    if not path.is_file():
        available = ", ".join(list_universes(directory)) or "inga"
        msg = f"universumet {name!r} finns inte ({path}). Tillgängliga: {available}"
        raise UniverseError(msg)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        msg = f"{path}: ogiltig TOML: {exc}"
        raise UniverseError(msg) from exc
    try:
        universe = Universe.model_validate(data)
    except ValidationError as exc:
        msg = f"{path}: universumet är ogiltigt:\n{_format_errors(exc)}"
        raise UniverseError(msg) from exc
    if universe.name != name:
        msg = f"{path}: name = {universe.name!r} måste vara samma som filnamnet ({name!r})"
        raise UniverseError(msg)
    return universe
