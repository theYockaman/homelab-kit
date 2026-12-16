"""REST routes for the task catalog (``/api/tasks``) and runs (``/api/runs``). Anyone signed in can read; only
admins start or stop runs. A real run needs ``confirm: "yes"``; deleting data needs the host's name."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.lifecycle import App
from homelab_kit.core.web import DATABASE, current_app
from homelab_kit.features.hosts import access
from homelab_kit.features.tasks import catalog
from homelab_kit.features.tasks.catalog.base import Action, Port
from homelab_kit.features.tasks.runner import TaskState, runner, statuses
from homelab_kit.features.tasks.service import FINISHED, LogLine, Run, RunIn, RunsService
from homelab_kit.features.users.auth import ADMIN, CURRENT_ACTOR, CURRENT_USER
from homelab_kit.remote.facts import Facts
from homelab_kit.remote.shell import ShellError

tasks_router = APIRouter(prefix="/api/tasks", tags=["tasks"], dependencies=[CURRENT_USER])
runs_router = APIRouter(prefix="/api/runs", tags=["runs"], dependencies=[CURRENT_USER])
routers = [tasks_router, runs_router]


class TaskInfo(BaseModel):
    """A task in the catalog."""

    id: str
    title: str
    group: str
    summary: str
    notes: str
    ports: list[Port]
    actions: list[Action]


class HostStatus(BaseModel):
    """Every task's status on one host."""

    facts: Facts
    tasks: list[TaskState]


def service(session: Session = DATABASE, actor: Actor = CURRENT_ACTOR) -> RunsService:
    return RunsService(session, actor)


def describe(task: catalog.Task) -> TaskInfo:
    return TaskInfo(id=task.id, title=task.title, group=task.group, summary=task.summary, notes=task.notes,
                    ports=list(task.ports), actions=task.actions())


@tasks_router.get("")
def list_tasks() -> list[TaskInfo]:
    """Every task, grouped System, Media, Files, Network."""
    order = {group: index for index, group in enumerate(catalog.GROUPS)}
    return [describe(task) for task in sorted(catalog.TASKS.values(), key=lambda t: (order.get(t.group, 99), t.title))]


@tasks_router.get("/{task_id}")
def get_task(task_id: str) -> TaskInfo:
    """One task."""
    if task_id not in catalog.TASKS:
        raise HTTPException(status_code=404, detail="No such task")
    return describe(catalog.get(task_id))


@tasks_router.get("/status/{host_id}")
async def host_status(host_id: int, app: App = Depends(current_app),
                      task: list[str] | None = Query(default=None)) -> HostStatus:
    """Which tasks are installed and running on a host (read-only; one SSH connection)."""
    unknown = [t for t in task or [] if t not in catalog.TASKS]
    if unknown:
        raise HTTPException(status_code=404, detail=f"No such task: {', '.join(unknown)}")
    try:
        facts, found = await statuses(app, host_id, task)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ShellError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return HostStatus(facts=facts, tasks=found)


def readable(exc: ValidationError) -> str:
    """Pydantic's errors as one sentence per field."""
    parts = []
    for error in exc.errors():
        where = ".".join(str(p) for p in error["loc"]) or "parameters"
        parts.append(f"{where}: {error['msg']}")
    return "; ".join(parts)


@runs_router.post("", status_code=201, dependencies=[ADMIN])
async def start_run(body: RunIn, runs: RunsService = Depends(service), app: App = Depends(current_app)) -> Run:
    """Start a task action on a host. Dry runs (the default) only check and report."""
    if body.task_id not in catalog.TASKS:
        raise HTTPException(status_code=404, detail="No such task")
    task = catalog.get(body.task_id)
    try:
        model = task.params_model(body.action)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        params = model.model_validate(body.params)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=readable(exc)) from exc
    host = access.hosts(app, runs.session).get(body.host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="No such host")
    if not host.trusted:
        raise HTTPException(status_code=409, detail="Trust this host's key first")
    delete_data = body.delete_data and not body.dry_run
    if not body.dry_run and body.confirm not in ("yes", host.name):
        raise HTTPException(status_code=409, detail="A real run changes the host: send confirm \"yes\"")
    if delete_data and body.confirm != host.name:
        raise HTTPException(status_code=409, detail=f"Deleting data needs the host's name ({host.name}) as confirm")
    run = runs.create(host.id, host.name, task.id, body.action, params, dry_run=body.dry_run,
                      delete_data=delete_data)
    runner(app).start(run.id, host.id, task.id, body.action, params, dry_run=body.dry_run, delete_data=delete_data)
    return run


@runs_router.get("")
def list_runs(host_id: int | None = None, task_id: str | None = None, limit: int = 50,
              runs: RunsService = Depends(service)) -> list[Run]:
    """Recent runs, newest first."""
    return runs.list(host_id=host_id, task_id=task_id, limit=limit)


@runs_router.get("/{run_id}")
def get_run(run_id: int, runs: RunsService = Depends(service)) -> Run:
    """One run."""
    found = runs.get(run_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No such run")
    return found


@runs_router.get("/{run_id}/log")
def run_log(run_id: int, after: int = 0, runs: RunsService = Depends(service)) -> list[LogLine]:
    """Log lines after ``seq`` ``after`` (poll with the last seq you have)."""
    if runs.get(run_id) is None:
        raise HTTPException(status_code=404, detail="No such run")
    return runs.log(run_id, after)


@runs_router.post("/{run_id}/cancel", dependencies=[ADMIN])
def cancel_run(run_id: int, runs: RunsService = Depends(service), app: App = Depends(current_app)) -> dict[str, Any]:
    """Stop a queued or running run. Steps already done stay done."""
    found = runs.get(run_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No such run")
    if found.status in FINISHED:
        return {"cancelled": False, "status": found.status}
    return {"cancelled": runner(app).cancel(run_id), "status": found.status}
