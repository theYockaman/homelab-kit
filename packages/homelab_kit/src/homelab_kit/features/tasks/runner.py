"""Executing runs in the API process: one at a time per host, logs written as they happen, cancellable.

A run connects, gathers facts, refuses hosts that aren't Ubuntu or Debian, builds the task's steps for those
facts, and executes them (``homelab_kit.remote.steps.execute``). Secret parameter values are kept in memory only
for the run and are replaced with ``***`` in every log line.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import TYPE_CHECKING

from pydantic import BaseModel

from homelab_kit.core.db import utc_now
from homelab_kit.core.logging import get_logger
from homelab_kit.features.hosts import access
from homelab_kit.features.tasks import catalog
from homelab_kit.features.tasks.catalog.base import Status, secrets_in
from homelab_kit.features.tasks.service import RunsService
from homelab_kit.remote.facts import Facts, gather
from homelab_kit.remote.shell import Redactor, ShellError
from homelab_kit.remote.steps import Context, StepFailed, execute

if TYPE_CHECKING:
    from homelab_kit.core.lifecycle import App

log = get_logger("runs")


class LogWriter:
    """Buffers log lines and writes them in small batches."""

    def __init__(self, app: App, run_id: int, redact: Redactor) -> None:
        self.app = app
        self.run_id = run_id
        self.redact = redact
        self.seq = 0
        self.pending: list[tuple[int, str, str, str]] = []

    def __call__(self, level: str, text: str) -> None:
        for line in (self.redact(text).splitlines() or [""]):
            self.seq += 1
            self.pending.append((self.seq, utc_now(), level, line[:4000]))
        if len(self.pending) >= 50:
            self.flush()

    def flush(self) -> None:
        if not self.pending:
            return
        lines, self.pending = self.pending, []
        with self.app.session() as session:
            RunsService(session).append(self.run_id, lines)


class Runner:
    """The runs this API process is executing."""

    def __init__(self, app: App) -> None:
        self.app = app
        self.tasks: dict[int, asyncio.Task[None]] = {}
        self.locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    def start(self, run_id: int, host_id: int, task_id: str, action: str, params: BaseModel, *, dry_run: bool,
              delete_data: bool) -> None:
        """Queue a recorded run."""
        coro = self.execute(run_id, host_id, task_id, action, params, dry_run=dry_run, delete_data=delete_data)
        task = asyncio.get_running_loop().create_task(coro, name=f"run-{run_id}")
        self.tasks[run_id] = task
        task.add_done_callback(lambda _t: self.tasks.pop(run_id, None))

    def cancel(self, run_id: int) -> bool:
        """Stop a queued or running run; False when it isn't running here."""
        task = self.tasks.get(run_id)
        if task is None:
            return False
        task.cancel()
        return True

    async def wait(self, run_id: int) -> None:
        """Wait for a run to finish (tests, and the CLI's ``--wait``)."""
        task = self.tasks.get(run_id)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def execute(self, run_id: int, host_id: int, task_id: str, action: str, params: BaseModel, *,
                      dry_run: bool, delete_data: bool) -> None:
        redact = Redactor(secrets_in(params))
        write = LogWriter(self.app, run_id, redact)
        task = catalog.get(task_id)
        shell = None
        flusher: asyncio.Task[None] | None = None
        status, summary, error = "failed", "", None
        try:
            async with self.locks[host_id]:
                with self.app.session() as session:
                    RunsService(session).start(run_id)

                async def flush_regularly() -> None:
                    while True:
                        await asyncio.sleep(0.5)
                        write.flush()

                flusher = asyncio.get_running_loop().create_task(flush_regularly())
                mode = "Dry run: nothing will change" if dry_run else "Running"
                write("info", f"{mode}. {task.title}: {action}.")
                shell = await access.open_shell(self.app, host_id)
                facts = await gather(shell)
                write("info", f"Connected: {facts.os_name} ({facts.arch}), kernel {facts.kernel}")
                if not facts.supported:
                    raise StepFailed(f"Setup tasks need Ubuntu or Debian with apt; this host runs {facts.os_name}")
                steps = task.steps(action, params, facts)

                async def reconnect(address: str):  # noqa: ANN202
                    return await access.open_shell(self.app, host_id, address=address)

                ctx = Context(shell=shell, facts=facts, log=write, dry_run=dry_run, redact=redact,
                              reconnect=reconnect)
                outcome = await execute(ctx, steps, allow_destructive=delete_data)
                shell = ctx.shell
                if "new_address" in ctx.notes:
                    with self.app.session() as session:
                        access.hosts(self.app, session).set_address(host_id, ctx.notes["new_address"])
                summary = outcome.summary(dry_run)
                status = "succeeded"
                write("ok", f"Finished: {summary}.")
        except asyncio.CancelledError:
            status, error = "cancelled", "Stopped by a user"
            write("warn", "Stopped. Steps already done stay done; run it again to finish.")
        except (StepFailed, ShellError, LookupError, ValueError) as exc:
            error = redact(str(exc))
            write("error", error)
        except Exception as exc:  # noqa: BLE001 - a bug must still end the run, not leave it "running"
            log.exception("run.crashed", run_id=run_id)
            error = redact(f"Unexpected error: {exc}")
            write("error", error)
        finally:
            if flusher is not None:
                flusher.cancel()
            if shell is not None:
                try:
                    await shell.close()
                except Exception:  # noqa: BLE001
                    pass
            write.flush()
            with self.app.session() as session:
                RunsService(session).finish(run_id, status, summary, error)
            log.info("run.finished", run_id=run_id, status=status)


def runner(app: App) -> Runner:
    """This process's runner. The first call also fails runs an earlier process left unfinished."""
    existing = getattr(app, "_runner", None)
    if existing is None:
        with app.session() as session:
            stale = RunsService(session).interrupt_unfinished()
        if stale:
            log.warning("runs.interrupted", count=stale)
        existing = Runner(app)
        app._runner = existing  # type: ignore[attr-defined]
    return existing


class TaskState(BaseModel):
    """One task's status on a host."""

    task_id: str
    status: Status | None
    error: str | None = None


async def statuses(app: App, host_id: int, task_ids: list[str] | None = None) -> tuple[Facts, list[TaskState]]:
    """Every task's status on a host, over one connection (read-only)."""
    shell = await access.open_shell(app, host_id)
    try:
        facts = await gather(shell)
        ctx = Context(shell=shell, facts=facts, log=lambda _level, _text: None)
        found = []
        for task_id in task_ids or list(catalog.TASKS):
            task = catalog.get(task_id)
            try:
                found.append(TaskState(task_id=task_id, status=await task.status(ctx)))
            except (ShellError, StepFailed) as exc:
                found.append(TaskState(task_id=task_id, status=None, error=str(exc)))
        return facts, found
    finally:
        await shell.close()
