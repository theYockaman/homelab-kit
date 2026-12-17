"""REST routes for the network tools under ``/api/network``. They run on the machine (or container) the app runs
on, so they work the same on Windows, macOS and Linux."""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from homelab_kit.core.lifecycle import App
from homelab_kit.core.web import DATABASE, current_app
from homelab_kit.features.hosts.access import hosts as hosts_service
from homelab_kit.features.network import probes
from homelab_kit.features.users.auth import CURRENT_USER

router = APIRouter(prefix="/api/network", tags=["network"], dependencies=[CURRENT_USER])


class PingIn(BaseModel):
    target: str
    count: int = Field(default=4, ge=1, le=20)


class DnsIn(BaseModel):
    name: str
    type: str = "A"
    server: str | None = None


class PortsIn(BaseModel):
    target: str
    ports: str = "common"


class SpeedIn(BaseModel):
    download_mb: int = Field(default=25, ge=1, le=200)
    upload_mb: int = Field(default=10, ge=1, le=100)


def bad_input(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/where")
def where() -> dict[str, str | bool]:
    """The OS the tools run on, and whether that's a Docker container."""
    return probes.where()


@router.post("/ping")
async def ping(body: PingIn) -> probes.PingResult:
    """Ping a host (the system's ping; TCP connect times when there is none)."""
    try:
        return await probes.ping(body.target, body.count)
    except probes.ToolError as exc:
        raise bad_input(exc) from exc


@router.post("/dns")
async def dns(body: DnsIn) -> probes.DnsResult:
    """Look a name up, with the system's resolver or a DNS server you name."""
    try:
        return await probes.lookup(body.name, body.type, body.server)
    except probes.ToolError as exc:
        raise bad_input(exc) from exc


@router.post("/ports")
async def ports(body: PortsIn, app: App = Depends(current_app), session: Session = DATABASE) -> probes.PortResult:
    """Which TCP ports answer on one of your own hosts (private or tailnet addresses, or hosts in the app)."""
    allowed = set()
    for host in hosts_service(app, session).list():
        allowed.update({host.address, host.name})
    try:
        return await probes.check_ports(body.target, body.ports, allowed=allowed)
    except probes.ToolError as exc:
        raise bad_input(exc) from exc


@router.post("/speedtest")
async def speed(body: SpeedIn) -> probes.SpeedResult:
    """Download and upload speed and latency, against Cloudflare's speed test servers."""
    try:
        return await probes.speed_test(body.download_mb, body.upload_mb)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"The speed test server didn't answer: {exc}") from exc
