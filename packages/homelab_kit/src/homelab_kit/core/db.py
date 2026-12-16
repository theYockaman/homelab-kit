"""The database: SQLAlchemy 2 models, migrated by Alembic. SQLite in ``var/data/homelab_kit.db`` by default, or Postgres
when ``database_url`` is set (``postgresql+psycopg://...``).

Each feature's ``models.py`` declares its tables as typed models on ``Base``. A change to a table is a migration
in ``homelab_kit/migrations/versions/`` (``homelab_kit db revision -m "..."`` writes one from the models), never an edit to a
migration that has shipped. ``upgrade`` runs at every start, so every database is on the latest revision.

A session is never shared between requests or jobs: each opens its own with ``App.session()`` (routes get one from
``Depends(database)``), and it is closed when the block ends. The engine's pool hands each session its own
connection; one connection used from several threads at once mixes up results and can crash the process.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
# Connections the engine keeps open, and extra ones it may open under load. Requests never wait inside a worker
# thread for one: the API's ``DATABASE`` dependency admits at most ``POOL_LIMIT`` requests at a time.
POOL_SIZE = 5
MAX_OVERFLOW = 10
POOL_LIMIT = POOL_SIZE + MAX_OVERFLOW


def utc_now(offset: timedelta = timedelta(0)) -> str:
    """UTC time (plus ``offset``) as ``2026-12-09T20:15:00Z``. Stored as text, these sort and compare in time order."""
    return (datetime.now(UTC) + offset).strftime("%Y-%m-%dT%H:%M:%SZ")


class Base(DeclarativeBase):
    """What every feature's models inherit. Its metadata is what migrations are compared against."""


def make_engine(url: str) -> Engine:
    """An engine for ``url``. SQLite gets its folder created, WAL mode, foreign keys and a 5 second busy wait.

    ``check_same_thread=False`` only lets FastAPI open a request's session on one thread and close it on another;
    each connection still serves one session at a time.
    """
    pool = {"pool_size": POOL_SIZE, "max_overflow": MAX_OVERFLOW}
    if not url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True, **pool)
    database = url.split("///", 1)[-1]
    if database and database != ":memory:":
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 5.0}, **pool)
    event.listen(engine, "connect", sqlite_pragmas)
    return engine


def sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
    """Turn on WAL mode and foreign keys for every new SQLite connection."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def ping(engine: Engine) -> None:
    """Run ``SELECT 1``; raises when the database can't be reached."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def load_models() -> int:
    """Import every feature's models onto ``Base``; returns how many tables there are."""
    from homelab_kit.features import feature_modules

    feature_modules("models")
    return len(Base.metadata.tables)


def alembic_config(directory: Path = MIGRATIONS) -> Config:
    """An Alembic config for the migrations in ``directory``; there is no ``alembic.ini``."""
    config = Config()
    config.set_main_option("script_location", str(directory))
    config.set_main_option("file_template", "%%(rev)s_%%(slug)s")
    return config


def upgrade(engine: Engine, revision: str = "head", directory: Path = MIGRATIONS) -> None:
    """Migrate the database to ``revision`` (the latest by default)."""
    config = alembic_config(directory)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


def current(engine: Engine) -> str | None:
    """The revision the database is on, or None before the first migration."""
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def head(directory: Path = MIGRATIONS) -> str | None:
    """The latest revision in ``directory``."""
    return ScriptDirectory.from_config(alembic_config(directory)).get_current_head()


def differences(engine: Engine) -> list[Any]:
    """What the models declare that the database lacks (or the reverse); empty when they match."""
    load_models()
    with engine.connect() as connection:
        return compare_metadata(MigrationContext.configure(connection), Base.metadata)


def next_revision_id(directory: Path = MIGRATIONS) -> str:
    """The next four-digit revision id after the highest one in ``directory``."""
    numbers = [int(match.group(1)) for path in (directory / "versions").glob("*.py")
               if (match := re.match(r"(\d{4})_", path.name))]
    return f"{max(numbers, default=0) + 1:04d}"


def revision(engine: Engine, message: str, *, empty: bool = False, directory: Path = MIGRATIONS) -> Path:
    """Write the next migration, generated from the models unless ``empty``; returns its file.

    The database must be on the latest revision first, so the new migration holds only the new changes.
    """
    load_models()
    config = alembic_config(directory)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        script = command.revision(config, message=message, autogenerate=not empty,
                                  rev_id=next_revision_id(directory))
    assert script is not None and not isinstance(script, list)
    return Path(script.path)
