"""Backups: exact and portable round trips, moving between databases, retention, the job and the command."""

from __future__ import annotations

import gzip
import json
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Column, Date, DateTime, LargeBinary, Numeric, Text, Time, Uuid

from homelab_kit.core import cli
from homelab_kit.core import db as database
from homelab_kit.core.config import AppConfig, load_config
from homelab_kit.core.lifecycle import App, shutdown, startup
from homelab_kit.features.backups import service as backups
from homelab_kit.features.notes.service import NoteIn, NotesService


def titles(app: App) -> list[str]:
    """The notes' titles, newest first."""
    with app.session() as session:
        return [note.title for note in NotesService(session).list()]


def add(app: App, *names: str) -> list[int]:
    """Add notes; returns their ids."""
    with app.session() as session:
        return [NotesService(session).add(NoteIn(title=name, body=f"{name} body")).id for name in names]


def delete(app: App, note_id: int) -> None:
    """Delete one note."""
    with app.session() as session:
        NotesService(session).delete(note_id)


def seed(app: App) -> None:
    """Notes One and Two, with a deleted Three, so the id counter (3) is above the highest row (2)."""
    _one, _two, three = add(app, "One", "Two", "Three")
    delete(app, three)


async def test_exact_sqlite_copy_round_trips(app: App) -> None:
    """A .sqlite3 snapshot brings back the rows and the id counter, whatever happened since."""
    if app.engine.dialect.name != "sqlite":
        pytest.skip("exact copies are SQLite only")
    seed(app)
    backup = backups.snapshot(app.engine, app.cfg.paths.backups)
    assert backup.path.suffix == ".sqlite3" and not backup.portable
    add(app, "Later")
    delete(app, 1)
    assert backups.restore(app.engine, backup) == database.head()
    assert titles(app) == ["Two", "One"]
    assert add(app, "Next") == [4]


async def test_portable_backup_round_trips(app: App) -> None:
    """A .jsonl.gz snapshot brings back the rows and the id counter, on SQLite or Postgres."""
    seed(app)
    backup = backups.snapshot(app.engine, app.cfg.paths.backups, portable=True)
    header = backups.read_header(backup.path)
    assert backup.portable and header["revision"] == database.head()
    # notes used 3 ids, and the audit log 4 (three adds, a delete); SQLite tracks only AUTOINCREMENT tables,
    # Postgres every serial id (the others unused).
    counters = header["counters"]
    assert (counters.pop("notes"), counters.pop("audit_log")) == (3, 4) and set(counters.values()) <= {0}
    add(app, "Later")
    delete(app, 1)
    backups.restore(app.engine, backup)
    assert titles(app) == ["Two", "One"]
    with app.session() as session:
        assert NotesService(session).get(1).body == "One body"
    assert add(app, "Next") == [4]


async def test_portable_backup_moves_sqlite_data_to_the_run_database(cfg: AppConfig, app: App,
                                                                     tmp_path: Path) -> None:
    """Data exported from a SQLite app loads into this run's database (Postgres with --postgres)."""
    source_root = tmp_path / "source"
    for folder in ("content", "packages"):
        (source_root / folder).mkdir(parents=True)
    source_cfg = load_config(source_root, use_local=False,
                             database_url=f"sqlite:///{source_root / 'var/data/source.db'}")
    source = await startup(source_cfg)
    try:
        seed(source)
        backup = backups.snapshot(source.engine, source.cfg.paths.backups, portable=True)
    finally:
        await shutdown(source)
    add(app, "Overwritten")
    backups.restore(app.engine, backup)
    assert titles(app) == ["Two", "One"]
    assert add(app, "Next") == [4]


async def test_restore_refuses_what_it_cannot_load(app: App, tmp_path: Path) -> None:
    """Not a backup, a migration this app lacks, or a SQLite copy onto Postgres: refused, database untouched."""
    add(app, "Kept")
    wrong = tmp_path / "homelab-kit-20260101T000000Z.jsonl.gz"
    with gzip.open(wrong, "wt") as out:
        out.write(json.dumps({"format": "something-else"}) + "\n")
    with pytest.raises(ValueError, match="not a version 1"):
        backups.restore(app.engine, backups.Backup.parse(wrong))
    newer = tmp_path / "homelab-kit-20260101T000001Z.jsonl.gz"
    with gzip.open(newer, "wt") as out:
        out.write(json.dumps({"format": "homelab-kit-backup", "version": 1, "revision": "9999", "counters": {}}) + "\n")
    with pytest.raises(ValueError, match="doesn't have"):
        backups.restore(app.engine, backups.Backup.parse(newer))
    if app.engine.dialect.name != "sqlite":
        copy = tmp_path / "homelab-kit-20260101T000002Z.sqlite3"
        copy.write_bytes(b"")
        with pytest.raises(ValueError, match="SQLite copy"):
            backups.restore(app.engine, backups.Backup.parse(copy))
    assert titles(app) == ["Kept"]


