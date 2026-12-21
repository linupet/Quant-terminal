"""Budgetvakt: räknar anrop per källa och stoppar hårt innan gratisgränsen nås.

Varje anrop registreras i en SQLite-fil, så räkningen överlever omstarter och
delas mellan processer. Fönstren är rullande (senaste 3 600 respektive 86 400
sekunderna). Det är strängare än källor som nollställer vid hel timme eller
midnatt, alltså alltid på den säkra sidan.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from quant_terminal.net.sources import SourceConfig

HOUR = 3600.0
DAY = 86400.0


class BudgetExceededError(Exception):
    """Ett anrop skulle överskrida budgeten. Inget anrop görs."""


@dataclass(frozen=True)
class Usage:
    """Förbrukning för en källa just nu."""

    source: str
    hour_used: int
    hour_budget: int
    day_used: int
    day_budget: int

    @property
    def remaining(self) -> int:
        """Hur många anrop som återstår innan någon av gränserna nås."""
        return max(0, min(self.hour_budget - self.hour_used, self.day_budget - self.day_used))


class BudgetGuard:
    """Persistent räknare per källa."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self._path = path
        self._clock = clock
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS requests (source TEXT NOT NULL, ts REAL NOT NULL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_source_ts ON requests (source, ts)")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=30, isolation_level=None)
        try:
            yield db
        finally:
            db.close()

    @staticmethod
    def _counts(db: sqlite3.Connection, source: str, now: float) -> tuple[int, int]:
        row = db.execute(
            "SELECT COALESCE(SUM(ts > ?), 0), COUNT(*) FROM requests WHERE source = ? AND ts > ?",
            (now - HOUR, source, now - DAY),
        ).fetchone()
        return int(row[0]), int(row[1])

    def reserve(self, source: SourceConfig) -> None:
        """Registrerar ett anrop, eller avbryter om budgeten är slut.

        Kontroll och registrering sker i samma transaktion, så två processer
        kan inte tillsammans gå över gränsen.
        """
        now = self._clock()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM requests WHERE ts <= ?", (now - DAY,))
                hour_used, day_used = self._counts(db, source.name, now)
                if hour_used >= source.hour_budget or day_used >= source.day_budget:
                    db.execute("COMMIT")
                    msg = (
                        f"budgeten för {source.name} är slut: {hour_used}/{source.hour_budget} "
                        f"senaste timmen, {day_used}/{source.day_budget} senaste dygnet "
                        f"({source.budget_fraction:.0%} av gratisgränsen {source.per_hour}/h, "
                        f"{source.per_day}/dygn). Inget anrop gjordes."
                    )
                    raise BudgetExceededError(msg)
                db.execute("INSERT INTO requests (source, ts) VALUES (?, ?)", (source.name, now))
                db.execute("COMMIT")
            except BudgetExceededError:
                raise
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def usage(self, source: SourceConfig) -> Usage:
        """Aktuell förbrukning för en källa."""
        with self._connect() as db:
            hour_used, day_used = self._counts(db, source.name, self._clock())
        return Usage(source.name, hour_used, source.hour_budget, day_used, source.day_budget)
