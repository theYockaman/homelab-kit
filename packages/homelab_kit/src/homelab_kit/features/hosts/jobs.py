"""Hosts jobs for the worker: check every trusted host (read-only) and keep the result."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from homelab_kit.core.logging import get_logger
from homelab_kit.features.hosts import access
from homelab_kit.features.hosts.models import HostRow
from homelab_kit.remote.shell import ShellError

if TYPE_CHECKING:
    from homelab_kit.core.lifecycle import App

log = get_logger("hosts")


def register(app: App) -> None:
    """Add the hosts job handlers."""

    @app.jobs.handler("hosts.check")
    async def check_all(_payload: dict[str, Any]) -> dict[str, int]:
        """Sign in to every trusted host, read its OS and load, and record it (or the error)."""
        with app.session() as session:
            ids = list(session.scalars(select(HostRow.id).where(HostRow.host_key.is_not(None))))
        reachable = 0
        for host_id in ids:
            try:
                await access.check(app, host_id)
                reachable += 1
            except (ShellError, LookupError) as exc:
                log.info("hosts.unreachable", host_id=host_id, error=str(exc))
        log.info("hosts.checked", total=len(ids), reachable=reachable)
        return {"total": len(ids), "reachable": reachable}
