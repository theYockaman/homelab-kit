"""Database backups: snapshots in ``var/backups``, a retention rule, and restore.

Two formats, both named ``homelab-kit-<UTC time>[-<label>].<ext>``:

- ``.sqlite3`` - SQLite's online backup API: an exact copy, taken while the app runs. SQLite only, and the default
  there.
- ``.jsonl.gz`` - a portable export: one header line (format, migration revision, id counters), then one JSON line
  per row, every table in dependency order. The default on Postgres. It restores onto SQLite or Postgres, so it
  also moves an app's data from one to the other.

Restore replaces the whole database. ``homelab_kit backup restore`` takes a ``pre-restore`` snapshot first and refuses
while the API answers, unless forced. Only files named like a backup are ever listed, pruned or restored.
"""

from __future__ import annotations

import base64
import gzip
import json
import re
import sqlite3
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from alembic.script import ScriptDirectory
from sqlalchemy import Column, Connection, Engine, MetaData, Table, func, select, text

from homelab_kit.core import db as database
from homelab_kit.core.config import AppConfig

FORMAT = "homelab-kit-backup"
VERSION = 1
STAMP = "%Y%m%dT%H%M%SZ"
NAME = re.compile(r"^homelab-kit-(\d{8}T\d{6}Z)(?:-([a-z0-9-]+))?\.(sqlite3|jsonl\.gz)$")
LABEL = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
BATCH = 1000


@dataclass(frozen=True)
class Backup:
    """One backup file."""

    path: Path
    taken: datetime
    label: str | None
    portable: bool

    @classmethod
    def parse(cls, path: Path) -> Backup | None:
        """The backup ``path`` names, or None for any other file."""
        match = NAME.match(path.name)
        if not match or not path.is_file():
            return None
        taken = datetime.strptime(match.group(1), STAMP).replace(tzinfo=UTC)
        return cls(path, taken, match.group(2), match.group(3) == "jsonl.gz")

    @property
    def size(self) -> int:
        """The file's size in bytes."""
        return self.path.stat().st_size


def list_backups(folder: Path) -> list[Backup]:
    """Every backup in ``folder``, newest first."""
    found = [backup for path in folder.glob("homelab-kit-*") if (backup := Backup.parse(path))]
    return sorted(found, key=lambda backup: (backup.taken, backup.path.name), reverse=True)


def snapshot(engine: Engine, folder: Path, *, portable: bool = False, label: str | None = None,
             now: datetime | None = None) -> Backup:
    """Back the database up into ``folder``; portable on Postgres or when asked, else an exact SQLite copy."""
    if label is not None and not LABEL.match(label):
        raise ValueError(f"label {label!r} must be lowercase letters, digits and hyphens")
    portable = portable or engine.dialect.name != "sqlite"
    folder.mkdir(parents=True, exist_ok=True)
    taken = (now or datetime.now(UTC)).replace(microsecond=0)
    suffix = "jsonl.gz" if portable else "sqlite3"
    while True:  # two snapshots in one second get consecutive times, never one overwriting the other
        name = f"homelab-kit-{taken.strftime(STAMP)}{f'-{label}' if label else ''}.{suffix}"
        target = folder / name
        if not target.exists():
            break
        taken += timedelta(seconds=1)
    partial = target.with_name(f".{name}.partial")
    if portable:
        export(engine, partial, taken)
    else:
        copy_sqlite(sqlite_path(engine), partial)
    partial.replace(target)
    backup = Backup.parse(target)
    assert backup is not None
    return backup


def prune(folder: Path, keep_daily: int, keep_weekly: int) -> list[Path]:
    """Delete the backups the retention rule doesn't keep; returns what was deleted.

    Kept: the newest backup, the newest of each of the last ``keep_daily`` days that have one, and the newest of each
    of the last ``keep_weekly`` ISO weeks that have one. Files not named like a backup are never touched.
    """
    backups = list_backups(folder)
    keep = set(backups[:1])
    days: list[date] = []
    weeks: list[tuple[int, int]] = []
    for backup in backups:  # newest first, so the first one seen for a day or week is its newest
        day, week = backup.taken.date(), backup.taken.isocalendar()[:2]
        if day not in days and len(days) < keep_daily:
            days.append(day)
            keep.add(backup)
        if week not in weeks and len(weeks) < keep_weekly:
            weeks.append(week)
            keep.add(backup)
    removed = [backup.path for backup in backups if backup not in keep]
    for path in removed:
        path.unlink()
    return removed


