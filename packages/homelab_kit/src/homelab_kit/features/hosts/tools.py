"""Hosts for AI clients (MCP), read-only: the servers and what their last check found. Nothing here connects to a
server, changes one, or reads a password. See ``homelab_kit.core.mcp``."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field
from tool_kit import ToolContext, ToolError, caller_of, tool

from homelab_kit.core.mcp import acting
from homelab_kit.features.hosts.access import hosts
from homelab_kit.features.hosts.service import Host

HostId = Annotated[int, Field(description="The host's id, from list_hosts")]


def shown(host: Host, *, facts: bool = False) -> dict[str, Any]:
    """A host, without key paths; with its last check's facts when asked."""
    data = host.model_dump(include={"id", "name", "address", "port", "username", "notes", "trusted", "checked_at"})
    check = host.check or {}
    data["reachable"] = check.get("ok")
    data["check_error"] = check.get("error")
    if facts:
        data["facts"] = check
    return data


@tool(read_only=True)
def list_hosts(ctx: ToolContext) -> dict[str, Any]:
    """List the servers this app looks after: address, whether they answered the last check, and when."""
    with acting(ctx) as (session, _):
        return {"hosts": [shown(h) for h in hosts(caller_of(ctx).principal.app, session).list()]}


@tool(read_only=True)
def get_host(ctx: ToolContext, host_id: HostId) -> dict[str, Any]:
    """One server and what its last check found: operating system, disk, memory, load. Checks run every 5 minutes."""
    with acting(ctx) as (session, _):
        found = hosts(caller_of(ctx).principal.app, session).get(host_id)
    if found is None:
        raise ToolError("There is no host with that id. Use list_hosts to find it.")
    return shown(found, facts=True)


TOOLS = [list_hosts, get_host]