async def test_snapshot_names_never_collide_and_labels_are_checked(app: App) -> None:
    """Two snapshots in one second get consecutive times; a label must be kebab-case."""
    when = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)
    first = backups.snapshot(app.engine, app.cfg.paths.backups, now=when, label="before-import")
    second = backups.snapshot(app.engine, app.cfg.paths.backups, now=when, label="before-import")
    assert first.path.name.startswith("homelab-kit-20261209T120000Z-before-import.")
    assert second.path.name.startswith("homelab-kit-20261209T120001Z-before-import.")
    assert [b.path for b in backups.list_backups(app.cfg.paths.backups)] == [second.path, first.path]
    assert not list(app.cfg.paths.backups.glob(".*.partial"))
    with pytest.raises(ValueError, match="label"):
        backups.snapshot(app.engine, app.cfg.paths.backups, label="Not OK")


def test_prune_keeps_newest_per_day_and_week_and_nothing_else_is_touched(tmp_path: Path) -> None:
    """Retention keeps the newest, the newest per day for N days, per ISO week for M weeks; other files stay."""
    stamps = ["20261209T180000Z", "20261209T060000Z",   # Wed, week 50: newest of the day, then older that day
              "20261208T120000Z",                       # Tue, week 50
              "20261207T120000Z",                       # Mon, week 50
              "20261203T120000Z", "20261201T120000Z",   # week 49: Thu (newest of the week), Tue
              "20261124T120000Z",                       # week 48
              "20261117T120000Z"]                       # week 47
    for stamp in stamps:
        (tmp_path / f"homelab-kit-{stamp}.sqlite3").touch()
    strangers = [tmp_path / "notes.txt", tmp_path / "homelab-kit-latest.sqlite3", tmp_path / "other-20261101T000000Z.sqlite3"]
    for path in strangers:
        path.touch()
    removed = backups.prune(tmp_path, keep_daily=2, keep_weekly=3)
    kept = sorted(p.name for p in tmp_path.glob("homelab-kit-2*"))
    assert kept == sorted(f"homelab-kit-{s}.sqlite3" for s in
                          ["20261209T180000Z", "20261208T120000Z", "20261203T120000Z", "20261124T120000Z"])
    assert len(removed) == 4 and all(path.exists() for path in strangers)
    assert backups.prune(tmp_path, keep_daily=0, keep_weekly=0) != [] and len(backups.list_backups(tmp_path)) == 1


async def test_job_snapshots_and_prunes(app: App) -> None:
    """The worker's job writes a backup and applies the retention rule."""
    old = app.cfg.paths.backups / "homelab-kit-20200101T000000Z.sqlite3"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.touch()
    app.cfg.backups.keep_weekly = 1
    app.cfg.backups.keep_daily = 1
    name = await app.jobs.run("backups.snapshot")
    assert (app.cfg.paths.backups / name).is_file()
    assert not old.exists()


def test_values_survive_the_portable_format() -> None:
    """Dates, times, bytes, decimals and UUIDs come back as the types their columns store."""
    cases = [(DateTime(), datetime(2026, 12, 9, 12, 30, tzinfo=UTC)), (Date(), date(2026, 12, 9)),
             (Time(), time(8, 15)), (LargeBinary(), b"\x00\xffbytes"), (Numeric(), Decimal("12.50")),
             (Uuid(), UUID("12345678-1234-5678-1234-567812345678")), (Text(), "plain")]
    for kind, value in cases:
        written = json.loads(json.dumps(value, default=backups.encode))
        assert backups.decoder(Column("c", kind))(written) == value
        assert backups.decoder(Column("c", kind))(None) is None


def test_cli_backup_list_and_restore_guard(cfg: AppConfig, monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    """``homelab_kit backup``: now and list work; restore refuses while the API answers, and --force saves first."""
    monkeypatch.setenv("HOMELAB_KIT_ROOT", str(cfg.paths.root))
    monkeypatch.setenv("HOMELAB_KIT_USE_LOCAL_CONFIG", "false")
    assert cli.main(["db", "upgrade"]) == 0
    assert cli.main(["backup", "now", "--label", "first"]) == 0
    name = backups.list_backups(cfg.paths.backups)[0].path.name
    monkeypatch.setattr(backups, "api_running", lambda _cfg: True)
    assert cli.main(["backup", "restore", name]) == 1
    assert "stop it first" in capsys.readouterr().out
    assert cli.main(["backup", "restore", name, "--force"]) == 0
    assert any(b.label == "pre-restore" for b in backups.list_backups(cfg.paths.backups))
    assert cli.main(["backup", "restore", "homelab-kit-19990101T000000Z.sqlite3"]) == 1
    assert cli.main(["backup", "list"]) == 0
    assert "2 backup(s)" in capsys.readouterr().out
