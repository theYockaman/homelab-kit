"""Network lookups for AI clients (MCP), read-only: ping and DNS from where the app runs. The port check and the
speed test are left out: one probes machines, the other moves a lot of data. See ``homelab_kit.core.mcp``."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field
from tool_kit import ToolError, tool

from homelab_kit.features.network import probes

Target = Annotated[str, Field(description="A host name or IP address, such as 192.168.1.10 or nas.local")]


@tool(read_only=True)
async def ping_host(target: Target, count: Annotated[int, Field(ge=1, le=10)] = 4) -> dict[str, Any]:
    """Ping a server from where the app runs: whether it answers, and how fast."""
    try:
        return (await probes.ping(target, count)).model_dump()
    except probes.ToolError as exc:
        raise ToolError(str(exc)) from exc


@tool(read_only=True)
async def look_up_dns(
    name: Annotated[str, Field(description="The name to look up, such as example.com, or an IP for its name")],
    record_type: Literal["A", "AAAA", "CNAME", "MX", "TXT", "NS", "SOA", "SRV", "PTR"] = "A",
    server: Annotated[str | None, Field(description="A DNS server to ask, such as a Pi-hole's address")] = None,
) -> dict[str, Any]:
    """Look up a DNS name, optionally asking a particular DNS server."""
    try:
        return (await probes.lookup(name, record_type, server)).model_dump()
    except probes.ToolError as exc:
        raise ToolError(str(exc)) from exc


TOOLS = [ping_host, look_up_dns]
