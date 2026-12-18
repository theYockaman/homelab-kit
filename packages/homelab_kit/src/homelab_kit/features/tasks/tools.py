"""Tasks for AI clients (MCP): what can be installed, past runs and their logs, and dry runs. A dry run only checks
and reports; no tool here can start a real run. See ``homelab_kit.core.mcp``."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, ValidationError
from tool_kit import ToolContext, ToolError, caller_of, tool

from homelab_kit.core.mcp import acting
from homelab_kit.features.hosts.access import hosts
from homelab_kit.features.tasks import catalog
from homelab_kit.features.tasks.routes import describe, readable
from homelab_kit.features.tasks.runner import runner
from homelab_kit.features.tasks.service import RunsService

RunId = Annotated[int, Field(description="The run's id, from list_runs")]


@tool(read_only=True)
def list_tasks() -> dict[str, Any]:
    """List what can be set up on a server (Docker, Jellyfin, Samba, Tailscale...), with each task's actions."""
    return {"tasks": [{**describe(task).model_dump(include={"id", "title", "group", "summary"}),
                       "actions": [a.id for a in task.actions()]} for task in catalog.TASKS.values()]}


@tool(read_only=True)
def list_runs(
    ctx: ToolContext,
    host_id: Annotated[int | None, Field(description="Only this host's runs")] = None,
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> dict[str, Any]:
    """List recent task runs, newest first: what ran where, dry or real, and how it ended."""
    with acting(ctx) as (session, actor):
        found = RunsService(session, actor).list(host_id=host_id, limit=limit)
    return {"runs": [r.model_dump(exclude={"params"}) for r in found]}


@tool(read_only=True)
def read_run_log(ctx: ToolContext, run_id: RunId,
                 after: Annotated[int, Field(ge=0, description="Only lines after this number")] = 0) -> dict[str, Any]:
    """Read a run's log, to see what a run found or why it failed. Passwords never appear in it."""
    with acting(ctx) as (session, actor):
        runs = RunsService(session, actor)
        if runs.get(run_id) is None:
            raise ToolError("There is no run with that id. Use list_runs to find it.")
        lines = runs.log(run_id, after, limit=300)
    return {"lines": [f"{line.seq} {line.level}: {line.text}" for line in lines]}


@tool
async def dry_run_task(
    ctx: ToolContext,
    host_id: Annotated[int, Field(description="The host's id, from list_hosts")],
    task_id: Annotated[str, Field(description="The task's id, from list_tasks")],
    action: Annotated[str, Field(description="One of the task's actions, such as install")] = "install",
    params: Annotated[dict[str, Any], Field(description="The action's settings; none for the defaults")] = {},  # noqa: B006
) -> dict[str, Any]:
    """Check what a task would do on a server, without changing anything. Then read_run_log shows the report.
    Admins only. A real run is only ever started from the app's own page."""
    principal = caller_of(ctx).principal
    if principal.user.role != "admin":
        raise ToolError("Only an admin can start a dry run.")
    if task_id not in catalog.TASKS:
        raise ToolError("There is no task with that id. Use list_tasks to find it.")
    task = catalog.get(task_id)
    try:
        parameters = task.params_model(action).model_validate(params)
    except KeyError as exc:
        raise ToolError(f"{task_id} has no action {action}. Use list_tasks to see its actions.") from exc
    except ValidationError as exc:
        raise ToolError(readable(exc)) from exc
    with acting(ctx) as (session, actor):
        host = hosts(principal.app, session).get(host_id)
        if host is None:
            raise ToolError("There is no host with that id. Use list_hosts to find it.")
        if not host.trusted:
            raise ToolError("This host's key isn't trusted yet. Someone has to trust it in the app first.")
        run = RunsService(session, actor).create(host.id, host.name, task.id, action, parameters, dry_run=True,
                                                 delete_data=False)
    runner(principal.app).start(run.id, host.id, task.id, action, parameters, dry_run=True, delete_data=False)
    return {"run_id": run.id, "host": host.name, "task": task.id, "action": action, "dry_run": True,
            "next": "Call read_run_log with this run_id in a few seconds."}


TOOLS = [list_tasks, list_runs, read_run_log, dry_run_task]
