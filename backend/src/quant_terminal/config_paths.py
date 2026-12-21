"""Hitta repots `config/`-katalog, lokalt (från backend/) och i Docker (/app/config)."""

from pathlib import Path


class ConfigNotFoundError(Exception):
    """Katalogen `config/` (eller en underkatalog i den) hittades inte."""


def find_config_dir(start: Path | None = None, subdir: str | Path = "") -> Path:
    """Letar uppåt från `start` (standard: arbetskatalogen) efter `config/<subdir>`."""
    here = (start or Path.cwd()).resolve()
    target = Path("config") / subdir
    for directory in (here, *here.parents):
        candidate = directory / target
        if candidate.exists():
            return candidate
    msg = f"hittar ingen katalog {target} från {here} eller uppåt"
    raise ConfigNotFoundError(msg)
