"""Start and stop the app the same way in every process (API, worker, tests)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from homelab_kit.core import db as database
from homelab_kit.core.config import AppConfig, get_config
from homelab_kit.core.jobs import Jobs
from homelab_kit.core.logging import configure, get_logger
from homelab_kit.features import register_jobs

log = get_logger("lifecycle")


@dataclass
class App:
    """Everything a running process shares. The engine is shared; sessions never are."""

    cfg: AppConfig
    engine: Engine
    jobs: Jobs = field(default_factory=Jobs)
    sessions: sessionmaker[Session] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Make the session factory; objects stay readable after a commit."""
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """A database session of its own for one request, job or command, closed when the block ends."""
        with self.sessions() as session:
            yield session


async def startup(cfg: AppConfig | None = None, *, migrate: bool = True) -> App:
    """Create folders, migrate the database to the latest revision, and register every feature's jobs."""
    cfg = cfg or get_config()
    paths = cfg.paths.ensure()
    configure(cfg.log_level, paths.logs / "homelab_kit.jsonl")
    engine = database.make_engine(cfg.db_url)
    database.load_models()
    if migrate:
        database.upgrade(engine)
    app = App(cfg=cfg, engine=engine)
    register_jobs(app)
    log.info("app.started", env=cfg.env, jobs=len(app.jobs.kinds()), revision=database.current(engine))
    return app


async def shutdown(app: App) -> None:
    """Close the engine's pooled connections."""
    app.engine.dispose()
    log.info("app.stopped")
