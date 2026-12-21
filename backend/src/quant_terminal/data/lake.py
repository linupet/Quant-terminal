"""Versionerad datasjö i Parquet med DuckDB för läsning (ADR-0003).

Layout:

    <lake>/<källa>/<dataset>/
        snapshot=<id>/prices.parquet   alla tickers, råpriser och händelser
        snapshot=<id>/manifest.json    metadata och SHA-256-kontrollsumma
        CURRENT                        id för senaste *godkända* ögonblicksbild
        .lock                          hindrar två samtidiga skrivningar

Principer:
- **En ögonblicksbild ändras aldrig.** Varje synk skriver en ny, komplett version:
  föregående godkända version plus nya dagar.
- **Atomisk skrivning.** Allt skrivs till en temporär katalog som byter namn först när
  den är komplett. Ett fel lämnar inget halvfärdigt och rör aldrig `CURRENT`.
- **Godkännande är ett separat steg.** `CURRENT` pekar bara på versioner som har
  godkänts, vilket kvalitetskontrollerna i #11 gör.
- **Justerade priser räknas fram vid läsning** från råpriser och händelser, med alla
  händelser fram till ögonblicksbildens sista dag. Samma snapshot ger alltid samma resultat.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from quant_terminal.data.adjust import cumulative_adjustment, event_factors, split_adjustment
from quant_terminal.data.models import DailyBar

PRICE_FILE = "prices.parquet"
MANIFEST_FILE = "manifest.json"
CURRENT_FILE = "CURRENT"

SCHEMA = pa.schema(
    [
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("day", pa.date32(), nullable=False),
        pa.field("open", pa.float64(), nullable=False),
        pa.field("high", pa.float64(), nullable=False),
        pa.field("low", pa.float64(), nullable=False),
        pa.field("close", pa.float64(), nullable=False),
        pa.field("volume", pa.float64(), nullable=False),
        pa.field("div_cash", pa.float64(), nullable=False),
        pa.field("split_factor", pa.float64(), nullable=False),
        pa.field("vendor_adj_close", pa.float64(), nullable=True),
    ]
)


class LakeError(Exception):
    """Fel i datasjön, t.ex. okänd snapshot, trasig fil eller ogiltig data."""


@dataclass(frozen=True)
class SnapshotInfo:
    """Metadata för en ögonblicksbild (manifest.json)."""

    id: str
    created_at: str
    parent: str | None
    rows: int
    tickers: tuple[str, ...]
    first_day: str | None
    last_day: str | None
    sha256: str
    note: str = ""


def new_snapshot_id(now: datetime | None = None) -> str:
    """Sorterbart id: UTC-tid plus slumpdel, t.ex. 20261221T181530Z-3f9a1c."""
    now = now or datetime.now(UTC)
    return f"{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bars_to_table(bars_by_ticker: Mapping[str, Sequence[DailyBar]]) -> pa.Table:
    """Gör om adapterns rader till en Arrow-tabell enligt schemat."""
    cols: dict[str, list[Any]] = {f.name: [] for f in SCHEMA}
    for ticker, bars in bars_by_ticker.items():
        for b in bars:
            cols["ticker"].append(ticker)
            cols["day"].append(b.day)
            cols["open"].append(b.open)
            cols["high"].append(b.high)
            cols["low"].append(b.low)
            cols["close"].append(b.close)
            cols["volume"].append(b.volume)
            cols["div_cash"].append(b.div_cash)
            cols["split_factor"].append(b.split_factor)
            cols["vendor_adj_close"].append(b.vendor_adj_close)
    return pa.table(cols, schema=SCHEMA)


class DataLake:
    """En dataserie i datasjön, t.ex. källan tiingo och datasetet daily."""

    def __init__(self, root: Path, source: str = "tiingo", dataset: str = "daily") -> None:
        self.dir = root / source / dataset
        self.dir.mkdir(parents=True, exist_ok=True)

    # --- Ögonblicksbilder och pekare ---

    def _snapshot_dir(self, snapshot_id: str) -> Path:
        return self.dir / f"snapshot={snapshot_id}"

    def snapshots(self) -> list[SnapshotInfo]:
        """Alla kompletta ögonblicksbilder, äldst först (efter skapandetid, inte id)."""
        infos = []
        for path in self.dir.glob("snapshot=*"):
            manifest = path / MANIFEST_FILE
            if manifest.is_file():
                infos.append(SnapshotInfo(**json.loads(manifest.read_text(encoding="utf-8"))))
        return sorted(infos, key=lambda i: (datetime.fromisoformat(i.created_at), i.id))

    def info(self, snapshot_id: str) -> SnapshotInfo:
        """Metadata för en ögonblicksbild."""
        manifest = self._snapshot_dir(snapshot_id) / MANIFEST_FILE
        if not manifest.is_file():
            msg = f"ögonblicksbilden {snapshot_id!r} finns inte i {self.dir}"
            raise LakeError(msg)
        return SnapshotInfo(**json.loads(manifest.read_text(encoding="utf-8")))

    def current(self) -> str | None:
        """Id för senaste godkända ögonblicksbild, eller None om ingen finns."""
        path = self.dir / CURRENT_FILE
        return path.read_text(encoding="utf-8").strip() or None if path.is_file() else None

    def approve(self, snapshot_id: str) -> None:
        """Gör en ögonblicksbild till den senaste godkända. Pekaren byts atomiskt."""
        self.verify(snapshot_id)
        tmp = self.dir / f".{CURRENT_FILE}.{uuid.uuid4().hex}"
        tmp.write_text(snapshot_id + "\n", encoding="utf-8")
        os.replace(tmp, self.dir / CURRENT_FILE)

    def verify(self, snapshot_id: str) -> SnapshotInfo:
        """Kontrollerar att Parquet-filen är oförändrad sedan den skrevs."""
        info = self.info(snapshot_id)
        actual = _sha256(self._snapshot_dir(snapshot_id) / PRICE_FILE)
        if actual != info.sha256:
            msg = (
                f"ögonblicksbilden {snapshot_id} är ändrad eller skadad "
                "(kontrollsumma stämmer inte)"
            )
            raise LakeError(msg)
        return info

    # --- Skrivning ---

    @contextmanager
    def _write_lock(self) -> Iterator[None]:
        with (self.dir / ".lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                msg = f"en annan process skriver redan till {self.dir}"
                raise LakeError(msg) from None
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def write_snapshot(
        self,
        new_bars: Mapping[str, Sequence[DailyBar]],
        *,
        base: str | None = None,
        note: str = "",
    ) -> SnapshotInfo:
        """Skriver en ny komplett ögonblicksbild: `base` (standard: CURRENT) plus nya rader.

        Nya rader ersätter befintliga för samma ticker och dag, så att en hel omhämtning
        kan rätta historik. Ögonblicksbilden godkänns *inte* automatiskt.
        """
        base = base if base is not None else self.current()
        incoming = bars_to_table(new_bars)
        with self._write_lock():
            if base is not None:
                existing = pq.read_table(self._snapshot_dir(base) / PRICE_FILE, schema=SCHEMA)
                combined = _merge(existing, incoming)
            else:
                combined = incoming
            combined = combined.sort_by([("ticker", "ascending"), ("day", "ascending")])
            _validate(combined)

            snapshot_id = new_snapshot_id()
            tmp_dir = self.dir / f".tmp-{snapshot_id}"
            tmp_dir.mkdir()
            try:
                pq.write_table(combined, tmp_dir / PRICE_FILE, compression="zstd")
                days = combined.column("day")
                info = SnapshotInfo(
                    id=snapshot_id,
                    created_at=datetime.now(UTC).isoformat(timespec="microseconds"),
                    parent=base,
                    rows=combined.num_rows,
                    tickers=tuple(sorted(set(combined.column("ticker").to_pylist()))),
                    first_day=str(pc.min(days)) if combined.num_rows else None,
                    last_day=str(pc.max(days)) if combined.num_rows else None,
                    sha256=_sha256(tmp_dir / PRICE_FILE),
                    note=note,
                )
                (tmp_dir / MANIFEST_FILE).write_text(
                    json.dumps(info.__dict__, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                os.rename(tmp_dir, self._snapshot_dir(snapshot_id))
            except BaseException:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                raise
        return info

    # --- Läsning ---

    def _resolve(self, snapshot: str | None) -> str:
        snapshot_id = snapshot or self.current()
        if snapshot_id is None:
            msg = f"datasjön {self.dir} har ingen godkänd ögonblicksbild än"
            raise LakeError(msg)
        self.info(snapshot_id)
        return snapshot_id

    def _query(
        self, snapshot_id: str, tickers: Iterable[str] | None, start: date | None
    ) -> pd.DataFrame:
        path = str(self._snapshot_dir(snapshot_id) / PRICE_FILE)
        sql = "SELECT * FROM read_parquet(?, hive_partitioning = false) WHERE 1=1"
        params: list[Any] = [path]
        if tickers is not None:
            ticker_list = list(tickers)
            sql += f" AND ticker IN ({', '.join('?' for _ in ticker_list)})"
            params += ticker_list
        if start is not None:
            sql += " AND day >= ?"
            params.append(start)
        sql += " ORDER BY ticker, day"
        with duckdb.connect() as con:
            return con.execute(sql, params).df()

    def prices(
        self,
        tickers: Iterable[str] | None = None,
        start: date | None = None,
        end: date | None = None,
        *,
        adjusted: bool = True,
        snapshot: str | None = None,
    ) -> pd.DataFrame:
        """Dagspriser ur en ögonblicksbild (standard: senaste godkända).

        `adjusted=True` ger kolumnerna adj_open, adj_high, adj_low, adj_close och
        adj_volume, justerade för alla splittar och utdelningar fram till
        ögonblicksbildens sista dag. Händelser efter `end` påverkar därför justeringen,
        precis som hos källorna.
        """
        snapshot_id = self._resolve(snapshot)
        # Justeringen kräver alla dagar efter `start`, även efter `end`.
        df = self._query(snapshot_id, tickers, start)
        df["day"] = pd.to_datetime(df["day"]).dt.date
        if adjusted and not df.empty:
            df = df.groupby("ticker", group_keys=False)[df.columns].apply(_adjust_group)
        if end is not None:
            df = df[df["day"] <= end]
        return df.reset_index(drop=True)

    def latest_day_by_ticker(self, snapshot: str | None = None) -> dict[str, date]:
        """Senaste dag per ticker, för inkrementell hämtning. Tom om sjön är tom."""
        snapshot_id = snapshot or self.current()
        if snapshot_id is None:
            return {}
        path = str(self._snapshot_dir(snapshot_id) / PRICE_FILE)
        with duckdb.connect() as con:
            rows = con.execute(
                "SELECT ticker, max(day) FROM read_parquet(?, hive_partitioning = false) "
                "GROUP BY ticker",
                [path],
            ).fetchall()
        return {str(t): d for t, d in rows}


def _merge(existing: pa.Table, incoming: pa.Table) -> pa.Table:
    """Slår ihop tabeller. Inkommande rader vinner vid samma ticker och dag."""
    if incoming.num_rows == 0:
        return existing
    with duckdb.connect() as con:
        con.register("existing", existing)
        con.register("incoming", incoming)
        relation = con.sql(
            """
            SELECT * FROM incoming
            UNION ALL
            SELECT e.* FROM existing e
            WHERE NOT EXISTS (
                SELECT 1 FROM incoming i WHERE i.ticker = e.ticker AND i.day = e.day
            )
            """
        )
        if relation is None:  # pragma: no cover (SELECT ger alltid en relation)
            msg = "sammanslagningen gav inget resultat"
            raise LakeError(msg)
        merged = relation.to_arrow_table()
    return merged.cast(SCHEMA)


def _validate(table: pa.Table) -> None:
    """Grundkrav på datan innan den skrivs."""
    with duckdb.connect() as con:
        con.register("t", table)
        dupes = con.execute(
            "SELECT ticker, day FROM t GROUP BY ticker, day HAVING count(*) > 1 LIMIT 5"
        ).fetchall()
        if dupes:
            msg = f"samma ticker och dag förekommer flera gånger: {dupes}"
            raise LakeError(msg)
        bad = con.execute(
            "SELECT ticker, day FROM t WHERE split_factor <= 0 OR div_cash < 0 "
            "OR close < 0 OR volume < 0 LIMIT 5"
        ).fetchall()
        if bad:
            msg = f"ogiltiga värden (negativa priser, volymer eller faktorer): {bad}"
            raise LakeError(msg)


def _adjust_group(group: pd.DataFrame) -> pd.DataFrame:
    """Justerar en tickers dagar (sorterade efter datum)."""
    g = group.sort_values("day").copy()
    close = g["close"].to_numpy(dtype=np.float64)
    split = g["split_factor"].to_numpy(dtype=np.float64)
    factor = cumulative_adjustment(
        event_factors(close, g["div_cash"].to_numpy(dtype=np.float64), split)
    )
    for col in ("open", "high", "low", "close"):
        g[f"adj_{col}"] = g[col].to_numpy(dtype=np.float64) * factor
    g["adj_volume"] = g["volume"].to_numpy(dtype=np.float64) * split_adjustment(split)
    return g
