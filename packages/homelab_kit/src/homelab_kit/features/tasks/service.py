"""Runs: record them, read them and their logs. ``runner.py`` executes them."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.db import utc_now
from homelab_kit.features.audit.service import record
from homelab_kit.features.tasks.catalog.base import public_params
from homelab_kit.features.tasks.models import RunLogRow, RunRow

FINISHED = ("succeeded", "failed", "cancelled")


class RunIn(BaseModel):
    """What a caller sends to start a run."""

    host_id: int
    task_id: str
    action: str = "install"
    params: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = True
    delete_data: bool = False
    confirm: str = ""           # a real run needs "yes"; deleting data needs the host's name


class Run(BaseModel):
    """A run, as the API shows it."""

    id: int
    host_id: int | None
    host_name: str
    task_id: str
    action: str
    params: dict[str, Any]
    dry_run: bool
    delete_data: bool
    status: str
    summary: str
    error: str | None
    created_by: str
    created_at: str
    started_at: str | None
    finished_at: str | None


class LogLine(BaseModel):
    """One log line."""

    seq: int
    at: str
    level: str
    text: str


def to_run(row: RunRow) -> Run:
    """The API's view of a row."""
    return Run(id=row.id, host_id=row.host_id, host_name=row.host_name, task_id=row.task_id, action=row.action,
               params=json.loads(row.params_json or "{}"), dry_run=row.dry_run, delete_data=row.delete_data,
               status=row.status, summary=row.summary, error=row.error, created_by=row.created_by,
               created_at=row.created_at, started_at=row.started_at, finished_at=row.finished_at)


class RunsService:
    """Runs on the caller's session."""

    def __init__(self, session: Session, actor: Actor | None = None):
        self.session = session
        self.actor = actor or Actor.system("app")

    def create(self, host_id: int, host_name: str, task_id: str, action: str, params: BaseModel, *,
               dry_run: bool, delete_data: bool) -> Run:
        """Record a queued run (secret parameters masked) and audit real runs."""
        row = RunRow(host_id=host_id, host_name=host_name, task_id=task_id, action=action,
                     params_json=json.dumps(public_params(params)), dry_run=dry_run, delete_data=delete_data,
                     created_by=self.actor.name)
        self.session.add(row)
        self.session.flush()
        if not dry_run:
            label = f"{task_id} {action} on {host_name}" + (" (delete data)" if delete_data else "")
            record(self.session, self.actor, "run", row.id, "started", label, {})
        self.session.commit()
        return to_run(row)

    def get(self, run_id: int) -> Run | None:
        row = self.session.get(RunRow, run_id)
        return to_run(row) if row else None

    def list(self, *, host_id: int | None = None, task_id: str | None = None, limit: int = 50) -> list[Run]:
        """Newest first."""
        query = select(RunRow).order_by(RunRow.id.desc()).limit(max(1, min(limit, 500)))
        if host_id is not None:
            query = query.where(RunRow.host_id == host_id)
        if task_id is not None:
            query = query.where(RunRow.task_id == task_id)
        return [to_run(row) for row in self.session.scalars(query)]

    def log(self, run_id: int, after: int = 0, limit: int = 2000) -> list[LogLine]:
        """Log lines with ``seq`` greater than ``after``."""
        rows = self.session.scalars(select(RunLogRow).where(RunLogRow.run_id == run_id, RunLogRow.seq > after)
                                    .order_by(RunLogRow.seq).limit(limit))
        return [LogLine(seq=row.seq, at=row.at, level=row.level, text=row.text) for row in rows]

    def start(self, run_id: int) -> None:
        self.session.execute(update(RunRow).where(RunRow.id == run_id)
                             .values(status="running", started_at=utc_now()))
        self.session.commit()

    def finish(self, run_id: int, status: str, summary: str = "", error: str | None = None) -> None:
        self.session.execute(update(RunRow).where(RunRow.id == run_id)
                             .values(status=status, summary=summary, error=error, finished_at=utc_now()))
        self.session.commit()

    def append(self, run_id: int, lines: list[tuple[int, str, str, str]]) -> None:
        """Store log lines: (seq, at, level, text)."""
        self.session.add_all(RunLogRow(run_id=run_id, seq=seq, at=at, level=level, text=text)
                             for seq, at, level, text in lines)
        self.session.commit()

    def interrupt_unfinished(self) -> int:
        """Mark runs left queued or running by a stopped process as failed."""
        result = self.session.execute(update(RunRow).where(RunRow.status.in_(("queued", "running")))
                                      .values(status="failed", error="Interrupted: the app stopped during the run",
                                              finished_at=utc_now()))
        self.session.commit()
        return result.rowcount or 0