def restore(engine: Engine, backup: Backup) -> str | None:
    """Replace the database with ``backup``, then migrate it to the latest revision; returns that revision."""
    if backup.portable:
        load(engine, backup.path)
    else:
        if engine.dialect.name != "sqlite":
            raise ValueError(f"{backup.path.name} is a SQLite copy; restore a .jsonl.gz backup onto Postgres")
        engine.dispose()  # no pooled connection may hold the old database open
        copy_sqlite(backup.path, sqlite_path(engine))
    database.upgrade(engine)
    return database.current(engine)


def api_running(cfg: AppConfig) -> bool:
    """Whether an API answers on the configured host and port (restore refuses then, unless forced)."""
    host = "127.0.0.1" if cfg.api_host in {"0.0.0.0", "::", ""} else cfg.api_host
    try:
        with urllib.request.urlopen(f"http://{host}:{cfg.api_port}/livez", timeout=1):
            return True
    except OSError:
        return False


def copy_sqlite(source: Path, target: Path) -> None:
    """Copy one SQLite database into another with the online backup API (consistent even while in use)."""
    with closing(sqlite3.connect(source)) as reading, closing(sqlite3.connect(target)) as writing:
        reading.backup(writing)


def sqlite_path(engine: Engine) -> Path:
    """The SQLite file behind ``engine``."""
    if engine.dialect.name != "sqlite" or not engine.url.database or engine.url.database == ":memory:":
        raise ValueError("an exact copy needs a SQLite file database")
    return Path(engine.url.database)


# The portable format.

def encode(value: Any) -> Any:
    """A JSON-safe form of a column value that ``json`` can't write itself."""
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, bytes | memoryview):
        return base64.b64encode(bytes(value)).decode()
    if isinstance(value, Decimal | UUID):
        return str(value)
    raise TypeError(f"can't back up a {type(value).__name__} value")


def decoder(column: Column[Any]) -> Callable[[Any], Any]:
    """Turn a value ``encode`` wrote back into what ``column`` stores."""
    try:
        kind = column.type.python_type
    except NotImplementedError:
        return lambda value: value
    parse: dict[type, Callable[[str], Any]] = {
        datetime: datetime.fromisoformat, date: date.fromisoformat, time: time.fromisoformat,
        bytes: base64.b64decode, Decimal: Decimal, UUID: UUID,
    }
    convert = parse.get(kind)
    if convert is None:
        return lambda value: value
    return lambda value: convert(value) if isinstance(value, str) else value


def id_column(table: Table) -> Column[Any] | None:
    """The single integer primary key whose counter a backup keeps, if the table has one."""
    keys = list(table.primary_key.columns)
    if len(keys) != 1:
        return None
    try:
        return keys[0] if keys[0].type.python_type is int else None
    except NotImplementedError:
        return None


def read_counter(connection: Connection, table: Table) -> int | None:
    """The last id the table handed out (deleted rows included), where the database tracks one."""
    column = id_column(table)
    if column is None:
        return None
    if connection.dialect.name == "postgresql":
        sequence = serial_sequence(connection, table, column)
        if sequence is None:
            return None
        last, called = connection.execute(text(f"SELECT last_value, is_called FROM {sequence}")).one()
        return int(last) if called else int(last) - 1
    if connection.dialect.name == "sqlite" and sqlite_sequence(connection):
        seq = connection.scalar(text("SELECT seq FROM sqlite_sequence WHERE name = :t"), {"t": table.name})
        return int(seq) if seq is not None else None
    return None


def write_counter(connection: Connection, table: Table, last: int) -> None:
    """Make the table's next id ``last + 1`` (never lower than its highest row)."""
    column = id_column(table)
    if column is None:
        return
    last = max(last, connection.scalar(select(func.coalesce(func.max(column), 0))) or 0)
    if connection.dialect.name == "postgresql":
        sequence = serial_sequence(connection, table, column)
        if sequence is not None:
            connection.execute(text("SELECT setval(:s, :v, :called)"),
                               {"s": sequence, "v": max(last, 1), "called": last > 0})
    elif connection.dialect.name == "sqlite" and sqlite_sequence(connection):
        connection.execute(text("DELETE FROM sqlite_sequence WHERE name = :t"), {"t": table.name})
        connection.execute(text("INSERT INTO sqlite_sequence (name, seq) VALUES (:t, :v)"),
                           {"t": table.name, "v": last})


def serial_sequence(connection: Connection, table: Table, column: Column[Any]) -> str | None:
    """The Postgres sequence that numbers ``column``, if any."""
    return connection.scalar(text("SELECT pg_get_serial_sequence(:t, :c)"), {"t": table.name, "c": column.name})


def sqlite_sequence(connection: Connection) -> bool:
    """Whether this SQLite database has AUTOINCREMENT counters."""
    return connection.scalar(text("SELECT count(*) FROM sqlite_master WHERE name = 'sqlite_sequence'")) == 1


def export(engine: Engine, target: Path, taken: datetime) -> None:
    """Write the portable backup of a fully migrated database to ``target``."""
    database.load_models()
    revision = database.current(engine)
    if revision != database.head():
        raise RuntimeError(f"the database is on {revision}, not {database.head()}: run homelab_kit db upgrade first")
    tables = database.Base.metadata.sorted_tables
    with engine.connect() as connection, gzip.open(target, "wt", encoding="utf-8") as out:
        counters = {t.name: n for t in tables if (n := read_counter(connection, t)) is not None}
        header = {"format": FORMAT, "version": VERSION, "revision": revision, "dialect": engine.dialect.name,
                  "taken": taken.isoformat(), "tables": [t.name for t in tables], "counters": counters}
        out.write(json.dumps(header) + "\n")
        for table in tables:
            rows = connection.execution_options(yield_per=BATCH).execute(select(table)).mappings()
            for row in rows:
                out.write(json.dumps({"table": table.name, "row": dict(row)}, default=encode) + "\n")


def read_header(path: Path) -> dict[str, Any]:
    """A portable backup's header line, checked."""
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        header = json.loads(lines.readline())
    if header.get("format") != FORMAT or header.get("version") != VERSION:
        raise ValueError(f"{path.name} is not a version {VERSION} {FORMAT} file")
    return header


def rows_of(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """Every (table, row) in a portable backup, in the order written."""
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        lines.readline()
        for line in lines:
            item = json.loads(line)
            yield item["table"], item["row"]


def load(engine: Engine, path: Path) -> None:
    """Empty the database, migrate it to the backup's revision, and load the backup's rows and id counters."""
    header = read_header(path)
    revision = header["revision"]
    scripts = ScriptDirectory.from_config(database.alembic_config())
    if revision is not None and revision not in {script.revision for script in scripts.walk_revisions()}:
        raise ValueError(f"{path.name} is at migration {revision}, which this version of the app doesn't have")
    with engine.begin() as connection:
        everything = MetaData()
        everything.reflect(connection)
        everything.drop_all(connection)
    if revision is not None:
        database.upgrade(engine, revision)
    with engine.begin() as connection:
        tables = MetaData()
        tables.reflect(connection)
        decoders = {name: {c.name: decoder(c) for c in table.columns} for name, table in tables.tables.items()}
        batch: list[dict[str, Any]] = []
        current: str | None = None
        for name, row in rows_of(path):
            if name != current or len(batch) >= BATCH:
                if batch and current:
                    connection.execute(tables.tables[current].insert(), batch)
                batch, current = [], name
            batch.append({key: decoders[name][key](value) for key, value in row.items()})
        if batch and current:
            connection.execute(tables.tables[current].insert(), batch)
        for name, last in header["counters"].items():
            if name in tables.tables:
                write_counter(connection, tables.tables[name], last)
